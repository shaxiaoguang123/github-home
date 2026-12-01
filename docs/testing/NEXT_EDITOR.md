# 编辑器、草稿与导航验收

本次复核基于 Margin V2 的 `3a25252`。研究报告的 FE01/02 指向 V1；在未改动的 V2，独立真实 SQLite、FastAPI、Vite、Chromium 同样复现了两项数据丢失。测试替身只控制真实请求应答的送达或模拟指定认证错误。用户体验服务及数据库未参与。

| 问题 | 变更合同与已执行检查 |
| --- | --- |
| FE01 路由离开 | 新建草稿每种内容类型在当前标签页保留一个恢复位置，每次创建有独立 UUID。全局路由阻塞涵盖命令导航和历史跳转，浏览器卸载另有保护。命令离开、刷新恢复、显式放弃均在 Chromium 检查。 |
| FE02 首次保存 | 创建回执与内容在同一 DB 事务提交。相同请求头 `X-Margin-Draft-Id` 及相同负载可重试，载荷或服务端版本变化返回 409。单编辑器串行发送写入，使用每次响应确认的版本，把后来输入补存后再接管正式 URL。E2E 延迟真实 POST 响应继续输入，库中为最新正文；真实 POST 提交后丢应答再试，仅生成一条内容。 |
| FE03 并发版本 | 真实另一窗口已有更新时暂停自动保存，提供载入服务器文本和另存为私有草稿。浏览器验证本地修改、公开原版本及副本可见性。 |
| FE05/06 设置与导入 | 设置以变更字段 PATCH，成功应答仅确认当次快照。规则校对文本、拆题预览及智能复核有会话内恢复，识别版本不同的旧人工校对供比对。快照晚响应及规则校对/预览刷新通过真实 E2E。 |
| FE07 会话故障 | 初次认证查询服务不可用显示可重试错误；已验证的缓存身份在暂时不可用时保留 UI。401 或成功登出清除草稿，服务器始终执行授权。E2E 注入 503 后重试保留输入，随后登出清除标签草稿。 |

草稿以认证接口签发的不含凭据的会话标签隔离，使用 sessionStorage（无本地长期数据库）。恢复副本自最后一次保存起 8 小时后不再读取；成功提交、显式放弃、换会话、登出会清除对应记录。存储配额或不可用时显示继续编辑/显式放弃；跨标签登出通过不含草稿正文的撤销事件清理。此恢复策略不适用于长期离线备份。

验证环境为 macOS、Python 3.12 项目 uv 环境、Node 26、Chromium。编辑器红灯样本 2 个在改动前均失败；修复后 7 项核心流程通过（26.9 秒）。独立后端回归 `uv run --locked pytest backend/tests/test_editor_creates.py -q` 2 项通过。浏览器复验使用 `pnpm --dir frontend exec playwright test e2e/next_editor.spec.ts`，合成数据与失败/成功轨迹保存在忽略目录 `tmp/editor-check/`。

## 内容列表、搜索与客户端合同

| 项目 | 行为与验收 |
| --- | --- |
| FE-08 查询及分包 | 收藏、熟练度、内容保存、导入、设置和任务写入按涉及的查询失效。内容列表和详情读取接收 TanStack Query 的 AbortSignal。公开首页和笔记列表按实际渲染需要装载 Markdown 阅读器与 CodeMirror。生产构建及同一 Chromium 流程检查实际的资源和接口请求。 |
| FE-09 搜索定位 | 搜索命中任务后打开已有任务编辑框，分类和标签展开完整列表，定位并聚焦命中行。深链可刷新。不存在的对象可返回列表。公开搜索的 API 回归检查任务、分类和标签的私有边界。 |
| FE-10 列表返回 | 筛选替换当前历史记录，分页增加历史记录。页码、排序、筛选和题目选择可以通过 URL 恢复。编辑器返回和浏览器后退均可回到原列表，在列表数据就绪后恢复视口。真实 Chromium 使用 60 条合成笔记验证了第 2 页底部打开与返回、刷新以及收藏。无效枚举、越界熟练度和超长搜索词有独立测试。 |
| FE-15 类型 | `ContentIn`、`ContentPatch`、`SearchHit`、`SearchResult` 从 FastAPI OpenAPI 生成 TypeScript。编辑器提交、集合读取和命令搜索已接入。运行 `uv run --locked python scripts/content_contract.py --check` 可在离线环境检查服务端结构变化。重生成才调用固定版本的 openapi-typescript 7.10.1。老数据的 `extra` 和设置的扩展字段仍是渐进类型化范围。 |

列表查询词随 URL 进入此设备的浏览器历史，复制当前地址也会带上筛选词。滚动坐标只保存在运行中的页面内存。私有搜索面板的最近结果单独绑定认证会话，在退出或服务器确认会话过期时清理。恢复键、网络跟踪及测试截图均位于本机。

复验命令使用项目根目录的 `uv run --locked pytest -q backend/tests/test_editor_creates.py backend/tests/test_collection_routes.py`，以及前端 `pnpm --dir frontend typecheck`、`pnpm --dir frontend lint`、`pnpm --dir frontend test`。浏览器测试文件是 `next_editor.spec.ts`、`next_collection.spec.ts` 和 `next_loading.spec.ts`。模型 API 不参与这些编辑、集合和传输检查。

生产对照使用 Git 基线 `3a25252` 的单独构建和同一个本地 API。改动前，首次公开首页已载入 Markdown，打开笔记列表已载入阅读器依赖与 CodeMirror。点击收藏后有 6 个 GET，分别读取身份、站点设置、公开设置、分类、标签和内容。完整原始资源名及请求保存在 `tmp/editor-check/baseline-network2/`。

改动后，同一检查在首页和笔记列表均记录到 0 个 Markdown、编辑器或图表脚本。打开编辑器才下载 Renderer（630.11 kB）及 Editor（634.91 kB），报告大小取自 Vite 原始构建输出。收藏后只有内容和分类 2 个 GET。基线的手工分包把 React JSX 运行时归进 Markdown，单独声明 React 的入口仍会预加载该包。最终采用 Vite/Rollup 的动态导入边界，在 Chromium 核实资源请求。

最终独立生产验收为 Chromium **16/16**（1.0 分钟）、Vitest **54/54**、后端专项 **4/4**（3.40 秒）。类型检查、ESLint、OpenAPI 漂移检查与生产构建通过。真实 422 校验失败后可修正并重试，真实会话在服务器失效后冷刷新会清理原标签页的草稿。另实际查看 1440×900 和 390×844 各自浅色与深色的四张截图，移动端四个操作均在对话框边界内。对照结果和这些截图保存在 `tmp/editor-check/production-final/`。
