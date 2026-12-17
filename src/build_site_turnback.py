#!/usr/bin/env python3
"""Build site/data/turnback.json (the 折返特例 station of the explainer page).

Usage:  .venv/bin/python -I src/build_site_turnback.py [--out PATH] [--core PATH] [--strict-root DIR | --no-alt]

Overnight reading: the one of the tree the script runs in (src/site_night.py), exactly as src/build_site_plans.py:
the main tree writes the DEFAULT reading to site/data/turnback.json (meta.night.alt names turnback_strict.json); the
strict tree runs its own copy with --core <main>/site/data/core.json --out <main>/site/data/turnback_strict.json.
Every chain output read here must record the same overnight-wait policy, else the build stops.

Inputs (read only):
  out/turnback.json                       every result of src/sweep_turnback.py (rules, counts, ladder, ridden, plans)
  data/turnback_rules.json                rule table (verbatim article text, preambles, policy)
  core.json (--core)                      station indices, segments and lines of the page (map + leg geometry)
  data/parquet/feasibility.parquet        off sweep rows         } only for the largest earlier arrival
  data/parquet/feasibility_tb.parquet     turn-back sweep rows   } of an already-feasible route-direction
  out/itineraries/turnback/routes/*.json  station list of the rescued example route
  tests/verify/turnback_*_verify.md       verification figures and the published 1049.6 km legs (parsed, not typed)
  research/turnback_practice.md           the riders' quote of the limited-express charge
  out/turnback_profiles.json              the three plans under the transfer profiles std / x075 / x050
                                          (src/plans_profiles.py); data/transfer_times{,_x075,_x050}.json
  out/itineraries/profiles/{p1048,p1050,community}_{fwd,rev}_plans_{std,x075,x050}.json   every feasible first
                                          departure of each plan, table and direction, with its whole itinerary
  out/itineraries/profiles/annot_{plan}_{dir}_{profile}.json   std minimum of every change of those itineraries
  out/itineraries/turnback/*.json         itineraries of the exported plans (overnight fields of the example)
  out/itineraries/champion_{fwd,rev}_plans.json   every first departure of the champion (station 9 bar chart)
  data/raw/mini-tokyo-3d/train-timetables/jreast-chuorapid.json   first limited express 新宿 -> 東京 (one sentence)
Output: site/data/turnback.json, consumed by site/js/turnback.js.  Every number the station shows is in here.

Conventions: km10 = 0.1 km; times = absolute minutes since 2026-12-31 00:00 (1440 = 2027-01-01 00:00);
stations = indices into core.json st.name.  Chinese labels that carry no number (why a rule exists, readings)
are written here so that the page module stays free of facts.
"""
import json
import os
import re
import sys
from collections import defaultdict

import argparse

import duckdb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = lambda *a: os.path.join(ROOT, *a)  # noqa: E731
OUT = P('site', 'data', 'turnback.json')
STRICT_ALT = 'turnback_strict.json'   # file name of the strict partner (meta.night.alt of the default file)
HEAD = 'a-ends-no'          # this page's default reading, ordinary trains only
LTD = 'a-ends-tb'           # the same reading, one limited-express hop allowed
CONS = 'a-forbid-no'        # 保守
WIDE = 'a-allow-no'         # 最宽
GREY = 'grey-ends-no'       # 尾久 add-on

PROFILES = ['std', 'x075', 'x050']   # transfer-margin profiles: researched table (default), x 0.75, x 0.5
PROFILE_ZH = {'std': '稳妥', 'x075': '紧凑', 'x050': '极限'}
PROFILE_FILE = {'std': 'transfer_times.json', 'x075': 'transfer_times_x075.json', 'x050': 'transfer_times_x050.json'}
# minutes of the six station classes (ordinary, 5-min stations, 小山/浜川崎/鶴見線, 大宮, 東京 総武快速 / 武蔵小杉, 東京 京葉線)
CLASS_EXPECT = {'std': [4, 5, 6, 7, 10, 18], 'x075': [3, 4, 4, 5, 8, 14], 'x050': [2, 2, 3, 4, 5, 9]}
CLASS_PROBE = [(None, None), ('品川', None), ('小山', None), ('大宮', None), ('東京', 'SobuRapid'), ('東京', 'Keiyo')]
# VERIFIED FACTS, one set per overnight reading (src/site_night.py): STRICT = the numbers published before 2026-12-11
# (announced all-night sections only), DEFAULT = 拝島 allowed (read from the default reading's data of 2026-12-11).
# The build stops if the data say anything else.
# recommended direction, n (that direction), dep 12/31, arr 01/01, changes below std,
# n of the other direction (None = not checked), limited express (regex on the train, departure) or None
STRICT_TB = {
    ('ends', 'std'): ('rev', 32, '05:08', '15:21', 0, 66, None), ('ends', 'x075'): ('rev', 39, '05:08', '15:11', 5, 66, None),
    ('ends', 'x050'): ('rev', 42, '06:34', '13:08', 22, 66, None),
    ('ltd', 'std'): ('rev', 6, '05:08', '15:21', 0, None, ('かいじ 51号', '12/31 19:15')),
    ('ltd', 'x075'): ('rev', 8, '05:08', '15:11', 6, None, ('かいじ 51号', '12/31 19:15')),
    ('ltd', 'x050'): ('rev', 9, '05:49', '13:08', 14, None, ('かいじ 51号', '12/31 19:15')),
    ('community', 'std'): ('fwd', 29, '07:14', '17:05', 0, None, ('かいじ 35号', '01/01 15:15')),
    ('community', 'x075'): ('fwd', 29, '07:14', '16:55', 4, None, ('かいじ 35号', '01/01 15:15')),
    ('community', 'x050'): ('fwd', 56, '08:46', '16:35', 14, None, ('かいじ 35号', '01/01 15:15')),
}
TB_KM10 = {'ends': 10481, 'ltd': 10507, 'community': 10496}

TYPE_KEEP = {'Local', 'Rapid', 'SpecialRapid', 'ChuoSpecialRapid', 'OmeSpecialRapid', 'CommuterRapid',
             'CommuterSpecialRapid', 'SemiExpress', 'Express', 'LimitedExpress'}


sys.path.insert(0, os.path.join(ROOT, 'src'))
from build_site_plans import LegSpecial, parse_args, strict_partner  # noqa: E402
import site_night as SN  # noqa: E402

# leg flag 'special' (0 regular, 1 Official.X, 2 Official.R, 3 Dated.X, 4 Dated.R with a changed boarding or alighting
# minute); see build_site_plans.LegSpecial.  Set in main().
SP = None
NX = None        # nx(plan dict, legs=True, tag) of this tree's reading (src/site_night.py), set in main()
PINS = None      # SN.Pins of this tree's reading, set in main()


TYPE_NAME_RE = re.compile(r'\s*\(普通\)$')   # a record 'name' that only repeats the train type


def die(msg):
    print('build_site_turnback: ' + msg, file=sys.stderr)
    sys.exit(1)


def parse_t(s):
    m = re.match(r'(\d\d)/(\d\d) (\d\d):(\d\d)$', s)
    if not m:
        die(f'bad time {s!r}')
    mo, d, h, mi = map(int, m.groups())
    day = {(12, 31): 0, (1, 1): 1, (1, 2): 2}[(mo, d)]
    return day * 1440 + h * 60 + mi


def k10(x):
    return int(round(float(x) * 10))


# ---------------------------------------------------------------------- every feasible first departure (station 9)
# VERIFIED FACTS per (plan, profile, direction): n, recommended first departure (12/31), its arrival
# ('HH:MM' = 01/01, '1/2 HH:MM' = 01/02), and where given the arrival groups [(arrival, count)] in time order.
STRICT_DIR = {
    ('ends', 'std', 'fwd'): (66, '09:43', '20:06'), ('ends', 'std', 'rev'): (32, '05:08', '15:21'),
    ('ends', 'x075', 'fwd'): (66, '09:43', '19:45'), ('ends', 'x075', 'rev'): (39, '05:08', '15:11'),
    ('ends', 'x050', 'fwd'): (66, '09:29', '19:45'), ('ends', 'x050', 'rev'): (42, '06:34', '13:08'),
    ('ltd', 'std', 'fwd'): (66, '15:29', '1/2 00:00'), ('ltd', 'std', 'rev'): (6, '05:08', '15:21'),
    ('ltd', 'x075', 'fwd'): (66, '15:29', '23:43'), ('ltd', 'x075', 'rev'): (8, '05:08', '15:11'),
    ('ltd', 'x050', 'fwd'): (66, '15:29', '23:25'), ('ltd', 'x050', 'rev'): (9, '05:49', '13:08'),
    ('community', 'std', 'fwd'): (29, '07:14', '17:05'), ('community', 'std', 'rev'): (39, '07:14', '18:21'),
    ('community', 'x075', 'fwd'): (29, '07:14', '16:55'), ('community', 'x075', 'rev'): (39, '07:24', '18:21'),
    ('community', 'x050', 'fwd'): (56, '08:46', '16:35'), ('community', 'x050', 'rev'): (39, '07:24', '18:21'),
}
STRICT_GROUPS = {
    ('ends', 'std', 'fwd'): [('20:06', 29), ('21:55', 6), ('1/2 00:00', 31)],
    ('ends', 'std', 'rev'): [('15:21', 2), ('17:21', 4), ('19:40', 26)],
    ('ltd', 'std', 'fwd'): [('1/2 00:00', 66)], ('ltd', 'x075', 'fwd'): [('23:43', 66)], ('ltd', 'x050', 'fwd'): [('23:25', 66)],
}
# scalar facts: itineraries of the board, flips (headline reading, union), sweep rows, minimum-fare pairs feasible
# without / with turn-backs, champion's recommended arrival per profile (std, x075, x050)
STRICT_SCALARS = {'nItin': 763, 'flips': (148, 172), 'rows': 20608, 'pp': (539, 559),
                  'champProf': ('16:35', '16:25', '16:05')}
