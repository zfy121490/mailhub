"""Local files: search inside the folders the user opened, and staging of verified copies."""
import hashlib
import os
import re
import secrets
import shutil
import time
import unicodedata
from pathlib import Path

from . import extract
from .errors import MailHubError
from .i18n import tr
from .store import iso

SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__", "$recycle.bin", ".ssh", ".mailhub", ".codex", ".claude", ".aws", ".gnupg"}
SECRET = re.compile(r"(^\.env)|(^id_(rsa|ed25519|ecdsa))|(\.(pem|key|pfx|p12|kdbx|ppk)$)|(^client_secret)|(^credentials)", re.I)


def norm(s: str) -> str:
    return unicodedata.normalize("NFKC", s).casefold()


def real(path) -> Path:
    """The final location after symbolic links and Windows junctions."""
    return Path(os.path.realpath(path))


def roots(store) -> list[Path]:
    return [Path(r["path"]) for r in store.all("SELECT path FROM roots ORDER BY path")]


def check(store, path) -> Path:
    p = real(os.path.expandvars(os.path.expanduser(str(path))))
    allowed = roots(store)
    if not allowed:
        raise MailHubError(tr("还没有开放任何本地目录。请用户在本机运行：mailhub roots add <目录>"))
    if not any(p.is_relative_to(real(r)) for r in allowed):
        raise MailHubError(tr("{0} 的实际位置不在已开放目录内，已拒绝。", path))
    if SECRET.search(p.name) or any(x.casefold() in SKIP_DIRS for x in p.parts):
        raise MailHubError(tr("{0} 看起来是密钥或配置文件，已拒绝。", p.name))
    if not p.is_file():
        raise MailHubError(tr("文件不存在：{0}", path))
    return p


def digest(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def extract_text(p: Path, limit: int = 3000, use_ocr=True, language="auto", pages=10) -> tuple[str, bool]:
    if p.suffix.lower() not in extract.IMAGES | extract.TEXTS | extract.OFFICE | {".pdf"}:
        return "", False
    if p.stat().st_size > 60_000_000:
        raise MailHubError(tr("{0} 太大，无法读取文字。", p.name))
    return extract.extract(p.name, p.read_bytes(), limit, use_ocr, language, pages)


def indexed_text(store, p: Path, use_ocr) -> str:
    """Text for searching, remembered until the file changes."""
    st = p.stat()
    key = hashlib.sha256(f"{p}|{st.st_size}|{st.st_mtime_ns}|{int(use_ocr)}".encode()).hexdigest()
    r = store.one("SELECT text FROM texts WHERE key=?", key)
    if r:
        return r["text"]
    text = norm(extract_text(p, 20000, use_ocr, pages=3)[0])
    with store.tx() as c:
        c.execute("INSERT OR REPLACE INTO texts VALUES(?,?)", (key, text))
    return text


def describe(p: Path) -> dict:
    s = p.stat()
    return {"path": str(p), "name": p.name, "size": s.st_size, "modified": iso(s.st_mtime)}


def find(store, query="", extensions=None, modified_after=None, modified_before=None, search_content=False, ocr=False, limit=20) -> dict:
    from datetime import datetime
    terms = [norm(t) for t in query.split()]
    exts = {("." + e.lower().lstrip(".")) for e in extensions or []}
    lo = datetime.fromisoformat(modified_after).timestamp() if modified_after else None
    hi = datetime.fromisoformat(modified_before).timestamp() + 86400 if modified_before else None
    allowed = roots(store)
    if not allowed:
        raise MailHubError(tr("还没有开放任何本地目录。请用户在本机运行：mailhub roots add <目录>"))
    hits, seen, scanned, deadline, partial = [], set(), 0, time.monotonic() + (90 if ocr else 25), False
    for root in allowed:
        for d, subs, names in os.walk(root):  # does not follow links or junctions
            subs[:] = [s for s in subs if s.casefold() not in SKIP_DIRS]
            if time.monotonic() > deadline:
                partial = True
                break
            for n in names:
                p = Path(d) / n
                if str(p) in seen or SECRET.search(n) or (exts and p.suffix.lower() not in exts):
                    continue
                scanned += 1
                where = norm(str(p.relative_to(root)))
                score = sum(t in where for t in terms)
                try:
                    mt = p.stat().st_mtime
                    if (lo and mt < lo) or (hi and mt >= hi):
                        continue
                    matched = "name"
                    if terms and score < len(terms) and search_content and time.monotonic() < deadline:
                        try:
                            text = indexed_text(store, check(store, p), ocr)
                        except Exception:
                            text = ""
                        if time.monotonic() > deadline:
                            partial = True
                        full = sum(t in where or t in text for t in terms)
                        if full > score:
                            score, matched = full, "content"
                    if terms and not score:
                        continue
                    check(store, p)
                except (OSError, MailHubError):
                    continue
                seen.add(str(p))
                hits.append((score, mt, {**describe(p), "matched_terms": score, "matched_in": matched}))
    hits.sort(key=lambda h: (-h[0], -h[1]))
    full = [h for h in hits if h[0] == len(terms)]
    best = full or hits
    res = {"files": [h[2] for h in best[:limit]], "total_matches": len(best), "files_scanned": scanned,
           "all_terms_matched": bool(full) or not terms}
    if partial:
        res["note"] = tr("搜索超时，结果不完整。请缩小关键词或日期范围。")
    if len(best) > 1:
        res["choose"] = tr("命中多个文件。请核对内容或让用户选择，不要只凭修改时间判断。")
    return res


def stage_bytes(store, name: str, data: bytes, source: str) -> dict:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(" .") or "attachment"
    sid = "att_" + secrets.token_hex(4)
    dst = store.base / "staging" / sid
    dst.mkdir()
    (dst / "data").write_bytes(data)
    return _record(store, sid, name, dst / "data", source)


def stage(store, path) -> dict:
    p = check(store, path)
    sid = "att_" + secrets.token_hex(4)
    dst = store.base / "staging" / sid
    dst.mkdir()
    before = digest(p)
    shutil.copyfile(p, dst / "data")
    if digest(dst / "data") != before:
        raise MailHubError(tr("复制期间文件发生变化，请重试。"))
    return _record(store, sid, p.name, dst / "data", str(p))


def _record(store, sid, name, stored, source):
    row = {"id": sid, "name": name, "sha256": digest(stored), "size": stored.stat().st_size, "stored": str(stored),
           "source": source, "created": time.time()}
    with store.tx() as c:
        store.put(c, "staged", row)
    return row


def staged(store, sid) -> dict:
    r = store.one("SELECT * FROM staged WHERE id=?", sid)
    if not r:
        raise MailHubError(tr("没有附件 {0}", sid))
    return r


def load_staged(r) -> bytes:
    """Read the verified copy; refuse if it is no longer the file that was previewed."""
    try:
        data = Path(r["stored"]).read_bytes()
    except OSError:
        raise MailHubError(tr("附件副本缺失：{0}。请重新选择文件。", r['name'])) from None
    if hashlib.sha256(data).hexdigest() != r["sha256"]:
        raise MailHubError(tr("附件副本已被改动：{0}。请重新选择文件。", r['name']))
    return data


def source_note(r) -> str | None:
    if r["source"].startswith("mail:"):
        return None
    p = Path(r["source"])
    if not p.is_file():
        return tr("原文件已移动或删除；将发送先前核对的副本。")
    if p.stat().st_size != r["size"] or digest(p) != r["sha256"]:
        return tr("原文件在选择后有改动；将发送先前核对的旧副本。要用新内容请重新选择。")
    return None
