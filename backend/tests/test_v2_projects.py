import hashlib
import io
import zipfile

import pytest

from app.projects import source_files


def archive(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, body in files.items():
            z.writestr(name, body)
    return buf.getvalue()


def test_source_selection_and_archive_limits():
    for name in ["../../README.md", "C:/secrets.py", "/README.md"]:
        with pytest.raises(ValueError):
            source_files("bad.zip", archive({name: "x"}))
    clean = source_files(
        "ok.zip",
        archive(
            {
                "src/pool.cpp": "int test;",
                "src/passwords.py": "private",
                ".git/README.md": "hidden",
                "build/include.cpp": "generated",
                "src/.env": "private",
                "src/contaminated.py": 'api_key = "longexampleonly"',
            }
        ),
    )
    assert set(clean) == {"src/pool.cpp"}


def test_projects_lifecycle(admin_client):
    c = admin_client

    def make(kind, title):
        return c.post("/api/content", json={"kind": kind, "title": title}).json()["id"]

    pid, qid, other = make("project", "工程"), make("question", "资源回收"), make("project", "另一个工程")
    base = f"/api/v2/projects/{pid}"

    def upload(files):
        r = c.post(base + "/sources", files={"file": ("sample.zip", archive(files), "application/zip")})
        assert r.status_code == 200, r.text
        return r.json()["id"]

    source = {"keep.py": "line1\nline2", "change.py": "v1", "remove.md": "original"}
    snap = upload(source)
    ev = {e["path"]: e for e in c.get(base + "/evidence").json()}
    assert (ev["keep.py"]["line_start"], ev["keep.py"]["line_end"]) == (1, 2)
    assert ev["keep.py"]["content_sha256"] == hashlib.sha256(source["keep.py"].encode()).hexdigest()
    assert c.get(base + "/training").json()["coverage"] is None
    link = {
        "question_id": qid,
        "confirmed": True,
        "target": True,
        "evidence_ids": [e["id"] for e in ev.values()],
    }
    assert c.put(f"/api/v2/projects/{other}/links", json=link).status_code == 422
    assert c.put(base + "/links", json=link).status_code == 200
    assert c.get(base + "/training").json()["coverage"] == 1
    s = c.post("/api/practice", json={"project_id": pid, "mode": "sequential", "limit": 5})
    assert s.status_code == 201, s.text
    assert [q["id"] for q in s.json()["questions"]] == [qid]
    assert c.get(base + "/training").json()["sessions"] == 1
    assert (
        c.post(
            "/api/v2/generate", json={"question_ids": [qid], "kind": "project", "project_id": other}
        ).status_code
        == 422
    )
    assert "evidence" not in c.get(base + "/export").json()
    assert c.get(base + "/export?include_sources=true").json()["evidence"]
    assert upload({"keep.py": source["keep.py"], "change.py": "v2", "new.py": "new"}) != snap
    active = {e["path"]: e for e in c.get(base + "/evidence").json()}
    assert set(active) == {"keep.py", "change.py", "new.py"}
    training = c.get(base + "/training").json()
    assert training["coverage"] == 0 and training["items"][0]["stale_evidence"]
    assert active["keep.py"]["id"] in training["items"][0]["evidence_ids"]
    old = c.get(base + "/evidence/" + str(ev["remove.md"]["id"])).json()
    assert old["body"] == "original" and not old["snapshot"]["active"]


def test_private_project_routes(client):
    for suffix in ("", "/training", "/export", "/evidence", "/evidence/1"):
        assert client.get("/api/v2/projects/1" + suffix).status_code in (401, 403, 404)


def test_github_uses_pinned_archive_and_reuses_same_commit(admin_client, db, monkeypatch):
    from app import projects
    from app.v2_models import ProjectProfile

    pid = admin_client.post("/api/content", json={"kind": "project", "title": "fixture"}).json()["id"]
    base = f"/api/v2/projects/{pid}"
    assert admin_client.put(base, json={"github_repo": "https://example.test/repo"}).status_code == 422
    assert (
        admin_client.put(base, json={"github_repo": "example/repo", "check_interval": "off"}).status_code
        == 200
    )
    seen = []
    sha = "a" * 40

    def provider(url, limit):
        seen.append(url)
        if url == "https://api.github.com/repos/example/repo/commits/HEAD":
            return ('{"sha":"' + sha + '"}').encode()
        assert url == f"https://codeload.github.com/example/repo/zip/{sha}"
        return archive({"repo-" + sha + "/src/test.py": "original material"})

    monkeypatch.setattr(projects, "github_bytes", provider)
    assert admin_client.post(base + "/check").status_code == 202
    assert db.get(ProjectProfile, pid).check_result == "等待同步"
    first = projects.check_github(db, pid)
    second = projects.check_github(db, pid)
    assert first["id"] == second["id"] and second["commit_sha"] == sha
    assert len(seen) == 3
    assert admin_client.get(base + "/evidence").json()[0]["path"] == "src/test.py"


def test_resume_ir_version_stays_private(admin_client):
    from app.ocr_worker import process_job

    c = admin_client
    pid = c.post(
        "/api/content",
        json={"kind": "project", "title": "公开作品", "visibility": "public", "status": "published"},
    ).json()["id"]
    up = c.post(
        "/api/import", files={"file": ("resume.md", "Only in my private CV.", "text/markdown")}
    ).json()
    process_job(up["id"])
    ir = c.get(f"/api/import/{up['id']}/ir").json()
    params = {"import_id": up["id"], "version": ir["document_version"], "kind": "resume"}
    url = f"/api/v2/projects/{pid}"
    r = c.post(url + "/documents", json=params)
    assert r.status_code == 200, r.text
    assert c.post(url + "/documents", json=params).json()["id"] == r.json()["id"]
    assert "private CV" in c.get(url + "/evidence").json()[0]["body"]
    assert "private CV" not in c.get(f"/api/public/content/{pid}").text
    assert c.post(url + "/documents", json={**params, "version": "0" * 32}).status_code == 404
