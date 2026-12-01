"""Maintenance CLI: secret input is interactive and never logged."""

import argparse
import getpass
import json
from pathlib import Path

from filelock import FileLock, Timeout
from sqlalchemy import delete

from .auth import password_hasher
from .backup import create_backup, restore_backup, validate_backup
from .bootstrap import initialize_database, seed_demo
from .common import audit
from .config import DATA_DIR
from .db import SessionLocal
from .maintenance import service_lock
from .models import AdminUser, AuthSession


def main():
    parser = argparse.ArgumentParser(description="Folio local workspace maintenance")
    parser.add_argument(
        "command", choices=["init-db", "create-admin", "reset-password", "backup", "restore", "seed-demo"]
    )
    parser.add_argument("--file", type=Path, help="Backup archive for restore")
    args = parser.parse_args()
    if args.command in {"restore", "backup"}:
        try:
            with service_lock():
                return execute(args, parser, offline=True)
        except Timeout:
            parser.error("请先停止本地服务，或从已登录的管理页面进行备份和恢复")
    try:
        with FileLock(DATA_DIR / ".workspace-cli-write.lock", timeout=0):
            return execute(args, parser)
    except Timeout:
        parser.error("数据正在维护，请稍后重试")


def execute(args, parser, offline=False):
    initialize_database()
    if args.command == "init-db":
        print("数据库已迁移到最新版本。")
        return
    if args.command == "backup":
        print(json.dumps(create_backup(), ensure_ascii=False))
        return
    if args.command == "restore":
        if not args.file:
            parser.error("restore needs --file")
        raw = args.file.read_bytes()
        validate_backup(raw)
        if input("恢复将替换当前数据，并自动保存恢复前备份。输入 RESTORE：") != "RESTORE":
            print("已取消。")
            return
        print(json.dumps(restore_backup(raw, restart_workers=not offline), ensure_ascii=False))
        return
    with SessionLocal() as db:
        if args.command == "seed-demo":
            print(json.dumps(seed_demo(db), ensure_ascii=False))
            return
        user = db.get(AdminUser, 1)
        if args.command == "create-admin" and user:
            parser.error("管理员已存在，请用 reset-password")
        if args.command == "reset-password" and not user:
            parser.error("管理员尚未创建")
        username = user.username if user else input("用户名：").strip()
        import re

        if not re.fullmatch(r"[\w.@-]{2,80}", username):
            parser.error("用户名格式无效")
        password = getpass.getpass("新密码（至少10位）：")
        if len(password) < 10:
            parser.error("密码至少10位")
        if password != getpass.getpass("再次输入密码："):
            parser.error("两次密码不一致")
        if user:
            user.password_hash = password_hasher.hash(password)
        else:
            user = AdminUser(id=1, username=username, password_hash=password_hasher.hash(password))
            db.add(user)
        db.execute(delete(AuthSession))
        audit(db, "auth.cli-reset" if args.command == "reset-password" else "auth.cli-create", "admin", 1)
        db.commit()
        print("管理员已保存；现有会话已撤销。")


if __name__ == "__main__":
    main()
