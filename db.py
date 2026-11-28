"""PMM 数据库接入层 — SQLite 连接 / 初始化 / 自检

设计约定：
  * 一个连接 = 一个客户端，不做连接池，SQLite 单文件场景足够
  * PRAGMA 在连接建立时立即设置：foreign_keys / WAL / synchronous / busy_timeout
  * init_db() 返回已配置好的连接，executescript 读 schema.sql，幂等可重复执行
  * 不自动 commit —— 事务边界由 core.py / main.py 的业务函数控制，保证业务与审计同事务
  * 路径优先级：显式参数 > 环境变量 PMM_DB_PATH > 项目目录 pmm.db

依赖：
  * schema.sql 与本文件同目录
  * 无第三方依赖

用法：
  from db import get_conn, init_db, open_db, reset_db
  conn = init_db()                    # 首次建库
  conn = get_conn()                   # 已有库直接连
  with open_db() as conn:             # 上下文管理器
      ...
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

__all__ = [
    "get_conn", "init_db", "open_db", "reset_db", "db_path",
    "list_tables", "table_count", "integrity_check", "foreign_key_check",
    "DEFAULT_DB_PATH", "SCHEMA_PATH", "EXPECTED_TABLES",
]

# 默认库固定在项目目录：从别的工作目录跑命令也不会悄悄新建一个空库
from paths import app_path, bundle_path

DEFAULT_DB_PATH = app_path("pmm.db")
_BUNDLED_SCHEMA = bundle_path("schema.sql")
SCHEMA_PATH = (_BUNDLED_SCHEMA if _BUNDLED_SCHEMA.exists()
               else app_path("schema.sql"))
EXPECTED_TABLES = 39


# ============================================================
# 内部工具
# ============================================================

def _resolve_path(db_path: Optional[str | Path] = None) -> Path:
    if db_path is not None:
        return Path(db_path)
    env = os.environ.get("PMM_DB_PATH")
    return Path(env) if env else DEFAULT_DB_PATH


def db_path() -> Path:
    """当前默认库的绝对路径（供后台线程/子连接使用）。"""
    return _resolve_path(None)


def _configure(conn: sqlite3.Connection) -> sqlite3.Connection:
    """每个连接建立后立即调用。PRAGMA 必须在首次 DML 之前执行，
    否则 journal_mode=WAL 会因隐式事务开启而失败。"""
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    #_ensure_columns(conn)
    #_ensure_tables(conn)
    return conn


def _ensure_columns(conn: sqlite3.Connection) -> None:
    """轻量列迁移：老库缺后加的列时补上（SQLite 只支持 ADD COLUMN）。"""
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='authorization_document'"
    ).fetchone()
    if exists:
        cols = {r["name"] for r in conn.execute(
            "PRAGMA table_info(authorization_document)")}
        if "expires_at" not in cols:
            conn.execute(
                "ALTER TABLE authorization_document ADD COLUMN expires_at TEXT")

    s_exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_session'"
    ).fetchone()
    if s_exists:
        scols = {r["name"] for r in conn.execute(
            "PRAGMA table_info(agent_session)")}
        if "run_count" not in scols:
            conn.execute(
                "ALTER TABLE agent_session ADD COLUMN run_count INTEGER NOT NULL DEFAULT 1")
        if "updated_at" not in scols:
            conn.execute(
                "ALTER TABLE agent_session ADD COLUMN updated_at TEXT")
            conn.execute(
                "UPDATE agent_session SET updated_at=created_at "
                "WHERE updated_at IS NULL")
    conn.commit()


def _ensure_tables(conn: sqlite3.Connection) -> None:
    """老库没有后加的表时补建（已废弃，全部交由 schema.sql 处理）。"""
    pass

# ============================================================
# 连接
# ============================================================

VK_GUARD_SQL = """
CREATE TRIGGER IF NOT EXISTS trg_value_kernel_no_update
BEFORE UPDATE ON value_kernel
BEGIN
    SELECT RAISE(ABORT, 'value_kernel 只读：约束封印后不可修改（如需变更请新建版本）');
END;
CREATE TRIGGER IF NOT EXISTS trg_value_kernel_no_delete
BEFORE DELETE ON value_kernel
BEGIN
    SELECT RAISE(ABORT, 'value_kernel 只读：内核不可删除');
