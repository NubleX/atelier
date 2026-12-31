"""Local Sol / ChatGPT task inbox for the Atelier private MCP bridge."""
from __future__ import annotations

import textwrap
import time
import sqlite3
from pathlib import Path
from typing import Any

from prompt_toolkit.application import Application, get_app
from prompt_toolkit.filters import Condition
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from prompt_toolkit.layout import ConditionalContainer, Dimension, HSplit, Layout, VSplit, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.widgets import TextArea

from atelier.mcp_server import Bridge, config_dir
from atelier.theme import clip, style
from atelier.tmuxctl import Win, claude_pane, list_windows, run

REFRESH_SECONDS = 2.0


def safe_text(value: object) -> str:
    """Keep human-readable text while stripping terminal controls from remote task data."""
    if not isinstance(value, str):
        return ""
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(ch if ch in "\n\t" or ch.isprintable() else " " for ch in value)


def single_line(value: object) -> str:
    """Text safe to stage into a terminal prompt as literal, unsubmitted input."""
    return " ".join(safe_text(value).split())


def assignment_prompt(task: dict[str, Any]) -> str:
    """A reviewed task prompt; the TUI stages it without pressing Enter."""
    return f"Locally assigned Atelier task {task['id']}: {single_line(task.get('objective'))}"


def stage_task(bridge: Bridge, task: dict[str, Any], pane_id: str) -> None:
    """Insert a task as literal input in a chosen local Claude pane, without submitting it."""
    task_id = str(task.get("id", ""))
    if task.get("status") != "draft":
        raise ValueError("only draft tasks can be assigned")
    bridge.assign_local(task_id)
    try:
        rc, error = run("send-keys", "-t", pane_id, "-l", assignment_prompt(task))
    except OSError:
        try:
            bridge.unassign_local(task_id)
        except ValueError:
            pass
        raise
    if rc != 0:
        try:
            bridge.unassign_local(task_id)
        except ValueError:
            pass
        raise RuntimeError(error or "could not stage task in the selected Claude prompt")


def wrapped_lines(value: object, width: int) -> list[str]:
    """Wrap sanitized task text without allowing terminal control sequences through."""
    width = max(1, width)
    lines: list[str] = []
    for paragraph in safe_text(value).split("\n"):
        lines.extend(textwrap.wrap(paragraph, width=width, replace_whitespace=False,
                                   drop_whitespace=True, break_long_words=True) or [""])
    return lines


