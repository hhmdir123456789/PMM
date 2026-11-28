"""PMM 世界网索引层 —— 家庭节点 → 索引摘要 → 多维检索

核心原则：
  * 世界网只存「索引摘要」，原始隐私永远留在家庭节点
  * 一张卡 = 一个主体（agent_uid UNIQUE）
  * 卡分三级可见性：public / restricted / hidden
  * 检索支持：城市 / 国家 / 年代 / 关系类别 / 授权状态 / 标签
  * 排序支持：相关性 / 更新时间 / 等级（L0-L6）
  * 查询走网关，全程审计留痕，最小披露
  * 撤销即下线，revocation_record 记录全链路

核心 API：
  publish_card(conn, agent_uid)        建卡 / 刷新
  update_card(conn, agent_uid)         刷新已有卡
  revoke_card(conn, agent_uid, reason) 撤销下线
  fetch_card(conn, card_uid, requester_id)   按权限返回卡片摘要
  search(conn, filters, requester_id)        多维检索
  request_access(conn, card_uid, requester_id, purpose)  发起访问申请
  list_requests(conn, agent_uid)       某主体收到的申请

用法：
  from world_index import publish_card, search

  cu = publish_card(conn, "PMM-XXX")
  results = search(conn, {"country": "CN", "era": "1990s"}, requester_id="PMM-YYY")
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Optional

from audit import log

__all__ = [
    "publish_card", "update_card", "revoke_card",
    "fetch_card", "search", "request_access", "list_requests",
    "get_card", "VALID_VISIBILITY", "VALID_STATUS", "VALID_QUERY",
]


# ============================================================
# 常量
# ============================================================

VALID_VISIBILITY = {"public", "restricted", "hidden"}
VALID_STATUS = {"public", "restricted", "sealed"}   # 与 world_index_card.authorization_status 对齐
VALID_QUERY = {"search", "fetch", "request"}

# 标签类型（写入 world_index_tag）
TAG_TYPES = {"city", "country", "era", "occupation", "language", "relation"}


# ============================================================
# 内部工具
# ============================================================

def _new_uid(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12].upper()}"


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _json_str(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True)


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


def _derive_era(birth_date: Optional[str]) -> Optional[str]:
    """从出生年份推导年代标签：1990 → '1990s'。"""
    if not birth_date:
        return None
    for part in str(birth_date).split("-"):
        if len(part) == 4 and part.isdigit():
            decade = (int(part) // 10) * 10
            return f"{decade}s"
    return None


def _derive_country(family_node_id: Optional[int]) -> Optional[str]:
    """从家庭节点的 region_code 取国家代码前缀（CN-4403 → CN）。"""
    if not family_node_id:
        return None
    row = conn.execute(
        "SELECT region_code FROM family_node WHERE id=?", (family_node_id,)
    ) if False else None
    return None


def _family_region(conn: sqlite3.Connection,
                   family_node_id: Optional[int]) -> tuple[Optional[str], Optional[str]]:
    """返回 (country, city)，从 family_node.region_code 解析。"""
    if not family_node_id:
        return None, None
    row = conn.execute(
        "SELECT region_code FROM family_node WHERE id=?", (family_node_id,)
    ).fetchone()
    if not row or not row["region_code"]:
        return None, None
    parts = str(row["region_code"]).split("-")
    country = parts[0] if parts else None
    city = parts[1] if len(parts) > 1 else None
    return country, city


def _ability_summary(conn: sqlite3.Connection, agent_uid: str) -> dict:
    """从 ability_score 汇总最新版本的能力卡摘要。"""
    if not _table_exists(conn, "ability_score"):
        return {}
    rows = conn.execute(
        """SELECT score_scope, dimension_json, total_score, effective_score,
                  version_no, tested_at
           FROM ability_score
           WHERE agent_uid=?
           ORDER BY id DESC""",
        (agent_uid,),
    ).fetchall()
    # 每个 scope 取最新一条
    latest: dict = {}
    for r in rows:
        scope = r["score_scope"]
        if scope not in latest:
            try:
                dim = json.loads(r["dimension_json"] or "{}")
            except Exception:
                dim = {}
            latest[scope] = {
                "total": round(float(r["total_score"] or 0), 2),
                "effective": round(float(r["effective_score"] or 0), 2),
                "version": r["version_no"],
                "dimensions": dim,
            }
    return latest


def _contribution_summary(conn: sqlite3.Connection, agent_uid: str) -> dict:
    """从 level_status 取贡献汇总。"""
    row = conn.execute(
        """SELECT contribution_total_family, contribution_total_social,
                  contribution_total_world, run_level, eternal_status
           FROM level_status WHERE agent_uid=?""",
        (agent_uid,),
    ).fetchone()
    if not row:
        return {}
    total = (row["contribution_total_family"] or 0) \
          + (row["contribution_total_social"] or 0) \
          + (row["contribution_total_world"] or 0)
    return {
        "family": round(row["contribution_total_family"] or 0, 2),
        "social": round(row["contribution_total_social"] or 0, 2),
        "world": round(row["contribution_total_world"] or 0, 2),
        "total": round(total, 2),
        "run_level": row["run_level"],
        "eternal_status": row["eternal_status"],
    }


def _relation_category(conn: sqlite3.Connection, agent_uid: str) -> Optional[str]:
    """从 person_relation 里提取关系类别（直接血缘优先级最高）。"""
    row = conn.execute(
        """SELECT relation_type FROM person_relation
           WHERE agent_uid=?
           ORDER BY CASE relation_type
                      WHEN 'father' THEN 1 WHEN 'mother' THEN 1
                      WHEN 'son' THEN 2 WHEN 'daughter' THEN 2
                      WHEN 'spouse' THEN 3 ELSE 9 END ASC,
                    id ASC LIMIT 1""",
        (agent_uid,),
    ).fetchone()
    return row["relation_type"] if row else None


def _write_tags(conn: sqlite3.Connection, card_uid: str, tags: dict) -> None:
    """覆写某张卡的全部标签。"""
    conn.execute(
        "DELETE FROM world_index_tag WHERE card_uid=?", (card_uid,)
    )
    for key, value in tags.items():
        if value is None or value == "":
            continue
        if key not in TAG_TYPES:
            continue
        conn.execute(
            """INSERT INTO world_index_tag
               (card_uid, tag_key, tag_value, searchable)
               VALUES (?,?,?,?)""",
            (card_uid, key, str(value), 1),
        )


# ============================================================
# 建卡 / 刷新
# ============================================================

def publish_card(conn: sqlite3.Connection, agent_uid: str,
                 actor: str = "self",
                 authorization_status: str = "restricted") -> str:
    """为某主体建一张世界网索引卡，或刷新已有卡。

    返回 card_uid。
    """
    if authorization_status not in VALID_STATUS:
        raise ValueError(f"非法 authorization_status: {authorization_status}")

    person = conn.execute(
        """SELECT agent_uid, display_name, family_node_id, birth_date, id_status
           FROM person_subject WHERE agent_uid=?""",
        (agent_uid,),
    ).fetchone()
    if not person:
        raise ValueError(f"主体不存在: {agent_uid}")

    country, city = _family_region(conn, person["family_node_id"])
    era = _derive_era(person["birth_date"])
    relation_category = _relation_category(conn, agent_uid)
    ability = _ability_summary(conn, agent_uid)
    contribution = _contribution_summary(conn, agent_uid)

    existing = conn.execute(
        "SELECT card_uid FROM world_index_card WHERE agent_uid=?",
        (agent_uid,),
    ).fetchone()

    if existing:
        card_uid = existing["card_uid"]
        conn.execute(
            """UPDATE world_index_card
               SET public_name=?, family_node_id=?, city_code=?, country_code=?,
                   era=?, relation_category=?, ability_summary_json=?,
                   contribution_range=?, authorization_status=?, updated_at=?
               WHERE card_uid=?""",
            (
                person["display_name"], person["family_node_id"],
                city, country, era, relation_category,
                _json_str(ability),
                _json_str(contribution),
                authorization_status, _now_iso(), card_uid,
            ),
        )
        op = "update"
    else:
        card_uid = _new_uid("CARD")
        conn.execute(
            """INSERT INTO world_index_card
               (card_uid, agent_uid, public_name, family_node_id,
                city_code, country_code, era, relation_category,
                ability_summary_json, contribution_range,
                authorization_status, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                card_uid, agent_uid, person["display_name"],
                person["family_node_id"], city, country, era,
                relation_category, _json_str(ability),
                _json_str(contribution), authorization_status, _now_iso(),
            ),
        )
        op = "publish"

    _write_tags(conn, card_uid, {
        "city": city, "country": country, "era": era,
        "relation": relation_category,
    })

    log(conn, agent_uid, actor, "create", "world_index_card", card_uid,
        detail={"op": op, "authorization_status": authorization_status})
    conn.commit()
    return card_uid


