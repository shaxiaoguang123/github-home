# 手机视觉审查：390 × 844

图像由交付附件 **margin-visual-evidence.zip** 提供；本报告中的`docs/testing/...`图像路径是包内路径，在仓库根目录解压即可恢复。范围与获取说明见 [视觉总报告](VISUAL_REVIEW.md)，逐文件SHA见 [附件清单](visual-evidence-manifest.json)。Git保存文字/JSON记录，图像不作为仓库内链接。

日期：2026-11-28（Asia/Shanghai）。审查对象为真实生产构建，由 Playwright 官方 Chrome for Testing 159.0.8154.6 渲染。初始源码快照与 GitHub `b341ca26159abd1ca28566b789124e0d49d24fd7` 的文件树相同。

## 审查方法与当前结论

已实际读取浅色26张、深色26张，共52张截图；使用四图联系表保留每张390×844原始像素比例逐页检查，而非仅查看文件存在性或自动差异。原图包内路径逐项列在下表。首屏外的内容需滚动查看，不能由本组首屏图证明所有滚动深度均正确。

**最终结论：52张最终手机图均已审阅，确认的P1分类入口缺失已经修复并经过实际筛选复验，未解决P0/P1为0。** 初审确曾发现分类入口缺失，修复前判为不通过。 自动矩阵记录整页横向溢出0、无pageerror，不能发现缺失的分类入口；这正是实际读图与功能审查不能省略的原因。复习页标题在联系表中一度被怀疑裁切，随后打开完整原图及单张原像素裁图，均确认“在恰好的时候，重逢知识。”完整显示，排除该问题，未修改该页面。没有发现P0。最终补充查看了12张受影响页面的新图；复验结果见下节。

## 逐张记录

每行的 light 和 dark 均已实际查看；两张主题不同的截图使用同一项说明，并非由其中一张推测另一张。

| 页面 | 浅色原图 | 深色原图 | 实际观察 |
| --- | --- | --- | --- |
| active-recall | `docs/testing/screenshots/active-recall-390x844-light.png` | `docs/testing/screenshots/active-recall-390x844-dark.png` | 题干、个人回答、自动保存状态与显示答案控件完整；移动编辑区宽度适配。最终Space辅助快捷键继承按钮文字颜色，浅深均清楚，原P2关闭。 |
| admin | `docs/testing/screenshots/admin-390x844-light.png` | `docs/testing/screenshots/admin-390x844-dark.png` | 设置操作和双列表单完整；长标签栏可横向滚动，首屏未展开其余设置。 |
| algorithms | `docs/testing/screenshots/algorithms-390x844-light.png` | `docs/testing/screenshots/algorithms-390x844-dark.png` | 列表、筛选、导出和创建按钮完整；最终增加完整独占一行的分类筛选下拉，父子层级可读；实际过滤与分页回归通过，P1关闭。 |
| analytics | `docs/testing/screenshots/analytics-390x844-light.png` | `docs/testing/screenshots/analytics-390x844-dark.png` | 指标双列、热力图、统计口径和页签无重叠；此图是演示初始零复习状态，非千题性能证据。 |
| answer-revealed | `docs/testing/screenshots/answer-revealed-390x844-light.png` | `docs/testing/screenshots/answer-revealed-390x844-dark.png` | 答案展开状态标题、编辑区和隐藏答案按钮正常；参考答案沿文档继续向下，不把首屏外内容判作裁切。 |
| article-detail | `docs/testing/screenshots/article-detail-390x844-light.png` | `docs/testing/screenshots/article-detail-390x844-dark.png` | 中文正文、标题、元数据和实际 Mermaid 清晰；长标题末字单独换行及暗色中的浅色图底为 P2。 |
| blog | `docs/testing/screenshots/blog-390x844-light.png` | `docs/testing/screenshots/blog-390x844-dark.png` | 列表、搜索、文章卡片与分页正常；最终摘要无Mermaid代码与GFM表格分隔行，原P2关闭。 |
| calendar | `docs/testing/screenshots/calendar-390x844-light.png` | `docs/testing/screenshots/calendar-390x844-dark.png` | 七列月份网格、当日标记、月份切换和复盘入口完整。 |
| command-search | `docs/testing/screenshots/command-search-390x844-light.png` | `docs/testing/screenshots/command-search-390x844-dark.png` | 弹窗在可视区内，背景隔离，选中行、关闭按钮及键盘说明清晰。 |
| dashboard | `docs/testing/screenshots/dashboard-390x844-light.png` | `docs/testing/screenshots/dashboard-390x844-dark.png` | 四指标双列排列、三个快捷动作和当日任务无遮挡；不是桌面缩放图。 |
| files | `docs/testing/screenshots/files-390x844-light.png` | `docs/testing/screenshots/files-390x844-dark.png` | 上传、筛选、文件名和引用列正常；宽表首屏右侧字段需在表容器横向滚动，提示不明显，P2。 |
| home | `docs/testing/screenshots/home-390x844-light.png` | `docs/testing/screenshots/home-390x844-dark.png` | 标题标点完整，程序化纸张插画居中，品牌与三个导航控件适配；无横向裁切。 |
| import-preview | `docs/testing/screenshots/import-preview-390x844-light.png` | `docs/testing/screenshots/import-preview-390x844-dark.png` | 分类/标签、跳过重复、拆分条目和固定确认条可辨；确认条显示真实3条，不把测试结果伪装成已入库。 |
| interviews | `docs/testing/screenshots/interviews-390x844-light.png` | `docs/testing/screenshots/interviews-390x844-dark.png` | 空状态、创建和导入入口明确；最终增加完整独占一行的分类筛选下拉，父子层级可读；实际过滤与分页回归通过，P1关闭。 |
| knowledge | `docs/testing/screenshots/knowledge-390x844-light.png` | `docs/testing/screenshots/knowledge-390x844-dark.png` | 题目、标签、收藏和筛选完整；最终增加完整独占一行的分类筛选下拉，父子层级可读；实际过滤与分页回归通过，P1关闭。 |
| login | `docs/testing/screenshots/login-390x844-light.png` | `docs/testing/screenshots/login-390x844-dark.png` | 品牌、用户名/密码表单、登录及返回入口完整，提示与字段分离。 |
| long-plans | `docs/testing/screenshots/long-plans-390x844-light.png` | `docs/testing/screenshots/long-plans-390x844-dark.png` | 目标卡片、状态、任务进度、查看任务和编辑/删除图标完整。 |
| markdown-editor | `docs/testing/screenshots/markdown-editor-390x844-light.png` | `docs/testing/screenshots/markdown-editor-390x844-dark.png` | 工具栏、保存和原始 Markdown 清晰；窄屏编辑/预览纵向排列，长代码保留编辑器内部横向滚动。 |
| ocr-correction | `docs/testing/screenshots/ocr-correction-390x844-light.png` | `docs/testing/screenshots/ocr-correction-390x844-dark.png` | 页选择、缩放、原始图片、97%置信度/6文字块和可编辑识别结果明确；暗色保留原白底图片，未反色改动证据。 |
| ocr-upload | `docs/testing/screenshots/ocr-upload-390x844-light.png` | `docs/testing/screenshots/ocr-upload-390x844-dark.png` | 上传区与真实记录完整，文件名自然换行，校对与拆分按钮未截断，时间按设置时区显示。 |
| privacy | `docs/testing/screenshots/privacy-390x844-light.png` | `docs/testing/screenshots/privacy-390x844-dark.png` | 公开模块复选框、说明和保存动作可辨；当前勾选来自合成测试设置，不代表用户实际公开状态。 |
| project-detail | `docs/testing/screenshots/project-detail-390x844-light.png` | `docs/testing/screenshots/project-detail-390x844-dark.png` | 项目标题、标签、正文和返回入口清晰；示例声明可见，不虚构用户经历。 |
| projects | `docs/testing/screenshots/projects-390x844-light.png` | `docs/testing/screenshots/projects-390x844-dark.png` | 卡片、项目图标、摘要、标签和分页完整，深浅主题一致。 |
| reviews | `docs/testing/screenshots/reviews-390x844-light.png` | `docs/testing/screenshots/reviews-390x844-dark.png` | 标题、队列标签和空状态完整；联系表疑似裁切经完整原图复核排除。 |
| short-plans | `docs/testing/screenshots/short-plans-390x844-light.png` | `docs/testing/screenshots/short-plans-390x844-dark.png` | 短期计划空状态、页签计数、创建入口完整，无异常空白或伪造计划。 |
| tasks | `docs/testing/screenshots/tasks-390x844-light.png` | `docs/testing/screenshots/tasks-390x844-dark.png` | 任务视图入口、范围标签、两条任务、状态及编辑/删除控件完整。 |

