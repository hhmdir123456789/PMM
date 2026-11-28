# PMM 智能体设计（Agent Design）

> 版本：v0.1 · 2026-11-25
> 实现代码：`value_kernel.py` / `retrieval.py` / `tools.py` / `planner.py`，
> 数据表见 `schema.sql`，CLI 见 `cli.py agent ...`，界面见 `ui_main.py`「智能体」页。

## 1. 目标与边界

PMM 的"智能体"先解决**存续与治理**，再解决**自主性**。当前版本（v0.1）：

| 能做 | 不做（留给后续） |
|---|---|
| 主体 = 本体智能体，可迁移、可封存、可纪念 | LLM 生成（现在是模板，接口已留） |
| 创造力子智能体、价值内核两层配套实例 | 多智能体调度/竞争/协作 |
| 规则规划 + 工具调用（记忆检索、授权、载体、连续性、生成） | 自主长程任务、反思循环 |
| 检索走 FTS5(trigram)，中文子串可命中 | 向量检索 / 跨主体语义召回 |
| 所有动作进审计链、受访问策略约束 | 外部工具/网络调用 |

原则：**智能体不拥有超出主体的权限**。它调用的每个工具最终都走 `api.py`，
与 CLI / 界面是同一条路径，不另开后门。

## 2. 三层模型

```
person_subject（主体，永久编号 PMM-xxx）
└─ agent_instance（实例注册表，唯一真源）
   ├─ identity      PMM-xxx-ID01   本体：主控、可迁移、承载审计与策略
   ├─ creative      PMM-xxx-C01    创造力子智能体：任务编排 + 三检查
   └─ value_kernel  PMM-xxx-V01    价值内核：只读约束，不运行、不迁移
```

### 2.1 注册表收敛（v0.1 修正）

历史上 `agent_instance.agent_type` 允许 `creative`，但创造子智能体实际写在
`creative_agent` 表里，形成"两处建模"。v0.1 的约定：

- **`agent_instance` 是所有实例的唯一注册表**：三类实例各一行，`parent_instance_uid`
  指向上级实例（creative / value_kernel 都挂 identity）。
- **`creative_agent` 是能力档案**：只放 `allowed_scenes` 与能力开关（enabled/limited/disabled）。
- **`value_kernel` 是约束档案**：只放 `constraints_json` 与版本，状态固定只读。

因此两处 `status` 的语义不同，不构成重复：

| 位置 | 字段 | 语义 | 取值 |
|---|---|---|---|
| agent_instance | status | 实例生命周期 | running / readonly / sealed / migrating / terminated |
| creative_agent | status | 能力开关 | enabled / limited / disabled |
| value_kernel | status | 约束固化状态 | sealed / active（active 保留给未来换版） |

`ensure_creative_agent` 在返回既有档案时也会补齐 `agent_instance` 行，
老库升级后调用一次即可自动收敛。

### 2.2 能力设计：唯一性从哪来

产品口径：**一个人按能力设计自己的智能体，形成唯一性；功能按设计生成。**

- 一人一份 `agent_design`（`agent_uid UNIQUE`），有唯一编号 `AGD-xxxx`；
- `fingerprint` 是设计内容的 SHA256（主体 + 能力 + 原则 + 版本），
  改一次设计版本 +1、指纹变化 —— 这是"这一个是这一个"的凭证；
- 设计里只存**能力**，不存工具：工具由能力表派生
  （`person.info` 是底座，恒有），保证"功能按设计生成"而不是配置漂移；
- 运行时规划器拿 `design.tools` 做白名单过滤：能力没开，对应动作直接不可用；
- 每次保存写审计（旧能力、新能力、派生工具、版本、指纹前缀）。

| 能力 | 名称 | 派生工具 |
|---|---|---|
| memory | 记忆 | memory.search / list / add |
| creative | 创造 | value_kernel.show / creative.run |
| legacy | 身后事务 | authorization.list |
| migration | 迁移 | carrier.list / migration.list |
| continuity | 连续性 | continuity.run |

CLI：`agent catalog` 看目录，`agent design --abilities ...` 保存，`agent design` 查看；
界面：智能体页左侧勾选能力、填名称与原则，右侧执行时日志会回显设计编号与版本。

## 3. 生命周期与状态机

### 3.1 本体（identity）

