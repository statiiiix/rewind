"""Talks to the real server over stdio, the way Claude does."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).parent.parent


class Server(unittest.IsolatedAsyncioTestCase):
    async def test_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "REWIND_DATA": tmp + "/d", "REWIND_PHONE": tmp + "/p", "PYTHONPATH": str(ROOT)}
            params = StdioServerParameters(command=sys.executable, args=["-m", "rewind.server"], env=env)
            async with stdio_client(params) as (r, w), ClientSession(r, w) as c:
                await c.initialize()
                names = {t.name for t in (await c.list_tools()).tools}
                self.assertEqual(names, {"save_link", "list_groups", "create_group", "edit_group", "search_saves", "update_save"})

                async def call(tool, /, **args):
                    result = await c.call_tool(tool, args)
                    text = result.content[0].text
                    return result.isError, text if result.isError else json.loads(text)

                bad, text = await call("save_link", url="https://example.com/", groups=["Cooking"])
                self.assertTrue(bad)
                self.assertIn("no group called", text)
                bad, out = await call("create_group", name="Cooking", description="Food", remembers=["time"])
                self.assertFalse(bad)
                self.assertEqual(Path(tmp, "p/groups.txt").read_text(), "Cooking")
                bad, out = await call("save_link", url="http://127.0.0.1/x")
                self.assertFalse(out["saved"])
                bad, out = await call("search_saves")
                self.assertEqual(out["total"], 0)
                bad, text = await call("update_save", save_id=5, note="x")
                self.assertTrue(bad)
                bad, out = await call("edit_group", group="Cooking", action="rename", name="Food")
                self.assertEqual(out["name"], "Food")


if __name__ == "__main__":
    unittest.main()