def update_card(conn: sqlite3.Connection, agent_uid: str,
                actor: str = "self") -> str:
    """刷新已有卡（必须已发布）。返回 card_uid。"""
    row = conn.execute(
        "SELECT card_uid, authorization_status FROM world_index_card WHERE agent_uid=?",
        (agent_uid,),
    ).fetchone()
    if not row:
        raise ValueError(f"卡片不存在，请先 publish_card: {agent_uid}")
    return publish_card(conn, agent_uid, actor=actor,
                        authorization_status=row["authorization_status"])


def revoke_card(conn: sqlite3.Connection, agent_uid: str,
                actor: str = "self", reason: str = "") -> None:
    """撤销卡片：从 world_index_card 删、tags 删、revocation_record 留痕。"""
    row = conn.execute(
        "SELECT card_uid FROM world_index_card WHERE agent_uid=?",
        (agent_uid,),
    ).fetchone()
    if not row:
        raise ValueError(f"卡片不存在: {agent_uid}")
    card_uid = row["card_uid"]

    conn.execute("DELETE FROM world_index_tag WHERE card_uid=?", (card_uid,))
    conn.execute("DELETE FROM world_index_card WHERE card_uid=?", (card_uid,))

    if _table_exists(conn, "revocation_record"):
        conn.execute(
            """INSERT INTO revocation_record
               (revocation_uid, target_type, target_uid, revoked_by,
                reason, effective_at)
               VALUES (?,?,?,?,?,?)""",
            (_new_uid("REV"), "world_index_card", card_uid,
             actor, reason or "manual", _now_iso()),
        )

    log(conn, agent_uid, actor, "seal", "world_index_card", card_uid,
        detail={"op": "revoke", "reason": reason})
    conn.commit()


