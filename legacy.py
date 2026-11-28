"""PMM E3 身后事务 —— 授权文件 + 死亡 / 纪念标记

授权文件（authorization_document）：
  * 四类：生前预嘱 pre_death / 遗嘱 will / 伦理审查 ethics_review / 资源协议 resource_agreement
  * effective_at = 生效日；expires_at = 到期日（批处理只看它，空 = 永不到期）
  * 登记时若给了文件路径，就落 file_uri 并算 SHA256 存进 file_hash；
    之后 verify_document 重算哈希，能发现文件被替换
  * 状态机：active → revoked（撤销）/ active → expired（到期批处理）；expired 不可回退

死亡标记（person_subject.id_status）：
  * 合法值：defining / running / sealed / memorial / terminated
  * mark_death：id_status → memorial，写 death_date，并落一条 lifecycle_event('memorial')
  * mark_alive：复核纠错用，回到 running 并清空 death_date（只留审计，不造生命周期事件——
    事件表里没有 revive 类型，硬套 define/unseal 会污染语义）

设计约定：
  * 不 commit 之外的状态由调用方控制；本模块每个写操作自己 commit
  * 所有写操作都写审计链；找不回主体/文件一律抛 ValueError / FileNotFoundError
  * 死亡标记不自动封存、不改等级：那些是上层策略，不该在这里隐式发生

用法：
  from legacy import add_document, verify_document, mark_death
  doc = add_document(conn, agent_uid, "will", file_path="D:/docs/will.pdf",
                     signed_by="张三")
  verify_document(conn, doc)
  mark_death(conn, agent_uid, "2026-11-25")
"""
from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from audit import log
from migration import write_lifecycle

__all__ = [
    "add_document", "list_documents", "revoke_document", "verify_document",
    "find_expired_documents", "expire_documents",
    "mark_death", "mark_alive",
    "VALID_DOC_TYPES",
]

VALID_DOC_TYPES = {"pre_death", "will", "ethics_review", "resource_agreement"}


# ============================================================
# 内部工具
# ============================================================

def _new_uid(prefix: str) -> str:
    import uuid
    return f"{prefix}-{uuid.uuid4().hex[:12].upper()}"


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _require_agent(conn: sqlite3.Connection, agent_uid: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT id_status FROM person_subject WHERE agent_uid=?", (agent_uid,)
    ).fetchone()
    if not row:
        raise ValueError(f"主体不存在: {agent_uid}")
    return row


def _require_document(conn: sqlite3.Connection, doc_uid: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM authorization_document WHERE doc_uid=?", (doc_uid,)
    ).fetchone()
    if not row:
        raise ValueError(f"授权文件不存在: {doc_uid}")
    return row


# ============================================================
# 授权文件
# ============================================================

def add_document(conn: sqlite3.Connection, agent_uid: str, doc_type: str,
                 file_path: Optional[str] = None,
                 signed_by: Optional[str] = None,
                 effective_at: Optional[str] = None,
                 expires_at: Optional[str] = None,
                 actor: str = "self") -> str:
    """登记一份授权文件，返回 doc_uid。

    effective_at = 生效日；expires_at = 到期日（到期批处理只看 expires_at，
    为空表示永不到期）。file_path 存在时：读文件算 SHA256 落库；
    文件不存在直接报错，不登记半条记录。
    """
    if doc_type not in VALID_DOC_TYPES:
        raise ValueError(f"非法 doc_type: {doc_type}（可选 {sorted(VALID_DOC_TYPES)}）")
    _require_agent(conn, agent_uid)

    file_uri: Optional[str] = None
    file_hash: Optional[str] = None
    if file_path is not None:
        p = Path(file_path)
        if not p.exists():
            raise FileNotFoundError(f"授权文件不存在: {file_path}")
        # 存绝对路径：否则之后换个工作目录 verify 就找不到文件了
        file_uri = str(p.resolve())
        file_hash = _sha256_file(p)

    doc_uid = _new_uid("AD")
    conn.execute(
        """INSERT INTO authorization_document
           (doc_uid, agent_uid, doc_type, file_uri, file_hash,
            signed_by, effective_at, expires_at, status)
           VALUES (?,?,?,?,?,?,?,?,'active')""",
        (doc_uid, agent_uid, doc_type, file_uri, file_hash,
         signed_by, effective_at, expires_at),
    )
    log(conn, agent_uid, actor, "authorize", "authorization_document", doc_uid,
        detail={"doc_type": doc_type, "file_uri": file_uri,
                "file_hash": (file_hash or "")[:16],
                "signed_by": signed_by,
                "effective_at": effective_at, "expires_at": expires_at})
    conn.commit()
    return doc_uid


