// Timetable section: departure board, plan tiles, two-day timeline + scrubbed map, leg table (the viewer is shared
// with station 9: ttview.js), alternatives, fare ladder vs timetable, and the 6の字 block of 灰色地带.
// Data: data/plans.json.
import { RailMap } from './map.js';
import { createTimetable, dirSeg, hm, dt, durZh, km1, esc, dn, plain, pad, TYPE_ZH } from './ttview.js';

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const durShort = (m) => `${Math.floor(m / 60)}h${pad(m % 60)}`;
const nf = (n) => n.toLocaleString('en-US');

export async function initPlans(ctx) {
  const { core, lineColor } = ctx;
  const root = $('#plans-root');
  let P;
  try {
    P = await (await fetch('data/plans.json')).json();
  } catch (e) {
    console.error('plans.json failed to load', e);
    root.textContent = '时刻方案的数据没有加载成功。';
    return;
  }
  const N = core.st.name; // already stripped of the (X) suffix by app.js
  const S = P.strings;
  const TYPES = P.meta.types;
  const W0 = P.meta.W[0], W1 = P.meta.W[1];
  const nightSt = new Set(core.night.st);
  const segOf = new Map();
  core.seg.forEach((s, k) => { segOf.set(s[0] * 1000 + s[1], k); segOf.set(s[1] * 1000 + s[0], k); });

  // ---------------------------------------------------------------- unpack
  // one set of directions per transfer-margin profile; the first profile (the researched table) is the default
  const PROFS = (P.meta.profiles || [{ id: 'std', zh: '稳妥', default: true }]).filter((p) => p.default || (P.champion.prof && P.champion.prof[p.id]));
  const ALL = {};
  for (const pr of PROFS) {
    ALL[pr.id] = {};
    for (const key of ['fwd', 'rev']) {
      const base = P.champion[key];
      const D = pr.default ? base : { ...P.champion.prof[pr.id][key], route: base.route, from: base.from, to: base.to };
      ALL[pr.id][key] = unpackDir(key, D);
    }
  }
  const DIRS = ALL[PROFS[0].id];
  function unpackDir(key, D) {
    const r = D.route;
    const cum = [0], segLine = [];
    for (let i = 1; i < r.length; i++) {
      const s = core.seg[segOf.get(r[i - 1] * 1000 + r[i])];
      cum.push(cum[i - 1] + s[2]);
      segLine.push(core.lines[s[3]]);
    }
    const plans = D.plans.map((p, pi) => {
      const legs = p.L.map((l) => {
        const [dep, arr, fi, ti, trainS, type, destS, k10, nst, special] = l;
        const lines = [];
        for (let i = fi; i < ti; i++) {
          const ln = segLine[i], last = lines[lines.length - 1];
          const d = cum[i + 1] - cum[i];
          if (last && last.line === ln) last.km += d; else lines.push({ line: ln, km: d });
        }
        return { dep, arr, fi, ti, from: r[fi], to: r[ti], train: S[trainS], type: TYPES[type], dest: S[destS] || '',
          km10: k10, nst, special, lines };
      });
      const trs = p.T.map((t, i) => {
        const [req, f, missed] = t;
        const stdMin = t.length > 3 ? t[3] : req; // the researched minimum (only stored for the quicker tables)
        const a = legs[i].arr, d = legs[i + 1].dep;
        return { st: legs[i].to, arr: a, dep: d, wait: d - a, req, buf: d - a - req, crit: !!(f & 1), delay: !!(f & 2),
          allnight: !!(f & 4), missed, late: p.late ? p.late[i] : null, stdMin, below: d - a < stdMin ? stdMin - (d - a) : 0 };
      });
      const dp = D.deps[pi];
      return { i: pi, legs, trs, pieces: p.O, start: legs[0].dep, end: legs[legs.length - 1].arr, dur: dp[2],
        nTr: dp[3], night: dp[4], nCrit: dp[5], nDelay: dp[6], minCrit: dp[7], minBuf: dp[8], pareto: !!dp[9],
        nBelow: trs.filter((t) => t.below).length };
    });
    return { key, D, route: r, cum, segLine, plans, from: D.from, to: D.to };
  }

  // ---------------------------------------------------------------- headline + assumptions
  // keys without a prefix are the default table; the quicker tables are bound as "<profile>_<key>"
  const lead = {};
  for (const pr of PROFS) {
    const pre = pr.default ? '' : `${pr.id}_`;
    for (const [k, p] of [['f', ALL[pr.id].fwd], ['r', ALL[pr.id].rev]]) {
      const deps = p.D.deps;
      const arr0 = Math.min(...deps.map((d) => d[1]));
      const durs = deps.map((d) => d[2]);
      lead[pre + k + 'N'] = deps.length;
      lead[pre + k + 'Win'] = `${hm(deps[0][0])}–${hm(deps[deps.length - 1][0])}`;
      lead[pre + k + 'FirstN'] = deps.filter((d) => d[1] === arr0).length;
      lead[pre + k + 'Arr'] = hm(arr0);
      lead[pre + k + 'Dur'] = `${durZh(Math.min(...durs))} 到 ${durZh(Math.max(...durs))}`;
    }
    lead[pre + 'zh'] = pr.zh;
    lead[pre + 'factor'] = String(pr.factor);
  }
  $$('[data-pb]').forEach((n) => { if (n.dataset.pb in lead) n.textContent = lead[n.dataset.pb]; });
  $$('.pb-prof').forEach((n) => { n.hidden = PROFS.length < 3; });
  $('#tt-assume-list').innerHTML = P.meta.assumptions.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(plain(v))}</dd>`).join('');
  // what each table assumes, in words (shared with station 9)
  const profFacts = profileFacts(P, ALL);

  // ---------------------------------------------------------------- the viewer (shared with station 9)
  let prof = PROFS[0], dir = DIRS.fwd, map = null;
  root.classList.remove('pending');
  root.removeAttribute('data-pending');
  const view = createTimetable(root, {
    idp: 'plan', hl: 3, N, nightSt, lineColor, W0, W1,
    ctrl: dirSeg('plan', N, DIRS.fwd, DIRS.rev) + (PROFS.length > 1 ? profileSeg('plan-prof', PROFS) : ''),
    profDesc: PROFS.length > 1,
    mapId: 'map-plan', sideId: 'plan-night', sideClass: 'nightbox',
    mapCaption: '细线是整条路线，粗线是到所选时刻为止已经坐过的部分，圆点是此刻所在的位置。宽的蓝色带子是跨年夜整夜有车的 6 个线区。',
    prof: () => prof,
    plan: (d, i) => d.plans[i],
    durSub: () => `${km1(P.champion.km10)} km`,
    side: (p) => nightHtml(p, N, S, W0, W1, nightSt),
    onDir: (d) => { map.setTrack(d.route); map.fitRoute(); },
    // the line under the traveller and the distance along the route (for the map) come from the route itself
    lineAt: (l, f, d) => {
      const km = d.cum[l.fi] + (d.cum[l.ti] - d.cum[l.fi]) * f;
      let k = l.fi;
      while (k < l.ti - 1 && d.cum[k + 1] <= km) k++;
      return { line: d.segLine[Math.min(d.segLine.length - 1, Math.max(0, k))] };
    },
    onTime: (s, p, d) => {
      const l = s.leg;
      const km = s.kind === 'ride' ? d.cum[l.fi] + (d.cum[l.ti] - d.cum[l.fi]) * s.f
        : s.kind === 'end' ? d.cum[l.ti] : d.cum[l.fi];
      map.setProgressKm(km);
    },
  });
  map = new RailMap($('#map-plan'), core, {
    label: '所选方案的路线地图：已经坐过的部分和此刻的位置',
    legend: '<span><i></i>已经坐过</span><span><i class="t"></i>还没坐</span><span><i class="n"></i>跨年夜整夜有车</span><span><i class="b"></i>其余线路</span>',
  });
  map.setLayer('night', true);

  function setDir(key) {
    dir = ALL[prof.id][key];
    $('#plan-dir-fwd').setAttribute('aria-pressed', String(key === 'fwd'));
    $('#plan-dir-rev').setAttribute('aria-pressed', String(key === 'rev'));
    view.setDir(dir);
  }
  function setProf(id) {
    prof = PROFS.find((x) => x.id === id) || PROFS[0];
    $$('#plan-prof button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.p === prof.id)));
    $('#plan-prof-desc').innerHTML = profileDesc(prof, profFacts, 'w8');
    setDir(dir.key);
  }
  if (PROFS.length > 1) {
    $('#plan-prof').addEventListener('click', (e) => { const b = e.target.closest('button[data-p]'); if (b) setProf(b.dataset.p); });
    $('#plan-prof-desc').innerHTML = profileDesc(prof, profFacts, 'w8');
  }
  $('#plan-dir-fwd').addEventListener('click', () => setDir('fwd'));
  $('#plan-dir-rev').addEventListener('click', () => setDir('rev'));

  setDir('fwd');

  renderAlternatives(P, N, DIRS);
  renderLadder(P, N);
  renderVerify(P, N, DIRS, ALL);
  renderProfiles(P, N, ALL, PROFS, profFacts);
  renderVariant(P, core, N);

  window.__plans = { P, DIRS, get plan() { return view.plan; }, get dir() { return dir.key; }, selectPlan: view.select, setDir, setTime: view.setTime, map };
}

// ==================================================================== overnight callout (the side box of station 8)
function nightHtml(p, N, S, W0, W1, nightSt) {
  const lastBefore = [...p.legs].reverse().find((l) => l.dep < W0);
  const firstAfter = p.legs.find((l) => l.dep >= W1);
  const items = [];
  if (lastBefore) items.push(`${dt(lastBefore.arr)}：${lastBefore.special === 1 ? '加开列车' : '列车'} ${esc(lastBefore.train)} 到 <span class="jp">${N[lastBefore.to]}</span>。`);
  for (const [st, a, b, trainS] of p.pieces) {
    if (st >= 0) items.push(`${hm(a)}–${hm(b)}：在 <span class="jp">${N[st]}</span> 站内候车（${b - a} 分钟）${nightSt.has(st) ? '' : '，这个车站不在官方公布的 6 个通宵线区上'}。`);
    else {
      const l = p.legs.find((x) => x.dep <= a && x.arr >= b) || p.legs.find((x) => x.arr > a && x.dep < b);
      items.push(`${hm(a)}–${hm(b)}：坐${l && l.special === 1 ? '夜间加开列车' : '列车'} ${esc(S[trainS])}${l ? `，<span class="jp">${N[l.from]}</span>→<span class="jp">${N[l.to]}</span>` : ''}。`);
    }
  }
  let crux = '';
  if (firstAfter) {
    const i = p.legs.indexOf(firstAfter);
    const tr = p.trs[i - 1];
    items.push(`${hm(firstAfter.dep)}：坐 ${firstAfter.lines[0].line} ${esc(firstAfter.train)} 离开 <span class="jp">${N[firstAfter.from]}</span>，开始元旦的行程。`);
    if (tr) {
      crux = tr.crit ? `如果错过元旦清晨这一班 ${esc(firstAfter.train)}，这一趟就坐不完了。`
        : tr.delay ? `如果错过元旦清晨这一班 ${esc(firstAfter.train)}，到达要推迟到 ${dt(tr.missed)}（晚 ${tr.missed - p.end} 分钟）。`
        : `元旦清晨这一班 ${esc(firstAfter.train)} 后面还有可替换的班次，到达时间不变。`;
    }
  }
  return `<h4>夜里怎么过</h4><ol>${items.map((x) => `<li>${x}</li>`).join('')}</ol>` +
    `<p>官方公布的 6 个线区上的车站整夜开放，可以在站内等车。对大多数方案来说，元旦清晨的首班车接续是全程最关键的一环：夜里停在哪个站，决定了天亮后能接上哪一班。${crux}</p>`;
}

// ==================================================================== alternatives
function renderAlternatives(P, N, DIRS) {
  const A = P.alternatives;
  const c = A.counts;
  const legs = A.legs || {};
  const nEx = Object.keys(legs).length;
  $('#alt-intro').innerHTML = `${c.pairs} 个最低票价站对，每对取它最长的那条路线，放进同样的时刻表逐班计算。其中 ${c.covered} 条的每一段都在时刻表数据的覆盖范围内，<b>${c.feasible}</b> 条至少一个方向坐得完，${c.infeasible} 条两个方向都坐不完；另有 ${c.noData} 条是只有 1–3 km 的短路线，整条都在开放时刻表数据没有覆盖的线路上（篠ノ井線、大糸線 等长野县内的区间，以及常磐線北段的一对），没有判定。下表先列出本页的主路线作参照，再按里程列出排在前面的 ${A.rows.length} 个可行的「路线 + 方向」：北小金–馬橋 的第 2 名路线，和其他站对各自最长的路线。${nEx ? `其中 ${nEx} 行可以展开，看一个通过了回放校验的示例方案的全部车次。` : ''}`;
  const rowsHtml = A.rows.map((r, i) => {
    const [a, b, k10, d, n, e0, e1, arr, durm, ov, off, ntr, rid] = r;
    const note = rid === 'mf002' ? '<span class="rnote">同一对站的第 2 名路线，不走鶴見線和南武支線</span>' : '';
    const ovTxt = ov >= 0 ? `<span class="jp">${N[ov]}</span>${off === 0 ? '<span class="flag">⚠ 非官方通宵区间</span>' : ''}` : '<span class="muted">—</span>';
    const key = `${rid}|${d}`;
    const lg = legs[key];
    let more = '';
    if (lg && lg.L && lg.L.length) {
      let day = 0;
      const items = lg.L.map((l) => {
        const nd = Math.floor(l[0] / 1440) > day;
        if (nd) day = Math.floor(l[0] / 1440);
        return `<li${nd ? ' class="nd"' : ''}><span class="tm">${hm(l[0])}</span> <span class="jp">${N[l[2]] || ''}</span> → <span class="tm">${hm(l[1])}</span> <span class="jp">${N[l[3]] || ''}</span><span class="tn">${esc(P.strings[l[4]])} ${TYPE_ZH[P.meta.types[l[5]]] || ''}</span></li>`;
      });
      more = `<details class="alt-legs" id="alt-legs-${rid}-${d}"><summary>示例方案：${dt(lg.d)} 出发，${dt(lg.a)} 到，${lg.L.length} 趟列车</summary><ol>${items.join('')}</ol></details>`;
    }
    return `<tr${rid === 'mf002' ? ' class="hl"' : ''}><td class="n">${i + 1}</td><td><span class="nb jp">${N[a]}→${N[b]}</span>${note}${more}</td><td class="n">${km1(k10)}</td>` +
      `<td class="n">${hm(e0)}–${hm(e1)}<span class="muted">（${n} 班）</span></td><td class="n">${dt(arr)}</td><td class="n">${durShort(durm)}</td><td>${ovTxt}</td></tr>`;
  });
  // the champion itself, as a reference line at the top
  const champRows = ['fwd', 'rev'].map((k) => {
    const D = DIRS[k].D, deps = D.deps;
    const arr0 = Math.min(...deps.map((x) => x[1]));
    const durMin = Math.min(...deps.map((x) => x[2]));
    const rec = deps[D.rec];
    return `<tr class="ref"><td class="n">—</td><td><span class="nb jp">${N[DIRS[k].from]}→${N[DIRS[k].to]}</span><span class="rnote">本页主路线</span></td><td class="n">${km1(P.champion.km10)}</td>` +
      `<td class="n">${hm(deps[0][0])}–${hm(deps[deps.length - 1][0])}<span class="muted">（${deps.length} 班）</span></td><td class="n">${dt(arr0)}</td><td class="n">${durShort(durMin)}</td><td><span class="jp">${N[rec[4]]}</span></td></tr>`;
  });
  $('#alt-table tbody').innerHTML = champRows.join('') + rowsHtml.join('');
  // runner-up paragraph: every statement is read from the sweep rows, nothing is assumed
  const m = A.mf002;
  const feas = (x) => !!x && x[4] > 0;
  if (m && (feas(m.fwd) || feas(m.rev))) {
    const any = m.fwd || m.rev;
    const gapZh = (min) => (min >= 60 ? `${Math.floor(min / 60)} 小时${min % 60 ? ` ${min % 60} 分` : ''}` : `${min} 分钟`);
    // stations of the 青梅線 that are open that night only for the sunrise rapid to 御嶽
    const OME = new Set(['拝島', '昭島', '中神', '東中神', '西立川', '牛浜', '福生', '羽村', '小作', '河辺', '東青梅', '青梅', '御嶽']);
    const parts = [`值得单独一提的是第 2 名路线（同样是 北小金–馬橋，${km1(any[2])} km，只短 ${km1(P.champion.km10 - any[2])} km）。它不走列车很少的鶴見線和南武支線。`];
    for (const [k, label] of [['fwd', '正向'], ['rev', '反向']]) {
      const x = m[k];
      if (!feas(x)) { parts.push(`${label}在这份时刻表里坐不完。`); continue; }
      const deps = DIRS[k].D.deps;
      const cArr = Math.min(...deps.map((d) => d[1]));
      const cmpN = x[4] > deps.length ? `比主路线的 ${deps.length} 个多` : x[4] < deps.length ? `比主路线的 ${deps.length} 个少` : '和主路线一样多';
      const cmpA = x[7] < cArr ? `比主路线早 ${gapZh(cArr - x[7])}` : x[7] > cArr ? `比主路线晚 ${gapZh(x[7] - cArr)}` : '和主路线相同';
      let t = `${label}有 ${x[4]} 个可选首班（${hm(x[5])}–${hm(x[6])}），${cmpN}；最早元旦 <b>${hm(x[7])}</b> 到达，${cmpA}`;
      if (x[9] >= 0) {
        const st = `<span class="jp">${N[x[9]]}</span>`;
        t += `，夜里在 ${st} 过夜`;
        if (x[10] === 0) t += `。${st} 不在官方公布的 6 个通宵线区上${OME.has(N[x[9]]) ? '：它在青梅線上，那一夜开着只是因为有开往 御嶽 的临时快速「武蔵御嶽神社初日の出号」' : ''}，能不能在站内等车要先向车站确认`;
      }
      parts.push(t + '。');
    }
    $('#alt-runner').innerHTML = parts.join('');
  }
  const ovs = A.overnight.filter((x) => x[0] >= 0);
  const none = A.overnight.find((x) => x[0] < 0);
  $('#alt-overnight').innerHTML = `${c.pairs} 条路线的 ${c.feasibleDirs} 个可行方向里，最早到达方案的过夜车站：` +
    ovs.map(([s, n, off]) => `<span class="nb"><span class="jp">${N[s]}</span> ${n}${off ? '' : '（非官方）'}</span>`).join('、') +
    (none ? `；另有 ${none[1]} 个方向的路线很短，夜里之前就到了。` : '。');
}

// ==================================================================== ladder vs timetable
function renderLadder(P, N) {
  const S = P.strings;
  const rows = P.ladder.map((l) => {
    let txt, found;
    if (l.status === 'feasible') {
      const [d, n, e0, e1, arr] = l.best;
      txt = `<span class="ok">坐得完</span>：${l.dirs.length === 2 ? '两个方向都行；' : ''}${d === 'fwd' ? '' : '反向'}首班 ${hm(e0)}–${hm(e1)} 出发（${n} 班），最早 ${dt(arr)} 到`;
      found = `<span class="fk">${km1(l.km10)} km</span><span class="fn">就是理论最长的这一条</span>`;
    } else if (l.status === 'infeasible') {
      const [st, t, seg] = l.stuck;
      txt = `<span class="bad">坐不完</span>：走到 <span class="jp">${esc(plain(S[st]))}</span>（${dt(t)}）就接不上了，${seg >= 0 ? `<span class="jp">${esc(plain(S[seg]).replace('-', '–'))}</span> 之间没有两站都停的列车` : '之后没有可乘的列车'}`;
    } else {
      txt = `<span class="muted">未判定</span>：<span class="jp">${l.uncovered.map((u) => esc(plain(S[u]))).join('、')}</span> 不在开放时刻表数据范围内`;
    }
    if (l.status !== 'feasible') {
      if (l.fallback) {
        const [rid, k10, a, b, fare, , arr] = l.fallback;
        const same = a === l.a && b === l.b && fare === l.fare;
        found = `<span class="fk">${km1(k10)} km</span><span class="fn">${same && /_2$/.test(rid) ? '同一对站的第 2 名路线' : `<span class="jp">${N[a]}–${N[b]}</span>${fare !== l.fare ? `，${nf(fare)} 円的车票` : ''}`}，最早 ${dt(arr)} 到</span>`;
      } else found = '<span class="muted">—</span>';
    }
    return `<tr class="st-${l.status}"><td class="n">${nf(l.fare)} 円</td><td class="n">${km1(l.km10)}</td><td class="nowrap jp">${N[l.a]}–${N[l.b]}</td><td>${txt}</td><td class="found">${found}</td></tr>`;
  });
  $('#ladder-tt-table tbody').innerHTML = rows.join('');
  // summary sentences, derived from the rows
  const firstND = P.ladder.find((l) => l.status === 'no-data');
  const low = P.ladder.filter((l) => !firstND || l.fare < firstND.fare);
  const inf = low.filter((l) => l.status === 'infeasible');
  const nOk = low.filter((l) => l.status === 'feasible').length;
  const intro = $('#ladder-tt-intro');
  if (intro && low.length) {
    const top = String(low[low.length - 1].fare);
    const gaps = inf.map((l) => (l.fallback ? l.km10 - l.fallback[1] : null));
    let t = `上一节「放宽票价」里每一档的最长路线，也都放进时刻表算了一遍。${top} 円及以下的 ${low.length} 档里，${nOk} 档的第 1 名坐得完`;
    if (!inf.length) t += '。';
    else if (gaps.every((g) => g != null)) {
      const g0 = Math.min(...gaps), g1 = Math.max(...gaps);
      const second = inf.every((l) => l.fallback[2] === l.a && l.fallback[3] === l.b && /_2$/.test(l.fallback[0]));
      t += `；其余 ${inf.length} 档换成只短 ${g0 === g1 ? km1(g0) : `${km1(g0)}–${km1(g1)}`} km 的${second ? '第 2 名' : '另一条路线'}就坐得完。`;
    } else t += `，其余 ${inf.length} 档坐不完。`;
    intro.textContent = t;
  }
  const note = $('#ladder-tt-note');
  if (note) {
    const seg = (l) => (l.stuck && l.stuck[2] >= 0 ? S[l.stuck[2]] : '');
    const allInf = P.ladder.filter((l) => l.status === 'infeasible');
    const tsurumi = allInf.filter((l) => /新川崎/.test(seg(l)) && /鶴見/.test(seg(l)));
    let t = '';
    if (tsurumi.length) t += `${tsurumi.length === allInf.length ? '坐不完的那几档' : `坐不完的 ${allInf.length} 档里有 ${tsurumi.length} 档`}，路线都在 鶴見 用到了品鶴線：横須賀線的列车经过 鶴見 却不停车，没法在那里换乘。下一站「折返特例」会讲到，规则允许坐到 横浜 再折回来，这几档大多因此变得坐得完。`;
    if (firstND) t += `${firstND.fare} 円以上的各档，最长路线要伸进 長野、大糸線、常磐線北段（高萩以北）等方向，这些线路不在开放时刻表数据的范围内，所以只能写「未判定」。`;
    note.textContent = t;
  }
  const fnd = $('#ladder-tt-found');
  if (fnd) fnd.textContent = `最右一栏是这一档票价以内、在时刻表上找到的最长可行路线。${firstND ? `${firstND.fare} 円以上的各档，它只在扫描过的路线里成立，不保证没有更长的。` : ''}`;
}

// ==================================================================== verify row
function renderVerify(P, N, DIRS, ALL) {
  const el = $('#verify-tt-ours');
  if (!el) return;
  const fw = DIRS.fwd;
  const rec = fw.plans[fw.D.rec];
  // the published fixed connections of New Year's morning (2025–26 riders)
  const ref = [['成田線', '423M', '松岸', 'arr', '06:39'], ['', '', '成東', 'dep', '08:04'], ['', '', '上総一ノ宮', 'dep', '09:23'],
    ['', '', '安房鴨川', 'dep', '10:59'], ['', '', '君津', 'dep', '12:50'], ['', '', '蘇我', 'dep', '13:35'], ['', '', '東京', 'arr', '14:16']];
  let same = 0;
  const parts = ref.map(([, , st, kind, t]) => {
    const l = kind === 'arr' ? rec.legs.find((x) => N[x.to] === st && x.arr >= 1440) : rec.legs.find((x) => N[x.from] === st && x.dep >= 1440);
    const ours = l ? hm(kind === 'arr' ? l.arr : l.dep) : '—';
    if (ours === t) same++;
    return `${st} ${ours}`;
  });
  const t423 = rec.legs.find((x) => x.train === '423M');
  el.innerHTML = `本页推荐的 12/31 ${hm(rec.start)} 方案：${t423 ? `${t423.train}（${N[t423.from]}→${N[t423.to]}）` : ''} ${parts.join(' → ')}，到达 ${N[fw.to]} ${hm(rec.end)}`;
  const ok = $('#verify-tt-ok');
  if (ok) ok.innerHTML = same === ref.length ? `<span class="ok">✓</span> 由时刻表独立算出，7 个时刻全部相同。到达 馬橋 的时刻：本页的 2026–27 方案 ${hm(rec.end)}，2025–26 年的实乘记录 16:25` : `${same}/${ref.length} 个时刻相同`;
  // the difference, explained with the quicker table (bound from the 紧凑 plans)
  const nip = P.meta.nippori;
  const prof = (P.meta.profiles || []).find((p) => p.id === 'x075');
  const std = (P.meta.profiles || []).find((p) => p.default);
  if (ok && nip && prof && std && ALL[prof.id]) {
    const fx = ALL[prof.id].fwd;
    const recX = fx.plans[fx.D.rec];
    const p = document.createElement('span');
    p.id = 'verify-tt-why';
    p.className = 'tb-sub';
    p.textContent = `相差的 ${rec.end - recX.end} 分钟出在换乘时间上：「${std.zh}」换乘表要求 日暮里 至少 ${nip.std.req} 分钟，本页方案在 日暮里 ${hm(nip.std.arr)} 下车、${hm(nip.std.dep)} 才接上下一班；` +
      `换成「${prof.zh}」表（日暮里 ${nip.x075.req} 分钟而不是 ${nip.std.req} 分钟），同样的搜索 ${hm(nip.x075.dep)} 就接上了，到达 馬橋 是 ${hm(recX.end)}，和实乘记录相同。`;
    ok.appendChild(p);
  }
}

// ==================================================================== 6の字
function renderVariant(P, core, N) {
  const root = $('#variant-root');
  if (!root) return;
  const V = P.variant;
  const top = V.top;
  root.innerHTML = `
    <p>如果承认「6の字」，在同样 160 円的车票下，最长路线会变成下表这样。路线最后回到途中经过过的那个车站并在那里出站，括号里就是这个重复经过的车站；带 + 号的数字是比主结果 ${km1(V.simple10)} km 多出的里程。</p>
    <div class="tbl-wrap narrow"><table class="tbl" id="variant-table">
      <thead><tr><th class="n">#</th><th>起点→终点（重复经过的站）</th><th class="n">km</th><th class="n">比主结果多</th><th><span class="sr-only">地图</span></th></tr></thead>
      <tbody>${top.map((r, i) => `<tr data-i="${i}"><td class="n vn">${i + 1}</td><td class="nowrap vp"><span class="jp">${N[r.a]}→${N[r.b]}</span>（<span class="jp">${N[r.st[r.loopFrom]]}</span> 经过两次）</td><td class="n vk">${km1(r.km10)}</td><td class="n vg">${r.gain10 > 0 ? '+' : r.gain10 < 0 ? '−' : '±'}${km1(Math.abs(r.gain10))} km</td>` +
        `<td class="vb"><button type="button" id="variant-show-${i}" data-i="${i}" aria-pressed="false">在地图上看这条路线</button></td></tr>`).join('')}</tbody>
    </table></div>
    <p>爱好者的大回りWiki 记载的「6の字」最长是 本千葉→蘇我 1051.9 km；我们算得 <b>${km1(top[0].km10)} km</b>。多出的 0.5 km 来自同一对端点的一个更优的骨架：Wiki 的数值正好等于我们的次优解 1048.5 km 再加 3.4 km。</p>
    <figure class="variant-fig">
      <div id="map-variant"></div>
      <figcaption id="variant-cap"></figcaption>
    </figure>
    <p class="note">JR 对「6の字」的答复不一致，本页的主结果不采用它；这里只作为假设性的对照。</p>`;
  const map = new RailMap($('#map-variant'), core, {
    label: '「6の字」路线地图',
    legend: '<span><i></i>进入环之前</span><span><i class="x"></i>最后的环，回到重复经过的车站</span><span><i class="b"></i>其余线路</span>',
  });
  const show = (i) => {
    const r = top[i];
    $$('#variant-table button').forEach((b) => b.setAttribute('aria-pressed', String(+b.dataset.i === i)));
    $$('#variant-table tbody tr').forEach((tr) => tr.classList.toggle('sel', +tr.dataset.i === i));
    // the whole list (the revisited station appears twice), then the stroke trimmed to the part before the loop
    map.setRoute(r.st);
    const pre = map._routeD(r.st.slice(0, r.loopFrom + 1));
    map.pRoute.setAttribute('d', pre); map.pCasing.setAttribute('d', pre);
    map.setExtra(r.st.slice(r.loopFrom));
    map.fitRoute();
    let loopKm = 0;
    const segOf = (a, b) => core.seg.find((s) => (s[0] === a && s[1] === b) || (s[0] === b && s[1] === a));
    for (let k = r.loopFrom + 1; k < r.st.length; k++) loopKm += segOf(r.st[k - 1], r.st[k])[2];
    $('#variant-cap').textContent = `${N[r.a]}→${N[r.b]}，${km1(r.km10)} km。粗实线是从起点到第一次经过 ${N[r.st[r.loopFrom]]} 的部分（${km1(r.km10 - loopKm)} km），蓝色虚线是最后绕回 ${N[r.st[r.loopFrom]]} 的环（${km1(loopKm)} km）；路线在 ${N[r.st[r.loopFrom]]} 经过两次，第二次就是终点。`;
  };
  root.addEventListener('click', (e) => { const b = e.target.closest('#variant-table button'); if (b) show(+b.dataset.i); });
  show(0);
}

// ==================================================================== transfer-margin profiles (shared with station 9)
// The segmented control「换乘余量」. Profile ids stay in data attributes; the reader sees only the Chinese names.
export function profileSeg(id, profs) {
  return `<span class="prof-ctrl"><span class="prof-lbl" id="${id}-lbl">换乘余量</span><span class="seg" role="group" id="${id}" aria-labelledby="${id}-lbl">` +
    profs.map((p, i) => `<button type="button" data-p="${p.id}" aria-pressed="${i === 0}">${esc(p.zh)}${p.default ? '<span class="muted-in">（默认）</span>' : ''}</button>`).join('') +
    '</span></span>';
}

// F = { prof: {id: {zh, factor, cls: [6 minutes]}}, champArr: {id: abs}, cmArr: {id: abs}, cmKm10, nAlt?: html, w9?: html }
export function profileDesc(pr, F, where) {
  const c = F.prof[pr.id].cls;
  const zh = (id) => F.prof[id].zh;
  const std = Object.keys(F.prof).find((k) => F.prof[k].default);
  const table = `一般车站 ${c[0]} 分钟，品川、新宿 等较大的换乘站 ${c[1]} 分，小山、浜川崎 和 鶴見（换乘鶴見線）${c[2]} 分，大宮 ${c[3]} 分，` +
    `東京（総武快速線）和 武蔵小杉（南武線⇄横須賀線）${c[4]} 分，東京（京葉線）${c[5]} 分`;
  const scale = `把「${zh(std)}」表的每个时间乘 ${F.prof[pr.id].factor}，取整到最近的整分钟（正好半分钟时取偶数）`;
  let html;
  if (F.prof[pr.id].default) {
    html = `<p class="prof-note"><b>${esc(pr.zh)}</b>：本页逐站调查过的最少换乘时间：${table}。本页所有的结论和推荐都按这张表。</p>`;
  } else if (F.prof[pr.id].factor >= 0.7) {
    html = `<p class="prof-note"><b>${esc(pr.zh)}</b>：${scale}：${table}。这张表没有逐站调查过，回答的是「如果每次换乘都更快会怎样」。` +
      `它算出的时刻和爱好者的实乘对得上：主路线正向元旦 ${hm(F.champArr[pr.id])} 到达 馬橋，和实乘记录相同；${km1(F.cmKm10)} km 的爱好者走法 ${hm(F.cmArr[pr.id])} 到达，正是公开的时刻。` +
      '所以它接近有经验的人实际的换乘速度，但前提是每一班车都准点、每次换乘都没有任何余地。</p>';
  } else {
    html = `<p class="prof-warn"><span class="ico" aria-hidden="true">⚠</span><span><b>「${esc(pr.zh)}」只是理论上的下限，不是乘车建议。</b>${scale}：${table}。` +
      `调查认为这里面有的换乘实际上靠不住，甚至做不到：新宿 在不同站台之间只给 ${c[1]} 分钟，上野、松戸 也只给 ${c[0]} 分钟；東京 京葉線 只给 ${c[5]} 分钟，而 JR 东日本自己说要「徒歩で10分〜15分ほど」；` +
      `武蔵小杉 南武線⇄横須賀線 只给 ${c[4]} 分钟。</span></p>`;
  }
  const scope = where === 'w8'
    ? `切换只重算这条路线的全部方案。下面「其他可行的路线」表和「放宽票价后的可行性」只按「${zh(std)}」表算过。三张表的对比见<a href="#tt-profiles">「三张换乘表」</a>。`
    : `切换只重算这三种做法的全部出发时刻。本站其余的数字（例如最低票价站对里坐得完的 ${F.w9.ppOff} → ${F.w9.ppEnds} 个、救回的 ${F.w9.flip} 条路线）只按「${zh(std)}」表算过。三张表的对比见<a href="#tt-profiles">第 8 站「三张换乘表」</a>。`;
  return html + `<p class="prof-scope">${scope}</p>`;
}

// facts for the profile description, from data/plans.json
function profileFacts(P, ALL) {
  const prof = {};
  const cls = P.meta.classes || [];
  (P.meta.profiles || []).forEach((p, i) => { prof[p.id] = { zh: p.zh, factor: p.factor, default: p.default, cls: cls.map((r) => r[2][i]) }; });
  const champArr = {}, cmArr = {};
  for (const id of Object.keys(ALL)) {
    const f = ALL[id].fwd;
    champArr[id] = f.D.deps[f.D.rec][1];
    const t = P.meta.profTb && P.meta.profTb.community && P.meta.profTb.community[id];
    if (t) cmArr[id] = t[3];
  }
  const cmKm10 = P.meta.profTb && P.meta.profTb.community ? Object.values(P.meta.profTb.community)[0][5] : 0;
  return { prof, champArr, cmArr, cmKm10 };
}

// ==================================================================== 三张换乘表 (comparison block)
const PLAN_ZH = { p1048: '只坐普通列车', p1050: '加一张特急券', community: '爱好者的走法' };
function renderProfiles(P, N, ALL, PROFS, F) {
  const root = $('#tt-profiles-root');
  if (!root) return;
  if (PROFS.length < 2 || !P.meta.classes) return;
  const head = `<thead><tr><th></th>${PROFS.map((p) => `<th class="n"><span class="nb">${esc(p.zh)}</span>${p.default ? '<span class="muted">（默认）</span>' : ''}</th>`).join('')}</tr></thead>`;
  const cls = P.meta.classes.map(([label, names, mins]) => `<tr><td>${label ? `<b>${esc(label)}</b>` : ''}${names.length ? `${label ? '<br>' : ''}<span class="jp">${names.map(esc).join('、')}</span>` : ''}</td>` +
    PROFS.map((p, i) => `<td class="n"><span class="nb"><span class="d">${mins[i]}</span> 分</span></td>`).join('') + '</tr>').join('');
  const dirName = (k) => `${N[ALL[PROFS[0].id][k].from]}→${N[ALL[PROFS[0].id][k].to]}`;
  const champ = ['fwd', 'rev'].map((k) => `<tr><td><b>主路线</b> <span class="nb jp">${dirName(k)}</span><span class="tb-sub">可行的首班出发；最早到达</span></td>` +
    PROFS.map((p) => {
      const D = ALL[p.id][k].D, deps = D.deps;
      const arr0 = Math.min(...deps.map((d) => d[1]));
      return `<td class="n"><span class="d">${deps.length}</span> 个<span class="tb-sub">${hm(deps[0][0])}–${hm(deps[deps.length - 1][0])}</span><span class="nb">元旦 <span class="d">${hm(arr0)}</span></span> 到</td>`;
    }).join('') + '</tr>').join('');
  const T = P.meta.profTb || {};
  const tb = ['p1048', 'p1050', 'community'].filter((k) => T[k]).map((k) => {
    const r0 = T[k][PROFS[0].id];
    const dn0 = r0[0] === 'fwd' ? '北小金→馬橋' : '馬橋→北小金';
    return `<tr><td><b>${PLAN_ZH[k]}</b> ${km1(r0[5])} km<span class="tb-sub">第 9 站，推荐方向 <span class="jp">${dn0}</span>：推荐方案；这个方向可行的首班出发</span></td>` +
      PROFS.map((p) => {
        const [, n, dep, arr, nb] = T[k][p.id];
        return `<td class="n"><span class="d">${hm(dep)}</span><span class="arw"> → </span><span class="d">${hm(arr)}</span><span class="tb-sub">${n} 个首班${nb ? `；${nb} 次换乘短于「${esc(PROFS[0].zh)}」表` : ''}</span></td>`;
      }).join('') + '</tr>';
  }).join('');
  root.innerHTML = `<div class="tbl-wrap narrow"><table class="tbl tbl-prof" id="tt-prof-table"><caption class="sr-only">三张换乘表：各类车站的最少换乘时间</caption>${head}<tbody>${cls}</tbody></table></div>` +
    `<p class="cite tt-prof-cap">下面是三张表各自算出的结果。主路线的首班出发都在 12/31，到达都在元旦；时刻是推荐方案的出发 → 到达。</p>` +
    `<div class="tbl-wrap narrow"><table class="tbl tbl-prof" id="tt-prof-results"><caption class="sr-only">三张换乘表各自的结果</caption>${head}<tbody>${champ}${tb}</tbody></table></div>`;
  $$('.tt-prof-need').forEach((n) => { n.hidden = false; });
}
