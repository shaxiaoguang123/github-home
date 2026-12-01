# Document IR 与页面坐标

一个证据由导入任务 ID、文档版本、块 ID 定位。已登录管理员通过 `GET /api/import/{id}/ir?version={version}` 读取固定 IR，以 `GET /api/import/{id}/ir/{version}/pages/{page}` 取得对应预览。未传版本时返回最近一次完整解析的版本。历史上传任务如缺少定位版本，需重新解析一次。

- 页码从 1 开始，块按文档阅读顺序编号为 `p001-b001` 等。块记录原始文字、种类、所属页、章节、附件、提取路径及可用区域。DOCX 可提供段落编号，文本可提供行号。
- 每次完成解析分配新的文档版本。IR 先写临时文件再改名；PNG 使用其 SHA-256 作为文件名。原始附件哈希随 IR 记录。同一文件重新识别后，旧答案的证据仍读取旧版本和旧位图。
- `preview_normalized_v1` 以**最终显示预览的左上角**为原点，横坐标向右、纵坐标向下。每个 polygon 顶点除以最终 PNG 的宽、高，限制在 [0,1]。不可用、非有限或退化的边框使用空 regions，并记录 geometry_status。
- 每个区域含页码及版本专属的 preview_id。跨页答案保存各块 ID，可逐页定位。文档对象还保留原文件 SHA-256、解析软件版本与各页像素尺寸。

## PDF 与图像

`pdf_lines` 使用 PDFium 同一份文字页上的字符和字形矩形构建行块。转换行框四角时，`FPDF_PageToDevice` 接收位图原点 (0,0)、实际图像像素宽高和额外旋转参数 0，与该页的 render 参数一致。预览已反映 PDF 自身的旋转和裁剪。IR 页面还记录可用的 MediaBox、CropBox、PDF 旋转、渲染比例及方向校正。[PDFium 4.30 页面实现](https://github.com/pypdfium2-team/pypdfium2/blob/4.30.0/src/pypdfium2/_helpers/page.py)

OCR 图像在方向校正后生成预览并进入识别。四边形的像素位置按同一预览归一化。Markdown、TXT、DOCX 没有渲染页面时走文本定位；DOCX 图示保留原附件提示。原生行块并不能单独确定表格单元格结构、跨栏顺序或一道题的答案范围。

## 浏览器

DocumentPage 把 PNG 与 SVG 放在同一相对定位容器，以容器宽度统一控制缩放。SVG 使用 0 到 1 的 viewBox，直接消费归一化顶点，先匹配版本页 ID 再绘制。点击区域或使用“原文定位”选择框均可选中块。引用指向固定文档版本，可在重新识别后回看原文。

## 可重复验证

从仓库根运行 `uv run --locked pytest backend/tests/test_v2_document_geometry.py -q`。本机 11 项通过。原创 PDF 组合覆盖四种旋转、横纵页面、非零 CropBox、跨页内容；用实际渲染墨迹像素独立比较，容差上限 2 像素。另验证旧哈希、旧快照、文本与 DOCX 段落、实际 180 度 OCR 图像。

`frontend/e2e/v2_document_geometry.spec.ts` 在真实浏览器通过 10 组用例，覆盖 390、768、1366、1440、1920 五种宽度及深浅色。用例在 100% 和 120% 缩放检查图片与 Overlay，并验证点击/选择对应块。上述容差针对有确定墨迹边框的原创几何样例。

本机私有授权资料中，98 页原生 PDF 完成一次解析，生成 4,969 个有坐标的块，用时 20.25 秒。四张图片分别识别出 28、17、11、20 个有坐标的块。五个文件前后 SHA-256 一致。数量表明定位数据可用，实际拆题精确率、答案归属和代码保真分别由 AI 评估衡量。脱敏统计来自本地 `tmp/v2-evidence/geometry-samples.json`，私有 PDF、图片和模型输出不随仓库分发。
