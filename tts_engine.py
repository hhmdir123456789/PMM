# tts_engine.py — 本地语音合成
# 设计：ChatTTS / torch 一律懒加载。UI 启动只 import 本模块，不会触发
# 模型下载与加载；只有真正要“出声”时才承担这个代价。
import os  # noqa: F401  (保持与原模块的导入面一致)

_chat = None


def _get_chat():
    """首次调用才加载 ChatTTS。模型缺失时会抛 ImportError，由调用方兜底。"""
    global _chat
    if _chat is None:
        import ChatTTS
        chat = ChatTTS.Chat()
        chat.load(compile=False)
        _chat = chat
    return _chat


def generate_voice(text: str, output_path: str, seed: int = 42):
    """根据文本生成语音文件，seed 决定固定音色。"""
    import ChatTTS
    import torch
    import soundfile as sf

    chat = _get_chat()
    torch.manual_seed(seed)
    rand_spk = chat.sample_random_speaker()
    params_infer_code = ChatTTS.Chat.InferCodeParams(
        spk_emb=rand_spk,
        temperature=0.3,
        top_P=0.7,
        top_K=20,
    )
    wavs = chat.infer([text], params_infer_code=params_infer_code)
    sf.write(output_path, wavs[0], 24000)
    return output_path
