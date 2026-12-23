"""Outlook and Gmail adapters against simulated HTTP services."""
import base64
import json
import re

import httpx
import pytest

from mailhub import mime
from mailhub.cli import add, allow
from mailhub.providers.gmail import Gmail
from mailhub.providers.graph import Graph


class FakeGraph:
    def __init__(self):
        self.m, self.n, self.sends, self.fault, self.up = {}, 0, 0, None, b""

    def __call__(self, r):
        assert r.headers.get("authorization") == "Bearer t" or r.url.host == "upload.example"
        path = r.url.path.replace("/v1.0", "")
        if r.url.host == "upload.example":
            assert "authorization" not in r.headers
            self.up += r.content
            return httpx.Response(200, json={})
        if path == "/me/messages" and r.method == "POST":
            self.n += 1
            i = f"id{self.n}"
            self.m[i] = {"raw": base64.b64decode(r.content), "isDraft": True, "changeKey": f"k{self.n}", "att": []}
            return httpx.Response(201, json={"id": i})
        i = re.match(r"/me/messages/(id\d+)", path)[1]
        if i not in self.m:
            return httpx.Response(404, json={"error": {"code": "ErrorItemNotFound"}})
        if path.endswith("/send"):
            if self.fault == "timeout":
                raise httpx.ReadTimeout("x")
            self.sends += 1
            self.m[i]["isDraft"] = False
            if self.fault == "accepted_timeout":
                raise httpx.ReadTimeout("x")
            return httpx.Response(202)
        if path.endswith("createUploadSession"):
            self.m[i]["att"].append(json.loads(r.content)["AttachmentItem"]["name"])
            return httpx.Response(201, json={"uploadUrl": "https://upload.example/s"})
        if path.endswith("$value"):
            return httpx.Response(200, content=self.m[i]["raw"])
        if r.method == "DELETE":
            del self.m[i]
            return httpx.Response(204)
        return httpx.Response(200, json={k: self.m[i][k] for k in ("isDraft", "changeKey")})


class FakeGmail:
    def __init__(self):
        self.d, self.n, self.sent, self.fault = {}, 0, {}, None

    def __call__(self, r):
        path = r.url.path.split("/users/me")[1]
        if path.startswith("/drafts") and r.method in ("POST", "PUT") and path != "/drafts/send":
            assert "/upload/" in r.url.path
            raw = r.content.split(b"message/rfc822\r\n\r\n", 1)[1].rsplit(b"\r\n--mailhub-", 1)[0]
            self.n += 1
            i = path.split("/")[2] if r.method == "PUT" else f"r{self.n}"
            if r.method == "PUT" and i not in self.d:
                return httpx.Response(404, json={"error": {"code": 404}})
            self.d[i] = {"id": f"m{self.n}", "raw": raw}
            return httpx.Response(200, json={"id": i, "message": {"id": f"m{self.n}"}})
        if path == "/drafts/send":
            if self.fault:
                return httpx.Response(self.fault, json={"error": {"status": "X"}})
            m = self.d.pop(json.loads(r.content)["id"])
            self.sent[m["id"]] = m["raw"]
            return httpx.Response(200, json={"id": m["id"], "labelIds": ["SENT"]})
        if path == "/messages":
            q = r.url.params["q"].split("rfc822msgid:")[1].encode()
            return httpx.Response(200, json={"messages": [{"id": i} for i, raw in self.sent.items() if q in raw]})
        i = path.split("/")[2]
        return httpx.Response(200, json={"message": {"id": self.d[i]["id"]}}) if i in self.d else httpx.Response(404)


@pytest.fixture(params=["outlook", "gmail"])
def svc(env, request, monkeypatch):
    kind = request.param
    fake, cls = (FakeGraph(), Graph) if kind == "outlook" else (FakeGmail(), Gmail)
    monkeypatch.setattr(cls, "transport", httpx.MockTransport(fake))
    monkeypatch.setattr(cls, "token", lambda self: "t")
    add(env.store, kind, kind, f"me@{kind}.example")
    allow(env.store, kind, "send", True)
    env.fake, env.kind = fake, kind
    return env


def drafts(e):
    return [x["raw"] for x in (e.fake.m if e.kind == "outlook" else e.fake.d).values() if x.get("isDraft", True)]


