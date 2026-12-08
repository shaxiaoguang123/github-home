# Margin 产品体验升级整改台账

## 基线与边界

- 原审查：`eda375ab937b6c7290bf2272ba3547580585f686`。
- 重新获取远端后的开发基线：`33b1d54ede5ab4ba86ab07123435e175ac22e960`（2026-12-08 19:50:23 +08:00）。
- 开发分支：`codex/margin-product-refinement`；PR目标：`codex/margin-import-engine`。
- 已核对审查后7个提交；改动11文件，主要为CI服务启动、导入用例唯一名称、友好错误断言和实验记录。应用核心实现未因此变化。
- 保留题库/笔记/面试事件/复习历史的不同职责；私有源和公开文章快照独立；不引入新数据库或Agent平台。
- 原报告31项由19项实际确认、3项源码/性能风险、8项产品建议、1项语义候选组成；不能统一计为已复现Bug。
- 本台账按实际实施和验证更新。没有测试结果的条目不得标记验收通过。

## 审查后提交复核

| SHA | 变化 | 对旧问题的影响 |
|---|---|---|
|67a4577|记录未完成FAQ回归|实验记录，不改变产品|
|6fd46fa|锚点审核桌面/手机截图|增加测试证据|
|78b29d7|低并发FAQ回归|实验记录|
|fc57337|CI增加legacy服务；隔离名称；OCR友好错误断言|TEST-01部分修复；仍有旧重试按钮/光标定位；BR-01分支白名单未改|
|88bdcca|独立来源回归记录|实验记录|
|bef7c53|pilot开启semantic_duplicates|与导入UI选项一致|
|33b1d54|语义审核smoke记录|实验记录|

## 完整记录

### MAN-01 · 题库回收站与搜索 · P2

- 证据性质：已复现或确认
- 基线状态：仍存在；实施与验收中
- 复现步骤：创建标题包含线程池的合成题并保存；搜索线程池确认可见。；选中该题，移至回收站并确认。；保留搜索词进入回收站，观察空结果；清除搜索词，题目重新出现。；用相同管理员请求带deleted=true的列表，分别带q=线程池和不带q比较；随后恢复题目并重新读取。
- 源码定位（基线，最终以修改文件为准）：backend/app/content.py:92-99 index_content；backend/app/content.py:154-168 content_search_condition；backend/app/content.py:446-455 list query
- 计划修改：为deleted=true选择覆盖删除记录的搜索策略，例如授权后的标题/正文检索或独立回收站索引；不要简单把已删除记录重新暴露给默认/公开检索。保留可见的筛选清除入口。
- 实际修改文件：实施后补充。
- 测试方式与标准：中文3字及更长关键词、英文关键词均能在回收站找到匹配项。；活跃列表和匿名公开接口仍排除删除项。；从带搜索的列表删除、回收站查找、恢复、刷新形成完整回归；批量删除和恢复同样适用。
- 验收结果：待执行，不能据源码改动推断通过。

### MAN-02 · 项目发布与附件权限 · P2

- 证据性质：已复现或确认
- 基线状态：仍存在；实施与验收中
- 复现步骤：创建合成项目，在Markdown编辑器中上传chinese.png，保存为已发布、公开。；在登录编辑器预览确认图片正常。；打开无会话的独立浏览器访问项目详情，检查图片及下载响应。；进入文件与附件，明确勾选该图片公开授权，再刷新匿名详情。
- 源码定位（基线，最终以修改文件为准）：frontend/src/pages/Content.tsx:1650-1665 发布状态与权限；frontend/src/pages/Content.tsx:1739-1811 文章/项目附加字段；frontend/src/pages/Admin.tsx:1819-1840 附件公开授权；backend/app/files.py:230-248 download_file
- 计划修改：建立发布依赖清单与真正匿名预览，提示未授权附件并逐项确认；允许保留私有原件、生成公开副本。不得为消除破图而自动公开所有附件，尤其不能公开包含其他题目或面试信息的整份原始资料。
- 实际修改文件：实施后补充。
- 测试方式与标准：包含正文图、封面、图库的项目发布前明确提示所有不可公开引用的附件。；用户选择的公开图在匿名详情正常加载，未选择的原始资料仍404。；撤销内容公开或附件授权后匿名请求再次受限；已登录预览有清楚的权限状态。
- 验收结果：待执行，不能据源码改动推断通过。

