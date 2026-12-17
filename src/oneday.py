#!/usr/bin/env python3
"""One-day evidence: can the longest routes be ridden on ONE ordinary operating day?

Usage:  .venv/bin/python -I src/oneday.py [--out out/oneday.json]

For out/routes/mf001.json and mf002.json (the two longest minimum-fare routes), both directions and both calendars
of the open-data timetable (Weekday, SaturdayHoliday), with the engine of src/schedule.py as it is (Route, Hops,
search; nothing here changes its rules) and NO night file (no New-Year night trains, no dated notes, no
cancellations, no all-night stations):

  day   one operating day of the ordinary timetable (schedule.py --no-allnight --days 1), ordinary trains only
        (--ltdexp no), the standard minimum-transfer table (data/transfer_times.json, scale 1.0), overnight window
        W = 25:15-28:15 as in every other run (with one day and no all-night station a wait that touches W is not
        allowed; the day's last trains end around 25:30)
  ltd   sensitivity: the same day with limited expresses usable like any train (--ltdexp all) and every minimum
        transfer time halved (--min-transfer-scale 0.5)
  two   hypothetical: the ordinary timetable on two consecutive days (--days 2, day 1 = day 0 shifted by 1440 min)
        with waiting allowed overnight at ANY station (W moved outside the two days: 60:00-60:01, so no wait is
        restricted); ordinary trains, standard transfers.  The earliest arrival is on the second day.

Every search considers every first departure at the route's first station (start 00:00, no latest boarding), i.e.
schedule.py explain / plan with --start 00:00 --latest-board 99:00.  Per run:

  completes   bool: some first departure reaches the last station of the route
  idx, sid    the furthest route position reached (= the last station when completes) and its station
  km10        distance along the route from its first station to idx (0.1 km)
  dep, arr    first departure at the first station and arrival at idx (minutes after 00:00 of the first operating
              day of the calendar, a generic day, not 12/31; >= 1440 = after midnight / second day) of the
              earliest-arrival itinerary the connection scan builds (as schedule.py explain path_to_furthest / plan);
              null only if nothing is reached (never the case; src/build_site_data.py stops on it)
  idx, km10 in a 'rev' run count from the riding start (the route's last station); 'from' / 'to' are in route-file
              order
  depLatest   the latest first departure from which idx is still reached at the same time arr
  firstTrain, lastTrain   train numbers of the first and of the last leg of that itinerary

For the 'day' runs the result is cross-checked against schedule.explain() (furthest index, earliest arrival and
first leg must agree; the script stops otherwise, also under python -O).  Output: out/oneday.json only (deterministic: no time stamp; records the sha256 of every
input and the options).  src/build_site_data.py reads it into core.json 'oneday'.
"""
import argparse
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))
import schedule as S  # noqa: E402

OUT = os.path.join(ROOT, 'out', 'oneday.json')
ROUTES = ['mf001', 'mf002']
DIRS = ['fwd', 'rev']
CALENDARS = ['Weekday', 'SaturdayHoliday']
W_STD = (S.pmin('25:15'), S.pmin('28:15'))
W_NONE = (S.pmin('60:00'), S.pmin('60:01'))
START = 0
VARIANTS = {   # key -> options (recorded in the output)
    'day': {'days': 1, 'ltdexp': 'no', 'min_transfer_scale': 1.0, 'w': W_STD},
    'ltd': {'days': 1, 'ltdexp': 'all', 'min_transfer_scale': 0.5, 'w': W_STD},
    'two': {'days': 2, 'ltdexp': 'no', 'min_transfer_scale': 1.0, 'w': W_NONE},
}
INPUTS = ['data/parquet/tt_trains.parquet', 'data/parquet/tt_stops.parquet', 'data/parquet/tt_station_map.parquet',
          'data/parquet/tokyo_segments.parquet', 'data/transfer_times.json', 'out/routes/mf001.json',
          'out/routes/mf002.json', 'src/schedule.py', 'src/oneday.py']    # = build_site_data.ONEDAY_INPUTS


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def furthest_of(H, res):
    """furthest route position with a label, its earliest arrival and the hop that gives it"""
    lab = res['lab']
    reach = [i for i in range(H.route.npos) if lab[i]]
    if not reach:
        return 0, None, None
    fi = max(reach)
    t1 = min(v[0] for v in lab[fi].values())
    h = min((v[1] for v in lab[fi].values()), key=lambda x: H.arr[x])
    return fi, t1, h


