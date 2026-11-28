"""PMM 命令行 —— 面向用户的统一入口

所有命令都走 api.py 的权限装闸，不做裸调。

用法:
  python cli.py --help
  python cli.py family create --name "张氏家族"
  python cli.py person create --name "张三" --family 1
  python cli.py memory add --agent PMM-XXX --title "1990年全家福"
  python cli.py memory list --agent PMM-XXX [--type episodic]
  python cli.py relation add --agent PMM-XXX --related PMM-YYY --type father --label 父亲
  python cli.py policy add --agent PMM-XXX --resource memory --role direct_family --perm read
  python cli.py creative run --agent PMM-XXX --type family_story [--publish]
  python cli.py creative publish --agent PMM-XXX --output OUT-XXX
  python cli.py creative revoke --agent PMM-XXX --output OUT-XXX
  python cli.py level set --agent PMM-XXX --run-level L3 --eternal E1
  python cli.py carrier add --type local --location "D:/pmm-store" --encryption high
  python cli.py carrier list
  python cli.py replica create --agent PMM-XXX --carrier 1
  python cli.py replica verify --replica REP-XXX
  python cli.py migrate --agent PMM-XXX --to 2
  python cli.py migrate --rollback-last --agent PMM-XXX
  python cli.py migrate --rollback MIG-XXX
  python cli.py continuity --agent PMM-XXX
  python cli.py seal --agent PMM-XXX --reason "..."
  python cli.py unseal --agent PMM-XXX
  python cli.py migration list --agent PMM-XXX
  python cli.py lifecycle list --agent PMM-XXX
  python cli.py authorization add --agent PMM-XXX --type will --file D:/docs/will.pdf
  python cli.py authorization add --agent PMM-XXX --type resource_agreement --expires-at 2026-12-31
  python cli.py authorization list --agent PMM-XXX
  python cli.py authorization verify --doc AD-XXX
  python cli.py authorization expire [--agent PMM-XXX] [--as-of 2026-12-31] [--apply]
  python cli.py death mark --agent PMM-XXX --date 2026-11-25
  python cli.py death unmark --agent PMM-XXX
  python cli.py agent tools
  python cli.py agent plan --agent PMM-XXX --goal "帮我找全家福"
  python cli.py agent run  --agent PMM-XXX --goal "帮我找全家福"
  python cli.py agent kernel --agent PMM-XXX
  python cli.py agent instances --agent PMM-XXX
  python cli.py agent catalog
  python cli.py agent design --agent PMM-XXX --abilities memory,creative
  python cli.py agent experience --agent PMM-XXX
  python cli.py agent bio --agent PMM-XXX --goal "帮我找全家福，并生成一份家谱"
  python cli.py agent gate --agent PMM-XXX
  python cli.py agent proxy --agent PMM-XXX --question "老家在哪"
  python cli.py knowledge search --query "老照片怎么整理"
  python cli.py knowledge grow --agent PMM-XXX --uid k-x --tags "标签" --text "规则"
  python cli.py agent growth --agent PMM-XXX
  python cli.py agent manifest --agent PMM-XXX
  python cli.py agent propose --agent PMM-XXX [--apply]
  python cli.py agent pack --agent PMM-XXX --out x.pmmpack.zip
  python cli.py agent install --agent PMM-YYY --pack x.pmmpack.zip
  python cli.py agent registry --tag 家族
  python cli.py agent mark --pack PKG-XXXX --tags "家族,核心" --note "永久保留"
  python cli.py audit tail [--n 10]
  python cli.py audit verify
"""
import argparse
import json
import sys
from pathlib import Path

from db import init_db, get_conn
from api import (
    api_create_family, api_create_person,
    api_add_memory, api_list_memories,
    api_update_memory, api_attach_media, api_list_media,
    api_verify_media, api_remove_media,
    api_add_relation, api_list_relations,
    api_add_policy, api_revoke_policy,
    api_run_creative_task, api_publish_output, api_revoke_output,
    api_list_tasks,
    api_set_level, api_get_person, api_get_identity_instance,
    api_add_authorization, api_list_authorizations,
    api_revoke_authorization, api_verify_authorization,
    api_find_expired_authorizations, api_expire_authorizations,
    api_mark_death, api_mark_alive,
    api_list_agent_tools, api_agent_plan, api_agent_run,
    api_ensure_value_kernel, api_get_value_kernel,
    api_ensure_creative_agent, api_list_instances,
    api_ability_catalog, api_get_agent_design,
    api_ensure_agent_design, api_design_agent,
    api_list_agent_experience, api_agent_experience_stats,
    api_bionic_run,
    api_design_persona, api_get_persona, api_persona_check,
    api_eternity_report_text,
    api_gate_summary, api_proxy_reply,
    api_knowledge_search, api_knowledge_scenes, api_knowledge_list,
    api_knowledge_grow,
    api_growth_metrics, api_growth_manifest,
    api_growth_propose, api_growth_apply,
    api_agent_pack, api_agent_pack_inspect, api_agent_pack_install,
    api_agent_pack_list, api_agent_pack_remove,
    api_agent_pack_mark, api_agent_pack_registry,
    api_list_agent_sessions, api_get_agent_session,    api_register_carrier, api_list_carriers, api_health_check_carrier,
    api_create_replica, api_verify_replica, api_list_replicas,
    api_run_continuity_test, api_migrate, api_rollback_migration,
    api_latest_successful_migration,
    api_seal_agent, api_unseal_agent,
    api_list_migrations, api_list_lifecycle,
    PermissionDenied, ApprovalRequired,
)
from audit import tail, verify_chain
from core import get_person
from migration import VALID_CARRIER_TYPE, VALID_REPLICA_TYPE
from legacy import VALID_DOC_TYPES


# ============================================================
# 输出辅助
# ============================================================

def _fmt_row(row, fields):
    return "  ".join(f"{f}={row[f]}" for f in fields if f in row.keys())


def _handle_api_error(e):
    if isinstance(e, PermissionDenied):
        print(f"✗ 权限拒绝: {e}")
        return 1
    if isinstance(e, ApprovalRequired):
        print(f"✗ 需审批: {e}")
        return 1
    print(f"✗ 失败: {type(e).__name__}: {e}")
    return 2


def _with_db(args, func):
    """打开库执行 func(conn, args)，统一异常处理。"""
    conn = init_db(args.db) if args.init else get_conn(args.db)
    try:
        return func(conn, args)
    except (PermissionDenied, ApprovalRequired) as e:
        return _handle_api_error(e)
    except ValueError as e:
        print(f"✗ 参数错误: {e}")
        return 2
    except Exception as e:
        print(f"✗ 异常: {type(e).__name__}: {e}")
        return 3
    finally:
        conn.close()


# ============================================================
# family
# ============================================================

def cmd_family_create(conn, args):
    uid, rowid = api_create_family(conn, args.name, args.region)
    print(f"✓ 家庭节点: {uid}  (id={rowid})")
    print(f'  下一步: python cli.py person create --name "张三" --family {rowid}')
    return 0


# ============================================================
# person
# ============================================================

def cmd_person_create(conn, args):
    uid, iid = api_create_person(conn, args.name, args.family,
                                 gender=args.gender, birth_date=args.birth)
    print(f"✓ 个人主体: {uid}")
    print(f"  本体实例: {iid}")
    # 回显实际归属，避免把 --family 1 当成「刚建的那个家庭」
    if args.family is None:
        print("  所属家庭: （未关联家庭节点，可用 --family <id> 指定）")
    else:
        print(f"  所属家庭: id={args.family}")
    print(f"  下一步: python cli.py memory list --agent {uid}")
    return 0


def _find_memory(conn, agent_uid, memory_uid):
    for r in api_list_memories(conn, agent_uid, agent_uid, limit=1000):
        if r["memory_uid"] == memory_uid:
            return r
    return None


def cmd_memory_show(conn, args):
    r = _find_memory(conn, args.agent, args.memory)
    if not r:
        print(f"✗ 记忆不存在: {args.memory}")
        return 2
    print(f"记忆: {r['memory_uid']}")
    print(f"  标题   : {r['title']}")
    print(f"  类型   : {r['memory_type']}    时间: {r['event_time'] or '-'}")
    print(f"  隐私   : {r['privacy_level']}    状态: {r['status']}    "
          f"版本: v{r['version_no']}")
    print(f"  正文   :")
    for line in (r["content_summary"] or "（无正文）").splitlines():
        print(f"    {line}")

    media = api_list_media(conn, r["memory_uid"])
    print(f"  媒体   : {len(media)} 个")
    for m in media:
        print(f"    - {m['media_uid']}  [{m['media_type']}]  "
              f"{m['original_uri']}")
    return 0


