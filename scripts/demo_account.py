"""Add a simulated mailbox and the fictional files in demo/ so that both clients can be tried without a real account."""
import sys
from email.message import EmailMessage
from pathlib import Path

from mailhub.cli import add, add_root, allow
from mailhub.core import Hub

hub = Hub(client="cli")
if not hub.store.one("SELECT 1 FROM accounts WHERE alias='demo'"):
    add(hub.store, "demo", "demo", "demo@mailhub.invalid")
    allow(hub.store, "demo", "send", True)
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = "会計係（架空） <office@mailhub.invalid>", "demo@mailhub.invalid", "学会の宿泊費精算について"
    m["Date"], m["Message-ID"] = "Mon, 14 Dec 2026 10:00:00 +0900", "<demo-1@mailhub.invalid>"
    m.set_content("12月の学会の宿泊領収書と宿泊証明書をお送りください。")
    hub.provider("demo").add("inbox", m.as_bytes())
print("模拟账号 demo 可用；测试文件：", add_root(hub.store, str(Path(__file__).resolve().parent.parent / "demo")))
