#!/usr/bin/env python3
"""Build the timetable database from mini-tokyo-3d (MIT; derived from ODPT data, 2026-03-14 revision).

Reads  data/raw/mini-tokyo-3d/{stations.json, railways.json, train-timetables/jreast-*.json}
Writes data/parquet/tt_station_map.parquet, tt_trains.parquet, tt_stops.parquet
       data/timetable_report.md (validation / coverage / feasibility report, also printed)
Run:   .venv/bin/python -I src/build_timetable.py [route.json]   (default: out/routes/mf001.json, written by
       src/pipeline.py; the route is used only for the per-leg table of the report, the parquets do not depend on it)

Times are minutes since service-day 00:00, non-decreasing along each train record
(a first-stop time < 03:30 means the train belongs to the previous service day: +1440;
afterwards every backwards clock jump of > 12 h adds another 1440).

Service suspensions (data/service_suspensions.json, hand-made, with sources): sections without any train on the
target dates although the open data still lists trains there.  Applied to BOTH calendars before writing: every
call at a suspended station is removed; a record left with < 2 calls is dropped (with its stops), a record that
loses calls at one end is truncated there (new last stop: dep := arr, dest_ids := that station; new first stop:
arr := dep, origin_ids := that station; seq renumbered from 0; n_stops / first_dep_min / last_arr_min updated;
next / prev links to a dropped record or across a cut end are removed).  A cut in the middle of a record is an
error.  The table's 'expected' block (dropped / truncated numbers, boundary times, removed stop rows) is checked
and the build fails on any difference.  Since 2026-12-10 (found in the cross-validation against another enthusiast's
independent project; sources in data/service_suspensions.json): 久留里線 久留里–上総亀山
(no train 2026-09-22 .. 2027-03-31, bus / taxi replacement not modelled): 6 numbers dropped and 11 truncated at
久留里, in each calendar (12 records dropped, 22 truncated), 114 stop rows removed; tt_trains 19884 -> 19872,
tt_stops 306558 -> 306444.  The removal is reported at the top of data/timetable_report.md.
"""
import glob, heapq, json, os, re, sys, unicodedata
from collections import Counter, defaultdict

import duckdb
import pyarrow as pa

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PQ = os.path.join(ROOT, 'data/parquet')
RAW = os.path.join(ROOT, 'data/raw/mini-tokyo-3d')
ROUTE = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'out/routes/mf001.json')
REPORT = os.path.join(ROOT, 'data/timetable_report.md')
SUSPENSIONS = os.path.join(ROOT, 'data/service_suspensions.json')
SH = 'SaturdayHoliday'
DAY_START = 210  # 03:30
LTD = 'JR-East.LimitedExpress'


def norm(s):
    s = unicodedata.normalize('NFKC', s)
    return s.replace('ヶ', 'ケ').replace('ヵ', 'カ').replace('ッ', 'ツ').strip()


def strip_suffix(sid):
    s = norm(sid)
    s = re.sub(r'^\([^()]*\)', '', s)   # leading "(臨)"
    s = re.sub(r'\([^()]*\)$', '', s)   # trailing "(横)", "(臨)"
    return s


# explicit aliases: mini-tokyo name (normalised) -> our sid (for anything the generic rule misses)
ALIAS = {'四ッ谷': '四ツ谷', '市ヶ谷': '市ケ谷', '成田空港': '成田空港', '空港第２ビル': '空港第2ビル',
         '鹿島サッカースタジアム': '鹿島サッカースタジアム（臨）', '偕楽園': '(臨)偕楽園'}


def hm(m):
    if m is None:
        return '-'
    return f'{m // 60:02d}:{m % 60:02d}'


