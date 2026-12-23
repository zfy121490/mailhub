"""Command line for the user: accounts, sign-in, folders, permissions. Secrets are only ever typed here."""
import argparse
import getpass
import json
import re
import shutil
import sys
import time
from pathlib import Path

from . import __version__, clients, providers, secrets
from .errors import MailHubError
from .store import Store, home

JAIST_HINT = "请确认 Mail-DA 的 Service Status 为 Enable（30 天不用会自动停用），密码格式为 Password Prefix 加学校密码。"
PRESETS = {
    "jaist": {"imap_host": "imap-da.jaist.ac.jp", "smtp_host": "smtp-da.jaist.ac.jp", "append_sent": True, "auth_hint": JAIST_HINT},
    "jaist-vpn": {"imap_host": "imap.jaist.ac.jp", "smtp_host": "smtp.jaist.ac.jp", "append_sent": True,
                  "offline_hint": "这组服务器只能在校内网络或 SSL-VPN 下使用。"},
    "qq": {"imap_host": "imap.qq.com", "smtp_host": "smtp.qq.com", "append_sent": True, "auth_hint": "QQ 邮箱要用授权码，不是 QQ 密码。"},
    "gmail-app": {"imap_host": "imap.gmail.com", "smtp_host": "smtp.gmail.com", "append_sent": False,
                  "auth_hint": "需要 Google 应用专用密码（先开启两步验证）。"},
    "outlook-app": {}, "outlook": {}, "gmail": {}, "imap": {}, "demo": {},
}
HELP = {"jaist": "学校邮箱，校外也能用（需先在 Mail-DA 开启）", "jaist-vpn": "学校邮箱，仅校内或 SSL-VPN", "outlook": "个人 Outlook.com（OAuth，需注册应用）",
        "gmail": "Gmail（OAuth）", "gmail-app": "Gmail（应用专用密码）", "qq": "QQ 邮箱（授权码）",
        "outlook-app": "已在经典版 Outlook 中登录的邮箱（不用密码）"}


def ask(q, default=""):
    return input(f"{q}{f' [{default}]' if default else ''}：").strip() or default


def yes(q, default=False):
    a = ask(f"{q} (y/n)", "y" if default else "n").lower()
    return a.startswith("y")


def add(store, alias, preset, address, username=None, settings=None):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,30}", alias):
        raise MailHubError("别名只能用小写字母、数字、- 和 _")
    address = address.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", address):
        raise MailHubError("邮箱地址无效")
    if (o := store.one("SELECT alias FROM accounts WHERE address=? OR alias=?", address, alias)):
        raise MailHubError(f"该邮箱或别名已添加过（{o['alias']}），没有重复添加。")
    s = {**PRESETS[preset], **(settings or {})}
    kind = "jaist" if preset == "jaist-vpn" else preset
    if kind in ("jaist", "qq", "gmail-app", "imap"):
        s["username"] = username or (address.split("@")[0] if kind == "jaist" else address)
    with store.tx() as c:
        store.put(c, "accounts", {"alias": alias, "provider": kind, "address": address, "settings": s, "can_read": 1, "can_draft": 1, "can_send": 0})
        store.log(c, "add_account", alias)


def login(store, alias):
    a = store.account(alias)
    kind, s = a["provider"], a["settings"]
    if kind == "demo":
        return {"address": a["address"]}
    if kind == "outlook-app":
        return providers.make(store, a).check()
    if kind == "outlook":
        from .providers import graph
        import httpx
        if not s.get("client_id"):
            raise MailHubError("缺少 Microsoft 应用编号，见 docs/ACCOUNTS.md。")
        print("即将打开浏览器登录 Microsoft……")
        token, cache = graph.login(alias, s["client_id"], a["address"])
        me = httpx.get("https://graph.microsoft.com/v1.0/me", headers={"Authorization": f"Bearer {token}"}, timeout=30).json()
        got = (me.get("mail") or me.get("userPrincipalName") or "").lower()
        if got != a["address"]:
            raise MailHubError(f"登录的是 {got}，不是 {a['address']}。没有保存这次登录。")
        secrets.put(f"{alias}/msal", cache.serialize())
    elif kind == "gmail":
        from .providers import gmail
        import httpx
        f = s.get("client_file")
        if not f or not Path(f).is_file():
            raise MailHubError("缺少 Google OAuth 客户端文件，见 docs/ACCOUNTS.md。")
        print("即将打开浏览器登录 Google……")
        tok = gmail.login(f)
        r = httpx.get("https://gmail.googleapis.com/gmail/v1/users/me/profile",
                      headers={"Authorization": "Bearer " + json.loads(tok)["token"]}, timeout=30).json()
        if r.get("emailAddress", "").lower() != a["address"]:
            raise MailHubError(f"登录的是 {r.get('emailAddress')}，不是 {a['address']}。没有保存这次登录。")
        secrets.put(f"{alias}/google", tok)
    else:
        print(s.get("auth_hint", ""))
        old = secrets.get(f"{alias}/password")
        pw = getpass.getpass("密码或授权码（输入时不显示）：")
        if not pw:
            raise MailHubError("没有输入，未保存。")
        secrets.put(f"{alias}/password", pw)
        try:
            return providers.make(store, a).check()
        except MailHubError:
            secrets.put(f"{alias}/password", old) if old else secrets.delete(f"{alias}/password")
            raise
    return providers.make(store, a).check()


