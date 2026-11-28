"""PMM 记忆媒体 —— 图片 / 音频 / 视频 / 文档附件

设计（对应 schema.memory_media）：
  * 一条记忆可以挂多个媒体；媒体文件复制进项目 media/<agent_uid>/ 下，
    库里存绝对路径 + SHA256，原文件删了也不影响（verify 能发现被替换）
  * 图片自动生成缩略图（Pillow，长边 480），存 thumbnail_uri
  * 音视频只做登记与校验，播放交给系统默认播放器（界面里"打开"）
  * 媒体类型按扩展名判定，也允许显式传入
  * 所有写操作写审计；删除媒体可选择同时删文件

用法：
  from media import attach_media, list_media, verify_media, remove_media
  mid = attach_media(conn, agent_uid, memory_uid, "D:/photos/family.jpg")
"""
from __future__ import annotations

from paths import app_path

import hashlib
import os
import sqlite3
import uuid
from pathlib import Path
from typing import Optional

from audit import log

__all__ = [
    "MEDIA_DIR", "attach_media", "list_media", "verify_media",
    "remove_media", "detect_media_type", "media_by_memory",
]

# 可用 PMM_MEDIA_DIR 覆盖（自检/测试用）
MEDIA_DIR = Path(os.environ.get("PMM_MEDIA_DIR")
        or app_path("media"))

_EXT_MAP = {
    "photo": {"jpg", "jpeg", "png", "gif", "webp", "bmp", "heic", "tif", "tiff"},
    "video": {"mp4", "mov", "m4v", "avi", "mkv", "webm"},
    "audio": {"mp3", "wav", "m4a", "aac", "flac", "ogg", "opus"},
    "document": {"pdf", "txt", "md", "doc", "docx", "xls", "xlsx",
                 "ppt", "pptx"},
}

_THUMB_MAX = 480


def detect_media_type(path: Path) -> str:
    ext = path.suffix.lower().lstrip(".")
    for media_type, exts in _EXT_MAP.items():
        if ext in exts:
            return media_type
    raise ValueError(f"无法识别的媒体类型: {path.suffix or '(无扩展名)'}")


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _new_media_uid() -> str:
    return f"MM-{uuid.uuid4().hex[:12].upper()}"


def _store_path(agent_uid: str, memory_uid: str, ext: str) -> Path:
    folder = MEDIA_DIR / agent_uid
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{memory_uid}-{uuid.uuid4().hex[:8]}"
    return folder / f"{stem}{ext}"


def _make_thumbnail(src: Path, stored: Path) -> Optional[str]:
    """图片生成缩略图，返回缩略图路径；非图片或失败返回 None。"""
    try:
        from PIL import Image
    except Exception:
        return None
    try:
        img = Image.open(stored)
        img.thumbnail((_THUMB_MAX, _THUMB_MAX))
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        thumb = src.with_name(src.stem + "-thumb.jpg")
        img.save(thumb, "JPEG", quality=85)
        return str(thumb)
    except Exception:
        return None


def _memory_row(conn: sqlite3.Connection, memory_uid: str):
    row = conn.execute(
        "SELECT * FROM memory_item WHERE memory_uid=?", (memory_uid,)
    ).fetchone()
    if not row:
        raise ValueError(f"记忆不存在: {memory_uid}")
    return row


