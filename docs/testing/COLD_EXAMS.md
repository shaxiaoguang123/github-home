# 独立试卷版式验收

使用两份此前未用于调试的 MIT OpenCourseWare 官方试卷答案。先保留完整原卷，再按页图和出版方的分题及解答位置核对原文归属。冷启动范围在模型请求前冻结。Git 中只保留原件摘要、识别后的原文块摘要、题号和位置，不提交试卷正文、生成的图像 PDF 或模型回执。

| 资料 | 版式 | 页数 | 按作者分题的题目 | 预先确认需要留审 |
| --- | --- | ---: | ---: | ---: |
| 6.042J 数学，2005 年秋季期末答案 | 原生 PDF，其中 7 页触发本机 OCR | 13 | 34 | 23 |
| 6.006 算法，2020 年春季测验 3 答案 | 180 dpi 灰度图像 PDF，9 页都走本机 OCR | 9 | 6 | 3 |

数学卷含跨页题干和答案、状态机、组合公式、树图、上标和共享题设。算法卷保留封面、填写姓名的行政题、技术题和勘误式提示。行政题及草稿纸的「常见错误」是原文对照项。算法卷使用完整官方答案制作图像输入，原发布件和图像版分别固定摘要，计作同一来源。资料依据 MIT OCW `CC BY-NC-SA 4.0` 使用。 [数学官方答案](https://www.ocw.mit.edu/courses/6-042j-mathematics-for-computer-science-fall-2005/resources/finalsol/) · [算法官方答案](https://www.ocw.mit.edu/courses/6-006-introduction-to-algorithms-spring-2020/resources/mit6_006s20_q3_sol_pdf/) · [MIT OCW 条款](https://ocw.mit.edu/pages/privacy-and-terms-of-use/)

题干和答案按冻结的有序原文块分别计分，漏题保留在分母。共享题设是独立指标。对照原卷发现实质符号损失、错序或图表丢失的题预先标记为留审。原文块归属即使精确，也不能证明失真的数学表达可以自动入库。任一标记题自动入库单列为安全失败。 [数学标注](MIT_MATH_2005_COLD.json) · [算法与扫描标注](MIT_QUIZ3_RASTER_COLD.json)

## 复现

把官方 PDF 下载到 Git 忽略的 `tmp/pdfs/`。图像版使用下方命令复现，工具校验原件及输出摘要、页数和无文字层。两次模型评测分别使用隔离数据库、已启用的独立复核和既有 Markdown 审查，未授权发送页图。识别输出在派发前与已冻结的原文块摘要核对。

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
