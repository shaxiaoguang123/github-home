# 第 6–32 章功能覆盖与证据索引

核对日期：2026-11-28。依据为 [原始任务书](../REQUIREMENTS.zh-CN.md) 第 6–32 章和当前仓库代码。本文件把“有实现”“经过后端／组件验证”“经过真实浏览器验证”分开记录，不用接口测试代替浏览器操作，也不把编写了 Playwright 用例等同于用例已通过。

## 证据口径

| 标记 | 已获得的证据 | 适用范围 |
| --- | --- | --- |
| B1 | `.venv/bin/pytest -q backend/tests --tb=short`：**66 passed、0 failed、0 skipped，32.91 秒** | 37 项核心集成、19 项导入、10 项独立安全回归；使用真实临时 SQLite 和真实附件。9 项带 `ocr` 标记的测试实际调用 CPU OCR。详见 [后端报告](BACKEND_TEST_REPORT.md)。 |
| B2 | 发布总结只读能力字段增量：`test_interview_links_and_independent_public_summary` **1 passed，36 deselected，0.58 秒** | B1 后增加 `is_published_summary` 私有响应字段；补充原记录 false、整理总结 true、匿名无字段、请求伪造被拒绝的断言。未因该增量重跑整个套件。 |
| F1 | 前端负责人报告的最近局部门禁快照：TypeScript 通过；ESLint 0 错误／0 警告；Vitest **33 项通过** | 18 项 UI／渲染器、5 项导入、4 项练习、5 项内容关系、1 项公开详情测试。该快照的生产构建正在由负责人确认；此前完整快照构建通过，18.37 秒。随后加入的 Command Palette 修正另行验证，不能把旧快照等同于新代码已全量通过。 |
| F2 | 内容关系 **5 项**、服务端上下篇导航 **1 项**组件测试通过，已计入 F1 的 33 项 | 验证原始面试隐私、整理总结的编辑能力、关联内容／任务导航、加入复习，以及上下篇不依赖当前推荐列表。组件替身不是浏览器或真实 OCR 证据。 |
| F3 | Command Palette 定向组件测试 **6 项通过**（测试 1.70 秒、总计 3.02 秒），对应 ESLint 和全应用 TypeScript 通过 | 覆盖查询中的管理动作、真正类型分组、跨组键盘顺序、匿名路由保护、过时查询及最近访问。真实浏览器结果待 CI。 |
| F4 | DelimitedInput 定向 `user.type` 测试 **1 项通过**（测试 211 ms、总计 1.72 秒），TypeScript 与 ESLint 通过 | 真实逐键输入 `C++, RAII`，验证分隔符保留与父组件外部 reset；组件已用于标签、关联 IDs、技术栈、技能及别名。后端接口未变。 |
| O | [OCR 验收报告](OCR_ACCEPTANCE_REPORT.md)、[原始结果](OCR_ACCEPTANCE_RESULTS.json) | 原生 PDF、扫描 PDF、中文／中英图片、多页、低质量、倒置图、WebP、损坏与重复材料；保留实际识别误差。 |
| S | [独立安全审查](SECURITY_REVIEW.md) | ZIP 非规范路径、结构篡改、恢复日志路径、极端 PDF 页面和日志资源边界等实际回归。 |
| P | [性能报告](PERFORMANCE_REPORT.md)、[原始测量](performance-results.json) | 临时数据库含 1000 道题、80 篇笔记、120 条真实 FSRS 评价；测试 ASGI／数据库请求，不包含 TCP 和浏览器渲染。 |
| E 待确认 | [工作流 E2E](../../frontend/e2e/workspace.spec.ts)、[视觉／交互 E2E](../../frontend/e2e/visual.spec.ts) 已编写 | **编写本表时，远端浏览器完整结果尚未返回。以下所有浏览器验收均按待确认处理。** 首轮 CI 仅运行到 Ruff，不能作为浏览器证据；最新实际状态见 [CI 历史](CI_HISTORY.md)。 |

后端套件有一个 Starlette TestClient 兼容层弃用提示，没有隐藏警告。Ruff 已固定 `app` 的第一方模块分类，在有、无 `PYTHONPATH=backend` 两种环境均通过。前端新增界面仍以最后实际执行的门禁结果为准。

### 主要代码与测试入口

