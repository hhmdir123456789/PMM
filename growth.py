"""PMM 自我成长 —— 硬编码能力 + 经验演化

定义（v2）：
  智能体 = 以硬编码实现功能与价值的、能自我成长的仿生体。
    * 硬编码：价值内核、能力→工具映射、知识语料、规则与检查（离线、可解释、可审计）
    * 仿生：器官 + 事件总线（海马体/大脑/审查/执行/学习/成长）
    * 自我成长：经验驱动规划降级、能力设计演进、知识语料沉淀

本模块只做三件事：
  1. manifest()  把"哪些是硬编码、哪些是学来的"讲清楚
  2. metrics()   成长度量（经验、设计版本、知识条数、失败工具、贡献）
  3. propose()/apply()  能力演进建议与落库（保守：只在证据充分时建议删减）

用法：
  from growth import manifest, metrics, propose, apply
  m = metrics(conn, agent_uid)
  p = propose(conn, agent_uid)
  if p["actions"]: apply(conn, agent_uid, p)
"""
from __future__ import annotations

import json
import sqlite3

from agent_design import ABILITY_CATALOG, design_agent, ensure_default_design
from knowledge import SCENE_KEYWORDS, list_entries
from learning import failure_hints, list_experience, stats as experience_stats
from persona import get_persona
from value_kernel import get_value_kernel

__all__ = ["DEFINITION", "manifest", "metrics", "propose", "apply"]

DEFINITION = "以硬编码实现功能与价值的、能自我成长的仿生智能体"


def _count(conn: sqlite3.Connection, sql: str, args=()) -> int:
    row = conn.execute(sql, args).fetchone()
    return int(row[0]) if row else 0


def metrics(conn: sqlite3.Connection, agent_uid: str) -> dict:
    design = ensure_default_design(conn, agent_uid)
    exp = experience_stats(conn, agent_uid)
    entries = list_entries()
    persona = get_persona(conn, agent_uid)
    level = conn.execute(
        "SELECT contribution_total_family, contribution_total_social, "
        "contribution_total_world FROM level_status WHERE agent_uid=?",
        (agent_uid,)).fetchone()
    contrib = 0.0
    if level:
        contrib = round(float(level["contribution_total_family"])
                        + float(level["contribution_total_social"])
                        + float(level["contribution_total_world"]), 2)

    design_versions = _count(
        conn, "SELECT COUNT(*) FROM audit_log WHERE agent_uid=? "
              "AND target_type='agent_design'", (agent_uid,))
    hints = failure_hints(conn, agent_uid)

    return {
        "agent_uid": agent_uid,
        "design_uid": design["design_uid"],
        "design_version": design["version_no"],
        "design_updates": design_versions,
        "abilities": list(design["abilities"]),
        "tools": len(design["tools"]),
        "experience_total": exp["total"],
        "experience_rate": exp["rate"],
        "failure_hints": hints,
        "knowledge_entries": len(entries),
        "persona_version": (persona or {}).get("version_no", 0),
        "memories": _count(conn, "SELECT COUNT(*) FROM memory_item "
                                 "WHERE agent_uid=?", (agent_uid,)),
        "relations": _count(conn, "SELECT COUNT(*) FROM person_relation "
                                  "WHERE agent_uid=?", (agent_uid,)),
        "contribution": contrib,
    }


def manifest(conn: sqlite3.Connection, agent_uid: str) -> dict:
    design = ensure_default_design(conn, agent_uid)
    kernel = get_value_kernel(conn, agent_uid)
    persona = get_persona(conn, agent_uid)
    entries = list_entries()
    hints = failure_hints(conn, agent_uid)
    recent = list_experience(conn, agent_uid, limit=20)

    return {
        "definition": DEFINITION,
        "agent_uid": agent_uid,
        "hard_coded": {
            "value_kernel": {
                "kernel_uid": (kernel or {}).get("kernel_uid"),
                "constraints": ((kernel or {}).get("constraints")
                                or []),
            },
            "abilities": [
                {"key": key, "name": meta["name"],
                 "tools": list(meta["tools"]),
                 "intents": list(meta["intents"])}
                for key, meta in ABILITY_CATALOG.items()
                if key in design["abilities"]
            ],
            "knowledge": {
                "entries": len(entries),
                "kinds": sorted({e["kind"] for e in entries}),
                "scenes": list(SCENE_KEYWORDS),
            },
            "persona": {
                "persona_uid": (persona or {}).get("persona_uid"),
                "traits": (persona or {}).get("traits") or [],
                "style": (persona or {}).get("style") or "",
                "taboo": (persona or {}).get("taboo") or "",
            },
            "rules": {
                "planning": "关键词意图合并 + 反复失败工具降级 + 能力白名单",
                "checks": ["signature", "value", "compliance"],
                "gates": ["proxy(E2+)", "export_world(E3)"],
            },
        },
        "learned": {
            "experience": experience_stats(conn, agent_uid),
            "recent_runs": [{"run_uid": r["run_uid"], "goal": r["goal"],
                             "ok": bool(r["ok"])} for r in recent[:5]],
            "failure_hints": hints,
            "design_version": design["version_no"],
            "design_uid": design["design_uid"],
        },
    }


