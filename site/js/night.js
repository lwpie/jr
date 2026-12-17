// The overnight-wait switch「拝島 夜间候车」: which of the two computed variants the page shows.
//   default = waiting is also allowed at the extra stations of meta.night.extra (拝島) during the night window W;
//   strict  = only the stations of JR's announced all-night sections (what the page showed before 2026-12-11).
// Page wording for the announced set: 「JR 公布的 6 个夜间运行线区」 (short: 「公布的 6 个线区」), one name everywhere.
// data/plans.json + data/turnback.json are the default variant; data/plans_strict.json + data/turnback_strict.json
// the strict one.  The default files name their strict partner in meta.night.alt; without it (or if a strict file
// does not load) the page shows the default only and hides the switch.  The state lives in memory only (the page
// runs in a sandboxed frame without a storage API) and starts at the default on every load.
// A plan that needs an extra station carries nx = {m: 'from'|'full', f: minute|null, u: [[st, arr, dep, inW], ...]}.
import { hm, esc } from './ttview.js';

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
export const STAR = '☆';
const jp = (s) => `<span class="jp">${esc(s)}</span>`;

export const NIGHT = {
  v: 'default',      // the variant on screen
  has: false,        // both strict files loaded: the switch is shown
  data: { plans: {}, turnback: {} },
  N: null,           // station names (core.json)
  nightSt: null,     // Set of the stations where a night train stops on the announced all-night sections
                     // (core.json night.st = the night file's allnight_stations, 113 in 2026-27)
  passSt: null,      // Set of the stations on an announced section's path that the night trains pass without a
                     // stop (core.json night.sections[].pass; 2026-27: 東千葉 on 千葉–成田)
};
// Where a station lies with respect to JR's announced all-night sections (one rule for every text of the page):
//   'on'   a night train stops there (NIGHT.nightSt): 「在 JR 公布的 6 个线区上」
//   'pass' on a section's path, but the night trains pass it (NIGHT.passSt): 「在公布的线区内，但夜间列车不停」
//   'off'  anything else: 「不在公布的 6 个线区上」
export function nightWhere(st) {
  if (NIGHT.nightSt && NIGHT.nightSt.has(st)) return 'on';
  if (NIGHT.passSt && NIGHT.passSt.has(st)) return 'pass';
  return 'off';
}
export const NIGHT_WHERE_ZH = { on: '在 JR 公布的 6 个线区上', pass: '在公布的线区内，但夜间列车不停', off: '不在公布的 6 个线区上' };
export const nightWhereZh = (st) => NIGHT_WHERE_ZH[nightWhere(st)];
const subs = [];
// fn(v) re-renders one part of the page; called in the order of registration
export function onVariant(fn) { subs.push(fn); }

// ---------------------------------------------------------------- loading
// Order (as before 2026-12-11, so that a slow link cannot break the stations): initPlans fetches plans.json after
// core.json; initTurnback fetches turnback.json after station 8 is drawn; the strict pair is fetched only after both
// stations are drawn (loadStrict, then enableNight shows the switches).  A file that fails only hides the switch.
// fetch + JSON with an IDLE timeout: aborted only when nothing (headers or body bytes) has arrived for `idle` ms, so
// a slow download that keeps moving is never cut off.  idle = 0: no timeout.
export async function getJSON(url, idle) {
  const ac = idle && typeof AbortController === 'function' ? new AbortController() : null;
  let to = 0;
  const arm = () => { if (ac) { clearTimeout(to); to = setTimeout(() => ac.abort(), idle); } };
  arm();
  try {
    const res = await fetch(url, ac ? { signal: ac.signal } : undefined);
    if (!res.ok) throw new Error(`${url}: HTTP ${res.status}`);
    if (!ac || !res.body || typeof res.body.getReader !== 'function' || typeof TextDecoder !== 'function') {
      arm();
      return await res.json();
    }
    const rd = res.body.getReader();
    const parts = [];
    let n = 0;
    for (;;) {
      arm();
      const { done, value } = await rd.read();
      if (done) break;
      parts.push(value);
      n += value.length;
    }
    const buf = new Uint8Array(n);
    let o = 0;
    for (const c of parts) { buf.set(c, o); o += c.length; }
    return JSON.parse(new TextDecoder().decode(buf));
  } finally { clearTimeout(to); }
}

