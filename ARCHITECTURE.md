# Margin · Personal Knowledge & Interview Workspace

## 提取边界与人工选择

独立例题编号随分块保存。复杂题重试保留题干区间，沿用任务的次数和 token 上限。程序检查非空块的空白标签。对完整脚注之外的孤立追问段落，仅在首次构造识别草稿时移回未分配区，并保留块 ID 供人工加回。已确认来源、答案版本和学习记录不参与重算。

## 确认记录与评测

确认后的重新解析复用附件并分出新任务。历史来源仍绑定原任务、文档版本和块 ID。确认事务重新核对重复候选。研究详情用同一条联表查询读取报告和任务状态，避免读到尚无报告的完成态。

提示词评测按已确认来源构造文本样本。输入和期望归属分开保存，只有输入进入模型请求。任务固定模型和提示词版本，程序按原始块 ID 评分。评测没有写题库、采纳答案或更新 FSRS 的副作用。

## 个人题库、笔记与研究

私有 /api/analytics/workbench 只投影最近待校资料、活跃笔记和研究记录的 ID 与标题。模拟面试从当前题名与作答创建独立 AIJob，服务端固定模型配置和提示词，逐字校验被引用的回答。按日期和分类统计的困难自评可作为研究来源，建草稿仅存题名、时间和人工评分。联网执行仍须显式选择来源并确认预算。[工作流与回滚](docs/iterations/PRODUCT_WORKSPACE.md)

## Runtime boundary

A single administrator owns a local database and upload directory. The public website and private learning workspace are two views over the same persisted content, with distinct API response schemas. In production FastAPI serves the Vite bundle and `/api` on one origin. Development uses Vite's API proxy. Native startup binds loopback by default; publication of content is an application permission, not an instruction to expose a listening port.

```mermaid
flowchart TD
    Browser["React application"] --> Public["Public projection API"]
    Browser --> Private["Session + CSRF guarded API"]
    Public --> SQL["SQLite / SQLAlchemy 2"]
    Private --> SQL
    Private --> Uploads["Private attachment store"]
    Worker["Single CPU OCR worker"] --> SQL
    Worker --> Uploads
    Backup["Validated backup / recovery"] --> SQL
    Backup --> Uploads
```

## Domain model

The implementation consolidates articles, notes, projects, questions, algorithms, interviews and custom pages into `Content`. Common publication, revision, categorization, attachment and deletion behavior is shared. Long text is stored in Markdown columns; typed common properties are regular columns. Module-specific structured values such as algorithm solutions or project gallery entries live in the `extra` JSON field. That flexibility does not change the public field allowlist.

Private learning state lives in `PersonalState`, `ReviewCard`, `ReviewLog`, `PracticeSession`, `PracticeAnswer` and `StudySession`. A public question never implicitly publishes these records. Interview source records are kept private; a separately editable article is created for a publishable interview summary.

```mermaid
erDiagram
    AdminUser ||--o{ AuthSession : authenticates
    Category o|--o{ Category : parent
    Category o|--o{ Content : classifies
    Content ||--o{ ContentRevision : versions
    Content ||--o| PersonalState : personalizes
    Content ||--o| ReviewCard : schedules
    Content o|--o{ ReviewLog : reviews
    PracticeSession ||--o{ PracticeAnswer : contains
    Content o|--o{ PracticeAnswer : answers
    Content ||--o{ AttachmentReference : references
    Attachment ||--o{ AttachmentReference : referenced_by
    Attachment ||--o{ ImportJob : source
    Plan o|--o{ Plan : decomposes
    Plan o|--o{ Task : contains
    Task o|--o{ Task : decomposes
    Task o|--o{ StudySession : studies
    Category o|--o{ StudySession : groups
    Content o|--o{ LearningEvent : records
    Task o|--o{ LearningEvent : completes
```

The diagram describes actual SQLAlchemy model relationships in `backend/app/models.py`; JSON references such as practice question order and import drafts are not drawn as enforced foreign keys. Tags are centrally managed vocabulary with per-content JSON names. Site configuration, daily reflections, login attempts and audit records are additional tables.

## Integrity, time and deletion

All persisted timestamps are UTC. `UTCDateTime` normalizes offset-aware input before binding and restores an explicit UTC offset when SQLite loads its offset-less DATETIME text. Existing naive database timestamps are interpreted as UTC; API instants include `Z` or `+00:00`, so a browser's local timezone cannot silently reinterpret them. The underlying SQLite column type stays DATETIME and existing backups remain schema-compatible. Calendar dates and daily boundaries use the configured IANA timezone (initially Asia/Shanghai); civil date strings such as task due dates are not converted. SQLite uses foreign keys, WAL and busy timeout. Mutations run in transactions. Category and goal moves must reject cycles. Soft deletion hides content from public, practice and ordinary private listings; explicit trash restoration retains history. Permanent deletion uses foreign-key strategies to preserve historical counts while removing private content.

Content edits have an expected version counter to detect concurrent editing. Revisions store a recoverable snapshot before changes. Every external request is validated by Pydantic and bounded. Audit records contain operation metadata, not passwords or session tokens.