def list_documents(conn: sqlite3.Connection, agent_uid: str,
                   doc_type: Optional[str] = None):
    sql = "SELECT * FROM authorization_document WHERE agent_uid=?"
    args: list = [agent_uid]
    if doc_type:
        if doc_type not in VALID_DOC_TYPES:
            raise ValueError(f"非法 doc_type: {doc_type}")
        sql += " AND doc_type=?"
        args.append(doc_type)
    sql += " ORDER BY id DESC"
    return conn.execute(sql, args).fetchall()


def revoke_document(conn: sqlite3.Connection, doc_uid: str,
                    reason: str = "", actor: str = "self") -> None:
    """撤销授权文件：active → revoked。重复撤销会被拒。"""
    row = _require_document(conn, doc_uid)
    if row["status"] != "active":
        raise ValueError(f"仅 active 可撤销，当前为 {row['status']}")

    conn.execute(
        "UPDATE authorization_document SET status='revoked' WHERE doc_uid=?",
        (doc_uid,),
    )
    log(conn, row["agent_uid"], actor, "write", "authorization_document",
        doc_uid, detail={"op": "revoke", "reason": reason,
                         "doc_type": row["doc_type"]})
    conn.commit()


def verify_document(conn: sqlite3.Connection, doc_uid: str,
                    actor: str = "self") -> dict:
    """重算文件 SHA256 并与登记值比对。

    返回 {"ok": bool, "reason": str|None, "expected": str, "actual": str}
    通过与否都写审计；不改变授权文件状态（撤销是人的决定，不是校验结果）。
    """
    row = _require_document(conn, doc_uid)
    expected = row["file_hash"] or ""
    actual = ""
    reason: Optional[str] = None
    ok = False

    if not row["file_uri"]:
        reason = "登记时未提供文件路径，无法校验"
    elif not Path(row["file_uri"]).exists():
        reason = f"文件不存在: {row['file_uri']}"
    else:
        actual = _sha256_file(Path(row["file_uri"]))
        ok = bool(expected) and actual == expected
        if not ok:
            reason = "SHA256 与登记值不一致（文件被替换或登记值被改动）"

    log(conn, row["agent_uid"], actor, "write", "authorization_document",
        doc_uid, result="ok" if ok else "fail",
        detail={"op": "verify", "reason": reason,
                "expected": expected[:16], "actual": actual[:16]})
    conn.commit()
    return {"ok": ok, "reason": reason,
            "expected": expected, "actual": actual}


# ============================================================
# 到期批处理
# ============================================================

def find_expired_documents(conn: sqlite3.Connection,
                           agent_uid: Optional[str] = None,
                           as_of: Optional[str] = None):
    """找所有已到期的 active 授权文件（只查不改）。

    到期判定：date(expires_at) <= date(as_of)，as_of 默认今天（UTC）。
    effective_at（生效日）不参与判定；expires_at 为空视为「永不到期」。
    """
    as_of = as_of or _today()
    sql = """SELECT * FROM authorization_document
             WHERE status='active'
               AND expires_at IS NOT NULL
               AND trim(expires_at) <> ''
               AND date(expires_at) IS NOT NULL
               AND date(expires_at) <= date(?)"""
    args: list = [as_of]
    if agent_uid:
        sql += " AND agent_uid=?"
        args.append(agent_uid)
    sql += " ORDER BY id ASC"
    return conn.execute(sql, args).fetchall()


def expire_documents(conn: sqlite3.Connection,
                     agent_uid: Optional[str] = None,
                     as_of: Optional[str] = None,
                     apply: bool = False,
                     actor: str = "system") -> list[dict]:
    """到期批处理。apply=False 只返回命中清单（预览）；apply=True 改库并逐条写审计。

    返回 [{"doc_uid", "doc_type", "expires_at", "agent_uid"}, ...]
    """
    rows = find_expired_documents(conn, agent_uid, as_of)
    as_of = as_of or _today()
    hit = [{"doc_uid": r["doc_uid"], "doc_type": r["doc_type"],
            "expires_at": r["expires_at"], "agent_uid": r["agent_uid"]}
           for r in rows]
    if not apply or not hit:
        return hit

    for item in hit:
        conn.execute(
            "UPDATE authorization_document SET status='expired' WHERE doc_uid=?",
            (item["doc_uid"],),
        )
        log(conn, item["agent_uid"], actor, "write",
            "authorization_document", item["doc_uid"],
            detail={"op": "expire", "doc_type": item["doc_type"],
                    "expires_at": item["expires_at"], "as_of": as_of})
    conn.commit()
    return hit


# ============================================================
# 死亡 / 纪念标记
# ============================================================

