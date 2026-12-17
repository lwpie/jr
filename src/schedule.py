#!/usr/bin/env python3
"""Fixed-route scheduler: real-timetable itineraries that ride exactly along a route (大回り乗車).

Time axis: absolute minutes since day-0 00:00 (day 0 = 2026-12-31, day 1 = 2027-01-01; both run the
SaturdayHoliday timetable; day-1 trains are the day-0 timetable shifted by +1440).  New-Year night trains come
from a night file (--allnight): default data/allnight_official.json (OFFICIAL JR East timetable, built by
src/build_allnight_official.py) if it exists, else the placeholder data/allnight_trains.json (src/build_allnight.py);
the file used is printed.  A night file holds
  trains         extra trains (absolute minutes; optional next/prev = same physical train continuing)
  replacements   time-changed (時変) trains: a train record + cancel {number, day, railways}
  cancellations  {number, day, railways}: regular instances that do not run (slot taken by an extra train)
  allnight_stations
Cancel semantics: every regular record with that number (and, if given, one of those railways) is dropped from
service day `day` (0 = 12/31, 1 = 1/1; records of a service day keep their after-midnight times >= 24:00); the
replacement records are added like extra trains.

Riding rules
 1. Forward only along R.  A train hop x -> next stop y is usable iff pos(y) > pos(x) and the distance along
    R between them equals the shortest-path distance x..y in the station graph (0.1 km precision).
    Exception: the few non-stop hops listed in HOP_VIA really run over a longer track (湘南新宿ライン
    赤羽-池袋 via 田端, 宇都宮/高崎線 上野-赤羽 via 尾久, ...); they are usable iff R follows that real path.
    HOP_VIA_RAILWAY does the same for one railway only (since 2026-12-10: しもうさ号 大宮-武蔵浦和 and むさしの号 大宮-北朝霞
    count as via 浦和・南浦和, while 埼京線 trains between the same stations ride via 与野本町); it is looked up
    first, with the railway of the train record.
 2. Consecutive usable hops of one physical train (incl. records linked by nt/pt with the same junction sid)
    form a trip: staying on board needs no transfer time.  A non-usable hop ends the trip for good.
 3. A change of train at s needs min_transfer(s, arriving railway, departing railway) minutes
    (data/transfer_times.json).  No transfer time for the first boarding at R[0].
 4. Limited expresses: --ltdexp no (default: excluded) | all (= --allow-ltdexp: usable like any train) | tb (usable
    only in a turn-back interpretation of a hop: E-in, E-out, E-back, E-exit, E-chain; never as an M hop or the J2
    copy of one; without turn-backs = no).
 5. Overnight window W = [w_start, w_end]: waiting at station s during any part of W is only allowed if s is
    in the all-night station set A.  A wait [arr, dep] "intersects" W iff arr < w_end and dep > w_start
    (touching an end point is fine).  Being on a train during W is always fine.  Exact via two labels per
    (route index, arriving railway): earliest arrival, and earliest arrival >= w_end.
    A = the night file's allnight_stations (JR's announced all-night sections) + the overnight-wait policy
    data/night_wait_extra.json: every station there with "enabled": true (拝島 by default: outside the announced
    sections, waiting there judged very likely possible by the project owner).  --night-extra PATH reads another
    policy file, --no-night-extra adds none (= the strict reading; --no-allnight implies none).  Every output
    records the applied list as flags.night_wait_extra (also when empty).  When the list is not empty, transfer rows
    gain night_extra_station (allnight_station keeps the meaning "waiting allowed in W"), overnight gains
    night_extra_station (also per station piece), explain gains furthest_is_night_extra_station, and the Markdown
    reports mark such stations with ☆ instead of ★.  With an empty list the output is as before apart from the flag.
    Tie-break (plan_search; every search that produces a PLAN = an itinerary that is exported, printed or compared
    leg by leg): a plan leans on an extra station only when that improves the result, and then as late as possible.
      FULL = the search with the extra stations in A.  Its arrival is the result (feasibility, earliest arrival,
        profile counts, Pareto sets do not depend on the tie-break).
      no route position at an extra station (or FULL infeasible): the FULL plan            -> mode 'none'
      STRICT = the search without the extra stations; same arrival as FULL: the STRICT plan (= the plan of the
        strict reading for the same inputs)                                                 -> mode 'strict-equal'
      else thresholds: for a minute tau in (w_start, w_end) a wait [arr, dep] at an extra station is allowed iff
        dep <= w_start or arr >= tau (the second label is "earliest arrival >= thr[position]", thr = w_end at the
        other positions and tau at the extra stations).  The arrival is monotone in tau; the largest integer tau
        whose arrival equals FULL's is found by binary search and its plan used           -> mode 'from', tau
      no tau in (w_start, w_end) reaches FULL's arrival: the FULL plan                      -> mode 'full'
      The rule minimises when the reliance on an extra station STARTS (tau), not how many minutes of W are spent
      there: among the plans with FULL's arrival that are valid at that tau, the threshold search returns its own
      earliest-arrival plan, which may wait longer at an extra station than another valid one (e.g. stay at the
      extra station until a later through train instead of moving on to an announced station and waiting there).
    Analyses attached to a plan (profile, miss analysis, latest departures, robust_x2, explain) use the FULL rule.
    With a non-empty list every itinerary gains night_extra_use (the plan's waits at an extra station that
    intersect W: station, arr, dep, minutes_inside_W; [] = none), night_extra_mode and, for 'from',
    night_extra_from (tau); an itinerary of a plain search (an analysis) is marked 'full' ('none' without an extra
    station on the route).  The Markdown reports state the mode in one line.

Turn-back specials (区間外乗車, 旅客営業規則 第160条の2 / 第160条の4第2項; --turnback a|grey, default off)
 With --turnback off everything above holds unchanged and the JSON output is the same as without the option.
 Otherwise the rules of --tb-rules (data/turnback_rules.json, read generically) are matched against R in riding
 order: an instance matches if its pattern core (without '^'/'$') or the reversed core is a contiguous slice of R;
 '^' / '$' = that end of the core must be a terminus of R.  grade 'a' rules are used with --turnback a, 'a' and
 'grey' (尾久問題) with grey.  The section J, z1..zk (J = junction = route index j) is cut before its first station
 that lies on R (--tb-overlap forbid, default), before its first station equal to R[0] or R[n-1] (ends), or kept
 (allow); nothing left -> instance dropped; with ends / allow the kept section's stations on R are reported as
 overlap_stations.  Overlap level of a section part J, z1..zm (m = apex): 3 = some z_i (i <= m) is R[0] or R[n-1];
 else 2 = some edge (J,z1), .., (z_{m-1},z_m) is an edge of R; else 1 = some z_i is on R; else 0.  So forbid
 keeps level 0, ends levels 0-2, allow everything.  One excursion per (j, z1): kind any > pass, grade a > grey,
 longer section.
 Compound instances (pre_section) are NOT supported: they are listed under turnback_cfg.unsupported, never used.
 Positions: main 0..n-1 (= route indices), per excursion and copy c out-positions O[m] (m = 1..k), back-positions
 B[m] (m = 1..k-1; B[k] = O[k], the apex) and one J2 ("at J after the excursion").  kind 'pass' (第160条の4) has
 two copies: P = entered on a train running through J without stopping, S = entered on a train stopping at J (or
 boarded at J); copy S may not leave on a train that stops at J.  A hop x -> y is usable with station sequence S if
 S equals the HOP_VIA path or its length equals the shortest distance x..y (rule 1):
   M      main p -> main q                    S = R[p..q]
   E-in   main p<=j -> O[m]                   S = R[p..j] + z1..zm        (copy P if p < j, S if p == j)
   E-out  O[a] -> O[b], a < b                 S = za..zb
   E-back B[a] -> B[b], a > b                 S = za..zb (backwards)
   E-exit B[m] -> J2 (q == j) / main q > j    S = zm..z1 + R[j..q]        (copy S: only q > j)
   J2     every M hop leaving main j also leaves J2
   E-in from J2: every E-in hop main j1 -> O[e2, P, m] of an excursion e2 with j2 > j1 also leaves J2[e1] of
          every excursion e1 at j1 (after e1, board or stay on a train that runs on into the section of e2)
   E-chain B[e1, c1, a] -> O[e2, c2, b], j1 < j2  S = za..z1 (e1) + R[j1..j2] + z1..zb (e2)  (one hop from a
          section into a later one: leaves e1 by passing j1 (both copies), enters e2 by passing j2: copy P)
 Standing at O[m] the rider may turn round (the label also counts at B[m]).  Every hop into a section starts at
 route index < j or at main j itself, so there is no hop back into a section from J2 or from main q > j: each
 excursion is ridden at most once and can always be skipped.  Staying on board needs equal positions (arrive at J2,
 continue with the J2 copy of an M hop or an E-in hop from J2) and never spans the out -> back reversal (not even
 for linked records or at the apex): an E-in / E-out / E-chain hop may not be followed on board by an E-back /
 E-exit / E-chain hop.  The trip starts at main 0 (E-in hops when j == 0) and
 ends at main n-1 or at J2 of an excursion with j == n-1.  Transfer times and the overnight rule use the
 position's station.  --tb-require iid[@apex],...: that excursion must be ridden out to the apex (default: far end
 of the cut section): the section ends there, no turn-round, no hop leaves main j or passes it on the main route
 (also E-in / E-exit hops of other excursions spanning j; J2 copies of the required excursion stay), other
 excursions at the same junction are dropped, and with j == n-1 only its J2 is a target.  --tb-disable iid,...
 ignores instances (a rule id disables all its instances).
 Extra output (only with --turnback a|grey): legs[].from_off/to_off (end inside a section), tb (iid when the leg
 rides a section hop, '+'-joined in riding order when it touches two), tb_part (out | back | link = both),
 from_pos/to_pos (position ids), hop_kinds, ltdexp (a limited express); from_idx/to_idx = j for section positions
 and J2; km = stations actually ridden.  transfers[].off_route.
 Top level: turnback_cfg {mode, overlap, rules, matched[] (with overlap_level of the kept section), unsupported[],
 dropped[], required[], disabled[]}, turnbacks[] {iid, rule_id, article, kind, grade, junction, junction_idx, apex,
 out_km, extra_km, overlap_stations, overlap_level (of the part ridden, J..apex), legs}, max_overlap_level (0 if
 none), ltdexp_legs, ridden_km = total_km + sum(extra_km).  flags gains turnback/tb_*/ltdexp keys.

Usage (run with -I):
  schedule.py plan    <route.json> [--reverse] [--start 04:00] [flags] [--out it.json]
  schedule.py options <route.json> [--reverse] [--from 04:00 --until 16:00] [flags] [--out options.json]
  schedule.py explain <route.json> [--reverse] [--start 04:00] [flags]
  schedule.py departures <route.json> [--reverse] [--from 04:00 --until 16:00] [flags] [--out plans.json]
                      [--md plans.md] [--options-json options.json] [--choose HH:MM] [--full-all]
        every feasible first departure -> its full earliest-arrival itinerary (the selectable plans) with, per
        transfer, what happens if the booked train is missed (next possible train: new arrival or infeasible);
        the recommended plan (and every Pareto option) also gets the latest departure per transfer station that
        keeps the planned arrival / that still completes the trip.
  schedule.py render  <itinerary-or-options-or-plans.json>
  schedule.py turnbacks <route.json> [--reverse] [--turnback a|grey (default here: grey)] [--tb-overlap allow]
        the turn-back instances the route can use (JSON; no timetable needed)
flags: --min-transfer-scale 1.0 --default-transfer 4 --w-start 25:15 --w-end 28:15 --no-allnight
       --night-extra PATH | --no-night-extra
       --allow-ltdexp | --ltdexp no|tb|all --days 2 --calendar SaturdayHoliday --transfers PATH --allnight PATH
       --jobs 8 --turnback off|a|grey --tb-overlap forbid|ends|allow --tb-rules PATH --tb-require LIST
       --tb-disable LIST
Python API: Route(stations, net, rid, reverse, tb=TBConfig(mode, overlap, rules, require, disable)),
Hops(route, day_sets, allow_ltdexp=False|True|'no'|'tb'|'all'); everything else (search, build_itinerary,
plan_for, departures, options, explain) takes the route from Hops.route.
"""
import argparse, bisect, datetime, heapq, json, math, os, sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PQ = os.path.join(ROOT, 'data/parquet')
DEF_TRANSFERS = os.path.join(ROOT, 'data/transfer_times.json')
DEF_ALLNIGHT_OFFICIAL = os.path.join(ROOT, 'data/allnight_official.json')
DEF_ALLNIGHT_PLACEHOLDER = os.path.join(ROOT, 'data/allnight_trains.json')
DEF_ALLNIGHT = DEF_ALLNIGHT_OFFICIAL if os.path.exists(DEF_ALLNIGHT_OFFICIAL) else DEF_ALLNIGHT_PLACEHOLDER
# overnight-wait policy: stations outside JR's announced all-night sections where waiting in W is allowed (rule 5)
DEF_NIGHT_EXTRA = os.path.join(ROOT, 'data/night_wait_extra.json')
DATE0 = datetime.date(2026, 12, 31)
INF = 1 << 30


# ----------------------------------------------------------------------------- time helpers
def pmin(s):
    """'HH:MM' (HH may be >= 24) -> minutes."""
    if isinstance(s, int):
        return s
    h, m = s.split(':')
    return int(h) * 60 + int(m)


def hm(m):
    return f'{m // 60:02d}:{m % 60:02d}'


def fmt(m, date0=DATE0):
    if m is None:
        return '-'
    d, r = divmod(m, 1440)
    day = date0 + datetime.timedelta(days=d)
    return f'{day.month:02d}/{day.day:02d} {hm(r)}'


