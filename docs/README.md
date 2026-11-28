# docs/ —— 设计文档索引

| 文档 | 定位 | 与代码的关系 |
|---|---|---|
| [`../README.md`](../README.md) | **当前状态权威**：能力、命令、API、安全、限制 | 每次改动后以此为准 |
| [`AGENT_DESIGN.md`](AGENT_DESIGN.md) | 设计意图：三层模型、生命周期、工具表、能力包、成长闭环 | 描述"应该怎样"，字段与表结构以 `schema.sql` 为准 |
| [`screenshots/`](screenshots/) | 界面截图（1360×820） | 发帖配图 |
| [`FEATURES.md`](FEATURES.md) | 功能清单与命令示例 | 部分数字已过期（见下） |

## 阅读顺序建议

1. 先读根 `README.md` 了解能做什么、怎么跑
2. 要改代码，读 `AGENT_DESIGN.md` 的分层与约束
3. 找具体命令，查 `FEATURES.md`（注意下列过期项）
4. 改完跑 `python selfcheck_all.py`（32 个模块自检）

## FEATURES.md 已知过期项

| 文中写的 | 实际 |
|---|---|
| 88 个 CLI 子命令 | 70 个 |
| `python main.py --init` | `python main.py init`（子命令不是开关） |
| 25 个模块自带自检 | 40 个带自检入口，其中 34 个可无人值守 |
| 38 张逻辑表 | 39（新增 `agent_signal`） |
| 85 个 API | `api.py` 87 个业务函数；HTTP 35 个路由 |
| 人格档案字段 | 已补齐 `traits_json / style / taboo / values_summary / voice_note / persona_uid` |

> 这些数字以根 `README.md` 为准；`AGENT_DESIGN.md` 的设计描述仍然有效。
