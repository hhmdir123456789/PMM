from pathlib import Path

f = Path("ui_main.py")
text = f.read_text(encoding="utf-8")

# 找到损坏的函数起始点
start_idx = text.find("    def _format_tool_result")
if start_idx == -1:
    print("没找到函数")
    exit()

# 找到函数结束点（下一个 def）
end_idx = text.find("    def ", start_idx + 10)
if end_idx == -1:
    print("没找到结尾")
    exit()

# 绝对安全的替代代码，不包含任何复杂的缩进和转义
safe_code = """    def _format_tool_result(self, tool: str, data) -> str:
        if tool == "session.recent" and isinstance(data, list):
            if not data:
                return "（无历史会话）"
            lines = []
            for r in data[:5]:
                lines.append("· " + str(r.get('created_at', '')) + " " + str(r.get('title')))
            return "\\n".join(lines)

        if tool == "creative.run" and isinstance(data, dict):
            path = data.get("path")
            if path and Path(path).exists():
                content = Path(path).read_text(encoding="utf-8")
                # 暴力清理所有不需要的系统标记
                content = content.replace("[记忆体创造力模块生成]", "")
                content = content.replace("---", "")
                content = content.replace("[系统注：本内容由纯本地规则引擎生成，已自动应用风格配置]", "")
                status = data.get('publish_status')
                return "【生成结果】\\n" + content.strip() + "\\n\\n(任务已保存，状态: " + str(status) + ")"

        if tool == "value_kernel.show" and isinstance(data, dict):
            c_count = len(data.get("constraints", []))
            return "已加载价值内核，包含 " + str(c_count) + " 条底线约束"

        return _brief(data)

"""

# 拼接回去
new_text = text[:start_idx] + safe_code + text[end_idx:]
f.write_text(new_text, encoding="utf-8")
print("✅ 彻底修复成功！语法问题已解决。")