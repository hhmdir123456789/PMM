"""PMM 永生报告 —— 把「延续一个人」的证据聚在一起

三根柱子：
  延续 Continuity：身份 / 记忆 / 关系 / 人格档案
  价值 Value    ：家庭 / 社会 / 世界 三类贡献积分 + 创作输出
  永生 Eternity ：E0-E3 等级 + 传承人 + 授权文件 + 迁移/封存事件

E 等级（与 level_status.eternal_status 对齐）：
  E0 未启动：只有本地记录，不对外代理
  E1 传承型：记忆与作品可被家人继承、查阅
  E2 代理型：子智能体可在授权范围内代答
  E3 延续型：人格 + 记忆 + 价值长期运行（需伦理审查与授权文件）

报告只读：不写审计、不改任何表，随时可以给人看。

用法：
  from eternity import build_report, format_report
  print(format_report(build_report(conn, agent_uid)))
"""
from __future__ import annotations

import sqlite3

from agent_design import get_design
from learning import stats as experience_stats
from level_gate import summary as gate_summary
from persona import get_persona, get_persona_or_none
from value_kernel import get_value_kernel

__all__ = ["ETERNAL_MEANING", "build_report", "format_report"]

ETERNAL_MEANING = {
    "E0": "起点：唯一智能体已生成，记忆与人格开始沉淀（仅本地，不代理）",
    "E1": "传承型：记忆与作品可被家人继承、查阅",
    "E2": "代理型：子智能体可在授权范围内代答",
    "E3": "延续型：人格 + 记忆 + 价值长期运行（需伦理审查与授权文件）",
}


def _count(conn: sqlite3.Connection, sql: str, args=()) -> int:
    row = conn.execute(sql, args).fetchone()
    return int(row[0]) if row else 0


def build_report(conn: sqlite3.Connection, agent_uid: str) -> dict:
    person = conn.execute(
        "SELECT * FROM person_subject WHERE agent_uid=?", (agent_uid,)
    ).fetchone()
    if not person:
        raise ValueError(f"主体不存在: {agent_uid}")

    design = get_design(conn, agent_uid)
    kernel = get_value_kernel(conn, agent_uid)
    persona = get_persona_or_none(conn, agent_uid)

    level = conn.execute(
        "SELECT * FROM level_status WHERE agent_uid=?", (agent_uid,)
    ).fetchone()
    run_level = level["run_level"] if level else "L0"
    eternal = level["eternal_status"] if level else "E0"

    counts = {
        "memories": _count(conn, "SELECT COUNT(*) FROM memory_item WHERE agent_uid=?", (agent_uid,)),
        "relations": _count(conn, "SELECT COUNT(*) FROM person_relation WHERE agent_uid=?", (agent_uid,)),
        "media": _count(conn, "SELECT COUNT(*) FROM memory_media WHERE agent_uid=?", (agent_uid,)),
        "authorizations": _count(conn, "SELECT COUNT(*) FROM authorization_document WHERE agent_uid=?", (agent_uid,)),
        "authorizations_active": _count(
            conn, "SELECT COUNT(*) FROM authorization_document "
                  "WHERE agent_uid=? AND status='active'", (agent_uid,)),
        "creative_outputs": _count(conn, "SELECT COUNT(*) FROM creative_output WHERE agent_uid=?", (agent_uid,)),
        "inheritors": _count(
            conn, "SELECT COUNT(*) FROM access_policy "
                  "WHERE agent_uid=? AND subject_role='inheritor'", (agent_uid,)),
    }

    contrib_row = level
    contribution = {
        "family": float(contrib_row["contribution_total_family"]) if contrib_row else 0.0,
        "social": float(contrib_row["contribution_total_social"]) if contrib_row else 0.0,
        "world": float(contrib_row["contribution_total_world"]) if contrib_row else 0.0,
    }
    contribution["total"] = round(sum(contribution.values()), 2)

    migrations = {
        "success": _count(conn, "SELECT COUNT(*) FROM migration_record WHERE agent_uid=? AND status='success'", (agent_uid,)),
        "rolled_back": _count(conn, "SELECT COUNT(*) FROM migration_record WHERE agent_uid=? AND status='rolled_back'", (agent_uid,)),
        "failed": _count(conn, "SELECT COUNT(*) FROM migration_record WHERE agent_uid=? AND status='failed'", (agent_uid,)),
    }

    exp = experience_stats(conn, agent_uid)
    life = conn.execute(
        "SELECT event_type, from_status, to_status, created_at "
        "FROM lifecycle_event WHERE agent_uid=? ORDER BY id DESC LIMIT 1",
        (agent_uid,),
    ).fetchone()
    define = conn.execute(
        "SELECT created_at, detail_json FROM lifecycle_event "
        "WHERE agent_uid=? AND event_type='define' ORDER BY id ASC LIMIT 1",
        (agent_uid,),
    ).fetchone()
    if define and "backfilled" in (define["detail_json"] or ""):
        # 老设计补录的起点事件时间不准，用设计创建时间
        started_at = (design or {}).get("created_at")
    else:
        started_at = (define["created_at"] if define
                      else (design or {}).get("created_at"))

    readiness = {
        "identity": True,
        "design": bool(design),
        "value_kernel": bool(kernel),
        "persona": bool(persona),
        "memory": counts["memories"] > 0,
        "relations": counts["relations"] > 0,
        "authorization": counts["authorizations_active"] > 0,
        "inheritor": counts["inheritors"] > 0,
    }
    readiness["score"] = f"{sum(1 for v in readiness.values() if v is True)}" \
                         f"/{len([k for k in readiness if k != 'score'])}"

    return {
        "agent_uid": agent_uid,
        "display_name": person["display_name"],
        "id_status": person["id_status"],
        "level": {"run_level": run_level, "eternal_status": eternal,
                  "meaning": ETERNAL_MEANING.get(eternal, "未定义")},
        "eternity_started": bool(design),
        "started_at": started_at,
        "design": design,
        "kernel": kernel,
        "persona": persona,
        "counts": counts,
        "contribution": contribution,
        "migrations": migrations,
        "experience": exp,
        "gates": gate_summary(conn, agent_uid),
        "last_lifecycle": dict(life) if life else None,
        "readiness": readiness,
    }


