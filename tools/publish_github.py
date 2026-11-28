# -*- coding: utf-8 -*-
"""一条命令发布 PMM 到 GitHub（建仓库 / 推代码 / 建 Release / 传 exe）

为什么不用浏览器自动化：
  dm_browser 的 AgentBridge 只暴露 navigate / get_page_text / extract_* / agent_run，
  没有"点击 / 填表"的原语，无法可靠地完成 GitHub 表单提交流程。

用法：
    set GITHUB_TOKEN=ghp_xxx            # 需要 repo 权限
    python tools/publish_github.py --repo PMM --visibility public --dry-run
    python tools/publish_github.py --repo PMM --visibility public --yes

安全默认：不加 --yes 只打印将要做的事，不发任何请求。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API = "https://api.github.com"


def _ssl_ctx():
    """用 certifi 的 CA；缺失时回退系统默认。"""
    try:
        import ssl
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return None


def api(method: str, path: str, token: str, payload=None, raw=None, ctype=None, timeout=120):
    url = path if path.startswith("http") else API + path
    data = raw
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "pmm-publisher",
    }
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if ctype:
        headers["Content-Type"] = ctype
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx()) as r:
            body = r.read().decode("utf-8", "replace")
            return r.status, (json.loads(body) if body.strip().startswith("{") else body)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(body)
        except Exception:  # noqa: BLE001
            return e.code, body


def run(cmd: list, dry: bool) -> int:
    print("  $", " ".join(c if "token" not in c else "***" for c in cmd))
    if dry:
        return 0
    p = subprocess.run(cmd, cwd=ROOT)
    return p.returncode


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, help="仓库名，例如 PMM")
    ap.add_argument("--visibility", choices=["public", "private"], default="public")
    ap.add_argument("--tag", default="v1.0.0")
    ap.add_argument("--asset", default="release/PMM-win64-v1.0.0.zip")
    ap.add_argument("--notes", default="docs/launch/03-release-notes-v1.0.0.md")
    ap.add_argument("--yes", action="store_true", help="真正执行（默认只预览）")
    ap.add_argument("--dry-run", action="store_true", help="显式预览（默认行为）")
    args = ap.parse_args()

    token = os.environ.get("GITHUB_TOKEN", "").strip()
    dry = (not args.yes) or args.dry_run

    print("=" * 68)
    print(f"目标：github.com/<你>/{args.repo}（{args.visibility}）  标签 {args.tag}")
    print(f"资产：{args.asset}")
    print(f"模式：{'预览（不会发请求）' if dry else '真实执行'}")
    print("=" * 68)

    if dry:
        print("\n将执行：")
        print("  1) GET  /user")
        print(f"  2) POST /user/repos  name={args.repo} private={args.visibility == 'private'}")
        print("  3) git remote add origin https://x-access-token:***@github.com/<你>/<repo>.git")
        print("  4) git push -u origin main && git push origin --tags")
        print(f"  5) POST /repos/<你>/{args.repo}/releases  tag={args.tag}")
        print("  6) 上传 exe 作为 Release 资产")
        print("\n正式执行请加 --yes，并先设置 GITHUB_TOKEN。")
        return 0

    if not token:
        print("\n✗ 未设置 GITHUB_TOKEN。请先创建 token（权限：repo），例如：")
        print("    $env:GITHUB_TOKEN='ghp_xxx'")
        return 2

    # 1) 身份
    code, me = api("GET", "/user", token)
    if code != 200:
        print(f"✗ 取用户信息失败: {code} {me}")
        return 1
    login = me["login"]
    print(f"\n[1/6] 已认证：{login}")

    # 2) 建仓库（已存在则复用）
    code, repo = api("POST", "/user/repos", token,
                     {"name": args.repo, "private": args.visibility == "private",
                      "description": "PMM — local-first personal memory model",
                      "has_issues": True, "has_wiki": False})
    if code == 201:
        print(f"[2/6] 已创建仓库：{repo['html_url']}")
    elif code == 422:
        print(f"[2/6] 仓库已存在，复用：{login}/{args.repo}")
    else:
        print(f"✗ 建仓库失败: {code} {repo}")
        return 1

    # 3) remote + push
    url = f"https://x-access-token:{token}@github.com/{login}/{args.repo}.git"
    subprocess.run(["git", "remote", "remove", "origin"], cwd=ROOT,
                   capture_output=True)
    if run(["git", "remote", "add", "origin", url], False) != 0:
        print("✗ 添加 remote 失败")
        return 1
    print("[3/6] 推送代码…")
    if run(["git", "push", "-u", "origin", "main"], False) != 0:
        print("✗ 推送失败（私有仓库需要 token 具备 repo 权限）")
        return 1
    print("[4/6] 推送标签…")
    run(["git", "push", "origin", "--tags"], False)

    # 4) Release
    notes_path = ROOT / args.notes
    notes = notes_path.read_text(encoding="utf-8") if notes_path.exists() else args.tag
    code, rel = api("POST", f"/repos/{login}/{args.repo}/releases", token,
                    {"tag_name": args.tag, "name": f"PMM {args.tag}",
                     "body": notes, "draft": False, "prerelease": False})
    if code == 201:
        print(f"[5/6] Release 已创建：{rel['html_url']}")
    elif code == 422:
        print("[5/6] 该标签的 Release 已存在，跳过创建")
        rel = {"html_url": f"https://github.com/{login}/{args.repo}/releases/tag/{args.tag}",
               "upload_url": ""}
    else:
        print(f"✗ 建 Release 失败: {code} {rel}")
        return 1

    # 5) 上传资产
    asset = ROOT / args.asset
    if rel.get("upload_url") and asset.exists():
        upload = rel["upload_url"].split("{")[0] + f"?name={asset.name}"
        print(f"[6/6] 上传资产 {asset.name}（{asset.stat().st_size / 1024 / 1024:.1f} MB）…")
        code, up = api("POST", upload, token, raw=asset.read_bytes(),
                       ctype="application/zip", timeout=900)
        if code in (201, 200):
            print(f"      ✓ {up.get('browser_download_url', '')}")
        else:
            print(f"      ✗ 上传失败: {code} {str(up)[:200]}")
    else:
        print("[6/6] 跳过资产上传")

    print("\n完成：")
    print(f"  仓库   https://github.com/{login}/{args.repo}")
    print(f"  Release https://github.com/{login}/{args.repo}/releases/tag/{args.tag}")
    print("\n注意：token 现在被写进了 .git/config 的 remote URL。")
    print("     发布完成后执行： git remote set-url origin "
          f"https://github.com/{login}/{args.repo}.git")
    return 0


if __name__ == "__main__":
    sys.exit(main())
