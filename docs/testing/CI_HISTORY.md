# 远端 CI 执行记录

所有结论均来自实际 GitHub Actions 返回结果。

| 轮次 | 提交 | 运行 | 实际结果 | 后续处理 |
|---|---|---|---|---|
| 1 | `1b15c72184dc20d5a9d96f0aa5b81b5b542b9356` | [46151442036](https://github.com/shaxiaoguang123/github-home/actions/runs/46151442036) | 依赖及官方 Chromium 安装成功；Ruff 的 6 处导入排序检查失败，后续步骤未执行 | 显式配置 `app` 为第一方模块，统一导入分组；已在有／无 `PYTHONPATH=backend` 的环境验证通过 |

| 2 | `f13a25c4f7d77242879ffd5d155218294e9e4179` | [46151849006](https://github.com/shaxiaoguang123/github-home/actions/runs/46151849006) | 后端检查与 57 项非 OCR 测试、前端检查/组件/构建通过；26 项浏览器测试均在初次登录的密码标签定位失败 | 真实浏览器可访问性树显示密码提示文字被包含在字段名称中；修正共享表单标签与提示的关联，然后重跑全部场景。截图和 Trace 已真实生成，不计为功能通过。 |

第一轮未执行浏览器测试；第二轮实际执行但全部失败。失败记录保留，不删除场景或降低断言。

## 后续运行与本地交叉验证

- 第3轮 `f16dd86699a3832609c120ea47c22d020e948c0c`：运行 [46152675415](https://github.com/shaxiaoguang123/github-home/actions/runs/46152675415)，两个job最终失败。该轮启动早于密码标签修复，不能作为功能已通过的证据。
- 第4轮 `f7f043ffc9b9fb9ab22fbb83afaf60b936057a3e`：运行 [46153067769](https://github.com/shaxiaoguang123/github-home/actions/runs/46153067769)。flows job实际66个后端测试、42个组件测试与构建通过；20个真实浏览器场景中 **17通过、3失败、0跳过**，耗时2.5分钟。失败为新题目保存后测试过早刷新、最后一题评价已自动完成但测试继续点消失按钮、异步文件权限checkbox检查早于响应；已逐项修正测试时序并保留业务验证。该轮visual job实际 **8通过、5失败、0跳过**，9.7分钟：390宽公开页横向溢出、侧栏折叠后旧品牌按钮越界拦截、任务默认今日筛选隐藏已完成项，以及首页ARIA/工作台对比度。所有问题分别记录并修复；8个矩阵自动检查虽通过，人工截图仍发现题库首屏空白和OCR按钮裁切，因此没有把它们当作视觉验收通过。
- 本地分组实际验证补充：10个工作流场景33.3秒全通过；3个高级UI场景全部通过；3个详细UI场景修正后28.5秒全通过；OCR/权限/恢复4个场景初跑3通过1失败。最后一项发现实际OCR按钮busy状态问题，源码修复后使用开发服务器连接真实后端复跑D2，1通过31.8秒。分组结果不替代最终统一生产构建与完整CI门禁。


## 第5轮：完整34项浏览器套件通过

源码提交 `b341ca26159abd1ca28566b789124e0d49d24fd7`，运行 [46154782994](https://github.com/shaxiaoguang123/github-home/actions/runs/46154782994) 的两个job均实际 **success**。不是只看经典commit status，也不是只看本地输出。

| Job | 后端 | 前端组件/静态/构建 | 浏览器 |
| --- | --- | --- | --- |
| verify (flows), job141008926257 | 68 passed，31.08s；Ruff通过 | 44 passed，5.92s；类型/lint通过；build15.59s | 21 passed，2.2min，0失败/跳过 |
| verify (visual), job141008926410 | 68 passed，29.61s；Ruff通过 | 44 passed，5.34s；类型/lint通过；build13.16s | 13 passed，8.7min，0失败/跳过 |

两个job分别覆盖21功能流程及13视觉/交互/axe用例，合计34个不同用例。后端和组件在两个job中重复执行，不能相加为136/88个不同测试。实际CPU OCR包含在68项中。

本地官方Chrome159独立运行完整13视觉套件也通过9.3min，产生26页×5尺寸×2主题共260张截图。逐图审查另发现窄屏分类入口缺失，自动套件通过并不撤销这一人工P1；随后增加原生窄屏分类筛选、真实父/子类筛选及分页回归。博客摘要清理、Space辅助文字对比改进、真正键盘移动任务和图表连续帧检查作为下一次源码更新继续验收。第5轮通过不冒充这些后续变更已经在远端通过。


## 第6轮：最终36项完整门禁通过

源码提交`1f74bf18ef298b8c05cfe30e930fbdbf8a7713b5`，运行[46156370828](https://github.com/shaxiaoguang123/github-home/actions/runs/46156370828)于2026-11-28T14:58:27Z完成，运行与两个job均实际`success`。[取得的运行／job结果快照](ci6-results.json)单独保存。

| Job | 后端 | 前端组件／静态／构建 | 浏览器 |
| --- | --- | --- | --- |
| verify (flows)，141013808263 | 68 passed，26.24秒；Ruff通过 | 47 passed／8文件，5.17秒；类型／lint通过；构建12.26秒／4,802模块 | 23 passed，2.5分钟，0失败／跳过 |
| verify (visual)，141013808018 | 68 passed，34.75秒；Ruff通过 | 同47项，8.34秒；类型／lint通过；构建19.84秒／4,802模块 | 13 passed，9.5分钟，0失败／跳过 |

共36个不同浏览器用例，包括新增窄屏父子分类／分页和图表／数字专项，以及加强后的任务真实方向键。后端68和组件47在两job重复执行，不能写成136／94个不同测试。自动重试为0、worker为1，完整CPU OCR包含在68项内。

远端受验提交与本地`dd51ba0e04e2c5f8e85069dab1d34cbbe14e8452`的完整Git文件树经fetch／diff核对一致。此后的最终提交仅保存Markdown、测试报告／JSON／原始line日志及文档图片忽略规则；应用、锁文件、测试源代码和工作流未变。最终文档提交使用`[skip ci]`避免重复运行，不冒称它另有一次成功门禁。

退出按钮另外通过一次独立UI脚本补证：9项检查、3.232秒，当前和旧会话401、保护路由与真实重新登录均成立，见[认证UI报告](AUTH_UI_REVIEW.md)。这一补证不增加CI的36项计数。其余尚未逐项操作的UI或断网行为仍在[正式状态表](FEATURE_COVERAGE.md)保留未完成验证；整体CI通过不能覆盖它们。

## V3 导入分支：全量门禁复跑通过

导入重构分支提交 `b72b43ba6398264cc296a8ea0defce04c9d7ae00`，run [48111648774](https://github.com/shaxiaoguang123/github-home/actions/runs/48111648774) 的 Flows 与 Visual 两个 job 均为 `success`。Flows job 后端 **573 passed**、前端单测 **73 passed**，Chromium 浏览器 **135 passed、3 skipped**；Visual job 的浏览器/截图/axe 套件 **13 passed**。两套 job 重复执行的后端与前端测试不重复累计。跳过项仍为配置好的联网阅读/单页视觉场景。此 run 覆盖 E2E PDF 同名隔离及跨平台图片插入 caret 修复；真实模型质量评测另行记录，未计入 CI 结果。

## V3 响应式矩阵扩展：完整门禁通过

测试提交 `db167432586e4ca8345e3c33965ced58d23588ab`，run [48141701490](https://github.com/shaxiaoguang123/github-home/actions/runs/48141701490) 的 Flows 与 Visual 两个 job 均为 `success`。Flows 后端 **573 passed**、前端 **73 passed**、Chromium 浏览器 **135 passed、3 skipped**（14.8 分钟）；Visual 浏览器/截图/axe **13 passed**（16.3 分钟）。Flows 含新增的13视口响应式分类矩阵，仍以一个 Playwright 用例执行；远端 CI 默认只跑 Chromium。WebKit 的相同矩阵及粘贴导入用例另在本机定向通过，结果见[响应式与导入记录](RESPONSIVE_IMPORT_MATRIX_2026-12-09.json)。该 run 不覆盖真实 API2 模型质量评测。

## V3 导入与阅读交互回归：最新完整门禁通过

测试提交 `7a80e846bff9bd4f48ab3fb637e84eb622336e2f`，run [48171261395](https://github.com/shaxiaoguang123/github-home/actions/runs/48171261395) 的 Flows 与 Visual 两个 job 均为 `success`。Flows 后端 **573 passed**、前端 **73 passed**、Chromium 浏览器 **139 passed、3 skipped**（17.2 分钟）；Visual 浏览器/截图/axe **13 passed**（16.3 分钟）。Flows 包含编辑器图片粘贴／拖放、文件重命名／孤立筛选／批量删除回归；WebKit 对这两项另有本机定向 2/2 通过。CI 使用测试服务，不覆盖真实 API2 模型质量评测。

## V3 5xx 未知结果恢复：最新完整门禁通过

测试提交 `0f136ed8b60aa2006e611f144095dfcbfeb76638`，run [48177976311](https://github.com/shaxiaoguang123/github-home/actions/runs/48177976311) 的两个 job 均为 `success`。Flows 后端 **575 passed**、前端 **73 passed**、Chromium 浏览器 **139 passed、3 skipped**（14.7 分钟）；Visual 后端 **575 passed**、前端 **73 passed**、浏览器/截图/axe **13 passed**（17.5 分钟）。新增的 HTTP 503 参数与其他结果未知恢复用例一起进入全量后端测试。两个 job 重复执行的后端和前端项不重复累计；CI 仍使用 provider 测试替身，不替代真实模型质量评测。

## V3 分类维护回归

测试提交 `236d0453f06ad4cd654a9203be4ddf0fd11da9c2`，run [48186661312](https://github.com/shaxiaoguang123/github-home/actions/runs/48186661312) 的 Flows 与 Visual 均为 `success`。Flows 后端 **575 passed**、前端 **73 passed**、Chromium 浏览器 **140 passed、3 skipped**（17.9 分钟）；Visual 后端 **575 passed**、前端 **73 passed**、浏览器/截图/axe **13 passed**（16.4 分钟）。本轮 E2E 覆盖分类父级／别名／图标／排序编辑、关联题目随分类合并迁移，以及 HTTP 502／503 的未知结果恢复。CI 的 provider 仍是测试替身，不替代真实模型质量评测。

## V3 学习记录维护回归

测试提交 `4cd6e2e6c235285e09452398f015092905adf493`，run [48199746645](https://github.com/shaxiaoguang123/github-home/actions/runs/48199746645) 的 Flows 与 Visual 均为 `success`。Flows 后端 **575 passed**、前端 **73 passed**、Chromium 浏览器 **141 passed、3 skipped**（17.4 分钟）；Visual 后端 **575 passed**、前端 **73 passed**、浏览器／截图／axe **13 passed**（15.9 分钟）。本轮新增 E2E 在隔离 SQLite 和 390×844 深色、减少动态视图下实际修正结束的学习记录并保存每日复盘；本地 Chromium 与 WebKit 各 1/1 通过。CI 使用 provider 测试替身，不替代真实模型质量评测。

## V3 分类与学习维护：最新完整门禁通过

测试提交 `9ea60c13f8032dc312117eca0026f30106272ccc`，run [48210072831](https://github.com/shaxiaoguang123/github-home/actions/runs/48210072831) 的 Flows 与 Visual 均为 `success`。Flows 后端 **575 passed**、前端 **73 passed**、Chromium 浏览器 **143 passed、3 skipped**（15.2 分钟）；Visual 后端 **575 passed**、前端 **73 passed**、浏览器／截图／axe **13 passed**（16.8 分钟）。Flows 包含新增的分类维护和 FSRS 控件用例；对应分类 2/2、FSRS 1/1 的本地 Chromium 与 WebKit 结果另有逐项记录。两个 job 重复执行的后端和前端项不重复累计；CI 使用 provider 测试替身，不替代真实模型质量评测。
