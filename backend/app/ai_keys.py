"""Immutable, host-local provider keys. SQLite stores only an opaque reference."""

import json
import os
import re
import secrets
import stat
from contextlib import contextmanager

from .config import DATA_DIR

KEY_DIR = DATA_DIR / ".model-keys"
KEY_REF = r"key:[a-f0-9]{32}"


@contextmanager
def private_directory(*, create=False):
    if create:
        KEY_DIR.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(KEY_DIR, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if stat.S_IMODE(info.st_mode) != 0o700 or info.st_uid != os.geteuid():
            raise ValueError("本机密钥目录权限无效")
        yield fd
    finally:
        os.close(fd)


def binding(provider):
    return {k: provider[k] for k in ("id", "protocol", "base_url")}


def in_metadata(secret, value):
    return secret == value or (len(secret) >= 8 and secret in value)


def valid_key(value):
    return isinstance(value, str) and 1 <= len(value) <= 4096 and all("!" <= char <= "~" for char in value)


@contextmanager
def new_key(provider, secret):
    """Publish an unguessable reference only after its file is durable; undo a failed DB write."""
    name = secrets.token_hex(16)
    with private_directory(create=True) as directory:
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump({"provider": binding(provider), "key": secret}, stream)
                stream.flush()
                os.fsync(stream.fileno())
            os.fsync(directory)
            yield "key:" + name
        except BaseException:
            os.unlink(name, dir_fd=directory)
            raise


def read_key(provider):
    ref = provider["credential_ref"]
    if not re.fullmatch(KEY_REF, ref):
        raise ValueError("本机凭据引用无效")
    with private_directory() as directory:
        fd = os.open(ref[4:], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "r", encoding="utf-8") as stream:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_uid != os.geteuid()
                or info.st_nlink != 1
                or info.st_size > 16384
            ):
                raise ValueError("本机密钥文件权限或格式无效")
            stored = json.load(stream)
    if (
        not isinstance(stored, dict)
        or stored.get("provider") != binding(provider)
        or not valid_key(stored.get("key"))
    ):
        raise ValueError("本机凭据与当前服务不匹配")
    return stored["key"]
