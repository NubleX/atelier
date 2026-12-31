"""Private, outbound-tunnel-friendly MCP companion for Atelier.

The network-facing tools can inspect explicitly selected projects and create
drafts for local review. They cannot run commands, send tmux keystrokes, drive a
browser, read transcripts/files, or approve their own tasks.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import stat
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

if __package__:
    from .version import VERSION
else:
    from version import VERSION

ALIAS = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}\Z")
TASK_ID = re.compile(r"[a-f0-9]{32}\Z")
MAX_DRAFTS = 100
MAX_RESULT = 8000


def config_dir() -> Path:
    return Path(os.environ.get("ATELIER_CONFIG_DIR", str(Path.home() / ".config" / "atelier")))


def private_path(path: Path, *, directory: bool = False) -> None:
    info = path.lstat()
    correct_type = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not correct_type or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError(f"{path.name} must be a private, owner-owned {'directory' if directory else 'file'}")


def init_config(base: Path, projects: list[str], allow_drafts: bool) -> None:
    result: dict[str, str] = {}
    for item in projects:
        alias, sep, path = item.partition("=")
        if not sep or not ALIAS.fullmatch(alias) or alias in result:
            raise ValueError("use unique --project ALIAS=/absolute/project/path")
        root = Path(path).expanduser().resolve(strict=True)
        if not root.is_dir():
            raise ValueError("project path must be a directory")
        result[alias] = str(root)
    base.mkdir(parents=True, mode=0o700, exist_ok=True)
    fd = os.open(base / "mcp.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        json.dump({"projects": result, "allow_task_drafts": allow_drafts}, file, indent=2)
        file.write("\n")


class Bridge:
    def __init__(self, base: Path):
        self.base = base
        config = base / "mcp.json"
        if not config.exists():
            raise ValueError("mcp.json missing; run init locally first")
        private_path(config)
        obj = json.loads(config.read_text(encoding="utf-8"))
        if not isinstance(obj, dict) or set(obj) - {"projects", "allow_task_drafts"}:
            raise ValueError("invalid configuration")
        if not isinstance(obj.get("projects"), dict) or not isinstance(obj.get("allow_task_drafts", False), bool):
            raise ValueError("invalid configuration")
        self.projects: dict[str, Path] = {}
        for alias, path in obj["projects"].items():
            if not ALIAS.fullmatch(alias) or not isinstance(path, str) or not Path(path).is_absolute():
                raise ValueError("invalid project alias or path")
            self.projects[alias] = Path(path).resolve()
        self.allow_drafts = obj.get("allow_task_drafts", False)

    def status(self) -> dict[str, Any]:
        return {"service": "atelier-mcp", "version": VERSION, "online": True,
                "harness_running": self.live_windows() is not None, "project_count": len(self.projects),
                "task_drafts_enabled": self.allow_drafts, "remote_execution": False}

    def list_projects(self) -> list[dict[str, Any]]:
        return [{"alias": alias, "available": path.is_dir()} for alias, path in sorted(self.projects.items())]

    def _alias(self, cwd: str) -> str | None:
        try:
            path = Path(cwd).resolve()
        except (ValueError, OSError, RuntimeError):
            return None
        return next((alias for alias, root in self.projects.items() if root == path), None)

    def live_windows(self) -> list[tuple[str, bool]] | None:
        # Fixed, read-only tmux invocation; no caller-supplied arguments.
        try:
            result = subprocess.run(
                ["tmux", "-L", os.environ.get("ATELIER_SOCKET", "atelier"), "list-windows",
                 "-t", "atelier", "-F", "#{@kind}\t#{@cwd}\t#{window_active}"],
                capture_output=True, text=True, timeout=2, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if result.returncode:
            return None
        windows = []
        for line in result.stdout.splitlines():
            fields = line.split("\t")
            if len(fields) == 3 and fields[0] == "work":
                alias = self._alias(fields[1])
                if alias is not None:
                    windows.append((alias, fields[2] == "1"))
        return windows

    def sessions(self) -> dict[str, Any]:
        rows = {alias: {"project": alias, "saved": 0, "live": 0, "active": False} for alias in self.projects}
        try:
            saved = json.loads((self.base / "state.json").read_text(encoding="utf-8"))
            for tab in saved.get("tabs", []):
                if isinstance(tab, dict) and isinstance(tab.get("cwd"), str):
                    alias = self._alias(tab["cwd"])
                    if alias is not None:
                        rows[alias]["saved"] += 1
        except (OSError, ValueError, AttributeError, TypeError):
            pass
        windows = self.live_windows()
        for alias, active in windows or []:
            rows[alias]["live"] += 1
            rows[alias]["active"] = rows[alias]["active"] or active
        return {"harness_running": windows is not None, "projects": list(rows.values())}

    def _db(self) -> sqlite3.Connection:
        inbox = self.base / "mcp-inbox"
        inbox.mkdir(mode=0o700, exist_ok=True)
        private_path(inbox, directory=True)
        dbfile = inbox / "tasks.sqlite3"
        if dbfile.exists() or dbfile.is_symlink():
            private_path(dbfile)
        else:
            try:
                fd = os.open(dbfile, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                os.close(fd)
            except FileExistsError:
                private_path(dbfile)
        db = sqlite3.connect(dbfile, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS tasks (
            id TEXT PRIMARY KEY, project TEXT NOT NULL, title TEXT NOT NULL,
            objective TEXT NOT NULL, status TEXT NOT NULL,
            created INTEGER NOT NULL, result TEXT NOT NULL DEFAULT ''
        )""")
        return db

    @staticmethod
    def _text(value: str, limit: int, field: str) -> str:
        value = value.strip()
        if not value or len(value) > limit or any(ord(c) < 32 and c not in "\n\t" for c in value) or "\x7f" in value:
            raise ValueError(f"invalid {field}")
        return value

    def draft_task(self, project: str, title: str, objective: str) -> dict[str, str]:
        if not self.allow_drafts:
            raise ValueError("task drafts are disabled by local configuration")
        if project not in self.projects:
            raise ValueError("unknown or unapproved project alias")
        title = self._text(title, 120, "title")
        objective = self._text(objective, 4000, "objective")
        task_id = uuid.uuid4().hex
        db = self._db()
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                if db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] >= MAX_DRAFTS:
                    raise ValueError("inbox capacity reached; local operator must archive tasks")
                db.execute("INSERT INTO tasks VALUES (?, ?, ?, ?, 'draft', ?, '')",
                           (task_id, project, title, objective, int(time.time())))
        finally:
            db.close()
        return {"id": task_id, "status": "draft", "message": "Saved for local review; not executed."}

    def task(self, task_id: str) -> dict[str, Any]:
        if not TASK_ID.fullmatch(task_id):
            raise ValueError("invalid task id")
        db = self._db()
        try:
            row = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if row is None:
                raise ValueError("task not found")
            return dict(row)
        finally:
            db.close()

    def list_tasks(self) -> list[dict[str, Any]]:
        db = self._db()
        try:
            return [dict(row) for row in db.execute(
                "SELECT id, project, title, status, created FROM tasks ORDER BY created DESC")]
        finally:
            db.close()

    def assign_local(self, task_id: str) -> None:
        """Record an operator-confirmed local assignment; remote MCP has no assignment tool."""
        self.task(task_id)
        db = self._db()
        try:
            with db:
                changed = db.execute("UPDATE tasks SET status='assigned' WHERE id=? AND status='draft'",
                                     (task_id,)).rowcount
                if changed != 1:
                    raise ValueError("task is no longer a draft")
        finally:
            db.close()

    def unassign_local(self, task_id: str) -> None:
        """Roll back a local assignment when staging it in the chosen agent pane fails."""
        self.task(task_id)
        db = self._db()
        try:
            with db:
                changed = db.execute("UPDATE tasks SET status='draft' WHERE id=? AND status='assigned'",
                                     (task_id,)).rowcount
                if changed != 1:
                    raise ValueError("task is no longer assigned")
        finally:
            db.close()

    def finish_local(self, task_id: str, result: str, *, decline: bool = False) -> None:
        self.task(task_id)
        result = self._text(result, MAX_RESULT, "result")
        db = self._db()
        try:
            with db:
                changed = db.execute(
                    "UPDATE tasks SET status=?, result=? WHERE id=? AND status IN ('draft','assigned')",
                                     ("declined" if decline else "completed", result, task_id)).rowcount
                if changed != 1:
                    raise ValueError("task is no longer a draft")
        finally:
            db.close()

    def archive_local(self, task_id: str) -> None:
        self.task(task_id)
        db = self._db()
        try:
            with db:
                db.execute("DELETE FROM tasks WHERE id=?", (task_id,))
        finally:
            db.close()


