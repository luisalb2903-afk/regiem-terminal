{
'use strict';
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const COL = { bull: '#3fcf8e', neut: '#d6a64a', bear: '#ef5f57', ink: '#eceef2', hi: '#f3efe6', mut: '#8d929e', faint: '#5c616d', grid: '#1f2228' };
const BAND = { 1: 'rgba(63,207,142,.15)', 0: 'rgba(214,166,74,.16)', '-1': 'rgba(239,95,87,.14)' };
const REG = { 1: { c: COL.bull, t: 'Bullish', cls: 'b' }, 0: { c: COL.neut, t: 'Neutral', cls: 'n' }, '-1': { c: COL.bear, t: 'Bearish', cls: 'r' } };
const MODELS = [
  { k: 'sent', n: 'Sentiment', s: 'Sent', inv: false, d: 'Social-Aufmerksamkeit je Coin (LunarCrush): Interaktionen der letzten 7 Tage gegen den 90-Tage-Schnitt. Über der Schwelle wächst das Interesse. Ohne Social-Daten gilt der marktweite Fear & Greed Index.' },
  { k: 'mom', n: 'Momentum', s: 'Mom', inv: false, d: 'Trendstärke über mehrere Zeiträume (1D: 7/30/90/180 Tage, 4H: 1/3/7/30 Tage), bereinigt um die Volatilität des Coins.' },
  { k: 'crash', n: 'Crash', s: 'Crash', inv: true, d: 'Einbruchsrisiko aus einem Logit-Modell über alle Coins, monatlich neu geschätzt. Als Einbruch zählt ein Rückgang von mehr als 1,25 Standardabweichungen des Coins über den Horizont, die Schwelle passt sich also der Schwankung an. 50 = normales Risiko, darüber erhöht. Hier gilt umgekehrt: unter der Schwelle zählt bullish. Die Vorhersagekraft ist begrenzt, eher ein Risikohinweis.' },
  { k: 'hmm', n: 'HMM', s: 'HMM', inv: false, d: 'Hidden-Markov-Modell mit zwei Regimen auf kurzem und mittlerem Trend. Der Wert ist die Wahrscheinlichkeit, im Aufwärtsregime zu sein.' },
  { k: 'atr', n: 'ATR Flux', s: 'ATR', inv: false, d: 'Anteil der Aufwärtsbewegung an der gesamten Richtungsbewegung (Wilder-DMI, über die ATR normiert).' },
  { k: 'msar', n: 'MS-AR', s: 'MS-AR', inv: false, d: 'Markov-Switching-AR(1) nach Hamilton auf rollierenden Renditen. Der Wert ist die Wahrscheinlichkeit für das Expansions- statt des Stressregimes.' },
  { k: 'pos', n: 'Funding', s: 'Fund', inv: false, d: 'Positionierung über das Hyperliquid-Funding, kontra gelesen: ungewöhnlich hohes Funding bedeutet überfüllte Longs und zählt bearish. Historie aktuell ein Jahr.' },
];
const RANGES = { '30': 30, '90': 90, '365': 365, '1095': 1095, max: Infinity };
const BPD = { '1d': 1, '4h': 6 };
const HOURS = { '1d': 24, '4h': 4 };
const VIEWS = ['start', 'terminal', 'scanner', 'backtest', 'info'];

const DEF = { coin: 'BTC', tf: '1d', range: '90', sel: 'sent', thr: {}, on: {}, cm: 'avg', scanTf: '1d', scanSort: 'oi', bt: { mode: 'lf', range: 'max', cost: 0.065, fund: true } };
MODELS.forEach(m => { DEF.thr[m.k] = 50; DEF.on[m.k] = true; });
let S = JSON.parse(JSON.stringify(DEF));
try {
  const o = JSON.parse(localStorage.getItem('rt-state') || 'null');
  if (o) S = { ...S, ...o, thr: { ...S.thr, ...(o.thr || {}) }, on: { ...S.on, ...(o.on || {}) }, bt: { ...S.bt, ...(o.bt || {}) } };
} catch (e) { /* Speicher nicht verfügbar */ }
const save = () => { try { localStorage.setItem('rt-state', JSON.stringify(S)); } catch (e) { /* egal */ } };

let SUM = null, VIEW = 'start', D = null, BT = null, tok = 0, LIVE = false, AI_ON = false;
let HOME = null, NEWS = null, BRIEF = null, SAMPLE = null, MACRO = null, ETF = null, STATUS = null, WHALES = null, SOCIAL = null;
const CACHE = {};
const LAY = {};

// ------------------------------------------------------------------ Formate
const nf = (v, a = 0, b = a) => v.toLocaleString('de-DE', { minimumFractionDigits: a, maximumFractionDigits: b });
function fPx(v) {
  if (v == null || !isFinite(v)) return '–';
  const a = Math.abs(v);
  if (a >= 1000) return nf(v, 0);
  if (a >= 100) return nf(v, 1, 1);
  if (a >= 1) return nf(v, 2, 3);
  return v.toLocaleString('de-DE', { maximumSignificantDigits: 4 });
}
function fAxis(v) {
  const a = Math.abs(v);
  if (a >= 1e6) return nf(v / 1e6, 0, 2) + ' Mio.';
  if (a >= 1e4) return nf(v / 1e3, 0, 1) + ' Tsd.';
  return fPx(v);
}
const fPct = (v, d = 1) => (v == null || !isFinite(v)) ? '–' : (v > 0 ? '+' : v < 0 ? '−' : '') + nf(Math.abs(v * 100), d, d) + ' %';
function fUsd(v) {
  if (v == null || !isFinite(v)) return '–';
  if (v >= 1e9) return nf(v / 1e9, 2, 2) + ' Mrd. $';
  if (v >= 1e6) return nf(v / 1e6, 1, 1) + ' Mio. $';
  if (v >= 1e3) return nf(v / 1e3, 0) + ' Tsd. $';
  return nf(v, 0) + ' $';
}
const F_DAY = new Intl.DateTimeFormat('de-DE', { day: '2-digit', month: '2-digit', timeZone: 'UTC' });
const F_DAYY = new Intl.DateTimeFormat('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric', timeZone: 'UTC' });
const F_HR = new Intl.DateTimeFormat('de-DE', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
const F_MON = new Intl.DateTimeFormat('de-DE', { month: 'short', year: '2-digit', timeZone: 'UTC' });
const F_STAMP = new Intl.DateTimeFormat('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' });
function fBar(d, i, long) {
  const ms = d.t[i] * 1000;
  if (d.tf === '1d') return long ? F_DAYY.format(ms) : F_DAY.format(ms);
  return F_HR.format(ms + 4 * 3600e3) + ' Uhr';
}

// ------------------------------------------------------------------ Daten & Logik
function getData(coin, tf) {
  const key = coin + '_' + tf;
  if (!CACHE[key]) {
    CACHE[key] = fetch('data/' + encodeURIComponent(key) + '.json', { cache: 'no-cache' })
      .then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(d => { d.n = d.t.length; return d; })
      .catch(e => { delete CACHE[key]; throw e; });
  }
  return CACHE[key];
}
const isBull = (m, v) => m.inv ? v < S.thr[m.k] : v >= S.thr[m.k];
const sigKey = () => JSON.stringify([S.thr, S.on, S.cm]);
// Konsens = Durchschnitt aller Modelle (0–100), getestet walk-forward mit gesperrten Jahren 2024–2026 (siehe Info).
// 1D: bullish über 55, bearish unter 45. 4H mit Hysterese: bullish ab 65 bis unter 55, bearish ab 35 bis über 45.
const BANDS = { '1d': [55, 55], '4h': [65, 55] };
const isDefault = () => S.cm === 'avg' && MODELS.every(m => S.on[m.k] && S.thr[m.k] === 50);
function scoreFrom(get) {
  let sum = 0, n = 0, k = 0;
  for (const m of MODELS) {
    if (!S.on[m.k]) continue;
    const v = get(m.k);
    if (v == null) continue;
    n++; if (isBull(m, v)) k++;
    sum += (m.inv ? S.thr[m.k] - v : v - S.thr[m.k]) / 50;
  }
  return [n >= 3 ? Math.max(0, Math.min(100, 50 + 50 * sum / n)) : null, k, n];
}
function regStep(prev, s, tf) {
  if (s == null) return null;
  const [en, ex] = BANDS[tf] || BANDS['1d'];
  let p = prev || 0;
  if (p === 1 && s < ex) p = 0; else if (p === -1 && s > 100 - ex) p = 0;
  if (p === 0) p = s > en ? 1 : s < 100 - en ? -1 : 0;
  return p;
}
// Regime aus den letzten Werten (Start, Scanner, Coin-Liste): mit Standard-Einstellungen exakt der Server-Wert inkl. Hysterese
function lastReg(inf, tf) {
  const get = mk => inf.m[mk] == null ? null : inf.m[mk];
  if (S.cm === 'vote') { const [k, n] = votesFrom(get); return { r: regimeOf(k, n), k, n, s: null }; }
  const [s, k, n] = scoreFrom(get);
  if (isDefault() && inf.reg !== undefined) return { r: inf.reg, k, n, s: inf.kons ?? s };
  return { r: regStep(0, s, tf), k, n, s };
}
function regimeOf(k, n) {
  if (n < 3) return null;
  const b = Math.floor(n / 3);
  return k >= n - b ? 1 : k <= b ? -1 : 0;
}
function votesFrom(get) {
  let k = 0, n = 0;
  for (const m of MODELS) {
    if (!S.on[m.k]) continue;
    const v = get(m.k);
    if (v == null) continue;
    n++; if (isBull(m, v)) k++;
  }
  return [k, n];
}
function regimes(d) {
  const key = sigKey();
  if (d._rk === key) return d._r;
  const reg = new Array(d.n), kk = new Int8Array(d.n), nn = new Int8Array(d.n), sc = new Array(d.n);
  const srv = isDefault() && d.k && d.r && d.k.length === d.n;
  let prev = 0;
  for (let i = 0; i < d.n; i++) {
    const get = mk => d.m[mk] ? d.m[mk][i] : null;
    if (S.cm === 'vote') {
      const [k, n] = votesFrom(get);
      kk[i] = k; nn[i] = n; reg[i] = regimeOf(k, n); sc[i] = null;
    } else {
      const [s, k, n] = scoreFrom(get);
      kk[i] = k; nn[i] = n;
      sc[i] = srv ? d.k[i] : s;
      reg[i] = srv ? d.r[i] : regStep(prev, s, d.tf);
      prev = reg[i] ?? 0;
    }
  }
  d._rk = key; d._r = { reg, kk, nn, sc };
  return d._r;
}
const konsTxt = (R, i) => S.cm === 'vote' || R.sc[i] == null ? `${R.kk[i]}/${R.nn[i]}` : `Score ${Math.round(R.sc[i])}`;
function rangeIdx(d, rk) {
  const days = RANGES[rk];
  const bars = days === Infinity ? d.n : Math.round(days * BPD[d.tf]);
  return [Math.max(0, d.n - bars), d.n - 1];
}
function sigStats(d, m, i0, i1) {
  const H = d.tf === '1d' ? 7 : 6, a = d.m[m.k];
  if (!a) return null;
  let nb = 0, ne = 0, sb = 0, se = 0, hb = 0, he = 0;
  for (let i = i0; i <= i1 - H; i++) {
    const v = a[i];
    if (v == null) continue;
    const f = d.c[i + H] / d.c[i] - 1;
    if (isBull(m, v)) { nb++; sb += f; if (f > 0) hb++; } else { ne++; se += f; if (f < 0) he++; }
  }
  return { nb, ne, hb: nb ? hb / nb : null, he: ne ? he / ne : null, edge: nb && ne ? sb / nb - se / ne : null, H };
}
function runBacktest(d, sig, i0, i1, mode, cost, useFund) {
  const hrs = HOURS[d.tf], bpy = 365 * BPD[d.tf];
  let eq = 1, peak = 1, mdd = 0, pos = 0, inm = 0, trades = 0, wins = 0, tr = 0, sum = 0, sum2 = 0, n = 0;
  const curve = new Float64Array(Math.max(1, i1 - i0 + 1));
  curve[0] = 1;
  for (let i = i0; i < i1; i++) {
    let s = sig(i);
    if (s == null || !isFinite(s)) s = 0;
    if (mode === 'lf' && s < 0) s = 0;
    if (s !== pos) { if (pos !== 0) { trades++; if (tr > 0) wins++; } tr = 0; }
    const ch = Math.abs(s - pos);
    const r = d.c[i + 1] / d.c[i] - 1;
    const fv = d.f[i + 1];
    const fu = useFund ? (fv != null ? fv / 1e7 : d.fmean * hrs) : 0;
    const p = s * r - s * fu - cost * ch;
    pos = s;
    eq *= 1 + p;
    if (eq > peak) peak = eq;
    if (eq / peak - 1 < mdd) mdd = eq / peak - 1;
    if (s !== 0) { inm++; tr = (1 + tr) * (1 + p) - 1; }
    sum += p; sum2 += p * p; n++;
    curve[i - i0 + 1] = eq;
  }
  if (pos !== 0) { trades++; if (tr > 0) wins++; }
  const mean = n ? sum / n : 0, sd = n ? Math.sqrt(Math.max(0, sum2 / n - mean * mean)) : 0;
  return { ret: eq - 1, cagr: n ? Math.pow(Math.max(eq, 1e-9), bpy / n) - 1 : 0, mdd, sharpe: sd > 0 ? mean / sd * Math.sqrt(bpy) : 0, expo: n ? inm / n : 0, trades, hit: trades ? wins / trades : null, curve };
}

