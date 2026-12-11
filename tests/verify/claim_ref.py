#!/usr/bin/env python3
"""Independent replication of a third-party claim: "first departure 12/31 -> arrival 01/01" options of the pair
北小金-馬橋 for a "2 min" and a "3 min" transfer setting (data/work/claim/claims.json).

Nothing of the ENGINE's search is used: no schedule.Route / Hops / search / options / profile.  The arrival of a first
departure is computed with the explicit-walk reference of tests/verify/ref_turnback.py (Walk, WalkTT, ref_search:
a time-ordered scan over the raw records on an explicitly enumerated station walk, all arrival times kept, no
dominance trick), with the excursions from the own matcher of tests/verify/check_turnback.py.  From src/schedule.py
only the DATA LOADERS are used (load_network, load_records, load_night, day_sets_for), as in those two files.
The transfer table is this file's own class (Tr) so that uniform / per-station / per-change variants can be tried.

A "model" = transfers x overnight rule.   transfers spec:
    u<N>            every change N minutes                 (= --transfers uniform_transfers.json --default-transfer N)
    ours<N>         data/transfer_times.json, default N    (= --default-transfer N; ours4 = the project default)
    oursx<F>        data/transfer_times.json, every value x F, rounded up (= --min-transfer-scale F)
    file:<PATH>     a table file (default, stations{}, pairs[]), e.g. data/work/claim/replication/ours_x050_pyround.json
    pairs<N>        only the railway-pair entries of that table (東京 京葉 18 / 総武快速 10, 武蔵小杉 10, 鶴見 6), default N
    stations<N>     only the per-station entries of that table, default N
    + ',<station>=<M>'            every change at that station M minutes (overrides table and default)
    + ',<station>:<A>><B>=<M>'    change from railway A to railway B (short names, either order) at that station
    + ',<station>>=<M>'           at least M minutes at that station (the larger of M and the table value)
  overnight spec:  std (01:15-04:15 only at all-night stations) | free (wait anywhere) | std+<station>+.. (these
    stations added to the all-night set; 'ome' = the 13 青梅線 stations that have New-Year night trains but are not in
    the night file's all-night set) | ..@HH:MM-HH:MM (another window, e.g. std@25:15-28:00).  Every spec but free
    also includes the overnight-wait extra stations: those data/night_wait_extra.json enables (read by
    tests/night_policy.py), or --night-extra-stations LIST|none
A "walk set" = route x direction x turn-backs x limited expresses x night trains.   turn-back spec:
    none | req:<iid@apex>+<iid@apex>   (these required, every other matching instance optional: what the engine's
    --tb-require does) | only:<iid@apex>+...  (these required, nothing else may be ridden) | opt (all optional)

Usage (project root):  .venv/bin/python -I tests/verify/claim_ref.py profile --route out/routes/mf002.json
          --dir rev --tb 'req:160-2-1@東京+160-4-yoyogi@新宿' --models u2,u3,ours3 [--ltdexp no] [--night yes]
          [--overnight std] [--from 04:00 --until 16:00] [--out FILE.json] [--claim tight|relaxed]
"""
import argparse, json, math, os, sys, time
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, 'src'))
import check_turnback as C   # noqa: E402  own matcher, Geo, TT
import ref_turnback as RT    # noqa: E402  Walk, WalkTT, ref_search (explicit-walk reference)
import schedule as S         # noqa: E402  DATA LOADERS ONLY
import night_policy as NP    # noqa: E402  tests/night_policy.py (check_turnback put tests/ on sys.path)

INF = 1 << 30
OURS = os.path.join(ROOT, 'data/transfer_times.json')
CLAIMS = os.path.join(ROOT, 'data/work/claim/claims.json')


def load_claims(path=CLAIMS):
    """the claim table: a local, hand-supplied file (not in the repository); a clear message when it is missing"""
    if not os.path.exists(path):
        raise SystemExit(f'{os.path.relpath(path, ROOT)} not found: a local, hand-supplied table (not in the '
                         "repository) of a third party's claimed options for 北小金–馬橋: "
                         '{"tight"|"relaxed": {"fwd"|"rev": [["HH:MM","HH:MM"], ...]}, "directions": {"fwd": ..., "rev": ...}}')
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def pm(s):
    h, m = s.split(':')
    return int(h) * 60 + int(m)


