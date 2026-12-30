# DroidLab — app-only control image.
#
# WHY app-only: the Android emulator needs hardware acceleration (/dev/kvm on
# Linux). Docker on macOS/Windows cannot pass that through, so the emulator
# CANNOT run inside this container there. Instead the recipient runs the
# emulator natively on the host, and this container talks to the host's adb
# server (ADB_SERVER_SOCKET) to drive it.
#
# What works from the container: device list, shell, the permanent Burp CA
# feature, HTTP proxy toggle, root toggle, clipboard, install-apk, screenshot —
# everything that is adb-based.
# What stays on the host: creating AVDs, launching/stopping the emulator,
# snapshots, and downloading system images (they need the emulator + SDK on the
# machine where the emulator actually runs).

FROM python:3.12-slim

ENV ANDROID_HOME=/opt/android-sdk \
    PATH=/opt/android-sdk/platform-tools:$PATH \
    DROIDLAB_HOST=0.0.0.0 \
    DROIDLAB_PORT=8777

# adb: installed from the distro so it matches the container architecture
#   (amd64 AND arm64). DroidLab's discover() looks for it at
#   $ANDROID_HOME/platform-tools/adb, so we symlink the distro binary there.
#   Keep the HOST's platform-tools recent too, or the adb client/server
#   protocol versions may not match (see docker/README.md).
# openssl: used by the Burp CA feature to convert DER/PEM and compute the hash.
RUN apt-get update \
 && apt-get install -y --no-install-recommends android-tools-adb openssl \
 && rm -rf /var/lib/apt/lists/* \
 && mkdir -p "$ANDROID_HOME/platform-tools" \
 && ln -s "$(command -v adb)" "$ANDROID_HOME/platform-tools/adb"

WORKDIR /app
COPY . /app

EXPOSE 8777

# DROIDLAB_HOST/PORT env already force the bind; flags are belt-and-suspenders.
CMD ["python3", "dlab", "ui", "--host", "0.0.0.0", "--no-open"]
