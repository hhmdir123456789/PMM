"""PMM 记忆检索 —— FTS5(trigram) 优先，LIKE 兜底

为什么用 trigram：中文没有空格，unicode61 会把「1990年全家福」当成一个整词，
查「全家福」匹配不到；trigram 按三字滑窗建索引，支持中文子串命中。

约定：
  * memory_fts 是派生索引，可随时 rebuild；真数据永远只在 memory_item
  * MVP 每次检索前对目标主体 reindex（数据量小，简单可靠）
  * 查询不足 3 字、FTS 不可用或命中为空时，自动退回 LIKE 子串匹配

用法：
  from retrieval import search_memories
  rows = search_memories(conn, agent_uid, "全家福", limit=5)
"""
from __future__ import annotations

import sqlite3

from embedding import similarity

__all__ = ["ensure_index", "reindex_memories", "search_memories",
           "search_semantic"]

_SEMANTIC_MIN = 0.10

_FTS_READY: dict[int, bool] = {}


def _fts_ok(conn: sqlite3.Connection) -> bool:
    key = id(conn)
    if key in _FTS_READY:
        return _FTS_READY[key]
    try:
        conn.execute(
            """CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(
                   memory_uid UNINDEXED, agent_uid UNINDEXED,
                   title, summary, tokenize='trigram')""")
        ok = True
    except sqlite3.Error:
        ok = False
    _FTS_READY[key] = ok
    return ok


def ensure_index(conn: sqlite3.Connection) -> bool:
    """确保 FTS 索引表存在。返回是否可用（不可用时检索走 LIKE）。"""
    return _fts_ok(conn)


def reindex_memories(conn: sqlite3.Connection, agent_uid: str) -> int:
    """重建某个主体的记忆索引，返回索引条数。"""
    if not _fts_ok(conn):
        return 0
    conn.execute("DELETE FROM memory_fts WHERE agent_uid=?", (agent_uid,))
    rows = conn.execute(
        """SELECT memory_uid, title, IFNULL(content_summary,'') AS summary
           FROM memory_item WHERE agent_uid=?""", (agent_uid,)).fetchall()
    for r in rows:
        conn.execute(
            "INSERT INTO memory_fts (memory_uid, agent_uid, title, summary) "
            "VALUES (?,?,?,?)",
            (r["memory_uid"], agent_uid, r["title"], r["summary"]))
    conn.commit()
    return len(rows)


def _fetch(conn: sqlite3.Connection, uids: list[str]) -> list:
    if not uids:
        return []
    marks = ",".join("?" * len(uids))
    rows = conn.execute(
        f"SELECT * FROM memory_item WHERE memory_uid IN ({marks})", uids
    ).fetchall()
    by_uid = {r["memory_uid"]: r for r in rows}
    return [by_uid[u] for u in uids if u in by_uid]


def search_semantic(conn: sqlite3.Connection, agent_uid: str,
                    query: str, limit: int = 10) -> list:
    """字符 n-gram 向量相似度召回（字面不同但词素相近时兜底）。"""
    q = (query or "").strip()
    if not q:
        return []
    rows = conn.execute(
        """SELECT * FROM memory_item WHERE agent_uid=?
           ORDER BY id DESC LIMIT 500""", (agent_uid,)).fetchall()
    scored = []
    for r in rows:
        # 标题与摘要分开算再取最大：长摘要会把短查询的相似度稀释
        score = max(similarity(q, r["title"]),
                    similarity(q, r["content_summary"] or ""))
        if score >= _SEMANTIC_MIN:
            scored.append((score, r))
    scored.sort(key=lambda x: (-x[0], -x[1]["id"]))
    return [r for _, r in scored[:max(1, min(int(limit), 100))]]