def hm(m):
    if m is None:
        return '-'
    d, r = divmod(m, 1440)
    return f"{['12/31', '01/01', '01/02'][d]} {r // 60:02d}:{r % 60:02d}"


def hm0(m):
    return f'{(m % 1440) // 60:02d}:{m % 60:02d}'


def short(r):
    return r.split('.')[-1] if r else ''


# ------------------------------------------------------------------------------------------- transfers (own class)
class Tr:
    """minimum transfer time; own reading of the table format (default, stations{}, pairs[]: pair > station >
    default, largest matching pair), plus overrides: at[station] and at_pair[(station, frozenset{A, B})]"""

    def __init__(self, cfg=None, default=None, at=None, at_pair=None, name='', scale=None):
        cfg = cfg or {}
        self.scale = scale
        self.default = cfg.get('default', 4) if default is None else default
        self.stations = dict(cfg.get('stations', {}))
        self.pairs = [(p['sid'], p['railways'][0].split('|'), p['railways'][1].split('|'), p['minutes'])
                      for p in cfg.get('pairs', [])]
        self.at = dict(at or {})
        self.at_pair = dict(at_pair or {})
        self.floor = {}
        self.name = name
        self._c = {}

    @staticmethod
    def _hit(opts, r):
        return '*' in opts or r in opts or short(r) in opts

    def get(self, sid, ra, rb):
        k = (sid, ra, rb)
        v = self._c.get(k)
        if v is None:
            v = self.at_pair.get((sid, frozenset((short(ra), short(rb)))))
            if v is None:
                v = self.at.get(sid)
            if v is None:
                for s, a, b, m in self.pairs:
                    if s == sid and ((self._hit(a, ra) and self._hit(b, rb)) or (self._hit(a, rb) and self._hit(b, ra))):
                        v = m if v is None else max(v, m)
            if v is None:
                v = self.stations.get(sid, self.default)
                if self.scale is not None:
                    v = int(math.ceil(v * self.scale - 1e-9))
            elif self.scale is not None and (sid, frozenset((short(ra), short(rb)))) not in self.at_pair \
                    and sid not in self.at:
                v = int(math.ceil(v * self.scale - 1e-9))
            v = max(v, self.floor.get(sid, 0))
            self._c[k] = v
        return v


def parse_tr(spec):
    """'u2' | 'ours3' [,station=M] [,station:A>B=M] ..."""
    parts = spec.split(',')
    base = parts[0]
    scale = None
    if base.startswith('file:'):
        cfg, default = json.load(open(os.path.join(ROOT, base[5:]), encoding='utf-8')), None
    elif base.startswith('u'):
        cfg, default = {}, int(base[1:])
    elif base.startswith('oursx'):
        cfg, default, scale = json.load(open(OURS, encoding='utf-8')), None, float(base[5:])
    elif base.startswith('ours'):
        cfg, default = json.load(open(OURS, encoding='utf-8')), int(base[4:] or 4)
    elif base.startswith('pairs'):
        cfg, default = {'pairs': json.load(open(OURS, encoding='utf-8'))['pairs']}, int(base[5:])
    elif base.startswith('stations'):
        cfg, default = {'stations': json.load(open(OURS, encoding='utf-8'))['stations']}, int(base[8:])
    else:
        raise ValueError(f'transfers spec {spec!r}')
    at, at_pair, floor = {}, {}, {}
    for p in parts[1:]:
        k, _, v = p.rpartition('=')
        if k.endswith('>'):
            floor[k[:-1]] = int(v)
        elif ':' in k:
            sid, _, rr = k.partition(':')
            a, _, b = rr.partition('>')
            at_pair[(sid, frozenset((a, b)))] = int(v)
        else:
            at[k] = int(v)
    tr = Tr(cfg, default, at, at_pair, spec, scale)
    tr.floor = floor
    return tr


class Everywhere:
    """an 'all-night station set' that contains every station (= no overnight rule)"""

    def __contains__(self, x):
        return True


# ------------------------------------------------------------------------------------------- data / walk sets
_DATA = {}
_XS = [None]      # --night-extra-stations: overnight-wait extra stations (None = those data/night_wait_extra.json enables)


