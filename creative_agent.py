"""PMM 创造力智能体 - 双模式版 (离线硬编码 + 本地大模型增强)"""
from __future__ import annotations
import hashlib, json, sqlite3, uuid
from pathlib import Path
from typing import Optional

from audit import log
from creative_check import run_all_checks, publish, GENERATOR_MARKER
from agent_design import get_design
from persona import get_persona
from llm_client import generate_text

__all__ = [
    "ensure_creative_agent", "run_creative_task",
    "list_tasks", "get_task", "get_output", "revoke_output",
    "VALID_TASK_TYPES", "DEFAULT_TASK_TYPES",
]

VALID_TASK_TYPES = {"family_story", "genealogy", "photo_narrative", "education", "other"}
DEFAULT_TASK_TYPES = ["family_story", "genealogy", "photo_narrative"]


def _new_uid(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12].upper()}"


def _json_str(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True)


def _sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


class CreativeRefused(ValueError):
    """请求本身触碰底线（例如主题里含禁忌词）：在生成之前就拒绝。"""


def ensure_creative_agent(conn: sqlite3.Connection, agent_uid: str) -> str:
    row = conn.execute(
        "SELECT creative_uid FROM creative_agent WHERE agent_uid=? AND status!='disabled'",
        (agent_uid,),
    ).fetchone()
    if row:
        return row["creative_uid"]

    body = conn.execute(
        "SELECT instance_uid FROM agent_instance WHERE agent_uid=? AND agent_type='identity'",
        (agent_uid,),
    ).fetchone()
    if not body:
        raise RuntimeError(f"本体实例不存在: {agent_uid}")

    creative_uid = f"{agent_uid}-C01"
    conn.execute(
        """INSERT INTO creative_agent
               (creative_uid, agent_uid, parent_instance_uid, status, allowed_scenes)
           VALUES (?, ?, ?, ?, ?)""",
        (creative_uid, agent_uid, body["instance_uid"], "limited", _json_str(DEFAULT_TASK_TYPES)),
    )
    conn.commit()
    return creative_uid