END;
"""


def ensure_value_kernel_guards(conn: sqlite3.Connection) -> bool:
    """确保价值内核的只读触发器存在（幂等）。表不存在时返回 False。"""
    try:
        conn.executescript(VK_GUARD_SQL)
        conn.commit()
        return True
    except sqlite3.OperationalError:
        return False  # 老库还没有 value_kernel 表


_SCHEMA_COLUMNS = {
    "creative_output": [
        ("attribution_check", "TEXT NOT NULL DEFAULT 'pending'"),
    ],
    "memory_item": [
        ("importance", "INTEGER NOT NULL DEFAULT 5"),
    ],
    "agent_pack": [
        ("to_agent_uid", "TEXT"), ("package_id", "TEXT"),
        ("version", "INTEGER DEFAULT 1"), ("source_agent", "TEXT"),
        ("abilities_json", "TEXT"), ("knowledge_json", "TEXT"),
    ],
    "persona_profile": [
        ("persona_uid", "TEXT"),
        ("traits_json", "TEXT"), ("style", "TEXT"), ("taboo", "TEXT"),
        ("values_summary", "TEXT"), ("voice_note", "TEXT"),
        ("version_no", "INTEGER DEFAULT 1"),
    ],
    "pack_registry": [
        ("package_id", "TEXT"), ("version", "INTEGER DEFAULT 1"),
        ("tags", "TEXT"), ("note", "TEXT"),
        ("name", "TEXT"), ("source_agent", "TEXT"),
        ("file_path", "TEXT"), ("file_sha256", "TEXT"),
        ("abilities_json", "TEXT"), ("knowledge_json", "TEXT"),
        ("install_count", "INTEGER NOT NULL DEFAULT 0"),
        ("first_seen_at", "TEXT"), ("last_seen_at", "TEXT"),
    ],
}


_SIGNAL_DDL = """
CREATE TABLE IF NOT EXISTS agent_signal (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    signal_uid    TEXT    NOT NULL UNIQUE,
    agent_uid     TEXT    NOT NULL,
    from_uid      TEXT    NOT NULL,
    to_uid        TEXT,
    signal        TEXT    NOT NULL,
    payload_json  TEXT,
    ttl_seconds   INTEGER NOT NULL DEFAULT 300,
    state         TEXT    NOT NULL DEFAULT 'pending'
                  CHECK (state IN ('pending','consumed','expired')),
    created_at    TEXT    NOT NULL DEFAULT (datetime('now')),
    expires_at    TEXT    NOT NULL,
    consumed_at   TEXT,
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid)
);
CREATE INDEX IF NOT EXISTS idx_signal_inbox
    ON agent_signal(agent_uid, state, expires_at);
