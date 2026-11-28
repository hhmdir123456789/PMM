# -*- coding: utf-8 -*-
"""生成示例数据库 demo.db（张建国一家的故事）

特点：
  * 全部通过 api / core 层写入，审计链从零开始且完整；
  * 含记忆、关系、人格、价值内核、能力设计、授权、载体与迁移、创作、贡献、世界网、会话、信号；
  * 可重复执行：每次都会删除并重建目标库。

用法：
    python tools/seed_demo.py            # 生成项目根目录 demo.db
    python tools/seed_demo.py path.db    # 指定输出
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

import db                      # noqa: E402
import core                    # noqa: E402
import api                     # noqa: E402
import persona                 # noqa: E402
import agent_design            # noqa: E402
import legacy                  # noqa: E402
import migration               # noqa: E402
import creative_agent          # noqa: E402
import contribution            # noqa: E402
import world_index             # noqa: E402
import sessions                # noqa: E402
import signals                 # noqa: E402
import audit                   # noqa: E402

TARGET = Path(sys.argv[1] if len(sys.argv) > 1 else "demo.db")
if not TARGET.is_absolute():
    TARGET = ROOT / TARGET


def wipe(path: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(path) + suffix)
        if p.exists():
            p.unlink()


def main() -> int:
    wipe(TARGET)
    conn = db.init_db(TARGET)
    print(f"建库: {TARGET}")

    # ---------------- 家庭与主体 ----------------
    fam_uid, fam_id = core.create_family(conn, "张氏家族", "CN-4403")

    # 倒序创建：界面按最近创建排序，这样主角张建国排在最上面
    xiaoman, _ = core.create_person(conn, "张小满", fam_id, gender="男",
                                    birth_date="1998-09-02")
    zhangwei, _ = core.create_person(conn, "张伟", fam_id, gender="男",
                                     birth_date="1970-06-18")
    xiulan, _ = core.create_person(conn, "李秀兰", fam_id, gender="女",
                                   birth_date="1942-08-05")
    jianguo, _ = core.create_person(conn, "张建国", fam_id, gender="男",
                                   birth_date="1938-03-12")
    print(f"主体: 张建国={jianguo} 李秀兰={xiulan} 张伟={zhangwei} 张小满={xiaoman}")

    # ---------------- 关系 ----------------
    core.add_relation(conn, jianguo, xiulan, "spouse", "妻子", strength=1.0)
    core.add_relation(conn, xiulan, jianguo, "spouse", "丈夫", strength=1.0)
    core.add_relation(conn, jianguo, zhangwei, "father", "儿子", strength=1.0)
    core.add_relation(conn, zhangwei, jianguo, "father", "父亲", strength=1.0)
    core.add_relation(conn, xiulan, zhangwei, "mother", "儿子", strength=1.0)
    core.add_relation(conn, zhangwei, xiaoman, "father", "儿子", strength=1.0)
    core.add_relation(conn, xiaoman, zhangwei, "father", "父亲", strength=1.0)
    core.add_relation(conn, jianguo, xiaoman, "grandparent", "爷爷", strength=0.9)
    core.add_relation(conn, xiulan, xiaoman, "grandparent", "奶奶", strength=0.9)

    # ---------------- 记忆 ----------------
    MEMORIES = [
        (jianguo, "1958 年进钢厂当学徒", "episodic", "1958-07-01", 5,
         "十六岁进钢厂，师傅姓刘，教我认钢号。第一天手上磨出六个泡。"),
        (jianguo, "1962 年和李秀兰结婚", "emotional", "1962-10-16", 8,
         "厂里食堂摆了三桌，她穿一件蓝布褂子，笑起来眼睛弯弯的。"),
        (jianguo, "1970 年儿子出生", "emotional", "1970-06-18", 9,
         "半夜下大雨，我骑车驮着她去医院，路上摔了一跤，她一直说没事。"),
        (jianguo, "1978 年分到第一套楼房", "episodic", "1978-03-20", 5,
         "两间半，有独立厨房。搬家那天邻居都来帮忙，糖水喝了一整天。"),
        (jianguo, "1985 年第一次带全家去北京", "episodic", "1985-08-10", 7,
         "绿皮火车坐了十九个小时，孩子趴窗口数电线杆。天安门前拍了张合影。"),
        (jianguo, "1990 年照全家福", "episodic", "1990-02-14", 6,
         "照相馆在鼓楼边上，一家人穿了新衣服，摄影师让笑，我笑得很僵。"),
        (jianguo, "1996 年从老院搬进楼房", "episodic", "1996-05-01", 5,
         "老院里那棵石榴树没舍得砍，托给邻居照看，每年还送我一兜石榴。"),
        (jianguo, "1998 年抗洪守厂", "procedural", "1998-08-05", 4,
         "在大堤上扛了七天沙袋，回家睡了整整一天，醒来第一句话问水退了没。"),
        (jianguo, "2003 年退休", "semantic", "2003-12-31", 4,
         "在厂里干了四十五年，退休那天把工具箱擦干净，留给了徒弟。"),
        (jianguo, "2010 年金婚", "emotional", "2012-10-16", 9,
         "五十年，孩子们订了个蛋糕，她嫌浪费，转头把最大一块给了我。"),
        (jianguo, "2015 年学会用微信发语音", "episodic", "2015-11-20", 6,
         "孙子教了三遍，第一次成功发出去，是句'饭吃了没'，全家笑了一晚上。"),
        (jianguo, "2020 年整理老照片", "procedural", "2020-04-12", 3,
         "一箱底片按年份分好，背面用铅笔写上人名和年月，怕以后没人认得。"),
        (jianguo, "2024 年最后一次生日", "emotional", "2024-03-12", 8,
         "一大家子围在桌边，他吃了两口长寿面，说想听孙子讲讲现在的工作。"),
        (xiulan, "每天给老伴留一碗汤", "emotional", "2023-01-01", 8,
         "不管多晚，锅里总温着一碗汤，她说这是家里的规矩。"),
        (xiulan, "会做十二道拿手菜", "procedural", "1980-01-01", 4,
         "红烧肉要先焯水再炒糖色，火候差一点味道就不对。"),
        (xiulan, "把结婚时的蓝布褂子留了六十年", "emotional", "2022-05-01", 7,
         "叠得整整齐齐放在樟木箱最底下，说等她走了给孙女看。"),
        (zhangwei, "父亲的工具箱", "episodic", "2024-11-05", 7,
         "父亲走后我在库房找到他的工具箱，扳手按大小排好，最上面放着我的照片。"),
        (zhangwei, "决定把父亲的故事留下来", "value", "2024-11-10", 9,
         "与其每年清明哭一场，不如让他的判断和语气能继续陪我们做决定。"),
        (xiaoman, "爷爷教我骑自行车", "episodic", "2004-06-01", 6,
         "在胡同口那棵槐树下，他在后面扶着，我一回头发现他早就松手了。"),
        (xiaoman, "第一次听爷爷讲钢厂", "episodic", "2016-02-10", 5,
         "他说钢水出炉是橙白色的，比太阳还亮，说要带我去看，后来没成行。"),
    ]
    for uid, title, mtype, when, importance, summary in MEMORIES:
        core.add_memory(conn, uid, title, memory_type=mtype, event_time=when,
                        content_summary=summary, importance=importance)
    print(f"记忆: {len(MEMORIES)} 条")

    # ---------------- 人格 ----------------
    persona.design_persona(
        conn, jianguo, ["念旧", "嘴硬心软", "节俭"],
        style="短句，少用形容词", taboo="葬礼细节,母亲的遗物",
        values_summary="家庭优先，不欠人情，不麻烦别人",
        voice_note="低沉，语速偏慢")
    persona.design_persona(
        conn, xiulan, ["爱笑", "爱张罗", "心直口快"],
        style="话多，爱用反问", taboo="",
        values_summary="一家人齐齐整整最重要",
        voice_note="清亮，尾音上扬")
    persona.design_persona(conn, zhangwei, ["务实", "话少"])
    print("人格: 3 人")

    # ---------------- 能力设计 ----------------
    agent_design.design_agent(
        conn, jianguo,
        ["memory", "creative", "legacy", "migration", "continuity", "knowledge"],
        display_name="张建国的记忆体",
        principles="家庭优先；不替子女做财务决定；涉及医疗只给建议不下结论")
    agent_design.design_agent(conn, zhangwei, ["memory", "creative", "legacy"],
                              display_name="张伟的记忆体", principles="先查证再开口")
    print("能力设计: 2 份")

    # ---------------- 访问策略 ----------------
    api.api_add_policy(conn, jianguo, jianguo, "memory", "direct_family", "read")
    api.api_add_policy(conn, jianguo, jianguo, "memory", "inheritor", "read")
    api.api_add_policy(conn, jianguo, jianguo, "relation", "direct_family", "read")
    print("访问策略: 3 条")

    # ---------------- 载体 / 副本 / 迁移 ----------------
    local_uid = migration.register_carrier(conn, "local", "D:/PMM/local-store", "standard")
    cloud_uid = migration.register_carrier(conn, "cloud", "阿里云 OSS 华东1", "high")
    local_id = conn.execute("SELECT id FROM carrier WHERE carrier_uid=?", (local_uid,)).fetchone()[0]
    cloud_id = conn.execute("SELECT id FROM carrier WHERE carrier_uid=?", (cloud_uid,)).fetchone()[0]
    migration.create_replica(conn, jianguo, local_id, "full")
    migration.create_replica(conn, jianguo, cloud_id, "full")
    migration.migrate(conn, jianguo, cloud_id, from_carrier_id=local_id)
    print(f"载体: local={local_id} cloud={cloud_id}，已各建副本并迁移到云端")

    # ---------------- 授权文件 ----------------
    doc1 = legacy.add_document(conn, jianguo, "will", signed_by="张建国",
                               effective_at="2024-11-02")
    doc2 = legacy.add_document(conn, jianguo, "pre_death", signed_by="张建国",
                               effective_at="2024-11-02")
    print(f"授权文件: 遗嘱={doc1} 预嘱={doc2}")

    # ---------------- 创作（会走四道检查） ----------------
    r1 = creative_agent.run_creative_task(conn, jianguo, "family_story",
                                          requester=jianguo, auto_publish=True)
    r2 = creative_agent.run_creative_task(conn, jianguo, "genealogy", requester=zhangwei)
    print(f"创作: {r1['output_uid']}（发布={r1['publish_status']}） "
          f"{r2['output_uid']}（发布={r2['publish_status']}）")

    # ---------------- 贡献 ----------------
    entry = contribution.record_contribution(
        conn, jianguo, "family", "家族史", task_value=10.0,
        beneficiary_id=zhangwei, evidence={"output_uid": r1["output_uid"]})
    contribution.confirm_contribution(conn, entry, zhangwei, note="内容属实，已核对")
    print(f"贡献: {entry} 已由张伟确认，家庭分入账")

    # ---------------- 世界网 ----------------
    card = world_index.publish_card(conn, jianguo, authorization_status="restricted")
    print(f"世界网卡片: {card}")

    # ---------------- 会话与信号 ----------------
    sessions.record_session(
        conn, jianguo, "帮我找全家福，并生成一份家谱", "plan", "ok",
        [{"role": "用户", "text": "帮我找全家福，并生成一份家谱"},
         {"role": "智能体", "text": "已检索到 1990 年全家福，并生成家谱草稿。"}],
        summary="检索全家福 + 家谱草稿")
    signals.send(conn, jianguo, "cli", "handoff",
                 {"task": "把父亲的故事整理成一封给孙子的信"}, to_uid="ui", ttl=86400)
    signals.send(conn, jianguo, "system", "alert",
                 {"level": "info", "text": "示例数据已就绪"}, ttl=86400)

    # ---------------- 等级与身后状态 ----------------
    api.api_set_level(conn, jianguo, run_level="L3", eternal_status="E1", actor=jianguo)
    api.api_mark_death(conn, jianguo, "2024-11-02", reason="寿终正寝", actor=zhangwei)
    print("等级: L3 / E1；已标记追思（memorial）")

    # ---------------- 收尾：落盘并校验 ----------------
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    ok = audit.verify_chain(conn)
    counts = {}
    for table in ("person_subject", "memory_item", "person_relation",
                  "persona_profile", "agent_design", "authorization_document",
                  "creative_output", "contribution_ledger", "agent_signal"):
        counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    conn.close()
    for suffix in ("-wal", "-shm"):
        p = Path(str(TARGET) + suffix)
        if p.exists():
            p.unlink()

    print()
    print("审计链:", ok)
    print("行数:", counts)
    print(f"完成: {TARGET}（{TARGET.stat().st_size // 1024} KB）")
    return 0 if ok.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
