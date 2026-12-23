"""Personal Outlook.com through Microsoft Graph with delegated OAuth."""
import base64
import json
from datetime import datetime
from urllib.parse import quote

from .. import secrets
from ..errors import AuthNeeded, MailHubError
from ..i18n import tr
from .http import HttpProvider

SCOPES = ["Mail.ReadWrite", "Mail.Send", "User.Read"]
AUTHORITY = "https://login.microsoftonline.com/consumers"
SMALL = 2_500_000


def app(alias, client_id):
    import msal
    cache = msal.SerializableTokenCache()
    if raw := secrets.get(f"{alias}/msal"):
        cache.deserialize(raw)
    return msal.PublicClientApplication(client_id, authority=AUTHORITY, token_cache=cache), cache


def login(alias, client_id, address):
    a, cache = app(alias, client_id)
    r = a.acquire_token_interactive(SCOPES, login_hint=address, prompt="select_account")
    if "access_token" not in r:
        raise AuthNeeded(tr("Microsoft 登录失败：{0}", r.get('error', 'unknown')))
    return r["access_token"], cache


class Graph(HttpProvider):
    base = "https://graph.microsoft.com/v1.0"

    def token(self):
        a, cache = app(self.alias, self.settings["client_id"])
        acc = a.get_accounts()
        r = a.acquire_token_silent(SCOPES, account=acc[0]) if acc else None
        if not r or "access_token" not in r:
            raise AuthNeeded(tr("{0} 需要重新登录。请用户在本机运行：mailhub login {1}", self.alias, self.alias))
        if cache.has_state_changed:
            secrets.put(f"{self.alias}/msal", cache.serialize())
        return r["access_token"]

    def extra_headers(self):
        return {"Prefer": 'IdType="ImmutableId"'}  # the id stays the same after sending, so a send can be verified

    def check(self):
        me = self.call("GET", "/me").json()
        return {"address": me.get("mail") or me.get("userPrincipalName")}

    def search(self, q):
        path = {"inbox": "/me/mailFolders/inbox/messages", "sent": "/me/mailFolders/sentitems/messages", "all": "/me/messages"}.get(
            q["folder"], f"/me/mailFolders/{quote(q['folder'], safe='')}/messages")
        clean = lambda s: s.replace('"', " ").replace("\\", " ").strip()
        kql = [clean(q["text"])] if q["text"] else []
        for k, v in (("from", q["sender"]), ("subject", q["subject"])):
            if v:
                kql.append(f"{k}:({clean(v)})")
        if q["since"]:
            kql.append(f"received>={q['since'][:10]}")
        if q["before"]:
            kql.append(f"received<{q['before'][:10]}")
        if q["has_attachment"]:
            kql.append("hasAttachments:true")
        p = {"$top": str(min(100, q["limit"] * (3 if q["unread"] else 1))),
             "$select": "id,subject,from,toRecipients,receivedDateTime,hasAttachments,isRead,isDraft,conversationId"}
        if kql:
            p["$search"] = '"' + " AND ".join(kql) + '"'
        else:
            p["$orderby"] = "receivedDateTime desc"
        who = lambda a: f"{a['emailAddress'].get('name', '')} <{a['emailAddress'].get('address', '')}>"
        out = []
        for m in self.call("GET", path, params=p).json()["value"]:
            if m.get("isDraft") or (q["unread"] and m.get("isRead")):
                continue
            out.append({"id": m["id"], "folder": q["folder"], "from": [who(m["from"])] if m.get("from") else [],
                        "to": [who(t) for t in m.get("toRecipients", [])], "subject": m.get("subject") or "",
                        "date": datetime.fromisoformat(m["receivedDateTime"]).astimezone().isoformat(timespec="seconds"),
                        "unread": not m.get("isRead"), "has_attachment": m.get("hasAttachments", False), "thread": m.get("conversationId") or m["id"]})
        return out[:q["limit"]], []

    def get(self, rid):
        return self.call("GET", f"/me/messages/{quote(rid, safe='')}/$value").content

    def thread(self, rid):
        cid = self.call("GET", f"/me/messages/{quote(rid, safe='')}", params={"$select": "conversationId"}).json()["conversationId"]
        r = self.call("GET", "/me/messages", params={"$filter": f"conversationId eq '{cid.replace(chr(39), chr(39) * 2)}'",
                                                     "$select": "id,receivedDateTime,isDraft", "$top": "50"}).json()["value"]
        return [m["id"] for m in sorted(r, key=lambda m: m["receivedDateTime"]) if not m.get("isDraft")]

    def folders(self):
        r = self.call("GET", "/me/mailFolders", params={"$top": "100", "$select": "id,displayName"}).json()["value"]
        return [{"name": f["displayName"], "id": f["id"]} for f in r]

    def organize(self, ids, action, folder):
        for i in ids:
            path = f"/me/messages/{quote(i, safe='')}"
            if action in ("read", "unread"):
                self.call("PATCH", path, json={"isRead": action == "read"})
            elif action in ("star", "unstar"):
                self.call("PATCH", path, json={"flag": {"flagStatus": "flagged" if action == "star" else "notFlagged"}})
            else:
                self.call("POST", path + "/move", json={"destinationId": {"archive": "archive", "trash": "deleteditems"}.get(action, folder)})

    def save_draft(self, payload, old_id, thread):
        big = len(payload["mime"]) > SMALL
        raw = payload["mime_bare"] if big else payload["mime"]
        new = self.call("POST", "/me/messages", content=base64.b64encode(raw), headers={"Content-Type": "text/plain"}).json()["id"]
        try:
            for name, data in payload["attachments"] if big else []:
                self._attach(new, name, data)
            rev = self.draft_rev(new)
        except Exception:
            self.delete_draft(new)  # never leave a draft that is missing attachments
            raise
        if old_id:
            self.delete_draft(old_id)
        return new, rev

    def _attach(self, mid, name, data):
        path = f"/me/messages/{quote(mid, safe='')}/attachments"
        if len(data) < SMALL:
            self.call("POST", path, json={"@odata.type": "#microsoft.graph.fileAttachment", "name": name,
                                          "contentBytes": base64.b64encode(data).decode()})
            return
        s = self.call("POST", path + "/createUploadSession",
                      json={"AttachmentItem": {"attachmentType": "file", "name": name, "size": len(data)}}).json()
        step = 327_680 * 10
        for i in range(0, len(data), step):
            part = data[i:i + step]
            self.call("PUT", s["uploadUrl"], auth=False, content=part, headers={
                "Content-Range": f"bytes {i}-{i + len(part) - 1}/{len(data)}", "Content-Type": "application/octet-stream"})

    def draft_rev(self, rid):
        r = self.call("GET", f"/me/messages/{quote(rid, safe='')}", missing_ok=True, params={"$select": "changeKey,isDraft"})
        return r.json()["changeKey"] if r is not None and r.json().get("isDraft") else None

    def delete_draft(self, rid):
        if self.draft_rev(rid):  # Outlook moves it to Deleted Items
            self.call("DELETE", f"/me/messages/{quote(rid, safe='')}", missing_ok=True)

    def send(self, payload, recipients, remote_id):
        self.call("POST", f"/me/messages/{quote(remote_id, safe='')}/send", sending=True, headers={"Content-Length": "0"})
        return {"provider_id": remote_id, "sent_copy": None}

    def find_sent(self, message_id, remote_id):
        if not remote_id:
            return None
        r = self.call("GET", f"/me/messages/{quote(remote_id, safe='')}", missing_ok=True, params={"$select": "isDraft"})
        return remote_id if r is not None and r.json().get("isDraft") is False else None
