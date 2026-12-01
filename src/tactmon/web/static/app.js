/* Tact monitor single-page UI. Plain JS, no build step, no CDN.
 * Data flow: WebSocket pushes a state snapshot (<= 10 / s). Between pushes the clocks are
 * extrapolated locally (x server "rate") so the bar glides in real time. All text comes from
 * strings.vi.js; the server only returns stable codes. */
(function () {
  "use strict";
  const V = window.VI;
  const MINUS = "−";

  // ------------------------------------------------------------------ helpers
  function t(path, params) {
    let v = path.split(".").reduce((o, k) => (o == null ? o : o[k]), V);
    if (typeof v !== "string") return path;
    if (params) v = v.replace(/\{(\w+)\}/g, (_, k) => (params[k] != null ? params[k] : ""));
    return v;
  }
  const $ = (s, r) => (r || document).querySelector(s);
  function h(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "class") e.className = v;
      else if (k === "html") e.innerHTML = v;
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else if (k === "value") e.value = v;
      else if (k === "checked") e.checked = !!v;
      else e.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat()) if (kid != null && kid !== false) e.append(kid.nodeType ? kid : document.createTextNode(kid));
    return e;
  }
  // null-safe append: DOM append(null) would print the text "null"
  function add(parent, ...kids) {
    for (const kid of kids.flat()) if (kid != null && kid !== false) parent.append(kid.nodeType ? kid : document.createTextNode(kid));
  }
  const ICON = {
    gear: '<path d="M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
    pin: '<path d="M12 17v5"/><path d="M9 3h6l-1 7 3 3v2H7v-2l3-3-1-7z"/>',
    vol: '<path d="M11 5 6 9H2v6h4l5 4V5z"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/><path d="M19 5a10 10 0 0 1 0 14"/>',
    mute: '<path d="M11 5 6 9H2v6h4l5 4V5z"/><path d="m22 9-6 6"/><path d="m16 9 6 6"/>',
    power: '<path d="M18.4 6.6a9 9 0 1 1-12.8 0"/><path d="M12 2v10"/>',
    help: '<circle cx="12" cy="12" r="10"/><path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3"/><path d="M12 17h.01"/>',
    info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>',
    play: '<path d="M6 4l14 8-14 8z"/>',
    stop: '<rect x="5" y="5" width="14" height="14" rx="2"/>',
    pause: '<rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/>',
    resume: '<path d="M5 12l5 5L20 7"/>',
    compact: '<polyline points="4 14 10 14 10 20"/><polyline points="20 10 14 10 14 4"/><line x1="14" y1="10" x2="21" y2="3"/><line x1="3" y1="21" x2="10" y2="14"/>',
    expand: '<polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><line x1="21" y1="3" x2="14" y2="10"/><line x1="3" y1="21" x2="10" y2="14"/>',
    plus: '<line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/>',
    swap: '<polyline points="17 1 21 5 17 9"/><path d="M3 11V9a4 4 0 0 1 4-4h14"/><polyline points="7 23 3 19 7 15"/><path d="M21 13v2a4 4 0 0 1-4 4H3"/>',
  };
  const icon = (n) => h("span", { html: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICON[n]}</svg>`, style: "display:inline-flex" });

  const nf = (nd) => new Intl.NumberFormat("vi-VN", { minimumFractionDigits: nd, maximumFractionDigits: nd });
  const NF0 = nf(0), NF1 = nf(1), NF2 = nf(2);
  const num = (v, nd = 1) => { if (v == null) return "—"; if (Math.abs(v) < 0.5 * Math.pow(10, -nd)) v = 0; return (nd === 0 ? NF0 : nd === 2 ? NF2 : NF1).format(v); };
  const signed = (v, nd = 0) => (v == null ? "—" : v > 0 ? "+" + num(v, nd) : v < 0 ? MINUS + num(-v, nd) : num(0, nd));
  const secs = (v, nd = 1) => (v == null ? "—" : num(v, nd) + " " + V.units.s);
  const pad = (n) => String(n).padStart(2, "0");
  function mmss(s) { s = Math.max(0, Math.floor(s)); return pad(Math.floor(s / 60)) + ":" + pad(s % 60); }
  function dur(s) {
    s = Math.max(0, Math.floor(s));
    const hh = Math.floor(s / 3600);
    return hh ? hh + ":" + pad(Math.floor((s % 3600) / 60)) + ":" + pad(s % 60) : mmss(s);
  }

  // ------------------------------------------------------------------- state
  const st = {
    cfg: null, snap: null, snapAt: 0, online: false, everConnected: false, ws: null,
    charts: {}, chartVer: {}, activePid: null, muted: false,
    admin: { token: null, mustChange: false, idleS: 120, lastUse: 0 },
    level: {}, lastBeep: {}, structKey: "", modalStack: [], pinned: false,
    tzFmt: null, summaryOpen: false,
    compact: true,  // compact operating screen is the default every time the app opens
    lastProduct: {},
  };
  try { st.muted = localStorage.getItem("tact.muted") === "1"; } catch (e) { /* storage blocked */ }
  Sound.setMuted(st.muted);

  // --------------------------------------------------------------------- API
  async function api(method, path, body, opts) {
    const headers = { "Content-Type": "application/json" };
    if (opts && opts.admin) headers["X-Admin-Token"] = st.admin.token || "";
    if (opts && opts.hub) headers["X-Hub-Token"] = opts.hub;
    let res;
    try {
      res = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
    } catch (e) {
      throw { code: "network", message: String(e) };
    }
    let data = null;
    try { data = await res.json(); } catch (e) { /* empty body */ }
    if (!res.ok) {
      const err = { status: res.status, code: (data && data.error) || "unknown", message: (data && data.message) || res.statusText, data };
      if (opts && opts.admin && (err.code === "token_invalid")) { st.admin.token = null; }
      throw err;
    }
    if (opts && opts.admin) st.admin.lastUse = performance.now();
    return data;
  }
  function errText(e) {
    const key = "errors." + e.code;
    const tpl = t(key, { message: e.message });
    return tpl === key ? t("errors.unknown", { message: e.message }) : tpl;
  }
  function toast(msg, isErr) {
    const root = $("#toast-root");
    const n = h("div", { class: "toast" + (isErr ? " err" : ""), role: "status" }, msg);
    root.append(n);
    setTimeout(() => n.remove(), isErr ? 5000 : 2600);
  }
  async function act(fn, okMsg) {
    try { const r = await fn(); if (okMsg) toast(okMsg); return r; } catch (e) { toast(errText(e), true); throw e; }
  }

  // ----------------------------------------------------------------- modal
  function openModal(build, opts) {
    const root = $("#modal-root");
    const close = () => { wrap.remove(); st.modalStack = st.modalStack.filter((m) => m !== entry); if (opts && opts.onClose) opts.onClose(); };
    const dlg = h("div", { class: "dlg" + (opts && opts.wide ? " wide" : "") + (opts && opts.xl ? " xl" : ""), role: "dialog", "aria-modal": "true" });
    const wrap = h("div", { class: "modal" }, dlg);
    const entry = { close, dismissible: !(opts && opts.sticky), wrap };
    build(dlg, close);
    root.append(wrap);
    st.modalStack.push(entry);
    const first = dlg.querySelector("[data-autofocus]") || dlg.querySelector("input,button,textarea");
    if (first) first.focus();
    return entry;
  }
  function closeTopModal() {
    const m = st.modalStack[st.modalStack.length - 1];
    if (m && m.dismissible) m.close();
  }

  // ---------------------------------------------------------------- top bar
  function buildTopbar() {
    const bar = $("#topbar");
    bar.replaceChildren(
      h("div", { class: "brand" }, t("app.title")),
      h("div", { class: "topinfo" },
        h("span", { id: "tb-line-w" }, h("span", { class: "k" }, t("top.line")), h("span", { class: "v", id: "tb-line" }, "—")),
        h("span", { id: "tb-station-w" }, h("span", { class: "k" }, t("top.station")), h("span", { class: "v", id: "tb-station" }, "—")),
        h("span", { id: "tb-shift-w" }, h("span", { class: "k" }, t("top.shift")), h("span", { class: "v", id: "tb-shift" }, "—")),
        h("span", { id: "tb-started-w" }, h("span", { class: "k" }, t("top.started")), h("span", { class: "v num", id: "tb-started" }, "—")),
        h("span", { id: "tb-link-w", hidden: true }, h("span", { class: "k" }, t("line.link")), h("span", { class: "v", id: "tb-link" }, "—")),
        ),
      h("div", { class: "clock num", id: "tb-clock" }, "--:--:--"),
      h("div", { class: "icons" },
        h("button", { class: "ibtn", id: "btn-ui", onclick: toggleUi }, icon("expand")),
        h("button", { class: "ibtn", id: "btn-pin", title: t("top.pin"), "aria-label": t("top.pin"), "aria-pressed": "false", onclick: togglePin }, icon("pin")),
        h("button", { class: "ibtn", id: "btn-sound", onclick: toggleSound }, icon("vol")),
        h("button", { class: "ibtn", title: t("top.help"), "aria-label": t("top.help"), onclick: showHelp }, icon("help")),
        h("button", { class: "ibtn", title: t("top.about"), "aria-label": t("top.about"), onclick: showAbout }, icon("info")),
        h("button", { class: "ibtn", title: t("top.settings"), "aria-label": t("top.settings"), onclick: openSettings }, icon("gear")),
        h("button", { class: "ibtn danger", id: "btn-endshift", title: t("top.endShift"), onclick: confirmEndShift }, icon("power"), h("span", {}, t("top.endShift")))));
    updateSoundButton();
    updatePinButton();
    updateUiButton();
  }
  // --- compact / full operating screen (only the operating screen is affected; dialogs are always full size)
  function applyUiMode() {
    const mode = st.compact && st.snap && st.snap.shift ? "compact" : "full";
    if (document.body.dataset.ui !== mode) { document.body.dataset.ui = mode; st.chartDirty = true; }
    if (windowState() !== st.winState) scheduleFit();
  }
  // --- the window follows the screen density. Chromium's app window on the Pi has no desktop client to resize it,
  //     but the page may resize its own window (checked on the Pi: labwc / Wayland). With a window client
  //     (Windows) the client does it and the page stays out of the way.
  function windowState() { return !(st.snap && st.snap.shift) ? "idle" : st.compact ? "compact" : "full"; }
  let fitTimer = null, fitTries = 0;
  // one pending run at most: the state arrives many times a second, and restarting the timer each time would never let it fire
  function scheduleFit(delay = 150) { if (fitTimer) return; fitTimer = setTimeout(() => { fitTimer = null; fitWindow(); }, delay); }
  function fitWindow() {
    if (!st.cfg || st.cfg.window_client || st.noFit || typeof window.resizeTo !== "function") return;
    const availW = screen.availWidth || 1280, availH = screen.availHeight || 800;
    // opened maximised or as a kiosk: the window already is the screen, leave it alone
    if (st.winState === undefined && !document.fullscreenElement && innerWidth >= availW - 2 && innerHeight >= availH - 2) { st.noFit = true; return; }
    const state = windowState();
    if (state === "full") {
      // A window cannot be moved on Wayland, so growing it would push its bottom off the screen: use the whole screen.
      // The toggle button is a user action, which is what the browser requires for full screen.
      st.winState = state;
      if (!document.fullscreenElement && document.documentElement.requestFullscreen) {
        document.documentElement.requestFullscreen().catch(() => window.resizeTo(Math.min(1280, availW), Math.min(800, availH)));
      }
      return;
    }
    if (document.fullscreenElement) {                // leaving the full screen: the window comes back at its old size, then is fitted
      document.exitFullscreen().then(() => scheduleFit(300)).catch(() => {});
      return;
    }
    let w = 820, hgt = 560;                          // idle: the "no shift" screen
    if (state === "compact") {                        // just the panels: measure the lowest one, nothing is guessed
      const stage = $("#stage"), panels = [...document.querySelectorAll("#stage .panel")];
      if (!panels.length) { if (fitTries++ < 10) scheduleFit(200); return; }
      const bottom = Math.max(...panels.map((p) => p.getBoundingClientRect().bottom)) + (stage ? stage.scrollTop : 0);
      w = 820; hgt = Math.ceil(bottom + 8);
    }
    w = Math.min(w, Math.floor(availW * 0.98));
    hgt = Math.min(hgt, Math.floor(availH * 0.94));  // never taller than the screen (title bar and panel come on top)
    fitTries = 0; st.winState = state;
    if (Math.abs(innerWidth - w) > 4 || Math.abs(innerHeight - hgt) > 4) {
      window.resizeTo(w + (outerWidth - innerWidth), hgt + (outerHeight - innerHeight));
      if (state === "compact") setTimeout(() => { if (windowState() === "compact") fitWindow(); }, 400);  // layout settles after the resize
    }
  }
  function updateUiButton() {
    const b = $("#btn-ui"); if (!b) return;
    b.replaceChildren(icon(st.compact ? "expand" : "compact"));
    b.title = st.compact ? t("top.toFull") : t("top.toCompact");
    b.setAttribute("aria-label", b.title);
    b.setAttribute("aria-pressed", st.compact ? "true" : "false");
  }
  function postWindowMode() {
    const n = st.cfg ? st.cfg.positions.length : 1;
    api("POST", "/api/v1/window/mode", { mode: st.compact ? "compact" : "full", positions: n }).catch(() => {});
  }
  // Esc leaves the full screen: that is the same as pressing the "smaller" button
  document.addEventListener("fullscreenchange", () => {
    if (!document.fullscreenElement && st.compact === false && st.snap && st.snap.shift) {
      st.compact = true; applyUiMode(); updateUiButton(); postWindowMode(); st.chartDirty = true;
    }
  });
  function toggleUi() {
    st.compact = !st.compact;
    applyUiMode(); updateUiButton(); postWindowMode();
    st.chartDirty = true;
    scheduleFit();
  }
  function updateSoundButton() {
    const b = $("#btn-sound"); if (!b) return;
    const on = !st.muted;
    b.replaceChildren(icon(on ? "vol" : "mute"));
    b.title = b.ariaLabel = on ? t("top.soundOn") : t("top.soundOff");
    b.setAttribute("aria-label", b.title);
    b.setAttribute("aria-pressed", on ? "false" : "true");
  }
  function toggleSound() {
    Sound.unlock();
    st.muted = !st.muted;
    Sound.setMuted(st.muted);
    try { localStorage.setItem("tact.muted", st.muted ? "1" : "0"); } catch (e) { /* ignore */ }
    updateSoundButton();
  }
  function updatePinButton() {
    const b = $("#btn-pin"); if (!b) return;
    const sup = st.cfg && st.cfg.pin_supported;
    b.classList.toggle("disabled", !sup);
    b.setAttribute("aria-pressed", st.pinned ? "true" : "false");
    b.title = sup ? (st.pinned ? t("top.unpin") : t("top.pin")) : t("top.pinUnsupported");
    b.setAttribute("aria-label", b.title);
  }
  async function togglePin() {
    if (!(st.cfg && st.cfg.pin_supported)) { toast(t("top.pinUnsupported"), true); return; }
    try { const r = await api("POST", "/api/v1/window/pin", { on_top: !st.pinned }); st.pinned = !!r.on_top; updatePinButton(); toast(st.pinned ? t("top.pinOn") : t("top.pinOff")); }
    catch (e) { toast(errText(e), true); }
  }
  function showHelp() {
    openModal((d, close) => {
      add(d, h("h2", {}, t("dlg.help")),
        h("div", { class: "keys" }, V.keys.flatMap(([k, v]) => [h("span", { class: "kbd" }, k), h("span", {}, v)])),
        h("div", { class: "row" }, h("button", { class: "btn blue", "data-autofocus": "1", onclick: close }, t("btn.close"))));
    });
  }
  function showAbout() {
    const c = st.cfg || {};
    openModal((d, close) => {
      add(d, h("h2", {}, t("dlg.about")),
        h("p", { class: "about-name" }, t("app.title")),
        h("p", { class: "hint" }, t("about.purpose")),
        h("div", { class: "keys" },
          h("span", { class: "k" }, t("about.version")), h("span", { class: "v num" }, c.version || "—"),
          h("span", { class: "k" }, t("about.line")), h("span", { class: "v" }, c.line_name || "—"),
          h("span", { class: "k" }, t("about.station")), h("span", { class: "v" }, c.station_name || "—")),
        h("p", { class: "hint" }, t("about.data")),
        h("div", { class: "row" }, h("button", { class: "btn blue", "data-autofocus": "1", onclick: close }, t("btn.close"))));
    });
  }

  // ----------------------------------------------------------------- panels
  function panelHTML(pos) {
    // each tile has a full label (full UI) and a shorter one (compact UI); CSS shows one of them
    const mk = (key, cls, hintKey) => h("div", { class: "tile " + (cls || ""), "data-k": key },
      h("span", { class: "k" }, h("span", { class: "kf" }, t("label." + key)), h("span", { class: "kc" }, t("labelShort." + key))),
      h("span", { class: "v num", "data-r": key }, "—"),
      h("span", { class: "h" }, hintKey ? t("label." + hintKey) : ""));
    return h("section", { class: "panel", "data-pid": pos.id, "data-alert": "idle", tabindex: "-1", onclick: () => setActive(pos.id) },
      h("div", { class: "p-head" },
        h("div", { class: "p-name" }, pos.name),
        h("div", { class: "chip idle", "data-r": "chip" }, t("state.idle")),
        h("div", { class: "p-sub" },
          h("button", { class: "kv worker-btn", title: t("dlg.changeWorkerTitle"), "aria-label": t("dlg.changeWorkerTitle"), onclick: (ev) => { ev.stopPropagation(); openChangeWorker(pos.id); } },
            h("span", { class: "k" }, t("label.worker")), h("span", { class: "v", "data-r": "worker" }, "—"), icon("swap")),
          h("div", { class: "kv" }, h("span", { class: "k" }, t("label.product")), h("span", { class: "v", "data-r": "product" }, "—")),
          h("div", { class: "kv" }, h("span", { class: "k" }, t("label.targetTact")), h("span", { class: "v blue num", "data-r": "tact" }, "—")))),
      h("div", { class: "hero", "data-level": "idle", "data-r": "hero" },
        h("div", { class: "hero-row" },
          h("span", { class: "hero-val num", "data-r": "hval" }, "—"),
          h("span", { class: "hero-unit", "data-r": "hunit" }, ""),
          h("span", { class: "hero-lbl", "data-r": "hlbl" }, ""),
          h("span", { class: "hero-side num", "data-r": "hside" }, "")),
        h("div", { class: "hero-hint", "data-r": "hhint" }, ""),
        h("div", { class: "bar", role: "progressbar" }, h("div", { class: "bar-fill", "data-r": "fill" }))),
      h("div", { class: "metrics" },
        h("div", { class: "mrow r1" },
          mk("targetQty", "blue"),
          mk("actualQty"),
          mk("qtyDiff"),
          mk("tactDiff", "", "tactDiffHint")),
        h("div", { class: "mrow r2" },
          mk("workerCycle", "blue", "workerCycleHint"),
          mk("operating", "", "operatingHint"),
          mk("downtime", "", "downtimeHint"))),
      h("div", { class: "chart-box" },
        h("div", { class: "chart-top" },
          h("span", { class: "ttl" }, t("chart.title")),
          h("span", { class: "pill", "data-r": "noise" }, ""),
          h("span", { class: "pill amber", "data-r": "abn" }, "")),
        h("div", { class: "canvas-wrap" }, h("canvas", { "data-r": "canvas" })),
        h("div", { class: "legend", html:
          `<span><i class="lg-dot" style="background:var(--ok)"></i>≤ ${t("chart.target").toLowerCase()}</span>` +
          `<span><i class="lg-dot" style="background:var(--red)"></i>&gt; ${t("chart.target").toLowerCase()}</span>` +
          `<span><i class="lg-ring"></i>${t("chart.abnormal")}</span><span><i class="lg-x">×</i>${t("chart.noise")}</span>` +
          `<span><i class="lg-line" style="border-color:var(--blue)"></i>${t("chart.target")}</span>` +
          `<span><i class="lg-line" style="border-color:var(--ok)"></i>${t("chart.avg")}</span>` +
          `<span><i class="lg-dash"></i>${t("chart.floor")} / ${t("chart.ceiling")}</span>` })),
      h("div", { class: "actions", "data-r": "actions" }));
  }

  function buildStage() {
    const stage = $("#stage");
    const snap = st.snap;
    const layout = st.cfg.layout;
    const posList = st.cfg.positions;
    const key = JSON.stringify([!!(snap && snap.shift), posList.map((p) => p.id + p.name), layout]);
    if (key === st.structKey) return;
    st.structKey = key;
    stage.dataset.layout = layout;
    if (!snap || !snap.shift) {
      stage.dataset.n = "1";
      stage.replaceChildren(h("div", { class: "empty-stage" }, h("div", {},
        h("h1", {}, t("noShift.title")), h("p", {}, t("noShift.hint")),
        h("button", { class: "btn primary big", id: "btn-startshift", onclick: openStartShift }, icon("play"), t("noShift.start")))));
      return;
    }
    stage.dataset.n = String(Math.min(4, posList.length));
    stage.replaceChildren(...posList.map(panelHTML));
    if (!st.activePid || !posList.some((p) => p.id === st.activePid)) st.activePid = posList[0].id;
    markActive();
    for (const p of posList) { delete st.chartVer[p.id]; }
  }
  function setActive(pid) { st.activePid = pid; markActive(); }
  function markActive() {
    document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("active", p.dataset.pid === st.activePid && document.querySelectorAll(".panel").length > 1));
  }

  // ------------------------------------------------------------ live render
  function levelFor(s, remaining) {
    if (s.state === "idle") return "idle";
    if (s.state === "hold") return "hold";
    if (s.on_break) return "break";
    const a = st.cfg.alerts, tg = s.target_tact_s;
    const orange = Math.min(a.orange_s, a.orange_max_frac * tg), red = Math.min(a.red_s, a.red_max_frac * tg);
    if (remaining <= 0) return "overdue";
    if (remaining <= red) return "red";
    if (remaining <= orange) return "orange";
    return "ok";
  }
  function setText(node, txt) { if (node && node.textContent !== txt) node.textContent = txt; }

  function render() {
    const snap = st.snap;
    if (!snap || !st.cfg) return;
    const dt = ((performance.now() - st.snapAt) / 1000) * (snap.rate || 1);
    // top bar
    const now = new Date(Date.parse(snap.now_utc) + dt * 1000);
    setText($("#tb-clock"), st.tzFmt.format(now));
    setText($("#tb-line"), snap.line_name || "—");
    setText($("#tb-station"), snap.station_name || "—");
    const ln = snap.line;
    const linkW = $("#tb-link-w"); if (linkW) linkW.hidden = !(ln && ln.paired);
    if (ln && ln.paired) {
      const lk = $("#tb-link"); lk.className = "v " + (ln.connected ? "link-ok" : "link-bad");
      setText(lk, ln.connected ? t("line.connected") : t("line.disconnected", { n: ln.outbox }));
    }
    applyUiMode();
    setText($("#tb-shift"), snap.shift ? snap.shift.profile_name : t("top.noShift"));
    setText($("#tb-started"), snap.shift ? st.tzFmt.format(new Date(snap.shift.started_utc)).slice(0, 5) : "—");
    const endBtn = $("#btn-endshift"); if (endBtn) endBtn.hidden = !snap.shift;
    for (const id of ["#tb-shift-w", "#tb-started-w"]) { const w = $(id); if (w) w.hidden = !snap.shift; }

    for (const s of snap.positions) {
      const panel = $(`.panel[data-pid="${s.position_id}"]`);
      if (!panel) continue;
      const q = (r) => panel.querySelector(`[data-r="${r}"]`);
      const running = s.state === "running" && !s.on_break;
      const elapsed = s.cycle_elapsed_s + (running ? dt : 0);
      const remaining = s.target_tact_s != null ? s.target_tact_s - elapsed : null;
      const level = levelFor(s, remaining);
      const operating = s.operating_s + (running ? dt : 0);
      const holdLive = s.state === "hold" && !s.on_break;
      const downtime = s.downtime_s + (holdLive ? dt : 0);
      const holdElapsed = s.hold_elapsed_s != null ? s.hold_elapsed_s + (holdLive ? dt : 0) : null;
      const breakLeft = s.on_break ? Math.max(0, s.break_remaining_s - dt) : null;
      const changeover = s.changeover_s + (s.state === "idle" && s.had_run ? dt : 0);

      panel.dataset.alert = level;
      // header
      setText(q("product"), s.product_code ? `${s.product_code} · ${s.product_name}` : "—");
      setText(q("worker"), s.worker_name ? `${s.worker_code} · ${s.worker_name}` : "—");
      if (s.product_code) st.lastProduct[s.position_id] = s.product_code;
      setText(q("tact"), s.target_tact_s != null ? secs(s.target_tact_s, s.target_tact_s % 1 ? 1 : 0) : "—");
      let chipKey = s.state === "hold" ? "hold" : s.on_break ? "break" : s.state === "running" ? "running" : s.had_run ? "changeover" : "idle";
      const chip = q("chip");
      chip.className = "chip " + chipKey;
      setText(chip, chipKey === "break" ? `${t("state.break")} – ${t("hero.breakLeft", { time: mmss(breakLeft) })}` : t("state." + chipKey));

      // hero
      const hero = q("hero"); hero.dataset.level = level;
      const hv = q("hval"), hu = q("hunit"), hl = q("hlbl"), hs = q("hside"), hh = q("hhint");
      hv.classList.remove("text");
      if (level === "ok" || level === "orange" || level === "red") {
        setText(hv, String(Math.ceil(remaining))); setText(hu, V.units.s); setText(hl, t("hero.remaining"));
        setText(hs, t("hero.elapsed", { a: secs(elapsed, 0), b: secs(s.target_tact_s, s.target_tact_s % 1 ? 1 : 0) })); setText(hh, "");
      } else if (level === "overdue") {
        setText(hv, "+" + Math.floor(-remaining)); setText(hu, V.units.s); setText(hl, t("hero.late"));
        setText(hs, t("hero.elapsed", { a: secs(elapsed, 0), b: secs(s.target_tact_s, 0) })); setText(hh, t("hero.overdueHint"));
      } else if (level === "break") {
        hv.classList.add("text"); setText(hv, t("hero.break")); setText(hu, ""); setText(hl, t("hero.breakLeft", { time: mmss(breakLeft) }));
        setText(hs, ""); setText(hh, s.state === "running" ? t("hero.elapsed", { a: secs(s.cycle_elapsed_s, 0), b: secs(s.target_tact_s, 0) }) + " (tạm dừng)" : "");
      } else if (level === "hold") {
        hv.classList.add("text"); setText(hv, t("hero.hold")); setText(hu, ""); setText(hl, mmss(holdElapsed || 0));
        setText(hs, ""); setText(hh, t("hero.holdFor", { time: mmss(holdElapsed || 0) }));
      } else {
        hv.classList.add("text");
        setText(hv, s.had_run ? t("state.changeover") : t("hero.idle")); setText(hu, ""); setText(hl, "");
        setText(hs, ""); setText(hh, s.had_run ? t("hero.changeoverHint", { time: mmss(changeover) }) : t("hero.idleHint"));
      }
      const pct = s.target_tact_s != null ? Math.max(0, Math.min(1, remaining / s.target_tact_s)) : 0;
      const fill = q("fill"); const w = (level === "overdue" ? 100 : pct * 100).toFixed(1) + "%"; if (fill.style.width !== w) fill.style.width = w;

      // metrics
      const set = (key, txt, cls) => {
        const tile = panel.querySelector(`.tile[data-k="${key}"]`);
        setText(tile.querySelector(".v"), txt);
        if (cls !== undefined) tile.className = "tile " + cls;
      };
      set("targetQty", num(s.target_qty, 0), "blue");
      set("actualQty", num(s.actual_qty, 0), "");
      set("qtyDiff", signed(s.qty_diff, 0), s.qty_diff >= 0 ? "good" : "bad");
      set("tactDiff", s.tact_diff_s == null ? "—" : signed(s.tact_diff_s, 1) + " " + V.units.s, s.tact_diff_s == null ? "" : s.tact_diff_s <= 0 ? "good" : "bad");
      set("workerCycle", s.worker_cycle_s == null ? "—" : secs(s.worker_cycle_s, 1), "blue");
      set("operating", dur(operating), "");
      set("downtime", dur(downtime), downtime > 0 ? "amber" : "");
      setText(q("noise"), `${t("label.noise")}: ${s.noise_count}`);
      setText(q("abn"), `${t("label.abnormal")}: ${s.abnormal_count}`);
      q("abn").hidden = s.abnormal_count === 0;

      // actions (rebuilt only when the state changes)
      const actions = q("actions");
      const ak = s.state;
      if (actions.dataset.k !== ak) { actions.dataset.k = ak; buildActions(actions, s); }

      beepLogic(s.position_id, level);
    }
    // charts
    for (const s of snap.positions) fetchChartIfNeeded(s);
    drawCharts();
  }

  function buildActions(box, s) {
    const pid = s.position_id;
    box.replaceChildren();
    if (s.state === "idle") {
      // first start of the shift, or the next product after a changeover
      add(box, h("button", { class: "btn primary", onclick: () => openProductPicker(pid) }, icon("play"), s.had_run ? t("btn.startNext") : t("btn.start")));
    } else if (s.state === "running") {
      add(box,
        h("button", { class: "btn stop", onclick: () => confirmStop(pid) }, icon("swap"), t("btn.changeProduct")),
        h("button", { class: "btn hold", onclick: () => act(() => api("POST", `/api/v1/positions/${pid}/hold/start`)).catch(() => {}) }, icon("pause"), t("btn.hold")));
    } else {
      add(box, h("button", { class: "btn hold-end", onclick: () => openHoldEnd(pid) }, icon("resume"), t("btn.holdEnd")));
    }
  }

  // ----------------------------------------------------------------- charts
  async function fetchChartIfNeeded(s) {
    const pid = s.position_id;
    const have = st.chartVer[pid];
    if (have === s.chart_version || st.charts[pid + "_busy"]) return;
    st.charts[pid + "_busy"] = true;
    try {
      const d = await api("GET", `/api/v1/positions/${pid}/chart`);
      st.charts[pid] = d; st.chartVer[pid] = d.version;
    } catch (e) { /* retried on the next push */ }
    finally { st.charts[pid + "_busy"] = false; }
  }
  let lastDraw = 0;
  function drawCharts() {
    const now = performance.now();
    if (now - lastDraw < 250 && !st.chartDirty) return;
    lastDraw = now; st.chartDirty = false;
    if (!st.snap) return;
    for (const s of st.snap.positions) {
      const panel = $(`.panel[data-pid="${s.position_id}"]`); if (!panel) continue;
      const cv = panel.querySelector('[data-r="canvas"]'); if (!cv || cv.offsetParent === null) continue;
      const d = st.charts[s.position_id] || { points: [], noise: [] };
      TactChart.draw(cv, { points: d.points, noise: d.noise, workerAvg: s.worker_cycle_s, targetNow: s.target_tact_s }, V.chart);
    }
  }
  window.addEventListener("resize", () => { st.chartDirty = true; });

  // ------------------------------------------------------------------ beeps
  function beepLogic(pid, level) {
    const prev = st.level[pid];
    const nowS = performance.now() / 1000;
    if (level !== prev) {
      st.level[pid] = level;
      if (prev !== undefined && (level === "orange" || level === "red" || level === "overdue")) { Sound.play(level); st.lastBeep[pid] = nowS; }
      return;
    }
    const every = Sound.repeatEvery[level];
    if (every && nowS - (st.lastBeep[pid] || 0) >= every) { Sound.play(level); st.lastBeep[pid] = nowS; }
  }

  // ----------------------------------------------------------------- dialogs
  async function openStartShift() {
    Sound.unlock();
    let data, roster;
    try {
      [data, roster] = await Promise.all([api("GET", "/api/v1/profiles"), api("GET", "/api/v1/workers")]);
    } catch (e) { toast(errText(e), true); return; }
    let chosen = data.suggested_id != null ? data.suggested_id : (data.profiles[0] ? data.profiles[0].id : null);
    const picked = {};  // position id -> worker code
    const positions = st.cfg.positions;
    const need = st.cfg.require_worker;
    openModal((d, close) => {
      const list = h("div", { class: "choices", role: "radiogroup" });
      const startBtn = h("button", { class: "btn primary", "data-autofocus": "1", onclick: go }, icon("play"), t("btn.startShift"));
      const err = h("p", { class: "err", hidden: true });
      const ready = () => !need || positions.every((p) => picked[p.id]);
      const refresh = () => { startBtn.disabled = !ready(); };
      async function go() {
        try { await api("POST", "/api/v1/shift/start", { profile_id: chosen, workers: picked }); close(); }
        catch (e) { err.hidden = false; err.textContent = errText(e); }
      }
      const draw = () => {
        list.replaceChildren(...data.profiles.map((p) => h("button", {
          class: "choice", role: "radio", "aria-checked": String(p.id === chosen),
          onclick: () => { chosen = p.id; draw(); },
        },
          p.id === data.suggested_id ? h("span", { class: "tag" }, t("dlg.suggested")) : null,
          h("span", { class: "c1" }, p.name),
          p.start_time && p.end_time ? h("span", { class: "c2 num" }, `${p.start_time} – ${p.end_time}`) : null,
          h("span", { class: "c2 num" }, t("dlg.breaks") + ": " + (p.breaks.length ? p.breaks.map((b) => b.join("–")).join(", ") : t("dlg.noBreaks"))))));
      };
      draw();
      // one "who are you" list per position, from that position's roster
      const workerRows = positions.map((pos) => {
        const mine = roster.filter((w) => w.position_id === pos.id);
        const sel = h("select", { "aria-label": `${t("dlg.worker")} ${pos.name}`, disabled: mine.length === 0 },
          h("option", { value: "" }, mine.length ? t("dlg.pickWorker") : t("dlg.noWorkers")),
          ...mine.map((w) => h("option", { value: w.code }, `${w.code} · ${w.name}`)));
        sel.addEventListener("change", () => { picked[pos.id] = sel.value; refresh(); });
        return h("label", { class: "f" }, `${pos.name} – ${t("dlg.worker")}`, sel);
      });
      refresh();
      add(d, h("h2", {}, t("dlg.startShiftTitle")),
        h("p", { class: "hint" }, `${st.snap ? st.snap.line_name : ""} · ${st.snap ? st.snap.station_name : ""}`),
        h("h3", {}, t("dlg.workerTitle")),
        h("p", { class: "hint" }, need ? t("dlg.workerHint") : t("dlg.workerHintOptional")),
        h("div", { class: "grid2" }, ...workerRows),
        h("h3", {}, t("dlg.shiftTitle")),
        data.profiles.length ? h("p", { class: "hint" }, t("dlg.startShiftHint")) : h("p", { class: "hint" }, t("dlg.noProfiles")),
        data.profiles.length ? list : null,
        err,
        h("div", { class: "row" }, h("button", { class: "btn ghost", onclick: close }, t("btn.cancel")), startBtn));
    });
  }

  function posName(pid) { const p = st.cfg.positions.find((x) => x.id === pid); return p ? p.name : pid; }

  function lineLocked() {
    const ln = (st.snap && st.snap.line) || (st.cfg && st.cfg.line);
    return !!(ln && ln.paired);
  }
  function lockPane(pane) {
    pane.querySelectorAll("input,select,textarea,button").forEach((e) => { e.disabled = true; });
    pane.prepend(h("p", { class: "hint warn" }, t("line.managedHint")));
  }

  async function openChangeWorker(pid) {
    let roster;
    try { roster = await api("GET", `/api/v1/workers?position_id=${encodeURIComponent(pid)}`); } catch (e) { toast(errText(e), true); return; }
    const s = st.snap && st.snap.positions.find((x) => x.position_id === pid);
    const cur = s ? s.worker_code : "";
    openModal((d, close) => {
      const list = h("div", { class: "choices", role: "radiogroup" }, ...roster.map((w) => h("button", {
        class: "choice", role: "radio", "aria-checked": String(w.code === cur),
        onclick: async () => {
          if (w.code === cur) { close(); return; }
          try { await api("POST", `/api/v1/positions/${pid}/worker`, { worker_code: w.code }); close(); toast(t("dlg.handoverDone", { name: w.name })); }
          catch (e) { toast(errText(e), true); }
        },
      }, w.code === cur ? h("span", { class: "tag" }, t("dlg.currentWorker")) : null, h("span", { class: "c1" }, w.name), h("span", { class: "c2 num" }, w.code))));
      add(d, h("h2", {}, t("dlg.changeWorkerTitle") + " – " + posName(pid)), h("p", { class: "hint" }, t("dlg.changeWorkerHint")),
        roster.length ? list : h("p", { class: "hint" }, t("dlg.noWorkers")),
        h("div", { class: "row" }, h("button", { class: "btn ghost", "data-autofocus": "1", onclick: close }, t("btn.cancel"))));
    });
  }

  async function openProductPicker(pid) {
    Sound.unlock();
    let products;
    try { products = await api("GET", "/api/v1/products"); } catch (e) { toast(errText(e), true); return; }
    const lineCur = st.snap && st.snap.line && st.snap.line.paired && st.snap.line.mode === "flow" ? st.snap.line.current_product : null;
    let chosen = lineCur && products.some((p) => p.code === lineCur) ? lineCur : null;  // flow line: the line's product is preselected
    openModal((d, close) => {
      const grid = h("div", { class: "choices", role: "radiogroup" });
      const startBtn = h("button", { class: "btn primary", disabled: !chosen, "data-autofocus": "1", onclick: go }, icon("play"), t("btn.start"));
      async function go() {
        if (!chosen) return;
        try { await api("POST", `/api/v1/positions/${pid}/start`, { product_code: chosen }); close(); } catch (e) { toast(errText(e), true); }
      }
      const draw = () => {
        grid.replaceChildren(...products.map((p) => h("button", {
          class: "choice", role: "radio", "aria-checked": String(p.code === chosen),
          onclick: () => { chosen = p.code; startBtn.disabled = false; draw(); }, ondblclick: go,
        }, p.code === lineCur ? h("span", { class: "tag" }, t("line.lineProduct")) : (p.code === st.lastProduct[pid] ? h("span", { class: "tag" }, t("dlg.lastProduct")) : null),
          h("span", { class: "c1" }, p.code), h("span", { class: "c2" }, p.name), h("span", { class: "c2 num" }, `${t("label.targetTact")}: ${secs(p.target_tact_s, p.target_tact_s % 1 ? 1 : 0)}`))));
      };
      draw();
      add(d, h("h2", {}, t("dlg.pickProductTitle", { pos: posName(pid) })), h("p", { class: "hint" }, products.length ? t("dlg.pickProductHint") : t("dlg.noProducts")),
        products.length ? grid : null,
        h("div", { class: "row" }, h("button", { class: "btn ghost", onclick: close }, t("btn.cancel")), startBtn));
    });
  }

  function confirmStop(pid) {
    openModal((d, close) => {
      add(d, h("h2", {}, t("dlg.stopTitle", { pos: posName(pid) })), h("p", { class: "hint" }, t("dlg.stopBody")),
        h("div", { class: "row" },
          h("button", { class: "btn ghost", onclick: close }, t("btn.cancel")),
          h("button", { class: "btn blue", "data-autofocus": "1", onclick: async () => {
            try { await api("POST", `/api/v1/positions/${pid}/stop`); close(); setTimeout(() => openProductPicker(pid), 50); } catch (e) { toast(errText(e), true); }
          } }, t("dlg.stopAndChoose"))));
    });
  }

  function openHoldEnd(pid) {
    const reasons = st.cfg.hold_reasons;
    let chosen = null;
    const s = st.snap.positions.find((x) => x.position_id === pid);
    openModal((d, close) => {
      const list = h("div", { class: "choices", role: "radiogroup" });
      const note = h("textarea", { placeholder: t("dlg.holdNotePlaceholder"), "aria-label": t("dlg.holdNote") });
      const noteLabel = h("label", { class: "f" }, h("span", { id: "note-lbl" }, t("dlg.holdNote")), note);
      const err = h("p", { class: "err", hidden: true });
      const okBtn = h("button", { class: "btn hold-end", disabled: true, onclick: submit }, icon("resume"), t("btn.holdEnd"));
      function refresh() {
        const r = reasons.find((x) => x.code === chosen);
        noteLabel.firstChild.textContent = r && r.requires_note ? t("dlg.holdNoteRequired") : t("dlg.holdNote");
        okBtn.disabled = !r || (r.requires_note && !note.value.trim());
        list.replaceChildren(...reasons.map((x) => h("button", { class: "choice", role: "radio", "aria-checked": String(x.code === chosen), onclick: () => { chosen = x.code; refresh(); if (x.requires_note) note.focus(); } }, h("span", { class: "c1" }, x.label))));
      }
      async function submit() {
        try { await api("POST", `/api/v1/positions/${pid}/hold/end`, { reason: chosen, note: note.value }); close(); }
        catch (e) { err.hidden = false; err.textContent = errText(e); }
      }
      note.addEventListener("input", refresh);
      refresh();
      add(d, h("h2", {}, t("dlg.holdEndTitle", { pos: posName(pid) })),
        h("p", { class: "hint" }, t("dlg.holdSummary", { time: mmss(s && s.hold_elapsed_s || 0) }) + ". " + t("dlg.holdEndHint")),
        list, noteLabel, err,
        h("div", { class: "row" }, h("button", { class: "btn ghost", onclick: close }, t("btn.cancel")), okBtn));
    });
  }

  function confirmEndShift() {
    openModal((d, close) => {
      add(d, h("h2", {}, t("dlg.endShiftTitle")), h("p", { class: "hint" }, t("dlg.endShiftBody")),
        h("div", { class: "row" },
          h("button", { class: "btn ghost", "data-autofocus": "1", onclick: close }, t("btn.cancel")),
          h("button", { class: "btn danger", onclick: async () => {
            try { const r = await api("POST", "/api/v1/shift/end"); close(); openSummary(r.shift_id, r.files); } catch (e) { toast(errText(e), true); }
          } }, t("btn.confirmEnd"))));
    });
  }

  let recoveryModal = null;
  function syncRecovery() {
    const r = st.snap && st.snap.recovery;
    if (r && !recoveryModal) {
      recoveryModal = openModal((d) => {
        add(d, h("h2", {}, t("dlg.recoveryTitle")),
          h("p", { class: "hint" }, t("dlg.recoveryBody", { profile: r.profile_name, last: st.tzFmt.format(new Date(r.last_seen_utc)) })),
          h("p", { class: "hint" }, t("dlg.recoveryNote")),
          r.clock_behind ? h("p", { class: "err" }, t("dlg.recoveryClock")) : null,
          h("div", { class: "row" },
            h("button", { class: "btn ghost", onclick: async () => { try { const x = await api("POST", "/api/v1/recovery/discard"); openSummary(x.shift_id, []); } catch (e) { toast(errText(e), true); } } }, t("btn.discard")),
            h("button", { class: "btn primary", "data-autofocus": "1", onclick: async () => { try { Sound.unlock(); await api("POST", "/api/v1/recovery/resume"); } catch (e) { toast(errText(e), true); } } }, icon("resume"), t("btn.resume"))));
      }, { sticky: true });
    } else if (!r && recoveryModal) { recoveryModal.close(); recoveryModal = null; }
  }

  // ----------------------------------------------------------------- summary
  async function openSummary(shiftId, files) {
    openModal((d, close) => {
      add(d, h("h2", {}, t("summary.title")), h("p", { class: "hint" }, t("summary.loading")));
      api("GET", `/api/v1/shifts/${shiftId}/summary`).then((s) => {
        d.replaceChildren(...summaryContent(s, files || [], close).filter(Boolean));
      }).catch((e) => { d.replaceChildren(h("p", { class: "err" }, errText(e)), h("div", { class: "row" }, h("button", { class: "btn blue", onclick: close }, t("btn.close")))); });
    }, { wide: true, xl: true });
  }
  function kpi(k, v, cls, hint) { return h("div", { class: "kpi " + (cls || "") }, h("span", { class: "k" }, k), h("span", { class: "v num" }, v), hint ? h("span", { class: "h" }, hint) : null); }
  function summaryContent(s, files, close) {
    const fmtT = (iso) => iso ? st.tzFmt.format(new Date(iso)).slice(0, 5) : "—";
    const reasons = s.hold_reasons || {};
    const reasonName = (c) => reasons[c] || V.reasons[c] || c;
    const out = [
      h("h2", {}, `${t("summary.title")} – ${s.profile_name}`),
      h("p", { class: "hint" }, `${t("top.line")}: ${s.line_name || "—"} · ${t("top.station")}: ${s.station_name || "—"} · ${t("summary.time")}: ${fmtT(s.started_utc)} → ${fmtT(s.ended_utc)}`),
      s.message ? h("div", { class: "sum-msg" }, s.message.text) : null,
    ];
    const cards = s.positions.map((p) => {
      const diffCls = p.qty_diff >= 0 ? "good" : "bad";
      return h("div", { class: "sum-card" },
        h("h3", {}, p.name, p.workers && p.workers.length > 1
          ? h("span", { class: "who" }, ` · ${t("label.worker")}: ` + p.workers.map((w) => `${w.worker_code} · ${w.worker_name} (${w.qty})`).join(" → "))
          : (p.worker_name ? h("span", { class: "who" }, ` · ${t("label.worker")}: ${p.worker_code} · ${p.worker_name}`) : null)),
        h("div", { class: "kpis" },
          kpi(t("summary.actual"), num(p.actual_qty, 0)), kpi(t("summary.target"), num(p.target_qty, 0)),
          kpi(t("summary.diff"), signed(p.qty_diff, 0), diffCls),
          kpi(t("summary.workerCycle"), secs(p.worker_cycle_s, 1), p.tact_diff_s == null ? "" : p.tact_diff_s <= 0 ? "good" : "bad", p.avg_target_tact_s == null ? "" : `${t("summary.targetTactAvg")}: ${secs(p.avg_target_tact_s, 1)} (${signed(p.tact_diff_s, 1)} s)`),
          kpi(t("summary.pctOnTact"), p.pct_on_tact == null ? "—" : num(p.pct_on_tact, 0) + "%", p.pct_on_tact != null && p.pct_on_tact >= 80 ? "good" : "", t("summary.pctOnTactHint")),
          kpi(t("summary.fastest"), secs(p.fastest_s, 1)), kpi(t("summary.slowest"), secs(p.slowest_s, 1)),
          kpi(t("summary.operating"), dur(p.operating_s), "", t("summary.operatingHint")),
          kpi(t("summary.downtime"), dur(p.downtime_s), p.downtime_s > 0 ? "amber" : ""),
          kpi(t("summary.late"), dur(p.late_s)), kpi(t("summary.changeover"), dur(p.changeover_s)),
          kpi(t("summary.idle"), dur(p.idle_s)),
          kpi(t("summary.noise"), String(p.noise_count)), kpi(t("summary.abnormal"), String(p.abnormal_count), p.abnormal_count ? "amber" : "")),
        h("h4", {}, t("summary.products")),
        h("div", { class: "tbl-scroll" }, h("table", { class: "t" },
          h("thead", {}, h("tr", {}, ...["colProduct", "colTact", "colRuns", "colTime", "colActual", "colTarget", "colCycle"].map((k, i) => h("th", { class: i ? "n" : "" }, t("summary." + k))))),
          h("tbody", {}, ...p.products.map((r) => h("tr", {},
            h("td", {}, `${r.product_code} · ${r.product_name}`), h("td", { class: "n num" }, secs(r.target_tact_s, 1)), h("td", { class: "n num" }, String(r.runs)),
            h("td", { class: "n num" }, dur(r.run_s)), h("td", { class: "n num" }, String(r.actual_qty)), h("td", { class: "n num" }, String(r.target_qty)), h("td", { class: "n num" }, secs(r.worker_cycle_s, 1)))))),
        ),
        h("h4", {}, t("summary.holds")),
        p.holds.length ? h("table", { class: "t" },
          h("thead", {}, h("tr", {}, h("th", {}, t("summary.colReason")), h("th", { class: "n" }, t("summary.colDuration")), h("th", {}, t("summary.colNote")))),
          h("tbody", {}, ...p.holds.map((x) => h("tr", {}, h("td", {}, reasonName(x.reason)), h("td", { class: "n num" }, dur(x.effective_s)), h("td", {}, x.note || ""))))) : h("p", { class: "hint" }, t("summary.holdsNone")));
    });
    out.push(h("div", { class: "sum-grid" }, ...cards));
    out.push(h("div", { class: "files" }, files.length ? [t("summary.files"), " ", files.join("  ·  ")] : (files ? "" : t("summary.noFiles"))));
    out.push(h("div", { class: "row" },
      st.snap && st.snap.shift ? null : h("button", { class: "btn ghost", onclick: () => { close(); openStartShift(); } }, t("btn.newShift")),
      h("button", { class: "btn blue", "data-autofocus": "1", onclick: close }, t("btn.close"))));
    return out;
  }

  // ---------------------------------------------------------------- settings
  function openSettings() {
    Sound.unlock();
    openModal((d, close) => settingsRoot(d, close), { wide: true, onClose: lockAdmin });
  }
  // closing the settings window locks them again: the next open asks for the password
  function lockAdmin() {
    if (st.admin.token) api("POST", "/api/v1/admin/logout", undefined, { admin: true }).catch(() => {});
    st.admin.token = null;
  }
  function settingsRoot(d, close) {
    const body = h("div", { class: "stack" });
    add(d, body);
    let timer = null;
    const stopTimer = () => { if (timer) clearInterval(timer); timer = null; };
    const origClose = close;
    const closeAll = () => { stopTimer(); origClose(); };
    // a closure over closeAll for child views
    // the settings window changes size with its content: a narrow card for the password, the full window for the tabs
    const sizeFor = (kind) => { d.classList.toggle("small", kind === "small"); d.classList.toggle("wide", kind === "wide"); };
    function showLogin(msg) {
      stopTimer();
      sizeFor("small");
      const pw = h("input", { type: "password", "data-autofocus": "1", autocomplete: "new-password", "aria-label": t("admin.password") });
      const err = h("p", { class: "err", hidden: !msg }, msg || "");
      const go = async () => {
        try {
          const r = await api("POST", "/api/v1/admin/login", { password: pw.value });
          st.admin = { token: r.token, mustChange: r.must_change, idleS: r.idle_s, lastUse: performance.now() };
          showMain();
        } catch (e) {
          err.hidden = false;
          err.textContent = e.code === "locked" ? t("admin.locked", { sec: Math.ceil(e.data.retry_after_s) }) : e.code === "invalid_password" ? t("admin.wrong", { left: e.data.attempts_left }) : errText(e);
          pw.value = ""; pw.focus();
        }
      };
      pw.addEventListener("keydown", (ev) => { if (ev.key === "Enter") go(); });
      body.replaceChildren(h("h2", {}, t("admin.loginTitle")), h("p", { class: "hint" }, t("admin.loginHint")),
        h("label", { class: "f" }, t("admin.password"), pw), err,
        h("div", { class: "row" }, h("button", { class: "btn ghost", onclick: closeAll }, t("btn.cancel")), h("button", { class: "btn blue", onclick: go }, t("btn.login"))));
      pw.focus();
    }
    function showChange() {
      sizeFor("small");
      const o = h("input", { type: "password", autocomplete: "new-password", "data-autofocus": "1" }), n1 = h("input", { type: "password", autocomplete: "new-password" }), n2 = h("input", { type: "password", autocomplete: "new-password" });
      const err = h("p", { class: "err", hidden: true });
      const go = async () => {
        if (n1.value !== n2.value) { err.hidden = false; err.textContent = t("admin.mismatch"); return; }
        try { await api("POST", "/api/v1/admin/password", { old: o.value, new: n1.value }, { admin: true }); st.admin.mustChange = false; toast(t("admin.changed")); showMain(); }
        catch (e) { err.hidden = false; err.textContent = errText(e); }
      };
      body.replaceChildren(h("h2", {}, t("admin.changeTitle")), h("p", { class: "hint" }, t("admin.changeHint")),
        h("label", { class: "f" }, t("admin.oldPassword"), o), h("label", { class: "f" }, t("admin.newPassword"), n1), h("label", { class: "f" }, t("admin.newPassword2"), n2), err,
        h("div", { class: "row" }, h("button", { class: "btn ghost", onclick: closeAll }, t("btn.cancel")), h("button", { class: "btn blue", onclick: go }, t("btn.save"))));
    }
    function showMain() {
      if (!st.admin.token) return showLogin();
      if (st.admin.mustChange) return showChange();
      sizeFor("wide");
      const tabs = ["products", "workers", "shifts", "alerts", "system", "signals", "line", "linefile", "ops", "history", "password"];
      let cur = settingsTab || "products";
      const pane = h("div", { class: "pane" });
      const sess = h("div", { class: "sess" });
      const tabBar = h("div", { class: "tabs", role: "tablist" });
      const drawTabs = () => tabBar.replaceChildren(...tabs.map((k) => h("button", { class: "tab", role: "tab", "aria-selected": String(k === cur), onclick: () => { cur = k; settingsTab = k; drawTabs(); loadPane(); } }, t("admin.tabs." + k))));
      async function loadPane() {
        pane.replaceChildren();
        try {
          await tabViews[cur](pane, { reload: loadPane, close: closeAll, toLogin: showLogin });
          if (lineLocked() && (cur === "products" || cur === "shifts")) lockPane(pane);  // owned by the line hub
        }
        catch (e) { if (e.code === "token_invalid") showLogin(t("admin.expired")); else add(pane, h("p", { class: "err" }, errText(e))); }
      }
      body.className = "stack";
      body.replaceChildren(
        h("h2", {}, t("admin.title")),
        h("div", { class: "settings" }, h("div", {}, tabBar, h("div", { style: "height:10px" }), sess,
          h("div", { style: "height:10px" })), pane),
        h("div", { class: "row" }, h("button", { class: "btn blue", onclick: closeAll }, t("btn.close"))));
      drawTabs(); loadPane();
      stopTimer();
      timer = setInterval(() => {
        if (!document.body.contains(body)) { stopTimer(); return; }
        const left = st.admin.idleS - (performance.now() - st.admin.lastUse) / 1000;
        if (left <= 0) { st.admin.token = null; showLogin(t("admin.expired")); return; }
        sess.textContent = t("admin.unlockedIn", { time: mmss(left) });
      }, 500);
    }
    if (st.admin.token && (performance.now() - st.admin.lastUse) / 1000 < st.admin.idleS) showMain(); else { st.admin.token = null; showLogin(); }
    // stop the timer if the dialog is dismissed from outside
    const mo = new MutationObserver(() => { if (!document.body.contains(d)) { stopTimer(); mo.disconnect(); } });
    mo.observe(document.body, { childList: true, subtree: true });
  }
  let settingsTab = null;

  function field(label, input) { return h("label", { class: "f" }, label, input); }
  const inp = (type, value, attrs) => h("input", Object.assign({ type, value: value == null ? "" : value }, attrs || {}));
  const aa = (method, path, body) => api(method, path, body, { admin: true });

  const tabViews = {
    async linefile(pane, ctx) {
      window.LineFileUI.mount(pane, {
        h, t, errText, toast, base: "/api/v1/admin/linefile", exportName: "day-chuyen.xlsx",
        hint: t("linefile.stationHint") + (lineLocked() ? " " + t("linefile.pairedHint") : ""),
        locked: st.snap && (st.snap.shift || st.snap.recovery) ? t("linefile.lockedByShift") : null,
        headers: () => { st.admin.lastUse = performance.now(); return { "X-Admin-Token": st.admin.token || "" }; },
        onAuthError: () => { st.admin.token = null; ctx.toLogin(t("admin.expired")); },
        onApplied: loadConfig,
      });
    },

    async signals(pane, ctx) {
      const cfg = await aa("GET", "/api/v1/admin/signals");
      const root = h("div", {});
      const suggestedPins = cfg.suggested_pins || [26, 19, 13, 6, 5, 22];
      add(pane, root);
      const fixed = !cfg.reconfigurable;
      const chans = cfg.channels;
      const kinds = [
        { id: "gpio", label: t("admin.signals.kindGpio") },
        { id: "evdev", label: t("admin.signals.kindUsb") },
        { id: "serial", label: t("admin.signals.kindSerial"), soon: true },
      ];
      let kind = kinds.some((k) => k.id === cfg.source && !k.soon) ? cfg.source : "gpio";
      const kindLabel = (id) => ({ gpio: t("admin.signals.kindGpio"), evdev: t("admin.signals.kindUsb"), serial: t("admin.signals.kindSerial"), simulated: t("admin.signals.kindSim") })[id] || "—";
      const msg = h("p", { class: "err", hidden: true });
      const pinIn = {}, keyIn = {}, levelCell = {}, countCell = {};
      chans.forEach((c) => {
        const suggested = suggestedPins[chans.indexOf(c) % suggestedPins.length];
        pinIn[c.channel] = inp("number", (cfg.gpio.channels || {})[c.channel] ?? suggested, { min: "2", max: "27", step: "1", disabled: fixed });
        keyIn[c.channel] = inp("text", (cfg.evdev.keys || {})[c.channel] ?? "", { maxlength: 40, disabled: fixed });
        levelCell[c.channel] = h("span", { class: "v" }, "—");
        countCell[c.channel] = h("span", { class: "v num" }, t("admin.signals.none"));
      });
      const device = inp("text", cfg.evdev.device ?? "", { maxlength: 120, disabled: fixed });
      const statusBox = h("div", { class: "sig-status" });
      const fields = h("div", {});
      const drawFields = () => {
        if (kind === "gpio") {
          fields.replaceChildren(
            h("table", { class: "t" }, h("thead", {}, h("tr", {}, h("th", {}, t("admin.signals.position")), h("th", {}, t("admin.signals.channel")), h("th", {}, t("admin.signals.pin")), h("th", {}, t("admin.signals.level")))),
              h("tbody", {}, ...chans.map((c) => h("tr", {}, h("td", {}, c.position_name), h("td", {}, c.channel), h("td", {}, pinIn[c.channel]), h("td", {}, levelCell[c.channel]))))),
            h("p", { class: "hint" }, t("admin.signals.pinHint")));
        } else if (kind === "evdev") {
          fields.replaceChildren(
            field(t("admin.signals.device"), device),
            h("p", { class: "hint" }, t("admin.signals.deviceHint")),
            h("table", { class: "t" }, h("thead", {}, h("tr", {}, h("th", {}, t("admin.signals.position")), h("th", {}, t("admin.signals.channel")), h("th", {}, t("admin.signals.key")))),
              h("tbody", {}, ...chans.map((c) => h("tr", {}, h("td", {}, c.position_name), h("td", {}, c.channel), h("td", {}, keyIn[c.channel]))))));
        } else {
          fields.replaceChildren(h("p", { class: "hint" }, t("admin.signals.serialLater")));
        }
      };
      const kindBar = h("div", { class: "kind-list", role: "radiogroup" }, ...kinds.map((k) => h("label", { class: "kind" + (k.soon ? " soon" : "") },
        h("input", { type: "radio", name: "sigkind", value: k.id, checked: kind === k.id, disabled: !!k.soon || fixed, onchange: () => { kind = k.id; drawFields(); } }),
        h("span", {}, k.label))));

      let testing = !!cfg.hardware.test.active;
      const btnTest = h("button", { class: "btn blue", disabled: fixed, onclick: async () => {
        try { const s = await aa("POST", "/api/v1/admin/signals/test", { on: !testing }); testing = !testing; paint(s); }
        catch (e) { if (e.code === "token_invalid") return ctx.toLogin(t("admin.expired")); msg.hidden = false; msg.textContent = errText(e); }
      } }, "");
      const paint = (s) => {
        const hw = s.hardware, levels = hw.levels || {}, test = hw.test || { counts: {}, last: {} };
        testing = !!test.active;
        btnTest.textContent = testing ? t("admin.signals.testStop") : t("admin.signals.testStart");
        statusBox.replaceChildren(
          hw.running ? h("span", { class: "chip running" }, t("admin.signals.running", { kind: kindLabel(hw.type) }))
            : h("span", { class: "chip bad" }, hw.error ? t("admin.signals.error", { message: hw.error }) : t("admin.signals.notRunning")),
          h("span", { class: "hint" }, " " + t("admin.signals.statusHint")));
        chans.forEach((c) => {
          const lv = levels[c.channel];
          levelCell[c.channel].textContent = lv === undefined ? t("admin.signals.levelUnknown") : lv ? t("admin.signals.levelPressed") : t("admin.signals.levelOpen");
          levelCell[c.channel].className = lv ? "v blue" : "v";
          const n = (test.counts || {})[c.channel] || 0;
          const iso = (test.last || {})[c.channel];
          countCell[c.channel].textContent = n ? t("admin.signals.count", { n, time: new Date(iso).toLocaleTimeString("vi-VN") }) : t("admin.signals.none");
        });
      };
      paint(cfg);
      drawFields();

      const save = h("button", { class: "btn blue", disabled: fixed, onclick: async () => {
        const body = kind === "gpio"
          ? { source: "gpio", gpio: { channels: Object.fromEntries(chans.map((c) => [c.channel, String(pinIn[c.channel].value).trim()])) } }
          : { source: "evdev", evdev: { device: device.value.trim(), keys: Object.fromEntries(chans.map((c) => [c.channel, keyIn[c.channel].value.trim()])) } };
        try { await aa("PUT", "/api/v1/admin/signals", body); toast(t("admin.saved")); ctx.reload(); }
        catch (e) { if (e.code === "token_invalid") return ctx.toLogin(t("admin.expired")); msg.hidden = false; msg.textContent = errText(e); }
      } }, t("admin.signals.save"));

      root.replaceChildren(
        h("h3", {}, t("admin.signals.title")),
        h("p", { class: "hint" }, fixed ? t("admin.signals.fixed") : t("admin.signals.hint")),
        statusBox,
        h("h3", {}, t("admin.signals.kindTitle")),
        kindBar,
        fields,
        msg,
        h("div", { class: "row" }, save),
        h("h3", {}, t("admin.signals.testTitle")),
        h("p", { class: "hint" }, t("admin.signals.testHint")),
        h("div", { class: "row", style: "justify-content:flex-start" }, btnTest),
        h("table", { class: "t" }, h("thead", {}, h("tr", {}, h("th", {}, t("admin.signals.position")), h("th", {}, t("admin.signals.channel")), h("th", {}, t("admin.signals.countHead")))),
          h("tbody", {}, ...chans.map((c) => h("tr", {}, h("td", {}, c.position_name), h("td", {}, c.channel), h("td", {}, countCell[c.channel]))))));
      paint(cfg);

      // live view: wiring state about 3 times a second; stops when the tab is left or the dialog closes
      const timer = setInterval(async () => {
        if (!root.isConnected) {
          clearInterval(timer);
          if (testing) aa("POST", "/api/v1/admin/signals/test", { on: false }).catch(() => {});
          return;
        }
        try { paint(await aa("GET", "/api/v1/admin/signals")); } catch (e) { /* keep the last view */ }
      }, 300);
    },

    async products(pane, ctx) {
      const list = await api("GET", "/api/v1/products");
      const code = inp("text", "", { maxlength: 32 }), name = inp("text", "", { maxlength: 80 }), tact = inp("number", "", { step: "0.1", min: "0.1" });
      const msg = h("p", { class: "err", hidden: true });
      const save = async () => {
        try { await aa("POST", "/api/v1/admin/products", { code: code.value, name: name.value, target_tact_s: parseFloat(String(tact.value).replace(",", ".")) }); toast(t("admin.saved")); ctx.reload(); }
        catch (e) { if (e.code === "token_invalid") return ctx.toLogin(t("admin.expired")); msg.hidden = false; msg.textContent = errText(e); }
      };
      add(pane, h("p", { class: "hint" }, t("admin.products.hint")),
        list.length ? h("div", { class: "tbl-scroll" }, h("table", { class: "t" },
          h("thead", {}, h("tr", {}, h("th", {}, t("admin.products.code")), h("th", {}, t("admin.products.name")), h("th", { class: "n" }, t("admin.products.tact")), h("th", {}))),
          h("tbody", {}, ...list.map((p) => h("tr", {}, h("td", {}, p.code), h("td", {}, p.name), h("td", { class: "n num" }, num(p.target_tact_s, 1)),
            h("td", { class: "n" },
              h("button", { class: "btn ghost small", onclick: () => { code.value = p.code; name.value = p.name; tact.value = p.target_tact_s; } }, t("btn.choose")), " ",
              h("button", { class: "btn ghost small", onclick: async () => { try { await aa("DELETE", `/api/v1/admin/products/${encodeURIComponent(p.code)}`); ctx.reload(); } catch (e) { toast(errText(e), true); } } }, t("btn.delete")))))))) : h("p", { class: "hint" }, t("admin.products.empty")),
        h("div", { class: "grid2" }, field(t("admin.products.code"), code), field(t("admin.products.name"), name), field(t("admin.products.tact"), tact)), msg,
        h("div", { class: "row" }, h("button", { class: "btn blue", onclick: save }, t("btn.save"))));
    },

    async workers(pane, ctx) {
      // the roster of each position: workers are added one by one (code + full name)
      const positions = st.cfg.positions;
      let cur = st.workerPos && positions.some((p) => p.id === st.workerPos) ? st.workerPos : positions[0].id;
      const box = h("div", { class: "pane" });
      // which station of the line file this machine is: changed here, after a confirmation that lists what will change
      window.LineFileUI.stationCard(pane, {
        h, t, errText, toast, base: "/api/v1/admin/linefile", openModal,
        headers: () => { st.admin.lastUse = performance.now(); return { "X-Admin-Token": st.admin.token || "" }; },
        onAuthError: () => { st.admin.token = null; ctx.toLogin(t("admin.expired")); },
        onChanged: async () => { await loadConfig(); ctx.reload(); },
      });
      const posSel = h("select", { "aria-label": t("admin.workers.position") },
        ...positions.map((p) => h("option", { value: p.id, selected: p.id === cur }, p.name)));
      posSel.addEventListener("change", () => { cur = st.workerPos = posSel.value; draw(); });
      async function draw() {
        const list = await api("GET", `/api/v1/workers?position_id=${encodeURIComponent(cur)}`);
        const code = inp("text", "", { maxlength: 32, "aria-label": t("admin.workers.code") });
        const name = inp("text", "", { maxlength: 80, "aria-label": t("admin.workers.name") });
        const msg = h("p", { class: "err", hidden: true });
        const addOne = async () => {
          try { await aa("POST", "/api/v1/admin/workers", { position_id: cur, code: code.value, name: name.value }); toast(t("admin.saved")); draw(); }
          catch (e) { if (e.code === "token_invalid") return ctx.toLogin(t("admin.expired")); msg.hidden = false; msg.textContent = errText(e); }
        };
        name.addEventListener("keydown", (ev) => { if (ev.key === "Enter") addOne(); });
        box.replaceChildren(
          list.length ? h("div", { class: "tbl-scroll" }, h("table", { class: "t" },
            h("thead", {}, h("tr", {}, h("th", {}, t("admin.workers.code")), h("th", {}, t("admin.workers.name")), h("th", {}))),
            h("tbody", {}, ...list.map((w) => h("tr", {}, h("td", { class: "num" }, w.code), h("td", {}, w.name),
              h("td", { class: "n" }, w.source === "line" ? t("line.managedShort") : h("button", { class: "btn ghost small", onclick: async () => { try { await aa("DELETE", `/api/v1/admin/workers/${encodeURIComponent(cur)}/${encodeURIComponent(w.code)}`); draw(); } catch (e) { toast(errText(e), true); } } }, t("btn.delete")))))))) : h("p", { class: "hint" }, t("admin.workers.empty")),
          h("h3", {}, t("admin.workers.addTitle")),
          h("div", { class: "grid2" }, field(t("admin.workers.code"), code), field(t("admin.workers.name"), name)), msg,
          h("div", { class: "row" }, h("button", { class: "btn blue", onclick: addOne }, icon("plus"), t("btn.add"))));
      }
      add(pane, h("p", { class: "hint" }, t("admin.workers.hint")), field(t("admin.workers.position"), posSel), box);
      await draw();
    },

    async shifts(pane, ctx) {
      const data = await api("GET", "/api/v1/profiles");
      let editing = { id: null, name: "", start_time: "", end_time: "", breaks: [] };
      const form = h("div", { class: "pane" });
      const drawForm = () => {
        const name = inp("text", editing.name), from = inp("time", editing.start_time || ""), to = inp("time", editing.end_time || "");
        const brks = [0, 1, 2].map((i) => [inp("time", (editing.breaks[i] || [])[0] || ""), inp("time", (editing.breaks[i] || [])[1] || "")]);
        const msg = h("p", { class: "err", hidden: true });
        form.replaceChildren(h("h3", {}, editing.id ? editing.name : t("admin.shifts.new")),
          h("div", { class: "grid2" }, field(t("admin.shifts.name"), name), field(t("admin.shifts.from"), from), field(t("admin.shifts.to"), to)),
          ...brks.map((b, i) => h("div", { class: "grid2" }, field(t("admin.shifts.breakN", { n: i + 1 }) + " – " + t("admin.shifts.breakFrom"), b[0]), field(t("admin.shifts.breakTo"), b[1]))),
          msg,
          h("div", { class: "row" }, h("button", { class: "btn ghost", onclick: () => { editing = { id: null, name: "", start_time: "", end_time: "", breaks: [] }; drawForm(); } }, t("admin.shifts.new")),
            h("button", { class: "btn blue", onclick: async () => {
              const breaks = brks.filter((b) => b[0].value && b[1].value).map((b) => [b[0].value, b[1].value]);
              try { await aa("POST", "/api/v1/admin/profiles", { id: editing.id, name: name.value, start_time: from.value || null, end_time: to.value || null, breaks }); toast(t("admin.saved")); ctx.reload(); }
              catch (e) { if (e.code === "token_invalid") return ctx.toLogin(t("admin.expired")); msg.hidden = false; msg.textContent = errText(e); }
            } }, t("btn.save"))));
      };
      drawForm();
      add(pane, h("p", { class: "hint" }, t("admin.shifts.hint")),
        data.profiles.length ? h("table", { class: "t" },
          h("thead", {}, h("tr", {}, h("th", {}, t("admin.shifts.name")), h("th", {}, t("admin.shifts.from") + " – " + t("admin.shifts.to")), h("th", {}, t("dlg.breaks")), h("th", {}))),
          h("tbody", {}, ...data.profiles.map((p) => h("tr", {}, h("td", {}, p.name), h("td", { class: "num" }, p.start_time ? `${p.start_time}–${p.end_time}` : "—"),
            h("td", { class: "num" }, p.breaks.map((b) => b.join("–")).join(", ") || t("dlg.noBreaks")),
            h("td", { class: "n" }, h("button", { class: "btn ghost small", onclick: () => { editing = { id: p.id, name: p.name, start_time: p.start_time, end_time: p.end_time, breaks: p.breaks }; drawForm(); } }, t("btn.choose")), " ",
              h("button", { class: "btn ghost small", onclick: async () => { try { await aa("DELETE", `/api/v1/admin/profiles/${p.id}`); ctx.reload(); } catch (e) { toast(errText(e), true); } } }, t("btn.delete"))))))) : h("p", { class: "hint" }, t("admin.shifts.empty")),
        form);
    },

    async alerts(pane, ctx) {
      const c = await aa("GET", "/api/v1/admin/settings");
      const orange = inp("number", c.alerts.orange_s, { min: "1", step: "1" }), red = inp("number", c.alerts.red_s, { min: "1", step: "1" });
      const of = inp("number", Math.round(c.alerts.orange_max_frac * 100), { min: "1", max: "100" }), rf = inp("number", Math.round(c.alerts.red_max_frac * 100), { min: "1", max: "100" });
      const floor = inp("number", c.limits.floor_pct, { min: "0", step: "1" }), ceil = inp("number", c.limits.ceiling_pct, { min: "1", step: "5" });
      const policy = h("select", {}, h("option", { value: "reject", selected: c.limits.short_policy === "reject" }, t("admin.alerts.policyReject")), h("option", { value: "flag", selected: c.limits.short_policy === "flag" }, t("admin.alerts.policyFlag")));
      const snd = h("input", { type: "checkbox", checked: c.sound.enabled, style: "width:28px;height:28px" });
      const vol = inp("range", c.sound.volume, { min: "0", max: "1", step: "0.05" });
      const msg = h("p", { class: "err", hidden: true });
      const L = lineLocked();
      if (L) [orange, red, of, rf, floor, ceil, policy].forEach((e) => { e.disabled = true; });
      add(pane, L ? h("p", { class: "hint warn" }, t("line.managedHint")) : null, h("h3", {}, t("admin.alerts.barTitle")),
        h("div", { class: "grid2" }, field(t("admin.alerts.orange"), orange), field(t("admin.alerts.red"), red), field(t("admin.alerts.shortFrac"), of), field(t("admin.alerts.shortFracRed"), rf)),
        h("h3", {}, t("admin.alerts.limitsTitle")),
        h("p", { class: "hint" }, t("admin.alerts.limitsHint")),
        h("div", { class: "grid2" }, field(t("admin.alerts.floor"), floor), field(t("admin.alerts.ceiling"), ceil)),
        field(t("admin.alerts.policy"), policy),
        h("h3", {}, t("admin.alerts.soundTitle")),
        h("div", { class: "grid2" }, h("label", { class: "f", style: "grid-auto-flow:column;justify-content:start;align-items:center;gap:12px" }, snd, t("admin.alerts.soundEnabled")), field(t("admin.alerts.volume"), vol)),
        msg,
        h("div", { class: "row" }, h("button", { class: "btn blue", onclick: async () => {
          try {
            await aa("PUT", "/api/v1/admin/settings", {
              ...(L ? {} : {
                alerts: { orange_s: +orange.value, red_s: +red.value, orange_max_frac: +of.value / 100, red_max_frac: +rf.value / 100 },
                limits: { floor_pct: +floor.value, ceiling_pct: +ceil.value, short_policy: policy.value },
              }),
              sound: { enabled: snd.checked, volume: +vol.value },
            });
            await loadConfig(); toast(t("admin.saved"));
          } catch (e) { if (e.code === "token_invalid") return ctx.toLogin(t("admin.expired")); msg.hidden = false; msg.textContent = errText(e); }
        } }, t("btn.save"))));
    },

    async system(pane, ctx) {
      const c = await aa("GET", "/api/v1/admin/settings");
      const locked = !!(st.snap && st.snap.shift);
      const L = lineLocked();
      const chOf = (pid) => Object.entries(c.channel_map).filter(([, p]) => p === pid).map(([ch]) => ch).join(", ");
      const posRows = c.positions.map((p) => ({ id: p.id, name: inp("text", p.name, { disabled: locked }), deb: inp("number", p.debounce_s, { min: "0", step: "0.1", disabled: locked }), ch: inp("text", chOf(p.id), { disabled: locked }) }));
      const posBody = h("tbody", {});
      const drawPosRows = () => posBody.replaceChildren(...posRows.map((r) => h("tr", {}, h("td", {}, r.id), h("td", {}, r.name), h("td", {}, r.deb), h("td", {}, r.ch))));
      drawPosRows();
      const posCount = inp("number", c.positions.length, { min: "1", max: "4", step: "1", disabled: locked });
      posCount.addEventListener("change", () => {
        const n = Math.min(4, Math.max(1, Math.round(+posCount.value || 1)));
        posCount.value = n;
        while (posRows.length < n) {
          let k = posRows.length + 1;
          const taken = new Set(posRows.map((r) => r.id));
          while (taken.has("p" + k)) k++;
          posRows.push({ id: "p" + k, name: inp("text", "Vị trí " + k), deb: inp("number", 1, { min: "0", step: "0.1" }), ch: inp("text", "ch" + k) });
        }
        posRows.splice(n);
        drawPosRows();
      });
      const lineName = inp("text", c.line_name, { maxlength: 60, disabled: L }), stationName = inp("text", c.station_name, { maxlength: 60 });
      const chart = inp("number", c.chart_points, { min: "1", max: "5000" });
      const layout = h("select", {}, h("option", { value: "horizontal", selected: c.layout === "horizontal" }, t("admin.system.layoutH")), h("option", { value: "vertical", selected: c.layout === "vertical" }, t("admin.system.layoutV")));
      const reasons = c.hold_reasons.map((r) => ({ code: inp("text", r.code, { disabled: L }), label: inp("text", r.label, { disabled: L }), note: h("input", { type: "checkbox", checked: r.requires_note, disabled: L, style: "width:24px;height:24px" }) }));
      const msg = h("p", { class: "err", hidden: true });
      const rtab = h("tbody", {});
      const drawReasons = () => rtab.replaceChildren(...reasons.map((r, i) => h("tr", {}, h("td", {}, r.code), h("td", {}, r.label), h("td", {}, r.note), h("td", {}, h("button", { class: "btn ghost small", disabled: L, onclick: () => { reasons.splice(i, 1); drawReasons(); } }, t("btn.delete"))))));
      drawReasons();
      add(pane, L ? h("p", { class: "hint warn" }, t("line.managedPartial")) : null,
        h("h3", {}, t("admin.system.identity")),
        h("p", { class: "hint" }, t("admin.system.identityHint")),
        h("div", { class: "grid2" }, field(t("admin.system.lineName"), lineName), field(t("admin.system.stationName"), stationName)),
        locked ? h("p", { class: "hint" }, t("admin.system.lockedByShift")) : h("p", { class: "hint" }, t("admin.system.positionsHint")),
        h("h3", {}, t("admin.system.positions")),
        field(t("admin.system.posCount"), posCount),
        h("table", { class: "t" }, h("thead", {}, h("tr", {}, h("th", {}, t("admin.system.posId")), h("th", {}, t("admin.system.posName")), h("th", {}, t("admin.system.debounce")), h("th", {}, t("admin.system.channel")))),
          posBody),
        h("div", { class: "grid2" }, field(t("admin.system.chartPoints"), chart), field(t("admin.system.layout"), layout)),
        h("h3", {}, t("admin.system.holdReasons")),
        h("table", { class: "t" }, h("thead", {}, h("tr", {}, h("th", {}, t("admin.system.reasonCode")), h("th", {}, t("admin.system.reasonLabel")), h("th", {}, t("admin.system.reasonNote")), h("th", {}))), rtab),
        h("div", { class: "row", style: "justify-content:flex-start" }, h("button", { class: "btn ghost small", disabled: L, onclick: () => { reasons.push({ code: inp("text", "reason_" + (reasons.length + 1)), label: inp("text", ""), note: h("input", { type: "checkbox", style: "width:24px;height:24px" }) }); drawReasons(); } }, t("btn.add"))),
        msg,
        h("div", { class: "row" }, h("button", { class: "btn blue", onclick: async () => {
          const patch = { station_name: stationName.value, chart_points: +chart.value, layout: layout.value };
          if (!L) {  // while paired, the line name and the hold reasons belong to the line hub
            patch.line_name = lineName.value;
            patch.hold_reasons = reasons.map((r) => ({ code: r.code.value.trim(), label: r.label.value.trim(), requires_note: r.note.checked }));
          }
          if (!locked) {
            patch.positions = posRows.map((r) => ({ id: r.id, name: r.name.value, debounce_s: +r.deb.value }));
            const cm = {}; posRows.forEach((r) => r.ch.value.split(",").map((x) => x.trim()).filter(Boolean).forEach((ch) => { cm[ch] = r.id; }));
            patch.channel_map = cm;
          }
          try { await aa("PUT", "/api/v1/admin/settings", patch); await loadConfig(); toast(t("admin.saved")); }
          catch (e) { if (e.code === "token_invalid") return ctx.toLogin(t("admin.expired")); msg.hidden = false; msg.textContent = errText(e); }
        } }, t("btn.save"))));
    },

    async line(pane, ctx) {
      // this station's link to a line hub: pair with a code, see the state, unpair
      const L = await api("GET", "/api/v1/line/status");
      const msg = h("p", { class: "err", hidden: true });
      const fail = (e) => { if (e.code === "token_invalid") return ctx.toLogin(t("admin.expired")); msg.hidden = false; msg.textContent = errText(e); };
      const row = (k, v) => h("div", { class: "kv" }, h("span", { class: "k" }, k), h("span", { class: "v" }, v));
      if (L.paired) {
        add(pane, h("h3", {}, t("line.title")),
          h("div", { class: "sum-card" },
            row(t("line.lineName"), L.name || L.line_id), row(t("line.mode"), L.mode ? t("line.modes." + L.mode) : "—"),
            row(t("line.currentProduct"), L.current_product ? `${L.current_product}${L.current_product_name ? " · " + L.current_product_name : ""}` : "—"),
            row(t("line.hub"), L.hub_url), row(t("line.version"), String(L.version)),
            row(t("line.link"), L.connected ? t("line.connected") : t("line.disconnected", { n: L.outbox })),
            row(t("line.lastSync"), L.last_sync_utc ? st.tzFmt.format(new Date(L.last_sync_utc)) : "—"),
            L.error ? h("p", { class: "err" }, L.error) : null),
          h("p", { class: "hint" }, t("line.managedList")), msg,
          h("div", { class: "row" }, h("button", { class: "btn ghost", onclick: async () => { try { await aa("POST", "/api/v1/admin/line/unpair"); await loadConfig(); ctx.reload(); } catch (e) { fail(e); } } }, t("line.unpair"))));
      } else {
        const url = inp("text", st.cfg.hub_enabled ? `http://127.0.0.1:${location.port || 80}` : "", { placeholder: "http://192.168.1.10:8000", "aria-label": t("line.hubAddress") });
        const code = inp("text", "", { maxlength: 16, placeholder: "9F3A12CC", "aria-label": t("line.code") });
        add(pane, h("h3", {}, t("line.title")), h("p", { class: "hint" }, t("line.notPaired")),
          h("p", { class: "hint" }, t("line.pairHelp")),
          h("div", { class: "grid2" }, field(t("line.hubAddress"), url), field(t("line.code"), code)), msg,
          h("div", { class: "row" }, h("button", { class: "btn blue", onclick: async () => {
            try { await aa("POST", "/api/v1/admin/line/pair", { hub_url: url.value, code: code.value.trim() }); toast(t("line.pairedOk")); await loadConfig(); ctx.reload(); } catch (e) { fail(e); }
          } }, t("line.pair"))));
      }
      if (st.cfg.hub_enabled) {
        add(pane, h("h3", {}, t("line.hubTitle")), h("p", { class: "hint" }, t("line.hubHint")),
          h("div", { class: "row", style: "justify-content:flex-start" }, h("button", { class: "btn blue", onclick: () => window.HubUI && window.HubUI.open() }, t("line.openHub"))));
      }
    },

    async ops(pane) {
      const shift = st.snap && st.snap.shift;
      if (!shift) { add(pane, h("p", { class: "hint" }, t("admin.ops.noShift"))); return; }
      const restart = h("input", { type: "checkbox", style: "width:24px;height:24px" });
      add(pane, h("p", { class: "hint" }, t("admin.ops.hint")),
        ...st.snap.positions.map((p) => h("div", { class: "sum-card" }, h("h3", {}, `${p.name} · ${p.worker_name || "—"} – ${num(p.actual_qty, 0)}`),
          h("div", { class: "row", style: "justify-content:flex-start" },
            h("button", { class: "btn ghost", onclick: async () => { try { await aa("POST", `/api/v1/admin/positions/${p.position_id}/undo`); toast(t("admin.ops.undoDone", { pos: p.name })); } catch (e) { toast(errText(e), true); } } }, t("btn.undo")),
            h("button", { class: "btn ghost", disabled: p.state !== "running", onclick: async () => { try { await aa("POST", `/api/v1/admin/positions/${p.position_id}/manual-add`, { restart_cycle: restart.checked }); toast(t("admin.ops.manualDone", { pos: p.name })); } catch (e) { toast(errText(e), true); } } }, t("btn.manual"))))),
        h("label", { class: "f", style: "grid-auto-flow:column;justify-content:start;align-items:center;gap:10px" }, restart, t("admin.ops.restart")));
    },

    async history(pane) {
      const list = await aa("GET", "/api/v1/admin/shifts");
      const dl = async (id, kind) => {
        try {
          const res = await fetch(`/api/v1/admin/shifts/${id}/csv/${kind}`, { headers: { "X-Admin-Token": st.admin.token || "" } });
          if (!res.ok) throw { code: "unknown", message: res.statusText };
          st.admin.lastUse = performance.now();
          const blob = await res.blob(); const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `shift_${id.slice(0, 8)}_${kind}.csv`; a.click(); URL.revokeObjectURL(a.href);
        } catch (e) { toast(errText(e), true); }
      };
      const f = (iso) => (iso ? new Intl.DateTimeFormat("vi-VN", { timeZone: st.cfg.timezone, dateStyle: "short", timeStyle: "short", hour12: false }).format(new Date(iso)) : "—");
      add(pane, list.length ? h("div", { class: "tbl-scroll" }, h("table", { class: "t" },
        h("thead", {}, h("tr", {}, h("th", {}, t("top.line")), h("th", {}, t("top.station")), h("th", {}, t("admin.shifts.name")), h("th", {}, t("top.started")), h("th", {}, t("summary.time")), h("th", {}))),
        h("tbody", {}, ...list.map((s) => h("tr", {}, h("td", {}, s.line_name || "—"), h("td", {}, s.station_name || "—"), h("td", {}, s.profile_name), h("td", { class: "num" }, f(s.started_utc)),
          h("td", { class: "num" }, s.status === "open" ? t("admin.history.open") : f(s.ended_utc)),
          h("td", { class: "n" }, s.status === "closed" ? [
            h("button", { class: "btn ghost small", onclick: () => openSummary(s.id, []) }, t("btn.view")), " ",
            h("button", { class: "btn ghost small", onclick: () => dl(s.id, "cycles") }, t("btn.export") + " (cycle)"), " ",
            h("button", { class: "btn ghost small", onclick: () => dl(s.id, "summary") }, t("btn.export") + " (tổng kết)")] : ""))))))
        : h("p", { class: "hint" }, t("admin.history.empty")));
    },

    async password(pane) {
      const o = inp("password", "", { autocomplete: "new-password" }), n1 = inp("password", "", { autocomplete: "new-password" }), n2 = inp("password", "", { autocomplete: "new-password" });
      const msg = h("p", { class: "err", hidden: true });
      add(pane, h("p", { class: "hint" }, t("admin.changeHint")), field(t("admin.oldPassword"), o), field(t("admin.newPassword"), n1), field(t("admin.newPassword2"), n2), msg,
        h("div", { class: "row" }, h("button", { class: "btn blue", onclick: async () => {
          if (n1.value !== n2.value) { msg.hidden = false; msg.textContent = t("admin.mismatch"); return; }
          try { await aa("POST", "/api/v1/admin/password", { old: o.value, new: n1.value }); toast(t("admin.changed")); o.value = n1.value = n2.value = ""; msg.hidden = true; }
          catch (e) { msg.hidden = false; msg.textContent = errText(e); }
        } }, t("btn.save"))));
    },
  };

  // --------------------------------------------------------------- keyboard
  document.addEventListener("keydown", (ev) => {
    Sound.unlock();
    const tag = (ev.target && ev.target.tagName) || "";
    const typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
    if (ev.key === "Escape") { closeTopModal(); return; }
    if (typing || st.modalStack.length || !st.snap) return;
    const pid = st.activePid, s = st.snap.positions.find((p) => p.position_id === pid);
    if (ev.key === "Enter" || ev.key === " ") {
      if (document.activeElement && document.activeElement.tagName === "BUTTON") return; // let the focused button handle it
      ev.preventDefault();
      if (!st.snap.shift) openStartShift(); else if (s && s.state === "idle") openProductPicker(pid); else if (s && s.state === "hold") openHoldEnd(pid);
    } else if (ev.key === "F2") { ev.preventDefault(); if (s && s.state === "running") confirmStop(pid); else if (s && s.state === "idle") openProductPicker(pid); }
    else if (ev.key === "h" || ev.key === "H") { if (s && s.state === "running") act(() => api("POST", `/api/v1/positions/${pid}/hold/start`)).catch(() => {}); else if (s && s.state === "hold") openHoldEnd(pid); }
    else if (ev.key === "Tab" && st.cfg.positions.length > 1) { ev.preventDefault(); const ids = st.cfg.positions.map((p) => p.id); setActive(ids[(ids.indexOf(pid) + 1) % ids.length]); }
    else if (st.cfg.dev_mode && (ev.key === "1" || ev.key === "2")) { api("POST", "/api/dev/signal", { channel: "ch" + ev.key }).catch(() => {}); }
  });
  document.addEventListener("pointerdown", () => Sound.unlock(), { passive: true });

  // -------------------------------------------------------------- bootstrap
  function banners() {
    const root = $("#banners");
    const items = [];
    if (!st.online) items.push(h("div", { class: "banner offline", role: "alert" }, st.everConnected ? t("app.offline", { host: location.host }) : t("app.connecting")));
    if (st.cfg && st.cfg.station_pending) items.push(h("div", { class: "banner warn", role: "alert" }, t("app.stationPending")));
    const r = st.snap && st.snap.recovery;
    if (r && r.clock_behind) items.push(h("div", { class: "banner warn" }, t("app.clockBehind")));
    if (st.snap && st.snap.shift) {
      const ageH = (Date.parse(st.snap.now_utc) - Date.parse(st.snap.shift.started_utc)) / 3.6e6;
      if (ageH > 14) items.push(h("div", { class: "banner warn" }, t("app.longShift", { h: Math.floor(ageH) })));
    }
    const ln = st.snap && st.snap.line;
    if (ln && ln.paired && ln.mode === "flow" && ln.current_product) {
      items.push(h("div", { class: "banner line" }, t("line.flowBanner", { product: `${ln.current_product}${ln.current_product_name ? " · " + ln.current_product_name : ""}` })));
    }
    const key = items.map((i) => i.textContent).join("|");
    if (root.dataset.k !== key) { root.dataset.k = key; root.replaceChildren(...items); }
  }

  async function loadConfig() {
    st.cfg = await api("GET", "/api/v1/config");
    st.tzFmt = new Intl.DateTimeFormat("vi-VN", { timeZone: st.cfg.timezone, hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
    Sound.configure(st.cfg.sound);
    st.structKey = "";
    buildTopbar();
    st.chartDirty = true;
    if (st.snap) { buildStage(); }
  }

  function onState(data) {
    st.snap = data; st.snapAt = performance.now();
    if (st.cfg) { buildStage(); syncRecovery(); }
    banners();
    render();
  }

  function connectWS() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws`);
    st.ws = ws;
    ws.onopen = () => { st.online = true; st.everConnected = true; banners(); };
    ws.onmessage = (m) => { try { const msg = JSON.parse(m.data); if (msg.type === "state") onState(msg.data); } catch (e) { console.error(e); } };
    ws.onclose = () => { st.online = false; banners(); setTimeout(connectWS, 1500); };
    ws.onerror = () => ws.close();
  }

  async function boot() {
    document.title = t("app.title");
    document.documentElement.lang = "vi";
    for (let i = 0; i < 20; i++) {
      try { await loadConfig(); break; } catch (e) { await new Promise((r) => setTimeout(r, 500)); }
    }
    try { onState(await api("GET", "/api/v1/state")); } catch (e) { /* the websocket will deliver it */ }
    connectWS();
    postWindowMode();  // the desktop window client sizes its window to the (compact) default
    setInterval(render, 100);
    // the desktop window client reports (every second) whether it can pin the window: refresh the button
    setInterval(async () => {
      try {
        const c = await api("GET", "/api/v1/config");
        if (st.cfg) { st.cfg.pin_supported = c.pin_supported; st.pinned = !!c.pinned; updatePinButton(); }
      } catch (e) { /* offline banner handles it */ }
    }, 3000);
  }
  window.TactUI = { h, add, t, api, toast, errText, openModal, num, secs, dur, signed, mmss, icon, field, inp, V, st, fitWindow };
  boot();
})();