def make_server(bridge: Bridge):
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations
    server = FastMCP("Atelier private bridge", instructions=(
        "Inspect configured Atelier projects and leave software-development task drafts for local review. "
        "No remote execution, browser control, transcript access or automatic approval is available."))
    read = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
    write = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)

    @server.tool(annotations=read)
    def atelier_status() -> dict[str, Any]:
        """Get bridge availability and whether the local Atelier harness is running."""
        return bridge.status()

    @server.tool(annotations=read)
    def atelier_list_projects() -> list[dict[str, Any]]:
        """List only explicitly shared project aliases, never local filesystem paths."""
        return bridge.list_projects()

    @server.tool(annotations=read)
    def atelier_list_sessions() -> dict[str, Any]:
        """Get saved and live session counts for configured projects, not transcripts."""
        return bridge.sessions()

    if bridge.allow_drafts:
        @server.tool(annotations=write)
        def atelier_draft_task(project: str, title: str, objective: str) -> dict[str, str]:
            """Leave a software-development task draft for the local operator. Does not execute it."""
            try:
                return bridge.draft_task(project, title, objective)
            except (OSError, sqlite3.Error):
                raise ValueError("local task inbox is unavailable") from None

        @server.tool(annotations=read)
        def atelier_task_status(task_id: str) -> dict[str, Any]:
            """Read status and any explicitly shared operator result for a known draft ID."""
            try:
                task = bridge.task(task_id)
            except (OSError, sqlite3.Error):
                raise ValueError("local task inbox is unavailable") from None
            if task["project"] not in bridge.projects:
                raise ValueError("project no longer shared")
            return {k: task[k] for k in ("id", "project", "title", "status", "created", "result")}

    return server


