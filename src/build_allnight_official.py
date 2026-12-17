#!/usr/bin/env python3
"""Convert JR East's OFFICIAL New-Year timetable events (December 2026 timetable, 12/31 ~19:00 -> 1/1 ~09:00)
into the night-train file read by src/schedule.py and tests/validate_itinerary.py, and cross-check the regular
trains of the official tables against the open (mini-tokyo-3d / ODPT) SaturdayHoliday timetable.

Reads  data/raw/jreast_night/night_events.csv   (local input, not in the repository: JR East's official New-Year
                                                    night timetable pages of December 2026, 12/31 ~19:00 -> 1/1
                                                    ~09:00, one row per train x station x 着/発; header
                                                    tbl,tbl_title,col,train_no,train_name,op_note,special,phase,seq,
                                                    station,ad,kind,abs_min,hhmm,dt,origin_note,dest_note: table id and
                                                    title, column, train number and name, operation note, special
                                                    train flag, phase, stop sequence, station, 着/発, kind of cell,
                                                    absolute minute, HHMM, date-time, origin / destination notes)
       data/parquet/tt_trains.parquet, tt_stops.parquet, tt_station_map.parquet, tokyo_stations.parquet
       data/raw/jreast_day/dated_notes.json        (JR's date-specific notes for the WHOLE of 12/31 and 1/1; made by
                                                    src/build_dated_input.py from the cached official pages listed in
                                                    data/jreast_day_urls.txt)
Writes data/allnight_official.json
Run:   .venv/bin/python -I src/build_allnight_official.py [--out PATH] [--csv PATH] [--quiet]
                                                          [--dated-notes PATH | --no-dated-notes]
                                                          [--no-train-page-links]

Whole-day notes (since 2026-12-10; input data/raw/jreast_day/dated_notes.json made by src/build_dated_input.py from
the pages of data/jreast_day_urls.txt; applied by src/build_dated_notes.py at the end of this build unless
--no-dated-notes): JR's 時変 / 臨停 time changes outside the night window become further
'replacements', the trains JR does not run on a day further 'cancellations', the dated extra trains missing from
the open data (3 京葉線 普通 9061E / 9960E / 9060E on 12/31 and the limited expresses) further 'trains', and the 12
山手線 regular -> 9xxxG night trains of 12/31 that are one train at 大崎 are linked by next / prev.  Added records
carry a 'dated' field; the 'dated_notes' block lists what was applied and what was skipped (incl. the entries the
night-window build below already applies, which are not applied twice); counts gain dated_* keys.  The night-window
part (everything below) is unchanged: with --no-dated-notes the file is the night-window file as built before
(on the 2026-12-10 tt data it differs from the earlier file only in 'crosscheck': the 久留里線 suspension of
build_timetable.py makes 2949D / 2952D 'number not in the open data').

Through links from JR's train pages (since 2026-12-11, last step, unless --no-train-page-links; train_page_links()):
the 山手線 line tables print a night loop train as one column per number, each starting and ending at 大崎 and without
an origin / dest note, so trains such as 9361G -> 9461G (大崎 24:53 / 24:57) came out as two unlinked records and the
model forced a change of trains at 大崎.  JR's cached train pages (data/raw/jreast_day, urls.tsv) show them as one
train; every pair a cached page shows (both records in the night file, page runs that day, 着 / 発 at the change
station equal to the records' end / start) is linked by next / prev.  On the 2026-12-10 data: 7 links added, all
山手線 at 大崎 on 12/31 (9361G->9461G, 9305G->9105G, 9414G->9114G, 9423G->9123G, 9407G->9107G, 9400G->9100G,
9427G->9127G); the 26 pairs already linked by the steps above are re-derived (consistency check).  2026-12-11
(second round): 42 more JR train pages cached, found through 15 station pages (the 大崎 山手線 night trains' own
pages and the own pages of the first train of every night record that ends where another night record leaves within
10 min): 23 links, all 山手線 at 大崎 on 12/31 (the 7 above + 9466G->9166G, 9401G->9101G, 9421G->9121G, 9460G->9260G, 9461G->9261G, 9125G->9225G,
9114G->9214G, 9123G->9223G, 9166G->9266G, 9101G->9201G, 9260G->9360G, 9261G->8361G, 9214G->9314G, 9223G->9323G,
9266G->9366G, 9201G->9301G); the other 44 of the 60 such candidates are contradicted by the first train's own
page (it ends there, or goes on under another number).  The second record is found at exactly (page 発 - page 着) after the first
record ends, so 9201G -> 9301G (大崎 27:58 / 27:59, both '◆ 12月31日運転') links although 9301G's first departure
(03:59 on 1/1) is past the 03:30 service-day line of the open data.  counts gain
through_links_added_from_jr_train_pages; block 'train_page_links' lists added / already linked / one-side pairs.
Pairs between a night record and a REGULAR record (e.g. 1/1 403G -> 503G at 大崎) are linked earlier, by
src/build_dated_notes.py step (g) (src/boundary_links.py: the regular side and its chain are copied into the night
file); this step then lists them as already linked.  What stays in the one-side list (2026-12-17) are pairs whose
other number is not in our data (踊り子 8077M / 8078M, きぬがわ 5111M / 5112M), portions named by a split-train
page (成田エクスプレス 2030M / 2230M), and matches at a stop other than the real change station (e.g. 9342M ->
9403M at 成田, 9042M -> 9044M at 錦糸町, 2213M -> 2013M at 渋谷: linked where they change, at 新宿 / 千葉 / 東京);
none of them is a missing link (checked on 2026-12-17).

JR's arrivals (since 2026-12-17, very last step, unless --no-jr-arrivals; src/jr_arrivals.py): every night record is
matched to the column of its number on the cached JR train page of its own day (run calendar 'ok', every printed 発
equal to the record's departure at its stops, the record's last stop excepted); where that column prints an earlier
着 at a stop k >= 1 (previous departure <= 着 < our arrival), the arrival takes it.  Departures, open-data records and
the Dated.T copies of open-data records are not changed; a row that would move an arrival at a station outside
allnight_stations inside the overnight span 24:30-29:00 (every window the project computes, and the 拝島 thresholds
inside them) stops the build.  Block 'jr_arrivals' lists the applied rows (record, stop, old / new arrival, page URL,
column, cached file), the rows only reported, and the records without a matching page; counts gain jr_arrivals_*.

Missing stops (since 2026-12-17, fourth round; just before the arrivals, unless --no-missing-stops or
--no-jr-arrivals; src/jr_arrivals.missing_stops): a stop that the record's own right-day page column prints inside
the record and the record lacks is inserted with JR's 着 / 発; a record whose railway does not serve it takes the one
railway that serves all its stops; the build stops if such a stop cannot be placed (on the 2026-12-17 cache: 浦和
26:25 of 特急犬吠初日の出3号 9342M, which moves to JR-East.ShonanShinjuku).  Block 'missing_stops'.

Page cache: the page steps read data/raw/jreast_day/urls.tsv (append-only); 'page_cache' records how many of its lines
were read and their sha256.  --cache-lines N repeats a build on the cache as it was (first N lines only).

Output schema (superset of data/allnight_trains.json):
  note, source, calendar, counts, crosscheck (regular-train check, see below)
  allnight_stations: [sid]   stations with >= 1 stop (arr or dep in [1500, 1710] = 25:00-28:30) of a
                             non-limited-express extra train AND inside one of the six officially ANNOUNCED
                             all-night sections (the stations kept open by the all-night service).  Stations that
                             only see an isolated special train outside those sections (the 青梅線 stations of the
                             快速 武蔵御嶽神社初日の出号: no train for ~110 min after the last regular train, so the
                             station cannot be assumed open) are listed in allnight_stations_outside_announced
                             and are NOT in the set, unless built with --allnight-outside-announced.
  trains: [{train_id, railway, direction, type, number, name, dest, stops:[{sid, arr, dep}], next, prev,
            dates, source_cols}]
          every EXTRA train ('◆ ... 運転' whose dates include 12月31日 or 1月1日).  Times are absolute minutes
          since 2026-12-31 00:00.  A train that runs over several mini-tokyo railways (e.g. 外房線 -> 京葉線) is
          split into one record per railway, linked by next/prev (same physical train: no transfer needed),
          exactly like the mini-tokyo through-running records.  Station sids may be null outside our network.
  replacements: [{...train record..., cancel:{number, day, railways}}]
          every '時変' train: the official (changed) times; cancel = the regular SaturdayHoliday instance it
          replaces: train number + service day (0 = 12/31, 1 = 1/1; a train whose first departure is before
          03:30 on 1/1 belongs to service day 0, the same rule as build_timetable.py) + the mini-tokyo railways
          of the regular instance (train numbers are NOT unique across railways, e.g. 2338B is both a 京浜東北
          and a 中央・総武各停 number).  Consumers drop every regular record with that number on those railways
          from that service day and add the replacement records instead.

  cancellations: [{number, day, railways, open_record, superseded_by, reason}]
          regular open-data instances that the official tables do NOT list and whose slot is taken by an
          official extra train (the late 12/31 and early 1/1 trains are renumbered 9xxx/8xxx, e.g. 2361G ->
          9361G, 461A -> 9461A).  Same cancel semantics as replacements (without a new train: the extra train is
          already in 'trains').  Two detectors: (1) reverse_check + superseded (instance expected strictly inside
          a table's per-phase window), (2) slot_twins (instance whose number no official column carries and whose
          stop-to-stop hops coincide with ONE extra train: catches the instances at the edges of / between the
          evening, night and morning phases, which (1) cannot see; the official site marks them '◆ … は運休').

Conversion rules
  * a train = one (tbl, col); 'pass' rows are dropped; consecutive 着/発 rows of one station are merged into
    arr/dep (a station with only 発 gets arr = dep, only 着 gets dep = arr).
  * the same physical train listed in several tables (through services) is merged: columns with the same
    train_no and class that share a (station, time +-1 min) are one train.
  * station name -> sid exactly as build_timetable.py maps mini-tokyo names (NFKC, ヶ/ヵ/ッ, ALIAS, suffix).
  * railway per stop-to-stop hop: the mini-tokyo railway that runs that hop in the SaturdayHoliday data,
    preferring the railways of the official table(s); fallback: a railway serving both stations.
  * type: 特急 in the train name -> JR-East.LimitedExpress (all-reserved New-Year specials included), 快速 ->
    JR-East.Rapid, else JR-East.Local.
  * an extra train that is already in the open SaturdayHoliday data with identical times on that service
    day (e.g. '◆ 12月27日までの土曜・休日と12月30・31日運転' trains) is not added twice; an extra train that
    shares number + day with a '時変' train of the same day is superseded by the 時変 times.

Cross-check (section 'crosscheck', also printed): every REGULAR train ('土休日', '全日', and the '臨停' notes
that do not apply on 12/31-1/1) is matched by train number to the SaturdayHoliday instance (service day 0 or
1 as above) and every official time is compared with the open data (着 -> arr, 発 -> dep).  The reverse
direction (open-data trains inside a table's window that the official table does not list) is reported too.
"""
import argparse, json, os, re, sys
from collections import Counter, defaultdict

