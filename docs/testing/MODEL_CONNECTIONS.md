# 模型连接改版

2026-12-02。工作台的「模型服务」支持新建连接、复用凭据、选模和实测。原「设置与管理 → AI 与提示词」会打开同一页面。

## 产品依据

| 项目 | 官方流程 | Margin 的选择 |
| --- | --- | --- |
| Cherry Studio | 选服务商，使用预填地址，获取模型列表，可用一个对话模型发起检测。[官方文档](https://cherryai.com/docs/zh-cn/pre-basic/providers/) | 预设协议和 Base URL，可在同一屏输入 API Key 和模型 ID。 |
| Open WebUI | 连接验证访问模型目录，部分兼容服务需要手填模型标识。[官方文档](https://docs.openwebui.com/getting-started/quick-start/connect-a-provider/starting-with-openai-compatible/) | 目录失败保留表单和手填入口，文本测试单独显示结果。 |
| Dify | 共享服务商凭据，自定义模型按行配置，工作区另设任务默认模型。[官方文档与配置界面](https://docs.dify.ai/en/cloud/use-dify/workspace/model-providers) | 同一服务可添加多个模型，已绑定的用途显示在模型行。 |

## 浏览器验收

旧页将手动添加藏在配置来源中，字段边框与背景对比度在浅色和深色分别为 1.25:1 和 1.38:1。新版给连接独立页面。实际 Chromium 检查了 1920×1080、1440×900、1366×768、768×1024 和 390×844，各有浅色与深色。

- 五种视口均可在首屏看到 Base URL、API Key、模型 ID 和保存按钮。390×844 中三个输入框的顶缘分别位于 372、463、554 px，按钮底缘为 770 px。
- 输入文字为 16 px，浅色、深色文本对比度分别为 14.94:1、14.23:1。输入框边界对比分别为 3.41:1、4.61:1。1440、768、390 两种主题共六次对表单的 axe WCAG A/AA 检查均未报违规。
- 浏览器与 FastAPI 使用独立 SQLite。测试 HTTP 服务要求正确的 Bearer 值后才返回目录与文本。覆盖错密钥后原地修正、保存、同连接复用、目录不可用时手填带斜线的 ID，以及刷新后保留验证结果。所有本地截图均使用空字段或测试数据。

## 真实供应商与凭据

指定的 api2 用直填模式进行了单独实测。服务端在临时工作区完成目录读取、保存和后台文本请求，读到 14 个模型 ID，选定模型一次文本测试通过，记录用量 99 tokens。其余协议用各自 SDK 和本机 HTTP 服务验证。原始密钥、私有 URL 和原始流量均未进入本报告。

备份和还原验证使用实际 CLI、SQLite 和独立 worker。同工作区恢复可继续使用原凭据。跨工作区恢复能识别缺少密钥，并允许重新绑定。存储与回退说明见[API 契约](../architecture/API_CONTRACT.md)。

## 自动化回归

- `uv run pytest -q backend/tests` 通过 229 项，含 CPU OCR。最后补充过时凭据检查后，凭据、服务商和流式探针专项 22 项通过。后端 Ruff 通过。
- 前端 TypeScript、ESLint、生产构建通过，Vitest 通过 63 项。
- 用 Playwright 随附的 Chromium 在真实服务上运行 `model_setup`、`next_stream_probe`、`v2_library_studio`、`product_workbench` 和 `next_editor`，21 项全部通过。此前指定系统 Chrome 的一次运行中，两个用例的浏览器进程中途关闭，整组复跑保留了原断言。
- 修复上一轮 PR 在 390px 浅色主题出现的放弃编辑后草稿恢复问题。使用可控时钟让延迟自动保存恰好在放弃后触发，修前可复现，修后通过；原有桌面、手机明暗用例也已通过。
