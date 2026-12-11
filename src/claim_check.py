#!/usr/bin/env python3
"""Judge a third party's 'Tight / Relaxed' 大回り options for the pair 北小金–馬橋 (data/work/claim/claims.json).

Run from the project root:  .venv/bin/python -I src/claim_check.py all   (or: grid | infer | plans | report)

  grid    Part 1: hypothesis grid (route x turn-backs x transfer model x overnight rule x trains).  For every hypothesis
          and direction: every boarding departure 04:00-16:00 at R[0] -> its earliest arrival when boarding exactly
          that train (search(start=d, latest_board=d)), the Pareto options (latest first departure per arrival), and
          the score against the claims (exact / better / worse per pair, Pareto equality).  The other 57 routes of the
          pair are screened on the claimed departures only.  -> data/work/claim/grid.json, grid_lists.parquet
  infer   Part 2: hidden transfer table of 'Relaxed' on the best Tight hypothesis (lazy-clause CEGAR, the engine is
          the oracle; master = exact branch and bound over bound literals, minimising the number of explicit
          values).  Families F1..F5 + simple explanations.  -> data/work/claim/infer.json, relaxed tables
  plans   Part 3: schedule.py plan --start for the 13 claims (CLI, same flags) -> out/claim/plan_*.json, the changes
          below our researched minimum (data/transfer_times.json), check_turnback validation (via
          tests/verify/check_claim_plans.py, which runs the independent checker with the claim's transfer table).
  report  out/claim/claim_check.json + out/claim/claim_check.md

Uses from src/schedule.py: loaders, Route, Hops, Params, Transfers, search, build_itinerary, chain (read only).
"""
import argparse, hashlib, glob, json, math, os, subprocess, sys, time
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))
import schedule as S  # noqa: E402

WORK = os.path.join(ROOT, 'data/work/claim')
OUT = os.path.join(ROOT, 'out/claim')
CLAIMS = None   # data/work/claim/claims.json (local, hand-supplied; src/claims_input.py), read in main()
OUR = json.load(open(S.DEF_TRANSFERS, encoding='utf-8'))
UNIFORM = os.path.join(WORK, 'uniform_transfers.json')
A_STA, B_STA = '北小金', '馬橋'          # fwd = 北小金 -> 馬橋
T_FROM, T_UNTIL = S.pmin('04:00'), S.pmin('16:00')
MODES = ('tight', 'relaxed')
DIRS = ('rev', 'fwd')
TBREQ = {'off': None, 'opt': '',
         'req1': '160-2-1@東京',
         'req2': '160-2-1@東京,160-4-yoyogi@新宿',
         'req3': '160-2-1@東京,160-4-yoyogi@新宿,160-4-kanda@東京',
         'req2@上野': '160-2-1@上野,160-4-yoyogi@新宿', 'req2@秋葉原': '160-2-1@秋葉原,160-4-yoyogi@新宿',
         'req2@神田': '160-2-1@神田,160-4-yoyogi@新宿',
         'req1@上野': '160-2-1@上野', 'req1@秋葉原': '160-2-1@秋葉原', 'req1@神田': '160-2-1@神田'}
TR_ALL = ['U0', 'U1', 'U2', 'U3', 'U4', 'U5', 'T2', 'T3', 'T4', 'S0.5', 'S0.75', 'T2s', 'T3s']
TR_MAIN = ['U2', 'U3', 'T2', 'T3']
OVERNIGHT = {   # key: (night file?, all-night set: 'A' | 'all' | 'none', w_start, w_end)
    'ours': (True, 'A', '25:15', '28:15'), 'wide': (True, 'A', '24:30', '29:00'),
    'none': (True, 'all', '25:15', '28:15'),
    'nofile': (False, 'none', '25:15', '28:15'), 'nofile_none': (False, 'all', '25:15', '28:15')}
TR_DESC = {'U': 'every transfer = {} min', 'T': 'our table, default {}', 'S': 'our table x {}',
           'T2s': 'our table default 2, strict > (= +1 everywhere)', 'T3s': 'our table default 3, strict > (= +1)'}


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, file=sys.stderr, flush=True)


# ------------------------------------------------------------------------------------------- data / models
G = {}


def load_global():
    if G:
        return
    recs = S.load_records()
    an, A, cancels = S.load_night(S.DEF_ALLNIGHT)          # + this tree's overnight-wait policy (A.extra)
    G.update(net=S.load_network(), A=A, night_wait_extra=list(A.extra),
             ds={True: S.day_sets_for(recs, 2, an, cancels), False: S.day_sets_for(recs, 2)})


class StrictTr:
    """strict '>' tie rule: dep - arr > m  <=>  dep - arr >= m + 1"""

    def __init__(self, base):
        self.base = base

    def get(self, sid, ra, rb):
        return self.base.get(sid, ra, rb) + 1


class TableTr:
    """explicit table: pair (sid, sorted railway pair) > station > default"""

    def __init__(self, default, st=None, pr=None):
        self.default, self.st, self.pr = default, dict(st or {}), dict(pr or {})

    def get(self, sid, ra, rb):
        if self.pr:
            v = self.pr.get((sid, pkey(ra, rb)))
            if v is not None:
                return v
        return self.st.get(sid, self.default)


def pkey(ra, rb):
    return tuple(sorted((ra, rb)))


def make_tr(key):
    if key[0] == 'U':
        return S.Transfers({'default': int(key[1:])})
    if key in ('T2s', 'T3s'):
        return StrictTr(S.Transfers(OUR, 1.0, int(key[1])))
    if key[0] == 'T':
        return S.Transfers(OUR, 1.0, int(key[1:]))
    if key[0] == 'S':
        return S.Transfers(OUR, float(key[1:]), None)
    raise ValueError(key)


def tr_cli(key):
    """schedule.py flags for a transfer key"""
    if key[0] == 'U':
        return ['--transfers', os.path.relpath(UNIFORM, ROOT), '--default-transfer', key[1:]]
    if key[0] == 'T' and len(key) == 2:
        return ['--default-transfer', key[1:]]
    if key[0] == 'S':
        return ['--min-transfer-scale', key[1:]]
    return None


def make_P(trkey_or_tr, ovkey, H):
    has_file, aset, ws, we = OVERNIGHT[ovkey]
    A = G['A'] if aset == 'A' else (set(H.route.pst) if aset == 'all' else set())
    tr = make_tr(trkey_or_tr) if isinstance(trkey_or_tr, str) else trkey_or_tr
    return S.Params(tr, S.pmin(ws), S.pmin(we), A)


def tb_cfg(tbkey):
    r = TBREQ[tbkey]
    if r is None:
        return S.TBConfig()
    return S.TBConfig('a', 'ends', None, r or None)


_RCACHE = {}


def route_stations(path):
    if path not in _RCACHE:
        st = json.load(open(path, encoding='utf-8'))['stations']
        if st[0] == B_STA:
            st = st[::-1]
        assert st[0] == A_STA and st[-1] == B_STA, path
        _RCACHE[path] = st
    return _RCACHE[path]


def build_H(rpath, d, tbkey, ltd, has_file):
    rt = S.Route(route_stations(rpath), G['net'], os.path.basename(rpath)[:-5], d == 'rev', tb=tb_cfg(tbkey))
    lx = ltd
    if lx == 'tb' and rt.tb is None:
        raise ValueError('ltdexp tb without turn-backs')
    return S.Hops(rt, G['ds'][has_file], lx)


def ea(H, P, d):
    return S.search(H, P, d, latest_board=d)['best']


def claimed(mode, d):
    """first departure on 12/31 (day 0), arrival on 01/01 (day 1: +1440)"""
    return [(S.pmin(a), S.pmin(b) + 1440) for a, b in CLAIMS[mode][d]]


def hmd(m):
    """absolute minutes -> 'HH:MM' with the day dropped (claims notation); None stays None"""
    return None if m is None else S.hm(m % 1440)


def claimed_deps(d):
    return sorted({x for m in MODES for x, _ in claimed(m, d)})


def pareto(pairs, tie='latest'):
    """pairs [(dep, arr|None)] -> Pareto list.  tie 'latest' (engine): equal arrival -> latest departure;
    'earliest': equal arrival -> earliest departure"""
    ok = [(d, a) for d, a in pairs if a is not None]
    out, best = [], S.INF
    if tie == 'latest':
        for d, a in sorted(ok, key=lambda x: (-x[0], x[1])):
            if a < best:
                out.append((d, a))
                best = a
        return sorted(out)
    # earliest: keep (d,a) unless some later departure arrives strictly earlier; among equal arrivals the earliest dep
    for d, a in sorted(ok, key=lambda x: (-x[0], x[1])):
        if a <= best:
            if a == best and out:
                out[-1] = (d, a)
            else:
                out.append((d, a))
            best = a
    return sorted(out)


def score(results, mode):
    """results {dir: {dep: arr|None}} -> per-pair statuses"""
    det, n = [], defaultdict(int)
    for d in DIRS:
        for dep, arr in claimed(mode, d):
            if d not in results or dep not in results[d]:
                st, got = 'unknown', None
            else:
                got = results[d][dep]
                st = 'worse' if got is None or got > arr else ('exact' if got == arr else 'better')
            n[st] += 1
            det.append({'dir': d, 'dep': S.hm(dep), 'claim': S.hm(arr), 'engine': S.hm(got) if got else None,
                        'status': st, 'delta_min': None if got is None else got - arr})
    return dict(n), det


