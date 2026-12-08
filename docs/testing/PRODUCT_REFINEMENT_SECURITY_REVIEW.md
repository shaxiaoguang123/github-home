# 产品升级：独立权限、发布预览与 CI 复审

复审日期：2026-12-08。后端实现已提交到 `cab12d84302f24c2cac36a172ae6ce0682d5b7a5`；本记录对应该提交加本轮尚在整合的前端与 CI 工作树。最终固定 SHA 及远端运行状态以 `REGRESSION_REPORT.md` 和最终验收报告为准。

本轮由后端实现负责人检查另一实现负责人的发布、匿名预览、恢复界面及 CI 配置。后端部分同时复核现有权限合同和已运行的真实 SQLite 回归。这里的组件测试使用替代网络响应，明确不代替真实浏览器、真实服务和远端 CI 的最终验收。

## 复审发现与处理

| 编号 | 检查证据与问题 | 实际处理 | 当前验收状态 |
|---|---|---|---|
| SEC-R01 | 干净编辑器通过 `prepare` 读取新版本后未更新缓存，发布检查得到新 version、草稿仍为旧 version，“重新检查”无法解除 stale | `Content.tsx` 将准备结果写入 `content-detail` 缓存，由 `useContentDraft` 根据 dirty 状态采用新版本或标记冲突 | 实际挂载 `ContentEditor + QueryClient + useContentDraft`，旧 v1 检查后采用 v2，并以 v2 发出发布请求；通过 |
| SEC-R02 | 匿名附件使用真实 API href，仅普通点击拦截，辅助点击或新窗口可能使用管理员 Cookie；query/hash 未覆盖 | `Renderer.tsx` 匿名本地附件改为按钮，实际下载只来自省略凭据的 fetch 与 blob URL | 无 API href；中键不发请求；query/hash 规范化；404 不回退管理员读取；通过 |
| SEC-R03 | 仅匹配 `/api/` 开头会漏掉同源绝对 URL、协议相对 URL；图片分支曾继续生成“查看原图”认证链接 | `AnonymousReadContext.tsx:anonymousApiPath` 用 `new URL` 比较 origin；`anonymousFilePath` 只接受文件下载 pathname；匿名图片与链接均复用该判定 | 两种同源 URL 的图片和附件通过；其他私有 API 不跳转；非同源 URL 保持普通外部引用，不自动下载、不改写为本地 API；通过 |
| SEC-R04 | 重新检查失败时可能继续显示旧检查结果；返回的 content ID 没有与当前内容核对 | `PublicationPanel.inspect` 清除旧检查并验证 ID；`publish` 检查错误、ID、版本和依赖阻断项 | 成功检查后的再次失败不能继续发布；错误 ID 无发布按钮和写请求；通过 |
| CI-R01 | CI 拆分后 quality、ocr 两个 job 未显式安装中文字体，但 `materials` fixture 在非 OCR 测试中也会执行，缺少字体直接抛异常 | 实现负责人为 quality 补 `fonts-noto-cjk`，ocr 补 `fonts-noto-cjk libgl1` | 已重新读取工作流确认依赖声明；YAML 解析通过。没有将此项描述为已经发生或已经修复的远端红灯 |

以上是本轮独立复审编号，不重新计算为旧审查报告的 31 项问题。SEC-R02/03 影响预览身份的可信度；未据此认定后端匿名访问权限失守。

## 权限与版本合同复核

### 正文、图片与附件预览

`PublicationPanel.tsx:VisitorPreview` 直接访问 `/api/public/content/{id}`，明确使用 `credentials: "omit"` 和 `cache: "no-store"`。失败展示错误，不读取管理员正文替代。匿名阅读上下文覆盖实际 Markdown 渲染器；图片仅使用匿名请求成功后产生的 blob URL，并在卸载时撤销。404 或非 `image/*` 响应不会生成 `<img src="/api/files/...">`。

