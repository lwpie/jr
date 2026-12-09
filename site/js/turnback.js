// 第 9 站「折返特例」: the turn-back rules (第160条の2 / 第160条の4第2項), what they change, and rideable plans.
// Data: data/turnback.json (built by src/build_site_turnback.py). Every number of the station comes from it.
// If the file cannot be loaded, the station shows a plain-language fallback instead of numbers.
import { RailMap } from './map.js';
import { makeTimeline, profileSeg, profileDesc, belowTile, belowChip } from './plans.js';

const REDUCED = typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const pad = (n) => String(n).padStart(2, '0');
const hm = (t) => (t === 2880 ? '24:00' : `${pad(Math.floor((t % 1440) / 60))}:${pad(t % 60)}`);
const dayOf = (t) => (t === 2880 ? 1 : Math.floor(t / 1440));
const DAYS = ['12/31', '1/1', '1/2'];
const dt = (t) => `${DAYS[dayOf(t)]} ${hm(t)}`;
const dayZh = (t) => ['12/31', '元旦', '1/2'][dayOf(t)];
const km = (k10) => (k10 / 10).toFixed(1);
const nf = (n) => Number(n).toLocaleString('en-US');
const durZh = (m) => `${Math.floor(m / 60)} 小时 ${pad(m % 60)} 分`;
function esc(s) { return String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }
const dn = (s) => esc(s).replace(/[.,:]/g, (c) => `<span class="pt${c === ':' ? ' c' : ''}">${c}</span>`);
const jp = (s) => `<span class="jp">${esc(s)}</span>`;
const plain = (s) => String(s).replace(/\((.)\)/g, '');
const TYPE_ZH = {
  Local: '普通', Rapid: '快速', SpecialRapid: '特别快速', ChuoSpecialRapid: '中央特快', OmeSpecialRapid: '青梅特快',
  CommuterRapid: '通勤快速', CommuterSpecialRapid: '通勤特快', SemiExpress: '准急', Express: '急行', LimitedExpress: '特急',
};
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

let started = false;
let failTimer = 0;

// Plain-language fallback: the section never stays blank or "loading".
export function failTurnback(why) {
  const sec = $('#turnback');
  if (!sec || sec.classList.contains('tb-ok')) return;
  clearTimeout(failTimer);
  sec.classList.remove('tb-loading');
  sec.classList.add('tb-failed');
  $$('.tb-need').forEach((n) => { n.hidden = true; });
  $$('.tb-fail').forEach((n) => { n.hidden = false; });
  if (why) console.error('turnback station:', why);
}
// If nothing has started the station after a generous while (e.g. core.json failed), fall back.
if (typeof document !== 'undefined') failTimer = setTimeout(() => { if (!started) failTurnback('not started'); }, 30000);

