// Page logic for 東京最長大回り. Loads data/core.json and wires every figure.
import { RailMap } from './map.js';
import { DPDemo, runFrontierDP } from './dpdemo.js';
import { initPlans } from './plans.js';
import { initTurnback, failTurnback } from './turnback.js';
import { NIGHT, getJSON, loadStrict, enableNight, renderNightNotes } from './night.js';

document.documentElement.classList.remove('no-js');   // F2: the CSS hides the bound placeholders without scripts
const REDUCED = matchMedia('(prefers-reduced-motion: reduce)').matches;
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const km = (t10) => (t10 / 10).toFixed(1);
const nf = (n) => n.toLocaleString('en-US');
function cjk(n) {
  if (n >= 1e8) return [(n / 1e8).toFixed(1), '亿'];
  if (n >= 1e4) return [String(Math.round(n / 1e4)), '万'];
  return [String(n), ''];
}
// The dot-matrix face gives "." and "," a full digit cell; .pt pulls the next digit back in.
const dn = (s) => String(s).replace(/[.,]/g, (c) => `<span class="pt">${c}</span>`);
function esc(s) { return String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }

function setupNav() {
  const links = $$('.navline a');
  const map = new Map(links.map((a) => [a.getAttribute('href').slice(1), a]));
  const secs = [...map.keys()].map((id) => document.getElementById(id)).filter(Boolean);
  let current = null;
  const update = () => {
    const y = window.innerHeight * 0.3;
    let cur = null;
    for (const s of secs) if (s.getBoundingClientRect().top <= y) cur = s.id;
    if (cur === current) return;
    current = cur;
    links.forEach((a) => a.removeAttribute('aria-current'));
    if (cur) {
      const a = map.get(cur);
      a.setAttribute('aria-current', 'true');
      const nav = $('.navline');
      const r = a.getBoundingClientRect(), nr = nav.getBoundingClientRect();
      if (r.left < nr.left || r.right > nr.right) nav.scrollLeft += (r.left - nr.left) - nr.width / 2 + r.width / 2;
    }
  };
  let raf = 0;
  addEventListener('scroll', () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; update(); }); }, { passive: true });
  update();
}

