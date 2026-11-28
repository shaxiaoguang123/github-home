# 平板视觉审阅：768×1024，浅色 / 深色

图像由交付附件 **margin-visual-evidence.zip** 提供；本报告中的`docs/testing/...`图像路径是包内路径，在仓库根目录解压即可恢复。范围与获取说明见 [视觉总报告](VISUAL_REVIEW.md)，逐文件SHA见 [附件清单](visual-evidence-manifest.json)。Git保存文字/JSON记录，图像不作为仓库内链接。

首次审阅时间：2026-11-28T14:34:29.123125+00:00。审阅对象是本次最终浏览器矩阵产生的 **26个页面 × 2种主题 = 52张实际PNG**，每张都以原始768×1024尺寸打开检查；未根据文件名、DOM断言或另一主题推测图片结论。本轮不修改应用源码。最终修复后又实际打开12张受影响替换图，复验时间：2026-11-28T14:44:49.595864+00:00。

## 当前结论

- **P0：0项。** 没有在这些截图中发现整页无法阅读或整页主要操作被遮挡的情况。
- **当前视觉 P1：0项；首次曾发现1组。** `knowledge`、`algorithms`、`interviews` 两种主题的原6张图缺少分类入口（T-P1-01），原图未通过。最终替换6图已逐张打开：完整的分类选择独占一行，搜索与列表仍可用，视觉缺失已消除。分类实际筛选亦已由独立真实浏览器用例通过，见[行为结果](tablet-category-results.json)，因此完整关闭该P1。
- **当前 P2：2组，4张图。** 仅保留项目卡片偏窄和OCR原稿默认显示字小。博客摘要源语法、Space提示已在实际替换图中关闭；这些改进没有被当成首次原图就通过。
- 最终 **48张** 在本次可见区域内通过视觉检查，另4张为上述非阻断P2。这里的“通过”只表示本表列出的截图状态，没有把整页截图验收扩展成所有交互和全部内容已验证。
- [浅色矩阵记录](screenshots/matrix-768-light.json)和[深色矩阵记录](screenshots/matrix-768-dark.json)各含26项，页面级横向溢出均为0、`pageErrors`均为空。这些自动记录是辅助证据，不能代替内部控件是否被隐藏或裁切的人工检查。

等级：P0表示页面核心内容整体不可用；P1表示关键入口缺失、主要操作不可达或关键内容被截断；P2表示主要任务仍可完成时的阅读密度、辅助提示或排版细节。

## 问题记录与关闭条件

### T-P1-01：窄屏内容列表的分类入口消失（已关闭）

首次实际证据：原六张 `knowledge`、`algorithms`、`interviews` 图片都显示搜索/状态等筛选，却没有分类树、分类选择或打开分类的按钮。只读定位发现 `styles.css` 在宽度≤1000px时设置 `.knowledge-tree { display: none }`；`Content.tsx` 初始 `tree=true`，但“显示分类”按钮只在`!tree`时出现。其结果是首次进入平板列表时，分类操作没有可见入口。

最终修复采用窄屏原生分类选择，显示“全部分类”和分层选项。本次逐张复看6张替换图，均可见带“分类筛选”标签的完整选择框，位于搜索上方的独立整行；搜索、筛选、题目或空状态均未受遮挡。本报告不修改源码。**视觉及行为关闭均已满足**：[独立真实浏览器结果](tablet-category-results.json)为1/1通过（用例8.710秒，总运行9.666秒，retry=0、errors=[]）。对应[用例](../../frontend/e2e/responsive.spec.ts)实际操作390px与768px下的父分类32条/子分类31条筛选，检查30行分页、第2页切换分类回第1页、恢复全部，以及算法/面试两个模块入口可达。API仅建立原创fixture，筛选与分页操作通过真实UI完成。

### T-P2-01：项目卡片在平板偏窄

`projects`两主题中，单卡约225px宽，题名和描述出现较多折行，右侧留白较大。建议在此宽度评估两列或更宽的卡片布局。搜索、项目入口和分页可读，未构成阻断。

### T-P2-02：博客摘要出现图表源语法（已关闭）

