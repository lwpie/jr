#!/usr/bin/env python3
"""Build site/data/plans.json (timetable section of the explainer page).

Usage:  .venv/bin/python -I src/build_site_plans.py

Inputs : out/itineraries/champion_{fwd,rev}_plans.json   every feasible first departure of mf001 (std transfer table)
         out/itineraries/profiles/champion_{fwd,rev}_plans_{x075,x050}.json   the same under the two quicker tables
         out/itineraries/profiles/annot_champion_{fwd,rev}_{std,x075,x050}.json   std minimum of every change
         out/turnback_profiles.json                       headline numbers of station 9's plans per profile
         data/transfer_times{,_x075,_x050}.json           the three tables (comparison block)
         data/parquet/feasibility.parquet                 sweep of the scheduler over candidate routes
         data/parquet/feasibility_ladder_bounds.json      covered-graph bounds of the ladder fallback
         out/variant_tadpole.json, out/routes_variant/     '6の字' what-if
         data/allnight_official.json, data/transfer_times.json, site/data/core.json
         out/itineraries.json (optional: leg lists of the exported alternatives)
Output : site/data/plans.json  (compact arrays + one string table; consumed by site/js/plans.js)

Times are absolute minutes since 2026-12-31 00:00 (1440 = 2027-01-01 00:00).
"""
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict

import pyarrow.parquet as pq

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = lambda *a: os.path.join(ROOT, *a)  # noqa: E731
OUT = P('site', 'data', 'plans.json')
W = (25 * 60 + 15, 28 * 60 + 15)          # overnight window 01:15-04:15 on 1/1
FIRST_DEP = (4 * 60, 16 * 60)

TYPE_CODES = ['Local', 'Rapid', 'SpecialRapid', 'ChuoSpecialRapid', 'OmeSpecialRapid', 'CommuterRapid',
              'CommuterSpecialRapid', 'SemiExpress', 'Express']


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
# VERIFIED FACTS (orchestrator's runs); the build stops if the data say anything else.
#   champion: n, first dep, last dep, earliest arrival, recommended dep, recommended arr, changes below std (rec.)
EXPECT_CHAMP = {
    ('std', 'fwd'): (29, '04:52', '09:43', '16:35', '07:14', '16:35', 0),
    ('x075', 'fwd'): (29, '04:52', '09:43', '16:25', '07:14', '16:25', 4),
    ('x050', 'fwd'): (64, '04:52', '15:09', '16:05', '08:46', '16:05', 12),
    ('std', 'rev'): (47, '04:45', '11:43', '17:21', '05:27', '17:21', 0),
    ('x075', 'rev'): (49, '04:45', '12:03', '16:41', '05:27', '16:41', 8),
    ('x050', 'rev'): (50, '04:45', '12:13', '16:01', '06:16', '16:01', 16),
}
#   turn-back plans: recommended direction, n (that direction), dep, arr, changes below std, n of the other direction
EXPECT_TB = {
    ('p1048', 'std'): ('rev', 32, '05:08', '15:21', 0, 66), ('p1048', 'x075'): ('rev', 39, '05:08', '15:11', 5, 66),
    ('p1048', 'x050'): ('rev', 42, '06:34', '13:08', 22, 66),
    ('p1050', 'std'): ('rev', 6, '05:08', '15:21', 0, None), ('p1050', 'x075'): ('rev', 8, '05:08', '15:11', 6, None),
    ('p1050', 'x050'): ('rev', 9, '05:49', '13:08', 14, None),
    ('community', 'std'): ('fwd', 29, '07:14', '17:05', 0, None), ('community', 'x075'): ('fwd', 29, '07:14', '16:55', 4, None),
    ('community', 'x050'): ('fwd', 56, '08:46', '16:35', 14, None),
}
TB_KM10 = {'p1048': 10481, 'p1050': 10507, 'community': 10496}


def d0(hhmm):
    """'05:08' on 12/31 -> absolute minutes"""
    return int(hhmm[:2]) * 60 + int(hhmm[3:])


def d1(hhmm):
    """'16:35' on 01/01 -> absolute minutes"""
    return 1440 + d0(hhmm)


def check_champion(prof, key, packed, summ):
    n, e0, e1, arr, rdep, rarr, nb = EXPECT_CHAMP[(prof, key)]
    deps = packed['deps']
    rec = deps[packed['rec']]
    got = (len(deps), deps[0][0], deps[-1][0], min(d[1] for d in deps), rec[0], rec[1], rec[10])
    want = (n, d0(e0), d0(e1), d1(arr), d0(rdep), d1(rarr), nb)
    if got != want:
        die(f'champion {prof} {key}: data {got} != verified facts {want}')
    r = summ['recommended']
    if (summ['n_feasible_departures'], parse_t(summ['first_dep']), parse_t(summ['last_dep']),
            min(g['arr_abs'] for g in summ['arrival_groups']), r['dep_abs'], r['arr_abs'],
            r.get('n_below_std', 0)) != want:
        die(f'champion {prof} {key}: out/turnback_profiles.json summary disagrees with the plans file')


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


