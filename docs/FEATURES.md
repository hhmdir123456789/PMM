# PMM 功能清单（FEATURES）

> ⚠️ **数字已过期，以 [`../README.md`](../README.md) 为准。** 本文保留为功能清单与命令示例；
> 已知差异见 [`README.md`](README.md)：55 个模块 / 18,720 行、39 张逻辑表、87 个 API、70 个 CLI 子命令、
> 38 个模块带自检（32 个可无人值守）、`main.py init`（不是 `--init`）。

> 个人记忆体：SQLite + 本地优先 + 审计链 + 仿生智能体。
> 本文所有命令均可直接复制运行；示例用真实库里的编号（张三 `PMM-EBDD8C1A132C`）。
> 🔧 = 会写库/改文件；其余为只读查询。

**规模**：36 个模块 / 13,800+ 行；38 张逻辑表（含 FTS5 影子表物理 44）；85 个 API；88 个 CLI 子命令；12 个工具；6 种能力；6 个仿生器官；43 条知识；25 个模块自带自检。

---

## 0. 安装与启动

```powershell
cd C:\Users\86545\PycharmProjects\pythonProject3\venv\MY_PMM

python main.py --init                 # 建库（项目目录下 pmm.db）
python main.py                        # 演示：种子数据 + 记忆 + 迁移 + 授权
python cli.py --help                  # 业务命令
python ui_main.py                     # 图形主界面
python ui_main.py --selfcheck         # 界面自检（不弹窗）
```

环境变量：

| 变量 | 作用 |
|---|---|
| `PMM_DB_PATH` | 数据库路径（默认项目目录 `pmm.db`） |
| `PMM_MEDIA_DIR` | 媒体目录（默认 `media/`） |
| `PMM_ASSIST_DIR` | 知识语料目录（默认 `data/assist/`） |
| `PMM_LLM` | `local`（默认）/ `ollama` |
| `PMM_LLM_MODEL` / `PMM_OLLAMA_URL` / `PMM_LLM_TIMEOUT` | Ollama 配置 |

---

## 1. 家庭与主体

| 命令 | 说明 |
|---|---|
| `family create --name 张氏家族 --region CN-4403` 🔧 | 建家庭 |
| `person create --name 张三 --family 1 --gender 男 --birth 1978-03-12` 🔧 | 建主体（自动建价值内核、E0 等级） |
| `person show --agent PMM-EBDD8C1A132C` | 查主体 |
| `agent instances --agent PMM-EBDD8C1A132C` | 身份/创造/价值内核三个实例 |
| `level set --agent PMM-EBDD8C1A132C --run-level L3 --eternal E1` 🔧 | 切运行等级与永生等级 |
| `relation add --agent PMM-EBDD8C1A132C --related PMM-EBDD8C1A132C --type father --label 父亲` 🔧 | 加关系 |
| `relation list --agent PMM-EBDD8C1A132C` | 列关系 |
| `policy add --agent PMM-EBDD8C1A132C --resource memory --role direct_family --perm read` 🔧 | 加访问策略 |
| `policy revoke --agent PMM-EBDD8C1A132C --policy POL-C68D392D12AB` 🔧 | 撤策略 |

```powershell
python cli.py person show --agent PMM-EBDD8C1A132C
python cli.py agent instances --agent PMM-EBDD8C1A132C
```

---

## 2. 记忆

| 命令 | 说明 |
|---|---|
| `memory add --agent PMM-EBDD8C1A132C --title 1996年搬家 --content "从老院搬进楼房" --type episodic --event-time 1996-05-01` 🔧 | 加记忆（5 种类型） |
| `memory list --agent PMM-EBDD8C1A132C` | 列记忆 |
| `memory show --agent PMM-EBDD8C1A132C --memory MEM-71C49C18AB02` | 看正文 + 媒体 |
| `memory edit --agent PMM-EBDD8C1A132C --memory MEM-71C49C18AB02 --content-file body.txt` 🔧 | 改正文/标题/时间/类型/隐私 |
| `memory attach --agent PMM-EBDD8C1A132C --memory MEM-71C49C18AB02 --file photo.jpg --type photo` 🔧 | 挂图片/音频/视频/文档 |
| `memory media --agent PMM-EBDD8C1A132C --memory MEM-71C49C18AB02` | 列媒体 |
| `memory verify-media --agent PMM-EBDD8C1A132C --media MM-602E83823CB5` | 校验 SHA256 |
| `memory remove-media --agent PMM-EBDD8C1A132C --media MM-602E83823CB5` 🔧 | 删媒体 |

