#!/usr/bin/env python3
"""Verifier: the skipped_monotone rows sampled by sweep_tb_ref.py (stratum 'skipped') are actually RUN with the engine
(src/schedule.py, same calls as the sweep would have made) and compared with (a) the off row (monotonicity) and
(b) the reference result stored in tests/verify/work/tbs/ref_flips+skipped+random+infeasible+copied.json.
Usage: .venv/bin/python -I tests/verify/sweep_tb_skipped_engine.py [--jobs 8]"""
import argparse, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, 'src'))
import schedule as S  # noqa: E402
W = os.path.join(HERE, 'work', 'tbs')
CFGS = {'a-forbid-no': ('a', 'forbid', 'no'), 'a-ends-no': ('a', 'ends', 'no'), 'a-allow-no': ('a', 'allow', 'no'),
        'grey-ends-no': ('grey', 'ends', 'no'), 'a-ends-tb': ('a', 'ends', 'tb'), 'a-allow-tb': ('a', 'allow', 'tb'),
        'grey-allow-tb': ('grey', 'allow', 'tb')}
_C = {}


def ctx():
    if not _C:
        net = S.load_network()
        recs = S.load_records('SaturdayHoliday')
        an, A, cancels = S.load_night(S.DEF_ALLNIGHT)
        ds = S.day_sets_for(recs, 2, an, cancels)
        tr = S.load_transfers(S.DEF_TRANSFERS, 1.0, None)
        _C.update(net=net, ds=ds, P=S.Params(tr, S.pmin('25:15'), S.pmin('28:15'), A))
    return _C


def run(t):
    rid, k, cfg, rf = t
    C = ctx()
    mode, ov, lx = CFGS[cfg]
    st = json.load(open(os.path.join(ROOT, rf), encoding='utf-8'))['stations']
    rt = S.Route(st, C['net'], rid, k == 'rev', tb=S.TBConfig(mode, ov))
    H = S.Hops(rt, C['ds'], lx)
    n_st, n_ok, pairs, pareto = S.profile(H, C['P'], 240, 960, jobs=1)
    return rid, k, cfg, (min(a for _, a in pairs) if pairs else None), (max(d for d, _ in pairs) if pairs else None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--jobs', type=int, default=8)
    a = ap.parse_args()
    import duckdb, multiprocessing as mp
    ref = json.load(open(os.path.join(W, 'ref_flips+skipped+random+infeasible+copied.json'), encoding='utf-8'))['rows']
    sk = [r for r in ref if r['kind'] == 'skipped']
    c = duckdb.connect()
    off = {(r[0], r[1]): r[2:] for r in c.execute(f"select route_id, direction, route_file, earliest_arr, latest_dep from '{ROOT}/data/parquet/feasibility.parquet'").fetchall()}
    tasks = [(r['route_id'], r['direction'], r['cfg'], off[(r['route_id'], r['direction'])][0]) for r in sk]
    ctx()
    with mp.get_context('fork').Pool(a.jobs) as pool:
        got = {(x[0], x[1], x[2]): x[3:] for x in pool.imap_unordered(run, tasks, chunksize=1)}
    bad, earlier, later_dep = [], 0, 0
    for r in sk:
        arr, ld = got[(r['route_id'], r['direction'], r['cfg'])]
        o = off[(r['route_id'], r['direction'])]
        if arr is None or arr > o[1] or ld < o[2] or arr != r['ref_earliest_arr']:
            bad.append((r['route_id'], r['direction'], r['cfg'], arr, o[1], r['ref_earliest_arr']))
        earlier += arr is not None and arr < o[1]
        later_dep += ld is not None and ld > o[2]
    by = {}
    for r in sk:
        by[r['cfg']] = by.get(r['cfg'], 0) + 1
    out = {'n_skipped_rows_run': len(sk), 'by_cfg': by, 'n_bad': len(bad), 'bad': bad[:10],
           'engine_earlier_than_off': earlier, 'engine_later_last_departure_than_off': later_dep}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    json.dump(out, open(os.path.join(W, 'skipped_engine.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