import duckdb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PQ = os.path.join(ROOT, 'data/parquet')
sys.path.insert(0, os.path.join(ROOT, 'src'))
_argv, sys.argv = sys.argv, sys.argv[:1]
import build_timetable as BT  # noqa: E402  (norm / strip_suffix / ALIAS: the tt_station_map normalisation)
sys.argv = _argv

CSV = os.path.join(ROOT, 'data/raw/jreast_night/night_events.csv')
OUT = os.path.join(ROOT, 'data/allnight_official.json')
DAY_START = BT.DAY_START          # 03:30
AN_LO, AN_HI = 1500, 1710         # 25:00 - 28:30
LTD = 'JR-East.LimitedExpress'

# official table (first 3 chars of tbl) -> mini-tokyo railways, preferred first
TABLE_RAILWAYS = {
    '101': ['Tokaido', 'Ito'], '102': ['ShonanShinjuku'], '103': ['Sagami'],
    '213': ['Sobu', 'Narita', 'NaritaAirportBranch', 'SobuRapid'], '214': ['Kashima'],
    '215': ['NaritaAbikoBranch', 'Narita'], '216': ['Togane'], '217': ['Kururi'], '220': ['Sotobo'],
    '221': ['Uchibo'], '222': ['SobuRapid', 'Yokosuka'], '223': ['Chuo', 'ChuoRapid'], '236': ['Agatsuma'],
    '237': ['Ryomo'], '238': ['Takasaki', 'Joetsu'], '239': ['Utsunomiya'], '240': ['Joban'], '241': ['Nikko'],
    '242': ['Karasuyama'], '246': ['Mito'], '608': ['Yokohama'], '623': ['KeihinTohokuNegishi'],
    '624': ['Keiyo', 'KeiyoFutamataBranch', 'KeiyoKoyaBranch'], '628': ['SaikyoKawagoe', 'SotetsuDirect'],
    '630': ['Yamanote'], '641': ['JobanLocal'], '642': ['JobanRapid', 'Joban'], '652': ['Ome', 'Itsukaichi'],
    '658': ['ChuoRapid'], '659': ['ChuoSobuLocal'], '661': ['Tsurumi', 'TsurumiUmiShibauraBranch',
                                                            'TsurumiOkawaBranch'],
    '702': ['NambuBranch'], '703': ['Nambu'], '705': ['Hachiko'], '706': ['Hachiko', 'Kawagoe'],
    '708': ['Musashino', 'MusashinoKunitachiBranch', 'MusashinoNishiUrawaBranch', 'MusashinoOmiyaBranch'],
}

# the six officially announced all-night sections: (label, railway whose local train defines the stations, a, b)
#   (label, [(railway, a, b), ...]): the stations of each piece = the longest open-data train record of that
#   railway between a and b (a = None: every station of the railway)
ANNOUNCED = [('山手線 全線', [('Yamanote', None, None)]),
             ('京浜東北・根岸線 桜木町–大宮', [('KeihinTohokuNegishi', '桜木町', '大宮')]),
             ('中央・総武線各駅停車 三鷹–千葉', [('ChuoSobuLocal', '三鷹', '千葉')]),
             ('中央線快速 三鷹–高尾', [('ChuoRapid', '三鷹', '高尾')]),
             ('横須賀線 横浜–逗子', [('Yokosuka', '横浜', '逗子')]),
             ('総武本線・成田線 千葉–成田', [('Sobu', '千葉', '佐倉'), ('Narita', '佐倉', '成田')])]


def hm(m):
    return '-' if m is None else f'{m // 60:02d}:{m % 60:02d}'


def stamp(m):
    d, r = divmod(m, 1440)
    return f"{'12/31' if d == 0 else '01/0' + str(d)} {hm(r)}"


