def sync_memory_to_scene(conn, chimera, scene, agent_uid):
    """把某个人的记忆/关系节点同步到 Chimera 3D 场景"""
    rows = conn.execute(
        "SELECT memory_uid, title FROM memory_item WHERE agent_uid=?", (agent_uid,)
    ).fetchall()
    for i, row in enumerate(rows):
        # 布局：简单圆周分布，后期换成力导向
        x = 100 * cos(i * 2 * 3.14159 / len(rows))
        y = 100 * sin(i * 2 * 3.14159 / len(rows))
        mesh = make_box(x, y, 0, size=5)  # 生成一个小立方体 mesh
        tf = identity_transform(x, y, 0)
        ret, inst_id = chimera.add_instance(scene, mesh, tf)
        conn.execute(
            """INSERT OR REPLACE INTO spatial_instance_map
               (instance_id, scene_uid, target_type, target_uid, agent_uid, transform_json)
               VALUES (?,?,?,?,?,?)""",
            (inst_id, "scene-main", "memory", row["memory_uid"], agent_uid, str(tf))
        )