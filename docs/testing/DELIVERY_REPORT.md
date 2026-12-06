# Margin · 页间：项目交付与验收报告

## 智能导入增量

拆题分片的执行记录已区分成功保存与原文留审。异常列表可打开准确分片进行重拆，使用真实 Python FAQ 回执核对过第 6 段的 51 块原文和恢复后剩余的 5 块未归属原文。[阶段与恢复验证](IMPORT_ENGINE.md#拆题分片留审和定位)

四份固定来源的公开 FAQ 共 114 题。SQLite Word 全量复测精确匹配并自动入库 28/28，7 段代码与原文一致，已在桌面和手机尺寸浏览器核对。Git AsciiDoc 全量复测正确入库 20/22。Go 复用全量首测的拆题和格式回执，额外一次分类复核后正确入库 33/36。仅目标样本的分项通过，正式发布仍待综合验收。[公开 FAQ 验收](PUBLIC_FAQ_IMPORT.md)

只重拆 Python 的失败分片，重复提交合并为一次 api2 请求，恢复 4 道草稿，答案精确 3 道，原有 13 道入库题及修订版本一致。ab16769 的 `bash scripts/test.sh --ocr`、6 项 Chromium 与 WebKit 回归通过。真实模型自动入库率仍低于发布目标。

本轮 368 项后端、11 项真实 CPU OCR、65 项前端单元及 19 项 Chromium 和 WebKit 导入回归通过。已分别核对 Word 答案字面内容、Markdown 围栏整段分片和章节原文归属。[程序回归](PUBLIC_FAQ_IMPORT.md#程序回归)

逐题核对新增题干或来源答案单独复查。c43343d 验证仅发送选中字段，跨字段修改被拦截，采用前保留原文和原稿。c43343d 的 342 项非 OCR、11 项真实 CPU OCR、65 项前端单元与 17 项双浏览器导入回归通过。

本轮增加超限与截断拦截、失败段缩小范围和已完成分片的关联重拆。真实 api2 的 Markdown 代码资料 2/2 题入库，强制输出上限时能识别截断。54e3fc9 通过 341 项非 OCR、11 项真实 CPU OCR、65 项前端单元、生产构建及 17 项 Chromium 和 WebKit 导入回归。桌面亮色和手机暗色的恢复画面已复核。

本地 V3 预览已启用可配置并发、阶段监控、暂停恢复、分块续传及 Markdown 审查，当前服务上限为 8。已支持独立副本重拆、单题重新分类、历史题目排版预览与断网进度保留。已增加逐题留审原因、PDF 数字表格裁图和逐批可选的图片复核。已增加模型响应保存失败时的暂停、退避与临时回执恢复。增加高清表格复核和题目来源文献定位。原生 PDF 例题支持核对框内范围、保留完整解答及用原问句作标题。后端 337 项、前端单元 65 项通过。固定副本浏览器功能全套 125 项通过，3 项联网用例另计。本轮新增同名与近似题对照，双浏览器相关回归 16 项通过。新端口的 3 项真实浏览器用例通过。上一版浏览器分套通过 124 项功能、13 项视觉与无障碍、3 项真实 api2 测试。见[实现范围和验证记录](IMPORT_ENGINE.md)。正式发布仍需独立标注、真机与剩余恢复路径验收。下方为此前版本记录。

## V3 本地开发版，尚未合并

导入中心增量已支持剪贴板文件和截图、上传摘要与分阶段进度。新版导入不设累计模型用量上限。增量浏览器回归 30 项通过，具体范围见 V3 验证记录。

2026-12-05 已实现学习工作台、独立笔记目录、三类答案、练习方案、自动整理、分类别名及博客快照。三份旧库副本通过迁移核对。后端 266 项、OCR 11 项、前端单元 65 项通过。浏览器功能和视觉分套共 127 项通过、3 项联网测试跳过。真实 api2 样本单独计量。

发布前仍需扩大人工标注评测，核对分类与重复题表现，完善批次控制和阶段重放，验证复杂 Markdown、手机真机与触控，并在正式切换前另做完整备份。个人原库尚未升级。

当前分支请看[产品与迁移说明](../iterations/MARGIN_V3.md)和[验证记录](../testing/MARGIN_V3.md)。下方历史记录不代表 V3 已通过发布验收。


2026-12-04 对主分支的本机验收、可复现问题与独立复跑结果见 [主分支浏览器验收](MAIN_BROWSER_AUDIT_2026-12-04.md)。

本轮资料导入与提示词评测见[题目边界及逐块校对](QUESTION_BOUNDARIES.md)。

本次 main 合并后修复、真实教材复测、旧版恢复与验收边界见[合并后验收](MAIN_REVIEW_FIXES.md)。下方记录保留各次发布时的结果。

2026-12-02 的模型服务改版补充见[模型连接验收](MODEL_CONNECTIONS.md)，包括竞品比较、直填凭据、按模型设置推理强度、真实供应商逐档测试和明暗主题检查。

本次题库、笔记与研究重构以[产品验收](PRODUCT_RELEASE.md)为当前记录。下文属于早期交付。

## 本地研究迭代

本轮在 `feature/margin-research-next` 上从 V2 增量交付。资料选择、研究执行记录和报告均在私有工作台中。下文第 1–12 节保留早期交付的环境、数量与线上 CI 状态。本轮改动及证据见[完整门禁](NEXT_RELEASE.md)、[任务登记与产品决策](../iterations/RESEARCH_NEXT.md)、[研究质量及运行实测](NEXT_RESEARCH.md)和[知识检索](NEXT_KNOWLEDGE.md)。

记录日期：2026-11-28。目标仓库：[shaxiaoguang123/github-home](https://github.com/shaxiaoguang123/github-home)。

**当前状态：核心功能、68 项真实后端测试、47 项组件测试、生产构建、真实浏览器流程及全部 260 张矩阵的人工审查已有完成证据；已执行验收范围内，未解决 P0／P1 为 0。** 最新源码 `1f74bf18ef298b8c05cfe30e930fbdbf8a7713b5` 对应的 **CI6 已完整通过36项：23功能＋13视觉／交互／axe，0失败／跳过**；两job均success。正式状态表另列9组尚未逐项执行的UI或断网验证，以及可选DOCX未实现，核心流程通过不覆盖这些边界。最终Git记录见第12节。保留的非阻断 P2 和未实测边界见第 10 节，既往失败见 [CI_HISTORY.md](CI_HISTORY.md)。

## 1. 交付概览

Margin 是单管理员使用的个人知识与面试学习空间，包含独立的公开个人网站和私有学习工作台。核心流程是录入／导入资料、整理原始 Markdown、主动回忆、按 FSRS 复习，再用真实计时、任务和复盘记录跟踪学习。

公开网站与工作台共享内容数据库，但使用不同的后端响应投影。题目公开不会自动公开个人回答、私人笔记、收藏、熟练度、复习日志、学习时长或原始附件；原始面试记录保持私有，可另行发布经过整理的总结。

实现采用 React、TypeScript、Vite、FastAPI、SQLAlchemy 2、Alembic 和 SQLite。本地 CPU OCR 使用 RapidOCR／ONNX Runtime；系统不调用大模型，不要求 GPU、Redis、Celery、Docker 或在线判题服务。首次安装需要获取依赖，核心业务设计为使用本地已安装资源和本地服务；未单独执行断网条件下的整套验收，不将这一设计当作断网实测结果。

初始数据包括任务书要求的八个知识方向及全部子主题，不自动创建管理员密码。个人履历保持可编辑空状态；原创演示内容须由管理员明确选择添加，不伪造历史学习成绩。

### 当前验证状态

| 项目 | 实际状态 | 证据 |
| --- | --- | --- |
| 后端全套业务／安全／OCR | **68 passed，0 failed，0 skipped；35.33 秒**，含 9 项实际 CPU OCR | [BACKEND_TEST_REPORT.md](BACKEND_TEST_REPORT.md) |
| 前端完整组件与静态检查 | **47 passed，8 个文件，4.99 秒**；TypeScript、ESLint 通过 | [FRONTEND_TEST_REPORT.md](FRONTEND_TEST_REPORT.md) |
| 最后摘要调整与生产构建 | 摘要 helper 定向 **2/2 通过**、相关 ESLint 通过；最新完整构建 **17.73 秒，4,802 个模块** | 同一前端报告；定向 2 项属于既有 47 项，不重复累计 |
| 真实 HTTP 生产入口 | 隔离数据目录下启动成功；静态路由与健康接口通过 | [local-runtime-results.json](local-runtime-results.json) |
| 真实 CPU OCR | 19 项导入测试通过，其中 8 项实际 OCR；安全测试另有 1 项实际 OCR | [OCR_ACCEPTANCE_REPORT.md](OCR_ACCEPTANCE_REPORT.md) |
| 1000 题性能 | 真实 API 基准及生产前端／Uvicorn TCP／官方浏览器基准均已完成 | [API 性能](PERFORMANCE_REPORT.md)、[浏览器性能](BROWSER_PERFORMANCE_REPORT.md) |
| 最新完整远端浏览器套件 | **CI6：36 项通过＝23 功能＋13 视觉／交互／axe**，0失败／跳过；分别2.5／9.5分钟 | [BROWSER_TEST_REPORT.md](BROWSER_TEST_REPORT.md)、[CI 历史](CI_HISTORY.md) |
| 最新两项独立浏览器回归 | 响应式分类 **1/1，9.666 秒**；图表／数字动效 **1/1，24.8 秒** | [分类行为结果](tablet-category-results.json)、[图表动效审查](INTERACTION_REVIEW_CHARTS.md) |
| 视觉矩阵与人工审查 | 完整本地视觉套件 **13/13，9.3 分钟**；260 张全部审阅，42 张修复后定向替换并复查 | 四份尺寸报告及 [矩阵运行清单](visual-matrix-run-summary.json) |
| 图片证据附件 | **354 张，27,107,487 bytes**；附件已生成并可随交付提供，图片不提交 Git | [图片清单与 SHA256](visual-evidence-manifest.json) |
| 最新远端 CI／Git交付 | **CI6双job成功；交付分支main，应用源码与受验版本一致** | [CI6 46156370828](https://github.com/shaxiaoguang123/github-home/actions/runs/46156370828)，源码 `1f74bf18`；第 12 节 |

## 2. 实际技术版本与运行方式

下列为本地环境实际读取的安装版本，不是只看依赖范围推测。精确安装以 [Python 锁文件](../../backend/requirements.lock) 和 [前端锁文件](../../frontend/pnpm-lock.yaml) 为准。

| 层次 | 实际版本 |
| --- | --- |
| 运行时 | Python 3.12.14；Node.js 24.22.3；SQLite 3.53.1 |
| 前端核心 | React／React DOM 19.3.1；TypeScript 5.8.3；Vite 6.4.6 |
| 编辑与展示 | CodeMirror React 4.25.13；Motion 12.43.0；Mermaid 11.17.2；ECharts 5.6.0 |
| 后端核心 | FastAPI 0.165.0；Pydantic 2.14.4；Uvicorn 0.55.0 |
| 数据库 | SQLAlchemy 2.0.58；Alembic 1.20.1 |
| 学习调度 | FSRS 6.3.3 |
| OCR／文档 | rapidocr-onnxruntime 1.4.4；ONNX Runtime 1.32.0；pypdf 6.21.4；pypdfium2 4.30.0；Pillow 12.3.0 |
| 验证工具 | pytest 9.2.0；Ruff 0.17.6；Vitest 3.2.7；Playwright 1.65.1 |

本机使用 Linux；CI 使用 Ubuntu、Python 3.12、Node.js 22 和 Playwright 官方 Chromium 安装流程。最终本地浏览器验收使用官方 Chrome for Testing **159.0.8154.6**。不同环境的结果分别记录，不把本地 Node 24 的一次通过当成所有平台均验证。

## 3. 架构与数据模型

生产模式由 FastAPI 同源提供 `frontend/dist` 与 `/api`，默认监听 `127.0.0.1`。开发模式由 Vite 代理 API。服务器端会话、CSRF 和内容权限检查在后端执行，前端路由只负责交互。

```mermaid
flowchart TD
    UI["React 公开页面与工作台"] --> API["FastAPI 权限与业务接口"]
    API --> DB["SQLite 持久化数据"]
    API --> Files["私有附件目录"]
    OCR["独立 CPU OCR 进程"] --> DB
    OCR --> Files
    Backup["校验备份与恢复"] --> DB
    Backup --> Files
```

| 领域 | 实际模型／组织方式 | 一致性与隐私设计 |
| --- | --- | --- |
| 账号 | AdminUser、AuthSession、LoginAttempt | 单管理员约束、Argon2id、散列会话标识、限流和撤销 |
| 网站 | SiteSetting；导航／模块配置为结构化值 | 服务端校验；公开配置只投影展示字段 |
| 内容 | Content、ContentRevision、Category、Tag | kind 区分七种内容；共享版本、分类、发布与回收站 |
| 个人学习 | PersonalState、ReviewCard、ReviewLog | 个人状态与公开内容分开；FSRS 算法状态与手工掌握度分开 |
| 练习 | PracticeSession、PracticeAnswer | 保存题序、回答、进度和用时；评价幂等 |
| 目标与时间 | Plan、Task、StudySession、DailyReflection、LearningEvent | 父子关系防循环；真实任务／里程碑进度；暂停与跨日区间 |
| 资料导入 | Attachment、AttachmentReference、ImportJob | 源文件私有；页、草稿、校对结果为持久化 JSON；确认后事务入库 |
| 审计 | AuditLog | 保存操作元数据，不记录密码、会话令牌或 OCR 全文日志 |

正文保留原始 Markdown，状态／日期／排序等使用结构化字段；算法多解、项目多图等放在受约束的扩展数据中。模型没有机械地为每个建议概念另建表。

SQLite 启用外键、WAL、busy timeout；实际 Alembic 迁移建立表、约束和索引。时间统一存为 UTC，日历／统计边界用管理员时区。验收发现 SQLite 常规 DateTime 会丢失时区标记，已通过统一的 `UTCDateTime` 绑定／读取与响应规范化修正；旧无偏移记录按 UTC 解释，纯日历日期保持不变，两项跨模块回归已纳入完整 68 项测试。内容软删除保留历史，永久删除采用明确外键策略；分类移动、批量修改、导入确认和恢复有事务边界。详见 [架构与 ER 图](../../ARCHITECTURE.md)、[模型](../../backend/app/models.py) 和 [接口契约](../architecture/API_CONTRACT.md)。

## 4. 功能覆盖

逐项对照第 6–32 章、实现文件、命名测试及边界的完整清单见 [FEATURE_COVERAGE.md](FEATURE_COVERAGE.md)。下表概括已验证的核心子项；“已实现且验证通过”仅指列出的操作和证据范围，不能扩大为所有字段组合、平台或设备均已穷尽测试。完整正式状态表共49个分组行：39行已实现且验证通过、9行已实现但尚未完成验证、1行可选DOCX未实现。未逐项操作的编辑器全屏、剪贴板／拖放、复制／放大，以及部分分类、文件、仪表盘和学习数据维护UI，均在该表单列；这些分组行不是测试用例数。

| 模块 | 已实现的主要行为 | 验证层次 |
| --- | --- | --- |
| 个人网站／项目／博客 | 个人资料、Markdown About、项目多图／链接、文章、页面、排序、置顶、导航与模块配置 | **已实现且验证通过：** API／组件、相关配置及匿名访问 UI、五种尺寸两种主题矩阵；摘要修复后重拍复查 |
| Markdown | CodeMirror 编辑／分栏／预览／全屏、公式、Mermaid、代码、目录、图片粘贴／拖拽、保存与历史 | **已实现且验证通过：** 真实编辑／保存／刷新／导出／版本流程，表格、KaTeX 与实际 Mermaid SVG；冲突及渲染安全由后端／组件覆盖 |
| 题库与分类 | 八棵默认知识树、自由增改移并、标签别名、详细答案字段、搜索筛选、收藏、错题、掌握度 | **已实现且验证通过：** 数据库集成、内容／分类实际 UI；390／768 父子分类、真实数量及分页回到第一页 |
| 练习与 FSRS | 随机／顺序／回忆／专注／自测、恢复会话、自评、真实调度、历史、暂停／恢复／手调计划 | **已实现且验证通过：** API、保存状态组件及真实练习／评分／会话恢复 UI；评分回执和下一题实际命中复验 |
| 文档导入 | 真格式检测、PDF 按页提取、CPU OCR、原图校对、规则拆分、可编辑预览、事务确认、取消／重试 | **已实现且验证通过：** 真实文件／CPU OCR、实际导入校对确认及失败／重试 UI；原始文本保留和事务回滚另有后端覆盖 |
| 算法笔记 | 多解法、语言／代码／复杂度、边界／优化／感悟、收藏掌握度、复习入口 | **已实现且验证通过：** 实际 UI 创建、多解编辑、复杂度／感悟、搜索、重编辑及导出；后端检查持久化 |
| 面试复盘 | 私有结构化记录、转题目／任务、导航关联、加入今日复习、独立公开整理总结 | **已实现且验证通过：** 真实 UI 录入及转换、关联链接；公开投影、只读能力字段、引用与复习动作有后端／组件回归 |
| 计划与任务 | 长短期目标、树、里程碑、关联内容、真实进度、列表／看板／日历、重复和子任务 | **已实现且验证通过：** 长短计划／相关任务／到期日期／完成进度／日历 UI，拖动与真正方向键替代操作；循环和重复规则由后端覆盖 |
| 工作台／统计／计时 | 可配置仪表盘、真实热力图／趋势、日周月、分类统计、暂停恢复、跨日和手修正 | **已实现且验证通过：** 真实计时按钮及刷新恢复、CSV；日周月／详情／快速切换、普通与减少动态图表和数字，另有跨日集成及千题测量 |
| 管理 | CRUD、批量、回收站、文件引用、配置、账号、审计、复习数据维护 | **已实现且验证通过：** 后端集成、相关组件与设置／文件／批量管理浏览器流程；未宣称所有字段组合均经手工穷举 |
| 权限与搜索 | 模块＋内容双层权限、专用公开投影、附件另授权、分类／搜索过滤、分组 Command Palette | **已实现且验证通过：** API 安全、真实匿名访问、搜索输入／方向键／Enter／Escape；模块关闭后的服务端拒绝 |
| 数据安全 | Markdown／JSON／CSV／附件导出，完整备份、清单／哈希／schema 校验、预备份与恢复 | **已实现且验证通过：** 实际 UI 下载／校验／恢复／重新登录，数据库与附件往返及恶意归档回归 |

仪表盘已专项核对：长期与短期 active 目标均展示，最近面试有实际内容链接，笔记／题目／OCR 有快捷入口。状态和图表来自数据库，动画只显示真实目标值。

## 5. 实际测试与修复记录

### 后端

执行 `.venv/bin/pytest -q backend/tests --tb=short` 得到 **68 passed，0 failed，0 skipped，35.33 秒**：37 项核心、2 项跨模块 UTC 回归、19 项导入、10 项独立安全测试；其中 9 项实际执行 CPU OCR。测试使用独立临时 SQLite、原创合成材料和随机测试密码，不访问真实个人资料。

覆盖认证与撤销、CSRF／Origin、主机与请求大小、默认分类、循环／合并、版本与冲突、原子批量、中文搜索、公开投影、FSRS／幂等、计划／任务、跨午夜计时、附件、备份恢复、CLI 和迁移。详情与原始命令见 [后端报告](BACKEND_TEST_REPORT.md)。

私有响应的 `is_published_summary` 只读能力字段已包含“原记录 false／总结 true／匿名无字段／禁止伪造请求”的断言，并随完整 68 项重跑通过。早期定向 1 项结果属于历史证据，不额外累计，也不再作为尚待全套验证的缺口。UTC 两项回归在旧实现下失败，在统一修正后通过，覆盖新鲜数据库读取及非 UTC 输入的同一时间点保持。

### 前端

最近完整本地运行 **8 个文件、47 项 Vitest 全部通过，4.99 秒**，TypeScript 和 ESLint 通过。分布为 20 UI、6 import、4 practice、6 relations、2 public、6 command-palette、1 delimited-input、2 markdown-excerpt。覆盖共享按钮／弹窗、Markdown 安全、主题与日期、导入编辑状态、练习自动保存、内容关系、服务端上下篇、搜索分组／键盘、分隔字段自然输入、响应式分类及摘要清理。

修复了共享 Slot 子节点运行错误、保存回调过期、失败导入零页面文本恢复、练习最终保存竞态、公开总结能力、任务链接、分隔符被立即删除、以及表单提示被错误纳入字段可访问名称的问题。组件用例使用明确替身，不能代称真实 OCR 或浏览器验收。

最后一次摘要表格清理后，已有 `markdown-excerpt` 用例又定向 **2/2 通过**，helper 与测试文件的 ESLint 通过。最新完整生产构建成功，**17.73 秒、4,802 个模块**。完整组件运行、最后定向回归和生产构建分别记录，不将定向两项重复加到 47 项中。详见 [前端验证报告](FRONTEND_TEST_REPORT.md)。

### 真实浏览器、视觉及交互：已完成的证据

CI5 源码 `b341ca26159abd1ca28566b789124e0d49d24fd7` 的两个实际 job 均为 success：**21 项功能流程通过（2.2 分钟）＋13 项视觉／交互／axe 通过（8.7 分钟）＝34 个不同用例**，无失败／跳过。两个 job 分别重跑后端及组件，重复运行不能相加为更多不同测试。[CI5 实际运行](https://github.com/shaxiaoguang123/github-home/actions/runs/46154782994)

本地官方浏览器独立完成 **13/13 视觉套件，9.3 分钟**，产生 26 页面 × 5 尺寸 × 2 主题的 **260 张矩阵截图**。所有矩阵 JSON 记录文档横向溢出 0、页面错误为空；人工仍发现小屏分类入口缺失，说明自动指标不能替代实际读图。该 P1 已修正为带层级的原生下拉框，并通过真实父／子分类、结果计数、恢复全部及分页重置操作复验：**responsive 1/1，9.666 秒**。

图表及数字增加独立真实用例：**chart_motion 1/1，24.8 秒**。已实际查看普通／减少动态图表采样与原始 trace 画面，核对日／周／月切换、详情、快速操作和中途离开。工作台新数值以淡入显示，减少动态模式直接显示；没有把它描述为逐整数滚动的计数动画，也未从采样估算 FPS。[图表动效报告](INTERACTION_REVIEW_CHARTS.md)

完整 260 张截图已经分工实际审阅：390×844 手机 52 张、768×1024 平板 52 张、1366×768 笔记本 52 张、1440×900／1920×1080 桌面各 52 张、合计 104 张。修复后定向重拍 **42 张受影响文件**：小屏分类 12、博客摘要 10、主动回忆／显示答案 20，并逐项重新打开检查。42 张是原矩阵文件的替换，不能累计为 302 个独立矩阵页面。当前已执行范围内 **0 个未解决 P0／P1**；少量 P2 和首屏之外的证据限制仍明确保留。

曾发现并闭环的实际问题包括：内容工具类冲突导致题库主区空白、长侧栏品牌越界、OCR 历史按钮被内部裁切、标题 ARIA 和对比度、小屏公开导航与插画横向溢出、UTC 时间序列化、分类入口缺失、摘要带出 Mermaid／表格标记、Space 对比度，以及评分浮层短暂覆盖下一题。评分反馈改为卡片内状态消息，测试等待回执并实际点击可命中的下一题；任务键盘证据也改为真实 ArrowUp／ArrowDown，等待目标列显示后才截图。旧失败画面和修复记录保留。

证据分别见 [浏览器总报告](BROWSER_TEST_REPORT.md)、[交互审查](INTERACTION_REVIEW.md)、[工作流画面](INTERACTION_REVIEW_WORKFLOWS.md)、[手机](VISUAL_REVIEW_MOBILE.md)、[平板](VISUAL_REVIEW_TABLET.md)、[笔记本](VISUAL_REVIEW_LAPTOP.md)、[桌面](VISUAL_REVIEW_DESKTOP.md)。六核心页 axe 的 serious／critical 检查通过，仅表示该自动覆盖范围，不等同完整 WCAG 认证。

### CI 历史与最终完整门禁

第一轮远端 CI 在 Ruff 导入分组失败；已通过显式 first-party 配置修正。第二轮 **26 项浏览器测试在初始登录字段定位处全部失败**；真实截图／Trace 揭示密码提示进入字段名称，随后修正共享 Field。第四轮又分别暴露应用布局问题和异步测试时序问题。失败没有删除；后续通过结果与旧失败分开记录，详见 [CI_HISTORY.md](CI_HISTORY.md)。

早期本地 `/usr/bin/chromium` 只有包装脚本，官方下载返回 403。随后发现现有 `/tmp/chromium`（Sparticuz Chromium 158.0.8127.0），在普通 uid 1000 下以 `--no-sandbox` 成功完成渲染、点击、截图及两个独立 Cookie context 的最小探针；它用于加快本地迭代，最终 CI 仍使用官方 Playwright 浏览器。

上述早期最小探针仅用于定位环境；最终业务及视觉结论来自后续官方 Chromium 159 的实际运行。最新 **CI6 [46156370828](https://github.com/shaxiaoguang123/github-home/actions/runs/46156370828)，源码 `1f74bf18`，已完整通过36/36：23功能2.5分钟、13视觉9.5分钟，0失败／跳过，两job均success**。flows job同时取得68后端／26.24秒、47组件／5.17秒及构建12.26秒；visual job相同68后端／34.75秒、47组件／8.34秒及构建19.84秒，重复执行不累加。[实际运行快照](ci6-results.json)。

既有场景A的API注销以外，又完成一次[真正退出按钮的独立UI补证](AUTH_UI_REVIEW.md)：新临时库、UI初始化、刷新保持、点击退出、当前及旧会话401、保护路由、重新登录，9项检查通过3.232秒。该流程不增加CI的唯一用例数，也没有生成额外图片。

### 可复现命令

```bash
# 后端全部测试，包括真实 OCR
.venv/bin/pytest -q backend/tests --tb=short
.venv/bin/ruff check backend
# 前端
pnpm --dir frontend typecheck
pnpm --dir frontend lint
pnpm --dir frontend test
pnpm --dir frontend build
# 默认测试脚本先运行非 OCR 后端和前端门禁
bash scripts/test.sh
# 在默认门禁后追加真实 OCR / 真实浏览器
bash scripts/test.sh --ocr
pnpm --dir frontend exec playwright install chromium
bash scripts/test.sh --e2e
```

## 6. OCR、性能与来源证据

OCR 采用逐页原生文本优先、需要时才识别的流程。真实材料包含原生 PDF、扫描 PDF、混合多页 PDF、中文及中英 PNG／WebP、低质量 JPEG、180°图片、编号 Markdown、两类损坏 PDF 和重复文件。原始框、置信度、文本与耗时保存在 [OCR_ACCEPTANCE_RESULTS.json](OCR_ACCEPTANCE_RESULTS.json)。

独立测量中，原生 PDF 为 0.542 秒，中英图片 1.360 秒，扫描 PDF 1.101 秒，倒置图片 1.810 秒。数字仅对应这些小型原创样本；例如 `RAII` 被识为 `RAlI` 的误差被保留，用户需要校对，没有用标准答案替换 OCR 输出。[OCR 报告](OCR_ACCEPTANCE_REPORT.md)

API 性能测量使用 Linux、AMD EPYC 9V74，进程可见 9 个逻辑 CPU；临时库 1000 题、80 笔记、120 次真实 FSRS 评价。每项预热两次、测量 25 次，p95 按 nearest-rank 计算。

| 查询 | 中位数 | p95 |
| --- | ---: | ---: |
| 题库第一页 | 33.56 ms | 36.96 ms |
| 题库第 25 页 | 37.07 ms | 56.83 ms |
| 中文双字搜索 | 12.98 ms | 26.55 ms |
| 中文单字搜索 | 10.59 ms | 18.06 ms |
| C++ 搜索 | 9.35 ms | 16.07 ms |
| 365 天统计 | 87.14 ms | 172.28 ms |

API 基准进程峰值 RSS 约 153 MiB，不含浏览器和其他进程。这是 TestClient 的真实 ASGI／数据库耗时，不含 TCP、页面渲染或并发压力，不能外推为目标笔记本的速度保证。[性能报告与方法](PERFORMANCE_REPORT.md)、[逐次数据](performance-results.json)

另完成了 **1000 题、80 笔记、120 条真实 FSRS 评价**的浏览器基准。它使用生产前端、真实 Uvicorn TCP 服务和官方 Chrome for Testing 159.0.8154.6，在 1440×900 浅色、默认动效下测量。每项预热 1 次后保留全部 5 次样本；p95 按 nearest-rank 计算，样本只有 5 个时等于该组最大值。

| 真实浏览器操作 | 中位数 | p95 |
| --- | ---: | ---: |
| 题库完整导航至实际 30 行及总数就绪 | 478.785 ms | 497.717 ms |
| 第一页到第二页 | 195.816 ms | 297.806 ms |
| C++ 防抖搜索 | 414.215 ms | 463.938 ms |
| 中文「内存」防抖搜索 | 397.545 ms | 440.612 ms |
| 统计数据与图形首次就绪 | 628.835 ms | 690.338 ms |

浏览器终点等待真实响应、对应 DOM 或四张已绘制的统计画布，再经过两次 `requestAnimationFrame`。搜索包括当前 250 ms 防抖，不含人工逐字输入；统计终点不等待所有 400 ms 图表动画结束。实际题库显示“1000 条”，每页 30 行，并非一次渲染 1000 行。测量前协调暂停了团队其他浏览器／CPU 测试，但共享主机的外部负载不可控制。

这些是共享 Linux／AMD EPYC 9V74 环境中、报告所记构建哈希上的可复现基线；**不是 Ryzen 5 5600H 实机测量，也不是 LCP、INP、FPS 或互联网生产长尾承诺**。原始逐次样本、构建哈希、负载及计时定义见 [真实浏览器性能报告](BROWSER_PERFORMANCE_REPORT.md) 和 [原始结果](browser-performance-results.json)。

调研记录区分实际网页访问、源码阅读与失败后的替代来源；第三方品牌、文章、题库和个人材料没有批量导入。使用的架构／交互机制和许可证处理可追溯到以下文件：

- [设计调研](../research/DESIGN_RESEARCH.md)：EXIST-D、Shiro、Nim、Motion Primitives、Linear 等的实际访问、固定提交与设计取舍。
- [参考项目台账](../research/REFERENCE_PROJECTS.md)：Outline、SiYuan、Joplin、Anki、Py-FSRS、PaddleOCR／RapidOCR、pypdf、CodeMirror 等实际阅读范围。
- [技术兼容性](../research/TECH_RESEARCH.md)、[动效调研](../research/MOTION_RESEARCH.md)、[源码读取清单](../research/SOURCE_FETCH_MANIFEST.json)：实际接口、库版本、模型与安全配置依据。
- [独立安全审查](SECURITY_REVIEW.md)：ZIP 路径别名、恢复 journal、schema 篡改、PDF 资源边界和日志轮转的发现、修复与回归。

## 7. 安装、初始化与启动

建议使用 **Python 3.12、Node.js 22 或 24、pnpm 10**；本轮实际 Python 是 3.12。安装前准备 Git 和这些运行时，依赖进入项目虚拟环境。完整说明见 [README](../../README.md)。

```bash
git clone https://github.com/shaxiaoguang123/github-home.git
cd github-home
# 若系统提供 Corepack
corepack enable
corepack prepare pnpm@10.11.0 --activate
bash scripts/setup.sh
bash scripts/install-ocr.sh
```

安装脚本建立 `.venv`、安装锁定依赖、安装前端并迁移数据库；OCR 检查脚本实际加载本地检测／方向／识别模型。没有 uv 时脚本使用标准 venv＋pip。Ubuntu 若缺少 venv，请先安装对应 Python venv 包。

第一次启动后访问 `/login`，自行设置用户名与至少十位密码；没有默认账号密码。也可使用隐藏输入的 CLI：

```bash
bash scripts/admin.sh create-admin
# 忘记密码时，在能够访问本机数据目录的终端执行
bash scripts/admin.sh reset-password
# 仅明确需要演示内容时执行
bash scripts/admin.sh seed-demo
```

```bash
# 开发：Vite 5173，FastAPI 8000
bash scripts/dev.sh
# 生产：构建后由同一 FastAPI 服务提供页面及 API
bash scripts/build.sh
bash scripts/start.sh
# 默认访问 http://127.0.0.1:8000
```

启动脚本检查迁移，Ctrl+C 结束所启动的服务进程。独立迁移命令为 `.venv/bin/alembic -c backend/alembic.ini upgrade head`。OpenAPI 在 `/api/openapi.json`，交互文档在 `/api/docs`，健康检查为 `/api/health`。

| 配置 | 默认／含义 |
| --- | --- |
| HOST／PORT | loopback；生产 8000，开发前端 5173 |
| WORKSPACE_DATA_DIR／DATA_DIR | 默认仓库 `data/`；内含 workspace.sqlite3、uploads、backups |
| DATABASE_URL | 默认指向该目录 SQLite；改变数据库引擎需要适配搜索等逻辑 |
| COOKIE_SECURE／SESSION_HOURS | 本地 HTTP false；HTTPS true；默认 336 小时 |
| OCR_WORKER_ENABLED | 默认 1；测试或独立管理 worker 时可设 0 |
| ALLOWED_HOSTS | 默认 localhost、127.0.0.1、IPv6 loopback 和 testserver |

可从 `.env.example` 建立本机配置。公开内容开关只决定应用访问权限，并不会把本机端口开放到互联网。数据、上传、备份、令牌和真实配置不进入源码仓库。

## 8. 日常使用与资料导入

1. 在设置中填写个人资料、模块权限与时区；不准备分享的内容保持私有。
2. 在知识库创建题目或笔记；答案可以稍后补充。使用分类／标签组织内容，Ctrl／Cmd+K 搜索，编辑器 Ctrl／Cmd+S 保存。
3. 进入“文档导入”，选择 PDF、PNG、JPEG、WebP、Markdown 或 TXT，可批量、拖拽或粘贴图片。任务保存在数据库，关闭页面不丢失任务记录。
4. 对照原图、页码、文字框与置信度校对；可以重识别指定页、合并断行、查找替换。失败任务保留源文件，支持重试或人工恢复文字。
5. 按标题、编号、问答、自定义正则或手选拆题，或保存整篇笔记；预览中调整答案、顺序、分类、标签、难度和重复项处理。
6. 确认入库后才创建内容；默认私有并保存来源附件。重复确认返回原结果，部分错误使整批回滚。
7. 使用主动回忆先回答再看答案；四级自评交给真实 FSRS 更新到期时间。暂停／恢复／手调到期不会伪造新评分；重置需要确认。
8. 用目标、任务、专注计时与每日复盘记录真实学习；统计说明区区分事件、时长、独立题目、评分和任务完成率。

## 9. 导出、备份与恢复

单篇内容可导出 Markdown；分类／全部内容支持 Markdown ZIP 或 JSON，批量 ZIP 含附件；学习记录支持 CSV。完整备份包含 SQLite 快照、全部附件、格式版本、文件清单和 SHA-256 校验值。

```bash
bash scripts/backup.sh
# 使用 CLI 恢复前停止正在运行的服务
bash scripts/restore.sh /absolute/path/to/backup.zip
```

CLI 恢复先验证，再要求明确输入 `RESTORE`；也可在管理界面上传校验并确认恢复。系统在替换前自动保存当前备份，检查归档路径、大小、膨胀比例、清单、哈希、数据库版本与结构，隔离 worker 后切换 DB／附件。失败有回退 journal，成功使所有会话失效，需要重新登录。

备份目录与数据库同盘不等于灾备，应把重要备份复制到独立、受保护的位置。50 MB 单文件、200 页 PDF、512 MB 完整备份是当前限制；OCR 预览最长边 2200 px、每任务预览总量 128 MB，worker 日志有容量轮转。

## 10. 扩展、维护与已知边界

新增内容字段先修改后端请求模型／白名单与 API 契约，再更新界面类型；公开投影不能自动跟随数据库完整对象。模型结构改变必须新增 Alembic 迁移。核心入口为 `backend/app`、`frontend/src/pages` 和共享组件，约定见 [AGENTS.md](../../AGENTS.md)。

分类是可编辑数据，无需改代码即可扩展。新内容类型可复用 Content 的版本、附件、回收站机制；新统计必须说明口径并源自真实记录；OCR 更换引擎时保留原文、来源、人工校对和事务确认边界。PostgreSQL 需要替换 SQLite FTS5／存储适配，不能仅改 URL 就宣称完成迁移。

### 保留的非阻断 P2

以下问题在主要操作仍可完成的情况下保留，未被写成“全部视觉完美”：

| 范围 | 仍保留的观察 | 实际可用边界 |
| --- | --- | --- |
| 手机文章 | 个别长标题末字单独换行；暗色页面中的 Mermaid 绘图区仍为浅底 | 文字和图形可读，正文未被遮挡；后续可优化标题排版和图形主题 |
| 手机文件表 | 宽表使用容器内部横向滚动，但首屏滚动提示较弱 | 右侧字段需横向滚动，不是整页溢出；主要上传和筛选入口可见 |
| 平板项目列表 | 单个项目卡片偏窄、折行较多，右侧留白较大 | 搜索、卡片链接、标签和分页可用 |
| 平板 OCR 校对 | 双栏默认缩放下原稿细字偏小 | 保留原图且有放大控件，可继续校对；未通过改写源图片制造清晰度 |
| 首次公开页面加载 | 异步网站配置就绪前会短暂显示默认品牌／标题 | 配置返回后显示保存值；未造成权限泄露或操作阻塞，后续可改善首屏文案切换 |

分类入口、博客摘要源语法、Space 提示与评分浮层覆盖已分别复验关闭，不再列为未解决 P2。截图为视口捕获；长表单、答案／评分、日历后半月或下方图表需要滚动，报告不把首屏之外内容表述为已逐像素审查。动效专项也只描述实际保留的帧，没有扩展为全部图表／所有主题／全部设备的逐帧验收。

### 平台、格式与验收边界

- 可选 DOCX 导入未实现；已支持格式以导入说明为准。
- 用户 Ryzen 5 5600H／32 GB／RTX 3050 Ti 笔记本没有实际基准；当前 CPU 性能数字不能直接外推。默认 OCR 不使用该 GPU。
- Windows／WSL 和 macOS 有运行说明／脚本，但本轮未在对应系统实机执行。Windows 原生 Python 不是已验收路径。
- OCR 不保证复杂表格、多栏、手写、任意旋转／透视及数学公式完全正确；保留低置信度结果，需要人工校对。
- 真实浏览器验收以已记录的官方 Chromium／Linux 环境为准，没有执行 Safari、Firefox、iOS 或 Android 实机认证；五种视口模拟不等同五种硬件实测。
- 六核心页自动 axe 检查及键盘回归有通过证据，但没有进行完整人工屏幕阅读器审计或取得 WCAG 认证。
- 图表专项首次与另一截图浏览器并发时出现 `Target crashed`；没有证据确定原因。停止其他浏览器后，同源码、同断言、全新数据库独立运行 1/1 通过，原失败仍保留，不据此宣称跨环境稳定性保证。
- CI6已完整通过36项；另有9组UI／断网行为尚未完成独立验证，见正式状态表。没有把后端／组件通过、界面存在或其他流程通过当作这些具体操作已经验收。

## 11. 验收图片附件与证据保存

本次交付提供完整图片附件 **`margin-visual-evidence.zip`**，已成功生成并可随本次交付提供。附件保留原始 `docs/testing/...` 路径，解压到仓库根目录后即可恢复各审查报告的图片引用。

| 附件项目 | 实际值 |
| --- | --- |
| 原始图片数量 | **354 张**，包括最终 260 张矩阵及修复前、交互、图表、性能等图片证据 |
| ZIP 文件字节数 | **27,107,487 bytes** |
| ZIP SHA-256 | `9a53eff906bb8dde89ce90bfbebb646f486a60340033654a0366453f7908dfe3` |
| 路径、字节数与逐文件 SHA-256 | [visual-evidence-manifest.json](visual-evidence-manifest.json) |

**原始浏览器图片不提交 Git。** 源码仓库保留源码、测试、文本／JSON 审查结果和哈希清单；原始图片随上述附件提供。该归档只包含原创合成验收图片，不包含用户资料、数据库、会话 Cookie、原始 trace／HAR、代码或报告。完整 trace 可能含会话请求头，因此不作为公开源码附件；报告保留脱敏的画面来源、时间戳和结果清单。

354 是附件中的图片文件总数，包含不同用途的证据，不能当成 354 个页面或 354 项测试。42 张修复后重拍覆盖原矩阵同名路径，旧缺陷画面另留在 `before/`；完整矩阵仍为 260 个最终文件。早期失败、修复和后续复验的区别在四份尺寸报告与交互报告中保留。

## 12. 最终 Git 与验收状态

| 最终交付项 | 当前状态 |
| --- | --- |
| 目标仓库 | https://github.com/shaxiaoguang123/github-home |
| 交付分支 | `main`；工作分支`feat/personal-knowledge-workspace`，保留既有历史，采用非强制快进 |
| 完整受验源码提交SHA | `1f74bf18ef298b8c05cfe30e930fbdbf8a7713b5`；对应本地源码快照`dd51ba0e04e2c5f8e85069dab1d34cbbe14e8452`，两者Git文件树已逐项比对一致 |
| 最终报告提交与推送核验 | 最终提交在上述受验源码后只增加／更新Markdown、`docs/testing`报告和证据；应用、依赖锁、测试及工作流不变。包含本报告的提交由`git rev-parse HEAD`取得，完整最终SHA与远端读回结果同时列在本次交付回复中 |
| 历史完整远端结果 | **CI5：34/34通过**，保留原源码／job／时间，不替代CI6 |
| 最新远端 Actions 链接／结果 | **CI6双job success，36/36通过，0失败／跳过**：[46156370828](https://github.com/shaxiaoguang123/github-home/actions/runs/46156370828)，源码 `1f74bf18` |
| 最新测试目录 | **36项：23功能／2.5分钟＋13视觉／9.5分钟**；responsive与chart_motion本地专项也分别通过，但不重复计数 |
| 视觉截图矩阵与人工审查 | **260 张全部实际审查，42 张修复后定向替换并复看；当前 0 个未解决 P0／P1**，保留第 10 节的 P2 与证据边界 |
| 可访问性／动效／交互 | 已记录的六页 axe、键盘／菜单／拖动／计时／练习／图表专项通过；完整认证与未覆盖设备不作推断 |
| 图片交付附件 | **已生成并可随本次交付提供**；354 张、27,107,487 bytes，校验值见第 11 节 |

最终文档提交使用`[skip ci]`，因为应用、锁文件、测试与工作流已经由CI6实际验证且未再改动；它不是一次新的36项运行，也不宣称最终文档提交拥有另一轮成功CI。Git交付按最终完整文件树比较本地与远端，并保留本地构建历史分支；准确最终提交链接在交付回复中提供。既有本地结果、CI5、CI6、专项复验与失败历史继续按各自证据范围保留。

V2 的新增接口、数据库迁移、真实模型评估和浏览器回归单列于 [V2 交付记录](V2_DELIVERY_REPORT.md)。