### FE-001 · 面试回顾 · P2

- 证据性质：已复现或确认
- 基线状态：仍存在；实施与验收中
- 复现步骤：进入笔记→我的文档→新建文档；弹窗只有名称；关闭后展开导入、导出与回收站；点击复盘回收站；点击新建面试总结，可创建完整结构化interview
- 源码定位（基线，最终以修改文件为准）：frontend/src/pages/Notebooks.tsx；frontend/src/pages/Notebooks.tsx；backend/app/notebooks.py
- 计划修改：新建模板包含普通笔记/算法记录/面试回顾；增加固定面试视图和命令入口。
- 实际修改文件：实施后补充。
- 测试方式与标准：新用户从正常导航完成面试记录，不经过回收站。；保留既有interview ID、关系与私有默认。
- 验收结果：待执行，不能据源码改动推断通过。

### FE-002 · 题库 · P2

- 证据性质：已复现或确认
- 基线状态：仍存在；实施与验收中
- 复现步骤：准备含personal_notes、code、答案各字段和两种关系的题；侧详情展开私人笔记、代码、知识引用；点击全屏查看，等待题目标题与答案正文可见
- 源码定位（基线，最终以修改文件为准）：frontend/src/pages/Question.tsx；frontend/src/pages/Content.tsx
- 计划修改：复用QuestionReader，布局仅控制折叠和位置。
- 实际修改文件：实施后补充。
- 测试方式与标准：侧详情与全屏可读取同一私人笔记、代码与关系。；原理/追问等保持当前AnswerLibrary版本语义，不重复建字段。
- 验收结果：待执行，不能据源码改动推断通过。

### FE-003 · 题库 · P2

- 证据性质：已复现或确认
- 基线状态：仍存在；实施与验收中
- 复现步骤：打开题库?q=RAII&item=3；全屏查看→编辑题目；点击编辑器返回
- 源码定位（基线，最终以修改文件为准）：frontend/src/pages/Question.tsx；frontend/src/pages/Content.tsx；frontend/src/lib/collectionRoute.ts
- 计划修改：统一return-context类型、从全屏转传原集合URL。
- 实际修改文件：实施后补充。
- 测试方式与标准：筛选集合→全屏→编辑→返回保留q/item/page/category。；独立深链有安全的默认返回路径。
- 验收结果：待执行，不能据源码改动推断通过。

### FE-004 · 笔记 · P2

- 证据性质：已复现或确认
- 基线状态：仍存在；实施与验收中
- 复现步骤：输入Alpha后仅1项；打开笔记；点击编辑器返回
- 源码定位（基线，最终以修改文件为准）：frontend/src/pages/Notebooks.tsx；frontend/src/pages/Notebooks.tsx；frontend/src/pages/Notebooks.tsx
- 计划修改：q/folder/recent/sort统一存URL，临时滚动位置单独保存。
- 实际修改文件：实施后补充。
- 测试方式与标准：返回、刷新、复制URL可恢复相同过滤集合。
- 验收结果：待执行，不能据源码改动推断通过。

### FE-007 · 公开博客/项目列表 · P2

- 证据性质：已复现或确认
- 基线状态：仍存在；实施与验收中
- 复现步骤：匿名/blog搜索Alpha→1篇；点击文章详情；点击返回博客文章
- 源码定位（基线，最终以修改文件为准）：frontend/src/pages/Public.tsx；frontend/src/pages/Public.tsx；frontend/src/pages/Public.tsx
- 计划修改：公开列表使用URL查询状态并传来源URL。
- 实际修改文件：实施后补充。
- 测试方式与标准：博客/项目列表返回与刷新保留q/page；匿名上下文测试。
- 验收结果：待执行，不能据源码改动推断通过。

### MAN-03 · 公开项目列表与主页摘要 · P2

