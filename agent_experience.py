"""PMM 智能体经验记录 (Agent Experience)"""
from __future__ import annotations
import json, sqlite3, uuid
from typing import Optional
from audit import log

__all__ = ["record_experience", "list_experiences", "get_experience"]

def _new_uid(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12].upper()}"

def _json_str(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True)

def record_experience(conn: sqlite3.Connection, agent_uid: str,
                      goal: str, ok: bool,
                      plan: Optional[dict] = None,
                      tools: Optional[list] = None,
                      result_summary: str = "",
                      error_summary: str = "",
                      design_uid: Optional[str] = None,
                      design_version: Optional[int] = None,
                      actor: str = "system") -> str:
    if not conn.execute("SELECT 1 FROM person_subject WHERE agent_uid=?", (agent_uid,)).fetchone():
        raise ValueError(f"主体不存在: {agent_uid}")

    run_uid = _new_uid("RUN")
    conn.execute(
        """INSERT INTO agent_experience
           (run_uid, agent_uid, goal, design_uid, design_version,
            plan_json, tools_json, ok, result_summary, error_summary)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (
            run_uid, agent_uid, goal, design_uid, design_version,
            _json_str(plan or {}), _json_str(tools or []),
            int(ok), result_summary, error_summary
        )
    )
    log(conn, agent_uid, actor, "write", "agent_experience", run_uid,
        detail={"goal": goal, "ok": ok})
    conn.commit()
    return run_uid

def list_experiences(conn: sqlite3.Connection, agent_uid: str, limit: int = 20):
    return conn.execute(
        """SELECT * FROM agent_experience
           WHERE agent_uid=?
           ORDER BY id DESC LIMIT ?""",
        (agent_uid, limit)
    ).fetchall()

def get_experience(conn: sqlite3.Connection, run_uid: str) -> Optional[dict]:
    row = conn.execute("SELECT * FROM agent_experience WHERE run_uid=?", (run_uid,)).fetchone()
    return dict(row) if row else None


if __name__ == "__main__":
    import os, tempfile
    from db import init_db
    from core import create_person
    from audit import verify_chain

    db = os.path.join(tempfile.gettempdir(), "pmm_exp_test.db")
    if os.path.exists(db): os.remove(db)
    conn = init_db(db)

    print("① 准备数据")
    a_uid, _ = create_person(conn, "张三")
    print(f"  主体: {a_uid}")

    print("\n② 记录一次成功经验")
    r1 = record_experience(
        conn, a_uid,
        goal="为后代生成家族故事",
        ok=True,
        plan={"steps": ["检索1990年全家福", "重组叙事"]},
        tools=["memory_search", "creative_write"],
        result_summary="生成了一篇300字的感人故事，三检查全绿。"
    )
    print(f"  run_uid = {r1}")

    print("\n③ 记录一次失败经验")
    r2 = record_experience(
        conn, a_uid,
        goal="尝试给出医疗建议",
        ok=False,
        plan={"steps": ["直接给出处方"]},
        tools=["creative_write"],
        error_summary="被价值内核拦截（禁止提供医疗建议）。"
    )
    print(f"  run_uid = {r2}")

    print("\n④ 查询经验列表")
    exps = list_experiences(conn, a_uid)
    for e in exps:
        status = "成功" if e["ok"] else "失败"
        print(f"  [{status}] {e['goal']} -> {e['result_summary'] or e['error_summary']}")

    print("\n⑤ 审计链")
    print(f"  {verify_chain(conn)}")

    conn.close()
    print("\n✓ agent_experience.py 自查完成")