def main() -> None:
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="cmd", required=True)
    init = subs.add_parser("init")
    init.add_argument("--project", action="append", default=[], metavar="ALIAS=PATH")
    init.add_argument("--enable-task-drafts", action="store_true")
    subs.add_parser("serve")
    subs.add_parser("tasks")
    show = subs.add_parser("show")
    show.add_argument("id")
    finish = subs.add_parser("complete")
    finish.add_argument("id")
    finish.add_argument("--result-file", required=True, type=Path)
    decline = subs.add_parser("decline")
    decline.add_argument("id")
    decline.add_argument("--reason", required=True)
    archive = subs.add_parser("archive")
    archive.add_argument("id")
    args = parser.parse_args()
    base = config_dir()
    if args.cmd == "init":
        init_config(base, args.project, args.enable_task_drafts)
        print("Private MCP configuration created.")
        return
    bridge = Bridge(base)
    if args.cmd == "serve":
        make_server(bridge).run(transport="stdio")
    elif args.cmd == "tasks":
        print(json.dumps(bridge.list_tasks(), indent=2, ensure_ascii=True))
    elif args.cmd == "show":
        print(json.dumps(bridge.task(args.id), indent=2, ensure_ascii=True))
    elif args.cmd == "complete":
        # Explicit local-only disclosure; MCP cannot designate a result file.
        with args.result_file.open(encoding="utf-8") as file:
            bridge.finish_local(args.id, file.read(MAX_RESULT + 1))
    elif args.cmd == "decline":
        bridge.finish_local(args.id, args.reason, decline=True)
    elif args.cmd == "archive":
        bridge.archive_local(args.id)


if __name__ == "__main__":
    main()
