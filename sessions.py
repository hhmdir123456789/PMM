"""PMM 智能体会话 —— 对话历史（可回看、可载入）

每次规划 / 执行 / 仿生执行写一条会话：
  * title   目标原文（截断 120 字）
  * mode    plan / run / bio
  * status  ok / fail
  * messages [{role, text}]（单条截断 4000 字）
  * summary 首条摘要，便于列表展示

会话从属于主体（agent_uid），只增不改；删除暂不提供（历史要可追溯）。

用法：
  from sessions import record_session, list_sessions, get_session
  sid = record_session(conn, uid, "帮我找全家福", "run", "ok", messages)
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Optional

from audit import log

__all__ = ["record_session", "list_sessions", "get_session",
           "compact_sessions", "recent_context", "recent_messages",
           "MODES", "STATUSES", "MERGE_WINDOW_SECONDS"]

MODES = ("plan", "run", "bio")
STATUSES = ("ok", "fail")
MAX_TITLE = 120
MAX_MESSAGE = 4000
MAX_SUMMARY = 300
# 同目标 + 同模式在这个窗口内重复执行 → 合并成一条（run_count +1）
MERGE_WINDOW_SECONDS = 600


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def record_session(conn: sqlite3.Connection, agent_uid: str, title: str,
                   mode: str, status: str, messages: list[dict],
                   summary: Optional[str] = None,
                   actor: str = "self",
                   merge_window: int = MERGE_WINDOW_SECONDS) -> str:
    if mode not in MODES:
        raise ValueError(f"非法 mode: {mode}（可选 {MODES}）")
    if status not in STATUSES:
        raise ValueError(f"非法 status: {status}（可选 {STATUSES}）")
    if not title.strip():
        raise ValueError("title 不能为空")
    if not messages:
        messages = [{"role": "系统", "text": "（空会话）"}]

    clean = []
    for m in messages:
        clean.append({"role": str(m.get("role") or "系统")[:20],
                      "text": str(m.get("text") or "")[:MAX_MESSAGE]})
    summary = (summary or clean[0]["text"])[:MAX_SUMMARY]
    title_clean = title.strip()[:MAX_TITLE]

    # 同目标 + 同模式 + 时间窗内：合并，避免重复刷屏
    if merge_window > 0:
        row = conn.execute(
            """SELECT session_uid FROM agent_session
               WHERE agent_uid=? AND title=? AND mode=?
                 AND created_at >= datetime('now', ?)
               ORDER BY id DESC LIMIT 1""",
            (agent_uid, title_clean, mode,
             f"-{int(merge_window)} seconds")).fetchone()
        if row:
            conn.execute(
                """UPDATE agent_session
                   SET status=?, summary=?, messages_json=?,
                       run_count=COALESCE(run_count,1)+1,
                       updated_at=datetime('now')
                   WHERE session_uid=?""",
                (status, summary,
                 json.dumps(clean, ensure_ascii=False), row["session_uid"]))
            log(conn, agent_uid, actor, "authorize", "agent_session",
                row["session_uid"],
                detail={"op": "merge", "mode": mode, "status": status,
                        "title": title_clean})
            conn.commit()
            return row["session_uid"]

    session_uid = f"SESS-{uuid.uuid4().hex[:12].upper()}"
    conn.execute(
        """INSERT INTO agent_session
           (session_uid, agent_uid, title, mode, status, summary,
            messages_json, run_count)
           VALUES (?,?,?,?,?,?,?,1)""",
        (session_uid, agent_uid, title_clean, mode, status,
         summary, json.dumps(clean, ensure_ascii=False)))
    log(conn, agent_uid, actor, "create", "agent_session", session_uid,
        detail={"mode": mode, "status": status, "title": title_clean})
    conn.commit()
    return session_uid


def list_sessions(conn: sqlite3.Connection, agent_uid: str,
                  limit: int = 20) -> list[dict]:
    rows = conn.execute(
        """SELECT * FROM agent_session WHERE agent_uid=?
           ORDER BY updated_at DESC, id DESC LIMIT ?""",
        (agent_uid, max(1, min(int(limit), 200)))).fetchall()
    return [_row(r) for r in rows]


def get_session(conn: sqlite3.Connection, session_uid: str) -> Optional[dict]:
    row = conn.execute(
        "SELECT * FROM agent_session WHERE session_uid=?",
        (session_uid,)).fetchone()
    return _row(row) if row else None


def recent_context(conn: sqlite3.Connection, agent_uid: str,
                   limit: int = 3) -> str:
    """给生成/代答用的近期会话上下文（纯文本，缺表时返回空串）。"""
    try:
        rows = list_sessions(conn, agent_uid, limit)
    except sqlite3.Error:
        return ""
    if not rows:
        return ""
    lines = []
    for r in rows:
        summary = (r["summary"] or "").replace("\n", " ")[:80]
        lines.append(f"- [{r['mode']}/{r['status']}] {r['title']}：{summary}")
    return "\n".join(lines)


def recent_messages(conn: sqlite3.Connection, agent_uid: str,
                    session_limit: int = 2, max_chars: int = 1200,
                    per_message: int = 240,
                    exclude_terms: Optional[list[str]] = None) -> str:
    """给生成/代答用的近期对话全文（截断 + 禁忌过滤，缺表返回空串）。

    每条消息截断 per_message，整体不超过 max_chars；含 exclude_terms 的消息跳过。
    """
    try:
        rows = list_sessions(conn, agent_uid, session_limit)
    except sqlite3.Error:
        return ""
    terms = [t for t in (exclude_terms or []) if t]
    blocks: list[str] = []
    total = 0
    for r in rows:
        header = f"【{r['title']} · {r['mode']}/{r['status']} · {r['created_at']}】"
        seg = [header]
        seg_len = len(header)
        for m in r["messages"]:
            text = (m.get("text") or "").strip().replace("\n", " ")
            if not text or any(t in text for t in terms):
                continue
            line = f"{m.get('role')}: {text[:per_message]}"
            if total + seg_len + len(line) + 1 > max_chars:
                break
            seg.append(line)
            seg_len += len(line) + 1
        if len(seg) > 1:
            blocks.append("\n".join(seg))
            total += seg_len
        if total >= max_chars:
            break
    return "\n\n".join(blocks)


def _row(r) -> dict:
    return {"session_uid": r["session_uid"],
            "agent_uid": r["agent_uid"],
            "title": r["title"],
            "mode": r["mode"],
            "status": r["status"],
            "summary": r["summary"] or "",
            "messages": json.loads(r["messages_json"] or "[]"),
            "run_count": int(r["run_count"] or 1),
            "created_at": r["created_at"],
            "updated_at": r["updated_at"] or r["created_at"]}


def _parse_ts(value: str) -> datetime:
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%fZ"):
        try:
            return datetime.strptime(value, fmt)
        except (ValueError, TypeError):
            continue
    return datetime.min


def compact_sessions(conn: sqlite3.Connection, agent_uid: str,
                     window: int = MERGE_WINDOW_SECONDS) -> dict:
    """把时间窗内同目标+同模式的重复会话合并（保留最早一条，次数累加）。"""
    rows = conn.execute(
        "SELECT * FROM agent_session WHERE agent_uid=? ORDER BY id ASC",
        (agent_uid,)).fetchall()
    kept: list[dict] = []
    merged = 0
    for r in rows:
        row = dict(r)
        t = _parse_ts(row["created_at"])
        target = None
        for k in kept:
            if k["title"] == row["title"] and k["mode"] == row["mode"]:
                delta = abs((t - _parse_ts(k["created_at"])).total_seconds())
                if delta <= max(0, int(window)):
                    target = k
                    break
        if not target:
            kept.append(row)
            continue
        target["run_count"] = int(target.get("run_count") or 1) + \
            int(row.get("run_count") or 1)
        target["summary"] = row["summary"]
        target["messages_json"] = row["messages_json"]
        target["status"] = row["status"]
        target["updated_at"] = max(target.get("updated_at") or "",
                                   row.get("updated_at") or "")
        conn.execute(
            """UPDATE agent_session
               SET run_count=?, summary=?, messages_json=?, status=?,
                   updated_at=?
               WHERE session_uid=?""",
            (target["run_count"], target["summary"],
             target["messages_json"], target["status"],
             target["updated_at"] or row["created_at"],
             target["session_uid"]))
        conn.execute("DELETE FROM agent_session WHERE session_uid=?",
                     (row["session_uid"],))
        merged += 1

    log(conn, agent_uid, "self", "rollback", "agent_session", agent_uid,
        detail={"op": "compact", "merged": merged, "kept": len(kept),
                "window": window})
    conn.commit()
    return {"merged": merged, "kept": len(kept)}


# ============================================================
# 自查
# ============================================================

if __name__ == "__main__":
    import os
    import sys
    import tempfile

    from audit import verify_chain
    from core import create_person
    from db import init_db

    db_path = os.path.join(tempfile.gettempdir(), "pmm_sessions_selfcheck.db")
    for suffix in ("", "-wal", "-shm"):
        f = db_path + suffix
        if os.path.exists(f):
            os.remove(f)

    conn = init_db(db_path)
    uid, _ = create_person(conn, "张三")

    failures, checks = [], []

    def expect(label, actual, want):
        checks.append(label)
        ok = actual == want
        if not ok:
            failures.append(label)
        print(f"  {'✓' if ok else '✗'} {label}: {actual}（期望 {want}）")

    print("=" * 60)
    print("sessions.py 自查")
    print("=" * 60)

    print("\n① 写入会话")
    s1 = record_session(conn, uid, "帮我找全家福", "run", "ok", [
        {"role": "你", "text": "帮我找全家福"},
        {"role": "智能体", "text": "计划 memory.search → person.info"},
    ], summary="1 步命中")
    print(f"  session={s1}")
    expect("编号前缀", s1.startswith("SESS-"), True)

    print("\n② 列表与回读")
    s2 = record_session(conn, uid, "看看载体和迁移", "bio", "ok", [
        {"role": "你", "text": "看看载体和迁移"},
        {"role": "仿生", "text": "并行读 3 个"},
    ])
    rows = list_sessions(conn, uid)
    print(f"  rows={[(r['session_uid'], r['mode']) for r in rows]}")
    expect("条数", len(rows), 2)
    expect("最新在前", rows[0]["session_uid"], s2)
    got = get_session(conn, s1)
    expect("消息回读", got["messages"][1]["role"], "智能体")

    print("\n③ 截断与校验")
    long = "长" * 5000
    s3 = record_session(conn, uid, "长目标" * 100, "plan", "fail", [
        {"role": "你", "text": long}])
    got3 = get_session(conn, s3)
    print(f"  title={len(got3['title'])}  text={len(got3['messages'][0]['text'])}")
    expect("标题截断", len(got3["title"]), 120)
    expect("正文截断", len(got3["messages"][0]["text"]), 4000)

    print("\n④ 同目标同模式合并（10 分钟窗口）")
    a = record_session(conn, uid, "重复目标", "run", "ok", [
        {"role": "你", "text": "重复目标"}])
    b = record_session(conn, uid, "重复目标", "run", "ok", [
        {"role": "你", "text": "重复目标"}])
    got = get_session(conn, a)
    print(f"  a={a}  b={b}  run_count={got['run_count']}")
    expect("合并同一会话", b, a)
    expect("次数累加", got["run_count"], 2)
    c = record_session(conn, uid, "重复目标", "bio", "ok", [
        {"role": "你", "text": "重复目标"}])
    expect("不同模式独立", c != a, True)
    d = record_session(conn, uid, "重复目标", "run", "ok", [
        {"role": "你", "text": "重复目标"}], merge_window=0)
    expect("窗口 0 不合并", d != a, True)

    print("\n⑤ 历史压实（把已有重复合并）")
    record_session(conn, uid, "压实目标", "run", "ok", [
        {"role": "你", "text": "压实目标"}], merge_window=0)
    record_session(conn, uid, "压实目标", "run", "ok", [
        {"role": "你", "text": "压实目标"}], merge_window=0)
    before = [r for r in list_sessions(conn, uid) if r["title"] == "压实目标"]
    packed = compact_sessions(conn, uid, 600)
    after = [r for r in list_sessions(conn, uid) if r["title"] == "压实目标"]
    print(f"  before={len(before)}  packed={packed}  after={len(after)}")
    expect("合并前两条", len(before), 2)
    expect("合并后一条", len(after), 1)
    expect("次数累加", after[0]["run_count"], 2)

    print("\n⑥ 近期上下文")
    ctx_text = recent_context(conn, uid, 10)
    print(f"  ctx = {ctx_text.splitlines()[:2]}")
    expect("上下文非空", bool(ctx_text), True)
    expect("含压实目标", "压实目标" in ctx_text, True)

    print("\n⑦ 近期对话全文")
    full = recent_messages(conn, uid, 2, 1200)
    print(f"  full={full[:120]!r}")
    expect("含角色前缀", ("你:" in full) or ("仿生:" in full), True)
    filtered = recent_messages(conn, uid, 5, 1200,
                               exclude_terms=["压实目标"])
    expect("排除词生效", "压实目标" not in filtered, True)
    small = recent_messages(conn, uid, 2, 80)
    expect("总长受限", len(small) <= 100, True)

    print("\n⑧ 非法参数被拒")
    for label, fn in (
        ("非法 mode", lambda: record_session(conn, uid, "x", "chat", "ok", [])),
        ("非法 status", lambda: record_session(conn, uid, "x", "run", "done", [])),
        ("空标题", lambda: record_session(conn, uid, "  ", "run", "ok", [])),
    ):
        try:
            fn()
            print(f"  ✗ {label} 未拦截")
            failures.append(label)
        except ValueError as e:
            print(f"  ✓ {label} 已拦截: {e}")

    print("\n⑨ 审计链")
    expect("链完整", bool(verify_chain(conn).get("ok")), True)

    conn.close()
    for suffix in ("", "-wal", "-shm"):
        f = db_path + suffix
        if os.path.exists(f):
            os.remove(f)

    print("\n" + "=" * 60)
    if failures:
        print(f"✗ {len(failures)} 项不一致: {'、'.join(failures)}")
        sys.exit(1)
    print(f"✓ sessions.py 自查完成（{len(checks)} 项预期全一致）")
    print("=" * 60)