def short_rail(r):
    return r.split('.', 1)[1] if r and r.startswith('JR-East.') else (r or '')


# ----------------------------------------------------------------------------- network / route
# Non-stop hops whose real track is NOT the shortest path of the fare graph (rule 1 would misjudge them):
# (stop, next stop) -> waypoints of the path really travelled; valid in both directions.  Each waypoint pair
# is expanded with the (unique) shortest path.  Such a hop is usable iff the route follows exactly that path.
HOP_VIA = {
    ('赤羽', '池袋'): ('赤羽', '田端', '池袋'),             # 湘南新宿ライン: 東北貨物線+山手貨物線 (王子・田端・駒込), not 赤羽線
    ('浦和', '池袋'): ('浦和', '赤羽', '田端', '池袋'),     # same track, limited expresses not calling at 赤羽
    # 特急 犬吠初日の出3号 (9342M, 1/1 only, night file): 大宮 - 浦和 (stop) - 新宿, not calling at 赤羽 / 池袋.  JR files
    # it at 浦和 under the 湘南新宿ライン (南行): the same track as the two entries above, then 池袋-新宿.  The part
    # 赤羽-田端-池袋 is not printed on JR's page (no stop there); it follows from the line the train is filed under.
    # No other record of either calendar or of the night file runs non-stop 浦和-新宿 (checked 2026-12-17).
    ('浦和', '新宿'): ('浦和', '赤羽', '田端', '池袋', '新宿'),
    ('上野', '赤羽'): ('上野', '尾久', '赤羽'),             # 宇都宮・高崎線 rapid/ltd-exp: always via 尾久, not 王子
    ('渋谷', '東京'): ('渋谷', '品川', '東京'),             # 成田エクスプレス: 山手貨物線 → 品川 → 東京
    ('東京', '海浜幕張'): ('東京', '二俣新町', '海浜幕張'),  # 京葉線 ltd-exp (ties with 総武線+西船橋-南船橋)
    ('東京', '蘇我'): ('東京', '二俣新町', '蘇我'),
}
# The same for hops whose path depends on the RAILWAY of the train: connecting-track services share both end stops
# with ordinary trains of another alignment that run non-stop between them too, so the exception may only apply to
# that railway.  (railway id, stop, next stop) -> waypoints (expanded like HOP_VIA); valid in both directions;
# looked up before HOP_VIA when the caller passes the railway (Route.usable / interps, Hops); a caller without a
# railway (Network.via(x, y), e.g. src/sweep.py, src/variant_turnback.py) gets HOP_VIA / rule 1 as before.
# Sources: research/rules.md R15 (+ lines ~538-539: JR East's answer reported in wikiwiki.jp/omawari 「貨物線を走行
# する列車の経路」: しもうさ号・むさしの号 count as 南浦和・浦和経由).  The gap was found in the 2026-12-10
# cross-validation against another enthusiast's independent project; every non-stop hop of both calendars and of the
# night file was then scanned; the cases found are the entries below.  Tests: tests/test_schedule.py
# TestRailwayHopVia; independent copy: tests/validate_itinerary.py REAL_PATH_BY_RAILWAY.
HOP_VIA_RAILWAY = {
    # しもうさ号 大宮-武蔵浦和 (東北貨物線, 別所 connecting track): fare path 大宮-浦和-南浦和-武蔵浦和 9.7 km, not the
    # 埼京線 alignment via 与野本町 (7.4 km) that 埼京線 trains (JR-East.SaikyoKawagoe, weekday) ride non-stop
    ('JR-East.MusashinoNishiUrawaBranch', '大宮', '武蔵浦和'): ('大宮', '浦和', '南浦和', '武蔵浦和'),
    # むさしの号 大宮-北朝霞: 大宮-浦和-南浦和-武蔵浦和-西浦和-北朝霞 16.7 km, not via 与野本町 (14.4 km)
    ('JR-East.MusashinoOmiyaBranch', '大宮', '北朝霞'): ('大宮', '浦和', '南浦和', '武蔵浦和', '北朝霞'),
    # 湘南新宿ライン tracks 大宮-池袋 without calling at 浦和 / 赤羽 (特急あかぎ 6号, weekday only): 東北線 to 赤羽,
    # then 東北貨物線 + 山手貨物線 via 田端 as the HOP_VIA entries above (rules.md R13); 埼京線 trains do not run
    # non-stop 大宮-池袋, but they would ride via 武蔵浦和 and 十条, hence railway-specific
    ('JR-East.ShonanShinjuku', '大宮', '池袋'): ('大宮', '浦和', '赤羽', '田端', '池袋'),
    # 特急湘南 大崎-藤沢 (railway id = 大崎支線, weekday only): leaves 大崎 by the 大崎支線 = 大崎-品川-西大井 for fares
    # (R11), then 品鶴線 to 鶴見 and 東海道線 横浜-藤沢 (R12; the tariff path is the same if it used the 東海道貨物線)
    ('JR-East.OsakiBranch', '大崎', '藤沢'): ('大崎', '品川', '西大井', '新川崎', '鶴見', '横浜', '藤沢'),
}


def hop_via_railway_key(x, y, railway):
    """railway if HOP_VIA_RAILWAY lists the hop x-y (either direction) for that railway, else None (the hop's path
    does not depend on the railway)"""
    if railway is None or not HOP_VIA_RAILWAY:
        return None
    return railway if (railway, x, y) in HOP_VIA_RAILWAY or (railway, y, x) in HOP_VIA_RAILWAY else None


class Network:
    def __init__(self, segments):
        """segments: iterable of (a, b, km10:int)."""
        self.adj = defaultdict(dict)
        for a, b, k in segments:
            if b not in self.adj[a] or k < self.adj[a][b]:
                self.adj[a][b] = k
                self.adj[b][a] = k
        self._sp = {}
        self._via = {}

    def sp_path(self, x, y):
        """The shortest path x..y as a station list; ValueError if unreachable or not unique."""
        d = self.dist_from(x)
        if y not in d:
            raise ValueError(f'{y} is not reachable from {x}')
        path = [y]
        while path[-1] != x:
            u = path[-1]
            prev = [v for v, w in self.adj[u].items() if d.get(v, INF) + w == d[u]]
            if len(prev) != 1:
                raise ValueError(f'shortest path {x}..{y} is not unique at {u}')
            path.append(prev[0])
        return path[::-1]

    def via(self, x, y, railway=None):
        """Real path of a non-stop hop x->y of a train of `railway` listed in HOP_VIA_RAILWAY, else in HOP_VIA (either
        direction), else None."""
        rk = hop_via_railway_key(x, y, railway)
        k = (x, y) if rk is None else (x, y, rk)
        if k not in self._via:
            if rk is not None:
                way, rev = HOP_VIA_RAILWAY.get((rk, x, y)), False
                if way is None:
                    way, rev = HOP_VIA_RAILWAY[(rk, y, x)], True
            else:
                way, rev = HOP_VIA.get((x, y)), False
                if way is None:
                    way, rev = HOP_VIA.get((y, x)), True
            path = None
            if way is not None and all(self.adj.get(s) for s in way):
                path = [way[0]]
                for a, b in zip(way, way[1:]):
                    path += self.sp_path(a, b)[1:]
                if rev:
                    path = path[::-1]
            self._via[k] = path
        return self._via[k]

    def dist_from(self, src):
        d = self._sp.get(src)
        if d is None:
            d = {src: 0}
            pq = [(0, src)]
            while pq:
                du, u = heapq.heappop(pq)
                if du > d[u]:
                    continue
                for v, w in self.adj[u].items():
                    nd = du + w
                    if nd < d.get(v, INF):
                        d[v] = nd
                        heapq.heappush(pq, (nd, v))
            self._sp[src] = d
        return d


def load_network():
    import duckdb
    rows = duckdb.connect().execute(f"select a, b, km from '{PQ}/tokyo_segments.parquet'").fetchall()
    return Network((a, b, int(round(km * 10))) for a, b, km in rows)


# ----------------------------------------------------------------------------- turn-back specials (区間外乗車)
DEF_TB_RULES = os.path.join(ROOT, 'data/turnback_rules.json')
TB_GRADES = {'off': (), 'a': ('a',), 'grey': ('a', 'grey')}
# hop kinds (Hops.hk): M = along the route, J2 = M hop boarded at J after an excursion, IN/OUT = towards the far end
# of a section, BACK/EXIT = towards the junction, CH = chained (from one section back over the route into a later one)
HK_M, HK_J2, HK_IN, HK_OUT, HK_BACK, HK_EXIT, HK_CH = range(7)
HK_NAMES = ('M', 'J2', 'E-in', 'E-out', 'E-back', 'E-exit', 'E-chain')
HK_SEC = (HK_IN, HK_OUT, HK_BACK, HK_EXIT, HK_CH)       # interpretations that ride a section
TB_OVERLAP = ('forbid', 'ends', 'allow')
LTDEXP = ('no', 'tb', 'all')
# position kinds (Route.pkind)
PK_MAIN, PK_OUT, PK_BACK, PK_J2 = range(4)


def tb_list(v):
    """'a,b' / ['a', 'b'] / None -> ['a', 'b']"""
    if not v:
        return []
    if isinstance(v, str):
        v = v.split(',')
    return [x.strip() for x in v if x and x.strip()]


class TBConfig:
    """Which turn-back specials the scheduler may use.  mode: off | a | grey (rule grades enabled), overlap: forbid |
    ends | allow (may a section run over stations of the route / over its first or last station), rules: path of
    data/turnback_rules.json (or the loaded dict), require: ['iid' | 'iid@Station'] (excursions that MUST be
    ridden, out to that apex), disable: [iid]."""

    def __init__(self, mode='off', overlap='forbid', rules=None, require=(), disable=()):
        if mode not in TB_GRADES:
            raise ValueError(f'turnback mode must be one of {sorted(TB_GRADES)}, not {mode!r}')
        if overlap not in TB_OVERLAP:
            raise ValueError(f'tb overlap must be one of {", ".join(TB_OVERLAP)}, not {overlap!r}')
        self.mode, self.overlap = mode, overlap
        self.rules_path = rules if isinstance(rules, str) else (DEF_TB_RULES if rules is None else None)
        self._rules = rules if isinstance(rules, dict) else None
        self.require, self.disable = tb_list(require), tb_list(disable)
        if mode == 'off' and (self.require or self.disable):
            raise ValueError('--tb-require / --tb-disable need --turnback a or grey')

    @property
    def on(self):
        return self.mode != 'off'

    def rules(self):
        if self._rules is None:
            with open(self.rules_path, encoding='utf-8') as f:
                self._rules = json.load(f)
        return self._rules

    def rules_name(self):
        if self.rules_path is None:
            return '(dict)'
        p = os.path.abspath(self.rules_path)
        return os.path.relpath(p, ROOT) if p.startswith(ROOT + os.sep) else p


class Excursion:
    """One usable turn-back: out from route index j (station J) along z[1..k] and back.  z[0] = J."""

    def __init__(self, inst, rule, j, z, net):
        self.iid, self.iids = inst['iid'], [inst['iid']]
        self.rule_id, self.article = rule['id'], rule.get('article')
        self.kind, self.grade = rule['kind'], rule['grade']
        self.j, self.junction, self.z = j, z[0], list(z)
        self.dz = [0]
        for a, b in zip(z, z[1:]):
            self.dz.append(self.dz[-1] + net.adj[a][b])
        self.required, self.overlap_stations = False, []
        self.ovl = [0] * len(self.z)        # overlap level of the part J..z[m] (set by match_turnbacks)
        self.copies = ('P', 'S') if self.kind == 'pass' else ('-',)
        self.O = self.B = self.J2 = None
        self.idx = -1

    @property
    def k(self):
        return len(self.z) - 1

    def cut(self, m):
        self.z, self.dz, self.ovl = self.z[:m + 1], self.dz[:m + 1], self.ovl[:m + 1]

    def info(self):
        return {'iid': self.iid, 'iids': self.iids, 'rule_id': self.rule_id, 'junction': self.junction,
                'junction_idx': self.j, 'section': self.z, 'kind': self.kind, 'grade': self.grade,
                'overlap_stations': self.overlap_stations, 'overlap_level': self.ovl[-1], 'required': self.required,
                'section_km': self.dz[-1] / 10}


def overlap_levels(z, R, pos):
    """overlap level (policy S1) of the section part z[0]..z[m] for every m (index 0: 0) on the route R:
    3 = some z_i (1 <= i <= m) is R[0] or R[-1]; 2 = some edge z_{i-1}-z_i (i <= m) is an edge of R; 1 = some z_i
    is on R; 0 = none."""
    n, out, lv = len(R), [0], 0
    for i in range(1, len(z)):
        p = pos.get(z[i])
        if p is not None:
            q = pos.get(z[i - 1])
            lv = max(lv, 3 if p in (0, n - 1) else 2 if q is not None and abs(p - q) == 1 else 1)
        out.append(lv)
    return out