def apply_suspensions(trains, stops, path=SUSPENSIONS):
    """remove the calls at suspended stations (see the module docstring); -> (trains, stops, report lines)"""
    if not os.path.exists(path):
        return trains, stops, ['service suspensions: none (no data/service_suspensions.json)']
    cfg = json.load(open(path, encoding='utf-8'))
    lines = []
    by_train = defaultdict(list)
    for r in stops:
        by_train[r[0]].append(r)
    tinfo = {t['train_id']: t for t in trains}
    dropped, new_stops = set(), {}
    for sus in cfg['suspensions']:
        bad = set(sus['suspended_station_ids'])
        exp = sus['expected']
        got = {'dropped': defaultdict(set), 'end': defaultdict(set), 'start': defaultdict(set)}
        removed_rows = 0
        for t in trains:
            if t['railway'] != sus['railway']:
                continue
            rs = by_train[t['train_id']]
            keep = [i for i, r in enumerate(rs) if r[2] not in bad]
            if len(keep) == len(rs):
                continue
            removed_rows += len(rs) - len(keep)
            if len(keep) < 2:
                dropped.add(t['train_id'])
                removed_rows += len(keep)
                got['dropped'][t['number']].add(t['calendar'])
                continue
            if keep != list(range(keep[0], keep[-1] + 1)):
                raise SystemExit(f'suspension {sus["id"]}: {t["train_id"]} would be cut in the middle')
            rs2 = [list(r) for r in rs[keep[0]:keep[-1] + 1]]
            if keep[-1] < len(rs) - 1:                  # truncated at the end
                rs2[-1][5] = rs2[-1][4]
                t['dest_ids'] = [rs2[-1][2]]
                t['next_ids'] = None
                got['end'][(t['number'], rs2[-1][4])].add(t['calendar'])
            if keep[0] > 0:                             # truncated at the start
                rs2[0][4] = rs2[0][5]
                t['origin_ids'] = [rs2[0][2]]
                t['prev_ids'] = None
                got['start'][(t['number'], rs2[0][5])].add(t['calendar'])
            for k, r in enumerate(rs2):
                r[1] = k
            new_stops[t['train_id']] = [tuple(r) for r in rs2]
            t['n_stops'] = len(rs2)
            t['first_dep_min'], t['last_arr_min'] = rs2[0][5], rs2[-1][4]
        cals = {t['calendar'] for t in trains if t['railway'] == sus['railway']}
        want_drop = {n: cals for n in exp['dropped_numbers']}
        want_end = {(n, v): cals for n, v in exp['truncated_end_numbers'].items()}
        want_start = {(n, v): cals for n, v in exp['truncated_start_numbers'].items()}
        nst = {len(new_stops[t]) for t in new_stops if tinfo[t]['railway'] == sus['railway']}
        errs = []
        if dict(got['dropped']) != want_drop:
            errs.append(f'dropped {dict(got["dropped"])} != expected {want_drop}')
        if dict(got['end']) != want_end:
            errs.append(f'truncated at the end {dict(got["end"])} != expected {want_end}')
        if dict(got['start']) != want_start:
            errs.append(f'truncated at the start {dict(got["start"])} != expected {want_start}')
        if nst != {exp['truncated_n_stops']}:
            errs.append(f'n_stops of truncated records {nst} != {exp["truncated_n_stops"]}')
        if removed_rows != exp['stop_rows_removed_total']:
            errs.append(f'stop rows removed {removed_rows} != {exp["stop_rows_removed_total"]}')
        if errs:
            raise SystemExit(f'suspension {sus["id"]}: ' + '; '.join(errs))
        lines.append(f'service suspension {sus["id"]} ({sus["section"]}, {sus["period"]["from"]}..{sus["period"]["to"]}): '
                     f'{len(got["dropped"])} numbers dropped ({sum(len(v) for v in got["dropped"].values())} records), '
                     f'{len(got["end"]) + len(got["start"])} truncated at {sus["boundary_station_id"].split(".")[-1]} '
                     f'({sum(len(v) for v in got["end"].values()) + sum(len(v) for v in got["start"].values())} records), '
                     f'{removed_rows} stop rows removed; calendars {sorted(cals)} (expected block: OK)')
    # links to dropped records
    for t in trains:
        for k in ('next_ids', 'prev_ids'):
            if t[k] and any(x in dropped for x in t[k]):
                t[k] = [x for x in t[k] if x not in dropped] or None
                lines.append(f'  link to a dropped record removed from {t["train_id"]}.{k}')
    trains = [t for t in trains if t['train_id'] not in dropped]
    out = [r for r in stops if r[0] not in dropped and r[0] not in new_stops]
    for rs in new_stops.values():
        out.extend(rs)
    left = sum(1 for r in out for sus in cfg['suspensions'] if r[2] in sus['suspended_station_ids'])
    if left:
        raise SystemExit(f'service suspensions: {left} calls at suspended stations remain')
    return trains, out, lines


