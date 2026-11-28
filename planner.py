"""PMM 规划器 —— 规则版智能体编排（MVP）

目标：把一句自然语言目标拆成「工具调用序列」并执行，
跑通 感知（记忆检索）→ 计划 → 工具 → 结果 的闭循环。

边界（MVP，不吹牛）：
  * 规则匹配，不是 LLM；规则集中在 plan() 里，换 LLM 时只替换这一层
  * 只读工具可以自动规划；写工具（memory.add / creative.run）
    只在目标里出现明确动作词时才进计划
  * 工具自身走 api.py，权限判定与审计链完全不变
  * 每次规划写一条审计（action_type='read', target='agent_plan'）

用法：
  from planner import plan, execute, run
  steps = plan("帮我找全家福")
  res = run(conn, agent_uid, "帮我找全家福")
"""
from __future__ import annotations

import sqlite3
from typing import Optional

from agent_design import ensure_default_design
from audit import log
from learning import failure_hints, record_experience
from tools import run_tool

__all__ = ["plan", "execute", "run", "TASK_TYPES", "query_from_goal"]

TASK_TYPES = ("family_story", "genealogy", "photo_narrative", "education")

_LEAD_WORDS = ("帮我", "帮忙", "麻烦", "请", "我想", "我要",
               "查一下", "查查", "找一下", "找找", "看一下", "看看",
               "搜索", "检索", "查", "找", "并", "然后", "顺便", "再")

_TASK_HINTS = (
    ("家谱", "genealogy"), ("族谱", "genealogy"),
    ("照片", "photo_narrative"), ("相册", "photo_narrative"),
    ("教育", "education"), ("故事", "family_story"),
    ("回忆录", "family_story"),
)


def _clean_query(goal: str) -> str:
    q = (goal or "").strip()
    # 反复剥掉动词前缀：「帮我找…」「请查一下…」要剥两层
    changed = True
    while changed:
        changed = False
        for w in sorted(_LEAD_WORDS, key=len, reverse=True):
            if q.startswith(w):
                q = q[len(w):].strip()
                changed = True
                break
    for w in ("的记忆", "记忆", "回忆"):
        q = q.replace(w, "")
    for suffix in ("的事情", "的事", "的记录", "的资料", "相关内容"):
        if q.endswith(suffix):
            q = q[: -len(suffix)]
            break
    return q.strip("，,。. 的")


def _memory_query(goal: str) -> str:
    """复合目标里只取"检索那一句"，避免把"生成家谱"带进查询词。"""
    import re
    clauses = [c for c in re.split(r"[，,；;。、]+", goal or "") if c.strip()]
    for clause in clauses:
        if any(k in clause for k in ("记忆", "回忆", "记得", "找", "查",
                                     "搜索", "看看")):
            q = _clean_query(clause)
            if q:
                return q
    return _clean_query(goal) or (goal or "")


def _infer_task_type(goal: str) -> str:
    for key, task in _TASK_HINTS:
        if key in goal:
            return task
    return "family_story"


def query_from_goal(goal: str) -> str:
    """公开的检索词提取（供仿生器官/界面复用）。"""
    return _memory_query(goal)


def _filter_steps(steps: list[dict], allowed: Optional[set]) -> list[dict]:
    """按能力设计过滤工具；全部被过滤时退回 person.info（底座）。"""
    if not allowed:
        return steps
    kept = [s for s in steps if s["tool"] in allowed]
    if kept:
        return kept
    if "person.info" in allowed:
        return [{"tool": "person.info", "args": {}}]
    return []


def plan(goal: str, allowed: Optional[set] = None) -> list[dict]:
    """把目标拆成工具调用序列。

    复合意图必须**合并**而不是 elif 吞掉：
    「帮我找全家福，并生成一份家谱」要同时得到检索与生成两步。
    allowed 为能力设计派生的工具白名单。
    """
    g = goal or ""
    steps: list[dict] = []

    def add(group: list[dict]) -> None:
        for step in group:
            if all(s["tool"] != step["tool"] for s in steps):
                steps.append(step)

    query = _memory_query(g)

    if any(k in g for k in ("生成", "写一", "写个", "故事", "家谱", "族谱",
                            "回忆录", "相册", "教育")):
        add([{"tool": "value_kernel.show", "args": {}},
             {"tool": "creative.run",
              "args": {"task_type": _infer_task_type(g)}}])

    if any(k in g for k in ("怎么", "如何", "知识", "流程", "注意",
                            "方法", "办法", "为什么")):
        add([{"tool": "knowledge.search",
              "args": {"query": query, "limit": 3}}])

    if any(k in g for k in ("上次", "之前", "继续", "说到哪", "会话")):
        add([{"tool": "session.recent", "args": {"limit": 5}}])

    if any(k in g for k in ("授权", "遗嘱", "预嘱", "协议", "伦理")):
        add([{"tool": "authorization.list", "args": {}}])

    if any(k in g for k in ("载体", "副本", "迁移", "回滚")):
        add([{"tool": "carrier.list", "args": {}},
             {"tool": "migration.list", "args": {}}])

    if any(k in g for k in ("连续性", "体检", "健康", "检查")):
        add([{"tool": "continuity.run", "args": {}}])

    if any(k in g for k in ("记忆", "回忆", "记得", "找", "查", "搜索")):
        add([{"tool": "memory.search",
              "args": {"query": query, "limit": 10}},
             {"tool": "person.info", "args": {}}])

    if not steps:
        add([{"tool": "person.info", "args": {}},
             {"tool": "memory.search",
              "args": {"query": query, "limit": 5}}])

    return _filter_steps(steps, allowed)


