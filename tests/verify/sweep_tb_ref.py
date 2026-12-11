#!/usr/bin/env python3
"""Verifier: rows of data/parquet/feasibility_tb.parquet against the explicit-walk REFERENCE search
(tests/verify/ref_turnback.py, WalkTT mode 'walk') with the verifier's own S1 matcher
(tests/verify/check_turnback.match_excursions).  Nothing of src/sweep_turnback.py is imported; from src/schedule.py
only the data loaders (through ref_turnback.load_real).

Per row (route, direction, cfg = mode-overlap-ltdexp), turn-backs OPTIONAL (every explicit walk: per junction no
excursion or one excursion to any apex, 'pass' excursions in both variants):
  ref_feasible      = some walk completes with a first departure 12/31 04:00..16:00
  ref_earliest_arr  = min over walks of the earliest arrival for a first departure in 04:00..16:00
  ref_rep_arr       = min over walks of the earliest arrival when the first train leaves exactly at rep_dep
  ref_latest_ok     = a first departure in [latest_dep, 16:00] is feasible, and none in (latest_dep, 16:00]
  own matcher       = the matched excursions (junction index, section, kind, iid, aliases, level) equal
                      data/parquet/tb_matches.parquet
The evaluation depends only on (riding order, excursions (j, section, kind), ltdexp), so rows with the same
signature share one reference evaluation.

Usage (project root, -I):
  sweep_tb_ref.py matches                       own matcher vs tb_matches.parquet, all covered rows x 6 (mode, overlap)
  sweep_tb_ref.py rows --select NAME [--n N] [--seed S] [--jobs 8] [--out FILE]
     NAME: flips | headline | skipped | random | infeasible | copied | cfg:<cfg> | all
  sweep_tb_ref.py essential [--select all|cfg,cfg]   essential_turnbacks of every row feasible only with turn-backs
"""
import argparse, bisect, json, os, random, sys, time
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, 'src'))
import check_turnback as C   # noqa: E402
import ref_turnback as RT    # noqa: E402

PQ = os.path.join(ROOT, 'data/parquet')
# 2026-12-10 e: env TBS_WORKDIR = a name under tests/verify/work (as in sweep_tb_bnb / sweep_tb_kanda) or a path
_WD = os.environ.get('TBS_WORKDIR', 'tbs')
WORK = os.path.join(HERE, 'work', _WD) if '/' not in _WD else os.path.join(ROOT, _WD)
MIDNIGHT = 2880
T_FROM, T_UNTIL = 240, 960
CFGS = {'a-forbid-no': ('a', 'forbid', 'no'), 'a-ends-no': ('a', 'ends', 'no'), 'a-allow-no': ('a', 'allow', 'no'),
        'grey-ends-no': ('grey', 'ends', 'no'), 'a-ends-tb': ('a', 'ends', 'tb'), 'a-allow-tb': ('a', 'allow', 'tb'),
        'grey-allow-tb': ('grey', 'allow', 'tb')}
_D = {}
_XS = [None]      # overnight-wait extra stations: main() sets the checked results' list (RT.checked_extra);
                  # None when imported as a library = the stations the policy file enables (RT.load_real)
_ST = {}


def data():
    if not _D:
        net, day_sets, tr, A, ws, we, rules, rules_path = RT.load_real(night_extra=_XS[0])
        _D.update(net=net, geo=C.Geo(net), tt=C.TT(day_sets), P=(tr, A, ws, we), rules=rules)
    return _D


def stations(route_file, direction):
    if route_file not in _ST:
        _ST[route_file] = json.load(open(os.path.join(ROOT, route_file), encoding='utf-8'))['stations']
    st = _ST[route_file]
    return st[::-1] if direction == 'rev' else list(st)


def own_match(R, mode, overlap, disable=()):
    D = data()
    return C.match_excursions(R, D['geo'], D['rules'], mode, overlap, disable)


def signature(R, excs, lx):
    return (tuple(R), tuple(sorted((e['j'], tuple(e['section']), e['kind']) for e in excs)), lx)


