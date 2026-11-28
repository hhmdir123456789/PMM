import rust_dxf_parser as rdp   # .pyd 直接 import

def ingest_dwg(conn, agent_uid, dwg_path, memory_uid=None):
    # 1. 摸底
    info = rdp.dwg_info(dwg_path)
    audit = rdp.dwg_audit(dwg_path)
    # 2. 建资产记录
    asset_uid = f"CAD-{...}"  # uuid
    conn.execute(
        """INSERT INTO cad_asset
           (asset_uid, agent_uid, memory_uid, asset_type, original_uri,
            file_hash, entity_count, layer_count, audit_result_json)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (asset_uid, agent_uid, memory_uid, "dwg", dwg_path,
         info.get("hash"), info.get("entity_count"),
         info.get("layer_count"), str(audit))
    )
    # 3. 实体索引（由 rdp 的实体枚举结果填）
    for ent in info.get("entities", []):
        conn.execute(
            """INSERT INTO cad_entity_index
               (entity_uid, asset_uid, entity_type, layer_name,
                block_name, handle_ref, is_proxy, is_dynamic_block)
               VALUES (?,?,?,?,?,?,?,?)""",
            (f"ENT-{...}", asset_uid, ent["type"], ent.get("layer"),
             ent.get("block"), ent.get("handle"),
             int(ent.get("proxy", 0)), int(ent.get("dynamic", 0)))
        )
    return asset_uid