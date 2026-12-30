"""Genymotion-style root toggle.

Design goal (per user request): root is enabled by *physically installing* an
su binary into the system image, and disabled by *physically removing* it from
every well-known path -- not merely by dropping adbd privileges. After
disable(), `ls /system/xbin/su` returns "No such file", exactly the behavior
asked for.

Mechanism
---------
enable(serial):
    1. restart adbd as root (needs a *-userdebug* / non-playstore image)
    2. make /system writable (remount; fall back to disable-verity + reboot)
    3. push the arch-matched su binary to the install paths
    4. chmod 06755 (setuid root) so an unprivileged app can escalate
    5. (optional) drop a tiny Superuser marker so managers detect it

disable(serial):
    1. restart adbd as root (required to delete from /system)
    2. remount /system rw
    3. rm -f su from *every* scrub path (thorough, multi-location)
    4. setenforce 1 so SELinux status looks clean again
    5. adb unroot so the shell itself is no longer uid 0

status(serial):  what IS on the device right now (files + exec capability)
verify(serial):  simulate what a root-detection library would observe
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from .adb import Adb
from .config import load_settings
from .subuild import resolve_su_binary


# ABI -> our su binary suffix
_ABI_SUFFIX = {
    "arm64-v8a": "arm64",
    "armeabi-v7a": "arm",
    "x86_64": "x86_64",
    "x86": "x86",
}


@dataclass
class RootStatus:
    serial: str
    adbd_user: str = "unknown"
    adb_root_supported: bool = False
    present_paths: list[str] = field(default_factory=list)
    exec_works: bool = False
    active: bool = False  # su present AND functional (uid=0 escalation works)
    selinux: str = "unknown"
    build_type: str = "unknown"
    abi: str = "unknown"
    rooted: bool = False
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return self.__dict__


class RootControl:
    def __init__(self, adb: Adb | None = None):
        self.adb = adb or Adb()
        self.settings = load_settings()

    # ---- helpers -------------------------------------------------------

    def _abi(self, serial: str) -> str:
        abi = self.adb.getprop(serial, "ro.product.cpu.abi")
        return abi or "unknown"

    def _su_suffix(self, serial: str) -> str:
        abi = self._abi(serial)
        return _ABI_SUFFIX.get(abi, "arm64")

    def _ensure_adb_root(self, serial: str, log: list[str]) -> bool:
        if self.adb.is_adb_root(serial):
            log.append("adbd already running as root")
            return True
        r = self.adb.root(serial)
        log.append(f"adb root: {r.text or 'ok'}")
        # adbd restarts; reconnect.
        self.adb.wait_for_device(serial, timeout=30)
        time.sleep(1)
        if self.adb.is_adb_root(serial):
            return True
        # Typical message on user/playstore builds:
        #   "adbd cannot run as root in production builds"
        return False

    def _ensure_system_writable(self, serial: str, log: list[str]) -> bool:
        """Best-effort make /system writable across AVD API levels."""
        r = self.adb.remount(serial)
        log.append(f"remount: {r.text or 'ok'}")
        if r.ok and "remount succeeded" in r.text.lower() or r.ok and "succeed" in r.text.lower():
            return True
        if r.ok:
            # Some builds return 0 with a notice; probe by touching a file.
            probe = self.adb.shell(serial, "touch /system/.droidlab_rw && rm -f /system/.droidlab_rw && echo RW")
            if probe.out.strip() == "RW":
                return True

        # Fall back: disable dm-verity, reboot, retry. Costs a reboot.
        log.append("remount not confirmed; trying disable-verity + reboot")
        dv = self.adb.dev(serial, ["disable-verity"], timeout=30)
        log.append(f"disable-verity: {dv.text or 'ok'}")
        self.adb.dev(serial, ["reboot"], timeout=30)
        if not self.adb.wait_boot_complete(serial, timeout=180):
            log.append("device did not finish booting after reboot")
            return False
        self._ensure_adb_root(serial, log)
        r2 = self.adb.remount(serial)
        log.append(f"remount (post-reboot): {r2.text or 'ok'}")
        probe = self.adb.shell(serial, "touch /system/.droidlab_rw && rm -f /system/.droidlab_rw && echo RW")
        return probe.out.strip() == "RW"

    # ---- public API ----------------------------------------------------

    def status(self, serial: str) -> RootStatus:
        st = RootStatus(serial=serial)
        st.adbd_user = self.adb.whoami(serial) or "unknown"
        st.build_type = self.adb.getprop(serial, "ro.build.type") or "unknown"
        st.abi = self._abi(serial)
        st.selinux = self.adb.shell(serial, "getenforce").out.strip() or "unknown"

        # adb root supported? userdebug/eng yes; user/playstore no.
        st.adb_root_supported = st.build_type in ("userdebug", "eng")
        if not st.adb_root_supported:
            st.notes.append(
                f"build.type='{st.build_type}': adb root is blocked. "
                "Use a google_apis (non-playstore) image, or a Magisk-patched boot."
            )

        for p in self.settings["su_scrub_paths"]:
            r = self.adb.shell(serial, f"test -e {p} && echo yes")
            if r.out.strip() == "yes":
                st.present_paths.append(p)

        ex = self.adb.shell(serial, "su -c id 2>&1")
        st.exec_works = "uid=0" in ex.out
        st.active = st.exec_works
        st.rooted = bool(st.present_paths) or st.exec_works

        # Post-reboot half-state: files survive the writable-system overlay, but
        # the setuid bit is stripped and adbd drops back to shell, so root is
        # detectable yet not usable.
        if st.present_paths and not st.exec_works:
            st.notes.append(
                "su files present but NOT active (setuid lost after reboot / adbd not root). "
                "Run 'root on' to reactivate, or 'root off' to remove them."
            )
        return st

    def enable(self, serial: str) -> dict:
        log: list[str] = []
        suffix = self._su_suffix(serial)
        su_local = resolve_su_binary(self.settings["su_bin_dir"], suffix)
        if su_local is None:
            return {
                "ok": False,
                "log": log,
                "error": (
                    f"No su binary for abi suffix '{suffix}'. Expected a file "
                    f"'su-{suffix}' under {self.settings['su_bin_dir']}. "
                    f"Run: ./dlab su build   (needs Android NDK) "
                    f"or see bin/README.md to obtain one."
                ),
            }

        if not self._ensure_adb_root(serial, log):
            return {
                "ok": False,
                "log": log,
                "error": (
                    "Cannot gain adb root on this image (likely a *_playstore / "
                    "user build). Switch to a google_apis image or a Magisk boot."
                ),
            }

        if not self._ensure_system_writable(serial, log):
            return {"ok": False, "log": log, "error": "Could not make /system writable."}

        # Stage once in a writable tmp, then copy into each system path.
        self.adb.push(serial, str(su_local), "/data/local/tmp/.dl_su")
        self.adb.shell(serial, "chmod 0755 /data/local/tmp/.dl_su")

        installed: list[str] = []
        for path in self.settings["su_install_paths"]:
            parent = path.rsplit("/", 1)[0]
            self.adb.shell(serial, f"mkdir -p {parent}")
            cp = self.adb.shell(serial, f"cp /data/local/tmp/.dl_su {path}")
            if cp.err and "No such" in cp.err:
                log.append(f"skip {path}: {cp.err.strip()}")
                continue
            self.adb.shell(serial, f"chmod 06755 {path}")
            self.adb.shell(serial, f"chown 0:0 {path}")
            installed.append(path)
            log.append(f"installed su -> {path} (06755)")

        self.adb.shell(serial, "rm -f /data/local/tmp/.dl_su")

        ex = self.adb.shell(serial, "su -c id 2>&1")
        exec_works = "uid=0" in ex.out
        log.append(f"verify su exec: {'OK (uid=0)' if exec_works else ex.out.strip()}")

        return {
            "ok": bool(installed),
            "log": log,
            "installed_paths": installed,
            "exec_works": exec_works,
        }

    def disable(self, serial: str) -> dict:
        log: list[str] = []
        if not self._ensure_adb_root(serial, log):
            return {
                "ok": False,
                "log": log,
                "error": (
                    "Need adb root to delete su from /system on this image. "
                    "This image does not permit it."
                ),
            }
        if not self._ensure_system_writable(serial, log):
            return {"ok": False, "log": log, "error": "Could not make /system writable."}

        removed: list[str] = []
        for path in self.settings["su_scrub_paths"]:
            pre = self.adb.shell(serial, f"test -e {path} && echo yes")
            if pre.out.strip() != "yes":
                continue
            self.adb.shell(serial, f"rm -f {path}")
            post = self.adb.shell(serial, f"test -e {path} && echo yes")
            if post.out.strip() != "yes":
                removed.append(path)
                log.append(f"removed {path}")
            else:
                log.append(f"FAILED to remove {path}")

        # Restore a clean-looking SELinux posture.
        self.adb.shell(serial, "setenforce 1")
        log.append("setenforce 1 (Enforcing)")

        # Drop adbd back to non-root so the shell is not uid 0 either.
        ur = self.adb.unroot(serial)
        log.append(f"adb unroot: {ur.text or 'ok'}")
        self.adb.wait_for_device(serial, timeout=30)

        # Confirm absence.
        still = []
        for path in self.settings["su_scrub_paths"]:
            r = self.adb.shell(serial, f"test -e {path} && echo yes")
            if r.out.strip() == "yes":
                still.append(path)

        return {
            "ok": not still,
            "log": log,
            "removed_paths": removed,
            "remaining_paths": still,
        }

    def verify(self, serial: str) -> dict:
        """Simulate what a RootBeer-style detector would see."""
        checks: dict = {}

        # 1. su binary file existence (the most common check)
        detected_files = []
        for p in self.settings["su_scrub_paths"]:
            r = self.adb.shell(serial, f"test -e {p} && echo yes")
            if r.out.strip() == "yes":
                detected_files.append(p)
        checks["su_files_detected"] = detected_files

        # 2. which su (PATH lookup used by Runtime.exec)
        checks["which_su"] = self.adb.shell(serial, "command -v su || echo none").out.strip()

        # 3. su exec actually elevates
        checks["su_exec_uid0"] = "uid=0" in self.adb.shell(serial, "su -c id 2>&1").out

        # 4. known root-manager packages
        pkgs = []
        for pkg in (
            "com.topjohnwu.magisk",
            "eu.chainfire.supersu",
            "com.noshufou.android.su",
            "com.koushikdutta.superuser",
            "de.robv.android.xposed.installer",
        ):
            r = self.adb.shell(serial, f"pm list packages {pkg}")
            if pkg in r.out:
                pkgs.append(pkg)
        checks["root_packages"] = pkgs

        # 5. dangerous props / emulator indicators (informational, not su)
        checks["ro.build.type"] = self.adb.getprop(serial, "ro.build.type")
        checks["ro.build.tags"] = self.adb.getprop(serial, "ro.build.tags")
        checks["ro.debuggable"] = self.adb.getprop(serial, "ro.debuggable")
        checks["selinux"] = self.adb.shell(serial, "getenforce").out.strip()
        checks["ro.product.model"] = self.adb.getprop(serial, "ro.product.model")
        checks["ro.hardware"] = self.adb.getprop(serial, "ro.hardware")

        root_signal = bool(detected_files) or checks["su_exec_uid0"] or bool(pkgs)
        emulator_signal = (
            "ranchu" in checks["ro.hardware"]
            or "goldfish" in checks["ro.hardware"]
            or "sdk" in checks["ro.product.model"].lower()
        )
        return {
            "checks": checks,
            "verdict": {
                "root_detected": root_signal,
                "emulator_detected": emulator_signal,
                "clean_of_su": not detected_files and not checks["su_exec_uid0"],
            },
        }
