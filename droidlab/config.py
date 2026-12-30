"""Project paths and persisted settings."""
from __future__ import annotations

import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BIN_DIR = PROJECT_ROOT / "bin"
WEB_DIR = PROJECT_ROOT / "web"

# Per-user state (settings, cached su binaries metadata).
STATE_DIR = Path.home() / ".droidlab"
SETTINGS_FILE = STATE_DIR / "settings.json"

DEFAULTS = {
    # Where to look for su binaries to inject. Files named: su-arm64, su-x86_64
    "su_bin_dir": str(BIN_DIR),
    # Paths DroidLab installs su into when enabling root (Genymotion-style).
    "su_install_paths": [
        "/system/xbin/su",
        "/system/bin/su",
    ],
    # Every path DroidLab scrubs when disabling root.
    "su_scrub_paths": [
        "/system/xbin/su",
        "/system/bin/su",
        "/system/sbin/su",
        "/sbin/su",
        "/su/bin/su",
        "/data/local/xbin/su",
        "/data/local/bin/su",
        "/data/local/su",
        "/system/sd/xbin/su",
        "/system/bin/failsafe/su",
        "/system/usr/we-need-root/su",
        "/system/app/Superuser.apk",
        "/system/app/SuperSU.apk",
    ],
    # Default web UI bind.
    "host": "127.0.0.1",
    "port": 8777,
    # Optional self-hosted Play Store slice source. When set, DroidLab fetches
    # android-<api>-<arch>/Phonesky.apk (+ perms xml) from here for any Android
    # version, including those below MindTheGapps' floor. Empty = disabled.
    "gapps_source_url": "",
}


def load_settings() -> dict:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    data = dict(DEFAULTS)
    if SETTINGS_FILE.exists():
        try:
            data.update(json.loads(SETTINGS_FILE.read_text()))
        except (json.JSONDecodeError, OSError):
            pass
    else:
        # First run: materialise the config file on disk so it's visible/editable.
        try:
            save_settings(data)
        except OSError:
            pass
    return data


def save_settings(settings: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(settings, indent=2))
