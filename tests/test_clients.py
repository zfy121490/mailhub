import json
import tomllib

from mailhub import clients


def test_install_and_remove_keep_other_settings(tmp_path, monkeypatch):
    c, x = tmp_path / "claude.json", tmp_path / "config.toml"
    monkeypatch.setenv("MAILHUB_CLAUDE_CONFIG", str(c))
    monkeypatch.setenv("MAILHUB_CODEX_CONFIG", str(x))
    before = {"preferences": {"名": 1}, "mcpServers": {"jobagent": {"command": "j"}}}
    c.write_text(json.dumps(before), "utf-8")
    x.write_text('model = "m"\n\n[mcp_servers.jobagent]\ncommand = \'C:\\j.exe\'\n', "utf-8")
    old = tomllib.loads(x.read_text("utf-8"))
    for expected in ("installed", "unchanged"):
        r = clients.change(True, "all", tmp_path)
        assert {v[0] for v in r.values()} == {expected}
    assert clients.status() == {"claude": True, "codex": True}
    assert "jobagent" in json.loads(c.read_text("utf-8"))["mcpServers"] and tomllib.loads(x.read_text("utf-8"))["model"] == "m"
    clients.change(False, "all", tmp_path)
    assert json.loads(c.read_text("utf-8")) == before and tomllib.loads(x.read_text("utf-8")) == old
    assert len(list((tmp_path / "backups").iterdir())) == 4


def test_wizard_undoes_a_failed_first_login(env, monkeypatch, capsys):
    from mailhub import cli
    from mailhub.errors import AuthNeeded
    answers = iter(["1", "6", "me@qq.example.com", "qq2", "0"])
    monkeypatch.setattr("builtins.input", lambda q: next(answers))
    monkeypatch.setattr(cli.secrets, "delete", lambda n: False)

    def fail(store, alias):
        raise AuthNeeded("登录被拒绝")
    monkeypatch.setattr(cli, "login", fail)
    cli.setup(env.store)
    assert "登录被拒绝" in capsys.readouterr().out
    assert not env.store.one("SELECT 1 FROM accounts WHERE alias='qq2'")