# ============================================================
# 检索
# ============================================================

def _build_search_sql(filters: dict) -> tuple[str, list]:
    """把 filters 拼成 SQL。所有过滤走 world_index_card 字段 + 标签子查询。

    支持的 filters：
      country / city / era / relation_category
      authorization_status
      min_run_level (L0-L6)
      min_contribution (float)
      tag_key + tag_value  （任意标签精确匹配）
      q                    （public_name LIKE 查询）
    """
    where = ["1=1"]
    args: list = []

    if "country" in filters:
        where.append("w.country_code = ?")
        args.append(filters["country"])
    if "city" in filters:
        where.append("w.city_code = ?")
        args.append(filters["city"])
    if "era" in filters:
        where.append("w.era = ?")
        args.append(filters["era"])
    if "relation_category" in filters:
        where.append("w.relation_category = ?")
        args.append(filters["relation_category"])
    if "authorization_status" in filters:
        st = filters["authorization_status"]
        if st not in VALID_STATUS:
            raise ValueError(f"非法 authorization_status: {st}")
        where.append("w.authorization_status = ?")
        args.append(st)
    if "min_run_level" in filters:
        lvl = filters["min_run_level"]
        allowed = {"L0", "L1", "L2", "L3", "L4", "L5", "L6"}
        if lvl not in allowed:
            raise ValueError(f"非法 min_run_level: {lvl}")
        # run_level 存储在 contribution_range JSON 里；用 LIKE 近似过滤
        where.append("w.contribution_range LIKE ?")
        args.append(f'%"run_level": "{lvl}"%')
    if "min_contribution" in filters:
        # 同样近似：从 JSON 里抓 "total": 数字 比较
        # 为避免复杂 SQL，这里交给 Python 后置过滤（在 search 内完成）
        pass
    if "tag_key" in filters and "tag_value" in filters:
        where.append(
            """EXISTS (
                SELECT 1 FROM world_index_tag t
                WHERE t.card_uid = w.card_uid
                  AND t.tag_key = ? AND t.tag_value = ? AND t.searchable = 1
            )"""
        )
        args.extend([filters["tag_key"], filters["tag_value"]])
    if "q" in filters:
        where.append("w.public_name LIKE ?")
        args.append(f"%{filters['q']}%")

    sql = f"SELECT w.* FROM world_index_card w WHERE {' AND '.join(where)}"
    return sql, args


