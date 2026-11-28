"""PMM 终极全链路演示：一个人的数字一生与传承"""
import os
from db import init_db
from core import create_family, create_person, add_memory, add_relation, set_level, mark_death
from agent_design import design_agent
from persona_profile import update_persona
from value_kernel import ensure_value_kernel
from creative_agent import ensure_creative_agent, run_creative_task
from creative_check import run_all_checks
from agent_pack import create_pack, transfer_pack, get_pack
from contribution import record_contribution, confirm_contribution, get_summary
from world_index import publish_card, search
from migration import register_carrier, create_replica, verify_replica, migrate, seal_agent, run_continuity_test
from audit import verify_chain


def run_ultimate_demo():
    db = "demo_ultimate.db"
    if os.path.exists(db): os.remove(db)
    conn = init_db(db)

    # 强制修正 agent_design 表结构，防止旧 schema 干扰
    conn.execute("DROP TABLE IF EXISTS agent_design")
    conn.execute("""
                 CREATE TABLE agent_design
                 (
                     id             INTEGER PRIMARY KEY AUTOINCREMENT,
                     design_uid     TEXT    NOT NULL UNIQUE,
                     agent_uid      TEXT    NOT NULL UNIQUE,
                     display_name   TEXT,
                     abilities_json TEXT    NOT NULL,
                     principles     TEXT,
                     fingerprint    TEXT    NOT NULL,
                     version_no     INTEGER NOT NULL DEFAULT 1,
                     created_at     TEXT    NOT NULL DEFAULT (datetime('now')),
                     updated_at     TEXT    NOT NULL DEFAULT (datetime('now'))
                 )
                 """)
    conn.commit()

    print("=" * 70)
    print("🌌 PMM 终极全链路演示：从生命诞生到数字永生")
    print("=" * 70)

    # ==========================================
    # 第一阶段：创世与灵魂配置
    # ==========================================
    print("\n▶ [阶段 1] 创世与灵魂配置")
    fam_uid, fam_id = create_family(conn, "张氏家族", "CN-4403")
    a_uid, _ = create_person(conn, "张三", family_node_id=fam_id, birth_date="1960-01-01")
    b_uid, _ = create_person(conn, "张小三", family_node_id=fam_id, birth_date="1990-01-01")
    print(f"  建立主体: 父亲 {a_uid} / 儿子 {b_uid}")

    # 配置智能体能力与灵魂
    design_agent(conn, a_uid, ["memory", "creative", "migration", "continuity"],
                 display_name="张三的永生替身", principles="传承家族记忆，不作恶")
    ensure_value_kernel(conn, a_uid)
    update_persona(conn, a_uid, taboo_words=["断绝关系"], humor_style="稳重")
    print("  ✓ 能力已设计，价值底线已锚定，禁忌词已锁定")

    # ==========================================
    # 第二阶段：数据沉淀与关系网络
    # ==========================================
    print("\n▶ [阶段 2] 数据沉淀与关系网络")
    add_relation(conn, a_uid, b_uid, "son", "儿子")
    add_memory(conn, a_uid, "1990年带儿子去北京天安门", event_time="1990-06-01")
    add_memory(conn, a_uid, "2008年退休", event_time="2008-12-31")
    print("  ✓ 父子关系已建立，核心记忆已入库")

    # ==========================================
    # 第三阶段：创造力与三检查拦截
    # ==========================================
    print("\n▶ [阶段 3] 创造力与三检查拦截")
    # 3.1 违规生成测试
    c_uid = ensure_creative_agent(conn, a_uid)
    conn.execute(
        "INSERT INTO creative_task (task_uid, agent_uid, creative_uid, task_type, requester_id) VALUES ('T1',?,?,?,?)",
        (a_uid, c_uid, "family_story", "self"))
    with open("bad.txt", "w", encoding="utf-8") as f:
        f.write("[记忆体创造力模块生成]\n如果你不听话，我就和你断绝关系！")
    conn.execute(
        "INSERT INTO creative_output (output_uid, task_uid, agent_uid, content_uri, content_hash) VALUES ('O1','T1',?,?,?)",
        (a_uid, "bad.txt", "x"))
    conn.commit()
    res_bad = run_all_checks(conn, "O1")
    print(f"  [拦截测试] 触发禁忌词，reason: {res_bad['results']['signature'].reason}")

    # 3.2 正常生成并发布
    res_ok = run_creative_task(conn, a_uid, task_type="family_story", requester="self", approver=a_uid,
                               auto_publish=True)
    print(f"  [正常生成] 三检查全绿，发布状态: {res_ok['publish_status']}")

    # ==========================================
    # 第四阶段：贡献积分与世界网
    # ==========================================
    print("\n▶ [阶段 4] 贡献积分与世界网发布")
    # 4.1 记录并确认贡献
    e_uid = record_contribution(conn, a_uid, "family", "family_story", task_value=10, beneficiary_id=b_uid)
    confirm_contribution(conn, e_uid, confirmer_id=b_uid, note="儿子觉得故事很感人")
    summary = get_summary(conn, a_uid)
    print(f"  ✓ 贡献入账，当前家庭分: {summary['family']}")

    # 4.2 发布世界网卡片（可见度受限）
    card_uid = publish_card(conn, a_uid, authorization_status="restricted")
    search_res = search(conn, {"country": "CN"}, requester_id="PMM-STRANGER")
    print(f"  ✓ 世界网发布成功，外部检索命中: {len(search_res)} 条")

    # ==========================================
    # 第五阶段：生命末期，载体迁移与升维
    # ==========================================
    print("\n▶ [阶段 5] 载体迁移与升维")
    c1 = register_carrier(conn, "local", "D:/local_store", "high")
    c2 = register_carrier(conn, "cloud", "oss://immortal_storage", "high")
    rep_uid = create_replica(conn, a_uid, 2, "full")  # 迁移到 ID=2 的云载体
    verify_replica(conn, rep_uid)

    mig_res = migrate(conn, a_uid, to_carrier_id=2)
    print(f"  ✓ 智能体已成功迁移至云端，状态: {mig_res['status']}")
    set_level(conn, a_uid, run_level="L3", eternal_status="E1")
    print("  ✓ 等级提升：L3 / E1 (传承型永生)")

    # ==========================================
    # 第六阶段：肉体消亡，永生降临，终极传承
    # ==========================================
    print("\n▶ [阶段 6] 肉体消亡，永生降临，终极传承")
    mark_death(conn, a_uid, "2050-01-01")
    print("  张三已离世，标记为 memorial")

    # 打包并交接
    p_uid = create_pack(conn, a_uid)
    transfer_pack(conn, p_uid, to_agent_uid=b_uid)
    print("  ✓ 张三的智能体已打包并交接给张小三")

    # 封存本体（只读）
    seal_agent(conn, a_uid, reason="主人离世")
    print("  ✓ 张三的原始本体已封存，子孙只能通过包继承")

    # 张小三 验证连续性
    cont_res = run_continuity_test(conn, a_uid)
    print(f"  ✓ 张三的智能体连续性测试全绿: {cont_res['all_pass']}")

    # ==========================================
    # 审计与收尾
    # ==========================================
    print("\n▶ [系统核对] 审计与完整性")
    chain = verify_chain(conn)
    print(f"  ✓ 审计链校验: {chain['ok']}，共 {chain['checked']} 条记录")

    print("\n" + "=" * 70)
    print("✅ 演示完成！张三的数字生命已经跨越肉体，实现了家族传承。")
    print("=" * 70)
    conn.close()


if __name__ == "__main__":
    run_ultimate_demo()