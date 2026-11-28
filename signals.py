# -*- coding: utf-8 -*-
"""持久化信号（跨进程）

与 bionic 的进程内 EventBus 分工：
  * EventBus：单次运行内，器官之间的事件流（内存态，跑完即散）
  * agent_signal：落 SQLite、带 TTL，供 UI / CLI / API 三个进程之间接力

典型用法：
  * CLI 跑完一段长任务 → 给 UI 发 handoff
  * API 收到外部请求 → 通知本地 agent 处理
  * 一个 agent 会话把上下文交接给另一个（点对点）

用法：
    from signals import send, read, consume, unread_count
    send(conn, agent_uid, from_uid="cli", signal="handoff",
         payload={"task": "..."}, to_uid="ui", ttl=600)
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from audit import log

__all__ = [
    "DEFAULT_TTL", "MAX_TTL", "send", "read", "consume",
    "purge_expired", "unread_count", "get",
]

DEFAULT_TTL = 300
MAX_TTL = 7 * 86400
SIGNAL_MAX_LEN = 64
PAYLOAD_MAX_CHARS = 8000


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _new_uid() -> str:
    return f"SIG-{uuid.uuid4().hex[:12].upper()}"


def send(conn: sqlite3.Connection, agent_uid: str, from_uid: str,
         signal: str, payload: Optional[dict] = None,
         to_uid: Optional[str] = None, ttl: int = DEFAULT_TTL,
         actor: str = "self") -> str:
    """投递信号。to_uid 为空表示广播给该主体的所有读者。返回 signal_uid。"""
    if not agent_uid:
        raise ValueError("agent_uid 不能为空")
    if not (from_uid or "").strip():
        raise ValueError("from_uid 不能为空")
    sig = (signal or "").strip()
    if not sig or len(sig) > SIGNAL_MAX_LEN:
        raise ValueError(f"signal 需 1~{SIGNAL_MAX_LEN} 个字符")

    ttl = int(ttl)
    if not (1 <= ttl <= MAX_TTL):
        raise ValueError(f"ttl 必须在 1~{MAX_TTL} 秒（当前 {ttl}）")

    if not conn.execute("SELECT 1 FROM person_subject WHERE agent_uid=?",
                        (agent_uid,)).fetchone():
        raise ValueError(f"主体不存在: {agent_uid}")

    payload_json = json.dumps(payload or {}, ensure_ascii=False, sort_keys=True)
    if len(payload_json) > PAYLOAD_MAX_CHARS:
        raise ValueError(f"payload 过大（>{PAYLOAD_MAX_CHARS} 字符）")

    now = _now()
    uid = _new_uid()
    conn.execute(
        """INSERT INTO agent_signal
           (signal_uid, agent_uid, from_uid, to_uid, signal, payload_json,
            ttl_seconds, state, created_at, expires_at)
           VALUES (?,?,?,?,?,?,?, 'pending', ?, ?)""",
        (uid, agent_uid, from_uid, to_uid, sig, payload_json, ttl,
         _iso(now), _iso(now + timedelta(seconds=ttl))),
    )
    log(conn, agent_uid, actor, "create", "agent_signal", uid,
        detail={"from": from_uid, "to": to_uid, "signal": sig, "ttl": ttl})
    conn.commit()
    return uid


def purge_expired(conn: sqlite3.Connection) -> int:
    """把过期未读信号置为 expired。返回影响行数。"""
    cur = conn.execute(
        "UPDATE agent_signal SET state='expired' "
        "WHERE state='pending' AND expires_at <= ?", (_iso(_now()),))
    n = cur.rowcount if isinstance(cur.rowcount, int) and cur.rowcount > 0 else 0
    if n:
        conn.commit()
    return n


def read(conn: sqlite3.Connection, agent_uid: str,
         reader_uid: Optional[str] = None, limit: int = 50,
         include_broadcast: bool = True) -> list:
    """读取未读信号（按投递顺序）。reader_uid 给定时只取发给它或广播的。"""
    purge_expired(conn)
    sql = ["SELECT * FROM agent_signal",
           "WHERE agent_uid=? AND state='pending' AND expires_at > ?"]
    args: list = [agent_uid, _iso(_now())]
    if reader_uid:
        sql.append("AND (to_uid=? OR to_uid IS NULL)" if include_broadcast
                   else "AND to_uid=?")
        args.append(reader_uid)
    sql.append("ORDER BY id LIMIT ?")
    args.append(max(1, min(int(limit), 500)))

    out = []
    for row in conn.execute(" ".join(sql), args):
        data = dict(row)
        try:
            data["payload"] = json.loads(data.get("payload_json") or "{}")
        except ValueError:
            data["payload"] = {}
        out.append(data)
    return out


def get(conn: sqlite3.Connection, signal_uid: str) -> Optional[dict]:
    row = conn.execute("SELECT * FROM agent_signal WHERE signal_uid=?",
                       (signal_uid,)).fetchone()
    if not row:
        return None
    data = dict(row)
    try:
        data["payload"] = json.loads(data.get("payload_json") or "{}")
    except ValueError:
        data["payload"] = {}
    return data


def consume(conn: sqlite3.Connection, signal_uid: str,
            actor: str = "self") -> bool:
    """标记已读。已是 consumed/expired 时返回 False。"""
    row = conn.execute("SELECT * FROM agent_signal WHERE signal_uid=?",
                       (signal_uid,)).fetchone()
    if not row:
        raise ValueError(f"信号不存在: {signal_uid}")
    if row["state"] != "pending":
        return False
    conn.execute(
        "UPDATE agent_signal SET state='consumed', consumed_at=? "
        "WHERE signal_uid=?", (_iso(_now()), signal_uid))
    log(conn, row["agent_uid"], actor, "write", "agent_signal", signal_uid,
        detail={"op": "consume"})
    conn.commit()
    return True


def unread_count(conn: sqlite3.Connection, agent_uid: str,
                 reader_uid: Optional[str] = None) -> int:
    return len(read(conn, agent_uid, reader_uid=reader_uid))


# ---------------------------------------------------------------- 自查
if __name__ == "__main__":
    import os
    import tempfile

    import db
    from core import create_family, create_person

    tmp = os.path.join(tempfile.mkdtemp(), "sig.db")
    conn = db.init_db(tmp)
    _fam, fam_id = create_family(conn, "信号验收家族")
    uid, _iid = create_person(conn, "张三", fam_id)

    print("=" * 56)
    print("signals.py 自查")
    print("=" * 56)

    s1 = send(conn, uid, "cli", "handoff", {"task": "导出家族故事"}, to_uid="ui", ttl=60)
    s2 = send(conn, uid, "api", "alert", {"level": "warn"}, ttl=60)
    print(f"  投递 2 条: {s1} / {s2}")

    inbox_ui = read(conn, uid, reader_uid="ui")
    print(f"  ui 收件箱: {len(inbox_ui)} 条（点对点 1 + 广播 1）")

    inbox_cli = read(conn, uid, reader_uid="cli")
    print(f"  cli 收件箱: {len(inbox_cli)} 条（只有广播）")

    print(f"  消费 {s1}: {consume(conn, s1)}")
    print(f"  重复消费: {consume(conn, s1)}")
    print(f"  ui 剩余未读: {unread_count(conn, uid, reader_uid='ui')}")

    # TTL 过期：直接改 expires_at 到过去
    conn.execute("UPDATE agent_signal SET expires_at='2000-01-01T00:00:00Z' "
                 "WHERE signal_uid=?", (s2,))
    conn.commit()
    print(f"  过期后未读: {unread_count(conn, uid, reader_uid='ui')}")
    print(f"  过期状态: {get(conn, s2)['state']}")

    try:
        send(conn, uid, "cli", "x", ttl=0)
        print("  ✗ ttl=0 未被拒")
    except ValueError as e:
        print(f"  ✓ ttl 校验: {e}")

    conn.close()
    print("\n✓ signals.py 自查完成")
