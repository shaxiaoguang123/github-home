#!/usr/bin/env python3
"""Measure real authenticated API queries against an isolated synthetic SQLite DB.

Run from any working directory. No live application database or credentials are
read. All seeded data is original test material and is removed after execution.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import platform
import resource
import secrets
import sqlite3
import statistics
import sys
import tempfile
import time
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path


def host_info() -> dict:
    cpu = platform.processor()
    cpuinfo = Path('/proc/cpuinfo')
    if cpuinfo.exists():
        cpu = next((line.partition(':')[2].strip() for line in cpuinfo.read_text().splitlines() if line.startswith('model name')), cpu)
    memory_kib = None
    meminfo = Path('/proc/meminfo')
    if meminfo.exists():
        memory_kib = int(next(line.split()[1] for line in meminfo.read_text().splitlines() if line.startswith('MemTotal:')))
    cgroup = Path('/sys/fs/cgroup/memory.max')
    return {
        'platform': platform.platform(),
        'python': platform.python_version(),
        'cpu_model': cpu,
        'logical_cpus': os.cpu_count(),
        'host_memory_mib': round(memory_kib / 1024, 1) if memory_kib else None,
        'container_memory_limit_bytes': cgroup.read_text().strip() if cgroup.exists() else None,
        'sqlite': sqlite3.sqlite_version,
        'packages': {name: version(name) for name in ['fastapi', 'sqlalchemy', 'pydantic', 'fsrs', 'httpx']},
    }


def percentile95(samples: list[float]) -> float:
    return sorted(samples)[math.ceil(0.95 * len(samples)) - 1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--questions', type=int, default=1000)
    parser.add_argument('--samples', type=int, default=25)
    parser.add_argument('--output', type=Path, default=Path(__file__).resolve().parents[1] / 'docs/testing/performance-results.json')
    args = parser.parse_args()
    if args.questions < 1000 or args.samples < 5:
        parser.error('Use at least 1000 questions and 5 samples')
    project = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix='margin-benchmark-') as temporary:
        os.environ['WORKSPACE_DATA_DIR'] = temporary
        os.environ['DATABASE_URL'] = f'sqlite:///{temporary}/workspace.sqlite3'
        os.environ['OCR_WORKER_ENABLED'] = '0'
        os.environ.pop('WORKSPACE_TESTING', None)
        sys.path.insert(0, str(project / 'backend'))

        from app.answers import save_answer
        from app.v2_models import ProjectLink
        from app.content import create_content
        from app.db import SessionLocal, engine
        from app.main import app
        from app.models import Category, Content, ReviewLog
        from app.schemas import ContentIn
        from fastapi.testclient import TestClient
        from sqlalchemy import func, select

        environment = host_info()
        results = []
        with TestClient(app) as client:
            credentials = {'username': 'benchmark', 'password': secrets.token_urlsafe(32)}
            setup = client.post('/api/auth/setup', json=credentials)
            assert setup.status_code == 201, setup.text
            client.headers['X-CSRF-Token'] = setup.json()['csrf_token']
            assert client.post('/api/auth/logout').status_code == 200
            login_start = time.perf_counter()
            login = client.post('/api/auth/login', json=credentials)
            login_ms = (time.perf_counter() - login_start) * 1000
            assert login.status_code == 200, login.text
            client.headers['X-CSRF-Token'] = login.json()['csrf_token']
            assert client.get('/api/auth/me').status_code == 200

            seed_start = time.perf_counter()
            with SessionLocal() as db:
                category_ids = list(db.scalars(select(Category.id).where(Category.parent_id.is_(None))))
                pid = create_content(db, ContentIn(kind="project",title="合成项目档案")).id
                question_ids = []
                topics = ['C++ 内存管理与锁', 'TCP 可靠传输', '操作系统虚拟内存', 'Linux epoll 网络编程', 'ROS2 Topic 通信', '动态规划与二分查找', '嵌入式中断与实时性', 'Agent 上下文管理']
                for index in range(args.questions):
                    topic = topics[index % len(topics)]
                    question = create_content(db, ContentIn(kind='question', title=f'原创合成测试 {index:04d} · {topic}', body=f'# 测试问题 {index}\n\n这是性能验收合成素材，不是个人笔记。\n\n技术关键词：{topic}。测试正文 sentinel_body_{index}。\n\n| 字段 | 值 |\n| --- | --- |\n| 编号 | {index} |', answer=f'仅用于测试数据保存和查询的原创回答 {index}。', category_id=category_ids[index % len(category_ids)], tags=['合成测试', 'tag-fts-special' if index % 5 == 0 else '学习笔记'], difficulty=['easy', 'medium', 'hard'][index % 3], status='published', visibility='public' if index % 10 == 0 else 'private'), reason='benchmark')
                    question_ids.append(question.id)
                    if index % 5 == 0:
                        db.add(ProjectLink(project_id=pid, question_id=question.id, target=True, confirmed=True))
                        rev = save_answer(db, question.id, "personal", f"初稿 {index}")
                        save_answer(db, question.id, "personal", f"复习后修订 {index}", entry_id=rev.answer_entry_id, expected_revision=1)
                for index in range(80):
                    create_content(db, ContentIn(kind='note', title=f'原创合成 Markdown 笔记 {index}', body=f'# 合成笔记\n\n仅用于性能验收 {index}。\n\n```cpp\nint sample = {index};\n```', category_id=category_ids[index % len(category_ids)], tags=['合成笔记']), reason='benchmark')
                db.commit()
            for index, question_id in enumerate(question_ids[:120]):
                response = client.post(f'/api/reviews/{question_id}', json={'rating': index % 4 + 1, 'duration_seconds': 10 + index % 30, 'answer': '原创合成自测回答', 'request_id': f'benchmark-review-{index}'})
                assert response.status_code == 200, response.text
            seed_seconds = time.perf_counter() - seed_start

            cases = [
                ('project_training', f'/api/v2/projects/{pid}/training', {}),
                ('answer_library', f'/api/answers/{question_ids[0]}', {}),
                ('resume_workbench', '/api/analytics/workbench', {}),
                ('questions_first_page', '/api/content', {'kind': 'question', 'page': 1, 'page_size': 40}),
                ('questions_page_25', '/api/content', {'kind': 'question', 'page': 25, 'page_size': 40}),
                ('search_chinese_two_characters', '/api/search', {'q': '内存'}),
                ('search_chinese_single_character', '/api/search', {'q': '锁'}),
                ('search_english', '/api/search', {'q': 'epoll'}),
                ('search_cpp_special_characters', '/api/search', {'q': 'C++'}),
                ('search_mixed_phrase', '/api/search', {'q': 'C++ 内存'}),
                ('search_tags', '/api/search', {'q': 'tag-fts-special'}),
                ('search_body', '/api/search', {'q': 'sentinel_body_999'}),
                ('search_quoted_input', '/api/search', {'q': '" OR 1=1 --'}),
                ('analytics_365_days', '/api/analytics', {'days': 365}),
                ('analytics_30_days_category', '/api/analytics', {'days': 30, 'category_id': category_ids[0]}),
                ('review_due_queue', '/api/reviews', {'scope': 'due'}),
            ]
            for name, path, params in cases:
                samples = []
                first_ms = None
                response = None
                for repetition in range(args.samples + 3):
                    started = time.perf_counter_ns()
                    response = client.get(path, params=params)
                    elapsed_ms = (time.perf_counter_ns() - started) / 1_000_000
                    assert response.status_code == 200, f'{name}: {response.text}'
                    if repetition == 0:
                        first_ms = elapsed_ms
                    elif repetition >= 3:
                        samples.append(elapsed_ms)
                payload = response.json()
                count = len(payload.get('items', [])) if isinstance(payload, dict) else len(payload)
                if name.startswith('search_') and name != 'search_quoted_input':
                    assert count > 0, f'{name} unexpectedly returned zero matches'
                record = {'name': name, 'path': path, 'params': params, 'first_request_ms': round(first_ms, 3), 'median_ms': round(statistics.median(samples), 3), 'p95_ms': round(percentile95(samples), 3), 'minimum_ms': round(min(samples), 3), 'maximum_ms': round(max(samples), 3), 'response_items': count, 'response_bytes': len(response.content), 'samples_ms': [round(value, 3) for value in samples]}
                results.append(record)
                print(f"{name}: median={record['median_ms']:.2f}ms p95={record['p95_ms']:.2f}ms", flush=True)
            with SessionLocal() as db:
                counts = {'questions': db.scalar(select(func.count()).select_from(Content).where(Content.kind == 'question')), 'notes': db.scalar(select(func.count()).select_from(Content).where(Content.kind == 'note')), 'review_records': db.scalar(select(func.count()).select_from(ReviewLog))}
            assert client.post('/api/auth/logout').status_code == 200
            assert client.get('/api/content').status_code == 401
        engine.dispose()
        counts.update(project_links=len(question_ids[::5]), personal_answer_versions=2*len(question_ids[::5]))
        report = {'generated_at': datetime.now(UTC).isoformat(), 'method': 'Real same-process ASGI HTTP calls through FastAPI TestClient and a temporary on-disk SQLite database; one first call, two warm-ups, then measured requests per case. Login/session/CSRF are real. Transport over TCP and frontend rendering are outside this measurement.', 'environment': environment, 'dataset': counts, 'seed_seconds': round(seed_seconds, 3), 'login_ms': round(login_ms, 3), 'samples_per_case': args.samples, 'warmup_requests_per_case': 2, 'peak_process_rss_kib': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 if sys.platform == 'darwin' else 1), 'results': results}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f'Wrote {args.output}; isolated database removed on exit.', flush=True)


if __name__ == '__main__':
    main()