def applies(note):
    """does a ◆ / 時変 date note include 12/31 or 1/1?"""
    return '1月1日' in note or re.search(r'12月[\d・]*31日', note) is not None


def classify(note):
    if note in ('土休日', '全日') or note.startswith('臨停'):
        return 'regular'
    if note.startswith('◆'):
        return 'extra' if applies(note) else 'skip'
    if note.startswith('時変'):
        return 'replace' if applies(note) else 'regular'
    return 'unknown'


def train_type(name):
    if '特急' in (name or ''):
        return LTD
    if '快速' in (name or ''):
        return 'JR-East.Rapid'
    return 'JR-East.Local'


# ----------------------------------------------------------------------------------------------- loading
def sid_mapper(con):
    our = [r[0] for r in con.execute(f"select sid from '{PQ}/tokyo_stations.parquet'").fetchall()]
    ourset = set(our)
    key2sid = defaultdict(list)
    for s in our:
        key2sid[BT.strip_suffix(s)].append(s)
    cache = {}

    def f(name):
        if name not in cache:
            k = BT.norm(name)
            sid = None
            if name in BT.ALIAS and BT.ALIAS[name] in ourset:
                sid = BT.ALIAS[name]
            elif k in BT.ALIAS and BT.ALIAS[k] in ourset:
                sid = BT.ALIAS[k]
            elif len(key2sid.get(k, [])) == 1:
                sid = key2sid[k][0]
            cache[name] = sid
        return cache[name]
    return f


def load_columns(con, path, sidf):
    rows = con.execute(f"""select tbl, tbl_title, col, train_no, train_name, op_note, phase, seq, station, ad, kind,
                                  abs_min, origin_note, dest_note
                           from read_csv_auto('{path}', all_varchar=false) order by tbl, col, seq""").fetchall()
    cols = {}
    for tbl, title, col, no, name, note, phase, seq, st, ad, kind, t, on, dn in rows:
        c = cols.get((tbl, col))
        if c is None:
            c = cols[(tbl, col)] = {'tbl': tbl, 'title': title, 'col': int(col), 'no': no, 'name': name,
                                    'note': note, 'phase': phase, 'cls': classify(note), 'stops': [],
                                    'origin_note': on, 'dest_note': dn}
        if kind != 'time' or t is None:
            continue
        t = int(t)
        S = c['stops']
        if S and S[-1]['name'] == st and ad == '発' and S[-1]['_d'] is None:
            S[-1]['dep'], S[-1]['_d'] = t, t
            continue
        s = {'name': st, 'sid': sidf(st), 'arr': t, 'dep': t, '_a': t if ad == '着' else None,
             '_d': t if ad == '発' else None, 'tbl': tbl}
        S.append(s)
    return cols


def cluster(cols):
    """merge columns of the same train (same train_no and class, sharing a station with equal time +-1)"""
    groups = defaultdict(list)
    for k, c in cols.items():
        if c['stops']:
            groups[(c['cls'], c['no'])].append(k)
    out = []
    for (cls, no), keys in groups.items():
        par = {k: k for k in keys}

        def find(x):
            while par[x] != x:
                par[x] = par[par[x]]
                x = par[x]
            return x
        for i, a in enumerate(keys):
            for b in keys[i + 1:]:
                if any(x['name'] == y['name'] and (abs(x['arr'] - y['arr']) <= 1 or abs(x['dep'] - y['dep']) <= 1
                                                   or abs(x['arr'] - y['dep']) <= 1 or abs(x['dep'] - y['arr']) <= 1)
                       for x in cols[a]['stops'] for y in cols[b]['stops']):
                    par[find(a)] = find(b)
        comp = defaultdict(list)
        for k in keys:
            comp[find(k)].append(k)
        for ks in comp.values():
            ks.sort()
            out.append(merge(cols, ks))
    return out


def merge(cols, ks):
    allst = []
    for rank, k in enumerate(ks):
        for j, s in enumerate(cols[k]['stops']):
            allst.append((s['arr'], s['dep'], rank, j, dict(s)))
    allst.sort(key=lambda x: x[:4])
    res = []
    for *_, s in allst:
        dup = None
        for p in res[-3:]:
            if p['name'] == s['name'] and min(abs(p['arr'] - s['arr']), abs(p['dep'] - s['dep']),
                                              abs(p['dep'] - s['arr']), abs(p['arr'] - s['dep'])) <= 1:
                dup = p
        if dup is None:
            res.append(s)
        else:
            dup['arr'], dup['dep'] = min(dup['arr'], s['arr']), max(dup['dep'], s['dep'])
            dup['tbls'] = dup.get('tbls', {dup['tbl']}) | {s['tbl']}
    first = cols[ks[0]]
    flat = [x for s in res for x in (s['arr'], s['dep'])]
    return {'no': first['no'], 'name': first['name'], 'cls': first['cls'],
            'notes': sorted({cols[k]['note'] for k in ks}), 'phase': first['phase'],
            'cols': [f'{k[0]}/{k[1]}' for k in ks], 'tbls': [k[0] for k in ks],
            'titles': sorted({cols[k]['title'] for k in ks}), 'stops': res,
            'monotone': all(b >= a for a, b in zip(flat, flat[1:])),
            'origin_note': next((cols[k]['origin_note'] for k in ks if cols[k]['origin_note']), None),
            'dest_note': next((cols[k]['dest_note'] for k in ks if cols[k]['dest_note']), None)}


class OpenTT:
    """The SaturdayHoliday open timetable (tt_*.parquet)."""

    def __init__(self, con):
        self.recs = {}
        for tid, rw, num, typ, dr, nxt, prv in con.execute(f"""
                select train_id, railway, number, type, direction, next_ids, prev_ids from '{PQ}/tt_trains.parquet'
                where calendar = 'SaturdayHoliday'""").fetchall():
            self.recs[tid] = {'id': tid, 'railway': rw, 'number': num, 'type': typ, 'direction': dr,
                              'next': list(nxt or []), 'prev': list(prv or []), 'stops': []}
        for tid, sid, a, d in con.execute(f"""select s.train_id, s.sid, s.arr_min, s.dep_min
                from '{PQ}/tt_stops.parquet' s join '{PQ}/tt_trains.parquet' t using (train_id)
                where t.calendar = 'SaturdayHoliday' order by s.train_id, s.seq""").fetchall():
            self.recs[tid]['stops'].append((sid, a, d))
        self.by_num = defaultdict(list)
        self.hop_rails = defaultdict(Counter)
        for r in self.recs.values():
            self.by_num[r['number']].append(r)
            for (x, _, _), (y, _, _) in zip(r['stops'], r['stops'][1:]):
                if x and y:
                    self.hop_rails[(x, y)][r['railway']] += 1
        self.st_rails = defaultdict(set)
        for sid, rw in con.execute(f"select sid, railway from '{PQ}/tt_station_map.parquet' where sid is not null").fetchall():
            self.st_rails[sid].add(rw)


