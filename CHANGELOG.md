# Changelog

## v0.2.0 (2026-12-14)
- **New MCP Tool `everything_folder_tree`**: Instant directory tree digest (file counts & total bytes grouped by relative subfolder depth 1–4) straight from Everything's NTFS index with zero filesystem walks.
- **CLI Diagnostics (`--doctor` & `--version`)**: Run `everything-zero-mcp --doctor` to output a structured JSON check of discovered binaries, IPC readiness, and setup guidance without starting the stdio server.
- Expanded automated pytest coverage to 9 test cases.

## v0.1.0 (2026-12-14)
- Initial public release of `everything-zero-mcp`.
- Added zero-resident on-demand `Everything.exe` lifecycle controller with ownership-safe idle shutdown, 0ms Win32 IPC probe, automatic binary discovery, and CJK-safe output decoding.
- Added 6 MCP tools: `everything_search`, `everything_find_large_files`, `everything_recent_files`, `everything_find_duplicates`, `everything_disk_summary`, and `everything_status`.
- Added dual compatibility with `mcp` 1.x (`FastMCP`) and `mcp` 2.x (`MCPServer`).
- Added DeepSeek Harness `0.2.2-rc.5+` bundle (`dsh-bundle/`), CI workflow, bilingual documentation, and full pytest suite.
