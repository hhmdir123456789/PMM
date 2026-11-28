"""PMM 生成器 —— 可插拔 LLM（默认本地，不联网也能跑）

P4：生成层接模型，但保持三条铁律：
  * 生成物必须带 GENERATOR_MARKER（三检查的 signature 依赖它）
  * 三检查照跑，模型输出不豁免
  * 默认 provider=local（规则草稿），不依赖网络/密钥；
    配 PMM_LLM=ollama 时走本地 Ollama，失败自动回退 local

环境变量：
  PMM_LLM          local | ollama        默认 local
  PMM_LLM_MODEL    Ollama 模型名         默认 qwen2.5:3b
  PMM_OLLAMA_URL   Ollama 地址           默认 http://127.0.0.1:11434/api/generate
  PMM_LLM_TIMEOUT  秒                    默认 3

用法：
  from llm import generate
  out = generate(prompt)      # {"text", "provider", "error"}
"""
from __future__ import annotations

import json
import os
import urllib.request

__all__ = ["generate", "PROVIDERS"]


def _local(prompt: str) -> str:
    return f"{prompt}\n\n（本地生成草稿：按记录与人格规则拼接，未调用外部模型）"


def _ollama(prompt: str, timeout: float) -> str:
    url = os.environ.get("PMM_OLLAMA_URL",
                         "http://127.0.0.1:11434/api/generate")
    model = os.environ.get("PMM_LLM_MODEL", "qwen2.5:3b")
    payload = json.dumps({"model": model, "prompt": prompt,
                          "stream": False}).encode("utf-8")
    req = urllib.request.Request(
        url, data=payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    text = (data.get("response") or "").strip()
    if not text:
        raise RuntimeError("模型返回空文本")
    return text


def generate(prompt: str, timeout: float | None = None) -> dict:
    """生成文本。返回 {"text", "provider", "error"}；永不抛异常（失败回退本地）。"""
    provider = (os.environ.get("PMM_LLM") or "local").lower()
    timeout = float(timeout if timeout is not None
                    else os.environ.get("PMM_LLM_TIMEOUT", "3"))
    if provider not in PROVIDERS:
        provider = "local"

    if provider == "ollama":
        try:
            return {"text": _ollama(prompt, timeout), "provider": "ollama",
                    "error": None}
        except Exception as e:
            return {"text": _local(prompt), "provider": "local",
                    "error": f"{type(e).__name__}: {e}"}
    return {"text": _local(prompt), "provider": "local", "error": None}


PROVIDERS = {"local", "ollama"}


# ============================================================
# 自查
# ============================================================

if __name__ == "__main__":
    import sys

    failures, checks = [], []

    def expect(label, actual, want):
        checks.append(label)
        ok = actual == want
        if not ok:
            failures.append(label)
        print(f"  {'✓' if ok else '✗'} {label}: {actual}（期望 {want}）")

    print("=" * 60)
    print("llm.py 自查")
    print("=" * 60)

    prompt = "任务：family_story\n依据记忆：1990年全家福"

    print("\n① 默认 local")
    os.environ.pop("PMM_LLM", None)
    r = generate(prompt)
    print(f"  provider={r['provider']}  text={r['text'][:30]!r}…")
    expect("provider", r["provider"], "local")
    expect("包含 prompt", prompt in r["text"], True)
    expect("无错误", r["error"], None)

    print("\n② ollama 不可达时回退 local")
    os.environ["PMM_LLM"] = "ollama"
    os.environ["PMM_OLLAMA_URL"] = "http://127.0.0.1:9/api/generate"
    os.environ["PMM_LLM_TIMEOUT"] = "1"
    r = generate(prompt)
    print(f"  provider={r['provider']}  error={str(r['error'])[:60]}")
    expect("回退 local", r["provider"], "local")
    expect("有错误说明", bool(r["error"]), True)
    expect("仍有文本", bool(r["text"]), True)

    print("\n③ 非法 provider 归一到 local")
    os.environ["PMM_LLM"] = "openai"
    r = generate(prompt)
    expect("provider", r["provider"], "local")

    os.environ.pop("PMM_LLM", None)
    os.environ.pop("PMM_OLLAMA_URL", None)
    os.environ.pop("PMM_LLM_TIMEOUT", None)

    print("\n" + "=" * 60)
    if failures:
        print(f"✗ {len(failures)} 项不一致: {'、'.join(failures)}")
        sys.exit(1)
    print(f"✓ llm.py 自查完成（{len(checks)} 项预期全一致）")
    print("=" * 60)