# ----------------------------------------------------------------------------------------------- railways
def hop_railways(tr, tt):
    pref = []
    for t in tr['tbls']:
        for r in TABLE_RAILWAYS.get(t[:3], []):
            if 'JR-East.' + r not in pref:
                pref.append('JR-East.' + r)
    out, prev = [], None
    S = tr['stops']
    for a, b in zip(S, S[1:]):
        x, y = a['sid'], b['sid']
        rw = None
        if x and y:
            c = tt.hop_rails.get((x, y)) or tt.hop_rails.get((y, x))
            if c:
                rw = next((p for p in pref if p in c), None)
                if rw is None and prev in c:
                    rw = prev
                if rw is None:
                    rw = c.most_common(1)[0][0]
            else:
                both = tt.st_rails.get(x, set()) & tt.st_rails.get(y, set())
                rw = next((p for p in pref if p in both), None) or (prev if prev in both else None) or \
                    (sorted(both)[0] if both else None)
        if rw is None:
            rw = prev or (pref[0] if pref else 'JR-East.Unknown')
        out.append(rw)
        prev = rw
    return out


def emit_records(tr, tt, base_id, direction, extra_fields):
    """split a merged train into one record per railway (linked by next/prev)"""
    S = tr['stops']
    rails = hop_railways(tr, tt)
    parts, start = [], 0
    for i in range(1, len(rails) + 1):
        if i == len(rails) or rails[i] != rails[start]:
            parts.append((start, i, rails[start]))      # hops start..i-1 -> stops start..i
            start = i
    recs = []
    for k, (a, b, rw) in enumerate(parts):
        rid = base_id if len(parts) == 1 else f'{base_id}.{k + 1}'
        recs.append({'train_id': rid, 'railway': rw, 'direction': direction, 'type': train_type(tr['name']),
                     'number': tr['no'], 'name': tr['name'], 'dest': tr['dest_note'] or S[-1]['name'],
                     'stops': [{'sid': s['sid'], 'name': s['name'], 'arr': s['arr'], 'dep': s['dep']}
                               for s in S[a:b + 1]],
                     'next': [], 'prev': [], 'notes': tr['notes'], 'source_cols': tr['cols'], **extra_fields})
    for x, y in zip(recs, recs[1:]):
        x['next'].append(y['train_id'])
        y['prev'].append(x['train_id'])
    return recs


def direction_of(tr):
    t = tr['titles'][0]
    for w in ('外回り', '内回り', '下り', '上り', '南行', '北行'):
        if t.endswith(w):
            return w
    return ''


# ----------------------------------------------------------------------------------------------- matching
def service_day(tr):
    return 0 if tr['stops'][0]['dep'] < 1440 + DAY_START else 1


def match_open(tr, tt, day, window=30):
    """-> (records used, comparisons [(name, sid, ad, official, open or None, edge)]) for a regular/時変 train.
    edge = the open record has no time of that kind there: 発 at the last stop of a record that does not
    continue (nt) / 着 at the first stop of a record without a predecessor (pt) - the open data ends there
    (coverage boundary, e.g. 甲府, 熱海, 高萩, 綾瀬, 大崎 for through trains) and only stores the other time."""
    off = 1440 * day
    cands = tt.by_num.get(tr['no'], [])
    comps, used = [], {}
    for s in tr['stops']:
        for ad, t in (('着', s['_a']), ('発', s['_d'])):
            if t is None:
                continue
            best = None
            for r in cands:
                for k, (sid, a, d) in enumerate(r['stops']):
                    if sid is None or sid != s['sid']:
                        continue
                    v = (a if ad == '着' else d) + off
                    if abs(v - t) <= window and (best is None or abs(v - t) < abs(best[0] - t)):
                        best = (v, r, k)
            edge = False
            if best:
                v, r, k = best
                used[r['id']] = r
                cont = [x for x in r['next'] if x in tt.recs]
                prev = [x for x in r['prev'] if x in tt.recs]
                edge = (ad == '発' and k == len(r['stops']) - 1 and not cont) or (ad == '着' and k == 0 and not prev)
            comps.append((s['name'], s['sid'], ad, t, best[0] if best else None, edge))
    return list(used.values()), comps


def crosscheck(trains, tt, P):
    reg = [t for t in trains if t['cls'] == 'regular']
    res = {'regular_trains': len(reg), 'matched': 0, 'unmatched': [], 'unmatched_reasons': Counter(),
           'times_compared': 0, 'times_equal': 0, 'times_different': 0,
           'edge_times_not_comparable': 0, 'official_stops_beyond_open_coverage': 0,
           'official_stops_outside_network': 0, 'interior_stops_missing_in_open': 0,
           'stops_compared': 0, 'stops_equal': 0, 'differences': [], 'edge_differences': [],
           'interior_missing': []}
    for tr in reg:
        day = service_day(tr)
        used, comps = match_open(tr, tt, day)
        if not used:
            mapped = sum(1 for s in tr['stops'] if s['sid'])
            if not tt.by_num.get(tr['no']):
                why = 'number not in the open data'
            elif mapped <= 3:
                why = 'only <= 3 stops inside our network (other operator / outside area)'
            else:
                why = 'number in the open data but no instance within 30 min'
            res['unmatched_reasons'][why] += 1
            res['unmatched'].append({'train_no': tr['no'], 'name': tr['name'], 'cols': tr['cols'], 'reason': why,
                                     'first': f"{tr['stops'][0]['name']} {stamp(tr['stops'][0]['dep'])}",
                                     'mapped_stops': mapped})
            continue
        res['matched'] += 1
        tr['_open'] = [r['id'] for r in used]
        got = [c[4] for c in comps if c[4] is not None]
        lo, hi = min(got), max(got)
        per_stop = defaultdict(list)
        for name, sid, ad, t, v, edge in comps:
            per_stop[(name, sid)].append((ad, t, v, edge))
            if sid is None:
                res['official_stops_outside_network'] += 1
                continue
            if v is None:
                if lo < t < hi:
                    res['interior_stops_missing_in_open'] += 1
                    res['interior_missing'].append({'train_no': tr['no'], 'cols': tr['cols'], 'station': name,
                                                    'ad': ad, 'official': stamp(t), 'open_records': tr['_open']})
                else:
                    res['official_stops_beyond_open_coverage'] += 1
                continue
            row = {'train_no': tr['no'], 'cols': tr['cols'], 'station': name, 'ad': ad, 'official': stamp(t),
                   'open': stamp(v), 'diff_min': v - t, 'open_records': tr['_open']}
            if edge:
                res['edge_times_not_comparable'] += 1
                if v != t:
                    res['edge_differences'].append(row)
                continue
            res['times_compared'] += 1
            if v == t:
                res['times_equal'] += 1
            else:
                res['times_different'] += 1
                res['differences'].append(row)
        for (name, sid), xs in per_stop.items():
            xs = [x for x in xs if x[2] is not None and not x[3]]
            if sid is None or not xs:
                continue
            res['stops_compared'] += 1
            res['stops_equal'] += all(x[1] == x[2] for x in xs)
    res['unmatched_reasons'] = dict(res['unmatched_reasons'])
    return res