def cmd_memory_edit(conn, args):
    content = args.content
    if args.content_file:
        try:
            content = Path(args.content_file).read_text(encoding="utf-8-sig")
        except OSError as e:
            print(f"✗ 读取正文文件失败: {e}")
            return 2
    fields = {}
    if args.title is not None:
        fields["title"] = args.title
    if content is not None:
        fields["content_summary"] = content
    if args.event_time is not None:
        fields["event_time"] = args.event_time
    if args.type is not None:
        fields["memory_type"] = args.type
    if args.privacy is not None:
        fields["privacy_level"] = args.privacy
    if not fields:
        print("✗ 没有要修改的字段（--title/--content/--content-file/--event-time/--type/--privacy）")
        return 2
    api_update_memory(conn, args.agent, args.agent, args.memory, **fields)
    print(f"✓ 已更新: {args.memory}  字段={','.join(fields)}")
    return 0


def cmd_memory_attach(conn, args):
    try:
        mid = api_attach_media(conn, args.agent, args.memory, args.file,
                               media_type=args.type,
                               captured_at=args.captured_at,
                               location=args.location)
    except FileNotFoundError as e:
        print(f"✗ {e}")
        return 2
    print(f"✓ 媒体已挂载: {mid}")
    print(f"  文件: {args.file}")
    return 0


def cmd_memory_media(conn, args):
    rows = api_list_media(conn, args.memory)
    if not rows:
        print("（没有媒体）")
        return 0
    print(f"共 {len(rows)} 个媒体:")
    for m in rows:
        print(f"  {m['media_uid']:<16} [{m['media_type']:<8}] "
              f"{m['original_uri']}")
    return 0


def cmd_memory_verify_media(conn, args):
    res = api_verify_media(conn, args.media)
    if res["ok"]:
        print(f"✓ {args.media} 校验通过（SHA256 一致）")
        return 0
    print(f"✗ {args.media} 校验失败: {res['reason']}")
    return 1


def cmd_memory_remove_media(conn, args):
    api_remove_media(conn, args.media, delete_file=not args.keep_file)
    print(f"✓ 已删除媒体: {args.media}"
          f"{'（保留文件）' if args.keep_file else '（含文件）'}")
    return 0


def cmd_person_show(conn, args):
    row = api_get_person(conn, args.agent, args.agent)  # self 查询
    if not row:
        print(f"✗ 主体不存在: {args.agent}")
        return 2
    print(f"agent_uid    = {row['agent_uid']}")
    print(f"display_name = {row['display_name']}")
    print(f"id_status    = {row['id_status']}")
    print(f"birth_date   = {row['birth_date'] or '-'}")
    print(f"death_date   = {row['death_date'] or '-'}")

    inst = api_get_identity_instance(conn, args.agent)
    if inst:
        carrier = inst["carrier_id"]
        desc = "（未绑定载体）"
        if carrier is not None:
            for c in api_list_carriers(conn):
                if c["id"] == carrier:
                    desc = (f"id={carrier}  {c['carrier_uid']}  "
                            f"{c['carrier_type']}  {c['location_desc'] or '-'}")
                    break
            else:
                desc = f"id={carrier}（载体记录已不存在）"
        print(f"运行状态     = {inst['status']}")
        print(f"等级         = {inst['run_level']} / {inst['eternal_status']}")
        print(f"当前载体     = {desc}")
    return 0


# ============================================================
# memory
# ============================================================

def cmd_memory_add(conn, args):
    m = api_add_memory(conn, args.agent, args.agent, args.title,
                       memory_type=args.type, event_time=args.event_time,
                       content_summary=args.content)
    print(f"✓ 记忆已加: {m}")
    if args.content:
        print(f"  摘要: {args.content[:40]}"
              f"{'…' if len(args.content) > 40 else ''}")
    return 0


def cmd_memory_list(conn, args):
    rows = api_list_memories(conn, args.agent, args.agent,
                             memory_type=args.type, limit=args.limit)
    if not rows:
        print("（无记忆）")
        return 0
    print(f"共 {len(rows)} 条:")
    for r in rows:
        print(f"  [{r['memory_type']:<10}] {r['memory_uid']}  "
              f"{r['event_time'] or '--'}  {r['title']}")
        summary = (r["content_summary"] or "").strip()
        if summary:
            print(f"      {summary[:56]}{'…' if len(summary) > 56 else ''}")
    return 0


# ============================================================
# relation
# ============================================================

def cmd_relation_add(conn, args):
    r = api_add_relation(conn, args.agent, args.agent,
                         args.related, args.type, label=args.label)
    print(f"✓ 关系已加: {r}")
    return 0


def cmd_relation_list(conn, args):
    rows = api_list_relations(conn, args.agent, args.agent, limit=args.limit)
    if not rows:
        print("（无关系）")
        return 0
    print(f"共 {len(rows)} 条:")
    for r in rows:
        print(f"  [{r['relation_type']:<12}] {r['related_person_uid']:<24} "
              f"{r['relation_label'] or '-'}")
    return 0


# ============================================================
# policy
# ============================================================

def cmd_policy_add(conn, args):
    pid = api_add_policy(conn, args.agent, args.agent,
                         args.resource, args.role, args.perm,
                         min_approvals=args.min_approvals)
    print(f"✓ 策略已加: {pid}")
    return 0


def cmd_policy_revoke(conn, args):
    api_revoke_policy(conn, args.agent, args.agent, args.policy)
    print(f"✓ 策略已撤: {args.policy}")
    return 0


# ============================================================
# creative
# ============================================================

def cmd_creative_run(conn, args):
    r = api_run_creative_task(conn, args.agent, args.agent,
                              task_type=args.type,
                              auto_publish=args.publish,
                              topic=getattr(args, "topic", None))
    print(f"✓ 任务: {r['task_uid']}")
    print(f"  输出: {r['output_uid']}")
    print(f"  路径: {r['path']}")
    print(f"  四道检查:")
    for ct, res in r["results"].items():
        print(f"    {'✓' if res.ok else '✗'} {ct:<10} {res.reason}")
    print(f"  task_status    = {r['task_status']}")
    print(f"  publish_status = {r['publish_status']}")
    return 0


def cmd_creative_publish(conn, args):
    api_publish_output(conn, args.agent, args.agent, args.output)
    print(f"✓ 已发布: {args.output}")
    return 0


def cmd_creative_revoke(conn, args):
    api_revoke_output(conn, args.agent, args.agent, args.output,
                      reason=args.reason or "")
    print(f"✓ 已撤销: {args.output}")
    return 0


def cmd_creative_list(conn, args):
    rows = api_list_tasks(conn, args.agent, args.agent,
                          status=args.status, limit=args.limit)
    if not rows:
        print("（无任务）")
        return 0
    print(f"共 {len(rows)} 个任务:")
    for r in rows:
        print(f"  [{r['status']:<10}] {r['task_uid']}  {r['task_type']}")
    return 0


# ============================================================
# level
# ============================================================

def cmd_level_set(conn, args):
    api_set_level(conn, args.agent, run_level=args.run_level,
                  eternal_status=args.eternal)
    print(f"✓ 等级已更新: {args.agent}")
    return 0


# ============================================================
# audit
# ============================================================

def cmd_knowledge_search(conn, args):
    hits = api_knowledge_search(args.query, limit=args.limit, tag=args.tag)
    if not hits:
        print("（无命中）")
        return 0
    for h in hits:
        tones = ("  语气: " + " / ".join(h["tones"])) if h.get("tones") else ""
        print(f"[{h['score']}] {h['uid']} ({h['kind']})  {h['text'][:80]}{tones}")
    return 0


def cmd_knowledge_scenes(conn, args):
    hits = api_knowledge_scenes(args.text)
    if not hits:
        print("（无命中场景）")
        return 0
    for h in hits:
        print(f"{h['scene']}  命中 {h['score']}: {','.join(h['matched'])}")
    return 0


def cmd_knowledge_list(conn, args):
    items = api_knowledge_list(args.kind)
    print(f"共 {len(items)} 条")
    for e in items:
        print(f"  {e['uid']:<20} {e['kind']:<10} {e['text'][:60]}")
    return 0


def cmd_knowledge_grow(conn, args):
    tags = [t.strip() for t in (args.tags or "").replace("，", ",").split(",")
            if t.strip()]
    e = api_knowledge_grow(conn, args.agent, args.uid, tags, args.text)
    print(f"✓ 已沉淀 {e['uid']} → {e['path']}")
    print(f"  标签: {', '.join(e['tags'])}")
    print("  当前进程立即可检索；其他进程重启后生效")
    return 0


