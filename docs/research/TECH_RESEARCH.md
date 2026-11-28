# 技术选型与兼容性

调研与本机实际运行日期：2026-11-28。前后端锁文件是精确依赖来源，本文说明为何采用以及哪些结论经过运行验证。

## 架构选择

React + TypeScript + Vite 承担交互界面，FastAPI 承担认证、权限、持久化与后台任务；生产模式由 FastAPI 提供前端构建产物，浏览器与 API 同源。后台 SQLite 使用外键、WAL、busy timeout，状态变化和索引维护在事务内。独立 OCR 进程读取同一持久化队列；无需 Redis/Celery，也不阻塞 HTTP 请求。

SQLAlchemy 2.0 保留 ORM/事务边界，Alembic 管理 schema。JSON 用于版本快照、内容类型扩展与 OCR 原始块；关键关系仍使用外键。FTS5 是 SQLite 特定的搜索后端，迁移 PostgreSQL 时需替换这一层，不能宣称直接切换连接串即可。

## 实际 Python 环境

本轮 Linux / Python 3.12.14 实际安装并调用：

| 库 | 安装版本 | 选择理由 |
| --- | --- | --- |
| FastAPI | 0.165.0 | Pydantic 请求边界、依赖权限、OpenAPI、同源静态资源 |
| Pydantic | 2.14.4 | 有界输入、明确结构、未知字段拒绝 |
| SQLAlchemy | 2.0.58 | 固定在要求的 2.0 系列；显式事务与外键 |
| Alembic | 1.20.1 | 可重复数据库升级 |
| FSRS | 6.3.3 | 使用官方 Python 调度器，不自行仿写间隔公式 |
| rapidocr-onnxruntime | 1.4.4 | 轻量中英文模型随安装包本地可用，已真实 CPU 识别 |
| ONNX Runtime | 1.32.0 | CPU inference，线程数显式限制为 2/1 |
| pypdf | 6.21.4 | 原生 PDF 文本和文件可读性验证 |
| pypdfium2 | 4.30.0 | 本地 PDF 栅格化，不依赖云端解析服务 |
| Pillow | 12.3.0 | 真格式验证、EXIF 转向、预览生成、原始合成样本 |
| regex | 2026.11.25 | 用户自定义拆题表达式有实际执行超时，防 ReDoS |
| pytest | 9.2.0 | 真实数据库/API/解析链路测试 |

后续以 `backend/requirements.lock` 与前端锁文件的实际最终内容为准；表中为 OCR 集成阶段读取到的环境，不代表所有平台已经实测。Windows 原生 Python 不属于本轮执行环境，Windows 使用 WSL2；macOS 路径与进程文件锁设计兼容，但不能把 Linux 验收写成 macOS 实测。

## OCR 比较及真实选择

