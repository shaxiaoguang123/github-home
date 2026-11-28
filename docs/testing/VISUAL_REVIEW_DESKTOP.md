# Desktop visual review

## Scope and evidence status

Reviewer: frontend implementation agent. Scope: 26 actual application routes at 1440×900 and 1920×1080, each in light and dark themes: **104 named desktop screenshots**. All 104 original matrix images were opened in 20 contact sheets; selected original-resolution files were then opened for text, controls, clipping, diagrams, and layout details. The original-resolution checks comprise 23 unchanged final images plus all 12 targeted replacements, covering all 26 routes across the two widths and themes. The file tables below distinguish contact-sheet inspection from original-resolution inspection.

The complete real-browser `visual.spec.ts` run passed **13/13 tests in 9.3 minutes**: ten matrices produced 260 viewport screenshots, two interaction tests passed, and the six-page accessibility test passed. Every matrix JSON records document horizontal overflow zero and no browser page errors. Automated checks did not replace visual review: the later manual tablet review found an unreachable small-screen category selector, and manual review found two presentation issues. Those findings were corrected and handled through targeted replacement captures, without representing the original matrix as proof of the later changes.

The application uses the actual FastAPI service, SQLite database, authentication, opt-in original demo content, real OCR fixture processing, and production frontend assets. The isolated matrix service used port 8142 and `data/e2e-visual-isolated`; it did not share the main functional-test database. The browser was official Chrome for Testing 159.0.8154.6 / Playwright Chromium 1255. Raw line-reporter evidence is in `visual-matrix-run.log`; `visual-matrix-run-summary.json` is explicitly a derived manifest, not an invented native JSON reporter. It includes the original external log path and all 13 trace paths with SHA256 fingerprints.

Screenshots are viewport captures. Content continuing below the viewport in a long article, form, OCR panel, or analytics page is normal document scrolling. The visible zero metrics and empty queues match the actual small demo dataset; no fictional personal history was added to make those screens appear populated. Functionality beyond a static frame is covered separately by actual UI/browser-flow tests.

## Rejected initial desktop evidence

The initial 1920 light and dark matrices each completed 26 routes with horizontal overflow zero and no page errors. Manual image inspection nevertheless found material defects. Those initial captures were rejected as final acceptance evidence and preserved outside the repository at `/workspace/scratch/a45c91f08e96/visual-before-content-layout` (64 files from the interrupted run plus the initial accessibility JSON).

| Finding | Named initial evidence | Cause | Correction |
| --- | --- | --- | --- |
| P1: main content appeared blank below the heading | `knowledge-1920x1080-light.png`, `knowledge-1920x1080-dark.png`, `algorithms-1920x1080-light.png`, `algorithms-1920x1080-dark.png`, `interviews-1920x1080-light.png`, `interviews-1920x1080-dark.png` | Local `content-center` class also generated Tailwind `align-content:center`, moving the content far down beside an unbounded category tree. | Renamed the local class to `content-results`; bounded the category tree with internal scrolling. |
| P1: sidebar brand and collapse control crossed the sidebar boundary | The same workspace captures, particularly `knowledge-1920x1080-light.png` | Long configured site name could not shrink inside the fixed sidebar. | Shrinkable link/text container, ellipsis, nonshrinking mark and collapse button, full site name retained in DOM and title. |
| P1: OCR history action was clipped to a sliver | `ocr-upload-1920x1080-light.png`, `ocr-upload-1920x1080-dark.png` | Action-container `flex:0` gave it a zero basis while its panel clipped overflow. | Changed to `flex:0 0 auto`; retained the mobile wrapping rule. |
| Serious accessibility: invalid naming on generic span | Homepage axe result | A generic text-animation span carried `aria-label`. | Complete screen-reader text plus decorative animated characters with `aria-hidden`. |
| Serious accessibility: insufficient small-text contrast | Dashboard axe result | Three focus-card labels measured contrast 3.49–3.91 against their background. | Adjusted light-theme text colors; computed ratios 5.01, 5.55, and 5.29. |

## Focused verification after frontend corrections

A real-browser six-page axe run passed in 21.0 seconds: `/`, `/login`, `/workspace`, `/workspace/content/question`, `/workspace/settings`, and `/workspace/import` each had zero serious/critical WCAG 2 A/AA and 2.1 AA findings. This is automated core-page coverage, not a claim of complete WCAG conformance.

All eight focused screenshots below were opened and visually reviewed at full resolution. They are retained at `/workspace/scratch/a45c91f08e96/visual-preflight`, alongside `observations.json`. Every capture had document horizontal overflow zero and no rendered error boundary.

| File | Visual verdict | Concrete observation |
| --- | --- | --- |
| `knowledge-1920-light.png` | Pass for corrected layout | Search, filters, and three question rows visible in the first viewport; toolbar top y245; brand and collapse button contained. |
| `knowledge-1920-dark.png` | Pass for corrected layout | Same complete layout in dark theme; category tree scrolls within its bounded panel. |
| `knowledge-390-light.png` | Pass for corrected layout | Search and sorting remain on one line; filters wrap cleanly; all three rows and pagination visible. |
| `knowledge-390-dark.png` | Pass for corrected layout | Same mobile layout in dark theme; no document overflow or clipped row actions. |
| `ocr-upload-1920-light.png` | Pass for corrected action | Full 校对与拆分 button visible; action right edge 1779.5 within the panel right edge 1802. |
| `ocr-upload-1920-dark.png` | Pass for corrected action | Same visible action in dark theme; file title, status, and primary action remain separate and readable. |
| `ocr-upload-390-light.png` | Pass for corrected action | File name wraps; status and action remain complete; action right edge 348.5 within panel right edge 372. |
| `ocr-upload-390-dark.png` | Pass for corrected action | Same complete action in dark theme. |

