"""PMM 数据备份模块

约定：
  * 一律以本项目目录为基准（与启动时的工作目录无关）
  * 备份内容：pmm.db（含 -wal/-shm）、schema.sql、media/、outputs/
  * 打包后立即回读校验：条目数一致 + 内嵌数据库 integrity_check=ok
"""
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from paths import APP_DIR as BASE_DIR  # 打包后指向 exe 所在目录


def _checkpoint(db: Path) -> None:
    """尽量把 WAL 落盘，避免"只备份 pmm.db"时漏掉最新事务。"""
    try:
        conn = sqlite3.connect(str(db))
        try:
            conn.execute("PRAGMA wal_checkpoint(FULL)")
        finally:
            conn.close()
    except Exception:
        pass  # 库被占用等情况不阻断备份，-wal/-shm 会一并打包


def create_backup() -> str:
    """打包数据库、媒体、输出与 schema，返回 zip 路径。失败会抛异常。"""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = BASE_DIR / "backups"
    backup_dir.mkdir(exist_ok=True)
    zip_path = backup_dir / f"PMM_Backup_{timestamp}.zip"

    db = BASE_DIR / "pmm.db"
    targets: list[Path] = []
    if db.exists():
        _checkpoint(db)
        targets.append(db)
        for sfx in ("-wal", "-shm"):
            p = Path(str(db) + sfx)
            if p.exists():
                targets.append(p)

    schema = BASE_DIR / "schema.sql"
    if schema.exists():
        targets.append(schema)

    for sub in ("media", "outputs"):
        d = BASE_DIR / sub
        if d.exists():
            targets.extend(p for p in sorted(d.rglob("*")) if p.is_file())

    if not targets:
        raise RuntimeError(f"没有可备份的内容（基准目录: {BASE_DIR}）")

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in targets:
            zf.write(p, p.relative_to(BASE_DIR).as_posix())

    # 回读校验
    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
        if len(names) != len(targets):
            raise RuntimeError(f"备份条目数异常: 写入 {len(targets)}，读回 {len(names)}")
        if "pmm.db" in names:
            tmp = Path(tempfile.mkdtemp()) / "check.db"
            try:
                tmp.write_bytes(zf.read("pmm.db"))
                conn = sqlite3.connect(str(tmp))
                try:
                    ok = conn.execute("PRAGMA integrity_check").fetchone()[0]
                finally:
                    conn.close()
                if ok != "ok":
                    raise RuntimeError(f"备份内数据库完整性检查失败: {ok}")
            finally:
                if tmp.exists():
                    tmp.unlink()

    return str(zip_path)
