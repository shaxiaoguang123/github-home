# 产品体验升级：导航、阅读与图片操作验证

日期：2026-12-08。开发基线：`codex/margin-import-engine@33b1d54ede5ab4ba86ab07123435e175ac22e960`；修改位于独立 `codex/margin-product-refinement` 工作副本。本专项的浏览器记录对应集成开发过程，最终固定提交的完整质量门以 `REGRESSION_REPORT.md` / 最终验收报告为准。

## 1. 范围和证据边界

本次重新读取了旧报告中 FE-001–009、MAN-03、A11Y-01、VIS-02 的完整说明，并检查原 `frontend-audit/frontend-product-review.md`、`browser-findings.json` 和旧截图。没有将源码风险与产品建议直接当成已复现事故：FE-005、FE-006 原本属于源码/性能风险；FE-008、FE-009、VIS-02 属于产品或架构建议。

这份记录负责题库、笔记、公开内容的导航状态、统一题目阅读器、面试入口、已有题目关联和项目选图。完整 A–F 流程、OCR 专项、后端安全边界、七种分辨率与 CI 结果由中央验收汇总，不能由这份定向记录替代。

证据包相对目录：

- `navigation-notebooks-before/`、`navigation-notebooks-after/`：1000/5000 条真实 SQLite + Chromium 性能测量和截图。
- `navigation-visual-round1/`、`navigation-visual-round2/`：两轮完整定向操作和 11 页面 × 3 尺寸 × 2 主题截图。
- `navigation-media-followup/`：媒体区域移入项目主内容后，桌面/平板/手机深浅主题定向复核。
- `navigation-reader-followup/`：补充等待 Markdown 与答案加载完成后的题目阅读截图。
- `navigation-race-regression/`、`navigation-race-fixed/`、`navigation-final-check/`：中央独立审查发现快速筛选/重复答案区后的失败记录与修复回归。
- `navigation-final-targeted/`：固定产品提交 `7dcb681325399f09814b4e4b557328bb455d479e` 上的最终快速筛选与个人答案专项，结果和三张实际截图完整落盘。

各目录 `results.json` 记录每条操作的通过/失败、视口、URL 和页面错误；`screenshots/` 保存真实截图。关键对照图由集成验收选择进入 `docs/testing/refinement/screenshots/`。不得将没有相应截图的浏览器或屏幕尺寸标为已验收。

## 2. 产品与实现决定

### 导航保留业务边界

一级工作台结构采用总览、笔记、题库、练习与复习、面试回顾、项目、计划。工具区提供博客管理、文件与附件、模型服务和设置。面试回顾有正常的“面试记录”和“新建面试回顾”入口，复用已有 `Content.kind=interview` 与 `/workspace/new/interview`。私有标签统一为“面试回顾”，公开整理稿继续称“面试经验”。

手机底部仍保留五个高频入口，面试回顾从正常抽屉导航进入；没有为了增加入口挤压所有手机触摸区域。题库、文档、真实面试事件以及 FSRS 复习没有被合并成同一种业务。

### URL 是列表状态的持久来源

`collectionRoute.ts` 提供同一组约定：

1. 可恢复筛选放进 URL，包括 `q/category_id/page/sort/item/folder/recent` 等。
2. 详情和编辑 URL 的 `returnTo` 明确指向集合，支持刷新、复制链接、新标签页，不依赖临时 React Router state。
3. 集合白名单分别限定私有和公开路径；拒绝外部地址、编码路径、控制字符、反斜杠、非集合页面与 hash，并剥除嵌套 `returnTo`。
4. 临时滚动值留在内存中，按历史键及集合 URL 存储。页面内返回或浏览器 POP 可恢复；从另一设备打开没有历史滚动记录时仍能恢复筛选与选中内容，不承诺还原原设备像素位置。
5. 公开分类、标签、归档进入文章详情也传递同一协议，文章邻接导航继续保留来源集合。
6. `useCollectionParams` 在路由过渡期间累积尚未提交的筛选更改，避免后一次选择覆盖刚输入的查询；浏览器 POP 与独立跳转重置临时值。题库/公开列表在查询词 debounce 稳定前不发送旧词请求，其他筛选不需要等待额外防抖。

这解决的是完整的列表 → 阅读 → 编辑 → 返回链路，而不是单独给返回按钮增加一个地址。新建/保存后的 URL 由 `Content.tsx` 与 `useContentDraft.ts` 集成同一协议。

### 题目只保留一个私有阅读组合

