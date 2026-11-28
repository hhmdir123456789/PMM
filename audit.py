"""PMM 审计日志 — 链式哈希，防篡改

设计约定：
  * log() 不 commit —— 由调用方提交事务，保证审计与业务数据同事务原子落库
  * 每条记录挂在自增 id 顺序上，prev_hash 指向上一条 current_hash
  * 哈希载荷覆盖所有业务字段，任何字段被篡改都会使链断裂
  * 跨线程安全性由模块级 RLock 保证（单进程单连接模型）

依赖：
  * conn 必须开启 conn.row_factory = sqlite3.Row（见 db.py）
  * 表结构见 schema.sql 中的 audit_log

用法：
  from audit import log, verify_chain, tail, trace
  log(conn, agent_uid, "self", "write", "memory_item", memory_uid)
  conn.commit()
"""
from __future__ import annotations

import hashlib
import json
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

__all__ = [
    "log", "verify_chain", "tail", "trace",
    "trace_target", "head_hash", "LOG_ACTIONS", "LOG_RESULTS",
]

TABLE = "audit_log"

# 与 schema.sql 中的 CHECK 约束保持一致，前置校验减少一次 DB 往返
LOG_ACTIONS = {"read", "write", "create", "authorize",
               "migrate", "rollback", "seal"}
LOG_RESULTS = {"ok", "fail", "blocked"}

# 链式哈希需要读“上一条”的 current_hash 再写“这一条”，
# 两个线程同时进入会拿到同一个 prev_hash，导致链分叉。
_CHAIN_LOCK = threading.RLock()


# ============================================================
# 内部工具
# ============================================================

def _now_iso() -> str:
    """UTC ISO8601，毫秒精度，保证排序和定位稳定。"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _canonical(obj: Any) -> str:
    """规范化 JSON：排序键 + 紧凑分隔符 + 保留中文 + default=str 兜底。"""
    return json.dumps(
        obj, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), default=str,
    )


def _sha256(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _safe_json(s: Optional[str]) -> Any:
    """读取 DB 里的 detail_json。解析失败时返回带标记的对象，
    让 verify_chain 能把它当作链断处理，而不是崩溃。"""
    if not s:
        return {}
    try:
        return json.loads(s)
    except Exception:
        return {"_raw_unparsable": s}


def _payload_hash(*, audit_uid: str, agent_uid: Optional[str],
                  actor_id: str, action_type: str,
                  target_type: Optional[str], target_uid: Optional[str],
                  result: str, detail: Any, ts: str,
                  prev_hash: Optional[str]) -> str:
    """计算当前条目的链式哈希。字段顺序固定，任一字段变化都会改变哈希。"""
    payload = {
        "audit_uid": audit_uid,
        "agent_uid": agent_uid,
        "actor_id": actor_id,
        "action_type": action_type,
        "target_type": target_type,
        "target_uid": target_uid,
        "result": result,
        "detail": detail,
        "ts": ts,
        "prev_hash": prev_hash,
    }
    return _sha256(_canonical(payload))


# ============================================================
# 写入
# ============================================================

def log(conn, agent_uid: Optional[str], actor_id: str,
        action_type: str,
        target_type: Optional[str] = None,
        target_uid: Optional[str] = None,
        result: str = "ok",
        detail: Optional[dict] = None) -> str:
    """追加一条审计记录，返回 current_hash。

    参数：
      conn:        sqlite3.Connection（row_factory = sqlite3.Row）
      agent_uid:   主体永久编号；系统级操作为 None
      actor_id:    操作者（"self" / "system" / 具体用户ID）
      action_type: read / write / create / authorize / migrate / rollback / seal
      target_type: 目标表类型（"memory_item" / "person_subject" / ...）
      target_uid:  目标业务 UID
      result:      ok / fail / blocked
      detail:      任意 JSON 可序列化字典；不可序列化对象会被 str() 兜底

    不 commit，由调用方统一提交事务。
    """
    if not actor_id:
        raise ValueError("actor_id 不能为空")
    if action_type not in LOG_ACTIONS:
        raise ValueError(f"非法 action_type: {action_type}")
    if result not in LOG_RESULTS:
        raise ValueError(f"非法 result: {result}")

    audit_uid = f"AUD-{uuid.uuid4().hex[:16].upper()}"
    ts = _now_iso()
    detail = detail if detail is not None else {}

    with _CHAIN_LOCK:
        prev = conn.execute(
            f"SELECT current_hash FROM {TABLE} ORDER BY id DESC LIMIT 1"
        ).fetchone()
        prev_hash = prev["current_hash"] if prev else None

        cur_hash = _payload_hash(
            audit_uid=audit_uid,
            agent_uid=agent_uid,
            actor_id=actor_id,
            action_type=action_type,
            target_type=target_type,
            target_uid=target_uid,
            result=result,
            detail=detail,
            ts=ts,
            prev_hash=prev_hash,
        )

        conn.execute(
            f"""INSERT INTO {TABLE}
                (audit_uid, agent_uid, actor_id, action_type,
                 target_type, target_uid, result, detail_json,
                 prev_hash, current_hash, created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (
                audit_uid, agent_uid, actor_id, action_type,
                target_type, target_uid, result,
                _canonical(detail),
                prev_hash, cur_hash, ts,
            ),
        )

    return cur_hash


