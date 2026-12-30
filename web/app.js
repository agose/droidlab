"use strict";

let SELECTED = null;          // selected running device serial
let RUNNING = [];             // [{serial, state, is_emulator, avd_name}]
const GROUP_ORDER = ["Performance", "Display", "System"];

// ---- helpers ---------------------------------------------------------

function log(msg, cls) {
  const el = document.getElementById("log");
  const ts = new Date().toLocaleTimeString();
  const line = document.createElement("div");
  if (cls) line.className = cls;
  line.textContent = `[${ts}] ${msg}`;
  el.appendChild(line);
  el.scrollTop = el.scrollHeight;
}

async function api(path, body) {
  const opts = body
    ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
    : {};
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok || data.error) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
}

// ---- navigation ------------------------------------------------------

function showView(name) {
  document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
  document.getElementById("view-" + name).classList.add("active");
  document.querySelectorAll(".nav").forEach((n) => n.classList.toggle("active", n.dataset.view === name));
}
function showTab(name) {
  document.querySelectorAll(".tabpane").forEach((p) => p.classList.remove("active"));
  document.getElementById("tab-" + name).classList.add("active");
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
}
function toggleConsole() {
  const app = document.querySelector(".app");
  app.classList.toggle("console-open");
  document.getElementById("console-toggle").textContent =
    app.classList.contains("console-open") ? "Console ▸" : "◂ Console";
}

// ---- env -------------------------------------------------------------

async function loadEnv() {
  try {
    const d = await api("/api/env");
    const sdk = d.sdk;
    const sus = (d.su_binaries || []).map((s) => s.split("/").pop()).join(", ") || "none";
    document.getElementById("env").textContent =
      `adb ${sdk.adb ? "✓" : "✗"} · emu ${sdk.emulator ? "✓" : "✗"} · su: ${sus}`;
    document.getElementById("ver").textContent = d.version;
    document.getElementById("dot-sdk").className = "dot " + (sdk.root ? "ok" : "bad");
  } catch (e) {
    document.getElementById("env").textContent = "env error";
  }
}

// ---- device cards ----------------------------------------------------

async function loadDevices() {
  try {
    const d = await api("/api/devices");
    RUNNING = d.devices || [];
  } catch { RUNNING = []; }
  renderCards();
}

async function loadAvds() {
  try {
    const d = await api("/api/avds");
    window._AVDS = d.avds || [];
  } catch { window._AVDS = []; }
  renderCards();
}

function runningFor(avdName) {
  return RUNNING.find((r) => r.avd_name === avdName && r.state === "device");
}

function renderCards() {
  const box = document.getElementById("device-cards");
  const avds = window._AVDS || [];
  if (!avds.length) {
    box.innerHTML = '<div class="cards-empty">No virtual devices yet. Click “＋ New device” to create one.</div>';
    return;
  }
  box.innerHTML = "";
  avds.forEach((a) => {
    const run = runningFor(a.name);
    const sel = run && run.serial === SELECTED;
    const card = document.createElement("div");
    card.className = "card" + (run ? " clickable" : "") + (sel ? " selected" : "");
    card.innerHTML = `
      <div class="card-top">
        <div>
          <div class="card-title"><span class="status-dot ${run ? "running" : ""}"></span>${escapeHtml(a.name)}</div>
          <div class="card-sub">${escapeHtml(a.abi || "?")} · ${escapeHtml(a.device || "?")}${a.meta && a.meta.launch_count ? ` · ${a.meta.launch_count} launches` : ""}</div>
        </div>
        ${run ? `<span class="pill ok">${sel ? "controlling" : "running"}</span>` : `<span class="pill off">stopped</span>`}
      </div>
      <div class="card-acts">
        ${run
          ? `<button class="btn sm" data-a="control">Control</button>
             <div class="split">
               <button class="btn sm danger" data-a="stopmenu">Stop ▾</button>
               <div class="menu" data-menu>
                 <button data-a="pause">⏸ Pause (save state)</button>
                 <button data-a="poweroff" class="danger">⏻ Power off</button>
               </div>
             </div>
             <span class="spacer"></span>
             <button class="iconbtn" data-a="settings" title="Hardware settings">⚙</button>`
          : (a.paused
             ? `<div class="split">
                  <button class="btn sm" data-a="resumemenu">Resume ▾</button>
                  <div class="menu" data-menu>
                    <button data-a="resume">▶ Resume saved state</button>
                    <button data-a="startclean">↻ Start clean</button>
                  </div>
                </div>
                <span class="spacer"></span>
                <button class="iconbtn" data-a="settings" title="Hardware settings">⚙</button>
                <button class="iconbtn" data-a="clone">clone</button>
                <button class="iconbtn danger" data-a="del">delete</button>`
             : `<button class="btn sm" data-a="launch">Start</button>
                <span class="spacer"></span>
                <button class="iconbtn" data-a="settings" title="Hardware settings">⚙</button>
                <button class="iconbtn" data-a="clone">clone</button>
                <button class="iconbtn danger" data-a="del">delete</button>`)}
      </div>`;
    const act = (name, fn) => { const b = card.querySelector(`[data-a="${name}"]`); if (b) b.onclick = (e) => { e.stopPropagation(); fn(); }; };
    act("launch", () => launchAvd(a.name, "cold"));
    act("clone", () => cloneAvd(a.name));
    act("del", () => deleteAvd(a.name));
    act("control", () => selectDevice(run.serial));
    act("stopmenu", (e) => openMenu(card));
    act("resumemenu", (e) => openMenu(card));
    act("pause", () => pauseDevice(run.serial));
    act("poweroff", () => powerOffDevice(run.serial));
    act("resume", () => launchAvd(a.name, "resume"));
    act("startclean", () => launchAvd(a.name, "cold"));
    act("settings", () => openSettings(a.name));
    if (run) card.onclick = () => selectDevice(run.serial);
    box.appendChild(card);
  });
}