// ------------------------------------------------------------------ Canvas-Helfer
function fit(cv) {
  const r = cv.getBoundingClientRect();
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  const W = Math.max(60, r.width), H = Math.max(60, r.height);
  const w = Math.round(W * dpr), h = Math.round(H * dpr);
  if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
  const ctx = cv.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, W, H);
  return { ctx, W, H };
}
function niceTicks(lo, hi, n) {
  const span = hi - lo;
  if (!(span > 0)) return [lo];
  const st0 = span / n, mag = Math.pow(10, Math.floor(Math.log10(st0))), e = st0 / mag;
  const st = (e >= 7.5 ? 10 : e >= 3.5 ? 5 : e >= 1.5 ? 2 : 1) * mag;
  const out = [];
  for (let v = Math.ceil(lo / st) * st; v <= hi + st * 1e-9; v += st) out.push(v);
  return out;
}
function logTicks(lo, hi) {
  const out = [];
  for (let e = Math.floor(Math.log10(lo)); e <= Math.ceil(Math.log10(hi)); e++)
    for (const m of [1, 2, 5]) { const v = m * Math.pow(10, e); if (v >= lo && v <= hi) out.push(v); }
  return out.length >= 2 ? (out.length > 7 ? out.filter((_, i) => i % 2 === 0) : out) : niceTicks(lo, hi, 4);
}
function xLabels(ctx, d, i0, i1, X, y, W) {
  const span = (d.t[i1] - d.t[i0]) / 86400;
  const want = Math.max(2, Math.floor(W / 92));
  const step = Math.max(1, Math.ceil((i1 - i0) / want));
  ctx.fillStyle = COL.mut; ctx.textAlign = 'center'; ctx.textBaseline = 'alphabetic';
  for (let i = i1; i >= i0; i -= step) {
    const ms = d.t[i] * 1000;
    const lab = span > 240 ? F_MON.format(ms) : F_DAY.format(ms);
    const x = X(i);
    ctx.fillText(lab, Math.min(Math.max(x, 22), W - 22), y);
  }
}
function showTip(tip, fig, x, y, html) {
  tip.innerHTML = html;
  tip.hidden = false;
  const fw = fig.clientWidth, fh = fig.clientHeight, tw = tip.offsetWidth, th = tip.offsetHeight;
  let left = x + 16;
  if (left + tw > fw - 4) left = x - tw - 16;
  tip.style.left = Math.max(4, left) + 'px';
  tip.style.top = Math.max(4, Math.min(y - th / 2, fh - th - 4)) + 'px';
}

// ------------------------------------------------------------------ Markt & Modelle
function drawMarket(hover) {
  const cv = $('#mkCv'), { ctx, W, H } = fit(cv), d = D;
  if (!d) return;
  const [i0, i1] = rangeIdx(d, S.range), R = regimes(d);
  const mob = W < 560;
  const L = mob ? 52 : 68, Rp = 8, T = 8;
  const rh = mob ? 9 : 12, gap = 2, nm = MODELS.length, heatH = nm * rh + (nm - 1) * gap;
  const pH = H - T - heatH - 40, pw = W - L - Rp, N = Math.max(1, i1 - i0);
  const X = i => L + (i - i0) / N * pw;
  let lo = Infinity, hi = -Infinity;
  for (let i = i0; i <= i1; i++) { if (d.c[i] < lo) lo = d.c[i]; if (d.c[i] > hi) hi = d.c[i]; }
  const useLog = hi / lo > 3.5;
  if (useLog) { lo /= 1.04; hi *= 1.04; } else { const p = (hi - lo) * 0.07 || hi * 0.01; lo -= p; hi += p; }
  const Y = useLog ? v => T + (Math.log(hi) - Math.log(v)) / (Math.log(hi) - Math.log(lo)) * pH : v => T + (hi - v) / (hi - lo) * pH;
  const bandW = pw / N;
  // Regime-Bänder (zusammengefasst)
  let s = i0;
  for (let i = i0 + 1; i <= i1 + 1; i++) {
    if (i <= i1 && R.reg[i] === R.reg[s]) continue;
    const r = R.reg[s];
    if (r != null) {
      const x0 = Math.max(L, X(s) - bandW / 2), x1 = Math.min(L + pw, X(i - 1) + bandW / 2);
      ctx.fillStyle = BAND[r]; ctx.fillRect(x0, T, x1 - x0, pH);
    }
    s = i;
  }
  // Raster + Achse
  ctx.font = (mob ? '10.5px' : '11.5px') + ' Inter, system-ui, sans-serif';
  ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
  const ticks = useLog ? logTicks(lo, hi) : niceTicks(lo, hi, mob ? 4 : 5);
  for (const v of ticks) {
    const y = Y(v);
    if (y < T + 4 || y > T + pH - 2) continue;
    ctx.strokeStyle = 'rgba(255,255,255,.06)'; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(L, Math.round(y) + .5); ctx.lineTo(L + pw, Math.round(y) + .5); ctx.stroke();
    ctx.fillStyle = COL.mut; ctx.fillText('$' + fAxis(v), L - 7, y);
  }
  // Kurslinie in Regime-Farbe
  ctx.lineWidth = mob ? 1.7 : 2; ctx.lineJoin = 'round'; ctx.lineCap = 'round';
  let run = i0 + 1;
  const colAt = i => R.reg[i] == null ? '#c9ccd4' : REG[R.reg[i]].c;
  for (let i = i0 + 2; i <= i1 + 1; i++) {
    if (i <= i1 && colAt(i) === colAt(run)) continue;
    ctx.strokeStyle = colAt(run); ctx.beginPath(); ctx.moveTo(X(run - 1), Y(d.c[run - 1]));
    for (let j = run; j < i; j++) ctx.lineTo(X(j), Y(d.c[j]));
    ctx.stroke(); run = i;
  }
  if (i1 === i0) { ctx.fillStyle = colAt(i0); ctx.fillRect(X(i0) - 2, Y(d.c[i0]) - 2, 4, 4); }
  // Heatmap
  const hy0 = T + pH + 10;
  ctx.textAlign = 'right'; ctx.textBaseline = 'middle'; ctx.font = (mob ? '9.5px' : '11px') + ' Inter, system-ui, sans-serif';
  MODELS.forEach((m, j) => {
    const y = hy0 + j * (rh + gap), a = d.m[m.k];
    ctx.fillStyle = m.k === S.sel ? COL.hi : (S.on[m.k] ? '#b9bcc5' : COL.faint);
    ctx.fillText(mob ? m.s : m.n, L - 7, y + rh / 2 + .5);
    ctx.fillStyle = '#1c1e23'; ctx.fillRect(L, y, pw, rh);
    if (!a) return;
    let st = i0;
    const state = i => a[i] == null ? null : isBull(m, a[i]);
    for (let i = i0 + 1; i <= i1 + 1; i++) {
      if (i <= i1 && state(i) === state(st)) continue;
      const b = state(st);
      if (b != null) {
        const x0 = Math.max(L, X(st) - bandW / 2), x1 = Math.min(L + pw, X(i - 1) + bandW / 2);
        ctx.globalAlpha = S.on[m.k] ? .9 : .3;
        ctx.fillStyle = b ? COL.bull : COL.bear; ctx.fillRect(x0, y, Math.max(1, x1 - x0), rh);
        ctx.globalAlpha = 1;
      }
      st = i;
    }
    if (m.k === S.sel) { ctx.strokeStyle = 'rgba(243,239,230,.85)'; ctx.lineWidth = 1; ctx.strokeRect(L + .5, y - .5, pw - 1, rh + 1); }
  });
  ctx.font = (mob ? '10.5px' : '11.5px') + ' Inter, system-ui, sans-serif';
  xLabels(ctx, d, i0, i1, X, hy0 + heatH + 18, W);
  if (hover != null) {
    const x = X(hover);
    ctx.strokeStyle = 'rgba(243,239,230,.5)'; ctx.lineWidth = 1; ctx.setLineDash([3, 3]);
    ctx.beginPath(); ctx.moveTo(Math.round(x) + .5, T); ctx.lineTo(Math.round(x) + .5, hy0 + heatH); ctx.stroke(); ctx.setLineDash([]);
    ctx.fillStyle = colAt(hover); ctx.beginPath(); ctx.arc(x, Y(d.c[hover]), 4, 0, 7); ctx.fill();
    ctx.strokeStyle = '#0d0e11'; ctx.lineWidth = 1.5; ctx.stroke();
  }
  LAY.mk = { i0, i1, L, pw, N };
}
function marketTip(i) {
  const d = D, R = regimes(d), r = R.reg[i];
  let h = `<b>${esc(fBar(d, i, true))}</b><div class="r"><span>${esc(d.coin)}</span><span>$${esc(fPx(d.c[i]))}</span></div>`;
  h += `<div class="r"><span>Konsens</span><span style="color:${r == null ? COL.mut : REG[r].c}">${r == null ? '–' : REG[r].t} · ${konsTxt(R, i)}</span></div>`;
  for (const m of MODELS) {
    const v = d.m[m.k] ? d.m[m.k][i] : null;
    const c = v == null ? COL.faint : isBull(m, v) ? COL.bull : COL.bear;
    h += `<div class="r"><span><i style="background:${c}"></i>${esc(m.n)}</span><span>${v == null ? '–' : v + ' %'}</span></div>`;
  }
  return h;
}

// ------------------------------------------------------------------ Modell-Detail
function drawModel(hover) {
  const cv = $('#mdCv'), { ctx, W, H } = fit(cv), d = D;
  if (!d) return;
  const m = MODELS.find(x => x.k === S.sel), a = d.m[m.k];
  const [i0, i1] = rangeIdx(d, S.range), mob = W < 560;
  const L = mob ? 30 : 36, Rp = 8, T = 8, pH = H - T - 30, pw = W - L - Rp, N = Math.max(1, i1 - i0);
  const X = i => L + (i - i0) / N * pw, Y = v => T + (100 - v) / 100 * pH, bandW = pw / N;
  ctx.font = (mob ? '10.5px' : '11.5px') + ' Inter, system-ui, sans-serif';
  let any = false;
  if (a) {
    let st = i0;
    const state = i => a[i] == null ? null : isBull(m, a[i]);
    for (let i = i0 + 1; i <= i1 + 1; i++) {
      if (i <= i1 && state(i) === state(st)) continue;
      const b = state(st);
      if (b != null) {
        any = true;
        const x0 = Math.max(L, X(st) - bandW / 2), x1 = Math.min(L + pw, X(i - 1) + bandW / 2);
        ctx.fillStyle = b ? 'rgba(63,207,142,.13)' : 'rgba(239,95,87,.12)'; ctx.fillRect(x0, T, x1 - x0, pH);
      }
      st = i;
    }
  }
  ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
  for (const v of [0, 25, 50, 75, 100]) {
    const y = Y(v);
    ctx.strokeStyle = 'rgba(255,255,255,.05)'; ctx.beginPath(); ctx.moveTo(L, Math.round(y) + .5); ctx.lineTo(L + pw, Math.round(y) + .5); ctx.stroke();
    ctx.fillStyle = COL.mut; ctx.fillText(String(v), L - 6, y);
  }
  const ty = Y(S.thr[m.k]);
  ctx.strokeStyle = 'rgba(243,239,230,.55)'; ctx.setLineDash([4, 4]); ctx.beginPath(); ctx.moveTo(L, ty); ctx.lineTo(L + pw, ty); ctx.stroke(); ctx.setLineDash([]);
  if (a) {
    ctx.strokeStyle = COL.hi; ctx.lineWidth = mob ? 1.5 : 1.8; ctx.lineJoin = 'round';
    let open = false;
    ctx.beginPath();
    for (let i = i0; i <= i1; i++) {
      const v = a[i];
      if (v == null) { open = false; continue; }
      if (!open) { ctx.moveTo(X(i), Y(v)); open = true; } else ctx.lineTo(X(i), Y(v));
    }
    ctx.stroke();
  }
  if (!any) {
    ctx.fillStyle = COL.mut; ctx.textAlign = 'center';
    ctx.fillText(a ? 'In diesem Zeitraum noch keine Werte (zu wenig Historie)' : 'Für diesen Coin keine Daten', L + pw / 2, T + pH / 2);
  }
  xLabels(ctx, d, i0, i1, X, H - 8, W);
  if (hover != null && a) {
    const x = X(hover);
    ctx.strokeStyle = 'rgba(243,239,230,.5)'; ctx.setLineDash([3, 3]); ctx.beginPath(); ctx.moveTo(Math.round(x) + .5, T); ctx.lineTo(Math.round(x) + .5, T + pH); ctx.stroke(); ctx.setLineDash([]);
    if (a[hover] != null) { ctx.fillStyle = COL.hi; ctx.beginPath(); ctx.arc(x, Y(a[hover]), 3.5, 0, 7); ctx.fill(); }
  }
  LAY.md = { i0, i1, L, pw, N };
}
function renderModelPanel() {
  const d = D, m = MODELS.find(x => x.k === S.sel);
  $('#mdName').textContent = m.n;
  $('#thrIn').value = S.thr[m.k];
  $('#onIn').checked = !!S.on[m.k];
  $('#mdDesc').textContent = m.d;
  const st = sigStats(d, m, 0, d.n - 1);
  const el = $('#mdStats');
  if (!st || (!st.nb && !st.ne)) { el.textContent = 'Noch zu wenig Historie für eine Auswertung.'; return; }
  const hz = d.tf === '1d' ? '7 Tage' : '24 Stunden';
  el.innerHTML = `<span>Treffer bullish <b>${st.hb == null ? '–' : nf(st.hb * 100, 0) + ' %'}</b></span>`
    + `<span>Treffer bearish <b>${st.he == null ? '–' : nf(st.he * 100, 0) + ' %'}</b></span>`
    + `<span>Vorsprung <b class="${st.edge > 0 ? 'up' : 'dn'}">${st.edge == null ? '–' : fPct(st.edge, 2).replace(' %', ' %-Pkt.')}</b></span>`
    + `<span>Horizont ${hz} · ${nf(st.nb + st.ne, 0)} Signale, gesamte Historie</span>`;
}

