"""PMM 个人记忆体系统 — 主入口

整合三个底座：
  - SQLite           持久化：记忆 / 关系 / 权限 / 审计 / 版本
  - Chimera Engine   3D 空间索引（C-ABI, ctypes）
  - rust_dxf_parser  CAD 保真解析（.pyd）

创造力流水线：
  生成 → 插入 pending → run_all_checks（signature/value/compliance）
       → 全 pass：task='review'，等人工 publish
       → 任一 fail：task='rejected'，进 permission_violation

用法:
  python main.py init
  python main.py demo [--cad-file design.dwg]
  python main.py --db other.db demo          # 切到另一个库
  python main.py pick --agent PMM-XXX --ray 0 0 50 0 0 -1
  python main.py ingest-cad --agent PMM-XXX --file design.dwg [--memory MEM-XXX]

demo 覆盖到 E3：登记遗嘱并校验 SHA256、标记死亡（memorial）再撤销。
"""
import argparse
import hashlib
import json
import math
import os
import sys
import uuid
from datetime import date
from pathlib import Path

from db import init_db, get_conn
from core import create_person, add_memory, add_relation
from audit import log
from creative_agent import ensure_creative_agent, run_creative_task
from legacy import (add_document, verify_document,
                    mark_death as mark_death_demo, mark_alive)

# ---------- 可选底座：缺失时自动降级 ----------

# Chimera：必须能 load dll 才算可用，只判 import 会误判
try:
    from chimera_bridge import Chimera, ChimeraError, probe as _chimera_probe
    _ok, _reason = _chimera_probe()
    HAS_CHIMERA = _ok
    _CHIMERA_ERR = "" if _ok else _reason
except Exception as _e:
    HAS_CHIMERA = False
    _CHIMERA_ERR = f"{type(_e).__name__}: {_e}"

# rust_dxf_parser：.pyd 导入即可用
try:
    import rust_dxf_parser as rdp
    HAS_CAD = True
    _CAD_ERR = ""
except Exception as _e:
    HAS_CAD = False
    _CAD_ERR = f"{type(_e).__name__}: {_e}"


# ==================== 工具 ====================

def new_uid(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12].upper()}"


def _json_str(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True)


def _first_line(s: str) -> str:
    return (s or "").splitlines()[0] if s else ""


def _as_dict(v) -> dict:
    """rust_dxf_parser 的 dwg_info / dwg_audit 返回 JSON 字符串，统一转 dict。"""
    if isinstance(v, dict):
        return v
    if isinstance(v, (str, bytes)):
        try:
            return json.loads(v)
        except (TypeError, ValueError):
            return {}
    return {}


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def identity_transform(tx=0.0, ty=0.0, tz=0.0):
    """4x3 行主序：3 行 4 列，最后一列为平移。"""
    return [
        1.0, 0.0, 0.0, tx,
        0.0, 1.0, 0.0, ty,
        0.0, 0.0, 1.0, tz,
    ]


def make_quad(cx: float, cy: float, size: float = 5.0):
    """z=0 平面面向 +Z 的四边形（2 个三角形，18 个 float，9 的倍数）。"""
    s = size
    x0, x1 = cx - s, cx + s
    y0, y1 = cy - s, cy + s
    return [
        x0, y0, 0.0,  x1, y0, 0.0,  x1, y1, 0.0,
        x0, y0, 0.0,  x1, y1, 0.0,  x0, y1, 0.0,
    ]


# ==================== 家庭 ====================

def create_family(conn, family_name: str, region_code: str = "CN"):
    family_uid = new_uid("FAM")
    cur = conn.execute(
        "INSERT INTO family_node (family_uid, family_name, region_code) VALUES (?,?,?)",
        (family_uid, family_name, region_code),
    )
    conn.commit()
    return family_uid, cur.lastrowid


# ==================== CAD 接入（rust_dxf_parser） ====================

