# Running DroidLab in Docker (macOS / Windows)

**Important — read this first.** The Android emulator needs hardware
acceleration (`/dev/kvm` on Linux). Docker Desktop on **macOS/Windows cannot
pass that to the emulator**, so the emulator **does not run inside the
container** on those hosts. This image is therefore **app-only**: it runs the
DroidLab UI and controls an emulator that you run **natively on your host**.

| Runs from the container (over adb) | Stays on the host |
| --- | --- |
| Device list, shell, screenshot | Creating AVDs |
| **Permanent Burp CA** install/remove | Launching / stopping the emulator |
| HTTP proxy toggle, root toggle | Snapshots (save/load) |
| Clipboard, install APK | Downloading system images |

(For an **all-in-one** image where the emulator runs *inside* the container,
you need a **Linux host with `/dev/kvm`** — a different Dockerfile. Ask if you
want that variant.)

---

## 1. Host: run an emulator and expose adb

On the host (your Mac/Windows PC), with Android Studio / SDK installed:

```bash
# Start any AVD (example)
emulator -avd <your_avd> -writable-system        # -writable-system enables root/CA features

# Expose the adb server so the container can reach it.
# -a makes adb listen on all interfaces (needed for the container to connect).
adb kill-server
adb -a -P 5037 nodaemon server start             # leave this running (or run detached)
```

> **Security note:** `-a` binds the adb server to all interfaces on your
> machine. Use it on a trusted local network only; stop it (`adb kill-server`)
> when you are done.

> **Version note:** the container ships the latest Google `platform-tools`.
> Keep your host `platform-tools` recent too, or the adb client/server
> protocol versions may not match.

## 2. Build and run the container

```bash
docker compose up --build
```

Open <http://localhost:8777>. The device your host emulator exposes appears in
the UI, and all adb-based features (CA, proxy, root toggle, …) work against it.

## 3. Burp / proxy notes

- The proxy toggle runs `adb reverse tcp:3333 tcp:8080`. The `tcp:8080` endpoint
  resolves on the **host** (where the adb server runs), so run **Burp on the
  host** listening on `127.0.0.1:8080`.
- Install your Burp CA by dropping `cacert.der` on the **🔐 Burp CA cert**
  widget — it installs permanently (survives reboot) for normal apps/WebView.
  Chrome uses its own root store and is not covered.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| UI loads but **no devices** | Host adb not exposed. Re-run `adb -a -P 5037 nodaemon server start`; confirm an emulator is running (`adb devices`). |
| `adb server version doesn't match` | Update the host `platform-tools` (or rebuild the image with a matching `PLATFORM_TOOLS_URL`). |
| `host.docker.internal` not found | You are on Linux — the compose `extra_hosts` entry handles it; make sure you used `docker compose` (not a bare `docker run`). |
| Emulator-management buttons fail | Expected on macOS/Windows — do create/launch/snapshot/image-download on the host. |