- 后端：[内容](../../backend/app/content.py)、[分类标签](../../backend/app/taxonomy.py)、[练习复习](../../backend/app/reviews.py)、[计划任务计时](../../backend/app/planning.py)、[统计](../../backend/app/analytics.py)、[认证](../../backend/app/auth.py)、[配置](../../backend/app/settings.py)、[公开投影](../../backend/app/public.py)、[文件](../../backend/app/files.py)、[导入](../../backend/app/imports.py)、[独立 OCR worker](../../backend/app/ocr_worker.py)、[备份恢复](../../backend/app/backup.py)。
- 前端：[公开页面](../../frontend/src/pages/Public.tsx)、[内容工作区](../../frontend/src/pages/Content.tsx)、[练习复习](../../frontend/src/pages/Practice.tsx)、[导入校对](../../frontend/src/pages/Import.tsx)、[计划任务日历](../../frontend/src/pages/Planning.tsx)、[仪表盘](../../frontend/src/pages/Dashboard.tsx)、[统计计时](../../frontend/src/pages/Analytics.tsx)、[管理后台](../../frontend/src/pages/Admin.tsx)。
- 公共组件：[Markdown 编辑器](../../frontend/src/components/markdown/Editor.tsx)、[安全渲染器](../../frontend/src/components/markdown/Renderer.tsx)、[内容关系](../../frontend/src/components/ContentRelations.tsx)、[导航与仪表盘配置](../../frontend/src/components/ConfigurationExtras.tsx)、[Command Palette](../../frontend/src/components/CommandPalette.tsx)。
- 测试：[核心 API 集成](../../backend/tests/test_workspace.py)、[导入集成](../../backend/tests/test_imports.py)、[独立安全回归](../../backend/tests/test_acceptance_security.py)、[UI／Markdown 单元](../../frontend/src/test/ui.test.tsx)、[导入状态组件](../../frontend/src/test/import.test.tsx)、[练习状态组件](../../frontend/src/test/practice.test.tsx)、[内容关系组件](../../frontend/src/test/relations.test.tsx)、[公开详情组件](../../frontend/src/test/public.test.tsx)、[Command Palette](../../frontend/src/test/command-palette.test.tsx)、[分隔字段输入](../../frontend/src/test/delimited-input.test.tsx)。下面的测试函数名均指这些文件。
- 契约：[API_CONTRACT.md](../architecture/API_CONTRACT.md)；架构与 ER 图：[ARCHITECTURE.md](../../ARCHITECTURE.md)。

## 6. 个人主页

| 需求 | 实现位置与实际行为 | 已有验证／边界 |
| --- | --- | --- |
| 个人介绍、头像、长篇介绍、技能、教育、联系方式、社交链接 | `settings.py` 持久化站点配置；`Admin.tsx` 编辑；`Public.tsx` 的首页／About 使用公开配置与统一 Markdown 渲染。长篇介绍通过 `about` 保存；教育可为 Markdown 或结构化条目。 | B1 `test_settings_are_persistent_and_validate_safe_values`；E-J 待确认。未知真实履历不自动补造。 |
| 项目、最近公开文章／笔记、置顶、首页排序 | `public.py`、`content.py` 仅查询开放模块中的已发布公开内容；`Public.tsx` 根据 `home_modules` 排列介绍、项目、文章、笔记区域，内容支持置顶／排序。 | B1 权限及模块投影测试；E-I/J 待确认。近期内容来自真实内容记录，不是假造个人动态。 |
| 与后台不同的展示界面、空状态 | `Public.tsx`、`Layout.tsx`、`styles.css` 使用独立公开布局；未填信息有可编辑空状态。 | 实现已核对；视觉质量、各尺寸和主题以待返回的视觉 E2E／截图审查为准。 |

## 7. 项目与博客

- **项目模型与 UI：** `Content.kind=project`、Markdown `body`、`extra.cover/images/tech_stack/github_url/demo_url/project_status`；`Content.tsx` 提供表单，`Public.tsx` 提供列表、详情、多图和外部链接。本地图片仍经过附件权限检查。
- **博客模型与 UI：** `Content.kind=article`，共享分类、标签、草稿／发布、公开／私有、排序、置顶、版本历史；公共 Renderer 提供目录、代码、公式、图表，公开详情有预计阅读时间与相关内容，布局有阅读进度条。
- **证据：** B1 的 Markdown 版本／导出和公开字段测试；F1 的 Markdown 渲染测试；E-B/I/J 待确认。上下篇后端返回全库同类型可见内容的 `previous/next`；初次核对发现前端用当前列表页计算导航，现已改为服务端字段，F2 新增测试验证目标不在推荐列表时仍可导航；浏览器验收待确认。

## 8. 统一 Markdown 编辑与阅读