```powershell
python cli.py memory show --agent PMM-EBDD8C1A132C --memory MEM-71C49C18AB02
python cli.py memory media --agent PMM-EBDD8C1A132C --memory MEM-71C49C18AB02
python cli.py memory verify-media --agent PMM-EBDD8C1A132C --media MM-602E83823CB5
```

检索链：FTS5 trigram → LIKE → 字符 n-gram 向量兜底（`agent bio`/工具内自动使用）。

---

## 3. 创造力

| 命令 | 说明 |
|---|---|
| `creative run --agent PMM-EBDD8C1A132C --type family_story` 🔧 | 生成（persona + 知识 + LLM） |
| `creative run --agent PMM-EBDD8C1A132C --type family_story --publish` 🔧 | 生成并发布（发布即记分） |
| `creative publish --agent PMM-EBDD8C1A132C --output OUT-5264A578BE91` 🔧 | 人工发布 |
| `creative revoke --agent PMM-EBDD8C1A132C --output OUT-5264A578BE91` 🔧 | 撤销输出 |
| `creative list --agent PMM-EBDD8C1A132C` | 列任务与输出 |

任务类型：`family_story` / `genealogy` / `photo_narrative` / `education` / `other`。

三检查：signature（生成标注）/ value（价值红线 + 人格禁忌）/ compliance（隐私/冒充/越权）。

生成上下文：人格（性格/语体/价值观）+ 知识命中 + **近期对话全文**（最近 2 条会话的消息，单条截断 240 字、整体 1200 字，禁忌词过滤）。

---

## 4. 授权文件与身后事务

| 命令 | 说明 |
|---|---|
| `authorization add --agent PMM-EBDD8C1A132C --type will --signed-by 张三 --effective-at 2026-01-01` 🔧 | 登记（4 种类型） |
| `authorization list --agent PMM-EBDD8C1A132C` | 列文件 |
| `authorization verify --doc AD-030BE90CCDA1` | 校验文件 SHA256 |
| `authorization verify --agent PMM-EBDD8C1A132C` | 校验该主体全部文件 |
| `authorization revoke --agent PMM-EBDD8C1A132C --doc AD-030BE90CCDA1 --reason 重立` 🔧 | 撤销 |
| `authorization expire --agent PMM-EBDD8C1A132C` | 到期预览 |
| `authorization expire --agent PMM-EBDD8C1A132C --apply` 🔧 | 批量置 expired |
| `death mark --agent PMM-EBDD8C1A132C` 🔧 | 死亡 → memorial |
| `death unmark --agent PMM-EBDD8C1A132C` 🔧 | 撤销死亡标记 |
| `seal --agent PMM-EBDD8C1A132C --reason 异地归档` 🔧 | 封存 |
| `unseal --agent PMM-EBDD8C1A132C` 🔧 | 解封 |

---

## 5. 载体、副本、迁移、连续性

| 命令 | 说明 |
|---|---|
| `carrier add --type local --location D:\PMM --encryption standard` 🔧 | 注册载体 |
| `carrier list` | 列载体（1=local，2=cloud） |
| `carrier health --carrier 1` | 健康检查 |
| `replica create --agent PMM-EBDD8C1A132C --carrier 1 --type full` 🔧 | 建副本并校验 |
| `replica verify --replica REP-B2A45F4FC79E` | 校验完整性 |
| `replica list --agent PMM-EBDD8C1A132C` | 列副本 |
| `migrate --agent PMM-EBDD8C1A132C --to 2` 🔧 | 迁移到载体 2 |
| `migrate --agent PMM-EBDD8C1A132C --rollback-last` 🔧 | 回滚最近成功迁移 |
| `migration list --agent PMM-EBDD8C1A132C` | 迁移记录 |
| `continuity --agent PMM-EBDD8C1A132C` | 五项连续性检查 |

连续性五项：身份 / 记忆 / 关系 / 审计 / 等级。

---

## 6. 审计与生命周期

| 命令 | 说明 |
|---|---|
| `audit tail --n 10` | 最近 N 条 |
| `audit verify` | 校验链（当前 300 条） |
| `lifecycle list --agent PMM-EBDD8C1A132C` | 生命周期事件（define/migrate/memorial…） |

---

## 7. 智能体

### 7.1 能力设计

| 命令 | 说明 |
|---|---|
| `agent catalog` | 6 种能力目录 |
| `agent design --agent PMM-EBDD8C1A132C --abilities memory,creative,legacy,migration,continuity,knowledge --name 张三的记忆体 --principles "家庭优先"` 🔧 | 保存设计（版本 +1，唯一编号/指纹） |
| `agent design --agent PMM-EBDD8C1A132C` | 查看当前设计 |
| `agent tools` | 设计派生的 12 个工具（全量注册表） |
| `agent kernel --agent PMM-EBDD8C1A132C` | 确保并查看价值内核 |

