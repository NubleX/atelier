"""atelier: an Aurelia-skinned tmux harness for Claude Code and Codex.

Commands (run by you, by the tmux keys and by the panels):
  atelier                 start or re-attach; restores the tabs from last time
  atelier --version       print the installed Atelier version
  atelier new DIR [NAME] [--agent claude|codex] [--model MODEL]  open a tab for DIR
  atelier panel NAME      run a panel: welcome tree dash system pick sol
  atelier layout          reflow the side panels to the terminal width
  atelier toggle ROLE     show or hide the tree or dash panel in this tab
  atelier snap WINDOW_ID  after a border drag: snap the panel widths to presets, hide a panel dragged shut
  atelier reset           default panel widths, panels visible again
  atelier system          show the system tab
  atelier sol             show the Sol / ChatGPT task inbox
  atelier exit            save the tabs and stop the Atelier server and its panes
  atelier save | tick | close WINDOW_ID
  atelier detached        after the last client leaves: save the tabs and stop the server once no Claude is working
"""
from __future__ import annotations

import argparse
import os
import shlex
import sys
import time
from pathlib import Path
from typing import Optional

from atelier import state as st
from atelier.agents import AGENTS, agent_binary
from atelier.tmuxctl import (SESSION, SOCKET, TmuxError, Win, agent_pane, client_count, get_option, list_panes,
                             list_windows, pane_text, run, server_alive, set_option, tmux)
from atelier.tmuxconf import render
from atelier.version import VERSION

ROOT = Path(__file__).resolve().parent.parent
BIN = str(ROOT / "bin" / "atelier")
CONF = st.CONFIG_DIR / "tmux.conf"
DEFAULT_WIDTHS = {"tree": 30, "dash": 44}
PRESETS = {"tree": (20, 30, 40, 50), "dash": (32, 44, 60, 80)}  # widths a dragged border snaps to
SNAP_RANGE = 3  # columns from a preset within which a dragged border is pulled onto it
COLLAPSE_BELOW = 14  # a panel dragged narrower than this closes
MIN_CLAUDE = 60  # columns Claude always keeps
TREE_MIN, DASH_MIN = 100, 150  # window widths from which each side panel is shown
SIDE_ROLES = ("tree", "dash")


def snap_width(role: str, width: int) -> int:
    """Pulls a dragged width onto the nearest preset when it is within SNAP_RANGE, else leaves it."""
    nearest = min(PRESETS[role], key=lambda p: abs(p - width))
    return nearest if abs(nearest - width) <= SNAP_RANGE else width


