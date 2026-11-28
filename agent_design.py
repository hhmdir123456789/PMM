"""PMM 智能体能力设计 —— 个人按能力设计，形成唯一性；功能按设计生成

原则（产品口径）：
  * 一个人 = 一个唯一的本体智能体：能力由主人挑选，不是系统预塞模板
  * 一人一份设计（agent_uid UNIQUE）；设计有唯一编号 AGD-xxx 与内容指纹，
    指纹随设计版本变化 —— 这就是这台智能体的"唯一性"凭证
  * 设计是唯一事实源：能力集合 → 派生工具集 → 规划器可用的动作
  * 能力是"能做什么"，价值内核是"什么不能做"，两者合起来才是完整人格
  * 每次设计变更写审计（含旧能力、新能力、派生工具、版本、指纹）

能力目录（ABILITY_CATALOG）：
  memory      记忆检索与记录
  creative    创造（故事/家谱/相册，含三检查）
  legacy      授权文件（预嘱/遗嘱/伦理审查/资源协议）
  migration   载体 / 副本 / 迁移
  continuity  连续性检查

用法：
  from agent_design import design_agent, get_design, ensure_default_design
  design_agent(conn, uid, ["memory", "creative"], display_name="张三的记忆体")
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from typing import Optional

from audit import log
from migration import write_lifecycle

__all__ = [
    "ABILITY_CATALOG", "DEFAULT_ABILITIES",
    "catalog", "tools_for", "intents_for",
    "design_agent", "get_design", "ensure_default_design",
]

# 能力 → 工具 + 规划意图关键词
ABILITY_CATALOG: dict[str, dict] = {
    "memory": {
        "name": "记忆",
        "desc": "检索、记录、整理主体记忆与会话上下文",
        "tools": ["memory.search", "memory.list", "memory.add",
                  "session.recent"],
        "intents": ["记忆", "回忆", "记得", "找", "查", "搜索",
                    "上次", "之前", "继续", "说到哪", "会话"],
    },
    "creative": {
        "name": "创造",
        "desc": "故事 / 家谱 / 相册，含三检查与发布",
        "tools": ["value_kernel.show", "creative.run"],
        "intents": ["生成", "写一", "写个", "故事", "家谱", "族谱",
                    "回忆录", "相册", "教育"],
    },
    "legacy": {
        "name": "身后事务",
        "desc": "预嘱 / 遗嘱 / 伦理审查 / 资源协议",
        "tools": ["authorization.list"],
        "intents": ["授权", "遗嘱", "预嘱", "协议", "伦理"],
    },
    "migration": {
        "name": "迁移",
        "desc": "载体、副本、迁移与回滚",
        "tools": ["carrier.list", "migration.list"],
        "intents": ["载体", "副本", "迁移", "回滚"],
    },
    "continuity": {
        "name": "连续性",
        "desc": "身份 / 记忆 / 关系 / 审计 / 等级 五项检查",
        "tools": ["continuity.run"],
        "intents": ["连续性", "体检", "健康", "检查"],
    },
    "knowledge": {
        "name": "知识",
        "desc": "硬编码知识条目 / 意图模板 / 场景识别（离线、可编辑）",
        "tools": ["knowledge.search"],
        "intents": ["怎么", "如何", "知识", "流程", "注意", "方法", "办法",
                    "为什么"],
    },
}

DEFAULT_ABILITIES = list(ABILITY_CATALOG.keys())


def catalog() -> list[dict]:
    """能力目录（给界面/CLI 展示）。"""
    return [{"key": key, "name": meta["name"], "desc": meta["desc"],
             "tools": list(meta["tools"]), "intents": list(meta["intents"])}
            for key, meta in ABILITY_CATALOG.items()]


def _validate(abilities: list[str]) -> list[str]:
    if not abilities:
        raise ValueError("至少选择一种能力")
    unknown = [a for a in abilities if a not in ABILITY_CATALOG]
    if unknown:
        raise ValueError(f"未知能力: {unknown}（可选 {list(ABILITY_CATALOG)}）")
    return list(dict.fromkeys(abilities))


def tools_for(abilities: list[str]) -> list[str]:
    """能力 → 工具集（person.info 是底座，恒有）。"""
    tools = {"person.info"}
    for a in abilities:
        tools.update(ABILITY_CATALOG[a]["tools"])
    return sorted(tools)


def intents_for(abilities: list[str]) -> list[str]:
    intents: list[str] = []
    for a in abilities:
        intents.extend(ABILITY_CATALOG[a]["intents"])
    return list(dict.fromkeys(intents))


def _fingerprint(agent_uid: str, abilities: list[str],
                 principles: str, version: int) -> str:
    payload = json.dumps(
        {"agent_uid": agent_uid, "abilities": sorted(abilities),
         "principles": principles or "", "version": version},
        ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def design_agent(conn: sqlite3.Connection, agent_uid: str,
                 abilities: list[str],
                 display_name: Optional[str] = None,
                 principles: Optional[str] = None,
                 actor: str = "self") -> dict:
    """创建/更新能力设计。返回最新设计（含唯一编号、指纹、派生工具）。"""
    abilities = _validate(abilities)
    body = conn.execute(
        "SELECT display_name FROM person_subject WHERE agent_uid=?",
        (agent_uid,),
    ).fetchone()
    if not body:
        raise ValueError(f"主体不存在: {agent_uid}")

    name = display_name if display_name is not None else body["display_name"]
    tools = tools_for(abilities)
    existing = conn.execute(
        "SELECT * FROM agent_design WHERE agent_uid=?", (agent_uid,)
    ).fetchone()

    if existing:
        design_uid = existing["design_uid"]
        version = int(existing["version_no"]) + 1
        new_principles = (principles if principles is not None
                          else (existing["principles"] or ""))
        fingerprint = _fingerprint(agent_uid, abilities, new_principles, version)
        conn.execute(
            """UPDATE agent_design
               SET display_name=?, abilities_json=?, principles=?,
                   fingerprint=?, version_no=?, updated_at=datetime('now')
               WHERE agent_uid=?""",
            (name, json.dumps(abilities, ensure_ascii=False), new_principles,
             fingerprint, version, agent_uid),
        )
        old_abilities = json.loads(existing["abilities_json"] or "[]")
        op = "update"
    else:
        design_uid = f"AGD-{uuid.uuid4().hex[:12].upper()}"
        version = 1
        new_principles = principles or ""
        fingerprint = _fingerprint(agent_uid, abilities, new_principles, version)
        conn.execute(
            """INSERT INTO agent_design
               (design_uid, agent_uid, display_name, abilities_json,
                principles, fingerprint, version_no)
               VALUES (?,?,?,?,?,?,?)""",
            (design_uid, agent_uid, name,
             json.dumps(abilities, ensure_ascii=False), new_principles,
             fingerprint, version),
        )
        old_abilities = []
        op = "create"

    log(conn, agent_uid, actor, "authorize", "agent_design", agent_uid,
        detail={"op": op, "design_uid": design_uid, "version": version,
                "abilities": abilities, "old_abilities": old_abilities,
                "tools": tools, "display_name": name,
                "fingerprint": fingerprint[:16]})

    # 生成智能体 = 永生的起点：第一次设计落一条 define 生命周期事件
    if op == "create":
        write_lifecycle(conn, agent_uid, "define", None, "designed", actor,
                        {"design_uid": design_uid, "version": version,
                         "abilities": abilities,
                         "note": "唯一智能体生成，永生起点"})
    else:
        # 老设计（功能上线前创建）补一条起点事件，保证报告有共同锚点
        has_define = conn.execute(
            "SELECT 1 FROM lifecycle_event WHERE agent_uid=? "
            "AND event_type='define' LIMIT 1", (agent_uid,)).fetchone()
        if not has_define:
            write_lifecycle(conn, agent_uid, "define", None, "designed",
                            actor, {"design_uid": design_uid,
                                    "version": version,
                                    "backfilled": True,
                                    "note": "补录永生起点"})
    conn.commit()
    return get_design(conn, agent_uid)


def get_design(conn: sqlite3.Connection,
               agent_uid: str) -> Optional[dict]:
    row = conn.execute(
        "SELECT * FROM agent_design WHERE agent_uid=?", (agent_uid,)
    ).fetchone()
    if not row:
        return None
    abilities = json.loads(row["abilities_json"] or "[]")
    return {"design_uid": row["design_uid"],
            "agent_uid": row["agent_uid"],
            "display_name": row["display_name"],
            "abilities": abilities,
            "tools": tools_for(abilities),
            "principles": row["principles"] or "",
            "fingerprint": row["fingerprint"],
            "version_no": row["version_no"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"]}


def ensure_default_design(conn: sqlite3.Connection,
                          agent_uid: str) -> dict:
    """没有设计时用默认能力建一份（幂等），保证运行时不空转。"""
    design = get_design(conn, agent_uid)
    if design:
        return design
    return design_agent(conn, agent_uid, DEFAULT_ABILITIES,
                        principles="默认设计：全能力开启，可在界面/CLI 调整")


# ============================================================
# 自查
# ============================================================

if __name__ == "__main__":
    import os
    import sys
    import tempfile

    from audit import verify_chain

    db_path = os.path.join(tempfile.gettempdir(), "pmm_design_selfcheck.db")
    if os.path.exists(db_path):
        os.remove(db_path)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE person_subject (
            agent_uid TEXT PRIMARY KEY, display_name TEXT NOT NULL,
            id_status TEXT NOT NULL DEFAULT 'defining');
        CREATE TABLE agent_design (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            design_uid TEXT NOT NULL UNIQUE, agent_uid TEXT NOT NULL UNIQUE,
            display_name TEXT, abilities_json TEXT NOT NULL, principles TEXT,
            fingerprint TEXT NOT NULL, version_no INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now')));
        CREATE TABLE audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT, audit_uid TEXT NOT NULL UNIQUE,
            agent_uid TEXT, actor_id TEXT NOT NULL, action_type TEXT NOT NULL,
            target_type TEXT, target_uid TEXT, result TEXT NOT NULL,
            detail_json TEXT, prev_hash TEXT, current_hash TEXT NOT NULL,
            created_at TEXT NOT NULL);
        CREATE TABLE lifecycle_event (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_uid TEXT NOT NULL UNIQUE, agent_uid TEXT NOT NULL,
            event_type TEXT NOT NULL, from_status TEXT, to_status TEXT,
            operator_id TEXT, detail_json TEXT, audit_id INTEGER,
            created_at TEXT NOT NULL DEFAULT (datetime('now')));
    """)
    conn.executemany(
        "INSERT INTO person_subject (agent_uid, display_name) VALUES (?,?)",
        [("PMM-A", "张三"), ("PMM-B", "李四")])
    conn.commit()

    failures, checks = [], []

    def expect(label, actual, want):
        checks.append(label)
        ok = actual == want
        if not ok:
            failures.append(label)
        print(f"  {'✓' if ok else '✗'} {label}: {actual}（期望 {want}）")

    print("=" * 60)
    print("agent_design.py 自查")
    print("=" * 60)

    print("\n① 能力目录")
    cat = catalog()
    expect("能力数量", len(cat), len(ABILITY_CATALOG))
    expect("每项有能力键/工具", all(c["key"] and c["tools"] for c in cat), True)

    print("\n② 首次设计（唯一编号 + 指纹）")
    d = design_agent(conn, "PMM-A", ["memory", "creative"],
                     display_name="张三的记忆体", principles="家庭优先")
    print(f"  uid={d['design_uid']}  v{d['version_no']}  "
          f"fp={d['fingerprint'][:12]}  tools={d['tools']}")
    expect("编号前缀", d["design_uid"].startswith("AGD-"), True)
    expect("指纹长度", len(d["fingerprint"]), 64)
    expect("版本", d["version_no"], 1)
    expect("工具包含检索", "memory.search" in d["tools"], True)
    expect("工具包含生成", "creative.run" in d["tools"], True)
    expect("未启用能力的工具不在", "carrier.list" in d["tools"], False)
    expect("底座工具恒有", "person.info" in d["tools"], True)

    print("\n③ 更新设计（编号不变、指纹变化、版本+1）")
    d2 = design_agent(conn, "PMM-A", ["memory", "migration"])
    print(f"  uid={d2['design_uid']}  v{d2['version_no']}  "
          f"fp={d2['fingerprint'][:12]}  tools={d2['tools']}")
    expect("编号保持", d2["design_uid"], d["design_uid"])
    expect("指纹变化", d2["fingerprint"] == d["fingerprint"], False)
    expect("版本", d2["version_no"], 2)
    expect("新增迁移工具", "carrier.list" in d2["tools"], True)
    expect("移除创造工具", "creative.run" in d2["tools"], False)

    print("\n④ 唯一性：不同主体不同编号/指纹")
    db = design_agent(conn, "PMM-B", ["memory"])
    expect("编号不同", db["design_uid"] == d2["design_uid"], False)
    expect("指纹不同", db["fingerprint"] == d2["fingerprint"], False)

    print("\n⑤ 非法能力被拒")
    try:
        design_agent(conn, "PMM-A", ["memory", "telepathy"])
        print("  ✗ 未拦截")
        failures.append("非法能力")
    except ValueError as e:
        print(f"  ✓ 已拦截: {e}")
    try:
        design_agent(conn, "PMM-A", [])
        failures.append("空能力")
        print("  ✗ 空能力未拦截")
    except ValueError as e:
        print(f"  ✓ 空能力已拦截: {e}")

    print("\n⑥ 默认设计幂等")
    d3 = ensure_default_design(conn, "PMM-A")
    d4 = ensure_default_design(conn, "PMM-A")
    expect("已有设计不覆盖", d3["version_no"], d4["version_no"])

    print("\n⑦ 永生起点事件（生成智能体 = 开始）")
    n = conn.execute(
        "SELECT COUNT(*) FROM lifecycle_event WHERE event_type='define'"
    ).fetchone()[0]
    print(f"  define 事件 = {n}")
    expect("每个主体一条起点事件", n, 2)

    print("\n⑧ 审计链")
    expect("链完整", bool(verify_chain(conn).get("ok")), True)

    conn.close()
    os.remove(db_path)

    print("\n" + "=" * 60)
    if failures:
        print(f"✗ {len(failures)} 项不一致: {'、'.join(failures)}")
        sys.exit(1)
    print(f"✓ agent_design.py 自查完成（{len(checks)} 项预期全一致）")
    print("=" * 60)