`QuestionReader` 在侧详情和全屏共用题干、标签、`AnswerLibrary`、私人笔记、独立代码、原口述版/追问/原理/易错点、`ContentRelations` 和 `KnowledgeLinks`。原有答案版本库和关联 API 保留。公开页继续使用经过后端公开投影的 `ContentReading`，不会因为共用 UI 而带出私人答案或笔记。

全屏页主操作保留返回、练习、上一/下一题和更多。编辑、收藏、导出、格式整理在“更多操作”中；退出专注由现有顶栏承接，避免两处重复。标题提升到阅读标题层级，手机主操作具备正常触摸高度。

### 笔记先测量，再控制渲染规模

保留当前树元数据 API，不新增分页服务、虚拟列表框架或客户端数据层。搜索、目录和排序写入 URL；每页渲染 50 条文档，搜索仍遍历完整元数据。移动顺序提交当前目录的完整 ID 序列，不能只提交当前页。更多操作提供上移/下移和目标文件夹，拖放与键盘复用同一后端操作；成功后提示新位置。

### 图片与关系编辑属于业务流程

`ProjectMediaPicker` 支持本地上传、按文件名搜索已有图片、选择封面/图库、预览、上移下移、移除。它只编辑引用，不授予公开权限；上传默认私有。已有外部 URL 保留，但编辑器不主动加载外部图片。

选图器放在项目介绍下方、私有技术档案之前的主内容区域。第一轮截图证明放在侧栏会让 1440 屏幕中大部分区域留空、390 屏幕只剩半列录入空间，因此不能仅靠缩小按钮修复。公开项目依旧使用项目档案、状态、技术栈与说明的独立结构。封面通过现有安全 Markdown 阅读器显示，图库去除与封面相同的 URL；匿名预览继承相同的无凭据附件策略。

`RelatedQuestionPicker` 搜索现有题库并写入 `extra.related_question_ids`，不创建题目副本、不覆盖参考答案。实际回答和薄弱点仍记录在本次面试；现有 `ContentRelations` 提供加入复习和任务关联。

## 3. 逐项核验

| 原编号 | 原证据类型 | 本次处理 | 验收证据 |
| --- | --- | --- | --- |
| FE-001 | 已复现 | 正常导航与专属新建入口；私有与公开命名分离 | 实际点击导航创建面试、填写回答/薄弱点、保存刷新、关联现有题并加入今日复习 |
| FE-002 | 已复现 | `QuestionReader` 共用阅读组合 | 同一题在侧栏和全屏打开私人笔记/独立代码；两种关联区可见；真实 API 详情加载 |
| FE-003 | 已复现 | 集合 URL + `returnTo` + 临时滚动协议 | `q=RAII/category_id/page=2/sort=title/item` 经全屏、编辑、刷新、返回及新标签页完整保留 |
| FE-004 | 已复现 | 笔记 `q/folder/sort/page/item` URL 化 | 55 条目录，搜索后第 2 页 5 条，编辑刷新返回仍为同 5 条且选中项保持 |
| FE-005 | 源码风险 | 上移/下移、成功反馈与完整排序序列 | 实际用 Enter 展开更多、Enter 上移第 51 项，数据库位置为 49；目录仍有完整 55 条 |
| FE-006 | 性能风险 | 先执行 1000/5000 测量，再引入每页 50 行 | 第 4 节原始测量；5000 条 DOM 从 55234 降到 788，无需变更树 API |
| FE-007 | 已复现 | 公开搜索/分页 URL；项目/博客/分类归档统一返回 | 匿名博客第 2 页、项目搜索、标签索引、刷新与复制链接均通过；1704px 滚动位置真实恢复 |
| FE-008 | 产品建议 | 上传/选择/排序/移除图片，不再要求手填内部 URL | 真实文件输入上传，选择已存在私有图，保存刷新、授权前匿名 404、显式授权后匿名 200 |
| FE-009 | 架构建议 | 提取阅读器、媒体选择器、题目关联器与返回辅助 | 减少已有阅读组合漂移；未宣称大型 `Content.tsx` 已完全拆分 |
| MAN-03 | 已复现 | AST 解析 Markdown 摘要，支持图片/链接/标题/代码/文本；项目摘要字段保留 | 单测覆盖嵌套链接/图片路径/参考式链接/代码；真实公开项目卡片不出现 `![` 或 `/api/files/`，可读正文仍保留 |
| A11Y-01 | 已复现 | 品牌链接使用可见文字作为可访问名称 | 实际浏览器可访问树为“Margin · 页间”，不再用不含可见名称的覆盖 aria-label |
| VIS-02 | 产品建议 | 合并次要操作、取消重复退出、提高标题层级 | 第一/二轮 390 截图：主操作从两行变一行，标题起点从约 198px 移至 146px |

