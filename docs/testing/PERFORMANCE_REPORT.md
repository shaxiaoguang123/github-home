# 性能验收报告

实际执行：2026-11-28T13:36:00.127305+00:00。

## 环境与方法

- 命令：`.venv/bin/python scripts/benchmark.py --output docs/testing/performance-results.json`
- 环境：Linux-6.18.57-x86_64-with-glibc2.41；Python 3.12.14；SQLite 3.53.1。
- 运行环境 CPU：AMD EPYC 9V74 80-Core Processor，进程可见 9 个逻辑 CPU；可见内存 9967.3 MiB。
- 数据：1000 道原创合成题、80 篇原创合成 Markdown 笔记、120 次通过真实 FSRS API 产生的复习记录。
- SQLite 数据库在临时目录中创建并通过 Alembic 初始化，程序退出后删除；没有访问或上传用户个人数据库。
- 真实创建管理员、退出、重新登录、校验 Cookie 和 CSRF，再执行查询。登录一次耗时 99.22 ms；数据准备 2.564 s。
- 每个场景先记录首次请求，再预热 2 次，再测量 25 次。p95 使用排序后的 nearest-rank 值。原始逐次耗时全部在 JSON 中。
- 本测量使用 FastAPI TestClient 的真实 ASGI/数据库处理，不经过 TCP 传输、不包含前端渲染；不能冒称浏览器页面总耗时，也不能直接外推为用户 5600H 设备的速度。

## 实测结果

单位：毫秒。搜索匹配数量是当前返回页的条数，不是全库命中总数。

| 查询场景 | 首次请求 | 中位数 | p95 | 返回 items |
| --- | ---: | ---: | ---: | ---: |
| questions_first_page | 36.34 | 33.56 | 36.96 | 40 |
| questions_page_25 | 36.85 | 37.07 | 56.83 | 40 |
| search_chinese_two_characters | 36.02 | 12.98 | 26.55 | 30 |
| search_chinese_single_character | 9.21 | 10.59 | 18.06 | 30 |
| search_english | 12.62 | 12.89 | 22.61 | 30 |
| search_cpp_special_characters | 11.28 | 9.35 | 16.07 | 30 |
| search_mixed_phrase | 8.39 | 12.99 | 20.39 | 30 |
| search_tags | 10.05 | 7.57 | 14.62 | 30 |
| search_body | 5.94 | 6.13 | 11.06 | 1 |
| search_quoted_input | 12.05 | 6.27 | 11.92 | 0 |
| analytics_365_days | 165.33 | 87.14 | 172.28 | 0 |
| analytics_30_days_category | 44.26 | 49.28 | 138.93 | 0 |
| review_due_queue | 8.19 | 5.06 | 5.53 | 0 |

完整原始测量见 [performance-results.json](performance-results.json)。测量进程峰值 RSS 约 153.0 MiB（Linux ru_maxrss，不包含并行前端/浏览器进程）。

## 结论与边界

在这组 1000 题数据库上，分页列表、中文单字/双字搜索、英文、C++ 特殊字符、中英混合、标签和正文搜索都返回了真实匹配，且响应状态为 200；包含引号和 SQL 字样的输入被作为搜索数据处理。365 天统计的开销高于分页与搜索，因为需要汇总真实内容、复习和活动记录。

这是单管理员顺序请求的本地性能验收，不是并发负载测试。此次运行时工作区还有其他开发/测试进程，因此个别 p95 有波动。OCR 的实际页处理耗时另见 OCR 验收；UI 帧率、布局、主题、减少动态效果与移动端操作由浏览器报告独立确认。

## 真实浏览器补充测量

后续在暂停其他浏览器与 CPU 测试的协调窗口，使用官方 Chrome for Testing 159.0.8154.6、真实 Uvicorn TCP 服务和生产静态构建，补测同规模的独立数据库。页面实际显示 **1000 条**，每页 30 行；C++ 搜索命中 125 条，「内存」搜索命中 250 条，统计页显示 120 次真实 FSRS 评价。每项预热 1 次、测量 5 次，所有样本保留。

题库完整导航中位数为 **478.79 ms**，翻页为 **195.82 ms**，C++ / 中文防抖搜索为 **414.21 / 397.55 ms**，统计数据与图形首次就绪为 **628.84 ms**。这些数值包含真实浏览器导航或输入、网络、React 更新及两次动画帧回调；搜索包含 250 ms 防抖。它们与上表 ASGI 请求口径不同，不应直接计算为渲染开销或倍率，也不代表所有动画完成时间、LCP 或 INP。

完整方法、环境、p95、截图及逐次样本见 [BROWSER_PERFORMANCE_REPORT.md](BROWSER_PERFORMANCE_REPORT.md) 与 [browser-performance-results.json](browser-performance-results.json)。

## 可复现

```bash
.venv/bin/python scripts/benchmark.py --questions 1000 --samples 25
```

脚本要求至少 1000 道题、至少 5 次测量，检测到 HTTP 错误或应该命中的搜索返回空结果会直接失败；没有把失败测量静默删掉。结果中不包含管理员密码、会话令牌或数据库文件。
