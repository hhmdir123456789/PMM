"""PMM 硬编码能力层 —— 知识条目 / 意图模板 / 场景识别

参考 my_wbai（大明五笔）的 assist.rs 与 data/assist 语料：
  * 硬编码不是"降级方案"，而是能力本体：离线、可解释、可编辑、零延迟
  * 语料放在 data/assist/*.txt，一行一条，改文件重启即生效，不用改代码
  * 格式：
      !编号|标签,标签|正文                      知识条目（原样返回）
      ?触发词|正式句|客气句|简洁句              意图模板（三种语气）
      @分组|子项1,子项2|核心句                  分组展开
      # 开头 = 注释，空行忽略
  * 检索：字符 n-gram 与标签/触发词匹配打分，纯本地
  * 场景：硬编码关键词表，0.1ms 级判断（对应 my_wbai 的 Aho-Corasick 场景）

用法：
  from knowledge import search, scenes, list_entries
  hits = search("老照片怎么整理", limit=3)
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from embedding import _grams

__all__ = ["Entry", "load_entries", "search", "scenes", "list_entries",
           "get", "append_entry", "SCENE_KEYWORDS"]

from paths import app_path, bundle_path

_WRITABLE_ASSIST = app_path("data", "assist")
DEFAULT_DIR = (_WRITABLE_ASSIST if _WRITABLE_ASSIST.exists()
               else bundle_path("data", "assist"))

SCENE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "记忆整理": ("照片", "老照片", "记忆", "整理", "扫描", "归档", "相册"),
    "身后事务": ("遗嘱", "预嘱", "继承", "遗产", "葬礼", "授权", "伦理"),
    "数据迁移": ("迁移", "载体", "副本", "备份", "搬家", "云", "恢复"),
    "隐私安全": ("隐私", "密码", "身份证", "泄露", "权限", "加密"),
    "家庭沟通": ("家人", "父亲", "母亲", "孩子", "沟通", "关系", "矛盾"),
}


@dataclass
class Entry:
    uid: str
    kind: str                     # knowledge / intent / group
    title: str
    tags: list[str] = field(default_factory=list)
    text: str = ""
    tones: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"uid": self.uid, "kind": self.kind, "title": self.title,
                "tags": list(self.tags), "text": self.text,
                "tones": list(self.tones)}


def _assist_dir() -> Path:
    env = os.environ.get("PMM_ASSIST_DIR")
    return Path(env) if env else DEFAULT_DIR


def _split_tags(raw: str) -> list[str]:
    return [t.strip() for t in raw.replace("，", ",").split(",") if t.strip()]


def _parse_line(line: str) -> Entry | None:
    s = line.strip()
    if not s or s.startswith("#"):
        return None
    if s.startswith("!"):
        parts = s[1:].split("|")
        if len(parts) < 3:
            return None
        uid, tags, text = parts[0].strip(), _split_tags(parts[1]), "|".join(parts[2:]).strip()
        return Entry(uid=uid, kind="knowledge", title=text.split("：")[0][:30],
                     tags=tags, text=text)
    if s.startswith("?"):
        parts = s[1:].split("|")
        if len(parts) < 2:
            return None
        trigger = parts[0].strip()
        tones = [p.strip() for p in parts[1:] if p.strip()]
        return Entry(uid=f"intent-{trigger}", kind="intent", title=trigger,
                     tags=[trigger], text=tones[0] if tones else "",
                     tones=tones)
    if s.startswith("@"):
        parts = s[1:].split("|")
        if len(parts) < 2:
            return None
        group = parts[0].strip()
        items = _split_tags(parts[1])
        core = "|".join(parts[2:]).strip()
        return Entry(uid=f"group-{group}", kind="group", title=group,
                     tags=items, text=core)
    return None


def load_entries(directory: Path | None = None) -> list[Entry]:
    """加载语料目录下的全部 .txt（按文件名排序，保证结果稳定）。"""
    root = Path(directory) if directory else _assist_dir()
    entries: list[Entry] = []
    if not root.exists():
        return entries
    for path in sorted(root.glob("*.txt")):
        try:
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                entry = _parse_line(line)
                if entry:
                    entries.append(entry)
        except OSError:
            continue
    return entries


def list_entries(kind: str | None = None) -> list[dict]:
    entries = load_entries()
    if kind:
        entries = [e for e in entries if e.kind == kind]
    return [e.as_dict() for e in entries]


def get(uid: str) -> dict | None:
    for e in load_entries():
        if e.uid == uid:
            return e.as_dict()
    return None


def append_entry(uid: str, tags: list[str], text: str,
                 directory: Path | None = None,
                 filename: str = "99_grown.txt") -> dict:
    """自我成长：把一条稳定规则写进语料（默认 99_grown.txt），重启即生效。

    * uid 必须唯一（全库去重，防止重复沉淀）
    * text 不能为空；tags 至少一个
    * filename 可指定（能力包安装时写 addon_<package_id>.txt）
    """
    uid = (uid or "").strip()
    text = (text or "").strip()
    tags = [t.strip() for t in (tags or []) if t and t.strip()]
    if not uid or not text or not tags:
        raise ValueError("uid / text / tags 都不能为空")
    if get(uid):
        raise ValueError(f"知识条目已存在: {uid}")
    if any("\n" in x for x in (uid, text, *tags)):
        raise ValueError("条目不能包含换行")

    root = Path(directory) if directory else _assist_dir()
    root.mkdir(parents=True, exist_ok=True)
    path = root / filename
    if not path.exists():
        path.write_text("# PMM 自我成长沉淀（由 agent 写入，可手工编辑）\n",
                        encoding="utf-8")
    line = f"!{uid}|{','.join(tags)}|{text}\n"
    with path.open("a", encoding="utf-8") as f:
        f.write(line)
    return {"uid": uid, "tags": tags, "text": text, "kind": "knowledge",
            "path": str(path)}


def scenes(text: str) -> list[dict]:
    """硬编码关键词打分，返回命中的场景（按命中数降序）。"""
    hits = []
    for scene, words in SCENE_KEYWORDS.items():
        matched = [w for w in words if w in (text or "")]
        if matched:
            hits.append({"scene": scene, "score": len(matched),
                         "matched": matched})
    hits.sort(key=lambda x: -x["score"])
    return hits


def _score(query: str, entry: Entry) -> float:
    q = (query or "").strip()
    if not q:
        return 0.0
    grams = set(_grams(q))
    body = f"{entry.title} {entry.text} {' '.join(entry.tags)}"
    hit = sum(1 for g in grams if g in body)
    # 触发词/标签直接命中加分
    bonus = sum(2.0 for t in entry.tags if t and t in q)
    return hit + bonus


def search(query: str, limit: int = 5, tag: str | None = None) -> list[dict]:
    """检索知识/模板，返回带 score 的条目（按分降序）。"""
    entries = load_entries()
    if tag:
        entries = [e for e in entries if tag in e.tags]
    scored = [(round(_score(query, e), 2), e) for e in entries]
    scored = [(s, e) for s, e in scored if s > 0]
    scored.sort(key=lambda x: (-x[0], x[1].uid))
    out = []
    for score, e in scored[:max(1, min(int(limit), 50))]:
        item = e.as_dict()
        item["score"] = score
        out.append(item)
    return out


# ============================================================
# 自查
# ============================================================

if __name__ == "__main__":
    import sys
    import tempfile

    failures, checks = [], []

    def expect(label, actual, want):
        checks.append(label)
        ok = actual == want
        if not ok:
            failures.append(label)
        print(f"  {'✓' if ok else '✗'} {label}: {actual}（期望 {want}）")

    print("=" * 60)
    print("knowledge.py 自查")
    print("=" * 60)

    work = Path(tempfile.mkdtemp(prefix="pmm_assist_"))
    (work / "01.txt").write_text(
        "# 注释行\n"
        "!k-photo|记忆整理,照片|老照片先按年份装箱，背面写人物和地点。\n"
        "!k-will|身后事务,遗嘱|遗嘱要写清财产清单与继承人，最好有见证人。\n"
        "@g-migrate|迁移,备份|迁移前先建副本并校验哈希。\n"
        "?怎么整理|可以这样整理：按时间排序。|您可以按时间排序试试。|按时间排。\n"
        "坏行没有前缀\n", encoding="utf-8")
    os.environ["PMM_ASSIST_DIR"] = str(work)

    print("\n① 解析")
    entries = load_entries()
    print(f"  条数={len(entries)}  kinds={[e.kind for e in entries]}")
    expect("条数", len(entries), 4)
    expect("知识条数", len([e for e in entries if e.kind == "knowledge"]), 2)
    expect("模板语气数", len([e for e in entries if e.kind == "intent"][0].tones), 3)

    print("\n② 检索")
    hits = search("老照片怎么整理")
    print(f"  命中: {[(h['uid'], h['score']) for h in hits]}")
    uids = [h["uid"] for h in hits[:3]]
    expect("命中照片知识", "k-photo" in uids, True)
    expect("模板排在句首", hits[0]["kind"] if hits else None, "intent")

    print("\n③ 标签过滤")
    hits = search("遗嘱", tag="身后事务")
    expect("标签过滤", hits[0]["uid"] if hits else None, "k-will")

    print("\n④ 场景识别")
    sc = scenes("我想把老照片扫描归档，顺便做备份")
    print(f"  场景: {sc}")
    expect("识别记忆整理", any(x["scene"] == "记忆整理" for x in sc), True)
    expect("识别数据迁移", any(x["scene"] == "数据迁移" for x in sc), True)

    print("\n⑤ 自我成长沉淀")
    grown = append_entry("k-grown", ["测试"], "成长沉淀：先记事实，再谈观点。")
    expect("写入 99_grown", Path(grown["path"]).name, "99_grown.txt")
    hits = search("成长沉淀")
    expect("可检索", hits[0]["uid"] if hits else None, "k-grown")
    try:
        append_entry("k-grown", ["测试"], "重复")
        expect("重复被拒", False, True)
    except ValueError:
        expect("重复被拒", True, True)

    print("\n⑥ 目录缺失不崩")
    os.environ["PMM_ASSIST_DIR"] = str(work / "nope")
    expect("空目录", load_entries(), [])
    os.environ.pop("PMM_ASSIST_DIR", None)

    import shutil
    shutil.rmtree(work, ignore_errors=True)

    print("\n" + "=" * 60)
    if failures:
        print(f"✗ {len(failures)} 项不一致: {'、'.join(failures)}")
        sys.exit(1)
    print(f"✓ knowledge.py 自查完成（{len(checks)} 项预期全一致）")
    print("=" * 60)