| 需求组 | 实现位置与行为 | 验证依据 |
| --- | --- | --- |
| 原文存储、各长文本字段 | `Content` 的正文、标准答案、口述答案、原理、追问、代码、私人笔记、易错点保持 Markdown 原文；计划／任务说明、日复盘、面试／算法扩展文本和 OCR 校对也持久化为文本。 | B1 `test_markdown_versions_conflicts_exports_trash_restore`、算法／复盘测试、导入确认测试。 |
| 编辑、预览、分栏、全屏、专注 | CodeMirror 6 的 `MarkdownEditor`，编辑／预览／左右分栏切换和全屏；工作区另有隐藏导航／专注控制。 | F1 组件交互；E-B 和视觉／交互矩阵待确认。 |
| 标题、列表、表格、任务列表、引用、代码、数学、Mermaid | `remark-gfm`、`remark-math`、KaTeX、代码高亮与严格模式 Mermaid；同一 Renderer 服务编辑预览与阅读页。 | F1 GFM／公式／标题锚点／代码复制；E-B 的真实 Mermaid 预览待确认。 |
| 图片上传、粘贴、拖拽、查找替换、撤销重做与快捷键 | 编辑器附件 API、剪贴板和 drop 事件；CodeMirror 搜索扩展与默认历史；Ctrl／Cmd+S 调用当前保存回调。 | F1 最新保存回调测试；附件内容嗅探与权限由 B1 验证。真实剪贴板／拖放操作待浏览器确认。 |
| 手动保存、自动保存、未保存提示、历史恢复 | `Content.tsx` 保存当前快照，对已有记录延时自动保存；跳转／关闭前提醒；服务端乐观版本冲突返回 409；版本列表和恢复。 | B1 历史、冲突、回收站；F1 保存回调；E-B 待确认。 |
| 阅读布局与安全 | 目录、代码复制、图片放大、横向滚动表格；不执行原始 HTML；限制 URL；Mermaid strict；外部图片显示提示而不自动请求；本地附件鉴权。 | F1 原始 HTML／脚本、危险协议、外部图片、本地附件测试；B1 文件权限；E-I 与视觉矩阵待确认。 |

## 9. 默认知识分类

- `bootstrap.py` 初始化 C++、Linux、计算机网络、操作系统、数据结构与算法、ROS2 与机器人、大模型与 AI Agent、嵌入式八棵树及任务书列出的全部子主题；这些是可编辑的数据库记录。
- `taxonomy.py`／`Admin.tsx` 支持新增、重命名、父子移动、排序、颜色／图标、合并、删除影响及内容迁移；防止循环，合理层级上限为 30 层。
- B1：`test_default_categories_include_eight_full_trees`、`test_category_move_cycle_merge_and_delete_protection`；E-C 待确认。面试是独立 `interview` 内容类型，未塞入某个八股分类充当模块。

## 10. 题目数据结构

- `models.py`／`schemas.py` 的 `Content` 与 `PersonalState`／`ReviewCard` 分开保存：ID、标题、所有 Markdown 答案字段、分类、标签、难度、频率、来源、公开与发布状态、时间、收藏、掌握度和复习状态。
- `AttachmentReference` 保存显式原始附件关系；导入附带来源页码和导入来源；`extra` 保存相关知识 IDs 等可扩展字段，`ContentRelations.tsx` 提供实际导航。非必填答案字段允许为空。
- B1 内容持久化、导入来源保留、私有字段投影、内联附件移除／显式附件保留；E-C/D 待确认。公开问题不会带出 `PersonalState`、回答日志、私人笔记或原始附件授权。

## 11. 知识库浏览

- `Content.tsx` 的分类树、列表和题目详情分别承载搜索、折叠、真实分类掌握进度、筛选、收藏、各答案页签、关联知识与私人笔记。CSS 分类栏支持水平调整尺寸，并可隐藏；工作区可隐藏侧栏，窄屏采用重排布局。
- 私有 `/content` 及领域别名支持分类、关键词、标签、难度、掌握度 0–3、频率 1–5、收藏／错题、状态／权限等筛选；排序包含时间、标题、排序值、难度、频率和掌握度。掌握度 0 包含没有个人状态的新内容。
- B1：中文／技术搜索参数化测试、`test_content_mastery_frequency_filters_and_public_sort_privacy`；E-C/search 和布局矩阵待确认。公开接口不能借个人掌握度筛选／排序推断私人状态。

## 12. 主动回忆与刷题会话