```
running ──封存──▶ sealed ──解封──▶ readonly
   │                                 │
   └──迁移成功(carrier_id 变更)◀──────┘
       迁移只改 carrier_id，不改 status
死亡标记：person_subject.id_status → memorial（不改实例 status）
```

- 迁移前：目标载体必须有 `normal` 副本 + SHA256 校验通过。
- 迁移后：5 项连续性测试（identity / memory / relation / audit / level）全过才切。
- 失败：`migration_record.status='failed'`，`carrier_id` 不动。
- 封存：编号保留、不主动运行；封存期间不可迁移。

### 3.2 创造力（creative）

`enabled` 全场景 / `limited` 仅 `allowed_scenes` / `disabled` 停用。
任务状态：`pending → done | review | rejected`；输出有 `GENERATOR_MARKER`，
三检查（signature / value / compliance）任一 fail 即 rejected。

### 3.3 价值内核（value_kernel）

`sealed`（默认，冻结）→ 未来换版时新建 `v2`，旧版保持 sealed 以供追溯。
**没有 update / delete 接口**，只能换版本。

## 4. 权限

沿用 `access_policy`：`(subject_role × resource_type × permission)`。

- 角色：self / direct_family / extended_family / inheritor / world
- 资源：memory / relation / creative / ability_card / cad_asset / all
- 动作：read / query / export / create / proxy
- **self 恒允许**，但仍写审计
- 子智能体不是独立主体：它借用本体身份执行，**没有单独的 policy**

规划器的工具全部经 `api.py`，因此权限判定点与人工操作完全一致；
`memory.search` 属系统级只读（与 `world_index` 检索同级），不额外加闸。

## 5. 运行时循环（MVP）

```
目标(goal)
  │ 读取 agent_design → 派生工具白名单
  │ planner.plan(goal, allowed=design.tools)   规则匹配 → 只保留设计允许的工具
  ▼
steps: [{tool, args}, ...]
  │ audit.log(read, agent_plan)   规划动作留痕（含设计编号/版本/能力）
  ▼
planner.execute(conn, agent_uid, steps)
  │ tools.run_tool → 工具内部走 api
  ▼
results: [{tool, ok, result|error}]
```

### 5.1 规划规则（`planner.plan`）

| 目标包含 | 计划 |
|---|---|
| 生成 / 家谱 / 故事 / 相册 / 回忆录 / 教育 | `value_kernel.show` → `creative.run` |
| 授权 / 遗嘱 / 预嘱 / 协议 / 伦理 | `authorization.list` |
| 载体 / 副本 / 迁移 / 回滚 | `carrier.list` → `migration.list` |
| 连续性 / 体检 / 健康 / 检查 | `continuity.run` |
| 记忆 / 回忆 / 找 / 查 / 搜索 | `memory.search` → `person.info` |
| 其它 | `person.info` → `memory.search` |

读工具可自动规划；写工具（`memory.add`、`creative.run`）只有在目标里出现明确动作词
（"生成/写"）时才进计划，避免一句"看看"就改数据。

### 5.2 工具注册表（`tools.py`）

| 工具 | 读写 | 说明 |
|---|---|---|
| `person.info` | 读 | 主体信息 + 实例状态 |
| `memory.search` | 读 | FTS5/LIKE 检索 |
| `memory.list` | 读 | 最近记忆 |
| `memory.add` | 写 | 新增记忆（self） |
| `authorization.list` | 读 | 授权文件 |
| `carrier.list` | 读 | 载体与健康 |
| `migration.list` | 读 | 迁移记录 |
| `continuity.run` | 读 | 5 项连续性 |
| `value_kernel.show` | 读 | 约束列表 |
| `knowledge.search` | 读 | 硬编码知识/意图模板 |
| `session.recent` | 读 | 最近会话（接续上下文） |
| `creative.run` | 写 | 模板生成 + 三检查 + 发布 |

新增工具 = 加一个 `@register(...)` 函数，规划器无需改动（规则引用工具名）。

## 6. 记忆检索

`memory_fts` 是 FTS5 虚表，`tokenize='trigram'`：

- 中文没有空格，`unicode61` 会把整句当一个词，查"全家福"匹配不到"1990年全家福"；
  trigram 按三字滑窗建索引，支持中文子串。
