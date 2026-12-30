"""Persistent DroidLab state store.

A real on-disk config/database so DroidLab remembers per-device metadata
between runs (Genymotion keeps similar device state). Backed by a single JSON
file at ~/.droidlab/devices.json, created on first use.

Shape:
{
  "version": 1,
  "devices": {
    "<avd_name>": {
      "boot_mode": "cold",         # remembered launch preference
      "label": "",                 # friendly label (optional)
      "notes": "",                 # free text
      "created": "2026-12-29T...",  # first seen by DroidLab
      "last_launched": "2026-12-29T...",
      "launch_count": 3
    }
  }
}
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from .config import STATE_DIR

STORE_FILE = STATE_DIR / "devices.json"
_EMPTY = {"version": 1, "devices": {}}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load() -> dict:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    if STORE_FILE.exists():
        try:
            data = json.loads(STORE_FILE.read_text())
            data.setdefault("version", 1)
            data.setdefault("devices", {})
            return data
        except (json.JSONDecodeError, OSError):
            pass
    # First run: write the file so it exists on disk.
    save(dict(_EMPTY))
    return dict(_EMPTY)


def save(data: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    STORE_FILE.write_text(json.dumps(data, indent=2))


def get_device(name: str) -> dict:
    return load().get("devices", {}).get(name, {})


def all_devices() -> dict:
    return load().get("devices", {})


def ensure_device(name: str) -> dict:
    data = load()
    dev = data["devices"].get(name)
    if dev is None:
        dev = {
            "boot_mode": "cold", "label": "", "notes": "",
            "created": _now(), "last_launched": None, "launch_count": 0,
        }
        data["devices"][name] = dev
        save(data)
    return dev


def update_device(name: str, **fields) -> dict:
    data = load()
    dev = data["devices"].setdefault(name, {
        "boot_mode": "cold", "label": "", "notes": "",
        "created": _now(), "last_launched": None, "launch_count": 0,
    })
    dev.update(fields)
    save(data)
    return dev


def record_launch(name: str, boot_mode: str) -> None:
    data = load()
    dev = data["devices"].setdefault(name, {
        "boot_mode": boot_mode, "label": "", "notes": "",
        "created": _now(), "last_launched": None, "launch_count": 0,
    })
    dev["boot_mode"] = boot_mode
    dev["last_launched"] = _now()
    dev["launch_count"] = int(dev.get("launch_count", 0)) + 1
    save(data)


def remove_device(name: str) -> None:
    data = load()
    if name in data.get("devices", {}):
        del data["devices"][name]
        save(data)


def rename_device(src: str, dst: str) -> None:
    data = load()
    if src in data.get("devices", {}):
        data["devices"][dst] = dict(data["devices"][src])
        data["devices"][dst]["created"] = _now()
        save(data)