def night_extra():
    """the overnight-wait extra stations every overnight spec except 'free' adds to the night file's set"""
    return NP.extra_stations({}, NP.enabled() if _XS[0] is None else _XS[0])


def data(night=True):
    """-> (net, geo, tt, all-night set, rules); night=False: no night file (no extra trains, no cancellations,
    empty all-night set) = the engine's --no-allnight.  With the night file the all-night set is its
    allnight_stations (loaded without the engine's policy) + night_extra()"""
    if night not in _DATA:
        if 'base' not in _DATA:
            _DATA['base'] = (S.load_network(), S.load_records('SaturdayHoliday'),
                             json.load(open(C.DEF_RULES, encoding='utf-8')))
        net, recs, rules = _DATA['base']
        if night:
            an, A, cancels = S.load_night(S.DEF_ALLNIGHT, extra=None)
            A = set(A) | set(night_extra())
            day_sets = S.day_sets_for(recs, 2, an, cancels)
        else:
            A, day_sets = set(), S.day_sets_for(recs, 2)
        _DATA[night] = (net, C.Geo(net), C.TT(day_sets), set(A), rules)
    return _DATA[night]


def parse_tb(spec):
    """-> (mode 'off'|'a', kind none|req|only|opt, [(iid, apex)])"""
    if spec in ('none', 'off', ''):
        return 'off', 'none', []
    if spec == 'opt':
        return 'a', 'opt', []
    kind, _, lst = spec.partition(':')
    if kind not in ('req', 'only'):
        raise ValueError(f'turn-back spec {spec!r}')
    req = []
    for x in lst.split('+'):
        iid, _, apex = x.partition('@')
        req.append((iid, apex or None))
    return 'a', kind, req


def build_walks(route_path, reverse, tb_spec, overlap='ends', night=True):
    net, geo, tt, A, rules = data(night)
    route = json.load(open(os.path.join(ROOT, route_path) if not os.path.isabs(route_path) else route_path,
                           encoding='utf-8'))
    R = list(route['stations'])[::-1] if reverse else list(route['stations'])
    mode, kind, req = parse_tb(tb_spec)
    if mode == 'off':
        return R, [RT.Walk(R, geo, [])], []
    excs, unsup, dropped = C.match_excursions(R, geo, rules, mode, overlap)
    if kind == 'only':
        want = {iid for iid, _ in req}
        excs = [e for e in excs if want & set(e['iids'])]
    walks = RT.enumerate_walks(R, geo, excs, req)
    return R, walks, excs


# ------------------------------------------------------------------------------------------- profile
_G = {}


def _task(job):
    wi, mk, d = job
    arr, legs = RT.ref_search(_G['wts'][wi], _G['P'][mk], d0=d)
    return wi, mk, d, arr, legs