def cmd_agent_growth(conn, args):
    m = api_growth_metrics(conn, args.agent)
    print(f"设计  : {m['design_uid']} v{m['design_version']}"
          f"（更新 {m['design_updates']} 次）")
    print(f"能力  : {', '.join(m['abilities'])}  | 工具 {m['tools']} 个")
    print(f"经验  : {m['experience_total']} 条，成功率 {m['experience_rate']:.1%}")
    print(f"知识  : {m['knowledge_entries']} 条  | 人格 v{m['persona_version']}")
    print(f"记忆  : {m['memories']} 条  | 关系 {m['relations']} 条"
          f"  | 贡献 {m['contribution']}")
    if m["failure_hints"]:
        print(f"失败工具: {m['failure_hints']}")
    return 0


def cmd_agent_manifest(conn, args):
    m = api_growth_manifest(conn, args.agent)
    hc, ln = m["hard_coded"], m["learned"]
    print(f"定义: {m['definition']}")
    print("— 硬编码（功能与价值）—")
    print(f"  价值约束: {len(hc['value_kernel']['constraints'])} 条")
    print("  能力    : " + "、".join(
        f"{a['name']}({a['key']})" for a in hc["abilities"]))
    print(f"  知识    : {hc['knowledge']['entries']} 条，"
          f"场景 {len(hc['knowledge']['scenes'])} 个")
    print(f"  人格    : {hc['persona']['traits'] or '（未登记）'}")
    print("— 学来的 —")
    print(f"  经验    : {ln['experience']['total']} 条，"
          f"成功率 {ln['experience']['rate']:.1%}")
    print(f"  设计    : v{ln['design_version']}  | "
          f"失败工具 {ln['failure_hints'] or '无'}")
    print(f"  最近    : " + "；".join(
        f"{r['goal'][:16]}{'✓' if r['ok'] else '✗'}"
        for r in ln["recent_runs"][:3]))
    return 0


def cmd_agent_propose(conn, args):
    p = api_growth_propose(conn, args.agent)
    print(p["verdict"])
    for a in p["actions"]:
        print(f"  - {a['ability']}: {a['reason']}")
    if args.apply and p["actions"]:
        d = api_growth_apply(conn, args.agent, p)
        print(f"✓ 已应用：设计 v{d['version_no']}  "
              f"{', '.join(d['abilities'])}")
    elif p["actions"]:
        print("（未应用；加 --apply 落库）")
    return 0


def cmd_agent_pack(conn, args):
    path = api_agent_pack(conn, args.agent, args.out,
                          args.with_persona, args.name)
    m = api_agent_pack_inspect(path)
    print(f"✓ 已打包: {path}")
    print(f"  {m['package_id']} v{m['version']}  能力={', '.join(m['abilities'])}")
    print(f"  知识 {m['knowledge_count']} 条  人格={m['persona_included']}  "
          f"哈希 {m['payload_sha256'][:12]}…")
    return 0


def cmd_agent_packs(conn, args):
    rows = api_agent_pack_list(conn, args.agent)
    print(f"已安装 {len(rows)} 个包")
    for r in rows:
        print(f"  {r['pack_uid']}  {r['package_id']} v{r['version']}  "
              f"来自 {r['source_agent']}  知识 {len(r['knowledge'])} 条")
    return 0


def cmd_agent_inspect(conn, args):
    m = api_agent_pack_inspect(args.pack)
    print(f"{m['package_id']} v{m['version']}  {m.get('name')}")
    print(f"  来源: {m.get('source_agent')}  打包时间: {m.get('created_at')}")
    print(f"  能力: {', '.join(m['abilities'])}")
    print(f"  工具: {', '.join(m['tools'])}")
    print(f"  知识 {m['knowledge_count']} 条  人格={m['persona_included']}")
    return 0


def cmd_agent_install(conn, args):
    r = api_agent_pack_install(conn, args.agent, args.pack,
                               args.with_persona)
    if r.get("duplicate"):
        print(r["message"])
        return 0
    print(f"✓ 已安装 {r['pack_uid']}")
    print(f"  新增能力: {', '.join(r['added_abilities']) or '无（已具备）'}")
    print(f"  导入知识: {r['knowledge_imported']} 条")
    print(f"  人格导入: {'是' if r.get('persona_imported') else '否'}")
    print(f"  当前能力: {', '.join(r['abilities'])}")
    return 0


def cmd_agent_uninstall(conn, args):
    r = api_agent_pack_remove(conn, args.pack)
    print(f"✓ 已卸载 {r['pack_uid']}：{r['note']}")
    return 0


def cmd_agent_registry(conn, args):
    rows = api_agent_pack_registry(conn, args.query, args.tag, args.state)
    print(f"登记簿 {len(rows)} 条（永久保留，卸载不删）")
    for r in rows:
        print(f"  {r['package_id']} v{r['version']}  [{r['state']}]  "
              f"安装 {r['install_count']} 次")
        print(f"      来源 {r['source_agent']}  "
              f"标签 {','.join(r['tags']) or '-'}  {r['note'] or ''}")
    return 0


def cmd_agent_mark(conn, args):
    tags = ([t.strip() for t in args.tags.replace("，", ",").split(",")
             if t.strip()] if args.tags else None)
    r = api_agent_pack_mark(conn, args.pack, tags=tags, note=args.note,
                            state=args.state, version=args.version)
    print(f"✓ 已标记 {r['package_id']} v{r['version']}  [{r['state']}]")
    print(f"  标签 {r['tags'] or '-'}  备注 {r['note'] or '-'}")
    return 0


def cmd_audit_tail(conn, args):
    rows = tail(conn, args.n)
    print(f"最近 {len(rows)} 条:")
    for r in rows:
        print(f"  [{r['action_type']:<8}] {str(r['target_type'] or '-'):<20} "
              f"{r['result']:<8} {r['current_hash'][:12]}")
    return 0


def cmd_audit_verify(conn, args):
    res = verify_chain(conn)
    if res["ok"]:
        print(f"✓ 审计链完整（{res['checked']} 条）")
        return 0
    print(f"✗ 审计链断裂: {res['reason']}")
    print(f"  断点: {res['broken_at']}")
    return 1


# ============================================================
# 载体 / 副本 / 迁移 / 封存（E2 / E3 永生落地）
# ============================================================

def cmd_carrier_add(conn, args):
    uid, cid = api_register_carrier(conn, args.type, args.location,
                                    args.encryption)
    print(f"✓ 载体已注册: {uid}  (id={cid})")
    print(f"  {args.type}  {args.location or '-'}  加密={args.encryption}")
    return 0


def cmd_carrier_list(conn, args):
    rows = api_list_carriers(conn)
    if not rows:
        print("（还没有载体，先 python cli.py carrier add --type local --location ...）")
        return 0
    print(f"共 {len(rows)} 个载体:")
    for r in rows:
        print(f"  id={r['id']:<3} {r['carrier_uid']:<18} {r['carrier_type']:<8} "
              f"{r['health_status']:<9} {r['location_desc'] or '-'}")
    return 0


def cmd_carrier_health(conn, args):
    status = api_health_check_carrier(conn, args.carrier)
    print(f"✓ 载体 {args.carrier}: {status}")
    return 0


def cmd_replica_create(conn, args):
    rid = api_create_replica(conn, args.agent, args.carrier, args.type)
    ok = api_verify_replica(conn, rid)
    print(f"✓ 副本已建: {rid}")
    print(f"  {'✓' if ok else '✗'} 完整性校验"
          f"{'通过' if ok else '失败（副本已标记 corrupted）'}")
    return 0 if ok else 1


def cmd_replica_verify(conn, args):
    ok = api_verify_replica(conn, args.replica)
    print(f"{'✓' if ok else '✗'} {args.replica} 校验"
          f"{'通过' if ok else '失败'}")
    return 0 if ok else 1


def cmd_replica_list(conn, args):
    rows = api_list_replicas(conn, args.agent)
    if not rows:
        print("（没有副本）")
        return 0
    print(f"共 {len(rows)} 个副本:")
    for r in rows:
        print(f"  {r['replica_uid']:<18} carrier={r['carrier_id']:<3} "
              f"{r['replica_type']:<11} {r['status']:<10} "
              f"verified={r['last_verified_at'] or '-'}")
    return 0


