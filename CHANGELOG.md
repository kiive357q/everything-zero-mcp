# Changelog

## v0.1.0 (2026-12-14)
- Initial public release of `everything-zero-mcp`.
- Added zero-resident on-demand `Everything.exe` lifecycle controller with ownership-safe idle shutdown, 0ms Win32 IPC probe, automatic binary discovery, and CJK-safe output decoding.
- Added 6 MCP tools: `everything_search`, `everything_find_large_files`, `everything_recent_files`, `everything_find_duplicates`, `everything_disk_summary`, and `everything_status`.
- Added dual compatibility with `mcp` 1.x (`FastMCP`) and `mcp` 2.x (`MCPServer`).
- Added DeepSeek Harness `0.2.2-rc.5+` bundle (`dsh-bundle/`), CI workflow, bilingual documentation, and full pytest suite.