These focused captures predate the backend UTC serialization correction and are not the final timestamp evidence. The later complete matrix was regenerated against the integrated application with the UTC correction.

## Final homepage and login preflight

Three further issues were corrected before the final full matrix: the hero's negative per-character letter spacing clipped the right edge of the Chinese full stop; a long public site name pushed the mobile header controls out of the viewport; and separate translation plus scaling off-centered the mobile paper illustration by 48.3 pixels, leaving 15 pixels of document overflow. The fixes preserve desktop/mobile tracking, constrain the public brand while retaining fixed-size controls, and use an explicit translation-before-scale transform for the illustration.

The final production build was checked in official Chromium at 1920×1080 and 390×844, both themes. All eight named captures below had horizontal overflow zero and no error boundary. The complete eight-image contact sheet was inspected; the two mobile hero captures were additionally opened at full resolution to confirm complete punctuation, visible navigation controls, and the centered illustration. Evidence is at `/workspace/scratch/a45c91f08e96/visual-glyph-preflight` with `observations.json`; no injected diagnostic styles were used for these production captures.

| File | Verdict |
| --- | --- |
| `home-1920-light.png` | Pass: complete headline glyphs, original desktop hierarchy and two-column composition preserved. |
| `home-1920-dark.png` | Pass: same hierarchy with readable dark-theme text and primary action. |
| `home-390-light.png` | Pass: full navigation controls, complete punctuation and centered paper illustration; no horizontal overflow. |
| `home-390-dark.png` | Pass: same corrected mobile layout in dark theme. |
| `login-1920-light.png` | Pass: introduction and form columns remain balanced and readable. |
| `login-1920-dark.png` | Pass: labels, controls, primary action and helper text are readable. |
| `login-390-light.png` | Pass: one-column form and full primary action fit the viewport. |
| `login-390-dark.png` | Pass: same complete mobile form in dark theme. |

## Targeted follow-up after the complete matrix

The small-screen category-entry P1 affects 390/768 layouts only; the desktop category tree was already visible. A native responsive selector now exposes the existing hierarchy and resets pagination when filtering. The root-run actual responsive browser regression passed 1/1 in 9.666168 seconds, exercising parent/child selection, real response counts and pagination reset at 390/768. Small-screen image verdicts remain in the mobile/tablet reports; desktop results do not substitute for that evidence.

Two presentation findings were corrected in this same bounded follow-up: public excerpts no longer expose fenced Mermaid/source or GFM divider rows, and the Space shortcut inherits the answer button's text color. The Markdown body renderer was not modified. Replacement capture scope was 42 images: 12 small-screen category pages, 10 blog pages, and 20 practice-state pages. Exactly 12 of those replacements belong to this desktop review. Home/project excerpts use the helper too, but their visible fixture output was unchanged, so those captures were not unnecessarily repeated.

**Final desktop outcome: 104/104 named files reviewed; no unresolved P0/P1 visual defect in this desktop scope.** The 12 replacement files for blog and both practice states were each reopened at original resolution after the final production build; the two desktop P2 presentation findings are closed.

## Final 104-file desktop review

File names below are relative to `docs/testing/screenshots/`. **C** means the actual image was examined in its contact sheet; **N** means it was additionally opened at original resolution; **R** means a targeted replacement was reopened at original resolution. The original contact sheets are retained outside the repository at `/workspace/scratch/a45c91f08e96/desktop-final-contact-sheets/`.

### 1440×900 · light

