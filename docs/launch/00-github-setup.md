# GitHub 账号与发布准备（5 分钟）

> 手机上也能完成。全程只需要一个邮箱。
> ⚠️ **不要把手机号、验证码、token 发到聊天或写进仓库。**

---

## 一、注册账号

1. 打开 <https://github.com/signup>
2. 填 **邮箱**（常用邮箱即可，QQ/163/Gmail 都行）
3. 设置密码（至少 8 位，含数字和字母）
4. 起用户名（会出现在仓库地址里，之后不好改，想好再定）
5. 完成邮箱验证码 / 人机验证
6. 注册完成后，建议立刻开两步验证：
   `Settings → Password and authentication → Two-factor authentication`
   可以用手机上的验证器 App（比短信更可靠）

> GitHub 不能用手机号直接注册，也不支持纯手机号登录；手机号只能在 2FA 里当备用方式。

---

## 二、创建仓库（两种方式选一）

### 方式 A：网页建（最简单）

1. 右上角 `+` → `New repository`
2. Repository name 填 `PMM`
3. 选 `Public`（想先私有就选 Private，之后能改）
4. **不要**勾选 "Add a README / .gitignore / license"（本地已有，会冲突）
5. 点 `Create repository`，把页面上的仓库地址复制下来

### 方式 B：让我建（需要 token，见下）

用 `tools/publish_github.py --repo PMM --yes`，会自动建仓库、推送、发 Release。

---

## 三、创建访问令牌（只有方式 B 需要）

1. 头像 → `Settings` → 左侧最下 `Developer settings`
2. `Personal access tokens` → `Tokens (classic)` → `Generate new token (classic)`
3. Note 填 `pmm-publish`；Expiration 选 7 天（发布完就过期最安全）
4. 勾选 **`repo`**（要发 Release 就够；如果以后加 Actions 再勾 `workflow`）
5. `Generate token`，**立刻复制**（只显示一次）

在项目目录执行：

```powershell
$env:GITHUB_TOKEN='这里粘贴 token'
python tools\publish_github.py --repo PMM --visibility public --dry-run   # 先预览
python tools\publish_github.py --repo PMM --visibility public --yes       # 真发
```

发布完把 token 从 remote 里摘掉：

```powershell
git remote set-url origin https://github.com/<你的用户名>/PMM.git
```

然后去 `Settings → Developer settings` **把 token 删掉**。

---

## 四、不用 token 的手动方式

如果不想碰 token，用网页 + Git 凭据管理器：

```powershell
cd C:\Users\86545\PycharmProjects\pythonProject3\venv\MY_PMM
git remote add origin https://github.com/<你的用户名>/PMM.git
git push -u origin main
git push origin --tags
```

第一次 push 会弹浏览器让你授权登录，登录后会自动记住，不需要手输密码。

Release 用网页建：

1. 仓库页 → `Releases` → `Draft a new release`
2. Tag 选已有的 `v1.0.0`
3. Title：`PMM v1.0.0 — 本地优先的个人记忆体`
4. 正文：复制 `docs/launch/03-release-notes-v1.0.0.md` 的内容
5. 附件：上传 `release/PMM-win64-v1.0.0.zip`（79.4 MB，GitHub 单文件上限 2 GB，没问题）
6. 勾选 `Set as the latest release` → `Publish release`

---

## 五、发完之后

- 把仓库地址填进 `README.md` 顶部与英文 README 的 `<your GitHub URL>`
- 网盘链接填进「方式 B：直接下载 exe」
- 再开始 V2EX / HN 发帖（间隔 2–3 天，别同一天全发）

---

## 需要我做的那部分

账号建好、仓库出现后，告诉我仓库地址，我可以立刻做：

1. 校验本地提交与远程是否一致（`git log`、tag、文件数）
2. 检查 `.gitignore` 是否漏了敏感文件（数据库、凭据、二进制）
3. 生成 README 里的徽章、Release 校验说明
4. 如果给了 token：执行 `publish_github.py` 完成建仓/Release/上传资产

**我不能做的**：替你注册账号、接收你的验证码、代发外部帖子。
