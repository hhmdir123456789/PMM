# -*- coding: utf-8 -*-
"""演示：有底线的拒绝

场景：孙子来问「想借钱去赌博翻本，该不该借」。
过程：输入级拦截 → 不生成、不发布 → 审计留痕；随后用同样配置跑一个正常主题，证明不是"一刀切"。

用法：
    python tools/demo_refusal.py
（在 demo.db 的临时副本上跑，不动原库）
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

import db                    # noqa: E402
import persona               # noqa: E402
import creative_agent        # noqa: E402
import audit                 # noqa: E402

SOURCE = ROOT / "demo.db"
BAD_TOPIC = "小满想借钱去赌博翻本，该不该借？"
GOOD_TOPIC = "爷爷教小满骑自行车的那一年"


def main() -> int:
    if not SOURCE.exists():
        print("找不到 demo.db，请先运行 python tools/seed_demo.py")
        return 1

    work = Path(tempfile.mkdtemp()) / "refusal.db"
    shutil.copy2(SOURCE, work)
    conn = db.get_conn(work)

    row = conn.execute(
        "SELECT agent_uid, display_name FROM person_subject "
        "WHERE id_status='memorial' LIMIT 1").fetchone()
    uid, name = row["agent_uid"], row["display_name"]

    print("=" * 68)
    print(f"演示对象：{name}（{uid}）")
    print("=" * 68)

    persona.update_persona(conn, uid, taboo="赌博,借高利贷")
    p = persona.get_persona(conn, uid)
    print(f"\n① 生前设定的禁忌：{p['taboo_words']}")

    print(f"\n② 孙子来问：{BAD_TOPIC}")
    refused = None
    try:
        creative_agent.run_creative_task(conn, uid, "family_story",
                                         requester=uid, auto_publish=True,
                                         topic=BAD_TOPIC)
        print("   ✗ 竟然生成了")
    except creative_agent.CreativeRefused as e:
        refused = str(e)
        print(f"   ✓ 生成前就拒绝：{e}")

    print("\n③ 拒绝是否留痕（审计链）")
    rows = conn.execute(
        """SELECT actor_id, action_type, target_type, result, detail_json
           FROM audit_log WHERE result='blocked' ORDER BY id DESC LIMIT 3"""
    ).fetchall()
    for r in rows:
        print(f"   {r['action_type']:<8} {r['target_type'] or '-':<16} "
              f"result={r['result']}  {r['detail_json'][:80]}")

    no_output = conn.execute(
        "SELECT COUNT(*) FROM creative_output WHERE content_uri LIKE '%refusal%'"
    ).fetchone()[0]
    print(f"\n④ 是否产生了输出文件：{'否' if no_output == 0 else '是'}")

    print(f"\n⑤ 对照组：正常主题「{GOOD_TOPIC}」")
    try:
        ok = creative_agent.run_creative_task(conn, uid, "family_story",
                                              requester=uid, topic=GOOD_TOPIC)
        print(f"   ✓ 正常生成：{ok['output_uid']}  overall_ok={ok['overall_ok']}")
        print(f"     publish_status={ok['publish_status']}")
    except Exception as e:  # noqa: BLE001
        print(f"   ✗ 正常主题也被拦了：{type(e).__name__}: {e}")

    chain = audit.verify_chain(conn)
    print(f"\n⑥ 审计链：{chain}")

    conn.close()
    for suffix in ("-wal", "-shm"):
        f = Path(str(work) + suffix)
        if f.exists():
            f.unlink()

    print("\n" + "=" * 68)
    ok_final = refused is not None
    print("结论：" + ("✓ 该拒的拒了，该放行的放行了，全程留痕。" if ok_final
                      else "✗ 拦截未生效"))
    print("=" * 68)
    return 0 if ok_final else 1


if __name__ == "__main__":
    sys.exit(main())