## Authentication and authorization

The single administrator is initialized explicitly; there is no default password or public registration. Passwords use Argon2id. Cookie sessions are server-side, HttpOnly and SameSite; mutating authenticated requests also supply the session's CSRF token. Login failures are limited, logout revokes the session, account changes require the current password. The maintenance CLI resets the password interactively with `getpass`.

An anonymous content request must satisfy all of: correct content kind; module publicly enabled; item `visibility=public`; item `status=published`; item not deleted. Responses are generated through dedicated safe projections. Search and related content reuse the same policy. Attachment access also checks explicit public attachment status and its eligible content references. Private API responses are not shared-cacheable.

## Search

SQLite FTS5 provides indexed text search. Chinese, technical punctuation and very short queries require the supported short-query fallback; the search test matrix includes 中文、单字、两字、English、mixed terms and C++. Permission filtering happens before results are returned. Search highlights are text offsets, not server-generated untrusted HTML.

## Review and study measurements

Py-FSRS owns the scheduling algorithm. Full serialized card state, due date, historical rating, scheduler parameters and review log are retained. Explicit four-level mastery is presented separately from the algorithm's internal state. Forgotten answers mark the wrong-question collection. Retried feedback has an idempotency key and practice answers have a session/question uniqueness constraint.

Learning events, completed tasks, review rows and timed study sessions produce statistics. Activity count, review count, unique reviewed questions, elapsed study time and task completion are separate measures. No population counters or completion rates are generated in the browser. Paused intervals and cross-day sessions require correct elapsed-time aggregation, not wall-clock time since opening the page.

## OCR transaction pipeline

Uploads are content-validated and privately stored under generated names. SHA-256 detects duplicate files. A durable `ImportJob` is processed by a separate worker; web requests enqueue and poll jobs. Native PDF text is evaluated page by page; absent or unusable text triggers rendering and CPU OCR. Original text, correction, pages, confidence and text boxes remain available.

The administrator reviews and splits text before confirming the import. Import drafts can be edited and assigned metadata. Confirmation writes content and source references in one transaction; confirmed jobs retain result IDs and subsequent confirmation is idempotent. Cancellation is checked between processing units, retries remain explicit, and interrupted work is recovered at startup.

## Backup and deployment

Backups contain the SQLite snapshot, attachment bytes and a versioned integrity manifest. Restore validates paths, checksums, expected entries and schema before writing. A current-data safety snapshot is required before applying restoration. Real database files, uploaded documents, model weights and backup archives are excluded from Git.

`docs/architecture/API_CONTRACT.md` is the detailed endpoint contract. `README.md` covers install, migration, administrator initialization, development, production, backup and restoration. `docs/testing/` contains observed verification results and remaining limits; this architecture is a design description and does not itself certify a test has passed.

## V2 扩展

研究工作台复用现有会话、SQLite、AIJob 单工作进程和版本化提示词。迁移 `0005_integrity` 保留附件历史、创建回执和任务领取次数；`0006_research` 增加研究记录、不可变的来源片段、追加式运行事件和内容间版本化引用。项目启动在取得数据目录互斥锁后检查恢复日志并执行迁移。

研究的授权摘要绑定问题、计划、确切片段、模型端点、提示词版本和预算。每个阶段调用前重查选中快照及本地来源资格，结论通过引句原文、位置与来源验证后才能进入报告。SSE 可以从持久游标续读。用户显式保存时才写一篇现有资料库的私有笔记，并在同一事务写入引用和用户操作来源。离线资料笔记使用相同归档路径。[研究与备份验证](docs/testing/NEXT_RESEARCH.md) · [检索及反链](docs/testing/NEXT_KNOWLEDGE.md)

原始文件、文档版本、题目和答案版本具有独立身份。智能复核、答案库、项目档案、模型配置和 Prompt Studio 共用现有会话与 SQLite。OCR 和模型推理分别在独立进程运行。数据流、恢复和事务边界见 [V2 接口约定](docs/architecture/V2_CONTRACTS.md)。

## 2026-12 产品体验升级：阅读、列表与发布边界

本轮继续使用 React、React Router、TanStack Query、Zustand、FastAPI、SQLAlchemy、SQLite、Tiptap/CodeMirror 与既有 FSRS。界面职责拆分不改变领域身份，不增加另一套面试、题库或项目数据库。下面依据当前实现记录，验证结果分别保存在 [设计](docs/testing/PRODUCT_REFINEMENT_DESIGN.md)、[导航](docs/testing/PRODUCT_REFINEMENT_NAVIGATION.md) 和主回归报告中。

### 私有题目阅读共享，公开投影独立

`frontend/src/components/QuestionReader.tsx` 是私有题目阅读契约，由 `Content.tsx` 的侧栏详情和 `Question.tsx` 全屏页共用。它组合题干、`AnswerLibrary`、私人笔记、原口述版、追问、原理、独立代码、易错点、`ContentRelations` 与 `KnowledgeLinks`。布局可折叠内容，但不能因侧栏/全屏切换而遗漏字段。全屏用 h1，侧栏用 h2；阅读动作本身不写作答或 FSRS 记录。

