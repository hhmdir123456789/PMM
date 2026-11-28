# -*- coding: utf-8 -*-
"""PMM 本地主密码

存储：项目内 ``data/pmm_auth.json``（可用环境变量 ``PMM_AUTH_PATH`` 覆盖）
算法：PBKDF2-HMAC-SHA256，200000 次迭代，16 字节随机盐，常数时间比较
锁定：连续 5 次失败锁 30 秒；此后每再失败 5 次，锁定时间翻倍（上限 1 小时）
兼容：旧版 ``pmm_auth.txt``（裸 SHA256）在验证成功时自动升级并归档

边界（诚实）：这是"防止旁人顺手打开"的本地闸门，不是抗取证加密。
文件在本机，能读文件的人也能删掉它重置——真要防这个，需要全库加密。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path
from typing import Optional

__all__ = [
    "AUTH_FILE", "MIN_LENGTH", "is_initialized", "setup_password",
    "verify_password", "change_password", "reset_password",
    "lock_remaining", "status",
]

from paths import APP_DIR as BASE_DIR, app_path

AUTH_FILE = Path(os.environ.get("PMM_AUTH_PATH")
                 or app_path("data", "pmm_auth.json"))
LEGACY_FILE = BASE_DIR / "pmm_auth.txt"

ALGO = "pbkdf2_sha256"
ITERATIONS = 200_000
SALT_BYTES = 16
MIN_LENGTH = 6
FAILS_PER_LOCK = 5
BASE_LOCK_SECONDS = 30
MAX_LOCK_SECONDS = 3600
FILE_VERSION = 1


# ---------------------------------------------------------------- 存储
def _load() -> dict:
    """读配置。文件损坏时归档为 .corrupt 并视为未初始化。"""
    if not AUTH_FILE.exists():
        return {}
    try:
        data = json.loads(AUTH_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("格式不是对象")
        return data
    except Exception:
        try:
            AUTH_FILE.replace(AUTH_FILE.with_suffix(".corrupt"))
        except OSError:
            pass
        return {}


def _save(data: dict) -> None:
    AUTH_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = AUTH_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, AUTH_FILE)
    try:
        os.chmod(AUTH_FILE, 0o600)
    except OSError:
        pass


def _hash(pwd: str, salt: bytes, iterations: int) -> str:
    return hashlib.pbkdf2_hmac("sha256", pwd.encode("utf-8"), salt, iterations).hex()


def _check(data: dict, pwd: str) -> bool:
    if data.get("algo") != ALGO:
        return False
    try:
        salt = bytes.fromhex(data["salt"])
        iterations = int(data.get("iterations") or ITERATIONS)
    except (KeyError, ValueError):
        return False
    return hmac.compare_digest(_hash(pwd, salt, iterations), data.get("hash", ""))


# ---------------------------------------------------------------- 状态
def is_initialized() -> bool:
    return bool(_load().get("hash"))


def _lock_of(fails: int) -> int:
    """按失败次数算本次锁定时长（秒）。"""
    if fails < FAILS_PER_LOCK:
        return 0
    over = fails // FAILS_PER_LOCK - 1
    return min(BASE_LOCK_SECONDS * (2 ** over), MAX_LOCK_SECONDS)


def lock_remaining() -> float:
    data = _load()
    left = float(data.get("locked_until") or 0) - time.time()
    return max(0.0, left)


# ---------------------------------------------------------------- 主流程
def setup_password(pwd: str) -> None:
    """首次设置。已初始化时抛 ValueError（改密请用 change_password）。"""
    if is_initialized():
        raise ValueError("主密码已设置，如需修改请用 change_password")
    if len(pwd) < MIN_LENGTH:
        raise ValueError(f"主密码至少 {MIN_LENGTH} 位")

    salt = secrets.token_bytes(SALT_BYTES)
    now = time.time()
    _save({
        "version": FILE_VERSION,
        "algo": ALGO,
        "iterations": ITERATIONS,
        "salt": salt.hex(),
        "hash": _hash(pwd, salt, ITERATIONS),
        "fails": 0,
        "locked_until": 0,
        "created_at": now,
        "updated_at": now,
    })


def verify_password(pwd: str) -> bool:
    """校验主密码。锁定期间一律 False；失败会累计并可能触发锁定。"""
    data = _load()

    if not data.get("hash"):
        # 旧版 pmm_auth.txt：裸 SHA256，验证通过即升级
        if LEGACY_FILE.exists():
            legacy = LEGACY_FILE.read_text(encoding="utf-8").strip()
            if hmac.compare_digest(legacy, hashlib.sha256(pwd.encode()).hexdigest()):
                salt = secrets.token_bytes(SALT_BYTES)
                now = time.time()
                _save({
                    "version": FILE_VERSION,
                    "algo": ALGO,
                    "iterations": ITERATIONS,
                    "salt": salt.hex(),
                    "hash": _hash(pwd, salt, ITERATIONS),
                    "fails": 0,
                    "locked_until": 0,
                    "created_at": now,
                    "updated_at": now,
                    "upgraded_from": "pmm_auth.txt",
                })
                try:
                    LEGACY_FILE.replace(LEGACY_FILE.with_suffix(".txt.migrated"))
                except OSError:
                    pass
                return True
        return False

    if float(data.get("locked_until") or 0) > time.time():
        return False

    if _check(data, pwd):
        data["fails"] = 0
        data["locked_until"] = 0
        data["updated_at"] = time.time()
        _save(data)
        return True

    fails = int(data.get("fails") or 0) + 1
    data["fails"] = fails
    sec = _lock_of(fails)
    if sec:
        data["locked_until"] = time.time() + sec
    data["updated_at"] = time.time()
    _save(data)
    return False


def change_password(old: str, new: str) -> bool:
    """改密。旧密码正确且未锁定时才生效。"""
    if not verify_password(old):
        return False
    if len(new) < MIN_LENGTH:
        raise ValueError(f"新密码至少 {MIN_LENGTH} 位")
    salt = secrets.token_bytes(SALT_BYTES)
    now = time.time()
    _save({
        "version": FILE_VERSION,
        "algo": ALGO,
        "iterations": ITERATIONS,
        "salt": salt.hex(),
        "hash": _hash(new, salt, ITERATIONS),
        "fails": 0,
        "locked_until": 0,
        "created_at": now,
        "updated_at": now,
    })
    return True


def reset_password() -> None:
    """应急重置：删除凭据文件（下次启动会重新要求设置）。"""
    for p in (AUTH_FILE, AUTH_FILE.with_suffix(".tmp")):
        try:
            if p.exists():
                p.unlink()
        except OSError:
            pass


def status() -> dict:
    """不含密钥的状态快照，供界面/CLI 展示。"""
    data = _load()
    return {
        "initialized": bool(data.get("hash")),
        "path": str(AUTH_FILE),
        "fails": int(data.get("fails") or 0),
        "lock_remaining": round(lock_remaining(), 1),
        "algorithm": data.get("algo"),
        "iterations": data.get("iterations"),
    }