def ref_profile(wt, P, t_from=T_FROM, t_until=T_UNTIL):
    """(2026-12-10) every feasible first departure of ONE walk in one time-ordered scan.
    Same usable connections and the same ride / board / overnight rules as ref_turnback.ref_search, but each
    connection carries the SET (bitmask) of first departures at walk index 0 (in [t_from, t_until]) from which it is
    reachable; staying on board and changing train are both unioned (no dominance, no early break).
    -> {first departure: earliest arrival at the last walk index} (exactly the engine's `pairs` for this walk),
       or None when the walk has a connection with arr <= dep (then the caller falls back to per-departure searches)."""
    if not wt.single_pass:
        return None
    tr, A, ws, we = P
    walk = wt.walk
    W = walk.W
    last = len(W) - 1
    fds = [d for d in wt.first_deps if t_from <= d <= t_until]
    bit = {d: 1 << i for i, d in enumerate(fds)}
    aboard = {}               # (set, record, stop index, walk index) -> mask
    arrs = {}                 # walk index -> railway -> [times, masks, prefix OR all, prefix OR of t >= we]
    best = {}
    for dep, arr, a, b, si, rid, k in wt.conns:
        m = 0
        if a == 0:
            m = bit.get(dep, 0)
        else:
            key = (si, rid, k, a)
            if a not in walk.apex:
                m = aboard.get(key, 0)
            L = arrs.get(a)
            if L:
                st = W[a]
                rc = wt.rail[(si, rid)]
                free = st in A or dep <= ws
                for rl, (ts, ms, pa, pw) in L.items():
                    i = bisect.bisect_right(ts, dep - tr.get(st, rl, rc)) - 1
                    if i >= 0:
                        m |= pa[i] if free else pw[i]
        if not m:
            continue
        nk = (si, rid, k + 1, b)
        aboard[nk] = aboard.get(nk, 0) | m
        if k + 1 == wt.last_k[(si, rid)]:
            for nb in wt.links[si].get(rid, ()):
                aboard[(si, nb, 0, b)] = aboard.get((si, nb, 0, b), 0) | m
        L = arrs.setdefault(b, {}).setdefault(wt.rail[(si, rid)], [[], [], [], []])
        ts, ms, pa, pw = L
        p = bisect.bisect_right(ts, arr)
        ts.insert(p, arr)
        ms.insert(p, m)
        del pa[p:], pw[p:]
        for q in range(p, len(ts)):
            pa.append((pa[q - 1] if q else 0) | ms[q])
            pw.append((pw[q - 1] if q else 0) | (ms[q] if ts[q] >= we else 0))
        if b == last:
            for d in fds:
                if m & bit[d] and (d not in best or arr < best[d]):
                    best[d] = arr
    return best


def ref_eval_sets(task):
    """2026-12-10 e: task = (key, R, mode, overlap, lx, require, disable)
    -> {key, n_walks, pairs: [[first dep, earliest arrival]] (min over walks), walk of each, n_first_deps}"""
    key, R, mode, overlap, lx, require, disable = task
    D = data()
    t0 = time.time()
    if disable == 'ALL':                     # the plain route, no turn-back at all (= the off sweep)
        excs = []
    else:
        excs, unsup, dropped = C.match_excursions(R, D['geo'], D['rules'], mode, overlap, disable)
    req = [(x.partition('@')[0], x.partition('@')[2] or None) for x in (require or ())]
    walks = RT.enumerate_walks(R, D['geo'], excs, req)
    seen, uniq = set(), []
    for w in walks:
        if w.sig not in seen:
            seen.add(w.sig)
            uniq.append(w)
    first, pairs, n_fallback = set(), {}, 0
    for w in uniq:
        wt = RT.WalkTT(w, D['tt'], D['geo'], lx, 'walk')
        fd = [d for d in wt.first_deps if T_FROM <= d <= T_UNTIL]
        first |= set(fd)
        got = ref_profile(wt, D['P'])
        if got is None:                      # not single-pass: the exact per-departure search
            n_fallback += 1
            got = {}
            for d in fd:
                a, _ = RT.ref_search(wt, D['P'], d0=d, latest=d)
                if a is not None:
                    got[d] = a
        for d, a in got.items():
            if d not in pairs or a < pairs[d][0]:
                pairs[d] = (a, w.name)
    return {'key': key, 'n_walks': len(uniq), 'n_first_deps': len(first), 'n_fallback': n_fallback,
            'pairs': sorted([d, a, n] for d, (a, n) in pairs.items()), 'sec': round(time.time() - t0, 2),
            'excs': [[e['iid'], e['j'], e['section'], e['kind']] for e in excs]}


def ref_eval(task):
    """task = (key, R, mode, overlap, lx, queries, require, disable); queries = sorted list of (d0, latest)
    -> {key, n_walks, res: {'d0,latest': [arrival, walk name]}}"""
    if len(task) == 7:
        return ref_eval_sets(task)
    key, R, mode, overlap, lx, queries, require, disable = task
    D = data()
    t0 = time.time()
    excs, unsup, dropped = C.match_excursions(R, D['geo'], D['rules'], mode, overlap, disable)
    req = [(x.partition('@')[0], x.partition('@')[2] or None) for x in (require or ())]
    walks = RT.enumerate_walks(R, D['geo'], excs, req)
    seen, uniq = set(), []
    for w in walks:
        if w.sig not in seen:
            seen.add(w.sig)
            uniq.append(w)
    res = {f'{a},{b}': [None, None] for a, b in queries}
    first = set()
    for w in uniq:
        wt = RT.WalkTT(w, D['tt'], D['geo'], lx, 'walk')
        first |= {d for d in wt.first_deps if T_FROM <= d <= T_UNTIL}
        for a, b in queries:
            arr, legs = RT.ref_search(wt, D['P'], d0=a, latest=b)
            cur = res[f'{a},{b}']
            if arr is not None and (cur[0] is None or arr < cur[0]):
                cur[0], cur[1] = arr, w.name
    return {'key': key, 'n_walks': len(uniq), 'res': res, 'n_first_deps': len(first), 'sec': round(time.time() - t0, 2),
            'excs': [[e['iid'], e['j'], e['section'], e['kind']] for e in excs]}


