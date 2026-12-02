"""Bounded local passages and opt-in discovery from known public information services."""

from __future__ import annotations

import hashlib
import html
import os
import re
import time
from html.parser import HTMLParser
from urllib.parse import quote, urlsplit, urlunsplit

import httpx
from fastapi import HTTPException
from sqlalchemy import select, text

from .answer_models import AnswerEntry, AnswerRevision
from .content import content_search_condition
from .models import Content

PASSAGE_LIMIT = 3200
OFFICIAL_HOSTS = frozenset(
    {
        "docs.python.org",
        "sqlite.org",
        "www.sqlite.org",
        "developer.mozilla.org",
        "doc.rust-lang.org",
        "docs.kernel.org",
        "docs.ros.org",
    }
)
WEB_LIMIT = 2 * 1024 * 1024


def checksum(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def terms(query: str) -> list[str]:
    folded = query.strip().casefold()
    words = re.findall(r"[a-z0-9_+#.-]+|[\u3400-\u9fff]+", folded)
    cjk = [word for word in words if len(word) > 2 and "\u3400" <= word[0] <= "\u9fff"]
    # Full phrases and technical words can use FTS5; overlapping bigrams recall short Chinese concepts.
    result = [folded, *words]
    for word in cjk:
        result.extend(word[i : i + 2] for i in range(len(word) - 1))
    return list(dict.fromkeys(term for term in result if term))[:20]


def _best_window(body, weights):
    if len(body) <= PASSAGE_LIMIT:
        return 0, body
    best_offset, best_score = 0, -1
    for offset in range(0, len(body), PASSAGE_LIMIT // 2):
        window = body[offset : offset + PASSAGE_LIMIT].casefold()
        score = sum(weight * min(3, window.count(term)) for term, weight in weights.items())
        if score > best_score:
            best_offset, best_score = offset, score
    return best_offset, body[best_offset : best_offset + PASSAGE_LIMIT]


def passage(body: str, query: str):
    return _best_window(body, {term: (3 if len(term) > 2 else 1) for term in terms(query)})


def content_text(c):
    return "\n\n".join(v for v in (c.title, c.body, c.code) if v)


def _candidate_ids(db, tokens):
    cap = 72
    eligible = select(Content.id).where(Content.deleted_at.is_(None), Content.status != "archived")
    if db.bind.dialect.name != "sqlite":
        ids = set()
        for token in tokens:
            ids.update(db.scalars(eligible.where(content_search_condition(db, token)).limit(cap)))
        return ids

    ids = set()
    # Restrict eligibility before the candidate limit so archived matches cannot crowd out live documents.
    source = " FROM content_fts f JOIN contents c ON c.id=f.rowid WHERE c.deleted_at IS NULL AND c.status!='archived'"
    long = [term for term in tokens if len(term) >= 3]
    if long:
        match = " OR ".join('"' + term.replace('"', '""') + '"' for term in long)
        stmt = (
            "SELECT f.rowid"
            + source
            + " AND content_fts MATCH :q ORDER BY (lower(f.title)=:exact) DESC, rank, f.rowid LIMIT :cap"
        )
        ids.update(db.scalars(text(stmt), {"q": match, "exact": tokens[0], "cap": cap}))
    short = [term for term in tokens if len(term) < 3]
    if short:
        # FTS5 trigram has no posting list below three characters. Scan its compact projection once.
        binds = {}
        matches = []
        for i, term in enumerate(short):
            key = f"t{i}"
            binds[key] = term
            fields = ("f.title", "f.body", "f.private_text")
            if term.isascii():
                fields = tuple(f"lower({field})" for field in fields)
            title, body, private = (f"instr({field}, :{key}) > 0" for field in fields)
            matches.append(f"(3*({title}) + ({body}) + ({private}))")
        strength = " + ".join(matches)
        stmt = (
            f"SELECT f.rowid, {strength} AS relevance"
            + source
            + " AND relevance>0 ORDER BY (lower(f.title)=:exact) DESC, relevance DESC, f.rowid LIMIT :cap"
        )
        ids.update(db.scalars(text(stmt), {**binds, "exact": tokens[0], "cap": cap}))
    return ids


def local_search(db, q):
    tokens = terms(q)
    if not tokens:
        return []
    ids = _candidate_ids(db, tokens)
    contents = {
        c.id: c
        for c in db.scalars(
            select(Content).where(
                Content.id.in_(ids), Content.deleted_at.is_(None), Content.status != "archived"
            )
        )
    }
    if not contents:
        return []
    sources = [("content", c.id, c.id, c.title, c.version, content_text(c)) for c in contents.values()]
    # Draft and superseded answers may match the private index; only approved current text is eligible.
    approved = db.execute(
        select(AnswerEntry, AnswerRevision)
        .join(
            AnswerRevision,
            (AnswerRevision.answer_entry_id == AnswerEntry.id)
            & (AnswerRevision.revision_number == AnswerEntry.current_revision),
        )
        .where(AnswerEntry.question_id.in_(contents), AnswerEntry.status == "approved")
        .order_by(AnswerEntry.id)
        .limit(96)
    )
    for entry, rev in approved:
        if rev.body_md:
            title = contents[entry.question_id].title + " · " + entry.label
            sources.append(("answer", rev.id, entry.question_id, title, rev.revision_number, rev.body_md))

    weights = {term: min(len(term), 12) for term in tokens}
    results = []
    for kind, ident, cid, title, version, body in sources:
        offset, excerpt = _best_window(body, weights)
        folded = excerpt.casefold()
        score = sum(weight for term, weight in weights.items() if term in folded)
        if score:
            results.append(
                {
                    "kind": kind,
                    "object_id": ident,
                    "content_id": cid,
                    "title": title,
                    "version_label": str(version),
                    "offset": offset,
                    "text": excerpt,
                    "digest": checksum(excerpt),
                    "score": score,
                }
            )
    exact_title = q.strip().casefold()
    return sorted(
        results,
        key=lambda row: (
            row["title"].casefold() != exact_title,
            -row["score"],
            row["content_id"],
            row["object_id"],
        ),
    )[:16]


def public_url(value):
    try:
        u = urlsplit(value)
        if (
            u.scheme != "https"
            or u.hostname not in OFFICIAL_HOSTS
            or u.port not in (None, 443)
            or u.username
            or u.password
            or u.query
        ):
            raise ValueError
        if any(ord(c) < 32 for c in value) or "\\" in value:
            raise ValueError
        return urlunsplit(("https", u.hostname, u.path or "/", "", ""))
    except ValueError as exc:
        raise HTTPException(422, "请选择支持的官方文档 HTTPS 地址") from exc


def fetch(url, *, params=None, expect_json=False, payload=None, headers=None):
    # Callers pass a fixed API endpoint or a URL validated against the official publisher allowlist.
    start = time.monotonic()
    try:
        with httpx.Client(
            follow_redirects=False,
            trust_env=False,
            proxy=os.getenv("MARGIN_RESEARCH_PROXY"),
            timeout=10,
            headers={"User-Agent": "MarginResearch/2 (local-reader)"},
        ) as client:
            with client.stream(
                "POST" if payload is not None else "GET", url, params=params, json=payload, headers=headers
            ) as response:
                if response.status_code == 429:
                    raise HTTPException(429, "来源服务限流，请稍后重试")
                response.raise_for_status()
                mime = response.headers.get("content-type", "").lower()
                if "json" not in mime if expect_json else not ("text/html" in mime or "text/plain" in mime):
                    raise HTTPException(422, "来源未返回可处理的正文")
                raw = bytearray()
                for block in response.iter_bytes(32768):
                    raw.extend(block)
                    if len(raw) > WEB_LIMIT or time.monotonic() - start > 18:
                        raise HTTPException(422, "来源正文超出读取上限")
                return bytes(raw)
    except httpx.HTTPError as exc:
        raise HTTPException(502, "来源暂时无法读取，请更换来源或稍后再试") from exc


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = 0
        self.collect_title = False
        self.title = []
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "nav", "noscript", "footer", "svg"):
            self.hidden += 1
        if tag == "title":
            self.collect_title = True
        if tag in ("p", "div", "li", "br", "h1", "h2", "tr", "pre"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "nav", "noscript", "footer", "svg"):
            self.hidden = max(0, self.hidden - 1)
        if tag == "title":
            self.collect_title = False

    def handle_data(self, data):
        if self.collect_title:
            self.title.append(data)
        elif not self.hidden:
            self.parts.append(data)


def official_source(url, query):
    url = public_url(url)
    parser = VisibleText()
    parser.feed(fetch(url).decode("utf-8", errors="replace"))
    body = "\n".join(" ".join(line.split()) for line in "".join(parser.parts).splitlines() if line.strip())
    if not body:
        raise HTTPException(422, "页面没有可核查的文字")
    offset, excerpt = passage(body, query)
    return {
        "kind": "official",
        "title": (" ".join(parser.title).strip() or url)[:500],
        "locator": url,
        "version_label": checksum(body),
        "offset": offset,
        "body": excerpt,
    }


def paper_sources(query):
    import json

    try:
        data = json.loads(
            fetch(
                "https://api.crossref.org/works",
                params={
                    "query.bibliographic": query,
                    "rows": 5,
                    "select": "DOI,title,abstract,published,publisher",
                },
                expect_json=True,
            )
        )
        rows = []
        for item in data["message"]["items"]:
            doi = item.get("DOI", "")
            title = html.unescape((item.get("title") or [""])[0])[:500]
            if not title or not re.fullmatch(r"10\.\d{4,9}/\S{1,500}", doi):
                continue
            body = VisibleText()
            body.feed(item.get("abstract", ""))
            # Bibliographic metadata is not a full-text paper.
            date = "-".join(map(str, (item.get("published", {}).get("date-parts") or [[]])[0]))
            excerpt = "\n".join(
                s for s in [title, item.get("publisher", ""), date, "".join(body.parts).strip()] if s
            )[:PASSAGE_LIMIT]
            rows.append(
                {
                    "kind": "crossref",
                    "title": title,
                    "body": excerpt,
                    "offset": 0,
                    "locator": "https://doi.org/" + quote(doi, safe="/"),
                    "version_label": date or "未标日期",
                }
            )
        return rows
    except (ValueError, TypeError, KeyError, IndexError) as exc:
        raise HTTPException(502, "来源服务返回的数据不完整") from exc


def web_sources(query):
    """Explicit search only. The server contacts one fixed provider and never follows result URLs."""
    import json

    secret = os.getenv("MARGIN_FIRECRAWL_API_KEY")
    if not secret:
        raise HTTPException(422, "服务端尚未配置网页检索密钥")
    try:
        reply = json.loads(
            fetch(
                "https://api.firecrawl.dev/v2/search",
                expect_json=True,
                headers={"Authorization": "Bearer " + secret},
                payload={
                    "query": query,
                    "limit": 3,
                    "sources": ["web"],
                    "domainTools": False,
                    "timeout": 10000,
                },
            )
        )
        if not reply.get("success"):
            raise ValueError
        rows = []
        for hit in reply["data"]["web"][:3]:
            url = hit.get("url", "")
            u = urlsplit(url)
            if u.scheme != "https" or not u.hostname or u.username or u.password or len(url) > 1100:
                continue
            snippet = hit.get("description", "")
            if not isinstance(snippet, str) or not snippet.strip():
                continue
            rows.append(
                {
                    "kind": "web_snippet",
                    "title": str(hit.get("title") or u.hostname)[:500],
                    "body": snippet[:PASSAGE_LIMIT],
                    "offset": 0,
                    "locator": url,
                    "version_label": "网页搜索摘要",
                }
            )
        return rows
    except (KeyError, ValueError, AttributeError, TypeError) as exc:
        raise HTTPException(502, "网页搜索没有返回可解析的结果") from exc
