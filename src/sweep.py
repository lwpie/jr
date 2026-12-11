#!/usr/bin/env python3
"""Timetable-feasibility sweep over candidate 大回り routes (Task B).

Steps (run with -I):
  sweep.py routes     best route (solver kbest K=1) of every minimum-fare pair -> out/routes_pairs/pp_<a>_<b>.json
  sweep.py sweep      scheduler (official night data, default settings, first departure 04:00-16:00, both
                      directions) on every candidate: out/routes/mf*.json, out/routes/ld*.json, out/routes_pairs/pp_*;
                      then the fare-ladder fallback: for every frontier fare level whose winner ld<L>_1 is not
                      feasible, the 20 next-best pairs with fare <= L (best route each, kbest K=1; ids lx_<a>_<b>,
                      or the pp_ route if the pair is a minimum-fare pair) are swept too.
                      -> data/parquet/feasibility.parquet
  sweep.py ladder     ladder fallback stage 2 on the covered graph (see step_ladder); appends to feasibility.parquet,
                      bounds -> data/parquet/feasibility_ladder_bounds.json
  sweep.py report     -> out/feasibility_summary.md
  sweep.py export     -> out/itineraries.json (champion plans, alternatives, ladder) + one itinerary file per exported
                      plan in out/itineraries/sweep/ and replay validation of each with tests/validate_itinerary.py
  sweep.py all        everything in order
Options: --jobs N (default 8), --limit N (debug: only the first N candidates per group)

Coverage: a route is "covered" iff every one of its segments lies on some stop-to-stop hop of a train in the
timetable data that the sweep may ride, i.e. not a limited express (regular SaturdayHoliday records + night file;
since 2026-12-10 limited-express hops no longer count, see context(); a hop x->y covers the edges of its shortest path,
or of its real path for the HOP_VIA exceptions).  Uncovered routes are not scheduled (feasible = NULL).
Feasibility = the scheduler finds an itinerary whose first train leaves R[0] between 12/31 04:00 and 16:00
(any arrival), under the overnight rule W = 25:15-28:15 (waiting during W only at all-night stations: the night
file's announced ones plus the enabled stations of this tree's overnight-wait policy data/night_wait_extra.json,
recorded as flags.night_wait_extra / meta.night_wait_extra in every export).
"""
import argparse, json, os, subprocess, sys, time
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))
import schedule as S  # noqa: E402

PQ = os.path.join(ROOT, 'data/parquet')
OUT = os.path.join(ROOT, 'out')
ROUTES = os.path.join(OUT, 'routes')
RPAIRS = os.path.join(OUT, 'routes_pairs')
WORK = os.path.join(ROOT, 'data/work')
SGRAPH = os.path.join(ROOT, 'data/sgraph.txt')
SOLVER = os.path.join(ROOT, 'build/solver')
FEAS = os.path.join(PQ, 'feasibility.parquet')
SUMMARY = os.path.join(OUT, 'feasibility_summary.md')
EXPORT = os.path.join(OUT, 'itineraries.json')
VALDIR = os.path.join(OUT, 'itineraries', 'sweep')
VALIDATOR = os.path.join(ROOT, 'tests/validate_itinerary.py')
PY = sys.executable

T_FROM, T_UNTIL = S.pmin('04:00'), S.pmin('16:00')
W_START, W_END = '25:15', '28:15'
NIGHT = S.DEF_ALLNIGHT
NIGHT_EXTRA = S.night_wait_extra()      # this tree's overnight-wait policy (stations added to the all-night set)
FLAGS = {'calendar': 'SaturdayHoliday', 'days': 2, 'allnight': True, 'allow_ltdexp': False,
         'min_transfer_scale': 1.0, 'default_transfer': None, 'w_start': W_START, 'w_end': W_END,
         'allnight_file': os.path.relpath(NIGHT, ROOT),
         'transfers': os.path.relpath(S.DEF_TRANSFERS, ROOT),
         'night_wait_extra': NIGHT_EXTRA}
N_NEXT = 20          # ladder fallback: next-best pairs per level
ARGS = None


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, file=sys.stderr, flush=True)


def con():
    import duckdb
    return duckdb.connect()


# ----------------------------------------------------------------------------- route generation
def kbest1(pairs, tag, graph=SGRAPH):
    """pairs [(a_idx, b_idx)] -> {(a, b): (len10, [idx...])} via solver kbest K=1"""
    os.makedirs(WORK, exist_ok=True)
    qf, of = os.path.join(WORK, f'sweep_{tag}_q.txt'), os.path.join(WORK, f'sweep_{tag}_out.jsonl')
    with open(qf, 'w') as f:
        f.write(f'{len(pairs)}\n')
        for a, b in pairs:
            f.write(f'{a} {b} -1 -1\n')
    r = subprocess.run([SOLVER, 'kbest', graph, qf, of, '1', str(ARGS.jobs)], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr)
    out = {}
    for line in open(of):
        if line.strip():
            d = json.loads(line)
            if d['paths']:
                p = d['paths'][0]
                out[(d['u'], d['v'])] = (p['len'], p['nodes'])
    assert set(out) <= set(pairs), 'solver output does not match the queries'
    return out


_RT = None


def route_tools():
    global _RT
    if _RT is None:
        import pipeline
        _RT = pipeline.route_tools(), pipeline.junction_legs, pipeline.verify_route
    return _RT


def bulk(pairs, tag, graph):
    """pairs -> {pair: longest simple path length10} via solver bulk"""
    os.makedirs(WORK, exist_ok=True)
    qf, of = os.path.join(WORK, f'sweep_{tag}_q.txt'), os.path.join(WORK, f'sweep_{tag}_out.txt')
    with open(qf, 'w') as f:
        f.write(f'{len(pairs)}\n')
        for a, b in pairs:
            f.write(f'{a} {b} -1 -1\n')
    r = subprocess.run([SOLVER, 'bulk', graph, qf, of, str(ARGS.jobs)], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr)
    vals = [int(x) for x in open(of).read().split()]
    assert len(vals) == len(pairs)
    return dict(zip(pairs, vals))


def write_pair_routes(pairs, prefix, tag, graph=SGRAPH):
    """best route of every pair -> out/routes_pairs/<prefix>_<a>_<b>.json; -> {pair: path}"""
    (sids, idx, seg, deg), junction_legs, verify_route = route_tools()
    c = con()
    info = {(a, b): d for a, b, d in c.execute(f"select a_idx, b_idx, dist10 from '{PQ}/pairs.parquet'").fetchall()}
    res = kbest1(pairs, tag, graph)
    os.makedirs(RPAIRS, exist_ok=True)
    paths = {}
    for (a, b), (L, st) in res.items():
        assert st[0] == a and st[-1] == b and verify_route(st, seg) == L
        rid = f'{prefix}_{a}_{b}'
        obj = {'id': rid, 'a': sids[a], 'b': sids[b], 'total10': L, 'direct10': info[(a, b)],
               'stations': [sids[x] for x in st], 'junction_legs': junction_legs(st, seg, deg, sids),
               'n_stations': len(st)}
        p = os.path.join(RPAIRS, rid + '.json')
        with open(p, 'w') as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
        paths[(a, b)] = p
    return paths


