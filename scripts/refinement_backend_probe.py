#!/usr/bin/env python3
"""Measure refinement API/SQLite behavior using disposable synthetic data only.

Run from the repository root: uv run python scripts/refinement_backend_probe.py
No real documents, passwords, session tokens, or database bytes are exported.
"""

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="margin-refinement-probe-") as temporary:
        data = Path(temporary)
        os.environ.update(
            WORKSPACE_DATA_DIR=str(data),
            DATABASE_URL=f"sqlite:///{data}/workspace.sqlite3",
            WORKSPACE_TESTING="1",
            OCR_WORKER_ENABLED="0",
            AI_WORKER_ENABLED="0",
        )
        sys.path.insert(0, str(root / "backend"))
        from fastapi.testclient import TestClient
        from sqlalchemy import event, select, text

        from app.bootstrap import initialize_database
        from app.content import create_content
        from app.db import SessionLocal, engine
        from app.main import app
        from app.models import Content, PersonalState
        from app.schemas import ContentIn

        initialize_database()
        results = {
            "head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip(),
            "working_tree": subprocess.check_output(
                ["git", "status", "--porcelain", "--", "backend"], cwd=root, text=True
            ).strip(),
            "conditions": "Disposable migrated SQLite; TestClient ASGI; synthetic inputs; no external model; not browser/network latency",
            "lists": [],
            "notebooks": [],
            "anonymous_private_routes": [],
        }

        def dependency_names(dep):
            return {getattr(child.call, "__name__", "") for child in dep.dependencies} | {
                name for child in dep.dependencies for name in dependency_names(child)
            }

        def flatten(items, prefix="", inherited=frozenset()):
            for route in items:
                if hasattr(route, "original_router"):
                    context = route.include_context
                    names = {getattr(dep.dependency, "__name__", "") for dep in context.dependencies}
                    yield from flatten(
                        route.original_router.routes, prefix + context.prefix, inherited | names
                    )
                else:
                    yield route, prefix, inherited

        def measure(client, path, params=None):
            statements = []

            def count(_conn, _cursor, statement, _params, _context, _many):
                statements.append(statement.split()[0])

            event.listen(engine, "before_cursor_execute", count)
            start = time.perf_counter()
            try:
                response = client.get(path, params=params or {})
            finally:
                elapsed = time.perf_counter() - start
                event.remove(engine, "before_cursor_execute", count)
            assert response.status_code == 200, response.text
            return response, dict(
                sql_statements=len(statements),
                response_bytes=len(response.content),
                seconds=round(elapsed, 6),
            )

        with TestClient(app) as client:
            visitor = TestClient(app)
            for route, prefix, inherited in flatten(app.routes):
                if (
                    not hasattr(route, "dependant")
                    or "require_admin" not in dependency_names(route.dependant) | inherited
                ):
                    continue
                for method in sorted(route.methods):
                    path = re.sub(r"\{[^}]+\}", "1", prefix + route.path)
                    response = visitor.request(
                        method, path, **({} if method in ("GET", "HEAD") else {"json": {}})
                    )
                    results["anonymous_private_routes"].append(
                        dict(method=method, path=prefix + route.path, status=response.status_code)
                    )
                    assert response.status_code == 401, (method, path, response.text)
            account = client.post(
                "/api/auth/setup",
                json={"username": "refinement-probe", "password": secrets.token_urlsafe(32)},
            )
            assert account.status_code == 201, account.text
            client.headers["X-CSRF-Token"] = account.json()["csrf_token"]
            with SessionLocal() as db:
                for i in range(205):
                    create_content(
                        db,
                        ContentIn(
                            kind="question",
                            title=f"Audit volume {i:04d}",
                            body="Stem " * 80,
                            answer="Answer " * 120,
                            category_id=1,
                        ),
                    )
                db.commit()
            for size in (30, 200):
                for view in ("full", "summary"):
                    response, measured = measure(client, "/api/questions", {"page_size": size, "view": view})
                    assert len(response.json()["items"]) == size
                    assert measured["sql_statements"] <= 8, measured
                    results["lists"].append(dict(page_size=size, view=view, rows=size, **measured))
            for size in (1000, 5000):
                with SessionLocal() as db:
                    existing = len(list(db.scalars(select(Content.id).where(Content.kind == "note"))))
                    notes = [
                        Content(
                            kind="note", title=f"Synthetic note {i:05d}", body="Private document body " * 200
                        )
                        for i in range(existing, size)
                    ]
                    db.add_all(notes)
                    db.flush()
                    db.add_all(PersonalState(content_id=note.id) for note in notes)
                    db.commit()
                response, measured = measure(client, "/api/v3/notebooks")
                assert len(response.json()["notes"]) == size
                assert all("body" not in row for row in response.json()["notes"])
                results["notebooks"].append(dict(notes=size, body_in_response=False, **measured))
            with SessionLocal() as db:
                results["migration_head"] = db.scalar(text("SELECT version_num FROM alembic_version"))
                results["sqlite"] = {
                    key: db.scalar(text("PRAGMA " + key))
                    for key in ("foreign_keys", "journal_mode", "busy_timeout")
                }
        engine.dispose()
        results["anonymous_count"] = len(results["anonymous_private_routes"])
        results["anonymous_non401"] = [
            row for row in results["anonymous_private_routes"] if row["status"] != 401
        ]
        encoded = json.dumps(results, ensure_ascii=False, indent=2)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(encoded + "\n")
        print(
            json.dumps(
                {k: v for k, v in results.items() if k != "anonymous_private_routes"},
                ensure_ascii=False,
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