def mark_death(conn: sqlite3.Connection, agent_uid: str, death_date: str,
               reason: str = "", actor: str = "self") -> str:
    """标记死亡：id_status → memorial，写 death_date 与 lifecycle_event。"""
    if not death_date:
        raise ValueError("death_date 不能为空")
    row = _require_agent(conn, agent_uid)
    if row["id_status"] == "memorial":
        raise ValueError(f"已是 memorial 状态: {agent_uid}")

    conn.execute(
        """UPDATE person_subject
           SET death_date=?, id_status='memorial', updated_at=?
           WHERE agent_uid=?""",
        (death_date, _now_iso(), agent_uid),
    )
    life_uid = write_lifecycle(
        conn, agent_uid, "memorial", row["id_status"], "memorial", actor,
        {"death_date": death_date, "reason": reason},
    )
    log(conn, agent_uid, actor, "write", "person_subject", agent_uid,
        detail={"op": "mark_death", "death_date": death_date,
                "reason": reason, "from_status": row["id_status"],
                "to_status": "memorial", "lifecycle": life_uid})
    conn.commit()
    return life_uid


def mark_alive(conn: sqlite3.Connection, agent_uid: str,
               reason: str = "", actor: str = "self") -> None:
    """撤销死亡标记（复核纠错）：memorial → running，清空 death_date。"""
    row = _require_agent(conn, agent_uid)
    if row["id_status"] != "memorial":
        raise ValueError(f"当前不是 memorial，无需撤销: {row['id_status']}")

    conn.execute(
        """UPDATE person_subject
           SET death_date=NULL, id_status='running', updated_at=?
           WHERE agent_uid=?""",
        (_now_iso(), agent_uid),
    )
    log(conn, agent_uid, actor, "write", "person_subject", agent_uid,
        detail={"op": "mark_alive", "reason": reason,
                "from_status": "memorial", "to_status": "running"})
    conn.commit()


# ============================================================
# 自查
# ============================================================

