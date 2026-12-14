"""MCP server exposing millisecond Windows NTFS search with zero resident memory."""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import shlex
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from . import __version__

try:
    from mcp.server.mcpserver import MCPServer as _MCPServer
except ImportError:  # mcp 1.x compatibility
    from mcp.server.fastmcp import FastMCP as _MCPServer  # type: ignore[no-redef]

from .lifecycle import EverythingController

mcp = _MCPServer("everything-zero-mcp")
_controller: EverythingController | None = None

_SAFE_EXT_RE = re.compile(r"^[a-zA-Z0-9;._+-]{1,120}$")
_SAFE_DRIVE_RE = re.compile(r"^[a-zA-Z]$")


def get_controller() -> EverythingController:
    global _controller
    if _controller is None:
        _controller = EverythingController()
    return _controller


def set_controller(ctrl: EverythingController | None) -> None:
    global _controller
    _controller = ctrl


def _sanitize_query_terms(query: str) -> list[str]:
    """Tokenize user query safely and neutralize accidental es.exe CLI switch injection."""
    cleaned = re.sub(r"[\x00-\x1f\x7f]", " ", query or "").strip()
    if not cleaned:
        return []
    try:
        tokens = shlex.split(cleaned, posix=False)
    except ValueError:
        tokens = cleaned.split()
    safe_tokens: list[str] = []
    for tok in tokens:
        # Prevent leading hyphen from being interpreted as an es.exe flag (e.g. -export-csv)
        if tok.startswith("-") and not tok.startswith("-\"") and len(tok) > 1:
            safe_tokens.append(f"!{tok[1:]}" if tok[1] != "-" else tok.lstrip("-"))
        else:
            safe_tokens.append(tok)
    return safe_tokens