- 证据性质：已复现或确认
- 基线状态：仍存在；实施与验收中
- 复现步骤：新建项目正文含标题、文字和编辑器上传生成的Markdown图片。；保存公开项目，匿名访问项目列表。；观察摘要出现 ![chinese.png](/api/files/1/download)。
- 源码定位（基线，最终以修改文件为准）：frontend/src/lib/markdownExcerpt.ts:2-59 markdownExcerpt；frontend/src/pages/Public.tsx:164-166 首页项目卡片；frontend/src/pages/Public.tsx:360-365 项目列表摘要；frontend/src/pages/Content.tsx:1781-1811 项目字段
- 计划修改：用已有Markdown解析能力生成纯文本摘要，移除图片目标并保留有意义的链接文字；为项目提供简短介绍，主页与列表统一summary优先、自动摘录兜底。
- 实际修改文件：实施后补充。
- 测试方式与标准：正文含图片、普通链接、转义符、表格、代码围栏时摘要仍为可读文字。；主页与项目列表展示同一人工摘要；摘要不包含内部下载URL或Markdown控制符。；不把代码块中的示例图片字符串误当真实附件，也不影响正文原始内容。
- 验收结果：待执行，不能据源码改动推断通过。

### VIS-01 · 学习总览、项目技术档案 · P2

- 证据性质：已复现或确认
- 基线状态：仍存在；实施与验收中
- 复现步骤：使用原仓库seed_demo及明确标识的合成资料进入总览。；分别在1440×900、768×1024、390×844观察学习活动/今日任务/继续学习卡片。；进入技术档案、选择项目，观察标题、输入框与卡片边界；深色主题复核。
- 源码定位（基线，最终以修改文件为准）：https://github.com/shaxiaoguang123/github-home/blob/eda375ab937b6c7290bf2272ba3547580585f686/frontend/src/pages/Dashboard.tsx#L101-L104；https://github.com/shaxiaoguang123/github-home/blob/eda375ab937b6c7290bf2272ba3547580585f686/frontend/src/pages/Dashboard.tsx#L211-L250；https://github.com/shaxiaoguang123/github-home/blob/eda375ab937b6c7290bf2272ba3547580585f686/frontend/src/components/ProjectDossier.tsx#L83-L112；https://github.com/shaxiaoguang123/github-home/blob/eda375ab937b6c7290bf2272ba3547580585f686/frontend/src/components/ProjectDossier.tsx#L220-L235；https://github.com/shaxiaoguang123/github-home/blob/eda375ab937b6c7290bf2272ba3547580585f686/frontend/src/styles.css#L1333-L1348；https://github.com/shaxiaoguang123/github-home/blob/eda375ab937b6c7290bf2272ba3547580585f686/frontend/src/styles.css#L5826-L5833
- 计划修改：建立轻量PanelHeader/PanelBody或显式局部class；总览与技术档案统一桌面20–24 px、手机16 px内容边距。技术档案先展示项目身份及基本说明，再分组资料/关联题/训练；长文本使用自动增高或至少6–8行编辑区。不要直接给所有.panel全局补padding，避免旧panel-head及已有表格出现双层间距。
- 实际修改文件：实施后补充。
- 测试方式与标准：7个light视口和3个dark视口卡片内容均与边框保持设计约定的16/20–24px间距。；技术档案PageHead与其他工作台页面层级一致；正文至少能看到6行或自动增高。；现有Content/Practice/Import卡片无双重内边距、裁切或横向溢出。
- 验收结果：待执行，不能据源码改动推断通过。

### A11Y-V01 · 笔记新建弹窗/通用Modal · P2