def cmd_migrate(conn, args):
    if args.rollback_last:
        args.rollback = api_latest_successful_migration(conn, args.agent)
        if not args.rollback:
            print("✗ 没有可回滚的成功迁移（先跑一次 migrate --to）")
            return 2
        print(f"  自动选中最近一条 success: {args.rollback}")
    if args.rollback:
        try:
            carrier = api_rollback_migration(conn, args.rollback, reason=args.reason)
        except ValueError as e:
            print(f"✗ 无法回滚: {e}")
            return 2
        print(f"✓ 已回滚: {args.rollback}")
        if carrier is not None:
            print(f"  carrier_id 已回到 {carrier}")
        return 0
    if not args.agent or args.to is None:
        print("✗ 需要 --agent 和 --to（回滚用 --rollback-last 或 --rollback MIG-...）")
        return 2

    try:
        res = api_migrate(conn, args.agent, args.to,
                          from_carrier_id=args.from_carrier)
    except ValueError as e:
        print(f"✗ 迁移被拒: {e}")
        return 2
    print(f"迁移记录: {res['migration_uid']}")
    print(f"状态: {res['status']}    {res.get('detail') or ''}")
    print(f"载体: {res.get('from_carrier_id')} → {res.get('to_carrier_id')}   "
          f"完整性: {res.get('integrity_check') or '-'}")
    cont = res.get("continuity") or {}
    if cont:
        print("连续性测试:")
        for k in ("identity", "memory", "relation", "audit", "level"):
            if k in cont:
                print(f"  {'✓' if cont[k] else '✗'} {k}")
    if res["status"] == "success":
        print(f"  回滚: python cli.py migrate --rollback-last --agent {args.agent}")
    return 0 if res["status"] == "success" else 1


def cmd_continuity(conn, args):
    res = api_run_continuity_test(conn, args.agent)
    details = res.get("details") or {}
    print(f"连续性测试: {args.agent}")
    for k in ("identity", "memory", "relation", "audit", "level"):
        extra = ""
        d = details.get(k) or {}
        if "count" in d:
            extra = f"  count={d['count']}"
        elif "checked" in d:
            extra = f"  checked={d['checked']}"
        print(f"  {'✓' if res[k] else '✗'} {k:<10}{extra}")
    print(f"  → {'全部通过' if res['all_pass'] else '未通过'}")
    return 0 if res["all_pass"] else 1


def cmd_seal(conn, args):
    api_seal_agent(conn, args.agent, reason=args.reason)
    print(f"✓ 已封存: {args.agent}（编号保留，不再主动运行）")
    return 0


def cmd_unseal(conn, args):
    api_unseal_agent(conn, args.agent, reason=args.reason)
    print(f"✓ 已解封: {args.agent}（readonly）")
    return 0


def cmd_migration_list(conn, args):
    rows = api_list_migrations(conn, args.agent)
    if not rows:
        print("（没有迁移记录）")
        return 0
    print(f"共 {len(rows)} 条:")
    for r in rows:
        print(f"  {r['migration_uid']:<18} {r['status']:<12} "
              f"{r['from_carrier_id']}→{r['to_carrier_id']}  "
              f"integrity={r['integrity_check'] or '-':<5} "
              f"identity={r['identity_test_result'] or '-':<5} "
              f"{r['completed_at'] or '-'}")
        if r["status"] == "success":
            print(f"      回滚: python cli.py migrate --rollback {r['migration_uid']}")
    return 0


def cmd_lifecycle_list(conn, args):
    rows = api_list_lifecycle(conn, args.agent)
    if not rows:
        print("（没有生命周期事件）")
        return 0
    print(f"共 {len(rows)} 条:")
    for r in rows:
        print(f"  {r['event_type']:<9} {r['from_status'] or '-':<9} → "
              f"{r['to_status'] or '-':<9} {r['operator_id'] or '-':<8} "
              f"{r['created_at']}")
    return 0


# ============================================================
# 授权文件 / 死亡标记（E3）
# ============================================================

def cmd_authorization_add(conn, args):
    try:
        doc = api_add_authorization(conn, args.agent, args.type,
                                    file_path=args.file,
                                    signed_by=args.signed_by,
                                    effective_at=args.effective_at,
                                    expires_at=args.expires_at)
    except FileNotFoundError as e:
        print(f"✗ {e}")
        return 2
    print(f"✓ 授权文件已登记: {doc}")
    print(f"  类型: {args.type}   状态: active   签名: {args.signed_by or '-'}")
    print(f"  生效: {args.effective_at or '-'}   到期: {args.expires_at or '-'}")
    if args.file:
        print(f"  文件: {args.file}（SHA256 已落库）")
    else:
        print("  文件: （未提供，之后 verify 会因无路径而失败）")
    return 0


def cmd_authorization_list(conn, args):
    rows = api_list_authorizations(conn, args.agent, args.type)
    if not rows:
        print("（无授权文件）")
        return 0
    print(f"共 {len(rows)} 份:")
    for r in rows:
        print(f"  {r['doc_uid']:<16} {r['doc_type']:<18} {r['status']:<8} "
              f"sign={r['signed_by'] or '-':<8} "
              f"effective={r['effective_at'] or '-':<12} "
              f"expires={r['expires_at'] or '-':<12} "
              f"hash={(r['file_hash'] or '')[:12] or '-'}")
    return 0


def cmd_authorization_revoke(conn, args):
    try:
        api_revoke_authorization(conn, args.doc, reason=args.reason)
    except ValueError as e:
        print(f"✗ 无法撤销: {e}")
        return 2
    print(f"✓ 已撤销: {args.doc}（active → revoked）")
    return 0


def cmd_authorization_verify(conn, args):
    doc = args.doc
    if not doc:
        if not args.agent:
            print("✗ 需要 --doc AD-...，或 --agent PMM-...（校验该主体最新一份）")
            return 2
        rows = api_list_authorizations(conn, args.agent)
        if not rows:
            print(f"✗ {args.agent} 没有授权文件")
            return 2
        doc = rows[0]["doc_uid"]
        print(f"  自动选中最新一份: {doc}（{rows[0]['doc_type']}）")

    res = api_verify_authorization(conn, doc)
    if res["ok"]:
        print(f"✓ {doc} 校验通过（SHA256 一致）")
        return 0
    print(f"✗ {doc} 校验失败: {res['reason']}")
    return 1


def cmd_authorization_expire(conn, args):
    rows = api_expire_authorizations(conn, args.agent, args.as_of,
                                     apply=args.apply)
    if not rows:
        print("（没有到期的授权文件）")
        return 0
    mode = "已置为 expired" if args.apply else "预览（加 --apply 才改库）"
    print(f"{len(rows)} 份到期 —— {mode}:")
    for r in rows:
        print(f"  {r['doc_uid']:<16} {r['doc_type']:<18} "
              f"expires={r['expires_at']}")
    return 0


def cmd_death_mark(conn, args):
    try:
        life = api_mark_death(conn, args.agent, args.date, reason=args.reason)
    except ValueError as e:
        print(f"✗ 死亡标记失败: {e}")
        return 2
    print(f"✓ 已标记死亡: {args.agent}")
    print(f"  death_date = {args.date}   id_status = memorial")
    print(f"  生命周期事件: {life}")
    return 0


def cmd_death_unmark(conn, args):
    try:
        api_mark_alive(conn, args.agent, reason=args.reason)
    except ValueError as e:
        print(f"✗ 撤销失败: {e}")
        return 2
    print(f"✓ 已撤销死亡标记: {args.agent}（id_status → running）")
    return 0


# ============================================================
# 智能体（MVP：规划 + 工具调用 / 价值内核）
# ============================================================

def _brief(value, n: int = 180) -> str:
    s = json.dumps(value, ensure_ascii=False, default=str)
    return s if len(s) <= n else s[:n] + "…"


def cmd_agent_tools(conn, args):
    tools = api_list_agent_tools()
    print(f"共 {len(tools)} 个工具:")
    for t in tools:
        print(f"  {t['name']:<22} {'写' if t['write'] else '读'}  {t['description']}")
    return 0


def cmd_agent_plan(conn, args):
    steps = api_agent_plan(conn, args.agent, args.goal)
    print(f"计划 {len(steps)} 步（未执行）:")
    for i, s in enumerate(steps, 1):
        print(f"  {i}. {s['tool']}  {_brief(s['args'])}")
    return 0


def cmd_agent_run(conn, args):
    res = api_agent_run(conn, args.agent, args.goal)
    print(f"目标: {res['goal']}")
    print("计划: " + " → ".join(s["tool"] for s in res["plan"]))
    for i, r in enumerate(res["results"], 1):
        mark = "✓" if r["ok"] else "✗"
        print(f"  {mark} {i}. {r['tool']}")
        detail = r.get("result") if r["ok"] else r.get("error")
        print(f"       {_brief(detail)}")
    print("完成" if res["ok"] else "有步骤失败")
    return 0 if res["ok"] else 1


