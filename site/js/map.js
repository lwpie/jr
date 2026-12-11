// RailMap — SVG map of the 東京近郊区間 network built from core.json.
// Geometry lives in one transformed <g> (static paths, built once, non-scaling strokes);
// labels, markers and nodes are recomputed in screen space whenever the view changes.

const NS = 'http://www.w3.org/2000/svg';
const LAT0 = 35.9;
const COS0 = Math.cos(LAT0 * Math.PI / 180);
const S = 1000; // geo units per degree
const REDUCED = typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;

const PRESETS = {
  all: null, // computed from data
  metro: [139.25, 35.25, 140.35, 36.08],
  center: [139.60, 35.58, 139.92, 35.78],
};

let uid = 0;

function el(tag, attrs, parent) {
  const e = document.createElementNS(NS, tag);
  if (attrs) for (const k in attrs) e.setAttribute(k, attrs[k]);
  if (parent) parent.appendChild(e);
  return e;
}
function h(tag, attrs, html) {
  const e = document.createElement(tag);
  if (attrs) for (const k in attrs) e.setAttribute(k, attrs[k]);
  if (html != null) e.innerHTML = html;
  return e;
}

export class RailMap {
  constructor(root, core, opts = {}) {
    this.root = root;
    this.core = core;
    this.opts = Object.assign({ preset: 'all', controls: true, playable: false, legend: null, label: '铁路网地图', wide: false, strong: false }, opts);
    this.id = 'rm' + (++uid);
    const st = core.st;
    this.n = st.name.length;
    this.gx = new Float64Array(this.n);
    this.gy = new Float64Array(this.n);
    for (let i = 0; i < this.n; i++) {
      this.gx[i] = (st.lng[i] - 139.75) * COS0 * S;
      this.gy[i] = -(st.lat[i] - LAT0) * S;
    }
    this.layers = { night: false, contracted: false, labels: true, base: true };
    this.route = null;
    this.endpoints = null;
    this.view = { k: 1, tx: 0, ty: 0 };
    this.w = 600; this.h = 450;
    this.pointers = new Map();
    this.play_t = 0; this.playing = false;
    this.junctionSet = new Set(core.jgraph.nodes);
    this.priority = core.priorityLabels;
    // adjacency lines for tooltips
    this.stLines = Array.from({ length: this.n }, () => new Set());
    for (const [a, b, , li] of core.seg) { this.stLines[a].add(core.lines[li]); this.stLines[b].add(core.lines[li]); }
    this.segKm = new Map();
    for (const [a, b, km] of core.seg) { this.segKm.set(a * 1000 + b, km); this.segKm.set(b * 1000 + a, km); }
    this._build();
    this._bind();
    this._resize();
    this.setView(this.opts.preset);
    if (opts.route) this.setRoute(opts.route, { animate: false });
  }