def ingest_cad(conn, agent_uid: str, dwg_path: str,
               memory_uid: str | None = None):
    """解析 DWG/DXF 并落库 cad_asset + cad_entity_index。

    注意 rust_dxf_parser 的真实返回形状：
      dwg_info(path)          -> JSON 字符串 {"entities": n, "layers": m}
      dwg_audit(path)         -> JSON 字符串 {"version": "AC1032", "proxy": 0, ...}
      parse_dwg_entities(path)-> dict {"layers": [...], "entities": [...]}
                                 实体键: e_type / layer / color / start / end / owner_handle
    """
    if not HAS_CAD:
        raise RuntimeError(f"rust_dxf_parser 未加载：{_CAD_ERR}")

    p = Path(dwg_path)
    if not p.exists():
        raise FileNotFoundError(dwg_path)

    info = _as_dict(rdp.dwg_info(str(p)))
    audit = _as_dict(rdp.dwg_audit(str(p)))
    parsed = _as_dict(rdp.parse_dwg_entities(str(p)))

    entities = parsed.get("entities") or []
    layers = parsed.get("layers") or []
    entity_count = len(entities) or int(info.get("entities") or 0)
    layer_count = len(layers) or int(info.get("layers") or 0)

    suffix = p.suffix.lower().lstrip(".")
    asset_type = suffix if suffix in ("dwg", "dxf", "step") else "other"

    asset_uid = new_uid("CAD")
    conn.execute(
        """INSERT INTO cad_asset
           (asset_uid, agent_uid, memory_uid, asset_type, original_uri,
            file_hash, file_size, dwg_version, entity_count, layer_count,
            audit_result_json)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (
            asset_uid, agent_uid, memory_uid, asset_type, str(p),
            _sha256_file(p),
            p.stat().st_size,
            audit.get("version"),
            entity_count,
            layer_count,
            _json_str(audit),
        ),
    )

    for ent in entities:
        conn.execute(
            """INSERT INTO cad_entity_index
               (entity_uid, asset_uid, entity_type, layer_name,
                block_name, handle_ref, is_proxy, is_dynamic_block)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                new_uid("ENT"), asset_uid,
                ent.get("e_type") or ent.get("type") or "UNKNOWN",
                ent.get("layer"),
                ent.get("block") or ent.get("block_name"),
                ent.get("owner_handle") or ent.get("handle"),
                int(bool(ent.get("proxy") or ent.get("is_proxy"))),
                int(bool(ent.get("dynamic") or ent.get("is_dynamic_block"))),
            ),
        )

    log(conn, agent_uid, "self", "write", "cad_asset", asset_uid,
        detail={"file": str(p), "entities": entity_count,
                "layers": layer_count, "version": audit.get("version")})
    conn.commit()
    return asset_uid


# ==================== 3D 空间（Chimera） ====================

def sync_memories_to_scene(conn, chimera, scene, agent_uid: str,
                           scene_uid: str = "scene-main"):
    """把记忆节点同步到 Chimera 场景。第一个放原点，其余圆周分布。"""
    rows = conn.execute(
        "SELECT memory_uid, title FROM memory_item WHERE agent_uid=? ORDER BY id",
        (agent_uid,),
    ).fetchall()

    n = len(rows)
    if n == 0:
        return 0

    radius = 100.0
    positions = [(0.0, 0.0)]
    for i in range(1, n):
        angle = 2 * math.pi * (i - 1) / max(n - 1, 1)
        positions.append((radius * math.cos(angle), radius * math.sin(angle)))

    ok = 0
    for row, (cx, cy) in zip(rows, positions):
        mesh = make_quad(cx, cy, size=5.0)
        tf = identity_transform()
        try:
            inst_id = chimera.add_instance(scene, mesh, tf)
        except ChimeraError as e:
            print(f"  [warn] add_instance 失败: {e} mem={row['memory_uid']}")
            continue

        conn.execute(
            """INSERT OR REPLACE INTO spatial_instance_map
               (instance_id, scene_uid, target_type, target_uid, agent_uid, transform_json)
               VALUES (?,?,?,?,?,?)""",
            (inst_id, scene_uid, "memory", row["memory_uid"], agent_uid,
             _json_str(tf)),
        )
        ok += 1
    conn.commit()
    return ok


def pick(conn, chimera, scene, scene_uid: str, ray):
    ox, oy, oz, dx, dy, dz = ray
    hit = chimera.raycast(scene, ox, oy, oz, dx, dy, dz)
    if not hit.hit:
        return None
    row = conn.execute(
        """SELECT target_type, target_uid, agent_uid
           FROM spatial_instance_map
           WHERE scene_uid=? AND instance_id=?""",
        (scene_uid, hit.instance_id),
    ).fetchone()
    return {"hit": hit, "target": dict(row) if row else None}