- 证据性质：已复现或确认
- 基线状态：仍存在；实施与验收中
- 复现步骤：点击“新建文档”，输入合成名称但不提交。；按Tab循环12次，确认焦点停留在名称/确定/关闭。；按Escape，等待dialog从DOM移除，再等待300ms。；检查document.activeElement；额外用Playwright to_be_focused等待3秒复核。
- 源码定位（基线，最终以修改文件为准）：https://github.com/shaxiaoguang123/github-home/blob/eda375ab937b6c7290bf2272ba3547580585f686/frontend/src/pages/Notebooks.tsx#L150-L181；https://github.com/shaxiaoguang123/github-home/blob/eda375ab937b6c7290bf2272ba3547580585f686/frontend/src/components/ui/index.tsx#L131-L155
- 计划修改：在打开动作处明确记录trigger ref并传给Modal，或统一由Modal处理初始焦点、移除竞争的原生autoFocus；关闭时只在没有另一个交互已接管焦点时恢复到该ref。保留现有Tab陷阱及Esc关闭。
- 实际修改文件：实施后补充。
- 测试方式与标准：4个已复现配置中，点关闭与按Esc均在退场结束后返回新建文档按钮。；Tab和Shift+Tab仍不逸出打开的对话框。；创建成功跳转编辑页时焦点落到新页面合理位置，不被过时trigger抢走。
- 验收结果：待执行，不能据源码改动推断通过。

### A11Y-02 · 学习日历 · P2

- 证据性质：已复现或确认
- 基线状态：仍存在；实施与验收中
- 复现步骤：打开2026年12月月视图；检查上/下月仍可点击日期的最终合成文字对比度
- 源码定位（基线，最终以修改文件为准）：frontend/src/styles.css；frontend/src/pages/Planning.tsx
- 计划修改：取消整块opacity，分别配置可验证文字与背景token，深浅色都检查。
- 实际修改文件：实施后补充。
- 测试方式与标准：桌面/手机深浅色满足日期文字对比阈值；跨月点击/键盘行为及月份区分不回归
- 验收结果：待执行，不能据源码改动推断通过。

### BE-01 · 设置与公开站点 · P2

- 证据性质：已复现或确认
- 基线状态：仍存在；实施与验收中
- 复现步骤：管理员+CSRF提交 {"home_modules":[{}]}；匿名GET公开设置
- 源码定位（基线，最终以修改文件为准）：backend/app/settings.py:173-185；backend/app/public.py:47-49
- 计划修改：类型化SettingsPatch及模块枚举；历史坏配置保守处理
- 实际修改文件：实施后补充。
- 测试方式与标准：非法dict/list/null/数字成员422；拒绝不改变配置；合法顺序正常；历史坏值不导致500
- 验收结果：待执行，不能据源码改动推断通过。

### BE-02 · 题库批量操作 · P2

- 证据性质：已复现或确认
- 基线状态：仍存在；实施与验收中
- 复现步骤：已有题目；提交action=update changes.status=not-a-status
- 源码定位（基线，最终以修改文件为准）：backend/app/content.py:716-733；backend/app/schemas.py:BatchContent
- 计划修改：专用BatchChanges或循环前校验；保留事务
- 实际修改文件：实施后补充。
- 测试方式与标准：非法字段422且整批回滚；合法批量正常
- 验收结果：待执行，不能据源码改动推断通过。

### BE-03 · 面试回顾转题库 · P2

- 证据性质：已复现或确认
- 基线状态：仍存在；实施与验收中
- 复现步骤：已有interview；提交title为三个空格
- 源码定位（基线，最终以修改文件为准）：backend/app/admin.py:33-48；backend/app/schemas.py:50-56
- 计划修改：复用nonblank约束和标准422响应
- 实际修改文件：实施后补充。
- 测试方式与标准：空白标题422且无新题目或关联写入；正常转换成功
- 验收结果：待执行，不能据源码改动推断通过。

### BE-05 · 回收站/公开发布 · P2

- 证据性质：已复现或确认
- 基线状态：仍存在；实施与验收中
- 复现步骤：公开article移入回收站；恢复；匿名GET详情
- 源码定位（基线，最终以修改文件为准）：backend/app/content.py:796-812；backend/app/notebooks.py:change_trash；backend/app/content.py:727-728；frontend/src/pages/Content.tsx:767-770
- 计划修改：统一恢复语义与发布确认
- 实际修改文件：实施后补充。
- 测试方式与标准：单条/批量/文件夹恢复公开状态一致且可预期
- 验收结果：待执行，不能据源码改动推断通过。

