#!/usr/bin/env python3
"""Verifier: the S4 branch-and-bound proofs of src/sweep_turnback.py (scheduled longest ridden distance at the
minimum fare) re-derived without the optimiser and without the engine.

Per cfg (a-forbid-no, a-ends-no, a-allow-no, a-ends-tb, a-allow-tb):
  1  OWN complete candidate list above a threshold T:
       - tests/verify/brute_tb (exhaustive DFS over ALL simple paths of ALL minimum-fare pairs, own C++ scorer) is run
         with a SUPERSET rule table written here: every station of every section may be the apex (the scheduler's
         semantics) and every 'pass' instance counts as claimable (no static passing-train flag at all); it emits every
         path whose best claim set reaches T in the cfg;
       - per emitted path the verifier's S1 matcher (check_turnback.match_excursions: both riding directions, anchors,
         overlap cut, one excursion per (junction, first section station)) gives the excursions; a candidate = path +
         a set of excursions with one apex each, value = route km + 2 x sum(J..apex) >= T.
  2  the enumerator (src/variant_turnback.py enumerate) is re-run at the sweep's thresholds; its output must equal the
     file the sweep used; its triples, expanded by the lower apexes, must be a subset of the own list, and every own
     candidate that it does not list must contain a 'pass' excursion without a statically claimable apex.
  3  every own candidate with value >= T is evaluated by the explicit-walk REFERENCE search (ref_turnback, mode
     'walk'), both directions, exactly its claim set (only walks riding exactly these excursions to these apexes),
     first departure 12/31 04:00..16:00; result compared with the sweep's candidate evaluations
     (data/work/turnback_sweep/ridden_<cfg>.json).
  4  v* = the largest own candidate value with a reference-feasible direction; must equal the sweep's optimum; the
     podium (three largest feasible values, n feasible of n candidates) and the by-midnight optimum likewise.

Usage (project root, -I):  sweep_tb_bnb.py [--jobs 8] [--skip-enum] [--skip-brute]
"""
import argparse, itertools, json, os, subprocess, sys, time
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, 'src'))
import common as CM            # noqa: E402  verifier's graph helper (tokyo_segments.parquet)
import tb_lib as tb            # noqa: E402  verifier's rule reader (only load_rules / seqlen are used)
import check_turnback as C     # noqa: E402
import ref_turnback as RT      # noqa: E402

PQ = os.path.join(ROOT, 'data/parquet')
# 2026-12-10 (c_numbers): work dir selectable; tbs = evidence of the 12-08 run, tbs3 = run on the corrected data
WORK = os.path.join(HERE, 'work', os.environ.get('TBS_WORKDIR', 'tbs3'))
SW = os.path.join(ROOT, 'data/work/turnback_sweep')
PY = sys.executable
BT = os.path.join(HERE, 'brute_tb')
CFGS = {'a-forbid-no': ('a', 'forbid', 'no'), 'a-ends-no': ('a', 'ends', 'no'), 'a-allow-no': ('a', 'allow', 'no'),
        'a-ends-tb': ('a', 'ends', 'tb'), 'a-allow-tb': ('a', 'allow', 'tb')}
OPT = {'a-forbid-no': 'a-forbid-noltd', 'a-ends-no': 'a-ends-noltd', 'a-allow-no': 'a-allow-noltd',
       'a-ends-tb': 'a-ends-ltd', 'a-allow-tb': 'a-allow-ltd'}
T_FROM, T_UNTIL, MIDNIGHT = 240, 960, 2880
OKS, BAD = [], []


def check(name, cond, detail=''):
    (OKS if cond else BAD).append(name)
    print(('  ok   ' if cond else '  FAIL ') + name + (f'  [{detail}]' if detail else ''), flush=True)
    return cond


def km(x):
    return f'{x / 10:.1f}'


