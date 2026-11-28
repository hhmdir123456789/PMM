# -*- coding: utf-8 -*-
"""PMM 单写队列（SQLite 并发安全）

解决什么：
  * Web API 是线程池并发，多个写请求同时进来会争抢 SQLite 的写锁；
  * `busy_timeout=5s` 用尽后直接报 `database is locked`；
  * 排队执行可以把"随机超时"变成"可控等待"，并让审计链只在一条线程上推进。

不解决什么（如实说明）：
  * SQLite 本身已经保证同一时刻只有一个写事务（WAL 下 1 写多读），
    所以这不是"修复数据损坏"，而是**消除长等待与超时**；
  * 跨进程（UI + API 同时开）仍由 SQLite 文件锁串行，本队列只管进程内。

关键设计（与"每次新建连接"的写法不同）：
  * 后台线程持有一条长连接，所有任务都在**同一事务边界**内执行：
      BEGIN IMMEDIATE → fn(conn) → commit / rollback
    业务写入与审计写入因此要么一起成功，要么一起回滚；
  * 每个任务用 concurrent.futures.Future 回传结果，带超时；
  * 在队列线程内部再次 submit 时直接内联执行，避免自锁；
  * 提供 shutdown() 与 stats()。

用法：
    from write_queue import write_queue
    uid = write_queue.submit(api_add_memory, agent_uid, requester, title="...")
"""
from __future__ import annotations

import logging
import queue
import sqlite3
import threading
import time
from concurrent.futures import Future
from typing import Any, Callable

logger = logging.getLogger(__name__)

_SENTINEL = object()
DEFAULT_TIMEOUT = 30.0


class WriteQueue:
    """进程内单写线程。首次 submit 时惰性启动，避免 import 即建连接。"""

    def __init__(self) -> None:
        self._q: queue.Queue = queue.Queue()
        self._worker: threading.Thread | None = None
        self._conn: sqlite3.Connection | None = None
        self._state_lock = threading.Lock()
        self._closed = False
        self._processed = 0
        self._failed = 0
        self._last_error: str | None = None

    # ------------------------------------------------------------ 生命周期
    def _ensure_worker(self) -> None:
        with self._state_lock:
            if self._closed:
                raise RuntimeError("WriteQueue 已关闭")
            if self._worker and self._worker.is_alive():
                return
            self._worker = threading.Thread(
                target=self._loop, name="pmm-write-queue", daemon=True)
            self._worker.start()
            logger.info("PMM 写队列线程已启动")

    def _loop(self) -> None:
        from db import get_conn

        conn = get_conn()
        conn.isolation_level = None  # 手动控制 BEGIN IMMEDIATE
        self._conn = conn
        try:
            while True:
                task = self._q.get()
                if task is _SENTINEL:
                    self._q.task_done()
                    break
                fn, args, kwargs, fut = task
                try:
                    if not conn.in_transaction:
                        conn.execute("BEGIN IMMEDIATE")
                    result = fn(conn, *args, **kwargs)
                    if conn.in_transaction:
                        conn.commit()
                    self._processed += 1
                    if not fut.done():
                        fut.set_result(result)
                except BaseException as exc:  # noqa: BLE001 - 需要原样回传给调用方
                    self._failed += 1
                    self._last_error = f"{type(exc).__name__}: {exc}"
                    try:
                        if conn.in_transaction:
                            conn.rollback()
                    except sqlite3.Error:
                        pass
                    if not fut.done():
                        fut.set_exception(exc)
                finally:
                    self._q.task_done()
        finally:
            try:
                conn.close()
            finally:
                self._conn = None

    def shutdown(self, timeout: float = 5.0) -> None:
        """停止接收新任务，等队列排空后退出。"""
        with self._state_lock:
            if self._closed:
                return
            self._closed = True
            worker = self._worker
        if worker and worker.is_alive():
            self._q.put(_SENTINEL)
            worker.join(timeout)

    # ------------------------------------------------------------ 提交
    def submit(self, fn: Callable, *args,
               timeout: float | None = DEFAULT_TIMEOUT, **kwargs) -> Any:
        """把 fn(conn, *args, **kwargs) 交给写线程执行并等待结果。

        timeout=None 表示一直等；超时抛 concurrent.futures.TimeoutError。
        """
        # 重入：已在写线程里，直接执行（否则自己等自己会死锁）
        if self._worker and threading.current_thread() is self._worker:
            conn = self._conn
            if conn is None:
                raise RuntimeError("写线程尚未建立连接")
            result = fn(conn, *args, **kwargs)
            if conn.in_transaction:
                conn.commit()
            return result

        self._ensure_worker()
        fut: Future = Future()
        self._q.put((fn, args, kwargs, fut))
        return fut.result(timeout=timeout)

    # ------------------------------------------------------------ 观测
    def stats(self) -> dict:
        return {
            "pending": self._q.qsize(),
            "processed": self._processed,
            "failed": self._failed,
            "closed": self._closed,
            "last_error": self._last_error,
            "thread_alive": bool(self._worker and self._worker.is_alive()),
        }

    def drain(self, timeout: float = 30.0) -> bool:
        """等待队列清空（测试/退出前用）。"""
        deadline = time.monotonic() + timeout
        while self._q.unfinished_tasks and time.monotonic() < deadline:
            time.sleep(0.01)
        return not self._q.unfinished_tasks


