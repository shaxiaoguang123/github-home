# 图表与数字动效：真实浏览器交互验收

图像由交付附件 **margin-visual-evidence.zip** 提供；本报告中的`docs/testing/...`图像路径是包内路径，在仓库根目录解压即可恢复。范围与获取说明见 [视觉总报告](VISUAL_REVIEW.md)，逐文件SHA见 [附件清单](visual-evidence-manifest.json)。Git保存文字/JSON记录，图像不作为仓库内链接。

## 结论与证据范围

最终生产构建上的独立用例 **1/1通过，运行器报告24.8秒**。本次使用 Google Chrome for Testing **159.0.8154.6**、Playwright 1.65.1、真实 Uvicorn/FastAPI 服务和临时 SQLite 数据库；没有模拟 API 响应、注入统计值、调用 ECharts 内部接口或修改应用源码。完整用例为 [chart_motion.spec.ts](../../frontend/e2e/chart_motion.spec.ts)。原始观测在 [chart-motion-results.json](motion/charts/chart-motion-results.json)，图片清单及哈希在 [artifacts.json](motion/charts/artifacts.json)。

本次实际检查了 **22张区域PNG和5张从成功trace直接提取的JPEG，共27张原始图片**。普通模式的周图圆点依次出现；减少动态效果模式的周图五张PNG完全相同。工作台的“已掌握知识”在真实评分后由4变5、再由5变6：普通模式显示新数值后淡入，减少动态效果模式直接显示新值。**这不是从旧数逐个滚动到新数的计数动画**。统计页自身的四个摘要数字是普通文本；本报告的数字动效对象是工作台的 `AnimatedNumber`。

| 项目 | 本次实际值 |
|---|---|
| 原始结果生成时间 | 2026-11-28T14:45:24.776Z |
| 浏览器 | 159.0.8154.6，由运行中的 `browser.version()` 读取 |
| 视口 | 1440×900，浅色主题 |
| 生产构建 `index.html` SHA-256 | `77659d5db8734aaed50539083dd8e4433ac3dad81e3dbcdd9e62b5264c6f10e1` |
| 构建一致性 | 用例开头与结尾哈希相同 |
| 动效设置 | 通过真实设置页面选择标准动效；分别设置并验证浏览器原生 `prefers-reduced-motion` |
| 服务 | 独立本地 Uvicorn 8145，临时数据库；完成后停止服务并删除临时数据 |
| JavaScript页面错误 | `[]` |
| 自动重试 | 0；没有通过放宽断言获取结果 |

## 数据是如何产生的

用例通过既有登录UI和 `helpers.ts` 的凭证契约初始化账号，兼容独立运行及与其他flow共享测试数据库。创建带唯一前缀的原创分类、8道私有题目，并逐题通过正式复习接口提交评分1、2、3、4各两次。这些评分生成真实FSRS卡片和复习记录。

另创建8条真实计时会话，均经过开始、停止和合法的已结束会话更正接口。合成记录分布在40、32、24、16、8、4、1、0天前，时长分别为12、18、22、28、36、42、45、50分钟，共 **253分钟 / 15,180秒**。它们是明确标注的原创验收数据，不是用户学习经历。统计页通过UI选择90天和该分类，服务端返回的累计时长必须与以上总数一致。

两种模式各再为本用例中一张原先“完全忘记”的卡片提交一次真实评分4，产生最终第9、第10条复习记录。“已掌握知识”的显示期望值从真实统计接口读取，并且必须恰好增加1，避免依赖其他用例的初始数据或午夜时间边界。API仅负责建立这些fixture；导航、设置、时间范围、分类、日/周/月标签、统计详情及离开页面均使用真实UI动作。

## 图表连续帧与实际观察

普通模式先进入按日观察，再点击“按周汇总”。截图不是关闭动画后的稳定快照：区域截图明确使用 `animations: "allow"`，并记录每张实际开始和结束时间。另以只读方式读取真实Canvas像素，记录画布代次和哈希；读取既不驱动动画，也不改变图形。