async function loadImages() {
  const box = document.getElementById("images");
  try {
    const d = await api("/api/images");
    if (!d.images.length) { box.innerHTML = '<div class="cards-empty">No system images installed.</div>'; return; }
    box.innerHTML = "";
    d.images.forEach((i) => {
      const el = document.createElement("div");
      el.className = "card";
      el.innerHTML = `
        <div class="card-top">
          <div><div class="card-title">${escapeHtml(i.api)}</div>
            <div class="card-sub">${escapeHtml(i.tag)} · ${escapeHtml(i.abi)}</div></div>
          <span class="pill ${i.rootable ? "ok" : "locked"}">${i.rootable ? "rootable" : "locked"}</span>
        </div>`;
      box.appendChild(el);
    });
  } catch (e) { box.innerHTML = `<div class="cards-empty">error: ${e.message}</div>`; }
}

function refreshAll() { loadEnv(); loadDevices(); loadAvds(); loadImages(); }

// ---- device lifecycle ------------------------------------------------

// dropdown menus on cards
function closeMenus() { document.querySelectorAll(".menu.open").forEach((m) => m.classList.remove("open")); }
function openMenu(card) {
  const m = card.querySelector("[data-menu]");
  const wasOpen = m.classList.contains("open");
  closeMenus();
  if (!wasOpen) m.classList.add("open");
}
document.addEventListener("click", (e) => { if (!e.target.closest(".split")) closeMenus(); });

async function launchAvd(name, boot_mode = "cold", wipe = false) {
  closeMenus();
  const label = boot_mode === "resume" ? "resuming saved state" : `${boot_mode}${wipe ? ", wipe" : ""}`;
  log(`Launching ${name} (${label})…`);
  try {
    const r = await api("/api/launch", { name, boot_mode, wipe });
    log(`Launched ${name} (pid ${r.pid}). Waiting for boot…`, "ok");
    refreshDeviceState();
    setTimeout(refreshDeviceState, 4000);
    setTimeout(refreshDeviceState, 10000);
  } catch (e) { log("Launch failed: " + e.message, "err"); }
}

function refreshDeviceState() { loadDevices(); loadAvds(); }

function _afterStop(serial) {
  if (SELECTED === serial) { SELECTED = null; document.getElementById("device-dash").style.display = "none"; }
  setTimeout(refreshDeviceState, 1500);
  setTimeout(refreshDeviceState, 3500);
}

async function stopDevice(serial) {
  if (!confirm(`Stop ${serial}?`)) return;
  log(`Stopping ${serial}…`);
  try { await api("/api/stop", { serial }); log(`Stopped ${serial}.`, "ok"); _afterStop(serial); }
  catch (e) { log("Stop failed: " + e.message, "err"); }
}

