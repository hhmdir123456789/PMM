"""PMM 贡献积分账本 —— 分域记账 / 延迟入账 / 不可交易

核心公式：
  points = task_value × match_score × confidence
         × compliance_coef × persistence_factor

核心约束：
  * 一条 ledger 只能被确认一次，pending → confirmed / rejected 是单向的
  * 不能自评：confirmer_id 不能等于 agent_uid
  * 分域记账：family / social / world 分开，互不混算
  * 不可交易：没有 transfer / trade 接口，积分只能积累
  * 确认时立即写入 level_status.contribution_total_*
  * rolled_back 是终态，可重新 record 新条目但不能复活旧条目
  * 所有写操作走 audit.log，链式留痕

用法：
  from contribution import record_contribution, confirm_contribution, get_summary

  e = record_contribution(conn, agent_uid, "family", "family_story",
                          task_value=10, match_score=0.9, confidence=0.9,
                          persistence_factor=0.8, beneficiary_id="PMM-B")
  confirm_contribution(conn, e, confirmer_id="PMM-B", note="故事被采用")
  s = get_summary(conn, agent_uid)   # {'family': 6.48, 'social': 0, 'world': 0}
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Optional

from audit import log

__all__ = [
    "record_contribution", "confirm_contribution", "reject_contribution",
    "rollback_contribution",
    "list_contributions", "get_entry", "get_summary",
    "recompute_level_status",
    "VALID_DOMAINS", "VALID_STATUS",
]


# ============================================================
# 常量
# ============================================================

VALID_DOMAINS = {"family", "social", "world"}
VALID_STATUS = {"pending", "confirmed", "rejected", "rolled_back"}


# ============================================================
# 内部工具
# ============================================================

def _new_uid(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12].upper()}"


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _json_str(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True)


def _compute_points(task_value: float, match_score: float,
                    confidence: float, compliance_coef: float,
                    persistence_factor: float) -> float:
    """points = task_value × 四个 0-1 系数，四舍五入到 2 位小数。"""
    p = task_value * match_score * confidence * compliance_coef * persistence_factor
    return round(p, 2)


def _require_entry(conn: sqlite3.Connection, entry_uid: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM contribution_ledger WHERE entry_uid=?", (entry_uid,)
    ).fetchone()
    if not row:
        raise ValueError(f"贡献条目不存在: {entry_uid}")
    return row


# ============================================================
# 记录贡献
# ============================================================

def record_contribution(conn: sqlite3.Connection, agent_uid: str,
                        domain: str, contribution_type: str,
                        task_value: float = 10.0,
                        match_score: float = 1.0,
                        confidence: float = 1.0,
                        compliance_coef: float = 1.0,
                        persistence_factor: float = 1.0,
                        beneficiary_id: Optional[str] = None,
                        evidence: Optional[dict] = None,
                        actor: str = "system") -> str:
    """记录一笔贡献，初始状态 pending。返回 entry_uid。

    参数：
      agent_uid           谁的贡献
      domain              family / social / world
      contribution_type   家族史 / 教育 / 创作 / 决策参考 ...
      task_value          任务基准值（>= 0）
      match_score         场景匹配度 [0,1]
      confidence          置信度 [0,1]
      compliance_coef     合规系数 [0,1]
      persistence_factor  影响持久度 [0,1]
      beneficiary_id      受益人（用于后续确认，不可等于 agent_uid）
      evidence            任意 JSON 证据
    """
    if not agent_uid:
        raise ValueError("agent_uid 不能为空")
    if domain not in VALID_DOMAINS:
        raise ValueError(f"非法 domain: {domain}")
    if not contribution_type:
        raise ValueError("contribution_type 不能为空")
    if task_value < 0:
        raise ValueError(f"task_value 不能为负: {task_value}")

    for name, val in (("match_score", match_score),
                      ("confidence", confidence),
                      ("compliance_coef", compliance_coef),
                      ("persistence_factor", persistence_factor)):
        if not (0.0 <= val <= 1.0):
            raise ValueError(f"{name} 必须在 [0,1]: {val}")

    if beneficiary_id and beneficiary_id == agent_uid:
        raise ValueError("beneficiary_id 不能等于 agent_uid（不能自评）")

    if not conn.execute(
        "SELECT 1 FROM person_subject WHERE agent_uid=?", (agent_uid,)
    ).fetchone():
        raise ValueError(f"主体不存在: {agent_uid}")

    entry_uid = _new_uid("CB")
    points = _compute_points(task_value, match_score, confidence,
                             compliance_coef, persistence_factor)

    conn.execute(
        """INSERT INTO contribution_ledger
           (entry_uid, agent_uid, domain, contribution_type,
            task_value, match_score, confidence, compliance_coef,
            persistence_factor, points, status, beneficiary_id,
            evidence_json)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (entry_uid, agent_uid, domain, contribution_type,
         task_value, match_score, confidence, compliance_coef,
         persistence_factor, points, "pending", beneficiary_id,
         _json_str(evidence or {})),
    )
    log(conn, agent_uid, actor, "create", "contribution_ledger", entry_uid,
        detail={"domain": domain, "contribution_type": contribution_type,
                "task_value": task_value, "points": points,
                "beneficiary_id": beneficiary_id})
    conn.commit()
    return entry_uid


