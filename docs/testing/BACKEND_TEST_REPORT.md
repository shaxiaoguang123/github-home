# Backend verification report

Date: 2026-11-28. These results were produced against real temporary SQLite files and actual files generated for testing. No private user files or credentials were used.

## Executed checks

| Command | Result |
| --- | --- |
| `.venv/bin/ruff check backend` | Passed |
| `PYTHONPATH=backend .venv/bin/ruff check backend` | Passed with CI's import environment |
| `.venv/bin/pytest -q backend/tests --tb=short` | **68 passed, 0 failed, 0 skipped; 35.33 seconds** |
| OCR coverage within that complete run | **9 genuine CPU OCR tests included; 59 other tests** |
| `.venv/bin/alembic -c backend/alembic.ini upgrade head` | New database successfully migrated to `0001_initial` |
| FastAPI startup and `/api/health`, `/api/public/settings` requests | Passed |

One nonfatal warning came from the installed Starlette version announcing its transition from the `httpx` TestClient compatibility layer. The application itself uses no deprecated authentication mechanism. This warning is not hidden in test output.

## Test groups

- **37 core integration tests:** singleton administrator setup, Argon2id, login/logout, account changes and session revocation; rate limits; expiration; CSRF/origin checks; DNS rebinding host rejection; bounded request bodies including chunked transfer; every default knowledge category and subtopic; category cycles, merge and deletion impact; tags and aliases; Markdown versions, conflict detection and restoration; single-character/two-character Chinese, mixed text, technical punctuation and literal SQL-injection search; separate visitor projections and module visibility; atomic bulk changes; FSRS parameters and histories; idempotent reviews and resumable practice; explicit question selection; recurring tasks, task/goal cycles, real progress; validated legacy and typed plan links, milestones and deletion cleanup; private mastery/frequency filters and public ordering privacy; timer pause/resume and recovery; exact cross-midnight duration allocation; daily reflections; multiple algorithm solutions; interview-to-question/task links and separately published summaries; file sniffing, private access and reference cleanup; settings persistence and navigation safety; complete database/attachment restore and forced session invalidation; new-database migration; domain-named CRUD aliases; interactive maintenance CLI.
- **2 cross-module UTC regressions:** a legacy offset-less SQLite import timestamp must return an explicit UTC offset; content/private and public views, revisions, genuine FSRS history/due, completed tasks and timers retain UTC after a fresh database read. Explicit `+08:00` review input and `-05:00` timer input must preserve the same instant across immediate responses, stored values and subsequent reads. Civil task dates remain unchanged. Both tests failed against the previous behavior and passed after the centralized fix.
- **19 document import tests:** structural splitting, manual correction, original-source retention, transactional confirmation, duplicate handling and idempotence (including distinct C/C++/C# subjects), cancellation/retry, actual subprocess recovery of a persisted processing claim, cancellation protection against stale checkpoints, selected-page retry and source attribution, damaged-content failure followed by retry/manual recovery, damaged uploads and access protection. Eight tests invoke the real CPU OCR engine, including actual PNG, JPEG, WebP, scanned and mixed PDF, Chinese and rotated-image inputs.
- **10 independent security/resource regressions:** canonical ZIP-path alias rejection; schema constraint alteration with correctly checkpointed SQLite WAL; four invalid restore-journal variants; bounded PDF render dimensions; real extreme-MediaBox PDF processing; real worker log rotation. One of these tests also invokes real OCR, for **9 OCR-marked tests overall**.

The test schema is created and destroyed in a unique temporary directory. Application data is not reused as test data. The restore test checks content, file bytes and session invalidation after replacing an isolated database. No tests were deleted or disabled to obtain a passing result.

## Corrections made during verification

1. Chinese strings inside SQLite JSON initially required a different short-query search path. The final implementation uses `json_each` / `json_tree` for one- and two-character tag/metadata searches, and FTS5 trigram for longer terms. Tag aliases are resolved to canonical names.
2. The request-body limit now produces HTTP 413 even when a chunked body is parsed through Starlette's middleware stack.
3. Inline attachment references are distinct from explicit attachments, so removing a Markdown link releases its reference without discarding deliberately attached source files.
4. ZIP entry names must be canonical before staging. Recovery journals must refer to exact, mutually matched transaction names directly under the data directory. Restore validates column types/nullability/primary keys, foreign keys, indexes, CHECK constraints and the FTS schema against a trusted generated schema.
5. Published interview summaries are separate records containing administrator-selected text. Raw interview metadata never becomes public through the publication operation. Client-submitted internal publication markers cannot bypass this boundary.
6. PDF rendering is bounded even for extreme media boxes; worker output logs rotate at a fixed capacity.
7. Plan relations now validate active contents and normalize legacy generic links into typed note/question links. Deleting content removes unfinished-queue and plan references while retaining historical review evidence.
8. Private mastery filters include newly created content with no personal state. Difficulty ordering follows easy/medium/hard, and public ordering cannot disclose personal mastery. Nested navigation URLs and dashboard configuration are validated before persistence.
9. The first remote CI lint run exposed environment-dependent import classification. Ruff now explicitly recognizes `app` as first-party; imports were sorted once and verified both with and without `PYTHONPATH=backend`.
10. SQLite drops offset information from ordinary `DateTime(timezone=True)` values. The direct import projection consequently returned naive ISO strings, while non-UTC incoming values could persist the wrong wall time. `db_types.UTCDateTime` now normalizes values to UTC on bind and restores UTC on load; `common.aware` normalizes immediate responses too. Existing naive rows are interpreted as UTC. SQLite's physical DATETIME schema is unchanged, and all backup/restore structural checks passed in the complete 68-test run. Pure calendar dates are not converted.

The private read-only `is_published_summary` capability assertions are included in the 37 core tests and were rerun as part of this complete result. The earlier focused 1-test check is historical evidence, not an outstanding full-suite gap.

## Runtime and limits

Python 3.12.14; FastAPI 0.165.0; SQLAlchemy 2.0.58; Alembic 1.20.1; Pydantic 2.14.4; FSRS 6.3.3; RapidOCR ONNX Runtime 1.4.4; ONNX Runtime 1.32.0. Exact installed dependencies are recorded in `backend/requirements.lock`.

Normal operation binds to loopback through the startup scripts. The upload ceiling is 50 MB per file, PDF ceiling 200 pages, and complete-backup ceiling 512 MB. OCR runs in an independent CPU worker. Documents and images require human correction where recognition is uncertain; no synthetic fixed output substitutes for inference. DOCX import is an optional requirement and is not provided.

These tests do not establish Windows/macOS performance or browser appearance. Browser workflows and visual inspection are reported separately. The specified user's laptop has not been benchmarked directly; only the actual execution environment is measured in the performance report.