def execute(conn: sqlite3.Connection, agent_uid: str,
            steps: list[dict]) -> list[dict]:
    """按序执行计划。单步失败不中断，结果里带 error。"""
    results = []
    for step in steps:
        name = step.get("tool")
        args = step.get("args") or {}
        try:
            data = run_tool(conn, agent_uid, name, **args)
            results.append({"tool": name, "args": args, "ok": True,
                            "result": data})
        except Exception as e:
            results.append({"tool": name, "args": args, "ok": False,
                            "error": f"{type(e).__name__}: {e}"})
    return results


def run(conn: sqlite3.Connection, agent_uid: str, goal: str) -> dict:
    """按能力设计规划 + 执行 + 审计；连续失败的工具会被自动降级。"""
    design = ensure_default_design(conn, agent_uid)
    hints = failure_hints(conn, agent_uid)
    pruned = sorted(set(design["tools"]) & set(hints))
    allowed = set(design["tools"]) - set(hints)
    steps = plan(goal, allowed=allowed)
    log(conn, agent_uid, "self", "read", "agent_plan", agent_uid,
        detail={"goal": goal, "steps": [s["tool"] for s in steps],
                "design_uid": design["design_uid"],
                "design_version": design["version_no"],
                "abilities": design["abilities"],
                "pruned_tools": pruned, "failure_hints": hints})
    conn.commit()
    results = execute(conn, agent_uid, steps)
    ok = all(r["ok"] for r in results)
    run_uid = record_experience(conn, agent_uid, goal, design, results, ok)
    return {"goal": goal, "plan": steps, "results": results,
            "ok": ok, "design": design,
            "pruned_tools": pruned,
            "experience_uid": run_uid}


# ============================================================
# 自查
# ============================================================