class SolPanel:
    def __init__(self) -> None:
        self.bridge: Bridge | None = None
        self.tasks: list[dict[str, Any]] = []
        self.selected = 0
        self.list_top = 0
        self.refreshed = 0.0
        self.error = ""
        self.message = ""
        self.mode = "list"
        self.detail_scroll = 0
        self.targets: list[tuple[Win, str]] = []
        self.target_index = 0
        self.editor_action = ""
        self.editor = TextArea(multiline=True, wrap_lines=True, scrollbar=True,
                               height=Dimension(weight=1), style="class:write")
        self.app: Application[None] | None = None
        self.body_window: Window | None = None

    def refresh(self, force: bool = False) -> None:
        if not force and time.monotonic() - self.refreshed < REFRESH_SECONDS:
            return
        self.refreshed = time.monotonic()
        try:
            self.bridge = Bridge(config_dir())
            self.tasks = self.bridge.list_tasks()
            self.error = ""
            self.selected = max(0, min(self.selected, len(self.tasks) - 1))
        except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
            self.tasks = []
            self.error = safe_text(str(exc))

    def current(self) -> dict[str, Any] | None:
        self.refresh()
        if not self.tasks or self.bridge is None:
            return None
        try:
            return self.bridge.task(str(self.tasks[self.selected].get("id", "")))
        except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
            self.error = safe_text(str(exc))
            return None

    def matching_targets(self, task: dict[str, Any]) -> list[tuple[Win, str]]:
        if self.bridge is None:
            return []
        project = self.bridge.projects.get(str(task.get("project", "")))
        if project is None:
            return []
        targets = []
        for win in list_windows():
            try:
                same_project = win.kind == "work" and Path(win.cwd).resolve() == project.resolve()
            except (OSError, RuntimeError):
                same_project = False
            pane = claude_pane(win.id) if same_project else None
            if pane:
                targets.append((win, pane))
        return targets

    def begin_assign(self) -> None:
        task = self.current()
        if task is None:
            self.message = "No task selected"
        elif task.get("status") != "draft":
            self.message = "Only a draft can be assigned"
        else:
            self.targets = self.matching_targets(task)
            if not self.targets:
                self.message = "Open this project in an Atelier work tab first, then return here"
            else:
                self.target_index = 0
                self.mode = "targets"
                self.message = "Choose a matching work tab; assignment is staged, not submitted"

    def confirm_assign(self) -> None:
        task = self.current()
        if task is None or self.bridge is None or not self.targets:
            self.mode = "list"
            return
        win, pane = self.targets[self.target_index]
        try:
            stage_task(self.bridge, task, pane)
        except (OSError, sqlite3.Error, RuntimeError, ValueError) as exc:
            self.message = safe_text(str(exc))
        else:
            self.message = f"Staged in {safe_text(win.name)}; inspect it there and press Enter yourself"
        self.mode = "list"
        self.refresh(force=True)

    def open_editor(self, action: str) -> None:
        task = self.current()
        if task is None:
            self.message = "No task selected"
            return
        if action == "complete" and task.get("status") not in ("draft", "assigned"):
            self.message = "Only a draft or assigned task can be completed"
            return
        if action == "decline" and task.get("status") not in ("draft", "assigned"):
            self.message = "Only a draft or assigned task can be declined"
            return
        self.editor_action = action
        self.editor.text = ""
        self.mode = "editor"
        if self.app is not None:
            self.app.layout.focus(self.editor)

    def save_editor(self) -> None:
        task = self.current()
        if task is None or self.bridge is None:
            self.mode = "list"
            return
        result = safe_text(self.editor.text).strip()
        if not result:
            self.message = "Enter a result or reason first"
            return
        try:
            self.bridge.finish_local(task["id"], result, decline=self.editor_action == "decline")
        except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
            self.message = safe_text(str(exc))
        else:
            self.message = "Task declined locally" if self.editor_action == "decline" else "Curated result shared"
        self.mode = "list"
        if self.app is not None and self.body_window is not None:
            self.app.layout.focus(self.body_window)
        self.refresh(force=True)

    def archive(self) -> None:
        task = self.current()
        if task is None or self.bridge is None:
            return
        try:
            self.bridge.archive_local(task["id"])
            self.message = "Task archived locally"
        except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
            self.message = safe_text(str(exc))
        self.mode = "list"
        self.refresh(force=True)

    def render_header(self) -> list[tuple[str, str]]:
        self.refresh()
        counts = {name: sum(task.get("status") == name for task in self.tasks)
                  for name in ("draft", "assigned", "completed", "declined")}
        status = "local inbox ready" if not self.error else "local inbox unavailable"
        line = (f" ◆ SOL / CHATGPT BRIDGE     {status}   tunnel health: unknown   "
                f"draft {counts['draft']}  assigned {counts['assigned']}  completed {counts['completed']}")
        return [("class:title", clip(line, get_app().output.get_size().columns))]

    def render_list(self) -> list[tuple[str, str]]:
        self.refresh()
        rows = max(4, get_app().output.get_size().rows - 5)
        out: list[tuple[str, str]] = [("class:muted", " INBOX"), ("", "\n")]
        if self.error:
            out.append(("class:err", clip(f" {self.error}", 38)))
            return out
        if self.mode in ("targets", "assign_confirm"):
            out = [("class:muted", " MATCHING WORK TABS"), ("", "\n")]
            for i, (win, _) in enumerate(self.targets):
                marker = "❯" if i == self.target_index else " "
                line = f" {marker} {safe_text(win.name)}"
                out.extend([("class:sel" if i == self.target_index else "class:read", clip(line, 38)), ("", "\n")])
            if not self.targets:
                out.extend([("class:dim", " No matching tabs"), ("", "\n")])
            return out
        if not self.tasks:
            out.extend([("class:muted", " No incoming tasks"), ("", "\n"),
                        ("class:dim", " Waiting in local inbox")])
            return out
        self.list_top = max(0, min(self.list_top, max(0, len(self.tasks) - rows)))
        if self.selected < self.list_top:
            self.list_top = self.selected
        elif self.selected >= self.list_top + rows:
            self.list_top = self.selected - rows + 1
        for i in range(self.list_top, min(len(self.tasks), self.list_top + rows)):
            item = self.tasks[i]
            label = f" {item.get('title', 'untitled')}"
            suffix = f"  {item.get('project', '?')} · {item.get('status', '?')}"
            label_width = max(1, 38 - len(suffix))
            row = clip(safe_text(label), label_width).ljust(label_width) + clip(safe_text(suffix), len(suffix))
            out.append(("class:sel" if i == self.selected else "class:read", clip(row, 38)))
            out.append(("", "\n"))
        return out

    def render_detail(self) -> list[tuple[str, str]]:
        self.refresh()
        cols = get_app().output.get_size().columns
        left = min(44, max(32, cols // 3))
        right = max(1, cols - left - 3)
        if self.error:
            return [("class:err", clip(f" {self.error}", right))]
        task = self.current()
        if task is None:
            return [("class:muted", " Select an inbox task to review")]
        title = safe_text(task.get("title", "untitled"))
        project = safe_text(task.get("project", "unknown"))
        status = safe_text(task.get("status", "unknown"))
        out: list[tuple[str, str]] = [("class:title", clip(f" {title}", right)), ("", "\n"),
                                      ("class:muted", f" {project} · {status}"), ("", "\n"),
                                      ("class:read", " Objective"), ("", "\n")]
        if self.mode == "assign_confirm" and self.targets:
            target = safe_text(self.targets[self.target_index][0].name)
            confirm = f" Stage this text in {target}'s Claude prompt? It will not be submitted."
            out.extend([("class:warn", confirm), ("", "\n\n")])
        elif self.mode == "archive_confirm":
            out.extend([("class:warn", " Archive this task permanently?"), ("", "\n\n")])
        objective_lines = wrapped_lines(task.get("objective"), right - 2)
        result = safe_text(task.get("result", "")).strip()
        content_lines = objective_lines
        if result:
            content_lines += ["", "Shared local result / reason:"] + wrapped_lines(result, right - 2)
        available = max(1, get_app().output.get_size().rows - 10)
        start = max(0, min(self.detail_scroll, max(0, len(content_lines) - available)))
        for line in content_lines[start:start + available]:
            out.extend([("class:other", clip(line, right - 1)), ("", "\n")])
        return out

    def render_editor_header(self) -> list[tuple[str, str]]:
        action = "Curated result to share" if self.editor_action == "complete" else "Local decline reason"
        task = self.current()
        return [("class:title", f" {action}"), ("", "\n"),
                ("class:muted", f" Task: {safe_text(task.get('title', '')) if task else ''}")]

    def render_footer(self) -> list[tuple[str, str]]:
        if self.mode == "editor":
            hint = "Enter saves decline reason · Ctrl+S saves result · Esc cancels"
        elif self.mode == "targets":
            hint = "↑/↓ choose matching Claude tab · Enter review assignment · Esc cancel"
        elif self.mode == "assign_confirm":
            hint = "Y stages the task in the selected Claude prompt without submitting · N/Esc cancel"
        elif self.mode == "archive_confirm":
            hint = "Y archive · N/Esc cancel"
        else:
            hint = "↑/↓ select · S assign · D decline · C complete/share result · X archive · R refresh · Q close"
        if self.message:
            hint = f"{self.message}  ·  {hint}"
        return [("class:bar", clip(" " + safe_text(hint), get_app().output.get_size().columns))]

    def create_app(self) -> Application[None]:
        kb = KeyBindings()
        normal = Condition(lambda: self.mode == "list")
        choosing = Condition(lambda: self.mode == "targets")
        confirming = Condition(lambda: self.mode in ("assign_confirm", "archive_confirm"))
        decline_editor = Condition(lambda: self.mode == "editor" and self.editor_action == "decline")
        result_editor = Condition(lambda: self.mode == "editor" and self.editor_action == "complete")

        editor_stack = HSplit([Window(FormattedTextControl(self.render_editor_header), height=2, style="class:bar"),
                               self.editor,
                               Window(FormattedTextControl(lambda: [("class:muted", " Ctrl+S saves · Esc cancels")]),
                                      height=1, style="class:bar")])
        self.body_window = Window(FormattedTextControl(self.render_list), width=Dimension.exact(40), wrap_lines=False)
        body = VSplit([self.body_window, Window(FormattedTextControl(self.render_detail), wrap_lines=False)])
        content = HSplit([
            Window(FormattedTextControl(self.render_header), height=1, style="class:bar"),
            ConditionalContainer(body, filter=Condition(lambda: self.mode != "editor")),
            ConditionalContainer(editor_stack, filter=Condition(lambda: self.mode == "editor")),
            Window(FormattedTextControl(self.render_footer), height=1, style="class:bar"),
        ])

        @kb.add("q", filter=normal)
        @kb.add("c-c", filter=normal)
        def _quit(event: KeyPressEvent) -> None:
            event.app.exit()

        @kb.add("up", filter=normal)
        @kb.add("k", filter=normal)
        def _up(_: KeyPressEvent) -> None:
            self.selected = max(0, self.selected - 1)
            self.detail_scroll = 0
            self.message = ""

        @kb.add("down", filter=normal)
        @kb.add("j", filter=normal)
        def _down(_: KeyPressEvent) -> None:
            self.selected = min(max(0, len(self.tasks) - 1), self.selected + 1)
            self.detail_scroll = 0
            self.message = ""

        @kb.add("pagedown", filter=normal)
        def _page_down(_: KeyPressEvent) -> None:
            self.detail_scroll += 8

        @kb.add("pageup", filter=normal)
        def _page_up(_: KeyPressEvent) -> None:
            self.detail_scroll = max(0, self.detail_scroll - 8)

        @kb.add("r", filter=normal)
        def _refresh(_: KeyPressEvent) -> None:
            self.refresh(force=True)
            self.message = "Inbox refreshed"

        @kb.add("s", filter=normal)
        def _assign(_: KeyPressEvent) -> None:
            self.begin_assign()

        @kb.add("d", filter=normal)
        def _decline(_: KeyPressEvent) -> None:
            self.open_editor("decline")

        @kb.add("c", filter=normal)
        def _complete(_: KeyPressEvent) -> None:
            self.open_editor("complete")

        @kb.add("x", filter=normal)
        def _archive(_: KeyPressEvent) -> None:
            if self.current() is not None:
                self.mode = "archive_confirm"
                self.message = "Archive the selected task permanently?"

        @kb.add("up", filter=choosing)
        @kb.add("k", filter=choosing)
        def _target_up(_: KeyPressEvent) -> None:
            self.target_index = max(0, self.target_index - 1)

        @kb.add("down", filter=choosing)
        @kb.add("j", filter=choosing)
        def _target_down(_: KeyPressEvent) -> None:
            self.target_index = min(len(self.targets) - 1, self.target_index + 1)

        @kb.add("enter", filter=choosing)
        def _target_enter(_: KeyPressEvent) -> None:
            if self.targets:
                self.mode = "assign_confirm"

        @kb.add("escape", filter=choosing)
        def _target_escape(_: KeyPressEvent) -> None:
            self.mode = "list"

        @kb.add("y", filter=confirming)
        def _confirm_yes(_: KeyPressEvent) -> None:
            if self.mode == "assign_confirm":
                self.confirm_assign()
            else:
                self.archive()

        @kb.add("n", filter=confirming)
        @kb.add("escape", filter=confirming)
        def _confirm_no(_: KeyPressEvent) -> None:
            self.mode = "list"
            self.message = "Cancelled"

        @kb.add("enter", filter=decline_editor)
        @kb.add("c-s", filter=decline_editor)
        @kb.add("c-s", filter=result_editor)
        def _save_result(_: KeyPressEvent) -> None:
            self.save_editor()

        @kb.add("escape", filter=Condition(lambda: self.mode == "editor"))
        def _cancel_editor(_: KeyPressEvent) -> None:
            self.mode = "list"
            self.message = "Cancelled"
            if self.app is not None and self.body_window is not None:
                self.app.layout.focus(self.body_window)

        app: Application[None] = Application(layout=Layout(content), key_bindings=kb, style=style(),
                                              full_screen=True, mouse_support=False, refresh_interval=REFRESH_SECONDS)
        self.app = app
        return app


def main() -> int:
    panel = SolPanel()
    panel.refresh(force=True)
    panel.list_top = 0
    panel.detail_scroll = 0
    panel.create_app().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
