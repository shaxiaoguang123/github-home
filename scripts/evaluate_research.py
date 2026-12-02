"""Run an explicit api2 evidence-research pilot on original, non-personal acceptance material."""

import argparse
import json
import os
import re
import secrets
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
# Expected quantities/versions are specified before calling the model; never passed to it as labels.
CASES = [
    {
        "key": "window",
        "goal": "栖木收件箱的两种写入模式有什么代价？",
        "plan": ["常规模式每批接收几条记录？", "保守模式的等待上限是多少？"],
        "sources": [
            ("实验 A", "原创测试夹具。常规模式每批接收 12 条记录，写入结束后才释放锁。"),
            ("实验 B", "原创测试夹具。保守模式每批仅接收 4 条；最长等待 75 毫秒。"),
        ],
        "expected": [("12", "实验 A"), ("75", "实验 B"), ("4", "实验 B")],
    },
    {
        "key": "version",
        "goal": "两版归档协议的保留期应如何区分？",
        "plan": ["旧版与新版的保留期分别是多少？"],
        "sources": [
            ("手册 v1", "青莓归档协议第一版会在 5 天后清理临时副本。此条目仅描述第一版。"),
            ("手册 v2", "青莓归档协议第二版将临时副本保留期改为 19 天，从升级日起生效。"),
        ],
        "expected": [("5", "手册 v1"), ("19", "手册 v2")],
    },
    {
        "key": "insufficient",
        "goal": "资料能否证明平均读取耗时？",
        "plan": ["平均读取耗时是多少毫秒？"],
        "sources": [("范围说明", "本次叶序试验只记录了存储容量，读写耗时均未采集。容量样本是 64 MB。")],
        "expected": [],
    },
    {
        "key": "heldout_revisions",
        "goal": "蓝桥传感器两次验收的上报频率与适用条件怎样变化？",
        "plan": ["两次的频率各是多少，哪种环境才允许较高频率？"],
        "sources": [
            ("样机批次甲", "原创验收数据。批次甲在室内以 7 Hz 上报。"),
            ("样机批次乙", "批次乙仅在通风环境以 13 Hz 上报；未验证无风环境。"),
        ],
        "expected": [("7", "样机批次甲"), ("13", "样机批次乙")],
        "condition": "通风",
    },
    {
        "key": "heldout_missing",
        "goal": "能否从材料得到漂移速率？",
        "plan": ["每小时漂移多少毫安？"],
        "sources": [("记录表", "流萤传感器只做了一次快照，电流是 83 毫安；没有时间序列。")],
        "expected": [],
    },
    {
        "key": "heldout_powercut",
        "goal": "面试时怎样比较两种日志刷盘策略的断电结果？能否判断哪种延迟更低？",
        "plan": ["比较每次刷盘的条数和断电后实际缺失的条数。", "实验能否说明尾延迟？"],
        "sources": [
            ("试验甲", "原创台架记录。策略甲每 8 条刷盘，这次断电重启后缺失 3 条日志。"),
            ("试验乙", "策略乙每 20 条刷盘，这次断电重启后缺失 9 条日志。两个试验均未记录延迟。"),
        ],
        "expected": [("8", "试验甲"), ("3", "试验甲"), ("20", "试验乙"), ("9", "试验乙")],
        "condition": "断电",
        "requires_gap": True,
    },
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-file", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--live-api2", action="store_true", required=True)
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="margin-research-evaluation-") as directory:
        os.environ.update(
            WORKSPACE_DATA_DIR=directory,
            DATABASE_URL=f"sqlite:///{directory}/evaluation.sqlite3",
            WORKSPACE_TESTING="1",
            OCR_WORKER_ENABLED="0",
            AI_WORKER_ENABLED="0",
        )
        sys.path.insert(0, str(ROOT / "backend"))
        from fastapi.testclient import TestClient

        from app import ai, ai_config
        from app.ai_models import AIJob
        from app.bootstrap import initialize_database
        from app.db import SessionLocal
        from app.main import app

        ai_config.LOCAL_API = args.api_file.resolve(strict=True)
        initialize_database()
        summary = []
        with TestClient(app) as c:

            def post(path, body):
                res = c.post("/api" + path, json=body)
                res.raise_for_status()
                return res.json()

            c.headers["X-CSRF-Token"] = post(
                "/auth/setup", {"username": "evaluation", "password": secrets.token_urlsafe(24)}
            )["csrf_token"]
            pending = post("/ai/config/preview", {"source": "local"})
            registry = post(
                "/ai/config/confirm", {"source": "local", "preview_hash": pending["preview_hash"]}
            )
            model = next(
                m
                for m in registry["models"]
                if m["provider_id"] == "local-api2" and m["model_id"] == "gpt-6-luna"
            )
            for case in CASES:
                rid = post(
                    "/research", {"request_key": str(uuid4()), "question": case["goal"], "plan": case["plan"]}
                )["id"]
                base = f"/research/{rid}"
                sources = [
                    post(base + "/sources/excerpt", {"title": title, "body": text})
                    for title, text in case["sources"]
                ]
                scope = {
                    "model_id": model["id"],
                    "source_ids": [s["id"] for s in sources],
                    "max_calls": 2 * (len(case["plan"]) + 1),
                    "token_budget": 100000,
                }
                preview = post(base + "/preview", scope)
                if preview["provider"] != "local-api2" or preview["model"] != "gpt-6-luna":
                    raise RuntimeError("Evaluation requires the designated api2 Luna endpoint")
                j = post(base + "/start", {**scope, "approved_hash": preview["approved_hash"]})["job"]["id"]
                while ai.run_next():
                    pass
                r = c.get("/api" + base).json()
                fs = r["report"].get("findings", [])
                lookup = {s["id"]: s for s in sources}
                intact = all(lookup[f["source_id"]]["body"][f["start"] : f["end"]] == f["quote"] for f in fs)
                matches = [
                    any(
                        re.search(r"(?<!\d)" + re.escape(number) + r"(?!\d)", f["quote"])
                        and re.search(r"(?<!\d)" + re.escape(number) + r"(?!\d)", f["statement"])
                        and lookup[f["source_id"]]["title"] == title
                        for f in fs
                    )
                    for number, title in case["expected"]
                ]
                gaps = r["report"].get("gaps", [])
                claims = "\n".join(f["statement"] for f in fs) + "\n" + "\n".join(
                    section["interpretation"] for section in r["report"].get("sections", [])
                )
                condition_kept = case.get("condition", "") in claims
                abstained = bool(gaps) and not re.search(
                    r"\d+(?:\.\d+)?\s*(?:毫秒|ms|毫安[/／]时|毫安[/／]小时|mA/h)", claims
                )
                result = {
                    "case": case["key"],
                    "status": r["status"],
                    "endpoint": preview["provider"],
                    "model": preview["model"],
                    "calls": r["job"]["calls"],
                    "reported_tokens": r["job"]["tokens"],
                    "latency_ms": r["job"]["latency_ms"],
                    "findings": len(fs),
                    "quotes_resolve": intact,
                    "facts_expected": len(matches),
                    "facts_quoted": sum(matches),
                    "condition_preserved": condition_kept if case.get("condition") else None,
                    "gap_reported": bool(gaps),
                    "passed_fixture": bool(r["report"])
                    and intact
                    and condition_kept
                    and (not case.get("requires_gap") or abstained)
                    and (all(matches) if matches else abstained),
                }
                with SessionLocal() as db:
                    result["error_code"] = db.get(AIJob, j).error_code
                (args.output / (case["key"] + ".json")).write_text(
                    json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                summary.append(result)
                (args.output / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
                print(json.dumps(result, ensure_ascii=False), flush=True)
        return 0 if all(r["passed_fixture"] for r in summary) else 1


if __name__ == "__main__":
    raise SystemExit(main())
