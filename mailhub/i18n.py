"""Interface language. Chinese is the source text; translations.py holds English and Japanese."""
import locale
import os
import sys

from .translations import TEXT

LANGS = ("zh", "en", "ja")


def _file():
    from .store import home
    return home() / "language"


def _system():
    try:
        if sys.platform == "win32":
            import ctypes
            return {0x04: "zh", 0x11: "ja"}.get(ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF, "en")
        code = (locale.getlocale()[0] or "")[:2]
    except (AttributeError, OSError, ValueError):
        code = ""
    return code if code in LANGS else "en"


def current() -> str:
    """MAILHUB_LANG, then the saved choice, then the Windows display language. Read every time, so all processes follow a change."""
    x = os.environ.get("MAILHUB_LANG", "")
    if x not in LANGS:
        try:
            x = _file().read_text("utf-8").strip()
        except (OSError, UnicodeDecodeError):
            x = ""
    return x if x in LANGS else _system()


def choose(lang: str) -> str:
    """Save the language; 'auto' follows Windows again."""
    f = _file()
    if lang == "auto":
        f.unlink(missing_ok=True)
    else:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(lang, "utf-8")
    return current()


def tr(text: str, *args) -> str:
    """Translate a Chinese source text. {0}, {1} are filled from args."""
    lang = current()
    if lang != "zh" and text in TEXT:
        text = TEXT[text][lang == "ja"]
    return text.format(*args) if args else text
