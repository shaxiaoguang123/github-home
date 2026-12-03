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
