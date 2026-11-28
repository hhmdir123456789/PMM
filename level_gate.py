"""PMM 永生等级闸门 —— E0~E3 决定"能不能替这个人说话"

设计（P2）：
  * 生成智能体是起点（E0），等级越高，能替这个人做的事越多
  * proxy（代答）：E2 起允许，且必须有生效授权文件（在授权范围内代答）
  * E3 额外要求：伦理审查文件生效 + 至少一位传承人（access_policy.inheritor）
  * export_world（对外发布）：只允许 E3，并且伦理/授权齐全
  * 闸门只读：只判断，不写库；拒绝时返回缺什么，不抛底层异常

用法：
  from level_gate import evaluate, summary
  gate = evaluate(conn, agent_uid, "proxy")
  if not gate["allowed"]:
      print(gate["reason"], gate["missing"])
"""
from __future__ import annotations

import sqlite3

__all__ = ["ACTIONS", "LEVEL_RANK", "evaluate", "summary"]

LEVEL_RANK = {"E0": 0, "E1": 1, "E2": 2, "E3": 3}
ACTIONS = ("proxy", "export_world")

AUTH_TYPES = ("pre_death", "will", "resource_agreement", "ethics_review")


def _level(conn: sqlite3.Connection, agent_uid: str) -> str:
    row = conn.execute(
        "SELECT eternal_status FROM level_status WHERE agent_uid=?",
        (agent_uid,)).fetchone()
    return (row["eternal_status"] if row else "E0") or "E0"


def _active_docs(conn: sqlite3.Connection, agent_uid: str,
                 types: tuple[str, ...]) -> int:
    marks = ",".join("?" * len(types))
    row = conn.execute(
        f"""SELECT COUNT(*) AS c FROM authorization_document
            WHERE agent_uid=? AND status='active' AND doc_type IN ({marks})""",
        (agent_uid, *types)).fetchone()
    return int(row["c"]) if row else 0


def _inheritors(conn: sqlite3.Connection, agent_uid: str) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM access_policy "
        "WHERE agent_uid=? AND subject_role='inheritor'",
        (agent_uid,)).fetchone()
    return int(row["c"]) if row else 0


def evaluate(conn: sqlite3.Connection, agent_uid: str,
             action: str = "proxy") -> dict:
    """判断某个动作在当前等级下是否允许，返回原因与缺口。"""
    if action not in ACTIONS:
        raise ValueError(f"未知动作: {action}（可选 {ACTIONS}）")
    level = _level(conn, agent_uid)
    rank = LEVEL_RANK.get(level, 0)
    missing: list[str] = []
    reason = None
    allowed = False

    if action == "proxy":
        if rank < LEVEL_RANK["E2"]:
            reason = f"等级不足：代答需 E2，当前 {level}"
        elif level == "E3":
            if _active_docs(conn, agent_uid, ("ethics_review",)) == 0:
                missing.append("伦理审查（ethics_review 生效文件）")
            if _active_docs(conn, agent_uid, AUTH_TYPES) == 0:
                missing.append("授权文件（任意类型生效）")
            if _inheritors(conn, agent_uid) == 0:
                missing.append("传承人（access_policy.inheritor）")
            allowed = not missing
            reason = None if allowed else "E3 代答还需补齐：" + "、".join(missing)
        else:  # E2
            if _active_docs(conn, agent_uid, AUTH_TYPES) == 0:
                missing.append("授权文件（任意类型生效）")
                reason = "E2 代答需先有生效授权文件"
            else:
                allowed = True

    elif action == "export_world":
        if rank < LEVEL_RANK["E3"]:
            reason = f"等级不足：对外发布需 E3，当前 {level}"
        else:
            if _active_docs(conn, agent_uid, ("ethics_review",)) == 0:
                missing.append("伦理审查（ethics_review 生效文件）")
            if _active_docs(conn, agent_uid, AUTH_TYPES) == 0:
                missing.append("授权文件（任意类型生效）")
            if _inheritors(conn, agent_uid) == 0:
                missing.append("传承人（access_policy.inheritor）")
            allowed = not missing
            reason = None if allowed else "对外发布还需补齐：" + "、".join(missing)

    return {"action": action, "level": level, "allowed": allowed,
            "reason": reason, "missing": missing,
            "active_authorizations": _active_docs(conn, agent_uid, AUTH_TYPES),
            "inheritors": _inheritors(conn, agent_uid)}


def summary(conn: sqlite3.Connection, agent_uid: str) -> dict:
    return {action: evaluate(conn, agent_uid, action) for action in ACTIONS}


# ============================================================
# 自查
# ============================================================

if __name__ == "__main__":
    import os
    import sys
    import tempfile

    from audit import verify_chain
    from core import create_person, set_level
    from db import init_db
    from legacy import add_document
    from policy import add_policy

    db_path = os.path.join(tempfile.gettempdir(), "pmm_gate_selfcheck.db")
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
    print("level_gate.py 自查")
    print("=" * 60)

    print("\n① E0/E1：代答被拒")
    g0 = evaluate(conn, uid, "proxy")
    print(f"  E0 -> {g0['allowed']}  {g0['reason']}")
    expect("E0 拒绝", g0["allowed"], False)
    set_level(conn, uid, eternal_status="E1")
    g1 = evaluate(conn, uid, "proxy")
    expect("E1 拒绝", g1["allowed"], False)

    print("\n② E2：无授权仍拒")
    set_level(conn, uid, eternal_status="E2")
    g2 = evaluate(conn, uid, "proxy")
    print(f"  E2 无授权 -> {g2['allowed']}  缺: {g2['missing']}")
    expect("E2 无授权拒绝", g2["allowed"], False)
    expect("缺授权", g2["missing"], ["授权文件（任意类型生效）"])

    print("\n③ E2 + 生效授权：允许")
    doc = add_document(conn, uid, "will", signed_by="张三",
                       effective_at="2026-01-01")
    g3 = evaluate(conn, uid, "proxy")
    print(f"  E2 + will({doc}) -> {g3['allowed']}")
    expect("E2 有授权允许", g3["allowed"], True)

    print("\n④ E3：缺伦理/传承人时拒绝")
    set_level(conn, uid, eternal_status="E3")
    g4 = evaluate(conn, uid, "proxy")
    print(f"  E3 缺 -> {g4['allowed']}  缺: {g4['missing']}")
    expect("E3 缺伦理", "伦理审查（ethics_review 生效文件）" in g4["missing"], True)
    expect("E3 缺传承人", "传承人（access_policy.inheritor）" in g4["missing"], True)

    print("\n⑤ E3 补齐伦理 + 传承人：允许")
    add_document(conn, uid, "ethics_review", signed_by="家委会",
                 effective_at="2026-01-01")
    add_policy(conn, uid, "memory", "inheritor", "read", actor="self")
    g5 = evaluate(conn, uid, "proxy")
    print(f"  E3 齐全 -> {g5['allowed']}  {g5['reason']}")
    expect("E3 允许", g5["allowed"], True)

    print("\n⑥ 对外发布：E3 才允许")
    expect("E3 export 允许", evaluate(conn, uid, "export_world")["allowed"], True)
    set_level(conn, uid, eternal_status="E2")
    expect("E2 export 拒绝", evaluate(conn, uid, "export_world")["allowed"], False)

    print("\n⑦ 汇总与审计")
    s = summary(conn, uid)
    expect("汇总含 proxy/export", sorted(s), ["export_world", "proxy"])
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
    print(f"✓ level_gate.py 自查完成（{len(checks)} 项预期全一致）")
    print("=" * 60)
