"""PMM 仿生智能体 —— 器官化运行时（EventBus 驱动）

把 DMGL 仿生 CAD 的"器官 + 事件总线"搬到 AGENT 上，按记忆体语境重画：

  海马体 Hippocampus   召回记忆 + 近期失败经验（只读，先感知再行动）
  大脑   Dispatcher    意图解析 → 工具步骤（按能力设计派生白名单过滤）
  审查   Reviewer      价值内核 / 伦理检查；危险动作缺约束就阻断
  执行   Executor      按每步显式参数精准调用工具（不全局误伤）
  学习   Learner       写经验（5 分钟去重 + 摘要截断）

流水：
  AGENT_GOAL → MEMORY_RECALLED → INTENT_PARSED → REVIEW_DONE
             → STEP_DONE × N → RUN_DONE → RUN_LEARNED

设计约束：
  * 器官之间只通过事件通信，不互相直接调用；新增器官只订阅事件
  * 单个器官异常不阻断整条流水（EventBus 收集错误）
  * 所有工具仍走 tools/api，权限与审计不变
  * 同步执行：Qt 界面单线程，先不引入线程池（DMGL 的跨线程坑）

用法：
  from bionic import run
  res = run(conn, agent_uid, "帮我找全家福，并生成一份家谱")
"""
from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor, as_completed

from agent_design import ensure_default_design
from db import get_conn
from event_bus import EventBus
from learning import failure_hints, list_experience, record_experience
from planner import plan, query_from_goal
from retrieval import search_memories
from tools import run_tool
from value_kernel import DEFAULT_CONSTRAINTS, get_value_kernel

__all__ = [
    "run", "EventBus",
    "HippocampusOrgan", "DispatcherOrgan", "ReviewerOrgan",
    "ExecutorOrgan", "LearnerOrgan", "GrowthOrgan",
]

# 需要价值内核兜底的"危险动作"
RISKY_TOOLS = {"creative.run", "memory.add"}

# 纯读工具：可以并行执行（每个线程用自己的连接）
PURE_READ_TOOLS = {"memory.search", "carrier.list", "migration.list",
                   "authorization.list", "value_kernel.show"}


class _Organ:
    name = "器官"

    def attach(self, bus: EventBus) -> None:  # pragma: no cover - 由子类实现
        raise NotImplementedError


class HippocampusOrgan(_Organ):
    """海马体：感知阶段召回记忆与近期失败经验。"""

    name = "海马体"

    def attach(self, bus: EventBus) -> None:
        bus.on("AGENT_GOAL", self._on_goal)

    def _on_goal(self, event: dict) -> None:
        ctx = event["payload"]
        conn, uid = ctx["conn"], ctx["agent_uid"]
        query = query_from_goal(ctx["goal"])
        from context import rank_candidates
        memories = [row for _score, _rel, row in rank_candidates(conn, uid, query, limit=5)]
        recent = list_experience(conn, uid, limit=50)
        warnings = [r["error_summary"] for r in recent if not r["ok"]][:3]
        from knowledge import search as search_knowledge
        from sessions import list_sessions
        knowledge = search_knowledge(query, limit=3) if query else []
        sessions = list_sessions(conn, uid, 3)
        ctx["recall"] = {
            "query": query,
            "memories": [{"memory_uid": m["memory_uid"], "title": m["title"],
                          "event_time": m["event_time"],
                          "importance": int(m["importance"] or 0)} for m in memories],
            "knowledge": [{"uid": k["uid"], "kind": k["kind"],
                           "text": k["text"][:60]} for k in knowledge],
            "sessions": [{"session_uid": s["session_uid"],
                          "title": s["title"], "mode": s["mode"],
                          "summary": (s["summary"] or "")[:80]}
                         for s in sessions],
            "warnings": warnings,
        }
        ctx["bus"].publish("MEMORY_RECALLED", ctx)