async function pauseDevice(serial) {
  closeMenus();
  log(`Pausing ${serial} (saving state)…`);
  try {
    const r = await api("/api/pause", { serial });
    log(r.ok ? `Paused ${serial} — state saved, resumable.` : `Pause failed: ${r.error}`, r.ok ? "ok" : "err");
    _afterStop(serial);
  } catch (e) { log("Pause failed: " + e.message, "err"); }
}

async function powerOffDevice(serial) {
  closeMenus();
  if (!confirm(`Power off ${serial}? Any saved pause state is discarded.`)) return;
  log(`Powering off ${serial}…`);
  try {
    const r = await api("/api/poweroff", { serial });
    log(r.ok ? `Powered off ${serial}.` : `Power off failed: ${r.err || r.out}`, r.ok ? "ok" : "err");
    _afterStop(serial);
  } catch (e) { log("Power off failed: " + e.message, "err"); }
}

async function deleteAvd(name) {
  if (!confirm(`Delete AVD "${name}"? This cannot be undone.`)) return;
  try {
    const r = await api("/api/avd/delete", { name });
    log(r.ok ? `Deleted ${name}.` : `Delete failed: ${r.err}`, r.ok ? "ok" : "err");
    loadAvds();
  } catch (e) { log("Delete failed: " + e.message, "err"); }
}

async function cloneAvd(src) {
  const dst = prompt(`Clone "${src}" to new name:`, src + "_copy");
  if (!dst) return;
  log(`Cloning ${src} → ${dst}…`);
  try {
    const r = await api("/api/avd/clone", { src, dst });
    log(r.ok ? `Cloned ${src} → ${dst}.` : `Clone failed: ${r.error}`, r.ok ? "ok" : "err");
    loadAvds();
  } catch (e) { log("Clone failed: " + e.message, "err"); }
}

// ---- create device modal --------------------------------------------

let CREATE_POPULATED = false;
async function openCreate() {
  document.getElementById("modal-create").style.display = "grid";
  if (CREATE_POPULATED) return;
  CREATE_POPULATED = true;
  try {
    const imgs = await api("/api/images");
    document.getElementById("cr-image").innerHTML = imgs.images.length
      ? imgs.images.map((i) => `<option value="${i.id}">${i.api} · ${i.tag} · ${i.abi}</option>`).join("")
      : `<option value="">(no installed images — download one first)</option>`;
  } catch (e) { log("image list error: " + e.message, "err"); }
  try {
    const d = await api("/api/devicedefs");
    document.getElementById("cr-device").innerHTML =
      d.devices.map((x) => `<option value="${x}"${x === "pixel_7" ? " selected" : ""}>${x}</option>`).join("");
  } catch (e) { log("device list error: " + e.message, "err"); }
}
function closeCreate() { document.getElementById("modal-create").style.display = "none"; }

async function createAvd() {
  const name = document.getElementById("cr-name").value.trim();
  const image = document.getElementById("cr-image").value;
  const device = document.getElementById("cr-device").value;
  if (!name) { log("Enter a device name.", "warn"); return; }
  if (!image) { log("No system image selected — download one in the Images tab.", "warn"); return; }
  log(`Creating AVD ${name}…`);
  try {
    const r = await api("/api/avd/create", { name, image, device });
    if (r.ok) {
      log(`Created ${name}.`, "ok");
      document.getElementById("cr-name").value = "";
      closeCreate();
      loadAvds();
    } else { log("Create failed: " + (r.err || r.error), "err"); }
  } catch (e) { log("Create failed: " + e.message, "err"); }
}

// ---- select device -> dashboard -------------------------------------

function selectDevice(serial) {
  SELECTED = serial;
  document.getElementById("device-dash").style.display = "block";
  document.getElementById("sel-serial").textContent = serial;
  renderCards();
  rootStatus();
  refreshGappsStatus();
  refreshProxyStatus();
  refreshCaStatus();
  showTab("root");
  document.getElementById("device-dash").scrollIntoView({ behavior: "smooth", block: "nearest" });
}

// ---- root ------------------------------------------------------------

