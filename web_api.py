"""PMM Web API —— FastAPI 包装 api.py

启动：
  python web_api.py

文档：
  http://127.0.0.1:8000/docs
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Optional

try:
    from fastapi import FastAPI, HTTPException, Header, Query
    from fastapi.responses import FileResponse, JSONResponse
    from pydantic import BaseModel, Field
    import uvicorn
except ImportError:
    print("请先安装依赖：pip install fastapi uvicorn")
    sys.exit(1)

from db import get_conn, init_db
from api import (
    api_create_family, api_create_person,
    api_add_memory, api_list_memories,
    api_add_relation, api_list_relations,
    api_add_policy, api_revoke_policy,
    api_run_creative_task, api_publish_output, api_revoke_output,
    api_list_tasks, api_get_task, api_get_output,
    api_set_level, api_mark_death, api_get_person,
    PermissionDenied, ApprovalRequired,
)
from world_index import (
    publish_card, update_card, revoke_card,
    fetch_card, search, request_access, list_requests, get_card,
)
from contribution import (
    record_contribution, confirm_contribution, reject_contribution,
    rollback_contribution, list_contributions, get_summary,
    recompute_level_status,
)
from migration import (
    register_carrier, list_carriers, health_check_carrier,
    create_replica, verify_replica, list_replicas,
    run_continuity_test, migrate, rollback_migration,
    seal_agent, unseal_agent, list_migrations, list_lifecycle,
)
from audit import tail, verify_chain
from signals import (send as signal_send, read as signal_read,
                     consume as signal_consume)
from write_queue import write_queue

# 写端点统一走单写队列：队列负责 BEGIN IMMEDIATE / commit / rollback
_submit = write_queue.submit

# --- 灵魂与扩展模块 ---
from value_kernel import ensure_value_kernel, get_value_kernel
from persona_profile import ensure_persona, get_persona, update_persona
from agent_design import design_agent, get_design, ensure_default_design, catalog as get_ability_catalog
from agent_pack import create_pack, transfer_pack, verify_pack, get_pack, list_packs
from agent_experience import record_experience, list_experiences, get_experience


# ============================================================
# App 与异常处理
# ============================================================

app = FastAPI(
    title="PMM 个人记忆体系统",
    description="个人永生智能体 —— 记忆 / 关系 / 创造力 / 世界网 / 贡献 / 迁移",
    version="1.0.0",
)

@app.exception_handler(PermissionDenied)
async def _handle_denied(request, exc: PermissionDenied):
    return JSONResponse(status_code=403,
                        content={"error": "permission_denied",
                                 "detail": str(exc),
                                 "policy_uid": getattr(exc, "policy_uid", None)})

@app.exception_handler(ApprovalRequired)
async def _handle_approval(request, exc: ApprovalRequired):
    return JSONResponse(status_code=409,
                        content={"error": "approval_required",
                                 "detail": str(exc),
                                 "min_approvals": exc.min_approvals,
                                 "policy_uid": getattr(exc, "policy_uid", None)})

@app.exception_handler(ValueError)
async def _handle_value_error(request, exc: ValueError):
    return JSONResponse(status_code=400,
                        content={"error": "invalid_argument",
                                 "detail": str(exc)})

def _conn():
    return get_conn()


# ============================================================
# 请求模型
# ============================================================

class FamilyCreateReq(BaseModel):
    name: str = Field(..., min_length=1)
    region: str = "CN"

class PersonCreateReq(BaseModel):
    name: str = Field(..., min_length=1)
    family_id: Optional[int] = None
    gender: Optional[str] = None
    birth_date: Optional[str] = None

class MemoryCreateReq(BaseModel):
    title: str = Field(..., min_length=1)
    memory_type: str = "episodic"
    event_time: Optional[str] = None
    source_type: str = "experienced"
    confidence: float = 1.0
    content_summary: Optional[str] = None
    privacy_level: str = "family"

class RelationCreateReq(BaseModel):
    related_uid: str = Field(..., min_length=1)
    relation_type: str = Field(..., min_length=1)
    label: Optional[str] = None
    strength: float = 0.5
    confidence: float = 1.0
    privacy_level: str = "family"

class PolicyCreateReq(BaseModel):
    resource_type: str
    subject_role: str
    permission: str
    min_approvals: int = 0
    conditions: Optional[dict] = None

class CreativeRunReq(BaseModel):
    task_type: str = "family_story"
    approver: Optional[str] = None
    auto_publish: bool = False
    topic: Optional[str] = None

class LevelSetReq(BaseModel):
    run_level: Optional[str] = None
    eternal_status: Optional[str] = None

class WorldPublishReq(BaseModel):
    authorization_status: str = "restricted"

class WorldAccessRequestReq(BaseModel):
    purpose: str
    target_resource: str = "memory"

class ContributionRecordReq(BaseModel):
    domain: str
    contribution_type: str
    task_value: float = 10.0
    match_score: float = 1.0
    confidence: float = 1.0
    compliance_coef: float = 1.0
    persistence_factor: float = 1.0
    beneficiary_id: Optional[str] = None
    evidence: Optional[dict] = None

class ContributionConfirmReq(BaseModel):
    confirmer_id: str
    note: str = ""

class CarrierCreateReq(BaseModel):
    carrier_type: str
    location_desc: str = ""
    encryption_level: str = "standard"

class ReplicaCreateReq(BaseModel):
    carrier_id: int
    replica_type: str = "full"

class MigrateReq(BaseModel):
    to_carrier_id: int
    from_carrier_id: Optional[int] = None

class PersonaUpdateReq(BaseModel):
    taboo_words: Optional[list[str]] = None
    humor_style: Optional[str] = None
    risk_preference: Optional[float] = None
    rule_vs_relation_weight: Optional[float] = None

class DesignCreateReq(BaseModel):
    abilities: list[str]
    display_name: Optional[str] = None
    principles: Optional[str] = None

class PackTransferReq(BaseModel):
    to_agent_uid: str

class ExperienceCreateReq(BaseModel):
    goal: str
    ok: bool
    plan: Optional[dict] = None
    tools: Optional[list] = None
    result_summary: str = ""
    error_summary: str = ""


# ============================================================
# system / family / person
# ============================================================

@app.get("/health", tags=["system"])
def health():
    return {"ok": True, "service": "pmm", "version": app.version}

@app.post("/init", tags=["system"])
def init():
    init_db()
    return {"ok": True}

@app.post("/family", tags=["family"])
def create_family(req: FamilyCreateReq):
    def _job(conn):
        uid, rowid = api_create_family(conn, req.name, req.region)
        return {"family_uid": uid, "family_id": rowid}
    return _submit(_job)

@app.post("/person", tags=["person"])
def create_person(req: PersonCreateReq):
    def _job(conn):
        uid, iid = api_create_person(conn, req.name, req.family_id,
                                     gender=req.gender, birth_date=req.birth_date)
        return {"agent_uid": uid, "identity_instance": iid}
    return _submit(_job)

@app.get("/person/{agent_uid}", tags=["person"])
def get_person(agent_uid: str, requester: str = Header(..., alias="X-Requester")):
    conn = _conn()
    try:
        row = api_get_person(conn, agent_uid, requester)
        return dict(row) if row else None
    finally:
        conn.close()


# ============================================================
# memory / relation / policy
# ============================================================

@app.post("/memory/{agent_uid}", tags=["memory"])
def add_memory(agent_uid: str, req: MemoryCreateReq,
               requester: str = Header(..., alias="X-Requester")):
    def _job(conn):
        m = api_add_memory(conn, agent_uid, requester, req.title,
                           memory_type=req.memory_type, event_time=req.event_time,
                           source_type=req.source_type, confidence=req.confidence,
                           content_summary=req.content_summary, privacy_level=req.privacy_level)
        return {"memory_uid": m}
    return _submit(_job)

@app.get("/memory/{agent_uid}", tags=["memory"])
def list_memories(agent_uid: str, requester: str = Header(..., alias="X-Requester"),
                  memory_type: Optional[str] = None, limit: int = 100):
    conn = _conn()
    try:
        rows = api_list_memories(conn, agent_uid, requester, memory_type=memory_type, limit=limit)
        return {"count": len(rows), "items": [dict(r) for r in rows]}
    finally:
        conn.close()

@app.post("/relation/{agent_uid}", tags=["relation"])
def add_relation(agent_uid: str, req: RelationCreateReq,
                 requester: str = Header(..., alias="X-Requester")):
    def _job(conn):
        r = api_add_relation(conn, agent_uid, requester, req.related_uid, req.relation_type,
                             label=req.label, strength=req.strength, confidence=req.confidence,
                             privacy_level=req.privacy_level)
        return {"relation_uid": r}
    return _submit(_job)

@app.get("/relation/{agent_uid}", tags=["relation"])
def list_relations(agent_uid: str, requester: str = Header(..., alias="X-Requester"), limit: int = 200):
    conn = _conn()
    try:
        rows = api_list_relations(conn, agent_uid, requester, limit=limit)
        return {"count": len(rows), "items": [dict(r) for r in rows]}
    finally:
        conn.close()

@app.post("/policy/{agent_uid}", tags=["policy"])
def add_policy(agent_uid: str, req: PolicyCreateReq,
               requester: str = Header(..., alias="X-Requester")):
    def _job(conn):
        pid = api_add_policy(conn, agent_uid, requester, req.resource_type, req.subject_role,
                             req.permission, req.min_approvals, req.conditions)
        return {"policy_uid": pid}
    return _submit(_job)

@app.delete("/policy/{agent_uid}/{policy_uid}", tags=["policy"])
def revoke_policy(agent_uid: str, policy_uid: str, requester: str = Header(..., alias="X-Requester")):
    def _job(conn):
        api_revoke_policy(conn, agent_uid, requester, policy_uid)
        return {"ok": True}
    return _submit(_job)


# ============================================================
# soul (value_kernel & persona)
# ============================================================

@app.get("/kernel/{agent_uid}", tags=["soul"])
def api_get_kernel(agent_uid: str, requester: str = Header(..., alias="X-Requester")):
    if requester != agent_uid:
        raise PermissionDenied("只有本人才能查看自己的价值内核")
    conn = _conn()
    try:
        ensure_value_kernel(conn, agent_uid)
        return get_value_kernel(conn, agent_uid)
    finally:
        conn.close()

@app.get("/persona/{agent_uid}", tags=["soul"])
def api_get_persona(agent_uid: str, requester: str = Header(..., alias="X-Requester")):
    if requester != agent_uid:
        raise PermissionDenied("只有本人才能查看自己的人格画像")
    conn = _conn()
    try:
        ensure_persona(conn, agent_uid)
        return get_persona(conn, agent_uid)
    finally:
        conn.close()

@app.post("/persona/{agent_uid}", tags=["soul"])
def api_update_persona(agent_uid: str, req: PersonaUpdateReq,
                       requester: str = Header(..., alias="X-Requester")):
    if requester != agent_uid:
        raise PermissionDenied("只有本人才能修改自己的人格画像")
    def _job(conn):
        update_persona(conn, agent_uid, taboo_words=req.taboo_words, humor_style=req.humor_style,
                       risk_preference=req.risk_preference, rule_vs_relation_weight=req.rule_vs_relation_weight,
                       actor=requester)
        return {"ok": True}
    return _submit(_job)


# ============================================================
# design (智能体能力设计)
# ============================================================

@app.get("/design/catalog", tags=["design"])
def api_get_catalog():
    return {"catalog": get_ability_catalog()}

@app.post("/design/{agent_uid}", tags=["design"])
def api_design_agent(agent_uid: str, req: DesignCreateReq, requester: str = Header(..., alias="X-Requester")):
    if requester != agent_uid:
        raise PermissionDenied("只有本人才能设计自己的智能体")
    def _job(conn):
        res = design_agent(conn, agent_uid, req.abilities, display_name=req.display_name,
                           principles=req.principles, actor=requester)
        return res
    return _submit(_job)

@app.get("/design/{agent_uid}", tags=["design"])
def api_get_design(agent_uid: str, requester: str = Header(..., alias="X-Requester")):
    if requester != agent_uid:
        raise PermissionDenied("只有本人才能查看自己的设计")
    conn = _conn()
    try:
        res = get_design(conn, agent_uid)
        if not res:
            raise HTTPException(status_code=404, detail="尚未设计智能体")
        return res
    finally:
        conn.close()


# ============================================================
# pack (家族传承)
# ============================================================

@app.post("/pack/{agent_uid}", tags=["pack"])
def api_create_pack(agent_uid: str, requester: str = Header(..., alias="X-Requester")):
    if requester != agent_uid:
        raise PermissionDenied("只有本人才能打包自己的智能体")
    def _job(conn):
        pack_uid = create_pack(conn, agent_uid, actor=requester)
        return {"pack_uid": pack_uid, "message": "打包成功"}
    return _submit(_job)

@app.get("/pack/{agent_uid}/list", tags=["pack"])
def api_list_packs(agent_uid: str, requester: str = Header(..., alias="X-Requester")):
    if requester != agent_uid:
        raise PermissionDenied("只有本人才能查看自己的包")
    conn = _conn()
    try:
        rows = list_packs(conn, agent_uid)
        return {"count": len(rows), "items": [dict(r) for r in rows]}
    finally:
        conn.close()

@app.post("/pack/{pack_uid}/transfer", tags=["pack"])
def api_transfer_pack(pack_uid: str, req: PackTransferReq, requester: str = Header(..., alias="X-Requester")):
    def _job(conn):
        p = get_pack(conn, pack_uid)
        if not p:
            raise HTTPException(404, "包不存在")
        if requester != p["agent_uid"]:
            raise PermissionDenied("只有包的拥有者才能进行交接")
        transfer_pack(conn, pack_uid, req.to_agent_uid, actor=requester)
        return {"ok": True, "message": f"已成功交接给 {req.to_agent_uid}"}
    return _submit(_job)

@app.get("/pack/{pack_uid}/verify", tags=["pack"])
def api_verify_pack(pack_uid: str, requester: str = Header(..., alias="X-Requester")):
    conn = _conn()
    try:
        ok = verify_pack(conn, pack_uid)
        return {"pack_uid": pack_uid, "is_valid": ok}
    finally:
        conn.close()


# ============================================================
# experience (经验账本)
# ============================================================

@app.post("/experience/{agent_uid}", tags=["experience"])
def api_record_experience(agent_uid: str, req: ExperienceCreateReq,
                          requester: str = Header(..., alias="X-Requester")):
    def _job(conn):
        run_uid = record_experience(conn, agent_uid, goal=req.goal, ok=req.ok,
                                    plan=req.plan, tools=req.tools, result_summary=req.result_summary,
                                    error_summary=req.error_summary, actor=requester)
        return {"run_uid": run_uid, "message": "经验已记录"}
    return _submit(_job)

@app.get("/experience/{agent_uid}", tags=["experience"])
def api_list_experiences(agent_uid: str, requester: str = Header(..., alias="X-Requester"), limit: int = 20):
    conn = _conn()
    try:
        rows = list_experiences(conn, agent_uid, limit=limit)
        return {"count": len(rows), "items": [dict(r) for r in rows]}
    finally:
        conn.close()


# ============================================================
# creative / level / world / contribution / migration / audit
# ============================================================

@app.post("/creative/{agent_uid}/run", tags=["creative"])
def run_creative(agent_uid: str, req: CreativeRunReq, requester: str = Header(..., alias="X-Requester")):
    def _job(conn):
        r = api_run_creative_task(conn, agent_uid, requester, task_type=req.task_type,
                                  approver=req.approver, auto_publish=req.auto_publish,
                                  topic=req.topic)
        return {
            "task_uid": r["task_uid"], "output_uid": r["output_uid"], "path": r["path"],
            "overall_ok": r["overall_ok"], "task_status": r["task_status"], "publish_status": r["publish_status"],
            "checks": {ct: {"ok": res.ok, "reason": res.reason} for ct, res in r["results"].items()},
        }
    return _submit(_job)

@app.post("/level/{agent_uid}", tags=["level"])
def set_level(agent_uid: str, req: LevelSetReq, requester: str = Header(..., alias="X-Requester")):
    def _job(conn):
        api_set_level(conn, agent_uid, run_level=req.run_level, eternal_status=req.eternal_status, actor=requester)
        return {"ok": True}
    return _submit(_job)

@app.post("/world/{agent_uid}/publish", tags=["world"])
def world_publish(agent_uid: str, req: WorldPublishReq, requester: str = Header(..., alias="X-Requester")):
    if requester != agent_uid:
        raise PermissionDenied("只有本人才能发布自己的卡片")
    def _job(conn):
        card_uid = publish_card(conn, agent_uid, actor=requester, authorization_status=req.authorization_status)
        return {"card_uid": card_uid}
    return _submit(_job)

@app.get("/world/search", tags=["world"])
def world_search(requester: str = Header(..., alias="X-Requester"),
                 country: Optional[str] = None, city: Optional[str] = None, era: Optional[str] = None,
                 sort: str = "updated", limit: int = 50):
    filters = {}
    if country: filters["country"] = country
    if city: filters["city"] = city
    if era: filters["era"] = era
    conn = _conn()
    try:
        results = search(conn, filters, requester_id=requester, sort=sort, limit=limit)
        return {"count": len(results), "items": results}
    finally:
        conn.close()

@app.post("/contribution/{agent_uid}", tags=["contribution"])
def record_contribution_api(agent_uid: str, req: ContributionRecordReq, requester: str = Header(..., alias="X-Requester")):
    def _job(conn):
        e = record_contribution(conn, agent_uid, req.domain, req.contribution_type, task_value=req.task_value,
                                match_score=req.match_score, confidence=req.confidence, compliance_coef=req.compliance_coef,
                                persistence_factor=req.persistence_factor, beneficiary_id=req.beneficiary_id,
                                evidence=req.evidence, actor=requester)
        return {"entry_uid": e}
    return _submit(_job)

@app.get("/contribution/{agent_uid}/summary", tags=["contribution"])
def contribution_summary(agent_uid: str, requester: str = Header(..., alias="X-Requester")):
    conn = _conn()
    try:
        return get_summary(conn, agent_uid)
    finally:
        conn.close()

@app.post("/contribution/entry/{entry_uid}/confirm", tags=["contribution"])
def confirm_contribution_api(entry_uid: str, req: ContributionConfirmReq,
                             requester: str = Header(..., alias="X-Requester")):
    """受益人确认一笔贡献。确认后才会累加进 level_status（否则 summary 恒为 0）。"""
    def _job(conn):
        points = confirm_contribution(conn, entry_uid, req.confirmer_id, note=req.note)
        row = conn.execute(
            "SELECT agent_uid FROM contribution_ledger WHERE entry_uid=?",
            (entry_uid,)).fetchone()
        agent_uid = row["agent_uid"] if row else None
        out = {"entry_uid": entry_uid, "points": points, "confirmed_by": req.confirmer_id}
        if agent_uid:
            out["summary"] = get_summary(conn, agent_uid)
        return out
    return _submit(_job)

@app.post("/migration/{agent_uid}", tags=["migration"])
def migrate_api(agent_uid: str, req: MigrateReq, requester: str = Header(..., alias="X-Requester")):
    def _job(conn):
        r = migrate(conn, agent_uid, req.to_carrier_id, from_carrier_id=req.from_carrier_id, actor=requester)
        return r
    return _submit(_job)


# 允许跨域访问（非常重要，否则网页无法请求你的API）
from fastapi.middleware.cors import CORSMiddleware

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================
# 可选访问令牌：设置 PMM_API_TOKEN 后，除文档与健康检查外都要求 X-PMM-Token
# （不设置则保持原有行为，避免打断已有网页/脚本调用）
# ============================================================
API_TOKEN = os.environ.get("PMM_API_TOKEN", "").strip()
TOKEN_FREE_PATHS = {"/health", "/docs", "/redoc", "/openapi.json"}


@app.middleware("http")
async def _token_guard(request, call_next):
    if API_TOKEN and request.url.path not in TOKEN_FREE_PATHS:
        if request.headers.get("X-PMM-Token") != API_TOKEN:
            return JSONResponse(
                status_code=401,
                content={"error": "unauthorized",
                         "detail": "缺少或错误的 X-PMM-Token"})
    return await call_next(request)


@app.post("/signal/{agent_uid}", tags=["signal"])
def signal_send_api(agent_uid: str,
                    signal: str = Query(..., description="信号类型"),
                    from_uid: str = Query(..., alias="from"),
                    to_uid: Optional[str] = Query(None, alias="to"),
                    ttl: int = Query(300, ge=1, le=604800),
                    payload: Optional[str] = Query(None, description="JSON 字符串"),
                    requester: str = Header(..., alias="X-Requester")):
    """投递跨进程信号（点对点或广播）。"""
    def _job(conn):
        import json as _json
        body = _json.loads(payload) if payload else {}
        uid = signal_send(conn, agent_uid, from_uid, signal, body,
                          to_uid=to_uid, ttl=ttl, actor=requester)
        return {"signal_uid": uid, "ttl": ttl}
    return _submit(_job)


@app.get("/signal/{agent_uid}", tags=["signal"])
def signal_read_api(agent_uid: str,
                    requester: str = Header(..., alias="X-Requester"),
                    reader: Optional[str] = None,
                    consume: bool = False,
                    limit: int = Query(50, ge=1, le=500)):
    """读取未读信号；consume=true 时读完即标记。"""
    conn = _conn()
    try:
        rows = signal_read(conn, agent_uid, reader_uid=reader or requester,
                           limit=limit)
        if consume:
            for row in rows:
                signal_consume(conn, row["signal_uid"], actor=requester)
        return {"count": len(rows), "items": rows}
    finally:
        conn.close()


# 新增：专门给网页端读取生成文本的接口
@app.get("/", include_in_schema=False)
def home_page():
    """项目主页（零依赖静态页，可离线打开）。"""
    from paths import app_path, bundle_path
    page = bundle_path("index.html")
    if not page.exists():
        page = app_path("index.html")
    if not page.exists():
        raise HTTPException(status_code=404, detail="index.html 未找到")
    return FileResponse(page, media_type="text/html; charset=utf-8")


@app.get("/read_output/{output_uid}", tags=["system"])
def read_output(output_uid: str):
    """根据 output_uid 读取真实的生成文本"""
    import os
    from pathlib import Path
    # 假设输出在 outputs 文件夹下
    from paths import app_path
    file_path = app_path("outputs", f"{output_uid}.txt")
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="文件不存在")

    try:
        content = file_path.read_text(encoding="utf-8")
        # 清理系统头尾标记，只留正文
        content = content.replace("[记忆体创造力模块生成]", "").replace("---", "").replace(
            "[系统注：本内容由本地大模型增强生成]", "").replace("[系统注：本内容由纯本地规则引擎生成，已自动应用风格配置]",
                                                               "").strip()
        return {"ok": True, "text": content}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/audit/verify", tags=["audit"])
def audit_verify(requester: str = Header(..., alias="X-Requester")):
    conn = _conn()
    try:
        return verify_chain(conn)
    finally:
        conn.close()

if __name__ == "__main__":
    print("PMM Web API 启动中……")
    print("  文档: http://127.0.0.1:8000/docs")
    uvicorn.run(app, host="127.0.0.1", port=8000)