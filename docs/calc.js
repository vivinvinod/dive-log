/*
 * Dive physics recomputed from the logged profile.
 *
 * Decompression model: Bühlmann ZHL-16C (nitrogen only), integrated exactly per
 * profile segment with the Schreiner equation. Residual nitrogen is carried from
 * one dive to the next (surface intervals under 48 h), the same way Subsurface does.
 * The dive computer (Suunto, RGBM) uses a different model, so its numbers differ.
 * Informational only - never use for dive planning.
 */
window.DiveCalc = (() => {
  "use strict";
  const PH2O = 0.0627;          // bar, alveolar water vapour
  const FN2_AIR = 0.7902;
  const G = 9.80665;
  const GF_HIGH = 0.85;         // gradient factor used for NDL and ceiling
  const STEP = 20;              // s, longest gap between computed points
  const HT = [5, 8, 12.5, 18.5, 27, 38.3, 54.3, 77, 109, 146, 187, 239, 305, 390, 498, 635];
  const A = [1.1696, 1.0, 0.8618, 0.7562, 0.62, 0.5043, 0.441, 0.4, 0.375, 0.35, 0.3295, 0.3065, 0.2835, 0.261, 0.248, 0.2327];
  const B = [0.5578, 0.6514, 0.7222, 0.7825, 0.8126, 0.8434, 0.8693, 0.891, 0.9092, 0.9222, 0.9319, 0.9403, 0.9477, 0.9544, 0.9602, 0.9653];
  const K = HT.map((h) => Math.LN2 / h); // per minute
  const N = HT.length;

  const saturated = (psurf) => HT.map(() => (psurf - PH2O) * FN2_AIR);
  const offgas = (tissues, minutes, psurf) => {
    const pin = (psurf - PH2O) * FN2_AIR;
    return tissues.map((p, c) => pin + (p - pin) * Math.exp(-K[c] * minutes));
  };

  /** Tissue tensions after moving linearly from depth d0 to d1 over `minutes` (Schreiner equation). */
  function segment(tis, d0, d1, minutes, fO2, psurf, barPerM) {
    if (!(minutes > 0)) return tis;
    const fN2 = 1 - fO2;
    const pi0 = (psurf + d0 * barPerM - PH2O) * fN2;
    const R = (((d1 - d0) * barPerM) * fN2) / minutes;
    return tis.map((p0, c) => pi0 + R * (minutes - 1 / K[c]) - (pi0 - p0 - R / K[c]) * Math.exp(-K[c] * minutes));
  }

  /** Remaining no-deco time (min) at a constant depth, and the ceiling (m), for a gradient factor. */
  function ndlCeiling(tis, depth, fO2, gf, psurf, barPerM) {
    const pin = (psurf + depth * barPerM - PH2O) * (1 - fO2);
    let ceil = 0, ndl = Infinity;
    for (let c = 0; c < N; c++) {
      const tol = (tis[c] - A[c] * gf) / (gf / B[c] + 1 - gf);
      ceil = Math.max(ceil, (tol - psurf) / barPerM);
      const allowed = psurf + gf * (A[c] + psurf / B[c] - psurf);
      if (tis[c] >= allowed) ndl = 0;
      else if (pin > allowed) ndl = Math.min(ndl, -Math.log((allowed - pin) / (tis[c] - pin)) / K[c]);
    }
    return { ndl, ceiling: ceil };
  }

  /** Surface GF (%) of the leading compartment. */
  const surfaceGF = (tis, psurf) => Math.max(0, ...tis.map((pt, c) => ((pt - psurf) / (A[c] + psurf / B[c] - psurf)) * 100));

  /**
   * No-deco limit for a planned dive. Bottom time counts from leaving the surface,
   * descending at 18 m/min. An optional previous dive (square profile, 9 m/min ascent,
   * 3-minute stop at 5 m) and surface interval add residual nitrogen.
   */
  function planNdl({ depth, fO2 = 0.21, gf = GF_HIGH, salt = true, psurf = 1.01325, prev }) {
    const barPerM = ((salt ? 1030 : 1000) * G) / 1e5;
    let tis = saturated(psurf);
    if (prev && prev.depth > 0 && prev.time > 0) {
      const f = prev.fO2 || 0.21, desc = prev.depth / 18;
      tis = segment(tis, 0, prev.depth, desc, f, psurf, barPerM);
      tis = segment(tis, prev.depth, prev.depth, Math.max(0, prev.time - desc), f, psurf, barPerM);
      const stop = Math.min(5, prev.depth);
      tis = segment(tis, prev.depth, stop, (prev.depth - stop) / 9, f, psurf, barPerM);
      tis = segment(tis, stop, stop, 3, f, psurf, barPerM);
      tis = segment(tis, stop, 0, stop / 9, f, psurf, barPerM);
      tis = offgas(tis, prev.si || 0, psurf);
    }
    const startGF = surfaceGF(tis, psurf);
    const desc = depth / 18;
    tis = segment(tis, 0, depth, desc, fO2, psurf, barPerM);
    const r = ndlCeiling(tis, depth, fO2, gf, psurf, barPerM);
    return { ndl: r.ndl === Infinity ? Infinity : r.ndl <= 0 ? 0 : desc + r.ndl, startGF };
  }

  /** Fill long segments (manually entered dives) so charts have enough points. */
  function makeGrid(profile) {
    const out = [];
    for (let i = 0; i < profile.length; i++) {
      const [t, d, temp] = profile[i];
      if (i > 0) {
        const [t0, d0] = profile[i - 1];
        for (let s = t0 + STEP; s < t - 1; s += STEP) out.push({ t: s, d: d0 + ((d - d0) * (s - t0)) / (t - t0), temp: null, fill: true });
      }
      out.push({ t, d, temp });
    }
    let last = null;
    out.forEach((p) => { if (p.temp != null) last = p.temp; else p.temp = last; });
    return out;
  }

  /** Linear interpolation of a [[t, v]] list (sorted) at time t; null outside the range. */
  function interp(known, t) {
    if (!known.length || t < known[0][0] || t > known[known.length - 1][0]) return null;
    let lo = 0, hi = known.length - 1;
    while (hi - lo > 1) { const m = (lo + hi) >> 1; if (known[m][0] <= t) lo = m; else hi = m; }
    const [t0, v0] = known[lo], [t1, v1] = known[hi];
    return t1 === t0 ? v0 : v0 + ((v1 - v0) * (t - t0)) / (t1 - t0);
  }

  function analyse(dive, tissuesIn) {
    const psurf = dive.surfaceP || 1.01325;
    const barPerM = ((dive.density || 1030) * G) / 1e5;
    const fO2 = (dive.cylinder && dive.cylinder.o2) || 0.21, fN2 = 1 - fO2;
    const size = dive.cylinder && dive.cylinder.size;
    const prof = dive.profile || [];
    if (prof.length < 2) return { points: [], tissuesOut: tissuesIn, summary: {} };

    const pts = makeGrid(prof);
    const depthKnown = pts.map((p) => [p.t, p.d]);
    const pressKnown = prof.filter((p) => p[3] != null).map((p) => [p[0], p[3]]);
    const pamb = (d) => psurf + d * barPerM;
    const tEnd = pts[pts.length - 1].t;

    let tis = tissuesIn.slice();
    let area = 0;
    const S = { maxPpO2: 0, maxPpN2: 0, maxGF: 0, maxAscent: 0, maxDescent: 0, minNdl: Infinity, maxCeiling: 0 };

    pts.forEach((p, i) => {
      if (i > 0) {
        const q = pts[i - 1], dt = (p.t - q.t) / 60;
        if (dt > 0) tis = segment(tis, q.d, p.d, dt, fO2, psurf, barPerM);
        area += ((p.d + q.d) / 2) * (p.t - q.t);
      }
      const P = pamb(p.d);
      p.avg = p.t > 0 ? area / p.t : p.d;
      p.ppO2 = P * fO2;
      p.ppN2 = P * fN2;

      // per-compartment loading as % of the surfacing M-value (= surface GF of that tissue)
      p.tissue = tis.map((pt, c) => ((pt - psurf) / (A[c] + psurf / B[c] - psurf)) * 100);
      let lead = 0;
      for (let c = 1; c < N; c++) if (p.tissue[c] > p.tissue[lead]) lead = c;
      p.lead = lead;
      p.gf = Math.max(0, p.tissue[lead]);
      p.tissueN2 = tis[lead];

      // ceiling and no-deco limit at GF_HIGH
      const { ndl, ceiling: ceil } = ndlCeiling(tis, p.d, fO2, GF_HIGH, psurf, barPerM);
      p.ceiling = ceil;
      p.ndl = ndl;

      // vertical speed over a 1-minute window (positive = ascending)
      const t0 = Math.max(0, p.t - 30), t1 = Math.min(tEnd, p.t + 30);
      p.vs = t1 > t0 ? ((interp(depthKnown, t0) - interp(depthKnown, t1)) / (t1 - t0)) * 60 : 0;

      // tank pressure and surface air consumption over a 2-minute window
      p.pressure = interp(pressKnown, p.t);
      p.sac = null;
      if (size && p.d > 1) {
        const a = Math.max(0, p.t - 60), b = Math.min(tEnd, p.t + 60);
        const pa = interp(pressKnown, a), pb = interp(pressKnown, b);
        if (pa != null && pb != null && b > a) {
          const rate = ((pa - pb) / (b - a)) * 60; // bar/min
          if (rate >= 0) p.sac = (rate * size) / (P / psurf);
        }
      }

      S.maxPpO2 = Math.max(S.maxPpO2, p.ppO2);
      S.maxPpN2 = Math.max(S.maxPpN2, p.ppN2);
      S.maxGF = Math.max(S.maxGF, p.gf);
      S.maxAscent = Math.max(S.maxAscent, p.vs);
      S.maxDescent = Math.max(S.maxDescent, -p.vs);
      S.minNdl = Math.min(S.minNdl, ndl);
      S.maxCeiling = Math.max(S.maxCeiling, ceil);
    });

    S.endGF = pts[pts.length - 1].gf;
    // safety stop: time spent at 3-6 m (with a little sensor tolerance) after last leaving 9 m
    let lastDeep = -1;
    pts.forEach((p, i) => { if (p.d > 9) lastDeep = i; });
    let stopSec = 0;
    if (lastDeep >= 0) {
      for (let i = lastDeep + 1; i < pts.length; i++) {
        const a = pts[i - 1], b = pts[i];
        if (a.d >= 2.5 && a.d <= 6.5 && b.d >= 2.5 && b.d <= 6.5) stopSec += b.t - a.t;
      }
    }
    S.safetyStopMin = stopSec / 60;
    if (dive.manual) { S.maxAscent = null; S.maxDescent = null; } // straight-line profile: rates are meaningless
    S.startGF = pts[0].gf;
    return { points: pts, tissuesOut: tis, summary: S };
  }

  /** Analyse all dives in date order, carrying residual nitrogen between them. */
  function analyseAll(dives) {
    let tis = null, prevEnd = null;
    dives.forEach((d) => {
      const psurf = d.surfaceP || 1.01325;
      const start = new Date(`${d.date}T${d.time}:00`).getTime();
      const gapMin = prevEnd == null ? Infinity : (start - prevEnd) / 60000;
      tis = tis && gapMin < 48 * 60 && gapMin > 0 ? offgas(tis, gapMin, psurf) : saturated(psurf);
      d.surfaceInterval = Number.isFinite(gapMin) && gapMin > 0 && gapMin < 48 * 60 ? gapMin : null;
      const r = analyse(d, tis);
      d.calc = r.summary;
      d._points = r.points;
      tis = r.tissuesOut;
      prevEnd = start + (d.duration || 0) * 1000;
    });
  }

  return { analyseAll, planNdl, GF_HIGH, HALF_TIMES: HT, G };
})();
