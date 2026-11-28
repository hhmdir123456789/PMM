"""PMM 轻量向量检索 —— 字符 n-gram 特征哈希 + 余弦

P5 的"向量"是本地可解释的近似语义，不是神经网络 embedding：
  * 把文本拆成 2~3 字滑窗（中文无需分词），用 MD5 稳定哈希到 512 维
  * L2 归一化后算余弦相似度
  * 解决"字面不同但共享词素"的召回（如「全家合影」↔「1990年全家福」）
  * 不引入任何依赖，不联网；将来换真 embedding 只需替换 embed()

用法：
  from embedding import similarity, embed
  similarity("全家合影", "1990年全家福")
"""
from __future__ import annotations

import hashlib
import math

__all__ = ["DIM", "embed", "cosine", "similarity"]

DIM = 512


def _grams(text: str) -> list[str]:
    t = "".join(ch for ch in (text or "").lower() if not ch.isspace())
    grams = []
    for n in (2, 3):
        for i in range(0, max(0, len(t) - n + 1)):
            grams.append(t[i:i + n])
    return grams or [t] if t else []


def embed(text: str) -> dict[int, float]:
    """文本 → 稀疏单位向量（dict: 维度 → 权重）。"""
    vec: dict[int, float] = {}
    for gram in _grams(text):
        idx = int(hashlib.md5(gram.encode("utf-8")).hexdigest()[:8], 16) % DIM
        vec[idx] = vec.get(idx, 0.0) + 1.0
    norm = math.sqrt(sum(v * v for v in vec.values()))
    if norm:
        for k in vec:
            vec[k] /= norm
    return vec


def cosine(a: dict[int, float], b: dict[int, float]) -> float:
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    return sum(w * b.get(k, 0.0) for k, w in a.items())


def similarity(a: str, b: str) -> float:
    return round(cosine(embed(a), embed(b)), 4)


# ============================================================
# 自查
# ============================================================

if __name__ == "__main__":
    import sys

    failures, checks = [], []

    def expect(label, actual, cond=None, want=None):
        checks.append(label)
        ok = actual == want if want is not None else bool(actual)
        if not ok:
            failures.append(label)
        print(f"  {'✓' if ok else '✗'} {label}: {actual}")

    print("=" * 60)
    print("embedding.py 自查")
    print("=" * 60)

    print("\n① 相近 > 无关")
    near = similarity("全家合影", "1990年全家福")
    far = similarity("全家合影", "2003年第一份工作")
    print(f"  相近={near}  无关={far}")
    expect("相近分数更高", near > far, want=True)

    print("\n② 同义改写（共享词素）")
    s = similarity("父亲住院那晚", "2012年父亲住院")
    print(f"  相似度={s}")
    expect("超过阈值", s > 0.15, want=True)

    print("\n③ 边界")
    expect("空串", similarity("", "x"), want=0.0)
    expect("自身", similarity("全家福", "全家福"), want=1.0)

    print("\n" + "=" * 60)
    if failures:
        print(f"✗ {len(failures)} 项不一致: {'、'.join(failures)}")
        sys.exit(1)
    print(f"✓ embedding.py 自查完成（{len(checks)} 项预期全一致）")
    print("=" * 60)
