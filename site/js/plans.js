// Timetable section: departure board, plan tiles, two-day timeline + scrubbed map, leg table,
// alternatives, fare ladder vs timetable, and the 6の字 block of 灰色地带. Data: data/plans.json.
import { RailMap } from './map.js';

const REDUCED = typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;
const NS = 'http://www.w3.org/2000/svg';
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const pad = (n) => String(n).padStart(2, '0');
const hm = (t) => `${pad(Math.floor((t % 1440) / 60))}:${pad(t % 60)}`;
const DATES = ['12/31', '01/01', '01/02'];
const dt = (t) => `${DATES[Math.floor(t / 1440)]} ${hm(t)}`;
const dayZh = (t) => ['12/31', '元旦', '1/2'][Math.floor(t / 1440)];
const durZh = (m) => `${Math.floor(m / 60)} 小时 ${pad(m % 60)} 分`;
const durShort = (m) => `${Math.floor(m / 60)}h${pad(m % 60)}`;
const km1 = (k10) => (k10 / 10).toFixed(1);
const nf = (n) => n.toLocaleString('en-US');
function esc(s) { return String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }
// DotGothic16 gives ".", "," and ":" a whole digit cell; .pt pulls the next glyph back in
// (.pt.c: the colon sits in the middle of its cell, so it is tightened on both sides).
const dn = (s) => esc(s).replace(/[.,:]/g, (c) => `<span class="pt${c === ':' ? ' c' : ''}">${c}</span>`);
// readers see 橋本, not the database's 橋本(横)
const plain = (s) => String(s).replace(/\((.)\)/g, '');