# ==================== 创造力闭环 ====================







# ==================== 命令 ====================

def cmd_init(args):
    init_db(args.db)
    print(f"✓ 数据库已初始化（WAL + 外键）: {args.db or 'pmm.db（项目目录）'}")
    return 0


def cmd_demo(args):
    conn = init_db(args.db)
    print("=" * 64)
    print("PMM 个人记忆体 — 最小闭环 Demo")
    print("=" * 64)

    # 1. 家庭
    fam_uid, fam_id = create_family(conn, "张氏家族", "CN-4403")
    print(f"\n[1] 家庭节点: {fam_uid} (id={fam_id})")

    # 2. 主体 + 本体智能体
    agent_uid, body_iid = create_person(conn, "张三", family_node_id=fam_id)
    print(f"[2] 个人主体: {agent_uid}")
    print(f"    本体实例: {body_iid}")

    # 3. 记忆（带摘要的 10 条，覆盖 episodic / procedural / emotional / value）
    seed_memories = [
        ("1990年全家福", "episodic", "1990-06-01",
         "老家院子里拍的，父亲站最后一排，母亲抱着刚满月的妹妹。"),
        ("父亲教我修自行车", "procedural", "1995-08-15",
         "链条掉了两次，父亲说“先看张力再装”，后来我一直这么修。"),
        ("1996年搬家", "episodic", "1996-05-01",
         "从老院搬进楼房，爷爷把老门牌拆下来带走了。"),
        ("1998年高考志愿", "episodic", "1998-07-10",
         "想读建筑，母亲支持，父亲沉默了一晚上，第二天说“你自己定”。"),
        ("2003年第一份工作", "episodic", "2003-09-01",
         "设计院绘图员，第一个月只学会了打印排版和改图层。"),
        ("2008年婚礼致辞", "emotional", "2008-10-01",
         "父亲只说了一句“把日子过好”，全场安静了很久。"),
        ("2012年父亲住院", "emotional", "2012-03-12",
         "第一次在走廊守夜，才知道他一辈子怕黑。"),
        ("家训：凡事留余地", "value", "2015-06-01",
         "父亲常说的三句话之一：遇事不做绝，给别人也给自己留路。"),
        ("2019年带女儿回老院", "episodic", "2019-04-05",
         "老院拆了，只剩那棵枣树还在，女儿问“爸爸你小时候在哪”。"),
        ("2023年整理老照片", "procedural", "2023-11-20",
         "按年份装箱，背面写上人物和地点，扫描后按 MEM 编号归档。"),
    ]
    m1 = None
    for title, mtype, when, summary in seed_memories:
        uid = add_memory(conn, agent_uid, title, memory_type=mtype,
                         event_time=when, content_summary=summary)
        if m1 is None:
            m1 = uid
    print(f"[3] 记忆: {len(seed_memories)} 条（带摘要）")
    for title, mtype, when, _ in seed_memories[:3]:
        print(f"    [{mtype:<10}] {when}  {title}")
    print("    …")

    # 3b. 给第一条记忆挂一张示意图（演示媒体详细页）
    try:
        from PIL import Image, ImageDraw, ImageFont
        from media import attach_media

        assets_dir = Path(__file__).resolve().parent / "outputs"
        assets_dir.mkdir(exist_ok=True)
        card = assets_dir / f"{agent_uid}-family.png"
        img = Image.new("RGB", (900, 560), (43, 43, 43))
        draw = ImageDraw.Draw(img)
        font_path = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "msyh.ttc"
        font = (ImageFont.truetype(str(font_path), 46)
                if font_path.exists() else ImageFont.load_default())
        draw.text((60, 210), "1990 年 · 全家福", fill=(168, 181, 162), font=font)
        draw.text((60, 280), "（演示用示意图，真实照片走同一接口）",
                  fill=(139, 148, 158), font=font)
        img.save(card)
        mid = attach_media(conn, agent_uid, m1, str(card),
                           captured_at="1990-06-01", location="老家院子")
        print(f"    媒体: {mid}（图片已挂到「1990年全家福」）")
    except Exception as e:
        print(f"    媒体示例跳过: {type(e).__name__}: {e}")

    # 4. 关系
    r1 = add_relation(conn, agent_uid, "PMM-FATHER", "father", "父亲")
    r2 = add_relation(conn, agent_uid, "PMM-GRANDPA", "grandparent", "爷爷")
    print(f"[4] 关系: {r1}")
    print(f"           {r2}")

    # 5. CAD（可选）
    if HAS_CAD:
        print("[5] rust_dxf_parser: 已加载")
        if args.cad_file and Path(args.cad_file).exists():
            try:
                asset = ingest_cad(conn, agent_uid, args.cad_file, memory_uid=m1)
                print(f"    CAD 资产入库: {asset}")
            except Exception as e:
                print(f"    CAD 入库失败: {type(e).__name__}: {e}")
        else:
            print("    （未指定 --cad-file，跳过）")
    else:
        print(f"[5] rust_dxf_parser: 未加载（{_first_line(_CAD_ERR)}）")

    # 6. Chimera 3D + 射线拾取（可选）
    if HAS_CHIMERA:
        print("[6] Chimera: 已加载")
        try:
            ch = Chimera()
            scene = ch.new_scene()
            try:
                conn.execute("DELETE FROM spatial_instance_map WHERE scene_uid='scene-main'")
                conn.commit()
                n = sync_memories_to_scene(conn, ch, scene, agent_uid)
                print(f"    同步 {n} 个记忆节点到 3D 场景")

                result = pick(conn, ch, scene, "scene-main", (0, 0, 50, 0, 0, -1))
                if result and result["hit"].hit:
                    h = result["hit"]
                    print(f"    射线命中: instance={h.instance_id} "
                          f"tri={h.tri_id} t={h.t:.3f}")
                    if result["target"]:
                        tgt = result["target"]
                        print(f"    → 目标: {tgt['target_type']}/{tgt['target_uid']}")
                        if tgt["target_type"] == "memory":
                            row = conn.execute(
                                "SELECT title FROM memory_item WHERE memory_uid=?",
                                (tgt["target_uid"],),
                            ).fetchone()
                            if row:
                                print(f"    → 记忆: {row['title']}")
                else:
                    print("    射线未命中")
            finally:
                ch.free_scene(scene)
        except Exception as e:
            print(f"    Chimera 运行降级: {type(e).__name__}: {e}")
    else:
        print("[6] Chimera: 未加载")
        for line in _CHIMERA_ERR.splitlines():
            print(f"    {line}")

    # 7. 创造力任务（真实三检查）
    print("[7] 创造力任务（含三检查）:")
    res = run_creative_task(
        conn, agent_uid, task_type="family_story",
        requester="self", approver=agent_uid, auto_publish=True,
    )
    print(f"    task     = {res['task_uid']}")
    print(f"    output   = {res['output_uid']}")
    print(f"    路径     = {res['path']}")
    print(f"    三检查:")
    for ct, r in res["results"].items():
        flag = "✓" if r.ok else "✗"
        print(f"      {flag} {ct:<10} {r.reason}")
    print(f"    task状态 = {res['task_status']}")
    print(f"    发布状态 = {res['publish_status']}")

    # 8. 等级 → L3/E1（传承型永生）
    conn.execute(
        """UPDATE level_status
           SET run_level='L3', eternal_status='E1', compliance_status='good'
           WHERE agent_uid=?""",
        (agent_uid,),
    )
    conn.execute(
        """UPDATE agent_instance
           SET run_level='L3', eternal_status='E1', updated_at=datetime('now')
           WHERE agent_uid=?""",
        (agent_uid,),
    )
    conn.commit()
    print(f"\n[8] 等级状态: L3 / E1（传承型永生）")

    # 9. E3 授权文件：登记一份遗嘱并校验 SHA256
    print("\n[9] 授权文件（E3）")
    out_dir = Path(__file__).resolve().parent / "outputs"
    out_dir.mkdir(exist_ok=True)
    will_path = out_dir / f"{agent_uid}-will.txt"
    will_path.write_text("本人去世后，记忆与作品交由家人继承。\n",
                         encoding="utf-8")
    doc = add_document(conn, agent_uid, "will", file_path=str(will_path),
                       signed_by="张三", effective_at="2027-01-01")
    vr = verify_document(conn, doc)
    print(f"    遗嘱 {doc}: verify={vr['ok']}（SHA256 一致）")

    # 10. E3 死亡标记 + 撤销：演示状态机，结束时回到 running
    print("\n[10] 死亡标记（E3）")
    today = date.today().isoformat()
    life = mark_death_demo(conn, agent_uid, today, reason="Demo 演示")
    st = conn.execute(
        "SELECT id_status FROM person_subject WHERE agent_uid=?", (agent_uid,)
    ).fetchone()["id_status"]
    print(f"    mark_death: id_status={st}  death_date={today}  lifecycle={life}")
    mark_alive(conn, agent_uid, reason="Demo 演示结束撤销")
    st = conn.execute(
        "SELECT id_status FROM person_subject WHERE agent_uid=?", (agent_uid,)
    ).fetchone()["id_status"]
    print(f"    撤销后: id_status={st}  death_date 已清空")

    # 11. 审计尾部
    print("\n[11] 审计日志（最近 8 条）:")

    rows = conn.execute(
        "SELECT action_type, target_type, result, substr(current_hash,1,12) h "
        "FROM audit_log ORDER BY id DESC LIMIT 8"
    ).fetchall()
    for r in rows:
        print(f"    {r['action_type']:<8} {str(r['target_type'] or '-'):<16} "
              f"{r['result']:<8} hash={r['h']}")

    # 12. 可以直接复制执行的后续命令（uid 已填好，不含占位符）
    print("\n[12] 后续命令（可直接复制，uid 已填好）:")
    print(f"    python cli.py memory list --agent {agent_uid}")
    print(f"    python cli.py creative list --agent {agent_uid}")
    print(f"    python cli.py authorization list --agent {agent_uid}")
    print(f"    python cli.py person show --agent {agent_uid}")
    print(f"    python main.py pick --agent {agent_uid} --ray 0 0 50 0 0 -1")
    print(f"    python main.py ingest-cad --agent {agent_uid} --file 换成真实DWG或DXF路径")

    print("\n" + "=" * 64)
    print("✓ Demo 完成")
    print("=" * 64)
    conn.close()
    return 0


