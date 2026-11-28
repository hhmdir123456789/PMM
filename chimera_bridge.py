"""PMM Chimera Bridge — C-ABI 3D 射线拾取引擎封装

设计约定：
  * 只负责 load / 绑定 / 调用，不碰业务、不碰隐私、不落库
  * 只返回 instance_id 和命中距离，应用层拿 id 回 SQLite 查"是什么、谁能看"
  * lib 属性公开，与 main.py 里 ch.lib.chimera_scene_free(scene) 的调用兼容
  * 所有参数前置校验，长度不对立即抛 ValueError，不进入 C 层
  * 错误码 0/-1/-2/-3 与 chimera.h 严格对齐，int 返回值非 0 抛 ChimeraError

库查找优先级（按顺序尝试）：
  1. 显式传入的 lib_path
  2. 环境变量 CHIMERA_LIB
  3. 本模块所在目录
  4. 当前工作目录 cwd
  5. 裸文件名，交给系统 dlopen / LoadLibrary 搜索

平台文件名：
  Windows        : chimera_core.dll
  Linux          : libchimera_core.so / chimera_core.so
  macOS          : libchimera_core.dylib / chimera_core.dylib

符号前缀：加载后自动探测 chimera_*（chimera.h 描述）或 dmgl_*
（capi.rs 实际导出，大明归来命名），两者签名与错误码一致；
dmgl_* 构建没有 abi_version 函数，此时跳过版本校验并把
`Chimera.abi_version` 置为 None。

用法：
  from chimera_bridge import Chimera, probe, is_available

  ok, reason = probe()            # 先探测，不分配引擎资源
  if ok:
      ch = Chimera()
      scene = ch.new_scene()
      try:
          ch.add_instance(scene, mesh, transform)
          hit = ch.raycast(scene, 0, 0, 5, 0, 0, -1)
      finally:
          ch.free_scene(scene)
"""
from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path
from typing import Optional, Sequence

__all__ = [
    "Chimera", "ChimeraHit", "ChimeraError",
    "probe", "is_available",
    "ERR_OK", "ERR_NULL", "ERR_INVALID", "ERR_NOT_FOUND",
    "ABI_VERSION",
]

ABI_VERSION = 1

# ============================================================
# 错误码（与 chimera.h 一致）
# ============================================================

ERR_OK = 0
ERR_NULL = -1
ERR_INVALID = -2
ERR_NOT_FOUND = -3

_ERR_MESSAGES = {
    ERR_OK: "成功",
    ERR_NULL: "空指针异常",
    ERR_INVALID: "数据非法（mesh_len 非 9 倍数 / 变换矩阵不可逆）",
    ERR_NOT_FOUND: "instance_id 不存在",
}


class ChimeraError(RuntimeError):
    """C 函数返回非 0 时抛出，携带错误码和函数名。"""

    def __init__(self, code: int, fn: str = ""):
        self.code = code
        self.fn = fn
        msg = _ERR_MESSAGES.get(code, f"未知错误码 {code}")
        super().__init__(f"{fn} 失败: {msg} (code={code})")


# ============================================================
# 结果结构体（与 chimera.h 的 chimera_hit_t 逐字段对齐）
# ============================================================

class ChimeraHit(ctypes.Structure):
    """8 字节对齐。uint8 后由编译器自动 padding 到 uint32 对齐。

    字段：
      hit         1 = 命中, 0 = 未命中
      instance_id 命中的模型 ID
      tri_id      命中的三角形索引
      t           射线起点到交点距离
    """
    _fields_ = [
        ("hit", ctypes.c_uint8),
        ("instance_id", ctypes.c_uint32),
        ("tri_id", ctypes.c_uint32),
        ("t", ctypes.c_float),
    ]


# ============================================================
# 库查找与加载
# ============================================================

def _platform_names() -> list[str]:
    if sys.platform == "win32":
        return ["chimera_core.dll"]
    if sys.platform == "darwin":
        return ["libchimera_core.dylib", "chimera_core.dylib"]
    return ["libchimera_core.so", "chimera_core.so"]


