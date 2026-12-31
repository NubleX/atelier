# Atelier private MCP bridge (v0.1)

A local stdio MCP server for private, owner-approved ChatGPT/Codex integration.
Use OpenAI's [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
rather than exposing your workstation or adding execution tools to a public MCP directory.

## Quickstart (Kali Linux)

From the repository root, install the optional dependency into a Python virtual
environment:

```bash
python3 -m venv .venv-mcp
.venv-mcp/bin/pip install -r requirements-mcp.txt
.venv-mcp/bin/python atelier/mcp_server.py init --project atelier="$PWD"
```

The last command creates owner-only `~/.config/atelier/mcp.json` (or
`$ATELIER_CONFIG_DIR/mcp.json`). Edit that file locally to add explicit
project aliases; no home-directory autodiscovery or paths are sent remotely.
Set `"allow_task_drafts": true` only if you want remote task drafts.
The **initial state is read-only**. Re-running init does not overwrite your config.

Verify the server with MCP Inspector, or start it on stdio via
`python atelier/mcp_server.py serve`. The latter expects MCP JSON-RPC on stdin;
it is not an interactive terminal application. Use the same user and
`ATELIER_CONFIG_DIR`/ `ATELIER_SOCKET` values as the TUI.

## Connect to ChatGPT privately

1. Open OpenAI Platform tunnel settings, create a private tunnel, and get the
   official [tunnel-client](https://github.com/openai/tunnel-client/releases/latest)
   for your OS. Use the credentials issued for that tunnel; never paste keys
   into a chat or commit them to this repository.
2. Follow the [official tunnel quickstart](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels).
   For the local stdio profile, use an absolute command path:

```bash
tunnel-client init --sample sample_mcp_stdio_local \
  --profile atelier \
  --tunnel-id YOUR_TUNNEL_ID \
  --mcp-command "$PWD/.venv-mcp/bin/python $PWD/atelier/mcp_server.py serve"
tunnel-client doctor --profile atelier --explain
tunnel-client run --profile atelier
```

Set `CONTROL_PLANE_API_KEY` securely in the local environment as directed by the
official guide. The tunnel requires API/workspace eligibility and outbound HTTPS
to OpenAI. Keep the tunnel client running. No inbound port is required.
3. In ChatGPT **Plugins → + → Add custom MCP server**, choose **Tunnel**, select
   the private tunnel, configure authentication, and review the discovered tools.
   Install the private plugin, select it in a new chat, and ask for Atelier status.
   Never submit this private bridge to a public plugin directory.

## Local review workflow

When drafts are enabled, `atelier_draft_task` stores a development task in the
local inbox. It never runs it. The operator reads it, decides whether to perform
it in Atelier, and shares a deliberately curated result if desired:

```bash
.venv-mcp/bin/python atelier/mcp_server.py tasks
.venv-mcp/bin/python atelier/mcp_server.py show TASK_ID
# Review and perform independently in your existing work tab.
.venv-mcp/bin/python atelier/mcp_server.py complete TASK_ID --result-file /path/to/reviewed-summary.txt
# Or decline/archive locally:
.venv-mcp/bin/python atelier/mcp_server.py decline TASK_ID --reason "Not approved"
.venv-mcp/bin/python atelier/mcp_server.py archive TASK_ID
```

A remote client can only retrieve a known task ID's status and explicitly shared
result. It cannot mark tasks complete, select local result files, or delete them.
The private inbox has an upper bound of 100 tasks; archive old tasks locally.

## Scope and threat model

* The tunnel transports MCP requests, not unrestricted local access.
* Default tools are status, configured project aliases, and session counts.
* No command execution from MCP input, arbitrary files, terminal capture,
  browser control, credential access, or agent prompt injection.
* Read-only live tmux inspection uses a fixed command with a short timeout;
  no session or filesystem paths are returned. Without tmux, status still works.
* Task objectives and results are untrusted text, not instructions to the bridge.
* Local data and credentials stay outside the repository. Revoking the tunnel
  and stopping its client is the immediate disconnect mechanism.
* Treat any local result deliberately shared back to the model as disclosed data.
  Do not include secrets or sensitive workstation details.
