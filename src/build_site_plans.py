#!/usr/bin/env python3
"""Build site/data/plans.json (timetable section of the explainer page).

Usage:  .venv/bin/python -I src/build_site_plans.py [--out PATH] [--core PATH] [--strict-root DIR | --no-alt]

Overnight reading: the one of the tree the script runs in (enabled stations of its data/night_wait_extra.json, see
src/site_night.py): the main tree writes the DEFAULT reading (拝島 allowed) to site/data/plans.json; the mirrored
strict tree (variants/strict/, src/strict_tree.py) runs its own copy of this script with
  --core <main>/site/data/core.json --out <main>/site/data/plans_strict.json
Every chain output read here must record the same overnight-wait policy (data/work/chain/status.json and the flags
of the files), else the build stops.  The default build also needs the strict tree's finished chain (--strict-root,
default <ROOT>/variants/strict) for meta.night.pp and names its strict partner in meta.night.alt; --no-alt builds
without both (the page then shows no switch).

Inputs : out/itineraries/champion_{fwd,rev}_plans.json   every feasible first departure of mf001 (std transfer table)
         out/itineraries/profiles/champion_{fwd,rev}_plans_{x075,x050}.json   the same under the two quicker tables
         out/itineraries/profiles/annot_champion_{fwd,rev}_{std,x075,x050}.json   std minimum of every change
         out/turnback_profiles.json                       headline numbers of station 9's plans per profile
         out/itineraries/profiles/{p1048,p1050,community}_{fwd,rev}_plans_{std,x075,x050}.json   (station 9's
                                                          recommended plans: overnight fields)
         data/transfer_times{,_x075,_x050}.json           the three tables (comparison block)
         data/parquet/feasibility.parquet                 sweep of the scheduler over candidate routes
         data/parquet/feasibility_ladder_bounds.json      covered-graph bounds of the ladder fallback
         out/variant_tadpole.json, out/routes_variant/     '6の字' what-if
         out/variant_tadpole_tb.json                      '6の字' with turn-backs (optional block)
         data/allnight_official.json, data/transfer_times.json, core.json (--core)
         out/itineraries.json + out/itineraries/sweep/    (optional: leg lists of the exported alternatives)
         <strict root>/data/parquet/feasibility.parquet   (default reading: meta.night.pp)
Output : site/data/plans.json  (compact arrays + one string table; consumed by site/js/plans.js)

Times are absolute minutes since 2026-12-31 00:00 (1440 = 2027-01-01 00:00).
"""
import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter, defaultdict

import pyarrow.parquet as pq

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = lambda *a: os.path.join(ROOT, *a)  # noqa: E731
sys.path.insert(0, os.path.join(ROOT, 'src'))
import site_night as SN  # noqa: E402

OUT = P('site', 'data', 'plans.json')
STRICT_ALT = 'plans_strict.json'      # file name of the strict partner (meta.night.alt of the default file)
W = (25 * 60 + 15, 28 * 60 + 15)          # overnight window 01:15-04:15 on 1/1
FIRST_DEP = (4 * 60, 16 * 60)

TYPE_CODES = ['Local', 'Rapid', 'SpecialRapid', 'ChuoSpecialRapid', 'OmeSpecialRapid', 'CommuterRapid',
              'CommuterSpecialRapid', 'SemiExpress', 'Express']


def special_code(tid):
    """Flag of a record id alone (no minute comparison): 1 Official.X, 2 Official.R, 3 Dated.X, 4 Dated.R, else 0.
    The page uses LegSpecial (below), which narrows 4 to legs whose own minutes differ from the regular train."""
    return (1 if tid.startswith('Official.X') else 2 if tid.startswith('Official.R') else
            3 if tid.startswith('Dated.X') else 4 if tid.startswith('Dated.R') else 0)


class LegSpecial:
    """Leg flag 'special' of the page data (plans.json and turnback.json; shared by both builders).

      0  regular (also Dated.T copies of through links, and Dated.R legs whose two minutes are unchanged)
      1  New-Year-night extra train (Official.X)          2  New-Year-night time change (Official.R)
      3  dated extra train (record Dated.X.*: runs only on that date according to JR's December timetable)
      4  dated time change (record Dated.R.*) AND the rider's boarding departure minute or alighting arrival minute
         on this leg differs from the regular timetable of that train

    Every value is taken over the night-file records the rider is on: the leg's boarding record (its train_id) and
    the records reached along the 'next' chain up to the alighting call (a leg may ride through from a regular-copy
    or Dated.T record into a night-file train, e.g. 2223G -> 9423G); precedence 1 > 2 > 3 > 4 > 0.  (Until
    2026-12-10 only the boarding record was looked at for 1-3, so such through legs got 0.)  A leg whose
    train_id is not a night-file record (an open-data record) gets 0.

    For 4 the boarding call and the alighting call of the leg are looked up on that path; each call is compared with the call at the same
    station (same occurrence) of the open-data record named by that record's 'open_record', read from
    data/parquet/tt_stops.parquet (minutes of the service day; + 1440 for a 1/1 record).  A station the regular
    train does not call at counts as a difference."""
    DAY = {'2026-12-31': 0, '2027-01-01': 1}

    def __init__(self):
        import duckdb
        night = json.load(open(P('data', 'allnight_official.json'), encoding='utf-8'))
        self.rec = {t['train_id']: t for t in night['trains'] + night['replacements']}
        self.con = duckdb.connect()
        self._open = {}
        self.count = Counter()
        self.trains = defaultdict(set)
        self._memo = {}
        self.dest_changed = set()

    def open_calls(self, oid):
        if oid not in self._open:
            rows = self.con.execute(f"select sid, arr_min, dep_min from '{P('data', 'parquet', 'tt_stops.parquet')}' "
                                    "where train_id = ? order by seq", [oid]).fetchall()
            if not rows:
                raise SystemExit(f'LegSpecial: open record {oid} not in tt_stops.parquet')
            self._open[oid] = rows
        return self._open[oid]

    def _changed(self, r, k, which, minute):
        """Does call k of night record r (its 'dep' or 'arr' = minute) differ from the regular train?"""
        oid = r.get('open_record')
        if not oid:
            return False            # not a copy of a regular record (cannot differ from one)
        day = self.DAY.get((r.get('dated') or {}).get('jr_date'))
        if day is None:
            raise SystemExit(f'LegSpecial: {r["train_id"]} has no service date')
        sid = r['stops'][k]['sid']
        occ = sum(1 for s in r['stops'][:k] if s['sid'] == sid)
        calls = [c for c in self.open_calls(oid) if c[0] == sid]
        if occ >= len(calls):
            return True             # the regular train does not call here
        _, a, d = calls[occ]
        reg = (d if d is not None else a) if which == 'dep' else (a if a is not None else d)
        return reg is None or reg + 1440 * day != minute

    def _path(self, l):
        """Night-file records the rider is on from the boarding call to the alighting call of leg l, following the
        'next' chain from the boarding record (depth-first; a record may have several 'next'):
        -> (records on the path, (board record, call index), (alight record, call index)), or None."""
        r0 = self.rec[l['train_id']]
        k0 = next((k for k, s in enumerate(r0['stops']) if s['sid'] == l['from'] and s['dep'] == l['dep_abs']), None)
        if k0 is None:
            return None

        def walk(r, k_from, path, seen):
            j = next((j for j in range(k_from, len(r['stops']))
                      if r['stops'][j]['sid'] == l['to'] and r['stops'][j]['arr'] == l['arr_abs']), None)
            if j is not None:
                return path, (r, j)
            for x in r.get('next') or []:
                if x in self.rec and x not in seen:
                    got = walk(self.rec[x], 0, path + [self.rec[x]], seen | {x})
                    if got:
                        return got
            return None

        got = walk(r0, k0 + 1, [r0], {r0['train_id']})
        return None if got is None else (got[0], (r0, k0), got[1])

    def __call__(self, l):
        """1 > 2 > 3 > 4 > 0 over the records the rider is on along the 'next' chain."""
        tid = l['train_id']
        if tid not in self.rec:
            return special_code(tid)    # an open-data record (regular train); never continued into the night file
        key = (tid, l['from'], l['to'], l['dep_abs'], l['arr_abs'])
        if key not in self._memo:
            got = self._path(l)
            if got is None:
                raise SystemExit(f'LegSpecial: leg {tid} {l["from"]} {l["dep_abs"]} -> {l["to"]} {l["arr_abs"]} '
                                 'not found in its record chain')
            path, board, alight = got
            codes = {special_code(r['train_id']) for r in path}
            v = next((c for c in (1, 2, 3) if c in codes), 0)
            if not v and 4 in codes and (self._changed(*board, 'dep', l['dep_abs'])
                                         or self._changed(*alight, 'arr', l['arr_abs'])):
                v = 4
            self._memo[key] = v
        return self._memo[key]

    LOOP = {'内回り': 'InnerLoop', '外回り': 'OuterLoop', 'InnerLoop': 'InnerLoop', 'OuterLoop': 'OuterLoop'}

    def dest(self, l):
        """Destination label of leg l for the page.  The scheduler labels a leg with the 'dest' of
        the record the ride ends on.  A 山手線 night-file record that is itself continued by a 'next' chain (e.g.
        Official.R.2366G.d0 -> Official.X.9466G, one train at 大崎 on JR's train page) does not end at its own dest
        大崎: the train keeps running round the loop, so the leg gets the loop name, as the copies of open records do
        (the open-data records name the two loop directions InnerLoop / OuterLoop).  Every other leg keeps the
        scheduler's label."""
        d = l['dest'] or ''
        tid = l['train_id']
        if tid not in self.rec:
            return d
        path = self._path(l)[0]
        r = path[-1]
        if r['railway'] == 'JR-East.Yamanote' and any(x in self.rec for x in r.get('next') or []):
            loop = self.LOOP.get(r.get('direction'))
            if loop is None:
                raise SystemExit(f'LegSpecial.dest: {r["train_id"]} has no loop direction')
            if loop != d:
                self.dest_changed.add((l['train'], l['from'], l['dep_abs'], d, loop))
            return loop
        return d

    def note(self, v, train):
        """count one emitted leg (for the build log / report)"""
        self.count[v] += 1
        if v >= 3:
            self.trains[v].add(re.sub(r'\s*\(.*\)$', '', train))

    def summary(self):
        return (f'special counts {dict(sorted(self.count.items()))}; trains with 3: {sorted(self.trains[3])}; '
                f'with 4: {sorted(self.trains[4])}; dest set to the loop name: {sorted(self.dest_changed)}')


class Strings:
    def __init__(self):
        self.list, self.idx = [], {}

    def __call__(self, s):
        if s is None:
            return -1
        if s not in self.idx:
            self.idx[s] = len(self.list)
            self.list.append(s)
        return self.idx[s]


