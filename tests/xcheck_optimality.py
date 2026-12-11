#!/usr/bin/env python3
"""Optimality cross-check of src/schedule.py against the independent reference search in
tests/validate_itinerary.py (RefSearch: raw mini-tokyo JSON, own time normalisation, own hop extraction,
dynamic programme over the route index with full label sets).

Run: .venv/bin/python -I tests/xcheck_optimality.py [--seed 20261231] [--stress 150] [--jobs 8] [--skip-profile]
                                                     [--allnight other_allnight_trains.json]

Sections
  A  10 random sub-routes of the champion (random start index, 40-120 stations, random direction/start time)
  B  full champion route, 5 start times x 2 directions x {night file (default or --allnight), --no-allnight}
  C  stress: random sub-routes with random overnight windows, random all-night station sets, transfer scales,
     latest-board limits and limited expresses on/off (exercises the two-label overnight logic)
  D  every boarding departure of the options window (04:00-16:00), both directions, both all-night settings
  E  mutation tests: the replay validator must reject tampered itineraries
  N  night-file trains: a route along the path of every 時変 replacement, every cancelled regular instance and a
     sample of extra trains, started a few minutes before that train (exercises next/prev links of night
     records, replacements and cancellations on both sides)
  F  trains that do not take the shortest path (schedule.HOP_VIA vs the validator's REAL_PATH): 湘南新宿ライン
     赤羽-池袋 must be usable on a route via 田端 only (never on the 赤羽線), 宇都宮/高崎線 non-stop 上野-赤羽
     on a route via 尾久 only; railway-specific (HOP_VIA_RAILWAY vs REAL_PATH_BY_RAILWAY): しもうさ号 大宮-武蔵浦和
     and むさしの号 大宮-北朝霞 on the route via 浦和・南浦和 only, 埼京線 non-stop 大宮-武蔵浦和 (weekday) on the
     route via 与野本町 only
Compared per case: earliest arrival at the route end, the number of usable hops, and - for EVERY route index
and arriving railway - the earliest arrival and the earliest arrival >= w_end.  Every itinerary schedule.py
builds is also replayed by the validator.
Exit status 0 = no difference.
"""
import argparse, copy, json, os, random, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'src'))
sys.path.insert(0, HERE)
import schedule as S            # noqa: E402  (code under test)
import validate_itinerary as V  # noqa: E402  (independent oracle)
import night_policy as NP  # noqa: E402  overnight-wait extra stations (read independently of the engine)

G = {}


def init():
    G['route'] = json.load(open(os.path.join(ROOT, 'out/routes/mf001.json'), encoding='utf-8'))['stations']   # src/pipeline.py
    G['cfg'] = json.load(open(S.DEF_TRANSFERS, encoding='utf-8'))
    G['snet'] = S.load_network()
    G['srecs'] = S.load_records('SaturdayHoliday')
    # overnight-wait extra stations: --night-extra-stations, else those data/night_wait_extra.json enables (read by
    # tests/night_policy.py); the same list is given to the engine and to the validator
    G['xs'] = NP.extra_stations({}, NP.enabled() if G.get('xs_override') is None else G['xs_override'])
    G['san'], G['sA'], G['scancels'] = S.load_night(G.get('allnight_path') or S.DEF_ALLNIGHT, extra=G['xs'])
    print(f"night file: {os.path.relpath(G.get('allnight_path') or S.DEF_ALLNIGHT, ROOT)} "
          f"({len(G['san'])} records, {len(G['scancels'])} cancel rules); overnight-wait extra stations {G['xs']}")
    G['vnet'] = V.Net()
    G['raw'] = V.RawTT(sorted(G['vnet'].adj))
    if G['raw'].anomalies:
        print('raw anomalies:', G['raw'].anomalies[:10])