def allow(store, alias, perm, on):
    store.account(alias)
    with store.tx() as c:
        c.execute(f"UPDATE accounts SET can_{perm}=? WHERE alias=?", (int(on), alias))
        store.log(c, "permission", alias, None, f"{perm}={'on' if on else 'off'}")


def add_root(store, path):
    from .files import real
    p = real(Path(path.strip().strip('"')).expanduser())
    if not p.is_dir():
        raise MailHubError(f"目录不存在：{path}")
    if p == Path(p.anchor) or p == real(Path.home()):
        raise MailHubError("范围太大。请选择具体文件夹，例如“文档”或“下载”。")
    with store.tx() as c:
        c.execute("INSERT OR IGNORE INTO roots VALUES(?)", (str(p),))
        store.log(c, "add_root")
    return p


def setup(store):
    print("MailHub 设置向导。密码只保存在本机的 Windows 凭据管理器中。\n")
    while True:
        for a in store.all("SELECT * FROM accounts ORDER BY alias"):
            print(f"  已添加：{a['alias']}  {a['address']}  发送权限：{'开' if a['can_send'] else '关'}")
        print("\n1 添加账号   2 重新登录   3 发送权限   4 开放本地目录   5 检查全部账号   0 退出")
        n = ask("选择", "0")
        try:
            if n == "0":
                return
            if n == "1":
                kinds = list(HELP)
                for i, k in enumerate(kinds, 1):
                    print(f"  {i} {HELP[k]}")
                k = kinds[int(ask("类型")) - 1]
                address = ask("邮箱地址")
                alias = ask("别名", {"jaist-vpn": "jaist", "gmail-app": "gmail", "outlook-app": "outlook"}.get(k, k))
                s, user = {}, None
                if k.startswith("jaist"):
                    user = ask("学校用户 ID", address.split("@")[0])
                elif k == "outlook":
                    s["client_id"] = ask("Microsoft 应用（客户端）编号，见 docs/ACCOUNTS.md")
                elif k == "gmail":
                    s["client_file"] = ask("Google OAuth 客户端 JSON 文件的路径").strip('"')
                add(store, alias, k, address, user, s)
                try:
                    print("登录成功：", login(store, alias))
                except BaseException:
                    remove(store, alias)  # so that the same address can be entered again
                    raise
                allow(store, alias, "send", yes("允许 AI 在你明确要求时用这个账号发信吗"))
            elif n == "2":
                print("登录成功：", login(store, ask("别名")))
            elif n == "3":
                allow(store, ask("别名"), "send", yes("开放发送权限吗"))
            elif n == "4":
                print("已开放：", add_root(store, ask("文件夹路径")))
            elif n == "5":
                check(store)
        except MailHubError as e:
            print("未完成：", e)
        except (ValueError, IndexError):
            print("输入无效。")
        print()


def check(store, alias=None):
    ok = True
    for a in store.all("SELECT * FROM accounts WHERE ? IS NULL OR alias=?", alias, alias):
        try:
            print(f"[正常] {a['alias']}：{providers.make(store, a).check()}")
        except Exception as e:
            ok = False
            print(f"[失败] {a['alias']}：{e if isinstance(e, MailHubError) else type(e).__name__}")
    return ok


def remove(store, alias):
    store.account(alias)
    n = store.one("SELECT COUNT(*) AS n FROM drafts WHERE account=? AND status='draft'", alias)["n"]
    if n:
        raise MailHubError(f"{alias} 还有 {n} 封未处理的 MailHub 草稿。请先发送或放弃它们。")
    for k in ("password", "msal", "google"):
        secrets.delete(f"{alias}/{k}")
    with store.tx() as c:
        c.execute("DELETE FROM accounts WHERE alias=?", (alias,))
        store.log(c, "remove_account", alias)


def clean(store, days):
    """Delete staged copies that no open draft uses."""
    used = {x for d in store.all("SELECT attachments FROM drafts WHERE status='draft'") for x in d["attachments"]}
    n = 0
    for r in store.all("SELECT * FROM staged WHERE created < ?", time.time() - days * 86400):
        if r["id"] not in used:
            for sub in ("staging", "downloads"):
                shutil.rmtree(store.base / sub / r["id"], ignore_errors=True)
            n += 1
    return n


