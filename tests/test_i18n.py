import ast
import asyncio
import re
from pathlib import Path

import pytest

from mailhub import cli, i18n
from mailhub.errors import MailHubError
from mailhub.server import build
from mailhub.translations import TEXT

CJK = re.compile(r"[\u3000-\u9fff\uff00-\uffef]")
HAN = re.compile(r"[\u4e00-\u9fff]")
# Names of mail or Windows folders, and the language menu: used as they are.
FIXED = {"已发送", "送信済み", "草稿箱", "草稿", "下書き", "归档", "アーカイブ", "已删除", "ゴミ箱", "存档", "学会",
         "桌面", "文档", "デスクトップ", "ドキュメント", "1 中文   2 English   3 日本語", "。."}


def texts():
    for f in (Path(i18n.__file__).parent).rglob("*.py"):
        if f.name in ("translations.py", "i18n.py"):
            continue
        for n in ast.walk(ast.parse(f.read_text("utf-8"))):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and CJK.search(n.value):
                yield f.name, n.value


def test_every_text_is_translated():
    used = {t for _, t in texts()}
    assert not used - set(TEXT) - FIXED
    assert not set(TEXT) - used, "translations of texts that no longer exist"


def test_translations_fit_the_source():
    fields = lambda s: sorted(re.findall(r"\{\d[^}]*\}", s))
    for zh, (en, ja) in TEXT.items():
        assert fields(zh) == fields(en) == fields(ja), zh
        assert not HAN.search(en.replace("语言 / Language / 言語", "")), en
        assert zh.startswith("\n") == en.startswith("\n") == ja.startswith("\n"), zh


def test_no_text_with_values_bypasses_tr():
    for f in (Path(i18n.__file__).parent).rglob("*.py"):
        for n in ast.walk(ast.parse(f.read_text("utf-8"))):
            if isinstance(n, ast.JoinedStr):
                assert not any(isinstance(v, ast.Constant) and CJK.search(v.value) for v in n.values), (f.name, n.lineno)


@pytest.mark.parametrize("lang,word", [("zh", "主题为空"), ("en", "The subject is empty"), ("ja", "件名が空です")])
def test_messages_follow_the_choice(env, monkeypatch, lang, word):
    monkeypatch.delenv("MAILHUB_LANG")
    assert env.set_language(lang, "switch")["language"] == lang
    d = env.create_draft("jaist", ["a@example.org"], body="x")
    assert any(word in w for w in d["warnings"])
    with pytest.raises(MailHubError) as e:
        env.send_draft(d["draft_id"], 9, "jaist", "send")
    assert bool(HAN.search(str(e.value))) == (lang != "en")


@pytest.mark.parametrize("lang", ["en", "ja"])
def test_tools_and_wizard_are_translated(env, monkeypatch, capsys, lang):
    monkeypatch.setenv("MAILHUB_LANG", lang)
    app = build("test", env.dir)
    tools = asyncio.run(app.list_tools())
    assert len(tools) == 39
    for t in tools:
        assert t.description in {v[lang == "ja"] for v in TEXT.values()}, t.name
    assert app.instructions in {v[lang == "ja"] for v in TEXT.values()}
    answers = iter(["9", "0"])
    monkeypatch.setattr("builtins.input", lambda q: next(answers))
    cli.setup(env.store)
    out = capsys.readouterr().out
    assert ("Add account" if lang == "en" else "アカウント追加") in out


def test_language_choice(env, monkeypatch):
    monkeypatch.delenv("MAILHUB_LANG")
    monkeypatch.setattr(i18n, "_system", lambda: "ja")
    assert i18n.current() == "ja"
    assert i18n.choose("en") == "en"
    assert i18n.choose("auto") == "ja"
    (env.dir / "language").write_text("xx", "utf-8")
    assert i18n.current() == "ja"
    with pytest.raises(MailHubError):
        env.set_language("fr", "switch")