# ============================================================
# 校验
# ============================================================

def verify_chain(conn, *, stop_on_first_error: bool = True) -> dict:
    """从头校验整条审计链的完整性。

    校验两件事：
      1. current_hash 是否与内容重算一致 —— 检测字段篡改
      2. prev_hash 是否指向上一条的 current_hash —— 检测删除/重排/插入

    返回：
      {
        "ok":          bool,        # 整体是否完整
        "checked":     int,         # 已校验条数
        "broken_at":   str | None,  # 首个异常 audit_uid
        "reason":      str | None,  # 异常原因
      }

    stop_on_first_error=True 时遇到首个异常立即返回；
    False 时继续扫描，只记录首个异常位置。
    """
    with _CHAIN_LOCK:
        rows = conn.execute(
            f"SELECT * FROM {TABLE} ORDER BY id ASC"
        ).fetchall()

    checked = 0
    prev_hash: Optional[str] = None
    first_broken: Optional[dict] = None

    for r in rows:
        expected = _payload_hash(
            audit_uid=r["audit_uid"],
            agent_uid=r["agent_uid"],
            actor_id=r["actor_id"],
            action_type=r["action_type"],
            target_type=r["target_type"],
            target_uid=r["target_uid"],
            result=r["result"],
            detail=_safe_json(r["detail_json"]),
            ts=r["created_at"],
            prev_hash=prev_hash,
        )

        if expected != r["current_hash"]:
            first_broken = {
                "ok": False,
                "checked": checked,
                "broken_at": r["audit_uid"],
                "reason": "current_hash 不匹配（内容被篡改或写链断裂）",
            }
            if stop_on_first_error:
                return first_broken
            prev_hash = r["current_hash"]
            checked += 1
            continue

        if (r["prev_hash"] or None) != prev_hash:
            first_broken = first_broken or {
                "ok": False,
                "checked": checked,
                "broken_at": r["audit_uid"],
                "reason": "prev_hash 不匹配（中间记录被删除或重排）",
            }
            if stop_on_first_error:
                return first_broken

        prev_hash = r["current_hash"]
        checked += 1

    if first_broken:
        return first_broken
    return {"ok": True, "checked": checked,
            "broken_at": None, "reason": None}


# ============================================================
# 查询
# ============================================================

def tail(conn, n: int = 10):
    """最近 n 条审计（倒序）。"""
    n = max(1, min(int(n), 1000))
    return conn.execute(
        f"SELECT * FROM {TABLE} ORDER BY id DESC LIMIT ?", (n,)
    ).fetchall()


def trace(conn, agent_uid: str, limit: int = 200):
    """某主体的审计轨迹（正序）。"""
    limit = max(1, min(int(limit), 5000))
    return conn.execute(
        f"SELECT * FROM {TABLE} WHERE agent_uid=? ORDER BY id ASC LIMIT ?",
        (agent_uid, limit),
    ).fetchall()


def trace_target(conn, target_type: str, target_uid: str):
    """某个业务对象的完整操作历史（正序）。"""
    return conn.execute(
        f"""SELECT * FROM {TABLE}
            WHERE target_type=? AND target_uid=?
            ORDER BY id ASC""",
        (target_type, target_uid),
    ).fetchall()


def head_hash(conn) -> Optional[str]:
    """当前链头哈希。可写入外部日志或上链，做外部锚定。"""
    row = conn.execute(
        f"SELECT current_hash FROM {TABLE} ORDER BY id DESC LIMIT 1"
    ).fetchone()
    return row["current_hash"] if row else None


# ============================================================
# 自查（python -m audit 或 python audit.py 触发）
# ============================================================

if __name__ == "__main__":
    import os
    import sqlite3

    DB = "/tmp/pmm_audit_selfcheck.db"
    if os.path.exists(DB):
        os.remove(DB)

    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE audit_log (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            audit_uid    TEXT NOT NULL UNIQUE,
            agent_uid    TEXT,
            actor_id     TEXT NOT NULL,
            action_type  TEXT NOT NULL,
            target_type  TEXT,
            target_uid   TEXT,
            result       TEXT NOT NULL,
            detail_json  TEXT,
            prev_hash    TEXT,
            current_hash TEXT NOT NULL,
            created_at   TEXT NOT NULL
        );
    """)

    print("① 写入 3 条审计")
    log(conn, "PMM-AAA", "system", "create", "person_subject", "PMM-AAA")
    log(conn, "PMM-AAA", "self", "write", "memory_item", "MEM-001",
        detail={"title": "1990 全家福"})
    log(conn, "PMM-AAA", "self", "create", "creative_output", "OUT-001",
        detail={"task_uid": "TASK-001"})
    conn.commit()
    print("   链头:", head_hash(conn)[:16], "...")

    print("\n② 校验链")
    print("  ", verify_chain(conn))

    print("\n③ 尾部 3 条")
    for r in tail(conn, 3):
        print(f"   {r['action_type']:<8} {str(r['target_type'] or '-'):<16} "
              f"{r['current_hash'][:12]}")

    print("\n④ 模拟篡改：直接改第 2 条的 detail_json")
    conn.execute(
        "UPDATE audit_log SET detail_json='{\"title\":\"被篡改\"}' WHERE id=2"
    )
    conn.commit()
    print("  ", verify_chain(conn))

    conn.close()
    print("\n✓ 自查完成")