首次`blog`两主题摘要直接包含`mermaid`、`flowchart TD`和节点箭头文本。最终替换两图已逐张检查：围栏代码和表格分隔语法不再出现，表格内容变成以“·”分隔的摘要文本，标题、标签和分页完整。正文渲染器未改；本次关闭仅针对列表摘要。

### T-P2-03：OCR原稿在768px双栏中的默认细字偏小

`ocr-correction`两主题中原稿缩放到左侧窄栏，细字比右侧校对文字明显小。原图缩放控件、保存校对和文本编辑均在视口内，因此不是功能阻断。可评估在平板提供更宽原稿或单栏切换；本图不能代替点击放大后的交互验证。

### T-P2-04：主按钮内Space提示对比偏弱（已关闭）

首次`active-recall`两主题的“显示答案”主按钮内，`Space`较淡。最终逐张检查`active-recall`与`answer-revealed`两主题共4张替换图：快捷键继承对应按钮文字色，浅色绿色主按钮中的白字、深色浅绿色主按钮中的深字以及“隐藏答案”辅助按钮中的文字均清楚。此次为实际视觉复验，未宣称数值对比度或WCAG认证。

### 本次已确认的旧问题

`ocr-upload`两种主题中，“校对与拆分”按钮已完整显示在导入记录面板内，旧版右侧裁切在本次768px截图中不再出现。公开页顶部品牌、导航和主页插画在这组平板截图中没有横向越界。以上关闭结论只针对已实际查看的768px图片，不借用旧1920px图的状态。

## 浅色主题：逐文件结论

| 文件 | 结论 | 实际可见观察 |
|---|---|---|
| `docs/testing/screenshots/home-768x1024-light.png` | 通过 | 双栏主视觉、中文标题、纸张插画和探索按钮均留在视口内；顶部导航未挤压主内容。 |
| `docs/testing/screenshots/projects-768x1024-light.png` | P2 · T-P2-01 | 项目卡片约225px宽，标题和说明折行偏多；右侧留白较大，搜索与分页正常。 |
| `docs/testing/screenshots/project-detail-768x1024-light.png` | 通过 | 大标题、日期、技术标签及原创演示说明完整；页脚和正文没有重叠。 |
| `docs/testing/screenshots/blog-768x1024-light.png` | 通过 · T-P2-02关闭 | 摘要已无图表源代码或表格分隔语法；正文摘要、标题、标签及分页完整。 |
| `docs/testing/screenshots/article-detail-768x1024-light.png` | 通过 | 正文段落与标题有清楚层级；Mermaid 实际绘制为图形，超出首屏的部分需正常滚动。 |
| `docs/testing/screenshots/dashboard-768x1024-light.png` | 通过 | 统计卡片以2×2排列，任务与主动回忆区并排；首屏主操作完整，热力图后续内容在下方。 |
| `docs/testing/screenshots/knowledge-768x1024-light.png` | 通过 · T-P1-01视觉关闭 | 分类筛选独占上方一整行，全部分类与下拉标记完整；搜索、3条题目和分页仍可读。 |
| `docs/testing/screenshots/algorithms-768x1024-light.png` | 通过 · T-P1-01视觉关闭 | 分类选择位于搜索上方；表格的题名、权限、状态和动作列仍完整。 |
| `docs/testing/screenshots/interviews-768x1024-light.png` | 通过 · T-P1-01视觉关闭 | 空状态上方出现完整分类选择；新建、导入、搜索与分页仍保持清楚。 |
| `docs/testing/screenshots/markdown-editor-768x1024-light.png` | 通过 | 编辑/预览双栏仍有可用宽度，代码、清单、预览标题及保存按钮没有互相遮挡。 |
| `docs/testing/screenshots/active-recall-768x1024-light.png` | 通过 · T-P2-04关闭 | 显示答案与 Space 均为可辨白字，编辑区和练习主操作完整。 |
| `docs/testing/screenshots/answer-revealed-768x1024-light.png` | 通过 · 修复后复验 | 隐藏答案与 Space 文字清楚，参考答案可读；评价入口位于首屏底部，后续正常滚动。 |
| `docs/testing/screenshots/reviews-768x1024-light.png` | 通过 | 队列标签、复习设置及看看新题按钮完整；当前展示真实的空队列状态。 |
| `docs/testing/screenshots/ocr-upload-768x1024-light.png` | 通过 · 旧CTA裁切已关闭 | 上传区与格式说明完整；记录中的文件名、状态及校对与拆分按钮全部位于面板内。 |
| `docs/testing/screenshots/ocr-correction-768x1024-light.png` | P2 · T-P2-03 | 双栏和保存校对入口完整；原始图像默认缩放后的文字较小，顶部有放大控件。 |
| `docs/testing/screenshots/import-preview-768x1024-light.png` | 通过 | 批量分类/标签、题目正文/答案、五项属性和底部确认栏均可辨认，确认按钮完整。 |
| `docs/testing/screenshots/long-plans-768x1024-light.png` | 通过 | 计划卡片约半屏宽，标题、进度、私有标识和查看任务链接完整。 |
| `docs/testing/screenshots/short-plans-768x1024-light.png` | 通过 | 短期计划标签、空状态说明和创建入口完整，未把空白数据当成渲染故障。 |
| `docs/testing/screenshots/tasks-768x1024-light.png` | 通过 | 两条任务标题、状态选择、编辑和删除动作在同一行内；计划筛选和新建按钮完整。 |
| `docs/testing/screenshots/calendar-768x1024-light.png` | 通过 | 七列月历完整，日期网格没有越界，28日高亮与2026年11月周六位置对应。 |
| `docs/testing/screenshots/analytics-768x1024-light.png` | 通过 | 统计卡片为2×2，时间/分类筛选及热力图完整，后续图表按页面向下延伸。 |
| `docs/testing/screenshots/admin-768x1024-light.png` | 通过 | 设置导航七个标签可见，说明与表单两栏排列；名称、介绍和头像输入没有重叠。 |
| `docs/testing/screenshots/privacy-768x1024-light.png` | 通过 | 公开权限说明、模块名称和对应勾选框对齐；保存按钮保留在页首。 |
| `docs/testing/screenshots/files-768x1024-light.png` | 通过 | 文件名、类型、大小、引用、私有状态、日期和操作列均位于768px视口内。 |
| `docs/testing/screenshots/login-768x1024-light.png` | 通过 | 介绍与登录表单双栏完整；用户名、密码、登录及返回主页均清楚，不重叠。 |
| `docs/testing/screenshots/command-search-768x1024-light.png` | 通过 | 对话框四周有留白；默认管理操作分组、选中项、关闭按钮及键盘提示完整。 |