- 普通学习使用内容详情；`Practice.tsx` 和 `reviews.py` 实现主动回忆、随机、顺序、专注、自测。可按多个分类、难度、频率、标签、收藏、错题、新题、到期题和显式题目 ID 生成不重复队列。
- 会话、题序、当前进度、Markdown 回答、自评、用时、开始／结束时间与状态保存在 `PracticeSession/PracticeAnswer`。刷新后从 API 恢复；评价映射到真实 FSRS。快捷键用于答案、导航与评分；未成功保存时不直接离开题目。
- B1 `test_practice_resume_fsrs_feedback_wrongbook_and_idempotency` 验证真实调度／回答幂等；删除题目时清理未完成队列、保留历史的跨模块测试也通过。F1 的 4 项练习组件测试覆盖自动保存、最终保存排队、失败不离开、未评分完成。E-E 真实浏览器恢复待确认。

## 13. FSRS 与错题本

- `reviews.py` 使用安装的 **FSRS 6.3.3**，保存真实卡片、评价日志、到期时间与遗忘次数；题目和算法笔记可复习。界面区分到期、逾期、新题、全部／暂停、易忘题。
- 手工掌握度 0–3 与 FSRS 卡片调度状态分开；自评 1–4 映射个人掌握度，困难／忘记可标为错题；支持收藏／错题管理、暂停、恢复、手工到期调整、确认后重置。网站设置保存期望保持率与每日队列量。
- B1 FSRS 参数／历史、幂等／错题、私人字段测试；E-E 待确认。每日复习量控制复习队列展示量，不是阻止管理员继续学习的全天硬锁。

## 14. 文档导入中心

- `files.py` 与 `imports.py` 接受 PDF、PNG、JPEG、WebP、Markdown、TXT，检查真实内容、大小和可读取性。源文件私有，SHA-256 重复检测复用已有附件／导入任务。
- `Import.tsx` 支持单文件、多文件、拖拽、剪贴板图片、上传进度、历史记录和任务状态；真正 OCR 在独立进程执行。
- B1／O 验证所列真实格式、损坏文件、重复文件、匿名保护。E-D/D2 浏览器上传与进度待确认。**DOCX 是原任务可选项，本版本未实现，不列为已通过功能。**

## 15. 文档处理七阶段

| 阶段 | 实现及真实行为 | 测试证据 |
| --- | --- | --- |
| 识别文件 | 内容嗅探，50 MB 上传、200 页 PDF、图像尺寸约束；拒绝危险 SVG、扩展名伪装和损坏内容。 | `test_private_import_and_corrupt_upload`、文件嗅探测试、S。 |
| 按页提取 | pypdf 原生提取；逐页判断文本层，扫描／异常页走 OCR；可指定重识别页。 | 原生 PDF 与混合多页 PDF 测试；`test_reocr_selected_page_preserves_native_page`。 |
| OCR 与持久化队列 | RapidOCR／ONNX Runtime CPU；保留页码、文字块坐标、置信度；进度、失败／取消／重试；单独 worker、领取任务和重启恢复。 | 8 项导入 OCR 用例与 1 项独立极端页面 OCR；真正子进程恢复 processing 任务及取消条件更新测试。 |
| 人工校对 | 原页图、缩放、翻页、置信度／文字块、原始文字、Markdown 编辑、查找替换、合并断行、复制、校对历史。 | B1 校对持久化；F1 的 5 项导入状态测试。原始结果不被修改后的文本替换。 |
| 结构拆分 | 整篇笔记、标题、编号、问答、用户正则、手选文本；自定义正则有超时；手选保留实际页码。 | `test_structural_split`、`test_manual_note_and_regex_validation`、页码有效性断言。 |
| 预览修改 | 编辑题目／答案、分类／标签／难度／权限／来源页；合并、拆分、排序、删除；重复提示、新建／跳过／明确更新。 | `test_preview_edit_reorder_skip_and_atomic_rollback`、C/C++/C# 去重回归。 |
| 事务入库 | 确认前仅有导入草稿；确认一次事务写内容、版本、附件关系、FTS 与审计；重复确认幂等，源资料保留，新内容默认私有。 | 原生 PDF 幂等入库、无效分类整批回滚、来源引用及损坏流人工恢复测试。 |

E-D/D2 对应实际浏览器校对—拆分—确认／取消—重试流程，仍待 CI 结果。OCR 不保证复杂多栏、手写、公式、任意倾斜／透视 100% 正确；已验收的旋转包括 EXIF 和 180°处理，识别误差与低置信度内容保留供人工修正。

## 16. 算法学习

- `Content.kind=algorithm` 共用版本、分类、标签、难度、收藏、掌握度、权限；结构化扩展保存题号、链接、来源、复杂度和多解法；Markdown 保存题意、思路、代码、边界、错误、优化、感悟／总结。
- `Content.tsx` 提供解法列表和语言字段；统一代码渲染器支持高亮；复习 API 接受算法笔记，统计返回算法数量；浏览支持分类、难度、时间、掌握度。
- B1 `test_reflection_and_algorithm_multiple_solutions_persist` 与内容筛选测试；F1 代码渲染；E-G 待确认。按任务要求未实现在线判题或代码沙箱。