  // ---------- construction ----------
  _build() {
    const o = this.opts;
    this.root.classList.add('railmap');
    if (o.wide) this.root.classList.add('wide');
    if (o.strong) this.root.classList.add('rm-strong');
    this.stage = h('div', { class: 'rm-stage', tabindex: '0', 'aria-describedby': this.id + '-help' });
    this.svg = el('svg', { role: 'img', 'aria-label': o.label, preserveAspectRatio: 'none' });
    this.stage.appendChild(this.svg);
    this.geo = el('g', { class: 'rm-geo' }, this.svg);
    this.over = el('g', { class: 'rm-over' }, this.svg);

    const core = this.core;
    const P = (i) => `${this.gx[i].toFixed(1)},${this.gy[i].toFixed(1)}`;
    let dMain = '', dChiho = '';
    for (const [a, b, , , ch] of core.seg) {
      const s = `M${P(a)}L${P(b)}`;
      if (ch) dChiho += s; else dMain += s;
    }
    this.gBase = el('g', {}, this.geo);
    el('path', { d: dMain, class: 'rm-base', 'vector-effect': 'non-scaling-stroke' }, this.gBase);
    el('path', { d: dChiho, class: 'rm-base chiho', 'vector-effect': 'non-scaling-stroke' }, this.gBase);

    let dNight = '';
    for (const k of core.night.seg) { const [a, b] = core.seg[k]; dNight += `M${P(a)}L${P(b)}`; }
    this.gNight = el('g', { style: 'display:none' }, this.geo);
    el('path', { d: dNight, class: 'rm-night', 'vector-effect': 'non-scaling-stroke' }, this.gNight);

    let dCore = '', dDead = '';
    for (const c of core.jgraph.chains) {
      const s = 'M' + c.st.map(P).join('L');
      if (c.dead) dDead += s; else dCore += s;
    }
    this.gContr = el('g', { style: 'display:none' }, this.geo);
    el('path', { d: dDead, class: 'rm-dead', 'vector-effect': 'non-scaling-stroke' }, this.gContr);
    el('path', { d: dCore, class: 'rm-core', 'vector-effect': 'non-scaling-stroke' }, this.gContr);

    this.gRoute = el('g', {}, this.geo);
    this.pTrack = el('path', { class: 'rm-track', 'vector-effect': 'non-scaling-stroke', d: '' }, this.gRoute);
    this.pCasing = el('path', { class: 'rm-casing', 'vector-effect': 'non-scaling-stroke', d: '' }, this.gRoute);
    this.pRoute = el('path', { class: 'rm-route', 'vector-effect': 'non-scaling-stroke', d: '' }, this.gRoute);
    this.pExtra = el('path', { class: 'rm-extra', 'vector-effect': 'non-scaling-stroke', d: '' }, this.gRoute);

    this.tip = h('div', { class: 'rm-tip', hidden: '' });
    this.hud = h('div', { class: 'rm-hud', hidden: '', 'aria-live': 'off' });
    this.stage.appendChild(this.tip);
    this.stage.appendChild(this.hud);
    this.root.appendChild(this.stage);
    // The key sits under the map, never on top of it, so it cannot cover a route end or a label.
    if (o.legend) { this.legend = h('div', { class: 'rm-legend' }, o.legend); this.root.appendChild(this.legend); }

    const help = h('p', { id: this.id + '-help', class: 'sr-only' },
      '地图可用方向键平移，加号和减号键缩放。');
    this.root.appendChild(help);

    if (o.controls) {
      const c = h('div', { class: 'rm-controls' });
      // every control gets a stable id derived from the map's own container id
      const pid = this.root.id || this.id;
      c.innerHTML = `
        <span class="grp" role="group" aria-label="视图">
          <button type="button" id="${pid}-view-all" data-v="all">全域</button><button type="button" id="${pid}-view-metro" data-v="metro">首都圈</button><button type="button" id="${pid}-view-center" data-v="center">都心</button>
        </span>
        <span class="grp" role="group" aria-label="缩放">
          <button type="button" id="${pid}-zoom-in" data-z="in" aria-label="放大">+</button><button type="button" id="${pid}-zoom-out" data-z="out" aria-label="缩小">−</button><button type="button" id="${pid}-zoom-reset" data-z="reset">复位</button>
        </span>
        <button type="button" id="${pid}-free" class="rm-free" aria-pressed="false">移动地图</button>
        ${o.playable ? `<button type="button" id="${pid}-play" class="play" aria-pressed="false">沿线播放</button>` : ''}
        <span class="sp"></span>
        <span class="hint">拖动平移 · Ctrl + 滚轮缩放 · 悬停看站名</span>`;
      this.root.appendChild(c);
      this.controls = c;
      c.addEventListener('click', (e) => {
        const b = e.target.closest('button');
        if (!b) return;
        if (b.dataset.v) this.setView(b.dataset.v);
        else if (b.dataset.z === 'in') this._zoomAt(this.w / 2, this.h / 2, 1.6);
        else if (b.dataset.z === 'out') this._zoomAt(this.w / 2, this.h / 2, 1 / 1.6);
        else if (b.dataset.z === 'reset') this.route ? this.fitRoute() : this.setView(this.opts.preset);
        else if (b.classList.contains('rm-free')) {
          const on = b.getAttribute('aria-pressed') !== 'true';
          b.setAttribute('aria-pressed', String(on));
          this.stage.classList.toggle('free', on);
        } else if (b.classList.contains('play')) {
          this.playing ? this.pause() : this.play();
        }
      });
      this.playBtn = c.querySelector('.play');
    }
  }

