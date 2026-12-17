// The timetable viewer shared by station 8 (plans.js, the champion route) and station 9 (turnback.js, the turn-back
// plans): departure board, plan tiles, two-day timeline with play button and scrubber, leg table. Each station builds
// its own control row, map and side box and passes its extras through the options of createTimetable().
// Plan objects (both stations unpack their data into this shape):
//   plan = { legs: [{dep, arr, from, to, train, type, dest, km10, special, ltd?, lines: [{line, km, tb?}]}],
//            trs: [{st, arr, dep, wait, req, buf, crit, delay, missed, late, stdMin, below}], pieces, start, end, dur,
//            nTr, night, ... }
//   dir  = { key: 'fwd'|'rev', from, to, D: {deps, rec, paretoLatest, why?} }
import { STAR, nxNeed, nxAt, thisSt, extraNames, nightWhere, NIGHT_WHERE_ZH } from './night.js';

export const REDUCED = typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;
const NS = 'http://www.w3.org/2000/svg';
export const pad = (n) => String(n).padStart(2, '0');
export const hm = (t) => `${pad(Math.floor((t % 1440) / 60))}:${pad(t % 60)}`;
const DATES = ['12/31', '01/01', '01/02'];
export const dt = (t) => `${DATES[Math.floor(t / 1440)]} ${hm(t)}`;
export const dayZh = (t) => ['12/31', '元旦', '1/2'][Math.floor(t / 1440)];
const dayShort = (t) => ['12/31', '1/1', '1/2'][Math.floor(t / 1440)];
export const durZh = (m) => `${Math.floor(m / 60)} 小时 ${pad(m % 60)} 分`;
export const km1 = (k10) => (k10 / 10).toFixed(1);
export function esc(s) { return String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }
// DotGothic16 gives ".", "," and ":" a whole digit cell; .pt pulls the next glyph back in
// (.pt.c: the colon sits in the middle of its cell, so it is tightened on both sides).
export const dn = (s) => esc(s).replace(/[.,:]/g, (c) => `<span class="pt${c === ':' ? ' c' : ''}">${c}</span>`);
// readers see 橋本, not the database's 橋本(横)
export const plain = (s) => String(s).replace(/\((.)\)/g, '');
export const TYPE_ZH = {
  Local: '普通', Rapid: '快速', SpecialRapid: '特别快速', ChuoSpecialRapid: '中央特快', OmeSpecialRapid: '青梅特快',
  CommuterRapid: '通勤快速', CommuterSpecialRapid: '通勤特快', SemiExpress: '准急', Express: '急行', LimitedExpress: '特急',
};
const DEST_ZH = { OuterLoop: '外回り', InnerLoop: '内回り' };

