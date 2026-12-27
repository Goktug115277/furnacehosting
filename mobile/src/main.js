import { I18N } from "./i18n.js";
import { ICONS } from "./icons.js";
import {
  hapticTap,
  hapticNotify,
  syncNativeStatusBar,
  hideSplashSafe,
  copyToClipboard,
  nativeShare,
  bindAndroidBack
} from "./native.js";
import {
  auth,
  db,
  onAuthStateChanged,
  signInWithEmailAndPassword,
  createUserWithEmailAndPassword,
  signOut,
  ref,
  get,
  set,
  remove,
  onValue,
  off,
  getHeartbeatAgeMs,
  isHostOnline,
  sendRemoteCommand
} from "./firebase.js";

let currentLang = localStorage.getItem("fh_m_lang") === "tr" ? "tr" : "en";
let currentTheme = localStorage.getItem("fh_m_theme") || "black";
let authMode = "in";
let currentUser = null;
let userServers = {};
let shareMetas = {};
let shareListeners = {};
let userServersRef = null;
let activeCode = null;
let activeTab = "overview";
let activeMoreSub = "files";
let hybridStoreMode = "mod";
let fmPath = "";
let fmEditingRel = null;
let lastConsoleTxt = "";
let consoleStick = true;
let storeLoadedCode = null;
let uploadingJar = false;
let confirmResolver = null;
let toastTimer = null;

function T(key) {
  const dict = I18N[currentLang] || I18N.en;
  return dict[key] !== undefined ? dict[key] : (I18N.en[key] || key);
}

function esc(v) {
  return String(v == null ? "" : v)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function toast(msg, kind = "info") {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.className = "toast show" + (kind === "ok" ? " ok" : kind === "err" ? " err" : "");
  if (kind === "ok") hapticNotify(true);
  else if (kind === "err") hapticNotify(false);
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 2600);
}

function openSheet(id) {
  hapticTap(false);
  document.getElementById(id).classList.add("open");
}

function closeSheet(id) {
  document.getElementById(id).classList.remove("open");
}

function askConfirm(title, message) {
  return new Promise((resolve) => {
    confirmResolver = resolve;
    document.getElementById("confirmTitle").textContent = title;
    document.getElementById("confirmMsg").textContent = message;
    openSheet("sheetConfirm");
  });
}

function resolveConfirm(val) {
  closeSheet("sheetConfirm");
  if (confirmResolver) {
    const fn = confirmResolver;
    confirmResolver = null;
    fn(val);
  }
}

function mountIcons() {
  document.getElementById("btnOpenSettings").innerHTML = ICONS.settings;
  document.getElementById("fabPlusIcon").innerHTML = ICONS.plus;
  document.getElementById("btnDetailBack").innerHTML = ICONS.back;
  document.getElementById("btnDetailCopy").innerHTML = ICONS.copy;
  document.getElementById("btnConSend").innerHTML = ICONS.send;
  document.getElementById("btnStoreGo").innerHTML = ICONS.search;
  renderLocalizedButtons();
}

function renderLocalizedButtons() {
  document.getElementById("btnHeroCopy").innerHTML = ICONS.copy + "<span>" + esc(T("copyIp")) + "</span>";
  document.getElementById("btnHeroShare").innerHTML = ICONS.share + "<span>" + esc(T("shareIp")) + "</span>";
  document.getElementById("btnStart").innerHTML = ICONS.play + "<span>" + esc(T("start")) + "</span>";
  document.getElementById("btnStop").innerHTML = ICONS.stop + "<span>" + esc(T("stop")) + "</span>";
  document.getElementById("btnRestart").innerHTML = ICONS.restart + "<span>" + esc(T("restart")) + "</span>";
  document.getElementById("btnKill").innerHTML = ICONS.kill + "<span>" + esc(T("kill")) + "</span>";
  document.getElementById("navOverview").innerHTML = ICONS.gauge + "<span>" + esc(T("tabHome")) + "</span>";
  document.getElementById("navConsole").innerHTML = ICONS.terminal + "<span>" + esc(T("tabConsole")) + "</span>";
  document.getElementById("navPlayers").innerHTML = ICONS.users + "<span>" + esc(T("tabPlayers")) + "</span>";
  document.getElementById("navStore").innerHTML = ICONS.store + "<span>" + esc(T("tabStore")) + "</span>";
  document.getElementById("navMore").innerHTML = ICONS.sliders + "<span>" + esc(T("tabMore")) + "</span>";
}

function applyTheme(theme) {
  const valid = ["black", "gray", "blue", "white", "oled"];
  currentTheme = valid.includes(theme) ? theme : "black";
  localStorage.setItem("fh_m_theme", currentTheme);
  document.body.className = "theme-" + currentTheme;
  document.getElementById("themeSelect").value = currentTheme;
  syncNativeStatusBar(currentTheme);
}

function applyLang(lang) {
  currentLang = lang === "tr" ? "tr" : "en";
  localStorage.setItem("fh_m_lang", currentLang);
  document.documentElement.lang = currentLang;
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const k = el.getAttribute("data-i18n");
    if (I18N[currentLang][k] !== undefined) el.textContent = I18N[currentLang][k];
  });
  document.querySelectorAll("[data-i18n-ph]").forEach((el) => {
    const k = el.getAttribute("data-i18n-ph");
    if (I18N[currentLang][k] !== undefined) el.placeholder = I18N[currentLang][k];
  });
  document.getElementById("langEnBtn").classList.toggle("active", currentLang === "en");
  document.getElementById("langTrBtn").classList.toggle("active", currentLang === "tr");
  updateAuthTabs();
  renderLocalizedButtons();
  renderServersList();
  if (activeCode) renderDetail();
}

function updateAuthTabs() {
  document.getElementById("authTabIn").classList.toggle("active", authMode === "in");
  document.getElementById("authTabUp").classList.toggle("active", authMode === "up");
  document.getElementById("authSubmitBtn").textContent = authMode === "in" ? T("signIn") : T("createAccount");
  document.getElementById("authPass").autocomplete = authMode === "in" ? "current-password" : "new-password";
}

function effStatus(meta) {
  if (!isHostOnline(meta)) return "host_offline";
  return String((meta && meta.status) || "offline").toLowerCase();
}

function statusPill(st) {
  if (st === "running") return { cls: "pill-running", txt: T("running") };
  if (st === "starting") return { cls: "pill-starting", txt: T("starting") };
  if (st === "crashed") return { cls: "pill-crashed", txt: T("crashed") };
  if (st === "host_offline") return { cls: "pill-offline", txt: T("hostOffline") };
  return { cls: "pill-offline", txt: T("offline") };
}

function clearListeners() {
  if (userServersRef) {
    off(userServersRef);
    userServersRef = null;
  }
  Object.keys(shareListeners).forEach((c) => off(shareListeners[c]));
  shareListeners = {};
  userServers = {};
  shareMetas = {};
}

function syncMetaListeners() {
  const wanted = new Set(Object.keys(userServers || {}));
  Object.keys(shareListeners).forEach((c) => {
    if (!wanted.has(c)) {
      off(shareListeners[c]);
      delete shareListeners[c];
      delete shareMetas[c];
    }
  });
  wanted.forEach((c) => {
    if (!shareListeners[c]) {
      const mRef = ref(db, "shares/" + c + "/meta");
      shareListeners[c] = mRef;
      onValue(mRef, (snap) => {
        shareMetas[c] = snap.exists() ? snap.val() : null;
        renderServersList();
        if (activeCode === c) renderDetail();
      });
    }
  });
}

