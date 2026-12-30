"""Acquire / build the su binary that root-enable installs.

We never ship a prebuilt binary. Instead:
  * resolve_su_binary() looks for bin/su-<suffix> if you already have one.
  * build_su() compiles bin/minimal_su.c with the Android NDK (if installed)
    into static binaries for each ABI.

The minimal su is intentionally tiny: it setuid(0)/setgid(0) and exec a shell.
That is enough to satisfy `su -c <cmd>` and root-detection probes, and mirrors
how a toggleable su behaves. For a full Superuser-manager experience, drop in a
Magisk-extracted su instead (see bin/README.md).
"""
from __future__ import annotations

import glob
import os
import platform
import subprocess
from pathlib import Path

# NDK target triples per ABI suffix.
_NDK_TARGET = {
    "arm64": "aarch64-linux-android",
    "arm": "armv7a-linux-androideabi",
    "x86_64": "x86_64-linux-android",
    "x86": "i686-linux-android",
}

_MIN_API = 29  # su needs a fairly recent libc; 29 is a safe floor.


def resolve_su_binary(su_bin_dir: str, suffix: str) -> Path | None:
    p = Path(su_bin_dir) / f"su-{suffix}"
    return p if p.exists() else None


def _find_ndk() -> Path | None:
    # Honor explicit env first.
    for env in ("ANDROID_NDK_HOME", "NDK_HOME", "ANDROID_NDK_ROOT"):
        v = os.environ.get(env)
        if v and Path(v).exists():
            return Path(v)
    # Standard SDK/ndk/<version> layout.
    from .sdk import discover

    sdk = discover()
    ndk_root = sdk.root / "ndk"
    if ndk_root.exists():
        versions = sorted(ndk_root.iterdir(), reverse=True)
        for v in versions:
            if (v / "toolchains").exists():
                return v
    return None


def _clang_for(ndk: Path, suffix: str) -> Path | None:
    system = platform.system()
    host = {
        "Darwin": "darwin-x86_64",  # NDK ships a universal darwin-x86_64 that runs on arm64 via Rosetta/native
        "Linux": "linux-x86_64",
        "Windows": "windows-x86_64",
    }.get(system, "linux-x86_64")
    binroot = ndk / "toolchains" / "llvm" / "prebuilt" / host / "bin"
    target = _NDK_TARGET.get(suffix)
    if not target:
        return None
    # Clang driver names are like: aarch64-linux-android29-clang.
    # On Windows the real driver is the .cmd wrapper (the extension-less file is a
    # shell script that Windows cannot execute -> WinError 193).
    ext = ".cmd" if system == "Windows" else ""
    for name in (f"{target}{_MIN_API}-clang{ext}", f"{target}-clang{ext}"):
        cand = binroot / name
        if cand.exists():
            return cand
    return None


def build_su(bin_dir: str, suffixes: list[str] | None = None) -> dict:
    """Compile minimal_su.c for each requested ABI suffix."""
    bin_path = Path(bin_dir)
    src = bin_path / "minimal_su.c"
    if not src.exists():
        return {"ok": False, "error": f"source not found: {src}"}

    ndk = _find_ndk()
    if ndk is None:
        return {
            "ok": False,
            "error": (
                "Android NDK not found. Install via Android Studio > SDK Manager > "
                "SDK Tools > NDK (Side by side), or set ANDROID_NDK_HOME. "
                "Alternatively provide prebuilt bin/su-<abi> files (see bin/README.md)."
            ),
        }

    suffixes = suffixes or ["arm64", "x86_64"]
    built: list[str] = []
    errors: list[str] = []
    for suf in suffixes:
        clang = _clang_for(ndk, suf)
        if clang is None:
            errors.append(f"{suf}: no clang driver in NDK {ndk.name}")
            continue
        out = bin_path / f"su-{suf}"
        cmd = [str(clang), "-static", "-O2", "-s", "-o", str(out), str(src)]
        # Windows cannot CreateProcess a .cmd/.bat directly; run it through cmd.
        if platform.system() == "Windows" and str(clang).lower().endswith((".cmd", ".bat")):
            cmd = ["cmd", "/c", *cmd]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        except (subprocess.TimeoutExpired, FileNotFoundError) as e:
            errors.append(f"{suf}: {e}")
            continue
        if proc.returncode == 0 and out.exists():
            os.chmod(out, 0o755)
            built.append(str(out))
        else:
            errors.append(f"{suf}: {proc.stderr.strip() or 'compile failed'}")

    return {"ok": bool(built), "built": built, "errors": errors, "ndk": str(ndk)}


def list_su_binaries(bin_dir: str) -> list[str]:
    return sorted(glob.glob(str(Path(bin_dir) / "su-*")))
