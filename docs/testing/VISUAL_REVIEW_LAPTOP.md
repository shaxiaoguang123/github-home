# 1366×768 笔记本视口：52张实际截图复查

图像由交付附件 **margin-visual-evidence.zip** 提供；本报告中的`docs/testing/...`图像路径是包内路径，在仓库根目录解压即可恢复。范围与获取说明见 [视觉总报告](VISUAL_REVIEW.md)，逐文件SHA见 [附件清单](visual-evidence-manifest.json)。Git保存文字/JSON记录，图像不作为仓库内链接。

复查日期：2026-11-28。范围为26个页面/状态、浅色与深色各一张，共52张1366×768截图。**首批52张均已通过联系表实际打开检查，其中12张复杂页面另行打开原图；14:47 UTC又对重拍的博客、主动回忆及答案展开共6张逐张打开原图复验。** 当前52个文件的判读包含该次替换，详见第6节；未变的46个文件沿用首批检查。本报告不把截图文件存在、自动化通过或图片尺寸正确当作人工视觉验收。

## 1. 结果与适用范围

已查看画面未发现P0或P1级问题。工作区侧栏、品牌省略、分类树、结果列表、编辑器、OCR历史操作、设置标签页和命令面板在此视口内排布正常；浅深主题没有造成主要文字或操作消失。首批博客列表有一处明确P2：摘要包含Mermaid代码块源码。**修复后的浅深两张博客原图已在14:47 UTC实际复查，源码不再出现在摘要内，P2已复验关闭。** 原问题和首批副本仍保留，不以新图伪装成首批从未出现问题。

这52张是`fullPage: false`的首屏截图，并非整页长图。768px高度下，答案展开后的参考答案与评分、日历后半月、统计页面下方图表、长表单及部分OCR编辑操作位于视口之外。本报告只评价拍到的区域；具体交互和持久化参见[工作流交互复查](INTERACTION_REVIEW_WORKFLOWS.md)，不能由首屏截图补写未看到的下方内容。

## 2. 来源与检查方法

本批由主代理运行`frontend/e2e/visual.spec.ts`生成，使用官方Playwright Chromium159、真实FastAPI/SQLite服务、生产前端构建和隔离演示数据。演示内容标明“演示”，OCR来源为测试用`mixed-questions.png`，不是用户个人资料。报告作者没有为视觉复查重新启动服务或修改页面样式。

来源目录：`docs/testing/screenshots/`。每张实际尺寸均为1366×768；两个JSON分别记录26项观察：

| 自动记录 | 页面数 | 最大文档横向溢出 | JavaScript页面错误 |
|---|---:|---:|---:|
| [matrix-1366-light.json](screenshots/matrix-1366-light.json) | 26 | 0px | 0 |
| [matrix-1366-dark.json](screenshots/matrix-1366-dark.json) | 26 | 0px | 0 |

上述是独立的自动检查，不能替代对齐、可读性、控件遮挡等人工判断，也不是完整无障碍合规结论。

实际检查过程：

- 浅色7张、深色7张联系表全部逐张打开。每张包含至多4个完整视口，按50%缩放显示；没有截去图片下半部分以隐藏问题。
- 12张原始1366×768图片另外打开，核对代码与表单文字、OCR原图与校对区、导入确认栏、分类列表、命令面板、统计说明及较短视口的边界。
- 联系表、52张已检查原图的不可变副本与SHA256清单保留在`/workspace/scratch/a45c91f08e96/laptop-visual-review/`。清单为`review-manifest.json`；原图在`reviewed-originals/`，便于后续修复重拍时区分批次。
- 只看稳定截图，不从这些图推算动画时长、帧率、键盘焦点顺序、滚动可达性或网络请求是否成功。

以下“通过”指当前截图可见区域的静态布局检查通过，不等于该页面的全部交互已由这张图验证。“有限”明确指出关键区域未进入本次首屏。

## 3. 逐页命名文件与判读