### BR-01 · 分支与持续集成 · P2

- 证据性质：已复现或确认
- 基线状态：仍存在；实施与验收中
- 复现步骤：读取push分支白名单；查询当前分支、PR及Actions列表。；查询eda375a的statuses和check-runs，均无结果；main的成功运行不能替代此SHA。
- 源码定位（基线，最终以修改文件为准）：.github/workflows/ci.yml:3-7
- 计划修改：更新push覆盖或使用PR触发；昂贵真实OCR/模型测试可单列，但明确触发和未执行状态。
- 实际修改文件：实施后补充。
- 测试方式与标准：新应用提交产生对应SHA的type/lint/build/test/E2E结果及证据。；失败阻止发布，跳过项与真实模型配置前提明确。
- 验收结果：待执行，不能据源码改动推断通过。

### TEST-01 · E2E质量门 · P2

- 证据性质：已复现或确认
- 基线状态：上游部分修复；需完成断言/定位/隔离并重跑完整套件
- 复现步骤：原始完整138项运行：131通过、3跳过、4失败，964.28秒；全新独立测试DB定向复跑4失败项：3通过、1失败，82.96秒；检查失败trace中的候选保留理由、编辑器正文与OCR错误输出
- 源码定位（基线，最终以修改文件为准）：frontend/e2e/import_recovery.spec.ts；frontend/e2e/v3_import.spec.ts；frontend/e2e/v3_documents.spec.ts；frontend/e2e/workspace.spec.ts；frontend/e2e/helpers.ts；backend/app/ingestion.py；backend/app/auto_import.py；backend/app/ocr_worker.py
- 计划修改：为导入测试提供每测试隔离数据或清理，准备语义无关的既有题前提；明确区分自动入库与应人工复核的分支，不简单关闭重复保护。
对异步导入等待业务状态与确切候选结果；仅看到mock收到answer不等于所有候选已完成入库。
图片测试通过确定段落边界/选择范围设置光标，先断言插入文本，再执行拖动；保留真实浏览器输入。
将D2断言改为用户可见错误状态、失败页信息和恢复动作；重新执行后续重试与人工恢复，不要求产品暴露内部异常名。
- 实际修改文件：实施后补充。
- 测试方式与标准：完整套件和定向复跑都给出一致结果，重复运行/顺序改变不因共享题库产生非预期重复候选。；图片上传期间编辑与后续拖动由确定光标和正文前置断言验证。；D2损坏PDF进入failed，有清楚提示且原数据保留，真正执行重试和人工恢复到入库，而非仅绕过文本断言。；原始131通过/3跳过/4失败和复跑3通过/1失败保留披露；在修复后完成回归前不得称E2E全绿。
- 验收结果：待执行，不能据源码改动推断通过。

### A11Y-01 · 公开布局/工作台品牌 · P2

- 证据性质：已复现或确认
- 基线状态：仍存在；实施与验收中
- 复现步骤：1440宽打开工作台；390宽打开公开主页；检查品牌链接visible text与accessible name
- 源码定位（基线，最终以修改文件为准）：frontend/src/components/Layout.tsx；frontend/src/components/Layout.tsx
- 计划修改：移除不必要的aria-label，或采用包含完整品牌名称的标签；目的地作为补充说明。
- 实际修改文件：实施后补充。
- 测试方式与标准：公开/私有布局及手机展开导航时名称包含可见品牌；axe不再报告此节点；语音/读屏抽查名称一致
- 验收结果：待执行，不能据源码改动推断通过。

### BE-04 · 题库列表 · P2

- 证据性质：源码/性能风险
- 基线状态：仍存在；实施与验收中
- 复现步骤：205合成题各400字符题干840字符答案；查询200条，统计SQLAlchemy before_cursor_execute
- 源码定位（基线，最终以修改文件为准）：backend/app/content.py:282-322；backend/app/content.py:569-575
- 计划修改：ContentListItem摘要DTO，join/批量映射，详情加载全文
- 实际修改文件：实施后补充。
- 测试方式与标准：30/200条查询数近常数，例如<=8；分页筛选状态保持；比较时间和字节
- 验收结果：待执行，不能据源码改动推断通过。