function renderServersList() {
  const box = document.getElementById("serversList");
  const empty = document.getElementById("serversEmpty");
  const codes = Object.keys(userServers || {}).sort((a, b) => {
    return Number((userServers[b] && userServers[b].addedAt) || 0) - Number((userServers[a] && userServers[a].addedAt) || 0);
  });
  if (codes.length === 0) {
    box.innerHTML = "";
    empty.classList.remove("hidden");
    return;
  }
  empty.classList.add("hidden");
  box.innerHTML = codes.map((code) => {
    const saved = userServers[code] || {};
    const meta = shareMetas[code];
    const title = saved.customName || (meta && meta.serverName) || ("Server #" + code);
    const hostOn = isHostOnline(meta);
    const st = effStatus(meta);
    const pill = statusPill(st);
    const addr = (meta && meta.address) || "-";
    const pNow = (hostOn && st === "running") ? Number(meta.playersOnline || 0) : 0;
    const pMax = meta ? Number(meta.maxPlayers || 20) : 20;
    const ramMb = (hostOn && (st === "running" || st === "starting")) ? Math.round(Number(meta.ramMb || 0)) : 0;
    const ramMax = meta ? Number(meta.ramMaxGb || 4) : 4;
    const ver = meta ? ((meta.software || "Paper") + (meta.version ? " " + meta.version : "")) : "-";
    return `
      <div class="srv-card" data-open-srv="${esc(code)}">
        <div class="srv-card-top">
          <div style="min-width:0;">
            <div class="srv-card-name">${esc(title)}</div>
            <div class="srv-card-ip mono">${esc(addr)}</div>
          </div>
          <span class="pill ${pill.cls}"><span class="pill-dot"></span>${esc(pill.txt)}</span>
        </div>
        ${meta ? `
          <div class="srv-card-stats">
            <span class="meta-chip">${esc(ver)}</span>
            <span class="meta-chip mono">${pNow}/${pMax}</span>
            <span class="meta-chip mono">${ramMb} MB / ${ramMax} GB</span>
          </div>
        ` : `<div class="alert-strip" style="margin-bottom:10px;">${esc(T("codeRevoked"))}</div>`}
        <div class="srv-card-foot">
          <span class="mono" style="font-size:11.5px; color:var(--muted);">#${esc(code)}</span>
          <div style="display:flex; gap:8px;">
            <button type="button" class="btn btn-surface btn-sm" data-copy-srv="${esc(addr)}">${ICONS.copy}</button>
            <button type="button" class="btn btn-red-soft btn-sm" data-del-srv="${esc(code)}">${ICONS.trash}</button>
          </div>
        </div>
      </div>
    `;
  }).join("");
}

function openServer(code) {
  if (!shareMetas[code]) {
    toast(T("codeRevoked"), "err");
    return;
  }
  hapticTap(false);
  activeCode = code;
  activeTab = "overview";
  fmPath = "";
  fmEditingRel = null;
  lastConsoleTxt = "";
  consoleStick = true;
  document.getElementById("screenDetail").classList.remove("slide-out");
  switchTab("overview");
  renderDetail();
}

function closeServer() {
  hapticTap(false);
  activeCode = null;
  document.getElementById("fileEditor").classList.remove("open");
  document.getElementById("screenDetail").classList.add("slide-out");
  renderServersList();
}

function getEffectiveContentMode(meta) {
  const m = String((meta && meta.contentMode) || "plugin").toLowerCase();
  if (m === "mod") return "mod";
  if (m === "hybrid") return hybridStoreMode === "plugin" ? "plugin" : "mod";
  return "plugin";
}

function switchTab(tab) {
  const meta = activeCode ? shareMetas[activeCode] : null;
  const perms = (meta && meta.permissions) || {};
  if ((tab === "console" || tab === "players") && !perms.console) {
    toast(T("noPermSection"), "err");
    return;
  }
  if (tab === "store" && !perms.settings) {
    toast(T("noPermSection"), "err");
    return;
  }
  if (tab === "more" && !(perms.files || perms.settings)) {
    toast(T("noPermSection"), "err");
    return;
  }
  activeTab = tab;
  document.querySelectorAll("#bottomNav .tab-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tab);
  });
  document.getElementById("paneOverview").classList.toggle("hidden", tab !== "overview");
  document.getElementById("paneConsole").classList.toggle("hidden", tab !== "console");
  document.getElementById("panePlayers").classList.toggle("hidden", tab !== "players");
  document.getElementById("paneStore").classList.toggle("hidden", tab !== "store");
  document.getElementById("paneMore").classList.toggle("hidden", tab !== "more");
  document.getElementById("detailScroll").scrollTop = 0;

  if (!activeCode || !isHostOnline(meta)) return;
  if (tab === "players") loadPlayers();
  else if (tab === "store") {
    syncStoreHeader(meta);
    loadInstalled();
    if (storeLoadedCode !== activeCode) searchStore("");
  } else if (tab === "more") {
    syncMoreSubPerm(perms);
    loadMoreSub();
  }
}

function syncMoreSubPerm(perms) {
  const hasFiles = !!perms.files;
  const hasSettings = !!perms.settings;
  const hasBackups = hasFiles || hasSettings;
  document.getElementById("segSubFiles").classList.toggle("hidden", !hasFiles);
  document.getElementById("segSubBackups").classList.toggle("hidden", !hasBackups);
  document.getElementById("segSubProps").classList.toggle("hidden", !hasSettings);
  if (activeMoreSub === "files" && !hasFiles) activeMoreSub = hasBackups ? "backups" : "props";
  if (activeMoreSub === "props" && !hasSettings) activeMoreSub = hasFiles ? "files" : "backups";
  document.querySelectorAll("#moreSeg .seg-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.sub === activeMoreSub);
  });
  document.getElementById("subPaneFiles").classList.toggle("hidden", activeMoreSub !== "files");
  document.getElementById("subPaneBackups").classList.toggle("hidden", activeMoreSub !== "backups");
  document.getElementById("subPaneProps").classList.toggle("hidden", activeMoreSub !== "props");
}

function loadMoreSub() {
  if (!activeCode) return;
  if (activeMoreSub === "files") loadFiles(fmPath);
  else if (activeMoreSub === "backups") loadBackups();
  else if (activeMoreSub === "props") loadProps();
}