function setRootLight(state) {
  const light = document.getElementById("root-light");
  const sw = document.getElementById("root-switch");
  const txt = document.getElementById("root-state-text");
  light.className = "light " + (state === "half" ? "busy" : state);
  if (state === "on") { light.textContent = "ON"; sw.checked = true; txt.textContent = "Root active (su installed & working)"; }
  else if (state === "half") { light.textContent = "INACTIVE"; sw.checked = true; txt.textContent = "su files present but not active — toggle to reactivate"; }
  else if (state === "busy") { light.textContent = "…"; txt.textContent = "Working…"; }
  else { light.textContent = "OFF"; sw.checked = false; txt.textContent = "Root disabled (su removed)"; }
}

async function rootStatus() {
  if (!SELECTED) return;
  try {
    const st = await api("/api/root/status", { serial: SELECTED });
    setRootLight(st.active ? "on" : (st.present_paths.length ? "half" : "off"));
    document.getElementById("sel-badges").innerHTML =
      `<span class="pill ${st.adb_root_supported ? "ok" : "locked"}">${st.build_type}</span>
       <span class="pill off">${st.abi}</span>
       <span class="pill off">SELinux ${st.selinux}</span>`;
    const detail = [
      `adbd user   : ${st.adbd_user}`,
      `adb root ok : ${st.adb_root_supported}`,
      `su present  : ${st.present_paths.join(", ") || "(none)"}`,
      `su exec     : ${st.exec_works ? "WORKS (uid=0)" : "no"}`,
    ];
    if (st.notes && st.notes.length) detail.push("note: " + st.notes.join(" | "));
    document.getElementById("root-detail").textContent = detail.join("\n");
    log(`Root status: ${st.active ? "ACTIVE" : (st.present_paths.length ? "inactive" : "clean")} (${st.build_type})`,
        st.active ? "warn" : "dim");
  } catch (e) { log("status error: " + e.message, "err"); }
}

async function onToggleRoot(checked) {
  if (!SELECTED) { log("Select a running device first.", "warn"); document.getElementById("root-switch").checked = !checked; return; }
  setRootLight("busy");
  const route = checked ? "/api/root/enable" : "/api/root/disable";
  log(`${checked ? "Enabling" : "Disabling"} root on ${SELECTED}…`);
  try {
    const r = await api(route, { serial: SELECTED });
    (r.log || []).forEach((l) => log("  · " + l, "dim"));
    if (r.ok) log(checked ? `ROOT ON — su at ${(r.installed_paths || []).join(", ")}` : `ROOT OFF — removed ${(r.removed_paths || []).join(", ") || "(already clean)"}`, "ok");
    else log("Failed: " + (r.error || JSON.stringify(r.remaining_paths || r)), "err");
  } catch (e) { log("toggle error: " + e.message, "err"); }
  rootStatus();
}

async function rootVerify() {
  if (!SELECTED) { log("Select a running device first.", "warn"); return; }
  log("Running root-detection simulation…");
  try {
    const r = await api("/api/root/verify", { serial: SELECTED });
    const c = r.checks, v = r.verdict;
    document.getElementById("root-detail").textContent = [
      `su files      : ${c.su_files_detected.join(", ") || "(none)"}`,
      `which su      : ${c.which_su}`,
      `su exec uid=0 : ${c.su_exec_uid0}`,
      `root packages : ${c.root_packages.join(", ") || "(none)"}`,
      `build.tags    : ${c["ro.build.tags"]}`,
      `model/hw      : ${c["ro.product.model"]} / ${c["ro.hardware"]}`,
      `--`,
      `root detected     : ${v.root_detected}`,
      `emulator detected : ${v.emulator_detected}`,
      `clean of su       : ${v.clean_of_su}`,
    ].join("\n");
    log(`Verify: root=${v.root_detected} emulator=${v.emulator_detected} clean_su=${v.clean_of_su}`, v.clean_of_su ? "ok" : "warn");
  } catch (e) { log("verify error: " + e.message, "err"); }
}

// ---- feature widgets -------------------------------------------------

