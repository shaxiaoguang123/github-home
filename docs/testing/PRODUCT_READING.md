# 内容阅读与笔记验收

2026-12-02，基线 `49c91c4`。复核了《Margin · 页间：完整研究报告》第 6、10 节，以及交付包的编辑器往返实验。旧实验指出 CRLF 换行会在编辑后归一化，也建议保留 CodeMirror、延迟长文预览和建立选区变更集。本次在当前实现中重新打开了这些路径。

## 实际交互

| 内容 | 阅读路径 |
| --- | --- |
| 项目 | 左栏展示已有项目状态、技术栈和外链，右栏保留用于架构、成果的 Markdown 正文及本地截图。私有工作台从当前项目直接打开技术档案和证据。 |
| 博客 | 约 73ch 正文、阅读进度、来自 Markdown 树的大纲和阅读导航。 |
| 技术笔记 | 题录列表的阅读按钮打开专注阅读，支持短屏目录、代码、公式、表格、Mermaid、版本比较、独立的双向引用和编辑入口。 |
| 面试 | 私有原始记录分别呈现实际提问、回答、追问、未答、反馈、薄弱点与改进计划。公开复盘来自另行撰写的经验摘要。 |
| 算法 | 先看题干、边界，再逐个展开解法查看源码、缩进与时间/空间复杂度。填写原题链接即可去原站练习。 |
| 研究 | 已归档笔记可返回原始研究的来源、证据和执行记录。报告原文首个一级标题与页面标题相同时保留锚点，阅读页仅显示一次。 |

笔记选区助手仅发送用户选中并核对的原文。后端核对模型配置指纹、笔记版本、原文和 Unicode 偏移；工作队列沿用既有 Prompt 快照、运行记录、取消与恢复。最近八条建议可在笔记重新打开。接受后以一次 CodeMirror 事务应用在编辑器，旧版本、未保存状态均阻止应用。单任务最多两次模型请求和 32,768 tokens。权限、公开范围和 FSRS 不随 AI 建议改变。

历史恢复接受可选 `expected_version`，旧客户端继续使用原接口。界面对用户可恢复的字段按去掉共同首尾行后的区间对照，保留缩进，每个差异面板最多展示 4,000 字符；恢复始终使用完整快照。公开算法仅列出解法合同中的六个文本字段，原始私有扩展信息仍然保留。

大纲随当前笔记、反链提供跳转上下文，设计参考了 Obsidian 的已链接提及与活动笔记大纲。选区工具参考了 Notion 的局部编辑入口，数据层继续保存 Markdown 原文。[Obsidian Outline](https://obsidian.md/help/plugins/outline) · [Obsidian Backlinks](https://obsidian.md/help/plugins/backlinks) · [Notion 编辑器](https://www.notion.com/help/writing-and-editing-basics)

## 本地实测

使用 conda `test` 和锁定的 uv 环境。独立 FastAPI 绑定回环，数据库位于本地忽略目录，Playwright 访问同源生产构建。所有截图和模型验收文本均来自本轮编写的演示资料。

| 工作项 | 命令 / 结果 |
| --- | --- |
| 后端业务与权限 | `uv run pytest backend/tests/test_product_reading.py backend/tests/test_next_knowledge.py backend/tests/test_next_integrity.py -q`，20 passed。包括正文 version 与模型哈希失配、授权后仅传选区、私有嵌套字段及旧窗口恢复。此处的模型调用使用边界替身。 |
| 前端 | `pnpm --dir frontend typecheck` 通过。阅读、Markdown 和版本组件 ESLint 通过。四个相关 Vitest 文件共 6 passed。Vite 生产构建通过。 |
| 路径及长文 | `MARGIN_READING_MATRIX=1 pnpm --dir frontend exec playwright test product_reading.spec.ts` 在隔离真实服务上 3 passed。基础用例实际走了六种详情、公开复盘、回到研究、查看差异、恢复及数据库读回。 |
| 视觉 | 1920×1080、1440×900、1366×768、768×1024、390×844 各两种主题，六个阅读状态共 60 张首屏。逐组打开查看，保存在 `tmp/product-reading/acceptance/content-reading/`；修复后的原图及逐组图另存于 `tmp/product-reading/final/`。 |
| 原文往返 | 混合 CRLF/LF 的 50,187 与 200,103 字符笔记，编辑插入一个可辨认的字符并保存，数据库读回移除该字符后与原文严格相等。单元测试还覆盖 CR 与单次多处替换。 |
| 长文速度 | 每档一次，50,187 / 200,103 字符分别为进入到正文就绪 1,734 / 1,132 ms，真实输入到 DOM 断言 54 / 37 ms，手动打开包含表格、KaTeX、Mermaid 的预览到验证 650 / 577 ms。单机辅助观测，未计算分位数。 |

另行运行既有长文分栏回归以及两个长文样本，3 passed。保留默认左右分栏，在长文初次加载和输入后延迟预览，原始报告在 `tmp/product-reading/long-final/`。

首轮截图发现平板与手机的项目页在 Markdown 模块就绪前便已截屏，现在等待真实正文。390 像素宽的历史操作曾被旧媒体查询隐藏，修复后实际打开历史、比较并恢复成功。归档研究的重复一级标题已移除，同时保留旧片段链接。平板及手机改用位于正文前的目录，桌面保持侧栏。大屏下短文仍保留阅读边距。

## 真实模型

显式设置 `MARGIN_READING_LIVE_API2=1` 后使用 `product_reading_live.spec.ts`。测试创建独立笔记，只发送原创演示选区，服务固定为 `local-api2`、模型为 `gpt-6-luna`。分别核对改写、知识要点、重载后的结果以及接受前后 SQLite 中的正文。测试报告和原始运行记录仅保存在本地。

最终 CRLF 样本的浏览器验收 1 passed。Prompt v1，改写 1 次调用、383 tokens、7,818 ms；提要 1 次调用、378 tokens、6,872 ms。两条输出均保留“17 天”和“未测量查询延迟”，接受后保留相邻段落及原来的 CRLF。此前一次浏览器读到了重新构建前的旧资源，暴露了整行改写后下一段接在同一行的问题。已加上行边界测试，等待完整构建后用全新页面核验。最终报告位于 `tmp/product-reading/api2-verified/playwright-results.json`。

这次验收覆盖选区版本、结构约束、来源范围和用户接受路径。两个原创短例不构成通用改写准确率；长文整篇 AI 改写也不在此接口的授权范围内。
