"""IMAP + SMTP: JAIST (Zimbra), QQ Mail, Gmail with an app password, or any standard server."""
import base64
import imaplib
import re
import smtplib
import socket
import ssl
from contextlib import contextmanager
from datetime import date
from email.parser import BytesParser
from email import policy

from .. import mime, secrets
from ..errors import AuthNeeded, MailHubError, Offline, SendRejected, SendUnknown
from ..i18n import tr
from . import Provider

MON = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
NAMES = {"sent": ["Sent", "Sent Messages", "Sent Items", "已发送", "送信済み", "[Gmail]/Sent Mail"],
         "drafts": ["Drafts", "草稿箱", "草稿", "下書き", "[Gmail]/Drafts"],
         "archive": ["Archive", "Archives", "归档", "アーカイブ"],
         "trash": ["Trash", "Deleted Messages", "Deleted Items", "已删除", "ゴミ箱", "[Gmail]/Trash"]}
FLAGS = {"sent": "\\sent", "drafts": "\\drafts", "archive": "\\archive", "trash": "\\trash"}
NET = (OSError, imaplib.IMAP4.abort, ssl.SSLError)
FIELDS = "BODY.PEEK[HEADER.FIELDS (FROM TO CC SUBJECT DATE MESSAGE-ID IN-REPLY-TO REFERENCES)]"
imaplib._MAXLINE = max(imaplib._MAXLINE, 10_000_000)


def utf7_decode(s: str) -> str:
    def f(m):
        if not m[1]:
            return "&"
        b = m[1].replace(",", "/")
        return base64.b64decode(b + "=" * (-len(b) % 4)).decode("utf-16-be", "replace")
    return re.sub(r"&([^-]*)-", f, s)


