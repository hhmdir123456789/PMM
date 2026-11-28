from pathlib import Path
import re

f = Path("ui_main.py")
text = f.read_text(encoding="utf-8")

# 匹配旧的函数
pattern = re.compile(r"    def _format_tool_result\(self, tool: str, data\) -> str:.*?(?=    def |    # )", re.DOTALL)

# 全新的函数：用 chr(10) 代替换行，绝对不会出现语法转义问题
new_func = """    def _format_tool_result(self, tool: str, data) -> str:
        # 只要数据里有 path 字段，强行去读文件！
        if isinstance(data, dict) and data.get("path"):
            path = Path(data["path"])
            if path.exists():
                try:
                    content = path.read_text(encoding="utf-8")
                    content = content.replace("[记忆体创造力模块生成]", "").replace("---", "").replace("[系统注：本内容由纯本地规则引擎生成，已自动应用风格配置]", "").strip()
                    return "【生成结果】" + chr(10) + content + chr(10) + chr(10) + "(任务已保存)"
                except Exception:
                    pass

        if tool == "session.recent" and isinstance(data, list):
            if not data:
                return "（无历史会话）"
            return chr(10).join(
                f"· {r.get('created_at', '')} [{r.get('mode')}] "
                f"{r.get('title')} —— {r.get('summary', '')[:50]}"
                for r in data[:5])

        return _brief(data)

"""

if pattern.search(text):
    text = pattern.sub(new_func, text)
    f.write_text(text, encoding="utf-8")
    print("✅ 语法彻底修复成功！代码已完美覆盖。")
else:
    print("❌ 未找到目标函数，请确认 ui_main.py 是否损坏。")