PaddleOCR 3.x 的 [pipeline 源码](https://github.com/PaddlePaddle/PaddleOCR/blob/main/paddleocr/_pipelines/ocr.py) 提供文档方向、文本行方向、检测、识别与可选预处理，适合进一步增强版面理解。RapidOCR 将相关轻量模型放到 ONNX Runtime，在本地 CPU 模式下依赖更容易限定。本轮选择后者：1.4.4 的实际接口、模型文件、输出格式均经过调用验证。没有将未经安装的 PaddleOCR 性能写入比较数字，也没有假定它不兼容。

实现顺序：真文件验证 → PDF 按页判断有效文本层 → 缺失/指定页栅格化 → 页面方向归一化 → 真 OCR → 保存框/置信度/原文 → 用户校对 → 可编辑拆题预览 → 用户确认后单事务入库。源码 `backend/app/ocr_worker.py` 与 `imports.py`。

模型是 PP-OCRv4 检测/识别和轻量行方向分类，不是大语言模型。两个 ONNX 线程池限制防止在普通笔记本上占满所有 CPU。EXIF 与 180°页面旋转实际测试通过；不宣称可自动恢复任意倾斜、复杂表格、公式或手写材料。低置信度文字全部保留，空结果显式给出可校对/重试提示。

任务由数据库记录状态与每页 checkpoint；一个进程使用文件锁保证单并发；启动时把意外中断的 processing 状态重新排队。取消在页边界和 checkpoint 检查，已经进入一次 ONNX 推理的页面不会被半途破坏。原始附件与识别结果受管理员权限保护，即使题目以后公开，原始资料仍默认私有。

实际验收材料由 `tests/fixtures/make_ocr_fixtures.py` 生成，覆盖原生 PDF、扫描 PDF、混合两页 PDF、中文、混合技术文字、PNG/WebP、低质量 JPEG、180°图片、Markdown、损坏对象图和损坏内容流；TXT 在测试中直接生成。原始结果、耗时、框和置信度见 `docs/testing/OCR_ACCEPTANCE_RESULTS.json`；后来增加的格式与失败恢复用例见 OCR 验收报告。单次测量来自本环境，不外推为用户 5600H 笔记本的保证值。

## 搜索

根据 [SQLite FTS5 官方 trigram 说明](https://www.sqlite.org/fts5.html#the_trigram_tokenizer)，trigram 适合无需词典的中文连续文本与混合技术内容，但少于三字符的查询无法直接依赖其全文匹配。采用三字符及以上的转义短语 FTS，加单/双字符参数化 substring 回退；`C++` 作为普通短语处理，不当作用户传入的 SQL/FTS 运算符。所有路径先应用模块与内容权限，公共投影不包含私人学习字段。

搜索正文与私有笔记使用不同列，匿名搜索只能匹配公开字段；不先搜索全库再仅在 UI 隐藏结果。实际关键词矩阵由后端测试覆盖，耗时由本项目性能报告提供。

## Markdown 与前端状态

CodeMirror 6 的 [EditorState/Transaction](https://github.com/codemirror/state/blob/main/src/state.ts) 支持源文编辑、历史、查找与快捷键；react-markdown 经 AST renderer，数学与图表由按需库完成。依据实际读取的 [defaultUrlTransform](https://github.com/remarkjs/react-markdown/blob/main/lib/index.js)，保留安全 URL 处理，另行限制外部跟踪图片、危险协议与本地附件权限。Mermaid 必须 strict 安全模式，不执行用户 HTML/JS。

[TanStack Query](https://tanstack.com/query/latest/docs/framework/react/overview) 管理服务器数据失效与重新查询，Zustand 适合界面偏好和临时状态；数据库才是核心业务事实来源，不能把题目/复习/计时只放 localStorage。UI 暂存 Markdown 可以帮助恢复未保存编辑，但不能替代后端版本历史。

## 认证、备份、测试

单管理员、Argon2id、服务器端 session、HttpOnly Cookie、写操作 CSRF 校验；没有公开注册或默认密码。public API 使用专门字段白名单，文件再检查引用与模块权限。备份格式包含版本、清单和哈希，恢复需先验证路径/格式/大小/完整性，再自动保存当前状态。

[Playwright](https://playwright.dev/docs/intro) 用真实浏览器操作实际 FastAPI 与 SQLite；Vitest 用于组件状态；pytest 用于业务事务、安全与解析。OCR 的真实测试使用 `@pytest.mark.ocr` 区分，允许 CI 核心任务分开运行，但交付报告必须说清哪些测过、哪些未测。浏览器截图需人工/视觉理解审查，不能将截图成功生成等同于设计通过。

## 替代方案边界

PostgreSQL 用于后续并发扩展；Docling 用于复杂版面；PaddleOCR 3.x 用于更强文档方向/矫正流程；这些是有源码依据的未来替换点，并非当前已实现功能。GSAP 与在线 AI API 没有被引入，本轮需求由 Motion/SVG/CSS 及规则拆题满足。
