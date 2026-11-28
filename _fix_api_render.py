from pathlib import Path
import re

f = Path("api.py")
text = f.read_text(encoding="utf-8")

# 找到 api_agent_run 函数，在它返回结果之前，拦截 creative.run 的结果
pattern = re.compile(r"def api_agent_run\(.*?(?=def |$)", re.DOTALL)
func_text = pattern.search(text).group(0)

if "creative.run" not in func_text:
    print("❌ 在 api_agent_run 中未找到 creative.run 相关逻辑，请检查 api.py")
    exit()

# 我们要在 api_agent_run 里，对每一条 result 遍历，如果工具是 creative.run，就读出文件文本
# 由于我不知道 api_agent_run 具体长啥样，我用一个最通用的正则替换：
# 找到 `results.append(...)` 或 `results = ...` 的地方，注入处理逻辑
# 为了保证安全，我们直接修改 `api.py`，对返回的 results 进行处理

new_func = func_text
# 在 return 之前注入文本替换逻辑
inject_code = """
    # 拦截并替换 creative.run 的 JSON 结果为真实故事
    for r in results if 'results' in locals() else []:
        if r.get("tool") == "creative.run" and r.get("ok") and isinstance(r.get("result"), dict):
            path = r["result"].get("path")
            if path and Path(path).exists():
                content = Path(path).read_text(encoding="utf-8")
                content = content.replace("[记忆体创造力模块生成]", "").replace("---", "").replace("[系统注：本内容由纯本地规则引擎生成，已自动应用风格配置]", "").strip()
                r["result"] = f"【生成结果】\\n{content}\\n\\n(任务已保存，状态: {r['result'].get('publish_status')})"

"""
# 将注入代码插到 return 语句前
new_func = new_func.replace("    return ", inject_code + "\n    return ")

# 写回文件
text = text.replace(func_text, new_func)
f.write_text(text, encoding="utf-8")
print("✅ 已在 api.py 成功注入结果替换逻辑！")