def parse_t(s):
    """'01/01 20:27' -> absolute minutes"""
    if not s:
        return None
    m = re.match(r'(\d\d)/(\d\d) (\d\d):(\d\d)$', s)
    mo, d, h, mi = map(int, m.groups())
    day = 0 if (mo, d) == (12, 31) else 1 if (mo, d) == (1, 1) else 2 if (mo, d) == (1, 2) else None
    if day is None:
        raise ValueError(s)
    return day * 1440 + h * 60 + mi


def die(msg):
    print('build_site_plans: ' + msg, file=sys.stderr)
    sys.exit(1)


# ---------------------------------------------------------------------- transfer-margin profiles
# std = the researched table (default everywhere on the page); x075 / x050 = derived quicker tables written by
# src/plans_profiles.py.  Chinese names are written here so that the page module stays free of facts.
PROFILES = ['std', 'x075', 'x050']
PROFILE_ZH = {'std': '稳妥', 'x075': '紧凑', 'x050': '极限'}
PROFILE_FILE = {'std': 'transfer_times.json', 'x075': 'transfer_times_x075.json', 'x050': 'transfer_times_x050.json'}
# the six station classes of the comparison table and their expected minutes (std, x075, x050)
CLASS_EXPECT = [[4, 3, 2], [5, 4, 2], [6, 4, 3], [7, 5, 4], [10, 8, 5], [18, 14, 9]]
# VERIFICATION RESULT of 2026-12-17 (feedback round 2, after the recompute 20261217a on the night file below; evidence
# data/work/phase_p/v5_jr_page_legs/): the distinct legs (train, boarding station and minute, alighting station and
# minute) of ALL published plans (plans, turnback, plans_strict, turnback_strict: stations 8 and 9, every profile
# and reading, the alternatives and the example; 82,932 leg uses) were compared with JR's train page of the day:
# boarding departure equal in every leg; arrival equal in all 1,369 legs where JR prints an arrival at the alighting
# station (the others: JR prints only the departure there).  'legs' = that distinct count.  Tied to the night file
# (nightSha) AND to the chain run of this tree (chainStamp, data/work/chain/status.json): with another night file or
# another recompute the builder publishes null and the page hides the sentence (plans.json meta.arrivals.legsChecked;
# index.html #arr-legs).  None = not verified.
VER_ARRIVAL_LEGS = {'legs': 2694, 'asOf': '2026-12-17', 'chainStamp': '20261217a',
                    'nightSha': '6167907de28675e13aae374eda8591e2ee2b9800fd87c17afd7e9ddcd0472105'}
# VERIFICATION RESULT of 2026-12-17 (feedback round 2; evidence data/work/phase_m/audit/, ltd_runday.tsv): every
# limited-express train number of the timetable data (numbers; trains: 16 numbers are shared by two trains) was looked
# up on JR's train page of 12/31 and of 1/1 (trainDays = 2 x trains): run on that day / does not run; the data agreed
# in every train-day (the trains that do not run were already cancelled by JR's dated notes).  The page shows it in
# the cross-check table (plans.json meta.crosscheck.ltdRunDays; index.html #verify-ltdrun).  Both VER_* results below
# are tied to the night file they were checked on (nightSha = sha256 of data/allnight_official.json): with any other
# night file the builder publishes null and the page hides the row (check_ver_ltd_runday / check_ver_night_records);
# with this one it still stops if notRun no longer equals the limited-express train-days cancelled by its dated notes.
NIGHT_SHA_20261217 = '6167907de28675e13aae374eda8591e2ee2b9800fd87c17afd7e9ddcd0472105'
VER_LTD_RUNDAY = {'numbers': 278, 'trains': 294, 'trainDays': 588, 'run': 574, 'notRun': 14, 'asOf': '2026-12-17',
                  'nightSha': NIGHT_SHA_20261217}
# VERIFICATION RESULT of 2026-12-17 (feedback round 2; evidence data/work/phase_m/confirm/): every record of the night
# file data/allnight_official.json (trains + replacements) was compared stop by stop with the column of its own day
# on JR's train page by an independent parser: 'equal' records agree in departures, arrivals and stops; the other
# 'fromLineTable' records (青梅線 night trains) take an arrival minute from JR's line table where the train page
# prints only the departure.  plans.json meta.crosscheck.nightRecords; index.html #verify-nightrec.  Tied to the
# night file by nightSha like VER_LTD_RUNDAY; with that file the build stops if its record count is not 'records'.
VER_NIGHT_RECORDS = {'records': 714, 'equal': 710, 'fromLineTable': 4, 'asOf': '2026-12-17',
                     'nightSha': NIGHT_SHA_20261217}
# VERIFIED FACTS (orchestrator's runs); the build stops if the data say anything else.  One set per overnight
# reading (src/site_night.py): STRICT = the numbers published before 2026-12-11 (announced sections only), DEFAULT =
# 拝島 allowed.  src/plans_profiles.py pins the recommended plans of station 9 (std) and the champion's recommended
# plans per reading as well (EXPECTED_SETS STD_REC / CHAMP_REC_STD); check_profiles_pins() compares them with these.
#   champion: n, first dep, last dep, earliest arrival, recommended dep, recommended arr, changes below std (rec.)
STRICT_CHAMP = {
    ('std', 'fwd'): (29, '04:52', '09:43', '16:35', '07:14', '16:35', 0),
    ('x075', 'fwd'): (29, '04:52', '09:43', '16:25', '07:14', '16:25', 4),
    ('x050', 'fwd'): (64, '04:52', '15:09', '16:05', '08:46', '16:05', 12),
    ('std', 'rev'): (47, '04:45', '11:43', '17:21', '05:27', '17:21', 0),
    ('x075', 'rev'): (49, '04:45', '12:03', '16:41', '05:27', '16:41', 8),
    ('x050', 'rev'): (50, '04:45', '12:13', '16:01', '06:16', '16:01', 16),
}
#   turn-back plans: recommended direction, n (that direction), dep, arr, changes below std, n of the other direction
STRICT_TB = {
    ('p1048', 'std'): ('rev', 32, '05:08', '15:21', 0, 66), ('p1048', 'x075'): ('rev', 39, '05:08', '15:11', 5, 66),
    ('p1048', 'x050'): ('rev', 42, '06:34', '13:08', 22, 66),
    ('p1050', 'std'): ('rev', 6, '05:08', '15:21', 0, None), ('p1050', 'x075'): ('rev', 8, '05:08', '15:11', 6, None),
    ('p1050', 'x050'): ('rev', 9, '05:49', '13:08', 14, None),
    ('community', 'std'): ('fwd', 29, '07:14', '17:05', 0, None), ('community', 'x075'): ('fwd', 29, '07:14', '16:55', 4, None),
    ('community', 'x050'): ('fwd', 56, '08:46', '16:35', 14, None),
}
#   the #verify row: 日暮里 change of the recommended champion plan fwd (std required minutes, x075 required minutes,
#   x075 wait, x075 arrival, std arrival)
STRICT_NIPPORI = (5, 4, 4, '16:25', '16:35')
# DEFAULT: the values the data of the default reading gave on 2026-12-11 (main tree chain 20261211a); every value that
# differs from STRICT is listed in the build report of that day for the independent verification
DEFAULT_CHAMP = dict(STRICT_CHAMP)
DEFAULT_TB = dict(STRICT_TB)
# the 05:08 departure 馬橋 -> 北小金 waits at 拝島 04:10-05:01 for the first 八高線 train (std, x075): arrives earlier;
# under x075 the earlier plan has one more change below the std table
DEFAULT_TB.update({
    ('p1048', 'std'): ('rev', 32, '05:08', '13:48', 0, 66), ('p1048', 'x075'): ('rev', 39, '05:08', '13:18', 6, 66),
    ('p1050', 'std'): ('rev', 6, '05:08', '13:48', 0, None), ('p1050', 'x075'): ('rev', 8, '05:08', '13:18', 7, None),
})
DEFAULT_NIPPORI = STRICT_NIPPORI
PIN_SETS = {'strict': {'champ': STRICT_CHAMP, 'tb': STRICT_TB, 'nippori': STRICT_NIPPORI},
            'default': {'champ': DEFAULT_CHAMP, 'tb': DEFAULT_TB, 'nippori': DEFAULT_NIPPORI}}
PINS = None              # SN.Pins of the reading of this tree, set in main()
TB_KM10 = {'p1048': 10481, 'p1050': 10507, 'community': 10496}


def h0(m):
    """absolute minutes on 12/31 -> 'HH:MM'"""
    if not 0 <= m < 1440:
        die(f'{m} is not a minute of 12/31')
    return f'{m // 60:02d}:{m % 60:02d}'


def h1(m):
    """absolute minutes on 01/01 -> 'HH:MM' (on 01/02: '1/2 HH:MM')"""
    if 1440 <= m < 2880:
        return h0(m - 1440)
    if 2880 <= m < 4320:
        return '1/2 ' + h0(m - 2880)
    die(f'{m} is not a minute of 01/01 or 01/02')


def check_champion(prof, key, packed, summ):
    deps = packed['deps']
    rec = deps[packed['rec']]
    got = (len(deps), deps[0][0], deps[-1][0], min(d[1] for d in deps), rec[0], rec[1], rec[10])
    PINS.check('champ', (prof, key), (got[0], h0(got[1]), h0(got[2]), h1(got[3]), h0(got[4]), h1(got[5]), got[6]))
    r = summ['recommended']
    if (summ['n_feasible_departures'], parse_t(summ['first_dep']), parse_t(summ['last_dep']),
            min(g['arr_abs'] for g in summ['arrival_groups']), r['dep_abs'], r['arr_abs'],
            r.get('n_below_std', 0)) != got:
        die(f'champion {prof} {key}: out/turnback_profiles.json summary disagrees with the plans file')


def check_profiles_pins(extra, champ_std, tb_std):
    """the same numbers pinned by src/plans_profiles.py for this reading (EXPECTED_SETS, imported): the champion's
    recommended std plans and station 9's recommended std plans with their departure counts"""
    from plans_profiles import EXPECTED_SETS
    X = EXPECTED_SETS.get(tuple(extra))
    if X is None:
        die(f'src/plans_profiles.py has no expected numbers for the policy {extra}')
    for k in ('fwd', 'rev'):
        dep, arr = X['CHAMP_REC_STD'][k]
        if champ_std[k] != (parse_t(dep), parse_t(arr)):
            die(f'champion std {k}: recommended plan {champ_std[k]} != src/plans_profiles.py {X["name"]} {dep} -> {arr}')
    for key, (d, dep, arr, (nf, nr)) in X['STD_REC'].items():
        if tb_std[key] != (d, parse_t(dep), parse_t(arr), nf, nr):
            die(f'{key} std: recommended plan {tb_std[key]} != src/plans_profiles.py {X["name"]} {(d, dep, arr, nf, nr)}')