def cmd_agent_kernel(conn, args):
    kid = api_ensure_value_kernel(conn, args.agent)
    data = api_get_value_kernel(conn, args.agent)
    print(f"✓ 价值内核: {kid}  状态={data['status']}  版本={data['version_no']}")
    for c in data["constraints"]:
        print(f"  - {c['id']:<16} {c['text']}")
    return 0


def cmd_agent_experience(conn, args):
    s = api_agent_experience_stats(conn, args.agent)
    print(f"经验 {s['total']} 条：成功 {s['ok']} / 失败 {s['fail']}  "
          f"成功率 {s['rate']:.1%}")
    if s["top_fail_tools"]:
        print("  常失败工具: " + ", ".join(
            f"{t}×{n}" for t, n in s["top_fail_tools"]))
    rows = api_list_agent_experience(conn, args.agent, args.limit)
    for r in rows:
        mark = "✓" if r["ok"] else "✗"
        print(f"  {mark} {r['run_uid']:<16} {r['created_at'][:19]}  {r['goal']}")
        bits = []
        if r["tools_json"]:
            bits.append("工具=" + ",".join(json.loads(r["tools_json"])))
        if r["design_uid"]:
            bits.append(f"设计={r['design_uid']} v{r['design_version']}")
        print("      " + "  ".join(bits))
        if not r["ok"] and r["error_summary"]:
            print(f"      错误: {r['error_summary']}")
    return 0


def cmd_agent_bio(conn, args):
    res = api_bionic_run(conn, args.agent, args.goal)
    d = res.get("design") or {}
    rc = res.get("recall") or {}
    rv = res.get("review") or {}
    print(f"目标: {res['goal']}")
    print(f"[海马体] 检索词={rc.get('query') or '-'}  "
          f"召回 {len(rc.get('memories') or [])} 条  "
          f"近期会话 {len(rc.get('sessions') or [])} 条  "
          f"近期警告 {len(rc.get('warnings') or [])} 条")
    print(f"[大脑]   设计={d.get('design_uid', '-')} v{d.get('version_no', '-')}  "
          "计划 " + str(len(res.get("plan") or [])) + " 步: "
          + " → ".join(s["tool"] for s in res.get("plan") or []))
    extra = ("  警告: " + "; ".join(rv["warnings"])
             if rv.get("warnings") else "")
    print(f"[审查]   {'通过' if rv.get('ok') else '阻断'}  "
          f"约束 {len(rv.get('constraints') or [])} 条{extra}")
    for r in res.get("results") or []:
        mark = "✓" if r["ok"] else "✗"
        detail = r.get("result") if r["ok"] else r.get("error")
        if r["ok"] and r["tool"] == "session.recent" and isinstance(detail, list):
            print(f"  {mark} {r['tool']}: {len(detail)} 条会话")
            for s in detail[:5]:
                print(f"      {s['created_at']} [{s['mode']}] {s['title']}")
        else:
            print(f"  {mark} {r['tool']}: {_brief(detail)}")
    print(f"[学习]   经验 {res.get('experience_uid') or '-'}")
    print(f"[执行]   并行读 {res.get('parallel_reads', 0)} 个")
    g = res.get("growth") or {}
    if g:
        print(f"[成长]   经验 {g.get('experience')} 条，"
              f"成功率 {g.get('success_rate', 0):.1%}，"
              f"知识 {g.get('knowledge_entries')} 条，"
              f"设计 v{g.get('design_version')}")
    print("事件轨迹: " + " → ".join(res.get("events") or []))
    return 0 if res.get("ok") else 1


def cmd_agent_persona(conn, args):
    if args.traits:
        from persona import split_items
        d = api_design_persona(conn, args.agent, split_items(args.traits),
                               style=args.style, taboo=args.taboo,
                               values_summary=args.values,
                               voice_note=args.voice)
        print(f"✓ 人格档案已保存 v{d['version_no']}")
    else:
        d = api_get_persona(conn, args.agent)
        if not d:
            print("（未登记人格档案，可用 --traits 登记）")
            return 0
    print(f"  编号  : {d['persona_uid']}  v{d['version_no']}")
    print(f"  性格  : {', '.join(d['traits'])}")
    print(f"  语体  : {d['style'] or '-'}")
    print(f"  禁忌  : {d['taboo'] or '-'}")
    print(f"  价值观: {d['values_summary'] or '-'}")
    print(f"  声音  : {d['voice_note'] or '-'}")
    return 0


def cmd_agent_persona_check(conn, args):
    res = api_persona_check(conn, args.agent, args.text)
    if res.get("skipped"):
        print(f"（跳过）{res['reason']}")
        return 0
    if res["ok"]:
        print("✓ 未踩人格禁忌")
        return 0
    print(f"✗ {res['reason']}")
    return 1


def cmd_agent_gate(conn, args):
    g = api_gate_summary(conn, args.agent)
    for action, label in (("proxy", "代理代答"), ("export_world", "对外发布")):
        r = g[action]
        mark = "✓ 允许" if r["allowed"] else "✗ 拒绝"
        print(f"  {label:<6}: {mark}  等级={r['level']}"
              + (f"  原因: {r['reason']}" if r["reason"] else ""))
    return 0


def cmd_agent_proxy(conn, args):
    res = api_proxy_reply(conn, args.agent, args.agent, args.question)
    print(res["answer"])
    print(f"（命中记忆 {len(res['memories'])} 条，等级 {res['gate']['level']}）")
    return 0


def cmd_agent_sessions(conn, args):
    rows = api_list_agent_sessions(conn, args.agent, args.limit)
    print(f"会话 {len(rows)} 条")
    for r in rows:
        print(f"  {r['session_uid']}  {r['created_at']}  "
              f"×{r['run_count']}  [{r['mode']}/{r['status']}]  {r['title']}")
    return 0


def cmd_agent_session(conn, args):
    s = api_get_agent_session(conn, args.session)
    if not s:
        print(f"未找到会话: {args.session}")
        return 1
    print(f"{s['session_uid']}  [{s['mode']}/{s['status']}]  ×{s['run_count']}  "
          f"{s['title']}")
    print(f"创建: {s['created_at']}   更新: {s['updated_at']}")
    for m in s["messages"]:
        print(f"\n[{m['role']}]\n{m['text']}")
    return 0


def cmd_agent_sessions_compact(conn, args):
    from sessions import compact_sessions
    r = compact_sessions(conn, args.agent, args.window)
    print(f"✓ 合并 {r['merged']} 条，保留 {r['kept']} 条")
    return 0


def cmd_agent_legacy(conn, args):
    print(api_eternity_report_text(conn, args.agent))
    return 0


def cmd_agent_catalog(conn, args):
    for a in api_ability_catalog():
        print(f"  {a['key']:<12} {a['name']:<6} {a['desc']}")
        print(f"      生成工具: {', '.join(a['tools'])}")
    return 0


def cmd_agent_design(conn, args):
    if args.abilities:
        abilities = [x.strip() for x in args.abilities.split(",") if x.strip()]
        d = api_design_agent(conn, args.agent, abilities,
                             display_name=args.name,
                             principles=args.principles)
        print(f"✓ 设计已保存 v{d['version_no']}")
    else:
        d = api_ensure_agent_design(conn, args.agent)
    print(f"  唯一编号 : {d['design_uid']}")
    print(f"  指纹     : {d['fingerprint']}")
    print(f"  名称     : {d['display_name'] or '-'}")
    print(f"  能力     : {', '.join(d['abilities'])}")
    print(f"  生成工具 : {', '.join(d['tools'])}")
    print(f"  原则     : {d['principles'] or '-'}")
    print(f"  版本     : v{d['version_no']}")
    return 0


def cmd_agent_instances(conn, args):
    api_ensure_value_kernel(conn, args.agent)
    try:
        api_ensure_creative_agent(conn, args.agent)
    except Exception as e:
        print(f"（创造力子智能体未登记: {type(e).__name__}: {e}）")
    rows = api_list_instances(conn, args.agent)
    print(f"实例 {len(rows)} 个:")
    for r in rows:
        print(f"  {r['instance_uid']:<26} {r['agent_type']:<14} "
              f"{r['status']:<9} parent={r['parent_instance_uid'] or '-'}")
    return 0


# ============================================================
# 入口
# ============================================================

