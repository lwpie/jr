// Frontier ("mate") dynamic programme on a miniature 山手線/中央線 graph.
// Every step decides one edge (take / skip). States that look the same on the frontier are merged,
// keeping the longest. Verified against a brute-force DFS on load (console.assert).

const NS = 'http://www.w3.org/2000/svg';
const FREE = -1, SAT = -2, VS = -3, VT = -4;
const REDUCED = typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;

export function runFrontierDP(mini) {
  const n = mini.nodes.length, E = mini.edges, s = mini.s, t = mini.t;
  const first = new Array(n).fill(-1), last = new Array(n).fill(-1);
  E.forEach(([a, b], k) => {
    for (const v of [a, b]) { if (first[v] < 0) first[v] = k; last[v] = k; }
  });
  const steps = [];
  let frontier = [];
  let states = [{ m: {}, len: 0, cnt: 1, mask: 0 }];
  const done = { cnt: 0, best: -1, bestMask: 0, bestCnt: 0 };
  const keyOf = (st, fr) => fr.map((v) => v + ':' + st.m[v]).join(',');
  steps.push({ k: 0, frontier: [], states: states.map((x) => ({ ...x, m: { ...x.m } })), done: { ...done }, raw: 1 });

  E.forEach(([a, b, w], k) => {
    const entering = [a, b].filter((v) => first[v] === k);
    for (const v of entering) frontier.push(v);
    for (const st of states) for (const v of entering) st.m[v] = v === s ? VS : v === t ? VT : FREE;
    const next = [];
    let raw = 0;
    for (const st of states) {
      next.push(st); // skip edge
      const ma = st.m[a], mb = st.m[b];
      if (ma === SAT || mb === SAT) continue;
      if (ma === b) continue; // same fragment: would close a cycle
      const ea = ma === FREE ? a : ma, eb = mb === FREE ? b : mb;
      const m = { ...st.m };
      m[a] = ma === FREE ? null : SAT;
      m[b] = mb === FREE ? null : SAT;
      const len = st.len + w, mask = st.mask | (1 << k);
      if (ea < 0 && eb < 0) {
        // S* fragment meets T* fragment: a complete route, valid iff nothing else dangles
        let ok = true;
        for (const v of frontier) {
          const x = (v === a || v === b) ? SAT : m[v];
          if (x !== FREE && x !== SAT) { ok = false; break; }
        }
        if (ok) {
          done.cnt += st.cnt;
          if (len > done.best) { done.best = len; done.bestMask = mask; }
        }
        continue;
      }
      if (ea >= 0) m[ea] = eb;
      if (eb >= 0) m[eb] = ea;
      next.push({ m, len, cnt: st.cnt, mask });
    }
    // nodes whose last edge was this one leave the frontier
    const leaving = [a, b].filter((v) => last[v] === k);
    let surv = next.filter((st) => leaving.every((v) => st.m[v] === FREE || st.m[v] === SAT));
    frontier = frontier.filter((v) => !leaving.includes(v));
    for (const st of surv) { const m = { ...st.m }; for (const v of leaving) delete m[v]; st.m = m; }
    raw = surv.reduce((acc, st) => acc + st.cnt, 0);
    // merge identical frontier configurations, keep the longest
    const map = new Map();
    for (const st of surv) {
      const key = keyOf(st, frontier);
      const o = map.get(key);
      if (!o) map.set(key, { m: st.m, len: st.len, cnt: st.cnt, mask: st.mask, merged: 1 });
      else {
        o.cnt += st.cnt; o.merged += 1;
        if (st.len > o.len) { o.len = st.len; o.mask = st.mask; }
      }
    }
    states = [...map.values()].sort((x, y) => y.len - x.len);
    steps.push({
      k: k + 1, edge: k, frontier: frontier.slice(),
      states: states.map((x) => ({ ...x, m: { ...x.m } })), done: { ...done }, raw,
      preMerge: surv.length,
    });
  });
  return { steps, best: done.best, bestMask: done.bestMask, count: done.cnt };
}

export function bruteForce(mini) {
  const n = mini.nodes.length;
  const adj = Array.from({ length: n }, () => []);
  mini.edges.forEach(([a, b, w]) => { adj[a].push([b, w]); adj[b].push([a, w]); });
  let cnt = 0, best = -1;
  const seen = new Array(n).fill(false);
  const dfs = (u, len) => {
    if (u === mini.t) { cnt++; if (len > best) best = len; return; }
    for (const [v, w] of adj[u]) if (!seen[v]) { seen[v] = true; dfs(v, len + w); seen[v] = false; }
  };
  seen[mini.s] = true;
  dfs(mini.s, 0);
  return { cnt, best };
}

