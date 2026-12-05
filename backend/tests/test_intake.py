import hashlib
import io
import zipfile
from uuid import uuid4

from sqlalchemy import select

from app.intake import CHUNK
from app.v2_models import IntakePart


def test_resume_exact_file_and_repeat_finish(admin_client, db):
    c = admin_client
    content = b"x" * CHUNK + b"end"

    def digest(x):
        return hashlib.sha256(x).hexdigest()

    base = "/api/v3/imports"
    manifest = dict(
        batch=str(uuid4()), files=[dict(name="study.txt", size=len(content), sha256=digest(content))]
    )
    row = c.post(base + "/batches", json=manifest).json()[0]
    assert c.post(base + "/batches", json=manifest).json() == [row]
    # A batch may be held before its first file finishes uploading.
    key = "batch:" + manifest["batch"]
    assert c.get(base + "/control/preview", params={"key": key}).json()["files"] == 0
    assert c.post(
        base + "/control",
        json=dict(key=key, action="pause", expected_revision=0, idempotency_key=str(uuid4())),
    ).is_success
    path = base + "/uploads/" + str(row["id"])

    def part(offset, raw, checksum=None):
        return c.put(
            path + "/part",
            params=dict(offset=offset, sha256=checksum or digest(raw)),
            files={"file": ("part", raw)},
        )

    assert part(CHUNK, b"end").status_code == 409
    assert part(0, content[:CHUNK], "0" * 64).status_code == 422
    for _ in range(2):
        assert part(0, content[:CHUNK]).json()["received"] == CHUNK
    assert c.post(path + "/finish").status_code == 409
    assert c.get(base + "/uploads").json()[0]["received"] == CHUNK
    assert part(CHUNK, b"end").is_success
    result = c.post(path + "/finish").json()
    assert result["status"] == "queued"
    assert c.get(base + f"/{result['id']}/stages").json()["scopes"][-1]["state"] == "paused"
    assert c.post(path + "/finish").json()["id"] == result["id"]
    assert c.get(base + "/uploads").json() == []
    assert not db.scalar(select(IntakePart))


def test_export_excludes_private_answers(admin_client):
    c = admin_client
    q = c.post("/api/content", json=dict(kind="question", title="Code?", body="~~~cpp\nint x;\n~~~")).json()[
        "id"
    ]
    c.post(
        f"/api/v3/answers/{q}", json=dict(kind="personal", label="private", body_md="DO NOT EXPORT")
    ).raise_for_status()
    archive = c.get(f"/api/v3/questions/{q}/export")
    with zipfile.ZipFile(io.BytesIO(archive.content)) as z:
        assert len(z.namelist()) == 2
        assert b"DO NOT EXPORT" not in b"".join(z.read(n) for n in z.namelist())
        assert b"~~~cpp" in z.read(z.namelist()[0])
