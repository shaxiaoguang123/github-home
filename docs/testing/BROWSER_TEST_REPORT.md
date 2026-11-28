# 真实浏览器验收报告

日期：2026-11-28（Asia/Shanghai）。浏览器实际连接 Uvicorn/FastAPI、SQLite、附件与OCR进程，核心业务请求不使用mock。API调用分为合成fixture准备、独立数据读回及早期辅助流程；下表明确区分，未把所有API写入都称作UI点击。

## 1. 已取得的完整运行结果

| 运行 | 实际结果 | 范围与来源 |
| --- | --- | --- |
| 最新远端CI6完整视觉/交互/无障碍 | **13 passed，0 failed，0 skipped；9.5min** | [同次Actions46156370828](https://github.com/shaxiaoguang123/github-home/actions/runs/46156370828)，job141013808018；两个job均success |
| 最新远端CI6完整功能 | **23 passed，0 failed，0 skipped；2.5min** | [Actions46156370828](https://github.com/shaxiaoguang123/github-home/actions/runs/46156370828)，job141013808263；源码`1f74bf18ef298b8c05cfe30e930fbdbf8a7713b5` |
| 远端CI5完整功能 | **21 passed，0 failed，0 skipped；2.2min** | [Actions46154782994](https://github.com/shaxiaoguang123/github-home/actions/runs/46154782994)，job141008926257 |
| 远端CI5完整视觉/交互/无障碍 | **13 passed，0 failed，0 skipped；8.7min** | 同一运行，job141008926410 |
| 本地完整视觉/交互/无障碍 | **13 passed；9.3min** | [真实line reporter原始日志](visual-matrix-run.log)、[明确标注为派生的摘要](visual-matrix-run-summary.json) |
| 本地完整生产功能历史快照 | **20 passed；134.184908s** | 增加独立timer UI前的20条；不冒称为最新23条 |
| Mermaid/评分反馈加强复验 | **2 passed；15.9s** | 真SVG、行内回执、下一题中心命中及实际点击 |
| 计时UI/搜索键盘补证 | **2 passed；16.2s** | 1个新增timer UI＋1个原搜索加强，用例不可重复计数 |
| 快速交互专项 | **2 passed；16.0s** | 菜单、主题、弹窗、侧栏、低动态、拖动 |
| 真正方向键任务替代操作 | **1 passed；7.9s** | ArrowUp/ArrowDown与最终目的列可见后截图，替代仅selectOption的旧证据 |
| 窄屏分类最终定向复验 | **1 passed；9.666168s** | 390/768真实父子筛选、分页复位及算法/面试入口；[实际结果](responsive-results.json) |
| 图表与数字最终定向复验 | **1 passed；24.8s** | 普通/低动态、真实FSRS数字、日周月、详情及中途退出；[专项报告](INTERACTION_REVIEW_CHARTS.md) |

CI5对应源码 `b341ca26159abd1ca28566b789124e0d49d24fd7`，与本地`1d4d981a67842ab1967b5807815a06c1054af708`的Git文件树逐项比对一致。其完整不同用例总数为 **34（21＋13）**。随后真实逐图审查又发现窄屏分类入口缺失，已修复并增加responsive回归；图表动态另补一个用例。最新CI6已经在源码`1f74bf18ef298b8c05cfe30e930fbdbf8a7713b5`上完整通过 **36（23功能＋13视觉）**。功能组2.5min，视觉组9.5min，均0失败/跳过。后端68项及组件47项在两个job独立重跑均通过，重复运行不相加。[取得的运行/job结果](ci6-results.json)。该源码与本地`dd51ba0e04e2c5f8e85069dab1d34cbbe14e8452`文件树逐项比对一致；最终提交仅追加报告/证据，不修改应用、依赖锁、测试或工作流。

## 2. 实际环境

- 本地Linux、Python3.12.14、Node24.22.3；生产dist由Vite构建，FastAPI同源服务页面/API，独立测试SQLite。
- 本地最终浏览器来自Playwright1.65.1官方包，二进制实际输出 **Google Chrome for Testing159.0.8154.6**；不是仅依据User-Agent推断版本。
- CI为Ubuntu、Python3.12、Node22、pnpm10.11.0，运行官方Playwright Chromium安装和Noto CJK字体安装。两个job独立迁移和启动真实服务。
- 每个Playwright worker为1，retries=0。未用自动重试隐藏偶发失败；修复后另一次运行与原失败分别保留。
- 测试账户随机产生密码，不存在产品默认口令；测试数据是标为“演示/原创验收”的合成内容。真实用户材料、凭证、数据库、完整Trace及视频不进入源码仓库。

早期系统Chromium包装脚本缺少实际二进制，直接官方下载受403限制；先使用已存在的Chromium158完成部分真实流程，后来取得并核对官方159。早期与最终证据分别标注，详见 [环境记录](LOCAL_BROWSER_ENVIRONMENT.md)，不将临时浏览器启动成功等同于完整E2E成功。

## 3. 功能用例与真实UI覆盖

| 场景/文件 | 实际验收内容 | 证据粒度 |
| --- | --- | --- |
| A，workspace | 首次初始化/登录、刷新会话、退出后的服务端拒绝和保护路由 | 历史用例的退出由API调用；[独立退出UI补证](AUTH_UI_REVIEW.md)已真实点击退出，验证当前及旧会话401、保护路由、重新登录，9项断言通过3.232s；不增加CI用例数 |
| B，workspace | 创建Markdown、预览表格/代码/公式/真实Mermaid SVG、保存/刷新、历史恢复、导出 | 真实编辑/保存/恢复UI；内容和原始导出另有API读取核对 |
| C，workspace | 新增分类、题目持久化、搜索和批量分类 | 早期扩展字段有API补填；下条C UI补足字段操作 |
| C UI，core_ui | 标准答案/口述/原理/追问/代码/私人字段标签、自然逐键输入C++, RAII、保存刷新、搜索、批量移动 | 真实控件操作与持久化读回 |
| D，workspace | 原生PDF上传、原文校对、元数据、拆分预览、确认、重复安全 | 真实文件/页面；服务端进行解析，不置换识别输出 |
| D2 @ocr，workspace | 真实图片/扫描PDF、取消、重试、指定页结果、损坏文件和手工恢复 | 实际OCR子进程，实际UI取消/重试/校对 |
| E，workspace | 主动回忆、恢复会话和FSRS读取 | 早期评分含API辅助；不能单独替代完整练习UI |
| E UI，core_ui | 按分类随机两题、个人回答自动保存、显示/隐藏、真实评分、暂停刷新恢复、完成、错题与统计 | 实际UI，读回独立确认调度；新回执不遮挡下一题 |
| F，workspace | 计划/任务关联、完成、日历 | 早期含API准备；F2补真正创建 |
| F2，advanced | UI建立长期/短期目标和关联任务、完成后检查进度与日历 | 真实表单及控件 |
| G，workspace | 算法多解字段持久化、编辑和导出 | 早期含API扩展字段 |
| G2，advanced | UI编写两种算法解法/复杂度、搜索修改、真实Markdown下载并读取 | 真实表单/下载事件/文件内容 |
| H，workspace | 面试转换保持原件私有并保留关联 | 服务端关系/隐私读回 |
| H2，advanced | UI记录结构化面试、转题目/任务、打开真实任务/复习链接 | 真实控件操作、实际导航 |
| I，workspace | 独立匿名context、内容和原始附件分离、公开模块开关 | 实际UI设置与未登录浏览器/API，拒绝401/403/404按契约检查 |
| J，workspace | 配置保存与匿名外观读取 | 较早设置含API辅助 |
| J UI，core_ui | 头像、站名、主题/强调色、导航、首页模块在匿名访客实际显示 | 真上传/表单和独立匿名页面 |
| search，workspace | 中文单/双字、英文、C++、标签/正文；Ctrl+K输入、ArrowDown、Enter | 查询参数另有API断言；结果选择和准确导航为真实键盘UI |
| timer，workspace | 暂停/恢复持久化和真实统计 | 较早暂停/恢复用API，不冒称按钮验收 |
| timer UI，usability | 真实跳秒、暂停、继续、暂停刷新、运行刷新、结束、实际CSV下载 | UI变更，API仅读回；不推进虚拟时钟 |
| K，workspace | 备份下载、上传完整性校验、明确恢复、真实数据库/附件恢复、重新登录 | 实际UI与下载文件/数据/会话验证 |
| responsive，新增 | 390/768可达分类下拉、父/子分类真实筛选、30条分页、第二页切分类回第一页、恢复全部 | 本地1/1、9.666168s，CI6功能组通过；合成33条记录按ID清理 |
| chart_motion，新增 | 正常/低动态图表与真实数字变化、日周月、详情、快速切换、中途退出 | 本地1/1、24.8s，CI6功能组通过；27张实际查看的原始图像及观测见专项 |

用例源文件：[workspace](../../frontend/e2e/workspace.spec.ts)、[core_ui](../../frontend/e2e/core_ui.spec.ts)、[advanced](../../frontend/e2e/advanced.spec.ts)、[usability](../../frontend/e2e/usability.spec.ts)、[responsive](../../frontend/e2e/responsive.spec.ts)、[chart_motion](../../frontend/e2e/chart_motion.spec.ts)。

## 4. 视觉、低动态与可访问性

[visual.spec.ts](../../frontend/e2e/visual.spec.ts)含10个尺寸/主题矩阵用例、2个交互用例和1个axe用例。每个矩阵依次进入26个页面/状态：公开首页、项目列表/详情、博客列表/详情、Markdown编辑器、工作台、知识库、主动回忆/展开答案、复习、OCR上传/校对/预览、算法、面试、长/短计划、任务、日历、统计、管理、权限、文件、登录、全局搜索。

| 视口 | 浅色 | 深色 | 原始矩阵 |
| --- | ---: | ---: | --- |
| 390×844 | 26 | 26 | [light](screenshots/matrix-390-light.json) / [dark](screenshots/matrix-390-dark.json) |
| 768×1024 | 26 | 26 | [light](screenshots/matrix-768-light.json) / [dark](screenshots/matrix-768-dark.json) |
| 1366×768 | 26 | 26 | [light](screenshots/matrix-1366-light.json) / [dark](screenshots/matrix-1366-dark.json) |
| 1440×900 | 26 | 26 | [light](screenshots/matrix-1440-light.json) / [dark](screenshots/matrix-1440-dark.json) |
| 1920×1080 | 26 | 26 | [light](screenshots/matrix-1920-light.json) / [dark](screenshots/matrix-1920-dark.json) |

260个原始观测的整页横向溢出均0，pageErrors均空。人工审查不以该自动值代替设计判断；曾在无溢出的页面发现缺失入口。最终修复重拍会保留原始指标并明确更新批次。[逐图视觉总报告](VISUAL_REVIEW.md)、[动效与产品逻辑报告](INTERACTION_REVIEW.md)。

axe用例实际检查6个核心路由的critical/serious违规；最终原始结果见 [accessibility-results.json](accessibility-results.json)。这不是完整WCAG认证，也不代替实际中文阅读、全部主题状态或真实辅助技术用户测试。

## 5. 失败与修复保留原则

前几轮密码标签、Ruff、实际移动布局、侧栏拦截、OCR busy竞态和若干测试时序失败均保留在 [CI_HISTORY.md](CI_HISTORY.md)。未删除失败场景、未静默skip、未使用无条件pass或重试覆盖失败。

最新人工审查发现的小屏分类入口缺失为真正产品问题，修复后需实际筛选及重拍；任务最后截图过早、旧Mermaid只检查外层容器属于证据不足，已加强断言并实际复跑。两类问题分别说明，不能把所有失败都归咎测试，也不能把取样时序一律归咎应用故障。

## 6. 可复现方式

```bash
pnpm --dir frontend exec playwright install --with-deps chromium
pnpm --dir frontend build
# 默认配置会创建隔离测试目录、迁移并启动真实生产服务
pnpm --dir frontend exec playwright test
# 分组复核
pnpm --dir frontend exec playwright test e2e/workspace.spec.ts e2e/core_ui.spec.ts e2e/advanced.spec.ts e2e/usability.spec.ts e2e/responsive.spec.ts e2e/chart_motion.spec.ts
pnpm --dir frontend exec playwright test e2e/visual.spec.ts
```

默认隔离目录为`data/e2e-service`，凭证为被忽略的`data/e2e/credentials.json`；运行器只允许清理自身硬编码的测试目录且拒绝符号链接。也可设置E2E_BASE_URL连接单独启动的真实测试服务，但不要对个人正式数据运行会备份/恢复和修改内容的验收套件。

浏览器Trace和视频由Playwright及Actions保留为测试产物，GitHub artifact保留14天；原始trace可能含测试会话头，不放入源码仓库。Git保存测试代码、文字/JSON报告及逐文件校验清单；已审查的354张合成原始图像通过交付附件`margin-visual-evidence.zip`提供，解压到仓库根目录恢复`docs/testing/...`路径。附件范围和SHA见 [视觉总报告](VISUAL_REVIEW.md)，没有声称图片本身已推入Git。
