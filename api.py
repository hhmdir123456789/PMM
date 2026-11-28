"""PMM API 层 —— 权限装闸 + 业务编排

所有对外接口的唯一入口：
  1. 先 policy.evaluate 判权限
  2. deny           → 抛 PermissionDenied
  3. needs_approval → 抛 ApprovalRequired（带 min_approvals）
  4. allow          → 调 core / creative_agent 业务函数

业务函数（core / creative_agent）不再自己做权限判定，权限统一在 api 层处理。

设计约定：
  * api_* 函数签名统一为 (conn, agent_uid, requester_id, ...payload...)
  * agent_uid 是被访问的主体，requester_id 是请求者
  * self 永远 allow（由 policy 内部保证），但依然写审计
  * 权限失败不写业务审计（policy 已经写了判定审计）
  * 系统级操作（建人、建家庭）不走权限，直接调 core
  * 所有 api_* 函数不 commit，由内部业务函数自己 commit

用法：
  from api import api_add_memory, PermissionDenied, ApprovalRequired

  try:
      m = api_add_memory(conn, "PMM-A", "PMM-B", "1990年全家福")
  except PermissionDenied as e:
      print(f"拒绝: {e}")
  except ApprovalRequired as e:
      print(f"需 {e.min_approvals} 个签名")
"""
from __future__ import annotations

import sqlite3
from typing import Optional

from audit import log
from db import db_path as current_db_path
from core import (
    create_person, create_family,
    add_memory, add_relation,
    list_memories, list_relations, get_person,
    get_identity_instance, update_memory,
    set_level,
)
from creative_agent import (
    run_creative_task, list_tasks, get_task, get_output, revoke_output,
    ensure_creative_agent,
)
from creative_check import publish
from policy import evaluate, add_policy, revoke_policy, Decision
from migration import (
    register_carrier, list_carriers, health_check_carrier,
    create_replica, verify_replica, list_replicas,
    run_continuity_test, migrate as migrate_carrier, rollback_migration,
    seal_agent, unseal_agent, list_migrations, list_lifecycle,
)
from legacy import (
    add_document, list_documents, revoke_document, verify_document,
    find_expired_documents, expire_documents,
    mark_death as mark_death_enriched, mark_alive,
)
from media import (
    attach_media, list_media, remove_media, verify_media, media_by_memory,
)
from agent_design import (
    catalog as ability_catalog,
    design_agent as design_agent_core,
    get_design as get_agent_design,
    ensure_default_design as ensure_agent_design,
)
from learning import (
    list_experience as list_agent_experience, stats as agent_experience_stats,
)
from bionic import run as bionic_run
from eternity import (
    build_report as build_eternity_report,
    format_report as format_eternity_report,
)
from persona import (
    design_persona as design_persona_core,
    get_persona, persona_check,
)
from level_gate import evaluate as gate_evaluate, summary as gate_summary
from knowledge import (
    search as knowledge_search, scenes as knowledge_scenes,
    list_entries as knowledge_list, append_entry as knowledge_append,
)
from growth import (
    metrics as growth_metrics, manifest as growth_manifest,
    propose as growth_propose, apply as growth_apply,
)
from pack import (
    create_pack as pack_create, inspect_pack as pack_inspect,
    install_pack as pack_install, list_packs as pack_list,
    remove_pack as pack_remove, mark_pack as pack_mark,
    list_registry as pack_registry,
)
from sessions import (
    record_session, list_sessions as list_agent_sessions,
    get_session as get_agent_session, recent_messages,
)
from planner import query_from_goal
from retrieval import search_memories
from planner import plan as agent_plan, run as agent_run
from tools import list_tools as agent_tools
from value_kernel import ensure_value_kernel, get_value_kernel

__all__ = [
    # 异常
    "PermissionDenied", "ApprovalRequired",
    # 系统级（不走权限）
    "api_create_person", "api_create_family", "api_set_level", "api_mark_death",
    # 授权文件（E3）
    "api_add_authorization", "api_list_authorizations",
    "api_revoke_authorization", "api_verify_authorization", "api_mark_alive",
    "api_find_expired_authorizations", "api_expire_authorizations",
    # 智能体运行时（MVP）
    "api_list_agent_tools", "api_agent_plan", "api_agent_run",
    "api_ensure_value_kernel", "api_get_value_kernel",
    "api_ensure_creative_agent", "api_list_instances",
    "api_ability_catalog", "api_get_agent_design",
    "api_ensure_agent_design", "api_design_agent",
    "api_list_agent_experience", "api_agent_experience_stats",
    "api_bionic_run",
    "api_design_persona", "api_get_persona", "api_persona_check",
    "api_eternity_report", "api_eternity_report_text",
    "api_gate_summary", "api_proxy_reply",
    "api_knowledge_search", "api_knowledge_scenes", "api_knowledge_list",
    "api_knowledge_grow",
    "api_growth_metrics", "api_growth_manifest",
    "api_growth_propose", "api_growth_apply",
    "api_list_agent_sessions", "api_get_agent_session",
    "api_agent_pack", "api_agent_pack_inspect", "api_agent_pack_install",
    "api_agent_pack_list", "api_agent_pack_remove",
    "api_agent_pack_mark", "api_agent_pack_registry",
    # 权限管理的入口
    "api_add_policy", "api_revoke_policy",
    # 记忆
    "api_add_memory", "api_list_memories", "api_update_memory",
    "api_attach_media", "api_list_media", "api_media_by_memory",
    "api_verify_media", "api_remove_media",
    # 关系
    "api_add_relation", "api_list_relations",
    # 主体查询
    "api_get_person", "api_get_identity_instance",
    "api_list_persons", "api_list_families",
    # 创造力
    "api_run_creative_task", "api_publish_output",
    "api_revoke_output", "api_list_tasks", "api_get_task", "api_get_output",
    # 载体 / 副本 / 迁移 / 封存（系统级，不走权限）
    "api_register_carrier", "api_list_carriers", "api_health_check_carrier",
    "api_create_replica", "api_verify_replica", "api_list_replicas",
    "api_run_continuity_test", "api_migrate", "api_rollback_migration",
    "api_latest_successful_migration",
    "api_seal_agent", "api_unseal_agent",
    "api_list_migrations", "api_list_lifecycle",
]


