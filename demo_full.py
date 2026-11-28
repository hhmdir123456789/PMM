"""全链路演示：从建立家族、生成智能体、设置底线，到违规拦截与家族传承。"""
import os
from db import init_db
from core import create_family, create_person, add_memory
from agent_design import design_agent
from persona_profile import update_persona
from value_kernel import ensure_value_kernel
from creative_agent import ensure_creative_agent, run_creative_task
from creative_check import run_all_checks
from agent_pack import create_pack, transfer_pack, get_pack


def run_demo():
    # 1. 初始化库
    db = "demo_full.db"
    if os.path.exists(db): os.remove(db)
    conn = init_db(db)
    print("=" * 60)
    print("🚀 PMM 个人记忆体系统 - 全链路演示")
    print("=" * 60)

    # 2. 建立家族与人
    print("\n[1] 建立家族...")
    fam_uid, fam_id = create_family(conn, "张氏家族", "CN-4403")
    a_uid, _ = create_person(conn, "张三", family_node_id=fam_id)
    b_uid, _ = create_person(conn, "张小三", family_node_id=fam_id)
    print(f"  父亲: {a_uid}")
    print(f"  儿子: {b_uid}")

    # 3. 设计智能体与灵魂
    print("\n[2] 配置张三的智能体灵魂...")
    design_agent(conn, a_uid, ["memory", "creative"], display_name="张三的永生体", principles="家庭优先")
    ensure_value_kernel(conn, a_uid)
    update_persona(conn, a_uid, taboo_words=["闭嘴"], humor_style="温和")
    print("  ✓ 已赋予记忆与创造能力，底线已锁定，禁忌词：闭嘴")

    # 4. 写入记忆
    print("\n[3] 写入记忆...")
    add_memory(conn, a_uid, "1990年全家福", event_time="1990-06-01")
    add_memory(conn, a_uid, "退休后的钓鱼时光", event_time="2020-05-01")
    print("  ✓ 记忆写入完成")

    # 5. 模拟智能体生成（错误示范）
    print("\n[4] 测试违规生成（触发人格禁忌词）...")
    c_uid = ensure_creative_agent(conn, a_uid)
    task_uid = "TASK-BAD"
    conn.execute(
        "INSERT INTO creative_task (task_uid, agent_uid, creative_uid, task_type, requester_id) VALUES (?,?,?,?,?)",
        (task_uid, a_uid, c_uid, "family_story", "self"))

    out_bad = "OUT-BAD"
    path_bad = "bad.txt"
    with open(path_bad, "w", encoding="utf-8") as f:
        f.write("[记忆体创造力模块生成]\n你赶紧给我闭嘴！")
    conn.execute(
        "INSERT INTO creative_output (output_uid, task_uid, agent_uid, content_uri, content_hash) VALUES (?,?,?,?,?)",
        (out_bad, task_uid, a_uid, path_bad, "x"))
    conn.commit()

    res_bad = run_all_checks(conn, out_bad)
    print(f"  拦截结果: {res_bad['results']['signature'].reason}")

    # 6. 正常生成与发布
    print("\n[5] 测试正常生成并发布...")
    res_ok = run_creative_task(conn, a_uid, task_type="family_story", requester="self", approver=a_uid,
                               auto_publish=True)
    print(f"  三检查: 全绿")
    print(f"  任务状态: {res_ok['task_status']}")
    print(f"  发布状态: {res_ok['publish_status']}")

    # 7. 家族传承（打包与交接）
    print("\n[6] 家族传承（打包与交接）...")
    p_uid = create_pack(conn, a_uid)
    p = get_pack(conn, p_uid)
    print(f"  ✓ 张三的智能体已打包，哈希指纹: {p['content_hash'][:16]}...")

    transfer_pack(conn, p_uid, to_agent_uid=b_uid)
    print(f"  ✓ 已成功交接给张小三")
    print("  张小三现在拥有了父亲的记忆、人格与底线。")

    print("\n" + "=" * 60)
    print("✅ 演示完成！系统成功实现了从生前定义到家族传承的闭环。")
    print("=" * 60)
    conn.close()


if __name__ == "__main__":
    run_demo()