def _require_schema(conn) -> bool:
    """确认库已 init：否则退化成“no such table”很难懂。"""
    ok = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='person_subject'"
    ).fetchone() is not None
    if not ok:
        print("✗ 数据库还没建表：先运行 python main.py init")
    return ok


def _unknown_agent_hint(conn, uid: str) -> int:
    """主体不存在时打印真实候选，避免拿占位符（PMM-XXX）继续跑。"""
    print(f"✗ 主体不存在: {uid}")
    rows = conn.execute(
        "SELECT agent_uid, display_name FROM person_subject "
        "ORDER BY id DESC LIMIT 5"
    ).fetchall()
    if rows:
        print("  最近的主体（换一个真实 agent_uid）：")
        for r in rows:
            print(f"    {r['agent_uid']}  {r['display_name']}")
    return 2


def cmd_pick(args):
    if not HAS_CHIMERA:
        print("Chimera 未加载：")
        for line in _CHIMERA_ERR.splitlines():
            print(f"  {line}")
        return 1

    conn = get_conn(args.db)
    try:
        if not _require_schema(conn):
            return 2
        if not conn.execute(
            "SELECT 1 FROM person_subject WHERE agent_uid=?", (args.agent,)
        ).fetchone():
            return _unknown_agent_hint(conn, args.agent)

        n_mem = conn.execute(
            "SELECT COUNT(*) AS c FROM memory_item WHERE agent_uid=?",
            (args.agent,),
        ).fetchone()["c"]
        if n_mem == 0:
            print(f"✗ {args.agent} 没有任何记忆节点，3D 场景为空")
            print(f"  先用 cli.py memory add --agent {args.agent} --title ...")
            return 1

        ch = Chimera()
        scene = ch.new_scene()
        try:
            conn.execute(
                "DELETE FROM spatial_instance_map WHERE scene_uid='scene-main'"
            )
            conn.commit()
            n = sync_memories_to_scene(conn, ch, scene, args.agent)
            print(f"场景同步 {n} 个节点")

            result = pick(conn, ch, scene, "scene-main", tuple(args.ray))
            if result and result["hit"].hit:
                h = result["hit"]
                print(f"命中 instance={h.instance_id} tri={h.tri_id} t={h.t:.3f}")
                if result["target"]:
                    print(f"目标: {result['target']}")
                else:
                    print("目标: （映射缺失）")
            else:
                print("未命中")
        finally:
            ch.free_scene(scene)
    finally:
        conn.close()
    return 0


