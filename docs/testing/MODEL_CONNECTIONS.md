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

## 推理强度设置

新建连接时填写或选择模型 ID，直接选择档位后保存。已有模型通过模型行的「推理强度」打开相同选择器，点击「保存强度」提交。切换模型或协议会清除上一个选择，已有任务保留各自入队时的设置。

指定 api2 的 `gpt-6-luna` 使用真实 Responses 请求逐档验证。每个请求使用相同的微型算术题，串行执行且关闭重试。`none / low / medium / high / xhigh / max` 各返回 HTTP 200，回包模型与所选档位相符，答案正确，六次成功调用合计 195 tokens。`minimal` 返回 HTTP 400。该测试验证可设置的档位，未比较复杂任务的质量。

其他模型根据官方说明匹配协议和模型 ID，兼容网关的实际支持情况取决于服务商。来源见 [GPT-6 Luna 模型页](https://developers.openai.com/api/docs/models/gpt-6-luna)、[Claude 推理档位](https://platform.claude.com/docs/en/build-with-claude/effort)和 [Gemini thinking level](https://ai.google.dev/gemini-api/docs/thinking#thinking-levels)。

Chromium 浏览器通过新建表单选 high、刷新后更改为 none、再恢复服务商默认的完整流程。环回服务记录真实 worker 请求，分别收到 high、none 和未传参数。对新建和已保存模型的控件打开检查 5 种尺寸 × 2 种主题，共 20 张截图，没有横向溢出。390px 下选项自动换行，触控高度 44px。桌面和手机的两种主题、两种状态共 8 次 axe 检查未报违规。

在独立 SQLite 中用正常保存接口将指定模型设为 high 后，由实际 worker 运行文本检测。初次运行模型输出未通过固定 JSON 校验。旧探针夹带了“文档结构”业务指令，已将能力检测与业务模板隔离。修复后实际请求与上游回报均为 high，固定 JSON 校验通过。该测试使用临时工作区，体验库的档位留给使用者选择。

最终代码执行 `uv run --locked pytest -q backend/tests` 通过 239 项（含 CPU OCR）。前端 Vitest 通过 63 项，ESLint、TypeScript 和生产构建通过。四个模型相关 Playwright 文件共 6 项流程全部通过，覆盖推理强度、连接、流式探针和提示词评估。