// The extra stations a plan of ONE file may wait at during the night window: meta.night.allowed (since 2026-12-17:
// [拝島] in the default files, [] in the strict ones); files built before it: the strict reading allows none, the
// default one every station of meta.night.extra.  null = no meta.night (data built before the switch).
export function allowedOf(D) {
  const M = D && D.meta && D.meta.night;
  if (!M) return null;
  if (Array.isArray(M.allowed)) return new Set(M.allowed);
  return new Set(M.variant === 'strict' ? [] : (Array.isArray(M.extra) ? M.extra : []));
}
// nx is checked once, when a file is loaded: only waits at the extra stations the file allows (allowedOf) are kept
// (without meta.night: at stations off the announced sections, NIGHT.nightSt); an nx left without a wait becomes
// null.  The contract never sends such data; this keeps one slip of a builder from breaking a station.
function cleanNx(nx, ex, where) {
  if (nx == null) return null;
  const u0 = nx && Array.isArray(nx.u) ? nx.u : [];
  const u = u0.filter((x) => Array.isArray(x) && x.length >= 4 && Number.isInteger(x[0]) &&
    (ex ? ex.has(x[0]) : nightWhere(x[0]) !== 'on'));
  if (u.length !== u0.length || !u.length) console.warn('night: nx wait(s) dropped (not an extra station, or no wait) at', where, nx);
  if (!u.length) return null;
  return u.length === u0.length ? nx : { ...nx, u };
}
function normalize(D, which) {
  if (!D || typeof D !== 'object') return D;
  const ex = allowedOf(D);
  // every key "nx" (plans of the viewers, alternatives.legs, tadpoleTb tt / ob, example, scen dirs)
  const walk = (o, path) => {
    if (Array.isArray(o)) { for (const x of o) if (x && typeof x === 'object') walk(x, path); return; }
    for (const k of Object.keys(o)) {
      if (k === 'nx') o.nx = cleanNx(o.nx, ex, `${which}:${path}`);
      else if (o[k] && typeof o[k] === 'object') walk(o[k], `${path}.${k}`);
    }
  };
  walk(D, '');
  if (which === 'plans') {
    // the appended array elements of R3
    const at = (r, i, where) => { if (Array.isArray(r) && r.length > i) r[i] = cleanNx(r[i], ex, `plans:${where}`); };
    const A = D.alternatives || {};
    (A.rows || []).forEach((r, j) => at(r, 14, `alternatives.rows[${j}]`));
    if (A.mf002) for (const k of ['fwd', 'rev']) at(A.mf002[k], 14, `alternatives.mf002.${k}`);
    (Array.isArray(D.ladder) ? D.ladder : []).forEach((x, k) => { if (x) { at(x.best, 5, `ladder[${k}].best`); at(x.fallback, 7, `ladder[${k}].fallback`); } });
    const pt = D.meta && D.meta.profTb;
    if (pt) for (const [a, o] of Object.entries(pt)) if (o) for (const [b, r] of Object.entries(o)) at(r, 6, `meta.profTb.${a}.${b}`);
  }
  return D;
}