function drawSpark(id, vals, maxVal, stroke, fill) {
  const c = document.getElementById(id);
  if (!c) return;
  const dpr = window.devicePixelRatio || 1;
  const rect = c.getBoundingClientRect();
  const w = Math.max(120, Math.floor(rect.width || 280));
  const h = 76;
  if (c.width !== w * dpr || c.height !== h * dpr) {
    c.width = w * dpr;
    c.height = h * dpr;
  }
  const ctx = c.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  ctx.strokeStyle = "rgba(148,163,184,0.12)";
  ctx.lineWidth = 1;
  for (let i = 1; i <= 2; i++) {
    const y = (h / 3) * i;
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(w, y);
    ctx.stroke();
  }
  if (!vals || vals.length === 0) return;
  const pts = vals.length === 1 ? [vals[0], vals[0]] : vals;
  const safeMax = Math.max(1, maxVal);
  const step = w / (pts.length - 1);
  ctx.beginPath();
  pts.forEach((v, i) => {
    const x = i * step;
    const y = h - (Math.max(0, Math.min(safeMax, Number(v) || 0)) / safeMax) * (h - 10) - 5;
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.strokeStyle = stroke;
  ctx.lineWidth = 2.2;
  ctx.stroke();
  ctx.lineTo(w, h);
  ctx.lineTo(0, h);
  ctx.closePath();
  ctx.fillStyle = fill;
  ctx.fill();
}

function renderDetail() {
  if (!activeCode) return;
  const saved = userServers[activeCode] || {};
  const meta = shareMetas[activeCode];
  if (!meta) {
    closeServer();
    toast(T("codeRevoked"), "err");
    return;
  }
  const hostOn = isHostOnline(meta);
  const st = effStatus(meta);
  const pill = statusPill(st);
  const live = hostOn && (st === "running" || st === "starting");
  const perms = meta.permissions || {};

  document.getElementById("detailTitle").textContent = saved.customName || meta.serverName || ("Server #" + activeCode);
  document.getElementById("detailSubHost").innerHTML = `<span style="width:7px;height:7px;border-radius:50%;background:${hostOn ? "#4ade80" : "#64748b"};display:inline-block;"></span><span>${esc(hostOn ? T("hostOnline") : T("hostOffline"))}</span>`;
  document.getElementById("detIpText").textContent = meta.address || "-";

  const pEl = document.getElementById("detStatusPill");
  pEl.className = "pill " + pill.cls;
  document.getElementById("detStatusTxt").textContent = pill.txt;

  const age = Math.floor(getHeartbeatAgeMs(meta) / 1000);
  document.getElementById("detSyncAge").textContent = hostOn
    ? (age <= 2 ? T("justNow") : T("secAgo").replace("{s}", String(age)))
    : (Number.isFinite(age) ? T("offAgo").replace("{s}", String(age)) : T("hostOffline"));

  const warn = document.getElementById("detailHostWarn");
  warn.textContent = T("hostOfflineNote");
  warn.classList.toggle("hidden", hostOn);

  document.getElementById("navConsole").classList.toggle("hidden", !perms.console);
  document.getElementById("navPlayers").classList.toggle("hidden", !perms.console);
  document.getElementById("navStore").classList.toggle("hidden", !perms.settings);
  document.getElementById("navMore").classList.toggle("hidden", !(perms.files || perms.settings));

  const cpu = live ? Number(meta.cpu || 0) : 0;
  const ramMb = live ? Number(meta.ramMb || 0) : 0;
  const ramMaxGb = Number(meta.ramMaxGb || 4);
  const ramMaxMb = Math.max(1024, ramMaxGb * 1024);
  const tps = (hostOn && st === "running") ? Number(meta.tps || 0) : 0;
  const mspt = (hostOn && st === "running") ? Number(meta.mspt || 0) : 0;
  const pNow = (hostOn && st === "running") ? Number(meta.playersOnline || 0) : 0;
  const pMax = Number(meta.maxPlayers || 20);

  document.getElementById("kpiCpu").textContent = cpu.toFixed(1) + "%";
  document.getElementById("barCpu").style.width = Math.min(100, cpu) + "%";
  document.getElementById("kpiRam").textContent = Math.round(ramMb) + " MB";
  document.getElementById("kpiRamMax").textContent = "/ " + ramMaxGb + " GB";
  document.getElementById("barRam").style.width = Math.min(100, (ramMb / ramMaxMb) * 100) + "%";
  document.getElementById("kpiTps").textContent = tps > 0 ? tps.toFixed(1) : "--";
  document.getElementById("kpiMspt").textContent = tps > 0 ? Math.round(mspt) + " mspt" : "-- mspt";
  document.getElementById("kpiPlayers").textContent = pNow + " / " + pMax;
  document.getElementById("kpiSoftware").textContent = (meta.software || "Paper") + (meta.version ? " " + meta.version : "");

  const tun = hostOn ? String(meta.tunnelStatus || "offline").toLowerCase() : "offline";
  const tunEl = document.getElementById("detTunnelBadge");
  tunEl.textContent = tun === "connected" ? T("tunnelOn") : tun === "starting" ? T("tunnelStart") : T("tunnelOff");
  tunEl.style.color = tun === "connected" ? "#4ade80" : tun === "starting" ? "#facc15" : "var(--muted)";

  document.getElementById("lblChCpu").textContent = cpu.toFixed(1) + "%";
  document.getElementById("lblChRam").textContent = Math.round(ramMb) + " MB";
  document.getElementById("lblChTps").textContent = tps > 0 ? tps.toFixed(1) : "--";

  const hist = live && Array.isArray(meta.metricsHistory) ? meta.metricsHistory : [];
  drawSpark("chCpu", hist.length ? hist.map((x) => x.cpu) : (live ? [cpu] : []), 100, "#38bdf8", "rgba(56,189,248,0.16)");
  drawSpark("chRam", hist.length ? hist.map((x) => x.ramMb) : (live ? [ramMb] : []), ramMaxMb, "#a855f7", "rgba(168,85,247,0.18)");
  drawSpark("chTps", hist.length ? hist.map((x) => x.tps) : (live ? [tps] : []), 20, "#22c55e", "rgba(34,197,94,0.16)");

  const pWrap = document.getElementById("powerWrap");
  const noP = document.getElementById("noPowerMsg");
  pWrap.classList.toggle("hidden", !perms.power);
  noP.classList.toggle("hidden", !!perms.power);
  if (perms.power) {
    document.getElementById("btnStart").disabled = !hostOn || live;
    document.getElementById("btnStop").disabled = !hostOn || !live;
    document.getElementById("btnRestart").disabled = !hostOn || !live;
    document.getElementById("btnKill").disabled = !hostOn || !live;
  }

  document.getElementById("detPlayersRatio").textContent = pNow + "/" + pMax;
  const names = (hostOn && st === "running" && Array.isArray(meta.onlinePlayerNames)) ? meta.onlinePlayerNames : [];
  const chips = document.getElementById("detOnlineChips");
  chips.innerHTML = names.length
    ? names.map((n) => `<span class="pill pill-running" style="text-transform:none;">${esc(n)}</span>`).join("")
    : `<span style="font-size:13px; color:var(--muted);">${esc(T("noPlayersOnline"))}</span>`;

  if (perms.console) {
    const lines = Array.isArray(meta.consoleLines) ? meta.consoleLines : [];
    const txt = lines.length ? lines.join("\n") : T("consoleEmpty");
    if (txt !== lastConsoleTxt) {
      const box = document.getElementById("consoleOutput");
      const near = (box.scrollHeight - box.scrollTop - box.clientHeight) <= 44;
      box.textContent = txt;
      lastConsoleTxt = txt;
      if (consoleStick && near) box.scrollTop = box.scrollHeight;
    }
    document.getElementById("consoleInput").disabled = !hostOn;
    document.getElementById("btnConSend").disabled = !hostOn;
  }

  if (perms.settings) {
    syncStoreHeader(meta);
  }
}

function syncStoreHeader(meta) {
  const rawMode = String((meta && meta.contentMode) || "plugin").toLowerCase();
  const mode = getEffectiveContentMode(meta);
  const isMod = mode === "mod";
  const hostOn = isHostOnline(meta);

  document.getElementById("hybridSeg").classList.toggle("hidden", rawMode !== "hybrid");
  document.getElementById("segModeMod").classList.toggle("active", isMod);
  document.getElementById("segModePlug").classList.toggle("active", !isMod);

  document.getElementById("storeHeading").textContent = isMod ? T("modStore") : T("pluginStore");
  document.getElementById("installedHeading").textContent = isMod ? T("installedMods") : T("installedPlugins");
  document.getElementById("uploadJarHint").textContent = isMod ? T("uploadJarSubMods") : T("uploadJarSubPlugins");
  document.getElementById("storeCoreBadge").textContent = (meta.software || "Paper") + " " + (meta.version || "");

  const tagsEl = document.getElementById("storeTags");
  const list = isMod
    ? ["Fabric API", "Lithium", "FerriteCore", "Simple Voice Chat", "Spark", "Create", "JEI"]
    : ["EssentialsX", "LuckPerms", "WorldEdit", "Vault", "ViaVersion", "Simple Voice Chat", "Spark"];
  const key = isMod ? "mod" : "plugin";
  if (tagsEl.dataset.mode !== key) {
    tagsEl.dataset.mode = key;
    tagsEl.innerHTML = list.map((n) => `<button type="button" class="chip-btn" data-stag="${esc(n)}">${esc(n)}</button>`).join("");
  }

  const br = (meta && meta.bedrock) || {};
  const bBadge = document.getElementById("bedrockBadge");
  const bInst = document.getElementById("btnBedrockInstall");
  const bRem = document.getElementById("btnBedrockRemove");
  if (!br.supported) {
    bBadge.className = "pill pill-offline";
    bBadge.textContent = T("bedrockUnsupported");
    bInst.classList.add("hidden");
    bRem.classList.add("hidden");
  } else if (br.installed) {
    bBadge.className = "pill pill-running";
    bBadge.textContent = T("bedrockOn");
    bInst.classList.add("hidden");
    bRem.classList.remove("hidden");
    bRem.disabled = !hostOn;
  } else {
    bBadge.className = "pill pill-offline";
    bBadge.textContent = T("bedrockOff");
    bInst.classList.remove("hidden");
    bInst.disabled = !hostOn;
    bRem.classList.add("hidden");
  }
}

async function rpc(payload, timeoutMs = 20000) {
  if (!activeCode) throw new Error("No server");
  return sendRemoteCommand(activeCode, currentUser, shareMetas[activeCode], payload, timeoutMs, T("hostOfflineNote"), T("cmdTimeout"));
}

async function doPower(action) {
  hapticTap(true);
  ["btnStart", "btnStop", "btnRestart", "btnKill"].forEach((id) => {
    document.getElementById(id).disabled = true;
  });
  try {
    const res = await rpc({ action });
    if (res && res.success) toast(T("cmdDone"), "ok");
    else toast((res && res.error) || "Error", "err");
  } catch (e) {
    toast(e.message || String(e), "err");
  } finally {
    renderDetail();
  }
}

async function sendConsole(cmd) {
  const clean = String(cmd || "").trim();
  if (!clean) return;
  hapticTap(false);
  try {
    const res = await rpc({ action: "console_cmd", command: clean });
    if (res && res.success) {
      document.getElementById("consoleInput").value = "";
      toast(T("cmdDone"), "ok");
    } else {
      toast((res && res.error) || "Failed", "err");
    }
  } catch (e) {
    toast(e.message || String(e), "err");
  }
}

async function loadPlayers() {
  const box = document.getElementById("playersListBox");
  box.innerHTML = `<div class="card" style="color:var(--muted); text-align:center;">${esc(T("loading"))}</div>`;
  try {
    const res = await rpc({ action: "get_players" });
    const list = (res && Array.isArray(res.players)) ? res.players : [];
    if (!list.length) {
      box.innerHTML = `<div class="card" style="color:var(--muted); text-align:center;">${esc(T("noPlayersYet"))}</div>`;
      return;
    }
    box.innerHTML = list.map((p) => {
      const n = esc(p.name || "");
      return `
        <div class="list-row" data-pcard="${n}" data-pop="${p.is_op ? "1" : "0"}" data-pwl="${p.is_whitelisted ? "1" : "0"}" data-pban="${p.is_banned ? "1" : "0"}" data-pon="${p.online ? "1" : "0"}">
          <div class="list-row-left">
            <span class="pill-dot" style="color:${p.online ? "#4ade80" : "#64748b"};"></span>
            <div style="min-width:0;">
              <div class="row-title mono">${n}</div>
              <div style="display:flex; gap:5px; margin-top:4px; flex-wrap:wrap;">
                ${p.is_op ? '<span class="badge-sm badge-op">OP</span>' : ""}
                ${p.is_whitelisted ? '<span class="badge-sm badge-wl">WHITELIST</span>' : ""}
                ${p.is_banned ? '<span class="badge-sm badge-ban">BANNED</span>' : ""}
              </div>
            </div>
          </div>
          <span style="color:var(--muted);">${ICONS.chevron}</span>
        </div>
      `;
    }).join("");
  } catch (e) {
    box.innerHTML = `<div class="alert-strip alert-err">${esc(e.message || String(e))}</div>`;
  }
}

function openPlayerSheet(name, isOp, isWl, isBan, isOn) {
  document.getElementById("sheetPlayerName").textContent = name;
  const wrap = document.getElementById("sheetPlayerBtns");
  const btns = [
    { act: isOp ? "deop_player" : "op_player", cls: "btn-surface", lbl: isOp ? T("deop") : T("op") },
    { act: isWl ? "whitelist_remove" : "whitelist_add", cls: "btn-surface", lbl: isWl ? T("wlRem") : T("wlAdd") }
  ];
  if (isOn) btns.push({ act: "kick_player", cls: "btn-amber", lbl: T("kick") });
  btns.push({ act: isBan ? "pardon_player" : "ban_player", cls: isBan ? "btn-green" : "btn-red", lbl: isBan ? T("pardon") : T("ban") });
  wrap.innerHTML = btns.map((b) => `<button type="button" class="btn ${b.cls}" data-sheet-pact="${b.act}" data-sheet-pname="${esc(name)}">${esc(b.lbl)}</button>`).join("");
  openSheet("sheetPlayer");
}

async function runPlayerAction(action, player) {
  const clean = String(player || "").trim();
  if (!clean) {
    toast(T("enterUsername"), "err");
    return;
  }
  hapticTap(true);
  try {
    const res = await rpc({ action, player: clean });
    if (res && res.success) {
      toast(T("cmdDone"), "ok");
      loadPlayers();
    } else {
      toast((res && res.error) || "Failed", "err");
    }
  } catch (e) {
    toast(e.message || String(e), "err");
  }
}

async function loadInstalled() {
  const box = document.getElementById("installedList");
  box.innerHTML = `<div style="color:var(--muted); font-size:13px;">${esc(T("loading"))}</div>`;
  try {
    const res = await rpc({ action: "get_plugins" });
    const list = (res && Array.isArray(res.plugins)) ? res.plugins : [];
    if (!list.length) {
      box.innerHTML = `<div style="color:var(--muted); font-size:13px;">${esc(T("noInstalled"))}</div>`;
      return;
    }
    box.innerHTML = list.map((pl) => {
      const fn = esc(pl.filename || "");
      const fld = pl.folder === "mods" ? "mods" : "plugins";
      return `
        <div class="list-row">
          <div class="list-row-left">
            <div style="min-width:0;">
              <div class="row-title mono">${esc(pl.name || pl.filename)}</div>
              <div style="display:flex; gap:6px; align-items:center; margin-top:4px;">
                <span class="badge-sm ${fld === "mods" ? "badge-mod" : "badge-plug"}">${fld}/</span>
                <span style="font-size:11px; color:var(--muted);">${esc(pl.size_mb)} MB</span>
              </div>
            </div>
          </div>
          <div style="display:flex; gap:6px;">
            <button type="button" class="btn btn-surface btn-sm" data-pkg-tog="${fn}" data-pkg-fld="${fld}">${esc(pl.active ? T("disable") : T("enable"))}</button>
            <button type="button" class="btn btn-red-soft btn-sm" data-pkg-del="${fn}" data-pkg-fld="${fld}">${ICONS.trash}</button>
          </div>
        </div>
      `;
    }).join("");
  } catch (e) {
    box.innerHTML = `<div class="alert-strip alert-err">${esc(e.message || String(e))}</div>`;
  }
}

async function searchStore(query) {
  const box = document.getElementById("storeResults");
  box.innerHTML = `<div style="color:var(--muted); font-size:13px; text-align:center; padding:14px;">${esc(T("loading"))}</div>`;
  const meta = shareMetas[activeCode] || {};
  const mode = getEffectiveContentMode(meta);
  try {
    const res = await rpc({ action: "search_plugins", query: query || "", platform: "all", content_mode: mode }, 30000);
    storeLoadedCode = activeCode;
    const list = (res && Array.isArray(res.results)) ? res.results : [];
    if (!list.length) {
      box.innerHTML = `<div style="color:var(--muted); font-size:13px; text-align:center; padding:14px;">${esc(T("storeEmpty"))}</div>`;
      return;
    }
    box.innerHTML = list.slice(0, 18).map((it) => {
      const m = it.content_mode || mode;
      const title = esc(it.title || it.name || "Item");
      const plat = esc(it.platform || "modrinth");
      const id = esc(it.id || "");
      const img = it.icon_url
        ? `<img class="store-item-icon" src="${esc(it.icon_url)}" alt="">`
        : `<div class="store-item-icon" style="display:flex;align-items:center;justify-content:center;color:var(--accent);">${ICONS.store}</div>`;
      return `
        <div class="store-item">
          ${img}
          <div style="flex:1; min-width:0;">
            <div class="row-title">${title}</div>
            <div class="row-sub" style="overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">${esc(it.description || "")}</div>
            <div class="row-sub" style="margin-top:3px;"><span style="color:${plat === "modrinth" ? "#1bd96a" : "#f16436"}; font-weight:700; text-transform:uppercase;">${plat}</span></div>
          </div>
          <button type="button" class="btn btn-green btn-sm" data-inst-plat="${plat}" data-inst-id="${id}" data-inst-name="${title}" data-inst-mode="${esc(m)}">${esc(T("install"))}</button>
        </div>
      `;
    }).join("");
  } catch (e) {
    box.innerHTML = `<div class="alert-strip alert-err">${esc(e.message || String(e))}</div>`;
  }
}

function bytesToB64(u8) {
  let s = "";
  const step = 0x8000;
  for (let i = 0; i < u8.length; i += step) {
    s += String.fromCharCode.apply(null, u8.subarray(i, i + step));
  }
  return btoa(s);
}

async function uploadJar(file) {
  if (!file || uploadingJar) return;
  if (!file.name.toLowerCase().endsWith(".jar")) {
    toast(T("jarOnly"), "err");
    return;
  }
  if (file.size > 35 * 1024 * 1024) {
    toast(T("jarTooLarge"), "err");
    return;
  }
  uploadingJar = true;
  const meta = shareMetas[activeCode] || {};
  const targetDir = getEffectiveContentMode(meta) === "mod" ? "mods" : "plugins";
  const wrap = document.getElementById("uploadProgWrap");
  const txt = document.getElementById("uploadProgTxt");
  const bar = document.getElementById("uploadProgBar");
  wrap.classList.remove("hidden");
  txt.textContent = "0%";
  bar.style.width = "0%";
  try {
    const buf = new Uint8Array(await file.arrayBuffer());
    const chunk = 512 * 1024;
    const total = Math.max(1, Math.ceil(buf.length / chunk));
    const uid = "mup_" + Date.now();
    for (let i = 0; i < total; i++) {
      const part = buf.subarray(i * chunk, Math.min(buf.length, (i + 1) * chunk));
      const res = await rpc({
        action: "upload_plugin_chunk",
        upload_id: uid,
        filename: file.name,
        chunk_index: i,
        total_chunks: total,
        target_dir: targetDir,
        data_b64: bytesToB64(part)
      }, 35000);
      if (!res || !res.success) throw new Error((res && res.error) || "Upload failed");
      const pct = Math.round(((i + 1) / total) * 100);
      txt.textContent = pct + "%";
      bar.style.width = pct + "%";
    }
    toast(T("jarUploaded"), "ok");
    loadInstalled();
  } catch (e) {
    toast(e.message || String(e), "err");
  } finally {
    uploadingJar = false;
    document.getElementById("jarInput").value = "";
    setTimeout(() => wrap.classList.add("hidden"), 900);
  }
}

async function loadFiles(path = "") {
  const box = document.getElementById("fmListBox");
  box.innerHTML = `<div class="card" style="color:var(--muted); text-align:center;">${esc(T("loading"))}</div>`;
  try {
    const res = await rpc({ action: "list_files", path });
    if (!res || !res.success) throw new Error((res && res.error) || "Failed");
    fmPath = res.current_path || "";
    const parts = fmPath ? fmPath.split("/").filter(Boolean) : [];
    let acc = "";
    let cHtml = `<button type="button" class="chip-btn mono" data-fdir="">/</button>`;
    parts.forEach((p) => {
      acc = acc ? acc + "/" + p : p;
      cHtml += `<button type="button" class="chip-btn mono" data-fdir="${esc(acc)}">${esc(p)}</button>`;
    });
    document.getElementById("fmCrumbs").innerHTML = cHtml;

    const items = Array.isArray(res.items) ? res.items : [];
    if (!items.length) {
      box.innerHTML = `<div class="card" style="color:var(--muted); text-align:center;">${esc(T("emptyFolder"))}</div>`;
      return;
    }
    box.innerHTML = items.map((it) => {
      const rel = esc(it.rel_path);
      const name = esc(it.name);
      return `
        <div class="list-row">
          <div class="list-row-left" ${it.is_dir ? `data-fdir="${rel}"` : (it.editable ? `data-fedit="${rel}"` : "")}>
            <span style="color:${it.is_dir ? "#f59e0b" : (it.editable ? "var(--blue)" : "var(--muted)")};">${it.is_dir ? ICONS.folder : ICONS.file}</span>
            <div style="min-width:0;">
              <div class="row-title mono">${name}</div>
              <div class="row-sub mono">${esc(it.size_str || "")}</div>
            </div>
          </div>
          <div style="display:flex; gap:6px;">
            ${it.is_dir ? `<button type="button" class="btn btn-surface btn-sm" data-fdir="${rel}">${esc(T("open"))}</button>` : ""}
            ${!it.is_dir && it.editable ? `<button type="button" class="btn btn-surface btn-sm" data-fedit="${rel}">${esc(T("edit"))}</button><button type="button" class="btn btn-red-soft btn-sm" data-fdel="${rel}">${ICONS.trash}</button>` : ""}
            ${!it.is_dir && !it.editable ? `<span class="meta-chip">${esc(T("locked"))}</span>` : ""}
          </div>
        </div>
      `;
    }).join("");
  } catch (e) {
    box.innerHTML = `<div class="alert-strip alert-err">${esc(e.message || String(e))}</div>`;
  }
}

async function openFile(rel) {
  hapticTap(false);
  try {
    const res = await rpc({ action: "read_file", path: rel });
    if (!res || !res.success) throw new Error((res && res.error) || "Cannot read");
    fmEditingRel = res.rel_path;
    document.getElementById("editorPath").textContent = res.rel_path;
    document.getElementById("editorArea").value = res.content || "";
    document.getElementById("fileEditor").classList.add("open");
  } catch (e) {
    toast(e.message || String(e), "err");
  }
}

async function loadBackups() {
  const box = document.getElementById("backupsListBox");
  box.innerHTML = `<div class="card" style="color:var(--muted); text-align:center;">${esc(T("loading"))}</div>`;
  try {
    const res = await rpc({ action: "get_backups" });
    const list = (res && Array.isArray(res.backups)) ? res.backups : [];
    if (!list.length) {
      box.innerHTML = `<div class="card" style="color:var(--muted); text-align:center;">${esc(T("noBackups"))}</div>`;
      return;
    }
    box.innerHTML = list.map((b) => {
      const n = esc(b.name || "");
      return `
        <div class="list-row">
          <div class="list-row-left">
            <span style="color:var(--accent);">${ICONS.archive}</span>
            <div style="min-width:0;">
              <div class="row-title mono">${n}</div>
              <div class="row-sub mono">${esc(b.date || "")} • ${esc(b.size_mb)} MB</div>
            </div>
          </div>
          <div style="display:flex; gap:6px;">
            <button type="button" class="btn btn-surface btn-sm" data-bk-res="${n}">${esc(T("restore"))}</button>
            <button type="button" class="btn btn-red-soft btn-sm" data-bk-del="${n}">${ICONS.trash}</button>
          </div>
        </div>
      `;
    }).join("");
  } catch (e) {
    box.innerHTML = `<div class="alert-strip alert-err">${esc(e.message || String(e))}</div>`;
  }
}

async function loadProps() {
  try {
    const res = await rpc({ action: "get_properties" });
    if (!res || !res.success || !res.properties) return;
    const p = res.properties;
    document.getElementById("pMotd").value = p.motd || "";
    document.getElementById("pMaxPlayers").value = p["max-players"] || "20";
    document.getElementById("pGamemode").value = p.gamemode || "survival";
    document.getElementById("pDifficulty").value = p.difficulty || "easy";
    document.getElementById("pOnlineMode").value = String(p["online-mode"] || "true").toLowerCase();
    document.getElementById("pPvp").value = String(p.pvp || "true").toLowerCase();
    document.getElementById("pWhitelist").value = String(p["white-list"] || "false").toLowerCase();
    document.getElementById("pAllowFlight").value = String(p["allow-flight"] || "false").toLowerCase();
    document.getElementById("pViewDist").value = p["view-distance"] || "10";
    document.getElementById("pSeed").value = p["level-seed"] || "";
  } catch (e) {
    toast(e.message || String(e), "err");
  }
}

function bindEvents() {
  document.getElementById("authTabIn").addEventListener("click", () => {
    hapticTap(false);
    authMode = "in";
    document.getElementById("authErr").classList.add("hidden");
    updateAuthTabs();
  });
  document.getElementById("authTabUp").addEventListener("click", () => {
    hapticTap(false);
    authMode = "up";
    document.getElementById("authErr").classList.add("hidden");
    updateAuthTabs();
  });

  document.getElementById("authForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    hapticTap(true);
    const email = document.getElementById("authEmail").value.trim();
    const pass = document.getElementById("authPass").value;
    const errEl = document.getElementById("authErr");
    const btn = document.getElementById("authSubmitBtn");
    errEl.classList.add("hidden");
    btn.disabled = true;
    try {
      if (authMode === "in") await signInWithEmailAndPassword(auth, email, pass);
      else await createUserWithEmailAndPassword(auth, email, pass);
      hapticNotify(true);
    } catch (err) {
      hapticNotify(false);
      errEl.textContent = (err && err.message) ? err.message : String(err);
      errEl.classList.remove("hidden");
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById("btnOpenSettings").addEventListener("click", () => openSheet("sheetSettings"));
  document.getElementById("btnCloseSettings").addEventListener("click", () => closeSheet("sheetSettings"));
  document.getElementById("langEnBtn").addEventListener("click", () => { hapticTap(false); applyLang("en"); });
  document.getElementById("langTrBtn").addEventListener("click", () => { hapticTap(false); applyLang("tr"); });
  document.getElementById("themeSelect").addEventListener("change", (e) => applyTheme(e.target.value));
  document.getElementById("btnSignOut").addEventListener("click", () => {
    closeSheet("sheetSettings");
    signOut(auth);
  });

  document.getElementById("btnFabAdd").addEventListener("click", () => openSheet("sheetAddServer"));
  document.getElementById("btnCancelAdd").addEventListener("click", () => closeSheet("sheetAddServer"));
  document.getElementById("inShareCode").addEventListener("input", (e) => {
    e.target.value = e.target.value.replace(/\D/g, "").slice(0, 10);
  });

  document.getElementById("addServerForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!currentUser) return;
    const code = document.getElementById("inShareCode").value.replace(/\D/g, "");
    const nick = document.getElementById("inNickname").value.trim();
    if (code.length !== 10) {
      toast(T("invalidCode"), "err");
      return;
    }
    const btn = document.getElementById("btnSubmitAdd");
    btn.disabled = true;
    try {
      const snap = await get(ref(db, "shares/" + code + "/meta"));
      if (!snap.exists()) {
        toast(T("codeNotFound"), "err");
        return;
      }
      const meta = snap.val();
      await set(ref(db, "users/" + currentUser.uid + "/servers/" + code), {
        code,
        customName: nick || meta.serverName || "",
        addedAt: Date.now()
      });
      document.getElementById("inShareCode").value = "";
      document.getElementById("inNickname").value = "";
      closeSheet("sheetAddServer");
      toast(T("serverAdded"), "ok");
    } catch (err) {
      toast(err.message || String(err), "err");
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById("serversList").addEventListener("click", async (e) => {
    const copyBtn = e.target.closest("[data-copy-srv]");
    if (copyBtn) {
      e.stopPropagation();
      await copyToClipboard(copyBtn.getAttribute("data-copy-srv"));
      toast(T("copied"), "ok");
      return;
    }
    const delBtn = e.target.closest("[data-del-srv]");
    if (delBtn && currentUser) {
      e.stopPropagation();
      const code = delBtn.getAttribute("data-del-srv");
      const ok = await askConfirm(T("removeTitle"), T("removeMsg"));
      if (!ok) return;
      await remove(ref(db, "users/" + currentUser.uid + "/servers/" + code));
      toast(T("serverRemoved"), "ok");
      return;
    }
    const card = e.target.closest("[data-open-srv]");
    if (card) openServer(card.getAttribute("data-open-srv"));
  });

  document.getElementById("btnDetailBack").addEventListener("click", closeServer);
  const copyActiveIp = async () => {
    const ip = document.getElementById("detIpText").textContent.trim();
    if (!ip || ip === "-") return;
    await copyToClipboard(ip);
    toast(T("copied"), "ok");
  };
  document.getElementById("btnDetailCopy").addEventListener("click", copyActiveIp);
  document.getElementById("btnHeroCopy").addEventListener("click", copyActiveIp);
  document.getElementById("btnHeroShare").addEventListener("click", async () => {
    const meta = activeCode ? shareMetas[activeCode] : null;
    if (!meta) return;
    const ip = meta.address || "";
    const sub = meta.subdomain || "";
    const statusUrl = sub ? ("https://furnacehosting.com/status.html?s=" + sub) : "";
    await nativeShare(meta.serverName || "Minecraft Server", "Join my Minecraft server: " + ip, statusUrl);
  });

  document.getElementById("btnStart").addEventListener("click", () => doPower("start"));
  document.getElementById("btnStop").addEventListener("click", () => doPower("stop"));
  document.getElementById("btnRestart").addEventListener("click", () => doPower("restart"));
  document.getElementById("btnKill").addEventListener("click", () => doPower("kill"));

  document.getElementById("bottomNav").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-tab]");
    if (btn) {
      hapticTap(false);
      switchTab(btn.dataset.tab);
    }
  });

  document.getElementById("consoleOutput").addEventListener("scroll", (e) => {
    const b = e.target;
    consoleStick = (b.scrollHeight - b.scrollTop - b.clientHeight) <= 44;
  });
  document.getElementById("btnConBottom").addEventListener("click", () => {
    const b = document.getElementById("consoleOutput");
    consoleStick = true;
    b.scrollTop = b.scrollHeight;
  });
  document.getElementById("btnConCopy").addEventListener("click", async () => {
    await copyToClipboard(document.getElementById("consoleOutput").textContent);
    toast(T("copied"), "ok");
  });
  document.getElementById("btnConRefresh").addEventListener("click", async () => {
    try {
      const res = await rpc({ action: "get_console" });
      if (res && res.success && Array.isArray(res.lines)) {
        lastConsoleTxt = "";
        document.getElementById("consoleOutput").textContent = res.lines.join("\n") || T("consoleEmpty");
      }
    } catch (e) {
      toast(e.message || String(e), "err");
    }
  });
  document.getElementById("consoleQuickChips").addEventListener("click", (e) => {
    const c = e.target.closest("[data-qcmd]");
    if (c) sendConsole(c.getAttribute("data-qcmd"));
  });
  document.getElementById("consoleForm").addEventListener("submit", (e) => {
    e.preventDefault();
    sendConsole(document.getElementById("consoleInput").value);
  });

  document.getElementById("btnPlayersRefresh").addEventListener("click", loadPlayers);
  document.getElementById("panePlayers").addEventListener("click", (e) => {
    const qp = e.target.closest("[data-qp]");
    if (qp) {
      runPlayerAction(qp.getAttribute("data-qp"), document.getElementById("quickPlayerName").value);
      return;
    }
    const card = e.target.closest("[data-pcard]");
    if (card) {
      openPlayerSheet(
        card.getAttribute("data-pcard"),
        card.getAttribute("data-pop") === "1",
        card.getAttribute("data-pwl") === "1",
        card.getAttribute("data-pban") === "1",
        card.getAttribute("data-pon") === "1"
      );
    }
  });
  document.getElementById("sheetPlayerBtns").addEventListener("click", (e) => {
    const b = e.target.closest("[data-sheet-pact]");
    if (!b) return;
    closeSheet("sheetPlayer");
    runPlayerAction(b.getAttribute("data-sheet-pact"), b.getAttribute("data-sheet-pname"));
  });
  document.getElementById("btnClosePlayerSheet").addEventListener("click", () => closeSheet("sheetPlayer"));

  document.getElementById("segModeMod").addEventListener("click", () => {
    hapticTap(false);
    hybridStoreMode = "mod";
    if (activeCode) {
      syncStoreHeader(shareMetas[activeCode]);
      searchStore(document.getElementById("storeQuery").value.trim());
    }
  });
  document.getElementById("segModePlug").addEventListener("click", () => {
    hapticTap(false);
    hybridStoreMode = "plugin";
    if (activeCode) {
      syncStoreHeader(shareMetas[activeCode]);
      searchStore(document.getElementById("storeQuery").value.trim());
    }
  });
  document.getElementById("btnBedrockInstall").addEventListener("click", async () => {
    const btn = document.getElementById("btnBedrockInstall");
    btn.disabled = true;
    try {
      const res = await rpc({ action: "install_bedrock" }, 65000);
      if (res && res.success) {
        toast(T("bedrockInstalled"), "ok");
        loadInstalled();
      } else toast((res && res.error) || "Failed", "err");
    } catch (e) {
      toast(e.message || String(e), "err");
    } finally {
      btn.disabled = false;
    }
  });
  document.getElementById("btnBedrockRemove").addEventListener("click", async () => {
    const btn = document.getElementById("btnBedrockRemove");
    btn.disabled = true;
    try {
      const res = await rpc({ action: "remove_bedrock" });
      if (res && res.success) {
        toast(T("bedrockRemoved"), "ok");
        loadInstalled();
      } else toast((res && res.error) || "Failed", "err");
    } catch (e) {
      toast(e.message || String(e), "err");
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById("btnUploadJar").addEventListener("click", () => {
    if (!uploadingJar) document.getElementById("jarInput").click();
  });
  document.getElementById("jarInput").addEventListener("change", (e) => {
    const f = e.target.files && e.target.files[0];
    if (f) uploadJar(f);
  });
  document.getElementById("storeForm").addEventListener("submit", (e) => {
    e.preventDefault();
    searchStore(document.getElementById("storeQuery").value.trim());
  });
  document.getElementById("storeTags").addEventListener("click", (e) => {
    const b = e.target.closest("[data-stag]");
    if (!b) return;
    const q = b.getAttribute("data-stag");
    document.getElementById("storeQuery").value = q;
    searchStore(q);
  });
  document.getElementById("storeResults").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-inst-id]");
    if (!b) return;
    hapticTap(true);
    const old = b.textContent;
    b.disabled = true;
    b.textContent = T("installing");
    try {
      const res = await rpc({
        action: "install_plugin",
        platform: b.getAttribute("data-inst-plat"),
        plugin_id: b.getAttribute("data-inst-id"),
        plugin_name: b.getAttribute("data-inst-name"),
        content_mode: b.getAttribute("data-inst-mode")
      }, 65000);
      if (res && res.success) {
        toast(res.message || T("cmdDone"), "ok");
        loadInstalled();
      } else toast((res && res.error) || "Failed", "err");
    } catch (err) {
      toast(err.message || String(err), "err");
    } finally {
      b.disabled = false;
      b.textContent = old;
    }
  });
  document.getElementById("btnPkgRefresh").addEventListener("click", loadInstalled);
  document.getElementById("installedList").addEventListener("click", async (e) => {
    const tog = e.target.closest("[data-pkg-tog]");
    if (tog) {
      try {
        const res = await rpc({ action: "toggle_plugin", filename: tog.getAttribute("data-pkg-tog"), folder: tog.getAttribute("data-pkg-fld") });
        if (res && res.success) { toast(T("cmdDone"), "ok"); loadInstalled(); }
        else toast((res && res.error) || "Failed", "err");
      } catch (err) { toast(err.message || String(err), "err"); }
      return;
    }
    const del = e.target.closest("[data-pkg-del]");
    if (del) {
      const fn = del.getAttribute("data-pkg-del");
      const ok = await askConfirm(T("deletePkgTitle"), T("deletePkgMsg") + " " + fn);
      if (!ok) return;
      try {
        const res = await rpc({ action: "delete_plugin", filename: fn, folder: del.getAttribute("data-pkg-fld") });
        if (res && res.success) { toast(T("cmdDone"), "ok"); loadInstalled(); }
        else toast((res && res.error) || "Failed", "err");
      } catch (err) { toast(err.message || String(err), "err"); }
    }
  });

  document.getElementById("moreSeg").addEventListener("click", (e) => {
    const b = e.target.closest("[data-sub]");
    if (!b) return;
    hapticTap(false);
    activeMoreSub = b.dataset.sub;
    const perms = (activeCode && shareMetas[activeCode] && shareMetas[activeCode].permissions) || {};
    syncMoreSubPerm(perms);
    loadMoreSub();
  });

  document.getElementById("btnFilesRefresh").addEventListener("click", () => loadFiles(fmPath));
  document.getElementById("btnNewFile").addEventListener("click", () => {
    document.getElementById("newFileBar").classList.toggle("hidden");
  });
  document.getElementById("btnCreateFileOk").addEventListener("click", async () => {
    const raw = document.getElementById("newFileInput").value.trim().replace(/^\/+/, "");
    if (!raw) return;
    const rel = fmPath ? (fmPath + "/" + raw) : raw;
    try {
      const res = await rpc({ action: "create_file", path: rel, content: "" });
      if (res && res.success) {
        document.getElementById("newFileInput").value = "";
        document.getElementById("newFileBar").classList.add("hidden");
        await loadFiles(fmPath);
        openFile(res.rel_path);
      } else toast((res && res.error) || "Failed", "err");
    } catch (e) { toast(e.message || String(e), "err"); }
  });
  document.getElementById("fmCrumbs").addEventListener("click", (e) => {
    const b = e.target.closest("[data-fdir]");
    if (b) loadFiles(b.getAttribute("data-fdir"));
  });
  document.getElementById("fmListBox").addEventListener("click", async (e) => {
    const d = e.target.closest("[data-fdir]");
    if (d) { loadFiles(d.getAttribute("data-fdir")); return; }
    const ed = e.target.closest("[data-fedit]");
    if (ed) { openFile(ed.getAttribute("data-fedit")); return; }
    const dl = e.target.closest("[data-fdel]");
    if (dl) {
      const rel = dl.getAttribute("data-fdel");
      const ok = await askConfirm(T("deleteFileTitle"), T("deleteFileMsg") + " " + rel);
      if (!ok) return;
      try {
        const res = await rpc({ action: "delete_file", path: rel });
        if (res && res.success) { toast(T("cmdDone"), "ok"); loadFiles(fmPath); }
        else toast((res && res.error) || "Failed", "err");
      } catch (err) { toast(err.message || String(err), "err"); }
    }
  });
  document.getElementById("btnEditorClose").addEventListener("click", () => {
    fmEditingRel = null;
    document.getElementById("fileEditor").classList.remove("open");
  });
  document.getElementById("btnEditorSave").addEventListener("click", async () => {
    if (!fmEditingRel) return;
    const btn = document.getElementById("btnEditorSave");
    btn.disabled = true;
    try {
      const res = await rpc({ action: "write_file", path: fmEditingRel, content: document.getElementById("editorArea").value });
      if (res && res.success) toast(T("savedOk"), "ok");
      else toast((res && res.error) || "Failed", "err");
    } catch (e) { toast(e.message || String(e), "err"); }
    finally { btn.disabled = false; }
  });

  document.getElementById("btnBackupsRefresh").addEventListener("click", loadBackups);
  document.getElementById("btnCreateBackup").addEventListener("click", async () => {
    const btn = document.getElementById("btnCreateBackup");
    btn.disabled = true;
    try {
      const res = await rpc({ action: "create_backup" }, 65000);
      if (res && res.success) { toast(T("backupCreated"), "ok"); loadBackups(); }
      else toast((res && res.error) || "Failed", "err");
    } catch (e) { toast(e.message || String(e), "err"); }
    finally { btn.disabled = false; }
  });
  document.getElementById("backupsListBox").addEventListener("click", async (e) => {
    const rb = e.target.closest("[data-bk-res]");
    if (rb) {
      const n = rb.getAttribute("data-bk-res");
      const ok = await askConfirm(T("restoreTitle"), T("restoreMsg") + " " + n);
      if (!ok) return;
      try {
        const res = await rpc({ action: "restore_backup", name: n }, 65000);
        if (res && res.success) toast(T("backupRestored"), "ok");
        else toast((res && res.error) || "Failed", "err");
      } catch (err) { toast(err.message || String(err), "err"); }
      return;
    }
    const dbBtn = e.target.closest("[data-bk-del]");
    if (dbBtn) {
      const n = dbBtn.getAttribute("data-bk-del");
      const ok = await askConfirm(T("deleteBackupTitle"), T("deleteBackupMsg") + " " + n);
      if (!ok) return;
      try {
        const res = await rpc({ action: "delete_backup", name: n });
        if (res && res.success) { toast(T("cmdDone"), "ok"); loadBackups(); }
        else toast((res && res.error) || "Failed", "err");
      } catch (err) { toast(err.message || String(err), "err"); }
    }
  });

  document.getElementById("btnSaveProps").addEventListener("click", async () => {
    const btn = document.getElementById("btnSaveProps");
    btn.disabled = true;
    try {
      const properties = {
        "motd": document.getElementById("pMotd").value,
        "max-players": String(document.getElementById("pMaxPlayers").value || "20"),
        "gamemode": document.getElementById("pGamemode").value,
        "difficulty": document.getElementById("pDifficulty").value,
        "online-mode": document.getElementById("pOnlineMode").value,
        "pvp": document.getElementById("pPvp").value,
        "white-list": document.getElementById("pWhitelist").value,
        "allow-flight": document.getElementById("pAllowFlight").value,
        "view-distance": String(document.getElementById("pViewDist").value || "10"),
        "level-seed": document.getElementById("pSeed").value
      };
      const res = await rpc({ action: "save_properties", properties });
      if (res && res.success) toast(T("savedOk"), "ok");
      else toast((res && res.error) || "Failed", "err");
    } catch (e) { toast(e.message || String(e), "err"); }
    finally { btn.disabled = false; }
  });

  document.getElementById("btnConfirmNo").addEventListener("click", () => resolveConfirm(false));
  document.getElementById("btnConfirmYes").addEventListener("click", () => resolveConfirm(true));

  ["sheetAddServer", "sheetSettings", "sheetPlayer", "sheetConfirm"].forEach((id) => {
    document.getElementById(id).addEventListener("click", (e) => {
      if (e.target.id === id) {
        if (id === "sheetConfirm") resolveConfirm(false);
        else closeSheet(id);
      }
    });
  });

  bindAndroidBack(() => {
    for (const id of ["sheetConfirm", "sheetPlayer", "sheetAddServer", "sheetSettings"]) {
      if (document.getElementById(id).classList.contains("open")) {
        if (id === "sheetConfirm") resolveConfirm(false);
        else closeSheet(id);
        return true;
      }
    }
    if (document.getElementById("fileEditor").classList.contains("open")) {
      fmEditingRel = null;
      document.getElementById("fileEditor").classList.remove("open");
      return true;
    }
    if (activeCode) {
      closeServer();
      return true;
    }
    return false;
  });
}

mountIcons();
bindEvents();
applyTheme(currentTheme);
applyLang(currentLang);

onAuthStateChanged(auth, (user) => {
  clearListeners();
  currentUser = user;
  activeCode = null;
  document.getElementById("screenDetail").classList.add("slide-out");
  if (user) {
    document.getElementById("homeUserEmail").textContent = user.email || "";
    document.getElementById("settingsEmailSub").textContent = user.email || "";
    document.getElementById("screenAuth").classList.add("hidden");
    document.getElementById("screenHome").classList.remove("hidden");
    userServersRef = ref(db, "users/" + user.uid + "/servers");
    onValue(userServersRef, (snap) => {
      userServers = snap.exists() ? snap.val() : {};
      syncMetaListeners();
      renderServersList();
      if (activeCode && !userServers[activeCode]) closeServer();
    });
  } else {
    document.getElementById("screenHome").classList.add("hidden");
    document.getElementById("screenAuth").classList.remove("hidden");
  }
  hideSplashSafe();
});

setInterval(() => {
  if (!currentUser) return;
  if (activeCode) renderDetail();
  else renderServersList();
}, 2500);