- 索引是**派生数据**，真数据只在 `memory_item`；MVP 每次检索前重建目标主体的索引。
- 查询不足 3 字、FTS 不可用或命中为空时，自动退回 `LIKE %关键词%`。
- 跨主体隔离：检索始终带 `agent_uid` 条件。

## 7. E2 / E3 生命周期联动

| 能力 | 入口 | 关键约束 |
|---|---|---|
| 载体 / 副本 | `carrier.*` / `replica.*` | 副本哈希锚定"创建前审计链头"，普通审计写入不会让副本失效 |
| 迁移 / 回滚 | `migrate --to/--rollback-last` | 目标须有 normal 副本；连续性全过；失败不切载体 |
| 封存 / 解封 | `seal` / `unseal` | 封存期间拒绝迁移 |
| 死亡 / 纪念 | `death mark/unmark` | `id_status → memorial` + `lifecycle_event`；不自动封存、不改等级 |
| 授权文件 | `authorization add/list/verify/revoke/expire` | SHA256 校验、`active→revoked/expired`、到期批处理默认只预览 |

## 8. 实现清单

- `value_kernel.py`：价值内核 ensure/get（只读，无 update）
- `retrieval.py`：FTS5 + LIKE 检索
- `tools.py`：工具注册表（10 个），统一 `fn(conn, agent_uid, **kwargs)`
- `planner.py`：规则规划 + 执行 + 审计
- `learning.py`：经验记录（去重窗口 + 摘要截断 + 成功率统计）
- `media.py`：记忆媒体（图片/音频/视频/文档，SHA256 + 缩略图）
- `api.py`：`api_agent_run/plan/tools`、`api_ensure/get_value_kernel`
- `cli.py`：`agent run/plan/tools/kernel/instances`
- `ui_main.py`：三栏界面（左导航 / 中内容 / 右详情）；`智能体` 页（目标输入 → 规划/执行/仿生执行，能力设计在右栏）
- 自检：`value_kernel.py` 12 项、`retrieval.py` 8 项、`tools.py` 注册表、`planner.py` 14 项

## 9. 路线图

1. **生成层接 LLM**：只替换 `creative.run` 的生成函数（保持 MARKER 与三检查）。
2. **规划层接 LLM**：`plan()` 改为可插拔（规则 → 模型），工具清单作为 schema 传入。
3. **多智能体**：同主体可注册多个能力子智能体（检索 / 规划 / 审查），
   由本体做单点调度；子智能体之间不共享数据，必须经本体与 policy。
4. **检索升级**：FTS5 → 向量（本地 embedding），保留 FTS 做精确召回回退。
5. **沙箱与预算**：工具调用配额、超时、只读模式；写入类工具支持"计划-审批-执行"两段式。

## 10. 已知限制

- 规划是关键词规则，目标表述偏离关键词会落到默认计划（`person.info` + 检索）。
- 生成是模板，不含语言模型；"智能"程度有限，但链路（工具/审计/检查）是真的。
- `value_kernel` 暂无版本迁移工具，换约束需要手工建新表行（v2）。
- 检索索引每次重建，数据量大时需要改成增量维护（触发器或脏标记）。

## 11. 参考 DMGL OS 的工程约定

读了 `MY_PS/DMGL_OS_Core/README.md` 与 `INTEGRATION.md`，按 PMM 语境采纳了四条：

| DMGL 的做法 | PMM 的落地 | 证据 |
|---|---|---|
| 复合意图必须合并，**绝对不能用 elif** 吞掉（INTEGRATION §2.1） | `planner.plan` 改为按意图分组 `add()` 合并；"找全家福 + 生成家谱"同时产出检索与生成步骤 | `planner.py` ⑦ 复合意图用例 |
| 海马体经验记录：去重窗口 + 大字段截断（README §3、learning_organ） | 新表 `agent_experience`；同主体+同目标+同结果 5 分钟去重；结果/错误摘要截断 400 字；`learning.stats` 算成功率与常失败工具 | `learning.py` 自查 10 项 |
| 防重复触发（`_debating` 锁） | 当前 Qt 单线程同步执行，天然串行；界面按钮执行期间不并发调用。后续若工具转后台线程，再按此加锁 | 备注 |
| 精准制导：只改 `target_pipe_ids`，不全局误伤（INTEGRATION §2.3/2.4） | PMM 的工具参数显式带 `memory_uid` / `doc_uid` / `carrier_id`，规划结果里每步都有 args，不靠"最近一条"隐式定位 | `planner.plan` 输出 args |