| Named file | Review method | Verdict and observation |
| --- | --- | --- |
| `home-1440x900-light.png` | C | Pass. Complete hero glyphs and underline; readable actions; balanced paper illustration; public navigation contained. |
| `projects-1440x900-light.png` | C | Pass. One clearly labeled demo project, readable excerpt and technology tags; search and pagination contained. |
| `project-detail-1440x900-light.png` | C + N | Pass. Readable article column, date/tags and separate table of contents; demo qualification is visible. |
| `blog-1440x900-light.png` | C + R | Pass. Readable public prose excerpt with code fences and GFM divider syntax removed; count and pagination remain visible. |
| `article-detail-1440x900-light.png` | C | Pass. Readable heading hierarchy and table of contents; real Mermaid SVG is visible inside the reading column. |
| `markdown-editor-1440x900-light.png` | C | Pass. CodeMirror source, rendered preview and property controls occupy distinct columns without overlap. |
| `dashboard-1440x900-light.png` | C | Pass. Actual metric cards and two demo tasks visible; focus-card text readable; activity heatmap remains contained. |
| `knowledge-1440x900-light.png` | C + N | Pass. Search, filters and three actual question rows visible; bounded category tree; no blank main pane. |
| `active-recall-1440x900-light.png` | C + R | Pass. Question, editor, saved state and answer button with readable Space hint are visible; lower navigation continues below this 900px viewport. |
| `answer-revealed-1440x900-light.png` | C + R | Pass. Expanded reference-answer section begins below the readable toggle; answer/rating content continues below this 900px viewport in normal document flow. |
| `reviews-1440x900-light.png` | C | Pass. Complete title and queue tabs; honest empty queue with a clear next action; no clipped heading. |
| `ocr-upload-1440x900-light.png` | C | Pass. Upload area and real file history readable; full 校对与拆分 action is contained inside the panel. |
| `ocr-correction-1440x900-light.png` | C | Pass. Source image and editable recognized text readable side by side; save, replace and retry controls remain separate. |
| `import-preview-1440x900-light.png` | C | Pass. Batch controls and first editable draft readable; confirmation footer contained; further drafts use document scrolling. |
| `algorithms-1440x900-light.png` | C | Pass. Actual demo row, metadata and edit/favorite actions visible; search and bounded category tree usable. |
| `interviews-1440x900-light.png` | C | Pass. Honest empty state and creation/import actions visible; filters and category tree are reachable on desktop. |
| `long-plans-1440x900-light.png` | C | Pass. One demo plan with real 0/2 tasks and 0% progress; status, priority, edit and task link readable. |
| `short-plans-1440x900-light.png` | C | Pass. Empty short-plan state is explicit; create action visible; counts and selected tab are unambiguous. |
| `tasks-1440x900-light.png` | C | Pass. Two demo task rows, state selectors and edit/delete controls readable; plan filter and view switch contained. |
| `calendar-1440x900-light.png` | C | Pass. Seven weekday columns, current day and month navigation readable; the month grid remains within the content width. |
| `analytics-1440x900-light.png` | C | Pass. Actual zero study/review totals, activity heatmap and content distribution visible; lower charts use document scrolling. |
| `admin-1440x900-light.png` | C | Pass. Core site settings have separate labels and values; save/preview actions visible; file upload controls contained. |
| `privacy-1440x900-light.png` | C | Pass. Module names and permission controls readable; save/preview actions visible; longer list uses document scrolling. |
| `files-1440x900-light.png` | C | Pass. Actual private OCR fixture row, size, references and actions readable; no desktop table truncation. |
| `login-1440x900-light.png` | C + N | Pass. Full labeled login form and primary action visible; two-column introduction remains readable; theme control contained. |
| `command-search-1440x900-light.png` | C | Pass. Search dialog centered over a subdued backdrop; real command entries, active row and keyboard hints readable. |

### 1440×900 · dark

| Named file | Review method | Verdict and observation |
| --- | --- | --- |
| `home-1440x900-dark.png` | C | Pass. Complete hero glyphs and underline; readable actions; balanced paper illustration; public navigation contained. |
| `projects-1440x900-dark.png` | C | Pass. One clearly labeled demo project, readable excerpt and technology tags; search and pagination contained. |
| `project-detail-1440x900-dark.png` | C | Pass. Readable article column, date/tags and separate table of contents; demo qualification is visible. |
| `blog-1440x900-dark.png` | C + R | Pass. Readable public prose excerpt with code fences and GFM divider syntax removed; count and pagination remain visible. |
| `article-detail-1440x900-dark.png` | C | Pass. Readable heading hierarchy and table of contents; real Mermaid SVG is visible inside the reading column. |
| `markdown-editor-1440x900-dark.png` | C + N | Pass. CodeMirror source, rendered preview and property controls occupy distinct columns without overlap. |
| `dashboard-1440x900-dark.png` | C | Pass. Actual metric cards and two demo tasks visible; focus-card text readable; activity heatmap remains contained. |
| `knowledge-1440x900-dark.png` | C | Pass. Search, filters and three actual question rows visible; bounded category tree; no blank main pane. |
| `active-recall-1440x900-dark.png` | C + R | Pass. Question, editor, saved state and answer button with readable Space hint are visible; lower navigation continues below this 900px viewport. |
| `answer-revealed-1440x900-dark.png` | C + R | Pass. Expanded reference-answer section begins below the readable toggle; answer/rating content continues below this 900px viewport in normal document flow. |
| `reviews-1440x900-dark.png` | C | Pass. Complete title and queue tabs; honest empty queue with a clear next action; no clipped heading. |
| `ocr-upload-1440x900-dark.png` | C | Pass. Upload area and real file history readable; full 校对与拆分 action is contained inside the panel. |
| `ocr-correction-1440x900-dark.png` | C | Pass. Source image and editable recognized text readable side by side; save, replace and retry controls remain separate. |
| `import-preview-1440x900-dark.png` | C + N | Pass. Batch controls and first editable draft readable; confirmation footer contained; further drafts use document scrolling. |
| `algorithms-1440x900-dark.png` | C | Pass. Actual demo row, metadata and edit/favorite actions visible; search and bounded category tree usable. |
| `interviews-1440x900-dark.png` | C | Pass. Honest empty state and creation/import actions visible; filters and category tree are reachable on desktop. |
| `long-plans-1440x900-dark.png` | C | Pass. One demo plan with real 0/2 tasks and 0% progress; status, priority, edit and task link readable. |
| `short-plans-1440x900-dark.png` | C + N | Pass. Empty short-plan state is explicit; create action visible; counts and selected tab are unambiguous. |
| `tasks-1440x900-dark.png` | C | Pass. Two demo task rows, state selectors and edit/delete controls readable; plan filter and view switch contained. |
| `calendar-1440x900-dark.png` | C | Pass. Seven weekday columns, current day and month navigation readable; the month grid remains within the content width. |
| `analytics-1440x900-dark.png` | C + N | Pass. Actual zero study/review totals, activity heatmap and content distribution visible; lower charts use document scrolling. |
| `admin-1440x900-dark.png` | C | Pass. Core site settings have separate labels and values; save/preview actions visible; file upload controls contained. |
| `privacy-1440x900-dark.png` | C | Pass. Module names and permission controls readable; save/preview actions visible; longer list uses document scrolling. |
| `files-1440x900-dark.png` | C + N | Pass. Actual private OCR fixture row, size, references and actions readable; no desktop table truncation. |
| `login-1440x900-dark.png` | C | Pass. Full labeled login form and primary action visible; two-column introduction remains readable; theme control contained. |
| `command-search-1440x900-dark.png` | C + N | Pass. Search dialog centered over a subdued backdrop; real command entries, active row and keyboard hints readable. |