## 4. 性能测量：真实 SQLite 和 Chromium

执行 `scripts/refinement_notebook_browser.py`，新建临时数据库，真实浏览器完成创建空间/登录后，生成 1000 / 5000 条原创合成笔记。Node **22.23.5**、pnpm **10.11.0**、项目锁文件安装环境；Chromium **158.0.8127.0**。

这是 Vite 开发服务器、预热浏览器、同一环境的观测值，用于判断 DOM 规模。`navigation_visible_ms` 为导航开始至可见文档及两次动画帧，`filter_visible_ms` 为输入唯一查询至单行可见及两次动画帧。不是生产 LCP/INP，不外推到用户设备；“修改前”指本轮分页改动前的独立工作副本，不是假称固定旧审查 SHA 的同环境基准。

| 条数 | 视口 | 全量行数 / DOM | 分页行数 / DOM | 导航可见前 → 后（ms） | 筛选前 → 后（ms） |
| --- | --- | --- | --- | --- | --- |
| 1000 | 1440×900 | 1000 / 11234 | 50 / 788 | 1309.01 → 1171.98 | 179.39 → 83.39 |
| 1000 | 390×844 | 1000 / 11234 | 50 / 788 | 1078.17 → 1004.15 | 138.46 → 73.53 |
| 5000 | 1440×900 | 5000 / 55234 | 50 / 788 | 3336.11 → 1020.21 | 464.46 → 88.16 |
| 5000 | 390×844 | 5000 / 55234 | 50 / 788 | 3106.03 → 957.93 | 480.65 → 87.26 |

后端独立探针中，树接口包含认证共 5 条 SQL；1000 条约 154241 字节 / 52.5ms，5000 条约 774241 字节 / 146.5ms，正文不包含其中。结合前端测量，当前主要收益来自控制渲染数量，而不是提前替换后端接口。详细后端口径见 `PRODUCT_REFINEMENT_BACKEND.md`。

## 5. 实际浏览器操作与两轮复审

可重现脚本：`scripts/refinement_navigation_browser.py`。每次均使用新的临时 SQLite、独立上传目录、随机密码、实际浏览器创建空间。API 仅准备明确标注的合成内容；以下业务操作由 Playwright 驱动真实 UI，随后用后端读取交叉验证持久化。未输出 Cookie、密码、真实文件或数据库。

### 五条专项流程

1. **题目**：第 2 页过滤集合 → 侧详情展开私人字段 → 全屏展开同字段 → 更多 → 编辑 → 刷新 → 页面内返回 → 浏览器后退 → 新标签页打开编辑链接。验证搜索、分类、页码、排序与选中项。
2. **笔记**：特定文件夹 + Alpha 搜索 + 标题排序 + 第 2 页 → 编辑 → 刷新返回 → 新标签页 → 清除过滤回到手动顺序 → 键盘展开更多并跨页上移。真实数据库核对位置和完整条数。
3. **面试回顾**：正常导航 → 新建 → 填标题、实际问题、实际回答、薄弱点 → 搜索关联既有题目 → 保存刷新 → 加入今日复习。检查原记录仍私有、关联 ID 指向原题。
4. **项目图片与发布**：文件输入上传封面 → 从附件选择图库图 → 关闭弹窗焦点回到入口 → 保存刷新 → 新匿名上下文下载 404 → 编辑含图 Markdown → 检查并发布 → 未授权时发布按钮禁用 → 勾选该文件 → 授权 → 确认发布 → 匿名页面图片解码成功且下载 200。完整权限边界由后端专项继续覆盖。
5. **公开集合**：匿名博客搜索第 2 页与项目搜索 → 详情 → 刷新 → 返回 → 新窗口复制详情 → 标签索引进入文章并返回 → 长列表第 9 篇进入详情后返回，实际恢复 1704px 滚动位置。

### 迭代结果

