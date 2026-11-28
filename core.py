"""PMM 核心业务 — 一人一号 / 家庭 / 记忆 / 关系 / 等级状态

设计约定：
  * 每个 public 函数先校验 → INSERT/UPDATE → audit.log → commit
  * audit.log 不 commit，由本模块统一提交，业务与审计同事务
  * 返回业务 UID，内部 rowid 不对外暴露
  * 参数校验前置，错误信息明确，抛 ValueError
  * 时间统一 UTC ISO8601 毫秒精度 + Z，与 audit._now_iso 对齐

依赖：
  * conn 必须 sqlite3.connect + row_factory=sqlite3.Row（见 db.py）
  * 表结构见 schema.sql；本文件不建表，只做业务

用法：
  from core import create_family, create_person, add_memory, add_relation
"""
from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Optional

from audit import log
from value_kernel import ensure_value_kernel

__all__ = [
    "create_family", "create_person", "add_memory", "update_memory",
    "add_relation",
    "get_person", "get_identity_instance",
    "list_memories", "list_relations",
    "ensure_level_status", "set_level", "mark_death",
    "VALID_MEMORY_TYPES", "VALID_SOURCE_TYPES",
    "VALID_RELATION_TYPES", "VALID_RUN_LEVELS", "VALID_ETERNAL",
]

# 与 schema.sql 的 CHECK 保持一致，前置校验减少一次 DB 往返
VALID_MEMORY_TYPES = {"episodic", "semantic", "procedural", "emotional", "value"}
VALID_SOURCE_TYPES = {"experienced", "heard", "inferred", "dream", "imagined"}
VALID_RELATION_TYPES = {
    "father", "mother", "son", "daughter", "spouse",
    "grandparent", "grandchild", "sibling",
    "friend", "colleague", "other",
}
VALID_RUN_LEVELS = {"L0", "L1", "L2", "L3", "L4", "L5", "L6"}
VALID_ETERNAL = {"E0", "E1", "E2", "E3"}
VALID_PRIVACY = {"private", "family", "public"}


# ============================================================
# 内部工具
# ============================================================

def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _new_uid(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12].upper()}"


def _require_agent(conn, agent_uid: str) -> sqlite3.Row:
    if not agent_uid:
        raise ValueError("agent_uid 不能为空")
    row = conn.execute(
        "SELECT * FROM person_subject WHERE agent_uid=?", (agent_uid,)
    ).fetchone()
    if not row:
        raise ValueError(f"主体不存在: {agent_uid}")
    return row


def _check_privacy(level: str) -> None:
    if level not in VALID_PRIVACY:
        raise ValueError(f"非法 privacy_level: {level}")


# ============================================================
# 家庭
# ============================================================

def create_family(conn, family_name: str,
                  region_code: str = "CN",
                  root_person_uid: Optional[str] = None) -> tuple[str, int]:
    """建家庭节点。返回 (family_uid, family_node_id)。"""
    if not family_name:
        raise ValueError("family_name 不能为空")

    family_uid = _new_uid("FAM")
    cur = conn.execute(
        """INSERT INTO family_node
           (family_uid, family_name, region_code, root_person_uid)
           VALUES (?,?,?,?)""",
        (family_uid, family_name, region_code, root_person_uid),
    )
    log(conn, None, "system", "create", "family_node", family_uid,
        detail={"family_name": family_name, "region_code": region_code})
    conn.commit()
    return family_uid, cur.lastrowid


# ============================================================
# 主体
# ============================================================