### 1920×1080 · light

| Named file | Review method | Verdict and observation |
| --- | --- | --- |
| `home-1920x1080-light.png` | C + N | Pass. Complete hero glyphs and underline; readable actions; balanced paper illustration; public navigation contained. |
| `projects-1920x1080-light.png` | C | Pass. One clearly labeled demo project, readable excerpt and technology tags; search and pagination contained. |
| `project-detail-1920x1080-light.png` | C | Pass. Readable article column, date/tags and separate table of contents; demo qualification is visible. |
| `blog-1920x1080-light.png` | C + R | Pass. Readable public prose excerpt with code fences and GFM divider syntax removed; count and pagination remain visible. |
| `article-detail-1920x1080-light.png` | C | Pass. Readable heading hierarchy and table of contents; real Mermaid SVG is visible inside the reading column. |
| `markdown-editor-1920x1080-light.png` | C | Pass. CodeMirror source, rendered preview and property controls occupy distinct columns without overlap. |
| `dashboard-1920x1080-light.png` | C + N | Pass. Actual metric cards and two demo tasks visible; focus-card text readable; activity heatmap remains contained. |
| `knowledge-1920x1080-light.png` | C | Pass. Search, filters and three actual question rows visible; bounded category tree; no blank main pane. |
| `active-recall-1920x1080-light.png` | C + R | Pass. Question and answer-entry editor visible; primary answer button and Space hint readable; next action separate. |
| `answer-revealed-1920x1080-light.png` | C + R | Pass. Reference answer and four rating actions visible; secondary answer toggle and Space hint readable. |
| `reviews-1920x1080-light.png` | C | Pass. Complete title and queue tabs; honest empty queue with a clear next action; no clipped heading. |
| `ocr-upload-1920x1080-light.png` | C + N | Pass. Upload area and real file history readable; full 校对与拆分 action is contained inside the panel. |
| `ocr-correction-1920x1080-light.png` | C | Pass. Source image and editable recognized text readable side by side; save, replace and retry controls remain separate. |
| `import-preview-1920x1080-light.png` | C | Pass. Batch controls and first editable draft readable; confirmation footer contained; further drafts use document scrolling. |
| `algorithms-1920x1080-light.png` | C + N | Pass. Actual demo row, metadata and edit/favorite actions visible; search and bounded category tree usable. |
| `interviews-1920x1080-light.png` | C | Pass. Honest empty state and creation/import actions visible; filters and category tree are reachable on desktop. |
| `long-plans-1920x1080-light.png` | C + N | Pass. One demo plan with real 0/2 tasks and 0% progress; status, priority, edit and task link readable. |
| `short-plans-1920x1080-light.png` | C | Pass. Empty short-plan state is explicit; create action visible; counts and selected tab are unambiguous. |
| `tasks-1920x1080-light.png` | C + N | Pass. Two demo task rows, state selectors and edit/delete controls readable; plan filter and view switch contained. |
| `calendar-1920x1080-light.png` | C | Pass. Seven weekday columns, current day and month navigation readable; the month grid remains within the content width. |
| `analytics-1920x1080-light.png` | C | Pass. Actual zero study/review totals, activity heatmap and content distribution visible; lower charts use document scrolling. |
| `admin-1920x1080-light.png` | C + N | Pass. Core site settings have separate labels and values; save/preview actions visible; file upload controls contained. |
| `privacy-1920x1080-light.png` | C | Pass. Module names and permission controls readable; save/preview actions visible; longer list uses document scrolling. |
| `files-1920x1080-light.png` | C | Pass. Actual private OCR fixture row, size, references and actions readable; no desktop table truncation. |
| `login-1920x1080-light.png` | C | Pass. Full labeled login form and primary action visible; two-column introduction remains readable; theme control contained. |
| `command-search-1920x1080-light.png` | C | Pass. Search dialog centered over a subdued backdrop; real command entries, active row and keyboard hints readable. |

### 1920×1080 · dark

