/* Line manager (hub) screen: leader accounts, line settings, stations + pairing codes, live overview, line report.
 * Runs inside the normal app (loaded after app.js, uses its helpers) and talks to /api/v1/hub/*.
 * Its login is separate from the station's manager password: accounts live on the hub, a leader can own several lines. */
window.HubUI = (function () {
  "use strict";
  const U = window.TactUI;
  const { h, add, t, toast, errText, num, secs, dur, signed, field, inp, V, st } = U;
  const T = (k, p) => t("hub." + k, p);
  // null-safe replaceChildren: the DOM method would print the text "null" for an absent optional child
  const R = (el, ...kids) => el.replaceChildren(...kids.flat().filter((k) => k != null && k !== false));
  const pct = (v) => (v == null ? "—" : num(v * 100, 0) + "%");
  const SVGNS = "http://www.w3.org/2000/svg";

  function open() { U.openModal((d, close) => root(d, close), { wide: true, xl: true }); }

  function root(d, close) {
    const S = { token: null, user: null, lines: [], lineId: null, tab: "overview", last: 0, timer: null, report: null };
    const body = h("div", { class: "stack" });
    add(d, body);
    const alive = () => document.body.contains(body);
    const stop = () => { if (S.timer) clearInterval(S.timer); S.timer = null; };
    const closeAll = () => { stop(); close(); };

    async function hapi(method, path, payload) {
      S.last = performance.now();
      try { return await U.api(method, "/api/v1/hub" + path, payload, { hub: S.token }); }
      catch (e) { if (e.code === "token_invalid") { S.token = null; stop(); showLogin(T("expired")); } throw e; }
    }
    const oops = (box) => (e) => { if (e.code === "token_invalid") return; box.hidden = false; box.textContent = errText(e); };

    // ------------------------------------------------------------------ login ---
    function showLogin(msgText) {
      stop();
      const user = inp("text", "", { autocomplete: "off", "data-autofocus": "1", "aria-label": T("username") });
      const pw = inp("password", "", { autocomplete: "new-password", "aria-label": T("password") });
      const err = h("p", { class: "err", hidden: !msgText }, msgText || "");
      const go = async () => {
        try {
          const r = await U.api("POST", "/api/v1/hub/login", { username: user.value.trim(), password: pw.value });
          S.token = r.token; S.user = r; S.last = performance.now();
          r.must_change ? showChange(pw.value) : showMain();
        } catch (e) {
          err.hidden = false;
          err.textContent = e.code === "locked" ? t("admin.locked", { sec: Math.ceil(e.data.retry_after_s) }) : e.code === "invalid_password" ? t("admin.wrong", { left: e.data.attempts_left }) : errText(e);
          pw.value = "";
        }
      };
      pw.addEventListener("keydown", (ev) => { if (ev.key === "Enter") go(); });
      R(body, h("h2", {}, T("title")), h("p", { class: "hint" }, T("loginHint")),
        h("div", { class: "grid2" }, field(T("username"), user), field(T("password"), pw)), err,
        h("div", { class: "row" }, h("button", { class: "btn ghost", onclick: closeAll }, t("btn.cancel")), h("button", { class: "btn blue", onclick: go }, t("btn.login"))));
      user.focus();
    }
    function showChange(oldPw) {
      const n1 = inp("password", "", { autocomplete: "new-password", "data-autofocus": "1" }), n2 = inp("password", "", { autocomplete: "new-password" });
      const err = h("p", { class: "err", hidden: true });
      const go = async () => {
        if (n1.value !== n2.value) { err.hidden = false; err.textContent = t("admin.mismatch"); return; }
        try { await hapi("POST", "/password", { old: oldPw, new: n1.value }); S.user.must_change = false; toast(t("admin.changed")); showMain(); }
        catch (e) { oops(err)(e); }
      };
      R(body, h("h2", {}, T("title")), h("p", { class: "hint" }, t("admin.changeHint")),
        field(t("admin.newPassword"), n1), field(t("admin.newPassword2"), n2), err,
        h("div", { class: "row" }, h("button", { class: "btn ghost", onclick: closeAll }, t("btn.cancel")), h("button", { class: "btn blue", onclick: go }, t("btn.save"))));
    }

    // ------------------------------------------------------------------- main ---
    async function showMain() {
      stop();
      try { S.lines = await hapi("GET", "/lines"); } catch (e) { return; }
      if (!S.lines.some((l) => l.id === S.lineId)) S.lineId = S.lines[0] ? S.lines[0].id : null;
      const isAdmin = S.user.role === "admin";
      const side = h("div", { class: "pane" });
      const pane = h("div", { class: "pane" });
      const tabs = h("div", { class: "tabs", role: "tablist", style: "flex-direction:row;flex-wrap:wrap" });
      const sess = h("span", { class: "sess" });

      const drawSide = () => {
        R(side, 
          h("div", { class: "tabs" }, ...S.lines.map((l) => h("button", { class: "tab", role: "tab", "aria-selected": String(l.id === S.lineId),
            onclick: () => { S.lineId = l.id; S.report = null; drawSide(); drawTabs(); load(); } },
            h("div", {}, l.name), h("div", { class: "sess", style: "color:inherit;opacity:.8" }, `${T("modes." + l.mode)} · ${T("stationsCount", { n: l.stations.length, ok: l.stations.filter((s) => s.connected).length })}`)))),
          S.lines.length ? null : h("p", { class: "hint" }, T("noLines")),
          isAdmin ? newLineForm() : null);
      };
      const newLineForm = () => {
        const id = inp("text", "", { maxlength: 16, "aria-label": T("lineId") }), name = inp("text", "", { maxlength: 60, "aria-label": T("lineName") });
        const mode = h("select", { "aria-label": T("mode") }, h("option", { value: "flow" }, T("modes.flow")), h("option", { value: "independent" }, T("modes.independent")));
        const err = h("p", { class: "err", hidden: true });
        return h("div", { class: "sum-card" }, h("h3", {}, T("newLine")), field(T("lineId"), id), field(T("lineName"), name), field(T("mode"), mode), err,
          h("button", { class: "btn blue small", onclick: async () => { try { await hapi("POST", "/lines", { id: id.value.trim(), name: name.value, mode: mode.value }); S.lineId = id.value.trim(); showMain(); } catch (e) { oops(err)(e); } } }, t("btn.add")));
      };
      const tabList = () => ["overview", "config", "linefile", "stations", "report"].concat(isAdmin ? ["users"] : []);
      const drawTabs = () => R(tabs, ...tabList().map((k) => h("button", { class: "tab", role: "tab", "aria-selected": String(k === S.tab),
        onclick: () => { S.tab = k; drawTabs(); load(); } }, T("tabs." + k))));

      async function load() {
        stop();
        R(pane, );
        // an admin may open the file tab before any line exists: the file creates it
        if (!S.lineId && S.tab !== "users" && !(S.tab === "linefile" && isAdmin)) { add(pane, h("p", { class: "hint" }, T("noLines"))); return; }
        try { await views[S.tab](pane, drawSide); } catch (e) { if (e.code !== "token_invalid") add(pane, h("p", { class: "err" }, errText(e))); }
      }
      R(body, 
        h("h2", {}, `${T("title")} · ${S.user.display_name || S.user.username}`),
        h("div", { class: "settings", style: "grid-template-columns:300px minmax(0,1fr)" }, h("div", {}, side), h("div", { class: "pane" }, tabs, pane)),
        h("div", { class: "row" }, sess, h("button", { class: "btn ghost", onclick: async () => { try { await hapi("POST", "/logout"); } catch (e) { /* ignore */ } S.token = null; showLogin(); } }, t("btn.lock")),
          h("button", { class: "btn blue", onclick: closeAll }, t("btn.close"))));
      drawSide(); drawTabs(); load();
      S.timer = setInterval(() => {
        if (!alive()) { stop(); return; }
        const left = (S.user ? 120 : 0) - (performance.now() - S.last) / 1000;
        if (left <= 0 && S.token) { S.token = null; showLogin(T("expired")); return; }
        sess.textContent = t("admin.unlockedIn", { time: U.mmss(Math.max(0, left)) });
      }, 500);
    }

    const cur = () => S.lines.find((l) => l.id === S.lineId);

    // ---------------------------------------------------------------- views ---
    const views = {
      // ---- live overview of the stations -------------------------------------------
      async overview(pane) {
        const draw = async () => {
          S.lines = await hapi("GET", "/lines");
          const l = cur(); if (!l) return;
          const rows = l.stations.map((s) => {
            const ps = (s.status && s.status.positions) || [];
            return h("tr", {}, h("td", { class: "num" }, String(s.station_order)), h("td", {}, s.station_name || s.station_id),
              h("td", {}, h("span", { class: "chip " + (s.connected ? "running" : "hold") }, s.connected ? T("online") : T("offline"))),
              h("td", {}, s.status && s.status.shift ? s.status.shift : "—"),
              h("td", {}, ps.length ? ps.map((p) => h("div", {}, `${p.name}: ${t("state." + (p.state === "idle" ? "idle" : p.state === "hold" ? "hold" : "running"))} · ${p.product_code || "—"} · ${p.actual_qty}/${p.target_qty}${p.worker_name ? " · " + p.worker_name : ""}`)) : "—"),
              h("td", { class: "num" }, s.last_seen_utc ? st.tzFmt.format(new Date(s.last_seen_utc)) : "—"));
          });
          const prod = l.current_product;
          R(pane, 
            h("h3", {}, `${l.name} · ${T("modes." + l.mode)}`),
            l.mode === "flow" ? h("p", { class: "hint" }, prod ? T("flowRunning", { product: prod }) : T("flowNone")) : null,
            l.stations.length ? h("div", { class: "tbl-scroll" }, h("table", { class: "t" },
              h("thead", {}, h("tr", {}, h("th", {}, T("order")), h("th", {}, T("station")), h("th", {}, T("link")), h("th", {}, T("shift")), h("th", {}, T("positions")), h("th", {}, T("lastSeen")))),
              h("tbody", {}, ...rows))) : h("p", { class: "hint" }, T("noStations")));
        };
        await draw();
        S.timer = setInterval(() => { if (alive() && S.tab === "overview") draw().catch(() => {}); }, 5000);
      },

      // ---- line settings -----------------------------------------------------------
      async config(pane) {
        const info = await hapi("GET", `/lines/${S.lineId}`);
        const cfg = info.config;
        const msg = h("p", { class: "err", hidden: true });
        const save = async (patch, box) => { try { await hapi("PUT", `/lines/${S.lineId}/config`, patch); toast(t("admin.saved")); views.config.__reload(); } catch (e) { oops(box || msg)(e); } };
        views.config.__reload = () => { R(pane, ); views.config(pane); };

        // identity + the product running on a flow line
        const name = inp("text", info.name), mode = h("select", {}, ...["flow", "independent"].map((m) => h("option", { value: m, selected: info.mode === m }, T("modes." + m))));
        const curProd = h("select", {}, h("option", { value: "" }, T("noneProduct")), ...cfg.products.map((p) => h("option", { value: p.code, selected: info.current_product === p.code }, `${p.code} · ${p.name}`)));
        const idErr = h("p", { class: "err", hidden: true });
        add(pane, h("h3", {}, T("sec.line")), h("p", { class: "hint" }, T("modeHint")),
          h("div", { class: "grid2" }, field(T("lineName"), name), field(T("mode"), mode), info.mode === "flow" ? field(T("currentProduct"), curProd) : null), idErr,
          h("div", { class: "row" }, h("button", { class: "btn blue", onclick: async () => {
            try { await hapi("PUT", `/lines/${S.lineId}`, { name: name.value, mode: mode.value, ...(curProd.value ? { current_product: curProd.value } : { clear_product: true }) }); toast(t("admin.saved")); S.lines = await hapi("GET", "/lines"); views.config.__reload(); }
            catch (e) { oops(idErr)(e); } } }, t("btn.save"))));

        const editor = (title, hint, cols, rows, onSave, blank) => {
          let data = rows.map((r) => ({ ...r }));
          const box = h("div", {}); const err = h("p", { class: "err", hidden: true });
          const draw = () => {
            const inputs = data.map((r) => cols.map((c) => c.type === "check"
              ? h("input", { type: "checkbox", checked: !!r[c.key], style: "width:24px;height:24px", "aria-label": c.label })
              : inp(c.type || "text", r[c.key] == null ? "" : r[c.key], { "aria-label": c.label, step: c.step, min: c.min, placeholder: c.ph || "" })));
            R(box, 
              h("div", { class: "tbl-scroll" }, h("table", { class: "t" },
                h("thead", {}, h("tr", {}, ...cols.map((c) => h("th", { class: c.type === "number" ? "n" : "" }, c.label)), h("th", {}))),
                h("tbody", {}, ...data.map((r, i) => h("tr", {}, ...inputs[i].map((el) => h("td", {}, el)),
                  h("td", {}, h("button", { class: "btn ghost small", onclick: () => { sync(inputs); data.splice(i, 1); draw(); } }, t("btn.delete")))))))),
              h("div", { class: "row", style: "justify-content:flex-start" }, h("button", { class: "btn ghost small", onclick: () => { sync(inputs); data.push({ ...blank }); draw(); } }, icon_plus(), t("btn.add"))));
            box._inputs = inputs;
          };
          const sync = (inputs) => data.forEach((r, i) => cols.forEach((c, j) => { const el = inputs[i][j]; r[c.key] = c.type === "check" ? el.checked : el.value; }));
          draw();
          add(pane, h("h3", {}, title), hint ? h("p", { class: "hint" }, hint) : null, box, err,
            h("div", { class: "row" }, h("button", { class: "btn blue", onclick: () => { sync(box._inputs); onSave(data, err); } }, t("btn.save"))));
        };
        const icon_plus = () => U.icon("plus");

        editor(T("sec.products"), T("productsHint"),
          [{ key: "code", label: t("admin.products.code") }, { key: "name", label: t("admin.products.name") }, { key: "tact", label: t("admin.products.tact"), type: "number", step: "0.1", min: "0.1" }],
          cfg.products.map((p) => ({ code: p.code, name: p.name, tact: p.target_tact_s })),
          (rows, err) => save({ products: rows.filter((r) => r.code.trim()).map((r) => ({ code: r.code, name: r.name, target_tact_s: parseFloat(String(r.tact).replace(",", ".")) })) }, err),
          { code: "", name: "", tact: "" });

        const profRows = cfg.profiles.map((p) => ({ name: p.name, from: p.start_time || "", to: p.end_time || "", a1: (p.breaks[0] || [])[0] || "", b1: (p.breaks[0] || [])[1] || "", a2: (p.breaks[1] || [])[0] || "", b2: (p.breaks[1] || [])[1] || "", a3: (p.breaks[2] || [])[0] || "", b3: (p.breaks[2] || [])[1] || "" }));
        editor(T("sec.profiles"), t("admin.shifts.hint"),
          [{ key: "name", label: t("admin.shifts.name") }, { key: "from", label: t("admin.shifts.from"), type: "time" }, { key: "to", label: t("admin.shifts.to"), type: "time" },
            ...[1, 2, 3].flatMap((n) => [{ key: "a" + n, label: `${t("admin.shifts.breakN", { n })} ${t("admin.shifts.breakFrom")}`, type: "time" }, { key: "b" + n, label: `${t("admin.shifts.breakN", { n })} ${t("admin.shifts.breakTo")}`, type: "time" }])],
          profRows,
          (rows, err) => save({ profiles: rows.filter((r) => r.name.trim()).map((r) => ({ name: r.name, start_time: r.from || null, end_time: r.to || null, breaks: [[r.a1, r.b1], [r.a2, r.b2], [r.a3, r.b3]].filter(([a, b]) => a && b) })) }, err),
          { name: "", from: "", to: "", a1: "", b1: "", a2: "", b2: "", a3: "", b3: "" });

        editor(T("sec.workers"), T("workersHint"),
          [{ key: "code", label: t("admin.workers.code") }, { key: "name", label: t("admin.workers.name") }],
          cfg.workers.map((w) => ({ code: w.code, name: w.name })),
          (rows, err) => save({ workers: rows.filter((r) => r.code.trim()).map((r) => ({ code: r.code, name: r.name })) }, err), { code: "", name: "" });

        const reasons = cfg.hold_reasons || st.cfg.hold_reasons;
        editor(T("sec.reasons"), T("reasonsHint"),
          [{ key: "code", label: t("admin.system.reasonCode") }, { key: "label", label: t("admin.system.reasonLabel") }, { key: "requires_note", label: t("admin.system.reasonNote"), type: "check" }],
          reasons.map((r) => ({ code: r.code, label: r.label, requires_note: !!r.requires_note })),
          (rows, err) => save({ hold_reasons: rows.filter((r) => r.code.trim()).map((r) => ({ code: r.code, label: r.label, requires_note: !!r.requires_note })) }, err), { code: "", label: "", requires_note: false });

        const A = cfg.alerts || st.cfg.alerts, Lm = cfg.limits || st.cfg.limits;
        const f = (v, a) => inp("number", v, a);
        const o = f(A.orange_s, { min: 1 }), r = f(A.red_s, { min: 1 }), of = f(Math.round(A.orange_max_frac * 100), { min: 1, max: 100 }), rf = f(Math.round(A.red_max_frac * 100), { min: 1, max: 100 });
        const fl = f(Lm.floor_pct, { min: 0 }), ce = f(Lm.ceiling_pct, { min: 1 });
        const pol = h("select", {}, h("option", { value: "reject", selected: Lm.short_policy === "reject" }, t("admin.alerts.policyReject")), h("option", { value: "flag", selected: Lm.short_policy === "flag" }, t("admin.alerts.policyFlag")));
        const aerr = h("p", { class: "err", hidden: true });
        add(pane, h("h3", {}, T("sec.alerts")),
          h("div", { class: "grid2" }, field(t("admin.alerts.orange"), o), field(t("admin.alerts.red"), r), field(t("admin.alerts.shortFrac"), of), field(t("admin.alerts.shortFracRed"), rf)),
          h("div", { class: "grid2" }, field(t("admin.alerts.floor"), fl), field(t("admin.alerts.ceiling"), ce)), field(t("admin.alerts.policy"), pol), aerr,
          h("div", { class: "row" }, h("button", { class: "btn blue", onclick: () => save({
            alerts: { orange_s: +o.value, red_s: +r.value, orange_max_frac: +of.value / 100, red_max_frac: +rf.value / 100 },
            limits: { floor_pct: +fl.value, ceiling_pct: +ce.value, short_policy: pol.value } }, aerr) }, t("btn.save"))));
        add(pane, msg);
      },

      // ---- line configuration file (.xlsx) ------------------------------------------
      async linefile(pane, redrawSide) {
        const id = S.lineId;
        window.LineFileUI.mount(pane, {
          h, t, errText, toast, hint: T("fileHint"), locked: null,
          base: id ? `/api/v1/hub/lines/${encodeURIComponent(id)}/linefile` : "/api/v1/hub/linefile",
          exportName: id ? `day-chuyen-${id}.xlsx` : null,
          headers: () => { S.last = performance.now(); return { "X-Hub-Token": S.token || "" }; },
          onAuthError: () => { S.token = null; stop(); showLogin(T("expired")); },
          onApplied: async (r) => { S.lineId = r.line_id; S.lines = await hapi("GET", "/lines"); redrawSide(); },
        });
      },

      // ---- stations + pairing ------------------------------------------------------
      async stations(pane) {
        const info = await hapi("GET", `/lines/${S.lineId}`);
        const order = inp("number", info.stations.length + 1, { min: 1, max: 99, "aria-label": T("order") });
        const box = h("div", {}); const err = h("p", { class: "err", hidden: true });
        const ordIn = {};
        add(pane, h("h3", {}, T("sec.pairing")), h("p", { class: "hint" }, T("pairingHint")),
          h("div", { class: "grid2" }, field(T("orderNew"), order)), box, err,
          h("div", { class: "row", style: "justify-content:flex-start" }, h("button", { class: "btn blue", onclick: async () => {
            try {
              const r = await hapi("POST", `/lines/${S.lineId}/pairing`, { station_order: +order.value });
              R(box, h("div", { class: "sum-card" }, h("div", { class: "pair-code num" }, r.code), h("p", { class: "hint" }, T("pairingCode", { time: st.tzFmt.format(new Date(r.expires_utc)) }))));
            } catch (e) { oops(err)(e); } } }, T("makeCode"))),
          h("h3", {}, T("sec.stations")),
          info.stations.length ? h("div", { class: "tbl-scroll" }, h("table", { class: "t" },
            h("thead", {}, h("tr", {}, h("th", {}, T("order")), h("th", {}, T("station")), h("th", {}, "ID"), h("th", {}, T("link")), h("th", {}))),
            h("tbody", {}, ...info.stations.map((s) => { const oi = inp("number", s.station_order, { min: 1, max: 99, "aria-label": T("order") }); ordIn[s.station_id] = oi;
              return h("tr", {}, h("td", { style: "width:90px" }, oi), h("td", {}, s.station_name || "—"), h("td", { class: "num" }, s.station_id),
                h("td", {}, h("span", { class: "chip " + (s.connected ? "running" : "hold") }, s.connected ? T("online") : T("offline"))),
                h("td", { class: "n" }, h("button", { class: "btn ghost small", onclick: async () => { try { await hapi("PUT", `/stations/${encodeURIComponent(s.station_id)}`, { order: +oi.value }); toast(t("admin.saved")); } catch (e) { toast(errText(e), true); } } }, t("btn.save")), " ",
                  h("button", { class: "btn ghost small", onclick: async () => { if (!confirm(T("confirmRemove", { name: s.station_name || s.station_id }))) return; try { await hapi("DELETE", `/stations/${encodeURIComponent(s.station_id)}`); R(pane, ); views.stations(pane); } catch (e) { toast(errText(e), true); } } }, t("btn.delete"))));
            })))) : h("p", { class: "hint" }, T("noStations")));
      },

      // ---- line report -------------------------------------------------------------
      async report(pane) {
        const l = cur();
        const info = await hapi("GET", `/lines/${S.lineId}`);
        const date = inp("date", new Intl.DateTimeFormat("en-CA", { timeZone: st.cfg.timezone, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date()), { "aria-label": T("date") });
        const prof = h("select", { "aria-label": T("shift") }, h("option", { value: "" }, T("allShifts")), ...info.config.profiles.map((p) => h("option", { value: p.name }, p.name)));
        const out = h("div", { class: "stack" });
        const q = () => `?date=${encodeURIComponent(date.value)}${prof.value ? "&profile=" + encodeURIComponent(prof.value) : ""}`;
        const run = async () => { R(out, h("p", { class: "hint" }, T("loading"))); try { R(out, ...reportView(await hapi("GET", `/lines/${S.lineId}/report${q()}`))); } catch (e) { R(out, h("p", { class: "err" }, errText(e))); } };
        const csv = async () => {
          try {
            const res = await fetch(`/api/v1/hub/lines/${S.lineId}/report.csv${q()}`, { headers: { "X-Hub-Token": S.token } });
            if (!res.ok) throw { code: "unknown", message: res.statusText };
            const blob = await res.blob(); const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `line_${S.lineId}_${date.value}.csv`; a.click(); URL.revokeObjectURL(a.href);
          } catch (e) { toast(errText(e), true); }
        };
        add(pane, h("h3", {}, `${T("tabs.report")} · ${l.name}`),
          h("div", { class: "grid2" }, field(T("date"), date), field(T("shift"), prof)),
          h("div", { class: "row", style: "justify-content:flex-start" }, h("button", { class: "btn blue", onclick: run }, T("view")), h("button", { class: "btn ghost", onclick: csv }, T("csv"))), out);
        run();
      },

      // ---- accounts (admin) --------------------------------------------------------
      async users(pane) {
        const list = await hapi("GET", "/users");
        const un = inp("text", "", { "aria-label": T("username"), autocomplete: "off" }), pw = inp("password", "", { "aria-label": T("password"), autocomplete: "new-password" }), dn = inp("text", "", { "aria-label": T("displayName") });
        const role = h("select", { "aria-label": T("role") }, h("option", { value: "leader" }, T("roles.leader")), h("option", { value: "admin" }, T("roles.admin")));
        const checks = S.lines.map((l) => ({ id: l.id, el: h("input", { type: "checkbox", style: "width:24px;height:24px" }) }));
        const err = h("p", { class: "err", hidden: true });
        add(pane, h("h3", {}, T("tabs.users")),
          h("div", { class: "tbl-scroll" }, h("table", { class: "t" }, h("thead", {}, h("tr", {}, h("th", {}, T("username")), h("th", {}, T("role")), h("th", {}, T("linesOf")), h("th", {}))),
            h("tbody", {}, ...list.map((u) => h("tr", {}, h("td", {}, `${u.username}${u.display_name ? " · " + u.display_name : ""}`), h("td", {}, T("roles." + u.role)), h("td", {}, u.role === "admin" ? T("allLines") : (u.lines.join(", ") || "—")),
              h("td", { class: "n" }, u.username === S.user.username ? "" : h("button", { class: "btn ghost small", onclick: async () => { try { await hapi("DELETE", `/users/${encodeURIComponent(u.username)}`); R(pane, ); views.users(pane); } catch (e) { toast(errText(e), true); } } }, t("btn.delete")))))))),
          h("h3", {}, T("newUser")), h("p", { class: "hint" }, T("userHint")),
          h("div", { class: "grid2" }, field(T("username"), un), field(T("password"), pw), field(T("displayName"), dn), field(T("role"), role)),
          h("div", { class: "grid2" }, ...checks.map((c) => h("label", { class: "f", style: "grid-auto-flow:column;justify-content:start;align-items:center;gap:10px" }, c.el, c.id))), err,
          h("div", { class: "row" }, h("button", { class: "btn blue", onclick: async () => {
            try { await hapi("POST", "/users", { username: un.value.trim(), password: pw.value, role: role.value, display_name: dn.value, lines: checks.filter((c) => c.el.checked).map((c) => c.id) }); toast(t("admin.saved")); R(pane, ); views.users(pane); }
            catch (e) { oops(err)(e); } } }, t("btn.add"))));
      },
    };

    // ---------------------------------------------------------- report view ---
    function kpi(label, value, cls, hint) { return h("div", { class: "kpi " + (cls || "") }, h("span", { class: "k" }, label), h("span", { class: "v num" }, value), hint ? h("span", { class: "h" }, hint) : null); }
    function barRow(label, frac, text, cls, marker) {
      return h("div", { class: "brow" }, h("div", { class: "blabel" }, label),
        h("div", { class: "btrack" }, h("div", { class: "bfill " + (cls || ""), style: `width:${Math.max(0, Math.min(1, frac)) * 100}%` }), marker != null ? h("div", { class: "bmark", style: `left:${marker * 100}%` }) : null),
        h("div", { class: "bval num" }, text));
    }
    function spark(series) {
      const w = 320, hgt = 56;
      const svg = document.createElementNS(SVGNS, "svg"); svg.setAttribute("viewBox", `0 0 ${w} ${hgt}`); svg.setAttribute("class", "spark"); svg.setAttribute("role", "img");
      if (!series.length) return svg;
      const vals = series.map((p) => p[1]); const max = Math.max(1, ...vals), min = Math.min(0, ...vals);
      const X = (i) => (i / Math.max(1, series.length - 1)) * (w - 4) + 2, Y = (v) => hgt - 4 - ((v - min) / (max - min || 1)) * (hgt - 8);
      const pl = document.createElementNS(SVGNS, "polyline"); pl.setAttribute("points", vals.map((v, i) => `${X(i)},${Y(v)}`).join(" ")); pl.setAttribute("fill", "none"); pl.setAttribute("stroke", "currentColor"); pl.setAttribute("stroke-width", "2");
      const z = document.createElementNS(SVGNS, "line"); z.setAttribute("x1", 0); z.setAttribute("x2", w); z.setAttribute("y1", Y(0)); z.setAttribute("y2", Y(0)); z.setAttribute("stroke", "#94a3b8"); z.setAttribute("stroke-dasharray", "4 4");
      svg.append(z, pl); return svg;
    }
    function reportView(r) {
      const reasonName = (c) => { const x = st.cfg.hold_reasons.find((y) => y.code === c); return x ? x.label : (V.reasons[c] || c); };
      const flow = r.line.mode === "flow";
      const out = [];
      out.push(h("div", { class: "kpis" },
        kpi(T("kpi.output"), num(r.output, 0), "", flow ? T("kpi.outputFlow") : T("kpi.outputSum")), kpi(T("kpi.target"), num(r.target, 0)),
        kpi(T("kpi.diff"), signed(r.diff, 0), r.diff >= 0 ? "good" : "bad"), kpi(T("kpi.takt"), secs(r.takt_s, 1)),
        kpi(T("kpi.availability"), pct(r.availability)), kpi(T("kpi.performance"), pct(r.performance)), kpi(T("kpi.oee"), pct(r.oee), "", T("kpi.oeeHint")),
        kpi(T("kpi.downtime"), dur(r.downtime_s), r.downtime_s > 0 ? "amber" : ""), kpi(T("kpi.noise"), String(r.noise_total))));
      if (r.stations_without_data.length) out.push(h("p", { class: "hint warn" }, T("noData", { list: r.stations_without_data.join(", ") })));
      if (flow && r.bottleneck) out.push(h("p", { class: "hint" }, T("bottleneck", { name: r.bottleneck.station_name, cycle: secs(r.bottleneck.stage_cycle_s, 1), util: pct(r.bottleneck.utilisation) })));
      // line balance: one bar per stage, the marker is the takt
      out.push(h("h3", {}, T("sec.balance")), h("p", { class: "hint" }, T("balanceHint")));
      const scale = 1.6;
      out.push(h("div", { class: "balance" }, ...r.stages.map((s) => barRow(`${s.order}. ${s.station_name}`, (s.utilisation || 0) / scale,
        s.stage_cycle_s ? `${secs(s.stage_cycle_s, 1)} · ${pct(s.utilisation)}` : "—", s.utilisation > 1.02 ? "bad" : s.utilisation > 0.9 ? "warn" : "ok", 1 / scale))));
      out.push(h("div", { class: "tbl-scroll" }, h("table", { class: "t" },
        h("thead", {}, h("tr", {}, ...["order", "station", "link", "actual", "target", "workerCycle", "stageCycle", "util", "availability", "performance", "oee"].map((k) => h("th", { class: k === "station" || k === "link" ? "" : "n" }, T("col." + k))))),
        h("tbody", {}, ...r.stages.map((s) => h("tr", {}, h("td", { class: "n num" }, String(s.order)), h("td", {}, s.station_name),
          h("td", {}, h("span", { class: "chip " + (s.connected ? "running" : "hold") }, s.connected ? T("online") : T("offline"))),
          h("td", { class: "n num" }, num(s.actual_qty, 0)), h("td", { class: "n num" }, num(s.target_qty, 0)), h("td", { class: "n num" }, secs(s.worker_cycle_s, 1)),
          h("td", { class: "n num" }, secs(s.stage_cycle_s, 1)), h("td", { class: "n num" }, pct(s.utilisation)), h("td", { class: "n num" }, pct(s.availability)),
          h("td", { class: "n num" }, pct(s.performance)), h("td", { class: "n num" }, pct(s.oee))))))));
      if (flow && r.wip.length) {
        out.push(h("h3", {}, T("sec.wip")), h("p", { class: "hint" }, T("wipHint")));
        out.push(h("div", { class: "grid2" }, ...r.wip.map((w) => h("div", { class: "sum-card" }, h("strong", {}, `${w.from} → ${w.to}`),
          spark(w.series), h("div", { class: "hint" }, T("wipStats", { max: w.max, avg: num(w.avg, 1), last: w.last }))))));
      }
      out.push(h("h3", {}, T("sec.pareto")));
      const maxS = Math.max(1, ...r.pareto.map((p) => p.seconds));
      out.push(r.pareto.length ? h("div", { class: "balance" }, ...r.pareto.map((p) => barRow(reasonName(p.reason), p.seconds / maxS, `${dur(p.seconds)} · ${p.count}×`, "warn"))) : h("p", { class: "hint" }, T("noHolds")));
      out.push(h("h3", {}, T("sec.changeovers")));
      out.push(r.changeovers.length ? h("table", { class: "t" }, h("thead", {}, h("tr", {}, h("th", {}, T("from")), h("th", {}, T("to")), h("th", { class: "n" }, T("count")), h("th", { class: "n" }, T("avg")))),
        h("tbody", {}, ...r.changeovers.map((c) => h("tr", {}, h("td", {}, c.from), h("td", {}, c.to), h("td", { class: "n num" }, String(c.count)), h("td", { class: "n num" }, dur(c.avg_s)))))) : h("p", { class: "hint" }, T("noChangeovers")));
      out.push(h("h3", {}, T("sec.workers")), h("p", { class: "hint" }, T("workersPolicy", { n: r.handovers })));
      out.push(r.workers.length ? h("table", { class: "t" }, h("thead", {}, h("tr", {}, h("th", {}, t("label.worker")), h("th", { class: "n" }, T("col.actual")), h("th", { class: "n" }, T("col.workerCycle")), h("th", {}, T("col.station")))),
        h("tbody", {}, ...r.workers.map((w) => h("tr", {}, h("td", {}, `${w.worker_code} · ${w.worker_name}`), h("td", { class: "n num" }, String(w.qty)), h("td", { class: "n num" }, secs(w.worker_cycle_s, 1)), h("td", {}, w.stations.join(", ")))))) : h("p", { class: "hint" }, "—"));
      return out;
    }

    showLogin();
  }

  return { open };
})();
