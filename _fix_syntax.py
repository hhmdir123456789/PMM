import re
from pathlib import Path

f = Path("ui_main.py")
text = f.read_text(encoding="utf-8")

# 匹配整个损坏的 _format_tool_result 函数
pattern = re.compile(r"    def _format_tool_result\(self, tool: str, data\) -> str:.*?(?=    def |    # )", re.DOTALL)

# 这次直接用 Python 编写纯净的代码，彻底避开转义符干扰
new_func = (
'    def _format_tool_result(self, tool: str, data) -> str:\n'
'        if tool == "session.recent" and isinstance(data, list):\n'
'            if not data:\n'
'                return "（无历史会话）"\n'
'            return chr(10).join(\n'
'                f"· {r.get(\'created_at\', \'\')} [{r.get(\'mode\')}] "\n'
'                f"{r.get(\'title\')} —— {r.get(\'summary\', \'\')[:50]}"\n'
'                for r in data[:5])\n'
'        \n'
'        if tool == "creative.run" and isinstance(data, dict):\n'
'            path = data.get("path")\n'
'            if path and Path(path).exists():\n'
'                content = Path(path).read_text(encoding="utf-8")\n'
'                content = content.replace("[记忆体创造力模块生成]", "")\n'
'                if "---" in content:\n'
'                    content = content.split("---")[0]\n'
'                return f"【生成结果】{chr(10)}{content.strip()}{chr(10)}{chr(10)}(任务已保存，状态: {data.get(\'publish_status\')})"\n'
'            else:\n'
'                return f"生成成功，但找不到文件。{chr(10)}任务ID: {data.get(\'task_uid\')}"\n'
'\n'
'        if tool == "value_kernel.show" and isinstance(data, dict):\n'
'            c_count = len(data.get("constraints", []))\n'
'            return f"已加载价值内核（{data.get(\'kernel_uid\', \'\')}），包含 {c_count} 条底线约束"\n'
'\n'
'        return _brief(data)\n\n'
)

if pattern.search(text):
    text = pattern.sub(new_func, text)
    f.write_text(text, encoding="utf-8")
    print("✅ 语法修复完成！代码极其干净。")
else:
    print("❌ 未找到目标函数，请确认 ui_main.py 是否被严重破坏。")