// ------------------------------------------------------------------ Aktuell & Live
function renderToday() {
  const d = D, i = d.n - 1, R = regimes(d), r = R.reg[i];
  const v = $('#verdict');
  v.textContent = r == null ? '–' : REG[r].t;
  v.style.color = r == null ? COL.mut : REG[r].c;
  $('#vsub').textContent = (S.cm === 'vote' || R.sc[i] == null ? '' : `Konsens-Score ${Math.round(R.sc[i])} · `) + `${R.kk[i]} von ${R.nn[i]} Modellen bullish · ${fBar(d, i, true)}`;
  $('#cmSel').value = S.cm;
  $('#todayWhen').textContent = d.tf === '1d' ? 'letzte Tageskerze (UTC)' : 'letzte 4H-Kerze';
  $('#mlist').innerHTML = MODELS.map(m => {
    const a = d.m[m.k], val = a ? a[i] : null;
    const c = val == null ? COL.faint : isBull(m, val) ? COL.bull : COL.bear;
    return `<button type="button" class="mrow${S.on[m.k] ? '' : ' off'}" role="listitem" data-k="${m.k}" aria-pressed="${m.k === S.sel}">`
      + `<span class="dot" style="background:${c}"></span><span class="nm">${esc(m.n)}</span>`
      + `<span class="bar"><i style="width:${val == null ? 0 : val}%;background:${c}"></i><s style="left:${S.thr[m.k]}%"></s></span>`
      + `<span class="val">${val == null ? '–' : val + ' %'}</span></button>`;
  }).join('');
}
function coinCtx() { return SUM.coins.find(c => c.coin === S.coin) || {}; }
function renderLive() {
  const e = coinCtx(), d = D, inf = d.info || {};
  const chg = e.px && e.prev ? e.px / e.prev - 1 : null;
  const fa = e.fund != null ? e.fund * 24 * 365 : null;
  const k = [
    ['Mark-Preis', '$' + fPx(e.px), `<em class="${chg >= 0 ? 'up' : 'dn'}">${fPct(chg, 2)} 24h</em>`],
    ['Funding p. a.', fPct(fa, 1), `<em>${e.fund == null ? '' : nf(e.fund * 100, 4, 4) + ' % je Stunde'}</em>`],
    ['Open Interest', fUsd(e.oi), ''],
    ['Volumen 24h', fUsd(e.vol), ''],
    ['Premium', e.prem == null ? '–' : fPct(e.prem, 3), '<em>Mark vs. Oracle</em>'],
    ['Max. Hebel', e.lev ? e.lev + '×' : '–', ''],
  ];
  $('#kpis').innerHTML = k.map(([a, b, c]) => `<div class="kpi"><small>${a}</small><b>${esc(b)}</b>${c}</div>`).join('');
  renderDeriv();
  $('#liveWhen').textContent = SUM.ctx_ts ? 'Stand ' + F_STAMP.format(SUM.ctx_ts) : '';
  const hz = d.tf === '1d' ? '14 Tagen' : '3 Tagen';
  $('#crashNote').textContent = inf.crash_p != null
    ? `Crash-Modell: ${nf(inf.crash_p * 100, 0)} % Wahrscheinlichkeit für einen Einbruch von mindestens ${nf(inf.crash_thr * 100, 0)} % in den nächsten ${hz} (Normalwert ${nf(inf.crash_base * 100, 0)} %).`
    : '';
}

// ------------------------------------------------------------------ Scanner
function renderScanner() {
  const tf = S.scanTf;
  const rows = SUM.coins.filter(e => e[tf]).map(e => {
    const inf = e[tf], x = lastReg(inf, tf);
    return { e, inf, k: x.k, n: x.n, r: x.r, s: x.s, chg: e.px && e.prev ? e.px / e.prev - 1 : null };
  });
  const so = S.scanSort;
  rows.sort((a, b) => so === 'chg' ? (b.chg ?? -9) - (a.chg ?? -9)
    : so === 'score' ? ((b.r ?? -2) - (a.r ?? -2)) || ((b.s ?? b.k / (b.n || 1) * 100) - (a.s ?? a.k / (a.n || 1) * 100)) || (b.e.oi - a.e.oi)
    : (b.e.oi || 0) - (a.e.oi || 0));
  const head = '<thead><tr><th>Coin</th><th>Preis</th><th>24h</th><th>Konsens</th><th>Modelle</th><th>Funding p. a.</th><th>Open Interest</th></tr></thead>';
  const body = rows.map(({ e, inf, k, n, r, s, chg }) => {
    const dots = MODELS.map(m => {
      const v = inf.m[m.k];
      const c = v == null || !S.on[m.k] ? '#2c2f37' : isBull(m, v) ? COL.bull : COL.bear;
      return `<i style="background:${c}" title="${esc(m.n)}: ${v == null ? '–' : v}"></i>`;
    }).join('');
    const reg = r == null ? '<span class="muted">–</span>' : `<span class="pill ${REG[r].cls}">${REG[r].t} ${s == null ? k + '/' + n : Math.round(s)}</span>`;
    const fa = e.fund != null ? e.fund * 24 * 365 : null;
    return `<tr data-coin="${esc(e.coin)}"><td>${esc(e.coin)}</td><td>$${esc(fPx(e.px))}</td><td class="${chg >= 0 ? 'up' : 'dn'}">${fPct(chg, 1)}</td>`
      + `<td>${reg}</td><td><span class="dots">${dots}</span></td><td>${fPct(fa, 1)}</td><td>${fUsd(e.oi)}</td></tr>`;
  }).join('');
  $('#scanTbl').innerHTML = head + '<tbody>' + body + '</tbody>';
  const bulls = rows.filter(x => x.r === 1).length, bears = rows.filter(x => x.r === -1).length;
  $('#scanNote').textContent = `${rows.length} Coins · ${bulls} bullish, ${bears} bearish, ${rows.length - bulls - bears} neutral oder ohne Wertung. Letzte geschlossene ${tf === '1d' ? 'Tageskerze' : '4H-Kerze'}; Tippen öffnet das Terminal.`;
}

// ------------------------------------------------------------------ Backtest
function renderBacktest() {
  const d = D, R = regimes(d);
  $('#btName').textContent = `${d.coin} · ${d.tf === '1d' ? '1D' : '4H'}`;
  $('#costIn').value = S.bt.cost;
  $('#fundIn').checked = !!S.bt.fund;
  let [i0, i1] = rangeIdx(d, S.bt.range);
  while (i0 < i1 && R.reg[i0] == null) i0++;
  if (i1 - i0 < 20) {
    BT = null; drawEquity();
    $('#btKpis').innerHTML = '';
    $('#btNote').textContent = 'Für diesen Coin gibt es in diesem Zeitraum noch zu wenig Modellwerte.';
    $('#btTbl').innerHTML = '';
    return;
  }
  const cost = S.bt.cost / 100, mode = S.bt.mode;
  const st = runBacktest(d, i => R.reg[i] ?? 0, i0, i1, mode, cost, S.bt.fund);
  const bh = runBacktest(d, () => 1, i0, i1, 'lf', cost, S.bt.fund);
  BT = { d, i0, i1, st, bh };
  const kp = [
    ['Rendite Konsens', fPct(st.ret, 0), `Buy & Hold ${fPct(bh.ret, 0)}`, st.ret >= bh.ret],
    ['Rendite p. a.', fPct(st.cagr, 1), `Buy & Hold ${fPct(bh.cagr, 1)}`, st.cagr >= bh.cagr],
    ['Max. Drawdown', fPct(st.mdd, 0), `Buy & Hold ${fPct(bh.mdd, 0)}`, st.mdd >= bh.mdd],
    ['Sharpe', nf(st.sharpe, 2, 2), `Buy & Hold ${nf(bh.sharpe, 2, 2)}`, st.sharpe >= bh.sharpe],
    ['Zeit im Markt', nf(st.expo * 100, 0) + ' %', `${st.trades} Trades`, null],
    ['Gewinn-Trades', st.hit == null ? '–' : nf(st.hit * 100, 0) + ' %', 'Anteil profitabler Trades', null],
  ];
  $('#btKpis').innerHTML = kp.map(([a, b, c, good]) => `<div class="kpi"><small>${a}</small><b class="${good == null ? '' : good ? 'up' : 'dn'}">${esc(b)}</b><em>${esc(c)}</em></div>`).join('');
  drawEquity();
  let ff = d.f.findIndex(v => v != null);
  const fundTxt = !S.bt.fund ? 'Funding nicht eingerechnet.'
    : ff < 0 ? 'Funding mit dem Durchschnittswert geschätzt.'
    : `Funding: echte Hyperliquid-Raten ab ${fBar(d, ff, true)}, davor Durchschnitt des Coins.`;
  $('#btNote').textContent = `Zeitraum ${fBar(d, i0, true)} bis ${fBar(d, i1, true)}. Signal zum Kerzenschluss, Position ab der nächsten Kerze, ${mode === 'lf' ? 'Long oder Cash' : 'Long oder Short'}. Kosten ${nf(S.bt.cost, 3, 3)} % je Seite (Taker 0,045 % + Slippage). ${fundTxt}`;
  const H = d.tf === '1d' ? 7 : 6;
  const row = (name, res, ss, cls = '') => `<tr><td class="${cls}">${esc(name)}</td><td class="${res.ret >= 0 ? 'up' : 'dn'}">${fPct(res.ret, 0)}</td><td>${nf(res.sharpe, 2, 2)}</td><td>${fPct(res.mdd, 0)}</td>`
    + `<td>${ss && ss.hb != null ? nf(ss.hb * 100, 0) + ' %' : '–'}</td><td>${ss && ss.he != null ? nf(ss.he * 100, 0) + ' %' : '–'}</td>`
    + `<td class="${!ss || ss.edge == null ? '' : ss.edge > 0 ? 'up' : 'dn'}">${ss && ss.edge != null ? fPct(ss.edge, 2).replace(' %', ' %-Pkt.') : '–'}</td></tr>`;
  const consStats = (() => {
    let nb = 0, ne = 0, sb = 0, se = 0, hb = 0, he = 0;
    for (let i = i0; i <= i1 - H; i++) {
      const r = R.reg[i];
      if (r == null || r === 0) continue;
      const f = d.c[i + H] / d.c[i] - 1;
      if (r === 1) { nb++; sb += f; if (f > 0) hb++; } else { ne++; se += f; if (f < 0) he++; }
    }
    return { hb: nb ? hb / nb : null, he: ne ? he / ne : null, edge: nb && ne ? sb / nb - se / ne : null };
  })();
  let rows = row('Konsens', st, consStats, 'k') + row('Buy & Hold', bh, null);
  for (const m of MODELS) {
    const a = d.m[m.k];
    if (!a) { rows += `<tr><td>${esc(m.n)}</td><td colspan="6" class="muted" style="text-align:left">keine Daten</td></tr>`; continue; }
    const res = runBacktest(d, i => a[i] == null ? 0 : (isBull(m, a[i]) ? 1 : -1), i0, i1, mode, cost, S.bt.fund);
    rows += row(m.n, res, sigStats(d, m, i0, i1));
  }
  $('#btTbl').innerHTML = '<thead><tr><th>Signal</th><th>Rendite</th><th>Sharpe</th><th>Max. DD</th><th>Treffer bullish</th><th>Treffer bearish</th><th>Vorsprung</th></tr></thead><tbody>' + rows + '</tbody>';
}
function drawEquity(hover) {
  const cv = $('#eqCv'), { ctx, W, H } = fit(cv);
  if (!BT) return;
  const { d, i0, i1, st, bh } = BT, n = st.curve.length, mob = W < 560;
  const L = mob ? 56 : 62, Rp = 8, T = 10, pH = H - T - 30, pw = W - L - Rp, N = Math.max(1, n - 1);
  let lo = Infinity, hi = -Infinity;
  for (const c of [st.curve, bh.curve]) for (const v of c) { if (v < lo) lo = v; if (v > hi) hi = v; }
  const useLog = hi / lo > 3;
  if (useLog) { lo /= 1.05; hi *= 1.05; } else { const p = (hi - lo) * .08 || .05; lo -= p; hi += p; }
  lo = Math.max(lo, 1e-4);
  const X = j => L + j / N * pw;
  const Y = useLog ? v => T + (Math.log(hi) - Math.log(v)) / (Math.log(hi) - Math.log(lo)) * pH : v => T + (hi - v) / (hi - lo) * pH;
  ctx.font = (mob ? '10.5px' : '11.5px') + ' Inter, system-ui, sans-serif';
  ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
  const ticks = useLog ? logTicks(lo, hi) : niceTicks(lo, hi, 4);
  for (const v of ticks) {
    const y = Y(v);
    if (y < T || y > T + pH) continue;
    ctx.strokeStyle = Math.abs(v - 1) < 1e-9 ? 'rgba(255,255,255,.18)' : 'rgba(255,255,255,.05)';
    ctx.beginPath(); ctx.moveTo(L, Math.round(y) + .5); ctx.lineTo(L + pw, Math.round(y) + .5); ctx.stroke();
    ctx.fillStyle = COL.mut;
    ctx.fillText(useLog ? nf(v, 0, v < 10 ? 1 : 0) + '×' : fPct(v - 1, 0).replace(' %', '%'), L - 6, y);
  }
  const line = (c, col, w) => { ctx.strokeStyle = col; ctx.lineWidth = w; ctx.beginPath(); for (let j = 0; j < n; j++) { const x = X(j), y = Y(Math.max(c[j], lo)); j ? ctx.lineTo(x, y) : ctx.moveTo(x, y); } ctx.stroke(); };
  line(bh.curve, '#6b707c', mob ? 1.3 : 1.5);
  line(st.curve, COL.hi, mob ? 1.8 : 2.1);
  xLabels(ctx, d, i0, i1, i => X(i - i0), H - 8, W);
  ctx.textAlign = 'left'; ctx.fillStyle = COL.hi; ctx.fillText('Konsens', L + 8, T + 10);
  ctx.fillStyle = '#8d929e'; ctx.fillText('Buy & Hold', L + 8 + ctx.measureText('Konsens').width + 14, T + 10);
  if (hover != null) {
    const x = X(hover);
    ctx.strokeStyle = 'rgba(243,239,230,.5)'; ctx.setLineDash([3, 3]); ctx.beginPath(); ctx.moveTo(Math.round(x) + .5, T); ctx.lineTo(Math.round(x) + .5, T + pH); ctx.stroke(); ctx.setLineDash([]);
  }
  LAY.eq = { i0: 0, i1: N, L, pw, N };
}

