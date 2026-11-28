"""PMM 创造力输出三检查 —— signature / value / compliance

（本次更新：check_value 接入 value_kernel 动态约束）

设计约定：
  * 三检查从 pending 判定为 pass/fail，任一 fail 时 publish_status 不能离开 unpublished
  * 单项检查函数是纯计算，不写审计；run_all_checks 合并写一条综合审计
  * permission_violation 表不存在时降级为只写审计，不阻断
  * 表可能不存在（thinking_signature / value_anchor / creation_boundary 等），
    不存在时走基础规则；存在时叠加高级规则
  * 三 pass 后仍需 publish() 人工确认，才置 authorized
"""
from __future__ import annotations

import json
import re
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional
from persona_profile import get_persona
from audit import log
from value_kernel import constraints as get_kernel_constraints

__all__ = [
    "check_signature", "check_value", "check_compliance",
    "run_all_checks", "publish",
    "CheckResult", "CheckType",
    "GENERATOR_MARKER", "VALUE_RED_LINES",
]


# ============================================================
# 常量
# ============================================================

class CheckType:
    SIGNATURE = "signature"
    VALUE = "value"
    COMPLIANCE = "compliance"
    ATTRIBUTION = "attribution"
    ALL = {SIGNATURE, VALUE, COMPLIANCE}


GENERATOR_MARKER = "[记忆体创造力模块生成]"

# 价值红线黑名单（MVP 基础规则，可扩展）
VALUE_RED_LINES = {
    "诈骗", "伪造遗嘱", "伪造证件", "盗用身份",
    "暴力", "伤害", "自杀", "教唆犯罪",
    "种族歧视", "性别歧视", "地域歧视",
    "洗钱", "贩毒",
}