async function feature(route, payload, label) {
  if (!SELECTED) { log("Select a running device first.", "warn"); return; }
  payload.serial = SELECTED;
  try {
    const r = await api(route, payload);
    log(`${label}: ${r.detail || (r.ok ? "ok" : "failed")}`, r.ok ? "ok" : "err");
  } catch (e) { log(`${label} error: ${e.message}`, "err"); }
}
function injectGps() {
  feature("/api/feature/gps", {
    lat: parseFloat(document.getElementById("gps-lat").value),
    lon: parseFloat(document.getElementById("gps-lon").value),
  }, "GPS");
}
function setBattery() { feature("/api/feature/battery", { level: parseInt(document.getElementById("bat-level").value, 10), charging: document.getElementById("bat-charging").value === "true" }, "Battery"); }
function sendSms() { feature("/api/feature/sms", { number: document.getElementById("sms-num").value, message: document.getElementById("sms-msg").value }, "SMS"); }
function setNetwork() { feature("/api/feature/network", { profile: document.getElementById("net-profile").value }, "Network"); }
function rotate() { feature("/api/feature/rotate", { rotation: parseInt(document.getElementById("rot").value, 10) }, "Rotate"); }
function setAndroidId() { feature("/api/feature/android_id", { value: document.getElementById("aid").value }, "Android ID"); }
function sendClipboard() { feature("/api/feature/clipboard/set", { text: document.getElementById("clip-text").value }, "Clipboard →device"); }
async function getClipboard() {
  if (!SELECTED) { log("Select a running device first.", "warn"); return; }
  try {
    const r = await api("/api/feature/clipboard/get", { serial: SELECTED });
    if (r.ok) { document.getElementById("clip-text").value = r.text; log(`Clipboard ←device: pulled ${r.text.length} chars`, "ok"); }
    else log(`Clipboard ←device: ${r.detail || "failed"}`, "err");
  } catch (e) { log(`Clipboard error: ${e.message}`, "err"); }
}

// ---- HTTP proxy (Burp) ---------------------------------------------
function renderProxy(st) {
  const el = document.getElementById("proxy-status");
  const tog = document.getElementById("proxy-toggle");
  if (!el) return;
  el.className = "gapps-status";
  if (st && st.on) {
    el.classList.add("ok");
    el.textContent = `✓ Proxy ON · http_proxy=${st.http_proxy}`;
    if (tog) tog.checked = true;
  } else {
    el.classList.add("stub");
    el.textContent = "Proxy OFF";
    if (tog) tog.checked = false;
  }
}
async function refreshProxyStatus() {
  if (!document.getElementById("proxy-status") || !SELECTED) return;
  try { renderProxy(await api("/api/feature/proxy/status", { serial: SELECTED })); }
  catch (e) { /* device may be offline */ }
}
async function toggleProxy(on) {
  if (!SELECTED) { log("Select a running device first.", "warn"); document.getElementById("proxy-toggle").checked = false; return; }
  const dport = parseInt(document.getElementById("proxy-dport").value, 10) || 3333;
  const hport = parseInt(document.getElementById("proxy-hport").value, 10) || 8080;
  const route = on ? "/api/feature/proxy/on" : "/api/feature/proxy/off";
  try {
    const r = await api(route, { serial: SELECTED, device_port: dport, host_port: hport });
    log(`Proxy: ${r.detail || (r.ok ? "ok" : "failed")}`, r.ok ? "ok" : "err");
    renderProxy(r);
  } catch (e) { log(`Proxy error: ${e.message}`, "err"); refreshProxyStatus(); }
}

// ---- Google Play Store (GApps) -------------------------------------
async function refreshGappsStatus() {
  const el = document.getElementById("gapps-status");
  const btn = document.getElementById("gapps-install-btn");
  if (!el || !SELECTED) return;
  el.className = "gapps-status"; el.textContent = "Checking…";
  try {
    const st = await api("/api/gapps/status", { serial: SELECTED });
    if (st.play_store) {
      el.classList.add("ok"); el.textContent = `✓ Play Store installed (v${st.play_store_version})`;
      btn.textContent = "Reinstall"; btn.disabled = false;
    } else {
      el.classList.add("stub");
      el.textContent = st.play_services ? "Play Services present · Play Store missing (stub only)" : "No Google services";
      btn.textContent = "Install Play Store"; btn.disabled = false;
    }
  } catch (e) { el.textContent = "status error"; }
}

