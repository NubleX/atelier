from __future__ import annotations

import unittest
from unittest.mock import patch

from atelier.panels.sol import SolPanel, assignment_prompt, safe_text, stage_task


class FakeBridge:
    def __init__(self) -> None:
        self.assigned: list[str] = []
        self.unassigned: list[str] = []

    def assign_local(self, task_id: str) -> None:
        self.assigned.append(task_id)

    def unassign_local(self, task_id: str) -> None:
        self.unassigned.append(task_id)


class SolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.task = {"id": "d" * 32, "status": "draft", "objective": "first\nsecond\x1b[31mred"}

    def test_remote_text_is_safe_for_terminal_rendering(self) -> None:
        self.assertEqual(safe_text("a\x1b[2Jb\x00c\r\nd"), "a [2Jb c\nd")

    def test_assignment_prompt_is_single_line_and_sanitized(self) -> None:
        prompt = assignment_prompt(self.task)
        self.assertNotIn("\n", prompt)
        self.assertNotIn("\x1b", prompt)
        self.assertIn("first second [31mred", prompt)

    def test_stage_task_records_local_assignment_without_submitting(self) -> None:
        bridge = FakeBridge()
        with patch("atelier.panels.sol.run", return_value=(0, "")) as tmux:
            stage_task(bridge, self.task, "%7")
        self.assertEqual(bridge.assigned, ["d" * 32])
        self.assertEqual(tmux.call_args.args, ("send-keys", "-t", "%7", "-l", assignment_prompt(self.task)))
        self.assertNotIn("Enter", tmux.call_args.args)

    def test_failed_stage_rolls_assignment_back(self) -> None:
        bridge = FakeBridge()
        with patch("atelier.panels.sol.run", return_value=(1, "pane unavailable")):
            with self.assertRaisesRegex(RuntimeError, "pane unavailable"):
                stage_task(bridge, self.task, "%7")
        self.assertEqual(bridge.assigned, ["d" * 32])
        self.assertEqual(bridge.unassigned, ["d" * 32])

    def test_panel_app_builds_without_starting_agent(self) -> None:
        panel = SolPanel()
        app = panel.create_app()
        self.assertIsNotNone(app)
        self.assertEqual(panel.mode, "list")


if __name__ == "__main__":
    unittest.main()