def quote(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def imap_date(s: str) -> str:
    d = date.fromisoformat(s[:10])
    return f"{d.day:02d}-{MON[d.month - 1]}-{d.year}"


def pack(folder, validity, uid):
    return base64.urlsafe_b64encode(f"{validity}|{uid}|{folder}".encode()).decode().rstrip("=")


def unpack(rid):
    try:
        v, uid, folder = base64.urlsafe_b64decode(rid + "=" * (-len(rid) % 4)).decode().split("|", 2)
        return folder, v, str(int(uid))
    except ValueError:
        raise MailHubError(tr("邮件编号无效。请重新搜索。")) from None


class ImapSmtp(Provider):
    def _password(self):
        p = secrets.get(f"{self.alias}/password")
        if not p:
            raise AuthNeeded(tr("{0} 尚未登录。请用户在本机运行：mailhub login {1}", self.alias, self.alias))
        return p

    def _ctx(self):
        c = ssl.create_default_context()
        c.minimum_version = ssl.TLSVersion.TLSv1_2
        return c

    @contextmanager
    def _imap(self):
        s, pw = self.settings, self._password()
        try:
            m = imaplib.IMAP4_SSL(s["imap_host"], s.get("imap_port", 993), ssl_context=self._ctx(), timeout=25)
        except NET as e:
            raise Offline(tr("{0}：无法连接 {1}（{2}）。{3}", self.alias, s['imap_host'], type(e).__name__, tr(s.get('offline_hint', '')))) from None
        try:
            try:
                m.login(s["username"], pw)
            except imaplib.IMAP4.error as e:
                if isinstance(e, imaplib.IMAP4.abort):
                    raise
                raise AuthNeeded(tr("{0} 登录被拒绝。{1}请运行：mailhub login {2}", self.alias, tr(s.get('auth_hint', '')), self.alias)) from None
            yield m
        except NET as e:
            raise Offline(tr("{0}：连接中断（{1}）", self.alias, type(e).__name__)) from None
        except imaplib.IMAP4.error:
            raise MailHubError(tr("{0}：邮件服务器拒绝了这次操作。", self.alias)) from None
        finally:
            try:
                m.logout()
            except Exception:
                pass

    def _folders(self, m):
        ok, rows = m.list()
        out = []
        for r in rows or []:
            if isinstance(r, tuple):  # name sent as a literal
                r = r[0].rsplit(b"{", 1)[0] + quote(r[1].decode("ascii", "replace")).encode()
            x = re.match(rb'\((.*?)\) (?:"(?:\\.|[^"])*"|NIL) (.+)$', r or b"")
            if x:
                name = x[2].decode("ascii", "replace").strip()
                if name.startswith('"'):
                    name = re.sub(r"\\(.)", r"\1", name[1:-1])
                out.append((x[1].decode().lower().split(), name))
        return out

    def _special(self, m, kind):
        rows = self._folders(m)
        for flags, name in rows:
            if FLAGS[kind] in flags:
                return name
        by = {utf7_decode(n).casefold(): n for _, n in rows}
        for n in NAMES[kind]:
            if n.casefold() in by:
                return by[n.casefold()]
        raise MailHubError(tr("{0}：找不到{1}文件夹。", self.alias, dict(sent=tr("已发送"), drafts=tr("草稿"), archive=tr("归档"), trash=tr("垃圾箱"))[kind]))

    def _named(self, m, name):
        for flags, raw in self._folders(m):
            if utf7_decode(raw).casefold() == name.casefold() and "\\noselect" not in flags:
                return raw
        raise MailHubError(tr("{0}：没有文件夹 {1}。请用 list_mail_folders 查看。", self.alias, name))

    def folders(self):
        with self._imap() as m:
            return [{"name": utf7_decode(n), "id": utf7_decode(n)} for f, n in self._folders(m) if "\\noselect" not in f]

    def organize(self, ids, action, folder):
        by = {}
        for rid in ids:
            f, v, uid = unpack(rid)
            by.setdefault((f, v), []).append(uid)
        with self._imap() as m:
            target = None
            if action == "move":
                target = self._named(m, folder)
            elif action == "trash":
                target = self._special(m, "trash")
            elif action == "archive":
                all_mail = [n for f, n in self._folders(m) if "\\all" in f]  # Gmail archives by leaving only All Mail
                if all_mail:
                    target = all_mail[0]
                else:
                    try:
                        target = self._special(m, "archive")
                    except MailHubError:
                        m.create("Archive")
                        target = self._special(m, "archive")
            caps = (m.capability()[1][0] or b"").upper().split()
            for (f, v), uids in by.items():
                if f == target:
                    continue
                if self._select(m, f, readonly=False) != v:
                    raise MailHubError(tr("该文件夹已被服务器重建，邮件编号失效。请重新搜索。"))
                s = ",".join(uids)
                if target is None:
                    sign, flag = {"read": ("+", r"\Seen"), "unread": ("-", r"\Seen"), "star": ("+", r"\Flagged"), "unstar": ("-", r"\Flagged")}[action]
                    ok, _ = m.uid("STORE", s, f"{sign}FLAGS.SILENT", f"({flag})")
                elif b"MOVE" in caps:
                    ok, _ = m.uid("MOVE", s, quote(target))
                else:
                    ok, _ = m.uid("COPY", s, quote(target))
                    if ok == "OK":  # remove the originals only after the copy succeeded
                        m.uid("STORE", s, "+FLAGS.SILENT", r"(\Deleted)")
                        if b"UIDPLUS" in caps:
                            m.uid("EXPUNGE", s)
                if ok != "OK":
                    raise MailHubError(tr("{0}：服务器拒绝了这次整理操作。", self.alias))

    def _select(self, m, folder, readonly=True):
        ok, _ = m.select(quote(folder), readonly=readonly)
        if ok != "OK":
            raise MailHubError(tr("{0}：无法打开文件夹 {1}", self.alias, utf7_decode(folder)))
        v = m.response("UIDVALIDITY")[1]
        return v[0].decode() if v and v[0] else "0"

    def _uids(self, m, args, literal=None):
        if literal is not None:
            m.literal = literal.encode()
            ok, d = m.uid("SEARCH", "CHARSET", "UTF-8", *args)
        else:
            ok, d = m.uid("SEARCH", *args)
        if ok != "OK":
            raise imaplib.IMAP4.error("search failed")
        return [x.decode() for x in (d[0] or b"").split()]

    def _by_message_id(self, m, mid):
        return self._uids(m, ["HEADER", "Message-ID", quote(mid)])

    def _own_copy(self, m, mid):
        """Like _by_message_id, but also reads the newest headers: QQ does not find messages it has just filed."""
        return self._by_message_id(m, mid) or [u for u, h in self._headers(m, self._uids(m, ["ALL"])[-50:]) if h["message_id"] == mid]

    def check(self):
        with self._imap() as m:
            info = {k: utf7_decode(self._special(m, k)) for k in ("drafts", "sent")}
        s = self._smtp()
        s.close()
        return {"address": self.account["address"], "folders": info, "smtp": "ok"}

    def search(self, q):
        notes, out = [], []
        with self._imap() as m:
            if q["folder"] == "all":
                skip = {"\\trash", "\\junk", "\\drafts", "\\noselect", "\\all"}
                folders = [n for f, n in self._folders(m) if not skip & set(f)
                           and utf7_decode(n).casefold() not in ("trash", "junk", "deleted messages", "drafts")][:20]
            else:
                folders = ["INBOX" if q["folder"] == "inbox" else self._special(m, "sent") if q["folder"] == "sent"
                           else self._named(m, q["folder"])]
            for folder in folders:
                try:
                    v = self._select(m, folder)
                except MailHubError as e:
                    notes.append(str(e))
                    continue
                args, wide = [], []
                if q["since"]:
                    args += ["SINCE", imap_date(q["since"])]
                if q["before"]:
                    args += ["BEFORE", imap_date(q["before"])]
                if q["unread"]:
                    args.append("UNSEEN")
                for key, val in (("FROM", q["sender"]), ("SUBJECT", q["subject"]), ("TEXT", q["text"])):
                    if val and val.isascii():
                        args += [key, quote(re.sub(r"[\r\n]", " ", val))]
                    elif val:
                        wide.append((key, val))
                sets, local = [], []
                if not wide:
                    sets.append(self._uids(m, args or ["ALL"]))
                for key, val in wide:  # one literal per command, so intersect the results
                    try:
                        sets.append(self._uids(m, [*args, key], val))
                    except imaplib.IMAP4.abort:
                        raise
                    except imaplib.IMAP4.error:
                        local.append((key, val))
                if local:
                    if not sets:
                        sets.append(self._uids(m, args or ["ALL"])[-300:])
                    notes.append(tr("{0}：服务器不支持非英文搜索，只在最近 300 封的发件人和主题中匹配。", self.alias))
                uids = set(sets[0]).intersection(*sets[1:])
                uids = sorted(uids, key=int, reverse=True)[:300 if (local or q["has_attachment"]) else q["limit"]]
                for it in self._summaries(m, folder, v, uids):
                    if q["has_attachment"] and not it["has_attachment"]:
                        continue
                    if all(val.casefold() in (" ".join(it["from"]) if k == "FROM" else it["subject"] if k == "SUBJECT"
                                              else " ".join(it["from"]) + it["subject"]).casefold() for k, val in local):
                        out.append(it)
        return out, notes

    def _summaries(self, m, folder, v, uids):
        res = []
        for i in range(0, len(uids), 50):
            ok, d = m.uid("FETCH", ",".join(uids[i:i + 50]), f"(UID FLAGS BODYSTRUCTURE {FIELDS})")
            meta, head = b"", b""
            for r in d or []:  # one message is any number of (text, literal) pairs, then a closing bytes item
                if isinstance(r, tuple):
                    meta += r[0]
                    if re.search(rb"HEADER\.FIELDS[^{]*\{\d+\}$", r[0]):
                        head = r[1]
                    else:
                        meta += b" " + r[1] + b" "
                    continue
                meta, whole, raw, head = b"", meta + (r or b""), head, b""
                uid = re.search(rb"\bUID (\d+)", whole)
                if not uid or not raw:
                    continue
                h = mime.parse(raw)
                res.append({"id": pack(folder, v, uid[1].decode()), "folder": utf7_decode(folder), "from": h["from"], "to": h["to"],
                            "subject": h["subject"], "date": h["date"], "unread": b"\\Seen" not in whole,
                            "has_attachment": re.search(rb'\battachment\b|"filename', whole.lower()) is not None, "thread": mime.thread_key(h)})
        return res

    def get(self, rid):
        folder, v, uid = unpack(rid)
        with self._imap() as m:
            if self._select(m, folder) != v:
                raise MailHubError(tr("该文件夹已被服务器重建，邮件编号失效。请重新搜索。"))
            ok, d = m.uid("FETCH", uid, "(BODY.PEEK[])")
            for r in d or []:
                if isinstance(r, tuple):
                    return r[1]
        raise MailHubError(tr("邮件已移动或删除。请重新搜索。"))

    def thread(self, rid):
        me = mime.parse(self.get(rid))
        known = {me["message_id"], me["in_reply_to"], *me["references"]} - {""}
        found = {}
        with self._imap() as m:
            for folder in dict.fromkeys([unpack(rid)[0], "INBOX", self._special(m, "sent")]):
                v = self._select(m, folder)
                uids = set()
                for mid in list(known)[-20:]:
                    uids.update(self._by_message_id(m, mid))
                for mid in {(me["references"] or [me["message_id"]])[0], me["message_id"]} - {""}:
                    # QQ ignores this condition and returns the whole folder: keep recent ones and check them below
                    uids.update(self._uids(m, ["HEADER", "References", quote(mid)])[-200:])
                for uid, h in self._headers(m, sorted(uids, key=int)):
                    if known & {h["message_id"], h["in_reply_to"], *h["references"]}:
                        found[pack(folder, v, uid)] = 1
        return list(found) or [rid]

    def _headers(self, m, uids):
        for i in range(0, len(uids), 100):
            ok, d = m.uid("FETCH", ",".join(uids[i:i + 100]), f"(UID {FIELDS})")
            for j, r in enumerate(d or []):
                if isinstance(r, tuple):
                    tail = d[j + 1] if j + 1 < len(d) and isinstance(d[j + 1], bytes) else b""
                    uid = re.search(rb"\bUID (\d+)", r[0] + b" " + tail)
                    if uid:
                        yield uid[1].decode(), mime.parse(r[1])

    def get_many(self, ids):
        """Several messages over one connection."""
        out, by = {}, {}
        for rid in ids:
            folder, v, uid = unpack(rid)
            by.setdefault((folder, v), []).append((uid, rid))
        with self._imap() as m:
            for (folder, v), items in by.items():
                if self._select(m, folder) != v:
                    continue
                for uid, rid in items:
                    ok, d = m.uid("FETCH", uid, "(BODY.PEEK[])")
                    for r in d or []:
                        if isinstance(r, tuple):
                            out[rid] = r[1]
        return out

    # drafts: MailHub only ever replaces a copy whose Message-ID it wrote itself
    def _append(self, m, folder, raw, flag, mid):
        ok, d = m.append(quote(folder), flag, None, raw)
        if ok != "OK":
            raise MailHubError(tr("{0}：服务器拒绝保存到 {1}", self.alias, utf7_decode(folder)))
        x = re.search(rb"APPENDUID (\d+) (\d+)", (d or [b""])[0] or b"")
        if x:
            return pack(folder, x[1].decode(), x[2].decode())
        v = self._select(m, folder)
        uids = self._own_copy(m, mid)
        return pack(folder, v, uids[-1]) if uids else None

    def _remove_own(self, m, rid):
        folder, v, uid = unpack(rid)
        if self._select(m, folder, readonly=False) != v:
            return
        ok, d = m.uid("FETCH", uid, "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])")
        if not any(isinstance(r, tuple) and b"<mailhub." in r[1] for r in d or []):
            return
        m.uid("STORE", uid, "+FLAGS.SILENT", r"(\Deleted)")
        if b"UIDPLUS" in (m.capability()[1][0] or b"").upper():  # never a plain EXPUNGE: it would remove other messages too
            m.uid("EXPUNGE", uid)

    def save_draft(self, payload, old_id, thread):
        with self._imap() as m:
            new = self._append(m, self._special(m, "drafts"), payload["mime"], r"(\Draft \Seen)", payload["message_id"])
            if new is None:
                raise MailHubError(tr("{0}：草稿已提交，但在草稿箱中找不到它。", self.alias))
            if old_id:
                self._remove_own(m, old_id)
        return new, new

    def draft_rev(self, rid):
        folder, v, uid = unpack(rid)
        with self._imap() as m:
            if self._select(m, folder) != v:
                return None
            return rid if self._uids(m, ["UID", uid, "UNDELETED"]) else None

    def delete_draft(self, rid):
        with self._imap() as m:
            self._remove_own(m, rid)

    def _smtp(self):
        s, pw = self.settings, self._password()
        try:
            if s.get("smtp_security", "ssl") == "ssl":
                c = smtplib.SMTP_SSL(s["smtp_host"], s.get("smtp_port", 465), timeout=60, context=self._ctx())
            else:
                c = smtplib.SMTP(s["smtp_host"], s["smtp_port"], timeout=60)
                if s["smtp_security"] == "starttls":
                    c.starttls(context=self._ctx())
                elif s["smtp_host"] != "127.0.0.1":
                    raise MailHubError(tr("拒绝使用未加密的 SMTP 连接。"))
            c.ehlo_or_helo_if_needed()
            if s.get("smtp_security") != "none-local-test":
                c.login(s["username"], pw)
            return c
        except smtplib.SMTPAuthenticationError:
            raise AuthNeeded(tr("{0} 的 SMTP 登录被拒绝。{1}", self.alias, tr(s.get('auth_hint', '')))) from None
        except (OSError, smtplib.SMTPException) as e:
            raise Offline(tr("{0}：无法连接 {1}（{2}）。{3}", self.alias, s['smtp_host'], type(e).__name__, tr(s.get('offline_hint', '')))) from None

    def send(self, payload, recipients, remote_id):
        c = self._smtp()  # Offline and AuthNeeded here mean that nothing was submitted
        try:
            try:
                c.ehlo_or_helo_if_needed()
                raw = payload["mime"]
                code, msg = c.mail(self.account["address"], [f"size={len(raw)}"] if c.has_extn("size") else [])
                if code != 250:
                    raise SendRejected(tr("服务器拒绝发件人（{0}）", code))
                for r in recipients:
                    code, msg = c.rcpt(r)
                    if code not in (250, 251):
                        c.rset()
                        raise SendRejected(tr("服务器拒绝收件人 {0}（{1}）。没有向任何人发送。", r, code))
            except (smtplib.SMTPException, OSError) as e:
                raise SendRejected(tr("提交正文前连接中断（{0}），邮件未发出。", type(e).__name__)) from None
            try:
                code, msg = c.data(raw)
            except smtplib.SMTPDataError as e:
                raise SendRejected(tr("服务器拒绝邮件正文（{0}）", e.smtp_code)) from None
            except (smtplib.SMTPException, OSError) as e:
                raise SendUnknown(tr("提交正文后没有收到确认（{0}）", type(e).__name__)) from None
            if code != 250:
                raise SendRejected(tr("服务器拒绝邮件（{0}）", code))
        finally:
            c.close()
        res = {"provider_id": None, "sent_copy": None}
        try:  # the message is accepted from here on: problems below are notes, never failures
            with self._imap() as m:
                sent = self._special(m, "sent")
                self._select(m, sent)
                hit = self._own_copy(m, payload["message_id"])
                if not hit and self.settings.get("append_sent"):
                    self._append(m, sent, payload["mime"], r"(\Seen)", payload["message_id"])
                    self._select(m, sent)
                    hit = self._own_copy(m, payload["message_id"])
                res["sent_copy"] = bool(hit)
                if remote_id:
                    self._remove_own(m, remote_id)
        except Exception as e:
            res["note"] = tr("邮件已被服务器接收，但整理已发送/草稿文件夹时出错（{0}）。", type(e).__name__)
        return res

    def find_sent(self, message_id, remote_id):
        with self._imap() as m:
            folder = self._special(m, "sent")
            v = self._select(m, folder)
            hit = self._own_copy(m, message_id)
            return pack(folder, v, hit[-1]) if hit else None
