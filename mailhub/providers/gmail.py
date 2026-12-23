"""Gmail through the Gmail API with OAuth."""
import base64
import json
from urllib.parse import quote

from .. import mime, secrets
from ..errors import AuthNeeded
from ..i18n import tr
from .http import HttpProvider

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]  # read, draft, send, label, trash; no permanent deletion


def login(client_file):
    from google_auth_oauthlib.flow import InstalledAppFlow
    return InstalledAppFlow.from_client_secrets_file(client_file, SCOPES).run_local_server(port=0, prompt="consent").to_json()


class Gmail(HttpProvider):
    base = "https://gmail.googleapis.com/gmail/v1/users/me"
    upload = "https://gmail.googleapis.com/upload/gmail/v1/users/me"

    def token(self):
        from google.auth.exceptions import RefreshError, TransportError
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        raw = secrets.get(f"{self.alias}/google")
        if not raw:
            raise AuthNeeded(tr("{0} 尚未登录。请用户在本机运行：mailhub login {1}", self.alias, self.alias))
        c = Credentials.from_authorized_user_info(json.loads(raw), SCOPES)
        if not c.valid:
            try:
                c.refresh(Request())
            except TransportError:
                from ..errors import Offline
                raise Offline(tr("{0}：无法连接 Google", self.alias)) from None
            except RefreshError:
                raise AuthNeeded(tr("{0} 的 Google 授权已过期。请用户在本机运行：mailhub login {1}", self.alias, self.alias)) from None
            secrets.put(f"{self.alias}/google", c.to_json())
        return c.token

    def check(self):
        return {"address": self.call("GET", "/profile").json()["emailAddress"]}

    def search(self, q):
        clean = lambda s: '"' + s.replace('"', " ").strip() + '"'
        t = [q["text"].replace('"', " ")] if q["text"] else []
        t += [f"{k}:{clean(v)}" for k, v in (("from", q["sender"]), ("subject", q["subject"])) if v]
        t += [f"after:{q['since'][:10].replace('-', '/')}"] if q["since"] else []
        t += [f"before:{q['before'][:10].replace('-', '/')}"] if q["before"] else []
        t += ["has:attachment"] if q["has_attachment"] else []
        t += ["is:unread"] if q["unread"] else []
        t.append({"inbox": "in:inbox", "sent": "in:sent", "all": "-in:drafts"}.get(q["folder"], "-in:drafts"))
        p = {"q": " ".join(t), "maxResults": q["limit"]}
        if q["folder"] not in ("inbox", "sent", "all"):
            p["labelIds"] = q["folder"]
        out = []
        for i in self.call("GET", "/messages", params=p).json().get("messages", []):
            m = self.call("GET", f"/messages/{i['id']}", params={"format": "metadata", "metadataHeaders": ["From", "To", "Subject", "Date"]}).json()
            raw = "\r\n".join(f"{h['name']}: {h['value']}" for h in m["payload"].get("headers", [])) + "\r\n\r\n"
            h = mime.parse(raw.encode("utf-8"))
            out.append({"id": m["id"], "folder": q["folder"], "from": h["from"], "to": h["to"], "subject": h["subject"], "date": h["date"],
                        "unread": "UNREAD" in m.get("labelIds", []), "has_attachment": m["payload"].get("mimeType") == "multipart/mixed", "thread": m.get("threadId") or m["id"]})
        return out, []

    def get(self, rid):
        r = self.call("GET", f"/messages/{quote(rid, safe='')}", params={"format": "raw"}).json()["raw"]
        return base64.urlsafe_b64decode(r + "=" * (-len(r) % 4))

    def thread_id(self, rid):
        return self.call("GET", f"/messages/{quote(rid, safe='')}", params={"format": "minimal"}).json()["threadId"]

    def thread(self, rid):
        r = self.call("GET", f"/threads/{self.thread_id(rid)}", params={"format": "minimal"}).json()
        return [m["id"] for m in r["messages"] if "DRAFT" not in m.get("labelIds", [])]

    def folders(self):
        return [{"name": x["name"], "id": x["id"]} for x in self.call("GET", "/labels").json().get("labels", [])]

    def organize(self, ids, action, folder):
        add, drop = {"read": ([], ["UNREAD"]), "unread": (["UNREAD"], []), "star": (["STARRED"], []), "unstar": ([], ["STARRED"]),
                     "archive": ([], ["INBOX"]), "move": ([folder], ["INBOX"]), "trash": ([], [])}[action]
        for i in ids:
            if action == "trash":
                self.call("POST", f"/messages/{quote(i, safe='')}/trash")
            else:
                self.call("POST", f"/messages/{quote(i, safe='')}/modify", json={"addLabelIds": add, "removeLabelIds": drop})

    def save_draft(self, payload, old_id, thread):
        meta = {"message": {"threadId": thread["provider_thread"]} if thread.get("provider_thread") else {}}
        b = "mailhub-" + payload["message_id"].strip("<>").split("@")[0].replace(".", "-")
        body = (f"--{b}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{json.dumps(meta)}\r\n"
                f"--{b}\r\nContent-Type: message/rfc822\r\n\r\n").encode() + payload["mime"] + f"\r\n--{b}--\r\n".encode()
        kw = dict(params={"uploadType": "multipart"}, content=body, headers={"Content-Type": f'multipart/related; boundary="{b}"'})
        r = self.call("PUT", f"{self.upload}/drafts/{old_id}", missing_ok=True, **kw) if old_id else None
        d = (r or self.call("POST", f"{self.upload}/drafts", **kw)).json()
        return d["id"], d["message"]["id"]

    def draft_rev(self, rid):
        r = self.call("GET", f"/drafts/{rid}", missing_ok=True, params={"format": "minimal"})
        return r.json()["message"]["id"] if r is not None else None

    def delete_draft(self, rid):
        self.call("DELETE", f"/drafts/{rid}", missing_ok=True)

    def send(self, payload, recipients, remote_id):
        r = self.call("POST", "/drafts/send", sending=True, json={"id": remote_id}).json()
        return {"provider_id": r["id"], "sent_copy": "SENT" in r.get("labelIds", [])}

    def find_sent(self, message_id, remote_id):
        r = self.call("GET", "/messages", params={"q": f"in:sent rfc822msgid:{message_id.strip('<>')}"}).json().get("messages")
        return r[0]["id"] if r else None
