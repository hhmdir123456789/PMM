-- ============================================================
-- PMM 个人记忆体系统 — SQLite Schema (整合版)
-- 底座：SQLite（持久化） + Chimera（3D，可选） + rust_dxf_parser（CAD，可选）
-- 执行：db.init_db() 内部 executescript 本文件
-- 约定：
--   * 时间用 TEXT ISO8601，SQLite 无 DATETIME
--   * 布尔用 INTEGER 0/1
--   * JSON 存 TEXT，用 json_* 函数查询
--   * 审计表故意不加 FK，保证主体删除后审计链仍可追溯
-- ============================================================

PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;


-- ============================================================
-- 1. 家庭节点（根，无外键依赖）
-- root_person_uid 不加 FK：循环依赖（先有家再有人的创建顺序）
-- ============================================================
CREATE TABLE IF NOT EXISTS family_node (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    family_uid        TEXT    NOT NULL UNIQUE,
    family_name       TEXT    NOT NULL,
    root_person_uid   TEXT,
    region_code       TEXT,
    privacy_level     TEXT    NOT NULL DEFAULT 'family'
                      CHECK (privacy_level IN ('private','family','public')),
    status            TEXT    NOT NULL DEFAULT 'active'
                      CHECK (status IN ('active','frozen','sealed')),
    created_at        TEXT    NOT NULL DEFAULT (datetime('now'))
);


-- ============================================================
-- 2. 个人主体（永久主编号在此，全局锚点）
-- ============================================================
CREATE TABLE IF NOT EXISTS person_subject (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_uid         TEXT    NOT NULL UNIQUE,
    display_name      TEXT    NOT NULL,
    gender            TEXT,
    birth_date        TEXT,
    death_date        TEXT,
    id_status         TEXT    NOT NULL DEFAULT 'defining'
                      CHECK (id_status IN ('defining','running','sealed','memorial','terminated')),
    family_node_id    INTEGER,
    created_at        TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at        TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (family_node_id) REFERENCES family_node(id)
);
CREATE INDEX IF NOT EXISTS idx_person_status ON person_subject(id_status);
CREATE INDEX IF NOT EXISTS idx_person_family ON person_subject(family_node_id);


-- ============================================================
-- 3. 智能体实例（本体 / 创造力 / 价值内核）
-- ============================================================
CREATE TABLE IF NOT EXISTS agent_instance (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_uid           TEXT    NOT NULL,
    instance_uid        TEXT    NOT NULL UNIQUE,
    agent_type          TEXT    NOT NULL
                        CHECK (agent_type IN ('identity','creative','value_kernel')),
    parent_instance_uid TEXT,
    version_no          TEXT    NOT NULL DEFAULT 'v0.1',
    run_level           TEXT    NOT NULL DEFAULT 'L0'
                        CHECK (run_level IN ('L0','L1','L2','L3','L4','L5','L6')),
    eternal_status      TEXT    NOT NULL DEFAULT 'E0'
                        CHECK (eternal_status IN ('E0','E1','E2','E3')),
    carrier_id          INTEGER,
    status              TEXT    NOT NULL DEFAULT 'running'
                        CHECK (status IN ('running','readonly','sealed','migrating','terminated')),
    created_at          TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at          TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid),
    FOREIGN KEY (parent_instance_uid) REFERENCES agent_instance(instance_uid)
);
CREATE INDEX IF NOT EXISTS idx_agent_uid   ON agent_instance(agent_uid);
CREATE INDEX IF NOT EXISTS idx_agent_type  ON agent_instance(agent_type);
CREATE INDEX IF NOT EXISTS idx_agent_level ON agent_instance(run_level);


-- ============================================================
-- 4. 记忆条目
-- ============================================================
CREATE TABLE IF NOT EXISTS memory_item (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    memory_uid        TEXT    NOT NULL UNIQUE,
    agent_uid         TEXT    NOT NULL,
    memory_type       TEXT    NOT NULL
                      CHECK (memory_type IN ('episodic','semantic','procedural','emotional','value')),
    title             TEXT    NOT NULL,
    content_summary   TEXT,
    event_time        TEXT,
    source_type       TEXT    NOT NULL DEFAULT 'experienced'
                      CHECK (source_type IN ('experienced','heard','inferred','dream','imagined')),
    confidence        REAL    NOT NULL DEFAULT 1.0 CHECK (confidence BETWEEN 0 AND 1),
    importance        INTEGER NOT NULL DEFAULT 5
                      CHECK (importance BETWEEN 0 AND 10),
    privacy_level     TEXT    NOT NULL DEFAULT 'family'
                      CHECK (privacy_level IN ('private','family','public')),
    status            TEXT    NOT NULL DEFAULT 'normal'
                      CHECK (status IN ('normal','pending','polluted','sealed')),
    version_no        INTEGER NOT NULL DEFAULT 1,
    created_at        TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid)
);
CREATE INDEX IF NOT EXISTS idx_memory_agent  ON memory_item(agent_uid);
CREATE INDEX IF NOT EXISTS idx_memory_time   ON memory_item(event_time);
CREATE INDEX IF NOT EXISTS idx_memory_type   ON memory_item(memory_type);
CREATE INDEX IF NOT EXISTS idx_memory_status ON memory_item(status);