| Named file | Review method | Verdict and observation |
| --- | --- | --- |
| `home-1920x1080-dark.png` | C | Pass. Complete hero glyphs and underline; readable actions; balanced paper illustration; public navigation contained. |
| `projects-1920x1080-dark.png` | C + N | Pass. One clearly labeled demo project, readable excerpt and technology tags; search and pagination contained. |
| `project-detail-1920x1080-dark.png` | C | Pass. Readable article column, date/tags and separate table of contents; demo qualification is visible. |
| `blog-1920x1080-dark.png` | C + R | Pass. Readable public prose excerpt with code fences and GFM divider syntax removed; count and pagination remain visible. |
| `article-detail-1920x1080-dark.png` | C + N | Pass. Readable heading hierarchy and table of contents; real Mermaid SVG is visible inside the reading column. |
| `markdown-editor-1920x1080-dark.png` | C | Pass. CodeMirror source, rendered preview and property controls occupy distinct columns without overlap. |
| `dashboard-1920x1080-dark.png` | C | Pass. Actual metric cards and two demo tasks visible; focus-card text readable; activity heatmap remains contained. |
| `knowledge-1920x1080-dark.png` | C | Pass. Search, filters and three actual question rows visible; bounded category tree; no blank main pane. |
| `active-recall-1920x1080-dark.png` | C + R | Pass. Question and answer-entry editor visible; primary answer button and Space hint readable; next action separate. |
| `answer-revealed-1920x1080-dark.png` | C + R | Pass. Reference answer and four rating actions visible; secondary answer toggle and Space hint readable. |
| `reviews-1920x1080-dark.png` | C + N | Pass. Complete title and queue tabs; honest empty queue with a clear next action; no clipped heading. |
| `ocr-upload-1920x1080-dark.png` | C | Pass. Upload area and real file history readable; full 校对与拆分 action is contained inside the panel. |
| `ocr-correction-1920x1080-dark.png` | C + N | Pass. Source image and editable recognized text readable side by side; save, replace and retry controls remain separate. |
| `import-preview-1920x1080-dark.png` | C | Pass. Batch controls and first editable draft readable; confirmation footer contained; further drafts use document scrolling. |
| `algorithms-1920x1080-dark.png` | C | Pass. Actual demo row, metadata and edit/favorite actions visible; search and bounded category tree usable. |
| `interviews-1920x1080-dark.png` | C + N | Pass. Honest empty state and creation/import actions visible; filters and category tree are reachable on desktop. |
| `long-plans-1920x1080-dark.png` | C | Pass. One demo plan with real 0/2 tasks and 0% progress; status, priority, edit and task link readable. |
| `short-plans-1920x1080-dark.png` | C | Pass. Empty short-plan state is explicit; create action visible; counts and selected tab are unambiguous. |
| `tasks-1920x1080-dark.png` | C | Pass. Two demo task rows, state selectors and edit/delete controls readable; plan filter and view switch contained. |
| `calendar-1920x1080-dark.png` | C + N | Pass. Seven weekday columns, current day and month navigation readable; the month grid remains within the content width. |
| `analytics-1920x1080-dark.png` | C | Pass. Actual zero study/review totals, activity heatmap and content distribution visible; lower charts use document scrolling. |
| `admin-1920x1080-dark.png` | C | Pass. Core site settings have separate labels and values; save/preview actions visible; file upload controls contained. |
| `privacy-1920x1080-dark.png` | C + N | Pass. Module names and permission controls readable; save/preview actions visible; longer list uses document scrolling. |
| `files-1920x1080-dark.png` | C | Pass. Actual private OCR fixture row, size, references and actions readable; no desktop table truncation. |
| `login-1920x1080-dark.png` | C | Pass. Full labeled login form and primary action visible; two-column introduction remains readable; theme control contained. |
| `command-search-1920x1080-dark.png` | C | Pass. Search dialog centered over a subdued backdrop; real command entries, active row and keyboard hints readable. |

## Interpretation and limits

This review confirms the named viewport states, their visible layout, and the corrections above. It is not a claim that screenshots alone prove editing, authorization, FSRS scheduling, OCR accuracy, persistence, keyboard behavior, or all accessibility requirements. Those properties have separate test reports and traces. The matrix uses demo/empty states where that is the actual database state; populated-plan, conversion, CRUD, and task-progress interactions are demonstrated by the separate real UI flows.

The initial automatic overflow checks passed even when the earlier main pane was visually blank and the OCR action was internally clipped. Those rejected frames are retained and explicitly separated from the corrected evidence. Similarly, a small contact-sheet rendering can make fine typography appear clipped; any suspected defect is checked in the original-resolution image before being classified.

## Reviewed file fingerprints

SHA256 identifies the final 104 files examined here, including the 12 reopened replacements. These fingerprints describe screenshot evidence, not the original run’s later-modified path contents.

<details>
<summary>104 screenshot SHA256 fingerprints</summary>