# DEFAULT: the 05:08 departure 馬橋 -> 北小金 (rev) of 1048.1 / 1050.7 waits at 拝島 04:10-05:01 for the first 八高線
# train under std and x075 and arrives earlier (x050: 13:08 either way); everything else equals STRICT
DEFAULT_TB = dict(STRICT_TB)
DEFAULT_TB.update({
    ('ends', 'std'): ('rev', 32, '05:08', '13:48', 0, 66, None), ('ends', 'x075'): ('rev', 39, '05:08', '13:18', 6, 66, None),
    ('ltd', 'std'): ('rev', 6, '05:08', '13:48', 0, None, ('かいじ 51号', '12/31 19:15')),
    ('ltd', 'x075'): ('rev', 8, '05:08', '13:18', 7, None, ('かいじ 51号', '12/31 19:15')),
})
DEFAULT_DIR = dict(STRICT_DIR)
DEFAULT_DIR.update({
    ('ends', 'std', 'rev'): (32, '05:08', '13:48'), ('ends', 'x075', 'rev'): (39, '05:08', '13:18'),
    ('ltd', 'std', 'rev'): (6, '05:08', '13:48'), ('ltd', 'x075', 'rev'): (8, '05:08', '13:18'),
})
DEFAULT_GROUPS = dict(STRICT_GROUPS)
DEFAULT_GROUPS.update({('ends', 'std', 'rev'): [('13:48', 2), ('17:21', 4), ('19:40', 26)]})
DEFAULT_SCALARS = dict(STRICT_SCALARS)
PIN_SETS = {'strict': {'tb': STRICT_TB, 'dir': STRICT_DIR, 'groups': STRICT_GROUPS, **STRICT_SCALARS},
            'default': {'tb': DEFAULT_TB, 'dir': DEFAULT_DIR, 'groups': DEFAULT_GROUPS, **DEFAULT_SCALARS}}
REC_DIR = {'ends': 'rev', 'ltd': 'rev', 'community': 'fwd'}   # the published recommended direction of each tab
MAX_LTD = {'ends': {'fwd': 0, 'rev': 0}, 'ltd': {'fwd': 1, 'rev': 1}, 'community': {'fwd': 1, 'rev': 2}}


def hd(m):
    """absolute minutes on 12/31 -> 'HH:MM'"""
    if not 0 <= m < 1440:
        die(f'{m} is not a minute of 12/31')
    return f'{m // 60:02d}:{m % 60:02d}'


def ha(m):
    """arrival in absolute minutes -> 'HH:MM' on 01/01, '1/2 HH:MM' on 01/02 (the form of the pins)"""
    if 1440 <= m < 2880:
        return hd(m - 1440)
    if 2880 <= m < 4320:
        return '1/2 ' + hd(m - 2880)
    die(f'{m} is not a minute of 01/01 or 01/02')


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


class Pool:
    """Store each distinct row once; a reference is its index."""
    def __init__(self):
        self.list, self.idx = [], {}

    def __call__(self, row):
        k = json.dumps(row, separators=(',', ':'))
        if k not in self.idx:
            self.idx[k] = len(self.list)
            self.list.append(row)
        return self.idx[k]


def first_ltd_shinjuku_tokyo():
    """Departure (minutes of the day) of the first limited express of the holiday timetable that runs 新宿 -> 東京."""
    T = json.load(open(P('data', 'raw', 'mini-tokyo-3d', 'train-timetables', 'jreast-chuorapid.json'), encoding='utf-8'))
    deps = []
    for t in T:
        if 'Holiday' not in t['id'] or t.get('y') != 'JR-East.LimitedExpress':
            continue
        ss = [e['s'].split('.')[-1] for e in t['tt']]
        if 'Shinjuku' in ss and 'Tokyo' in ss and ss.index('Shinjuku') < ss.index('Tokyo'):
            e = t['tt'][ss.index('Shinjuku')]
            hh, mm = map(int, (e.get('d') or e.get('a')).split(':'))
            deps.append(hh * 60 + mm)
    if not deps:
        die('no limited express 新宿 -> 東京 in the raw timetable')
    return min(deps)


