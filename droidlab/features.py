"""Device feature injection -- the Genymotion sidebar widgets.

Most of these use the standard emulator console / adb paths, which is exactly
what Genymotion's Auxiliary daemon wraps. No proprietary channel required.
"""
from __future__ import annotations

from .adb import Adb


class Features:
    def __init__(self, adb: Adb | None = None):
        self.adb = adb or Adb()

    # ---- GPS -----------------------------------------------------------

    def set_gps(self, serial: str, lon: float, lat: float, alt: float = 0.0) -> dict:
        # emu geo fix takes <longitude> <latitude> [altitude]
        r = self.adb.dev(serial, ["emu", "geo", "fix", str(lon), str(lat), str(alt)])
        return {"ok": r.ok, "detail": r.text}

    # ---- Battery -------------------------------------------------------

    def set_battery(self, serial: str, level: int, charging: bool) -> dict:
        logs = []
        logs.append(self.adb.shell(serial, f"dumpsys battery set level {int(level)}").text)
        logs.append(self.adb.shell(serial, f"dumpsys battery set ac {1 if charging else 0}").text)
        logs.append(self.adb.shell(serial, f"dumpsys battery set status {2 if charging else 3}").text)
        return {"ok": True, "detail": "; ".join(x for x in logs if x)}

    def reset_battery(self, serial: str) -> dict:
        r = self.adb.shell(serial, "dumpsys battery reset")
        return {"ok": r.ok, "detail": r.text}

    # ---- Telephony -----------------------------------------------------

    def send_sms(self, serial: str, number: str, message: str) -> dict:
        r = self.adb.dev(serial, ["emu", "sms", "send", number, message])
        return {"ok": r.ok, "detail": r.text}

    def call(self, serial: str, number: str) -> dict:
        r = self.adb.dev(serial, ["emu", "gsm", "call", number])
        return {"ok": r.ok, "detail": r.text}

    def accept_call(self, serial: str, number: str) -> dict:
        r = self.adb.dev(serial, ["emu", "gsm", "accept", number])
        return {"ok": r.ok, "detail": r.text}

    # ---- Network -------------------------------------------------------

    def set_network(self, serial: str, profile: str) -> dict:
        # profiles: gsm, hscsd, gprs, edge, umts, hsdpa, lte, full, none
        r = self.adb.dev(serial, ["emu", "network", "speed", profile])
        return {"ok": r.ok, "detail": r.text}

    # ---- Rotation / display -------------------------------------------

    def rotate(self, serial: str, rotation: int) -> dict:
        # 0,1,2,3 -> 0/90/180/270
        self.adb.shell(serial, "settings put system accelerometer_rotation 0")
        r = self.adb.shell(serial, f"settings put system user_rotation {rotation % 4}")
        return {"ok": r.ok, "detail": r.text}

    # ---- Capture -------------------------------------------------------

    def screenshot(self, serial: str, out_path: str) -> dict:
        r = self.adb.dev(serial, ["exec-out", "screencap", "-p"], timeout=30)
        if not r.ok:
            return {"ok": False, "detail": r.err}
        try:
            # exec-out returns binary on stdout; capture via raw bytes instead.
            import subprocess

            proc = subprocess.run(
                [str(self.adb.tools.require("adb")), "-s", serial, "exec-out", "screencap", "-p"],
                capture_output=True,
                timeout=30,
            )
            with open(out_path, "wb") as f:
                f.write(proc.stdout)
            return {"ok": True, "detail": out_path}
        except (OSError, subprocess.SubprocessError) as e:
            return {"ok": False, "detail": str(e)}

    # ---- Clipboard (two-way via the emulator's host clipboard bridge) ---
    #
    # Android blocks reading the clipboard from a background/adb context, and
    # modern emulator images no longer expose `cmd clipboard set-text`. The
    # emulator instead shares the HOST clipboard with the guest bidirectionally
    # (the same bridge used by Cmd+C / Cmd+V in the emulator window). So we
    # read/write the macOS clipboard with pbpaste/pbcopy and let the emulator
    # sync it to/from the device.

    def set_clipboard(self, serial: str, text: str) -> dict:
        """Host -> device: write the host clipboard; the emulator syncs it in."""
        import subprocess
        try:
            subprocess.run(["pbcopy"], input=text, text=True, timeout=10, check=True)
            return {"ok": True, "detail": "sent to device via emulator clipboard bridge"}
        except FileNotFoundError:
            return {"ok": False, "detail": "pbcopy not found (host clipboard unavailable)"}
        except (subprocess.SubprocessError, OSError) as e:
            return {"ok": False, "detail": str(e)}

    def get_clipboard(self, serial: str | None = None) -> dict:
        """Device -> host: read the host clipboard, which the emulator keeps in
        sync with whatever was last copied on the device."""
        import subprocess
        try:
            r = subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=10)
            return {"ok": r.returncode == 0, "text": r.stdout,
                    "detail": "read from device via emulator clipboard bridge"}
        except FileNotFoundError:
            return {"ok": False, "text": "", "detail": "pbpaste not found (host clipboard unavailable)"}
        except (subprocess.SubprocessError, OSError) as e:
            return {"ok": False, "text": "", "detail": str(e)}

    # ---- APK install ---------------------------------------------------

    def install_apk(self, serial: str, apk_path: str) -> dict:
        """Install an APK. -r replaces an existing install, -t allows test APKs,
        -d allows version downgrade."""
        r = self.adb.dev(serial, ["install", "-r", "-t", "-d", apk_path], timeout=300)
        detail = r.text
        ok = r.ok and "Success" in (r.out + r.err)
        return {"ok": ok, "detail": detail or ("Success" if ok else "install failed")}

    # ---- Identifiers (Android ID) -------------------------------------

    def set_android_id(self, serial: str, value: str) -> dict:
        r = self.adb.shell(serial, f"settings put secure android_id {value}")
        return {"ok": r.ok, "detail": r.text}

    # ---- HTTP proxy (Burp / intercepting proxy) -----------------------
    #
    # Mirrors the manual pentest setup:
    #   adb reverse tcp:<device_port> tcp:<host_port>   (device localhost -> host)
    #   settings put global http_proxy localhost:<device_port>
    # The reverse tunnel means the proxy need not bind a routable interface:
    # the device reaches it on its own localhost. Off clears both.

    def set_proxy(self, serial: str, device_port: int = 3333,
                  host_port: int = 8080) -> dict:
        dp, hp = int(device_port), int(host_port)
        rev = self.adb.dev(serial, ["reverse", f"tcp:{dp}", f"tcp:{hp}"])
        if not rev.ok:
            return {"ok": False, "detail": f"adb reverse failed: {rev.text}"}
        st = self.adb.shell(serial, f"settings put global http_proxy localhost:{dp}")
        if not st.ok:
            # roll back the tunnel so we don't leave a half-configured state
            self.adb.dev(serial, ["reverse", "--remove", f"tcp:{dp}"])
            return {"ok": False, "detail": f"set http_proxy failed: {st.text}"}
        return {"ok": True, "detail": f"proxy ON: device localhost:{dp} -> host :{hp}",
                **self.proxy_status(serial)}

    def clear_proxy(self, serial: str, device_port: int = 3333) -> dict:
        dp = int(device_port)
        self.adb.shell(serial, "settings put global http_proxy :0")
        self.adb.dev(serial, ["reverse", "--remove", f"tcp:{dp}"])
        return {"ok": True, "detail": "proxy OFF", **self.proxy_status(serial)}

    def proxy_status(self, serial: str) -> dict:
        cur = self.adb.shell(serial, "settings get global http_proxy").out.strip()
        on = bool(cur) and cur not in (":0", "null", "")
        rev = self.adb.dev(serial, ["reverse", "--list"]).out.strip()
        return {"on": on, "http_proxy": cur, "reverses": rev}

    # ---- System CA (Burp certificate) — PERMANENT + version-aware -----
    #
    # Goal: a CA that survives reboot with no re-apply, controllable from
    # DroidLab, working on both old and new Android. How Conscrypt/NSC pick a
    # trust store (decompiled from TrustedCertificateStore.shouldUseApex and
    # android.security.net.config.SystemCertificateSource.getDirectory):
    #
    #   if System.getProperty("system.certs.enabled") == "true":  use /system
    #   elif API >= 34 and /apex/.../cacerts exists & non-empty:   use APEX
    #   else:                                                       use /system
    #
    # /system is a persistent overlay on a -writable-system emulator (DroidLab
    # always launches that way), so a cert there and the zygote property both
    # survive reboot. Strategy, by API:
    #
    #   API < 34 : cert in /system/etc/security/cacerts/<hash>.0  (native).
    #   API >= 34: same cert in /system  PLUS  -Dsystem.certs.enabled=true on
    #              the zygote launch line in /system/etc/init/hw/init.zygote*.rc
    #              (persistent) so every forked app reads /system. For the
    #              *current* boot (zygote already up without the flag) we also
    #              bind-mount the cert into the live Conscrypt APEX + inject it
    #              into the zygote/system_server mount namespaces, so it works
    #              immediately without a reboot. After any reboot the rc flag
    #              takes over — no watcher, no re-apply.
    #
    # Chrome is NOT covered here: Chrome 124+ uses its own Chrome Root Store and
    # ignores the system trust store. Use the Chrome-intercept flag for that.

    CONSCRYPT = "/apex/com.android.conscrypt/cacerts"
    SYSTEM_CACERTS = "/system/etc/security/cacerts"
    CA_MARKER = "/data/local/tmp/dl-ca-hash"
    CA_DIR = "/data/local/tmp/dl-cacerts"
    ZYGOTE_PROP = "system.certs.enabled=true"
    CACERTS_CTX = "u:object_r:system_security_cacerts_file:s0"

    def _prep_ca(self, cert_path: str) -> tuple[str, str]:
        """Convert a DER/PEM cert to PEM and compute its Android hash filename."""
        import subprocess
        import tempfile
        from pathlib import Path
        raw = Path(cert_path).read_bytes()
        inform = "PEM" if raw.lstrip().startswith(b"-----BEGIN") else "DER"
        pem = subprocess.run(["openssl", "x509", "-inform", inform, "-in", cert_path],
                             capture_output=True, timeout=20)
        if pem.returncode != 0:
            raise ValueError(pem.stderr.decode(errors="replace").strip() or "not a valid certificate")
        h = subprocess.run(["openssl", "x509", "-inform", "PEM", "-subject_hash_old", "-noout"],
                           input=pem.stdout, capture_output=True, timeout=20)
        hsh = h.stdout.decode().strip()
        if not hsh:
            raise ValueError("could not compute subject hash")
        out = Path(tempfile.mkdtemp(prefix="droidlab_ca_")) / f"{hsh}.0"
        out.write_bytes(pem.stdout)
        return hsh, str(out)

    def _api(self, serial: str) -> int:
        try:
            return int(self.adb.shell(serial, "getprop ro.build.version.sdk").out.strip() or 0)
        except ValueError:
            return 0

    def _zygote_flag_state(self, serial: str) -> bool:
        """True if the persistent zygote launch property is set in init rc."""
        r = self.adb.shell(
            serial,
            "grep -lq 'system.certs.enabled' /system/etc/init/hw/init.zygote*.rc "
            "&& echo yes || echo no",
        )
        return "yes" in r.out

    def _set_zygote_flag(self, serial: str, enable: bool) -> None:
        """Add/remove -Dsystem.certs.enabled=true on every zygote rc launch line.

        Persistent (lives on the /system overlay). Activates on next boot; the
        caller handles the current boot via the live APEX bind-mount.
        """
        self.adb.remount(serial)
        if enable:
            # Idempotent: only patch files that don't already carry the flag.
            script = (
                "for RC in /system/etc/init/hw/init.zygote*.rc; do\n"
                "  grep -q 'system.certs.enabled' \"$RC\" && continue\n"
                "  grep -q '/system/bin/app_process' \"$RC\" || continue\n"
                '  [ -f \"$RC.dlbak\" ] || cp \"$RC\" \"$RC.dlbak\"\n'
                "  sed -i -E 's#(/system/bin/app_process[0-9]*) "
                f"#\\1 -D{self.ZYGOTE_PROP} #' \"$RC\"\n"
                "done\n"
                "echo DONE\n"
            )
        else:
            # Restore from backup when present, else strip the flag in place.
            script = (
                "for RC in /system/etc/init/hw/init.zygote*.rc; do\n"
                '  if [ -f \"$RC.dlbak\" ]; then cp \"$RC.dlbak\" \"$RC\"; rm -f \"$RC.dlbak\";\n'
                "  else sed -i -E 's# -D"
                f"{self.ZYGOTE_PROP.replace('.', '[.]')}##' \"$RC\"; fi\n"
                "done\n"
                "echo DONE\n"
            )
        self.adb.shell(serial, script, timeout=60)

    def _apex_live(self, serial: str, hsh: str, dst_tmp: str, enable: bool) -> None:
        """Make the cert trusted for the CURRENT boot on API>=34 by bind-mounting
        the live Conscrypt APEX store and injecting into running namespaces."""
        if enable:
            script = (
                "set -e\n"
                f"D={self.CA_DIR}\n"
                "rm -rf $D; mkdir -m 700 $D\n"
                f"cp {self.CONSCRYPT}/* $D/ 2>/dev/null || true\n"
                f"cp {dst_tmp} $D/{hsh}.0\n"
                "chown 0:0 $D $D/*; chmod 755 $D; chmod 644 $D/*\n"
                # dir AND files need the real cacerts label or apps get a
                # Conscrypt NPE (denied listFiles) and crash on fork.
                f"chcon {self.CACERTS_CTX} $D $D/* 2>/dev/null || true\n"
                f"mount -o bind $D {self.CONSCRYPT}\n"
                "for pn in zygote64 zygote system_server; do\n"
                "  pid=$(pidof $pn 2>/dev/null) || true\n"
                f'  [ -n "$pid" ] && nsenter --mount=/proc/$pid/ns/mnt -- mount -o bind $D {self.CONSCRYPT} 2>/dev/null || true\n'
                "done\n"
                "echo DONE\n"
            )
        else:
            script = (
                f"for i in 1 2 3; do umount {self.CONSCRYPT} 2>/dev/null || true; done\n"
                "for pn in zygote64 zygote system_server; do\n"
                "  pid=$(pidof $pn 2>/dev/null) || true\n"
                f'  [ -n "$pid" ] && nsenter --mount=/proc/$pid/ns/mnt -- umount {self.CONSCRYPT} 2>/dev/null || true\n'
                "done\n"
                f"rm -rf {self.CA_DIR}\n"
                "echo DONE\n"
            )
        self.adb.shell(serial, script, timeout=90)

    def install_ca(self, serial: str, cert_path: str, log=None) -> dict:
        import time
        def _log(m):
            if log:
                log(m)
        try:
            hsh, pem = self._prep_ca(cert_path)
        except (ValueError, OSError) as e:
            return {"ok": False, "detail": f"cert error: {e}"}
        _log(f"Prepared CA {hsh}.0 (subject_hash_old).")
        api = self._api(serial)
        self.adb.root(serial)
        time.sleep(2)
        dst_tmp = f"/data/local/tmp/{hsh}.0"
        p = self.adb.push(serial, pem, dst_tmp)
        if not p.ok:
            return {"ok": False, "detail": f"push failed: {p.text}"}

        # 1) Persistent cert in the /system store (survives reboot).
        _log("Writing CA into the persistent /system store…")
        self.adb.remount(serial)
        sysr = self.adb.shell(serial, (
            "set -e\n"
            f"cp {dst_tmp} {self.SYSTEM_CACERTS}/{hsh}.0\n"
            f"chown 0:0 {self.SYSTEM_CACERTS}/{hsh}.0\n"
            f"chmod 644 {self.SYSTEM_CACERTS}/{hsh}.0\n"
            f"chcon {self.CACERTS_CTX} {self.SYSTEM_CACERTS}/{hsh}.0 2>/dev/null || true\n"
            "echo DONE\n"
        ), timeout=60)
        if "DONE" not in sysr.out:
            return {"ok": False, "detail": sysr.text or "system store write failed"}
        self.adb.shell(serial, f"echo {hsh} > {self.CA_MARKER}")

        if api >= 34:
            # 2) Persistent zygote property so apps read /system after reboot.
            _log("Enabling persistent system.certs.enabled (zygote launch flag)…")
            self._set_zygote_flag(serial, True)
            # 3) Make it live for THIS boot without a reboot.
            _log("Applying to the running system (live APEX bind-mount)…")
            self._apex_live(serial, hsh, dst_tmp, True)
            detail = (
                f"Burp CA {hsh}.0 installed permanently. Trusted now (live) and after "
                "every reboot (via /system + zygote flag) — no re-apply needed. "
                "Restart the target app so it picks up the new trust. "
                "Note: Chrome uses its own root store; use Chrome intercept for it."
            )
        else:
            detail = (
                f"Burp CA {hsh}.0 installed permanently into /system (Android <14 reads "
                "it natively, survives reboot). Restart the target app to pick it up."
            )
        return {"ok": True, "detail": detail, **self.ca_status(serial)}

    def remove_ca(self, serial: str) -> dict:
        import time
        hsh = self.adb.shell(serial, f"cat {self.CA_MARKER} 2>/dev/null").out.strip()
        self.adb.root(serial)
        time.sleep(1)
        self.adb.remount(serial)
        # Live APEX unmount (current boot).
        self._apex_live(serial, hsh or "x", "", False)
        # Persistent zygote flag off (takes effect next reboot).
        self._set_zygote_flag(serial, False)
        # Persistent /system cert removal.
        script = (
            f'[ -n "{hsh}" ] && rm -f {self.SYSTEM_CACERTS}/{hsh}.0 2>/dev/null || true\n'
            f"rm -f {self.CA_MARKER}\n"
            "echo DONE\n"
        )
        r = self.adb.shell(serial, script, timeout=60)
        ok = "DONE" in r.out
        return {
            "ok": ok,
            "detail": ("Burp CA removed (live + persistent). A reboot fully clears the "
                       "zygote flag." if ok else (r.text or "remove failed")),
            **self.ca_status(serial),
        }

    def ca_status(self, serial: str) -> dict:
        hsh = self.adb.shell(serial, f"cat {self.CA_MARKER} 2>/dev/null").out.strip()
        # Live APEX bind mount shows as a dedicated mountpoint line.
        mnt = self.adb.shell(serial, f"grep -c ' {self.CONSCRYPT} ' /proc/mounts").out.strip()
        mounted = mnt not in ("", "0")
        sysf = False
        if hsh:
            sysf = "yes" in self.adb.shell(
                serial, f"[ -f {self.SYSTEM_CACERTS}/{hsh}.0 ] && echo yes").out
        flag = self._zygote_flag_state(serial)
        api = self._api(serial)
        # Permanent = cert in /system, and (pre-34 native, or 34+ zygote flag set).
        permanent = sysf and (api < 34 or flag)
        on = mounted or sysf
        return {
            "ca_on": on,
            "ca_hash": hsh if on else "",
            "ca_permanent": permanent,
            "ca_zygote_flag": flag,
        }
