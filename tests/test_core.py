"""Tests for the harness core: project-folder encoding, tmux config rendering, wordmark."""
from __future__ import annotations

import unittest

from atelier.cli import claude_busy, claude_command, snap_width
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
