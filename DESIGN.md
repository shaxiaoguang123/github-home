# Margin design system

## V3 工作台

总览是登录落点。一级空间只展开当前组。笔记目录与题库分类使用各自的树。创建、导入、收藏和练习操作跟随所在页面。模型、博客和设置留在导航底部。手机用抽屉访问完整目录，底栏保留五个常用入口。全屏题目和专注练习隐藏常驻导航。

桌面正文与侧栏在断点切换时立即调整宽度，抽屉可以独立过渡。热力图使用真实活动、强度色阶及可读日期说明。长表格和全年活动图可以在组件内横向浏览。整页不能横向滚动。详情页按需展开来源、版本和高级配置。导入状态要区分已入库、待检查、生成回答中和生成失败。

当前分支请看[产品与迁移说明](docs/iterations/MARGIN_V3.md)和[验证记录](docs/testing/MARGIN_V3.md)。下方历史记录不代表 V3 已通过发布验收。


## 逐块核对

答案整理稿旁可展开原文列表，逐块定位到页图、移出或撤销。已移出项保留在原位置，用删除线和撤销按钮标明状态。人工改写过的整理稿单独保留。若移出最后一块会使手稿失去来源，先提示处理手稿。提示词评测按题列出差异，保留原始输入输出以便复查。

## 提示词与校对

提示词按用途选择。编辑时可查看生效版本差异，保存响应保留请求发出后的输入。评测先选文档版本和范围，再查看发送内容与模型。结果同时列出题首命中、漏配、多配、错配和跨页分母。缺少跨页样本时保留空分母。答案页重新打开后仍能逐条处理个人建议。

## 私有工作台

侧栏按个人题库、知识笔记、AI 研究与学习分组，低频目的地折叠。顶部路径用链接返回实际集合或上级任务；长文标题保留在独立阅读区。首页以三行真实资料作为继续入口，统计放在其后。桌面导入把题目、原文与编辑分区；手机一次专注于一个区域。沿用现有纸色、前景与强调色变量，中文界面使用系统字形，图标采用现有 Lucide。研究报告证据与答案版本独立展现。[设计依据](docs/iterations/PRODUCT_WORKSPACE.md)

## 模型服务

桌面在左栏选择服务，右侧编辑连接。手机把服务列表收为下拉，在同一屏展示 Base URL、API Key、模型 ID 和保存操作。填写模型 ID 后直接列出该模型可选的推理档位。已保存的模型在行内选择并保存，恢复服务商默认与显式关闭推理是两个独立选项。服务名称、协议与环境变量移入高级设置。模型库按服务分组，在模型行展示已绑定的学习任务和最近一次文本检测状态。颜色、尺寸和对照来源见[模型连接验收](docs/testing/MODEL_CONNECTIONS.md)。

## Purpose

Public pages express a personal reading and writing space. Private screens support repeated learning operations without decorative interruptions. The same paper, ink, emerald accent, typography and interaction vocabulary connect both areas.

The design borrows principles, not identity, from EXIST-D's editorial hierarchy, Shiro's reading surfaces, Nim's restrained component motion and Linear's dense navigation. Actual source evidence and license observations are recorded in docs/research/.

## Color and hierarchy

- Light page: #FBFAF7; surfaces: white; ink: #1F1D1A; border: #E8E4DC; accent: #2F7A63.
- Dark page: #141413; surfaces: #1B1B19; ink: #ECEBE6; border: #2B2A27; accent: #6CC3A5.
- Do not use accent alone to distinguish a state. Text and icons identify status.
- Use a consistent 4/8px rhythm with larger 24/32/48/64px section spacing.
- Body text is normally at least 16px; practical labels normally 14px. Secondary metadata may be 12–13px.
- Chinese uses available system CJK fonts; English uses the chosen system/local sans family; editorial headings may use a serif family. Code uses a system monospace stack. Core use must not require external font requests.

## Layout

The public homepage has a large typographic lead, a small marginal annotation and an asymmetric index of real projects/writing. Content sections may use lists, ruled rows and typographic metadata; do not render every section as a card grid.

The private workspace has a stable sidebar, compact top navigation, a meaningful page title and local actions. Knowledge browsing uses a tree, result list and detail reading panel when width permits. On small screens these become sequential views. Editors keep toolbar actions reachable and contain long code/tables within horizontal scroll regions.

## Input and states

Every clickable control must perform a real action or navigate to a real destination. Controls share border radius, focus treatment, height and icon sizing. Button copy states an action. Empty states explain how to create the first record. Loading skeletons preserve layout. Error messages preserve user input and expose a retry path. Confirmations identify the actual content affected.

Content is rendered through the shared Markdown renderer. External embedded images remain opt-in. Long headings wrap. Repeated actions are guarded against double submissions. Dialogs manage focus and have keyboard closure and mobile-safe sizing. Destructive changes expose impact or confirmation.

## Responsive and review gates

Review 1920×1080, 1440×900, 1366×768, 768×1024 and 390×844. Every major route needs desktop/mobile light/dark evidence. Check readability, density, alignment, visible focus, overflow, dialogs, form labels, navigation and scroll behavior. Inspect screenshots as images; automated dimensions alone do not constitute visual review. Keep actual observations in docs/testing/VISUAL_REVIEW.md.

Private user data and biography must never be fabricated to decorate a screen. Original demonstration records are explicitly labelled and removable.

## 2026-12 产品体验升级：已实现的容器与响应式规范

本节记录 `codex/margin-product-refinement` 的实际实现，保留前文作为设计演进记录。数值以 [styles.css](frontend/src/styles.css)、[共享 UI 组件](frontend/src/components/ui/index.tsx) 和 [ContentReading.css](frontend/src/components/ContentReading.css) 为准；测试结论见 [设计验证记录](docs/testing/PRODUCT_REFINEMENT_DESIGN.md)，不能仅凭本规范判断页面已经验收。