def format_report(r: dict) -> str:
    lines = [
        f"永生报告 · {r['display_name']}（{r['agent_uid']}）",
        "=" * 56,
        f"身份状态 : {r['id_status']}",
        f"永生等级 : {r['level']['eternal_status']} / 运行等级 {r['level']['run_level']}",
        f"           {r['level']['meaning']}",
        f"永生起点 : {r.get('started_at') or '-'}（生成唯一智能体即开始）",
        "",
        "— 延续 —",
    ]
    d = r.get("design")
    lines.append(f"唯一设计 : {d['design_uid']} v{d['version_no']}  "
                 f"指纹 {d['fingerprint'][:16]}…" if d
                 else "唯一设计 : （未设计）")
    if d:
        lines.append(f"能力     : {', '.join(d['abilities'])}")
    p = r.get("persona")
    if p:
        lines.append(f"人格     : {p['persona_uid']} v{p['version_no']}  "
                     f"性格={','.join(p['traits'])}")
        lines.append(f"语体     : {p['style'] or '-'}")
        lines.append(f"禁忌     : {p['taboo'] or '-'}")
    else:
        lines.append("人格     : （未登记）")
    k = r.get("kernel")
    lines.append(f"价值内核 : {(k or {}).get('kernel_uid') or '（缺失）'}"
                 f"  约束 {len((k or {}).get('constraints') or [])} 条")
    c = r["counts"]
    lines += [
        f"记忆     : {c['memories']} 条（媒体 {c['media']} 个）",
        f"关系     : {c['relations']} 条",
        f"授权文件 : {c['authorizations']} 份（生效 {c['authorizations_active']} 份）",
        "",
        "— 价值 —",
        f"家庭/社会/世界 : {r['contribution']['family']} / "
        f"{r['contribution']['social']} / {r['contribution']['world']}"
        f"   合计 {r['contribution']['total']}",
        f"创作输出 : {c['creative_outputs']} 份",
        f"经验     : {r['experience']['total']} 条，成功率 {r['experience']['rate']:.1%}",
        "",
        "— 永生 —",
        f"迁移     : 成功 {r['migrations']['success']} / 回滚 {r['migrations']['rolled_back']}"
        f" / 失败 {r['migrations']['failed']}",
        f"传承人   : {c['inheritors']} 位（access_policy.inheritor）",
    ]
    g = r.get("gates") or {}
    proxy = g.get("proxy") or {}
    world = g.get("export_world") or {}
    lines.append(
        f"代理资格 : {'允许' if proxy.get('allowed') else '拒绝'}"
        + (f"（{proxy.get('reason')}）" if proxy.get("reason") else ""))
    lines.append(
        f"对外发布 : {'允许' if world.get('allowed') else '拒绝'}"
        + (f"（{world.get('reason')}）" if world.get("reason") else ""))
    life = r.get("last_lifecycle")
    if life:
        lines.append(f"最近事件 : {life['event_type']} "
                     f"{life['from_status'] or '-'} → {life['to_status'] or '-'} "
                     f"@ {life['created_at']}")
    else:
        lines.append("最近事件 : -")
    lines += [
        "",
        f"就绪度   : {r['readiness']['score']}",
        "  " + "  ".join(f"{k}={'OK' if v else '缺'}"
                        for k, v in r["readiness"].items() if k != "score"),
    ]
    return "\n".join(lines)