## 17. 面试经验与复盘

- 独立 `interview` 类型的结构化字段保存公司、岗位、日期、轮次、形式、结果；Markdown 保存过程、提问、回答、未回答、反馈、薄弱点、感悟、改进；支持分类、附件及题目／任务关系。
- `admin.py` 提供真实的“转换题目”“创建任务”“发布整理总结”操作。`ContentRelations.tsx` 导航关联题目／笔记／任务，并通过复习 PATCH 把相关问题设为今日到期，保留旧历史。
- 原记录默认私有，后端拒绝直接将原始面试公开。发布操作建立独立的整理总结；管理员只读能力字段区分两者，公开响应无内部标记。B1／B2 和 F2 覆盖该边界；E-H/I 待确认。

## 18. 长期计划

- `Plan.kind=long`、可配置起止日期和周期元数据承载年度／季度／月度／阶段或自定义路线。`Planning.tsx`／`PlanDetails.tsx` 提供目标描述、阶段复盘、优先级、父目标、分类、里程碑、笔记／题目关联和关联任务展示。
- 后端验证父子循环、日期范围、关联内容存在且类型正确；旧 `related_content_ids` 兼容并规范到 typed IDs。进度先按包含子目标的真实任务完成比例计算；没有任务时使用真实里程碑，最后才用计划完成状态。
- B1 任务／计划进度与循环测试、`test_plan_links_milestones_privacy_and_retired_practice_questions`；E-F 待确认。公开计划只投影允许字段，隐藏私人反思及所有关联 metadata。

## 19. 短期计划与任务

- 短期 `Plan` 和 `Task` 保存每日／每周／自定义任务、截止日、优先级、预计时长、状态、父任务、长期目标和相关内容。任务实际分钟来自关联专注记录。
- `Planning.tsx` 提供列表、看板和日历入口；按今日／即将／逾期／完成过滤；看板拖动改变状态，状态按钮／选择框提供键盘替代。重复任务完成只生成一次后继项；日期使用配置时区。
- B1 `test_plans_task_progress_recurring_tasks_and_cycles`、计时测试；E-F 待确认。重复规则为每日／每周，其他短期安排可用自定义日期和单次任务表达。

## 20. 学习工作台

- `Dashboard.tsx` 的日期使用配置时区；统计卡片、今日任务、到期／逾期、热力图、本周时长、连续学习、掌握数量和最近活动来自 `/analytics`。
- **已专项核对：** `analytics.goals` 返回全部 active 计划，含 long／short；Dashboard 各展示最多两项并标出类型。`recent` 区域单独请求三条 interview 内容并显示真实编辑链接。顶部有笔记、题目、OCR 三个快捷入口。
- `dashboard_modules` 控制显示／顺序，`dashboard_sizes` 控制常规／整行，`dashboard_range` 控制统计天数；有加载、错误、空状态和显式选择的原创演示入口。演示不伪造历史学习活动。
- B1 验证统计数据源与配置，F1 为组件基础证据；仪表盘完整视觉／操作 E 待确认。最近面试采用内容默认“置顶优先、再更新时间”顺序，不是忽略置顶的严格时间前三；隐藏 recent 模块会一并停用该区块查询。

## 21. 计时、学习日历与复盘

- `StudySession` 的运行／暂停／结束与时间区间持久化；刷新从 `/study/active` 恢复；仅允许一个活动计时；人工修正用于已结束记录并验证结束不能位于未来。
- `effective_segments` 保留暂停区间，按时区跨午夜拆分；异常超长时段最多计入八小时。`Analytics.tsx` 提供实际操作／修正表单，`Planning.tsx` 展示日历，`DailyReflection` 保存每日 Markdown。
- B1 `test_timer_pause_resume_refresh_stop_correction_and_midnight` 验证跨日秒数；复盘持久化测试通过；E-timer/F 待确认。E2E 已提示修正测试需同时移动起始时间，避免把刚启动的记录直接拉长到未来。

## 22. 学习统计与口径

