# -*- coding: utf-8 -*-
"""精准上下文注入

思路借鉴 agentmemory 的 smart-search + Top-K 注入，但保持纯本地、零外部依赖：
  * 词面命中（FTS5 bm25 / LIKE）与向量兜底各给一个基础相关度
  * 叠加 importance（0-10）与时间衰减
  * 只取 Top-K；重要性阈值**按该主体的记忆分布自适应**（不是写死的绝对值）
  * 受字符预算约束；超预算**显式报告丢弃条数**，不静默丢弃

为什么阈值要自适应：
  importance 由类型基线决定（value 9 / emotional 7 / episodic 5 / semantic 4 /
  procedural 3）。若写死"重要性 ≥ 6"，只有 episodic 的人（基线 5）会一条都进不去，
  生成时反而没有上下文；而只有 value 的人（基线 9）又会把全部记忆灌进去。
  因此取候选重要性的 75 分位，夹在 [MIN_FLOOR, HIGH_CAP] 之间：
    * MIN_FLOOR 保证低价值记忆（procedural）在必要时仍可入选；
    * HIGH_CAP 保证高基线主体不会被过度过滤；
    * 75 分位让"重要的一半"优先，而分布整体偏低时阈值随之下降。
  另外始终保底 1 条：只要有候选就一定有上下文，并在返回值里标明 threshold/fallback。

用法：
    from context import build_injection
    ctx = build_injection(conn, agent_uid, "全家福 故事")
    ctx["text"]       # 可直接拼进 system prompt；无候选时为 None
    ctx["threshold"]  # 本次实际使用的重要性阈值
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Optional

from retrieval import search_memories, search_semantic

MAX_INJECT = 3
CHAR_BUDGET = 1200
CANDIDATE_LIMIT = 20
SUMMARY_CHARS = 160

MIN_FLOOR = 3      # 绝对地板：低于此值视为噪声
HIGH_CAP = 7       # 阈值上限：避免高基线主体被过度过滤
PERCENTILE = 0.75  # 相对阈值取候选重要性的分位数

# 没有人工打分时的类型基线（0-10）
TYPE_BASELINE = {
    "value": 9,
    "emotional": 7,
    "episodic": 5,
    "semantic": 4,
    "procedural": 3,
}
DEFAULT_IMPORTANCE = 5

_HEADER = "以下是与当前任务相关的历史记忆（按重要性排序，仅作参考，不要编造细节）："


def default_importance(memory_type: str) -> int:
    """按记忆类型给 importance 基线。"""
    return TYPE_BASELINE.get(str(memory_type or ""), DEFAULT_IMPORTANCE)


# ---------------------------------------------------------------- 打分
def _age_days(row) -> float:
    raw = None
    try:
        raw = row["event_time"] or row["created_at"]
    except (IndexError, KeyError):
        return 3650.0
    if not raw:
        return 3650.0
    for fmt, cut in (("%Y-%m-%d", 10), ("%Y-%m-%d %H:%M:%S", 19),
                     ("%Y-%m-%dT%H:%M:%S", 19)):
        try:
            dt = datetime.strptime(str(raw)[:cut], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 86400.0)
    return 3650.0


def _recency(row) -> float:
    return 1.0 / (1.0 + _age_days(row) / 365.0)


def importance_of(row) -> int:
    try:
        val = row["importance"]
    except (IndexError, KeyError):
        val = None
    if val is None:
        try:
            return default_importance(row["memory_type"])
        except (IndexError, KeyError):
            return DEFAULT_IMPORTANCE
    try:
        return max(0, min(10, int(val)))
    except (TypeError, ValueError):
        return DEFAULT_IMPORTANCE


def rank_candidates(conn: sqlite3.Connection, agent_uid: str, query: str,
                    limit: int = CANDIDATE_LIMIT) -> list:
    """返回 [(score, rel, row)]，按分数从高到低；同分按 importance、id 稳定排序。

    rel 是"词面/向量相关度"（0~1），供调用方判断"是否与查询强相关"。
    """
    q = (query or "").strip()
    rel: dict = {}
    rows: dict = {}

    if q:
        for i, r in enumerate(search_memories(conn, agent_uid, q, limit=limit)):
            rows[r["memory_uid"]] = r
            rel[r["memory_uid"]] = max(rel.get(r["memory_uid"], 0.0), 1.0 - i * 0.02)
        for i, r in enumerate(search_semantic(conn, agent_uid, q, limit=limit)):
            rows.setdefault(r["memory_uid"], r)
            rel[r["memory_uid"]] = max(rel.get(r["memory_uid"], 0.0), 0.70 - i * 0.02)

    if not rows:
        # 无查询词或检索无果：按 importance + 新近度取候选
        for r in conn.execute(
            """SELECT * FROM memory_item
               WHERE agent_uid=? AND status='normal'
                 AND privacy_level IN ('family','public')
               ORDER BY importance DESC, id DESC LIMIT ?""",
            (agent_uid, limit),
        ):
            rows[r["memory_uid"]] = r
    elif len(rows) < limit:
        # 命中太少时用高重要性记忆补位，避免上下文过薄
        for r in conn.execute(
            """SELECT * FROM memory_item
               WHERE agent_uid=? AND status='normal'
                 AND privacy_level IN ('family','public')
               ORDER BY importance DESC, id DESC LIMIT ?""",
            (agent_uid, limit),
        ):
            if len(rows) >= limit:
                break
            rows.setdefault(r["memory_uid"], r)

    scored = []
    for uid, r in rows.items():
        rel_score = rel.get(uid, 0.0)
        score = (0.55 * rel_score
                 + 0.35 * (importance_of(r) / 10.0)
                 + 0.10 * _recency(r))
        scored.append((score, rel_score, r))
    scored.sort(key=lambda x: (-x[0], -importance_of(x[2]), -int(x[2]["id"])))
    return scored


def adaptive_threshold(importances: list) -> int:
    """按候选重要性分布算阈值：75 分位，夹在 [MIN_FLOOR, HIGH_CAP]。"""
    if not importances:
        return MIN_FLOOR
    ordered = sorted(importances)
    idx = int(round(PERCENTILE * (len(ordered) - 1)))
    return max(MIN_FLOOR, min(HIGH_CAP, ordered[idx]))


def _line(row, imp: int) -> str:
    try:
        summary = (row["content_summary"] or "").strip()
        title = (row["title"] or "").strip()
        mtype = row["memory_type"]
        when = row["event_time"] or ""
    except (IndexError, KeyError):
        summary, title, mtype, when = "", "", "?", ""
    body = summary or title
    if len(body) > SUMMARY_CHARS:
        body = body[:SUMMARY_CHARS] + "…"
    meta = f"{mtype}，重要性 {imp}/10" + (f"，{when}" if when else "")
    uid = ""
    try:
        uid = row["memory_uid"]
    except (IndexError, KeyError):
        uid = ""
    tag = f"[{uid}] " if uid else ""  # uid 本身已带 MEM- 前缀
    return f"{tag}（{meta}）{body}"


def build_injection(conn: sqlite3.Connection, agent_uid: str, query: str,
                    *, max_items: int = MAX_INJECT,
                    min_importance: Optional[int] = None,
                    char_budget: int = CHAR_BUDGET) -> dict:
    """挑选记忆并拼成提示词片段。

    min_importance:
      * None（默认）→ 按候选分布自适应（adaptive_threshold）
      * 传入整数   → 用显式阈值（调用方自己负责）

    返回 {"text", "items", "dropped", "chars", "threshold", "auto_threshold", "fallback"}
      dropped 含三类：低于阈值、超出 Top-K、超出字符预算
      fallback=True 表示阈值内无候选，最终保底注入了分数最高的一条
    """
    empty = {"text": None, "items": [], "dropped": 0, "chars": 0,
             "threshold": MIN_FLOOR, "auto_threshold": min_importance is None,
             "fallback": False}
    if not agent_uid:
        return empty

    candidates = rank_candidates(conn, agent_uid, query)
    if not candidates:
        return empty

    auto = min_importance is None
    threshold = (adaptive_threshold([importance_of(r) for _s, _r, r in candidates])
                 if auto else int(min_importance))

    # 最相关的那一条无条件保留（即使重要性低于阈值）：查询本身是最强信号
    bypass_uid = None
    if auto:
        best_rel = max((r for _s, r, _row in candidates), default=0.0)
        if best_rel >= 0.7:  # 至少要有真实词面/向量命中
            for _s, rel_score, row in candidates:
                if rel_score >= best_rel:
                    bypass_uid = row["memory_uid"]
                    break

    picked: list = []
    dropped = 0
    chars = 0
    for score, rel_score, row in candidates:
        imp = importance_of(row)
        keep = imp >= threshold or row["memory_uid"] == bypass_uid
        if not keep or len(picked) >= max(1, int(max_items)):
            dropped += 1
            continue
        line = _line(row, imp)
        if chars + len(line) + 1 > int(char_budget):
            dropped += 1
            continue
        picked.append((row, imp, line, score))
        chars += len(line) + 1

    fallback = False
    if not picked:
        # 保底：至少给一条分数最高的，避免"阈值把上下文清空"
        score, _rel, row = candidates[0]
        line = _line(row, importance_of(row))
        if len(line) <= int(char_budget):
            picked.append((row, importance_of(row), line, score))
            chars = len(line) + 1
            fallback = True
            dropped = max(0, dropped - 1)  # 这条原本计入了 dropped

    if not picked:
        return {**empty, "threshold": threshold, "auto_threshold": auto,
                "dropped": dropped}

    lines = [_HEADER]
    items = []
    for i, (row, imp, line, score) in enumerate(picked, 1):
        lines.append(f"[{i}] {line}")
        items.append({
            "memory_uid": row["memory_uid"],
            "title": row["title"],
            "memory_type": row["memory_type"],
            "importance": imp,
            "event_time": row["event_time"],
            "score": round(score, 4),
        })
    return {"text": "\n".join(lines), "items": items,
            "dropped": dropped, "chars": chars,
            "threshold": threshold, "auto_threshold": auto,
            "fallback": fallback}


# ---------------------------------------------------------------- 自查
if __name__ == "__main__":
    import os
    import tempfile

    import db
    from core import add_memory, create_family, create_person

    tmp = os.path.join(tempfile.mkdtemp(), "ctx.db")
    conn = db.init_db(tmp)
    _fam_uid, fam_id = create_family(conn, "上下文验收家族")
    uid, _iid = create_person(conn, "张三", fam_id)

    add_memory(conn, uid, "1998 年春节全家福", memory_type="episodic",
               content_summary="在北京照相馆拍的全家福，父亲穿着中山装",
               event_time="1998-02-01")
    add_memory(conn, uid, "家里的价值观", memory_type="value",
               content_summary="家庭优先，不欠人情", event_time="2020-01-01")
    add_memory(conn, uid, "换灯泡的方法", memory_type="procedural",
               content_summary="先断电，再拧下来")

    print("=" * 60)
    print("context.py 自查")
    print("=" * 60)

    # ① 混合分布：value(9) 因重要性入选，最相关的 episodic(5) 因"最强相关"保留
    a = build_injection(conn, uid, "全家福")
    print(f"\n① 混合分布：阈值={a['threshold']}（自适应={a['auto_threshold']}）"
          f" 命中 {len(a['items'])} 条，丢弃 {a['dropped']}，{a['chars']} 字")
    for i in a["items"]:
        print(f"   [{i['importance']}] {i['title']}")
    titles = [i["title"] for i in a["items"]]
    assert "家里的价值观" in titles, "value(9) 应入选"
    assert "1998 年春节全家福" in titles, "最相关的记忆应被保留（bypass）"
    assert "换灯泡的方法" not in titles, "procedural(3) 应被过滤"

    # ② 全员低基线（只有 episodic）：不得清空
    uid2, _ = create_person(conn, "李四", fam_id)
    for k in range(3):
        add_memory(conn, uid2, f"回忆 {k}", memory_type="episodic",
                   content_summary=f"低基线记忆 {k}")
    b = build_injection(conn, uid2, "回忆")
    print(f"\n② 全员 episodic(5)：阈值={b['threshold']} 命中 {len(b['items'])} 条"
          f"（不得为 0）")
    assert b["items"], "低基线主体也必须拿到上下文"

    # ③ 全员 procedural(3)：阈值落到地板，仍给一条
    uid3, _ = create_person(conn, "王五", fam_id)
    add_memory(conn, uid3, "做饭步骤", memory_type="procedural",
               content_summary="先洗米再煮")
    c3 = build_injection(conn, uid3, "做饭")
    print(f"\n③ 只有 procedural(3)：阈值={c3['threshold']} 命中 {len(c3['items'])} 条"
          f" 保底={c3['fallback']}")

    # ④ 显式阈值覆盖
    d = build_injection(conn, uid, "全家福", min_importance=9)
    print(f"\n④ 显式 min_importance=9：阈值={d['threshold']} 命中 {len(d['items'])} 条")
    assert all(i["importance"] >= 9 for i in d["items"])

    # ⑤ 预算
    e = build_injection(conn, uid, "全家福", char_budget=40)
    print(f"\n⑤ 预算 40 字：{e['chars']} 字，丢弃 {e['dropped']} 条")

    # ⑥ 确定性
    f1 = build_injection(conn, uid, "全家福")
    f2 = build_injection(conn, uid, "全家福")
    print(f"\n⑥ 两次调用一致：{f1['text'] == f2['text']}")
    assert f1["text"] == f2["text"]

    conn.close()
    print("\n✓ context.py 自查完成")
