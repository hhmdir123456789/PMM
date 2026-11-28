# GitHub Release v1.0.0 正文

> 直接粘贴到 GitHub Release。发布前把 `FB0480560065F053E723773D7ADEE6FED4B1C18F0AEFA8228A5EF26BD8F96D37` 换成实际值（`Get-FileHash dist\PMM.exe -Algorithm SHA256`）。

---

## PMM v1.0.0 — 本地优先的个人记忆体

第一个可用的完整版本：把一个人的记忆、关系、人格与价值观存成**可验证、可传承**的本地智能体。

### 亮点

- **四道检查**：签名 / 价值 / 合规 / 溯源，任一失败即拒绝发布
- **输入级拒绝**：请求本身触碰禁忌时**不生成、不落盘**，只写审计
- **链式哈希审计**：改 actor / 改哈希 / 改内容 / 删中间行，四类篡改都能定位
- **价值内核封印**：数据库触发器禁止 `UPDATE`/`DELETE`
- **能力包**：`.pmmpack.zip` + `payload_sha256`，能力取并集、人格默认不移植、价值内核永不打包
- **本地主密码**：PBKDF2 / 20 万次迭代 / 失败锁定
- **跨进程信号**：UI / CLI / API 通过带 TTL 的信号接力
- **单写队列**：18 个写端点串行化，业务写入与审计同事务

### 安装

**Windows 一键**

```
下载 Source code (zip) → 解压 → 双击 install.bat → run.bat
```

**免安装 exe**

```
下载 PMM-win64-v1.0.0.zip → 解压 → 双击 PMM.exe
```

首次启动约 10 秒（单文件自解压）。数据保存在 exe 同目录的 `pmm.db`。

**从源码**

```powershell
python -m venv venv
.\venv\Scripts\activate
pip install -r requirements.txt
python main.py init
python ui_main.py
```

### 自带示例数据

`demo.db` 是一个虚构的四口之家（张建国 1938–2024），20 条记忆、9 条关系、3 份人格、
2 份授权、2 个载体与 1 次迁移。第一次打开就能看到完整界面，不是空白页。

### 验证

```powershell
python selfcheck_all.py       # 34/34
python tools\demo_refusal.py  # 输入级拒绝 + 审计留痕
python tools\seed_demo.py     # 重新生成示例库
```

### 校验和

```
PMM.exe  SHA256  FB0480560065F053E723773D7ADEE6FED4B1C18F0AEFA8228A5EF26BD8F96D37
```

### 已知限制（请先读）

- 主密码只锁应用，**不加密数据库**；CLI 不经过闸门
- 审计链无密钥，有库写权限者可重算
- 默认生成为本地模板引擎；Ollama 需自备模型
- 溯源只认编号，抓不到语义漂移
- 打包版仅 Windows x64；不含 CAD 导入与语音朗读
- 许可证：**MIT OR Apache-2.0 双许可，MIT 为主**（见 `LICENSE` / `LICENSE-APACHE`）

### 适合谁

- 想把家族口述史、老人记忆整理成本地资料库的家庭
- 研究 agent 治理 / 可审计生成的研究者
- 需要"发布前必过检查"这一套机制、想复用代码的开发者

不适合：期待"AI 复活亲人"的用户、需要企业级加密与多租户的场景。

---

**Full Changelog**: v0.1.0…v1.0.0
**Docs**: [中文 README](README.md) · [English](docs/README.en.md) · [Launch kit](docs/launch/)
