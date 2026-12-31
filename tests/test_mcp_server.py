from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from atelier.mcp_server import Bridge, init_config


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.project = self.base / "repo"
        self.project.mkdir()
        self.config = self.base / "config"
        init_config(self.config, [f"demo={self.project}"], True)
        self.bridge = Bridge(self.config)

    def tearDown(self):
        self.temp.cleanup()

    def test_only_allowlisted_aliases_and_counts(self):
        (self.config / "state.json").write_text(json.dumps({"tabs": [
            {"cwd": str(self.project), "name": "PRIVATE", "session": "secret"},
            {"cwd": "/unshared/repo", "name": "private2", "session": "secret2"}]}))
        output = f"work\t{self.project}\t1\nwork\t/unshared/repo\t1"
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, stdout=output, stderr="")) as run:
            result = self.bridge.sessions()
            self.assertEqual(result["projects"], [{"project": "demo", "saved": 1, "live": 1, "active": True}])
            self.assertEqual(run.call_args.args[0][-2], "-F")
            self.assertNotIn(str(self.project), json.dumps(result))
            self.assertNotIn("secret", json.dumps(result))

    def test_draft_only_then_local_finish(self):
        task = self.bridge.draft_task("demo", "Review code", "Describe the failing unit test")
        self.assertEqual(task["status"], "draft")
        self.assertEqual(self.bridge.task(task["id"])["result"], "")
        self.bridge.finish_local(task["id"], "Reviewed summary")
        row = self.bridge.task(task["id"])
        self.assertEqual(row["status"], "completed")
        self.assertEqual(row["result"], "Reviewed summary")
        with self.assertRaises(ValueError):
            self.bridge.finish_local(task["id"], "Overwrite")
        self.bridge.archive_local(task["id"])
        with self.assertRaises(ValueError):
            self.bridge.task(task["id"])

    def test_local_assignment_is_explicit_and_can_be_completed(self):
        task = self.bridge.draft_task("demo", "Review code", "Describe the change")
        self.bridge.assign_local(task["id"])
        self.assertEqual(self.bridge.task(task["id"])["status"], "assigned")
        with self.assertRaises(ValueError):
            self.bridge.assign_local(task["id"])
        self.bridge.finish_local(task["id"], "Reviewed and fixed locally")
        row = self.bridge.task(task["id"])
        self.assertEqual(row["status"], "completed")
        self.assertEqual(row["result"], "Reviewed and fixed locally")

    def test_failed_local_assignment_can_return_to_draft(self):
        task = self.bridge.draft_task("demo", "Review code", "Describe the change")
        self.bridge.assign_local(task["id"])
        self.bridge.unassign_local(task["id"])
        self.assertEqual(self.bridge.task(task["id"])["status"], "draft")

    def test_disabled_and_unknown_projects(self):
        with self.assertRaises(ValueError):
            self.bridge.draft_task("../other", "x", "y")
        with self.assertRaises(ValueError):
            self.bridge.task("../../etc/passwd")
        self.bridge.allow_drafts = False
        with self.assertRaises(ValueError):
            self.bridge.draft_task("demo", "x", "y")
        with self.assertRaises(ValueError):
            self.bridge.task("invalid")

    def test_config_ownership_and_no_overwrite(self):
        with self.assertRaises(FileExistsError):
            init_config(self.config, [], False)
        (self.config / "mcp.json").chmod(0o644)
        with self.assertRaises(ValueError):
            Bridge(self.config)

    def test_missing_tmux(self):
        with patch("subprocess.run", side_effect=FileNotFoundError):
            self.assertFalse(self.bridge.status()["harness_running"])
            self.assertFalse(self.bridge.status()["remote_execution"])

    @unittest.skipUnless(importlib.util.find_spec("mcp"), "optional mcp SDK is unavailable")
    def test_tool_surface(self):
        import asyncio
        from atelier.mcp_server import make_server
        async def run():
            server = make_server(self.bridge)
            names = {t.name for t in await server.list_tools()}
            self.assertEqual(names, {"atelier_status", "atelier_list_projects", "atelier_list_sessions",
                                     "atelier_draft_task", "atelier_task_status"})
            self.bridge.allow_drafts = False
            readonly = make_server(self.bridge)
            self.assertEqual({t.name for t in await readonly.list_tools()},
                             {"atelier_status", "atelier_list_projects", "atelier_list_sessions"})
        asyncio.run(run())


@unittest.skipUnless(importlib.util.find_spec("mcp"), "optional mcp SDK is unavailable")
class StdioTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_stdio_round_trip(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            init_config(base, [], False)
            server = Path(__file__).resolve().parents[1] / "atelier" / "mcp_server.py"
            params = StdioServerParameters(command=sys.executable, args=[str(server), "serve"],
                                           env={**os.environ, "ATELIER_CONFIG_DIR": str(base)})
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.list_tools()
                    self.assertEqual({t.name for t in result.tools},
                                     {"atelier_status", "atelier_list_projects", "atelier_list_sessions"})
                    status = await session.call_tool("atelier_status", {})
                    self.assertFalse(status.isError)
                    self.assertTrue(status.structuredContent["online"])
                    self.assertFalse(status.structuredContent["remote_execution"])


if __name__ == "__main__":
    unittest.main()
