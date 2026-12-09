#!/usr/bin/env python3
"""Build site/data/turnback.json (the 折返特例 station of the explainer page).

Usage:  .venv/bin/python -I src/build_site_turnback.py

Inputs (read only):
  out/turnback.json                       every result of src/sweep_turnback.py (rules, counts, ladder, ridden, plans)
  data/turnback_rules.json                rule table (verbatim article text, preambles, policy)
  site/data/core.json                     station indices, segments and lines of the page (map + leg geometry)
  data/parquet/feasibility.parquet        off sweep rows         } only for the largest earlier arrival
  data/parquet/feasibility_tb.parquet     turn-back sweep rows   } of an already-feasible route-direction
  out/itineraries/turnback/routes/*.json  station list of the rescued example route
  tests/verify/turnback_*_verify.md       verification figures and the published 1049.6 km legs (parsed, not typed)
  research/turnback_practice.md           the riders' quote of the limited-express charge
  out/turnback_profiles.json              the three plans under the transfer profiles std / x075 / x050 and the
                                          what-if 拝島 (src/plans_profiles.py); data/transfer_times{,_x075,_x050}.json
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

import duckdb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = lambda *a: os.path.join(ROOT, *a)  # noqa: E731
OUT = P('site', 'data', 'turnback.json')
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
# VERIFIED FACTS: recommended direction, n (that direction), dep 12/31, arr 01/01, changes below std,
# n of the other direction (None = not checked), limited express (regex on the train, departure) or None
EXPECT_TB = {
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


def main():
    T = json.load(open(P('out', 'turnback.json'), encoding='utf-8'))
    R = json.load(open(P('data', 'turnback_rules.json'), encoding='utf-8'))
    C = json.load(open(P('site', 'data', 'core.json'), encoding='utf-8'))
    names = C['st']['name']
    sid = {n: i for i, n in enumerate(names)}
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
    if flip_n[HEAD] != 148 or flip_union != 172:
        die(f'flip counts changed: {flip_n} {flip_union} (verification says 148 / 172)')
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
    hm = lambda s: s.split(' ')[1]  # noqa: E731
    same = sum(1 for f, d, t, a in pub if any(l['from'] == f and l['to'] == t and hm(l['dep']) == d and hm(l['arr']) == a
                                               for l in clegs))
    pub_arr = pub[-1][3]
    m = re.search(r'the riders changed in (\d) and (\d) minutes', sec5)
    m2 = re.search(r'The model asks for (\d) minutes\s+at 東京 and at 松戸', sec5)
    if not m or not m2:
        die('could not read the transfer-time explanation of section 5')
    m3 = re.search(r'ride of\s+(\d{4})-12-31 / (\d{4})-01-01', vmd)
    ride_year = [int(m3.group(1)), int(m3.group(2))] if m3 else [2023, 2024]
    fee = re.search(r'特急料金は(\d+)円', open(P('research', 'turnback_practice.md'), encoding='utf-8').read())
    if not fee:
        die('limited-express charge quote not found')
    scen.append({'key': 'community', 'route10': k10(cm['route_km']), 'parts': cparts, 'ridden10': k10(cm['ridden_km']),
                 'dirs': {d: dir_summary(cm['dirs'][d]) for d in ('fwd', 'rev')}, 'status': 'feasibleLtd',
                 'ltd': {'train': cl['train'], 'from': idx(cl['from']), 'to': idx(cl['to']), 'dep': parse_t(cl['dep']),
                         'arr': parse_t(cl['arr'])},
                 'pub': {'legs': len(pub), 'same': same, 'arr': pub_arr, 'year': ride_year,
                         'chg': [int(m.group(1)), int(m.group(2))], 'req': int(m2.group(1))}})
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
    # the no-limited-express bound that is refuted
    bound_no = k10(T['ridden'][HEAD]['optimiser_bound_km'])
    wide_same = (T['ridden'][WIDE]['optimum_km'] == T['ridden'][HEAD]['optimum_km']
                 and T['ridden']['a-allow-tb']['optimum_km'] == T['ridden'][LTD]['optimum_km'])
    routes_meta = {'champ': champ['id'], 'second': C['top'][1]['id'], 'second10': C['top'][1]['t']}
    if scen[2]['route10'] != C['top'][1]['t'] or T['ridden'][HEAD]['best']['same_as_route'] != C['top'][1]['id']:
        die('the 1048.1 route is no longer the second route of core.json')

    # ------------------------------------------------------------------ plans (itinerary viewer)
    def plan_out(pl, route_names, key, label, deps_dir, rec_dep, other, prof='std'):
        route = [idx(n) for n in route_names]
        if pl['direction'] in ('reverse', 'rev'):
            route = route[::-1]
        if names[route[0]] != pl['from']:
            die(f'{key}: route does not start at {pl["from"]}')
        tbs = {t['iid']: t for t in pl['turnbacks']}
        specials = pl.get('allnight_special_legs') or []
        legs = []
        for li, l in enumerate(pl['legs']):
            parts = []   # [station list, kind]  kind 0 route, 1 out, 2 back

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
            if abs(tot - k10(l['km'])) > 1:
                die(f'{key} leg {li} {l["from"]}->{l["to"]}: geometry {tot} vs leg km {l["km"]}')
            if l['type'] not in TYPE_KEEP:
                die(f'unknown train type {l["type"]}')
            sp = int(any(s.startswith(l['train'] + ' ') and l['dep'][-5:] in s for s in specials))
            legs.append([l['dep_abs'], l['arr_abs'], idx(l['from']), idx(l['to']), l['train'], l['type'], pieces,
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
            ed, en, edep, earr, enb, eon, eltd = EXPECT_TB[(key, prof)]
            got = (po['dir'], len(po['board']), po['dep'], po['arr'], po.get('nBelow', 0), oth['n'] if eon is not None else None,
                   po['ridden10'])
            want = (ed, en, parse_t('12/31 ' + edep), parse_t('01/01 ' + earr), enb, eon, TB_KM10[key])
            if got != want:
                die(f'turn-back plan {key} {prof}: data {got} != verified facts {want}')
            ltds = [l[4] for l in po['legs'] if l[7]]
            if eltd is None and ltds or eltd is not None and (len(ltds) != 1 or not re.search(eltd[0], ltds[0])
                                                                or not any(l[7] and l[0] == parse_t(eltd[1]) for l in po['legs'])):
                die(f'turn-back plan {key} {prof}: limited express {ltds} != {eltd}')
            if prof == 'std':
                pub = next(x for x in plans if x['key'] == key)
                if po != pub:
                    die(f'{key}: the std block of out/turnback_profiles.json does not reproduce the published plan')
            else:
                row.append(po)
        if prof != 'std':
            prof_plans[prof] = row
    # champion headline per profile (the W9 description quotes the champion's 紧凑 arrival)
    champ_prof = {}
    for prof in PROFILES:
        c = TP['champion'][prof]['fwd']['recommended']
        champ_prof[prof] = {'fwdArr': c['arr_abs'], 'fwdDep': c['dep_abs']}
    if (champ_prof['std']['fwdArr'], champ_prof['x075']['fwdArr'], champ_prof['x050']['fwdArr']) != \
            (parse_t('01/01 16:35'), parse_t('01/01 16:25'), parse_t('01/01 16:05')):
        die(f'champion arrivals per profile changed: {champ_prof}')

    # what-if 拝島: the overnight window ending at 04:10 instead of 04:15
    WI = TP['whatif_haijima']
    night_file = json.load(open(P('data', 'allnight_official.json'), encoding='utf-8'))
    if '拝島' not in (night_file.get('allnight_stations_outside_announced') or []) or '拝島' in night_file.get('allnight_stations', []):
        die('拝島 is no longer outside the announced all-night sections')
    wi_rows, wi_legs = {}, None
    for prof in PROFILES:
        rr = []
        for key in ('p1048', 'p1050'):
            x = WI['plans'][key][prof]['dep_0508']
            if not (x['feasible'] and x['rides_9545M_tachikawa_0359_haijima_0410'] and x['waits_at_haijima_until_0501_hachiko']):
                die(f'what-if {key} {prof}: the 9545M / 拝島 wait is not in the plan')
            rr.append((parse_t(x['dep']), x['arr_abs'], parse_t(x['arr_main_result']), x['haijima_wait_min']))
            m1 = re.match(r'(\S+) \(.*?\) (\S+) (\d\d:\d\d) → (\S+) (\d\d:\d\d) ', x['night_legs_01_00_06_00'][0])
            m2 = re.match(r'\S+ (\S+) (\d\d:\d\d) ', x['next_train_after_9545M'])
            if not m1 or not m2:
                die(f'what-if {key} {prof}: cannot read the night legs')
            legs_now = (m1.group(1), m1.group(2), m1.group(3), m1.group(4), m1.group(5), m2.group(1), m2.group(2))
            if wi_legs is None:
                wi_legs = legs_now
            elif legs_now != wi_legs:
                die(f'what-if {key} {prof}: night legs differ {legs_now} {wi_legs}')
        if rr[0] != rr[1]:
            die(f'what-if {prof}: 1048.1 and 1050.7 differ {rr}')
        wi_rows[prof] = list(rr[0][:3])
        if rr[0][3] != 51:
            die(f'what-if {prof}: wait at 拝島 {rr[0][3]} != 51')
    want_wi = {'std': ('13:48', '15:21'), 'x075': ('13:18', '15:11'), 'x050': ('13:08', '13:08')}
    for prof, (a, m) in want_wi.items():
        if wi_rows[prof] != [parse_t('12/31 05:08'), parse_t('01/01 ' + a), parse_t('01/01 ' + m)]:
            die(f'what-if {prof}: {wi_rows[prof]} != verified 05:08 -> {a} (main {m})')
    if wi_legs != ('9545M', '立川', '03:59', '拝島', '04:10', '拝島', '05:01') or WI['w_end'] != '28:10':
        die(f'what-if night legs {wi_legs} / window end {WI["w_end"]}')
    whatif = {'wEnd': parse_t('01/01 04:10'), 'wEndMain': parse_t('01/01 04:15'), 'train': wi_legs[0], 'from': idx(wi_legs[1]),
              'dep': parse_t('01/01 ' + wi_legs[2]), 'to': idx(wi_legs[3]), 'arr': parse_t('01/01 ' + wi_legs[4]),
              'next': parse_t('01/01 ' + wi_legs[6]), 'wait': 51, 'rows': wi_rows}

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
        'enginePlans': int(grab('turnback_engine_verify.md', r'over the ([\d,]+) engine plans').replace(',', '')),
        'mutants': [int(x) for x in grab('turnback_engine_verify.md', r'\*\*(\d+ of \d+) detected').split(' of ')],
        'paths607': int(grab('turnback_sweep_verify.md', r'enumeration of all ([\d,]+) simple').replace(',', '')),
        'pathsAll': int(grab('turnback_variant_verify.md', r'enumerated ([\d,]+) simple').replace(',', '')),
        'rows': sum(T['counts']['row_kinds'][c]['run'] + T['counts']['row_kinds'][c]['copied'] + T['counts']['row_kinds'][c]['skipped_monotone']
                    + T['counts']['row_kinds'][c]['uncovered'] for c in T['counts']['row_kinds']),
        'refRows': int(grab('turnback_sweep_verify.md', r'([\d,]+) distinct rows in total').replace(',', '')),
        'itins': T['validation']['n'], 'itinsPass': T['validation']['pass'],
    }
    if ver['rows'] != 20580:
        die(f'sweep rows {ver["rows"]}')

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
    if (D_pp := (T['counts']['minfare_pairs']['off']['feasible'], T['counts']['minfare_pairs'][HEAD]['feasible'])) != (541, 561):
        die(f'541 -> 561 changed: {D_pp}')

    out = {
        'meta': {'generated': T['meta']['generated_at'], 'ruleVersion': R['version'], 'W': [parse_t('01/01 01:15'), parse_t('01/01 04:15')],
                 'types': {'LimitedExpress': '特急'}},
        'quote': quote, 'quoteArt': '第160条の2', 'items': items, 'artA': art_a, 'artB': art_b,
        'groups': groups, 'flips': {'cons': flip_n[CONS], 'ends': flip_n[HEAD], 'wide': flip_n[WIDE], 'grey': flip_n[GREY],
                                    'union': flip_union},
        'rescue': rescue, 'rescueDirs': rescue_dirs, 'minfare': minfare, 'top60': top60, 'earlier': earlier,
        'ladder': ladder, 'scen': scen, 'boundNo10': bound_no, 'wideSame': wide_same, 'routes': routes_meta,
        'fee': int(fee.group(1)), 'plans': plans, 'example': example, 'ver': ver,
        'profiles': prof_meta, 'profPlans': prof_plans, 'champProf': champ_prof, 'whatif': whatif, 'boundLtd10': bound_ltd,
        'readings': {
            'cons': {'ridden10': k10(T['ridden'][CONS]['optimum_km']), 'pp': mfp[CONS]['feasible'], 'flip': flip_n[CONS]},
            'ends': {'ridden10': k10(T['ridden'][HEAD]['optimum_km']), 'ltd10': k10(T['ridden'][LTD]['optimum_km']), 'pp': mfp[HEAD]['feasible'], 'flip': flip_n[HEAD]},
            'wide': {'ridden10': k10(T['ridden'][WIDE]['optimum_km']), 'ltd10': k10(T['ridden']['a-allow-tb']['optimum_km']), 'pp': mfp[WIDE]['feasible'], 'flip': flip_n[WIDE]},
            'grey': {'pp': mfp[GREY]['feasible'], 'flip': flip_n[GREY]},
        },
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
    print(f'wrote {OUT} ({os.path.getsize(OUT):,} bytes): {len(items)} stretches, {len(plans)} plans, '
          f'{len(lad_rows)} ladder rows, {len(scen)} scenarios')


if __name__ == '__main__':
    main()