def create_person(conn, display_name: str,
                  family_node_id: Optional[int] = None,
                  gender: Optional[str] = None,
                  birth_date: Optional[str] = None) -> tuple[str, str]:
    """建主体 + 本体智能体实例 + 等级状态。返回 (agent_uid, instance_uid)。"""
    if not display_name:
        raise ValueError("display_name 不能为空")

    if family_node_id is not None:
        fam = conn.execute(
            "SELECT id FROM family_node WHERE id=?", (family_node_id,)
        ).fetchone()
        if not fam:
            raise ValueError(f"family_node_id 不存在: {family_node_id}")

    agent_uid = _new_uid("PMM")
    instance_uid = f"{agent_uid}-ID01"
    ts = _now_iso()

    conn.execute(
        """INSERT INTO person_subject
           (agent_uid, display_name, gender, birth_date, family_node_id,
            id_status, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?)""",
        (agent_uid, display_name, gender, birth_date, family_node_id,
         "defining", ts, ts),
    )

    conn.execute(
        """INSERT INTO agent_instance
           (agent_uid, instance_uid, agent_type, parent_instance_uid,
            version_no, run_level, eternal_status, status, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (agent_uid, instance_uid, "identity", None,
         "v0.1", "L0", "E0", "running", ts, ts),
    )

    conn.execute(
        "INSERT INTO level_status (agent_uid, run_level, eternal_status) VALUES (?,?,?)",
        (agent_uid, "L0", "E0"),
    )

    log(conn, agent_uid, "system", "create", "person_subject", agent_uid,
        detail={"display_name": display_name, "family_node_id": family_node_id})
    log(conn, agent_uid, "system", "create", "agent_instance", instance_uid,
        detail={"agent_type": "identity", "version_no": "v0.1"})
    conn.commit()

    # 每个主体都带一份只读价值内核（E1 约束层），确保三检查/规划器有依据
    ensure_value_kernel(conn, agent_uid)
    return agent_uid, instance_uid


# ============================================================
# 记忆
# ============================================================

def add_memory(conn, agent_uid: str, title: str,
               memory_type: str = "episodic",
               event_time: Optional[str] = None,
               source_type: str = "experienced",
               confidence: float = 1.0,
               content_summary: Optional[str] = None,
               privacy_level: str = "family",
               importance: Optional[int] = None) -> str:
    """新增一条记忆。返回 memory_uid。"""
    _require_agent(conn, agent_uid)
    if not title:
        raise ValueError("title 不能为空")
    if memory_type not in VALID_MEMORY_TYPES:
        raise ValueError(f"非法 memory_type: {memory_type}")
    if source_type not in VALID_SOURCE_TYPES:
        raise ValueError(f"非法 source_type: {source_type}")
    if not (0.0 <= confidence <= 1.0):
        raise ValueError(f"confidence 必须在 [0,1]: {confidence}")
    _check_privacy(privacy_level)

    if importance is None:
        from context import default_importance
        importance = default_importance(memory_type)
    importance = int(importance)
    if not (0 <= importance <= 10):
        raise ValueError(f"importance 必须在 0~10: {importance}")

    memory_uid = _new_uid("MEM")
    conn.execute(
        """INSERT INTO memory_item
           (memory_uid, agent_uid, memory_type, title, content_summary,
            event_time, source_type, confidence, privacy_level, importance)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (memory_uid, agent_uid, memory_type, title, content_summary,
         event_time, source_type, confidence, privacy_level, importance),
    )
    log(conn, agent_uid, "self", "write", "memory_item", memory_uid,
        detail={"title": title, "memory_type": memory_type,
                "source_type": source_type, "privacy_level": privacy_level,
                "importance": importance})
    conn.commit()
    return memory_uid