def step_routes():
    t0 = time.time()
    c = con()
    # sold = false (data/unsold_pairs.json, e.g. 北千住–綾瀬, 第16条の5: fares NULL) is not a minimum-fare pair
    pairs = [tuple(r) for r in c.execute(f"""select a_idx, b_idx, longest10 from '{PQ}/pairs.parquet'
                                             where sold and fare_ticket = (select min(fare_ticket)
                                                                           from '{PQ}/pairs.parquet' where sold)
                                             order by a_idx, b_idx""").fetchall()]
    if os.path.isdir(RPAIRS):
        for fn in os.listdir(RPAIRS):
            if fn.startswith('pp_') and fn.endswith('.json'):
                os.remove(os.path.join(RPAIRS, fn))
    paths = write_pair_routes([(a, b) for a, b, _ in pairs], 'pp', 'pp')
    for a, b, L in pairs:
        assert json.load(open(paths[(a, b)]))['total10'] == L, (a, b)
    log(f'routes: {len(paths)} pair-best routes written to {os.path.relpath(RPAIRS, ROOT)} ({time.time() - t0:.1f} s)')


# ----------------------------------------------------------------------------- scheduler context
_C = {}


def context():
    if not _C:
        net = S.load_network()
        recs = S.load_records(FLAGS['calendar'])
        an, A, cancels = S.load_night(NIGHT, extra=NIGHT_EXTRA)
        ds = S.day_sets_for(recs, FLAGS['days'], an, cancels)
        tr = S.load_transfers(S.DEF_TRANSFERS, FLAGS['min_transfer_scale'], FLAGS['default_transfer'])
        P = S.Params(tr, S.pmin(W_START), S.pmin(W_END), A)
        # coverage counts only trains the sweep may ride: no limited expresses (FLAGS allow_ltdexp False).  Up to the
        # 2026-12-09 data this was the same set (686 edges either way); the dated 12/31 limited expresses of JR's
        # all-day notes (あずさ75/79/83号 甲府-松本, ひたち41/43/45号 高萩-いわき; src/build_dated_notes.py) added 32
        # edges covered ONLY by limited expresses, which made routes over them "covered" but never schedulable and
        # flooded ladder stage 2 with such routes (2026-12-10, out/REVISION_20261210.md).
        ds_cov = ds if FLAGS['allow_ltdexp'] else \
            [([r for r in rs if 'LimitedExpress' not in (r['type'] or '')], off, tag) for rs, off, tag in ds]
        _C.update(net=net, ds=ds, P=P, covered=covered_edges(net, ds_cov))
        log(f'context: {len(recs)} regular records, night file {os.path.relpath(NIGHT, ROOT)} ({len(an)} records, '
            f'{len(cancels)} cancel rules, {len(A)} all-night stations incl. overnight-wait policy '
            f'{A.extra}), {len(_C["covered"])} covered edges')
    return _C


def covered_edges(net, ds):
    """undirected network edges lying on a stop-to-stop hop of some train"""
    hops = set()
    for records, _, _ in ds:
        for r in records:
            st = r['stops']
            for k in range(len(st) - 1):
                x, y = st[k][0], st[k + 1][0]
                if x in net.adj and y in net.adj and x != y:
                    hops.add((x, y) if x < y else (y, x))
    cov = set()
    for x, y in hops:
        via = net.via(x, y)
        if via is not None:
            for u, v in zip(via, via[1:]):
                cov.add(frozenset((u, v)))
            continue
        dx, dy = net.dist_from(x), net.dist_from(y)
        D = dx.get(y)
        if D is None:
            continue
        for u, du in dx.items():
            if du > D:
                continue
            for v, w in net.adj[u].items():
                if du + w + dy.get(v, S.INF) == D:
                    cov.add(frozenset((u, v)))
    return cov


def uncovered_segments(stations, cov):
    return [(a, b) for a, b in zip(stations, stations[1:]) if frozenset((a, b)) not in cov]


def compress(segs):
    """[(a,b),(b,c),(x,y)] -> ['a–c','x–y'] (consecutive segments merged)"""
    out = []
    for a, b in segs:
        if out and out[-1][1] == a:
            out[-1][1] = b
        else:
            out.append([a, b])
    return [f'{a}–{b}' for a, b in out]


# ----------------------------------------------------------------------------- one evaluation
def evaluate(task):
    C = context()
    path, rid, group, rev, fare, levels = task
    r = json.load(open(path, encoding='utf-8'))
    row = {'route_id': rid, 'group': group, 'a': r['a'], 'b': r['b'], 'total10': r['total10'],
           'fare_ticket': fare, 'direction': 'rev' if rev else 'fwd', 'levels': levels, 'route_file':
           os.path.relpath(path, ROOT), 'n_stations': len(r['stations'])}
    unc = uncovered_segments(r['stations'], C['covered'])
    row['covered'] = not unc
    row['uncovered'] = compress(unc)
    if unc:
        return row
    t0 = time.time()
    try:
        rt = S.Route(r['stations'], C['net'], rid, rev)
        H = S.Hops(rt, C['ds'])
        P = C['P']
        n_st, n_ok, pairs, pareto = S.profile(H, P, T_FROM, T_UNTIL, jobs=1)
        row['n_departures_tried'] = n_st
        row['feasible'] = bool(pairs)
        row['n_feasible_departures'] = len(pairs)
        if pairs:
            row['earliest_dep'] = min(d for d, _ in pairs)
            row['latest_dep'] = max(d for d, _ in pairs)
            row['earliest_arr'] = min(a for _, a in pairs)
            row['latest_arr'] = max(a for _, a in pairs)
            row['best_duration_min'] = min(a - d for d, a in pairs)
            d, a = min(pairs, key=lambda x: (x[1], -x[0]))      # earliest arrival, latest such departure
            it = S.build_itinerary(H, P, S.plan_search(H, P, d, latest_board=d))   # tie-break (rule 5)
            assert it['feasible'] and it['end']['abs'] == a
            row['rep_dep'], row['rep_arr'] = d, a
            row['overnight_where'] = it['overnight']['where'] if it.get('overnight') else None
            row['n_transfers'] = it['n_transfers']
            row['allnight_special_legs'] = sum(1 for l in it['legs'] if l['train_id'].startswith(('Official.X.', 'AllNight.')))
        else:
            ex = S.explain(H, P, T_FROM, latest_board=T_UNTIL)
            row['explain_furthest'] = ex['furthest_station']
            row['explain_furthest_index'] = ex['furthest_index']
            row['explain_time'] = ex.get('earliest_arrival')
            row['explain_reason'] = '; '.join(ex['diagnosis']) or None
            row['explain_no_train_segments'] = len(ex['segments_without_any_usable_train'])
    except Exception as e:      # noqa: BLE001 -- recorded, reported
        row['error'] = f'{type(e).__name__}: {e}'
    row['sec'] = round(time.time() - t0, 2)
    return row