def run_pool(tasks, jobs, label):
    import multiprocessing as mp
    data()
    out, t0 = {}, time.time()
    if not tasks:
        return out
    with mp.get_context('fork').Pool(jobs) as pool:
        for k, r in enumerate(pool.imap_unordered(ref_eval, tasks, chunksize=1), 1):
            out[r['key']] = r
            if k % 50 == 0 or k == len(tasks):
                print(f'  {label}: {k}/{len(tasks)} ({time.time() - t0:.0f} s)', file=sys.stderr, flush=True)
    return out


# ------------------------------------------------------------------------------------------- matches
def cmd_matches(args):
    import duckdb
    c = duckdb.connect()
    rows = c.execute(f"select distinct route_id, direction, route_file from '{PQ}/feasibility.parquet' where covered").fetchall()
    mt = defaultdict(list)
    cols = ['route_id', 'direction', 'mode', 'overlap', 'status', 'iid', 'iids', 'rule_id', 'kind', 'grade', 'junction',
            'junction_idx', 'section', 'section_km', 'overlap_level', 'overlap_stations']
    for r in c.execute(f"select {', '.join(cols)} from '{PQ}/tb_matches.parquet'").fetchall():
        d = dict(zip(cols, r))
        mt[(d['route_id'], d['direction'], d['mode'], d['overlap'])].append(d)
    bad, n, n_exc = [], 0, 0
    lv = defaultdict(int)
    for rid, k, rf in rows:
        R = stations(rf, k)
        for mode in ('a', 'grey'):
            for ov in C.OVERLAPS:
                excs, unsup, dropped = own_match(R, mode, ov)
                n += 1
                got = mt.get((rid, k, mode, ov), [])
                mine = sorted((e['j'], e['iid'], tuple(e['section']), e['kind'], e['grade'], e['junction'], e['rule_id'],
                               tuple(sorted(e['iids'])), e['levels'][-1], tuple(e['overlap_stations']), e['dz'][-1])
                              for e in excs)
                theirs = sorted((d['junction_idx'], d['iid'], tuple(d['section']), d['kind'], d['grade'], d['junction'],
                                 d['rule_id'], tuple(sorted(d['iids'])), d['overlap_level'], tuple(d['overlap_stations']),
                                 int(round(d['section_km'] * 10))) for d in got if d['status'] == 'matched')
                n_exc += len(mine)
                for e in excs:
                    lv[(mode, ov, e['levels'][-1])] += 1
                if mine != theirs:
                    bad.append((rid, k, mode, ov, 'matched', mine[:2], theirs[:2]))
                if sorted(unsup) != sorted(d['iid'] for d in got if d['status'] == 'unsupported'):
                    bad.append((rid, k, mode, ov, 'unsupported'))
                if sorted(dropped) != sorted(d['iid'] for d in got if d['status'] == 'dropped'):
                    bad.append((rid, k, mode, ov, 'dropped'))
    extra = set(mt) - {(rid, k, m, o) for rid, k, _ in rows for m in ('a', 'grey') for o in C.OVERLAPS}
    print(f'matches: {len(rows)} covered route-directions x 6 = {n} matcher calls, {n_exc} matched excursions (own matcher); '
          f'{len(bad)} differences; {len(extra)} table keys outside the covered set')
    print('  kept-section overlap level counts (mode, overlap, level):', dict(sorted(lv.items())))
    for b in bad[:10]:
        print('  DIFF', b)
    json.dump({'n_calls': n, 'n_matched': n_exc, 'n_diff': len(bad), 'diff': bad[:50], 'extra_keys': len(extra),
               'levels': {f'{m}-{o}-O{l}': v for (m, o, l), v in sorted(lv.items())}},
              open(os.path.join(WORK, 'matches.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return 1 if bad or extra else 0


# ------------------------------------------------------------------------------------------- rows
def load_tb():
    import duckdb
    c = duckdb.connect()
    cols = ['route_id', '"group"', 'direction', 'cfg', 'route_file', 'covered', 'feasible', 'copied', 'skipped_monotone',
            'eval_key', 'off_feasible', 'earliest_dep', 'latest_dep', 'earliest_arr', 'rep_dep', 'rep_arr', 'n_matched',
            'rep_turnbacks', 'essential_turnbacks', 'total10', 'fare_ticket', 'n_departures_tried']
    rows = [dict(zip([x.strip('"') for x in cols], r)) for r in
            c.execute(f"select {', '.join(cols)} from '{PQ}/feasibility_tb.parquet' order by route_id, direction, cfg").fetchall()]
    off = {(r[0], r[1]): dict(zip(['feasible', 'earliest_arr', 'latest_dep', 'rep_dep', 'rep_arr', 'earliest_dep'], r[2:]))
           for r in c.execute(f"select route_id, direction, feasible, earliest_arr, latest_dep, rep_dep, rep_arr, earliest_dep from '{PQ}/feasibility.parquet'").fetchall()}
    return rows, off


def select_rows(rows, off, name, n, seed):
    rnd = random.Random(seed)
    cov = [r for r in rows if r['covered']]
    if name == 'all':
        return cov
    if name.startswith('cfg:'):
        return [r for r in cov if r['cfg'] == name[4:]]
    if name == 'flips':                      # every row that is feasible with turn-backs and infeasible off
        return [r for r in cov if r['feasible'] and r['off_feasible'] is False]
    if name == 'skipped':
        pool = [r for r in cov if r['skipped_monotone']]
        return pool if n <= 0 else rnd.sample(pool, min(n, len(pool)))
    if name == 'copied':
        pool = [r for r in cov if r['copied']]
        return pool if n <= 0 else rnd.sample(pool, min(n, len(pool)))
    if name == 'infeasible':                 # computed rows that stay infeasible
        pool = [r for r in cov if r['feasible'] is False and not r['copied']]
        return pool if n <= 0 else rnd.sample(pool, min(n, len(pool)))
    if name == 'random':                     # computed feasible rows that were already feasible off
        pool = [r for r in cov if r['feasible'] and r['off_feasible'] and not r['copied'] and not r['skipped_monotone']]
        return pool if n <= 0 else rnd.sample(pool, min(n, len(pool)))
    if name == 'headline':
        import re
        ids = {'mf001', 'mf002', 'ld160_1', 'pp_208_230', 'pp_422_455', 'pp_353_422', 'pp_146_352', 'pp_63_691',
               'pp_63_608', 'pp_0_475', 'lc_414_538', 'lc_18_264', 'pp_208_470'}
        return [r for r in cov if r['route_id'] in ids or re.fullmatch(r'ld\d+_[12]', r['route_id'])
                or r['group'] == 'mf']
    raise SystemExit(f'unknown selection {name}')


def cmd_rows_sets(args):
    """(2026-12-10) the same selections as cmd_rows, but the reference computes per row the FULL set of
    feasible first departures with the earliest arrival of each (ref_eval_sets) and compares every statistic the
    sweep derives from the engine's `pairs`: feasible, n_feasible_departures (= number of feasible first
    departures), earliest_dep, latest_dep, earliest_arr, latest_arr, best_duration_min,
    n_feasible_departures_by_midnight (tb table), rep_dep (rule: earliest arrival, latest such departure) and
    rep_arr, n_departures_tried (run rows).  Skipped rows: feasible, not later than off, off's departures all
    still feasible."""
    import duckdb
    rows, off = load_tb()
    c = duckdb.connect()
    ext = ['n_feasible_departures', 'latest_arr', 'best_duration_min', 'n_feasible_departures_by_midnight']
    for r, x in zip(rows, c.execute(f"select {', '.join(ext)} from '{PQ}/feasibility_tb.parquet' "
                                    "order by route_id, direction, cfg").fetchall()):
        r.update(dict(zip(ext, x)))
    offx = {(a, b): dict(zip(['n_feasible_departures', 'latest_arr', 'best_duration_min', 'n_departures_tried'], x))
            for a, b, *x in c.execute(f"select route_id, direction, n_feasible_departures, latest_arr, best_duration_min, "
                                      f"n_departures_tried from '{PQ}/feasibility.parquet'").fetchall()}
    for k, v in offx.items():
        off[k].update(v)
    sel = []
    for name in args.select.split(','):
        got = select_rows(rows, off, name, args.n, args.seed)
        for r in got:
            r.setdefault('_strata', []).append(name)
        sel += [r for r in got if len(r['_strata']) == 1]
    print(f'rows[sets]: {len(sel)} selected ({args.select})', file=sys.stderr)
    tasks, row_key, off_key = {}, {}, {}
    for r in sel:
        mode, ov, lx = CFGS[r['cfg']]
        R = stations(r['route_file'], r['direction'])
        excs, unsup, dropped = own_match(R, mode, ov)
        lx_eff = lx if excs else 'no'
        sig = signature(R, excs, lx_eff)
        # (run 1 of 2026-12-10 had a key collision here: the signature of a row without excursions equals the
        # off signature, but the task re-matched excursions under the mode/overlap of whichever row created it)
        if sig not in tasks:
            tasks[sig] = (f'k{len(tasks)}', R, mode, ov, lx_eff, None, () if excs else 'ALL')
        row_key[(r['route_id'], r['direction'], r['cfg'])] = tasks[sig][0]
        if r['skipped_monotone']:                       # needs the off evaluation (no excursion) as well
            osig = signature(R, [], 'no')
            if osig not in tasks:
                tasks[osig] = (f'k{len(tasks)}', R, 'a', 'forbid', 'no', None, 'ALL')
            off_key[(r['route_id'], r['direction'], r['cfg'])] = tasks[osig][0]
    tl = list(tasks.values())
    print(f'rows[sets]: {len(tl)} distinct reference evaluations', file=sys.stderr)
    t0 = time.time()
    got = run_pool(tl, args.jobs, 'reference-sets')
    wall = time.time() - t0
    out, bad = [], []
    stats = defaultdict(int)
    for r in sel:
        g = got[row_key[(r['route_id'], r['direction'], r['cfg'])]]
        o = off[(r['route_id'], r['direction'])]
        pairs = [(d, a) for d, a, _ in g['pairs']]
        kind = 'copied' if r['copied'] else 'skipped' if r['skipped_monotone'] else 'run'
        ref = {'feasible': bool(pairs), 'n_feasible_departures': len(pairs)}
        if pairs:
            ref.update(earliest_dep=min(d for d, _ in pairs), latest_dep=max(d for d, _ in pairs),
                       earliest_arr=min(a for _, a in pairs), latest_arr=max(a for _, a in pairs),
                       best_duration_min=min(a - d for d, a in pairs),
                       n_feasible_departures_by_midnight=sum(1 for _, a in pairs if a <= MIDNIGHT))
            ref['rep_dep'], ref['rep_arr'] = min(pairs, key=lambda x: (x[1], -x[0]))
        e = {'route_id': r['route_id'], 'direction': r['direction'], 'cfg': r['cfg'], 'strata': r['_strata'],
             'kind': kind, 'table_feasible': r['feasible'], 'ref': ref, 'n_walks': g['n_walks'],
             'n_fallback': g['n_fallback'], 'pairs': g['pairs'], 'problems': []}
        stats[kind] += 1
        stats['feasible' if ref['feasible'] else 'infeasible'] += 1
        stats['ref_feasible_departures'] += len(pairs)
        if bool(r['feasible']) != ref['feasible']:
            e['problems'].append(f"feasible: table {r['feasible']} reference {ref['feasible']}")
        if kind != 'skipped':
            keys = ['n_feasible_departures', 'earliest_dep', 'latest_dep', 'earliest_arr', 'latest_arr',
                    'best_duration_min', 'rep_dep', 'rep_arr']
            if r['n_feasible_departures_by_midnight'] is not None or not ref['feasible']:
                keys.append('n_feasible_departures_by_midnight')
            for k in keys:
                tv, rv = r.get(k), ref.get(k)
                if k.startswith('n_feasible') and not ref['feasible']:
                    tv = tv or 0
                    rv = rv or 0
                if tv != rv:
                    e['problems'].append(f'{k}: table {tv} reference {rv}')
            if kind == 'run' and r['n_departures_tried'] is not None and r['n_departures_tried'] != g['n_first_deps']:
                e['problems'].append(f"boarding departures tried: table {r['n_departures_tried']} reference {g['n_first_deps']}")
            if kind == 'copied':                         # copied rows carry the off statistics
                for k in ('n_feasible_departures', 'earliest_dep', 'latest_dep', 'earliest_arr', 'latest_arr',
                          'best_duration_min', 'rep_dep', 'rep_arr'):
                    if o.get(k) != r.get(k):
                        e['problems'].append(f'copied row differs from off in {k}: {r.get(k)} vs {o.get(k)}')
        else:
            og = got[off_key[(r['route_id'], r['direction'], r['cfg'])]]
            opairs = {d: a for d, a, _ in og['pairs']}
            p = dict(pairs)
            e['ref_off_n'] = len(opairs)
            if len(opairs) != (o['n_feasible_departures'] or 0):
                e['problems'].append(f"skipped row: off n_feasible_departures {o['n_feasible_departures']} reference {len(opairs)}")
            lost = [d for d in opairs if d not in p or p[d] > opairs[d]]
            if lost:
                e['problems'].append(f'skipped row: {len(lost)} off departures infeasible or later with turn-backs')
            e['ref_more_departures_than_off'] = len(p) > len(opairs)
            e['ref_earlier_than_off'] = ref['feasible'] and o['earliest_arr'] is not None and ref['earliest_arr'] < o['earliest_arr']
        if o['feasible'] and ref['feasible'] and ref['earliest_arr'] > o['earliest_arr']:
            e['problems'].append('reference with turn-backs later than off (monotonicity)')
        if e['problems']:
            bad.append(e)
        out.append(e)
    by = defaultdict(lambda: [0, 0])
    for e in out:
        for s in e['strata']:
            by[(s, e['cfg'])][0] += 1
            by[(s, e['cfg'])][1] += bool(e['problems'])
    summ = {'method': 'sets', 'select': args.select, 'n_rows': len(out), 'n_distinct_evaluations': len(tl),
            'n_problem_rows': len(bad), 'n_walks_total': sum(g['n_walks'] for g in got.values()),
            'n_walks_fallback': sum(g['n_fallback'] for g in got.values()), 'wall_s': round(wall, 1),
            'cpu_s': round(sum(g['sec'] for g in got.values()), 1), 'stats': dict(stats),
            'by_stratum_cfg': {f'{s} {c}': v for (s, c), v in sorted(by.items())}}
    print(json.dumps(summ, ensure_ascii=False, indent=1))
    for e in bad[:20]:
        print('  PROBLEM', e['route_id'], e['direction'], e['cfg'], e['kind'], e['problems'])
    f = args.out or os.path.join(WORK, f"refsets_{args.select.replace(',', '+').replace(':', '_')}.json")
    json.dump({'summary': summ, 'problems': bad, 'rows': out}, open(f, 'w', encoding='utf-8'), ensure_ascii=False)
    print('->', os.path.relpath(f, ROOT))
    return 1 if bad else 0


def cmd_selftest_sets(args):
    """2026-12-10 e: ref_profile (one bitmask scan) against ref_turnback.ref_search with d0 = latest = d for EVERY
    first departure d, per walk, on a random sample of covered rows (all cfgs)."""
    rows, off = load_tb()
    rnd = random.Random(args.seed)
    pool = [r for r in rows if r['covered'] and not r['copied']]
    sel = rnd.sample(pool, min(args.n or 20, len(pool)))
    D = data()
    n_w = n_d = n_bad = n_fb = 0
    t0 = time.time()
    for r in sel:
        mode, ov, lx = CFGS[r['cfg']]
        R = stations(r['route_file'], r['direction'])
        excs, _, _ = own_match(R, mode, ov)
        seen = set()
        for w in RT.enumerate_walks(R, D['geo'], excs, []):
            if w.sig in seen:
                continue
            seen.add(w.sig)
            wt = RT.WalkTT(w, D['tt'], D['geo'], lx if excs else 'no', 'walk')
            got = ref_profile(wt, D['P'])
            if got is None:
                n_fb += 1
                continue
            n_w += 1
            for d in [d for d in wt.first_deps if T_FROM <= d <= T_UNTIL]:
                a, _ = RT.ref_search(wt, D['P'], d0=d, latest=d)
                n_d += 1
                if a != got.get(d):
                    n_bad += 1
                    print('  SELFTEST DIFF', r['route_id'], r['direction'], r['cfg'], w.name, d, a, got.get(d))
        print(f"  {r['route_id']} {r['direction']} {r['cfg']}: walks {len(seen)} ({time.time() - t0:.0f} s)",
              file=sys.stderr, flush=True)
    summ = {'rows': len(sel), 'walks': n_w, 'walks_not_single_pass': n_fb, 'departures': n_d, 'differences': n_bad,
            'wall_s': round(time.time() - t0, 1)}
    print(json.dumps(summ))
    json.dump(summ, open(os.path.join(WORK, 'selftest_sets.json'), 'w'), indent=1)
    return 1 if n_bad else 0


def cmd_rows(args):
    if getattr(args, 'method', 'queries') == 'sets':
        return cmd_rows_sets(args)
    rows, off = load_tb()
    sel = []
    for name in args.select.split(','):
        got = select_rows(rows, off, name, args.n, args.seed)
        for r in got:
            r.setdefault('_strata', []).append(name)
        sel += [r for r in got if len(r['_strata']) == 1]
    print(f'rows: {len(sel)} selected ({args.select})', file=sys.stderr)
    tasks, row_key = {}, {}
    for r in sel:
        mode, ov, lx = CFGS[r['cfg']]
        R = stations(r['route_file'], r['direction'])
        excs, unsup, dropped = own_match(R, mode, ov)
        if not excs:
            lx_eff = 'no'                     # without an excursion 'tb' admits no limited express at all
        else:
            lx_eff = lx
        sig = signature(R, excs, lx_eff)
        q = {(T_FROM, T_UNTIL)}
        o = off[(r['route_id'], r['direction'])]
        for src in (r, o):
            if src.get('rep_dep') is not None:
                q.add((src['rep_dep'], src['rep_dep']))
            if src.get('latest_dep') is not None:
                q.add((src['latest_dep'], T_UNTIL))
                q.add((src['latest_dep'] + 1, T_UNTIL))
        if sig not in tasks:
            tasks[sig] = [f'k{len(tasks)}', R, mode, ov, lx_eff, set(), None, ()]
        tasks[sig][5] |= q
        row_key[(r['route_id'], r['direction'], r['cfg'])] = tasks[sig][0]
    tl = [tuple(t[:5]) + (sorted(t[5]), t[6], t[7]) for t in tasks.values()]
    print(f'rows: {len(tl)} distinct reference evaluations', file=sys.stderr)
    t0 = time.time()
    got = run_pool(tl, args.jobs, 'reference')
    wall = time.time() - t0
    out, bad = [], []
    stats = defaultdict(int)
    for r in sel:
        g = got[row_key[(r['route_id'], r['direction'], r['cfg'])]]
        o = off[(r['route_id'], r['direction'])]
        ref_arr = g['res'][f'{T_FROM},{T_UNTIL}'][0]
        e = {'route_id': r['route_id'], 'direction': r['direction'], 'cfg': r['cfg'], 'strata': r['_strata'],
             'kind': 'copied' if r['copied'] else 'skipped' if r['skipped_monotone'] else 'run',
             'table_feasible': r['feasible'], 'table_earliest_arr': r['earliest_arr'], 'ref_feasible': ref_arr is not None,
             'ref_earliest_arr': ref_arr, 'ref_walk': g['res'][f'{T_FROM},{T_UNTIL}'][1], 'n_walks': g['n_walks'],
             'off_feasible': o['feasible'], 'off_earliest_arr': o['earliest_arr'], 'problems': []}
        stats[e['kind']] += 1
        stats['feasible' if e['ref_feasible'] else 'infeasible'] += 1
        if bool(r['feasible']) != e['ref_feasible']:
            e['problems'].append(f"feasible: table {r['feasible']} reference {e['ref_feasible']}")
        if e['kind'] != 'skipped':
            if r['earliest_arr'] != ref_arr:
                e['problems'].append(f"earliest arrival: table {r['earliest_arr']} reference {ref_arr}")
            if r['rep_dep'] is not None:
                a = g['res'][f"{r['rep_dep']},{r['rep_dep']}"][0]
                e['ref_rep_arr'] = a
                if a != r['rep_arr']:
                    e['problems'].append(f"representative departure {r['rep_dep']}: table arrival {r['rep_arr']} reference {a}")
            if r['latest_dep'] is not None:
                a1 = g['res'][f"{r['latest_dep']},{T_UNTIL}"][0]
                a2 = g['res'][f"{r['latest_dep'] + 1},{T_UNTIL}"][0]
                if a1 is None or a2 is not None:
                    e['problems'].append(f"latest feasible first departure {r['latest_dep']}: reference at it {a1}, after it {a2}")
            if r['n_departures_tried'] is not None and e['kind'] == 'run' and r['n_departures_tried'] != g['n_first_deps']:
                e['problems'].append(f"boarding departures tried: table {r['n_departures_tried']} reference {g['n_first_deps']}")
        else:
            # the monotonicity shortcut: the row was not run; the claim is feasible = true and "not worse than off"
            e['ref_not_later_than_off'] = ref_arr is not None and ref_arr <= o['earliest_arr']
            if not e['ref_not_later_than_off']:
                e['problems'].append(f"skipped row: reference arrival {ref_arr} later than off {o['earliest_arr']}")
            a1 = g['res'][f"{o['latest_dep']},{T_UNTIL}"][0]
            if a1 is None:
                e['problems'].append(f"skipped row: off latest departure {o['latest_dep']} infeasible in the reference")
            e['ref_earlier_than_off'] = ref_arr is not None and ref_arr < o['earliest_arr']
            a2 = g['res'][f"{o['latest_dep'] + 1},{T_UNTIL}"][0]
            e['ref_later_last_departure_than_off'] = a2 is not None
        if o['feasible'] and ref_arr is not None and ref_arr > o['earliest_arr']:
            e['problems'].append('reference with turn-backs later than off (monotonicity)')
        if e['problems']:
            bad.append(e)
        out.append(e)
    by = defaultdict(lambda: [0, 0])
    for e in out:
        for s in e['strata']:
            by[(s, e['cfg'])][0] += 1
            by[(s, e['cfg'])][1] += bool(e['problems'])
    summ = {'select': args.select, 'n_rows': len(out), 'n_distinct_evaluations': len(tl), 'n_problem_rows': len(bad),
            'n_walks_total': sum(g['n_walks'] for g in got.values()), 'wall_s': round(wall, 1),
            'cpu_s': round(sum(g['sec'] for g in got.values()), 1), 'stats': dict(stats),
            'by_stratum_cfg': {f'{s} {c}': v for (s, c), v in sorted(by.items())}}
    print(json.dumps(summ, ensure_ascii=False, indent=1))
    for e in bad[:20]:
        print('  PROBLEM', e['route_id'], e['direction'], e['cfg'], e['kind'], e['problems'])
    f = args.out or os.path.join(WORK, f"ref_{args.select.replace(',', '+').replace(':', '_')}.json")
    json.dump({'summary': summ, 'problems': bad, 'rows': out}, open(f, 'w', encoding='utf-8'), ensure_ascii=False)
    print('->', os.path.relpath(f, ROOT))
    return 1 if bad else 0


# ------------------------------------------------------------------------------------------- essential turn-backs
def cmd_essential(args):
    """every row that is feasible only with turn-backs (computed rows): for each excursion of its representative plan
    the reference search with that excursion (all alias instances) disabled.  essential <=> infeasible then."""
    import duckdb
    c = duckdb.connect()
    cols = ['route_id', 'direction', 'cfg', 'route_file', 'rep_turnbacks', 'essential_turnbacks', 'earliest_arr']
    rows = [dict(zip(cols, r)) for r in c.execute(
        f"select {', '.join(cols)} from '{PQ}/feasibility_tb.parquet' where feasible and off_feasible = false "
        "and eval_key is not null and not skipped_monotone order by route_id, direction, cfg").fetchall()]
    if args.select not in ('headline', 'all'):
        rows = [r for r in rows if r['cfg'] in args.select.split(',')]
    tasks, plan = {}, []
    for r in rows:
        mode, ov, lx = CFGS[r['cfg']]
        R = stations(r['route_file'], r['direction'])
        excs, _, _ = own_match(R, mode, ov)
        for t in r['rep_turnbacks']:
            iid = t.split('@')[0]
            e = next((x for x in excs if iid in x['iids']), None)
            if e is None:
                plan.append((r, t, None))
                continue
            rest = [x for x in excs if x is not e]
            sig = signature(R, rest, lx if rest else 'no')
            if sig not in tasks:
                tasks[sig] = (f'e{len(tasks)}', R, mode, ov, sig[2], [(T_FROM, T_UNTIL)], None, tuple(sorted(e['iids'])))
            plan.append((r, t, tasks[sig][0]))
    print(f'essential: {len(rows)} rows, {len(plan)} (row, excursion) pairs, {len(tasks)} distinct reference evaluations', file=sys.stderr)
    t0 = time.time()
    got = run_pool(list(tasks.values()), args.jobs, 'essential')
    bad, n_ess, n_inc, inc_same, inc_later = [], 0, 0, 0, 0
    per_row = defaultdict(list)
    later_ex = []
    for r, t, k in plan:
        if k is None:
            bad.append((r['route_id'], r['direction'], r['cfg'], t, 'excursion not in the own matcher'))
            continue
        a = got[k]['res'][f'{T_FROM},{T_UNTIL}'][0]
        ess_ref = a is None
        ess_tab = t in (r['essential_turnbacks'] or [])
        if ess_ref != ess_tab:
            bad.append((r['route_id'], r['direction'], r['cfg'], t, f'table essential={ess_tab} reference: arrival without it {a}'))
        if ess_ref:
            n_ess += 1
        else:
            n_inc += 1
            if a == r['earliest_arr']:
                inc_same += 1
            else:
                inc_later += 1
                if len(later_ex) < 12:
                    later_ex.append((r['route_id'], r['direction'], r['cfg'], t, r['earliest_arr'], a))
            if a < r['earliest_arr']:
                bad.append((r['route_id'], r['direction'], r['cfg'], t, 'arrival without the excursion is EARLIER'))
    summ = {'rows': len(rows), 'pairs': len(plan), 'distinct_evaluations': len(tasks), 'essential': n_ess,
            'incidental': n_inc, 'incidental_same_arrival_without_it': inc_same,
            'incidental_later_arrival_without_it': inc_later, 'n_problems': len(bad), 'wall_s': round(time.time() - t0, 1),
            'later_examples': later_ex}
    print(json.dumps(summ, ensure_ascii=False, indent=1))
    for b in bad[:20]:
        print('  PROBLEM', b)
    json.dump({'summary': summ, 'problems': bad}, open(os.path.join(WORK, 'essential.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['matches', 'rows', 'essential', 'selftest-sets'])
    ap.add_argument('--select', default='headline')
    ap.add_argument('--n', type=int, default=0)
    ap.add_argument('--seed', type=int, default=20261208)
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--out')
    ap.add_argument('--method', choices=['queries', 'sets'], default='sets',
                    help="rows: 'sets' (2026-12-10: full set of feasible first departures) or the 12-08 'queries'")
    ap.add_argument('--night-extra-stations', help=RT.NP.HELP + " (default: out/turnback.json meta.night_wait_extra, "
                                                   "which must match the stations data/night_wait_extra.json enables)")
    args = ap.parse_args()
    _XS[0] = RT.checked_extra(RT.NP.parse_override(args.night_extra_stations))
    print(f'overnight-wait extra stations applied: {_XS[0]}', flush=True)
    os.makedirs(WORK, exist_ok=True)
    return {'matches': cmd_matches, 'rows': cmd_rows, 'essential': cmd_essential,
            'selftest-sets': cmd_selftest_sets}[args.cmd](args)


if __name__ == '__main__':
    sys.exit(main())
