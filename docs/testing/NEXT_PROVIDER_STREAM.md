# N03 · Responses 流式探测

2026-12-01 23:29（北京时间），通过项目已配置的 `local-api2` 发出一次真实请求。模型为 `gpt-6-luna`，协议为 `openai_responses`。输入为固定的英文 1 至 12 计数任务，最大输出限制为 256 tokens。SDK 的自动重试关闭。

| 观测项 | 本次结果 |
| --- | --- |
| 首个非空白文本增量 | 8323 ms |
| 客户端流 | 离开 SDK 流上下文后，底层 HTTP 响应的 `is_closed` 确认为 true |
| 本次调用总耗时 | 8325 ms |
| 供应商最终用量 | 关流时未回报。服务端后续执行与最终计费以供应商记录为准 |

首段计时从构建探测客户端开始，包含连接和等待首个有效增量的时间。单次观测用于确认此配置的连通性。保存的记录只有状态、耗时及关流标志，界面根据模型配置摘要区分当前与历史检测。模型增量不会作为研究内容写入数据库。

## 运行

在「设置 → AI 与提示词 → AI 模型 → 能力检测」勾选模型与「Responses 流式首段与关流」。只运行这项测试时取消预选的「文本」。后台每次处理一个请求，客户端绝对时限为 45 秒。非 Responses 协议在提交时标记为不适用，跳过操作无需该模型的凭据。空流或超时记为未确认。

命令行复验显式指定私有配置文件和真实请求开关。程序匹配 api2、Luna、Responses 三项，输出 JSON 仅含测量字段。

```sh
uv run --locked python scripts/check_api2_stream.py --live-api2 --api-file /path/to/.api
```

## 回归

`backend/tests/test_next_stream_probe.py` 使用真正的 OpenAI SDK 连接本机 SSE 服务。服务保持连接等待客户端主动断开，测试覆盖忽略空白增量、首段和耗时、主动断开、无最终用量、空响应、超时、旧配置观测及三种其他协议零请求。浏览器用例从设置中选择混合协议，观察真实任务完成后返回能力页，检查首段耗时与客户端关闭标志。服务和数据库均为隔离实例。

```sh
uv run --locked pytest -q backend/tests/test_next_stream_probe.py backend/tests/test_v2_provider.py backend/tests/test_next_integrity.py
scripts/build.sh
pnpm --dir frontend exec playwright test e2e/next_stream_probe.spec.ts --reporter=line
```

服务端 23 项通过（9.67 秒，包含三个未配置凭据的其他协议），Chromium 浏览器验收 1 项通过（7.0 秒）。前端类型检查、ESLint 和生产构建通过，构建用时 12.67 秒。本机的脱敏实测记录在 `tmp/next-stream-api2.json`，其余日志及浏览器截图在 `tmp/stream-probe/`。
