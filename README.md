# Margin · 页间

一个用于长期使用的个人知识与面试学习空间：公开个人主页、Markdown 内容管理、八股主动回忆、FSRS 间隔复习、本地 OCR、算法笔记、面试复盘与学习计划。

仓库：<https://github.com/shaxiaoguang123/github-home>

**React + TypeScript + Vite / FastAPI + SQLAlchemy 2 + SQLite。** 核心业务数据保存在本地数据库中。生产模式由 FastAPI 同源提供网页和 API，默认仅监听 `127.0.0.1`。无需大模型 API、Redis、Docker 或 GPU。

> 功能覆盖、实测结果及最终 Git 交付状态见 [交付报告](docs/testing/DELIVERY_REPORT.md)与[任务状态](TASKS.md)。最新完整 CI 与最终 main 状态须分别核验，不能用前一轮通过代替后一轮结果。

## 私有研究工作台

研究工作台位于「我的工作台 → 研究工作台」。可以直接从本地资料整理一篇私有笔记，也可以选定模型、原文和预算后生成带引文的报告。引文可打开到实际片段，保存的笔记与原资料双向关联。联网检索与模型发送分别确认。[工作台操作](docs/testing/NEXT_RESEARCH_UI.md) · [本轮改动和重大决策](docs/iterations/RESEARCH_NEXT.md) · [真实 api2 评测](docs/testing/NEXT_RESEARCH.md)

## V2 验收

当前分支的功能和模型质量见 [V2 交付报告](docs/testing/V2_DELIVERY_REPORT.md)和 [AI 对比评估](docs/testing/V2_AI_EVALUATION.md)。

## V1 基线验证

记录日期：2026-11-28。以下结果来自真实数据库、文件、浏览器及实际截图审查；组件测试、接口测试和浏览器测试分别计数。