def pack_departures(TP, TPKEY, idx, names, sid, leg_geom, claim, section_to, pub_plans, SPL):
    """Every feasible first departure of the three turn-back plans x 3 transfer tables x 2 directions.

    Output (site/data/turnback.json 'tt'):
      strings  train numbers and destinations;  types  train type codes
      pc       distinct leg geometries: [[line index, km10, kind 0 route / 1 out / 2 back], ...]
      legs     distinct legs: [dep, arr, from, to, train S, type, dest S, km10, special (1 night extra, 2 changed
               timing), limited express 0/1, pc index]
      tr       distinct changes: [required minimum, flags 1 critical 2 delaying 4 all-night station, arrival if the
               next train is missed (-1: cannot finish), std minimum (only in the quicker tables)]
      tabs[key] = {route (station indices, forward), route10, ridden10, recDir, tbs [{iid, name, rule, st, rt10}],
                   prof[prof][dir] = {rec, paretoLatest, why, deps, plans, wait?}}
        deps[i]  = [dep, arr, dur, nTr, night station, nCrit, nDelay, minCrit, minBuf, pareto, nBelow, minDelay]
                   (the first eleven exactly as data/plans.json of station 8)
        plans[i] = {L: [leg index], T: [change index],
                    O: overnight pieces [station or -1, from, to, train S], B: {iid: [leg positions]},
                    late?: [[latest dep same arrival, latest dep still feasible, its arrival]],
                    lx?: [change index, ...] whose late values rely on an extra station (default reading only),
                    nx?}
        why      how the recommended departure is chosen (0: no critical change, earliest arrival, latest departure;
                 1: as 0 but a larger buffer on the delaying changes decides; 2: every departure has a critical change)
        wait     [leg index of the one limited express every departure rides, longest wait before it] when every
                 departure of the direction rides the same limited express and arrives at the same time
    """
    S = Strings()
    PC, LEGS, TRS = Pool(), Pool(), Pool()
    types = []
    first_ltd = first_ltd_shinjuku_tokyo()
    tabs = {}
    n_itin = 0
    for key in ('ends', 'ltd', 'community'):
        tp = TPKEY[key]
        b0 = TP['plans'][tp]['std']
        route_f = [idx(n) for n in b0['stations']]
        req = list(b0['turnbacks_required'])
        tbs = [dict(claim(c), st=None) for c in req]
        for t, c in zip(tbs, req):
            t['st'] = section_to(*c.split('@'))
        tab = {'route': route_f, 'route10': k10(b0['route_km']), 'ridden10': TB_KM10[key], 'recDir': REC_DIR[key],
               'tbs': [{'iid': t['iid'], 'name': t['name'], 'rule': t['rule'], 'st': t['st'], 'rt10': t['rt10']} for t in tbs],
               'prof': {}}
        if tab['route10'] + sum(t['rt10'] for t in tbs) != tab['ridden10']:
            die(f'{key}: route {tab["route10"]} + turn-backs do not add up to {tab["ridden10"]}')
        want_tb = sorted(c.split('@')[0] + '@' + c.split('@')[1] for c in req)
        for prof in PROFILES:
            b = TP['plans'][tp][prof]
            if b['stations'] != b0['stations'] or b['turnbacks_required'] != req:
                die(f'{key} {prof}: route or turn-backs differ from the std block')
            if b['recommended_direction'] != REC_DIR[key]:
                die(f'{key} {prof}: recommended direction {b["recommended_direction"]} != {REC_DIR[key]}')
            tab['prof'][prof] = {}
            for d in ('fwd', 'rev'):
                ad = b['all_departures'][d]
                D = json.load(open(P(ad['plans_file']), encoding='utf-8'))
                A = json.load(open(P(ad['annotation_file']), encoding='utf-8'))
                tag = f'{key} {prof} {d}'
                if A['profile'] != prof or A['direction'] not in (d, {'fwd': 'forward', 'rev': 'reverse'}[d]) \
                        or D['direction'] not in (d, {'fwd': 'forward', 'rev': 'reverse'}[d]):
                    die(f'{tag}: files labelled {A["profile"]} {A["direction"]} / {D["direction"]}')
                route = route_f if d == 'fwd' else route_f[::-1]
                if names[route[0]] != D['from'] or names[route[-1]] != D['to']:
                    die(f'{tag}: route does not run {D["from"]} -> {D["to"]}')
                Pl = D['plans']
                if len(Pl) != ad['n_plans'] or len(A['by_first_departure']) != len(Pl):
                    die(f'{tag}: {len(Pl)} plans, summary {ad["n_plans"]}, annotation {len(A["by_first_departure"])}')
                deps, plans = [], []
                rec = None
                ltd_legs = set()
                for i, p in enumerate(Pl):
                    n_itin += 1
                    ptag = f'{tag} {p["start"]["time"]}'
                    if not p['feasible']:
                        die(f'{ptag}: infeasible plan in the list')
                    if p['start']['abs'] == D['recommended_dep_abs']:
                        rec = i
                    an = A['by_first_departure'].get(p['start']['time'][-5:])
                    if an is None or an['dep_abs'] != p['start']['abs'] or an['arr_abs'] != p['end']['abs'] \
                            or len(an['transfers']) != len(p['transfers']):
                        die(f'{ptag}: annotation does not match')
                    # the turn-backs of the tab, nothing else; the ridden distance of the tab
                    got_tb = sorted(f"{t['iid']}@{t['apex']}" for t in p['turnbacks'])
                    if got_tb != want_tb or k10(p['ridden_km']) != TB_KM10[key] or k10(p['total_km']) != tab['route10']:
                        die(f'{ptag}: turn-backs {got_tb} / ridden {p["ridden_km"]} / route {p["total_km"]}')
                    tbs_p = {t['iid']: t for t in p['turnbacks']}
                    L = []
                    km_sum = 0
                    n_ltd = 0
                    for li, l in enumerate(p['legs']):
                        pieces = leg_geom(l, tbs_p, route, ptag, li)
                        if l['type'] not in types:
                            types.append(l['type'])
                        special = SP(l)
                        SP.note(special, l['train'])
                        dest = re.sub(r'\s+\d{4}$', '', SP.dest(l))   # loop name for a continued 山手線 record
                        ltd = int(bool(l['ltdexp']))
                        if ltd != (l['type'] == 'LimitedExpress'):
                            die(f'{ptag} leg {li}: ltdexp {l["ltdexp"]} but type {l["type"]}')
                        n_ltd += ltd
                        km_sum += k10(l['km'])
                        # ' (普通)' repeats the train type the page shows next to the number;
                        # real names such as '(かいじ 2号)' stay
                        row = [l['dep_abs'], l['arr_abs'], idx(l['from']), idx(l['to']), S(TYPE_NAME_RE.sub('', l['train'])),
                               types.index(l['type']),
                               S(dest), k10(l['km']), special, ltd, PC(pieces)]
                        L.append(LEGS(row))
                        if ltd:
                            ltd_legs.add(L[-1])
                    if n_ltd != p['ltdexp_legs'] or n_ltd > MAX_LTD[key][d]:
                        die(f'{ptag}: {n_ltd} limited-express legs (data {p["ltdexp_legs"]}, max {MAX_LTD[key][d]})')
                    rid = sum(LEGS.list[j][7] for j in L)
                    if rid != TB_KM10[key]:
                        die(f'{ptag}: legs add up to {rid}, not {TB_KM10[key]}')
                    # changes, with the std minimum from the annotation file
                    T = []
                    n_below = 0
                    for j, (t, at) in enumerate(zip(p['transfers'], an['transfers'])):
                        if at['station'] != t['sid'] or at['arrive'] != t['arrive'] or at['depart'] != t['depart'] \
                                or at['wait'] != t['wait_min'] or at['min_profile'] != t['min_required']:
                            die(f'{ptag}: annotated change {at} does not match {t["sid"]} {t["arrive"]}')
                        if t['wait_min'] != p['legs'][j + 1]['dep_abs'] - p['legs'][j]['arr_abs'] or t['sid'] != p['legs'][j]['to']:
                            die(f'{ptag}: change {j} does not sit between its legs')
                        if at['below_std'] != (at['wait'] < at['std_min']):
                            die(f'{ptag}: below_std flag inconsistent at {at["station"]}')
                        if prof == 'std' and (at['std_min'] != t['min_required'] or at['below_std']):
                            die(f'{ptag}: std minimum differs from the plan minimum at {t["sid"]}')
                        n_below += at['below_std']
                        f = (1 if t['critical'] else 0) | (2 if t['delaying'] else 0) | (4 if t['allnight_station'] else 0)
                        mi = t['if_missed_arrival_abs']
                        tr = [t['min_required'], f, mi if mi is not None else -1]
                        if prof != 'std':
                            tr.append(at['std_min'])
                        T.append(TRS(tr))
                    if n_below != an['n_below_std']:
                        die(f'{ptag}: {n_below} changes below std, annotation {an["n_below_std"]}')
                    on = p.get('overnight') or {}
                    O = []
                    for pc in sorted(on.get('pieces', []), key=lambda x: parse_t(x['from'])):
                        if pc['where'] == 'on train':
                            O.append([-1, parse_t(pc['from']), parse_t(pc['to']), S(re.sub(r'\s*\(.*\)$', '', pc['train']))])
                        else:
                            O.append([sid[pc['where']], parse_t(pc['from']), parse_t(pc['to']), -1])
                    B = {}
                    for t in p['turnbacks']:
                        lg = t['legs']
                        if not lg or any(p['legs'][x]['tb'] is None or t['iid'] not in p['legs'][x]['tb'].split('+') for x in lg):
                            die(f'{ptag}: turn-back {t["iid"]} legs {lg} are not marked')
                        B[t['iid']] = lg
                    marked = {x for x, l in enumerate(p['legs']) if l['tb']}
                    if marked != {x for v in B.values() for x in v}:
                        die(f'{ptag}: turn-back legs {sorted(marked)} vs {B}')
                    ss = p['slack_summary']
                    where = on.get('where')
                    deps.append([p['start']['abs'], p['end']['abs'], p['duration_min'], p['n_transfers'],
                                 sid.get(where, -1) if where else -1, ss['n_critical'], ss['n_delaying'],
                                 ss['min_critical_buffer'] if ss['min_critical_buffer'] is not None else -1,
                                 p['min_buffer_min'], 1 if p['pareto'] else 0, n_below,
                                 ss['min_delaying_buffer'] if ss['min_delaying_buffer'] is not None else -1])
                    if p['n_transfers'] != len(T) or p['duration_min'] != p['end']['abs'] - p['start']['abs']:
                        die(f'{ptag}: transfer count / duration')
                    pl = {'L': L, 'T': T, 'O': O, 'B': B}
                    if p['transfers'] and 'latest_dep_feasible_abs' in p['transfers'][0]:
                        pl['late'] = [[t.get('latest_dep_same_arrival_abs'), t.get('latest_dep_feasible_abs'),
                                       parse_t(t.get('latest_dep_feasible_arrival'))] for t in p['transfers']]
                    x = NX(p, tag=ptag)
                    if x:
                        pl['nx'] = x
                    elif 'late' in pl:
                        lx = SPL.lx(ad['plans_file'], p, tag=ptag)
                        if lx:
                            pl['lx'] = lx
                    plans.append(pl)
                if rec is None:
                    die(f'{tag}: recommended departure not among the plans')
                # VERIFIED FACTS
                PINS.check('dir', (key, prof, d), (len(deps), hd(deps[rec][0]), ha(deps[rec][1])))
                if ad['recommended_dep']['dep_abs'] != deps[rec][0] or ad['recommended_dep']['arr_abs'] != deps[rec][1] \
                        or ad['recommended_dep']['n_below_std'] != deps[rec][10]:
                    die(f'{tag}: the recommended departure differs from the summary {ad["recommended_dep"]}')
                if [x[0] for x in deps] != sorted(x[0] for x in deps) or len({x[0] for x in deps}) != len(deps):
                    die(f'{tag}: departures not in time order')
                groups = []
                for x in deps:
                    if groups and groups[-1][0] == x[1]:
                        groups[-1][1] += 1
                    else:
                        groups.append([x[1], 1])
                if len({g[0] for g in groups}) != len(groups):
                    die(f'{tag}: an arrival time comes back after another one (board groups would split)')
                if PINS.want('groups', (key, prof, d)) is not None:
                    PINS.check('groups', (key, prof, d), [(ha(a), c) for a, c in groups])
                # the recommendation: the scheduler's criterion, and which of the page's three sentences describes it
                inf = float('inf')
                keyf = lambda i: (deps[i][7] if deps[i][5] else inf, -deps[i][1],  # noqa: E731
                                  deps[i][11] if deps[i][6] else inf, deps[i][0])
                if max(range(len(deps)), key=keyf) != rec:
                    die(f'{tag}: the recommended departure is not the criterion\'s best')
                zero = [i for i in range(len(deps)) if not deps[i][5]]
                if zero:
                    a0 = min(deps[i][1] for i in zero)
                    grp = [i for i in zero if deps[i][1] == a0]
                    if rec not in grp:
                        die(f'{tag}: recommended departure is not in the earliest group without critical changes')
                    why = 0 if rec == max(grp) else 1
                    if why == 1 and not all(keyf(i)[2] < keyf(rec)[2] for i in grp if i > rec):
                        die(f'{tag}: a later departure of the group has as large a buffer on its delaying changes')
                else:
                    why = 2
                    s0 = max(deps[i][7] for i in range(len(deps)))
                    top = [i for i in range(len(deps)) if deps[i][7] == s0]
                    a0 = min(deps[i][1] for i in top)
                    if rec != max(i for i in top if deps[i][1] == a0):
                        die(f'{tag}: every departure has a critical change, and the rule max buffer / earliest / latest fails')
                par = [i for i, x in enumerate(deps) if x[9]]
                if not par or par[-1] != len(deps) - 1:
                    die(f'{tag}: the last departure is not the latest Pareto plan')
                if not all('late' in plans[i] for i in set(par) | {rec}):
                    die(f'{tag}: slack fields missing on the recommended or a Pareto plan')
                o = {'rec': rec, 'paretoLatest': par[-1], 'why': why, 'deps': deps, 'plans': plans}
                # one limited express shared by every departure, and one arrival time: how long one waits for it
                ltd_one = [{j for j in pl['L'] if LEGS.list[j][9]} for pl in plans]
                if len(ltd_legs) == 1 and all(x == ltd_legs for x in ltd_one) and len(groups) == 1:
                    j = next(iter(ltd_legs))
                    lg = LEGS.list[j]
                    waits = []
                    for pl in plans:
                        q = pl['L'].index(j)
                        waits.append(lg[0] - LEGS.list[pl['L'][q - 1]][1])
                    if (names[lg[2]], names[lg[3]]) != ('新宿', '東京') or lg[0] % 1440 != first_ltd or lg[0] < 1440:
                        die(f'{tag}: the shared limited express is not the first one 新宿 -> 東京 of New Year\'s Day')
                    if d == REC_DIR[key]:
                        die(f'{tag}: the direction that waits for the first limited express is the recommended one')
                    o['wait'] = [j, max(waits)]
                tab['prof'][prof][d] = o
                # the published recommended plan is the same itinerary
                if d == REC_DIR[key]:
                    po = pub_plans[(prof, key)]
                    pr = plans[rec]
                    mine = [[LEGS.list[j][0], LEGS.list[j][1], LEGS.list[j][2], LEGS.list[j][3], S.list[LEGS.list[j][4]],
                             types[LEGS.list[j][5]], PC.list[LEGS.list[j][10]], LEGS.list[j][9],
                             LEGS.list[j][8] if LEGS.list[j][8] in (1, 3, 4) else 0,
                             LEGS.list[j][7]] for j in pr['L']]
                    if mine != po['legs']:
                        die(f'{tag}: the recommended itinerary differs from the published plan')
                    if [[t[0], t[1] & 3, t[2]] + t[3:] for t in (TRS.list[q] for q in pr['T'])] != [[x[1], x[2] & 3, x[3]] + x[4:] for x in po['trs']]:
                        die(f'{tag}: the changes of the recommended itinerary differ from the published plan')
                    if {t['name']: t['legs'] for t in po['tbs']} != {next(x['name'] for x in tab['tbs'] if x['iid'] == k): v
                                                                       for k, v in pr['B'].items()}:
                        die(f'{tag}: turn-back legs differ from the published plan')
                    if po['night'] != deps[rec][4] or po['minBuf'] != deps[rec][8] or po['nTr'] != deps[rec][3]:
                        die(f'{tag}: overnight station / min buffer / changes differ from the published plan')
            # the recommended direction arrives first (the board note says so)
            pr_ = tab['prof'][prof]
            a_rec = min(x[1] for x in pr_[REC_DIR[key]]['deps'])
            a_oth = min(x[1] for x in pr_['rev' if REC_DIR[key] == 'fwd' else 'fwd']['deps'])
            if not a_rec < a_oth:
                die(f'{key} {prof}: the recommended direction does not arrive first ({a_rec} vs {a_oth})')
        tabs[key] = tab
    PINS.check('nItin', None, n_itin)
    print(f'[tt] {n_itin} itineraries, {len(LEGS.list)} distinct legs, {len(PC.list)} leg geometries, '
          f'{len(TRS.list)} distinct changes, {len(S.list)} strings', file=sys.stderr)
    return {'strings': S.list, 'types': types, 'pc': PC.list, 'legs': LEGS.list, 'tr': TRS.list, 'tabs': tabs}