-- ============================================================
-- 5. 多模态媒体（照片 / 视频 / 音频 / 文档）
-- ============================================================
CREATE TABLE IF NOT EXISTS memory_media (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    media_uid         TEXT    NOT NULL UNIQUE,
    memory_uid        TEXT,
    agent_uid         TEXT    NOT NULL,
    media_type        TEXT    NOT NULL
                      CHECK (media_type IN ('photo','video','audio','document')),
    original_uri      TEXT    NOT NULL,
    thumbnail_uri     TEXT,
    file_hash         TEXT    NOT NULL,
    captured_at       TEXT,
    location          TEXT,
    device            TEXT,
    source_type       TEXT    NOT NULL DEFAULT 'experienced'
                      CHECK (source_type IN ('experienced','heard','inferred','dream','imagined')),
    privacy_level     TEXT    NOT NULL DEFAULT 'family'
                      CHECK (privacy_level IN ('private','family','public')),
    created_at        TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (memory_uid) REFERENCES memory_item(memory_uid),
    FOREIGN KEY (agent_uid)  REFERENCES person_subject(agent_uid)
);
CREATE INDEX IF NOT EXISTS idx_media_memory ON memory_media(memory_uid);
CREATE INDEX IF NOT EXISTS idx_media_agent  ON memory_media(agent_uid);
CREATE INDEX IF NOT EXISTS idx_media_type   ON memory_media(media_type);


-- ============================================================
-- 6. 时间线事件
-- ============================================================
CREATE TABLE IF NOT EXISTS timeline_event (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    event_uid         TEXT    NOT NULL UNIQUE,
    agent_uid         TEXT    NOT NULL,
    event_title       TEXT    NOT NULL,
    event_time        TEXT,
    location          TEXT,
    event_type        TEXT
                      CHECK (event_type IN ('family','education','career','migration','major','other')),
    description       TEXT,
    confidence        REAL    NOT NULL DEFAULT 1.0 CHECK (confidence BETWEEN 0 AND 1),
    privacy_level     TEXT    NOT NULL DEFAULT 'family'
                      CHECK (privacy_level IN ('private','family','public')),
    created_at        TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid)
);
CREATE INDEX IF NOT EXISTS idx_event_agent_time ON timeline_event(agent_uid, event_time);


-- ============================================================
-- 7. 人物关系
-- ============================================================
CREATE TABLE IF NOT EXISTS person_relation (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    relation_uid        TEXT    NOT NULL UNIQUE,
    agent_uid           TEXT    NOT NULL,
    related_person_uid  TEXT    NOT NULL,
    relation_type       TEXT    NOT NULL
                        CHECK (relation_type IN (
                            'father','mother','son','daughter','spouse',
                            'grandparent','grandchild','sibling',
                            'friend','colleague','other')),
    relation_label      TEXT,
    direction           TEXT    NOT NULL DEFAULT 'bidirectional'
                        CHECK (direction IN ('outgoing','incoming','bidirectional')),
    strength            REAL    NOT NULL DEFAULT 0.5 CHECK (strength BETWEEN 0 AND 1),
    confidence          REAL    NOT NULL DEFAULT 1.0 CHECK (confidence BETWEEN 0 AND 1),
    privacy_level       TEXT    NOT NULL DEFAULT 'family'
                        CHECK (privacy_level IN ('private','family','public')),
    status              TEXT    NOT NULL DEFAULT 'normal'
                        CHECK (status IN ('normal','pending','conflict')),
    created_at          TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid)
);
CREATE INDEX IF NOT EXISTS idx_relation_agent ON person_relation(agent_uid);
CREATE INDEX IF NOT EXISTS idx_relation_type  ON person_relation(relation_type);
CREATE INDEX IF NOT EXISTS idx_relation_rel   ON person_relation(related_person_uid);


-- ============================================================
-- 8. 访问策略
-- ============================================================
CREATE TABLE IF NOT EXISTS access_policy (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    policy_uid        TEXT    NOT NULL UNIQUE,
    agent_uid         TEXT    NOT NULL,
    resource_type     TEXT    NOT NULL
                      CHECK (resource_type IN ('memory','relation','creative','ability_card','cad_asset','all')),
    subject_role      TEXT    NOT NULL
                      CHECK (subject_role IN ('self','direct_family','extended_family','inheritor','world')),
    permission        TEXT    NOT NULL
                      CHECK (permission IN ('read','query','export','create','proxy')),
    conditions_json   TEXT,
    min_approvals     INTEGER NOT NULL DEFAULT 0,
    status            TEXT    NOT NULL DEFAULT 'active'
                      CHECK (status IN ('active','revoked')),
    created_at        TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid)
);
CREATE INDEX IF NOT EXISTS idx_policy_agent ON access_policy(agent_uid);
CREATE INDEX IF NOT EXISTS idx_policy_role  ON access_policy(subject_role);