const km = (x) => (x / 10).toFixed(1);
// The dot-matrix face gives "." a full digit cell; .pt pulls the next digit back in.
const dn = (x) => km(x).replace('.', '<span class="pt">.</span>');

// Hand-placed coordinates for narrow screens (viewBox 400 x 460), so the whole network,
// including the start and the end, is visible without scrolling sideways.
const COMPACT = {
  vb: [400, 460],
  xy: {
    '赤羽': [178, 40], '池袋': [58, 132], '田端': [196, 132], '日暮里': [300, 116], '秋葉原': [292, 214],
    '神田': [292, 296], '錦糸町': [340, 300], '東京': [292, 392], '品川': [158, 428], '代々木': [66, 352],
    '新宿': [58, 240], '御茶ノ水': [170, 270],
  },
  // labels that the automatic placement would put on top of an edge
  lbl: {
    '田端': [0, 27, 'middle'], '神田': [-11, 20, 'end'], '錦糸町': [12, 5, 'start'], '御茶ノ水': [-8, -13, 'end'],
  },
};
const WIDE_LBL = { '御茶ノ水': [-4, 28, 'middle'], '田端': [0, 28, 'middle'], '神田': [-12, 20, 'end'], '品川': [13, 20, 'start'] };
// km labels that would sit on another edge: [dx, dy, anchor] from the edge midpoint
const WIDE_KM = { '東京-神田': [-9, 4, 'end'], '秋葉原-錦糸町': [28, -4, 'start'] };
const COMPACT_KM = { '東京-神田': [-9, 4, 'end'], '秋葉原-神田': [-9, 4, 'end'], '秋葉原-御茶ノ水': [-4, -10, 'middle'], '御茶ノ水-神田': [-50, 16, 'middle'] };

export class DPDemo {
  constructor(root, mini) {
    this.root = root; this.mini = mini;
    this.res = runFrontierDP(mini);
    const bf = bruteForce(mini);
    console.assert(bf.best === this.res.best && bf.cnt === this.res.count,
      'frontier DP disagrees with brute force', bf, this.res.best, this.res.count);
    this.bf = bf;
    this.k = 0; this.sel = 0; this.timer = null;
    this._build();
    this.go(0);
  }

  _build() {
    const { nodes, xy, edges, s, t } = this.mini;
    const mini = this.mini;
    const N = this.res.steps.length - 1;
    this.root.classList.add('dpdemo');
    this.root.innerHTML = `
      <div class="dp-ctrl">
        <button type="button" id="dp-prev" data-a="prev">上一步</button>
        <button type="button" id="dp-next" data-a="next">下一步</button>
        <button type="button" id="dp-auto" data-a="auto" aria-pressed="false">自动播放</button>
        <label for="dp-step">步骤</label>
        <input type="range" id="dp-step" min="0" max="${N}" step="1" value="0">
      </div>
      <div class="dp-grid">
        <figure class="dp-svg" style="margin:0">
          <div class="dp-scroll"><svg viewBox="0 0 ${(mini.vb || [560, 390]).join(' ')}" preserveAspectRatio="xMidYMid meet" role="img" aria-label="东京到神田的迷你铁路网，${nodes.length} 个车站、${edges.length} 段区间"></svg></div>
          <figcaption>${nodes.length} 个车站、${edges.length} 段区间。每段旁边写着「处理顺序 · 公里数」，里程是真实的営業キロ。实心点是起点 東京 和终点 神田。绿色粗线是正在决定的那一段，灰色虚线是已经决定过的，彩色粗线是所选状态用了的，虚线圈是此刻的前沿车站。</figcaption>
        </figure>
        <div>
          <div class="dp-counters">
            <div><span class="v" data-c="k">0/${N}</span><span class="k">已处理的边</span></div>
            <div><span class="v" data-c="n">1</span><span class="k">合并后状态数</span></div>
            <div><span class="v" data-c="m">1</span><span class="k">不合并的话要记的选法</span></div>
          </div>
          <p class="dp-step" aria-live="polite"></p>
          <p class="dp-head">存活的状态（按目前最长排序，点一下看它选了哪些边）</p>
          <ul class="dp-chips"></ul>
          <div class="dp-done"></div>
        </div>
      </div>`;
    const svg = this.root.querySelector('svg');
    this.svg = svg;
    const mk = (tag, attrs, parent = svg) => { const e = document.createElementNS(NS, tag); for (const a in attrs) e.setAttribute(a, attrs[a]); parent.appendChild(e); return e; };
    this.edgeEls = edges.map(() => mk('line', { class: 'dp-edge' }));
    this.kmEls = edges.map(([, , w], k) => { const t = mk('text', { class: 'km lbl' }); t.textContent = `${k + 1}·${km(w)}`; return t; });
    this.ringEls = nodes.map(() => mk('circle', { r: 13, class: 'dp-ring', style: 'display:none' }));
    this.nodeEls = nodes.map((_, i) => mk('circle', { r: 7, class: i === s || i === t ? 'dp-node dp-term' : 'dp-node' }));
    this.nameEls = nodes.map((name, i) => {
      const tag = i === s ? '（起）' : i === t ? '（终）' : '';
      const e = mk('text', { class: 'lbl', 'font-weight': tag ? 700 : 400 });
      e.textContent = name + tag;
      return e;
    });
    this.mq = typeof matchMedia === 'function' ? matchMedia('(max-width: 560px)') : null;
    if (this.mq) this.mq.addEventListener('change', () => this._place());
    this._place();

    this.root.querySelector('.dp-ctrl').addEventListener('click', (e) => {
      const b = e.target.closest('button'); if (!b) return;
      if (b.dataset.a === 'prev') { this.stop(); this.go(this.k - 1); }
      if (b.dataset.a === 'next') { this.stop(); this.go(this.k + 1); }
      if (b.dataset.a === 'auto') { this.timer ? this.stop() : this.auto(); }
    });
    this.range = this.root.querySelector('#dp-step');
    this.range.addEventListener('input', () => { this.stop(); this.go(+this.range.value); });
    this.chips = this.root.querySelector('.dp-chips');
    this.chips.addEventListener('click', (e) => {
      const b = e.target.closest('button[data-i]'); if (!b) return;
      this.sel = +b.dataset.i; this._draw();
    });
  }