// the default file of one station (plans: 30 s, turnback: 20 s without any byte arriving)
export async function loadDefault(which) {
  try {
    NIGHT.data[which].default = normalize(await getJSON(`data/${which}.json`, which === 'turnback' ? 20000 : 30000), which);
  } catch (e) {
    NIGHT.data[which].error = e;
  }
  return NIGHT.data[which].default || null;
}
// the strict pair named by the default files (meta.night.alt); true when both loaded and say variant "strict"
export async function loadStrict() {
  const alt = (x) => (x && x.meta && x.meta.night && typeof x.meta.night.alt === 'string' ? x.meta.night.alt : null);
  const ap = alt(NIGHT.data.plans.default), at = alt(NIGHT.data.turnback.default);
  if (!ap || !at) return false;
  const [ps, ts] = await Promise.allSettled([getJSON(`data/${ap}`, 30000), getJSON(`data/${at}`, 30000)]);
  const ok = (r) => r.status === 'fulfilled' && r.value && r.value.meta && r.value.meta.night && r.value.meta.night.variant === 'strict';
  if (!(ok(ps) && ok(ts))) {
    console.warn('night: strict variant not loaded; the switch stays hidden', ps.reason || '', ts.reason || '');
    return false;
  }
  NIGHT.data.plans.strict = normalize(ps.value, 'plans');
  NIGHT.data.turnback.strict = normalize(ts.value, 'turnback');
  NIGHT.has = true;
  return true;
}
// the data object of one file for the variant on screen (the default when there is no strict one)
export const cur = (which) => NIGHT.data[which][NIGHT.has ? NIGHT.v : 'default'];
export const other = (which) => (NIGHT.has ? NIGHT.data[which][NIGHT.v === 'default' ? 'strict' : 'default'] : null);
export const variantOf = (which, v) => NIGHT.data[which][v] || null;

// ---------------------------------------------------------------- the switch
// same markup as profileSeg() of plans.js (the transfer-margin switch).  Always written, hidden until the strict
// pair has loaded (enableNight), so the stations can be drawn before it arrives.
export function nightSeg(id) {
  return `<span class="prof-ctrl night-ctrl" id="${id}-wrap"${NIGHT.has ? '' : ' hidden'}><span class="prof-lbl" id="${id}-lbl">拝島 夜间候车</span><span class="seg" role="group" id="${id}" aria-labelledby="${id}-lbl">` +
    `<button type="button" data-nv="default" aria-pressed="${NIGHT.v === 'default'}">可以<span class="muted-in">（默认）</span></button>` +
    `<button type="button" data-nv="strict" aria-pressed="${NIGHT.v === 'strict'}">不可以</button></span></span>`;
}
// the one-line description under the switch (bound into #<id>-desc)
export function nightDescHtml() {
  const M = (cur('plans') || {}).meta || {};
  const W = (M.night && M.night.W) || M.W || [1515, 1695];
  const ex = extraNames();
  return NIGHT.v === 'default'
    ? `<p class="prof-note"><b>拝島 夜间候车：可以</b>（默认）。${ex} 不在 JR 公布的 6 个夜间运行线区内，元旦凌晨只有几班 ${jp('青梅線')} 的临时快速「${jp('武蔵御嶽神社初日の出号')}」停靠。本页作者根据实际经验判断，大概率可以在站内候车；JR 没有公布，也没有确认。本页默认按可以计算，用到它的方案带 ${STAR}。</p>`
    : `<p class="prof-warn"><span class="ico" aria-hidden="true">!</span><span><b>拝島 夜间候车：不可以。</b>只按 JR 公布的 6 个夜间运行线区计算：${hm(W[0])}–${hm(W[1])} 之间不能在 ${ex} 候车。</span></p>`;
}
export function extraNames() {
  const M = (variantOf('plans', 'default') || {}).meta || {};
  const ex = (M.night && M.night.extra) || [];
  return ex.length && NIGHT.N ? ex.map((i) => jp(NIGHT.N[i])).join('、') : jp('拝島');
}
// wire one switch (its .seg element) and its description element
const switches = [];
export function bindSwitch(segEl, descEl) {
  if (!segEl) return;
  switches.push({ segEl, descEl });
  segEl.addEventListener('click', (e) => {
    const b = e.target.closest('button[data-nv]');
    if (b) setVariant(b.dataset.nv, segEl);
  });
  showSwitch({ segEl, descEl });
}
function showSwitch({ segEl, descEl }) {
  const wrap = segEl.closest('.night-ctrl');
  if (wrap) wrap.hidden = !NIGHT.has;
  if (descEl) {
    descEl.hidden = !NIGHT.has;
    descEl.innerHTML = NIGHT.has ? nightDescHtml() : '';
  }
}