# 全局单例（惰性启动）
write_queue = WriteQueue()


# ---------------------------------------------------------------- 自查
if __name__ == "__main__":
    import os
    import tempfile

    import db

    print("=" * 60)
    print("write_queue.py 自查")
    print("=" * 60)

    path = os.path.join(tempfile.mkdtemp(), "wq.db")
    os.environ["PMM_DB_PATH"] = path
    conn = db.init_db(path)
    conn.execute("CREATE TABLE counter (id INTEGER PRIMARY KEY, n INTEGER NOT NULL)")
    conn.execute("INSERT INTO counter (id, n) VALUES (1, 0)")
    conn.commit()
    conn.close()

    def incr(conn, times: int = 1) -> None:
        for _ in range(times):
            conn.execute("UPDATE counter SET n = n + 1 WHERE id = 1")

    q = WriteQueue()
    errors = []

    def worker(times: int) -> None:
        try:
            for _ in range(times):
                q.submit(incr)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{type(e).__name__}: {e}")

    threads = [threading.Thread(target=worker, args=(25,)) for _ in range(4)]
    t0 = time.perf_counter()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    cost = time.perf_counter() - t0

    conn = db.get_conn(path)
    n = conn.execute("SELECT n FROM counter WHERE id=1").fetchone()[0]
    conn.close()

    print(f"  4 线程 × 25 次自增 -> n = {n}（期望 100）")
    print(f"  异常: {len(errors)}  耗时 {cost:.2f}s")
    print(f"  统计: {q.stats()}")

    # 异常回传
    def boom(conn):
        raise ValueError("故意失败")

    try:
        q.submit(boom)
        print("  ✗ 异常未回传")
    except ValueError as e:
        print(f"  ✓ 异常已回传给调用方: {e}")

    # 回滚验证
    def half_write(conn):
        conn.execute("UPDATE counter SET n = n + 1 WHERE id = 1")
        raise RuntimeError("写完再失败")

    before = None
    conn = db.get_conn(path)
    before = conn.execute("SELECT n FROM counter WHERE id=1").fetchone()[0]
    conn.close()
    try:
        q.submit(half_write)
    except RuntimeError:
        pass
    conn = db.get_conn(path)
    after = conn.execute("SELECT n FROM counter WHERE id=1").fetchone()[0]
    conn.close()
    print(f"  ✓ 失败任务已回滚: before={before} after={after}")

    q.shutdown()
    ok = (n == 100 and not errors and before == after)
    print("\n" + ("✓ 全部符合预期" if ok else "✗ 有不符合预期的项"))
    raise SystemExit(0 if ok else 1)