**没照搬的**：事件总线（DMGL 是后台线程 + Signal 回主线程；PMM 目前单线程同步，引入总线会先解决线程安全问题）、LOD、水力/造价器官——属于 CAD 领域，与记忆体无关。

如果要继续靠近 DMGL 的架构：下一步是给工具执行加"后台线程 + Signal 回主线程"的事件总线，避免长任务卡界面；那之前得先把工具调用全部改成异步安全（连接与 UI 分离）。

## 12. 仿生 Agent（把 CAD 的"器官"搬到记忆体）

`event_bus.py` + `bionic.py` 把运行时器官化，器官之间只通过事件通信：

```
目标
 └─[海马体] 召回记忆 + 近期失败经验         → MEMORY_RECALLED
     └─[大脑] 读能力设计 → 工具步骤         → INTENT_PARSED
         └─[审查] 价值内核/伦理闸门         → REVIEW_DONE
             └─[执行] 逐步精准调用工具      → STEP_DONE × N → RUN_DONE
                 └─[学习] 写经验（去重/截断）→ RUN_LEARNED
```

| 仿生器官 | PMM 实现 | 对应 DMGL |
|---|---|---|
| 海马体 | `HippocampusOrgan`：retrieval 检索 + 近期失败经验 | learning_organ / 海马体记忆 |
| 大脑 | `DispatcherOrgan`：能力设计 → 工具步骤 | ai_dispatcher 意图分发 |
| 审查 | `ReviewerOrgan`：价值内核 + 危险动作阻断 | multi_agent 的 Review/Cost 引擎 |
| 执行 | `ExecutorOrgan`：带 target 参数逐步执行 | 精准变径 apply_optimization |
| 学习 | `LearnerOrgan`：经验记录 | learning_organ |

- 单器官异常不阻断整条流水（EventBus 收集错误，结果里带 `errors`）
- 审查闸门示例：价值内核缺失时，`creative.run` / `memory.add` 直接阻断并给出警告
- 同步执行（Qt 单线程）：先不引入线程池，避开 DMGL 文档里"子线程改控件"的崩溃坑
- CLI：`agent bio --goal "..."`；界面：智能体页「仿生执行」按钮
- 自检：`event_bus.py` 3 项、`bionic.py` 13 项

## 13. 人的延续与永生

目标：**一人一个唯一智能体（AGD + 指纹），承接这个人的延续，用价值换永生。**

三根柱子：

| 柱子 | 内容 | 落点 |
|---|---|---|
| 延续 | 身份 / 记忆 / 关系 / **人格**（traits / style / taboo / values / voice） | `persona_profile` + `persona.py` |
| 价值 | 家庭 / 社会 / 世界 贡献积分 + 创作输出 + 经验 | `level_status` + `contribution_ledger` + `agent_experience` |
| 永生 | E0–E3 等级 + 传承人 + 授权文件 + 迁移/封存事件 | `level_status` + `access_policy` + `authorization_document` + `eternity.py` |

E 等级（`eternal_status`）——**生成智能体就是永生开始，等级只是阶段差异**：

- **E0 起点**：唯一智能体已生成，记忆与人格开始沉淀（仅本地，不代理）
- **E1 传承型**：记忆与作品可被家人继承、查阅
- **E2 代理型**：子智能体可在授权范围内代答
- **E3 延续型**：人格 + 记忆 + 价值长期运行（需伦理审查与授权文件）

`design_agent` 首次创建时写一条 `lifecycle_event('define')` 作为"永生起点"；
老设计升级时自动补录（detail 里标 `backfilled`）。报告据此显示起点时间。

人格档案（`persona_profile`，一人一份、版本化）：性格特征、语体、禁忌、价值观、声音说明；
`persona_check` 可判断一段文本是否踩禁忌（供生成器/审查器调用）。

永生报告（`eternity.build_report`，**只读**）：把唯一设计、价值内核、人格、记忆/关系/媒体、
授权文件、贡献积分、迁移事件、传承人、就绪度聚成一份可直接给人看的文本。
CLI：`agent legacy --agent ...`；界面：智能体页「永生报告」。

边界（说实话）：