公开页面继续使用 `ContentReading` 和服务端公开字段允许列表，不直接渲染私有 `QuestionReader`。文章有目录/阅读进度，项目有技术栈、封面、图库和介绍；共用 Markdown 能力不等于合并业务展示或公开私人答案。

### URL 承担可恢复的集合上下文

`frontend/src/lib/collectionRoute.ts` 集中管理搜索、分类、标签、难度、掌握程度、频率、状态、公开状态、排序、页码、删除状态和当前选中项。笔记另外保留 `folder`、`recent` 等目录状态；项目技术档案使用 `project` 和 `q`。页面内返回地址通过 `returnTo` 写入真实链接，React Router state 可补充本次会话的集合 key 和相邻题目顺序，不再作为刷新、新窗口返回路径的唯一来源。

`safeCollection` 仅接受明确允许的私有/公开集合路径，拒绝外部地址、反斜线、片段和控制字符，移除嵌套 `returnTo`。这不是任意 URL 重定向入口。`useCollectionParams` 合并 React Router 过渡中的连续参数修改，浏览器 POP 导航重新采用实际 URL，防止刚输入的搜索词被后一次筛选覆盖。`useCollectionScroll` 在数据准备好后恢复同一会话内保存的滚动位置；位置保存在有界内存映射中，不承诺跨浏览器重启恢复像素位置。

导航目的地统一由 `workspaceNavigation.ts` 描述，面试回顾是正常业务入口；项目的介绍、私有技术档案、关联题目和图片仍处于同一项目上下文。低频工具和更多操作减少首屏占位，但保留真实可访问链接及现有能力。

### 列表摘要与详情按需读取

`frontend/src/lib/contentApi.ts` 的 `collectionQuery` 请求 `/api/content?...&view=summary`；点击侧栏、打开完整页或编辑器则通过内容 ID 读取完整记录。列表摘要不能作为编辑初值或完整题干。

后端 `backend/app/content.py::list_content_data` 保留默认 `view=full` 兼容旧客户端；摘要视图采用专用 `ContentListItem`，正文最多 320 字符，带 `is_summary=true`。列表查询批量读取分类、`PersonalState` 和 `ReviewCard`，摘要读取使用 `load_only` 避免加载省略的长字段；不对每一行单独查询个人状态和复习卡。完整详情、答案版本和关联内容仍由原接口按需提供。

分页、排序与搜索仍由既有数据库完成。回收站搜索明确绕开只维护存活内容的 FTS 索引，查询持久字段及答案关系；恢复时重新建立活跃索引。列表性能结果由相同数据规模的实测报告给出，不以减少前端显示字段推定数据库查询已经减少。

### 发布检查、明确授权与匿名预览

`PublicationPanel.tsx` 先保存当前草稿，再请求 `GET /api/content/{id}/publication-check`。服务端从 **公开投影字段** 和明确关联的附件解析依赖；私有笔记、私人答案和 OCR 原始资料不因出现在内部模型中被加入可自动发布集合。

用户勾选附件后，`POST /api/content/{id}/publication-files` 接收附件 ID 与当前内容版本。后端在依赖读取前锁定并核对版本，整体校验选中项，再写当前内容的 `AttachmentReference.public` 与附件公开标志；它不创建全局 `PublicFileReuse`，不授权其他私有内容引用。原始导入资料不能通过此操作自动公开，缺失、未授权或版本过期会阻止发布流程。

访客预览由 `VisitorPreview` 使用 `credentials: "omit"`、`cache: "no-store"` 重新读取 `/api/public/content/{id}`，不是登录态草稿的另一种排版。`AnonymousReadContext` 让本地图片也通过不带登录凭据的请求读取，只接受同源 `/api/files/{id}/download` 路径，再以 Blob URL 展示；离开时中止请求并释放 URL。预览成功仍受公开模块、内容状态、删除标记及附件引用授权共同约束，管理员登录权限不能替预览补足缺失的公开权限。

### 保留的业务与历史兼容

题库管理知识问题及答案版本；笔记管理长期文档；面试回顾记录一次真实事件、当时回答、薄弱点及后续任务；练习复用题库和原 FSRS；项目沿用原项目档案、证据和关联关系。新入口和共享组件不把这些职责合并。

笔记另存博客经 `backend/app/notebooks.py` 创建独立 article 私有草稿，并以 `BlogSnapshot` 记录源版本；已有绑定文章只在版本匹配、且公开覆盖得到明确确认后更新。之后修改私人笔记不会静默修改已发布文章。新笔记不能直接切换公开，历史公开笔记和既有 URL 保持兼容。原始 interview 记录不能直接发布，公开整理稿沿用现有独立快照路径。

恢复内容默认转为 private/draft；显式 `republish` 仅适用于原本公开发布的记录。恢复对话框说明该选择；恢复操作不会替附件新增授权，附件读取仍须通过独立的公开引用检查，完整发布依赖检查仍属于发布面板流程。本轮不重算用户 FSRS 状态、不替换数据库或编辑器，不使用公开展示需求降低私有 API 与附件权限。