// ------------------------------------------------------------------ Info, Kopf, Coin-Auswahl
function renderInfo() {
  $('#infoModels').innerHTML = '<h3>Die sieben Modelle</h3><dl class="mdef">' + MODELS.map(m => `<dt>${esc(m.n)}</dt><dd>${esc(m.d)}</dd>`).join('') + '</dl>';
  renderSources();
}
function renderHeader() {
  const e = coinCtx();
  $('#coinName').textContent = S.coin;
  $('#coinPx').textContent = e.px ? '$' + fPx(e.px) : '';
  const chg = e.px && e.prev ? e.px / e.prev - 1 : null, c = $('#coinChg');
  c.textContent = chg == null ? '' : fPct(chg, 2);
  c.className = 'cchg ' + (chg >= 0 ? 'up' : 'dn');
  $('#stamp').textContent = 'Daten ' + F_STAMP.format(SUM.generated) + (LIVE ? ' · Live, Update stündlich' : ' · Momentaufnahme');
  syncSeg('#tfSeg', S.tf); syncSeg('#rangeSeg', S.range); syncSeg('#scanTf', S.scanTf); syncSeg('#scanSort', S.scanSort);
  syncSeg('#btMode', S.bt.mode); syncSeg('#btRange', S.bt.range);
  $('#rangeSeg').style.display = VIEW === 'terminal' ? '' : 'none';
  $('#coinBtn').hidden = VIEW === 'start';
  $('#pTitle').hidden = VIEW !== 'start';
  $('#tfSeg').style.display = VIEW === 'terminal' || VIEW === 'backtest' ? '' : 'none';
}
function syncSeg(id, val) { $$(id + ' button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.v === val))); }
function renderCoinList(q) {
  const ql = q.trim().toLowerCase();
  const list = SUM.coins.filter(e => !ql || e.coin.toLowerCase().includes(ql));
  $('#coinList').innerHTML = list.map(e => {
    const inf = e[S.tf] || e['1d'];
    let pill = '';
    if (inf) { const r = lastReg(inf, e[S.tf] ? S.tf : '1d').r; if (r != null) pill = `<span class="pill ${REG[r].cls}">${REG[r].t}</span>`; }
    return `<button type="button" class="citem" data-coin="${esc(e.coin)}"><b>${esc(e.coin)}</b><span>$${esc(fPx(e.px))}</span>${pill || '<span></span>'}</button>`;
  }).join('') || '<p class="note" style="padding:10px">Kein Coin gefunden.</p>';
}
function openSheet() { $('#coinSheet').hidden = false; $('#coinSearch').value = ''; renderCoinList(''); setTimeout(() => $('#coinSearch').focus(), 40); }
function closeSheet() { $('#coinSheet').hidden = true; $('#coinBtn').focus(); }

// ------------------------------------------------------------------ Startseite
const F_EVT = new Intl.DateTimeFormat('de-DE', { weekday: 'short', day: '2-digit', month: '2-digit' });
const F_EVT_T = new Intl.DateTimeFormat('de-DE', { hour: '2-digit', minute: '2-digit' });
const loadJSON = p => fetch(p, { cache: 'no-cache' }).then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); });
function loadHome() {
  return Promise.all(['data/home.json', 'data/news.json', 'data/briefing.json', 'data/macro.json', 'data/etf.json', 'data/status.json', 'data/whales.json', 'data/social.json'].map(p => loadJSON(p).catch(() => null)))
    .then(([h, n, b, m, e, st, w, so]) => { HOME = h; NEWS = n; MACRO = m; ETF = e; STATUS = st; WHALES = w; SOCIAL = so; if (b && (!BRIEF || !BRIEF.live || b.ts > BRIEF.ts)) BRIEF = b; });
}
function regFor(e, tf) {
  const inf = e && e[tf];
  return inf ? lastReg(inf, tf) : null;
}
function ago(ts) {
  const m = Math.round((Date.now() / 1000 - ts) / 60);
  if (m < 1) return 'gerade eben';
  if (m < 60) return `vor ${m} Min.`;
  const h = Math.round(m / 60);
  return h < 24 ? `vor ${h} Std.` : (h < 48 ? 'gestern' : `vor ${Math.round(h / 24)} Tagen`);
}
function until(ts) {
  const d = new Date(ts * 1000), now = new Date();
  const day = x => Math.floor((x - new Date(x).getTimezoneOffset() * 60000) / 86400000);
  const dd = day(d.getTime()) - day(now.getTime());
  if (ts * 1000 < now.getTime()) return 'läuft gerade';
  return dd === 0 ? 'heute' : dd === 1 ? 'morgen' : `in ${dd} Tagen`;
}
function marketAgg(tf) {
  let b = 0, ne = 0, be = 0, oiS = 0, oiW = 0;
  for (const e of SUM.coins) {
    const x = regFor(e, tf);
    if (!x || x.r == null) continue;
    if (x.r === 1) b++; else if (x.r === -1) be++; else ne++;
    oiS += e.oi || 0; oiW += (e.oi || 0) * x.r;
  }
  return { b, ne, be, n: b + ne + be, s: oiS ? oiW / oiS : 0 };
}
const moodOf = s => s >= 0.33 ? ['Eher bullish', COL.bull] : s <= -0.33 ? ['Eher bearish', COL.bear] : ['Gemischt', COL.neut];

function renderStart() {
  if (!SUM) return;
  const coins = SUM.coins, N = coins.length;
  const d1 = marketAgg('1d'), h4 = marketAgg('4h');
  const [t1, c1] = moodOf(d1.s), [t4] = moodOf(h4.s);
  const v = $('#hVerdict');
  v.textContent = t1; v.style.color = c1;
  const up = coins.filter(e => e.px && e.prev && e.px > e.prev).length;
  $('#hSub').textContent = `Auf Tagesbasis sind ${d1.be} von ${N} Coins bearish und ${d1.b} bullish. Kurzfristig (4H): ${t4.toLowerCase()}. Heute liegen ${up} von ${N} Coins im Plus.`;
  $('#hWhen').textContent = 'Stand ' + F_STAMP.format(SUM.generated);
  const bar = (lab, a) => `<div class="brow"><span>${lab}</span><span class="bbar">`
    + `<i style="width:${a.b / Math.max(1, a.n) * 100}%;background:${COL.bull}"></i><i style="width:${a.ne / Math.max(1, a.n) * 100}%;background:${COL.neut}"></i><i style="width:${a.be / Math.max(1, a.n) * 100}%;background:${COL.bear}"></i>`
    + `</span><em><span class="tb">${a.b}</span> · <span class="tn">${a.ne}</span> · <span class="tr">${a.be}</span></em></div>`;
  $('#hBreadth').innerHTML = bar('Tag (1D)', d1) + bar('Kurz (4H)', h4) + '<div class="brow"><span></span><span class="muted" style="font-size:12px">Anteil der Coins: bullish · neutral · bearish</span><em></em></div>';
  const maxOi = Math.max(...coins.map(e => e.oi || 0), 1);
  $('#mosaic').innerHTML = coins.map(e => {
    const x = regFor(e, '1d'), chg = e.px && e.prev ? e.px / e.prev - 1 : null;
    const st = x && x.s != null ? Math.min(1, Math.abs(x.s - 50) / 35) : x && x.n ? Math.abs(x.k / x.n - 0.5) * 2 : 0;
    const a = (0.24 + 0.5 * st).toFixed(2);
    const bg = !x || x.r == null ? 'rgba(120,124,134,.25)' : x.r === 1 ? `rgba(63,207,142,${a})` : x.r === -1 ? `rgba(239,95,87,${a})` : `rgba(214,166,74,${a})`;
    const w = (Math.sqrt((e.oi || 0) / maxOi) * 10 + 0.4).toFixed(2);
    return `<button type="button" class="tile" role="listitem" data-coin="${esc(e.coin)}" style="--w:${w};background:${bg}" title="${esc(e.coin)}: ${x && x.r != null ? REG[x.r].t : '–'}">`
      + `<b>${esc(e.coin)}</b><span>${fPct(chg, 1)}</span></button>`;
  }).join('');
  const btc = coins.find(e => e.coin === 'BTC') || {}, eth = coins.find(e => e.coin === 'ETH') || {};
  const ch = e => e.px && e.prev ? e.px / e.prev - 1 : null;
  const st = HOME ? HOME.stats : null;
  const k = [
    ['Bitcoin', '$' + fPx(btc.px), `<em class="${ch(btc) >= 0 ? 'up' : 'dn'}">${fPct(ch(btc), 1)} 24h</em>`],
    ['Ethereum', '$' + fPx(eth.px), `<em class="${ch(eth) >= 0 ? 'up' : 'dn'}">${fPct(ch(eth), 1)} 24h</em>`],
    ['Fear & Greed', String(SUM.fng ? SUM.fng.v : '–'), `<em>${st ? esc(st.fng_label) : ''}</em>`],
    ['Ø Funding p. a.', st ? fPct(st.fund_w * 24 * 365, 1) : '–', '<em>gewichtet nach OI</em>'],
    ['Open Interest', st ? fUsd(st.oi) : '–', `<em>Top ${N} auf Hyperliquid</em>`],
    ['Volumen 24h', st ? fUsd(st.vol) : '–', ''],
  ];
  $('#hStats').innerHTML = k.map(([a, b, c]) => `<div class="kpi"><small>${a}</small><b>${esc(b)}</b>${c}</div>`).join('');
  // heißeste Coins
  if (HOME && HOME.hot) {
    const maxH = Math.max(...HOME.hot.map(h => h.heat), 0.5);
    $('#hotList').innerHTML = HOME.hot.map(h => {
      const e = coins.find(c => c.coin === h.coin), x = regFor(e, '1d');
      const pill = x && x.r != null ? `<span class="pill ${REG[x.r].cls}">${REG[x.r].t}</span>` : '';
      return `<button type="button" class="hrow" data-coin="${esc(h.coin)}"><span class="hn">${esc(h.coin)} ${pill}</span>`
        + `<span class="hc ${h.chg >= 0 ? 'up' : 'dn'}">${fPct(h.chg, 1)}</span>`
        + `<span class="hw"><span>Volumen ${nf(h.volRatio, 1, 1)}× Ø</span><span class="hb"><i style="width:${Math.max(6, h.heat / maxH * 100)}%"></i></span></span></button>`;
    }).join('');
  } else $('#hotList').innerHTML = '<p class="note">Keine Daten.</p>';
  renderBrief(BRIEF);
  renderDrivers();
  renderWhales();
  renderXFeed();
  // Termine
  const ev = HOME && HOME.events ? HOME.events : [];
  $('#calList').innerHTML = ev.length ? ev.slice(0, 8).map(e => {
    const ms = e.ts * 1000, col = e.impact === 'High' ? COL.bear : COL.neut;
    const fx = [e.forecast ? 'Prognose ' + e.forecast : '', e.previous ? 'zuvor ' + e.previous : ''].filter(Boolean).join(' · ');
    return `<div class="crow"><span class="cw">${esc(F_EVT.format(ms))}, ${esc(F_EVT_T.format(ms))}<small>${esc(until(e.ts))}</small></span>`
      + `<span class="ct"><i class="imp" style="background:${col}"></i><span class="cc">${esc(e.cc)}</span>${esc(e.title)}</span>`
      + (fx ? `<span class="cx">${esc(fx)}</span>` : '') + '</div>';
  }).join('') : '<p class="note">Keine Termine geladen.</p>';
  // News
  const nl = rows => rows && rows.length ? rows.map(n => /^https:\/\//.test(n.link)
    ? `<a class="nrow" href="${esc(n.link)}" target="_blank" rel="noopener noreferrer"><span class="nm">${esc(n.src)} · ${esc(ago(n.ts))}</span><span class="nt">${esc(n.title)}</span></a>` : '').join('')
    : '<p class="note">Keine Meldungen geladen.</p>';
  $('#newsCrypto').innerHTML = nl(NEWS && NEWS.groups.crypto);
  $('#newsWorld').innerHTML = nl(NEWS && NEWS.groups.world);
  $('#newsWhen').textContent = NEWS ? 'Stand ' + F_STAMP.format(NEWS.ts * 1000) : '';
}