-- ============================================================
-- 9. 审计日志（链式哈希，故意不加 FK）
-- 系统操作、主体删除后仍要可追溯
-- ============================================================
CREATE TABLE IF NOT EXISTS audit_log (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    audit_uid         TEXT    NOT NULL UNIQUE,
    agent_uid         TEXT,
    actor_id          TEXT    NOT NULL,
    action_type       TEXT    NOT NULL
                      CHECK (action_type IN ('read','write','create','authorize','migrate','rollback','seal')),
    target_type       TEXT,
    target_uid        TEXT,
    result            TEXT    NOT NULL CHECK (result IN ('ok','fail','blocked')),
    detail_json       TEXT,
    prev_hash         TEXT,
    current_hash      TEXT    NOT NULL,
    created_at        TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_audit_agent  ON audit_log(agent_uid, created_at);
CREATE INDEX IF NOT EXISTS idx_audit_action ON audit_log(action_type);
CREATE INDEX IF NOT EXISTS idx_audit_target ON audit_log(target_type, target_uid);


-- ============================================================
-- 10. 创造力智能体（子智能体，挂本体实例下）
-- ============================================================
CREATE TABLE IF NOT EXISTS creative_agent (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    creative_uid        TEXT    NOT NULL UNIQUE,
    agent_uid           TEXT    NOT NULL,
    parent_instance_uid TEXT    NOT NULL,
    status              TEXT    NOT NULL DEFAULT 'limited'
                        CHECK (status IN ('enabled','limited','disabled')),
    allowed_scenes      TEXT,
    created_at          TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (agent_uid)           REFERENCES person_subject(agent_uid),
    FOREIGN KEY (parent_instance_uid) REFERENCES agent_instance(instance_uid)
);
CREATE INDEX IF NOT EXISTS idx_creative_agent ON creative_agent(agent_uid);
CREATE INDEX IF NOT EXISTS idx_creative_status ON creative_agent(status);


-- ============================================================
-- 11. 创造任务
-- ============================================================
CREATE TABLE IF NOT EXISTS creative_task (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    task_uid          TEXT    NOT NULL UNIQUE,
    agent_uid         TEXT    NOT NULL,
    creative_uid      TEXT    NOT NULL,
    task_type         TEXT    NOT NULL
                      CHECK (task_type IN ('family_story','genealogy','photo_narrative','education','other')),
    requester_id      TEXT    NOT NULL,
    input_json        TEXT,
    status            TEXT    NOT NULL DEFAULT 'pending'
                      CHECK (status IN ('pending','generating','review','done','rejected')),
    created_at        TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (agent_uid)    REFERENCES person_subject(agent_uid),
    FOREIGN KEY (creative_uid) REFERENCES creative_agent(creative_uid)
);
CREATE INDEX IF NOT EXISTS idx_task_status ON creative_task(status);
CREATE INDEX IF NOT EXISTS idx_task_agent  ON creative_task(agent_uid);


-- ============================================================
-- 12. 创造输出（三检查 + 发布状态）
-- ============================================================
CREATE TABLE IF NOT EXISTS creative_output (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    output_uid        TEXT    NOT NULL UNIQUE,
    task_uid          TEXT    NOT NULL,
    agent_uid         TEXT    NOT NULL,
    content_uri       TEXT    NOT NULL,
    content_hash      TEXT    NOT NULL,
    signature_check   TEXT    NOT NULL DEFAULT 'pending'
                      CHECK (signature_check IN ('pending','pass','fail')),
    value_check       TEXT    NOT NULL DEFAULT 'pending'
                      CHECK (value_check IN ('pending','pass','fail')),
    compliance_check  TEXT    NOT NULL DEFAULT 'pending'
                      CHECK (compliance_check IN ('pending','pass','fail')),
    attribution_check TEXT    NOT NULL DEFAULT 'pending'
                      CHECK (attribution_check IN ('pending','pass','fail')),
    audit_id          INTEGER,
    publish_status    TEXT    NOT NULL DEFAULT 'unpublished'
                      CHECK (publish_status IN ('unpublished','authorized','revoked')),
    created_at        TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (task_uid)  REFERENCES creative_task(task_uid),
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid)
);
CREATE INDEX IF NOT EXISTS idx_output_task   ON creative_output(task_uid);
CREATE INDEX IF NOT EXISTS idx_output_pub    ON creative_output(publish_status);


-- ============================================================
-- 13. CAD 资产主表（rust_dxf_parser 落库）
-- ============================================================
CREATE TABLE IF NOT EXISTS cad_asset (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_uid         TEXT    NOT NULL UNIQUE,
    agent_uid         TEXT    NOT NULL,
    memory_uid        TEXT,
    asset_type        TEXT    NOT NULL
                      CHECK (asset_type IN ('dwg','dxf','step','other')),
    original_uri      TEXT    NOT NULL,
    file_hash         TEXT    NOT NULL,
    file_size         INTEGER,
    dwg_version       TEXT,
    entity_count      INTEGER,
    layer_count       INTEGER,
    audit_result_json TEXT,
    privacy_level     TEXT    NOT NULL DEFAULT 'family'
                      CHECK (privacy_level IN ('private','family','public')),
    status            TEXT    NOT NULL DEFAULT 'normal'
                      CHECK (status IN ('normal','pending','corrupted','sealed')),
    created_at        TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (agent_uid)  REFERENCES person_subject(agent_uid),
    FOREIGN KEY (memory_uid) REFERENCES memory_item(memory_uid)
);
CREATE INDEX IF NOT EXISTS idx_cad_agent  ON cad_asset(agent_uid);
CREATE INDEX IF NOT EXISTS idx_cad_memory ON cad_asset(memory_uid);
CREATE INDEX IF NOT EXISTS idx_cad_hash   ON cad_asset(file_hash);