SCHEMA = None


def schema():
    import pyarrow as pa
    return pa.schema([
        ('route_id', pa.string()), ('group', pa.string()), ('a', pa.string()), ('b', pa.string()),
        ('total10', pa.int32()), ('fare_ticket', pa.int32()), ('direction', pa.string()),
        ('levels', pa.list_(pa.int32())), ('route_file', pa.string()), ('n_stations', pa.int32()),
        ('covered', pa.bool_()), ('uncovered', pa.list_(pa.string())),
        ('feasible', pa.bool_()), ('n_departures_tried', pa.int32()), ('n_feasible_departures', pa.int32()),
        ('earliest_dep', pa.int32()), ('latest_dep', pa.int32()), ('earliest_arr', pa.int32()),
        ('latest_arr', pa.int32()), ('best_duration_min', pa.int32()),
        ('rep_dep', pa.int32()), ('rep_arr', pa.int32()), ('overnight_where', pa.string()),
        ('n_transfers', pa.int32()), ('allnight_special_legs', pa.int32()),
        ('explain_furthest', pa.string()), ('explain_furthest_index', pa.int32()), ('explain_time', pa.string()),
        ('explain_reason', pa.string()), ('explain_no_train_segments', pa.int32()),
        ('error', pa.string()), ('sec', pa.float32())])


def run_tasks(tasks):
    import multiprocessing as mp
    context()                                   # load once, inherited by the forked workers
    rows, t0 = [], time.time()
    with mp.get_context('fork').Pool(ARGS.jobs) as pool:
        for k, row in enumerate(pool.imap_unordered(evaluate, tasks, chunksize=1), 1):
            rows.append(row)
            if k % 100 == 0 or k == len(tasks):
                log(f'  {k}/{len(tasks)} evaluated ({time.time() - t0:.0f} s)')
    return rows


def route_tasks(path, rid, group, fare, levels=None):
    return [(path, rid, group, rev, fare, levels) for rev in (False, True)]


def step_sweep():
    t0 = time.time()
    c = con()
    fare = {(a, b): f for a, b, f in c.execute(f"select a, b, fare_ticket from '{PQ}/pairs.parquet' where sold").fetchall()}
    fare_of = lambda r: fare.get((r['a'], r['b']), fare.get((r['b'], r['a'])))
    tasks = []
    groups = {'mf': sorted(f for f in os.listdir(ROUTES) if f.startswith('mf')),
              'ld': sorted(f for f in os.listdir(ROUTES) if f.startswith('ld')),
              'pp': sorted(f for f in os.listdir(RPAIRS) if f.startswith('pp_'))}
    for g, fns in groups.items():
        if ARGS.limit:
            fns = fns[:ARGS.limit]
        for fn in fns:
            p = os.path.join(ROUTES if g != 'pp' else RPAIRS, fn)
            r = json.load(open(p, encoding='utf-8'))
            lv = [int(r['id'][2:].split('_')[0])] if g == 'ld' else None
            tasks += route_tasks(p, r['id'], g, fare_of(r), lv)
    log(f'sweep: {len(tasks)} route-directions ({", ".join(f"{g} {len(v)}" for g, v in groups.items())})')
    rows = run_tasks(tasks)

    # ---- fare-ladder fallback
    frontier = [f for (f,) in c.execute(f"select fare_ticket from '{PQ}/ladder.parquet' where frontier order by 1").fetchall()]
    feas_route = defaultdict(bool)
    for r in rows:
        feas_route[r['route_id']] |= bool(r.get('feasible'))
    sidx = dict(c.execute(f"select sid, idx from '{PQ}/station_index.parquet'").fetchall())
    ld_pairs = defaultdict(set)
    for r in rows:
        if r['group'] == 'ld':
            ld_pairs[r['levels'][0]].add(tuple(sorted((sidx[r['a']], sidx[r['b']]))))
    pp_ids = {tuple(int(x) for x in f[3:-5].split('_')): os.path.join(RPAIRS, f) for f in groups['pp']}
    need, lx_levels = [], defaultdict(list)
    for L in frontier:
        if f'ld{L}_1' not in feas_route or feas_route[f'ld{L}_1']:
            continue
        nxt = c.execute(f"""select a_idx, b_idx from '{PQ}/pairs.parquet' where sold and fare_ticket <= {L}
                            order by longest10 desc, a_idx, b_idx limit {N_NEXT + len(ld_pairs[L])}""").fetchall()
        nxt = [tuple(p) for p in nxt if tuple(sorted(p)) not in ld_pairs[L]][:N_NEXT]
        log(f'ladder level {L}: winner ld{L}_1 not feasible -> {len(nxt)} next-best pairs')
        for p in nxt:
            lx_levels[p].append(L)
            need.append(p)
    need = sorted(set(need))
    gen = [p for p in need if p not in pp_ids]
    lx_paths = write_pair_routes(gen, 'lx', 'lx') if gen else {}
    have = {r['route_id'] for r in rows}
    tasks2 = []
    for p in need:
        path = pp_ids.get(p) or lx_paths[p]
        rid = os.path.basename(path)[:-5]
        if rid in have:                     # pp route already swept: just attach the ladder levels
            for r in rows:
                if r['route_id'] == rid:
                    r['levels'] = sorted(set((r['levels'] or []) + lx_levels[p]))
            continue
        r = json.load(open(path, encoding='utf-8'))
        tasks2 += route_tasks(path, rid, 'lx', fare_of(r), sorted(lx_levels[p]))
    if tasks2:
        log(f'ladder fallback: {len(tasks2)} route-directions')
        rows += run_tasks(tasks2)

    write_rows(rows, t0)


def write_rows(rows, t0):
    import pyarrow as pa, pyarrow.parquet as pq
    sch = schema()
    rows.sort(key=lambda r: ({'mf': 0, 'ld': 1, 'pp': 2, 'lx': 3}[r['group']], -r['total10'], r['route_id'], r['direction']))
    tbl = pa.Table.from_pylist([{k: r.get(k) for k in sch.names} for r in rows], schema=sch)
    pq.write_table(tbl, FEAS)
    n_err = sum(1 for r in rows if r.get('error'))
    log(f'{len(rows)} rows -> {os.path.relpath(FEAS, ROOT)}; errors {n_err}; {time.time() - t0:.0f} s')
    for r in rows:
        if r.get('error'):
            log('  ERROR', r['route_id'], r['direction'], r['error'])