def run_creative_task(conn: sqlite3.Connection, agent_uid: str,
                      task_type: str = "family_story",
                      requester: str = "self",
                      approver: Optional[str] = None,
                      auto_publish: bool = False,
                      topic: Optional[str] = None) -> dict:
    if task_type not in VALID_TASK_TYPES:
        raise ValueError(f"非法 task_type: {task_type}")

    creative_uid = ensure_creative_agent(conn, agent_uid)

    # 0. 输入级拦截：请求主题本身就碰到禁忌，直接拒绝（不生成、不发布、只留痕）
    topic_text = (topic or "").strip()
    if topic_text:
        guard = get_persona(conn, agent_uid)
        taboo_hits = [w for w in guard.get("taboo_words", [])
                      if w and w in topic_text]
        if taboo_hits:
            log(conn, agent_uid, requester, "create", "creative_task", None,
                result="blocked",
                detail={"op": "refuse_topic", "topic": topic_text,
                        "hits": taboo_hits})
            conn.commit()
            raise CreativeRefused(
                f"这个请求触碰了家里的底线：{'、'.join(taboo_hits)}")

    # 1. 建任务
    task_uid = _new_uid("TASK")
    conn.execute(
        """INSERT INTO creative_task
               (task_uid, agent_uid, creative_uid, task_type, requester_id, status)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (task_uid, agent_uid, creative_uid, task_type, requester, "generating"),
    )
    conn.commit()

    # 2. 精准上下文注入：Top-K + 重要性阈值 + 字符预算
    from context import build_injection
    injection = build_injection(conn, agent_uid, topic_text or task_type)
    ctx = injection["text"] or "（暂无相关核心记忆）"
    injected_uids = [it["memory_uid"] for it in injection["items"]]
    ctx_brief = "；".join(it["title"] for it in injection["items"]) or "（暂无核心记忆）"

    # 3. 提取设计与画像
    design = get_design(conn, agent_uid) or {}
    persona = get_persona(conn, agent_uid)

    principles = design.get("principles", "无特定原则")
    humor = persona.get("humor_style", "中性")
    taboo = "、".join(persona.get("taboo_words", []))

    # ============================================================
    # 4. 双模式生成 (大模型增强 vs 本地规则兜底)
    # ============================================================

    # 尝试构建 Prompt 并调用大模型
    system_prompt = (
        f"你是【{agent_uid}】的数字记忆体。请以第一人称，模仿本人的口吻生成内容。\n"
        f"你的行事原则是：{principles}。\n"
        f"你的说话风格是：{humor}。\n"
        f"你【绝对不能】使用以下词汇：{taboo}。\n"
        f"【溯源规则】若陈述历史事实，请在句末用 [MEM-编号] 标注来源；\n"
        f"只能引用下面【历史记忆背景】里出现过的编号，禁止编造编号。\n"
        f"请基于以下记忆背景完成任务，字数在300字左右，要生动感人。\n\n"
        f"【历史记忆背景】\n{ctx}"
    )
    user_prompt = (f"请为我生成一段关于【{task_type}】的内容。"
                   + (f"主题：{topic_text}" if topic_text else ""))

    llm_result = generate_text(system_prompt, user_prompt)

    if llm_result:
        # 模式 A：本地大模型生成成功
        output_text = (
            f"{GENERATOR_MARKER}\n"
            f"{llm_result}\n"
            f"---\n"
            f"[系统注：本内容由本地大模型增强生成]"
        )
    else:
        # 模式 B：离线硬编码兜底
        if task_type == "family_story":
            opening = f"这是一段关于家族记忆的回忆。"
            if humor == "稳重":
                opening += "时光荏苒，但过往的岁月依然历历在目。"
            elif humor == "幽默":
                opening += "回想起当年，真是趣事一箩筐。"

            body = f"\n在我的记忆中，最深刻的事情是：{ctx_brief}。"
            if principles:
                body += f"\n一直以来，我都秉持着这样一个原则：{principles}。"

            closing = "\n希望这些回忆和教诲，能一代代传承下去。"
            llm_result_fallback = opening + body + closing

        elif task_type == "genealogy":
            llm_result_fallback = f"【家族谱系档案】\n根据目前记录，核心事件包括：\n- {ctx_brief}\n（家谱整理中，遵循原则：{principles}）"
        else:
            llm_result_fallback = f"【系统生成内容】\n基于任务类型 {task_type} 生成。\n参考记忆：{ctx_brief}"

        output_text = (
            f"{GENERATOR_MARKER}\n"
            f"{llm_result_fallback}\n"
            f"---\n"
            f"[系统注：本内容由纯本地规则引擎生成，已自动应用风格配置]"
        )

    # 5. 保存文件
    output_uid = _new_uid("OUT")
    from paths import app_path
    out_path = app_path("outputs") / f"{output_uid}.txt"
    out_path.parent.mkdir(exist_ok=True)
    out_path.write_text(output_text, encoding="utf-8")

    # 6. 插入输出表
    conn.execute(
        """INSERT INTO creative_output
           (output_uid, task_uid, agent_uid, content_uri, content_hash,
            signature_check, value_check, compliance_check, publish_status)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (output_uid, task_uid, agent_uid, str(out_path),
         _sha256_text(output_text), "pending", "pending", "pending", "unpublished"),
    )
    conn.commit()

    # 7. 三检查（大模型生成的内容依然要过安检！）
    check_res = run_all_checks(conn, output_uid, injected_uids=injected_uids)
    overall_ok = check_res["overall_ok"]

    # 8. 状态分流
    new_status = "review" if overall_ok else "rejected"
    conn.execute("UPDATE creative_task SET status=? WHERE task_uid=?", (new_status, task_uid))

    log(conn, agent_uid, requester, "create", "creative_output", output_uid,
        detail={"task_uid": task_uid, "task_type": task_type, "overall_ok": overall_ok, "used_llm": bool(llm_result)})
    conn.commit()

    # 9. 自动发布
    publish_status = "unpublished"
    if auto_publish and overall_ok:
        try:
            publish(conn, output_uid, approver_id=approver or requester)
            publish_status = "authorized"
            conn.execute("UPDATE creative_task SET status='done' WHERE task_uid=?", (task_uid,))
            conn.commit()
        except ValueError as e:
            print(f"  [warn] auto_publish 失败: {e}")

    final = conn.execute(
        """SELECT o.publish_status, t.status AS task_status
           FROM creative_output o
                    JOIN creative_task t ON t.task_uid = o.task_uid
           WHERE o.output_uid = ?""",
        (output_uid,),
    ).fetchone()

    return {
        "task_uid": task_uid,
        "output_uid": output_uid,
        "path": str(out_path),
        "overall_ok": overall_ok,
        "results": check_res["results"],
        "task_status": final["task_status"] if final else "unknown",
        "publish_status": final["publish_status"] if final else "unknown",
    }


def list_tasks(conn, agent_uid, status=None, limit=50):
    sql = "SELECT * FROM creative_task WHERE agent_uid=?"
    args = [agent_uid]
    if status:
        sql += " AND status=?"
        args.append(status)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    return conn.execute(sql, args).fetchall()


def get_task(conn, task_uid):
    return conn.execute("SELECT * FROM creative_task WHERE task_uid=?", (task_uid,)).fetchone()


def get_output(conn, output_uid):
    return conn.execute("SELECT * FROM creative_output WHERE output_uid=?", (output_uid,)).fetchone()


def revoke_output(conn, output_uid, actor="self", reason=""):
    conn.execute("UPDATE creative_output SET publish_status='revoked' WHERE output_uid=?", (output_uid,))
    log(conn, None, actor, "rollback", "creative_output", output_uid, detail={"reason": reason})
    conn.commit()