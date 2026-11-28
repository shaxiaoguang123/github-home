# Margin · 页间

一个用于长期使用的个人知识与面试学习空间：公开个人主页、Markdown 内容管理、八股主动回忆、FSRS 间隔复习、本地 OCR、算法笔记、面试复盘与学习计划。

仓库：<https://github.com/shaxiaoguang123/github-home>

**React + TypeScript + Vite / FastAPI + SQLAlchemy 2 + SQLite。** 核心业务数据保存在本地数据库中。生产模式由 FastAPI 同源提供网页和 API，默认仅监听 `127.0.0.1`。无需大模型 API、Redis、Docker 或 GPU。

> 功能验收与实际测试结果见 [交付报告](docs/testing/DELIVERY_REPORT.md)。该报告明确区分实现、验证和外部环境限制。

## 页面与工作方式

公开区域具有独立的编辑式主页、项目、博客、技术笔记、知识题目、算法笔记和学习路线。匿名访问必须同时满足模块开放、内容公开和已发布三个条件。面试原始记录保持私有；适合分享的部分整理为一份独立、脱敏的公开总结。

私有工作台包括：

- 内容管理：原始 Markdown、实时预览、公式、Mermaid、代码高亮、自动目录、图片粘贴、附件、版本历史、草稿、批量操作及回收站。
- 面试知识：八个可调整的知识方向及子分类，题目/标准答案/口述版/原理/追问/代码/私人笔记，收藏、错题、熟练度。
- 学习训练：随机、顺序、主动回忆、专注和自测，真实会话恢复，Py-FSRS 复习调度与历史。
- 本地资料导入：原生 PDF 逐页提取文本；扫描页及中英文图片通过 CPU OCR 识别；原图对照、置信度、校对、规则拆题、可编辑预览和确认入库。
- 计划与记录：长期/短期目标、关联任务、重复任务、看板、日历、学习计时、每日复盘、热力图及真实统计。
- 管理：个人资料、公开权限、导航和首页顺序、主题/动效、分类与标签、文件引用、完整备份恢复、操作记录及账号维护。

初次启动不附带管理员密码，也不虚构个人履历。演示内容须在设置页主动添加，所有示例都明确标记为原创演示。

## 运行环境

已测试的执行环境与实际解析依赖版本记录在 `docs/testing/`；Python 使用 3.12，Node 使用 24 执行验证。部署建议 Python 3.12、Node 22 LTS 或 24、pnpm 10。Python 依赖锁定在 `backend/requirements.lock`，前端锁定在 `frontend/pnpm-lock.yaml`。

Windows 11 建议在 WSL2 Ubuntu 内安装并运行，代码和数据库放在 Linux 用户目录。用户的 5600H / 32GB 内存配置可使用 CPU 路径；RTX 3050 不参与默认 OCR。macOS 使用相同脚本，但当前报告不声称完成 macOS 实机验收。

首次安装需要联网获取依赖。RapidOCR 模型随锁定的 `rapidocr-onnxruntime` 包安装；安装和模型加载检查完成后，笔记、训练、计划、搜索、OCR 和备份均可在本地运行。网页使用本地打包资源和系统字体。

## 从空环境安装

先准备 Git、Python 3.12、Node.js 和 pnpm。Ubuntu / WSL2 可使用发行版软件源安装 Python 及构建工具；不要向全局 Python 环境安装本项目的依赖。

```bash
git clone https://github.com/shaxiaoguang123/github-home.git
cd github-home
# 如系统提供 Corepack：
corepack enable
corepack prepare pnpm@10.11.0 --activate
# uv 可选；没有 uv 时安装脚本使用 venv + pip
bash scripts/setup.sh
bash scripts/install-ocr.sh
```

`setup.sh` 建立 `.venv`、安装锁定依赖、安装前端依赖并执行 Alembic 迁移。若使用没有预装 pip 的 Linux Python，请先安装对应的 `python3-venv` 软件包。

Windows PowerShell 也可在安装好 WSL2、Ubuntu 和上述工具后运行：

```powershell
.\scripts\setup-wsl.ps1
```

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

在题库新建题目，可以只写题目，之后再补全标准答案、口述版和追问。分类可自由新增、移动、合并和排序。`Ctrl+K` / `⌘K` 打开搜索；编辑器 `Ctrl+S` / `⌘S` 保存；CodeMirror 提供查找与替换。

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
pnpm --dir frontend exec playwright install chromium
bash scripts/test.sh --e2e
# 若已安装系统 Chromium，可指定：
PLAYWRIGHT_CHROMIUM_EXECUTABLE=/usr/bin/chromium pnpm --dir frontend exec playwright test
```

后端测试使用隔离 SQLite 数据库；Playwright 使用独立的 `data/e2e-service/`。测试管理员随机生成，其凭据仅保留在忽略的测试目录。测试不会使用真实个人笔记或资料。

GitHub Actions 执行 Ruff、pytest、TypeScript、ESLint、Vitest、构建和真实浏览器流程。独立的 OCR workflow 可手动触发。GitHub Actions 是否实际执行成功，以交付报告记录的远端状态为准。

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
