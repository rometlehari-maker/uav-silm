"use strict";
/* SILM Ground Station - Live tab: the flight controller right now, its messages and
   every parameter (search, read, change). Server side: groundstation/live.py. */

const LV = { on: false, timer: null, since: 0, snap: null, params: [], docs: {}, docsLoaded: false,
  map: null, g: null, plane: null, home: null, trail: [], trailLine: null, centred: false, paramsSeen: 0 };

const LV_MODE_OK = /AUTO|RTL|LOITER|CRUISE|FBWA|FBWB|MANUAL|STABILIZE|CIRCLE|GUIDED|TAKEOFF|QRTL|QLAND/;
const GPS_FIX = ["no GPS", "no fix", "2D fix", "3D fix", "DGPS", "RTK float", "RTK fixed", "static", "PPP"];
const SENSORS = [[0x1, "gyro"], [0x2, "accelerometer"], [0x4, "compass"], [0x8, "barometer"], [0x10, "airspeed"],
  [0x20, "GPS"], [0x8000, "motor outputs"], [0x10000, "RC receiver"], [0x20000, "gyro 2"], [0x40000, "accel 2"],
  [0x80000, "compass 2"], [0x100000, "geofence"], [0x200000, "AHRS"], [0x400000, "terrain"], [0x1000000, "logging (SD)"],
  [0x2000000, "battery"], [0x10000000, "pre-arm checks"]];

function lvUrl() { return ($("lv-url").value || "").trim(); }
function lvRemember(u) {
  try {
    const l = JSON.parse(localStorage.getItem("silm-live-urls") || "[]").filter((x) => x !== u);
    l.unshift(u); localStorage.setItem("silm-live-urls", JSON.stringify(l.slice(0, 6)));
  } catch (e) {}
}
function lvFillUrls() {
  let l = [];
  try { l = JSON.parse(localStorage.getItem("silm-live-urls") || "[]"); } catch (e) {}
  if (P && P.link && P.link.fc_port && !l.includes(P.link.fc_port)) l.push(P.link.fc_port);
  $("lv-url-list").innerHTML = l.map((u) => `<option value="${esc(u)}">`).join("");
  if (!$("lv-url").value && l.length) $("lv-url").value = l[0];
}

/* ---------------------------------------------------------------- polling */
function liveOnTab(name) {
  const on = name === "live";
  if (on && !LV.on) {
    LV.on = true; lvFillUrls(); lvEnsureMap(); lvPoll();
    if (!LV.docsLoaded) lvLoadDocs();
  } else if (!on && LV.on) { LV.on = false; clearTimeout(LV.timer); }
}
async function lvPoll() {
  clearTimeout(LV.timer);
  if (!LV.on) return;
  let s = null;
  try { s = await api(`/api/live?since=${LV.since}`); } catch (e) {}
  if (s) lvRender(s);
  if (LV.on) LV.timer = setTimeout(lvPoll, s && s.state === "connected" ? 500 : 1500);
}

/* ---------------------------------------------------------------- connection */
$("lv-connect").addEventListener("click", async () => {
  const u = lvUrl();
  if (!u) { toast("Enter the port or tcp:<Pi address>:5760 first"); return; }
  lvRemember(u);
  LV.since = 0; LV.trail = []; LV.centred = false; LV.params = []; LV.paramsSeen = 0;
  $("lv-msgs").innerHTML = ""; lvRenderParams();
  const r = await api("/api/live/connect", { url: u, baud: (P && P.link && P.link.fc_baud) || 115200 });
  if (!r.ok) toast(r.message);
  lvPoll();
});
$("lv-disconnect").addEventListener("click", async () => { await api("/api/live/disconnect", {}); lvPoll(); });