# ============================================================
# 异常
# ============================================================

class PermissionDenied(PermissionError):
    """权限拒绝。携带 reason 和 policy_uid。"""
    def __init__(self, reason: str, policy_uid: Optional[str] = None):
        self.policy_uid = policy_uid
        super().__init__(reason)


class ApprovalRequired(Exception):
    """需要多签审批，不直接拒绝。"""
    def __init__(self, reason: str, min_approvals: int,
                 policy_uid: Optional[str] = None):
        self.min_approvals = min_approvals
        self.policy_uid = policy_uid
        super().__init__(f"{reason}（需 {min_approvals} 个签名）")


# ============================================================
# 权限检查辅助
# ============================================================

def _check(conn: sqlite3.Connection, agent_uid: str, requester_id: str,
           resource_type: str, permission: str) -> Decision:
    """判权限：allow 返回 Decision，needs_approval 抛 ApprovalRequired，
    deny 抛 PermissionDenied。"""
    d = evaluate(conn, agent_uid, requester_id, resource_type, permission)
    if d.allow:
        return d
    if d.needs_approval:
        raise ApprovalRequired(d.reason, d.min_approvals, d.policy_uid)
    raise PermissionDenied(d.reason, d.policy_uid)


# ============================================================
# 系统级 API（不走权限）
# ============================================================

def api_create_family(conn, family_name: str, region_code: str = "CN"):
    """建家庭节点。系统级操作，不走权限。"""
    return create_family(conn, family_name, region_code)


def api_create_person(conn, display_name: str,
                      family_node_id: Optional[int] = None,
                      gender: Optional[str] = None,
                      birth_date: Optional[str] = None):
    """建主体。系统级操作，不走权限。"""
    return create_person(conn, display_name, family_node_id, gender, birth_date)


def api_set_level(conn, agent_uid: str,
                  run_level: Optional[str] = None,
                  eternal_status: Optional[str] = None,
                  actor: str = "self"):
    """切换等级 / 永生状态。系统级操作，不走权限。"""
    return set_level(conn, agent_uid, run_level, eternal_status, actor)


def api_mark_death(conn, agent_uid: str, death_date: str,
                   reason: str = "", actor: str = "self") -> str:
    """标记死亡：id_status → memorial + lifecycle_event。系统级，不走权限。"""
    return mark_death_enriched(conn, agent_uid, death_date,
                               reason=reason, actor=actor)


def api_mark_alive(conn, agent_uid: str, reason: str = "",
                   actor: str = "self") -> None:
    """撤销死亡标记（复核纠错）。系统级，不走权限。"""
    mark_alive(conn, agent_uid, reason=reason, actor=actor)


# ============================================================
# 授权文件（E3，系统级）
# ============================================================

def api_add_authorization(conn, agent_uid: str, doc_type: str,
                          file_path: Optional[str] = None,
                          signed_by: Optional[str] = None,
                          effective_at: Optional[str] = None,
                          expires_at: Optional[str] = None,
                          actor: str = "self") -> str:
    """登记授权文件（预嘱/遗嘱/伦理审查/资源协议），返回 doc_uid。"""
    return add_document(conn, agent_uid, doc_type, file_path=file_path,
                        signed_by=signed_by, effective_at=effective_at,
                        expires_at=expires_at, actor=actor)


def api_list_authorizations(conn, agent_uid: str,
                            doc_type: Optional[str] = None):
    return list_documents(conn, agent_uid, doc_type)


def api_revoke_authorization(conn, doc_uid: str, reason: str = "",
                             actor: str = "self") -> None:
    revoke_document(conn, doc_uid, reason=reason, actor=actor)


def api_verify_authorization(conn, doc_uid: str, actor: str = "self") -> dict:
    return verify_document(conn, doc_uid, actor=actor)


def api_find_expired_authorizations(conn, agent_uid: Optional[str] = None,
                                    as_of: Optional[str] = None):
    """只查：到期但仍是 active 的授权文件。"""
    return find_expired_documents(conn, agent_uid, as_of)


def api_expire_authorizations(conn, agent_uid: Optional[str] = None,
                              as_of: Optional[str] = None,
                              apply: bool = False,
                              actor: str = "system") -> list:
    """到期批处理：apply=False 预览，apply=True 置 expired 并写审计。"""
    return expire_documents(conn, agent_uid, as_of, apply=apply, actor=actor)


# ============================================================
# 权限管理的入口
# ============================================================