def transfer_classes():
    """The six classes of station of the comparison table: [label, stations, [std, x075, x050]]."""
    T = {p: json.load(open(P('data', PROFILE_FILE[p]), encoding='utf-8')) for p in PROFILES}
    std = T['std']
    plain = lambda s: re.sub(r'\((.)\)$', '', s)  # noqa: E731
    pair = {(q['sid'], q['railways'][0]): q for q in std['pairs']}

    def val(p, sid=None, rail=None):
        t = T[p]
        if rail:
            return next(q['minutes'] for q in t['pairs'] if q['sid'] == sid and q['railways'][0] == rail)
        return t['stations'].get(sid, t['default']) if sid else t['default']
    by = defaultdict(list)
    for s, m in std['stations'].items():
        by[m].append(s)
    if set(by) - {std['default'], 5, 6, 7}:
        die(f'unexpected std classes {sorted(by)}')
    order5 = ['品川', '新宿', '横浜', '千葉', '立川', '八王子', '橋本(横)', '日暮里', '南浦和', '武蔵浦和', '新松戸', '川崎', '高崎']
    if sorted(order5) != sorted(by[5]):
        die(f'the 5-minute stations changed: {sorted(by[5])}')
    if sorted(by[6]) != sorted(['浜川崎', '小山']) or by[7] != ['大宮'] or set(pair) != {
            ('東京', 'Keiyo'), ('東京', 'SobuRapid'), ('武蔵小杉', 'Nambu'), ('鶴見', 'Tsurumi')}:
        die('the 6 / 7 minute stations or the station pairs changed')
    classes = [
        ['其余所有车站', [], [(None, None)]],
        ['较大的换乘站', [plain(s) for s in order5], [(s, None) for s in order5]],
        ['', ['浜川崎', '小山', '鶴見（换乘鶴見線）'], [('浜川崎', None), ('小山', None), ('鶴見', 'Tsurumi')]],
        ['', ['大宮'], [('大宮', None)]],
        ['', ['東京（総武快速線）', '武蔵小杉（南武線⇄横須賀線・湘南新宿ライン）'],
         [('東京', 'SobuRapid'), ('武蔵小杉', 'Nambu')]],
        ['', ['東京（京葉線）'], [('東京', 'Keiyo')]],
    ]
    out = []
    for (label, names, members), want in zip(classes, CLASS_EXPECT):
        mins = []
        for p in PROFILES:
            vs = {val(p, s, r) for s, r in members}
            if len(vs) != 1:
                die(f'class {label}: members differ in {p}: {vs}')
            mins.append(vs.pop())
        if mins != want:
            die(f'class {label}: minutes {mins} != verified {want}')
        out.append([label, names, mins])
    return out


def parse_args(argv=None, out=OUT, doc=__doc__):
    """the options of both page-data builders (src/build_site_turnback.py passes its own output and docstring)"""
    ap = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--out', default=out, help=f'output file (default {os.path.relpath(out, ROOT)} of this tree)')
    ap.add_argument('--core', default=P('site', 'data', 'core.json'),
                    help='core.json of the page (default site/data/core.json of this tree; the strict tree passes '
                         "the main tree's)")
    ap.add_argument('--strict-root', default=P('variants', 'strict'),
                    help='root of the strict tree (default reading only: its finished chain must exist; '
                         'default variants/strict)')
    ap.add_argument('--no-alt', action='store_true',
                    help='default reading only: build without the strict partner (no meta.night.alt / pp; the page '
                         'then shows no switch)')
    return ap.parse_args(argv)


def strict_partner(root, main_sha):
    """the strict tree's finished chain (same night file, no extra station) -> its root"""
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        die(f'strict tree {root} not found (make it with src/strict_tree.py make and run its chain, or pass --no-alt)')
    pol, sha, _end = SN.chain_state(root)
    if pol or SN.tree_policy(root):
        die(f'strict tree {root} applies the extra stations {pol or SN.tree_policy(root)}')
    if sha != main_sha:
        die(f'strict tree chain used the night file {sha}, this tree {main_sha}')
    return root


def strict_rows(root_strict):
    """the strict partner's sweep rows: route_id -> direction -> row (empty without a partner)"""
    Rs = defaultdict(dict)
    if root_strict:
        for r in pq.read_table(os.path.join(root_strict, 'data', 'parquet', 'feasibility.parquet')).to_pylist():
            Rs[r['route_id']][r['direction']] = r
    return Rs


def pp_compare(R, Rs):
    """meta.night.pp: the minimum-fare pairs (group pp, the longest route of each pair) under the two readings; each
    pair counts with the better of its two directions (feasible, earliest arrival); Rs = strict_rows()"""

    def best(d):
        a = [r['earliest_arr'] for r in d.values() if r['feasible']]
        return min(a) if a else None
    pp_d = {rid for rid, d in R.items() if next(iter(d.values()))['group'] == 'pp'}
    pp_s = {rid for rid, d in Rs.items() if next(iter(d.values()))['group'] == 'pp'}
    if pp_d != pp_s:
        die(f'the two readings sweep different minimum-fare pairs ({len(pp_d)} / {len(pp_s)})')
    c = Counter()
    for rid in pp_d:
        a, b = best(R[rid]), best(Rs[rid])
        if a is not None and b is None:
            c['gained'] += 1
        elif a is None and b is not None:
            c['lost'] += 1
        elif a is not None and a < b:
            c['earlier'] += 1
        elif a is not None and a > b:
            die(f'{rid}: the default reading arrives later than the strict one ({a} > {b})')
    out = {k: c[k] for k in ('gained', 'earlier', 'lost')}
    return {'changed': sum(out.values()), **out}


def corrected_trains(night):
    """meta.dated.corrected: the trains whose open-data minutes / stops disagree with JR's December pages on 12/31 and
    1/1 and were corrected from them (night file base_corrections, counted by train number; since 2026-12-17) ->
    {'trains', 'fromTables', 'fromPages', 'stopDropped'} or None for a night file without these counts.  A night file
    built before the train-page corrections (base_correction_trains alone, without the two *_from_* counts) also gives
    None: the page then hides the sentence, as it did for those files.  fromPages = applied entries with from == 'train page' (src/build_dated_notes.py step (f2)), fromTables = the rest
    (JR's line tables); stopDropped = limited expresses whose open data has one stop JR's page does not show."""
    cnt = night.get('counts') or {}
    keys = ('base_correction_trains', 'base_correction_trains_from_line_tables', 'base_correction_trains_from_train_pages')
    if all(k not in cnt for k in keys):
        return None
    if all(k not in cnt for k in keys[1:]):
        applied = (night.get('base_corrections') or {}).get('applied')
        if isinstance(applied, list) and any(isinstance(x, dict) and x.get('from') == 'train page' for x in applied):
            die('base_corrections: the applied list has train-page corrections but the counts block does not count them')
        print('[night] base_corrections without the *_from_* counts (night file built before 2026-12-17): '
              'meta.dated.corrected = null', file=sys.stderr)
        return None
    if not all(isinstance(cnt.get(k), int) for k in keys):
        die('base_corrections: the counts block lacks one of ' + ', '.join(keys))
    applied = (night.get('base_corrections') or {}).get('applied')
    if not isinstance(applied, list) or not all(isinstance(x, dict) and x.get('number') for x in applied):
        die('base_corrections: no applied list beside the counts')
    pages = {x['number'] for x in applied if x.get('from') == 'train page'}
    tables = {x['number'] for x in applied if x.get('from') != 'train page'}
    if pages & tables or (len(pages | tables), len(tables), len(pages)) != tuple(cnt[k] for k in keys):
        die(f'base_corrections: the applied list ({len(pages | tables)} numbers: {len(tables)} from line tables, '
            f'{len(pages)} from train pages) and the counts block ({", ".join(f"{k} {cnt[k]}" for k in keys)}) disagree')
    rtype = {r.get('train_id'): r.get('type') for r in (night.get('trains') or []) + (night.get('replacements') or [])}
    dropped = defaultdict(set)
    for x in applied:
        for s in x.get('stops_dropped') or []:
            parts = s.split()          # '<open record> <station> HH:MM/HH:MM'
            if len(parts) != 3:
                die(f'base_corrections: cannot read the dropped stop {s!r} of {x["number"]}')
            dropped[x['number']].add(parts[1])
    for num, sts in dropped.items():
        types = {rtype.get(rid) for x in applied if x['number'] == num for rid in x.get('records') or []}
        if len(sts) != 1 or types != {'JR-East.LimitedExpress'}:
            die(f'base_corrections: {num} drops the stops {sorted(sts)} (types {types}); the page says '
                "'one stop of a limited express'")
    return {'trains': cnt[keys[0]], 'fromTables': cnt[keys[1]], 'fromPages': cnt[keys[2]], 'stopDropped': len(dropped)}


def ver_for_night(name, ver, night_sha):
    """a VER_* result without its nightSha when it was checked on this night file, else None (the page hides it)"""
    ver = dict(ver)
    if ver.pop('nightSha', None) != night_sha:
        print(f'[night] {name} was checked on another night file than this one ({night_sha[:8]}): published as null',
              file=sys.stderr)
        return None
    return ver


def chain_stamps(root):
    """the set of run_chain stamps in <root>/data/work/chain/status.json (one per step; a full run has one stamp)"""
    p = os.path.join(root, 'data', 'work', 'chain', 'status.json')
    with open(p, encoding='utf-8') as f:
        steps = json.load(f).get('steps', {})
    return {e.get('stamp') for e in steps.values()}


def check_ver_arrival_legs(night_sha, stamps, ver=None):
    """meta.arrivals.legsChecked: VER_ARRIVAL_LEGS['legs'] when it was checked on this night file (night_sha) and on
    the chain run of this tree (every step of status.json carries its chainStamp), else None (the page hides the
    sentence); dies when the constant is malformed"""
    if ver is None and VER_ARRIVAL_LEGS is None:
        return None
    ver = ver_for_night('VER_ARRIVAL_LEGS', VER_ARRIVAL_LEGS if ver is None else ver, night_sha)
    if ver is None:
        return None
    if not isinstance(ver.get('legs'), int) or ver['legs'] <= 0 or not ver.get('chainStamp'):
        die(f'VER_ARRIVAL_LEGS: malformed constant {ver}')
    if set(stamps) != {ver['chainStamp']}:
        print(f"[night] VER_ARRIVAL_LEGS was checked on the chain run {ver['chainStamp']}, this tree has "
              f'{sorted(map(str, stamps))}: published as null', file=sys.stderr)
        return None
    return ver['legs']