## 深色主题：逐文件结论

| 文件 | 结论 | 实际可见观察 |
|---|---|---|
| `docs/testing/screenshots/home-768x1024-dark.png` | 通过 | 深色纸张图形、浅绿色主按钮与大标题可辨；页头导航完整。 |
| `docs/testing/screenshots/projects-768x1024-dark.png` | P2 · T-P2-01 | 相同窄卡片问题；暗底正文、标签和搜索框仍可辨认。 |
| `docs/testing/screenshots/project-detail-768x1024-dark.png` | 通过 | 正文和标题层级清楚；标签、返回链接和页脚保持可辨。 |
| `docs/testing/screenshots/blog-768x1024-dark.png` | 通过 · T-P2-02关闭 | 深色摘要改为可读纯文本，单元格内容以“·”分隔，未再出现 Mermaid 源文本。 |
| `docs/testing/screenshots/article-detail-768x1024-dark.png` | 通过 | 图形保留浅色绘图区，节点文字可读；周围正文使用深色主题，未相互覆盖。 |
| `docs/testing/screenshots/dashboard-768x1024-dark.png` | 通过 | 数字、任务状态和练习按钮分层清楚；深色卡片边界可见。 |
| `docs/testing/screenshots/knowledge-768x1024-dark.png` | 通过 · T-P1-01视觉关闭 | 深色分类选择框边界、标签与全部分类可辨；下方列表与收藏按钮未受挤压。 |
| `docs/testing/screenshots/algorithms-768x1024-dark.png` | 通过 · T-P1-01视觉关闭 | 分类标签与选择框可辨，表格各列和操作图标没有覆盖。 |
| `docs/testing/screenshots/interviews-768x1024-dark.png` | 通过 · T-P1-01视觉关闭 | 分类选择与其他筛选清楚，空状态和导入按钮仍处于可见区域。 |
| `docs/testing/screenshots/markdown-editor-768x1024-dark.png` | 通过 | 源文本语法色与预览正文可辨，代码面板和清单有清楚边界。 |
| `docs/testing/screenshots/active-recall-768x1024-dark.png` | 通过 · T-P2-04关闭 | 浅绿色按钮中的显示答案和 Space 均为深色清晰文字，题目与编辑区层级正常。 |
| `docs/testing/screenshots/answer-revealed-768x1024-dark.png` | 通过 · 修复后复验 | 深色隐藏答案按钮的主文案和 Space 均可辨，参考答案与评价颜色保持可读。 |
| `docs/testing/screenshots/reviews-768x1024-dark.png` | 通过 | 空状态说明与操作按钮清楚，选中标签可区分。 |
| `docs/testing/screenshots/ocr-upload-768x1024-dark.png` | 通过 · 旧CTA裁切已关闭 | 浅绿色上传按钮、文件状态和校对与拆分按钮完整；没有出现旧图的右侧裁切。 |
| `docs/testing/screenshots/ocr-correction-768x1024-dark.png` | P2 · T-P2-03 | 白色原稿与深色编辑器能对照；原稿细字仍需放大，保存和替换区域未重叠。 |
| `docs/testing/screenshots/import-preview-768x1024-dark.png` | 通过 | 深色输入框与固定确认栏有边界；待入库数量和确认按钮完整。 |
| `docs/testing/screenshots/long-plans-768x1024-dark.png` | 通过 | 卡片边界、状态和进度值可辨，编辑/删除图标没有覆盖标题。 |
| `docs/testing/screenshots/short-plans-768x1024-dark.png` | 通过 | 空状态图标、标题、描述及创建按钮清楚。 |
| `docs/testing/screenshots/tasks-768x1024-dark.png` | 通过 | 状态选择与操作图标可辨，没有宽屏布局挤压任务标题的现象。 |
| `docs/testing/screenshots/calendar-768x1024-dark.png` | 通过 | 当前日期高亮和非本月日期层级可区分；无事件状态不能证明繁忙日程的布局。 |
| `docs/testing/screenshots/analytics-768x1024-dark.png` | 通过 | 数字与热力图图例可辨；首屏未覆盖所有下方图表，未据此声称全图表视觉验收。 |
| `docs/testing/screenshots/admin-768x1024-dark.png` | 通过 | 字段标签、已填文字和保存设置按钮可辨；浏览器原生文件控件的英文不是内容截断。 |
| `docs/testing/screenshots/privacy-768x1024-dark.png` | 通过 | 勾选状态与模块说明可辨；截图只能证明显示状态，不能证明服务器权限执行。 |
| `docs/testing/screenshots/files-768x1024-dark.png` | 通过 | 暗色表格列对齐，私有状态和操作图标可辨；未出现横向内容裁切。 |
| `docs/testing/screenshots/login-768x1024-dark.png` | 通过 | 输入边界、标签和主按钮可辨；截图未包含密码或会话数据。 |
| `docs/testing/screenshots/command-search-768x1024-dark.png` | 通过 | 遮罩与对话框层级清楚，选中项有独立背景；截图为未输入查询的初始菜单。 |