def match_turnbacks(R, net, cfg):
    """S1: the excursions a route (riding order R) may use under cfg -> (excursions sorted by (j, z1), info dict)"""
    n, pos = len(R), {s: i for i, s in enumerate(R)}
    grades = TB_GRADES[cfg.mode]
    dis = set(cfg.disable)
    cand, unsupported, dropped, own = [], [], [], {}      # own: iid -> its own (cut) section
    for rule in cfg.rules()['rules']:
        if rule['grade'] not in grades:
            continue
        for inst in rule['instances']:
            iid = inst['iid']
            if iid in dis or rule['id'] in dis:
                continue
            pat = inst['pattern']
            head, tail = pat[0] == '^', pat[-1] == '$'
            core = [s for s in pat if s not in ('^', '$')]
            L = len(core)
            hits = set()
            i = pos.get(core[0])
            if i is not None and R[i:i + L] == core and (not head or i == 0) and (not tail or i + L - 1 == n - 1):
                hits.add(i)
            i = pos.get(core[-1])
            if i is not None and R[i:i + L] == core[::-1] and (not head or i + L - 1 == n - 1) and \
                    (not tail or i == 0):
                hits.add(i)
            if not hits:
                continue
            sec = inst['section']
            if sec[0] != inst['junction'] or inst['junction'] not in core:
                raise ValueError(f'turnback rule {iid}: section must start at the junction, which is in the pattern')
            for a, b in zip(sec, sec[1:]):
                if b not in net.adj.get(a, {}):
                    raise ValueError(f'turnback rule {iid}: section stations {a}-{b} are not adjacent')
            if 'pre_section' in inst or 'pre_junction' in inst:
                unsupported.append(iid)                 # compound instances are not modelled
                continue
            z = list(sec)
            ov = [s for s in z[1:] if s in pos]
            if cfg.overlap == 'forbid':
                m = next((m for m in range(1, len(z)) if z[m] in pos), len(z))
                z = z[:m]
                ov = []
                if len(z) < 2:
                    dropped.append({'iid': iid, 'reason': f'section starts on the route at {sec[1]} (overlap=forbid)'})
                    continue
            elif cfg.overlap == 'ends':
                m = next((m for m in range(1, len(z)) if z[m] in (R[0], R[-1])), len(z))
                z = z[:m]
                ov = [s for s in z[1:] if s in pos]
                if len(z) < 2:
                    dropped.append({'iid': iid, 'reason': f'section starts at the route end {sec[1]} (overlap=ends)'})
                    continue
            e = Excursion(inst, rule, pos[inst['junction']], z, net)
            e.overlap_stations = ov
            e.ovl = overlap_levels(z, R, pos)
            own[iid] = list(z)
            cand.append(e)
    # one excursion per (junction, first section station): any > pass, a > grey, longer section
    best = {}
    for e in cand:
        key = (e.j, e.z[1])
        b = best.get(key)
        if b is None:
            best[key] = e
            continue
        if (e.kind != 'any', e.grade != 'a', -e.k) < (b.kind != 'any', b.grade != 'a', -b.k):
            e.iids = b.iids + e.iids
            best[key] = e
        else:
            b.iids.append(e.iid)
    exc = sorted(best.values(), key=lambda e: (e.j, e.z[1]))
    # S5: required excursions
    required = []
    for item in cfg.require:
        iid, _, apex = item.partition('@')
        e = next((x for x in exc if iid in x.iids), None)
        if e is None:
            why = ('it is a compound instance (pre_section), which is not supported' if iid in unsupported else
                   f'its section was cut away by --tb-overlap {cfg.overlap}' if any(d['iid'] == iid for d in dropped) else
                   f'it does not match the route {R[0]}..{R[-1]} with --turnback {cfg.mode}')
            raise ValueError(f'--tb-require {item}: {why}')
        apex = apex or own[iid][-1]
        if apex not in e.z[1:]:
            raise ValueError(f'--tb-require {item}: {apex} is not in the section {"-".join(e.z)}')
        if e.required and e.z[-1] != apex:
            raise ValueError(f'--tb-require {item}: the same excursion is already required with apex {e.z[-1]}')
        if not e.required and any(x.required and x.j == e.j for x in exc):
            raise ValueError(f'--tb-require {item}: another required excursion uses the junction {e.junction}; '
                             'only one excursion per junction can be ridden')
        e.cut(e.z.index(apex))
        e.required = True
        required.append({'iid': iid, 'excursion': e.iid, 'junction': e.junction, 'apex': apex})
    exc = [e for e in exc if e.required or not any(x.required and x.j == e.j for x in exc)]
    for k, e in enumerate(exc):
        e.idx = k
    info = {'mode': cfg.mode, 'overlap': cfg.overlap, 'rules': cfg.rules_name(),
            'matched': [{'iid': e.iid, 'junction': e.junction, 'junction_idx': e.j, 'section': e.z, 'kind': e.kind,
                         'grade': e.grade, 'overlap_stations': e.overlap_stations, 'overlap_level': e.ovl[-1],
                         'iids': e.iids,
                         'rule_id': e.rule_id, 'required': e.required} for e in exc],
            'unsupported': unsupported, 'dropped': dropped, 'required': required, 'disabled': cfg.disable}
    return exc, info


class Route:
    def __init__(self, stations, net, rid='route', reverse=False, tb=None):
        """tb: TBConfig (None / mode off = ride exactly along the route)"""
        st = list(reversed(stations)) if reverse else list(stations)
        if len(set(st)) != len(st):
            raise ValueError('route is not a simple path')
        self.R, self.net, self.reverse = st, net, reverse
        self.id = rid
        self.pos = {s: i for i, s in enumerate(st)}
        self.cum = [0]
        for a, b in zip(st, st[1:]):
            k = net.adj[a].get(b)
            if k is None:
                raise ValueError(f'route stations {a}-{b} are not adjacent in the network')
            self.cum.append(self.cum[-1] + k)
        self._ic = {}
        self._rw = None
        n = len(st)
        # positions: 0..n-1 = route indices; then per excursion O/B positions per copy and J2
        self.pst, self.pidx, self.pkind = list(st), list(range(n)), [PK_MAIN] * n
        self.pexc, self.pm = [-1] * n, [0] * n
        self.twin = None
        self.tb, self.tb_info, self.exc = None, None, []
        if tb is not None and tb.on:
            self.tb = tb
            self.exc, self.tb_info = match_turnbacks(st, net, tb)
        if self.exc:
            self.twin = [-1] * n

        def add(s, i, kind, e, m):
            self.pst.append(s)
            self.pidx.append(i)
            self.pkind.append(kind)
            self.pexc.append(e)
            self.pm.append(m)
            if self.twin is not None:
                self.twin.append(-1)
            return len(self.pst) - 1
        for e in self.exc:
            e.O, e.B = {}, {}
            for c in e.copies:
                O = [None] + [add(e.z[m], e.j, PK_OUT, e.idx, m) for m in range(1, e.k + 1)]
                B = [None] + [add(e.z[m], e.j, PK_BACK, e.idx, m) for m in range(1, e.k)] + [O[e.k]]
                e.O[c], e.B[c] = O, B
                if not e.required:                    # standing turn-round inside the section
                    for m in range(1, e.k):
                        self.twin[O[m]] = B[m]
            e.J2 = add(e.junction, e.j, PK_J2, e.idx, 0)
        self.npos = len(self.pst)
        req_end = [e for e in self.exc if e.required and e.j == n - 1]
        self.targets = [e.J2 for e in req_end] if req_end else \
            [n - 1] + [e.J2 for e in self.exc if e.j == n - 1]
        self.istgt = bytearray(self.npos)
        for t in self.targets:
            self.istgt[t] = 1
        self.exc_at = defaultdict(list)
        self.zat = defaultdict(list)            # station -> [(excursion, m)] for section stations z[m], m >= 1
        for e in self.exc:
            self.exc_at[e.j].append(e)
            for m in range(1, e.k + 1):
                self.zat[e.z[m]].append((e, m))
        self.req_j = [e.j for e in self.exc if e.required]
        self._ics = {}

    def usable(self, x, y, railway=None):
        """-> (px, py) if the hop x->y (of a train of `railway`: HOP_VIA_RAILWAY) follows the route, else None."""
        px, py = self.pos.get(x), self.pos.get(y)
        if px is None or py is None or py <= px:
            return None
        via = self.net.via(x, y, railway)
        if via is not None:                      # known exception: the train does not take the shortest path
            return (px, py) if self.R[px:py + 1] == via else None
        if self.cum[py] - self.cum[px] != self.net.dist_from(x).get(y, INF):
            return None
        return px, py

    def _ok(self, x, y, km, seq):
        """S3: a hop x->y over the station sequence seq() of length km is usable (railway: self._rw, set by interps)"""
        via = self.net.via(x, y, self._rw)
        if via is not None:
            return seq() == via
        return km == self.net.dist_from(x).get(y, INF)

    def _blocked(self, fp, tp, kd, e):
        """S5: hops that would skip a required excursion"""
        a, b = self.pidx[fp], self.pidx[tp]
        for j in self.req_j:
            if a < j < b:
                return True
            if a == j and self.pkind[fp] == PK_MAIN and not (kd == HK_IN and self.exc[e].j == j):
                return True
        return False

    def interps(self, x, y, railway=None):
        """every interpretation of the train hop x -> y (of a train of `railway`) on this route: tuple of (from
        position, to position, km10, hop kind, excursion index or -1).  Without turn-backs: at most one M hop
        (= usable())."""
        rk = hop_via_railway_key(x, y, railway)
        k = (x, y) if rk is None else (x, y, rk)
        got = self._ic.get(k)
        if got is not None:
            return got
        self._rw = rk                       # the railway _ok passes on to Network.via (None: does not matter)
        out = []
        R, cum = self.R, self.cum
        u = self.usable(x, y, rk)
        if u is not None:
            p, q = u
            out.append((p, q, cum[q] - cum[p], HK_M, -1))
            for e in self.exc_at.get(p, ()):
                out.append((e.J2, q, cum[q] - cum[p], HK_J2, e.idx))
        px, py = self.pos.get(x), self.pos.get(y)
        for e in self.exc:
            j, z, dz = e.j, e.z, e.dz
            zi = {s: m for m, s in enumerate(z) if m}
            mx, my = zi.get(x), zi.get(y)
            if my is not None and px is not None and px <= j:                                # E-in
                km = cum[j] - cum[px] + dz[my]
                if self._ok(x, y, km, lambda: R[px:j + 1] + z[1:my + 1]):
                    c = ('P' if px < j else 'S') if e.kind == 'pass' else '-'
                    out.append((px, e.O[c][my], km, HK_IN, e.idx))
                    if px < j:                          # the same hop from J2 of an excursion at px (F1, E1)
                        out += [(e1.J2, e.O[c][my], km, HK_IN, e.idx) for e1 in self.exc_at.get(px, ())]
            if mx is not None and my is not None and mx != my:
                a, b = mx, my
                if a < b:                                                                    # E-out
                    if self._ok(x, y, dz[b] - dz[a], lambda: z[a:b + 1]):
                        out += [(e.O[c][a], e.O[c][b], dz[b] - dz[a], HK_OUT, e.idx) for c in e.copies]
                elif self._ok(x, y, dz[a] - dz[b], lambda: z[b:a + 1][::-1]):                # E-back
                    out += [(e.B[c][a], e.B[c][b], dz[a] - dz[b], HK_BACK, e.idx) for c in e.copies]
            if mx is not None and py is not None and py >= j:                                # E-exit
                km = dz[mx] + cum[py] - cum[j]
                if self._ok(x, y, km, lambda: z[1:mx + 1][::-1] + R[j:py + 1]):
                    to = e.J2 if py == j else py
                    out += [(e.B[c][mx], to, km, HK_EXIT, e.idx) for c in e.copies if not (c == 'S' and py == j)]
        zy = self.zat.get(y)
        if zy:                                                                               # E-chain (F1, E2)
            for e1, a in self.zat.get(x, ()):
                for e2, b in zy:
                    j1, j2 = e1.j, e2.j
                    if j1 >= j2:
                        continue
                    km = e1.dz[a] + cum[j2] - cum[j1] + e2.dz[b]
                    if self._ok(x, y, km, lambda: e1.z[a:0:-1] + R[j1:j2 + 1] + e2.z[1:b + 1]):
                        c2 = 'P' if e2.kind == 'pass' else '-'
                        out += [(e1.B[c][a], e2.O[c2][b], km, HK_CH, e2.idx) for c in e1.copies]
        if self.req_j:
            out = [h for h in out if not self._blocked(h[0], h[1], h[3], h[4])]
        got = self._ic[k] = tuple(out)
        return got

    def interps_sec(self, x, y, railway=None):
        """interps(x, y) without the M / J2 interpretations (= the ones a limited express may use with --ltdexp tb)"""
        rk = hop_via_railway_key(x, y, railway)
        if rk is not None:                  # railway-specific real path (HOP_VIA_RAILWAY)
            k = (x, y, rk)
            got = self._ics.get(k)
            if got is None:
                got = self._ics[k] = tuple(h for h in self.interps(x, y, rk) if h[3] in HK_SEC)
            return got
        k = (x, y)
        got = self._ics.get(k)
        if got is None:
            got = self._ics[k] = tuple(h for h in self.interps(x, y) if h[3] in HK_SEC)
        return got

    def is_off(self, p):
        return self.pkind[p] in (PK_OUT, PK_BACK)


# ----------------------------------------------------------------------------- timetable
def load_records(calendar='SaturdayHoliday'):
    """-> list of record dicts: id, railway, type, number, name, direction, dest, stops[(sid,arr,dep)], next, prev."""
    import duckdb
    con = duckdb.connect()
    names = {}
    try:   # station names incl. other operators (destinations of through trains); parse-only
        for st in json.load(open(os.path.join(ROOT, 'data/raw/mini-tokyo-3d/stations.json'), encoding='utf-8')):
            names[st['id']] = st.get('title', {}).get('ja') or st['id'].split('.')[-1]
    except (OSError, ValueError, KeyError, AttributeError):
        pass
    names.update(con.execute(f"select station_id, any_value(name_ja) from '{PQ}/tt_station_map.parquet' group by 1").fetchall())
    recs = {}
    for tid, rw, num, typ, dr, dest, nxt, prv, nm in con.execute(f"""
            select train_id, railway, number, type, direction, dest_ids, next_ids, prev_ids, name_ja
            from '{PQ}/tt_trains.parquet' where calendar = ?""", [calendar]).fetchall():
        recs[tid] = {'id': tid, 'railway': rw, 'number': num, 'type': typ or '', 'direction': dr,
                     'name': nm, 'dest': '・'.join(names.get(x, x.split('.')[-1]) for x in (dest or [])) or (dr or ''),
                     'next': list(nxt or []), 'prev': list(prv or []), 'stops': []}
    for tid, sid, a, d in con.execute(f"""
            select s.train_id, s.sid, s.arr_min, s.dep_min from '{PQ}/tt_stops.parquet' s
            join '{PQ}/tt_trains.parquet' t using (train_id) where t.calendar = ? order by s.train_id, s.seq""",
                                      [calendar]).fetchall():
        recs[tid]['stops'].append((sid, a, d))
    return list(recs.values())