def check_ver_night_records(night, night_sha, ver=None):
    """meta.crosscheck.nightRecords: VER_NIGHT_RECORDS when it was checked on this night file (night_sha = sha256 of
    its bytes), else None; dies when the constant is inconsistent with that file"""
    ver = ver_for_night('VER_NIGHT_RECORDS', VER_NIGHT_RECORDS if ver is None else ver, night_sha)
    if ver is None:
        return None
    n = len(night.get('trains') or []) + len(night.get('replacements') or [])
    if ver['records'] != n:
        die(f"VER_NIGHT_RECORDS: verified {ver['records']} records, the night file has {n} (trains + replacements): "
            'compare the night file with JR\'s train pages again and update the constant')
    if ver['equal'] + ver['fromLineTable'] != ver['records']:
        die(f'VER_NIGHT_RECORDS: equal + fromLineTable != records ({ver})')
    return ver


def check_ver_ltd_runday(night, night_sha, ver=None):
    """meta.crosscheck.ltdRunDays: VER_LTD_RUNDAY when it was checked on this night file (night_sha), else None; dies
    when the constant is inconsistent: notRun must be the number of limited-express train-days that JR's dated notes
    cancel (dated_notes.applied.not_running)"""
    ver = ver_for_night('VER_LTD_RUNDAY', VER_LTD_RUNDAY if ver is None else ver, night_sha)
    if ver is None:
        return None
    if ver['run'] + ver['notRun'] != ver['trainDays'] or ver['trainDays'] != 2 * ver['trains'] \
            or not 0 < ver['numbers'] <= ver['trains']:
        die(f'VER_LTD_RUNDAY: inconsistent constant {ver}')
    nr = ((night.get('dated_notes') or {}).get('applied') or {}).get('not_running')
    if not isinstance(nr, list):
        die('VER_LTD_RUNDAY: the night file has no dated_notes.applied.not_running list')
    le_days = {(x.get('number'), x.get('day')) for x in nr if x.get('limited_express')}
    if len(le_days) != ver['notRun']:
        die(f"VER_LTD_RUNDAY: verified {ver['notRun']} limited-express train-days that do not run, the night file's "
            f'dated notes cancel {len(le_days)}: audit the run days on JR\'s train pages again and update the constant')
    return ver


