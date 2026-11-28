"""PMM 权限判定总闸 —— 角色 × 资源 × 权限 × 多签 → allow / deny / needs_approval

设计约定：
  * evaluate() 是唯一入口，所有对外访问必须先过这里
  * 每次判定都写 audit_log：allow → result='ok'，deny → result='blocked'，needs_approval → result='ok'
  * 不自动执行审批，needs_approval 只做标记，由调用方处理
  * self 永远 allow —— 但依然写审计，保留完整轨迹
  * 多策略命中时取最严格（min_approvals 最高）的那条，安全默认
  * resource_type='all' 是兜底策略，能匹配任何具体资源类型
  * 角色可以显式传入，也可以自动推导：
      - requester_id == agent_uid → self
      - person_relation 里是父母子女配偶祖孙兄弟 → direct_family
      - person_relation 里其他 → extended_family
      - 否则 → world

注意 all 策略的语义：
  一旦给某角色授了 all × 某权限，该角色对该主体的所有资源都有该权限。
  撤销某个具体资源的策略不会收回 all 授予的权限。
  撤销 all 请用 revoke_all_for() 或显式 revoke_policy(all_policy_uid)。

用法：
  from policy import evaluate, add_policy, revoke_policy, revoke_all_for, Decision, Role

  d = evaluate(conn, agent_uid, requester_id, "memory", "read")
  if d.allow:
      ...
  elif d.needs_approval:
      ...     # 进入审批流，d.min_approvals 是需要的签名数
  else:
      ...     # 拒绝，d.reason 是原因
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Optional

from audit import log

__all__ = [
    "evaluate", "add_policy", "revoke_policy", "revoke_all_for",
    "list_policies", "resolve_role",
    "Role", "ResourceType", "Permission", "Decision",
]


# ============================================================
# 常量（与 schema.sql 的 CHECK 约束对齐）
# ============================================================

class Role:
    SELF = "self"
    DIRECT = "direct_family"
    EXTENDED = "extended_family"
    INHERITOR = "inheritor"
    WORLD = "world"
    ALL = {SELF, DIRECT, EXTENDED, INHERITOR, WORLD}


class ResourceType:
    MEMORY = "memory"
    RELATION = "relation"
    CREATIVE = "creative"
    ABILITY_CARD = "ability_card"
    CAD_ASSET = "cad_asset"
    ALL = "all"
    VALID = {MEMORY, RELATION, CREATIVE, ABILITY_CARD, CAD_ASSET}


class Permission:
    READ = "read"
    QUERY = "query"
    EXPORT = "export"
    CREATE = "create"
    PROXY = "proxy"
    VALID = {READ, QUERY, EXPORT, CREATE, PROXY}


# 直系关系类型（用于自动推导角色）
_DIRECT_RELATIONS = {
    "father", "mother", "son", "daughter", "spouse",
    "grandparent", "grandchild", "sibling",
}


# ============================================================
# 决策结果
# ============================================================

@dataclass
class Decision:
    allow: bool = False
    needs_approval: bool = False
    reason: str = ""
    requester_role: str = ""
    policy_uid: Optional[str] = None
    min_approvals: int = 0
    audit_uid: str = ""
    extras: dict = field(default_factory=dict)

    def __bool__(self) -> bool:
        return self.allow


# ============================================================
# 角色推导
# ============================================================

def resolve_role(conn, agent_uid: str, requester_id: str) -> str:
    """根据关系图自动推导请求者角色。"""
    if not requester_id:
        return Role.WORLD
    if requester_id == agent_uid:
        return Role.SELF

    row = conn.execute(
        """SELECT relation_type FROM person_relation
           WHERE agent_uid=? AND related_person_uid=?
           ORDER BY confidence DESC LIMIT 1""",
        (agent_uid, requester_id),
    ).fetchone()
    if not row:
        return Role.WORLD
    return Role.DIRECT if row["relation_type"] in _DIRECT_RELATIONS else Role.EXTENDED


# ============================================================
# 审计辅助
# ============================================================

def _audit(conn, agent_uid: str, requester_id: str,
           resource_type: str, permission: str,
           decision: Decision) -> str:
    """写审计并回填 decision.audit_uid。

    结果语义：
      allow          → result='ok'
      needs_approval → result='ok'      （不是拒绝，是等待审批）
      deny           → result='blocked'
    """
    result = "blocked" if not (decision.allow or decision.needs_approval) else "ok"
    cur = log(
        conn, agent_uid, requester_id, "read",
        target_type=f"policy:{resource_type}",
        target_uid=decision.policy_uid,
        result=result,
        detail={
            "action": "evaluate",
            "resource_type": resource_type,
            "permission": permission,
            "role": decision.requester_role,
            "allow": decision.allow,
            "needs_approval": decision.needs_approval,
            "reason": decision.reason,
        },
    )
    row = conn.execute(
        "SELECT audit_uid FROM audit_log WHERE current_hash=? LIMIT 1", (cur,)
    ).fetchone()
    decision.audit_uid = row["audit_uid"] if row else ""
    return cur


# ============================================================
# 核心判定
# ============================================================

def evaluate(conn, agent_uid: str, requester_id: str,
             resource_type: str, permission: str,
             requester_role: Optional[str] = None) -> Decision:
    """判定 requester 对 agent 的 resource 是否有 permission。

    返回 Decision：
      allow=True                       直接放行
      needs_approval=True              需要 d.min_approvals 个签名
      两者都 False                     拒绝，看 d.reason

    任何判定都写 audit_log，写完后由本函数内部 commit。
    """
    if resource_type not in ResourceType.VALID:
        raise ValueError(f"非法 resource_type: {resource_type}")
    if permission not in Permission.VALID:
        raise ValueError(f"非法 permission: {permission}")

    if not agent_uid:
        return Decision(allow=False, reason="agent_uid 为空")

    person = conn.execute(
        "SELECT 1 FROM person_subject WHERE agent_uid=?", (agent_uid,)
    ).fetchone()
    if not person:
        d = Decision(allow=False, reason=f"主体不存在: {agent_uid}",
                     requester_role=Role.WORLD)
        _audit(conn, agent_uid, requester_id, resource_type, permission, d)
        conn.commit()
        return d

    role = requester_role or resolve_role(conn, agent_uid, requester_id)
    if role not in Role.ALL:
        raise ValueError(f"非法 requester_role: {role}")

    if role == Role.SELF:
        d = Decision(allow=True, reason="本人操作，无需策略",
                     requester_role=Role.SELF)
        _audit(conn, agent_uid, requester_id, resource_type, permission, d)
        conn.commit()
        return d

    row = conn.execute(
        """SELECT policy_uid, min_approvals
           FROM access_policy
           WHERE agent_uid=?
             AND resource_type IN (?, 'all')
             AND subject_role=?
             AND permission=?
             AND status='active'
           ORDER BY min_approvals DESC, id ASC
           LIMIT 1""",
        (agent_uid, resource_type, role, permission),
    ).fetchone()

    if not row:
        d = Decision(allow=False,
                     reason=f"无匹配策略: {role} × {resource_type} × {permission}",
                     requester_role=role)
        _audit(conn, agent_uid, requester_id, resource_type, permission, d)
        conn.commit()
        return d

    policy_uid = row["policy_uid"]
    min_ap = int(row["min_approvals"])

    if min_ap == 0:
        d = Decision(allow=True, reason="策略允许",
                     requester_role=role, policy_uid=policy_uid,
                     min_approvals=0)
    else:
        d = Decision(allow=False, needs_approval=True,
                     reason=f"需要 {min_ap} 个签名",
                     requester_role=role, policy_uid=policy_uid,
                     min_approvals=min_ap)

    _audit(conn, agent_uid, requester_id, resource_type, permission, d)
    conn.commit()
    return d


# ============================================================
# 策略管理
# ============================================================

def add_policy(conn, agent_uid: str,
               resource_type: str, subject_role: str, permission: str,
               min_approvals: int = 0,
               conditions: Optional[dict] = None,
               actor: str = "self") -> str:
    """新增一条访问策略。返回 policy_uid。"""
    if not agent_uid:
        raise ValueError("agent_uid 不能为空")
    if not conn.execute(
        "SELECT 1 FROM person_subject WHERE agent_uid=?", (agent_uid,)
    ).fetchone():
        raise ValueError(f"主体不存在: {agent_uid}")
    if resource_type not in (ResourceType.VALID | {ResourceType.ALL}):
        raise ValueError(f"非法 resource_type: {resource_type}")
    if subject_role not in Role.ALL:
        raise ValueError(f"非法 subject_role: {subject_role}")
    if permission not in Permission.VALID:
        raise ValueError(f"非法 permission: {permission}")
    if min_approvals < 0:
        raise ValueError(f"min_approvals 不能为负: {min_approvals}")

    policy_uid = f"POL-{uuid.uuid4().hex[:12].upper()}"
    conn.execute(
        """INSERT INTO access_policy
           (policy_uid, agent_uid, resource_type, subject_role,
            permission, conditions_json, min_approvals, status)
           VALUES (?,?,?,?,?,?,?,?)""",
        (policy_uid, agent_uid, resource_type, subject_role,
         permission, json.dumps(conditions or {}, ensure_ascii=False),
         min_approvals, "active"),
    )
    log(conn, agent_uid, actor, "authorize", "access_policy", policy_uid,
        detail={"resource_type": resource_type, "subject_role": subject_role,
                "permission": permission, "min_approvals": min_approvals})
    conn.commit()
    return policy_uid


def revoke_policy(conn, policy_uid: str, actor: str = "self") -> None:
    """撤销一条策略。不存在或已撤销会报错。"""
    row = conn.execute(
        "SELECT agent_uid, status FROM access_policy WHERE policy_uid=?",
        (policy_uid,),
    ).fetchone()
    if not row:
        raise ValueError(f"策略不存在: {policy_uid}")
    if row["status"] == "revoked":
        raise ValueError(f"策略已撤销: {policy_uid}")

    conn.execute(
        "UPDATE access_policy SET status='revoked' WHERE policy_uid=?",
        (policy_uid,),
    )
    log(conn, row["agent_uid"], actor, "authorize", "access_policy", policy_uid,
        detail={"op": "revoke"})
    conn.commit()


def revoke_all_for(conn, agent_uid: str, subject_role: str,
                   actor: str = "self",
                   resource_type: Optional[str] = None,
                   permission: Optional[str] = None) -> int:
    """批量撤销某主体给某角色的活跃策略，返回撤销条数。

    可按 resource_type / permission 进一步过滤。
    典型用法：revoke_all_for(conn, agent_uid, "direct_family")
    撤销直系亲属的全部权限，包括 all 兜底策略。
    """
    if subject_role not in Role.ALL:
        raise ValueError(f"非法 subject_role: {subject_role}")
    if resource_type is not None and resource_type not in (ResourceType.VALID | {ResourceType.ALL}):
        raise ValueError(f"非法 resource_type: {resource_type}")
    if permission is not None and permission not in Permission.VALID:
        raise ValueError(f"非法 permission: {permission}")

    sql = ("SELECT policy_uid FROM access_policy "
           "WHERE agent_uid=? AND subject_role=? AND status='active'")
    args: list = [agent_uid, subject_role]
    if resource_type:
        sql += " AND resource_type=?"
        args.append(resource_type)
    if permission:
        sql += " AND permission=?"
        args.append(permission)

    rows = conn.execute(sql, args).fetchall()
    for r in rows:
        revoke_policy(conn, r["policy_uid"], actor=actor)
    return len(rows)


def list_policies(conn, agent_uid: str, *, include_revoked: bool = False):
    sql = "SELECT * FROM access_policy WHERE agent_uid=?"
    if not include_revoked:
        sql += " AND status='active'"
    sql += " ORDER BY id ASC"
    return conn.execute(sql, (agent_uid,)).fetchall()


# ============================================================
# 自查（python policy.py）
# ============================================================

if __name__ == "__main__":
    import os
    import sqlite3
    import tempfile

    from audit import verify_chain

    MIN_SCHEMA = """
    PRAGMA foreign_keys = ON;
    CREATE TABLE person_subject (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        agent_uid TEXT NOT NULL UNIQUE,
        display_name TEXT NOT NULL,
        id_status TEXT NOT NULL DEFAULT 'defining',
        family_node_id INTEGER,
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    );
    CREATE TABLE person_relation (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        relation_uid TEXT NOT NULL UNIQUE,
        agent_uid TEXT NOT NULL,
        related_person_uid TEXT NOT NULL,
        relation_type TEXT NOT NULL,
        relation_label TEXT,
        confidence REAL NOT NULL DEFAULT 1.0,
        status TEXT NOT NULL DEFAULT 'normal'
    );
    CREATE TABLE access_policy (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        policy_uid TEXT NOT NULL UNIQUE,
        agent_uid TEXT NOT NULL,
        resource_type TEXT NOT NULL,
        subject_role TEXT NOT NULL,
        permission TEXT NOT NULL,
        conditions_json TEXT,
        min_approvals INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'active',
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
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

    db = os.path.join(tempfile.gettempdir(), "pmm_policy_selfcheck.db")
    if os.path.exists(db):
        os.remove(db)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    conn.executescript(MIN_SCHEMA)

    print("=" * 64)
    print("policy.py 自查")
    print("=" * 64)

    # 造两个人 + 一条父子关系
    conn.execute("INSERT INTO person_subject (agent_uid, display_name) VALUES (?,?)",
                 ("PMM-A", "张三"))
    conn.execute("INSERT INTO person_subject (agent_uid, display_name) VALUES (?,?)",
                 ("PMM-B", "张小三"))
    conn.execute(
        """INSERT INTO person_relation
           (relation_uid, agent_uid, related_person_uid, relation_type)
           VALUES (?,?,?,?)""",
        ("REL-1", "PMM-A", "PMM-B", "son"),
    )
    conn.commit()
    print("\n① 测试主体就绪: PMM-A(张三), PMM-B(张小三, 儿子)")

    # ② 角色推导
    print("\n② 角色推导")
    print(f"  A 看 B   : {resolve_role(conn, 'PMM-A', 'PMM-B')}   （期望 direct_family）")
    print(f"  A 看 A   : {resolve_role(conn, 'PMM-A', 'PMM-A')}   （期望 self）")
    print(f"  A 看外部 : {resolve_role(conn, 'PMM-A', 'PMM-EXT')} （期望 world）")

    # ③ 无策略时拒绝
    print("\n③ B 读 A 记忆（无策略）")
    d = evaluate(conn, "PMM-A", "PMM-B", "memory", "read")
    print(f"  allow={d.allow}  needs_approval={d.needs_approval}  reason={d.reason}")

    # ④ 加策略后放行
    print("\n④ A 给直系亲属加策略：read memory")
    pid1 = add_policy(conn, "PMM-A", "memory", "direct_family", "read")
    print(f"  policy_uid = {pid1}")
    d = evaluate(conn, "PMM-A", "PMM-B", "memory", "read")
    print(f"  B 读 A 记忆：allow={d.allow} reason={d.reason}")

    # ⑤ 多签策略
    print("\n⑤ A 给直系亲属加策略：create memory 需 2 签")
    pid2 = add_policy(conn, "PMM-A", "memory", "direct_family", "create",
                      min_approvals=2)
    print(f"  policy_uid = {pid2}")
    d = evaluate(conn, "PMM-A", "PMM-B", "memory", "create")
    print(f"  B 创建 A 记忆：allow={d.allow} needs_approval={d.needs_approval} "
          f"min_approvals={d.min_approvals}")

    # ⑥ 显式 relation 策略（不与 memory 交叉干扰）
    print("\n⑥ 加 relation 策略覆盖 relation")
    pid3 = add_policy(conn, "PMM-A", "relation", "direct_family", "read")
    print(f"  policy_uid = {pid3}")
    d = evaluate(conn, "PMM-A", "PMM-B", "relation", "read")
    print(f"  B 读 A 关系：allow={d.allow} reason={d.reason}")

    # ⑦ self 永远放行
    print("\n⑦ A 读自己记忆（self 放行）")
    d = evaluate(conn, "PMM-A", "PMM-A", "memory", "read")
    print(f"  allow={d.allow} reason={d.reason}")

    # ⑧ 撤销 memory 策略后回到拒绝（此时无 all 策略干扰）
    print("\n⑧ 撤销 read memory 策略")
    revoke_policy(conn, pid1)
    d = evaluate(conn, "PMM-A", "PMM-B", "memory", "read")
    print(f"  allow={d.allow} reason={d.reason}   （期望 allow=False）")

    # ⑧b all 策略覆盖一切
    print("\n⑧b 加 all 策略，验证覆盖 memory / cad_asset")
    pid_all = add_policy(conn, "PMM-A", "all", "direct_family", "read")
    print(f"  policy_uid = {pid_all}")
    for rt in ("memory", "cad_asset", "ability_card"):
        d = evaluate(conn, "PMM-A", "PMM-B", rt, "read")
        print(f"  B 读 A {rt:<12}：allow={d.allow}")

    # ⑧c 撤销 all 后再次拒绝
    print("\n⑧c 撤销 all 策略")
    revoke_policy(conn, pid_all)
    d = evaluate(conn, "PMM-A", "PMM-B", "memory", "read")
    print(f"  allow={d.allow} reason={d.reason}   （期望 allow=False）")

    # ⑧d 批量撤销
    print("\n⑧d revoke_all_for 批量撤销 direct_family")
    n = revoke_all_for(conn, "PMM-A", "direct_family")
    print(f"  撤销 {n} 条")
    d = evaluate(conn, "PMM-A", "PMM-B", "relation", "read")
    print(f"  B 读 A 关系：allow={d.allow}   （期望 False）")

    # ⑨ 参数校验
    print("\n⑨ 参数校验")
    for name, fn in [
        ("非法 resource_type", lambda: add_policy(conn, "PMM-A", "bad", "self", "read")),
        ("非法 subject_role",  lambda: add_policy(conn, "PMM-A", "memory", "bad", "read")),
        ("非法 permission",    lambda: add_policy(conn, "PMM-A", "memory", "self", "bad")),
        ("min_approvals 为负", lambda: add_policy(conn, "PMM-A", "memory", "self", "read", -1)),
        ("主体不存在",         lambda: add_policy(conn, "PMM-NONE", "memory", "self", "read")),
    ]:
        try:
            fn()
            print(f"  ✗ {name}: 未拦截")
        except ValueError as e:
            print(f"  ✓ {name}: {e}")

    # ⑩ 审计链
    print("\n⑩ 审计链校验")
    res = verify_chain(conn)
    print(f"  {res}")
    n = conn.execute("SELECT COUNT(*) AS c FROM audit_log").fetchone()["c"]
    print(f"  审计条数: {n}")

    conn.close()
    print("\n" + "=" * 64)
    print("✓ policy.py 自查完成")
    print("=" * 64)