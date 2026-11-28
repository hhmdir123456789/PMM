"""PMM 事件总线 —— 仿生器官之间的解耦通道

参考 DMGL OS 的 core_os/event_bus.py，按 PMM 单线程模型做了简化：
  * 同步 Pub/Sub：publish 立即按订阅顺序调用处理函数
  * 一个处理函数失败不阻断其他订阅者，错误收集到 bus.errors
  * 保留事件轨迹（topic + 时间），供界面/CLI 回放器官流水
  * 暂不引入线程池：Qt 界面仍是单线程，先避免跨线程改控件那类崩溃

用法：
  bus = EventBus()
  bus.on("AGENT_GOAL", handler)
  bus.publish("AGENT_GOAL", {"goal": "找全家福"})
"""
from __future__ import annotations

import time
from collections import defaultdict
from typing import Callable, Optional

__all__ = ["EventBus"]


class EventBus:
    def __init__(self):
        self._subs: dict[str, list[Callable]] = defaultdict(list)
        self._any: list[Callable] = []
        self.events: list[tuple[str, float]] = []
        self.errors: list[dict] = []

    # ---------- 订阅 ----------

    def on(self, topic: str, handler: Callable) -> None:
        self._subs[topic].append(handler)

    def on_any(self, handler: Callable) -> None:
        self._any.append(handler)

    # ---------- 发布 ----------

    def publish(self, topic: str, payload: Optional[dict] = None) -> dict:
        """同步分发；返回 {"topic", "handled", "errors"}。"""
        event = {"topic": topic, "payload": payload or {}}
        self.events.append((topic, time.time()))
        handled = 0
        errors = []
        for handler in list(self._subs.get(topic, [])):
            try:
                handler(event)
                handled += 1
            except Exception as e:
                err = {"handler": getattr(handler, "__qualname__", str(handler)),
                       "topic": topic,
                       "error": f"{type(e).__name__}: {e}"}
                errors.append(err)
                self.errors.append(err)
        for handler in list(self._any):
            try:
                handler(event)
            except Exception as e:
                self.errors.append(
                    {"handler": getattr(handler, "__qualname__", str(handler)),
                     "topic": topic, "error": f"{type(e).__name__}: {e}"})
        return {"topic": topic, "handled": handled, "errors": errors}

    def trace(self) -> list[str]:
        return [t for t, _ in self.events]


# ============================================================
# 自查
# ============================================================

if __name__ == "__main__":
    import sys

    failures, checks = [], []

    def expect(label, actual, want):
        checks.append(label)
        ok = actual == want
        if not ok:
            failures.append(label)
        print(f"  {'✓' if ok else '✗'} {label}: {actual}（期望 {want}）")

    print("=" * 60)
    print("event_bus.py 自查")
    print("=" * 60)

    bus = EventBus()
    seen = []
    bus.on("A", lambda e: seen.append(("a1", e["payload"].get("x"))))
    bus.on("A", lambda e: seen.append(("a2", e["payload"].get("x"))))
    bus.on("B", lambda e: seen.append(("b", None)))

    print("\n① 订阅与分发")
    res = bus.publish("A", {"x": 1})
    expect("处理数", res["handled"], 2)
    expect("顺序", [s[0] for s in seen], ["a1", "a2"])
    bus.publish("B")
    expect("不同主题", seen[-1][0], "b")

    print("\n② 处理函数异常不阻断")
    def boom(_e):
        raise RuntimeError("坏器官")
    bus.on("C", boom)
    bus.on("C", lambda e: seen.append(("c", None)))
    res = bus.publish("C")
    expect("捕获错误数", len(res["errors"]), 1)
    expect("后续订阅仍执行", seen[-1][0], "c")
    expect("总错误记录", len(bus.errors), 1)

    print("\n③ 事件轨迹")
    print(f"  trace = {bus.trace()}")
    expect("轨迹条数", len(bus.trace()), 3)

    print("\n" + "=" * 60)
    if failures:
        print(f"✗ {len(failures)} 项不一致: {'、'.join(failures)}")
        sys.exit(1)
    print(f"✓ event_bus.py 自查完成（{len(checks)} 项预期全一致）")
    print("=" * 60)
