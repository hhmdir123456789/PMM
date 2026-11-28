"""PMM 工具注册表 —— 智能体可调用的原子能力

设计约定（详见 docs/AGENT_DESIGN.md）：
  * 一个工具 = 名字 + 参数表 + 是否写 + 处理函数
  * 处理函数统一签名 fn(conn, agent_uid, **kwargs)，内部通过 api.py 调用业务，
    因此权限判定、审计留痕与 CLI/界面完全一致
  * 工具不持有状态；planner 只按注册表规划，不硬编码业务分支
  * 写工具在规划阶段默认不自动执行（需要显式目标词，见 planner 的规则）

用法：
  from tools import TOOLS, run_tool, list_tools
  run_tool(conn, agent_uid, "memory.search", query="全家福")
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from typing import Callable, Optional

__all__ = ["Tool", "TOOLS", "register", "get", "list_tools", "run_tool"]


@dataclass
class Tool:
    name: str
    description: str
    params: dict[str, str] = field(default_factory=dict)
    write: bool = False
    func: Optional[Callable] = None

    def spec(self) -> dict:
        return {"name": self.name, "description": self.description,
                "params": self.params, "write": self.write}


TOOLS: dict[str, Tool] = {}


def register(name: str, description: str, params: Optional[dict] = None,
             write: bool = False):
    def deco(fn: Callable):
        TOOLS[name] = Tool(name=name, description=description,
                           params=params or {}, write=write, func=fn)
        return fn
    return deco


def get(name: str) -> Tool:
    if name not in TOOLS:
        raise KeyError(f"未注册的工具: {name}")
    return TOOLS[name]


def list_tools() -> list[dict]:
    return [t.spec() for t in TOOLS.values()]


def run_tool(conn: sqlite3.Connection, agent_uid: str, name: str, **kwargs):
    tool = get(name)
    unknown = set(kwargs) - set(tool.params)
    if unknown:
        raise ValueError(f"{name} 不支持的参数: {sorted(unknown)}")
    return tool.func(conn, agent_uid, **kwargs)


# ============================================================
# 工具实现（业务一律走 api.py）
# ============================================================

@register("person.info", "查询主体基本信息、等级与当前载体",
          params={})
def _person_info(conn, agent_uid):
    from api import api_get_person, api_get_identity_instance
    person = api_get_person(conn, agent_uid, agent_uid)
    inst = api_get_identity_instance(conn, agent_uid)
    return {"person": person, "instance": inst}


@register("memory.search", "按关键词检索记忆（FTS5 优先，LIKE 兜底）",
          params={"query": "str", "limit": "int"})
def _memory_search(conn, agent_uid, query="", limit=10):
    from retrieval import search_memories
    rows = search_memories(conn, agent_uid, query, limit=limit)
    return [{"memory_uid": r["memory_uid"], "title": r["title"],
             "memory_type": r["memory_type"],
             "event_time": r["event_time"]} for r in rows]


@register("memory.add", "给主体新增一条记忆（写）",
          params={"title": "str", "memory_type": "str", "event_time": "str",
                  "content_summary": "str"},
          write=True)
def _memory_add(conn, agent_uid, title="", memory_type="episodic",
                event_time=None, content_summary=None):
    from api import api_add_memory
    return api_add_memory(conn, agent_uid, agent_uid, title,
                          memory_type=memory_type or "episodic",
                          event_time=event_time or None,
                          content_summary=content_summary or None)


@register("memory.list", "列出最近记忆",
          params={"limit": "int"})
def _memory_list(conn, agent_uid, limit=20):
    from api import api_list_memories
    rows = api_list_memories(conn, agent_uid, agent_uid, limit=limit)
    return [{"memory_uid": r["memory_uid"], "title": r["title"],
             "memory_type": r["memory_type"]} for r in rows]


@register("authorization.list", "列出授权文件（预嘱/遗嘱/伦理审查/资源协议）",
          params={})
def _authorization_list(conn, agent_uid):
    from api import api_list_authorizations
    rows = api_list_authorizations(conn, agent_uid)
    return [{"doc_uid": r["doc_uid"], "doc_type": r["doc_type"],
             "status": r["status"], "expires_at": r["expires_at"]}
            for r in rows]


@register("carrier.list", "列出运行载体与健康状态",
          params={})
def _carrier_list(conn, agent_uid):
    from api import api_list_carriers
    rows = api_list_carriers(conn)
    return [{"id": r["id"], "carrier_uid": r["carrier_uid"],
             "carrier_type": r["carrier_type"],
             "health_status": r["health_status"]} for r in rows]


@register("migration.list", "列出该主体的迁移记录",
          params={"limit": "int"})
def _migration_list(conn, agent_uid, limit=20):
    from api import api_list_migrations
    rows = api_list_migrations(conn, agent_uid, limit)
    return [{"migration_uid": r["migration_uid"], "status": r["status"],
             "from_carrier_id": r["from_carrier_id"],
             "to_carrier_id": r["to_carrier_id"]} for r in rows]


@register("continuity.run", "跑 5 项连续性测试（身份/记忆/关系/审计/等级）",
          params={})
def _continuity_run(conn, agent_uid):
    from api import api_run_continuity_test
    res = api_run_continuity_test(conn, agent_uid)
    return {k: res[k] for k in ("identity", "memory", "relation",
                                "audit", "level", "all_pass")}


@register("value_kernel.show", "读取价值内核约束（只读）",
          params={})
def _value_kernel_show(conn, agent_uid):
    from value_kernel import get_value_kernel, DEFAULT_CONSTRAINTS
    data = get_value_kernel(conn, agent_uid)
    return {"kernel": data, "constraints":
            data["constraints"] if data else DEFAULT_CONSTRAINTS}


@register("knowledge.search", "检索硬编码知识 / 意图模板（离线语料库）",
          params={"query": "str", "limit": "int", "tag": "str"})
def _knowledge_search(conn, agent_uid, query="", limit=5, tag=None):
    from knowledge import search
    return search(query, limit=limit, tag=tag or None)


@register("session.recent", "最近会话（目标/结果摘要），用于接续上下文",
          params={"limit": "int"})
def _session_recent(conn, agent_uid, limit=5):
    from sessions import list_sessions
    rows = list_sessions(conn, agent_uid, limit=limit)
    return [{"session_uid": r["session_uid"], "title": r["title"],
             "mode": r["mode"], "status": r["status"],
             "summary": (r["summary"] or "")[:160],
             "created_at": r["created_at"]} for r in rows]


@register("creative.run", "跑创造力任务（模板生成 + 三检查 + 发布）",
          params={"task_type": "str", "auto_publish": "bool"},
          write=True)
def _creative_run(conn, agent_uid, task_type="family_story",
                  auto_publish=True):
    from api import api_run_creative_task
    res = api_run_creative_task(conn, agent_uid, agent_uid,
                                task_type=task_type,
                                auto_publish=bool(auto_publish))
    return {"task_uid": res["task_uid"], "output_uid": res["output_uid"],
            "task_status": res["task_status"],
            "publish_status": res["publish_status"],
            "checks": {k: v.ok for k, v in res["results"].items()}}


# ============================================================
# 注册表自检
# ============================================================

if __name__ == "__main__":
    import sys

    failures = []

    def check(label, cond, detail=""):
        print(f"  {'✓' if cond else '✗'} {label}"
              f"{('  ' + str(detail)) if detail else ''}")
        if not cond:
            failures.append(label)

    print("=" * 60)
    print("tools.py 注册表自检")
    print("=" * 60)
    check("工具数量 ≥ 8", len(TOOLS) >= 8, f"实际 {len(TOOLS)}")
    check("名字唯一", len({t.name for t in TOOLS.values()}) == len(TOOLS))
    check("都有说明", all(t.description for t in TOOLS.values()))
    check("都有处理函数", all(callable(t.func) for t in TOOLS.values()))
    check("写工具存在", any(t.write for t in TOOLS.values()),
          [t.name for t in TOOLS.values() if t.write])
    for spec in list_tools():
        print(f"    - {spec['name']:<22} {'写' if spec['write'] else '读'}"
              f"  {spec['description']}")

    print("\n" + "=" * 60)
    if failures:
        print(f"✗ {len(failures)} 项不一致: {'、'.join(failures)}")
        sys.exit(1)
    print("✓ tools.py 自检完成")
    print("=" * 60)