def case(stations, start, allnight=True, Ws=1515, We=1695, A=None, scale=1.0, ltd=False, lb=None, days=2,
         replay=True):
    """-> list of difference strings ([] = agree) and a summary dict."""
    lbS = S.INF if lb is None else lb
    lbV = V.BIG if lb is None else lb
    # ---- schedule.py
    rt = S.Route(stations, G['snet'], 'x', False)
    day_sets = S.day_sets_for(G['srecs'], days, G['san'] if allnight else None, G['scancels'] if allnight else ())
    H = S.Hops(rt, day_sets, ltd)
    setA = set(G['sA'] if allnight else ()) if A is None else set(A)
    P = S.Params(S.Transfers(G['cfg'], scale), Ws, We, setA)
    full = S.search(H, P, start, full=True, latest_board=lbS)
    quick = S.search(H, P, start, latest_board=lbS)
    # ---- reference
    ctx = V.Ctx(None, False, days=days, allnight=allnight, allow_ltdexp=ltd, w_start=Ws, w_end=We, scale=scale,
                net=G['vnet'], raw=G['raw'], stations=stations, allnight_path=G.get('allnight_path'))
    ctx.A = setA
    ref = V.RefSearch(ctx)
    out = ref.run(start, lbV)
    diffs = []
    if H.n != ref.n_hops:
        diffs.append(f'usable hops: schedule {H.n} vs reference {ref.n_hops}')
    if full['best'] != out['best'] or quick['best'] != out['best']:
        f = lambda t: '-' if t is None else V.stamp(t)
        diffs.append(f'earliest arrival: schedule {f(quick["best"])} (full scan {f(full["best"])}) vs reference {f(out["best"])}')
    for i in range(1, len(stations)):
        sl = {r: (v[0], v[2]) for r, v in (full['lab'][i] or {}).items()}
        rl = {}
        for t, r in out['labels'][i]:
            a = rl.setdefault(r, [S.INF, S.INF])
            a[0] = min(a[0], t)
            if t >= We:
                a[1] = min(a[1], t)
        rl = {r: tuple(v) for r, v in rl.items()}
        if sl != rl:
            diffs.append(f'labels at index {i} {stations[i]}: schedule {sl} vs reference {rl}')
            break
    if replay and quick['best'] is not None:
        it = S.build_itinerary(H, P, quick)
        e, _ = V.check_itinerary(ctx, it, 'replay')
        diffs += e
    return diffs, {'best': out['best'], 'hops': ref.n_hops}


def _run(job):
    name, kw = job
    t = time.time()
    d, info = case(**kw)
    return name, d, info, time.time() - t


def run_all(title, jobs, njobs):
    print(f'\n== {title}: {len(jobs)} cases')
    t0 = time.time()
    if njobs > 1 and len(jobs) > 2:
        import multiprocessing as mp
        with mp.get_context('fork').Pool(njobs) as pool:
            res = pool.map(_run, jobs, chunksize=1)
    else:
        res = [_run(j) for j in jobs]
    bad = 0
    feas = sum(1 for _, _, info, _ in res if info['best'] is not None)
    for name, d, info, dt in res:
        if d:
            bad += 1
            print(f'  DIFF {name}')
            for x in d[:6]:
                print('       ', x)
        elif len(jobs) <= 40:
            b = info['best']
            print(f'  ok   {name}: arrival {V.stamp(b) if b is not None else "infeasible"}  ({info["hops"]} usable hops, {dt:.1f}s)')
    print(f'   -> {len(jobs) - bad}/{len(jobs)} agree ({feas} feasible, {len(jobs) - feas} infeasible), {time.time() - t0:.0f}s')
    return bad


def hm(t):
    return f'{t // 60:02d}:{t % 60:02d}'


