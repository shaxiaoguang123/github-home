# Maintainer instructions

## Product and scope
Personal Knowledge & Interview Workspace: a single-owner, local-first application for Markdown, interview recall, FSRS review, OCR imports and study planning. Read docs/REQUIREMENTS.zh-CN.md before changing scope. User data belongs in the configured data directory, never Git. Default binding is 127.0.0.1.

## Stack and structure
React + TypeScript + Vite in frontend/, FastAPI + SQLAlchemy 2 + Alembic + SQLite in backend/. SQL database is the source of truth. Use the mature FSRS library; never invent scheduler results or analytics. CPU OCR runs independently from web requests. Production frontend and API share an origin.

## Implementation rules
Use typed request validation and bounded input. All private reads, writes, uploads and administration require backend session authorization. Verify CSRF on cookie-authenticated writes. Public APIs must project allowlisted fields and require both module and item publication. Private answers, personal notes, review history, and original attachments never become public because a question is public.

Markdown is persisted as original Markdown. Render through a safe, shared renderer; disallow executable raw HTML and unsafe protocols. Mermaid uses strict security. Do not silently load external tracking images. Version changes before replacing content.

Database changes require an Alembic migration, explicit foreign keys and transaction boundaries. SQLite enables foreign keys, WAL and busy timeout. Avoid SQLite-only business logic outside the search/storage adapter. Soft delete user content; validate category/goal cycles and reference impact. Backups validate manifests, checksums, archive paths and schema versions before restoring; snapshot current data first.

## Design and motion
Follow DESIGN.md and MOTION.md. Public pages use an editorial hierarchy; workspaces prioritize useful information and keyboard speed. Every visible button needs real behavior. Always inspect actual browser screenshots at desktop/mobile in light/dark themes. Honor reduced motion and clean up event listeners. Dialogs must manage focus. Do not invent a real biography or credentials; demo content must be labelled.

## Commands and verification
Use scripts/setup.sh, scripts/dev.sh, scripts/build.sh, scripts/start.sh and scripts/test.sh. Backend tests use pytest; frontend type checking/lint/Vitest and production build must pass. E2E uses Playwright against real services and real SQLite, no mocked core APIs. OCR integration tests must be separated and explicitly labelled. Record actual command/count/results in docs/testing/. Do not delete failing tests to claim success.

## Git and continuity
Use scoped descriptive commits. Never force-push without explicit authorization. Exclude databases, uploads, OCR weights, cookies, passwords, tokens, personal source documents and sensitive screenshots. Keep TASKS.md and docs/testing/DELIVERY_REPORT.md accurate; report unverified or blocked work precisely. Do not add Codex attribution.

## Adding functionality
Confirm requirements and API contract; implement validation and permissions first; update migration/typed client; create real UI with loading/empty/error states; test business/security and relevant browser paths; inspect screenshots and fast interactions; update docs and commit. Do not add a new framework or service without a concrete need.

## V2 development
Run Python tools from the project root with `uv sync --locked` and `uv run`. Use `uv run python scripts/v2_gate.py <gate>` for focused verification. Real model evaluation is opt-in and uses the private server configuration; CI uses a provider boundary substitute. Local model settings, credentials, private inputs and raw runs belong outside Git. Process one request per AI worker; the original endpoint has a limit of 18. Use the designated api2 endpoint for subsequent live tests, pin its provider ID in each run, and record its results separately.
