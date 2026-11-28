"""PMM 能力包 —— 把智能体打包成"可叠加的能力补充"

一个包 = 能力设计（abilities）+ 自沉淀知识 + 可选人格 + 版本/哈希。
装到另一个智能体上时：
  * 能力取并集（叠加，不覆盖）
  * 知识写 addon_<包ID>.txt，uid 冲突自动加前缀（命名空间）
  * 人格默认不移植（人格是"这个人"的，不是通用能力）；显式 --with-persona 且对方无人格才导入
  * 价值内核永不移植（价值不能借装包替换，必须新建内核版本）

包格式（zip）：
  manifest.json   {format, version, package_id, source_agent, abilities, payload_sha256, ...}
  payload.json    {abilities, knowledge[], persona|null}

用法：
  from pack import create_pack, install_pack, inspect_pack, list_packs, remove_pack
  path = create_pack(conn, a_uid, "a.pmmpack.zip")
  install_pack(conn, b_uid, path)
"""
from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from agent_design import ABILITY_CATALOG, design_agent, ensure_default_design
from audit import log
from knowledge import _assist_dir, _parse_line, append_entry, get as knowledge_get
from persona import design_persona, get_persona

__all__ = ["PACK_FORMAT", "PACK_VERSION", "create_pack", "inspect_pack",
           "install_pack", "list_packs", "remove_pack",
           "mark_pack", "list_registry"]

PACK_FORMAT = "pmm-agent-pack"
PACK_VERSION = 1
REGISTRY_STATES = ("exported", "installed", "removed", "verified")


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _table_columns(conn: sqlite3.Connection, table: str) -> set:
    """返回表实际存在的列名。用于兼容不同代 schema 的库。"""
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _val(row, key, default=None):
    """Row/dict 兼容取值：列不存在时返回默认值，而不是抛 IndexError。"""
    try:
        return row[key]
    except (IndexError, KeyError):
        return default


def _register(conn: sqlite3.Connection, manifest: dict, path: Path,
              state: str) -> str:
    """写入永久登记簿（只增不删；同 package_id+version 更新状态）。

    兼容不同代 schema：只写目标表实际存在的列，并补齐 NOT NULL 列。
    """
    pid = manifest["package_id"]
    ver = int(manifest.get("version", 1))
    row = conn.execute(
        "SELECT * FROM pack_registry WHERE package_id=? AND version=?",
        (pid, ver)).fetchone()
    knowledge = [k["uid"] for k in (manifest.get("payload") or {})
                 .get("knowledge") or []]
    sha = _file_sha256(Path(path))
    cols = _table_columns(conn, "pack_registry")

    fields = {
        "package_id": pid,
        "version": ver,
        "name": manifest.get("name"),
        "source_agent": manifest.get("source_agent"),
        "file_path": str(path),
        "file_sha256": sha,
        "abilities_json": json.dumps(manifest.get("abilities") or [],
                                      ensure_ascii=False),
        "knowledge_json": json.dumps(knowledge, ensure_ascii=False),
    }

    if row:
        updates = {k: v for k, v in fields.items() if k in cols}
        updates["state"] = state
        if "install_count" in cols:
            updates["install_count"] = int(_val(row, "install_count", 0) or 0) + (
                1 if state == "installed" else 0)
        sets, args = [], []
        for k, v in updates.items():
            sets.append(f"{k}=?")
            args.append(v)
        if "last_seen_at" in cols:
            sets.append("last_seen_at=datetime('now')")
        args.append(row["registry_uid"])
        conn.execute(f"UPDATE pack_registry SET {', '.join(sets)} "
                     f"WHERE registry_uid=?", args)
        return row["registry_uid"]

    registry_uid = f"PKR-{uuid.uuid4().hex[:12].upper()}"
    payload = {"registry_uid": registry_uid, "state": state}
    if "pack_uid" in cols:
        payload["pack_uid"] = manifest.get("pack_uid") or \
            f"PACK-{uuid.uuid4().hex[:12].upper()}"
    if "from_agent_uid" in cols:
        payload["from_agent_uid"] = manifest.get("source_agent")
    if "action_type" in cols:
        payload["action_type"] = state
    payload.update({k: v for k, v in fields.items() if k in cols})
    if "install_count" in cols:
        payload["install_count"] = 1 if state == "installed" else 0
    keys = list(payload)
    conn.execute(
        f"INSERT INTO pack_registry ({','.join(keys)}) "
        f"VALUES ({','.join('?' * len(keys))})",
        [payload[k] for k in keys])
    return registry_uid