def _candidate_paths(lib_path: Optional[str | Path]) -> list[str]:
    if lib_path is not None:
        return [str(lib_path)]

    names = _platform_names()
    here = Path(__file__).resolve().parent
    candidates: list[str] = []

    env = os.environ.get("CHIMERA_LIB")
    if env:
        candidates.append(env)

    for n in names:
        candidates.append(str(here / n))

    cwd = Path.cwd()
    if cwd != here:
        for n in names:
            candidates.append(str(cwd / n))

    # 裸文件名交给 OS 搜索（PATH / System32 / LD_LIBRARY_PATH 等）
    candidates.extend(names)
    return candidates


def _load_lib(lib_path: Optional[str | Path]) -> ctypes.CDLL:
    tried: list[str] = []
    last_err: Optional[OSError] = None
    for p in _candidate_paths(lib_path):
        tried.append(p)
        try:
            return ctypes.CDLL(p)
        except OSError as e:
            last_err = e
    raise FileNotFoundError(
        "无法加载 Chimera 库，已尝试以下路径：\n  "
        + "\n  ".join(tried)
        + f"\n最后一次错误：{last_err}\n"
        "提示：\n"
        "  - 把 chimera_core.dll 放到本文件同目录，或\n"
        "  - 设置环境变量 CHIMERA_LIB=绝对路径，或\n"
        "  - Chimera(lib_path=r'C:\\path\\to\\chimera_core.dll')"
    )


_API_PREFIXES = ("chimera_", "dmgl_")

_REQUIRED_SYMBOLS = (
    "scene_new", "scene_free", "scene_add_instance",
    "scene_update_transform", "scene_remove_instance", "scene_raycast",
)


def _detect_prefix(lib: ctypes.CDLL) -> str:
    """探测 dll 的 C-ABI 符号前缀，返回 "chimera_" 或 "dmgl_"。

    找不到任何一套完整符号时抛 AttributeError —— 常见原因是拿到的是
    PyO3 扩展产物（只导出 PyInit_chimera_core），不是 cdylib 的 C 接口。
    """
    for prefix in _API_PREFIXES:
        if all(hasattr(lib, prefix + s) for s in _REQUIRED_SYMBOLS):
            return prefix
    tried = " / ".join(p + "scene_new" for p in _API_PREFIXES)
    raise AttributeError(
        f"未找到 Chimera C-ABI 符号（已试 {tried}）；"
        "该文件可能只是 PyO3 扩展，没有导出 C 接口"
    )


def _bind(lib: ctypes.CDLL, prefix: str = "chimera_") -> None:
    """一次性绑定所有函数签名。缺任一符号会立即 AttributeError。

    仓库里同时存在两套导出前缀：
      chimera_*  include/chimera.h 描述的 ABI
      dmgl_*     capi.rs 实际导出（大明归来命名）
    两者函数签名与错误码一致，前缀由 _detect_prefix() 探测后传入。
    """
    def sym(name: str):
        return getattr(lib, prefix + name)

    # ABI 版本函数是可选的（dmgl_* 构建没有导出它）
    ver_fn = getattr(lib, prefix + "abi_version", None)
    if ver_fn is not None:
        ver_fn.argtypes = []
        ver_fn.restype = ctypes.c_uint32

    f = sym("scene_new")
    f.argtypes = []
    f.restype = ctypes.c_void_p

    f = sym("scene_free")
    f.argtypes = [ctypes.c_void_p]
    f.restype = None

    f = sym("scene_add_instance")
    f.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_float), ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_float),
        ctypes.POINTER(ctypes.c_uint32),
    ]
    f.restype = ctypes.c_int32

    f = sym("scene_update_transform")
    f.argtypes = [
        ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_float),
    ]
    f.restype = ctypes.c_int32

    f = sym("scene_remove_instance")
    f.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    f.restype = ctypes.c_int32

    f = sym("scene_raycast")
    f.argtypes = [
        ctypes.c_void_p,
        ctypes.c_float, ctypes.c_float, ctypes.c_float,
        ctypes.c_float, ctypes.c_float, ctypes.c_float,
        ctypes.POINTER(ChimeraHit),
    ]
    f.restype = None


# ============================================================
# 高层封装
# ============================================================