def reverse_check(cols, trains, tt, min_stops=2):
    """Open-data instances (service day 0 and 1) that the official tables should list but do not.
    A table lists, at each station, every train in the table's direction between its first and last listed
    time there (per phase E / N / M; the tables are complete inside those windows).  An open instance is
    'expected' at station s if it departs s towards a station that follows s in some official column of the
    table, at a time strictly inside one of s's windows; it is reported when it is expected at >= min_stops
    stations and no official column anywhere carries its number at a time within 30 min."""
    by_tbl = defaultdict(list)
    for c in cols.values():
        by_tbl[c['tbl']].append(c)
    official = defaultdict(list)            # number -> [times]
    for c in cols.values():
        official[c['no']] += [x for s in c['stops'] for x in (s['arr'], s['dep'])]
    hits = defaultdict(list)                # (record id, day) -> [(tbl, sid, t)]
    for tbl, cs in sorted(by_tbl.items()):
        rails = {'JR-East.' + r for r in TABLE_RAILWAYS.get(tbl[:3], [])}
        after = set()
        win = defaultdict(lambda: defaultdict(lambda: [10 ** 9, -1]))
        for c in cs:
            sids = [s['sid'] for s in c['stops']]
            for i, a in enumerate(sids):
                for b in sids[i + 1:]:
                    if a and b:
                        after.add((a, b))
            for s in c['stops']:
                if s['sid']:
                    w = win[s['sid']][c['phase']]
                    w[0], w[1] = min(w[0], s['arr'], s['dep']), max(w[1], s['arr'], s['dep'])
        for r in tt.recs.values():
            if r['railway'] not in rails:
                continue
            st = r['stops']
            for day in (0, 1):
                off = 1440 * day
                for k in range(len(st) - 1):
                    s, t = st[k][0], st[k][2] + off
                    nxt = next((x[0] for x in st[k + 1:] if x[0]), None)
                    if not s or not nxt or (s, nxt) not in after or s not in win:
                        continue
                    if any(lo < t < hi for lo, hi in win[s].values()):
                        hits[(r['id'], day)].append((tbl, s, t))
    out = []
    for (rid, day), hs in sorted(hits.items()):
        if len({(s, t) for _, s, t in hs}) < min_stops:
            continue
        r = tt.recs[rid]
        if any(abs(x - t) <= 30 for _, _, t in hs for x in official.get(r['number'], [])):
            continue
        out.append({'open_record': rid, 'day': day, 'number': r['number'], 'type': r['type'],
                    'tables': sorted({h[0] for h in hs}), 'n_expected_stops': len(hs),
                    'first_expected': f'{hs[0][1]} {stamp(hs[0][2])}', '_hits': [(h[1], h[2]) for h in hs]})
    return out


def superseded(missing, ex_recs, tol=5):
    """open regular instances that an official EXTRA train replaces (typically renumbered, e.g. 2361G -> 9361G
    on 12/31, 461A -> 9461A on 1/1): >= half of the instance's expected stops are served by one extra train
    within +-tol minutes.  -> {(record id, day): extra train number}"""
    idx = defaultdict(list)
    for tr, recs in ex_recs:
        for st in tr['stops']:
            if st['sid']:
                idx[st['sid']].append((st['dep'], tr['no']))
    out = {}
    for m in missing:
        c, w = Counter(), Counter()
        for sid, t in m['_hits']:
            best = {}
            for d, no in idx.get(sid, ()):
                if abs(d - t) <= tol:
                    best[no] = min(best.get(no, tol + 1), abs(d - t))
            for no, dd in best.items():
                c[no] += 1
                w[no] += tol + 1 - dd
        if c:
            no = max(c, key=lambda k: (c[k], w[k]))
            if 2 * c[no] >= len(m['_hits']):
                out[(m['open_record'], m['day'])] = no
    return out


def slot_twins(cols, tt, ex_recs, already, tol=1):
    """Regular open instances (service day 0/1) that reverse_check cannot see because they sit on the edge of, or
    between, a table's phase windows: the number is carried by no official column within 30 min, and every
    stop-to-stop hop but at most one (the last hop of a train that terminates where the extra train continues is
    listed with a different time) coincides (same ordered station pair, departure within +-tol min) with a hop of
    ONE official extra train.  Two trains cannot run in the same slot, so the regular instance is the one the
    official table marks as cancelled ('◆ 12月31日は運休' / '◆ 1月1日は運休').
    already = {(record id, day)} cancelled before.  -> [(record, day, extra train number, matched, n_hops)]"""
    official = defaultdict(list)
    for c in cols.values():
        official[c['no']] += [x for s in c['stops'] for x in (s['arr'], s['dep'])]
    idx = defaultdict(list)                  # (sid a, sid b) -> [(dep at a, extra train number)]
    for tr, _ in ex_recs:
        st = [s for s in tr['stops'] if s['sid']]
        for a, b in zip(st, st[1:]):
            idx[(a['sid'], b['sid'])].append((a['dep'], tr['no']))
    out = []
    for r in tt.recs.values():
        st = [s for s in r['stops'] if s[0]]
        if len(st) < 3:
            continue
        for day in (0, 1):
            if (r['id'], day) in already:
                continue
            off = 1440 * day
            if any(abs(x - (s[2] + off)) <= 30 for s in st for x in official.get(r['number'], ())):
                continue
            c = Counter()
            for a, b in zip(st, st[1:]):
                for no in {no for d, no in idx.get((a[0], b[0]), ()) if abs(d - (a[2] + off)) <= tol}:
                    c[no] += 1
            if c:
                no, k = c.most_common(1)[0]
                if k >= len(st) - 2:         # all hops, or all but one
                    out.append((r, day, no, k, len(st) - 1))
    return sorted(out, key=lambda x: (x[1], x[0]['id']))


# ----------------------------------------------------------------------------------------------- main
def section_stations(tt, pieces):
    out = []
    for rw, a, b in pieces:
        sec = piece_stations(tt, rw, a, b)
        if sec is None:
            return None
        out += [x for x in sec if x not in out]
    return out


def piece_stations(tt, rails, a, b):
    rails = {'JR-East.' + rails}
    if a is None:
        return sorted({s[0] for r in tt.recs.values() if r['railway'] in rails for s in r['stops'] if s[0]})
    best = None
    for r in tt.recs.values():
        if r['railway'] not in rails:
            continue
        sids = [s[0] for s in r['stops']]
        if a in sids and b in sids:
            i, j = sorted((sids.index(a), sids.index(b)))
            sec = sids[i:j + 1]
            if best is None or len(sec) > len(best):
                best = sec
    if best is None:   # section spans several records: chain two railways via a common station
        return None
    return best


PAGE_DATES = {'2026-12-31': 0, '2027-01-01': 1}


