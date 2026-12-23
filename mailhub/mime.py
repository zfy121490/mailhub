"""Building and reading mail messages."""
import html
import mimetypes
import re
from datetime import datetime
from email import policy
from email.header import decode_header, make_header
from email.headerregistry import Address
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import format_datetime, getaddresses, parsedate_to_datetime

from .errors import MailHubError
from .i18n import tr

ADDR = re.compile(r"^[^@\s<>,;:\"]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")


def split(item: str) -> tuple[str, str]:
    """'Name <addr>' or 'addr'. Names may hold commas or brackets without quotes, such as 'YAMADA, Taro <x@y>'."""
    m = re.fullmatch(r"\s*(.*?)\s*<\s*([^<>\s]+)\s*>\s*", item, re.S)
    name, addr = (m[1], m[2]) if m else ("", item.strip())
    if len(name) > 1 and name[0] == name[-1] == '"':
        name = re.sub(r"\\(.)", r"\1", name[1:-1])
    return re.sub(r"\s+", " ", name).strip(), addr


def addresses(items) -> list[str]:
    """Normalize recipients to 'Name <addr>' or 'addr'; reject anything malformed."""
    out, seen = [], set()
    for item in items or []:
        if re.search(r"[\r\n]", item):
            raise MailHubError(tr("收件人中含有换行，已拒绝。"))
        name, addr = split(item)
        # an address inside the name can be a second recipient that would silently be lost
        if not ADDR.match(addr) or re.search(r"[<>]", name) or ("@" in name and re.search(r"[,;]", name)):
            raise MailHubError(tr("收件地址无效：{0!r}。每个收件人单独写一项。", item))
        if addr.casefold() not in seen:
            seen.add(addr.casefold())
            out.append(f"{name} <{addr}>" if name else addr)
    return out


def bare(item: str) -> str:
    return split(item)[1]


def _addr(item):
    name, addr = split(item)
    return Address(display_name=name, addr_spec=addr)


def build(sender: str, draft: dict, attachments: list[tuple[str, bytes]], with_bcc: bool) -> EmailMessage:
    m = EmailMessage(policy=policy.SMTP)
    m["From"] = _addr(sender)
    for h, k in (("To", "to_"), ("Cc", "cc")) + ((("Bcc", "bcc"),) if with_bcc else ()):
        if draft[k]:
            m[h] = [_addr(a) for a in draft[k]]
    m["Subject"] = draft["subject"]
    m["Date"] = format_datetime(datetime.now().astimezone())
    m["Message-ID"] = draft["message_id"]
    t = draft["thread"]
    if t.get("in_reply_to"):
        m["In-Reply-To"] = t["in_reply_to"]
        m["References"] = " ".join(t.get("references") or [t["in_reply_to"]])
    m.set_content(draft["body"], charset="utf-8", cte="base64")
    if draft.get("format") == "markdown":
        m.add_alternative(to_html(draft["body"]), subtype="html", charset="utf-8", cte="base64")
    for name, data in attachments:
        kind, enc = mimetypes.guess_type(name)
        main, sub = (kind if kind and not enc else "application/octet-stream").split("/", 1)
        if main in ("text", "message"):  # keep the bytes exactly as they are on disk
            main, sub = "application", "octet-stream"
        m.add_attachment(data, maintype=main, subtype=sub, filename=name)
    return m


def to_html(text: str) -> str:
    from markdown_it import MarkdownIt
    # html=False: tags in the text are shown as text, so quoted mail cannot inject markup
    page = MarkdownIt("commonmark", {"html": False, "breaks": True}).enable(["table", "strikethrough"]).disable("image").render(text)
    page = page.replace("<table>", '<table border="1" cellpadding="6" style="border-collapse:collapse">')
    return f'<html><body style="font-family:sans-serif;font-size:14px;line-height:1.6">{page}</body></html>'


def header(value) -> str:
    try:
        return str(make_header(decode_header(str(value or ""))))
    except Exception:
        return str(value or "")


def thread_key(h: dict) -> str:
    return (h["references"] or [h["in_reply_to"] or h["message_id"]])[0]


def html_to_text(s: str) -> str:
    s = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", "", s)
    s = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d)>", "\n", s)
    s = html.unescape(re.sub(r"<[^>]+>", "", s))
    return re.sub(r"\n\s*\n\s*\n+", "\n\n", s).strip()


def parse(raw: bytes) -> dict:
    m = BytesParser(policy=policy.default).parsebytes(raw)
    plain, rich, atts = [], [], []
    for i, part in enumerate(m.walk()):
        if part.is_multipart() and part.get_content_type() != "message/rfc822":
            continue
        name = part.get_filename()
        if name or part.get_content_disposition() == "attachment":
            data = part.get_payload(decode=True) or b""
            atts.append({"id": str(i), "name": header(name) or "attachment", "type": part.get_content_type(), "size": len(data), "data": data})
        elif part.get_content_type() in ("text/plain", "text/html"):
            try:
                text = part.get_content()
            except (LookupError, UnicodeError):
                text = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
            (plain if part.get_content_type() == "text/plain" else rich).append(text)

    def lst(h):
        out = []
        for v in m.get_all(h, []):
            try:
                pairs = [(x.display_name, x.addr_spec) for x in v.addresses]
            except Exception:
                pairs = getaddresses([str(v)])
            for n, a in pairs:
                n = re.sub(r"[\s<>]+", " ", n or "").strip()
                if "@" in a:
                    out.append(f"{n} <{a}>" if n else a)
        return out
    try:
        date = parsedate_to_datetime(str(m["Date"])).astimezone().isoformat(timespec="seconds")
    except Exception:
        date = None
    return {"message_id": str(m["Message-ID"] or "").strip(), "references": str(m["References"] or "").split(),
            "in_reply_to": str(m["In-Reply-To"] or "").strip(), "from": lst("From"), "reply_to": lst("Reply-To"), "to": lst("To"),
            "cc": lst("Cc"), "subject": header(m["Subject"]), "date": date,
            "body": ("\n".join(plain).strip() or html_to_text("\n".join(rich))).replace("\r\n", "\n"), "attachments": atts}