"""


def ensure_schema_columns(conn: sqlite3.Connection) -> list:
    """补齐文档要求但历史库缺失的列（additive + 幂等）。返回新增列名。"""
    added = []
    for table, cols in _SCHEMA_COLUMNS.items():
        try:
            have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        except sqlite3.OperationalError:
            continue
        if not have:
            continue
        for name, decl in cols:
            if name in have:
                continue
            try:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
                added.append(f"{table}.{name}")
            except sqlite3.OperationalError:
                continue
        if table == "pack_registry" and "first_seen_at" in have:
            conn.execute(
                "UPDATE pack_registry SET first_seen_at=created_at "
                "WHERE first_seen_at IS NULL")
    try:
        conn.executescript(_SIGNAL_DDL)
    except sqlite3.OperationalError:
        pass
    if "persona_profile.persona_uid" in added:
        # 老行补一个 PER- 身份编号，避免用行号当编号
        conn.execute(
            "UPDATE persona_profile SET persona_uid='PER-' || "
            "upper(substr(hex(randomblob(8)),1,12)) WHERE persona_uid IS NULL")
    if "memory_item.importance" in added:
        # 按类型回填基线：ALTER ADD COLUMN 会用默认值填满老行，必须整表重算
        conn.execute(
            """UPDATE memory_item SET importance = CASE memory_type
                   WHEN 'value' THEN 9 WHEN 'emotional' THEN 7
                   WHEN 'episodic' THEN 5 WHEN 'semantic' THEN 4
                   WHEN 'procedural' THEN 3 ELSE 5 END""")
    if added:
        conn.commit()
    return added


def get_conn(db_path: Optional[str | Path] = None) -> sqlite3.Connection:
    """获取已配置连接。文件不存在时 SQLite 会创建空库（不建表），
    建表请用 init_db()。"""
    path = _resolve_path(db_path)
    conn = sqlite3.connect(str(path))
    return _configure(conn)


def init_db(db_path: Optional[str | Path] = None) -> sqlite3.Connection:
    """建库 + 建表（幂等，且带防覆盖保护）。"""
    path = _resolve_path(db_path)
    if not SCHEMA_PATH.exists():
        raise FileNotFoundError(f"schema.sql 未找到: {SCHEMA_PATH}")

    # 如果数据库已经存在，且里面有数据，就直接连接，不再执行 schema
    if path.exists():
        conn = get_conn(path)
        try:
            # 判断 person_subject 表有没有数据，如果有，说明是老库，直接返回
            res = conn.execute("SELECT COUNT(*) FROM person_subject").fetchone()
            if res and res[0] > 0:
                ensure_value_kernel_guards(conn)  # 老库补只读触发器
                ensure_schema_columns(conn)       # 老库补文档要求的列
                return conn
        except sqlite3.OperationalError:
            pass  # 表不存在，继续建表

        conn.close()

    conn = get_conn(path)
    try:
        schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
        conn.executescript(schema_sql)
        ensure_value_kernel_guards(conn)
        ensure_schema_columns(conn)
    except Exception:
        conn.close()
        raise
    return conn


@contextmanager
def open_db(db_path: Optional[str | Path] = None) -> Iterator[sqlite3.Connection]:
    """上下文管理器：自动关闭连接。异常时回滚未提交事务。"""
    conn = get_conn(db_path)
    try:
        yield conn
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def reset_db(db_path: Optional[str | Path] = None, *,
             confirm: bool = False) -> sqlite3.Connection:
    """物理删除数据库文件（含 -wal / -shm）并重建。必须显式 confirm=True。"""
    if not confirm:
        raise ValueError("reset_db 需显式 confirm=True，防止误删")

    path = _resolve_path(db_path)
    for suffix in ("", "-wal", "-shm"):
        f = Path(str(path) + suffix)
        if f.exists():
            f.unlink()
    return init_db(path)


# ============================================================
# 只读检查
# ============================================================

def list_tables(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        """SELECT name FROM sqlite_master
           WHERE type='table' AND name NOT LIKE 'sqlite_%'
           ORDER BY name"""
    ).fetchall()
    return [r["name"] for r in rows]


def table_count(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        """SELECT COUNT(*) AS c FROM sqlite_master
           WHERE type='table' AND name NOT LIKE 'sqlite_%'"""
    ).fetchone()
    return int(row["c"]) if row else 0


def integrity_check(conn: sqlite3.Connection) -> str:
    row = conn.execute("PRAGMA integrity_check").fetchone()
    return row[0] if row else "unknown"


def foreign_key_check(conn: sqlite3.Connection) -> list:
    return conn.execute("PRAGMA foreign_key_check").fetchall()


# ============================================================
# 自查（python db.py）
# ============================================================

if __name__ == "__main__":
    import tempfile

    db_path = Path(tempfile.gettempdir()) / "pmm_db_selfcheck.db"
    for suffix in ("", "-wal", "-shm"):
        f = Path(str(db_path) + suffix)
        if f.exists():
            f.unlink()

    print("=" * 64)
    print("db.py 自查")
    print("=" * 64)

    # ① 初始化
    print("\n① init_db() 建库")
    conn = init_db(db_path)
    print(f"  路径: {db_path}")
    print(f"  schema: {SCHEMA_PATH}")

    # ② 表清单
    print("\n② 表清单")
    tables = list_tables(conn)
    for t in tables:
        n = conn.execute(f"SELECT COUNT(*) AS c FROM {t}").fetchone()["c"]
        print(f"  {t:<28} rows={n}")

    # ③ 表数断言
    cnt = table_count(conn)
    ok = "✓" if cnt == EXPECTED_TABLES else "✗"
    print(f"\n③ 表总数: {cnt} （期望 {EXPECTED_TABLES}） {ok}")

    # ④ 字典
    print("\n④ 字典内容")
    total_dict = 0
    for r in conn.execute(
        """SELECT dict_type, COUNT(*) AS c
           FROM dict_enum GROUP BY dict_type ORDER BY dict_type"""
    ):
        total_dict += r["c"]
        print(f"  {r['dict_type']:<16} {r['c']:>2} 项")
    print(f"  {'合计':<16} {total_dict:>2} 项")

    # ⑤ PRAGMA
    print("\n⑤ PRAGMA 状态")
    for name in ("foreign_keys", "journal_mode", "synchronous", "busy_timeout"):
        v = conn.execute(f"PRAGMA {name}").fetchone()[0]
        print(f"  {name:<16} = {v}")

    # ⑥ 完整性
    print("\n⑥ 完整性检查")
    print(f"  integrity_check    : {integrity_check(conn)}")
    fk = foreign_key_check(conn)
    print(f"  foreign_key_check  : {len(fk)} 条违规")

    # ⑦ 幂等
    print("\n⑦ 重复 init_db() 应幂等")
    conn.close()
    conn = init_db(db_path)
    print(f"  表总数: {table_count(conn)} （期望 {EXPECTED_TABLES}）")
    conn.close()

    # ⑧ 上下文管理器
    print("\n⑧ open_db() 上下文管理器")
    with open_db(db_path) as c:
        n = c.execute("SELECT COUNT(*) AS c FROM dict_enum").fetchone()["c"]
        print(f"  SELECT 1 正常，dict_enum 共 {n} 项")

    # ⑨ reset_db 防御
    print("\n⑨ reset_db 必须显式 confirm")
    try:
        reset_db(db_path)
        print("  ✗ 未拦截")
    except ValueError as e:
        print(f"  ✓ 已拦截: {e}")

    # 清理
    for suffix in ("", "-wal", "-shm"):
        f = Path(str(db_path) + suffix)
        if f.exists():
            f.unlink()

    print("\n" + "=" * 64)
    print("✓ db.py 自查完成")
    print("=" * 64)