def test_draft_update_send(svc):
    d = svc.create_draft(svc.kind, ["a@example.org"], subject="日本語", body="v1", attachments=[str(svc.docs / "2026-12 学会" / "宿泊証明書.txt")])
    d = svc.update_draft(d["draft_id"], 1, body="v2")
    assert not d["warnings"]
    raw, = drafts(svc)
    assert mime.parse(raw)["body"] == "v2" and mime.parse(raw)["attachments"][0]["name"] == "宿泊証明書.txt"
    assert svc.send_draft(d["draft_id"], 2, svc.kind, "发")["state"] == "accepted" and not drafts(svc)
    assert "note" in svc.send_draft(d["draft_id"], 2, svc.kind, "发")


def test_edited_elsewhere_is_not_overwritten_or_sent(svc):
    d = svc.create_draft(svc.kind, ["a@example.org"], subject="s", body="b")
    x = next(iter((svc.fake.m if svc.kind == "outlook" else svc.fake.d).values()))
    x["changeKey" if svc.kind == "outlook" else "id"] = "changed"
    assert svc.send_draft(d["draft_id"], 1, svc.kind, "发")["state"] == "rejected"
    with pytest.raises(Exception, match="直接改过"):
        svc.update_draft(d["draft_id"], 1, body="c")
    assert svc.update_draft(d["draft_id"], 1, body="c", overwrite_external_changes=True)["version"] == 2


def test_unclear_results(svc):
    d = svc.create_draft(svc.kind, ["a@example.org"], subject="s", body="b")
    svc.fake.fault = "timeout" if svc.kind == "outlook" else 503
    assert svc.send_draft(d["draft_id"], 1, svc.kind, "发")["state"] == "unknown"
    svc.fake.fault = None
    assert svc.get_send_status(d["draft_id"])["state"] == "unknown"
    with svc.store.tx() as c:
        c.execute("UPDATE sends SET updated=updated-200")
    assert svc.get_send_status(d["draft_id"])["state"] == "rejected"  # the untouched draft proves that it was not sent
    assert svc.send_draft(d["draft_id"], 1, svc.kind, "发")["state"] == "accepted"


def test_outlook_accepted_but_timed_out_and_large_file(env, monkeypatch):
    fake = FakeGraph()
    monkeypatch.setattr(Graph, "transport", httpx.MockTransport(fake))
    monkeypatch.setattr(Graph, "token", lambda self: "t")
    add(env.store, "outlook", "outlook", "me@outlook.example")
    allow(env.store, "outlook", "send", True)
    big = env.docs / "大.bin"
    big.write_bytes(bytes(range(256)) * 20_000)
    d = env.create_draft("outlook", ["a@example.org"], subject="s", body="b", attachments=[str(big)])
    assert fake.up == big.read_bytes() and fake.m["id1"]["att"] == ["大.bin"] and not d["warnings"]
    fake.fault = "accepted_timeout"
    assert env.send_draft(d["draft_id"], 1, "outlook", "发")["state"] == "accepted" and fake.sends == 1


def test_organize_requests(env, monkeypatch):
    seen = []

    def fake(r):
        seen.append((r.method, "/" + r.url.path.split("/me/")[-1], json.loads(r.content) if r.content else None))
        return httpx.Response(200, json={})
    for cls in (Graph, Gmail):
        monkeypatch.setattr(cls, "transport", httpx.MockTransport(fake))
        monkeypatch.setattr(cls, "token", lambda self: "t")
    add(env.store, "outlook", "outlook", "me@outlook.example")
    add(env.store, "gmail", "gmail", "me@gmail.example")
    for a in ("read", "archive", "trash"):
        env.organize_mail(["outlook:x", "gmail:y"], a, user_instruction="整理")
    assert seen == [
        ("PATCH", "/messages/x", {"isRead": True}), ("POST", "/messages/y/modify", {"addLabelIds": [], "removeLabelIds": ["UNREAD"]}),
        ("POST", "/messages/x/move", {"destinationId": "archive"}), ("POST", "/messages/y/modify", {"addLabelIds": [], "removeLabelIds": ["INBOX"]}),
        ("POST", "/messages/x/move", {"destinationId": "deleteditems"}), ("POST", "/messages/y/trash", None)]
