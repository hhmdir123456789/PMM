from pathlib import Path

f = Path("ui_main.py")
text = f.read_text(encoding="utf-8")

# 找到 _render_bio 或者处理结果的地方，修改展示逻辑
# 实际上为了不改动太多原有逻辑，我们直接在收到 creative.run 的结果时，去读取生成的文件内容
# 这可以通过修改 _chat_append 或 _render_bio 来实现。

# 这里我们简单一点：在智能体执行完毕后，把原始的 JSON 过滤掉，如果任务生成成功，直接读出 txt 文件的文字。
# 由于 _render_bio 比较长，我们做个简单的字符串替换，让它渲染得更好看。