  // Position every drawn element for the wide or the compact layout.
  _place() {
    const { nodes, edges } = this.mini;
    const compact = !!(this.mq && this.mq.matches);
    const xy = compact ? nodes.map((n) => COMPACT.xy[n]) : this.mini.xy;
    const [vw, vh] = compact ? COMPACT.vb : (this.mini.vb || [560, 390]);
    const cx = vw / 2, cy = vh / 2 + (compact ? 0 : 5);
    this.svg.setAttribute('viewBox', `0 0 ${vw} ${vh}`);
    this.root.classList.toggle('compact', compact);
    const set = (e, a) => { for (const k in a) e.setAttribute(k, a[k]); };
    edges.forEach(([a, b], k) => {
      set(this.edgeEls[k], { x1: xy[a][0], y1: xy[a][1], x2: xy[b][0], y2: xy[b][1] });
      const mx = (xy[a][0] + xy[b][0]) / 2, my = (xy[a][1] + xy[b][1]) / 2;
      const dx = xy[b][0] - xy[a][0], dy = xy[b][1] - xy[a][1], L = Math.hypot(dx, dy) || 1;
      let nx = -dy / L, ny = dx / L;
      if ((mx - cx) * nx + (my - cy) * ny < 0) { nx = -nx; ny = -ny; }
      // beside a steep edge the label is anchored at its near end, so it never sits on the line
      const kf = (compact ? COMPACT_KM : WIDE_KM)[`${nodes[a]}-${nodes[b]}`];
      if (kf) set(this.kmEls[k], { x: (mx + kf[0]).toFixed(1), y: (my + kf[1]).toFixed(1), 'text-anchor': kf[2] });
      else if (Math.abs(nx) > 0.8) set(this.kmEls[k], { x: (mx + nx * 9).toFixed(1), y: (my + 4).toFixed(1), 'text-anchor': nx > 0 ? 'start' : 'end' });
      else {
        // a centred label needs more room beside a diagonal edge than beside a flat one
        const off = 12 + 22 * Math.abs(nx * ny);
        set(this.kmEls[k], { x: (mx + nx * off).toFixed(1), y: (my + ny * off + 4).toFixed(1), 'text-anchor': 'middle' });
      }
    });
    nodes.forEach((name, i) => {
      const [x, y] = xy[i];
      set(this.ringEls[i], { cx: x, cy: y });
      set(this.nodeEls[i], { cx: x, cy: y });
      const dx = x - cx, dy = y - cy, L = Math.hypot(dx, dy) || 1;
      let lx = x + dx / L * 26, ly = y + dy / L * 22 + 5;
      let anchor = Math.abs(dx / L) < 0.35 ? 'middle' : dx > 0 ? 'start' : 'end';
      if (anchor === 'start') lx = x + 14;
      if (anchor === 'end') lx = x - 14;
      const fix = (compact ? COMPACT.lbl : WIDE_LBL)[name];
      if (fix) { lx = x + fix[0]; ly = y + fix[1]; anchor = fix[2]; }
      set(this.nameEls[i], { x: lx.toFixed(1), y: ly.toFixed(1), 'text-anchor': anchor });
    });
  }

