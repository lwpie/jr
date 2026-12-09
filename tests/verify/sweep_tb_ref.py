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
import argparse, json, os, random, sys, time
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, 'src'))
import check_turnback as C   # noqa: E402
import ref_turnback as RT    # noqa: E402

PQ = os.path.join(ROOT, 'data/parquet')
WORK = os.path.join(HERE, 'work', 'tbs')
T_FROM, T_UNTIL = 240, 960
CFGS = {'a-forbid-no': ('a', 'forbid', 'no'), 'a-ends-no': ('a', 'ends', 'no'), 'a-allow-no': ('a', 'allow', 'no'),
        'grey-ends-no': ('grey', 'ends', 'no'), 'a-ends-tb': ('a', 'ends', 'tb'), 'a-allow-tb': ('a', 'allow', 'tb'),
        'grey-allow-tb': ('grey', 'allow', 'tb')}
_D = {}
_ST = {}


def data():
    if not _D:
        net, day_sets, tr, A, ws, we, rules, rules_path = RT.load_real()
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


def ref_eval(task):
    """task = (key, R, mode, overlap, lx, queries, require, disable); queries = sorted list of (d0, latest)
    -> {key, n_walks, res: {'d0,latest': [arrival, walk name]}}"""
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


def cmd_rows(args):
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
    ap.add_argument('cmd', choices=['matches', 'rows', 'essential'])
    ap.add_argument('--select', default='headline')
    ap.add_argument('--n', type=int, default=0)
    ap.add_argument('--seed', type=int, default=20261208)
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--out')
    args = ap.parse_args()
    os.makedirs(WORK, exist_ok=True)
    return {'matches': cmd_matches, 'rows': cmd_rows, 'essential': cmd_essential}[args.cmd](args)


if __name__ == '__main__':
    sys.exit(main())