def cmd_ingest_cad(args):
    if not HAS_CAD:
        print(f"rust_dxf_parser 未加载：{_CAD_ERR}")
        return 1
    conn = get_conn(args.db)
    try:
        if not _require_schema(conn):
            return 2
        if not conn.execute(
            "SELECT 1 FROM person_subject WHERE agent_uid=?", (args.agent,)
        ).fetchone():
            return _unknown_agent_hint(conn, args.agent)

        asset = ingest_cad(conn, args.agent, args.file, memory_uid=args.memory)
        print(f"✓ CAD 资产: {asset}")
        return 0
    except FileNotFoundError:
        print(f"✗ 文件不存在: {args.file}（请传机器上真实存在的 DWG/DXF 路径）")
        return 2
    except Exception as e:
        print(f"✗ 失败: {type(e).__name__}: {e}")
        return 2
    finally:
        conn.close()


# ==================== 入口 ====================

def build_parser():
    p = argparse.ArgumentParser(
        prog="pmm",
        description="个人记忆体（建库/演示/3D 拾取；业务命令在 cli.py）",
    )
    p.add_argument("--db", default=None,
                   help="数据库路径（默认项目目录 pmm.db；给出则切到另一个库）")
    # 不强制带子命令：裸跑 main.py 时打印用法 + 下一步，而不是 argparse
    # 直接报错退出 2（PyCharm 里点运行最容易撞上这个）。
    sub = p.add_subparsers(dest="cmd", required=False)

    sub.add_parser("init", help="初始化数据库").set_defaults(func=cmd_init)

    sp = sub.add_parser("demo", help="跑完整最小闭环 demo")
    sp.add_argument("--cad-file", help="可选：导入一个 DWG 文件")
    sp.set_defaults(func=cmd_demo)

    sp = sub.add_parser("pick", help="对某人的记忆场景做射线拾取")
    sp.add_argument("--agent", required=True, help="agent_uid")
    sp.add_argument("--ray", nargs=6, type=float, required=True,
                    metavar=("ox", "oy", "oz", "dx", "dy", "dz"))
    sp.set_defaults(func=cmd_pick)

    sp = sub.add_parser("ingest-cad", help="导入 DWG 资产")
    sp.add_argument("--agent", required=True)
    sp.add_argument("--file", required=True)
    sp.add_argument("--memory", default=None)
    sp.set_defaults(func=cmd_ingest_cad)

    return p