def search(conn: sqlite3.Connection, filters: dict,
           requester_id: str = "world",
           sort: str = "updated",
           limit: int = 50) -> list:
    """多维检索。

    filters:
      country / city / era / relation_category
      authorization_status
      min_run_level (L0-L6)
      min_contribution (float)
      tag_key + tag_value
      q
    sort:
      updated    按 updated_at 降序（默认）
      level      按 run_level 降序（L6 → L0）
      contribution  按贡献总分降序
    """
    if sort not in ("updated", "level", "contribution"):
        raise ValueError(f"非法 sort: {sort}")
    limit = max(1, min(int(limit), 500))

    sql, args = _build_search_sql(filters)
    rows = conn.execute(sql, args).fetchall()

    # Python 后置过滤 / 排序（JSON 字段 SQLite 不擅长精确比较）
    enriched = []
    for r in rows:
        try:
            contribution = json.loads(r["contribution_range"] or "{}")
        except Exception:
            contribution = {}
        try:
            ability = json.loads(r["ability_summary_json"] or "{}")
        except Exception:
            ability = {}

        if "min_contribution" in filters:
            if float(contribution.get("total", 0)) < float(filters["min_contribution"]):
                continue

        enriched.append({
            "card_uid": r["card_uid"],
            "agent_uid": r["agent_uid"],
            "public_name": r["public_name"],
            "country": r["country_code"],
            "city": r["city_code"],
            "era": r["era"],
            "relation_category": r["relation_category"],
            "authorization_status": r["authorization_status"],
            "run_level": contribution.get("run_level"),
            "eternal_status": contribution.get("eternal_status"),
            "contribution_total": contribution.get("total", 0),
            "ability_summary": ability,
            "updated_at": r["updated_at"],
        })

    if sort == "updated":
        enriched.sort(key=lambda x: x["updated_at"] or "", reverse=True)
    elif sort == "level":
        order = {"L6": 6, "L5": 5, "L4": 4, "L3": 3, "L2": 2, "L1": 1, "L0": 0}
        enriched.sort(key=lambda x: order.get(x["run_level"], -1), reverse=True)
    elif sort == "contribution":
        enriched.sort(key=lambda x: x["contribution_total"], reverse=True)

    enriched = enriched[:limit]

    # 写检索审计（不写每个结果，只写一次）
    log(conn, None, requester_id, "read", "world_index_card", None,
        detail={
            "action": "search",
            "filters": filters,
            "sort": sort,
            "hits": len(enriched),
        })
    conn.commit()
    return enriched


def fetch_card(conn: sqlite3.Connection, card_uid: str,
               requester_id: str = "world") -> Optional[dict]:
    """按 card_uid 取单张卡。

    返回级别由 authorization_status 决定：
      public     → 全量摘要
      restricted → 仅公开字段（隐藏 ability_summary）
      sealed     → None（下线）

    requester_id == agent_uid 时永远全量。
    """
    row = conn.execute(
        "SELECT * FROM world_index_card WHERE card_uid=?", (card_uid,)
    ).fetchone()
    if not row:
        return None
    if row["authorization_status"] == "sealed":
        return None

    is_owner = (requester_id == row["agent_uid"])
    try:
        contribution = json.loads(row["contribution_range"] or "{}")
    except Exception:
        contribution = {}
    try:
        ability = json.loads(row["ability_summary_json"] or "{}")
    except Exception:
        ability = {}

    base = {
        "card_uid": row["card_uid"],
        "agent_uid": row["agent_uid"],
        "public_name": row["public_name"],
        "country": row["country_code"],
        "city": row["city_code"],
        "era": row["era"],
        "relation_category": row["relation_category"],
        "authorization_status": row["authorization_status"],
        "run_level": contribution.get("run_level"),
        "eternal_status": contribution.get("eternal_status"),
        "contribution_total": contribution.get("total", 0),
        "updated_at": row["updated_at"],
    }

    if is_owner or row["authorization_status"] == "public":
        base["ability_summary"] = ability
        base["contribution_detail"] = contribution

    log(conn, row["agent_uid"], requester_id, "read", "world_index_card", card_uid,
        detail={"action": "fetch", "is_owner": is_owner})
    conn.commit()
    return base