class DispatcherOrgan(_Organ):
    """大脑：读能力设计，把目标拆成工具步骤。"""

    name = "大脑"

    def attach(self, bus: EventBus) -> None:
        bus.on("MEMORY_RECALLED", self._on_recall)

    def _on_recall(self, event: dict) -> None:
        ctx = event["payload"]
        conn, uid = ctx["conn"], ctx["agent_uid"]
        design = ensure_default_design(conn, uid)
        hints = failure_hints(conn, uid)
        pruned = sorted(set(design["tools"]) & set(hints))
        steps = plan(ctx["goal"],
                     allowed=set(design["tools"]) - set(hints))
        ctx["design"] = design
        ctx["plan"] = steps
        ctx["pruned_tools"] = pruned
        ctx["bus"].publish("INTENT_PARSED", ctx)


class ReviewerOrgan(_Organ):
    """审查：价值内核/伦理闸门，危险动作没有约束就阻断。"""

    name = "审查"

    def attach(self, bus: EventBus) -> None:
        bus.on("INTENT_PARSED", self._on_intent)

    def _on_intent(self, event: dict) -> None:
        ctx = event["payload"]
        conn, uid = ctx["conn"], ctx["agent_uid"]
        kernel = get_value_kernel(conn, uid)
        warnings: list[str] = []
        blocked: list[str] = []

        steps = list(ctx.get("plan") or [])
        if kernel is None and any(s["tool"] in RISKY_TOOLS for s in steps):
            blocked = [s["tool"] for s in steps if s["tool"] in RISKY_TOOLS]
            steps = [s for s in steps if s["tool"] not in RISKY_TOOLS]
            warnings.append("价值内核缺失，已阻断写入类动作: "
                            + ", ".join(blocked))

        ctx["plan"] = steps
        ctx["review"] = {
            "ok": not blocked,
            "warnings": warnings,
            "blocked_tools": blocked,
            "constraints": ((kernel or {}).get("constraints")
                            or list(DEFAULT_CONSTRAINTS)),
            "kernel_uid": (kernel or {}).get("kernel_uid"),
        }
        ctx["bus"].publish("REVIEW_DONE", ctx)


def _run_step(conn: sqlite3.Connection, uid: str, step: dict) -> dict:
    name = step["tool"]
    args = step.get("args") or {}
    try:
        data = run_tool(conn, uid, name, **args)
        return {"tool": name, "args": args, "ok": True, "result": data}
    except Exception as e:
        return {"tool": name, "args": args, "ok": False,
                "error": f"{type(e).__name__}: {e}"}


def _parallel_read(db_path: str, uid: str, step: dict) -> dict:
    """并行读：独立连接，避免 sqlite 连接跨线程。"""
    conn = get_conn(db_path)
    try:
        return _run_step(conn, uid, step)
    finally:
        conn.close()


class ExecutorOrgan(_Organ):
    """执行：分工调度 —— 纯读工具并行（多智能体读），写工具串行。"""

    name = "执行"

    def attach(self, bus: EventBus) -> None:
        bus.on("REVIEW_DONE", self._on_review)

    def _on_review(self, event: dict) -> None:
        ctx = event["payload"]
        conn, uid = ctx["conn"], ctx["agent_uid"]
        results: list = []
        parallel_used = 0

        if ctx["review"]["ok"]:
            steps = ctx.get("plan") or []
            read_idx = [i for i, s in enumerate(steps)
                        if s["tool"] in PURE_READ_TOOLS]
            write_idx = [i for i in range(len(steps)) if i not in read_idx]
            slots: list = [None] * len(steps)

            if ctx.get("parallel") and ctx.get("db_path") and len(read_idx) >= 2:
                parallel_used = len(read_idx)
                with ThreadPoolExecutor(
                        max_workers=min(4, len(read_idx))) as pool:
                    futures = {
                        pool.submit(_parallel_read, ctx["db_path"], uid,
                                    steps[i]): i
                        for i in read_idx}
                    for fut in as_completed(futures):
                        i = futures[fut]
                        try:
                            slots[i] = fut.result()
                        except Exception as e:
                            slots[i] = {
                                "tool": steps[i]["tool"],
                                "args": steps[i].get("args") or {},
                                "ok": False,
                                "error": f"{type(e).__name__}: {e}"}
            else:
                for i in read_idx:
                    slots[i] = _run_step(conn, uid, steps[i])

            for i in write_idx:
                slots[i] = _run_step(conn, uid, steps[i])

            results = [r for r in slots if r is not None]
            for r in results:
                ctx["bus"].publish(
                    "STEP_DONE",
                    {"ctx": ctx, "step": r["tool"], "ok": r["ok"]})

        ctx["parallel_reads"] = parallel_used
        ctx["results"] = results
        ctx["ok"] = bool(ctx["review"]["ok"]) and all(
            r["ok"] for r in results)
        ctx["bus"].publish("RUN_DONE", ctx)


