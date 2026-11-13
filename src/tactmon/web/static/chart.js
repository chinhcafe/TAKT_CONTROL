/* Dependency-free canvas chart (no CDN: factories may be offline).
 * One dot per cycle, target tact as a blue step line, plausibility floor/ceiling as dashed lines,
 * worker-cycle mean as a green/red line, rejected noise as grey crosses.
 * Handles ~1000 points smoothly: everything is a handful of canvas primitives per point. */
window.TactChart = (function () {
  function css(name, fallback) {
    const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return v || fallback;
  }

  function niceStep(range, target) {
    const raw = range / target;
    const p = Math.pow(10, Math.floor(Math.log10(raw)));
    const f = raw / p;
    return (f < 1.5 ? 1 : f < 3.5 ? 2 : f < 7.5 ? 5 : 10) * p;
  }

  function draw(canvas, d, T) {
    const dpr = window.devicePixelRatio || 1;
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (w < 10 || h < 10) return;
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }
    const g = canvas.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);

    const C = {
      ok: css("--ok", "#1b8a3a"), bad: css("--red", "#e11d1d"), blue: css("--blue", "#1459c7"),
      amber: css("--amber", "#b45309"), grey: css("--grey", "#6b7280"), grid: css("--line", "#e5e7eb"),
      ink: css("--ink", "#111827"), card: css("--card", "#ffffff"),
    };
    const fs = Math.max(12, Math.min(18, Math.round(h / 14)));
    g.font = `600 ${fs}px system-ui, "Segoe UI", sans-serif`;
    g.textBaseline = "middle";

    const pts = d.points || [];
    if (!pts.length) {
      g.fillStyle = C.grey;
      g.textAlign = "center";
      wrap(g, T.empty, w / 2, h / 2, w - 40, fs * 1.35);
      return;
    }

    // line labels live in a right-hand margin so they never sit on top of the dots
    const lastPt = pts[pts.length - 1];
    const labelDefs = [
      { txt: `${T.ceiling} ${fmt(lastPt.ceiling_s)}`, v: lastPt.ceiling_s, col: C.amber },
      { txt: `${T.targetShort} ${fmt(lastPt.target_tact_s)}`, v: lastPt.target_tact_s, col: C.blue },
      { txt: `${T.floor} ${fmt(lastPt.floor_s)}`, v: lastPt.floor_s, col: C.amber },
    ];
    if (d.workerAvg != null) labelDefs.push({ txt: `${T.avgShort} ${fmt(d.workerAvg)}`, v: d.workerAvg, col: d.workerAvg <= d.targetNow + 1e-9 ? C.ok : C.bad });
    const lblFs = Math.max(12, fs - 2);
    g.font = `700 ${lblFs}px system-ui, "Segoe UI", sans-serif`;
    const lblW = Math.ceil(Math.max(...labelDefs.map((l) => g.measureText(l.txt).width)));
    g.font = `600 ${fs}px system-ui, "Segoe UI", sans-serif`;
    const padL = Math.round(fs * 2.6), padR = lblW + 12, padT = Math.round(fs * 0.7), padB = Math.round(fs * 1.5);
    const iw = w - padL - padR, ih = h - padT - padB;
    const n0 = pts[0].n, n1 = pts[pts.length - 1].n;
    const xmin = n0 - 0.5, xmax = n1 + 0.5;
    let ymax = 0;
    for (const p of pts) ymax = Math.max(ymax, p.tact_s, p.ceiling_s || 0, p.target_tact_s * 1.2);
    ymax *= 1.06;
    const X = (n) => padL + ((n - xmin) / (xmax - xmin)) * iw;
    const Y = (v) => padT + ih - (v / ymax) * ih;

    // grid + y labels
    const step = niceStep(ymax, 4);
    g.textAlign = "right";
    g.lineWidth = 1;
    for (let v = 0; v <= ymax; v += step) {
      g.strokeStyle = C.grid;
      g.beginPath(); g.moveTo(padL, Y(v)); g.lineTo(w - padR, Y(v)); g.stroke();
      g.fillStyle = C.grey;
      g.fillText(String(Math.round(v * 10) / 10), padL - 6, Y(v));
    }
    // x ticks
    g.textAlign = "center";
    const xs = Math.max(1, Math.round(niceStep(xmax - xmin, Math.max(3, Math.floor(iw / (fs * 4))))));
    for (let n = Math.ceil(xmin / xs) * xs; n <= xmax; n += xs) {
      if (n < 1) continue;
      g.fillStyle = C.grey;
      g.fillText(String(n), X(n), h - padB / 2 + 2);
    }

    // step lines per point (target / floor / ceiling follow the product being run)
    const stepLine = (key, color, width, dash) => {
      g.strokeStyle = color; g.lineWidth = width; g.setLineDash(dash || []);
      g.beginPath();
      let prev = null;
      for (const p of pts) {
        const y = Y(p[key]), xa = X(p.n - 0.5), xb = X(p.n + 0.5);
        if (prev === null) g.moveTo(xa, y); else { g.lineTo(xa, prev); g.lineTo(xa, y); }
        g.lineTo(xb, y);
        prev = y;
      }
      g.stroke(); g.setLineDash([]);
    };
    stepLine("ceiling_s", C.amber, 1.6, [7, 5]);
    stepLine("floor_s", C.amber, 1.6, [7, 5]);
    stepLine("target_tact_s", C.blue, 2.6);

    // worker-cycle mean
    if (d.workerAvg != null) {
      const col = d.workerAvg <= d.targetNow + 1e-9 ? C.ok : C.bad;
      g.strokeStyle = col; g.lineWidth = 2.4; g.setLineDash([]);
      g.beginPath(); g.moveTo(padL, Y(d.workerAvg)); g.lineTo(w - padR, Y(d.workerAvg)); g.stroke();
    }

    // rejected noise
    g.strokeStyle = C.grey; g.lineWidth = 2;
    const cs = Math.max(3, fs * 0.28);
    for (const nz of d.noise || []) {
      if (nz.after_n < n0 - 1 || nz.after_n > n1) continue;
      const x = X(nz.after_n + 0.5), y = Y(Math.min(nz.tact_s, ymax));
      g.beginPath(); g.moveTo(x - cs, y - cs); g.lineTo(x + cs, y + cs); g.moveTo(x + cs, y - cs); g.lineTo(x - cs, y + cs); g.stroke();
    }

    // cycle dots
    const r = Math.max(3.5, Math.min(9, iw / pts.length / 2.2));
    for (const p of pts) {
      const col = p.ok ? C.ok : C.bad;
      g.beginPath(); g.arc(X(p.n), Y(p.tact_s), r, 0, Math.PI * 2);
      if (p.flag) { g.fillStyle = C.card; g.fill(); g.lineWidth = 2.6; g.strokeStyle = C.amber; g.stroke(); g.lineWidth = 1.6; g.strokeStyle = col; g.beginPath(); g.arc(X(p.n), Y(p.tact_s), r * 0.45, 0, Math.PI * 2); g.stroke(); }
      else { g.fillStyle = col; g.fill(); }
    }

    // margin labels, pushed apart so they never overlap
    g.textAlign = "left"; g.font = `700 ${lblFs}px system-ui, "Segoe UI", sans-serif`;
    const gap = lblFs * 1.15;
    const ls = labelDefs.map((l) => ({ ...l, y: Y(l.v) })).sort((a, b) => a.y - b.y);
    for (let i = 1; i < ls.length; i++) if (ls[i].y - ls[i - 1].y < gap) ls[i].y = ls[i - 1].y + gap;
    const overflow = ls[ls.length - 1].y - (h - padB);
    if (overflow > 0) ls.forEach((l) => { l.y -= overflow; });
    for (const l of ls) { g.fillStyle = l.col; g.fillText(l.txt, w - padR + 8, l.y); }
  }

  function fmt(v) { return new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 1 }).format(v) + " s"; }

  function wrap(g, text, cx, cy, maxW, lh) {
    const words = text.split(" "); const lines = []; let cur = "";
    for (const wd of words) { const t = cur ? cur + " " + wd : wd; if (g.measureText(t).width > maxW && cur) { lines.push(cur); cur = wd; } else cur = t; }
    lines.push(cur);
    lines.forEach((ln, i) => g.fillText(ln, cx, cy + (i - (lines.length - 1) / 2) * lh));
  }

  return { draw };
})();
