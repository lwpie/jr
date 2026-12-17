#!/usr/bin/env python3
"""Independent replay validator for fixed-route (大回り) itineraries, plus a reference search.

Independence: this file does NOT import src/schedule.py and does NOT read the tt_*.parquet timetable DB.
Everything is re-derived from
  data/raw/mini-tokyo-3d/stations.json + train-timetables/jreast-*.json   raw timetable (parsed only)
  night file (--allnight, else the file named in the JSON's flags.allnight_file, else
  data/allnight_official.json if it exists, else data/allnight_trains.json)   New-Year night trains:
      trains (extra trains, optional next/prev links), replacements (時変 trains: record + cancel), cancellations
  data/transfer_times.json                                                minimum transfer times
  data/service_suspensions.json                                          sections without trains on the target dates
      (since 2026-12-10: 久留里-上総亀山): a raw record's hop to or from a suspended station is not ridable (night-file
      records are not affected; the raw files still list those trains)
  data/parquet/tokyo_stations.parquet, tokyo_segments.parquet             network (no timetable content)

Usage (run with -I):
  validate_itinerary.py FILE [FILE ...] [--route out/routes/mf001.json] [-v]
        [--no-allnight | --with-allnight] [--allow-ltdexp] [--w-start 25:15] [--w-end 28:15] [--days 2]
        [--calendar SaturdayHoliday] [--transfers PATH] [--allnight PATH] [--min-transfer-scale X]
        [--default-transfer N] [--ref] [--night-extra-stations LIST|none]
  FILE is an itinerary JSON ("plan --out"), an options JSON ("options --out") or a plans JSON ("departures --out";
  with --ref every plan's arrival, every 'if booked train missed' arrival and the latest-departure claims are
  recomputed with the reference search started from that station state).  Settings default to the
  "flags" block that schedule.py stores in the JSON; explicit command-line flags override them.
  --ref additionally recomputes, with the reference search below, the earliest arrival for the first
  boarding of every option and for "no feasible itinerary" results (slow-ish: ~1-3 s per search).
  Exit status: 0 = every itinerary valid, 1 = at least one violation.

Checks per itinerary (all times in absolute minutes since 2026-12-31 00:00):
  T  every leg's train exists in the raw data with the requested calendar (4th id component; a trailing
     ".1"/".2" is a split part) or is a night-file train (extra or 時変 replacement; only when night trains are
     enabled); "@+1440" = the same timetable on day 1.  A raw instance whose (number, railway, service day) is
     cancelled by the night file (replaced 時変 train, or slot taken by an extra train) must not be ridden, and
     no hop of a raw record to or from a station of data/service_suspensions.json may be ridden.
  B  it calls at the boarding station at exactly the stated departure time, and (staying on the same
     physical train, following nt/pt links whose junction station matches) reaches the alighting station at
     exactly the stated arrival time
  G  every stop-to-stop hop ridden lies on the route, goes forward, and its distance along the route equals
     the shortest-path distance in the station graph (a warning if that shortest path is not unique);
     for the few non-stop hops in REAL_PATH (trains that do not take the shortest path, e.g. 湘南新宿ライン
     赤羽-池袋 via 田端) the route must instead follow the real path station by station; REAL_PATH_BY_RAILWAY does the
     same for one railway only (しもうさ号 大宮-武蔵浦和, むさしの号 大宮-北朝霞 via 浦和・南浦和; 埼京線 trains
     between the same stations ride via 与野本町)
  C  legs are contiguous, the first/last stations are the route ends, leg distances add up to the route
  X  every change of train respects the minimum transfer time (data/transfer_times.json x scale) unless the
     two legs are the same physical train
  L  no limited express unless allowed
  W  no wait at a station outside the all-night set intersects the window W (arr < w_end and dep > w_start).
     All-night set = the night file's allnight_stations + the overnight-wait extra stations of the checked file's
     own flags.night_wait_extra (absent = none; each must be listed in data/night_wait_extra.json, read here by
     tests/night_policy.py, not by the engine's code); --night-extra-stations LIST|none overrides that list
     (negative controls).  Transfer rows: allnight_station = in that set, night_extra_station (if present, and
     required when extra stations apply) = an extra station.
     Tie-break fields (if present; older files without them pass): night_extra_use is recomputed from the legs
     (every wait at an extra station that intersects W) and must match; night_extra_mode none / strict-equal ->
     no such wait (none: no extra station on the route), from -> none starts before night_extra_from.
  S  the summary fields (start/end/duration/transfers/buffers/km/index fields, time strings) agree with the legs
"""
import argparse, datetime, glob, heapq, json, math, os, re, sys, unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))     # needed with python -I
import night_policy as NP  # noqa: E402
RAW = os.path.join(ROOT, 'data/raw/mini-tokyo-3d')
PARQUET = os.path.join(ROOT, 'data/parquet')
DAY0 = datetime.date(2026, 12, 31)
EARLY = 3 * 60 + 30          # a first-stop clock time before 03:30 belongs to the previous service day
BIG = 10 ** 9


# ------------------------------------------------------------------------------------------- helpers
def clock(s):
    h, m = s.split(':')
    return int(h) * 60 + int(m)


def stamp(t):
    d, r = divmod(t, 1440)
    day = DAY0 + datetime.timedelta(days=d)
    return f'{day.month:02d}/{day.day:02d} {r // 60:02d}:{r % 60:02d}'


def short(railway):
    return railway.split('.')[-1] if railway else ''


def key_name(s):
    """station name -> comparison key (NFKC, homonym suffix/prefix in brackets removed, small kana unified)"""
    s = unicodedata.normalize('NFKC', s)
    s = re.sub(r'\([^()]*\)', '', s)
    return s.replace('ヶ', 'ケ').replace('ヵ', 'カ').replace('ッ', 'ツ').strip()


# ------------------------------------------------------------------------------------------- network
class Net:
    """Station graph from tokyo_segments.parquet; distances as integer 0.1 km."""

    def __init__(self, segments=None):
        if segments is None:
            import duckdb
            segments = duckdb.connect().execute(
                f"select a, b, km from '{PARQUET}/tokyo_segments.parquet'").fetchall()
            segments = [(a, b, int(round(km * 10))) for a, b, km in segments]
        self.adj = {}
        for a, b, k in segments:
            self.adj.setdefault(a, {})
            self.adj.setdefault(b, {})
            if k < self.adj[a].get(b, BIG):
                self.adj[a][b] = k
                self.adj[b][a] = k
        self._memo = {}

    def from_(self, src):
        """-> (dist, npaths): shortest distance and number of distinct shortest paths from src."""
        got = self._memo.get(src)
        if got is None:
            dist, cnt, done = {src: 0}, {src: 1}, set()
            heap = [(0, src)]
            while heap:
                du, u = heapq.heappop(heap)
                if u in done:
                    continue
                done.add(u)
                for v, w in self.adj.get(u, {}).items():
                    nd = du + w
                    old = dist.get(v, BIG)
                    if nd < old:
                        dist[v], cnt[v] = nd, cnt[u]
                        heapq.heappush(heap, (nd, v))
                    elif nd == old and v not in done:
                        cnt[v] += cnt[u]
            got = self._memo[src] = (dist, cnt)
        return got


