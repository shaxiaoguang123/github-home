#!/usr/bin/env python3
"""Benchmark the production UI through a real browser and isolated TCP server.

Run after `pnpm --dir frontend build`. Browser binaries are resolved by the
installed Playwright package; PLAYWRIGHT_BROWSERS_PATH may select an installed
official browser cache. No live database, existing account or session is read.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

from benchmark import host_info, percentile95


def seed_content(question_count: int) -> list[int]:
    """Use the same original question/note bodies as scripts/benchmark.py."""
    from sqlalchemy import select

    from app.content import create_content
    from app.db import SessionLocal
    from app.models import Category
    from app.schemas import ContentIn

    topics = [
        "C++ 内存管理与锁",
        "TCP 可靠传输",
        "操作系统虚拟内存",
        "Linux epoll 网络编程",
        "ROS2 Topic 通信",
        "动态规划与二分查找",
        "嵌入式中断与实时性",
        "Agent 上下文管理",
    ]
    question_ids = []
    with SessionLocal() as db:
        categories = list(
            db.scalars(select(Category.id).where(Category.parent_id.is_(None)))
        )
        for index in range(question_count):
            topic = topics[index % len(topics)]
            question = create_content(
                db,
                ContentIn(
                    kind="question",
                    title=f"原创合成测试 {index:04d} · {topic}",
                    body=(
                        f"# 测试问题 {index}\n\n这是性能验收合成素材，不是个人笔记。\n\n"
                        f"技术关键词：{topic}。测试正文 sentinel_body_{index}。\n\n"
                        f"| 字段 | 值 |\n| --- | --- |\n| 编号 | {index} |"
                    ),
                    answer=f"仅用于测试数据保存和查询的原创回答 {index}。",
                    category_id=categories[index % len(categories)],
                    tags=[
                        "合成测试",
                        "tag-fts-special" if index % 5 == 0 else "学习笔记",
                    ],
                    difficulty=["easy", "medium", "hard"][index % 3],
                    status="published",
                    visibility="public" if index % 10 == 0 else "private",
                ),
                reason="benchmark",
            )
            question_ids.append(question.id)
        for index in range(80):
            create_content(
                db,
                ContentIn(
                    kind="note",
                    title=f"原创合成 Markdown 笔记 {index}",
                    body=f"# 合成笔记\n\n仅用于性能验收 {index}。\n\n```cpp\nint sample = {index};\n```",
                    category_id=categories[index % len(categories)],
                    tags=["合成笔记"],
                ),
                reason="benchmark",
            )
        db.commit()
    return question_ids


def load_average():
    return (
        [round(value, 3) for value in os.getloadavg()]
        if hasattr(os, "getloadavg")
        else None
    )


def write_report(report: dict, path: Path) -> None:
    env = report["environment"]
    browser = report["browser"]
    rows = []
    for case in report["results"]:
        rows.append(
            f"| {case['label']} | {case['median_ms']:.2f} | {case['p95_ms']:.2f} | "
            f"{case['minimum_ms']:.2f}–{case['maximum_ms']:.2f} | {case['sample_count']} |"
        )
    data = report["dataset"]
    text = f"""# 真实浏览器性能报告

生成时间：{report["generated_at"]}。本报告补充 [ASGI 接口基准](PERFORMANCE_REPORT.md)；所有数值均由实际生产前端、Uvicorn TCP 服务和官方浏览器产生。完整原始样本见 [browser-performance-results.json](browser-performance-results.json)。

## 数据与环境

- 原创合成数据：**{data["questions"]} 道题、{data["notes"]} 篇笔记、{data["review_records"]} 条真实 FSRS 评价日志**。题目和笔记使用 `scripts/benchmark.py` 的原始素材生成规则；评价通过实际认证 HTTP 接口提交。
- 浏览器：**{browser["version"]}**；Playwright {browser["playwright_version"]}，无自定义 User-Agent 或浏览器版本伪装。窗口 {browser["viewport"]["width"]}×{browser["viewport"]["height"]}，浅色主题，默认动画，headless 模式。
- 系统：{env["platform"]}；CPU {env["cpu_model"]}，{env["logical_cpus"]} 个逻辑处理器；可见内存 {env["host_memory_mib"]} MiB。
- Python {env["python"]}；SQLite {env["sqlite"]}；生产静态构建 SHA-256：`{report["build"]["index_sha256"]}`。
- 运行负载说明：{report["concurrency_note"]}
- 测量前/后系统负载均值（1/5/15 分钟）：`{report["load_average_before"]}` / `{report["load_average_after"]}`。该环境为共享 Linux 工作区，不能据此推断用户电脑或互联网部署的耗时。