### FE-005 · 笔记 · P2

- 证据性质：源码/性能风险
- 基线状态：仍存在；实施与验收中
- 复现步骤：仅使用键盘尝试同级文档/文件夹重排序；本专项未实际执行该键盘场景。
- 源码定位（基线，最终以修改文件为准）：frontend/src/pages/Notebooks.tsx；frontend/src/pages/Notebooks.tsx；frontend/src/pages/Notebooks.tsx
- 计划修改：更多菜单提供上移/下移/首末，复用相同mutation并播报结果。
- 实际修改文件：实施后补充。
- 测试方式与标准：仅键盘完成同级排序，刷新后顺序持久化。
- 验收结果：待执行，不能据源码改动推断通过。

### FE-006 · 笔记 · P2

- 证据性质：源码/性能风险
- 基线状态：仍存在；实施与验收中
- 复现步骤：隔离样本1000/5000文档测请求/DOM/搜索输入耗时；本专项未执行该规模压测。
- 源码定位（基线，最终以修改文件为准）：frontend/src/pages/Notebooks.tsx；frontend/src/pages/Notebooks.tsx；frontend/src/pages/Notebooks.tsx；backend/app/notebooks.py
- 计划修改：按实测决定服务端搜索/按目录分页/虚拟列表，先定义设备与数据规模预算。
- 实际修改文件：实施后补充。
- 测试方式与标准：以指定设备和1000/5000文档基准验证，不从源码推断卡顿、不外推本机性能。
- 验收结果：待执行，不能据源码改动推断通过。

### BE-06 · 笔记与公开文章 · P2

- 证据性质：产品/架构建议
- 基线状态：建议有效；按实际任务边界实施并复审
- 复现步骤：检查note visibility/status可设置public/published的schema和service；比较V3 snapshot实现
- 源码定位（基线，最终以修改文件为准）：backend/app/schemas.py:ContentIn；backend/app/content.py:361-435；backend/app/public.py:58-109；backend/app/notebooks.py:127-161
- 计划修改：旧公开note迁移article并保留来源/旧URL，原文private
- 实际修改文件：实施后补充。
- 测试方式与标准：编辑原文不改变现存公开版本；发布更新明确确认且迁移不丢数据
- 验收结果：待执行，不能据源码改动推断通过。

### FE-008 · 项目 · P2

- 证据性质：产品/架构建议
- 基线状态：建议有效；按实际任务边界实施并复审
- 复现步骤：创建项目，添加封面/图库时需取得内部附件URL并手填。
- 源码定位（基线，最终以修改文件为准）：frontend/src/pages/Content.tsx
- 计划修改：图片选择器/粘贴上传/排序预览；发布前逐图查看权限。
- 实际修改文件：实施后补充。
- 测试方式与标准：不复制内部URL完成封面和3张图库照片。
- 验收结果：待执行，不能据源码改动推断通过。

### FE-009 · 前端架构 · P2

- 证据性质：产品/架构建议
- 基线状态：建议有效；按实际任务边界实施并复审
- 复现步骤：静态职责/类型/样式审查；不把文件行数直接当运行故障。
- 源码定位（基线，最终以修改文件为准）：frontend/src/pages/Content.tsx；frontend/src/lib/api.ts
- 计划修改：按真实业务边界提取严格typed hooks与共享reader；缩窄全局样式。
- 实际修改文件：实施后补充。
- 测试方式与标准：字段合同单一来源；状态流可验证；改动后核心流程回归，避免机械按行数拆文件。
- 验收结果：待执行，不能据源码改动推断通过。

### UX-V01 · 练习创建 · P2

