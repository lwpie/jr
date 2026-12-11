#!/usr/bin/env python3
"""Verifier: per-first-departure results of the headline plans and of the champion comparison, by the explicit-walk
reference search (ref_turnback, mode 'walk'; own matcher).  Nothing of src/sweep_turnback.py is imported.

  A  S4 optimum candidates (out/turnback.json ridden[cfg].best) and the community route: for EVERY boarding departure
     d at R[0] in 12/31 04:00..16:00, the earliest arrival when the first train leaves exactly at d, riding exactly the
     required excursions.  Compared with the exported departure lists (every listed (dep, arr) must be reproduced;
     the number of feasible first departures in the strict sense is reported).
  B  S3 (e): champion mf001, per boarding departure: off (plain route) vs a-ends-no with turn-backs optional
     (all explicit walks).  Compared with out/turnback.json champion_comparison.per_departure.

Usage (project root, -I):  sweep_tb_deps.py [--jobs 8]
"""
import argparse, itertools, json, os, sys, time
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, 'src'))
import check_turnback as C   # noqa: E402
import ref_turnback as RT    # noqa: E402

WORK = os.path.join(HERE, 'work', 'tbs')
T_FROM, T_UNTIL, MIDNIGHT = 240, 960, 2880
CFGS = {'a-forbid-no': ('a', 'forbid', 'no'), 'a-ends-no': ('a', 'ends', 'no'), 'a-allow-no': ('a', 'allow', 'no'),
        'a-ends-tb': ('a', 'ends', 'tb'), 'a-allow-tb': ('a', 'allow', 'tb')}
_D = {}
_XS = [None]      # overnight-wait extra stations: main() sets the checked results' list (RT.checked_extra);
                  # None when imported as a library = the stations the policy file enables (RT.load_real)
OKS, BAD = [], []


def check(name, cond, detail=''):
    (OKS if cond else BAD).append(name)
    print(('  ok   ' if cond else '  FAIL ') + name + (f'  [{detail}]' if detail else ''), flush=True)


def data():
    if not _D:
        net, day_sets, tr, A, ws, we, rules, rules_path = RT.load_real(night_extra=_XS[0])
        _D.update(net=net, geo=C.Geo(net), tt=C.TT(day_sets), P=(tr, A, ws, we), rules=rules)
    return _D


def walk_task(t):
    """(key, R, mode, ov, lx, choice [(junction, z1, apex, variant)]) -> {d: arr} for every boarding departure in the window"""
    key, R, mode, ov, lx, choice = t
    D = data()
    excs, _, _ = C.match_excursions(R, D['geo'], D['rules'], mode, ov) if mode != 'off' else ([], [], [])
    ch = []
    for J, z1, apex, v in choice:
        e = next(x for x in excs if x['junction'] == J and x['section'][1] == z1)
        ch.append((e, e['section'].index(apex), v))
    w = RT.Walk(R, D['geo'], ch)
    wt = RT.WalkTT(w, D['tt'], D['geo'], lx, 'walk')
    out = {}
    for d in wt.first_deps:
        if T_FROM <= d <= T_UNTIL:
            out[d] = RT.ref_search(wt, D['P'], d0=d)[0]
    return key, w.name, out


def all_choices(R, mode, ov, require=None):
    """walk choices: require = [(junction, z1, apex)] -> exactly these (pass variants A/B); None -> every optional walk"""
    D = data()
    if mode == 'off':
        return [[]]
    excs, _, _ = C.match_excursions(R, D['geo'], D['rules'], mode, ov)
    if require is not None:
        per = []
        for J, z1, apex in require:
            e = next(x for x in excs if x['junction'] == J and x['section'][1] == z1)
            per.append([(J, z1, apex, v) for v in (('A', 'B') if e['kind'] == 'pass' else (None,))])
        return [list(c) for c in itertools.product(*per)]
    byj = defaultdict(list)
    for e in excs:
        byj[e['j']].append(e)
    per = []
    for j in sorted(byj):
        o = [None]
        for e in byj[j]:
            for m in range(1, len(e['section'])):
                for v in (('A', 'B') if e['kind'] == 'pass' else (None,)):
                    o.append((e['junction'], e['section'][1], e['section'][m], v))
        per.append(o)
    return [[c for c in combo if c is not None] for combo in itertools.product(*per)]


