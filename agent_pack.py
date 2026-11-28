"""PMM 智能体包"""
import hashlib, json, uuid, sqlite3
from audit import log
from value_kernel import get_value_kernel
from persona import get_persona

def create_pack(conn, agent_uid, actor="self"):
    kernel = get_value_kernel(conn, agent_uid) or {}
    persona = get_persona(conn, agent_uid) or {}
    n_mem = conn.execute("SELECT COUNT(*) AS c FROM memory_item WHERE agent_uid=?", (agent_uid,)).fetchone()["c"]
    manifest = {"agent_uid": agent_uid, "persona": persona, "memory_count": n_mem}
    raw_str = json.dumps(manifest, ensure_ascii=False, sort_keys=True)
    content_hash = hashlib.sha256(raw_str.encode()).hexdigest()
    pack_uid = f"PACK-{uuid.uuid4().hex[:12].upper()}"
    
    # 插入时包含所有兼容字段
    conn.execute("INSERT INTO agent_pack (pack_uid, agent_uid, content_hash, manifest_json) VALUES (?,?,?,?)",
        (pack_uid, agent_uid, content_hash, raw_str))
    conn.execute("INSERT INTO pack_registry (registry_uid, pack_uid, from_agent_uid, action_type) VALUES (?,?,?,?)",
        (f"REG-{uuid.uuid4().hex[:12].upper()}", pack_uid, agent_uid, "created"))
    log(conn, agent_uid, actor, "create", "agent_pack", pack_uid)
    conn.commit()
    return pack_uid

def transfer_pack(conn, pack_uid, to_agent_uid, actor="self"):
    row = conn.execute("SELECT * FROM agent_pack WHERE pack_uid=?", (pack_uid,)).fetchone()
    if not row: raise ValueError("包不存在")
    conn.execute("UPDATE agent_pack SET status='transferred' WHERE pack_uid=?", (pack_uid,))
    conn.execute("INSERT INTO pack_registry (registry_uid, pack_uid, from_agent_uid, to_agent_uid, action_type) VALUES (?,?,?,?,?)",
        (f"REG-{uuid.uuid4().hex[:12].upper()}", pack_uid, row["agent_uid"], to_agent_uid, "transferred"))
    conn.commit()

def get_pack(conn, pack_uid):
    row = conn.execute("SELECT * FROM agent_pack WHERE pack_uid=?", (pack_uid,)).fetchone()
    return dict(row) if row else None

def list_packs(conn, agent_uid):
    return conn.execute("SELECT * FROM agent_pack WHERE agent_uid=? ORDER BY id DESC", (agent_uid,)).fetchall()

def verify_pack(conn, pack_uid):
    """按登记时的规范化方式重算 manifest 哈希，与 content_hash 比对。

    返回 True 仅当：包存在、manifest 可解析、哈希一致、主体一致。
    """
    row = conn.execute(
        "SELECT agent_uid, content_hash, manifest_json FROM agent_pack WHERE pack_uid=?",
        (pack_uid,)).fetchone()
    if not row:
        raise ValueError(f"包不存在: {pack_uid}")
    try:
        manifest = json.loads(row["manifest_json"])
    except (TypeError, ValueError):
        return False
    raw = json.dumps(manifest, ensure_ascii=False, sort_keys=True)
    if hashlib.sha256(raw.encode()).hexdigest() != row["content_hash"]:
        return False
    return manifest.get("agent_uid") == row["agent_uid"]