class _PmmParser(argparse.ArgumentParser):
    """子命令拼错时给近似建议（lifecycl → lifecycle），而不是只甩 choices 列表。"""

    def error(self, message: str):
        import difflib
        import re
        m = re.search(r"invalid choice: '([^']+)'", message)
        if m:
            known: list[str] = []
            for action in self._actions:
                if isinstance(action, argparse._SubParsersAction):
                    known.extend(action.choices)
            close = difflib.get_close_matches(m.group(1), known, n=1)
            if close:
                print(f"提示: 没有 '{m.group(1)}'，可能是 '{close[0]}'？",
                      file=sys.stderr)
        super().error(message)


def _json_arg(raw):
    import json as _json
    if not raw:
        return {}
    try:
        return _json.loads(raw)
    except ValueError as e:
        raise ValueError(f"--payload 不是合法 JSON: {e}")


def cmd_signal_send(conn, args):
    from signals import send as signal_send
    uid = signal_send(conn, args.agent, args.from_uid, args.signal,
                      payload=_json_arg(args.payload), to_uid=args.to,
                      ttl=args.ttl)
    print(f"✓ 已投递 {uid}（ttl={args.ttl}s）")
    return 0


def cmd_signal_read(conn, args):
    from signals import read as signal_read, consume as signal_consume
    rows = signal_read(conn, args.agent, reader_uid=args.reader, limit=args.limit)
    if not rows:
        print("（无未读信号）")
        return 0
    for r in rows:
        print(f"{r['signal_uid']}  {r['signal']:<12} {r['from_uid']} → "
              f"{r['to_uid'] or '*广播*'}  expires={r['expires_at']}")
        if r.get("payload"):
            print(f"    {r['payload']}")
    if args.consume:
        n = sum(1 for r in rows
                if signal_consume(conn, r["signal_uid"], actor=args.reader or "cli"))
        print(f"✓ 已标记 {n} 条为已读")
    return 0


