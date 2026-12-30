"""Install the real Google Play Store (Phonesky) onto a rooted system image.

The google_apis emulator images ship Play Services (GMS) but only a license-
checker stub for com.android.vending, not the real Play Store. This module
flashes the real Phonesky as a privileged app, the Genymotion/GApps way:
remount system rw, drop the stub, place Phonesky + its privapp-permissions
whitelist, then reboot so PackageManager scans it in.

Flexible across Android versions and architectures:
  * the target partition is detected at runtime (/product on Android 10+,
    /system on older images) -- not hard-coded;
  * the Phonesky asset is matched to the device's exact API level + ABI; a
    mismatched bundled asset is never silently reused;
  * a version-matched slice (Phonesky.apk + perms xml) is resolved in order --
    explicit zip > local slice > self-hosted slice (gapps_source_url, ANY
    version) > MindTheGapps auto-download (Android 11..17) -- and whatever is
    resolved is cached locally for next time; and
  * because a slice works for any Android version, pre-Android-11 images are
    supported by supplying their slice, without flashing the wrong package.
"""
from __future__ import annotations

import re
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from .adb import Adb
from .config import load_settings

ASSETS = Path(__file__).resolve().parent.parent / "assets" / "gapps"

# API level -> MindTheGapps major version. MindTheGapps covers Android 11+.
# (Android 10 = API 29 and below are not published by MindTheGapps.)
API_TO_MTG = {
    30: "11.0.0", 31: "12.0.0", 32: "12.1.0", 33: "13.0.0",
    34: "14.0.0", 35: "15.0.0", 36: "16.0.0", 37: "17.0.0",
}
MIN_SUPPORTED_API = 30  # MindTheGapps floor (Android 11)


