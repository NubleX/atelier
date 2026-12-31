"""Welcome screen (the home tab) and the new-tab picker popup. Click or Enter opens a project as a tab."""
from __future__ import annotations

import getpass
import json
import random
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from prompt_toolkit.application import Application, get_app
from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from prompt_toolkit.layout import Layout, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.mouse_events import MouseEvent, MouseEventType

from atelier import state as st
from atelier.agents import AGENTS, agent_binary, available_models
from atelier.projects import Project, discover
from atelier.theme import AURELIA, clip, fmt_age, gradient, style, wordmark
from atelier.tmuxctl import list_windows, run

BIN = str(Path(__file__).resolve().parent.parent.parent / "bin" / "atelier")
CLAUDE_DIR = Path.home() / ".claude"
WORDS = ("Dreaming", "Weaving", "Composing", "Conjuring", "Tracing")  # the Aurelia skin's spinner words


@dataclass(frozen=True)
class Entry:
    label: str
    detail: str
    path: str
    window_id: str = ""
    agent: str = ""
    model: str = ""
    session: str = ""


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def user_name() -> str:
    return str(read_json(st.CONFIG_DIR / "config.json").get("name") or getpass.getuser().capitalize())


def greeting(now: Optional[float] = None) -> str:
    h = time.localtime(now).tm_hour
    part = "morning" if 5 <= h < 12 else "afternoon" if 12 <= h < 18 else "evening" if 18 <= h < 23 else "night"
    return f"Good {part}, {user_name()}."


def stats() -> list[tuple[str, str]]:
    settings = read_json(CLAUDE_DIR / "settings.json")
    skills = [p for p in (CLAUDE_DIR / "skills").glob("*") if (p / "SKILL.md").is_file()] if (CLAUDE_DIR / "skills").is_dir() else []
    plugins = [k for k, v in (settings.get("enabledPlugins") or {}).items() if v]
    mcp = read_json(Path.home() / ".claude.json").get("mcpServers") or {}
    return [("model", str(settings.get("model", "default"))), ("skills", str(len(skills))),
            ("plugins", str(len(plugins))), ("mcp", str(len(mcp)))]


def tools_present() -> list[tuple[str, bool]]:
    return [(n, shutil.which(n) is not None) for n in ("lynx", "ghidra", "tmux", "git")]


def continue_entries() -> list[Entry]:
    """Tabs that are open now plus the ones remembered from last time."""
    live = [w for w in list_windows() if w.kind == "work"]
    entries = [Entry(w.name, w.cwd.replace(str(Path.home()), "~"), w.cwd, w.id) for w in live]
    open_tabs = {(w.cwd, w.name, w.agent, w.model) for w in live}
    for t in st.load().tabs:
        if (t.cwd, t.name, t.agent, t.model) not in open_tabs:
            entries.append(Entry(t.name, t.cwd.replace(str(Path.home()), "~"), t.cwd,
                                 agent=t.agent, model=t.model, session=t.session))
    return entries


def project_entries(limit: int) -> list[Entry]:
    out: list[Entry] = []
    for p in discover(limit):
        age = fmt_age(max(0.0, time.time() - p.active)) if p.active else "-"
        out.append(Entry(p.name, f"{p.branch or '-'}  {age}", p.path))
    return out


def open_entry(entry: Entry) -> None:
    if entry.window_id:
        run("select-window", "-t", entry.window_id)
        return
    agent = entry.agent or ("claude" if agent_binary("claude") else "codex")
    args = [BIN, "new", f"--agent={agent}", f"--model={entry.model}", f"--session={entry.session}", "--", entry.path]
    if entry.agent:
        args.append(entry.label)
    subprocess.run(args, capture_output=True, check=False)


Handler = Callable[[MouseEvent], None]


def clicker(entry: Entry) -> Handler:
    def handle(event: MouseEvent) -> None:
        if event.event_type == MouseEventType.MOUSE_UP:
            open_entry(entry)
    return handle


