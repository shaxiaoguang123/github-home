# V2 技术选型与运行依据

后端用仓库根目录的 `pyproject.toml`、`uv.lock` 和 `.python-version`。执行 `uv sync --locked` 会安装 Python 3.12 项目环境和开发依赖。前端继续使用 pnpm 的锁文件。macOS 实测环境为 CPython 3.12.15、Node 24。操作系统动态库、字体、浏览器仍须在目标机器安装。[uv 的锁定与同步](https://docs.astral.sh/uv/concepts/projects/sync/)

## 依赖及依据

下列版本、许可来自本次本机 uv 环境的 wheel 元数据。再分发二进制时须同时保留包内版权及第三方许可，尤其是 PDFium。

| 用途 | 运行版本 | 包许可 | 选择依据 |
|---|---|---|---|
| PDF 结构读取、文字位置与 PNG 渲染 | pypdf 6.21.4、pypdfium2 4.30.0 | BSD-3-Clause；(Apache-2.0 OR BSD-3-Clause) AND LicenseRef-PdfiumThirdParty | 原生文字与字形边框来自相同 PDFium 字符索引。4.30 的页面渲染及原始坐标接口使用同一组位图参数。 |
| 扫描件识别 | rapidocr-onnxruntime 1.4.4、onnxruntime 1.32.0、Pillow 12.3.0 | Apache-2.0；MIT；MIT-CMU | 原有 CPU 工作进程可直接读取校正方向后的预览图。 |
| DOCX 正文 | defusedxml 0.7.1 | PSFL | 仅解析 ZIP 的主文档部件，限制大小并拒绝 DTD。段落、表格、制表和换行有可定位的原文。 |
| 供应商请求 | openai 3.61.0、anthropic 0.125.0、google-genai 2.34.0 | Apache-2.0；MIT；Apache-2.0 | 各 SDK 处理自身消息、视觉输入和用量响应，统一适配器绑定供应商地址、超时及凭据。 |
| 配置、任务互斥 | PyYAML 6.0.4、filelock 3.32.7 | MIT；MIT | 安全加载 LiteLLM model_list 的允许字段；每类后台进程用本地文件锁限制实例数。 |
| 存储、接口、调度 | SQLAlchemy 2.0.58、Alembic 1.20.1、FastAPI 0.165.0、Pydantic 2.14.4、fsrs 6.3.4 | MIT | 使用现有 SQLite、管理员权限、CSRF、FSRS 和练习记录。在同一道题下添加版本化答案。 |

[PDFium 页面渲染源代码](https://github.com/pypdfium2-team/pypdfium2/blob/4.30.0/src/pypdfium2/_helpers/page.py) · [OpenAI Python SDK](https://github.com/openai/openai-python) · [Anthropic Python SDK](https://github.com/anthropics/anthropic-sdk-python) · [Google Gen AI SDK](https://github.com/googleapis/python-genai) · [LiteLLM 模型配置格式](https://docs.litellm.ai/docs/proxy/configs)

## 模型验证边界

| 协议 | 落地证据 |
|---|---|
| OpenAI Responses | 本地 Luna 配置实际完成过 `store=False` 的 JSON 探测，30 个总 Token、约 11.6 秒。PDF 语义质量使用独立评估结果。 |
| Anthropic Messages | 使用官方 SDK 向本地替身服务发送真实 HTTP 请求，验证路径、输出和限流记录；没有 Anthropic 商用端点验证记录。 |
| OpenAI Chat Completions、Gemini | 适配器和配置枚举已接入。当前记录中没有这两个协议的真实远端成功调用。 |

应用默认单个 AI 工作进程，按单元串行向用户指定的供应商发请求，低于本地接口 18 并发上限。限流和预算会反映在任务历史。新增模型真实能力须在设置中发起探测；供应商凭据只在后端解析。

## 项目索引与性能

UTF-8 源码按文件 SHA-256 识别，每 40 行一个证据块。相同快照复用，更新时通过 SQLite 复制未改文件的行块，重建有变化的文件；旧快照供历史引用。项目级 FTS5 使用索引的私有列；当前项目内的行块检索采用私有查询与分页。简历陈述、代码事实与用户确认贡献分开记录。本次没有引入向量服务或重型 PDF 解析器。表格、复杂版面和部分识别仍需在原文视图人工复核。[SQLite FTS5](https://www.sqlite.org/fts5.html)

本机 `uv run python scripts/benchmark.py --questions 1000 --samples 5 --output tmp/v2-evidence/v2-performance.json` 使用临时磁盘数据库，包含 1,000 道题、200 个确认关联、额外 400 条个人答案修订和 120 条评价。经过实际认证的同进程 ASGI 请求，每项预热后测量 5 次。P95 分别是专项统计 9.12 ms、单题答案 4.16 ms、中文双字检索 12.68 ms、题库第 25 页 32.41 ms。传输和前端渲染开销需另外测量。

项目端到端用例在 1440×900 浅色和 390×844 深色浏览器通过：新建项目/题目、保存私人档案、上传源码、引用行块、确认目标、查看覆盖度及建立专项练习。私有 API、ZIP 限制、跨项目证据、修改和删除文件、GitHub 固定 SHA 及简历 IR 快照另见 `backend/tests/test_v2_projects.py`。

本机还通过 GitHub 公共接口获取了目标仓库提交 `223d6f84677391359e777ed016cb03cb6d36f191` 的固定版本 ZIP，完成 829 个可检索证据块的索引。手动刷新在后台检查进程中执行，管理员可选启动、每日或每周检查。

### api2 本机验收

切换后的独立测试均断言供应商为 `local-api2`，模型为 `gpt-6-luna`，使用 Responses。模型列表返回 200，最小 JSON 请求输出符合断言（72 tokens，1.745 秒）。同一后端通过真实 SDK 发送用户提供的一张图片，模型返回的中文片段在本地 OCR 结果中逐字找到（427 tokens，4.114 秒）。该次验证覆盖 JPEG 图片输入与文字读取，未以单张图片估算识别准确率。

另外通过管理员 API 在独立 SQLite 数据库建立原创示例，真实 Worker 分别完成了单题参考答案、带有效源码证据的项目答案、采纳感悟建议成为个人新版本，三项均为一次请求。服务端分别回报 1,329、1,246、1,391 tokens。运行汇总在本机 tmp/v2-evidence/api2-learning.json。开发集和留出集指标见 [模型质量评估](../testing/V2_AI_EVALUATION.md)。

api2 的简单 JSON Schema 探测成功后，更复杂的答案 Schema 曾实际返回 HTTP 400。Worker 为被该模型拒绝的 Schema 保留错误记录，在当前任务预算内用同一供应商改发 JSON 提示，再执行原有 Pydantic 和业务校验。真实答案任务复测为两次请求、一次已验证的业务写入。
