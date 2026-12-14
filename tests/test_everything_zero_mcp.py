"""Unit tests for everything-zero-mcp lifecycle, safety, and tool outputs."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from everything_zero_mcp import server
from everything_zero_mcp.lifecycle import EverythingController, decode_es_bytes, discover_binaries


def _cp(rc: int = 0, stdout: bytes = b"", stderr: bytes = b"") -> subprocess.CompletedProcess[bytes]:
    return subprocess.CompletedProcess(args=["es.exe"], returncode=rc, stdout=stdout, stderr=stderr)


def test_discover_binaries_honors_env_overrides(tmp_path: Path) -> None:
    es = tmp_path / "es.exe"
    ev = tmp_path / "Everything.exe"
    es.write_bytes(b"MZ")
    ev.write_bytes(b"MZ")
    paths = discover_binaries(env={"EVERYTHING_ES_EXE": str(es), "EVERYTHING_EXE": str(ev)})
    assert paths.es_exe == str(es)
    assert paths.everything_exe == str(ev)


def test_decode_es_bytes_handles_utf8_and_gb18030() -> None:
    assert decode_es_bytes("文档/测试.md".encode("utf-8")) == "文档/测试.md"
    assert decode_es_bytes("中文目录/报告.pdf".encode("gb18030")) == "中文目录/报告.pdf"


def test_on_demand_wakeup_and_ownership_safe_shutdown(tmp_path: Path) -> None:
    es = tmp_path / "es.exe"
    ev = tmp_path / "Everything.exe"
    es.write_bytes(b"MZ")
    ev.write_bytes(b"MZ")

    state = {"ipc": False, "spawned": [], "ran": []}

    def spawner(cmd: list[str], **_kw: Any) -> None:
        state["spawned"].append(cmd)
        state["ipc"] = True

    def runner(cmd: list[str], **_kw: Any) -> subprocess.CompletedProcess[bytes]:
        state["ran"].append(cmd)
        if "-exit" in cmd:
            state["ipc"] = False
            return _cp(0)
        return _cp(0, stdout=b'"C:\\Work\\notes.md",1234,2026-12-14 10:00\r\n')

    ctrl = EverythingController(
        es_exe=str(es),
        everything_exe=str(ev),
        idle_exit_seconds=60.0,
        ipc_probe=lambda: state["ipc"],
        runner=runner,
        spawner=spawner,
        sleep_fn=lambda _: None,
    )

    res = ctrl.run_es(["notes"])
    assert res["ok"] is True
    assert len(state["spawned"]) == 1
    assert ctrl.owns_process is True
    assert ctrl.shutdown_if_owned() is True
    assert ctrl.owns_process is False
    assert any("-exit" in cmd for cmd in state["ran"])


def test_never_kills_user_preexisting_everything(tmp_path: Path) -> None:
    es = tmp_path / "es.exe"
    ev = tmp_path / "Everything.exe"
    es.write_bytes(b"MZ")
    ev.write_bytes(b"MZ")

    ran: list[list[str]] = []

    def runner(cmd: list[str], **_kw: Any) -> subprocess.CompletedProcess[bytes]:
        ran.append(cmd)
        return _cp(0, stdout=b'"C:\\Work\\a.txt",10,2026-12-14\r\n')

    ctrl = EverythingController(
        es_exe=str(es),
        everything_exe=str(ev),
        idle_exit_seconds=10.0,
        ipc_probe=lambda: True,
        runner=runner,
        spawner=lambda *a, **kw: pytest.fail("Should not spawn when IPC is already ready"),
        sleep_fn=lambda _: None,
    )
    res = ctrl.run_es(["a.txt"])
    assert res["ok"] is True
    assert ctrl.owns_process is False
    assert ctrl.shutdown_if_owned() is False
    assert not any("-exit" in cmd for cmd in ran)


def test_ipc_rc8_triggers_retry(tmp_path: Path) -> None:
    es = tmp_path / "es.exe"
    ev = tmp_path / "Everything.exe"
    es.write_bytes(b"MZ")
    ev.write_bytes(b"MZ")

    calls = {"n": 0, "ipc": True}

    def runner(cmd: list[str], **_kw: Any) -> subprocess.CompletedProcess[bytes]:
        calls["n"] += 1
        if calls["n"] == 1:
            return _cp(8, stderr=b"IPC window not found")
        return _cp(0, stdout=b'"C:\\Docs\\ok.pdf",500,2026-12-14\r\n')

    ctrl = EverythingController(
        es_exe=str(es),
        everything_exe=str(ev),
        idle_exit_seconds=0.0,
        ipc_probe=lambda: calls["ipc"],
        runner=runner,
        spawner=lambda *a, **kw: None,
        sleep_fn=lambda _: None,
    )
    res = ctrl.run_es(["ok.pdf"])
    assert res["ok"] is True
    assert calls["n"] == 2


def test_search_sanitizes_flag_injection_and_parses_tools(tmp_path: Path) -> None:
    es = tmp_path / "es.exe"
    es.write_bytes(b"MZ")
    seen_args: list[list[str]] = []

    sample_csv = (
        '"C:\\Data\\backup.zip",104857600,2026-12-14 09:00\r\n'
        '"D:\\Mirror\\backup.zip",104857600,2026-12-13 09:00\r\n'
        '"C:\\Data\\model.gguf",524288000,2026-12-12 08:00\r\n'
    ).encode("utf-8")

    def runner(cmd: list[str], **_kw: Any) -> subprocess.CompletedProcess[bytes]:
        seen_args.append(cmd)
        return _cp(0, stdout=sample_csv)

    ctrl = EverythingController(
        es_exe=str(es),
        everything_exe=None,
        idle_exit_seconds=0.0,
        ipc_probe=lambda: True,
        runner=runner,
        sleep_fn=lambda _: None,
    )
    server.set_controller(ctrl)
    try:
        r1 = server.everything_search(query="-export-csv foo.txt", ext=".pdf;md")
        assert r1["ok"] is True
        assert "-export-csv" not in seen_args[-1]
        assert "ext:pdf;md" in seen_args[-1]

        bad_ext = server.everything_search(query="test", ext="pdf && whoami")
        assert bad_ext["ok"] is False

        bad_drive = server.everything_find_large_files(drive="C:\\..\\evil")
        assert bad_drive["ok"] is False

        dupes = server.everything_find_duplicates(min_size_mb=1)
        assert dupes["ok"] is True
        assert dupes["duplicate_groups"] == 1
        assert dupes["total_reclaimable_bytes"] == 104857600

        summary = server.everything_disk_summary()
        assert summary["ok"] is True
        assert summary["sampled_files"] == 3
        assert summary["top_extensions"][0]["ext"] == "gguf"

        st = server.everything_status()
        assert st["ok"] is True
        assert st["ipc_ready"] is True
    finally:
        server.set_controller(None)


def test_folder_tree_groups_subfolders_by_depth_and_bytes(tmp_path: Path) -> None:
    es = tmp_path / "es.exe"
    es.write_bytes(b"MZ")

    sample_csv = (
        '"C:\\Proj\\README.md",100,2026-12-14 09:00\r\n'
        '"C:\\Proj\\src\\app.py",2000,2026-12-14 09:00\r\n'
        '"C:\\Proj\\src\\core\\engine.py",5000,2026-12-14 09:00\r\n'
        '"C:\\Proj\\src\\core\\deep\\util.py",3000,2026-12-14 09:00\r\n'
        '"C:\\Proj\\docs\\guide.md",400,2026-12-14 09:00\r\n'
    ).encode("utf-8")

    ctrl = EverythingController(
        es_exe=str(es),
        everything_exe=None,
        idle_exit_seconds=0.0,
        ipc_probe=lambda: True,
        runner=lambda cmd, **_kw: _cp(0, stdout=sample_csv),
        sleep_fn=lambda _: None,
    )
    server.set_controller(ctrl)
    try:
        tree = server.everything_folder_tree(path="C:\\Proj", max_depth=2, max_entries=100)
        assert tree["ok"] is True
        assert tree["sampled_files"] == 5
        assert tree["total_bytes"] == 10500
        by_folder = {f["folder"]: f for f in tree["folders"]}
        assert by_folder["."]["files"] == 1
        assert by_folder["src/core"]["files"] == 2
        assert by_folder["src/core"]["bytes"] == 8000
        assert by_folder["docs"]["bytes"] == 400
    finally:
        server.set_controller(None)


def test_folder_tree_rejects_empty_path() -> None:
    res = server.everything_folder_tree(path="   ")
    assert res["ok"] is False


def test_cli_doctor_and_version_output_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    es = tmp_path / "es.exe"
    es.write_bytes(b"MZ")
    ctrl = EverythingController(
        es_exe=str(es),
        everything_exe=None,
        idle_exit_seconds=0.0,
        ipc_probe=lambda: True,
        runner=lambda cmd, **_kw: _cp(0),
        sleep_fn=lambda _: None,
    )
    server.set_controller(ctrl)
    try:
        server.main(["--version"])
        ver_out = capsys.readouterr().out.strip()
        assert ver_out.startswith("everything-zero-mcp 0.2.0")

        server.main(["--doctor"])
        doc_out = capsys.readouterr().out
        assert '"ok": true' in doc_out
        assert '"version": "0.2.0"' in doc_out
    finally:
        server.set_controller(None)