`anonymousApiPath` 接受当前 origin 的 API 路径，剥离 query/hash 后再按文件下载路径校验。相对、同源绝对、同源协议相对链接都经过相同流程。非同源 URL 不发送本地下载请求，外部图片仍遵循既有“不自动加载”的行为。其他私有 API 链接在匿名预览中不给浏览器直接导航目标。

发布检查中，未授权附件需要逐项选择。检查结果发生错误、内容 ID 不符、版本过期或仍有阻断附件时，不能继续发布。父编辑器准备保存与内容版本仍由现有草稿冲突逻辑负责，没有用发布界面覆盖并发草稿。

### 后端授权

复核位置：`backend/app/content.py:publication_dependencies/authorize_publication_files`、`backend/app/files.py:download_file`、`backend/app/auth.py:require_admin`。

- 发布检查及授权继承管理员依赖；写入同时需要 CSRF。
- 依赖检查使用公共投影，只包含正文、公开字段、项目封面/图库与明确附件引用，不把私人答案、私人笔记和项目技术档案加入快捷授权清单。
- 授权先取得 SQLite 写事务并核对版本；无关附件、缺失文件、原始导入文件使整批失败。选中项全部验证后才写入。
- 当前内容授权只设置文件标志和当前 `AttachmentReference.public`，不创建全局 `PublicFileReuse`。
- 匿名下载仍检查文件授权、有效公开引用、内容未删除、`public/published`、模块开关及实际公共字段引用。撤销引用后，其他未授权内容不能借同一文件自动公开。
- 现有文件管理中的明确全局授权继续兼容；不能声称这条历史能力已被删除。

实际 SQLite 回归包括拒绝匿名访问、拒绝无 CSRF 请求、409 版本冲突、整批回滚、私人字段不进公开依赖、原件保持私有、移除引用后匿名 404。详见 `backend/tests/test_product_refinement.py` 和 `PRODUCT_REFINEMENT_BACKEND.md`。

### 恢复与历史兼容

`RestoreContentDialog` 默认不勾选重新公开；按钮与说明写明私有草稿。只有原本已公开发布的内容出现重新公开选项，后端仍重复验证这一条件。单项和批量恢复默认 `private/draft`，显式 `republish=true` 才恢复原有公开状态。

旧公开 note 保留原 URL 和兼容编辑行为，新直接公开笔记被拒绝，独立 article 快照不会因源笔记后续修改而变化。这是明确的兼容边界；本轮没有自动迁移历史公开笔记，也没有据此声称所有旧内容已经快照化。没有数据库列变更，原有迁移 head 保持 `0019_citations`。

## 组件测试结果

文件：`frontend/src/test/refinement-publication.test.tsx`。

工具链：Node **22.23.5**、pnpm **10.11.0**，使用仓库锁定依赖。最终本专项 **12 passed / 0 failed**，Vitest 运行总耗时 **3.91s**；单文件 ESLint 与格式检查通过。

覆盖内容：

1. 匿名正文、图片请求均省略 Cookie，图片仅渲染 blob。
2. 图片 404 不产生认证回退。
3. 图片响应 MIME 不正确时不产生认证回退。
4. 正文 404 不替换为管理员正文。
5. 附件 query/hash、辅助点击与私有 API 链接。
6. 同源绝对 URL 的图片和附件。
7. 同源协议相对 URL 的图片和附件。
8. 非同源 API 形状的 URL 不被误下载或改写成本地 API。
9. 再次检查失败时旧成功检查不可继续使用。
10. 内容 ID 不一致时阻止发布。
11. 实际编辑器刷新服务端版本后可继续以新版本发布。
12. 恢复默认私有与明确重新公开选择。