def night_wait_extra(path=DEF_NIGHT_EXTRA):
    """the stations of the overnight-wait policy file with "enabled": true, sorted ([] if the file is missing)"""
    if not os.path.exists(path):
        return []
    with open(path, encoding='utf-8') as f:
        d = json.load(f)
    seen, out = set(), []
    for e in d.get('stations', []):
        st, en = e.get('station'), e.get('enabled')
        if not isinstance(st, str) or not st or not isinstance(en, bool):
            raise ValueError(f'overnight-wait policy {path}: every entry needs a station name and '
                             f'"enabled": true|false: {e!r}')
        if st in seen:
            raise ValueError(f'overnight-wait policy {path}: station {st} listed twice')
        seen.add(st)
        if en:
            out.append(st)
    return sorted(out)


class NightSet(set):
    """the all-night station set A; .extra = the stations of it added by the overnight-wait policy (sorted list)"""
    def __init__(self, stations=(), extra=()):
        super().__init__(stations)
        self.extra = sorted(extra)

    def __reduce__(self):              # keep .extra through pickling (multiprocessing)
        return (NightSet, (list(self), self.extra))


_NET_STATIONS = []


def network_stations():
    if not _NET_STATIONS:
        _NET_STATIONS.append(frozenset(load_network().adj))
    return _NET_STATIONS[0]


def resolve_night_extra(extra, announced=()):
    """extra = 'policy' (data/night_wait_extra.json of this tree) | None (none) | iterable of station names ->
    sorted list; a station the network does not know, or one already in `announced`, is an error"""
    if extra is None:
        return []
    names = night_wait_extra() if isinstance(extra, str) and extra == 'policy' else extra
    if isinstance(names, str):
        raise ValueError(f"night extra: expected 'policy', None or a list of stations, got {names!r}")
    names = sorted(set(names))
    if names:
        known = network_stations()
        bad = [s for s in names if s not in known]
        if bad:
            raise ValueError(f'overnight-wait extra station(s) unknown to the network: {", ".join(bad)}')
        dup = [s for s in names if s in announced]
        if dup:
            raise ValueError(f'overnight-wait extra station(s) already all-night stations of the night file: '
                             f'{", ".join(dup)}')
    return names


def load_night(path, extra='policy'):
    """-> (records: extra trains + replacement trains, all-night station set A (a NightSet; .extra = the stations
    added by the overnight-wait policy), cancels [(number, day, railways|None)]).
    extra: 'policy' = add night_wait_extra() (this tree's data/night_wait_extra.json), None = add nothing, an
    iterable = add exactly those station names (each must be a network station not already in allnight_stations)."""
    d = json.load(open(path, encoding='utf-8'))
    recs, cancels = [], []
    for t in list(d.get('trains', [])) + list(d.get('replacements', [])):
        recs.append({'id': t['train_id'], 'railway': t['railway'], 'number': t.get('number', ''),
                     'type': t.get('type', 'JR-East.Local'), 'direction': t.get('direction'),
                     'name': t.get('name'), 'dest': t.get('dest', ''), 'next': list(t.get('next') or []),
                     'prev': list(t.get('prev') or []),
                     'stops': [(s['sid'], s['arr'], s['dep']) for s in t['stops']]})
        if t.get('cancel'):
            cancels.append(t['cancel'])
    cancels += d.get('cancellations', [])
    cs = {(c['number'], int(c['day']), frozenset(c['railways']) if c.get('railways') else None) for c in cancels}
    announced = set(d.get('allnight_stations', []))
    ex = resolve_night_extra(extra, announced)
    return (recs, NightSet(announced | set(ex), ex),
            sorted(cs, key=lambda x: (x[1], x[0], sorted(x[2] or ()))))


def load_allnight(path, extra='policy'):
    """-> (records, all-night stations); cancellations are NOT applied here - use load_night + day_sets_for"""
    recs, A, _ = load_night(path, extra)
    return recs, A


def is_cancelled(rec, day, cancels):
    for num, d, rails in cancels:
        if d == day and rec['number'] == num and (rails is None or rec['railway'] in rails):
            return True
    return False


def day_sets_for(records, days, night=None, cancels=()):
    """[(records of service day d minus the cancelled instances, 1440*d, 'day<d>')] + [(night, 0, 'allnight')]"""
    out = []
    for d in range(days):
        cd = [c for c in cancels if c[1] == d]
        out.append(([r for r in records if not is_cancelled(r, d, cd)] if cd else records, 1440 * d, f'day{d}'))
    if night is not None:
        out.append((night, 0, 'allnight'))
    return out


# ----------------------------------------------------------------------------- transfers
class Transfers:
    def __init__(self, cfg, scale=1.0, default=None):
        self.default = cfg.get('default', 4) if default is None else default
        self.stations = dict(cfg.get('stations', {}))
        self.pairs = defaultdict(list)
        for p in cfg.get('pairs', []):
            ra, rb = p['railways']
            self.pairs[p['sid']].append((set(ra.split('|')), set(rb.split('|')), p['minutes']))
        self.scale = scale
        self._c = {}

    @staticmethod
    def _m(pat, r):
        return '*' in pat or r in pat or r.rsplit('.', 1)[-1] in pat

    def raw(self, sid, ra, rb):
        best = None
        for pa, pb, m in self.pairs.get(sid, ()):
            if (self._m(pa, ra) and self._m(pb, rb)) or (self._m(pa, rb) and self._m(pb, ra)):
                best = m if best is None else max(best, m)
        if best is None:
            best = self.stations.get(sid, self.default)
        return best

    def get(self, sid, ra, rb):
        k = (sid, ra, rb)
        v = self._c.get(k)
        if v is None:
            v = self._c[k] = int(math.ceil(self.raw(sid, ra, rb) * self.scale - 1e-9))
        return v


def load_transfers(path, scale, default):
    return Transfers(json.load(open(path, encoding='utf-8')), scale, default)


# ----------------------------------------------------------------------------- usable hops
class Hops:
    """Connections usable on a route, sorted by (dep, arr, record first dep, seq)."""

    def __init__(self, route, day_sets, allow_ltdexp=False):
        """day_sets: list of (records, offset_minutes, tag).  allow_ltdexp: False / 'no' = no limited expresses,
        True / 'all' = like any train, 'tb' = only in the section interpretations (HK_SEC) of a hop."""
        self.route = route
        lx = {False: 'no', True: 'all', None: 'no'}.get(allow_ltdexp, allow_ltdexp)
        if lx not in LTDEXP:
            raise ValueError(f'ltdexp must be one of {", ".join(LTDEXP)}, not {allow_ltdexp!r}')
        self.ltdexp = lx
        tmp = []   # (dep, arr, firstdep, seq, frm, to, recidx, railway, km10, kind, excursion)
        self.recs = []          # (record, offset, tag)
        succ_pairs = []         # (tmp index a, tmp index b)
        # out-going kinds end on the out side of a section, back kinds start on the back side (E-chain does both)
        outk, backk = (HK_IN, HK_OUT, HK_CH), (HK_BACK, HK_EXIT, HK_CH)

        def cont(a, b):
            """on board from hop a into hop b: same position, never across the out -> back direction change"""
            return tmp[a][5] == tmp[b][4] and not (tmp[a][9] in outk and tmp[b][9] in backk)
        plain = not route.exc
        usable = route.usable
        interps = route.interps
        skip_ltd = lx == 'no' or (lx == 'tb' and plain)
        sec_ltd = lx == 'tb' and not plain
        for records, off, tag in day_sets:
            byid = {}
            first_hop, last_hop = {}, {}
            for r in records:
                if skip_ltd and 'LimitedExpress' in r['type']:
                    continue
                ip = route.interps_sec if sec_ltd and 'LimitedExpress' in r['type'] else interps
                st = r['stops']
                if len(st) < 2:
                    continue
                ri = len(self.recs)
                self.recs.append((r, off, tag))
                byid[r['id']] = ri
                fd = st[0][2] + off
                if plain:                   # no excursions: at most one (M) interpretation per hop (as before)
                    prev = None
                    for k in range(len(st) - 1):
                        u = usable(st[k][0], st[k + 1][0], r['railway'])
                        if u is None:
                            prev = None
                            continue
                        h = len(tmp)
                        tmp.append((st[k][2] + off, st[k + 1][1] + off, fd, k, u[0], u[1], ri, r['railway']))
                        if k == 0:
                            first_hop[ri] = [h]
                        if k == len(st) - 2:
                            last_hop[ri] = [h]
                        if prev is not None:
                            succ_pairs.append((prev, h))
                        prev = h
                    continue
                prev = ()
                for k in range(len(st) - 1):
                    hs = ip(st[k][0], st[k + 1][0], r['railway'])
                    if not hs:
                        prev = ()
                        continue
                    cur = []
                    for fp, tp, km, kd, e in hs:
                        h = len(tmp)
                        tmp.append((st[k][2] + off, st[k + 1][1] + off, fd, k, fp, tp, ri, r['railway'], km, kd, e))
                        cur.append(h)
                        for pv in prev:
                            if cont(pv, h):
                                succ_pairs.append((pv, h))
                    if k == 0:
                        first_hop[ri] = cur
                    if k == len(st) - 2:
                        last_hop[ri] = cur
                    prev = cur
            # through-running links (nt / pt) inside the same service day
            links = set()
            for rid, ri in byid.items():
                r = self.recs[ri][0]
                for nx in r['next']:
                    if nx in byid:
                        links.add((ri, byid[nx]))
                for pv in r['prev']:
                    if pv in byid:
                        links.add((byid[pv], ri))
            for a, b in links:
                ra, rb = self.recs[a][0], self.recs[b][0]
                if ra['stops'][-1][0] != rb['stops'][0][0]:
                    continue
                if a in last_hop and b in first_hop:
                    succ_pairs += [(x, y) for x in last_hop[a] for y in first_hop[b] if plain or cont(x, y)]
        order = sorted(range(len(tmp)), key=lambda i: tmp[i][:4])
        rank = [0] * len(tmp)
        for new, old in enumerate(order):
            rank[old] = new
        rails = {}
        self.dep = [tmp[i][0] for i in order]
        self.arr = [tmp[i][1] for i in order]
        self.frm = [tmp[i][4] for i in order]
        self.to = [tmp[i][5] for i in order]
        self.rec = [tmp[i][6] for i in order]
        self.rail = [tmp[i][7] for i in order]
        self.seq = [tmp[i][3] for i in order]
        if plain:
            cum = route.cum
            self.km = [cum[b] - cum[a] for a, b in zip(self.frm, self.to)]
            self.hk, self.hexc = [HK_M] * len(tmp), [-1] * len(tmp)
        else:
            self.km = [tmp[i][8] for i in order]        # km10 of the stations ridden
            self.hk = [tmp[i][9] for i in order]        # hop kind HK_*
            self.hexc = [tmp[i][10] for i in order]     # excursion index or -1
        self.succ = [()] * len(tmp)
        sd = defaultdict(list)
        for a, b in succ_pairs:
            sd[rank[a]].append(rank[b])
        for a, l in sd.items():
            self.succ[a] = tuple(l)
            for b in l:
                assert self.dep[b] >= self.arr[a] and b > a, 'through-train ordering broken'
        self.n = len(self.dep)
        self.by_from = defaultdict(list)
        for h in range(self.n):
            self.by_from[self.frm[h]].append(h)


# ----------------------------------------------------------------------------- search
class Params:
    def __init__(self, transfers, w_start=1515, w_end=1695, allnight=frozenset(), extra=None):
        """allnight = A (incl. the policy's extra stations); extra = which of them come from the overnight-wait
        policy (default: allnight.extra of a NightSet from load_night, else none) - only used to mark them"""
        ex = getattr(allnight, 'extra', ()) if extra is None else extra
        self.transfers, self.w_start, self.w_end = transfers, w_start, w_end
        self.A = NightSet(allnight, ex)
        self.extra = frozenset(self.A.extra)