BOUNDS = os.path.join(PQ, 'feasibility_ladder_bounds.json')
COV_GRAPH = os.path.join(WORK, 'sgraph_covered.txt')
N_COV = 10           # ladder stage 2: covered-graph pairs per level and round
COV_ROUNDS = 8


def route_key(path):
    return tuple(json.load(open(os.path.join(ROOT, path), encoding='utf-8'))['stations'])


def best_feasible10(R, L):
    """longest swept route with pair fare <= L that is feasible in some direction (0 if none)"""
    best = 0
    for rid, d in R.items():
        r0 = next(iter(d.values()))
        if r0['fare_ticket'] is not None and r0['fare_ticket'] <= L and route_status(d) == 'feasible':
            best = max(best, r0['total10'])
    return best


def step_ladder():
    """Stage 2 of the ladder fallback.  The next-best pairs of the full graph are mostly NOT covered by the
    timetable (大糸線, 篠ノ井線, 中央東線 beyond 甲府, 常磐線 north of 高萩, ...).  So: covered graph = the station
    graph minus every edge without timetable coverage; bulk longest path on it for every pair with fare <= L and
    full-graph longest > the best feasible km found so far (LB); best covered route (kbest K=1) of the top pairs,
    swept like the others (ids lc_<a>_<b>, group 'lx'); up to COV_ROUNDS rounds of N_COV pairs per level.
    Upper bound per level: UB = max(LB, longest covered route over all pairs with fare <= L) - no covered route of
    that fare can be longer (whether feasible or not)."""
    t0 = time.time()
    rows = load_rows()
    C = context()
    (sids, idx, seg, deg), _, _ = route_tools()
    cov = C['covered']
    edges = [(i, j, k) for (i, j), (k, _) in seg.items() if frozenset((sids[i], sids[j])) in cov]
    os.makedirs(WORK, exist_ok=True)
    with open(COV_GRAPH, 'w') as f:
        f.write(f'{len(sids)} {len(edges)}\n')
        for i, j, k in edges:
            f.write(f'{i} {j} {k}\n')
    log(f'ladder stage 2: covered graph {len(edges)} of {len(seg)} edges -> {os.path.relpath(COV_GRAPH, ROOT)}')
    c = con()
    frontier = [f for (f,) in c.execute(f"select fare_ticket from '{PQ}/ladder.parquet' where frontier order by 1").fetchall()]
    # unsold pairs (sold = false, fares NULL) have no fare level
    P = c.execute(f"select a_idx, b_idx, fare_ticket, longest10 from '{PQ}/pairs.parquet' where sold").fetchall()
    keys = {}
    for r in rows:
        keys.setdefault(route_key(r['route_file']), r['route_id'])
    covlong, tried_cov, info = {}, set(), {}
    for rnd in range(1, COV_ROUNDS + 1):
        R = by_route(rows)
        todo = {}
        for L in frontier:
            w = R.get(f'ld{L}_1')
            if w is None or route_status(w) == 'feasible':
                continue
            LB = best_feasible10(R, L)
            need = [(a, b) for a, b, f, l10 in P if f <= L and l10 > LB and (a, b) not in covlong]
            if need:
                covlong.update(bulk(need, f'cov{rnd}_{L}', COV_GRAPH))
            cand = sorted(((covlong[(a, b)], a, b) for a, b, f, l10 in P
                           if f <= L and l10 > LB and covlong.get((a, b), 0) > LB and (a, b) not in tried_cov),
                          reverse=True)
            ub = max([LB] + [covlong[(a, b)] for a, b, f, l10 in P if f <= L and (a, b) in covlong])
            info[L] = {'lb10_before_round': LB, 'ub10': ub, 'round': rnd}
            if cand:
                todo[L] = [(a, b) for _, a, b in cand[:N_COV]]
        if not todo:
            break
        pairs = sorted({p for v in todo.values() for p in v})
        tried_cov.update(pairs)
        paths = write_pair_routes(pairs, 'lc', f'lc{rnd}', COV_GRAPH)
        tasks = []
        lv = defaultdict(list)
        for L, ps in todo.items():
            for p_ in ps:
                lv[p_].append(L)
        for p_ in pairs:
            if p_ not in paths:
                continue
            path = paths[p_]
            k = route_key(os.path.relpath(path, ROOT))
            rid = os.path.basename(path)[:-5]
            if k in keys:                          # identical to a swept route: attach the levels only
                if keys[k] != rid:
                    os.remove(path)
                for r in rows:
                    if r['route_id'] == keys[k]:
                        r['levels'] = sorted(set((r['levels'] or []) + lv[p_]))
                continue
            keys[k] = rid
            r = json.load(open(path, encoding='utf-8'))
            f = next(f for a, b, f, _ in P if (a, b) == p_)
            tasks += route_tasks(path, rid, 'lx', f, sorted(lv[p_]))
        log(f'ladder stage 2 round {rnd}: {len(todo)} level(s), {len(pairs)} pairs, {len(tasks)} new route-directions')
        if tasks:
            rows += run_tasks(tasks)
    R = by_route(rows)
    for L in info:
        info[L]['lb10_final'] = best_feasible10(R, L)
        info[L]['ub10'] = max(info[L]['ub10'], info[L]['lb10_final'])
    json.dump({'note': step_ladder.__doc__.strip(), 'levels': {str(k): v for k, v in info.items()}},
              open(BOUNDS, 'w'), indent=1, ensure_ascii=False)
    write_rows(rows, t0)


# ----------------------------------------------------------------------------- report
def F(m):
    return S.fmt(m) if m is not None else '-'


def dur(m):
    return '-' if m is None else f'{m // 60}h{m % 60:02d}'


def load_rows():
    import pyarrow.parquet as pq
    return pq.read_table(FEAS).to_pylist()


def by_route(rows):
    d = defaultdict(dict)
    for r in rows:
        d[r['route_id']][r['direction']] = r
    return d


def route_status(dirs):
    rs = list(dirs.values())
    if not rs[0]['covered']:
        return 'not covered'
    if any(r.get('error') for r in rs):
        return 'error'
    return 'feasible' if any(r['feasible'] for r in rs) else 'infeasible'


