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
from sqlalchemy import select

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
    words = re.findall(r"[A-Za-z0-9_+#.-]+|[\u3400-\u9fff]+", query.casefold())
    # Exact phrases have priority. Bigrams still find a Chinese passage in a full-sentence question.
    result = [query.strip().casefold(), *words]
    for word in words:
        if len(word) > 2 and all("\u3400" <= c <= "\u9fff" for c in word):
            result.extend(word[i : i + 2] for i in range(len(word) - 1))
    return list(dict.fromkeys(v for v in result if v))[:20]


def passage(body: str, query: str):
    tokens = terms(query)
    if not body:
        return 0, ""
    # One retained window per source: rank paragraph neighbourhoods, keeping original offsets.
    starts = range(0, len(body), PASSAGE_LIMIT // 2)

    def score(i):
        sample = body[i : i + PASSAGE_LIMIT].casefold()
        return sum((3 if len(t) > 2 else 1) * min(3, sample.count(t)) for t in tokens)

    best = max(starts, key=score)
    return best, body[best : best + PASSAGE_LIMIT]


def content_text(c):
    return "\n\n".join(v for v in (c.title, c.body, c.code) if v)


def candidate(kind, ident, cid, title, version, body, query):
    offset, excerpt = passage(body, query)
    weight = sum(min(len(t), 12) for t in terms(query) if t in excerpt.casefold())
    return {
        "kind": kind,
        "object_id": ident,
        "content_id": cid,
        "title": title,
        "version_label": str(version),
        "offset": offset,
        "text": excerpt,
        "digest": checksum(excerpt),
        "score": weight,
    }


def local_search(db, q):
    stmt = select(Content).where(Content.deleted_at.is_(None), Content.status != "archived")
    # Each query uses the existing private FTS index (and escaped fallback for 1–2 characters).
    # Separate statements avoid binding several MATCH expressions to the same SQL parameter.
    picks = {}
    for token in terms(q):
        for c in db.scalars(stmt.where(content_search_condition(db, token)).order_by(Content.id).limit(24)):
            picks[c.id] = c
        if len(picks) >= 72:
            break
    rows = [candidate("content", c.id, c.id, c.title, c.version, content_text(c), q) for c in picks.values()]
    if picks:
        pairs = db.execute(
            select(AnswerEntry, AnswerRevision)
            .join(
                AnswerRevision,
                (AnswerRevision.answer_entry_id == AnswerEntry.id)
                & (AnswerRevision.revision_number == AnswerEntry.current_revision),
            )
            .where(AnswerEntry.question_id.in_(picks), AnswerEntry.status == "approved")
            .limit(96)
        )
        for entry, rev in pairs:
            if rev.body_md:
                rows.append(
                    candidate(
                        "answer",
                        rev.id,
                        entry.question_id,
                        picks[entry.question_id].title + " · " + entry.label,
                        rev.revision_number,
                        rev.body_md,
                        q,
                    )
                )
    return sorted((r for r in rows if r["score"]), key=lambda r: (-r["score"], r["object_id"]))[:16]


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
