"""Start the server exactly as a client configuration does, and run the handover scenario on the demo account."""
import asyncio
import json
import sys
import tomllib

from mcp.client import Client
from mcp.client.stdio import StdioServerParameters, stdio_client

from mailhub.clients import claude_path, codex_path


async def main():
    a = json.loads(claude_path().read_text("utf-8-sig"))["mcpServers"]["mailhub"]
    b = tomllib.loads(codex_path().read_text("utf-8-sig"))["mcp_servers"]["mailhub"]
    run = lambda e: stdio_client(StdioServerParameters(command=e["command"], args=e["args"]))

    async def call(c, tool, **k):
        r = await c.call_tool(tool, k)
        assert not r.is_error, r.content[0].text
        return json.loads(r.content[0].text)
    async with Client(run(a)) as claude, Client(run(b)) as codex:
        files = (await call(claude, "find_files", query="宿泊 2026年12月5日", search_content=True))["files"]
        print("Claude 找到：", [f["name"] for f in files])
        assert len(files) == 2 and all("2026-12" in f["path"] for f in files)
        d = await call(claude, "create_draft", account="demo", to=["会計係 <office@mailhub.invalid>"], subject="宿泊費精算の書類送付（スモークテスト）",
                       body="会計係 御中\n\n12月の学会の宿泊領収書と宿泊証明書をお送りいたします。\nご確認のほどよろしくお願いいたします。",
                       attachments=[f["path"] for f in files])
        mine = [x for x in (await call(codex, "list_drafts", account="demo"))["drafts"] if x["draft_id"] == d["draft_id"]]
        print("Codex 看到：", mine[0]["subject"], mine[0]["attachments"], "由", mine[0]["updated_by"], "创建")
        s = await call(codex, "send_draft", draft_id=d["draft_id"], version=1, account="demo", user_instruction="冒烟测试（模拟账号）", allow_duplicate=True)
        s2 = await call(claude, "send_draft", draft_id=d["draft_id"], version=1, account="demo", user_instruction="冒烟测试（模拟账号）")
        print("Codex 发送：", s["state"], "；Claude 再次发送：", s2["note"])
        assert s["state"] == "accepted" and s2["operation_id"] == s["operation_id"]


asyncio.run(main())
print("冒烟测试通过")