async function main() {
  setupNav();
  let core;
  try {
    core = await getJSON('data/core.json', 30000);   // aborted only after 30 s without any byte arriving
  } catch (e) {
    console.error('core.json failed to load', e);
    failTurnback('core.json failed to load');
    return;
  }
  // The fare database tags a few names with a one-letter line suffix, e.g. 橋本(横). Readers see the plain name.
  core.st.name = core.st.name.map((n) => n.replace(/\(.\)$/, ''));
  const N = core.st.name;
  const name = (i) => N[i];
  const segOf = new Map();
  core.seg.forEach((s, k) => { segOf.set(s[0] * 1000 + s[1], k); segOf.set(s[1] * 1000 + s[0], k); });
  const lineColor = (ln) => core.lineColors[ln] || core.lineColors[ln.replace(/\(.*\)$/, '')] || '#A8A39D';

  const champ = core.champion;
  const mf = core.minfare;
  const st = core.stats;
  const L = core.ladder.filter((r) => r.frontier && r.route);
  const lad = (fare) => L.find((r) => r.ticket === fare);
  const ep = (r) => `${name(r.a)}–${name(r.b)}`;

  // ---------- route helpers ----------
  const routeSegs = (r) => {
    const out = [];
    for (let i = 1; i < r.st.length; i++) out.push(segOf.get(r.st[i - 1] * 1000 + r.st[i]));
    return out;
  };
  const legsOf = (r) => {
    const legs = [];
    let cum = 0;
    for (let i = 1; i < r.st.length; i++) {
      const s = core.seg[segOf.get(r.st[i - 1] * 1000 + r.st[i])];
      const ln = core.lines[s[3]];
      const last = legs[legs.length - 1];
      if (last && last.line === ln) { last.to = r.st[i]; last.km += s[2]; }
      else legs.push({ from: r.st[i - 1], to: r.st[i], line: ln, km: s[2] });
    }
    for (const l of legs) { cum += l.km; l.cum = cum; }
    return legs;
  };
  const champSegs = new Set(routeSegs(champ));
  const diffNote = (r) => {
    if (r.id === champ.id) return '第 1 名';
    if (r.a !== champ.a || r.b !== champ.b) return `起终点不同，短 ${km(champ.t - r.t)} km`;
    const mine = new Set(routeSegs(r));
    const linesOf = (set) => new Set([...set].map((k) => core.lines[core.seg[k][3]]));
    const lc = linesOf(champSegs), lr = linesOf(mine);
    const dropped = [...lc].filter((x) => !lr.has(x)), added = [...lr].filter((x) => !lc.has(x));
    const changed = new Map();
    for (const k of champSegs) if (!mine.has(k)) { const ln = core.lines[core.seg[k][3]]; changed.set(ln, (changed.get(ln) || 0) + core.seg[k][2]); }
    for (const k of mine) if (!champSegs.has(k)) { const ln = core.lines[core.seg[k][3]]; changed.set(ln, (changed.get(ln) || 0) + core.seg[k][2]); }
    const parts = [`短 ${km(champ.t - r.t)} km`];
    if (dropped.length) parts.push('不走 ' + dropped.join('、'));
    if (added.length) parts.push('改用 ' + added.join('、'));
    if (!dropped.length && !added.length) {
      const top = [...changed.entries()].sort((x, y) => y[1] - x[1]).slice(0, 2).map((x) => x[0]);
      parts.push(top.length ? `${top.join('、')} 一带换了走法` : '同样的区间，换了方向');
    }
    return parts.join('；');
  };

  // ---------- bindings ----------
  const champDist = champ.d;
  const nfm = champ.st.length;
  const [pcBig, pcU] = cjk(mf.champion_pair_count);
  const [acBig, acU] = cjk(mf.all_pairs_count);
  const l1 = lad(200), l2 = lad(210), l3 = lad(260), lmax = L[L.length - 1];
  const kmAt = (r, station) => {
    let c = 0;
    for (let i = 1; i < r.st.length; i++) {
      c += core.seg[segOf.get(r.st[i - 1] * 1000 + r.st[i])][2];
      if (r.st[i] === station) return c;
    }
    return null;
  };
  const shinmatsudo = N.indexOf('新松戸');
  const lobe1 = kmAt(champ, shinmatsudo);
  const miniRes = runFrontierDP(core.mini);
  const miniPath = (() => {
    const { nodes, edges, s, t } = core.mini;
    const adj = new Map();
    edges.forEach(([a, b], k) => { if (miniRes.bestMask & (1 << k)) { (adj.get(a) || adj.set(a, []).get(a)).push(b); (adj.get(b) || adj.set(b, []).get(b)).push(a); } });
    const p = [s]; let prev = -1, cur = s;
    while (cur !== t) { const nx = adj.get(cur).find((v) => v !== prev); prev = cur; cur = nx; p.push(cur); }
    return p.map((v) => `<span class="nb">${esc(nodes[v])}</span>`).join(' → ');
  })();
  const mergeSteps = miniRes.steps.filter((x) => x.preMerge > x.states.length).map((x) => x.k);
  // steps at which merging has already saved something (fewer states than unmerged choices)
  const fewerSteps = miniRes.steps.filter((x) => x.k > 0 && x.raw > x.states.length).map((x) => x.k);
  const fewerTxt = fewerSteps.length && fewerSteps[fewerSteps.length - 1] - fewerSteps[0] + 1 === fewerSteps.length
    ? `；从第 ${fewerSteps[0]} 步到第 ${fewerSteps[fewerSteps.length - 1]} 步，合并后要记的状态一直比不合并时少` : '';
  const pow = Math.pow(2, st.n_chains);
  const e = Math.floor(Math.log10(pow));
  const sup = (n) => String(n).split('').map((d) => '⁰¹²³⁴⁵⁶⁷⁸⁹'[+d]).join('');
  const V = {
    fare: mf.ticket, ic: mf.ic,
    champKm: km(champ.t), champA: name(champ.a), champB: name(champ.b), champDist: km(champDist),
    champStations: nfm, mPerYen: nf(Math.round(champ.t * 100 / mf.ticket)),
    pairCount: pcBig + ' ' + pcU, pairCountExact: nf(mf.champion_pair_count),
    pairCountBig: pcBig, pairCountUnit: pcU + ' 条', allCountBig: acBig, allCountUnit: acU + ' 条',
    allCountExact: nf(mf.all_pairs_count), nPairsMin: mf.n_pairs, nPairs: nf(st.n_pairs),
    nStations: st.n_stations, nSegs: st.n_segments, totalKm: km(st.total_km10),
    nJ: st.n_junctions, nEnd: st.n_deadends, nNodes: st.n_jnodes, nChains: st.n_chains, nCycles: st.n_cycles,
    runnerKm: km(core.top[1].t), runnerGap: km(champ.t - core.top[1].t),
    within1: mf.within?.['10']?.n_routes ?? 2, within5: mf.within?.['50']?.n_routes ?? 11, within20: mf.within?.['200']?.n_routes ?? 813,
    pow2: `${(pow / Math.pow(10, e)).toFixed(1)}×10${sup(e)}`,
    p2min: (st.timings.p2_solver / 60).toFixed(1), p3q: nf(st.timings.p3_queries), p3s: Math.max(1, Math.round(st.timings.p3_total)),
    mismatch: st.timings.p2_p3_mismatches,
    miniBest: km(miniRes.best), miniCount: miniRes.count,
    miniMerge: mergeSteps.length ? `在 ${miniRes.steps.length - 1} 步里的 ${mergeSteps.length} 步发生${fewerTxt}。最多的时候，不合并要记 ${Math.max(...miniRes.steps.map((x) => x.raw))} 种选法，合并后只要记 ${Math.max(...miniRes.steps.map((x) => x.states.length))} 个状态` : '一次也没有发生',
    lobe1: lobe1 != null ? km(lobe1) : '—', lobe2: lobe1 != null ? km(champ.t - lobe1) : '—',
    l1fare: l1.ticket, l1diff: l1.ticket - mf.ticket, l1km: km(l1.best10), l1ep: ep(l1.route), l1second: l1.second10 ? km(l1.second10) : '—',
    l2fare: l2.ticket, l2km: km(l2.best10), l2ep: ep(l2.route), l2second: l2.second10 ? km(l2.second10) : '—',
    l3km: km(l3.best10), l3second: l3.second10 ? km(l3.second10) : '—',
    lmaxFare: lmax.ticket, lmaxKm: km(lmax.best10), lmaxEp: ep(lmax.route),
    generated: core.meta.generated_at,
  };
  // N11: station 5 cross-check figures from tests/xval/RUN_LOG.txt (core.stats.xval); hidden when absent
  const xv = st.xval;
  if (xv) {
    Object.assign(V, {
      xvFrontier: xv.maxFrontier, xvThreads: xv.perfThreads, xvPerfQ: nf(xv.perfQueries), xvMs: xv.msPerQuery.toFixed(2),
      xvSgQ: nf(xv.stationGraphQueries), xvGraphs: nf(xv.randGraphs), xvChecks: nf(xv.randChecks), xvIlp: nf(xv.ilpQueries),
      xvHighsN: xv.highsModels, xvHighsBad: xv.highsWrong, xvRelabel: xv.relabel,
    });
  } else document.querySelectorAll('.xv-need').forEach((n) => { n.hidden = true; });
  // station 2: can the longest routes be ridden on one ordinary day? (core.oneday, src/oneday.py)
  Object.assign(V, onedayBind(core.oneday, N, km));
  // the stations where a night train stops (core.night.st) and those the night trains pass (sections[].pass)
  const passNames = [...new Set(core.night.sections.flatMap((s) => s.pass || []))].map((i) => N[i]);
  V.nNightSt = core.night.st.length;
  V.nightPassTxt = passNames.length ? `（区间内的 ${passNames.join('、')} 夜间列车不停）` : '';
  $$('[data-bind]').forEach((n) => {
    const k = n.dataset.bind;
    if (!(k in V)) return;
    if (n.closest('.stat .v, .bigcount, .numrow .v')) n.innerHTML = dn(esc(V[k]));
    else n.textContent = V[k];
  });
  $$('[data-bind="miniRoute"]').forEach((n) => { n.innerHTML = miniPath; });
  renderModel(core);

  // ---------- hero map ----------
  const legendOf = (what) => `<span><i></i>${what}</span><span><i class="b"></i>幹線</span><span><i class="c"></i>地方交通線</span>`;
  const legendRoute = legendOf('最长路线');
  const hero = new RailMap($('#map-hero'), core, { playable: true, label: `${name(champ.a)} 到 ${name(champ.b)} 的最长路线地图，全长 ${km(champ.t)} 公里`, legend: legendRoute });
  hero.setRoute(champ.st, { animate: false });
  hero.fitRoute();

  // ---------- night ----------
  $('#night-list').innerHTML = core.night.sections.map((s) =>
    `<li><span class="sw" aria-hidden="true"></span><span>${esc(s.label)}<span class="muted nb len">${km(s.km10)} km</span>` +
    `${s.pass && s.pass.length ? `<span class="muted nl-pass">区间内的 ${s.pass.map((i) => `<span class="jp">${esc(N[i])}</span>`).join('、')} 夜间列车不停</span>` : ''}</span>` +
    `<span class="w">${esc(s.window.replace('-', '–'))}</span></li>`).join('');
  const nightMap = new RailMap($('#map-night'), core, { label: '跨年夜整夜运行的 6 个线区和最长路线', legend: '<span><i class="n"></i>跨年夜整夜有车</span><span><i></i>最长路线</span><span><i class="b"></i>其余线路</span>' });
  nightMap.setLayer('night', true);
  nightMap.setRoute(champ.st);
  nightMap.setView('metro');
  $('#night-toggle').addEventListener('change', (e) => nightMap.setLayer('night', e.target.checked));
  $('#night-route-toggle').addEventListener('change', (e) => nightMap.setRoute(e.target.checked ? champ.st : null));

  // ---------- graph ----------
  const legendGraph = [
    '<span><i class="k"></i>幹線</span><span><i class="c"></i>地方交通線</span>',
    '<span><i class="k"></i>主干，所有的环都在这里</span><span><i class="d"></i>尽头支线</span>',
  ];
  const graphMap = new RailMap($('#map-graph'), core, { label: '東京近郊区間的铁路网，可切换为只显示分岔结构', strong: true, legend: legendGraph[0] });
  graphMap.setView('all');
  const setGraph = (contr) => {
    $('#graph-all').setAttribute('aria-pressed', String(!contr));
    $('#graph-contr').setAttribute('aria-pressed', String(contr));
    graphMap.setLayer('contracted', contr);
    graphMap.legend.innerHTML = legendGraph[contr ? 1 : 0];
  };
  $('#graph-all').addEventListener('click', () => setGraph(false));
  $('#graph-contr').addEventListener('click', () => setGraph(true));

  // ---------- DP demo ----------
  new DPDemo($('#dpdemo'), core.mini);

  // ---------- route explorer ----------
  const resMap = new RailMap($('#map-result'), core, { playable: true, label: '选中路线的地图', legend: legendOf('选中的路线') });
  const listTop = $('#list-top'), listPairs = $('#list-pairs');
  const allRoutes = new Map();
  core.top.forEach((r) => allRoutes.set(r.id, r));
  core.pairRoutes.forEach((r) => allRoutes.set('p' + r.id, r));
  listTop.innerHTML = core.top.map((r) =>
    `<li><button type="button" id="route-${r.id}" data-r="${r.id}" aria-pressed="false"><span class="rk">${r.rank}</span><span class="km">${km(r.t)}</span><span class="ep">${ep(r)}<span class="df">${esc(diffNote(r))}</span></span></button></li>`).join('');
  listPairs.innerHTML = core.pairRoutes.map((r) =>
    `<li><button type="button" id="route-p${r.id}" data-r="p${r.id}" aria-pressed="false"><span class="rk">${r.pairRank}</span><span class="km">${km(r.t)}</span><span class="ep">${ep(r)}<span class="df">两站相距 ${km(r.d)} km · ${r.st.length} 站</span></span></button></li>`).join('');
  const legsBody = $('#legs-table tbody');
  const showLegs = (r) => {
    const legs = legsOf(r);
    legsBody.innerHTML = legs.map((l, i) =>
      `<tr><td class="n">${i + 1}</td><td class="nowrap">${name(l.from)}</td><td class="nowrap">${name(l.to)}</td><td class="nowrap"><span class="chip" style="background:${lineColor(l.line)}"></span>${esc(l.line)}</td><td class="n">${km(l.km)}</td><td class="n">${km(l.cum)}</td></tr>`).join('');
    $('#legs-title').textContent = `下表把 ${ep(r)}（${km(r.t)} km）按线路分成 ${legs.length} 段，从起点开始累计里程。选中其他路线时，表格也会跟着变。`;
  };
  const selectRoute = (key, animate) => {
    const r = allRoutes.get(key);
    if (!r) return;
    $$('.rlist button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.r === key)));
    resMap.setRoute(r.st, { animate });
    resMap.fitRoute();
    const rank = r.rank ? `第 ${r.rank} 名` : `按起终点第 ${r.pairRank} 名`;
    $('#route-detail').innerHTML = `${rank}：${ep(r)} <span class="km">${dn(km(r.t))}</span> km，经过 ${r.st.length} 站，两站相距 ${km(r.d)} km。${r.id === champ.id ? '' : `<br><span class="muted">和第 1 名比，${esc(diffNote(r))}。</span>`}`;
    $('#map-result-cap').textContent = `${ep(r)}，${km(r.t)} km。彩色粗线为该路线，圆点是起点，双圈是终点。`;
    showLegs(r);
  };
  $('#result').addEventListener('click', (e) => {
    const b = e.target.closest('.rlist button'); if (b) selectRoute(b.dataset.r, true);
  });
  const tabs = [$('#tab-top'), $('#tab-pairs')];
  tabs.forEach((t) => t.addEventListener('click', () => {
    tabs.forEach((x) => x.setAttribute('aria-selected', String(x === t)));
    listTop.hidden = t.id !== 'tab-top'; listPairs.hidden = t.id !== 'tab-pairs';
  }));
  $('.tabs').addEventListener('keydown', (e) => {
    if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
    const i = tabs.indexOf(document.activeElement); if (i < 0) return;
    const j = (i + (e.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
    tabs[j].focus(); tabs[j].click();
  });
  selectRoute(champ.id, false);

  // ---------- ladder ----------
  const ladMap = new RailMap($('#map-ladder'), core, { label: '所选票价档的最长路线地图', legend: legendOf('这一档的最长路线') });
  const tbody = $('#ladder-table tbody');
  tbody.innerHTML = L.map((r, i) => {
    const prev = L[i - 1];
    const dk = prev ? r.best10 - prev.best10 : null;
    const per = prev ? Math.round(dk * 100 / (r.ticket - prev.ticket)) : null;
    return `<tr class="clickable" data-i="${i}" tabindex="0" aria-label="${nf(r.ticket)} 円：${km(r.best10)} km"><td class="n">${nf(r.ticket)} 円</td><td class="n">${km(r.best10)}</td><td class="nowrap">${ep(r.route)}${r.n_pairs > 1 ? ` 等 ${r.n_pairs} 对` : ''}</td><td class="n">${km(r.route.d)} km</td><td class="n">${prev ? '+' + km(dk) + ' km' : '—'}</td><td class="n">${prev ? per + ' 米' : '—'}</td></tr>`;
  }).join('');
  const chart = drawLadder($('#ladder-chart'), L, (i) => selectLadder(i, true));
  function selectLadder(i, animate) {
    const r = L[i];
    chart.select(i);
    $$('#ladder-table tbody tr').forEach((tr) => tr.classList.toggle('sel', +tr.dataset.i === i));
    ladMap.setRoute(r.route.st, { animate });
    ladMap.fitRoute();
    const prev = L[i - 1];
    $('#ladder-detail').innerHTML = `<b>${nf(r.ticket)} 円</b>（IC ${nf(r.ic)} 円）：${ep(r.route)} <span class="km">${dn(km(r.best10))}</span> km，两站最短距离 ${km(r.route.d)} km${prev ? `，比 ${nf(prev.ticket)} 円 多 ${km(r.best10 - prev.best10)} km` : ''}。`;
  }
  tbody.addEventListener('click', (e) => { const tr = e.target.closest('tr[data-i]'); if (tr) selectLadder(+tr.dataset.i, true); });
  // F10: the rows are reachable with the keyboard; Enter or Space selects
  tbody.addEventListener('keydown', (e) => {
    const tr = e.target.closest('tr[data-i]');
    if (tr && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); selectLadder(+tr.dataset.i, true); }
  });
  selectLadder(0, false);

  // ---------- timetable section (loads data/plans.json itself) and turn-back station (loads data/turnback.json
  // itself; runs after the timetable section, whose #verify cell it annotates).  Both draw the default overnight
  // variant; the strict pair of the switch「拝島 夜间候车」is fetched only afterwards (night.js), so it can neither
  // delay nor break them: if it does not arrive, the switch stays hidden.
  NIGHT.N = N;
  NIGHT.nightSt = new Set(core.night.st);
  NIGHT.passSt = new Set(core.night.sections.flatMap((s) => s.pass || []));
  await initPlans({ core, lineColor });
  await initTurnback({ core, lineColor });
  renderNightNotes();
  loadStrict().then((ok) => { if (ok) enableNight(); }).catch((e) => console.warn('night: switch not enabled', e))
    .finally(() => { window.__nightSettled = true; });   // for QA: the switch is shown now, or will not be

  // expose for QA
  window.__core = core;
  window.__maps = { hero, nightMap, graphMap, resMap, ladMap };
}

// Step chart of the fare ladder. Drawn at the container's own pixel width (text stays at its
// real size on a phone and on a desktop) and redrawn when that width changes.
function drawLadder(root, rows, onSelect) {
  const NS = 'http://www.w3.org/2000/svg';
  const kmOf = (r) => (r.best10 / 10).toFixed(1);
  let sel = 0, width = 0, pts = [], lbl = null, X = null, Y = null, W = 0;

  const paint = () => {
    pts.forEach((p, j) => {
      p.classList.toggle('sel', j === sel);
      p.setAttribute('tabindex', j === sel ? '0' : '-1');
    });
    const r = rows[sel];
    const x = X(r.ticket), y = Y(r.best10 / 10);
    // The curve only rises to the right, so the space below-right and above-left of a point is always clear.
    const right = x < W * 0.55;
    lbl.setAttribute('x', right ? x + 9 : x - 9);
    lbl.setAttribute('y', right ? y + 17 : y - 9);
    lbl.setAttribute('text-anchor', right ? 'start' : 'end');
    lbl.textContent = `${r.ticket} 円 · ${kmOf(r)} km`;
  };

  const render = () => {
    const hadFocus = root.contains(document.activeElement);
    root.textContent = '';
    W = Math.max(300, Math.min(680, width));
    const narrow = W < 460;
    const H = narrow ? 320 : 360, ml = narrow ? 42 : 52, mr = 14, mt = 20, mb = 48;
    const x0 = Math.log(140), x1 = Math.log(11000);
    X = (f) => ml + (Math.log(f) - x0) / (x1 - x0) * (W - ml - mr);
    const y0 = 1000, y1 = 1450;
    Y = (k) => mt + (1 - (k - y0) / (y1 - y0)) * (H - mt - mb);
    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
    svg.setAttribute('width', W);
    svg.setAttribute('height', H);
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', `阶梯图：票价从 ${rows[0].ticket} 日元到 ${rows[rows.length - 1].ticket} 日元，最长距离从 ${kmOf(rows[0])} km 增加到 ${kmOf(rows[rows.length - 1])} km`);
    const mk = (tag, a, p = svg) => { const e = document.createElementNS(NS, tag); for (const k in a) e.setAttribute(k, a[k]); p.appendChild(e); return e; };
    for (let k = 1000; k <= 1450; k += 50) {
      mk('line', { x1: ml, x2: W - mr, y1: Y(k), y2: Y(k), class: 'grid' });
      if (k % 100 === 0) mk('text', { x: ml - 7, y: Y(k) + 4, 'text-anchor': 'end' }).textContent = k;
    }
    mk('text', { x: ml - 7, y: mt - 7, 'text-anchor': 'end', class: 'anno' }).textContent = 'km';
    mk('line', { x1: ml, x2: W - mr, y1: H - mb, y2: H - mb, class: 'ax' });
    const ticks = narrow ? [160, 350, 1040, 2090, 4180, 9570] : [160, 210, 350, 530, 1040, 2090, 4180, 9570];
    for (const f of ticks) {
      mk('line', { x1: X(f), x2: X(f), y1: H - mb, y2: H - mb + 5, class: 'ax' });
      mk('text', { x: X(f), y: H - mb + 18, 'text-anchor': 'middle' }).textContent = f;
    }
    mk('text', { x: (ml + W - mr) / 2, y: H - 8, 'text-anchor': 'middle', class: 'anno' }).textContent = '车票票价（日元，对数刻度）';
    let d = '';
    rows.forEach((r, i) => {
      const x = X(r.ticket).toFixed(1), y = Y(r.best10 / 10).toFixed(1);
      d += i === 0 ? `M${x},${y}` : `H${x}V${y}`;
    });
    mk('path', { d, class: 'step' });
    pts = rows.map((r, i) => {
      const g = mk('g', { class: 'pt', tabindex: '-1', role: 'button', 'aria-label': `${r.ticket} 日元：${kmOf(r)} km` });
      const x = X(r.ticket), y = Y(r.best10 / 10);
      mk('circle', { cx: x, cy: y, r: 11, class: 'hit' }, g);
      mk('circle', { cx: x, cy: y, r: narrow ? 3.6 : 4.5, class: 'v' }, g);
      g.addEventListener('click', () => onSelect(i));
      g.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSelect(i); }
        const j = e.key === 'ArrowRight' || e.key === 'ArrowUp' ? i + 1 : e.key === 'ArrowLeft' || e.key === 'ArrowDown' ? i - 1 : -1;
        if (j >= 0 && pts[j]) { e.preventDefault(); onSelect(j); pts[j].focus(); }
      });
      return g;
    });
    lbl = mk('text', { class: 'sel-lbl' });
    root.appendChild(svg);
    paint();
    if (hadFocus && pts[sel]) pts[sel].focus();
  };

  const measure = () => {
    const w = Math.round(root.clientWidth);
    if (w && Math.abs(w - width) > 1) { width = w; render(); }
  };
  if (typeof ResizeObserver === 'function') new ResizeObserver(measure).observe(root);
  width = Math.round(root.clientWidth) || 600;
  render();
  return { select(i) { sel = i; paint(); } };
}