-- ============================================================
-- 14. CAD 实体索引（图层 / 块 / 代理对象）
-- ============================================================
CREATE TABLE IF NOT EXISTS cad_entity_index (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_uid        TEXT    NOT NULL UNIQUE,
    asset_uid         TEXT    NOT NULL,
    entity_type       TEXT    NOT NULL,
    layer_name        TEXT,
    block_name        TEXT,
    handle_ref        TEXT,
    bbox_json         TEXT,
    is_proxy          INTEGER NOT NULL DEFAULT 0 CHECK (is_proxy IN (0,1)),
    is_dynamic_block  INTEGER NOT NULL DEFAULT 0 CHECK (is_dynamic_block IN (0,1)),
    created_at        TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (asset_uid) REFERENCES cad_asset(asset_uid)
);
CREATE INDEX IF NOT EXISTS idx_entity_asset ON cad_entity_index(asset_uid);
CREATE INDEX IF NOT EXISTS idx_entity_layer ON cad_entity_index(layer_name);
CREATE INDEX IF NOT EXISTS idx_entity_type  ON cad_entity_index(entity_type);


-- ============================================================
-- 15. 空间实例映射（Chimera instance_id ↔ 业务对象）
-- 运行时表，不加 FK：instance_id 由 Chimera 分配，场景重建时清空
-- ============================================================
CREATE TABLE IF NOT EXISTS spatial_instance_map (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    instance_id       INTEGER NOT NULL,
    scene_uid         TEXT    NOT NULL,
    target_type       TEXT    NOT NULL
                      CHECK (target_type IN ('memory','relation','cad_entity','event')),
    target_uid        TEXT    NOT NULL,
    agent_uid         TEXT    NOT NULL,
    transform_json    TEXT,
    created_at        TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at        TEXT    NOT NULL DEFAULT (datetime('now')),
    UNIQUE (scene_uid, instance_id)
);
CREATE INDEX IF NOT EXISTS idx_sim_scene  ON spatial_instance_map(scene_uid);
CREATE INDEX IF NOT EXISTS idx_sim_target ON spatial_instance_map(target_type, target_uid);
CREATE INDEX IF NOT EXISTS idx_sim_agent  ON spatial_instance_map(agent_uid);


-- ============================================================
-- 16. 格式转换记录（DWG↔DXF / roundtrip / merge_preserve）
-- ============================================================
CREATE TABLE IF NOT EXISTS format_conversion_log (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    conversion_uid    TEXT    NOT NULL UNIQUE,
    agent_uid         TEXT    NOT NULL,
    asset_uid         TEXT,
    operation         TEXT    NOT NULL
                      CHECK (operation IN ('dwg_to_dxf','dxf_to_dwg','roundtrip','merge_preserve')),
    src_uri           TEXT    NOT NULL,
    dst_uri           TEXT    NOT NULL,
    src_hash          TEXT,
    dst_hash          TEXT,
    result            TEXT    NOT NULL CHECK (result IN ('ok','fail','fallback_oda')),
    detail_json       TEXT,
    created_at        TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (asset_uid) REFERENCES cad_asset(asset_uid)
);
CREATE INDEX IF NOT EXISTS idx_conv_agent ON format_conversion_log(agent_uid);
CREATE INDEX IF NOT EXISTS idx_conv_asset ON format_conversion_log(asset_uid);


-- ============================================================
-- 17. 能力评分（版本化，主编号不变）
-- ============================================================
CREATE TABLE IF NOT EXISTS ability_score (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    score_uid         TEXT    NOT NULL UNIQUE,
    agent_uid         TEXT    NOT NULL,
    instance_uid      TEXT    NOT NULL,
    score_scope       TEXT    NOT NULL
                      CHECK (score_scope IN ('identity','creative','value_kernel')),
    version_no        TEXT    NOT NULL,
    dimension_json    TEXT    NOT NULL,
    total_score       REAL    NOT NULL DEFAULT 0,
    confidence_coef   REAL    NOT NULL DEFAULT 1.0 CHECK (confidence_coef BETWEEN 0 AND 1),
    compliance_coef   REAL    NOT NULL DEFAULT 1.0 CHECK (compliance_coef BETWEEN 0 AND 1),
    effective_score   REAL    NOT NULL DEFAULT 0,
    audit_id          INTEGER,
    tested_at         TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid)
);
CREATE INDEX IF NOT EXISTS idx_score_agent ON ability_score(agent_uid, version_no);
CREATE INDEX IF NOT EXISTS idx_score_scope ON ability_score(score_scope);