// keep the reader where they were: the switch that was used stays at the same height on the screen; without one
// (the chip, or the switches appearing), the element under the top of the viewport, or its nearest ancestor that
// survives the re-render
function anchorOf(src) {
  if (src) return [src];
  const navH = ($('.topnav') || { offsetHeight: 0 }).offsetHeight;
  const out = [];
  for (let e = document.elementFromPoint(Math.round(innerWidth / 2), navH + 12); e && e !== document.body; e = e.parentElement) out.push(e);
  return out;
}
function keepPlace(src, fn) {
  const anchors = anchorOf(src).map((el) => [el, el.getBoundingClientRect().top]);
  fn();
  const a = anchors.find(([el]) => el.isConnected);
  if (a) {
    const d = a[0].getBoundingClientRect().top - a[1];
    if (Math.abs(d) >= 1) window.scrollBy({ top: d, left: 0, behavior: 'instant' });
  }
}
export function setVariant(v, src) {
  if (!NIGHT.has || (v !== 'default' && v !== 'strict') || v === NIGHT.v) return;
  keepPlace(src, () => {
    NIGHT.v = v;
    for (const fn of subs) fn(v);
    for (const { segEl, descEl } of switches) {
      $$('button[data-nv]', segEl).forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.nv === v)));
      if (descEl) descEl.innerHTML = nightDescHtml();
    }
    updateChip();
  });
}
// the strict pair has arrived (after both stations were drawn): show the switches and the chip, and redraw the
// parts whose text names the switch, without moving the reader
export function enableNight() {
  if (!NIGHT.has) return;
  keepPlace(null, () => {
    for (const fn of subs) fn(NIGHT.v);
    for (const s of switches) showSwitch(s);
    setupChip();
    updateChip();
    renderNightNotes();
  });
}

// ---------------------------------------------------------------- the chip in the top bar while「不可以」is on
let chip = null;
export function setupChip() {
  if (!NIGHT.has || chip) return;
  const bar = $('.topnav .wrap');
  if (!bar) return;
  chip = document.createElement('div');
  chip.className = 'night-chip';
  chip.id = 'night-chip';
  chip.setAttribute('role', 'status');
  chip.hidden = true;
  chip.innerHTML = `<span class="nc-t">拝島<span class="nc-long"> 夜间候车</span>：不可以</span><button type="button">恢复默认</button>`;
  chip.querySelector('button').addEventListener('click', () => {
    setVariant('default', null);
    // the chip hides itself: keep keyboard focus on the page, on the「可以」button of the switch nearest to the
    // middle of the screen (it may be just off screen: focusing the chip with the keyboard can scroll the page a
    // little), so that the next Tab neither starts again at the top nor jumps to the other station
    const bs = switches.map((s) => s.segEl.querySelector('button[data-nv="default"]'))
      .filter((b) => b && b.getClientRects().length);
    const dist = (b) => { const r = b.getBoundingClientRect(); return Math.abs((r.top + r.bottom) / 2 - innerHeight / 2); };
    const t = bs.sort((a, b) => dist(a) - dist(b))[0];
    if (t) t.focus({ preventScroll: true });
  });
  bar.appendChild(chip);
}
function updateChip() {
  if (!chip) return;
  chip.hidden = NIGHT.v !== 'strict';
  document.documentElement.classList.toggle('night-strict', NIGHT.v === 'strict');
}

