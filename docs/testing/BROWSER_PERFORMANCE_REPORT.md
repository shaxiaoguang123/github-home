# 真实浏览器性能报告

图像由交付附件 **margin-visual-evidence.zip** 提供；本报告中的`docs/testing/...`图像路径是包内路径，在仓库根目录解压即可恢复。范围与获取说明见 [视觉总报告](VISUAL_REVIEW.md)，逐文件SHA见 [附件清单](visual-evidence-manifest.json)。Git保存文字/JSON记录，图像不作为仓库内链接。

生成时间：2026-11-28T14:27:00.993047+00:00。本报告补充 [ASGI 接口基准](PERFORMANCE_REPORT.md)；所有数值均由实际生产前端、Uvicorn TCP 服务和官方浏览器产生。完整原始样本见 [browser-performance-results.json](browser-performance-results.json)。

## 数据与环境

- 原创合成数据：**1000 道题、80 篇笔记、120 条真实 FSRS 评价日志**。题目和笔记使用 `scripts/benchmark.py` 的原始素材生成规则；评价通过实际认证 HTTP 接口提交。
- 浏览器：**159.0.8154.6**；Playwright 1.65.1，无自定义 User-Agent 或浏览器版本伪装。窗口 1440×900，浅色主题，默认动画，headless 模式。
- 系统：Linux-6.18.57-x86_64-with-glibc2.41；CPU AMD EPYC 9V74 80-Core Processor，9 个逻辑处理器；可见内存 9967.3 MiB。
- Python 3.12.14；SQLite 3.53.1；生产静态构建 SHA-256：`c122227ad42ece162f75cd6446d17c9330076e13bd04c2c3fc2a7be2708fdddc`。
- 运行负载说明：团队暂停其他浏览器与 CPU 测试后的协调测量窗口；共享主机其他活动不可控制。
- 测量前/后系统负载均值（1/5/15 分钟）：`[1.551, 2.472, 2.507]` / `[2.323, 2.578, 2.542]`。该环境为共享 Linux 工作区，不能据此推断用户电脑或互联网部署的耗时。

## 结果

每项先执行 1 次预热，再记录 5 次；没有删除慢样本。p95 使用 nearest-rank 定义；只有 5 个测量样本时，p95 等于这一组的最大值，不能据此估计生产流量的长尾分布。

| 操作 | 中位数 ms | p95 ms | 最小–最大 ms | 样本数 |
|---|---:|---:|---:|---:|
| 题库完整导航 | 478.79 | 497.72 | 464.47–497.72 | 5 |
| 题库第一页→第二页 | 195.82 | 297.81 | 131.87–297.81 | 5 |
| C++ 防抖搜索 | 414.21 | 463.94 | 374.10–463.94 | 5 |
| 中文「内存」防抖搜索 | 397.55 | 440.61 | 366.44–440.61 | 5 |
| 统计数据与图形首次就绪 | 628.84 | 690.34 | 572.66–690.34 | 5 |

题库页面实际显示 **“1000 条”**，每页渲染 30 行；页面不是同时渲染全部题目。浏览器截图证据位于 题库（`docs/testing/performance/browser-question-list.png`）、C++ 搜索（`docs/testing/performance/browser-search-cpp.png`）、中文搜索（`docs/testing/performance/browser-search-chinese.png`） 和 统计页（`docs/testing/performance/browser-analytics.png`）。

## 计时口径

1. **列表加载**：从自动化发起真实页面导航开始，到实际 `/api/content` 响应所对应的总数、首条标题和 30 行题目出现在 DOM，随后经过两次 `requestAnimationFrame` 回调。包含 localhost TCP、服务器查询、页面与资源加载、React 渲染和浏览器帧调度；重复样本保留正常 HTTP 资源缓存，但每次完整导航都会重新创建前端查询缓存。
2. **翻页**：先在计时外进入第一页，再从真实“下一页”按钮点击开始，等待第二页真实响应、对应首条标题、30 行和页码更新，再经过两帧。包含 Playwright 的实际输入、必要的自动滚动、网络与界面更新。
3. **搜索**：先在计时外重新加载未筛选题库，再从真实搜索输入框填入完整查询开始，到对应响应结果和可见总数更新，再经过两帧。包含应用当前 **250 ms 防抖**；输入按一次完整填入计算，不含人工逐字打字时间。分别测量 `C++` 与 `内存`，保留真实匹配总数。
4. **统计**：从导航开始，等待真实统计响应、累计复习值、热力图和四张图表的 canvas 已绘制非透明像素，再经过两帧。定义为首次数据和图形就绪，**不等待所有 400 ms 图表动画完全结束**。

两帧是明确的“渲染后帧调度”终点，用来给浏览器绘制机会；它不是硬件屏幕像素到达时间，也不冒充 LCP、INP、FPS 或 Web Vitals。原始 JSON 同时记录请求耗时和请求发起前的时间，便于区分网络查询与防抖/输入开销。计时包含少量自动化和就绪检查开销，结果用于本实现的可复现基线。

## 隔离与复现

```bash
pnpm --dir frontend build
# 已安装官方 Playwright Chromium 时，可按实际缓存位置设置：
export PLAYWRIGHT_BROWSERS_PATH=/path/to/ms-playwright
.venv/bin/python scripts/browser_benchmark.py --samples 5 --warmups 1 \
  --concurrency-note '记录此次运行时的其他并发负载情况'
```

脚本自动创建临时数据库、迁移、生成数据、启动独立端口的真实后端、创建随机账户并通过浏览器界面登录。服务与浏览器在同一进程树中运行，兼容每次命令隔离 localhost 的执行环境。密码仅通过子进程标准输入传递，不写入报告或命令行；数据库、会话和服务日志位于临时目录，退出后删除。截图只包含本次生成的原创合成内容。

代码：[Python 调度与造数](../../scripts/browser_benchmark.py)、[真实浏览器测量](../../scripts/browser_benchmark.mjs)。本报告的通过含义是数据量、真实登录、网络响应、结果 DOM、统计画布均经过断言；浏览器页面错误数为 0。
