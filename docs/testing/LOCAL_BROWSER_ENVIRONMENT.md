# Local browser environment check

Checked during acceptance on 2026-11-28 (Asia/Shanghai).

The local Chromium wrapper at `/usr/bin/chromium` has no corresponding browser binary. The first 14 Playwright cases all stopped at browser launch, before the application was exercised. This run is an environment failure, not a functional pass or a functional test result.

The official `playwright install chromium` download was attempted and returned HTTP 403 (Site Unavailable). No alternative local Chromium binary was present. A managed cloud browser successfully loaded the real development service and exposed a Radix Slot runtime issue; it was fixed with a component regression test. Dark-theme button contrast was corrected during the same live inspection.

The repository CI installs the official Chromium runtime and executes the real service tests, responsive screenshot matrix, and accessibility checks. Their result must be read from the actual workflow run; this document does not claim that the remote run has passed.