function renderBrief(b) {
  const box = $('#aiBody');
  if (!b) { box.innerHTML = `<p class="muted">${LIVE && !AI_ON ? 'Die KI-Einschätzung startet, sobald in Railway ein Claude-API-Key (ANTHROPIC_API_KEY) hinterlegt ist.' : 'Noch keine Einschätzung vorhanden.'}</p>`; return; }
  const map = { bullish: ['Bullish', 'b'], bearish: ['Bearish', 'r'], neutral: ['Neutral', 'n'], gemischt: ['Gemischt', 'n'] };
  const st = map[String(b.stimmung || '').toLowerCase()] || ['Einschätzung', 'n'];
  let h = `<div class="aititle"><span class="pill ${st[1]}">${st[0]}</span><b>${esc(b.titel || '')}</b></div><p>${esc(b.lage || '')}</p>`;
  if (Array.isArray(b.achtung) && b.achtung.length) h += '<h3>Worauf du achten solltest</h3><ul>' + b.achtung.map(a => `<li>${esc(a)}</li>`).join('') + '</ul>';
  if (Array.isArray(b.termine) && b.termine.length) h += '<h3>Termine und mögliche Wirkung</h3><div class="tl">' + b.termine.map(t => `<b>${esc(t.wann || '')}</b><span><b>${esc(t.was || '')}</b> – ${esc(t.wirkung || '')}</span>`).join('') + '</div>';
  if (b.szenarien) h += `<h3>Szenarien</h3><div class="scen"><div><b class="up">Was den Markt stützen könnte</b>${esc(b.szenarien.hoch || '')}</div><div><b class="dn">Was ihn weiter drücken könnte</b>${esc(b.szenarien.runter || '')}</div></div>`;
  h += `<p class="note">${esc(b.hinweis || 'Kein Trading-Signal und keine Anlageberatung.')}</p>`;
  box.innerHTML = h;
  $('#aiWhen').textContent = b.ts ? 'Stand ' + F_STAMP.format(b.ts * 1000) + (b.von ? ' · ' + b.von : '') : '';
}

// ------------------------------------------------------------------ KI
const AI_RULES = 'Du bist der Marktanalyst im privaten Krypto-Terminal eines Traders, der nur Perpetuals auf Hyperliquid handelt. '
  + 'Arbeite ausschließlich mit den mitgelieferten Daten. Gib niemals Kauf- oder Verkaufsempfehlungen, Einstiege, Kursziele oder Hebel-Tipps. '
  + 'Beschreibe stattdessen Lage, Risiken und mögliche Szenarien im Konjunktiv (könnte, würde) und nenne Termine, um die herum Vorsicht sinnvoll ist. '
  + 'Wenn Daten fehlen, sag das offen. Schreibe auf Deutsch, klar und knapp, ohne Fachjargon-Ketten.';
function aiContext() {
  const L = [];
  L.push(`Zeitpunkt: ${F_STAMP.format(new Date())} (Europe/Berlin). Daten-Stand: ${F_STAMP.format(SUM.generated)}.`);
  const d1 = marketAgg('1d'), h4 = marketAgg('4h');
  L.push(`Marktbreite: 1D ${d1.b} bullish / ${d1.ne} neutral / ${d1.be} bearish; 4H ${h4.b} / ${h4.ne} / ${h4.be} (Top ${SUM.coins.length} Coins nach Open Interest).`);
  if (HOME && HOME.stats) {
    const s = HOME.stats;
    L.push(`Fear & Greed: ${s.fng} (${s.fng_label}). Coins im Plus (24h): ${s.up} von ${s.n}. Open Interest gesamt: ${fUsd(s.oi)}. Volumen 24h: ${fUsd(s.vol)}. OI-gewichtetes Funding: ${fPct(s.fund_w * 24 * 365, 1)} p. a.`);
  }
  L.push('Modelle (0–100, über 50 = bullish; Crash umgekehrt, über 50 = erhöhtes Einbruchsrisiko): Sentiment (Social-Aufmerksamkeit je Coin), Momentum, Crash, HMM, ATR Flux, MS-AR, Funding (kontra). '
    + 'Konsens-Score = Durchschnitt aller Modelle (0–100): 1D bullish über 55, bearish unter 45; 4H bullish ab 65 bis unter 55, bearish ab 35 bis über 45. '
    + 'Im Test 2024–2026 lag die Trefferquote knapp über 50 %; bearishe Signale waren verlässlicher als bullishe.');
  for (const c of ['BTC', 'ETH']) {
    const e = SUM.coins.find(x => x.coin === c);
    if (!e) continue;
    const m = tf => e[tf] ? MODELS.map(mm => `${mm.n} ${e[tf].m[mm.k] ?? '–'}`).join(', ') : '–';
    L.push(`${c}: $${fPx(e.px)}, 24h ${fPct(e.px / e.prev - 1, 1)}. 1D: ${m('1d')}. 4H: ${m('4h')}.` + (e['1d'] && e['1d'].crash_p != null ? ` Crash-Modell 1D: ${nf(e['1d'].crash_p * 100, 0)} % Wahrscheinlichkeit für mindestens ${nf(e['1d'].crash_thr * 100, 0)} % Einbruch in 14 Tagen (normal ${nf(e['1d'].crash_base * 100, 0)} %).` : ''));
  }
  L.push('Alle Coins (Preis, 24h, Konsens 1D und 4H mit Score 0–100, Funding p. a., Open Interest):');
  for (const e of SUM.coins) {
    const a = regFor(e, '1d'), b = regFor(e, '4h');
    const r = x => x && x.r != null ? `${REG[x.r].t} ${x.s != null ? Math.round(x.s) : x.k + '/' + x.n}` : '–';
    L.push(`- ${e.coin}: $${fPx(e.px)}, ${fPct(e.px && e.prev ? e.px / e.prev - 1 : null, 1)}, 1D ${r(a)}, 4H ${r(b)}, Funding ${fPct(e.fund != null ? e.fund * 24 * 365 : null, 1)}, OI ${fUsd(e.oi)}`);
  }
  if (HOME && HOME.hot) L.push('Heißeste Coins heute: ' + HOME.hot.map(h => `${h.coin} (Volumen ${nf(h.volRatio, 1, 1)}× Ø, ${fPct(h.chg, 1)})`).join(', ') + '.');
  if (HOME && HOME.events) L.push('Termine: ' + HOME.events.slice(0, 8).map(e => `${F_EVT.format(e.ts * 1000)} ${F_EVT_T.format(e.ts * 1000)} ${e.cc} ${e.title}${e.forecast ? ' (Prognose ' + e.forecast + ', zuvor ' + e.previous + ')' : ''}`).join('; ') + '.');
  const mc = macroContext();
  if (mc) L.push(mc);
  const fc = flowContext();
  if (fc) L.push(fc);
  if (NEWS) {
    L.push('Krypto-Schlagzeilen: ' + (NEWS.groups.crypto || []).slice(0, 10).map(n => `[${n.src}] ${n.title}`).join(' | '));
    L.push('Welt/Wirtschaft-Schlagzeilen: ' + (NEWS.groups.world || []).slice(0, 8).map(n => `[${n.src}] ${n.title}`).join(' | '));
  }
  return L.join('\n');
}
const BRIEF_SCHEMA = '{"stimmung":"bullish|bearish|neutral|gemischt","titel":"eine Zeile","lage":"2-3 Sätze","achtung":["3-4 Punkte"],'
  + '"termine":[{"wann":"Fr 04.12. · 14:30","was":"Termin","wirkung":"mögliche Wirkung im Konjunktiv"}],"szenarien":{"hoch":"1-2 Sätze","runter":"1-2 Sätze"},'
  + '"hinweis":"Kein Trading-Signal und keine Anlageberatung."}';
