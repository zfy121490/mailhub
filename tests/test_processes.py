"""Two real MCP server processes, as Claude and Codex would start them."""
import asyncio
import json
import os
import sys

from conftest import fault, sent_calls
from mcp.client import Client
from mcp.client.stdio import StdioServerParameters, stdio_client


def server(env, name):
    return stdio_client(StdioServerParameters(command=sys.executable, args=["-X", "utf8", "-m", "mailhub", "serve", "--client", name],
                                              env={**os.environ, "MAILHUB_HOME": str(env.dir)}))


async def call(c, tool, **a):
    r = await c.call_tool(tool, a)
    text = r.content[0].text
    return text if r.is_error else json.loads(text)


def test_two_clients_share_drafts_and_send_once(env):
    with env.store.tx() as c:
        env.store.update(c, "accounts", "alias", "jaist", {"settings": {"send_delay": 1.5}})

    async def go():
        async with Client(server(env, "claude")) as a, Client(server(env, "codex")) as b:
            ta, tb = await a.list_tools(), await b.list_tools()
            assert [t.name for t in ta.tools] == [t.name for t in tb.tools] and len(ta.tools) == 38
            path = str(env.docs / "2026-12 学会" / "宿泊領収書.txt")
            d = await call(a, "create_draft", account="jaist", to=["x@example.org"], subject="日本語", body="中文", attachments=[path])
            d = await call(b, "update_draft", draft_id=d["draft_id"], base_version=1, body="新しい本文")
            assert d["version"] == 2 and d["attachments"][0]["name"] == "宿泊領収書.txt"
            old = await call(a, "send_draft", draft_id=d["draft_id"], version=1, account="jaist", user_instruction="发送")
            assert "版本已过期" in old
            args = dict(draft_id=d["draft_id"], version=2, account="jaist", user_instruction="发送")
            res = await asyncio.gather(*[call(c, "send_draft", **args) for c in (a, b, a, b)])
            states = [r["state"] if isinstance(r, dict) else r for r in res]
            assert states.count("accepted") >= 1 and all(s in ("accepted", "claimed", "sending") or "没有提交任何内容" in s for s in states), states
            assert (await call(b, "get_send_status", draft_id=d["draft_id"]))["state"] == "accepted"
    asyncio.run(go())
    assert sent_calls(env) == 1


def test_killed_server_is_not_resent(env):
    """Kill the process while it is submitting; the next client must not submit again."""
    import subprocess
    import time
    with env.store.tx() as c:
        env.store.update(c, "accounts", "alias", "jaist", {"settings": {"send_delay": 60}})
    d = env.create_draft("jaist", ["x@example.org"], subject="s", body="b")["draft_id"]
    p = subprocess.Popen([sys.executable, "-c", "import sys; from mailhub.core import Hub; Hub(None,'x').send_draft(sys.argv[1],1,'jaist','go')", d],
                         env={**os.environ, "MAILHUB_HOME": str(env.dir)})
    for _ in range(200):
        if sent_calls(env):
            break
        time.sleep(0.05)
    if os.name == "nt":  # the venv python.exe is a launcher, so stop its child as well
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], check=True, capture_output=True)
    else:
        p.kill()
    p.wait()
    assert env.send_draft(d, 1, "jaist", "发")["state"] == "unknown" and sent_calls(env) == 1
