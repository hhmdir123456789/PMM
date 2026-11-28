# PMM · 个人记忆体（Personal Memory Model）

> 把一个人的**身份、记忆、关系、人格与价值**封成可运行、可验证、可传承的本地智能体。

**Python 3.10+ · SQLite · PySide6 · FastAPI · 纯本地优先 · 零云端依赖**

**仓库**：https://github.com/hhmdir123456789/PMM · **发行包**：https://github.com/hhmdir123456789/PMM/releases/tag/v1.0.0

[![下载 exe](https://img.shields.io/badge/%E4%B8%8B%E8%BD%BD_PMM.exe-79.4_MB-2ea44f?style=for-the-badge)](https://github.com/hhmdir123456789/PMM/releases/latest)
[![License](https://img.shields.io/badge/license-MIT_OR_Apache--2.0-blue?style=for-the-badge)](LICENSE)
[![Self-checks](https://img.shields.io/badge/self--checks-34%2F34-success?style=for-the-badge)](docs/launch/)
[![Platform](https://img.shields.io/badge/platform-Windows_x64-lightgrey?style=for-the-badge)]()

> **⬇ 免安装版**：下载 [`PMM-win64-v1.0.0.zip`](https://github.com/hhmdir123456789/PMM/releases/latest)（79.4 MB）→ 解压 → 双击 `PMM.exe`。
> 首次启动约 10 秒，数据落在 exe 同目录的 `pmm.db`。


> English: [docs/README.en.md](docs/README.en.md) · 发布素材（帖子/视频脚本/合规）: [docs/launch/](docs/launch/)

- 58 个 Python 模块 / 19,307 行
- 39 张逻辑表（检索初始化后物理 45 张，含 6 张 FTS5 影子表）
- 87 个 `api.py` 业务函数，36 个 HTTP 路由（含 GET / 项目主页），70 个 CLI 子命令，12 个智能体工具
- 40 个模块带自检入口，其中 34 个可无人值守直接跑，**34/34 通过**

---

## 一、它承诺什么，不承诺什么

| 承诺 | 落点 |
|---|---|
| 数据只在本机 | 全部落 `pmm.db` + `media/`，无外部服务依赖 |
| 写操作可追溯 | 链式哈希审计，改一条就会被 `audit verify` 定位 |
| 底线不可绕过 | 价值内核在**数据库层**禁止 UPDATE/DELETE（触发器） |
| 发布前必过三检查 | 签名 / 价值 / 合规，任一失败即 `rejected` |
| 传承资产防替换 | 能力包带 `payload_sha256` 与文件哈希，篡改即拒 |

| 不承诺 | 原因 |
|---|---|
| 意识复活 | 这是价值与信息的延续，不是人格复制 |
| 加密保险箱 | 主密码是本地闸门，数据库本身未加密（见「安全模型」） |
| 替代法律文件 | 授权文件是工程级登记与校验，不具法律效力 |

---

## 二、核心概念

| 概念 | 说明 | 落点 |
|---|---|---|
| 主体 | 一个人，永久编号 `PMM-xxxxxxxxxxxx` | `person_subject` |
| 实例 | 每个主体三类实例：本体 `-ID01` / 创造 `-C01` / 价值内核 `-V01` | `agent_instance` |
| 价值内核 | 只读约束层，三检查与规划器的最高裁判；封印后**不可改、不可删**（换版见已知限制） | `value_kernel` + 触发器 |
| 人格画像 | 性格 / 语体 / 禁忌 / 价值观 / 声音，编号 `PER-xxxxxxxxxxxx` | `persona_profile` |
| 能力设计 | 一人一份，能力→工具派生，改一次版本 +1、指纹变化 | `agent_design` |
| 等级 | 运行等级 `L0–L3` + 永生等级 `E0–E3` | `level_status` |
| 能力包 | `.pmmpack.zip`，能力可叠加、人格默认不移植、价值内核永不打包 | `agent_pack` / `pack_registry` |
| 信号 | 跨进程短消息（handoff / request / alert），带 TTL | `agent_signal` |

**永生等级语义**：E0 起点（智能体已生成）→ E1 传承（家人可继承查阅）→ E2 代理（授权范围内代答）→ E3 延续（长期运行，需伦理审查 + 传承人）。

---

## 三、快速开始

### 方式 A：Windows 一键安装（推荐）

```bat
双击 install.bat
```

它会依次完成：找 Python 3.10+ → 建 `.venv` → 装依赖 → 若无 `pmm.db` 则载入示例数据。
完成后双击 `run.bat` 启动桌面端，或 `run_api.bat` 启动 Web API。

### 方式 B：直接下载 exe（给不想装 Python 的人）

发行包 `PMM-win64-v1.0.0.zip` 解压后双击 `PMM.exe`：

- 单文件、免安装，首次启动约 10 秒（要先自解压）
- 数据落在 **exe 同目录** 的 `pmm.db`（复制即备份，删除即重置）
- 自带示例数据；不含 CAD 导入与语音朗读（这两项需要源码版）

### 方式 C：手动（开发者）

```powershell
python -m venv venv
.\venv\Scripts\activate
pip install -r requirements.txt
python main.py init          # 注意是子命令，不是 --init
```

可选依赖：`openai`（接本地 Ollama 增强生成）、`ChatTTS torch soundfile`（语音合成，**懒加载**，不影响启动）。

建库位置固定为项目目录下的 `pmm.db`（可用 `PMM_DB_PATH` 覆盖），与当前工作目录无关。

### 启动三端

```powershell
python ui_main.py            # 桌面端（未设密码时要求设置；已设则要求解锁）
python cli.py --help         # 命令行（21 个命令组）
python web_api.py            # 主页 http://127.0.0.1:8000/ · 文档 /docs
```

### 打开就有故事：示例数据 `demo.db`

`demo.db` 是一个可以直接看、可以改的完整示例：

| 内容 | 数量 |
|---|---|
| 家庭 / 成员 | 张氏家族 · 张建国（1938–2024）、李秀兰、张伟、张小满 |
| 记忆 | 20 条（含 1990 全家福、1998 抗洪、2015 学微信） |
| 关系 | 9 条（夫妻 / 父子 / 祖孙） |
| 人格 | 3 份（性格、语体、禁忌、价值观、声音） |
| 其他 | 能力设计 2 份、授权 2 份、载体 2 个、迁移 1 次、创作 2 篇、贡献 1 笔、信号 2 条 |

重新生成：

```powershell
python tools\seed_demo.py            # 覆盖 demo.db
python tools\seed_demo.py my.db      # 指定输出
```

拿到 `demo.db` 后有两种用法：设 `PMM_DB_PATH=demo.db`，或直接复制成 `pmm.db`（`install.bat` 就是这么做的）。

### 界面自检 / 截图（无弹窗，可自动化）

```powershell
python ui_main.py --selfcheck
python ui_main.py --screenshot shot.png
python ui_main.py --tab 6 --goal "老照片怎么整理" --bio --screenshot bio.png
```

`--tab` 序号：0 记忆 / 1 授权 / 2 迁移·载体 / 3 审计 / 4 知识库 / 5 能力包 / 6 智能体。

---

## 四、安全模型

| 机制 | 实现 | 验证方式 |
|---|---|---|
| 本地主密码 | PBKDF2-HMAC-SHA256，20 万次迭代，16 字节随机盐，常数时间比较 | 首次启动设置；输错 5 次锁 30 秒，之后翻倍，上限 1 小时 |
| 审计链 | 每条记录含 `prev_hash → current_hash` | `python cli.py audit verify`；改 actor / 改哈希 / 改内容 / 删中间记录**都会被定位** |
| 价值内核封印 | 数据库 `BEFORE UPDATE` / `BEFORE DELETE` 触发器 | 任何 `UPDATE/DELETE value_kernel` 都被拒绝 |
| 能力包校验 | `payload_sha256` + 文件 SHA256 | 改 payload 或改哈希都会被 `inspect_pack` 拒绝 |
| API 令牌（可选） | 设 `PMM_API_TOKEN` 后要求 `X-PMM-Token` | 不设则保持开放，避免打断已有脚本 |

### 边界（如实说明）

1. **主密码不加密数据库**。能读磁盘的人可以直接读 `pmm.db`，也能删掉 `data/pmm_auth.json` 重置。
2. **CLI 不经过主密码闸门**（便于脚本化）。要收紧需要另做设计。
3. **审计链无密钥**。能执行任意 SQL 的人可以改数据后重算整条链。
4. **触发器可被 `DROP TRIGGER`**。它挡的是误操作与应用层 bug，不是有库写权限的攻击者。
5. 忘记主密码：删除 `data/pmm_auth.json` 后重新启动即可重设，记忆库不受影响。

---

## 五、记忆与检索

**记忆类型**：`episodic` / `semantic` / `procedural` / `emotional` / `value`。
**重要性**：`importance` 0–10，默认按类型给基线（value 9 / emotional 7 / episodic 5 / semantic 4 / procedural 3），可人工调整。

**三级检索**（`retrieval.py`）：FTS5 `bm25`（trigram，支持中文子串）→ `LIKE` 兜底 → 字符 n-gram 向量相似度。

**精准上下文注入**（`context.py`）——只把少量、真正相关的记忆拼进提示词，而不是全量投喂：

| 规则 | 值 |
|---|---|
| 最多注入 | 3 条 |
| 重要性阈值 | **自适应**：候选的 75 分位，夹在 `[3, 7]` |
| 最强相关 | 最相关的那一条**无条件保留**（即使重要性低于阈值） |
| 保底 | 阈值内无候选时仍给 1 条，标记 `fallback=True` |
| 字符预算 | 1200 字，超预算**如实返回丢弃条数** |

> 阈值不写死绝对值的原因：importance 来自类型基线，若写死「≥6」，只有 episodic 的主体（基线 5）会一条都注入不进去。

典型返回：

```python
ctx = build_injection(conn, agent_uid, "全家福 春节")
ctx["text"]        # 可直接拼进 system prompt
ctx["items"]       # 每条含 memory_uid / importance / score
ctx["threshold"]   # 本次实际阈值
ctx["dropped"]     # 被过滤/超预算的条数
```

---

## 六、创造力与四道检查

```powershell
python cli.py creative run --agent PMM-xxx --type family_story            # 生成
python cli.py creative run --agent PMM-xxx --type family_story --publish  # 生成并发布（发布即记分）
python cli.py creative publish --agent PMM-xxx --output OUT-xxx           # 人工发布
python cli.py creative run --agent PMM-xxx --topic "小满想借钱赌博"           # 命中禁忌 → 生成前拒绝
```

- 生成上下文 = 人格（性格/语体/价值观）+ 知识命中 + 近期对话全文 + **精准记忆注入**
- 四道检查：`signature`（禁忌/标注）、`value`（红线 + 内核约束）、`compliance`（隐私/冒充）、`attribution`（引用的记忆编号必须来自本次注入）
- 任一失败 → 任务 `rejected`、输出 `unpublished`；人工可复核放行（需承担责任）
- 生成物带固定标记，便于审计识别

**主题与拒绝**：创作可带 `topic`（一个问题或主题），检索按主题走；
如果主题本身命中人格禁忌，系统**在生成前就拒绝**——不产生内容、只写一条 `blocked` 审计。
可用 `python tools/demo_refusal.py` 复现（含「正常主题照常生成」的对照组）。

---

## 七、授权文件、死亡与封存

```powershell
python cli.py authorization add --agent PMM-xxx --type will --signed-by 张三
python cli.py authorization verify --doc AD-xxx
python cli.py authorization expire --agent PMM-xxx --apply
python cli.py death mark --agent PMM-xxx
python cli.py seal --agent PMM-xxx --reason 异地归档
python cli.py unseal --agent PMM-xxx
```

- 授权文件类型：`pre_death`（生前预嘱）/ `will`（遗嘱）/ `ethics_review`（伦理审查）/ `resource_agreement`（资源协议）
- 死亡标记只改 `id_status → memorial`，不自动封存、不改等级
- 封存期间拒绝迁移

---

## 八、载体、副本、迁移、连续性

```powershell
python cli.py carrier add --type local --location D:\PMM --encryption standard
python cli.py replica create --agent PMM-xxx --carrier 1 --type full
python cli.py migrate --agent PMM-xxx --to 2
python cli.py migrate --agent PMM-xxx --rollback-last
python cli.py continuity --agent PMM-xxx
```

- 迁移前置：目标载体必须有 `normal` 副本且 SHA256 校验通过
- 迁移后跑五项连续性：身份 / 记忆 / 关系 / 审计 / 等级，全过才切换
- 失败不切载体（`migration_record.status='failed'`）
- 副本锚定「创建前审计链头」，普通审计写入不会让副本失效

---

## 九、能力包（打包 / 安装 / 永久登记簿）

```powershell
python cli.py agent pack --agent PMM-xxx --out zhangsan.pmmpack.zip
python cli.py agent inspect --pack zhangsan.pmmpack.zip
python cli.py agent install --agent PMM-yyy --pack zhangsan.pmmpack.zip
python cli.py agent uninstall --pack APK-xxx
python cli.py agent registry --tag 家族 --state installed
python cli.py agent mark --pack PKG-xxx --tags "家族,核心" --note "永久保留"
```

- 包 = `manifest.json` + `payload.json`，`payload_sha256` 校验，篡改即拒
- 安装：能力取**并集**；知识写入 `addon_<包ID>.txt`（命名空间隔离）；人格默认不移植
- 卸载：只移除导入知识，**能力保留**
- 登记簿 `pack_registry` 只增不删：文件哈希、安装次数、首末次见到、标签、备注

---

## 十、跨进程信号

与进程内 `EventBus`（仿生器官）分工：EventBus 管一次运行内的器官事件；`agent_signal` 落库、带 TTL，供 **UI / CLI / API** 三个进程接力。

```powershell
# 投递（--to 省略则广播）
python cli.py signal send --agent PMM-xxx --from cli --to ui `
  --signal handoff --payload "{\"task\":\"导出家族故事\"}" --ttl 300

# 读取 / 读取并消费
python cli.py signal read --agent PMM-xxx --reader ui
python cli.py signal read --agent PMM-xxx --reader ui --consume
```

```http
POST /signal/{agent_uid}?signal=handoff&from=api&to=ui&ttl=300&payload=%7B%7D
GET  /signal/{agent_uid}?reader=ui&consume=true
```

界面：底部状态栏「信号 N」角标 + 操作菜单「读取信号」。
TTL 默认 300 秒，上限 7 天；读取时自动把过期信号置为 `expired`；投递与消费都写审计。

---

## 十·补 并发写入（单写队列）

Web API 是线程池并发，多个写请求同时进来会争抢 SQLite 写锁；usy_timeout=5s 用尽后直接报 database is locked。

write_queue.py 把 18 个写端点收进**一个后台线程**串行执行：

`
请求线程 ──submit(fn)──▶ 队列 ──▶ 写线程: BEGIN IMMEDIATE → fn(conn) → commit / rollback
                                   └── Future 回传结果与异常
`

- **不拆事务**：业务写入与 udit.log 仍在同一事务里，要么一起成功、要么一起回滚
- **可观测**：write_queue.stats() 给出排队数、已处理、失败数、最后一条错误
- **可关闭**：shutdown() 排空后退出；在写线程内部再次 submit 会内联执行，避免自锁

> 边界：本队列只管**进程内**。UI 与 API 同时开时，跨进程串行仍由 SQLite 文件锁完成。

---

## 十一、数据模型（39 张逻辑表）

| 域 | 表 |
|---|---|
| 身份与家庭 | `family_node` `person_subject` `agent_instance` `agent_design` `agent_pack` `pack_registry` |
| 记忆与关系 | `memory_item` `memory_media` `timeline_event` `person_relation`（+ `memory_fts` 虚表） |
| 价值与人格 | `value_kernel` `persona_profile` `agent_experience` `agent_session` `agent_signal` |
| 创造力 | `creative_agent` `creative_task` `creative_output` |
| 授权与生命周期 | `authorization_document` `access_policy` `lifecycle_event` `revocation_record` |
| 载体与迁移 | `carrier` `backup_replica` `migration_record` `integrity_check` |
| 贡献与等级 | `contribution_ledger` `contribution_confirmation` `level_status` `ability_score` |
| 世界网与知识 | `world_index_card` `world_index_tag` `access_request` `dict_enum` |
| CAD / 空间 | `cad_asset` `cad_entity_index` `spatial_instance_map` `format_conversion_log` |
| 审计 | `audit_log` |

> 检索初始化后会额外出现 6 张 FTS5 影子表（`memory_fts_*`），物理表数变为 45。

---

## 十二、目录结构

```text
MY_PMM/
├── main.py                # 建库 / 演示 / 3D 拾取（init, demo, pick, ingest-cad）
├── ui_main.py             # PySide6 桌面端（三栏：导航 / 内容 / 详情）
├── cli.py                 # 命令行（21 组 / 70 子命令）
├── web_api.py             # FastAPI（36 路由，/ 主页 · /docs 文档）
├── api.py                 # 业务 API 层（87 个函数，权限闸门在此）
├── db.py                  # 连接 / 建库 / 列迁移 / 触发器补装
├── schema.sql             # 39 张逻辑表 + 索引 + 触发器
│
├── core.py                # 主体 / 记忆 / 关系 / 策略
├── retrieval.py           # FTS5 → LIKE → 向量 三级检索
├── context.py             # 精准上下文注入（自适应阈值）
├── knowledge.py           # 硬编码知识层（data/assist/*.txt）
├── creative_agent.py      # 生成（模板 / LLM）
├── creative_check.py      # 三检查 + 发布
├── persona.py             # 人格画像（persona_profile.py 为同名兼容副本）
├── value_kernel.py        # 价值内核（只读，无 update/delete 接口）
├── agent_design.py        # 能力设计（能力 → 工具派生）
├── planner.py / tools.py  # 规则规划 + 工具注册表（12 个）
├── bionic.py / event_bus.py  # 仿生六器官 + 进程内事件总线
├── signals.py             # 跨进程信号
├── sessions.py / learning.py / growth.py  # 会话 / 经验 / 成长
├── legacy.py / migration.py / eternity.py / level_gate.py  # 授权 / 迁移 / 永生报告 / 等级闸门
├── pack.py / agent_pack.py   # 能力包（zip 实现 / 登记簿实现）
├── attribution.py         # 生成溯源（第四道检查）
├── write_queue.py         # 单写队列（并发安全）
├── audit.py / auth_utils.py / backup_utils.py  # 审计链 / 主密码 / 备份
├── selfcheck_all.py       # 一键跑遍 34 个无人值守自检
├── install.bat / run.bat / run_api.bat   # Windows 一键安装与启动
├── requirements.txt       # 运行依赖
├── paths.py               # 源码/打包双模式路径
├── demo.db                # 示例数据（张建国一家）
├── tools/                 # seed_demo.py（造数据）/ build_exe.py（打包）
├── dist/ release/         # 打包产物与发行包
├── index.html             # 项目主页（零依赖静态页，也可 GET / 访问）
│
├── data/                  # 主密码凭据 + 知识语料（见 data/README.md）
├── media/  outputs/  backups/
└── docs/                  # 设计文档（索引见 docs/README.md）
    ├── AGENT_DESIGN.md    # 分层、生命周期、工具表
    └── FEATURES.md        # 功能清单（部分数字已过期，以本 README 为准）
```

---

## 十三、环境变量

| 变量 | 作用 | 默认 |
|---|---|---|
| `PMM_DB_PATH` | 数据库路径 | 项目目录 `pmm.db` |
| `PMM_MEDIA_DIR` | 媒体目录 | `media/` |
| `PMM_ASSIST_DIR` | 知识语料目录 | `data/assist/` |
| `PMM_AUTH_PATH` | 主密码凭据文件 | `data/pmm_auth.json` |
| `PMM_API_TOKEN` | 设置后启用 API 令牌鉴权 | 空（不启用） |
| `PMM_LLM` | `local`（规则草稿）/ `ollama` | `local` |
| `PMM_LLM_MODEL` / `PMM_OLLAMA_URL` / `PMM_LLM_TIMEOUT` | Ollama 配置 | — |
| `PMM_USE_LLM` | `llm_client` 的开关（`true` 才调模型） | `false` |
| `CHIMERA_LIB` | Chimera 3D 引擎 DLL 路径 | 项目目录 |

---

## 十四、CLI 命令总览

```
family person memory relation policy creative level carrier replica migrate
continuity seal unseal migration lifecycle authorization death agent knowledge
signal audit
```

常用示例：

```powershell
python cli.py family create --name 张氏家族 --region CN-4403
python cli.py person create --name 张三 --family 1 --gender 男 --birth 1978-03-12
python cli.py memory add --agent PMM-xxx --title 1996年搬家 --type episodic
python cli.py memory attach --agent PMM-xxx --memory MEM-xxx --file photo.jpg --type photo
python cli.py agent design --agent PMM-xxx --abilities memory,creative,legacy --principles "家庭优先"
python cli.py agent plan --agent PMM-xxx --goal "帮我找全家福，并生成一份家谱"
python cli.py agent bio  --agent PMM-xxx --goal "老照片怎么整理"
python cli.py agent legacy --agent PMM-xxx          # 永生报告
python cli.py knowledge search --query "遗嘱"
python cli.py audit verify
```

---

## 十五、HTTP API（36 路由）

| 域 | 端点 |
|---|---|
| 系统 | `GET /health` `POST /init` `GET /read_output/{output_uid}` |
| 家庭 / 主体 | `POST /family` `POST /person` `GET /person/{uid}` |
| 记忆 / 关系 / 策略 | `POST|GET /memory/{uid}` `POST|GET /relation/{uid}` `POST /policy/{uid}` `DELETE /policy/{uid}/{policy_uid}` |
| 灵魂 | `GET /kernel/{uid}` `GET|POST /persona/{uid}` `GET /design/catalog` `GET|POST /design/{uid}` |
| 创造力 | `POST /creative/{uid}/run` |
| 等级 / 世界网 | `POST /level/{uid}` `POST /world/{uid}/publish` `GET /world/search` |
| 贡献 | `POST /contribution/{uid}` `GET /contribution/{uid}/summary` `POST /contribution/entry/{entry_uid}/confirm` |
| 能力包 | `POST /pack/{uid}` `GET /pack/{uid}/list` `POST /pack/{pack_uid}/transfer` `GET /pack/{pack_uid}/verify` |
| 经验 | `POST|GET /experience/{uid}` |
| 迁移 | `POST /migration/{uid}` |
| 信号 | `POST|GET /signal/{uid}` |
| 审计 | `GET /audit/verify` |

调用约定：

- `X-Requester` 头必填，且必须是操作者自己的 `agent_uid`（跨主体一律 403）
- 设了 `PMM_API_TOKEN` 时还要带 `X-PMM-Token`
- 贡献分走 `pending → confirmed` 两段：未确认前 `summary` 恒为 0

```powershell
$h = @{ "X-Requester" = "PMM-xxx" }
Invoke-RestMethod "http://127.0.0.1:8000/memory/PMM-xxx" -Headers $h | ConvertTo-Json
```

---

## 十六、自检与验证

```powershell
# 模块自检（40 个模块带自检；下列 34 个可无人值守直接跑，全部通过）
python db.py
python core.py
python context.py
python signals.py
python pack.py            # 能力包 24 项：打包/安装/幂等/卸载/登记簿
python bionic.py          # 仿生六器官 23 项
python eternity.py
python attribution.py      # 溯源三态用例
python write_queue.py      # 并发自增 / 异常回传 / 失败回滚

# 需要各自启动方式的入口
python main.py init       # 建库
python ui_main.py --selfcheck
python web_api.py         # 起服务后访问 /health

# 端到端演示
python demo_ultimate.py   # 6 阶段全链路：创建 → 记忆 → 生成 → 贡献 → 迁移 → 传承
python demo_full.py       # 精简版闭环
```

一键跑遍（自动跳过 GUI / 服务 / 演示入口）：

```powershell
python selfcheck_all.py            # 34 个可无人值守自检
python selfcheck_all.py --list     # 只列清单
python selfcheck_all.py db core    # 只跑指定模块
```

当前基线：**34/34 无人值守自检通过，`demo_ultimate` 通过，`ui_main --selfcheck` rc=0，审计链 `ok`**。

---

## 十六·补 打包 exe（PyInstaller）

```powershell
pip install pyinstaller
python tools\build_exe.py            # 正式版（无控制台）→ dist\PMM.exe
python tools\build_exe.py --console  # 排错版（有控制台，能看到 traceback）
```

**打包内容**：`schema.sql`、`data/assist`、`assets`、`index.html`、`docs`、`demo.db`、`README.md`。

**明确不打包**：

| 不打进去 | 原因 |
|---|---|
| `data/pmm_auth.json` | 主密码凭据，绝不能进公开包 |
| `ChatTTS` / `torch` / `soundfile` | 语音是懒加载，不带也能启动 |
| `openai` | LLM 增强可选；`llm_client` 已改为函数内导入 |
| `cad_bridge` / `rust_dxf_parser` | CAD 导入只在 `main.py` 命令行用，11 MB 的 `.pyd` 不值得进包 |

**路径处理**：`paths.py` 区分两个根——`APP_DIR`（可写，源码时是项目目录、打包时是 exe 目录）与 `BUNDLE_DIR`（只读资源，打包时是解压目录）。首次运行会把 `data/`、`assets/` 铺到 exe 旁边，创建 `outputs/`、`media/`、`backups/`，并在没有 `pmm.db` 时复制 `demo.db`。

**实测结果**（干净目录、只放一个 exe）：

| 检查 | 结果 |
|---|---|
| `PMM.exe --selfcheck` | exit=0，9 秒 |
| `PMM.exe --screenshot shot.png` | 172 KB，界面正常，示例数据完整 |
| 数据位置 | `pmm.db` 落在 exe 同目录，非临时目录 |
| 凭据泄露 | 包内与运行目录均无 `pmm_auth.json` |
| 首次运行 | 自动载入张建国一家，直接可看 |

> ⚠️ `.bat` 文件必须用 **CRLF** 换行。用 LF 写会在 cmd 里被拆成碎片命令（实测报 `'evel' is not recognized`）。

**发布包**：`release/PMM-win64-v1.0.0.zip`（`PMM.exe` + `使用说明.txt` + `README.md`，约 79 MB）。
上传网盘后，把链接放到 README 顶部即可。

---

## 十七、已知限制

1. **主密码是本地闸门，不是数据库加密**；CLI 不经过闸门。
2. **审计链无密钥**，有库写权限者可重算；价值内核触发器也可被 `DROP TRIGGER`。
3. **价值内核"换版本"尚不可行**：`agent_uid UNIQUE` 使得同一主体无法插入 v2，需手工迁移。
4. **两套能力包实现并存**：HTTP 走「登记簿 + manifest 哈希」，CLI/UI 走「zip + payload 哈希」，"包"的唯一标识尚未统一。
5. **`persona.py` 与 `persona_profile.py` 是两份相同实现**（历史遗留），尚未合并。
6. **规划是关键词规则 + 经验降级**；向量检索是字符 n-gram 特征哈希，不是神经网络 embedding。
7. **LLM 默认离线模板**；`ollama` 需本机已有模型；未接云端 API。
8. **E3 的"长期运行"与伦理委员会流程**仍是状态/文件级，没有真正的常驻进程与评审流程。
9. 项目**没有 git 历史**；能力包需命令行安装。
10. **写队列只覆盖进程内**：UI 与 API 同时写仍由 SQLite 文件锁串行。
11. **溯源只认编号**：抓不到「编号真、事实被改写」的语义漂移。
12. **打包版仅 Windows x64**：首次启动约 10 秒；不含 CAD 导入与语音朗读。
13. **`install.bat` 需要联网**装依赖；国内可改用章节里给出的清华镜像命令。
14. `docs/FEATURES.md` 中「88 个 CLI 子命令」「`main.py --init`」已过期，以本 README 为准。

---

## 十八、路线图

- [ ] 统一能力包实现与"包"的唯一标识（`package_id` vs `pack_uid`）
- [ ] 合并 `persona.py` / `persona_profile.py`，补 `PER-` 编号的版本迁移
- [ ] 把信号接入工具注册表，让智能体在规划阶段就能发 handoff
- [ ] 价值内核版本化（去 `agent_uid UNIQUE`，允许 v2 并追溯旧版）
- [ ] 数据库加密（SQLCipher），让主密码真正"锁住数据"
- [ ] PMM 作为 MCP Server 暴露只读工具（`memory.search` / `value_kernel.show`）
- [ ] 生成层与规划层接 LLM（可插拔，保留三检查与标记）
- [ ] E3 常驻运行 + 伦理审查流程
- [ ] 向量检索升级（本地 embedding），保留 FTS 做精确召回

---

## 二十、许可证

**双许可，MIT 为主**：你可以任选其一

| 许可证 | 文件 | 适合谁 |
|---|---|---|
| **MIT（推荐）** | [`LICENSE`](LICENSE) | 绝大多数使用者：最短、最宽松，商用/闭源分发都可以 |
| Apache-2.0 | [`LICENSE-APACHE`](LICENSE-APACHE) | 需要明确**专利授权**条款的企业法务审查 |

```
SPDX-License-Identifier: MIT OR Apache-2.0
```

Copyright (c) 2026 PMM contributors.

---

## 十九、变更记录（2026-11-28）

| 批次 | 内容 |
|---|---|
| batch1 | `tts_engine` 改懒加载（UI 启动不再联网下载模型）；`agent_pack.verify_pack` 改为真实哈希校验；`pack.py` 登记簿列自适应 |
| batch2 | 备份改绝对路径 + 回读校验；`schema.sql` 去掉人格表自毁 DROP；新增贡献确认路由 |
| batch3 | 价值内核加 `BEFORE UPDATE/DELETE` 触发器（新库 + 老库自动补装） |
| batch4 | 按文档补齐人格字段（traits/style/taboo/values/voice）与登记簿字段（文件哈希、安装次数等） |
| batch5 | 全新库补齐 `agent_pack` 安装所需列；修复 `install_pack` 缺失必填列（安装功能此前从未成功） |
| batch6 | 本地主密码（PBKDF2 + 锁定 + 旧凭据升级）；可选 API 令牌 |
| batch7 | 精准上下文注入（`context.py` + `importance`）；跨进程信号（`signals.py` + `agent_signal`） |
| batch7b | 注入阈值改为自适应（75 分位 + 地板 + 最强相关 bypass + 保底） |
| batch8 | 人格 `PER-` 身份编号 + `get_persona_or_none`；修复 3 个模块自检；`EXPECTED_TABLES` 39 |
| batch9 | 新增 `selfcheck_all.py`（34 项一键自检）；README / docs/README / data/README 全面重写 |
| batch10 | `attribution.py`：注入打 `[MEM-编号]` 标签，第四道溯源检查（编造编号即拒发） |
| batch11 | `write_queue.py`：18 个写端点走单写队列（事务不拆、带超时与统计） |
| batch12 | `paths.py`：源码/打包双模式路径，修复单文件 exe 数据写入临时目录；控制台编码容错 |
| batch13 | `install.bat` / `run.bat` / `run_api.bat` / `requirements.txt`；`demo.db` 示例数据；PyInstaller 单文件 exe |
| batch14 | 创作支持 `topic`；**输入级禁忌拒绝**（生成前拦截）；修 `[MEM-MEM-]` 双前缀；补英文 README 与发布素材 |

修复前的审计报告与逐项证据见仓库外的 `pmm-audit/REPORT.md`、`pmm-audit/FIXES.md`（如已保留）。
