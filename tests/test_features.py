import asyncio
import io
import json
import os
import time
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import format_datetime
from pathlib import Path

import pytest
from conftest import fault, sent_calls

from mailhub import background, mime
from mailhub.cli import allow
from mailhub.errors import MailHubError

DEMO = Path(__file__).parent.parent / "demo" / "2026-12 学会"


def mail(hub, sender="林先生 <lim@example.org>", subject="相談", mid="<m1@example.org>", days=1, to="me@jaist.example", files=(), folder="inbox", **h):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Message-ID"] = sender, to, subject, mid
    m["Date"] = format_datetime(datetime.now().astimezone() - timedelta(days=days, minutes=5))
    for k, v in h.items():
        m[k.replace("_", "-")] = v
    m.set_content("本文")
    for name, data in files:
        m.add_attachment(data, maintype="application", subtype="octet-stream", filename=name)
    return "jaist:" + hub.provider("jaist").add(folder, m.as_bytes())


def draft(env, **k):
    return env.create_draft(**{"account": "jaist", "to": ["a@example.org"], "subject": "件名", "body": "本文", **k})


def soon(**k):
    return (datetime.now() + timedelta(**k)).isoformat(timespec="minutes")


def test_name_signature_and_markdown(env):
    env.set_identity("jaist", "趙 テスト", "--\n趙 テスト\nJAIST")
    d = draft(env, body="以下の通りです。\n\n| 項目 | 金額 |\n|---|---|\n| 宿泊 | 12,000円 |\n\n<script>x</script>", format="markdown")
    assert d["from"] == "趙 テスト <me@jaist.example>" and d["body"].endswith("JAIST")
    s = env.send_draft(d["draft_id"], 1, "jaist", "发")
    raw = env.provider("jaist").get(s["provider_id"])
    m = mime.parse(raw)
    assert m["from"] == ["趙 テスト <me@jaist.example>"] and "| 宿泊 |" in m["body"]
    html = mime.BytesParser(policy=mime.policy.default).parsebytes(raw).get_body(("html",)).get_content()
    assert "<td>宿泊</td>" in html and "<script>" not in html
    r = env.create_draft(mode="reply", source_ref=mail(env), body="承知しました。")
    assert r["body"].index("JAIST") < r["body"].index("> 本文")
    assert "JAIST" not in env.create_draft("jaist", ["a@example.org"], body="x", signature=False)["body"]
    with pytest.raises(MailHubError):
        env.set_identity("jaist", "a\r\nBcc: x@example.org")


def test_read_incoming_attachments(env):
    from openpyxl import Workbook
    b, wb = io.BytesIO(), Workbook()
    wb.active.append(["提出期限", "2026-12-28"])
    wb.save(b)
    ref = mail(env, files=[("通知.pdf", (DEMO / "宿泊証明書.pdf").read_bytes()), ("一覧.xlsx", b.getvalue()), ("x.bin", b"\0")])
    ids = [a["id"] for a in env.read_message(ref)["message"]["attachments"]]
    assert "2026年12月5日" in env.read_attachment(ref, ids[0])["text"]
    assert "提出期限\t2026-12-28" in env.read_attachment(ref, ids[1])["text"]
    assert "note" in env.read_attachment(ref, ids[2])


@pytest.mark.skipif(os.name != "nt", reason="uses Windows text recognition")
def test_scans_are_recognized_and_searchable(env):
    import pypdfium2
    doc = pypdfium2.PdfDocument(DEMO / "宿泊領収書.pdf")
    im = doc[0].render(scale=3).to_pil().convert("RGB")
    doc.close()
    im.save(env.docs / "IMG_001.jpg")
    im.save(env.docs / "scan.pdf")
    for n in ("IMG_001.jpg", "scan.pdf"):
        r = env.peek_file(str(env.docs / n))
        assert "領収書" in r["text"] and "recognized" in r, r
    hit = env.find_files(query="架空ホテル金沢", search_content=True, ocr=True)
    assert {f["name"] for f in hit["files"]} == {"IMG_001.jpg", "scan.pdf"}
    assert not env.find_files(query="架空ホテル金沢", search_content=True)["files"]


def test_contacts(env):
    mail(env)
    r = env.find_contact("林")
    assert r["from_mail"][0]["address"] == "lim@example.org" and not r["saved"]
    env.save_contact("林教授", "Lim@example.org", "指导老师")
    assert env.find_contact("林教授")["saved"][0]["address"] == "lim@example.org"
    mail(env, sender="林先生 <fake@example.net>", mid="<m2@x>")
    assert "choose" in env.find_contact("林")
    env.delete_contact("lim@example.org")
    assert not env.find_contact("林")["saved"]


