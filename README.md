# everything-zero-mcp

[English](README.md) · [简体中文](README.zh-CN.md)

**Zero-resident Windows Everything MCP server & DeepSeek Harness plugin.**
Give your AI agent millisecond full-disk NTFS search without keeping Everything resident in RAM all day.

## Why Zero-Resident?

Most Everything MCP wrappers assume `Everything.exe` stays running in your system tray 24/7, consuming 80–300 MB of memory even when no search happens for hours.

`everything-zero-mcp` solves this cleanly:
1. **0 ms IPC Probe**: Checks the Win32 `EVERYTHING_TASKBAR_NOTIFICATION` window before calling `es.exe`.
2. **Silent On-Demand Wake**: If Everything isn't running, launches `Everything.exe -startup` completely windowless (`CREATE_NO_WINDOW | DETACHED_PROCESS`), waits for IPC readiness, and executes your query.
3. **Ownership-Safe Auto-Exit**: Automatically calls `Everything.exe -exit` after `EVERYTHING_IDLE_EXIT_SECONDS` (default **90s**) of inactivity—**and ONLY if this MCP server started it**, so your manually opened Everything window is never killed.
4. **Zero Hardcoded Paths**: Automatically locates `es.exe` and `Everything.exe` via env vars, `PATH`, Program Files, Scoop, Chocolatey, WinGet, and Windows Registry.
5. **Dual MCP SDK Compatibility**: Works cleanly with both `mcp` 1.x (`FastMCP`) and `mcp` 2.x (`MCPServer`).

## MCP Tools (6)

| Tool | Purpose |
| :--- | :--- |
| `everything_search` | Millisecond full-disk search with path filter, extension filter, regex, case sensitivity, files/folders-only, and sorting (`dm` / `size` / `name`). |
| `everything_find_large_files` | Find large files above `min_size_mb` across a drive or directory instantly. |
| `everything_recent_files` | List most recently modified files (optionally restricted to `within_hours` or extensions). |
| `everything_find_duplicates` | Cluster likely duplicate files (same filename + exact byte size) purely from NTFS metadata with zero disk reads. |
| `everything_disk_summary` | Summarize largest extensions & directories directly from Everything's index. |
| `everything_status` | Inspect discovered binary paths, IPC readiness, ownership state, and idle auto-exit countdown. |

## Prerequisites (Windows)

1. Install [voidtools Everything](https://www.voidtools.com/) (keep the lightweight ~10 MB **Everything Service** enabled; you may disable "Start Everything on system startup").
2. Install the [Everything Command-Line Interface (`es.exe`)](https://www.voidtools.com/downloads/#cli) and place it on `PATH` (or set `EVERYTHING_ES_EXE`).

## Installation

```powershell
pip install git+https://github.com/kiive357q/everything-zero-mcp.git
```

## Client Configuration

### Claude Desktop / Antigravity / Codex / Cursor / Windsurf

```json
{
  "mcpServers": {
    "everything-zero": {
      "command": "everything-zero-mcp",
      "env": {
        "EVERYTHING_IDLE_EXIT_SECONDS": "90"
      }
    }
  }
}
```

### DeepSeek Harness (DSH `0.2.2-rc.5+`)

Install the included bundle under `dsh-bundle/`:

```powershell
dsh plugin --profile desktop add ./dsh-bundle
```

## Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `EVERYTHING_ES_EXE` | auto-discovered | Explicit path to `es.exe` |
| `EVERYTHING_EXE` | auto-discovered | Explicit path to `Everything.exe` |
| `EVERYTHING_IDLE_EXIT_SECONDS` | `90` | Idle seconds before exiting MCP-owned `Everything.exe` (`0` disables auto-exit) |
| `MCP_TRANSPORT` | `stdio` | MCP transport mode |

## Development & Tests

```powershell
pip install -e ".[dev]"
pytest -v
```

## License

MIT © 2026 kiive357q