# Non-stop hops whose real track is not the shortest path of the fare graph, spelled out station by station
# (written independently of schedule.HOP_VIA, which stores waypoints).  Valid in both directions.
REAL_PATH = [
    # 湘南新宿ライン 赤羽-池袋: 東北貨物線 + 山手貨物線, i.e. past 王子・田端・駒込 - not the 赤羽線 (十条・板橋)
    ['赤羽', '東十条', '王子', '上中里', '田端', '駒込', '巣鴨', '大塚', '池袋'],
    ['浦和', '南浦和', '蕨', '西川口', '川口', '赤羽', '東十条', '王子', '上中里', '田端', '駒込', '巣鴨', '大塚', '池袋'],
    # 特急 犬吠初日の出3号 (9342M, 1/1): 浦和-新宿 without a stop, same track and then 池袋-新宿 (山手貨物線)
    ['浦和', '南浦和', '蕨', '西川口', '川口', '赤羽', '東十条', '王子', '上中里', '田端', '駒込', '巣鴨', '大塚', '池袋',
     '目白', '高田馬場', '新大久保', '新宿'],
    # 宇都宮線・高崎線 trains not calling at 尾久 still run via 尾久 (not via 田端・王子)
    ['上野', '鶯谷', '日暮里', '尾久', '赤羽'],
    # 成田エクスプレス 渋谷-東京: 山手貨物線 to 品川, then the 東海道 (横須賀線) tracks
    ['渋谷', '恵比寿', '目黒', '五反田', '大崎', '品川', '高輪ゲートウェイ', '田町', '浜松町', '新橋', '有楽町', '東京'],
    # 京葉線 limited expresses (the shortest path ties with 総武線 + 西船橋-南船橋)
    ['東京', '八丁堀', '越中島', '潮見', '新木場', '葛西臨海公園', '舞浜', '新浦安', '市川塩浜', '二俣新町', '南船橋',
     '新習志野', '幕張豊砂', '海浜幕張'],
    ['東京', '八丁堀', '越中島', '潮見', '新木場', '葛西臨海公園', '舞浜', '新浦安', '市川塩浜', '二俣新町', '南船橋',
     '新習志野', '幕張豊砂', '海浜幕張', '検見川浜', '稲毛海岸', '千葉みなと', '蘇我'],
]
# The same for hops whose real path depends on the RAILWAY of the train (connecting-track services that share both
# end stations with ordinary trains running non-stop between them on another alignment): (railway, short name as in
# short(); path station by station).  Valid in both directions; checked before REAL_PATH.  Written independently
# of schedule.HOP_VIA_RAILWAY (since 2026-12-10; sources: research/rules.md R11-R13, R15).
REAL_PATH_BY_RAILWAY = [
    # しもうさ号 大宮-武蔵浦和: counts as 東北本線 via 浦和 + 武蔵野線 南浦和-武蔵浦和 (9.7 km), NOT the 埼京線 via 与野本町
    ('MusashinoNishiUrawaBranch', ['大宮', 'さいたま新都心', '与野', '北浦和', '浦和', '南浦和', '武蔵浦和']),
    # むさしの号 大宮-北朝霞: the same, on to 西浦和・北朝霞 (16.7 km)
    ('MusashinoOmiyaBranch', ['大宮', 'さいたま新都心', '与野', '北浦和', '浦和', '南浦和', '武蔵浦和', '西浦和', '北朝霞']),
    # 湘南新宿ライン tracks 大宮-池袋 (ltd exp not calling at 浦和/赤羽): 東北線, then 王子・田端 as above
    ('ShonanShinjuku', ['大宮', 'さいたま新都心', '与野', '北浦和', '浦和', '南浦和', '蕨', '西川口', '川口', '赤羽', '東十条',
                        '王子', '上中里', '田端', '駒込', '巣鴨', '大塚', '池袋']),
    # 大崎支線 大崎-藤沢 (特急湘南): 大崎-品川-西大井 (fares), 品鶴線 to 鶴見, 東海道線 横浜-藤沢
    ('OsakiBranch', ['大崎', '品川', '西大井', '武蔵小杉', '新川崎', '鶴見', '新子安', '東神奈川', '横浜', '保土ケ谷', '東戸塚',
                     '戸塚', '大船', '藤沢']),
]


class Geo:
    """A route (simple path in the station graph) in riding order."""

    def __init__(self, stations, net):
        self.R, self.net = list(stations), net
        if len(set(self.R)) != len(self.R):
            raise ValueError('route repeats a station')
        self.pos = {s: i for i, s in enumerate(self.R)}
        self.cum = [0]
        for a, b in zip(self.R, self.R[1:]):
            if b not in net.adj.get(a, {}):
                raise ValueError(f'route stations {a} / {b} are not adjacent in tokyo_segments')
            self.cum.append(self.cum[-1] + net.adj[a][b])
        self._memo = {}
        self.real = {}
        for p in REAL_PATH:
            if all(a in net.adj and b in net.adj[a] for a, b in zip(p, p[1:])):
                self.real[(p[0], p[-1])] = p
                self.real[(p[-1], p[0])] = p[::-1]
        self.real_rw = {}                          # (railway short name, x, y) -> path
        for rw, p in REAL_PATH_BY_RAILWAY:
            if all(a in net.adj and b in net.adj[a] for a, b in zip(p, p[1:])):
                self.real_rw[(rw, p[0], p[-1])] = p
                self.real_rw[(rw, p[-1], p[0])] = p[::-1]

    def _real(self, x, y, railway):
        """-> (real path or None, memo key) for a non-stop hop x -> y of a train of `railway` (full id or short)"""
        rw = short(railway) if railway else None
        p = self.real_rw.get((rw, x, y)) if rw else None
        if p is not None:
            return p, (x, y, rw)
        return self.real.get((x, y)), (x, y)

    def hop(self, x, y, railway=None):
        """Why a train hop x -> y (of a train of `railway`) does NOT follow the route ('' = it does; 'tie' flag
        returned separately)."""
        real, k = self._real(x, y, railway)
        r = self._memo.get(k)
        if r is None:
            r = self._memo[k] = self._hop(x, y, real)
        return r

    def _hop(self, x, y, real):
        px, py = self.pos.get(x), self.pos.get(y)
        if px is None or py is None:
            return f'{x if px is None else y} is not on the route'
        if py <= px:
            return f'{x}->{y} goes backwards along the route (index {px}->{py})'
        if real is not None:
            if self.R[px:py + 1] != real:
                return (f'{x}->{y}: a train running non-stop between these stations really goes '
                        f'{"-".join(real)}, which is not the route')
            return ''
        dist, cnt = self.net.from_(x)
        along = self.cum[py] - self.cum[px]
        if dist.get(y, BIG) != along:
            return (f'{x}->{y}: {along / 10:.1f} km along the route but shortest path is '
                    f'{dist.get(y, BIG) / 10:.1f} km (train does not follow the route)')
        return ''

    def tie(self, x, y, railway=None):
        """True if the shortest path x..y is not unique (the route segment is then only one of several)."""
        return self._real(x, y, railway)[0] is None and self.net.from_(x)[1].get(y, 0) != 1