const coinTool = {
  name: 'coin_details',
  description: 'Detaildaten eines Coins aus dem Terminal: Modellwerte 1D und 4H, Konsens, Schlusskurse der letzten 14 Tage, Crash-Wahrscheinlichkeit, Funding, Open Interest und Trefferquoten der Modelle, Derivate aller Börsen (OI, Liquidationen, Long/Short, Taker-Käufe), Hyperliquid-Whales und Social-Daten.',
  inputSchema: { type: 'object', properties: { coin: { type: 'string', description: 'Coin-Kürzel wie BTC, SOL, HYPE oder kPEPE' } }, required: ['coin'] },
  execute: async ({ coin }) => {
    const e = SUM.coins.find(x => x.coin.toLowerCase() === String(coin || '').toLowerCase());
    if (!e) throw new Error('Coin nicht im Terminal: ' + coin);
    const d = await getData(e.coin, '1d');
    const i = d.n - 1;
    const hit = {};
    for (const m of MODELS) { const s = sigStats(d, m, 0, i); if (s) hit[m.n] = { trefferBullish: s.hb, trefferBearish: s.he, vorsprung7T: s.edge }; }
    return {
      coin: e.coin, preis: e.px, chg24h: e.px / e.prev - 1, fundingProJahr: e.fund * 24 * 365, openInterestUsd: e.oi, maxHebel: e.lev,
      konsens1D: regFor(e, '1d'), konsens4H: regFor(e, '4h'), modelle1D: e['1d'] && e['1d'].m, modelle4H: e['4h'] && e['4h'].m,
      crash1D: e['1d'] ? { p: e['1d'].crash_p, normal: e['1d'].crash_base, schwelle: e['1d'].crash_thr } : null,
      schlusskurse14T: d.c.slice(-14), trefferquoten: hit,
      derivateAlleBoersen: { tag: e['1d'] && e['1d'].dv, vierStunden: e['4h'] && e['4h'].dv },
      whales: WHALES && WHALES.coins && WHALES.coins[e.coin] ? (({ top, liqs, ...r }) => ({ ...r, groessteTop3: top.slice(0, 3) }))(WHALES.coins[e.coin]) : null,
      social: SOCIAL && SOCIAL.coins ? SOCIAL.coins[e.coin] || null : null,
    };
  },
};
async function aiCall(prompt, opts) {
  if (SAMPLE) return SAMPLE(prompt, opts);
  if (LIVE) {
    const r = await fetch('api/ask', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ prompt }) });
    const j = await r.json();
    if (!r.ok) throw Object.assign(new Error(j.error || 'Fehler'), { code: j.code });
    if (opts && opts.onText) opts.onText({ text: j.text });
    return { text: j.text };
  }
  throw Object.assign(new Error('keine KI'), { code: 'not_granted' });
}
function aiError(e, out) {
  if (e && e.code === 'not_granted') { $('#askForm').hidden = true; $('#aiRefresh').hidden = true; out.textContent = 'Die KI-Abfrage ist hier nicht freigegeben.'; }
  else if (e && e.code === 'rate_limited') out.textContent = 'Gerade zu viele Anfragen. Bitte gleich noch einmal versuchen.';
  else out.textContent = 'Die KI ist gerade nicht erreichbar.';
}
async function askAI(q) {
  const out = $('#askOut');
  out.hidden = false; out.textContent = 'Denkt nach …';
  const prompt = `${AI_RULES}\n\nMARKTDATEN:\n${aiContext()}\n\nFRAGE: ${q}\n\nAntworte in höchstens 8 Sätzen als Fließtext ohne Markdown. Nutze bei Fragen zu einem einzelnen Coin das Werkzeug coin_details.`;
  try {
    const r = await aiCall(prompt, { onText: ({ text }) => { out.textContent = text; }, cache: false, tools: SAMPLE ? [coinTool] : undefined });
    out.textContent = r.text;
  } catch (e) { aiError(e, out); }
}
async function refreshBrief() {
  const btn = $('#aiRefresh');
  btn.disabled = true; btn.textContent = 'Analysiert …';
  const prompt = `${AI_RULES}\n\nMARKTDATEN:\n${aiContext()}\n\nErstelle die Tageseinschätzung. Antworte nur mit JSON in genau diesem Format: ${BRIEF_SCHEMA}`;
  try {
    let v;
    if (SAMPLE && SAMPLE.json) v = await SAMPLE.json(prompt, { cache: false });
    else { const r = await aiCall(prompt, {}); v = JSON.parse(String(r.text).replace(/^[^{]*/, '').replace(/[^}]*$/, '')); }
    if (v && v.titel) { BRIEF = { ...v, ts: Math.floor(Date.now() / 1000), von: 'Claude, gerade neu', live: true }; renderBrief(BRIEF); }
  } catch (e) { aiError(e, $('#askOut')); $('#askOut').hidden = false; }
  finally { btn.disabled = false; btn.textContent = 'Neu analysieren'; }
}
function enableAI() { $('#askForm').hidden = false; $('#aiRefresh').hidden = false; }
if (window.claude && typeof window.claude.use === 'function') {
  window.claude.use('sample').then(s => { if (s) { SAMPLE = s; enableAI(); } }).catch(() => {});
}
$('#askForm').addEventListener('submit', e => {
  e.preventDefault();
  const q = $('#askIn').value.trim();
  if (q) askAI(q);
});
$('#aiRefresh').addEventListener('click', refreshBrief);
const openCoin = coin => { S.coin = coin; save(); location.hash = 'terminal'; };
$('#mosaic').addEventListener('click', e => { const t = e.target.closest('.tile'); if (t) openCoin(t.dataset.coin); });
$('#hotList').addEventListener('click', e => { const t = e.target.closest('.hrow'); if (t) openCoin(t.dataset.coin); });
$('#whPos').addEventListener('click', e => { const t = e.target.closest('.wrow'); if (t) openCoin(t.dataset.coin); });