N_URAWA = ['大宮', 'さいたま新都心', '与野', '北浦和', '浦和', '南浦和', '蕨', '西川口', '川口', '赤羽']
SPECIAL = {
    'akabane-line': N_URAWA + ['十条', '板橋', '池袋', '目白', '高田馬場', '新大久保', '新宿'],
    'via-tabata': N_URAWA + ['東十条', '王子', '上中里', '田端', '駒込', '巣鴨', '大塚', '池袋', '目白', '高田馬場',
                             '新大久保', '新宿'],
    'via-oji': ['東京', '神田', '秋葉原', '御徒町', '上野', '鶯谷', '日暮里', '西日暮里', '田端', '上中里', '王子',
                '東十条', '赤羽', '川口', '西川口', '蕨', '南浦和', '浦和'],
    'via-oku': ['東京', '神田', '秋葉原', '御徒町', '上野', '鶯谷', '日暮里', '尾久', '赤羽', '川口', '西川口', '蕨',
                '南浦和', '浦和'],
    # railway-specific: しもうさ号 / むさしの号 from 大宮 count as via 浦和・南浦和 (tariff path); 埼京線 trains run via 与野本町
    'omiya-via-urawa': ['大宮', 'さいたま新都心', '与野', '北浦和', '浦和', '南浦和', '武蔵浦和', '西浦和', '北朝霞', '新座'],
    'omiya-saikyo': ['大宮', '北与野', '与野本町', '南与野', '中浦和', '武蔵浦和', '西浦和', '北朝霞', '新座'],
}
# (route, hop, must the non-stop hop be usable there?, only trains of this railway (None = any); both calendars)
EXPECT = [('akabane-line', ('赤羽', '池袋'), False, None), ('via-tabata', ('赤羽', '池袋'), True, None),
          ('via-oji', ('上野', '赤羽'), False, None), ('via-oku', ('上野', '赤羽'), True, None),
          ('omiya-via-urawa', ('大宮', '武蔵浦和'), True, 'JR-East.MusashinoNishiUrawaBranch'),
          ('omiya-saikyo', ('大宮', '武蔵浦和'), False, 'JR-East.MusashinoNishiUrawaBranch'),
          ('omiya-via-urawa', ('大宮', '北朝霞'), True, 'JR-East.MusashinoOmiyaBranch'),
          ('omiya-saikyo', ('大宮', '北朝霞'), False, 'JR-East.MusashinoOmiyaBranch'),
          ('omiya-saikyo', ('大宮', '武蔵浦和'), True, 'JR-East.SaikyoKawagoe'),       # weekday 埼京線 non-stop hops
          ('omiya-via-urawa', ('大宮', '武蔵浦和'), False, 'JR-East.SaikyoKawagoe')]


def special_routes(njobs):
    """section F; -> number of problems"""
    jobs = []
    for name, st in SPECIAL.items():
        for rev in (False, True):
            r = st[::-1] if rev else st
            for start in range(5 * 60, 23 * 60, 47):
                jobs.append((f'F {name} {"rev" if rev else "fwd"} start {hm(start)}',
                             dict(stations=r, start=start, ltd=(start % 2 == 0))))
    bad = run_all('F routes around the non-shortest-path trains (schedule.py vs reference)', jobs, njobs)
    if 'wrecs' not in G:
        G['wrecs'] = S.load_records('Weekday')
    for name, (x, y), want, rail in EXPECT:
        for rev in (False, True):
            r = SPECIAL[name][::-1] if rev else SPECIAL[name]
            a, b = (y, x) if rev else (x, y)
            recs = [q for q in G['srecs'] + G['wrecs'] if rail is None or q['railway'] == rail]
            n_run = sum(1 for q in recs for s, s2 in zip(q['stops'], q['stops'][1:]) if (s[0], s2[0]) == (a, b))
            H = S.Hops(S.Route(r, G['snet'], name, False), [(recs, 0, 'day0')], True)
            n = sum(1 for h in range(H.n) if (r[H.frm[h]], r[H.to[h]]) == (a, b))
            geo = V.Geo(r, G['vnet'])
            ok = n_run > 0 and (n > 0) == want and (geo.hop(a, b, rail) == '') == want
            bad += not ok
            print(f'  {"ok  " if ok else "FAIL"} {name}{" (reversed)" if rev else ""}: non-stop {a}→{b}'
                  f'{" [" + S.short_rail(rail) + "]" if rail else ""} {"usable" if n else "rejected"} ({n} of {n_run} '
                  f'train hops), expected {"usable" if want else "rejected"}')
    return bad


def path_route(sids):
    """stations of a train -> a simple route following it (each hop expanded by the unique shortest path);
    truncated where it would repeat a station or leave the network"""
    out = []
    for s in sids:
        if s is None or s not in G['snet'].adj:
            break
        if not out:
            out.append(s)
            continue
        if s == out[-1]:
            continue
        try:
            seg = G['snet'].sp_path(out[-1], s)[1:]
        except ValueError:
            break
        if any(x in out for x in seg):
            break
        out += seg
    return out