# ============================================================
# 访问申请（世界网 → 家庭节点）
# ============================================================

def request_access(conn: sqlite3.Connection, card_uid: str,
                   requester_id: str, purpose: str,
                   target_resource: str = "memory") -> str:
    """从世界网发起对家庭节点的访问申请。写 access_request 表。"""
    if not requester_id:
        raise ValueError("requester_id 不能为空")
    if not purpose:
        raise ValueError("purpose 不能为空")

    card = conn.execute(
        "SELECT agent_uid, authorization_status FROM world_index_card WHERE card_uid=?",
        (card_uid,),
    ).fetchone()
    if not card:
        raise ValueError(f"卡片不存在: {card_uid}")
    if card["authorization_status"] == "sealed":
        raise ValueError(f"卡片已下线: {card_uid}")

    request_uid = _new_uid("REQ")
    conn.execute(
        """INSERT INTO access_request
           (request_uid, agent_uid, requester_id, target_resource, purpose, status)
           VALUES (?,?,?,?,?,?)""",
        (request_uid, card["agent_uid"], requester_id,
         target_resource, purpose, "pending"),
    )
    log(conn, card["agent_uid"], requester_id, "create", "access_request",
        request_uid,
        detail={"card_uid": card_uid, "target_resource": target_resource})
    conn.commit()
    return request_uid


def list_requests(conn: sqlite3.Connection, agent_uid: str,
                  status: Optional[str] = None,
                  limit: int = 50) -> list:
    """某主体收到的访问申请。"""
    sql = "SELECT * FROM access_request WHERE agent_uid=?"
    args: list = [agent_uid]
    if status:
        if status not in ("pending", "approved", "rejected", "revoked"):
            raise ValueError(f"非法 status: {status}")
        sql += " AND status=?"
        args.append(status)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(max(1, min(limit, 200)))
    return conn.execute(sql, args).fetchall()


def get_card(conn: sqlite3.Connection, agent_uid: str) -> Optional[dict]:
    row = conn.execute(
        "SELECT * FROM world_index_card WHERE agent_uid=?", (agent_uid,)
    ).fetchone()
    return dict(row) if row else None


# ============================================================
# 自查（python world_index.py）
# ============================================================

