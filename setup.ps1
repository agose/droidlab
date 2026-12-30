# DroidLab bootstrap installer for Windows (PowerShell 5+).
#
# Mirrors setup.sh: checks prerequisites, installs ONLY what is missing
# (JDK Temurin, Android command-line tools, platform-tools, emulator, a rootable
# system image, NDK, and an AVD), THEN clones DroidLab and prints how to launch.
#
# Run (PowerShell):
#   irm https://raw.githubusercontent.com/agose/droidlab/main/setup.ps1 | iex
# or download then:
#   powershell -ExecutionPolicy Bypass -File setup.ps1
#
# NOTE: This script is best-effort and has NOT been tested on a Windows host in
# this environment. Please test and report issues. Requires: git, and Python 3.9+
# to actually run DroidLab (not auto-installed — install from python.org if missing).
#
# Overridable env vars: ANDROID_HOME, DROIDLAB_DIR, DROIDLAB_API, SKIP_NDK=1, SKIP_AVD=1

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # much faster Invoke-WebRequest for big files

$RepoUrl   = "https://github.com/agose/droidlab.git"
$SdkRoot   = if ($env:ANDROID_HOME) { $env:ANDROID_HOME } else { Join-Path $HOME "android-sdk" }
$JdkDir    = Join-Path $SdkRoot "jdk"
$InstallDir= if ($env:DROIDLAB_DIR) { $env:DROIDLAB_DIR } else { Join-Path $HOME "droidlab" }
$ApiLevel  = if ($env:DROIDLAB_API) { $env:DROIDLAB_API } else { "35" }
$NdkVer    = if ($env:NDK_VERSION)  { $env:NDK_VERSION }  else { "26.1.10909125" }
$SkipNdk   = $env:SKIP_NDK -eq "1"
$SkipAvd   = $env:SKIP_AVD -eq "1"
$JdkFeature= "21"

function Step($m){ Write-Host "==> $m" -ForegroundColor Cyan }
function Ok($m){ Write-Host "  [ok] $m" -ForegroundColor Green }
function Warn($m){ Write-Host "  [!] $m" -ForegroundColor Yellow }
function Die($m){ Write-Host "ERROR: $m" -ForegroundColor Red; exit 1 }
function Have($c){ $null -ne (Get-Command $c -ErrorAction SilentlyContinue) }

# ---------- base tools ----------
Step "Checking base tools"
if (-not (Have git)) { Die "git is required. Install Git for Windows first (https://git-scm.com)." }
Ok "git present"
if (Have python) { Ok "python present ($(python --version 2>&1))" }
elseif (Have python3) { Ok "python3 present" }
else { Warn "Python NOT found - DroidLab needs Python 3.9+ to run. Install from python.org." }

# ---------- arch ----------
$arch = $env:PROCESSOR_ARCHITECTURE
switch ($arch) {
  "AMD64" { $AdoptArch="x64";     $ImgAbi="x86_64" }
  "ARM64" { $AdoptArch="aarch64"; $ImgAbi="arm64-v8a" }
  default { Die "unsupported CPU arch: $arch" }
}
Step "Host: windows / $arch  ->  system image ABI: $ImgAbi"
New-Item -ItemType Directory -Force -Path $SdkRoot | Out-Null

# ---------- JDK ----------
# Locates java under the self-contained JDK dir (handles both this script's own
# earlier download and a fresh one).
function Find-JavaHome {
  $jexe = Get-ChildItem -Path $JdkDir -Recurse -Filter java.exe -ErrorAction SilentlyContinue |
          Where-Object { $_.FullName -match '\\bin\\java\.exe$' } | Select-Object -First 1
  if ($jexe) { return (Split-Path (Split-Path $jexe.FullName)) }
  return $null
}

# Returns major version for a given java home dir, or 0.
# NOTE: param is NOT named $home — that is a read-only automatic variable in PS.
function Get-JavaMajor($javaDir) {
  if (-not $javaDir) { return 0 }
  $j = Join-Path $javaDir "bin\java.exe"
  if (-not (Test-Path $j)) { return 0 }
  try {
    $line = (& $j -version 2>&1 | Select-Object -First 1)
    return [int]($line -replace '.*version "([0-9]+).*','$1')
  } catch { return 0 }
}

Step "Checking JDK (need 17+)"
$JavaHome = $null

# 1) Respect an existing JAVA_HOME (how Temurin/winget installs are usually found).
if ($env:JAVA_HOME -and (Get-JavaMajor $env:JAVA_HOME) -ge 17) {
  $JavaHome = $env:JAVA_HOME; Ok "using JAVA_HOME ($JavaHome)"
}

# 2) java on PATH — resolve its REAL home via -XshowSettings (survives PATH shims).
if (-not $JavaHome -and (Have java)) {
  try {
    $jh = ((& java -XshowSettings:properties -version 2>&1 |
            Select-String 'java\.home') -replace '.*java\.home\s*=\s*','').Trim()
    if ($jh -and (Get-JavaMajor $jh) -ge 17) { $JavaHome = $jh; Ok "found system JDK ($JavaHome)" }
  } catch { }
}

# 3) A JDK this script downloaded previously?
if (-not $JavaHome) { $JavaHome = Find-JavaHome; if ($JavaHome) { Ok "using JDK at $JavaHome" } }