def api_add_policy(conn, agent_uid: str, requester_id: str,
                   resource_type: str, subject_role: str, permission: str,
                   min_approvals: int = 0, conditions: Optional[dict] = None) -> str:
    """加策略。只有本人才能给自己加策略。"""
    if requester_id != agent_uid:
        raise PermissionDenied(f"只有本人才能给自己加策略: {agent_uid}")
    return add_policy(conn, agent_uid, resource_type, subject_role,
                      permission, min_approvals, conditions,
                      actor=requester_id)


def api_revoke_policy(conn, agent_uid: str, requester_id: str,
                      policy_uid: str) -> None:
    """撤策略。只有本人才能撤。"""
    if requester_id != agent_uid:
        raise PermissionDenied(f"只有本人才能撤策略: {agent_uid}")
    return revoke_policy(conn, policy_uid, actor=requester_id)


# ============================================================
# 记忆 API
# ============================================================

def api_add_memory(conn, agent_uid: str, requester_id: str,
                   title: str, **kwargs) -> str:
    """加记忆。需要 memory × create 权限。"""
    _check(conn, agent_uid, requester_id, "memory", "create")
    return add_memory(conn, agent_uid, title, **kwargs)


def api_list_memories(conn, agent_uid: str, requester_id: str,
                      memory_type: Optional[str] = None,
                      privacy: Optional[tuple] = None,
                      limit: int = 100):
    """列记忆。需要 memory × read 权限。"""
    _check(conn, agent_uid, requester_id, "memory", "read")
    return list_memories(conn, agent_uid, memory_type, privacy, limit)


def api_update_memory(conn, agent_uid: str, requester_id: str,
                      memory_uid: str, **fields) -> None:
    """编辑记忆正文/标题/时间。需要 memory × create 权限（self 恒允许）。"""
    _check(conn, agent_uid, requester_id, "memory", "create")
    row = conn.execute(
        "SELECT agent_uid FROM memory_item WHERE memory_uid=?", (memory_uid,)
    ).fetchone()
    if not row or row["agent_uid"] != agent_uid:
        raise ValueError(f"记忆不存在或不属于该主体: {memory_uid}")
    update_memory(conn, memory_uid, **fields)


# ============================================================
# 记忆媒体（图片 / 音频 / 视频 / 文档）
# ============================================================

def api_attach_media(conn, agent_uid: str, memory_uid: str, file_path: str,
                     media_type: Optional[str] = None,
                     captured_at: Optional[str] = None,
                     location: Optional[str] = None,
                     device: Optional[str] = None) -> str:
    """给记忆挂媒体文件（复制进 media 仓库，返回 media_uid）。"""
    return attach_media(conn, agent_uid, memory_uid, file_path,
                        media_type=media_type, captured_at=captured_at,
                        location=location, device=device)


def api_list_media(conn, memory_uid: str):
    return list_media(conn, memory_uid)


def api_media_by_memory(conn, agent_uid: str):
    return media_by_memory(conn, agent_uid)


def api_verify_media(conn, media_uid: str) -> dict:
    return verify_media(conn, media_uid)


def api_remove_media(conn, media_uid: str, delete_file: bool = True) -> None:
    remove_media(conn, media_uid, delete_file=delete_file)


# ============================================================
# 关系 API
# ============================================================

def api_add_relation(conn, agent_uid: str, requester_id: str,
                     related_uid: str, relation_type: str,
                     label: Optional[str] = None,
                     strength: float = 0.5,
                     confidence: float = 1.0,
                     privacy_level: str = "family") -> str:
    """加关系。需要 relation × create 权限。"""
    _check(conn, agent_uid, requester_id, "relation", "create")
    return add_relation(conn, agent_uid, related_uid, relation_type,
                        label, strength, confidence, privacy_level)


def api_list_relations(conn, agent_uid: str, requester_id: str,
                       limit: int = 200):
    """列关系。需要 relation × read 权限。"""
    _check(conn, agent_uid, requester_id, "relation", "read")
    return list_relations(conn, agent_uid, limit)


# ============================================================
# 主体查询 API
# ============================================================

def api_get_person(conn, agent_uid: str, requester_id: str):
    """查主体基本信息。需要 memory × read 权限（最低门槛）。"""
    _check(conn, agent_uid, requester_id, "memory", "read")
    return get_person(conn, agent_uid)


def api_get_identity_instance(conn, agent_uid: str) -> Optional[dict]:
    """查本体实例（运行状态 / 等级 / 当前载体）。系统级只读。"""
    row = get_identity_instance(conn, agent_uid)
    return dict(row) if row else None


def api_list_families(conn):
    """列家庭节点。系统级只读，供界面/CLI 选择。"""
    return conn.execute(
        "SELECT id, family_uid, family_name, region_code, created_at "
        "FROM family_node ORDER BY id DESC"
    ).fetchall()


def api_list_persons(conn, limit: int = 500):
    """列主体（含家庭名、实例状态、等级、当前载体）。系统级只读。"""
    return conn.execute(
        """SELECT p.agent_uid, p.display_name, p.id_status,
                  p.family_node_id, f.family_name,
                  i.status AS instance_status, i.run_level,
                  i.eternal_status, i.carrier_id
           FROM person_subject p
           LEFT JOIN family_node f ON f.id = p.family_node_id
           LEFT JOIN agent_instance i
             ON i.agent_uid = p.agent_uid AND i.agent_type = 'identity'
           ORDER BY p.id DESC LIMIT ?""",
        (max(1, min(int(limit), 5000)),),
    ).fetchall()


