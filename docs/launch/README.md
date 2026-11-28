# 发布素材索引

> 所有数字都来自代码实测；标注 **【已实测】** 的部分可以直接引用，未标注的建议先验证再写进文案。

| 文件 | 用途 | 渠道 |
|---|---|---|
| `00-github-setup.md` | 注册 GitHub、建仓库、创建 token、发布流程 | 发布前第一步 |
| `00b-account-recovery.md` | 账号进不去时的恢复清单（邮箱 / 2FA / 支持工单） | 应急 |
| `01-hn-reddit.md` | 英文技术帖 | Hacker News / r/LocalLLaMA |
| `02-v2ex-juejin.md` | 中文长文 | V2EX / 掘金 / 少数派 |
| `03-release-notes-v1.0.0.md` | GitHub Release 正文 | GitHub |
| `04-short-video-scripts.md` | 三条短视频脚本 | 抖音 / B站 / 小红书 |
| `05-b2b-onepager.md` | B 端一页纸 | 家办 / 临终关怀机构 |
| `06-compliance-and-claims.md` | 合规与话术红线 | 内部必读 |
| `07-hackathon-abstract.md` | 黑客松/学术摘要 | 天池 / 高校实验室 |

## 发布前必须确认的三件事

1. ~~许可证~~：已确定 **MIT 为主 + Apache-2.0 双许可**（`LICENSE` / `LICENSE-APACHE`）。
2. **截图与数据**：`demo.db` 是虚构人物，可直接公开；**不要**用真实家人的资料做演示。
3. **宣传口径**：读完 `06-compliance-and-claims.md`。"数字永生""复活"这类词只用于叙事，
   功能描述必须落在"记忆留存 / 可追溯 / 发布前检查"上。

## 已验证可直接引用的硬事实

| 事实 | 证据 |
|---|---|
| 58 个模块 / 19,307 行；39 张逻辑表 | 代码统计 |
| 34/34 无人值守自检通过 | `python selfcheck_all.py` |
| 审计链可定位 4 类篡改 | 改 actor / 改 hash / 改 detail / 删中间行 |
| 价值内核 UPDATE/DELETE 被数据库拒绝 | 触发器，任何 SQL 都拦 |
| 禁忌请求在**生成前**被拒并留痕 | `python tools/demo_refusal.py` |
| 单文件 exe 干净目录可跑 | `PMM.exe --selfcheck` exit=0，9 秒 |
| 写队列 60 并发全 200 | 压测脚本 |
