# llm_client.py
import os

# openai 是可选依赖：只有在 PMM_USE_LLM=true 时才需要。
# 顶层不 import，避免没装 openai 的环境（例如打包版）启动即崩。

# 开关：设为 "true" 代表开启大模型模式
USE_LLM = os.environ.get("PMM_USE_LLM", "false").lower() == "true"

# ==========================================
# 本地 Ollama 配置
# ==========================================
API_KEY = "ollama"
BASE_URL = "http://localhost:11434/v1"
# 直接使用你刚才列表里已有的模型
MODEL_NAME = "qwen2.5:7b"

def generate_text(system_prompt: str, user_prompt: str) -> str:
    """统一生成入口。"""
    if not USE_LLM:
        return ""  # 离线模式下返回空，走硬编码兜底

    try:
        from openai import OpenAI
        client = OpenAI(base_url=BASE_URL, api_key=API_KEY)
        response = client.chat.completions.create(
            model=MODEL_NAME,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            temperature=0.7,
            max_tokens=800
        )
        return response.choices[0].message.content
    except Exception as e:
        print(f"[LLM] 调用本地大模型失败: {e}")
        return ""  # 失败自动降级到离线模板