# ============================================================
# 创造力 API
# ============================================================

def api_run_creative_task(conn, agent_uid: str, requester_id: str,
                          task_type: str = "family_story",
                          approver: Optional[str] = None,
                          auto_publish: bool = False,
                          topic: Optional[str] = None) -> dict:
    """跑创造力任务。需要 creative × create 权限。topic 用于按提问检索。"""
    _check(conn, agent_uid, requester_id, "creative", "create")
    return run_creative_task(conn, agent_uid, task_type,
                             requester=requester_id,
                             approver=approver,
                             auto_publish=auto_publish,
                             topic=topic)


def api_publish_output(conn, agent_uid: str, requester_id: str,
                       output_uid: str) -> None:
    """发布创造输出。需要 creative × create 权限。"""
    _check(conn, agent_uid, requester_id, "creative", "create")
    return publish(conn, output_uid, approver_id=requester_id)


def api_revoke_output(conn, agent_uid: str, requester_id: str,
                      output_uid: str, reason: str = "") -> None:
    """撤销已发布输出。需要 creative × create 权限。"""
    _check(conn, agent_uid, requester_id, "creative", "create")
    return revoke_output(conn, output_uid, actor=requester_id, reason=reason)


def api_list_tasks(conn, agent_uid: str, requester_id: str,
                   status: Optional[str] = None, limit: int = 50):
    """列创造任务。需要 creative × read 权限。"""
    _check(conn, agent_uid, requester_id, "creative", "read")
    return list_tasks(conn, agent_uid, status, limit)


def api_get_task(conn, agent_uid: str, requester_id: str, task_uid: str):
    """查单个任务。需要 creative × read 权限。"""
    _check(conn, agent_uid, requester_id, "creative", "read")
    return get_task(conn, task_uid)


def api_get_output(conn, agent_uid: str, requester_id: str, output_uid: str):
    """查单个输出。需要 creative × read 权限。"""
    _check(conn, agent_uid, requester_id, "creative", "read")
    return get_output(conn, output_uid)


# ============================================================
# 载体 / 副本 / 迁移 / 封存（系统级，不走权限）
# ============================================================
# 说明：迁移是「主体自己的存续动作」，与 set_level / mark_death 同级，
# 由主体自身的生命周期事件记录，不经过访问策略判定。

def api_register_carrier(conn, carrier_type: str, location_desc: str = "",
                         encryption_level: str = "standard",
                         actor: str = "system"):
    """注册运行载体。返回 (carrier_uid, carrier_id) —— id 供后续命令引用。"""
    uid = register_carrier(conn, carrier_type, location_desc,
                           encryption_level, actor=actor)
    row = conn.execute("SELECT id FROM carrier WHERE carrier_uid=?", (uid,)).fetchone()
    return uid, int(row["id"])


def api_list_carriers(conn):
    """列全部载体。系统级只读。"""
    return list_carriers(conn)


def api_health_check_carrier(conn, carrier_id: int, actor: str = "system") -> str:
    """载体健康检查：healthy / degraded / offline。"""
    return health_check_carrier(conn, carrier_id, actor=actor)


def api_create_replica(conn, agent_uid: str, carrier_id: int,
                       replica_type: str = "full", actor: str = "system") -> str:
    """在指定载体上建副本。返回 replica_uid。"""
    return create_replica(conn, agent_uid, carrier_id, replica_type, actor=actor)


def api_verify_replica(conn, replica_uid: str, actor: str = "system") -> bool:
    """校验副本完整性。通过 True，失败 False（状态会写成 corrupted）。"""
    return verify_replica(conn, replica_uid, actor=actor)


def api_list_replicas(conn, agent_uid: str):
    return list_replicas(conn, agent_uid)


def api_run_continuity_test(conn, agent_uid: str, actor: str = "self") -> dict:
    """连续性测试（身份 / 记忆 / 关系 / 审计 / 等级）。"""
    return run_continuity_test(conn, agent_uid, actor=actor)


def api_migrate(conn, agent_uid: str, to_carrier_id: int,
                from_carrier_id: Optional[int] = None,
                actor: str = "self") -> dict:
    """迁移到目标载体。失败不切 carrier_id，返回 dict 里带原因。"""
    return migrate_carrier(conn, agent_uid, to_carrier_id,
                           from_carrier_id=from_carrier_id, actor=actor)


def api_rollback_migration(conn, migration_uid: str,
                           actor: str = "self", reason: str = "") -> Optional[int]:
    """回滚一次成功迁移。返回回滚后的 carrier_id（无源载体时为 None）。"""
    row = conn.execute(
        "SELECT from_carrier_id FROM migration_record WHERE migration_uid=?",
        (migration_uid,),
    ).fetchone()
    rollback_migration(conn, migration_uid, actor=actor, reason=reason)
    if row is None or row["from_carrier_id"] is None:
        return None
    return int(row["from_carrier_id"])


