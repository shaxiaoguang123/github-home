# 产品升级：后端合同、回归与性能证据

开发基线：`33b1d54ede5ab4ba86ab07123435e175ac22e960`，审查基线为 `eda375ab937b6c7290bf2272ba3547580585f686`。两者之间的 7 个提交没有修改后端业务实现；本轮对照了审查报告的完整后端记录、ZIP 中 `BACKEND_AUDIT.md`、`independent-probes.json`、`probe_backend.py`、模型映射以及当前源码。

这里记录开发过程与接口合同。最终固定 SHA 的质量门结果以 `REGRESSION_REPORT.md` 和最终验收报告为准，不把带未提交修改的开发结果称为该基线提交本身通过。

## 问题与实现

| 编号 | 最新基线状态 | 修改 | 回归条件 |
|---|---|---|---|
| MAN-01 | 仍存在：删除行不在 FTS 中，回收站却用 FTS | `content.py:content_search_condition/content_statement` 在回收站使用持久字段和版本答案关系检索；普通列表继续使用 FTS | 中文单字/两字/三字、英文、C++、版本答案；删除后可查，恢复后回归普通索引 |
| BE-01 | 仍存在：仅校验列表容器 | `settings.py:SettingsPatch` 校验模块枚举、成员类型、空值和边界；`common.py:get_settings` 对旧坏值做只读安全投影 | 非法字典/列表/null/数字/未知模块 422，配置不变化；旧坏配置公开读取 200 且数据库不被读取过程重写 |
| BE-02 | 仍存在：循环内部 ValidationError 成为 500 | `schemas.py:BatchChanges` 在请求边界类型化；`content.py:batch_contents` 仅使用经验证的修改 | 非法状态/标签/布尔/分类 422；第二条业务拒绝时第一条修改整体回滚；合法分类清空可用 |
| BE-03 | 仍存在：空白标题穿过外层 min_length | `admin.py:QuestionConversion/SummaryIn` 使用相同非空标题规则，正文/答案有界、拒绝未知字段 | 空串/纯空白/换行 422，不创建题目、不写关联；合法转换标题去首尾空白并写关联 |
| BE-04 | 仍存在：逐行读取状态、复习卡和分类 | `content.py:list_content_data/content_view` 批量读取映射；`ContentListItem` 为可选摘要 DTO；`aliases.py` 共用优化 | 30 和 200 题含认证均 7 次 SQL；摘要不返回答案/个人编辑字段；单项详情仍完整 |
| BE-05 | 仍存在：恢复已公开内容立即重新公开 | 单项和批量恢复默认 `private/draft`；只有明确 `republish=true` 且原本已公开发布才恢复原发布；文件夹恢复也为私有草稿 | 公开 200 → 删除 404 → 默认恢复仍 404；显式恢复发布才 200；私人内容不能借恢复公开 |
| BE-06 | 旧直接公开笔记与独立快照并存 | 新笔记/私人笔记拒绝直接 public；新发布使用现有独立 article 快照；既有公开 note 不自动迁移、不改变原 URL，继续允许兼容编辑并标识 `legacy_public_note` | 新直接发布 422；历史 note URL 继续可读；私有源后续修改不覆盖另存文章；旧公开笔记是明确兼容路径，尚未强行迁移 |
| MAN-02 | 仍存在：内容发布与附件授权割裂 | 新增内容级发布依赖检查和逐项授权 API，仅检查公开投影；原始导入文件禁止快捷公开 | 私人笔记/私人答案的链接不出现在检查清单；版本冲突 409；整批校验后提交；图片匿名下载仍要求公开内容及授权引用 |
| FE-008 支撑 | 图片选择需要真实筛选分页 | `files.py:list_files` 增加受控 `kind=image`，SQL 在计数和分页前过滤 | 后上传的文档不能挤占图片页；文件名搜索、两页图片和总数一致 |

## 接口合同

### 默认安全恢复

```http
POST /api/content/{id}/restore-trash
Content-Type: application/json

{"republish": false}
```

请求体可省略，含义仍是恢复为私有草稿。批量恢复使用：

```json
{"ids":[1,2],"action":"restore","republish":false}
```

`republish=true` 需要每个待恢复记录原本就是 `public/published`。不把原本私有的内容一起公开；不同状态混合时整批拒绝并回滚。恢复记录写版本和审计；既有学习、答案和关联数据保留。

### 发布依赖与内容级附件授权

```http
GET /api/content/{id}/publication-check
POST /api/content/{id}/publication-files
```

检查返回：`content_id`、`version`、`published`、`public_url`、`attachments`、`warnings`、`blockers`。附件包含 `id/original_name/mime_type/is_public/is_import_source/available/can_publish/reason`。

`is_public` 指当前内容引用已经具备授权，不仅仅是附件全局标志。检查只取公开字段、项目封面/图库和显式附件，不读取项目私有证据或私人答案。实际文件缺失会标为不可用。

授权请求：

```json
{"attachment_ids":[3,5],"version":4}
```

整个选择先校验：须属于当前版本的公开投影、文件可用、不是原始导入资料。内容版本改变返回 409；夹带无关/私人/原始文件返回 422，其他附件也不授权。成功仅设置当前内容的引用授权，不增加全局 `PublicFileReuse`，因此复制链接到另一条内容不会自动获得新授权。`ImportJob.attachment_id` 原始资料无法通过此快捷入口公开，需要另行上传整理后的公开文件。

内容保持私有、模块关闭、引用被删除或文件权限撤销时，匿名下载继续 404。前端匿名预览仍须真实省略认证 Cookie，不能用管理员可见的图片来替代。

### 列表摘要

