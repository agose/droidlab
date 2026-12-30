#!/usr/bin/env bash
# DroidLab bootstrap installer (macOS / Linux; Windows via Git Bash or WSL).
#
# What it does, in order:
#   1. Detect OS + CPU arch.
#   2. Check each prerequisite and install ONLY what is missing:
#        - JDK (Temurin 21, downloaded to the SDK dir — no system change)
#        - Android command-line tools (sdkmanager / avdmanager)
#        - platform-tools (adb), emulator
#        - NDK (so `./dlab su build` can compile su) unless SKIP_NDK=1
#   3. THEN git-clone DroidLab itself.
#   4. Print exactly how to launch it.
#
# By design it does NOT download a system image or create an AVD — you do that
# from the DroidLab UI (Images tab -> download; Add device -> create) after it
# launches. To also do them here in one shot, set WITH_IMAGE=1.
#
# One-liner (after the repo is public):
#   curl -fsSL https://raw.githubusercontent.com/agose/droidlab/main/setup.sh | bash
#
# Honest caveats:
#   - Needs: a shell, git, curl (or wget), unzip, and python3 (to run DroidLab).
#     Those few are NOT auto-installed — the script tells you if one is missing.
#   - The Android emulator needs this to run on a REAL host (not inside Docker on
#     macOS/Windows). This script sets up exactly that: a host install.
#   - Google can change the command-line-tools / NDK version; the script resolves
#     the current cmdline-tools automatically and pins a recent NDK (override with
#     NDK_VERSION=...).
#
# Overridable with env vars:
#   ANDROID_HOME   SDK location           (default: $HOME/android-sdk)
#   DROIDLAB_DIR   where to clone DroidLab (default: $HOME/droidlab)
#   DROIDLAB_API   Android API level       (default: 35; only with WITH_IMAGE=1)
#   WITH_IMAGE=1   also download a system image AND create the AVD here
#                  (default: do those from the DroidLab UI instead)
#   SKIP_NDK=1     skip the (large) NDK download

set -euo pipefail

REPO_URL="https://github.com/agose/droidlab.git"
SDK_ROOT="${ANDROID_HOME:-$HOME/android-sdk}"
JDK_DIR="$SDK_ROOT/jdk"
INSTALL_DIR="${DROIDLAB_DIR:-$HOME/droidlab}"
API_LEVEL="${DROIDLAB_API:-35}"
NDK_VERSION="${NDK_VERSION:-26.1.10909125}"
SKIP_NDK="${SKIP_NDK:-0}"
JDK_FEATURE="21"

# ---------- pretty logging ----------
if [ -t 1 ]; then B="\033[1m"; G="\033[32m"; Y="\033[33m"; R="\033[31m"; N="\033[0m"; else B= G= Y= R= N=; fi
step() { printf "${B}==> %s${N}\n" "$*"; }
ok()   { printf "  ${G}[ok]${N} %s\n" "$*"; }
warn() { printf "  ${Y}[!]${N} %s\n" "$*"; }
die()  { printf "${R}ERROR:${N} %s\n" "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

dl() { # url dest
  if have curl; then curl -fsSL "$1" -o "$2"
  elif have wget; then wget -qO "$2" "$1"
  else die "need 'curl' or 'wget' installed"; fi
}
fetch() { # url -> stdout
  if have curl; then curl -fsSL "$1"
  elif have wget; then wget -qO- "$1"
  else die "need 'curl' or 'wget' installed"; fi
}
# Run sdkmanager feeding "y" to any prompt. `yes` dies with SIGPIPE when
# sdkmanager closes the pipe; under `set -e -o pipefail` that would abort the
# whole script, so we neutralise pipefail/errexit here and return sdkmanager's
# own exit code (PIPESTATUS[1]), not yes's.
sdkm() {
  set +e +o pipefail
  yes | "$SDKMGR" --sdk_root="$SDK_ROOT" "$@"
  local rc=${PIPESTATUS[1]}
  set -e -o pipefail
  return "$rc"
}

# ---------- 0. base tools ----------
step "Checking base tools"
have git   || die "git is required. Install it first (macOS: 'xcode-select --install')."
have unzip || die "unzip is required."
have curl || have wget || die "curl or wget is required."
ok "git, unzip, downloader present"
if have python3; then ok "python3 present ($(python3 --version 2>&1))"
else warn "python3 NOT found — DroidLab needs it to run. Install Python 3.9+ before launching."; fi

# ---------- detect OS / arch ----------
case "$(uname -s)" in
  Darwin) G_OS=mac ;;
  Linux)  G_OS=linux ;;
  MINGW*|MSYS*|CYGWIN*) G_OS=win ;;
  *) die "unsupported OS: $(uname -s)" ;;