# ------------------------------------------------------------------------------------------- raw timetable
class Rec:
    __slots__ = ('id', 'railway', 'number', 'type', 'calendar', 'part', 'stops', 'nt', 'pt', 'synthetic', 'name')

    def __repr__(self):
        return f'<{self.id}>'


def normalise(tt):
    """raw 'tt' -> [(arr, dep)] in minutes since service-day 00:00, non-decreasing along the train."""
    out, shift, last = [], None, None
    for s in tt:
        pair = []
        for k in ('a', 'd'):
            v = s.get(k)
            if not v:
                pair.append(None)
                continue
            c = clock(v)
            if shift is None:
                shift = 1440 if c < EARLY else 0
            t = c + shift
            while last is not None and t < last:      # clock wrapped past midnight
                shift += 1440
                t += 1440
            last = t
            pair.append(t)
        a, d = pair
        if a is None and d is None:
            raise ValueError('stop without any time')
        out.append((d if a is None else a, a if d is None else d))
    return out


class RawTT:
    """All JR-East train records of mini-tokyo-3d, straight from the raw JSON."""

    def __init__(self, sids):
        by_key = {}
        for s in sids:
            by_key.setdefault(key_name(s), []).append(s)
        amb = {k: v for k, v in by_key.items() if len(v) > 1}
        if amb:
            raise ValueError(f'ambiguous station names in the network: {amb}')
        self.sid_of = {}
        for st in json.load(open(os.path.join(RAW, 'stations.json'), encoding='utf-8')):
            if st['id'].startswith('JR-East.'):
                c = by_key.get(key_name(st['title']['ja']))
                self.sid_of[st['id']] = c[0] if c else None
        self.recs = {}
        self.anomalies = []
        files = sorted(glob.glob(os.path.join(RAW, 'train-timetables', 'jreast-*.json')))
        if not files:
            raise SystemExit('no raw timetable files found')
        for f in files:
            for t in json.load(open(f, encoding='utf-8')):
                p = t['id'].split('.')
                r = Rec()
                r.id, r.railway, r.number, r.type = t['id'], t['r'], t.get('n', ''), t.get('y') or ''
                r.calendar, r.part = p[3], (p[4] if len(p) > 4 else None)
                times = normalise(t['tt'])
                r.stops = [(self.sid_of.get(s['s']), a, d) for s, (a, d) in zip(t['tt'], times)]
                flat = [x for _, a, d in r.stops for x in (a, d)]
                if any(y < x for x, y in zip(flat, flat[1:])) or any(y - x > 240 for x, y in zip(flat, flat[1:])):
                    self.anomalies.append(r.id)
                r.nt, r.pt = list(t.get('nt') or []), list(t.get('pt') or [])
                r.synthetic = False
                nm = t.get('nm')
                r.name = ' / '.join(x.get('ja', '') for x in nm) if isinstance(nm, list) else None
                if r.id in self.recs:
                    raise ValueError(f'duplicate train id {r.id}')
                self.recs[r.id] = r
        self._links = {}
        self.pt_only_links = self.add_reverse_links()     # 0 in the 2026-03 data: nt and pt mirror each other

    def continuations(self, rec):
        """records that are the same physical train continuing after rec's last stop (nt of rec, or pt
        pointing back at rec), same calendar, first stop = rec's last stop, not departing before rec arrives."""
        got = self._links.get(rec.id)
        if got is None:
            ids = list(rec.nt)
            got = []
            for i in ids:
                b = self.recs.get(i)
                if b is None or b.calendar != rec.calendar:
                    continue
                if b.stops[0][0] is None or b.stops[0][0] != rec.stops[-1][0]:
                    continue
                if b.stops[0][2] < rec.stops[-1][1]:
                    continue
                got.append(b)
            self._links[rec.id] = got
        return got

    def add_reverse_links(self):
        """make nt the union of nt and the inverse of pt, so that a link declared on one side only still counts"""
        n = 0
        for r in self.recs.values():
            for p in r.pt:
                a = self.recs.get(p)
                if a is not None and r.id not in a.nt:
                    a.nt.append(r.id)
                    n += 1
        self._links = {}
        return n


def load_suspended(raw, path=None):
    """-> set of network station names with no train service on the target dates (data/service_suspensions.json);
    only suspensions whose period covers 2026-12-31 .. 2027-01-01 count."""
    path = path or os.path.join(ROOT, 'data/service_suspensions.json')
    if not os.path.exists(path):
        return set()
    out = set()
    for s in json.load(open(path, encoding='utf-8')).get('suspensions', []):
        per = s.get('period') or {}
        if per.get('from', '0000') <= '2026-12-31' and per.get('to', '9999') >= '2027-01-01':
            for i in s.get('suspended_station_ids', []):
                if raw.sid_of.get(i) is None:
                    raise ValueError(f'suspended station {i} is not in the network')
                out.add(raw.sid_of[i])
    return out


def default_night_file():
    off = os.path.join(ROOT, 'data/allnight_official.json')
    return off if os.path.exists(off) else os.path.join(ROOT, 'data/allnight_trains.json')


def load_allnight(path):
    """-> (synthetic records by id, all-night stations, cancel rules {(service day, number): railways or None})"""
    d = json.load(open(path, encoding='utf-8'))
    recs, cancels = {}, {}

    def cancel(c):
        k = (int(c['day']), c['number'])
        rw = set(c['railways']) if c.get('railways') else None
        if k in cancels and (cancels[k] is None or rw is None):
            cancels[k] = None
        else:
            cancels[k] = (cancels.get(k) or set()) | rw if rw is not None else None
    for t in list(d.get('trains', [])) + list(d.get('replacements', [])):
        r = Rec()
        r.id, r.railway, r.number = t['train_id'], t['railway'], t.get('number', '')
        r.type, r.calendar, r.part = t.get('type', 'JR-East.Local'), None, None
        r.stops = [(s['sid'], s['arr'], s['dep']) for s in t['stops']]
        r.nt, r.pt, r.synthetic, r.name = list(t.get('next') or []), list(t.get('prev') or []), True, t.get('name')
        if r.id in recs:
            raise ValueError(f'duplicate night train id {r.id}')
        recs[r.id] = r
        if t.get('cancel'):
            cancel(t['cancel'])
    for c in d.get('cancellations', []):
        cancel(c)
    return recs, set(d.get('allnight_stations', [])), cancels


