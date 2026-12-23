"""An account that is signed in to classic Outlook on this computer, driven through its COM interface. No credentials are handled."""
import functools
import hashlib
import re
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime
from pathlib import Path

from .. import mime
from ..errors import AuthNeeded, MailHubError, Offline, SendRejected, SendUnknown
from ..i18n import tr
from . import Provider

TAG = "http://schemas.microsoft.com/mapi/proptag/"
SMTP, SENDER, HEADERS, MSGID = TAG + "0x39FE001F", TAG + "0x5D01001F", TAG + "0x007D001F", TAG + "0x1035001F"
IRT, REFS, CID = TAG + "0x1042001F", TAG + "0x1039001F", TAG + "0x3712001F"
# Our own mark. It stays on the item when Outlook moves it from Drafts to Outbox to Sent, where the entry id changes.
MARK = "http://schemas.microsoft.com/mapi/string/{00020386-0000-0000-C000-000000000046}/X-MailHub-ID"
INBOX, SENT, DRAFTS, TRASH = 6, 5, 16, 3
ARCHIVE = ("Archive", "存档", "归档", "アーカイブ")
MAIL = 43


def _start():
    import pythoncom
    pythoncom.CoInitialize()


# Outlook objects belong to the thread that made them, so one thread per process makes, uses and releases all of them.
_THREAD = ThreadPoolExecutor(1, "outlook", initializer=_start)
LIMIT = 150


def com(fn):
    @functools.wraps(fn)
    def run(self, *a, **k):
        def work():
            import pywintypes
            try:
                return fn(self, *a, **k)
            except pywintypes.com_error as e:
                raise Offline(tr("{0}：经典版 Outlook 没有完成操作（{1:08X}）。请确认它能正常打开。", self.alias, e.hresult & 0xFFFFFFFF)) from None
            finally:
                self.app = self.ns = self.acc = self.box = None
        job = _THREAD.submit(work)
        try:
            return job.result(LIMIT)
        except TimeoutError:
            if job.cancel() or fn.__name__ != "send":
                raise Offline(tr("{0}：经典版 Outlook 没有响应。请到电脑上看它是否弹出了窗口。", self.alias)) from None
            raise SendUnknown(tr("经典版 Outlook 没有响应，不能确定是否已发出")) from None
    return run


def prop(o, name, default=""):
    try:
        return o.PropertyAccessor.GetProperty(name) or default
    except Exception:
        return default


def local(t) -> datetime:
    """Outlook gives local time that pywin32 labels as UTC."""
    return datetime(t.year, t.month, t.day, t.hour, t.minute, t.second).astimezone()


def like(s):
    return s.replace("'", "''").replace("%", "").strip()


def full(name, addr):
    name = re.sub(r'[\r\n<>"]', "", name or "").strip()
    return f"{name} <{addr}>" if name and name.casefold() != addr.casefold() else addr