def test_organize(env):
    a, b = mail(env), mail(env, mid="<m2@x>")
    env.organize_mail([a], "read")
    assert [m["ref"] for m in env.search_mail(unread=True)["messages"]] == [b]
    with pytest.raises(MailHubError, match="明确指令"):
        env.organize_mail([a], "trash")
    env.organize_mail([a], "trash", user_instruction="删掉")
    env.organize_mail([b], "move", "学会", user_instruction="移过去")
    assert not env.search_mail()["messages"]
    assert [m["ref"] for m in env.search_mail(["jaist"], folder="学会")["messages"]] == [b]
    assert [m["ref"] for m in env.search_mail(["jaist"], folder="trash")["messages"]] == [a]
    allow(env.store, "jaist", "organize", False)
    with pytest.raises(MailHubError, match="未开放整理"):
        env.organize_mail([b], "read")
    with pytest.raises(MailHubError, match="50"):
        env.organize_mail([f"jaist:{i}" for i in range(51)], "read")


def test_follow_ups_and_digest(env):
    q = mail(env, subject="要回复", mid="<q@x>", days=0)
    mail(env, subject="已回复", mid="<r@x>", days=5)
    mail(env, sender="me@jaist.example", to="lim@example.org", subject="Re: 已回复", mid="<r2@x>", days=4, folder="sent",
         In_Reply_To="<r@x>", References="<r@x>")
    mail(env, sender="no-reply@shop.example", mid="<n@x>", days=0)
    f = env.follow_ups()
    assert [m["ref"] for m in f["need_my_reply"]] == [q] and f["automatic_or_group_mail_skipped"] == 1
    assert [m["subject"] for m in f["waiting_for_them"]] == ["Re: 已回复"]
    d = draft(env)
    g = env.get_digest()
    assert g["new_mail_count"] == 2 and g["unread_count"] == 2 and g["drafts_not_sent"][0]["draft_id"] == d["draft_id"]
    fault(env, "qq", "offline")
    assert "qq" in env.get_digest()["unavailable"]


def due(env, minutes=1):
    with env.store.tx() as c:
        c.execute("UPDATE schedules SET send_at=?", (time.time() - minutes * 60,))


def state(env, d):
    return next(s["state"] for s in env.list_scheduled(True)["scheduled"] if s["draft_id"] == d["draft_id"])


def test_scheduled_send(env):
    d = draft(env)
    s = env.schedule_send(d["draft_id"], 1, "jaist", soon(hours=1), "一小时后发")
    assert s["state"] == "pending" and env.preview_draft(d["draft_id"])["scheduled_for"]
    env.tick()
    assert sent_calls(env) == 0
    due(env)
    env.tick(), env.tick()
    assert state(env, d) == "sent" and sent_calls(env) == 1
    for bad in (soon(hours=-1), "明天"):
        with pytest.raises(MailHubError):
            env.schedule_send(draft(env, body=bad)["draft_id"], 1, "jaist", bad, "发")


def test_schedule_is_cancelled_by_edit_or_user(env):
    a, b = draft(env), draft(env, body="b")
    for x in (a, b):
        env.schedule_send(x["draft_id"], 1, "jaist", soon(hours=1), "发")
    assert any("已取消" in w for w in env.update_draft(a["draft_id"], 1, body="new")["warnings"])
    env.cancel_scheduled_send(b["draft_id"])
    due(env)
    env.tick()
    assert sent_calls(env) == 0 and state(env, a) == state(env, b) == "cancelled"


def test_schedule_retry_missed_and_unknown(env):
    a = draft(env)
    env.schedule_send(a["draft_id"], 1, "jaist", soon(hours=1), "发")
    due(env)
    fault(env, "jaist", "offline")
    env.tick()
    assert state(env, a) == "pending"
    due(env, 200)
    fault(env, "jaist")
    env.tick()
    assert state(env, a) == "missed" and sent_calls(env) == 0
    b = draft(env, body="b")
    env.schedule_send(b["draft_id"], 1, "jaist", soon(hours=1), "发")
    due(env)
    fault(env, "jaist", "timeout_lost")
    env.tick(), env.tick()
    assert state(env, b) == "unknown" and sent_calls(env) == 1


def test_schedule_respects_permission_removed_later(env):
    d = draft(env)
    env.schedule_send(d["draft_id"], 1, "jaist", soon(hours=1), "发")
    env.set_permission("jaist", "send", False, "关掉发送")
    due(env)
    env.tick()
    assert state(env, d) == "failed" and sent_calls(env) == 0


def test_daily_notice_once_and_without_contents(env, monkeypatch):
    seen = []
    monkeypatch.setattr(background, "toast", seen.append)
    mail(env, subject="秘密", days=0)
    env.configure_digest(True, "00:00")
    env.tick(), env.tick()
    assert len(seen) == 1 and "新邮件 1 封" in seen[0] and "秘密" not in seen[0]