def per_departure(pool, R, mode, ov, lx, require=None):
    ch = all_choices(R, mode, ov, require)
    got = pool.map(walk_task, [(i, R, mode, ov, lx, c) for i, c in enumerate(ch)], chunksize=1)
    best = {}
    for _, name, res in got:
        for d, a in res.items():
            if d not in best:
                best[d] = None
            if a is not None and (best[d] is None or a < best[d]):
                best[d] = a
    return dict(sorted(best.items())), len(ch)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--night-extra-stations', help=RT.NP.HELP + " (default: out/turnback.json meta.night_wait_extra, "
                                                   "which must match the stations data/night_wait_extra.json enables)")
    args = ap.parse_args()
    _XS[0] = RT.checked_extra(RT.NP.parse_override(args.night_extra_stations))
    print(f'overnight-wait extra stations applied: {_XS[0]}', flush=True)
    import multiprocessing as mp
    D = data()
    J = json.load(open(os.path.join(ROOT, 'out/turnback.json'), encoding='utf-8'))
    inst = {i['iid']: i for r in D['rules']['rules'] for i in r['instances']}
    res = {}
    with mp.get_context('fork').Pool(args.jobs) as pool:
        # ------------------------------------------------------------ A
        print('== A. optimum candidates and community route: every boarding departure, first train fixed')
        blocks = [(f'ridden {c}', J['ridden'][c]['best']) for c in ('a-ends-no', 'a-ends-tb')] + [('community', J['community'])]
        for label, b in blocks:
            cfg = b['cfg']
            mode, ov, lx = CFGS[cfg]
            req = []
            for r in b['turnbacks_required']:
                iid, _, apex = r.partition('@')
                req.append((inst[iid]['junction'], inst[iid]['section'][1], apex))
            for k, dv in b['departures'].items():
                R = b['stations'] if k == 'fwd' else b['stations'][::-1]
                t0 = time.time()
                best, nw = per_departure(pool, R, mode, ov, lx, req)
                feas = {d: a for d, a in best.items() if a is not None}
                theirs = {x['dep_abs']: x['arr_abs'] for x in dv['departures']}
                wrong = {d: (a, feas.get(d)) for d, a in theirs.items() if feas.get(d) != a}
                arrs = sorted(set(feas.values()))
                e = {'cfg': cfg, 'direction': k, 'n_walks': nw, 'n_boarding_departures': len(best),
                     'n_feasible_first_departures_reference': len(feas),
                     'first': RT.S.fmt(min(feas)) if feas else None, 'last': RT.S.fmt(max(feas)) if feas else None,
                     'arrivals': [RT.S.fmt(a) for a in arrs], 'n_by_midnight': sum(1 for a in feas.values() if a <= MIDNIGHT),
                     'n_after_midnight': sum(1 for a in feas.values() if a > MIDNIGHT),
                     'exported_n': dv['n_feasible_departures'], 'exported_tried': dv['n_departures_tried'],
                     'only_reference': [RT.S.fmt(d) for d in feas if d not in theirs],
                     'by_arrival': {RT.S.fmt(a): sum(1 for x in feas.values() if x == a) for a in arrs}}
                res[f'{label} {k}'] = e
                check(f'{label} {k}: every exported (first departure, arrival) pair is reproduced by the reference ({len(theirs)})',
                      not wrong, str({RT.S.fmt(d): v for d, v in list(wrong.items())[:3]}))
                check(f'{label} {k}: boarding departures tried {dv["n_departures_tried"]} == reference {len(best)}',
                      dv['n_departures_tried'] == len(best))
                check(f'{label} {k}: exported list = ALL feasible first departures (reference: {len(feas)} feasible, exported {len(theirs)})',
                      set(feas) == set(theirs), f"only in reference: {e['only_reference'][:6]}")
                print(f"       {label} {k}: reference {len(feas)} feasible of {len(best)} boarding departures, {e['first']}..{e['last']}, "
                      f"arrivals {e['by_arrival']}, {nw} walks, {time.time() - t0:.0f} s")
        # ------------------------------------------------------------ B
        print('== B. champion mf001: off vs a-ends-no (turn-backs optional), per boarding departure')
        champ = json.load(open(os.path.join(ROOT, 'out/routes/mf001.json'), encoding='utf-8'))['stations']
        cc = J['champion_comparison']
        for k in ('fwd', 'rev'):
            R = champ if k == 'fwd' else champ[::-1]
            off, _ = per_departure(pool, R, 'off', 'forbid', 'no')
            tbb, nw = per_departure(pool, R, 'a', 'ends', 'no')
            deps = sorted(set(off) | set(tbb))
            theirs = {x['dep_abs']: (x['arr_off_abs'], x['arr_tb_abs']) for x in cc[k]['per_departure']}
            mine = {d: (off.get(d), tbb.get(d)) for d in deps}
            check(f'champion {k}: per-departure arrivals off / with turn-backs == exported, {len(deps)} boarding departures ({nw} walks)',
                  mine == theirs, str([(RT.S.fmt(d), mine.get(d), theirs.get(d)) for d in sorted(set(mine) | set(theirs)) if mine.get(d) != theirs.get(d)][:3]))
            n_off = sum(1 for v in off.values() if v is not None)
            n_tb = sum(1 for v in tbb.values() if v is not None)
            earlier = [d for d in deps if tbb.get(d) is not None and (off.get(d) is None or tbb[d] < off[d])]
            later = [d for d in deps if off.get(d) is not None and (tbb.get(d) is None or tbb[d] > off[d])]
            check(f'champion {k}: feasible off {n_off} / with turn-backs {n_tb}; earlier with turn-backs {len(earlier)}, later {len(later)} '
                  f'== exported {cc[k]["n_feasible_off"]} / {cc[k]["n_feasible_tb"]} / {cc[k]["n_earlier"]}',
                  (n_off, n_tb, len(earlier)) == (cc[k]['n_feasible_off'], cc[k]['n_feasible_tb'], cc[k]['n_earlier']) and not later)
            fo = {d: a for d, a in off.items() if a is not None}
            res[f'champion {k}'] = {'boarding_departures': len(deps), 'feasible_off': n_off, 'feasible_tb': n_tb,
                                    'earlier': len(earlier), 'first': RT.S.fmt(min(fo)), 'last': RT.S.fmt(max(fo)),
                                    'arrivals_off': sorted({RT.S.fmt(a) for a in fo.values()}),
                                    'arrivals_tb': sorted({RT.S.fmt(a) for a in tbb.values() if a is not None})}
            print('      ', res[f'champion {k}'])
    json.dump({'result': res, 'n_ok': len(OKS), 'failed': BAD}, open(os.path.join(WORK, 'deps.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    print(f'\n{len(OKS)} checks ok, {len(BAD)} failed -> tests/verify/work/tbs/deps.json')
    return 1 if BAD else 0


if __name__ == '__main__':
    sys.exit(main())