// the direction switch (station 8 and station 9 use the same one)
export function dirSeg(idp, N, fwd, rev) {
  return `<span class="seg" role="group" aria-label="行进方向"><button type="button" id="${idp}-dir-fwd" aria-pressed="true">正向 <span class="jp">${N[fwd.from]}→${N[fwd.to]}</span></button>` +
    `<button type="button" id="${idp}-dir-rev" aria-pressed="false">反向 <span class="jp">${N[rev.from]}→${N[rev.to]}</span></button></span>`;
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

// leg flag `special` (data contract C1): 1 night extra train, 2 night time change (both from the official New Year
// night timetable), 3 a train JR's December table marks as running on that date only, 4 a train whose time at the
// rider's boarding or alighting station was changed for that date.  0 = regular.
export const SPECIAL_ZH = { 1: '加开列车', 2: '当晚改时刻', 3: '当日加开', 4: '当日改时刻' };
const SPECIAL_BADGE = { 1: '<span class="badge sp">加开列车</span>', 2: '<span class="badge rp">当晚改时刻</span>',
  3: '<span class="badge dx">当日加开</span>', 4: '<span class="badge dr">当日改时刻</span>' };

/* ====================================================================== the viewer
 cfg: idp        id prefix of every element ('plan' → #plan-board, #plan-tiles …)
      hl         heading level of the viewer's titles (the side box uses hl + 1)
      ctrl       inner HTML of the control row;  profDesc: true = a description line under it;  nightDesc: true = the
                 line of the switch「拝島 夜间候车」(#<idp>-nsw-desc)
      mapId, mapCaption, sideId, sideClass, legendExtra (timeline legend items after「在车上」), legsNote (extra
      sentence of the leg-table note)
      N, nightSt (unused since 2026-12-17: night.js nightWhere), lineColor, W0, W1, stdZh, prof() → the current transfer profile {default}
      plan(dir, i) → plan object;  depId(dir, d) → id of a board button
      durSub(plan) → small text of the tile 全程时长;  extraTiles(plan, tile) → HTML of further tiles
      noteExtra(dir) → HTML appended to the board note;  side(plan, dir) → HTML of the side box
      onDir(dir) (before the board is drawn);  onTime(state, plan, dir) (after every move of the time cursor)
      lineAt(leg, f, dir) → {line, tb?} at fraction f of a ride (default: along leg.lines)
      rideSuffix(state) → text appended to the readout while riding;  restTime(plan) → where the cursor rests
      onSelect(plan, dir) (after a plan is shown);  nxOf(dir, i) → nx of departure i (default: dir.D.plans[i].nx)
 A plan with nx (it needs a wait at an extra overnight station, night.js) gets ☆ on its departure, a line above the
 tiles that says what it needs, and its wait is marked in the leg table. */
export function createTimetable(root, cfg) {
  const { idp: p, N, lineColor, W0, W1 } = cfg;
  const hl = cfg.hl || 3;
  const stdZh = cfg.stdZh || '稳妥';
  root.innerHTML = `
    <div class="plan-ctrl">${cfg.ctrl}</div>
    ${cfg.profDesc ? `<div class="prof-desc" id="${p}-prof-desc" aria-live="polite"></div>` : ''}
    ${cfg.nightDesc ? `<div class="prof-desc night-desc" id="${p}-nsw-desc" aria-live="polite"></div>` : ''}
    <div class="board" id="${p}-board"></div>
    <p class="board-note" id="${p}-board-note"></p>
    <p class="nx-need" id="${p}-nx" hidden></p>
    <div class="ptiles" id="${p}-tiles" aria-live="polite"></div>
    <figure class="ptl">
      <div class="ptl-head"><h${hl} class="ptl-title" id="${p}-tl-title">两天的时间轴</h${hl}><span class="ptl-hint">时间轴可以左右滑动</span></div>
      <div class="scroll-x ptl-box" id="${p}-timeline"></div>
      <div class="ptl-ctrl">
        <button type="button" class="play" id="${p}-play" aria-pressed="false">播放</button>
        <label for="${p}-scrub" class="sr-only">把时间拖到旅途中的某一刻</label>
        <input type="range" id="${p}-scrub" min="0" max="1" step="1" value="0">
      </div>
      <p class="ptl-readout" id="${p}-readout" aria-live="off"></p>
      <figcaption class="ptl-legend"><span><i class="ride"></i>在车上，颜色是线路</span>${cfg.legendExtra || ''}<span><i class="wait"></i>换乘候车</span><span><i class="nt"></i>01:15–04:15 夜间</span><span><i class="crit">▼</i>关键衔接：错过就坐不完</span><span><i class="sp"></i>夜间加开列车</span></figcaption>
    </figure>
    <div class="plan-grid">
      <figure style="margin:0">
        <div id="${cfg.mapId}"></div>
        <figcaption>${cfg.mapCaption}</figcaption>
      </figure>
      <div class="${cfg.sideClass}" id="${cfg.sideId}"></div>
    </div>
    <h${hl} class="plan-legs-title" id="${p}-legs-title">逐段乘车表</h${hl}>
    <p class="measure plan-legs-note">「候车/最少」是换乘时在站台上等的分钟数和这个车站要求的最少换乘时间。「错过这班会怎样」是假设前一班车晚点、这一班没赶上时，按时刻表重新算出的结果<span id="${p}-legs-late-note"></span>。${cfg.legsNote || ''}车次旁的「加开列车」「当晚改时刻」来自官方公布的跨年夜列车；「当日加开」是 JR 12 月时刻表注明只在这一天开行的列车，「当日改时刻」是这一天在上车站或下车站的时刻和平时不同的列车。<span class="narrow-only">表格比屏幕宽，可以左右滑动。</span></p>
    <div class="tbl-wrap"><table class="tbl tbl-plan" id="${p}-legs">
      <thead><tr><th class="n">#</th><th class="n">发车</th><th>上车站</th><th class="n">到达</th><th>下车站</th><th>车次</th><th>线路</th><th class="n">km</th><th class="n">候车/最少</th><th>错过这班会怎样</th></tr></thead>
      <tbody></tbody>
    </table></div>
    <p class="measure plan-arr-note">「到达」一栏：没有公布到站时刻的车站，填的是发车时刻，实际到站一般会早一两分钟（见<a href="#arr-li">第 12 站</a>）。</p>`;
  const el = (s) => root.querySelector(`#${p}-${s}`);
  const board = el('board'), scrub = el('scrub'), playBtn = el('play'), readoutEl = el('readout');
  let dir = null, plan = null, tNow = 0, playRaf = 0, playTimer = 0;

  // ---------------------------------------------------------------- where the traveller is at time t
  const lineAt = cfg.lineAt || ((l, f) => {
    const total = l.lines.reduce((a, x) => a + x.km, 0);
    const d = total * f;
    let acc = 0;
    for (let i = 0; i < l.lines.length - 1; i++) {
      if (acc + l.lines[i].km <= d) acc += l.lines[i].km; else return l.lines[i];
    }
    return l.lines[l.lines.length - 1];
  });
  const stateAt = (t) => {
    const L = plan.legs;
    if (t <= L[0].dep) return { kind: 'start', st: L[0].from, leg: L[0] };
    if (t >= plan.end) { const l = L[L.length - 1]; return { kind: 'end', st: l.to, leg: l }; }
    for (let i = 0; i < L.length; i++) {
      const l = L[i];
      if (t < l.dep) return { kind: 'wait', st: l.from, leg: l, tr: plan.trs[i - 1] };
      if (t <= l.arr) {
        const f = l.arr > l.dep ? (t - l.dep) / (l.arr - l.dep) : 1;
        const piece = lineAt(l, f, dir);
        return { kind: 'ride', f, leg: l, line: piece.line, piece };
      }
    }
    const l = L[L.length - 1];
    return { kind: 'end', st: l.to, leg: l };
  };
  const readout = (t, s) => {
    if (s.kind === 'ride') {
      const sp = SPECIAL_ZH[s.leg.special] ? ` · ${SPECIAL_ZH[s.leg.special]}` : '';
      return `${dt(t)} · ${s.line} ${s.leg.train}${sp} · ${N[s.leg.from]}→${N[s.leg.to]}${cfg.rideSuffix ? cfg.rideSuffix(s) : ''}`;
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
    const s = stateAt(tNow);
    const txt = readout(tNow, s);
    scrub.setAttribute('aria-valuetext', txt);
    readoutEl.textContent = txt;
    if (cfg.onTime) cfg.onTime(s, plan, dir);
    tl.cursor(tNow);
  };
  // at rest: the middle of the longest overnight wait (or of the night window)
  const restTime = cfg.restTime || ((pl) => {
    let best = null;
    for (const pc of pl.pieces) if (pc[0] >= 0 && (!best || pc[2] - pc[1] > best[2] - best[1])) best = pc;
    const t = best ? Math.round((best[1] + best[2]) / 2) : Math.round((W0 + W1) / 2);
    return Math.max(pl.start, Math.min(pl.end, t));
  });

  // ---------------------------------------------------------------- board
  const depId = cfg.depId || ((d, x) => `dep-${d.key}-${hm(x[0]).replace(':', '')}`);
  const nxNames = (list) => nxNamesOf(list, N);
  const nxStation = (nx) => nxNamesOf([nx], N);
  // the minutes inside the night window of the waits of the 'from' plans: 「在夜间时段（01:15–04:15）内只候车 5 分钟」
  const inWTxt = (list) => {
    const m = list.filter((x) => x.m !== 'full').flatMap((x) => x.u.map((u) => u[3]));
    if (!m.length) return '只在夜间时段的一部分候车';
    const lo = Math.min(...m), hi = Math.max(...m);
    return `在夜间时段（${hm(W0)}–${hm(W1)}）内只候车 ${lo === hi ? lo : `${lo}–${hi}`} 分钟`;
  };
  const nxOf = cfg.nxOf || ((d, i) => (d.D.plans && d.D.plans[i] && d.D.plans[i].nx) || null);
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
          const nx = nxOf(dir, i);
          const tags = (i === rec ? '<span class="tag rec">推荐</span>' : '') + (i === late ? '<span class="tag late">最晚</span>' : '') +
            (d[5] > 0 ? `<span class="tag crit" title="有 ${d[5]} 处关键衔接">!${d[5]}</span>` : '') +
            (nx ? `<span class="tag nx" aria-hidden="true">${STAR}</span>` : '');
          const lbl = `12/31 ${hm(d[0])} 出发，${dayZh(d[1])} ${hm(d[1])} 到达，全程 ${durZh(d[2])}${i === rec ? '，推荐' : ''}${i === late ? '，最晚可行的出发' : ''}${d[5] ? `，${d[5]} 处关键衔接` : ''}${nx ? `，${STAR} 需要在 ${esc([...new Set(nx.u.map((u) => N[u[0]]))].join('、'))} 候车` : ''}`;
          return `<button type="button" role="radio" id="${depId(dir, d)}" data-i="${i}" aria-checked="false" tabindex="-1" aria-label="${lbl}"><span class="d">${dn(hm(d[0]))}</span>${tags}</button>`;
        }).join('') + '</div></div>').join('') + '</div>';
    const r = deps[rec], lt = deps[late];
    const head = `12/31 ${hm(r[0])}，全程 ${durZh(r[2])}`;
    let how;
    if (dir.D.why === 2) {
      how = `这个方向每一个出发时刻途中都有关键衔接（错过就坐不完），所以先取关键衔接里最紧的一次余量最大的，再取到达最早、出发最晚的（这里是 ${head}，关键衔接最紧的余量 ${r[7]} 分）`;
    } else if (dir.D.why === 1) {
      how = `先排除途中有关键衔接（错过就坐不完）的出发时刻，再取到达最早的一批；同一批里先看「错过了只会晚到」的那些换乘，最紧的一次余量越大越好，一样大再取出发最晚的（这里是 ${head}，${r[11] >= 0 ? `这类换乘最紧的余量 ${r[11]} 分，比同一批里出发更晚的都宽` : '途中没有这类换乘'}）`;
    } else {
      how = `先排除途中有关键衔接（错过就坐不完）的出发时刻，再取到达最早的一批，同一批里取出发最晚、全程最短的（这里是 ${head}）`;
    }
    // ☆ legend: how many departures of this direction need a wait at an extra overnight station
    const nxs = deps.map((d, i) => nxOf(dir, i)).filter(Boolean);
    const star = nxs.length
      ? `带 ${STAR} 的 ${nxs.length} 班要在 ${nxNames(nxs)} 候车（${nxs.every((x) => x.m === 'full') ? '整夜候车' : nxs.some((x) => x.m === 'full') ? `有的整夜，有的${inWTxt(nxs)}` : inWTxt(nxs)}）：${thisSt(nxs)}不在 JR 公布的 6 个夜间运行线区内，本页默认按「可以在站内候车」计算。`
      : '';
    el('board-note').innerHTML = `点一个出发时刻，下面的数字、时间轴、地图和乘车表都会换成那一班的方案。「推荐」这样选：${how}。「最晚」是还能坐完全程的最后一个出发时刻（12/31 ${hm(lt[0])}，${dayZh(lt[1])} ${hm(lt[1])} 到）。「!」后面的数字是这个方案里关键衔接的个数。${star}` +
      (cfg.noteExtra ? cfg.noteExtra(dir) : '');
  };
  const chips = () => [...board.querySelectorAll('button[role="radio"]')];
  board.addEventListener('click', (e) => {
    const b = e.target.closest('button[data-i]'); if (b) select(+b.dataset.i);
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
    select(+list[j].dataset.i);
    list[j].focus();
  });

  // ---------------------------------------------------------------- tiles
  const tile = (k, v, sub, cls = '') => `<div class="pt-tile ${cls}"><span class="k">${k}</span><span class="v">${v}</span><span class="sub">${sub}</span></div>`;
  const renderTiles = () => {
    const pl = plan;
    let tight = null;
    for (const t of pl.trs) if (!tight || t.buf < tight.buf) tight = t;
    const critTs = pl.trs.filter((t) => t.crit);
    const night = pl.night >= 0 ? N[pl.night] : '—';
    const critTxt = critTs.length
      ? `其中最紧的余量 ${Math.min(...critTs.map((t) => t.buf))} 分`
      : '错过任何一班都还有补救办法';
    const prof = cfg.prof();
    const html = tile('出发', dn(hm(pl.start)), `12/31 <span class="jp">${N[dir.from]}</span>`) +
      tile('到达', dn(hm(pl.end)), `${dayZh(pl.end)} <span class="jp">${N[dir.to]}</span>`, 'red') +
      tile('全程时长', `${dn(String(Math.floor(pl.dur / 60)))}<span class="u">小时</span>${dn(pad(pl.dur % 60))}<span class="u">分</span>`, cfg.durSub(pl)) +
      tile('换乘次数', `${dn(String(pl.nTr))}<span class="u">次</span>`, `${pl.legs.length} 趟列车`) +
      tile('过夜车站', `<span class="jp">${esc(night)}</span>`, pl.night < 0 ? ''
        : nightWhere(pl.night) !== 'on' && pl.nx && pl.nx.u.some((u) => u[0] === pl.night) ? `${NIGHT_WHERE_ZH[nightWhere(pl.night)]}；${STAR} 按默认设定可以候车`
        : NIGHT_WHERE_ZH[nightWhere(pl.night)]) +
      tile('关键衔接', `${dn(String(critTs.length))}<span class="u">处</span>`, `${critTxt}；全程最紧的换乘余量 ${tight.buf} 分（<span class="jp">${N[tight.st]}</span>）`, critTs.length ? 'warn' : '') +
      (cfg.extraTiles ? cfg.extraTiles(pl, tile) : '') +
      (prof.default ? '' : belowTile(pl.trs, N, tile, stdZh));
    const box = el('tiles');
    box.innerHTML = html;
    // six tiles in a row; a seventh widens the row; more go on a second row
    const n = box.children.length;
    box.classList.toggle('n7', n === 7);
    box.classList.toggle('n2r', n > 7);
  };

  // ---------------------------------------------------------------- timeline
  const tl = makeTimeline(el('timeline'), {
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
    // lateNx: these values rely on waiting at an extra overnight station (the strict reading gives others)
    const nxTail = t.lateNx ? `<span class="nb">（${STAR} 要在 ${extraNames()} 夜间候车，按默认设定计算）</span>` : '';
    if (t.crit || feas <= t.dep) return `<span class="late">这一班就是还能坐完的最后一班${nxTail}</span>`;
    const day = (x) => (Math.floor(x / 1440) === Math.floor(t.dep / 1440) ? hm(x) : dt(x));
    const parts = [];
    if (same != null && same > t.dep) parts.push(`最晚 ${day(same)} 发仍同时到达`);
    if (feas != null && feasArr != null) {
      if (feas === same && feasArr === plan.end) parts.push('再晚就坐不完');
      else parts.push(`最晚 ${day(feas)} 发仍能坐完（${dt(feasArr)} 到）`);
    }
    // each clause stays on one line; a long line breaks after the "；"
    return parts.length ? `<span class="late">${parts.map((x) => `<span class="nb">${x}</span>`).join('；<wbr>')}${nxTail}</span>` : '';
  };
  const renderLegs = () => {
    const pl = plan;
    const rows = [];
    let day = 0;
    const dayRow = (d) => {
      if (d <= day) return;
      day = d;
      rows.push(`<tr class="dayrow"><td colspan="10"><span>${day === 1 ? '2027 年 1 月 1 日（元旦）' : `2027 年 1 月 ${day} 日`}</span></td></tr>`);
    };
    pl.legs.forEach((l, i) => {
      const tr = i > 0 ? pl.trs[i - 1] : null;
      if (tr && tr.arr < W1 && tr.dep > W0) {
        // F6: a night wait that starts on the next day comes after that day's separator
        dayRow(Math.floor(tr.arr / 1440));
        const inW = Math.min(tr.dep, W1) - Math.max(tr.arr, W0);
        const nu = nxAt(pl.nx, tr.st, tr.arr);
        rows.push(`<tr class="nightrow${nu ? ' nxrow' : ''}"><td>${nu ? `<span class="nxs" aria-hidden="true">${STAR}</span>` : ''}</td><td colspan="9"><div class="nr-in">夜间在 <span class="jp">${N[tr.st]}</span> 候车 ${Math.floor(tr.wait / 60) ? `${Math.floor(tr.wait / 60)} 小时 ` : ''}${tr.wait % 60} 分（${hm(tr.arr)}–${hm(tr.dep)}，其中 ${inW} 分在 ${hm(W0)}–${hm(W1)} 之内）${{ on: '，车站在 JR 公布的 6 个线区上', pass: '，车站在公布的线区内，但夜间列车不停' }[nightWhere(tr.st)] || ''}` +
          `${nu ? `<span class="nxnote">${STAR} 这个车站不在 JR 公布的 6 个夜间运行线区内，这里按本页默认的设定（可以在站内候车）计算</span>` : ''}</div></td></tr>`);
      }
      dayRow(Math.floor(l.dep / 1440));
      const arrDay = Math.floor(l.arr / 1440) > Math.floor(l.dep / 1440) ? `<span class="dd">${dayShort(l.arr)}</span>` : '';
      // a turn-back leg (station 9): out, back, or both when one train leaves one stretch and enters the next
      const out = l.lines.some((x) => x.tb === 1), back = l.lines.some((x) => x.tb === 2);
      const badge = (out ? '<span class="badge tbo">折返·去程</span>' : '') + (back ? '<span class="badge tbb">折返·回程</span>' : '') +
        (l.ltd ? '<span class="badge ltd">需特急券</span>' : '') +
        (SPECIAL_BADGE[l.special] || '');
      const dest = DEST_ZH[l.dest] || l.dest;
      const lines = l.lines.map((x) => `<span class="nb${x.tb ? ' tbp' : ''}"><span class="chip" style="background:${lineColor(x.line)}"></span>${esc(x.line)}${x.tb ? ` <small>${km1(x.km)} 折返</small>` : ''}</span>`).join('<span class="arr">→</span>');
      const cls = (out || back ? ' tbrow' : '') + (tr && tr.crit ? ' crit' : '') + (tr && tr.below ? ' below' : '');
      rows.push(`<tr class="leg${cls}" data-dep="${l.dep}"><td class="n">${i + 1}</td><td class="n t">${dn(hm(l.dep))}</td><td class="nowrap jp">${esc(N[l.from])}</td><td class="n t">${arrDay}${dn(hm(l.arr))}</td><td class="nowrap jp">${esc(N[l.to])}</td>` +
        `<td class="trn"><span class="no">${esc(l.train)}</span> ${TYPE_ZH[l.type] || esc(l.type)}${badge}<span class="dst">往 <span class="jp">${esc(plain(dest))}</span></span></td>` +
        `<td class="lines">${lines}</td><td class="n">${km1(l.km10)}</td>` +
        `<td class="n">${tr ? `${tr.wait}<span class="muted">/${tr.req}</span>${belowChip(tr, stdZh)}` : '<span class="muted">起点</span>'}</td>` +
        `<td class="mx">${tr ? missText(tr) + lateText(tr) : '<span class="muted">—</span>'}</td></tr>`);
    });
    el('legs').querySelector('tbody').innerHTML = rows.join('');
    const sumKm = pl.legs.reduce((a, l) => a + l.km10, 0);
    el('legs-title').textContent = `逐段乘车表：12/31 ${hm(pl.start)} 出发，${pl.legs.length} 趟列车，合计 ${km1(sumKm)} km`;
    el('legs').dataset.kmSum = km1(sumKm);
    el('legs-late-note').textContent = pl.trs.some((t) => t.late && t.late[1] != null)
      ? '；下面的小字是从这个车站最晚几点发车还能同时到达、还能坐完' : '';
  };

  // ---------------------------------------------------------------- selection
  function select(i) {
    stop();
    plan = cfg.plan(dir, i);
    chips().forEach((b) => {
      const on = +b.dataset.i === i;
      b.setAttribute('aria-checked', String(on));
      b.tabIndex = on ? 0 : -1;
    });
    const nxEl = el('nx');
    nxEl.hidden = !plan.nx;
    nxEl.innerHTML = plan.nx ? `<span class="nxs" aria-hidden="true">${STAR}</span> 这个方案${nxNeed(plan.nx, N, [W0, W1])}。${nxStation(plan.nx)} 不在 JR 公布的 6 个夜间运行线区内，本页按默认的设定（可以在站内候车）计算。` : '';
    renderTiles();
    renderLegs();
    root.querySelector(`#${cfg.sideId}`).innerHTML = cfg.side(plan, dir);
    tl.draw(plan, dir);
    scrub.min = plan.start; scrub.max = plan.end;
    setTime(restTime(plan));
    if (cfg.onSelect) cfg.onSelect(plan, dir);
  }
  // i: the departure to show (default: the recommended one)
  function setDir(d, i) {
    dir = d;
    if (cfg.onDir) cfg.onDir(dir);
    renderBoard();
    select(i != null && i >= 0 && i < dir.D.deps.length ? i : dir.D.rec);
  }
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

  return { setDir, select, setTime, stop, get plan() { return plan; }, get dir() { return dir; } };
}