# ============================================================
# 确认 / 拒绝 / 回滚
# ============================================================

def _write_confirmation(conn: sqlite3.Connection, entry_uid: str,
                        confirmer_id: str, ctype: str,
                        result: str, note: str) -> None:
    conn.execute(
        """INSERT INTO contribution_confirmation
           (confirm_uid, entry_uid, confirmer_id, confirmation_type,
            result, note)
           VALUES (?,?,?,?,?,?)""",
        (_new_uid("CF"), entry_uid, confirmer_id, ctype, result, note),
    )


def confirm_contribution(conn: sqlite3.Connection, entry_uid: str,
                         confirmer_id: str, note: str = "") -> float:
    """受益人确认。pending → confirmed，同时把 points 累加进 level_status。

    返回本次入账的 points。
    约束：
      * 不能自己确认自己（confirmer_id ≠ agent_uid）
      * 只能确认 pending 状态的条目
    """
    if not confirmer_id:
        raise ValueError("confirmer_id 不能为空")

    row = _require_entry(conn, entry_uid)
    if row["status"] != "pending":
        raise ValueError(f"非 pending 状态，不可确认: {row['status']}")
    if confirmer_id == row["agent_uid"]:
        raise ValueError("不能自评：confirmer_id 不能等于 agent_uid")

    points = float(row["points"])
    now = _now_iso()

    conn.execute(
        """UPDATE contribution_ledger
           SET status='confirmed', confirmed_at=?
           WHERE entry_uid=?""",
        (now, entry_uid),
    )
    _write_confirmation(conn, entry_uid, confirmer_id,
                        "beneficiary", "pass", note)

    # 立即累加到 level_status 对应分域
    col = {
        "family": "contribution_total_family",
        "social": "contribution_total_social",
        "world": "contribution_total_world",
    }[row["domain"]]
    conn.execute(
        f"""UPDATE level_status
            SET {col} = COALESCE({col}, 0) + ?
            WHERE agent_uid=?""",
        (points, row["agent_uid"]),
    )

    log(conn, row["agent_uid"], confirmer_id, "authorize",
        "contribution_ledger", entry_uid,
        detail={"op": "confirm", "domain": row["domain"], "points": points})
    conn.commit()
    return points


def reject_contribution(conn: sqlite3.Connection, entry_uid: str,
                        confirmer_id: str, note: str = "") -> None:
    """受益人拒绝。pending → rejected，不入账。"""
    if not confirmer_id:
        raise ValueError("confirmer_id 不能为空")

    row = _require_entry(conn, entry_uid)
    if row["status"] != "pending":
        raise ValueError(f"非 pending 状态，不可拒绝: {row['status']}")
    if confirmer_id == row["agent_uid"]:
        raise ValueError("不能自评：confirmer_id 不能等于 agent_uid")

    conn.execute(
        "UPDATE contribution_ledger SET status='rejected' WHERE entry_uid=?",
        (entry_uid,),
    )
    _write_confirmation(conn, entry_uid, confirmer_id,
                        "beneficiary", "reject", note)
    log(conn, row["agent_uid"], confirmer_id, "rollback",
        "contribution_ledger", entry_uid,
        detail={"op": "reject", "note": note})
    conn.commit()