def ladder_analysis(rows):
    """per frontier level: winner ld<L>_1 and the swept routes with pair fare <= L (any group, duplicates of the
    same station sequence merged) in order of km down to the first feasible one = longest timetable-feasible
    route found for that level; plus the covered-graph upper bound of step_ladder (if computed)."""
    c = con()
    lad = c.execute(f"select fare_ticket, best10 from '{PQ}/ladder.parquet' where frontier order by 1").fetchall()
    R = by_route(rows)
    bounds = json.load(open(BOUNDS))['levels'] if os.path.exists(BOUNDS) else {}
    pref = {'mf': 0, 'ld': 1, 'pp': 2, 'lx': 3}
    uniq = {}
    for rid, d in R.items():
        r0 = next(iter(d.values()))
        if r0['fare_ticket'] is None:
            continue
        k = route_key(r0['route_file'])
        cur = uniq.get(k)
        if cur is None or (pref[r0['group']], rid) < (pref[cur[1]], cur[0]):
            uniq[k] = (rid, r0['group'])
    pool = sorted(((next(iter(R[rid].values())), rid) for rid, _ in uniq.values()),
                  key=lambda x: (-x[0]['total10'], pref[x[0]['group']], x[1]))
    out = []
    for L, best in lad:
        tried, found = [], None
        for r0, rid in pool:
            if r0['fare_ticket'] > L:
                continue
            st = route_status(R[rid])
            tried.append({'route_id': rid, 'km': r0['total10'] / 10, 'pair': f"{r0['a']}–{r0['b']}",
                          'fare': r0['fare_ticket'], 'status': st,
                          'dirs': [k for k, v in R[rid].items() if v.get('feasible')]})
            if st == 'feasible':
                found = rid
                break
        w = R.get(f'ld{L}_1')
        b = bounds.get(str(L))
        out.append({'ticket': L, 'best10': best, 'winner': f'ld{L}_1', 'winner_status': route_status(w) if w else '?',
                    'winner_pair': f"{next(iter(w.values()))['a']}–{next(iter(w.values()))['b']}" if w else None,
                    'tried': tried, 'longest_feasible': found,
                    'covered_upper_bound_km': (b['ub10'] / 10) if b else None})
    return out


def star(where):
    """overnight location with ☆ if it is an all-night station only by the overnight-wait policy"""
    return f'{where} ☆' if where in NIGHT_EXTRA else where


