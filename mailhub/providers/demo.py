"""Simulated mailbox for tests and demonstrations. Nothing leaves this computer."""
import sqlite3
import time
from contextlib import closing

from .. import mime
from ..errors import Offline, SendRejected, SendUnknown
from . import Provider


class Demo(Provider):
    def _db(self):
        c = sqlite3.connect(self.store.base / "demo.sqlite3", timeout=20, isolation_level=None)
        c.execute("CREATE TABLE IF NOT EXISTS box(id INTEGER PRIMARY KEY, alias TEXT, folder TEXT, raw BLOB, ts REAL)")
        c.execute("CREATE TABLE IF NOT EXISTS calls(alias TEXT, message_id TEXT, ts REAL)")
        return c

    def _fault(self):
        f = self.store.base / f"demo_fault_{self.alias}"
        return f.read_text().strip() if f.exists() else ""

    def _net(self):
        if self._fault() == "offline":
            raise Offline(f"{self.alias}：模拟断网")

    def add(self, folder, raw):
        with closing(self._db()) as c:
            return str(c.execute("INSERT INTO box(alias,folder,raw,ts) VALUES(?,?,?,?)", (self.alias, folder, raw, time.time())).lastrowid)

    def check(self):
        self._net()
        return {"address": self.account["address"]}

    def _rows(self, folder=None):
        with closing(self._db()) as c:
            return c.execute("SELECT id,folder,raw FROM box WHERE alias=? AND (? IS NULL OR folder=?) ORDER BY id DESC",
                             (self.alias, folder, folder)).fetchall()

    def search(self, q):
        self._net()
        out = []
        for i, folder, raw in self._rows(None if q["folder"] == "all" else q["folder"]):
            m = mime.parse(raw)
            text = " ".join([m["subject"], m["body"], *m["from"], *m["to"]]).casefold()
            if folder == "drafts" or (q["text"] and q["text"].casefold() not in text) \
                    or (q["sender"] and q["sender"].casefold() not in " ".join(m["from"]).casefold()) \
                    or (q["subject"] and q["subject"].casefold() not in m["subject"].casefold()) \
                    or (q["has_attachment"] and not m["attachments"]) \
                    or (q["since"] and (m["date"] or "") < q["since"]) or (q["before"] and (m["date"] or "") >= q["before"]):
                continue
            out.append({"id": str(i), "folder": folder, "from": m["from"], "to": m["to"], "subject": m["subject"], "date": m["date"],
                        "has_attachment": bool(m["attachments"])})
        return out[:q["limit"]], []

    def get(self, rid):
        self._net()
        return next(raw for i, _, raw in self._rows() if str(i) == rid)

    def thread(self, rid):
        self._net()
        ids = mime.parse(self.get(rid))
        known = {ids["message_id"], *ids["references"]}
        res = []
        for i, folder, raw in reversed(self._rows()):
            m = mime.parse(raw)
            if folder != "drafts" and ({m["message_id"], *m["references"]} & known):
                res.append(str(i))
        return res

    def save_draft(self, payload, old_id, thread):
        self._net()
        if old_id:
            self.delete_draft(old_id)
        i = self.add("drafts", payload["mime"])
        return i, i

    def draft_rev(self, rid):
        self._net()
        return rid if any(str(i) == rid for i, _, _ in self._rows("drafts")) else None

    def delete_draft(self, rid):
        with closing(self._db()) as c:
            c.execute("DELETE FROM box WHERE id=? AND alias=? AND folder='drafts'", (rid, self.alias))

    def send(self, payload, recipients, remote_id):
        self._net()
        fault = self._fault()
        if fault == "reject":
            raise SendRejected("模拟：收件人被服务器拒绝")
        with closing(self._db()) as c:
            c.execute("INSERT INTO calls VALUES(?,?,?)", (self.alias, payload["message_id"], time.time()))
        time.sleep(float(self.settings.get("send_delay", 0)))
        if fault == "timeout_lost":
            raise SendUnknown("模拟：等待服务器确认时超时")
        i = self.add("sent", payload["mime"])
        if fault == "timeout_accepted":
            raise SendUnknown("模拟：等待服务器确认时超时")
        if remote_id:
            self.delete_draft(remote_id)
        return {"provider_id": i, "sent_copy": True}

    def find_sent(self, message_id, remote_id):
        self._net()
        return next((str(i) for i, _, raw in self._rows("sent") if mime.parse(raw)["message_id"] == message_id), None)