def api_latest_successful_migration(conn,
                                    agent_uid: Optional[str] = None) -> Optional[str]:
    """最近一条 success 迁移（可按主体过滤），供 migrate --rollback-last 用。"""
    if agent_uid:
        row = conn.execute(
            "SELECT migration_uid FROM migration_record "
            "WHERE agent_uid=? AND status='success' ORDER BY id DESC LIMIT 1",
            (agent_uid,),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT migration_uid FROM migration_record "
            "WHERE status='success' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return row["migration_uid"] if row else None


def api_seal_agent(conn, agent_uid: str, actor: str = "self",
                   reason: str = "") -> None:
    """封存：编号保留，不再主动运行。"""
    seal_agent(conn, agent_uid, actor=actor, reason=reason)


def api_unseal_agent(conn, agent_uid: str, actor: str = "self",
                     reason: str = "") -> None:
    """解封：回到 readonly。"""
    unseal_agent(conn, agent_uid, actor=actor, reason=reason)


def api_list_migrations(conn, agent_uid: str, limit: int = 50):
    return list_migrations(conn, agent_uid, limit)


def api_list_lifecycle(conn, agent_uid: str, limit: int = 100):
    return list_lifecycle(conn, agent_uid, limit)


# ============================================================
# 智能体运行时（MVP：规则规划 + 工具调用）
# ============================================================

def api_list_agent_tools() -> list[dict]:
    """列出智能体可调用的工具（带读/写标记）。"""
    return agent_tools()


def api_agent_plan(conn, agent_uid: str, goal: str) -> list[dict]:
    """只规划不执行；同时记录一条 plan 会话（同目标 10 分钟内合并）。"""
    steps = agent_plan(goal)
    text = " → ".join(s["tool"] for s in steps) or "（无可用步骤）"
    record_session(conn, agent_uid, goal, "plan", "ok",
                   [{"role": "你", "text": goal},
                    {"role": "规划", "text": text}],
                   summary="规划 " + text)
    return steps


def api_agent_run(conn, agent_uid: str, goal: str) -> dict:
    """规划 + 执行，返回 {goal, plan, results, ok, session_uid}。"""
    res = agent_run(conn, agent_uid, goal)
    d = res.get("design") or {}
    lines = [f"设计 {d.get('design_uid', '-')} v{d.get('version_no', '-')}",
             "计划 " + " → ".join(s["tool"] for s in res.get("plan") or [])]
    for r in res.get("results") or []:
        mark = "OK" if r["ok"] else "FAIL"
        detail = r.get("result") if r["ok"] else r.get("error")
        lines.append(f"[{mark}] {r['tool']}: {str(detail)[:300]}")
    res["session_uid"] = record_session(
        conn, agent_uid, goal, "run", "ok" if res.get("ok") else "fail",
        [{"role": "你", "text": goal},
         {"role": "智能体", "text": "\n".join(lines)}],
        summary="计划 " + " → ".join(s["tool"] for s in res.get("plan") or []))
    return res


def api_ensure_value_kernel(conn, agent_uid: str,
                            actor: str = "system") -> str:
    """确保主体有只读价值内核（老库回填用）。"""
    return ensure_value_kernel(conn, agent_uid, actor=actor)


def api_get_value_kernel(conn, agent_uid: str):
    return get_value_kernel(conn, agent_uid)


# ============================================================
# 智能体能力设计（个人按能力设计 → 唯一性；功能按设计生成）
# ============================================================

def api_ability_catalog() -> list[dict]:
    return ability_catalog()


def api_get_agent_design(conn, agent_uid: str):
    return get_agent_design(conn, agent_uid)


def api_ensure_agent_design(conn, agent_uid: str) -> dict:
    """没有设计时建默认设计（幂等），返回最新设计。"""
    return ensure_agent_design(conn, agent_uid)


def api_design_agent(conn, agent_uid: str, abilities: list[str],
                     display_name: Optional[str] = None,
                     principles: Optional[str] = None) -> dict:
    """保存能力设计；返回带唯一编号/指纹/派生工具的设计。"""
    return design_agent_core(conn, agent_uid, abilities,
                             display_name=display_name,
                             principles=principles)


def api_list_agent_experience(conn, agent_uid: str, limit: int = 20):
    return list_agent_experience(conn, agent_uid, limit)


def api_agent_experience_stats(conn, agent_uid: str) -> dict:
    return agent_experience_stats(conn, agent_uid)


def api_bionic_run(conn, agent_uid: str, goal: str,
                   parallel: bool = True, on_event=None) -> dict:
    """仿生流水：海马体 → 大脑 → 审查 → 执行 → 学习（事件驱动）。"""
    res = bionic_run(conn, agent_uid, goal, parallel=parallel,
                     db_path=current_db_path(), on_event=on_event)
    d = res.get("design") or {}
    lines = [
        f"设计 {d.get('design_uid', '-')} v{d.get('version_no', '-')}",
        "计划 " + " → ".join(s["tool"] for s in res.get("plan") or []),
    ]
    for r in res.get("results") or []:
        mark = "OK" if r["ok"] else "FAIL"
        detail = r.get("result") if r["ok"] else r.get("error")
        lines.append(f"[{mark}] {r['tool']}: {str(detail)[:300]}")
    review = res.get("review") or {}
    if review.get("warnings"):
        lines.append("审查警告: " + "；".join(review["warnings"]))
    res["session_uid"] = record_session(
        conn, agent_uid, goal, "bio", "ok" if res.get("ok") else "fail",
        [{"role": "你", "text": goal},
         {"role": "仿生", "text": "\n".join(lines)}],
        summary="仿生 · " + " → ".join(s["tool"] for s in res.get("plan") or []))
    return res

def api_list_agent_sessions(conn, agent_uid: str, limit: int = 20) -> list:
    return list_agent_sessions(conn, agent_uid, limit)


def api_get_agent_session(conn, session_uid: str):
    return get_agent_session(conn, session_uid)


# ============================================================
# 人格 / 永生（人的延续）
# ============================================================

def api_design_persona(conn, agent_uid: str, traits: list[str],
                       style: Optional[str] = None,
                       taboo: Optional[str] = None,
                       values_summary: Optional[str] = None,
                       voice_note: Optional[str] = None) -> dict:
    """登记/更新人格档案（一人一份，版本化）。"""
    return design_persona_core(conn, agent_uid, traits, style=style,
                               taboo=taboo, values_summary=values_summary,
                               voice_note=voice_note)


def api_get_persona(conn, agent_uid: str):
    return get_persona(conn, agent_uid)


def api_persona_check(conn, agent_uid: str, text: str) -> dict:
    """检查文本是否踩人格禁忌。"""
    return persona_check(conn, agent_uid, text)


def api_eternity_report(conn, agent_uid: str) -> dict:
    """永生报告数据（延续 / 价值 / 永生）。只读。"""
    return build_eternity_report(conn, agent_uid)


def api_eternity_report_text(conn, agent_uid: str) -> str:
    """永生报告的可读文本。只读。"""
    return format_eternity_report(build_eternity_report(conn, agent_uid))


def api_gate_summary(conn, agent_uid: str) -> dict:
    """代理 / 对外发布 等动作的等级闸门状态。"""
    return gate_summary(conn, agent_uid)


# ============================================================
# 硬编码能力层（知识 / 场景 / 模板）
# ============================================================

def api_knowledge_search(query: str, limit: int = 5,
                         tag: Optional[str] = None) -> list:
    return knowledge_search(query, limit=limit, tag=tag)


def api_knowledge_scenes(text: str) -> list:
    return knowledge_scenes(text)


def api_knowledge_list(kind: Optional[str] = None) -> list:
    return knowledge_list(kind)


def api_knowledge_grow(conn, agent_uid: str, uid: str, tags: list[str],
                       text: str) -> dict:
    """自我成长：把一条稳定规则沉淀进语料（写审计）。"""
    entry = knowledge_append(uid, tags, text)
    log(conn, agent_uid, agent_uid, "create", "knowledge", entry["uid"],
        detail={"tags": entry["tags"], "text": entry["text"][:80],
                "path": entry["path"]})
    conn.commit()
    return entry


# ============================================================
# 自我成长（度量 / 定义 / 能力演进）
# ============================================================

def api_growth_metrics(conn, agent_uid: str) -> dict:
    return growth_metrics(conn, agent_uid)


def api_growth_manifest(conn, agent_uid: str) -> dict:
    return growth_manifest(conn, agent_uid)


def api_growth_propose(conn, agent_uid: str) -> dict:
    return growth_propose(conn, agent_uid)


def api_growth_apply(conn, agent_uid: str, proposal: dict) -> dict:
    return growth_apply(conn, agent_uid, proposal)


# ============================================================
# 能力包（打包 / 检查 / 安装 / 叠加）
# ============================================================

def api_agent_pack(conn, agent_uid: str, out_path: str,
                   with_persona: bool = False,
                   name: Optional[str] = None) -> str:
    """打包成可叠加的能力包，返回文件路径。"""
    return str(pack_create(conn, agent_uid, out_path,
                           include_persona=with_persona, name=name))


def api_agent_pack_inspect(path: str) -> dict:
    return pack_inspect(path)


def api_agent_pack_install(conn, target_uid: str, path: str,
                           with_persona: bool = False) -> dict:
    return pack_install(conn, target_uid, path, with_persona=with_persona)


def api_agent_pack_list(conn, agent_uid: Optional[str] = None) -> list:
    return pack_list(conn, agent_uid)


def api_agent_pack_remove(conn, pack_uid: str) -> dict:
    return pack_remove(conn, pack_uid)


def api_agent_pack_mark(conn, package_id: str,
                        tags: Optional[list[str]] = None,
                        note: Optional[str] = None,
                        state: Optional[str] = None,
                        version: Optional[int] = None) -> dict:
    return pack_mark(conn, package_id, tags=tags, note=note,
                     state=state, version=version)


def api_agent_pack_registry(conn, query: Optional[str] = None,
                            tag: Optional[str] = None,
                            state: Optional[str] = None) -> list:
    return pack_registry(conn, query=query, tag=tag, state=state)


def _proxy_query(question: str) -> str:
    """把问句压成检索关键词：去客套、去疑问词。"""
    import re
    q = (question or "").strip()
    for word in ("请问", "我想知道", "你知道", "帮我", "能不能", "可以"):
        q = q.replace(word, "")
    q = re.sub(r"(在哪里|在哪儿|在哪|是什么|是谁|怎么样|怎么|为什么|吗|呢|[？?。，,])",
               "", q)
    return q.strip() or (question or "").strip()


def api_proxy_reply(conn, agent_uid: str, requester_id: str,
                    question: str) -> dict:
    """E 等级代答：按记忆检索结果替本人回答；闸门不通过直接拒绝。"""
    gate = gate_evaluate(conn, agent_uid, "proxy")
    if not gate["allowed"]:
        raise PermissionDenied(gate["reason"] or "代理资格不足")

    from context import build_injection
    injection = build_injection(conn, agent_uid, _proxy_query(question),
                                max_items=5, char_budget=900)
    hits = [conn.execute("SELECT * FROM memory_item WHERE memory_uid=?",
                         (it["memory_uid"],)).fetchone()
            for it in injection["items"]]
    hits = [h for h in hits if h is not None]
    person = get_person(conn, agent_uid)
    persona = get_persona(conn, agent_uid)
    name = person["display_name"] if person else agent_uid
    style = (persona or {}).get("style") or ""

    lines = [f"我替{name}回答（{gate['level']} 代理，授权范围内）："]
    dialogue = recent_messages(conn, agent_uid, 2, 1000)
    if dialogue:
        lines += ["", "近期对话：", dialogue]
    if hits:
        for m in hits:
            summary = (m["content_summary"] or "").strip()
            lines.append(f"· {m['title']}（{m['event_time'] or '时间不详'}）"
                         + (f"：{summary[:80]}" if summary else ""))
    else:
        lines.append("· 暂未找到相关记忆记录。")
    if style:
        lines.append(f"（语体参考：{style}）")

    log(conn, agent_uid, requester_id, "read", "agent_proxy", agent_uid,
        detail={"question": question, "hits": len(hits),
                "level": gate["level"]})
    conn.commit()
    return {"answer": "\n".join(lines),
            "memories": [{"memory_uid": m["memory_uid"], "title": m["title"]}
                         for m in hits],
            "gate": gate}


def api_signal_send(conn, agent_uid: str, requester_id: str, signal: str,
                    payload: Optional[dict] = None, to_uid: Optional[str] = None,
                    ttl: int = 300) -> str:
    """投递跨进程信号（self 恒允许，写审计）。"""
    _check(conn, agent_uid, requester_id, "memory", "read")
    from signals import send as _send
    return _send(conn, agent_uid, requester_id, signal,
                 payload=payload, to_uid=to_uid, ttl=ttl, actor=requester_id)


def api_signal_read(conn, agent_uid: str, requester_id: str,
                    consume: bool = False, limit: int = 50) -> list:
    """读取未读信号；consume=True 时读完即标记已读。"""
    _check(conn, agent_uid, requester_id, "memory", "read")
    from signals import read as _read, consume as _consume
    rows = _read(conn, agent_uid, reader_uid=requester_id, limit=limit)
    if consume:
        for row in rows:
            _consume(conn, row["signal_uid"], actor=requester_id)
    return rows


def api_ensure_creative_agent(conn, agent_uid: str) -> str:
    """确保创造子智能体存在，并登记进 agent_instance（老库收敛用）。"""
    return ensure_creative_agent(conn, agent_uid)


def api_list_instances(conn, agent_uid: str):
    """列出该主体的全部实例（identity / creative / value_kernel）。"""
    return conn.execute(
        """SELECT instance_uid, agent_type, parent_instance_uid,
                  version_no, run_level, eternal_status, status
           FROM agent_instance WHERE agent_uid=? ORDER BY id""",
        (agent_uid,),
    ).fetchall()


# ============================================================
# 自查（python api.py）
# ============================================================

if __name__ == "__main__":
    import os
    import tempfile

    from db import init_db, SCHEMA_PATH
    from audit import verify_chain, tail

    db_path = os.path.join(tempfile.gettempdir(), "pmm_api_selfcheck.db")
    for suffix in ("", "-wal", "-shm"):
        f = db_path + suffix
        if os.path.exists(f):
            os.remove(f)

    conn = init_db(db_path)

    print("=" * 64)
    print("api.py 自查")
    print("=" * 64)

    # 前置：家庭 + 张三 + 张小三(儿子)
    fam_uid, fam_id = api_create_family(conn, "张氏家族", "CN-4403")
    print(f"\n① 建家庭: {fam_uid}")
    a_uid, a_iid = api_create_person(conn, "张三", family_node_id=fam_id)
    b_uid, b_iid = api_create_person(conn, "张小三", family_node_id=fam_id)
    print(f"  张三: {a_uid}")
    print(f"  小三: {b_uid}")

    # 建父子关系（self 操作，永远 allow）
    api_add_relation(conn, a_uid, a_uid, b_uid, "son", "儿子")
    print(f"  父子关系已建立")

    # ② 未授权时拒绝
    print("\n② 未授权时 api_list_memories")
    try:
        api_list_memories(conn, a_uid, b_uid)
        print("  ✗ 未拦截")
    except PermissionDenied as e:
        print(f"  ✓ 已拦截: {e}")

    # ③ 加策略后放行
    print("\n③ 张三给直系亲属加 read memory")
    api_add_policy(conn, a_uid, a_uid, "memory", "direct_family", "read")
    mems = api_list_memories(conn, a_uid, b_uid)
    print(f"  ✓ 小三能读张三记忆，当前 {len(mems)} 条")

    # ④ 加记忆（self）
    print("\n④ 张三自己加记忆")
    m1 = api_add_memory(conn, a_uid, a_uid, "1990年全家福",
                        event_time="1990-06-01")
    print(f"  ✓ 记忆已加: {m1}")

    # ⑤ 小三加记忆：未授权 create
    print("\n⑤ 小三给张三加记忆（未授权 create）")
    try:
        api_add_memory(conn, a_uid, b_uid, "我帮爸爸加一条")
        print("  ✗ 未拦截")
    except PermissionDenied as e:
        print(f"  ✓ 已拦截: {e}")

    # ⑥ 加 create 策略需 2 签
    print("\n⑥ 张三给直系亲属加 create memory 需 2 签")
    api_add_policy(conn, a_uid, a_uid, "memory", "direct_family",
                   "create", min_approvals=2)
    try:
        api_add_memory(conn, a_uid, b_uid, "我帮爸爸加一条")
        print("  ✗ 未拦截")
    except ApprovalRequired as e:
        print(f"  ✓ 需审批: {e}")

    # ⑦ 创造力：先加策略
    print("\n⑦ 创造力：未授权时拒绝")
    try:
        api_run_creative_task(conn, a_uid, b_uid, task_type="family_story")
        print("  ✗ 未拦截")
    except PermissionDenied as e:
        print(f"  ✓ 已拦截: {e}")

    api_add_policy(conn, a_uid, a_uid, "creative", "direct_family", "read")
    api_add_policy(conn, a_uid, a_uid, "creative", "direct_family", "create")
    print("  已加 creative read + create 策略")

    # ⑧ 授权后跑创造
    print("\n⑧ 小三给张三跑创造任务")
    r = api_run_creative_task(conn, a_uid, b_uid, task_type="family_story",
                              auto_publish=True)
    print(f"  task_status    = {r['task_status']}")
    print(f"  publish_status = {r['publish_status']}")
    for ct, res in r["results"].items():
        print(f"    {'✓' if res.ok else '✗'} {ct:<10} {res.reason}")

    # ⑨ 发布 / 撤销
    print("\n⑨ 张三自己撤销已发布输出")
    api_revoke_output(conn, a_uid, a_uid, r["output_uid"], reason="自查")
    o = api_get_output(conn, a_uid, a_uid, r["output_uid"])
    print(f"  publish_status = {o['publish_status']}")

    # ⑩ 系统级：切等级
    print("\n⑩ 切等级")
    api_set_level(conn, a_uid, run_level="L3", eternal_status="E1")
    p = api_get_person(conn, a_uid, a_uid)
    print(f"  id_status = {p['id_status']}")

    # ⑪ 迁移链路（载体 / 副本 / 迁移 / 回滚 / 封存）
    print("\n⑪ 迁移链路")
    c1, c1_id = api_register_carrier(conn, "local", "D:/pmm-store", "high")
    c2, c2_id = api_register_carrier(conn, "cloud", "oss://pmm-backup", "high")
    print(f"  载体: {c1}(id={c1_id}) / {c2}(id={c2_id})")

    r1 = api_create_replica(conn, a_uid, c1_id)
    ok1 = api_verify_replica(conn, r1)
    print(f"  副本 {r1} 校验: {ok1}（期望 True）")

    res = api_migrate(conn, a_uid, c2_id)
    print(f"  无副本迁移: {res['status']}（{res.get('detail')}）")

    r2 = api_create_replica(conn, a_uid, c2_id)
    api_verify_replica(conn, r2)
    res = api_migrate(conn, a_uid, c2_id)
    print(f"  迁移: {res['status']}  "
          f"{res.get('from_carrier_id')} → {res.get('to_carrier_id')}  "
          f"连续性={bool((res.get('continuity') or {}).get('all_pass'))}")

    back = api_rollback_migration(conn, res["migration_uid"], reason="自查")
    print(f"  回滚: carrier_id 回到 {back}")

    api_seal_agent(conn, a_uid, reason="自查")
    try:
        api_migrate(conn, a_uid, c2_id)
        print("  ✗ 封存后未拦截")
    except ValueError as e:
        print(f"  ✓ 封存后拦截: {e}")
    api_unseal_agent(conn, a_uid)
    print(f"  生命周期事件: {len(api_list_lifecycle(conn, a_uid))} 条")

    # ⑫ E3：授权文件 + 死亡标记
    print("\n⑫ E3 授权文件 / 死亡标记")
    work = tempfile.mkdtemp(prefix="pmm_api_will_")
    will_path = os.path.join(work, "will.txt")
    with open(will_path, "w", encoding="utf-8") as f:
        f.write("本人遗嘱：记忆与作品交由长女继承。\n")

    doc = api_add_authorization(conn, a_uid, "will", file_path=will_path,
                                signed_by="张三", effective_at="2026-01-01")
    ver = api_verify_authorization(conn, doc)
    print(f"  授权文件 {doc}: verify={ver['ok']}（期望 True）")
    api_revoke_authorization(conn, doc, reason="自查")
    print(f"  撤销后状态: "
          f"{api_list_authorizations(conn, a_uid)[0]['status']}")

    life = api_mark_death(conn, a_uid, "2026-11-25", reason="自查")
    p = api_get_person(conn, a_uid, a_uid)
    print(f"  死亡标记: id_status={p['id_status']}  lifecycle={life}")
    api_mark_alive(conn, a_uid, reason="自查")
    p = api_get_person(conn, a_uid, a_uid)
    print(f"  撤销死亡: id_status={p['id_status']}")

    os.remove(will_path)
    os.rmdir(work)

    # ⑬ 审计链
    print("\n⑬ 审计链校验")
    print(f"  {verify_chain(conn)}")
    n = conn.execute("SELECT COUNT(*) AS c FROM audit_log").fetchone()["c"]
    print(f"  审计条数: {n}")

    # ⑭ 审计尾部
    print("\n⑭ 审计尾部 5 条")
    for r in tail(conn, 5):
        print(f"  {r['action_type']:<8} {str(r['target_type'] or '-'):<18} "
              f"{r['result']:<8}")

    conn.close()
    print("\n" + "=" * 64)
    print("✓ api.py 自查完成")
    print("=" * 64)