def update_memory(conn, memory_uid: str, title: Optional[str] = None,
                  content_summary: Optional[str] = None,
                  event_time: Optional[str] = None,
                  memory_type: Optional[str] = None,
                  privacy_level: Optional[str] = None,
                  actor: str = "self") -> None:
    """编辑记忆（正文/标题/时间/类型/隐私）。改动 version_no+1 并写审计。"""
    row = conn.execute(
        "SELECT * FROM memory_item WHERE memory_uid=?", (memory_uid,)
    ).fetchone()
    if not row:
        raise ValueError(f"记忆不存在: {memory_uid}")

    fields: list[str] = []
    args: list = []
    changed: list[str] = []

    if title is not None:
        if not title.strip():
            raise ValueError("title 不能为空")
        fields.append("title=?")
        args.append(title.strip())
        changed.append("title")
    if content_summary is not None:
        fields.append("content_summary=?")
        args.append(content_summary)
        changed.append("content_summary")
    if event_time is not None:
        fields.append("event_time=?")
        args.append(event_time or None)
        changed.append("event_time")
    if memory_type is not None:
        if memory_type not in VALID_MEMORY_TYPES:
            raise ValueError(f"非法 memory_type: {memory_type}")
        fields.append("memory_type=?")
        args.append(memory_type)
        changed.append("memory_type")
    if privacy_level is not None:
        _check_privacy(privacy_level)
        fields.append("privacy_level=?")
        args.append(privacy_level)
        changed.append("privacy_level")

    if not fields:
        return

    fields.append("version_no=version_no+1")
    args.append(memory_uid)
    conn.execute(
        f"UPDATE memory_item SET {', '.join(fields)} WHERE memory_uid=?", args)
    log(conn, row["agent_uid"], actor, "write", "memory_item", memory_uid,
        detail={"op": "update", "fields": changed})
    conn.commit()


# ============================================================
# 关系
# ============================================================

def add_relation(conn, agent_uid: str, related_uid: str,
                 relation_type: str,
                 label: Optional[str] = None,
                 strength: float = 0.5,
                 confidence: float = 1.0,
                 privacy_level: str = "family") -> str:
    """新增一条人物关系。返回 relation_uid。

    注意：related_uid 允许是外部标识（如 "PMM-FATHER"），不强制存在 person_subject，
    因为亲属可能尚未建体或不在系统内。
    """
    _require_agent(conn, agent_uid)
    if not related_uid:
        raise ValueError("related_uid 不能为空")
    if related_uid == agent_uid:
        raise ValueError("related_uid 不能等于 agent_uid")
    if relation_type not in VALID_RELATION_TYPES:
        raise ValueError(f"非法 relation_type: {relation_type}")
    if not (0.0 <= strength <= 1.0):
        raise ValueError(f"strength 必须在 [0,1]: {strength}")
    if not (0.0 <= confidence <= 1.0):
        raise ValueError(f"confidence 必须在 [0,1]: {confidence}")
    _check_privacy(privacy_level)

    relation_uid = _new_uid("REL")
    conn.execute(
        """INSERT INTO person_relation
           (relation_uid, agent_uid, related_person_uid, relation_type,
            relation_label, strength, confidence, privacy_level)
           VALUES (?,?,?,?,?,?,?,?)""",
        (relation_uid, agent_uid, related_uid, relation_type,
         label, strength, confidence, privacy_level),
    )
    log(conn, agent_uid, "self", "write", "person_relation", relation_uid,
        detail={"related": related_uid, "relation_type": relation_type})
    conn.commit()
    return relation_uid


# ============================================================
# 只读辅助
# ============================================================

def get_person(conn, agent_uid: str) -> Optional[dict]:
    row = conn.execute(
        "SELECT * FROM person_subject WHERE agent_uid=?", (agent_uid,)
    ).fetchone()
    return dict(row) if row else None


def get_identity_instance(conn, agent_uid: str) -> Optional[sqlite3.Row]:
    return conn.execute(
        """SELECT * FROM agent_instance
           WHERE agent_uid=? AND agent_type='identity'
           ORDER BY id LIMIT 1""",
        (agent_uid,),
    ).fetchone()