def search_memories(conn: sqlite3.Connection, agent_uid: str,
                    query: str, limit: int = 10) -> list:
    """按关键词检索记忆（FTS5 优先，LIKE 兜底），返回 memory_item 行。"""
    q = (query or "").strip()
    if not q or not agent_uid:
        return []
    limit = max(1, min(int(limit), 100))

    uids: list[str] = []
    if len(q) >= 3 and _fts_ok(conn):
        try:
            reindex_memories(conn, agent_uid)
            phrase = '"' + q.replace('"', '""') + '"'
            rows = conn.execute(
                """SELECT memory_uid FROM memory_fts
                   WHERE memory_fts MATCH ? AND agent_uid=?
                   ORDER BY bm25(memory_fts) LIMIT ?""",
                (phrase, agent_uid, limit)).fetchall()
            uids = [r["memory_uid"] for r in rows]
        except sqlite3.Error:
            uids = []

    if not uids:
        like = f"%{q}%"
        rows = conn.execute(
            """SELECT memory_uid FROM memory_item
               WHERE agent_uid=? AND (title LIKE ? OR IFNULL(content_summary,'') LIKE ?)
               ORDER BY id DESC LIMIT ?""",
            (agent_uid, like, like, limit)).fetchall()
        uids = [r["memory_uid"] for r in rows]

    # 字面都没命中时，用字符 n-gram 向量做近似语义召回
    if not uids:
        uids = [r["memory_uid"]
                for r in search_semantic(conn, agent_uid, q, limit)]

    return _fetch(conn, uids)


# ============================================================
# 自查
# ============================================================

if __name__ == "__main__":
    import os
    import sys
    import tempfile

    db_path = os.path.join(tempfile.gettempdir(), "pmm_retrieval_selfcheck.db")
    if os.path.exists(db_path):
        os.remove(db_path)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE memory_item (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            memory_uid TEXT NOT NULL UNIQUE,
            agent_uid TEXT NOT NULL,
            memory_type TEXT NOT NULL DEFAULT 'episodic',
            title TEXT NOT NULL,
            content_summary TEXT,
            event_time TEXT);
    """)
    conn.executemany(
        "INSERT INTO memory_item (memory_uid, agent_uid, title, content_summary, event_time) "
        "VALUES (?,?,?,?,?)",
        [("MEM-1", "PMM-A", "1990年全家福", "在老家院子里拍的", "1990-06-01"),
         ("MEM-2", "PMM-A", "父亲教我修自行车", "链条掉了自己装回去", "1995-08-15"),
         ("MEM-3", "PMM-B", "全家福", "别人家的", "1991-01-01")])
    conn.commit()

    failures, checks = [], []

    def expect(label, actual, want):
        checks.append(label)
        ok = actual == want
        if not ok:
            failures.append(label)
        print(f"  {'✓' if ok else '✗'} {label}: {actual}（期望 {want}）")

    print("=" * 60)
    print("retrieval.py 自查")
    print("=" * 60)

    print("\n① 索引")
    print(f"  FTS5 available = {ensure_index(conn)}")
    expect("索引条数", reindex_memories(conn, "PMM-A"), 2)

    print("\n② 中文三字子串（FTS trigram）")
    hits = search_memories(conn, "PMM-A", "全家福")
    print(f"  命中: {[r['memory_uid'] for r in hits]}")
    expect("命中数量", len(hits), 1)
    expect("命中编号", hits[0]["memory_uid"] if hits else None, "MEM-1")

    print("\n③ 跨词命中")
    hits = search_memories(conn, "PMM-A", "自行车")
    expect("自行车命中", hits[0]["memory_uid"] if hits else None, "MEM-2")

    print("\n④ 两字查询走 LIKE 兜底")
    hits = search_memories(conn, "PMM-A", "全家")
    print(f"  命中: {[r['memory_uid'] for r in hits]}")
    expect("两字查询命中", hits[0]["memory_uid"] if hits else None, "MEM-1")

    print("\n⑤ 主体隔离")
    hits = search_memories(conn, "PMM-B", "全家福")
    print(f"  PMM-B 命中: {[r['memory_uid'] for r in hits]}")
    expect("只命中自己的", hits[0]["memory_uid"] if hits else None, "MEM-3")

    print("\n⑥ 空查询 / 无结果")
    expect("空查询", len(search_memories(conn, "PMM-A", "  ")), 0)
    expect("无结果", len(search_memories(conn, "PMM-A", "不存在的关键词")), 0)

    print("\n⑦ 向量兜底（字面不命中、词素相近）")
    hits = search_memories(conn, "PMM-A", "全家合影")
    print(f"  全家合影 -> {[r['memory_uid'] for r in hits]}")
    expect("语义命中", hits[0]["memory_uid"] if hits else None, "MEM-1")

    conn.close()
    os.remove(db_path)

    print("\n" + "=" * 60)
    if failures:
        print(f"✗ {len(failures)} 项不一致: {'、'.join(failures)}")
        sys.exit(1)
    print(f"✓ retrieval.py 自查完成（{len(checks)} 项预期全一致）")
    print("=" * 60)
