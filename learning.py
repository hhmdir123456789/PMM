"""PMM 智能体经验记录 —— 海马体式成败经验

参考 DMGL OS 的 learning_organ 做法，按 PMM 语境落地：
  * 每次 agent 运行落一条经验：目标、设计版本、计划、工具、成败、摘要
  * 5 分钟去重窗口：同一主体 + 同一目标 + 同一结果，窗口内不重复写
  * 大字段截断：结果/错误只存摘要（默认 400 字），保护数据库
  * 只记"发生了什么"，不自动改设计；是否调设计由人决定（避免自我漂移）

用法：
  from learning import record_experience, list_experience, stats
  record_experience(conn, uid, goal, design, results, ok)
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from audit import log

__all__ = ["record_experience", "list_experience", "stats",
           "failure_hints", "DEDUP_WINDOW_SECONDS", "TRUNCATE_CHARS"]

DEDUP_WINDOW_SECONDS = 300
TRUNCATE_CHARS = 400


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _truncate(text: str, n: int = TRUNCATE_CHARS) -> str:
    text = (text or "").strip()
    return text if len(text) <= n else text[:n] + "…"


def _new_run_uid() -> str:
    return f"RUN-{uuid.uuid4().hex[:12].upper()}"


def _summarize(results: list[dict]) -> tuple[str, str]:
    """把结果压成 (结果摘要, 错误摘要)，各自截断。"""
    lines, errors = [], []
    for r in results:
        if r.get("ok"):
            lines.append(f"{r['tool']}=ok")
        else:
            lines.append(f"{r['tool']}=fail")
            errors.append(f"{r['tool']}: {r.get('error')}")
    return _truncate("; ".join(lines)), _truncate("; ".join(errors))


def _recent_duplicate(conn: sqlite3.Connection, agent_uid: str,
                      goal: str, ok: bool) -> Optional[str]:
    """窗口内同目标同结果 → 返回已有 run_uid（用于去重）。"""
    since = (_now() - timedelta(seconds=DEDUP_WINDOW_SECONDS)).strftime(
        "%Y-%m-%d %H:%M:%S")
    row = conn.execute(
        """SELECT run_uid FROM agent_experience
           WHERE agent_uid=? AND goal=? AND ok=?
             AND created_at >= ?
           ORDER BY id DESC LIMIT 1""",
        (agent_uid, goal, 1 if ok else 0, since),
    ).fetchone()
    return row["run_uid"] if row else None


def record_experience(conn: sqlite3.Connection, agent_uid: str, goal: str,
                      design: Optional[dict], results: list[dict],
                      ok: bool, actor: str = "self") -> Optional[str]:
    """记录一次运行经验。命中去重窗口时返回已有 run_uid，不新增。"""
    dup = _recent_duplicate(conn, agent_uid, goal, ok)
    if dup:
        return dup

    design = design or {}
    tools = [r.get("tool") for r in results]
    result_summary, error_summary = _summarize(results)
    run_uid = _new_run_uid()
    conn.execute(
        """INSERT INTO agent_experience
           (run_uid, agent_uid, goal, design_uid, design_version,
            plan_json, tools_json, ok, result_summary, error_summary)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (run_uid, agent_uid, goal, design.get("design_uid"),
         design.get("version_no"),
         json.dumps([{"tool": r.get("tool"), "args": r.get("args")}
                     for r in results], ensure_ascii=False),
         json.dumps(tools, ensure_ascii=False),
         1 if ok else 0, result_summary, error_summary),
    )
    log(conn, agent_uid, actor, "write", "agent_experience", run_uid,
        detail={"goal": goal, "ok": ok, "tools": tools,
                "design": design.get("design_uid")})
    conn.commit()
    return run_uid


def list_experience(conn: sqlite3.Connection, agent_uid: str,
                    limit: int = 20):
    return conn.execute(
        """SELECT * FROM agent_experience WHERE agent_uid=?
           ORDER BY id DESC LIMIT ?""",
        (agent_uid, max(1, min(int(limit), 200))),
    ).fetchall()


def stats(conn: sqlite3.Connection, agent_uid: str) -> dict:
    """成功率与最常失败的工具（只看最近 200 条）。"""
    rows = conn.execute(
        """SELECT ok, tools_json FROM agent_experience
           WHERE agent_uid=? ORDER BY id DESC LIMIT 200""",
        (agent_uid,),
    ).fetchall()
    total = len(rows)
    ok_count = sum(1 for r in rows if r["ok"])
    fail_tools: dict[str, int] = {}
    for r in rows:
        if r["ok"]:
            continue
        for tool in json.loads(r["tools_json"] or "[]"):
            fail_tools[tool] = fail_tools.get(tool, 0) + 1
    top_fail = sorted(fail_tools.items(), key=lambda kv: -kv[1])[:3]
    return {"total": total, "ok": ok_count,
            "fail": total - ok_count,
            "rate": round(ok_count / total, 3) if total else 0.0,
            "top_fail_tools": top_fail}