const TYPE_ZH = {
  Local: '普通', Rapid: '快速', SpecialRapid: '特别快速', ChuoSpecialRapid: '中央特快', OmeSpecialRapid: '青梅特快',
  CommuterRapid: '通勤快速', CommuterSpecialRapid: '通勤特快', SemiExpress: '准急', Express: '急行',
};
const DEST_ZH = { OuterLoop: '外回り', InnerLoop: '内回り' };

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

  // ---------------------------------------------------------------- skeleton
  root.classList.remove('pending');
  root.removeAttribute('data-pending');
  root.innerHTML = `
    <div class="plan-ctrl">
      <span class="seg" role="group" aria-label="行进方向">
        <button type="button" id="plan-dir-fwd" aria-pressed="true">正向 <span class="jp">${N[DIRS.fwd.from]}→${N[DIRS.fwd.to]}</span></button><button type="button" id="plan-dir-rev" aria-pressed="false">反向 <span class="jp">${N[DIRS.rev.from]}→${N[DIRS.rev.to]}</span></button>
      </span>
      ${PROFS.length > 1 ? profileSeg('plan-prof', PROFS) : ''}
    </div>
    ${PROFS.length > 1 ? '<div class="prof-desc" id="plan-prof-desc" aria-live="polite"></div>' : ''}
    <div class="board" id="plan-board"></div>
    <p class="board-note" id="plan-board-note"></p>
    <div class="ptiles" id="plan-tiles" aria-live="polite"></div>
    <figure class="ptl">
      <div class="ptl-head"><h3 class="ptl-title" id="plan-tl-title">两天的时间轴</h3><span class="ptl-hint">时间轴可以左右滑动</span></div>
      <div class="scroll-x ptl-box" id="plan-timeline"></div>
      <div class="ptl-ctrl">
        <button type="button" class="play" id="plan-play" aria-pressed="false">播放</button>
        <label for="plan-scrub" class="sr-only">把时间拖到旅途中的某一刻</label>
        <input type="range" id="plan-scrub" min="0" max="1" step="1" value="0">
      </div>
      <p class="ptl-readout" id="plan-readout" aria-live="off"></p>
      <figcaption class="ptl-legend"><span><i class="ride"></i>在车上，颜色是线路</span><span><i class="wait"></i>换乘候车</span><span><i class="nt"></i>01:15–04:15 夜间</span><span><i class="crit">▼</i>关键衔接：错过就坐不完</span><span><i class="sp"></i>夜间加开列车</span></figcaption>
    </figure>
    <div class="plan-grid">
      <figure style="margin:0">
        <div id="map-plan"></div>
        <figcaption>细线是整条路线，粗线是到所选时刻为止已经坐过的部分，圆点是此刻所在的位置。宽的蓝色带子是跨年夜整夜有车的 6 个线区。</figcaption>
      </figure>
      <div class="nightbox" id="plan-night"></div>
    </div>
    <h3 class="plan-legs-title" id="plan-legs-title">逐段乘车表</h3>
    <p class="measure plan-legs-note">「候车/最少」是换乘时在站台上等的分钟数和这个车站要求的最少换乘时间。「错过这班会怎样」是假设前一班车晚点、这一班没赶上时，按时刻表重新算出的结果<span id="plan-legs-late-note"></span>。<span class="narrow-only">表格比屏幕宽，可以左右滑动。</span></p>
    <div class="tbl-wrap"><table class="tbl tbl-plan" id="plan-legs">
      <thead><tr><th class="n">#</th><th class="n">发车</th><th>上车站</th><th class="n">到达</th><th>下车站</th><th>车次</th><th>线路</th><th class="n">km</th><th class="n">候车/最少</th><th>错过这班会怎样</th></tr></thead>
      <tbody></tbody>
    </table></div>`;

  // ---------------------------------------------------------------- map
  const map = new RailMap($('#map-plan'), core, {
    label: '所选方案的路线地图：已经坐过的部分和此刻的位置',
    legend: '<span><i></i>已经坐过</span><span><i class="t"></i>还没坐</span><span><i class="n"></i>跨年夜整夜有车</span><span><i class="b"></i>其余线路</span>',
  });
  map.setLayer('night', true);

  // ---------------------------------------------------------------- state
  let prof = PROFS[0], dir = DIRS.fwd, plan = null, tNow = 0, playRaf = 0, playTimer = 0;
  const scrub = $('#plan-scrub');
  const playBtn = $('#plan-play');

  const lineName = (dirO, i) => dirO.segLine[Math.min(dirO.segLine.length - 1, Math.max(0, i))];
  // where the traveller is at time t
  const stateAt = (t) => {
    const L = plan.legs;
    if (t <= L[0].dep) return { kind: 'start', km: dir.cum[L[0].fi], st: L[0].from, leg: L[0] };
    if (t >= plan.end) { const l = L[L.length - 1]; return { kind: 'end', km: dir.cum[l.ti], st: l.to, leg: l }; }
    for (let i = 0; i < L.length; i++) {
      const l = L[i];
      if (t < l.dep) return { kind: 'wait', km: dir.cum[l.fi], st: l.from, leg: l, tr: plan.trs[i - 1] };
      if (t <= l.arr) {
        const f = l.arr > l.dep ? (t - l.dep) / (l.arr - l.dep) : 1;
        const km = dir.cum[l.fi] + (dir.cum[l.ti] - dir.cum[l.fi]) * f;
        let k = l.fi;
        while (k < l.ti - 1 && dir.cum[k + 1] <= km) k++;
        return { kind: 'ride', km, leg: l, line: lineName(dir, k) };
      }
    }
    const l = L[L.length - 1];
    return { kind: 'end', km: dir.cum[l.ti], st: l.to, leg: l };
  };
  const readout = (t) => {
    const s = stateAt(t);
    if (s.kind === 'ride') {
      const sp = s.leg.special === 1 ? ' · 加开列车' : '';
      return `${dt(t)} · ${s.line} ${s.leg.train}${sp} · ${N[s.leg.from]}→${N[s.leg.to]}`;
    }
    if (s.kind === 'wait') {
      const inW = t >= W0 && t < W1;
      return `${dt(t)} · 在 ${N[s.st]} ${inW ? '站内过夜' : '候车'}，${hm(s.leg.dep)} 坐 ${s.leg.train} 出发`;
    }
    if (s.kind === 'start') return `${dt(t)} · 从 ${N[s.st]} 进站，${hm(s.leg.dep)} 坐第一班车`;
    return `${dt(t)} · 到达 ${N[s.st]}，出站`;
  };
  const setTime = (t, fromInput) => {
    tNow = Math.max(plan.start, Math.min(plan.end, Math.round(t)));
    if (!fromInput) scrub.value = tNow;
    const txt = readout(tNow);
    scrub.setAttribute('aria-valuetext', txt);
    $('#plan-readout').textContent = txt;
    map.setProgressKm(stateAt(tNow).km);
    tl.cursor(tNow);
  };
  // at rest: the middle of the longest overnight wait (or of the night window)
  const restTime = (p) => {
    let best = null;
    for (const pc of p.pieces) if (pc[0] >= 0 && (!best || pc[2] - pc[1] > best[2] - best[1])) best = pc;
    const t = best ? Math.round((best[1] + best[2]) / 2) : Math.round((W0 + W1) / 2);
    return Math.max(p.start, Math.min(p.end, t));
  };

  // ---------------------------------------------------------------- board
  const board = $('#plan-board');
  const renderBoard = () => {
    const deps = dir.D.deps;
    const groups = [];
    deps.forEach((d, i) => {
      const g = groups[groups.length - 1];
      if (g && g.arr === d[1]) g.items.push(i); else groups.push({ arr: d[1], items: [i] });
    });
    // departures arriving at the same time are contiguous in time order here; keep it robust anyway
    const rec = dir.D.rec, late = dir.D.paretoLatest;
    board.innerHTML = `<div class="board-head"><span class="bt">首班出发</span><span class="bs"><span class="jp">${N[dir.from]}</span> 发 · 共 ${deps.length} 班可行 · 按到达时间分组</span></div>` +
      `<div class="board-body" role="radiogroup" aria-label="可行的首班出发时刻，按到达时间分组">` +
      groups.map((g) => `<div class="bgrp"><div class="bh"><span>${dayZh(g.arr)}</span> <span class="d">${dn(hm(g.arr))}</span> <span>到</span><span class="bn">${g.items.length} 班</span></div><div class="bchips">` +
        g.items.map((i) => {
          const d = deps[i];
          const tags = (i === rec ? '<span class="tag rec">推荐</span>' : '') + (i === late ? '<span class="tag late">最晚</span>' : '') +
            (d[5] > 0 ? `<span class="tag crit" title="有 ${d[5]} 处关键衔接">!${d[5]}</span>` : '');
          const lbl = `12/31 ${hm(d[0])} 出发，元旦 ${hm(d[1])} 到达，全程 ${durZh(d[2])}${i === rec ? '，推荐' : ''}${i === late ? '，最晚可行的出发' : ''}${d[5] ? `，${d[5]} 处关键衔接` : ''}`;
          return `<button type="button" role="radio" id="dep-${dir.key}-${hm(d[0]).replace(':', '')}" data-i="${i}" aria-checked="false" tabindex="-1" aria-label="${lbl}"><span class="d">${dn(hm(d[0]))}</span>${tags}</button>`;
        }).join('') + '</div></div>').join('') + '</div>';
    const r = deps[rec], lt = deps[late];
    $('#plan-board-note').innerHTML = `点一个出发时刻，下面的数字、时间轴、地图和乘车表都会换成那一班的方案。「推荐」这样选：先排除途中有关键衔接（错过就坐不完）的出发时刻，再取到达最早的一批，同一批里取出发最晚、全程最短的（这里是 12/31 ${hm(r[0])}，全程 ${durZh(r[2])}）。「最晚」是还能坐完全程的最后一个出发时刻（12/31 ${hm(lt[0])}，元旦 ${hm(lt[1])} 到）。「!」后面的数字是这个方案里关键衔接的个数。`;
  };
  const chips = () => $$('button[role="radio"]', board);
  board.addEventListener('click', (e) => {
    const b = e.target.closest('button[data-i]'); if (b) selectPlan(+b.dataset.i);
  });
  board.addEventListener('keydown', (e) => {
    const list = chips();
    const i = list.indexOf(document.activeElement);
    if (i < 0) return;
    let j = -1;
    if (e.key === 'ArrowRight' || e.key === 'ArrowDown') j = Math.min(list.length - 1, i + 1);
    else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') j = Math.max(0, i - 1);
    else if (e.key === 'Home') j = 0;
    else if (e.key === 'End') j = list.length - 1;
    if (j < 0) return;
    e.preventDefault();
    selectPlan(+list[j].dataset.i);
    list[j].focus();
  });

  // ---------------------------------------------------------------- tiles
  const renderTiles = () => {
    const p = plan;
    let tight = null;
    for (const t of p.trs) if (!tight || t.buf < tight.buf) tight = t;
    const critTs = p.trs.filter((t) => t.crit);
    const night = p.night >= 0 ? N[p.night] : '—';
    const critTxt = critTs.length
      ? `其中最紧的余量 ${Math.min(...critTs.map((t) => t.buf))} 分`
      : '错过任何一班都还有补救办法';
    const tile = (k, v, sub, cls = '') => `<div class="pt-tile ${cls}"><span class="k">${k}</span><span class="v">${v}</span><span class="sub">${sub}</span></div>`;
    $('#plan-tiles').innerHTML =
      tile('出发', dn(hm(p.start)), `12/31 <span class="jp">${N[dir.from]}</span>`) +
      tile('到达', dn(hm(p.end)), `${dayZh(p.end)} <span class="jp">${N[dir.to]}</span>`, 'red') +
      tile('全程时长', `${dn(String(Math.floor(p.dur / 60)))}<span class="u">小时</span>${dn(pad(p.dur % 60))}<span class="u">分</span>`, `${km1(P.champion.km10)} km`) +
      tile('换乘次数', `${dn(String(p.nTr))}<span class="u">次</span>`, `${p.legs.length} 趟列车`) +
      tile('过夜车站', `<span class="jp">${esc(night)}</span>`, nightSt.has(p.night) ? '在官方通宵线区上' : '不在官方通宵线区上') +
      tile('关键衔接', `${dn(String(critTs.length))}<span class="u">处</span>`, `${critTxt}；全程最紧的换乘余量 ${tight.buf} 分（<span class="jp">${N[tight.st]}</span>）`, critTs.length ? 'warn' : '') +
      (prof.default ? '' : belowTile(p.trs, N, tile));
    $('#plan-tiles').classList.toggle('n7', !prof.default);
  };

  // ---------------------------------------------------------------- timeline
  const tl = makeTimeline($('#plan-timeline'), {
    W0, W1, lineColor, name: (i) => N[i], onPick: (t) => { stop(); setTime(t); },
  });

  // ---------------------------------------------------------------- leg table
  const missText = (t) => {
    if (t.crit) return '<span class="miss bad">之后无法完成</span>';
    if (t.delay && t.missed >= 0) return `<span class="miss warn">到达推迟到 <span class="nb">${dt(t.missed)}</span><span class="nb">（+${t.missed - plan.end} 分）</span></span>`;
    return '<span class="miss ok">改乘下一班，到达时间不变</span>';
  };
  // small second line: how late one can still leave this station (only for plans that carry the data)
  const lateText = (t) => {
    if (!t.late || t.late[1] == null) return '';
    const [same, feas, feasArr] = t.late;
    if (t.crit || feas <= t.dep) return '<span class="late">这一班就是还能坐完的最后一班</span>';
    const day = (x) => (Math.floor(x / 1440) === Math.floor(t.dep / 1440) ? hm(x) : dt(x));
    const parts = [];
    if (same != null && same > t.dep) parts.push(`最晚 ${day(same)} 发仍同时到达`);
    if (feas != null && feasArr != null) {
      if (feas === same && feasArr === plan.end) parts.push('再晚就坐不完');
      else parts.push(`最晚 ${day(feas)} 发仍能坐完（${dt(feasArr)} 到）`);
    }
    // each clause stays on one line; a long line breaks after the "；"
    return parts.length ? `<span class="late">${parts.map((x) => `<span class="nb">${x}</span>`).join('；<wbr>')}</span>` : '';
  };
  const renderLegs = () => {
    const p = plan;
    const rows = [];
    let day = 0;
    p.legs.forEach((l, i) => {
      const tr = i > 0 ? p.trs[i - 1] : null;
      if (tr && tr.arr < W1 && tr.dep > W0) {
        const inW = Math.min(tr.dep, W1) - Math.max(tr.arr, W0);
        rows.push(`<tr class="nightrow"><td></td><td colspan="9">夜间在 <span class="jp">${N[tr.st]}</span> 候车 ${Math.floor(tr.wait / 60) ? `${Math.floor(tr.wait / 60)} 小时 ` : ''}${tr.wait % 60} 分（${hm(tr.arr)}–${hm(tr.dep)}，其中 ${inW} 分在 01:15–04:15 之内）${nightSt.has(tr.st) ? '，车站在官方通宵线区上' : ''}</td></tr>`);
      }
      if (Math.floor(l.dep / 1440) > day) {
        day = Math.floor(l.dep / 1440);
        rows.push(`<tr class="dayrow"><td colspan="10"><span>2027 年 1 月 1 日（元旦）</span></td></tr>`);
      }
      const arrDay = Math.floor(l.arr / 1440) > Math.floor(l.dep / 1440) ? '<span class="dd">1/1</span>' : '';
      const badge = l.special === 1 ? '<span class="badge sp">加开列车</span>' : l.special === 2 ? '<span class="badge rp">当晚改时刻</span>' : '';
      const dest = DEST_ZH[l.dest] || l.dest;
      const lines = l.lines.map((x) => `<span class="nb"><span class="chip" style="background:${lineColor(x.line)}"></span>${esc(x.line)}</span>`).join('<span class="arr">→</span>');
      const crit = (tr && tr.crit ? ' crit' : '') + (tr && tr.below ? ' below' : '');
      rows.push(`<tr class="leg${crit}" data-dep="${l.dep}"><td class="n">${i + 1}</td><td class="n t">${dn(hm(l.dep))}</td><td class="nowrap jp">${esc(N[l.from])}</td><td class="n t">${arrDay}${dn(hm(l.arr))}</td><td class="nowrap jp">${esc(N[l.to])}</td>` +
        `<td class="trn"><span class="no">${esc(l.train)}</span> ${TYPE_ZH[l.type] || esc(l.type)}${badge}<span class="dst">往 <span class="jp">${esc(plain(dest))}</span></span></td>` +
        `<td class="lines">${lines}</td><td class="n">${km1(l.km10)}</td>` +
        `<td class="n">${tr ? `${tr.wait}<span class="muted">/${tr.req}</span>${belowChip(tr)}` : '<span class="muted">起点</span>'}</td>` +
        `<td class="mx">${tr ? missText(tr) + lateText(tr) : '<span class="muted">—</span>'}</td></tr>`);
    });
    $('#plan-legs tbody').innerHTML = rows.join('');
    const sumKm = p.legs.reduce((a, l) => a + l.km10, 0);
    $('#plan-legs-title').textContent = `逐段乘车表：12/31 ${hm(p.start)} 出发，${p.legs.length} 趟列车，合计 ${km1(sumKm)} km`;
    $('#plan-legs').dataset.kmSum = km1(sumKm);
    $('#plan-legs-late-note').textContent = p.trs.some((t) => t.late && t.late[1] != null)
      ? '；下面的小字是从这个车站最晚几点发车还能同时到达、还能坐完' : '';
  };

  // ---------------------------------------------------------------- overnight callout
  const renderNight = () => {
    const p = plan;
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
    $('#plan-night').innerHTML = `<h4>夜里怎么过</h4><ol>${items.map((x) => `<li>${x}</li>`).join('')}</ol>` +
      `<p>官方公布的 6 个线区上的车站整夜开放，可以在站内等车。对大多数方案来说，元旦清晨的首班车接续是全程最关键的一环：夜里停在哪个站，决定了天亮后能接上哪一班。${crux}</p>`;
  };

  // ---------------------------------------------------------------- selection
  function selectPlan(i) {
    stop();
    plan = dir.plans[i];
    chips().forEach((b) => {
      const on = +b.dataset.i === i;
      b.setAttribute('aria-checked', String(on));
      b.tabIndex = on ? 0 : -1;
    });
    renderTiles();
    renderLegs();
    renderNight();
    tl.draw(plan, dir);
    scrub.min = plan.start; scrub.max = plan.end;
    setTime(restTime(plan));
  }
  function setDir(key) {
    dir = ALL[prof.id][key];
    $('#plan-dir-fwd').setAttribute('aria-pressed', String(key === 'fwd'));
    $('#plan-dir-rev').setAttribute('aria-pressed', String(key === 'rev'));
    map.setTrack(dir.route);
    map.fitRoute();
    renderBoard();
    selectPlan(dir.D.rec);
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
  scrub.addEventListener('input', () => { stop(); setTime(+scrub.value, true); });

  // ---------------------------------------------------------------- play
  function stop() {
    cancelAnimationFrame(playRaf); clearInterval(playTimer); playRaf = 0; playTimer = 0;
    playBtn.setAttribute('aria-pressed', 'false');
    playBtn.textContent = '播放';
  }
  playBtn.addEventListener('click', () => {
    if (playRaf || playTimer) { stop(); return; }
    if (tNow >= plan.end) setTime(plan.start);
    playBtn.setAttribute('aria-pressed', 'true');
    playBtn.textContent = '暂停';
    if (REDUCED) {
      // no smooth motion: jump from one departure to the next
      const stops = [...new Set(plan.legs.flatMap((l) => [l.dep, l.arr]))].sort((a, b) => a - b);
      playTimer = setInterval(() => {
        const nx = stops.find((x) => x > tNow);
        if (nx == null) { stop(); return; }
        setTime(nx);
      }, 900);
      return;
    }
    const total = plan.end - plan.start, secs = 40;
    let last = performance.now();
    const tick = (t) => {
      const adv = (t - last) / 1000 * total / secs;
      last = t;
      const nt = tNow + Math.max(adv, 0);
      // keep sub-minute progress between frames
      tick.acc = (tick.acc || 0) + (nt - tNow);
      const whole = Math.floor(tick.acc);
      if (whole >= 1) { tick.acc -= whole; setTime(tNow + whole); }
      if (tNow >= plan.end) { stop(); return; }
      playRaf = requestAnimationFrame(tick);
    };
    playRaf = requestAnimationFrame(tick);
  });

  setDir('fwd');

  renderAlternatives(P, N, DIRS);
  renderLadder(P, N);
  renderVerify(P, N, DIRS, ALL);
  renderProfiles(P, N, ALL, PROFS, profFacts);
  renderVariant(P, core, N);

  window.__plans = { P, DIRS, get plan() { return plan; }, get dir() { return dir.key; }, selectPlan, setDir, setTime, map };
}