def _grown_entries() -> list[dict]:
    path = _assist_dir() / "99_grown.txt"
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        entry = _parse_line(line)
        if entry:
            out.append(entry.as_dict())
    return out


def create_pack(conn: sqlite3.Connection, agent_uid: str, out_path: str,
                include_persona: bool = False,
                name: Optional[str] = None) -> Path:
    design = ensure_default_design(conn, agent_uid)
    persona = get_persona(conn, agent_uid) if include_persona else None
    knowledge = _grown_entries()

    payload = {
        "abilities": list(design["abilities"]),
        "knowledge": knowledge,
        "persona": persona,
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    manifest = {
        "format": PACK_FORMAT,
        "version": PACK_VERSION,
        "package_id": f"PKG-{uuid.uuid4().hex[:8].upper()}",
        "name": name or (design.get("display_name") or agent_uid),
        "source_agent": agent_uid,
        "created_at": _now_iso(),
        "abilities": list(design["abilities"]),
        "tools": list(design["tools"]),
        "knowledge_count": len(knowledge),
        "persona_included": bool(persona),
        "payload_sha256": _sha256(raw),
        "notes": "能力与自沉淀知识可叠加；价值内核永不打包",
    }

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json",
                    json.dumps(manifest, ensure_ascii=False, indent=2))
        zf.writestr("payload.json", raw)

    manifest["payload"] = payload
    registry_uid = _register(conn, manifest, out, "exported")

    log(conn, agent_uid, agent_uid, "create", "agent_pack",
        manifest["package_id"],
        detail={"path": str(out), "abilities": manifest["abilities"],
                "knowledge": len(knowledge),
                "persona": bool(persona),
                "registry_uid": registry_uid})
    conn.commit()
    return out


def inspect_pack(path: str) -> dict:
    """读取并校验包，返回 manifest（含 payload）。不写库。"""
    p = Path(path)
    if not p.exists():
        raise ValueError(f"包不存在: {p}")
    try:
        with zipfile.ZipFile(p) as zf:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            payload_raw = zf.read("payload.json")
    except (KeyError, zipfile.BadZipFile, json.JSONDecodeError) as e:
        raise ValueError(f"不是合法的 PMM 能力包: {e}")

    if manifest.get("format") != PACK_FORMAT:
        raise ValueError(f"格式不支持: {manifest.get('format')}")
    if int(manifest.get("version", 0)) > PACK_VERSION:
        raise ValueError(f"包版本过新: {manifest.get('version')}")
    if _sha256(payload_raw) != manifest.get("payload_sha256"):
        raise ValueError("payload 校验失败（包被改动或损坏）")

    unknown = [a for a in manifest.get("abilities", [])
               if a not in ABILITY_CATALOG]
    if unknown:
        raise ValueError(f"包内含未知能力: {unknown}")

    payload = json.loads(payload_raw.decode("utf-8"))
    manifest["payload"] = payload
    return manifest