| 模式 | 周图5帧实际开始时间，距点击动作开始 | 最终画布的不同像素状态 | 人工看到的结果 |
|---|---|---:|---|
| 普通 | 179.0、243.0、292.2、340.4、580.7ms | 33 | 最早保留帧中曲线已经形成；圆点沿时间轴逐步出现，最后各点完整。没有据此声称拍到了曲线从零开始绘制的全过程。 |
| 减少动态效果 | 129.4、182.9、231.7、336.2、578.7ms | 1 | 首张保留帧即显示完整曲线与圆点，之后5张PNG的SHA-256相同。 |

普通帧依次为 00（`docs/testing/motion/charts/normal-chart-00.png`）、01（`docs/testing/motion/charts/normal-chart-01.png`）、02（`docs/testing/motion/charts/normal-chart-02.png`）、03（`docs/testing/motion/charts/normal-chart-03.png`）、04（`docs/testing/motion/charts/normal-chart-04.png`）；减少动态效果帧为 00（`docs/testing/motion/charts/reduced-chart-00.png`）、01（`docs/testing/motion/charts/reduced-chart-01.png`）、02（`docs/testing/motion/charts/reduced-chart-02.png`）、03（`docs/testing/motion/charts/reduced-chart-03.png`）、04（`docs/testing/motion/charts/reduced-chart-04.png`）。每张均已实际打开检查，没有从文件名推断内容。

随后通过UI切到月汇总，检查选中状态并保存普通月图（`docs/testing/motion/charts/normal-month-settled.png`）与减少动态效果月图（`docs/testing/motion/charts/reduced-month-settled.png`）。两图均实际显示08、09、10、11月标签和对应的原创计时分布。周图和月图的单位为分钟，未将事件次数充作学习时间。

## 数字连续帧与实际观察

| 模式 | 真实统计变化 | 数字元素只读样式观测 | 人工画面观察 |
|---|---|---|---|
| 普通 | 掌握题数4→5 | 首个样本 `opacity=0.3`、`translateY=6`；最终 `opacity=1`、`translateY=0`，记录71个样本 | 成功trace早期画面中第4张卡片和数字5较浅，随后变清楚；区域PNG主要覆盖接近稳定阶段，不能单独证明最初淡入过程。 |
| 减少动态效果 | 掌握题数5→6 | 全部40个样本均为 `opacity=1`、`translateY=0` | 首张包含数据的原始trace画面即为清晰的6，后续没有数字渐显；五张卡片PNG保持一致。 |

为补足PNG拍摄准备可能错过的最初阶段，从**同一次成功运行**的trace中原样提取了5张JPEG，没有重新绘制、后期合成或改动像素。其原始资源名、时间戳和哈希列在 [trace-frames.json](motion/charts/trace-frames.json)。这些图仅包含原创测试数据与测试账号名称，没有密码、Cookie或认证头。

普通模式的三个原始画面距页面重载开始分别约835.9、936.7、987.6ms；这些时间包含实际页面加载，不是动画开始后的时间：

| 早期画面 | 中间画面 | 后续画面 |
|---|---|---|
| 普通数字 · 00（`docs/testing/motion/charts/normal-number-trace-00.jpeg`） | 普通数字 · 01（`docs/testing/motion/charts/normal-number-trace-01.jpeg`） | 普通数字 · 02（`docs/testing/motion/charts/normal-number-trace-02.jpeg`） |

减少动态效果的两个原始画面为 00（`docs/testing/motion/charts/reduced-number-trace-00.jpeg`）与01（`docs/testing/motion/charts/reduced-number-trace-01.jpeg`）。完整卡片区域PNG也保留：普通 00（`docs/testing/motion/charts/normal-number-00.png`）、01（`docs/testing/motion/charts/normal-number-01.png`）、02（`docs/testing/motion/charts/normal-number-02.png`）、03（`docs/testing/motion/charts/normal-number-03.png`）、04（`docs/testing/motion/charts/normal-number-04.png`）；减少动态效果 00（`docs/testing/motion/charts/reduced-number-00.png`）、01（`docs/testing/motion/charts/reduced-number-01.png`）、02（`docs/testing/motion/charts/reduced-number-02.png`）、03（`docs/testing/motion/charts/reduced-number-03.png`）、04（`docs/testing/motion/charts/reduced-number-04.png`）。