def rollback_contribution(conn: sqlite3.Connection, entry_uid: str,
                          actor: str, reason: str = "") -> None:
    """回滚已确认的贡献（审计 / 争议处理用）。

    confirmed → rolled_back，从 level_status 扣回 points。
    """
    if not actor:
        raise ValueError("actor 不能为空")

    row = _require_entry(conn, entry_uid)
    if row["status"] != "confirmed":
        raise ValueError(f"仅 confirmed 状态可回滚: {row['status']}")

    points = float(row["points"])
    col = {
        "family": "contribution_total_family",
        "social": "contribution_total_social",
        "world": "contribution_total_world",
    }[row["domain"]]

    conn.execute(
        "UPDATE contribution_ledger SET status='rolled_back' WHERE entry_uid=?",
        (entry_uid,),
    )
    conn.execute(
        f"""UPDATE level_status
            SET {col} = MAX(COALESCE({col}, 0) - ?, 0)
            WHERE agent_uid=?""",
        (points, row["agent_uid"]),
    )
    _write_confirmation(conn, entry_uid, actor, "audit", "reject", reason)
    log(conn, row["agent_uid"], actor, "rollback",
        "contribution_ledger", entry_uid,
        detail={"op": "rollback", "domain": row["domain"],
                "points": points, "reason": reason})
    conn.commit()


# ============================================================
# 查询
# ============================================================

def list_contributions(conn: sqlite3.Connection, agent_uid: str,
                       domain: Optional[str] = None,
                       status: Optional[str] = None,
                       limit: int = 100) -> list:
    if domain is not None and domain not in VALID_DOMAINS:
        raise ValueError(f"非法 domain: {domain}")
    if status is not None and status not in VALID_STATUS:
        raise ValueError(f"非法 status: {status}")

    sql = "SELECT * FROM contribution_ledger WHERE agent_uid=?"
    args: list = [agent_uid]
    if domain:
        sql += " AND domain=?"
        args.append(domain)
    if status:
        sql += " AND status=?"
        args.append(status)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(max(1, min(limit, 500)))
    return conn.execute(sql, args).fetchall()


def get_entry(conn: sqlite3.Connection, entry_uid: str) -> Optional[dict]:
    row = _require_entry(conn, entry_uid)
    return dict(row)


def get_summary(conn: sqlite3.Connection, agent_uid: str) -> dict:
    """从 level_status 读取当前已入账汇总（不重算 ledger）。"""
    row = conn.execute(
        """SELECT contribution_total_family AS family,
                  contribution_total_social AS social,
                  contribution_total_world  AS world
           FROM level_status WHERE agent_uid=?""",
        (agent_uid,),
    ).fetchone()
    if not row:
        return {"family": 0.0, "social": 0.0, "world": 0.0, "total": 0.0}
    f = round(row["family"] or 0, 2)
    s = round(row["social"] or 0, 2)
    w = round(row["world"] or 0, 2)
    return {"family": f, "social": s, "world": w,
            "total": round(f + s + w, 2)}


def recompute_level_status(conn: sqlite3.Connection, agent_uid: str,
                           actor: str = "system") -> dict:
    """从 confirmed ledger 全量重算 level_status 三个字段。

    用于事后校正（比如直接操作 DB 导致不一致时）。
    """
    rows = conn.execute(
        """SELECT domain, SUM(points) AS s
           FROM contribution_ledger
           WHERE agent_uid=? AND status='confirmed'
           GROUP BY domain""",
        (agent_uid,),
    ).fetchall()
    sums = {"family": 0.0, "social": 0.0, "world": 0.0}
    for r in rows:
        sums[r["domain"]] = round(r["s"] or 0, 2)

    conn.execute(
        """UPDATE level_status
           SET contribution_total_family=?,
               contribution_total_social=?,
               contribution_total_world=?
           WHERE agent_uid=?""",
        (sums["family"], sums["social"], sums["world"], agent_uid),
    )
    log(conn, agent_uid, actor, "write", "level_status", agent_uid,
        detail={"op": "recompute", **sums})
    conn.commit()
    return {**sums, "total": round(sum(sums.values()), 2)}


# ============================================================
# 自查（python contribution.py）
# ============================================================

