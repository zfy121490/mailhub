"""Text from local files and incoming attachments. Scans and photos use the text recognition built into Windows (offline)."""
import io
import re
import threading
import zipfile
from pathlib import Path

from .errors import MailHubError
from .i18n import tr

IMAGES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif", ".webp"}
TEXTS = {".txt", ".md", ".csv", ".json", ".html", ".htm", ".log"}
OFFICE = {".docx", ".pptx", ".xlsx"}
MAX_PART = 30_000_000
CJK = r"[\u3000-\u30ff\u3400-\u9fff\uff00-\uffef]"


def ocr(images, language="auto") -> str:
    try:
        from winrt.windows.globalization import Language
        from winrt.windows.graphics.imaging import BitmapDecoder
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream
    except ImportError:
        raise MailHubError(tr("文字识别只能在 Windows 上使用。")) from None

    async def read(png, tag):
        s = InMemoryRandomAccessStream()
        w = DataWriter(s)
        w.write_bytes(png)
        await w.store_async()
        s.seek(0)
        bmp = await (await BitmapDecoder.create_async(s)).get_software_bitmap_async()
        engine = OcrEngine.try_create_from_language(Language(tag))
        if engine is None:
            raise MailHubError(tr("Windows 没有安装 {0} 的文字识别组件。", tag))
        text = "\n".join(line.text for line in (await engine.recognize_async(bmp)).lines)
        return re.sub(rf"(?<={CJK}) +(?={CJK})", "", text)

    async def run():
        out = []
        for im in images:
            im = im.convert("RGB")
            im.thumbnail((4000, 4000))
            b = io.BytesIO()
            im.save(b, "PNG")
            if language != "auto":
                out.append(await read(b.getvalue(), {"zh": "zh-Hans-CN"}.get(language, language)))
                continue
            t = await read(b.getvalue(), "ja")
            if not re.search(r"[\u3040-\u30ff]", t) and re.search(CJK, t):  # no kana: probably Chinese
                t = await read(b.getvalue(), "zh-Hans-CN")
            out.append(t)
        return "\n".join(out)
    box = {}

    def work():  # its own thread, because the MCP server already runs an event loop
        import asyncio
        try:
            box["v"] = asyncio.run(run())
        except BaseException as e:
            box["e"] = e
    th = threading.Thread(target=work)
    th.start()
    th.join()
    if "e" in box:
        raise box["e"]
    return box["v"]


def _zip_xml(z, name):
    if z.getinfo(name).file_size > MAX_PART:
        raise MailHubError(tr("文档过大，无法预览。"))
    return z.read(name).decode("utf-8", "replace")


def extract(name: str, data: bytes, limit: int = 3000, use_ocr: bool = True, language: str = "auto", pages: int = 10) -> tuple[str, bool]:
    """Return (text, whether text recognition was used)."""
    ext = Path(name).suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        out = ""
        for page in PdfReader(io.BytesIO(data)).pages[:50]:
            out += (page.extract_text() or "") + "\n"
            if len(out) >= limit:
                break
        if out.strip() or not use_ocr:
            return out[:limit], False
        import pypdfium2
        doc = pypdfium2.PdfDocument(data)
        try:
            return ocr([doc[i].render(scale=2.5).to_pil() for i in range(min(len(doc), pages))], language)[:limit], True
        finally:
            doc.close()
    if ext in IMAGES:
        if not use_ocr:
            return "", False
        from PIL import Image
        return ocr([Image.open(io.BytesIO(data))], language)[:limit], True
    if ext == ".xlsx":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > 10 * MAX_PART:
                raise MailHubError(tr("表格过大，无法预览。"))
        from openpyxl import load_workbook
        out = ""
        for ws in load_workbook(io.BytesIO(data), read_only=True, data_only=True).worksheets:
            out += f"[{ws.title}]\n"
            for row in ws.iter_rows(values_only=True):
                if any(v is not None for v in row):
                    out += "\t".join("" if v is None else str(v) for v in row).rstrip() + "\n"
                if len(out) >= limit:
                    return out[:limit], False
        return out, False
    if ext in (".docx", ".pptx"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = ["word/document.xml"] if ext == ".docx" else sorted(
                (n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=lambda n: int(re.search(r"\d+", n)[0]))
            x = "\n".join(_zip_xml(z, n) for n in names[:100])
        from html import unescape
        return unescape(re.sub(r"<[^>]+>", "", re.sub(r"</[wa]:p>", "\n", x)))[:limit], False
    if ext in TEXTS:
        b = data[: limit * 4]
        for enc in ("utf-8-sig", "cp932", "gb18030"):
            try:
                return b.decode(enc)[:limit], False
            except UnicodeDecodeError:
                continue
        return b.decode("utf-8", "replace")[:limit], False
    return "", False