| File | SHA256 |
| --- | --- |
| `home-1440x900-light.png` | `7a80b52e4a9b9eb824d063f3a9dfb4c86aaf1fb27b921c08d2064bdd8e6d386b` |
| `projects-1440x900-light.png` | `3743ce2f12f2d99e658d2aa7fba650241b2cb01d78870279c03db0a05220eade` |
| `project-detail-1440x900-light.png` | `c77c29b9f6eb6b2091c7f43d3a73445d58628920bafae549565d9b38a154bcc8` |
| `blog-1440x900-light.png` | `3aa495c997a442d1f467c7d540022111cebb7c6f6292f87441f68015dd576dbc` |
| `article-detail-1440x900-light.png` | `f1872579c640bae2a154110a6c1549824f67301acfefca37629e4707b00f3d2b` |
| `markdown-editor-1440x900-light.png` | `59e0955dd0ca5a9e2deeb5f53c09731b1ecbfb921a7ba4f7319165eb3256c5cc` |
| `dashboard-1440x900-light.png` | `502f9bcd74af15e6f7ba9307f2f25041818e38d3e9d6bcd1a9f4488547bf5e36` |
| `knowledge-1440x900-light.png` | `7f19a68b09154f7d462a7efc393b45dfbc038b75e7400e4e8648b3ccb0480ff8` |
| `active-recall-1440x900-light.png` | `e041c3239daeb1470f73c38ec7a6243e9b70f8c535b8e597a44a51170ea22588` |
| `answer-revealed-1440x900-light.png` | `5691c8154b2a75fa2d5b524bfb0ab477950d22724a837f84a752cdbda66bf07b` |
| `reviews-1440x900-light.png` | `3f493120e7ea228de975bc66de02dbff6f3d231dae5a728888255d6e7642af0c` |
| `ocr-upload-1440x900-light.png` | `6b683fe335a2ed9a91337b7ea310a4b5022c7b44d890018d852cf6f302a2cef8` |
| `ocr-correction-1440x900-light.png` | `6a7a2d76f96f9cd8acbcf9c9569f62e162302c058cc5ee4cd4787222a7bf6386` |
| `import-preview-1440x900-light.png` | `874e568b58d7870f38786ce3eff509ae36377869c382dff80fbf7c04df161008` |
| `algorithms-1440x900-light.png` | `c4f34645bc6974c7087b4579b2b8f761e1e8d59b009537b34e2ddadd6feb2ec3` |
| `interviews-1440x900-light.png` | `70b828a0afb82d302528ff57f2529facb57dce3f28b6d46a4633f010ca299740` |
| `long-plans-1440x900-light.png` | `1083177cec477055413210575ad872d471a7dac6c49b7f7579117cd6752a2db4` |
| `short-plans-1440x900-light.png` | `8b0ae5106df33a2f2e47a9da802a89338c8a7774be6c899c88e319de16fe84bb` |
| `tasks-1440x900-light.png` | `cdfcffb99abb747bac7ba8be587bfd92baccc3fe56e595eb6cb6e2ed3ad582d6` |
| `calendar-1440x900-light.png` | `31d60b07a728ffb3a184e7626937b0d8df4f2653a034cbe4eb3a42c03dfd93bd` |
| `analytics-1440x900-light.png` | `e0ea4916b99520649267486d079d320b815a247b257f00e96eaffba116466bcd` |
| `admin-1440x900-light.png` | `07354cc368452bd7a5260aa8ca5e39a95ac110828d741fa030888c8c89797e04` |
| `privacy-1440x900-light.png` | `718b7525d3ddf51af08b5d7b126fd90e82b462c1cefafb8fdf074d6d92cb79f0` |
| `files-1440x900-light.png` | `7fdf67c58810960b135ef3e5134f43a0979e0970b15e2f3f6b658db6f9d9aba3` |
| `login-1440x900-light.png` | `061788747380b070dc5a7db3a7c57b3e177350f4bab1c11f0fd55fa4a2928ef9` |
| `command-search-1440x900-light.png` | `870c664dd672de390c05a43d7907e012d07daaf97b2f242bbd9e9eade337881c` |
| `home-1440x900-dark.png` | `ba561578749049d8aecfb6c4939b327aa58e884e345571899f38f9c215974957` |
| `projects-1440x900-dark.png` | `f063e6ab7e37942233a4395b94863cc18c7480e4d73d779df0dc093e4119a32f` |
| `project-detail-1440x900-dark.png` | `2da950486703fcde1b45e42622ad2701733c832bffd85efdc73902cfacb25c27` |
| `blog-1440x900-dark.png` | `5329a2c6dbaf54763a71f998284b88dac245c620edac05980db99f04786c5e3b` |
| `article-detail-1440x900-dark.png` | `54ac9e788b31ce956313581edd2be7d38b30cc59e188b506d933fa950b60c27d` |
| `markdown-editor-1440x900-dark.png` | `a9f96b91ff353d8bf1cf08bbaef83e7c7f308477e0a8df21fa3c26310caeaa8a` |
| `dashboard-1440x900-dark.png` | `3bb7fbae7d3212345eef0b89edf02fe349c3998b86f7ac05cf233c111157a571` |
| `knowledge-1440x900-dark.png` | `35e02e68a18487eaa1986cf404395d8061af966c572496b701c25f6e068f5cb3` |
| `active-recall-1440x900-dark.png` | `1128ebf1e3aa4a07fa501245abbd4aa38020565adbfdd22a1ef1a3491c5ba8dd` |
| `answer-revealed-1440x900-dark.png` | `d4b51be8e58917703ab954c9c4f34d1745c81c11e1889a896704444e2c169027` |
| `reviews-1440x900-dark.png` | `9a6dc2cb5fd0757306d67e4c328f1474d668f02047c879af1ca5a1d2cc3a89f8` |
| `ocr-upload-1440x900-dark.png` | `66fc3f9230e58ba041bbd794dd7c5ce32fbc481522087ea256a74265e7744955` |
| `ocr-correction-1440x900-dark.png` | `f629f6aaab218265175cce5273b0b3ab5e69a0b6c719126bd67ffcad7ed5ba98` |
| `import-preview-1440x900-dark.png` | `27f205a10a51ce88d795412123732aaf32a3143b7eae4cf51e3ab67afe165c44` |
| `algorithms-1440x900-dark.png` | `0a3c048407feba267d07e71f4be4b8ba43e35623f94b7b19fd2952b6f4bf2865` |
| `interviews-1440x900-dark.png` | `6e4cac11ebf8a48bf5ccacfd603594110a82f60aa9884700e1d3b2404219a363` |
| `long-plans-1440x900-dark.png` | `dd2cc900bf32def7516cd2f21f064d97fb611f318b2bdbc8018d989afdad564e` |
| `short-plans-1440x900-dark.png` | `733a83e7ed1caec36142cf384dd3fa218621fdebadec99e49de6a8cc9825d69e` |
| `tasks-1440x900-dark.png` | `3d97e71fae5132f9d6508a8a64f6b5223cf66bbdc94cb8072af8154f9fa1a597` |
| `calendar-1440x900-dark.png` | `f498e09182889c7ac1b2f2d6c5e3f46e819d393de1225ab3ad6269a79bb04b1a` |
| `analytics-1440x900-dark.png` | `a403f7c9faa8408bc686f2ea3b74a23ee418581c402bed6b11215d28f2d543ef` |
| `admin-1440x900-dark.png` | `f40944fb27074b25ff4f89db9782a03839a116c9d8e3d7204ff48ed04b21174d` |
| `privacy-1440x900-dark.png` | `7938138698c0b8c0d60d240cdfec4125b0e345a25a37b7dd308c65eaa607a51e` |
| `files-1440x900-dark.png` | `cd94fbbbfc9d4450037f17e8a6211cb9d34add0d27285b3deb2f72725d63619b` |
| `login-1440x900-dark.png` | `66f8ae0c08bd63d37a418b8a498da46e876f3c4b98b8f53c3f544a308da17804` |
| `command-search-1440x900-dark.png` | `0e02846b9d623c64c3ea3f51aebf87e66b2de1cbbe9deb64258e2b8035383555` |
| `home-1920x1080-light.png` | `6c2b32f882a0b8b760b6d9eec10c5b0d7cb63e37298b9c5ee375f07191f9309f` |
| `projects-1920x1080-light.png` | `f59084bf25ef032c360147d1f3666e48734c19e8b6e1ed764367a557c2208b73` |
| `project-detail-1920x1080-light.png` | `34488a72275279333c30c7ac1cfe805977337c66d20ad4a7ee93618f0a591eeb` |
| `blog-1920x1080-light.png` | `f9b2066cfd5e44c24e6058dec4ef046a3383f0b45d4a5c2bf8b328140201c28a` |
| `article-detail-1920x1080-light.png` | `493ce260555b56f1649a0605b7870ae2ce03a83367067f13454e6ba07c59e46d` |
| `markdown-editor-1920x1080-light.png` | `1021c72b4810dd097b7ef0acd4115e92af95fb781a28015e0ee70cca4c922705` |
| `dashboard-1920x1080-light.png` | `022f085e65800d81572fb592ce0a1863dcaffcd68815dd4066ad5d91142abf75` |
| `knowledge-1920x1080-light.png` | `565f3651785ffb0b9ffa1c8efd207cdc4677ebcf6a7a3d803cc70562206c4b2e` |
| `active-recall-1920x1080-light.png` | `07487c3858b596a719632af3c984a29732dd8bbea41e7ae67bba2bd0123c5a33` |
| `answer-revealed-1920x1080-light.png` | `cfea7c534b3a237776332f197e8a39ee36953afebe214d56476648d1d37fba9c` |
| `reviews-1920x1080-light.png` | `7cca1684bdf84e648f3e7b4aa49e9fb4545ec0e9536e6049606feeff64171e04` |
| `ocr-upload-1920x1080-light.png` | `62f53837e691af9a802ebe1952666ef686e7037df70d1d5a90b912062f1235b4` |
| `ocr-correction-1920x1080-light.png` | `db4d018bd67274628b847b01f1a0dd19e516fb9bb6f9297bad21176ec8db55e2` |
| `import-preview-1920x1080-light.png` | `d1ed4b977cb9cd74a60fb9d1529bda39aec2a0666adc455a133cd68f8883dd7b` |
| `algorithms-1920x1080-light.png` | `36e6ee4a215adf5a2bc81f1467168652867b067600472d14df246e600c941f3c` |
| `interviews-1920x1080-light.png` | `a90bdadaa253e4aec5a37ca124a4fb7e350814f84c1c5b8a02545e3182806c44` |
| `long-plans-1920x1080-light.png` | `605a507805dada9583fe59f2aa8b1cf6f7d3ad7ee34eebaa168610d26f1a4e5c` |
| `short-plans-1920x1080-light.png` | `9cdd5dfd262f3c1281533d7fd5ebdbd181f5079b8664b6e805679ec0f32daceb` |
| `tasks-1920x1080-light.png` | `8f2e836f9f35e2c58abc2a8ef738b30f0f7e7c1fc099ebd2d74159da41338605` |
| `calendar-1920x1080-light.png` | `177e6a08ab9ff9fb785b4d8c768f94024f1855e1814e6358156f4acf3dde984e` |
| `analytics-1920x1080-light.png` | `990e811758280f00cffeb76977fed37898af0e8a6159f85857a87b08d707c52b` |
| `admin-1920x1080-light.png` | `bd8b9daa54a8450c4ca1458e710e9adbfc5a8a65ce925c585786f170851b250a` |
| `privacy-1920x1080-light.png` | `ee52cf1e6dce61d36b5b9905f9b2f55651e9980b44d56aed6ebf92bf8f96bd40` |
| `files-1920x1080-light.png` | `e963cad91148600ac742faf1d77e96bd62500aa6d1e764d47629c5301a2760e5` |
| `login-1920x1080-light.png` | `823544992eaa62df9211671ca3f80f7f6d8d39b626aace3aff72cba8c41488bd` |
| `command-search-1920x1080-light.png` | `5517ae95ec0747e66b0b19e18245041140d3fa9daadf06891cb006b42f1866f7` |
| `home-1920x1080-dark.png` | `1d600afcd96d4f8206c17b58dea7e7d3776c942e294837525e87f287fceccd47` |
| `projects-1920x1080-dark.png` | `abd4563a1727ab3de5b0b3c5d0ad95ab3ef566ba99cebcaf0b959afe6021ebaa` |
| `project-detail-1920x1080-dark.png` | `fcc7890606e7f3aed80d5062ffe3fe25ad5ed415070b198cba2c15d13244ae98` |
| `blog-1920x1080-dark.png` | `50ed329316cb9735580a252496c74dffdb8a5292dd7faf253e4ad25b6b681bb3` |
| `article-detail-1920x1080-dark.png` | `ab6382e4039225038459b484494cde02f8a12c58f8c5b1a36e71941c0316e3aa` |
| `markdown-editor-1920x1080-dark.png` | `3c88c216619fac866e080ec5af2d681ebd96484588ed666f20e335780ad061e7` |
| `dashboard-1920x1080-dark.png` | `d3d2f7703ad664048223f392f063d5340895646cb4e38a7bc2577089339dd2db` |
| `knowledge-1920x1080-dark.png` | `c9bfb0fa12c3bc437b37fb87d42b3213187ca27a7051e82c94218380d06a383b` |
| `active-recall-1920x1080-dark.png` | `0128bb7fc427189ebd1b4836b8312a8385af45cc85dfa032a2b6cdcd06b68171` |
| `answer-revealed-1920x1080-dark.png` | `2f1391e1fc98ac8df94d9cbbff170b1204122361099be309ffd0570703c01e10` |
| `reviews-1920x1080-dark.png` | `f653d11ec5d1caccd68a8bcabfe533c37dd53ee0063cd4916072756d4c78eadf` |
| `ocr-upload-1920x1080-dark.png` | `70f84348737ba08999e92a2368175ce4ac73b1662ebb1c3c475de1a1f7f7ed63` |
| `ocr-correction-1920x1080-dark.png` | `f1ce1276af3c6b6597747c3606c064e8f9746ad3fdf751d757e6aaf99220289b` |
| `import-preview-1920x1080-dark.png` | `736c51460ece83dad1255a859b407bcb366033bb9194eb2e7a10a55213888852` |
| `algorithms-1920x1080-dark.png` | `ddd20c1251b7eff5f73a971be0d40d0d75b940e3ca147ad7064ad93edaaace94` |
| `interviews-1920x1080-dark.png` | `85e10ef12543a1d7f9d06838e301129ece63851dbb63521825b2c3d55fca8ec8` |
| `long-plans-1920x1080-dark.png` | `f53476e5478f9e8155a166408feca47b0650bb93158ed8b45a1cdcd9fe9cabec` |
| `short-plans-1920x1080-dark.png` | `cba62e7ae9794b1c469874f8ebcfa99422a22b7eabaefdc549262474e576f2d0` |
| `tasks-1920x1080-dark.png` | `262e6952ee63bc04de5020dbc58e73102302f257974d675f847125c76229ee09` |
| `calendar-1920x1080-dark.png` | `d8efba30bf9f2c44dda723dbde83d990e2533ee255ac30b23bc50be297dbbd23` |
| `analytics-1920x1080-dark.png` | `64a79aa453f7530fb392ea26c6a09dc65b4383fdf5f5e80c935bcf0f83000017` |
| `admin-1920x1080-dark.png` | `32e9b24c22a16b5e441abd19cb0e63b94579ed171282b468427ec15783966eb4` |
| `privacy-1920x1080-dark.png` | `01ee1eff13195dc4470ae2b5c78644d8f266788aef90c436b2a86a08e3c04d39` |
| `files-1920x1080-dark.png` | `1e6bb5cd64d4ffcc3ff87c110cd6b4458df287a01db21df8d5aa7ad5b4540e73` |
| `login-1920x1080-dark.png` | `ccaf6639c2a98786e706f5650587b8c846ccd2264a88aebd9779949ac47d756f` |
| `command-search-1920x1080-dark.png` | `25a3d6ddff5854dccbee89f2e65be2f4cb318911ddeab72258ebf952e212e465` |

</details>