esac
case "$(uname -m)" in
  arm64|aarch64) ADOPT_ARCH=aarch64; IMG_ABI=arm64-v8a ;;
  x86_64|amd64)  ADOPT_ARCH=x64;     IMG_ABI=x86_64 ;;
  *) die "unsupported CPU arch: $(uname -m)" ;;
esac
step "Host: $G_OS / $(uname -m)  ->  system image ABI: $IMG_ABI"
mkdir -p "$SDK_ROOT"

# ---------- 1. JDK ----------
step "Checking JDK (need $JDK_FEATURE+)"
JAVA_OK=0
if have java; then
  JV="$(java -version 2>&1 | head -1 | sed -E 's/.*version "([0-9]+).*/\1/')"
  [ -n "${JV:-}" ] && [ "$JV" -ge 17 ] 2>/dev/null && { JAVA_OK=1; JAVA_HOME="${JAVA_HOME:-$(dirname "$(dirname "$(command -v java)")")}"; ok "system java $JV"; }
fi
if [ "$JAVA_OK" = 0 ] && [ -x "$JDK_DIR"/*/bin/java ] 2>/dev/null; then JAVA_OK=1; fi
if [ "$JAVA_OK" = 0 ]; then
  warn "no suitable JDK — downloading Temurin $JDK_FEATURE ($G_OS/$ADOPT_ARCH)…"
  rm -rf "$JDK_DIR"; mkdir -p "$JDK_DIR"
  AURL="https://api.adoptium.net/v3/binary/latest/${JDK_FEATURE}/ga/${G_OS}/${ADOPT_ARCH}/jdk/hotspot/normal/eclipse"
  if [ "$G_OS" = win ]; then
    dl "$AURL" /tmp/jdk.zip && unzip -q /tmp/jdk.zip -d "$JDK_DIR"
  else
    dl "$AURL" /tmp/jdk.tgz && tar -xzf /tmp/jdk.tgz -C "$JDK_DIR"
  fi
  ok "Temurin extracted"
fi
# Resolve JAVA_HOME = the dir whose bin/ holds java (handles mac Contents/Home layout).
if [ -z "${JAVA_HOME:-}" ] || [ ! -x "$JAVA_HOME/bin/java" ]; then
  JBIN="$(find "$JDK_DIR" -type f -name java -path '*/bin/java' 2>/dev/null | head -1 || true)"
  [ -n "$JBIN" ] && JAVA_HOME="$(dirname "$(dirname "$JBIN")")"
fi
[ -x "$JAVA_HOME/bin/java" ] || die "could not locate java after install (JAVA_HOME=$JAVA_HOME)"
export JAVA_HOME
ok "JAVA_HOME=$JAVA_HOME"

# ---------- 2. command-line tools ----------
SDKMGR="$SDK_ROOT/cmdline-tools/latest/bin/sdkmanager"
AVDMGR="$SDK_ROOT/cmdline-tools/latest/bin/avdmanager"
step "Checking Android command-line tools"
if [ ! -x "$SDKMGR" ]; then
  warn "installing command-line tools…"
  FN="$(fetch https://dl.google.com/android/repository/repository2-1.xml \
        | grep -oE "commandlinetools-${G_OS}-[0-9]+_latest.zip" | sort -u | tail -1 || true)"
  [ -n "$FN" ] || die "could not resolve the command-line-tools download URL"
  dl "https://dl.google.com/android/repository/$FN" /tmp/cmdtools.zip
  rm -rf /tmp/ct && mkdir -p /tmp/ct "$SDK_ROOT/cmdline-tools"
  unzip -q /tmp/cmdtools.zip -d /tmp/ct
  rm -rf "$SDK_ROOT/cmdline-tools/latest"
  mv /tmp/ct/cmdline-tools "$SDK_ROOT/cmdline-tools/latest"
  ok "command-line tools installed"
else
  ok "sdkmanager present"
fi
export ANDROID_HOME="$SDK_ROOT"

# ---------- 3. licenses + packages ----------
step "Accepting SDK licenses"
sdkm --licenses >/dev/null 2>&1 || true
ok "licenses accepted"

PKGS=("platform-tools" "emulator")
[ "$SKIP_NDK" = 1 ] || PKGS+=("ndk;${NDK_VERSION}")
[ "${WITH_IMAGE:-0}" = 1 ] && PKGS+=("system-images;android-${API_LEVEL};google_apis;${IMG_ABI}")
step "Installing SDK packages (this downloads a few hundred MB)"
for p in "${PKGS[@]}"; do
  printf "  - %s\n" "$p"
done
sdkm "${PKGS[@]}" || die "sdkmanager failed to install packages"
ok "SDK tools installed (download a system image from the DroidLab UI)"

# ---------- 4. AVD ----------
if [ "${WITH_IMAGE:-0}" = 1 ]; then
  step "Creating rootable AVD 'droidlab_root'"
  PKG="system-images;android-${API_LEVEL};google_apis;${IMG_ABI}"
  # Try a few device profiles (older cmdline-tools may lack newer ones like
  # pixel_7), then fall back to the default device. Non-fatal: if it all fails,
  # the clone still proceeds and the AVD can be made from the UI. `echo no`
  # answers the "custom hardware profile?" prompt; wrapped to survive SIGPIPE.
  avd_try() {
    set +e +o pipefail
    echo no | "$AVDMGR" create avd -n droidlab_root -k "$PKG" "$@" --force >/tmp/dl-avd.log 2>&1
    local rc=${PIPESTATUS[1]}
    set -e -o pipefail
    return "$rc"
  }
  made=0
  for dev in "${DROIDLAB_DEVICE:-pixel_7}" pixel_6 pixel; do
    if avd_try -d "$dev"; then ok "AVD 'droidlab_root' ready (device: $dev)"; made=1; break; fi
  done
  if [ "$made" != 1 ]; then
    if avd_try; then ok "AVD 'droidlab_root' ready (default device)"
    else warn "could not create AVD automatically — make one in the UI ($(tail -1 /tmp/dl-avd.log 2>/dev/null))"; fi
  fi
fi

# ---------- 5. clone DroidLab ----------
step "Fetching DroidLab from GitHub"
if [ -d "$INSTALL_DIR/.git" ]; then
  git -C "$INSTALL_DIR" pull --ff-only && ok "updated $INSTALL_DIR"
else
  git clone --depth 1 "$REPO_URL" "$INSTALL_DIR" && ok "cloned to $INSTALL_DIR"
fi

# ---------- 6. env file + next steps ----------
ENVF="$INSTALL_DIR/droidlab-env.sh"
cat > "$ENVF" <<EOF
# Source this before running DroidLab, or let ./run.sh pick it up.
export JAVA_HOME="$JAVA_HOME"
export ANDROID_HOME="$SDK_ROOT"
export PATH="\$ANDROID_HOME/platform-tools:\$ANDROID_HOME/emulator:\$ANDROID_HOME/cmdline-tools/latest/bin:\$JAVA_HOME/bin:\$PATH"
EOF
ok "wrote $ENVF"

printf "\n${B}${G}DroidLab is ready.${N}\n\n"
cat <<EOF
Next steps:
  source "$ENVF"
  cd "$INSTALL_DIR"
  ./dlab doctor        # should show all OK
  ./dlab su build      # compile su (uses the NDK just installed)
  ./droidlab.sh start  # open http://127.0.0.1:8777

Then, inside DroidLab (http://127.0.0.1:8777):
  1. Images tab   -> download a system image (e.g. android-35 google_apis ${IMG_ABI})
  2. Add device   -> create an AVD from that image
  3. Start the device, then use root / CA / proxy.
EOF
