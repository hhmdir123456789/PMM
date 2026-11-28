# 黑客松 / 学术合作 摘要

## 项目名

**PMM：面向家族记忆传承的本地优先、可审计智能体系统**
（PMM: A Local-First, Auditable Agent System for Intergenerational Memory Preservation）

## 一句话

在单机上把一个人的记忆、关系、人格与价值观组织成可检索、可验证、可继承的智能体，
并给出"发布前四道检查 + 输入级拒绝 + 链式哈希审计"的完整治理闭环。

---

## 摘要（中文，约 500 字）

现有个人记忆工具（相册、笔记、录音）只做**存档**，不做**治理**：无法回答"这段内容是本人说的还是模型编的"，
也无法约束"什么话不该替逝者说"。大模型进入这一场景后，风险从"存不下"变成"说得像"。

PMM 的贡献是把**治理**做成基础设施：

1. **四道检查**：签名（人格禁忌）、价值（红线与封印约束）、合规（隐私/冒充）、
   溯源（引用的记忆编号必须来自本次注入）。任一失败即拒绝发布。
2. **输入级拒绝**：请求本身触碰禁忌时，系统不生成、不落盘，仅写审计记录。
   相比"生成后过滤"，它避免了敏感内容先被生成再被删除。
3. **价值内核的数据库级封印**：以 `BEFORE UPDATE/DELETE` 触发器保证约束不可被任何接口改写，
   把"对齐"从提示词层面下沉到数据层面。
4. **链式哈希审计**：每次写入携带 `prev_hash → current_hash`，可定位四类篡改
   （改操作者、改哈希、改载荷、删中间记录）。
5. **可继承资产**：能力包以 `payload_sha256` 校验，能力取并集、人格默认不移植、
   价值内核永不打包——把"可移植"与"不可移植"切开。

系统为单机 Python + SQLite（WAL）实现，默认离线模板生成，可选本地 Ollama；
提供 PySide6 桌面端、CLI（70 子命令）与 HTTP API（36 路由）。
58 个模块、约 1.9 万行，34/34 模块自检通过；单文件 Windows 分发包已在干净环境验证。

**评价方式建议**：不看生成文采，看三件事——
(1) 越界请求是否在生成前被拒；
(2) 篡改后能否定位；
(3) 换一台机器安装后，示例数据能否直接跑通。

---

## Abstract (English, ~200 words)

Personal memory tools archive; they do not govern. Once generative models enter the loop,
the risk shifts from "cannot store" to "sounds right but is fabricated", and from
"no policy" to "the model speaks for the deceased".

PMM addresses governance as infrastructure, not prompt engineering:

1. **Four pre-publish checks** — signature (persona taboos), value (red lines and sealed
   constraints), compliance (privacy/impersonation), attribution (cited memory IDs must come
   from the injected context). Any failure rejects the content.
2. **Input-level refusal** — if the request itself contains a taboo, nothing is generated,
   nothing is written to disk; only a `blocked` audit record remains.
3. **Database-level sealing of the value kernel** — `BEFORE UPDATE/DELETE` triggers make the
   constraints unwritable through any API, moving alignment from prompts to data.
4. **Chained-hash audit** — each write carries `prev_hash → current_hash`; four tampering
   modes are detected and located.
5. **Inheritable packs** — abilities union on install, persona is not transplanted by default,
   the value kernel is never packed; `payload_sha256` rejects tampering.

Implementation: single-machine Python + SQLite (WAL), offline template generation by default,
optional local Ollama; PySide6 desktop, 70 CLI subcommands, 36 HTTP routes.
58 modules, ~19k lines, 34/34 module self-checks, verified single-file Windows build.

---

## 演示脚本（5 分钟，评委可复现）

| 分钟 | 动作 | 说明 |
|---|---|---|
| 0:00 | 打开 `PMM.exe`（或 `run.bat`） | 首次启动载入虚构示例：张建国一家 |
| 0:30 | 点开张建国，展示 13 条记忆与"纪念中" | 说明面向"身后留存"设计 |
| 1:30 | 审计页，展示链式哈希；现场改一条（用脚本） | 校验立刻定位到具体编号 |
| 2:30 | 终端运行 `python tools\demo_refusal.py` | 越界请求**生成前**被拒，无输出文件 |
| 3:30 | 同脚本的对照组 | 正常主题照常生成，证明非一刀切 |
| 4:00 | 能力包导出 → 安装到另一主体 → 校验哈希 | 能力可叠加、价值内核不可移植 |
| 4:40 | 打开 `docs/launch/06-compliance-and-claims.md` | 展示合规意识（评委很看重） |

**现场可改的一条命令**（展示链式审计）：

```powershell
python -c "import db,audit,sqlite3; c=db.get_conn(); c.execute(\"UPDATE audit_log SET actor_id='X' WHERE id=(SELECT MIN(id)+2 FROM audit_log)\"); c.commit(); print(audit.verify_chain(c))"
```

---

## 可对接的学术方向

| 方向 | 可以合作什么 |
|---|---|
| 数字人文 / 口述史 | 用 PMM 做采集与标注平台，导出结构化记忆库；我们提供 schema 与审计接口 |
| HCI / 人机交互 | 研究"拒绝"如何影响丧亲用户的信任与情绪；系统有完整交互日志 |
| AI 治理 / 可信 AI | 以价值内核触发器 + 四道检查为案例，研究"约束下沉到数据层"的有效性 |
| 法学 / 伦理 | 深度合成标识、逝者人格利益、近亲属同意的工程落地方式 |

**我们能提供的**：开源代码、可复现示例库、审计数据集（虚构）、部署文档。
**我们需要的**：真实场景的伦理审查流程、口述史采集规范、评测方法。

---

## 面向评委的三句话

1. 这不是又一个套壳聊天应用：价值约束在数据库层，越界请求在生成前被拒。
2. 这不是空想：58 个模块、34/34 自检、单文件 exe 在干净机器验证过。
3. 这不是无边界的技术：合规与伦理边界写进了产品与文档，而不是免责声明里的一句套话。
