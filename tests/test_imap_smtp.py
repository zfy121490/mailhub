"""The JAIST/QQ adapter against real IMAP and SMTP protocol servers on this computer (Linux/WSL: pymap has no Windows support)."""
import imaplib
import smtplib
import socket
import subprocess
import sys
import time
from email.message import EmailMessage

import pytest

pytest.importorskip("pymap")
from aiosmtpd.controller import Controller

from mailhub import mime, secrets
from mailhub.cli import add, allow


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Inbox:
    def __init__(self):
        self.got, self.refuse, self.drop = [], None, False

    async def handle_RCPT(self, server, session, envelope, address, options):
        if address == self.refuse:
            return "550 no such user"
        envelope.rcpt_tos.append(address)
        return "250 OK"

    async def handle_DATA(self, server, session, envelope):
        self.got.append((envelope.mail_from, list(envelope.rcpt_tos), envelope.content))
        if self.drop:
            server.transport.close()
        return "250 accepted"


@pytest.fixture
def box(env, monkeypatch):
    port = free_port()
    p = subprocess.Popen([sys.executable, "-c", "from pymap.main import main; main()", "--host", "127.0.0.1", "--port", str(port), "--no-tls", "--no-service", "admin", "dict",
                          "--demo-data", "--demo-user", "me", "--demo-password", "pw"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    monkeypatch.setattr(imaplib, "IMAP4_SSL", lambda h, p, ssl_context, timeout: imaplib.IMAP4(h, p, timeout))
    monkeypatch.setattr(secrets, "get", lambda name: "pw")
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
            break
        except OSError:
            time.sleep(0.05)
    inbox = Inbox()
    smtp = Controller(inbox, hostname="127.0.0.1", port=free_port())
    smtp.start()
    add(env.store, "school", "imap", "me@school.example", "me", {
        "imap_host": "127.0.0.1", "imap_port": port, "smtp_host": "127.0.0.1", "smtp_port": smtp.port,
        "smtp_security": "none-local-test", "append_sent": True})
    allow(env.store, "school", "send", True)
    m = imaplib.IMAP4("127.0.0.1", port)
    m.login("me", "pw")
    for f in ("Drafts",):
        m.create(f)
    x = EmailMessage()
    x["From"], x["To"], x["Subject"] = "事務 <office@example.org>", "me@school.example", "宿泊費について"
    x["Date"], x["Message-ID"] = "Tue, 01 Dec 2026 10:00:00 +0900", "<q1@example.org>"
    x.set_content("精算してください")
    x.add_attachment(b"%PDF", maintype="application", subtype="pdf", filename="規程.pdf")
    m.append("INBOX", None, None, x.as_bytes())
    m.append("Drafts", r"(\Draft)", None, b"Message-ID: <users-own@x>\r\nSubject: own\r\n\r\nkeep")
    env.imap, env.inbox = m, inbox
    yield env
    smtp.stop()
    m.shutdown()
    p.terminate()
    p.wait()


def count(env, folder):
    return int(env.imap.select(folder, readonly=True)[1][0])


def test_draft_send_and_sent_copy(box):
    env = box
    assert env.provider("school").check()["folders"] == {"drafts": "Drafts", "sent": "Sent"}
    sent0 = count(env, "Sent")
    d = env.create_draft("school", ["会計 <a@example.org>"], bcc=["b@example.org"], subject="精算", body="本文\n.\n..dots",
                         attachments=[str(env.docs / "2026-12 学会" / "宿泊領収書.txt")])
    assert not d["warnings"], d["warnings"]
    d = env.update_draft(d["draft_id"], 1, body="本文2\n.\n..dots")
    assert not d["warnings"] and count(env, "Drafts") == 2  # the user's own draft and exactly one of ours
    s = env.send_draft(d["draft_id"], 2, "school", "发送")
    assert s["state"] == "accepted" and s["sent_copy_found"] and not s["detail"], s
    (sender, rcpt, raw), = env.inbox.got
    m = mime.parse(raw)
    assert sender == "me@school.example" and rcpt == ["a@example.org", "b@example.org"] and b"b@example.org" not in raw
    assert m["subject"] == "精算" and m["body"] == "本文2\n.\n..dots" and m["attachments"][0]["name"] == "宿泊領収書.txt"
    assert m["attachments"][0]["data"] == (env.docs / "2026-12 学会" / "宿泊領収書.txt").read_bytes()
    assert count(env, "Drafts") == 1 and count(env, "Sent") == sent0 + 1


def test_search_read_reply(box):
    env = box
    for q in ({"text": "精算"}, {"subject": "宿泊費"}, {"subject": "宿泊費", "since": "2026-01-01"}, {"has_attachment": True, "sender": "office"}):
        r = env.search_mail(["school"], **q)
        assert any(m["subject"] == "宿泊費について" for m in r["messages"]), (q, r)
    ref = next(m["ref"] for m in r["messages"] if m["subject"] == "宿泊費について")
    msg = env.read_message(ref)["message"]
    assert msg["body"] == "精算してください" and msg["attachments"][0]["name"] == "規程.pdf"
    d = env.create_draft(mode="reply", source_ref=ref, body="承知しました")
    env.send_draft(d["draft_id"], 1, "school", "发送")
    assert b"In-Reply-To: <q1@example.org>" in env.inbox.got[0][2]
    assert env.read_thread(ref)["total"] == 2


def test_refused_recipient_sends_to_nobody(box):
    box.inbox.refuse = "bad@example.org"
    d = box.create_draft("school", ["a@example.org", "bad@example.org"], subject="s", body="b")
    s = box.send_draft(d["draft_id"], 1, "school", "发送")
    assert s["state"] == "rejected" and "bad@example.org" in s["detail"] and not box.inbox.got


def test_connection_lost_after_data(box):
    box.inbox.drop = True
    d = box.create_draft("school", ["a@example.org"], subject="s", body="b")
    assert box.send_draft(d["draft_id"], 1, "school", "发送")["state"] == "unknown"
    assert box.send_draft(d["draft_id"], 1, "school", "发送")["state"] == "unknown" and len(box.inbox.got) == 1


def test_draft_edited_in_webmail_blocks_send(box):
    d = box.create_draft("school", ["a@example.org"], subject="s", body="b")
    box.imap.select("Drafts")
    n = box.imap.search(None, "HEADER", "Message-ID", "mailhub.")[1][0]
    box.imap.store(n, "+FLAGS", r"(\Deleted)")
    box.imap.expunge()
    assert box.send_draft(d["draft_id"], 1, "school", "发送")["state"] == "rejected" and not box.inbox.got


def test_organize_on_a_real_protocol(box):
    env = box
    env.imap.create("Archive")
    find = lambda f="inbox": [m["ref"] for m in env.search_mail(["school"], subject="宿泊費", folder=f)["messages"]]
    assert "Trash" in {f["id"] for f in env.list_mail_folders("school")["folders"]}
    env.organize_mail(find(), "read")
    assert not env.search_mail(["school"], subject="宿泊費", unread=True)["messages"]
    n = count(env, "INBOX")
    env.organize_mail(find(), "archive", user_instruction="归档")
    assert not find() and len(find("Archive")) == 1 and count(env, "INBOX") == n - 1
    r = env.organize_mail(find("Archive"), "trash", user_instruction="删")  # this server's own Trash is read-only
    assert "拒绝" in r["failed"]["school"] and not r["done"] and len(find("Archive")) == 1
    env.imap.delete("Trash"), env.imap.create("Trash")
    assert env.organize_mail(find("Archive"), "trash", user_instruction="删")["done"] == {"school": 1}
    assert not find("Archive") and len(find("Trash")) == 1
    env.organize_mail(find("Trash"), "move", "INBOX", user_instruction="移回")
    assert len(find()) == 1


def test_follow_ups_on_a_real_protocol(box):
    r = box.follow_ups(days=90, accounts=["school"])
    ref = next(m["ref"] for m in r["need_my_reply"] if m["subject"] == "宿泊費について")
    d = box.create_draft(mode="reply", source_ref=ref, body="承知しました")
    box.send_draft(d["draft_id"], 1, "school", "发")
    r = box.follow_ups(days=90, wait_days=0, accounts=["school"])
    assert not any(m["subject"] == "宿泊費について" for m in r["need_my_reply"])
    assert any(m["subject"] == "Re: 宿泊費について" for m in r["waiting_for_them"])


def test_thread_when_the_server_ignores_references(box, monkeypatch):
    """QQ Mail answers a References search with every message in the folder."""
    from mailhub.providers.imap_smtp import ImapSmtp
    ref = next(m["ref"] for m in box.search_mail(["school"], subject="宿泊費")["messages"])
    d = box.create_draft(mode="reply", source_ref=ref, body="承知しました")
    box.send_draft(d["draft_id"], 1, "school", "发")
    real = ImapSmtp._uids
    monkeypatch.setattr(ImapSmtp, "_uids", lambda self, m, args, lit=None: real(self, m, ["ALL"] if "References" in args else args, lit))
    assert [m["subject"] for m in box.read_thread(ref)["messages"]] == ["宿泊費について", "Re: 宿泊費について"]
