// 第 9 站「折返特例」: the turn-back rules (第160条の2 / 第160条の4第2項), what they change, and rideable plans.
// Data: data/turnback.json (built by src/build_site_turnback.py; default overnight variant) and
// data/turnback_strict.json (strict), loaded by night.js. Every number of the station comes from them; the switch
//「拝島 夜间候车」re-renders every part that depends on the variant (onVariant in render()).
// If the file cannot be loaded, the station shows a plain-language fallback instead of numbers.
import { RailMap } from './map.js';
import { createTimetable, dirSeg, hm, dayZh, esc, dn, plain, km1 as km, TYPE_ZH, REDUCED } from './ttview.js';
import { profileSeg, profileDesc } from './plans.js';
import { NIGHT, cur, loadDefault, variantOf, nightSeg, bindSwitch, onVariant, STAR, nxNeed, thisSt, nxSts } from './night.js';

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const nf = (n) => Number(n).toLocaleString('en-US');
const jp = (s) => `<span class="jp">${esc(s)}</span>`;
const STATUS = {
  main: '本页主结果（不计折返）',
  proven: '在本页的模型下已证明是最长',
  feasibleLtd: '两个方向都排得出；不坐特急就排不出（已证明）',
  found: '找到的一个方案，不保证是最长',
};
const SCEN_LABEL = {
  off: ['不折返', '本页主结果'],
  cons: ['保守读法', '折返段完全不碰路线，只坐普通列车'],
  ends: ['本页默认读法', '只坐普通列车'],
  community: ['爱好者公开的走法', '一张特急券'],
  ltd: ['本页默认读法', '一张特急券'],
};
const PLAN_LABEL = { ends: '只坐普通列车', ltd: '加一张特急券', community: '爱好者的走法' };


// Plain-language fallback: the section never stays blank or "loading".
export function failTurnback(why) {
  const sec = $('#turnback');
  if (!sec || sec.classList.contains('tb-ok')) return;
  sec.classList.remove('tb-loading');
  sec.classList.add('tb-failed');
  $$('.tb-need').forEach((n) => { n.hidden = true; });
  $$('.tb-fail').forEach((n) => { n.hidden = false; });
  if (why) console.error('turnback station:', why);
}
// The station never stays "loading": app.js calls failTurnback when core.json fails or main() throws, and every
// download before the station (core.json, plans.json, turnback.json) has an idle timeout (night.js getJSON).  (Until
// 2026-12-11 a 30 s timer from page start did this; on a slow link it fired while core.json was still arriving.)

export async function initTurnback(ctx) {
  if ($('#turnback').classList.contains('tb-failed')) return;
  const { core, lineColor } = ctx;
  await loadDefault('turnback');
  const D = cur('turnback');
  if (!D) {
    failTurnback(NIGHT.data.turnback.error);
    return;
  }
  try {
    render(D, core, lineColor);
  } catch (e) {
    failTurnback(e);
    return;
  }
  const sec = $('#turnback');
  sec.classList.remove('tb-loading');
  sec.classList.add('tb-ok');
}

function render(D0, core, lineColor) {
  const N = core.st.name;
  // the unpacked timetable data of each variant, built once and kept (its plan caches too)
  const Xs = new Map();
  const XOf = (D) => { if (!Xs.has(D)) Xs.set(D, ttData(D, core)); return Xs.get(D); };
  renderArticles(D0, N);
  setupDiagram();
  renderMap(D0, core);
  const parts = (D) => {
    bindTb(D, XOf(D));
    renderCounts(D, N);
    renderLadder(D, N);
    renderBars(D, N);
  };
  parts(D0);
  const plans = renderPlans(D0, core, N, lineColor, XOf);
  const parts2 = (D) => {
    renderExample(D, core, N, lineColor);
    renderReadings(D);
  };
  parts2(D0);
  setupSwipeHints();
  onVariant(() => {
    const D = cur('turnback');
    parts(D);
    plans.update(D);
    parts2(D);
  });
}

// ==================================================================== scalar bindings [data-tb]
// pub.ride / pub.planDir / pub.planVer came after 2026-12-10: data built before them lacks these fields, and their
// elements then keep their static text (the rest of the station is unaffected)
const OPTIONAL_TB = new Set(['cmRideDir', 'cmRideTrain', 'cmRideLtdFrom', 'cmRideLtdDep', 'cmRideLtdTo', 'cmRideLtdArr', 'cmPlanDir', 'cmPlanVer']);
function cmPubExtra(pub) {
  const o = {};
  const r = pub && pub.ride;
  if (r) {
    o.cmRideDir = `${r.from}→${r.to}`; o.cmRideTrain = r.train;
    o.cmRideLtdFrom = r.ltdFrom; o.cmRideLtdDep = r.ltdDep; o.cmRideLtdTo = r.ltdTo; o.cmRideLtdArr = r.ltdArr;
  }
  if (pub && Array.isArray(pub.planDir)) o.cmPlanDir = `${pub.planDir[0]}→${pub.planDir[1]}`;
  if (pub && Array.isArray(pub.planVer)) o.cmPlanVer = `${pub.planVer[0]}–${String(pub.planVer[1]).slice(2)}`;
  return o;
}
function bindTb(D, X) {
  const S = Object.fromEntries(D.scen.map((s) => [s.key, s]));
  const item = (key) => D.items.find((x) => x.key === key);
  const part = (it, i = 0) => it.parts[i][1];
  const lad = D.ladder.rows;
  const stuck = lad.filter((r) => r.st !== 'ok');
  const rescued = lad.filter((r) => r.st === 'tb');
  const V = {
    nStuck: stuck.length, nRescued: rescued.length,
    rtTsurumi: km(part(item('tsurumi'), 0)), rtHigashi: km(part(item('tsurumi'), 2)), rtShinko: km(part(item('tsurumi'), 1)),
    rtNippori: km(part(item('nippori'), 0)), rtUeno: km(part(item('nippori'), 1)),
    rtKanda: km(part(item('kanda'))), rtYoyogi: km(part(item('yoyogi'))),
    nA: D.artA.length, nB: D.artB.length, nInst: D.ver.instances, nInstGrey: D.ver.instancesGrey, nItems: D.items.length,
    champKm: km(S.off.route10), secondKm: km(D.routes.second10), champMinusSecond: km(S.off.route10 - D.routes.second10),
    endsKm: km(S.ends.ridden10), ltdKm: km(S.ltd.ridden10), consKm: km(S.cons.ridden10), cmKm: km(S.community.ridden10),
    ltdMinusCm: km(S.ltd.ridden10 - S.community.ridden10),
    cmTrain: S.community.ltd.train.replace(/^\S+ \((.*)\)$/, '$1').replace(' ', ''),
    cmLtdDep: hm(S.community.ltd.dep), cmLtdArr: hm(S.community.ltd.arr),
    cmYear: `${S.community.pub.year[0]}-12-31/${S.community.pub.year[1]}-01-01`,
    cmPubArr: S.community.pub.arr, cmOurArr: hm(S.community.dirs.fwd.arr), cmSame: S.community.pub.same, cmLegs: S.community.pub.legs,
    cmChg0: S.community.pub.chg[0], cmChg1: S.community.pub.chg[1], cmReq: S.community.pub.req,
    ...cmPubExtra(S.community.pub),
    cmFwdN: S.community.dirs.fwd.n, cmRevN: S.community.dirs.rev.n,
    fee: nf(D.fee),
    flipEnds: D.flips.ends, flipCons: D.flips.cons, flipWide: D.flips.wide, flipUnion: D.flips.union,
    ppPairs: D.minfare.pairs, ppCov: D.minfare.covered, ppOff: D.minfare.off, ppEnds: D.minfare.ends,
    ppStill: D.minfare.still.length,
    earlierN: D.earlier.n, earlierMax: `${Math.floor(D.earlier.maxGain / 60)} 小时 ${D.earlier.maxGain % 60} 分`,
    champFwd: D.earlier.champFwd[1], champRev: D.earlier.champRev[1],
    okuN: D.top60.okuNeeded, top60: D.top60.n, okuMax: km(D.top60.okuMaxKm10),
    ver57: D.ver.instances, verPlans: nf(D.ver.enginePlans), verMut: `${D.ver.mutants[0]} / ${D.ver.mutants[1]}`,
    verPaths: nf(D.ver.pathsMinfare ?? D.ver.paths607), verAsOf: D.ver.asOf || '—', verEngAsOf: D.ver.enginePlansAsOf || D.ver.asOf || '—', verMutAsOf: D.ver.mutantsAsOf || D.ver.asOf || '—', verPathsAll: nf(D.ver.pathsAll), verRows: nf(D.ver.rows), verRef: nf(D.ver.refRows),
    verItins: D.ver.itins, verItinsPass: D.ver.itinsPass,
    verSitePlans: nf(Object.values(D.tt.tabs).reduce((a, t) => a + Object.values(t.prof).reduce((b, p) => b + Object.values(p).reduce((c, d) => c + d.plans.length, 0), 0), 0)),
    boundNo: km(D.boundNo10), boundLtd: D.boundLtd10 ? km(D.boundLtd10) : '—',
    ...profBindings(D, X),
  };
  $$('[data-tb-quote]').forEach((n) => { n.textContent = D.quote; });
  $$('[data-tb]').forEach((n) => {
    const k = n.dataset.tb;
    if (!(k in V)) { if (!OPTIONAL_TB.has(k)) console.warn('turnback: no value for', k); return; }
    n.textContent = V[k];
  });
}

