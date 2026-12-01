/* Line configuration file (.xlsx): choose -> preview -> apply, export, example; and the card that changes the station of
 * this machine. Shared by the station settings and the line hub; the caller gives the URLs, the auth header and the helpers. */
(function () {
  "use strict";
  const SECTIONS = ["line", "products", "profiles", "workers", "hold_reasons", "station", "positions"];
  const MAX_LISTED = 40;

  async function request(opts, method, url, body, type) {
    let res;
    try {
      res = await fetch(url, { method, headers: Object.assign(type ? { "Content-Type": type } : {}, opts.headers()), body });
    } catch (e) { throw { code: "network", message: String(e) }; }
    if (!res.ok) {
      let data = null;
      try { data = await res.json(); } catch (e) { /* not JSON */ }
      throw { code: (data && data.error) || "unknown", message: (data && data.message) || res.statusText, data };
    }
    return res;
  }

  /* what a plan looks like: notices, a table of problems with a place, and one card per section */
  function kit(h, t) {
    const message = (i) => {
      const key = "linefile.issues." + i.code, text = t(key);
      let detail = i.detail || "";
      if (i.code === "skipped_line_managed") detail = t("linefile.sections." + detail);
      if (i.code === "hub_station_part") { const [part, ...rest] = detail.split(": "); detail = `${t("linefile.sections." + part)}: ${rest.join(": ")}`; }
      return (text === key ? i.code : text) + (detail ? ` (${detail})` : "");
    };
    const issueTable = (issues) => h("div", { class: "tbl-scroll" }, h("table", { class: "t lf-issues" },
      h("thead", {}, h("tr", {}, h("th", {}, t("linefile.sheet")), h("th", {}, t("linefile.row")), h("th", {}, t("linefile.column")), h("th", {}, t("linefile.problem")))),
      h("tbody", {}, ...issues.map((i) => h("tr", { class: i.level === "error" ? "lf-error" : "" },
        h("td", {}, i.sheet || "—"), h("td", { class: "num" }, i.row ? String(i.row) : "—"), h("td", {}, i.column || "—"), h("td", {}, message(i)))))));
    // the "line" and "station" sections list settings by field name: show words, never the codes
    const word = (group, code) => { const key = `linefile.${group}.${String(code).replace(/\./g, "_")}`, text = t(key); return text === key ? code : text; };
    function changeCard(c) {
      const settings = c.section === "line" || c.section === "station";
      const name = (item) => (settings ? word("items", item) : item);
      const val = (v) => (settings ? word("values", v) : v);
      const entry = (x) => { if (!settings) return x; const [item, ...rest] = x.split(" · "); return `${name(item)}: ${val(rest.join(" · "))}`; };
      const lines = [
        ...c.added.map((x) => ["add", "+ " + entry(x)]),
        ...c.changed.map(([item, before, after]) => ["chg", `~ ${name(item)}: ${val(before)} → ${val(after)}`]),
        ...c.removed.map((x) => ["del", "− " + entry(x)]),
      ];
      return h("div", { class: "sum-card lf-change" },
        h("h3", {}, t("linefile.sections." + c.section)),
        h("p", { class: "hint" }, t("linefile.counts", { added: c.added.length, changed: c.changed.length, removed: c.removed.length })),
        h("ul", {}, ...lines.slice(0, MAX_LISTED).map(([k, s]) => h("li", { class: "lf-" + k }, s))),
        lines.length > MAX_LISTED ? h("p", { class: "hint" }, t("linefile.more", { n: lines.length - MAX_LISTED })) : "");
    }
    /* notices first (those without a place as sentences), then the cards in a fixed order */
    function planNodes(plan, warnings) {
      const notices = [...(warnings || []), ...plan.notices];
      const placed = notices.filter((n) => n.sheet), general = notices.filter((n) => !n.sheet);
      return {
        notices: [...general.map((n) => h("p", { class: "hint warn" }, message(n))), placed.length ? issueTable(placed) : ""],
        cards: [...plan.changes].sort((a, b) => SECTIONS.indexOf(a.section) - SECTIONS.indexOf(b.section)).map(changeCard),
      };
    }
    return { message, issueTable, changeCard, planNodes };
  }

  /* opts: { h, t, errText, toast, headers(), base, exportName, hint, locked (string | null),
   *         onAuthError(), onApplied() }.  base serves POST {base}/preview, POST {base}/apply,
   *         GET {base}/export and GET {base}/template. */
  function mount(root, opts) {
    const { h, t } = opts;
    const K = kit(h, t);
    let file = null, bytes = null, station = "";
    const out = h("div", { class: "lf-out", "aria-live": "polite" });
    const stationSel = h("select", { onchange: () => { station = stationSel.value; preview(); } });
    const stationBox = h("label", { class: "f", hidden: true }, t("linefile.station"), stationSel);
    const input = h("input", { type: "file", accept: ".xlsx", "aria-label": t("linefile.choose"), onchange: async () => {
      file = input.files[0] || null;
      bytes = file ? await file.arrayBuffer() : null;  // read once: the apply sends exactly what was previewed
      station = ""; stationBox.hidden = true;
      if (bytes) preview(); else out.replaceChildren();
    } });
    const call = (method, url, body) => request(opts, method, url, body, "application/octet-stream");

    function failed(e) {
      if (e.code === "token_invalid") return opts.onAuthError();
      const issues = e.data && e.data.issues;
      out.replaceChildren(h("p", { class: "err" }, issues ? t("linefile.hasErrors", { n: issues.filter((i) => i.level === "error").length }) : opts.errText(e)),
        issues ? K.issueTable(issues) : "");
    }

    async function preview() {
      out.replaceChildren(h("p", { class: "hint" }, t("linefile.reading")));
      try {
        const q = station ? "?station=" + encodeURIComponent(station) : "";
        const r = await (await call("POST", `${opts.base}/preview${q}`, bytes)).json();
        if (r.stations && r.stations.length > 1) {
          stationBox.hidden = false;
          stationSel.replaceChildren(h("option", { value: "" }, t("linefile.pickLater")),
            ...r.stations.map((s) => h("option", { value: s.key }, `${s.key} · ${s.name} (${t("linefile.nPositions", { n: s.positions })})`)));
          stationSel.value = station;
        }
        showPlan(r.plan, r.warnings, r.creates_line ? r.line_id : null);
      } catch (e) { failed(e); }
    }

    function showPlan(plan, warnings, newLine) {
      const view = K.planNodes(plan, warnings);
      const applyBtn = h("button", { class: "btn blue", disabled: !!opts.locked, onclick: () => apply(plan) }, t("linefile.apply"));
      out.replaceChildren(
        newLine ? h("p", { class: "hint warn" }, t("linefile.createsLine", { id: newLine })) : "",
        ...view.notices,
        plan.empty ? h("p", { class: "hint" }, t("linefile.noChange"))
          : h("div", { class: "lf-confirm" }, h("p", { class: "hint" }, t("linefile.previewHint")), applyBtn),  // above the list: no scrolling to find it
        ...view.cards);
    }

    async function apply(plan) {
      try {
        const q = new URLSearchParams({ digest: plan.digest });
        if (station) q.set("station", station);
        const r = await (await call("POST", `${opts.base}/apply?${q}`, bytes)).json();
        out.replaceChildren(h("p", { class: "ok-text" }, t("linefile.applied")),
          r.signal_error ? h("p", { class: "err" }, t("linefile.signalError", { message: r.signal_error })) : "");
        opts.toast(t("linefile.applied"));
        input.value = ""; file = bytes = null; stationBox.hidden = true;
        await opts.onApplied(r);
      } catch (e) {
        if (e.code === "line_file_changed") { opts.toast(opts.errText(e), true); return preview(); }
        failed(e);
      }
    }

    async function download(kind, name) {
      try {
        const blob = await (await call("GET", `${opts.base}/${kind}`)).blob();
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob); a.download = name; a.click(); URL.revokeObjectURL(a.href);
        opts.toast(t("linefile.downloaded", { name }));
      } catch (e) { failed(e); }
    }

    root.append(
      h("p", { class: "hint" }, opts.hint),
      opts.locked ? h("p", { class: "hint warn" }, opts.locked) : "",
      h("div", { class: "row lf-actions" },
        opts.exportName ? h("button", { class: "btn ghost small", onclick: () => download("export", opts.exportName) }, t("linefile.export")) : "",
        h("button", { class: "btn ghost small", onclick: () => download("template", "mau-day-chuyen.xlsx") }, t("linefile.template"))),
      h("label", { class: "f" }, t("linefile.choose"), input),
      stationBox, out);
  }

  /* The card at the top of the Workers tab: which station of the line file this machine is, and a confirmed change.
   * opts: { h, t, errText, toast, headers(), base, openModal, onAuthError(), onChanged() } */
  async function stationCard(root, opts) {
    const { h, t } = opts;
    const K = kit(h, t);
    const card = h("div", { class: "sum-card lf-station" });
    root.append(card);
    let info;
    try { info = await (await request(opts, "GET", `${opts.base}/stations`)).json(); }
    catch (e) { if (e.code === "token_invalid") return opts.onAuthError(); card.append(h("p", { class: "err" }, opts.errText(e))); return; }

    const title = h("h3", {}, t("linefile.station_card.title"));
    if (!info.has_file) { card.append(title, h("p", { class: "hint" }, t("linefile.station_card.noFile"))); return; }

    const cur = info.stations.find((s) => s.key === info.current);
    const label = (s) => `${s.key} · ${s.name}`;
    const sel = h("select", { "aria-label": t("linefile.station_card.title"), disabled: info.shift_open },
      info.pending ? h("option", { value: "" }, t("linefile.station_card.pick")) : "",
      ...info.stations.map((s) => h("option", { value: s.key, selected: s.key === info.current }, `${label(s)} (${t("linefile.station_card.counts", { positions: s.positions, workers: s.workers })})`)));
    const btn = h("button", { class: "btn blue small", disabled: true, onclick: () => confirmChange(sel.value) }, info.pending ? t("linefile.station_card.choose") : t("linefile.station_card.change"));
    const refreshBtn = () => { btn.disabled = info.shift_open || !sel.value || sel.value === info.current; };
    sel.addEventListener("change", refreshBtn);
    refreshBtn();
    card.append(title,
      info.pending ? h("p", { class: "hint warn" }, t("linefile.station_card.pending"))
        : h("p", { class: "now" }, h("span", { class: "k" }, t("linefile.station_card.now")), " ", h("strong", {}, cur ? label(cur) : info.current || "—")),
      info.shift_open ? h("p", { class: "hint warn" }, t("linefile.station_card.locked")) : h("p", { class: "hint" }, t("linefile.station_card.hint")),
      h("div", { class: "row lf-pick" }, sel, btn));

    async function confirmChange(key) {
      let plan;
      try { plan = (await (await request(opts, "POST", `${opts.base}/station/preview?station=${encodeURIComponent(key)}`)).json()).plan; }
      catch (e) { if (e.code === "token_invalid") return opts.onAuthError(); opts.toast(opts.errText(e), true); return; }
      const target = info.stations.find((s) => s.key === key);
      opts.openModal((d, close) => {
        const view = K.planNodes(plan, []);
        const msg = h("p", { class: "err", hidden: true });
        const go = h("button", { class: "btn blue", "data-autofocus": "1", onclick: async () => {
          go.disabled = true;
          try {
            const r = await (await request(opts, "POST", `${opts.base}/station/apply?station=${encodeURIComponent(key)}&digest=${plan.digest}`)).json();
            close();
            opts.toast(t("linefile.station_card.done", { name: label(target) }));
            if (r.signal_error) opts.toast(t("linefile.signalError", { message: r.signal_error }), true);
            await opts.onChanged();
          } catch (e) {
            go.disabled = false;
            if (e.code === "token_invalid") { close(); return opts.onAuthError(); }
            msg.hidden = false; msg.textContent = opts.errText(e);
          }
        } }, t("linefile.station_card.confirmBtn", { key }));
        d.classList.add("wide");
        d.append(h("div", { class: "stack" },
          h("h2", {}, t("linefile.station_card.confirmTitle", { name: label(target) })),
          h("p", { class: "hint" }, t("linefile.station_card.confirmHint", { positions: target.positions })),
          h("div", { class: "lf-modal-body" }, ...view.notices, plan.empty ? h("p", { class: "hint" }, t("linefile.station_card.nothing")) : "", ...view.cards),
          msg,
          h("div", { class: "row" }, h("button", { class: "btn ghost", onclick: close }, t("btn.cancel")), go)));
      });
    }
  }

  window.LineFileUI = { mount, stationCard };
})();
