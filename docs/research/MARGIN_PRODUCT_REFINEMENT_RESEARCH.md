# Margin 产品体验升级：参考产品与源码研究

研究日期：2026-12-08。目标分支：`codex/margin-product-refinement`。开发基线：`33b1d54ede5ab4ba86ab07123435e175ac22e960`。

## 1. 方法与范围

这次研究服务于已确认的操作问题：上下文丢失、入口隐藏、主次动作混杂、长分类表单、阅读层级不足、面板没有内部间距，以及手机上的低效布局。没有把增加模块、替换编辑器、引入新的状态框架作为目标。

对下表的七个公开代码仓库，使用独立的浅克隆读取固定提交的目录树、许可证和实际源文件，不把 README 的产品描述当成实现证据。Anki、Joplin、思源至少三套真正开源的实现进行了多文件深读；另读 Outline、AFFiNE、Nim 与 py-fsrs。Linear 和 Raycast 使用官方产品文档，未声称获得其应用源代码。未把参考产品部署为 Margin 的依赖，未复制第三方代码、图标、文案、商标或样式文件。

| 产品 | 本次固定版本 / 来源 | 许可证核对 | 在本次中的用途 |
| --- | --- | --- | --- |
| [Anki](https://github.com/ankitects/anki) | `c0067b0c30fc456964a376629e58b6df3c840cf2` | 根 LICENSE：AGPL-3.0-or-later；部分贡献 BSD-3-Clause，组件仍应逐项核对 | 题目浏览、选择与编辑上下文；内容与复习职责分离 |
| [Joplin](https://github.com/laurent22/joplin) | `c8145f49801cd7c226a537f9a1176001adacb7a6` | 根 LICENSE：AGPL-3.0-or-later；子目录另有 LICENSE 的适用其许可 | 目录键盘操作、选中项、滚动和编辑焦点 |
| [思源](https://github.com/siyuan-note/siyuan) | `c901a60323f3ad22867145f16ace0cface627b5a` | 根 LICENSE：AGPL-3.0；不凭 README 推定所有附属服务相同 | 笔记路径、异步任务归属、搜索归一化 |
| [Outline](https://github.com/outline/outline) | `31ce1174bea9da197f35b97eed2af4b3f7a63c0a` | BSL 1.1；当前 Licensed Work 1.13.0，变更日期 2030-11-15 后适用 Apache 2.0。当前不是 OSI 开源许可；商业 Document Service 有额外限制 | 文档路径、移动导航、阅读布局的原则参考 |
| [AFFiNE](https://github.com/toeverything/AFFiNE) | `7974a1d1fbdf84209501709129d215d89060f74b` | 根 LICENSE 对不同目录区分许可；本次读取的前端文件在 MIT 范围，backend 与 common/native 不能据此推定 MIT | 保留真实链接语义和工作区上下文 |
| [py-fsrs](https://github.com/open-spaced-repetition/py-fsrs) | `cb8b14e5157d14e7f8e448be2e5cbb933197ff6c` | MIT | 确认复习状态与日志的职责，不重做现有算法 |
| [Nim](https://github.com/ibelick/nim) | `f797dc5f2689a5e28bd9d6d93b767e9fbbd10bec` | README 自述 free/open-source，但此提交目录树中没有 LICENSE，package.json 也没有许可字段；不能据此认定取得代码复用许可 | 仅参考公开页面的阅读节奏和状态动效，不计入“三个开源项目”名额 |
| [Linear](https://linear.app/) | [官方 Search 文档](https://linear.app/docs/search)，2026-12-08 读取 | 产品文档不授予应用实现复用许可 | 全局搜索和当前列表筛选的区分 |
| [Raycast](https://raycast.com/) | [官方 Action Panel 文档](https://manual.raycast.com/action-panel)，2026-12-08 读取 | 产品文档不授予应用实现复用许可 | 主动作、上下文次要动作、键盘入口 |

固定提交和下文的文件链接用于复查本次读到的实现；它们不表示 Margin 升级或追踪这些项目的最新依赖。

## 2. Anki：浏览上下文与复习行为分离

实际阅读的源文件：

- [qt/aqt/browser/browser.py](https://github.com/ankitects/anki/blob/c0067b0c30fc456964a376629e58b6df3c840cf2/qt/aqt/browser/browser.py)
- [qt/aqt/browser/layout.py](https://github.com/ankitects/anki/blob/c0067b0c30fc456964a376629e58b6df3c840cf2/qt/aqt/browser/layout.py)
- [qt/aqt/browser/table/state.py](https://github.com/ankitects/anki/blob/c0067b0c30fc456964a376629e58b6df3c840cf2/qt/aqt/browser/table/state.py)
- [qt/aqt/browser/sidebar/searchbar.py](https://github.com/ankitects/anki/blob/c0067b0c30fc456964a376629e58b6df3c840cf2/qt/aqt/browser/sidebar/searchbar.py)
- [qt/aqt/browser/previewer.py](https://github.com/ankitects/anki/blob/c0067b0c30fc456964a376629e58b6df3c840cf2/qt/aqt/browser/previewer.py)
- [LICENSE](https://github.com/ankitects/anki/blob/c0067b0c30fc456964a376629e58b6df3c840cf2/LICENSE)

浏览器保存搜索历史与最近一次查询，刷新复用 `_lastSearchTxt`；`reopen` 恢复检索和选中卡片；检索或离开编辑区域前通过 `ensure_editor_saved` 确保编辑完成。`ItemState` 把卡片列表和笔记列表的列、排序配置分别管理，避免展示形式变化破坏用户的列表状态。预览器单独管理问题/答案显示和窗口清理，不把“看过一次答案”隐式当成一次正式复习。布局支持自动、水平和垂直分栏，但不会把全部界面配置变成内容模型字段。

**Margin 的采用：** 列表检索、分页、排序、选中内容和回到列表的地址由 URL 表达；题目侧栏与全屏页共用 `QuestionReader`；题干、个人笔记、代码和答案版本保持独立；进入题目详情不会产生复习记录。练习与 FSRS 继续使用原有模型。

**没有采用：** Anki 的查询 DSL、Qt 信号系统、卡片模板引擎和独立卡片数据库。Margin 当前无需增加一个同级“卡片库”；这会与题库重复，并使版本答案、私人笔记的权限更难理解。

## 3. Joplin：目录导航、选择与滚动是同一条任务链

实际阅读的源文件：

- [NoteList/utils/useOnKeyDown.ts](https://github.com/laurent22/joplin/blob/c8145f49801cd7c226a537f9a1176001adacb7a6/packages/app-desktop/gui/NoteList/utils/useOnKeyDown.ts)
- [NoteList/utils/useAutoScroll.ts](https://github.com/laurent22/joplin/blob/c8145f49801cd7c226a537f9a1176001adacb7a6/packages/app-desktop/gui/NoteList/utils/useAutoScroll.ts)
- [Sidebar/hooks/useOnSidebarKeyDownHandler.ts](https://github.com/laurent22/joplin/blob/c8145f49801cd7c226a537f9a1176001adacb7a6/packages/app-desktop/gui/Sidebar/hooks/useOnSidebarKeyDownHandler.ts)
- [LICENSE](https://github.com/laurent22/joplin/blob/c8145f49801cd7c226a537f9a1176001adacb7a6/LICENSE)
- 产品补充：[Rich Text Editor 官方说明](https://joplinapp.org/help/apps/rich_text_editor/)

`useAutoScroll` 跟踪选中笔记和目录，在跨目录切换时等待目标笔记真正进入列表，找到索引后才滚动，避免先滚到错误位置又跳一次。键盘处理同时考虑上下移动、翻页、Home/End、多选、重新排序以及已完成项目从当前列表消失后的下一项选择。侧栏把父子目录展开、选择和焦点进入笔记列表分开；完成动作有无障碍反馈。Rich Text 官方文档也明确说明富文本与底层 Markdown 之间的限制，编辑器外观相近不等于可无损换用不同数据格式。

**Margin 的采用：** 在现有目录/笔记模型上保留返回路径和目录位置；把文件的重命名、移动、排序、回收放在同一文件上下文；真实链接仍可复制或新窗口打开。Modal 关闭后恢复触发控件的焦点，避免每次操作后键盘用户从页面头部重新寻找位置。

**没有采用：** Joplin 的多端同步、插件容器和 Redux 状态框架。没有迁移 Tiptap/CodeMirror，更没有把富文本序列化策略当成视觉重构一并改变。笔记数量较大时先测量再决定是否分批渲染；研究成熟产品不是提前引入虚拟列表的充分理由。

## 4. 思源：路径完整、异步操作具有明确归属

实际阅读的源文件：

- [app/src/protyle/breadcrumb/globalPath.ts](https://github.com/siyuan-note/siyuan/blob/c901a60323f3ad22867145f16ace0cface627b5a/app/src/protyle/breadcrumb/globalPath.ts)
- [app/src/protyle/breadcrumb/history.ts](https://github.com/siyuan-note/siyuan/blob/c901a60323f3ad22867145f16ace0cface627b5a/app/src/protyle/breadcrumb/history.ts)
- [app/src/config/search/normalize.ts](https://github.com/siyuan-note/siyuan/blob/c901a60323f3ad22867145f16ace0cface627b5a/app/src/config/search/normalize.ts)
- [LICENSE](https://github.com/siyuan-note/siyuan/blob/c901a60323f3ad22867145f16ace0cface627b5a/LICENSE)

`globalPath` 将笔记本、文档祖先和块内路径合并；请求前后都会再次核对笔记本是否可访问，获取失败保留可用路径。`DocumentHistory` 为当前文档订阅撤销状态，以 `pending` 防止重复执行，以 `disposed`、文档 ID、笔记本 ID 和 DOM 是否连接判断异步返回是否仍属于当前编辑器，执行前刷出待处理输入，销毁时解除订阅。搜索归一化把标题、描述和选项变为检索条目，展示层不需要把全部选项永久铺开。

**Margin 的采用：** 笔记目录路径有清晰根入口；返回不是临时写死到某个列表。108 个练习分类以关键词过滤、有限初始选项、展开入口及已选数量呈现，仍使用原分类数据。题目编辑、导入校对和弹窗按当前内容状态显露动作，避免后台执行信息挤占主要编辑任务。

**没有采用：** 块级数据库、双链图谱、无限画布、独立索引服务。Margin 的需求是管理题目、长期文档和一次真实面试事件；复制块编辑系统会提高迁移风险，也不会直接解决这些已确认的问题。本次也没有复制参考源码中的 HTML 文本解析方法。

## 5. Outline：读者可理解的路径和移动侧栏

实际阅读的源文件：

- [app/components/Breadcrumb.tsx](https://github.com/outline/outline/blob/31ce1174bea9da197f35b97eed2af4b3f7a63c0a/app/components/Breadcrumb.tsx)
- [app/components/DocumentBreadcrumb.tsx](https://github.com/outline/outline/blob/31ce1174bea9da197f35b97eed2af4b3f7a63c0a/app/components/DocumentBreadcrumb.tsx)
- [app/components/InputSearch.tsx](https://github.com/outline/outline/blob/31ce1174bea9da197f35b97eed2af4b3f7a63c0a/app/components/InputSearch.tsx)
- [app/components/Sidebar/Sidebar.tsx](https://github.com/outline/outline/blob/31ce1174bea9da197f35b97eed2af4b3f7a63c0a/app/components/Sidebar/Sidebar.tsx)
- [LICENSE](https://github.com/outline/outline/blob/31ce1174bea9da197f35b97eed2af4b3f7a63c0a/LICENSE)

文档面包屑结合集合、祖先、归档/删除上下文构建，长路径用中间折叠控制占位，根和当前文档仍可辨认。容器 `min-width: 0` 与可压缩文字让长标题不会强行撑破布局。侧栏移动端宽度来源于视口，桌面端宽度来自用户设置；路由变更会收起移动侧栏，组件销毁解除观察/监听。读取也发现其现实现有较复杂的悬停、拖动、触控与桌面整合，不适合为 Margin 原样引入。

**Margin 的采用：** 路径、阅读区、工具栏是三个职责；题目标题使用明确字号和行高；桌面内容拥有最大阅读宽度，手机把次要动作收入更多。PanelHeader/PanelBody 显式拥有间距，边框容器本身不增加全局 padding。

**没有采用：** MobX、styled-components、可拖动侧栏系统、组织/集合权限模型。当前 BSL 许可不等同开放源码授权，所有实现独立编写。

## 6. AFFiNE：不要为了工作区路由丢掉浏览器链接能力

实际阅读：[workbench-link.tsx](https://github.com/toeverything/AFFiNE/blob/7974a1d1fbdf84209501709129d215d89060f74b/packages/frontend/core/src/modules/workbench/view/workbench-link.tsx)、[LICENSE](https://github.com/toeverything/AFFiNE/blob/7974a1d1fbdf84209501709129d215d89060f74b/LICENSE)、[LICENSE-MIT](https://github.com/toeverything/AFFiNE/blob/7974a1d1fbdf84209501709129d215d89060f74b/LICENSE-MIT)。

工作区链接仍生成真实 href；点击时先尊重事件取消和修饰键，再选择在当前或其他视图打开，辅助点击也单独处理。浏览器能力和应用工作区可以并存。

**采用：** Margin 的题目、笔记和公开详情的返回上下文写在 URL 中，复制深层链接和新窗口访问有意义。**不采用：** AFFiNE 的多视图工作台、画布与协作架构；当前不是解决同一问题的必要成本。

## 7. py-fsrs：保持内容、当前调度状态与作答历史的边界

实际阅读：[fsrs/card.py](https://github.com/open-spaced-repetition/py-fsrs/blob/cb8b14e5157d14e7f8e448be2e5cbb933197ff6c/fsrs/card.py)、[fsrs/scheduler.py](https://github.com/open-spaced-repetition/py-fsrs/blob/cb8b14e5157d14e7f8e448be2e5cbb933197ff6c/fsrs/scheduler.py)、[LICENSE](https://github.com/open-spaced-repetition/py-fsrs/blob/cb8b14e5157d14e7f8e448be2e5cbb933197ff6c/LICENSE)。

卡片状态包含 due、last_review、stability、difficulty 等调度字段；`review_card` 复制输入卡片，基于明确的评分和 UTC 时间返回新卡片与独立 ReviewLog。调度参数有校验，不由前端的“看过”“打开”事件替代正式评分。

**采用：** 保留项目已集成的 FSRS 和作答记录，只改练习入口、分类选择和反馈层级。面试回顾可把题目加入复习，但不直接篡改为已复习。**不采用：** 更新算法版本、调参平台、预测面板或第二套排程实现；本次没有算法更换依据。

## 8. Nim：公开页面的节奏适合参考，管理页面仍要有密度

实际阅读：[app/page.tsx](https://github.com/ibelick/nim/blob/f797dc5f2689a5e28bd9d6d93b767e9fbbd10bec/app/page.tsx)、[app/layout.tsx](https://github.com/ibelick/nim/blob/f797dc5f2689a5e28bd9d6d93b767e9fbbd10bec/app/layout.tsx)、[components/ui/animated-background.tsx](https://github.com/ibelick/nim/blob/f797dc5f2689a5e28bd9d6d93b767e9fbbd10bec/components/ui/animated-background.tsx)、README 与 package.json。

公开页面用较窄的单列阅读区及小组块形成节奏；选中背景组件以共享 layout ID 让状态位置连续移动。实际组件主要绑定 hover/click，没有证据支持直接把它视为一套完整的键盘和 reduced-motion 方案。Margin 不照搬视频悬浮、磁吸链接或模糊入场；这些效果对频繁管理任务没有必要。

**采用：** 公开文章保留编辑式阅读宽度，项目保留项目摘要和媒介展示；状态切换及时、局部。**不采用：** 全站 `max-w-screen-sm`、新的字体外部依赖、带延迟的逐项入场，以及未取得明确许可的任何组件源码。

## 9. Linear / Raycast：搜索作用域清楚，主动作不用寻找

[Linear 的官方搜索说明](https://linear.app/docs/search)区分工作区搜索和当前视图过滤，并提供筛选、最近搜索和键盘入口。[Raycast 的 Action Panel 说明](https://manual.raycast.com/action-panel)把当前项目的主要执行与上下文次要动作分开，允许键盘快速呼出动作面板。

**采用：** 保留 Margin 原有命令搜索；面试回顾进入正常导航；练习配置把“创建练习”放在顶部；专注计时把开始/继续置于可选关联设置之前；题目导出、整理、编辑等归入更多，阅读与练习仍直接可见。已有题目/笔记按标题查找，不要求用户记住数据库 ID。

**不采用：** 新建另一个命令中心、企业项目层级或自定义快捷键平台。现有 Cmd/Ctrl+K 和应用菜单足以承载这轮改进。

## 10. 研究如何落实到本次代码

| 问题 / 业务 | 本次独立实现 | 借鉴的原则 | 增加的复杂度与验证 |
| --- | --- | --- | --- |
| 题目侧栏和全屏字段不同；返回丢上下文 | `QuestionReader.tsx`、`Question.tsx`、`collectionRoute.ts`、`workspaceNavigation.ts` | Anki 内容/选择分离；AFFiNE 真实链接 | 一个共享阅读器、集中 URL 工具；验证列表→详情→编辑→返回、刷新和新窗口 |
| 笔记目录和文件动作不连贯 | `Notebooks.tsx`、Layout 导航、文件动作样式 | Joplin 选中/目录/焦点；思源完整路径 | 沿用原目录模型；验证排序、移动、删除与返回 |
| 总览和技术档案贴边 | `ui/index.tsx` 的 PanelHeader/PanelBody、`Dashboard.tsx`、`ProjectDossier.tsx` | Outline 容器职责分离 | 小型包装组件；不改全局 `.panel`，避免旧页双重留白 |
| 全屏标题不足、手机工具栏占高 | QuestionReader 标题、`.question-more`、统一阅读宽度 | Outline 阅读层级；Raycast 主次动作 | 原生 details 和现有按钮，不增加菜单依赖；键盘/手机验证 |
| 108 分类撑长创建练习 | `Practice.tsx` 搜索、初始 8 项、展开和已选数量 | 思源检索组织；Linear 作用域搜索 | 组件本地过滤状态，不增加后台索引；验证末尾分类可找到并保存 |
| OCR 完成后监控挤占校对 | `Import.tsx` 完成态收起执行区、移动原文/校对切换 | 按任务阶段显露必要动作 | 保留全部失败/重试功能，失败自动展开；真实导入流程回归 |
| 专注需要滚过可选字段才能开始 | `Analytics.tsx` 的 StudyPage | Raycast 主动作优先 | 可选 details、标题检索沿用 `/content`；未开启关联区不新增查询 |
| 手机月历过密、非当月文字对比不足 | `Planning.tsx` 日程视图、日历日期标签、颜色修正 | 信息表达随任务密度改变 | 复用已有日期数据与同一详情 Modal；自动/网格/日程可切换 |
| Modal 关闭后焦点丢失 | `ui/index.tsx` 提前记录触发控件 | Joplin 保持下一步操作位置 | 无依赖增加；包含 native autofocus 竞争与重复开关测试 |
| 项目图片需要内部 URL | `ProjectMediaPicker.tsx`、响应式媒体网格 | 真实项目上下文内直接选择资料 | 沿用上传/附件 API；上传仍默认私有，公开单独确认 |

这些原则是结合 Margin 的数据模型后形成的判断，不是从参考产品直接推出的唯一设计。最终接受标准仍然是 Margin 自身的真实浏览器流程、多尺寸截图、键盘操作和后端权限测试；参考产品的成熟度不能代替本项目验收。