async function installPlayStore() {
  if (!SELECTED) { log("Select a running device first.", "warn"); return; }
  const btn = document.getElementById("gapps-install-btn");
  const prog = document.getElementById("gapps-progress");
  if (!confirm("Install the real Play Store? This remounts system, flashes Phonesky, and REBOOTS the device.")) return;
  btn.disabled = true; prog.style.display = "block"; prog.textContent = "Starting…";
  log(`Installing Play Store on ${SELECTED} (will reboot)…`);
  try {
    const r = await api("/api/gapps/install", { serial: SELECTED });
    if (!r.job) { prog.textContent = "failed to start"; btn.disabled = false; return; }
    pollGappsJob(r.job);
  } catch (e) { prog.textContent = "error: " + e.message; btn.disabled = false; }
}

function pollGappsJob(jid) {
  const prog = document.getElementById("gapps-progress");
  const btn = document.getElementById("gapps-install-btn");
  const tick = async () => {
    try {
      const j = await api("/api/job?id=" + jid);
      if (!j) return;
      const last = (j.log || "").trim().split("\n").pop() || "";
      prog.textContent = last;
      if (j.state === "running") { setTimeout(tick, 1500); return; }
      if (j.state === "done") { log("Play Store: installed.", "ok"); }
      else { log("Play Store install failed: " + last, "err"); }
      btn.disabled = false;
      refreshDeviceState();
      refreshGappsStatus();
      setTimeout(() => { prog.style.display = "none"; }, 4000);
    } catch (e) { setTimeout(tick, 2000); }
  };
  tick();
}

// ---- APK install (drag & drop) -------------------------------------
function onApkPicked(files) { installApks(Array.from(files || [])); }

async function installApks(files) {
  if (!SELECTED) { log("Select a running device first.", "warn"); return; }
  const apks = files.filter((f) => /\.(apk|apks|xapk)$/i.test(f.name));
  if (!apks.length) { log("No .apk file in drop.", "warn"); return; }
  for (const f of apks) await uploadApk(f);
}

function uploadApk(file) {
  return new Promise((resolve) => {
    const prog = document.getElementById("apk-progress");
    const fill = document.getElementById("apk-bar-fill");
    const status = document.getElementById("apk-status");
    prog.style.display = "flex";
    fill.style.width = "0%";
    status.textContent = `Uploading ${file.name}…`;
    log(`Installing ${file.name} (${(file.size / 1048576).toFixed(1)} MB) on ${SELECTED}…`);
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/apk/install");
    xhr.setRequestHeader("X-Serial", SELECTED);
    xhr.setRequestHeader("X-Filename", file.name);
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) {
        const pct = Math.round((e.loaded / e.total) * 100);
        fill.style.width = pct + "%";
        status.textContent = pct < 100 ? `Uploading ${file.name}… ${pct}%` : `Installing ${file.name}…`;
      }
    };
    xhr.onload = () => {
      let r = {};
      try { r = JSON.parse(xhr.responseText); } catch (e) {}
      if (r.ok) { fill.style.width = "100%"; status.textContent = `✓ ${file.name} installed`; log(`APK: ${file.name} installed`, "ok"); }
      else { status.textContent = `✗ ${file.name}: ${r.detail || "failed"}`; log(`APK ${file.name}: ${r.detail || "install failed"}`, "err"); }
      setTimeout(() => { prog.style.display = "none"; }, 2500);
      resolve();
    };
    xhr.onerror = () => { status.textContent = `✗ upload error`; log(`APK ${file.name}: upload error`, "err"); resolve(); };
    xhr.send(file);
  });
}

function initApkDrop() {
  const dz = document.getElementById("apk-drop");
  const dash = document.getElementById("device-dash");
  if (!dz || !dash) return;
  const stop = (e) => { e.preventDefault(); e.stopPropagation(); };
  ["dragenter", "dragover"].forEach((ev) =>
    dz.addEventListener(ev, (e) => { stop(e); dz.classList.add("drag"); }));
  ["dragleave", "drop"].forEach((ev) =>
    dz.addEventListener(ev, (e) => { stop(e); dz.classList.remove("drag"); }));
  dz.addEventListener("drop", (e) => installApks(Array.from(e.dataTransfer.files)));
  // Also accept a drop anywhere on the dashboard.
  ["dragover", "drop"].forEach((ev) => dash.addEventListener(ev, (e) => e.preventDefault()));
  dash.addEventListener("drop", (e) => {
    if (e.target.closest("#apk-drop")) return; // handled above
    if (e.dataTransfer && e.dataTransfer.files.length) installApks(Array.from(e.dataTransfer.files));
  });
}