def main():
    core = json.load(open(P('site', 'data', 'core.json'), encoding='utf-8'))
    names = core['st']['name']
    sidx = {n: i for i, n in enumerate(names)}
    night_names = {names[i] for i in core['night']['st']}
    night = json.load(open(P('data', 'allnight_official.json'), encoding='utf-8'))
    tt = json.load(open(P('data', 'transfer_times.json'), encoding='utf-8'))
    S = Strings()

    # ------------------------------------------------------------------ meta
    pairs = {(p['sid'], tuple(p['railways'])): p['minutes'] for p in tt['pairs']}
    st_tt = sorted(tt['stations'].items(), key=lambda x: (-x[1], x[0]))
    big = [f"{s} {m} 分钟" for s, m in st_tt if m >= 6]
    five = [s for s, m in st_tt if m == 5]
    cnt = night['counts']
    cc = night['crosscheck']
    # stations that see a night special but lie outside the six announced sections (青梅線, sunrise rapid to 御嶽)
    outside = night.get('allnight_stations_outside_announced') or []
    outside_in = cnt.get('allnight_outside_announced_included',
                         bool(set(outside) & set(night.get('allnight_stations') or [])))
    outside_note = ''
    if outside and not outside_in:
        outside_note = (f"通宵车站都在官方公布的 6 个线区上；青梅線另有 {len(outside)} 个车站夜里只停一趟临时快速"
                        "「武蔵御嶽神社初日の出号」，不能确定站内通宵开放，没有算作可以过夜的车站。")
    elif outside:
        outside_note = (f"其中 {len(outside)} 个在青梅線上，只因临时快速「武蔵御嶽神社初日の出号」而开着，"
                        "不属于官方公布的 6 个线区，表里会单独标出。")
    assumptions = [
        ['时刻表', '2026 年 3 月改点后的休日时刻表，12 月 31 日和 1 月 1 日都按休日ダイヤ运行；数据来自公共交通オープンデータセンター，经 mini-tokyo-3d 整理。'],
        ['夜间加开列车', f"取自 JR 东日本官方 2026 年 12 月时刻表：{cnt['allnight_stations']} 个通宵开放的车站，"
                    f"{cnt['extra_trains']} 趟加开列车，另有 {cnt['replacement_trains']} 趟当晚改了时刻的列车按官方时刻计算。"
                    + outside_note],
        ['换乘最少时间', f"默认 {tt['default']} 分钟；東京站 京葉線 {pairs.get(('東京', ('Keiyo', '*')), 18)} 分钟、"
                    f"東京站 総武快速线地下站台 {pairs.get(('東京', ('SobuRapid', '*')), 10)} 分钟、"
                    f"武蔵小杉 南武線↔横須賀線 {pairs.get(('武蔵小杉', ('Nambu', 'Yokosuka|ShonanShinjuku')), 10)} 分钟、"
                    f"鶴見 换乘鶴見線 {pairs.get(('鶴見', ('Tsurumi', '*')), 6)} 分钟；"
                    + '、'.join(big) + '；' + '、'.join(five) + ' 等站 5 分钟。'],
        ['列车种类', '只坐普通列车和快速类列车，不使用特急（特急要另买特急券）。'],
        ['过夜规则', '1 月 1 日 01:15–04:15 之间，只能在通宵开放的车站里候车，或者一直在车上。'],
        ['搜索范围', '首班车在 12 月 31 日 04:00–16:00 之间从起点出发，对每一班可乘的首班车都求一遍最早到达的走法。'],
    ]
    meta = {
        'generated_at': time.strftime('%Y-%m-%d %H:%M'),
        'W': list(W), 'firstDep': list(FIRST_DEP),
        'assumptions': assumptions,
        'crosscheck': {'compared': cc['times_compared'], 'equal': cc['times_equal'],
                       'different': cc['times_different']},
        'nAllnightStations': cnt['allnight_stations'], 'nExtraTrains': cnt['extra_trains'],
        'types': TYPE_CODES,
    }

    # ------------------------------------------------------------------ champion
    champ_route = json.load(open(P('out', 'routes', 'mf001.json'), encoding='utf-8'))
    route_fwd = [sidx[n] for n in champ_route['stations']]
    champion = {'id': 'mf001', 'km10': champ_route['total10']}

    def pack_dir(D, key, prof, annot):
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
                tid = l['train_id']
                special = 1 if tid.startswith('Official.X') else 2 if tid.startswith('Official.R') else 0
                train = re.sub(r'\s*\(.*\)$', '', l['train'])
                dest = re.sub(r'\s+\d{4}$', '', l['dest'] or '')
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
            if p['transfers'] and 'latest_dep_feasible_abs' in p['transfers'][0]:
                plan['late'] = [[t.get('latest_dep_same_arrival_abs'), t.get('latest_dep_feasible_abs'),
                                 parse_t(t.get('latest_dep_feasible_arrival'))] for t in p['transfers']]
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
    if TP['meta']['profiles_order'] != PROFILES:
        die(f"profiles_order {TP['meta']['profiles_order']} != {PROFILES}")
    prof_champ = {}
    for prof in PROFILES:
        for key in ('fwd', 'rev'):
            fn = (P('out', 'itineraries', f'champion_{key}_plans.json') if prof == 'std'
                  else P('out', 'itineraries', 'profiles', f'champion_{key}_plans_{prof}.json'))
            D = json.load(open(fn, encoding='utf-8'))
            annot = json.load(open(P('out', 'itineraries', 'profiles', f'annot_champion_{key}_{prof}.json'), encoding='utf-8'))
            if annot['profile'] != prof or annot['direction'] not in (key, {'fwd': 'forward', 'rev': 'reverse'}[key]):
                die(f'annotation file of {prof} {key} is labelled {annot["profile"]} {annot["direction"]}')
            packed = pack_dir(D, key, prof, annot)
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

    def alt_row(r):
        a, b = (r['a'], r['b']) if r['direction'] == 'fwd' else (r['b'], r['a'])
        return [sidx[a], sidx[b], r['total10'], r['direction'], r['n_feasible_departures'], r['earliest_dep'],
                r['latest_dep'], r['earliest_arr'], r['best_duration_min'],
                sidx.get(r['overnight_where'], -1) if r['overnight_where'] else -1,
                {True: 1, False: 0, None: -1}[official(r['overnight_where'])], r['n_transfers'], r['route_id'],
                r['allnight_special_legs']]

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
    # optional leg lists from the sweep export (out/itineraries.json, written by "sweep.py export"):
    # alternatives[*].best = {direction: 'fwd'|'rev', plan: {dep_abs, arr_abs, legs: [...]}} holds one
    # validated example plan per exported route; attach it to the matching (route, direction) table row.
    exp = P('out', 'itineraries.json')
    if os.path.exists(exp):
        try:
            E = json.load(open(exp, encoding='utf-8'))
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
                legs_by[f"{a['route_id']}|{d}"] = {'d': pl['dep_abs'], 'a': pl['arr_abs'], 'L': L}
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
                         b['earliest_arr']]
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
                                 b['earliest_arr']]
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

    # ------------------------------------------------------------------ transfer-margin profiles
    # the three tables (comparison block) and the headline results of station 9's plans under each of them
    meta['profiles'] = [{'id': p, 'zh': PROFILE_ZH[p], 'default': p == 'std', 'factor': TP['meta']['tables'][p]['factor']}
                        for p in PROFILES]
    meta['classes'] = transfer_classes()
    if [x['id'] for x in TP['profiles']] != PROFILES or not TP['profiles'][0]['default']:
        die('out/turnback_profiles.json profiles are not std (default), x075, x050')
    tbsum = {}
    for key in ('p1048', 'p1050', 'community'):
        for prof in PROFILES:
            b = TP['plans'][key][prof]
            d = b['recommended_direction']
            od = 'fwd' if d == 'rev' else 'rev'
            pl = b['plan']
            dd = b['departures'][d]
            got = (d, len(dd['departures']), pl['dep_abs'], pl['arr_abs'], pl['n_below_std'])
            ed, en, edep, earr, enb, eon = EXPECT_TB[(key, prof)]
            if got != (ed, en, d0(edep), d1(earr), enb) or dd['n_feasible_departures'] != en \
                    or round(pl['ridden_km'] * 10) != TB_KM10[key] or b['profile'] != prof:
                die(f'turn-back plan {key} {prof}: data {got} != verified ({ed}, {en}, {edep}, {earr}, {enb})')
            if eon is not None and len(b['departures'][od]['departures']) != eon:
                die(f'turn-back plan {key} {prof}: other direction has {len(b["departures"][od]["departures"])}')
            tbsum.setdefault(key, {})[prof] = [d, len(dd['departures']), pl['dep_abs'], pl['arr_abs'], pl['n_below_std'],
                                              round(pl['ridden_km'] * 10)]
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
    if (nip_std['req'], nip_x['req'], nip_x['dep'] - nip_x['arr'], nip_x['end'], nip_std['end']) != (5, 4, 4, d1('16:25'), d1('16:35')) \
            or nip_x['arr'] != nip_std['arr']:
        die(f'日暮里 explanation no longer holds: std {nip_std}, x075 {nip_x}')
    meta['nippori'] = {'std': nip_std, 'x075': nip_x}

    out = {'meta': meta, 'strings': S.list, 'champion': champion, 'alternatives': alternatives,
           'ladder': ladder, 'variant': variant}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
    print(f"wrote {OUT}: {os.path.getsize(OUT) / 1024:.0f} KB; pp {dict(st_pp)}; alt rows {len(alt_rows)}",
          file=sys.stderr)


if __name__ == '__main__':
    main()