def write_superset_table(path, g, insts):
    """brute_tb rule table: EVERY section station is an apex option, EVERY pass option is claimable without a
    limited express (lo = 0)."""
    keyid, lines, n = {}, [], 0
    for I in insts:
        pre10 = 2 * tb.seqlen(g, I.pre) if I.pre else 0
        opts = []
        for k in range(1, len(I.section)):
            off = frozenset(I.section[1:k + 1]) | frozenset(I.pre[1:])
            opts.append((2 * tb.seqlen(g, I.section[:k + 1]) + pre10, 0, sorted(g.idx[s] for s in off)))
        keys = [keyid.setdefault(k, len(keyid)) for k in sorted(I.keys)]
        n += 1
        lines.append(f"{I.iid} {0 if I.grade == 'a' else 1} {int(I.a0)} {int(I.a1)} {len(I.core)} "
                     + ' '.join(str(g.idx[s]) for s in I.core) + f' {len(keys)} ' + ' '.join(map(str, keys)) + f' {len(opts)}')
        for bonus, lo, off in opts:
            lines.append(f'{bonus} {lo} {len(off)} ' + ' '.join(map(str, off)))
    with open(path, 'w') as f:
        f.write(f'{n}\n' + '\n'.join(lines) + '\n')


_D = {}
_XS = [None]      # overnight-wait extra stations: main() sets the checked results' list (RT.checked_extra);
                  # None when imported as a library = the stations the policy file enables (RT.load_real)


def data():
    if not _D:
        net, day_sets, tr, A, ws, we, rules, rules_path = RT.load_real(night_extra=_XS[0])
        _D.update(net=net, geo=C.Geo(net), tt=C.TT(day_sets), P=(tr, A, ws, we), rules=rules)
    return _D