| 页面/状态 | 浅色文件与结果 | 深色文件与结果 | 实际观察与边界 |
|---|---|---|---|
| 首页 | `docs/testing/screenshots/home-1366x768-light.png` · 通过 | `docs/testing/screenshots/home-1366x768-dark.png` · 通过 | 中文主标题、完整句号、下划线、纸张插画及主操作均可见；导航和主题/搜索入口未挤出视口。深色插画与文字仍清楚。 |
| 项目列表 | `docs/testing/screenshots/projects-1366x768-light.png` · 通过 | `docs/testing/screenshots/projects-1366x768-dark.png` · 通过 | 搜索框、数量、演示项目卡片分区清楚；单条数据保留合理留白，没有用假内容填满。卡片底部延伸至首屏之外。 |
| 项目详情 | `docs/testing/screenshots/project-detail-1366x768-light.png` · 通过 | `docs/testing/screenshots/project-detail-1366x768-dark.png` · 通过 | 标题、元信息、正文、右侧目录对齐；正文明确说明演示性质，阅读区宽度合适。 |
| 博客列表 | `docs/testing/screenshots/blog-1366x768-light.png` · 修复后通过 | `docs/testing/screenshots/blog-1366x768-dark.png` · 修复后通过 | 两张重拍原图已查看；摘要保留正常中文正文与图表后的文字，不再显示`mermaid flowchart TD`及节点/箭头源码，搜索和分页布局未受影响。 |
| 文章详情 | `docs/testing/screenshots/article-detail-1366x768-light.png` · 通过 | `docs/testing/screenshots/article-detail-1366x768-dark.png` · 通过 | 标题层级和目录清楚；首屏底部可见实际图形的“发现问题”节点。深色页面的图形画布保持浅色，文字可辨；未逐个检查视口以下节点。 |
| Markdown编辑器 | `docs/testing/screenshots/markdown-editor-1366x768-light.png` · 通过 | `docs/testing/screenshots/markdown-editor-1366x768-dark.png` · 通过 | 两张均另开原图。源码、预览、属性三列存在，代码与中文清楚；工具栏、保存、分类及`C++, RAII`标签值没有互相遮挡。 |
| 工作台 | `docs/testing/screenshots/dashboard-1366x768-light.png` · 通过 | `docs/testing/screenshots/dashboard-1366x768-dark.png` · 通过 | 四项统计、任务、主动回忆入口及导入/记笔记/新建题目操作可见；卡片边界与主次层级清楚。下方目标等内容不在本截图范围内。 |
| 八股知识库 | `docs/testing/screenshots/knowledge-1366x768-light.png` · 通过 | `docs/testing/screenshots/knowledge-1366x768-dark.png` · 通过 | 分类树限制在独立面板内，三道题和筛选/排序在首屏出现；没有旧版“大段空白后才出现结果”的现象。浅色原图另查全部控件。 |
| 主动回忆，未展开 | `docs/testing/screenshots/active-recall-1366x768-light.png` · 有限 | `docs/testing/screenshots/active-recall-1366x768-dark.png` · 有限 | 题目、难度/标签、自己的回答编辑区和保存说明清楚；较短首屏底部只拍到主操作上缘，不把此图当作整个练习按钮区的视觉验收。 |
| 主动回忆，已展开 | `docs/testing/screenshots/answer-revealed-1366x768-light.png` · 有限 | `docs/testing/screenshots/answer-revealed-1366x768-dark.png` · 有限 | 可见“隐藏答案”状态，深色原图已核对；参考答案和评分位于下方，没有拍到。实际展开/评分证据另见工作流报告第3、11节。 |
| 间隔复习 | `docs/testing/screenshots/reviews-1366x768-light.png` · 通过 | `docs/testing/screenshots/reviews-1366x768-dark.png` · 通过 | 队列标签页、空状态说明和“看看新题”入口清楚，没有把暂无到期记录显示成错误。 |
| OCR上传 | `docs/testing/screenshots/ocr-upload-1366x768-light.png` · 通过 | `docs/testing/screenshots/ocr-upload-1366x768-dark.png` · 通过 | 上传主操作、支持格式、私有说明、导入记录和完整“校对与拆分”按钮可见；深色原图确认该历史按钮没有旧版窄条裁切。 |
| OCR文字校对 | `docs/testing/screenshots/ocr-correction-1366x768-light.png` · 通过 | `docs/testing/screenshots/ocr-correction-1366x768-dark.png` · 通过 | 原图与可编辑文本并列，缩放/页选择/置信度清楚；源图片白底属于原始材料本身。浅色原图核对中英文内容及两栏间距；底部操作需继续滚动。 |
| 导入预览 | `docs/testing/screenshots/import-preview-1366x768-light.png` · 通过 | `docs/testing/screenshots/import-preview-1366x768-dark.png` · 通过 | 批量分类/标签、去重、题目标题与排序图标分区清楚；底部确认栏显示3条及完整入库按钮。浅色原图确认；更下方题目字段不在首屏。 |
| 算法笔记 | `docs/testing/screenshots/algorithms-1366x768-light.png` · 通过 | `docs/testing/screenshots/algorithms-1366x768-dark.png` · 通过 | 一条演示算法、状态、权限、日期和行操作均可见，分类树未把列表推到下方。 |
| 面试总结 | `docs/testing/screenshots/interviews-1366x768-light.png` · 通过 | `docs/testing/screenshots/interviews-1366x768-dark.png` · 通过 | 空状态标题、说明与导入入口完整，搜索/分类/新建操作仍在。截图不包含真实面试原文，也不单独证明权限规则。 |
| 长期计划 | `docs/testing/screenshots/long-plans-1366x768-light.png` · 通过 | `docs/testing/screenshots/long-plans-1366x768-dark.png` · 通过 | 演示计划卡片显示状态、任务数、0%进度、领域标签和查看任务入口；卡片动作没有遮盖标题。 |
| 短期计划 | `docs/testing/screenshots/short-plans-1366x768-light.png` · 通过 | `docs/testing/screenshots/short-plans-1366x768-dark.png` · 通过 | 短期标签被选中，空状态及创建计划入口完整；没有以虚构目标填充。 |
| 今日任务 | `docs/testing/screenshots/tasks-1366x768-light.png` · 通过 | `docs/testing/screenshots/tasks-1366x768-dark.png` · 通过 | 两条任务的标题、预计时长、状态下拉、编辑/删除图标分开；看板/新增按钮及计划筛选可见。该图不是拖动或完成动作证据。 |
| 学习日历 | `docs/testing/screenshots/calendar-1366x768-light.png` · 有限 | `docs/testing/screenshots/calendar-1366x768-dark.png` · 有限 | 月份、前后月按钮、星期和日期列对齐；浅色原图核对网格。首屏只到当月22日前后的部分行，后半月和当天记录不能由本图判断。 |
| 学习统计 | `docs/testing/screenshots/analytics-1366x768-light.png` · 有限 | `docs/testing/screenshots/analytics-1366x768-dark.png` · 有限 | 四项统计和热力图、图例、日/周/月标签清楚，0值如实呈现。深色原图确认“事件数与学习时长分别统计”可读；下方图表仅露出标题，未作完整图表视觉评价。 |
| 网站信息设置 | `docs/testing/screenshots/admin-1366x768-light.png` · 通过 | `docs/testing/screenshots/admin-1366x768-dark.png` · 通过 | 七个管理标签、保存/游客预览、表单标签和已填文本清楚；深色原图确认两列输入及宽文本区没有挤压。 |
| 公开权限设置 | `docs/testing/screenshots/privacy-1366x768-light.png` · 通过 | `docs/testing/screenshots/privacy-1366x768-dark.png` · 通过 | 模块名称、说明和右侧复选框对齐，选中状态清楚；此处是视觉检查，公开数据安全由专门权限测试证明。 |
| 文件与附件 | `docs/testing/screenshots/files-1366x768-light.png` · 通过 | `docs/testing/screenshots/files-1366x768-dark.png` · 通过 | 文件名、类型、大小、引用、私有状态和行操作齐全；搜索与上传按钮分开，没有列间挤压。 |
| 登录 | `docs/testing/screenshots/login-1366x768-light.png` · 通过 | `docs/testing/screenshots/login-1366x768-dark.png` · 通过 | 引导语与表单两列平衡，用户名/密码标签和登录按钮完整；截图未包含测试密码。 |
| 命令搜索 | `docs/testing/screenshots/command-search-1366x768-light.png` · 通过 | `docs/testing/screenshots/command-search-1366x768-dark.png` · 通过 | 居中弹窗、输入提示、四条管理操作、选择高亮及键盘说明完整；深色原图检查背景遮罩与面板边界。此图为空查询状态，真实查询与方向键导航另有trace。 |

