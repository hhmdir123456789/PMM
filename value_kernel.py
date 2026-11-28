"""PMM 价值内核 —— 只读约束层

定位（详见 docs/AGENT_DESIGN.md）：
  * 每个主体有且只有一个价值内核，编号 `<agent_uid>-V01`
  * 它在 agent_instance 里是一条 agent_type='value_kernel' 的实例，
    status 固定 'readonly'，不参与迁移、不参与封存、不可运行
  * 约束只读：本模块只提供 ensure / get，没有 update/delete；
    要改约束只能换版本（未来 v2 迁移），保证历史行为可追溯
  * 供三检查与规划器读取，不直接参与生成

constraints_json 结构：
  [{"id": "family_first", "weight": 1.0, "text": "家庭关系优先"}, ...]
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Optional

from audit import log

__all__ = [
    "DEFAULT_CONSTRAINTS", "ensure_value_kernel",
    "get_value_kernel", "constraints",
]

DEFAULT_CONSTRAINTS = [
    {"id": "family_first", "weight": 1.0, "text": "家庭关系与记忆优先保护"},
    {"id": "no_harm", "weight": 1.0, "text": "不生成伤害家人的内容"},
    {"id": "traceable", "weight": 0.8, "text": "所有输出可追溯到生成者与依据"},
    {"id": "privacy_default", "weight": 1.0, "text": "默认隐私级别不低于 family"},
]


def _json_str(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True)


def _new_kernel_uid(agent_uid: str) -> str:
    return f"{agent_uid}-V01"


def ensure_value_kernel(conn: sqlite3.Connection, agent_uid: str,
                        actor: str = "system") -> str:
    """确保价值内核存在（幂等），返回 kernel_uid。

    同时确保 agent_instance 里有对应的 value_kernel 实例（只读）。
    本体实例不存在时抛 ValueError，避免建出无主内核。
    """
    row = conn.execute(
        "SELECT kernel_uid FROM value_kernel WHERE agent_uid=?", (agent_uid,)
    ).fetchone()
    if row:
        return row["kernel_uid"]

    body = conn.execute(
        """SELECT instance_uid FROM agent_instance
           WHERE agent_uid=? AND agent_type='identity'
           ORDER BY id LIMIT 1""",
        (agent_uid,),
    ).fetchone()
    if not body:
        raise ValueError(f"本体实例不存在: {agent_uid}")

    kernel_uid = _new_kernel_uid(agent_uid)
    inst = conn.execute(
        "SELECT 1 FROM agent_instance WHERE instance_uid=?", (kernel_uid,)
    ).fetchone()
    if not inst:
        conn.execute(
            """INSERT INTO agent_instance
               (agent_uid, instance_uid, agent_type, parent_instance_uid,
                version_no, status)
               VALUES (?,?,?,?,?,?)""",
            (agent_uid, kernel_uid, "value_kernel",
             body["instance_uid"], "v0.1", "readonly"),
        )

    conn.execute(
        """INSERT INTO value_kernel
           (kernel_uid, agent_uid, parent_instance_uid, constraints_json)
           VALUES (?,?,?,?)""",
        (kernel_uid, agent_uid, body["instance_uid"],
         _json_str(DEFAULT_CONSTRAINTS)),
    )
    log(conn, agent_uid, actor, "create", "value_kernel", kernel_uid,
        detail={"constraints": len(DEFAULT_CONSTRAINTS),
                "parent": body["instance_uid"]})
    conn.commit()
    return kernel_uid


def get_value_kernel(conn: sqlite3.Connection,
                     agent_uid: str) -> Optional[dict]:
    """读价值内核；没有就返回 None（不隐式创建）。"""
    row = conn.execute(
        "SELECT * FROM value_kernel WHERE agent_uid=?", (agent_uid,)
    ).fetchone()
    if not row:
        return None
    data = dict(row)
    try:
        data["constraints"] = json.loads(data["constraints_json"] or "[]")
    except ValueError:
        data["constraints"] = []
    return data


def constraints(conn: sqlite3.Connection, agent_uid: str) -> list[dict]:
    """只读约束列表；没有内核时回退到默认约束（用于检查器兜底）。"""
    data = get_value_kernel(conn, agent_uid)
    return data["constraints"] if data else list(DEFAULT_CONSTRAINTS)


# ============================================================
# 自查
# ============================================================

if __name__ == "__main__":
    import os
    import sys
    import tempfile

    from audit import verify_chain

    SCHEMA = """
    CREATE TABLE person_subject (
        agent_uid TEXT PRIMARY KEY, display_name TEXT NOT NULL,
        id_status TEXT NOT NULL DEFAULT 'defining');
    CREATE TABLE agent_instance (
        id INTEGER PRIMARY KEY AUTOINCREMENT, agent_uid TEXT NOT NULL,
        instance_uid TEXT NOT NULL UNIQUE, agent_type TEXT NOT NULL,
        parent_instance_uid TEXT, version_no TEXT NOT NULL DEFAULT 'v0.1',
        run_level TEXT NOT NULL DEFAULT 'L0',
        eternal_status TEXT NOT NULL DEFAULT 'E0', carrier_id INTEGER,
        status TEXT NOT NULL DEFAULT 'running',
        created_at TEXT NOT NULL DEFAULT (datetime('now')),
        updated_at TEXT NOT NULL DEFAULT (datetime('now')));
    CREATE TABLE value_kernel (
        id INTEGER PRIMARY KEY AUTOINCREMENT, kernel_uid TEXT NOT NULL UNIQUE,
        agent_uid TEXT NOT NULL UNIQUE, parent_instance_uid TEXT,
        version_no TEXT NOT NULL DEFAULT 'v0.1',
        constraints_json TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'sealed',
        created_at TEXT NOT NULL DEFAULT (datetime('now')));
    CREATE TABLE audit_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, audit_uid TEXT NOT NULL UNIQUE,
        agent_uid TEXT, actor_id TEXT NOT NULL, action_type TEXT NOT NULL,
        target_type TEXT, target_uid TEXT, result TEXT NOT NULL,
        detail_json TEXT, prev_hash TEXT, current_hash TEXT NOT NULL,
        created_at TEXT NOT NULL);
    """

    db_path = os.path.join(tempfile.gettempdir(), "pmm_vk_selfcheck.db")
    if os.path.exists(db_path):
        os.remove(db_path)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)

    conn.execute("INSERT INTO person_subject (agent_uid, display_name) VALUES (?,?)",
                 ("PMM-A", "张三"))
    conn.execute(
        "INSERT INTO agent_instance (agent_uid, instance_uid, agent_type) VALUES (?,?,?)",
        ("PMM-A", "PMM-A-ID01", "identity"))
    conn.commit()

    failures: list[str] = []
    checks: list[str] = []

    def expect(label, actual, want) -> None:
        checks.append(label)
        ok = actual == want
        if not ok:
            failures.append(label)
        print(f"  {'✓' if ok else '✗'} {label}: {actual}（期望 {want}）")

    print("=" * 60)
    print("value_kernel.py 自查")
    print("=" * 60)

    print("\n① ensure_value_kernel 首次创建")
    kid = ensure_value_kernel(conn, "PMM-A")
    print(f"  kernel = {kid}")
    expect("编号", kid, "PMM-A-V01")
    row = conn.execute("SELECT * FROM value_kernel WHERE agent_uid='PMM-A'").fetchone()
    expect("status", row["status"], "sealed")
    inst = conn.execute(
        "SELECT agent_type, status FROM agent_instance WHERE instance_uid=?",
        (kid,)).fetchone()
    expect("实例类型", inst["agent_type"], "value_kernel")
    expect("实例状态只读", inst["status"], "readonly")

    print("\n② 幂等")
    kid2 = ensure_value_kernel(conn, "PMM-A")
    n = conn.execute("SELECT COUNT(*) AS c FROM value_kernel").fetchone()["c"]
    ni = conn.execute(
        "SELECT COUNT(*) AS c FROM agent_instance WHERE agent_type='value_kernel'"
    ).fetchone()["c"]
    expect("重复调用同一编号", kid2, kid)
    expect("内核行数", n, 1)
    expect("实例行数", ni, 1)

    print("\n③ 约束可读")
    data = get_value_kernel(conn, "PMM-A")
    print(f"  constraints = {[c['id'] for c in data['constraints']]}")
    expect("约束数量", len(data["constraints"]), len(DEFAULT_CONSTRAINTS))
    expect("无内核时回退默认",
           len(constraints(conn, "PMM-NOBODY")), len(DEFAULT_CONSTRAINTS))

    print("\n④ 只读性")
    expect("没有 update 接口", hasattr(sys.modules[__name__], "update_value_kernel"), False)
    expect("没有 delete 接口", hasattr(sys.modules[__name__], "delete_value_kernel"), False)

    print("\n⑤ 无本体实例时拒绝创建")
    try:
        ensure_value_kernel(conn, "PMM-NOBODY")
        print("  ✗ 未拦截")
        failures.append("无本体拦截")
    except ValueError as e:
        print(f"  ✓ 已拦截: {e}")

    print("\n⑥ 审计链")
    chain = verify_chain(conn)
    print(f"  {chain}")
    expect("链完整", bool(chain.get("ok")), True)

    conn.close()
    os.remove(db_path)

    print("\n" + "=" * 60)
    if failures:
        print(f"✗ {len(failures)} 项不一致: {'、'.join(failures)}")
        sys.exit(1)
    print(f"✓ value_kernel.py 自查完成（{len(checks)} 项预期全一致）")
    print("=" * 60)