def train_page_links(out, sidf, P=print):
    """Through links that JR's train pages show but the line tables do not (2026-12-11).

    A 山手線 loop train is printed in the line table as one column per number, each starting and ending at 大崎, and
    the column carries no origin / dest note (the rule of the 'through links between renumbered extra trains'
    above needs one), so e.g. 9361G (大崎 24:53) and 9461G (大崎 24:57) came out as two unlinked records although JR's
    train page 'train/185/186401.html' (停車駅一覧 大崎－大崎－大崎, 列車番号 9361G 9461G, 大崎 24:53着 24:57発) shows one
    train.  Rule: for every cached train page (data/raw/jreast_day, urls.tsv; src/jr_pages.py) that runs on 12/31 or
    1/1 (run-day cell 'ok' for that date) and lists >= 2 train numbers, each consecutive pair n1 -> n2 and each page
    stop with both 着 and 発: if the night file has exactly one record of n1 on that service day that ENDS there at
    the page's 着 and exactly one record of n2 that STARTS there exactly (page 発 - page 着) minutes after that end
    (on any service day: the continuation may leave after the 03:30 service-day line, e.g. 9201G 大崎 27:58着 ->
    9301G 27:59発, both run on 12/31 by JR's page), the two are linked by next / prev (already linked: recorded only).  Without such an n1
    record, n2 is looked up on that service day at the page's 発 (for the one-side list).  A record with another next / prev already is a contradiction and stops the
    build.  Pairs with only one side in the night file are listed (the other side is open data; the scheduler links
    only inside one day set)."""
    import jr_pages as J

    def pm(s):
        h, m = s.split(':')
        return int(h) * 60 + int(m)

    recs = out['trains'] + out['replacements']
    byid = {r['train_id']: r for r in recs}
    by, by_no = defaultdict(list), defaultdict(list)
    for r in recs:
        by[(r['number'], 0 if r['stops'][0]['dep'] < 1440 + DAY_START else 1)].append(r)
        by_no[r['number']].append(r)
    added, already, one_side = [], [], []
    pages = J.train_pages()
    for pg in pages:
        ns = pg['numbers']
        if len(ns) < 2:
            continue
        for date, day in PAGE_DATES.items():
            if pg['run_days'].get(date) is not True:
                continue
            for n1, n2 in zip(ns, ns[1:]):
                for name, a, d in pg['stops']:
                    if not (a and d):
                        continue
                    sid = sidf(name)
                    if sid is None:
                        continue
                    r1 = [r for r in by[(n1, day)] if r['stops'][-1]['sid'] == sid
                          and r['stops'][-1]['arr'] % 1440 == pm(a) % 1440]
                    if len(r1) == 1:     # the continuation leaves exactly (page 発 - page 着) after r1 ends, even
                        gap = (pm(d) - pm(a)) % 1440    # when it crosses the 03:30 service-day line (9301G 03:59)
                        r2 = [r for r in by_no[n2] if r['stops'][0]['sid'] == sid
                              and r['stops'][0]['dep'] == r1[0]['stops'][-1]['arr'] + gap]
                    else:
                        r2 = [r for r in by[(n2, day)] if r['stops'][0]['sid'] == sid
                              and r['stops'][0]['dep'] % 1440 == pm(d) % 1440]
                    if not r1 and not r2:
                        continue
                    row = {'numbers': [n1, n2], 'date': date, 'at': sid, 'arr': a, 'dep': d, 'page': pg['url'],
                           'file': pg['file']}
                    if len(r1) > 1 or len(r2) > 1:
                        raise SystemExit(f'train page links {n1}->{n2} {date} {sid}: records not unique '
                                         f'{[r["train_id"] for r in r1 + r2]}')
                    if not (r1 and r2):
                        one_side.append({**row, 'record': (r1 or r2)[0]['train_id']})
                        continue
                    x, y = r1[0], r2[0]
                    row.update(first=x['train_id'], second=y['train_id'])
                    if y['train_id'] in x['next'] and x['train_id'] in y['prev']:
                        already.append(row)
                        continue
                    if x['next'] or y['prev']:
                        raise SystemExit(f'train page links: {x["train_id"]} -> {y["train_id"]} ({pg["url"]}) '
                                         f'contradicts existing links next {x["next"]} / prev {y["prev"]}')
                    if y['stops'][0]['dep'] < x['stops'][-1]['arr']:
                        raise SystemExit(f'train page links: {x["train_id"]} -> {y["train_id"]}: departs before arrival')
                    x['next'].append(y['train_id'])
                    y['prev'].append(x['train_id'])
                    added.append(row)
    for r in recs:                                   # every link (old and new) mirrored, same station, in time
        for n in r['next']:
            y = byid.get(n)
            if y is None or r['train_id'] not in y['prev'] or y['stops'][0]['sid'] != r['stops'][-1]['sid'] \
                    or y['stops'][0]['dep'] < r['stops'][-1]['arr']:
                raise SystemExit(f'train page links: bad link {r["train_id"]} -> {n}')
    out['counts']['through_links_added_from_jr_train_pages'] = len(added)
    out['train_page_links'] = {
        'rule': ' '.join(train_page_links.__doc__.split()),
        'source': 'data/raw/jreast_day (urls.tsv), JR train pages train/NNN/NNNNNN.html, read by src/jr_pages.py',
        'pages_read': len(pages), 'added': added, 'already_linked': already, 'one_side_in_night_file': one_side}
    if added:
        out['note'] += (f' Since 2026-12-11 also {len(added)} through links between night records that JR\'s train '
                        f'pages show as one train but the line tables print as separate columns ('
                        + ', '.join(f'{x["numbers"][0]}->{x["numbers"][1]} at {x["at"]}' for x in added)
                        + '; see train_page_links).')
    P(f'\n== through links from JR train pages ({len(pages)} cached pages): {len(added)} added, '
      f'{len(already)} already linked, {len(one_side)} with one side only in the night file')
    for x in added:
        P(f"  added {x['first']} -> {x['second']} at {x['at']} {x['arr']}/{x['dep']} ({x['file']})")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--csv', default=CSV)
    ap.add_argument('--out', default=OUT)
    ap.add_argument('--quiet', action='store_true')
    ap.add_argument('--allnight-outside-announced', action='store_true',
                    help='also put the stations outside the six announced all-night sections that see an extra '
                         'train in 25:00-28:30 (青梅線, 武蔵御嶽神社初日の出号) into allnight_stations')
    ap.add_argument('--dated-notes', default=os.path.join(ROOT, 'data/raw/jreast_day/dated_notes.json'),
                    help="JR's date-specific notes for the whole of 12/31 and 1/1 (made by src/build_dated_input.py "
                         "from the cached pages of data/jreast_day_urls.txt; applied by src/build_dated_notes.py)")
    ap.add_argument('--no-dated-notes', action='store_true',
                    help='night window only (the file as built before 2026-12-10)')
    ap.add_argument('--no-train-page-links', action='store_true',
                    help="do not link night records that JR's cached train pages show as one train (the file as "
                         "built before 2026-12-11)")
    ap.add_argument('--no-jr-arrivals', action='store_true',
                    help="keep the arrivals as built; do not take JR's 着 from the cached train page of each record's "
                         "day (src/jr_arrivals.py; the file as built before 2026-12-17)")
    ap.add_argument('--no-missing-stops', action='store_true',
                    help="do not add the stops a night record's own JR train page prints inside the record "
                         "(src/jr_arrivals.missing_stops; the file as built before 2026-12-17, fourth round); also "
                         'off with --no-jr-arrivals')
    ap.add_argument('--cache-lines', type=int, default=None,
                    help='read only the first N lines of data/raw/jreast_day/urls.tsv (append-only), i.e. the page '
                         'cache as it was when a build was made (its page_cache.urls_tsv_lines); default: all')
    args = ap.parse_args()
    import jr_pages as J
    J.CACHE_LINES = args.cache_lines
    # local inputs (not in the repository): stop with a message that says what each one is and where it comes from
    need = [(args.csv, "JR East's official New-Year night timetable as a CSV (see the docstring for its columns); "
                       'a local input, not in the repository')]
    need += [(os.path.join(ROOT, 'data', 'parquet', f), 'open timetable tables; run src/build_timetable.py first')
             for f in ('tt_trains.parquet', 'tt_stops.parquet', 'tt_station_map.parquet')]
    if not args.no_dated_notes:
        need.append((args.dated_notes, "JR's date-specific notes; run src/build_dated_input.py first (it needs the "
                                       'cached pages of data/jreast_day_urls.txt under data/raw/jreast_day/), or '
                                       'pass --no-dated-notes'))
    if not (args.no_train_page_links and args.no_jr_arrivals):
        need.append((os.path.join(ROOT, 'data', 'raw', 'jreast_day', 'urls.tsv'),
                     "index of the cached JR train pages (URL<TAB>FILE per line, pages of data/jreast_day_urls.txt); "
                     'a local input, or pass --no-train-page-links --no-jr-arrivals'))
    miss = [(f, why) for f, why in need if not os.path.exists(f)]
    if miss:
        raise SystemExit('build_allnight_official: missing input(s):\n' +
                         '\n'.join(f'  {os.path.relpath(f, ROOT)}: {why}' for f, why in miss))
    P = (lambda *a: None) if args.quiet else print
    con = duckdb.connect()
    sidf = sid_mapper(con)
    cols = load_columns(con, args.csv, sidf)
    tt = OpenTT(con)
    trains = cluster(cols)
    ncls = Counter(c['cls'] for c in cols.values())
    P(f'columns: {len(cols)} {dict(ncls)}; merged trains: {len(trains)} '
      f'{dict(Counter(t["cls"] for t in trains))}')
    unm = sorted({s['name'] for t in trains for s in t['stops'] if s['sid'] is None})
    P(f'station names outside our network ({len(unm)}): {" ".join(unm)}')
    bad = [t['cols'] for t in trains if not t['monotone']]
    if bad:
        P('WARNING non-monotone merged trains:', bad)

    # ---------------- replacements
    replacements, rep_info, rep_keys = [], [], set()
    for tr in sorted((t for t in trains if t['cls'] == 'replace'), key=lambda t: t['stops'][0]['dep']):
        day = service_day(tr)
        used, comps = match_open(tr, tt, day, window=60)
        rails = sorted({r['railway'] for r in used})
        rep_keys.add((tr['no'], day))
        nd = sum(1 for c in comps if c[4] is not None and c[4] != c[3])
        missing_open = []
        for r in used:
            off = 1440 * day
            have = {(s['sid']) for s in tr['stops']}
            missing_open += [f'{sid} {stamp(d + off)}' for sid, a, d in r['stops'] if sid and sid not in have]
        info = {'train_no': tr['no'], 'day': day, 'cols': tr['cols'], 'notes': tr['notes'],
                'first': f"{tr['stops'][0]['name']} {stamp(tr['stops'][0]['dep'])}",
                'last': f"{tr['stops'][-1]['name']} {stamp(tr['stops'][-1]['arr'])}",
                'open_records': [r['id'] for r in used], 'railways': rails,
                'changed_times': nd, 'compared_times': sum(1 for c in comps if c[4] is not None),
                'open_stops_not_in_official': missing_open,
                'changes': [f'{c[0]} {c[2]} {stamp(c[4])}->{stamp(c[3])}' for c in comps
                            if c[4] is not None and c[4] != c[3]]}
        rep_info.append(info)
        if not used:
            P(f'WARNING 時変 {tr["no"]} day {day}: no regular open-data instance found - added as extra train')
        cancel = {'number': tr['no'], 'day': day, 'railways': rails}
        base = f'Official.R.{tr["no"]}.d{day}'
        replacements += emit_records(tr, tt, base, direction_of(tr), {'cancel': cancel})

    # ---------------- extra trains
    extras, ex_info, nk, ex_recs = [], [], Counter(), []
    for tr in sorted((t for t in trains if t['cls'] == 'extra'), key=lambda t: t['stops'][0]['dep']):
        day = service_day(tr)
        why = None
        if (tr['no'], day) in rep_keys:
            why = 'superseded by the 時変 (time-changed) version of the same train/day'
        else:
            used, comps = match_open(tr, tt, day, window=0)
            cmp = [c for c in comps if c[1]]
            if used and cmp and all(c[4] == c[3] for c in cmp):
                why = f'already in the open SaturdayHoliday data with identical times ({", ".join(r["id"] for r in used)})'
        if why:
            ex_info.append({'train_no': tr['no'], 'cols': tr['cols'], 'notes': tr['notes'], 'skipped': why})
            P(f'extra {tr["no"]} {tr["cols"]}: skipped - {why}')
            continue
        nk[tr['no']] += 1
        base = f'Official.X.{tr["no"]}' + (f'.{nk[tr["no"]]}' if nk[tr['no']] > 1 else '')
        recs = emit_records(tr, tt, base, direction_of(tr), {})
        extras += recs
        ex_recs.append((tr, recs))
        ex_info.append({'train_no': tr['no'], 'name': tr['name'], 'type': train_type(tr['name']), 'cols': tr['cols'],
                        'notes': tr['notes'], 'records': [r['train_id'] for r in recs],
                        'railways': [r['railway'] for r in recs],
                        'first': f"{tr['stops'][0]['name']} {stamp(tr['stops'][0]['dep'])}",
                        'last': f"{tr['stops'][-1]['name']} {stamp(tr['stops'][-1]['arr'])}",
                        'n_stops': len(tr['stops']), 'origin_note': tr['origin_note'], 'dest_note': tr['dest_note']})

    # ---------------- through links between extra trains renumbered en route (origin/dest notes)
    links = []
    firsts = {}
    for tr, recs in ex_recs:
        firsts[(tr['stops'][0]['name'], hm(tr['stops'][0]['dep'] % 1440).replace(':', ''))] = (tr, recs)
    for tr, recs in ex_recs:
        on = (tr['origin_note'] or '').split()
        if len(on) == 2 and tuple(on) in firsts:
            ta, ra = firsts[tuple(on)]
            if ta is not tr and ta['stops'][-1]['name'] == tr['stops'][0]['name'] and \
                    0 <= tr['stops'][0]['dep'] - ta['stops'][-1]['arr'] <= 15:
                ra[-1]['next'].append(recs[0]['train_id'])
                recs[0]['prev'].append(ra[-1]['train_id'])
                links.append(f"{ta['no']} -> {tr['no']} at {tr['stops'][0]['name']}")
    P('through links between renumbered extra trains: ' + ('; '.join(links) or 'none'))

    # ---------------- all-night stations
    A, A_lines = set(), defaultdict(set)
    for r in extras:
        if r['type'] == LTD:
            continue
        for s in r['stops']:
            if s['sid'] and (AN_LO <= s['arr'] <= AN_HI or AN_LO <= s['dep'] <= AN_HI):
                A.add(s['sid'])
                A_lines[r['railway']].add(s['sid'])
    P(f'\n== all-night stations (stop of a non-ltd-exp extra train in 25:00-28:30): {len(A)}')
    for rw, ss in sorted(A_lines.items()):
        P(f'  {rw.removeprefix("JR-East.")} ({len(ss)}): {" ".join(sorted(ss))}')
    covered, ann = set(), []
    for label, pieces in ANNOUNCED:
        sec = section_stations(tt, pieces)
        if sec is None:
            P(f'  WARNING could not derive the stations of {label}')
            continue
        covered |= set(sec)
        miss = [s for s in sec if s not in A]
        ann.append({'section': label, 'n_stations': len(sec), 'stations': sec, 'missing': miss})
        P(f'  announced {label}: {len(sec)} stations, missing from the set: {miss or "none"}')
    outside = sorted(A - covered)
    if args.allnight_outside_announced:
        P(f'  stations in the set outside the six announced sections (KEPT, --allnight-outside-announced): '
          f'{outside or "none"}')
    else:
        A -= set(outside)
        P(f'  stations with an extra train in the window but outside the six announced sections - NOT in the '
          f'all-night set: {outside or "none"}; all-night set: {len(A)}')

    # ---------------- cross-check of regular trains
    xc = crosscheck(trains, tt, P)
    miss = reverse_check(cols, trains, tt)
    sup = superseded(miss, ex_recs)
    cancellations = []
    for m in miss:
        k = (m['open_record'], m['day'])
        m['superseded_by_extra'] = sup.get(k)
        if k in sup:
            r = tt.recs[m['open_record']]
            cancellations.append({'number': r['number'], 'day': m['day'], 'railways': [r['railway']],
                                  'open_record': r['id'], 'superseded_by': sup[k],
                                  'reason': 'regular open-data instance not listed in the official table; an '
                                            'official extra train runs in its slot (renumbered/replaced)'})
        del m['_hits']
    twins = slot_twins(cols, tt, ex_recs, {(c['open_record'], c['day']) for c in cancellations}
                       | {(rid, i['day']) for i in rep_info for rid in i['open_records']})
    for r, day, no, k, n in twins:
        cancellations.append({'number': r['number'], 'day': day, 'railways': [r['railway']],
                              'open_record': r['id'], 'superseded_by': no,
                              'reason': f'regular open-data instance not listed in the official table; {k} of its '
                                        f'{n} hops coincide with the official extra train {no} (same slot, '
                                        f'renumbered; phase-edge instance found by slot_twins)'})
    xc['slot_twins'] = [{'open_record': r['id'], 'day': day, 'number': r['number'], 'superseded_by_extra': no,
                         'hops_matched': k, 'hops': n} for r, day, no, k, n in twins]
    xc['reverse_missing_in_official'] = [m for m in miss if not m['superseded_by_extra']]
    xc['reverse_superseded_by_extra'] = [m for m in miss if m['superseded_by_extra']]
    P(f'\n== cross-check regular trains (official vs open SaturdayHoliday data)')
    P(f"  regular trains (merged columns): {xc['regular_trains']}, matched {xc['matched']}, unmatched "
      f"{len(xc['unmatched'])} {xc['unmatched_reasons']}")
    P(f"  times compared {xc['times_compared']}: equal {xc['times_equal']}, different {xc['times_different']}; "
      f"stops compared {xc['stops_compared']}, all times equal {xc['stops_equal']}")
    P(f"  not comparable: {xc['edge_times_not_comparable']} edge times (open record ends/starts there, "
      f"{len(xc['edge_differences'])} of them differ), {xc['official_stops_beyond_open_coverage']} official times "
      f"beyond the open record's coverage, {xc['official_stops_outside_network']} outside our network; "
      f"interior stops missing in the open data: {xc['interior_stops_missing_in_open']}")
    for u in xc['unmatched']:
        if 'not in the open' in u['reason'] or 'no instance' in u['reason']:
            P(f"  UNMATCHED {u['train_no']} {u['cols']} {u['first']} ({u['mapped_stops']} mapped stops): {u['reason']}")
    for d in xc['differences']:
        P(f"  DIFF {d['train_no']} {d['cols']} {d['station']} {d['ad']}: official {d['official']} open {d['open']} "
          f"({d['diff_min']:+d} min)  {d['open_records']}")
    for d in xc['interior_missing']:
        P(f"  MISSING-IN-OPEN {d['train_no']} {d['station']} {d['ad']} official {d['official']} {d['open_records']}")
    edge = Counter(d['station'] for d in xc['edge_differences'])
    P(f"  edge differences by station (open data boundary; not errors): {dict(edge)}")
    P(f"  reverse: open-data instances inside a table window that no official column lists: {len(miss)}; "
      f"{len(cancellations)} of them are superseded by an official extra train in the same slot -> cancelled "
      f"(written to 'cancellations'); {len(xc['reverse_missing_in_official'])} remain (reported only):")
    for m in xc['reverse_superseded_by_extra']:
        P(f"   superseded {m['open_record']} day {m['day']} by {m['superseded_by_extra']} ({m['first_expected']})")
    for m in xc['reverse_missing_in_official']:
        P(f"   missing {m['open_record']} day {m['day']} {m['tables']} {m['n_expected_stops']} stops, first {m['first_expected']}")
    P(f"  slot twins (phase-edge instances whose hops coincide with one extra train -> cancelled): {len(twins)}")
    for m in xc['slot_twins']:
        P(f"   twin {m['open_record']} day {m['day']} = {m['superseded_by_extra']} ({m['hops_matched']}/{m['hops']} hops)")
    P('\n== 時変 replacements')
    for i in rep_info:
        P(f"  {i['train_no']} day {i['day']} {i['first']} -> {i['last']}: {i['changed_times']}/{i['compared_times']} "
          f"times changed; open {i['open_records']}; open stops not listed officially: {len(i['open_stops_not_in_official'])}")
    P('\n== extra trains')
    for i in ex_info:
        if 'skipped' not in i:
            P(f"  {i['train_no']} {i['name']} [{i['type'].split('.')[-1]}] {i['first']} -> {i['last']} "
              f"({i['n_stops']} stops) {'→'.join(x.split('.')[-1] for x in i['railways'])}"
              + (f" origin {i['origin_note']}" if i['origin_note'] else '') + (f" dest {i['dest_note']}" if i['dest_note'] else ''))

    counts = {'columns': len(cols), 'columns_by_class': dict(ncls), 'merged_trains': len(trains),
              'extra_trains': sum(1 for i in ex_info if 'skipped' not in i),
              'extra_trains_skipped': sum(1 for i in ex_info if 'skipped' in i),
              'extra_records': len(extras),
              'extra_ltdexp_trains': sum(1 for i in ex_info if 'skipped' not in i and i['type'] == LTD),
              'replacement_trains': len(rep_info), 'replacement_records': len(replacements),
              'allnight_stations': len(A), 'cancellations': len(cancellations),
              'allnight_stations_outside_announced': len(outside),
              'allnight_outside_announced_included': bool(args.allnight_outside_announced)}
    out = {'note': 'OFFICIAL JR East December-2026 timetable (12/31 ~19:00 -> 1/1 ~09:00, 72 line tables): '
                   'New-Year extra trains (◆ 12月31日/1月1日運転) and 時変 time changes. Times = absolute minutes '
                   'since 2026-12-31 00:00. Built by src/build_allnight_official.py.',
           'source': os.path.relpath(args.csv, ROOT), 'calendar': 'SaturdayHoliday',
           'allnight_window_for_station_set': [AN_LO, AN_HI], 'counts': counts,
           'announced_sections': ann, 'allnight_stations_outside_announced': outside,
           'allnight_stations_by_railway': {k: sorted(v & A) for k, v in sorted(A_lines.items()) if v & A},
           'extra_train_info': ex_info, 'replacement_info': rep_info, 'crosscheck': xc,
           'allnight_stations': sorted(A), 'trains': extras, 'replacements': replacements,
           'cancellations': cancellations}
    if not args.no_dated_notes:
        import build_dated_notes as BD
        out = BD.apply(out, tt, sys.modules[__name__], P, args.dated_notes)
    if not args.no_train_page_links:
        train_page_links(out, sidf, P)
    if not args.no_jr_arrivals:                      # last: every record and every link exists
        import jr_arrivals as JA
        import jr_pages as J
        pages = J.train_pages()
        if not args.no_missing_stops:
            JA.missing_stops(out, pages, sidf, tt.st_rails, P)
        JA.apply(out, pages, sidf, P)
    if J._IDX is not None:                           # the part of the page cache this build read
        out['page_cache'] = {**J.cache_state(), 'how': 'data/raw/jreast_day/urls.tsv, first urls_tsv_lines lines '
                             '(sha256 of those lines); rebuild on the same cache with --cache-lines urls_tsv_lines'}
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    P(f'\n{out["counts"]}\n-> {args.out}')


if __name__ == '__main__':
    main()
