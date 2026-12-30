"""AVD discovery, creation, and launching.

Launch always uses -writable-system, which is the precondition for the
Genymotion-style root toggle (installing/removing su under /system).
"""
from __future__ import annotations

import configparser
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from .sdk import SdkTools, discover, tool_env


def _avd_home() -> Path:
    import os

    envd = os.environ.get("ANDROID_AVD_HOME")
    if envd:
        return Path(envd)
    return Path.home() / ".android" / "avd"


@dataclass
class Avd:
    name: str
    path: Path
    target: str = ""
    abi: str = ""
    device: str = ""

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "path": str(self.path),
            "target": self.target,
            "abi": self.abi,
            "device": self.device,
        }


@dataclass
class SystemImage:
    """A system-images/<api>/<tag>/<abi> entry."""

    api: str
    tag: str
    abi: str
    path: Path
    rootable: bool  # google_apis / default => adb root ok; playstore => no

    def as_dict(self) -> dict:
        return {
            "api": self.api,
            "tag": self.tag,
            "abi": self.abi,
            "path": str(self.path),
            "rootable": self.rootable,
            "id": f"system-images;{self.api};{self.tag};{self.abi}",
        }


class Emulators:
    def __init__(self, tools: SdkTools | None = None):
        self.tools = tools or discover()

    # ---- low-level helpers --------------------------------------------

    def _run(self, args: list[str], timeout: int = 60, input_text: str | None = None) -> dict:
        try:
            proc = subprocess.run(
                args, input=input_text, capture_output=True, text=True,
                timeout=timeout, env=tool_env(),
            )
            return {
                "ok": proc.returncode == 0,
                "out": proc.stdout.strip(),
                "err": proc.stderr.strip(),
                "code": proc.returncode,
            }
        except (subprocess.TimeoutExpired, FileNotFoundError) as e:
            return {"ok": False, "out": "", "err": str(e), "code": 124}

    def _emu(self, serial: str, args: list[str], timeout: int = 30) -> dict:
        """Run an emulator-console command: adb -s <serial> emu ..."""
        adb = str(self.tools.require("adb"))
        return self._run([adb, "-s", serial, "emu", *args], timeout=timeout)

    # ---- AVDs ----------------------------------------------------------

    def list_avds(self) -> list[Avd]:
        home = _avd_home()
        avds: list[Avd] = []
        if not home.exists():
            return avds
        for ini in sorted(home.glob("*.ini")):
            name = ini.stem
            data = self._read_ini(ini)
            avd_path = Path(data.get("path", str(home / f"{name}.avd")))
            cfg = avd_path / "config.ini"
            target = abi = device = ""
            if cfg.exists():
                c = self._read_ini(cfg)
                target = c.get("image.sysdir.1", "")
                abi = c.get("abi.type", "") or c.get("hw.cpu.arch", "")
                device = c.get("hw.device.name", "")
            avds.append(Avd(name=name, path=avd_path, target=target, abi=abi, device=device))
        return avds

    def _read_ini(self, path: Path) -> dict:
        # AVD .ini files are key=value without sections.
        parser = configparser.ConfigParser()
        text = "[root]\n" + path.read_text()
        try:
            parser.read_string(text)
            return dict(parser["root"])
        except configparser.Error:
            return {}

    def create_avd(self, name: str, image_id: str, device: str = "pixel_7") -> dict:
        avdmanager = self.tools.require("avdmanager")
        cmd = [
            str(avdmanager),
            "create",
            "avd",
            "-n",
            name,
            "-k",
            image_id,
            "-d",
            device,
            "--force",
        ]
        try:
            proc = subprocess.run(
                cmd, input="no\n", capture_output=True, text=True, timeout=120,
                env=tool_env(),
            )
        except (subprocess.TimeoutExpired, FileNotFoundError) as e:
            return {"ok": False, "error": str(e)}
        # avdmanager defaults hw.keyboard=no, which blocks host keyboard input.
        # Enable it so typing works out of the box.
        if proc.returncode == 0:
            cfg = Path.home() / ".android" / "avd" / f"{name}.avd" / "config.ini"
            try:
                if cfg.exists():
                    lines = cfg.read_text().splitlines()
                    out, seen = [], False
                    for ln in lines:
                        if ln.startswith("hw.keyboard="):
                            out.append("hw.keyboard=yes"); seen = True
                        else:
                            out.append(ln)
                    if not seen:
                        out.append("hw.keyboard=yes")
                    cfg.write_text("\n".join(out) + "\n")
            except OSError:
                pass
        return {
            "ok": proc.returncode == 0,
            "out": proc.stdout.strip(),
            "err": proc.stderr.strip(),
        }

    def launch(
        self,
        name: str,
        writable_system: bool = True,
        extra: list[str] | None = None,
        boot_mode: str = "cold",
        wipe: bool = False,
    ) -> dict:
        """Spawn the emulator detached. Returns the PID.

        boot_mode:
          cold  -> fresh boot, ignore saved state  (-no-snapshot-load)
          quick -> resume the saved quick-boot state (default_boot snapshot)
          none  -> never read or write any snapshot  (-no-snapshot)
        wipe: factory-reset userdata on this launch (-wipe-data)
        """
        emulator = self.tools.require("emulator")
        args = [str(emulator), "-avd", name]
        if writable_system:
            args.append("-writable-system")
        args.append("-no-boot-anim")
        if wipe:
            args.append("-wipe-data")
        if boot_mode == "resume":
            # Load the paused state saved by pause().
            args += ["-snapshot", "_paused"]
        else:
            # Any non-resume start discards a previous pause.
            self.clear_paused(name)
            if boot_mode == "cold":
                args.append("-no-snapshot-load")
            elif boot_mode == "none":
                args.append("-no-snapshot")
            # quick: no flag -> emulator resumes default_boot if present
        if extra:
            args += extra
        try:
            proc = subprocess.Popen(
                args,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except (OSError, FileNotFoundError) as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, "pid": proc.pid, "args": args}

    # ---- lifecycle: stop / power / status ------------------------------

    def stop(self, serial: str) -> dict:
        """Kill a running emulator via its console."""
        return self._emu(serial, ["kill"], timeout=20)

    # ---- pause / resume (save-state stop) ------------------------------

    _PAUSE_SNAP = "_paused"

    def _paused_dir(self, name: str) -> Path:
        return _avd_home() / f"{name}.avd" / "snapshots" / self._PAUSE_SNAP

    def has_paused(self, name: str) -> bool:
        """True if this AVD has a saved pause state on disk (works when stopped)."""
        return self._paused_dir(name).exists()

    def clear_paused(self, name: str) -> None:
        d = self._paused_dir(name)
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)

    def pause(self, serial: str) -> dict:
        """Save the live state, then stop — resumable later (like hibernate)."""
        r = self.snapshot_save(serial, self._PAUSE_SNAP)
        if not r.get("ok"):
            return {"ok": False, "error": "could not save state: " + (r.get("err") or r.get("out", ""))}
        k = self.stop(serial)
        return {"ok": k.get("ok", False), "out": "paused (state saved)"}

    def power_off(self, serial: str) -> dict:
        """Stop and discard any pause state — next start is clean.

        The emulator auto-saves its quick-boot snapshot on exit, so deleting
        _paused before kill is not enough (kill would re-create it). We kill,
        wait for the process to fully exit, then scrub _paused from disk.
        """
        name = self.avd_status(serial).get("name", "")
        k = self.stop(serial)
        adb = str(self.tools.require("adb"))
        for _ in range(40):  # up to ~20s for shutdown + auto-save to finish
            time.sleep(0.5)
            r = self._run([adb, "devices"], timeout=10)
            if serial not in r["out"]:
                break
        if name:
            # extra settle so the exit-time snapshot write is complete
            time.sleep(1.0)
            self.clear_paused(name)
        return {"ok": k.get("ok", False), "out": "powered off"}

    def power(self, serial: str, state: str) -> dict:
        """state: 'ac on'/'ac off'/'status' etc. (adb emu power ...)."""
        return self._emu(serial, ["power", *state.split()])

    def avd_status(self, serial: str) -> dict:
        name = self._emu(serial, ["avd", "name"])
        status = self._emu(serial, ["avd", "status"])
        nm = next((ln for ln in name["out"].splitlines() if ln and ln != "OK"), "")
        stt = next((ln for ln in status["out"].splitlines() if ln and ln != "OK"), "")
        return {"ok": name["ok"], "name": nm, "status": stt}

    # ---- snapshots (save state, like Genymotion) ----------------------

    def snapshot_list(self, serial: str) -> dict:
        r = self._emu(serial, ["avd", "snapshot", "list"])
        snaps: list[str] = []
        for line in r["out"].splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0] == "--":
                snaps.append(parts[1])
        return {"ok": r["ok"], "snapshots": snaps, "raw": r["out"], "err": r["err"]}

    def snapshot_save(self, serial: str, name: str) -> dict:
        return self._emu(serial, ["avd", "snapshot", "save", name], timeout=120)

    def snapshot_load(self, serial: str, name: str) -> dict:
        return self._emu(serial, ["avd", "snapshot", "load", name], timeout=120)

    def snapshot_delete(self, serial: str, name: str) -> dict:
        return self._emu(serial, ["avd", "snapshot", "delete", name], timeout=60)

    # ---- delete / clone ------------------------------------------------

    def delete_avd(self, name: str) -> dict:
        avdmanager = str(self.tools.require("avdmanager"))
        return self._run([avdmanager, "delete", "avd", "-n", name], timeout=60)

    def clone_avd(self, src: str, dst: str) -> dict:
        home = _avd_home()
        src_ini, src_dir = home / f"{src}.ini", home / f"{src}.avd"
        dst_ini, dst_dir = home / f"{dst}.ini", home / f"{dst}.avd"
        if not src_dir.exists() or not src_ini.exists():
            return {"ok": False, "error": f"source AVD '{src}' not found"}
        if dst_dir.exists() or dst_ini.exists():
            return {"ok": False, "error": f"'{dst}' already exists"}
        shutil.copytree(src_dir, dst_dir)
        # Drop ephemeral runtime state so the clone boots clean from the base image.
        for pattern in ("*.lock", "*.qcow2", "hardware-qemu.ini", "emulator-user.ini",
                        "tmpAdbCmds*", "snapshots"):
            for p in dst_dir.glob(pattern):
                shutil.rmtree(p) if p.is_dir() else p.unlink()
        # Rewrite the top-level .ini path, and the config ids.
        dst_ini.write_text(src_ini.read_text().replace(f"{src}.avd", f"{dst}.avd"))
        cfg = dst_dir / "config.ini"
        if cfg.exists():
            t = cfg.read_text()
            t = t.replace(f"AvdId={src}", f"AvdId={dst}")
            t = t.replace(f"avd.ini.displayname={src}", f"avd.ini.displayname={dst}")
            cfg.write_text(t)
        return {"ok": True, "name": dst}

    # ---- device templates & downloadable images -----------------------

    def list_device_defs(self) -> dict:
        """Hardware device profiles usable with -d (Pixel, Nexus, etc.)."""
        avdmanager = str(self.tools.require("avdmanager"))
        r = self._run([avdmanager, "list", "device", "-c"], timeout=60)
        defs = [
            ln.strip() for ln in r["out"].splitlines()
            if ln.strip() and not ln.startswith(("Loading", "[", "Parsing"))
        ]
        return {"ok": r["ok"], "devices": defs}

    def list_remote_images(self, arm64_only: bool = True) -> dict:
        """System images available to download via sdkmanager --list."""
        sdkmanager = str(self.tools.require("sdkmanager"))
        r = self._run([sdkmanager, "--list"], timeout=120)
        imgs = []
        for line in r["out"].splitlines():
            s = line.strip()
            if s.startswith("system-images;"):
                pkg = s.split("|")[0].strip()
                if arm64_only and "arm64-v8a" not in pkg:
                    continue
                imgs.append(pkg)
        return {"ok": r["ok"], "images": sorted(set(imgs))}

    # ---- system images -------------------------------------------------

    def list_system_images(self) -> list[SystemImage]:
        root = self.tools.root / "system-images"
        out: list[SystemImage] = []
        if not root.exists():
            return out
        for api_dir in sorted(root.iterdir()):
            if not api_dir.is_dir():
                continue
            for tag_dir in sorted(api_dir.iterdir()):
                if not tag_dir.is_dir():
                    continue
                for abi_dir in sorted(tag_dir.iterdir()):
                    if not abi_dir.is_dir():
                        continue
                    tag = tag_dir.name
                    rootable = "playstore" not in tag  # playstore = user build, locked
                    out.append(
                        SystemImage(
                            api=api_dir.name,
                            tag=tag,
                            abi=abi_dir.name,
                            path=abi_dir,
                            rootable=rootable,
                        )
                    )
        return out