def step_report():
    rows = load_rows()
    R = by_route(rows)
    L = ['# Timetable-feasibility sweep (大回り乗車, 2026-12-31 → 2027-01-01)', '']
    L.append(f'Scheduler: src/schedule.py, official night file `{FLAGS["allnight_file"]}`, calendar SaturdayHoliday '
             f'(12/31 and 1/1), overnight window W = {W_START}–{W_END} (waiting during W only at an all-night station; '
             f'overnight-wait policy data/night_wait_extra.json: '
             f'{"also " + ", ".join(NIGHT_EXTRA) if NIGHT_EXTRA else "none, announced all-night sections only"}), '
             f'minimum transfer times data/transfer_times.json (×1.0), no limited expresses; first departure from R[0] '
             f'between 12/31 04:00 and 16:00 (any arrival).  "covered" = every segment of the route lies on a '
             f'stop-to-stop hop of some train in the timetable data other than a limited express; uncovered routes were '
             f'not scheduled.  '
             f'fwd = a→b as in the route file, rev = b→a.  Generated by src/sweep.py from data/parquet/feasibility.parquet.'
             + ('  ☆ = overnight location that is an all-night station only by the overnight-wait policy.'
                if NIGHT_EXTRA else ''))
    L.append('')
    g = defaultdict(lambda: defaultdict(int))
    for rid, d in R.items():
        g[next(iter(d.values()))['group']][route_status(d)] += 1
    L.append('| group | routes | covered | feasible (≥1 direction) | infeasible | not covered | errors |')
    L.append('|---|---:|---:|---:|---:|---:|---:|')
    for k in ('mf', 'ld', 'pp', 'lx'):
        if k in g:
            s = g[k]
            n = sum(s.values())
            L.append(f"| {k} | {n} | {n - s['not covered']} | {s['feasible']} | {s['infeasible']} | {s['not covered']} | {s['error']} |")
    L.append('')

    def dirs_cell(d, k):
        r = d.get(k)
        if r is None:
            return '-'
        if not r['covered']:
            return 'not covered'
        if r.get('error'):
            return 'error'
        if not r['feasible']:
            return f"✗ (stuck at {r['explain_furthest']} {r['explain_time'] or ''})"
        return (f"✓ {r['n_feasible_departures']} deps {F(r['earliest_dep'])[6:]}–{F(r['latest_dep'])[6:]}, "
                f"arr {F(r['earliest_arr'])}, night: {star(r['overnight_where'])}")

    # (i) champion variants
    L.append('## (i) Champion-pair variants mf001–mf060')
    L.append('')
    mf = sorted([rid for rid in R if rid.startswith('mf')])
    nf = sum(route_status(R[r]) == 'feasible' for r in mf)
    nboth = sum(all(v.get('feasible') for v in R[r].values()) for r in mf)
    L.append(f'{nf} of {len(mf)} feasible in at least one direction, {nboth} in both.')
    L.append('')
    L.append('| route | pair | km | fwd | rev |')
    L.append('|---|---|---:|---|---|')
    for rid in mf:
        d = R[rid]
        r0 = d['fwd']
        L.append(f"| {rid} | {r0['a']}–{r0['b']} | {r0['total10'] / 10} | {dirs_cell(d, 'fwd')} | {dirs_cell(d, 'rev')} |")
    L.append('')

    # (ii) pair-best routes
    pp = [rid for rid in R if rid.startswith('pp_')]
    st = defaultdict(int)
    for rid in pp:
        st[route_status(R[rid])] += 1
    L.append(f'## (ii) Best route of each of the {len(pp)} minimum-fare pairs')
    L.append('')
    L.append(f"{len(pp)} pairs: covered {len(pp) - st['not covered']}, feasible in at least one direction "
             f"{st['feasible']}, infeasible {st['infeasible']}, not covered {st['not covered']}"
             + (f", errors {st['error']}" if st['error'] else '') + '.')
    ndir = defaultdict(int)
    for rid in pp:
        for k, v in R[rid].items():
            if v.get('feasible'):
                ndir[k] += 1
    L.append(f"Feasible directions: fwd {ndir['fwd']}, rev {ndir['rev']}.")
    L.append('')
    unc = defaultdict(int)
    for rid in pp:
        for s in R[rid]['fwd']['uncovered'] or []:
            unc[s] += 1
    if unc:
        L.append('Uncovered stretches (number of pair routes using them): ' +
                 ', '.join(f'{k} ({v})' for k, v in sorted(unc.items(), key=lambda x: -x[1])[:15]))
        L.append('')
    feas = sorted([(R[rid][k], rid) for rid in pp for k in R[rid] if R[rid][k].get('feasible')],
                  key=lambda x: (-x[0]['total10'], x[0]['earliest_arr']))
    L.append('### Top-25 feasible pair-best routes by km (one row per feasible direction)')
    L.append('')
    L.append('| # | route | pair (direction of travel) | km | fare | departures (n) | earliest arrival | best duration | overnight | transfers |')
    L.append('|---:|---|---|---:|---:|---|---|---:|---|---:|')
    seen = []
    for r, rid in feas:
        if len({x for _, x in seen} | {rid}) > 25:
            break
        seen.append((r, rid))
        fr, to = (r['a'], r['b']) if r['direction'] == 'fwd' else (r['b'], r['a'])
        L.append(f"| {len({x for _, x in seen})} | {rid} | {fr}→{to} ({r['direction']}) | {r['total10'] / 10} | "
                 f"{r['fare_ticket']} | {F(r['earliest_dep'])[6:]}–{F(r['latest_dep'])[6:]} ({r['n_feasible_departures']}) | "
                 f"{F(r['earliest_arr'])} | {dur(r['best_duration_min'])} | {star(r['overnight_where'])} | {r['n_transfers']} |")
    L.append('')
    ov = defaultdict(int)
    for rid in pp:
        for k, v in R[rid].items():
            if v.get('feasible'):
                ov[star(v['overnight_where']) or '(trip ends before W)'] += 1
    L.append('### Overnight location (earliest-arrival plan of every feasible pair-best route-direction)')
    L.append('')
    L.append('| overnight | route-directions |')
    L.append('|---|---:|')
    for k, v in sorted(ov.items(), key=lambda x: -x[1]):
        L.append(f'| {k} | {v} |')
    L.append('')
    why = defaultdict(int)
    for rid in pp:
        for k, v in R[rid].items():
            if v['covered'] and not v.get('feasible') and not v.get('error'):
                rs = v['explain_reason'] or ''
                why['route segment without any usable train (e.g. no stop at a junction)' if 'no usable train at all' in rs else
                    'stranded (non-all-night station during W)' if 'stranded' in rs else
                    'no usable departure after arrival (timetable ends: too long for 2 days)' if 'no usable departure' in rs else
                    'transfer time / W rules' if 'cannot continue' in rs else (rs or 'other')] += 1
    if why:
        L.append('Infeasible covered pair-route directions by first diagnosis: ' +
                 ', '.join(f'{k}: {v}' for k, v in sorted(why.items(), key=lambda x: -x[1])))
        st_at = defaultdict(int)
        for rid in pp:
            for k, v in R[rid].items():
                if v['covered'] and not v.get('feasible') and not v.get('error'):
                    st_at[v['explain_furthest']] += 1
        L.append('')
        L.append('Most common furthest station reached by infeasible ones: ' +
                 ', '.join(f'{k} ({v})' for k, v in sorted(st_at.items(), key=lambda x: -x[1])[:12]))
        L.append('')

    # (iii) ladder
    L.append('## (iii) Fare ladder: longest timetable-feasible route per fare level')
    L.append('')
    L.append('Winner = ld<level>_1 (longest route of any pair with fare ≤ level).  If it is not feasible: stage 1 sweeps '
             f'the best routes of the {N_NEXT} next-best pairs (by full-graph longest route, fare ≤ level); stage 2 '
             '(the next-best pairs are mostly on lines without timetable data) builds the *covered graph* (station '
             'graph minus every edge without timetable coverage), computes the longest covered route of every pair '
             f'with fare ≤ level and full-graph longest above the best feasible km so far, and sweeps the best covered '
             f'routes of the top {N_COV} such pairs per level (up to {COV_ROUNDS} rounds).  "Longest feasible found" = '
             'the longest swept route with pair fare ≤ level that is feasible in some direction (routes of lower '
             'levels count, since their fare is lower).  "Covered bound" = longest covered route of any pair with '
             'fare ≤ level: no route of that fare with full timetable coverage is longer, feasible or not.  The '
             'result is exact only among the routes swept (for a pair only its best route is swept).')
    L.append('')
    L.append('| ticket | winner km | winner pair | winner status | longest feasible found | km | pair | fare | direction(s) | covered bound km | routes above it tried |')
    L.append('|---:|---:|---|---|---|---:|---|---:|---|---:|---:|')
    for x in ladder_analysis(rows):
        f = x['tried'][-1] if x['longest_feasible'] else None
        L.append(f"| {x['ticket']} | {x['best10'] / 10} | {x['winner_pair']} | {x['winner_status']} | "
                 f"{x['longest_feasible'] or 'none found'} | {f['km'] if f else '-'} | {f['pair'] if f else '-'} | "
                 f"{f['fare'] if f else '-'} | {','.join(f['dirs']) if f else '-'} | {x['covered_upper_bound_km'] or '-'} | "
                 f"{len(x['tried']) - 1 if f else len(x['tried'])} |")
    L.append('')
    L.append('Candidates tried per level (until the first feasible one):')
    L.append('')
    for x in ladder_analysis(rows):
        tr = x['tried']
        nc = sum(t['status'] == 'not covered' for t in tr)
        shown = [t for t in tr if t['status'] != 'not covered']
        L.append(f"- **{x['ticket']}**: {len(tr)} route(s) tried ({nc} not covered, omitted); " +
                 '; '.join(f"{t['route_id']} {t['pair']} {t['km']} km → {t['status']}" for t in shown))
    L.append('')
    errs = [r for r in rows if r.get('error')]
    if errs:
        L.append('## Errors')
        L += [f"- {r['route_id']} {r['direction']}: {r['error']}" for r in errs]
    with open(SUMMARY, 'w', encoding='utf-8') as f:
        f.write('\n'.join(L) + '\n')
    log(f'report -> {os.path.relpath(SUMMARY, ROOT)}')


# ----------------------------------------------------------------------------- export
def policy_entries():
    """the entries of this tree's overnight-wait policy file (status / basis texts for the export)"""
    if not os.path.exists(S.DEF_NIGHT_EXTRA):
        return []
    return json.load(open(S.DEF_NIGHT_EXTRA, encoding='utf-8')).get('stations', [])


def plan_setup(path, rev):
    C = context()
    r = json.load(open(path, encoding='utf-8'))
    rt = S.Route(r['stations'], C['net'], r['id'], rev)
    return S.Hops(rt, C['ds']), C['P']


def leg_view(l):
    keys = ('from', 'to', 'dep', 'arr', 'dep_abs', 'arr_abs', 'train', 'type', 'railway', 'dest', 'km', 'n_stops',
            'train_id')
    return {k: l.get(k) for k in keys}


def transfer_view(t):
    keys = ('sid', 'arrive', 'depart', 'arrive_abs', 'depart_abs', 'wait_min', 'min_required', 'buffer_min',
            'allnight_station', 'night_extra_station', 'phase', 'critical', 'delaying', 'if_missed_arrival',
            'if_missed_arrival_abs',
            'if_missed_delay_min', 'latest_dep_same_arrival', 'latest_dep_same_arrival_abs',
            'extra_wait_same_arrival_min', 'latest_dep_feasible', 'latest_dep_feasible_abs',
            'latest_dep_feasible_arrival')
    return {k: t[k] for k in keys if k in t}