// ---------------------------------------------------------------- texts of a plan with nx
// "需在 拝島 候车 04:10–05:01，其中 5 分钟在夜间时段（01:15–04:15）内" / "需整夜在 拝島 候车 23:31–05:44"
export function nxNeed(nx, N, W) {
  if (!nx || !nx.u || !nx.u.length) return '';
  return nx.u.map(([st, a, b, inW]) => (nx.m === 'full'
    ? `需整夜在 ${jp(N[st])} 候车 ${hm(a)}–${hm(b)}`
    : `需在 ${jp(N[st])} 候车 ${hm(a)}–${hm(b)}，其中 ${inW} 分钟在夜间时段（${hm(W[0])}–${hm(W[1])}）内`)).join('；');
}
// the distinct stations of a list of nx, and "这个车站" / "这些车站" for them
export const nxSts = (list) => [...new Set(list.filter(Boolean).flatMap((x) => x.u.map((u) => u[0])))];
export const thisSt = (list) => (nxSts(list).length > 1 ? '这些车站' : '这个车站');
// the wait of nx at a transfer (station, arrival): the entry of nx.u, or null
export const nxAt = (nx, st, arr) => (nx && nx.u ? nx.u.find((u) => u[0] === st && u[1] === arr) || null : null);

// ---------------------------------------------------------------- texts that compare the two variants
// Every plan the viewers of station 8 and 9 can show: key -> {end, nx}
function viewerPlans(P, D) {
  const m = new Map();
  if (P && P.champion) {
    for (const pr of P.meta.profiles || [{ id: 'std', default: true }]) {
      const dirs = pr.default ? P.champion : P.champion.prof && P.champion.prof[pr.id];
      if (!dirs) continue;
      for (const k of ['fwd', 'rev']) {
        const o = dirs[k];
        if (o) o.deps.forEach((d, i) => m.set(`8|${pr.id}|${k}|${d[0]}`, { end: d[1], nx: (o.plans[i] && o.plans[i].nx) || null }));
      }
    }
  }
  if (D && D.tt) {
    for (const [tab, T] of Object.entries(D.tt.tabs)) {
      for (const [pid, dirs] of Object.entries(T.prof)) {
        for (const [k, o] of Object.entries(dirs)) {
          o.deps.forEach((d, i) => m.set(`9|${tab}|${pid}|${k}|${d[0]}`, { end: d[1], nx: (o.plans[i] && o.plans[i].nx) || null }));
        }
      }
    }
  }
  return m;
}
// the counts of the grey-zone item and of the comparison in station 10 (both variants needed for the changes)
export function nightCounts() {
  const Pd = variantOf('plans', 'default'), Dd = variantOf('turnback', 'default');
  const Ps = variantOf('plans', 'strict'), Ds = variantOf('turnback', 'strict');
  const md = viewerPlans(Pd, Dd);
  const ms = NIGHT.has ? viewerPlans(Ps, Ds) : null;
  const c = { total: md.size, nx: 0, full: 0, span3: 0, early: 0, later: 0, laterNx: 0, gone: 0, onlyStrict: 0, other: 0, champChanged: 0, champTotal: 0 };
  for (const [k, x] of md) {
    if (x.nx) {
      c.nx++;
      if (x.nx.m === 'full') c.full++;
      if (x.nx.u.some((u) => u[1] < 1620 && u[2] > 1620)) c.span3++;   // spans 03:00 of 1/1
      if (x.nx.u.some((u) => u[1] >= 1620)) c.early++;                 // arrives after 03:00: waits for the first train
    }
    if (k.startsWith('8|')) c.champTotal++;
    if (!ms) continue;
    const y = ms.get(k);
    let changed = false;
    if (!y) { c.gone++; changed = true; } else if (y.end > x.end) { c.later++; if (x.nx) c.laterNx++; changed = true; } else if (y.end !== x.end) { c.other++; changed = true; }
    if (changed && k.startsWith('8|')) c.champChanged++;
  }
  if (ms) for (const k of ms.keys()) if (!md.has(k)) { c.onlyStrict++; if (k.startsWith('8|')) c.champChanged++; }
  // 6の字 + 折返 (station 11): does any earliest plan or departure need the extra station, all night / across 03:00
  const T = Pd && Pd.variant && Pd.variant.tadpoleTb;
  const tts = T ? [T.ordinary, T.ltd1].filter(Boolean).flatMap((x) => x.tt || []) : [];
  const tnx = tts.flatMap((t) => [t.nx, t.ob && t.ob.nx]).filter(Boolean);
  c.tadNx = tnx.length > 0 || tts.some((t) => (t.nxDeps && t.nxDeps.length) || (t.ob && t.ob.nxDeps && t.ob.nxDeps.length));
  // nx3 (when the builder writes it): how many departures of the item wait at the extra station across 03:00
  c.tadSpan3 = tnx.some((x) => x.u.some((u) => u[1] < 1620 && u[2] > 1620)) ||
    tts.some((t) => (t.nx3 || 0) + ((t.ob && t.ob.nx3) || 0) > 0);
  // the departures of the shown (stay-on-board) reading that need the extra station: their number when every
  // witness has the same list (the page shows one list per witness), and their range
  // (witnesses without such departures, e.g. the limited-express item, do not count)
  const withNx = tts.map((t) => (t.ob ? t.ob.nxDeps : t.nxDeps) || []).filter((x) => x.length);
  const one = withNx.length && withNx.every((x) => x.join(',') === withNx[0].join(',')) ? withNx[0] : null;
  c.tadN = one && one.length ? one.length : 0;
  c.tadRange = c.tadN ? (c.tadN === 1 ? one[0] : `${one[0]}–${one[one.length - 1]}`) : '';
  // every wait of those departures lasts the whole night (nxW, mode full)
  const ws = tts.flatMap((t) => (t.ob ? t.ob.nxW : t.nxW) || []);
  c.tadFull = ws.length > 0 && ws.every((w) => w[3] === 1);
  c.pp = Pd && Pd.meta.night && Pd.meta.night.pp ? Pd.meta.night.pp : null;
  c.ppPairs = Pd && Pd.alternatives ? Pd.alternatives.counts.pairs : null;
  c.ppFeas = [Ps && Ps.alternatives ? Ps.alternatives.counts.feasible : null, Pd && Pd.alternatives ? Pd.alternatives.counts.feasible : null];
  return c;
}
// station 11「拝島 夜间候车」and the sentence of station 10; the static text in index.html is the no-JS fallback
export function renderNightNotes() {
  // sentences that name the switch only make sense when it is shown
  $$('.night-sw-only').forEach((n) => { n.hidden = !NIGHT.has; });
  // data built before the switch (no meta.night) holds only the announced sections: the static sentences that say
  // the default allows the extra station (.night-def) give way to their strict wording (.night-legacy)
  const Pd = variantOf('plans', 'default');
  const legacy = !!Pd && !(Pd.meta && Pd.meta.night);
  $$('.night-def').forEach((n) => { n.hidden = legacy; });
  $$('.night-legacy').forEach((n) => { n.hidden = !legacy; });
  const el = $('#grey-night-n');
  const vc = $('#verify-night');
  if (!Pd || legacy) return;
  const c = nightCounts();
  const ex = extraNames();
  if (el) {
    const parts = [];
    if (c.pp) {
      const pp = c.pp, head = `最低票价的 ${c.ppPairs} 个站对（每对取最长的一条路线）里，`;
      if (!pp.changed) parts.push(`${head}没有一对的最早到达时刻或能否坐完在两种设定下不同。`);
      else if (!pp.gained && !pp.lost) {
        parts.push(`${head}有 ${pp.changed} 个的最早到达时刻在两种设定下不同，都是允许在 ${ex} 候车时到得更早；没有哪一对只有允许在 ${ex} 候车才坐得完。`);
      } else {
        parts.push(`${head}有 ${pp.changed} 个的最早到达时刻或能否坐完在两种设定下不同：` +
          [pp.gained ? `${pp.gained} 个只有允许在 ${ex} 候车时才坐得完` : '', pp.earlier ? `${pp.earlier} 个允许在 ${ex} 候车时到得更早` : '',
            pp.lost ? `${pp.lost} 个反而只在不允许时坐得完` : ''].filter(Boolean).join('，') + '。');
      }
    } else if (NIGHT.has && c.ppFeas[0] != null && c.ppFeas[1] != null) {
      parts.push(`最低票价的 ${c.ppPairs} 个站对里，坐得完的${c.ppFeas[0] === c.ppFeas[1] ? `都是 ${c.ppFeas[1]} 个` : `从只按公布的 6 个线区计算时的 ${c.ppFeas[0]} 个变成 ${c.ppFeas[1]} 个`}。`);
    }
    const chg = c.later + c.gone + c.other + c.onlyStrict;
    parts.push(`第 8 站时刻表和第 9 站方案里可以选的 ${c.total} 个出发时刻中，${c.nx ? `按默认设定有 ${c.nx} 个要在 ${ex} 候车（默认显示时带 ${STAR}${c.full ? `，其中 ${c.full} 个要整夜候车` : ''}）` : `没有一个要在 ${ex} 候车`}` +
      (NIGHT.has ? `；换成「不可以」，${chg ? [c.later ? `${c.later === c.nx && c.laterNx === c.nx ? '这 ' : ''}${c.later} 个到得更晚` : '', c.gone ? `${c.gone} 个出发时刻坐不完` : '', c.other ? `${c.other} 个到达时刻不同` : '', c.onlyStrict ? `另有 ${c.onlyStrict} 个出发时刻只在「不可以」下有` : ''].filter(Boolean).join('，') : '所有方案都不变'}。` : '。') +
      (NIGHT.has ? `主路线（第 8 站）的 ${c.champTotal} 个方案${c.champChanged ? `里有 ${c.champChanged} 个在两种设定下不同` : '在两种设定下完全相同'}。` : '') +
      (c.tadNx ? `本站「6の字」加折返${c.tadN ? `的 ${c.tadN} 个出发时刻${c.tadRange ? `（${c.tadRange}）` : ''}` : '的一部分出发时刻'}也要${c.tadFull ? '整夜' : ''}在 ${ex} 候车。` : ''));
    el.innerHTML = parts.join('');
    el.hidden = false;
  }
  // station 10: the other project's current version (2026-12-11) allows no wait off the announced stations that
  // overlaps W; this page's default allows it at the extra station.  With「不可以」the two RULES are the same.
  if (vc) {
    const span = c.span3 > 0 || c.tadSpan3;
    const W = (Pd.meta.night && Pd.meta.night.W) || Pd.meta.W || [1515, 1695];
    const what = [c.early ? `清晨在 ${ex} 等首班车（第 8、9 站有 ${c.early} 个方案这样候车）` : '',
      span ? `整夜在 ${ex} 候车、跨过 03:00 的走法${c.span3 ? `（第 8、9 站有 ${c.span3} 个方案这样候车）` : c.tadN ? `（「6の字」加折返的 ${c.tadN} 个出发时刻）` : '（「6の字」加折返的一部分出发时刻）'}` : ''].filter(Boolean);
    vc.innerHTML = `具体地说，在 ${ex} 候车、和 ${hm(W[0])}–${hm(W[1])} 有重叠的走法，本页默认允许，对方现版不允许` +
      (what.length ? `：${what.join('，以及')}` : '') +
      (NIGHT.has ? `。开关「拝島 夜间候车」切到「不可以」，两边的夜间候车规则就相同了` : '') + '。';
  }
}