# ------------------------------------------------------------------------------------------- transfers
class MinTransfer:
    """data/transfer_times.json semantics, re-implemented from its 'note'."""

    def __init__(self, cfg, scale=1.0, default=None):
        self.cfg, self.scale = cfg, scale
        self.default = cfg.get('default', 4) if default is None else default

    @staticmethod
    def _match(pattern, railway):
        alts = pattern.split('|')
        return '*' in alts or railway in alts or short(railway) in alts

    def need(self, sid, r_in, r_out):
        hits = []
        for p in self.cfg.get('pairs', []):
            if p['sid'] != sid:
                continue
            a, b = p['railways']
            if (self._match(a, r_in) and self._match(b, r_out)) or (self._match(a, r_out) and self._match(b, r_in)):
                hits.append(p['minutes'])
        base = max(hits) if hits else self.cfg.get('stations', {}).get(sid, self.default)
        return int(math.ceil(base * self.scale - 1e-9))


# ------------------------------------------------------------------------------------------- context
class Ctx:
    def __init__(self, route_path, reverse, calendar='SaturdayHoliday', days=2, allnight=True,
                 allow_ltdexp=False, w_start=1515, w_end=1695, transfers_path=None, allnight_path=None,
                 scale=1.0, default_transfer=None, net=None, raw=None, stations=None, night_extra=()):
        self.net = net or Net()
        if stations is None:
            stations = json.load(open(route_path, encoding='utf-8'))['stations']
        self.geo = Geo(list(reversed(stations)) if reverse else stations, self.net)
        self.raw = raw or RawTT(sorted(self.net.adj))
        self.suspended = load_suspended(self.raw)
        self.calendar, self.days, self.allow_ltdexp = calendar, days, allow_ltdexp
        self.Ws, self.We = w_start, w_end
        self.synth, self.A, self.cancels = {}, set(), {}
        self.night_file = None
        if allnight:
            self.night_file = allnight_path or default_night_file()
            self.synth, self.A, self.cancels = load_allnight(self.night_file)
        # overnight-wait extra stations (only with the night file, as in the engine)
        self.extra = set(night_extra) if allnight else set()
        bad = sorted(s for s in self.extra if s not in self.net.adj)
        if bad:
            raise ValueError(f'overnight-wait extra station(s) not in the network: {bad}')
        self.A = self.A | self.extra
        cfg = json.load(open(transfers_path or os.path.join(ROOT, 'data/transfer_times.json'), encoding='utf-8'))
        self.cfg, self.default_transfer = cfg, default_transfer
        self.mt = MinTransfer(cfg, scale, default_transfer)

    def cancelled(self, rec, off):
        """is the raw record's instance on service day off // 1440 cancelled by the night file?"""
        if rec.synthetic or not self.cancels:
            return False
        k = (off // 1440, rec.number)
        if k not in self.cancels:
            return False
        rw = self.cancels[k]
        return rw is None or rec.railway in rw

    def cont(self, rec):
        """records continuing the same physical train after rec (raw: nt/pt links; night file: next/prev)"""
        if not rec.synthetic:
            return self.raw.continuations(rec)
        out = []
        for i in rec.nt:
            b = self.synth.get(i)
            if b is not None and b.stops[0][0] is not None and b.stops[0][0] == rec.stops[-1][0] \
                    and b.stops[0][2] >= rec.stops[-1][1]:
                out.append(b)
        return out

    def scaled(self, factor):
        c = Ctx.__new__(Ctx)
        c.__dict__.update(self.__dict__)
        c.mt = MinTransfer(self.cfg, self.mt.scale * factor, self.default_transfer)
        return c


# ------------------------------------------------------------------------------------------- replay
def replay_leg(ctx, leg, err, warn, tag):
    """Replays one leg on the raw data.  -> (first record, last record, day offset) or None."""
    geo = ctx.geo
    m = re.fullmatch(r'(.+?)(?:@\+(\d+))?', leg.get('train_id', ''))
    if not m:
        err(f'{tag}: unparsable train_id {leg.get("train_id")!r}')
        return None
    base, off = m.group(1), int(m.group(2) or 0)
    if base in ctx.synth:
        rec = ctx.synth[base]
        if off:
            err(f'{tag}: all-night train {base} used with a day offset')
    elif base.startswith(('AllNight.', 'Official.')):
        err(f'{tag}: synthetic all-night train {base} is not available (all-night trains disabled or unknown id)')
        return None
    else:
        rec = ctx.raw.recs.get(base)
        if rec is None:
            err(f'{tag}: train {base} does not exist in the raw timetable')
            return None
        if rec.calendar != ctx.calendar:
            err(f'{tag}: train {base} is a {rec.calendar} train, not {ctx.calendar}')
        if off % 1440 or not 0 <= off < 1440 * ctx.days:
            err(f'{tag}: bad day offset {off}')
        elif ctx.cancelled(rec, off):
            err(f'{tag}: train {base} (number {rec.number}) does not run on service day {off // 1440}: '
                f'cancelled by the night file (replaced by a 時変 train or by an extra train in its slot)')
    frm, to, dep, arr = leg['from'], leg['to'], leg['dep_abs'], leg['arr_abs']
    if frm not in geo.pos or to not in geo.pos:
        err(f'{tag}: {frm} or {to} is not on the route')
        return None
    starts = [k for k, s in enumerate(rec.stops[:-1]) if s[0] == frm]
    if not starts:
        err(f'{tag}: train {base} does not call at {frm} (or only as its last stop)')
        return None
    ks = [k for k in starts if rec.stops[k][2] + off == dep]
    if not ks:
        have = ', '.join(stamp(rec.stops[k][2] + off) for k in starts)
        err(f'{tag}: train {base} leaves {frm} at {have}, not at {stamp(dep)}')
        return None
    # depth-first walk along the physical train (record, stop index); every hop must follow the route
    why = []
    stack = [(rec, ks[0], [rec], 0)]
    while stack:
        r, k, chain, nh = stack.pop()
        while True:
            if k == len(r.stops) - 1:                         # end of this record: same train continues?
                nxt = [b for b in ctx.cont(r) if not ctx.cancelled(b, off)]
                if not nxt:
                    why.append(f'train ends at {r.stops[k][0]} before reaching {to}')
                for b in nxt:
                    stack.append((b, 0, chain + [b], nh))
                break
            x, y = r.stops[k][0], r.stops[k + 1][0]
            bad = 'stop outside the network' if x is None or y is None else geo.hop(x, y, r.railway)
            if not bad and not r.synthetic and (x in ctx.suspended or y in ctx.suspended):
                bad = f'hop {x}->{y} of {r.id}: section without trains on the target dates (service_suspensions)'
            if bad:
                why.append(bad)
                break
            if geo.tie(x, y, r.railway):
                warn(f'{tag}: hop {x}->{y} of {r.id}: shortest path is not unique')
            nh += 1
            k += 1
            if y == to:
                a = r.stops[k][1] + off
                if a != arr:
                    why.append(f'reaches {to} at {stamp(a)}, not at {stamp(arr)}')
                    break
                # ---- success: check the descriptive fields against what was actually ridden
                for c in chain:
                    if 'LimitedExpress' in c.type and not ctx.allow_ltdexp:
                        err(f'{tag}: {c.id} is a limited express')
                rails = []
                for c in chain:
                    if not rails or rails[-1] != short(c.railway):
                        rails.append(short(c.railway))
                if '→'.join(rails) != leg.get('railway'):
                    err(f'{tag}: railway field {leg.get("railway")!r} but the train runs {"→".join(rails)}')
                nums = []
                for c in chain:
                    if not nums or nums[-1] != c.number:
                        nums.append(c.number)
                if not str(leg.get('train', '')).startswith('→'.join(nums)):
                    err(f'{tag}: train field {leg.get("train")!r} but numbers are {"→".join(nums)}')
                if leg.get('n_stops') not in (None, nh):
                    err(f'{tag}: n_stops {leg.get("n_stops")} but {nh} hops ridden')
                if leg.get('type') not in (None, short(chain[0].type)):
                    err(f'{tag}: type field {leg.get("type")!r} but train type is {chain[0].type}')
                for a_, b_ in zip(chain, chain[1:]):
                    if b_.stops[0][2] - a_.stops[-1][1] > 30:
                        warn(f'{tag}: through train {a_.id} -> {b_.id} dwells '
                             f'{b_.stops[0][2] - a_.stops[-1][1]} min at {b_.stops[0][0]}')
                return chain[0], chain[-1], off
    err(f'{tag}: {base} boarded at {frm} {stamp(dep)} cannot be ridden along the route to {to}: ' + '; '.join(why))
    return None


def same_train(ctx, prev, nxt):
    """prev = (first, last, off) of the arriving leg, nxt of the departing leg"""
    if prev[2] != nxt[2]:
        return False
    a, b = prev[1], nxt[0]
    if a is b:
        return True
    return b in ctx.cont(a)


def check_itinerary(ctx, it, name='itinerary'):
    """-> (errors, warnings).  `it` is an itinerary dict written by schedule.py."""
    errors, warnings = [], []
    err = lambda s: errors.append(f'[{name}] {s}')
    warn = lambda s: warnings.append(f'[{name}] {s}')
    geo, R = ctx.geo, ctx.geo.R
    if not it.get('feasible'):
        if it.get('legs'):
            err('marked infeasible but has legs')
        return errors, warnings
    legs = it.get('legs') or []
    if not legs:
        err('feasible itinerary without legs')
        return errors, warnings
    if it.get('from') != R[0] or it.get('to') != R[-1]:
        err(f'from/to fields {it.get("from")}→{it.get("to")} are not the route ends {R[0]}→{R[-1]}')
    if legs[0]['from'] != R[0]:
        err(f'first leg starts at {legs[0]["from"]}, route starts at {R[0]}')
    if legs[-1]['to'] != R[-1]:
        err(f'last leg ends at {legs[-1]["to"]}, route ends at {R[-1]}')
    ridden = []
    km_sum = 0
    for n, leg in enumerate(legs, 1):
        tag = f'leg {n} {leg.get("from")}→{leg.get("to")} {leg.get("train")}'
        if leg['arr_abs'] < leg['dep_abs']:
            err(f'{tag}: arrives before it departs')
        for f, a in (('dep', 'dep_abs'), ('arr', 'arr_abs')):
            if leg.get(f) != stamp(leg[a]):
                err(f'{tag}: {f} string {leg.get(f)!r} != {stamp(leg[a])}')
        ridden.append(replay_leg(ctx, leg, err, warn, tag))
        if leg['from'] in geo.pos and leg['to'] in geo.pos:
            pf, pt = geo.pos[leg['from']], geo.pos[leg['to']]
            if pt <= pf:
                err(f'{tag}: does not move forward along the route')
            km = geo.cum[pt] - geo.cum[pf]
            km_sum += km
            if abs(leg.get('km', km / 10) * 10 - km) > 1e-6:
                err(f'{tag}: km {leg.get("km")} != {km / 10}')
            if leg.get('from_idx', pf) != pf or leg.get('to_idx', pt) != pt:
                err(f'{tag}: from_idx/to_idx do not match the route')
    if km_sum != geo.cum[-1]:
        err(f'legs cover {km_sum / 10} km, route is {geo.cum[-1] / 10} km')
    if abs(it.get('total_km', geo.cum[-1] / 10) * 10 - geo.cum[-1]) > 1e-6:
        err(f'total_km {it.get("total_km")} != {geo.cum[-1] / 10}')
    waits = []
    for n, (a, b) in enumerate(zip(legs, legs[1:]), 1):
        tag = f'transfer {n} at {b["from"]}'
        if b['from'] != a['to']:
            err(f'{tag}: leg {n} ends at {a["to"]} but leg {n + 1} starts at {b["from"]}')
            waits.append(None)
            continue
        s, t_in, t_out = b['from'], a['arr_abs'], b['dep_abs']
        wait = t_out - t_in
        need = None
        if wait < 0:
            err(f'{tag}: departs {stamp(t_out)} before arriving {stamp(t_in)}')
        ra, rb = ridden[n - 1], ridden[n]
        if ra and rb:
            if same_train(ctx, ra, rb):
                warn(f'{tag}: legs {n} and {n + 1} are the same physical train (no transfer time needed)')
                need = 0
            else:
                need = ctx.mt.need(s, ra[1].railway, rb[0].railway)
                if wait < need:
                    err(f'{tag}: {wait} min ({stamp(t_in)} → {stamp(t_out)}) but {need} min required '
                        f'({short(ra[1].railway)} → {short(rb[0].railway)})')
        if t_in < ctx.We and t_out > ctx.Ws and s not in ctx.A:
            err(f'{tag}: waits {stamp(t_in)} → {stamp(t_out)} through the overnight window '
                f'{stamp(ctx.Ws)}–{stamp(ctx.We)} but {s} is not an all-night station')
        waits.append((s, t_in, t_out, wait, need))
    # ---- summary fields
    st, en = it.get('start', {}), it.get('end', {})
    if st.get('abs') != legs[0]['dep_abs'] or st.get('sid') != legs[0]['from']:
        err('start block does not match the first leg')
    if en.get('abs') != legs[-1]['arr_abs'] or en.get('sid') != legs[-1]['to']:
        err('end block does not match the last leg')
    if it.get('duration_min') != legs[-1]['arr_abs'] - legs[0]['dep_abs']:
        err('duration_min is wrong')
    if it.get('n_legs') != len(legs) or it.get('n_transfers') != len(legs) - 1:
        err('n_legs / n_transfers are wrong')
    if 'search_start_abs' in it and legs[0]['dep_abs'] < it['search_start_abs']:
        err('first boarding is before the search start')
    trs = it.get('transfers') or []
    if len(trs) != len(legs) - 1:
        err(f'{len(trs)} transfer rows for {len(legs)} legs')
    else:
        bufs = []
        for n, (t, w) in enumerate(zip(trs, waits), 1):
            if w is None:
                continue
            s, t_in, t_out, wait, need = w
            if (t.get('sid'), t.get('arrive_abs'), t.get('depart_abs'), t.get('wait_min')) != (s, t_in, t_out, wait):
                err(f'transfer row {n} does not match the legs')
            if need is not None and need > 0 and t.get('min_required') != need:
                err(f'transfer row {n} at {s}: min_required {t.get("min_required")} but the rules give {need}')
            if t.get('buffer_min') != t.get('wait_min', 0) - t.get('min_required', 0):
                err(f'transfer row {n}: buffer_min inconsistent')
            if t.get('allnight_station') != (s in ctx.A):
                err(f'transfer row {n}: allnight_station flag wrong')
            if 'night_extra_station' in t or ctx.extra:
                if t.get('night_extra_station') != (s in ctx.extra):
                    err(f'transfer row {n}: night_extra_station flag wrong or missing')
            bufs.append(t.get('buffer_min'))
        if bufs and it.get('min_buffer_min') != min(bufs):
            err('min_buffer_min is wrong')
    crosses = legs[0]['dep_abs'] < ctx.We and legs[-1]['arr_abs'] > ctx.Ws
    on = it.get('overnight')
    if crosses and not on:
        err('itinerary spans the overnight window but has no overnight block')
    for e in check_night_extra(ctx, it, [w for w in waits if w is not None], R):
        err(e)
    return errors, warnings


NIGHT_MODES = ('none', 'strict-equal', 'from', 'full')


def check_night_extra(ctx, it, waits, stations):
    """the tie-break fields of the overnight-wait policy (rule 5 of src/schedule.py), recomputed from the plan's own
    waits [(station, arr, dep, ...)]: night_extra_use = every wait at an extra station that intersects W;
    mode none / strict-equal -> no such wait, none -> no extra station on the route at all, from -> every such wait
    starts at night_extra_from or later.  A file without the fields (older outputs) passes; with extra stations in
    force the fields are required."""
    out = []
    if 'night_extra_use' not in it and 'night_extra_mode' not in it:
        return out
    Ws, We = ctx.Ws, ctx.We
    want = [{'station': s, 'arr': stamp(a), 'dep': stamp(d), 'arr_abs': a, 'dep_abs': d,
             'minutes_inside_W': min(d, We) - max(a, Ws)}
            for s, a, d, *_ in waits if s in ctx.extra and a < We and d > Ws]
    got = it.get('night_extra_use')
    if got != want:
        out.append(f'night_extra_use {got!r} does not match the waits of the plan at an extra station in W: {want!r}')
    m = it.get('night_extra_mode')
    if m not in NIGHT_MODES:
        out.append(f'night_extra_mode {m!r} is not one of {", ".join(NIGHT_MODES)}')
    if m in ('none', 'strict-equal') and want:
        out.append(f'night_extra_mode {m} but the plan waits at an extra station inside W')
    if m == 'none' and any(s in ctx.extra for s in stations):
        out.append('night_extra_mode none but the route has an extra station')
    if m == 'from':
        tau = it.get('night_extra_from_abs')
        if not isinstance(tau, int) or not Ws < tau < We or it.get('night_extra_from') != stamp(tau):
            out.append(f'night_extra_from {it.get("night_extra_from")!r} / {tau!r} is not a minute inside W')
        elif any(w['arr_abs'] < tau for w in want):
            out.append(f'mode from {stamp(tau)} but a wait at an extra station starts earlier')
        if not want:
            out.append('mode from but no wait at an extra station inside W')
    elif 'night_extra_from' in it or 'night_extra_from_abs' in it:
        out.append(f'night_extra_from given with mode {m}')
    return out


def check_options(ctx, opt, name='options'):
    """-> (errors, warnings, n_itineraries_checked) for an options JSON."""
    errors, warnings, n = [], [], 0
    if (opt.get('from'), opt.get('to')) != (ctx.geo.R[0], ctx.geo.R[-1]):
        errors.append(f'[{name}] from/to do not match the route direction')
    prev = None
    for k, op in enumerate(opt.get('options', []), 1):
        it = op['itinerary']
        e, w = check_itinerary(ctx, it, f'{name} option {k}')
        errors += e
        warnings += w
        n += 1
        if not it.get('feasible'):
            errors.append(f'[{name} option {k}] listed option is infeasible')
            continue
        if (op.get('dep_abs'), op.get('arr_abs')) != (it['start']['abs'], it['end']['abs']):
            errors.append(f'[{name} option {k}] option dep/arr {op.get("dep")}→{op.get("arr")} differ from its '
                          f'itinerary {it["start"]["time"]}→{it["end"]["time"]}')
        if op.get('dep') != stamp(op['dep_abs']) or op.get('arr') != stamp(op['arr_abs']):
            errors.append(f'[{name} option {k}] dep/arr strings do not match the absolute times')
        if op.get('duration_min') != op['arr_abs'] - op['dep_abs']:
            errors.append(f'[{name} option {k}] duration wrong')
        if prev is not None and not (op['dep_abs'] > prev[0] and op['arr_abs'] > prev[1]):
            errors.append(f'[{name} option {k}] not Pareto-ordered against option {k - 1} (later departure must '
                          f'arrive later)')
        prev = (op['dep_abs'], op['arr_abs'])
        rb = op.get('robust_x2')
        if rb and rb.get('feasible'):
            e, w = check_itinerary(ctx.scaled(2), rb, f'{name} option {k} robust×2')
            errors += e
            warnings += w
            n += 1
            if rb['start']['abs'] != op['dep_abs']:
                errors.append(f'[{name} option {k} robust×2] does not start with the same first departure')
            if rb['end']['abs'] < op['arr_abs']:
                errors.append(f'[{name} option {k} robust×2] arrives earlier than the normal itinerary')
    # the option list must be exactly the Pareto front of the listed feasible departures
    fd = [(x['dep_abs'], x['arr_abs']) for x in opt.get('feasible_departures', [])]
    front, best = [], BIG
    for d, a in sorted(fd, key=lambda x: (-x[0], x[1])):
        if a < best:
            front.append((d, a))
            best = a
    got = [(op['dep_abs'], op['arr_abs']) for op in opt.get('options', [])]
    if sorted(front) != got:
        errors.append(f'[{name}] options are not the Pareto front of feasible_departures: {got} vs {sorted(front)}')
    if opt.get('n_options') != len(got):
        errors.append(f'[{name}] n_options wrong')
    for label in ('robust_x2_pareto',):
        rp = [(x['dep_abs'], x['arr_abs']) for x in opt.get(label, [])]
        if any(not (b[0] > a[0] and b[1] > a[1]) for a, b in zip(rp, rp[1:])):
            errors.append(f'[{name}] {label} is not Pareto-ordered')
    return errors, warnings, n


def check_plans(ctx, doc, name='plans', ref=None):
    """'departures' output of schedule.py: every plan is an itinerary (checked like any other); with a reference
    search additionally (a) the plan's arrival is the earliest possible for boarding exactly its first train,
    (b) every per-transfer 'if missed' arrival and (for fully analysed plans) the latest departures that keep the
    arrival / still complete the trip are recomputed from that station state.  -> (errors, warnings, n)"""
    errors, warnings, n = [], [], 0
    R = ctx.geo.R
    for k, it in enumerate(doc.get('plans', []), 1):
        tag = f'{name} plan {k} ({it.get("start", {}).get("time")})'
        e, w = check_itinerary(ctx, it, tag)
        errors += e
        warnings += w
        n += 1
        if e or ref is None:
            continue
        d, a = it['start']['abs'], it['end']['abs']
        b = ref.run(d, d)['best']
        if b != a:
            errors.append(f'[{tag}] reference: earliest arrival boarding at {stamp(d)} is '
                          f'{stamp(b) if b is not None else "infeasible"}, plan says {stamp(a)}')
        legs = it['legs']
        for j, t in enumerate(it['transfers']):
            la, lb = legs[j], legs[j + 1]
            rail = la.get('rail_out')
            if not rail or short(rail) != la['railway'].split('→')[-1]:
                errors.append(f'[{tag}] transfer {j + 1}: rail_out {rail!r} does not match the leg railway')
                continue
            i0 = ctx.geo.pos[lb['from']]
            st = (i0, la['arr_abs'], rail)
            best = lambda m: ref.run(m, init=st)['best']
            got = best(lb['dep_abs'] + 1)
            if got != t.get('if_missed_arrival_abs'):
                errors.append(f'[{tag}] transfer {j + 1} at {t["sid"]}: if missed, reference arrival is '
                              f'{stamp(got) if got is not None else "infeasible"}, plan says '
                              f'{t.get("if_missed_arrival")}')
            if (got is None) != bool(t.get('critical')) or (got is not None and got > a) != bool(t.get('delaying')):
                errors.append(f'[{tag}] transfer {j + 1}: critical/delaying flags wrong')
            if 'latest_dep_same_arrival_abs' in t:
                deps = sorted({dep for dep, *_ in ref.board[i0] if dep >= lb['dep_abs']})
                for key, ok in (('latest_dep_same_arrival_abs', lambda v: v is not None and v <= a),
                                ('latest_dep_feasible_abs', lambda v: v is not None)):
                    x = t[key]
                    if x not in deps or not ok(best(x)):
                        errors.append(f'[{tag}] transfer {j + 1}: {key} {stamp(x)} does not work in the reference')
                        continue
                    later = [y for y in deps if y > x]
                    if later and ok(best(later[0])):
                        errors.append(f'[{tag}] transfer {j + 1}: {key} {stamp(x)} is not the latest '
                                      f'({stamp(later[0])} works too)')
    return errors, warnings, n


# ------------------------------------------------------------------------------------------- reference search
class RefSearch:
    """Deliberately simple earliest-arrival search used as an oracle for src/schedule.py.

    Trains can only move forward along the route, so the route index is a topological order: stations are
    processed in route order and EVERY distinct arrival (time, arriving railway) is kept as a label - no
    dominance pruning, no connection scan, no special overnight labels.  A departure can be boarded iff the
    rider is already on that train, or some label satisfies the transfer-time and overnight rules literally.
    """

    def __init__(self, ctx):
        self.ctx = ctx
        geo = ctx.geo
        inst = []                                   # (record, day offset)
        index = {}
        for d in range(ctx.days):
            for r in ctx.raw.recs.values():
                if r.calendar != ctx.calendar or len(r.stops) < 2:
                    continue
                if 'LimitedExpress' in r.type and not ctx.allow_ltdexp:
                    continue
                if ctx.cancelled(r, 1440 * d):
                    continue
                index[(r.id, d)] = len(inst)
                inst.append((r, 1440 * d))
        for r in ctx.synth.values():
            if 'LimitedExpress' in r.type and not ctx.allow_ltdexp:
                continue
            index[(r.id, 0)] = len(inst)
            inst.append((r, 0))
        self.inst = inst
        self.cont = {}                              # instance -> instances continuing the same train
        for (rid, d), n in index.items():
            r = inst[n][0]
            c = [index[(b.id, d)] for b in ctx.cont(r) if (b.id, d) in index]
            if c:
                self.cont[n] = c
        self.board = [[] for _ in geo.R]            # route index -> [(dep, instance, stop index, to index, arr)]
        for n, (r, off) in enumerate(inst):
            for k in range(len(r.stops) - 1):
                x, y = r.stops[k][0], r.stops[k + 1][0]
                if x is None or y is None or geo.hop(x, y, r.railway):
                    continue
                if not r.synthetic and (x in ctx.suspended or y in ctx.suspended):
                    continue
                self.board[geo.pos[x]].append((r.stops[k][2] + off, n, k, geo.pos[y], r.stops[k + 1][1] + off))
        self.n_hops = sum(len(b) for b in self.board)

    def run(self, start, latest_board=BIG, trace=False, init=None):
        """-> dict(best, labels[i] = sorted [(t, railway)], pred) ; best = earliest arrival at the last station.
        init = (i0, t, railway): the rider stands at route index i0 since t (arrived by `railway`) and may board
        there only trains departing >= start (transfer time and overnight rule apply); no boarding at R[0]."""
        ctx, geo = self.ctx, self.ctx.geo
        R, Ws, We, A, need = geo.R, ctx.Ws, ctx.We, ctx.A, ctx.mt.need
        labels = [set() for _ in R]
        if init is not None:
            labels[init[0]].add((init[1], init[2]))
        aboard = {}                                  # (instance, stop index) -> previous (instance, stop index)
        how = {}                                     # (instance, k) -> label used to board, or ('on', prev)
        made = {}                                    # (i, t, railway) -> (instance, k) hop that produced it
        for i in range(len(R) - 1):
            s = R[i]
            labs = sorted(labels[i])
            for dep, n, k, j, arr in self.board[i]:
                rail = self.inst[n][0].railway
                ok = False
                if (n, k) in aboard:
                    ok = True
                    how[(n, k)] = ('on', aboard[(n, k)])
                elif i == 0 and init is None:
                    ok = start <= dep <= latest_board
                    if ok:
                        how[(n, k)] = ('start', None)
                else:
                    if init is not None and i == init[0] and dep < start:
                        continue
                    for t, r_in in labs:
                        if t > dep:
                            break
                        if t + need(s, r_in, rail) > dep:
                            continue
                        if t < We and dep > Ws and s not in A:      # waiting [t, dep] would intersect W
                            continue
                        ok = True
                        how[(n, k)] = ('xfer', (i, t, r_in))
                        break
                if not ok:
                    continue
                labels[j].add((arr, rail))
                made.setdefault((j, arr, rail), (n, k))
                r = self.inst[n][0]
                if k + 1 < len(r.stops) - 1:
                    aboard.setdefault((n, k + 1), (n, k))
                else:
                    for b in self.cont.get(n, ()):
                        aboard.setdefault((b, 0), (n, k))
        out = {'labels': [sorted(l) for l in labels]}
        last = out['labels'][-1]
        out['best'] = last[0][0] if last else None
        if trace and last:
            out['legs'] = self._trace(how, made, (len(R) - 1, last[0][0], last[0][1]))
        return out

    def _trace(self, how, made, label):
        R = self.ctx.geo.R
        legs = []
        while label is not None:
            n, k = made[label]
            end = (n, k + 1)
            while how[(n, k)][0] == 'on':
                n, k = how[(n, k)][1]
            r, off = self.inst[n]
            er, eoff = self.inst[end[0]]
            legs.append({'from': r.stops[k][0], 'dep': stamp(r.stops[k][2] + off), 'to': R[label[0]],
                         'arr': stamp(label[1]), 'train_id': r.id + (f'@+{off}' if off else ''),
                         'last_record': er.id})
            label = how[(n, k)][1] if how[(n, k)][0] == 'xfer' else None
        return legs[::-1]


# ------------------------------------------------------------------------------------------- CLI
def ctx_for(doc, args, cache):
    fl = doc.get('flags', {})
    reverse = doc.get('direction') == 'reverse'
    if args.no_allnight:
        allnight = False
    elif args.with_allnight:
        allnight = True
    else:
        allnight = fl.get('allnight', True)
    pick = lambda cli, key, dflt: cli if cli is not None else fl.get(key, dflt)
    extra = NP.extra_stations(fl, NP.parse_override(getattr(args, 'night_extra_stations', None)))
    return Ctx(args.route, reverse, calendar=pick(args.calendar, 'calendar', 'SaturdayHoliday'),
               days=pick(args.days, 'days', 2), allnight=allnight,
               allow_ltdexp=args.allow_ltdexp or fl.get('allow_ltdexp', False),
               w_start=clock(pick(args.w_start, 'w_start', '25:15')), w_end=clock(pick(args.w_end, 'w_end', '28:15')),
               transfers_path=args.transfers or (os.path.join(ROOT, fl['transfers']) if fl.get('transfers') else None),
               allnight_path=args.allnight or (os.path.join(ROOT, fl['allnight_file']) if fl.get('allnight_file')
                                               else None),
               scale=pick(args.min_transfer_scale, 'min_transfer_scale', 1.0),
               default_transfer=pick(args.default_transfer, 'default_transfer', None),
               net=cache.get('net'), raw=cache.get('raw'), night_extra=extra)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('files', nargs='+')
    ap.add_argument('--route', default=os.path.join(ROOT, 'out/routes/mf001.json'))
    ap.add_argument('--no-allnight', action='store_true')
    ap.add_argument('--with-allnight', action='store_true')
    ap.add_argument('--allow-ltdexp', action='store_true')
    ap.add_argument('--w-start')
    ap.add_argument('--w-end')
    ap.add_argument('--days', type=int)
    ap.add_argument('--calendar')
    ap.add_argument('--transfers')
    ap.add_argument('--allnight')
    ap.add_argument('--min-transfer-scale', type=float)
    ap.add_argument('--default-transfer', type=int)
    ap.add_argument('--ref', action='store_true', help='also recompute earliest arrivals with the reference search')
    ap.add_argument('-v', '--verbose', action='store_true', help='print warnings too')
    ap.add_argument('--night-extra-stations', help=NP.HELP)
    args = ap.parse_args(argv)
    cache, bad = {}, 0
    for path in args.files:
        doc = json.load(open(path, encoding='utf-8'))
        try:
            ctx = ctx_for(doc, args, cache)
        except ValueError as e:       # e.g. flags.night_wait_extra names a station this tree's policy does not list
            bad += 1
            print(f'FAIL {os.path.basename(path)}: cannot set up the check: {e}')
            continue
        cache['net'], cache['raw'] = ctx.net, ctx.raw
        if ctx.raw.anomalies:
            print(f'NOTE raw records with odd times: {ctx.raw.anomalies[:5]}')
        label = os.path.basename(path)
        if 'plans' in doc:
            errors, warnings, n = check_plans(ctx, doc, label, RefSearch(ctx) if args.ref else None)
            what = f'{n} plans' + (' (+ reference: arrivals, if-missed, latest departures)' if args.ref else '')
        elif 'options' in doc:
            errors, warnings, n = check_options(ctx, doc, label)
            what = f'{n} itineraries ({len(doc["options"])} options)'
        else:
            errors, warnings = check_itinerary(ctx, doc, label)
            what = '1 itinerary' if doc.get('feasible') else 'infeasible result (nothing to replay)'
        if args.ref and 'plans' not in doc:
            ref = RefSearch(ctx)
            if 'options' in doc:
                until = clock(doc['window'][1][6:]) + 1440 * (doc['window'][1][:5] != stamp(0)[:5])
                frm = clock(doc['window'][0][6:]) + 1440 * (doc['window'][0][:5] != stamp(0)[:5])
                for k, op in enumerate(doc['options'], 1):
                    b = ref.run(op['dep_abs'], until)['best']
                    if b != op['arr_abs']:
                        errors.append(f'[{label} option {k}] reference search: earliest arrival for departures '
                                      f'{op["dep"]}–{stamp(until)} is {stamp(b) if b is not None else "infeasible"}, '
                                      f'not {op["arr"]}')
                if not doc['options']:
                    b = ref.run(frm, until)['best']
                    if b is not None:
                        errors.append(f'[{label}] reference search finds an itinerary arriving {stamp(b)} although '
                                      f'none is listed')
            else:
                b = ref.run(doc['search_start_abs'])['best']
                mine = doc['end']['abs'] if doc.get('feasible') else None
                if doc.get('feasible') and b is not None and b > mine:
                    errors.append(f'[{label}] reference search cannot arrive before {stamp(b)}; itinerary says {stamp(mine)}')
                if b is not None and (mine is None or b < mine):
                    warnings.append(f'[{label}] reference search arrives {stamp(b)} (the file may have been made '
                                    f'with a --latest-board limit)')
            what += ' + reference search'
        bad += bool(errors)
        fl = f'night={os.path.relpath(ctx.night_file, ROOT) if ctx.night_file else None}' + \
            (f' night_extra={",".join(sorted(ctx.extra))}' if ctx.extra else '') + f' ltdexp={ctx.allow_ltdexp} W={stamp(ctx.Ws)}–{stamp(ctx.We)} scale={ctx.mt.scale}'
        print(f'{"FAIL" if errors else "OK  "} {label}: {doc.get("direction")} {ctx.geo.R[0]}→{ctx.geo.R[-1]}, '
              f'{what}, {len(errors)} error(s), {len(warnings)} warning(s)  [{fl}]')
        for e in errors:
            print('   ERROR', e)
        if args.verbose:
            for w in warnings:
                print('   warn ', w)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
