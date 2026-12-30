"""Thin ADB wrapper around the SDK's platform-tools/adb."""
from __future__ import annotations

import subprocess
from dataclasses import dataclass

from .sdk import SdkTools, discover


@dataclass
class CmdResult:
    code: int
    out: str
    err: str

    @property
    def ok(self) -> bool:
        return self.code == 0

    @property
    def text(self) -> str:
        return (self.out + ("\n" + self.err if self.err else "")).strip()


@dataclass
class Device:
    serial: str
    state: str  # device / offline / unauthorized
    is_emulator: bool


class Adb:
    def __init__(self, tools: SdkTools | None = None):
        self.tools = tools or discover()

    def _adb(self) -> str:
        return str(self.tools.require("adb"))

    def raw(self, args: list[str], timeout: int = 60) -> CmdResult:
        try:
            proc = subprocess.run(
                [self._adb(), *args],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            return CmdResult(proc.returncode, proc.stdout, proc.stderr)
        except subprocess.TimeoutExpired:
            return CmdResult(124, "", f"timeout after {timeout}s: adb {' '.join(args)}")
        except FileNotFoundError as e:
            return CmdResult(127, "", str(e))

    def dev(self, serial: str, args: list[str], timeout: int = 60) -> CmdResult:
        return self.raw(["-s", serial, *args], timeout=timeout)

    def shell(self, serial: str, cmd: str, timeout: int = 60) -> CmdResult:
        return self.dev(serial, ["shell", cmd], timeout=timeout)

    def devices(self) -> list[Device]:
        res = self.raw(["devices"])
        out: list[Device] = []
        for line in res.out.splitlines()[1:]:
            line = line.strip()
            if not line or "\t" not in line:
                continue
            serial, state = line.split("\t", 1)
            out.append(
                Device(
                    serial=serial.strip(),
                    state=state.strip(),
                    is_emulator=serial.startswith("emulator-"),
                )
            )
        return out

    def wait_for_device(self, serial: str, timeout: int = 120) -> bool:
        res = self.dev(serial, ["wait-for-device"], timeout=timeout)
        return res.ok

    def wait_boot_complete(self, serial: str, timeout: int = 180) -> bool:
        """Block until sys.boot_completed=1."""
        import time

        self.wait_for_device(serial, timeout=timeout)
        deadline = time.time() + timeout
        while time.time() < deadline:
            r = self.shell(serial, "getprop sys.boot_completed", timeout=10)
            if r.out.strip() == "1":
                return True
            time.sleep(2)
        return False

    def root(self, serial: str) -> CmdResult:
        """Restart adbd as root. Fails on *_playstore (user) builds."""
        return self.dev(serial, ["root"], timeout=30)

    def unroot(self, serial: str) -> CmdResult:
        return self.dev(serial, ["unroot"], timeout=30)

    def remount(self, serial: str) -> CmdResult:
        return self.dev(serial, ["remount"], timeout=60)

    def push(self, serial: str, local: str, remote: str) -> CmdResult:
        return self.dev(serial, ["push", local, remote], timeout=120)

    def whoami(self, serial: str) -> str:
        return self.shell(serial, "whoami").out.strip()

    def getprop(self, serial: str, prop: str) -> str:
        return self.shell(serial, f"getprop {prop}").out.strip()

    def is_adb_root(self, serial: str) -> bool:
        """True if adbd currently runs as root (shell inherits uid 0)."""
        return self.whoami(serial) == "root"
