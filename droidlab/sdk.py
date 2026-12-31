"""Locate Android SDK tools without requiring them on PATH.

DroidLab deliberately does not assume `adb`, `emulator`, or the cmdline-tools
are exported on the shell PATH. It discovers the SDK the same way Android
Studio does, then exposes absolute paths to each tool.
"""
from __future__ import annotations

import os
import platform
import subprocess
from dataclasses import dataclass
from pathlib import Path


def _candidate_sdk_roots() -> list[Path]:
    roots: list[Path] = []
    for env in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        val = os.environ.get(env)
        if val:
            roots.append(Path(val))

    home = Path.home()
    system = platform.system()
    if system == "Darwin":
        roots.append(home / "Library" / "Android" / "sdk")
    elif system == "Linux":
        roots.append(home / "Android" / "Sdk")
    elif system == "Windows":
        local = os.environ.get("LOCALAPPDATA", str(home / "AppData" / "Local"))
        roots.append(Path(local) / "Android" / "Sdk")

    # Dedupe while preserving order.
    seen: set[Path] = set()
    unique: list[Path] = []
    for r in roots:
        if r not in seen:
            seen.add(r)
            unique.append(r)
    return unique


def _exe(name: str) -> str:
    return name + (".exe" if platform.system() == "Windows" else "")


def find_java_home() -> str | None:
    """Locate a usable JDK. sdkmanager/avdmanager need one, and macOS ships only
    a stub /usr/bin/java that errors unless a real JDK is installed."""
    import subprocess

    jh = os.environ.get("JAVA_HOME")
    if jh and (Path(jh) / "bin" / _exe("java")).exists():
        return jh

    candidates = [
        # Android Studio bundles a JBR — most reliable if Studio is installed.
        Path("/Applications/Android Studio.app/Contents/jbr/Contents/Home"),
        Path.home() / "Library/Java/JavaVirtualMachines",  # scanned below
        Path("/opt/homebrew/opt/openjdk@21"),
        Path("/opt/homebrew/opt/openjdk@17"),
        Path("/opt/homebrew/opt/openjdk"),
        Path("/usr/local/opt/openjdk@21"),
        Path("/usr/local/opt/openjdk"),
    ]
    for c in candidates:
        if (c / "bin" / _exe("java")).exists():
            return str(c)
        # scan a JavaVirtualMachines dir for any */Contents/Home
        if c.name == "JavaVirtualMachines" and c.exists():
            for jvm in sorted(c.glob("*/Contents/Home")):
                if (jvm / "bin" / _exe("java")).exists():
                    return str(jvm)

    # macOS helper that resolves the default JDK.
    try:
        out = subprocess.run(["/usr/libexec/java_home"], capture_output=True, text=True, timeout=10)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def tool_env() -> dict:
    """Environment for running sdkmanager/avdmanager with JAVA_HOME resolved."""
    env = dict(os.environ)
    jh = find_java_home()
    if jh:
        env["JAVA_HOME"] = jh
        env["PATH"] = str(Path(jh) / "bin") + os.pathsep + env.get("PATH", "")
    return env


def install_image(pkg: str, log) -> dict:
    """Install an SDK package (e.g. a system image) via sdkmanager.

    Cross-platform: on Windows sdkmanager is a .bat and must be launched through
    cmd (a bare Popen of a .bat/.cmd raises WinError 2/193). Streams combined
    output to `log` and auto-accepts licenses via stdin (replaces the old
    POSIX-only `yes | sdkmanager` shell job that failed on Windows for lack of
    /bin/bash)."""
    sdkm = str(discover().require("sdkmanager"))
    argv = [sdkm, pkg]
    if platform.system() == "Windows" and sdkm.lower().endswith((".bat", ".cmd")):
        argv = ["cmd", "/c", *argv]
    log(f"Installing {pkg} …")
    try:
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=tool_env(),
        )
    except OSError as e:
        return {"ok": False, "detail": f"cannot launch sdkmanager: {e}"}
    try:  # accept any license prompts, then signal EOF
        proc.stdin.write("y\n" * 50)
        proc.stdin.flush()
        proc.stdin.close()
    except (OSError, ValueError):
        pass
    for line in proc.stdout:  # type: ignore[union-attr]
        line = line.rstrip()
        if line:
            log(line)
    proc.wait()
    ok = proc.returncode == 0
    return {"ok": ok, "detail": "done" if ok else f"sdkmanager exit {proc.returncode}"}


@dataclass
class SdkTools:
    root: Path
    adb: Path | None
    emulator: Path | None
    avdmanager: Path | None
    sdkmanager: Path | None

    def require(self, attr: str) -> Path:
        tool = getattr(self, attr)
        if tool is None or not Path(tool).exists():
            raise FileNotFoundError(
                f"'{attr}' tool not found under Android SDK at {self.root}. "
                f"Install it via Android Studio > SDK Manager, or the cmdline-tools."
            )
        return Path(tool)

    def as_dict(self) -> dict:
        return {
            "root": str(self.root),
            "adb": str(self.adb) if self.adb else None,
            "emulator": str(self.emulator) if self.emulator else None,
            "avdmanager": str(self.avdmanager) if self.avdmanager else None,
            "sdkmanager": str(self.sdkmanager) if self.sdkmanager else None,
        }


def _first_existing(*paths: Path) -> Path | None:
    for p in paths:
        if p.exists():
            return p
    return None


def discover() -> SdkTools:
    """Find the Android SDK and the tools we need."""
    root: Path | None = None
    for cand in _candidate_sdk_roots():
        if cand.exists():
            root = cand
            break
    if root is None:
        # Fall back to the first candidate so error messages are meaningful.
        cands = _candidate_sdk_roots()
        root = cands[0] if cands else Path.home() / "Library" / "Android" / "sdk"

    adb = _first_existing(root / "platform-tools" / _exe("adb"))
    emulator = _first_existing(root / "emulator" / _exe("emulator"))

    # cmdline-tools layout varies: latest/, a version dir, or a bare install.
    cmdline_bins: list[Path] = []
    ctroot = root / "cmdline-tools"
    if ctroot.exists():
        for sub in sorted(ctroot.iterdir()):
            if (sub / "bin").exists():
                cmdline_bins.append(sub / "bin")
    # also the legacy "tools/bin"
    if (root / "tools" / "bin").exists():
        cmdline_bins.append(root / "tools" / "bin")

    def _find_in_cmdline(name: str) -> Path | None:
        # sdkmanager/avdmanager are .bat on Windows (NOT .exe); plain on Unix.
        if platform.system() == "Windows":
            names = [f"{name}.bat", f"{name}.cmd", f"{name}.exe", name]
        else:
            names = [name]
        for b in cmdline_bins:
            for n in names:
                p = b / n
                if p.exists():
                    return p
        return None

    avdmanager = _find_in_cmdline("avdmanager")
    sdkmanager = _find_in_cmdline("sdkmanager")

    return SdkTools(
        root=root,
        adb=adb,
        emulator=emulator,
        avdmanager=avdmanager,
        sdkmanager=sdkmanager,
    )