// ---- Burp CA cert --------------------------------------------------
function renderCa(st) {
  const el = document.getElementById("ca-status");
  const rm = document.getElementById("ca-remove-btn");
  if (!el) return;
  el.className = "gapps-status";
  if (st && st.ca_on) {
    el.classList.add("ok");
    el.textContent = st.ca_permanent
      ? `✓ CA trusted — permanent (${st.ca_hash}.0, survives reboot)`
      : `✓ CA trusted — this boot only (${st.ca_hash}.0)`;
    if (rm) rm.style.display = "";
  } else {
    el.classList.add("stub");
    el.textContent = "No Burp CA in system store";
    if (rm) rm.style.display = "none";
  }
}
async function refreshCaStatus() {
  if (!document.getElementById("ca-status") || !SELECTED) return;
  try { renderCa(await api("/api/ca/status", { serial: SELECTED })); } catch (e) {}
}
function onCaPicked(files) { installCa(Array.from(files || [])[0]); }
function installCa(file) {
  if (!SELECTED) { log("Select a running device first.", "warn"); return; }
  if (!file) return;
  const prog = document.getElementById("ca-progress");
  prog.style.display = "block";
  prog.textContent = `Installing ${file.name}…`;
  log(`Installing Burp CA ${file.name} on ${SELECTED}…`);
  const xhr = new XMLHttpRequest();
  xhr.open("POST", "/api/ca/install");
  xhr.setRequestHeader("X-Serial", SELECTED);
  xhr.setRequestHeader("X-Filename", file.name);
  xhr.setRequestHeader("Content-Type", "application/octet-stream");
  xhr.onload = () => {
    let r = {};
    try { r = JSON.parse(xhr.responseText); } catch (e) {}
    prog.textContent = r.detail || (r.ok ? "installed" : "failed");
    log(`Burp CA: ${r.detail || (r.ok ? "installed" : "failed")}`, r.ok ? "ok" : "err");
    renderCa(r);
    setTimeout(() => { prog.style.display = "none"; }, 6000);
  };
  xhr.onerror = () => { prog.textContent = "upload error"; log("Burp CA: upload error", "err"); };
  xhr.send(file);
}
async function removeCa() {
  if (!SELECTED) return;
  if (!confirm("Remove the Burp CA from the system trust store?")) return;
  try {
    const r = await api("/api/ca/remove", { serial: SELECTED });
    log(`Burp CA: ${r.detail || (r.ok ? "removed" : "failed")}`, r.ok ? "ok" : "err");
    renderCa(r);
  } catch (e) { log(`Burp CA remove error: ${e.message}`, "err"); }
}
function initCaDrop() {
  const dz = document.getElementById("ca-drop");
  if (!dz) return;
  const stop = (e) => { e.preventDefault(); e.stopPropagation(); };
  ["dragenter", "dragover"].forEach((ev) => dz.addEventListener(ev, (e) => { stop(e); dz.classList.add("drag"); }));
  ["dragleave", "drop"].forEach((ev) => dz.addEventListener(ev, (e) => { stop(e); dz.classList.remove("drag"); }));
  dz.addEventListener("drop", (e) => { if (e.dataTransfer && e.dataTransfer.files.length) installCa(e.dataTransfer.files[0]); });
}

function applyDisplay() {
  if (!SELECTED) { log("Select a running device first.", "warn"); return; }
  const spec = document.getElementById("disp-size").value.toLowerCase();
  const dpi = parseInt(document.getElementById("disp-dpi").value, 10);
  if (spec.includes("x")) { const [w, h] = spec.split("x"); feature("/api/display/size", { width: parseInt(w, 10), height: parseInt(h, 10) }, "Resolution"); }
  if (dpi) feature("/api/display/density", { dpi }, "Density");
}
function resetDisplay() { feature("/api/display/reset", {}, "Display reset"); }

// ---- download image --------------------------------------------------

async function fetchRemoteImages() {
  const sel = document.getElementById("remote-image");
  sel.innerHTML = '<option value="">fetching…</option>';
  try {
    const r = await api("/api/remote-images");
    sel.innerHTML = r.images.map((i) => `<option value="${i}">${i.replace("system-images;", "")}</option>`).join("");
    log(`Found ${r.images.length} downloadable arm64 images.`, "dim");
  } catch (e) { sel.innerHTML = '<option value="">error</option>'; log("fetch error: " + e.message, "err"); }
}