if __name__ == "__main__":
    import os
    import tempfile

    from db import init_db
    from core import create_family, create_person
    from audit import verify_chain

    db = os.path.join(tempfile.gettempdir(), "pmm_ct_selfcheck.db")
    for suffix in ("", "-wal", "-shm"):
        f = db + suffix
        if os.path.exists(f):
            os.remove(f)

    conn = init_db(db)

    print("=" * 64)
    print("contribution.py 自查")
    print("=" * 64)

    fam_uid, fam_id = create_family(conn, "张氏家族", "CN-4403")
    a_uid, _ = create_person(conn, "张三", family_node_id=fam_id)
    b_uid, _ = create_person(conn, "张小三", family_node_id=fam_id)
    print(f"\n① 主体就绪: {a_uid} / {b_uid}")

    # ② 记录 3 笔贡献
    print("\n② record 3 笔贡献")
    e1 = record_contribution(conn, a_uid, "family", "family_story",
                             task_value=10, match_score=0.9,
                             confidence=0.9, persistence_factor=0.8,
                             beneficiary_id=b_uid)
    e2 = record_contribution(conn, a_uid, "social", "education",
                             task_value=20, match_score=0.8,
                             confidence=0.85, persistence_factor=0.7,
                             beneficiary_id=b_uid)
    e3 = record_contribution(conn, a_uid, "family", "photo_narrative",
                             task_value=5, match_score=1.0,
                             confidence=1.0, persistence_factor=1.0,
                             beneficiary_id=b_uid)
    for uid in (e1, e2, e3):
        r = get_entry(conn, uid)
        print(f"  {uid}  {r['domain']:<8}  points={r['points']}")

    # ③ 汇总仍为 0（pending 未入账）
    print("\n③ 未确认时 summary")
    print(f"  {get_summary(conn, a_uid)}")

    # ④ 自评被拒
    print("\n④ 自评被拒")
    try:
        confirm_contribution(conn, e1, confirmer_id=a_uid)
        print("  ✗ 未拦截")
    except ValueError as e:
        print(f"  ✓ {e}")

    # ⑤ 受益人确认 e1
    print("\n⑤ 张小三确认 e1")
    pts = confirm_contribution(conn, e1, confirmer_id=b_uid, note="故事被采用")
    print(f"  入账 {pts} 分")
    print(f"  summary = {get_summary(conn, a_uid)}")

    # ⑥ 重复确认被拒
    print("\n⑥ 重复确认 e1 被拒")
    try:
        confirm_contribution(conn, e1, confirmer_id=b_uid)
        print("  ✗ 未拦截")
    except ValueError as e:
        print(f"  ✓ {e}")

    # ⑦ 拒绝 e2
    print("\n⑦ 拒绝 e2")
    reject_contribution(conn, e2, confirmer_id=b_uid, note="证据不足")
    r = get_entry(conn, e2)
    print(f"  status = {r['status']}")
    print(f"  summary = {get_summary(conn, a_uid)}")

    # ⑧ 确认 e3
    print("\n⑧ 确认 e3")
    confirm_contribution(conn, e3, confirmer_id=b_uid)
    print(f"  summary = {get_summary(conn, a_uid)}")

    # ⑨ 回滚 e1
    print("\n⑨ 回滚 e1")
    rollback_contribution(conn, e1, actor="audit", reason="争议")
    print(f"  summary = {get_summary(conn, a_uid)}")
    print(f"  e1.status = {get_entry(conn, e1)['status']}")

    # ⑩ 拒绝后不可确认
    print("\n⑩ 拒绝后 e2 不可确认")
    try:
        confirm_contribution(conn, e2, confirmer_id=b_uid)
        print("  ✗ 未拦截")
    except ValueError as e:
        print(f"  ✓ {e}")

    # ⑪ recompute
    print("\n⑪ recompute_level_status")
    print(f"  {recompute_level_status(conn, a_uid)}")

    # ⑫ 参数校验
    print("\n⑫ 参数校验")
    for name, fn in [
        ("非法 domain", lambda: record_contribution(conn, a_uid, "bad", "x")),
        ("task_value 负", lambda: record_contribution(conn, a_uid, "family", "x", task_value=-1)),
        ("match_score 越界", lambda: record_contribution(conn, a_uid, "family", "x", match_score=2)),
        ("自评", lambda: record_contribution(conn, a_uid, "family", "x", beneficiary_id=a_uid)),
        ("主体不存在", lambda: record_contribution(conn, "PMM-NONE", "family", "x")),
    ]:
        try:
            fn()
            print(f"  ✗ {name}: 未拦截")
        except ValueError as e:
            print(f"  ✓ {name}: {e}")

    # ⑬ 审计链
    print("\n⑬ 审计链校验")
    print(f"  {verify_chain(conn)}")
    n = conn.execute("SELECT COUNT(*) AS c FROM audit_log").fetchone()["c"]
    print(f"  审计条数: {n}")

    conn.close()
    print("\n" + "=" * 64)
    print("✓ contribution.py 自查完成")
    print("=" * 64)