// A table wider than its box scrolls sideways; say so, but only while it really is wider.
function setupSwipeHints() {
  const wraps = ['#tb-count-table', '#tb-ladder', '#tb-ex-legs', '#tb-readings']
    .map((sel) => { const t = $(sel); return t && t.closest('.tbl-wrap'); }).filter(Boolean);
  const hints = new Map();
  wraps.forEach((w) => {
    const hint = document.createElement('p');
    hint.className = 'tb-swipe';
    hint.textContent = '表格比屏幕宽，可以左右滑动。';
    hint.hidden = true;
    w.before(hint);
    hints.set(w, hint);
  });
  const update = () => wraps.forEach((w) => { hints.get(w).hidden = !(w.scrollWidth > w.clientWidth + 2); });
  update();
  if (typeof ResizeObserver === 'function') { const ro = new ResizeObserver(update); wraps.forEach((w) => ro.observe(w)); }
  else addEventListener('resize', update);
}

// ==================================================================== (A) / (B) article lists
function renderArticles(D, N) {
  $('#tb-art-a').innerHTML = D.artA.map((a) => `<li>
      <span class="tb-no">${a.no}</span>
      <div><b>${a.secs.map(([n, r]) => `<span class="nb">${jp(n)} <span class="muted">${km(r)} km</span></span>`).join('、')}</b>
      <span class="tb-who">${esc(a.who)}</span>
      <details class="tb-ja"><summary>条文原文</summary><p lang="ja">${esc(a.ja)}</p></details></div></li>`).join('');
  $('#tb-art-b').innerHTML = D.artB.map((b) => `<li>
      <span class="tb-no">·</span>
      <div><b><span class="nb">${jp(b.name)} <span class="muted">${km(b.rt10)} km</span></span></b>
      <span class="tb-who">${esc(b.note)}</span></div></li>`).join('');
}

// ==================================================================== diagram 1: step-through
function setupDiagram() {
  const fig = $('#tb-y');
  if (!fig) return null;
  const btns = $$('#tb-y-steps button');
  const caps = ['', '路线在分岔站 J 要从 A 线转到 B 线，可是 B 线的列车经过 J 不停车。',
    '① 不在 J 下车，继续坐到 Z。这一段不算路线，也不收钱。', '② 在 Z 换上 B 线的列车坐回来，经过 J 不停，一直坐到 B 线上。'];
  const tok = $('#tb-y-tok');
  const path = { 1: $('#tb-y-p1'), 2: $('#tb-y-p2'), 3: $('#tb-y-p3') };
  let raf = 0;
  const move = (k) => {
    cancelAnimationFrame(raf);
    const pts = k === 1 ? [path[1]] : k === 2 ? [path[2]] : k === 3 ? [path[3]] : [];
    if (!pts.length) { tok.setAttribute('visibility', 'hidden'); return; }
    const p = pts[0];
    const L = p.getTotalLength();
    tok.setAttribute('visibility', 'visible');
    const at = (f) => { const q = p.getPointAtLength(L * f); tok.setAttribute('cx', q.x.toFixed(1)); tok.setAttribute('cy', q.y.toFixed(1)); };
    if (REDUCED) { at(1); return; }
    const t0 = performance.now(), dur = 1600;
    const tick = (t) => { const f = Math.min(1, (t - t0) / dur); at(1 - (1 - f) * (1 - f)); if (f < 1) raf = requestAnimationFrame(tick); };
    raf = requestAnimationFrame(tick);
  };
  const set = (k) => {
    fig.dataset.step = String(k);
    btns.forEach((b) => b.setAttribute('aria-pressed', String(+b.dataset.step === k)));
    $('#tb-y-cap').textContent = k ? caps[k] : '三步合起来：A → J → Z → J（不停）→ B。J 到 Z 之间坐了两次，但这一段是规则允许的「区间外」，不算重复。';
    move(k);
  };
  btns.forEach((b) => b.addEventListener('click', () => set(+b.dataset.step)));
  set(0);
  return { set };
}

