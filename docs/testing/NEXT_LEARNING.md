# 学习、阅读与统计验收

本轮针对 2026-12-01 研究包，在独立的数据库和本地浏览器实例中复核。所有新建的文章、答案与复习记录均为合成样例。

## 行为与覆盖

| 研究项 | 实际变更与回归依据 |
| --- | --- |
| B11 / FE13 | 复习按钮按一次就固定卡片、评分、答案、时长和请求 ID。服务端已提交而浏览器断线时，重试会返回同一条记录。复用 ID 提交不同内容返回 409。Playwright 在真实服务提交之后丢弃首次响应，随后重新查询复习历史。 |
| B01 / B07 | 复习队列与统计共用可复习条件。归档卡片退出待复习，历史次数继续显示。逾期按设置时区的本地日界计算。设置名称改为“每批待复习数量”，对应目前的分批拉取行为。算法复习展示原题登记的解法。 |
| B02 / B12 / B13 / FE17 | 学习时长按 UTC 经过时间切分到本地日，覆盖跨午夜、开始在查询范围以外以及夏令时回拨中的恢复段。任务分页批量聚合专注时长和计划标题，SQL 回归检查请求数量。日历按当前六周范围翻页取全任务，再取同范围的学习时长和复盘。 |
| FE04 / FE16 | 目录和正文使用经过清洗的同一套标题节点，支持重复标题、行内链接、Setext 标题及标点，代码块不会产生伪目录。直接带片段链接可在异步文章载入后定位。公开详情根据公开接口字段设置文档标题、描述、规范地址；测量覆盖执行 JavaScript 的浏览器。 |
| FE12 | 切换编辑器全屏时使用原生 dialog 保留原 CodeMirror 实例、焦点与撤销记录。小屏工作区菜单限制焦点并在关闭后还给入口。标签组支持方向键和 Home/End，标签与当前面板有可检验的关联。 |
| FE11 / FE14 / FE17 | 同一图表在筛选与系统主题变动后复用画布。长文输入直接更新源文，预览按输入停顿刷新并给出更新状态。系统明暗变化传递给编辑器、图表与 Mermaid 配置。 |
| FE18 | 当前起点已包含 e313b05 的深入徽章颜色修正。本轮按 CSS 实值计算 WCAG 相对亮度，浅色为 5.026:1，深色为 6.330:1。 |

## 实测记录

- 后端先运行新增的四个回归用例，四个均复现原缺陷。改动后运行 `uv run --locked pytest -q backend/tests/test_next_learning.py backend/tests/test_workspace.py backend/tests/test_timezones.py`，43 项通过。
- Node 24.21.0 运行 `pnpm --dir frontend typecheck`、`pnpm --dir frontend lint`、`pnpm --dir frontend test` 和 `pnpm --dir frontend build`。类型检查、lint 与生产构建成功，Vitest 通过 10 个文件的 50 项用例。
- 生产前端与 FastAPI 同源，独立 SQLite，Chromium 逐项运行 `pnpm --dir frontend exec playwright test e2e/next_learning.spec.ts --project=chromium --workers=1`。6 项通过，18.8 秒。包含桌面 1440px 浅色、小屏 390px 深色、键盘焦点、主题变化、断线评分、长文最终预览与算法解法。截图检查了公开正文、目录、代码块和两种布局下的全屏编辑。
- 视觉与定量证据位于本机忽略目录 `tmp/learning-check/`。浏览器回归成功记录为 `browser-frozen2.log`。使用运行中开发服务器的第一次扩展测量曾受文件热更新干扰，另一次复用了受锁的数据目录；最终改用复制的生产前端和单独的数据目录测量。

## 长文输入测量

同一台机器、Chromium、1440×900、减少动画、相同合成 Markdown、相同 Vite 开发模式。基线为 `3a25252`。编辑器与预览完成首次渲染后输入 5 次，取每次真实 keydown 至第二次 requestAnimationFrame 的耗时。这个值描述键入后的帧延迟；预览的最终一致性另有浏览器断言。

| 文本长度 | 基线中位数 | 修改后中位数 |
| --- | ---: | ---: |
| 50,000 字符 | 554.1 ms | 39.4 ms |
| 200,000 字符 | 2,179.2 ms | 38.1 ms |

原始样本位于 `tmp/learning-check/long-before.json` 和 `long-after.json`。该测量没有覆盖系统输入法、屏幕阅读器实机、WebKit 或跨平台性能。交互实现参考了 [WAI-ARIA Tabs Pattern](https://www.w3.org/WAI/ARIA/apg/patterns/tabs/) 与 [Radix Dialog](https://www.radix-ui.com/primitives/docs/components/dialog)。

## 刷新恢复与并发评分补验

初次修复可以在同页重试，整页刷新后仍会丢失未确认的回答。随后将一次评分意图写入现有登录域标签页恢复区，随登出或八小时到期清理。真实 Chromium 先让服务端提交评分，再丢弃响应、刷新页面、重新打开卡片并重试。旧版本收到空回答，修复后恢复同一回答、评分和请求 ID，FSRS 历史总数为 1。

独立 SQLite 回归对同一张全新卡片同时提交四次请求，包含两种不同的意图，旧版本触发首次建卡主键冲突。复习写入现先锁定对应的内容行，再读取请求 ID 和卡片状态。单次事务内完成 FSRS 调度和学习日志，内容的编辑时间及版本保持原值。最终两个不同意图各生成一条记录，另两次返回重复结果。

- 复习、时区和工作区关联后端回归共 44 项通过。Node 24.21.0 完成类型检查、lint、生产构建，以及 Vitest 11 个文件的 54 项。
- 再次构建同源生产前端与独立 SQLite，连续运行 `next_learning.spec.ts` 和 `next_knowledge.spec.ts`，10 项全部通过，46.7 秒。原始证据位于 `tmp/learning-check/review-race-before.log`、`review-reload-before.log`、`review-race-after.log` 和 `review-final-browser.log`。

## 图表动态效果全量门禁复核

`chart_motion.spec.ts` 的旧探针从点击之前就开始读取像素，仅按画布代次过滤。复用同一画布后，稳定的按日图和切换后的按周图都落在同一代次。独立生产构建复现了减少动态效果模式下得到两个哈希、旧断言只接受一个的失败。

验收现在记录真实点击发生的边界，分别识别稳定的按日图、稳定的按周图及中间帧。减少动态效果时，首次像素变化后每一帧都必须是已绘制的按周终态。常规模式必须出现至少两个独立于起点和终点的中间画面。快速日→周→月切换必须回到先前测得的月图，原画布和 ECharts 实例均须保留。

同一份 Vite 生产构建、独立端口 8293、真实 FastAPI 和 SQLite，Chromium 运行 `chart_motion.spec.ts --project=chromium --workers=1 --repeat-each=2`，2/2 通过，44.1 秒。两遍常规模式分别观测到 30 和 31 个中间像素状态；减少动态效果模式均为 0。两种模式的快速切换结果均与月图终态逐像素采样一致。构建入口 SHA-256 为 `08c09a7a6d4e5453d6332357dc9f6ae5d99bacaf012da1c9f68c9ec69ce6b15f`。两轮逐帧 JSON、截图和日志位于本机 `tmp/chart-check/`。
