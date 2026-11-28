# GitHub 账号进不去：恢复清单

## 先说结论（已核实）

| 项 | 状态 |
|---|---|
| 账号 `hhmdir123456789` | **存在且正常**（2026-04-17 注册，6 个公开仓库） |
| 仓库 `InterstellarEvolver` | **public，可匿名访问**，最后推送 2026-09-02 |
| 绑定邮箱 | **`18027361387@139.com`**（来自公开提交记录） |
| 是否被封 | 否（公开 API 正常返回，仓库可读） |

所以"删掉浏览器"本身不会让 GitHub 账号消失——GitHub 的账号不在浏览器里，
浏览器只存了**保存的密码**和**可能的 2FA 会话**。真正卡住的是下面两条之一。

---

## 分支 A：收不到重置邮件（最常见）

重置地址：<https://github.com/password_reset>

- 输入 **`18027361387@139.com`**（不是用户名，也不是手机号）
- 去 139 邮箱的**垃圾邮件/拦截记录**里找，GitHub 的邮件常被 139 拦
- 如果 139 邮箱本身也进不去：先恢复邮箱
  - 139 邮箱是移动的，用手机号 `18027361387` 收短信验证即可重置邮箱密码
  - 入口：<https://mail.10086.cn> 或「139邮箱」App
- 139 邮箱恢复后，再回 GitHub 重置密码

> 关键点：GitHub 的验证码只发到这个邮箱，手机号收不到。手机号从来不是 GitHub 的登录凭据。

---

## 分支 B：密码重置成功，但卡在两步验证（2FA）

如果重置后让你输入 6 位验证码，而你原来的验证器/恢复码没了：

1. 在验证码页面点 **"Use a recovery code"**，输入注册时下载的恢复码（一个 `.txt`，10 组一次性码）
2. 找不到恢复码 → 点 **"I don't have access to these"**，走账号恢复流程
3. 还不行就联系 GitHub 支持：
   <https://support.github.com/contact?form=account-recovery>
   需要提供：
   - 用户名 `hhmdir123456789`
   - 注册邮箱 `18027361387@139.com`
   - 能证明你是本人的材料：该邮箱或手机号、之前的 token、SSH key、commit 签名、账单信息（任一即可）
4. 支持响应通常 1–3 个工作日，中文工单也可以

---

## 分支 C：能登录，但"新建仓库"失败

- 先确认真的登录了（右上角有头像，不是 "Sign in"）
- 若显示 "Your account has been flagged" → 按提示联系支持解除
- 若是浏览器/网络问题：换一个浏览器或手机流量再试；关掉广告拦截插件
- 免费账号仓库数量无上限，不是额度问题

---

## 恢复之后，立刻做这三件事

1. **保存恢复码**：`Settings → Password and authentication → Recovery codes`，下载后离线存两份
2. **改用验证器 App**（TOTP）而不是短信，换手机也不丢
3. **隐藏提交邮箱**：`Settings → Emails → Keep my email addresses private`，
   否则任何人（包括爬虫）都能从提交记录里看到 `18027361387@139.com`——现在就是公开的

---

## 恢复后发布 PMM 的步骤

```powershell
cd C:\Users\86545\PycharmProjects\pythonProject3\venv\MY_PMM

# 1) 网页建仓库 PMM（Public，不要勾 README/gitignore/license）
# 2) 推送
git remote add origin https://github.com/hhmdir123456789/PMM.git
git push -u origin main
git push origin --tags
```

或用 token 一键发 Release：

```powershell
$env:GITHUB_TOKEN='ghp_xxx'   # 权限勾 repo，有效期选 7 天
python tools\publish_github.py --repo PMM --visibility public --yes
```

---

## 如果短期内恢复不了

账号里的内容不会丢（公开仓库随时可匿名 clone）。发布可以先用这两条替代路：

- **Gitee（码云）**：国内访问快，注册只要手机号+邮箱，`git remote add` 后直接推
- **GitLab**：免费私有仓库，流程与 GitHub 一致

等 GitHub 恢复后再镜像回去，`git remote add github ... && git push github --all --tags` 即可。