def install_pack(conn: sqlite3.Connection, target_uid: str, path: str,
                 with_persona: bool = False, actor: str = "self") -> dict:
    manifest = inspect_pack(path)
    package_id = manifest["package_id"]
    payload = manifest["payload"]

    existing = conn.execute(
        "SELECT pack_uid FROM agent_pack WHERE to_agent_uid=? AND package_id=?",
        (target_uid, package_id)).fetchone()
    if existing:
        return {"pack_uid": existing["pack_uid"], "duplicate": True,
                "added_abilities": [], "knowledge_imported": 0,
                "persona_imported": False,
                "message": "已安装过这个包，未重复写入"}

    target = ensure_default_design(conn, target_uid)
    before = list(target["abilities"])
    after = sorted(set(before) | set(manifest["abilities"]))
    added = [a for a in after if a not in before]

    if added:
        design_agent(conn, target_uid, after, actor=actor,
                     principles=target.get("principles") or "",
                     display_name=target.get("display_name"))

    imported = []
    for entry in payload.get("knowledge") or []:
        uid = entry["uid"]
        if knowledge_get(uid):
            uid = f"{package_id}-{uid}"
        append_entry(uid, entry.get("tags") or ["导入"], entry.get("text") or "",
                     filename=f"addon_{package_id}.txt")
        imported.append(uid)

    persona_imported = False
    if with_persona and payload.get("persona") and get_persona(conn, target_uid) is None:
        p = payload["persona"]
        design_persona(conn, target_uid, p.get("traits") or ["继承"],
                       style=p.get("style"), taboo=p.get("taboo"),
                       values_summary=p.get("values_summary"),
                       voice_note=p.get("voice_note"), actor=actor)
        persona_imported = True

    pack_uid = f"APK-{uuid.uuid4().hex[:12].upper()}"
    registry_uid = _register(conn, manifest, Path(path), "installed")
    manifest_json = json.dumps(manifest, ensure_ascii=False, sort_keys=True)
    conn.execute(
        """INSERT INTO agent_pack
           (pack_uid, agent_uid, to_agent_uid, package_id, version, version_no,
            source_agent, content_hash, manifest_json, abilities_json,
            knowledge_json, status)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (pack_uid, target_uid, target_uid, package_id,
         int(manifest.get("version", 1)), str(manifest.get("version", 1)),
         manifest.get("source_agent"),
         manifest.get("payload_sha256") or _sha256(manifest_json.encode("utf-8")),
         manifest_json,
         json.dumps(manifest["abilities"], ensure_ascii=False),
         json.dumps(imported, ensure_ascii=False), "active"))
    log(conn, target_uid, actor, "authorize", "agent_pack", pack_uid,
        detail={"op": "install", "package_id": package_id,
                "added_abilities": added, "knowledge": imported,
                "persona": persona_imported,
                "source_agent": manifest.get("source_agent"),
                "registry_uid": registry_uid})
    conn.commit()

    return {"pack_uid": pack_uid, "duplicate": False,
            "added_abilities": added, "knowledge_imported": len(imported),
            "persona_imported": persona_imported,
            "abilities": after}


def list_packs(conn: sqlite3.Connection,
               target_uid: Optional[str] = None) -> list[dict]:
    if target_uid:
        rows = conn.execute(
            "SELECT * FROM agent_pack WHERE to_agent_uid=? ORDER BY id DESC",
            (target_uid,)).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM agent_pack ORDER BY id DESC").fetchall()
    return [{"pack_uid": r["pack_uid"], "package_id": r["package_id"],
             "version": r["version"], "source_agent": r["source_agent"],
             "to_agent_uid": r["to_agent_uid"],
             "abilities": json.loads(r["abilities_json"] or "[]"),
             "knowledge": json.loads(r["knowledge_json"] or "[]"),
             "created_at": r["created_at"]} for r in rows]


def remove_pack(conn: sqlite3.Connection, pack_uid: str,
                actor: str = "self") -> dict:
    row = conn.execute(
        "SELECT * FROM agent_pack WHERE pack_uid=?", (pack_uid,)).fetchone()
    if not row:
        raise ValueError(f"未安装的包: {pack_uid}")
    addon = _assist_dir() / f"addon_{row['package_id']}.txt"
    removed_file = False
    if addon.exists():
        addon.unlink()
        removed_file = True
    conn.execute("DELETE FROM agent_pack WHERE pack_uid=?", (pack_uid,))
    remaining = conn.execute(
        "SELECT COUNT(*) AS c FROM agent_pack WHERE package_id=?",
        (row["package_id"],)).fetchone()["c"]
    if remaining == 0:
        conn.execute(
            """UPDATE pack_registry
               SET state='removed', last_seen_at=datetime('now')
               WHERE package_id=? AND version=?""",
            (row["package_id"], row["version"]))
    log(conn, row["to_agent_uid"], actor, "rollback", "agent_pack", pack_uid,
        detail={"op": "remove", "package_id": row["package_id"],
                "file_removed": removed_file,
                "registry_kept": True,
                "note": "能力保留，仅移除导入知识；登记簿永久保留"})
    conn.commit()
    return {"pack_uid": pack_uid, "file_removed": removed_file,
            "note": "能力保留；导入知识已移除；登记簿保留"}


def mark_pack(conn: sqlite3.Connection, package_id: str,
              tags: Optional[list[str]] = None, note: Optional[str] = None,
              state: Optional[str] = None,
              version: Optional[int] = None,
              actor: str = "self") -> dict:
    """给登记簿里的包打标记（tags/note/state），永久可查。"""
    sql = "SELECT * FROM pack_registry WHERE package_id=?"
    args = [package_id]
    if version is not None:
        sql += " AND version=?"
        args.append(int(version))
    sql += " ORDER BY id DESC LIMIT 1"
    row = conn.execute(sql, args).fetchone()
    if not row:
        raise ValueError(f"登记簿里没有这个包: {package_id}")
    if state is not None and state not in REGISTRY_STATES:
        raise ValueError(f"非法状态: {state}（可选 {REGISTRY_STATES}）")

    tag_text = (",".join(t.strip() for t in tags if t.strip())
                if tags is not None else (_val(row, "tags") or ""))
    new_note = note if note is not None else _val(row, "note")
    new_state = state or _val(row, "state")
    conn.execute(
        """UPDATE pack_registry
           SET tags=?, note=?, state=?, last_seen_at=datetime('now')
           WHERE registry_uid=?""",
        (tag_text, new_note, new_state, row["registry_uid"]))
    log(conn, _val(row, "source_agent"), actor, "authorize", "pack_registry",
        row["registry_uid"],
        detail={"op": "mark", "package_id": package_id,
                "tags": tag_text, "note": new_note, "state": new_state})
    conn.commit()
    return {"registry_uid": row["registry_uid"], "package_id": package_id,
            "version": row["version"], "tags": tag_text,
            "note": new_note, "state": new_state}


def list_registry(conn: sqlite3.Connection, query: Optional[str] = None,
                  tag: Optional[str] = None,
                  state: Optional[str] = None) -> list[dict]:
    """查永久登记簿（不删记录，卸载后仍可查）。"""
    rows = conn.execute(
        "SELECT * FROM pack_registry ORDER BY id DESC").fetchall()
    out = []
    for r in rows:
        tags = [t.strip() for t in (_val(r, "tags") or "").replace("，", ",")
                .split(",") if t.strip()]
        cur_state = _val(r, "state")
        if state and cur_state != state:
            continue
        if tag and tag not in tags:
            continue
        hay = " ".join([_val(r, "package_id") or "",
                        _val(r, "name") or "",
                        _val(r, "source_agent") or "",
                        _val(r, "tags") or "",
                        _val(r, "note") or ""])
        if query and query not in hay:
            continue
        out.append({
            "registry_uid": _val(r, "registry_uid"),
            "pack_uid": _val(r, "pack_uid"),
            "package_id": _val(r, "package_id"),
            "version": _val(r, "version"),
            "name": _val(r, "name"),
            "source_agent": _val(r, "source_agent"),
            "file_path": _val(r, "file_path"),
            "file_sha256": _val(r, "file_sha256"),
            "abilities": json.loads(_val(r, "abilities_json") or "[]"),
            "knowledge": json.loads(_val(r, "knowledge_json") or "[]"),
            "tags": tags,
            "note": _val(r, "note"),
            "state": cur_state,
            "install_count": _val(r, "install_count", 0),
            "first_seen_at": _val(r, "first_seen_at"),
            "last_seen_at": _val(r, "last_seen_at"),
        })
    return out


# ============================================================
# 自查
# ============================================================

if __name__ == "__main__":
    import os
    import sys
    import tempfile

    from audit import verify_chain
    from core import create_person
    from db import init_db
    from knowledge import append_entry as knowledge_append

    work = Path(tempfile.mkdtemp(prefix="pmm_pack_"))
    assist = work / "assist"
    assist.mkdir()
    os.environ["PMM_ASSIST_DIR"] = str(assist)

    db_path = os.path.join(work, "pmm.db")
    conn = init_db(db_path)
    a_uid, _ = create_person(conn, "张三")
    b_uid, _ = create_person(conn, "李四")

    design_agent(conn, a_uid, ["memory", "knowledge"])
    design_persona(conn, a_uid, ["念旧"], style="短句", taboo="葬礼")
    knowledge_append("k-a-rule", ["迁a", "规则"], "迁移前先建副本并校验哈希。")
    design_agent(conn, b_uid, ["memory"])

    failures, checks = [], []

    def expect(label, actual, want):
        checks.append(label)
        ok = actual == want
        if not ok:
            failures.append(label)
        print(f"  {'✓' if ok else '✗'} {label}: {actual}（期望 {want}）")

    print("=" * 60)
    print("pack.py 自查")
    print("=" * 60)

    print("\n① 打包")
    path = create_pack(conn, a_uid, str(work / "a.pmmpack.zip"),
                       include_persona=True)
    print(f"  {path.name}  {path.stat().st_size} bytes")
    m = inspect_pack(str(path))
    expect("格式", m["format"], PACK_FORMAT)
    expect("能力", sorted(m["abilities"]), ["knowledge", "memory"])
    expect("知识条数", m["knowledge_count"], 1)
    expect("含人格", m["persona_included"], True)

    print("\n①b 永久登记簿")
    regs = list_registry(conn)
    expect("登记条数", len(regs), 1)
    expect("初始状态", regs[0]["state"], "exported")
    expect("文件哈希", len(regs[0]["file_sha256"]), 64)

    print("\n② 安装到另一个智能体（能力叠加）")
    r = install_pack(conn, b_uid, str(path))
    print(f"  {r}")
    expect("新增知识能力", r["added_abilities"], ["knowledge"])
    expect("导入知识", r["knowledge_imported"], 1)
    d = ensure_default_design(conn, b_uid)
    expect("能力并集", sorted(d["abilities"]), ["knowledge", "memory"])

    print("\n③ 导入知识可检索（addon 命名空间）")
    from knowledge import search
    hits = search("副本校验")
    uids = [h["uid"] for h in hits]
    print(f"  hits={uids}")
    expect("命中导入条目", any(u.endswith("k-a-rule") for u in uids), True)
    addon = assist / f"addon_{m['package_id']}.txt"
    expect("addon 文件存在", addon.exists(), True)

    print("\n④ 重复安装幂等")
    r2 = install_pack(conn, b_uid, str(path))
    expect("重复标记", r2["duplicate"], True)
    expect("不重复导入", r2["knowledge_imported"], 0)

    print("\n⑤ 包被篡改要拒绝")
    bad = work / "bad.pmmpack.zip"
    with zipfile.ZipFile(path) as src:
        manifest = json.loads(src.read("manifest.json"))
        payload = src.read("payload.json")
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("payload.json", payload.replace(b"memory", b"creative"))
    try:
        inspect_pack(str(bad))
        expect("篡改被拒", False, True)
    except ValueError as e:
        print(f"  已拦截: {e}")
        expect("篡改被拒", True, True)

    print("\n⑥ 卸载只移除导入知识")
    uid_prefix = list_packs(conn, b_uid)[0]["pack_uid"]
    rem = remove_pack(conn, uid_prefix)
    expect("文件已删", rem["file_removed"], True)
    expect("记录清空", len(list_packs(conn, b_uid)), 0)

    print("\n⑦ 永久登记簿：卸载不删、可标记可查")
    regs = list_registry(conn)
    expect("登记仍在", len(regs), 1)
    expect("状态 removed", regs[0]["state"], "removed")
    mk = mark_pack(conn, regs[0]["package_id"],
                   tags=["家族", "测试"], note="永久保留")
    print(f"  mark = {mk}")
    expect("标签可查", list_registry(conn, tag="家族")[0]["package_id"],
           regs[0]["package_id"])
    expect("状态可查", len(list_registry(conn, state="removed")), 1)
    r3 = install_pack(conn, b_uid, str(path))
    again = list_registry(conn, state="installed")[0]
    expect("重装后状态", again["state"], "installed")
    expect("安装次数累加", again["install_count"] >= 2, True)

    print("\n⑧ 审计链")
    expect("链完整", bool(verify_chain(conn).get("ok")), True)

    conn.close()
    os.environ.pop("PMM_ASSIST_DIR", None)
    import shutil
    shutil.rmtree(work, ignore_errors=True)

    print("\n" + "=" * 60)
    if failures:
        print(f"✗ {len(failures)} 项不一致: {'、'.join(failures)}")
        sys.exit(1)
    print(f"✓ pack.py 自查完成（{len(checks)} 项预期全一致）")
    print("=" * 60)
