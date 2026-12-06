# 执行状态

## 智能导入增量

扫描件的重复转录和已确认页码从题目排除，原文可在入库后查看。两册实测的题干范围分别为 16/16、24/24，来源答案分别为 16/16、9/9，正确自动入库分别为 16/16、0/24。第二册在隔离副本人工核对后确认 24 道，重复提交未新增题目。395 项后端、65 项前端单元、23 项浏览器回归通过，另核对 8 个真实回执画面。复杂扫描件自动入库率与手机真机仍待验收。[扫描件验证](docs/testing/IMPORT_ENGINE.md#扫描文字层修复和另一册对照)

题库导入能保留可定位原图，支持跨页图像答案、按页重识别和离线 Markdown 图片包。两份独立图文 PDF 题答范围 2/2 精确，均留待复核。首次独立扫描书页的答案精确 15/16、正确自动入库 5/16。最新后端共 385 项、前端单元 65 项和浏览器回归 24 项通过。[原图与扫描验证](docs/testing/IMPORT_ENGINE.md#公开-pdf-的题图答案图与导出)

可搜索的 PDF 页支持补识别嵌入截图，校对页可定位新增文字。新 api2 端口上的自编样本 3 道题精确自动入库，含 1 道跨页答案。372 项非 OCR、12 项真实 CPU OCR、65 项前端单元、21 项双浏览器回归和生产构建通过。[混合 PDF 验证](docs/testing/IMPORT_ENGINE.md#同页原生文字与截图)

拆题留审可从异常列表定位到对应分片。文件进度区分未归属原文与待校对题，局部重拆后按最新归属更新提示。[阶段与恢复验证](docs/testing/IMPORT_ENGINE.md#拆题分片留审和定位)

四份基础公开资料和新增中文问答、后置参考答案合计 301 道。155 道中文题四路复测的题干与答案均匹配，144 道正确自动入库，实测耗时从 609.64 秒降至 157.99 秒。32 道文末倒序答案在编号与题名配对后全部匹配并入库。不同资料与复测方式分别计量。 [独立导入验收](docs/testing/PUBLIC_FAQ_IMPORT.md)

本轮 372 项后端、11 项真实 CPU OCR、65 项前端单元及 19 项 Chromium 和 WebKit 导入回归通过。已验证折叠答案、文末统一答案、相似题检测、分段续跑、代码展示和原文定位。[程序回归](docs/testing/PUBLIC_FAQ_IMPORT.md#程序回归)

逐题核对新增题干或来源答案单独复查。c43343d 验证仅发送选中字段，跨字段修改被拦截，采用前保留原文和原稿。c43343d 的 342 项非 OCR、11 项真实 CPU OCR、65 项前端单元与 17 项双浏览器导入回归通过。

本轮增加超限与截断拦截、失败段缩小范围和已完成分片的关联重拆。真实 api2 的 Markdown 代码资料 2/2 题入库，强制输出上限时能识别截断。54e3fc9 通过 341 项非 OCR、11 项真实 CPU OCR、65 项前端单元、生产构建及 17 项 Chromium 和 WebKit 导入回归。桌面亮色和手机暗色的恢复画面已复核。

本地 V3 预览已启用可配置并发、阶段监控、暂停恢复、分块续传及 Markdown 审查，当前服务上限为 8。已支持独立副本重拆、单题重新分类、历史题目排版预览与断网进度保留。已增加逐题留审原因、PDF 数字表格裁图和逐批可选的图片复核。已增加模型响应保存失败时的暂停、退避与临时回执恢复。增加高清表格复核和题目来源文献定位。原生 PDF 例题支持核对框内范围、保留完整解答及用原问句作标题。后端 337 项、前端单元 65 项通过。固定副本浏览器功能全套 125 项通过，3 项联网用例另计。本轮新增同名与近似题对照，双浏览器相关回归 16 项通过。新端口的 3 项真实浏览器用例通过。上一版浏览器分套通过 124 项功能、13 项视觉与无障碍、3 项真实 api2 测试。见[实现范围和验证记录](docs/testing/IMPORT_ENGINE.md)。正式发布仍需独立标注、真机与剩余恢复路径验收。下方为此前版本记录。

## V3 本地开发版，尚未合并

导入中心增量已支持剪贴板文件和截图、上传摘要与分阶段进度。新版导入不设累计模型用量上限。增量浏览器回归 30 项通过，具体范围见 V3 验证记录。

2026-12-05 已实现学习工作台、独立笔记目录、三类答案、练习方案、自动整理、分类别名及博客快照。三份旧库副本通过迁移核对。后端 266 项、OCR 11 项、前端单元 65 项通过。浏览器功能和视觉分套共 127 项通过、3 项联网测试跳过。真实 api2 样本单独计量。

发布前仍需扩大人工标注评测，核对分类与重复题表现，完善批次控制和阶段重放，验证复杂 Markdown、手机真机与触控，并在正式切换前另做完整备份。个人原库尚未升级。

当前分支请看[产品与迁移说明](docs/iterations/MARGIN_V3.md)和[验证记录](docs/testing/MARGIN_V3.md)。下方历史记录不代表 V3 已通过发布验收。


## 主分支浏览器验收

已修复练习分类读屏名称、文件筛选空状态和文字拆分预览与智能复核的入口提示。[复现和复测记录](docs/testing/MAIN_BROWSER_AUDIT_2026-12-04.md#三项修复与复测)

## 题目边界与逐块校对

已补充多小问题干、编号例题复核、误收答案块撤销及评测逐题差异。[复测与限制](docs/testing/QUESTION_BOUNDARIES.md)。下一轮应优先使用其他书籍和扫描件，分开记录自动结果、人工改动及耗时。

## 合并后修复

PR #2 已合入 main。研究完成状态、资料重识别、题干与查重、提示词编辑、模型检测、个人建议及历史备份的修复见[验收记录](docs/testing/MAIN_REVIEW_FIXES.md)。下一步用独立扫描件衡量跨页答案完整率和真人校对时间。

## 模型服务

已将添加模型移至独立的模型服务页。新连接直接填写 Base URL、API Key 和模型 ID，已有服务可以添加更多模型或更换密钥。新建及已有模型均可选推理强度，选择按模型保存并固定在新任务的快照中。服务目录、文本检测、任务默认模型分别呈现。[设计取舍与验收](docs/testing/MODEL_CONNECTIONS.md)

## 三条学习主线重构

本轮基线、用户研究包、导航取舍、数据回滚与待决定事项见[产品工作台](docs/iterations/PRODUCT_WORKSPACE.md)。验收以[本次交付](docs/testing/PRODUCT_RELEASE.md)为准。a15f496 完成全站冻结回归，db6a80a 完成最后一处平板文案补验。真实资料的自动提取与人工确认指标分别列出。

## 研究报告驱动的本地迭代

本轮从 V2 提交 `3a25252` 开发。P0 编辑及发布、P1 执行与学习可靠性、P2 知识引用与受限研究均已落到生产入口。各项测试、仍待授权的质量评估、公开快照及保留期限见[本轮任务与决策](docs/iterations/RESEARCH_NEXT.md)。[本机完整门禁](docs/testing/NEXT_RELEASE.md)和[真实 api2 评测](docs/testing/NEXT_RESEARCH.md)分别记录产品回归与模型结果。下方日期和数值属于历史交付快照。

记录日期：2026-11-28。状态统一使用以下五种，结论只覆盖对应证据中的范围：

- **已实现且验证通过**：实现存在，列出的实际检查已执行并通过。
- **已实现但尚未完成验证**：实现或交付候选已存在，必要的最终验证尚未完成。
- **部分实现**：仅完成部分要求，未完成范围必须明确列出。
- **未实现**：当前没有提供该能力。
- **外部条件阻塞**：缺少对应外部条件，不能用其他环境的结果代替。

## 实现与已执行验证

| 范围 | 当前状态 | 实际证据与边界 |
|---|---|---|
| 原始需求与参考源码调研 | 已实现且验证通过 | [完整任务书](docs/REQUIREMENTS.zh-CN.md)、`docs/research/`中的源码路径、固定提交、许可证与设计取舍。 |
| 架构、数据与设计规范 | 已实现且验证通过 | [架构](ARCHITECTURE.md)、[视觉](DESIGN.md)、[动效](MOTION.md)、[API契约](docs/architecture/API_CONTRACT.md)及真实迁移/持久化回归。 |
| 公开网站、Markdown、题库、练习、计划与管理 | 已实现且验证通过 | [功能覆盖](docs/testing/FEATURE_COVERAGE.md)逐项关联实现和真实测试；[浏览器报告](docs/testing/BROWSER_TEST_REPORT.md)区分UI动作、fixture与API读回，不将所有API辅助都算作界面验收。 |
| 后端业务、权限、安全与UTC时间 | 已实现且验证通过 | **68项通过，0失败/跳过**，Ruff通过；含跨模块UTC持久化、备份恢复、FSRS与真实文件测试。[后端报告](docs/testing/BACKEND_TEST_REPORT.md) |
| 前端静态检查、组件与生产构建 | 已实现且验证通过 | TypeScript、ESLint、**47项组件测试**及生产构建通过；定向复跑属于既有用例，不重复计数。[前端报告](docs/testing/FRONTEND_TEST_REPORT.md) |
| PDF/图片/Markdown/TXT导入与CPU OCR | 已实现且验证通过 | 68项后端中含**9项实际CPU OCR**；真实浏览器执行原生/扫描材料上传、校对、拆分、确认、取消和重试。保留识别误差，未以固定文本代替模型输出。[OCR报告](docs/testing/OCR_ACCEPTANCE_REPORT.md) |
| CI5完整真实浏览器快照 | 已实现且验证通过 | **21功能＋13视觉/交互/无障碍＝34项通过**，对应CI5源码快照；两个job重复的后端/组件数不相加。[CI历史](docs/testing/CI_HISTORY.md) |
| 窄屏分类修复 | 已实现且验证通过 | 真实390/768视口父子分类筛选、30行分页、切分类第2页→第1页、恢复全部及另两个模块入口；**1/1通过，9.666秒**。[实际结果](docs/testing/responsive-results.json) |
| 图表及数字动效 | 已实现且验证通过 | 普通/减少动态效果、日周月、真实统计详情、快速切换和中途离开，**1/1通过，24.8秒**；27张实际画面已查看。数字为新值淡入，不是滚动计数，不宣称FPS。[图表报告](docs/testing/INTERACTION_REVIEW_CHARTS.md) |
| 菜单、主题、侧栏、弹窗、拖动与键盘操作 | 已实现且验证通过 | 真实输入与连续画面，计时暂停/恢复、搜索ArrowDown/Enter及任务ArrowUp/ArrowDown补证均记录于[交互审查](docs/testing/INTERACTION_REVIEW.md)。 |
| 五尺寸浅深主题视觉审查 | 已实现且验证通过 | **260张矩阵图逐图审查，42张受影响图重拍并复看**；已发现P0/P1均关闭，P2和首屏范围仍保留。[视觉总报告](docs/testing/VISUAL_REVIEW.md) |
| 1000题接口与浏览器性能 | 已实现且验证通过 | 1000题、80笔记、120次真实FSRS；ASGI与实际Uvicorn/Chrome159分别测量，原始样本保留。浏览器五类操作各5次，不外推为用户设备耗时。[接口报告](docs/testing/PERFORMANCE_REPORT.md)、[浏览器报告](docs/testing/BROWSER_PERFORMANCE_REPORT.md) |
| Linux部署与维护 | 已实现且验证通过 | 实际迁移、构建、生产同源服务、健康接口及维护CLI通过；默认仅监听loopback。没有把Linux执行等同于跨平台实机验收。 |
| 原创图片证据归档 | 已实现且验证通过 | `margin-visual-evidence.zip`：**354张、27,107,487字节**；路径/哈希见[图片清单](docs/testing/visual-evidence-manifest.json)。Git保留源码与文字/JSON报告，图片独立附件交付。 |

## 最终门禁与明确边界

| 范围 | 当前状态 | 下一步或未完成范围 |
|---|---|---|
| 最新36项完整远端门禁 | 已实现且验证通过 | **23功能＋13视觉＝36项全部通过**，0失败/跳过；[CI6运行46156370828](https://github.com/shaxiaoguang123/github-home/actions/runs/46156370828)、源码`1f74bf18`，两job实际success。功能2.5分钟、视觉9.5分钟；[结果快照](docs/testing/ci6-results.json)。 |
| 最终main分支交付 | 已实现且验证通过 | 经CI6验证的应用源码与最终文字/JSON证据交付到`main`；源码验收提交`1f74bf18`，最终报告提交仅文档变化，完整SHA和远端文件树核验见交付回复及[交付报告](docs/testing/DELIVERY_REPORT.md)。 |
| WSL2与macOS运行路径 | 已实现但尚未完成验证 | V2 已在 macOS arm64 实测；WSL2 和 Windows 原生仍缺少本次实机验收。 |
| 用户目标笔记本上的性能 | 外部条件阻塞 | 没有该Ryzen 5 5600H／32GB／RTX 3050 Ti设备的实测条件。当前性能数字仅描述报告中的Linux执行环境。 |
| DOCX 导入 | 已实现且验证通过 | V2 正文段落和表格夹具见 geometry 门禁。 |

## 交付与证据规则

原始任务书完整保留，测试材料全部为原创合成内容。真实凭证、数据库、上传资料、备份和OCR运行目录保持在Git忽略范围。原始trace可能含会话请求头，不能作为公开源码文件。

图片附件解压到仓库根目录后恢复报告中的相对路径；README提供清单和复现方式，不引用未入Git的本地图片作为GitHub展示链接。Actions产物保留14天，任何使用者都可运行Playwright生成当前构建的新证据。

已编写测试、已生成截图或接口已经存在，均不单独构成“已实现且验证通过”。最终状态根据真实结果更新；历史失败及其修复继续保留在CI、浏览器与专项报告中。

## Margin V2

- The feature branch is feature/margin-v2. See PROJECT_SPEC_V2.md for scope and docs/architecture/V2_CONTRACTS.md for interfaces.
- Reproduce focused checks through scripts/v2_gate.py. Track local and remote test results separately in docs/testing/V2_DELIVERY_REPORT.md.
- Re-run model quality acceptance after changing the model, its service endpoint, the active extraction Prompt, or the document parser.
