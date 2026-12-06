# Original document fixtures

Every document in `generated/` is synthetic and created by this project's
`make_ocr_fixtures.py`. They contain original short questions, example answers,
or deliberately malformed test bytes. They contain no personal uploads, copied
question banks, user accounts, credentials, or model weights.

The small generated files are committed so Playwright can run independently of
pytest. The pytest `materials` fixture generates a separate set in a temporary
directory: running backend tests **does not** populate this directory for E2E.

## Regenerate

```bash
# Debian / Ubuntu / WSL
sudo apt-get install fonts-noto-cjk
.venv/bin/python tests/fixtures/make_ocr_fixtures.py
```

The generator also recognizes macOS's existing PingFang font or WSL's mounted
Microsoft YaHei font. Fonts themselves are not copied into the repository.
ReportLab uses `invariant=1`, fixing metadata timestamps and document IDs;
repeated generation with the same dependencies/font is byte-for-byte stable.
Platform font rendering can still vary, so cross-platform tests assert document
structure and recognized content rather than identical binary hashes.

| File | Intended case |
| --- | --- |
| `review-spread.pdf` | Two pages of original text with a split question stem, separate answer and unanswered second question. |
| `native.pdf` | Valid PDF with an English text layer; native extraction should avoid OCR. |
| `scan.pdf` | An original Chinese/English question image embedded in a PDF; real OCR is necessary. |
| `multi-page.pdf` | Native first page plus scanned second page; page-specific extraction and retry. |
| `hybrid-page.pdf` | Native text, a screenshot nested in a translated PDF form, a partial search layer, and a scanned answer on the next page. |
| `illustrated-answer.pdf` | A blank vector grid beside encoded text and two mixed vector-raster pictures on the answer page. |
| `mixed-questions.png` | Numbered Chinese/English/C++ questions, saved as a real PNG. |
| `mixed-questions.webp` | The same original image encoded as WebP, validating actual format support. |
| `chinese.png` | Chinese-only question and answer. |
| `low-quality.jpg` | Real JPEG with blur, reduced contrast, and compression. |
| `rotated.png` | Actual 180° rotation, validating direction and paragraph order. |
| `numbered.md` | Original editable Markdown with numbered questions. |
| `corrupt.pdf` | Invalid PDF object graph, rejected at upload validation. |
| `damaged-content.pdf` | Readable PDF object graph with a truncated text stream; real extraction fails, retry remains available, and manual recovery can proceed. |

The malformed fixtures are intentionally retained. Removing them would hide
the upload-rejection and recoverable-worker-failure scenarios. The OCR tests
always invoke the installed local CPU engine; expected substrings are test
assertions and are never used to replace recognition output.