-- ============================================================
-- 18. 等级与永生状态（等级 L0-L6 与状态 E0-E3 分离）
-- ============================================================
CREATE TABLE IF NOT EXISTS level_status (
    id                        INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_uid                 TEXT    NOT NULL UNIQUE,
    run_level                 TEXT    NOT NULL DEFAULT 'L0'
                              CHECK (run_level IN ('L0','L1','L2','L3','L4','L5','L6')),
    eternal_status            TEXT    NOT NULL DEFAULT 'E0'
                              CHECK (eternal_status IN ('E0','E1','E2','E3')),
    ability_score_id          INTEGER,
    contribution_total_family REAL    NOT NULL DEFAULT 0,
    contribution_total_social REAL    NOT NULL DEFAULT 0,
    contribution_total_world  REAL    NOT NULL DEFAULT 0,
    compliance_status         TEXT    NOT NULL DEFAULT 'good'
                              CHECK (compliance_status IN ('good','warning','violation')),
    authorization_status      TEXT    NOT NULL DEFAULT 'active'
                              CHECK (authorization_status IN ('active','revoked','expired')),
    effective_from            TEXT    NOT NULL DEFAULT (datetime('now')),
    effective_to              TEXT,
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid)
);


-- ============================================================
-- 19. 枚举字典（L0-L6 / E0-E3 / 隐私 / 记忆类型等）
-- ============================================================
CREATE TABLE IF NOT EXISTS dict_enum (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    dict_type   TEXT    NOT NULL,
    dict_key    TEXT    NOT NULL,
    dict_value  TEXT    NOT NULL,
    sort_order  INTEGER DEFAULT 0,
    status      TEXT    NOT NULL DEFAULT 'active',
    UNIQUE (dict_type, dict_key)
);
CREATE INDEX IF NOT EXISTS idx_dict_type ON dict_enum(dict_type);


-- ============================================================
-- 字典初始化（幂等）
-- ============================================================
INSERT OR IGNORE INTO dict_enum (dict_type, dict_key, dict_value, sort_order) VALUES
-- 运行等级
('run_level','L0','封存',0),
('run_level','L1','纪念只读',1),
('run_level','L2','家庭查询',2),
('run_level','L3','家庭传承',3),
('run_level','L4','创造辅助',4),
('run_level','L5','受限代理',5),
('run_level','L6','高保真长期服务',6),
-- 永生状态
('eternal_status','E0','未永续',0),
('eternal_status','E1','信息存在型永生',1),
('eternal_status','E2','传承型永生',2),
('eternal_status','E3','高保真长期永续',3),
-- 隐私级别
('privacy_level','private','仅本人',0),
('privacy_level','family','家庭可见',1),
('privacy_level','public','公开',2),
-- 记忆类型
('memory_type','episodic','情景记忆',0),
('memory_type','semantic','语义记忆',1),
('memory_type','procedural','程序记忆',2),
('memory_type','emotional','情绪记忆',3),
('memory_type','value','价值记忆',4),
-- 来源类型
('source_type','experienced','亲历',0),
('source_type','heard','听说',1),
('source_type','inferred','推断',2),
('source_type','dream','梦境',3),
('source_type','imagined','想象',4),
-- 智能体类型
('agent_type','identity','本体智能体',0),
('agent_type','creative','创造力智能体',1),
('agent_type','value_kernel','价值内核智能体',2),
-- 创造任务类型
('task_type','family_story','家族故事',0),
('task_type','genealogy','家谱整理',1),
('task_type','photo_narrative','老照片叙事',2),
('task_type','education','教育内容',3),
('task_type','other','其他',9),
-- 审计动作
('action_type','read','读',0),
('action_type','write','写',1),
('action_type','create','创建',2),
('action_type','authorize','授权',3),
('action_type','migrate','迁移',4),
('action_type','rollback','回滚',5),
('action_type','seal','封存',6);

       -- ============================================================
-- 20. 世界网索引卡（一人一卡，只存摘要）
-- ============================================================
CREATE TABLE IF NOT EXISTS world_index_card (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    card_uid              TEXT NOT NULL UNIQUE,
    agent_uid             TEXT NOT NULL UNIQUE,
    public_name           TEXT NOT NULL,
    family_node_id        INTEGER,
    city_code             TEXT,
    country_code          TEXT,
    era                   TEXT,
    relation_category     TEXT,
    ability_summary_json  TEXT,
    contribution_range    TEXT,
    authorization_status  TEXT NOT NULL DEFAULT 'restricted'
                          CHECK (authorization_status IN ('public','restricted','sealed')),
    updated_at            TEXT NOT NULL DEFAULT (datetime('now')),
    created_at            TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid)
);
CREATE INDEX IF NOT EXISTS idx_wic_agent   ON world_index_card(agent_uid);
CREATE INDEX IF NOT EXISTS idx_wic_country ON world_index_card(country_code);
CREATE INDEX IF NOT EXISTS idx_wic_city    ON world_index_card(city_code);
CREATE INDEX IF NOT EXISTS idx_wic_era     ON world_index_card(era);
CREATE INDEX IF NOT EXISTS idx_wic_status  ON world_index_card(authorization_status);


-- ============================================================
-- 21. 世界网索引标签（city / country / era / relation ...）
-- ============================================================
CREATE TABLE IF NOT EXISTS world_index_tag (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    card_uid    TEXT NOT NULL,
    tag_key     TEXT NOT NULL,
    tag_value   TEXT NOT NULL,
    searchable  INTEGER NOT NULL DEFAULT 1 CHECK (searchable IN (0,1)),
    FOREIGN KEY (card_uid) REFERENCES world_index_card(card_uid)
);
CREATE INDEX IF NOT EXISTS idx_wit_card ON world_index_tag(card_uid);
CREATE INDEX IF NOT EXISTS idx_wit_kv   ON world_index_tag(tag_key, tag_value);