def list_memories(conn, agent_uid: str,
                  memory_type: Optional[str] = None,
                  privacy: Optional[tuple] = None,
                  limit: int = 100):
    sql = "SELECT * FROM memory_item WHERE agent_uid=?"
    args: list = [agent_uid]
    if memory_type:
        if memory_type not in VALID_MEMORY_TYPES:
            raise ValueError(f"非法 memory_type: {memory_type}")
        sql += " AND memory_type=?"
        args.append(memory_type)
    if privacy:
        placeholders = ",".join("?" * len(privacy))
        sql += f" AND privacy_level IN ({placeholders})"
        args.extend(privacy)
    sql += " ORDER BY COALESCE(event_time, '9999') ASC, id ASC LIMIT ?"
    args.append(max(1, min(limit, 5000)))
    return conn.execute(sql, args).fetchall()


def list_relations(conn, agent_uid: str, limit: int = 200):
    return conn.execute(
        "SELECT * FROM person_relation WHERE agent_uid=? ORDER BY id ASC LIMIT ?",
        (agent_uid, max(1, min(limit, 5000))),
    ).fetchall()


# ============================================================
# 等级 / 状态
# ============================================================

def ensure_level_status(conn, agent_uid: str) -> None:
    row = conn.execute(
        "SELECT id FROM level_status WHERE agent_uid=?", (agent_uid,)
    ).fetchone()
    if not row:
        conn.execute(
            "INSERT INTO level_status (agent_uid) VALUES (?)", (agent_uid,)
        )
        conn.commit()


def set_level(conn, agent_uid: str,
              run_level: Optional[str] = None,
              eternal_status: Optional[str] = None,
              actor: str = "system") -> None:
    """切换等级 / 永生状态。只传要改的字段，其余保留原值。"""
    _require_agent(conn, agent_uid)
    if run_level is not None and run_level not in VALID_RUN_LEVELS:
        raise ValueError(f"非法 run_level: {run_level}")
    if eternal_status is not None and eternal_status not in VALID_ETERNAL:
        raise ValueError(f"非法 eternal_status: {eternal_status}")
    if run_level is None and eternal_status is None:
        return

    ensure_level_status(conn, agent_uid)

    fields, args = [], []
    if run_level is not None:
        fields.append("run_level=?")
        args.append(run_level)
    if eternal_status is not None:
        fields.append("eternal_status=?")
        args.append(eternal_status)
    args.append(agent_uid)
    conn.execute(
        f"UPDATE level_status SET {', '.join(fields)} WHERE agent_uid=?", args
    )

    # 同步到 agent_instance，便于实例级查询
    conn.execute(
        """UPDATE agent_instance
           SET run_level=COALESCE(?, run_level),
               eternal_status=COALESCE(?, eternal_status),
               updated_at=?
           WHERE agent_uid=?""",
        (run_level, eternal_status, _now_iso(), agent_uid),
    )

    log(conn, agent_uid, actor, "authorize", "level_status", agent_uid,
        detail={"run_level": run_level, "eternal_status": eternal_status})
    conn.commit()


def mark_death(conn, agent_uid: str, death_date: str,
               actor: str = "self") -> None:
    """标记死亡 → id_status='memorial'。不死锁后续访问，但触发默认降级由上层决定。"""
    _require_agent(conn, agent_uid)
    if not death_date:
        raise ValueError("death_date 不能为空")
    conn.execute(
        """UPDATE person_subject
           SET death_date=?, id_status='memorial', updated_at=?
           WHERE agent_uid=?""",
        (death_date, _now_iso(), agent_uid),
    )
    log(conn, agent_uid, actor, "write", "person_subject", agent_uid,
        detail={"death_date": death_date, "id_status": "memorial"})
    conn.commit()


# ============================================================
# 自查（python core.py 触发）
# ============================================================