## 4. 重点复核的原图

以下12张都在联系表之外单独打开过原图，不将其余40张描述成“逐张全尺寸放大检查”：

| 主题 | 单独打开的文件 |
|---|---|
| 浅色，6张 | `blog-1366x768-light.png`、`markdown-editor-1366x768-light.png`、`ocr-correction-1366x768-light.png`、`import-preview-1366x768-light.png`、`knowledge-1366x768-light.png`、`calendar-1366x768-light.png` |
| 深色，6张 | `markdown-editor-1366x768-dark.png`、`ocr-upload-1366x768-dark.png`、`analytics-1366x768-dark.png`、`command-search-1366x768-dark.png`、`admin-1366x768-dark.png`、`answer-revealed-1366x768-dark.png` |

共同检查结果：侧栏品牌保留标志并省略长名称，收起按钮仍独立可见；主内容没有越过侧栏边界。分类树与内容列表并排，结果从顶部开始。深色主题的主文字、输入值和选中状态可辨，次级文字使用较弱层级；本报告未测量每一种文字颜色的对比率，不将肉眼可读等同于完整WCAG合规。

## 5. P0/P1/P2记录与后续边界

| 等级 | 本批结论 | 证据与处理状态 |
|---|---|---|
| P0 | 未在52张已查看首屏内发现 | 不由静态截图推断数据安全、备份原子性等不可见行为。 |
| P1 | 未发现主要控件被裁切至不可识别、整页内容空白或文档横向溢出 | 主要操作、内容树/列表和OCR历史按钮在当前视口正常；两个matrix JSON的最大横向溢出均为0。 |
| P2，已复验关闭 | 首批博客列表摘要露出代码围栏内的Mermaid源码 | 首批浅深图均可见，原始副本保留。14:47 UTC逐张查看修复后两图，源码已消失，正常正文和图表后的文字仍在；不是只凭单元测试关闭。 |
| 证据限制 | 答案与评分、日历后半月、统计下方图表不在首屏 | 已在逐页表中标“有限”；没有为了完整性自行补拍或伪造已查看状态。对应交互由工作流报告及主报告另证。 |