def ref_candidate(task):
    """(key, R (riding order), mode, overlap, lx, [(junction, z1, apex)]) -> earliest arrival by the reference, riding
    exactly these excursions"""
    key, R, mode, ov, lx, claims = task
    D = data()
    t0 = time.time()
    excs, _, _ = C.match_excursions(R, D['geo'], D['rules'], mode, ov)
    chosen, err = [], None
    for J, z1, apex in claims:
        e = next((x for x in excs if x['junction'] == J and x['section'][1] == z1), None)
        if e is None or apex not in e['section'][1:]:
            err = f'own matcher: no excursion {J}->{z1}..{apex} on this route'
            break
        chosen.append((e, e['section'].index(apex)))
    if err is None and len({e['j'] for e, _ in chosen}) != len(chosen):
        err = 'two excursions at one junction (not ridable in the model)'
    out = {'key': key, 'arr': None, 'walk': None, 'error': err, 'n_walks': 0, 'pairs_latest': None}
    if err is None:
        variants = [[(e, m, v) for v in (('A', 'B') if e['kind'] == 'pass' else (None,))] for e, m in chosen]
        best = None
        for combo in itertools.product(*variants):
            w = RT.Walk(R, D['geo'], list(combo))
            wt = RT.WalkTT(w, D['tt'], D['geo'], lx, 'walk')
            out['n_walks'] += 1
            a, legs = RT.ref_search(wt, D['P'], d0=T_FROM, latest=T_UNTIL)
            if a is not None and (best is None or a < best[0]):
                best = (a, w.name, legs)
        if best:
            out['arr'], out['walk'] = best[0], best[1]
            out['first_dep'] = best[2][0]['dep_abs']
    out['sec'] = round(time.time() - t0, 2)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--skip-enum', action='store_true')
    ap.add_argument('--skip-brute', action='store_true')
    ap.add_argument('--night-extra-stations', help=RT.NP.HELP + " (default: out/turnback.json meta.night_wait_extra, "
                                                   "which must match the stations data/night_wait_extra.json enables)")
    args = ap.parse_args()
    _XS[0] = RT.checked_extra(RT.NP.parse_override(args.night_extra_stations))
    print(f'overnight-wait extra stations applied: {_XS[0]}', flush=True)
    os.makedirs(WORK, exist_ok=True)
    g = CM.Graph()
    names = g.names
    rules_raw, insts = tb.load_rules(os.path.join(ROOT, 'data/turnback_rules.json'), g)
    INST = {I.iid: I for I in insts}
    RID = {cfg: json.load(open(os.path.join(SW, f'ridden_{cfg}.json'), encoding='utf-8')) for cfg in CFGS}
    # thresholds: the sweep's final threshold per cfg
    TH = {cfg: int(round(RID[cfg]['proof']['final_threshold_km'] * 10)) for cfg in CFGS}
    print('thresholds (final T of the sweep):', {c: km(t) for c, t in TH.items()})

    # ---------------------------------------------------------------- 1 own exhaustive emission
    print('== 1. own exhaustive enumeration (brute_tb, superset rule table)')
    # 2026-12-10: pairs that are not sold (sold = false, NULL fares: 北千住-綾瀬) belong to no fare class
    pp = CM.sql(f"select a_idx, b_idx, fare_ticket, a, b from '{PQ}/pairs.parquet' where coalesce(sold, true) and fare_ticket is not null")
    minf = min(r[2] for r in pp)
    mpairs = sorted((r[0], r[1]) for r in pp if r[2] == minf)
    si = CM.sql(f"select idx, sid from '{PQ}/station_index.parquet' order by idx")
    check('own station order == station_index.parquet (pair indices are comparable)', [s for _, s in si] == names)
    check(f'minimum fare {minf} yen: {len(mpairs)} pairs', minf == 160 and len(mpairs) == 606, len(mpairs))
    og, rt_, qf, of, pf, ef = (os.path.join(WORK, x) for x in ('bnb_graph.txt', 'bnb_rules_superset.txt', 'bnb_q.txt',
                                                               'bnb_o.txt', 'bnb_p.txt', 'bnb_e.txt'))
    g.write_graph(og)
    write_superset_table(rt_, g, insts)
    emit = {tb.CFGS.index(OPT[cfg]): TH[cfg] for cfg in CFGS}
    thr = [str(emit.get(i, -1)) for i in range(len(tb.CFGS))]
    stamp = json.dumps([thr, open(rt_).read(), len(mpairs)])
    if not (args.skip_brute and os.path.exists(ef)):
        if not (os.path.exists(ef + '.stamp') and open(ef + '.stamp').read() == stamp):
            with open(qf, 'w') as f:
                f.write(''.join(f'{a} {b}\n' for a, b in mpairs))
            t0 = time.time()
            r = subprocess.run([BT, 'pairs', og, rt_, qf, of, pf, str(args.jobs), ef] + thr, capture_output=True, text=True)
            if r.returncode != 0:
                raise SystemExit('brute_tb failed: ' + r.stderr[-500:])
            open(ef + '.stamp', 'w').write(stamp)
            print(f'   brute_tb pairs: {time.time() - t0:.0f} s; {r.stderr.strip().splitlines()[-1] if r.stderr.strip() else ""}')
    n_paths = sum(int(line.split()[2]) for line in open(of))
    EP = []
    for line in open(ef):
        t = list(map(int, line.split()))
        EP.append((t[0], t[1], t[2], [names[s] for s in t[3:]]))
    print(f'   {n_paths:,} simple paths of {len(mpairs)} pairs enumerated; {len(EP)} paths emitted (best claim set >= T in some cfg)')
    D = data()
    geo = D['geo']
    # the longest simple path of the class (sanity: must be the 1035.4 km champion)
    longest = max(int(line.split()[3]) for line in open(of))
    check('longest simple path of the minimum-fare class = 1035.4 km', longest == 10354, km(longest))

    def own_candidates(cfg):
        mode, ov, lx = CFGS[cfg]
        T = TH[cfg]
        out = {}
        for u, v, L, st in EP:
            assert sum(geo.adj[a][b] for a, b in zip(st, st[1:])) == L
            excs, unsup, dropped = C.match_excursions(st, geo, D['rules'], mode, ov)
            opts = [[None] + [(e, m) for m in range(1, len(e['section']))] for e in excs]
            for combo in itertools.product(*opts):
                ch = [c for c in combo if c is not None]
                val = L + sum(2 * e['dz'][m] for e, m in ch)
                if val < T:
                    continue
                canon = min(tuple(st), tuple(st[::-1]))
                key = (canon, frozenset((e['junction'], e['section'][1], e['section'][m]) for e, m in ch))
                out[key] = {'stations': st, 'route10': L, 'ridden10': val, 'pair': (names[u], names[v]),
                            'claims': sorted((e['junction'], e['section'][1], e['section'][m]) for e, m in ch),
                            'labels': sorted(f"{e['iid']}@{e['section'][m]}" for e, m in ch),
                            'iids': {(e['junction'], e['section'][1]): e['iids'] for e, m in ch},
                            'kinds': {e['iid']: e['kind'] for e, m in ch},
                            'levels': [e['levels'][m] for e, m in ch],
                            'same_j': len({e['j'] for e, m in ch}) != len(ch)}
        return out

    OWN = {cfg: own_candidates(cfg) for cfg in CFGS}
    for cfg in CFGS:
        vals = sorted({c['ridden10'] for c in OWN[cfg].values()}, reverse=True)
        print(f'   own candidates {cfg} (>= {km(TH[cfg])}): {len(OWN[cfg])} on {len({k[0] for k in OWN[cfg]})} routes; '
              f'values {", ".join(km(v) for v in vals[:8])}{" ..." if len(vals) > 8 else ""}')

    # ---------------------------------------------------------------- 2 enumerator re-run
    print('== 2. enumerator re-run and candidate-list comparison')
    jof = {I.iid: (I.junction, I.section) for I in insts}
    ENUM = {}
    for cfg in CFGS:
        T = TH[cfg]
        mine = os.path.join(WORK, f'enum_{OPT[cfg]}_{km(T)}.json')
        theirs = os.path.join(SW, 'enum', f'enum_{OPT[cfg]}_{km(T)}.json')
        if not args.skip_enum and not os.path.exists(mine):
            t0 = time.time()
            r = subprocess.run([PY, '-I', 'src/variant_turnback.py', 'enumerate', '--cfg', OPT[cfg], '--min-ridden', km(T),
                                '--out', os.path.relpath(mine, ROOT), '--threads', str(args.jobs)], cwd=ROOT,
                               capture_output=True, text=True)
            if r.returncode != 0:
                raise SystemExit('enumerate failed: ' + r.stderr[-800:])
            print(f'   enumerate {OPT[cfg]} T={km(T)}: {time.time() - t0:.0f} s')
        if not os.path.exists(mine):
            continue
        a, b = json.load(open(mine, encoding='utf-8')), json.load(open(theirs, encoding='utf-8'))
        same = a['triples'] == b['triples'] and a['complete'] == b['complete'] and a['count'] == b['count']
        check(f'{cfg}: my enumerator run at T={km(T)} == the file the sweep used ({a["count"]} triples, complete={a["complete"]})',
              same and a['complete'])
        ENUM[cfg] = a
        # expand by lower apexes (own derivation: every station of the section between z1 and the listed apex)
        exp = {}
        for e in a['triples']:
            opts = []
            for t in e['turnbacks']:
                sec = t['section']
                opts.append([(t['junction'], sec[1], sec[m], 2 * sum(geo.adj[x][y] for x, y in zip(sec[:m], sec[1:m + 1])))
                             for m in range(1, len(sec))])
            canon = min(tuple(e['stations']), tuple(e['stations'][::-1]))
            for combo in itertools.product(*opts):
                val = e['route10'] + sum(c[3] for c in combo)
                if val >= T:
                    exp[(canon, frozenset(c[:3] for c in combo))] = val
        own = OWN[cfg]
        bad_val = [k for k, v in exp.items() if k in own and own[k]['ridden10'] != v]
        only_enum = [k for k in exp if k not in own]
        only_own = [k for k in own if k not in exp]
        check(f'{cfg}: every enumerator triple (lower apexes expanded: {len(exp)}) is an own candidate with the same value',
              not only_enum and not bad_val, f'{len(only_enum)} not in own, {len(bad_val)} value diffs')
        check(f'{cfg}: own candidate list == expanded enumerator list ({len(own)})', not only_own,
              f'{len(only_own)} own candidates not listed by the enumerator: '
              + '; '.join(f"{km(own[k]['ridden10'])} {own[k]['labels']}" for k in only_own[:4]))
        OWN[cfg + '/only_own'] = only_own

    # ---------------------------------------------------------------- sweep's candidate evaluations
    def sweep_key(x):
        st = json.load(open(os.path.join(ROOT, x['route_file']), encoding='utf-8'))['stations']
        cl = []
        for r in x['require']:
            iid, _, apex = r.partition('@')
            J, sec = jof[iid]
            cl.append((J, sec[1], apex))
        return (min(tuple(st), tuple(st[::-1])), frozenset(cl)), st

    # ---------------------------------------------------------------- 3 reference evaluation
    print('== 3. reference search of every own candidate >= T (both directions, exactly the claim set)')
    tasks, tkey = [], {}
    for cfg in CFGS:
        mode, ov, lx = CFGS[cfg]
        for key, c in OWN[cfg].items():
            if c['same_j']:
                continue
            for k in ('fwd', 'rev'):
                R = c['stations'] if k == 'fwd' else c['stations'][::-1]
                sig = (tuple(R), tuple(c['claims']), mode, ov, lx if c['claims'] else 'no')
                if sig not in tkey:
                    tkey[sig] = f't{len(tkey)}'
                    tasks.append((tkey[sig], R, mode, ov, sig[4], c['claims']))
                c.setdefault('tasks', {})[k] = tkey[sig]
    import multiprocessing as mp
    data()
    t0 = time.time()
    with mp.get_context('fork').Pool(args.jobs) as pool:
        got = {r['key']: r for r in pool.imap_unordered(ref_candidate, tasks, chunksize=1)}
    print(f'   {len(tasks)} distinct reference evaluations ({sum(r["n_walks"] for r in got.values())} walks) in {time.time() - t0:.0f} s')
    errs = [r for r in got.values() if r['error']]
    check('own matcher finds every claimed excursion on every candidate route', not errs, errs[:2])

    result = {}
    for cfg in CFGS:
        print(f'-- {cfg}')
        own = OWN[cfg]
        rd = RID[cfg]
        sw = {}
        for x in rd['evaluated']:
            k, st = sweep_key(x)
            sw[k] = (x, st)
        rows = []
        for key, c in own.items():
            r = {'ridden10': c['ridden10'], 'route10': c['route10'], 'labels': c['labels'], 'pair': c['pair'],
                 'levels': c['levels'], 'ref': {}}
            for k in ('fwd', 'rev'):
                r['ref'][k] = None if c['same_j'] else got[c['tasks'][k]]['arr']
            r['ref_feasible'] = any(v is not None for v in r['ref'].values())
            r['ref_by_midnight'] = any(v is not None and v <= MIDNIGHT for v in r['ref'].values())
            r['in_sweep'] = key in sw
            if key in sw:
                x, st = sw[key]
                same_orient = tuple(st) == tuple(c['stations'])
                r['sweep'] = {}
                for k in ('fwd', 'rev'):
                    kk = k if same_orient else ('rev' if k == 'fwd' else 'fwd')
                    d = x['dirs'][kk]
                    r['sweep'][k] = d.get('earliest_arr_abs') if d['feasible'] else None
                r['sweep_ridden10'] = x['ridden10']
            rows.append(r)
        rows.sort(key=lambda r: (-r['ridden10'], -r['route10'], r['labels']))
        feas_vals = sorted({r['ridden10'] for r in rows if r['ref_feasible']}, reverse=True)
        vstar = feas_vals[0] if feas_vals else None
        vmid = max((r['ridden10'] for r in rows if r['ref_by_midnight']), default=None)
        above = [r for r in rows if vstar is not None and r['ridden10'] > vstar]
        sw_opt = int(round(rd['optimum_km'] * 10))
        check(f'{cfg}: own v* (largest reference-feasible candidate value) = {km(vstar) if vstar else None} == sweep optimum {rd["optimum_km"]}',
              vstar == sw_opt)
        check(f'{cfg}: optimum arriving by 01/01 24:00 = {km(vmid) if vmid else None} == sweep {rd["optimum_by_midnight_km"]}',
              vmid == int(round(rd['optimum_by_midnight_km'] * 10)))
        check(f'{cfg}: all {len(above)} own candidates above v* are infeasible in the reference, both directions',
              all(not r['ref_feasible'] for r in above))
        missing = [r for r in above if not r['in_sweep']]
        check(f'{cfg}: every own candidate above v* was evaluated by the sweep ({len(above)} vs sweep n_candidates_gt_optimum '
              f'{rd["proof"]["n_candidates_gt_optimum"]})', not missing and len(above) == rd['proof']['n_candidates_gt_optimum'],
              '; '.join(f"{km(r['ridden10'])} {r['labels']}" for r in missing[:4]))
        # agreement on every candidate both evaluated
        both = [r for r in rows if r['in_sweep']]
        diff = [r for r in both if r['ref'] != r['sweep'] or r['ridden10'] != r['sweep_ridden10']]
        check(f'{cfg}: reference == sweep (feasibility and earliest arrival, fwd and rev) on all {len(both)} candidates both evaluated',
              not diff, '; '.join(f"{km(r['ridden10'])} {r['labels']} ref {r['ref']} sweep {r['sweep']}" for r in diff[:3]))
        extra_sw = [k for k in sw if k not in own]
        check(f'{cfg}: every candidate the sweep evaluated ({len(sw)}) is an own candidate', not extra_sw, len(extra_sw))
        # podium
        pod = [{'ridden_km': v / 10, 'n_feasible': sum(1 for r in rows if r['ridden10'] == v and r['ref_feasible']),
                'n_candidates': sum(1 for r in rows if r['ridden10'] == v)} for v in feas_vals[:3]]
        swp = [{'ridden_km': p['ridden_km'], 'n_feasible': len(p['candidates']), 'n_candidates': p['n_evaluated_at_value']}
               for p in rd['podium']]
        check(f'{cfg}: podium (value, feasible, candidates at the value) == sweep', pod == swp, f'own {pod} sweep {swp}')
        # is the proof complete down to the third podium value?
        if len(feas_vals) >= 3:
            need = [r for r in rows if r['ridden10'] >= feas_vals[2]]
            check(f'{cfg}: every own candidate >= third podium value {km(feas_vals[2])} was evaluated by the sweep ({len(need)})',
                  all(r['in_sweep'] for r in need), sum(1 for r in need if not r['in_sweep']))
        opt_rows = [r for r in rows if r['ridden10'] == vstar and r['ref_feasible']]
        sw_optimal = [(x['a'], x['b'], sorted(x['require']), sorted(x['feasible_dirs'])) for x in rd['optimal']]
        result[cfg] = {'threshold_km': TH[cfg] / 10, 'n_own_candidates': len(rows), 'v_star_km': vstar / 10 if vstar else None,
                       'v_star_by_midnight_km': vmid / 10 if vmid else None, 'n_above': len(above),
                       'n_above_refuted_by_reference': sum(1 for r in above if not r['ref_feasible']),
                       'podium': pod, 'optimal': [{'labels': r['labels'], 'route_km': r['route10'] / 10, 'pair': r['pair'],
                                                   'ref_arr': r['ref']} for r in opt_rows],
                       'sweep_optimal': sw_optimal,
                       'only_own_not_enumerated': len(OWN.get(cfg + '/only_own', [])),
                       'rows': [{k: v for k, v in r.items()} for r in rows]}
        for r in rows[:14]:
            print(f"     {km(r['ridden10'])} route {km(r['route10'])} {'+'.join(r['labels']) or '(none)'}: reference "
                  f"fwd {RT.S.fmt(r['ref']['fwd']) if r['ref']['fwd'] else 'infeasible'}, rev {RT.S.fmt(r['ref']['rev']) if r['ref']['rev'] else 'infeasible'}"
                  f"{'' if r['in_sweep'] else '  (not evaluated by the sweep)'}")
    json.dump({'thresholds': TH, 'n_paths': n_paths, 'n_emitted': len(EP), 'result': result, 'n_ok': len(OKS),
               'failed': BAD}, open(os.path.join(WORK, 'bnb.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f'\n{len(OKS)} checks ok, {len(BAD)} failed -> ' + os.path.relpath(os.path.join(WORK, 'bnb.json'), ROOT) + '')
    return 1 if BAD else 0


if __name__ == '__main__':
    sys.exit(main())
