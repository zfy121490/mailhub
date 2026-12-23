import pytest

from mailhub.cli import add, add_root, allow
from mailhub.core import Hub


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("MAILHUB_NO_TOAST", "1")
    monkeypatch.setenv("MAILHUB_LANG", "zh")
    base = tmp_path / "home"
    monkeypatch.setenv("MAILHUB_HOME", str(base))
    docs = tmp_path / "材料"
    for d, day in (("2026-12 学会", "2026-12-05"), ("2026-11 学会", "2026-11-05")):
        (docs / d).mkdir(parents=True)
        (docs / d / "宿泊領収書.txt").write_text(f"架空ホテル 宿泊日 {day} 12,000円", "utf-8")
    (docs / "2026-12 学会" / "宿泊証明書.txt").write_text("架空ホテル 宿泊証明 2026-12-05", "utf-8")
    hub = Hub(base, "claude")
    for alias in ("jaist", "qq"):
        add(hub.store, alias, "demo", f"me@{alias}.example")
        allow(hub.store, alias, "send", True)
    add_root(hub.store, str(docs))
    hub.docs, hub.dir = docs, base
    return hub


def fault(hub, alias, what=None):
    f = hub.dir / f"demo_fault_{alias}"
    f.write_text(what) if what else f.unlink(missing_ok=True)


def sent_calls(hub):
    from contextlib import closing
    with closing(hub.provider("jaist")._db()) as c:
        return c.execute("SELECT COUNT(*) FROM calls").fetchone()[0]