class GApps:
    def __init__(self, adb: Adb | None = None):
        self.adb = adb or Adb()

    # ---- device facts --------------------------------------------------

    def _arch(self, serial: str) -> str:
        abi = self.adb.getprop(serial, "ro.product.cpu.abi") or "arm64-v8a"
        if "arm64" in abi:
            return "arm64"
        if "x86_64" in abi:
            return "x86_64"
        if "x86" in abi:
            return "x86"
        if "armeabi" in abi:
            return "arm"
        return abi

    def _api(self, serial: str) -> int:
        try:
            return int(self.adb.getprop(serial, "ro.build.version.sdk") or "0")
        except ValueError:
            return 0

    def _resolve_layout(self, serial: str) -> dict:
        """Pick a writable partition and the right priv-app / permissions dirs.

        Android 10+ uses /product; older releases keep system apps on /system.
        """
        def writable(path: str) -> bool:
            r = self.adb.shell(serial, f"test -d {path} && touch {path}/.rwtest 2>/dev/null && echo OK && rm -f {path}/.rwtest")
            return "OK" in r.out

        for base in ("/product", "/system_ext", "/system"):
            if writable(base):
                return {
                    "base": base,
                    "priv_app": f"{base}/priv-app/Phonesky",
                    "perm_dir": f"{base}/etc/permissions",
                }
        return {"base": "", "priv_app": "", "perm_dir": ""}

    # ---- status --------------------------------------------------------

    def status(self, serial: str) -> dict:
        vend = self.adb.shell(serial, "pm path com.android.vending").out.strip()
        first = next((ln for ln in vend.splitlines() if ln.startswith("package:")), "")
        vpath = first.replace("package:", "").strip()
        gms = self.adb.shell(serial, "pm path com.google.android.gms").out.strip()
        is_stub = bool(vpath) and "LicenseChecker" in vpath
        has_store = bool(vpath) and not is_stub
        ver = ""
        if has_store:
            r = self.adb.shell(
                serial, "dumpsys package com.android.vending | grep -m1 versionName"
            )
            ver = r.out.strip().split("=", 1)[-1] if "=" in r.out else ""
        api = self._api(serial)
        arch = self._arch(serial)
        # Installable if MindTheGapps covers it, OR we have a local/self-hosted
        # slice for this exact version (Route B -- works below Android 11 too).
        has_slice = self._bundled_asset(api, arch) is not None
        has_source = bool(self._source_url())
        return {
            "play_store": has_store,
            "play_store_path": vpath,
            "play_store_version": ver,
            "play_services": bool(gms),
            "is_stub": is_stub,
            "api": api,
            "arch": arch,
            "supported": api >= MIN_SUPPORTED_API or has_slice or has_source,
        }

    # ---- asset / package resolution -----------------------------------

    def _bundled_asset(self, api: int, arch: str) -> Path | None:
        """Exact match only -- never reuse a different version's Phonesky."""
        exact = ASSETS / f"android-{api}-{arch}"
        if (exact / "Phonesky.apk").exists():
            return exact
        return None

    def _source_url(self) -> str:
        """Base URL of a self-hosted slice store, or '' when disabled."""
        try:
            return (load_settings().get("gapps_source_url") or "").rstrip("/")
        except Exception:
            return ""

    def _download_slice(self, api: int, arch: str, log) -> tuple[Path, Path] | None:
        """Fetch a version-matched Play Store slice from the self-hosted source.

        Expects <base>/android-<api>-<arch>/Phonesky.apk and the matching
        privapp-permissions-com.android.vending.xml. Works for ANY Android
        version (this is what makes Route B cover pre-Android-11 images).
        """
        base = self._source_url()
        if not base:
            return None
        folder = f"android-{api}-{arch}"
        apk_url = f"{base}/{folder}/Phonesky.apk"
        xml_url = f"{base}/{folder}/privapp-permissions-com.android.vending.xml"
        out = Path(tempfile.mkdtemp(prefix="droidlab_slice_"))
        apk_dst = out / "Phonesky.apk"
        xml_dst = out / "privapp-permissions-com.android.vending.xml"
        log(f"Fetching Play Store slice for {folder} from self-hosted source…")
        try:
            self._fetch(apk_url, apk_dst)
        except OSError as e:
            log(f"slice not available at source ({folder}): {e}")
            return None
        try:
            self._fetch(xml_url, xml_dst)
        except OSError:
            # Permissions xml optional: fall back to a minimal whitelist.
            xml_dst.write_text(
                '<?xml version="1.0" encoding="utf-8"?>\n<permissions>\n'
                '<privapp-permissions package="com.android.vending"/>\n</permissions>\n'
            )
            log("source had no perms xml; using minimal whitelist.")
        return apk_dst, xml_dst

    @staticmethod
    def _fetch(url: str, dst: Path) -> None:
        req = urllib.request.Request(url, headers={"User-Agent": "droidlab"})
        with urllib.request.urlopen(req, timeout=120) as resp, open(dst, "wb") as f:
            while True:
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                f.write(chunk)

    def _download_mtg(self, api: int, arch: str, log) -> str | None:
        """Resolve and download the matching MindTheGapps zip from GitHub."""
        major = API_TO_MTG.get(api)
        if not major:
            return None
        repo = f"MindTheGapps/{major}-{arch}"
        latest = f"https://github.com/{repo}/releases/latest"
        log(f"Resolving MindTheGapps {major} ({arch})…")
        try:
            req = urllib.request.Request(latest, headers={"User-Agent": "droidlab"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                final = resp.geturl()
                html = resp.read().decode(errors="replace")
        except OSError as e:
            log(f"download lookup failed: {e}")
            return None
        # Find the .zip asset link. GitHub lazy-loads release assets, so the
        # download href is usually absent from the release page itself and must
        # be read from the /releases/expanded_assets/<tag> fragment.
        pat = r'href="(/[^"]+/releases/download/[^"]+\.zip)"'
        m = re.search(pat, html)
        tag = final.rstrip("/").split("/")[-1]
        if not m:
            exp = f"https://github.com/{repo}/releases/expanded_assets/{tag}"
            try:
                req2 = urllib.request.Request(exp, headers={"User-Agent": "droidlab"})
                with urllib.request.urlopen(req2, timeout=30) as resp2:
                    m = re.search(pat, resp2.read().decode(errors="replace"))
            except OSError as e:
                log(f"asset lookup failed: {e}")
                return None
        if not m:
            log(f"could not find asset link for tag {tag}")
            return None
        url = "https://github.com" + m.group(1)
        dst = Path(tempfile.mkdtemp(prefix="droidlab_mtg_")) / url.split("/")[-1]
        log(f"Downloading {url.split('/')[-1]} (~0.5 GB)…")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "droidlab"})
            with urllib.request.urlopen(req, timeout=120) as resp, open(dst, "wb") as f:
                while True:
                    chunk = resp.read(1024 * 256)
                    if not chunk:
                        break
                    f.write(chunk)
        except OSError as e:
            log(f"download failed: {e}")
            return None
        return str(dst)

    def _stage_from_zip(self, zip_path: str) -> tuple[Path, Path]:
        """Extract Phonesky + minimal vending perms from a MindTheGapps zip."""
        out = Path(tempfile.mkdtemp(prefix="droidlab_gapps_"))
        with zipfile.ZipFile(zip_path) as z:
            names = z.namelist()
            apk = next((n for n in names if n.endswith("priv-app/Phonesky/Phonesky.apk")), None)
            xml = next((n for n in names if n.endswith("privapp-permissions-google-product.xml")), None)
            if not apk:
                raise FileNotFoundError("Phonesky.apk not found in zip")
            apk_dst = out / "Phonesky.apk"
            apk_dst.write_bytes(z.read(apk))
            xml_dst = out / "privapp-permissions-com.android.vending.xml"
            block = ""
            if xml:
                src = z.read(xml).decode(errors="replace")
                m = re.search(
                    r'(<privapp-permissions package="com\.android\.vending">.*?</privapp-permissions>)',
                    src, re.S,
                )
                block = m.group(1) if m else ""
            if not block:
                block = '<privapp-permissions package="com.android.vending"/>'
            xml_dst.write_text(
                '<?xml version="1.0" encoding="utf-8"?>\n<permissions>\n'
                + block + "\n</permissions>\n"
            )
        return apk_dst, xml_dst

    def _save_asset(self, api: int, arch: str, apk: Path, xml: Path) -> None:
        """Cache the extracted slice so future installs of this version are offline."""
        try:
            d = ASSETS / f"android-{api}-{arch}"
            d.mkdir(parents=True, exist_ok=True)
            (d / "Phonesky.apk").write_bytes(apk.read_bytes())
            (d / "privapp-permissions-com.android.vending.xml").write_text(xml.read_text())
        except OSError:
            pass

    # ---- install -------------------------------------------------------

    def install_play_store(self, serial: str, zip_path: str | None = None,
                           allow_download: bool = True, log=None) -> dict:
        def _log(msg):
            if log:
                log(msg)

        api = self._api(serial)
        arch = self._arch(serial)

        # 1. Resolve Phonesky + xml, version-matched. Route B order:
        #    explicit zip > local slice > self-hosted slice (any version) >
        #    MindTheGapps auto-download (Android 11+ only).
        #    Whatever we resolve is cached as a local slice for next time.
        apk = xml = None
        if zip_path:
            _log(f"Extracting Phonesky from {Path(zip_path).name}…")
            try:
                apk, xml = self._stage_from_zip(zip_path)
                self._save_asset(api, arch, apk, xml)
            except (OSError, zipfile.BadZipFile, FileNotFoundError) as e:
                return {"ok": False, "detail": f"zip error: {e}"}
        else:
            asset = self._bundled_asset(api, arch)
            if asset:
                apk = asset / "Phonesky.apk"
                xml = asset / "privapp-permissions-com.android.vending.xml"
                _log(f"Using local Play Store slice (android-{api}-{arch}).")
            else:
                staged = self._download_slice(api, arch, _log) if allow_download else None
                if staged:
                    apk, xml = staged
                    self._save_asset(api, arch, apk, xml)
                elif api >= MIN_SUPPORTED_API and allow_download:
                    z = self._download_mtg(api, arch, _log)
                    if not z:
                        return {"ok": False, "detail": (
                            f"no slice for android-{api}-{arch} and MindTheGapps download failed; "
                            "supply a slice or a MindTheGapps zip manually"
                        )}
                    try:
                        apk, xml = self._stage_from_zip(z)
                        self._save_asset(api, arch, apk, xml)
                    except (OSError, zipfile.BadZipFile, FileNotFoundError) as e:
                        return {"ok": False, "detail": f"zip error: {e}"}
                else:
                    return {"ok": False, "detail": (
                        f"No Play Store slice for android-{api}-{arch}. Add "
                        f"assets/gapps/android-{api}-{arch}/Phonesky.apk (+ perms xml), "
                        "set gapps_source_url to a store that has it, or pass a "
                        "NikGapps/BiTGApps/MindTheGapps zip."
                    )}

        # 2. Root + writable system; detect the right partition for THIS image.
        _log("Enabling adb root + remounting system rw…")
        self.adb.root(serial)
        time.sleep(2)
        self.adb.remount(serial)
        layout = self._resolve_layout(serial)
        if not layout["base"]:
            return {"ok": False, "detail": "no writable system partition (launch with -writable-system)"}
        _log(f"Target partition: {layout['base']}")
        priv_app = layout["priv_app"]
        phonesky_apk = f"{priv_app}/Phonesky.apk"
        vending_xml = f"{layout['perm_dir']}/privapp-permissions-com.android.vending.xml"

        # 3. Remove any license-checker stub squatting com.android.vending.
        cur = self.adb.shell(serial, "pm path com.android.vending").out
        for ln in cur.splitlines():
            p = ln.replace("package:", "").strip()
            if "LicenseChecker" in p:
                self.adb.shell(serial, f"rm -rf {str(Path(p).parent)}")
        for d in (f"{layout['base']}/app/LicenseChecker", f"{layout['base']}/app/Phonesky"):
            self.adb.shell(serial, f"rm -rf {d}")
        _log("Removed Play Store stub (if any).")

        # 4. Place Phonesky + permissions.
        _log("Pushing Play Store (Phonesky)…")
        self.adb.shell(serial, f"mkdir -p {priv_app} {layout['perm_dir']}")
        p1 = self.adb.push(serial, str(apk), phonesky_apk)
        if not p1.ok:
            return {"ok": False, "detail": f"push Phonesky failed: {p1.text}"}
        p2 = self.adb.push(serial, str(xml), vending_xml)
        if not p2.ok:
            return {"ok": False, "detail": f"push permissions failed: {p2.text}"}
        self.adb.shell(
            serial,
            f"chmod 0755 {priv_app}; chmod 0644 {phonesky_apk} {vending_xml}; "
            f"chown -R 0:0 {priv_app} {vending_xml}",
        )
        _log("Set ownership and permissions.")

        # 5. Reboot so PackageManager scans the new system app.
        _log("Rebooting so Android registers the Play Store…")
        self.adb.dev(serial, ["reboot"], timeout=30)
        self.adb.wait_for_device(serial, timeout=120)
        deadline = time.time() + 150
        while time.time() < deadline:
            if self.adb.getprop(serial, "sys.boot_completed") == "1":
                break
            time.sleep(2)
        time.sleep(3)

        # 6. Verify.
        st = self.status(serial)
        if st["play_store"]:
            _log(f"Play Store installed: v{st['play_store_version']}.")
            return {"ok": True, "detail": f"Play Store {st['play_store_version']} installed", "status": st}
        return {"ok": False, "detail": "install did not register; check logcat", "status": st}