export async function initTurnback(ctx) {
  started = true;
  clearTimeout(failTimer);
  const { core, lineColor } = ctx;
  let D;
  try {
    const ac = typeof AbortController === 'function' ? new AbortController() : null;
    const to = setTimeout(() => ac && ac.abort(), 20000);
    const res = await fetch('data/turnback.json', ac ? { signal: ac.signal } : undefined);
    clearTimeout(to);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    D = await res.json();
  } catch (e) {
    failTurnback(e);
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

function render(D, core, lineColor) {
  const N = core.st.name;
  const S = Object.fromEntries(D.scen.map((s) => [s.key, s]));
  const item = (key) => D.items.find((x) => x.key === key);
  const part = (it, i = 0) => it.parts[i][1];
  const lad = D.ladder.rows;
  const stuck = lad.filter((r) => r.st !== 'ok');
  const rescued = lad.filter((r) => r.st === 'tb');
  const G = D.groups;

  // ---------------------------------------------------------------- scalar bindings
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
    cmFwdN: S.community.dirs.fwd.n, cmRevN: S.community.dirs.rev.n,
    fee: nf(D.fee),
    flipEnds: D.flips.ends, flipCons: D.flips.cons, flipWide: D.flips.wide, flipUnion: D.flips.union,
    ppPairs: D.minfare.pairs, ppCov: D.minfare.covered, ppOff: D.minfare.off, ppEnds: D.minfare.ends,
    ppStill: D.minfare.still.length,
    earlierN: D.earlier.n, earlierMax: `${Math.floor(D.earlier.maxGain / 60)} 小时 ${D.earlier.maxGain % 60} 分`,
    champFwd: D.earlier.champFwd[1], champRev: D.earlier.champRev[1],
    okuN: D.top60.okuNeeded, top60: D.top60.n, okuMax: km(D.top60.okuMaxKm10),
    ver57: D.ver.instances, verPlans: nf(D.ver.enginePlans), verMut: `${D.ver.mutants[0]} / ${D.ver.mutants[1]}`,
    verPaths: nf(D.ver.paths607), verPathsAll: nf(D.ver.pathsAll), verRows: nf(D.ver.rows), verRef: nf(D.ver.refRows),
    verItins: D.ver.itins, verItinsPass: D.ver.itinsPass,
    boundNo: km(D.boundNo10), boundLtd: D.boundLtd10 ? km(D.boundLtd10) : '—',
    ...profBindings(D),
  };
  $$('[data-tb-quote]').forEach((n) => { n.textContent = D.quote; });
  $$('[data-tb]').forEach((n) => {
    const k = n.dataset.tb;
    if (!(k in V)) { console.warn('turnback: no value for', k); return; }
    n.textContent = V[k];
  });

  renderArticles(D, N);
  const diagram = setupDiagram();
  renderMap(D, core);
  renderCounts(D, N);
  renderLadder(D, N);
  renderBars(D, N);
  renderPlans(D, core, N, lineColor);
  renderExample(D, core, N, lineColor);
  renderReadings(D);
  renderWhatif(D, N);
  setupSwipeHints();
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
    const arrs = (x) => (x.arrs ? `到达 ${x.arrs.map((a) => (a === 2880 ? '元旦 24:00 整' : `元旦 ${hm(a)}`)).join('、')}` : `最早 元旦 ${hm(x.arr)} 到达`);
    const one = (k, x) => {
      const from = k === 'fwd' ? '北小金→馬橋' : '馬橋→北小金';
      if (!x.e0 && x.e0 !== 0) return `${from} ${x.n} 个首班`;
      return `${jp(from)} ${x.n} 个可行首班（12/31 ${hm(x.e0)}–${hm(x.e1)}），${arrs(x)}`;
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
      if (s.ltd) need += `要坐一程特急（${k === 'community' ? '实乘和本页重排的方案坐的都是' : '推荐方案坐的是'} ${jp(plain(N[s.ltd.from]))} ${hm(s.ltd.dep)} ${esc(s.ltd.train.replace(/^\S+ \((.*)\)$/, '特急$1').replace(' ', ''))} → ${jp(N[s.ltd.to])} ${hm(s.ltd.arr)}）。`;
      need += `${fmtDirs(s)}。`;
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
function unpackPlan(p, core) {
  const legs = p.legs.map(([dep, arr, from, to, train, type, pieces, ltd, special, k10]) => ({
    dep, arr, from, to, train, type, ltd: !!ltd, special, km10: k10,
    lines: pieces.map(([li, kk, kind]) => ({ line: core.lines[li], km: kk, tb: kind })),
  }));
  // a 5th element (only in the quicker tables) is the researched minimum of the change
  const trs = p.trs.map(([wait, req, fl, missed, stdMin = req], i) => ({
    st: legs[i].to, arr: legs[i].arr, dep: legs[i + 1].dep, wait, req, crit: !!(fl & 1), delay: !!(fl & 2), off: !!(fl & 4), missed,
    stdMin, below: wait < stdMin ? stdMin - wait : 0,
  }));
  return { ...p, legs, trs, start: p.dep, end: p.arr };
}

function renderPlans(D, core, N, lineColor) {
  const root = $('#tb-plans');
  // one set of the three plans per transfer-margin profile; the default (researched) table first
  const profs = (D.profiles || [{ id: 'std', zh: '稳妥', default: true }]).filter((p) => p.default || (D.profPlans && D.profPlans[p.id]));
  const byProf = {};
  for (const p of profs) byProf[p.id] = Object.fromEntries((p.default ? D.plans : D.profPlans[p.id]).map((x) => [x.key, unpackPlan(x, core)]));
  let prof = profs[0];
  let plans = byProf[prof.id];
  const stdZh = profs[0].zh;
  const F = { prof: {}, champArr: {}, cmArr: {}, cmKm10: plans.community.ridden10,
    w9: { ppOff: D.minfare.off, ppEnds: D.minfare.ends, flip: D.flips.ends } };
  for (const p of profs) {
    F.prof[p.id] = p;
    F.champArr[p.id] = D.champProf ? D.champProf[p.id].fwdArr : 0;
    F.cmArr[p.id] = byProf[p.id].community.arr;
  }
  const order = ['ends', 'ltd', 'community'];
  const W0 = D.meta.W[0], W1 = D.meta.W[1];
  const nightSt = new Set(core.night.st);
  root.innerHTML = `
    <div class="plan-ctrl"><span class="seg" role="group" aria-label="选择方案">${order.map((k, i) => `<button type="button" id="tb-plan-${k}" data-k="${k}" aria-pressed="${i === 0}">${PLAN_LABEL[k]} <span class="muted-in">${km(plans[k].ridden10)} km</span></button>`).join('')}</span>${profs.length > 1 ? profileSeg('tb-prof', profs) : ''}</div>
    ${profs.length > 1 ? '<div class="prof-desc" id="tb-prof-desc" aria-live="polite"></div>' : ''}
    <div class="board" id="tb-board"></div>
    <p class="board-note" id="tb-board-note"></p>
    <div class="ptiles" id="tb-tiles" aria-live="polite"></div>
    <figure class="ptl">
      <div class="ptl-head"><h4 class="ptl-title">两天的时间轴</h4><span class="ptl-hint">时间轴可以左右滑动</span></div>
      <div class="scroll-x ptl-box" id="tb-timeline"></div>
      <div class="ptl-ctrl">
        <label for="tb-scrub" class="sr-only">把时间拖到旅途中的某一刻</label>
        <input type="range" id="tb-scrub" min="0" max="1" step="1" value="0">
      </div>
      <p class="ptl-readout" id="tb-readout" aria-live="polite"></p>
      <figcaption class="ptl-legend"><span><i class="ride"></i>在车上，颜色是线路</span><span><i class="tbm"></i>折返段（不计入路线）</span><span><i class="wait"></i>换乘候车</span><span><i class="nt"></i>01:15–04:15 夜间</span><span>点时间轴或拖动滑块，看那一刻在哪里</span></figcaption>
    </figure>
    <div class="plan-grid">
      <figure style="margin:0">
        <div id="map-tbplan"></div>
        <figcaption>粗线是路线，蓝色虚线是这一方案里坐的折返段。折返段只有几公里长，都在东京都心，所以地图先放大在这里；点「复位」看整条路线。</figcaption>
      </figure>
      <div class="tb-box" id="tb-plan-tbs"></div>
    </div>
    <h4 class="plan-legs-title" id="tb-legs-title">逐段乘车表</h4>
    <p class="measure plan-legs-note">带「折返·去程」「折返·回程」的几程走在路线之外，左边有蓝色虚线；「需特急券」的那一程要另买特急券。<span class="narrow-only">表格比屏幕宽，可以左右滑动。</span></p>
    <div class="tbl-wrap"><table class="tbl tbl-plan" id="tb-legs">
      <thead><tr><th class="n">#</th><th class="n">发车</th><th>上车站</th><th class="n">到达</th><th>下车站</th><th>车次</th><th>线路</th><th class="n">km</th><th class="n">候车/最少</th><th>错过这班会怎样</th></tr></thead>
      <tbody></tbody>
    </table></div>`;

  const map = new RailMap($('#map-tbplan'), core, {
    label: '所选方案的路线和折返段地图',
    legend: '<span><i></i>路线</span><span><i class="x"></i>折返段</span><span><i class="b"></i>其余线路</span>',
  });
  let plan = null;
  const scrub = $('#tb-scrub');
  // one place moves the time cursor: a click on the timeline, the slider (keyboard), or a new plan
  const setTime = (t, fromInput) => {
    const tt = Math.max(plan.start, Math.min(plan.end, Math.round(t)));
    if (!fromInput) scrub.value = tt;
    const txt = readout(tt);
    scrub.setAttribute('aria-valuetext', txt);
    $('#tb-readout').textContent = txt;
    tl.cursor(tt);
  };
  const tl = makeTimeline($('#tb-timeline'), { W0, W1, lineColor, name: (i) => N[i], onPick: (t) => setTime(t) });
  scrub.addEventListener('input', () => setTime(+scrub.value, true));
  const readout = (t) => {
    const L = plan.legs;
    if (t <= L[0].dep) return `${dt(t)} · 从 ${N[L[0].from]} 进站`;
    if (t >= plan.end) return `${dt(t)} · 到达 ${N[L[L.length - 1].to]}，出站`;
    for (let i = 0; i < L.length; i++) {
      const l = L[i];
      if (t < l.dep) return `${dt(t)} · 在 ${N[l.from]} ${t >= W0 && t < W1 ? '站内过夜' : '候车'}，${hm(l.dep)} 坐 ${l.train} 出发${l.lines.some((x) => x.tb) ? '（折返段）' : ''}`;
      if (t <= l.arr) {
        const o = l.lines.some((x) => x.tb === 1), bk = l.lines.some((x) => x.tb === 2);
        const tb = o && bk ? ' · 折返·回程，接着是下一段的去程' : o ? ' · 折返·去程' : bk ? ' · 折返·回程' : '';
        return `${dt(t)} · ${l.train}${l.ltd ? '（特急）' : ''} ${N[l.from]}→${N[l.to]}${tb}`;
      }
    }
    return '';
  };

  const renderBoard = () => {
    const p = plan;
    const groups = new Map();
    p.board.forEach((d, i) => { if (!groups.has(d[1])) groups.set(d[1], []); groups.get(d[1]).push(i); });
    const arrs = [...groups.keys()].sort((a, b) => a - b);
    $('#tb-board').innerHTML = `<div class="board-head"><span class="bt">首班出发</span><span class="bs">${jp(N[p.from])} 发 · 共 ${p.board.length} 班可行 · 按到达时间分组</span></div>` +
      `<div class="board-body">` + arrs.map((a) => {
        const items = groups.get(a);
        const ltds = [...new Set(items.map((i) => p.board[i][3]).filter(Boolean))];
        const ltdTxt = ltds.length === 1 ? `<span class="bn">特急 ${esc(ltds[0].replace(/^\S+ \((.*?)\) (\S+) (\S+)$/, '$1 $3'))}</span>` : '';
        return `<div class="bgrp"><div class="bh"><span>${dayZh(a)}</span> <span class="d">${dn(hm(a))}</span> <span>到</span><span class="bn">${items.length} 班</span>${ltdTxt}</div><div class="bchips">` +
          items.map((i) => `<span class="chipd${i === p.rec ? ' on' : ''}"><span class="d">${dn(hm(p.board[i][0]))}</span>${i === p.rec ? '<span class="tag rec">下面展开的方案</span>' : ''}</span>`).join('') + '</div></div>';
      }).join('') + '</div>';
    const o = p.other;
    const dirName = (k) => (k === 'fwd' ? '北小金→馬橋' : '馬橋→北小金');
    const oArr = o.arrs.map((a) => (a === 2880 ? '元旦 24:00 整' : `元旦 ${hm(a)}`)).join('、');
    $('#tb-board-note').innerHTML = `这里只列出时刻，下面展开的是标出的那一班（12/31 ${hm(p.board[p.rec][0])} 出发）。反方向 ${jp(dirName(o.dir))} 有 ${o.n} 个可行首班（12/31 ${hm(o.e0)}–${hm(o.e1)}），到达 ${oArr}${o.arrs.length === 1 && o.arrs[0] === 2880 ? '，到得很晚，所以推荐这个方向' : ''}。` +
      (p.key === 'community' ? `这是本页按 2026–27 年时刻表重新排出的方案，不是 ${D.scen.find((x) => x.key === 'community').pub.year.join('–')} 年实乘的原始时刻：实乘 ${D.scen.find((x) => x.key === 'community').pub.arr} 到达 馬橋，这里是 ${hm(p.end)}。` : '');
  };
  const tile = (k, v, sub, cls = '') => `<div class="pt-tile ${cls}"><span class="k">${k}</span><span class="v">${v}</span><span class="sub">${sub}</span></div>`;
  const renderTiles = () => {
    const p = plan;
    const tbSum = p.tbs.reduce((a, t) => a + t.rt10, 0);
    const ltd = p.legs.filter((l) => l.ltd);
    $('#tb-tiles').innerHTML =
      tile('出发', dn(hm(p.start)), `12/31 ${jp(N[p.from])}`) +
      tile('到达', dn(hm(p.end)), `${dayZh(p.end)} ${jp(N[p.to])}`, 'red') +
      tile('实际乘车', `${dn(km(p.ridden10))}<span class="u">km</span>`, `路线 ${km(p.route10)} + 折返 ${km(tbSum)}`) +
      tile('换乘次数', `${dn(String(p.nTr))}<span class="u">次</span>`, `${p.legs.length} 趟列车；全程 ${durZh(p.dur)}`) +
      tile('过夜车站', p.night >= 0 ? jp(N[p.night]) : '—', p.night >= 0 && nightSt.has(p.night) ? '在官方通宵线区上' : '01:15–04:15 在站内等车') +
      tile('特急', ltd.length ? `${dn(String(ltd.length))}<span class="u">程</span>` : '<span class="u">不需要</span>', ltd.length ? ltd.map((l) => `${esc(l.train.replace(/^\S+ \((.*)\)$/, '$1'))} ${hm(l.dep)}`).join('、') : '全程普通列车', ltd.length ? 'warn' : '') +
      (prof.default ? '' : belowTile(p.trs, N, tile, stdZh));
    $('#tb-tiles').classList.toggle('n7', !prof.default);
  };
  const renderTbs = () => {
    const p = plan;
    const ltd = p.legs.filter((l) => l.ltd);
    const legsOf = (t) => t.legs || [];
    $('#tb-plan-tbs').innerHTML = `<h4>这一方案里的折返</h4><ol>${p.tbs.map((t) => {
      const ix = legsOf(t);
      const tms = ix.map((i) => `${hm(p.legs[i].dep)} ${esc(p.legs[i].train.replace(/^(\S+) \(.*\)$/, '$1'))}`).join('、');
      return `<li><b>${jp(t.name)}</b> 往返 ${km(t.rt10)} km<span class="muted">（${esc(t.rule.startsWith('160-4') ? '第160条の4 第2項' : t.rule === '160-2-1' ? '第160条の2 第1号' : t.rule)}）</span>${tms ? `<br><span class="tb-sub">${tms}</span>` : ''}</li>`;
    }).join('')}</ol>` + (ltd.length
      ? `<p>${ltd.map((l) => `${jp(N[l.from])} ${hm(l.dep)} 的 ${esc(l.train.replace(/^\S+ \((.*)\)$/, '特急$1').replace(' ', ''))} 到 ${jp(N[l.to])}`).join('；')}：这一程要另买特急券，爱好者的记录里 東京–新宿 的特急费用大约 ${nf(D.fee)} 円（不是 JR 的官方报价）。</p>`
      : '<p>全程普通列车，车票之外不用再花钱。</p>') +
      `<p class="muted">最紧的换乘余量 ${p.minBuf} 分钟：有的换乘恰好卡在最少换乘时间上，晚点就可能接不上。接不上的后果见下表最右一栏。</p>`;
  };
  const missText = (t) => {
    if (t.crit) return '<span class="miss bad">之后无法完成</span>';
    if (t.delay && t.missed >= 0) return `<span class="miss warn">到达推迟到 <span class="nb">${dt(t.missed)}</span><span class="nb">（+${t.missed - plan.end} 分）</span></span>`;
    return '<span class="miss ok">改乘下一班，到达时间不变</span>';
  };
  const renderLegs = () => {
    const p = plan;
    const rows = [];
    let day = 0;
    p.legs.forEach((l, i) => {
      const tr = i > 0 ? p.trs[i - 1] : null;
      if (tr && tr.arr < W1 && tr.dep > W0) {
        rows.push(`<tr class="nightrow"><td></td><td colspan="9">夜间在 ${jp(N[tr.st])} 候车 ${Math.floor(tr.wait / 60) ? `${Math.floor(tr.wait / 60)} 小时 ` : ''}${tr.wait % 60} 分（${hm(tr.arr)}–${hm(tr.dep)}）${nightSt.has(tr.st) ? '，车站在官方通宵线区上' : ''}</td></tr>`);
      }
      if (dayOf(l.dep) > day) { day = dayOf(l.dep); rows.push('<tr class="dayrow"><td colspan="10"><span>2027 年 1 月 1 日（元旦）</span></td></tr>'); }
      const out = l.lines.some((x) => x.tb === 1), back = l.lines.some((x) => x.tb === 2);
      const badges = (out ? '<span class="badge tbo">折返·去程</span>' : '') + (back ? '<span class="badge tbb">折返·回程</span>' : '') +
        (l.ltd ? '<span class="badge ltd">需特急券</span>' : '') + (l.special === 1 ? '<span class="badge sp">加开列车</span>' : '');
      const lines = l.lines.map((x) => `<span class="nb${x.tb ? ' tbp' : ''}"><span class="chip" style="background:${lineColor(x.line)}"></span>${esc(x.line)}${x.tb ? ` <small>${km(x.km)} 折返</small>` : ''}</span>`).join('<span class="arr">→</span>');
      const arrDay = dayOf(l.arr) > dayOf(l.dep) ? '<span class="dd">1/1</span>' : '';
      rows.push(`<tr class="leg${out || back ? ' tbrow' : ''}${tr && tr.crit ? ' crit' : ''}${tr && tr.below ? ' below' : ''}"><td class="n">${i + 1}</td><td class="n t">${dn(hm(l.dep))}</td><td class="nowrap">${jp(N[l.from])}</td><td class="n t">${arrDay}${dn(hm(l.arr))}</td><td class="nowrap">${jp(N[l.to])}</td>` +
        `<td class="trn"><span class="no">${esc(l.train)}</span> ${TYPE_ZH[l.type] || esc(l.type)}${badges}</td><td class="lines">${lines}</td><td class="n">${km(l.km10)}</td>` +
        `<td class="n">${tr ? `${tr.wait}<span class="muted">/${tr.req}</span>${belowChip(tr, stdZh)}` : '<span class="muted">起点</span>'}</td><td class="mx">${tr ? missText(tr) : '<span class="muted">—</span>'}</td></tr>`);
    });
    $('#tb-legs tbody').innerHTML = rows.join('');
    $('#tb-legs-title').textContent = `逐段乘车表：12/31 ${hm(p.start)} ${N[p.from]} 出发，${p.legs.length} 趟列车，合计 ${km(p.legs.reduce((a, l) => a + l.km10, 0))} km`;
  };
  const select = (k) => {
    plan = plans[k];
    $$('#tb-plans .plan-ctrl button[data-k]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.k === k)));
    renderBoard(); renderTiles(); renderTbs(); renderLegs();
    tl.draw(plan, null);
    // rest the cursor on the first turn-back ride
    const first = plan.legs.find((l) => l.lines.some((x) => x.tb));
    const t0 = first ? Math.round((first.dep + first.arr) / 2) : plan.start;
    scrub.min = plan.start; scrub.max = plan.end;
    setTime(t0);
    map.setRoute(plan.route);
    map.setExtras(plan.tbs.map((t) => t.st));
    // the turn-backs are a few km long: open on the area that holds them (复位 shows the whole route)
    map.fitStations(plan.tbs.flatMap((t) => t.st), 0.035);
  };
  root.querySelector('.plan-ctrl').addEventListener('click', (e) => { const b = e.target.closest('button[data-k]'); if (b) select(b.dataset.k); });
  // switching the profile keeps the chosen plan tab and shows that profile's recommended departure
  const setProf = (id) => {
    prof = profs.find((x) => x.id === id) || profs[0];
    plans = byProf[prof.id];
    $$('#tb-prof button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.p === prof.id)));
    $('#tb-prof-desc').innerHTML = profileDesc(prof, F, 'w9');
    select(plan ? plan.key : 'ends');
  };
  if (profs.length > 1) {
    $('#tb-prof').addEventListener('click', (e) => { const b = e.target.closest('button[data-p]'); if (b) setProf(b.dataset.p); });
    $('#tb-prof-desc').innerHTML = profileDesc(prof, F, 'w9');
  }
  select('ends');
}

// ==================================================================== rescued example around 鶴見⇄横浜
function renderExample(D, core, N, lineColor) {
  const E = D.example;
  const tbOf = (pieces) => pieces.some((p) => p[2] === 1) ? 1 : pieces.some((p) => p[2] === 2) ? 2 : 0;
  $('#tb-ex-lead').innerHTML = `例子是 ${nf(E.fare)} 円档的第 1 名 ${jp(`${N[E.a]}–${N[E.b]}`)}（路线 ${km(E.route10)} km）。不折返时它排不进时刻表；按本页默认读法，${jp(`${N[E.from]}→${N[E.to]}`)} 方向有 ${E.n} 个可行首班。下面是其中一个方案：12/31 ${hm(E.dep)} 出发，${dayZh(E.arr)} ${hm(E.arr)} 到达，实际乘车 ${km(E.ridden10)} km。` +
    `<span class="tb-status found">${STATUS[E.status]}</span>`;
  const rows = E.legs.map((l, i) => {
    const [dep, arr, from, to, train, type, pieces, , , k10] = l;
    const tb = tbOf(pieces);
    const tr = i > 0 ? E.trs[i - 1] : null;
    const lines = pieces.map(([li, kk, kind]) => `<span class="nb${kind ? ' tbp' : ''}"><span class="chip" style="background:${lineColor(core.lines[li])}"></span>${esc(core.lines[li])}</span>`).join('<span class="arr">→</span>');
    const badge = tb === 1 ? '<span class="badge tbo">折返·去程</span>' : tb === 2 ? '<span class="badge tbb">折返·回程</span>' : '';
    return `<tr class="leg${tb ? ' tbrow' : ''}"><td class="n t">${dn(hm(dep))}</td><td class="nowrap">${jp(N[from])}</td><td class="n t">${dn(hm(arr))}</td><td class="nowrap">${jp(N[to])}</td><td class="trn"><span class="no">${esc(train)}</span> ${TYPE_ZH[type] || esc(type)}${badge}</td><td class="lines">${lines}</td><td class="n">${km(k10)}</td><td class="n">${tr ? `${tr[0]}<span class="muted">/${tr[1]}</span>` : '—'}</td></tr>`;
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
function profBindings(D) {
  const o = {};
  for (const p of D.profiles || []) {
    o[`zh_${p.id}`] = p.zh;
    const list = p.default ? D.plans : (D.profPlans || {})[p.id];
    const cm = list && list.find((x) => x.key === 'community');
    if (cm) o[`cmArr_${p.id}`] = hm(cm.arr);
  }
  return o;
}

// ==================================================================== what-if 拝島 (window ending at 04:10)
function renderWhatif(D, N) {
  const el = $('#tb-whatif');
  const W = D.whatif;
  if (!el || !W || !D.profiles) return;
  const ends = D.plans.find((x) => x.key === 'ends'), ltd = D.plans.find((x) => x.key === 'ltd');
  const rows = D.profiles.map((p) => {
    const [, arr, main] = W.rows[p.id];
    return `「${esc(p.zh)}」${hm(arr)}${arr === main ? '（不变）' : `（而不是 ${hm(main)}）`}`;
  }).join('，');
  const dep0 = W.rows[D.profiles[0].id][0];
  el.innerHTML = `<b>假如夜间时段到 ${hm(W.wEnd)} 就结束</b>（本页按 ${hm(W.wEndMain)} 算）：元旦的新年列车 ${esc(W.train)} ${jp(N[W.from])} ${hm(W.dep)} 开、${hm(W.arr)} 到 ${jp(N[W.to])}，正好在夜间时段结束时到达，` +
    `可以在 ${jp(N[W.to])} 等 ${W.wait} 分钟，接 ${hm(W.next)} 的八高線。这样，${km(ends.ridden10)} km 和 ${km(ltd.ridden10)} km 两个方案从 ${jp(N[ends.from])} 12/31 ${hm(dep0)} 出发，到达 ${jp(N[ends.to])} 是：${rows}。` +
    `不过 ${jp(N[W.to])} 不在 JR 公布的整夜运行线区里，夜里能不能在站内等车没有保证，所以本页不算这种走法。`;
}