def search(H, P, start, full=False, latest_board=INF, init=None, tau=None):
    """Connection scan; initial boarding at R[0] with start <= dep <= latest_board.  Returns dict with par/how arrays, labels and the best target hop.
    init = (i, t, railway): instead, the rider is standing at position i (= route index for the main positions) since
    time t, having arrived by `railway` (boarding there needs the transfer time and obeys the overnight rule; only
    departures >= start are scanned).
    tau = None: the overnight rule with A = P.A (the FULL rule: the policy's extra stations P.extra are all-night
    stations).  tau = a minute: the extra stations are NOT in A; a wait [arr, dep] at one of them is allowed iff
    dep <= w_start or arr >= tau (tau = w_end: the strict reading; w_start < tau < w_end: the threshold rule of the
    tie-break, see plan_search).  Implemented as the second label "earliest arrival >= thr[position]" with
    thr = w_end at every other position and tau at the extra stations' positions.
    Labels are kept per position (Route.pst = station of a position); an arrival at an out-position O[e,c,m] is also
    a label at its turn-round twin B[e,c,m] (Route.twin); the trip ends at any position of Route.targets."""
    rt = H.route
    ST = rt.pst
    tg = rt.istgt
    twin = rt.twin
    Ws, We = P.w_start, P.w_end
    if tau is None:
        isA = [s in P.A for s in ST]
        thr = [We] * len(ST)
    else:
        xs = P.extra
        isA = [s in P.A and s not in xs for s in ST]
        thr = [tau if s in xs else We for s in ST]
    tr = P.transfers
    dep, arr, frm, to, rail, succ = H.dep, H.arr, H.frm, H.to, H.rail, H.succ
    lab = [None] * rt.npos            # rail -> [t1, h1, t2, h2]
    onb = [-1] * H.n
    par = [-2] * H.n                  # -2 unreached, -1 initial boarding, else predecessor hop
    how = bytearray(H.n)              # 0 on board, 1 transfer, 2 initial
    best, besth = INF, -1
    SENT = H.n                        # pseudo hop of the init label
    if init is not None:
        ii, ti, ri = init
        lab[ii] = {ri: [ti, SENT, ti if ti >= thr[ii] else INF, SENT if ti >= thr[ii] else -1]}
        if twin is not None and twin[ii] >= 0:
            lab[twin[ii]] = {ri: list(lab[ii][ri])}
    for c in range(bisect.bisect_left(dep, start), H.n):
        d = dep[c]
        if d >= best and not full:
            break
        if onb[c] >= 0:
            par[c] = onb[c]
            how[c] = 0
        else:
            i = frm[c]
            if i == 0 and init is None:
                if d > latest_board:
                    continue
                par[c] = -1
                how[c] = 2
            else:
                L = lab[i]
                if L is None:
                    continue
                okA = isA[i] or d <= Ws
                late = d >= thr[i]
                rc = rail[c]
                sid = ST[i]
                bh, bs = -1, -INF
                for rl, v in L.items():
                    if okA:
                        t, h = v[0], v[1]
                    elif late:
                        t, h = v[2], v[3]
                    else:
                        continue
                    if h < 0:
                        continue
                    slack = d - t - tr.get(sid, rl, rc)
                    if slack >= 0 and slack > bs:
                        bs, bh = slack, h
                if bh < 0:
                    continue
                par[c] = -1 if bh == SENT else bh
                how[c] = 1
        for s in succ[c]:
            if onb[s] < 0:
                onb[s] = c
        a = arr[c]
        j = to[c]
        L = lab[j]
        if L is None:
            L = lab[j] = {}
        v = L.get(rail[c])
        if v is None:
            v = L[rail[c]] = [INF, -1, INF, -1]
        if a < v[0]:
            v[0], v[1] = a, c
        if a >= thr[j] and a < v[2]:
            v[2], v[3] = a, c
        if twin is not None and twin[j] >= 0:
            L = lab[twin[j]]
            if L is None:
                L = lab[twin[j]] = {}
            v = L.get(rail[c])
            if v is None:
                v = L[rail[c]] = [INF, -1, INF, -1]
            if a < v[0]:
                v[0], v[1] = a, c
            if a >= thr[twin[j]] and a < v[2]:
                v[2], v[3] = a, c
        if tg[j] and a < best:
            best, besth = a, c
    out = {'best': best if besth >= 0 else None, 'besth': besth, 'par': par, 'how': how, 'lab': lab,
           'start': start}
    if init is not None:
        out['init'] = init
    return out


# ----------------------------------------------------------------------------- tie-break of the overnight policy
NIGHT_MODES = ('none', 'strict-equal', 'from', 'full')
# version of the tie-break (enters the cache keys of the sweeps when an overnight-wait policy is in force)
NIGHT_TIEBREAK = 1


def has_extra_position(H, P):
    """does the route have a position at one of the policy's extra stations (P.extra)?"""
    xs = P.extra
    return bool(xs) and any(s in xs for s in H.route.pst)


def plan_search(H, P, start, latest_board=INF, init=None):
    """search() for a PLAN (an itinerary that is exported, printed or compared leg by leg), with the tie-break of
    the overnight-wait policy (module docstring, rule 5).  The arrival is always that of the FULL rule (search with
    the extra stations in A); only the itinerary may differ:
      no extra station in force (P.extra empty): the plain search, result unchanged (no 'night_extra' key);
      FULL infeasible or no route position at an extra station: the FULL plan, mode 'none';
      STRICT (tau = w_end) reaches FULL's arrival: the STRICT plan, mode 'strict-equal';
      else the largest integer tau in (w_start, w_end) whose threshold search (search(..., tau=tau)) reaches FULL's
      arrival (binary search; the arrival is monotone in tau): that plan, mode 'from', night_extra_from = tau;
      no such tau: the FULL plan, mode 'full'.
    Only the start of the reliance is minimised, not its minutes inside W (module docstring, rule 5).
    -> the search result of the plan used, with res['night_extra'] = {'mode', 'from' (tau or None), 'n_searches'}."""
    full = search(H, P, start, latest_board=latest_board, init=init)
    if not P.extra:
        return full
    a = full['best']
    if a is None or not has_extra_position(H, P):
        full['night_extra'] = {'mode': 'none', 'from': None, 'n_searches': 1}
        return full
    Ws, We = P.w_start, P.w_end
    strict = search(H, P, start, latest_board=latest_board, init=init, tau=We)
    n = 2
    if strict['best'] == a:
        strict['night_extra'] = {'mode': 'strict-equal', 'from': None, 'n_searches': n}
        return strict
    lo, hi = Ws + 1, We - 1
    got = None
    if lo <= hi:
        r = search(H, P, start, latest_board=latest_board, init=init, tau=lo)
        n += 1
        if r['best'] == a:
            got = r
            while lo < hi:                       # invariant: tau = lo reaches a; every tau > hi does not
                mid = (lo + hi + 1) // 2
                r = search(H, P, start, latest_board=latest_board, init=init, tau=mid)
                n += 1
                if r['best'] == a:
                    lo, got = mid, r
                else:
                    hi = mid - 1
    if got is None:
        full['night_extra'] = {'mode': 'full', 'from': None, 'n_searches': n}
        return full
    got['night_extra'] = {'mode': 'from', 'from': lo, 'n_searches': n}
    return got


def night_extra_use(P, transfers, init_wait=None, date0=DATE0):
    """the waits of a plan at an extra station of the policy (P.extra) that intersect W: [{station, arr, dep, arr_abs,
    dep_abs, minutes_inside_W}] (init_wait = (station, arr, dep): the initial wait of an init search)"""
    Ws, We = P.w_start, P.w_end
    ws = [(t['sid'], t['arrive_abs'], t['depart_abs']) for t in transfers]
    if init_wait is not None:
        ws.insert(0, init_wait)
    return [{'station': s, 'arr': fmt(a, date0), 'dep': fmt(d, date0), 'arr_abs': a, 'dep_abs': d,
             'minutes_inside_W': min(d, We) - max(a, Ws)}
            for s, a, d in ws if s in P.extra and a < We and d > Ws]


# ----------------------------------------------------------------------------- itinerary
def chain(res, h):
    hops = []
    while h >= 0:
        hops.append(h)
        h = res['par'][h]
    return hops[::-1]


def build_itinerary(H, P, res, date0=DATE0, extra=None, keep_rails=False):
    rt = H.route
    R, cum, ST = rt.R, rt.cum, rt.pst
    tbon = rt.tb is not None
    out = {'route_id': H.route.id, 'direction': 'reverse' if H.route.reverse else 'forward',
           'from': R[0], 'to': R[-1], 'search_start': fmt(res['start'], date0),
           'search_start_abs': res['start'], 'feasible': res['best'] is not None}
    if tbon:
        out['turnback_cfg'] = rt.tb_info
    if extra:
        out.update(extra)
    if not out['feasible']:
        return out
    hops = chain(res, res['besth'])
    legs_h = []
    for h in hops:
        if res['how'][h] != 0 or not legs_h:
            legs_h.append([h])
        else:
            legs_h[-1].append(h)
    legs, transfers = [], []
    for lh in legs_h:
        h0, h1 = lh[0], lh[-1]
        recs = []
        for h in lh:
            r = H.recs[H.rec[h]][0]
            if not recs or recs[-1] is not r:
                recs.append(r)
        nums = []
        for r in recs:
            if not nums or nums[-1] != r['number']:
                nums.append(r['number'])
        rails = []
        for r in recs:
            if not rails or rails[-1] != r['railway']:
                rails.append(r['railway'])
        typ = recs[0]['type']
        fp, tp = H.frm[h0], H.to[h1]
        legs.append({'from': ST[fp], 'to': ST[tp], 'dep': fmt(H.dep[h0], date0),
                     'arr': fmt(H.arr[h1], date0), 'dep_abs': H.dep[h0], 'arr_abs': H.arr[h1],
                     'train': '→'.join(nums) + (f" ({recs[0]['name']})" if recs[0].get('name') else ''),
                     'type': short_rail(typ), 'railway': '→'.join(short_rail(x) for x in rails),
                     'dest': recs[-1]['dest'],
                     'km': (sum(H.km[h] for h in lh) if tbon else cum[tp] - cum[fp]) / 10,
                     'n_stops': len(lh), 'from_idx': rt.pidx[fp], 'to_idx': rt.pidx[tp],
                     'train_id': recs[0]['id'] + ('' if H.recs[H.rec[h0]][1] == 0 else f"@+{H.recs[H.rec[h0]][1]}"),
                     '_rail_in': H.rail[h0], '_rail_out': H.rail[h1]})
        if tbon:
            es, parts = [], set()
            for h in lh:
                kd = H.hk[h]
                if kd not in HK_SEC:
                    continue
                for e in ((rt.pexc[H.frm[h]], H.hexc[h]) if kd == HK_CH else (H.hexc[h],)):
                    if e not in es:
                        es.append(e)
                if kd in (HK_IN, HK_OUT, HK_CH):
                    parts.add('out')
                if kd in (HK_BACK, HK_EXIT, HK_CH):
                    parts.add('back')
            legs[-1].update({'from_off': rt.is_off(fp), 'to_off': rt.is_off(tp),
                             'tb': '+'.join(rt.exc[e].iid for e in es) if es else None,
                             'tb_part': (parts.pop() if len(parts) == 1 else 'link') if parts else None,
                             'from_pos': fp, 'to_pos': tp, 'hop_kinds': [HK_NAMES[H.hk[h]] for h in lh],
                             'ltdexp': any('LimitedExpress' in r['type'] for r in recs),
                             '_exc': es, '_hops': lh})
    for a, b in zip(legs, legs[1:]):
        req = P.transfers.get(b['from'], a['_rail_out'], b['_rail_in'])
        transfers.append({'sid': b['from'], 'arrive': a['arr'], 'depart': b['dep'],
                          'arrive_abs': a['arr_abs'], 'depart_abs': b['dep_abs'],
                          'wait_min': b['dep_abs'] - a['arr_abs'], 'min_required': req,
                          'buffer_min': b['dep_abs'] - a['arr_abs'] - req,
                          'allnight_station': b['from'] in P.A})
        if P.extra:
            transfers[-1]['night_extra_station'] = b['from'] in P.extra
        if tbon:
            transfers[-1]['off_route'] = b['from_off']
    tbs = []
    if tbon:
        for e in rt.exc:
            ls = [k for k, l in enumerate(legs) if e.idx in l['_exc']]
            if not ls:
                continue
            apex = max(rt.pm[p] for k in ls for h in legs[k]['_hops'] for p in (H.frm[h], H.to[h])
                       if rt.pexc[p] == e.idx and rt.is_off(p))
            tbs.append({'iid': e.iid, 'rule_id': e.rule_id, 'article': e.article, 'kind': e.kind, 'grade': e.grade,
                        'junction': e.junction, 'junction_idx': e.j, 'apex': e.z[apex], 'out_km': e.dz[apex] / 10,
                        'extra_km': 2 * e.dz[apex] / 10, 'overlap_stations': e.overlap_stations,
                        'overlap_level': e.ovl[apex], 'legs': ls})
        for l in legs:
            del l['_exc'], l['_hops']
    for l in legs:
        if keep_rails:
            l['rail_in'], l['rail_out'] = l['_rail_in'], l['_rail_out']
        del l['_rail_in'], l['_rail_out']
    Ws, We = P.w_start, P.w_end
    pieces = []
    for l in legs:
        if l['dep_abs'] < We and l['arr_abs'] > Ws:
            pieces.append({'where': 'on train', 'train': l['train'], 'railway': l['railway'],
                           'from': fmt(max(l['dep_abs'], Ws), date0), 'to': fmt(min(l['arr_abs'], We), date0),
                           'minutes': min(l['arr_abs'], We) - max(l['dep_abs'], Ws)})
    for t in transfers:
        if t['arrive_abs'] < We and t['depart_abs'] > Ws:
            pieces.append({'where': t['sid'], 'from': fmt(max(t['arrive_abs'], Ws), date0),
                           'to': fmt(min(t['depart_abs'], We), date0),
                           'minutes': min(t['depart_abs'], We) - max(t['arrive_abs'], Ws)})
            if P.extra:
                pieces[-1]['night_extra_station'] = t['sid'] in P.extra
    if pieces:
        stn = [p for p in pieces if p['where'] != 'on train']
        main = max(stn, key=lambda p: p['minutes']) if stn else None
        overnight = {'where': main['where'] if main else 'on train',
                     'from': fmt(Ws, date0), 'to': fmt(We, date0), 'pieces': pieces}
        if P.extra:
            overnight['night_extra_station'] = bool(main) and main['where'] in P.extra
    elif legs[-1]['arr_abs'] <= Ws:
        overnight = None
    else:
        overnight = {'where': 'not crossed', 'pieces': []}
    bufs = [t['buffer_min'] for t in transfers]
    out.update({
        'start': {'sid': legs[0]['from'], 'time': legs[0]['dep'], 'abs': legs[0]['dep_abs']},
        'end': {'sid': legs[-1]['to'], 'time': legs[-1]['arr'], 'abs': legs[-1]['arr_abs']},
        'duration_min': legs[-1]['arr_abs'] - legs[0]['dep_abs'],
        'total_km': cum[-1] / 10, 'legs': legs, 'transfers': transfers, 'overnight': overnight,
        'min_buffer_min': min(bufs) if bufs else None,
        'tightest': (min(transfers, key=lambda t: t['buffer_min'])['sid'] if transfers else None),
        'n_legs': len(legs), 'n_transfers': len(transfers)})
    if tbon:
        out['turnbacks'] = tbs
        out['ridden_km'] = (cum[-1] + sum(round(t['extra_km'] * 10) for t in tbs)) / 10
        out['max_overlap_level'] = max((t['overlap_level'] for t in tbs), default=0)
        out['ltdexp_legs'] = sum(1 for l in legs if l['ltdexp'])
    if P.extra:                     # tie-break of the overnight-wait policy (rule 5; plan_search)
        ini = res.get('init')
        iw = None if ini is None else (ST[ini[0]], ini[1], legs[0]['dep_abs'])
        out['night_extra_use'] = night_extra_use(P, transfers, iw, date0)
        ne = res.get('night_extra')
        if ne is None:              # a plain search (an analysis, e.g. robust_x2): the FULL rule
            ne = {'mode': 'full' if has_extra_position(H, P) else 'none', 'from': None}
        out['night_extra_mode'] = ne['mode']
        if ne['mode'] == 'from':
            out['night_extra_from'] = fmt(ne['from'], date0)
            out['night_extra_from_abs'] = ne['from']
    return out


