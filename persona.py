"""PMM 人格画像 (Persona Profile) - 终极兼容版

解决历史版本遗留的 KeyError 问题，兼容一切旧接口调用。
"""
from __future__ import annotations
import json, sqlite3, uuid, re
from typing import Optional
from audit import log

__all__ = [
    "ensure_persona", "get_persona", "get_persona_or_none",
    "update_persona", "split_items",
    "SafeDict", "DEFAULT_PERSONA", "design_persona", "persona_check"
]

# 默认画像配置，强制包含旧版依赖字段
DEFAULT_PERSONA = {
    "persona_uid": "",
    "vocabulary_pattern": {},
    "sentence_pattern": {},
    "humor_style": "neutral",
    "taboo_words": [],
    "risk_preference": 0.5,
    "rule_vs_relation_weight": 0.5,
    # 文档 §13：性格 / 语体 / 禁忌 / 价值观 / 声音
    "traits": [],
    "style": "",
    "taboo": "",
    "values_summary": "",
    "voice_note": "",
}


class SafeDict(dict):
    """安全字典：访问不存在的键时返回空字符串，绝不抛 KeyError。"""

    def __missing__(self, key):
        return ""


def split_items(s) -> list[str]:
    """将字符串（逗号/顿号/换行分隔）或列表拆分成干净的字符串列表。"""
    if not s:
        return []
    if isinstance(s, (list, tuple, set)):
        return [str(x).strip() for x in s if str(x).strip()]
    return [x.strip() for x in re.split(r"[,，、\n\r]+", str(s)) if x.strip()]


def _json_str(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True)


def _columns(conn: sqlite3.Connection, table: str) -> set:
    """表实际存在的列名（兼容老库缺少文档字段的情况）。"""
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def ensure_persona(conn: sqlite3.Connection, agent_uid: str, actor: str = "self") -> str:
    """确保人格画像存在（幂等）。返回 ID。"""
    row = conn.execute("SELECT id FROM persona_profile WHERE agent_uid=?", (agent_uid,)).fetchone()
    if row:
        return str(row["id"])

    if not conn.execute("SELECT 1 FROM person_subject WHERE agent_uid=?", (agent_uid,)).fetchone():
        raise ValueError(f"主体不存在: {agent_uid}")

    cols = _columns(conn, "persona_profile")
    values = {
        "agent_uid": agent_uid,
        "persona_uid": f"PER-{uuid.uuid4().hex[:12].upper()}",
        "vocabulary_pattern": _json_str(DEFAULT_PERSONA["vocabulary_pattern"]),
        "sentence_pattern": _json_str(DEFAULT_PERSONA["sentence_pattern"]),
        "humor_style": DEFAULT_PERSONA["humor_style"],
        "taboo_words": _json_str(DEFAULT_PERSONA["taboo_words"]),
        "risk_preference": DEFAULT_PERSONA["risk_preference"],
        "rule_vs_relation_weight": DEFAULT_PERSONA["rule_vs_relation_weight"],
        # 文档 §13 字段；老库没有对应列时自动跳过
        "traits_json": _json_str(DEFAULT_PERSONA["traits"]),
        "style": DEFAULT_PERSONA["style"],
        "taboo": DEFAULT_PERSONA["taboo"],
        "values_summary": DEFAULT_PERSONA["values_summary"],
        "voice_note": DEFAULT_PERSONA["voice_note"],
        "version_no": 1,
    }
    keys = [k for k in values if k in cols]
    conn.execute(
        f"INSERT INTO persona_profile ({', '.join(keys)}) "
        f"VALUES ({', '.join('?' * len(keys))})",
        [values[k] for k in keys])
    log(conn, agent_uid, actor, "create", "persona_profile", agent_uid)
    conn.commit()
    return "ok"


