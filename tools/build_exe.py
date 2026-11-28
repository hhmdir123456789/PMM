# -*- coding: utf-8 -*-
"""打包 PMM 桌面端为单文件 exe（PyInstaller）

用法：
    python tools/build_exe.py            # 生成 dist/PMM.exe
    python tools/build_exe.py --console  # 带控制台（排错用）

打包内容：
  ui_main.py 入口
  schema.sql / data / assets / index.html / docs / demo.db / README.md
排除：
  ChatTTS / torch / soundfile（语音是懒加载，不需要打进包）
  openai（LLM 可选）
  cad_bridge / rust_dxf_parser（CAD 导入只在 main.py 命令行用）
  PySide6 的 WebEngine / Quick / 3D / Charts 等未使用模块
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    import PyInstaller.__main__

    console = "--console" in sys.argv
    name = "PMM"
    if "--name" in sys.argv:
        name = sys.argv[sys.argv.index("--name") + 1]

    args = [
        str(ROOT / "ui_main.py"),
        "--noconfirm",
        "--clean",
        "--onefile",
        "--console" if console else "--windowed",
        "--name",
        name,
        "--distpath", str(ROOT / "dist"),
        "--workpath", str(ROOT / "build"),
        "--specpath", str(ROOT / "build"),
        "--exclude-module", "ChatTTS",
        "--exclude-module", "torch",
        "--exclude-module", "soundfile",
        "--exclude-module", "openai",
        "--exclude-module", "cad_bridge",
        "--exclude-module", "rust_dxf_parser",
        "--exclude-module", "PySide6.QtWebEngineCore",
        "--exclude-module", "PySide6.QtWebEngineWidgets",
        "--exclude-module", "PySide6.QtWebEngineQuick",
        "--exclude-module", "PySide6.QtQuick",
        "--exclude-module", "PySide6.QtQml",
        "--exclude-module", "PySide6.Qt3DCore",
        "--exclude-module", "PySide6.Qt3DRender",
        "--exclude-module", "PySide6.QtCharts",
        "--exclude-module", "PySide6.QtDataVisualization",
        "--exclude-module", "PySide6.QtDesigner",
        "--exclude-module", "PySide6.QtHelp",
        "--exclude-module", "PySide6.QtPdf",
        "--exclude-module", "PySide6.QtSql",
        "--exclude-module", "PySide6.QtTest",
    ]

    # 随包数据（只读资源 + 示例库）
    datas = [
        ("schema.sql", "."),
        ("index.html", "."),
        ("README.md", "."),
        ("demo.db", "."),
        ("data/assist", "data/assist"),
        ("data/README.md", "data"),
        ("assets", "assets"),
        ("docs", "docs"),
    ]
    for src, dst in datas:
        path = ROOT / src
        if path.exists():
            args += ["--add-data", f"{path}{os.pathsep}{dst}"]
        else:
            print(f"[warn] 缺少 {src}，跳过")

    print("PyInstaller 参数:")
    for a in args:
        print("  ", a)
    print()

    PyInstaller.__main__.run(args)

    exe = ROOT / "dist" / f"{name}.exe"
    if exe.exists():
        print(f"\n完成: {exe}（{exe.stat().st_size / 1024 / 1024:.1f} MB）")
        return 0
    print("\n构建失败：dist/PMM.exe 不存在")
    return 1


if __name__ == "__main__":
    sys.exit(main())