- `analytics.py` 以内容、个人状态、专注区间、复习日志、学习事件、任务和计划计算热力图、日／周／月、分类时长／掌握度、掌握分布、复习量、错题、收藏、算法量、目标／任务进度。时间范围和分类筛选是真实查询。
- 明确区分：`count` 为事件；`seconds` 为专注秒数；`practice_count` 为刷题事件；`unique_reviewed` 为复习题目去重；`review_count` 为评价条数；掌握度为人工状态。复习比例分母为“今日已评题目与当前到期题目的并集”，任务比例为当前真实任务。
- 前端 `Analytics.tsx`／charts 组件有趋势、分布、分类与目标区域及相关页面链接；B1 计时／复习／任务测试验证核心数据来源，P 测得 1000 题上的实际查询成本；完整图表交互 E 待确认。
- **本次核对发现并已修正的文案差异：** `trend.wrong` 计数 `rating <= 2`，即“困难或忘记”，初版 UI 写成仅“完全忘记”。当前系列名、图表说明和口径文案已统一为“困难或忘记”，不改变真实数据含义；此处为代码核对，不单独冒称浏览器验收。

## 23. 单管理员认证

- `auth.py` 提供初始化、登录、退出、当前状态、用户名／密码修改；数据库 singleton CHECK 保护唯一管理员，Argon2id 保存密码哈希，服务器保存散列会话标识，Cookie HttpOnly／SameSite，HTTPS 可配置 Secure。
- 有持久化登录失败限制、会话过期、注销失效；改密码和 CLI 重置会撤销会话；私有读取与所有管理写入均由后端鉴权，Cookie 写请求还需 CSRF 与来源检查。
- B1 设置／刷新／注销、限流、过期、CSRF／Origin、CLI 创建／重置／撤销；E-A 待确认。无公开注册、社交登录或默认密码；CLI 用 getpass 输入密码，核心凭证不放浏览器 localStorage。

## 24. 管理后台

| 子章 | 实现覆盖 | 验证 |
| --- | --- | --- |
| 24.1 内容管理 | `Content.tsx`／`content.py`：增改删复制、草稿／发布／撤回／归档、置顶排序、批量选择／分类／标签／权限、搜索筛选、历史、回收站恢复和确认后永久删除。 | B1 历史／回收站、原子批量、筛选、删除保留历史；E-B/C 待确认。 |
| 24.2 分类标签 | `Admin.tsx`／`taxonomy.py`：树、移动、合并、颜色／图标、排序、删除影响、别名、标签合并；合并更新内容索引，避免孤儿与循环。 | B1 分类与标签／别名索引测试；E-C 待确认。 |
| 24.3 网站配置 | `Admin.tsx`／`ConfigurationExtras.tsx`／`settings.py`：站名、Logo／头像／Favicon、联系方式、首页模块、页面标题、导航文字／图标／地址／顺序、页脚、社交、公开模块、主题／色彩／字体／密度／动效；自定义 page 以 Markdown 创建。 | B1 持久化、安全 URL 与配置边界；F1 主题／低动效基础；E-J 待确认。未提供任意 JS 执行框。 |
| 24.4 文件管理 | `Admin.tsx`／`files.py`：支持格式、预览／下载、重命名、搜索、引用、大小／日期／权限、孤立筛选和批量删除；被引用附件拒绝删除并返回引用影响。 | B1 文件嗅探、重复、权限、引用释放；E-I 待确认。 |
| 24.5 学习数据 | `Practice.tsx`／`Analytics.tsx`／`Planning.tsx`：记录修正、FSRS 参数、错题／收藏、计划任务、统计说明、CSV 导出、确认后复习重置。 | B1 对应 API 集成；F1/F2 部分组件状态；E-E/F/timer 待确认。 |

## 25. 双层权限、游客与隐私

- `public.py` 同时检查模块启用、内容 public、发布状态与未删除；原始 interview 另有禁止直接公开的规则。公开配置过滤导航／首页模块；公开列表、搜索、分类、关联内容与统计独立处理。
- `content_view(public=True)` 只返回允许字段；个人回答、私人笔记、收藏、掌握度、FSRS、时长、内部标记不在投影内。文件必须另获明确公开许可且仍有可见公开引用；公开题目不自动公开来源 PDF／图像。
- `Layout.tsx` 有访客预览入口；权限不依赖前端模式。真实匿名 TestClient 的列表／详情／搜索／分类／附件回归已通过；E-I 使用独立未登录浏览器 context，完整结果仍待远端执行。
- 数据目录、上传、凭证、数据库和本地运行痕迹由仓库忽略规则排除；报告素材为原创合成材料。UI、缓存与生成资源的综合浏览器检查仍属于 E-I／交付审查，不凭后端测试宣称全部已验收。

## 26. Command Palette 与全局搜索