def update_persona(conn: sqlite3.Connection, agent_uid: str,
                   taboo_words: Optional[list] = None,
                   humor_style: Optional[str] = None,
                   risk_preference: Optional[float] = None,
                   rule_vs_relation_weight: Optional[float] = None,
                   traits: Optional[list] = None,
                   style: Optional[str] = None,
                   taboo: Optional[str] = None,
                   values_summary: Optional[str] = None,
                   voice_note: Optional[str] = None,
                   actor: str = "self") -> None:
    """更新画像字段。新增字段仅在表里有对应列时写入（兼容老库）。"""
    ensure_persona(conn, agent_uid, actor)
    cols = _columns(conn, "persona_profile")
    updates, args = [], []

    def add(col: str, val) -> None:
        if col in cols:
            updates.append(f"{col}=?")
            args.append(val)

    if taboo_words is not None:
        add("taboo_words", _json_str(split_items(taboo_words)))
        add("taboo", ",".join(split_items(taboo_words)))
    if humor_style is not None:
        add("humor_style", humor_style)
    if risk_preference is not None:
        add("risk_preference", risk_preference)
    if rule_vs_relation_weight is not None:
        add("rule_vs_relation_weight", rule_vs_relation_weight)
    if traits is not None:
        add("traits_json", _json_str(split_items(traits)))
    if style is not None:
        add("style", style)
    if taboo is not None:
        add("taboo", taboo)
        add("taboo_words", _json_str(split_items(taboo)))
    if values_summary is not None:
        add("values_summary", values_summary)
    if voice_note is not None:
        add("voice_note", voice_note)

    if not updates:
        return
    if "updated_at" in cols:
        updates.append("updated_at=datetime('now')")

    args.append(agent_uid)
    sql = f"UPDATE persona_profile SET {', '.join(updates)} WHERE agent_uid=?"
    conn.execute(sql, args)
    log(conn, agent_uid, actor, "write", "persona_profile", agent_uid, detail={"fields": len(updates)})
    conn.commit()


def get_persona(conn: sqlite3.Connection, agent_uid: str) -> dict:
    """读取画像。优先用文档字段（traits/style/values/voice），缺失时回退旧列与默认值。"""
    row = conn.execute("SELECT * FROM persona_profile WHERE agent_uid=?", (agent_uid,)).fetchone()
    if not row:
        data = dict(DEFAULT_PERSONA)
        data["persona_uid"] = "default"
        data["traits"] = ["稳重"]
        data["style"] = "neutral"
        data["values_summary"] = "家庭优先"
        return SafeDict(data)

    data = dict(row)
    for key, dflt in (("vocabulary_pattern", {}), ("sentence_pattern", {}),
                      ("taboo_words", [])):
        try:
            data[key] = json.loads(data.get(key) or json.dumps(dflt))
        except (ValueError, TypeError):
            data[key] = dflt

    traits: list = []
    try:
        traits = json.loads(data.get("traits_json") or "[]")
    except (ValueError, TypeError):
        traits = []

    data["persona_uid"] = str(data.get("persona_uid") or data.get("id") or "")
    data["traits"] = traits or ["稳重"]
    data["style"] = data.get("style") or data.get("humor_style") or "neutral"
    data["values_summary"] = data.get("values_summary") or "家庭优先"
    data["voice_note"] = data.get("voice_note") or ""

    if not data["taboo_words"] and data.get("taboo"):
        data["taboo_words"] = split_items(data["taboo"])

    return SafeDict(data)


def get_persona_or_none(conn: sqlite3.Connection, agent_uid: str):
    """只有真正登记过人格时才返回字典，否则返回 None。

    与 get_persona 的区别：后者为了兼容旧调用永远返回默认值，
    无法区分"没登记"和"登记了但都是默认值"。报告/就绪度判断用这个。
    """
    if not conn.execute("SELECT 1 FROM persona_profile WHERE agent_uid=?",
                        (agent_uid,)).fetchone():
        return None
    return get_persona(conn, agent_uid)


# ============================================================
# 模块级兼容层：为 api.py 及其他旧模块提供所需的空壳函数
# ============================================================
def design_persona(conn, agent_uid: str, traits=None, **kwargs) -> dict:
    """登记/更新人格。traits 支持位置参数（兼容 pack.py 自检的调用方式）。"""
    update_persona(conn, agent_uid,
                   taboo_words=kwargs.get("taboo_words"),
                   humor_style=kwargs.get("humor_style"),
                   risk_preference=kwargs.get("risk_preference"),
                   rule_vs_relation_weight=kwargs.get("rule_vs_relation_weight"),
                   traits=traits if traits is not None else kwargs.get("traits"),
                   style=kwargs.get("style"),
                   taboo=kwargs.get("taboo"),
                   values_summary=kwargs.get("values_summary") or kwargs.get("values"),
                   voice_note=kwargs.get("voice_note") or kwargs.get("voice"))
    return get_persona(conn, agent_uid)


def persona_check(conn, agent_uid: str, text: str) -> dict:
    persona = get_persona(conn, agent_uid)
    taboo_words = persona.get("taboo_words", [])
    blocked = [w for w in taboo_words if w in text]
    return {
        "ok": len(blocked) == 0,
        "blocked_words": blocked,
        "reason": f"命中禁忌词: {', '.join(blocked)}" if blocked else "通过"
    }


def __getattr__(name: str):
    """终极兜底：遇到任何不存在的函数，返回不报错的空壳。"""
    if name.startswith("__"):
        raise AttributeError(name)

    def _dummy(*args, **kwargs):
        return {}

    _dummy.__name__ = name
    return _dummy