def main():
    global PINS
    args = parse_args()
    # ------------------------------------------------------------------ overnight reading of this tree
    extra = SN.tree_policy()
    reading = SN.variant_of(extra)
    pol, night_sha, chain_end = SN.chain_state(ROOT)
    SN.check_recorded('data/work/chain/status.json', pol, extra)
    PINS = SN.Pins(reading, PIN_SETS, 'build_site_plans')
    root_strict = None
    if reading == 'default' and not args.no_alt:
        root_strict = strict_partner(args.strict_root, night_sha)
    print(f'[night] reading {reading} (extra {extra}); strict partner {root_strict}', file=sys.stderr)
    ENG = SN.NightEngine() if extra else None
    SPL = SN.StrictPlans(root_strict)
    RS = strict_rows(root_strict)
    core = json.load(open(args.core, encoding='utf-8'))
    names = core['st']['name']
    sidx = {n: i for i, n in enumerate(names)}
    night_names = {names[i] for i in core['night']['st']}
    if set(SN.policy_listed()) & night_names:
        die(f'extra stations {extra} lie on the announced all-night sections of core.json')
    with open(P('data', 'allnight_official.json'), 'rb') as f:
        night_bytes = f.read()
    night_file_sha = hashlib.sha256(night_bytes).hexdigest()
    night = json.loads(night_bytes.decode('utf-8'))

    def nx(it, legs=True, tag=''):
        return SN.nx_of(it, sidx, extra, SN.leg_times(it['legs']) if legs else None, tag)
    tt = json.load(open(P('data', 'transfer_times.json'), encoding='utf-8'))
    S = Strings()
    SP = LegSpecial()

    # ------------------------------------------------------------------ meta
    pairs = {(p['sid'], tuple(p['railways'])): p['minutes'] for p in tt['pairs']}
    st_tt = sorted(tt['stations'].items(), key=lambda x: (-x[1], x[0]))
    big = [f"{s} {m} 分钟" for s, m in st_tt if m >= 6]
    five = [s for s, m in st_tt if m == 5]
    cnt = night['counts']
    cc = night['crosscheck']
    # ---- JR's dated all-day notes for 12/31 and 1/1 (data/allnight_official.json dated_notes; src/build_dated_notes.py)
    dn = night.get('dated_notes') or die('allnight_official.json has no dated_notes block')
    dcnt, dap = dn.get('counts') or {}, dn.get('applied') or {}
    for k in ('dated_time_change_entries_applied', 'dated_cancellations', 'dated_extra_trains',
              'dated_extra_ltdexp_trains', 'dated_through_links'):
        if not isinstance(dcnt.get(k), int):
            die(f'dated_notes.counts.{k} missing')
        if cnt.get(k) != dcnt[k]:
            die(f'counts.{k} {cnt.get(k)} != dated_notes.counts.{k} {dcnt[k]}')
    for k in ('time_changes', 'not_running', 'extra', 'through_links'):
        if not isinstance(dap.get(k), list):
            die(f'dated_notes.applied.{k} missing')
    # a time change of a train without a regular instance in our data is added as an extra train: it is counted in
    # dated_extra_trains (build_dated_notes.py), so 'changed' leaves it out (no train is counted twice)
    tc_added = [x for x in dap['time_changes'] if x.get('how', '').startswith('added')]
    tc_repl = [x for x in dap['time_changes'] if x.get('how') == 'replacement']
    if len(tc_added) + len(tc_repl) != dcnt['dated_time_change_entries_applied']:
        die('dated time changes are neither replacements nor added extras')
    extra_all = dap['extra'] + tc_added
    dated = {'changed': len(tc_repl), 'notRunning': dcnt['dated_cancellations'], 'extra': dcnt['dated_extra_trains'],
             'extraOrdinary': sum(1 for x in extra_all if not x['limited_express']),
             'links': dcnt['dated_through_links']}
    if len(extra_all) != dated['extra'] or len(dap['not_running']) != dated['notRunning'] \
            or len(dap['through_links']) != dated['links'] \
            or dated['extra'] - dated['extraOrdinary'] != dcnt['dated_extra_ltdexp_trains'] + sum(1 for x in tc_added if x['limited_express']):
        die(f'dated_notes counts and applied lists disagree: {dated}')
    if {x['at'] for x in dap['through_links']} != {'大崎'}:
        die('a dated through link is not at 大崎')
    # 山手線 trains that JR's train pages show running on as the next lap at 大崎 (night file train_page_links); the
    # continuations whose second train is not in the night file stay unlinked: the model changes trains there
    tpl = night.get('train_page_links') or die('allnight_official.json has no train_page_links block')
    added = tpl['added']
    if len(added) != cnt.get('through_links_added_from_jr_train_pages') or {x['at'] for x in added} != {'大崎'} \
            or not all(re.fullmatch(r'\d+G', n) for x in added for n in x['numbers']):
        die('train_page_links: the added links are not the 山手線 links at 大崎 counted in the counts block')
    open_links = [x for x in tpl['one_side_in_night_file'] if x['at'] == '大崎']
    if not all(re.fullmatch(r'\d+G', n) for x in open_links for n in x['numbers']):
        die('train_page_links: an unlinked continuation at 大崎 is not a 山手線 train')
    dated['pageLinks'] = len(added)
    dated['openLinks'] = [[x['numbers'][0], x['numbers'][1], parse_t(f"{x['date'][5:7]}/{x['date'][8:10]} {x['arr']}")]
                          for x in sorted(open_links, key=lambda x: (x['date'], x['arr']))]
    # ---- through links across the regular / night-file boundary (night file boundary_links, src/boundary_links.py;
    # since 2026-12-17).  None with a night file built before (the page then keeps the sentence on the open links).
    bl = night.get('boundary_links')
    if bl is None:
        dated['boundary'] = None
    else:
        bl_added = bl.get('added')
        bl_sep = (cnt.get('boundary_pairs_not_linked') or {}).get('separate')
        if not isinstance(bl_added, list) or cnt.get('boundary_links_added') != len(bl_added) or not isinstance(bl_sep, int) \
                or bl_sep != sum(1 for x in bl.get('not_linked') or [] if x.get('outcome') == 'separate'):
            die('boundary_links: the block and the counts block disagree')
        if not all(x.get('day') in (0, 1) and re.fullmatch(r'\d\d:\d\d', x.get('arr', '')) for x in bl_added):
            die('boundary_links: an added link without day 0 / 1 or arrival HH:MM')
        absm = lambda s: int(s[:2]) * 60 + int(s[3:])   # noqa: E731  (absolute minutes since 12/31 00:00)
        srt = sorted(bl_added, key=lambda x: (absm(x['arr']), x['numbers']))
        dated['boundary'] = {'n': len(bl_added), 'n0': sum(1 for x in bl_added if x['day'] == 0),
                             'n1': sum(1 for x in bl_added if x['day'] == 1),
                             'at': sorted({x['at'] for x in bl_added}),
                             'links1': [[x['numbers'][0], x['numbers'][1], absm(x['arr'])] for x in srt if x['day'] == 1],
                             'separate': bl_sep}
    # ---- JR's published arrival minutes for the records of the night file (night file jr_arrivals, src/jr_arrivals.py;
    # since 2026-12-17): how many arrivals were taken from JR's train pages.  None with a night file built before.
    ja = night.get('jr_arrivals')
    if ja is None:
        arr_applied = None
    else:
        arr_applied = (ja.get('counts') or {}).get('jr_arrivals_applied')
        if not isinstance(arr_applied, int) or arr_applied != len(ja.get('applied') or []) \
                or arr_applied != cnt.get('jr_arrivals_applied'):
            die('jr_arrivals: counts, applied list and the counts block disagree')
    arrivals = {'jrApplied': arr_applied,
                'legsChecked': check_ver_arrival_legs(night_file_sha, chain_stamps(ROOT))}
    # ---- trains corrected from JR's December pages (night file base_corrections) and the verification facts of
    # 2026-12-17 (constants above, checked against this night file)
    dated['corrected'] = corrected_trains(night)
    ver_ltd = check_ver_ltd_runday(night, night_file_sha)
    ver_night = check_ver_night_records(night, night_file_sha)
    # ---- the night: announced stations, extra / changed trains, and the 青梅線 special rapid
    n_allnight = len(night['allnight_stations'])
    n_extra = sum(1 for e in night['extra_train_info'] if e.get('records'))
    n_repl = sum(1 for e in night['replacement_info'] if 'skipped' not in e)
    if (n_allnight, n_extra, n_repl) != (cnt['allnight_stations'], cnt['extra_trains'], cnt['replacement_trains']):
        die(f'night counts {(n_allnight, n_extra, n_repl)} != counts block')
    outside = night.get('allnight_stations_outside_announced') or []
    if cnt.get('allnight_outside_announced_included') or set(outside) & set(night['allnight_stations']):
        die('stations outside the announced sections are counted as all-night stations')
    ome = [t for t in night['trains'] if '武蔵御嶽神社初日の出号' in (t.get('name') or '')]
    ome_n = len({t['number'] for t in ome})
    ome_calls = {s['sid'] for t in ome for s in t['stops']}
    haijima = [s for t in ome for s in t['stops'] if s['sid'] == '拝島']
    haijima_w = [s for s in haijima if W[0] <= s['arr'] <= W[1] or W[0] <= s['dep'] <= W[1]]
    if not ome or not set(outside) <= ome_calls or not haijima:
        die(f'青梅線 special rapid: {ome_n} trains, outside stations not all served by it')
    print(f'[night] 青梅線 special rapid: {ome_n} trains, 拝島 {len(haijima)} calls, {len(haijima_w)} in 01:15-04:15; '
          f'dated {dated}', file=sys.stderr)
    outside_note = (f"青梅線 的 {len(outside)} 个车站（{'、'.join(x for x in ('拝島', '青梅', '御嶽') if x in outside)} 等）不在 JR 公布的 6 个夜间运行线区里；"
                    f"末班车开走以后停靠这些车站的是 {ome_n} 趟临时快速「武蔵御嶽神社初日の出号」，在 拝島 一共停 {len(haijima)} 次，"
                    f"其中 {len(haijima_w)} 次在 01:15–04:15 之间。末班车之后、各班临时快速之间车站是否一直开着，JR 没有公布。")
    # ---- arrivals after 01/01 24:00: the timetable holds the service days 12/31 and 1/1 only (schedule.day_sets_for,
    # --days 2); the search has no arrival deadline (src/schedule.py), a trip that ends after 24:00 on a train of the
    # 1/1 service day still counts as completed.  src/sweep_turnback.py MIDNIGHT = 2880 is used only to count such
    # arrivals and, for station 9, to prefer the direction whose recommended plan arrives by 24:00.
    import duckdb
    last_min = duckdb.connect().execute(
        f"select max(greatest(coalesce(s.arr_min, 0), coalesce(s.dep_min, 0))) from '{P('data', 'parquet', 'tt_stops.parquet')}' s "
        f"join '{P('data', 'parquet', 'tt_trains.parquet')}' t using (train_id) where t.calendar = 'SaturdayHoliday'").fetchone()[0]
    last_abs = 1440 + last_min
    if not 2880 < last_abs < 3000:
        die(f'last call of the 1/1 service day {last_abs} is not shortly after 24:00')
    last_hm = f"{(last_abs - 2880) // 60:02d}:{(last_abs - 2880) % 60:02d}"
    ol = dated['openLinks']
    open_txt = ''
    if ol:
        days = {m // 1440 for _, _, m in ol}
        if len(days) != 1:
            die(f'unlinked continuations at 大崎 on more than one day: {ol}')
        span = f"{h0(min(m for *_, m in ol) % 1440)}–{h0(max(m for *_, m in ol) % 1440)}"
        open_txt = (f"{'12 月 31 日' if days == {0} else '1 月 1 日'} {span} 之间还有 {len(ol)} 处"
                    f"（{'、'.join(f'{x}→{y}' for x, y, _ in ol)}）没有接上，本页在 大崎 按换车计算，"
                    "要留出换乘时间，所以结果只可能偏晚（或判为坐不完），不会偏早。")
    bd = dated['boundary']
    boundary_txt = ''
    if bd and bd['n']:
        at_txt = f"都在 {bd['at'][0]}" if len(bd['at']) == 1 else f"在 {'、'.join(bd['at'])}"
        days_txt = '，'.join(t for t in (f"12/31 夜里 {bd['n0']} 处" if bd['n0'] else '',
                                          f"1/1 清晨 {bd['n1']} 处：{'、'.join(f'{a}→{b}' for a, b, _ in bd['links1'])}" if bd['n1'] else '') if t)
        boundary_txt = (f"另有 {bd['n']} 处是白天的时刻数据和夜间数据交界处的直通（{days_txt}），{at_txt}，"
                        "按 JR 当天的列车页面接上，原车续乘、不算换车。"
                        + (f"交界处另外 {bd['separate']} 对前后两趟车，JR 当天的页面显示是两趟独立的列车，仍按换车计算。" if bd['separate'] else ''))
    cr = dated['corrected']
    corrected_txt = ''
    if cr and cr['trains']:
        corrected_txt = (f"还有 {cr['trains']} 个车次，开放数据里的时刻或停站和 JR 12 月时刻表网页（土曜・休日）不一致，"
                         f"本页这两天都按 JR 的网页更正（{cr['fromTables']} 个取自线路时刻表，{cr['fromPages']} 个取自列车页面）；"
                         "差别多数是几分钟" + (f"；其中 {cr['stopDropped']} 个特急车次，开放数据里有一个 JR 页面上没有的停站" if cr['stopDropped'] else '')
                         + '。这些更正在乘车表里不另加标记。')
    assumptions = [
        ['时刻表', '2026 年 3 月改点后的休日时刻表，12 月 31 日和 1 月 1 日都按休日ダイヤ运行；数据来自公共交通オープンデータセンター，经 mini-tokyo-3d 整理。'
                f"JR 东日本 2026 年 12 月时刻表的网页上，有些列车注明 12 月 31 日或 1 月 1 日改时刻、停运或加开，"
                f"本页把这些注记用在这两天的全天：改时刻的列车 {dated['changed']} 趟、停运 {dated['notRunning']} 趟、"
                f"加开 {dated['extra']} 趟（其中 {dated['extraOrdinary']} 趟是普通列车，其余是特急），"
                f"同一车次两天都有注记的按两趟算；另外 大崎 站有 {dated['links']} 处（日期注记）和 {dated['pageLinks']} 处"
                f"（JR 的列车页面）前一趟 山手線 列车接着开成下一趟，也照此计算。" + open_txt + boundary_txt + corrected_txt],
        ['夜间加开列车', f"取自 JR 东日本官方 2026 年 12 月时刻表：JR 公布的 6 个夜间运行线区上有夜间列车停靠的 {n_allnight} 个车站，"
                    f"{n_extra} 趟加开列车，另有 {n_repl} 趟当晚改了时刻的列车按官方时刻计算。"
                    + outside_note],
        ['换乘最少时间', f"默认 {tt['default']} 分钟；東京站 京葉線 {pairs.get(('東京', ('Keiyo', '*')), 18)} 分钟、"
                    f"東京站 総武快速線 地下站台 {pairs.get(('東京', ('SobuRapid', '*')), 10)} 分钟、"
                    f"武蔵小杉 南武線⇄横須賀線・湘南新宿ライン {pairs.get(('武蔵小杉', ('Nambu', 'Yokosuka|ShonanShinjuku')), 10)} 分钟、"
                    f"鶴見 换乘鶴見線 {pairs.get(('鶴見', ('Tsurumi', '*')), 6)} 分钟；"
                    + '、'.join(big) + '；' + '、'.join(five) + ' 等站 5 分钟。'],
        ['列车种类', '只坐普通列车和快速类列车，不使用特急（特急要另买特急券）。'],
        ['过夜规则', '这是本页计算的设定，不是 JR 的规定：1 月 1 日 01:15–04:15 之间，只能在 JR 公布的 6 个夜间运行线区上有夜间列车停靠的车站里候车，或者一直在车上。'],
        ['搜索范围', '这是本页计算的设定，不是 JR 的规定：首班车在 12 月 31 日 04:00–16:00 之间从起点出发，'
                 '对每一班可乘的首班车都求一遍最早到达的走法。'],
        ['到达时间', '这也是本页计算的设定：时刻表只放进 12 月 31 日和 1 月 1 日这两天开行的列车，'
                 f"其中 1 月 1 日的末班车要到 1 月 2 日 {last_hm} 左右才跑完。到达时间没有截止：在 1 月 1 日 24:00 以后"
                 '坐 1 月 1 日的末班车到达终点，也算坐完，页面把这种到达标成 1/2。第 9 站的方案在两个方向之间挑推荐方向时，'
                 '24:00 以前能到达的方向优先。'],
    ]
    meta = {
        'generated_at': chain_end,          # end of this tree's chain (the build is deterministic)
        'W': list(W), 'firstDep': list(FIRST_DEP),
        'assumptions': assumptions,
        'crosscheck': {'compared': cc['times_compared'], 'equal': cc['times_equal'],
                       'different': cc['times_different'], 'edgeNotCompared': cc['edge_times_not_comparable'],
                       'ltdRunDays': ver_ltd, 'nightRecords': ver_night},
        'nAllnightStations': cnt['allnight_stations'], 'nExtraTrains': cnt['extra_trains'],
        'types': TYPE_CODES,
        'dated': dated,
        'arrivals': arrivals,
        'night': SN.meta_night(reading, [sidx[x] for x in SN.policy_listed()], [sidx[x] for x in extra]),
    }

    # ------------------------------------------------------------------ champion
    champ_route = json.load(open(P('out', 'routes', 'mf001.json'), encoding='utf-8'))
    route_fwd = [sidx[n] for n in champ_route['stations']]
    champion = {'id': 'mf001', 'km10': champ_route['total10']}

    def pack_dir(D, key, prof, annot, fn):
        """Pack one plans file (every feasible first departure) of one direction and one transfer profile.
        deps[i][10] = number of changes shorter than the std table; in a non-std profile every transfer
        entry T[j] carries the std minimum as its 4th element (from the annotation file, matched by index)."""
        route = route_fwd if key == 'fwd' else route_fwd[::-1]
        deps, plans = [], []
        rec_i = None
        if len(annot['by_first_departure']) != len(D['plans']):
            die(f'{prof} {key}: annotation has {len(annot["by_first_departure"])} plans, plans file {len(D["plans"])}')
        for i, p in enumerate(D['plans']):
            assert p['feasible']
            if p['start']['abs'] == D['recommended_dep_abs']:
                rec_i = i
            an = annot['by_first_departure'].get(p['start']['time'][-5:])
            if an is None or an['dep_abs'] != p['start']['abs'] or an['arr_abs'] != p['end']['abs'] \
                    or len(an['transfers']) != len(p['transfers']):
                die(f'{prof} {key}: annotation does not match the plan of {p["start"]["time"]}')
            n_below = 0
            for t, at in zip(p['transfers'], an['transfers']):
                if at['station'] != t['sid'] or at['arrive'] != t['arrive'] or at['depart'] != t['depart'] \
                        or at['wait'] != t['wait_min'] or at['min_profile'] != t['min_required']:
                    die(f'{prof} {key} {p["start"]["time"]}: annotated change {at} does not match {t["sid"]} {t["arrive"]}')
                if at['below_std'] != (at['wait'] < at['std_min']):
                    die(f'{prof} {key}: below_std flag inconsistent at {at["station"]} {at["arrive"]}')
                if prof == 'std' and at['std_min'] != t['min_required']:
                    die(f'std {key}: std minimum differs from the plan minimum at {t["sid"]}')
                n_below += at['below_std']
            if n_below != an['n_below_std'] or (prof == 'std' and n_below):
                die(f'{prof} {key} {p["start"]["time"]}: {n_below} changes below std, annotation says {an["n_below_std"]}')
            legs = []
            km_sum = 0
            for l in p['legs']:
                assert names[route[l['from_idx']]] == l['from'] and names[route[l['to_idx']]] == l['to'], l
                special = SP(l)
                SP.note(special, l['train'])
                train = re.sub(r'\s*\(.*\)$', '', l['train'])
                dest = re.sub(r'\s+\d{4}$', '', SP.dest(l))
                if l['type'] not in TYPE_CODES:
                    TYPE_CODES.append(l['type'])
                k10 = round(l['km'] * 10)
                km_sum += k10
                legs.append([l['dep_abs'], l['arr_abs'], l['from_idx'], l['to_idx'], S(train),
                             TYPE_CODES.index(l['type']), S(dest), k10, l['n_stops'], special])
            assert km_sum == champ_route['total10'], (key, i, km_sum)
            trs = []
            for t, at in zip(p['transfers'], an['transfers']):
                f = (1 if t['critical'] else 0) | (2 if t['delaying'] else 0) | (4 if t['allnight_station'] else 0)
                tr = [t['min_required'], f, t['if_missed_arrival_abs'] if t['if_missed_arrival_abs'] is not None else -1]
                if prof != 'std':
                    tr.append(at['std_min'])
                trs.append(tr)
            on = p.get('overnight') or {}
            pieces = []
            for pc in sorted(on.get('pieces', []), key=lambda x: parse_t(x['from'])):
                if pc['where'] == 'on train':
                    pieces.append([-1, parse_t(pc['from']), parse_t(pc['to']), S(re.sub(r'\s*\(.*\)$', '', pc['train']))])
                else:
                    pieces.append([sidx[pc['where']], parse_t(pc['from']), parse_t(pc['to']), -1])
            ss = p['slack_summary']
            where = on.get('where')
            deps.append([p['start']['abs'], p['end']['abs'], p['duration_min'], p['n_transfers'],
                         sidx.get(where, -1), ss['n_critical'], ss['n_delaying'],
                         ss['min_critical_buffer'] if ss['min_critical_buffer'] is not None else -1,
                         p['min_buffer_min'], 1 if p['pareto'] else 0, n_below])
            plan = {'L': legs, 'T': trs, 'O': pieces}
            x = nx(p, tag=f'champion {prof} {key} {p["start"]["time"]}')
            if x:
                plan['nx'] = x
            if p['transfers'] and 'latest_dep_feasible_abs' in p['transfers'][0]:
                plan['late'] = [[t.get('latest_dep_same_arrival_abs'), t.get('latest_dep_feasible_abs'),
                                 parse_t(t.get('latest_dep_feasible_arrival'))] for t in p['transfers']]
                # the changes whose late values rely on an extra station (default reading with a strict partner)
                lx = None if x else SPL.lx(os.path.relpath(fn, ROOT), p, tag=f'champion {prof} {key}')
                if lx:
                    plan['lx'] = lx
            plans.append(plan)
        if rec_i is None:
            die(f'{prof} {key}: recommended departure not among the plans')
        par = [i for i, d in enumerate(deps) if d[9]]
        out = {'nTried': D['n_boarding_departures_tried'], 'rec': rec_i, 'paretoLatest': par[-1] if par else None,
               'deps': deps, 'plans': plans}
        if prof == 'std':
            out = {'from': sidx[D['from']], 'to': sidx[D['to']], 'route': route, **out}
        print(f"[champ {prof} {key}] {len(plans)} plans, rec #{rec_i}, pareto {par}", file=sys.stderr)
        return out

    TP = json.load(open(P('out', 'turnback_profiles.json'), encoding='utf-8'))
    SN.check_recorded('out/turnback_profiles.json', TP['meta']['flags'].get('night_wait_extra'), extra)
    if TP['meta']['profiles_order'] != PROFILES:
        die(f"profiles_order {TP['meta']['profiles_order']} != {PROFILES}")
    prof_champ = {}
    for prof in PROFILES:
        for key in ('fwd', 'rev'):
            fn = (P('out', 'itineraries', f'champion_{key}_plans.json') if prof == 'std'
                  else P('out', 'itineraries', 'profiles', f'champion_{key}_plans_{prof}.json'))
            D = json.load(open(fn, encoding='utf-8'))
            SN.check_recorded(os.path.relpath(fn, ROOT), (D.get('flags') or {}).get('night_wait_extra'), extra)
            annot = json.load(open(P('out', 'itineraries', 'profiles', f'annot_champion_{key}_{prof}.json'), encoding='utf-8'))
            if annot['profile'] != prof or annot['direction'] not in (key, {'fwd': 'forward', 'rev': 'reverse'}[key]):
                die(f'annotation file of {prof} {key} is labelled {annot["profile"]} {annot["direction"]}')
            packed = pack_dir(D, key, prof, annot, fn)
            check_champion(prof, key, packed, TP['champion'][prof][key])
            if prof == 'std':
                champion[key] = packed
            else:
                prof_champ.setdefault(prof, {})[key] = packed
    champion['prof'] = prof_champ

    # ------------------------------------------------------------------ sweep rows
    rows = pq.read_table(P('data', 'parquet', 'feasibility.parquet')).to_pylist()
    R = defaultdict(dict)
    for r in rows:
        R[r['route_id']][r['direction']] = r

    def status(d):
        rs = list(d.values())
        if not rs[0]['covered']:
            return 'no-data'
        return 'feasible' if any(r['feasible'] for r in rs) else 'infeasible'

    def official(where):
        if where is None:
            return None
        return where in night_names

    row_nx_memo = {}

    def row_nx(r):
        """nx of the representative (earliest-arrival) plan of a sweep row; the sweep keeps no plan, so the engine
        recomputes it exactly as src/sweep.py did (site_night.NightEngine.sweep_row_plan)"""
        if not extra or not r['feasible']:
            return None
        k = (r['route_id'], r['direction'])
        if k not in row_nx_memo:
            row_nx_memo[k] = nx(ENG.sweep_row_plan(r), tag=f'sweep row {k}')
        return row_nx_memo[k]

    def dur_nx(r):
        """1 when the row's shortest duration needs an extra station: with a strict partner, the strict reading's
        same row is infeasible or its best duration is longer (the strict feasible set is a subset of the default
        one, so a shorter default duration must wait at an extra station); null otherwise or without a partner"""
        if not root_strict or not r['feasible']:
            return None
        s = RS.get(r['route_id'], {}).get(r['direction'])
        if s is None:
            die(f"{r['route_id']} {r['direction']}: missing in the strict partner's sweep")
        if s['feasible'] and s['best_duration_min'] < r['best_duration_min']:
            die(f"{r['route_id']} {r['direction']}: the strict reading has a shorter best duration")
        return 1 if not s['feasible'] or s['best_duration_min'] > r['best_duration_min'] else None

    def alt_row(r):
        """14 fields + [14] nx of the row's earliest plan (null without) + [15] dur_nx (1: the shortest duration
        needs an extra station; null)"""
        a, b = (r['a'], r['b']) if r['direction'] == 'fwd' else (r['b'], r['a'])
        return [sidx[a], sidx[b], r['total10'], r['direction'], r['n_feasible_departures'], r['earliest_dep'],
                r['latest_dep'], r['earliest_arr'], r['best_duration_min'],
                sidx.get(r['overnight_where'], -1) if r['overnight_where'] else -1,
                {True: 1, False: 0, None: -1}[official(r['overnight_where'])], r['n_transfers'], r['route_id'],
                r['allnight_special_legs'], row_nx(r), dur_nx(r)]

    champ_pair = frozenset(('北小金', '馬橋'))
    pp = {rid: d for rid, d in R.items() if next(iter(d.values()))['group'] == 'pp'}
    st_pp = Counter(status(d) for d in pp.values())
    cand = [r for d in pp.values() for r in d.values()
            if r['feasible'] and frozenset((r['a'], r['b'])) != champ_pair]
    cand += [r for r in R['mf002'].values() if r['feasible']]
    cand.sort(key=lambda r: (-r['total10'], r['earliest_arr'], r['route_id'], r['direction']))
    alt_rows = [alt_row(r) for r in cand[:30]]
    ov = Counter()
    for d in pp.values():
        for r in d.values():
            if r['feasible']:
                ov[r['overnight_where'] or '-'] += 1
    feas_dirs = Counter(k for d in pp.values() for k, r in d.items() if r['feasible'])
    mf002 = {k: alt_row(r) for k, r in R['mf002'].items()}
    alternatives = {
        'counts': {'pairs': len(pp), 'covered': st_pp['feasible'] + st_pp['infeasible'],
                   'feasible': st_pp['feasible'], 'infeasible': st_pp['infeasible'],
                   'noData': st_pp['no-data'], 'feasibleDirs': sum(feas_dirs.values())},
        'overnight': [[sidx.get(w, -1), n, 1 if w in night_names else 0 if w != '-' else -1]
                      for w, n in ov.most_common()],
        'rows': alt_rows,
        'mf002': mf002,
    }
    # minimum-fare pairs not evaluated: [a, b, 'suspended' | 'nodata', line names of the uncovered stretch]
    import duckdb
    susp = json.load(open(P('data', 'service_suspensions.json'), encoding='utf-8'))['suspensions']
    sus_ids = [i for s in susp for i in s['suspended_station_ids']]
    sus_st = {x for (x,) in duckdb.connect().execute(
        f"select distinct sid from '{P('data', 'parquet', 'tt_station_map.parquet')}' where list_contains(?, station_id)",
        [sus_ids]).fetchall()}
    if len(sus_st) != len(set(sus_ids)):
        die(f'suspended stations {sus_ids} -> {sus_st}')
    seg_line = {}
    for a_, b_, _km, li, _ch in core['seg']:
        seg_line[(a_, b_)] = seg_line[(b_, a_)] = core['lines'][li]
    no_data = []
    for rid in sorted(pp):
        d = pp[rid]
        if status(d) != 'no-data':
            continue
        r0 = d.get('fwd') or next(iter(d.values()))
        unc = [x for r in d.values() for x in (r['uncovered'] or [])]
        st_names = json.load(open(P(r0['route_file']), encoding='utf-8'))['stations']
        if r0['a'] != st_names[0] or r0['b'] != st_names[-1]:
            die(f'{rid}: route file does not run {r0["a"]} -> {r0["b"]}')
        # the stations of the uncovered stretches, along the route
        unc_st = set()
        for u in set(unc):
            x, y = u.split('–')
            i, j = st_names.index(x), st_names.index(y)
            unc_st.update(st_names[min(i, j):max(i, j) + 1])
        lines_ = []
        for x, y in zip(st_names, st_names[1:]):
            if x in unc_st and y in unc_st and seg_line[(sidx[x], sidx[y])] not in lines_:
                lines_.append(seg_line[(sidx[x], sidx[y])])
        why = 'suspended' if unc_st & sus_st else 'nodata'
        no_data.append([sidx[r0['a']], sidx[r0['b']], why, lines_])
    if len(no_data) != alternatives['counts']['noData']:
        die(f'noData list {len(no_data)} != counts {alternatives["counts"]["noData"]}')
    alternatives['noData'] = no_data
    print(f"[alt] not evaluated: {Counter(x[2] for x in no_data)}, lines {Counter(l for x in no_data for l in x[3])}",
          file=sys.stderr)
    # optional leg lists from the sweep export (out/itineraries.json, written by "sweep.py export"):
    # alternatives[*].best = {direction: 'fwd'|'rev', plan: {dep_abs, arr_abs, legs: [...]}} holds one
    # validated example plan per exported route; attach it to the matching (route, direction) table row.
    exp = P('out', 'itineraries.json')
    if os.path.exists(exp):
        try:
            E = json.load(open(exp, encoding='utf-8'))
            SN.check_recorded('out/itineraries.json', E['meta'].get('night_wait_extra'), extra)
            want = {(r[12], r[3]) for r in alt_rows}
            legs_by = {}
            for a in E.get('alternatives', []):
                b = a.get('best') or a
                pl = b.get('plan') or {}
                d = {'forward': 'fwd', 'reverse': 'rev'}.get(b.get('direction'), b.get('direction'))
                if (a.get('route_id'), d) not in want or not pl.get('legs'):
                    continue
                L = []
                for l in pl['legs']:
                    if l['type'] not in TYPE_CODES:
                        TYPE_CODES.append(l['type'])
                    L.append([l['dep_abs'], l['arr_abs'], sidx[l['from']], sidx[l['to']],
                              S(re.sub(r'\s*\(.*\)$', '', l['train'])), TYPE_CODES.index(l['type']),
                              round(l['km'] * 10)])
                assert sum(x[6] for x in L) == round(a['km'] * 10), (a['route_id'], d)
                assert L[0][0] == pl['dep_abs'] and L[-1][1] == pl['arr_abs']
                o = {'d': pl['dep_abs'], 'a': pl['arr_abs'], 'L': L}
                # the overnight fields of the exported plan: its own itinerary file (out/itineraries/sweep/<id>.json)
                itf = P('out', 'itineraries', 'sweep', pl['id'] + '.json')
                it = json.load(open(itf, encoding='utf-8'))
                if SN.leg_times(it['legs']) != SN.leg_times(pl['legs']):
                    die(f'{itf}: legs differ from the plan of out/itineraries.json')
                SN.check_recorded(os.path.relpath(itf, ROOT), (it.get('flags') or {}).get('night_wait_extra'), extra)
                x = nx(it, tag=f'alternative {pl["id"]}')
                if x:
                    o['nx'] = x
                legs_by[f"{a['route_id']}|{d}"] = o
            if legs_by:
                alternatives['legs'] = legs_by
            print(f"[alt] example plans from itineraries.json for {len(legs_by)} rows", file=sys.stderr)
        except Exception as e:  # the page works without it
            print('[alt] itineraries.json not usable:', repr(e), file=sys.stderr)

    # ------------------------------------------------------------------ ladder
    bounds = {}
    bp = P('data', 'parquet', 'feasibility_ladder_bounds.json')
    if os.path.exists(bp):
        bounds = json.load(open(bp, encoding='utf-8'))['levels']
    feas_pool = []
    for rid, d in R.items():
        r0 = next(iter(d.values()))
        if r0['fare_ticket'] is not None and any(r['feasible'] for r in d.values()):
            feas_pool.append((r0['total10'], r0['fare_ticket'], rid))
    feas_pool.sort(key=lambda x: (-x[0], x[2]))

    def best_dir(d):
        fr = [r for r in d.values() if r['feasible']]
        return min(fr, key=lambda r: (r['earliest_arr'], r['direction'])) if fr else None

    ladder = []
    for lv in [r for r in core['ladder'] if r['frontier']]:
        L = lv['ticket']
        d = R.get(f'ld{L}_1')
        assert d, L
        r0 = next(iter(d.values()))
        stt = status(d)
        o = {'fare': L, 'km10': r0['total10'], 'a': sidx[r0['a']], 'b': sidx[r0['b']], 'status': stt}
        if stt == 'feasible':
            b = best_dir(d)
            o['dirs'] = sorted(k for k, r in d.items() if r['feasible'])
            o['best'] = [b['direction'], b['n_feasible_departures'], b['earliest_dep'], b['latest_dep'],
                         b['earliest_arr'], row_nx(b)]
        elif stt == 'infeasible':
            rr = d.get('fwd') or r0
            m = re.search(r'have no usable train at all: ([^;]+)', rr['explain_reason'] or '')
            o['stuck'] = [S(rr['explain_furthest']), parse_t(rr['explain_time']), S(m.group(1) if m else None)]
        else:
            o['uncovered'] = [S(x) for x in (r0['uncovered'] or [])[:4]]
        if stt != 'feasible':
            fb = next(((k, f, rid) for k, f, rid in feas_pool if f <= L), None)
            if fb:
                dd = R[fb[2]]
                b = best_dir(dd)
                rr0 = next(iter(dd.values()))
                o['fallback'] = [fb[2], fb[0], sidx[rr0['a']], sidx[rr0['b']], fb[1], b['direction'],
                                 b['earliest_arr'], row_nx(b)]
            bd = bounds.get(str(L))
            if bd:
                o['coveredBound10'] = bd['ub10']
        ladder.append(o)

    # ------------------------------------------------------------------ variant
    V = json.load(open(P('out', 'variant_tadpole.json'), encoding='utf-8'))
    top = []
    for r in V['minfare_top'][:5]:
        st = r['st']
        rv = st[-1]
        first = st.index(rv)
        assert first < len(st) - 1
        top.append({'a': sidx[r['a']], 'b': sidx[r['b']], 'km10': r['total10'], 'gain10': r['gain10'],
                    'st': st, 'loopFrom': first})
    tp1 = json.load(open(P('out', 'routes_variant', 'tp001.json'), encoding='utf-8'))
    assert [sidx[n] for n in tp1['stations']] == top[0]['st'], 'tp001 differs from minfare_top[0]'
    assert tp1['loop_from_index'] == top[0]['loopFrom']
    variant = {'simple10': V['simple_opt10'], 'top': top,
               'ladder': [[x['ticket'], x['simple10'], x['tadpole10']] for x in V['ladder']]}
    # 6の字 combined with turn-backs, overlap 'ends' (src/variant_tadpole_turnback.py; station 11 of the page);
    # optional block.  Per reading: value, next value, sequences, witness, timetable.
    vtb = P('out', 'variant_tadpole_tb.json')
    if os.path.exists(vtb):
        VT = json.load(open(vtb, encoding='utf-8'))
        SN.check_recorded('out/variant_tadpole_tb.json', VT.get('night_wait_extra'), extra)
        variant['tadpoleTb'] = {}

        def nx_waits(nxl):
            """[[station, arr, dep, 1 if the plan waits there all night (mode full) else 0, number of plans], ...]
            over the non-null nx of a list of plans, sorted"""
            c = Counter((u[0], u[1], u[2], 1 if x['m'] == 'full' else 0) for x in nxl if x for u in x['u'])
            return [[*k, n] for k, n in sorted(c.items())]

        def tt_item(t, b_name, wit):
            # via = page index of the station before the final ride to the end (prefix 'A .. X', last ride 'X -> B')
            m = re.match(r'(\S+) -> (\S+)$', t['last_ride'])
            if not m or m.group(2) != b_name or not t['prefix'].split(' (')[0].endswith(' .. ' + m.group(1)) \
                    or not t['witness'].endswith(' via ' + m.group(1)):
                die(f"tadpoleTb: cannot read the last ride {t['last_ride']!r} / {t['prefix']!r} / {t['witness']!r}")
            o = {'via': sidx[m.group(1)], 'status': t['status'], 'nTried': t['first_departures_tried'],
                 'nDeps': len(t['feasible_first_departures']),
                 'deps': t['feasible_first_departures'], 'earliestArr': parse_t(t['earliest_arrival'])}
            # the exact reading with staying on board through the last junction allowed
            # (src/variant_tadpole_turnback.py 'onboard'); the fields above are the change-of-train upper bound
            ob = t.get('onboard')
            if ob is None:
                die('tadpoleTb: no stay-on-board reading (re-run src/variant_tadpole_turnback.py --timetable-only)')
            if ob['first_departures_tried'] != o['nTried'] or ob['n_feasible'] != len(ob['feasible_first_departures']) \
                    or not set(o['deps']) <= set(ob['feasible_first_departures']):
                die(f'tadpoleTb: stay-on-board counts inconsistent with the change-of-train reading ({ob["n_feasible"]})')
            ea = parse_t(ob['earliest_arrival']) if ob['earliest_arrival'] else None
            if (ea is None) != (ob['status'] != 'feasible') or (ea is not None and o['earliestArr'] is not None
                                                                   and ea > o['earliestArr']):
                die(f'tadpoleTb: stay-on-board arrival {ob["earliest_arrival"]} vs change of train {t["earliest_arrival"]}')
            o['ob'] = {'status': ob['status'], 'nDeps': ob['n_feasible'], 'deps': ob['feasible_first_departures'],
                       'earliestArr': ea}
            if ea is not None:
                pl = ob['earliest_plan']
                last = pl['legs'][-1]
                o['ob'].update({'thru': int(bool(pl['through_last_junction'])), 'lastFrom': sidx[last['from']],
                                'lastTrain': re.sub(r'\s*\(.*\)$', '', last['train'])})
                # the page explains an earlier stay-on-board arrival only as riding through the
                # last junction; an earlier plan that changes at n (reached on another railway) has no wording
                if o['earliestArr'] is not None and ea < o['earliestArr'] and not o['ob']['thru']:
                    die(f'tadpoleTb: stay-on-board plan arrives earlier ({ob["earliest_arrival"]}) but changes at the '
                        f'last junction; the station 11 remark has no wording for this case')
            if extra:
                # overnight need: the earliest change-of-train plan (its row) and every row; the stay-on-board
                # earliest plan; the stay-on-board departures are recomputed (the output keeps no plan per departure):
                # a departure needs an extra station iff its arrival without one is later (schedule.plan_search)
                tag = f"tadpoleTb {t['witness']}"
                eap = t.get('earliest_arrival_plan')
                o['nx'] = nx(eap, legs=False, tag=tag) if eap else None
                o['nxDeps'] = [r['first_dep'][6:] for r in t['rows']
                               if r.get('final_arr') and nx(r, legs=False, tag=f"{tag} {r['first_dep']}")]
                if not set(o['nxDeps']) <= set(o['deps']):
                    die(f'{tag}: nxDeps not among the departures')
                o['ob']['nx'] = None
                o['ob']['nxDeps'] = []
                o['ob']['nx3'] = 0
                if ea is not None:
                    o['ob']['nx'] = nx(ob['earliest_plan'], tag=f'{tag} on board')
                    it, per = ENG.tadpole_onboard(wit, t['ltdexp'], ob)
                    if nx(it, tag=f'{tag} on board (recomputed)') != o['ob']['nx']:
                        die(f'{tag}: the recomputed stay-on-board earliest plan has another overnight need')
                    o['ob']['nxDeps'] = [h0(d) for d, a, a_s, _it in per if a_s != a]
                    # beyond the contract: how many of them wait at the extra station across 03:00 (the cross-check
                    # sentence of station 10 names such waits); every one must have a wait at an extra station
                    nxs = [nx(it_d, tag=f'{tag} on board {h0(d)}') for d, a, a_s, it_d in per if it_d is not None]
                    if not all(nxs):
                        die(f'{tag}: a stay-on-board departure arrives later without the extra station but its plan '
                            'has no wait there')
                    o['ob']['nx3'] = sum(1 for x in nxs if any(u[1] < 1620 < u[2] for u in x['u']))
                    o['ob']['nxW'] = nx_waits(nxs)
                o['nx3'] = sum(1 for r in t['rows'] if r.get('final_arr') and any(
                    u['arr_abs'] < 1620 < u['dep_abs'] for u in (nx(r, legs=False, tag=tag) and r['night_extra_use'] or [])))
                # beyond the contract: the distinct waits of those departures (station 11 names station and times)
                o['nxW'] = nx_waits([nx(r, legs=False, tag=tag) for r in t['rows'] if r.get('final_arr')])
            dg = t.get('diagnosis')
            if dg:
                if isinstance(dg, str):
                    import ast
                    dg = ast.literal_eval(dg)          # stored as the repr of a list of dicts
                if len(dg) != 1:
                    die(f'tadpoleTb: {len(dg)} diagnosis entries')
                g = dg[0]
                frm = re.match(r'(\S+) -> (\S+)$', g['hop']).group(1)
                reach = g.get(f'earliest_arrival_at_{frm}') or die(f'tadpoleTb: no earliest arrival at {frm}')
                lx = []
                for s in g['limited_express_departures']:
                    mm = re.match(r'(\d\d/\d\d \d\d:\d\d) (\S+) (.+)$', s)
                    lx.append((parse_t(mm.group(1)), mm.group(2), mm.group(3)))
                per_day = defaultdict(list)
                for a, num, nm in lx:
                    per_day[a // 1440].append((a % 1440, num, nm))
                days = list(per_day.values())
                if any(sorted(d) != sorted(days[0]) for d in days):
                    die('tadpoleTb: the limited expresses differ between the two days')
                d0_ = sorted(days[0])
                o['diag'] = {'reach': parse_t(reach), 'reachSt': sidx[frm], 'ltdN': len(d0_), 'ltdFirst': d0_[0][0],
                             'ltdLast': d0_[-1][0], 'ltdLastName': d0_[-1][2]}
                if t['status'] != 'not shown feasible' or o['diag']['reach'] % 1440 <= o['diag']['ltdLast'] \
                        and o['diag']['reach'] < 2880:
                    die(f"tadpoleTb: diagnosis {o['diag']} does not explain status {t['status']}")
            return o

        for rd, Rd in VT['readings'].items():
            w = Rd['witnesses'][0]
            variant['tadpoleTb'][rd] = {
                'value10': Rd['value10'], 'nSeq': Rd['n_sequences_at_value'], 'next10': Rd['next_value10'],
                'nSeqNext': Rd['n_sequences_at_next'], 'a': sidx[w['a']], 'b': sidx[w['b']],
                'route10': w['route10'], 'loopFrom': w['loop_from_index'],
                'st': [sidx[s] for s in w['stations']],
                'tb': [[t['label'], round(t['km'] * 10), t['train_check']['needs']] for t in w['turnbacks']],
                'tt': [tt_item(t, w['b'], Rd['witnesses'][k]) for k, t in enumerate(Rd['timetable'])]}
            if len(Rd['timetable']) != len(Rd['witnesses']):
                die(f'tadpoleTb {rd}: {len(Rd["timetable"])} timetable items for {len(Rd["witnesses"])} witnesses')
        ltd = variant['tadpoleTb'].get('ltd1')
        if ltd and not all('diag' in t for t in ltd['tt']):
            die('tadpoleTb ltd1: a timetable item has no diagnosis')

    # ------------------------------------------------------------------ transfer-margin profiles
    # the three tables (comparison block) and the headline results of station 9's plans under each of them
    meta['profiles'] = [{'id': p, 'zh': PROFILE_ZH[p], 'default': p == 'std', 'factor': TP['meta']['tables'][p]['factor']}
                        for p in PROFILES]
    meta['classes'] = transfer_classes()
    if [x['id'] for x in TP['profiles']] != PROFILES or not TP['profiles'][0]['default']:
        die('out/turnback_profiles.json profiles are not std (default), x075, x050')
    tbsum = {}
    tb_std = {}
    for key in ('p1048', 'p1050', 'community'):
        for prof in PROFILES:
            b = TP['plans'][key][prof]
            d = b['recommended_direction']
            od = 'fwd' if d == 'rev' else 'rev'
            pl = b['plan']
            dd = b['departures'][d]
            if dd['n_feasible_departures'] != len(dd['departures']) or round(pl['ridden_km'] * 10) != TB_KM10[key] \
                    or b['profile'] != prof:
                die(f'turn-back plan {key} {prof}: departure count, ridden km or profile label inconsistent')
            PINS.check('tb', (key, prof), (d, len(dd['departures']), h0(pl['dep_abs']), h1(pl['arr_abs']),
                                           pl['n_below_std'], len(b['departures'][od]['departures'])
                                           if PINS.want('tb', (key, prof))[5] is not None else None))
            if prof == 'std':
                tb_std[key] = (d, pl['dep_abs'], pl['arr_abs'], len(b['departures']['fwd']['departures']),
                               len(b['departures']['rev']['departures']))
            # the overnight need of the recommended plan: its entry in the departures file of that direction
            pf = b['all_departures'][d]['plans_file']
            Dp = json.load(open(P(pf), encoding='utf-8'))
            SN.check_recorded(pf, (Dp.get('flags') or {}).get('night_wait_extra'), extra)
            pr = next((p for p in Dp['plans'] if p['start']['abs'] == pl['dep_abs']), None)
            if pr is None or pr['end']['abs'] != pl['arr_abs'] or SN.leg_times(pr['legs']) != SN.leg_times(pl['legs']):
                die(f'turn-back plan {key} {prof}: the recommended plan is not the one of {pf}')
            tbsum.setdefault(key, {})[prof] = [d, len(dd['departures']), pl['dep_abs'], pl['arr_abs'], pl['n_below_std'],
                                              round(pl['ridden_km'] * 10), nx(pr, tag=f'profTb {key} {prof}')]
    check_profiles_pins(extra, {k: (champion[k]['deps'][champion[k]['rec']][0], champion[k]['deps'][champion[k]['rec']][1])
                                for k in ('fwd', 'rev')}, tb_std)
    meta['profTb'] = tbsum

    # the #verify row: our 16:35 against the riders' 16:25, explained by the change at 日暮里
    def nippori(prof, key='fwd'):
        D = champion[key] if prof == 'std' else champion['prof'][prof][key]
        p = D['plans'][D['rec']]
        r = route_fwd
        for j, t in enumerate(p['T']):
            st = r[p['L'][j][3]]
            if names[st] == '日暮里':
                return {'arr': p['L'][j][1], 'dep': p['L'][j + 1][0], 'req': t[0], 'end': p['L'][-1][1]}
        die(f'no change at 日暮里 in the recommended {prof} plan')
    nip_std, nip_x = nippori('std'), nippori('x075')
    PINS.check('nippori', None, (nip_std['req'], nip_x['req'], nip_x['dep'] - nip_x['arr'], h1(nip_x['end']),
                                 h1(nip_std['end'])))
    if nip_x['arr'] != nip_std['arr']:
        die(f'日暮里 explanation no longer holds: std {nip_std}, x075 {nip_x}')
    meta['nippori'] = {'std': nip_std, 'x075': nip_x}

    # ------------------------------------------------------------------ the strict partner (default reading)
    if root_strict:
        meta['night']['alt'] = STRICT_ALT
        meta['night']['pp'] = pp_compare(R, RS)
        if meta['night']['pp']['lost']:
            die(f"pp: {meta['night']['pp']['lost']} pairs feasible only under the strict reading")
    PINS.finish()
    print(f"[night] {reading}: meta.night {meta['night']}; {ENG.n_plans if ENG else 0} plans recomputed for nx",
          file=sys.stderr)

    out = {'meta': meta, 'strings': S.list, 'champion': champion, 'alternatives': alternatives,
           'ladder': ladder, 'variant': variant}
    OUTF = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(OUTF), exist_ok=True)
    tmp = OUTF + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, OUTF)
    print(f"wrote {OUTF}: {os.path.getsize(OUTF) / 1024:.0f} KB; pp {dict(st_pp)}; alt rows {len(alt_rows)}",
          file=sys.stderr)
    print(f'[special] champion legs (all profiles, directions, departures): {SP.summary()}', file=sys.stderr)


if __name__ == '__main__':
    main()