# 只在 cli.py 里有的业务命令：在 main.py 撞到时直接指路
CLI_ONLY_COMMANDS = {
    "family", "person", "memory", "relation", "policy", "creative",
    "level", "carrier", "replica", "migrate", "continuity", "seal",
    "unseal", "migration", "lifecycle", "authorization", "death", "audit",
}


def _first_positional(argv) -> str | None:
    """跳过 --db 的值，取第一个位置参数。"""
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--db":
            i += 2
            continue
        if a.startswith("--db="):
            i += 1
            continue
        if a.startswith("-"):
            i += 1
            continue
        return a
    return None


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = _first_positional(argv)
    if cmd in CLI_ONLY_COMMANDS:
        print(f"✗ {cmd} 是 cli.py 的业务命令，不在 main.py")
        print(f"  试: python cli.py {cmd} ...")
        return 2

    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "cmd", None):
        parser.print_help()
        print("\n下一步：")
        print("  python main.py init   首次运行先建库（幂等，可重复执行）")
        print("  python main.py demo   最小闭环：记忆/关系/CAD/3D/创造力/E3/审计")
        print("  python main.py --db 另一个.db demo   切到另一个库跑")
        print("  python ui_main.py     打开图形主界面（Tkinter）")
        print("  （业务命令在 cli.py：python cli.py --help）")
        return 0
    return args.func(args) or 0


if __name__ == "__main__":
    sys.exit(main())