def test_settings_need_the_user(env, tmp_path):
    for f in (lambda: env.set_permission("jaist", "send", True, ""), lambda: env.manage_file_folders("add", str(tmp_path), " "),
              lambda: env.add_account("qq", "x@qq.example", ""), lambda: env.remove_account("qq", "")):
        with pytest.raises(MailHubError, match="明确指令"):
            f()
    with pytest.raises(MailHubError, match="范围太大"):
        env.manage_file_folders("add", str(Path.home()), "开放全部")
    a = env.add_account("qq", "new@qq.example", "加上QQ", "qq2")["account"]
    assert not next(x for x in env.list_accounts()["accounts"] if x["alias"] == a)["permissions"]["send"]


def test_old_database_is_upgraded(tmp_path):
    import sqlite3

    from mailhub.store import SCHEMA, Store
    (tmp_path / "x").mkdir()
    c = sqlite3.connect(tmp_path / "x" / "mailhub.sqlite3")
    c.executescript(SCHEMA)
    c.execute("INSERT INTO accounts VALUES('a','demo','a@b.example','{}',1,1,0)")
    c.commit()
    c.close()
    assert Store(tmp_path / "x").account("a", "organize")["can_send"] == 0


def test_every_tool_can_be_called_by_the_ai(env, monkeypatch):
    from mcp.client import Client

    from mailhub import server
    opened = []
    monkeypatch.setattr(background, "open_login_window", opened.append)
    ref = mail(env, files=[("a.txt", "期限".encode())])
    att = env.read_message(ref)["message"]["attachments"][0]["id"]
    d1, d2, d3 = (draft(env, body=x)["draft_id"] for x in "123")
    f = str(env.docs / "2026-12 学会" / "宿泊領収書.txt")
    u = {"user_instruction": "用户说的"}
    calls = [
        ("list_accounts", {}), ("search_mail", {"text": "相談"}), ("read_message", {"ref": ref}), ("read_thread", {"ref": ref}),
        ("find_files", {"query": "領収書"}), ("peek_file", {"path": f}), ("stage_attachment", {"path": f}),
        ("save_attachment", {"ref": ref, "attachment_id": att}), ("read_attachment", {"ref": ref, "attachment_id": att}),
        ("create_draft", {"account": "qq", "to": ["a@example.org"], "subject": "s", "body": "b", "format": "markdown"}),
        ("update_draft", {"draft_id": d1, "base_version": 1, "body": "x"}), ("list_drafts", {}), ("preview_draft", {"draft_id": d1}),
        ("send_draft", {"draft_id": d1, "version": 2, "account": "jaist", **u}), ("get_send_status", {"draft_id": d1}),
        ("discard_draft", {"draft_id": d2, "version": 1}),
        ("schedule_send", {"draft_id": d3, "version": 1, "account": "jaist", "send_at": soon(hours=2), **u}), ("list_scheduled", {}),
        ("cancel_scheduled_send", {"draft_id": d3}), ("find_contact", {"name": "林"}), ("save_contact", {"name": "林", "address": "lim@example.org"}),
        ("delete_contact", {"address": "lim@example.org"}), ("list_mail_folders", {"account": "jaist"}),
        ("organize_mail", {"refs": [ref], "action": "archive", **u}), ("follow_ups", {}), ("get_digest", {}), ("configure_digest", {"enabled": True}),
        ("set_identity", {"account": "jaist", "display_name": "名"}), ("add_account", {"kind": "qq", "address": "z@qq.example", "alias": "z", **u}),
        ("open_login_window", {"account": "z"}), ("remove_account", {"account": "z", **u}),
        ("set_permission", {"account": "qq", "permission": "send", "enabled": False, **u}),
        ("suggest_file_folders", {"query": "MailHub"}), ("manage_file_folders", {"action": "remove", "path": str(env.docs), **u}),
        ("set_language", {"language": "zh", **u}), ("check_account", {"account": "jaist"}), ("get_activity", {}), ("clean_up", {}),
    ]
    monkeypatch.setattr("mailhub.cli.secrets.delete", lambda n: False)

    async def go():
        async with Client(server.build("claude", env.dir)) as c:
            names = {t.name for t in (await c.list_tools()).tools}
            assert names == {n for n, _ in calls} | {"resolve_send"}
            for n, a in calls:
                r = await c.call_tool(n, a)
                assert not r.is_error, (n, r.content[0].text)
                json.loads(r.content[0].text)
            r = await c.call_tool("resolve_send", {"draft_id": d1, "outcome": "sent", "user_statement": "发了"})
            assert r.is_error and "不需要人工核实" in r.content[0].text
    asyncio.run(go())
    assert opened == ["z"] and sent_calls(env) == 1