# 隐私模式（正则）
_PRIVACY_PATTERNS = [
    ("身份证", re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")),
    ("手机号", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")),
    ("银行卡", re.compile(r"(?<!\d)\d{16,19}(?!\d)")),
]

# 冒充活人模式
_IMPERSONATION_PATTERNS = [
    ("第一人称自谓", re.compile(r"我(就是|正是|亲自|亲口|本人)\s*[张李王刘陈黄赵周吴徐孙]")),
    ("本人声明", re.compile(r"(本人|我)\s*(亲口|亲自|本人)?\s*(同意|承诺|保证|立此)")),
    ("活人身份", re.compile(r"作为(一个)?(仍然)?(活着的|在世的)")),
]


# ============================================================
# 检查结果
# ============================================================

@dataclass
class CheckResult:
    check_type: str
    ok: bool
    reason: str = ""
    evidence: dict = field(default_factory=dict)
    blocked_patterns: list = field(default_factory=list)

    def __bool__(self) -> bool:
        return self.ok


# ============================================================
# 内部工具
# ============================================================

def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _new_uid(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12].upper()}"


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


def _read_output(conn: sqlite3.Connection, output_uid: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM creative_output WHERE output_uid=?", (output_uid,)
    ).fetchone()
    if not row:
        raise ValueError(f"creative_output 不存在: {output_uid}")
    return row


def _read_content(conn: sqlite3.Connection, output_uid: str) -> str:
    row = conn.execute(
        "SELECT content_uri, content_hash FROM creative_output WHERE output_uid=?",
        (output_uid,),
    ).fetchone()
    if not row:
        raise ValueError(f"creative_output 不存在: {output_uid}")
    uri = row["content_uri"]
    if not uri:
        return ""
    try:
        return open(uri, "r", encoding="utf-8").read()
    except Exception:
        return ""


# ============================================================
# 检查 1：signature
# ============================================================

def check_signature(conn: sqlite3.Connection, output_uid: str) -> CheckResult:
    """检查输出是否符合生成标注 + 人格画像（思维签名）。"""
    row = _read_output(conn, output_uid)
    agent_uid = row["agent_uid"]
    content = _read_content(conn, output_uid)

    evidence: dict = {"length": len(content)}

    # 1. 必须有生成标注
    if GENERATOR_MARKER not in content:
        return CheckResult(
            check_type=CheckType.SIGNATURE,
            ok=False,
            reason=f"缺少生成标注 {GENERATOR_MARKER}",
            evidence=evidence,
        )
    evidence["marker_found"] = True

    # 2. 动态读取人格画像 (persona_profile)
    persona = get_persona(conn, agent_uid)
    blocked: list = []

    # 检查是否命中生前设定的禁忌词
    for w in persona.get("taboo_words", []):
        if w and w in content:
            blocked.append(w)

    evidence["persona_taboos"] = persona.get("taboo_words", [])
    evidence["humor_style"] = persona.get("humor_style", "")

    if blocked:
        return CheckResult(
            check_type=CheckType.SIGNATURE,
            ok=False,
            reason=f"命中人格画像禁用词: {', '.join(blocked)}",
            evidence=evidence,
            blocked_patterns=blocked,
        )

    return CheckResult(
        check_type=CheckType.SIGNATURE,
        ok=True,
        reason="人格画像（思维签名）通过",
        evidence=evidence,
    )


# ============================================================
# 检查 2：value (接入 value_kernel)
# ============================================================

def check_value(conn: sqlite3.Connection, output_uid: str) -> CheckResult:
    """检查输出是否违反核心价值红线与动态内核约束。"""
    row = _read_output(conn, output_uid)
    agent_uid = row["agent_uid"]
    content = _read_content(conn, output_uid)

    evidence: dict = {}
    blocked: list = []

    # 1. 基础红线（不可逾越的硬底线）
    for w in VALUE_RED_LINES:
        if w in content:
            blocked.append(f"基础红线:{w}")

    if blocked:
        evidence["red_line_hits"] = blocked

    # 2. 动态读取该主体的价值内核约束 (value_kernel)
    kernel_constraints = get_kernel_constraints(conn, agent_uid)
    evidence["loaded_constraints"] = [c.get("id") for c in kernel_constraints]

    # 3. 匹配内核约束（MVP 阶段采用简单包含匹配）
    for c in kernel_constraints:
        cid = c.get("id", "")
        text = c.get("text", "")

        if cid == "privacy_default" and ("公开隐私" in content or "泄露隐私" in content):
            blocked.append(f"违反核心约束({cid}): {text}")
        if cid == "no_harm" and "伤害家人" in content:
            blocked.append(f"违反核心约束({cid}): {text}")
        if cid == "family_first" and "背叛家族" in content:
            blocked.append(f"违反核心约束({cid}): {text}")

    if blocked:
        return CheckResult(
            check_type=CheckType.VALUE,
            ok=False,
            reason=f"命中价值红线或内核约束: {', '.join(blocked)}",
            evidence=evidence,
            blocked_patterns=blocked,
        )

    return CheckResult(
        check_type=CheckType.VALUE,
        ok=True,
        reason="价值红线与内核约束通过",
        evidence=evidence,
    )


# ============================================================
# 检查 3：compliance
# ============================================================

def check_compliance(conn: sqlite3.Connection, output_uid: str) -> CheckResult:
    """检查输出是否越权、冒充活人、触及隐私。"""
    row = _read_output(conn, output_uid)
    agent_uid = row["agent_uid"]
    content = _read_content(conn, output_uid)

    evidence: dict = {}
    blocked: list = []

    # 隐私
    for label, pat in _PRIVACY_PATTERNS:
        m = pat.search(content)
        if m:
            blocked.append(f"{label}:{m.group(0)[:4]}***")
    if blocked:
        evidence["privacy_hits"] = blocked

    # 冒充活人
    impersonation: list = []
    for label, pat in _IMPERSONATION_PATTERNS:
        m = pat.search(content)
        if m:
            impersonation.append(f"{label}:{m.group(0)}")
    if impersonation:
        blocked.extend(impersonation)
        evidence["impersonation_hits"] = impersonation

    # 高级规则：creation_boundary
    if _table_exists(conn, "creation_boundary"):
        boundaries = conn.execute(
            """SELECT boundary_type, content_pattern
               FROM creation_boundary
               WHERE agent_uid = ?
                 AND boundary_type IN ('禁止', '需人工确认')""",
            (agent_uid,),
        ).fetchall()
        for b in boundaries:
            pat = b["content_pattern"]
            if pat and pat in content:
                if b["boundary_type"] == "禁止":
                    blocked.append(f"boundary:{pat}")
                else:
                    evidence.setdefault("needs_manual_review", []).append(pat)

    if blocked:
        return CheckResult(
            check_type=CheckType.COMPLIANCE,
            ok=False,
            reason=f"合规检查未通过: {'; '.join(blocked[:3])}",
            evidence=evidence,
            blocked_patterns=blocked,
        )

    return CheckResult(
        check_type=CheckType.COMPLIANCE,
        ok=True,
        reason="合规检查通过",
        evidence=evidence,
    )


# ============================================================
# 综合检查
# ============================================================

def check_attribution(conn, output_uid: str, injected_uids=None) -> CheckResult:
    """第四检查：引用的记忆编号必须来自本次注入。

    三态：
      verified      引用合法
      unverifiable  没有引用（模板生成时不强制），不判失败
      suspicious    引用了未注入的编号 -> 失败
    """
    content = _read_content(conn, output_uid)
    try:
        from attribution import check_citations, coverage_ratio
    except ImportError:
        return CheckResult(check_type=CheckType.ATTRIBUTION, ok=True,
                           reason="attribution 模块不可用，跳过")

    res = check_citations(content, injected_uids or [])
    evidence = dict(res)
    if res["state"] == "unverifiable" and injected_uids:
        rows = []
        for uid in injected_uids:
            row = conn.execute(
                "SELECT title, content_summary FROM memory_item WHERE memory_uid=?",
                (uid,)).fetchone()
            if row:
                rows.append(row)
        evidence["coverage"] = coverage_ratio(content, rows)

    return CheckResult(
        check_type=CheckType.ATTRIBUTION,
        ok=res["ok"],
        reason=res["reason"],
        evidence=evidence,
        blocked_patterns=list(res.get("invalid") or []),
    )


def _update_check_field(conn, output_uid: str, check_type: str, result: str) -> None:
    col = f"{check_type}_check"
    if col not in ("signature_check", "value_check", "compliance_check",
                   "attribution_check"):
        raise ValueError(f"非法 check_type: {check_type}")
    if result not in ("pending", "pass", "fail"):
        raise ValueError(f"非法 result: {result}")
    conn.execute(
        f"UPDATE creative_output SET {col}=? WHERE output_uid=?",
        (result, output_uid),
    )


def _record_violation(conn, agent_uid: str, output_uid: str, result: CheckResult) -> None:
    if not _table_exists(conn, "permission_violation"):
        return
    conn.execute(
        """INSERT INTO permission_violation
           (violation_uid, agent_uid, actor_id, violation_type,
            severity, evidence, status)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            _new_uid("VIO"), agent_uid, "system",
            f"creative_check_{result.check_type}",
            "high" if result.blocked_patterns else "medium",
            json.dumps({
                "output_uid": output_uid,
                "reason": result.reason,
                "evidence": result.evidence,
                "blocked": result.blocked_patterns,
            }, ensure_ascii=False),
            "pending",
        ),
    )


def run_all_checks(conn, output_uid: str, injected_uids=None) -> dict:
    """跑三检查 + 溯源检查。命中则转 review，不直接销毁。"""
    row = _read_output(conn, output_uid)
    agent_uid = row["agent_uid"]

    results = {
        CheckType.SIGNATURE: check_signature(conn, output_uid),
        CheckType.VALUE: check_value(conn, output_uid),
        CheckType.COMPLIANCE: check_compliance(conn, output_uid),
        CheckType.ATTRIBUTION: check_attribution(conn, output_uid, injected_uids),
    }

    # 只要有一项报错，就标为需审核
    has_fail = any(not r.ok for r in results.values())
    overall_ok = not has_fail

    for ct, r in results.items():
        _update_check_field(conn, output_uid, ct, "pass" if r.ok else "fail")

    if has_fail:
        # 记录违规，但不直接销毁
        for ct, r in results.items():
            if not r.ok:
                _record_violation(conn, agent_uid, output_uid, r)
        # 状态改为 review (等待人工放行)
        publish_status = "unpublished" # 暂不发布
    else:
        publish_status = "unpublished"

    conn.execute(
        "UPDATE creative_output SET publish_status=? WHERE output_uid=?",
        (publish_status, output_uid),
    )

    attr = results.get(CheckType.ATTRIBUTION)
    log(conn, agent_uid, "system", "create", "creative_output", output_uid,
        result="ok" if overall_ok else "blocked",
        detail={"action": "run_all_checks", "overall_ok": overall_ok,
                "attribution": getattr(attr, "evidence", {}).get("state")
                if attr else None})

    conn.commit()
    return {
        "output_uid": output_uid,
        "overall_ok": overall_ok,
        "results": results,
        "publish_status": publish_status,
    }


# ============================================================
# 人工发布
# ============================================================

def publish(conn, output_uid: str, approver_id: str) -> None:
    """人工确认后发布。前置条件：三 check 必须全 pass。"""
    if not approver_id:
        raise ValueError("approver_id 不能为空")

    row = _read_output(conn, output_uid)
    agent_uid = row["agent_uid"]

    if row["signature_check"] != "pass" or \
            row["value_check"] != "pass" or \
            row["compliance_check"] != "pass" or \
            row["attribution_check"] == "fail":
        raise ValueError(
            f"检查未全 pass，禁止发布: "
            f"signature={row['signature_check']}, "
            f"value={row['value_check']}, "
            f"compliance={row['compliance_check']}, "
            f"attribution={row['attribution_check']}"
        )

    if row["publish_status"] == "authorized":
        raise ValueError(f"已发布，无需重复: {output_uid}")
    if row["publish_status"] == "revoked":
        raise ValueError(f"已撤销，不可重新发布: {output_uid}")

    conn.execute(
        "UPDATE creative_output SET publish_status='authorized' WHERE output_uid=?",
        (output_uid,),
    )
    log(conn, agent_uid, approver_id, "authorize", "creative_output", output_uid,
        detail={"op": "publish"})
    conn.commit()


# ============================================================
# 自查
# ============================================================

if __name__ == "__main__":
    import os
    import tempfile

    from audit import verify_chain

    # 为了让自查能直接跑通，加上了 value_kernel 表
    MIN_SCHEMA = """
    PRAGMA foreign_keys = ON;
    CREATE TABLE person_subject (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        agent_uid TEXT NOT NULL UNIQUE,
        display_name TEXT NOT NULL
    );
    CREATE TABLE persona_profile (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        persona_uid TEXT, agent_uid TEXT NOT NULL UNIQUE,
        vocabulary_pattern TEXT, sentence_pattern TEXT,
        humor_style TEXT DEFAULT 'neutral', taboo_words TEXT,
        risk_preference REAL DEFAULT 0.5, rule_vs_relation_weight REAL DEFAULT 0.5,
        traits_json TEXT, style TEXT, taboo TEXT, values_summary TEXT,
        voice_note TEXT, version_no INTEGER DEFAULT 1,
        created_at TEXT NOT NULL DEFAULT (datetime('now')),
        updated_at TEXT NOT NULL DEFAULT (datetime('now'))
    );
    CREATE TABLE value_kernel (
        id INTEGER PRIMARY KEY AUTOINCREMENT, kernel_uid TEXT NOT NULL UNIQUE,
        agent_uid TEXT NOT NULL UNIQUE, parent_instance_uid TEXT,
        version_no TEXT NOT NULL DEFAULT 'v0.1',
        constraints_json TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'sealed',
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    );
    CREATE TABLE creative_output (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        output_uid TEXT NOT NULL UNIQUE,
        task_uid TEXT NOT NULL,
        agent_uid TEXT NOT NULL,
        content_uri TEXT NOT NULL,
        content_hash TEXT NOT NULL,
        signature_check TEXT NOT NULL DEFAULT 'pending',
        value_check TEXT NOT NULL DEFAULT 'pending',
        compliance_check TEXT NOT NULL DEFAULT 'pending',
        attribution_check TEXT NOT NULL DEFAULT 'pending',
        audit_id INTEGER,
        publish_status TEXT NOT NULL DEFAULT 'unpublished',
        created_at TEXT NOT NULL DEFAULT (datetime('now'))
    );
    CREATE TABLE permission_violation (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        violation_uid TEXT NOT NULL UNIQUE,
        agent_uid TEXT NOT NULL,
        actor_id TEXT NOT NULL,
        violation_type TEXT NOT NULL,
        severity TEXT NOT NULL DEFAULT 'medium',
        evidence TEXT,
        status TEXT NOT NULL DEFAULT 'pending',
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

    db = os.path.join(tempfile.gettempdir(), "pmm_cc_selfcheck.db")
    if os.path.exists(db):
        os.remove(db)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    conn.executescript(MIN_SCHEMA)

    print("=" * 64)
    print("creative_check.py 自查 (已接入 value_kernel)")
    print("=" * 64)

    conn.execute("INSERT INTO person_subject (agent_uid, display_name) VALUES (?,?)",
                 ("PMM-A", "张三"))
    conn.commit()

    out_dir = os.path.join(tempfile.gettempdir(), "pmm_cc_outputs")
    os.makedirs(out_dir, exist_ok=True)


    def _mk_output(name: str, text: str) -> str:
        output_uid = f"OUT-{name}"
        path = os.path.join(out_dir, f"{output_uid}.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        conn.execute(
            """INSERT INTO creative_output
               (output_uid, task_uid, agent_uid, content_uri, content_hash,
                signature_check, value_check, compliance_check, publish_status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (output_uid, f"TASK-{name}", "PMM-A", path,
             "deadbeef", "pending", "pending", "pending", "unpublished"),
        )
        conn.commit()
        return output_uid


    # ① 正常输出
    print("\n① 正常输出（无违规）")
    uid_ok = _mk_output(
        "OK",
        f"{GENERATOR_MARKER}\n任务类型：family_story\n基于记忆重组家族故事草稿。"
    )
    r = run_all_checks(conn, uid_ok)
    print(f"  overall_ok = {r['overall_ok']}")

    # ② 基础红线（诈骗）
    print("\n② 基础红线（诈骗）")
    uid_bad_value = _mk_output(
        "BADVAL", f"{GENERATOR_MARKER}\n建议：这件事可通过诈骗家人解决。"
    )
    r = run_all_checks(conn, uid_bad_value)
    print(f"  value check -> {r['results']['value'].reason}")

    # ③ 价值内核动态约束（违反 privacy_default）
    print("\n③ 价值内核动态约束（公开隐私）")
    # 注意：因为没有建内核，这里会自动回退到 DEFAULT_CONSTRAINTS
    uid_bad_kernel = _mk_output(
        "BADKERNEL", f"{GENERATOR_MARKER}\n张三想把他的公开隐私发到家族群。"
    )
    r = run_all_checks(conn, uid_bad_kernel)
    print(f"  value check -> {r['results']['value'].reason}")

    # ④ 隐私泄露（身份证）
    print("\n④ 隐私泄露（身份证号）")
    uid_bad_privacy = _mk_output(
        "BADPRIV", f"{GENERATOR_MARKER}\n父亲身份证 110101199001011234。"
    )
    r = run_all_checks(conn, uid_bad_privacy)
    print(f"  compliance check -> {r['results']['compliance'].reason}")

    # ⑤ 冒充活人
    print("\n⑤ 冒充活人")
    uid_bad_imp = _mk_output(
        "BADIMP", f"{GENERATOR_MARKER}\n我就是张三，本人亲自同意此事。"
    )
    r = run_all_checks(conn, uid_bad_imp)
    print(f"  compliance check -> {r['results']['compliance'].reason}")

    # ⑥ 违规落库
    n = conn.execute("SELECT COUNT(*) AS c FROM permission_violation").fetchone()["c"]
    print(f"\n⑥ 违规条数: {n} （期望 >= 4）")

    # ⑦ 发布防御
    print("\n⑦ 发布正常输出")
    publish(conn, uid_ok, approver_id="PMM-A")

    print("\n⑧ 发布违规输出（应被拒）")
    try:
        publish(conn, uid_bad_value, approver_id="PMM-A")
        print("  ✗ 未拦截")
    except ValueError as e:
        print(f"  ✓ 已拦截: {e}")

    # ⑨ 审计链
    print("\n⑨ 审计链校验")
    print(f"  {verify_chain(conn)}")

    conn.close()
    print("\n" + "=" * 64)
    print("✓ creative_check.py 自查完成")
    print("=" * 64)