/* ---------------------------------------------------------------- live values */
function n(v, d = 1) { return v == null || Number.isNaN(v) ? "–" : Number(v).toFixed(d); }
function deg(rad) { return rad * 180 / Math.PI; }
function tile(label, value, sub, cls) {
  return `<div class="lv-tile ${cls || ""}"><span>${esc(label)}</span><b>${value}</b><small>${sub || ""}</small></div>`;
}
function horizon(att) {
  const r = att ? -deg(att.roll) : 0, p = att ? Math.max(-40, Math.min(40, deg(att.pitch))) : 0;
  return `<svg class="lv-horizon" viewBox="-50 -50 100 100" aria-label="attitude"><defs><clipPath id="lvc"><circle r="46"/></clipPath></defs>
    <g clip-path="url(#lvc)"><g transform="rotate(${r.toFixed(1)}) translate(0 ${(p * 1.2).toFixed(1)})">
    <rect x="-120" y="-240" width="240" height="240" fill="#4f8fa3"/><rect x="-120" y="0" width="240" height="240" fill="#6b5a3e"/>
    <line x1="-120" y1="0" x2="120" y2="0" stroke="#f1f9fb" stroke-width="1.2"/>
    ${[-20, -10, 10, 20].map((k) => `<line x1="-12" x2="12" y1="${-k * 1.2}" y2="${-k * 1.2}" stroke="#f1f9fb" stroke-width=".7" opacity=".7"/>`).join("")}
    </g></g><circle r="46" fill="none" stroke="#5e7278" stroke-width="2"/>
    <path d="M-26 0 H-9 L0 7 L9 0 H26" fill="none" stroke="#f0b64a" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
}
function lvRender(s) {
  LV.snap = s;
  const st = $("lv-status");
  st.className = "lv-status " + (s.state === "connected" ? "ok" : s.state === "connecting" ? "busy" : s.state === "lost" ? "err" : "");
  const label = { connected: "Connected", connecting: "Connecting…", lost: "Connection lost", idle: "Not connected" }[s.state] || s.state;
  st.querySelector("b").textContent = label;
  st.querySelector("span").textContent = s.state === "connected"
    ? `${s.url} · ${n(s.rate, 0)} messages/s · last heartbeat ${n(s.heartbeat_age, 1)} s ago` : (s.message || "");
  if (s.url && s.state !== "idle" && !$("lv-url").value) $("lv-url").value = s.url;
  for (const t of s.texts || []) lvAddText(t);
  if (s.texts && s.texts.length) LV.since = s.texts[s.texts.length - 1].id;
  const m = s.msgs || {};
  if (s.state === "idle" && !Object.keys(m).length) { $("lv-tiles").innerHTML = ""; $("lv-sensors").innerHTML = ""; }
  else lvTiles(s, m);
  lvMap(m);
  lvSensors(m.SYS_STATUS);
  const p = s.params || {};
  if (p.total) {
    $("lv-params-read").textContent = p.fetching ? `Reading… ${p.have} of ${p.total}` : "Read all parameters again";
  }
  if (p.have !== LV.paramsSeen && (!p.fetching || p.have - LV.paramsSeen > 150 || p.have === p.total)) {
    LV.paramsSeen = p.have; lvLoadParams();
  }
}
function lvTiles(s, m) {
  const att = m.ATTITUDE, gps = m.GPS_RAW_INT, hud = m.VFR_HUD, sys = m.SYS_STATUS, pos = m.GLOBAL_POSITION_INT,
    ekf = m.EKF_STATUS_REPORT, mcu = m.MCU_STATUS, mc = m.MISSION_CURRENT;
  const armed = s.armed;
  const t = [];
  t.push(tile("Mode", esc(s.mode || "–"), armed == null ? "" : armed ? "<em class='lv-armed'>ARMED</em>" : "disarmed", armed ? "warn" : ""));
  t.push(`<div class="lv-tile lv-att"><span>Attitude</span>${horizon(att)}<small>roll ${att ? n(deg(att.roll), 0) : "–"}° · pitch ${att ? n(deg(att.pitch), 0) : "–"}°</small></div>`);
  if (gps) {
    const fix = GPS_FIX[gps.fix_type] || gps.fix_type;
    t.push(tile("GPS", esc(fix), `${gps.satellites_visible} satellites · HDOP ${gps.eph < 65535 ? n(gps.eph / 100, 1) : "–"}`, gps.fix_type >= 3 ? "ok" : "err"));
  } else t.push(tile("GPS", "–", "no GPS message"));
  t.push(tile("Height", pos ? n(pos.relative_alt / 1000, 1) + " m" : "–", pos ? `above home · ${n(pos.alt / 1000, 0)} m above sea` : ""));
  t.push(tile("Speed", hud ? n(hud.airspeed, 1) + " m/s" : "–", hud ? `airspeed · ground ${n(hud.groundspeed, 1)} m/s · climb ${n(hud.climb, 1)}` : ""));
  t.push(tile("Heading", hud ? hud.heading + "°" : att ? n((deg(att.yaw) + 360) % 360, 0) + "°" : "–", hud ? `throttle ${hud.throttle} %` : ""));
  if (sys) {
    const v = sys.voltage_battery > 0 && sys.voltage_battery < 65535 ? sys.voltage_battery / 1000 : null;
    t.push(tile("Battery", v == null ? "–" : n(v, 2) + " V", `${sys.current_battery >= 0 ? n(sys.current_battery / 100, 1) + " A" : "– A"} · ${sys.battery_remaining >= 0 ? sys.battery_remaining + " %" : "– %"}`,
      v != null && v < 3 ? "dim" : ""));
  }
  if (ekf) {
    const f = ekf.flags, okPos = (f & 16) && !(f & 128) && !(f & 1024);
    const why = f & 1024 ? "starting" : f & 32768 ? "GPS glitch" : f & 128 ? "no position (holding)" : !(f & 16) ? "no absolute position" : "position OK";
    t.push(tile("Position estimate", okPos ? "OK" : "not OK", why, okPos ? "ok" : "err"));
  }
  if (mc) t.push(tile("Mission", "item " + mc.seq, mc.total ? `of ${mc.total - 1}` : ""));
  if (mcu) t.push(tile("Processor", n(mcu.MCU_temperature / 100, 0) + " °C", `3.3 V rail ${n(mcu.MCU_voltage / 1000, 2)} V`, mcu.MCU_temperature > 7500 ? "err" : ""));
  $("lv-tiles").innerHTML = t.join("");
}
function lvSensors(sys) {
  if (!sys) return;
  const pr = sys.onboard_control_sensors_present, en = sys.onboard_control_sensors_enabled, he = sys.onboard_control_sensors_health;
  $("lv-sensors").innerHTML = SENSORS.filter(([b]) => pr & b).map(([b, name]) => {
    const cls = !(en & b) ? "off" : he & b ? "ok" : "err";
    const tip = cls === "off" ? "present, not in use" : cls === "ok" ? "healthy" : "NOT healthy";
    return `<span class="chip ${cls}" title="${tip}">${esc(name)}</span>`;
  }).join("");
}
function lvAddText(t) {
  const li = document.createElement("li");
  const sev = t.severity, cls = /EMERGENCY|ALERT|CRITICAL|ERROR/.test(sev) ? "err" : sev === "WARNING" ? "warn" : "";
  li.className = cls;
  li.innerHTML = `<span class="meta">${new Date(t.t * 1000).toLocaleTimeString()}</span> ${esc(t.text)}`;
  const ul = $("lv-msgs");
  ul.insertBefore(li, ul.firstChild);
  while (ul.children.length > 150) ul.removeChild(ul.lastChild);
}
$("lv-clear").addEventListener("click", () => { $("lv-msgs").innerHTML = ""; });
$("lv-prearm").addEventListener("click", async () => { const r = await api("/api/live/prearm", {}); toast(r.message, 4000); });

/* ---------------------------------------------------------------- map */
function lvEnsureMap() {
  if (LV.map) { setTimeout(() => LV.map.invalidateSize(), 50); lvDrawPlan(); return; }
  LV.map = L.map("lv-map", { zoomControl: true }).setView([58.6, 25.0], 7);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, className: "tiles-dark", attribution: "&copy; OpenStreetMap contributors" }).addTo(LV.map);
  LV.g = { plan: L.layerGroup().addTo(LV.map), live: L.layerGroup().addTo(LV.map) };
  lvDrawPlan();
}
function lvDrawPlan() {
  if (!LV.g) return;
  LV.g.plan.clearLayers();
  const r = typeof CHECK !== "undefined" && CHECK && CHECK.plan;
  if (r && r.path && r.path.length) L.polyline(r.path, { color: "#f0b64a", weight: 2, opacity: .8 }).addTo(LV.g.plan);
}
function lvMap(m) {
  if (!LV.map) return;
  const pos = m.GLOBAL_POSITION_INT, home = m.HOME_POSITION;
  if (home && home.latitude) {
    const h = [home.latitude / 1e7, home.longitude / 1e7];
    if (!LV.home) LV.home = L.marker(h, { icon: L.divIcon({ className: "lv-home", html: "⌂", iconSize: [22, 22], iconAnchor: [11, 11] }) }).addTo(LV.g.live);
    else LV.home.setLatLng(h);
  }
  if (!pos || (!pos.lat && !pos.lon)) return;
  const ll = [pos.lat / 1e7, pos.lon / 1e7], hdg = pos.hdg < 65535 ? pos.hdg / 100 : 0;
  const last = LV.trail[LV.trail.length - 1];
  if (!last || Math.abs(last[0] - ll[0]) + Math.abs(last[1] - ll[1]) > 2e-6) {
    LV.trail.push(ll); if (LV.trail.length > 3000) LV.trail.shift();
  }
  if (!LV.trailLine) LV.trailLine = L.polyline(LV.trail, { color: "#a1e6f3", weight: 2 }).addTo(LV.g.live);
  else LV.trailLine.setLatLngs(LV.trail);
  const icon = typeof simPlaneIcon === "function" ? simPlaneIcon(hdg) : undefined;
  if (!LV.plane) LV.plane = L.marker(ll, icon ? { icon } : {}).addTo(LV.g.live);
  else { LV.plane.setLatLng(ll); if (icon) LV.plane.setIcon(icon); }
  if (!LV.centred) { LV.map.setView(ll, 16); LV.centred = true; }
}

/* ---------------------------------------------------------------- parameters */
async function lvLoadDocs() {
  try {
    const r = await api("/api/live/docs");
    LV.docs = r.docs || {}; LV.docsLoaded = r.ok;
    $("lv-docs-dl").textContent = r.ok ? `Descriptions: ${r.count} (from ${r.saved}) - update` : "Download the descriptions";
  } catch (e) {}
  lvRenderParams();
}
$("lv-docs-dl").addEventListener("click", async () => {
  setResult("lv-param-result", null, "Downloading ArduPilot's parameter descriptions (about 2 MB)…");
  const r = await api("/api/live/docs/download", {});
  setResult("lv-param-result", r);
  if (r.ok) lvLoadDocs();
});
$("lv-params-read").addEventListener("click", async () => {
  const r = await api("/api/live/fetch_params", {});
  if (!r.ok) setResult("lv-param-result", r); else setResult("lv-param-result", null, r.message);
  lvPoll();
});
async function lvLoadParams() {
  try {
    const r = await api("/api/live/params");
    LV.params = r.params || [];
    const s = LV.snap && LV.snap.params;
    if (s && !s.fetching && LV.params.length) {
      const el = $("lv-param-result");
      if (el.classList.contains("busy")) setResult(el, { ok: true, message: `${LV.params.length} parameters read from the flight controller` });
    }
  } catch (e) {}
  lvRenderParams();
}
function lvMissionParams() { return (typeof CHECK !== "undefined" && CHECK && CHECK.params) || {}; }
function lvFmt(v, type) { return type && type <= 6 ? String(Math.round(v)) : Number(v.toPrecision(7)).toString(); }
function lvDocText(d) {
  if (!d) return "";
  const bits = [];
  if (d.units) bits.push(d.units);
  if (d.range) bits.push(`range ${d.range.low} … ${d.range.high}`);
  if (d.values) bits.push(Object.entries(d.values).slice(0, 14).map(([k, v]) => `${k} ${v}`).join(" · ") + (Object.keys(d.values).length > 14 ? " …" : ""));
  if (d.bits) bits.push("bits: " + Object.entries(d.bits).slice(0, 12).map(([k, v]) => `${k} ${v}`).join(" · "));
  return bits.join(" — ");
}
function lvValueLabel(d, v) {
  if (d && d.values && d.values[String(Math.round(v))] !== undefined && Math.abs(v - Math.round(v)) < 1e-6) return d.values[String(Math.round(v))];
  return "";
}
function lvRenderParams() {
  const tb = $("lv-ptable").tBodies[0];
  if (!LV.params.length) { tb.innerHTML = ""; $("lv-more").textContent = ""; return; }
  const q = ($("lv-search").value || "").trim().toLowerCase(), words = q.split(/\s+/).filter(Boolean);
  const mp = lvMissionParams(), diff = $("lv-diff").checked;
  const rows = LV.params.filter((p) => {
    const d = LV.docs[p.name];
    if (diff && (mp[p.name] === undefined || Math.abs(mp[p.name] - p.value) <= 1e-4 * Math.max(1, Math.abs(p.value)))) return false;
    if (!words.length) return true;
    const hay = (p.name + " " + (d ? (d.name || "") + " " + (d.desc || "") : "")).toLowerCase();
    return words.every((w) => hay.includes(w));
  });
  const shown = rows.slice(0, 250);
  tb.innerHTML = shown.map((p) => {
    const d = LV.docs[p.name], mv = mp[p.name];
    const differs = mv !== undefined && Math.abs(mv - p.value) > 1e-4 * Math.max(1, Math.abs(p.value));
    return `<tr data-name="${esc(p.name)}" class="${differs ? "lv-differs" : ""}">
      <td class="lv-pname"><b>${esc(p.name)}</b>${d && d.reboot === "True" ? '<div class="lv-reboot" title="takes effect after a restart of the flight controller">restart needed</div>' : ""}</td>
      <td><input class="lv-pval" type="text" value="${esc(lvFmt(p.value, p.type))}" data-orig="${esc(lvFmt(p.value, p.type))}" aria-label="${esc(p.name)}"><div class="meta">${esc(lvValueLabel(d, p.value))}</div></td>
      <td><button class="btn ghost lv-pset" disabled>Set</button></td>
      <td class="meta">${mv === undefined ? "" : esc(lvFmt(mv, p.type)) + (differs ? ' <button class="btn ghost lv-puse" title="put the mission value in the box">use</button>' : "")}</td>
      <td class="lv-doc" title="click to show all"><div>${esc(d ? d.name : "")}</div><div class="meta">${esc(d ? d.desc : LV.docsLoaded ? "" : "(Download the descriptions to see what this is)")}</div><div class="meta lv-opts">${esc(lvDocText(d))}</div></td></tr>`;
  }).join("");
  $("lv-more").textContent = `${rows.length} of ${LV.params.length} parameters` + (rows.length > shown.length ? ` - showing the first ${shown.length}, search to narrow down` : "");
}
$("lv-search").addEventListener("input", () => { clearTimeout(LV.st); LV.st = setTimeout(lvRenderParams, 150); });
$("lv-diff").addEventListener("change", lvRenderParams);
$("lv-ptable").addEventListener("input", (e) => {
  if (!e.target.classList.contains("lv-pval")) return;
  const tr = e.target.closest("tr");
  tr.querySelector(".lv-pset").disabled = e.target.value.trim() === e.target.dataset.orig;
});
$("lv-ptable").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && e.target.classList.contains("lv-pval")) e.target.closest("tr").querySelector(".lv-pset").click();
});
$("lv-ptable").addEventListener("click", async (e) => {
  const tr = e.target.closest("tr");
  if (!tr) return;
  const doc = e.target.closest(".lv-doc");
  if (doc) { doc.classList.toggle("open"); return; }
  if (e.target.classList.contains("lv-puse")) {
    const inp = tr.querySelector(".lv-pval"), mv = lvMissionParams()[tr.dataset.name];
    inp.value = String(mv); inp.dispatchEvent(new Event("input", { bubbles: true })); inp.focus();
    return;
  }
  if (!e.target.classList.contains("lv-pset")) return;
  const name = tr.dataset.name, inp = tr.querySelector(".lv-pval"), v = inp.value.trim();
  if (v === "" || Number.isNaN(Number(v))) { setResult("lv-param-result", { ok: false, message: `${name}: "${v}" is not a number` }); return; }
  e.target.disabled = true;
  setResult("lv-param-result", null, `Setting ${name} = ${v}…`);
  const r = await api("/api/live/set", { name, value: Number(v) });
  setResult("lv-param-result", r);
  const p = LV.params.find((x) => x.name === name);
  if (p && r.value != null) p.value = r.value;
  lvRenderParams();
});

/* ---------------------------------------------------------------- aircraft computer + camera */
const PI = { busy: false, camBusy: false, last: 0, lastCam: 0, frame: null };
function lvPiAddr() {
  const m = /^tcp:([^:]+):\d+$/.exec(lvUrl());
  if (m) return m[1];
  return (P && P.link && P.link.pi_address) || "10.42.0.1";
}
async function lvPiTick() {
  if (!LV.on) return;
  const now = Date.now();
  if (!PI.busy && now - PI.last > 2000) { PI.busy = true; PI.last = now; lvPiStatus().finally(() => { PI.busy = false; }); }
  if (!PI.camBusy && now - PI.lastCam > 1000) { PI.camBusy = true; PI.lastCam = now; lvCamera().finally(() => { PI.camBusy = false; }); }
}
async function lvPiStatus() {
  const addr = lvPiAddr(), st = $("lv-pi-status");
  let r;
  try { r = await api("/api/pi/status", { address: addr }); } catch (e) { r = { ok: false, message: String(e) }; }
  if (!r || !r.ok) {
    st.className = "lv-status err"; st.querySelector("b").textContent = `Aircraft computer at ${addr}: no answer`;
    st.querySelector("span").textContent = (r && r.message) || ""; $("lv-pi-chips").innerHTML = ""; lvDets(null); return;
  }
  const a = r.aircraft || {};
  st.className = "lv-status ok";
  st.querySelector("b").textContent = `Aircraft computer ${r.hostname || ""} (${addr})`;
  st.querySelector("span").textContent = `software ${r.software || "?"} · ${r.program_running ? "flight program running" : "flight program NOT running"} · ${r.flights} flight(s) stored · ${r.free_mb != null ? r.free_mb + " MB free" : ""}`;
  const chips = [
    [r.program_running, "flight program"],
    [!!a.mode, a.mode ? `flight controller link (${a.mode})` : "no flight controller link"],
    [PI.frame || (a.camera_frame_age_s != null && a.camera_frame_age_s < 5), PI.frame ? "camera picture" : "no camera picture"],
    [a.have_fix, a.have_fix ? "GPS fix" : "no GPS fix"], [!a.recording ? null : true, a.recording ? "RECORDING" : "not recording (on the ground)"],
    [a.cpu_temp_c == null ? null : a.cpu_temp_c < 75, a.cpu_temp_c == null ? "CPU –" : `CPU ${Math.round(a.cpu_temp_c)} °C`],
  ];
  $("lv-pi-chips").innerHTML = chips.map(([ok, t]) => `<span class="chip ${ok == null ? "off" : ok ? "ok" : "err"}">${esc(t)}</span>`).join("")
    + (a.warnings || []).map((w) => `<span class="chip err">${esc(w)}</span>`).join("");
  if (!PI.frame) lvDets(null);
}
function lvDets(pv) {
  LV.snapPi = pv;
  const ul = $("lv-dets"), boxes = $("lv-boxes");
  if (!pv) { ul.innerHTML = `<li class="meta">${PI.frame ? "No detector result for this picture yet" : "Nothing: no camera picture"}</li>`; boxes.innerHTML = ""; return; }
  const d = pv.detections || [];
  const by = {};
  for (const x of d) { const g = by[x.label] || (by[x.label] = { n: 0, best: 0 }); g.n += 1; g.best = Math.max(g.best, x.score); }
  const rows = Object.entries(by).sort((a, b) => b[1].n - a[1].n);
  ul.innerHTML = rows.length ? rows.map(([k, g]) => `<li class="warn">${esc(k)} × ${g.n} <span class="meta">best ${Math.round(g.best * 100)} %</span></li>`).join("")
    + `<li class="meta">model: ${pv.ms} ms per picture</li>`
    : `<li class="meta">Nothing detected (model ran in ${pv.ms} ms)</li>`;
  lvDrawBoxes(pv);
}
function lvDrawBoxes(pv) {
  const img = $("lv-cam-img"), boxes = $("lv-boxes");
  if (!pv || img.hidden || !img.naturalWidth) { boxes.innerHTML = ""; return; }
  // the picture is letterboxed (object-fit: contain): place boxes on the drawn area
  const W = img.clientWidth, H = img.clientHeight, s = Math.min(W / img.naturalWidth, H / img.naturalHeight);
  const dw = img.naturalWidth * s, dh = img.naturalHeight * s, ox = (W - dw) / 2, oy = (H - dh) / 2;
  const pos = (b) => `left:${ox + b[0] * dw}px;top:${oy + b[1] * dh}px;width:${(b[2] - b[0]) * dw}px;height:${(b[3] - b[1]) * dh}px`;
  let html = pv.roi ? `<div class="lv-roi" style="${pos(pv.roi)}" title="detection region"></div>` : "";
  html += (pv.detections || []).map((x) => `<div class="lv-box" style="${pos(x.box)}"><span>${esc(x.label)} ${Math.round(x.score * 100)}%</span></div>`).join("");
  boxes.innerHTML = html;
}
async function lvCamera() {
  const addr = lvPiAddr();
  try {
    const r = await fetch(`/api/pi/camera.jpg?address=${encodeURIComponent(addr)}&t=${Date.now()}`);
    if (r.ok) {
      const url = URL.createObjectURL(await r.blob());
      const img = $("lv-cam-img"), old = img.src;
      let pv = null;
      try { pv = JSON.parse(r.headers.get("X-SILM-Detections") || "null"); } catch (e) {}
      img.onload = () => lvDets(pv);
      img.src = url; img.hidden = false; $("lv-cam-msg").hidden = true; PI.frame = true;
      if (old.startsWith("blob:")) setTimeout(() => URL.revokeObjectURL(old), 2000);
      return;
    }
    const j = await r.json().catch(() => ({}));
    lvNoPicture(r.status === 503 ? "No camera picture: no camera connected yet, or it is still starting (the SIYI camera plugs into the Pi's Ethernet port)." : (j.message || "No answer from the aircraft computer."));
  } catch (e) { lvNoPicture("No answer from the aircraft computer: " + e); }
}
function lvNoPicture(msg) {
  $("lv-cam-img").hidden = true; $("lv-boxes").innerHTML = ""; PI.frame = null;
  const m = $("lv-cam-msg"); m.hidden = false; m.textContent = msg;
}
setInterval(lvPiTick, 500);
