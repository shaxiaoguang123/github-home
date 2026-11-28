# Backend verification report

Date: 2026-11-28. These results were produced against real temporary SQLite files and actual files generated for testing. No private user files or credentials were used.

## Executed checks

| Command | Result |
| --- | --- |
| `.venv/bin/ruff check --config backend/pyproject.toml backend` | Passed |
| `.venv/bin/pytest -q backend/tests --tb=short` | **61 passed, 0 failed, 0 skipped; 36.25 seconds** |
| `.venv/bin/pytest -q backend/tests/test_workspace.py --tb=short` after final practice-selection and public-summary assertions | **35 passed; 11.51 seconds** |
| `.venv/bin/alembic -c backend/alembic.ini upgrade head` | New database successfully migrated to `0001_initial` |
| FastAPI startup and `/api/health`, `/api/public/settings` requests | Passed |

One nonfatal warning came from the installed Starlette version announcing its transition from the `httpx` TestClient compatibility layer. The application itself uses no deprecated authentication mechanism. This warning is not hidden in test output.

## Test groups

- **35 core integration tests:** singleton administrator setup, Argon2id, login/logout, account changes and session revocation; rate limits; expiration; CSRF/origin checks; DNS rebinding host rejection; bounded request bodies including chunked transfer; every default knowledge category and subtopic; category cycles, merge and deletion impact; tags and aliases; Markdown versions, conflict detection and restoration; single-character/two-character Chinese, mixed text, technical punctuation and literal SQL-injection search; separate visitor projections and module visibility; atomic bulk changes; FSRS parameters and histories; idempotent reviews and resumable practice; explicit question selection; recurring tasks, task/goal cycles, real progress; timer pause/resume and recovery; exact cross-midnight duration allocation; daily reflections; multiple algorithm solutions; interview-to-question/task links and separately published summaries; file sniffing, private access and reference cleanup; settings persistence; complete database/attachment restore and forced session invalidation; new-database migration; domain-named CRUD aliases; interactive maintenance CLI.
- **16 document import tests:** structural splitting, manual correction, original-source retention, transactional confirmation, duplicate handling and idempotence, cancellation/retry, real subprocess queue processing, selected-page retry, damaged uploads and access protection. Seven tests invoke the real CPU OCR engine.
- **10 independent security/resource regressions:** canonical ZIP-path alias rejection; schema constraint alteration with correctly checkpointed SQLite WAL; four invalid restore-journal variants; bounded PDF render dimensions; real extreme-MediaBox PDF processing; real worker log rotation. One of these tests also invokes real OCR, for **8 OCR-marked tests overall**.

The test schema is created and destroyed in a unique temporary directory. Application data is not reused as test data. The restore test checks content, file bytes and session invalidation after replacing an isolated database. No tests were deleted or disabled to obtain a passing result.

## Corrections made during verification

1. Chinese strings inside SQLite JSON initially required a different short-query search path. The final implementation uses `json_each` / `json_tree` for one- and two-character tag/metadata searches, and FTS5 trigram for longer terms. Tag aliases are resolved to canonical names.
2. The request-body limit now produces HTTP 413 even when a chunked body is parsed through Starlette's middleware stack.
3. Inline attachment references are distinct from explicit attachments, so removing a Markdown link releases its reference without discarding deliberately attached source files.
4. ZIP entry names must be canonical before staging. Recovery journals must refer to exact, mutually matched transaction names directly under the data directory. Restore validates column types/nullability/primary keys, foreign keys, indexes, CHECK constraints and the FTS schema against a trusted generated schema.
5. Published interview summaries are separate records containing administrator-selected text. Raw interview metadata never becomes public through the publication operation. Client-submitted internal publication markers cannot bypass this boundary.
6. PDF rendering is bounded even for extreme media boxes; worker output logs rotate at a fixed capacity.

## Runtime and limits

Python 3.12.14; FastAPI 0.165.0; SQLAlchemy 2.0.58; Alembic 1.20.1; Pydantic 2.14.4; FSRS 6.3.3; RapidOCR ONNX Runtime 1.4.4; ONNX Runtime 1.32.0. Exact installed dependencies are recorded in `backend/requirements.lock`.

Normal operation binds to loopback through the startup scripts. The upload ceiling is 50 MB per file, PDF ceiling 200 pages, and complete-backup ceiling 512 MB. OCR runs in an independent CPU worker. Documents and images require human correction where recognition is uncertain; no synthetic fixed output substitutes for inference. DOCX import is an optional requirement and is not provided.

These tests do not establish Windows/macOS performance or browser appearance. Browser workflows and visual inspection are reported separately. The specified user's laptop has not been benchmarked directly; only the actual execution environment is measured in the performance report.
