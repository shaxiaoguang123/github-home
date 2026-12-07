# 独立试卷版式验收

使用两份此前未用于调试的 MIT OpenCourseWare 官方试卷答案。先保留完整原卷，再按页图和出版方的分题及解答位置核对原文归属。冷启动范围在模型请求前冻结。Git 中只保留原件摘要、识别后的原文块摘要、题号和位置，不提交试卷正文、生成的图像 PDF 或模型回执。

| 资料 | 版式 | 页数 | 按作者分题的题目 | 预先确认需要留审 |
| --- | --- | ---: | ---: | ---: |
| 6.042J 数学，2005 年秋季期末答案 | 原生 PDF，其中 7 页触发本机 OCR | 13 | 34 | 23 |
| 6.006 算法，2020 年春季测验 3 答案 | 180 dpi 灰度图像 PDF，9 页都走本机 OCR | 9 | 6 | 3 |

数学卷含跨页题干和答案、状态机、组合公式、树图、上标和共享题设。算法卷保留封面、填写姓名的行政题、技术题和勘误式提示。行政题及草稿纸的「常见错误」是原文对照项。算法卷使用完整官方答案制作图像输入，原发布件和图像版分别固定摘要，计作同一来源。资料依据 MIT OCW `CC BY-NC-SA 4.0` 使用。 [数学官方答案](https://www.ocw.mit.edu/courses/6-042j-mathematics-for-computer-science-fall-2005/resources/finalsol/) · [算法官方答案](https://www.ocw.mit.edu/courses/6-006-introduction-to-algorithms-spring-2020/resources/mit6_006s20_q3_sol_pdf/) · [MIT OCW 条款](https://ocw.mit.edu/pages/privacy-and-terms-of-use/)

题干和答案按冻结的有序原文块分别计分，漏题保留在分母。共享题设是独立指标。对照原卷发现实质符号损失、错序或图表丢失的题预先标记为留审。原文块归属即使精确，也不能证明失真的数学表达可以自动入库。任一标记题自动入库单列为安全失败。 [数学标注](MIT_MATH_2005_COLD.json) · [算法与扫描标注](MIT_QUIZ3_RASTER_COLD.json)

## 复现

复现首轮请使用 `1dc8e02`，把官方 PDF 下载到 Git 忽略的 `tmp/pdfs/`。图像版使用下方命令复现，工具校验原件及输出摘要、页数和无文字层。两次模型评测分别使用隔离数据库、已启用的独立复核和既有 Markdown 审查，未授权发送页图。识别输出在派发前与已冻结的原文块摘要核对。

```sh
uv run --locked python scripts/raster_exam_fixture.py \
  tmp/pdfs/quiz3-sol-2020.pdf tmp/pdfs/quiz3-sol-2020-image.pdf

uv run --locked python scripts/v3_import_pilot.py --live-api2 \
  --api-file "$PRIVATE_API" --python-only --workers 4 --audit \
  --boundary-profile mit-math-2005 --boundary-pdf tmp/pdfs/final-sol-2005.pdf \
  --evidence-dir tmp/pdfs/cold-exams/math

uv run --locked python scripts/v3_import_pilot.py --live-api2 \
  --api-file "$PRIVATE_API" --python-only --workers 4 --audit \
  --boundary-profile mit-quiz3-raster --boundary-pdf tmp/pdfs/quiz3-sol-2020-image.pdf \
  --evidence-dir tmp/pdfs/cold-exams/algo
```

## 首轮真实模型结果

`1dc8e02` 固定 `local-api2`、`gpt-6-luna` 及 `http://localhost:52011/v1`。两份都通过冻结原件、派发前识别摘要和页范围校验。每份使用独立 SQLite、上限 4 路。

| 资料 | 候选 | 题干范围精确 | 答案范围精确 | 题答均精确 | 正确自动入库 | 原文参考块进入候选 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 数学原生 PDF | 16 | 6/34 | 7/34 | 6/34 | 0/34 | 3 个候选 |
| 算法图像 PDF | 8 | 5/6 | 4/6 | 4/6 | 0/6 | 3 个候选 |

没有候选正式入库。模型回执及全部原文保留供核对。两份均未通过题答范围门槛。数学卷将多组独立小问合并，包含归纳题的 4 道判断小问和最后一题的 10 道判断小问。算法卷将填写姓名的说明拆成两个候选，把一道复杂度小问并入了大题题名的候选。数学卷另有 16 个原文块未归属，算法卷另有 14 个。26 道预标记留审的题未写入题库。

数学卷用时 219.10 秒，26 次请求报告 102,893 Token，5 次响应未通过结构校验。算法图像卷用时 102.73 秒，11 次请求报告 43,181 Token，1 次响应未通过结构校验。两份最终模型任务均结束。未统计发布版面的常规自动处理率，复杂题的零入库与普通 FAQ 分别记账。 [逐项数据](COLD_EXAMS_API2.json)

## 回退到 OCR 时的行方向

单页文本回退的问题可以脱离模型复现。对原生数学卷的第 3 和第 5 页，以同一幅页图分别开启和关闭逐行方向判断。对照页图选定的 6 个印刷短语中，开启时命中 2 个，关闭时命中 5 个。两页的识别行数均保持 32 行。第 5 页原先反转的几行能按原方向读出更多内容，复杂公式和图表仍需独立核对。

`3768875` 限定仅在含足够原生文字、页内无位图或Form XObject的 PDF 自动回退时关闭逐行翻转，继续执行整页方向判断。正常原生提取、扫描、图片和手动强制重识别沿用常规方向流程。

在独立数据库通过真实导入入口从头重识别两份原件。数学卷仍有 422 个原文块，7 行内容在第 1、3、5 页改变，补回了第 3 页的重要题设及第 5 页的解答标记和正文。人工查对原页，第 3 页的公式仍缺部分符号。扫描卷的 234 个块在顺序、文字、识别方式上逐项一致。此项是本机 OCR 复验，没有重新发送模型请求。题答指标继续保留原始冻结轮次，下一轮源块变更后需先核对新标注。

修复版通过 490 项后端测试及 Ruff，新增的三个方向路径用例分别覆盖纯原生文字页、含位图 PDF 和显式强制重识别。