def cell(entry: Entry, index: int, selected: int, width: int) -> StyleAndTextTuples:
    on = index == selected
    mark = "●" if entry.window_id else "○" if index >= 0 else " "
    left = clip(f" {mark} {entry.label}", max(8, width - 2 - min(len(entry.detail), width // 2)))
    right = clip(entry.detail, max(0, width - len(left) - 1))
    pad = " " * max(1, width - len(left) - len(right))
    h = clicker(entry)
    base = "class:sel" if on else ""
    return [(base or ("class:accent" if entry.window_id else "class:read"), left, h),
            (base or "", pad, h), (base or "class:muted", right, h)]


def centered(line: StyleAndTextTuples, text_len: int, cols: int) -> StyleAndTextTuples:
    return [("", " " * max(0, (cols - text_len) // 2))] + line


class Welcome:
    def __init__(self) -> None:
        self.selected = 0
        self.word = random.choice(WORDS)
        self.refreshed = 0.0
        self.cont: list[Entry] = []
        self.proj: list[Entry] = []

    def reload(self) -> None:
        if time.time() - self.refreshed < 2:
            return
        self.refreshed = time.time()
        self.cont = continue_entries()
        self.proj = project_entries(14)

    def entries(self) -> list[Entry]:
        return self.cont + self.proj

    def render(self) -> StyleAndTextTuples:
        self.reload()
        size = get_app().output.get_size()
        cols, rows = size.columns, size.rows
        out: StyleAndTextTuples = []

        def nl() -> None:
            out.append(("", "\n"))

        if rows >= 24 and cols >= 56:
            for line in wordmark():
                out.extend(centered(gradient(line, AURELIA.search, AURELIA.write), len(line), cols))
                nl()
        else:
            title = "◆ A T E L I E R"
            out.extend(centered([("class:title", title)], len(title), cols))
            nl()
        sub = f"{greeting()}  {self.word}…"
        nl()
        out.extend(centered([("class:read", sub)], len(sub), cols))
        nl()
        info = "  ".join(f"{k} {v}" for k, v in stats())
        out.extend(centered([("class:muted", info)], len(info), cols))
        nl()
        tools = "  ".join(f"{n} {'✓' if ok else '·'}" for n, ok in tools_present())
        out.extend(centered([("class:muted", tools)], len(tools), cols))
        nl()
        nl()

        width = min(cols - 4, 100)
        pad = " " * max(0, (cols - width) // 2)
        entries = self.entries()
        self.selected = max(0, min(self.selected, len(entries) - 1)) if entries else 0
        n_cont = len(self.cont)

        def heading(text: str) -> StyleAndTextTuples:
            return [("class:title", text)]

        two_col = width >= 84
        if two_col:
            half = (width - 3) // 2
            left_rows = [heading(" Continue")] + [cell(e, i, self.selected, half) for i, e in enumerate(self.cont)]
            right_rows = [heading(" Projects")] + [cell(e, n_cont + i, self.selected, half) for i, e in enumerate(self.proj)]
            height = min(max(len(left_rows), len(right_rows)), max(4, rows - 14))
            for r in range(height):
                out.append(("", pad))
                for rowset in (left_rows, right_rows):
                    frag = rowset[r] if r < len(rowset) else []
                    used = sum(len(t) for _, t, *_ in frag)
                    out.extend(frag)
                    out.append(("", " " * max(0, half - used)))
                    if rowset is left_rows:
                        out.append(("class:border", " │ "))
                nl()
        else:
            budget = max(4, rows - 14)
            out.append(("", pad))
            out.append(("class:title", " Continue"))
            nl()
            for i, e in enumerate(self.cont[: budget // 2]):
                out.append(("", pad))
                out.extend(cell(e, i, self.selected, width))
                nl()
            out.append(("", pad))
            out.append(("class:title", " Projects"))
            nl()
            for i, e in enumerate(self.proj[: max(2, budget // 2)]):
                out.append(("", pad))
                out.extend(cell(e, n_cont + i, self.selected, width))
                nl()
        nl()
        hint = "click or ↑↓ Enter to open   F3 new tab   F2 system   F7 manage   F4 rename   F5/F6 panels"
        out.extend(centered([("class:muted", clip(hint, cols - 2))], min(len(hint), cols - 2), cols))
        return out


def main() -> int:
    w = Welcome()
    kb = KeyBindings()

    @kb.add("up")
    @kb.add("k")
    def _up(_: KeyPressEvent) -> None:
        w.selected = max(0, w.selected - 1)

    @kb.add("down")
    @kb.add("j")
    def _down(_: KeyPressEvent) -> None:
        w.selected = min(max(0, len(w.entries()) - 1), w.selected + 1)

    @kb.add("enter")
    def _open(_: KeyPressEvent) -> None:
        e = w.entries()
        if e:
            open_entry(e[w.selected])

    app: Application[None] = Application(
        layout=Layout(Window(FormattedTextControl(w.render, focusable=True), wrap_lines=False)),
        key_bindings=kb, style=style(), full_screen=True, mouse_support=True, refresh_interval=2.0)
    app.run()
    return 0


def pick_main(target: str = "") -> int:
    """Choose a project and model, or just a model when launched from a work tab."""
    current = next((w.cwd for w in list_windows() if w.id == target and w.kind == "work"), "") if target else ""
    projects: list[Project] = [] if current else discover(200)
    models = available_models()
    folder = current
    query = ""
    selected = 0
    error = ""

    def shown() -> list[Project]:
        q = query.lower()
        return [p for p in projects if q in p.name.lower()] if q else projects

    def choose_project(path: str) -> None:
        nonlocal folder, selected
        folder, selected = path, 0

    def launch(index: int) -> None:
        nonlocal error
        model = models[index]
        result = subprocess.run([BIN, "new", f"--agent={model.agent}", f"--model={model.slug}", "--", folder],
                                capture_output=True, text=True, check=False)
        if result.returncode == 0:
            get_app().exit()
            return
        first_line = result.stderr.strip().partition("\n")[0]
        error = "".join(c for c in first_line if c.isprintable()) or "Could not open tab"

    def choose_row(index: int) -> Handler:
        def handle(event: MouseEvent) -> None:
            if event.event_type == MouseEventType.MOUSE_UP:
                if folder:
                    launch(index)
                else:
                    choose_project(shown()[index].path)
        return handle

    def render() -> StyleAndTextTuples:
        size = get_app().output.get_size()
        if folder:
            out: StyleAndTextTuples = [("class:title", f" Model for {clip(Path(folder).name or folder, size.columns - 12)}\n"),
                                       ("class:muted", " ↑↓ select   Enter opens   Esc back\n\n")]
            if not models:
                return out + [("class:muted", " Install Claude Code or Codex to open a tab\n")]
            rows = max(1, size.rows - (5 if error else 4))
            top = max(0, min(selected - rows // 2, len(models) - rows))
            for i, model in enumerate(models[top:top + rows], start=top):
                label = f" {AGENTS[model.agent]}   {model.name}"
                out.append(("class:sel" if i == selected else "class:read", clip(label, size.columns) + "\n", choose_row(i)))
            if error:
                out.append(("class:err", clip(f" {error}", size.columns)))
            return out
        out = [("class:title", " New tab"), ("class:muted", "  type to filter, Enter selects a project, Esc closes\n"),
               ("class:accent", f" ❯ {query}"), ("class:muted", "▏\n\n")]
        items = shown()
        top = max(0, min(selected - (size.rows - 6) // 2, max(0, len(items) - (size.rows - 5))))
        for i, p in enumerate(items[top: top + max(3, size.rows - 5)], start=top):
            line = clip(f" {p.name}", 34).ljust(34) + clip(f" {p.branch or '-'}", 20)
            out.append(("class:sel" if i == selected else "class:read", line + "\n", choose_row(i)))
        if not items:
            out.append(("class:muted", f" nothing matches; Enter opens '{query}' if it is a folder\n"))
        return out

    kb = KeyBindings()

    @kb.add("up")
    def _up(_: KeyPressEvent) -> None:
        nonlocal selected
        selected = max(0, selected - 1)

    @kb.add("down")
    def _down(_: KeyPressEvent) -> None:
        nonlocal selected
        selected = min(max(0, len(models if folder else shown()) - 1), selected + 1)

    @kb.add("enter")
    def _enter(_: KeyPressEvent) -> None:
        if folder:
            if models:
                launch(selected)
            return
        if query and Path(query).expanduser().is_dir() and (query.startswith(("/", "~", ".")) or not shown()):
            choose_project(str(Path(query).expanduser().resolve()))
            return
        items = shown()
        if items:
            choose_project(items[selected].path)

    @kb.add("c-c")
    def _cancel(event: KeyPressEvent) -> None:
        event.app.exit()

    @kb.add("escape")
    def _back(event: KeyPressEvent) -> None:
        nonlocal folder, selected, error
        if folder and not current:
            folder, selected, error = "", 0, ""
        else:
            event.app.exit()

    @kb.add("backspace")
    def _bs(_: KeyPressEvent) -> None:
        nonlocal query, selected
        if not folder:
            query, selected = query[:-1], 0

    @kb.add("<any>")
    def _type(event: KeyPressEvent) -> None:
        nonlocal query, selected
        data = event.key_sequence[0].data
        if not folder and len(data) == 1 and data.isprintable():
            query, selected = query + data, 0

    app: Application[None] = Application(
        layout=Layout(Window(FormattedTextControl(render, focusable=True), wrap_lines=False)),
        key_bindings=kb, style=style(), full_screen=True, mouse_support=True)
    app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