// ==================================================================== diagram 2: the map of stretches
function renderMap(D, core) {
  const N = core.st.name;
  const items = D.items.map((it, i) => {
    const grey = it.rules.every((r) => r.grade === 'grey');
    const rules = it.rules.map((r) => `${esc(r.art)}${r.grade === 'grey' ? '（灰色，条文之外）' : ''}`).join('、');
    const tip = `<b>${i + 1}　${esc(it.name)}</b><br>往返 ${km(it.rt10)} km · ${rules}<br>${esc(it.why.split('。')[0])}。`;
    return { id: it.key, st: it.st, n: String(i + 1), grey, tip };
  });
  const map = new RailMap($('#map-tb'), core, {
    label: '东京近郊区间里折返特例的各段区间地图，蓝色粗线是折返区间，圆圈里的数字对应旁边的列表',
    legend: '<span><i class="s"></i>可以折返的区间（数字对应旁边的列表）</span><span><i class="b"></i>其余线路</span>',
  });
  const list = $('#tb-seclist');
  list.innerHTML = D.items.map((it, i) => `<li><button type="button" id="tb-sec-${it.key}" data-k="${it.key}" aria-pressed="false"><span class="tb-n">${i + 1}</span><span class="nm">${jp(it.name)}</span><span class="km">${km(it.rt10)} km</span></button></li>`).join('');
  const detail = $('#tb-secdetail');
  const select = (key, fromList) => {
    const it = D.items.find((x) => x.key === key);
    $$('#tb-seclist button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.k === key)));
    map.selectSection(key);
    if (fromList) map.showSection(key);
    const parts = it.parts.map(([n, r]) => `<span class="nb">${jp(n)} 往返 <b>${km(r)}</b> km</span>`).join('；');
    const rules = it.rules.map((r) => `<li>${esc(r.art)}${r.kind === 'pass' ? '：要求有一班车不停分岔站' : ''}${r.grade === 'grey' ? '：<b>灰色</b>，在条文文字之外（见下文「尾久問題」）' : ''}</li>`).join('');
    detail.innerHTML = `<h4>${jp(it.name)}</h4><p class="tb-parts">${parts}</p><ul class="tb-rules">${rules}</ul><p>${esc(it.why)}</p><p class="muted">${esc(it.note)}</p>`;
  };
  map.setSections(items, (k) => select(k, false));
  // a view that holds the Tokyo–Yokohama stretches; 高崎 and 松本 come into view from the list
  map.opts.preset = [139.55, 35.43, 139.83, 35.76];
  map.setView([139.55, 35.43, 139.83, 35.76]);
  list.addEventListener('click', (e) => { const b = e.target.closest('button[data-k]'); if (b) select(b.dataset.k, true); });
  select('tsurumi', false);
  return map;
}

// ==================================================================== 4(a) counts
function renderCounts(D, N) {
  const G = D.groups;
  const rows = [
    ['pp', `最低票价的 ${G.pp.routes} 个站对（每对取最长的一条）`],
    ['mf', `最低票价里最长的前 ${G.mf.routes} 条路线`],
    ['ld', '票价阶梯各档排在前面的路线'],
    ['lx', '票价阶梯的备选路线'],
  ];
  $('#tb-count-table tbody').innerHTML = rows.map(([g, label]) => {
    const x = G[g];
    const gain = x.ends - x.off;
    return `<tr><td>${label}<span class="tb-sub tb-mob">共 ${x.routes} 条，${x.covered} 条在时刻表数据内</span></td><td class="n">${x.routes}</td><td class="n">${x.covered}</td><td class="n">${x.off}</td><td class="n"><b>${x.ends}</b>${gain ? ` <span class="tb-gain">+${gain}</span>` : ' <span class="muted">±0</span>'}</td></tr>`;
  }).join('');
  const r = D.rescue;
  $('#tb-rescue').innerHTML = `救回它们的几乎总是 鶴見 一带：${r.map(([n, c]) => `${jp(n)}（${c} 个）`).join('、')}。括号里是「路线 × 方向」的个数，指少了这一段就坐不完的情形；横須賀線、湘南新宿ライン 经过 鶴見 和 東神奈川 都没有站台，只能到 横浜 换车。`;
  const st = D.minfare.still;
  const cat = { wide: [], grey: [], none: [] };
  st.forEach(([a, b, , why]) => cat[why].push(`${N[a]}–${N[b]}`));
  $('#tb-still').innerHTML = `${D.minfare.pairs} 个最低票价站对里，${D.minfare.covered} 个的最长路线在时刻表数据范围内；不折返时 ${D.minfare.off} 个坐得完，加上折返 ${D.minfare.ends} 个（都指这一对站最长的那条路线，更短的路线没有试）。剩下的 ${st.length} 个：` +
    [cat.wide.length ? `${cat.wide.length} 个要用最宽的读法才行（${cat.wide.map(jp).join('、')}，折返段会经过路线自己的起点或终点）` : '',
      cat.grey.length ? `${cat.grey.length} 个要靠「尾久」那条灰色读法（${cat.grey.map(jp).join('、')}）` : '',
      cat.none.length ? `${cat.none.length} 个没有能用的折返（${cat.none.map(jp).join('、')}）` : ''].filter(Boolean).join('；') + '。';
  const sameLtd = ['pp', 'mf', 'ld', 'lx'].every((g) => G[g].ltd === G[g].ends);
  $('#tb-countnote').innerHTML = `这 ${D.flips.ends} 条是本页默认读法下的数字；保守读法只救回 ${D.flips.cons} 条，最宽读法 ${D.flips.wide} 条。` +
    `${sameLtd ? '允许在折返的那一程坐特急，不多救回任何一条路线。' : ''}` +
    `最低票价前 ${D.top60.n} 名里坐不完的 ${D.top60.okuNeeded} 条，问题都在 尾久：没有一班车同时停 尾久 和 日暮里，要靠条文之外的「尾久」读法才能折返（见下文），所以默认读法下仍是 ${G.mf.ends} 条。`;
}

// ==================================================================== 4(a) ladder with the new column
function renderLadder(D, N) {
  const L = D.ladder;
  const badge = (cls, t) => `<span class="tb-badge ${cls}">${t}</span>`;
  const rows = L.rows.map((r) => {
    const off = r.st === 'ok' ? badge('ok', '坐得完') : `${badge('no', '坐不完')}<span class="tb-sub">改坐 ${km(r.off10)} km 的另一条才坐得完</span>`;
    let aft, how = '<span class="muted">—</span>';
    if (r.st === 'ok') aft = badge('ok', '坐得完');
    else if (r.st === 'tb') { aft = badge('tb', '需折返'); how = r.rescue.map(jp).join('、'); }
    else {
      aft = `${badge('no', '仍坐不完')}<span class="tb-sub">仍要改坐 ${km(r.ends10)} km 的另一条</span>`;
      if (r.wide) how = `<span class="muted">只在最宽读法下：${r.wide.map(jp).join('、')}，折返段的远端就是终点</span>`;
    }
    return `<tr class="tbl-${r.st}"><td class="n">${nf(r.fare)} 円</td><td class="n">${km(r.km10)}</td><td class="nowrap">${jp(`${N[r.a]}–${N[r.b]}`)}</td><td>${off}</td><td>${aft}</td><td>${how}</td></tr>`;
  });
  const u = L.unc;
  if (u.n) {
    const ch = u.changed.map((c) => `${nf(c.fare)} 円的找到的最长可行路线从 ${km(c.off10)} 变成 ${km(c.ends10)} km（仍是下限）`).join('；');
    rows.push(`<tr class="tbl-nd"><td class="n">${nf(u.from)} 円以上</td><td class="n muted">${u.n} 档</td><td class="muted">伸进 長野、常磐線北段 等方向</td><td>${badge('nd', '未判定')}</td><td>${badge('nd', '未判定')}</td><td class="tb-sub2">不在时刻表数据范围内。${ch ? ch + '。' : ''}</td></tr>`);
  }
  $('#tb-ladder tbody').innerHTML = rows.join('');
}

// ==================================================================== 4(b) stacked bars
function renderBars(D, N) {
  const order = ['off', 'cons', 'ends', 'community', 'ltd'];
  const S = Object.fromEntries(D.scen.map((s) => [s.key, s]));
  const max = Math.max(...D.scen.map((s) => s.ridden10));
  const minR = Math.min(...D.scen.map((s) => s.route10));
  // the axis starts a little below the shortest route: the route block is drawn with a break at its left end
  const AX0 = Math.floor(minR / 50) * 50 - 150, AX1 = Math.ceil(max / 50) * 50;
  const pct = (k10) => ((k10 - AX0) / (AX1 - AX0) * 100).toFixed(2);
  const PAT = { '日暮里⇄東京': 'p1', '日暮里⇄御徒町': 'p1', '神田⇄東京': 'p2', '代々木⇄新宿': 'p3' };
  const ticks = [];
  for (let t = AX0; t <= AX1; t += 50) ticks.push(t);
  const fmtDirs = (s) => {
    const d = s.dirs;
    // x.arrs = every distinct arrival of the direction; x.arr = only the earliest one is known
    const arrs = (x) => (x.arrs ? `到达 ${x.arrs.map((a) => `${dayZh(a)} ${hm(a)}`).join('、')}` : `最早 元旦 ${hm(x.arr)} 到达`);
    // x.nx: the earliest plan needs a wait at an extra overnight station; x.nxN: how many first departures do
    const star = (x) => (x.nx || x.nxN ? `${x.nx ? ` ${STAR}` : ''}${x.nxN ? `（其中 ${x.nxN} 个要在 JR 公布的 6 个夜间运行线区以外的车站候车 ${STAR}）` : ''}` : '');
    const one = (k, x) => {
      const from = k === 'fwd' ? '北小金→馬橋' : '馬橋→北小金';
      if (!x.e0 && x.e0 !== 0) return `${from} ${x.n} 个首班${star(x)}`;
      return `${jp(from)} ${x.n} 个可行首班（12/31 ${hm(x.e0)}–${hm(x.e1)}），${arrs(x)}${star(x)}`;
    };
    return `${one('fwd', d.fwd)}；${one('rev', d.rev)}`;
  };
  const rows = order.map((k) => {
    const s = S[k];
    const [t1, t2] = SCEN_LABEL[k];
    const segs = [`<span class="tb-seg route" style="width:${pct(s.route10)}%" title="路线 ${km(s.route10)} km"><span class="lbl">路线 ${km(s.route10)}</span></span>`]
      .concat(s.parts.map((p) => `<span class="tb-seg tbk ${PAT[p.name] || 'p1'}" style="width:${((p.rt10) / (AX1 - AX0) * 100).toFixed(2)}%" title="${esc(p.name)} 往返 ${km(p.rt10)} km"></span>`));
    let need = '';
    if (k === 'off') need = `北小金–馬橋 的最长路线，不用折返。正向 ${s.dirs.fwd.n} 个、反向 ${s.dirs.rev.n} 个可行首班（第 8 站）。`;
    else {
      const parts = s.parts.map((p) => `${jp(p.name)} ${km(p.rt10)}`).join(' + ');
      const route = s.route10 === D.routes.second10 ? `第 2 名路线 ${km(s.route10)} km（同一对站，绕开 鶴見線 和 南武支線）` : `主路线 ${km(s.route10)} km`;
      need = `${route} + ${parts}。`;
      if (s.ltd) need += `要坐一程特急（${k === 'community' ? '本页重排的方案和爱好者的计划坐的都是' : '推荐方案坐的是'} ${jp(plain(N[s.ltd.from]))} ${hm(s.ltd.dep)} ${esc(s.ltd.train.replace(/^\S+ \((.*)\)$/, '特急$1').replace(' ', ''))} → ${jp(N[s.ltd.to])} ${hm(s.ltd.arr)}）。`;
      // the three plans of the widget below show both directions departure by departure; the 保守 reading only here
      const tt = D.tt && D.tt.tabs[k];
      if (tt) {
        const r = tt.recDir === 'fwd' ? tt.route : [...tt.route].reverse();
        need += `推荐 ${jp(`${N[r[0]]}→${N[r[r.length - 1]]}`)} 方向；两个方向的每一个可行首班都可以在下面「一个能照着坐的方案」里点开。`;
      } else need += `${fmtDirs(s)}。`;
      if (k === 'ends' && s.onChamp) need += `如果不换路线、只在主路线上折返，普通列车最多 ${km(s.onChamp.ridden10)} km（只用 ${s.onChamp.parts.map((p) => jp(p.name)).join('、')}）。`;
      if (k === 'community') need += `里程是爱好者公开的数字，${S.community.pub.year[0]}–${String(S.community.pub.year[1]).slice(2)} 年实际坐过；首班个数和到达时刻是本页用 2026–27 时刻表重排的结果。`;
    }
    const who = k === 'community' ? '<span class="tb-who-tag">爱好者</span>' : k === 'off' ? '' : '<span class="tb-who-tag ours">本页</span>';
    return `<li class="tb-bar ${k}"><div class="tb-bar-h"><b>${t1}</b>${who}<span class="muted">${t2}</span></div>
      <div class="tb-bar-track" role="img" aria-label="${esc(`${t1}（${t2}）：实际乘车 ${km(s.ridden10)} km`)}">${segs.join('')}</div>
      <div class="tb-bar-v">${dn(km(s.ridden10))}<span class="u">km</span></div>
      <p class="tb-bar-d">${need}<span class="tb-status ${s.status}">${STATUS[s.status]}</span></p></li>`;
  });
  $('#tb-bars').innerHTML = rows.join('') +
    `<li class="tb-axis" aria-hidden="true"><div></div><div class="tb-axis-t">${ticks.map((t, i) => `<span${i % 2 ? ' class="minor"' : ''} style="left:${pct(t)}%">${t / 10}</span>`).join('')}</div><div></div></li>`;
  $('#tb-bars-legend').innerHTML = `<span><i class="route"></i>路线本身（票价按它算）</span><span><i class="p1"></i>${jp('日暮里⇄東京')}（或只到 ${jp('御徒町')}）</span><span><i class="p2"></i>${jp('神田⇄東京')}</span><span><i class="p3"></i>${jp('代々木⇄新宿')}</span>`;
  $('#tb-bars-axis-note').textContent = `横轴从 ${AX0 / 10} km 开始，路线块左端的折线表示省略了前面的部分；折返段按同一比例画出。`;
}

// ==================================================================== 4(c) rideable plans
// Every feasible first departure of the three plans, per transfer table and direction (D.tt, see
// src/build_site_turnback.py), shown with the timetable viewer of station 8 (ttview.js).
function ttData(D, core) {
  const TT = D.tt;
  const S = TT.strings;
  const legCache = new Map();
  const legOf = (j) => {
    let l = legCache.get(j);
    if (!l) {
      const [dep, arr, from, to, trainS, type, destS, k10, special, ltd, pc] = TT.legs[j];
      l = { dep, arr, from, to, train: S[trainS], type: TT.types[type], dest: S[destS] || '', km10: k10, special, ltd: !!ltd,
        lines: TT.pc[pc].map(([li, kk, kind]) => ({ line: core.lines[li], km: kk, tb: kind })) };
      legCache.set(j, l);
    }
    return l;
  };
  const dirCache = new Map();
  // one direction of one plan under one transfer table, in the shape the viewer reads
  const dirOf = (tab, prof, key) => {
    const id = `${tab}|${prof}|${key}`;
    if (!dirCache.has(id)) {
      const T = TT.tabs[tab];
      const o = T.prof[prof][key];
      const route = key === 'fwd' ? T.route : [...T.route].reverse();
      dirCache.set(id, { key, tab, prof, route, from: route[0], to: route[route.length - 1], D: o, cache: [] });
    }
    return dirCache.get(id);
  };
  const planOf = (dir, i) => {
    if (dir.cache[i]) return dir.cache[i];
    const T = TT.tabs[dir.tab];
    const p = dir.D.plans[i], dp = dir.D.deps[i];
    const legs = p.L.map(legOf);
    const trs = p.T.map((q, k) => {
      const t = TT.tr[q];
      const [req, f, missed] = t;
      const stdMin = t.length > 3 ? t[3] : req;
      const a = legs[k].arr, d = legs[k + 1].dep;
      return { st: legs[k].to, arr: a, dep: d, wait: d - a, req, buf: d - a - req, crit: !!(f & 1), delay: !!(f & 2),
        allnight: !!(f & 4), missed, late: p.late ? p.late[k] : null, lateNx: !!(p.lx && p.lx.includes(k)), stdMin, below: d - a < stdMin ? stdMin - (d - a) : 0 };
    });
    // the turn-backs of the plan, in the order this itinerary rides them, with its legs
    const tbs = T.tbs.map((t) => ({ ...t, legs: p.B[t.iid] })).sort((x, y) => x.legs[0] - y.legs[0]);
    const pl = { i, legs, trs, pieces: p.O, start: legs[0].dep, end: legs[legs.length - 1].arr, dur: dp[2], nTr: dp[3],
      night: dp[4], nCrit: dp[5], nDelay: dp[6], minCrit: dp[7], minBuf: dp[8], pareto: !!dp[9], nBelow: dp[10],
      tbs, route10: T.route10, ridden10: T.ridden10, nx: p.nx || null };
    dir.cache[i] = pl;
    return pl;
  };
  // the recommended itinerary of a plan (its recommended direction) under one table
  const recOf = (tab, prof) => {
    const d = dirOf(tab, prof, TT.tabs[tab].recDir);
    return { dir: d, plan: planOf(d, d.D.rec) };
  };
  return { TT, legOf, dirOf, planOf, recOf };
}

function renderPlans(D0, core, N, lineColor, XOf) {
  const root = $('#tb-plans');
  // D, X: the variant on screen (update() swaps them); the reader's choices (tab, prof, dirKey, departure) are kept
  let D = D0, X = XOf(D0);
  const dirOf = (...a) => X.dirOf(...a), legOf = (j) => X.legOf(j), recOf = (...a) => X.recOf(...a);
  // one set of the three plans per transfer-margin profile; the default (researched) table first
  const profsOf = (Dv, Xv) => (Dv.profiles || [{ id: 'std', zh: '稳妥', default: true }]).filter((p) => Xv.TT.tabs.ends.prof[p.id]);
  let profs = profsOf(D, X);
  const stdZh = profs[0].zh;
  const order = ['ends', 'ltd', 'community'];
  let F, cm;
  const facts = () => {
    F = { prof: {}, champArr: {}, cmArr: {}, cmKm10: X.TT.tabs.community.ridden10,
      w9: { ppOff: D.minfare.off, ppEnds: D.minfare.ends, flip: D.flips.ends } };
    for (const p of profs) {
      F.prof[p.id] = p;
      F.champArr[p.id] = D.champProf ? D.champProf[p.id].fwdArr : 0;
      F.cmArr[p.id] = recOf('community', p.id).plan.end;
    }
    cm = D.scen.find((x) => x.key === 'community');
  };
  facts();
  const W0 = D.meta.W[0], W1 = D.meta.W[1];
  const nightSt = new Set(core.night.st);
  let tab = 'ends', prof = profs[0], dirKey = X.TT.tabs[tab].recDir, map = null;
  const ltdName = (l) => l.train.replace(/^\S+ \((.*)\)$/, '$1');

  const view = createTimetable(root, {
    idp: 'tb', hl: 4, N, nightSt, lineColor, W0, W1, stdZh,
    ctrl: `<span class="seg" role="group" aria-label="选择方案">${order.map((k, i) => `<button type="button" id="tb-plan-${k}" data-k="${k}" aria-pressed="${i === 0}">${PLAN_LABEL[k]} <span class="muted-in">${km(X.TT.tabs[k].ridden10)} km</span></button>`).join('')}</span>` +
      dirSeg('tb', N, dirOf('ends', profs[0].id, 'fwd'), dirOf('ends', profs[0].id, 'rev')) + (profs.length > 1 ? profileSeg('tb-prof', profs) : '') + nightSeg('tb-nsw'),
    profDesc: profs.length > 1,
    nightDesc: true,
    mapId: 'map-tbplan', sideId: 'tb-plan-tbs', sideClass: 'tb-box',
    mapCaption: '粗线是路线，蓝色虚线是这一方案里坐的折返段。折返段只有几公里长，都在东京都心，所以地图先放大在这里；点「复位」看整条路线。',
    legendExtra: '<span><i class="tbm"></i>折返段（不计入路线）</span>',
    legsNote: '带「折返·去程」「折返·回程」的几程走在路线之外，左边有蓝色虚线；「需特急券」的那一程要另买特急券。',
    prof: () => prof,
    plan: (d, i) => X.planOf(d, i),
    depId: (d, x) => `tb-dep-${d.tab}-${d.key}-${hm(x[0]).replace(':', '')}`,
    durSub: (p) => `${km(p.ridden10)} km`,
    extraTiles: (p, tile) => {
      const tbSum = p.tbs.reduce((a, t) => a + t.rt10, 0);
      const ltd = p.legs.filter((l) => l.ltd);
      return tile('实际乘车', `${dn(km(p.ridden10))}<span class="u">km</span>`, `路线 ${km(p.route10)} + 折返 ${km(tbSum)}`) +
        tile('特急', ltd.length ? `${dn(String(ltd.length))}<span class="u">程</span>` : '<span class="u">不需要</span>',
          ltd.length ? ltd.map((l) => `${esc(ltdName(l))} ${hm(l.dep)}`).join('、') : '全程普通列车', ltd.length ? 'warn' : '');
    },
    rideSuffix: (s) => `${s.leg.ltd ? ' · 特急' : ''}${s.piece && s.piece.tb ? (s.piece.tb === 1 ? ' · 折返·去程' : ' · 折返·回程') : ''}`,
    // rest the cursor on the first turn-back ride
    restTime: (p) => {
      const first = p.legs.find((l) => l.lines.some((x) => x.tb));
      return first ? Math.round((first.dep + first.arr) / 2) : p.start;
    },
    onDir: (d) => {
      const T = X.TT.tabs[d.tab];
      map.setRoute(d.route);
      map.setExtras(T.tbs.map((t) => t.st));
      // the turn-backs are a few km long: open on the area that holds them (复位 shows the whole route)
      map.fitStations(T.tbs.flatMap((t) => t.st), 0.035);
    },
    noteExtra: (d) => noteExtra(d),
    side: (p) => sideHtml(p),
    onSelect: (p, d) => nightCmp(p, d, N, XOf, [W0, W1]),
  });
  map = new RailMap($('#map-tbplan'), core, {
    label: '所选方案的路线和折返段地图',
    legend: '<span><i></i>路线</span><span><i class="x"></i>折返段</span><span><i class="b"></i>其余线路</span>',
  });

  // ---------------------------------------------------------------- the board note: the direction, and why
  const arrTxt = (a) => `${dayZh(a)} ${hm(a)}`;
  function noteExtra(d) {
    const T = X.TT.tabs[d.tab];
    const other = dirOf(d.tab, d.prof, d.key === 'fwd' ? 'rev' : 'fwd');
    const first = (x) => Math.min(...x.D.deps.map((y) => y[1]));
    const parts = [];
    if (d.D.wait) {
      // every departure of this direction waits for the same limited express (the builder checked that it is the
      // first one of New Year's Day between these two stations) and arrives at the same time
      const l = legOf(d.D.wait[0]);
      const h = Math.round(d.D.wait[1] / 30) / 2;
      parts.push(`这个方向的每一班都要坐元旦 ${hm(l.dep)} 从 ${jp(N[l.from])} 开往 ${jp(N[l.to])} 的特急 ${esc(ltdName(l))}，它是元旦这一段的第一班特急；出发早的要在 ${jp(N[l.from])} 等它，最长约 ${h} 小时。所以不管几点出发，都是 ${arrTxt(d.D.deps[0][1])} 才到，这也是推荐反方向的原因。`);
    } else if (d.key !== T.recDir) {
      parts.push(`这种做法推荐反方向 ${jp(`${N[other.from]}→${N[other.to]}`)}：它最早 ${arrTxt(first(other))} 到达，这个方向最早 ${arrTxt(first(d))}。`);
    } else {
      // ☆ when every earliest plan of this direction needs an extra station; then also the arrival without it
      const fd = first(d);
      const eNx = d.D.deps.map((y, i) => [y, d.D.plans[i]]).filter(([y]) => y[1] === fd);
      let star = '';
      if (eNx.length && eNx.every(([, q]) => q && q.nx)) {
        star = ` ${STAR}`;
        const Ds = NIGHT.has && NIGHT.v === 'default' ? variantOf('turnback', 'strict') : null;
        const Xs = Ds ? XOf(Ds) : null;
        const Ts = Xs && Xs.TT.tabs[d.tab];
        if (Ts && Ts.prof[d.prof] && Ts.prof[d.prof][d.key] && Ts.prof[d.prof][d.key === 'fwd' ? 'rev' : 'fwd']) {
          const sF = first(Xs.dirOf(d.tab, d.prof, d.key)), sO = first(Xs.dirOf(d.tab, d.prof, d.key === 'fwd' ? 'rev' : 'fwd'));
          const st = nxSts(eNx.map(([, q]) => q.nx)).map((i) => jp(N[i])).join('、');
          star += `（不能在 ${st} 候车时 ${arrTxt(sF)}${sF < sO ? '，仍然早于反方向' : ''}）`;
        }
      }
      parts.push(`这种做法推荐这个方向：最早 ${arrTxt(fd)} 到达${star}，反方向 ${jp(`${N[other.from]}→${N[other.to]}`)} 最早 ${arrTxt(first(other))}。`);
    }
    if (d.tab === 'community') {
      const cf = dirOf('community', d.prof, 'fwd');
      const pub = cm.pub;
      // pub.ride / pub.planVer are absent in data built before 2026-12-11: the sentence then leaves them out
      parts.push(`这些都是本页按 2026–27 年时刻表重新排出的方案，不是 ${pub.year.join('–')} 年实乘的原始时刻` +
        (pub.ride ? `：实乘走的是 ${jp(`${pub.ride.from}→${pub.ride.to}`)}；` : '；') +
        `爱好者 Wiki 上 ${jp(`${N[cf.from]}→${N[cf.to]}`)} 方向的计划${Array.isArray(pub.planVer) ? `（${pub.planVer[0]}–${String(pub.planVer[1]).slice(2)} 年版）` : ''}是 ${pub.arr} 到达 ${jp(N[cf.to])}。`);
    }
    return parts.join('');
  }

  // ---------------------------------------------------------------- side box: the turn-backs of this itinerary
  const ruleZh = (r) => (r.startsWith('160-4') ? '第160条の4 第2項' : r === '160-2-1' ? '第160条の2 第1号' : r);
  function sideHtml(p) {
    const ltd = p.legs.filter((l) => l.ltd);
    return `<h5>这一方案里的折返</h5><ol>${p.tbs.map((t) => {
      const tms = t.legs.map((i) => `${hm(p.legs[i].dep)} ${esc(p.legs[i].train.replace(/^(\S+) \(.*\)$/, '$1'))}`).join('、');
      return `<li><b>${jp(t.name)}</b> 往返 ${km(t.rt10)} km<span class="muted">（${esc(ruleZh(t.rule))}）</span>${tms ? `<br><span class="tb-sub">${tms}</span>` : ''}</li>`;
    }).join('')}</ol>` + (ltd.length
      ? `<p>${ltd.map((l) => `${jp(N[l.from])} ${dayZh(l.dep)} ${hm(l.dep)} 的 ${esc(l.train.replace(/^\S+ \((.*)\)$/, '特急$1').replace(' ', ''))} 到 ${jp(N[l.to])}`).join('；')}：这一程要另买特急券，爱好者的记录里 東京–新宿 的特急费用大约 ${nf(D.fee)} 円（不是 JR 的官方报价）。</p>`
      : '<p>全程普通列车，车票之外不用再花钱。</p>') +
      `<p class="muted">最紧的换乘余量 ${p.minBuf} 分钟：有的换乘恰好卡在最少换乘时间上，晚点就可能接不上。接不上的后果见下表最右一栏。</p>`;
  }

  // ---------------------------------------------------------------- controls
  const show = (dep) => {
    $$('#tb-plans .plan-ctrl button[data-k]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.k === tab)));
    $('#tb-dir-fwd').setAttribute('aria-pressed', String(dirKey === 'fwd'));
    $('#tb-dir-rev').setAttribute('aria-pressed', String(dirKey === 'rev'));
    const d = dirOf(tab, prof.id, dirKey);
    view.setDir(d, dep == null ? -1 : d.D.deps.findIndex((x) => x[0] === dep));
  };
  // a plan opens on its recommended direction; switching the table keeps plan and direction
  root.querySelector('.plan-ctrl').addEventListener('click', (e) => {
    const b = e.target.closest('button[data-k]');
    if (b) { tab = b.dataset.k; dirKey = X.TT.tabs[tab].recDir; show(); }
  });
  $('#tb-dir-fwd').addEventListener('click', () => { dirKey = 'fwd'; show(); });
  $('#tb-dir-rev').addEventListener('click', () => { dirKey = 'rev'; show(); });
  const setProf = (id) => {
    prof = profs.find((x) => x.id === id) || profs[0];
    $$('#tb-prof button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.p === prof.id)));
    $('#tb-prof-desc').innerHTML = profileDesc(prof, F, 'w9');
    show();
  };
  if (profs.length > 1) {
    $('#tb-prof').addEventListener('click', (e) => { const b = e.target.closest('button[data-p]'); if (b) setProf(b.dataset.p); });
    $('#tb-prof-desc').innerHTML = profileDesc(prof, F, 'w9');
  }
  bindSwitch($('#tb-nsw'), $('#tb-nsw-desc'));
  show();
  return {
    // the overnight switch: same plan, direction, table and (if this variant has it) departure
    update(Dn) {
      const dep = view.plan ? view.plan.start : null;
      D = Dn; X = XOf(Dn);
      profs = profsOf(D, X);
      prof = profs.find((x) => x.id === prof.id) || profs[0];
      facts();
      $$('#tb-plans .plan-ctrl button[data-k] .muted-in').forEach((n) => { n.textContent = `${km(X.TT.tabs[n.parentElement.dataset.k].ridden10)} km`; });
      if (profs.length > 1) $('#tb-prof-desc').innerHTML = profileDesc(prof, F, 'w9');
      show(dep);
    },
  };
}

// The sentence under the station 9 viewer: the shown plan under both overnight variants (replaces the what-if of
// 2026-12-10).  p, d: the plan and direction on screen; the other variant's plan is the one with the same table,
// profile, direction and first departure.
function nightCmp(p, d, N, XOf, W) {
  const el = $('#tb-nightcmp');
  if (!el) return;
  const Dd = variantOf('turnback', 'default'), Ds = variantOf('turnback', 'strict');
  const find = (Dv) => {
    if (!Dv) return null;
    const Xv = XOf(Dv), T = Xv.TT.tabs[d.tab];
    if (!T || !T.prof[d.prof] || !T.prof[d.prof][d.key]) return null;
    const dv = Xv.dirOf(d.tab, d.prof, d.key);
    const i = dv.D.deps.findIndex((x) => x[0] === p.start);
    return i >= 0 ? Xv.planOf(dv, i) : null;
  };
  const onDef = !NIGHT.has || NIGHT.v === 'default';
  const pd = onDef ? p : find(Dd);
  const ps = !NIGHT.has ? null : onDef ? find(Ds) : p;
  const to = jp(N[d.to]);
  const arr = (x) => `${dayZh(x.end)} ${hm(x.end)}`;
  const gap = (m) => (m >= 60 ? `${Math.floor(m / 60)} 小时${m % 60 ? ` ${m % 60} 分` : ''}` : `${m} 分钟`);
  const how = (x) => {
    // what the default plan does at the extra station (and, for m = from, where it spends the night before)
    const u = x.nx.u[0];
    const lin = x.legs.find((l) => l.to === u[0] && l.arr === u[1]);
    const lout = x.legs.find((l) => l.from === u[0] && l.dep === u[2]);
    const tn = (l) => esc(l.train.replace(/^(\S+) \(.*\)$/, '$1'));
    const outTxt = lout ? `${hm(lout.dep)} 坐${lout.lines[0] ? ` ${esc(lout.lines[0].line)}` : ''} ${tn(lout)} 继续` : `${hm(u[2])} 继续`;
    if (x.nx.m === 'full') return `它整夜在 ${jp(N[u[0]])} 候车（${hm(u[1])}–${hm(u[2])}），${outTxt}`;
    let before = null;
    for (const t of x.trs) {
      if (t.st === u[0] || t.arr >= W[1] || t.dep <= W[0]) continue;
      const inW = Math.min(t.dep, W[1]) - Math.max(t.arr, W[0]);
      if (!before || inW > before.inW) before = { ...t, inW };
    }
    return `它夜里${before ? `在 ${jp(N[before.st])} 候车，` : ' '}${lin ? `${hm(lin.dep)} 坐 ${tn(lin)} 到 ${jp(N[u[0]])}（${hm(u[1])} 到），` : `${hm(u[1])} 到 ${jp(N[u[0]])}，`}` +
      `在 ${jp(N[u[0]])} 等到 ${hm(u[2])}（${u[2] - u[1]} 分钟，其中 ${u[3]} 分钟在夜间时段内），${outTxt}`;
  };
  const head = `12/31 ${hm(p.start)} 出发的这个方案`;
  let t = '';
  if (pd && pd.nx) {
    const sTxt = !NIGHT.has ? '' : ps
      ? `不能在 ${jp(N[pd.nx.u[0][0]])} 候车时，${ps.end === pd.end ? `同样 ${arr(ps)} 到达` : `${arr(ps)} 才到达，晚 ${gap(ps.end - pd.end)}`}`
      : `不能在 ${jp(N[pd.nx.u[0][0]])} 候车时，这个出发时刻坐不完`;
    t = onDef
      ? `${STAR} ${head}，按默认设定（可以在 ${jp(N[pd.nx.u[0][0]])} 候车）${arr(pd)} 到达 ${to}：${how(pd)}。${sTxt ? `${sTxt}。` : ''}`
      : `${head}，现在按「不可以」计算，${arr(ps)} 到达 ${to}。按本页默认的设定（可以在 ${jp(N[pd.nx.u[0][0]])} 候车），同一个出发时刻 ${arr(pd)} 到达${ps.end > pd.end ? `，早 ${gap(ps.end - pd.end)}` : ''}：${how(pd)}。`;
  } else if (pd && ps) {
    t = ps.end === pd.end
      ? `${head}不用在 JR 公布的 6 个夜间运行线区以外的车站候车：「拝島 夜间候车」选可以或不可以，都是 ${arr(pd)} 到达 ${to}。`
      : `${head}按默认设定 ${arr(pd)} 到达，按「不可以」${arr(ps)} 到达 ${to}。`;
  } else if (!pd && ps && NIGHT.has) {
    t = `${head}只在「不可以」下有：${arr(ps)} 到达 ${to}；按默认设定，这个出发时刻没有方案。`;
  }
  el.hidden = !t;
  el.innerHTML = t;
}

// ==================================================================== rescued example around 鶴見⇄横浜
function renderExample(D, core, N, lineColor) {
  const E = D.example;
  const tbOf = (pieces) => pieces.some((p) => p[2] === 1) ? 1 : pieces.some((p) => p[2] === 2) ? 2 : 0;
  const W = D.meta.W;
  $('#tb-ex-lead').innerHTML = `例子是 ${nf(E.fare)} 円档的第 1 名 ${jp(`${N[E.a]}–${N[E.b]}`)}（路线 ${km(E.route10)} km）。不折返时它排不进时刻表；按本页默认读法，${jp(`${N[E.from]}→${N[E.to]}`)} 方向有 ${E.n} 个可行首班。下面是其中一个方案：12/31 ${hm(E.dep)} 出发，${dayZh(E.arr)} ${hm(E.arr)} 到达，实际乘车 ${km(E.ridden10)} km。` +
    (E.nx ? `${STAR} 这个方案${nxNeed(E.nx, N, W)}；${thisSt([E.nx])}不在 JR 公布的 6 个夜间运行线区内，本页默认允许。` : '') +
    `<span class="tb-status found">${STATUS[E.status]}</span>`;
  const rows = E.legs.map((l, i) => {
    const [dep, arr, from, to, train, type, pieces, , , k10] = l;
    // the wait at an extra overnight station before this leg (E.nx)
    const prev = i > 0 ? E.legs[i - 1] : null;
    const u = E.nx && prev ? E.nx.u.find((x) => x[0] === prev[3] && x[1] === prev[1]) : null;
    const nxRow = u ? `<tr class="nightrow nxrow"><td colspan="8"><span class="nxs" aria-hidden="true">${STAR}</span> 在 ${jp(N[u[0]])} 候车 ${hm(u[1])}–${hm(u[2])}${E.nx.m === 'full' ? '（整夜）' : `，其中 ${u[3]} 分钟在夜间时段（${hm(W[0])}–${hm(W[1])}）内`}：这个车站不在 JR 公布的 6 个夜间运行线区内，本页默认允许</td></tr>` : '';
    const tb = tbOf(pieces);
    const tr = i > 0 ? E.trs[i - 1] : null;
    const lines = pieces.map(([li, kk, kind]) => `<span class="nb${kind ? ' tbp' : ''}"><span class="chip" style="background:${lineColor(core.lines[li])}"></span>${esc(core.lines[li])}</span>`).join('<span class="arr">→</span>');
    const badge = tb === 1 ? '<span class="badge tbo">折返·去程</span>' : tb === 2 ? '<span class="badge tbb">折返·回程</span>' : '';
    return `${nxRow}<tr class="leg${tb ? ' tbrow' : ''}"><td class="n t">${dn(hm(dep))}</td><td class="nowrap">${jp(N[from])}</td><td class="n t">${dn(hm(arr))}</td><td class="nowrap">${jp(N[to])}</td><td class="trn"><span class="no">${esc(train)}</span> ${TYPE_ZH[type] || esc(type)}${badge}</td><td class="lines">${lines}</td><td class="n">${km(k10)}</td><td class="n">${tr ? `${tr[0]}<span class="muted">/${tr[1]}</span>` : '—'}</td></tr>`;
  });
  $('#tb-ex-legs tbody').innerHTML = rows.join('');
  const tbs = E.tbs.map((t) => `${jp(t.name)} ${km(t.rt10)} km${E.essential.includes(t.name) ? '（少了它就坐不完）' : '（顺路，不是必需）'}`).join('、');
  $('#tb-ex-note').innerHTML = `这个方案坐了两段折返：${tbs}。关键的一段是 ${jp(E.focus)}（${esc(E.focusArt)}）：在 鶴見 坐京浜東北線到 横浜，在 横浜 换横須賀線，经过 鶴見 不停，一直坐到 武蔵小杉。`;
}

// ==================================================================== 5. three readings
function renderReadings(D) {
  const R = D.readings;
  const rows = [
    ['保守', '折返段的车站一个也不能在路线上（分岔站除外）', R.cons.ridden10, null, R.cons.pp, R.cons.flip],
    ['通行做法（本页默认）', '可以和路线重叠，但不能经过路线自己的起点或终点', R.ends.ridden10, R.ends.ltd10, R.ends.pp, R.ends.flip],
    ['最宽', '怎样都行，折返段可以碰到路线的起点或终点', R.wide.ridden10, R.wide.ltd10, R.wide.pp, R.wide.flip],
  ];
  $('#tb-readings tbody').innerHTML = rows.map(([n, d, r, l, pp, f], i) => `<tr${i === 1 ? ' class="sel"' : ''}><td class="nowrap"><b>${n}</b></td><td>${d}</td><td class="n">${km(r)}${l ? `<span class="muted"> / ${km(l)}</span>` : '<span class="muted"> / —</span>'}</td><td class="n">${pp}</td><td class="n">${f}</td></tr>`).join('');
}

// ==================================================================== transfer-margin profiles: scalar bindings
// cmArr_<profile>: arrival of the riders' 1049.6 km ride re-scheduled with that table; <profile>Zh: its Chinese name
function profBindings(D, X) {
  const o = {};
  for (const p of D.profiles || []) {
    o[`zh_${p.id}`] = p.zh;
    if (X.TT.tabs.community.prof[p.id]) o[`cmArr_${p.id}`] = hm(X.recOf('community', p.id).plan.end);
  }
  return o;
}