样式中的位移是组件的计算样式读数，不是对数字轮廓实际移动像素的独立测量；外层卡片本身也有进入动画。这里验证的是新数值正确、普通模式确有可见渐显、减少动态效果不进行该渐显，未把两个元素的动画拆成未经测量的独立视觉结论。

## 快速操作与详情行为

同一用例在两种模式中都完成以下真实操作：

1. 按日、按周、按月切换，检查最后标签 `aria-selected=true`，并确认四个图表容器存在。
2. 快速依次点击日→周→月，最终保持月模式，没有出现遗留日/周选中状态或页面错误。
3. 点击“累计复习”统计卡进入复习列表，再点击“全部卡片”，确认本用例原创问题的标题可见。这里验证的是复习详情入口，不扩展为所有统计卡链接均已单独验收。
4. 再进入统计页，点击周汇总后立即通过侧栏离开到工作台，确认URL正确、统计页Canvas已卸载。两次从周标签点击开始到工作台断言通过分别约221.2ms、165.6ms；这只是本次动作记录，不是性能指标或响应阈值承诺。
5. 真实评分改变统计后重新加载工作台，验证页面显示新的服务端掌握题数，并观测其数字动画。

## 复现与CI接入

保持依赖与生产构建已安装，在`frontend`目录运行：

```bash
pnpm exec playwright test e2e/chart_motion.spec.ts --reporter=line
```

这是**一个测试项**，内部覆盖两种动效模式，可直接加入现有flow文件列表。没有设置`E2E_BASE_URL`时使用既有的隔离E2E启动脚本；提供该变量时可连接已经启动的独立真实服务。账号由已有`credentials.json`或`E2E_USERNAME` / `E2E_PASSWORD`契约提供，不把密码写入报告或源码。此次本地执行使用官方浏览器缓存，未设置自定义可执行文件覆盖。

原始完整trace位于本地测试输出目录，未提交进仓库，因为trace可以包含会话请求头。仓库保存只读像素/样式采样、trace画面来源清单和图片SHA；不含认证数据的原始截图保存在独立图像附件中。定向TypeScript检查已通过。

## 失败记录与明确边界

- 最终构建的首次运行与另一个截图浏览器并发，在进入统计页、选择时间范围时报告`Target crashed`，尚未进入动效断言。没有据此把原因归为应用错误，也没有证据确认是内存或并发导致。停止其他浏览器后，使用相同最终源码和断言、全新临时数据库独立重跑，1/1通过。该失败不从记录中删除；最终通过也不构成跨环境稳定性保证。
- 本用例没有测量FPS、LCP、INP，也没有从rAF样本数估算帧率。Canvas读取、trace和截图本身会增加观测开销；记录的截图时间不是精确动画采样周期。
- 这不是1000题性能测试，也不是用户目标电脑上的测量。性能另见[BROWSER_PERFORMANCE_REPORT.md](BROWSER_PERFORMANCE_REPORT.md)。
- 正常模式最早的区域PNG已错过部分初始绘制，所以报告只描述真正保留下来的圆点变化。数字的初始渐显同时有原始trace画面和只读样式证据，未仅凭源码存在`motion.span`断言动画发生。
- 只覆盖当前浅色1440px环境中的周/月时间趋势与工作台数字；没有把该结果扩大为每个图表、暗色主题、所有移动设备或所有热力图动画均已逐帧检查。减少动态效果只对本次具体图表与数字结论负责。
- 生产构建哈希、数据计数和原始文件时间均固定在本次本地证据。未来CI重新运行会产生新的fixture、时间戳和可能不同的全局数值，应以该次实际JSON为准，不套用本报告的4→5→6。