def propose(conn: sqlite3.Connection, agent_uid: str) -> dict:
    """能力演进建议（保守）：只有"全部工具反复失败且近期无成功"才建议删能力。"""
    design = ensure_default_design(conn, agent_uid)
    abilities = list(design["abilities"])
    hints = failure_hints(conn, agent_uid)
    recent = list_experience(conn, agent_uid, limit=20)
    succeeded: set[str] = set()
    for r in recent:
        if not r["ok"]:
            continue
        succeeded.update(json.loads(r["tools_json"] or "[]"))

    actions = []
    for key in abilities:
        tools = set(ABILITY_CATALOG[key]["tools"])
        if not tools:
            continue
        if tools <= set(hints) and not (tools & succeeded):
            actions.append({
                "type": "remove_ability",
                "ability": key,
                "reason": f"工具反复失败且近期无成功: {sorted(tools)}",
            })

    if not actions:
        verdict = "保持现状：没有足够证据支持能力删减"
    else:
        verdict = f"建议 {len(actions)} 项调整（需人工确认后再 apply）"

    return {"agent_uid": agent_uid, "actions": actions,
            "verdict": verdict,
            "basis": {"abilities": abilities, "failure_hints": hints,
                      "succeeded_tools": sorted(succeeded),
                      "design_version": design["version_no"]}}


def apply(conn: sqlite3.Connection, agent_uid: str,
          proposal: dict, actor: str = "self") -> dict:
    """按建议重设能力设计（版本 +1，写审计与 define 生命周期不变）。"""
    current = list(proposal["basis"]["abilities"])
    remove = {a["ability"] for a in proposal.get("actions") or []
              if a.get("type") == "remove_ability"}
    new = [a for a in current if a not in remove]
    if not new:
        raise ValueError("不能把能力清空")
    if set(new) == set(current):
        return ensure_default_design(conn, agent_uid)
    return design_agent(conn, agent_uid, new, actor=actor,
                        principles="自我成长：依据经验收敛能力")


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
    from learning import record_experience

    db_path = os.path.join(tempfile.gettempdir(), "pmm_growth_selfcheck.db")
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
    print("growth.py 自查")
    print("=" * 60)

    print("\n① 定义与 manifest")
    m = manifest(conn, uid)
    print(f"  definition = {m['definition']}")
    expect("定义含硬编码", "硬编码" in m["definition"], True)
    expect("有硬编码层", len(m["hard_coded"]), 5)
    expect("有价值内核", bool(m["hard_coded"]["value_kernel"]["constraints"]), True)
    expect("有学习层", "experience" in m["learned"], True)

    print("\n② 成长度量")
    met = metrics(conn, uid)
    print(f"  metrics = {met}")
    expect("设计版本", met["design_version"], 1)
    expect("工具数", met["tools"], 12)
    expect("知识条数 > 0", met["knowledge_entries"] > 0, True)

    print("\n③ 无证据时保持现状")
    p0 = propose(conn, uid)
    expect("无动作", p0["actions"], [])
    expect("结论", p0["verdict"].startswith("保持现状"), True)

    print("\n④ 连续失败后建议收敛能力")
    for g in ("查一次知识", "再查一次知识"):
        record_experience(conn, uid, g, {"design_uid": "AGD-X", "version_no": 1},
                          [{"tool": "knowledge.search", "ok": False,
                            "error": "Timeout"}], False)
    p = propose(conn, uid)
    print(f"  actions = {p['actions']}")
    expect("建议删知识能力", p["actions"][0]["ability"], "knowledge")

    d = apply(conn, uid, p)
    print(f"  v{d['version_no']} abilities={d['abilities']}")
    expect("能力已收敛", "knowledge" in d["abilities"], False)
    expect("版本 +1", d["version_no"], 2)

    print("\n⑤ 审计链")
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
    print(f"✓ growth.py 自查完成（{len(checks)} 项预期全一致）")
    print("=" * 60)