### 7.2 规划与执行

| 命令 | 说明 |
|---|---|
| `agent plan --agent PMM-EBDD8C1A132C --goal "帮我找全家福，并生成一份家谱"` | 只规划 |
| `agent run --agent PMM-EBDD8C1A132C --goal "看看载体和迁移"` 🔧 | 规划并执行 |
| `agent bio --agent PMM-EBDD8C1A132C --goal "老照片怎么整理"` 🔧 | 仿生流水（六器官） |

仿生器官：海马体 → 大脑 → 审查 → 执行 → 学习 → 成长；事件可回放，纯读工具并行、写工具串行。

### 7.3 经验与成长

| 命令 | 说明 |
|---|---|
| `agent experience --agent PMM-EBDD8C1A132C --limit 10` | 成败经验（5 分钟去重、400 字截断） |
| `agent plan --agent PMM-EBDD8C1A132C --goal "帮我找全家福"` | 只规划；同时记一条 `plan` 会话 |
| `agent sessions --agent PMM-EBDD8C1A132C --limit 10` | 会话历史（plan/run/bio，含消息与执行次数） |
| `agent session --session SESS-D1E39D554983` | 查看一条会话的完整消息 |
| `agent run --agent PMM-EBDD8C1A132C --goal "上次我们说到哪了"` 🔧 | 自动查最近 5 条会话（`session.recent` 工具） |
| `agent sessions-compact --agent PMM-EBDD8C1A132C --window 600` 🔧 | 合并已有的同目标重复会话（保留最早一条，次数累加） |

会话合并：**同目标 + 同模式 + 10 分钟内**重复执行会合并为同一条（`run_count +1`，列表显示 ×N）；超过窗口另起一条，保留历史。已有重复可用 `sessions-compact` 一次性压实。

上下文接口：`recent_messages`（全文，截断 + 禁忌过滤，供创作/代答）、`recent_context`（摘要，供轻量场景）。
| `agent growth --agent PMM-EBDD8C1A132C` | 成长度量 |
| `agent manifest --agent PMM-EBDD8C1A132C` | 硬编码层 vs 学来的层 |
| `agent propose --agent PMM-EBDD8C1A132C` | 能力演进建议 |
| `agent propose --agent PMM-EBDD8C1A132C --apply` 🔧 | 落库（版本 +1） |

### 7.4 人格

| 命令 | 说明 |
|---|---|
| `agent persona --agent PMM-EBDD8C1A132C` | 查看人格档案 |
| `agent persona --agent PMM-EBDD8C1A132C --traits "念旧,嘴硬心软,节俭" --style "短句，少用形容词" --taboo "母亲的遗物,葬礼细节" --values "家庭优先，不欠人情" --voice "低沉，语速偏慢"` 🔧 | 登记/更新 |
| `agent persona-check --agent PMM-EBDD8C1A132C --text "整理母亲的遗物"` | 禁忌检查 |

### 7.5 永生报告与等级闸门

| 命令 | 说明 |
|---|---|
| `agent legacy --agent PMM-EBDD8C1A132C` | 永生报告（延续/价值/永生/就绪度） |
| `agent gate --agent PMM-EBDD8C1A132C` | 代理/对外发布资格 |
| `agent proxy --agent PMM-EBDD8C1A132C --question "老家在哪"` | E2+ 代答（当前 E1 → 权限拒绝） |

代答会在回答里带上**近期对话全文**（最近 2 条会话的消息，整体 1000 字），便于接续上下文。

规则：proxy 需 E2 + 生效授权；E3 还需伦理审查 + 传承人；export_world 需 E3。

### 7.6 能力包（打包/叠加/登记）

| 命令 | 说明 |
|---|---|
| `agent pack --agent PMM-EBDD8C1A132C --out zhangsan.pmmpack.zip` 🔧 | 打包能力+自沉淀知识 |
| `agent pack --agent PMM-EBDD8C1A132C --out zhangsan.pmmpack.zip --with-persona` 🔧 | 连人格一起打（默认不） |
| `agent inspect --pack zhangsan.pmmpack.zip` | 检查包（校验哈希） |
| `agent install --agent PMM-EBDD8C1A132C --pack zhangsan.pmmpack.zip` 🔧 | 安装（能力取并集；演示用自装，实际换成另一个主体） |
| `agent packs --agent PMM-EBDD8C1A132C` | 已安装包 |
| `agent uninstall --pack APK-0B3777D891FF` 🔧 | 卸载（上面安装返回的编号；移除导入知识，登记簿保留） |
| `agent registry` | 永久登记簿 |
| `agent registry --tag 家族 --state installed` | 按标签/状态查 |
| `agent mark --pack PKG-5702DBA9 --tags "家族,核心,张三" --note "永久保留"` 🔧 | 打标记（写审计） |