def one(H, P):
    """-> result dict of one run (see the module docstring)"""
    rt = H.route
    n = len(rt.R)
    res = S.search(H, P, START, full=True)
    fi, t1, h = furthest_of(H, res)
    if t1 is None:
        return {'completes': False, 'idx': 0, 'sid': rt.R[0], 'km10': 0, 'dep': None, 'arr': None, 'depLatest': None,
                'firstTrain': None, 'lastTrain': None}
    completes = res['best'] is not None
    if completes and not (fi == n - 1 and res['best'] == t1):
        raise SystemExit(f'oneday: complete run but furthest {fi} / best {res["best"]} != {n - 1} / {t1}')
    hops = S.chain(res, h)
    if not (res['par'][hops[0]] == -1 and H.frm[hops[0]] == 0 and H.arr[hops[-1]] == t1):
        raise SystemExit(f'oneday: itinerary to the furthest position is not a chain from the first station')
    dep = H.dep[hops[0]]
    # latest first departure that still reaches fi at t1 (the arrival at fi is monotone in the start)
    d0 = sorted({H.dep[x] for x in H.by_from[0] if H.dep[x] >= dep})
    lo, hi = 0, len(d0) - 1          # d0[lo] = dep reaches t1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        r = S.search(H, P, d0[mid], full=True)
        L = r['lab'][fi]
        if L and min(v[0] for v in L.values()) == t1:
            lo = mid
        else:
            hi = mid - 1
    rec = lambda x: H.recs[H.rec[x]][0]['number']  # noqa: E731
    return {'completes': completes, 'idx': fi, 'sid': rt.R[fi], 'km10': rt.cum[fi], 'dep': dep, 'arr': t1,
            'depLatest': d0[lo], 'firstTrain': rec(hops[0]), 'lastTrain': rec(hops[-1])}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--out', default=OUT, help='output (default out/oneday.json)')
    args = ap.parse_args(argv)
    for f in INPUTS:
        if not os.path.exists(os.path.join(ROOT, f)):
            raise SystemExit(f'oneday: missing input {f} (src/pipeline.py all, src/build_timetable.py)')
    net = S.load_network()
    trans_path = S.DEF_TRANSFERS
    routes = {r: json.load(open(os.path.join(ROOT, 'out', 'routes', f'{r}.json'), encoding='utf-8')) for r in ROUTES}
    out_routes = []
    n_day_complete = 0
    for rid in ROUTES:
        st = routes[rid]['stations']
        ro = {'id': rid, 'from': st[0], 'to': st[-1], 'n': len(st), 'runs': []}
        out_routes.append(ro)
        for di in DIRS:
            rt = S.Route(st, net, rid, di == 'rev')
            ro.setdefault('km10', rt.cum[-1])
            for cal in CALENDARS:
                recs = REC_CACHE.get(cal)
                if recs is None:
                    recs = REC_CACHE[cal] = S.load_records(cal)
                run = {'dir': di, 'cal': cal}
                for key, o in VARIANTS.items():
                    H = S.Hops(rt, S.day_sets_for(recs, o['days']), o['ltdexp'])
                    tr = S.load_transfers(trans_path, o['min_transfer_scale'], None)
                    P = S.Params(tr, o['w'][0], o['w'][1], frozenset())
                    r = one(H, P)
                    if key == 'day':
                        ex = S.explain(H, P, START)      # cross-check with the engine's own explain()
                        if not (ex['feasible'] == r['completes'] and ex['furthest_index'] == r['idx']
                                and ex['earliest_arrival'] == S.fmt(r['arr'])
                                and ex['path_to_furthest'][0].startswith(S.fmt(r['dep']) + ' ' + rt.R[0] + ' ')):
                            raise SystemExit(f'oneday: {rid} {di} {cal}: explain() disagrees: {ex} / {r}')
                        n_day_complete += r['completes']
                    run[key] = r
                    print(f"{rid} {di} {cal:15s} {key}: {'COMPLETES' if r['completes'] else 'stops'} "
                          f"{r['sid']} idx {r['idx']}/{len(st) - 1} {r['km10'] / 10:.1f} km, dep "
                          f"{S.hm(r['dep']) if r['dep'] is not None else '-'} (latest "
                          f"{S.hm(r['depLatest']) if r['depLatest'] is not None else '-'}) arr "
                          f"{S.hm(r['arr']) if r['arr'] is not None else '-'} (minutes of a generic operating "
                          f"day, not 12/31)", file=sys.stderr)
                ro['runs'].append(run)
    opts = {k: {'days': o['days'], 'ltdexp': o['ltdexp'], 'min_transfer_scale': o['min_transfer_scale'],
                'w_start': o['w'][0], 'w_end': o['w'][1]} for k, o in VARIANTS.items()}
    out = {'meta': {'script': 'src/oneday.py', 'night_file': None, 'start': START, 'latest_board': None,
                    'transfers': os.path.relpath(trans_path, ROOT), 'turnback': 'off',
                    'time_unit': 'minutes after 00:00 of the first operating day (>= 1440: after midnight / day 2)',
                    'km_unit': 'km10 = 0.1 km', 'variants': opts,
                    'inputs': {f: sha256(os.path.join(ROOT, f)) for f in INPUTS}},
           'routes': out_routes,
           'summary': {'dayRuns': sum(len(r['runs']) for r in out_routes), 'dayRunsComplete': n_day_complete,
                       'ltdRunsComplete': sum(x['ltd']['completes'] for r in out_routes for x in r['runs']),
                       'twoRunsComplete': sum(x['two']['completes'] for r in out_routes for x in r['runs'])}}
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
        f.write('\n')
    print(f"wrote {os.path.relpath(os.path.abspath(args.out), ROOT)}: {out['summary']}", file=sys.stderr)


REC_CACHE = {}

if __name__ == '__main__':
    main()