### 颜色与容器职责

继续使用暖白、近黑和青绿色。当前默认浅色 `--bg` 为 `#fbfaf7`、`--surface` 为 `#fff`、`--text` 为 `#252822`、`--text-muted` 为 `#64685d`、`--border` 为 `#e6e6df`；深色分别为 `#141614`、`#1c1f1b`、`#eceee7`、`#a3aa9c`、`#33382e`。浅色强调色默认 `#2f7a63`，允许既有用户设置覆盖；深色强调色由该设置的 30% 与 `#c0edd7` 混合，按钮文字使用 `#102a1b`。这些是当前运行值，前文历史色值不用于覆盖现有主题。

`.panel` 负责边框与背景，**不统一增加 padding**。`PanelHeader` 和 `PanelBody` 各自使用 `--panel-space`；相邻的 `.panel-header + .panel-body` 去掉 body 顶部 padding，避免标题到正文形成双重间距。

| 范围 | `--panel-space` | 本轮实现 |
| --- | ---: | --- |
| 大于 800px | 24px | 总览 header/body、项目技术档案内容包装 |
| 681–800px | 20px | 保留平板内容面积 |
| 不大于 680px | 16px | 手机局部内容间距；`--section-gap` 从 24px 变为 20px |

面板标题为 18px、650 字重、1.45 行高；680px 以下 `PanelHeader` 标题为 17px。动作容器使用可换行 flex 和 8px gap。`PageHeader`、`FormField`、`EmptyState`、`LoadingState` 是既有 `PageHead`、`Field`、`Empty`、`Loading` 的别名；不另建一套状态处理。新页面优先组合这些组件，已有包含内间距的页面不能再机械套一层 body。

### 题目与公开阅读

私有题目侧栏与全屏页共用 `QuestionReader`。全屏 `.question-page` 最大 1000px，保持居中；全屏标题使用 `clamp(24px, 2.4vw, 34px)`、650 字重、1.4 行高，800px 以下为 26px、680px 以下为 24px。侧栏的 h2 标题固定 24px。题干后间距 28px，补充阅读区上下 padding 各 18px，边界以细线而非重复大卡片表达，长代码在自身区域横向浏览。

`ContentContainer` 的可选 reading 变体最大 880px；这不是全屏题目或所有管理列表的强制宽度。公开 `ContentReading` 正文沿用最大 73ch、1.78 行高，文章保留目录与阅读进度；项目保留档案与媒介两栏结构。不能为了共用渲染器，把公开项目变成与博客完全相同的页面。

题目主工具栏保留返回、练习和更多入口；收藏、编辑、导出与整理放入原生 `details` 的更多区。全局顶栏已有退出专注时，不重复放置退出按钮。680px 以下本轮题目、文件动作、项目图片操作和发布动作的触摸高度至少 44px。

### 小屏的任务优先级

断点按实际职责使用，不强迫所有功能共用一个断点：

- **800px 以下 OCR 校对**：用“校对文本 / 对照原文”切换两个仍挂载的区域，按钮最小 44px。成功且无待处理异常时收起执行记录；失败、暂停、预算中止和错误仍能直接看到恢复信息。
- **680px 以下练习与专注**：创建练习按钮在配置头部，占完整一行、高度至少 44px；分类初始显示 8 项并保留已选项，搜索与展开可访问全部分类，分类区最高 200px（桌面 224px）。开始/继续专注排在可选关联设置之前，空闲计时器从 52px 调整为 42px。
- **680px 以下档案与项目**：项目搜索、选择纵向排列，长文本最小高度 144px；媒体选择放在编辑主区域。项目上下文导航可两项一行，图片网格最小列宽从 160px 调整为 130px，图片以 4:3、`object-fit: contain` 展示，不拉伸截图。原生文件输入仍可键盘聚焦，外层 label 显示 2px 焦点轮廓。
- **680px 以下任务与日历**：任务文字与状态/动作分为两层，状态与 44px 编辑/删除按钮同排，长标题允许自然换行。自动日历显示日程列表，仍可明确切回网格；视图选择与上月/本月/下月分组，避免单个箭头掉行。可点击的非当月日期保持 opacity 1，以 `--text-muted` 区分，不伪装成禁用。

短周期热力图保持内容宽度，格子 18px、gap 5px，图例紧邻数据；统计页旁边呈现已有的记录天数、连续学习和时长，不用空白宽面板包围一小块图形。全年活动图仍允许组件内部横向浏览。

### 通知与发布检查

`Toasts` 在 800px 以下仅显示最新一条成功消息，错误消息全部保留至原有自动移除或手动关闭。600px 以下通知位置为 `bottom: calc(76px + env(safe-area-inset-bottom))`，避开底栏；桌面为右/下各 26px，最大宽度 430px。容器和消息正文透传指针，关闭按钮单独接收事件，目标为 44×44px。减少遮挡不通过隐藏错误、缩小触摸区或取消反馈实现。

发布依赖列表最高 `min(44vh, 400px)` 并内部滚动；文件名与解释允许换行，手机授权状态移到下一行。访客预览桌面内间距 24px、680px 以下 16px，图片保持比例，长代码内部滚动。检查、逐项附件授权和匿名预览是不同操作，视觉上的“已授权”必须对应服务端返回状态。

本轮视觉矩阵覆盖 1920×1080、1440×900、1280×800、1024×768、768×1024、390×844、360×800 浅色，以及 1440/768/390 深色。页面尺寸检测与截图人工检查分别记录；临时加载截图、未授权图片和执行错误不能作为成品页面通过证据。