- 证据性质：产品/架构建议
- 基线状态：建议有效；按实际任务边界实施并复审
- 复现步骤：使用仓库默认知识分类，进入主动回忆创建页面，不展开任何高级选项。；390×844和360×800记录“创建练习”的文档坐标。；滚动到按钮并检查它与底部快捷导航的关系。
- 源码定位（基线，最终以修改文件为准）：https://github.com/shaxiaoguang123/github-home/blob/eda375ab937b6c7290bf2272ba3547580585f686/frontend/src/pages/Practice.tsx#L833-L868；https://github.com/shaxiaoguang123/github-home/blob/eda375ab937b6c7290bf2272ba3547580585f686/frontend/src/pages/Practice.tsx#L968-L1029；https://github.com/shaxiaoguang123/github-home/blob/eda375ab937b6c7290bf2272ba3547580585f686/frontend/src/pages/Practice.tsx#L1094-L1103
- 计划修改：默认卡片只留练习模式、题量与知识范围摘要，并提供立即开始；范围改为有搜索的树形多选或独立抽屉；高级设置折叠。固定底部CTA若采用，必须在移动快捷导航上方分配明确位置，且不遮表单。
- 实际修改文件：实施后补充。
- 测试方式与标准：390/360默认可在首屏或一次短滚动内看到创建练习。；选择父分类/子分类、筛选、方案保存等能力仍可访问；已选范围摘要正确。；键盘/读屏能操作层级多选，固定CTA不遮底部导航或表单。
- 验收结果：待执行，不能据源码改动推断通过。

### UX-V02 · 图片导入文字校对 · P2

- 证据性质：产品/架构建议
- 基线状态：建议有效；按实际任务边界实施并复审
- 复现步骤：上传仓库混合题图片fixture，等待真实RapidOCR CPU完成，进入文字校对。；在390/360截图顶部并记录校对文本cm-content位置。；继续滚动到编辑、保存校对与拆分预览动作，确认可达。
- 源码定位（基线，最终以修改文件为准）：https://github.com/shaxiaoguang123/github-home/blob/eda375ab937b6c7290bf2272ba3547580585f686/frontend/src/pages/Import.tsx#L1391-L1406；https://github.com/shaxiaoguang123/github-home/blob/eda375ab937b6c7290bf2272ba3547580585f686/frontend/src/pages/Import.tsx#L1669-L1710；https://github.com/shaxiaoguang123/github-home/blob/eda375ab937b6c7290bf2272ba3547580585f686/frontend/src/pages/Import.tsx#L1819-L1832；https://github.com/shaxiaoguang123/github-home/blob/eda375ab937b6c7290bf2272ba3547580585f686/frontend/src/components/ImportMonitor.tsx
- 计划修改：ready状态折叠运行细节为“处理详情”，有失败或处理中再展开；窄屏以“原图/文字”分段视图切换或可折叠原图，保持当前页码和校对草稿；主动作统一为保存并预览题目。不要减少必要的原始证据和重试能力。
- 实际修改文件：实施后补充。
- 测试方式与标准：390/360可在首屏或一次短滚动内进入文本校对；原图对照可一键切换。；页面切换/展开折叠不丢未保存文字、页码和拆分配置。；处理中/失败状态仍清楚呈现进度、重试及错误，ready状态主任务突出。
- 验收结果：待执行，不能据源码改动推断通过。

### VIS-PLAN-01 · 专注与复盘 · P2

- 证据性质：产品/架构建议
- 基线状态：建议有效；按实际任务边界实施并复审
- 复现步骤：打开未开始的专注页，观察首屏；尝试关联已有题目或笔记
- 源码定位（基线，最终以修改文件为准）：frontend/src/pages/Analytics.tsx；frontend/src/pages/Analytics.tsx；frontend/src/pages/Analytics.tsx；frontend/src/styles.css；frontend/src/styles.css
- 计划修改：初始态紧凑主动作；把可选关联放可展开区域并用现有内容搜索选择器；计时开始后突出计时器。
- 实际修改文件：实施后补充。
- 测试方式与标准：360/390初始首屏可识别和触发开始专注；可仅凭标题关联/移除/替换题目或笔记；刷新恢复和暂停/继续/结束不回归；手机软键盘状态动作可达
- 验收结果：待执行，不能据源码改动推断通过。

### VIS-PLAN-03 · 学习统计/学习日历 · P2

