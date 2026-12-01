#!/usr/bin/env python3
"""Supervise local development/production; never daemonize or publish by default."""
from __future__ import annotations
import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def environment() -> dict[str, str]:
    result = os.environ.copy()
    dotenv = ROOT / '.env'
    if dotenv.is_file():
        for line in dotenv.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, value = line.split('=', 1)
            key = key.strip()
            if not key.replace('_', '').isalnum() or key in {'HOME', 'PATH', 'PYTHONPATH'}:
                continue
            result.setdefault(key, value.strip().strip('"').strip("'"))
    result['PYTHONPATH'] = str(ROOT / 'backend')
    result.setdefault('WORKSPACE_DATA_DIR', str(ROOT / 'data'))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['dev', 'start'])
    parser.add_argument('--host', default=None)
    parser.add_argument('--port', type=int, default=None)
    parser.add_argument('--strictPort', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    env = environment()
    python = ROOT / '.venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    if not python.is_file():
        parser.error('Run scripts/setup.sh first: .venv is missing.')
    host = args.host or env.get('HOST', '127.0.0.1')
    port = args.port or int(env.get('PORT', '5173' if args.mode == 'dev' else '8000'))
    backend_port = int(env.get('BACKEND_PORT', '8000')) if args.mode == 'dev' else port
    if args.mode == 'dev' and backend_port == port:
        parser.error('Development frontend and backend need different ports: e.g. PORT=5173 BACKEND_PORT=8000.')
    subprocess.run([str(python), '-m', 'alembic', '-c', 'backend/alembic.ini', 'upgrade', 'head'], cwd=ROOT, env=env, check=True)
    commands = [[str(python), '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1' if args.mode == 'dev' else host, '--port', str(backend_port)]]
    if args.mode == 'dev':
        commands[0] += ['--reload', '--reload-dir', 'backend/app']
        env['API_TARGET'] = f'http://127.0.0.1:{backend_port}'
        commands += [[shutil.which('pnpm') or 'pnpm', '--dir', 'frontend', 'dev', '--host', host, '--port', str(port), '--strictPort']]
    elif not (ROOT / 'frontend/dist/index.html').is_file():
        parser.error('Run scripts/build.sh first: production frontend is missing.')
    children: list[subprocess.Popen] = []
    stopping = False

    def stop(*_: object) -> None:
        nonlocal stopping
        if stopping:
            return
        stopping = True
        for child in reversed(children):
            if child.poll() is None:
                try:
                    if os.name != 'nt':
                        os.killpg(child.pid, signal.SIGTERM)
                    else:
                        child.terminate()
                except ProcessLookupError:
                    pass

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, stop)
    try:
        for command in commands:
            children.append(subprocess.Popen(command, cwd=ROOT, env=env, start_new_session=True))
        print(f'Local workspace: http://{host}:{port}  |  Ctrl+C stops all services', flush=True)
        while not stopping:
            ended = next((child for child in children if child.poll() is not None), None)
            if ended is not None:
                code = ended.returncode or 0
                stop()
                return code
            time.sleep(0.25)
    finally:
        stop()
        for child in children:
            try:
                child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                if os.name != 'nt':
                    os.killpg(child.pid, signal.SIGKILL)
                else:
                    child.kill()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
