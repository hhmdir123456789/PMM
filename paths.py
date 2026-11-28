# -*- coding: utf-8 -*-
"""运行路径：同时兼容「源码运行」与「PyInstaller 打包运行」

为什么需要：
  * 源码运行时，`Path(__file__).parent` 就是项目目录；
  * PyInstaller 单文件运行时，`__file__` 指向临时解压目录（_MEIPASS），
    程序退出即删除。若数据库、输出、凭据写在那里，用户数据会丢。

因此区分两个根：
  APP_DIR     可写根目录。源码时=项目目录；打包时=exe 所在目录。
  BUNDLE_DIR  只读资源根。源码时=项目目录；打包时=_MEIPASS。

打包首次运行时 ensure_runtime() 会把 data/ 与 assets/ 复制到 exe 旁边，
并创建 outputs/ media/ backups/ 等可写目录；若没有 pmm.db 且带了 demo.db，
自动复制一份，保证"双击就有故事看"。
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

__all__ = ["APP_DIR", "BUNDLE_DIR", "FROZEN", "app_path", "bundle_path",
           "ensure_runtime"]

# Windows 默认控制台是 GBK，打印 ✓ 之类字符会直接抛 UnicodeEncodeError。
# 这里统一把 stdout/stderr 改成容错模式，避免自检/日志把程序带崩。
try:
    sys.stdout.reconfigure(errors="replace")
    sys.stderr.reconfigure(errors="replace")
except (AttributeError, OSError):
    pass

FROZEN = bool(getattr(sys, "frozen", False))

APP_DIR = (Path(sys.executable).resolve().parent if FROZEN
           else Path(__file__).resolve().parent)
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))


def app_path(*parts) -> Path:
    """可写路径（相对 exe / 项目目录）。"""
    return APP_DIR.joinpath(*parts)


def bundle_path(*parts) -> Path:
    """只读资源路径（相对打包解压目录 / 项目目录）。"""
    return BUNDLE_DIR.joinpath(*parts)


def ensure_runtime() -> None:
    """打包运行时准备目录与示例库；源码运行时什么都不做。"""
    if not FROZEN:
        return

    for name in ("data", "assets", "docs"):
        src, dst = bundle_path(name), app_path(name)
        if src.exists() and not dst.exists():
            try:
                shutil.copytree(src, dst)
            except OSError:
                pass

    for rel in ("outputs", "media", "backups"):
        try:
            app_path(rel).mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
    try:
        app_path("data", "assist").mkdir(parents=True, exist_ok=True)
        app_path("assets", "fonts").mkdir(parents=True, exist_ok=True)
    except OSError:
        pass

    db_file = app_path("pmm.db")
    demo = bundle_path("demo.db")
    if not db_file.exists() and demo.exists():
        try:
            shutil.copy2(demo, db_file)
        except OSError:
            pass


if FROZEN:
    ensure_runtime()
