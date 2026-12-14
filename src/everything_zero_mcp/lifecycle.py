"""On-demand lifecycle & discovery controller for voidtools Everything + es.exe.

Key design guarantees:
1. Zero resident RAM when idle: Everything.exe is only launched on demand when
   its IPC notification window is absent.
2. Ownership-safe auto-exit: Only terminates Everything.exe after the idle TTL
   if THIS process started it. Never kills a user's manually opened instance.
3. Portable discovery: Resolves es.exe and Everything.exe from env vars, PATH,
   common Windows install paths, Scoop/Chocolatey/Winget shims, or Registry.
"""

from __future__ import annotations

import atexit
import ctypes
import os
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable


@dataclass(frozen=True)
class EverythingPaths:
    es_exe: str | None
    everything_exe: str | None


def _read_registry_install_dir() -> str | None:
    if sys.platform != "win32":
        return None
    try:
        import winreg  # type: ignore[import-not-found]
    except Exception:
        return None
    subkeys = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\voidtools\Everything"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\voidtools\Everything"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\voidtools\Everything"),
    ]
    for hive, subkey in subkeys:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                val, _ = winreg.QueryValueEx(key, "InstallLocation")
                if val and Path(val).exists():
                    return str(val)
        except OSError:
            continue
    return None


def discover_binaries(env: dict[str, str] | None = None) -> EverythingPaths:
    """Locate es.exe and Everything.exe without hardcoded user paths."""
    env_map = env if env is not None else dict(os.environ)

    def _first_existing(candidates: list[str | None]) -> str | None:
        for raw in candidates:
            if not raw:
                continue
            p = Path(raw)
            if p.is_file():
                return str(p)
        return None

    program_files = env_map.get("ProgramFiles", r"C:\Program Files")
    program_files_x86 = env_map.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    local_app_data = env_map.get("LOCALAPPDATA", "")
    user_profile = env_map.get("USERPROFILE", "")
    choco = env_map.get("ChocolateyInstall", r"C:\ProgramData\chocolatey")
    reg_dir = _read_registry_install_dir()

    es_candidates = [
        env_map.get("EVERYTHING_ES_EXE"),
        shutil.which("es.exe"),
        shutil.which("es"),
        str(Path(program_files) / "Everything" / "es.exe"),
        str(Path(program_files_x86) / "Everything" / "es.exe"),
        str(Path(reg_dir) / "es.exe") if reg_dir else None,
        str(Path(user_profile) / "scoop" / "shims" / "es.exe") if user_profile else None,
        str(Path(choco) / "bin" / "es.exe"),
        str(Path(local_app_data) / "Microsoft" / "WinGet" / "Links" / "es.exe") if local_app_data else None,
    ]
    ev_candidates = [
        env_map.get("EVERYTHING_EXE"),
        shutil.which("Everything.exe"),
        shutil.which("Everything64.exe"),
        str(Path(reg_dir) / "Everything.exe") if reg_dir else None,
        str(Path(program_files) / "Everything" / "Everything.exe"),
        str(Path(program_files_x86) / "Everything" / "Everything.exe"),
        str(Path(local_app_data) / "Programs" / "Everything" / "Everything.exe") if local_app_data else None,
        str(Path(user_profile) / "scoop" / "apps" / "everything" / "current" / "Everything.exe")
        if user_profile
        else None,
    ]
    return EverythingPaths(
        es_exe=_first_existing(es_candidates),
        everything_exe=_first_existing(ev_candidates),
    )