- **P1 已实现**：创作发布即记分 —— `creative_check.publish` 落一条 `contribution_ledger`
  （family / creative_output，evidence 带 output_uid 去重），由 `system` 见证自动确认
  （confirmer ≠ agent，不破坏"不能自评"），`level_status.contribution_total_family` 立即入账。
- **P2 已实现**：`level_gate.py` 等级闸门 ——
  proxy（代答）需 E2 且有生效授权文件；E3 额外要求伦理审查生效 + 至少一位传承人；
  export_world（对外发布）只允许 E3；`api_proxy_reply` 在闸门拒绝时直接抛权限拒绝。
  报告里会显示"代理资格 / 对外发布"的允许或拒绝原因。
- **仍未做**：E3 的"长期运行"没有真正实现（只是状态）；伦理审查目前是"文件生效"级别，
  没有伦理委员会流程；语音克隆/形象仍在字段层；代理回答是"记忆检索 + 人格语体提示"，
  不是语言模型生成。

下一步：把 `persona_check` 接进生成与审查（禁忌/语体约束）、E2 代答加"授权范围"
（只允许 resource_agreement 指定的资源）、以及用 LLM 替换代理回答模板。

## 14. P3–P6 落地记录

| 项 | 做了什么 | 验证 |
|---|---|---|
| P3 人格约束 | 生成 prompt 注入 traits/style/values；`check_value` 叠加 `persona_check`，命中禁忌判 value fail；**禁忌词不写进 prompt**，避免自我泄露 | `creative_check` ⑩ 人格禁忌用例 |
| P4 LLM | 新 `llm.py`：`local`（默认，规则草稿）/ `ollama`（本地模型，失败自动回退）；生成物仍带 MARKER、三检查照跑 | `llm.py` 自查 7 项 |
| P5 向量 + 经验 | `embedding.py` 字符 n-gram（2~3 字）特征哈希 512 维 + 余弦；检索先 FTS→LIKE→向量兜底；`learning.failure_hints` 连续失败 ≥2 次的工具在规划时自动降级 | `embedding` 4 项、`retrieval` 9 项、`planner` ⑨ 降级用例 |
| P6 后台 + 多智能体 | `bionic.run(parallel=True)`：纯读工具（memory.search / carrier.list / migration.list / authorization.list / value_kernel.show）用独立连接并行执行，写工具串行；GUI 用 `BionicWorker(QThread)` + Signal 回主线程，事件实时回放 | `bionic` ⑲ 并行/回调用例、界面「仿生执行」 |

说明：P6 的"多智能体"是**按工具类型分工的读代理并行**，不是独立人格的多智能体博弈；
真正的多智能体（设计/审查/造价三角）留给后续。并行读不写审计（policy 读走主连接的工具仍串行），
避免并发写 SQLite。

## 15. 硬编码能力层（知识 / 场景 / 模板）

借鉴 my_wbai（大明五笔）：**硬编码是能力本体，不是降级方案**——离线、可解释、可编辑、零延迟。
PMM 的硬编码层由 `knowledge.py` + `data/assist/*.txt` 组成：

| 类别 | 语料格式 | 用途 |
|---|---|---|
| 知识条目 | `!编号\|标签,标签\|正文` | 原样返回的确定性知识（遗嘱、迁移、照片整理…） |
| 意图模板 | `?触发词\|正式句\|客气句\|简洁句` | 三种语气的成句模板 |
| 分组 | `@分组\|子项1,子项2\|核心句` | 清单/步骤展开 |
| 场景 | `SCENE_KEYWORDS` 硬编码关键词表 | 0.1ms 识别记忆整理/身后事务/迁移/隐私/沟通 |

- 语料在 `data/assist/`（3 个文件 40+ 条 + `99_grown.txt` 自我沉淀），**改文件重启即生效，不用改代码**；
- 工具 `knowledge.search`（读）；能力 `knowledge` 只映射这一个工具，体现"能力决定功能"；
- 规划规则：目标含"怎么/如何/知识/流程/注意/方法/办法/为什么"时先查知识；
- 仿生海马体在召回阶段同时带回记忆与知识（`recall.knowledge`）；
- CLI：`knowledge search|scenes|list`；
- 检索用字符 n-gram + 标签加分，纯本地；这是"关键词级语义"，不是模型推理。

设计取舍：知识层与 LLM 层**互不替代**——知识给确定答案，LLM 负责组织表达；
两者都过三检查，知识条目命中会作为证据进入生成上下文。