if __name__ == "__main__":
    import os
    import tempfile

    from db import init_db
    from audit import verify_chain

    db = os.path.join(tempfile.gettempdir(), "pmm_wi_selfcheck.db")
    for suffix in ("", "-wal", "-shm"):
        f = db + suffix
        if os.path.exists(f):
            os.remove(f)

    conn = init_db(db)

    print("=" * 64)
    print("world_index.py 自查")
    print("=" * 64)

    # 前置：家庭 + 张三 + 记忆 + 关系
    conn.execute(
        "INSERT INTO family_node (family_uid, family_name, region_code) VALUES (?,?,?)",
        ("FAM-1", "张氏家族", "CN-4403"),
    )
    fam_id = conn.execute("SELECT id FROM family_node WHERE family_uid='FAM-1'").fetchone()["id"]
    from core import create_person, add_memory, add_relation, set_level
    a_uid, _ = create_person(conn, "张三", family_node_id=fam_id,
                             birth_date="1990-06-01")
    add_memory(conn, a_uid, "1990年全家福", event_time="1990-06-01")
    add_relation(conn, a_uid, "PMM-FATHER", "father", "父亲")
    set_level(conn, a_uid, run_level="L3", eternal_status="E1")

    # ① 建卡
    print("\n① publish_card")
    card_uid = publish_card(conn, a_uid, authorization_status="public")
    print(f"  card_uid = {card_uid}")
    card = get_card(conn, a_uid)
    print(f"  public_name = {card['public_name']}")
    print(f"  country/city = {card['country_code']}/{card['city_code']}")
    print(f"  era = {card['era']}")
    print(f"  relation_category = {card['relation_category']}")
    print(f"  status = {card['authorization_status']}")

    # ② 刷新（幂等，不重复建卡）
    print("\n② update_card（刷新）")
    card_uid2 = update_card(conn, a_uid)
    n = conn.execute("SELECT COUNT(*) AS c FROM world_index_card").fetchone()["c"]
    print(f"  card_uid 相同: {card_uid == card_uid2}")
    print(f"  world_index_card 行数 = {n}（期望 1）")

    # ③ 标签
    print("\n③ 标签")
    tags = conn.execute(
        "SELECT tag_key, tag_value FROM world_index_tag WHERE card_uid=? ORDER BY tag_key",
        (card_uid,),
    ).fetchall()
    for t in tags:
        print(f"  {t['tag_key']:<10} {t['tag_value']}")

    # ④ 检索：按国家
    print("\n④ search country=CN")
    r = search(conn, {"country": "CN"}, requester_id="PMM-EXT")
    print(f"  hits = {len(r)}")
    for item in r:
        print(f"    {item['public_name']}  {item['country']}/{item['city']}  "
              f"{item['era']}  {item['run_level']}")

    # ⑤ 检索：按年代
    print("\n⑤ search era=1990s")
    r = search(conn, {"era": "1990s"}, requester_id="PMM-EXT")
    print(f"  hits = {len(r)}")

    # ⑥ 检索：按最低贡献
    print("\n⑥ search min_contribution=100（应 0 条）")
    r = search(conn, {"min_contribution": 100}, requester_id="PMM-EXT")
    print(f"  hits = {len(r)}")

    # ⑦ fetch：世界网看公开卡
    print("\n⑦ fetch_card by 外部（public 卡）")
    c = fetch_card(conn, card_uid, requester_id="PMM-EXT")
    print(f"  has ability_summary = {'ability_summary' in c}")
    print(f"  has contribution_detail = {'contribution_detail' in c}")

    # ⑧ fetch：restricted 卡的外部视角
    print("\n⑧ 改成 restricted 后 fetch")
    publish_card(conn, a_uid, authorization_status="restricted")
    c = fetch_card(conn, card_uid, requester_id="PMM-EXT")
    print(f"  has ability_summary = {'ability_summary' in c}   （期望 False）")
    print(f"  has contribution_detail = {'contribution_detail' in c}   （期望 False）")

    # ⑨ 本人视角永远全量
    print("\n⑨ 本人视角 fetch（restricted 卡）")
    c = fetch_card(conn, card_uid, requester_id=a_uid)
    print(f"  has ability_summary = {'ability_summary' in c}   （期望 True）")

    # ⑩ 访问申请
    print("\n⑩ request_access")
    req_uid = request_access(conn, card_uid, "PMM-EXT", "家族史研究", "memory")
    print(f"  request_uid = {req_uid}")
    reqs = list_requests(conn, a_uid, status="pending")
    print(f"  张三收到 pending 申请: {len(reqs)} 条")

    # ⑪ 撤销
    print("\n⑪ revoke_card")
    revoke_card(conn, a_uid, reason="隐私调整")
    print(f"  卡片存在: {get_card(conn, a_uid) is not None}   （期望 False）")
    r = search(conn, {}, requester_id="PMM-EXT")
    print(f"  检索结果: {len(r)}   （期望 0）")

    # ⑫ 审计链
    print("\n⑫ 审计链校验")
    print(f"  {verify_chain(conn)}")
    n = conn.execute("SELECT COUNT(*) AS c FROM audit_log").fetchone()["c"]
    print(f"  审计条数: {n}")

    conn.close()
    print("\n" + "=" * 64)
    print("✓ world_index.py 自查完成")
    print("=" * 64)