if __name__ == "__main__":
    import os
    import tempfile

    from audit import verify_chain, tail, head_hash

    # self-check 内嵌最小 schema：不依赖 schema.sql 路径，保证自包含可跑
    MIN_SCHEMA = """
    PRAGMA foreign_keys = ON;

    CREATE TABLE family_node (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        family_uid TEXT NOT NULL UNIQUE,
        family_name TEXT NOT NULL,
        root_person_uid TEXT,
        region_code TEXT,
        privacy_level TEXT NOT NULL DEFAULT 'family',
        status TEXT NOT NULL DEFAULT 'active',
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    );

    CREATE TABLE person_subject (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        agent_uid TEXT NOT NULL UNIQUE,
        display_name TEXT NOT NULL,
        gender TEXT,
        birth_date TEXT,
        death_date TEXT,
        id_status TEXT NOT NULL DEFAULT 'defining',
        family_node_id INTEGER,
        created_at TEXT NOT NULL DEFAULT (datetime('now')),
        updated_at TEXT NOT NULL DEFAULT (datetime('now')),
        FOREIGN KEY (family_node_id) REFERENCES family_node(id)
    );

    CREATE TABLE agent_instance (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        agent_uid TEXT NOT NULL,
        instance_uid TEXT NOT NULL UNIQUE,
        agent_type TEXT NOT NULL,
        parent_instance_uid TEXT,
        version_no TEXT NOT NULL DEFAULT 'v0.1',
        run_level TEXT NOT NULL DEFAULT 'L0',
        eternal_status TEXT NOT NULL DEFAULT 'E0',
        carrier_id INTEGER,
        status TEXT NOT NULL DEFAULT 'running',
        created_at TEXT NOT NULL DEFAULT (datetime('now')),
        updated_at TEXT NOT NULL DEFAULT (datetime('now'))
    );

    CREATE TABLE value_kernel (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kernel_uid TEXT NOT NULL UNIQUE,
        agent_uid TEXT NOT NULL UNIQUE,
        parent_instance_uid TEXT,
        version_no TEXT NOT NULL DEFAULT 'v0.1',
        constraints_json TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'sealed',
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    );

    CREATE TABLE memory_item (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        memory_uid TEXT NOT NULL UNIQUE,
        agent_uid TEXT NOT NULL,
        memory_type TEXT NOT NULL,
        title TEXT NOT NULL,
        content_summary TEXT,
        event_time TEXT,
        source_type TEXT NOT NULL DEFAULT 'experienced',
        confidence REAL NOT NULL DEFAULT 1.0,
        importance INTEGER NOT NULL DEFAULT 5,
        privacy_level TEXT NOT NULL DEFAULT 'family',
        status TEXT NOT NULL DEFAULT 'normal',
        version_no INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    );

    CREATE TABLE person_relation (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        relation_uid TEXT NOT NULL UNIQUE,
        agent_uid TEXT NOT NULL,
        related_person_uid TEXT NOT NULL,
        relation_type TEXT NOT NULL,
        relation_label TEXT,
        direction TEXT NOT NULL DEFAULT 'bidirectional',
        strength REAL NOT NULL DEFAULT 0.5,
        confidence REAL NOT NULL DEFAULT 1.0,
        importance INTEGER NOT NULL DEFAULT 5,
        privacy_level TEXT NOT NULL DEFAULT 'family',
        status TEXT NOT NULL DEFAULT 'normal',
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    );

    CREATE TABLE level_status (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        agent_uid TEXT NOT NULL UNIQUE,
        run_level TEXT NOT NULL DEFAULT 'L0',
        eternal_status TEXT NOT NULL DEFAULT 'E0',
        ability_score_id INTEGER,
        contribution_total_family REAL NOT NULL DEFAULT 0,
        contribution_total_social REAL NOT NULL DEFAULT 0,
        contribution_total_world REAL NOT NULL DEFAULT 0,
        compliance_status TEXT NOT NULL DEFAULT 'good',
        authorization_status TEXT NOT NULL DEFAULT 'active',
        effective_from TEXT NOT NULL DEFAULT (datetime('now')),
        effective_to TEXT
    );

    CREATE TABLE audit_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        audit_uid TEXT NOT NULL UNIQUE,
        agent_uid TEXT,
        actor_id TEXT NOT NULL,
        action_type TEXT NOT NULL,
        target_type TEXT,
        target_uid TEXT,
        result TEXT NOT NULL,
        detail_json TEXT,
        prev_hash TEXT,
        current_hash TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    """

    db_path = os.path.join(tempfile.gettempdir(), "pmm_core_selfcheck.db")
    if os.path.exists(db_path):
        os.remove(db_path)

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(MIN_SCHEMA)

    print("=" * 60)
    print("core.py 自查")
    print("=" * 60)

    print("\n① 建家庭 + 主体")
    fam_uid, fam_id = create_family(conn, "张氏家族", "CN-4403")
    agent_uid, inst_uid = create_person(conn, "张三", family_node_id=fam_id)
    print(f"  family = {fam_uid}")
    print(f"  agent  = {agent_uid}")
    print(f"  inst   = {inst_uid}")

    print("\n② 加记忆（含参数校验）")
    m1 = add_memory(conn, agent_uid, "1990 全家福",
                    event_time="1990-06-01")
    m2 = add_memory(conn, agent_uid, "父亲教我修自行车",
                    memory_type="procedural", event_time="1995-08-15")
    print(f"  {m1}")
    print(f"  {m2}")

    print("\n③ 加关系")
    r1 = add_relation(conn, agent_uid, "PMM-FATHER", "father", "父亲")
    r2 = add_relation(conn, agent_uid, "PMM-GRANDPA", "grandparent", "爷爷")
    print(f"  {r1}")
    print(f"  {r2}")

    print("\n④ 参数校验（应当全部被拒）")
    bad_cases = [
        ("空 title", lambda: add_memory(conn, agent_uid, "")),
        ("非法 memory_type", lambda: add_memory(conn, agent_uid, "x", "bad")),
        ("confidence 越界", lambda: add_memory(conn, agent_uid, "x", confidence=1.5)),
        ("自环关系", lambda: add_relation(conn, agent_uid, agent_uid, "other")),
        ("非法 relation_type", lambda: add_relation(conn, agent_uid, "PMM-X", "unknown")),
    ]
    for name, fn in bad_cases:
        try:
            fn()
            print(f"  ✗ {name}: 未被拒绝")
        except ValueError as e:
            print(f"  ✓ {name}: {e}")

    print("\n⑤ 升到 L3 / E1（传承型永生）")
    set_level(conn, agent_uid, run_level="L3", eternal_status="E1")
    lv = conn.execute(
        "SELECT run_level, eternal_status FROM level_status WHERE agent_uid=?",
        (agent_uid,),
    ).fetchone()
    inst = get_identity_instance(conn, agent_uid)
    print(f"  level_status: {lv['run_level']} / {lv['eternal_status']}")
    print(f"  instance    : {inst['run_level']} / {inst['eternal_status']}")

    print("\n⑥ 查询")
    p = get_person(conn, agent_uid)
    print(f"  person     : {p['display_name']} ({p['id_status']})")
    print(f"  memories   : {len(list_memories(conn, agent_uid))}")
    print(f"  procedural : {len(list_memories(conn, agent_uid, memory_type='procedural'))}")
    print(f"  relations  : {len(list_relations(conn, agent_uid))}")

    print("\n⑦ 标记死亡（memorial）")
    mark_death(conn, agent_uid, "2077-01-01")
    p = get_person(conn, agent_uid)
    print(f"  id_status  : {p['id_status']}  death_date: {p['death_date']}")

    print("\n⑧ 审计链校验")
    print(f"  {verify_chain(conn)}")
    print(f"  head: {head_hash(conn)[:16]} ...")

    print("\n⑨ 审计尾部 5 条")
    for r in tail(conn, 5):
        print(f"  {r['action_type']:<8} {str(r['target_type'] or '-'):<16} "
              f"{r['current_hash'][:12]}")

    conn.close()
    print("\n" + "=" * 60)
    print("✓ core.py 自查完成")
    print("=" * 60)