// ==================================================================== timeline
// Also used by the turn-back station (turnback.js): a ride piece with `tb` set (1 = out, 2 = back) gets a dashed
// mark above the bar, and a leg with `ltd` set is labelled 特急.
export function makeTimeline(root, { W0, W1, lineColor, name, onPick }) {
  let svg = null, X = null, cur = null, curDot = null, plan = null, dirO = null, width = 0, tLast = null;
  const H = 146, LANE = 58, BAR = 20;
  const mk = (tag, a, p = svg) => { const e = document.createElementNS(NS, tag); for (const k in a) e.setAttribute(k, a[k]); p.appendChild(e); return e; };
  const render = () => {
    if (!plan) return;
    root.textContent = '';
    const W = Math.max(680, width || 680);
    const ml = 14, mr = 14;
    const t0 = Math.floor(plan.start / 60) * 60, t1 = Math.ceil(plan.end / 60) * 60;
    X = (t) => ml + (t - t0) / (t1 - t0) * (W - ml - mr);
    svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
    svg.setAttribute('width', W); svg.setAttribute('height', H);
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', `时间轴：12/31 ${hm(plan.start)} 出发，元旦 ${hm(plan.end)} 到达，共 ${plan.legs.length} 趟列车；01:15–04:15 是夜间时段`);
    // night window
    mk('rect', { x: X(W0), y: 24, width: X(W1) - X(W0), height: 76, class: 'tl-night' });
    mk('text', { x: (X(W0) + X(W1)) / 2, y: 17, 'text-anchor': 'middle', class: 'tl-nlbl' }).textContent = '夜间：只有 6 个线区有车';
    // midnight
    mk('line', { x1: X(1440), x2: X(1440), y1: 24, y2: 126, class: 'tl-mid' });
    // axis
    const pxh = (X(t0 + 60) - X(t0));
    const every = pxh >= 30 ? 1 : pxh >= 15 ? 2 : 3;
    mk('line', { x1: ml, x2: W - mr, y1: 100, y2: 100, class: 'tl-ax' });
    for (let t = t0; t <= t1; t += 60) {
      const h = (t / 60) % 24;
      const major = h % every === 0;
      mk('line', { x1: X(t), x2: X(t), y1: 100, y2: major ? 106 : 103, class: 'tl-ax' });
      if (major && X(t) > ml + 4 && X(t) < W - mr - 4) mk('text', { x: X(t), y: 118, 'text-anchor': 'middle', class: 'tl-h' }).textContent = String(h);
    }
    // dates sit under the hour scale, clear of the night band; the two ends of the trip are named on top
    mk('text', { x: X(1440) + 5, y: 138, class: 'tl-date' }).textContent = '1 月 1 日（元旦）';
    mk('text', { x: X(1440) - 5, y: 138, 'text-anchor': 'end', class: 'tl-date' }).textContent = '12 月 31 日';
    const L0 = plan.legs[0], L1 = plan.legs[plan.legs.length - 1];
    mk('text', { x: ml, y: 36, class: 'tl-end' }).textContent = `${name(L0.from)} ${hm(plan.start)} 发`;
    mk('text', { x: W - mr, y: 36, 'text-anchor': 'end', class: 'tl-end' }).textContent = `${name(L1.to)} ${hm(plan.end)} 到`;
    // waits
    plan.trs.forEach((t) => {
      mk('rect', { x: X(t.arr), y: LANE + BAR / 2 - 3, width: Math.max(0.5, X(t.dep) - X(t.arr)), height: 6, class: 'tl-wait' });
    });
    // rides, split by line
    plan.legs.forEach((l) => {
      const total = l.lines.reduce((a, x) => a + x.km, 0) || 1;
      let t = l.dep;
      l.lines.forEach((x) => {
        const d = (l.arr - l.dep) * x.km / total;
        const r = mk('rect', { x: X(t), y: LANE, width: Math.max(1.2, X(t + d) - X(t)), height: BAR, class: 'tl-ride', fill: lineColor(x.line) });
        const ttl = document.createElementNS(NS, 'title');
        ttl.textContent = `${hm(l.dep)}–${hm(l.arr)} ${x.line} ${l.train}${x.tb ? (x.tb === 1 ? ' · 折返·去程' : ' · 折返·回程') : ''}`;
        r.appendChild(ttl);
        if (x.tb) mk('rect', { x: X(t), y: LANE - 7, width: Math.max(2, X(t + d) - X(t)), height: 4, class: 'tl-tbm' });
        t += d;
      });
      if (l.ltd) mk('text', { x: (X(l.dep) + X(l.arr)) / 2, y: LANE + BAR + 14, 'text-anchor': 'middle', class: 'tl-ltd' }).textContent = '特急';
      if (l.special === 1) mk('rect', { x: X(l.dep) - 1, y: LANE - 3, width: Math.max(3, X(l.arr) - X(l.dep)) + 2, height: BAR + 6, class: 'tl-sp' });
    });
    // critical transfers
    plan.trs.forEach((t) => {
      if (!t.crit) return;
      const x = X(t.dep);
      mk('path', { d: `M${x - 5},${LANE - 12} L${x + 5},${LANE - 12} L${x},${LANE - 3} Z`, class: 'tl-crit' });
    });
    cur = mk('line', { x1: 0, x2: 0, y1: 24, y2: 100, class: 'tl-cur' });
    curDot = mk('circle', { cx: 0, cy: LANE + BAR / 2, r: 6, class: 'tl-dot' });
    root.appendChild(svg);
    // pointer: click or drag on the timeline moves the time cursor
    const pick = (e) => {
      const r = svg.getBoundingClientRect();
      const x = (e.clientX - r.left) * (W / r.width);
      const t = t0 + (x - ml) / (W - ml - mr) * (t1 - t0);
      onPick(t);
    };
    let down = false;
    svg.addEventListener('pointerdown', (e) => { if (e.pointerType === 'mouse') { down = true; pick(e); } });
    svg.addEventListener('pointermove', (e) => { if (down) pick(e); });
    svg.addEventListener('pointerup', (e) => { if (down) { down = false; } else if (e.pointerType !== 'mouse') pick(e); });
    svg.addEventListener('pointerleave', () => { down = false; });
    if (tLast != null) api.cursor(tLast);
  };
  const api = {
    draw(p, d) { plan = p; dirO = d; render(); },
    cursor(t) {
      tLast = t;
      if (!cur) return;
      const x = X(t).toFixed(1);
      cur.setAttribute('x1', x); cur.setAttribute('x2', x);
      curDot.setAttribute('cx', x);
      // on a narrow screen the timeline scrolls; keep the cursor in view
      if (root.scrollWidth > root.clientWidth + 2) {
        const xv = X(t) * (svg.getBoundingClientRect().width / svg.viewBox.baseVal.width);
        if (xv < root.scrollLeft + 20 || xv > root.scrollLeft + root.clientWidth - 20) root.scrollLeft = Math.max(0, xv - root.clientWidth / 2);
      }
    },
  };
  const measure = () => {
    const w = Math.round(root.clientWidth);
    if (w && Math.abs(w - width) > 1) { width = w; render(); }
  };
  if (typeof ResizeObserver === 'function') new ResizeObserver(measure).observe(root);
  width = Math.round(root.clientWidth) || 680;
  return api;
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
    : `切换只重算这三个方案。本站其余的数字（例如最低票价站对里坐得完的 ${F.w9.ppOff} → ${F.w9.ppEnds} 个、救回的 ${F.w9.flip} 条路线）只按「${zh(std)}」表算过。三张表的对比见<a href="#tt-profiles">第 8 站「三张换乘表」</a>。`;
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

// the tile「短于稳妥表的换乘」and the chip of one change (trs entries carry .below = minutes short of the std table)
export function belowTile(trs, N, tile, stdZh = '稳妥') {
  const b = trs.filter((t) => t.below);
  let worst = null;
  for (const t of b) if (!worst || t.below > worst.below) worst = t;
  const sub = b.length ? `候车比「${stdZh}」表的最少时间短；最多短 ${worst.below} 分（<span class="jp">${N[worst.st]}</span>）` : `每次换乘都不短于「${stdZh}」表`;
  return tile(`短于${stdZh}表的换乘`, `${dn(String(b.length))}<span class="u">次</span>`, sub, b.length ? 'warn' : '');
}
export function belowChip(tr, stdZh = '稳妥') {
  return tr && tr.below ? `<span class="bstd">比${stdZh}表少 ${tr.below} 分</span>` : '';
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
    return `<tr><td><b>${PLAN_ZH[k]}</b> ${km1(r0[5])} km<span class="tb-sub">第 9 站，<span class="jp">${dn0}</span>：推荐方案；可行的首班出发</span></td>` +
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
