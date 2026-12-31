<p align="center">
  <a href="https://idarti.com"><img src="docs/logo.svg" alt="atelier" width="720"></a>
</p>

<p align="center">
  <a href="https://idarti.com"><img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-bc96ee?style=flat-square&labelColor=150b22&logo=python&logoColor=white"></a>
  <a href="https://idarti.com"><img alt="tmux 3.4+" src="https://img.shields.io/badge/tmux-3.4%2B-3dd5e6?style=flat-square&labelColor=150b22&logo=tmux&logoColor=white"></a>
  <a href="https://idarti.com"><img alt="prompt_toolkit" src="https://img.shields.io/badge/TUI-prompt_toolkit-e879b8?style=flat-square&labelColor=150b22"></a>
  <a href="https://idarti.com"><img alt="Claude Code" src="https://img.shields.io/badge/for-Claude%20Code-d946a8?style=flat-square&labelColor=150b22&logo=claude&logoColor=white"></a>
  <a href="https://idarti.com"><img alt="Linux and macOS" src="https://img.shields.io/badge/platform-linux%20%7C%20macos-6cb4f7?style=flat-square&labelColor=150b22&logo=linux&logoColor=white"></a>
  <a href="https://idarti.com"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-22d36e?style=flat-square&labelColor=150b22"></a>
  <a href="https://idarti.com"><img alt="version" src="https://img.shields.io/github/v/tag/NubleX/atelier?style=flat-square&labelColor=150b22&color=e879b8&label=version"></a>
  <a href="https://idarti.com"><img alt="last commit" src="https://img.shields.io/github/last-commit/NubleX/atelier?style=flat-square&labelColor=150b22&color=9a85bd"></a>
  <a href="https://idarti.com"><img alt="idarti.com" src="https://img.shields.io/badge/by-ID%20ArtCraft-e879b8?style=flat-square&labelColor=150b22"></a>
</p>

# atelier