class Chimera:
    """薄封装。所有写操作由调用方串行化（引擎只保证读线程安全）。"""

    def __init__(self, lib_path: Optional[str | Path] = None):
        self.lib = _load_lib(lib_path)
        self.api_prefix = _detect_prefix(self.lib)
        _bind(self.lib, self.api_prefix)

        self.abi_version: Optional[int] = None
        ver_fn = getattr(self.lib, self.api_prefix + "abi_version", None)
        if ver_fn is not None:
            ver = int(ver_fn())
            if ver != ABI_VERSION:
                raise RuntimeError(
                    f"Chimera ABI 版本不匹配: 期望 {ABI_VERSION}，实际 {ver}"
                )
            self.abi_version = ver
        self._closed = False

    # ---------- 内部 ----------

    def _fn(self, name: str):
        """按探测到的前缀取函数指针（chimera_* / dmgl_*）。"""
        return getattr(self.lib, self.api_prefix + name)

    # ---------- 生命周期 ----------

    def new_scene(self) -> int:
        h = self._fn("scene_new")()
        if not h:
            raise ChimeraError(ERR_NULL, self.api_prefix + "scene_new")
        return int(h)

    def free_scene(self, scene: int) -> None:
        if not scene:
            return
        self._fn("scene_free")(ctypes.c_void_p(scene))

    def close(self) -> None:
        """幂等关闭：仅置标记，不持有内部 scene 引用。"""
        self._closed = True

    def __enter__(self) -> "Chimera":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ---------- 场景操作 ----------

    def add_instance(self, scene: int, mesh: Sequence[float],
                     transform: Sequence[float]) -> int:
        """返回 instance_id，失败抛 ChimeraError。

        mesh        : float 列表，长度必须是 9 的倍数
        transform   : 4x3 行主序，长度 12
        引擎内部会立即拷贝 mesh，函数返回后可释放源数组
        """
        if not scene:
            raise ValueError("scene 为空")
        if len(mesh) == 0 or len(mesh) % 9 != 0:
            raise ValueError(f"mesh 长度必须是 9 的倍数: {len(mesh)}")
        if len(transform) != 12:
            raise ValueError(f"transform 必须是 12 个 float: {len(transform)}")

        mesh_arr = (ctypes.c_float * len(mesh))(*mesh)
        tf_arr = (ctypes.c_float * 12)(*transform)
        out_id = ctypes.c_uint32(0)

        ret = self._fn("scene_add_instance")(
            ctypes.c_void_p(scene),
            mesh_arr, ctypes.c_size_t(len(mesh)),
            tf_arr,
            ctypes.byref(out_id),
        )
        if ret != ERR_OK:
            raise ChimeraError(ret, self.api_prefix + "scene_add_instance")
        return int(out_id.value)

    def update_transform(self, scene: int, instance_id: int,
                         transform: Sequence[float]) -> None:
        if not scene:
            raise ValueError("scene 为空")
        if len(transform) != 12:
            raise ValueError(f"transform 必须是 12 个 float: {len(transform)}")
        tf_arr = (ctypes.c_float * 12)(*transform)
        ret = self._fn("scene_update_transform")(
            ctypes.c_void_p(scene), ctypes.c_uint32(instance_id), tf_arr
        )
        if ret != ERR_OK:
            raise ChimeraError(ret, self.api_prefix + "scene_update_transform")

    def remove_instance(self, scene: int, instance_id: int) -> None:
        if not scene:
            raise ValueError("scene 为空")
        ret = self._fn("scene_remove_instance")(
            ctypes.c_void_p(scene), ctypes.c_uint32(instance_id)
        )
        if ret != ERR_OK:
            raise ChimeraError(ret, self.api_prefix + "scene_remove_instance")

    # ---------- 拾取 ----------

    def raycast(self, scene: int,
                ox: float, oy: float, oz: float,
                dx: float, dy: float, dz: float) -> ChimeraHit:
        """返回 ChimeraHit。未命中时 hit.hit == 0，不抛异常。"""
        if not scene:
            raise ValueError("scene 为空")
        hit = ChimeraHit()
        self._fn("scene_raycast")(
            ctypes.c_void_p(scene),
            float(ox), float(oy), float(oz),
            float(dx), float(dy), float(dz),
            ctypes.byref(hit),
        )
        return hit