// Station 12, the item on model assumptions: unsold pair, corrected distances, suspended stretch, served network.
// Every number and name comes from core.json `model`; the static text in index.html is only the no-JS fallback.
function renderModel(core) {
  const M = core.model;
  const li = $('#model-li');
  if (!M || !li) return;
  const jp = (s) => `<span class="jp">${esc(s)}</span>`;
  const kmx = (x) => Number(x).toFixed(1);
  const parts = ['模型假设：路线是简单路径（不重复经过车站）；不计特定区間运价。'];
  for (const [a, b, art] of M.unsold || []) parts.push(`${jp(a)}–${jp(b)} 这一对站，JR 不发售车票（${esc(art)}），所以不算进站对。`);
  const ov = M.overrides || [];
  if (ov.length) {
    const names = ov.map(([a, b]) => `${jp(a)}–${jp(b)}`).join(' 和 ');
    const nu = ov.map((o) => `${kmx(o[3])} km`).join(' 和 ');
    const old = ov.map((o) => `${kmx(o[2])} km`).join(' 和 ');
    const fc = M.fareCheck;
    parts.push(`${names} ${ov.length === 2 ? '两段' : ''}按 ${nu} 计算，来源数据库里是 ${old}。` +
      (!fc ? '' : fc.via && fc.group && ov.length === 2
        // the fare's route runs over one corrected section (via); the other follows from the unchanged total
        ? `${jp(fc.from)} → ${jp(fc.to)} 的车票是 ${nf(fc.yen)} 円：经过的 ${jp(fc.via[0] === fc.to ? fc.via[1] : fc.via[0])}–${jp(fc.to)} 按 ${kmx(fc.via[3])} km 算正好是这个票价，按 ${kmx(fc.via[2])} km 算会是 ${nf(fc.yenOld)} 円；` +
          `${jp(fc.group[0])}–${jp(fc.group[1])} 合计 ${kmx(fc.group[2])} km 不变，所以另一段 ${(() => { const o = ov.find((x) => !(x[0] === fc.via[0] && x[1] === fc.via[1])); return o ? `${jp(o[0])}–${jp(o[1])} 是 ${kmx(o[3])} km` : ''; })()}。`
        : `${jp(fc.from)} → ${jp(fc.to)} 的车票是 ${nf(fc.yen)} 円：按 ${nu} 算正好是这个票价，按 ${old} 算会是 ${nf(fc.yenOld)} 円。`));
  }
  for (const s of M.suspended || []) {
    const line = String(s.note || '').split(' ')[0];
    parts.push(`${line ? `${jp(line)} ` : ''}${jp(s.from)}–${jp(s.to)} 从 ${esc(s.since)} 起因台风停运，JR 用巴士和出租车代行到 ${esc(s.until)}；规则仍把这一段列在区间内，所以路线和里程的计算保留它，但时刻表里这一段没有列车，以这里的车站为起点或终点的路线不做时刻判定。`);
  }
  if ((M.suspended || []).length) parts.push('同一次台风影响过的 内房線、外房線、総武本線、成田線，在 JR 东日本 2026-12-09 的运行信息里都是正常运行，出发前请再确认。');
  const n = M.net;
  if (n) {
    parts.push(`如果只算时刻表里有列车停靠的车站和有列车经过的区间，是 ${n.stationsServed} 个车站、${n.segmentsServed} 段区间` +
      `${n.segmentsServedNoLtd != null ? `（不坐特急时是 ${n.segmentsServedNoLtd} 段）` : ''}，而不是 ${n.stations} 个车站、${n.segments} 段；` +
      '少掉的主要是开放时刻表数据没有收录的线路（大糸線、篠ノ井線 等）、只有列车通过而没有列车停靠的车站，以及停运的这一段。');
  }
  li.innerHTML = parts.join('');
}