## 明确边界

1. 这52张是固定视口截图，不是整页长截图。图表后半部分、文章下半部、更多草稿和较长权限列表仍可能在首屏下方；正常滚动边界不被当作内容丢失，未看到的区域也不写成通过。
2. 该审阅检查静态布局、可见文字、主要控件是否出现、主题层级和内部裁切。它不验证触摸/键盘/读屏焦点、缩放后的原稿、弹出选择框全部选项、菜单打开状态、主题切换动画、按钮请求成功或服务器权限。分类入口的行为证据已另附真实浏览器结果；其他控件未据截图扩展成交互通过。
3. `command-search`图片只展示未输入查询时的管理操作组；不能据此声称视觉验证了有查询时的内容类型分组、匿名隔离或键盘导航。
4. 数据来自原创建演示材料和真实OCR任务。部分页面是空状态或零统计；不把空状态说成已有个人记录，也不把这组小数据截图当成1000题性能证明。大数据浏览器性能另见[BROWSER_PERFORMANCE_REPORT.md](BROWSER_PERFORMANCE_REPORT.md)。
5. 该报告没有测量WCAG对比度数值、物理触控目标尺寸、帧率、LCP或INP；没有把模拟窗口尺寸称为真实平板硬件验收。OCR语义准确率、后台权限和备份恢复分别由对应功能测试报告提供。
6. 若构建或截图被后续替换，受影响文件必须重新打开检查。以下保留首次发现P1时的六个文件指纹，以区分“发现问题的原图”和“修复后的复验图”。