开发记录保留在独立证据目录 `refinement-work/backend/`：`vitest-publication-round2.log` 为最初 9 项通过；`vitest-publication-url-round2.log` 为最终 12 项通过。中间一次 10/12 的失败来自测试清理顺序：jsdom 的 blob URL 方法在图片 effect 卸载前被恢复；已让 cleanup 先执行，保留全部业务断言。更早一次 8/9 是测试库无 `fireEvent.auxClick` 帮助方法，改为实际分发 `MouseEvent("auxclick")`。这些测试代码问题不被描述为产品故障，也不掩盖其他套件的失败。

## CI 只读复审

读取了 `.github/workflows/ci.yml`、`.github/workflows/ocr.yml`、`frontend/playwright.config.ts`、`scripts/e2e_server.py`、`frontend/e2e/helpers.ts`、`backend/tests/conftest.py`、迁移测试和外部模型 opt-in 用例。

| 项目 | 当前配置与核验 |
|---|---|
| 触发分支 | push 明确包含 `codex/margin-import-engine`、`codex/margin-product-refinement`；PR 与手动运行入口保留 |
| 文档提交 | `docs/**` 和 Markdown-only 修改跳过昂贵流水线；不是固定 SHA 实际运行通过的证据 |
| 权限 | 工作流声明 `contents: read`，没有新增仓库写入权限、自动合并或部署步骤 |
| 工具链 | Python 3.12、`.nvmrc` Node 22、pnpm 10.11.0；`uv sync --locked`、`pnpm install --frozen-lockfile` |
| 质量门 | Ruff、非 OCR pytest、类型检查、ESLint、Vitest、生产构建；OCR 独立 job |
| 数据隔离 | pytest 使用临时目录，每例重建真实 SQLite；Playwright 两个 job 使用各自运行器，主服务和 legacy 服务各用固定的可丢弃目录并显式指定 DATABASE_URL |
| 清理保护 | `e2e_server.py` 拒绝 data 根目录或目标目录的符号链接，仅清理指定 E2E 服务目录 |
| 浏览器执行 | 下载同次 quality job 的生产构建；Playwright 自行启动服务、禁止复用已有服务；单 worker，避免同一数据库并行写入 |
| 分套件 | `flows` 不包含 `visual.spec.ts`，visual job 仅执行该文件；外部模型专项保持显式 opt-in |
| 证据保留 | 后端与 OCR JUnit、浏览器报告/截图/trace 使用 always 上传；没有把用户数据库或凭据文件加入上传路径 |

通过 YAML 实际解析检查了分支、权限、job 依赖、字体和锁定安装声明。另在隔离证据目录执行两个真实 Playwright 收集命令：

```bash
E2E_SUITE=flows E2E_EVIDENCE_DIR=/tmp/ci-review/flows pnpm --dir frontend exec playwright test --list
E2E_SUITE=visual E2E_EVIDENCE_DIR=/tmp/ci-review/visual pnpm --dir frontend exec playwright test e2e/visual.spec.ts --list
```

实际收集为 **flows 140 tests / 36 files**、**visual 13 tests / 1 file**，两组文件没有交集。对应证据为 `ci-flows-collection.log` 与 `ci-visual-collection.log`。收集成功只证明配置和套件选择可用，不代表这 153 项已经运行通过；真实执行结果由主回归记录覆盖。

仍须使用最终推送 Commit 的 GitHub Actions 运行结果验收远端 CI。本复审没有验证仓库分支保护/required checks 配置，也没有将其他分支或旧提交的绿灯算作本次通过。E2E 在单次 job 内共享测试数据库，不能把按 job 隔离描述成每个浏览器用例独立数据库；业务间数据污染仍以完整套件的实际回归判定。

## 复审结论

本轮发现的发布检查、匿名身份和字体依赖问题已经由实现负责人修改，并按以上范围复核。12 项组件回归通过，真实后端权限回归已记录。当前范围没有继续发现新的阻断性权限缺陷；最终验收仍需合并固定 SHA 的完整前后端测试、真实浏览器结果和 GitHub Actions 状态，不以本专项通过替代整体完成。