def attach_media(conn: sqlite3.Connection, agent_uid: str, memory_uid: str,
                 file_path: str, media_type: Optional[str] = None,
                 captured_at: Optional[str] = None,
                 location: Optional[str] = None,
                 device: Optional[str] = None,
                 copy_into_store: bool = True,
                 actor: str = "self") -> str:
    """把文件挂到一条记忆上，返回 media_uid。"""
    mem = _memory_row(conn, memory_uid)
    if mem["agent_uid"] != agent_uid:
        raise ValueError(f"记忆不属于该主体: {memory_uid}")

    src = Path(file_path)
    if not src.exists():
        raise FileNotFoundError(f"媒体文件不存在: {file_path}")

    mtype = media_type or detect_media_type(src)
    if mtype not in _EXT_MAP:
        raise ValueError(f"非法 media_type: {mtype}")

    if copy_into_store:
        stored = _store_path(agent_uid, memory_uid, src.suffix.lower())
        stored.write_bytes(src.read_bytes())
    else:
        stored = src.resolve()

    file_hash = _sha256_file(stored)
    thumb = (_make_thumbnail(src, stored) if mtype == "photo" else None)

    uid = _new_media_uid()
    conn.execute(
        """INSERT INTO memory_media
           (media_uid, memory_uid, agent_uid, media_type, original_uri,
            thumbnail_uri, file_hash, captured_at, location, device)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (uid, memory_uid, agent_uid, mtype, str(stored), thumb,
         file_hash, captured_at, location, device),
    )
    log(conn, agent_uid, actor, "create", "memory_media", uid,
        detail={"memory_uid": memory_uid, "media_type": mtype,
                "file": stored.name, "hash": file_hash[:16]})
    conn.commit()
    return uid


def list_media(conn: sqlite3.Connection, memory_uid: str):
    return conn.execute(
        "SELECT * FROM memory_media WHERE memory_uid=? ORDER BY id",
        (memory_uid,),
    ).fetchall()


def media_by_memory(conn: sqlite3.Connection, agent_uid: str):
    """按记忆聚合媒体数量，返回 {memory_uid: [rows...]}。"""
    rows = conn.execute(
        "SELECT * FROM memory_media WHERE agent_uid=? ORDER BY id",
        (agent_uid,),
    ).fetchall()
    out: dict[str, list] = {}
    for r in rows:
        out.setdefault(r["memory_uid"], []).append(r)
    return out


def verify_media(conn: sqlite3.Connection, media_uid: str,
                 actor: str = "self") -> dict:
    """重算文件哈希，返回 {ok, reason, expected, actual}。"""
    row = conn.execute(
        "SELECT * FROM memory_media WHERE media_uid=?", (media_uid,)
    ).fetchone()
    if not row:
        raise ValueError(f"媒体不存在: {media_uid}")

    stored = Path(row["original_uri"])
    expected = row["file_hash"] or ""
    actual, reason, ok = "", None, False
    if not stored.exists():
        reason = f"文件不存在: {stored}"
    else:
        actual = _sha256_file(stored)
        ok = bool(expected) and actual == expected
        if not ok:
            reason = "SHA256 与登记值不一致（文件被替换）"

    log(conn, row["agent_uid"], actor, "write", "memory_media", media_uid,
        result="ok" if ok else "fail",
        detail={"op": "verify", "reason": reason,
                "expected": expected[:16], "actual": actual[:16]})
    conn.commit()
    return {"ok": ok, "reason": reason,
            "expected": expected, "actual": actual}


def remove_media(conn: sqlite3.Connection, media_uid: str,
                 delete_file: bool = True, actor: str = "self") -> None:
    """删除媒体记录；delete_file=True 同时删库里的文件和缩略图。"""
    row = conn.execute(
        "SELECT * FROM memory_media WHERE media_uid=?", (media_uid,)
    ).fetchone()
    if not row:
        raise ValueError(f"媒体不存在: {media_uid}")

    if delete_file:
        for key in ("original_uri", "thumbnail_uri"):
            p = row[key]
            if p:
                try:
                    Path(p).unlink(missing_ok=True)
                except OSError:
                    pass

    conn.execute("DELETE FROM memory_media WHERE media_uid=?", (media_uid,))
    log(conn, row["agent_uid"], actor, "write", "memory_media", media_uid,
        detail={"op": "remove", "memory_uid": row["memory_uid"],
                "media_type": row["media_type"], "deleted_file": delete_file})
    conn.commit()


# ============================================================
# 自查
# ============================================================

if __name__ == "__main__":
    import sys
    import tempfile
    import wave

    from audit import verify_chain

    work = Path(tempfile.mkdtemp(prefix="pmm_media_"))
    os.environ["PMM_MEDIA_DIR"] = str(work / "store")
    MEDIA_DIR = Path(os.environ["PMM_MEDIA_DIR"])

    db_path = work / "media.db"
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE person_subject (
            agent_uid TEXT PRIMARY KEY, display_name TEXT NOT NULL);
        CREATE TABLE memory_item (
            memory_uid TEXT PRIMARY KEY, agent_uid TEXT NOT NULL,
            memory_type TEXT NOT NULL DEFAULT 'episodic',
            title TEXT NOT NULL, content_summary TEXT, event_time TEXT,
            privacy_level TEXT NOT NULL DEFAULT 'family');
        CREATE TABLE memory_media (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            media_uid TEXT NOT NULL UNIQUE, memory_uid TEXT,
            agent_uid TEXT NOT NULL, media_type TEXT NOT NULL,
            original_uri TEXT NOT NULL, thumbnail_uri TEXT,
            file_hash TEXT NOT NULL, captured_at TEXT, location TEXT,
            device TEXT, source_type TEXT NOT NULL DEFAULT 'experienced',
            privacy_level TEXT NOT NULL DEFAULT 'family',
            created_at TEXT NOT NULL DEFAULT (datetime('now')));
        CREATE TABLE audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT, audit_uid TEXT NOT NULL UNIQUE,
            agent_uid TEXT, actor_id TEXT NOT NULL, action_type TEXT NOT NULL,
            target_type TEXT, target_uid TEXT, result TEXT NOT NULL,
            detail_json TEXT, prev_hash TEXT, current_hash TEXT NOT NULL,
            created_at TEXT NOT NULL);
    """)
    conn.execute("INSERT INTO person_subject VALUES ('PMM-A','张三')")
    conn.execute("INSERT INTO memory_item (memory_uid, agent_uid, title) "
                 "VALUES ('MEM-1','PMM-A','1990年全家福')")
    conn.commit()

    # 造一张真图片 + 一段真 wav
    img_path = work / "family.png"
    wav_path = work / "voice.wav"
    from PIL import Image
    Image.new("RGB", (800, 600), (40, 44, 52)).save(img_path)
    with wave.open(str(wav_path), "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" * 800)

    failures, checks = [], []

    def expect(label, actual, want):
        checks.append(label)
        ok = actual == want
        if not ok:
            failures.append(label)
        print(f"  {'✓' if ok else '✗'} {label}: {actual}（期望 {want}）")

    print("=" * 60)
    print("media.py 自查")
    print("=" * 60)

    print("\n① 类型识别")
    expect("png → photo", detect_media_type(img_path), "photo")
    expect("wav → audio", detect_media_type(wav_path), "audio")
    try:
        detect_media_type(work / "x.zzz")
        failures.append("未知类型未拦截")
        print("  ✗ 未知类型未拦截")
    except ValueError:
        print("  ✓ 未知类型被拒")

    print("\n② 挂图片（带缩略图）")
    mid = attach_media(conn, "PMM-A", "MEM-1", str(img_path))
    row = conn.execute(
        "SELECT * FROM memory_media WHERE media_uid=?", (mid,)).fetchone()
    print(f"  media = {mid}")
    expect("类型", row["media_type"], "photo")
    expect("复制进 store", str(row["original_uri"]).startswith(str(MEDIA_DIR)), True)
    expect("缩略图存在", bool(row["thumbnail_uri"]) and Path(row["thumbnail_uri"]).exists(), True)
    expect("哈希长度", len(row["file_hash"]), 64)

    print("\n③ 挂音频")
    aid = attach_media(conn, "PMM-A", "MEM-1", str(wav_path), captured_at="1990-06-01")
    arow = conn.execute(
        "SELECT * FROM memory_media WHERE media_uid=?", (aid,)).fetchone()
    expect("类型", arow["media_type"], "audio")
    expect("无缩略图", arow["thumbnail_uri"], None)

    print("\n④ 列表 / 校验")
    expect("列表数量", len(list_media(conn, "MEM-1")), 2)
    expect("按主体聚合", len(media_by_memory(conn, "PMM-A")["MEM-1"]), 2)
    res = verify_media(conn, mid)
    expect("图片校验", res["ok"], True)

    print("\n⑤ 篡改检测")
    Path(row["original_uri"]).write_bytes(b"tampered")
    res = verify_media(conn, mid)
    expect("篡改后失败", res["ok"], False)

    print("\n⑥ 删除")
    remove_media(conn, aid)
    expect("删除后数量", len(list_media(conn, "MEM-1")), 1)
    remove_media(conn, mid)
    expect("全部删除", len(list_media(conn, "MEM-1")), 0)

    print("\n⑦ 审计链")
    chain = verify_chain(conn)
    expect("链完整", bool(chain.get("ok")), True)

    conn.close()
    import shutil
    shutil.rmtree(work, ignore_errors=True)

    print("\n" + "=" * 60)
    if failures:
        print(f"✗ {len(failures)} 项不一致: {'、'.join(failures)}")
        sys.exit(1)
    print(f"✓ media.py 自查完成（{len(checks)} 项预期全一致）")
    print("=" * 60)