  _bind() {
    const stg = this.stage;
    this._ro = new ResizeObserver(() => this._resize(true));
    this._ro.observe(stg);

    stg.addEventListener('wheel', (e) => {
      if (!(e.ctrlKey || e.metaKey || this.engaged)) return;
      e.preventDefault();
      const r = stg.getBoundingClientRect();
      const f = Math.exp(-e.deltaY * (e.deltaMode === 1 ? 0.05 : 0.0022));
      this._zoomAt(e.clientX - r.left, e.clientY - r.top, f);
    }, { passive: false });

    stg.addEventListener('pointerdown', (e) => {
      if (e.button !== undefined && e.button !== 0 && e.pointerType === 'mouse') return;
      this.engaged = e.pointerType === 'mouse';
      const r = stg.getBoundingClientRect();
      this.pointers.set(e.pointerId, { x: e.clientX - r.left, y: e.clientY - r.top, x0: e.clientX, y0: e.clientY, mouse: e.pointerType === 'mouse' });
      this.moved = false;
      if (e.pointerType === 'mouse' || this.pointers.size >= 2 || stg.classList.contains('free')) {
        try { stg.setPointerCapture(e.pointerId); } catch (_) { /* ignore */ }
      }
    });
    stg.addEventListener('pointermove', (e) => {
      const r = stg.getBoundingClientRect();
      const x = e.clientX - r.left, y = e.clientY - r.top;
      const p = this.pointers.get(e.pointerId);
      if (!p) { if (e.pointerType === 'mouse') this._hover(x, y); return; }
      if (this.pointers.size === 1) {
        const dx = x - p.x, dy = y - p.y;
        if (Math.abs(e.clientX - p.x0) + Math.abs(e.clientY - p.y0) > 4) this.moved = true;
        // One finger pans the map only after 「移动地图」 is on; otherwise that gesture belongs to the page.
        const canPan = p.mouse || stg.classList.contains('free');
        if (this.moved && canPan) {
          stg.classList.add('dragging');
          this.target = null;
          this.view.tx += dx; this.view.ty += dy;
          this._apply();
          this._hideTip();
        }
        p.x = x; p.y = y;
      } else if (this.pointers.size === 2) {
        const [a, b] = [...this.pointers.values()];
        const d0 = Math.hypot(a.x - b.x, a.y - b.y);
        p.x = x; p.y = y;
        const d1 = Math.hypot(a.x - b.x, a.y - b.y);
        const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2;
        if (d0 > 0) this._zoomAt(mx, my, d1 / d0);
        this.moved = true;
        e.preventDefault();
      }
    });
    const up = (e) => {
      const p = this.pointers.get(e.pointerId);
      this.pointers.delete(e.pointerId);
      stg.classList.remove('dragging');
      if (p && !this.moved && e.type === 'pointerup') {
        const r = stg.getBoundingClientRect();
        this._hover(e.clientX - r.left, e.clientY - r.top, true);
      }
    };
    stg.addEventListener('pointerup', up);
    stg.addEventListener('pointercancel', up);
    stg.addEventListener('pointerleave', (e) => { if (e.pointerType === 'mouse') { this.engaged = false; this._hideTip(); } });
    stg.addEventListener('keydown', (e) => {
      const step = 60;
      const m = { ArrowLeft: [step, 0], ArrowRight: [-step, 0], ArrowUp: [0, step], ArrowDown: [0, -step] }[e.key];
      if (m) { this.target = null; this.view.tx += m[0]; this.view.ty += m[1]; this._apply(); e.preventDefault(); }
      else if (e.key === '+' || e.key === '=') { this._zoomAt(this.w / 2, this.h / 2, 1.5); e.preventDefault(); }
      else if (e.key === '-' || e.key === '_') { this._zoomAt(this.w / 2, this.h / 2, 1 / 1.5); e.preventDefault(); }
    });
  }

  _resize(keep) {
    const r = this.stage.getBoundingClientRect();
    const w = Math.max(200, Math.round(r.width)), hh = Math.max(200, Math.round(r.height));
    if (w === this.w && hh === this.h && keep) return;
    let bbox = null;
    if (keep && !this.target) bbox = this._visibleBBox();
    this.w = w; this.h = hh; this.kAll = null;
    this.svg.setAttribute('viewBox', `0 0 ${w} ${hh}`);
    if (this.target) this._fitGeo(this.target[0], this.target[1]);
    else if (bbox) this._fitGeo(bbox, 0); else this._apply();
  }