修复限定为公开列表/首页摘要：在截断前去掉完整代码围栏块，保留正常正文和行内技术词；文章正文、代码复制和Mermaid渲染保持原行为。报告作者只提供只读定位，没有修改应用代码。第6节的新截图复验是本次关闭P2的视觉依据。

## 6. 14:47 UTC追加复验：6张重拍原图

主代理完成修复后重新生成相关截图，本报告逐张打开以下6张1366×768原图，不以首批联系表代替新图检查：

| 文件 | 此次实际判读 |
|---|---|
| `blog-1366x768-light.png` | 摘要中的Mermaid语言名、流程图指令、节点和箭头源码均已消失；图表前后的正常中文仍显示，两行摘要未挤压标签或分页。 |
| `blog-1366x768-dark.png` | 同样不再露出源码；深色文字与标签可读，整体行距、边界和导航保留。 |
| `active-recall-1366x768-light.png` | 再次打开原图；题目、编辑器、保存提示清楚。此次文件与首批SHA256相同，没有把相同画面计成新布局改善。主操作仍仅在首屏底边露出上缘。 |
| `active-recall-1366x768-dark.png` | 同上，文件与首批SHA256相同；较短视口的原有限制仍成立。 |
| `answer-revealed-1366x768-light.png` | 重拍文件已变化，题目/编辑器及“隐藏答案”状态清楚；参考答案和评分仍在首屏下方，保留“有限”判读。 |
| `answer-revealed-1366x768-dark.png` | 同样实际打开并确认隐藏答案状态；没有把未拍入的参考答案/评分区声称为已查看。 |

新图副本和SHA256清单位于`/workspace/scratch/a45c91f08e96/laptop-visual-review/refreshed/review-manifest.json`。这次增加6次原图检查，其中2个文件与首批字节相同；并不把52个最终路径重复计成58个页面。博客P2已关闭，未发现新的P0/P1/P2；视口之外内容的证据边界保持不变。

本报告只完成1366×768的52张人工检查，不代替390、768、1440或1920视口的其他报告，也不宣称完整260张矩阵、最终无障碍或CI状态已由本报告独立验收。