-- ============================================================
-- 22. 访问申请（世界网 → 家庭节点）
-- ============================================================
CREATE TABLE IF NOT EXISTS access_request (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    request_uid       TEXT NOT NULL UNIQUE,
    agent_uid         TEXT NOT NULL,
    requester_id      TEXT NOT NULL,
    target_resource   TEXT NOT NULL,
    purpose           TEXT NOT NULL,
    status            TEXT NOT NULL DEFAULT 'pending'
                      CHECK (status IN ('pending','approved','rejected','revoked')),
    approver_chain    TEXT,
    created_at        TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid)
);
CREATE INDEX IF NOT EXISTS idx_ar_agent  ON access_request(agent_uid);
CREATE INDEX IF NOT EXISTS idx_ar_status ON access_request(status);
CREATE INDEX IF NOT EXISTS idx_ar_req    ON access_request(requester_id);


-- ============================================================
-- 23. 撤销记录（卡片 / 授权 / 访问统一撤销留痕）
-- ============================================================
CREATE TABLE IF NOT EXISTS revocation_record (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    revocation_uid    TEXT NOT NULL UNIQUE,
    target_type       TEXT NOT NULL,
    target_uid        TEXT NOT NULL,
    revoked_by        TEXT NOT NULL,
    reason            TEXT,
    effective_at      TEXT NOT NULL,
    audit_id          INTEGER,
    created_at        TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_rev_target ON revocation_record(target_type, target_uid);

-- ============================================================
-- 24. 贡献积分账本
-- ============================================================
CREATE TABLE IF NOT EXISTS contribution_ledger (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_uid             TEXT NOT NULL UNIQUE,
    agent_uid             TEXT NOT NULL,
    domain                TEXT NOT NULL
                          CHECK (domain IN ('family','social','world')),
    contribution_type     TEXT NOT NULL,
    task_value            REAL NOT NULL DEFAULT 0 CHECK (task_value >= 0),
    match_score           REAL NOT NULL DEFAULT 1.0 CHECK (match_score BETWEEN 0 AND 1),
    confidence            REAL NOT NULL DEFAULT 1.0 CHECK (confidence BETWEEN 0 AND 1),
    compliance_coef       REAL NOT NULL DEFAULT 1.0 CHECK (compliance_coef BETWEEN 0 AND 1),
    persistence_factor    REAL NOT NULL DEFAULT 1.0 CHECK (persistence_factor BETWEEN 0 AND 1),
    points                REAL NOT NULL DEFAULT 0,
    status                TEXT NOT NULL DEFAULT 'pending'
                          CHECK (status IN ('pending','confirmed','rejected','rolled_back')),
    beneficiary_id        TEXT,
    evidence_json         TEXT,
    audit_id              INTEGER,
    created_at            TEXT NOT NULL DEFAULT (datetime('now')),
    confirmed_at          TEXT,
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid)
);
CREATE INDEX IF NOT EXISTS idx_cl_agent  ON contribution_ledger(agent_uid);
CREATE INDEX IF NOT EXISTS idx_cl_domain ON contribution_ledger(domain);
CREATE INDEX IF NOT EXISTS idx_cl_status ON contribution_ledger(status);

-- ============================================================
-- 25. 贡献确认
-- ============================================================
CREATE TABLE IF NOT EXISTS contribution_confirmation (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    confirm_uid       TEXT NOT NULL UNIQUE,
    entry_uid         TEXT NOT NULL,
    confirmer_id      TEXT NOT NULL,
    confirmation_type TEXT NOT NULL
                      CHECK (confirmation_type IN ('beneficiary','audit','multi')),
    result            TEXT NOT NULL CHECK (result IN ('pass','reject')),
    note              TEXT,
    created_at        TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (entry_uid) REFERENCES contribution_ledger(entry_uid)
);
CREATE INDEX IF NOT EXISTS idx_cc_entry ON contribution_confirmation(entry_uid);


-- ============================================================
-- 26. 运行载体
-- ============================================================
CREATE TABLE IF NOT EXISTS carrier (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    carrier_uid       TEXT NOT NULL UNIQUE,
    carrier_type      TEXT NOT NULL
                      CHECK (carrier_type IN ('local','cloud','offline','backup')),
    location_desc     TEXT,
    encryption_level  TEXT NOT NULL DEFAULT 'standard'
                      CHECK (encryption_level IN ('none','standard','high')),
    health_status     TEXT NOT NULL DEFAULT 'healthy'
                      CHECK (health_status IN ('healthy','degraded','offline')),
    last_check_at     TEXT,
    created_at        TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ============================================================
-- 27. 多副本
-- ============================================================
CREATE TABLE IF NOT EXISTS backup_replica (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    replica_uid       TEXT NOT NULL UNIQUE,
    agent_uid         TEXT NOT NULL,
    carrier_id        INTEGER NOT NULL,
    replica_type      TEXT NOT NULL
                      CHECK (replica_type IN ('full','incremental','cold')),
    file_hash         TEXT,
    last_verified_at  TEXT,
    status            TEXT NOT NULL DEFAULT 'normal'
                      CHECK (status IN ('normal','corrupted','recovering')),
    created_at        TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid),
    FOREIGN KEY (carrier_id) REFERENCES carrier(id)
);
CREATE INDEX IF NOT EXISTS idx_br_agent ON backup_replica(agent_uid);
CREATE INDEX IF NOT EXISTS idx_br_carrier ON backup_replica(carrier_id);