# ============================================================
# 自查
# ============================================================

if __name__ == "__main__":
    import os
    import sys
    import tempfile

    from core import add_memory, add_relation, create_family, create_person
    from db import init_db
    from agent_design import design_agent
    from legacy import add_document
    from persona import design_persona

    db_path = os.path.join(tempfile.gettempdir(), "pmm_eternity_selfcheck.db")
    for suffix in ("", "-wal", "-shm"):
        f = db_path + suffix
        if os.path.exists(f):
            os.remove(f)

    conn = init_db(db_path)
    _fam, fam_id = create_family(conn, "张氏家族", "CN-4403")
    a_uid, _ = create_person(conn, "张三", family_node_id=fam_id)
    add_memory(conn, a_uid, "1990年全家福")
    add_relation(conn, a_uid, "PMM-FATHER", "father", "父亲")
    design_agent(conn, a_uid, ["memory", "creative"],
                 display_name="张三的记忆体", principles="家庭优先")
    design_persona(conn, a_uid, ["念旧", "节俭"], style="短句",
                   taboo="葬礼细节")
    add_document(conn, a_uid, "will", signed_by="张三",
                 effective_at="2026-01-01")
    conn.execute(
        "UPDATE level_status SET run_level='L3', eternal_status='E1' "
        "WHERE agent_uid=?", (a_uid,))
    conn.commit()

    failures, checks = [], []

    def expect(label, actual, want):
        checks.append(label)
        ok = actual == want
        if not ok:
            failures.append(label)
        print(f"  {'✓' if ok else '✗'} {label}: {actual}（期望 {want}）")

    print("=" * 60)
    print("eternity.py 自查")
    print("=" * 60)

    print("\n① 报告结构")
    r = build_report(conn, a_uid)
    expect("记忆数", r["counts"]["memories"], 1)
    expect("关系数", r["counts"]["relations"], 1)
    expect("授权数", r["counts"]["authorizations"], 1)
    expect("设计编号", r["design"]["design_uid"].startswith("AGD-"), True)
    expect("人格编号", r["persona"]["persona_uid"].startswith("PER-"), True)
    expect("永生等级", r["level"]["eternal_status"], "E1")
    expect("等级含义非空", bool(r["level"]["meaning"]), True)

    print("\n② 就绪度")
    print(f"  score = {r['readiness']['score']}  {r['readiness']}")
    expect("就绪度含身份/设计/内核/人格", all(
        r["readiness"][k] for k in ("identity", "design", "value_kernel",
                                    "persona")), True)

    print("\n③ 文本报告")
    text = format_report(r)
    print(text)
    expect("含永生等级", "传承型" in text, True)
    expect("含唯一设计", "AGD-" in text, True)
    expect("含传承人", "传承人" in text, True)
    expect("含永生起点", "永生起点" in text, True)
    expect("起点时间非空", bool(r["started_at"]), True)
    expect("E0 语义是起点", "起点" in ETERNAL_MEANING["E0"], True)

    print("\n④ 只读性（报告不写库）")
    before = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    build_report(conn, a_uid)
    after = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    expect("审计条数不变", after, before)

    print("\n⑤ 无设计/无人格时降级不崩")
    b_uid, _ = create_person(conn, "李四")
    rb = build_report(conn, b_uid)
    expect("无设计", rb["design"], None)
    expect("无人格", rb["persona"], None)
    expect("可格式化", "未设计" in format_report(rb), True)

    conn.close()
    for suffix in ("", "-wal", "-shm"):
        f = db_path + suffix
        if os.path.exists(f):
            os.remove(f)

    print("\n" + "=" * 60)
    if failures:
        print(f"✗ {len(failures)} 项不一致: {'、'.join(failures)}")
        sys.exit(1)
    print(f"✓ eternity.py 自查完成（{len(checks)} 项预期全一致）")
    print("=" * 60)