def main():
    global SP, NX, PINS
    args = parse_args(out=OUT, doc=__doc__)
    # ------------------------------------------------------------------ overnight reading of this tree
    extra = SN.tree_policy()
    reading = SN.variant_of(extra)
    pol, night_sha, _end = SN.chain_state(ROOT)
    SN.check_recorded('data/work/chain/status.json', pol, extra)
    PINS = SN.Pins(reading, PIN_SETS, 'build_site_turnback')
    root_strict = None
    if reading == 'default' and not args.no_alt:
        root_strict = strict_partner(args.strict_root, night_sha)
    print(f'[night] reading {reading} (extra {extra}); strict partner {root_strict}', file=sys.stderr)
    ENG = SN.NightEngine() if extra else None
    SP = LegSpecial()
    T = json.load(open(P('out', 'turnback.json'), encoding='utf-8'))
    SN.check_recorded('out/turnback.json', T['meta'].get('night_wait_extra'), extra)
    R = json.load(open(P('data', 'turnback_rules.json'), encoding='utf-8'))
    C = json.load(open(args.core, encoding='utf-8'))
    names = C['st']['name']
    sid = {n: i for i, n in enumerate(names)}
    if set(SN.policy_listed()) & {names[i] for i in C['night']['st']}:
        die(f'extra stations {extra} lie on the announced all-night sections of core.json')

    def NX(it, legs=True, tag=''):
        return SN.nx_of(it, sid, extra, SN.leg_times(it['legs']) if legs else None, tag)
    seg = {}
    for a, b, km, li, _ch in C['seg']:
        seg[(a, b)] = (km, li)
        seg[(b, a)] = (km, li)

    def idx(n):
        if n not in sid:
            die(f'station {n!r} not in core.json')
        return sid[n]

    def path_km10(st):
        t = 0
        for a, b in zip(st, st[1:]):
            if (a, b) not in seg:
                die(f'no segment {names[a]}-{names[b]}')
            t += seg[(a, b)][0]
        return t

    # ------------------------------------------------------------------ rule instances
    inst = {}
    for r in R['rules']:
        for i in r['instances']:
            inst[i['iid']] = dict(i, rule=r['id'], kind=r['kind'], grade=r['grade'], article=r['article'])
    n_instances = len(inst)
    tb_rules = {r['rule_id']: r for r in T['rules']}
    if sum(len(r['instances']) for r in T['rules']) != n_instances:
        die('rule table and out/turnback.json disagree on the number of instances')

    def section_to(iid, apex):
        """junction ... apex along the instance section (core indices)."""
        sec = inst[iid]['section']
        if apex not in sec:
            die(f'{apex} not in section of {iid}')
        return [idx(s) for s in sec[:sec.index(apex) + 1]]

    def tb_label(iid, apex):
        return f"{inst[iid]['junction']}⇄{apex}"

    def claim(c):
        """'160-2-1@東京' -> dict(name, rt10, rule)"""
        iid, apex = c.split('@')
        st = section_to(iid, apex)
        return {'name': tb_label(iid, apex), 'rt10': 2 * path_km10(st), 'rule': inst[iid]['rule'], 'iid': iid}

    # ------------------------------------------------------------------ map items (physical stretches)
    def sec_of(iid):
        return [idx(s) for s in inst[iid]['section']]

    def rt_of(iid):
        return 2 * path_km10(sec_of(iid))

    def check_rt(iid):
        i = next(x for r in T['rules'] for x in r['instances'] if x['iid'] == iid)
        if k10(i['round_trip_km']) != rt_of(iid):
            die(f'round trip of {iid}: core {rt_of(iid)} vs json {i["round_trip_km"]}')
        return rt_of(iid)

    for iid in inst:
        check_rt(iid)

    used_ridden = set()
    for c in (HEAD, LTD, CONS):
        for x in T['ridden'][c]['optimal']:
            used_ridden.update(q.split('@')[0] for q in x['require'])

    def rule_ref(rid, sub=None):
        r = tb_rules[rid]
        return {'id': rid, 'art': r['article'], 'grade': r['grade'], 'kind': r['kind']}

    items = [
        {'key': 'nippori', 'name': '日暮里⇄東京', 'st': sec_of('160-2-1'),
         'parts': [['日暮里⇄東京', rt_of('160-2-1')], ['日暮里⇄上野', rt_of('160-2-2a')], ['鶯谷⇄上野', rt_of('160-2-2d')]],
         'rules': [rule_ref('160-2-1'), rule_ref('160-2-2'), rule_ref('oku-grey')],
         'why': '常磐線（三河島 方向）和山手線、京浜東北線（西日暮里・田端 方向）在 日暮里 交汇。'
                '路线在这里从一边转到另一边的人，可以坐过 日暮里，到 上野、東京 之间任何一站换车再回来。'
                '这一号没有列车条件，两班车都停 日暮里 也可以用。爱好者的 Wiki 这样解释它的来历：'
                '宇都宮線、高崎線的列车经过 日暮里 不停（没有站台），要换这些车只能到 上野 或 東京。'
                '第 2 号是给从 尾久 出发或到 尾久 的人的同类安排，只到 上野。',
         'note': '本页的默认读法用到这一段：最长实际乘车的两个方案都从 日暮里 坐到 東京 再回来。'},
        {'key': 'kanda', 'name': '神田⇄東京', 'st': sec_of('160-4-kanda'), 'parts': [['神田⇄東京', rt_of('160-4-kanda')]],
         'rules': [rule_ref('160-4-kanda')],
         'why': '神田 是中央線和山手線、京浜東北線的分岔站。要在这里转中央線，而要坐的车（例如特急）不停 神田 时，'
                '可以先坐到 東京，再坐那班车经过 神田 回到中央線。条件是进、出这一段的两班车里至少一班不停 神田。',
         'note': '这一段完全落在 日暮里⇄東京 里面。山手線、京浜東北線、中央線快速都停 神田；不停 神田 的普通列车只有 上野⇄東京 的'
                 '上野東京ライン，接不上本页的这些路线，所以在这些路线上实际要靠特急。'},
        {'key': 'yoyogi', 'name': '代々木⇄新宿', 'st': sec_of('160-4-yoyogi'), 'parts': [['代々木⇄新宿', rt_of('160-4-yoyogi')]],
         'rules': [rule_ref('160-4-yoyogi')],
         'why': '中央線快速、埼京線、湘南新宿ライン 都不停 代々木。在 代々木 要换线时，可以坐到 新宿 再坐回来。',
         'note': '最常用的一段：很多方案把它当作顺手的换乘点，有时还能让到达时间提前。'},
        {'key': 'shinagawa', 'name': '品川⇄大崎', 'st': sec_of('160-2-3'), 'parts': [['品川⇄大崎', rt_of('160-2-3')]],
         'rules': [rule_ref('160-2-3')],
         'why': '湘南新宿ライン 从 西大井 直接开往 大崎，规则上算作经过 品川 不停。路线在 品川 从 西大井 方向转到 '
                '高輪ゲートウェイ 方向（或反过来）的人，可以坐到 大崎 再折回 品川。',
         'note': '在本页的计算里没有用上。'},
        {'key': 'tsurumi', 'name': '鶴見⇄横浜', 'st': sec_of('160-2-7a-n'),
         'parts': [['鶴見⇄横浜', rt_of('160-2-7a-n')], ['新子安⇄横浜', rt_of('160-2-7e-n')], ['東神奈川⇄横浜', rt_of('160-2-7c-n')]],
         'rules': [rule_ref('160-2-7'), rule_ref('160-2-6'), rule_ref('160-4-higashikanagawa')],
         'why': '横須賀線、湘南新宿ライン 经过 鶴見 和 東神奈川 都没有站台。要在这两站转品鶴線（去 新川崎、武蔵小杉）的人，'
                '只能坐到 横浜 换车再回来。第 7 号列的就是这种情形；東神奈川⇄横浜 还另外列在第160条の4里。',
         'note': '放宽票价后排不进时刻表的几档路线，就是靠这一段救回来的。'},
        {'key': 'kosugi', 'name': '鶴見⇄武蔵小杉', 'st': sec_of('160-2-4'),
         'parts': [['鶴見⇄武蔵小杉', rt_of('160-2-4')], ['新川崎⇄武蔵小杉', rt_of('160-2-5')]],
         'rules': [rule_ref('160-2-4'), rule_ref('160-2-5'), rule_ref('160-2-6')],
         'why': '羽沢横浜国大 的相鉄直通列车经 鶴見 一带的货物线运行，不停 鶴見、新川崎。从 羽沢横浜国大 出发或到达的人，'
                '可以坐到 武蔵小杉 换车。第 6 号的「两段连续折返」也在这里。',
         'note': '只对从 羽沢横浜国大 出发或到达的路线适用；本页的计算里没有用上，第 6 号的两段连续折返本页的时刻表搜索不支持。'},
        {'key': 'anzen', 'name': '武蔵白石⇄安善', 'st': sec_of('160-2-8a'), 'parts': [['武蔵白石⇄安善', rt_of('160-2-8a')]],
         'rules': [rule_ref('160-2-8')],
         'why': '鶴見線 大川支線的列车不停 武蔵白石（那里没有大川方向的站台）。去 大川 或从 大川 来的人，要坐到 安善 换车。',
         'note': '只对从 大川 出发或到达的路线适用。'},
        {'key': 'kuragano', 'name': '倉賀野⇄高崎', 'st': sec_of('160-4-kuragano'), 'parts': [['倉賀野⇄高崎', rt_of('160-4-kuragano')]],
         'rules': [rule_ref('160-4-kuragano')],
         'why': '八高線和高崎線在 倉賀野 汇合。条件是有一班车不停 倉賀野。',
         'note': '时刻表里不停 倉賀野 的只有特急。'},
        {'key': 'shimmaebashi', 'name': '新前橋⇄高崎', 'st': sec_of('160-4-shimmaebashi'),
         'parts': [['新前橋⇄高崎', rt_of('160-4-shimmaebashi')]], 'rules': [rule_ref('160-4-shimmaebashi')],
         'why': '上越線和両毛線在 新前橋 分岔。条件是有一班车不停 新前橋。',
         'note': '时刻表里没有不停 新前橋 的列车，所以用不上。'},
        {'key': 'shiojiri', 'name': '塩尻⇄松本', 'st': sec_of('160-4-shiojiri'), 'parts': [['塩尻⇄松本', rt_of('160-4-shiojiri')]],
         'rules': [rule_ref('160-4-shiojiri')],
         'why': '中央本線的 みどり湖 方向和 小野（辰野）方向在 塩尻 分岔。条件是有一班车不停 塩尻；折返段沿篠ノ井線到 松本。',
         'note': '塩尻 一带不在开放时刻表数据里，没法放进时刻表验证。'},
    ]
    covered_rules = {r['id'] for it in items for r in it['rules']}
    missing = set(tb_rules) - covered_rules
    if missing:
        die(f'rules without a map item: {missing}')
    for it in items:
        it['rt10'] = 2 * path_km10(it['st'])

    # ------------------------------------------------------------------ article lists (A) and (B)
    why_short = {
        '160-2-1': '三河島 方向（常磐線）⇄ 西日暮里・田端 方向，在 日暮里 转线',
        '160-2-2': '尾久 出发或到达，在 日暮里・鶯谷 转线',
        '160-2-3': '西大井 方向 ⇄ 品川・高輪ゲートウェイ 方向，在 品川 转线',
        '160-2-4': '羽沢横浜国大 出发或到达 ⇄ 横浜 方向',
        '160-2-5': '羽沢横浜国大 和 新川崎 之间',
        '160-2-6': '羽沢横浜国大 出发或到达 ⇄ 鶴見 一带（可以连着坐两段）',
        '160-2-7': '品鶴線一侧（新川崎、西大井、武蔵小杉 及南武線方向）⇄ 鶴見 一带',
        '160-2-8': '大川 出发或到达',
    }
    sec_short = {
        '160-2-1': ['160-2-1'], '160-2-2': ['160-2-2a', '160-2-2d'], '160-2-3': ['160-2-3'], '160-2-4': ['160-2-4'],
        '160-2-5': ['160-2-5'], '160-2-6': ['160-2-6a', '160-2-6e', '160-2-6c', '160-2-4'], '160-2-7': ['160-2-7a-n', '160-2-7e-n', '160-2-7c-n'],
        '160-2-8': ['160-2-8a'],
    }
    art_a = []
    for rid in ['160-2-%d' % k for k in range(1, 9)]:
        r = tb_rules[rid]
        secs = []
        seen = set()
        for iid in sec_short[rid]:
            nm = f"{inst[iid]['section'][0]}⇄{inst[iid]['section'][-1]}"
            if nm in seen:
                continue
            seen.add(nm)
            secs.append([nm, rt_of(iid)])
        art_a.append({'id': rid, 'no': int(rid.split('-')[-1]), 'ja': r['text'], 'who': why_short[rid], 'secs': secs,
                      'used': rid in {inst[i]['rule'] for i in used_ridden} or bool(r['ever_used'])})
    art_b = []
    for rid in ['160-4-kanda', '160-4-yoyogi', '160-4-higashikanagawa', '160-4-kuragano', '160-4-shimmaebashi', '160-4-shiojiri']:
        it = next(x for x in items if any(rr['id'] == rid for rr in x['rules']))
        sec = tb_rules[rid]['instances'][0]['section']
        nm = f'{sec[0]}⇄{sec[-1]}'
        art_b.append({'id': rid, 'name': nm, 'rt10': rt_of(rid), 'note': it['note'] if it['key'] != 'tsurumi' else
                      '横須賀線、湘南新宿ライン 不停 東神奈川（没有站台）。', 'used': bool(tb_rules[rid]['ever_used'])})
    # the short quote: the condition and the effect of 第160条の2, verbatim
    pre = R['preamble']['160-2']
    q_start = pre.index('当該各号に定める区間のうち')
    quote = pre[q_start:]
    pre4 = R['preamble']['160-4-2']
    # 第157条第2項 is named in both preambles
    if '第157条第2項' not in pre or '第157条第2項' not in pre4:
        die('preamble no longer names 第157条第2項')

    # ------------------------------------------------------------------ counts
    G = T['counts']['groups']
    groups = {}
    for g in ['pp', 'mf', 'ld', 'lx']:
        x = G[g]
        groups[g] = {'routes': x['routes'], 'covered': x['covered'], 'off': x['off'], 'forbid': x[CONS], 'ends': x[HEAD],
                     'allow': x[WIDE], 'grey': x[GREY], 'ltd': x[LTD]}
    flips = T['counts']['flips']
    flip_n = {c: sum(1 for f in flips if c in f['feasible_under']) for c in (CONS, HEAD, WIDE, GREY)}
    flip_union = len(flips)
    PINS.check('flips', None, (flip_n[HEAD], flip_union))
    # what rescues them (route-directions where the excursion is indispensable), by stretch
    ess = T['counts']['essential_by_cfg'][HEAD]
    by_stretch = defaultdict(int)
    for key, n in ess.items():
        names_here = set()
        for c in key.split(', '):
            iid, apex = c.split('@')
            names_here.add(tb_label(iid, apex))
        for nm in names_here:
            by_stretch[nm] += n
    rescue = sorted(([k, v] for k, v in by_stretch.items()), key=lambda x: -x[1])
    rescue_dirs = sum(ess.values())

    mfp = T['counts']['minfare_pairs']
    still = []
    flip_by_id = {f['route_id']: f for f in flips}
    for x in T['counts']['minfare_still_infeasible'][HEAD]:
        f = flip_by_id.get(x['route_id'])
        if f and WIDE in f['feasible_under']:
            why = 'wide'
        elif f and GREY in f['feasible_under']:
            why = 'grey'
        else:
            why = 'none'
        a, b = x['pair'].split('–')
        still.append([idx(a), idx(b), k10(x['km']), why])
    minfare = {'pairs': mfp['off']['pairs'], 'covered': mfp['off']['covered'], 'off': mfp['off']['feasible'],
               'ends': mfp[HEAD]['feasible'], 'forbid': mfp[CONS]['feasible'], 'allow': mfp[WIDE]['feasible'],
               'grey': mfp[GREY]['feasible'], 'still': still}
    mf = T['counts']['mf']
    grey_mf = [f for f in flips if f['group'] == 'mf' and set(f['feasible_under']) <= {GREY, 'grey-allow-tb'}]
    grey_any = [f for f in flips if set(f['feasible_under']) <= {GREY, 'grey-allow-tb'}]
    top60 = {'n': mf['n_mf'], 'off': mf['feasible']['off'], 'ends': mf['feasible'][HEAD], 'grey': mf['feasible'][GREY],
             'okuNeeded': mf['n_oku_needed'], 'okuMaxKm10': max(k10(f['km']) for f in grey_any)}

    # champion route itself and the 代々木 bonus for already-feasible routes
    cc = T['champion_comparison']
    hs = T['counts']['headline_stats_change']
    con = duckdb.connect()
    q = f"""select t.route_id, t.direction, o.earliest_arr - t.earliest_arr as gain
            from '{P('data', 'parquet', 'feasibility_tb.parquet')}' t
            join '{P('data', 'parquet', 'feasibility.parquet')}' o using (route_id, direction)
            where t.cfg = '{HEAD}' and not t.copied and not t.skipped_monotone and t.off_feasible and t.covered
              and t.earliest_arr < o.earliest_arr order by gain desc"""
    rows = con.sql(q).fetchall()
    if len(rows) != hs['earlier_arrival']:
        die(f'earlier-arrival rows {len(rows)} != {hs["earlier_arrival"]}')
    earlier = {'n': hs['earlier_arrival'], 'maxGain': rows[0][2], 'champFwd': [cc['fwd']['n_feasible_off'], cc['fwd']['n_feasible_tb']],
               'champRev': [cc['rev']['n_feasible_off'], cc['rev']['n_feasible_tb']], 'champEarlier': cc['fwd']['n_earlier'] + cc['rev']['n_earlier']}

    # ------------------------------------------------------------------ ladder
    lad_rows = []
    uncovered = []
    for lv in T['ladder']['levels']:
        o, h, w = lv['per_cfg']['off'], lv['per_cfg'][HEAD], lv['per_cfg'][WIDE]
        a, b = lv['champion_pair'].split('–')
        if not lv['champion_covered']:
            uncovered.append({'fare': lv['ticket'], 'off10': k10(o['best_km']), 'ends10': k10(h['best_km'])})
            continue

        def ess_names(cfgrow):
            out = []
            rb = cfgrow.get('rescued_by') or {}
            for d in ('fwd', 'rev'):
                for part in (rb.get(d) or '').split(', '):
                    m = re.match(r'(\S+)@(\S+) \(O\d\) \[essential\]', part)
                    if m:
                        nm = tb_label(m.group(1), m.group(2))
                        if nm not in out:
                            out.append(nm)
            return out
        if o['champion_status'] == 'feasible':
            st = 'ok'
        elif h['champion_status'] == 'feasible':
            st = 'tb'
        else:
            st = 'no'
        rowx = {'fare': lv['ticket'], 'km10': k10(lv['champion_km']), 'a': idx(a), 'b': idx(b), 'st': st,
                'off10': k10(o['best_km']), 'ends10': k10(h['best_km']), 'rescue': ess_names(h)}
        if st == 'no' and w['champion_status'] == 'feasible':
            rowx['wide'] = ess_names(w)
        lad_rows.append(rowx)
    unc_changed = [u for u in uncovered if u['ends10'] != u['off10']]
    ladder = {'rows': lad_rows, 'unc': {'n': len(uncovered), 'from': uncovered[0]['fare'] if uncovered else None,
                                         'changed': unc_changed}}

    # ------------------------------------------------------------------ ridden distance scenarios
    champ = C['champion']

    def dir_summary(dd):
        return {'n': dd['n_feasible_departures'], 'e0': parse_t(dd['earliest_dep']), 'e1': parse_t(dd['latest_dep']),
                'arr': parse_t(dd['earliest_arr'])}

    def deps_summary(dep_list):
        arrs = sorted({parse_t(x['arr']) for x in dep_list})
        return {'n': len(dep_list), 'e0': parse_t(dep_list[0]['dep']), 'e1': parse_t(dep_list[-1]['dep']), 'arrs': arrs}

    def proven(rc):
        p = rc['proof']
        return bool(p['enumerator_complete'] and p['all_above_optimum_refuted'] and rc['state'] == 'done')

    scen = []
    scen.append({'key': 'off', 'route10': champ['t'], 'routeId': champ['id'], 'parts': [], 'ridden10': champ['t'],
                 'dirs': {'fwd': {'n': cc['fwd']['n_feasible_off']}, 'rev': {'n': cc['rev']['n_feasible_off']}},
                 'status': 'main'})
    for key, cfg in (('cons', CONS), ('ends', HEAD)):
        rc = T['ridden'][cfg]
        opt = rc['optimal'][0]
        parts = [claim(c) for c in opt['require']]
        if opt['route10'] + sum(p['rt10'] for p in parts) != opt['ridden10']:
            die(f'{cfg}: parts do not add up')
        s = {'key': key, 'route10': opt['route10'], 'parts': parts, 'ridden10': opt['ridden10'],
             'dirs': {d: dir_summary(opt['dirs'][d]) for d in ('fwd', 'rev')}, 'status': 'proven' if proven(rc) else 'found'}
        if 'best' in rc:
            s['dirs'] = {d: deps_summary(rc['best']['departures'][d]['departures']) for d in ('fwd', 'rev')}
            s['rec'] = rc['best']['recommended_direction']
        scen.append(s)
    # best on the champion route itself, ordinary trains only
    champ_best = None
    for pod in T['ridden'][HEAD]['podium']:
        for f in pod['feasible']:
            if f['route10'] == champ['t'] and (champ_best is None or k10(pod['ridden_km']) > champ_best['ridden10']):
                champ_best = {'ridden10': k10(pod['ridden_km']), 'parts': [claim(c) for c in f['require']]}
    scen[-1]['onChamp'] = champ_best
    cm = T['community']
    cparts = [claim(c) for c in cm['require']]
    cl = cm['dirs']['fwd']['ltdexp_legs'][0]
    # the published legs (verification file, section 5) against our reconstruction
    vmd = open(P('tests', 'verify', 'turnback_sweep_verify.md'), encoding='utf-8').read()
    sec5 = vmd[vmd.index('## 5. Reality check'):vmd.index('## 6.')]
    pub = []
    for line in sec5.splitlines():
        m = re.match(r'\| (\S+) (\d\d:\d\d) (?:[^|→]*?)→ (\S+) (\d\d:\d\d) \|', line)
        if m and not line.startswith('| published'):
            pub.append([m.group(1), m.group(2), m.group(3), m.group(4)])
    if len(pub) != 6:
        die(f'expected 6 published legs, parsed {len(pub)}')
    clegs = cm['plan']['legs']
    if [pub[1][0], pub[1][1], pub[1][2], pub[1][3]] != [cl['from'], cl['dep'].split(' ')[1], cl['to'], cl['arr'].split(' ')[1]]:
        die(f'the limited-express leg of the published plan {pub[1]} differs from ours')
    hm = lambda s: s.split(' ')[1]  # noqa: E731
    same = sum(1 for f, d, t, a in pub if any(l['from'] == f and l['to'] == t and hm(l['dep']) == d and hm(l['arr']) == a
                                               for l in clegs))
    pub_arr = pub[-1][3]
    m = re.search(r'the riders changed in (\d) and (\d) minutes', sec5)
    m2 = re.search(r'The model asks for (\d) minutes\s+at 東京 and at 松戸', sec5)
    if not m or not m2:
        die('could not read the transfer-time explanation of section 5')
    # the 1049.6 km RIDE (78P, 馬橋→北小金) and the six legs of section 5 are two sources.  The
    # legs are atwiki's timetable PLAN for 北小金→馬橋 (its 2025-26 version), not the ride.  Both are read from
    # research/turnback_practice.md: section 1.2 (the ride's limited-express leg) and section 2 (the plan).
    prac = open(P('research', 'turnback_practice.md'), encoding='utf-8').read()
    mr = re.search(r'78P（(\d{4})-12-31，(\S+?)→(\S+?)）', prac)
    ml = re.search(r'第4走者 (\S+?)(\d{1,2}:\d\d)→(\S+?)(\d{1,2}:\d\d) \S+ .*?\(特急(\S+?)\)', prac)
    mp = re.search(r'\*\*加特例的版本\*\*由 atwiki .*?(\d{4})-(\d\d) 版原文', prac)
    if not mr or not ml or not mp:
        die('could not read the 78P ride or the atwiki plan version in research/turnback_practice.md')
    ride_year = [int(mr.group(1)), int(mr.group(1)) + 1]
    m3 = re.search(r'ride of\s+(\d{4})-12-31 / (\d{4})-01-01', vmd)
    if m3 and [int(m3.group(1)), int(m3.group(2))] != ride_year:
        die('ride year differs between the verification file and research/turnback_practice.md')
    ride = {'from': mr.group(2), 'to': mr.group(3), 'ltdFrom': ml.group(1), 'ltdDep': ml.group(2).zfill(5),
            'ltdTo': ml.group(3), 'ltdArr': ml.group(4).zfill(5), 'train': ml.group(5)}
    plan_ver = [int(mp.group(1)), int(mp.group(1)) + 1]
    if [ride['from'], ride['to']] != [pub[-1][2], cm['plan']['legs'][0]['from']]:
        die(f'the 78P ride {ride["from"]}→{ride["to"]} is expected to run opposite to the published plan')
    if (int(mp.group(1)) + 1) % 100 != int(mp.group(2)):
        die('atwiki plan version not read')
    fee = re.search(r'特急料金は(\d+)円', prac)
    if not fee:
        die('limited-express charge quote not found')
    scen.append({'key': 'community', 'route10': k10(cm['route_km']), 'parts': cparts, 'ridden10': k10(cm['ridden_km']),
                 'dirs': {d: dir_summary(cm['dirs'][d]) for d in ('fwd', 'rev')}, 'status': 'feasibleLtd',
                 'ltd': {'train': cl['train'], 'from': idx(cl['from']), 'to': idx(cl['to']), 'dep': parse_t(cl['dep']),
                         'arr': parse_t(cl['arr'])},
                 'pub': {'legs': len(pub), 'same': same, 'arr': pub_arr, 'year': ride_year,
                         'chg': [int(m.group(1)), int(m.group(2))], 'req': int(m2.group(1)),
                         'planVer': plan_ver, 'planDir': [clegs[0]['from'], pub[-1][2]], 'ride': ride}})
    rc = T['ridden'][LTD]
    opt = rc['optimal'][0]
    parts = [claim(c) for c in opt['require']]
    if opt['route10'] + sum(p['rt10'] for p in parts) != opt['ridden10']:
        die('ltd parts do not add up')
    bl = rc['best']['plan']['ltdexp_legs'][0]
    scen.append({'key': 'ltd', 'route10': opt['route10'], 'parts': parts, 'ridden10': opt['ridden10'],
                 'dirs': {d: deps_summary(rc['best']['departures'][d]['departures']) for d in ('fwd', 'rev')},
                 'rec': rc['best']['recommended_direction'], 'status': 'proven' if proven(rc) else 'found',
                 'ltd': {'train': bl['train'], 'from': idx(bl['from']), 'to': idx(bl['to']), 'dep': parse_t(bl['dep']),
                         'arr': parse_t(bl['arr'])}})
    # overnight need per scenario direction (default reading): nx of the earliest-arrival plan (ties: the latest
    # departure, as src/sweep.py picks its representative plan) and nxN = how many first departures need an extra
    # station.  From the departures files where the chain wrote one per plan; the 保守 reading (a-forbid-no) keeps no
    # plans, so its departures are recomputed (site_night.NightEngine.turnback_dir).
    if extra:
        files = {'off': lambda d: P('out', 'itineraries', f'champion_{d}_plans.json'),
                 'ends': lambda d: P('out', 'itineraries', 'profiles', f'p1048_{d}_plans_std.json'),
                 'ltd': lambda d: P('out', 'itineraries', 'profiles', f'p1050_{d}_plans_std.json'),
                 'community': lambda d: P('out', 'itineraries', 'profiles', f'community_{d}_plans_std.json')}
        for s_ in scen:
            for d in ('fwd', 'rev'):
                x = s_['dirs'][d]
                tag = f"scen {s_['key']} {d}"
                if s_['key'] in files:
                    fn = files[s_['key']](d)
                    Dp = json.load(open(fn, encoding='utf-8'))
                    SN.check_recorded(os.path.relpath(fn, ROOT), (Dp.get('flags') or {}).get('night_wait_extra'), extra)
                    pls = Dp['plans']
                    if len(pls) != x['n'] or ('arrs' in x and sorted({p['end']['abs'] for p in pls}) != x['arrs']) \
                            or ('e0' in x and (pls[0]['start']['abs'], pls[-1]['start']['abs']) != (x['e0'], x['e1'])):
                        die(f'{tag}: {fn} does not hold the departures of the scenario')
                    e = SN.earliest(pls, lambda p: p['start']['abs'], lambda p: p['end']['abs'])
                    x['nx'] = NX(e, tag=tag)
                    x['nxN'] = sum(1 for p in pls if NX(p, tag=f"{tag} {p['start']['time']}"))
                elif s_['key'] == 'cons':
                    opt = T['ridden'][CONS]['optimal'][0]
                    rf = opt['route_file']
                    it, per = ENG.turnback_dir(rf, os.path.basename(rf)[:-5], d == 'rev', CONS, opt['require'],
                                               opt['dirs'][d])
                    if len(per) != x['n'] or min(a for _, a, _s in per) != x['arr']:
                        die(f'{tag}: recomputed departures differ from the scenario')
                    x['nx'] = NX(it, tag=tag)
                    x['nxN'] = sum(1 for _d, a, a_s in per if a_s != a)
                    if (x['nx'] is not None) != (next(a_s for d_, a, a_s in per if d_ == it['start']['abs']) != it['end']['abs']):
                        die(f'{tag}: the earliest plan and its strict arrival disagree on the overnight need')
                else:
                    die(f'{tag}: no source for the overnight need of this scenario')

    # the no-limited-express bound that is refuted
    bound_no = k10(T['ridden'][HEAD]['optimiser_bound_km'])
    wide_same = (T['ridden'][WIDE]['optimum_km'] == T['ridden'][HEAD]['optimum_km']
                 and T['ridden']['a-allow-tb']['optimum_km'] == T['ridden'][LTD]['optimum_km'])
    routes_meta = {'champ': champ['id'], 'second': C['top'][1]['id'], 'second10': C['top'][1]['t']}
    if scen[2]['route10'] != C['top'][1]['t'] or T['ridden'][HEAD]['best']['same_as_route'] != C['top'][1]['id']:
        die('the 1048.1 route is no longer the second route of core.json')

    # ------------------------------------------------------------------ plans (itinerary viewer)
    def leg_geom(l, tbs, route, key, li):
        """Pieces [line, km10, kind] of one leg (kind 0 = on the route, 1 = turn-back out, 2 = turn-back back).
        A leg inside a turn-back section carries the junction's route index in from_idx / to_idx; a 'link' leg
        leaves one stretch (back to its junction), rides the route and enters the next stretch."""
        parts = []   # [station list, kind]

        def sec_pos(t, name):
            sec = section_to(t['iid'], t['apex'])
            p = [names[i] for i in sec]
            if name not in p:
                die(f'{key} leg {li}: {name} not in section of {t["iid"]}')
            return sec, p.index(name)
        if not l['tb']:
            parts.append([route[l['from_idx']:l['to_idx'] + 1], 0])
        else:
            ids = l['tb'].split('+')
            t1, t2 = tbs[ids[0]], tbs[ids[-1]]
            if l['from_off'] and l['to_off'] and len(ids) == 1:
                sec, p0 = sec_pos(t1, l['from'])
                _, p1 = sec_pos(t1, l['to'])
                st = sec[p0:p1 + 1] if p1 >= p0 else sec[p1:p0 + 1][::-1]
                parts.append([st, 1 if l['tb_part'] == 'out' else 2])
            else:
                if l['from_off']:
                    sec, p0 = sec_pos(t1, l['from'])
                    parts.append([sec[:p0 + 1][::-1], 2])
                    r0 = t1['junction_idx']
                else:
                    r0 = l['from_idx']
                if l['to_off']:
                    r1 = t2['junction_idx']
                    parts.append([route[r0:r1 + 1], 0])
                    sec, p1 = sec_pos(t2, l['to'])
                    parts.append([sec[:p1 + 1], 1])
                else:
                    parts.append([route[r0:l['to_idx'] + 1], 0])
        pieces = []
        tot = 0
        for st, kind in parts:
            for a, b in zip(st, st[1:]):
                if (a, b) not in seg:
                    die(f'{key} leg {li}: no segment {names[a]}-{names[b]}')
                km, ln = seg[(a, b)]
                tot += km
                if pieces and pieces[-1][0] == ln and pieces[-1][2] == kind:
                    pieces[-1][1] += km
                else:
                    pieces.append([ln, km, kind])
        # the pieces start at the boarding station and end at the alighting station
        if names[parts[0][0][0]] != l['from'] or names[parts[-1][0][-1]] != l['to']:
            die(f'{key} leg {li}: geometry runs {names[parts[0][0][0]]}->{names[parts[-1][0][-1]]}, leg {l["from"]}->{l["to"]}')
        if abs(tot - k10(l['km'])) > 1:
            die(f'{key} leg {li} {l["from"]}->{l["to"]}: geometry {tot} vs leg km {l["km"]}')
        if l['type'] not in TYPE_KEEP:
            die(f'unknown train type {l["type"]}')
        return pieces

    def plan_out(pl, route_names, key, label, deps_dir, rec_dep, other, prof='std'):
        route = [idx(n) for n in route_names]
        if pl['direction'] in ('reverse', 'rev'):
            route = route[::-1]
        if names[route[0]] != pl['from']:
            die(f'{key}: route does not start at {pl["from"]}')
        tbs = {t['iid']: t for t in pl['turnbacks']}
        legs = []
        for li, l in enumerate(pl['legs']):
            pieces = leg_geom(l, tbs, route, key, li)
            sp = SP(l)                  # 0-4, the same helper as every other leg of the page data
            legs.append([l['dep_abs'], l['arr_abs'], idx(l['from']), idx(l['to']), TYPE_NAME_RE.sub('', l['train']), l['type'], pieces,
                         int(bool(l['ltdexp'])), sp, k10(l['km'])])
        trs = []
        for t in pl['transfers']:
            fl = (1 if t['critical'] else 0) | (2 if t['delaying'] else 0) | (4 if t.get('off_route') else 0)
            tr = [t['wait_min'], t['min_required'], fl, t.get('if_missed_arrival_abs') if t.get('if_missed_arrival_abs') is not None else -1]
            if prof != 'std':
                # the researched minimum of this change, so that the page can mark changes shorter than it
                if t['below_std'] != (t['wait_min'] < t['std_min']):
                    die(f'{key} {prof}: below_std flag inconsistent at {t["sid"]} {t["arrive"]}')
                tr.append(t['std_min'])
            elif 'std_min' in t and (t['std_min'] != t['min_required'] or t['below_std']):
                die(f'{key} std: std minimum differs from the plan minimum at {t["sid"]}')
            trs.append(tr)
        tb_out = []
        for t in pl['turnbacks']:
            st = section_to(t['iid'], t['apex'])
            tb_out.append({'name': tb_label(t['iid'], t['apex']), 'rule': t['rule_id'], 'st': st, 'rt10': k10(t['extra_km']),
                           'lv': t['overlap_level'], 'legs': t.get('leg_indices') or t.get('legs') or []})
            if 2 * path_km10(st) != k10(t['extra_km']):
                die(f'{key}: turn-back km {t["iid"]}')
        ridden = sum(x[9] for x in legs)
        if ridden != k10(pl['ridden_km']):
            die(f'{key}: legs add up to {ridden}, ridden_km {pl["ridden_km"]}')
        ov = pl['overnight']['where']
        board = [[x['dep_abs'], x['arr_abs'], idx(x['overnight']) if x.get('overnight') in sid else -1,
                  (x.get('ltdexp') or [''])[0] if x.get('ltdexp') else ''] for x in deps_dir]
        rec = next((i for i, x in enumerate(deps_dir) if x['dep_abs'] == rec_dep), -1)
        if rec < 0:
            die(f'{key}: recommended departure not in the departure list')
        o = {'key': key, 'label': label, 'from': idx(pl['from']), 'to': idx(pl['to']), 'dir': 'rev' if pl['direction'] in ('reverse', 'rev') else 'fwd',
             'dep': pl['dep_abs'], 'arr': pl['arr_abs'], 'dur': pl['duration_min'], 'nTr': pl['n_transfers'],
             'route10': k10(pl['total_km']), 'ridden10': ridden, 'route': route, 'tbs': tb_out, 'legs': legs, 'trs': trs,
             'night': idx(ov) if ov in sid else -1, 'minBuf': pl['min_buffer_min'], 'board': board, 'rec': rec,
             'other': other}
        if prof != 'std':
            nb = sum(1 for t in trs if t[0] < t[4])
            if nb != pl['n_below_std']:
                die(f'{key} {prof}: {nb} changes below std, data say {pl["n_below_std"]}')
            o['nBelow'] = nb
        return o

    plans = []
    for key, cfg in (('ends', HEAD), ('ltd', LTD)):
        b = T['ridden'][cfg]['best']
        d = b['recommended_direction']
        od = 'fwd' if d == 'rev' else 'rev'
        oth = deps_summary(b['departures'][od]['departures'])
        oth['dir'] = od
        plans.append(plan_out(b['plan'], b['stations'], key, cfg, b['departures'][d]['departures'],
                              b['plan']['dep_abs'], oth))
    d = cm['recommended_direction']
    od = 'fwd' if d == 'rev' else 'rev'
    oth = deps_summary(cm['departures'][od]['departures'])
    oth['dir'] = od
    plans.append(plan_out(cm['plan'], cm['stations'], 'community', 'community', cm['departures'][d]['departures'],
                          cm['departures'][d]['recommended_dep_abs'], oth))

    # ------------------------------------------------------------------ the same three plans under each transfer profile
    TP = json.load(open(P('out', 'turnback_profiles.json'), encoding='utf-8'))
    SN.check_recorded('out/turnback_profiles.json', TP['meta']['flags'].get('night_wait_extra'), extra)
    if TP['meta']['profiles_order'] != PROFILES or [x['id'] for x in TP['profiles']] != PROFILES:
        die(f"profiles in out/turnback_profiles.json: {TP['meta']['profiles_order']}")
    TPKEY = {'ends': 'p1048', 'ltd': 'p1050', 'community': 'community'}
    prof_plans = {}
    for prof in PROFILES:
        row = []
        for key in ('ends', 'ltd', 'community'):
            b = TP['plans'][TPKEY[key]][prof]
            if b['profile'] != prof:
                die(f'{key}: block labelled {b["profile"]}, expected {prof}')
            d = b['recommended_direction']
            od = 'fwd' if d == 'rev' else 'rev'
            oth = deps_summary(b['departures'][od]['departures'])
            oth['dir'] = od
            rec_dep = b['departures'][d]['recommended_dep_abs']
            if rec_dep != b['plan']['dep_abs']:
                die(f'{key} {prof}: recommended departure {rec_dep} is not the plan shown ({b["plan"]["dep_abs"]})')
            label = {'ends': HEAD, 'ltd': LTD, 'community': 'community'}[key]
            po = plan_out(b['plan'], b['stations'], key, label, b['departures'][d]['departures'], rec_dep, oth, prof)
            # VERIFIED FACTS
            eon = PINS.want('tb', (key, prof))[5]
            ltd_legs = [l for l in po['legs'] if l[7]]
            if len(ltd_legs) > 1:
                die(f'turn-back plan {key} {prof}: {len(ltd_legs)} limited-express legs')
            got_ltd = None
            if ltd_legs:
                l = ltd_legs[0]
                mm = re.search(r'\((.+)\)$', l[4])
                got_ltd = (mm.group(1) if mm else l[4], f"{'12/31' if l[0] < 1440 else '01/01'} {hd(l[0] % 1440)}")
            PINS.check('tb', (key, prof), (po['dir'], len(po['board']), hd(po['dep']), ha(po['arr']), po.get('nBelow', 0),
                                           oth['n'] if eon is not None else None, got_ltd))
            if po['ridden10'] != TB_KM10[key]:
                die(f'turn-back plan {key} {prof}: ridden {po["ridden10"]} != {TB_KM10[key]}')
            if prof == 'std':
                pub = next(x for x in plans if x['key'] == key)
                if po != pub:
                    die(f'{key}: the std block of out/turnback_profiles.json does not reproduce the published plan')
            else:
                row.append(po)
        if prof != 'std':
            prof_plans[prof] = row
    # champion headline per profile (the station 9 description quotes the champion's 紧凑 arrival)
    champ_prof = {}
    for prof in PROFILES:
        c = TP['champion'][prof]['fwd']['recommended']
        champ_prof[prof] = {'fwdArr': c['arr_abs'], 'fwdDep': c['dep_abs']}
    PINS.check('champProf', None, tuple(ha(champ_prof[p]['fwdArr']) for p in PROFILES))

    # ------------------------------------------------------------------ every feasible first departure (station 9 board)
    pub_plans = {('std', x['key']): x for x in plans}
    pub_plans.update({(prof, x['key']): x for prof, row in prof_plans.items() for x in row})
    tt_pack = pack_departures(TP, TPKEY, idx, names, sid, leg_geom, claim, section_to, pub_plans,
                              SN.StrictPlans(root_strict))

    # ------------------------------------------------------------------ rescued example around 鶴見⇄横浜
    ex = T['example']
    exr = json.load(open(P('out', 'itineraries', 'turnback', 'routes', ex['route_id'] + '.json'), encoding='utf-8'))
    exp = plan_out(ex['plan'], exr['stations'], 'example', HEAD, ex['departures'], ex['plan']['dep_abs'], None)
    w0, w1 = ex['legs_window']
    focus = ex['focus_turnback']
    f_iid, f_apex = focus.split('@')
    win = exp['legs'][w0:w1]
    wtr = exp['trs'][w0:w1 - 1]
    if [l[2] for l in win] != [idx(l['from']) for l in ex['legs_around_turnback']]:
        die('example window does not match legs_around_turnback')
    a, b = ex['pair'].split('–')
    example = {'fare': ex['ticket'], 'a': idx(a), 'b': idx(b), 'route10': k10(ex['km']), 'ridden10': k10(ex['ridden_km']),
               'dir': exp['dir'], 'from': exp['from'], 'to': exp['to'], 'dep': exp['dep'], 'arr': exp['arr'], 'n': ex['n_feasible_departures'],
               'focus': tb_label(f_iid, f_apex), 'focusRt10': 2 * path_km10(section_to(f_iid, f_apex)),
               'focusArt': inst[f_iid]['article'],
               'tbs': exp['tbs'], 'legs': win, 'trs': wtr, 'route': exp['route'], 'status': 'found'}
    ess_ex = [tb_label(*e.split('@')) for e in ex['essential_turnbacks']]
    example['essential'] = ess_ex
    # its overnight need: the exported itinerary (out/itineraries/turnback/...) of the same plan
    exit_ = json.load(open(P(ex['itinerary_file']), encoding='utf-8'))
    SN.check_recorded(ex['itinerary_file'], (exit_.get('flags') or {}).get('night_wait_extra'), extra)
    if SN.leg_times(exit_['legs']) != SN.leg_times(ex['plan']['legs']):
        die(f'{ex["itinerary_file"]}: legs differ from the example plan')
    if extra:
        example['nx'] = NX(exit_, tag='example')

    # ------------------------------------------------------------------ verification figures (parsed from the reports)
    def grab(path, pat):
        txt = open(P('tests', 'verify', path), encoding='utf-8').read()
        m = re.search(pat, txt)
        if not m:
            die(f'{pat!r} not found in {path}')
        return m.group(1)
    ver = {
        'instances': n_instances,
        'instancesGrey': sum(1 for i in inst.values() if i['grade'] == 'grey'),
        'rows': sum(T['counts']['row_kinds'][c]['run'] + T['counts']['row_kinds'][c]['copied'] + T['counts']['row_kinds'][c]['skipped_monotone']
                    + T['counts']['row_kinds'][c]['uncovered'] for c in T['counts']['row_kinds']),
        'itins': T['validation']['n'], 'itinsPass': T['validation']['pass'],
    }
    # the verifier's figures: tests/verify/turnback_verify_figures.json when it exists (written by a re-verification
    # after the 2026-12-10 regeneration), else the 2026-12-08 reports (parsed)
    vf = P('tests', 'verify', 'turnback_verify_figures.json')
    if os.path.exists(vf):
        F = json.load(open(vf, encoding='utf-8'))
        miss = [k for k in ('paths_minfare', 'paths_all', 'ref_rows', 'engine_plans', 'mutants', 'as_of') if k not in F]
        if miss:
            die(f'{vf}: keys {miss} missing')
        if not (isinstance(F['mutants'], list) and len(F['mutants']) == 2 and all(isinstance(x, int) for x in F['mutants'])):
            die(f'{vf}: mutants must be a pair of integers, not {F["mutants"]!r}')
        if not re.match(r'\d{4}-\d\d-\d\d$', str(F['as_of'])):
            die(f'{vf}: as_of {F["as_of"]!r} is not a date')
        # the figures were not all produced on the same day; the engine comparison and the mutant
        # run carry their own dates (fallback: as_of, for a file written before these keys existed)
        for k in ('engine_as_of', 'mutants_as_of'):
            if not re.match(r'\d{4}-\d\d-\d\d$', str(F.get(k, F['as_of']))):
                die(f'{vf}: {k} {F[k]!r} is not a date')
        ver.update({'enginePlans': int(F['engine_plans']), 'mutants': [int(x) for x in F['mutants']],
                    'paths607': int(F['paths_minfare']), 'pathsAll': int(F['paths_all']), 'refRows': int(F['ref_rows']),
                    'asOf': F['as_of'], 'enginePlansAsOf': F.get('engine_as_of', F['as_of']),
                    'mutantsAsOf': F.get('mutants_as_of', F['as_of'])})
        # the minimum-fare enumeration must count the routes of the pairs the pipeline sells (out/results.json)
        res_paths = int(json.load(open(P('out', 'results.json'), encoding='utf-8'))['minfare']['all_pairs_count'])
        if ver['paths607'] != res_paths:
            die(f'{vf}: paths_minfare {ver["paths607"]} != out/results.json minfare.all_pairs_count {res_paths}')
    else:
        ver.update({
            'enginePlans': int(grab('turnback_engine_verify.md', r'over the ([\d,]+) engine plans').replace(',', '')),
            'mutants': [int(x) for x in grab('turnback_engine_verify.md', r'\*\*(\d+ of \d+) detected').split(' of ')],
            'paths607': int(grab('turnback_sweep_verify.md', r'enumeration of all ([\d,]+) simple').replace(',', '')),
            'pathsAll': int(grab('turnback_variant_verify.md', r'enumerated ([\d,]+) simple').replace(',', '')),
            'refRows': int(grab('turnback_sweep_verify.md', r'([\d,]+) distinct rows in total').replace(',', '')),
            'asOf': '2026-12-08', 'enginePlansAsOf': '2026-12-08', 'mutantsAsOf': '2026-12-08'})
    ver['pathsMinfare'] = ver['paths607']      # alias; 'paths607' kept for site/js/turnback.js
    # 2026-12-10: 20580 -> 20608 = 7 cfgs x (2940 -> 2944) route-directions of feasibility.parquet: -2 北千住–綾瀬
    # (not sold, 第16条の5), -4 the two 上総亀山 ladder routes lc_20_538 / lc_20_684 (久留里線 suspended), +10 five lc
    # routes of an extra ladder stage-2 round (the suspension lowered the 4180 / 4620 lower bounds)
    PINS.check('rows', None, ver['rows'])

    # the three transfer tables: minutes of the six station classes (for the line under the profile switch)
    prof_meta = []
    for prof in PROFILES:
        tt = json.load(open(P('data', PROFILE_FILE[prof]), encoding='utf-8'))

        def val(s, r):
            if r:
                return next(q['minutes'] for q in tt['pairs'] if q['sid'] == s and q['railways'][0] == r)
            return tt['stations'].get(s, tt['default']) if s else tt['default']
        cls = [val(s, r) for s, r in CLASS_PROBE]
        if cls != CLASS_EXPECT[prof]:
            die(f'{prof}: class minutes {cls} != verified {CLASS_EXPECT[prof]}')
        prof_meta.append({'id': prof, 'zh': PROFILE_ZH[prof], 'cls': cls, 'default': prof == 'std',
                          'factor': TP['meta']['tables'][prof]['factor']})
    # ridden kilometres do not depend on the transfer table: 1050.7 km equals the optimiser's upper bound
    bound_ltd = k10(T['ridden'][LTD]['optimiser_bound_km'])
    if bound_ltd != scen[-1]['ridden10']:
        die(f'1050.7 km is no longer the upper bound ({bound_ltd})')
    # 2026-12-10: (541, 561) -> (539, 559): 北千住–綾瀬 is not sold (第16条の5) and 上総松丘–平山 has no train (久留里線
    # suspended); both were feasible with and without turn-backs
    PINS.check('pp', None, (T['counts']['minfare_pairs']['off']['feasible'], T['counts']['minfare_pairs'][HEAD]['feasible']))

    out = {
        'meta': {'generated': T['meta']['generated_at'], 'ruleVersion': R['version'], 'W': [parse_t('01/01 01:15'), parse_t('01/01 04:15')],
                 'types': {'LimitedExpress': '特急'}},
        'quote': quote, 'quoteArt': '第160条の2', 'items': items, 'artA': art_a, 'artB': art_b,
        'groups': groups, 'flips': {'cons': flip_n[CONS], 'ends': flip_n[HEAD], 'wide': flip_n[WIDE], 'grey': flip_n[GREY],
                                    'union': flip_union},
        'rescue': rescue, 'rescueDirs': rescue_dirs, 'minfare': minfare, 'top60': top60, 'earlier': earlier,
        'ladder': ladder, 'scen': scen, 'boundNo10': bound_no, 'wideSame': wide_same, 'routes': routes_meta,
        'fee': int(fee.group(1)), 'tt': tt_pack, 'example': example, 'ver': ver,
        'profiles': prof_meta, 'champProf': champ_prof, 'boundLtd10': bound_ltd,
        'readings': {
            'cons': {'ridden10': k10(T['ridden'][CONS]['optimum_km']), 'pp': mfp[CONS]['feasible'], 'flip': flip_n[CONS]},
            'ends': {'ridden10': k10(T['ridden'][HEAD]['optimum_km']), 'ltd10': k10(T['ridden'][LTD]['optimum_km']), 'pp': mfp[HEAD]['feasible'], 'flip': flip_n[HEAD]},
            'wide': {'ridden10': k10(T['ridden'][WIDE]['optimum_km']), 'ltd10': k10(T['ridden']['a-allow-tb']['optimum_km']), 'pp': mfp[WIDE]['feasible'], 'flip': flip_n[WIDE]},
            'grey': {'pp': mfp[GREY]['feasible'], 'flip': flip_n[GREY]},
        },
    }
    out['meta']['night'] = SN.meta_night(reading, [sid[x] for x in SN.policy_listed()], [sid[x] for x in extra])
    if root_strict:
        out['meta']['night']['alt'] = STRICT_ALT
    PINS.finish()
    OUTF = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(OUTF), exist_ok=True)
    tmp = OUTF + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, OUTF)
    print(f'[special] turn-back itinerary legs (per itinerary, all tabs): {SP.summary()}', file=sys.stderr)
    print(f"[night] {reading}: meta.night {out['meta']['night']}; {ENG.n_plans if ENG else 0} plans recomputed for nx",
          file=sys.stderr)
    print(f'wrote {OUTF} ({os.path.getsize(OUTF):,} bytes): {len(items)} stretches, '
          f'{len(lad_rows)} ladder rows, {len(scen)} scenarios')


if __name__ == '__main__':
    main()