// names of the extra stations a set of nx uses (normally just 拝島)
function nxNamesOf(list, N) { return [...new Set(list.flatMap((x) => x.u.map((u) => N[u[0]])))].map((n) => `<span class="jp">${esc(n)}</span>`).join('、'); }

// ==================================================================== timeline
// A ride piece with `tb` set (1 = out, 2 = back, station 9) gets a dashed mark above the bar, and a leg with `ltd`
// set is labelled 特急.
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
    svg.setAttribute('aria-label', `时间轴：12/31 ${hm(plan.start)} 出发，${dayZh(plan.end)} ${hm(plan.end)} 到达，共 ${plan.legs.length} 趟列车；01:15–04:15 是夜间时段`);
    // night window
    mk('rect', { x: X(W0), y: 24, width: X(W1) - X(W0), height: 76, class: 'tl-night' });
    mk('text', { x: (X(W0) + X(W1)) / 2, y: 17, 'text-anchor': 'middle', class: 'tl-nlbl' }).textContent = '夜间：整夜有车的只有 6 个线区';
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
    // F7: a plan that ends after midnight of 1/1 also gets the second midnight and its date
    if (plan.end > 2880) {
      mk('line', { x1: X(2880), x2: X(2880), y1: 24, y2: 126, class: 'tl-mid' });
      const room = W - mr - X(2880) >= 64;
      mk('text', { x: room ? X(2880) + 5 : W - mr, y: 138, 'text-anchor': room ? 'start' : 'end', class: 'tl-date' }).textContent = '1 月 2 日';
    }
    const L0 = plan.legs[0], L1 = plan.legs[plan.legs.length - 1];
    mk('text', { x: ml, y: 36, class: 'tl-end' }).textContent = `${name(L0.from)} ${hm(plan.start)} 发`;
    // an arrival after midnight of New Year's Day names its date
    mk('text', { x: W - mr, y: 36, 'text-anchor': 'end', class: 'tl-end' }).textContent = `${name(L1.to)} ${plan.end >= 2880 ? `${dayZh(plan.end)} ` : ''}${hm(plan.end)} 到`;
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