  auto() {
    const btn = this.root.querySelector('[data-a="auto"]');
    if (this.k >= this.res.steps.length - 1) this.go(0);
    btn.setAttribute('aria-pressed', 'true'); btn.textContent = '暂停';
    this.timer = setInterval(() => {
      if (this.k >= this.res.steps.length - 1) { this.stop(); return; }
      this.go(this.k + 1);
    }, REDUCED ? 2200 : 1500);
  }
  stop() {
    clearInterval(this.timer); this.timer = null;
    const btn = this.root.querySelector('[data-a="auto"]');
    btn.setAttribute('aria-pressed', 'false'); btn.textContent = '自动播放';
  }

  describe(st) {
    const { nodes, s, t } = this.mini;
    const parts = [];
    const sat = [];
    for (const key of Object.keys(st.m)) {
      const v = +key, x = st.m[v];
      if (x === SAT) sat.push(nodes[v]);
      else if (x === VS) { if (v !== s) parts.push(`${nodes[s]}⋯${nodes[v]}`); }
      else if (x === VT) { if (v !== t) parts.push(`${nodes[v]}⋯${nodes[t]}`); }
      else if (x >= 0 && v < x) parts.push(`${nodes[v]}⋯${nodes[x]}`);
    }
    let txt = parts.length ? parts.join('，') + (parts.length > 1 ? ` 共 ${parts.length} 段` : ' 一段') : '还没选任何边';
    return txt;
  }

  go(k) {
    const N = this.res.steps.length - 1;
    this.k = Math.max(0, Math.min(N, k));
    this.range.value = this.k;
    this.sel = 0;
    const step = this.res.steps[this.k];
    const r = this.root;
    r.querySelector('[data-c="k"]').textContent = `${this.k}/${N}`;
    r.querySelector('[data-c="n"]').textContent = step.states.length;
    r.querySelector('[data-c="m"]').textContent = step.raw;
    r.querySelector('[data-a="prev"]').disabled = this.k === 0;
    r.querySelector('[data-a="next"]').disabled = this.k === N;
    const { nodes, edges } = this.mini;
    let txt;
    if (this.k === 0) txt = `还没开始。接下来按编号 1→${N} 逐条决定每段区间「用」还是「不用」。`;
    else {
      const [a, b, w] = edges[step.edge];
      const fr = step.frontier.map((v) => nodes[v]).join('、') || '（空）';
      txt = `第 ${this.k} 步：决定 <b>${nodes[a]}–${nodes[b]}</b>（${km(w)} km）用不用。现在的前沿车站：${fr}。`;
      if (step.preMerge > step.states.length) txt += `有 ${step.preMerge - step.states.length} 个状态和别的状态前沿一样，被合并掉了。`;
      if (this.k === N) txt = `全部 ${N} 条边处理完，前沿已经清空。每条合法路线都在接通的那一步记了下来，其中最长的就是答案。`;
    }
    r.querySelector('.dp-step').innerHTML = txt;
    // chips
    const lis = step.states.map((st, i) => {
      const merged = st.merged > 1 ? `<span class="x">（合并了 ${st.merged} 个）</span>` : '';
      return `<li><button type="button" id="dp-state-${i}" data-i="${i}" class="${i === 0 ? 'best' : ''}" aria-pressed="${i === this.sel}">${this.describe(st)} · <span class="km">${km(st.len)}</span> km${merged}</button></li>`;
    });
    this.chips.innerHTML = lis.join('') || '<li class="muted" style="font-size:13px">没有未完成的状态了。</li>';
    const d = step.done;
    r.querySelector('.dp-done').innerHTML = d.cnt
      ? `已完成的路线：<b>${d.cnt}</b> 条，${this.k === N ? '最长' : '目前最长'} <span class="km">${dn(d.best)}</span> km${this.k === N ? `<span class="chk">暴力搜索核对：${this.bf.cnt} 条，最长 ${km(this.bf.best)} km，${this.bf.cnt === d.cnt && this.bf.best === d.best ? '一致' : '不一致'}。</span>` : ''}`
      : '已完成的路线：还没有。';
    this._draw();
  }

  _draw() {
    const step = this.res.steps[this.k];
    const N = this.res.steps.length - 1;
    let pick = 0;
    if (this.k === N) pick = this.res.bestMask;
    else if (step.states[this.sel]) pick = step.states[this.sel].mask;
    this.edgeEls.forEach((e, k) => {
      let c = 'dp-edge';
      if (k < this.k && !(k === step.edge && this.k < N)) c += ' done';
      if (k === step.edge && this.k > 0 && this.k < N) c += ' cur';
      if (pick & (1 << k)) c += ' pick';
      e.setAttribute('class', c);
    });
    const fr = new Set(step.frontier);
    this.ringEls.forEach((e, i) => { e.style.display = fr.has(i) ? '' : 'none'; });
    this.chips.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(+b.dataset.i === this.sel)));
  }
}