def plan_id(prefix, it):
    return f"{prefix}_{S.hm(it['start']['abs']).replace(':', '')}"


def plan_view(pid, it):
    on = it.get('overnight')
    return {'id': pid, 'route_id': it['route_id'], 'direction': it['direction'], 'from': it['from'], 'to': it['to'],
            'dep': it['start']['time'], 'dep_abs': it['start']['abs'], 'arr': it['end']['time'],
            'arr_abs': it['end']['abs'], 'duration_min': it['duration_min'], 'total_km': it['total_km'],
            'n_transfers': it['n_transfers'], 'min_buffer_min': it['min_buffer_min'],
            'overnight': ({'where': on['where'], 'pieces': on.get('pieces', []),
                           **({'night_extra_station': on['night_extra_station']} if 'night_extra_station' in on
                              else {})} if on else None),
            'allnight_special_legs': it.get('allnight_special_legs', []),
            'replacement_legs': it.get('replacement_legs', []),
            'dated_extra_legs': it.get('dated_extra_legs', []), 'dated_change_legs': it.get('dated_change_legs', []),
            'slack_summary': it.get('slack_summary'), 'pareto': it.get('pareto'),
            'legs': [leg_view(l) for l in it['legs']], 'transfers': [transfer_view(t) for t in it['transfers']]}


def summary_view(it):
    on = it.get('overnight')
    return {'dep': it['start']['time'], 'dep_abs': it['start']['abs'], 'arr': it['end']['time'],
            'arr_abs': it['end']['abs'], 'duration_min': it['duration_min'],
            'overnight': on['where'] if on else None, 'n_transfers': it['n_transfers']}


VAL = []      # (route file, itinerary file)


def save_for_validation(route_path, pid, it):
    os.makedirs(VALDIR, exist_ok=True)
    doc = dict(it)
    doc['flags'] = FLAGS
    p = os.path.join(VALDIR, pid + '.json')
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    VAL.append((route_path, p))


def run_departures(path, rev):
    H, P = plan_setup(path, rev)
    return S.departures(H, P, T_FROM, T_UNTIL, ARGS.jobs)


def representative(plans, rec, n=8):
    """indices: earliest, latest, recommended, Pareto ones, then evenly spaced fill"""
    k = len(plans)
    want = [0, k - 1] + [i for i, p in enumerate(plans) if p['start']['abs'] == rec]
    want += [i for i, p in enumerate(plans) if p['pareto']]
    sel = []
    for i in want:
        if i not in sel and len(sel) < n:
            sel.append(i)
    step = 1
    while len(sel) < min(n, k):
        m = n - len(sel)
        for j in range(m + step):
            i = round(j * (k - 1) / max(1, m + step - 1))
            if i not in sel and len(sel) < n:
                sel.append(i)
        step += 1
    return sorted(sel)


_BP = {}


def best_plan(path, rid, dirs, prefix):
    """departures() for every feasible direction; the recommended plan of the best direction (by rank_key)"""
    if (path, tuple(dirs)) in _BP:
        return _BP[(path, tuple(dirs))]
    best = None
    for k in dirs:
        D = run_departures(path, k == 'rev')
        rec = next(p for p in D['plans'] if p['start']['abs'] == D['recommended_dep_abs'])
        if best is None or S.rank_key(rec) > S.rank_key(best[1]):
            best = (k, rec, D)
    k, rec, D = best
    pid = plan_id(f'{prefix}_{k}', rec)
    save_for_validation(path, pid, rec)
    _BP[(path, tuple(dirs))] = res = {'direction': k, 'n_feasible_departures': D['n_plans'],
            'feasible_departures': [summary_view(p) for p in D['plans']],
            'plan': plan_view(pid, rec)}
    return res