def side_width(role: str, window_width: int, panels: int) -> int:
    """The remembered (else default) width of a side panel, capped so Claude keeps MIN_CLAUDE columns."""
    wanted = st.load_widths().get(role, DEFAULT_WIDTHS[role])
    cap = max(COLLAPSE_BELOW, (window_width - MIN_CLAUDE - 2) // max(panels, 1))
    return min(wanted, cap)


def write_conf() -> None:
    st.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONF.write_text(render(BIN), encoding="utf-8")


def claude_command(cwd: str, session: str, model: str = "", binary: str = "claude") -> str:
    # fullscreen is what makes Claude Code report mouse clicks, so its mods' buttons work; ATELIER_FULLSCREEN=0 opts out
    args = ["exec", "env", "-u", "CLAUDE_CODE_DISABLE_MOUSE", "COLORTERM=truecolor"]
    if os.environ.get("ATELIER_FULLSCREEN") != "0":
        args.append("CLAUDE_CODE_NO_FLICKER=1")
    args.append(binary)
    if session and (st.transcript_dir(cwd) / f"{session}.jsonl").is_file():
        args.extend(["--resume", session])
    elif model:
        args.append(f"--model={model}")
    return shlex.join(args)


def work_command(cwd: str, session: str, agent: str, model: str) -> str:
    binary = agent_binary(agent)
    if not binary:
        raise TmuxError(f"{AGENTS[agent]} executable ({agent}) is unavailable")
    if agent == "claude":
        return claude_command(cwd, session, model, binary)
    # The npm launcher uses /usr/bin/env node, including when Codex came from nvm.
    path = os.pathsep.join((str(Path(binary).parent), os.environ.get("PATH", os.defpath)))
    args = ["exec", "env", f"PATH={path}", "COLORTERM=truecolor", binary]
    if model:
        args.append(f"--model={model}")
    return shlex.join(args)


def new_work_tab(cwd: str, name: str = "", session: str = "", select: bool = True, *,
                 agent: str = "claude", model: str = "") -> str:
    folder = cwd if Path(cwd).is_dir() else str(Path.home())
    label = Path(folder).name or "home"
    if agent == "codex":
        label += " · Codex"
    wid = tmux("new-window", "-d", "-P", "-F", "#{window_id}", "-n", name or label,
               "-c", folder, work_command(folder, session, agent, model))
    set_option(wid, "@cwd", folder)
    set_option(wid, "@session", session)
    set_option(wid, "@created", str(st.now()))
    set_option(wid, "@agent", agent)
    set_option(wid, "@model", model)
    for pane in list_panes(wid):
        set_option(pane.id, "@role", agent, window=False)
    set_option(wid, "@kind", "work")
    layout_window(wid)
    if select:
        tmux("select-window", "-t", wid)
    return wid


def ensure_system(select: bool = True) -> None:
    for w in list_windows():
        if w.kind == "system":
            if select:
                tmux("select-window", "-t", w.id)
            return
    wid = tmux("new-window", "-d", "-P", "-F", "#{window_id}", "-n", "system", "-c", str(Path.home()), f"{BIN} panel system")
    set_option(wid, "@kind", "system")
    if select:
        tmux("select-window", "-t", wid)


def ensure_sol(select: bool = True) -> None:
    """Select or open the local Sol bridge inbox without disturbing work tabs."""
    if not server_alive():
        start_server()
    else:
        write_conf()
        run("source-file", str(CONF))
    for win in list_windows():
        if win.kind == "sol":
            if select:
                tmux("select-window", "-t", win.id)
            return
    wid = tmux("new-window", "-d", "-P", "-F", "#{window_id}", "-n", "sol", "-c", str(Path.home()),
               f"{BIN} panel sol")
    set_option(wid, "@kind", "sol")
    if select:
        tmux("select-window", "-t", wid)


def wanted_roles(win: Win) -> list[str]:
    hidden = set(filter(None, get_option(win.id, "@hide").split(",")))
    out = []
    if win.width >= TREE_MIN and "tree" not in hidden:
        out.append("tree")
    if win.agent == "claude" and win.width >= DASH_MIN and "dash" not in hidden:
        out.append("dash")
    return out


def layout_window(window_id: str) -> None:
    """Idempotent: adds the side panels the width allows, removes the rest, restores their widths."""
    win = next((w for w in list_windows() if w.id == window_id), None)
    if win is None or win.kind != "work":
        return
    panes = list_panes(window_id)
    main = next((p for p in panes if p.role == win.agent), None)
    if main is None:
        main = next((p for p in panes if p.role == ""), None)
        if main is None:
            return
        set_option(main.id, "@role", win.agent, window=False)
    want = wanted_roles(win)
    have = {p.role: p for p in panes if p.role in SIDE_ROLES}
    for role, pane in have.items():
        if role not in want:
            run("kill-pane", "-t", pane.id)
    for role in want:
        size = side_width(role, win.width, len(want))
        if role in have:
            if have[role].width != size:
                run("resize-pane", "-t", have[role].id, "-x", str(size))
            continue
        flags = ["-hb"] if role == "tree" else ["-h"]
        rc, pane_id = run("split-window", *flags, "-d", "-l", str(size), "-t", main.id, "-P", "-F", "#{pane_id}",
                          "-e", f"ATELIER_WIN={window_id}", f"{BIN} panel {role}")
        if rc == 0:
            set_option(pane_id, "@role", role, window=False)


def layout_all() -> None:
    for w in list_windows():
        if w.kind == "work":
            layout_window(w.id)


def toggle(role: str) -> None:
    if role not in SIDE_ROLES:
        return
    rc, wid = run("display-message", "-p", "#{window_id}")
    if rc != 0:
        return
    hidden = set(filter(None, get_option(wid, "@hide").split(",")))
    hidden.symmetric_difference_update({role})
    set_option(wid, "@hide", ",".join(sorted(hidden)))
    layout_window(wid)


def snap_window(window_id: str) -> None:
    """Runs when a border drag ends: remembers the new widths, pulls them onto presets, closes a panel dragged shut."""
    win = next((w for w in list_windows() if w.id == window_id), None)
    if win is None or win.kind != "work":
        return
    widths = st.load_widths()
    hidden = set(filter(None, get_option(window_id, "@hide").split(",")))
    for pane in list_panes(window_id):
        if pane.role not in SIDE_ROLES:
            continue
        if pane.width < COLLAPSE_BELOW:
            hidden.add(pane.role)
        else:
            widths[pane.role] = snap_width(pane.role, pane.width)
    st.save_widths(widths)
    set_option(window_id, "@hide", ",".join(sorted(hidden)))
    layout_window(window_id)


def reset_layout() -> None:
    rc, wid = run("display-message", "-p", "#{window_id}")
    if rc != 0:
        return
    st.save_widths({})
    set_option(wid, "@hide", "")
    layout_all()


def save_state(allow_empty: bool = False, *, wait: bool = False) -> None:
    try:
        with st.locked(wait=wait):
            wins = [w for w in list_windows() if w.kind == "work"]
            if not wins and not allow_empty:
                return  # a server going down must not wipe what was remembered
            claimed = {w.session for w in wins if w.session}
            tabs: list[st.Tab] = []
            selected = -1
            for w in wins:
                session = w.session
                found = (st.newest_session(w.cwd, max(float(w.created) - 120, 0.0), claimed - {session})
                         if w.agent == "claude" else "")
                if found and found != session:
                    old_m = _mtime(st.transcript_dir(w.cwd) / f"{session}.jsonl") if session else 0.0
                    if _mtime(st.transcript_dir(w.cwd) / f"{found}.jsonl") > old_m:
                        session = found
                        claimed.add(found)
                        set_option(w.id, "@session", found)
                tabs.append(st.Tab(w.name, w.cwd, session, w.agent, w.model))
                if w.active:
                    selected = len(tabs) - 1
            st.save(st.State(tabs, selected))
    except st.Locked:
        return


def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


def close_window(window_id: str) -> None:
    run("kill-window", "-t", window_id)
    save_state(allow_empty=True)


def exit_harness() -> None:
    if server_alive():
        save_state(wait=True)
        tmux("kill-server")


BUSY_MARKER = "esc to interrupt"  # Claude Code shows this in its status line while a turn is running
IDLE_POLL_S = 30
IDLE_GIVE_UP_S = 12 * 3600  # a Claude that never goes idle keeps the server; stop watching after this


def claude_busy(screen: str) -> bool:
    """True when a captured Claude pane shows a turn in progress."""
    return BUSY_MARKER in screen.lower()


def quit_when_idle() -> None:
    """Run when a client detaches (the TUI was closed). With no client left, waits until no Claude is
    working, saves the tabs (they resume on the next launch) and stops the server. Reattaching cancels it."""
    deadline = time.monotonic() + IDLE_GIVE_UP_S
    while time.monotonic() < deadline:
        if not server_alive() or client_count() > 0:
            return
        tabs = [w for w in list_windows() if w.kind == "work"]
        if any(w.agent == "codex" for w in tabs):
            save_state()
            return  # Keep the live Codex session attached to tmux when the client leaves.
        if not any(claude_busy(pane_text(pane)) for w in tabs if (pane := agent_pane(w.id))):
            save_state()
            run("kill-server")
            return
        time.sleep(IDLE_POLL_S)


def start_server() -> None:
    write_conf()
    tmux("-f", str(CONF), "new-session", "-d", "-s", SESSION, "-n", "home", "-x", "200", "-y", "50",
         f"{BIN} panel welcome")
    wid = tmux("display-message", "-p", "-t", f"{SESSION}:1", "#{window_id}")
    set_option(wid, "@kind", "home")
    saved = st.load()
    front: Optional[str] = None
    for i, t in enumerate(saved.tabs):
        try:
            w = new_work_tab(t.cwd, t.name, t.session, select=False, agent=t.agent, model=t.model)
        except TmuxError:
            continue
        if i == saved.selected:
            front = w
    if front:
        tmux("select-window", "-t", front)


def attach() -> None:
    env = {k: v for k, v in os.environ.items() if k != "TMUX"}
    env.setdefault("COLORTERM", "truecolor")
    os.execvpe("tmux", ["tmux", "-L", SOCKET, "attach-session", "-t", SESSION], env)


def open_harness() -> int:
    if not sys.stdout.isatty():
        print("atelier needs a terminal", file=sys.stderr)
        return 1
    if not server_alive():
        start_server()
    else:
        write_conf()
        run("source-file", str(CONF))
    attach()
    return 0


def run_panel(name: str, target: str = "") -> int:
    if name == "welcome":
        from atelier.panels.welcome import main as panel_main
    elif name == "pick":
        from atelier.panels.welcome import pick_main
        return pick_main(target)
    elif name == "tree":
        from atelier.panels.tree import main as panel_main
    elif name == "dash":
        from atelier.panels.dash import main as panel_main
    elif name == "system":
        from atelier.panels.system import main as panel_main
    elif name == "sol":
        from atelier.panels.sol import main as panel_main
    else:
        print(f"unknown panel: {name}", file=sys.stderr)
        return 2
    return panel_main()


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else "open"
    rest = argv[1:]
    if cmd == "--version":
        print(f"atelier {VERSION}")
        return 0
    if cmd in ("open", "attach"):
        return open_harness()
    if cmd == "panel" and rest:
        return run_panel(rest[0], rest[1] if len(rest) > 1 else "")
    if cmd == "new":
        parser = argparse.ArgumentParser(prog="atelier new")
        parser.add_argument("directory")
        parser.add_argument("name", nargs="?", default="")
        parser.add_argument("--agent", choices=AGENTS, default="claude")
        parser.add_argument("--model", default="")
        parser.add_argument("--session", default="", help=argparse.SUPPRESS)
        args = parser.parse_args(rest)
        try:
            new_work_tab(str(Path(args.directory).expanduser().resolve()), args.name, args.session,
                         agent=args.agent, model=args.model)
        except TmuxError as exc:
            print(exc, file=sys.stderr)
            return 1
        return 0
    if cmd == "layout":
        layout_all()
        return 0
    if cmd == "toggle" and rest:
        toggle(rest[0])
        return 0
    if cmd == "snap" and rest:
        snap_window(rest[0])
        return 0
    if cmd == "reset":
        reset_layout()
        return 0
    if cmd == "system":
        ensure_system()
        return 0
    if cmd in ("sol", "bridge"):
        ensure_sol()
        return 0
    if cmd == "exit":
        try:
            exit_harness()
        except (OSError, TmuxError) as exc:
            print(f"Could not exit Atelier: {exc}", file=sys.stderr)
            return 1
        return 0
    if cmd in ("save", "tick"):
        save_state()
        return 0
    if cmd == "detached":
        quit_when_idle()
        return 0
    if cmd == "close" and rest:
        close_window(rest[0])
        return 0
    print(__doc__)
    return 0 if cmd in ("-h", "--help", "help") else 2
