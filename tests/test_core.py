"""Tests for the harness core: project-folder encoding, tmux config rendering, wordmark."""
from __future__ import annotations

import json
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from atelier import state
from atelier.agents import Model
from atelier.cli import claude_busy, claude_command, snap_width, work_command
from atelier.panels import welcome
from atelier.projects import Project
from atelier.state import encode_project_dir
from atelier.theme import clip, fmt_age, fmt_size, lerp_color, wordmark
from atelier.tmuxconf import render


class Core(unittest.TestCase):
    def test_project_dir_encoding_matches_claude_code(self) -> None:
        self.assertEqual(encode_project_dir("/home/alex/.claude"), "-home-alex--claude")
        self.assertEqual(encode_project_dir("/home/alex/projects/site/.claude/worktrees/x"),
                         "-home-alex-projects-site--claude-worktrees-x")

    def test_tmux_conf_has_no_unresolved_tokens(self) -> None:
        conf = render("/opt/atelier/bin/atelier")
        self.assertNotIn("$A", conf)
        self.assertNotIn("$ACCENT", conf)
        self.assertIn('run-shell -b \'/opt/atelier/bin/atelier layout\'', conf)
        self.assertIn("#e879b8", conf)

    def test_closing_the_tui_hooks_the_idle_quit(self) -> None:
        self.assertIn("set-hook -g client-detached \"run-shell -b '/opt/atelier/bin/atelier detached'\"",
                      render("/opt/atelier/bin/atelier"))

    def test_claude_busy_reads_the_status_line(self) -> None:
        self.assertTrue(claude_busy("* Thinking... (12s - esc to interrupt)"))
        self.assertFalse(claude_busy("> \n  ? for shortcuts"))

    def test_snap_width_pulls_onto_presets_only_when_close(self) -> None:
        self.assertEqual(snap_width("tree", 33), 30)
        self.assertEqual(snap_width("tree", 36), 36)
        self.assertEqual(snap_width("dash", 58), 60)

    def test_border_drag_and_buttons_are_bound(self) -> None:
        conf = render("/opt/atelier/bin/atelier")
        self.assertIn('MouseDragEnd1Border run-shell -b "/opt/atelier/bin/atelier snap #{window_id}"', conf)
        self.assertIn("range=user|tree", conf)
        self.assertIn("range=user|sol", conf)
        self.assertIn('bind -n F10 run-shell "/opt/atelier/bin/atelier sol"', conf)

    def test_claude_launches_fullscreen_so_mods_get_clicks(self) -> None:
        self.assertIn("CLAUDE_CODE_NO_FLICKER=1", claude_command("/nonexistent", ""))

    def test_codex_launch_uses_its_own_model_without_claude_flags(self) -> None:
        with patch("atelier.cli.agent_binary", return_value="/opt/node bin/codex"):
            args = shlex.split(work_command("/project", "claude-session", "codex", "gpt-test"))
        self.assertEqual(args[-2:], ["/opt/node bin/codex", "--model=gpt-test"])
        self.assertIn("PATH=/opt/node bin", args[2])
        self.assertNotIn("--resume", args)
        self.assertIn("--model=sonnet", shlex.split(claude_command("/project", "", "sonnet")))

    def test_saved_tabs_preserve_agent_choice_and_load_older_claude_state(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            config = Path(root)
            path = config / "state.json"
            with patch.object(state, "CONFIG_DIR", config), patch.object(state, "STATE_FILE", path):
                path.write_text(json.dumps({"tabs": [{"name": "old", "cwd": "/repo", "session": "session"}]}))
                saved = state.load()
                self.assertEqual(saved.tabs, [state.Tab("old", "/repo", "session")])
                saved.tabs.append(state.Tab("GPT", "/repo", agent="codex", model="gpt-test"))
                state.save(saved)
                self.assertEqual(state.load(), saved)

    def test_project_picker_launches_the_selected_provider_and_model(self) -> None:
        project = Project(name="repo", path="/repo", branch="main", active=0)
        models = [Model("claude", "Default"), Model("codex", "Test GPT", "gpt-test")]
        result = subprocess.CompletedProcess([], 0, stdout="", stderr="")
        with (patch.object(welcome, "discover", return_value=[project]),
              patch.object(welcome, "available_models", return_value=models),
              patch.object(welcome.subprocess, "run", return_value=result) as launcher,
              create_pipe_input() as pipe,
              create_app_session(input=pipe, output=DummyOutput())):
            pipe.send_text("\r\x1b[B\r")
            self.assertEqual(welcome.pick_main(), 0)
        launcher.assert_called_once_with([welcome.BIN, "new", "--agent=codex", "--model=gpt-test", "--", "/repo"],
                                         capture_output=True, text=True, check=False)

    def test_wordmark_is_six_rows_of_equal_width(self) -> None:
        rows = wordmark()
        self.assertEqual(len(rows), 6)
        self.assertEqual(len({len(r) for r in rows}), 1)

    def test_formatting_helpers(self) -> None:
        self.assertEqual(clip("abcdef", 4), "abc…")
        self.assertEqual(clip("abc", 0), "")
        self.assertEqual(fmt_size(1536), "1.5K")
        self.assertEqual(fmt_age(7200), "2h")
        self.assertEqual(lerp_color("#000000", "#ffffff", 0.5), "#808080")


if __name__ == "__main__":
    unittest.main()
