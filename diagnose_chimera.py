"""diagnose_chimera.py — 定位 chimera_core.dll 到底是什么

跑法:
  python diagnose_chimera.py
"""
import ctypes
import hashlib
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from chimera_bridge import _candidate_paths, ABI_VERSION

EXPECTED_SYMBOLS = [
    "chimera_abi_version",
    "chimera_scene_new",
    "chimera_scene_free",
    "chimera_scene_add_instance",
    "chimera_scene_update_transform",
    "chimera_scene_remove_instance",
    "chimera_scene_raycast",
]

print("=" * 64)
print("Chimera DLL 诊断")
print("=" * 64)

# ① 查找
print("\n① 查找候选路径")
seen = set()
found = []
for c in _candidate_paths(None):
    if c in seen:
        continue
    seen.add(c)
    p = Path(c)
    exists = p.exists()
    print(f"  {'✓' if exists else '✗'} {p}")
    if exists:
        found.append(p)

if not found:
    print("\n✗ 未找到 chimera_core.dll")
    sys.exit(1)

target = found[0]
print(f"\n诊断目标: {target}")

# ② 文件信息
print("\n② 文件信息")
stat = target.stat()
print(f"  大小     : {stat.st_size} bytes")
print(f"  修改时间 : {datetime.fromtimestamp(stat.st_mtime)}")
raw = target.read_bytes()
print(f"  SHA256   : {hashlib.sha256(raw).hexdigest()}")

if sys.platform == "win32" and len(raw) >= 64 and raw[:2] == b"MZ":
    pe_off = int.from_bytes(raw[0x3C:0x40], "little")
    if pe_off + 6 <= len(raw) and raw[pe_off:pe_off+4] == b"PE\0\0":
        machine = int.from_bytes(raw[pe_off+4:pe_off+6], "little")
        arch = {0x8664: "x64", 0x14c: "x86", 0xaa64: "ARM64"}.get(
            machine, f"0x{machine:04x}")
        py_bits = 64 if sys.maxsize > 2**32 else 32
        print(f"  PE 架构  : {arch}（Python: {py_bits} 位）")
        if (arch == "x64" and py_bits == 32) or (arch == "x86" and py_bits == 64):
            print("  ⚠ 架构与 Python 不匹配")
    else:
        print(f"  ✗ 不是标准 PE/DLL 文件头: {raw[:16]!r}")
elif len(raw) < 64:
    print(f"  ✗ 文件过小，疑似空壳/占位")
    print(f"     前 32 字节: {raw[:32]!r}")

# ③ 加载
print(f"\n③ 尝试 CDLL 加载")
try:
    lib = ctypes.CDLL(str(target))
    print("  ✓ 加载成功")
except OSError as e:
    print(f"  ✗ 加载失败: {e}")
    if "193" in str(e):
        print("    提示: 32/64 位不匹配")
    sys.exit(2)

# ④ 符号探测
print(f"\n④ 探测 {len(EXPECTED_SYMBOLS)} 个期望符号")
ok = 0
missing = []
for name in EXPECTED_SYMBOLS:
    try:
        getattr(lib, name)
        print(f"  ✓ {name}")
        ok += 1
    except AttributeError:
        print(f"  ✗ {name}")
        missing.append(name)

# ⑤ 结论
print("\n" + "=" * 64)
if ok == len(EXPECTED_SYMBOLS):
    lib.chimera_abi_version.restype = ctypes.c_uint32
    ver = lib.chimera_abi_version()
    print(f"✓ 完整可用 — ABI 版本 {ver}（期望 {ABI_VERSION}）")
    print("=" * 64)
    sys.exit(0)

print(f"✗ 不完整 — {ok}/{len(EXPECTED_SYMBOLS)} 符号就位")
print(f"  缺失: {', '.join(missing)}")
print()
print("结论：这不是有效的 Chimera 引擎产物。")
print()
print("可能原因：")
print("  a) 误复制了同名但无关的 dll")
print("  b) 文件是空壳/占位")
print("  c) 编译时没加 extern \"C\"，符号被 name mangling")
print("  d) 旧版/不兼容版本")
print()
print("处理建议：")
print("  1. 删掉这个 dll，重新从源码编译：")
print("       cd chimera_engine")
print("       cargo build --release")
print("     把 target/release/chimera_core.dll 复制到 MY_PMM/")
print("  2. 若暂时没有产物，让 Chimera 走降级即可，")
print("     SQLite 主链路不受影响。")
print("=" * 64)
sys.exit(3)