// ------------------------------------------------------------------ X-Feed, Whales, Derivate aller Börsen
const fCount = v => v == null || !isFinite(v) ? '–' : v >= 1e6 ? nf(v / 1e6, 1, 1) + ' Mio.' : v >= 1e4 ? nf(v / 1e3, 0) + ' Tsd.' : nf(v, 0);
const fSigned = v => (v >= 0 ? '+' : '−') + fUsd(Math.abs(v));
function renderXFeed() {
  const P = SOCIAL && SOCIAL.posts ? SOCIAL.posts.filter(p => /^https:\/\//.test(p.link)).slice(0, 12) : [];
  $('#xWhen').textContent = SOCIAL ? 'meistgelesen · ' + F_STAMP.format(SOCIAL.ts * 1000) : '';
  $('#xFeed').innerHTML = P.length ? P.map(p => `<a class="xrow" href="${esc(p.link)}" target="_blank" rel="noopener noreferrer">`
    + `<span class="xm"><b>${esc(p.author)}</b>${p.news ? '<span class="tag">News</span>' : ''}<span>${esc(ago(p.ts))} · ${esc(fCount(p.inter))} Interaktionen</span></span>`
    + `<span class="xt">${esc(p.text)}</span></a>`).join('') : '<p class="note">Keine Posts geladen (LunarCrush).</p>';
}
function renderWhales() {
  const W = WHALES;
  if (!W || !W.coins) { $('#whPos').innerHTML = '<p class="note">Keine Whale-Daten geladen (CoinGlass).</p>'; $('#whAlerts').innerHTML = ''; $('#whWhen').textContent = ''; return; }
  $('#whWhen').textContent = `${nf(W.n_positions, 0)} Positionen · ${F_STAMP.format(W.ts * 1000)}`;
  const rows = Object.entries(W.coins).map(([c, x]) => ({ c, ...x, tot: x.long + x.short })).sort((a, b) => b.tot - a.tot).slice(0, 8);
  $('#whPos').innerHTML = rows.map(x => {
    const lp = x.tot ? x.long / x.tot : 0.5;
    return `<button type="button" class="wrow" data-coin="${esc(x.c)}"><b>${esc(x.c)}</b>`
      + `<span class="wbar" role="img" aria-label="Long ${nf(lp * 100, 0)} Prozent"><i style="width:${lp * 100}%;background:${COL.bull}"></i><i style="width:${(1 - lp) * 100}%;background:${COL.bear}"></i></span>`
      + `<em>${esc(fUsd(x.tot))}</em><span class="wsub"><span>Long ${nf(lp * 100, 0)} % · ${x.n_long}/${x.n_short} Konten</span>`
      + `<span>Ø ${x.avg_lev == null ? '–' : nf(x.avg_lev, 1, 1) + '×'} · uPnL ${esc(fSigned(x.pnl))}</span></span></button>`;
  }).join('') + '<p class="note">Grün Long, Rot Short, nach Positionsgröße gewichtet; Konten long/short, Ø Hebel, unrealisierter Gewinn. Quelle: CoinGlass.</p>';
  const al = (W.alerts || []).slice(0, 9);
  $('#whAlerts').innerHTML = al.length ? al.map(a => `<div class="arow"><span class="at">${esc(ago(a.ts).replace('vor ', ''))}</span>`
    + `<span class="aa"><b>${esc(a.coin)}</b> ${a.action === 'open' ? 'eröffnet' : 'schließt'} ${a.side === 'long' ? 'Long' : 'Short'}${a.entry ? ' zu ' + esc(fPx(a.entry)) : ''}</span>`
    + `<span class="av ${a.side === 'long' ? 'up' : 'dn'}">${esc(fUsd(a.value))}</span></div>`).join('') : '<p class="note">Keine aktuellen Trades.</p>';
}
function renderDeriv() {
  const e = coinCtx(), d = D, inf = (d && d.info) || {}, dv = inf.dv || null;
  const dv4 = (e['4h'] && e['4h'].dv) || null, dv1 = (e['1d'] && e['1d'].dv) || null;
  const W = WHALES && WHALES.coins ? WHALES.coins[S.coin] : null;
  const so = SOCIAL && SOCIAL.coins ? SOCIAL.coins[S.coin] : null;
  const k = [];
  if (dv) {
    k.push(['OI alle Börsen', fUsd(dv.oi), `<em class="${(dv.oi_chg || 0) >= 0 ? 'up' : 'dn'}">${fPct(dv.oi_chg, 1)} ${d.tf === '1d' ? 'zum Vortag' : 'in 4 Std.'}</em>`]);
    if (e.oi && dv.oi) k.push(['Anteil Hyperliquid', nf(Math.min(1, e.oi / dv.oi) * 100, 0) + ' %', '<em>am Open Interest</em>']);
  }
  const lq = dv4 && dv4.liq24_l != null ? [dv4.liq24_l, dv4.liq24_s] : dv1 ? [dv1.liq_l || 0, dv1.liq_s || 0] : null;
  if (lq) k.push(['Liquidationen 24h', fUsd(lq[0] + lq[1]), `<em>Longs ${fUsd(lq[0])} · Shorts ${fUsd(lq[1])}</em>`]);
  const lsr = (dv1 && dv1.lsr) || (dv && dv.lsr);
  if (lsr) k.push(['Long/Short-Konten', nf(lsr, 2, 2), `<em>Binance, ${lsr >= 1 ? 'mehr Konten long' : 'mehr Konten short'}</em>`]);
  const tb = (dv4 && dv4.taker_buy) || (dv1 && dv1.taker_buy);
  if (tb) k.push(['Taker-Käufe 24h', nf(tb * 100, 1, 1) + ' %', `<em class="${tb >= 0.5 ? 'up' : 'dn'}">${tb >= 0.5 ? 'Käufer' : 'Verkäufer'} aggressiver</em>`]);
  if (W) {
    const tot = W.long + W.short, lp = tot ? W.long / tot : null;
    k.push(['Whales', lp == null ? '–' : nf(lp * 100, 0) + ' % long', `<em>${fUsd(W.long)} long · ${fUsd(W.short)} short</em>`]);
    k.push(['Whale-Hebel Ø', W.avg_lev == null ? '–' : nf(W.avg_lev, 1, 1) + '×', `<em>uPnL ${fSigned(W.pnl)}</em>`]);
  }
  if (so) {
    if (so.galaxy_score != null) k.push(['Galaxy Score', nf(so.galaxy_score, 0), `<em>Social und Markt, 0–100${so.galaxy_score_previous != null ? ', zuvor ' + nf(so.galaxy_score_previous, 0) : ''}</em>`]);
    if (so.sentiment != null) k.push(['Social-Stimmung', nf(so.sentiment, 0) + ' % positiv', `<em>${fCount(so.social_volume_24h)} Posts in 24h</em>`]);
  }
  $('#kpis2').innerHTML = k.length ? k.map(([a, b, c]) => `<div class="kpi"><small>${a}</small><b>${esc(b)}</b>${c}</div>`).join('') : '<p class="note">Für diesen Coin liegen noch keine Börsen-Daten vor.</p>';
  $('#dvWhen').textContent = 'Coinalyze, CoinGlass, LunarCrush';
  // Liquidationspreise der Whales rund um den Kurs
  const px = e.px, L = W && W.liqs ? W.liqs : [];
  const bands = [0.02, 0.05, 0.1, 0.2];
  const zone = side => bands.map((b, i) => {
    const lo = i ? bands[i - 1] : 0;
    const v = L.filter(([liq, , sd]) => sd === side && liq > 0 && (side === 'short' ? liq / px - 1 : 1 - liq / px) > lo && (side === 'short' ? liq / px - 1 : 1 - liq / px) <= b).reduce((a, x) => a + x[1], 0);
    return [`${side === 'short' ? '+' : '−'}${nf(lo * 100, 0)}–${nf(b * 100, 0)} %`, v];
  });
  if (px && L.length) {
    const zs = zone('short'), zl = zone('long'), mx = Math.max(1, ...zs.map(z => z[1]), ...zl.map(z => z[1]));
    const box = (title, z, col) => `<div class="lz"><small>${title}</small>` + z.map(([lab, v]) => `<div class="lzr" style="color:${col}"><span style="color:#c9ccd4">${lab}</span>`
      + `<span class="obar"><i style="width:${v / mx * 100}%"></i></span><span style="color:#c9ccd4">${v ? fUsd(v) : '–'}</span></div>`).join('') + '</div>';
    $('#whLiq').innerHTML = box('Whale-Shorts, die oberhalb liquidiert würden', zs, COL.bear) + box('Whale-Longs, die unterhalb liquidiert würden', zl, COL.bull);
  } else $('#whLiq').innerHTML = '';
}
function flowContext() {
  const L = [];
  const dvs = SUM ? SUM.coins.map(e => [e.coin, e['1d'] && e['1d'].dv, e['4h'] && e['4h'].dv]).filter(x => x[1]) : [];
  if (dvs.length) L.push('Derivate alle Börsen (Coinalyze/CoinGlass; OI, Veränderung zum Vortag, Liquidationen 24h Longs/Shorts, Taker-Kaufanteil 24h): '
    + dvs.slice(0, 15).map(([c, a, b]) => `${c} OI ${fUsd(a.oi)} (${fPct(a.oi_chg, 1)}), Liq ${fUsd(b ? b.liq24_l : a.liq_l)}/${fUsd(b ? b.liq24_s : a.liq_s)}${b && b.taker_buy ? ', Taker ' + nf(b.taker_buy * 100, 1, 1) + ' %' : ''}`).join('; ') + '.');
  if (WHALES && WHALES.coins) L.push('Hyperliquid-Whales (CoinGlass; Long/Short in Mio. $, Ø Hebel): ' + Object.entries(WHALES.coins).sort((a, b) => (b[1].long + b[1].short) - (a[1].long + a[1].short)).slice(0, 8)
    .map(([c, x]) => `${c} ${Math.round(x.long / 1e6)}/${Math.round(x.short / 1e6)}, ${x.avg_lev}×`).join('; ') + '.');
  if (WHALES && WHALES.alerts) L.push('Letzte Whale-Trades: ' + WHALES.alerts.slice(0, 6).map(a => `${a.coin} ${a.action === 'open' ? 'eröffnet' : 'schließt'} ${a.side} ${nf(a.value / 1e6, 1, 1)} Mio. $`).join('; ') + '.');
  if (SOCIAL && SOCIAL.coins) L.push('Social (LunarCrush; Galaxy Score / positive Stimmung %): ' + ['BTC', 'ETH', 'SOL', 'HYPE', 'XRP'].filter(c => SOCIAL.coins[c]).map(c => `${c} ${SOCIAL.coins[c].galaxy_score}/${SOCIAL.coins[c].sentiment}`).join('; ') + '.');
  if (SOCIAL && SOCIAL.posts) L.push('Meistgelesene X-Posts: ' + SOCIAL.posts.slice(0, 8).map(p => `[${p.author}] ${p.text.slice(0, 160)}`).join(' | '));
  return L.join('\n');
}

// ------------------------------------------------------------------ Treiber (Makro, Geopolitik, Flüsse)
const MON_DE = { January: 'Januar', February: 'Februar', March: 'März', April: 'April', May: 'Mai', June: 'Juni', July: 'Juli', August: 'August', September: 'September', October: 'Oktober', November: 'November', December: 'Dezember' };
const MON_S = { January: 'Jan.', February: 'Feb.', March: 'März', April: 'Apr.', May: 'Mai', June: 'Juni', July: 'Juli', August: 'Aug.', September: 'Sep.', October: 'Okt.', November: 'Nov.', December: 'Dez.' };
const PM_TITLES = [
  [/^Fed Decision in (\w+)\?/i, m => `Fed-Entscheid im ${MON_DE[m[1]] || m[1]}`],
  [/^(\w+) Inflation US - Annual/i, m => `US-Inflation ${MON_DE[m[1]] || m[1]} (Jahresrate)`],
  [/Israel x Iran ceasefire continues through/i, () => 'Waffenruhe Israel–Iran hält bis …'],
  [/US announces end of Iranian blockade by/i, () => 'USA verkünden Ende der Iran-Blockade bis …'],
  [/Will the U\.S\. invade Iran before (\d{4})\?/i, m => `US-Bodeninvasion im Iran vor ${m[1]}?`],
  [/Putin out as President of Russia by/i, () => 'Putin nicht mehr Präsident bis …'],
  [/US-Canada diplomatic agreement to lower tariffs by/i, () => 'Abkommen USA–Kanada über niedrigere Zölle bis …'],
  [/U\.S\. tariff rate on China on (\w+) (\d+), (\d{4})\?/i, m => `US-Zoll auf China am ${m[2]}. ${MON_S[m[1]] || m[1]} ${m[3]}`],
  [/What price will Bitcoin hit in (\d{4})\?/i, m => `Bitcoin-Preis, der ${m[1]} erreicht wird`],
  [/What price will Bitcoin hit in (\w+)\?/i, m => `Bitcoin-Preis, der im ${MON_DE[m[1]] || m[1]} erreicht wird`],
];
function deTitle(t) {
  for (const [rx, f] of PM_TITLES) { const m = String(t).match(rx); if (m) return f(m); }
  return t;
}
function deLabel(l) {
  let s = String(l);
  const bps = s.match(/^(\d+)(\+?) bps (increase|decrease)$/i);
  if (bps) return `${bps[2] ? '≥ ' : ''}${bps[3].toLowerCase() === 'increase' ? '+' : '−'}${nf(Number(bps[1]) / 100, 2, 2)} %-Pkt.`;
  if (/^no change$/i.test(s)) return 'unverändert';
  const dt = s.match(/^(\w+) (\d{1,2})(?:, (\d{4}))?$/);
  if (dt && MON_S[dt[1]]) return `${dt[2]}. ${MON_S[dt[1]]}${dt[3] ? ' ' + dt[3] : ''}`;
  const pct = s.match(/^([<>]?)(\d+(?:\.\d+)?)%$/);
  if (pct) return `${pct[1]}${nf(Number(pct[2]), 1, 1)} %`;
  return s.replace(/(\d),(\d{3})/g, '$1.$2').replace(/–/g, '–');
}
function spark(arr, col) {
  const a = (arr || []).filter(v => v != null && isFinite(v));
  if (a.length < 2) return '';
  const w = 64, h = 20, lo = Math.min(...a), hi = Math.max(...a), r = hi - lo || 1;
  const pts = a.map((v, i) => `${(i / (a.length - 1) * w).toFixed(1)},${(h - 2 - (v - lo) / r * (h - 4)).toFixed(1)}`).join(' ');
  return `<svg viewBox="0 0 ${w} ${h}" aria-hidden="true"><polyline points="${pts}" fill="none" stroke="${col || '#8f9bb3'}" stroke-width="1.5" stroke-linejoin="round" stroke-linecap="round"/></svg>`;
}
// Wirkung auf Krypto: +1 = steigend ist Rückenwind, −1 = steigend ist Gegenwind
const MACRO_ROWS = [
  ['dxy', 'US-Dollar (breit)', -1, 0.5, v => nf(v, 1, 1), c => (c > 0 ? '+' : '−') + nf(Math.abs(c), 1, 1)],
  ['us10y', 'US-Rendite 10 J.', -1, 0.05, v => nf(v, 2, 2) + ' %', c => (c > 0 ? '+' : '−') + nf(Math.abs(c), 2, 2) + ' Pkt.'],
  ['us2y', 'US-Rendite 2 J.', -1, 0.05, v => nf(v, 2, 2) + ' %', c => (c > 0 ? '+' : '−') + nf(Math.abs(c), 2, 2) + ' Pkt.'],
  ['vix', 'VIX (Aktien-Angst)', -1, 1, v => nf(v, 1, 1), c => (c > 0 ? '+' : '−') + nf(Math.abs(c), 1, 1)],
  ['brent', 'Brent-Öl', -1, 2, v => nf(v, 1, 1) + ' $', c => (c > 0 ? '+' : '−') + nf(Math.abs(c), 1, 1) + ' $'],
  ['hy', 'Kreditrisiko (HY-Spread)', -1, 0.1, v => nf(v, 2, 2) + ' %', c => (c > 0 ? '+' : '−') + nf(Math.abs(c), 2, 2) + ' Pkt.'],
  ['be10', 'Inflationserwartung 10 J.', -1, 0.05, v => nf(v, 2, 2) + ' %', c => (c > 0 ? '+' : '−') + nf(Math.abs(c), 2, 2) + ' Pkt.'],
  ['spx', 'S&P 500', 1, null, v => nf(v, 0), null],
];
function effDot(dir, chg, eps) {
  if (chg == null || !isFinite(chg) || (eps != null && Math.abs(chg) < eps)) return '#6b707c';
  return dir * chg > 0 ? COL.bull : COL.bear;
}
function renderDrivers() {
  const m = MACRO;
  if (!m) { $('#drvMacro').innerHTML = '<p class="note">Keine Makrodaten geladen.</p>'; return; }
  $('#drvWhen').textContent = 'Stand ' + F_STAMP.format(m.ts * 1000);
  const rows = [];
  const fr = m.fred || {};
  for (const [k, name, dir, eps, fv, fc] of MACRO_ROWS) {
    const x = fr[k];
    if (!x) continue;
    let chg = x.chg30, ctext;
    if (k === 'spx') { chg = x.chg30_pct; ctext = fPct(chg, 1); }
    else ctext = chg == null ? '' : fc(chg);
    rows.push([name, fv(x.v), ctext, effDot(dir, k === 'spx' ? chg : chg, k === 'spx' ? 0.01 : eps)]);
  }
  if (fr.netliq) rows.push(['Fed-Liquidität (netto)', nf(fr.netliq.v, 0) + ' Mrd. $', '', '#6b707c']);
  if (m.stablecoins) rows.push(['Stablecoins im Umlauf', nf(m.stablecoins.mcap / 1e9, 0) + ' Mrd. $', fPct(m.stablecoins.chg30, 1), effDot(1, m.stablecoins.chg30, 0.005)]);
  if (m.deribit && m.deribit.BTC) { const d = m.deribit.BTC; rows.push(['BTC-Optionsvola (DVOL)', nf(d.dvol, 0), d.dvol_30d ? (d.dvol >= d.dvol_30d ? '+' : '−') + nf(Math.abs(d.dvol - d.dvol_30d), 0) : '', effDot(-1, d.dvol_30d ? d.dvol - d.dvol_30d : null, 2)]); }
  $('#drvMacro').innerHTML = rows.map(([n, v, c, col]) => `<div class="mrow2"><span class="k"><i style="background:${col}"></i>${esc(n)}</span><span class="v">${esc(v)}</span><span class="c">${esc(c)}</span></div>`).join('')
    + '<p class="note">Punkt grün = Rückenwind für Krypto, rot = Gegenwind (Veränderung über 30 Tage).</p>';
  // Geopolitik
  let g = '';
  if (m.gpr) {
    const p = m.gpr.pct3y;
    g += `<div class="geo-top">Geopolitischer Risiko-Index (7 Tage)<b>${nf(m.gpr.ma7, 0)}</b>höher als an ${nf(p * 100, 0)} % der Tage der letzten 3 Jahre`
      + (m.gpr.ma7_30d ? ` · vor 30 Tagen ${nf(m.gpr.ma7_30d, 0)}` : '') + '</div>';
  }
  if (m.portwatch) {
    g += m.portwatch.map(c => {
      const v = c.vs1y, col = v == null ? COL.mut : v <= -0.2 ? COL.bear : v >= 0.1 ? COL.bull : '#c9ccd4';
      return `<div class="chk"><span class="n">${esc(c.name)}<br><small>${nf(c.ma7, 0)} Schiffe/Tag · ${nf(c.tanker7, 0)} Tanker</small></span>${spark(c.series, col)}`
        + `<span class="p" style="color:${col}">${fPct(v, 0)}</span></div>`;
    }).join('') + '<p class="note">Durchfahrten (7-Tage-Schnitt) gegenüber dem Schnitt der letzten 12 Monate. Quelle: IMF PortWatch.</p>';
  }
  $('#drvGeo').innerHTML = g || '<p class="note">Keine Daten.</p>';
  // Wahrscheinlichkeiten
  const ev = (m.polymarket || []).filter(e => !/prime minister|election|leader/i.test(e.title)).slice(0, 8);
  $('#drvOdds').innerHTML = ev.length ? ev.map(e => {
    const href = /^https:\/\//.test(e.url) ? e.url : '#';
    return `<div class="odd"><a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${esc(deTitle(e.title))}</a>`
      + e.outcomes.slice(0, 3).map(o => `<div class="orow"><span>${esc(deLabel(o.label))}</span><span class="obar"><i style="width:${Math.max(2, o.p * 100)}%"></i></span><b>${nf(o.p * 100, 0)} %</b></div>`).join('') + '</div>';
  }).join('') : '<p class="note">Keine Daten.</p>';
  // Fußzeile: Flüsse und Positionierung
  const foot = [];
  if (ETF) for (const sym of ['BTC', 'ETH']) {
    const x = ETF[sym];
    if (x) foot.push([`${sym}-ETFs (USA)`, (x.last >= 0 ? '+' : '−') + nf(Math.abs(x.last) / 1e6, 0) + ' Mio. $', `5 Tage ${x.sum5 >= 0 ? '+' : '−'}${nf(Math.abs(x.sum5) / 1e6, 0)} Mio. $`, x.last >= 0]);
  }
  const dvs = SUM ? SUM.coins.map(e => e['1d'] && e['1d'].dv).filter(Boolean) : [];
  if (dvs.length) {
    const oi = dvs.reduce((a, d) => a + (d.oi || 0), 0);
    const prev = dvs.reduce((a, d) => a + (d.oi && d.oi_chg != null ? d.oi / (1 + d.oi_chg) : (d.oi || 0)), 0);
    const ll = dvs.reduce((a, d) => a + (d.liq_l || 0), 0), ls = dvs.reduce((a, d) => a + (d.liq_s || 0), 0);
    foot.push(['Open Interest alle Börsen', fUsd(oi), `zum Vortag ${fPct(prev ? oi / prev - 1 : null, 1)}`, null]);
    foot.push(['Liquidationen (letzter Tag)', fUsd(ll + ls), `Longs ${fUsd(ll)} · Shorts ${fUsd(ls)}`, ll < ls]);
  }
  if (m.okx && m.okx.BTC) foot.push(['BTC Long/Short-Konten (OKX)', nf(m.okx.BTC.ls_ratio, 2, 2), `Ø 30 Tage ${nf(m.okx.BTC.ls_30d_avg, 2, 2)}`, null]);
  if (m.deribit && m.deribit.BTC) foot.push(['BTC-Optionen Put/Call (OI)', nf(m.deribit.BTC.pc_oi, 2, 2), 'über 1 = mehr Absicherung', null]);
  $('#drvFoot').innerHTML = foot.map(([a, b, c, good]) => `<div class="kpi"><small>${esc(a)}</small><b class="${good == null ? '' : good ? 'up' : 'dn'}">${esc(b)}</b><em>${esc(c)}</em></div>`).join('');
}
const SRC_NAMES = { polymarket: 'Polymarket', deribit: 'Deribit', stablecoins: 'DefiLlama', okx: 'OKX', fred: 'FRED', gpr: 'GPR-Index', portwatch: 'IMF PortWatch', coinalyze: 'Coinalyze', sosovalue: 'SoSoValue', coinglass: 'CoinGlass', lunarcrush: 'LunarCrush', cryptopanic: 'CryptoPanic', news: 'News (RSS)', hyperliquid: 'Hyperliquid' };
function renderSources() {
  const el = $('#srcTbl');
  if (!el) return;
  if (!STATUS) { el.innerHTML = '<tbody><tr><td class="muted">Kein Status verfügbar.</td></tr></tbody>'; return; }
  el.innerHTML = '<thead><tr><th>Quelle</th><th>Status</th><th>Zuletzt ok</th><th>Hinweis</th></tr></thead><tbody>'
    + Object.entries(STATUS).map(([k, v]) => `<tr><td>${esc(SRC_NAMES[k] || k)}</td><td class="${v.ok ? 'up' : 'dn'}">${v.ok ? 'läuft' : 'Fehler'}</td>`
      + `<td>${v.last_ok ? esc(F_STAMP.format(v.last_ok * 1000)) : '–'}</td><td class="muted" style="text-align:left;white-space:normal">${esc(v.detail || '')}</td></tr>`).join('') + '</tbody>';
}
function macroContext() {
  const m = MACRO, L = [];
  if (!m) return '';
  const fr = m.fred || {};
  const fx = k => fr[k] ? `${fr[k].name} ${fr[k].v} (30 T: ${fr[k].chg30 != null ? (fr[k].chg30 > 0 ? '+' : '') + Math.round(fr[k].chg30 * 100) / 100 : '–'})` : null;
  L.push('Makro (FRED): ' + ['dxy', 'us10y', 'us2y', 'vix', 'brent', 'hy', 'be10', 'spx'].map(fx).filter(Boolean).join('; ') + (fr.netliq ? `; Fed-Netto-Liquidität ${fr.netliq.v} Mrd. $` : '') + '.');
  if (m.stablecoins) L.push(`Stablecoins: ${Math.round(m.stablecoins.mcap / 1e9)} Mrd. $, 7 T ${fPct(m.stablecoins.chg7, 1)}, 30 T ${fPct(m.stablecoins.chg30, 1)}.`);
  if (m.deribit) L.push('Optionen (Deribit): ' + Object.entries(m.deribit).map(([c, d]) => `${c} DVOL ${d.dvol} (vor 30 T ${d.dvol_30d}), Put/Call-OI ${d.pc_oi}`).join('; ') + '.');
  if (m.okx) L.push('OKX Long/Short-Konten: ' + Object.entries(m.okx).map(([c, d]) => `${c} ${d.ls_ratio} (Ø 30 T ${Math.round(d.ls_30d_avg * 100) / 100}), Taker-Kaufanteil ${Math.round(d.taker_buy_share * 1000) / 10} %`).join('; ') + '.');
  if (m.gpr) L.push(`Geopolitischer Risiko-Index (7 T): ${Math.round(m.gpr.ma7)}, höher als ${Math.round(m.gpr.pct3y * 100)} % der letzten 3 Jahre (vor 30 T ${Math.round(m.gpr.ma7_30d)}).`);
  if (m.portwatch) L.push('Meerengen (Schiffe/Tag, 7-T-Schnitt vs. 12-Monats-Schnitt): ' + m.portwatch.map(c => `${c.name} ${c.ma7} (${fPct(c.vs1y, 0)})`).join('; ') + '.');
  if (m.polymarket) L.push('Polymarket: ' + m.polymarket.filter(e => !/prime minister|election|leader/i.test(e.title)).map(e => `${deTitle(e.title)}: ` + e.outcomes.slice(0, 3).map(o => `${deLabel(o.label)} ${Math.round(o.p * 100)} %`).join(', ')).join(' | '));
  if (ETF) L.push('Spot-ETF-Flüsse USA: ' + ['BTC', 'ETH', 'SOL'].filter(s => ETF[s]).map(s => `${s} letzter Tag ${Math.round(ETF[s].last / 1e6)} Mio. $, 5 T ${Math.round(ETF[s].sum5 / 1e6)} Mio. $`).join('; ') + '.');
  return L.join('\n');
}

// ------------------------------------------------------------------ Steuerung
async function render() {
  if (!SUM) return;
  renderHeader();
  if (VIEW === 'start') { renderStart(); return; }
  if (VIEW === 'scanner') { renderScanner(); return; }
  if (VIEW === 'info') { renderInfo(); return; }
  const my = ++tok;
  let d;
  try { d = await getData(S.coin, S.tf); } catch (e) {
    if (my === tok) $('#stamp').textContent = 'Daten für ' + S.coin + ' konnten nicht geladen werden.';
    return;
  }
  if (my !== tok) return;
  D = d;
  if (VIEW === 'terminal') { drawMarket(); renderModelPanel(); drawModel(); renderToday(); renderLive(); }
  else if (VIEW === 'backtest') renderBacktest();
}
function setView(v) {
  VIEW = VIEWS.includes(v) ? v : 'start';
  $$('.view').forEach(s => s.classList.toggle('on', s.id === 'v-' + VIEW));
  $$('.rail a').forEach(a => a.setAttribute('aria-current', a.dataset.view === VIEW ? 'page' : 'false'));
  render();
}
function seg(id, set) {
  $(id).addEventListener('click', e => {
    const b = e.target.closest('button');
    if (!b) return;
    set(b.dataset.v); save(); render();
  });
}
seg('#tfSeg', v => { S.tf = v; });
seg('#rangeSeg', v => { S.range = v; });
seg('#scanTf', v => { S.scanTf = v; });
seg('#scanSort', v => { S.scanSort = v; });
seg('#btMode', v => { S.bt.mode = v; });
seg('#btRange', v => { S.bt.range = v; });
$('#thrIn').addEventListener('change', e => {
  let v = Math.round(Number(e.target.value));
  if (!isFinite(v)) v = 50;
  v = Math.min(99, Math.max(1, v));
  S.thr[S.sel] = v; save(); render();
});
$('#onIn').addEventListener('change', e => { S.on[S.sel] = e.target.checked; save(); render(); });
$('#cmSel').addEventListener('change', e => { S.cm = e.target.value === 'vote' ? 'vote' : 'avg'; save(); render(); });
$('#costIn').addEventListener('change', e => {
  let v = Number(String(e.target.value).replace(',', '.'));
  if (!isFinite(v) || v < 0) v = 0.065;
  S.bt.cost = Math.min(1, v); save(); render();
});
$('#fundIn').addEventListener('change', e => { S.bt.fund = e.target.checked; save(); render(); });
$('#mlist').addEventListener('click', e => {
  const b = e.target.closest('.mrow');
  if (!b) return;
  S.sel = b.dataset.k; save();
  renderModelPanel(); drawModel(); renderToday(); drawMarket();
});
$('#scanTbl').addEventListener('click', e => {
  const tr = e.target.closest('tr[data-coin]');
  if (!tr) return;
  S.coin = tr.dataset.coin; S.tf = S.scanTf; save();
  location.hash = 'terminal';
});
$('#coinBtn').addEventListener('click', openSheet);
$('#sheetClose').addEventListener('click', closeSheet);
$('#coinSheet').addEventListener('click', e => { if (e.target.id === 'coinSheet') closeSheet(); });
$('#coinSearch').addEventListener('input', e => renderCoinList(e.target.value));
$('#coinSearch').addEventListener('keydown', e => {
  if (e.key === 'Enter') { e.preventDefault(); const f = $('#coinList .citem'); if (f) f.click(); }
});
$('#coinList').addEventListener('click', e => {
  const b = e.target.closest('.citem');
  if (!b) return;
  S.coin = b.dataset.coin; save(); closeSheet(); render();
});
document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#coinSheet').hidden) closeSheet(); });
window.addEventListener('hashchange', () => setView(location.hash.slice(1)));

function hoverable(figId, tipId, layKey, draw, tipHtml) {
  const fig = $(figId), tip = $(tipId);
  let touch = false;
  const at = e => {
    const lay = LAY[layKey];
    if (!lay) return null;
    const r = fig.getBoundingClientRect(), x = e.clientX - r.left;
    if (x < lay.L - 4 || x > lay.L + lay.pw + 4) return null;
    const i = Math.round(lay.i0 + (x - lay.L) / lay.pw * lay.N);
    return { i: Math.min(lay.i1, Math.max(lay.i0, i)), x, y: e.clientY - r.top };
  };
  const move = e => {
    const h = at(e);
    if (!h) { tip.hidden = true; draw(); return; }
    draw(h.i);
    const html = tipHtml(h.i);
    if (html) showTip(tip, fig, h.x, h.y, html); else tip.hidden = true;
  };
  fig.addEventListener('pointerdown', e => { touch = e.pointerType !== 'mouse'; move(e); });
  fig.addEventListener('pointermove', move);
  fig.addEventListener('pointerleave', () => { if (!touch) { tip.hidden = true; draw(); } });
  document.addEventListener('pointerdown', e => { if (touch && !fig.contains(e.target)) { tip.hidden = true; draw(); touch = false; } });
}
hoverable('#mkFig', '#mkTip', 'mk', i => drawMarket(i), i => D ? marketTip(i) : '');
hoverable('#mdFig', '#mdTip', 'md', i => drawModel(i), i => {
  const m = MODELS.find(x => x.k === S.sel), a = D && D.m[m.k];
  if (!a) return '';
  const v = a[i];
  return `<b>${esc(fBar(D, i, true))}</b><div class="r"><span>${esc(m.n)}</span><span>${v == null ? '–' : v + ' %'}</span></div><div class="r"><span>Schwelle</span><span>${S.thr[m.k]}</span></div>`;
});
hoverable('#eqFig', '#eqTip', 'eq', j => drawEquity(j), j => {
  if (!BT) return '';
  const i = BT.i0 + j;
  return `<b>${esc(fBar(BT.d, i, true))}</b><div class="r"><span>Konsens</span><span>${fPct(BT.st.curve[j] - 1, 1)}</span></div><div class="r"><span>Buy &amp; Hold</span><span>${fPct(BT.bh.curve[j] - 1, 1)}</span></div>`;
});

const ro = new ResizeObserver(() => {
  if (!SUM) return;
  if (VIEW === 'terminal' && D) { drawMarket(); drawModel(); }
  if (VIEW === 'backtest') drawEquity();
});
['#mkFig', '#mdFig', '#eqFig'].forEach(s => ro.observe($(s)));

const loadSummary = () => fetch('data/summary.json', { cache: 'no-cache' }).then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); });
Promise.all([loadSummary(), loadHome()])
  .then(([s]) => {
    SUM = s;
    if (!s.coins.some(c => c.coin === S.coin)) S.coin = s.coins[0].coin;
    setView(location.hash.slice(1) || 'start');
  })
  .catch(() => { $('#stamp').textContent = 'Daten konnten nicht geladen werden.'; });
// Auf dem eigenen Server: alle 5 Minuten auf neue Daten prüfen
if (!/claude/.test(location.hostname)) {
  fetch('api/status', { cache: 'no-store' }).then(r => r.ok ? r.json() : null).then(st => {
    if (!st) return;
    LIVE = true; AI_ON = !!st.ai; if (SUM) renderHeader();
    if (!BRIEF && SUM) renderBrief(null);
    if (st.ai && !SAMPLE) enableAI();
    setInterval(() => Promise.all([loadSummary(), loadHome()]).then(([s]) => {
      const fresh = !SUM || s.generated !== SUM.generated;
      SUM = s;
      if (fresh) for (const k in CACHE) delete CACHE[k];
      render();
    }).catch(() => {}), 5 * 60 * 1000);
  }).catch(() => {});
}
if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => render());
}