def failure_hints(conn: sqlite3.Connection, agent_uid: str,
                  window: int = 20, threshold: int = 2) -> dict[str, int]:
    """最近 window 条经验里，失败次数 ≥ threshold 的工具（经验驱动规划用）。"""
    rows = conn.execute(
        """SELECT ok, tools_json FROM agent_experience
           WHERE agent_uid=? ORDER BY id DESC LIMIT ?""",
        (agent_uid, max(1, min(int(window), 200))),
    ).fetchall()
    counts: dict[str, int] = {}
    for r in rows:
        if r["ok"]:
            continue
        for tool in json.loads(r["tools_json"] or "[]"):
            counts[tool] = counts.get(tool, 0) + 1
    return {t: c for t, c in counts.items() if c >= threshold}


# ============================================================
# 自查
# ============================================================

if __name__ == "__main__":
    import os
    import sys
    import tempfile

    from audit import verify_chain

    db_path = os.path.join(tempfile.gettempdir(), "pmm_learning_selfcheck.db")
    if os.path.exists(db_path):
        os.remove(db_path)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE person_subject (
            agent_uid TEXT PRIMARY KEY, display_name TEXT NOT NULL);
        CREATE TABLE agent_experience (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_uid TEXT NOT NULL UNIQUE, agent_uid TEXT NOT NULL,
            goal TEXT NOT NULL, design_uid TEXT, design_version INTEGER,
            plan_json TEXT, tools_json TEXT, ok INTEGER NOT NULL,
            result_summary TEXT, error_summary TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')));
        CREATE TABLE audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT, audit_uid TEXT NOT NULL UNIQUE,
            agent_uid TEXT, actor_id TEXT NOT NULL, action_type TEXT NOT NULL,
            target_type TEXT, target_uid TEXT, result TEXT NOT NULL,
            detail_json TEXT, prev_hash TEXT, current_hash TEXT NOT NULL,
            created_at TEXT NOT NULL);
    """)
    conn.execute("INSERT INTO person_subject VALUES ('PMM-A','张三')")
    conn.commit()

    design = {"design_uid": "AGD-TEST", "version_no": 1}
    ok_results = [{"tool": "memory.search", "ok": True, "result": []}]
    fail_results = [{"tool": "creative.run", "ok": False,
                     "error": "RuntimeError: 模板缺失"}]

    failures, checks = [], []

    def expect(label, actual, want):
        checks.append(label)
        ok = actual == want
        if not ok:
            failures.append(label)
        print(f"  {'✓' if ok else '✗'} {label}: {actual}（期望 {want}）")

    print("=" * 60)
    print("learning.py 自查")
    print("=" * 60)

    print("\n① 记录成功经验")
    r1 = record_experience(conn, "PMM-A", "找全家福", design, ok_results, True)
    print(f"  run = {r1}")
    expect("编号前缀", r1.startswith("RUN-"), True)

    print("\n② 记录失败经验（不同目标）")
    r2 = record_experience(conn, "PMM-A", "生成家谱", design, fail_results, False)
    expect("两条记录", len(list_experience(conn, "PMM-A")), 2)
    row = list_experience(conn, "PMM-A")[0]
    expect("失败摘要含工具", "creative.run" in row["error_summary"], True)

    print("\n③ 去重窗口（同目标同结果）")
    again = record_experience(conn, "PMM-A", "找全家福", design, ok_results, True)
    expect("命中已有记录", again, r1)
    expect("不新增行", len(list_experience(conn, "PMM-A")), 2)

    print("\n④ 大字段截断")
    long_results = [{"tool": "memory.search", "ok": True,
                     "result": ["x" * 2000]}]
    record_experience(conn, "PMM-A", "长结果", design, long_results, True)
    row = list_experience(conn, "PMM-A")[0]
    expect("结果摘要被截断", len(row["result_summary"]) <= TRUNCATE_CHARS + 1, True)

    print("\n⑤ 统计")
    s = stats(conn, "PMM-A")
    print(f"  {s}")
    expect("总数", s["total"], 3)
    expect("失败数", s["fail"], 1)
    expect("失败工具", s["top_fail_tools"][0][0], "creative.run")

    print("\n⑥ 审计链")
    expect("链完整", bool(verify_chain(conn).get("ok")), True)

    conn.close()
    os.remove(db_path)

    print("\n" + "=" * 60)
    if failures:
        print(f"✗ {len(failures)} 项不一致: {'、'.join(failures)}")
        sys.exit(1)
    print(f"✓ learning.py 自查完成（{len(checks)} 项预期全一致）")
    print("=" * 60)
