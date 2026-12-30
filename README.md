# DroidLab

A lightweight, open-source **Android emulator launchpad** — a Genymotion-style
control surface over the standard Android SDK emulator (AVD/QEMU). No license
server, no phone-home, no proprietary components. Built on AOSP/AVD images only.

Headline features:

- **Faithful Genymotion-style root toggle**
  - **Root ON** → physically *installs* an `su` binary into the system image
    (`/system/xbin/su`, `/system/bin/su`), `chmod 06755`.
  - **Root OFF** → physically *removes* `su` from every known path, so
    `ls /system/xbin/su` returns *No such file* — not merely dropping adbd's
    privilege. This is stricter than Genymotion's own `chmod -s` approach.
- **Permanent Burp CA install** — one drop of `cacert.der` and the CA is trusted
  by normal apps / WebView, **surviving reboot with no re-apply**. Version-aware:
  Android ≤13 uses the `/system` store natively; Android 14+ uses `/system` plus
  the `system.certs.enabled` zygote property (discovered by decompiling
  Conscrypt) so the persistent store is used instead of the reboot-reset APEX.
- **One-click HTTP proxy** — toggles `adb reverse` + `http_proxy` for Burp.
- **Device feature injection** — GPS, battery, SMS, call, network, rotation,
  clipboard (two-way), install-APK by drag-and-drop, Android ID.

## Why

Genymotion Desktop is ~70% open-source components (QEMU + ADB + AOSP image) with
a proprietary UI/license layer on top. DroidLab reimplements the ~30% that is
reproducible, and focuses on the pentest/dev workflow: fast root toggle, device
feature injection, and a clean detector-simulation view.

## Requirements

- Python 3.9+ (standard library only — no pip install needed)
- Android SDK with `platform-tools` (adb) and `emulator`
  (DroidLab auto-discovers it at `~/Library/Android/sdk` etc.)
- A **rootable** system image: `google_apis` or `default`
  (NOT `google_apis_playstore` — those are `user` builds and block `adb root`)
- Android NDK (only if you want `./dlab su build` to compile the su binary)

## Install (one command — from a bare machine)

The bootstrap scripts **check what's missing and install only that** (JDK, Android
command-line tools, platform-tools, emulator, a rootable system image, NDK, and an
AVD), **then** clone DroidLab. They set up a self-contained SDK under
`~/android-sdk` — no system-wide changes.

**macOS / Linux** (and Windows via Git Bash / WSL):

```bash
curl -fsSL https://raw.githubusercontent.com/agose/droidlab/main/setup.sh | bash
```

**Windows** (PowerShell):

```powershell
irm https://raw.githubusercontent.com/agose/droidlab/main/setup.ps1 | iex
```

Seed prerequisites the script does **not** auto-install: `git`, `curl`/`unzip`,
and **Python 3.9+** (needed to run DroidLab). The script tells you if one is
missing. The emulator runs on this host — it cannot run inside Docker on
macOS/Windows (see [`docker/README.md`](docker/README.md)).

## Quick start

```bash
cd droidlab
./dlab doctor                 # verify SDK + tools
./dlab su build               # compile the su binary (needs NDK)
./dlab images                 # see which images are rootable
./dlab launch <avd-name>      # boots with -writable-system
./dlab root status            # inspect current state
./dlab root on                # install su  -> rooted
./dlab root off               # remove su   -> clean
./dlab root verify            # simulate a root detector
```

Or the web UI (Genymotion-like):

```bash
./run.sh                      # opens http://127.0.0.1:8777
```

Simple lifecycle control (no manual `pkill`/`nohup`):

```bash
./droidlab.sh start           # start the UI in the background + open browser
./droidlab.sh status          # show UI + emulator state
./droidlab.sh restart
./droidlab.sh stop            # stop the UI (emulator keeps running)
./droidlab.sh up              # start UI AND launch the default AVD
./droidlab.sh down            # stop emulator AND UI
```

## Root toggle mechanics

`enable`:
1. `adb root` (needs userdebug/eng build)
2. make `/system` writable (`adb remount`, fallback: `disable-verity` + reboot)
3. push arch-matched `su` into install paths, `chmod 06755`, `chown 0:0`
4. verify `su -c id` returns `uid=0`

`disable`:
1. `adb root` + remount rw
2. `rm -f` su from **every** scrub path (xbin, bin, sbin, /su, /data/local, …)
3. `setenforce 1`
4. `adb unroot` so the shell is no longer uid 0
5. confirm absence

See `droidlab/rootctl.py` for the full implementation and
`droidlab/config.py` for the install/scrub path lists.

## Feature widgets

GPS, battery, SMS, voice call, network profile, rotation, Android ID, two-way
clipboard, drag-and-drop APK install — all via the standard emulator console /
adb, mirroring Genymotion's sidebar.

## Burp / TLS interception

1. **🛡 HTTP proxy** widget → ON (`adb reverse tcp:3333 tcp:8080` +
   `http_proxy localhost:3333`). Run Burp on `127.0.0.1:8080`.
2. **🔐 Burp CA cert** widget → drop `cacert.der` (DER or PEM auto-detected).
   It installs **permanently** (survives reboot, no re-apply) for normal apps
   and WebView. Status shows *permanent* vs *this-boot-only*.

> **Chrome** uses its own Chrome Root Store and ignores the system trust store,
> so the CA widget does not cover Chrome. See `droidlab/features.py` for the
> full mechanism (and the decompiled Conscrypt `shouldUseApex` logic behind it).

## Docker

DroidLab can run in a container. **The Android emulator cannot run inside Docker
on macOS/Windows** (no hardware-acceleration passthrough), so the Docker image is
**app-only**: it runs the UI and drives an emulator you launch on the host via
the host's adb server. Full setup and limitations in
[`docker/README.md`](docker/README.md).

```bash
docker compose up --build        # UI at http://localhost:8777
```

## Rootable images

Use a `google_apis` or `default` image (NOT `*_playstore`, which are `user`
builds that block `adb root`):

```bash
sdkmanager "system-images;android-35;google_apis;arm64-v8a"
avdmanager create avd -n rootable -k "system-images;android-35;google_apis;arm64-v8a" -d pixel_7
```

For `*_playstore` images you would need a Magisk-patched boot instead; that is a
separate path DroidLab does not automate yet.

## Layout

```
dlab                 CLI entrypoint
run.sh               starts the web UI
droidlab/
  sdk.py             locate adb/emulator/avdmanager/sdkmanager
  adb.py             adb wrapper
  emulator.py        AVD list/create/launch (+ -writable-system)
  rootctl.py         ⭐ root toggle: physical su install / removal
  subuild.py         build/resolve su binary (NDK)
  features.py        proxy, permanent Burp CA, GPS/battery/SMS/clipboard/…
  gapps.py           optional Play Store slice install (fetched at runtime)
  server.py          stdlib HTTP server + JSON API
  config.py          paths + persisted settings
web/                 Genymotion-style dark UI (HTML/CSS/JS)
docker/              app-only container (Dockerfile + README)
bin/
  minimal_su.c       tiny su source compiled by `./dlab su build`
```

## License

MIT. Uses only open-source components (AOSP, QEMU via the Android emulator,
your own su built from `minimal_su.c`). Ships no proprietary binaries.