# ------------------------------------------------------------------------------------------- Part 1: grid
def _grid_worker(task):
    rkey, rpath, d, tbkey, ltd, has_file, settings, mode = task
    t0 = time.time()
    try:
        H = build_H(rpath, d, tbkey, ltd, has_file)
    except ValueError as e:
        return {'task': task[:6], 'skip': str(e)}
    starts = sorted({H.dep[h] for h in H.by_from[0] if T_FROM <= H.dep[h] <= T_UNTIL})
    deps = starts if mode == 'all' else claimed_deps(d)
    out = []
    for trk, ovk in settings:
        P = make_P(trk, ovk, H)
        out.append({'tr': trk, 'ov': ovk, 'pairs': [(x, ea(H, P, x)) for x in deps]})
    tbinfo = None
    if H.route.tb_info:
        tbinfo = [m['iid'] for m in H.route.tb_info.get('matched', [])]
    return {'task': task[:6], 'res': out, 'n_starts': len(starts), 'matched': tbinfo, 'sec': time.time() - t0}


def pair_routes():
    """distinct station sequences of the pair (first file name wins: out/routes/mf* first)"""
    files = (sorted(glob.glob(os.path.join(ROOT, 'out/routes/mf*.json')))
             + sorted(glob.glob(os.path.join(ROOT, 'out/routes/*.json')))
             + sorted(glob.glob(os.path.join(ROOT, 'out/routes_turnback/*.json')))
             + sorted(glob.glob(os.path.join(ROOT, 'out/itineraries/turnback/routes/*.json')))
             + sorted(glob.glob(os.path.join(ROOT, 'out/routes_pairs/*.json')))
             + sorted(glob.glob(os.path.join(ROOT, 'out/routes_variant/*.json'))))
    seen, routes, n_files = {}, [], 0
    for f in files:
        try:
            dd = json.load(open(f, encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if not isinstance(dd, dict) or 'stations' not in dd:
            continue
        st = dd['stations']
        if {st[0], st[-1]} != {A_STA, B_STA}:
            continue
        n_files += 1
        if st[0] == B_STA:
            st = st[::-1]
        h = hashlib.md5('|'.join(st).encode()).hexdigest()[:8]
        rel = os.path.relpath(f, ROOT)
        if h in seen:
            seen[h]['files'].append(rel)
            continue
        seen[h] = {'key': os.path.basename(f)[:-5], 'path': f, 'hash': h, 'files': [rel],
                   'km': dd.get('total10', 0) / 10, 'n_stations': len(st)}
        routes.append(seen[h])
    return routes, n_files


def grid_tasks(routes):
    full = [r for r in routes if r['key'] in ('mf001', 'mf002', 'mf003')]
    tasks, skipped = [], []
    for r in full:
        for d in DIRS:
            for tbk in ('off', 'opt', 'req1', 'req2'):
                tasks.append((r['key'], r['path'], d, tbk, 'no', True,
                              [(t, 'ours') for t in TR_ALL] + [(t, o) for t in TR_MAIN for o in ('wide', 'none')], 'all'))
                tasks.append((r['key'], r['path'], d, tbk, 'no', False,
                              [(t, o) for t in TR_MAIN for o in ('nofile', 'nofile_none')], 'all'))
                tasks.append((r['key'], r['path'], d, tbk, 'all', True, [(t, 'ours') for t in TR_MAIN], 'all'))
            for tbk in ('req2', 'req3'):
                tasks.append((r['key'], r['path'], d, tbk, 'tb', True,
                              [(t, 'ours') for t in TR_ALL] + [(t, o) for t in TR_MAIN for o in ('wide', 'none')], 'all'))
            for tbk in ('req2@上野', 'req2@秋葉原', 'req2@神田', 'req1@上野', 'req1@秋葉原', 'req1@神田'):
                tasks.append((r['key'], r['path'], d, tbk, 'no', True, [(t, 'ours') for t in TR_ALL], 'all'))
    skipped.append('full grid (all departures, Pareto) only for mf001/mf002/mf003; overnight variants wide/none/'
                   'nofile/nofile_none only with transfer models U2,U3,T2,T3; --ltdexp all only with U2,U3,T2,T3 and '
                   'our overnight rule; apex variants only with our overnight rule and ordinary trains')
    for r in routes:
        if r in full:
            continue
        for d in DIRS:
            for tbk in ('off', 'opt', 'req2', 'req1'):
                tasks.append((r['key'], r['path'], d, tbk, 'no', True, [(t, 'ours') for t in TR_MAIN], 'claims'))
    skipped.append(f'{len(routes) - len(full)} other routes: screened on the claimed departures only, turn-backs '
                   'off/opt/req1/req2, transfer models U2,U3,T2,T3, our overnight rule, ordinary trains (no Pareto)')
    return tasks, skipped


def hyp_id(route, tbk, ltd, ov, tr):
    return f'{route}|tb={tbk}|ltd={ltd}|night={ov}|tr={tr}'


def cmd_grid(args):
    import multiprocessing as mp
    load_global()
    routes, n_files = pair_routes()
    log(f'{len(routes)} distinct routes of the pair from {n_files} files')
    tasks, skipped = grid_tasks(routes)
    log(f'{len(tasks)} grid tasks')
    t0 = time.time()
    with mp.get_context('fork').Pool(args.jobs) as pool:
        got = []
        for k, r in enumerate(pool.imap_unordered(_grid_worker, tasks, chunksize=1)):
            got.append(r)
            if k % 25 == 0:
                log(f'  {k + 1}/{len(tasks)} done ({time.time() - t0:.0f}s)')
    hyps, skips = {}, []
    for r in got:
        rkey, _, d, tbk, ltd, has_file = r['task']
        if 'skip' in r:
            skips.append({'route': rkey, 'dir': d, 'tb': tbk, 'ltd': ltd, 'reason': r['skip']})
            continue
        for x in r['res']:
            hid = hyp_id(rkey, tbk, ltd, x['ov'], x['tr'])
            h = hyps.setdefault(hid, {'id': hid, 'route': rkey, 'tb': tbk, 'ltd': ltd, 'overnight': x['ov'],
                                      'transfers': x['tr'], 'lists': {}, 'matched': {}})
            h['lists'][d] = x['pairs']
            h['matched'][d] = r['matched']
            h['scope'] = 'full' if len(x['pairs']) > 12 else 'claims'
    # dedupe skip messages (same reason for both directions / all settings)
    sk = {}
    for s in skips:
        sk.setdefault((s['route'], s['tb'], s['ltd'], s['reason']), s)
    res = finish_grid(hyps)
    res.update({'night_wait_extra': G['night_wait_extra'],      # overnight-wait policy of the 'ours'/'wide' models
                'routes': [{k: v for k, v in r.items() if k != 'path'} for r in routes], 'n_route_files': n_files,
                'pruning': skipped, 'skipped_configs': list(sk.values()), 'grid_seconds': round(time.time() - t0)})
    write_parquet(hyps)
    json.dump(res, open(os.path.join(WORK, 'grid.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    log('grid written')


def write_parquet(hyps):
    import duckdb
    rows = []
    for h in hyps.values():
        for d, l in sorted(h['lists'].items()):
            for dep, arr in l:
                rows.append((h['id'], h['route'], h['tb'], h['ltd'], h['overnight'], h['transfers'], d, h['scope'],
                             dep, arr))
    con = duckdb.connect()
    con.execute('create table g(hyp varchar, route varchar, tb varchar, ltd varchar, overnight varchar, '
                'transfers varchar, dir varchar, scope varchar, dep_abs int, arr_abs int)')
    con.executemany('insert into g values (?,?,?,?,?,?,?,?,?,?)', rows)
    con.execute(f"copy g to '{os.path.join(WORK, 'grid_lists.parquet')}' (format parquet)")


def cmd_rescore(args):
    """re-score grid.json from grid_lists.parquet (no engine runs)"""
    import duckdb
    old = json.load(open(os.path.join(WORK, 'grid.json'), encoding='utf-8'))
    matched = {h['id']: h.get('matched') for h in old['hypotheses']}
    hyps = {}
    q = f"select hyp, route, tb, ltd, overnight, transfers, dir, scope, dep_abs, arr_abs from " \
        f"'{os.path.join(WORK, 'grid_lists.parquet')}' order by hyp, dir, dep_abs"
    for hid, rt, tb, ltd, ov, tr, d, sc, dep, arr in duckdb.connect().execute(q).fetchall():
        h = hyps.setdefault(hid, {'id': hid, 'route': rt, 'tb': tb, 'ltd': ltd, 'overnight': ov, 'transfers': tr,
                                  'scope': sc, 'lists': {}, 'matched': matched.get(hid) or {}})
        h['lists'].setdefault(d, []).append((dep, arr))
    new = finish_grid(hyps)
    old.update(new)
    json.dump(old, open(os.path.join(WORK, 'grid.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    log('grid re-scored')


def cmd_promote(args):
    """full lists (all departures, Pareto) for screened routes that score >= 6/7 Tight or >= 5/6 Relaxed exact"""
    import duckdb, multiprocessing as mp
    load_global()
    grid = json.load(open(os.path.join(WORK, 'grid.json'), encoding='utf-8'))
    prom = sorted({h['route'] for h in grid['hypotheses'] if h['scope'] == 'claims' and
                   (h['tight']['n'].get('exact', 0) >= 6 or h['relaxed']['n'].get('exact', 0) >= 5)})
    log('promoted routes:', prom)
    routes = {r['key']: r for r in pair_routes()[0]}
    tasks = []
    for rk in prom:
        rp = routes[rk]['path']
        for d in DIRS:
            for tbk in ('off', 'opt', 'req1', 'req2'):
                tasks.append((rk, rp, d, tbk, 'no', True,
                              [(t, 'ours') for t in TR_ALL] + [(t, o) for t in TR_MAIN for o in ('wide', 'none')], 'all'))
                tasks.append((rk, rp, d, tbk, 'no', False,
                              [(t, o) for t in TR_MAIN for o in ('nofile', 'nofile_none')], 'all'))
    with mp.get_context('fork').Pool(args.jobs) as pool:
        got = pool.map(_grid_worker, tasks, chunksize=1)
    pq = os.path.join(WORK, 'grid_lists.parquet')
    con = duckdb.connect()
    con.execute(f"create table g as select * from '{pq}'")
    n_new, skips = 0, []
    for r in got:
        rkey, _, d, tbk, ltd, has_file = r['task']
        if 'skip' in r:
            skips.append({'route': rkey, 'dir': d, 'tb': tbk, 'ltd': ltd, 'reason': r['skip']})
            continue
        for x in r['res']:
            hid = hyp_id(rkey, tbk, ltd, x['ov'], x['tr'])
            con.execute('delete from g where hyp = ? and dir = ?', [hid, d])
            con.executemany('insert into g values (?,?,?,?,?,?,?,?,?,?)',
                            [(hid, rkey, tbk, ltd, x['ov'], x['tr'], d, 'full', dep, arr) for dep, arr in x['pairs']])
            n_new += 1
    con.execute(f"copy g to '{pq}' (format parquet)")
    grid['promoted_routes'] = prom
    grid['pruning'].append(f'promoted to full lists (turn-backs off/opt/req1/req2, ordinary trains, all transfer '
                           f'models with our overnight rule, U2/U3/T2/T3 with the other overnight rules): {prom}')
    grid['skipped_configs'] += skips
    json.dump(grid, open(os.path.join(WORK, 'grid.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    log(f'promote: {n_new} hypothesis-directions replaced')
    cmd_rescore(args)


def finish_grid(hyps):
    table = []
    for h in hyps.values():
        if set(h['lists']) != set(DIRS):
            continue
        resd = {d: dict(h['lists'][d]) for d in DIRS}
        row = {k: h[k] for k in ('id', 'route', 'tb', 'ltd', 'overnight', 'transfers', 'scope')}
        row['matched'] = h['matched']
        for m in MODES:
            n, det = score(resd, m)
            row[m] = {'n': n, 'pairs': det}
            if h['scope'] == 'full':
                peq = {}
                for d in DIRS:
                    peq[d] = pareto(h['lists'][d]) == claimed(m, d)
                row[m]['pareto_equal'] = peq
                row[m]['pareto_equal_both'] = all(peq.values())
        if h['scope'] == 'full':
            row['pareto'] = {d: [(S.hm(a), S.hm(b)) for a, b in pareto(h['lists'][d])] for d in DIRS}
        table.append(row)

    def key(m):
        return lambda r: (-r[m]['n'].get('exact', 0), -int(r[m].get('pareto_equal_both', False)),
                          -r[m]['n'].get('better', 0), r['id'])
    rank = {m: [r['id'] for r in sorted(table, key=key(m))] for m in MODES}
    return {'hypotheses': table, 'ranking': rank}


# ------------------------------------------------------------------------------------------- Part 2: inference
BASE = {'route': 'mf002', 'tb': 'req2', 'ltd': 'no', 'overnight': 'ours'}
LO, HI = 0, 20


class Oracle:
    """the best Tight hypothesis minus its transfer table: Hops per direction, built once"""

    def __init__(self, base):
        load_global()
        self.base = base
        rpath = os.path.join(ROOT, 'out/routes', base['route'] + '.json')
        self.H = {d: build_H(rpath, d, base['tb'], base['ltd'], OVERNIGHT[base['overnight']][0]) for d in DIRS}
        self.ncalls = 0
        # stations of positions and the railway pairs that can meet there
        self.stations, self.pairs_at = {}, {}
        for d, H in self.H.items():
            rin, rout = defaultdict(set), defaultdict(set)
            pst = H.route.pst
            tw = H.route.twin
            for h in range(H.n):
                rout[pst[H.frm[h]]].add(H.rail[h])
                rin[pst[H.to[h]]].add(H.rail[h])
                if tw is not None and tw[H.to[h]] >= 0:
                    rin[pst[tw[H.to[h]]]].add(H.rail[h])
            for s in set(rin) & set(rout):
                self.pairs_at.setdefault(s, set()).update(pkey(a, b) for a in rin[s] for b in rout[s])
        self.all_stations = sorted(self.pairs_at)

    def P(self, d, tr):
        return make_P(tr, self.base['overnight'], self.H[d])

    def run(self, d, dep, tr, plan=False):
        self.ncalls += 1
        H = self.H[d]
        P = self.P(d, tr)
        if not plan:
            return S.search(H, P, dep, latest_board=dep)['best'], None
        res = S.plan_search(H, P, dep, latest_board=dep)      # a plan: tie-break of the overnight policy
        if res['best'] is None:
            return None, None
        it = S.build_itinerary(H, P, res, keep_rails=True)
        return res['best'], plan_changes(it)

    def full_list(self, d, tr):
        H = self.H[d]
        P = self.P(d, tr)
        starts = sorted({H.dep[h] for h in H.by_from[0] if T_FROM <= H.dep[h] <= T_UNTIL})
        return [(x, S.search(H, P, x, latest_board=x)['best']) for x in starts]


def plan_changes(it):
    legs = it['legs']
    out = []
    for k, t in enumerate(it['transfers']):
        a, b = legs[k], legs[k + 1]
        out.append({'sid': t['sid'], 'ra': a['rail_out'], 'rb': b['rail_in'], 'arr': t['arrive'][-5:],
                    'dep': t['depart'][-5:], 'wait': t['wait_min'],
                    'from_train': a['train'], 'to_train': b['train'],
                    'rails': f"{S.short_rail(a['rail_out'])}→{S.short_rail(b['rail_in'])}"})
    return {'dep': it['start']['time'], 'arr': it['end']['time'], 'arr_abs': it['end']['abs'], 'changes': out,
            'legs': [f"{l['dep'][-5:]} {l['from']}→{l['to']} {l['arr'][-5:]} {l['railway']} {l['train']}"
                     for l in legs]}


class Family:
    """a table family for the master problem.
    keys: F1 = station sid, F5 = (sid, railway pair).  layers: 'R' (relaxed, default dR) and, if coupled, 'T' (tight,
    default dT) sharing the explicit values.  lo/hi = domain of explicit values.  shift: 'F3' coupling T = R - 1."""

    def __init__(self, name, pairs=False, coupled=False, lo=LO, hi=HI, dR=3, dT=2, shift=False, pareto=False):
        self.name, self.pairs, self.coupled, self.lo, self.hi = name, pairs, coupled, lo, hi
        self.pareto = pareto
        self.dR, self.dT, self.shift = dR, dT, shift

    def values(self, iv):
        """iv {key: {'R': [lo,hi], 'T': [lo,hi]}} -> ({(layer,key): value}, cost) or None if contradictory"""
        val, cost = {}, 0
        for k, I in iv.items():
            IR = I.get('R', [self.lo, self.hi])
            if IR[0] > IR[1]:
                return None
            if not self.coupled:
                v = min(max(self.dR, IR[0]), IR[1])
                val[('R', k)] = v
                cost += v != self.dR
                continue
            IT = I.get('T', [self.lo, self.hi])
            if self.shift:                 # T = R - 1 everywhere (F3: default + extra)
                lo, hi = max(IR[0], IT[0] + 1), min(IR[1], IT[1] + 1)
                if lo > hi:
                    return None
                v = min(max(self.dR, lo), hi)
                val[('R', k)], val[('T', k)] = v, v - 1
                cost += v != self.dR
                continue
            if IR[0] <= self.dR <= IR[1] and IT[0] <= self.dT <= IT[1]:
                val[('R', k)], val[('T', k)] = self.dR, self.dT
                continue
            lo, hi = max(IR[0], IT[0]), min(IR[1], IT[1])
            if lo > hi:
                return None
            v = min(max(self.dR, lo), hi)
            val[('R', k)] = val[('T', k)] = v
            cost += 1
        return val, cost

    def table(self, val, layer):
        default = self.dR if layer == 'R' else self.dT
        st, pr = {}, {}
        for (ly, k), v in val.items():
            if ly != layer or v == default:
                continue
            if self.pairs:
                pr[k] = v
            else:
                st[k] = v
        return TableTr(default, st, pr)

    def get(self, val, layer, key):
        return val.get((layer, key), self.dR if layer == 'R' else self.dT)


def lit_true(fam, val, lit):
    ly, k, op, c = lit
    v = fam.get(val, ly, k)
    return v >= c if op == 'ge' else v <= c


def master(fam, clauses, max_cost=12, node_limit=2_000_000):
    """minimum-cost assignment satisfying all clauses (iterative deepening DFS on bound literals).
    -> (val, cost) | ('unsat', None) | ('limit', None)"""
    nodes = [0]
    cl = [c for c in clauses]

    def tighten(iv, lit):
        ly, k, op, c = lit
        I = {kk: dict(vv) for kk, vv in iv.items()} if False else dict(iv)
        cur = dict(I.get(k, {}))
        lo, hi = cur.get(ly, [fam.lo, fam.hi])
        lo, hi = (max(lo, c), hi) if op == 'ge' else (lo, min(hi, c))
        if lo > hi:
            return None
        cur[ly] = [lo, hi]
        I[k] = cur
        return I

    def dfs(iv, bound, seen):
        nodes[0] += 1
        if nodes[0] > node_limit:
            raise TimeoutError
        r = fam.values(iv)
        if r is None:
            return None
        val, cost = r
        if cost > bound:
            return None
        sig = tuple(sorted((k, tuple(sorted((a, tuple(b)) for a, b in v.items()))) for k, v in iv.items()))
        if sig in seen:
            return None
        seen.add(sig)
        viol = [c for c in cl if not any(lit_true(fam, val, l) for l in c)]
        if not viol:
            return val, cost
        c = min(viol, key=len)                       # most constrained violated clause first
        dev = {k for (ly, k), v in val.items() if v != (fam.dR if ly == 'R' else fam.dT)}
        for l in sorted(c, key=lambda l: l[1] not in dev):   # re-using an explicit key costs nothing
            iv2 = tighten(iv, l)
            if iv2 is not None:
                got = dfs(iv2, bound, seen)
                if got is not None:
                    return got
        return None
    try:
        for b in range(max_cost + 1):
            got = dfs({}, b, set())
            if got is not None:
                return got
    except TimeoutError:
        return 'limit', None
    return 'unsat', None


def claim_list(fam):
    out = [('R', d, dep, arr) for d in DIRS for dep, arr in claimed('relaxed', d)]
    if fam.coupled:
        out += [('T', d, dep, arr) for d in DIRS for dep, arr in claimed('tight', d)]
    return out


def pareto_bounds(O, mode, d):
    """Pareto equality (engine tie rule: equal arrival -> latest departure) as lower bounds on EA(dep) for every
    other boarding departure in the window: departures before claimed row k (and after row k-1) must arrive no
    earlier than a_k; departures after the last claimed row must be infeasible (bound INF)."""
    rows = claimed(mode, d)
    H = O.H[d]
    starts = sorted({H.dep[h] for h in H.by_from[0] if T_FROM <= H.dep[h] <= T_UNTIL})
    out = []
    for x in starts:
        if any(x == dk for dk, _ in rows):
            continue
        nxt = [ak for dk, ak in rows if dk > x]
        out.append((x, nxt[0] if nxt else S.INF))
    return out


def constraint_list(fam, O):
    """[(layer, dir, dep, arr, kind)]: kind 'eq' = claimed pair, 'ge' = Pareto lower bound (only fam.pareto)"""
    out = [c + ('eq',) for c in claim_list(fam)]
    if getattr(fam, 'pareto', False):
        for ly, mode in (('R', 'relaxed'),) + ((('T', 'tight'),) if fam.coupled else ()):
            for d in DIRS:
                out += [(ly, d, x, b, 'ge') for x, b in pareto_bounds(O, mode, d)]
    return out


def qx(pred, B, C, delta):
    """QuickXplain: minimal X subset of C with pred(B + X) (pred monotone, pred(B + C) true)"""
    if delta and pred(B):
        return []
    if len(C) == 1:
        return list(C)
    h = len(C) // 2
    C1, C2 = C[:h], C[h:]
    X2 = qx(pred, B + C1, C2, bool(C1))
    X1 = qx(pred, B + X2, C1, bool(X2))
    return X1 + X2


def generalize(fam, O, ly, d, dep, arr, val, kind, plan=None):
    """A claim is violated under val.  kind 'block' (engine arrives EARLIER than the claim) or 'support' (LATER /
    infeasible).  Returns a clause valid for EVERY table of the family (monotonicity: raising a value never makes
    an arrival earlier):
      block:   K = minimal key set such that 'K at its current value, every other key at fam.hi' still arrives
               earlier; then each k in K is raised as far as it can go with that still true (c_k); clause
               OR_k  x_k >= c_k + 1.
      support: dual with fam.lo, lowering; clause OR_k x_k <= c_k - 1.
    Empty clause = the claim is impossible in this family (even the extreme table violates it)."""
    blk = kind == 'block'
    fill = fam.hi if blk else fam.lo

    def cur(k):
        return fam.get(val, ly, k)

    def bad_with(assign):
        st, pr = {}, {}
        for k, v in assign.items():
            if isinstance(k, tuple):
                pr[k] = v
            else:
                st[k] = v
        got, _ = O.run(d, dep, TableTr(fill, st, pr))
        return (got is not None and got < arr) if blk else (got is None or got > arr)

    if fam.pairs:
        def st_assign(K):
            return {(s, p): cur((s, p)) for s in K for p in O.pairs_at[s]}
        stations = [s for s in O.all_stations if any(cur((s, p)) != fill for p in O.pairs_at[s])]
    else:
        def st_assign(K):
            return {s: cur(s) for s in K}
        stations = [s for s in O.all_stations if cur(s) != fill]
    if blk and plan is not None:
        # the early plan itself survives with only its own change stations at their current values (its waits are
        # >= those values), so they already make the predicate true: start the minimisation there (faster)
        ps = {c['sid'] for c in plan['changes']}
        sub = [s for s in stations if s in ps]
        if bad_with(st_assign(sub)):
            stations = sub
    if not bad_with(st_assign(stations)):
        raise RuntimeError('generalize called on a claim that is not violated')
    if bad_with({}):
        return []
    Ks = qx(lambda K: bad_with(st_assign(K)), [], stations, False)
    if fam.pairs:
        keys = [(s, p) for s in Ks for p in sorted(O.pairs_at[s]) if cur((s, p)) != fill]
        keys = qx(lambda K: bad_with({k: cur(k) for k in K}), [], keys, False)
    else:
        keys = Ks
    z = {k: cur(k) for k in keys}
    lits = []
    for k in keys:
        if blk:          # largest c in [cur, hi] with bad still true
            lo, hi = z[k], fam.hi
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if bad_with({**z, k: mid}):
                    lo = mid
                else:
                    hi = mid - 1
            z[k] = lo
            if lo + 1 <= fam.hi:
                lits.append((ly, k, 'ge', lo + 1))
        else:            # smallest c in [lo, cur] with bad still true
            lo, hi = fam.lo, z[k]
            while lo < hi:
                mid = (lo + hi) // 2
                if bad_with({**z, k: mid}):
                    hi = mid
                else:
                    lo = mid + 1
            z[k] = lo
            if lo - 1 >= fam.lo:
                lits.append((ly, k, 'le', lo - 1))
    return lits


_GEN = {}


def _gen_worker(args):
    O, fam = _GEN['O'], _GEN['fam']
    return generalize(fam, O, *args)


def lit_to_json(l):
    ly, k, op, c = l
    return [ly, k if isinstance(k, str) else [k[0], list(k[1])], op, c]


def lit_from_json(l):
    ly, k, op, c = l
    return (ly, k if isinstance(k, str) else (k[0], tuple(k[1])), op, c)


def cegar(fam, O, max_iter=5000, max_cost=12, time_limit=None, ckpt=None, jobs=1):
    """lazy clause generation; clauses are valid for every table of the family, so a checkpoint can be resumed"""
    clauses, origin, hist = [], [], []
    if ckpt and os.path.exists(ckpt):
        c0 = json.load(open(ckpt, encoding='utf-8'))
        clauses = [[lit_from_json(l) for l in c] for c in c0['clauses']]
        origin = c0['origin']
        log(f'  resumed {len(clauses)} clauses from {os.path.relpath(ckpt, ROOT)}')
    t0 = time.time()
    pool = None
    if jobs > 1:
        import multiprocessing as mp
        _GEN.update(O=O, fam=fam)
        pool = mp.get_context('fork').Pool(jobs)

    def save():
        if ckpt:
            json.dump({'family': fam.name, 'clauses': [[lit_to_json(l) for l in c] for c in clauses],
                       'origin': origin}, open(ckpt, 'w', encoding='utf-8'), ensure_ascii=False)
    last_cost = 0
    best_cand = None
    try:
        for it in range(max_iter):
            if any(not c for c in clauses):
                return {'family': fam.name, 'result': 'none', 'clauses': clauses, 'origin': origin,
                        'iterations': it, 'sec': round(time.time() - t0, 1),
                        'empty_clause': next(i for i, c in enumerate(clauses) if not c)}
            r = master(fam, clauses, max_cost)
            if r[0] in ('unsat', 'limit'):
                return {'family': fam.name, 'result': 'none' if r[0] == 'unsat' else 'search-limit',
                        'clauses': clauses, 'origin': origin, 'iterations': it, 'sec': round(time.time() - t0, 1),
                        'max_cost': max_cost, 'lower_bound': last_cost}
            val, cost = r
            last_cost = cost
            if time_limit and time.time() - t0 > time_limit:
                return {'family': fam.name, 'result': 'time-limit', 'clauses': clauses, 'origin': origin,
                        'iterations': it, 'sec': round(time.time() - t0, 1), 'lower_bound': cost,
                        'last_candidate': val, 'best_candidate': best_cand}
            bad = []
            for ly, d, dep, arr, kd in constraint_list(fam, O):
                got, plan = O.run(d, dep, fam.table(val, ly), plan=kd == 'eq')
                if got is not None and got < arr:
                    if kd == 'ge':
                        got, plan = O.run(d, dep, fam.table(val, ly), plan=True)
                    bad.append(['block', ly, d, dep, arr, got, None, plan])
                elif kd == 'eq' and (got is None or got > arr):
                    bad.append(['support', ly, d, dep, arr, got, None, plan])
            hist.append({'cost': cost, 'n_bad': len(bad)})
            if best_cand is None or len(bad) < best_cand[0]:
                best_cand = (len(bad), val, [f"{b[1]} {b[2]} {S.hm(b[3])}->{S.hm(b[4])}: {b[0]} (engine "
                                             f"{S.hm(b[5]) if b[5] else None})" for b in bad])
            if not bad:
                save()
                return {'family': fam.name, 'result': 'found', 'cost': cost, 'val': val, 'clauses': clauses,
                        'origin': origin, 'iterations': it + 1, 'sec': round(time.time() - t0, 1), 'history': hist}
            work = [(b[1], b[2], b[3], b[4], val, b[0], b[7]) for b in bad]
            cls = pool.map(_gen_worker, work, chunksize=1) if pool and len(work) > 1 else \
                [generalize(fam, O, *w) for w in work]
            for b, c in zip(bad, cls):
                kind, ly, d, dep, arr, got, _, plan = b
                clauses.append(c)
                origin.append({'kind': kind, 'layer': ly, 'dir': d, 'dep': S.hm(dep),
                           'claim': S.hm(arr) if arr < S.INF else 'infeasible',
                               'engine': S.hm(got) if got else None, 'iteration': it, 'candidate_cost': cost,
                               'plan': plan})
            save()
            if it % 5 == 0:
                log(f'  {fam.name} it {it}: cost {cost}, {len(bad)} violated, {len(clauses)} clauses, '
                    f'{time.time() - t0:.0f}s')
        return {'family': fam.name, 'result': 'iteration-limit', 'clauses': clauses, 'origin': origin,
                'lower_bound': last_cost}
    finally:
        if pool:
            pool.terminate()


def min_unsat_core(fam, clauses):
    """deletion-based minimal unsatisfiable subset of clause indices"""
    idx = list(range(len(clauses)))
    k = 0
    while k < len(idx):
        trial = idx[:k] + idx[k + 1:]
        r = master(fam, [clauses[i] for i in trial], max_cost=len(fam_keys(clauses)) + 1)
        if r[0] == 'unsat':
            idx = trial
        else:
            k += 1
    return idx


def fam_keys(clauses):
    return {l[1] for c in clauses for l in c}


def fmt_val(fam, val):
    out = {}
    for (ly, k), v in sorted(val.items(), key=lambda x: str(x)):
        default = fam.dR if ly == 'R' else fam.dT
        if v == default:
            continue
        kk = k if isinstance(k, str) else f"{k[0]} {S.short_rail(k[1][0])}⇄{S.short_rail(k[1][1])}"
        out.setdefault(kk, {})[ly] = v
    return out


def table_json(fam, val, layer):
    t = fam.table(val, layer)
    pairs = [{'sid': s, 'railways': [p[0], p[1]], 'minutes': v} for (s, p), v in sorted(t.pr.items())]
    return {'note': f'inferred by src/claim_check.py, family {fam.name}, layer {layer}', 'default': t.default,
            'stations': dict(sorted(t.st.items())), 'pairs': pairs}


def explain_claims(O, tr_of, label):
    """per relaxed claim: the engine plan under a table (arrival + changes)"""
    out = []
    for d in DIRS:
        for dep, arr in claimed('relaxed', d):
            got, plan = O.run(d, dep, tr_of, plan=True)
            out.append({'dir': d, 'dep': S.hm(dep), 'claim': S.hm(arr), 'engine': S.hm(got) if got else None,
                        'status': 'worse' if got is None or got > arr else ('exact' if got == arr else 'better'),
                        'plan': plan, 'model': label})
    return out


FAMS = {'F1': lambda: Family('F1 (relaxed only)', coupled=False),
        'F1c': lambda: Family('F1 (+tight, shared explicit values)', coupled=True),
        'F2': lambda: Family('F2 m=max(3,e) (relaxed only)', coupled=False, lo=3),
        'F3': lambda: Family('F3 m=default+extra, extra>=0 (relaxed only)', coupled=False, lo=3),
        'F3c': lambda: Family('F3 (+tight: tight = relaxed - 1)', coupled=True, lo=2, shift=True),
        'F5': lambda: Family('F5 (relaxed only, by railway pair)', pairs=True, coupled=False),
        'F5c': lambda: Family('F5 (+tight, by railway pair)', pairs=True, coupled=True),
        'F1p': lambda: Family('F1 (relaxed only) + Relaxed Pareto list equal', coupled=False, pareto=True),
        'F1cp': lambda: Family('F1 (+tight) + both Pareto lists equal', coupled=True, pareto=True)}


def cmd_infer_family(args):
    fid = args.family
    fam = FAMS[fid]()
    O = Oracle(BASE)
    log('family', fam.name)
    r = cegar(fam, O, time_limit=args.time_limit * 60, ckpt=os.path.join(WORK, f'cegar_{fid}.json'),
              jobs=args.gen_jobs)
    out = {'id': fid, 'name': fam.name, 'result': r['result'], 'iterations': r.get('iterations'),
           'sec': r.get('sec'), 'n_clauses': len(r['clauses']), 'lower_bound': r.get('lower_bound'),
           'oracle_calls_main': O.ncalls}
    if r['result'] == 'found':
        out['cost'] = r['cost']
        out['explicit'] = fmt_val(fam, r['val'])
        for ly in (('R', 'T') if fam.coupled else ('R',)):
            tj = table_json(fam, r['val'], ly)
            p = os.path.join(WORK, f'inferred_{fid}_{ly}.json')
            json.dump(tj, open(p, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
            out.setdefault('table_files', {})[ly] = os.path.relpath(p, ROOT)
        out['value_ranges'] = value_ranges(fam, O, r['val'])
    elif r['result'] == 'none':
        core = [r['empty_clause']] if 'empty_clause' in r else min_unsat_core(fam, r['clauses'])
        out['conflict'] = [{k: v for k, v in r['origin'][i].items() if k != 'plan'} |
                           {'clause': [fmt_lit(l) for l in r['clauses'][i]], 'plan': r['origin'][i]['plan']}
                           for i in core]
    elif r.get('last_candidate'):
        out['last_candidate'] = fmt_val(fam, r['last_candidate'])
        if r.get('best_candidate'):
            nb, v, viol = r['best_candidate']
            out['best_candidate'] = {'n_violated': nb, 'explicit': fmt_val(fam, v), 'violated': viol}
    out['clauses'] = [{'from': {k: v for k, v in o.items() if k != 'plan'}, 'lits': [fmt_lit(l) for l in c]}
                      for o, c in zip(r['origin'], r['clauses'])]
    json.dump(out, open(os.path.join(WORK, f'infer_{fid}.json'), 'w', encoding='utf-8'), ensure_ascii=False,
              indent=1, default=list)
    log(f'  -> {r["result"]} {out.get("explicit", "")} ({out["n_clauses"]} clauses, {out["sec"]}s)')


def cmd_infer(args):
    O = Oracle(BASE)
    res = {'base': BASE, 'families': {}}
    if not args.no_spawn:
        procs = []
        for fid in (args.only.split(',') if args.only else FAMS):
            heavy = fid in ('F1', 'F1c', 'F5', 'F5c', 'F1p', 'F1cp')
            cmd = [sys.executable, '-I', os.path.abspath(__file__), 'infer-family', '--family', fid,
                   '--time-limit', str(args.time_limit), '--gen-jobs', '2' if heavy else '1']
            procs.append(subprocess.Popen(cmd, cwd=ROOT,
                                          stderr=open(os.path.join(WORK, f'infer_{fid}.log'), 'w')))
        for p in procs:
            p.wait()
    for fid in FAMS:
        p = os.path.join(WORK, f'infer_{fid}.json')
        if os.path.exists(p):
            res['families'][FAMS[fid]().name] = json.load(open(p, encoding='utf-8'))
    # F4: our table scaled / default 3
    res['F4'] = f4_scan(O)
    # structure: plans under all-3, our table default 3, and the found table
    res['plans_all3'] = explain_claims(O, TableTr(3), 'every transfer 3')
    res['plans_T3'] = explain_claims(O, S.Transfers(OUR, 1.0, 3), 'our table, default 3')
    res['plans_T2'] = explain_claims(O, S.Transfers(OUR, 1.0, 2), 'our table, default 2')
    best = pick_relaxed(res)
    if best:
        fam_name, tj = best
        res['best_relaxed_family'] = fam_name
        tr = table_from_json(tj)
        res['plans_inferred'] = explain_claims(O, tr, fam_name)
        res['inferred_full'] = {d: [(S.hm(a), S.hm(b) if b else None) for a, b in O.full_list(d, tr)] for d in DIRS}
        res['inferred_pareto'] = {d: [(S.hm(a), S.hm(b)) for a, b in pareto(O.full_list(d, tr))] for d in DIRS}
        res['inferred_pareto_equal'] = {d: pareto(O.full_list(d, tr)) == claimed('relaxed', d) for d in DIRS}
    res['simple'] = simple_explanations(O)
    res['oracle_calls'] = O.ncalls
    json.dump(res, open(os.path.join(WORK, 'infer.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1,
              default=list)
    log('infer written')


def table_from_json(tj):
    tj = json.load(open(os.path.join(ROOT, tj), encoding='utf-8')) if isinstance(tj, str) else tj
    pr = {(p['sid'], pkey(*p['railways'])): p['minutes'] for p in tj.get('pairs', [])}
    return TableTr(tj['default'], tj.get('stations', {}), pr)


def pick_relaxed(res):
    order = ['F1 (+tight) + both Pareto lists equal', 'F1 (relaxed only) + Relaxed Pareto list equal',
             'F1 (+tight, shared explicit values)', 'F1 (relaxed only)', 'F5 (+tight, by railway pair)',
             'F5 (relaxed only, by railway pair)']
    for n in order:
        f = res['families'].get(n)
        if f and f['result'] == 'found':
            return n, f['table_files']['R']
    return None


def fmt_lit(l):
    ly, k, op, c = l
    kk = k if isinstance(k, str) else f"{k[0]} {S.short_rail(k[1][0])}⇄{S.short_rail(k[1][1])}"
    return f"{ly}:{kk}{'>=' if op == 'ge' else '<='}{c}"


def value_ranges(fam, O, val):
    """for each explicit key: the values (lo..hi) it may take with everything else fixed (all claims still exact)"""
    out = {}
    keys = sorted({k for (ly, k), v in val.items() if v != (fam.dR if ly == 'R' else fam.dT)}, key=str)
    for k in keys:
        ok = []
        for v in range(fam.lo, fam.hi + 1):
            v2 = dict(val)
            for ly in (('R', 'T') if fam.coupled else ('R',)):
                if (ly, k) in v2 or fam.coupled:
                    v2[(ly, k)] = v - 1 if (fam.shift and ly == 'T') else v
            good = True
            for ly, d, dep, arr, kd in constraint_list(fam, O):
                got, _ = O.run(d, dep, fam.table(v2, ly))
                if (got != arr) if kd == 'eq' else (got is not None and got < arr):
                    good = False
                    break
            if good:
                ok.append(v)
        kk = k if isinstance(k, str) else f"{k[0]} {S.short_rail(k[1][0])}⇄{S.short_rail(k[1][1])}"
        out[kk] = ok
    return out


def f4_scan(O):
    rows = []
    for dflt in (None, 2, 3, 4):
        for f10 in range(2, 21):
            f = f10 / 10
            for fixed_default in ((False, True) if dflt is not None else (False,)):
                base = S.Transfers(OUR, f, dflt)
                if fixed_default:      # stations scaled, default NOT scaled
                    base = FixedDefault(base, dflt)
                n_ex, det = 0, []
                for d in DIRS:
                    for dep, arr in claimed('relaxed', d):
                        got, _ = O.run(d, dep, base)
                        n_ex += got == arr
                        det.append(S.hm(got) if got else None)
                rows.append({'scale': f, 'default': dflt if dflt is not None else 4,
                             'default_scaled': not fixed_default, 'n_exact': n_ex, 'arrivals': det})
    rows.sort(key=lambda r: -r['n_exact'])
    return {'best_n_exact': rows[0]['n_exact'], 'rows': rows,
            'claims_order': [f'{d} {a}->{b}' for d in DIRS for a, b in CLAIMS['relaxed'][d]]}


class FixedDefault:
    def __init__(self, base, dflt):
        self.base, self.dflt = base, dflt

    def get(self, sid, ra, rb):
        if base_is_default(self.base, sid, ra, rb):
            return self.dflt
        return self.base.get(sid, ra, rb)


def base_is_default(tr, sid, ra, rb):
    for pa, pb, _ in tr.pairs.get(sid, ()):
        if (tr._m(pa, ra) and tr._m(pb, rb)) or (tr._m(pa, rb) and tr._m(pb, ra)):
            return False
    return sid not in tr.stations


def times_along(H, res):
    """[(station, kind, minute)] of every call of the itinerary's hops"""
    hops = S.chain(res, res['besth'])
    out = []
    for h in hops:
        out.append((H.route.pst[H.frm[h]], 'dep', H.dep[h]))
        out.append((H.route.pst[H.to[h]], 'arr', H.arr[h]))
    return out


def simple_explanations(O):
    out = {}
    models = {'all 3': TableTr(3), 'all 2': TableTr(2), 'our table d3': S.Transfers(OUR, 1.0, 3),
              'our table d2': S.Transfers(OUR, 1.0, 2), 'our table d4': S.Transfers(OUR, 1.0, 4),
              'all 4': TableTr(4)}
    # (1) per claim and model: earliest arrival; mixed rows; tie rules
    per = []
    for m in MODES:
        for d in DIRS:
            for dep, arr in claimed(m, d):
                row = {'mode': m, 'dir': d, 'dep': S.hm(dep), 'claim': S.hm(arr)}
                for name, tr in models.items():
                    got, _ = O.run(d, dep, tr)
                    row[name] = S.hm(got) if got else None
                per.append(row)
    out['per_claim_models'] = per
    # (2) other station of the route: is the claimed time a call time (arr or dep) of the plan, near the ends?
    near = []
    for m in MODES:
        for d in DIRS:
            for dep, arr in claimed(m, d):
                for name in ('all 3', 'our table d3', 'all 2'):
                    H = O.H[d]
                    P = O.P(d, models[name])
                    # claimed arrival as an arrival at some station of the plan of the claimed departure
                    res = S.plan_search(H, P, dep, latest_board=dep)
                    hits = []
                    if res['best'] is not None:
                        for st, kd, t in times_along(H, res):
                            if t == arr:
                                hits.append(f'{kd} {st}')
                    # and: is there a plan whose first train passes a station near R[0] at 'dep'?
                    near.append({'mode': m, 'dir': d, 'dep': S.hm(dep), 'claim': S.hm(arr), 'model': name,
                                 'engine': S.hm(res['best']) if res['best'] else None,
                                 'claimed_arrival_is_a_call_of_this_plan_at': hits})
    out['other_station'] = near
    # (3) measured to / from 松戸 or 新松戸: arrival time at that station of the earliest-arrival plan
    ends = {}
    for d in DIRS:
        H = O.H[d]
        R = H.route.R
        ends[d] = [s for s in ('松戸', '新松戸', '北松戸', '馬橋', '北小金') if s in H.route.pos]
    out['end_stations_on_route'] = {d: [(s, O.H[d].route.pos[s]) for s in ends[d]] for d in DIRS}
    # (4) Pareto with other tie rule / other windows, under the models
    win = []
    for name in ('all 3', 'our table d3'):
        for d in DIRS:
            fl = O.full_list(d, models[name])
            for tie in ('latest', 'earliest'):
                for lo, hi in (('04:00', '16:00'), ('05:00', '16:00'), ('04:00', '15:30'), ('06:00', '16:00')):
                    pl = pareto([(a, b) for a, b in fl if S.pmin(lo) <= a <= S.pmin(hi)], tie)
                    win.append({'model': name, 'dir': d, 'tie': tie, 'window': f'{lo}-{hi}',
                                'pareto': [(S.hm(a), S.hm(b)) for a, b in pl],
                                'equals_relaxed': pl == claimed('relaxed', d)})
    out['pareto_variants'] = win
    return out


# ------------------------------------------------------------------------------------------- Part 3: plans
def our_min(sid, ra, rb, _t=[]):
    if not _t:
        _t.append(S.Transfers(OUR))
    return _t[0].get(sid, ra, rb)


def cmd_plans(args):
    inf = json.load(open(os.path.join(WORK, 'infer.json'), encoding='utf-8'))
    grid = json.load(open(os.path.join(WORK, 'grid.json'), encoding='utf-8'))
    best_t = grid['ranking']['tight'][0]
    hs = hyp_id(BASE['route'], BASE['tb'], BASE['ltd'], BASE['overnight'], 'U2')
    top = [x for x in grid['hypotheses'] if x['id'] == best_t][0]
    hsr = [x for x in grid['hypotheses'] if x['id'] == hs]
    if hsr and hsr[0]['tight']['n'] == top['tight']['n'] and hsr[0]['tight'].get('pareto_equal_both'):
        best_t = hs            # tie at the top: prefer H* (the published 1048.1 plan)
    h = next(x for x in grid['hypotheses'] if x['id'] == best_t)
    route = os.path.join(ROOT, 'out/routes', h['route'] + '.json')
    tb = ['--turnback', 'a', '--tb-overlap', 'ends', '--tb-require', TBREQ[h['tb']]] if TBREQ[h['tb']] else \
        (['--turnback', 'a', '--tb-overlap', 'ends'] if h['tb'] == 'opt' else [])
    base = tb + (['--ltdexp', h['ltd']] if h['ltd'] != 'no' else [])
    if h['overnight'] != 'ours':
        raise SystemExit('plans: only implemented for our overnight rule')
    flags = {'tight': (base + tr_cli(h['transfers']), {'kind': 'grid', 'id': best_t, 'transfers': h['transfers']})}
    fam = inf.get('best_relaxed_family')
    if fam:
        tfile = inf['families'][fam]['table_files']['R']
        flags['relaxed'] = (base + ['--transfers', tfile], {'kind': 'inferred', 'family': fam, 'transfers_file': tfile})
    else:
        best_r = grid['ranking']['relaxed'][0]
        hr = next(x for x in grid['hypotheses'] if x['id'] == best_r)
        flags['relaxed'] = (base + tr_cli(hr['transfers']), {'kind': 'grid', 'id': best_r})
    os.makedirs(OUT, exist_ok=True)
    rows = []
    for m in MODES:
        fl, info = flags[m]
        for d in DIRS:
            for dep, arr in CLAIMS[m][d]:
                fn = os.path.join(OUT, f'plan_{m}_{d}_{dep.replace(":", "")}.json')
                cmd = [os.path.join(ROOT, '.venv/bin/python'), '-I', os.path.join(ROOT, 'src/schedule.py'), 'plan',
                       os.path.relpath(route, ROOT)] + (['--reverse'] if d == 'rev' else []) + \
                    ['--start', dep, '--latest-board', dep] + fl + ['--out', os.path.relpath(fn, ROOT)]
                p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
                if p.returncode != 0:
                    rows.append({'mode': m, 'dir': d, 'dep': dep, 'claim': arr, 'error': p.stderr[-500:]})
                    continue
                it = json.load(open(fn, encoding='utf-8'))
                row = {'mode': m, 'dir': d, 'dep': dep, 'claim': arr, 'file': os.path.relpath(fn, ROOT),
                       'cmd': ' '.join(cmd[2:]), 'feasible': it['feasible'], 'model': info}
                if it['feasible']:
                    row.update({'first_dep': it['start']['time'], 'arrival': it['end']['time'],
                                'first_dep_ok': it['start']['time'][-5:] == dep,
                                'arrival_ok': it['end']['time'][-5:] == arr and it['end']['abs'] >= 1440,
                                'ridden_km': it.get('ridden_km', it.get('total_km')),
                                'n_transfers': it['n_transfers']})
                    sub = []
                    for k, t in enumerate(it['transfers']):
                        a, b = it['legs'][k], it['legs'][k + 1]
                        ra, rb = a['railway'].split('→')[-1], b['railway'].split('→')[0]   # short names
                        need = our_min(t['sid'], ra, rb)
                        if t['wait_min'] < need:
                            sub.append({'sid': t['sid'], 'rails': f"{ra}→{rb}", 'arrive': t['arrive'][-5:],
                                        'depart': t['depart'][-5:], 'wait': t['wait_min'], 'our_min': need,
                                        'short_by': need - t['wait_min']})
                    sub.sort(key=lambda x: (-x['short_by'], x['wait']))
                    row['below_our_min'] = sub
                    row['n_below_our_min'] = len(sub)
                    row['worst3'] = sub[:3]
                rows.append(row)
    # validation with the independent checker, with the plan's own transfer table and with ours (negative control)
    val = {}
    for m in MODES:
        files = [r['file'] for r in rows if r['mode'] == m and r.get('feasible')]
        fl, info = flags[m]
        tfile = info.get('transfers_file') or (os.path.relpath(UNIFORM, ROOT) if info['transfers'][0] == 'U'
                                               else os.path.relpath(S.DEF_TRANSFERS, ROOT))
        for label, tf in (('same table', tfile),
                          ('our station/pair table, default from the plan flags (negative control)', None)):
            cmd = [os.path.join(ROOT, '.venv/bin/python'), '-I', os.path.join(ROOT, 'tests/verify/check_claim_plans.py'),
                   '--route', os.path.relpath(route, ROOT)] + (['--transfers', tf] if tf else []) + files
            p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
            val[f'{m} / {label}'] = {'cmd': ' '.join(cmd[2:]), 'exit': p.returncode,
                                     'summary': [l for l in p.stdout.splitlines() if ': ' in l and ' ok (' in l],
                                     'n_error_lines': sum(1 for l in p.stdout.splitlines() if 'ERROR' in l),
                                     'stderr_tail': p.stderr[-300:] if p.returncode not in (0, 1) else ''}
    json.dump({'plans': rows, 'validation': val, 'flags': {m: f[0] for m, f in flags.items()}},
              open(os.path.join(WORK, 'plans.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    log('plans written')


# ------------------------------------------------------------------------------------------- report
def cmd_report(args):
    grid = json.load(open(os.path.join(WORK, 'grid.json'), encoding='utf-8'))
    inf = json.load(open(os.path.join(WORK, 'infer.json'), encoding='utf-8'))
    pl = json.load(open(os.path.join(WORK, 'plans.json'), encoding='utf-8'))
    H = {h['id']: h for h in grid['hypotheses']}
    rep = {'claims': CLAIMS}
    # ranking
    for m in MODES:
        top = []
        for hid in grid['ranking'][m][:40]:
            h = H[hid]
            top.append({'id': hid, 'scope': h['scope'], 'n': h[m]['n'], 'pareto_equal_both': h[m].get('pareto_equal_both'),
                        'pairs': [f"{p['dir']} {p['dep']}→{p['claim']}: {p['status']}"
                                  + (f" ({p['engine']})" if p['status'] != 'exact' else '') for p in h[m]['pairs']]})
        rep[f'ranking_{m}'] = top
    # uniqueness / identifiability for tight
    full = [h for h in grid['hypotheses'] if h['scope'] == 'full']
    perfect = [h['id'] for h in full if h['tight']['n'].get('exact', 0) == 7 and h['tight'].get('pareto_equal_both')]
    seven = [h['id'] for h in grid['hypotheses'] if h['tight']['n'].get('exact', 0) == 7]
    hstar = hyp_id('mf002', 'req2', 'no', 'ours', 'U2')
    rep['tight_7of7'] = seven
    rep['tight_7of7_and_pareto'] = perfect
    rep['hstar'] = hstar
    rep['hstar_in_grid'] = hstar in H
    ident = {}
    hs = H.get(hstar)
    if hs:
        dims = {'route': 'route', 'tb': 'tb', 'ltd': 'ltd', 'overnight': 'overnight', 'transfers': 'transfers'}
        for dim in dims:
            alts = []
            for h in grid['hypotheses']:
                if all(h[k] == hs[k] for k in dims if k != dim) and h[dim] != hs[dim]:
                    alts.append({'value': h[dim], 'exact': h['tight']['n'].get('exact', 0),
                                 'pareto_equal_both': h['tight'].get('pareto_equal_both'),
                                 'same_lists': h['scope'] == 'full' and same_lists(grid, hstar, h['id'])})
            ident[dim] = alts
    rep['identifiability'] = ident
    rep['grid_meta'] = {k: grid[k] for k in ('routes', 'n_route_files', 'pruning', 'skipped_configs', 'grid_seconds')}
    rep['grid_meta']['n_hypotheses'] = len(grid['hypotheses'])
    rep['grid_meta']['night_wait_extra'] = grid.get('night_wait_extra', '(not recorded: grid made before 2026-12-11)')
    rep['grid_meta']['n_full'] = len(full)
    rep['relaxed_best_in_grid'] = max(h['relaxed']['n'].get('exact', 0) for h in grid['hypotheses'])
    rep['inference'] = inf
    rep['plans'] = pl
    json.dump(rep, open(os.path.join(OUT, 'claim_check.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    open(os.path.join(OUT, 'claim_check.md'), 'w', encoding='utf-8').write(render_md(rep, grid))
    log('report written')


def same_lists(grid, a, b):
    import duckdb
    p = os.path.join(WORK, 'grid_lists.parquet')
    q = f"""select count(*) from (select dir, dep_abs, arr_abs from '{p}' where hyp = ? except
            select dir, dep_abs, arr_abs from '{p}' where hyp = ?)"""
    con = duckdb.connect()
    n1 = con.execute(q, [a, b]).fetchone()[0]
    n2 = con.execute(q, [b, a]).fetchone()[0]
    return n1 == 0 and n2 == 0


def render_md(rep, grid):
    L = ['# Claim check: 北小金–馬橋 "Tight / Relaxed" options', '',
         'Times like 37:08 are absolute minutes from 12/31 00:00 (37:08 = 01/01 13:08).', '',
         'Generated by `src/claim_check.py` (data: data/work/claim/grid.json, infer.json, plans.json, '
         'grid_lists.parquet).', '']
    L += ['## Claims', '']
    for m in MODES:
        for d in DIRS:
            L.append(f"- {m} {d} ({CLAIMS['directions'][d]}): " + ' · '.join(f'{a} → {b}' for a, b in CLAIMS[m][d]))
    gm = rep['grid_meta']
    inf0 = rep['inference']
    fams = inf0['families']
    found = {n: f for n, f in fams.items() if f['result'] == 'found'}
    L += ['', '## Summary', '',
          f"- **Tight**: {len(rep['tight_7of7'])} grid hypotheses give all 7 pairs exactly; "
          f"{len(rep['tight_7of7_and_pareto'])} also give exactly the claimed Pareto lists: "
          + ', '.join(f'`{x}`' for x in rep['tight_7of7_and_pareto']) +
          '. All are route 北小金–馬橋 1035.1 km (mf002) or the same route without the 神田 node (mf005, 1034.0 km) '
          'with 160-2-1 ridden to 東京, ordinary trains, OUR overnight rule and EVERY change of train = 2 min. '
          'The claims are reproducible but only under a 2-minute-everywhere model that is far below realistic '
          'minimums (see Part 3).',
          f"- **Relaxed**: best grid hypothesis {rep['relaxed_best_in_grid']}/6 exact; no simple model gives all six. "
          + ('Tables of the families ' + ', '.join(f"{n} ({f['cost']} explicit values)" for n, f in found.items())
             + ' reproduce the six pairs; every one of them needs 4 explicit values, always including 八王子 >= 17 '
             'min and 大宮 <= 1 min (a contrived table, not a plausible "3 min default").  '
             f"Table used for Part 3: {inf0.get('best_relaxed_family')}; its Pareto lists equal the claimed ones: "
             f"{inf0.get('inferred_pareto_equal')}.  With the Tight results also required (same explicit values, "
             f"default 2) AND both Pareto lists equal: "
             + str({k: (v['result'], v.get('lower_bound')) for k, v in fams.items() if 'both Pareto' in k})
             if found else 'No table of the searched families reproduces them.'),
          '']
    L += ['## Part 1 — hypothesis grid', '',
          f"{gm['n_hypotheses']} hypotheses ({gm['n_full']} with full departure lists + Pareto), "
          f"{len(gm['routes'])} distinct routes of the pair from {gm['n_route_files']} route files.", '']
    L += ['Pruning: ' + ' / '.join(gm['pruning']), '']
    if gm['skipped_configs']:
        L += ['Skipped (turn-back requirement does not match the route): ' +
              ', '.join(sorted({f"{s['route']} {s['tb']}" for s in gm['skipped_configs']}))[:1500], '']
    for m in MODES:
        npairs = 7 if m == 'tight' else 6
        L += [f'### Ranking — {m} ({npairs} pairs)', '', '| # | hypothesis | exact | better | worse | Pareto = claim |',
              '|---|---|---|---|---|---|']
        for k, r in enumerate(rep[f'ranking_{m}'][:20]):
            L.append(f"| {k + 1} | `{r['id']}` | {r['n'].get('exact', 0)} | {r['n'].get('better', 0)} | "
                     f"{r['n'].get('worse', 0)} | {r['pareto_equal_both']} |")
        L.append('')
        for r in rep[f'ranking_{m}'][:3]:
            L.append(f"- `{r['id']}`: " + '; '.join(r['pairs']))
        L.append('')
    L += ['### Uniqueness and identifiability (Tight)', '',
          f"- hypotheses with 7/7 exact: {len(rep['tight_7of7'])}; with 7/7 exact AND Pareto = claim in both "
          f"directions: {len(rep['tight_7of7_and_pareto'])}", '']
    for h in rep['tight_7of7']:
        L.append(f'  - `{h}`' + (' (Pareto equal)' if h in rep['tight_7of7_and_pareto'] else ''))
    L += ['', f"Changing one assumption of H* = `{rep['hstar']}` (7 = still all seven exact):", '']
    for dim, alts in rep['identifiability'].items():
        ok = [a['value'] for a in alts if a['exact'] == 7]
        bad = [f"{a['value']}({a['exact']})" for a in alts if a['exact'] != 7]
        same = [a['value'] for a in alts if a.get('same_lists')]
        L.append(f"- **{dim}**: still 7/7 with {ok or '—'}; identical full departure lists with "
                 f"{same or '—'}; fewer with {', '.join(bad) or '—'}")
    inf = rep['inference']
    L += ['', '## Part 2 — hidden transfer table of "Relaxed"', '',
          f"Base: {inf['base']} (route, turn-backs, trains, overnight of the best Tight hypothesis).", '']
    for name, f in inf['families'].items():
        line = f"- **{name}**: {f['result']}"
        if f['result'] == 'found':
            line += f" — {f['cost']} explicit value(s): {json.dumps(f['explicit'], ensure_ascii=False)}; " \
                    f"value ranges (one at a time): {json.dumps(f.get('value_ranges'), ensure_ascii=False)}"
        if f.get('conflict'):
            line += ' — conflict: ' + ' | '.join(
                f"{c['kind']} {c['layer']} {c['dir']} {c['dep']}→{c['claim']} (engine {c['engine']}): "
                f"{' or '.join(c['clause']) or 'EMPTY (impossible even with every free value at its lowest)'}"
                for c in f['conflict'])
        if f['result'] in ('time-limit', 'iteration-limit', 'search-limit'):
            line += f" — no table with fewer than {f.get('lower_bound')} explicit values exists (proved by the clause " \
                    f"set); search stopped"
            if f.get('best_candidate'):
                bc = f['best_candidate']
                line += f"; best candidate seen ({bc['n_violated']} constraints violated): " \
                        f"{json.dumps(bc['explicit'], ensure_ascii=False)}, violated: {'; '.join(bc['violated'][:6])}"
        line += f" [{f['n_clauses']} clauses, {f['iterations']} iterations, {f['sec']}s]"
        L.append(line)
    f4 = inf['F4']
    L += ['', f"- **F4** (our table x factor 0.2..2.0, default 4/2/3/4 scaled or not): best {f4['best_n_exact']}/6 "
          f"exact; top rows: " + '; '.join(f"x{r['scale']} d{r['default']}{'' if r['default_scaled'] else ' (unscaled)'}"
                                          f" -> {r['n_exact']}" for r in f4['rows'][:5]), '']
    if inf.get('plans_inferred'):
        L += [f"Plans under the inferred table ({inf['best_relaxed_family']}); Pareto equal to the claim: "
              f"{inf.get('inferred_pareto_equal')}; Pareto: {inf.get('inferred_pareto')}", '']
        for p in inf['plans_inferred']:
            ch = p['plan']['changes'] if p['plan'] else []
            low = [f"{c['sid']} {c['rails']} {c['arr']}→{c['dep']} ({c['wait']})" for c in ch if c['wait'] < 3]
            L.append(f"- {p['dir']} {p['dep']}→{p['claim']}: engine {p['engine']} ({p['status']}); changes < 3 min: "
                     f"{', '.join(low) or 'none'}")
        L.append('')
    L += ['Per claim under simple models (earliest arrival):', '', '| mode | dir | dep | claim | ' +
          ' | '.join(k for k in inf['simple']['per_claim_models'][0] if k not in ('mode', 'dir', 'dep', 'claim')) + ' |',
          '|' + '---|' * (4 + len(inf['simple']['per_claim_models'][0]) - 4)]
    for r in inf['simple']['per_claim_models']:
        L.append('| ' + ' | '.join(str(v) for v in r.values()) + ' |')
    L.append('')
    hits = [x for x in inf['simple']['other_station'] if x['claimed_arrival_is_a_call_of_this_plan_at']]
    L.append('Claimed arrival equal to a call time of the plan at some station (other-station test): ' +
             ('; '.join(f"{x['mode']} {x['dir']} {x['dep']}→{x['claim']} [{x['model']}]: "
                        f"{x['claimed_arrival_is_a_call_of_this_plan_at']}" for x in hits) or 'none'))
    pv = [x for x in inf['simple']['pareto_variants'] if x['equals_relaxed']]
    L.append('')
    L.append('Pareto variants (tie rule / window) that reproduce a Relaxed row: ' +
             ('; '.join(f"{x['model']} {x['dir']} {x['tie']} {x['window']}" for x in pv) or 'none'))
    L += ['', '## Part 3 — the 13 plans', '', '| mode | dir | dep→claim | file | first dep ok | arrival ok | '
          'changes | below our min | worst three (station rails wait/our min) |', '|---|---|---|---|---|---|---|---|---|']
    for r in rep['plans']['plans']:
        if 'error' in r:
            L.append(f"| {r['mode']} | {r['dir']} | {r['dep']}→{r['claim']} | ERROR | | | | | {r['error'][:80]} |")
            continue
        w = '; '.join(f"{x['sid']} {x['rails']} {x['arrive']}→{x['depart']} {x['wait']}/{x['our_min']}"
                      for x in r.get('worst3', []))
        L.append(f"| {r['mode']} | {r['dir']} | {r['dep']}→{r['claim']} | {os.path.basename(r['file'])} | "
                 f"{r.get('first_dep_ok')} | {r.get('arrival_ok')} | {r.get('n_transfers')} | "
                 f"{r.get('n_below_our_min')} | {w} |")
    L += ['', 'Validation (tests/verify/check_claim_plans.py = tests/verify/check_turnback.py with the given transfer '
          'table):', '']
    for k, v in rep['plans']['validation'].items():
        n_ok = sum(1 for x in v['summary'] if ' 1 ok (' in x)
        n_bad = sum(1 for x in v['summary'] if ' 1 BAD' in x)
        L.append(f"- {k}: exit {v['exit']}; files ok {n_ok}, BAD {n_bad}; error lines {v['n_error_lines']}")
    L.append('')
    return '\n'.join(L)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['grid', 'promote', 'rescore', 'infer-family', 'infer', 'plans', 'report', 'all'])
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--family', choices=sorted(FAMS))
    ap.add_argument('--time-limit', type=float, default=150, help='minutes per family (infer)')
    ap.add_argument('--gen-jobs', type=int, default=2)
    ap.add_argument('--only', help='infer: comma list of family ids to (re)run; the others are only aggregated')
    ap.add_argument('--no-spawn', action='store_true', help='infer: only aggregate existing infer_<family>.json')
    a = ap.parse_args()
    global CLAIMS
    import claims_input
    CLAIMS = claims_input.load_claims(os.path.join(WORK, 'claims.json'))
    os.makedirs(OUT, exist_ok=True)
    if a.cmd in ('grid', 'all'):
        cmd_grid(a)
    if a.cmd in ('promote', 'all'):
        cmd_promote(a)
    if a.cmd == 'rescore':
        cmd_rescore(a)
    if a.cmd == 'infer-family':
        cmd_infer_family(a)
    if a.cmd in ('infer', 'all'):
        cmd_infer(a)
    if a.cmd in ('plans', 'all'):
        cmd_plans(a)
    if a.cmd in ('report', 'all'):
        cmd_report(a)


if __name__ == '__main__':
    main()