if __name__ == "__main__":
    import os
    import sys
    import tempfile

    from audit import verify_chain
    from core import add_memory, create_family, create_person
    from db import init_db

    db_path = os.path.join(tempfile.gettempdir(), "pmm_planner_selfcheck.db")
    for suffix in ("", "-wal", "-shm"):
        f = db_path + suffix
        if os.path.exists(f):
            os.remove(f)

    conn = init_db(db_path)
    fam_uid, fam_id = create_family(conn, "张氏家族", "CN-4403")
    a_uid, _ = create_person(conn, "张三", family_node_id=fam_id)
    add_memory(conn, a_uid, "1990年全家福", event_time="1990-06-01")
    add_memory(conn, a_uid, "父亲教我修自行车",
               memory_type="procedural", event_time="1995-08-15")

    failures: list[str] = []
    checks: list[str] = []

    def expect(label, actual, want) -> None:
        checks.append(label)
        ok = actual == want
        if not ok:
            failures.append(label)
        print(f"  {'✓' if ok else '✗'} {label}: {actual}（期望 {want}）")

    print("=" * 60)
    print("planner.py 自查")
    print("=" * 60)

    print("\n① 检索计划")
    steps = plan("帮我找全家福")
    print(f"  plan = {[s['tool'] for s in steps]}")
    expect("第一步是检索", steps[0]["tool"], "memory.search")
    expect("查询词", steps[0]["args"]["query"], "全家福")
    res = run(conn, a_uid, "帮我找全家福")
    hits = res["results"][0]["result"]
    print(f"  命中: {[h['title'] for h in hits]}")
    expect("检索到记忆", len(hits) >= 1, True)
    expect("检索工具 ok", res["results"][0]["ok"], True)

    print("\n② 创造计划（先读价值内核，再生成）")
    res = run(conn, a_uid, "生成一份家谱")
    plan_tools = [s["tool"] for s in res["plan"]]
    print(f"  plan = {plan_tools}")
    expect("计划包含价值内核", "value_kernel.show" in plan_tools, True)
    expect("计划包含生成", "creative.run" in plan_tools, True)
    gen = next(r for r in res["results"] if r["tool"] == "creative.run")
    print(f"  生成结果: {gen['result']['task_status']}/"
          f"{gen['result']['publish_status']}")
    expect("生成成功", gen["result"]["task_status"], "done")
    expect("生成已发布", gen["result"]["publish_status"], "authorized")

    print("\n③ 载体 / 迁移计划")
    res = run(conn, a_uid, "看看载体和迁移记录")
    tools = [r["tool"] for r in res["results"]]
    print(f"  执行 = {tools}")
    expect("查载体", "carrier.list" in tools, True)
    expect("查迁移", "migration.list" in tools, True)

    print("\n④ 连续性计划")
    res = run(conn, a_uid, "做一次连续性检查")
    cont = res["results"][0]["result"]
    print(f"  continuity = {cont}")
    expect("连续性全通过", cont["all_pass"], True)

    print("\n⑤ 缺省目标回退")
    res = run(conn, a_uid, "你好")
    tools = [r["tool"] for r in res["results"]]
    print(f"  执行 = {tools}")
    expect("回退到主体信息", tools[0], "person.info")

    print("\n⑥ 写工具不误触发")
    expect("普通检索计划不含 memory.add",
           "memory.add" in [s["tool"] for s in plan("找全家福")], False)

    print("\n⑦ 复合意图合并（不能用 elif 吞掉）")
    steps = plan("帮我找全家福，然后生成一份家谱")
    tools = [s["tool"] for s in steps]
    print(f"  plan = {tools}")
    expect("同时包含检索", "memory.search" in tools, True)
    expect("同时包含生成", "creative.run" in tools, True)
    expect("没有重复工具", len(tools), len(set(tools)))
    mem_step = next((s for s in steps if s["tool"] == "memory.search"), None)
    expect("检索词只取子句", mem_step["args"]["query"] if mem_step else None,
           "全家福")

    steps = plan("老照片怎么整理")
    tools = [s["tool"] for s in steps]
    expect("知识规则命中", "knowledge.search" in tools, True)

    steps = plan("上次我们说到哪了")
    tools = [s["tool"] for s in steps]
    expect("会话上下文规则", "session.recent" in tools, True)

    print("\n⑧ 经验记录（海马体：去重窗口）")
    from learning import list_experience
    n0 = len(list_experience(conn, a_uid, limit=200))
    r1 = run(conn, a_uid, "找全家福")
    n1 = len(list_experience(conn, a_uid, limit=200))
    print(f"  experience={r1['experience_uid']}  {n0} → {n1}")
    expect("新增一条经验", n1, n0 + 1)
    r2 = run(conn, a_uid, "找全家福")
    n2 = len(list_experience(conn, a_uid, limit=200))
    expect("窗口内同目标去重", n2, n1)
    expect("复用同一编号", r2["experience_uid"], r1["experience_uid"])

    print("\n⑨ 经验驱动规划（连续失败的工具降级）")
    from learning import record_experience
    for g in ("找爷爷的照片", "找爷爷的地址"):
        record_experience(conn, a_uid, g,
                          {"design_uid": "AGD-TEST", "version_no": 1},
                          [{"tool": "memory.search", "ok": False,
                            "error": "Timeout"}], False)
    res = run(conn, a_uid, "找全家福")
    tools = [s["tool"] for s in res["plan"]]
    print(f"  plan = {tools}  pruned = {res.get('pruned_tools')}")
    expect("失败工具被降级", "memory.search" in tools, False)
    expect("剪枝被记录",
           "memory.search" in (res.get("pruned_tools") or []), True)

    print("\n⑩ 设计限制（唯一性：能力决定功能）")
    from agent_design import design_agent
    design_agent(conn, a_uid, ["memory"], principles="只保留记忆能力")
    res = run(conn, a_uid, "生成一份家谱")
    tools = [s["tool"] for s in res["plan"]]
    print(f"  plan = {tools}  design={res['design']['design_uid']}")
    expect("不含 creative.run", "creative.run" in tools, False)
    expect("只出现记忆/底座工具",
           all(t in {"memory.search", "memory.list", "memory.add",
                     "person.info"} for t in tools), True)
    expect("设计编号透传", res["design"]["design_uid"].startswith("AGD-"), True)

    print("\n⑪ 审计链")
    chain = verify_chain(conn)
    print(f"  {chain}")
    expect("链完整", bool(chain.get("ok")), True)

    conn.close()
    for suffix in ("", "-wal", "-shm"):
        f = db_path + suffix
        if os.path.exists(f):
            os.remove(f)

    print("\n" + "=" * 60)
    if failures:
        print(f"✗ {len(failures)} 项不一致: {'、'.join(failures)}")
        sys.exit(1)
    print(f"✓ planner.py 自查完成（{len(checks)} 项预期全一致）")
    print("=" * 60)