# 3) Download Temurin.
if (-not $JavaHome) {
  Warn "no suitable JDK - downloading Temurin $JdkFeature (windows/$AdoptArch)..."
  try {
    Remove-Item -Recurse -Force $JdkDir -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force -Path $JdkDir | Out-Null
    $aurl = "https://api.adoptium.net/v3/binary/latest/$JdkFeature/ga/windows/$AdoptArch/jdk/hotspot/normal/eclipse"
    $tmp  = Join-Path $env:TEMP "temurin-jdk.zip"
    Invoke-WebRequest -Uri $aurl -OutFile $tmp -UseBasicParsing
    Expand-Archive -Path $tmp -DestinationPath $JdkDir -Force
    Remove-Item $tmp -ErrorAction SilentlyContinue
    $JavaHome = Find-JavaHome
    if ($JavaHome) { Ok "Temurin installed at $JavaHome" }
  } catch {
    Warn "automatic JDK download failed: $($_.Exception.Message)"
  }
}

# 4) Still nothing -> give the user an actionable manual route (then re-run).
if (-not $JavaHome -or -not (Test-Path (Join-Path $JavaHome "bin\java.exe"))) {
  Write-Host ""
  Write-Host "Could not set up a JDK automatically. Install one, then re-run this script:" -ForegroundColor Red
  Write-Host "  winget install EclipseAdoptium.Temurin.$JdkFeature.JDK" -ForegroundColor Yellow
  Write-Host "  (or download the .msi from https://adoptium.net/temurin/releases/?version=$JdkFeature )" -ForegroundColor Yellow
  Write-Host "After installing, open a NEW PowerShell window and run setup.ps1 again." -ForegroundColor Yellow
  exit 1
}
$env:JAVA_HOME = $JavaHome
Ok "JAVA_HOME=$JavaHome"

# ---------- command-line tools ----------
$SdkMgr = Join-Path $SdkRoot "cmdline-tools\latest\bin\sdkmanager.bat"
$AvdMgr = Join-Path $SdkRoot "cmdline-tools\latest\bin\avdmanager.bat"
Step "Checking Android command-line tools"
if (-not (Test-Path $SdkMgr)) {
  Warn "installing command-line tools..."
  $xml = (Invoke-WebRequest -Uri "https://dl.google.com/android/repository/repository2-1.xml" -UseBasicParsing).Content
  $fn = ([regex]::Matches($xml, "commandlinetools-win-[0-9]+_latest.zip") | ForEach-Object { $_.Value } | Sort-Object -Unique | Select-Object -Last 1)
  if (-not $fn) { Die "could not resolve command-line-tools URL" }
  $tmp = Join-Path $env:TEMP "cmdtools.zip"
  Invoke-WebRequest -Uri "https://dl.google.com/android/repository/$fn" -OutFile $tmp
  $ct = Join-Path $env:TEMP "ct"
  Remove-Item -Recurse -Force $ct -ErrorAction SilentlyContinue
  Expand-Archive -Path $tmp -DestinationPath $ct -Force
  New-Item -ItemType Directory -Force -Path (Join-Path $SdkRoot "cmdline-tools") | Out-Null
  $dest = Join-Path $SdkRoot "cmdline-tools\latest"
  Remove-Item -Recurse -Force $dest -ErrorAction SilentlyContinue
  Move-Item (Join-Path $ct "cmdline-tools") $dest
  Ok "command-line tools installed"
} else { Ok "sdkmanager present" }
$env:ANDROID_HOME = $SdkRoot

# ---------- licenses + packages ----------
Step "Accepting SDK licenses"
$y = ("y`n" * 50)
$y | & $SdkMgr --sdk_root="$SdkRoot" --licenses | Out-Null
Ok "licenses accepted"

$pkgs = @("platform-tools","emulator","system-images;android-$ApiLevel;google_apis;$ImgAbi")
if (-not $SkipNdk) { $pkgs += "ndk;$NdkVer" }
Step "Installing SDK packages (downloads a few hundred MB)"
$pkgs | ForEach-Object { Write-Host "  - $_" }
& $SdkMgr --sdk_root="$SdkRoot" @pkgs
Ok "SDK packages installed"

# ---------- AVD ----------
if (-not $SkipAvd) {
  Step "Creating rootable AVD 'droidlab_root'"
  "no" | & $AvdMgr create avd -n droidlab_root -k "system-images;android-$ApiLevel;google_apis;$ImgAbi" -d pixel_7 --force
  Ok "AVD 'droidlab_root' ready"
}

# ---------- clone DroidLab ----------
Step "Fetching DroidLab from GitHub"
if (Test-Path (Join-Path $InstallDir ".git")) {
  git -C $InstallDir pull --ff-only; Ok "updated $InstallDir"
} else {
  git clone --depth 1 $RepoUrl $InstallDir; Ok "cloned to $InstallDir"
}

# ---------- env file + next steps ----------
$envf = Join-Path $InstallDir "droidlab-env.ps1"
@"
`$env:JAVA_HOME   = "$JavaHome"
`$env:ANDROID_HOME= "$SdkRoot"
`$env:PATH        = "`$env:ANDROID_HOME\platform-tools;`$env:ANDROID_HOME\emulator;`$env:ANDROID_HOME\cmdline-tools\latest\bin;`$env:JAVA_HOME\bin;" + `$env:PATH
"@ | Set-Content -Path $envf
Ok "wrote $envf"

Write-Host ""
Write-Host "DroidLab is ready." -ForegroundColor Green
Write-Host @"
Next steps (PowerShell):
  . "$envf"
  cd "$InstallDir"
  python dlab doctor        # should show all OK
  python dlab su build      # compile su (needs the NDK just installed + a C toolchain)
  python dlab ui            # open http://127.0.0.1:8777, then Launch 'droidlab_root'
"@