# ============================================================
# 探测：不建 scene，失败不抛，用于 main.py 决定是否降级
# ============================================================

def probe(lib_path: Optional[str | Path] = None) -> tuple[bool, str]:
    """尝试加载 + 校验 ABI。成功返回 (True, "")，失败返回 (False, 原因)。

    不做任何引擎资源分配，可安全在启动阶段调用。
    """
    try:
        c = Chimera(lib_path)
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"
    # 不创建 scene，构造函数里已校验 ABI
    return True, ""


def is_available(lib_path: Optional[str | Path] = None) -> bool:
    return probe(lib_path)[0]


# ============================================================
# 自查（python chimera_bridge.py）
# ============================================================

if __name__ == "__main__":
    print("=" * 64)
    print("chimera_bridge.py 自查")
    print("=" * 64)
    print(f"Python: {sys.version.split()[0]}")
    print(f"平台  : {sys.platform}")

    print("\n① probe() 探测")
    ok, reason = probe()
    if not ok:
        print(f"  ✗ 不可用: {reason}")
        print("\n  这是预期降级情况，不影响 SQLite 主链路。")
        sys.exit(0)
    print("  ✓ 库已加载，ABI 校验通过")

    print("\n② 建场景 + 加三角形")
    ch = Chimera()
    abi = "未提供" if ch.abi_version is None else ch.abi_version
    print(f"  符号前缀 = {ch.api_prefix}  ABI = {abi}")
    scene = ch.new_scene()
    try:
        mesh = [0, 0, 0,  1, 0, 0,  0, 1, 0]
        tf = [1, 0, 0, 0,
              0, 1, 0, 0,
              0, 0, 1, 0]
        inst = ch.add_instance(scene, mesh, tf)
        print(f"  instance_id = {inst}")

        print("\n③ 射线命中三角形内部（0.25, 0.25, 5）方向 -Z")
        hit = ch.raycast(scene, 0.25, 0.25, 5.0, 0, 0, -1)
        if hit.hit:
            print(f"  ✓ 命中 instance={hit.instance_id} "
                  f"tri={hit.tri_id} t={hit.t:.3f}")
            assert hit.instance_id == inst
            assert abs(hit.t - 5.0) < 1e-3
        else:
            print("  ✗ 未命中")

        print("\n④ 射线打空（10, 10, 5）方向 -Z")
        miss = ch.raycast(scene, 10.0, 10.0, 5.0, 0, 0, -1)
        print(f"  hit = {bool(miss.hit)}  （期望 False）")

        print("\n⑤ 参数校验（应当全部被拒）")
        bad_cases = [
            ("mesh 非 9 倍数", lambda: ch.add_instance(scene, [0, 0], tf)),
            ("transform 非 12", lambda: ch.add_instance(scene, mesh, [1, 0, 0])),
            ("空 mesh",       lambda: ch.add_instance(scene, [], tf)),
        ]
        for name, fn in bad_cases:
            try:
                fn()
                print(f"  ✗ {name}: 未拦截")
            except ValueError as e:
                print(f"  ✓ {name}: {e}")

        print("\n⑥ 更新变换")
        tf2 = [1, 0, 0, 10,
               0, 1, 0, 0,
               0, 0, 1, 0]
        ch.update_transform(scene, inst, tf2)
        print("  ✓ update_transform 成功")

        print("\n⑦ 移除实例")
        ch.remove_instance(scene, inst)
        print("  ✓ remove_instance 成功")

        print("\n⑧ 移除不存在的 id（期望 ChimeraError -3）")
        try:
            ch.remove_instance(scene, inst)
            print("  ✗ 未拦截")
        except ChimeraError as e:
            print(f"  ✓ 已拦截: code={e.code}")

    finally:
        ch.free_scene(scene)
        print("\n⑨ free_scene 已调用")

    print("\n" + "=" * 64)
    print("✓ chimera_bridge.py 自查完成")
    print("=" * 64)