# ----------------------------------------------------------------------------- explain
def explain(H, P, start, date0=DATE0, n_show=12, latest_board=INF):
    res = search(H, P, start, full=True, latest_board=latest_board)
    rt = H.route
    R, ST, PI = rt.R, rt.pst, rt.pidx
    lab = res['lab']
    reach = [i for i in range(rt.npos) if lab[i]]
    # furthest position: largest route index; at equal index a main / J2 position before a section position
    furthest = max(reach, key=lambda p: (PI[p], not rt.is_off(p), p)) if reach else 0
    out = {'route_id': H.route.id, 'direction': 'reverse' if H.route.reverse else 'forward',
           'feasible': res['best'] is not None, 'search_start': fmt(start, date0),
           'n_usable_hops': H.n, 'all_night_window': [fmt(P.w_start, date0), fmt(P.w_end, date0)]}
    if rt.tb is not None:
        out['turnback_cfg'] = rt.tb_info
    # route segments without any usable train hop at all (a hop covers the route part of what it rides)
    cover = [0] * (len(R) - 1)
    diff = [0] * len(R)
    for h in range(H.n):
        diff[PI[H.frm[h]]] += 1
        diff[PI[H.to[h]]] -= 1
    run = 0
    for i in range(len(R) - 1):
        run += diff[i]
        cover[i] = run
    gaps = [f'{R[i]}-{R[i + 1]}' for i in range(len(R) - 1) if cover[i] == 0]
    out['segments_without_any_usable_train'] = gaps
    out['furthest_index'] = PI[furthest]
    out['furthest_station'] = ST[furthest]
    if rt.tb is not None:
        out['furthest_position'] = furthest
        out['furthest_off_route'] = rt.is_off(furthest)
    out['n_route_stations'] = len(R)
    if furthest == 0:
        t1 = start
        out['earliest_arrival'] = None
    else:
        L = lab[furthest]
        t1 = min(v[0] for v in L.values())
        t2 = min(v[2] for v in L.values())
        out['earliest_arrival'] = fmt(t1, date0)
        out['earliest_arrival_after_w_end'] = fmt(t2, date0) if t2 < INF else None
        out['arrivals_by_railway'] = {short_rail(r): fmt(v[0], date0) for r, v in L.items()}
        h = min((v[1] for v in L.values()), key=lambda x: H.arr[x])
        it = build_itinerary(H, P, {'best': H.arr[h], 'besth': h, 'par': res['par'], 'how': res['how'],
                                    'start': start}, date0)
        out['path_to_furthest'] = [f"{l['dep']} {l['from']} → {l['arr']} {l['to']}  {l['train']} [{l['railway']}]"
                                   for l in it['legs']]
    fst = ST[furthest]
    out['furthest_is_allnight_station'] = fst in P.A
    if P.extra:
        out['furthest_is_night_extra_station'] = fst in P.extra
    fps = [furthest] + ([rt.twin[furthest]] if rt.twin is not None and rt.twin[furthest] >= 0 else [])
    deps = sorted((h for p in fps for h in H.by_from[p]), key=lambda h: H.dep[h])

    def desc(h):
        r = H.recs[H.rec[h]][0]
        return (f"{fmt(H.dep[h], date0)} {r['number']} [{short_rail(r['railway'])}] → {ST[H.to[h]]} "
                f"(idx {PI[H.to[h]]}{', off-route' if rt.is_off(H.to[h]) else ''}, arr {fmt(H.arr[h], date0)})")
    after = [h for h in deps if H.dep[h] >= t1]
    out['next_hop_departures_after_arrival'] = [desc(h) for h in after[:n_show]]
    out['next_hop_departures_total'] = len(deps)
    out['next_hop_last_departures_before_W'] = [desc(h) for h in deps if H.dep[h] <= P.w_start][-4:]
    out['next_hop_first_departures_after_W'] = [desc(h) for h in deps if H.dep[h] >= P.w_end][:4]
    fi = PI[furthest]
    passing = [h for h in range(H.n) if PI[H.frm[h]] < fi < PI[H.to[h]] and H.dep[h] >= t1]
    out['trains_passing_furthest_without_stop_after_arrival'] = len(passing)
    # diagnosis
    reasons = []
    if gaps:
        reasons.append(f'{len(gaps)} route segment(s) have no usable train at all: ' + ', '.join(gaps[:10]))
    if not out['feasible'] and (furthest < len(R) - 1 or furthest >= len(R)):
        if not after:
            reasons.append(f'no usable departure from {fst} after the earliest arrival {fmt(t1, date0)}')
        elif fst not in P.A and t1 < P.w_end and all(H.dep[h] > P.w_start for h in after):
            reasons.append(f'stranded at {fst} (not an all-night station): arrival {fmt(t1, date0)}, '
                           f'next departure {fmt(H.dep[after[0]], date0)} would require waiting through W')
        else:
            reasons.append(f'cannot continue from {fst}: no departure satisfies transfer time/W rules')
    out['diagnosis'] = reasons
    return out


# ----------------------------------------------------------------------------- setup
def tb_config(args):
    """TBConfig from parsed CLI args (args without the turn-back attributes -> mode off)"""
    return TBConfig(getattr(args, 'turnback', None) or 'off', getattr(args, 'tb_overlap', None) or 'forbid',
                    getattr(args, 'tb_rules', None) or DEF_TB_RULES, getattr(args, 'tb_require', None),
                    getattr(args, 'tb_disable', None))


def setup(args, route_path=None, tb=None):
    """tb: TBConfig; default = from args (--turnback ...; off if absent)"""
    net = load_network()
    route = json.load(open(route_path or args.route, encoding='utf-8'))
    rt = Route(route['stations'], net, route.get('id', os.path.basename(args.route)), args.reverse,
               tb=tb if tb is not None else tb_config(args))
    recs = load_records(args.calendar)
    A = set()
    if args.no_allnight:
        day_sets = day_sets_for(recs, args.days)
        print('night file: none (--no-allnight)', file=sys.stderr)
    else:
        an, A, cancels = load_night(args.allnight, extra=night_extra_of(args))
        day_sets = day_sets_for(recs, args.days, an, cancels)
        n_c = sum(len(recs) - len(ds[0]) for ds in day_sets[:-1])
        xs = f' incl. {len(A.extra)} by the overnight-wait policy: {", ".join(A.extra)}' if A.extra else ''
        print(f'night file: {os.path.relpath(args.allnight, ROOT)} ({len(an)} night/replacement records, '
              f'{len(cancels)} cancel rules -> {n_c} regular records dropped, {len(A)} all-night stations{xs})',
              file=sys.stderr)
    H = Hops(rt, day_sets, ltdexp_of(args))
    tr = load_transfers(args.transfers, args.min_transfer_scale, args.default_transfer)
    P = Params(tr, pmin(args.w_start), pmin(args.w_end), A)
    return H, P


def turnbacks_report(args, net=None):
    """the turn-back instances a route can use (no timetable needed)"""
    net = net or load_network()
    route = json.load(open(args.route, encoding='utf-8'))
    rt = Route(route['stations'], net, route.get('id', os.path.basename(args.route)), args.reverse, tb=tb_config(args))
    return {'route_id': rt.id, 'direction': 'reverse' if rt.reverse else 'forward', 'from': rt.R[0], 'to': rt.R[-1],
            'total_km': rt.cum[-1] / 10, 'turnback_cfg': rt.tb_info,
            'excursions': [e.info() for e in rt.exc], 'n_positions': rt.npos}


def ltdexp_of(args):
    """--ltdexp no|tb|all (default: all with --allow-ltdexp, else no)"""
    v = getattr(args, 'ltdexp', None)
    return v if v else ('all' if args.allow_ltdexp else 'no')


def night_extra_of(args):
    """the overnight-wait extra stations the CLI args ask for: [] with --no-allnight or --no-night-extra, else the
    enabled stations of --night-extra PATH (default: this tree's data/night_wait_extra.json)"""
    if getattr(args, 'no_allnight', False) or getattr(args, 'no_night_extra', False):
        return []
    return night_wait_extra(getattr(args, 'night_extra', None) or DEF_NIGHT_EXTRA)


def flags_dict(args):
    lx = ltdexp_of(args)
    out = {'calendar': args.calendar, 'days': args.days, 'allnight': not args.no_allnight,
           'allow_ltdexp': lx == 'all', 'min_transfer_scale': args.min_transfer_scale,
           'default_transfer': args.default_transfer, 'w_start': args.w_start, 'w_end': args.w_end,
           'allnight_file': None if args.no_allnight else os.path.relpath(os.path.abspath(args.allnight), ROOT),
           # since 2026-12-10: the minimum-transfer table used (repository-relative path), so that a checker of a
           # plans file (e.g. the x075 / x050 profile files of src/plans_profiles.py) need not assume the std table
           'transfers': os.path.relpath(os.path.abspath(getattr(args, 'transfers', DEF_TRANSFERS)), ROOT),
           # the overnight-wait policy applied (stations added to A outside JR's announced sections; [] = strict)
           'night_wait_extra': night_extra_of(args)}
    tb = tb_config(args)
    if tb.on:                       # turn-back flags only when used: off-mode JSON stays as before
        out.update({'turnback': tb.mode, 'tb_overlap': tb.overlap, 'tb_rules': tb.rules_name(),
                    'tb_require': tb.require, 'tb_disable': tb.disable})
    if tb.on or lx == 'tb':         # (off mode with no / all: recorded by allow_ltdexp alone, as before)
        out['ltdexp'] = lx
    return out


_G = {}


def _worker(start):
    """earliest arrival when boarding at R[0] exactly at `start` (latest_board = start, as plan_for does)"""
    H, P = _G['H'], _G['P']
    res = search(H, P, start, latest_board=start)
    if res['best'] is None:
        return start, None
    hops = chain(res, res['besth'])
    assert H.dep[hops[0]] == start, (start, H.dep[hops[0]])
    return start, (start, res['best'])


def scaled(P, factor):
    t = Transfers.__new__(Transfers)
    t.__dict__.update(P.transfers.__dict__)
    t.scale, t._c = P.transfers.scale * factor, {}
    return Params(t, P.w_start, P.w_end, P.A)