An Aurelia-skinned terminal for [Claude Code](https://claude.com/claude-code) and ChatGPT models through
Codex CLI, with project tabs, a git-aware work tree, a Claude usage dashboard, a system tab, and a text browser.

tmux hosts both local CLI processes. Each agent uses its own login, model provider, settings, skills, hooks,
and MCP servers. Sign in through the agent CLI you use. Atelier has no API key setup of its own.

**[v0.2.0](https://github.com/NubleX/atelier/releases/tag/v0.2.0)** adds Claude and Codex model selection,
the Sol inbox, and an explicit Exit control that saves your tabs and stops their processes.

![A work tab: work tree on the left, Claude Code in the middle, model and usage dash on the right](docs/workspace.png)

## Screenshots

| Welcome | Manage (`ccadmin`) |
| --- | --- |
| ![Welcome screen with the banner, your counts and recent projects](docs/welcome.png) | ![ccadmin listing plugins, skills and MCP servers](docs/manage.png) |

![System tab: disk bars, cleanup candidates and deleted-but-open files](docs/system.png)

The side panels follow the window width; see Responsive below.

## Install

Requires Linux or macOS with `tmux` 3.4+ (developed and tested on 3.7c), Python 3.10+ expected (only 3.14 tested),
and at least one of `claude` or `codex` installed. `lynx` is optional (for `tbrowse`).

```bash
git clone --branch v0.2.0 https://github.com/NubleX/atelier.git
cd atelier
python3 -m pip install -r requirements.txt
./install.sh                         # links atelier, tbrowse, ccadmin into ~/.local/bin
atelier --version
atelier
```

Use a Python virtual environment if your system manages Python packages. Activate it when installing and
opening Atelier. Keep `~/.local/bin` on your `PATH`. Press **F3** to choose a project and model.

For an existing checkout, fetch the release tag and switch to it. Run the dependency installation and
`./install.sh` again from that checkout.

```bash
git fetch --tags origin
git switch --detach v0.2.0
```

`./install.sh --skill` also links the `text-browser` skill into `~/.claude/skills` so Claude knows about `tbrowse`.

## Keys and mouse

| Key | Does |
| --- | --- |
| F1 | home (welcome screen) |
| F2 | system tab: processes, network, disk and cleanup |
| F3 | new tab (choose a project, then an agent and model) |
| F4 | rename this tab (also: double-click it) |
| F5 / F6 | hide or show the work tree / the dash panel |
| F7 | manage plugins, skills and MCP servers (`ccadmin`) |
| F8 | close this tab (asks first) |
| F9 | reset the panel widths |
| F10 | Sol / ChatGPT local task inbox |
| F11 | choose a model for a new tab in the current project |
| Ctrl+Q | exit Atelier and stop all agent tabs (asks first) |
| Alt+1..9 | jump to a tab |
| Ctrl+Space | tmux prefix for everything else |

Click **Exit** in the top bar or press **Ctrl+Q**, then confirm to save the tab list and stop Atelier. Any agent
turns still running in those tabs end when Atelier closes. You can also run `atelier exit` from another terminal.

Drag a pane border to resize the work tree or dash. On release the width snaps to a preset (tree 20/30/40/50,
dash 32/44/60/80) when within 3 columns, otherwise it stays where you left it. Drag a panel narrower than 14
columns and it closes; the `tree` / `dash` buttons or F5 / F6 bring it back. Widths are remembered in
`~/.config/atelier/layout.json`.

Claude Code starts in its fullscreen mode (`CLAUDE_CODE_NO_FLICKER=1`), the only mode in which it reports mouse
clicks, so the buttons of your mods (the band above the prompt) respond. Scrolling then happens inside Claude
Code. Set `ATELIER_FULLSCREEN=0` to start it the old way.

The picker lists Claude model aliases and models from the local Codex cache. Choose **Default** to let that CLI
load its own settings. You can also launch a model by ID with `atelier new . --agent codex --model MODEL`.

## What is in it

- **Welcome**: gradient banner, greeting, your model, skill, plugin and MCP counts, which tools are installed,
  the tabs you can continue and your recent projects. Click or press Enter to open one. Put
  `{"name": "Ada"}` in `~/.config/atelier/config.json` to be greeted by name; otherwise it uses your login.
- **Tabs that remember**: Atelier saves each tab's name, folder, agent, launch model, and Claude session ID in
  `~/.config/atelier/state.json`. Claude tabs resume from their saved session. Codex tabs stay live when you
  detach. If the tmux server stops, Atelier opens Codex tabs with the saved model and you can use `/resume` to
  return to an earlier Codex conversation.
- **Work tree**: git status colors, branch and worktree count. Double-click or Enter on a file puts `@path` in
  the agent's prompt. A pink diamond marks files touched in the last 30 seconds.
- **Dash**: model buttons that send `/model <alias>`, token counts read from the transcript (no cost or
  context-window percentage: those numbers are not available to it), and a live feed of Claude's tool calls.
  Shell commands that use `tbrowse` or Ghidra's `analyzeHeadless` are tagged `[text-web]` and `[ghidra]`.
- **System tab**: processes with kill, network connections with throughput, disk bars, deleted-but-still-open
  files, and cleanup of an allowlist of user-owned caches. Cleanup refuses symlinked roots. Old Claude
  transcripts have a separate opt-in row because history search depends on them.
- **Sol tab**: local inbox for task drafts received by the private ChatGPT bridge. Review the objective, assign it
  to a matching open Claude or Codex tab, decline it, archive it, or share a curated completion. Assignment
  stages text in the agent's prompt for the operator to review and submit manually. The bridge is optional.
  Local Claude and Codex tabs work without it. [Private bridge setup](docs/MCP-BRIDGE.md)
- **`ccadmin`**: a mouse-and-keyboard manager for plugins, skills and MCP servers (enable, disable, remove).
- **`tbrowse`**: web pages and search as plain text through lynx. Fast, cheap on tokens, usable by subagents.

## Responsive

The work tree appears from 100 columns. Claude tabs also show the dash from 150 columns. Resize the window
and the panels follow.

## Skin

Colors are the Aurelia palette in `atelier/theme.py`: change `Palette` there and the tmux theme, every panel
and the welcome banner follow.

## Known limits

- A session is matched to a tab by the newest transcript in its folder, so two tabs in the same folder can swap
  sessions on restore.
- Developed on one machine. Other terminals, tmux versions and macOS are untested.
- Pages that need JavaScript, or that show a bot check, come back empty from `tbrowse`. It says what lynx got.

## Tests

```
python3 -m unittest discover -s tests -t .
```

The unit tests cover the transcript parser, the deletion-safety rules and the core helpers. The TUI itself was
checked by running it in a detached tmux and reading the screen with `capture-pane`; see
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## More

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): how it works and why tmux is the engine
- [docs/SETUP-AUDIT.md](docs/SETUP-AUDIT.md): how a cluttered Claude Code setup was untangled, with the commands
- [examples/skill-library](examples/skill-library): the script that moved skills into a department layout

MIT licensed.