class LearnerOrgan(_Organ):
    """学习：把这次成败写进经验（去重 + 截断由 learning 负责）。"""

    name = "学习"

    def attach(self, bus: EventBus) -> None:
        bus.on("RUN_DONE", self._on_done)

    def _on_done(self, event: dict) -> None:
        ctx = event["payload"]
        ctx["experience_uid"] = record_experience(
            ctx["conn"], ctx["agent_uid"], ctx["goal"],
            ctx.get("design"), ctx.get("results") or [], ctx.get("ok", False))
        ctx["bus"].publish("RUN_LEARNED", ctx)


class GrowthOrgan(_Organ):
    """成长：把经验转成成长度量（能力/知识/设计版本的变化）。"""

    name = "成长"

    def attach(self, bus: EventBus) -> None:
        bus.on("RUN_LEARNED", self._on_learned)

    def _on_learned(self, event: dict) -> None:
        ctx = event["payload"]
        from growth import metrics as growth_metrics
        m = growth_metrics(ctx["conn"], ctx["agent_uid"])
        ctx["growth"] = {
            "experience": m["experience_total"],
            "success_rate": m["experience_rate"],
            "design_version": m["design_version"],
            "knowledge_entries": m["knowledge_entries"],
            "failure_hints": m["failure_hints"],
        }
        ctx["bus"].publish("GROWTH_UPDATED", ctx)


def _serialize(ctx: dict, bus: EventBus) -> dict:
    return {
        "goal": ctx["goal"],
        "design": ctx.get("design"),
        "recall": ctx.get("recall"),
        "plan": ctx.get("plan"),
        "pruned_tools": ctx.get("pruned_tools") or [],
        "review": ctx.get("review"),
        "results": ctx.get("results") or [],
        "parallel_reads": ctx.get("parallel_reads") or 0,
        "ok": bool(ctx.get("ok")),
        "experience_uid": ctx.get("experience_uid"),
        "growth": ctx.get("growth"),
        "events": bus.trace(),
        "errors": bus.errors,
    }


