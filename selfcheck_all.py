# -*- coding: utf-8 -*-
"""一键跑遍所有"可无人值守"的模块自检

跳过需要各自启动方式的入口：
  * ui_main.py  → 用 --selfcheck / --screenshot
  * web_api.py  → 起服务后访问 /health
  * main.py     → 建库 / 演示入口
  * demo_*.py   → 端到端演示（会写库）

用法：
    python selfcheck_all.py              # 全跑
    python selfcheck_all.py --list       # 只列清单
    python selfcheck_all.py db core      # 只跑指定模块

退出码：0 全过；1 有失败。
"""
from __future__ import annotations

import os
import subprocess
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
SKIP = {"ui_main", "web_api", "main", "demo_full", "demo_ultimate",
        "diagnose_chimera", "selfcheck_all"}


def discover() -> list:
    out = []
    for name in sorted(os.listdir(BASE)):
        if not name.endswith(".py"):
            continue
        mod = name[:-3]
        if mod in SKIP:
            continue
        path = os.path.join(BASE, name)
        try:
            src = open(path, encoding="utf-8-sig", errors="replace").read()
        except OSError:
            continue
        if 'if __name__ == "__main__"' in src:
            out.append(mod)
    return out


def main(argv: list) -> int:
    if "--list" in argv:
        mods = discover()
        print(f"{len(mods)} 个可无人值守自检：")
        print(", ".join(mods))
        return 0

    picked = [a for a in argv if not a.startswith("-")]
    mods = picked or discover()
    if not mods:
        print("没有可运行的自检模块")
        return 0

    failed = []
    for mod in mods:
        path = os.path.join(BASE, f"{mod}.py")
        if not os.path.exists(path):
            failed.append((mod, "文件不存在", ""))
            continue
        try:
            res = subprocess.run([sys.executable, path], cwd=BASE,
                                 capture_output=True, text=True,
                                 encoding="utf-8", errors="replace",
                                 timeout=180)
        except subprocess.TimeoutExpired:
            failed.append((mod, "超时(180s)", ""))
            print(f"  ⏱ {mod}")
            continue
        ok = res.returncode == 0
        print(f"  {'✓' if ok else '✗'} {mod}")
        if not ok:
            tail = ((res.stdout or "") + (res.stderr or "")).strip().splitlines()
            failed.append((mod, f"exit={res.returncode}",
                           tail[-1] if tail else ""))

    print()
    total = len(mods)
    print(f"{'✓' if not failed else '✗'} {total - len(failed)}/{total} 通过")
    for mod, why, tail in failed:
        print(f"  ✗ {mod}: {why}  {tail[:120]}")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