| 范围 | 状态 | 已取得的证据 |
|---|---|---|
| 后端业务、安全与本地 OCR | 已实现且验证通过 | 68项通过，含9项真实CPU OCR；Ruff通过。[后端报告](docs/testing/BACKEND_TEST_REPORT.md) |
| 前端静态检查、组件与构建 | 已实现且验证通过 | TypeScript、ESLint、47项组件测试及生产构建通过。[前端报告](docs/testing/FRONTEND_TEST_REPORT.md) |
| CI5完整浏览器快照 | 已实现且验证通过 | 21项功能＋13项视觉/交互/无障碍，共34项通过。[真实浏览器报告](docs/testing/BROWSER_TEST_REPORT.md) |
| 最新修复的专项复验 | 已实现且验证通过 | 响应式分类1/1通过，9.666秒；图表/数字动效1/1通过，24.8秒。不同专项与完整套件的重叠不重复计数。 |
| 视觉检查 | 已实现且验证通过 | 26页×5尺寸×2主题共260张实际图片已逐图审查，42张受影响图片重拍并复看；已发现的P0/P1均关闭，保留P2及视口边界。[视觉总报告](docs/testing/VISUAL_REVIEW.md) |
| 1000题性能基线 | 已实现且验证通过 | 独立完成ASGI接口基准和真实Uvicorn＋Chrome159浏览器测量，保留原始样本。[浏览器性能报告](docs/testing/BROWSER_PERFORMANCE_REPORT.md) |
| 最新36项完整远端门禁 | 已实现且验证通过 | 23项功能（2.5分钟）＋13项视觉（9.5分钟），0失败/跳过；[CI6运行46156370828](https://github.com/shaxiaoguang123/github-home/actions/runs/46156370828)双job成功，源码`1f74bf18`。[结果快照](docs/testing/ci6-results.json) |
| 最终main分支交付 | 已实现且验证通过 | 经CI6验证的应用源码与最终文字/JSON证据交付到`main`；源码验收提交`1f74bf18`，最终报告提交仅文档变化，完整SHA和远端文件树核验见交付回复及[交付报告](docs/testing/DELIVERY_REPORT.md)。 |

CI5保留为历史快照；后续窄屏分类、摘要清理、图表专项与真正键盘任务操作已经通过CI6完整复验。真正退出按钮另有[独立UI补证](docs/testing/AUTH_UI_REVIEW.md)，不重复加进36项CI计数。未逐项操作的UI控件与断网复验按[正式状态表](docs/testing/FEATURE_COVERAGE.md)保留验证边界。历史失败和修复保存在 [CI记录](docs/testing/CI_HISTORY.md)，不会因为后续通过而删除。

## 页面与工作方式

公开区域具有独立的编辑式主页、项目、博客、技术笔记、知识题目、算法笔记和学习路线。匿名访问必须同时满足模块开放、内容公开和已发布三个条件。面试原始记录保持私有；适合分享的部分整理为一份独立、脱敏的公开总结。

私有工作台包括：

- 内容管理：原始 Markdown、实时预览、公式、Mermaid、代码高亮、自动目录、图片粘贴、附件、版本历史、草稿、批量操作及回收站。
- 面试知识：八个可调整的知识方向及子分类，题目/标准答案/口述版/原理/追问/代码/私人笔记，收藏、错题、熟练度。
- 学习训练：随机、顺序、主动回忆、专注和自测，真实会话恢复，Py-FSRS 复习调度与历史。
- 本地资料导入：原生 PDF 逐页提取文本；扫描页及中英文图片通过 CPU OCR 识别；原图对照、置信度、校对、规则拆题、可编辑预览、重复处理和事务确认入库；支持取消、重试、指定页重新识别与任务恢复。
- 计划与记录：长期/短期目标、关联任务、重复任务、看板、日历、学习计时、每日复盘、热力图及真实统计。
- 管理：个人资料、公开权限、导航和首页顺序、主题/动效、分类与标签、文件引用、完整备份恢复、操作记录及账号维护。

初次启动不附带管理员密码，也不虚构个人履历。演示内容须在设置页主动添加，所有示例都明确标记为原创演示。

V2 支持 DOCX 正文段落和表格，按段落定位。原生 PDF 和 OCR 图片支持在预览中高亮。复杂图表及跨页代码仍需在入库前复核。

## 运行环境

本地已在Linux实际执行迁移、构建、维护命令和生产服务验证，使用Python 3.12、Node 24；远端CI使用Ubuntu、Python 3.12、Node 22。安装按Python 3.12、Node 22或24、pnpm 10准备。精确依赖分别锁定在 `uv.lock` 和 `frontend/pnpm-lock.yaml`，实测版本见 `docs/testing/`。

Windows 11的使用路径为WSL2 Ubuntu，代码和数据库放在Linux用户目录；仓库提供WSL启动脚本。V2 已在 macOS arm64 实测。WSL2 和 Windows 原生运行尚无本次实机验收记录。默认OCR使用CPU；没有在用户的Ryzen 5 5600H／32GB／RTX 3050 Ti设备上测量速度，GPU不参与默认OCR流程。

首次安装需要联网获取依赖。RapidOCR 模型随锁定的 `rapidocr-onnxruntime` 包安装；安装和模型加载检查完成后，笔记、训练、计划、搜索、OCR 和备份使用本地服务与资源，网页使用本地打包资源和系统字体。这是当前实现方式；本次未额外执行断网条件下的整套复验，不能将联网环境的通过直接称为断网实测。

## 从空环境安装

先准备 Git、Python 3.12、Node.js 和 pnpm。Ubuntu / WSL2 可使用发行版软件源安装 Python 及构建工具；不要向全局 Python 环境安装本项目的依赖。

```bash
git clone https://github.com/shaxiaoguang123/github-home.git
cd github-home
# 如系统提供 Corepack：
corepack enable
corepack prepare pnpm@10.11.0 --activate
# 安装 uv 后在项目根目录执行 uv sync --locked（setup.sh 也会执行）
bash scripts/setup.sh
bash scripts/install-ocr.sh
```

`setup.sh` 建立 `.venv`、安装锁定依赖、安装前端依赖并执行 Alembic 迁移。uv 会按根目录的 `.python-version` 选择 Python 3.12。

Windows PowerShell 也可在安装好 WSL2、Ubuntu 和上述工具后运行：

```powershell
.\scripts\setup-wsl.ps1
```

## V2 本地开发与模型

在已安装 uv、Node 和 pnpm 的机器上，以下命令适用于仓库根目录。uv 使用项目的 `.venv`。如使用现有 Conda 环境，可以先 `conda activate test`。

```sh
uv sync --locked
pnpm --dir frontend install --frozen-lockfile
uv run python scripts/manage.py dev
```

在「设置与管理 → AI 与提示词」预览并确认本机 `.api` 配置，或导入 JSON / LiteLLM YAML，然后绑定文本、视觉、复核及生成角色。Luna 使用本地文件指定的模型 ID 和 Responses 接口。配置文件包含独立的 `# api2` 段时，本地导入会列出两个端点，默认角色建议绑定 api2。已有绑定需在预览时选“更新已有配置”或单独保存角色。模型 Worker 每次处理一个分块。需要 Clash 时，在本机 `.env` 设置 `MARGIN_MODEL_PROXY`。迁移电脑时请单独配置密钥与代理。

在导入详情中可从规则校对进入智能复核，按页查看题目、答案与原文位置。在知识库题目详情或刷题揭示答案后打开答案库，在设置页管理项目档案与训练。

## 管理员初始化

启动后访问 `/login`，第一次进入会出现“创建我的空间”。自行设置用户名及至少 10 字符的密码。初始化只允许一次，后端数据库约束防止重复管理员。

也可使用交互式命令行，密码通过隐藏输入读取：

```bash
bash scripts/admin.sh create-admin
# 忘记密码时，在拥有本机数据目录访问权的终端执行：
bash scripts/admin.sh reset-password
```

没有公开注册或默认凭据。修改账号密码后会撤销现有会话。

## 开发模式

```bash
bash scripts/dev.sh
# 默认前端 http://127.0.0.1:5173
# 默认后端 http://127.0.0.1:8000
```

Vite 热更新与 FastAPI 重载共同运行。前端把 `/api` 代理至后端。`Ctrl+C` 会停止脚本启动的所有子进程。

端口可配置：

```bash
PORT=5174 BACKEND_PORT=8001 bash scripts/dev.sh
```

## 生产模式：单入口

```bash
bash scripts/build.sh
bash scripts/start.sh
# http://127.0.0.1:8000
```

Windows 可运行 `scripts/start-wsl.ps1`。更新后重新运行迁移及构建；启动脚本会自动检查迁移。React 路由由 FastAPI 返回入口文件，API 路由仍由后端处理。

默认不会把服务开放到公网。若要做远程访问，需要自行配置可信主机、HTTPS、反向代理和网络边界；这与后台“公开内容”设置是两件独立的事。

## 配置与目录

可将 `.env.example` 复制为 `.env`。启动及维护脚本读取同一个配置文件；真实 `.env` 不入 Git。

| 配置 | 默认值 / 用途 |
|---|---|
| `HOST` | `127.0.0.1` |
| `PORT` | 生产 8000，开发 5173 |
| `BACKEND_PORT` | 开发后端 8000 |
| `WORKSPACE_DATA_DIR` | 仓库下 `data/`；建议设置为独立私有目录 |
| `DATABASE_URL` | 根据数据目录生成的 SQLite URL；一般无需设置 |
| `COOKIE_SECURE` | 本地 HTTP 使用 false；HTTPS 使用 true |
| `SESSION_HOURS` | 会话时长，默认 336 |
| `OCR_WORKER_ENABLED` | 默认 1，单独运行 worker 或快速测试时设为 0 |
| `ALLOWED_HOSTS` | 默认仅 localhost / 127.0.0.1 / IPv6 loopback 和测试主机 |

数据目录包含 SQLite、上传文件、OCR 页面预览与备份。数据库、用户上传、备份、模型和会话均不进入 Git。备份的重要副本应另外保存，不要只放在同一块磁盘。

网页设置中的时区使用 IANA 名称，默认 `Asia/Shanghai`。服务器存储 UTC；日期统计按设置时区划分。

## 资料导入

1. 登录后进入“文档导入”，上传 PDF、PNG、JPG/JPEG、WebP、Markdown 或 TXT。
2. 等待后台处理。原生 PDF 保留可靠文本层；扫描页才调用 OCR。每个任务保存进度和原始识别结果。
3. 打开“校对与拆分”，对照原始页修正 Markdown。低置信度和技术缩写需人工核对。
4. 选择标题、编号、问答、自定义规则或手动选择方式，生成草稿。也可以保存为整篇笔记。
5. 在预览中编辑、拆分、合并、排序和删除草稿，设置分类、标签及难度。
6. 点击“确认入库”。导入内容默认私有，保留来源附件、页码和导入记录；同一任务重复确认不会再次写入。

导入支持取消、失败重试和选定页重新识别。复杂版式的自动拆分仍需要人工校对；系统不把固定文本伪装为 OCR。

## 日常录入、训练与复盘

在题库新建题目，可以只写题目，之后再补全标准答案、口述版和追问。分类可自由新增、移动、合并和排序；手机和平板列表提供带父子层级的分类选择，切换后回到第一页。`Ctrl+K` / `⌘K` 打开搜索，内容按类型分组，已登录管理员也可搜索管理动作；方向键和Enter选择结果。编辑器 `Ctrl+S` / `⌘S` 保存；CodeMirror 提供查找与替换。

主动回忆先隐藏答案，完成自己的回答后查看标准答案，再选择四级自评。每次有效评价记录复习日志，并由 Py-FSRS 更新下次复习时间。手动熟练度和 FSRS 内部状态是不同概念。中途离开可恢复未完成的练习和学习计时。

算法笔记允许同题多个解法、代码、复杂度和感悟。面试总结可把问题转换为题目，把薄弱点转换为学习任务，并保留关联。

## 备份、导出与恢复

内容页面可导出单篇 Markdown；内容列表支持批量 Markdown ZIP 或 JSON；学习记录可导出 CSV。完整备份包含数据库、附件和校验清单。

```bash
bash scripts/backup.sh
# 恢复前停止运行中的服务。CLI 会校验并要求明确确认：
bash scripts/restore.sh /absolute/path/to/backup.zip
```

也可在“设置与管理 → 备份恢复”创建、下载、校验并恢复备份。恢复会先自动生成当前数据的安全备份。必须校验归档路径、大小、清单、哈希及数据库版本；校验失败不会继续恢复。恢复后所有会话失效，需要重新登录。

## 自动化验证

```bash
bash scripts/test.sh
# 真实 CPU OCR 集成测试（含自主生成的中英文资料）：
bash scripts/test.sh --ocr
# 真实浏览器：先安装 Chromium，再使用隔离测试数据库启动生产服务：
# Linux 中文截图需要可用中文字体；Ubuntu CI 安装 fonts-noto-cjk。
pnpm --dir frontend exec playwright install chromium
bash scripts/test.sh --e2e
# 若已安装系统 Chromium，可指定：
PLAYWRIGHT_CHROMIUM_EXECUTABLE=/usr/bin/chromium pnpm --dir frontend exec playwright test
```

后端测试使用隔离 SQLite 数据库；Playwright 使用独立的 `data/e2e-service/`。测试管理员随机生成，其凭据仅保留在忽略的测试目录。测试不会使用真实个人笔记或资料。

GitHub Actions 执行 Ruff、pytest、TypeScript、ESLint、Vitest、构建和真实浏览器流程。独立的 OCR workflow 可手动触发。GitHub Actions 是否实际执行成功，以交付报告记录的远端状态为准。

当前浏览器目录包含23项功能流程和13项视觉/交互/无障碍用例。需要分别复核时可运行：

```bash
pnpm --dir frontend exec playwright test e2e/workspace.spec.ts e2e/core_ui.spec.ts e2e/advanced.spec.ts e2e/usability.spec.ts e2e/responsive.spec.ts e2e/chart_motion.spec.ts
pnpm --dir frontend exec playwright test e2e/visual.spec.ts
```

性能脚本独立创建临时数据，原始样本与计时口径分别记录在[接口性能报告](docs/testing/PERFORMANCE_REPORT.md)和[浏览器性能报告](docs/testing/BROWSER_PERFORMANCE_REPORT.md)。浏览器测量使用1000题、80篇笔记、120条真实FSRS评价，覆盖列表、翻页、C++/中文防抖搜索和统计画布就绪；它不代表目标笔记本速度，也不测FPS、LCP或INP。

## 验收报告与图片证据

| 阅读目的 | 报告入口 |
|---|---|
| 查看交付范围、未实现项和最终状态 | [交付报告](docs/testing/DELIVERY_REPORT.md)、[逐项功能覆盖](docs/testing/FEATURE_COVERAGE.md)、[任务状态](TASKS.md) |
| 查看实际浏览器业务流程和远端结果 | [浏览器验收报告](docs/testing/BROWSER_TEST_REPORT.md)、[CI历史](docs/testing/CI_HISTORY.md) |
| 查看五尺寸、浅深主题和问题闭环 | [视觉总报告](docs/testing/VISUAL_REVIEW.md)、[桌面](docs/testing/VISUAL_REVIEW_DESKTOP.md)、[笔记本](docs/testing/VISUAL_REVIEW_LAPTOP.md)、[平板](docs/testing/VISUAL_REVIEW_TABLET.md)、[手机](docs/testing/VISUAL_REVIEW_MOBILE.md) |
| 查看真实操作、连续画面和动效边界 | [交互总报告](docs/testing/INTERACTION_REVIEW.md)、[工作流审查](docs/testing/INTERACTION_REVIEW_WORKFLOWS.md)、[图表与数字动效](docs/testing/INTERACTION_REVIEW_CHARTS.md) |
| 查看自动化回归、OCR及安全 | [后端](docs/testing/BACKEND_TEST_REPORT.md)、[前端](docs/testing/FRONTEND_TEST_REPORT.md)、[OCR](docs/testing/OCR_ACCEPTANCE_REPORT.md)、[独立安全审查](docs/testing/SECURITY_REVIEW.md) |
| 查看1000题实测及原始数据 | [浏览器性能](docs/testing/BROWSER_PERFORMANCE_REPORT.md)、[接口性能](docs/testing/PERFORMANCE_REPORT.md) |

本次图片以独立交付附件 **`margin-visual-evidence.zip`** 提供：**354张，压缩包27,107,487字节**。归档SHA-256为 `9a53eff906bb8dde89ce90bfbebb646f486a60340033654a0366453f7908dfe3`；逐文件路径、大小和哈希见[图片清单](docs/testing/visual-evidence-manifest.json)。其中包含最终矩阵、修复前对照、动效采样与性能画面。42张定向重拍替换的是260张矩阵中的受影响文件，不增加独立矩阵覆盖数。

Git保存源码、文字/JSON报告和图像哈希；这些生成的浏览器图片由 `docs/testing/.gitignore` 局部忽略。取得附件后，在仓库根目录解压即可恢复报告中的 `docs/testing/...` 相对图片路径：

```bash
# 在仓库根目录执行，将路径替换为实际下载位置
unzip /path/to/margin-visual-evidence.zip -d .
```

README不依赖未入库图片的GitHub链接。Actions的测试产物保留**14天**；公开仓库使用者也可安装Playwright浏览器并运行上述测试，重建当前构建的截图与动效观测。历史故障前画面保存在交付附件中，最新代码重跑不会重现已经修复的旧截图。完整trace、会话、数据库和真实个人资料不纳入图片附件。

## 工程结构与维护

```text
frontend/           React 页面、共享 Markdown/UI/动效、单元和浏览器测试
backend/app/        API、认证、模型、搜索、FSRS、OCR worker、备份
backend/migrations/ Alembic 迁移
scripts/            安装、运行、维护、测试和性能测量
tests/fixtures/     原创合成验收材料
docs/research/      实际源码调研、参考项目和许可证
docs/testing/       真实测试结果、视觉审查、交互审查和交付报告
```

新增功能前先阅读 [AGENTS.md](AGENTS.md)、[架构](ARCHITECTURE.md)、[接口约定](docs/architecture/API_CONTRACT.md)、[视觉规范](DESIGN.md)和[动效规范](MOTION.md)。数据库变更必须增加迁移；公开 API 必须保持字段白名单；私有状态不得通过内容发布、附件、搜索或统计泄露。

完整原始需求保留在 [任务书](docs/REQUIREMENTS.zh-CN.md)，持续状态保留在 [TASKS.md](TASKS.md)。

## 产品工作台分支

进入 `/workspace` 后，可以从首页继续校对资料、续写上次编辑的技术笔记，或打开最近的研究。资料上传后，在“智能拆题与复核”中逐题对照原文，检查跨页块及无答案项，选择确认的题目后入库。确认结果提供资料来源与针对本次资料的练习。自测中的 AI 追问、笔记选区建议和研究执行均有独立的发送动作。

已有空间升级前可先在设置中生成完整备份。启动应用执行旧版 SQLite 迁移时还会生成一份数据库快照。[产品结构与回滚](docs/iterations/PRODUCT_WORKSPACE.md) · [测试与质量数据](docs/testing/PRODUCT_RELEASE.md)
