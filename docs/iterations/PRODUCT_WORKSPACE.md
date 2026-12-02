# Margin 产品工作台

## 基线与研究材料

2026-12-02 通过 `git fetch origin --prune`、`git ls-remote --heads origin` 和提交图核对远端。main 与 feat/personal-knowledge-workspace 同为 223d6f8，feature/margin-v2 为 3a25252，feature/margin-research-next 为 49c91c4。四个分支构成单一祖先链。最后一个分支比 V2 多 20 个提交，已有来源快照、编辑冲突处理、离线检索、审批预算和任务恢复。开发从 49c91c4 建分支，另保留 codex/margin-product-baseline 回滚点。

核对了用户提供的《Margin-项目研究完整报告》以及交付包中的章节、源码档案、实验清单、浏览器样本和限制记录。报告 SHA-256 为 211cf191ccd4433a815393f7244934c64d5d4da54d959c34c2db333d11a73f08。ZIP 的 655 个条目通过完整性检查，SHA-256 为 42d4f3ef769fc83e118a881b269a911c99ff0bbd7b4c207799f2dc2e55141d65。旧报告指出的保存冲突、回到列表丢位置、研究任务中断等问题在选定基线上已有对应实现和回归。原报告建议的四区导航已按本轮明确的三个学习目标重新编排。

## 产品结构与路径

| 区域 | 高频入口 | 次级入口 | 上下文和返回 |
|---|---|---|---|
| 工作台概览 | 上传资料、继续校题、继续笔记、继续研究 | 任务、复习、目标、热力图与活动按现有配置排列 | 从私有侧栏标识或顶部路径返回 |
| 个人题库 | 全部题目、资料导入、主动回忆、间隔复习、错题 | 收藏、算法、面试复盘 | 原始页、草稿、正式题、回答版本各有定位；从编辑器返回保留筛选与页码 |
| 知识笔记 | 技术笔记、检索、新建笔记 | 博客、项目档案、自定义页面 | 以文档标题显示当前位置；保留版本、选区、本地草稿与链接 |
| AI 研究与学习 | 研究记录、学习计划 | 任务、日历、统计、计时与复盘 | 研究计划、来源、预算审批、执行记录与报告共用运行编号 |
| 空间管理 | 分类、文件、设置 | 网站、公开权限、外观、复习、模型、项目档案、账号、备份、日志 | 设置页签可用 URL 定位；命令菜单可直达收起的入口 |

公开首页、列表、详情和统计继续走公开接口及模块开关。公开主页从侧栏底部访问。个人题目集合与公开题目展示沿用各自权限。收藏表达资料价值，错题标记学习困难，复习队列取 FSRS 的实际到期时间。自定义页面与项目展示作为低频发布工具保留。

## 参考交互与取舍

| 参考产品 | 本轮采纳的行为 |
|---|---|
| Linear 与 Raycast | 搜索命令与资料共用键盘入口，折叠低频导航仍可直接到达。[Linear](https://linear.app/docs/favorites) · [Raycast](https://manual.raycast.com/navigation) |
| Notion 与 Outline | 层级导航保留上级入口，文档阅读始终有所在集合。[Notion](https://www.notion.com/help/navigate-with-the-sidebar) · [Outline](https://www.getoutline.com/features) |
| Obsidian 与思源 | 双向关联与块定位适合核对原文，引用需要可回到主体。[Obsidian](https://obsidian.md/help/sidebar) · [思源](https://github.com/siyuan-note/siyuan) |
| AFFiNE 与 NotebookLM | 文档编辑与资料阅读可以切换视图。研究结论旁能打开所选来源。[AFFiNE](https://github.com/toeverything/AFFiNE) · [NotebookLM](https://blog.google/innovation-and-ai/models-and-research/google-labs/notebooklm-discover-sources/) |
| Docling 与 PaddleOCR | 页码、坐标、字符范围和内容类型是可核验数据。表格、公式和阅读顺序需要独立评价；Margin 保留现有 PDFium/RapidOCR 和不可变块标识。[Docling](https://docling-project.github.io/docling/reference/docling_document/) · [PP-StructureV3](https://www.paddleocr.ai/main/en/version3.x/pipeline_usage/PP-StructureV3.html) |
| Open Deep Research | 用分解问题、受限执行、综合和检查组织研究。对个人部署，现有 SQLite 工作者可提供可恢复的执行边界。[官方实现](https://github.com/langchain-ai/open_deep_research) |

本轮通过公开手册、源码和研究包观察参考交互；真实浏览器操作与截图验收针对本地 Margin。

## 工程范围

生产路径复用 React Router、TanStack Query、CodeMirror、SQLAlchemy、Alembic、RapidOCR、FSRS 与原有供应商适配器。本轮新增的题目来源和疑似漏段按不可变文档版本与块 ID 存储或计算；文档提取、疑难页视觉复核、校对队列、内容阅读、Markdown 选区建议和版本差异都有各自的模块。服务端 API 的 session、CSRF 与事务仍由原有入口统一执行。

大页面仍有维护成本。按本轮源码计，Admin、Content、Import、Planning、Practice 与 Research 六个页面均超过 900 行。工作台统计也沿用原有一次装载多类数据的实现。优先拆出了与本轮业务变化直接相关的组件和规则；后续修改设置或计划时需沿实际操作再次划分职责。对外部署、公开权限、持久化和依赖锁定未依赖新增服务。

## 数据与回滚

开发与产品验收使用独立 worktree、临时 SQLite 和独立 localhost 端口。0007 增加私有题目来源索引。部署前使用现有备份入口保存含附件的完整归档；新版启动从旧版本升级时会把含 WAL 已提交记录的数据库快照保存在 backups/pre-upgrade-*.sqlite3。数据库快照与上传目录分开存放。回退时先保全升级后新增的数据，停服务，在另一数据目录配套使用原代码、对应版本数据库及原上传目录，再验证版本、题数、附件和登录。

基线调查曾在已有热重载服务的目录短暂切换源码，触发服务重启。随后读出的个人数据库版本为 0006_research；切换前未读取版本，也没有此次操作的迁移前快照。已校验当时的在线 SQLite 快照，原目录保留在兼容的 49c91c4，8000 健康接口返回 ready。此后所有产品开发和 0007 验收在另一目录进行。为恢复旧代码的运行选择，使用此快照的单独副本执行官方 0006→0004 降级。33 张 V2 业务表的共同字段逐行一致，外键与完整性检查通过；用旧版 3a25252 的生产初始化函数启动其另一份副本，健康检查为 ready。原目录 data/backups 下的 product-service-recovery-20261202-014156.sqlite3 为 0006 在线快照，product-v2-compatible-20261202-014156.sqlite3 为重建的 V2 兼容副本。两者权限均为 0600，未切换正在使用的数据库。

迁移个人库到 0007、将系统部署到对外服务、取消旧公开模块或改变个人资料外发范围仍由所有者决定。当前交付沿用既有权限和确认边界。