| 轮次 | 实际结果 | 发现与处理 |
| --- | --- | --- |
| 第一轮 | 题目/笔记/面试 3 流程通过；图片流程在最后封面显示断言失败；公开流程旧选择器失败。66 张截图，其中 6 张公开项目截图等待旧选择器失败，保留记录 | 确认 `extra.cover` 原来未被公开项目阅读器消费，补安全展示；旧 `.article-back` / `.article-heading` 选择器改为真实结构，不记为产品 Bug；手机题目工具栏、图片选中态、项目媒体布局继续调整 |
| 第二轮 | 5/5 专项流程通过；66/66 截图采集完成，记录未发现横向溢出 | 实际打开关键截图后发现题目侧详情个别图仍处于延迟 Markdown 骨架，不能把该图当完整内容验收，追加加载完成后定向拍摄 |
| 媒体定向复核 | 5/5 专项流程通过；18/18 截图，包含 1440/768/390 深浅主题；0 页面异常、0 横向溢出 | 媒体区移入主内容后实际复核，桌面不再只用狭窄右列、手机不再挤半列；匿名发布与封面继续通过；新增真实滚动恢复断言通过 |
| 阅读定向复核 | 5/5 操作通过、12/12 截图完成；单独等待 `.loading-content` 消失，再采集全屏与侧详情的三尺寸深浅主题 | 已实际打开手机侧详情，题干/代码/公式加载完整。原骨架截图保留用于解释等待条件修正 |
| 快速筛选严格复核 | `navigation-race-regression` 5/6 通过，快速筛选请求集合断言失败；加稳定查询条件后 `navigation-race-fixed` 6/6 通过、12/12 截图完成 | 前者 URL 已正确但旧 debounce 查询发出中间第 2 页请求；后者仅 1 条第 2 页请求，含 `q=Alpha/status=draft/sort=title`，总数 55、该页 25 条 |
| 最终个人答案定向验收 | `navigation-final-targeted` 2/2 选定流程通过、其余 5 条明确跳过；exit 0、0 页面异常，三张截图完整写入 | 固定产品 SHA `7dcb681`，快速筛选精确请求通过；1440/390 均切换“我的答案”→撰写→保存→刷新→保存感悟→再次刷新，答案库/感悟保持单例与持久化 |

第一轮旧脚本没有以退出码表达软断言失败，因此必须读取 `results.json`，不能以其 exit 0 声称通过。当前脚本遇到流程、截图或页面异常会返回非零退出码。

### 独立审查追加的真实缺陷

中央原始 E2E 暴露了两个不能通过放宽定位解决的问题。其一，`useSearchParams` 的 setter 不是可累积的 React state queue，连续填写搜索、选择发布状态、选择排序可能共同读取旧 URL；新增单测在修复前明确失败（`q=null`），修复后同一事件内连续三次更新及浏览器后退再筛选均通过。真实浏览器进一步检出未稳定的 debounce 词触发中间请求，增加 query `enabled` 条件后精确请求断言通过。

其二，本轮抽取的 `QuestionReader` 曾给兄弟 `AnswerLibrary` 和 `KnowledgeLinks` 使用相同的数字 key，导致 React 在内容重新验证时产生重复答案区。已改为不同前缀；新增 12 次重新验证/切题单测，断言答案库、来源、引用区始终各一个，并检查无重复 key 警告。实际浏览器同时严格检查侧栏返回后的唯一答案库/来源，不采用 `.first()` 规避。该缺陷属于本轮集成中发现并修复的问题，不计入旧报告 31 项原始问题。

追加个人答案脚本第一次使用了过宽的 label 定位，匹配到 CodeMirror 容器与内部输入框；改为唯一 `role=textbox` 定位后真实写入、保存与刷新均通过，不修改原有业务断言。随后一次完整尝试的 7 条 UI 操作全部完成，但截图阶段因工作盘 `ENOSPC` 返回 exit 1，结果文件未成功保存，不能记为完整成功。保留该执行输出，并在空间恢复后于上述固定提交只重跑个人答案/快速筛选，2 条通过、5 条明确跳过。最终定向结果不覆盖先前完整两轮与中央生产 E2E。

实际视觉复审重点：完整标题与代码/公式、桌面搜索排序同排、手机操作触摸高度、分页目录密度、项目选图弹窗、媒体区域空间使用、面试关联与复习入口、公开博客/项目不同布局、深色主题。两个主要轮次使用 **1440×900、768×1024、390×844** 的深浅模式。其余四种尺寸由中央完整矩阵记录。

## 6. 定向质量门与复现命令

在正确 Node/pnpm 环境执行：

```bash
pnpm --dir frontend exec vitest run \
  src/test/refinement-navigation.test.tsx \
  src/test/refinement-pickers.test.tsx \
  src/test/refinement-reader.test.tsx \
  src/test/markdown-excerpt.test.ts \
  src/test/collection-query.test.ts \
  src/test/public.test.tsx
```

实际结果：**6 文件、18 测试通过**。包括非法返回地址与嵌套剥除、快速连续筛选、浏览器后退后更新、复制链接、笔记第 2 页跨页上移提交完整 101 条 ID、全库搜索、公开来源返回、选图不改变公开权限、已有题目关联不复制内容及阅读器唯一实例。组件单测使用 API 替身，只验证组件边界，不能替代前述真实服务操作。