def decode_es_bytes(raw: bytes) -> str:
    """Decode es.exe output safely across UTF-8 and CJK legacy Windows codepages."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("gb18030", errors="replace")


def default_ipc_probe() -> bool:
    if sys.platform != "win32":
        return False
    try:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        return bool(user32.FindWindowW("EVERYTHING_TASKBAR_NOTIFICATION", None))
    except Exception:
        return False


class EverythingController:
    """Manages on-demand Everything startup, query execution, and idle shutdown."""

    def __init__(
        self,
        *,
        es_exe: str | None = None,
        everything_exe: str | None = None,
        idle_exit_seconds: float | None = None,
        ipc_probe: Callable[[], bool] | None = None,
        runner: Callable[..., subprocess.CompletedProcess[bytes]] | None = None,
        spawner: Callable[..., Any] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        discovered = discover_binaries()
        self.es_exe = es_exe if es_exe is not None else discovered.es_exe
        self.everything_exe = everything_exe if everything_exe is not None else discovered.everything_exe

        raw_ttl = os.environ.get("EVERYTHING_IDLE_EXIT_SECONDS", "90")
        try:
            env_ttl = float(raw_ttl)
        except ValueError:
            env_ttl = 90.0
        self.idle_exit_seconds = max(0.0, idle_exit_seconds if idle_exit_seconds is not None else env_ttl)

        self._ipc_probe = ipc_probe or default_ipc_probe
        self._runner = runner or subprocess.run
        self._spawner = spawner or subprocess.Popen
        self._sleep = sleep_fn or time.sleep

        self._lock = threading.Lock()
        self._started_by_us = False
        self._idle_timer: threading.Timer | None = None
        self._last_query_ts: float | None = None

        atexit.register(self.shutdown_if_owned)

    @property
    def owns_process(self) -> bool:
        with self._lock:
            return self._started_by_us

    def is_ipc_ready(self) -> bool:
        return bool(self._ipc_probe())

    def shutdown_if_owned(self) -> bool:
        """Exit Everything cleanly if and only if this controller spawned it."""
        with self._lock:
            if not self._started_by_us:
                return False
            self._started_by_us = False
            if self._idle_timer is not None:
                self._idle_timer.cancel()
                self._idle_timer = None

        if self.everything_exe and Path(self.everything_exe).exists():
            try:
                self._runner(
                    [self.everything_exe, "-exit"],
                    capture_output=True,
                    timeout=8,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                return True
            except Exception:
                return False
        return False

    def _touch_idle_timer(self) -> None:
        with self._lock:
            self._last_query_ts = time.time()
            if not self._started_by_us or self.idle_exit_seconds <= 0:
                return
            if self._idle_timer is not None:
                self._idle_timer.cancel()
            timer = threading.Timer(self.idle_exit_seconds, self.shutdown_if_owned)
            timer.daemon = True
            timer.start()
            self._idle_timer = timer

    def _start_on_demand(self) -> bool:
        if not self.everything_exe or not Path(self.everything_exe).exists():
            return False
        flags = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
        self._spawner(
            [self.everything_exe, "-startup"],
            creationflags=flags,
            close_fds=True,
        )
        with self._lock:
            self._started_by_us = True
        return True

    def _wait_for_ipc(self, max_attempts: int = 25, interval: float = 0.25) -> bool:
        for _ in range(max_attempts):
            self._sleep(interval)
            if self.is_ipc_ready():
                return True
        return False

    def run_es(self, args: list[str], timeout: int = 12) -> dict[str, Any]:
        """Execute es.exe with automatic on-demand Everything wake-up and idle timer refresh."""
        if not self.es_exe or not Path(self.es_exe).exists():
            return {
                "ok": False,
                "error": (
                    "es.exe not found. Install Everything Command-Line Interface (ES) and ensure "
                    "es.exe is on PATH or set EVERYTHING_ES_EXE."
                ),
            }

        es_timeout_ms = max(1000, (timeout - 2) * 1000)
        cmd = [self.es_exe, "-timeout", str(es_timeout_ms), *args]

        def _exec() -> subprocess.CompletedProcess[bytes] | None:
            try:
                return self._runner(
                    cmd,
                    capture_output=True,
                    timeout=timeout,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except subprocess.TimeoutExpired:
                return None

        if not self.is_ipc_ready() and self._start_on_demand():
            self._wait_for_ipc()

        proc = _exec()
        if proc is None:
            return {"ok": False, "returncode": -1, "error": f"es.exe timed out after {timeout}s"}

        if proc.returncode == 0:
            self._touch_idle_timer()
            lines = [ln.strip() for ln in decode_es_bytes(proc.stdout).splitlines() if ln.strip()]
            return {"ok": True, "lines": lines}

        # Everything IPC exit code 8 = IPC window not found; retry once after spawning
        if proc.returncode == 8 and self._start_on_demand():
            self._wait_for_ipc()
            proc = _exec()
            if proc is None:
                return {"ok": False, "returncode": -1, "error": "es.exe timed out after on-demand start"}
            if proc.returncode == 0:
                self._touch_idle_timer()
                lines = [ln.strip() for ln in decode_es_bytes(proc.stdout).splitlines() if ln.strip()]
                return {"ok": True, "lines": lines}

        err = decode_es_bytes(proc.stderr).strip() or decode_es_bytes(proc.stdout).strip()
        return {"ok": False, "returncode": proc.returncode, "error": err or f"es.exe failed (rc={proc.returncode})"}

    def status(self) -> dict[str, Any]:
        with self._lock:
            owns = self._started_by_us
            last_q = self._last_query_ts
        remaining = None
        if owns and last_q is not None and self.idle_exit_seconds > 0:
            remaining = round(max(0.0, self.idle_exit_seconds - (time.time() - last_q)), 1)
        return {
            "ok": bool(self.es_exe and Path(self.es_exe).exists()),
            "es_exe": self.es_exe,
            "everything_exe": self.everything_exe,
            "ipc_ready": self.is_ipc_ready(),
            "owns_process": owns,
            "idle_exit_seconds": self.idle_exit_seconds,
            "idle_shutdown_remaining_seconds": remaining,
        }