`GET /api/content?view=summary` 与领域别名如 `/api/questions?view=summary` 返回 `ContentListItem`。默认 `view=full` 保留旧客户端合同，full 同样消除了本轮 N+1。

摘要保留标题、分类/标签、排序、个人状态、复习到期、发布状态、版本、时间和有限项目/面试元数据，题干至多 320 字；不会返回完整答案、独立代码、私人编辑字段。数据库也避免读取这些长编辑列。选中详情、编辑器和阅读器必须用 `GET /api/content/{id}`；不得把摘要当作完整正文保存。

## 数据兼容与隐私审查

- 没有新增或删除模型列，没有修改既有数据库文件，不需要 schema migration；从零迁移仍到 `0019_citations`。
- 旧公开 note 的内容和 URL 保持原样。这是明确保留的历史兼容路径，不能声称所有旧公开笔记已自动变为独立快照。新工作流使用独立 article。
- 原始 OCR 文件默认私有；发布检查不会扫描私人笔记和私有档案来批量授权。
- 新授权接口继承管理员会话和 CSRF 校验，并有版本检查和整批事务。
- 已有文件管理中的全局明确授权仍保持兼容。新增内容级授权不会隐式扩大成全局复用授权。
- 新接口返回的检查信息是私有接口数据；匿名状态不能取得附件名称或依赖清单。
- 公共站点继续用原有 allowlist、模块、内容状态和附件引用的联合条件。

## 执行方式与证据

环境用 `uv sync --locked` 建立，Python 3.12.16，未改变 `uv.lock`。所有测试使用独立临时 SQLite 和合成资料。

```bash
uv run ruff check backend scripts/refinement_backend_probe.py
uv run pytest backend/tests -m 'not ocr' -q --durations=10
uv run pytest backend/tests -m ocr -v --durations=10
uv run python scripts/refinement_backend_probe.py --output /tmp/refinement-backend-results.json
```

新增测试在 `backend/tests/test_product_refinement.py`，保留既有测试。历史上传权限和时区测试改为发布 article，以符合新发布入口；UTC、权限、原始源保护等断言没有删除。针对旧公开笔记的测试通过显式构造既有数据库状态继续验证兼容。

第一轮非 OCR 为 **575 passed / 1 failed / 20 deselected**，失败是旧时区测试直接新建 public note，与新策略冲突；已改为公开 article，保持全部 UTC 断言。该原始失败不被后续重跑覆盖。真实 OCR 专项 **20 passed / 577 deselected，61.52 秒**。新增回归先完成 23 项，随后补了图片筛选回归，整改专项合计 24 项。第二轮完整非 OCR 为 **577 passed / 20 deselected，225.11 秒**；Ruff 全部通过。

开发证据保留在独立工作目录 `refinement-work/backend/`：`pytest-non-ocr-round1.log`、`pytest-non-ocr-round2.log`、`pytest-ocr-round1.log`、`api-probe-round1.json` 和 `api-probe-round2.json`。探针同时记录当时 HEAD 和后端未提交文件，不能误称为某一干净提交的测试结果。最终固定 SHA 的再次运行由主回归报告记录。

## 实际性能测量与边界

探针沿用旧审查的 205 道合成题、400 字符题干、840 字符答案、同分类数据。200 条 full 列表从旧审查 804 条 SQL 降为 **7 条**；summary 同为 **7 条**。第二轮数据如下，均包括会话认证和实际 JSON 序列化：

| 页面规模 | 模式 | SQL 次数 | 响应字节 | ASGI 执行时间 |
|---|---|---:|---:|---:|
| 30 道题 | full | 7 | 57083 | 15.4ms |
| 30 道题 | summary | 7 | 25373 | 9.5ms |
| 200 道题 | full | 7 | 380325 | 23.4ms |
| 200 道题 | summary | 7 | 168925 | 20.3ms |
| 1000 篇笔记 | 元数据树 | 5 | 154241 | 33.8ms |
| 5000 篇笔记 | 元数据树 | 5 | 774241 | 142.1ms |

full 保留完整兼容数据，字节差异也包括新增兼容状态标识。summary 比当前 full 响应减少约 55.6%；前端主内容列表已请求 summary，编辑和题目详情仍单独读取完整记录。数据库避免加载长编辑列，题干在响应投影阶段截断，并未声称 SQL 只取题干前 320 字。

笔记树返回目录和笔记元数据，不包含正文。以上是云端 TestClient/ASGI 的执行结果，不能当作用户电脑、网络或浏览器渲染性能。导航实现负责人另外实际执行了 `scripts/refinement_notebook_browser.py`，其原始 JSON 位于 `refinement-work/navigation-notebooks-{before,after}/results.json`，本报告重新读取核对了这些数据。5000 篇笔记在 1440/390 视口原有 55234 个 DOM 节点、可见等待 3336/3106ms、筛选 464/481ms；当前目录每页渲染 50 条后，788 个 DOM 节点、可见等待 1020/958ms、筛选 88/87ms。搜索仍覆盖全部元数据，移动排序使用完整目录 IDs，页码写入 URL。

据这两组测量，本轮保留现有元数据树 API，以前端有界分页解决实际渲染瓶颈，没有新增后端树分页或虚拟列表依赖。浏览器数字来自 Vite 开发模式、预热后的导航，不是生产首屏性能承诺。

探针同时从运行时路由读取权限依赖，逐个匿名请求：**264 个私有 method-path 全部 401**。新库 SQLite 配置保持 `foreign_keys=1`、`journal_mode=wal`、`busy_timeout=15000`。详细机器可读结果由 `scripts/refinement_backend_probe.py` 生成，最终提交对应的结果单独保存。

真实外部模型没有执行。本轮 OCR 结果来自 CPU OCR/文档解析，不代表外部模型提取、整理质量或费用已验收。