def night_routes(njobs, rng):
    """section N; -> number of differing cases"""
    d = json.load(open(G.get('allnight_path') or S.DEF_ALLNIGHT, encoding='utf-8'))
    cands = []
    for t in d.get('replacements', []):
        cands.append(('replacement ' + t['train_id'], [s['sid'] for s in t['stops']], t['stops'][0]['dep']))
    byid = {r['id']: r for r in G['srecs']}
    for c in d.get('cancellations', []):
        r = byid.get(c.get('open_record'))
        if r:
            cands.append((f"cancelled {r['id']} day {c['day']}", [x[0] for x in r['stops']],
                          r['stops'][0][2] + 1440 * c['day']))
    ex = [t for t in d.get('trains', []) if 'LimitedExpress' not in t.get('type', '')]
    for t in rng.sample(ex, min(40, len(ex))):
        cands.append(('extra ' + t['train_id'], [s['sid'] for s in t['stops']], t['stops'][0]['dep']))
    jobs = []
    for name, sids, t0 in cands:
        r = path_route(sids)
        if len(r) < 4:
            continue
        for k, rev in enumerate((False, True)):
            st = r[::-1] if rev else r
            jobs.append((f'N {name} {"rev" if rev else "fwd"} {st[0]}→{st[-1]} start {hm(t0 - 7)}',
                         dict(stations=st, start=t0 - 7 - 30 * k)))
    if not d.get('replacements') and not d.get('cancellations'):
        print('\n== N skipped: the night file has no replacements/cancellations')
        return 0
    return run_all('N routes along night-file / replaced / cancelled trains', jobs, njobs)