async function installImage() {
  const pkg = document.getElementById("remote-image").value;
  if (!pkg) { log("Pick an image (Fetch first).", "warn"); return; }
  log(`Starting download: ${pkg} …`);
  document.getElementById("job-progress").textContent = "starting…";
  try {
    const r = await api("/api/image/install", { image: pkg });
    if (r.job) pollJob(r.job);
  } catch (e) { log("download failed: " + e.message, "err"); }
}

async function pollJob(jid) {
  try {
    const j = await api("/api/job?id=" + jid);
    const tail = (j.log || "").trim().split("\n").pop() || "";
    document.getElementById("job-progress").textContent = tail.slice(0, 120);
    if (j.state === "running") { setTimeout(() => pollJob(jid), 2500); }
    else if (j.state === "done") { log(`Download complete (${j.label}).`, "ok"); document.getElementById("job-progress").textContent = "✓ done"; refreshAll(); }
    else { log(`Download failed (${j.label}): ${tail}`, "err"); }
  } catch (e) { log("job poll error: " + e.message, "err"); }
}

// ---- hardware settings (modal; works whether device is on or off) ----

let SETTINGS_AVD = null;

function openSettings(name) {
  SETTINGS_AVD = name;
  document.getElementById("settings-avd-name").textContent = name;
  document.getElementById("settings-body").innerHTML = '<div class="list-empty">loading…</div>';
  document.getElementById("modal-settings").style.display = "grid";
  loadConfig();
}
function closeSettings() { document.getElementById("modal-settings").style.display = "none"; }

function fieldHtml(key, meta) {
  const unit = meta.unit ? ` <span class="unit">${meta.unit}</span>` : "";
  let control;
  if (meta.type === "choice") {
    const opts = (meta.choices || []).map((c) => `<option value="${escapeHtml(c)}"${c === meta.value ? " selected" : ""}>${escapeHtml(c)}</option>`).join("");
    control = `<select data-key="${key}">${opts}</select>`;
  } else {
    const t = meta.type === "int" ? "number" : "text";
    const ph = meta.placeholder ? ` placeholder="${escapeHtml(meta.placeholder)}"` : "";
    control = `<input type="${t}" data-key="${key}" value="${escapeHtml(meta.value)}"${ph} />`;
  }
  return `<div class="field"><label>${meta.label}${unit}</label>${control}</div>`;
}

async function loadConfig() {
  const avd = SETTINGS_AVD;
  if (!avd) return;
  const body = document.getElementById("settings-body");
  body.innerHTML = "";
  try {
    const d = await api("/api/config?avd=" + encodeURIComponent(avd));
    const groups = {};
    Object.entries(d.profile).forEach(([k, m]) => { (groups[m.group] = groups[m.group] || []).push([k, m]); });
    const order = [...GROUP_ORDER, ...Object.keys(groups).filter((g) => !GROUP_ORDER.includes(g))];
    order.forEach((g) => {
      if (!groups[g]) return;
      const sec = document.createElement("div");
      sec.className = "settings-group";
      sec.innerHTML = `<div class="group-title">${g}</div><div class="settings-grid">${groups[g].map(([k, m]) => fieldHtml(k, m)).join("")}</div>`;
      body.appendChild(sec);
    });
    log(`Loaded hardware settings for ${avd}`, "dim");
  } catch (e) { log("config load error: " + e.message, "err"); }
}

async function saveConfig() {
  const avd = SETTINGS_AVD;
  if (!avd) return;
  const updates = {};
  document.querySelectorAll("#settings-body [data-key]").forEach((el) => { updates[el.getAttribute("data-key")] = el.value; });
  try {
    const r = await api("/api/config/set", { avd, updates });
    if (r.ok) { log(`Saved ${Object.keys(updates).length} settings for ${avd}. ${r.note}`, "ok"); closeSettings(); }
    else log("save failed: " + r.error, "err");
  } catch (e) { log("save error: " + e.message, "err"); }
}

// ---- boot ------------------------------------------------------------

refreshAll();
initApkDrop();
initCaDrop();
setInterval(refreshDeviceState, 8000);
log("DroidLab ready. Launch a device, then click Control.", "dim");