- 证据性质：产品/架构建议
- 基线状态：建议有效；按实际任务边界实施并复审
- 复现步骤：打开桌面统计默认30天范围；对比手机月历中长任务标签与正常字号详情
- 源码定位（基线，最终以修改文件为准）：frontend/src/pages/Analytics.tsx；frontend/src/components/charts/Heatmap.tsx；frontend/src/styles.css；frontend/src/styles.css；frontend/src/pages/Planning.tsx
- 计划修改：短范围热力图与摘要/趋势共享一行并让图例邻近；手机默认周/日程视图，月历作为可选日期导航，选中日期展示正常字号任务。
- 实际修改文件：实施后补充。
- 测试方式与标准：7/30/90/365天容器均协调且统计含义不变；360/390不依赖8px文字完成选日和读任务；长标题详情可读，视图切换保留日期，所有尺寸无新增溢出
- 验收结果：待执行，不能据源码改动推断通过。

### VIS-02 · 题目全屏详情 · P3

- 证据性质：已复现或确认
- 基线状态：仍存在；实施与验收中
- 复现步骤：从题库详情选择全屏查看，或直接进入合成题目深链。；对比题库页面标题与题目详情h1；使用390×844、360×800查看顶部动作区。；读取h1计算样式并在1440桌面复核。
- 源码定位（基线，最终以修改文件为准）：https://github.com/shaxiaoguang123/github-home/blob/eda375ab937b6c7290bf2272ba3547580585f686/frontend/src/pages/Question.tsx#L36-L100；https://github.com/shaxiaoguang123/github-home/blob/eda375ab937b6c7290bf2272ba3547580585f686/frontend/src/styles.css#L1；https://github.com/shaxiaoguang123/github-home/blob/eda375ab937b6c7290bf2272ba3547580585f686/frontend/src/styles.css#L95-L108；https://github.com/shaxiaoguang123/github-home/blob/eda375ab937b6c7290bf2272ba3547580585f686/frontend/src/styles.css#L5831-L5833
- 计划修改：定义QuestionHeader：标题在桌面24–28px、手机20–24px并按内容换行；保留返回、练习及收藏等高频动作，将导出/排版/全屏放入有标签的更多菜单；统一“专注/全屏”的命名与退出入口。840px阅读宽度可以保留，不应仅为填满大屏而拉长正文。
- 实际修改文件：实施后补充。
- 测试方式与标准：桌面与390/360主标题明显高于正文一级，长标题无裁切。；手机主要操作区最多两行；更多菜单支持键盘与焦点返回。；返回题库时保留原筛选/所选项，练习及编辑链接行为不变。
- 验收结果：待执行，不能据源码改动推断通过。

### VIS-PLAN-02 · 学习任务 · P3

- 证据性质：产品/架构建议
- 基线状态：建议有效；按实际任务边界实施并复审
- 复现步骤：显示2条短任务的手机列表；观察状态选择、编辑和删除的位置
- 源码定位（基线，最终以修改文件为准）：frontend/src/styles.css；frontend/src/pages/Planning.tsx
- 计划修改：给正文和操作区明确类名，手机两行grid；状态与更多动作同排，完成动作保持可见。
- 实际修改文件：实施后补充。
- 测试方式与标准：短任务不再出现空白很大的第三行动作条；长标题/状态可正常换行；键盘和触摸目标大小不因压缩而退化
- 验收结果：待执行，不能据源码改动推断通过。

### A11Y-03 · 模型连接选择 · P3

- 证据性质：待人工判定
- 基线状态：待人工定义label/description语义并验证
- 复现步骤：打开模型服务桌面页面；比较按钮两行文字与aria-label，运行label-content-name-mismatch
- 源码定位（基线，最终以修改文件为准）：frontend/src/components/ModelSetup.tsx；frontend/src/components/ModelSetup.tsx
- 计划修改：由产品先确认标签边界；移除冗余aria-label，或用aria-labelledby/aria-describedby明确两层关系并实际读屏。
- 实际修改文件：实施后补充。
- 测试方式与标准：所有新建/已保存连接有清楚一致的标签和说明；重新扫描并保存人工语义判断，不隐藏有用说明来规避报警
- 验收结果：待执行，不能据源码改动推断通过。