def main():
    # inputs: stop with a message that says what is missing and where it comes from
    need = [(os.path.join(RAW, 'stations.json'), 'mini-tokyo-3d download (data/raw/mini-tokyo-3d/, see README)'),
            (os.path.join(RAW, 'railways.json'), 'mini-tokyo-3d download (data/raw/mini-tokyo-3d/, see README)'),
            (os.path.join(PQ, 'tokyo_stations.parquet'), 'run src/build_data.py first'),
            (os.path.join(PQ, 'tokyo_segments.parquet'), 'run src/build_data.py first'),
            (os.path.join(PQ, 'station_coords.parquet'), 'run src/build_coords.py first'),
            (ROUTE, 'route file: run src/pipeline.py all first (writes out/routes/mf001.json), or give one')]
    miss = [(f, why) for f, why in need if not os.path.exists(f)]
    if not glob.glob(os.path.join(RAW, 'train-timetables', 'jreast-*.json')):
        miss.append((os.path.join(RAW, 'train-timetables', 'jreast-*.json'), 'mini-tokyo-3d download'))
    if miss:
        raise SystemExit('build_timetable: missing input(s):\n' +
                         '\n'.join(f'  {os.path.relpath(f, ROOT)}: {why}' for f, why in miss))
    con = duckdb.connect()
    out = []

    def P(*a):
        s = ' '.join(str(x) for x in a)
        print(s)
        out.append(s)

    # ---------------- our network ----------------
    our = [r[0] for r in con.execute(f"select sid from '{PQ}/tokyo_stations.parquet'").fetchall()]
    ourset = set(our)
    segs = con.execute(f"select a, b, km, line from '{PQ}/tokyo_segments.parquet'").fetchall()
    key2sid = defaultdict(list)
    for s in our:
        key2sid[strip_suffix(s)].append(s)
    clash = {k: v for k, v in key2sid.items() if len(v) > 1}
    coords = {r[0]: (r[1], r[2]) for r in con.execute(
        f"select sid, lng, lat from '{PQ}/station_coords.parquet'").fetchall()}

    # ---------------- stations ----------------
    stations = json.load(open(os.path.join(RAW, 'stations.json'), encoding='utf-8'))
    smap = {}   # station_id -> (railway, name, sid, lon, lat)
    for st in stations:
        if not st['id'].startswith('JR-East.'):
            continue
        name = st['title']['ja']
        k = norm(name)
        sid = None
        if name in ALIAS and ALIAS[name] in ourset:
            sid = ALIAS[name]
        elif k in ALIAS and ALIAS[k] in ourset:
            sid = ALIAS[k]
        elif len(key2sid.get(k, [])) == 1:
            sid = key2sid[k][0]
        lon, lat = (st.get('coord') or [None, None])[:2]
        smap[st['id']] = (st.get('railway') or '.'.join(st['id'].split('.')[:2]), name, sid, lon, lat)

    # ---------------- trains ----------------
    trains, stops = [], []
    n_fix = 0
    decreasing = []
    files = sorted(glob.glob(os.path.join(RAW, 'train-timetables', 'jreast-*.json')))
    for f in files:
        for t in json.load(open(f, encoding='utf-8')):
            p = t['id'].split('.')
            cal = p[3]
            part = p[4] if len(p) > 4 else None
            tt = t['tt']
            first = None
            for s in tt:
                first = s.get('d') or s.get('a')
                if first:
                    break
            h, m = map(int, first.split(':'))
            off = 1440 if h * 60 + m < DAY_START else 0
            fixed = off > 0
            prev = None
            recs = []
            for i, s in enumerate(tt):
                vals = {}
                for k in ('a', 'd'):
                    if s.get(k):
                        h, m = map(int, s[k].split(':'))
                        v = h * 60 + m + off
                        if prev is not None and v < prev and prev - v > 720:
                            off += 1440
                            v += 1440
                            fixed = True
                        vals[k] = v
                        prev = v
                a = vals.get('a', vals.get('d'))
                d = vals.get('d', vals.get('a'))
                recs.append((t['id'], i, s['s'], smap.get(s['s'], (None, None, None))[2], a, d))
            seq = [x for r in recs for x in (r[4], r[5]) if x is not None]
            if any(y < x for x, y in zip(seq, seq[1:])):
                decreasing.append(t['id'])
            n_fix += fixed
            stops.extend(recs)
            nm = t.get('nm')
            name_ja = ' / '.join(x.get('ja', '') for x in nm) if isinstance(nm, list) else None
            trains.append(dict(
                train_id=t['id'], base_id=t.get('t'), railway=t['r'], number=t.get('n'), type=t.get('y'),
                direction=t.get('d'), calendar=cal, part=part, origin_ids=t.get('os'), dest_ids=t.get('ds'),
                prev_ids=t.get('pt'), next_ids=t.get('nt'), name_ja=name_ja, n_stops=len(tt),
                first_dep_min=recs[0][5], last_arr_min=recs[-1][4]))

    n_raw_trains, n_raw_stops = len(trains), len(stops)
    trains, stops, sus_lines = apply_suspensions(trains, stops)

    # ---------------- write parquet ----------------
    st_tab = pa.table({
        'station_id': list(smap), 'railway': [v[0] for v in smap.values()],
        'name_ja': [v[1] for v in smap.values()], 'sid': [v[2] for v in smap.values()],
        'lon': [v[3] for v in smap.values()], 'lat': [v[4] for v in smap.values()]})
    lst = pa.list_(pa.string())
    tr_schema = pa.schema([('train_id', pa.string()), ('base_id', pa.string()), ('railway', pa.string()),
                           ('number', pa.string()), ('type', pa.string()), ('direction', pa.string()),
                           ('calendar', pa.string()), ('part', pa.string()), ('origin_ids', lst),
                           ('dest_ids', lst), ('prev_ids', lst), ('next_ids', lst), ('name_ja', pa.string()),
                           ('n_stops', pa.int32()), ('first_dep_min', pa.int32()), ('last_arr_min', pa.int32())])
    tr_tab = pa.Table.from_pylist(trains, schema=tr_schema)
    sp_tab = pa.table({
        'train_id': pa.array([r[0] for r in stops], pa.string()),
        'seq': pa.array([r[1] for r in stops], pa.int32()),
        'station_id': pa.array([r[2] for r in stops], pa.string()),
        'sid': pa.array([r[3] for r in stops], pa.string()),
        'arr_min': pa.array([r[4] for r in stops], pa.int32()),
        'dep_min': pa.array([r[5] for r in stops], pa.int32())})
    con.register('st_tab', st_tab)
    con.register('tr_tab', tr_tab)
    con.register('sp_tab', sp_tab)
    con.execute(f"copy (select * from st_tab order by railway, station_id) to '{PQ}/tt_station_map.parquet' (format parquet)")
    con.execute(f"copy (select * from tr_tab order by railway, calendar, train_id) to '{PQ}/tt_trains.parquet' (format parquet)")
    con.execute(f"copy (select * from sp_tab order by train_id, seq) to '{PQ}/tt_stops.parquet' (format parquet)")

    # ================= report =================
    P('# Timetable database report (mini-tokyo-3d, JR East, 2026-03-14 revision)')
    P()
    P(f'files: {len(files)}, train records: {len(trains)}, stop rows: {len(stops)}, JR-East station ids: {len(smap)}')
    P(f'(open data before data/service_suspensions.json: {n_raw_trains} train records, {n_raw_stops} stop rows)')
    for s in sus_lines:
        P(s)
    mapped = [k for k, v in smap.items() if v[2]]
    P(f'station ids mapped to our sid: {len(mapped)} ({len({smap[k][2] for k in mapped})} distinct sids of {len(our)}); '
      f'unmapped (outside area): {len(smap) - len(mapped)}')
    unm = sorted({v[1] for v in smap.values() if not v[2]})
    P('unmapped names:', ' '.join(unm))
    if clash:
        P('WARNING ambiguous base names in our sids:', clash)
    far = []
    for k, v in smap.items():
        if v[2] and v[2] in coords and v[3] is not None and coords[v[2]][0] is not None:
            dx = (v[3] - coords[v[2]][0]) * 91.0
            dy = (v[4] - coords[v[2]][1]) * 111.0
            if (dx * dx + dy * dy) ** .5 > 2.0:
                far.append((k, v[2], round((dx * dx + dy * dy) ** .5, 1)))
    P(f'mapping coordinate check (>2 km from our coords): {far if far else "none"}')
    P()

    # ---- 1 ----
    P('## 1. Train records per railway x calendar')
    P()
    rows = con.execute("""select railway, count(*) filter (where calendar='Weekday') wd,
        count(*) filter (where calendar='SaturdayHoliday') sh, count(*) filter (where part is not null) parts,
        count(*) filter (where type='JR-East.LimitedExpress') ltd
        from tr_tab group by 1 order by 1""").fetchall()
    P('| railway | Weekday | SaturdayHoliday | split parts | ltd-exp |')
    P('|---|---:|---:|---:|---:|')
    for r in rows:
        P(f'| {r[0].removeprefix("JR-East.")} | {r[1]} | {r[2]} | {r[3]} | {r[4]} |')
    P()
    P(f'trains needing +1440 (start before 03:30 or wrap past midnight): {n_fix}')
    P(f'trains with decreasing times after normalisation: {len(decreasing)} {decreasing[:20]}')
    tot = con.execute("select count(*) filter (where calendar='Weekday'), count(*) filter (where calendar='SaturdayHoliday') from tr_tab").fetchone()
    P(f'totals: Weekday {tot[0]}, SaturdayHoliday {tot[1]}')
    P()

    # ---- SaturdayHoliday hops ----
    sh_ids = {t['train_id'] for t in trains if t['calendar'] == SH}
    by_train = defaultdict(list)
    for r in stops:
        if r[0] in sh_ids:
            by_train[r[0]].append(r)
    served = set()
    hops = Counter()
    for tid, rs in by_train.items():
        for r in rs:
            if r[3]:
                served.add(r[3])
        for x, y in zip(rs, rs[1:]):
            if x[3] and y[3] and x[3] != y[3]:
                hops[(x[3], y[3])] += 1

    # ---- 2 ----
    P('## 2. Our stations with no SaturdayHoliday stop')
    P()
    line_st = defaultdict(set)
    for a, b, km, line in segs:
        line_st[line].add(a)
        line_st[line].add(b)
    unserved = ourset - served
    P(f'{len(unserved)} of {len(our)} stations unserved.')
    P()
    for line in sorted(line_st, key=lambda l: -len(line_st[l] & unserved)):
        u = line_st[line] & unserved
        if u:
            P(f'- {line} ({len(u)}/{len(line_st[line])}): {" ".join(sorted(u))}')
    P()

    # ---- 3 ----
    P('## 3. Segment coverage (SaturdayHoliday)')
    P()
    adj = defaultdict(list)
    segset = set()
    for a, b, km, line in segs:
        adj[a].append((b, km))
        adj[b].append((a, km))
        segset.add((a, b))
        segset.add((b, a))

    def sp(x, y, cap=80.0):
        dist, prev = {x: 0.0}, {}
        pq = [(0.0, x)]
        while pq:
            d, u = heapq.heappop(pq)
            if u == y:
                break
            if d > dist.get(u, 1e18) or d > cap:
                continue
            for v, w in adj[u]:
                nd = d + w
                if nd < dist.get(v, 1e18):
                    dist[v], prev[v] = nd, u
                    heapq.heappush(pq, (nd, v))
        if y not in prev:
            return None
        path = [y]
        while path[-1] != x:
            path.append(prev[path[-1]])
        return path[::-1]

    passed = set()
    nonadj = Counter()
    for (x, y), n in hops.items():
        if (x, y) in segset:
            continue
        nonadj[(x, y)] += n
        p = sp(x, y)
        if p:
            for u, v in zip(p, p[1:]):
                passed.add((u, v))
    unc_both, unc_one, pass_only = [], [], []
    for a, b, km, line in segs:
        f, r = hops[(a, b)] > 0, hops[(b, a)] > 0
        if f and r:
            continue
        pf, pr = (a, b) in passed, (b, a) in passed
        if not f and not r:
            if pf or pr:
                pass_only.append((line, a, b, pf, pr))
            else:
                unc_both.append((line, a, b))
        else:
            unc_one.append((line, a, b, 'a->b' if f else 'b->a only', (b, a) in passed if f else pf))
    covered = len(segs) - len(unc_both) - len(unc_one) - len(pass_only)
    P(f'{covered} of {len(segs)} segments have stopping service a->b and b->a.')
    P()
    P(f'### 3a. Segments with no stopping service in either direction, not passed by any non-stop hop ({len(unc_both)})')
    for line in sorted({u[0] for u in unc_both}):
        ss = [f'{a}-{b}' for l, a, b in unc_both if l == line]
        P(f'- {line} ({len(ss)}): {", ".join(ss)}')
    P()
    P(f'### 3b. Rapid/through-only gaps: no consecutive-stop service, only passed inside a longer non-stop hop ({len(pass_only)})')
    for l, a, b, pf, pr in pass_only:
        P(f'- {l}: {a}-{b} (passed a->b: {pf}, b->a: {pr})')
    P()
    P(f'### 3c. One-direction-only stopping service ({len(unc_one)})')
    for l, a, b, d, pz in unc_one:
        P(f'- {l}: {a}-{b} stopping {d}; other direction passed non-stop: {pz}')
    P()
    P(f'(non-adjacent stop-to-stop hops in SaturdayHoliday data: {len(nonadj)} distinct pairs, path inferred by shortest km)')
    P()

    # ---- 4: physical-train chains ----
    P('## 4. Junction-leg feasibility (SaturdayHoliday, direct trains incl. through-running via nt links)')
    P()
    tinfo = {t['train_id']: t for t in trains if t['calendar'] == SH}
    nxt = {tid: [n for n in (t['next_ids'] or []) if n in tinfo] for tid, t in tinfo.items()}
    has_prev = {n for v in nxt.values() for n in v}
    chains = []

    def walk(tid, acc, depth=0):
        acc = acc + [tid]
        if not nxt[tid] or depth > 10:
            chains.append(acc)
            return
        for n in nxt[tid]:
            if n not in acc:
                walk(n, acc, depth + 1)
            else:
                chains.append(acc)
    for tid in tinfo:
        if tid not in has_prev:
            walk(tid, [])
    covered_ids = {t for c in chains for t in c}
    for tid in tinfo:   # pure cycles (should not exist)
        if tid not in covered_ids:
            chains.append([tid])
    paths = []   # list of [(sid, arr, dep, train_id)]
    for c in chains:
        seq = []
        for tid in c:
            for r in by_train[tid]:
                if seq and seq[-1][0] == r[3] and r[3] is not None and seq[-1][3] != tid:
                    seq[-1] = (r[3], seq[-1][1], r[5], seq[-1][3])
                else:
                    seq.append((r[3], r[4], r[5], tid))
        paths.append(seq)
    P(f'SaturdayHoliday records: {len(tinfo)}, physical chains: {len(paths)}')
    P()

    route = json.load(open(ROUTE, encoding='utf-8'))
    rst = route['stations']
    pos = {s: i for i, s in enumerate(rst)}
    idx = defaultdict(list)   # sid -> [(path_index, position)]
    for pi, seq in enumerate(paths):
        for k, x in enumerate(seq):
            if x[0]:
                idx[x[0]].append((pi, k))

    spcache = {}

    def hop_on_route(x, y):
        """consecutive stops x->y follow the route's own station sequence (not a parallel line)"""
        i, j = pos[x], pos[y]
        if abs(i - j) == 1:
            return True
        if (x, y) not in spcache:
            spcache[(x, y)] = sp(x, y, cap=200.0)
        want = rst[i:j + 1] if i < j else rst[j:i + 1][::-1]
        return spcache[(x, y)] == want

    def legtrains(frm, to, allowed, check_route=True):
        res = {}
        for pi, k in idx[frm]:
            seq = paths[pi]
            last = frm
            for j in range(k + 1, len(seq)):
                s = seq[j][0]
                if s is None or s not in allowed or s == frm:
                    break
                if check_route and not hop_on_route(last, s):
                    break
                if s == to:
                    key = (seq[k][3], seq[k][2])
                    if key not in res:
                        res[key] = (seq[k][2], seq[j][1], tinfo[seq[k][3]]['type'], seq[k][3])
                    break
                last = s
        return sorted(res.values())

    def greedy_chain(frm, to):
        """for legs without a direct train: farthest-reach split points along the route leg"""
        i, j = pos[frm], pos[to]
        leg = rst[i:j + 1] if i < j else rst[j:i + 1][::-1]
        allowed = set(leg)
        out, cur = [], 0
        while cur < len(leg) - 1:
            best = None
            for nx in range(len(leg) - 1, cur, -1):
                ts = legtrains(leg[cur], leg[nx], allowed)
                if ts:
                    best = (nx, len(ts))
                    break
            if not best:
                out.append(f'{leg[cur]} -(none)-> {leg[cur + 1]}')
                cur += 1
                continue
            out.append(f'{leg[cur]} -({best[1]})-> {leg[best[0]]}')
            cur = best[0]
        return ' ; '.join(out)

    legs = route['junction_legs']
    table = []
    zero = []
    table.append(f'route {route.get("id")} {route["a"]}->{route["b"]} total10={route.get("total10")} legs={len(legs)}')
    table.append('n = trains/day running frm..to directly (stopping at both; every stop-to-stop hop follows the route leg itself, so parallel-line expresses are excluded); '
                 '(L) = of which limited express; times = first/last dep from frm (arr at to); hh>=24 = after midnight')
    table.append('')
    table.append('| # | frm -> to | km | lines | fwd n (L) | fwd first | fwd last | rev n (L) | rev first | rev last |')
    table.append('|---:|---|---:|---|---:|---|---|---:|---|---|')
    for li, lg in enumerate(legs):
        frm, to = lg['frm'], lg['to']
        i, j = pos.get(frm), pos.get(to)
        allowed = set(rst[min(i, j):max(i, j) + 1]) if i is not None and j is not None else set()
        cells = []
        for a, b in ((frm, to), (to, frm)):
            ts = legtrains(a, b, allowed)
            nl = sum(1 for t in ts if t[2] == LTD)
            if ts:
                cells += [f'{len(ts)} ({nl})', f'{hm(ts[0][0])} ({hm(ts[0][1])})', f'{hm(ts[-1][0])} ({hm(ts[-1][1])})']
            else:
                cells += ['**0**', '-', '-']
        table.append(f'| {li + 1} | {frm} -> {to} | {lg["km10"] / 10:.1f} | {"/".join(lg["lines"])} | ' + ' | '.join(cells) + ' |')
        if '**0**' in cells:
            zero.append((li + 1, frm, to))
    table.append('')
    for li, frm, to in zero:
        table.append(f'- leg {li} has no direct train; split points (trains/day): fwd {greedy_chain(frm, to)} || rev {greedy_chain(to, frm)}')
    for line in table:
        P(line)
    P()

    # ---- 5 ----
    P('## 5. Spot checks (SaturdayHoliday)')
    P()
    for rw in ('JR-East.Yamanote',):
        r = con.execute("select direction, count(*), min(first_dep_min), max(first_dep_min) from tr_tab "
                        "where railway=? and calendar=? group by 1 order by 1", [rw, SH]).fetchall()
        P(f'- {rw}: ' + '; '.join(f'{d}: {n} trains, first {hm(a)}, last start {hm(b)}' for d, n, a, b in r))
    for a, b in (('小山', '高崎'), ('高崎', '小山'), ('小山', '新前橋')):
        ts = legtrains(a, b, set(ourset), check_route=False)
        hours = Counter(t[0] // 60 for t in ts)
        P(f'- {a}->{b} direct: {len(ts)} trains, first {hm(ts[0][0]) if ts else "-"}, last {hm(ts[-1][0]) if ts else "-"}; '
          f'per hour: {dict(sorted(hours.items()))}')
    r = con.execute("select railway, min(first_dep_min), max(last_arr_min), count(*) from tr_tab where calendar=? "
                    "group by 1 order by 2", [SH]).fetchall()
    P('- first departure / last arrival per railway:')
    for rw, a, b, n in r:
        P(f'  - {rw.removeprefix("JR-East.")}: first dep {hm(a)}, last arr {hm(b)} ({n} records)')
    P()

    with open(REPORT, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(out) + '\n')


if __name__ == '__main__':
    main()