## P1原图指纹与复验记录

| 首次发现文件 | 初次检查SHA-256 |
|---|---|
| knowledge-768x1024-light.png | `db909929e0c0f63bff2f4ccffd89d0959d4e958d3ea9ff061e1c492a36f5cabe` |
| knowledge-768x1024-dark.png | `0ed4a4c1e8d2804c353c5a5545ff3e73a1207d9d5a0dcedb6573102381d68753` |
| algorithms-768x1024-light.png | `c6464f4429bdf103c2ecde90289c4afd2d4b86c50c3861de6a109a841c54370c` |
| algorithms-768x1024-dark.png | `143d74e6fe502cd692b207b317cea1fec9b75e72848ee02b18b88a3e545b12d9` |
| interviews-768x1024-light.png | `ba4302c1013a56718560f81f18ae26fd2057890d30959eadf4dddbd863289b46` |
| interviews-768x1024-dark.png | `a19792b590bb2aba78c7206038936250054a11b7668f6474e0031c2e2711f68b` |

复验状态：6张分类入口替换图已全部逐张查看，视觉问题已关闭；另复看博客摘要2图、主动回忆及显示答案4图，共12张。分类行为已以1/1真实浏览器用例通过完整闭环，原始JSON的SHA与精简脱敏结果保存在[tablet-category-results.json](tablet-category-results.json)。下表为实际打开的最终文件指纹。

| 最终替换文件 | 复验SHA-256 |
|---|---|
| knowledge-768x1024-light.png | `7887f80e05a81e87d2b2d5f87d2a916b86a390be85058e70bc8d7d65d77779ea` |
| knowledge-768x1024-dark.png | `0e2187a9717be5a9b94ff77c5241f6675ee928f7f3406c8a7273a686b8c8e795` |
| algorithms-768x1024-light.png | `f6230d5d4d2986004ef1c6402b40d0cffbc5aa6b0933430df6f18fb919c8fe6a` |
| algorithms-768x1024-dark.png | `a7a4984488b6306dc0f4af1ef6384bc88aa0e00241a7ca07ad65433b8d160c41` |
| interviews-768x1024-light.png | `904f0c364fbf39fdaac162b91e3d9691bb009943a3ba22f91cda09b0d186b1fd` |
| interviews-768x1024-dark.png | `db7360694b6c42f5a833fda28969ed20996af286b23fe27742cc9616fc369e06` |
| blog-768x1024-light.png | `476f25cb110256a219f0103aeffe28ff616aa39ed7891acb421980df53743d50` |
| blog-768x1024-dark.png | `dd8a8ece6112fab1f4cc38d1dd1665223d87a764e238339f64de9713bf36c850` |
| active-recall-768x1024-light.png | `dee35022d36fe987bb9e46dc5a47d3a533656aa2b8234d2f46acac200ed46c3c` |
| active-recall-768x1024-dark.png | `08228d5e989d98293d2f45c2183c2141e11b4ac05f7c9ecd83794854fa542179` |
| answer-revealed-768x1024-light.png | `72763d804e1942dd96ce1236f1e3d734e5b82110c6bbcce8b5656a29f66932ae` |
| answer-revealed-768x1024-dark.png | `943a5479ab15cae676e9fdfd1a2ad51c26432a3477d1f21fa3daf748b886401f` |
