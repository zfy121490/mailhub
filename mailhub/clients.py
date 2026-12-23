"""Add or remove the MailHub entry in the client configurations. Every change is backed up first."""
import json
import os
import shutil
import sys
import time
import tomllib
from pathlib import Path

from .i18n import tr

BEGIN, END = "# >>> MailHub >>>", "# <<< MailHub <<<"


def claude_path():
    return Path(os.environ.get("MAILHUB_CLAUDE_CONFIG") or Path(os.environ["APPDATA"]) / "Claude" / "claude_desktop_config.json")


def codex_path():
    return Path(os.environ.get("MAILHUB_CODEX_CONFIG") or Path.home() / ".codex" / "config.toml")


def _args(client):
    return ["-X", "utf8", "-m", "mailhub", "serve", "--client", client]


def _write(p: Path, text: str, backups: Path):
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists():
        backups.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, backups / f"{p.name}.{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10**6:06d}.bak")
    tmp = p.with_name(p.name + ".mailhub-tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, p)


def _claude(install, backups):
    p = claude_path()
    d = json.loads(p.read_text("utf-8-sig")) if p.exists() else {}
    servers = d.setdefault("mcpServers", {})
    entry = {"command": sys.executable, "args": _args("claude")}
    if (servers.get("mailhub") == entry) if install else ("mailhub" not in servers):
        return "unchanged"
    if install:
        servers["mailhub"] = entry
    else:
        del servers["mailhub"]
    _write(p, json.dumps(d, ensure_ascii=False, indent=2) + "\n", backups)
    return "installed" if install else "removed"


def _codex(install, backups):
    p = codex_path()
    text = p.read_bytes().decode("utf-8-sig") if p.exists() else ""
    before = tomllib.loads(text)
    new = text
    if BEGIN in text:
        head, rest = text.split(BEGIN, 1)
        if END not in rest:
            raise SystemExit(tr("{0} 中的 MailHub 标记不完整，未修改。", p))
        new = head.rstrip() + "\n" + rest.split(END, 1)[1].lstrip("\r\n")
    elif "mailhub" in before.get("mcp_servers", {}):
        raise SystemExit(tr("{0} 中已有手工添加的 mailhub 条目，未修改。", p))
    if install:
        block = f"{BEGIN}\n[mcp_servers.mailhub]\ncommand = {json.dumps(sys.executable)}\nargs = {json.dumps(_args('codex'))}\n" \
                f"startup_timeout_sec = 30\ntool_timeout_sec = 180\n{END}\n"
        new = new.rstrip() + "\n\n" + block
    want = {**before, "mcp_servers": {k: v for k, v in before.get("mcp_servers", {}).items() if k != "mailhub"}}
    got = tomllib.loads(new)
    entry = got.get("mcp_servers", {}).pop("mailhub", None)
    got.setdefault("mcp_servers", {})
    if got != want or bool(entry) != install:
        raise SystemExit(tr("自检失败：其他 Codex 设置会受影响，未修改。"))
    if new.replace("\r\n", "\n").strip() == text.replace("\r\n", "\n").strip():
        return "unchanged"
    _write(p, new.replace("\r\n", "\n"), backups)
    return "installed" if install else "removed"


def change(install: bool, which: str, base: Path):
    out = {}
    if which in ("claude", "all"):
        out["claude"] = (_claude(install, base / "backups"), str(claude_path()))
    if which in ("codex", "all"):
        out["codex"] = (_codex(install, base / "backups"), str(codex_path()))
    return out


def status():
    c, x = claude_path(), codex_path()
    return {"claude": c.exists() and "mailhub" in json.loads(c.read_text("utf-8-sig")).get("mcpServers", {}),
            "codex": x.exists() and "mailhub" in tomllib.loads(x.read_bytes().decode("utf-8-sig")).get("mcp_servers", {})}