def _parse_csv_rows(lines: list[str]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    if not lines:
        return results
    reader = csv.reader(io.StringIO("\n".join(lines)))
    for row in reader:
        if len(row) >= 3:
            full_path, size_raw, dm_raw = row[0], row[1], row[2]
            results.append({
                "path": full_path,
                "size_bytes": int(size_raw) if size_raw.isdigit() else None,
                "date_modified": dm_raw,
            })
        elif len(row) == 1 and row[0]:
            results.append({"path": row[0], "size_bytes": None, "date_modified": ""})
    return results


@mcp.tool()
def everything_search(
    query: str,
    path_filter: str = "",
    ext: str = "",
    sort: str = "dm",
    limit: int = 30,
    regex: bool = False,
    case_sensitive: bool = False,
    files_only: bool = False,
    folders_only: bool = False,
) -> dict[str, Any]:
    """Search files across all local NTFS drives in milliseconds via Everything.

    Args:
        query: Filename substring or Everything query syntax (e.g. 'report 2026').
        path_filter: Optional directory prefix (e.g. 'C:\\Projects').
        ext: Optional extension filter without leading dot (e.g. 'pdf' or 'py;md').
        sort: 'dm' (date modified desc), 'size' (size desc), 'name' (name asc).
        limit: Maximum results to return (1-200).
        regex: Treat query as a regular expression.
        case_sensitive: Enable case-sensitive matching.
        files_only: Return only files.
        folders_only: Return only folders.
    """
    cap = max(1, min(200, int(limit)))
    sort_flag = {
        "dm": "-sort-date-modified-descending",
        "size": "-sort-size-descending",
        "name": "-sort-name-ascending",
    }.get((sort or "dm").lower(), "-sort-date-modified-descending")

    args: list[str] = ["-n", str(cap), sort_flag, "-size", "-dm", "-csv", "-no-header"]
    if regex:
        args.append("-r")
    if case_sensitive:
        args.append("-case")
    if path_filter.strip():
        args.extend(["-path", path_filter.strip()])

    terms: list[str] = []
    if files_only and not folders_only:
        terms.append("file:")
    elif folders_only and not files_only:
        terms.append("folder:")

    clean_ext = ext.strip().lstrip(".")
    if clean_ext:
        if not _SAFE_EXT_RE.match(clean_ext):
            return {"ok": False, "error": f"Invalid extension filter: {ext}"}
        terms.append(f"ext:{clean_ext}")

    terms.extend(_sanitize_query_terms(query))
    args.extend(terms)

    res = get_controller().run_es(args)
    if not res["ok"]:
        return res

    rows = _parse_csv_rows(res["lines"])
    return {"ok": True, "count": len(rows), "results": rows}


@mcp.tool()
def everything_find_large_files(
    min_size_mb: int = 100,
    drive: str = "",
    path_filter: str = "",
    limit: int = 30,
) -> dict[str, Any]:
    """Instantly find large files above min_size_mb across local drives or a folder."""
    mb = max(1, int(min_size_mb))
    pf = path_filter.strip()
    if not pf and drive.strip():
        letter = drive.strip().rstrip(":\\/")
        if not _SAFE_DRIVE_RE.match(letter):
            return {"ok": False, "error": f"Invalid drive letter: {drive}"}
        pf = f"{letter.upper()}:\\"
    return everything_search(query=f"size:>{mb}mb", path_filter=pf, sort="size", limit=limit, files_only=True)


@mcp.tool()
def everything_recent_files(
    path_filter: str = "",
    ext: str = "",
    limit: int = 25,
    within_hours: int = 0,
) -> dict[str, Any]:
    """List the most recently modified files under a folder or across all indexed drives."""
    query = ""
    if within_hours and int(within_hours) > 0:
        hrs = max(1, min(8760, int(within_hours)))
        query = f"dm:last{hrs}hours"
    return everything_search(query=query, path_filter=path_filter, ext=ext, sort="dm", limit=limit, files_only=True)


@mcp.tool()
def everything_find_duplicates(
    name_pattern: str = "",
    path_filter: str = "",
    min_size_mb: int = 1,
    limit: int = 30,
) -> dict[str, Any]:
    """Cluster likely duplicate files (identical filename + exact byte size) using zero disk reads."""
    mb = max(0, int(min_size_mb))
    size_q = f"size:>{mb}mb" if mb > 0 else "size:>0"
    q = f"{size_q} {name_pattern}".strip()
    scan = everything_search(query=q, path_filter=path_filter, sort="size", limit=200, files_only=True)
    if not scan["ok"]:
        return scan

    groups: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for item in scan["results"]:
        size = item.get("size_bytes")
        if size is None or size <= 0:
            continue
        basename = Path(item["path"]).name.lower()
        groups[(basename, size)].append(item)

    dupes = []
    for (basename, size), items in sorted(groups.items(), key=lambda kv: kv[0][1] * (len(kv[1]) - 1), reverse=True):
        if len(items) > 1:
            dupes.append({
                "filename": basename,
                "size_bytes": size,
                "copies": len(items),
                "reclaimable_bytes": size * (len(items) - 1),
                "paths": [x["path"] for x in items],
            })
            if len(dupes) >= max(1, min(100, int(limit))):
                break

    return {
        "ok": True,
        "duplicate_groups": len(dupes),
        "total_reclaimable_bytes": sum(g["reclaimable_bytes"] for g in dupes),
        "groups": dupes,
    }


@mcp.tool()
def everything_disk_summary(
    path_filter: str = "",
    ext: str = "",
    sample_limit: int = 200,
    top_n: int = 15,
) -> dict[str, Any]:
    """Summarize the largest files by extension and parent directory directly from Everything's index."""
    scan = everything_search(
        query="size:>0",
        path_filter=path_filter,
        ext=ext,
        sort="size",
        limit=max(10, min(200, int(sample_limit))),
        files_only=True,
    )
    if not scan["ok"]:
        return scan

    by_ext: Counter[str] = Counter()
    by_dir: Counter[str] = Counter()
    total_bytes = 0
    for item in scan["results"]:
        size = item.get("size_bytes") or 0
        total_bytes += size
        p = Path(item["path"])
        suffix = (p.suffix.lower().lstrip(".") or "(no-ext)")
        by_ext[suffix] += size
        by_dir[str(p.parent)] += size

    cap = max(1, min(50, int(top_n)))
    return {
        "ok": True,
        "sampled_files": len(scan["results"]),
        "sampled_total_bytes": total_bytes,
        "top_extensions": [{"ext": k, "bytes": v} for k, v in by_ext.most_common(cap)],
        "top_directories": [{"directory": k, "bytes": v} for k, v in by_dir.most_common(cap)],
    }


@mcp.tool()
def everything_folder_tree(
    path: str,
    max_depth: int = 2,
    max_entries: int = 120,
) -> dict[str, Any]:
    """Build a compact directory digest (file counts & total bytes per subfolder) from Everything's index with zero disk walks.

    Args:
        path: Root directory path to summarize (e.g. 'C:\\Projects\\my-app').
        max_depth: Maximum folder depth relative to path (1-4).
        max_entries: Maximum indexed entries to sample from Everything (10-500).
    """
    root_raw = (path or "").strip()
    if not root_raw:
        return {"ok": False, "error": "path is required"}
    depth_cap = max(1, min(4, int(max_depth)))
    sample_cap = max(10, min(500, int(max_entries)))

    scan = everything_search(query="", path_filter=root_raw, sort="name", limit=sample_cap, files_only=True)
    if not scan["ok"]:
        return scan

    norm_root = root_raw.replace("/", "\\").rstrip("\\")
    prefix_lower = norm_root.lower() + "\\"
    buckets: dict[str, dict[str, int]] = defaultdict(lambda: {"files": 0, "bytes": 0})
    total_bytes = 0

    for item in scan["results"]:
        full = str(item.get("path") or "").replace("/", "\\")
        size = item.get("size_bytes") or 0
        total_bytes += size
        if full.lower().startswith(prefix_lower):
            rel = full[len(prefix_lower):]
        else:
            rel = Path(full).name
        parts = [p for p in rel.split("\\") if p]
        if len(parts) <= 1:
            folder_key = "."
        else:
            folder_key = "/".join(parts[:-1][:depth_cap])
        buckets[folder_key]["files"] += 1
        buckets[folder_key]["bytes"] += size

    folders = [
        {"folder": k, "files": v["files"], "bytes": v["bytes"]}
        for k, v in sorted(buckets.items(), key=lambda kv: (-kv[1]["bytes"], kv[0]))
    ]
    return {
        "ok": True,
        "root": norm_root,
        "max_depth": depth_cap,
        "sampled_files": len(scan["results"]),
        "total_bytes": total_bytes,
        "folders": folders,
    }


@mcp.tool()
def everything_status() -> dict[str, Any]:
    """Inspect discovered Everything binaries, IPC readiness, and zero-resident idle auto-exit state."""
    return get_controller().status()


def run_doctor() -> dict[str, Any]:
    """Return non-interactive diagnostics for troubleshooting Everything CLI & IPC availability."""
    st = get_controller().status()
    ready = bool(st.get("es_exe")) and bool(st.get("ipc_ready") or st.get("everything_exe"))
    return {
        "ok": ready,
        "version": __version__,
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "status": st,
        "advice": (
            "Ready for millisecond zero-resident NTFS search."
            if ready
            else "Install Voidtools Everything + es.exe, or set EVERYTHING_ES_EXE and EVERYTHING_EXE environment variables."
        ),
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="everything-zero-mcp",
        description="Zero-resident Windows Everything MCP server",
    )
    parser.add_argument("--doctor", action="store_true", help="Print JSON diagnostics and exit")
    parser.add_argument("--version", action="store_true", help="Print package version and exit")
    parser.add_argument("--transport", default=os.environ.get("MCP_TRANSPORT", "stdio"))
    args = parser.parse_args(argv)

    if args.version:
        print(f"everything-zero-mcp {__version__}")
        return
    if args.doctor:
        print(json.dumps(run_doctor(), ensure_ascii=False, indent=2))
        return
    mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
