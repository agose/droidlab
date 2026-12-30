"""Local web server + JSON API for the DroidLab UI.

Uses only the Python standard library (http.server) so there are no pip
dependencies. Binds to 127.0.0.1 by default.
"""
from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import __version__
from .adb import Adb
from .avdconfig import RuntimeDisplay, get_profile, set_values
from .config import WEB_DIR, load_settings
from .emulator import Emulators
from .features import Features
from .gapps import GApps
from .jobs import job_status, list_jobs, start_fn_job, start_job
from .rootctl import RootControl
from .sdk import discover, find_java_home, tool_env
from . import store
from .subuild import build_su, list_su_binaries

_CTYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


class _Handler(BaseHTTPRequestHandler):
    server_version = f"DroidLab/{__version__}"

    # Silence default logging noise.
    def log_message(self, *args):  # noqa: D401
        pass

    # ---- plumbing ------------------------------------------------------

    def _json(self, obj, code: int = 200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body_json(self) -> dict:
        length = int(self.headers.get("Content-Length", 0) or 0)
        if length == 0:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode() or "{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}

    def _handle_apk_install(self):
        import tempfile
        from .features import Features
        serial = self.headers.get("X-Serial", "")
        fname = self.headers.get("X-Filename", "upload.apk")
        length = int(self.headers.get("Content-Length", 0) or 0)
        if not serial:
            return self._json({"ok": False, "detail": "no device selected"}, code=400)
        if length <= 0:
            return self._json({"ok": False, "detail": "empty upload"}, code=400)
        if length > 1024 * 1024 * 1024:  # 1 GiB guard
            return self._json({"ok": False, "detail": "file too large (>1 GiB)"}, code=413)
        safe = "".join(c for c in fname if c.isalnum() or c in "._-") or "upload.apk"
        if not safe.lower().endswith((".apk", ".apks", ".xapk")):
            safe += ".apk"
        tmp = None
        try:
            fd, tmp = tempfile.mkstemp(suffix="_" + safe, prefix="droidlab_apk_")
            remaining = length
            with os.fdopen(fd, "wb") as f:
                while remaining > 0:
                    chunk = self.rfile.read(min(1024 * 256, remaining))
                    if not chunk:
                        break
                    f.write(chunk)
                    remaining -= len(chunk)
            res = Features().install_apk(serial, tmp)
            res["filename"] = fname
            return self._json(res)
        except OSError as e:
            return self._json({"ok": False, "detail": str(e)}, code=500)
        finally:
            if tmp and os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    def _handle_ca_install(self):
        import tempfile
        from .features import Features
        serial = self.headers.get("X-Serial", "")
        fname = self.headers.get("X-Filename", "cacert.der")
        length = int(self.headers.get("Content-Length", 0) or 0)
        if not serial:
            return self._json({"ok": False, "detail": "no device selected"}, code=400)
        if length <= 0:
            return self._json({"ok": False, "detail": "empty upload"}, code=400)
        if length > 4 * 1024 * 1024:  # a cert is tiny; 4 MiB guard
            return self._json({"ok": False, "detail": "file too large for a cert"}, code=413)
        safe = "".join(c for c in fname if c.isalnum() or c in "._-") or "cacert.der"
        tmp = None
        try:
            fd, tmp = tempfile.mkstemp(suffix="_" + safe, prefix="droidlab_cacert_")
            remaining = length
            with os.fdopen(fd, "wb") as f:
                while remaining > 0:
                    chunk = self.rfile.read(min(1024 * 64, remaining))
                    if not chunk:
                        break
                    f.write(chunk)
                    remaining -= len(chunk)
            res = Features().install_ca(serial, tmp)
            res["filename"] = fname
            return self._json(res)
        except OSError as e:
            return self._json({"ok": False, "detail": str(e)}, code=500)
        finally:
            if tmp and os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    def _serve_static(self, path: str):
        if path == "/" or path == "":
            path = "/index.html"
        target = (WEB_DIR / path.lstrip("/")).resolve()
        # Prevent path traversal outside WEB_DIR.
        if not str(target).startswith(str(WEB_DIR.resolve())) or not target.exists():
            self.send_error(404, "Not found")
            return
        ctype = _CTYPES.get(target.suffix, "application/octet-stream")
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # ---- routing -------------------------------------------------------

    def do_GET(self):
        route = urlparse(self.path).path
        if not route.startswith("/api/"):
            return self._serve_static(route)

        try:
            if route == "/api/env":
                sdk = discover()
                return self._json(
                    {
                        "version": __version__,
                        "sdk": sdk.as_dict(),
                        "java_home": find_java_home(),
                        "su_binaries": list_su_binaries(load_settings()["su_bin_dir"]),
                    }
                )
            if route == "/api/devices":
                em = Emulators()
                devs = []
                for d in Adb().devices():
                    row = dict(d.__dict__)
                    if d.is_emulator and d.state == "device":
                        try:
                            row["avd_name"] = em.avd_status(d.serial).get("name", "")
                        except Exception:  # noqa: BLE001
                            row["avd_name"] = ""
                    else:
                        row["avd_name"] = ""
                    devs.append(row)
                return self._json({"devices": devs})
            if route == "/api/avds":
                em = Emulators()
                avds = []
                for a in em.list_avds():
                    row = a.as_dict()
                    row["paused"] = em.has_paused(a.name)
                    row["meta"] = store.ensure_device(a.name)
                    avds.append(row)
                return self._json({"avds": avds})
            if route == "/api/images":
                return self._json(
                    {"images": [i.as_dict() for i in Emulators().list_system_images()]}
                )
            if route == "/api/config":
                avd = parse_qs(urlparse(self.path).query).get("avd", [""])[0]
                return self._json({"avd": avd, "profile": get_profile(avd)})
            if route == "/api/snapshots":
                serial = parse_qs(urlparse(self.path).query).get("serial", [""])[0]
                return self._json(Emulators().snapshot_list(serial))
            if route == "/api/devicedefs":
                return self._json(Emulators().list_device_defs())
            if route == "/api/remote-images":
                return self._json(Emulators().list_remote_images())
            if route == "/api/jobs":
                return self._json({"jobs": list_jobs()})
            if route == "/api/job":
                jid = parse_qs(urlparse(self.path).query).get("id", [""])[0]
                j = job_status(jid)
                return self._json(j or {"error": "no such job"}, code=200 if j else 404)
        except Exception as e:  # noqa: BLE001 - surface any backend error to UI
            return self._json({"error": str(e)}, code=500)
        self.send_error(404, "Unknown API route")

    def do_POST(self):
        route = urlparse(self.path).path
        # APK upload carries a raw binary body; handle it before JSON parsing
        # (which would consume and discard the stream).
        if route == "/api/apk/install":
            return self._handle_apk_install()
        if route == "/api/ca/install":
            return self._handle_ca_install()
        body = self._body_json()
        serial = body.get("serial", "")
        try:
            if route == "/api/launch":
                bm = body.get("boot_mode", "cold")
                res = Emulators().launch(body["name"], boot_mode=bm, wipe=bool(body.get("wipe", False)))
                if res.get("ok"):
                    store.record_launch(body["name"], bm)
                return self._json(res)
            if route == "/api/device/meta":
                return self._json(store.update_device(
                    body["name"],
                    **{k: body[k] for k in ("label", "notes", "boot_mode") if k in body}
                ))
            if route == "/api/stop":
                return self._json(Emulators().stop(serial))
            if route == "/api/pause":
                return self._json(Emulators().pause(serial))
            if route == "/api/poweroff":
                return self._json(Emulators().power_off(serial))
            if route == "/api/avd/create":
                res = Emulators().create_avd(
                    body["name"], body["image"], body.get("device", "pixel_7")
                )
                if res.get("ok"):
                    store.ensure_device(body["name"])
                return self._json(res)
            if route == "/api/avd/delete":
                res = Emulators().delete_avd(body["name"])
                if res.get("ok"):
                    store.remove_device(body["name"])
                return self._json(res)
            if route == "/api/avd/clone":
                res = Emulators().clone_avd(body["src"], body["dst"])
                if res.get("ok"):
                    store.rename_device(body["src"], body["dst"])
                return self._json(res)
            if route == "/api/snapshot/save":
                return self._json(Emulators().snapshot_save(serial, body["name"]))
            if route == "/api/snapshot/load":
                return self._json(Emulators().snapshot_load(serial, body["name"]))
            if route == "/api/snapshot/delete":
                return self._json(Emulators().snapshot_delete(serial, body["name"]))
            if route == "/api/image/install":
                sdkm = str(discover().require("sdkmanager"))
                pkg = body["image"]
                jid = start_job(f'yes | "{sdkm}" "{pkg}"', f"download {pkg}", env=tool_env())
                return self._json({"ok": True, "job": jid})
            if route == "/api/gapps/status":
                return self._json(GApps().status(serial))
            if route == "/api/gapps/install":
                zp = body.get("zip") or None
                dl = bool(body.get("allow_download", True))
                jid = start_fn_job(
                    lambda log, zp=zp, dl=dl: GApps().install_play_store(
                        serial, zip_path=zp, allow_download=dl, log=log
                    ),
                    f"install Play Store on {serial}",
                )
                return self._json({"ok": True, "job": jid})
            if route == "/api/root/status":
                return self._json(RootControl().status(serial).as_dict())
            if route == "/api/root/enable":
                return self._json(RootControl().enable(serial))
            if route == "/api/root/disable":
                return self._json(RootControl().disable(serial))
            if route == "/api/root/verify":
                return self._json(RootControl().verify(serial))
            if route == "/api/su/build":
                return self._json(build_su(load_settings()["su_bin_dir"], body.get("suffixes")))
            if route == "/api/feature/gps":
                return self._json(
                    Features().set_gps(serial, body["lon"], body["lat"], body.get("alt", 0.0))
                )
            if route == "/api/feature/battery":
                return self._json(
                    Features().set_battery(serial, body["level"], body.get("charging", False))
                )
            if route == "/api/feature/sms":
                return self._json(Features().send_sms(serial, body["number"], body["message"]))
            if route == "/api/feature/call":
                return self._json(Features().call(serial, body["number"]))
            if route == "/api/feature/network":
                return self._json(Features().set_network(serial, body["profile"]))
            if route == "/api/feature/rotate":
                return self._json(Features().rotate(serial, body["rotation"]))
            if route == "/api/feature/android_id":
                return self._json(Features().set_android_id(serial, body["value"]))
            if route == "/api/feature/clipboard/set":
                return self._json(Features().set_clipboard(serial, body["text"]))
            if route == "/api/feature/clipboard/get":
                return self._json(Features().get_clipboard(serial))
            if route == "/api/feature/proxy/status":
                return self._json(Features().proxy_status(serial))
            if route == "/api/feature/proxy/on":
                return self._json(Features().set_proxy(
                    serial, body.get("device_port", 3333), body.get("host_port", 8080)))
            if route == "/api/feature/proxy/off":
                return self._json(Features().clear_proxy(serial, body.get("device_port", 3333)))
            if route == "/api/ca/status":
                return self._json(Features().ca_status(serial))
            if route == "/api/ca/remove":
                return self._json(Features().remove_ca(serial))
            if route == "/api/config/set":
                return self._json(set_values(body["avd"], body["updates"]))
            if route == "/api/display/size":
                return self._json(
                    RuntimeDisplay().set_size(serial, body["width"], body["height"])
                )
            if route == "/api/display/density":
                return self._json(RuntimeDisplay().set_density(serial, body["dpi"]))
            if route == "/api/display/reset":
                return self._json(RuntimeDisplay().reset(serial))
        except KeyError as e:
            return self._json({"error": f"missing field: {e}"}, code=400)
        except Exception as e:  # noqa: BLE001
            return self._json({"error": str(e)}, code=500)
        self.send_error(404, "Unknown API route")


def serve(host: str | None = None, port: int | None = None, open_browser: bool = True):
    import os
    settings = load_settings()
    host = host or os.environ.get("DROIDLAB_HOST") or settings["host"]
    env_port = os.environ.get("DROIDLAB_PORT")
    port = port or (int(env_port) if env_port else None) or settings["port"]
    httpd = ThreadingHTTPServer((host, port), _Handler)
    url = f"http://{host}:{port}/"
    print(f"DroidLab UI -> {url}")
    print("Press Ctrl+C to stop.")
    if open_browser:
        def _open():
            import time
            import webbrowser

            time.sleep(0.6)
            webbrowser.open(url)

        threading.Thread(target=_open, daemon=True).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping DroidLab.")
    finally:
        httpd.server_close()