def profile(wts, models, t_from=240, t_until=960, jobs=8, deps=None):
    """models: {key: (Tr, A, ws, we)} -> {key: {d: (arr, walk index, legs)}} for every boarding departure d of
    walk index 0 (R[0]) in [t_from, t_until]: earliest arrival when the FIRST train boarded leaves exactly at d"""
    if deps is None:
        deps = sorted({d for wt in wts for d in wt.first_deps if t_from <= d <= t_until})
    _G['wts'], _G['P'] = wts, models
    jobsl = [(wi, mk, d) for mk in models for wi in range(len(wts)) for d in deps]
    if jobs > 1 and len(jobsl) > 8:
        import multiprocessing as mp
        with mp.get_context('fork').Pool(jobs) as pool:
            got = pool.map(_task, jobsl, chunksize=max(1, len(jobsl) // (jobs * 16)))
    else:
        got = [_task(j) for j in jobsl]
    out = {mk: {d: (None, None, None) for d in deps} for mk in models}
    for wi, mk, d, arr, legs in got:
        if arr is not None and (out[mk][d][0] is None or arr < out[mk][d][0]):
            out[mk][d] = (arr, wi, legs)
    return out


def pareto(prof):
    """prof {d: (arr, ..)} -> [(d, arr)] latest first departure per arrival, ascending"""
    out, best = [], INF
    for d in sorted(prof, reverse=True):
        a = prof[d][0]
        if a is not None and a < best:
            out.append((d, a))
            best = a
    return out[::-1]


def describe_legs(wt, legs, tr, A=None, ws=1515, we=1695):
    """reference legs -> printable rows + the changes [(station, rail in, rail out, wait, minimum)]"""
    W = wt.walk.W
    rows, changes = [], []
    byid = {}
    for si, (recs, off, tag, links) in enumerate(wt.tt_sets):
        byid[off, tag] = recs
    prev = None
    for l in legs:
        tid = l['train_id']
        base, _, off = tid.partition('@+')
        off = int(off) if off else 0
        rec = None
        for (o, tag), recs in byid.items():
            if o == off and base in recs:
                rec = recs[base]
        last = rec
        for (o, tag), recs in byid.items():
            if o == off and l['recs'][-1] in recs:
                last = recs[l['recs'][-1]]
        row = {'from': l['from'], 'to': l['to'], 'dep_abs': l['dep_abs'], 'arr_abs': l['arr_abs'],
               'dep': hm(l['dep_abs']), 'arr': hm(l['arr_abs']), 'train_id': tid, 'recs': l['recs'],
               'number': rec['number'] if rec else '?', 'type': short(rec['type']) if rec else '?',
               'railway_in': rec['railway'] if rec else '?', 'railway_out': last['railway'] if last else '?',
               'wa': l['wa'], 'wb': l['wb'], 'kind_from': wt.walk.kind[l['wa']][0], 'kind_to': wt.walk.kind[l['wb']][0]}
        if prev is not None:
            w = l['dep_abs'] - prev['arr_abs']
            need = tr.get(l['from'], prev['railway_out'], row['railway_in'])
            changes.append({'station': l['from'], 'from_rail': short(prev['railway_out']),
                            'to_rail': short(row['railway_in']), 'arr': hm(prev['arr_abs']), 'dep': hm(l['dep_abs']),
                            'wait': w, 'min': need, 'walk_kind': wt.walk.kind[l['wa']][0],
                            'overnight': prev['arr_abs'] < we and l['dep_abs'] > ws})
        rows.append(row)
        prev = row
    return rows, changes


class WT(RT.WalkTT):
    """WalkTT + a handle on the record tables (only for printing itineraries)"""

    def __init__(self, walk, tt, geo, allow_ltdexp=False, mode='walk'):
        super().__init__(walk, tt, geo, allow_ltdexp, mode)
        self.tt_sets = tt.sets


def build_wts(route_path, reverse, tb_spec, ltdexp='no', night=True, overlap='ends'):
    net, geo, tt, A, rules = data(night)
    R, walks, excs = build_walks(route_path, reverse, tb_spec, overlap, night)
    return R, [WT(w, tt, geo, ltdexp) for w in walks], A


def ome_stations():
    d = json.load(open(S.DEF_ALLNIGHT, encoding='utf-8'))
    return set(d.get('allnight_stations_outside_announced', []))


def model(tr_spec, overnight, A, ws=1515, we=1695):
    tr = parse_tr(tr_spec) if isinstance(tr_spec, str) else tr_spec
    base, _, win = overnight.partition('@')
    if win:
        a, _, b = win.partition('-')
        ws, we = pm(a), pm(b)
    parts = base.split('+')
    if parts[0] == 'free':
        return (tr, Everywhere(), ws, we)
    if parts[0] != 'std':
        raise ValueError(overnight)
    A2 = set(A)
    for x in parts[1:]:
        A2 |= ome_stations() if x == 'ome' else {x}
    return (tr, A2, ws, we)


def compare_claim(par, prof, claim):
    """claim [(dep 'HH:MM', arr 'HH:MM' on 01/01)] vs Pareto list / profile -> rows + verdict"""
    cl = [(pm(d), 1440 + pm(a)) for d, a in claim]
    ps = set(par)
    rows = []
    for d, a in cl:
        got = prof.get(d, (None,))[0] if d in prof else 'no such departure'
        later = [(x, prof[x][0]) for x in sorted(prof) if x > d and prof[x][0] is not None and prof[x][0] <= a]
        rows.append({'dep': hm0(d), 'claimed_arr': hm0(a), 'computed_arr': hm(got) if isinstance(got, int) else str(got),
                     'exact': got == a, 'is_pareto': (d, a) in ps,
                     'status': ('exact' if got == a else 'no such departure' if not isinstance(got, int)
                                else 'claim better than computed' if a < got else 'claim worse than computed'),
                     'later_dep_not_worse': [f'{hm0(x)}->{hm0(y)}' for x, y in later[:4]]})
    extra = [f'{hm0(d)}->{hm0(a)}' for d, a in par if (d, a) not in set(cl)]
    return {'rows': rows, 'pareto': [f'{hm0(d)}->{hm0(a)}' for d, a in par], 'pareto_not_claimed': extra,
            'match': set(cl) == ps}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['profile'])
    ap.add_argument('--route', default='out/routes/mf002.json')
    ap.add_argument('--dir', default='rev,fwd')
    ap.add_argument('--tb', default='req:160-2-1@東京+160-4-yoyogi@新宿')
    ap.add_argument('--overlap', default='ends')
    ap.add_argument('--models', default='u2')
    ap.add_argument('--overnight', default='std')
    ap.add_argument('--ltdexp', default='no')
    ap.add_argument('--night', default='yes')
    ap.add_argument('--from', dest='t_from', default='04:00')
    ap.add_argument('--until', default='16:00')
    ap.add_argument('--claim', default=None, help='tight | relaxed: compare with data/work/claim/claims.json')
    ap.add_argument('--all', action='store_true', help='print every first departure, not only the Pareto options')
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--out')
    ap.add_argument('--night-extra-stations', help="overnight-wait extra stations (comma list or 'none'; default: "
                                                   'those data/night_wait_extra.json enables)')
    args = ap.parse_args(argv)
    _XS[0] = NP.parse_override(args.night_extra_stations)
    claims = load_claims()
    res = {}
    for dr in args.dir.split(','):
        t0 = time.time()
        R, wts, A = build_wts(args.route, dr == 'rev', args.tb, args.ltdexp, args.night == 'yes', args.overlap)
        models = {m: model(m, args.overnight, A) for m in args.models.split(';')}
        prof = profile(wts, models, pm(args.t_from), pm(args.until), args.jobs)
        print(f'# {args.route} {dr} ({R[0]} -> {R[-1]}), turn-backs {args.tb}, ltdexp {args.ltdexp}, night file '
              f'{args.night}, overnight {args.overnight} (+ extra {night_extra()}): {len(wts)} walk(s) [{", ".join(w.walk.name for w in wts)}], '
              f'{len(next(iter(prof.values())))} first departures, {time.time() - t0:.0f}s')
        for mk, pf in prof.items():
            par = pareto(pf)
            print(f'  model {mk}: Pareto ' + ' · '.join(f'{hm0(d)}→{hm0(a)}' for d, a in par))
            if args.all:
                for d in sorted(pf):
                    a, wi, legs = pf[d]
                    print(f'      {hm0(d)} -> {hm(a)}' + (f'   [{wts[wi].walk.name}]' if a is not None else ''))
            r = {'pareto': [[hm0(d), hm(a)] for d, a in par],
                 'profile': {hm0(d): hm(pf[d][0]) for d in sorted(pf)},
                 'walk_of': {hm0(d): wts[pf[d][1]].walk.name for d in sorted(pf) if pf[d][0] is not None}}
            if args.claim:
                cmp_ = compare_claim(par, pf, claims[args.claim][dr])
                r['claim'] = cmp_
                print(f'    claim {args.claim} {dr}: {"MATCH (Pareto set identical)" if cmp_["match"] else "DIFFERENT"}')
                for row in cmp_['rows']:
                    print(f'      {row["dep"]} -> claimed {row["claimed_arr"]}, computed {row["computed_arr"]}: '
                          f'{row["status"]}; Pareto {row["is_pareto"]}; later departures not worse: '
                          f'{row["later_dep_not_worse"] or "none"}')
                if cmp_['pareto_not_claimed']:
                    print(f'      Pareto options not in the claim: {cmp_["pareto_not_claimed"]}')
            res[f'{dr}|{mk}'] = r
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, 'w', encoding='utf-8') as f:
            json.dump({'args': vars(args), 'results': res}, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == '__main__':
    sys.exit(main())