def profile(H, P, t_from, t_until, jobs=8):
    """For every distinct boarding departure s at R[0] in [t_from, t_until]: the earliest arrival when boarding
    exactly at s (search with latest_board = s).  pairs = every feasible (s, arrival); the Pareto list (no other
    pair leaves later and arrives no later) is derived from them.
    -> (n_starts, n_feasible = len(pairs), sorted (first dep, arr) pairs, Pareto list)
    (Before the second round of 2026-12-10 fixes: each start searched with boarding allowed until t_until and kept the distinct
    (first dep, arr) of the plans found, so a first departure was dropped when a later boarding reached the same
    arrival; feasibility, earliest arrival, latest departure and the Pareto list are the same under both.)"""
    starts = sorted({H.dep[h] for h in H.by_from[0] if t_from <= H.dep[h] <= t_until})
    _G['H'], _G['P'], _G['until'] = H, P, t_until
    if jobs > 1 and len(starts) > 4:
        import multiprocessing as mp
        with mp.get_context('fork').Pool(jobs) as pool:
            got = pool.map(_worker, starts, chunksize=max(1, len(starts) // (jobs * 4)))
    else:
        got = [_worker(s) for s in starts]
    pairs = sorted({v for _, v in got if v})
    pareto, best_arr = [], INF
    for d, a in sorted(pairs, key=lambda x: (-x[0], x[1])):
        if a < best_arr:
            pareto.append((d, a))
            best_arr = a
    return len(starts), sum(1 for _, v in got if v), pairs, sorted(pareto)


def options(H, P, t_from, t_until, jobs=8, date0=DATE0, extra=None):
    n_st, n_ok, pairs, pareto = profile(H, P, t_from, t_until, jobs)
    robustP = scaled(P, 2)
    opts = []
    for d, a in pareto:
        it = build_itinerary(H, P, plan_search(H, P, d, latest_board=t_until), date0)
        rres = search(H, robustP, d, latest_board=d)      # same first train, transfer times x2 (FULL rule)
        rit = build_itinerary(H, robustP, rres, date0)
        opts.append({'dep': fmt(d, date0), 'arr': fmt(a, date0), 'dep_abs': d, 'arr_abs': a,
                     'duration_min': a - d, 'itinerary': it, 'robust_x2': rit})
    _, _, rpairs, rpareto = profile(H, robustP, t_from, t_until, jobs)
    fd = lambda l: [{'dep': fmt(d, date0), 'arr': fmt(a, date0), 'dep_abs': d, 'arr_abs': a} for d, a in l]
    out = {'route_id': H.route.id, 'direction': 'reverse' if H.route.reverse else 'forward',
           'from': H.route.R[0], 'to': H.route.R[-1], 'total_km': H.route.cum[-1] / 10,
           'window': [fmt(t_from, date0), fmt(t_until, date0)], 'n_boarding_departures_tried': n_st,
           'n_feasible_runs': n_ok, 'n_options': len(opts), 'options': opts,
           'feasible_departures': fd(pairs),
           'robust_x2_pareto': fd(rpareto), 'robust_x2_feasible_departures': fd(rpairs)}
    if H.route.tb is not None:
        out['turnback_cfg'] = H.route.tb_info
    if extra:
        out.update(extra)
    return out


# ----------------------------------------------------------------------------- departures / slack
def phase_of(P, t_dep):
    """day0 = before the overnight window, night = inside it, day1 = after it (by the booked departure)"""
    return 'day0' if t_dep <= P.w_start else ('day1' if t_dep >= P.w_end else 'night')


def continue_best(H, P, i, t, rail, min_dep):
    """earliest final arrival when standing at position i (= route index on the main route) since t (arrived by
    `rail`) and boarding no train before min_dep (None = infeasible)"""
    return search(H, P, min_dep, init=(i, t, rail))['best']


def transfer_pos(a, b):
    """position where the rider stands between legs a and b (the arrival position of a; with turn-backs this may
    be an out-position whose turn-round twin is b's departure position)"""
    return a['to_pos'] if 'to_pos' in a else b['from_idx']


def positions_from(H, i):
    """i and its turn-round twin"""
    tw = H.route.twin
    return (i, tw[i]) if tw is not None and tw[i] >= 0 else (i,)


def plan_for(H, P, d, date0=DATE0):
    """the earliest-arrival itinerary whose first train leaves R[0] exactly at d, with a miss analysis per transfer"""
    it = build_itinerary(H, P, plan_search(H, P, d, latest_board=d), date0, keep_rails=True)
    if not it['feasible']:
        return it
    arr = it['end']['abs']
    legs = it['legs']
    for k, tr in enumerate(it['transfers']):
        a, b = legs[k], legs[k + 1]
        nb = continue_best(H, P, transfer_pos(a, b), a['arr_abs'], a['rail_out'], b['dep_abs'] + 1)
        tr['phase'] = phase_of(P, b['dep_abs'])
        tr['if_missed_arrival'] = fmt(nb, date0) if nb is not None else None
        tr['if_missed_arrival_abs'] = nb
        tr['if_missed_delay_min'] = None if nb is None else nb - arr
        tr['critical'] = nb is None                      # missing it ends the trip
        tr['delaying'] = nb is not None and nb > arr     # missing it only delays the final arrival
    it['allnight_special_legs'] = [f"{l['train']} {l['from']}→{l['to']} {l['dep']}" for l in legs
                                   if l['train_id'].startswith('Official.X.') or l['train_id'].startswith('AllNight.')]
    it['replacement_legs'] = [f"{l['train']} {l['from']}→{l['to']} {l['dep']}" for l in legs
                              if l['train_id'].startswith('Official.R.')]
    # JR's all-day dated notes for 12/31 and 1/1 (src/build_dated_notes.py), kept apart from the New-Year-night lists
    # above: Dated.X.* = dated extra trains (incl. limited expresses), Dated.R.* = dated time changes (時変 / 臨停).
    # Dated.T.* records are unchanged copies (same physical train / through-link chains) and are not listed.
    it['dated_extra_legs'] = [f"{l['train']} {l['from']}→{l['to']} {l['dep']}" for l in legs
                              if l['train_id'].startswith('Dated.X.')]
    it['dated_change_legs'] = [f"{l['train']} {l['from']}→{l['to']} {l['dep']}" for l in legs
                               if l['train_id'].startswith('Dated.R.')]
    ss = {}
    for kind in ('critical', 'delaying'):
        xs = [t for t in it['transfers'] if t[kind]]
        ss[f'n_{kind}'] = len(xs)
        ss[f'min_{kind}_buffer'] = min((t['buffer_min'] for t in xs), default=None)
        ss[f'min_{kind}_buffer_by_phase'] = {
            ph: min((t['buffer_min'] for t in xs if t['phase'] == ph), default=None) for ph in ('day0', 'night', 'day1')}
        ss[f'max_{kind}_delay_min'] = max((t['if_missed_delay_min'] for t in xs
                                           if t['if_missed_delay_min'] is not None), default=None)
    it['slack_summary'] = ss
    return it


def full_slack(H, P, it, date0=DATE0):
    """for every transfer of a plan: latest departure from that station that still gives the planned arrival,
    and the latest departure that still completes the trip at all (both via binary search over the usable
    departures from that route index; feasibility / arrival are monotone in the earliest allowed departure)"""
    arr = it['end']['abs']
    legs = it['legs']
    for k, tr in enumerate(it['transfers']):
        a, b = legs[k], legs[k + 1]
        i, t, rl = transfer_pos(a, b), a['arr_abs'], a['rail_out']
        deps = sorted({H.dep[h] for p in positions_from(H, i) for h in H.by_from[p] if H.dep[h] >= b['dep_abs']})
        memo = {}

        def best(x):
            if x not in memo:
                memo[x] = continue_best(H, P, i, t, rl, x)
            return memo[x]

        def last_ok(pred):
            lo, hi = 0, len(deps) - 1          # deps[0] = the booked departure, always ok
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if pred(best(deps[mid])):
                    lo = mid
                else:
                    hi = mid - 1
            return deps[lo]
        same = last_ok(lambda v: v is not None and v <= arr)
        feas = last_ok(lambda v: v is not None)
        tr['latest_dep_same_arrival'] = fmt(same, date0)
        tr['latest_dep_same_arrival_abs'] = same
        tr['extra_wait_same_arrival_min'] = same - b['dep_abs']
        tr['latest_dep_feasible'] = fmt(feas, date0)
        tr['latest_dep_feasible_abs'] = feas
        tr['latest_dep_feasible_arrival'] = fmt(best(feas), date0)
    it['full_slack'] = True
    return it


def _plan_worker(d):
    it = plan_for(_G['H'], _G['P'], d)
    if _G.get('full'):
        full_slack(_G['H'], _G['P'], it)
    return it


def rank_key(it):
    """Recommended plan = maximise S = the smallest buffer (wait - minimum transfer time) over the CRITICAL
    transfers of day 0, the night and day 1, where a transfer is critical if missing its booked train makes the
    rest of the trip impossible (no later train completes the route under the overnight rule); a plan without
    critical transfers has S = infinity.  Transfers whose miss only delays the arrival are recoverable and are
    ranked only after the arrival.  Ties: earlier final arrival, then larger smallest buffer over the delaying
    transfers (missing them only delays the arrival), then later first departure (= shorter trip)."""
    ss = it['slack_summary']
    m, dl = ss['min_critical_buffer'], ss['min_delaying_buffer']
    return (INF if m is None else m, -it['end']['abs'], INF if dl is None else dl, it['start']['abs'])


def departures(H, P, t_from, t_until, jobs=8, date0=DATE0, extra=None, full_all=False, choose=None):
    n_st, n_ok, pairs, pareto = profile(H, P, t_from, t_until, jobs)
    deps = [d for d, _ in pairs]
    _G['H'], _G['P'], _G['full'] = H, P, full_all
    if jobs > 1 and len(deps) > 2:
        import multiprocessing as mp
        with mp.get_context('fork').Pool(jobs) as pool:
            plans = pool.map(_plan_worker, deps, chunksize=1)
    else:
        plans = [_plan_worker(d) for d in deps]
    for (d, a), it in zip(pairs, plans):
        assert it['feasible'] and it['start']['abs'] == d and it['end']['abs'] == a, (d, a)
    pset = set(pareto)
    for it in plans:
        it['pareto'] = (it['start']['abs'], it['end']['abs']) in pset
    rec = max(plans, key=rank_key) if plans else None
    if choose is not None:
        rec = next((p for p in plans if p['start']['abs'] == choose), rec)
    if rec is not None and not rec.get('full_slack'):
        full_slack(H, P, rec, date0)
    for it in plans:                  # full slack for every Pareto option too (cheap)
        if it['pareto'] and not it.get('full_slack'):
            full_slack(H, P, it, date0)
    out = {'route_id': H.route.id, 'direction': 'reverse' if H.route.reverse else 'forward',
           'from': H.route.R[0], 'to': H.route.R[-1], 'total_km': H.route.cum[-1] / 10,
           'window': [fmt(t_from, date0), fmt(t_until, date0)], 'n_boarding_departures_tried': n_st,
           'n_plans': len(plans), 'pareto': [{'dep': fmt(d, date0), 'arr': fmt(a, date0), 'dep_abs': d, 'arr_abs': a}
                                             for d, a in pareto],
           'criterion': rank_key.__doc__.strip(),
           'recommended_dep_abs': rec['start']['abs'] if rec else None,
           'plans': plans}
    if H.route.tb is not None:
        out['turnback_cfg'] = H.route.tb_info
    if extra:
        out.update(extra)
    return out


def render_departures_md(D, options=None):
    L = [f"# {D['route_id']} {D['direction']}: {D['from']} → {D['to']} ({D['total_km']} km)", '']
    fl = D.get('flags', {})
    L.append(f"Flags: {', '.join(f'{k}={v}' for k, v in fl.items())}  ")
    L.append(f"Night file: `{fl.get('allnight_file')}`; overnight window W = {fl.get('w_start')}–{fl.get('w_end')} "
             f"(waiting at a station during W only at an all-night station).  ")
    if fl.get('night_wait_extra'):
        L.append(f"Overnight-wait policy: waiting in W also allowed at {', '.join(fl['night_wait_extra'])} (☆; outside "
                 f"JR's announced all-night sections, data/night_wait_extra.json).  ")
    L.append(f"First departures tried: {D['n_boarding_departures_tried']} in {D['window'][0]}–{D['window'][1]}; "
             f"feasible plans: {D['n_plans']}.")
    L.append('')
    if options is not None:
        L.append('## Options (Pareto: later departure ⇒ later arrival)')
        L.append('')
        L.append(options_table(options))
        L.append('')
    L.append('## Every feasible first departure (selectable plans)')
    L.append('')
    L.append('Buffer = wait − minimum transfer time.  A transfer is *critical* if missing its booked train makes the '
             'rest of the trip impossible, *delaying* if the next possible train still completes the trip but later. '
             'Per phase: day 0 = booked departure before W, night = inside W, day 1 = after W.')
    L.append('')
    L.append('| # | dep | arr | duration | transfers | critical: n, min buffer (day0/night/day1) | delaying: n, min '
             'buffer, worst delay | overnight | all-night specials ridden | Pareto |')
    L.append('|---:|---|---|---:|---:|---|---|---|---|---|')
    rec = D['recommended_dep_abs']
    for k, it in enumerate(D['plans'], 1):
        ss = it['slack_summary']
        on = it['overnight']['where'] if it.get('overnight') else '-'
        if it.get('overnight') and it['overnight'].get('night_extra_station'):
            on += ' ☆'
        dur = it['duration_min']
        star = ' **(recommended)**' if it['start']['abs'] == rec else ''
        cb = ss['min_critical_buffer_by_phase']
        f = lambda v: '-' if v is None else str(v)
        crit = (f"{ss['n_critical']}, {f(ss['min_critical_buffer'])} ({f(cb['day0'])}/{f(cb['night'])}/{f(cb['day1'])})"
                if ss['n_critical'] else '0')
        dl = (f"{ss['n_delaying']}, {f(ss['min_delaying_buffer'])}, +{ss['max_delaying_delay_min']} min"
              if ss['n_delaying'] else '0')
        L.append(f"| {k} | {it['start']['time']}{star} | {it['end']['time']} | {dur // 60}h{dur % 60:02d} | "
                 f"{it['n_transfers']} | {crit} | {dl} | {on} | "
                 f"{len(it['allnight_special_legs'])} | {'yes' if it['pareto'] else ''} |")
    L.append('')
    L.append(f"Criterion for the recommended plan: {D['criterion']}")
    for it in D['plans']:
        if it['start']['abs'] == rec:
            L.append('')
            L += render_plan(it, 'Recommended plan')
    for it in D['plans']:
        if it['pareto'] and it['start']['abs'] != rec:
            L.append('')
            L += render_plan(it, 'Pareto option')
    return '\n'.join(L) + '\n'


def render_plan(it, title):
    L = [f"## {title}: depart {it['start']['sid']} {it['start']['time']} → arrive {it['end']['sid']} "
         f"{it['end']['time']}", '']
    L.append(render_itinerary(it))
    L.append('')
    on = it.get('overnight')
    if on:
        L.append(f"**Overnight location:** {on['where']}{' ☆' if on.get('night_extra_station') else ''}  ")
        for p_ in on.get('pieces', []):
            L.append(f"- {p_['where']}{' ☆' if p_.get('night_extra_station') else ''}"
                     f"{' (' + p_['train'] + ')' if p_.get('train') else ''}: {p_['from']} – {p_['to']} "
                     f"({p_['minutes']} min inside W)")
    L.append(f"\nAll-night special (extra) trains ridden: {', '.join(it['allnight_special_legs']) or 'none'}  ")
    L.append(f"Time-changed (時変) trains ridden: {', '.join(it['replacement_legs']) or 'none'}")
    L.append(f"  \nDated extra trains of 12/31 – 1/1 ridden: {', '.join(it.get('dated_extra_legs', [])) or 'none'}  ")
    L.append(f"Dated time-changed trains of 12/31 – 1/1 ridden: {', '.join(it.get('dated_change_legs', [])) or 'none'}")
    L.append('')
    L.append('### Per-transfer slack')
    L.append('')
    full = it.get('full_slack')
    hdr = '| # | station | phase | arrive | booked dep | wait (req) | buffer | if booked train missed → arrival (delay) |'
    sep = '|---:|---|---|---|---|---|---:|---|'
    if full:
        hdr += ' latest dep, same arrival (+min) | latest dep still completing → arrival |'
        sep += '---|---|'
    L += [hdr, sep]
    for k, t in enumerate(it['transfers'], 1):
        miss = 'trip infeasible' if t['if_missed_arrival_abs'] is None else (
            f"{t['if_missed_arrival']} (+{t['if_missed_delay_min']})" if t['if_missed_delay_min'] else
            f"{t['if_missed_arrival']} (no loss)")
        crit = '**' if t['critical'] else ('*' if t['delaying'] else '')
        mark = ' ☆' if t.get('night_extra_station') else (' ★' if t['allnight_station'] else '')
        row = (f"| {k} | {t['sid']}{mark} | {t['phase']} | {t['arrive']} | "
               f"{t['depart']} | {t['wait_min']} ({t['min_required']}) | {crit}{t['buffer_min']}{crit} | {miss} |")
        if full:
            row += (f" {t['latest_dep_same_arrival']} (+{t['extra_wait_same_arrival_min']}) | "
                    f"{t['latest_dep_feasible']} → {t['latest_dep_feasible_arrival']} |")
        L.append(row)
    L.append('')
    L.append('★ = all-night station; **bold** buffer = critical transfer (missing it ends the trip), *italic* = '
             'delaying transfer (missing it delays the arrival).')
    if any('night_extra_station' in t for t in it['transfers']):
        L[-1] = L[-1].replace('★ = all-night station; ', '★ = all-night station; ☆ = waiting in W allowed by the '
                              "project's overnight-wait policy (outside JR's announced sections); ")
    return L


def options_table(o):
    lines = [f"### {o['route_id']} {o['direction']}: {o['from']} → {o['to']} ({o['total_km']} km)  "
             f"[{', '.join(f'{k}={v}' for k, v in o.get('flags', {}).items())}]",
             f"boarding departures tried {o['n_boarding_departures_tried']} in {o['window'][0]}–{o['window'][1]}, "
             f"feasible runs {o['n_feasible_runs']}, Pareto options {o['n_options']}", '',
             '| # | dep | arr | duration | #transfers | tightest (buffer@station) | overnight | robust ×2 arr |',
             '|---:|---|---|---:|---:|---|---|---|']
    for k, op in enumerate(o['options'], 1):
        it, rb = op['itinerary'], op['robust_x2']
        dur = op['duration_min']
        tight = '-' if it['min_buffer_min'] is None else f"{it['min_buffer_min']}@{it['tightest']}"
        on = it['overnight']
        ons = '-' if on is None else on['where'] + (' ☆' if on.get('night_extra_station') else '')
        rarr = rb['end']['time'] + (f" (dep {rb['start']['time']})" if rb['start']['abs'] != op['dep_abs'] else '') \
            if rb['feasible'] else 'infeasible'
        lines.append(f"| {k} | {op['dep']} | {op['arr']} | {dur // 60}h{dur % 60:02d} | {it['n_transfers']} | "
                     f"{tight} | {ons} | {rarr} |")
    if not o['options']:
        lines.append('| - | (no feasible itinerary) | | | | | | |')
    fd = o.get('feasible_departures') or []
    if fd:
        lines.append('')
        lines.append('all feasible first departures (actual first train → arrival): ' +
                     ', '.join(f"{x['dep'][6:]}→{x['arr']}" for x in fd))
    rp = o.get('robust_x2_pareto')
    if rp is not None:
        lines.append('robust (all min transfer times ×2) Pareto options: ' +
                     (', '.join(f"{x['dep']}→{x['arr']}" for x in rp) or 'none') +
                     f"  [{len(o.get('robust_x2_feasible_departures', []))} feasible first departures]")
    return '\n'.join(lines)


def render_itinerary(it):
    if not it.get('feasible'):
        return f"{it.get('route_id')} {it.get('direction')}: infeasible"
    L = [f"### {it['route_id']} {it['direction']}: {it['start']['sid']} {it['start']['time']} → "
         f"{it['end']['sid']} {it['end']['time']}  ({it['duration_min'] // 60}h{it['duration_min'] % 60:02d}, "
         f"{it['total_km']} km, {it['n_legs']} legs, min buffer {it['min_buffer_min']})", '',
         '| # | dep | from | arr | to | train | type | railway | dest | km | hops | wait before (req) |',
         '|---:|---|---|---|---|---|---|---|---|---:|---:|---|']
    for k, l in enumerate(it['legs']):
        w = ''
        if k > 0:
            t = it['transfers'][k - 1]
            w = f"{t['wait_min']} ({t['min_required']})"
        to = l['to'] + (f" (区間外 {l['tb']} {l['tb_part']})" if l.get('tb') else '')
        L.append(f"| {k + 1} | {l['dep']} | {l['from']} | {l['arr']} | {to} | {l['train']} | {l['type']} | "
                 f"{l['railway']} | {l['dest']} | {l['km']:.1f} | {l['n_stops']} | {w} |")
    for tb in it.get('turnbacks') or ():
        L.append('')
        L.append(f"turn-back {tb['iid']} ({tb['article']}, {tb['kind']}/{tb['grade']}): {tb['junction']} ⇄ "
                 f"{tb['apex']} +{tb['extra_km']} km, overlap O{tb.get('overlap_level', '?')}, "
                 f"legs {', '.join(str(x + 1) for x in tb['legs'])}")
    if it.get('turnbacks'):
        L.append(f"ridden km {it['ridden_km']} (route {it['total_km']}); limited-express legs "
                 f"{it.get('ltdexp_legs', '?')}")
    on = it.get('overnight')
    if on:
        L.append('')
        L.append(f"overnight: {on['where']}{' ☆' if on.get('night_extra_station') else ''}" + ''.join(
            f"; {p['where']}{' ☆' if p.get('night_extra_station') else ''} {p['from']}–{p['to']}"
            for p in on.get('pieces', [])))
    if 'night_extra_mode' in it:
        L.append('')
        L.append(night_extra_line(it))
    return '\n'.join(L)


def night_extra_line(it):
    """one Markdown line: which tie-break mode of the overnight-wait policy the plan used (rule 5, plan_search)"""
    m = it['night_extra_mode']
    use = '; '.join(f"{u['station']} ☆ {u['arr']}–{u['dep']} ({u['minutes_inside_W']} min inside W)"
                    for u in it.get('night_extra_use') or [])
    if m == 'none':
        txt = 'no ☆ station on the route'
    elif m == 'strict-equal':
        txt = "same arrival with JR's announced all-night sections alone; this is the plan of the strict reading"
    elif m == 'from':
        txt = (f"the arrival needs a wait at a ☆ station inside W; the plan waits there "
               f"only from {it.get('night_extra_from')} on (latest such threshold that keeps the arrival)")
    else:
        txt = ("plan of the FULL rule (☆ stations count as all-night stations for the whole window; for a selected "
               "plan: no threshold inside W keeps the arrival)")
    return (f"Overnight-wait policy (tie-break): mode {m}" + (f" {it.get('night_extra_from')}" if m == 'from' else '')
            + f" – {txt}" + (f"; waits: {use}" if use else '') + '.')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['plan', 'options', 'explain', 'render', 'departures', 'turnbacks'])
    ap.add_argument('route')
    ap.add_argument('--reverse', action='store_true')
    ap.add_argument('--start', default='04:00')
    ap.add_argument('--from', dest='t_from', default='04:00')
    ap.add_argument('--until', default='16:00')
    ap.add_argument('--latest-board', default='25:15', help='plan/explain: latest first boarding at R[0] (day-0 clock)')
    ap.add_argument('--min-transfer-scale', type=float, default=1.0)
    ap.add_argument('--default-transfer', type=int, default=None)
    ap.add_argument('--w-start', default='25:15')
    ap.add_argument('--w-end', default='28:15')
    ap.add_argument('--no-allnight', action='store_true')
    ap.add_argument('--night-extra', default=None,
                    help=f'overnight-wait policy file (default: {os.path.relpath(DEF_NIGHT_EXTRA, ROOT)}); its '
                         'enabled stations are added to the all-night set')
    ap.add_argument('--no-night-extra', action='store_true',
                    help='apply no overnight-wait extra station (announced all-night sections only = strict)')
    ap.add_argument('--allow-ltdexp', action='store_true', help='= --ltdexp all')
    ap.add_argument('--ltdexp', choices=list(LTDEXP), default=None,
                    help='limited expresses: no (default), tb (only on hops that ride a turn-back section), all')
    ap.add_argument('--days', type=int, default=2)
    ap.add_argument('--calendar', default='SaturdayHoliday')
    ap.add_argument('--transfers', default=DEF_TRANSFERS)
    ap.add_argument('--allnight', default=DEF_ALLNIGHT,
                    help=f'night file (default: {os.path.relpath(DEF_ALLNIGHT, ROOT)})')
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--out')
    ap.add_argument('--md', help='departures: also write a Markdown report')
    ap.add_argument('--options-json', help='departures: options JSON whose table is included in the Markdown')
    ap.add_argument('--choose', help='departures: first departure (HH:MM, day-0 clock) of the plan to analyse in '
                                     'full instead of the recommended one')
    ap.add_argument('--full-all', action='store_true', help='departures: full slack analysis for every plan')
    ap.add_argument('--turnback', choices=sorted(TB_GRADES), default=None,
                    help='turn-back specials (区間外乗車): off (default; turnbacks subcommand: grey), a, grey')
    ap.add_argument('--tb-overlap', choices=list(TB_OVERLAP), default='forbid',
                    help='forbid (default): sections cut before the route; ends: cut before its first / last '
                         'station; allow: not cut')
    ap.add_argument('--tb-rules', default=DEF_TB_RULES)
    ap.add_argument('--tb-require', help="comma list of 'iid' or 'iid@Station': excursions that must be ridden")
    ap.add_argument('--tb-disable', help='comma list of instance ids (or rule ids) to ignore')
    args = ap.parse_args(argv)
    if args.turnback is None:
        args.turnback = 'grey' if args.cmd == 'turnbacks' else 'off'
    try:
        tb_config(args)
    except ValueError as e:
        ap.error(str(e))
    if args.night_extra and args.no_night_extra:
        ap.error('--night-extra contradicts --no-night-extra')
    if args.night_extra and not os.path.exists(args.night_extra):
        ap.error(f'--night-extra: no such file: {args.night_extra}')
    if args.allow_ltdexp and args.ltdexp not in (None, 'all'):
        ap.error(f'--allow-ltdexp (= --ltdexp all) contradicts --ltdexp {args.ltdexp}')

    if args.cmd == 'render':
        d = json.load(open(args.route, encoding='utf-8'))
        if 'plans' in d:
            print(render_departures_md(d))
        elif 'options' in d:
            print(options_table(d))
            for k, op in enumerate(d['options'], 1):
                print(f'\n#### option {k}')
                print(render_itinerary(op['itinerary']))
        else:
            print(render_itinerary(d))
        return
    if not 1 <= args.days <= 2:
        # W is a single window (the night between day 0 and day 1); with a third day the following night
        # would not be checked at all and riders could "wait" overnight at any closed station.
        ap.error('--days must be 1 or 2: the overnight rule only covers the night between day 0 and day 1')
    if args.cmd == 'turnbacks':
        try:
            out = turnbacks_report(args)
        except ValueError as e:
            ap.error(str(e))
        print(json.dumps(out, ensure_ascii=False, indent=1))
        if args.out:
            with open(args.out, 'w', encoding='utf-8') as f:
                json.dump(out, f, ensure_ascii=False, indent=1)
        return
    try:
        H, P = setup(args)
    except ValueError as e:
        if 'tb-require' not in str(e) and 'turnback' not in str(e) and 'overnight-wait' not in str(e) \
                and 'night_wait_extra' not in str(e):
            raise
        ap.error(str(e))
    extra = {'flags': flags_dict(args)}
    if args.cmd == 'plan':
        res = plan_search(H, P, pmin(args.start), latest_board=pmin(args.latest_board))
        out = build_itinerary(H, P, res, extra=extra)
        print(render_itinerary(out))
        if not out['feasible']:
            print('no itinerary; run "explain" for a diagnosis')
    elif args.cmd == 'options':
        out = options(H, P, pmin(args.t_from), pmin(args.until), args.jobs, extra=extra)
        print(options_table(out))
    elif args.cmd == 'departures':
        out = departures(H, P, pmin(args.t_from), pmin(args.until), args.jobs, extra=extra, full_all=args.full_all,
                         choose=pmin(args.choose) if args.choose else None)
        opt = json.load(open(args.options_json, encoding='utf-8')) if args.options_json else None
        md = render_departures_md(out, opt)
        print(md)
        if args.md:
            with open(args.md, 'w', encoding='utf-8') as f:
                f.write(md)
    else:
        out = explain(H, P, pmin(args.start), latest_board=pmin(args.latest_board))
        out['flags'] = extra['flags']
        print(json.dumps(out, ensure_ascii=False, indent=1))
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as f:
            json.dump(out, f, ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