包规则：能力可叠加、知识写 `addon_` 前缀的包文件、人格默认不移植、价值内核永不打包、`payload_sha256` 篡改即拒。

---

## 8. 硬编码知识层

| 命令 | 说明 |
|---|---|
| `knowledge search --query "老照片怎么整理" --limit 5` | 检索知识/模板 |
| `knowledge search --query "遗嘱" --tag 身后事务` | 按标签过滤 |
| `knowledge scenes --text "把老照片扫描归档，再做离线备份"` | 场景识别 |
| `knowledge list --kind knowledge` | 列条目（当前 43 条） |
| `knowledge grow --agent PMM-EBDD8C1A132C --uid pmm-audit-rule --tags "PMM,审计" --text "每次写操作都进审计链，出问题先跑 audit verify 定位断点。"` 🔧 | 自我沉淀一条（写审计） |

语料格式：`!编号|标签|正文`、`?触发词|正式|客气|简洁`、`@分组|子项|核心句`；文件改完重启即生效。

---

## 9. 图形界面（PySide6，DeepSeek/Harness 三栏风格）

```powershell
python ui_main.py
```

- 左栏：品牌 + 功能导航（记忆 / 授权文件 / 迁移·载体 / 审计 / 知识库 / 能力包 / 智能体）+ 主体列表 + 身份状态
- 中栏：当前功能的列表 / 表单 / 对话流
- 右栏：上下文详情（记忆/文件/载体/知识/包）或能力设计（智能体页）
- 记忆：表格（含摘要）选中后右栏显示正文与媒体；详情对话框可编辑正文、添加/打开/校验/删除媒体
- 知识库：检索/全部、条目表、新增知识（沉淀到 `99_grown.txt`，写审计）
- 能力包：打包/检查/安装/卸载/标记 + 永久登记簿 + 已安装列表
- 智能体：对话流（你 → 规划/执行/仿生），能力设计在右栏；「历史…」可回看/载入会话；仿生执行走后台线程（QThread + Signal），关窗会等待后台器官结束
- 启动时把 `QT_QPA_FONTDIR` 指向 `assets/fonts`（空目录），消除 PySide6 字体目录警告；中文由系统字体显式注册
- 截图/自检：

```powershell
python ui_main.py --selfcheck
python ui_main.py --screenshot shot.png
python ui_main.py --tab 6 --goal "老照片怎么整理" --bio --screenshot bio.png
python ui_main.py --tab 6 --report --screenshot report.png
python ui_main.py --history --screenshot history.png
python ui_main.py --detail MEM-71C49C18AB02 --screenshot detail.png
```

`--tab` 序号：0 记忆 / 1 授权 / 2 迁移·载体 / 3 审计 / 4 知识库 / 5 能力包 / 6 智能体。

---

## 10. 工程与自检

| 项 | 命令/说明 |
|---|---|
| 模块自检 | `python db.py`、`python core.py`、`python knowledge.py` …（25 个模块） |
| 演示闭环 | `python main.py` |
| 审计链 | `python cli.py audit verify` |
| 表数量检查 | `python db.py`（38 张逻辑表；FTS5 影子表另计） |

自检覆盖：db/core/api/legacy/migration/value_kernel/retrieval/embedding/knowledge/tools/planner/llm/creative_agent/creative_check/media/agent_design/learning/event_bus/bionic/persona/eternity/level_gate/growth/pack/sessions，以及 `ui_main.py --selfcheck`。

---

## 11. 当前边界

- 规划是关键词规则 + 经验降级，不是模型推理；向量检索是字符 n-gram 特征哈希，不是神经网络 embedding。
- LLM 默认 `local` 规则草稿；`ollama` 需本机有模型；未接云端 API。
- “多智能体”是读代理并行，不是多个人格博弈。
- E3 的长期运行、伦理委员会流程仍是状态/文件级。
- 没有 exe 安装包；能力包是 `.pmmpack.zip`，需命令行安装。
- 知识语料是全局的（导入包的知识对本机所有主体可检索），私有事实请走 `memory_item`。