def main(argv=None):
    for f in (sys.stdout, sys.stderr):
        if hasattr(f, "reconfigure"):
            f.reconfigure(errors="replace")
    p = argparse.ArgumentParser(prog="mailhub", description="本机多邮箱助手")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="启动 MCP 服务（由客户端调用）")
    s.add_argument("--client", default="unknown")
    sub.add_parser("setup", help="设置向导")
    s = sub.add_parser("add", help="添加账号")
    s.add_argument("alias"), s.add_argument("address"), s.add_argument("--type", choices=PRESETS, required=True)
    s.add_argument("--username"), s.add_argument("--client-id"), s.add_argument("--client-file")
    s.add_argument("--imap-host"), s.add_argument("--smtp-host")
    for name, h in (("login", "登录或重新登录"), ("remove", "移除账号及其凭据")):
        sub.add_parser(name, help=h).add_argument("alias")
    s = sub.add_parser("allow", help="设置权限")
    s.add_argument("alias"), s.add_argument("permission", choices=["read", "draft", "send", "organize"]), s.add_argument("state", choices=["on", "off"])
    s = sub.add_parser("roots", help="管理开放目录")
    s.add_argument("action", choices=["list", "add", "remove"]), s.add_argument("path", nargs="?")
    sub.add_parser("accounts", help="列出账号")
    sub.add_parser("check", help="测试账号连接").add_argument("alias", nargs="?")
    s = sub.add_parser("clients", help="接入 Claude 和 Codex")
    s.add_argument("action", choices=["install", "remove", "status"]), s.add_argument("which", nargs="?", default="all", choices=["all", "claude", "codex"])
    sub.add_parser("tick", help="执行一次后台任务（由 Windows 计划任务调用）")
    s = sub.add_parser("background", help="后台任务")
    s.add_argument("action", choices=["install", "remove"])
    s = sub.add_parser("log", help="查看操作记录")
    s.add_argument("-n", type=int, default=30)
    s = sub.add_parser("clean", help="清理旧附件副本")
    s.add_argument("--days", type=int, default=30)
    a = p.parse_args(argv)
    if a.cmd == "serve":
        from .server import build
        return build(a.client).run("stdio")
    if a.cmd == "clients":
        r = clients.status() if a.action == "status" else clients.change(a.action == "install", a.which, home())
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return
    if a.cmd == "tick":
        from .core import Hub
        Hub(client="background").tick()
        return
    store = Store(client="cli")
    try:
        if a.cmd == "background":
            from . import background
            background.install() if a.action == "install" else background.remove()
            print("已完成。")
            return
        if a.cmd == "setup":
            setup(store)
        elif a.cmd == "add":
            extra = {k: v for k, v in (("client_id", a.client_id), ("client_file", a.client_file), ("imap_host", a.imap_host), ("smtp_host", a.smtp_host)) if v}
            add(store, a.alias, a.type, a.address, a.username, extra)
            print(f"已添加 {a.alias}。下一步：mailhub login {a.alias}。发送权限默认关闭。")
        elif a.cmd == "login":
            print("登录成功：", login(store, a.alias))
        elif a.cmd == "remove":
            remove(store, a.alias)
            print("已移除，并删除本机凭据。")
        elif a.cmd == "allow":
            allow(store, a.alias, a.permission, a.state == "on")
            print("已更新。")
        elif a.cmd == "roots":
            if a.action != "list" and not a.path:
                raise MailHubError("请给出目录。")
            if a.action == "add":
                add_root(store, a.path)
            elif a.action == "remove":
                with store.tx() as c:
                    if not c.execute("DELETE FROM roots WHERE path=? COLLATE NOCASE", (a.path,)).rowcount:
                        raise MailHubError("没有开放过这个目录。")
            for r in store.all("SELECT path FROM roots"):
                print(r["path"])
        elif a.cmd == "accounts":
            for x in store.all("SELECT * FROM accounts ORDER BY alias"):
                print(f"{x['alias']}  {x['address']}  {x['provider']}  读{x['can_read']} 草稿{x['can_draft']} 发送{x['can_send']}")
        elif a.cmd == "check":
            sys.exit(0 if check(store, a.alias) else 1)
        elif a.cmd == "log":
            from .store import iso
            for e in reversed(store.all("SELECT * FROM events ORDER BY ts DESC LIMIT ?", a.n)):
                print(iso(e["ts"]), e["client"], e["action"], e["account"] or "", e["draft_id"] or "", e["detail"] or "")
        elif a.cmd == "clean":
            print(f"已清理 {clean(store, a.days)} 份附件副本。")
    except MailHubError as e:
        print("未完成：", e, file=sys.stderr)
        sys.exit(1)
    except (KeyboardInterrupt, EOFError):
        print("\n已取消。")
        sys.exit(130)
