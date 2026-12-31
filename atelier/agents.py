"""Local agent executables and the models offered by the new-tab picker."""
from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

AGENTS = {"claude": "Claude Code", "codex": "ChatGPT / Codex"}


@dataclass(frozen=True)
class Model:
    agent: str
    name: str
    slug: str = ""


def agent_binary(agent: str) -> str | None:
    binary = shutil.which(agent)
    if binary or agent != "codex":
        return binary
    # tmux can outlive the interactive shell that initialized nvm.
    if binary := shutil.which("codex", path=os.environ.get("NVM_BIN", "")):
        return binary
    home = Path.home()
    roots = (Path(os.environ["NVM_DIR"]),) if os.environ.get("NVM_DIR") else (home / ".nvm", home / ".config/nvm")
    for root in roots:
        versions = root.glob("versions/node/v[0-9]*")
        for version in sorted(versions, key=_node_version, reverse=True):
            if binary := shutil.which("codex", path=str(version / "bin")):
                return binary
    return None


def _node_version(path: Path) -> tuple[int, ...]:
    return tuple(int(part) for part in path.name[1:].split(".") if part.isdecimal())


def _codex_models() -> list[Model]:
    codex_home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    try:
        catalog = json.loads((codex_home / "models_cache.json").read_text(encoding="utf-8"))["models"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    if not isinstance(catalog, list):
        return []
    models: dict[str, Model] = {}
    for item in catalog:
        if not isinstance(item, dict) or item.get("visibility") != "list":
            continue
        slug = item.get("slug")
        if isinstance(slug, str) and slug.isprintable():
            name = item.get("display_name")
            models[slug] = Model("codex", name if isinstance(name, str) and name.isprintable() else slug, slug)
    return list(models.values())


def available_models() -> list[Model]:
    models = []
    if agent_binary("claude"):
        models.extend((Model("claude", "Default"), Model("claude", "Fable", "fable"), Model("claude", "Opus", "opus"),
                       Model("claude", "Sonnet", "sonnet"), Model("claude", "Haiku", "haiku")))
    if agent_binary("codex"):
        models.extend([Model("codex", "Default"), *_codex_models()])
    return models
