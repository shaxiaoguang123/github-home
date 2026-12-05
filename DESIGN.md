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