-- ============================================================
-- 28. 完整性校验
-- ============================================================
CREATE TABLE IF NOT EXISTS integrity_check (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    check_uid     TEXT NOT NULL UNIQUE,
    agent_uid     TEXT NOT NULL,
    replica_uid   TEXT,
    check_type    TEXT NOT NULL
                  CHECK (check_type IN ('hash','signature','structure','full')),
    result        TEXT NOT NULL CHECK (result IN ('pass','fail')),
    detail        TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid)
);
CREATE INDEX IF NOT EXISTS idx_ic_agent ON integrity_check(agent_uid);

-- ============================================================
-- 29. 迁移记录
-- ============================================================
CREATE TABLE IF NOT EXISTS migration_record (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    migration_uid         TEXT NOT NULL UNIQUE,
    agent_uid             TEXT NOT NULL,
    from_carrier_id       INTEGER,
    to_carrier_id         INTEGER NOT NULL,
    integrity_check       TEXT,
    identity_test_result  TEXT,
    status                TEXT NOT NULL DEFAULT 'pending'
                          CHECK (status IN ('pending','success','failed','rolled_back')),
    detail_json           TEXT,
    audit_id              INTEGER,
    created_at            TEXT NOT NULL DEFAULT (datetime('now')),
    completed_at          TEXT,
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid),
    FOREIGN KEY (from_carrier_id) REFERENCES carrier(id),
    FOREIGN KEY (to_carrier_id) REFERENCES carrier(id)
);
CREATE INDEX IF NOT EXISTS idx_mr_agent ON migration_record(agent_uid);

-- ============================================================
-- 30. 生命周期事件
-- ============================================================
CREATE TABLE IF NOT EXISTS lifecycle_event (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    event_uid     TEXT NOT NULL UNIQUE,
    agent_uid     TEXT NOT NULL,
    event_type    TEXT NOT NULL
                  CHECK (event_type IN ('define','iterate','seal','migrate','memorial','terminate','unseal')),
    from_status   TEXT,
    to_status     TEXT,
    operator_id   TEXT,
    detail_json   TEXT,
    audit_id      INTEGER,
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid)
);
CREATE INDEX IF NOT EXISTS idx_le_agent ON lifecycle_event(agent_uid);

-- ============================================================
-- 31. 授权文件
-- ============================================================
CREATE TABLE IF NOT EXISTS authorization_document (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_uid       TEXT NOT NULL UNIQUE,
    agent_uid     TEXT NOT NULL,
    doc_type      TEXT NOT NULL
                  CHECK (doc_type IN ('pre_death','will','ethics_review','resource_agreement')),
    file_uri      TEXT,
    file_hash     TEXT,
    signed_by     TEXT,
    effective_at  TEXT,          -- 生效日（不参与到期判定）
    expires_at    TEXT,          -- 到期日（批处理按这个置 expired；空 = 永不到期）
    status        TEXT NOT NULL DEFAULT 'active'
                  CHECK (status IN ('active','revoked','expired')),
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid)
);
CREATE INDEX IF NOT EXISTS idx_ad_agent ON authorization_document(agent_uid);


-- ============================================================
-- 32. 价值内核（只读约束，参与三检查）
-- ============================================================
CREATE TABLE IF NOT EXISTS value_kernel (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    kernel_uid          TEXT    NOT NULL UNIQUE,
    agent_uid           TEXT    NOT NULL UNIQUE,
    parent_instance_uid TEXT,
    version_no          TEXT    NOT NULL DEFAULT 'v0.1',
    constraints_json    TEXT    NOT NULL,
    status              TEXT    NOT NULL DEFAULT 'sealed'
                        CHECK (status IN ('sealed','active')),
    created_at          TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid)
);
CREATE INDEX IF NOT EXISTS idx_vk_agent ON value_kernel(agent_uid);

-- 价值内核封印：禁止任何 UPDATE / DELETE（只允许创建新内核行）
-- 说明：全项目无 UPDATE value_kernel 的代码路径，故全量禁止不会误伤业务。
--       若确需维护，须显式 DROP TRIGGER 并重算审计链（会留下痕迹）。
CREATE TRIGGER IF NOT EXISTS trg_value_kernel_no_update
BEFORE UPDATE ON value_kernel
BEGIN
    SELECT RAISE(ABORT, 'value_kernel 只读：约束封印后不可修改（如需变更请新建版本）');
END;

CREATE TRIGGER IF NOT EXISTS trg_value_kernel_no_delete
BEFORE DELETE ON value_kernel
BEGIN
    SELECT RAISE(ABORT, 'value_kernel 只读：内核不可删除');
END;