def run(conn: sqlite3.Connection, agent_uid: str, goal: str,
        on_event=None, parallel: bool = True,
        db_path=None) -> dict:
    """跑一整条仿生流水，返回器官输出与事件轨迹。

    on_event(topic, payload) 用于界面/日志回放；parallel=True 时纯读步骤
    会用独立连接并行执行（写步骤仍串行）。
    """
    bus = EventBus()
    if on_event:
        bus.on_any(lambda e: on_event(e["topic"], e.get("payload")))
    for organ in (HippocampusOrgan(), DispatcherOrgan(), ReviewerOrgan(),
                  ExecutorOrgan(), LearnerOrgan(), GrowthOrgan()):
        organ.attach(bus)

    ctx = {"conn": conn, "agent_uid": agent_uid, "goal": goal, "bus": bus,
           "parallel": parallel,
           "db_path": str(db_path) if db_path else None}
    bus.publish("AGENT_GOAL", ctx)
    return _serialize(ctx, bus)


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

    db_path = os.path.join(tempfile.gettempdir(), "pmm_bionic_selfcheck.db")
    for suffix in ("", "-wal", "-shm"):
        f = db_path + suffix
        if os.path.exists(f):
            os.remove(f)

    conn = init_db(db_path)
    _fam, fam_id = create_family(conn, "张氏家族", "CN-4403")
    a_uid, _ = create_person(conn, "张三", family_node_id=fam_id)
    add_memory(conn, a_uid, "1990年全家福", event_time="1990-06-01")

    failures, checks = [], []

    def expect(label, actual, want):
        checks.append(label)
        ok = actual == want
        if not ok:
            failures.append(label)
        print(f"  {'✓' if ok else '✗'} {label}: {actual}（期望 {want}）")

    print("=" * 60)
    print("bionic.py 自查")
    print("=" * 60)

    print("\n① 记忆召回 + 复合目标")
    seen: list[str] = []
    res = run(conn, a_uid, "帮我找全家福，并生成一份家谱",
              on_event=lambda topic, payload: seen.append(topic),
              parallel=True, db_path=db_path)
    print(f"  events = {res['events']}")
    print(f"  plan   = {[s['tool'] for s in res['plan']]}")
    expect("事件以目标开始", res["events"][0], "AGENT_GOAL")
    expect("有海马体召回", "MEMORY_RECALLED" in res["events"], True)
    expect("有审查", "REVIEW_DONE" in res["events"], True)
    expect("召回命中", len(res["recall"]["memories"]) >= 1, True)
    expect("复合计划含生成", "creative.run" in [s["tool"] for s in res["plan"]], True)
    expect("复合计划含检索", "memory.search" in [s["tool"] for s in res["plan"]], True)
    expect("审查通过", res["review"]["ok"], True)
    expect("执行全成功", res["ok"], True)
    expect("并行读数 ≥ 2", res["parallel_reads"] >= 2, True)
    expect("回调收到事件", len(seen) >= 3, True)

    print("\n①b 硬编码知识召回")
    res_k = run(conn, a_uid, "老照片怎么整理")
    print(f"  plan = {[s['tool'] for s in res_k['plan']]}")
    expect("计划含知识检索",
           "knowledge.search" in [s["tool"] for s in res_k["plan"]], True)
    expect("海马体带回知识",
           len(res_k["recall"].get("knowledge") or []) >= 1, True)

    print("\n② 学习器官写经验")
    expect("经验编号", bool(res["experience_uid"]), True)
    expect("经验事件", "RUN_LEARNED" in res["events"], True)
    expect("成长事件", "GROWTH_UPDATED" in res["events"], True)
    expect("成长度量", bool(res.get("growth")), True)

    print("\n③ 设计限制仍然生效（能力决定功能）")
    from agent_design import design_agent
    design_agent(conn, a_uid, ["memory"])
    res2 = run(conn, a_uid, "生成一份家谱")
    print(f"  plan = {[s['tool'] for s in res2['plan']]}")
    expect("不含 creative.run",
           "creative.run" in [s["tool"] for s in res2["plan"]], False)

    print("\n④ 审查闸门：价值内核存在时约束可见")
    expect("约束数量", len(res["review"]["constraints"]),
           len(DEFAULT_CONSTRAINTS))

    print("\n⑤ 审查闸门：缺价值内核时阻断写动作")
    # 价值内核由数据库触发器保护为只读，不能删除；也不能用 create_person
    # （它会自动建内核）。直接插一个"从未建过内核"的主体来验证阻断。
    import uuid as _uuid
    _nk = f"PMM-{_uuid.uuid4().hex[:12].upper()}"
    conn.execute(
        "INSERT INTO person_subject (agent_uid, display_name) VALUES (?,?)",
        (_nk, "无内核主体"))
    conn.execute(
        "INSERT INTO agent_instance (agent_uid, instance_uid, agent_type) "
        "VALUES (?,?,?)", (_nk, f"{_nk}-ID01", "identity"))
    conn.commit()
    design_agent(conn, _nk, ["memory", "creative"])
    res3 = run(conn, _nk, "生成一份家谱")
    print(f"  review = {res3['review']}")
    expect("审查未通过", res3["review"]["ok"], False)
    expect("creative 被阻断",
           "creative.run" in res3["review"]["blocked_tools"], True)
    expect("计划已移除 creative",
           "creative.run" in [s["tool"] for s in res3["plan"]], False)
    expect("执行未跑", len(res3["results"]), 0)

    print("\n⑥ 审计链")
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
    print(f"✓ bionic.py 自查完成（{len(checks)} 项预期全一致）")
    print("=" * 60)