## 16. 智能体定义 v2：硬编码实现功能与价值的自我成长仿生体

> 智能体 = 以**硬编码**实现**功能与价值**的、能**自我成长**的**仿生**体。

三层结构，缺一不可：

| 层 | 内容 | 为什么必须硬编码 |
|---|---|---|
| 硬编码层 | 价值内核约束、能力→工具映射、知识语料、人格档案、规则/三检查/等级闸门 | 价值与功能不能靠模型即兴决定；要离线、可解释、可审计、可编辑 |
| 仿生层 | 海马体/大脑/审查/执行/学习/**成长**六个器官 + 事件总线 | 器官各司其职、异常隔离、事件可回放 |
| 成长层 | 经验记录 → 失败工具降级 → 能力演进建议 → 知识沉淀 | 成长有证据、有边界、可回滚 |

成长闭环：

```
一次运行 → 经验（去重/截断）→ failure_hints → 规划自动降级
        → 成长度量（growth.metrics）
        → 能力演进建议（growth.propose，保守：全工具反复失败且近期无成功才建议删）
        → 显式 apply（design_agent，版本 +1）
        → 知识沉淀（knowledge.append_entry，写 99_grown.txt + 审计）
        → 下一轮规划使用新知识/新能力
```

- 器官：`GrowthOrgan` 订阅 `RUN_LEARNED`，产出 `GROWTH_UPDATED` 与成长度量；
- 能力：`growth.py` 的 `manifest/metrics/propose/apply`；
- 语料：`knowledge.append_entry` 只追加到 `99_grown.txt`，uid 全局去重；
- 命令：`agent growth` / `agent manifest` / `agent propose [--apply]` / `knowledge grow`。

边界（故意的）：

- 成长**不是无监督训练**：能力删减要显式 `--apply`，且不能清空能力；
- 知识沉淀只接收"稳定规则"，个案事实仍走记忆库；
- 硬编码层不可被模型改写：模型只能在执行层产出内容，改能力要走 `design_agent`，
  改价值要新建价值内核版本。

## 17. 能力包：打包后可直接叠加给其他智能体

一个 `.pmmpack.zip` = `manifest.json` + `payload.json`：

| 内容 | 打包 | 安装到目标时 |
|---|---|---|
| 能力设计（abilities） | ✅ | **取并集**（叠加，不覆盖已有能力） |
| 自沉淀知识（`99_grown.txt`） | ✅ | 写 `addon_<包ID>.txt`，uid 冲突加包前缀（命名空间） |
| 人格档案 | 可选 `--with-persona` | 默认**不移植**；仅目标无人格且显式开关时才导入 |
| 价值内核 | ❌ 永不打包 | 价值不能借装包替换，必须新建内核版本 |

- 包带 `package_id` / `version` / `payload_sha256`，安装前校验，篡改即拒；
- 重复安装幂等（同包同目标只记一次）；
- 卸载只移除导入知识（addon 文件），**能力保留**，避免误删；
- 安装/卸载/打包都写审计（target_type=`agent_pack`）；
- 命令：`agent pack / inspect / install / packs / uninstall`。

设计取舍：能力是"可移植的"，人格与价值是"不可移植的"——这正是"唯一智能体"与"能力补充"
的分界线。

### 17.1 永久登记簿（pack_registry）

每个包每一次出现都进 `pack_registry`，**只增不删**：

| 字段 | 说明 |
|---|---|
| package_id / version | 包身份（同包同版本唯一） |
| file_path / file_sha256 | 包文件位置与哈希（防替换） |
| abilities / knowledge | 快照（卸载后仍可查当时装了什么） |
| tags / note | 人工标记，可检索 |
| state | exported / installed / removed / verified |
| install_count | 累计安装次数 |
| first_seen_at / last_seen_at | 首次见到/最近一次变化 |

- 卸载时 `agent_pack` 安装记录清理，但登记簿状态改为 `removed`，**记录与文件哈希永久保留**；
- 重装后状态回到 `installed`、`install_count + 1`；
- `mark_pack` 可改 tags/note/state，写审计；`list_registry` 支持按 query/tag/state 查；
- 命令：`agent registry [--query] [--tag] [--state]`、`agent mark --pack PKG-... --tags ... --note ...`。