-- ============================================================
-- 34. 智能体经验记录（海马体：成败经验，去重 + 截断）
-- ============================================================
CREATE TABLE IF NOT EXISTS agent_experience (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    run_uid       TEXT    NOT NULL UNIQUE,
    agent_uid     TEXT    NOT NULL,
    goal          TEXT    NOT NULL,
    design_uid    TEXT,
    design_version INTEGER,
    plan_json     TEXT,
    tools_json    TEXT,
    ok            INTEGER NOT NULL CHECK (ok IN (0, 1)),
    result_summary TEXT,
    error_summary TEXT,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid)
);
CREATE INDEX IF NOT EXISTS idx_exp_agent ON agent_experience(agent_uid, created_at);


-- ============================================================
-- 35. 人格档案（已合并进下方 39 号表，避免重复定义与 DROP 自毁）


-- ============================================================
-- 38. 智能体会话（对话历史：可回看、可载入）
-- ============================================================
CREATE TABLE IF NOT EXISTS agent_session (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    session_uid     TEXT    NOT NULL UNIQUE,
    agent_uid       TEXT    NOT NULL,
    title           TEXT    NOT NULL,
    mode            TEXT    NOT NULL DEFAULT 'run'
                    CHECK (mode IN ('plan','run','bio')),
    status          TEXT    NOT NULL DEFAULT 'ok'
                    CHECK (status IN ('ok','fail')),
    summary         TEXT,
    messages_json   TEXT    NOT NULL,
    run_count       INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid)
);
CREATE INDEX IF NOT EXISTS idx_session_agent
    ON agent_session(agent_uid, id DESC);


-- ============================================================
-- 【更新】39. 人格画像 (对应 persona_profile.py)
-- ============================================================
CREATE TABLE IF NOT EXISTS persona_profile (
    id                        INTEGER PRIMARY KEY AUTOINCREMENT,
    persona_uid               TEXT,
    agent_uid                 TEXT NOT NULL UNIQUE,
    vocabulary_pattern        TEXT,
    sentence_pattern          TEXT,
    humor_style               TEXT DEFAULT 'neutral',
    taboo_words               TEXT,
    risk_preference           REAL DEFAULT 0.5,
    rule_vs_relation_weight   REAL DEFAULT 0.5,
    -- 文档 §13 要求的画像字段（与 persona.py 对应）
    traits_json               TEXT,
    style                     TEXT,
    taboo                     TEXT,
    values_summary            TEXT,
    voice_note                TEXT,
    version_no                INTEGER DEFAULT 1,
    created_at                TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at                TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid)
);


-- ============================================================
-- 【最新覆盖】智能体能力设计
-- ============================================================
CREATE TABLE IF NOT EXISTS agent_design (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    design_uid        TEXT    NOT NULL UNIQUE,
    agent_uid         TEXT    NOT NULL UNIQUE,
    display_name      TEXT,
    abilities_json    TEXT    NOT NULL,
    principles        TEXT,
    fingerprint       TEXT    NOT NULL,
    version_no        INTEGER NOT NULL DEFAULT 1,
    created_at        TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at        TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid)
);


CREATE TABLE IF NOT EXISTS agent_pack (
    id INTEGER PRIMARY KEY AUTOINCREMENT, pack_uid TEXT NOT NULL UNIQUE,
    agent_uid TEXT NOT NULL, version_no TEXT NOT NULL DEFAULT 'v1.0',
    content_hash TEXT NOT NULL, manifest_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    -- 文档 §17：安装到目标主体所需（能力取并集）
    to_agent_uid TEXT, package_id TEXT, version INTEGER DEFAULT 1,
    source_agent TEXT, abilities_json TEXT, knowledge_json TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS pack_registry (
    id INTEGER PRIMARY KEY AUTOINCREMENT, registry_uid TEXT NOT NULL UNIQUE,
    pack_uid TEXT NOT NULL, from_agent_uid TEXT NOT NULL, to_agent_uid TEXT,
    action_type TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'exported',
    -- 文档 §17.1 要求的登记簿字段（能力包身份 / 文件哈希 / 安装计数）
    package_id TEXT, version INTEGER DEFAULT 1, tags TEXT, note TEXT,
    name TEXT, source_agent TEXT,
    file_path TEXT, file_sha256 TEXT,
    abilities_json TEXT, knowledge_json TEXT,
    install_count INTEGER NOT NULL DEFAULT 0,
    first_seen_at TEXT,
    last_seen_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 跨进程信号（UI / CLI / API 之间接力，带 TTL）
CREATE TABLE IF NOT EXISTS agent_signal (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    signal_uid    TEXT    NOT NULL UNIQUE,
    agent_uid     TEXT    NOT NULL,
    from_uid      TEXT    NOT NULL,
    to_uid        TEXT,
    signal        TEXT    NOT NULL,
    payload_json  TEXT,
    ttl_seconds   INTEGER NOT NULL DEFAULT 300,
    state         TEXT    NOT NULL DEFAULT 'pending'
                  CHECK (state IN ('pending','consumed','expired')),
    created_at    TEXT    NOT NULL DEFAULT (datetime('now')),
    expires_at    TEXT    NOT NULL,
    consumed_at   TEXT,
    FOREIGN KEY (agent_uid) REFERENCES person_subject(agent_uid)
);
CREATE INDEX IF NOT EXISTS idx_signal_inbox
    ON agent_signal(agent_uid, state, expires_at);
