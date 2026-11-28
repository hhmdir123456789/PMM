"""PMM 迁移 / 封存 / 副本校验 / 连续性测试

支撑 E2 / E3 永生状态的落地：
  * 载体管理：register_carrier / list_carriers / health_check
  * 副本管理：create_replica / verify_replica
  * 连续性测试：run_continuity_test（身份 / 记忆 / 关系 / 审计 / 等级）
  * 迁移：migrate（源载体 → 目标载体，失败自动回滚）
  * 封存 / 解封：seal_agent / unseal_agent
  * 生命周期：每个状态变化写 lifecycle_event + audit_log

核心约束：
  * 迁移前必须目标载体有 normal 状态副本，且完整性校验通过
  * 连续性测试 5 项全 pass 才允许切换 carrier_id
  * 迁移失败 → migration_record.status='failed'，carrier_id 不动
  * 封存后编号保留，但 agent_instance.status='sealed'
  * 所有写操作走 audit.log，链式留痕

用法：
  from migration import (
      register_carrier, create_replica, verify_replica,
      run_continuity_test, migrate, seal_agent, unseal_agent,
  )

  c1 = register_carrier(conn, "local", "D:/pmm-store", "high")
  c2 = register_carrier(conn, "cloud", "oss://pmm-backup", "high")
  r = create_replica(conn, agent_uid, c2, "full")
  verify_replica(conn, r)
  result = migrate(conn, agent_uid, from_carrier_id=1, to_carrier_id=c2_id)
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Optional

from audit import head_hash, log, verify_chain

__all__ = [
    "register_carrier", "list_carriers", "health_check_carrier",
    "create_replica", "verify_replica", "list_replicas",
    "run_continuity_test", "migrate", "rollback_migration",
    "seal_agent", "unseal_agent",
    "list_migrations", "list_lifecycle", "write_lifecycle",
    "VALID_CARRIER_TYPE", "VALID_REPLICA_TYPE",
]


# ============================================================
# 常量
# ============================================================

VALID_CARRIER_TYPE = {"local", "cloud", "offline", "backup"}
VALID_REPLICA_TYPE = {"full", "incremental", "cold"}


# ============================================================
# 内部工具
# ============================================================

def _new_uid(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12].upper()}"


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _json_str(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True)


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


def write_lifecycle(conn: sqlite3.Connection, agent_uid: str,
                    event_type: str, from_status: Optional[str],
                    to_status: Optional[str], operator_id: str,
                    detail: Optional[dict] = None) -> str:
    """写一条生命周期事件（migrate / seal / memorial 等共用）。"""
    uid = _new_uid("LIFE")
    conn.execute(
        """INSERT INTO lifecycle_event
           (event_uid, agent_uid, event_type, from_status, to_status,
            operator_id, detail_json, created_at)
           VALUES (?,?,?,?,?,?,?,?)""",
        (uid, agent_uid, event_type, from_status, to_status,
         operator_id, _json_str(detail or {}), _now_iso()),
    )
    return uid


# 兼容旧名（模块内部与历史调用点）
_write_lifecycle = write_lifecycle


# ============================================================
# 载体管理
# ============================================================

def register_carrier(conn: sqlite3.Connection,
                     carrier_type: str,
                     location_desc: str = "",
                     encryption_level: str = "standard",
                     actor: str = "system") -> str:
    """注册一个运行载体。返回 carrier_uid。"""
    if carrier_type not in VALID_CARRIER_TYPE:
        raise ValueError(f"非法 carrier_type: {carrier_type}")
    if encryption_level not in ("none", "standard", "high"):
        raise ValueError(f"非法 encryption_level: {encryption_level}")

    uid = _new_uid("CAR")
    conn.execute(
        """INSERT INTO carrier
           (carrier_uid, carrier_type, location_desc, encryption_level)
           VALUES (?,?,?,?)""",
        (uid, carrier_type, location_desc, encryption_level),
    )
    log(conn, None, actor, "create", "carrier", uid,
        detail={"carrier_type": carrier_type,
                "location": location_desc,
                "encryption": encryption_level})
    conn.commit()
    return uid


def list_carriers(conn: sqlite3.Connection):
    return conn.execute(
        "SELECT * FROM carrier ORDER BY id ASC"
    ).fetchall()


def health_check_carrier(conn: sqlite3.Connection, carrier_id: int,
                         actor: str = "system") -> str:
    """粗粒度健康检查：有 normal 副本 → healthy；只有 corrupted → degraded；
    无副本 → offline。返回新 health_status。"""
    n_normal = conn.execute(
        "SELECT COUNT(*) AS c FROM backup_replica WHERE carrier_id=? AND status='normal'",
        (carrier_id,),
    ).fetchone()["c"]
    n_all = conn.execute(
        "SELECT COUNT(*) AS c FROM backup_replica WHERE carrier_id=?",
        (carrier_id,),
    ).fetchone()["c"]

    if n_normal > 0:
        status = "healthy"
    elif n_all > 0:
        status = "degraded"
    else:
        status = "offline"

    conn.execute(
        "UPDATE carrier SET health_status=?, last_check_at=? WHERE id=?",
        (status, _now_iso(), carrier_id),
    )
    log(conn, None, actor, "write", "carrier", str(carrier_id),
        detail={"op": "health_check", "status": status})
    conn.commit()
    return status


# ============================================================
# 副本管理
# ============================================================

def create_replica(conn: sqlite3.Connection, agent_uid: str,
                   carrier_id: int, replica_type: str = "full",
                   actor: str = "system") -> str:
    """在指定载体上创建一个副本。返回 replica_uid。

    MVP 阶段的 file_hash 用「agent_uid + 记忆数 + 关系数 + 创建前审计链头」
    做一个确定性指纹，模拟真实文件的哈希。锚点必须是创建前的链头，
    校验时从副本创建审计的 prev_hash 复现同一个值。
    """
    if replica_type not in VALID_REPLICA_TYPE:
        raise ValueError(f"非法 replica_type: {replica_type}")

    person = conn.execute(
        "SELECT 1 FROM person_subject WHERE agent_uid=?", (agent_uid,)
    ).fetchone()
    if not person:
        raise ValueError(f"主体不存在: {agent_uid}")

    carrier = conn.execute(
        "SELECT 1 FROM carrier WHERE id=?", (carrier_id,)
    ).fetchone()
    if not carrier:
        raise ValueError(f"载体不存在: {carrier_id}")

    n_mem = conn.execute(
        "SELECT COUNT(*) AS c FROM memory_item WHERE agent_uid=?", (agent_uid,)
    ).fetchone()["c"]
    n_rel = conn.execute(
        "SELECT COUNT(*) AS c FROM person_relation WHERE agent_uid=?", (agent_uid,)
    ).fetchone()["c"]
    # 快照锚点必须取「写创建审计之前」的链头：
    # create_replica 自己会追加一条 audit_log，链头随即前移；
    # 若用写完之后的最新链头做指纹，刚建好的副本再校验就会永远不匹配。
    anchor = head_hash(conn) or ""

    fingerprint = f"{agent_uid}|{n_mem}|{n_rel}|{anchor}"
    file_hash = hashlib.sha256(fingerprint.encode()).hexdigest()

    uid = _new_uid("REP")
    conn.execute(
        """INSERT INTO backup_replica
           (replica_uid, agent_uid, carrier_id, replica_type, file_hash)
           VALUES (?,?,?,?,?)""",
        (uid, agent_uid, carrier_id, replica_type, file_hash),
    )
    log(conn, agent_uid, actor, "create", "backup_replica", uid,
        detail={"carrier_id": carrier_id, "replica_type": replica_type,
                "file_hash": file_hash[:16],
                "snapshot": {"memory_count": n_mem,
                             "relation_count": n_rel}})
    conn.commit()
    return uid


def verify_replica(conn: sqlite3.Connection, replica_uid: str,
                   actor: str = "system") -> bool:
    """校验副本完整性：用同一个快照锚点重算 file_hash，与副本记录比对。
    通过则 status='normal' 并更新 last_verified_at；失败则 status='corrupted'。
    指纹只随「记忆数 / 关系数」变化，普通审计写入不会让副本失效。
    """
    row = conn.execute(
        "SELECT * FROM backup_replica WHERE replica_uid=?", (replica_uid,)
    ).fetchone()
    if not row:
        raise ValueError(f"副本不存在: {replica_uid}")

    agent_uid = row["agent_uid"]
    n_mem = conn.execute(
        "SELECT COUNT(*) AS c FROM memory_item WHERE agent_uid=?", (agent_uid,)
    ).fetchone()["c"]
    n_rel = conn.execute(
        "SELECT COUNT(*) AS c FROM person_relation WHERE agent_uid=?", (agent_uid,)
    ).fetchone()["c"]

    # 快照锚点取「创建副本那条审计的 prev_hash」，也就是建副本前的链头。
    # 不能取当前链头：副本创建后链头已前移，之后的任何一次 log()
    # 都会让校验结果变成 corrupted。
    event = conn.execute(
        """SELECT prev_hash FROM audit_log
           WHERE target_type='backup_replica' AND target_uid=?
             AND action_type='create'
           ORDER BY id ASC LIMIT 1""",
        (replica_uid,),
    ).fetchone()

    stored = row["file_hash"] or ""
    if event is None:
        expected = None
        reason = "缺少副本创建审计，无法复现快照指纹"
    else:
        anchor = event["prev_hash"] or ""
        expected = hashlib.sha256(
            f"{agent_uid}|{n_mem}|{n_rel}|{anchor}".encode()
        ).hexdigest()
        reason = None

    ok = expected is not None and stored == expected
    if ok:
        new_status = "normal"
    else:
        new_status = "corrupted"
        if reason is None:
            reason = "快照指纹与当前数据不一致（副本已过期或被篡改）"
    now = _now_iso()

    conn.execute(
        "UPDATE backup_replica SET status=?, last_verified_at=? WHERE replica_uid=?",
        (new_status, now, replica_uid),
    )
    conn.execute(
        """INSERT INTO integrity_check
           (check_uid, agent_uid, replica_uid, check_type, result, detail)
           VALUES (?,?,?,?,?,?)""",
        (_new_uid("IC"), agent_uid, replica_uid, "full",
         "pass" if ok else "fail",
         _json_str({"expected": (expected or "")[:16], "actual": stored[:16],
                    "memory_count": n_mem, "relation_count": n_rel,
                    "reason": reason})),
    )
    log(conn, agent_uid, actor, "write", "backup_replica", replica_uid,
        detail={"op": "verify", "result": "pass" if ok else "fail",
                "reason": reason})
    conn.commit()
    return ok


def list_replicas(conn: sqlite3.Connection, agent_uid: str):
    return conn.execute(
        "SELECT * FROM backup_replica WHERE agent_uid=? ORDER BY id DESC",
        (agent_uid,),
    ).fetchall()


# ============================================================
# 连续性测试（5 项）
# ============================================================

def run_continuity_test(conn: sqlite3.Connection, agent_uid: str,
                        actor: str = "system") -> dict:
    """连续性测试。返回 dict:
      {"identity": bool, "memory": bool, "relation": bool,
       "audit": bool, "level": bool, "all_pass": bool,
       "details": {...}}
    """
    details: dict = {}

    # ① 身份：person_subject 存在，agent_uid 一致
    row = conn.execute(
        "SELECT agent_uid FROM person_subject WHERE agent_uid=?", (agent_uid,)
    ).fetchone()
    identity_ok = bool(row) and row["agent_uid"] == agent_uid
    details["identity"] = {"ok": identity_ok, "found": bool(row)}

    # ② 记忆：至少 1 条 memory
    n_mem = conn.execute(
        "SELECT COUNT(*) AS c FROM memory_item WHERE agent_uid=?", (agent_uid,)
    ).fetchone()["c"]
    memory_ok = n_mem > 0
    details["memory"] = {"ok": memory_ok, "count": n_mem}

    # ③ 关系：至少 0 条允许（新主体），但表必须可查
    try:
        n_rel = conn.execute(
            "SELECT COUNT(*) AS c FROM person_relation WHERE agent_uid=?", (agent_uid,)
        ).fetchone()["c"]
        relation_ok = True
        details["relation"] = {"ok": True, "count": n_rel}
    except sqlite3.Error as e:
        relation_ok = False
        details["relation"] = {"ok": False, "error": str(e)}

    # ④ 审计链：verify_chain 通过
    try:
        chain = verify_chain(conn)
        audit_ok = bool(chain.get("ok"))
        details["audit"] = {"ok": audit_ok, "checked": chain.get("checked", 0)}
    except Exception as e:
        audit_ok = False
        details["audit"] = {"ok": False, "error": str(e)}

    # ⑤ 等级：level_status 存在
    lvl = conn.execute(
        "SELECT run_level, eternal_status FROM level_status WHERE agent_uid=?",
        (agent_uid,),
    ).fetchone()
    level_ok = bool(lvl)
    details["level"] = {
        "ok": level_ok,
        "run_level": lvl["run_level"] if lvl else None,
        "eternal_status": lvl["eternal_status"] if lvl else None,
    }

    all_pass = all([identity_ok, memory_ok, relation_ok, audit_ok, level_ok])
    log(conn, agent_uid, actor, "read", "continuity_test", agent_uid,
        detail={"all_pass": all_pass, "details": details})
    conn.commit()
    return {
        "identity": identity_ok, "memory": memory_ok, "relation": relation_ok,
        "audit": audit_ok, "level": level_ok, "all_pass": all_pass,
        "details": details,
    }


# ============================================================
# 迁移
# ============================================================

def migrate(conn: sqlite3.Connection, agent_uid: str,
            to_carrier_id: int,
            from_carrier_id: Optional[int] = None,
            actor: str = "system") -> dict:
    """从源载体迁移到目标载体。

    流程：
      1. 查源 / 目标载体存在
      2. 目标载体必须有 normal 副本
      3. 校验副本完整性
      4. 跑连续性测试
      5. 全 pass → 更新 agent_instance.carrier_id，migration_record='success'
      6. 任一失败 → migration_record='failed'，carrier_id 不动

    返回 {"migration_uid", "status", "from_carrier_id", "to_carrier_id",
          "integrity_check", "continuity", "detail"}
    失败时也返回同一组键：continuity 为 None（尚未跑到连续性测试）
    或连续性结果 dict。
    """
    # 1. 校验
    if not conn.execute(
        "SELECT 1 FROM carrier WHERE id=?", (to_carrier_id,)
    ).fetchone():
        raise ValueError(f"目标载体不存在: {to_carrier_id}")
    if from_carrier_id is not None and not conn.execute(
        "SELECT 1 FROM carrier WHERE id=?", (from_carrier_id,)
    ).fetchone():
        raise ValueError(f"源载体不存在: {from_carrier_id}")

    inst = conn.execute(
        "SELECT carrier_id, status FROM agent_instance "
        "WHERE agent_uid=? AND agent_type='identity'",
        (agent_uid,),
    ).fetchone()
    if not inst:
        raise ValueError(f"本体实例不存在: {agent_uid}")
    if inst["status"] == "sealed":
        raise ValueError(f"已封存，不可迁移: {agent_uid}")

    if from_carrier_id is None:
        from_carrier_id = inst["carrier_id"]
    if from_carrier_id is None:
        # 新建主体还没绑定载体：以目标之外最近一个 normal 副本所在载体
        # 作为源，保证 migration_record 与回滚都有明确起点。
        prev = conn.execute(
            """SELECT carrier_id FROM backup_replica
               WHERE agent_uid=? AND carrier_id<>? AND status='normal'
               ORDER BY id DESC LIMIT 1""",
            (agent_uid, to_carrier_id),
        ).fetchone()
        from_carrier_id = prev["carrier_id"] if prev else None

    migration_uid = _new_uid("MIG")
    conn.execute(
        """INSERT INTO migration_record
           (migration_uid, agent_uid, from_carrier_id, to_carrier_id, status)
           VALUES (?,?,?,?,?)""",
        (migration_uid, agent_uid, from_carrier_id, to_carrier_id, "pending"),
    )

    # 2. 目标载体必须有 normal 副本
    replica = conn.execute(
        """SELECT replica_uid FROM backup_replica
           WHERE agent_uid=? AND carrier_id=? AND status='normal'
           ORDER BY id DESC LIMIT 1""",
        (agent_uid, to_carrier_id),
    ).fetchone()
    if not replica:
        conn.execute(
            """UPDATE migration_record
               SET status='failed', completed_at=?,
                   detail_json=? WHERE migration_uid=?""",
            (_now_iso(), _json_str({"reason": "目标载体无 normal 副本"}),
             migration_uid),
        )
        conn.commit()
        return {"migration_uid": migration_uid, "status": "failed",
                "from_carrier_id": from_carrier_id,
                "to_carrier_id": to_carrier_id,
                "integrity_check": None, "continuity": None,
                "detail": "目标载体无 normal 副本"}

    # 3. 校验副本
    integrity_ok = verify_replica(conn, replica["replica_uid"], actor=actor)
    conn.execute(
        "UPDATE migration_record SET integrity_check=? WHERE migration_uid=?",
        ("pass" if integrity_ok else "fail", migration_uid),
    )

    if not integrity_ok:
        conn.execute(
            """UPDATE migration_record
               SET status='failed', completed_at=?, detail_json=?
               WHERE migration_uid=?""",
            (_now_iso(), _json_str({"reason": "副本完整性校验失败"}),
             migration_uid),
        )
        log(conn, agent_uid, actor, "migrate", "migration_record", migration_uid,
            result="fail", detail={"reason": "integrity_fail"})
        conn.commit()
        return {"migration_uid": migration_uid, "status": "failed",
                "from_carrier_id": from_carrier_id,
                "to_carrier_id": to_carrier_id,
                "integrity_check": "fail", "continuity": None,
                "detail": "副本完整性校验失败"}

    # 4. 连续性测试
    continuity = run_continuity_test(conn, agent_uid, actor=actor)
    identity_result = "pass" if continuity["all_pass"] else "fail"
    conn.execute(
        "UPDATE migration_record SET identity_test_result=? WHERE migration_uid=?",
        (identity_result, migration_uid),
    )

    if not continuity["all_pass"]:
        conn.execute(
            """UPDATE migration_record
               SET status='failed', completed_at=?, detail_json=?
               WHERE migration_uid=?""",
            (_now_iso(), _json_str({"reason": "连续性测试未通过",
                                     "details": continuity["details"]}),
             migration_uid),
        )
        log(conn, agent_uid, actor, "migrate", "migration_record", migration_uid,
            result="fail", detail={"reason": "continuity_fail"})
        conn.commit()
        return {"migration_uid": migration_uid, "status": "failed",
                "from_carrier_id": from_carrier_id,
                "to_carrier_id": to_carrier_id,
                "integrity_check": "pass", "continuity": continuity,
                "detail": "连续性测试未通过"}

    # 5. 全部通过 → 切 carrier_id
    conn.execute(
        "UPDATE agent_instance SET carrier_id=?, updated_at=? "
        "WHERE agent_uid=? AND agent_type='identity'",
        (to_carrier_id, _now_iso(), agent_uid),
    )
    conn.execute(
        """UPDATE migration_record
           SET status='success', completed_at=?, detail_json=?
           WHERE migration_uid=?""",
        (_now_iso(), _json_str({"continuity": continuity["details"]}),
         migration_uid),
    )
    _write_lifecycle(conn, agent_uid, "migrate",
                     from_status=str(from_carrier_id),
                     to_status=str(to_carrier_id),
                     operator_id=actor,
                     detail={"migration_uid": migration_uid})
    log(conn, agent_uid, actor, "migrate", "migration_record", migration_uid,
        detail={"from": from_carrier_id, "to": to_carrier_id,
                "continuity": continuity["details"]})
    conn.commit()

    return {"migration_uid": migration_uid, "status": "success",
            "from_carrier_id": from_carrier_id,
            "to_carrier_id": to_carrier_id,
            "integrity_check": "pass",
            "continuity": continuity, "detail": "迁移完成"}


def rollback_migration(conn: sqlite3.Connection, migration_uid: str,
                       actor: str = "system", reason: str = "") -> None:
    """回滚一次成功的迁移：carrier_id 回到 from_carrier_id。"""
    row = conn.execute(
        "SELECT * FROM migration_record WHERE migration_uid=?", (migration_uid,)
    ).fetchone()
    if not row:
        raise ValueError(f"迁移记录不存在: {migration_uid}")
    if row["status"] != "success":
        raise ValueError(f"仅 success 可回滚: {row['status']}")
    if row["from_carrier_id"] is None:
        raise ValueError("无源载体，无法回滚")

    conn.execute(
        "UPDATE agent_instance SET carrier_id=?, updated_at=? "
        "WHERE agent_uid=? AND agent_type='identity'",
        (row["from_carrier_id"], _now_iso(), row["agent_uid"]),
    )
    conn.execute(
        "UPDATE migration_record SET status='rolled_back' WHERE migration_uid=?",
        (migration_uid,),
    )
    _write_lifecycle(conn, row["agent_uid"], "migrate",
                     from_status=str(row["to_carrier_id"]),
                     to_status=str(row["from_carrier_id"]),
                     operator_id=actor,
                     detail={"rollback_of": migration_uid, "reason": reason})
    log(conn, row["agent_uid"], actor, "rollback", "migration_record",
        migration_uid, detail={"reason": reason})
    conn.commit()


# ============================================================
# 封存 / 解封
# ============================================================

def seal_agent(conn: sqlite3.Connection, agent_uid: str,
               actor: str = "self", reason: str = "") -> None:
    """封存：agent_instance.status='sealed'，编号保留但不主动运行。"""
    inst = conn.execute(
        "SELECT status FROM agent_instance WHERE agent_uid=? AND agent_type='identity'",
        (agent_uid,),
    ).fetchone()
    if not inst:
        raise ValueError(f"本体实例不存在: {agent_uid}")
    if inst["status"] == "sealed":
        raise ValueError(f"已封存: {agent_uid}")

    conn.execute(
        "UPDATE agent_instance SET status='sealed', updated_at=? "
        "WHERE agent_uid=? AND agent_type='identity'",
        (_now_iso(), agent_uid),
    )
    _write_lifecycle(conn, agent_uid, "seal",
                     from_status=inst["status"], to_status="sealed",
                     operator_id=actor, detail={"reason": reason})
    log(conn, agent_uid, actor, "seal", "agent_instance", agent_uid,
        detail={"reason": reason})
    conn.commit()


def unseal_agent(conn: sqlite3.Connection, agent_uid: str,
                 actor: str = "self", reason: str = "") -> None:
    """解封：agent_instance.status='readonly'，恢复可读但不自动运行。"""
    inst = conn.execute(
        "SELECT status FROM agent_instance WHERE agent_uid=? AND agent_type='identity'",
        (agent_uid,),
    ).fetchone()
    if not inst:
        raise ValueError(f"本体实例不存在: {agent_uid}")
    if inst["status"] != "sealed":
        raise ValueError(f"非 sealed 状态: {inst['status']}")

    conn.execute(
        "UPDATE agent_instance SET status='readonly', updated_at=? "
        "WHERE agent_uid=? AND agent_type='identity'",
        (_now_iso(), agent_uid),
    )
    _write_lifecycle(conn, agent_uid, "unseal",
                     from_status="sealed", to_status="readonly",
                     operator_id=actor, detail={"reason": reason})
    log(conn, agent_uid, actor, "rollback", "agent_instance", agent_uid,
        detail={"op": "unseal", "reason": reason})
    conn.commit()


# ============================================================
# 查询
# ============================================================

def list_migrations(conn: sqlite3.Connection, agent_uid: str,
                    limit: int = 50):
    return conn.execute(
        "SELECT * FROM migration_record WHERE agent_uid=? "
        "ORDER BY id DESC LIMIT ?",
        (agent_uid, max(1, min(limit, 500))),
    ).fetchall()


def list_lifecycle(conn: sqlite3.Connection, agent_uid: str,
                   limit: int = 100):
    return conn.execute(
        "SELECT * FROM lifecycle_event WHERE agent_uid=? "
        "ORDER BY id DESC LIMIT ?",
        (agent_uid, max(1, min(limit, 500))),
    ).fetchall()


# ============================================================
# 自查
# ============================================================

if __name__ == "__main__":
    import os
    import sys
    import tempfile

    from db import init_db
    from core import create_family, create_person, add_memory, add_relation

    db = os.path.join(tempfile.gettempdir(), "pmm_mig_selfcheck.db")
    for suffix in ("", "-wal", "-shm"):
        f = db + suffix
        if os.path.exists(f):
            os.remove(f)

    conn = init_db(db)

    # 每一步都「先写预期，再对结果」：不一致记下来，最后以退出码 1 报错，
    # 避免只看到一堆日志却分不清到底对没对。
    failures: list[str] = []
    checks: list[str] = []

    def expect(label, actual, want) -> None:
        checks.append(label)
        ok = actual == want
        if not ok:
            failures.append(label)
        print(f"  {'✓' if ok else '✗'} {label}: {actual}（期望 {want}）")

    def instance_status() -> str:
        return conn.execute(
            "SELECT status FROM agent_instance "
            "WHERE agent_uid=? AND agent_type='identity'",
            (a_uid,),
        ).fetchone()["status"]

    print("=" * 64)
    print("migration.py 自查")
    print("=" * 64)

    # 前置
    fam_uid, fam_id = create_family(conn, "张氏家族", "CN-4403")
    a_uid, _ = create_person(conn, "张三", family_node_id=fam_id)
    add_memory(conn, a_uid, "1990年全家福")
    add_relation(conn, a_uid, "PMM-FATHER", "father", "父亲")
    print(f"\n① 主体就绪: {a_uid}")

    # ② 注册两个载体
    print("\n② 注册载体")
    c1 = register_carrier(conn, "local", "D:/pmm-store", "high")
    c2 = register_carrier(conn, "cloud", "oss://pmm-backup", "high")
    print(f"  c1 = {c1}")
    print(f"  c2 = {c2}")

    # ③ 在 c1 上建副本，校验通过
    print("\n③ c1 上建副本 + 校验")
    r1 = create_replica(conn, a_uid, 1, "full")
    print(f"  replica = {r1}")
    expect("新建副本校验通过", verify_replica(conn, r1), True)
    expect("副本状态回写", conn.execute(
        "SELECT status FROM backup_replica WHERE replica_uid=?", (r1,)
    ).fetchone()["status"], "normal")


    # ④ c2 上无副本时迁移失败
    print("\n④ c2 无副本时 migrate")
    res = migrate(conn, a_uid, to_carrier_id=2)
    print(f"  status = {res['status']}  detail = {res.get('detail')}")
    expect("无副本迁移被拒", res["status"], "failed")
    expect("拒绝原因", res.get("detail"), "目标载体无 normal 副本")
    expect("失败返回含 continuity 键", "continuity" in res, True)

    # ⑤ c2 上建副本后迁移成功
    print("\n⑤ c2 上建副本后 migrate")
    create_replica(conn, a_uid, 2, "full")
    res = migrate(conn, a_uid, to_carrier_id=2)
    print(f"  status = {res['status']}")
    print(f"  from={res.get('from_carrier_id')} to={res.get('to_carrier_id')}")
    cont = res.get("continuity") or {}
    for k in ("identity", "memory", "relation", "audit", "level"):
        if k in cont:
            print(f"    {k:<10} = {cont[k]}")
    expect("迁移成功", res["status"], "success")
    expect("迁移源载体", res.get("from_carrier_id"), 1)
    expect("迁移目标载体", res.get("to_carrier_id"), 2)
    expect("连续性测试全通过", cont.get("all_pass"), True)

    # ⑥ 回滚
    print("\n⑥ rollback_migration")
    rollback_migration(conn, res["migration_uid"], actor="audit", reason="测试")
    expect("回滚后 carrier_id", conn.execute(
        "SELECT carrier_id FROM agent_instance "
        "WHERE agent_uid=? AND agent_type='identity'", (a_uid,)
    ).fetchone()["carrier_id"], 1)

    # ⑦ 封存 / 解封
    print("\n⑦ seal / unseal")
    seal_agent(conn, a_uid, reason="测试封存")
    expect("seal 后 status", instance_status(), "sealed")
    unseal_agent(conn, a_uid, reason="测试解封")
    expect("unseal 后 status", instance_status(), "readonly")

    # ⑧ 封存后迁移被拒
    print("\n⑧ 封存后 migrate（应被拒）")
    seal_agent(conn, a_uid, reason="再封")
    try:
        migrate(conn, a_uid, to_carrier_id=2)
        print("  ✗ 未拦截")
        failures.append("封存后仍可迁移")
    except ValueError as e:
        print(f"  ✓ 已拦截: {e}")
    unseal_agent(conn, a_uid)

    # ⑨ 生命周期事件
    print("\n⑨ lifecycle 事件")
    events = list_lifecycle(conn, a_uid)
    for e in events:
        print(f"  {e['event_type']:<10} {e['from_status'] or '-':<10} → "
              f"{e['to_status'] or '-':<10} {e['operator_id']}")
    kinds = {e["event_type"] for e in events}
    expect("lifecycle 含 migrate", "migrate" in kinds, True)
    expect("lifecycle 含 seal / unseal", {"seal", "unseal"} <= kinds, True)

    # ⑩ 迁移记录
    print("\n⑩ migration 记录")
    migs = list_migrations(conn, a_uid)
    for m in migs:
        print(f"  {m['status']:<12} {m['from_carrier_id']} → "
              f"{m['to_carrier_id']}")
    # ⑤ 的 success 在 ⑥ 回滚后已被改写为 rolled_back，所以这里只剩两条
    statuses = [m["status"] for m in migs]
    expect("迁移记录条数", len(migs), 2)
    expect("有 failed 迁移记录", "failed" in statuses, True)
    expect("有 rolled_back 迁移记录", "rolled_back" in statuses, True)

    # ⑪ 数据变更后迁移被完整性校验拦下（副本快照必须与当前数据一致）
    print("\n⑪ 数据变更后 migrate（应被完整性校验拦下）")
    create_replica(conn, a_uid, 2, "full")
    mem_uid = conn.execute(
        "SELECT memory_uid FROM memory_item WHERE agent_uid=? LIMIT 1",
        (a_uid,),
    ).fetchone()["memory_uid"]
    conn.execute("DELETE FROM memory_item WHERE memory_uid=?", (mem_uid,))
    conn.commit()
    res = migrate(conn, a_uid, to_carrier_id=2)
    print(f"  status = {res['status']}  detail = {res.get('detail')}")
    expect("过期副本迁移被拒", res["status"], "failed")
    expect("拒绝原因", res.get("detail"), "副本完整性校验失败")
    expect("失败后 carrier_id 不动", conn.execute(
        "SELECT carrier_id FROM agent_instance "
        "WHERE agent_uid=? AND agent_type='identity'", (a_uid,)
    ).fetchone()["carrier_id"], 1)

    # ⑫ 审计链
    print("\n⑫ 审计链校验")
    chain = verify_chain(conn)
    print(f"  {chain}")
    expect("审计链完整", bool(chain.get("ok")), True)
    n = conn.execute("SELECT COUNT(*) AS c FROM audit_log").fetchone()["c"]
    print(f"  审计条数: {n}")

    conn.close()
    print("\n" + "=" * 64)
    if failures:
        print(f"✗ {len(failures)} 项不一致: {'、'.join(failures)}")
        print("=" * 64)
        sys.exit(1)
    print(f"✓ migration.py 自查完成（{len(checks)} 项预期全一致）")
    print("=" * 64)