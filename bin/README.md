# su binaries

DroidLab installs an `su` binary into the emulator's `/system` when you enable
root, and deletes it when you disable root. The binaries live here, named by ABI:

```
bin/su-arm64     # arm64-v8a  (Apple Silicon emulators)
bin/su-x86_64    # x86_64     (Intel hosts)
bin/su-arm       # armeabi-v7a
bin/su-x86       # x86
```

## Option 1 — build from source (recommended)

The tiny `minimal_su.c` in this folder compiles with the Android NDK:

```bash
./dlab su build                 # builds arm64 + x86_64 by default
./dlab su build arm64           # one ABI
```

Requires the NDK. Install it from Android Studio:
**SDK Manager → SDK Tools → NDK (Side by side)**, or set `ANDROID_NDK_HOME`.

What `minimal_su.c` does: `setuid(0)/setgid(0)` then exec a shell. It supports
`su`, `su -c "cmd"`, and `su <uid>`. That is enough for `su -c id` and for the
file-existence / exec checks that root detectors use. It is a *toggle* su, not a
prompt-driven Superuser daemon.

## Option 2 — drop in a Magisk-extracted su

For a managed-prompt experience (per-app grant, DenyList), extract `su` from a
Magisk release and place it here as `su-arm64` / `su-x86_64`. Magisk is GPLv3.

## Licensing

`minimal_su.c` is original and MIT-licensed with the rest of DroidLab. Built
binaries inherit that. Do not commit third-party `su` binaries whose license
forbids redistribution.