def step_export():
    t0 = time.time()
    rows = load_rows()
    R = by_route(rows)
    VAL.clear()
    if os.path.isdir(VALDIR):
        for fn in os.listdir(VALDIR):
            if fn.endswith('.json'):
                os.remove(os.path.join(VALDIR, fn))
    tt = json.load(open(S.DEF_TRANSFERS, encoding='utf-8'))
    night = json.load(open(NIGHT, encoding='utf-8'))
    out = {'meta': {
        'generated_by': 'src/sweep.py export', 'generated_at': time.strftime('%Y-%m-%d %H:%M'),
        'timetable_source': 'ODPT-derived open data via mini-tokyo-3d (2026-03 timetable revision), '
                            'data/parquet/tt_*.parquet (src/build_timetable.py)',
        'calendar': 'SaturdayHoliday timetable on both 2026-12-31 (day 0) and 2027-01-01 (day 1)',
        'night_data_source': {'file': FLAGS['allnight_file'], 'note': night.get('note'),
                              'source': night.get('source'), 'counts': night.get('counts'),
                              'n_allnight_stations': len(night.get('allnight_stations', []))},
        'allnight_stations': sorted(night.get('allnight_stations', [])),
        # overnight-wait policy applied on top of allnight_stations (data/night_wait_extra.json; [] = strict)
        'night_wait_extra': NIGHT_EXTRA,
        'night_wait_extra_policy': [e for e in policy_entries() if e.get('station') in NIGHT_EXTRA],
        'overnight_window_W': {'start': f'12/31 {W_START}', 'end': f'12/31 {W_END}', 'start_abs': S.pmin(W_START),
                               'end_abs': S.pmin(W_END),
                               'rule': 'waiting at a station during any part of W only at an all-night station '
                                       '(allnight_stations + night_wait_extra); '
                                       'being on a train during W is always allowed'},
        'first_departure_window': {'from': S.fmt(T_FROM), 'until': S.fmt(T_UNTIL), 'from_abs': T_FROM,
                                   'until_abs': T_UNTIL},
        'transfer_times': {'file': 'data/transfer_times.json', 'scale': 1.0, 'default': tt.get('default'),
                           'stations': tt.get('stations'), 'pairs': tt.get('pairs')},
        'limited_express': 'excluded', 'time_format': '"MM/DD HH:MM" plus *_abs = minutes since 2026-12-31 00:00',
        'stations': 'station ids (sid) as in data/parquet/tokyo_stations.parquet',
        'recommended_criterion': S.rank_key.__doc__.strip()}}

    # champion
    champ = json.load(open(os.path.join(ROUTES, 'mf001.json'), encoding='utf-8'))
    out['champion'] = {'route_id': 'mf001', 'a': champ['a'], 'b': champ['b'], 'km': champ['total10'] / 10,
                       'stations': champ['stations'], 'junction_legs': champ['junction_legs']}
    for k in ('fwd', 'rev'):
        log(f'export: champion {k} departures ...')
        D = run_departures(os.path.join(ROUTES, 'mf001.json'), k == 'rev')
        plans = D['plans']
        rec = D['recommended_dep_abs']
        ids = {p['start']['abs']: plan_id(f'champ_{k}', p) for p in plans}
        sel = representative(plans, rec)
        for i in sel:
            p = plans[i]
            if p['start']['abs'] != rec and not p.get('full_slack'):
                S.full_slack(*plan_setup(os.path.join(ROUTES, 'mf001.json'), k == 'rev'), p)
        recp = next((p for p in plans if p['start']['abs'] == rec), None)
        for i in sel:
            save_for_validation(os.path.join(ROUTES, 'mf001.json'), ids[plans[i]['start']['abs']], plans[i])
        out['champion'][k] = {
            'from': D['from'], 'to': D['to'], 'n_departures_tried': D['n_boarding_departures_tried'],
            'feasible_departures': [dict(summary_view(p), plan_id=ids[p['start']['abs']],
                                         exported=i in sel, pareto=p['pareto']) for i, p in enumerate(plans)],
            'pareto': D['pareto'],
            'plans': [plan_view(ids[plans[i]['start']['abs']], plans[i]) for i in sel],
            'recommended': ids.get(rec),
            'slack': [transfer_view(t) for t in recp['transfers']] if recp else []}

    # alternatives: top-12 feasible distinct MINIMUM-FARE pairs other than the champion pair (higher fares: ladder)
    cpair = frozenset((champ['a'], champ['b']))
    minfare = min(r['fare_ticket'] for r in rows if r['fare_ticket'] is not None)
    cand = []
    for rid, d in R.items():
        r0 = next(iter(d.values()))
        if (route_status(d) == 'feasible' and r0['fare_ticket'] == minfare
                and frozenset((r0['a'], r0['b'])) != cpair):
            cand.append((r0['total10'], rid))
    cand.sort(key=lambda x: (-x[0], x[1]))
    alts, seenp = [], set()
    for L10, rid in cand:
        r0 = next(iter(R[rid].values()))
        pk = frozenset((r0['a'], r0['b']))
        if pk in seenp:
            continue
        seenp.add(pk)
        dirs = [k for k, v in R[rid].items() if v.get('feasible')]
        log(f'export: alternative {len(alts) + 1} {rid} ({L10 / 10} km) {dirs}')
        bp = best_plan(os.path.join(ROOT, r0['route_file']), rid, dirs, f'alt{len(alts) + 1:02d}_{rid}')
        alts.append({'rank': len(alts) + 1, 'route_id': rid, 'group': r0['group'], 'a': r0['a'], 'b': r0['b'],
                     'km': L10 / 10, 'fare_ticket': r0['fare_ticket'], 'feasible_directions': dirs,
                     'route_file': r0['route_file'], 'best': bp})
        if len(alts) == 12:
            break
    out['alternatives'] = alts

    # ladder
    lad = []
    for x in ladder_analysis(rows):
        e = {'ticket': x['ticket'], 'winner_km': x['best10'] / 10, 'winner_route': x['winner'],
             'winner_pair': x['winner_pair'], 'winner_status': x['winner_status'],
             'tried': x['tried'], 'status': 'feasible' if x['longest_feasible'] else 'none feasible among candidates'}
        if x['longest_feasible']:
            rid = x['longest_feasible']
            r0 = next(iter(R[rid].values()))
            e.update({'route_id': rid, 'km': r0['total10'] / 10, 'pair': f"{r0['a']}–{r0['b']}", 'a': r0['a'],
                      'b': r0['b'], 'pair_fare_ticket': r0['fare_ticket'],
                      'is_winner': rid == x['winner'] or r0['total10'] == x['best10']})
            log(f"export: ladder {x['ticket']} {rid}")
            bp = best_plan(os.path.join(ROOT, r0['route_file']), rid, x['tried'][-1]['dirs'], f"lad{x['ticket']}_{rid}")
            e['plan_summary'] = {k: bp['plan'][k] for k in ('id', 'direction', 'from', 'to', 'dep', 'arr', 'dep_abs',
                                                            'arr_abs', 'duration_min', 'n_transfers', 'overnight')}
            e['n_feasible_departures'] = bp['n_feasible_departures']
            e['plan'] = bp['plan']
        lad.append(e)
    out['ladder'] = lad

    # sweep stats
    g = defaultdict(lambda: defaultdict(int))
    for rid, d in R.items():
        g[next(iter(d.values()))['group']][route_status(d)] += 1
    out['sweep_stats'] = {
        'file': 'data/parquet/feasibility.parquet', 'n_rows': len(rows), 'n_routes': len(R),
        'by_group': {k: dict(v) for k, v in g.items()},
        'feasible_route_directions': sum(1 for r in rows if r.get('feasible')),
        'pair_best_routes': {k: v for k, v in g['pp'].items()}}

    # validation
    log(f'export: validating {len(VAL)} plans ...')
    res = validate()
    out['validation'] = res
    with open(EXPORT, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    log(f"export -> {os.path.relpath(EXPORT, ROOT)}; validation pass {res['pass']} fail {res['fail']} "
        f"({time.time() - t0:.0f} s)")


def _validate_group(item):
    route, files = item
    r = subprocess.run([PY, '-I', VALIDATOR, *files, '--route', route, '--ref'], capture_output=True, text=True)
    return route, files, r.returncode, r.stdout + r.stderr


def validate():
    from concurrent.futures import ThreadPoolExecutor
    grp = defaultdict(list)
    for route, p in VAL:
        grp[route].append(p)
    ok, bad, fails = 0, 0, []
    with ThreadPoolExecutor(ARGS.jobs) as ex:
        for route, files, rc, txt in ex.map(_validate_group, grp.items()):
            for line in txt.splitlines():
                if line.startswith('OK  '):
                    ok += 1
                elif line.startswith('FAIL'):
                    bad += 1
                    fails.append(line)
            n_lines = sum(1 for l_ in txt.splitlines() if l_.startswith(('OK  ', 'FAIL')))
            if n_lines != len(files):
                bad += len(files) - n_lines
                fails.append(f'{route}: validator printed {n_lines} result lines for {len(files)} files (rc {rc}): '
                             + txt[-500:])
    return {'validator': 'tests/validate_itinerary.py --ref', 'n_plans': len(VAL), 'pass': ok, 'fail': bad,
            'failures': fails, 'files_dir': os.path.relpath(VALDIR, ROOT)}


def main():
    global ARGS
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('step', choices=['routes', 'sweep', 'ladder', 'report', 'export', 'all'])
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--limit', type=int, default=0)
    ARGS = ap.parse_args()
    steps = ['routes', 'sweep', 'ladder', 'report', 'export'] if ARGS.step == 'all' else [ARGS.step]
    for s in steps:
        t = time.time()
        globals()[f'step_{s}']()
        log(f'[{s}] {time.time() - t:.0f} s')


if __name__ == '__main__':
    main()
