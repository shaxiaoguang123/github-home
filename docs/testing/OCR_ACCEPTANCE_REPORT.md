# OCR 与导入验收报告

执行日期：2026-11-28。识别使用实际 RapidOCR / ONNX Runtime CPU，没有固定响应、图片文字替换、远端 OCR 或大语言模型。

## 材料与复现

测试材料全部由本项目原创生成：`tests/fixtures/make_ocr_fixtures.py`。包含英文原生 PDF、中英文编号题 PNG/WebP、纯中文图片、扫描 PDF、原生与扫描混合两页 PDF、低质量 JPEG、180°图片、Markdown 和两种损坏 PDF。TXT 由测试直接生成。生成器使用本地 Noto Sans CJK 字体；材料不是用户真实面试资料，可以公开用于回归，详见 [材料说明](../../tests/fixtures/README.md)。

```bash
.venv/bin/python tests/fixtures/make_ocr_fixtures.py
.venv/bin/pytest -q backend/tests/test_imports.py --tb=short
```

最终全后端验收命令 `.venv/bin/pytest -q backend/tests --tb=short` 的结果为 **66 passed，0 failed，0 skipped，32.91 s**，其中 `test_imports.py` 的 **19 个导入测试全部通过，8 个 `ocr` 标记用例是真实 CPU OCR**。独立安全测试另有一个真实极端页面 OCR 用例。完整分组见 [BACKEND_TEST_REPORT.md](BACKEND_TEST_REPORT.md)。测试运行只有 Starlette TestClient 的 httpx 弃用提示，没有静默跳过。

## 真实文件处理记录

下列是独立验收运行实测，单位秒。它们是小型原创样本，不能当作任意复杂文档的速度/准确率保证。完整文本、文字块四点坐标与置信度保存在 [OCR_ACCEPTANCE_RESULTS.json](OCR_ACCEPTANCE_RESULTS.json)。

| 文件 | 页数 | 实际提取方式 | 耗时 | 状态 |
| --- | ---: | --- | ---: | --- |
| native.pdf | 1 | native-pdf | 0.542 | ready |
| mixed-questions.png | 1 | rapidocr-cpu | 1.360 | ready |
| chinese.png | 1 | rapidocr-cpu | 0.955 | ready |
| scan.pdf | 1 | rapidocr-cpu | 1.101 | ready |
| multi-page.pdf | 2 | native-pdf, rapidocr-cpu | 0.976 | ready |
| low-quality.jpg | 1 | rapidocr-cpu | 0.650 | ready |
| rotated.png | 1 | rapidocr-cpu | 1.810 | ready |
| numbered.md | 1 | text | 0.008 | ready |

原生 PDF 使用 pypdf，扫描/图片使用 RapidOCR。混合 PDF 的第一页为 `native-pdf`，第二页为 `rapidocr-cpu`，验证不是整份 PDF 无差别重复 OCR。识别过程保留每条低置信度文字，页面平均置信度只是辅助，不能代替人工校对。

## 发现并修复

**倒置页面的段落顺序。** 初次测试中，文本行方向分类能读出 180°文字，但整页排序仍然从倒置图的上方向下，导致问题与答案顺序颠倒。现在先基于真实文字行方向票数判断整页 180°，旋转页面后再识别与输出同一坐标系的预览。回归用例验证 `rotation==180` 且首行回到第1题。没有用预先准备的正确文本修补结果。

**字符歧义真实保留。** 混合图片的一处 `RAII` 被识别成 `RAlI`；扫描版本和低质量样本该处不同。输出保留原结果和置信度，用户可在校对阶段修正。系统没有宣称100%准确，也没有按题目关键词硬编码校正。

**取消竞态。** 每页 checkpoint 用状态条件更新，避免取消操作与处理完成交错时把 cancelled 覆盖为 ready。进程文件锁保证默认单 worker，原子领取 queued 任务；异常退出的 processing 任务在重启后重新排队。

**失败后的手工恢复。** 原创 `damaged-content.pdf` 的对象图可读，但文字流被故意截断，实际触发 `PdfStreamError`。测试验证状态为 failed、源附件仍可读、重试仍可执行，并可手动校对后保存为私有笔记。前端相应用例修复了无完成页面时编辑文本读取错误页码键的问题。

**来源与技术标题。** 手工拆题传递当前页码，第二页不会被误记为第一页；重复题判断保留 `+`、`#`，避免 C、C++、C# 被视作相同题目。真实测试验证可明确更新已有 C++ 题目、保留两份来源附件，而不增加重复记录。

**资源边界。** PDF 按页限制 200 页；上传50MB；预览最长边2200px；每份导入预览总大小128MB；worker日志2MB轮转、保留2份。无效尺寸显式失败；自定义正则有0.2s超时。失败保留原附件与已完成结果，支持重新排队。

## 入库与权限验收

- 用户确认前只写 ImportJob 的校对/草稿，题库没有新增内容。
- 正式确认在单事务中写内容、版本、附件引用、搜索索引和审核记录。
- 中途存在无效分类时整批回滚，不留半份题库。
- 重复确认同一任务返回相同 result_ids；重复文件按 SHA-256 返回已有导入任务。
- 预览草稿可编辑、排序、合并/拆分/删除、设置分类/标签/难度；重复题可跳过或显式更新。
- 新内容默认私有且为草稿；原始附件和页预览不随题目公开而自动开放。
- 匿名请求导入列表/页图失败，原图不是放在无鉴权的静态目录。
- 手动校对保留原始识别文本；原生文本与 OCR 方式在界面分别标注。

## 边界

复杂双栏、跨页表格、任意倾斜、手写、数学公式可能需要人工整理。自动方向处理覆盖 EXIF 与已验收的180°情形；不承诺90°旋转与透视矫正。取消会在页边界生效，正在进行的单页推理不会被破坏。上述不是可随意省略的占位功能，而是当前识别算法与测试材料的明确适用范围。

浏览器上传—校对—预览—入库的操作验收由 `BROWSER_TEST_REPORT.md` 记录；本文件不把后端测试代称为浏览器通过。`frontend/src/test/import.test.tsx` 的 5 个组件用例只验证校对状态和请求负载，使用明确的 API/编辑器替身，不能代称真实 OCR。