  // ---------- view ----------
  _visibleBBox() {
    const { k, tx, ty } = this.view;
    return [(0 - tx) / k, (0 - ty) / k, (this.w - tx) / k, (this.h - ty) / k];
  }
  _fitGeo([x0, y0, x1, y1], pad = 24) {
    const w = this.w - 2 * pad, hh = this.h - 2 * pad;
    const k = Math.min(w / Math.max(1e-6, x1 - x0), hh / Math.max(1e-6, y1 - y0));
    this.view.k = k;
    this.view.tx = this.w / 2 - k * (x0 + x1) / 2;
    this.view.ty = this.h / 2 - k * (y0 + y1) / 2;
    this._apply();
  }
  _bboxOf(idx) {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const i of idx) {
      const x = this.gx[i], y = this.gy[i];
      if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
    }
    return [x0, y0, x1, y1];
  }
  _lnglatBox([lng0, lat0, lng1, lat1]) {
    return [(lng0 - 139.75) * COS0 * S, -(lat1 - LAT0) * S, (lng1 - 139.75) * COS0 * S, -(lat0 - LAT0) * S];
  }
  setView(v) {
    let box;
    if (Array.isArray(v)) box = this._lnglatBox(v);
    else if (v === 'route' && this.route) return this.fitRoute();
    else if (PRESETS[v]) box = this._lnglatBox(PRESETS[v]);
    else box = this._bboxOf([...Array(this.n).keys()]);
    this.target = [box, 24];
    this._fitGeo(box);
  }
  fitRoute() {
    if (!this.route || !this.route.length) return this.setView('all');
    this.target = [this._bboxOf(this.route), 30];
    this._fitGeo(this.target[0], 30);
  }
  // Fit the view to a few stations plus some context around them (ctxDeg in degrees).
  fitStations(idx, ctxDeg = 0.03) {
    if (!idx || !idx.length) return this.fitRoute();
    const [x0, y0, x1, y1] = this._bboxOf(idx);
    const m = ctxDeg * S;
    this.target = [[x0 - m, y0 - m, x1 + m, y1 + m], 24];
    this._fitGeo(this.target[0], 24);
  }
  _baseK() {
    if (!this.kAll) {
      const [x0, y0, x1, y1] = this._bboxOf([...Array(this.n).keys()]);
      this.kAll = Math.min((this.w - 48) / (x1 - x0), (this.h - 48) / (y1 - y0));
    }
    return this.kAll;
  }
  _zoomAt(sx, sy, f) {
    this.target = null;
    const kmin = this._baseK() * 0.6, kmax = this._baseK() * 60;
    const k1 = Math.min(kmax, Math.max(kmin, this.view.k * f));
    f = k1 / this.view.k;
    this.view.tx = sx - (sx - this.view.tx) * f;
    this.view.ty = sy - (sy - this.view.ty) * f;
    this.view.k = k1;
    this._apply();
  }
  _apply() {
    const { k, tx, ty } = this.view;
    this.geo.setAttribute('transform', `matrix(${k} 0 0 ${k} ${tx} ${ty})`);
    if (!this._raf) this._raf = requestAnimationFrame(() => { this._raf = 0; this._overlay(); });
  }
  sx(i) { return this.gx[i] * this.view.k + this.view.tx; }
  sy(i) { return this.gy[i] * this.view.k + this.view.ty; }

  // ---------- layers & route ----------
  setLayer(name, on) {
    this.layers[name] = !!on;
    if (name === 'night') { this.gNight.style.display = on ? '' : 'none'; this.root.classList.toggle('rm-night-on', !!on); }
    if (name === 'contracted') {
      this.gContr.style.display = on ? '' : 'none';
      this.gBase.style.opacity = on ? '0.35' : '';
    }
    if (name === 'base') this.gBase.style.display = on ? '' : 'none';
    this._overlay();
  }
  setEndpoints(a, b) { this.endpoints = (a == null) ? null : [a, b]; this._overlay(); }
  _routeD(list) {
    if (!list || list.length < 2) return '';
    return 'M' + list.map((i) => `${this.gx[i].toFixed(1)},${this.gy[i].toFixed(1)}`).join('L');
  }
  // A second stroke over part of the route (e.g. the loop of a 6の字 route), drawn above the route.
  setExtra(list) { this.pExtra.setAttribute('d', this._routeD(list)); }
  // The same stroke for several separate pieces (e.g. the turn-back stretches of a plan).
  setExtras(lists) { this.pExtra.setAttribute('d', (lists || []).map((l) => this._routeD(l)).join('')); }

  // Highlighted stretches with a numbered marker each (the turn-back sections). items: [{id, st: [station
  // indices in order], n: marker text, grey: bool, tip: HTML (already escaped by the caller)}]. Hover or tap
  // on a stretch or its marker shows its tip; a tap (or click) calls onPick(id).
  setSections(items, onPick) {
    if (this.gSec) this.gSec.remove();
    this.sections = items && items.length ? items : null;
    this.onSection = onPick || null;
    this.selSec = null;
    this.gSec = el('g', { class: 'rm-secs' });
    this.geo.insertBefore(this.gSec, this.gRoute);
    if (this.sections) {
      for (const s of this.sections) {
        const d = this._routeD(s.st);
        el('path', { d, class: 'rm-sec-case', 'vector-effect': 'non-scaling-stroke' }, this.gSec);
        s.path = el('path', { d, class: 'rm-sec' + (s.grey ? ' grey' : ''), 'vector-effect': 'non-scaling-stroke' }, this.gSec);
        let L = 0;
        for (let i = 1; i < s.st.length; i++) L += Math.hypot(this.gx[s.st[i]] - this.gx[s.st[i - 1]], this.gy[s.st[i]] - this.gy[s.st[i - 1]]);
        s.geoLen = L;
      }
    }
    this._overlay();
  }
  selectSection(id) {
    this.selSec = id;
    if (this.sections) for (const s of this.sections) s.path.classList.toggle('sel', s.id === id);
    // the selected stretch is drawn last, so it stays on top where two stretches share track
    const s = this.sections && this.sections.find((x) => x.id === id);
    if (s) { this.gSec.appendChild(s.path); }
    this._overlay();
  }
  // Fit the view to one stretch unless it is already comfortably in view.
  showSection(id, ctxDeg = 0.09) {
    const s = this.sections && this.sections.find((x) => x.id === id);
    if (!s) return;
    const inV = s.st.every((i) => { const x = this.sx(i), y = this.sy(i); return x > 20 && y > 20 && x < this.w - 20 && y < this.h - 20; });
    if (inV) return;
    const [x0, y0, x1, y1] = this._bboxOf(s.st);
    const m = ctxDeg * S;
    this.target = [[x0 - m, y0 - m, x1 + m, y1 + m], 24];
    this._fitGeo(this.target[0], 24);
  }
  _secAt(x, y, r) {
    if (!this.sections) return null;
    // a marker wins over the stroke under it
    for (const m of this._secMarks || []) if (Math.hypot(m.x - x, m.y - y) <= 12) return this.sections.find((s) => s.id === m.id);
    let best = null, bd = r;
    for (const s of this.sections) {
      for (let i = 1; i < s.st.length; i++) {
        const ax = this.sx(s.st[i - 1]), ay = this.sy(s.st[i - 1]), bx = this.sx(s.st[i]), by = this.sy(s.st[i]);
        const dx = bx - ax, dy = by - ay, L2 = dx * dx + dy * dy;
        const t = L2 ? Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / L2)) : 0;
        const d = Math.hypot(ax + t * dx - x, ay + t * dy - y);
        // where two stretches share track, the shorter (more specific) one wins
        if (d < bd - 0.5 || (best && Math.abs(d - bd) <= 0.5 && s.geoLen < best.geoLen)) { bd = d; best = s; }
      }
    }
    return best;
  }

  // Timetable mode: the whole route as a thin track, the part already ridden (up to `km10` along the
  // route) as the route stroke, and the train dot at that point. A revisited station is fine: the
  // geometry follows the list order, never a lookup by station.
  setTrack(list) {
    this.setRoute(list);
    this.pTrack.setAttribute('d', this._routeD(this.route));
    this.pRoute.setAttribute('d', ''); this.pCasing.setAttribute('d', '');
    this.showTrain = false;
  }
  setProgressKm(km10) {
    const cum = this.cum, r = this.route;
    if (!r || !cum) return;
    km10 = Math.max(0, Math.min(cum[cum.length - 1], km10));
    let lo = 0, hi = cum.length - 1;
    while (lo < hi - 1) { const m = (lo + hi) >> 1; if (cum[m] <= km10) lo = m; else hi = m; }
    const seg = cum[hi] - cum[lo];
    const f = seg > 0 ? Math.max(0, Math.min(1, (km10 - cum[lo]) / seg)) : 0;
    const x = this.gx[r[lo]] + (this.gx[r[hi]] - this.gx[r[lo]]) * f;
    const y = this.gy[r[lo]] + (this.gy[r[hi]] - this.gy[r[lo]]) * f;
    const pts = r.slice(0, lo + 1).map((i) => `${this.gx[i].toFixed(1)},${this.gy[i].toFixed(1)}`);
    pts.push(`${x.toFixed(1)},${y.toFixed(1)}`);
    const d = 'M' + pts.join('L');
    this.pRoute.setAttribute('d', d); this.pCasing.setAttribute('d', d);
    this.trainGeo = [x, y];
    this.showTrain = true;
    this._overlay();
  }

  setRoute(list, opt = {}) {
    this.pause();
    this.play_t = 0;
    this.hud.hidden = true;
    this.showTrain = false;
    this.pTrack.setAttribute('d', '');
    this.pExtra.setAttribute('d', '');
    this.route = list && list.length ? list.slice() : null;
    this.routeSet = new Set(this.route || []);
    if (this.route) {
      this.endpoints = [this.route[0], this.route[this.route.length - 1]];
      const cum = [0];
      for (let i = 1; i < this.route.length; i++) cum.push(cum[i - 1] + (this.segKm.get(this.route[i - 1] * 1000 + this.route[i]) || 0));
      this.cum = cum;
    } else { this.endpoints = null; this.cum = null; }
    cancelAnimationFrame(this._drawRaf);
    if (this.route && opt.animate && !REDUCED) {
      const t0 = performance.now(), dur = opt.duration || 1400, n = this.route.length;
      const tick = (t) => {
        const f = Math.min(1, (t - t0) / dur);
        const m = Math.max(2, Math.ceil(n * (1 - Math.pow(1 - f, 2))));
        const d = this._routeD(this.route.slice(0, m));
        this.pRoute.setAttribute('d', d); this.pCasing.setAttribute('d', d);
        if (f < 1) this._drawRaf = requestAnimationFrame(tick);
      };
      this._drawRaf = requestAnimationFrame(tick);
    } else {
      const d = this._routeD(this.route);
      this.pRoute.setAttribute('d', d); this.pCasing.setAttribute('d', d);
    }
    if (this.playBtn) this.playBtn.disabled = !this.route;
    this._overlay();
  }

  // ---------- train animation ----------
  play() {
    if (!this.route || !this.cum) return;
    const total = this.cum[this.cum.length - 1];
    if (this.play_t >= 1) this.play_t = 0;
    this.playing = true;
    if (this.playBtn) { this.playBtn.setAttribute('aria-pressed', 'true'); this.playBtn.textContent = '暂停'; }
    this.hud.hidden = false;
    const dur = (this.opts.duration || 25) * 1000;
    let last = performance.now();
    const tick = (t) => {
      if (!this.playing) return;
      this.play_t = Math.min(1, this.play_t + (t - last) / dur);
      last = t;
      this._trainAt(this.play_t * total);
      if (this.play_t < 1) this._playRaf = requestAnimationFrame(tick);
      else this.pause(true);
    };
    this._playRaf = requestAnimationFrame(tick);
  }
  pause(ended) {
    this.playing = false;
    cancelAnimationFrame(this._playRaf);
    if (this.playBtn) { this.playBtn.setAttribute('aria-pressed', 'false'); this.playBtn.textContent = ended ? '重新播放' : (this.play_t > 0 && this.play_t < 1 ? '继续播放' : '沿线播放'); }
  }
  _trainAt(km) {
    const cum = this.cum, r = this.route;
    let lo = 0, hi = cum.length - 1;
    while (lo < hi - 1) { const m = (lo + hi) >> 1; if (cum[m] <= km) lo = m; else hi = m; }
    const seg = cum[hi] - cum[lo];
    const f = seg > 0 ? (km - cum[lo]) / seg : 0;
    this.trainGeo = [this.gx[r[lo]] + (this.gx[r[hi]] - this.gx[r[lo]]) * f, this.gy[r[lo]] + (this.gy[r[hi]] - this.gy[r[lo]]) * f];
    const near = f < 0.5 ? r[lo] : r[hi];
    this.hud.textContent = `${(km / 10).toFixed(1)} / ${(cum[cum.length - 1] / 10).toFixed(1)} km · ${this.core.st.name[near]}`;
    this._overlay();
  }

  // ---------- overlay (screen space) ----------
  _overlay() {
    const g = this.over;
    while (g.firstChild) g.removeChild(g.firstChild);
    const W = this.w, H = this.h, k = this.view.k, k0 = this._baseK();
    const zoom = k / k0;
    const inView = (x, y, m = 0) => x >= -m && y >= -m && x <= W + m && y <= H + m;
    const name = this.core.st.name;

    // route station ticks when zoomed in
    if (this.route && zoom > 5) {
      for (const i of this.route) {
        const x = this.sx(i), y = this.sy(i);
        if (inView(x, y)) el('circle', { cx: x.toFixed(1), cy: y.toFixed(1), r: 2.6, class: 'rm-tick' }, g);
      }
    }
    // contracted nodes
    if (this.layers.contracted) {
      const deg = this.core.st.deg;
      for (const i of this.core.jgraph.nodes) {
        const x = this.sx(i), y = this.sy(i);
        if (!inView(x, y, 6)) continue;
        if (deg[i] === 1) el('rect', { x: (x - 3).toFixed(1), y: (y - 3).toFixed(1), width: 6, height: 6, class: 'rm-node end' }, g);
        else el('circle', { cx: x.toFixed(1), cy: y.toFixed(1), r: Math.min(6, 3.2 + zoom * 0.4), class: 'rm-node' }, g);
      }
    }
    // endpoints markers
    const boxes = [];
    const eps = this.endpoints;
    if (eps) {
      const [a, b] = eps;
      const xa = this.sx(a), ya = this.sy(a), xb = this.sx(b), yb = this.sy(b);
      el('circle', { cx: xb.toFixed(1), cy: yb.toFixed(1), r: 7, class: 'rm-endo' }, g);
      el('circle', { cx: xb.toFixed(1), cy: yb.toFixed(1), r: 3, class: 'rm-endi' }, g);
      el('circle', { cx: xa.toFixed(1), cy: ya.toFixed(1), r: 6, class: 'rm-start' }, g);
      boxes.push([xa - 7, ya - 7, xa + 7, ya + 7], [xb - 8, yb - 8, xb + 8, yb + 8]);
    }
    // train
    if (this.trainGeo && (this.playing || this.play_t > 0 || this.showTrain)) {
      const x = this.trainGeo[0] * k + this.view.tx, y = this.trainGeo[1] * k + this.view.ty;
      el('circle', { cx: x.toFixed(1), cy: y.toFixed(1), r: 6, class: 'rm-train' }, g);
    }
    // hover ring
    if (this.hoverI != null) {
      el('circle', { cx: this.sx(this.hoverI).toFixed(1), cy: this.sy(this.hoverI).toFixed(1), r: 7, class: 'rm-hover' }, g);
    }
    // numbered markers of highlighted stretches: at the middle of the stretch, nudged off each other
    this._secMarks = [];
    if (this.sections) {
      for (const s of this.sections) {
        let half = s.geoLen / 2, px = this.gx[s.st[0]], py = this.gy[s.st[0]];
        for (let i = 1; i < s.st.length; i++) {
          const ax = this.gx[s.st[i - 1]], ay = this.gy[s.st[i - 1]], bx = this.gx[s.st[i]], by = this.gy[s.st[i]];
          const L = Math.hypot(bx - ax, by - ay);
          if (L >= half) { const f = L ? half / L : 0; px = ax + (bx - ax) * f; py = ay + (by - ay) * f; break; }
          half -= L; px = bx; py = by;
        }
        const cx = px * k + this.view.tx, cy = py * k + this.view.ty;
        if (!inView(cx, cy, -4)) continue;
        const R = 9;
        const cands = [[0, 0]];
        for (const d of [22, 34, 48]) for (let a = 0; a < 8; a++) cands.push([Math.cos(a * Math.PI / 4 - Math.PI / 4) * d, Math.sin(a * Math.PI / 4 - Math.PI / 4) * d]);
        let pos = null;
        for (const [ox, oy] of cands) {
          const mx = cx + ox, my = cy + oy;
          const bx = [mx - R - 1, my - R - 1, mx + R + 1, my + R + 1];
          if (bx[0] < 2 || bx[1] < 2 || bx[2] > W - 2 || bx[3] > H - 2) continue;
          if (boxes.some((p) => !(bx[2] < p[0] || bx[0] > p[2] || bx[3] < p[1] || bx[1] > p[3]))) continue;
          pos = [mx, my, ox || oy]; boxes.push(bx); break;
        }
        if (!pos) continue;
        const sel = s.id === this.selSec;
        if (pos[2]) el('line', { x1: cx.toFixed(1), y1: cy.toFixed(1), x2: pos[0].toFixed(1), y2: pos[1].toFixed(1), class: 'rm-secl' }, g);
        el('circle', { cx: pos[0].toFixed(1), cy: pos[1].toFixed(1), r: R, class: 'rm-secn' + (sel ? ' sel' : '') + (s.grey ? ' grey' : '') }, g);
        el('text', { x: pos[0].toFixed(1), y: (pos[1] + 4).toFixed(1), 'text-anchor': 'middle', class: 'rm-secn-t' + (sel ? ' sel' : '') }, g).textContent = s.n;
        this._secMarks.push({ id: s.id, x: pos[0], y: pos[1] });
      }
    }
    if (!this.layers.labels) return;

    // labels with greedy collision avoidance
    const placed = boxes.slice();
    const fs = 12;
    const hit = (bx) => placed.some((p) => !(bx[2] < p[0] || bx[0] > p[2] || bx[3] < p[1] || bx[1] > p[3]));
    const tryPlace = (i, text, cls, fsz = fs, force = false) => {
      const x = this.sx(i), y = this.sy(i);
      if (!inView(x, y, 2)) return false;
      const w = text.length * fsz * 1.0 + 2, hgt = fsz + 2;
      const o = cls === 'end' ? 10 : 7;
      const cands = [
        [x + o, y + fsz * 0.36, 'start'], [x - o, y + fsz * 0.36, 'end'],
        [x, y - o - 2, 'middle'], [x, y + fsz + o, 'middle'],
        [x + o, y - o, 'start'], [x + o, y + fsz + o - 2, 'start'], [x - o, y - o, 'end'], [x - o, y + fsz + o - 2, 'end'],
      ];
      for (const [lx, ly, anc] of cands) {
        const x0 = anc === 'start' ? lx : anc === 'end' ? lx - w : lx - w / 2;
        const bx = [x0, ly - fsz * 0.9, x0 + w, ly - fsz * 0.9 + hgt];
        if (bx[0] < 2 || bx[2] > W - 2 || bx[1] < 2 || bx[3] > H - 2) continue;
        if (!force && hit(bx)) continue;
        placed.push(bx);
        el('text', { x: lx.toFixed(1), y: ly.toFixed(1), 'text-anchor': anc, class: 'rm-label ' + cls }, g).textContent = text;
        return true;
      }
      return false;
    };
    // Route ends: a small filled chip (起 / 终) followed by the station name in ink, so the
    // label stays readable where it has to sit on top of the route itself.
    const placeEnd = (i, tag, force) => {
      const x = this.sx(i), y = this.sy(i);
      if (!inView(x, y, 2)) return false;
      const fsz = 13, chip = 16, gap = 4;
      const w = chip + gap + name[i].length * fsz + 2, hgt = chip;
      const o = 11;
      const cands = [
        [x + o, y - hgt / 2], [x - o - w, y - hgt / 2],
        [x + o, y - hgt - 4], [x + o, y + 4], [x - o - w, y - hgt - 4], [x - o - w, y + 4],
        [x - w / 2, y - o - hgt], [x - w / 2, y + o],
      ];
      for (const [x0, y0] of cands) {
        const bx = [x0 - 1, y0 - 1, x0 + w + 1, y0 + hgt + 1];
        if (bx[0] < 2 || bx[2] > W - 2 || bx[1] < 2 || bx[3] > H - 2) continue;
        if (!force && hit(bx)) continue;
        placed.push(bx);
        el('rect', { x: x0.toFixed(1), y: y0.toFixed(1), width: chip, height: chip, rx: 3, class: 'rm-endchip' }, g);
        el('text', { x: (x0 + chip / 2).toFixed(1), y: (y0 + chip / 2 + 4).toFixed(1), 'text-anchor': 'middle', class: 'rm-endtag' }, g).textContent = tag;
        el('text', { x: (x0 + chip + gap).toFixed(1), y: (y0 + chip / 2 + 4.6).toFixed(1), 'text-anchor': 'start', class: 'rm-label end' }, g).textContent = name[i];
        return true;
      }
      return false;
    };
    const done = new Set();
    if (eps) {
      placeEnd(eps[0], '起') || placeEnd(eps[0], '起', true);
      placeEnd(eps[1], '终') || placeEnd(eps[1], '终', true);
      done.add(eps[0]); done.add(eps[1]);
    }
    for (const i of this.priority) { if (!done.has(i)) { tryPlace(i, name[i], 'pri'); done.add(i); } }
    if (zoom >= 1.8) {
      const js = this.core.jgraph.nodes.filter((i) => !done.has(i)).sort((a, b) => this.core.st.deg[b] - this.core.st.deg[a]);
      for (const i of js) { tryPlace(i, name[i], ''); done.add(i); }
    }
    if (zoom >= 5) {
      const rest = [];
      if (this.route) for (const i of this.route) if (!done.has(i)) rest.push(i);
      for (let i = 0; i < this.n; i++) if (!done.has(i) && !this.routeSet?.has(i)) rest.push(i);
      for (const i of rest) { if (placed.length > 260) break; tryPlace(i, name[i], ''); }
    }
  }

  // ---------- tooltip ----------
  _nearest(x, y, r = 12) {
    let best = -1, bd = r * r;
    for (let i = 0; i < this.n; i++) {
      const dx = this.sx(i) - x, dy = this.sy(i) - y;
      const d = dx * dx + dy * dy;
      if (d < bd) { bd = d; best = i; }
    }
    return best;
  }
  _hover(x, y, tap) {
    if (this.sections) {
      const s = this._secAt(x, y, tap ? 16 : 9);
      if (s) {
        if (s.id === this.hoverSec && !tap && !this.tip.hidden) return;
        this.hoverSec = s.id; this.hoverI = null;
        this.tip.innerHTML = s.tip;
        this.tip.hidden = false;
        const tw = this.tip.offsetWidth, th = this.tip.offsetHeight;
        let lx = x + 14, ly = y - th - 12;
        if (lx + tw > this.w - 4) lx = x - tw - 14;
        if (lx < 4) lx = 4;
        if (ly < 4) ly = y + 14;
        this.tip.style.left = lx + 'px'; this.tip.style.top = ly + 'px';
        if (tap && this.onSection) this.onSection(s.id);
        this._overlay();
        return;
      }
      this.hoverSec = null;
    }
    const i = this._nearest(x, y, tap ? 18 : 12);
    if (i < 0) { this._hideTip(); return; }
    if (i === this.hoverI && !tap) return;
    this.hoverI = i;
    const st = this.core.st;
    const kind = st.deg[i] >= 3 ? `分岔站 · ${st.deg[i]} 个方向` : st.deg[i] === 1 ? '尽头站' : '中间站';
    const lines = [...this.stLines[i]].join('、');
    let extra = '';
    if (this.route && this.routeSet.has(i) && this.cum) {
      // F11: a station the route passes twice (the end of a 6の字) names both positions
      const ps = this.route.reduce((a, s, k) => (s === i ? a.concat(k) : a), []);
      const last = this.route.length - 1;
      const pos = (p) => (p === last && ps.length > 1 ? `终点（${(this.cum[p] / 10).toFixed(1)} km）` : `第 ${p + 1} 站（${(this.cum[p] / 10).toFixed(1)} km）`);
      extra = ps.length > 1 ? `<br>本路线 ${ps.map(pos).join(' · ')}` : `<br>本路线第 ${ps[0] + 1} 站 · 已坐 ${(this.cum[ps[0]] / 10).toFixed(1)} km`;
    }
    this.tip.innerHTML = `<b>${st.name[i]}</b><span class="y">${st.yomi[i]}</span><br>${kind} · ${lines}${extra}`;
    this.tip.hidden = false;
    const tw = this.tip.offsetWidth, th = this.tip.offsetHeight;
    const sx = this.sx(i), sy = this.sy(i);
    let lx = sx + 12, ly = sy - th - 10;
    if (lx + tw > this.w - 4) lx = sx - tw - 12;
    if (lx < 4) lx = 4;
    if (ly < 4) ly = sy + 12;
    this.tip.style.left = lx + 'px'; this.tip.style.top = ly + 'px';
    this._overlay();
  }
  _hideTip() {
    if (this.hoverI == null && this.tip.hidden) return;
    this.hoverI = null; this.hoverSec = null; this.tip.hidden = true; this._overlay();
  }
}
