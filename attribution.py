# -*- coding: utf-8 -*-
"""PMM 生成内容溯源查验（对抗"大模型把 1990 年去北京编成去上海"）

设计取舍（与"一律要求引用"的方案不同）：
  * PMM 默认是**本地模板生成**，模板不会、也不该带引用标记；
  * 因此把结果分成三态，而不是二态：
      verified      有引用且全部来自注入上下文
      unverifiable  没有引用（模板生成 / 模型未标注）——不判为幻觉
      suspicious    引用了**未注入的编号**——这是硬证据，判失败
  * 只有在 `require_citation=True`（如显式开启 LLM 严格模式）时，
    缺少引用才判失败。

用法：
    from attribution import check_citations, strip_citations
    res = check_citations(text, injected_uids)
    res["state"]  # verified / unverifiable / suspicious
"""
from __future__ import annotations

import re

# 先整段取方括号内容，再去掉 "MEM-" / "记忆:" 前缀，兼容多种写法
_BRACKET_RE = re.compile(r"\[([^\[\]]{3,48})\]")
_PREFIX_RE = re.compile(r"^\s*(?:MEM|记忆)\s*[-:：]?\s*", re.IGNORECASE)
_UID_RE = re.compile(r"^[A-Za-z0-9]{4,}$")

__all__ = ["extract_citations", "check_citations",
           "strip_citations", "coverage_ratio"]


def _norm(uid: str) -> str:
    """统一编号形式：去掉 MEM- / 记忆: 前缀，大写。"""
    body = str(uid or "").strip()
    while True:
        stripped = _PREFIX_RE.sub("", body)
        if stripped == body:
            break
        body = stripped
    return body.upper()


def _bracket_body(raw: str) -> str:
    body = _PREFIX_RE.sub("", raw).strip()
    while True:
        stripped = _PREFIX_RE.sub("", body)
        if stripped == body:
            break
        body = stripped
    return body.upper()


def extract_citations(text: str) -> list[str]:
    """按出现顺序去重提取引用编号（统一大写、去掉 MEM- 前缀）。"""
    seen, out = set(), []
    for raw in _BRACKET_RE.findall(text or ""):
        body = _bracket_body(raw)
        if not _UID_RE.match(body):
            continue
        if body not in seen:
            seen.add(body)
            out.append(body)
    return out


def check_citations(text: str, injected_uids, *,
                    require_citation: bool = False) -> dict:
    """校验引用是否都来自本次注入的记忆。

    返回 {"ok", "state", "citations", "invalid", "reason"}
    """
    cites = extract_citations(text)
    injected = {_norm(u) for u in (injected_uids or []) if u}

    if not cites:
        if require_citation:
            return {"ok": False, "state": "missing", "citations": [],
                    "invalid": [],
                    "reason": "要求标注来源，但生成内容未包含任何 [MEM-…] 引用"}
        return {"ok": True, "state": "unverifiable", "citations": [],
                "invalid": [],
                "reason": "生成内容未标注记忆来源（模板生成时不强制）"}

    invalid = [c for c in cites if _norm(c) not in injected]
    if invalid:
        return {"ok": False, "state": "suspicious", "citations": cites,
                "invalid": invalid,
                "reason": f"引用了未注入的记忆编号: {', '.join(invalid)}"}

    return {"ok": True, "state": "verified", "citations": cites,
            "invalid": [],
            "reason": f"引用 {len(cites)} 条，全部来自本次注入上下文"}


def strip_citations(text: str) -> str:
    """展示给用户时去掉编号标签。"""
    def _drop(match):
        body = _bracket_body(match.group(1))
        return "" if _UID_RE.match(body) else match.group(0)

    cleaned = _BRACKET_RE.sub(_drop, text or "")
    return re.sub(r"[ \t]{2,}", " ", cleaned).strip()


def _trigrams(s: str) -> set:
    s = re.sub(r"\s+", "", s or "")
    if len(s) < 3:
        return {s} if s else set()
    return {s[i:i + 3] for i in range(len(s) - 2)}


def coverage_ratio(text: str, memories) -> float:
    """生成文本被记忆语料覆盖的比例（0~1），作为"软证据"。

    memories: 可迭代对象，元素为 str 或带 content_summary/title 的 Row/dict。
    只用于提示"这段话有多少能在记忆里找到出处"，不单独判失败。
    """
    corpus = []
    for m in memories or []:
        if isinstance(m, str):
            corpus.append(m)
            continue
        for key in ("content_summary", "title"):
            try:
                value = m[key]
            except (IndexError, KeyError, TypeError):
                value = None
            if value:
                corpus.append(str(value))
    memory_grams = set()
    for part in corpus:
        memory_grams |= _trigrams(part)
    text_grams = _trigrams(text)
    if not text_grams or not memory_grams:
        return 0.0
    return round(len(text_grams & memory_grams) / len(text_grams), 3)


# ---------------------------------------------------------------- 自查
if __name__ == "__main__":
    print("=" * 56)
    print("attribution.py 自查")
    print("=" * 56)

    injected = ["MEM-8AE822143B24", "MEM-3F2A1C9D0B77"]
    cases = [
        ("模板生成，无引用", "这是一段关于家族记忆的回忆。", False, "unverifiable"),
        ("有引用且合法", "1998 年全家福[MEM-8AE822143B24]拍于北京。", False, "verified"),
        ("引用伪造编号", "1990 年去了上海[MEM-DEADBEEF1234]。", False, "suspicious"),
        ("混合合法与非法", "[MEM-8AE822143B24][MEM-DEADBEEF1234]", False, "suspicious"),
        ("严格模式无引用", "完全没有标注的一段话。", True, "missing"),
    ]
    ok = True
    for label, text, strict, want in cases:
        res = check_citations(text, injected, require_citation=strict)
        got = res["state"]
        good = got == want
        ok = ok and good
        print(f"  {'✓' if good else '✗'} {label}: state={got}（期望 {want}）"
              f" ok={res['ok']}")

    print(f"\n  提取: {extract_citations('[MEM-abc123][记忆:MEM-DEF456]')}")
    print(f"  去标签: {strip_citations('全家福[MEM-8AE822143B24]在 1998 年')!r}")
    row = {"title": "全家福", "content_summary": "1998 年春节在北京照相馆拍的全家福"}
    print(f"  覆盖率: {coverage_ratio('1998 年春节全家福在北京拍', [row])}")

    print("\n" + ("✓ 全部符合预期" if ok else "✗ 有用例不符合预期"))
    raise SystemExit(0 if ok else 1)