- `search.py`：FTS5 trigram 和一／二字中文补充搜索，技术标点按字面量处理；搜索所有内容类型、分类、标签、任务，返回权限过滤后的文本摘要／位置。公开与私有检索分路。
- `CommandPalette.tsx`：Ctrl／Cmd+K、上下键、Enter、Esc、文本高亮、加载／无结果、最近搜索和访问（会话级隔离）、可搜索的管理快捷入口和实际类型分组。
- B1 中文、英文、C++、标签、别名和注入字样测试；F1 安全文本高亮；P 提供 1000 题实测；E-search 待确认。
- **本次覆盖核对后的定向修正已落地：** 初始组件只有类型标记且关键词查询不匹配管理操作；当前代码已按类型建立分组，合并管理动作关键词，并在分组间保持连续键盘索引。F3 的 6 项定向组件测试通过；真实浏览器结果仍待确认。

## 27. 数据模型与 ER

- `models.py` 用 `Content.kind` 统一文章／项目／笔记／题目／算法／面试／自定义页面；结构化扩展承载算法多解、追问与导入来源；`SiteSetting` 合并导航／模块配置；`ImportJob` 的 JSON 保存页、草稿和校对历史，未为每个建议概念机械建表。
- 用户／会话、分类／标签、版本、个人状态、FSRS 卡片／日志、练习会话／回答、目标／任务、计时／区间、日复盘、事件、附件／引用、导入／审计等有对应模型。主键、外键、索引、唯一活动计时约束、状态和删除行为由真实 Alembic 迁移建立。
- 内容软删除保留历史；永久删除时相应历史引用可置空；关键操作有事务；内部时间统一 UTC、展示与日界按设置时区。ER 图在 `ARCHITECTURE.md`。
- B1 新库 Alembic 迁移／外键、分类／计划循环、批量回滚、历史保留；S 检查备份数据库结构与可信模型一致。

## 28. 工程目录

- 实际结构采用 `frontend/src/pages`＋共享组件、`backend/app` 的领域模块、`backend/migrations`／`backend/tests`、脚本、原创 fixtures、研究／验收文档与 GitHub Actions。任务书允许按框架优化目录，未照搬不必要的空层级。
- `README.md`、`ARCHITECTURE.md`、`AGENTS.md`、`DESIGN.md`、`MOTION.md`、开发任务／变更说明以及环境模板位于仓库根；实际数据和凭证不属于源码交付。
- 证据为目录与配置只读核对；Git 推送和最终分支状态由主任务实际检查，不用目录存在代替远端交付成功。

## 29. REST API 与类型

- `main.py` 暴露 `/api/openapi.json`、`/api/docs`，Pydantic 验证、状态码、输入长度／数量上限、分页筛选排序、统一 detail 错误；SQLite 冲突／乐观版本等返回明确错误。
- 任务书列出的 auth、public、admin、questions、categories、tags、notes、practice、reviews、algorithms、interviews、plans、tasks、study、analytics、search、import、files、settings、backup、health 均注册；内容领域别名由 `aliases.py` 强制类型边界，通用接口额外使用 `/content`。
- 前端 `lib/api.ts` 统一同源 Cookie、CSRF、错误、上传／下载；`lib/types.ts` 与 API 契约约定列表 `{items,total}`、整数 ID 和 ISO 时间。关键输入与响应的字段不要求完全相同，例如私有只读能力字段不允许回写。
- B1 领域别名防串类型、鉴权／CSRF、请求大小、冲突及分页搜索；E 工作流将验证真实前后端组合，仍待结果。

## 30. 本地持久化与恢复运行

- SQLite 文件、附件目录、导入记录、设置、个人状态、任务和学习记录持久化于配置 DATA_DIR；WAL、外键、busy timeout 在 `db.py` 设置。浏览器存储仅用于主题／短期 UI 历史，核心业务以数据库为准。
- 内容、权限、配置和附件经过真实 API 持久化；练习／计时从服务器恢复。OCR 子进程对崩溃留下的 processing 任务重排，条件 checkpoint 不能把取消覆盖成完成。
- B1 持久化、练习／计时恢复、备份换库与会话失效；真实新 worker 对旧 processing 记录的恢复在导入测试中通过。**完整页面刷新与全应用重启后的浏览器行为仍按 E／运行报告分别确认。**

## 31. 导入、导出、备份与恢复

