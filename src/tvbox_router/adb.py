"""Thin, testable wrapper around the `adb` command-line tool."""

from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field


class AdbError(RuntimeError):
    """Raised when an adb command fails or the device is unusable."""


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[[Sequence[str], float], CommandResult]


def subprocess_runner(argv: Sequence[str], timeout: float) -> CommandResult:
    """Default runner: executes argv without a shell (safe for Windows paths)."""
    try:
        proc = subprocess.run(
            list(argv),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise AdbError(f"adb executable not found: {argv[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise AdbError(f"adb timed out after {timeout}s: {' '.join(argv[1:])}") from exc
    return CommandResult(proc.returncode, proc.stdout, proc.stderr)


@dataclass
class Adb:
    """Talks to one device identified by `serial` (e.g. ``100.64.0.10:5555``)."""

    serial: str
    adb_path: str = "adb"
    timeout: float = 60.0
    runner: Runner = field(default=subprocess_runner, repr=False)

    def __post_init__(self) -> None:
        if not self.serial:
            raise ValueError("serial must not be empty (use --serial or TVBOX_SERIAL)")

    # -- low level -------------------------------------------------------
    def _exec(self, args: Sequence[str], *, device: bool = True, check: bool = True,
              timeout: float | None = None) -> str:
        argv = [self.adb_path, *(["-s", self.serial] if device else []), *args]
        res = self.runner(argv, timeout or self.timeout)
        if check and res.returncode != 0:
            msg = (res.stderr or res.stdout).strip()
            raise AdbError(f"adb {' '.join(args)} failed ({res.returncode}): {msg}")
        return res.stdout

    # -- high level ------------------------------------------------------
    def connect(self) -> str:
        """`adb connect` for network serials; no-op output for USB serials."""
        if ":" not in self.serial:
            return "usb"
        out = self._exec(["connect", self.serial], device=False, check=False)
        if "connected to" not in out:
            raise AdbError(f"cannot connect to {self.serial}: {out.strip()}")
        return out.strip()

    def state(self) -> str:
        return self._exec(["get-state"], check=False).strip()

    def shell(self, cmd: str, *, check: bool = True, timeout: float | None = None) -> str:
        return self._exec(["shell", cmd], check=check, timeout=timeout)

    def root_shell(self, cmd: str, *, check: bool = True) -> str:
        """Run `cmd` as root via the firmware's `su` (userdebug builds)."""
        return self.shell(f"su 0 sh -c {shlex.quote(cmd)}", check=check)

    def run_root_script(self, script: str, *, check: bool = True) -> str:
        """Push a multi-line script to the device and run it as root.

        Avoids fragile quoting of newlines through Windows -> adb -> sh.
        """
        remote = "/data/local/tmp/tvbox_script.sh"
        fd, local = tempfile.mkstemp(suffix=".sh")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(script.rstrip("\n") + "\n")
            self.push(local, remote)
            return self.shell(f"su 0 sh {remote}; rm -f {remote}", check=check)
        finally:
            os.unlink(local)

    def has_root(self) -> bool:
        out = self.shell("su 0 id", check=False)
        return "uid=0(" in out

    def getprop(self, name: str) -> str:
        return self.shell(f"getprop {shlex.quote(name)}").strip()

    def push(self, local: str, remote: str) -> None:
        self._exec(["push", local, remote])

    def install(self, apk: str) -> None:
        out = self._exec(["install", "-r", apk], timeout=600)
        if "Success" not in out:
            raise AdbError(f"install failed: {out.strip()}")

    def reboot(self) -> None:
        self._exec(["reboot"], check=False)