def mutation_tests():
    """the validator must flag each tampered itinerary; -> number of mutations NOT detected"""
    print('\n== E mutation tests of the replay validator')
    R = G['route']
    rt = S.Route(R, G['snet'], 'champion', False)
    H = S.Hops(rt, S.day_sets_for(G['srecs'], 2, G['san'], G['scancels']), False)
    P = S.Params(S.Transfers(G['cfg'], 1.0), 1515, 1695, G['sA'])
    it = S.build_itinerary(H, P, S.search(H, P, 583))
    ctx = V.Ctx(None, False, net=G['vnet'], raw=G['raw'], stations=R, allnight_path=G.get('allnight_path'),
                night_extra=G['xs'])
    e, _ = V.check_itinerary(ctx, it, 'base')
    assert it['feasible'] and not e, e
    assert any('→' in l['railway'] for l in it['legs']), 'base itinerary should contain a through train'
    assert any(t['arrive_abs'] < 1695 and t['depart_abs'] > 1515 for t in it['transfers']), 'no overnight wait'

    def m_time(d):
        d['legs'][3]['dep_abs'] += 1
        d['legs'][3]['dep'] = V.stamp(d['legs'][3]['dep_abs'])

    def m_arr(d):
        d['legs'][3]['arr_abs'] -= 1
        d['legs'][3]['arr'] = V.stamp(d['legs'][3]['arr_abs'])

    def m_weekday(d):
        d['legs'][2]['train_id'] = d['legs'][2]['train_id'].replace('SaturdayHoliday', 'Weekday')

    def m_unknown(d):
        d['legs'][2]['train_id'] = 'JR-East.Joban.99999M.SaturdayHoliday'

    def m_drop(d):
        del d['legs'][5]
        del d['transfers'][5]

    def m_station(d):
        d['legs'][4]['to'] = R[d['legs'][4]['to_idx'] - 1]

    def m_end(d):
        d['legs'][-1]['to'] = R[-2]

    def m_day(d):
        l = d['legs'][0]
        l['train_id'] += '@+1440'

    def m_night(d):
        ctx2.A = set()

    def m_ltd(d):          # replace the first leg by a limited express hop on the route (柏 -> 土浦, ときわ/ひたち)
        for r in G['raw'].recs.values():
            if r.calendar == 'SaturdayHoliday' and 'LimitedExpress' in r.type:
                sids = [s[0] for s in r.stops]
                if '柏' in sids and '土浦' in sids and sids.index('柏') < sids.index('土浦'):
                    a, b = sids.index('柏'), sids.index('土浦')
                    l = d['legs'][1]
                    l.update({'train_id': r.id, 'from': '柏', 'to': '土浦', 'dep_abs': r.stops[a][2],
                              'arr_abs': r.stops[b][1], 'dep': V.stamp(r.stops[a][2]), 'arr': V.stamp(r.stops[b][1])})
                    return
        raise AssertionError('no limited express found')

    def m_through(d):      # without nt/pt links a through train cannot be ridden past its first record
        G['raw']._links = {k: [] for k in G['raw'].recs}

    def m_tight(d):        # require one minute more than the tightest connection actually has
        t = min(d['transfers'], key=lambda t: t['buffer_min'])
        ctx2.mt = V.MinTransfer(G['cfg'], 1.0, None)
        ctx2.mt.cfg = copy.deepcopy(G['cfg'])
        ctx2.mt.cfg.setdefault('stations', {})[t['sid']] = t['wait_min'] + 1
        ctx2.mt.cfg['pairs'] = [p for p in ctx2.mt.cfg.get('pairs', []) if p['sid'] != t['sid']]

    def m_cancel(d):       # the night file cancels the (raw) train of one leg on its service day
        l = next(l for l in d['legs'] if not l['train_id'].startswith(('Official.', 'AllNight.')))
        base, _, off = l['train_id'].partition('@+')
        r = G['raw'].recs[base]
        ctx2.cancels = dict(ctx2.cancels)
        ctx2.cancels[(int(off or 0) // 1440, r.number)] = {r.railway}

    def m_offroute(d):     # ride a Tokaido train 大船 -> 品川 direct (via 戸塚) instead of the route via 根岸線/鶴見線
        for r in G['raw'].recs.values():
            if r.calendar == 'SaturdayHoliday' and r.railway == 'JR-East.Tokaido':
                sids = [s[0] for s in r.stops]
                if '大船' in sids and '品川' in sids and sids.index('大船') < sids.index('品川'):
                    a, b = sids.index('大船'), sids.index('品川')
                    i = next(i for i, l in enumerate(d['legs']) if l['from'] == '大船')
                    j = next(i for i, l in enumerate(d['legs']) if l['to'] == '品川')
                    l = d['legs'][i]
                    l.update({'train_id': r.id, 'to': '品川', 'dep_abs': r.stops[a][2], 'arr_abs': r.stops[b][1],
                              'dep': V.stamp(r.stops[a][2]), 'arr': V.stamp(r.stops[b][1])})
                    del d['legs'][i + 1:j + 1]
                    del d['transfers'][i:j]
                    return
        raise AssertionError('no Tokaido train found')

    muts = [('departure time +1 min', m_time), ('arrival time -1 min', m_arr), ('Weekday train', m_weekday),
            ('unknown train', m_unknown), ('leg removed (gap)', m_drop), ('alight one station early', m_station),
            ('ends one station short', m_end), ('wrong day offset', m_day),
            ('overnight wait with no all-night station', m_night), ('limited express', m_ltd),
            ('through-running link removed', m_through), ('transfer shorter than required', m_tight),
            ('train leaving the route (Tokaido 大船→品川)', m_offroute),
            ('train cancelled on that day by the night file', m_cancel)]
    missed = 0
    for name, f in muts:
        d = copy.deepcopy(it)
        ctx2 = V.Ctx(None, False, net=G['vnet'], raw=G['raw'], stations=R, allnight_path=G.get('allnight_path'),
                     night_extra=G['xs'])
        saved = dict(G['raw']._links)
        f(d)
        e, _ = V.check_itinerary(ctx2, d, 'mut')
        G['raw']._links = saved
        if e:
            print(f'  ok   detected: {name}: {e[0][:150]}')
        else:
            missed += 1
            print(f'  MISS not detected: {name}')
    return missed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seed', type=int, default=20261231)
    ap.add_argument('--stress', type=int, default=150)
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--skip-profile', action='store_true')
    ap.add_argument('--allnight', help='night file to use instead of the default (schedule.DEF_ALLNIGHT: '
                                       'data/allnight_official.json if present)')
    ap.add_argument('--night-extra-stations', help=NP.HELP + ' (default: those the policy file enables)')
    args = ap.parse_args()
    G['allnight_path'] = args.allnight
    G['xs_override'] = NP.parse_override(args.night_extra_stations)
    init()
    R = G['route']
    rng = random.Random(args.seed)
    bad = 0

    # A: 10 random sub-routes
    jobs = []
    for k in range(10):
        n = rng.randint(40, 120)
        i = rng.randint(0, len(R) - n)
        sub = R[i:i + n]
        rev = rng.random() < 0.5
        if rev:
            sub = sub[::-1]
        start = rng.randint(4 * 60, 23 * 60)
        jobs.append((f'A{k + 1} idx {i}+{n} {"rev" if rev else "fwd"} {sub[0]}→{sub[-1]} start {hm(start)}',
                     dict(stations=sub, start=start)))
    bad += run_all('A random sub-routes (default rules, night file)', jobs, args.jobs)

    # B: full route
    jobs = []
    for rev in (False, True):
        st = R[::-1] if rev else R
        for an in (True, False):
            for start in (240, 330, 420, 583 if not rev else 464, 720):
                jobs.append((f'B full {"rev" if rev else "fwd"} {"allnight" if an else "no-allnight"} start {hm(start)}',
                             dict(stations=st, start=start, allnight=an)))
    bad += run_all('B full champion route', jobs, args.jobs)

    # C: stress
    jobs = []
    for k in range(args.stress):
        n = rng.randint(15, 140)
        i = rng.randint(0, len(R) - n)
        sub = R[i:i + n]
        if rng.random() < 0.5:
            sub = sub[::-1]
        Ws = rng.randint(8 * 60, 27 * 60)
        We = Ws + rng.randint(20, 6 * 60)
        p = rng.choice([0.0, 0.1, 0.3, 0.6])
        A = {s for s in sub if rng.random() < p}
        start = rng.randint(4 * 60, 30 * 60)
        lb = None if rng.random() < 0.6 else start + rng.randint(0, 120)
        jobs.append((f'C{k + 1} idx {i}+{n} {sub[0]}→{sub[-1]} start {hm(start)} W {hm(Ws)}-{hm(We)} |A|={len(A)}',
                     dict(stations=sub, start=start, allnight=rng.random() < 0.5, Ws=Ws, We=We, A=A,
                          scale=rng.choice([1.0, 1.0, 1.5, 2.0, 0.25]), ltd=rng.random() < 0.3, lb=lb)))
    bad += run_all('C stress (random W, all-night sets, scales, latest-board, ltd-exp)', jobs, args.jobs)

    # D: whole options window
    if not args.skip_profile:
        jobs = []
        for rev in (False, True):
            st = R[::-1] if rev else R
            rt = S.Route(st, G['snet'], 'x', False)
            H = S.Hops(rt, [(G['srecs'], 0, 'day0')], False)
            starts = sorted({H.dep[h] for h in H.by_from[0] if 240 <= H.dep[h] <= 960})
            for an in (True, False):
                for s in starts:
                    jobs.append((f'D {"rev" if rev else "fwd"} {"allnight" if an else "no-allnight"} boarding {hm(s)}',
                                 dict(stations=st, start=s, allnight=an, lb=960, replay=True)))
        bad += run_all('D every boarding departure 04:00-16:00, both directions, both all-night settings', jobs, args.jobs)
        jobs = [(n.replace('D ', 'D2 ') + ' transfer x2', dict(kw, scale=2.0)) for n, kw in jobs if kw['allnight']]
        bad += run_all('D2 the same with all minimum transfer times doubled (robust x2 column)', jobs, args.jobs)

    bad += night_routes(args.jobs, rng)
    bad += special_routes(args.jobs)

    missed = mutation_tests()
    print(f'\nRESULT: {bad} differing case(s), {missed} undetected mutation(s)')
    return 1 if bad or missed else 0


if __name__ == '__main__':
    sys.exit(main())