class OutlookApp(Provider):
    needs_remote_draft = True
    wait_sent = 45

    def _open(self):
        import win32com.client
        self.app = win32com.client.Dispatch("Outlook.Application")
        self.ns = self.app.GetNamespace("MAPI")
        for a in self.ns.Accounts:
            if (a.SmtpAddress or "").casefold() == self.account["address"].casefold():
                self.acc, self.box = a, a.DeliveryStore
                return
        raise AuthNeeded(tr("经典版 Outlook 里没有登录 {0} 的邮箱。请用户打开 Outlook (classic) 添加账号。", self.alias))

    def _folder(self, name):
        if name in ("inbox", "sent"):
            return self.box.GetDefaultFolder(INBOX if name == "inbox" else SENT)
        f = self.box.GetRootFolder()
        for part in name.split("/"):
            f = next((x for x in f.Folders if x.Name.casefold() == part.casefold()), None)
            if f is None:
                raise MailHubError(tr("{0}：没有文件夹 {1}。请用 list_mail_folders 查看。", self.alias, name))
        return f

    def _walk(self, folder, path=""):
        for f in folder.Folders:
            if f.DefaultItemType == 0:
                p = f"{path}/{f.Name}" if path else f.Name
                yield p, f
                yield from self._walk(f, p)

    def _item(self, rid):
        import pywintypes
        try:
            return self.ns.GetItemFromID(rid, self.box.StoreID)
        except pywintypes.com_error:
            return None

    def _need(self, rid):
        m = self._item(rid)
        if m is None or m.Class != MAIL:
            raise MailHubError(tr("邮件已移动或删除。请重新搜索。"))
        return m

    @staticmethod
    def _people(m):
        out = {1: [], 2: [], 3: []}
        for r in m.Recipients:
            addr = prop(r, SMTP) or r.Address or ""
            if "@" in addr:
                out.get(r.Type, []).append(full(r.Name, addr))
        return out

    def _from(self, m):
        addr = prop(m, SENDER) or (m.SenderEmailAddress if "@" in (m.SenderEmailAddress or "") else "")
        return [full(m.SenderName, addr)] if addr else []

    @staticmethod
    def _files(m):
        """Real attachments, without pictures that are part of the text."""
        text = None
        for a in m.Attachments:
            cid = prop(a, CID)
            if cid:
                text = (m.HTMLBody or "") if text is None else text
                if f"cid:{cid}" in text:
                    continue
            yield a

    @com
    def check(self):
        self._open()
        return {"address": self.acc.SmtpAddress, "folders": {"drafts": self.box.GetDefaultFolder(DRAFTS).Name, "sent": self.box.GetDefaultFolder(SENT).Name}}

    @com
    def folders(self):
        self._open()
        return [{"name": p, "id": p} for p, _ in self._walk(self.box.GetRootFolder())]

    @com
    def search(self, q):
        self._open()
        if q["folder"] == "all":
            skip = {self.box.GetDefaultFolder(k).EntryID for k in (DRAFTS, TRASH, 4, 23)}
            fs = [(p, f) for p, f in self._walk(self.box.GetRootFolder()) if f.EntryID not in skip][:40]
        else:
            fs = [(q["folder"], self._folder(q["folder"]))]
        c, h = [], "urn:schemas:httpmail:"
        for keys, v in (((h + "fromname", h + "fromemail"), q["sender"]), ((h + "subject",), q["subject"]),
                        ((h + "subject", h + "textdescription", h + "fromname", h + "fromemail", h + "displayto"), q["text"])):
            if like(v):
                c.append("(" + " OR ".join(f"\"{k}\" LIKE '%{like(v)}%'" for k in keys) + ")")
        if q["unread"]:
            c.append(f'"{h}read" = 0')
        if q["has_attachment"]:
            c.append(f'"{h}hasattachment" = 1')
        lo = datetime.fromisoformat(q["since"]).astimezone() if q["since"] else None
        hi = datetime.fromisoformat(q["before"]).astimezone() if q["before"] else None
        # The server-side date filter is in UTC and only narrows the list; exact limits are applied below.
        for op, d, slack in ((">=", lo, -1), ("<", hi, 1)):
            if d:
                c.append(f"\"{h}datereceived\" {op} '{(d.astimezone(timezone.utc) + timedelta(days=slack)):%Y-%m-%d %H:%M}'")
        out = []
        for path, f in fs:
            items = f.Items
            if c:
                items = items.Restrict("@SQL=" + " AND ".join(c))
            items.Sort("[ReceivedTime]", True)
            n, m = 0, items.GetFirst()
            while m is not None and n < q["limit"]:
                if m.Class == MAIL and m.Sent:
                    when = local(m.ReceivedTime)
                    if lo and when < lo:
                        break
                    if not (hi and when >= hi):
                        files = m.Attachments.Count > 0 and next(self._files(m), None) is not None
                        if files or not q["has_attachment"]:
                            n += 1
                            out.append({"id": m.EntryID, "folder": path, "from": self._from(m), "to": self._people(m)[1], "subject": m.Subject or "",
                                        "date": when.isoformat(timespec="seconds"), "unread": bool(m.UnRead), "has_attachment": files,
                                        "thread": m.ConversationID or m.EntryID})
                m = items.GetNext()
        return out, []

    def _raw(self, m):
        """Outlook does not keep the original message, so build an equivalent one."""
        e = EmailMessage()
        who = self._people(m)
        for h, v in (("From", self._from(m)), ("To", who[1]), ("Cc", who[2]), ("Bcc", who[3])):
            if v:
                e[h] = [mime._addr(x) for x in v]
        e["Subject"] = re.sub(r"[\r\n]+", " ", m.Subject or "")
        if m.Sent:
            e["Date"] = format_datetime(local(m.ReceivedTime))
        head = mime.BytesParser(policy=mime.policy.default).parsebytes(prop(m, HEADERS).encode("utf-8", "replace") + b"\r\n\r\n")
        for h, tag in (("Message-ID", MSGID), ("In-Reply-To", IRT), ("References", REFS), ("Reply-To", None)):
            v = (prop(m, tag) if tag else "") or str(head[h] or "")
            if v:
                e[h] = re.sub(r"\s+", " ", v).strip()
        e.set_content((m.Body or "").replace("\r\n", "\n"), cte="base64")
        with tempfile.TemporaryDirectory() as t:
            for i, a in enumerate(self._files(m)):
                p = Path(t) / str(i)
                try:
                    a.SaveAsFile(str(p))
                    data = p.read_bytes()
                except Exception:  # links to cloud files have no content
                    data = b""
                e.add_attachment(data, maintype="application", subtype="octet-stream", filename=a.FileName or a.DisplayName or "attachment")
        return e.as_bytes()

    @com
    def get(self, rid):
        self._open()
        return self._raw(self._need(rid))

    @com
    def get_many(self, ids):
        self._open()
        return {i: self._raw(m) for i in ids if (m := self._item(i)) is not None and m.Class == MAIL}

    def thread_id(self, rid):
        return rid  # replies are created from the original item, which keeps Outlook's own conversation

    @com
    def thread(self, rid):
        self._open()
        m = self._need(rid)
        skip = {self.box.GetDefaultFolder(k).EntryID for k in (DRAFTS, TRASH, 4, 23)}
        conv, ids = m.GetConversation(), []
        if conv is not None:
            table = conv.GetTable()
            while not table.EndOfTable:
                x = self._item(table.GetNextRow().Item("EntryID"))
                if x is not None and x.Class == MAIL and x.Sent and x.Parent.EntryID not in skip:
                    ids.append(x.EntryID)
        return ids or [rid]

    @com
    def organize(self, ids, action, folder):
        self._open()
        target = None
        if action == "move":
            target = self._folder(folder)
        elif action == "trash":
            target = self.box.GetDefaultFolder(TRASH)
        elif action == "archive":
            target = next((f for f in self.box.GetRootFolder().Folders if f.Name in ARCHIVE), None)
            if target is None:
                raise MailHubError(tr("{0}：找不到存档文件夹。", self.alias))
        for m in [self._need(i) for i in ids]:
            if target is not None:
                m.Move(target)
                continue
            if action in ("read", "unread"):
                m.UnRead = action == "unread"
            else:
                m.FlagStatus = 2 if action == "star" else 0
            m.Save()

    # ---- drafts and sending
    def _rev(self, m):
        """From the contents, because syncing with the server changes the time stamps."""
        files = sorted((a.FileName, a.Size) for a in m.Attachments)
        people = {k: sorted(mime.bare(x).casefold() for x in v) for k, v in self._people(m).items()}
        text = re.sub(r"\s+", " ", m.Body or "").strip()
        return hashlib.sha256(repr((m.Subject, text, people, [f[0] for f in files])).encode()).hexdigest()

    def _own(self, rid):
        """Our unsent draft, or None."""
        m = self._item(rid) if rid else None
        if m is None or m.Class != MAIL or m.Sent or m.Submitted or not prop(m, MARK):
            return None
        return m if m.Parent.EntryID == self.box.GetDefaultFolder(DRAFTS).EntryID else None

    def _use_account(self, m):
        m._oleobj_.Invoke(*(64209, 0, 8, 0, self.acc._oleobj_))  # SendUsingAccount is set by reference

    @com
    def save_draft(self, payload, old_id, thread):
        self._open()
        d = mime.BytesParser(policy=mime.policy.default).parsebytes(payload["mime_bare"])
        src = self._item(thread["provider_thread"]) if thread.get("provider_thread") else None
        m = src.Reply() if src is not None else self.app.CreateItem(0)
        while m.Recipients.Count:
            m.Recipients.Remove(1)
        while m.Attachments.Count:  # Reply copies the pictures of the original
            m.Attachments.Remove(1)
        self._use_account(m)
        for h, kind in (("To", 1), ("Cc", 2), ("Bcc", 3)):
            for a in d[h].addresses if d[h] else ():
                r = m.Recipients.Add(full(a.display_name, a.addr_spec))
                if not r.Resolve() or (prop(r, SMTP) or r.Address or "").casefold() != a.addr_spec.casefold():
                    r.Delete()  # Outlook misreads some names, such as those with brackets
                    r = m.Recipients.Add(a.addr_spec)
                r.Type = kind
        if m.Recipients.Count and not m.Recipients.ResolveAll():
            m.Close(1)
            raise MailHubError(tr("{0}：Outlook 无法识别收件人地址。", self.alias))
        m.Subject = str(d["Subject"] or "")
        rich = d.get_body(("html",))
        if rich:
            m.HTMLBody = rich.get_content()
        else:
            m.BodyFormat = 1
            m.Body = d.get_body(("plain",)).get_content()
        with tempfile.TemporaryDirectory() as t:
            for i, (name, data) in enumerate(payload["attachments"]):
                p = Path(t) / str(i) / name
                p.parent.mkdir()
                p.write_bytes(data)
                m.Attachments.Add(str(p))
            m.PropertyAccessor.SetProperty(MARK, payload["message_id"])
            m.Save()
        drafts = self.box.GetDefaultFolder(DRAFTS)
        if m.Parent.EntryID != drafts.EntryID:  # another account may be Outlook's default
            m = m.Move(drafts)
        want = {k: sorted(a.addr_spec.casefold() for a in (d[h].addresses if d[h] else ())) for h, k in (("To", 1), ("Cc", 2), ("Bcc", 3))}
        got = {k: sorted(mime.bare(x).casefold() for x in v) for k, v in self._people(m).items()}
        if want != got or m.Attachments.Count != len(payload["attachments"]):
            why = tr("收件人") if want != got else tr("附件")
            m.Delete()
            raise MailHubError(tr("{0}：Outlook 保存的草稿{1}与预览不一致，已取消保存。", self.alias, why))
        old = self._own(old_id)
        if old is not None:
            old.Delete()  # goes to Deleted Items
        return m.EntryID, self._rev(m)

    @com
    def draft_rev(self, rid):
        self._open()
        m = self._own(rid)
        return None if m is None else self._rev(m)

    @com
    def delete_draft(self, rid):
        self._open()
        m = self._own(rid)
        if m is not None:
            m.Delete()

    def _find(self, mark):
        items = self.box.GetDefaultFolder(SENT).Items
        items.Sort("[SentOn]", True)
        m, n = items.GetFirst(), 0
        while m is not None and n < 100:
            if m.Class == MAIL and prop(m, MARK) == mark:
                return m.EntryID
            m, n = items.GetNext(), n + 1
        return None

    @com
    def send(self, payload, recipients, remote_id):
        self._open()
        m = self._own(remote_id)
        if m is None:
            raise SendRejected(tr("Outlook 草稿箱里找不到这封草稿，没有发出。"))
        got = sorted(mime.bare(x).casefold() for v in self._people(m).values() for x in v)
        self._use_account(m)  # a stored draft forgets it
        acc = m.SendUsingAccount
        if got != sorted(r.casefold() for r in recipients) or acc is None or acc.SmtpAddress.casefold() != self.account["address"].casefold():
            raise SendRejected(tr("Outlook 草稿的发件人或收件人与预览不一致，没有发出。"))
        try:
            m.Send()
            self.ns.SendAndReceive(False)
            end = time.time() + self.wait_sent
            while time.time() < end:  # Send only puts it in the Outbox; Outlook files it under Sent after the server took it
                time.sleep(1)
                hit = self._find(payload["message_id"])
                if hit:
                    return {"provider_id": hit, "sent_copy": True}
        except Exception as e:
            raise SendUnknown(tr("交给 Outlook 后没有得到确认（{0}）", type(e).__name__)) from None
        raise SendUnknown(tr("邮件已交给 Outlook，但还没有出现在已发送邮件中，可能仍在发件箱排队"))

    @com
    def find_sent(self, message_id, remote_id):
        self._open()
        return self._find(message_id)
