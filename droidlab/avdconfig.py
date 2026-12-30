"""Edit AVD hardware settings -- the Genymotion 'device settings' panel.

Two kinds of settings:
  * Hardware config (config.ini): RAM, CPU cores, base resolution, DPI, storage,
    GPU, keyboard. These require an emulator restart to take effect.
  * Runtime overrides (adb wm): screen size + density can be changed live,
    exactly like dragging Genymotion's resolution slider on a running device.
"""
from __future__ import annotations

from pathlib import Path

from .adb import Adb
from .emulator import _avd_home

# Curated, Genymotion-like editable keys, grouped with human labels + widget types.
# type: "text" (free), "int" (number), "choice" (dropdown with `choices`).
EDITABLE = {
    # --- Performance ---
    "hw.ramSize": {
        "label": "RAM", "group": "Performance", "type": "text",
        "unit": "MB", "placeholder": "2048M",
    },
    "vm.heapSize": {
        "label": "VM heap", "group": "Performance", "type": "text",
        "unit": "MB", "placeholder": "256M",
    },
    "hw.cpu.ncore": {
        "label": "CPU cores", "group": "Performance", "type": "choice",
        "choices": ["1", "2", "4", "6", "8"],
    },
    # --- Display ---
    "hw.lcd.width": {"label": "Width", "group": "Display", "type": "int", "unit": "px"},
    "hw.lcd.height": {"label": "Height", "group": "Display", "type": "int", "unit": "px"},
    "hw.lcd.density": {
        "label": "Density", "group": "Display", "type": "choice",
        "unit": "dpi",
        "choices": ["160", "213", "240", "280", "320", "360", "400", "420", "480", "560", "640"],
    },
    "showDeviceFrame": {
        "label": "Device frame", "group": "Display", "type": "choice",
        "choices": ["yes", "no"],
    },
    # --- System ---
    "hw.gpu.mode": {
        "label": "GPU mode", "group": "System", "type": "choice",
        "choices": ["auto", "host", "swiftshader_indirect", "angle_indirect", "guest", "off"],
    },
    "hw.keyboard": {
        "label": "Hardware keyboard", "group": "System", "type": "choice",
        "choices": ["yes", "no"],
    },
    "disk.dataPartition.size": {
        "label": "Storage", "group": "System", "type": "text",
        "unit": "bytes", "placeholder": "6442450944",
    },
    "hw.device.name": {
        "label": "Device profile", "group": "System", "type": "choice",
        "choices": [
            "pixel_7", "pixel_8", "pixel_8_pro", "pixel_6", "pixel_6_pro",
            "pixel_5", "pixel_4", "pixel_c", "pixel_tablet", "Nexus 5X", "Nexus 6P",
        ],
    },
}

# Order of groups for rendering.
GROUP_ORDER = ["Performance", "Display", "System"]


def _config_path(avd_name: str) -> Path:
    return _avd_home() / f"{avd_name}.avd" / "config.ini"


def read_config(avd_name: str) -> dict:
    p = _config_path(avd_name)
    if not p.exists():
        raise FileNotFoundError(f"config.ini not found for AVD '{avd_name}' ({p})")
    out: dict = {}
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def get_profile(avd_name: str) -> dict:
    """Return the curated, editable settings with current values + widget meta."""
    cfg = read_config(avd_name)
    profile = {}
    for key, meta in EDITABLE.items():
        entry = {
            "value": cfg.get(key, ""),
            "label": meta["label"],
            "group": meta.get("group", "Other"),
            "type": meta.get("type", "text"),
            "unit": meta.get("unit", ""),
            "placeholder": meta.get("placeholder", ""),
        }
        if "choices" in meta:
            # Keep the live value selectable even if it's off the preset list.
            choices = list(meta["choices"])
            if entry["value"] and entry["value"] not in choices:
                choices.insert(0, entry["value"])
            entry["choices"] = choices
        profile[key] = entry
    return profile


def set_values(avd_name: str, updates: dict) -> dict:
    """Write updated keys back to config.ini. Requires emulator restart."""
    p = _config_path(avd_name)
    if not p.exists():
        return {"ok": False, "error": f"config.ini not found for '{avd_name}'"}

    # Reject unknown keys to avoid corrupting the AVD.
    bad = [k for k in updates if k not in EDITABLE]
    if bad:
        return {"ok": False, "error": f"not editable: {', '.join(bad)}"}

    lines = p.read_text().splitlines()
    seen: set[str] = set()
    new_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if "=" in stripped and not stripped.startswith("#"):
            k = stripped.split("=", 1)[0].strip()
            if k in updates:
                new_lines.append(f"{k}={updates[k]}")
                seen.add(k)
                continue
        new_lines.append(line)
    # Append any keys that weren't present yet.
    for k, v in updates.items():
        if k not in seen:
            new_lines.append(f"{k}={v}")

    p.write_text("\n".join(new_lines) + "\n")
    return {
        "ok": True,
        "updated": updates,
        "note": "Restart the emulator for hardware changes to take effect.",
    }


# ---- runtime (live) display overrides --------------------------------


class RuntimeDisplay:
    def __init__(self, adb: Adb | None = None):
        self.adb = adb or Adb()

    def set_size(self, serial: str, width: int, height: int) -> dict:
        r = self.adb.shell(serial, f"wm size {int(width)}x{int(height)}")
        return {"ok": r.ok, "detail": r.text or f"size -> {width}x{height}"}

    def set_density(self, serial: str, dpi: int) -> dict:
        r = self.adb.shell(serial, f"wm density {int(dpi)}")
        return {"ok": r.ok, "detail": r.text or f"density -> {dpi}"}

    def reset(self, serial: str) -> dict:
        a = self.adb.shell(serial, "wm size reset")
        b = self.adb.shell(serial, "wm density reset")
        return {"ok": a.ok and b.ok, "detail": "size + density reset to default"}

    def current(self, serial: str) -> dict:
        size = self.adb.shell(serial, "wm size").out.strip()
        density = self.adb.shell(serial, "wm density").out.strip()
        return {"size": size, "density": density}