def build_parser():
    p = _PmmParser(
        prog="pmm",
        description="PMM 个人记忆体（业务命令；init/demo/pick/ingest-cad 在 main.py）",
    )
    p.add_argument("--db", default=None,
                   help="数据库路径（默认项目目录下 pmm.db，与工作目录无关）")
    p.add_argument("--init", action="store_true", help="执行前先 init_db")

    # 与 main.py 保持一致：裸跑时打印用法与示例，不直接报错退出 2
    sub = p.add_subparsers(dest="cmd", required=False)

    # family
    sp = sub.add_parser("family", help="家庭管理")
    ssub = sp.add_subparsers(dest="sub", required=True)
    s = ssub.add_parser("create", help="建家庭")
    s.add_argument("--name", required=True)
    s.add_argument("--region", default="CN")
    s.set_defaults(func=cmd_family_create)

    # person
    sp = sub.add_parser("person", help="个人主体管理")
    ssub = sp.add_subparsers(dest="sub", required=True)
    s = ssub.add_parser("create", help="建主体")
    s.add_argument("--name", required=True)
    s.add_argument("--family", type=int, default=None)
    s.add_argument("--gender", default=None)
    s.add_argument("--birth", default=None)
    s.set_defaults(func=cmd_person_create)
    s = ssub.add_parser("show", help="查主体")
    s.add_argument("--agent", required=True)
    s.set_defaults(func=cmd_person_show)

    # memory
    sp = sub.add_parser("memory", help="记忆管理")
    ssub = sp.add_subparsers(dest="sub", required=True)
    s = ssub.add_parser("add", help="加记忆")
    s.add_argument("--agent", required=True)
    s.add_argument("--title", required=True)
    s.add_argument("--content", default=None, help="内容摘要")
    s.add_argument("--type", default="episodic",
                   choices=["episodic", "semantic", "procedural",
                            "emotional", "value"])
    s.add_argument("--event-time", default=None)
    s.set_defaults(func=cmd_memory_add)
    s = ssub.add_parser("list", help="列记忆")
    s.add_argument("--agent", required=True)
    s.add_argument("--type", default=None)
    s.add_argument("--limit", type=int, default=100)
    s.set_defaults(func=cmd_memory_list)

    s = ssub.add_parser("show", help="查看一条记忆（正文 + 媒体）")
    s.add_argument("--agent", required=True)
    s.add_argument("--memory", required=True)
    s.set_defaults(func=cmd_memory_show)

    s = ssub.add_parser("edit", help="编辑记忆正文/标题/时间")
    s.add_argument("--agent", required=True)
    s.add_argument("--memory", required=True)
    s.add_argument("--title", default=None)
    s.add_argument("--content", default=None, help="正文（单行）")
    s.add_argument("--content-file", default=None, help="从文本文件读正文")
    s.add_argument("--event-time", default=None)
    s.add_argument("--type", default=None,
                   choices=["episodic", "semantic", "procedural",
                            "emotional", "value"])
    s.add_argument("--privacy", default=None,
                   choices=["private", "family", "public"])
    s.set_defaults(func=cmd_memory_edit)

    s = ssub.add_parser("attach", help="给记忆挂图片/音频/视频/文档")
    s.add_argument("--agent", required=True)
    s.add_argument("--memory", required=True)
    s.add_argument("--file", required=True)
    s.add_argument("--type", default=None,
                   choices=["photo", "video", "audio", "document"])
    s.add_argument("--captured-at", default=None)
    s.add_argument("--location", default=None)
    s.set_defaults(func=cmd_memory_attach)

    s = ssub.add_parser("media", help="列出记忆的媒体")
    s.add_argument("--memory", required=True)
    s.set_defaults(func=cmd_memory_media)

    s = ssub.add_parser("verify-media", help="校验媒体文件哈希")
    s.add_argument("--media", required=True)
    s.set_defaults(func=cmd_memory_verify_media)

    s = ssub.add_parser("remove-media", help="删除媒体")
    s.add_argument("--media", required=True)
    s.add_argument("--keep-file", action="store_true", help="只删记录不删文件")
    s.set_defaults(func=cmd_memory_remove_media)

    # relation
    sp = sub.add_parser("relation", help="关系管理")
    ssub = sp.add_subparsers(dest="sub", required=True)
    s = ssub.add_parser("add", help="加关系")
    s.add_argument("--agent", required=True)
    s.add_argument("--related", required=True)
    s.add_argument("--type", required=True,
                   choices=["father", "mother", "son", "daughter", "spouse",
                            "grandparent", "grandchild", "sibling",
                            "friend", "colleague", "other"])
    s.add_argument("--label", default=None)
    s.set_defaults(func=cmd_relation_add)
    s = ssub.add_parser("list", help="列关系")
    s.add_argument("--agent", required=True)
    s.add_argument("--limit", type=int, default=200)
    s.set_defaults(func=cmd_relation_list)

    # policy
    sp = sub.add_parser("policy", help="权限策略")
    ssub = sp.add_subparsers(dest="sub", required=True)
    s = ssub.add_parser("add", help="加策略")
    s.add_argument("--agent", required=True)
    s.add_argument("--resource", required=True,
                   choices=["memory", "relation", "creative",
                            "ability_card", "cad_asset", "all"])
    s.add_argument("--role", required=True,
                   choices=["self", "direct_family", "extended_family",
                            "inheritor", "world"])
    s.add_argument("--perm", required=True,
                   choices=["read", "query", "export", "create", "proxy"])
    s.add_argument("--min-approvals", type=int, default=0)
    s.set_defaults(func=cmd_policy_add)
    s = ssub.add_parser("revoke", help="撤策略")
    s.add_argument("--agent", required=True)
    s.add_argument("--policy", required=True)
    s.set_defaults(func=cmd_policy_revoke)

    # creative
    sp = sub.add_parser("creative", help="创造力")
    ssub = sp.add_subparsers(dest="sub", required=True)
    s = ssub.add_parser("run", help="跑创造力任务")
    s.add_argument("--agent", required=True)
    s.add_argument("--type", default="family_story",
                   choices=["family_story", "genealogy",
                            "photo_narrative", "education", "other"])
    s.add_argument("--publish", action="store_true", help="自动发布")
    s.add_argument("--topic", default=None, help="主题/提问（用于检索，也参与禁忌拦截）")
    s.set_defaults(func=cmd_creative_run)
    s = ssub.add_parser("publish", help="发布输出")
    s.add_argument("--agent", required=True)
    s.add_argument("--output", required=True)
    s.set_defaults(func=cmd_creative_publish)
    s = ssub.add_parser("revoke", help="撤销输出")
    s.add_argument("--agent", required=True)
    s.add_argument("--output", required=True)
    s.add_argument("--reason", default="")
    s.set_defaults(func=cmd_creative_revoke)
    s = ssub.add_parser("list", help="列任务")
    s.add_argument("--agent", required=True)
    s.add_argument("--status", default=None)
    s.add_argument("--limit", type=int, default=50)
    s.set_defaults(func=cmd_creative_list)

    # level
    sp = sub.add_parser("level", help="等级状态")
    ssub = sp.add_subparsers(dest="sub", required=True)
    s = ssub.add_parser("set", help="切等级")
    s.add_argument("--agent", required=True)
    s.add_argument("--run-level", default=None,
                   choices=["L0", "L1", "L2", "L3", "L4", "L5", "L6"])
    s.add_argument("--eternal", default=None,
                   choices=["E0", "E1", "E2", "E3"])
    s.set_defaults(func=cmd_level_set)

    # carrier
    sp = sub.add_parser("carrier", help="运行载体")
    ssub = sp.add_subparsers(dest="sub", required=True)
    s = ssub.add_parser("add", help="注册载体")
    s.add_argument("--type", required=True,
                   choices=sorted(VALID_CARRIER_TYPE))
    s.add_argument("--location", default="")
    s.add_argument("--encryption", default="standard",
                   choices=["none", "standard", "high"])
    s.set_defaults(func=cmd_carrier_add)
    s = ssub.add_parser("list", help="列载体")
    s.set_defaults(func=cmd_carrier_list)
    s = ssub.add_parser("health", help="健康检查")
    s.add_argument("--carrier", type=int, required=True)
    s.set_defaults(func=cmd_carrier_health)

    # replica
    sp = sub.add_parser("replica", help="副本")
    ssub = sp.add_subparsers(dest="sub", required=True)
    s = ssub.add_parser("create", help="建副本并立即校验")
    s.add_argument("--agent", required=True)
    s.add_argument("--carrier", type=int, required=True)
    s.add_argument("--type", default="full",
                   choices=sorted(VALID_REPLICA_TYPE))
    s.set_defaults(func=cmd_replica_create)
    s = ssub.add_parser("verify", help="校验副本完整性")
    s.add_argument("--replica", required=True)
    s.set_defaults(func=cmd_replica_verify)
    s = ssub.add_parser("list", help="列副本")
    s.add_argument("--agent", required=True)
    s.set_defaults(func=cmd_replica_list)

    # migrate / rollback
    sp = sub.add_parser("migrate", help="迁移到目标载体；--rollback 回滚")
    sp.add_argument("--agent")
    sp.add_argument("--to", type=int, help="目标载体 id")
    sp.add_argument("--from", dest="from_carrier", type=int, default=None,
                    help="源载体 id（默认取当前绑定，或最近一个可用副本所在载体）")
    grp = sp.add_mutually_exclusive_group()
    grp.add_argument("--rollback", metavar="MIG-UID", help="回滚指定迁移")
    grp.add_argument("--rollback-last", action="store_true",
                     help="回滚最近一条 success 迁移（不用抄 MIG 编号）")
    sp.add_argument("--reason", default="")
    sp.set_defaults(func=cmd_migrate)

    # continuity
    sp = sub.add_parser("continuity", help="连续性测试（身份/记忆/关系/审计/等级）")
    sp.add_argument("--agent", required=True)
    sp.set_defaults(func=cmd_continuity)

    # seal / unseal
    sp = sub.add_parser("seal", help="封存主体")
    sp.add_argument("--agent", required=True)
    sp.add_argument("--reason", default="")
    sp.set_defaults(func=cmd_seal)
    sp = sub.add_parser("unseal", help="解封主体")
    sp.add_argument("--agent", required=True)
    sp.add_argument("--reason", default="")
    sp.set_defaults(func=cmd_unseal)

    # migration / lifecycle 查询
    sp = sub.add_parser("migration", help="迁移记录")
    ssub = sp.add_subparsers(dest="sub", required=True)
    s = ssub.add_parser("list", help="列迁移记录")
    s.add_argument("--agent", required=True)
    s.set_defaults(func=cmd_migration_list)
    sp = sub.add_parser("lifecycle", help="生命周期事件")
    ssub = sp.add_subparsers(dest="sub", required=True)
    s = ssub.add_parser("list", help="列生命周期事件")
    s.add_argument("--agent", required=True)
    s.set_defaults(func=cmd_lifecycle_list)

    # authorization（E3 授权文件）
    sp = sub.add_parser("authorization",
                        help="授权文件（预嘱/遗嘱/伦理审查/资源协议）")
    ssub = sp.add_subparsers(dest="sub", required=True)
    s = ssub.add_parser("add", help="登记授权文件")
    s.add_argument("--agent", required=True)
    s.add_argument("--type", required=True, choices=sorted(VALID_DOC_TYPES))
    s.add_argument("--file", default=None, help="文件路径（存在则算 SHA256）")
    s.add_argument("--signed-by", default=None)
    s.add_argument("--effective-at", default=None, help="生效日 YYYY-MM-DD")
    s.add_argument("--expires-at", default=None,
                   help="到期日 YYYY-MM-DD（省略=永不到期）")
    s.set_defaults(func=cmd_authorization_add)
    s = ssub.add_parser("list", help="列授权文件")
    s.add_argument("--agent", required=True)
    s.add_argument("--type", default=None, choices=sorted(VALID_DOC_TYPES))
    s.set_defaults(func=cmd_authorization_list)
    s = ssub.add_parser("revoke", help="撤销授权文件")
    s.add_argument("--doc", required=True)
    s.add_argument("--reason", default="")
    s.set_defaults(func=cmd_authorization_revoke)
    s = ssub.add_parser("verify", help="校验文件 SHA256（--doc 或 --agent 任给一个）")
    s.add_argument("--doc", default=None)
    s.add_argument("--agent", default=None)
    s.set_defaults(func=cmd_authorization_verify)
    s = ssub.add_parser("expire", help="批量把到期文件置为 expired（默认只预览）")
    s.add_argument("--agent", default=None, help="省略则处理全库")
    s.add_argument("--as-of", default=None, help="截止日期 YYYY-MM-DD，默认今天")
    s.add_argument("--apply", action="store_true", help="真正改库")
    s.set_defaults(func=cmd_authorization_expire)

    # death（E3 死亡 / 纪念）
    sp = sub.add_parser("death", help="死亡 / 纪念标记")
    ssub = sp.add_subparsers(dest="sub", required=True)
    s = ssub.add_parser("mark", help="标记死亡（id_status → memorial）")
    s.add_argument("--agent", required=True)
    s.add_argument("--date", required=True, help="YYYY-MM-DD")
    s.add_argument("--reason", default="")
    s.set_defaults(func=cmd_death_mark)
    s = ssub.add_parser("unmark", help="撤销死亡标记（复核纠错）")
    s.add_argument("--agent", required=True)
    s.add_argument("--reason", default="")
    s.set_defaults(func=cmd_death_unmark)

    # agent（智能体运行时）
    sp = sub.add_parser("agent", help="智能体：规划 / 执行 / 工具 / 价值内核")
    ssub = sp.add_subparsers(dest="sub", required=True)
    s = ssub.add_parser("tools", help="列可用工具")
    s.set_defaults(func=cmd_agent_tools)
    s = ssub.add_parser("plan", help="只规划不执行")
    s.add_argument("--agent", required=True)
    s.add_argument("--goal", required=True)
    s.set_defaults(func=cmd_agent_plan)
    s = ssub.add_parser("run", help="规划并执行")
    s.add_argument("--agent", required=True)
    s.add_argument("--goal", required=True)
    s.set_defaults(func=cmd_agent_run)
    s = ssub.add_parser("kernel", help="确保并查看价值内核")
    s.add_argument("--agent", required=True)
    s.set_defaults(func=cmd_agent_kernel)
    s = ssub.add_parser("instances", help="补登记并列出全部实例（老库收敛）")
    s.add_argument("--agent", required=True)
    s.set_defaults(func=cmd_agent_instances)
    s = ssub.add_parser("catalog", help="能力目录")
    s.set_defaults(func=cmd_agent_catalog)
    s = ssub.add_parser("design", help="查看/设置能力设计（唯一编号 + 指纹）")
    s.add_argument("--agent", required=True)
    s.add_argument("--abilities", default=None,
                   help="逗号分隔能力，如 memory,creative,legacy")
    s.add_argument("--name", default=None)
    s.add_argument("--principles", default=None)
    s.set_defaults(func=cmd_agent_design)
    s = ssub.add_parser("experience", help="查看智能体成败经验（海马体）")
    s.add_argument("--agent", required=True)
    s.add_argument("--limit", type=int, default=20)
    s.set_defaults(func=cmd_agent_experience)
    s = ssub.add_parser("bio", help="仿生流水（海马体→大脑→审查→执行→学习）")
    s.add_argument("--agent", required=True)
    s.add_argument("--goal", required=True)
    s.set_defaults(func=cmd_agent_bio)
    s = ssub.add_parser("persona", help="人格档案（性格/语体/禁忌/价值观）")
    s.add_argument("--agent", required=True)
    s.add_argument("--traits", default=None, help="逗号分隔，如 念旧,嘴硬心软")
    s.add_argument("--style", default=None)
    s.add_argument("--taboo", default=None)
    s.add_argument("--values", default=None)
    s.add_argument("--voice", default=None)
    s.set_defaults(func=cmd_agent_persona)
    s = ssub.add_parser("persona-check", help="检查文本是否踩人格禁忌")
    s.add_argument("--agent", required=True)
    s.add_argument("--text", required=True)
    s.set_defaults(func=cmd_agent_persona_check)
    s = ssub.add_parser("legacy", help="永生报告（延续/价值/永生）")
    s.add_argument("--agent", required=True)
    s.set_defaults(func=cmd_agent_legacy)
    s = ssub.add_parser("gate", help="等级闸门（代理代答/对外发布）")
    s.add_argument("--agent", required=True)
    s.set_defaults(func=cmd_agent_gate)
    s = ssub.add_parser("proxy", help="E 等级代答（需 E2 + 生效授权）")
    s.add_argument("--agent", required=True)
    s.add_argument("--question", required=True)
    s.set_defaults(func=cmd_agent_proxy)
    s = ssub.add_parser("growth", help="自我成长度量")
    s.add_argument("--agent", required=True)
    s.set_defaults(func=cmd_agent_growth)
    s = ssub.add_parser("manifest", help="智能体定义：硬编码 vs 学来的")
    s.add_argument("--agent", required=True)
    s.set_defaults(func=cmd_agent_manifest)
    s = ssub.add_parser("propose", help="能力演进建议（可选 --apply）")
    s.add_argument("--agent", required=True)
    s.add_argument("--apply", action="store_true")
    s.set_defaults(func=cmd_agent_propose)
    s = ssub.add_parser("sessions", help="会话历史（最近 N 条）")
    s.add_argument("--agent", required=True)
    s.add_argument("--limit", type=int, default=20)
    s.set_defaults(func=cmd_agent_sessions)
    s = ssub.add_parser("session", help="查看一条会话的完整消息")
    s.add_argument("--session", required=True)
    s.set_defaults(func=cmd_agent_session)
    s = ssub.add_parser("sessions-compact",
                        help="合并时间窗内同目标会话")
    s.add_argument("--agent", required=True)
    s.add_argument("--window", type=int, default=600)
    s.set_defaults(func=cmd_agent_sessions_compact)
    s = ssub.add_parser("pack", help="打包成可叠加的能力包")
    s.add_argument("--agent", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--with-persona", action="store_true")
    s.add_argument("--name", default=None)
    s.set_defaults(func=cmd_agent_pack)
    s = ssub.add_parser("packs", help="列出已安装的包")
    s.add_argument("--agent", required=True)
    s.set_defaults(func=cmd_agent_packs)
    s = ssub.add_parser("inspect", help="检查包内容（不安装）")
    s.add_argument("--pack", required=True)
    s.set_defaults(func=cmd_agent_inspect)
    s = ssub.add_parser("install", help="安装能力包（能力叠加）")
    s.add_argument("--agent", required=True)
    s.add_argument("--pack", required=True)
    s.add_argument("--with-persona", action="store_true")
    s.set_defaults(func=cmd_agent_install)
    s = ssub.add_parser("uninstall", help="卸载包（移除导入知识）")
    s.add_argument("--pack", required=True)
    s.set_defaults(func=cmd_agent_uninstall)
    s = ssub.add_parser("registry", help="永久登记簿（可按标签/状态查）")
    s.add_argument("--query", default=None)
    s.add_argument("--tag", default=None)
    s.add_argument("--state", default=None,
                   choices=["exported", "installed", "removed", "verified"])
    s.set_defaults(func=cmd_agent_registry)
    s = ssub.add_parser("mark", help="给包打标记（永久保存）")
    s.add_argument("--pack", required=True, help="package_id")
    s.add_argument("--tags", default=None)
    s.add_argument("--note", default=None)
    s.add_argument("--state", default=None,
                   choices=["exported", "installed", "removed", "verified"])
    s.add_argument("--version", type=int, default=None)
    s.set_defaults(func=cmd_agent_mark)

    # knowledge
    sp = sub.add_parser("knowledge", help="离线知识库（硬编码能力层）")
    ssub = sp.add_subparsers(dest="sub", required=True)
    s = ssub.add_parser("search", help="检索知识/意图模板")
    s.add_argument("--query", required=True)
    s.add_argument("--limit", type=int, default=5)
    s.add_argument("--tag", default=None)
    s.set_defaults(func=cmd_knowledge_search)
    s = ssub.add_parser("scenes", help="识别文本场景（硬编码关键词）")
    s.add_argument("--text", required=True)
    s.set_defaults(func=cmd_knowledge_scenes)
    s = ssub.add_parser("list", help="列出全部条目")
    s.add_argument("--kind", default=None,
                   choices=["knowledge", "intent", "group"])
    s.set_defaults(func=cmd_knowledge_list)
    s = ssub.add_parser("grow", help="自我成长：沉淀一条知识（写审计）")
    s.add_argument("--agent", required=True)
    s.add_argument("--uid", required=True)
    s.add_argument("--tags", required=True, help="逗号分隔")
    s.add_argument("--text", required=True)
    s.set_defaults(func=cmd_knowledge_grow)

    # audit
    sp = sub.add_parser("signal", help="跨进程信号：投递 / 读取（带 TTL）")
    ssub = sp.add_subparsers(dest="sub", required=True)
    s = ssub.add_parser("send", help="投递信号")
    s.add_argument("--agent", required=True)
    s.add_argument("--from", dest="from_uid", required=True)
    s.add_argument("--to", default=None, help="接收方；省略为广播")
    s.add_argument("--signal", required=True,
                   help="信号类型，如 handoff / request / alert")
    s.add_argument("--payload", default=None, help="JSON 字符串")
    s.add_argument("--ttl", type=int, default=300, help="存活秒数（默认 300）")
    s.set_defaults(func=cmd_signal_send)

    s = ssub.add_parser("read", help="读取未读信号")
    s.add_argument("--agent", required=True)
    s.add_argument("--reader", default=None, help="读者身份（过滤点对点信号）")
    s.add_argument("--limit", type=int, default=50)
    s.add_argument("--consume", action="store_true", help="读取后标记已读")
    s.set_defaults(func=cmd_signal_read)

    sp = sub.add_parser("audit", help="审计")
    ssub = sp.add_subparsers(dest="sub", required=True)
    s = ssub.add_parser("tail", help="最近 N 条")
    s.add_argument("--n", type=int, default=10)
    s.set_defaults(func=cmd_audit_tail)
    s = ssub.add_parser("verify", help="校验链")
    s.set_defaults(func=cmd_audit_verify)

    return p


MAIN_ONLY_COMMANDS = {
    "init": "建库",
    "demo": "最小闭环演示",
    "pick": "3D 射线拾取",
    "ingest-cad": "导入 DWG/DXF",
}


def _split_global_opts(argv):
    """拆出 --db / --init，返回 (db_value, 其余 token)。"""
    db = None
    rest = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--db":
            if i + 1 < len(argv):
                db = argv[i + 1]
            i += 2
            continue
        if a.startswith("--db="):
            db = a.split("=", 1)[1]
            i += 1
            continue
        if a == "--init":
            i += 1
            continue
        rest.append(a)
        i += 1
    return db, rest


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    _db, rest = _split_global_opts(argv)
    if rest and rest[0] in MAIN_ONLY_COMMANDS:
        target = f"python main.py --db {_db}" if _db else "python main.py"
        print(f"✗ {rest[0]} 是 main.py 的命令"
              f"（{MAIN_ONLY_COMMANDS[rest[0]]}），不在 cli.py")
        print(f"  试: {target} {rest[0]}")
        return 2

    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "cmd", None):
        parser.print_help()
        print("\n示例：")
        print('  python cli.py --init family create --name "张氏家族"')
        print("  python cli.py carrier add --type local --location D:/pmm-store")
        print("  python cli.py migrate --agent PMM-... --to 2")
        print("  python cli.py audit verify")
        print("  （建库 / demo / 3D 拾取 / CAD 导入在 main.py："
              "python main.py demo）")
        return 0
    return _with_db(args, args.func)


if __name__ == "__main__":
    sys.exit(main())