相关改动源文件 ESLint **exit 0**；本专项最后执行的集成 TypeScript **exit 0**。两个新增 Python 脚本 Ruff format/check **通过**。全部 Vitest、生产构建与完整 E2E 由中央质量门在最终提交重新执行，本专项不以定向结果覆盖整个套件。

```bash
# Python 运行时需要 Playwright，项目 .venv 提供后端依赖；Node 必须与 .nvmrc 一致。
python3 scripts/refinement_notebook_browser.py --output /tmp/margin-notebook-evidence
python3 scripts/refinement_navigation_browser.py --output /tmp/margin-navigation-evidence
# 使用已构建 frontend/dist 时可加 --production；本专项记录使用开发服务。
# 修复后的局部追检可用 --only project-editor,project-media-picker,public-project
# 仅重跑关键业务并显式记录其他跳过：
python3 scripts/refinement_navigation_browser.py \
  --output /tmp/margin-navigation-targeted \
  --flows rapid-filter-merging,personal-answer-single-instance --only none
```

## 7. 源码位置与外部依据

| 文件 | 职责 |
| --- | --- |
| `frontend/src/lib/workspaceNavigation.ts`、`components/Layout.tsx`、`lib/types.ts` | 正常面试入口、导航分组、品牌可访问名称、私有命名 |
| `frontend/src/lib/collectionRoute.ts` | URL 校验、返回协议、滚动恢复 |
| `frontend/src/pages/Notebooks.tsx` | 目录/搜索/排序/分页 URL、键盘移动、创建和返回 |
| `frontend/src/components/QuestionReader.tsx`、`pages/Question.tsx` | 共用私有题目字段及全屏操作 |
| `frontend/src/pages/Public.tsx`、`pages/ArticleIndex.tsx`、`lib/markdownExcerpt.ts` | 公开集合状态、返回、索引来源与 Markdown 摘要 |
| `frontend/src/components/ProjectMediaPicker.tsx`、`ContentReading.tsx` | 上传/选图/排序/预览，公开封面和图库去重 |
| `frontend/src/components/RelatedQuestionPicker.tsx` | 搜索与关联已有题库 |
| `frontend/src/pages/Content.tsx`、`lib/useContentDraft.ts` | 集成阅读器、选择器与编辑保存返回（主集成工作流负责） |
| `frontend/src/styles.css`、`components/ui/index.tsx` | 响应式、触摸区域、弹窗焦点等共享视觉实现（设计工作流负责） |

实际阅读 Anki 固定提交 `c0067b0c30fc456964a376629e58b6df3c840cf2` 的 [browser.py](https://github.com/ankitects/anki/blob/c0067b0c30fc456964a376629e58b6df3c840cf2/qt/aqt/browser/browser.py)、[layout.py](https://github.com/ankitects/anki/blob/c0067b0c30fc456964a376629e58b6df3c840cf2/qt/aqt/browser/layout.py) 与 [LICENSE](https://github.com/ankitects/anki/blob/c0067b0c30fc456964a376629e58b6df3c840cf2/LICENSE)。`setupSearch/search_for/reopen/ensure_editor_saved` 区分搜索历史、已提交查询、选择内容与编辑保存；布局文件区分自动/横向/纵向阅读布局。

采用的原则是“集合状态与编辑阅读分离，切换展示不丢原来的工作位置”，在 Margin 中独立实现为 URL 状态与共用阅读器。未复制 Anki 代码、样式或资源；Anki 为 AGPL-3.0-or-later 并有部分其他许可证文件，不能把参考设计理解为可无条件复制。其他项目的真实源码研究见 `docs/research/MARGIN_PRODUCT_REFINEMENT_RESEARCH.md`。

## 8. 明确未覆盖或保留的边界

- 本专项未测试 Firefox、Safari 或真实 iOS/Android 浏览器；使用 Chromium 的相应 CSS 视口。
- 本专项没有执行真实外部 AI/OCR；没有将图片选择与文件上传等同于 OCR 识别成功。
- FSRS 在此只验证 UI 将现有题加入今日队列，完整作答、评分和长期调度由中央 E2E/后端专项覆盖。
- 树 API 仍返回所有目录/文档元数据；50 行限制解决本次实测 DOM 问题，没有宣称支持无限笔记或 5000 级目录层级。
- 默认图片选择器支持 PNG/JPEG/WebP。老外部地址兼容保存但不会自动对外请求；原始 OCR 文件不会通过选图器自动公开。
- 当前 `Content.tsx` 仍较大。提取了实际重复/独立职责组件，没有把全面重写作为完成标准。