if __name__ == "__main__":
    import os
    import sys
    import tempfile

    from audit import verify_chain
    from core import create_family, create_person
    from db import init_db

    db_path = os.path.join(tempfile.gettempdir(), "pmm_legacy_selfcheck.db")
    for suffix in ("", "-wal", "-shm"):
        f = db_path + suffix
        if os.path.exists(f):
            os.remove(f)

    workdir = tempfile.mkdtemp(prefix="pmm_will_")
    will_path = os.path.join(workdir, "will.txt")
    with open(will_path, "w", encoding="utf-8") as f:
        f.write("本人去世后，全部记忆与作品交由长女继承。\n")

    conn = init_db(db_path)

    failures: list[str] = []
    checks: list[str] = []

    def expect(label, actual, want) -> None:
        checks.append(label)
        ok = actual == want
        if not ok:
            failures.append(label)
        print(f"  {'✓' if ok else '✗'} {label}: {actual}（期望 {want}）")

    print("=" * 64)
    print("legacy.py 自查")
    print("=" * 64)

    fam_uid, fam_id = create_family(conn, "张氏家族", "CN-4403")
    a_uid, _ = create_person(conn, "张三", family_node_id=fam_id)
    print(f"\n① 主体就绪: {a_uid}")

    print("\n② 登记遗嘱（真实文件）")
    doc = add_document(conn, a_uid, "will", file_path=will_path,
                       signed_by="张三", effective_at="2026-01-01")
    print(f"  doc = {doc}")
    row = conn.execute(
        "SELECT * FROM authorization_document WHERE doc_uid=?", (doc,)
    ).fetchone()
    expect("状态", row["status"], "active")
    expect("文件哈希已落库", bool(row["file_hash"]), True)
    expect("签名人", row["signed_by"], "张三")

    print("\n③ 列表 + 校验")
    expect("列表条数", len(list_documents(conn, a_uid)), 1)
    expect("按类型过滤", len(list_documents(conn, a_uid, "will")), 1)
    expect("过滤不存在的类型", len(list_documents(conn, a_uid, "pre_death")), 0)
    res = verify_document(conn, doc)
    print(f"  校验: ok={res['ok']}  reason={res['reason']}")
    expect("文件未被改动时校验通过", res["ok"], True)

    print("\n④ 篡改文件后再校验")
    with open(will_path, "a", encoding="utf-8") as f:
        f.write("（被人偷偷改过）\n")
    res = verify_document(conn, doc)
    print(f"  校验: ok={res['ok']}  reason={res['reason']}")
    expect("篡改后校验失败", res["ok"], False)
    expect("失败原因非空", bool(res["reason"]), True)

    print("\n⑤ 撤销 + 重复撤销被拒")
    revoke_document(conn, doc, reason="家属要求重立")
    st = conn.execute(
        "SELECT status FROM authorization_document WHERE doc_uid=?", (doc,)
    ).fetchone()["status"]
    expect("撤销后状态", st, "revoked")
    try:
        revoke_document(conn, doc)
        print("  ✗ 重复撤销未拦截")
        failures.append("重复撤销被拒")
    except ValueError as e:
        print(f"  ✓ 重复撤销被拒: {e}")

    print("\n⑥ 非法 doc_type / 不存在的文件被拒")
    for label, fn in (
        ("非法 doc_type", lambda: add_document(conn, a_uid, "diary")),
        ("文件不存在", lambda: add_document(conn, a_uid, "will",
                                            file_path="no_such_will.pdf")),
    ):
        try:
            fn()
            print(f"  ✗ {label} 未拦截")
            failures.append(label)
        except (ValueError, FileNotFoundError) as e:
            print(f"  ✓ {label} 已拦截: {e}")

    print("\n⑦ 标记死亡")
    life = mark_death(conn, a_uid, "2026-11-25", reason="亲属申报")
    print(f"  lifecycle = {life}")
    person = conn.execute(
        "SELECT id_status, death_date FROM person_subject WHERE agent_uid=?",
        (a_uid,),
    ).fetchone()
    expect("id_status", person["id_status"], "memorial")
    expect("death_date", person["death_date"], "2026-11-25")
    ev = conn.execute(
        "SELECT event_type, from_status, to_status FROM lifecycle_event "
        "WHERE agent_uid=? ORDER BY id DESC LIMIT 1", (a_uid,)
    ).fetchone()
    expect("生命周期事件", (ev["event_type"], ev["to_status"]),
           ("memorial", "memorial"))

    print("\n⑧ 重复标记死亡被拒")
    try:
        mark_death(conn, a_uid, "2026-11-26")
        print("  ✗ 未拦截")
        failures.append("重复标记死亡")
    except ValueError as e:
        print(f"  ✓ 已拦截: {e}")

    print("\n⑨ 撤销死亡标记")
    mark_alive(conn, a_uid, reason="误报复核")
    person = conn.execute(
        "SELECT id_status, death_date FROM person_subject WHERE agent_uid=?",
        (a_uid,),
    ).fetchone()
    expect("id_status 回到 running", person["id_status"], "running")
    expect("death_date 清空", person["death_date"], None)

    print("\n⑩ 到期批处理")
    past = add_document(conn, a_uid, "resource_agreement",
                        effective_at="2020-01-01", expires_at="2025-12-31")
    future = add_document(conn, a_uid, "pre_death",
                          effective_at="2099-01-01", expires_at="2099-01-01")
    # 只有生效日、没有到期日：永远不该被到期批处理命中
    no_expiry = add_document(conn, a_uid, "ethics_review",
                             effective_at="2020-01-01")
    preview = expire_documents(conn, a_uid, as_of="2026-11-25")
    print(f"  预览命中: {[r['doc_uid'] for r in preview]}")
    expect("预览命中数", len(preview), 1)
    expect("预览只命已到期那份",
           preview[0]["doc_uid"] if preview else None, past)
    st = conn.execute(
        "SELECT status FROM authorization_document WHERE doc_uid=?", (past,)
    ).fetchone()["status"]
    expect("预览不改库", st, "active")

    applied = expire_documents(conn, a_uid, as_of="2026-11-25", apply=True)
    expect("apply 命中数", len(applied), 1)
    st_past = conn.execute(
        "SELECT status FROM authorization_document WHERE doc_uid=?", (past,)
    ).fetchone()["status"]
    st_future = conn.execute(
        "SELECT status FROM authorization_document WHERE doc_uid=?", (future,)
    ).fetchone()["status"]
    st_no_expiry = conn.execute(
        "SELECT status FROM authorization_document WHERE doc_uid=?", (no_expiry,)
    ).fetchone()["status"]
    expect("已到期文件置为 expired", st_past, "expired")
    expect("未到期文件保持 active", st_future, "active")
    expect("只有生效日的文件不受影响", st_no_expiry, "active")
    expect("重复批处理为空",
           len(expire_documents(conn, a_uid, as_of="2026-11-25")), 0)

    print("\n⑪ 审计链")
    chain = verify_chain(conn)
    print(f"  {chain}")
    expect("审计链完整", bool(chain.get("ok")), True)
    n = conn.execute("SELECT COUNT(*) AS c FROM audit_log").fetchone()["c"]
    print(f"  审计条数: {n}")

    conn.close()
    for suffix in ("", "-wal", "-shm"):
        f = db_path + suffix
        if os.path.exists(f):
            os.remove(f)
    try:
        os.remove(will_path)
        os.rmdir(workdir)
    except OSError:
        pass

    print("\n" + "=" * 64)
    if failures:
        print(f"✗ {len(failures)} 项不一致: {'、'.join(failures)}")
        print("=" * 64)
        sys.exit(1)
    print(f"✓ legacy.py 自查完成（{len(checks)} 项预期全一致）")
    print("=" * 64)