## 问题与修复追踪

| 编号 | 级别 | 发现与范围 | 状态 |
| --- | --- | --- | --- |
| M1 | 非缺陷 | reviews 标题在联系表中疑似裁切 | 已打开完整原图及单张原像素裁图复核，句子与标点均完整，排除；无代码改动 |
| M2 | P1，已关闭 | knowledge / algorithms / interviews 在390和768隐藏分类树，同时隐藏唯一显示分类入口 | 最终12张分类新图中下拉完整可达；真实390/768父类32条/子类31条、30行分页、第2页切类回第1页、恢复全部通过 |
| M3 | P2，已关闭 | 博客摘要包含Mermaid原始代码 | 摘要独立去掉代码围栏、表格分隔行并连接单元格，最终浅深截图实际复看；正文Renderer不变 |
| M4 | P2 | 文章标题最后一个汉字单独换行、暗色正文中的图形采用浅底 | 不遮挡正文且可读；需标题排版/图形主题专项调整，保留现有渲染一致性 |
| M5 | P2，部分关闭 | 宽文件表可滚动但首屏提示弱；旧Space辅助提示对比弱 | Space已继承按钮文字色并实际复查关闭；表格滚动提示仍属可改进细节，未宣称完整WCAG认证 |

修复前8张手机证据保留在 [before/small-screen](before/small-screen)。历史问题记录继续保留；疑似标题裁切已排除，不作为被修复缺陷计数。


## 最终修复复验

实际重新打开knowledge、algorithms、interviews、blog、active-recall、answer-revealed共6页×2主题的12张新截图。分类行完整在筛选区第一行、未挤压搜索；博客原代码已清理成可读摘要；Space在绿色/浅绿色按钮内清晰。其余40张图片没有变更，沿用此前实际检查，不重复冒称重拍了52张。

响应式真实浏览器用例 **1 passed、0 failed、0 skipped、0 retries，9.666168s**；在390和768分别选择父类32条、子类31条、核对一页30条、第2页切分类后回第1页、恢复全部，以及算法/面试入口可见。证据见 [responsive-results.json](responsive-results.json)。最终42张跨尺寸重拍的来源、尺寸、SHA及无pageerror记录见 [visual-refinement-results.json](visual-refinement-results.json)。

仍保留的手机P2为特定长标题的单字末行、暗色中独立浅底Mermaid图，以及宽表滚动提示不明显。这些不遮挡主要内容，不影响已执行的流程；没有为了清空问题表而改写严重程度。