## 结果

每项先执行 {report["warmups_per_case"]} 次预热，再记录 {report["samples_per_case"]} 次；没有删除慢样本。p95 使用 nearest-rank 定义；只有 {report["samples_per_case"]} 个测量样本时，p95 等于这一组的最大值，不能据此估计生产流量的长尾分布。

| 操作 | 中位数 ms | p95 ms | 最小–最大 ms | 样本数 |
|---|---:|---:|---:|---:|
{chr(10).join(rows)}

题库页面实际显示 **“{browser["visible_question_count"]}”**，每页渲染 {browser["rows_per_page"]} 行；页面不是同时渲染全部题目。浏览器截图证据位于 [题库](performance/browser-question-list.png)、[C++ 搜索](performance/browser-search-cpp.png)、[中文搜索](performance/browser-search-chinese.png) 和 [统计页](performance/browser-analytics.png)。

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
.venv/bin/python scripts/browser_benchmark.py --samples 5 --warmups 1 \\
  --concurrency-note '记录此次运行时的其他并发负载情况'
```

脚本自动创建临时数据库、迁移、生成数据、启动独立端口的真实后端、创建随机账户并通过浏览器界面登录。服务与浏览器在同一进程树中运行，兼容每次命令隔离 localhost 的执行环境。密码仅通过子进程标准输入传递，不写入报告或命令行；数据库、会话和服务日志位于临时目录，退出后删除。截图只包含本次生成的原创合成内容。

代码：[Python 调度与造数](../../scripts/browser_benchmark.py)、[真实浏览器测量](../../scripts/browser_benchmark.mjs)。本报告的通过含义是数据量、真实登录、网络响应、结果 DOM、统计画布均经过断言；浏览器页面错误数为 {len(browser["page_errors"])}。
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", type=int, default=1000)
    parser.add_argument("--samples", type=int, default=5)
    parser.add_argument("--warmups", type=int, default=1)
    parser.add_argument("--port", type=int, default=8143)
    parser.add_argument(
        "--concurrency-note",
        default="Shared Linux environment; other host activity is not controlled.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=root / "docs/testing/browser-performance-results.json",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=root / "docs/testing/BROWSER_PERFORMANCE_REPORT.md",
    )
    parser.add_argument(
        "--screenshots", type=Path, default=root / "docs/testing/performance"
    )
    args = parser.parse_args()
    if args.questions < 1000 or args.samples < 5 or args.warmups < 1:
        parser.error("Use at least 1000 questions, 5 samples and 1 warmup")
    index = root / "frontend/dist/index.html"
    if not index.is_file():
        parser.error(
            "Production frontend is missing; run pnpm --dir frontend build first"
        )
    build_hash = hashlib.sha256(index.read_bytes()).hexdigest()
    build_mtime = datetime.fromtimestamp(index.stat().st_mtime, UTC).isoformat()

    import httpx

    environment = host_info()
    with tempfile.TemporaryDirectory(prefix="margin-browser-benchmark-") as temporary:
        data = Path(temporary)
        os.environ["WORKSPACE_DATA_DIR"] = str(data)
        os.environ["DATABASE_URL"] = f"sqlite:///{data / 'workspace.sqlite3'}"
        os.environ["OCR_WORKER_ENABLED"] = "0"
        os.environ.pop("WORKSPACE_TESTING", None)
        sys.path.insert(0, str(root / "backend"))
        from app.bootstrap import initialize_database
        from app.db import SessionLocal, engine
        from app.models import Content, ReviewLog
        from sqlalchemy import func, select

        initialize_database()
        seed_started = time.perf_counter()
        question_ids = seed_content(args.questions)
        child_env = os.environ.copy()
        child_env["PYTHONPATH"] = str(root / "backend")
        base_url = f"http://127.0.0.1:{args.port}"
        with (data / "uvicorn.log").open("w") as log:
            server = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(args.port),
                ],
                cwd=root,
                env=child_env,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            try:
                with httpx.Client(
                    base_url=base_url, timeout=20, trust_env=False
                ) as client:
                    deadline = time.monotonic() + 60
                    while time.monotonic() < deadline:
                        if server.poll() is not None:
                            raise RuntimeError(
                                "Isolated server failed: "
                                + (data / "uvicorn.log").read_text()[-4000:]
                            )
                        try:
                            if client.get("/api/health").status_code == 200:
                                break
                        except httpx.TransportError:
                            pass
                        time.sleep(0.2)
                    else:
                        raise RuntimeError("Isolated server did not become ready")
                    credentials = {
                        "username": "browser-benchmark",
                        "password": secrets.token_urlsafe(32),
                    }
                    setup = client.post("/api/auth/setup", json=credentials)
                    setup.raise_for_status()
                    client.headers["X-CSRF-Token"] = setup.json()["csrf_token"]
                    for number, question_id in enumerate(question_ids[:120]):
                        response = client.post(
                            f"/api/reviews/{question_id}",
                            json={
                                "rating": number % 4 + 1,
                                "duration_seconds": 10 + number % 30,
                                "answer": "原创合成自测回答",
                                "request_id": f"browser-benchmark-review-{number}",
                            },
                        )
                        response.raise_for_status()
                    client.post("/api/auth/logout").raise_for_status()
                seed_seconds = time.perf_counter() - seed_started
                with SessionLocal() as db:
                    counts = {
                        "questions": db.scalar(
                            select(func.count())
                            .select_from(Content)
                            .where(Content.kind == "question")
                        ),
                        "notes": db.scalar(
                            select(func.count())
                            .select_from(Content)
                            .where(Content.kind == "note")
                        ),
                        "review_records": db.scalar(
                            select(func.count()).select_from(ReviewLog)
                        ),
                    }
                assert counts == {
                    "questions": args.questions,
                    "notes": 80,
                    "review_records": 120,
                }, counts
                print(
                    f"Seeded {counts}; starting real browser measurements.", flush=True
                )
                before = load_average()
                browser_output = data / "browser-results.json"
                browser_config = {
                    "baseURL": base_url,
                    "credentials": credentials,
                    "questions": args.questions,
                    "samples": args.samples,
                    "warmups": args.warmups,
                    "output": str(browser_output),
                    "screenshots": str(args.screenshots.resolve()),
                }
                subprocess.run(
                    ["node", str(root / "scripts/browser_benchmark.mjs")],
                    cwd=root,
                    env=child_env,
                    input=json.dumps(browser_config),
                    text=True,
                    check=True,
                )
                after = load_average()
                browser = json.loads(browser_output.read_text())
                if hashlib.sha256(index.read_bytes()).hexdigest() != build_hash:
                    raise RuntimeError(
                        "Production build changed during measurement; discard this run"
                    )
            finally:
                if server.poll() is None:
                    os.killpg(server.pid, signal.SIGTERM)
                    try:
                        server.wait(timeout=12)
                    except subprocess.TimeoutExpired:
                        os.killpg(server.pid, signal.SIGKILL)
                        server.wait()
                engine.dispose()

    results = []
    for item in browser.pop("results"):
        samples = [sample["duration_ms"] for sample in item["samples"]]
        item.update(
            {
                "median_ms": round(statistics.median(samples), 3),
                "p95_ms": round(percentile95(samples), 3),
                "minimum_ms": round(min(samples), 3),
                "maximum_ms": round(max(samples), 3),
                "sample_count": len(samples),
            }
        )
        results.append(item)
    report = {
        "generated_at": datetime.now(UTC).isoformat(),
        "method": "Real Playwright browser against production Vite assets served by Uvicorn over localhost TCP; DOM/data/canvas assertions followed by two requestAnimationFrame callbacks. No mocked network, DOM or database results.",
        "environment": environment,
        "browser": browser,
        "dataset": counts,
        "seed_seconds": round(seed_seconds, 3),
        "build": {"index_sha256": build_hash, "index_mtime_utc": build_mtime},
        "samples_per_case": args.samples,
        "warmups_per_case": args.warmups,
        "concurrency_note": args.concurrency_note,
        "load_average_before": before,
        "load_average_after": after,
        "results": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    write_report(report, args.report)
    print(f"Wrote {args.output} and {args.report}; isolated data removed.", flush=True)


if __name__ == "__main__":
    main()