- `content.py` 导出单篇 Markdown、分类及子分类／全部内容的 Markdown ZIP、JSON；批量 ZIP 包含相关附件；`planning.py` 导出真实学习 CSV，并处理危险单元格前缀；原文件可鉴权下载。
- `backup.py` 生成 SQLite 一致性快照、附件、版本及 SHA-256 manifest。恢复先验证 ZIP 路径、规范名称、成员清单、大小／膨胀限制、哈希、SQL schema／约束／版本与完整性，再自动备份当前状态。
- 正式恢复需明确 RESTORE 确认，停止／隔离 worker 和请求，暂存并切换数据库与 uploads；journal 用于失败／重启回退，成功后会话失效。UI 和 CLI 均有实际入口。
- B1 导出／备份完整往返／内容和附件恢复／会话撤销；S 路径别名、恶意恢复 journal、结构篡改回归。E-K 编写了浏览器下载、校验、实际恢复及重新认证，**不是仅校验文件**，执行结果待确认。

## 32. 安全要求

| 风险 | 已实现措施 | 已取得的证据 |
| --- | --- | --- |
| SQL 注入／FTS 特殊语法 | SQLAlchemy 参数查询，搜索按字面量转义，短中文 JSON 搜索有界 | B1 SQL 字样、引号与 C++ 搜索；P 同类场景 |
| XSS／Markdown 脚本／危险 URL | 安全 Renderer、禁原始 HTML 执行、URL 协议限制、Mermaid strict、导航服务端验证 | F1 XSS／协议测试；B1 配置验证 |
| CSRF／越权／会话攻击 | 后端会话、CSRF、Origin、到期／注销／改密撤销、单管理员与限流 | B1 认证／CSRF／限流／匿名读取 |
| DNS rebinding | TrustedHost 默认 loopback／testserver，部署域名显式配置 | B1 Host 拒绝测试 |
| 路径遍历／任意读取 | 服务器生成上传路径，文件 ID 授权，重命名校验；恢复严格规范成员路径 | B1 文件路径与 S ZIP 路径回归 |
| 恶意格式／危险 SVG | 按真实内容校验 PDF／图片／文本，拒绝 SVG 与不可读伪装 | B1 文件嗅探与导入损坏材料 |
| 超大上传／PDF 资源耗尽 | 分路请求体上限（含 chunked）、50 MB 单文件、200 页、最长边 2200 px、128 MB 导入预览 | B1 body 限制；S 极端 MediaBox 实际 OCR |
| ZIP 膨胀／篡改／结构替换 | 大小／数量／比例边界、manifest 哈希、列／主键／外键／索引／CHECK／FTS 可信结构比较 | B1 备份拒绝与 S schema 篡改 |
| 恢复失败误删／半恢复 | 精确 token 绑定的暂存路径、journal 阶段校验、预备份、回退流程、worker 隔离 | S 四种恶意 journal、B1 实际往返恢复 |
| 私有字段／原始附件外泄 | 公开专用字段投影、双层权限、文件独立授权、原始面试隔离 | B1 公开模块／字段／附件、B2 摘要能力、E-I 待确认 |
| 日志／密钥泄露 | 密码只哈希、CLI 不接受明文密码参数、敏感目录忽略、不在应用日志输出 OCR 全文／密码；worker 日志轮转 | B1 CLI 输出断言；S 真实轮转；仓库交付审查由主任务完成 |

这些措施与测试覆盖了具体攻击路径，不构成对任意部署和未知漏洞的无限保证。实际 HTTP／HTTPS 配置应使用 README 中对应 Cookie 与主机设置。

## 明确限制与尚待交付证据

1. **浏览器结果待确认。** 工作流 A–K、独立匿名上下文、视觉尺寸／主题矩阵、低动效、键盘与自动可访问性用例均已写入仓库；编写本表时远端 CI 尚未给出最终执行结果。本表没有宣称全部浏览器按钮或视觉质量已通过。
2. **可选 DOCX 未实现。** 支持的文档／图像格式已按上文列出，未用“计划支持”冒充已支持。
3. **目标硬件和操作系统未实测。** 性能数字来自当前 Linux／AMD EPYC 环境，不能外推为用户 Ryzen 5 5600H／RTX 3050 Ti 设备。Windows/WSL 和 macOS 启动路径有脚本／说明，但未在对应系统真实执行；浏览器性能也不等于 ASGI TestClient 计时。
4. **OCR 有真实算法边界。** 小型原创样本验证了支持格式及核心恢复流程；复杂版式、手写、任意倾斜、表格和公式仍可能需要人工校对。不会把原始误识别替换成固定正确文本。
5. **本轮发现的前端契约细节已定向修改，验证分开记录。** 上下篇导航、搜索分组／管理动作、逗号分隔字段均有新增组件通过证据；困难／忘记文案已核对代码。这些定向用例不替代所有增量合并后的全套回归，也不替代真实浏览器验收。

最终交付时应将本表与实际浏览器报告、CI 历史、Git 提交／推送结果交叉核对；新增结果应写入其对应证据文件，而不是覆盖此前未执行或失败的历史。