// Station 2: the one-day evidence (core.oneday from out/oneday.json, src/oneday.py).  Returns the data-bind values of
// the paragraph and fills the table「逐项结果」.  Every sentence is checked against the data: if the data say
// something else (a one-day run completes, or a field is missing), the bound part (.od-need) is hidden instead.
// Times are minutes of a generic operating day (>= 1440: after midnight / the second day), not 12/31.
const CAL_ZH = { Weekday: '平日', SaturdayHoliday: '土休日' };
const hmPad = (t) => `${String(Math.floor((t % 1440) / 60)).padStart(2, '0')}:${String(t % 60).padStart(2, '0')}`;
// an arrival of the same operating day: after midnight written 0:12 (no leading zero), as the paragraph does
const hmDay = (t) => (t >= 1440 ? `${Math.floor((t - 1440) / 60)}:${String(t % 60).padStart(2, '0')}` : hmPad(t));
function onedayBind(O, N, km) {
  const hide = () => { $$('.od-need').forEach((n) => { n.hidden = true; }); return {}; };
  if (!O || !Array.isArray(O.routes) || !O.routes.length) return hide();
  // the wording names the settings of the three variants: check them
  const Vr = O.variants || {};
  const is = (v, d, l, s) => v && v.days === d && v.ltdexp === l && v.minTransferScale === s;
  if (!(is(Vr.day, 1, 'no', 1) && is(Vr.ltd, 1, 'all', 0.5) && is(Vr.two, 2, 'no', 1))) return hide();
  const runs = O.routes.flatMap((r) => (r.runs || []).map((x) => ({ r, x })));
  const ok = (v) => v && Number.isInteger(v.km10) && Number.isInteger(v.arr) && Number.isInteger(v.dep) && Number.isInteger(v.st);
  if (!runs.length || !runs.every(({ x }) => ok(x.day) && ok(x.ltd) && ok(x.two))) return hide();
  if (runs.some(({ x }) => x.day.ok)) return hide();          // the paragraph says no one-day run completes
  const champ = O.routes[0];
  const cr = runs.filter(({ r }) => r === champ);
  const best = cr.reduce((a, b) => (b.x.day.km10 > a.x.day.km10 || (b.x.day.km10 === a.x.day.km10 && b.x.day.arr < a.x.day.arr) ? b : a));
  const startOf = (r, dir) => (dir === 'rev' ? r.to : r.from);
  const two = cr.filter(({ x }) => x.two.ok).map(({ x }) => x.two.arr);
  if (!two.length || Math.min(...two) < 1440) return hide();
  const ltdDone = runs.filter(({ x }) => x.ltd.ok).length;
  const V = {
    odKm: km(best.x.day.km10), odCal: CAL_ZH[best.x.cal] || best.x.cal, odFrom: N[startOf(champ, best.x.dir)],
    odDep: hmPad(best.x.day.dep), odArr: hmDay(best.x.day.arr), odSt: N[best.x.day.st],
    odChampKm: km(champ.km10), odGap: km(champ.km10 - best.x.day.km10),
    odLtd: ltdDone ? `允许坐特急、换乘时间减半时，${runs.length} 种情形里有 ${ltdDone} 种坐得完` : '允许坐特急、换乘时间减半，也还是坐不完',
    odTwoArr: hmPad(Math.min(...two) - 1440),
  };
  // the table: route x direction x calendar
  const tb = $('#oneday-table tbody');
  if (tb) {
    const cell = (v) => (v.ok ? `坐完，${hmDay(v.arr)} 到` : `<span class="jp">${esc(N[v.st])}</span> ${km(v.km10)} km，${hmDay(v.arr)} 到`);
    tb.innerHTML = O.routes.map((r, k) => (r.runs || []).map((x) => `<tr><td class="nowrap">第 ${k + 1} 名 ${km(r.km10)} km</td>` +
      `<td class="nowrap"><span class="jp">${esc(N[startOf(r, x.dir)])}</span>→<span class="jp">${esc(N[x.dir === 'rev' ? r.from : r.to])}</span></td>` +
      `<td class="nowrap">${CAL_ZH[x.cal] || esc(x.cal)}</td><td>${cell(x.day)}</td><td>${cell(x.ltd)}</td>` +
      `<td class="n">${x.two.ok ? (x.two.arr >= 1440 ? `第二天 ${hmPad(x.two.arr - 1440)}` : hmPad(x.two.arr)) : `坐不完（最远 <span class="jp">${esc(N[x.two.st])}</span>）`}</td></tr>`).join('')).join('');
  }
  const note = $('#oneday-note');
  if (note) {
    note.textContent = '时刻表是 2026 年 3 月改点后的平日和土休日时刻（开放数据），不含跨年夜的加开列车和 JR 的日期注记；时刻是平时某一天的时刻，不是 12/31。' +
      '每一种情形都从起点的每一班车出发试一遍，取走得最远的；0:xx 是过了午夜、仍属当天运行的末班车到达。前两栏只坐一天，' +
      '第三栏把同一份时刻表接连用两天，并假定夜里在任何车站都可以候车，这只是假设。km 从这个方向的起点算起。';
  }
  return V;
}

main().catch((e) => {
  console.error('page script failed', e);
  failTurnback(e);
});
