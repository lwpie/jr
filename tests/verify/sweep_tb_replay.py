#!/usr/bin/env python3
"""Verifier's own replay of turn-back itineraries against the RAW timetable (written for the turn-back sweep
verification; nothing of src/schedule.py, src/sweep_turnback.py, tests/verify/check_turnback.py or the earlier
replay script is imported).

Reads only: data/parquet/tt_trains.parquet + tt_stops.parquet (calendar SaturdayHoliday), tokyo_segments.parquet,
the night file named in the itinerary flags, data/transfer_times.json, data/turnback_rules.json (pattern, junction,
section, kind of the claimed instances).  The six non-stop hops that do not run over the shortest path of the fare
graph (rule 1 of the scheduler) are restated in VIA; VIA_RAILWAY restates the hops whose real path depends on the
train's railway (2026-12-10: しもうさ号 / むさしの号 via 浦和・南浦和, あかぎ 大宮-池袋 via 田端, 特急湘南 大崎-藤沢 via
品鶴線; same waypoints as the engine's HOP_VIA_RAILWAY, whose expansion here is checked station by station
against tests/validate_itinerary.py REAL_PATH_BY_RAILWAY in a one-off check on 2026-12-10).  The transfer table is the file
named in the itinerary's flags ('transfers'), else data/transfer_times.json; --transfers overrides both.

Checks per itinerary (ids used in the report):
  R1 route file: consecutive stations adjacent, route km = file total_km; riding order per 'direction'
  T1 every leg is a real train of its service day: record id (+ linked records, same junction station), train
     number, type, calls at 'from' / 'to' at exactly the stated minutes, not cancelled on that day
  T2 legs connect in space and time; start = R[0], first departure 12/31 04:00..16:00; end = R[-1]
  W1 the stations really ridden (every hop expanded: unique shortest path or VIA) equal the route with the claimed
     excursions inserted (J, z1..apex, ..z1, J), each claimed instance's pattern occurs in the route, the section
     is the rule's section cut by the overlap policy, one excursion per junction, each once
  W2 the turn at every apex is a change of train
  K1 km arithmetic: per leg, route total, extra per excursion = 2 x (J..apex), ridden = total + extras = sum of legs
  P1 kind 'pass' (第160条の4): the train entering the section or the train leaving it runs through J without a call
  O1 overlap level of each excursion (own computation) = file value and <= cap of tb_overlap (forbid 0, ends 2)
  L1 limited expresses: ltdexp no -> none; tb -> every limited-express hop has an end strictly inside an excursion;
     file flags legs[].ltdexp / ltdexp_legs agree
  X1 every change of train waits >= the minimum transfer time (own reading of transfer_times.json)
  N1 overnight rule: a wait that intersects (w_start, w_end) is at an all-night station of the night file or at an
     overnight-wait extra station of the itinerary's own flags.night_wait_extra (absent = none; each must be listed
     in data/night_wait_extra.json, read by tests/night_policy.py; --night-extra-stations LIST|none overrides)
  Q1 --tb-require items are all ridden to their apex and nothing else is ridden

Usage (project root):  .venv/bin/python -I tests/verify/sweep_tb_replay.py FILE.json --route ROUTE.json [--show]
       [--expect-km X] [--json OUT] [--night-extra-stations LIST|none]
"""
import argparse, heapq, json, os, sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'tests'))         # tests/night_policy.py (needed with python -I)
import night_policy as NP  # noqa: E402
PQ = os.path.join(ROOT, 'data/parquet')
VIA = {('赤羽', '池袋'): ['赤羽', '田端', '池袋'], ('浦和', '池袋'): ['浦和', '赤羽', '田端', '池袋'],
       ('浦和', '新宿'): ['浦和', '赤羽', '田端', '池袋', '新宿'],
       ('上野', '赤羽'): ['上野', '尾久', '赤羽'], ('渋谷', '東京'): ['渋谷', '品川', '東京'],
       ('東京', '海浜幕張'): ['東京', '二俣新町', '海浜幕張'], ('東京', '蘇我'): ['東京', '二俣新町', '蘇我']}
# (railway short name, x, y) -> waypoints (both directions; looked up before VIA when the hop's railway is known)
VIA_RAILWAY = {('MusashinoNishiUrawaBranch', '大宮', '武蔵浦和'): ['大宮', '浦和', '南浦和', '武蔵浦和'],
               ('MusashinoOmiyaBranch', '大宮', '北朝霞'): ['大宮', '浦和', '南浦和', '武蔵浦和', '北朝霞'],
               ('ShonanShinjuku', '大宮', '池袋'): ['大宮', '浦和', '赤羽', '田端', '池袋'],
               ('OsakiBranch', '大崎', '藤沢'): ['大崎', '品川', '西大井', '新川崎', '鶴見', '横浜', '藤沢']}
CAP = {'forbid': 0, 'ends': 2, 'allow': 3}


def hm(m):
    d, r = divmod(m, 1440)
    return f"{['12/31', '01/01', '01/02'][d]} {r // 60:02d}:{r % 60:02d}"


def pm(s):
    h, m = s.split(':')
    return int(h) * 60 + int(m)


class Raw:
    def __init__(self, night_path):
        import duckdb
        con = duckdb.connect()
        self.adj = defaultdict(dict)
        for a, b, km in con.execute(f"select a, b, km from '{PQ}/tokyo_segments.parquet'").fetchall():
            k = int(round(km * 10))
            if b not in self.adj[a] or k < self.adj[a][b]:
                self.adj[a][b] = self.adj[b][a] = k
        self.rec = {}
        for tid, rw, num, typ, nxt, prv, name in con.execute(
                f"select train_id, railway, number, type, next_ids, prev_ids, name_ja from '{PQ}/tt_trains.parquet' "
                "where calendar = 'SaturdayHoliday'").fetchall():
            self.rec[tid] = dict(railway=rw, number=num, type=typ or '', next=list(nxt or []), name=name, stops=[],
                                 night=False)
        for tid, sid, a, d in con.execute(
                f"select train_id, sid, arr_min, dep_min from '{PQ}/tt_stops.parquet' where train_id in "
                f"(select train_id from '{PQ}/tt_trains.parquet' where calendar = 'SaturdayHoliday') "
                "order by train_id, seq").fetchall():
            self.rec[tid]['stops'].append((sid, a, d))
        nd = json.load(open(night_path, encoding='utf-8')) if night_path else {}
        self.cancel = list(nd.get('cancellations', []))
        for t in list(nd.get('trains', [])) + list(nd.get('replacements', [])):
            if t['train_id'] in self.rec:
                raise SystemExit(f"night record id {t['train_id']} collides with a regular record")
            self.rec[t['train_id']] = dict(railway=t['railway'], number=t.get('number', ''), type=t.get('type', ''),
                                           next=list(t.get('next') or []), name=t.get('name'), night=True,
                                           stops=[(s['sid'], s['arr'], s['dep']) for s in t['stops']])
            if t.get('cancel'):
                self.cancel.append(t['cancel'])
        self.allnight = set(nd.get('allnight_stations', []))
        self._dist = {}

    def cancelled(self, r, day):
        return (not r['night']) and any(c['number'] == r['number'] and int(c['day']) == day and
                                        (not c.get('railways') or r['railway'] in c['railways']) for c in self.cancel)

    def dist(self, s):
        d = self._dist.get(s)
        if d is None:
            d = {s: 0}
            q = [(0, s)]
            while q:
                du, u = heapq.heappop(q)
                if du > d[u]:
                    continue
                for v, w in self.adj[u].items():
                    if du + w < d.get(v, 1 << 30):
                        d[v] = du + w
                        heapq.heappush(q, (du + w, v))
            self._dist[s] = d
        return d

    def shortest(self, x, y):
        """the unique shortest path x..y; None if unreachable / ambiguous"""
        d = self.dist(x)
        if y not in d:
            return None
        p = [y]
        while p[-1] != x:
            u = p[-1]
            prev = [v for v, w in self.adj[u].items() if v in d and d[v] + w == d[u]]
            if len(prev) != 1:
                return None
            p.append(prev[0])
        return p[::-1]

    def hop(self, x, y, railway=None):
        rw = railway.split('.')[-1] if railway else None
        w = VIA_RAILWAY.get((rw, x, y))
        if w is None and (rw, y, x) in VIA_RAILWAY:
            w = VIA_RAILWAY[(rw, y, x)][::-1]
        if w is None:
            w = VIA.get((x, y))
        if w is None and (y, x) in VIA:
            w = VIA[(y, x)][::-1]
        if w is None:
            return self.shortest(x, y)
        p = [w[0]]
        for a, b in zip(w, w[1:]):
            p += self.shortest(a, b)[1:]
        return p

    def km(self, p):
        return sum(self.adj[a][b] for a, b in zip(p, p[1:]))


def min_transfer(cfg, scale, sid, ra, rb):
    def hit(pat, r):
        o = pat.split('|')
        return '*' in o or r in o or r.split('.')[-1] in o
    v = None
    for p in cfg.get('pairs', []):
        if p['sid'] == sid:
            a, b = p['railways']
            if (hit(a, ra) and hit(b, rb)) or (hit(a, rb) and hit(b, ra)):
                v = p['minutes'] if v is None else max(v, p['minutes'])
    if v is None:
        v = cfg.get('stations', {}).get(sid, cfg.get('default', 4))
    v *= scale
    return int(v) if v == int(v) else int(v) + 1


def level(R, J, zs):
    if R[0] in zs or R[-1] in zs:
        return 3
    edges = {frozenset(e) for e in zip(R, R[1:])}
    p = [J] + list(zs)
    if any(frozenset(e) in edges for e in zip(p, p[1:])):
        return 2
    return 1 if set(zs) & set(R) else 0


def pattern_hits(R, pat):
    head, tail = pat[0] == '^', pat[-1] == '$'
    core = [s for s in pat if s not in ('^', '$')]
    n, L = len(R), len(core)
    for i in range(n - L + 1):
        if R[i:i + L] == core and (not head or i == 0) and (not tail or i + L == n):
            return True
        if R[i:i + L] == core[::-1] and (not head or i + L == n) and (not tail or i == 0):
            return True
    return False


def replay(it, route, raw, tcfg, rules, expect_km=None, extra=None):
    """extra: overnight-wait extra stations (list); None = the itinerary's own flags.night_wait_extra"""
    E, info = [], {}

    def err(code, msg):
        E.append(f'{code}: {msg}')
    fl = it['flags']
    R = list(route['stations'])
    for a, b in zip(R, R[1:]):
        if b not in raw.adj[a]:
            err('R1', f'route stations {a}-{b} not adjacent')
    if len(set(R)) != len(R):
        err('R1', 'route repeats a station')
    if it['direction'] == 'reverse':
        R = R[::-1]
    n = len(R)
    total = raw.km(R)
    if total != round(it['total_km'] * 10) or total != route['total10']:
        err('R1', f"route km {total / 10} != file {it['total_km']} / route file {route['total10'] / 10}")
    scale = fl.get('min_transfer_scale', 1.0)
    ws, we = pm(fl['w_start']), pm(fl['w_end'])
    try:
        xs = NP.extra_stations(fl, extra)
    except ValueError as e:
        err('N1', str(e))
        xs = []
    allnight = (raw.allnight | set(xs)) if fl.get('allnight', True) else raw.allnight
    lx = fl.get('ltdexp') or ('all' if fl.get('allow_ltdexp') else 'no')
    # ---- T1: legs -> calls
    legs = []
    for li, l in enumerate(it['legs']):
        tid, _, off = l['train_id'].partition('@+')
        off = int(off) if off else 0
        day = off // 1440
        r = raw.rec.get(tid)
        if r is None:
            err('T1', f'leg {li}: no record {tid}')
            return E, info
        if off not in (0, 1440):
            err('T1', f'leg {li}: day offset {off} (only 12/31 and 01/01 instances exist)')
        if raw.cancelled(r, day):
            err('T1', f'leg {li}: {tid} is cancelled on day {day}')
        if r['night'] and off:
            err('T1', f'leg {li}: night-file record with a day offset')
        calls, rails, nums, types, recs = None, [], [], [], [tid]
        cur, k0 = r, None
        for k, (sid, a, d) in enumerate(r['stops']):
            if sid == l['from'] and d + off == l['dep_abs']:
                k0 = k
                break
        if k0 is None:
            err('T1', f"leg {li}: {tid} has no call at {l['from']} departing {hm(l['dep_abs'])}")
            return E, info
        calls = [(l['from'], None, l['dep_abs'], cur['railway'])]
        k, done, guard = k0, False, 0
        nums.append(cur['number'])
        types.append(cur['type'])
        while not done and guard < 6:
            st = cur['stops']
            while k + 1 < len(st):
                k += 1
                sid, a, d = st[k]
                calls.append((sid, a + off, d + off, cur['railway']))
                if sid == l['to'] and a + off == l['arr_abs']:
                    done = True
                    break
            if done:
                break
            last = st[-1]
            nxt = [x for x in cur['next'] if x in raw.rec and raw.rec[x]['stops'] and raw.rec[x]['stops'][0][0] == last[0]]
            if len(nxt) != 1:
                break
            if raw.cancelled(raw.rec[nxt[0]], day):
                err('T1', f'leg {li}: linked record {nxt[0]} cancelled')
            cur, k = raw.rec[nxt[0]], 0
            recs.append(nxt[0])
            nums.append(cur['number'])
            types.append(cur['type'])
            if cur['stops'][0][2] + off < calls[-1][1]:
                err('T1', f'leg {li}: linked record {nxt[0]} leaves before the previous one arrives')
            # the junction call: arrival of the previous record, departure of the next one
            calls[-1] = (calls[-1][0], calls[-1][1], cur['stops'][0][2] + off, calls[-1][3])
            guard += 1
        if not done:
            err('T1', f"leg {li}: {tid} does not reach {l['to']} at {hm(l['arr_abs'])}")
            return E, info
        number = '→'.join(dict.fromkeys(nums))
        shown = l['train'].split(' (')[0]
        if shown != number:
            err('T1', f"leg {li}: train number {l['train']!r} != raw {number!r}")
        raw_ltd = any(t == 'JR-East.LimitedExpress' for t in types)
        if l['type'] != types[0].split('.')[-1]:
            err('T1', f"leg {li}: type {l['type']} != raw {types[0]}")
        if l['railway'] != '→'.join(dict.fromkeys(x.split('.')[-1] for x in [calls[0][3]] + [c[3] for c in calls[1:]])) \
                and l['railway'] != '→'.join(dict.fromkeys(raw.rec[x]['railway'].split('.')[-1] for x in recs)):
            err('T1', f"leg {li}: railway {l['railway']} != raw records {[raw.rec[x]['railway'] for x in recs]}")
        if l['dep'] != hm(l['dep_abs']) or l['arr'] != hm(l['arr_abs']):
            err('T1', f'leg {li}: dep/arr text does not match the absolute minutes')
        if l.get('n_stops') is not None and l['n_stops'] != len(calls) - 1:
            err('T1', f"leg {li}: n_stops {l['n_stops']} != {len(calls) - 1} hops between the raw calls")
        for (s1, a1, d1, _), (s2, a2, d2, _) in zip(calls, calls[1:]):
            if a2 < d1:
                err('T1', f'leg {li}: time runs backwards {s1} {d1} -> {s2} {a2}')
        legs.append({'calls': calls, 'ltd': raw_ltd, 'recs': recs, 'rail_in': raw.rec[recs[0]]['railway'],
                     'rail_out': raw.rec[recs[-1]]['railway'], 'number': number, 'name': raw.rec[recs[0]]['name'],
                     'dep': l['dep_abs'], 'arr': l['arr_abs'], 'from': l['from'], 'to': l['to']})
    # ---- T2
    if legs[0]['from'] != R[0] or it['from'] != R[0]:
        err('T2', f"starts at {legs[0]['from']}, route starts at {R[0]}")
    if legs[-1]['to'] != R[-1] or it['to'] != R[-1]:
        err('T2', f"ends at {legs[-1]['to']}, route ends at {R[-1]}")
    if not 240 <= legs[0]['dep'] <= 960:
        err('T2', f"first departure {hm(legs[0]['dep'])} outside 12/31 04:00-16:00")
    if it['start']['abs'] != legs[0]['dep'] or it['end']['abs'] != legs[-1]['arr']:
        err('T2', 'start/end abs do not match the legs')
    if it['duration_min'] != legs[-1]['arr'] - legs[0]['dep']:
        err('T2', 'duration')
    gap = False
    for a, b in zip(legs, legs[1:]):
        if a['to'] != b['from']:
            err('T2', f"legs do not connect: {a['to']} / {b['from']}")
            gap = True
    if gap:                          # a missing leg: the stations ridden cannot be chained into one walk
        return E, info
    # ---- W1: stations ridden
    walk = [legs[0]['from']]
    bounds = [0]                     # walk index where each leg starts; last = end
    call_idx = set([0])              # walk indices where some train calls (boards, alights or stops)
    hop_ends = []                    # per leg: [(walk index a, walk index b, hop is ltd-express)]
    leg_km = []
    for li, g in enumerate(legs):
        hs, k10 = [], 0
        for (s1, _, _, _), (s2, _, _, rw2) in zip(g['calls'], g['calls'][1:]):
            p = raw.hop(s1, s2, rw2)                 # the hop is run by the record that provides the call at s2
            if p is None:
                err('W1', f'leg {li}: hop {s1}->{s2} has no unique shortest path')
                return E, info
            a = len(walk) - 1
            walk += p[1:]
            k10 += raw.km(p)
            hs.append((a, len(walk) - 1))
            call_idx.add(len(walk) - 1)
        bounds.append(len(walk) - 1)
        hop_ends.append(hs)
        leg_km.append(k10)
        if k10 != round(it['legs'][li]['km'] * 10):
            err('K1', f"leg {li}: km {k10 / 10} != file {it['legs'][li]['km']}")
    ridden = raw.km(walk)
    # ---- claimed excursions -> expected walk
    inst = {i['iid']: (i, rule) for rule in rules['rules'] for i in rule['instances']}
    ov = fl.get('tb_overlap', 'forbid')
    mode = fl.get('turnback', 'off')
    pos = {s: i for i, s in enumerate(R)}
    claims = []
    for t in it.get('turnbacks') or []:
        if t['iid'] not in inst:
            err('W1', f"unknown instance {t['iid']}")
            continue
        i, rule = inst[t['iid']]
        if rule['grade'] != 'a' and mode != 'grey':
            err('W1', f"{t['iid']}: grade {rule['grade']} instance used with --turnback {mode}")
        if 'pre_section' in i:
            err('W1', f"{t['iid']}: compound instance")
        if not pattern_hits(R, list(i['pattern'])):
            err('W1', f"{t['iid']}: pattern {i['pattern']} does not occur in the route")
        sec = list(i['section'])
        J = sec[0]
        if J != i['junction'] or J != t['junction'] or J not in pos or pos[J] != t['junction_idx']:
            err('W1', f"{t['iid']}: junction")
            continue
        stop = set(R) if ov == 'forbid' else {R[0], R[-1]} if ov == 'ends' else set()
        for m in range(1, len(sec)):
            if sec[m] in stop:
                sec = sec[:m]
                break
        if t['apex'] not in sec[1:]:
            err('W1', f"{t['iid']}: apex {t['apex']} not in the (cut) section {sec}")
            continue
        m = sec.index(t['apex'])
        claims.append({'iid': t['iid'], 'kind': rule['kind'], 'j': pos[J], 'J': J, 'z': sec[1:m + 1], 't': t})
    if len({c['j'] for c in claims}) != len(claims):
        err('W1', 'two excursions at one junction')
    exp, spans = [], {}
    byj = {c['j']: c for c in claims}
    for i, s in enumerate(R):
        exp.append(s)
        if i in byj:
            c = byj[i]
            jb = len(exp) - 1
            exp += c['z'] + c['z'][-2::-1] + [s]
            spans[c['iid']] = (jb, jb + len(c['z']), len(exp) - 1)
    if walk != exp:
        k = next((i for i, (a, b) in enumerate(zip(walk, exp)) if a != b), min(len(walk), len(exp)))
        err('W1', f'stations ridden differ from route + claimed excursions at walk index {k}: '
                  f'{walk[max(0, k - 3):k + 4]} vs {exp[max(0, k - 3):k + 4]}')
        return E, info
    # ---- K1
    extra = 0
    for c in claims:
        out = raw.km([c['J']] + c['z'])
        extra += 2 * out
        t = c['t']
        if round(t['out_km'] * 10) != out or round(t['extra_km'] * 10) != 2 * out:
            err('K1', f"{c['iid']}: out {out / 10} / extra {2 * out / 10} != file {t['out_km']} / {t['extra_km']}")
    if ridden != total + extra or ridden != sum(leg_km) or round(it.get('ridden_km', it['total_km']) * 10) != ridden:
        err('K1', f"ridden {ridden / 10} vs total+extra {(total + extra) / 10} vs legs {sum(leg_km) / 10} vs file {it.get('ridden_km')}")
    if expect_km is not None and round(expect_km * 10) != ridden:
        err('K1', f'ridden {ridden / 10} != expected {expect_km}')
    # ---- W2, P1, O1
    bset = set(bounds)
    passinfo = []
    maxlv = 0
    for c in claims:
        jb, ap, ja = spans[c['iid']]
        if ap not in bset:
            err('W2', f"{c['iid']}: no change of train at the apex {walk[ap]}")
        lv = level(R, c['J'], c['z'])
        maxlv = max(maxlv, lv)
        if lv != c['t']['overlap_level']:
            err('O1', f"{c['iid']}: overlap level {lv} != file {c['t']['overlap_level']}")
        if lv > CAP[ov]:
            err('O1', f"{c['iid']}: overlap level {lv} exceeds the cap of tb_overlap={ov}")
        li_in = next(i for i in range(len(legs)) if bounds[i] <= jb < bounds[i + 1])
        li_out = next(i for i in range(len(legs)) if bounds[i] < ja <= bounds[i + 1])
        in_pass, out_pass = jb not in call_idx, ja not in call_idx
        d = {'iid': c['iid'], 'kind': c['kind'], 'junction': c['J'], 'apex': walk[ap], 'level': lv,
             'enter': f"{legs[li_in]['number']} {legs[li_in]['name'] or ''} {legs[li_in]['from']} {hm(legs[li_in]['dep'])} -> {legs[li_in]['to']} {hm(legs[li_in]['arr'])}".replace('  ', ' '),
             'enter_passes_J': in_pass,
             'leave': f"{legs[li_out]['number']} {legs[li_out]['name'] or ''} {legs[li_out]['from']} {hm(legs[li_out]['dep'])} -> {legs[li_out]['to']} {hm(legs[li_out]['arr'])}".replace('  ', ' '),
             'leave_passes_J': out_pass}
        passinfo.append(d)
        if c['kind'] == 'pass' and not (in_pass or out_pass):
            err('P1', f"{c['iid']}: both the entering and the leaving train call at {c['J']}")
    if maxlv != it.get('max_overlap_level', 0):
        err('O1', f"max overlap level {maxlv} != file {it.get('max_overlap_level')}")
    # ---- Q1
    req = fl.get('tb_require') or []
    rode = sorted(f"{c['iid']}@{c['z'][-1]}" for c in claims)
    if req:
        want = sorted(x if '@' in x else x + '@' + inst[x][0]['section'][-1] for x in req)
        if want != rode:
            err('Q1', f'required {want} but rode {rode}')
    # ---- L1
    inside = set()
    for jb, ap, ja in spans.values():
        inside |= set(range(jb + 1, ja))
    n_ltd, ltd_list = 0, []
    for li, g in enumerate(legs):
        if bool(it['legs'][li].get('ltdexp')) != g['ltd']:
            err('L1', f"leg {li}: ltdexp flag {it['legs'][li].get('ltdexp')} != raw type")
        if not g['ltd']:
            continue
        n_ltd += 1
        ltd_list.append(f"{g['number']} {g['name'] or ''} {g['from']} {hm(g['dep'])} -> {g['to']} {hm(g['arr'])}")
        if lx == 'no':
            err('L1', f"leg {li}: limited express {g['number']} with ltdexp=no")
        elif lx == 'tb':
            for a, b in hop_ends[li]:
                if a not in inside and b not in inside:
                    err('L1', f"leg {li}: limited-express hop {walk[a]}->{walk[b]} does not touch a turn-back section")
    if n_ltd != (it.get('ltdexp_legs') or 0):
        err('L1', f"ltdexp_legs {it.get('ltdexp_legs')} != {n_ltd}")
    # ---- X1, N1
    waits = []
    for li, (a, b) in enumerate(zip(legs, legs[1:])):
        w = b['dep'] - a['arr']
        need = min_transfer(tcfg, scale, a['to'], a['rail_out'], b['rail_in'])
        if w < need:
            err('X1', f"transfer at {a['to']} {hm(a['arr'])} -> {hm(b['dep'])}: {w} min < {need}")
        t = it['transfers'][li]
        if t['sid'] != a['to'] or t['wait_min'] != w or t['min_required'] != need or t['buffer_min'] != w - need:
            err('X1', f"transfer {li} at {a['to']}: file wait/min {t['wait_min']}/{t['min_required']} != {w}/{need}")
        if a['arr'] < we and b['dep'] > ws and a['to'] not in allnight:
            err('N1', f"wait at {a['to']} {hm(a['arr'])}-{hm(b['dep'])} intersects the overnight window; not an all-night station")
        waits.append((w - need, a['to'], w, need))
    if it.get('min_buffer_min') is not None and waits and min(x[0] for x in waits) != it['min_buffer_min']:
        err('X1', f"min buffer {min(x[0] for x in waits)} != file {it['min_buffer_min']}")
    night = [(a['to'], a['arr'], b['dep']) for a, b in zip(legs, legs[1:]) if a['arr'] < we and b['dep'] > ws]
    info.update(route_km=total / 10, ridden_km=ridden / 10, extra_km=extra / 10, n_legs=len(legs), rode=rode,
                excursions=passinfo, ltd=ltd_list, start=hm(legs[0]['dep']), end=hm(legs[-1]['arr']),
                arrives_after_midnight=legs[-1]['arr'] > 2880,
                min_buffer=min(x[0] for x in waits) if waits else None,
                tight=[f'{s} wait {w} (min {nd})' for bf, s, w, nd in waits if bf == 0],
                overnight_waits=[f'{s} {hm(a)}-{hm(b)} ({"extra (policy)" if s in xs else "all-night" if s in allnight else "NOT all-night"})'
                                 for s, a, b in night],
                max_level=maxlv, legs=[{'number': g['number'], 'name': g['name'], 'from': g['from'], 'to': g['to'],
                                        'dep': hm(g['dep']), 'arr': hm(g['arr']), 'ltd': g['ltd'],
                                        'rail': g['rail_in'].split('.')[-1], 'km': k / 10,
                                        'calls': [c[0] for c in g['calls']]}
                                       for g, k in zip(legs, leg_km)], walk=walk, spans=spans)
    return E, info


def plans_of(doc):
    if 'legs' in doc:
        return [doc]
    if 'plans' in doc:
        return [dict(p, flags=doc.get('flags', p.get('flags'))) for p in doc['plans']]
    raise SystemExit('not an itinerary / plans file')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('files', nargs='+')
    ap.add_argument('--route', required=True)
    ap.add_argument('--expect-km', type=float)
    ap.add_argument('--show', action='store_true')
    ap.add_argument('--json')
    ap.add_argument('--transfers', help='transfer table file (overrides the flags of the itinerary)')
    ap.add_argument('--night-extra-stations', help=NP.HELP)
    args = ap.parse_args()
    xo = NP.parse_override(args.night_extra_stations)
    route = json.load(open(args.route, encoding='utf-8'))
    tcfgs = {}
    rules = json.load(open(os.path.join(ROOT, 'data/turnback_rules.json'), encoding='utf-8'))
    raws, bad, out = {}, 0, []
    for f in args.files:
        doc = json.load(open(f, encoding='utf-8'))
        for it in plans_of(doc):
            nf = it['flags'].get('allnight_file') if it['flags'].get('allnight') else None
            if nf not in raws:
                raws[nf] = Raw(os.path.join(ROOT, nf) if nf else None)
            tp = args.transfers or it['flags'].get('transfers') or 'data/transfer_times.json'
            if tp not in tcfgs:
                tcfgs[tp] = json.load(open(os.path.join(ROOT, tp), encoding='utf-8'))
            E, info = replay(it, route, raws[nf], tcfgs[tp], rules, args.expect_km, xo)
            bad += bool(E)
            tag = f"{os.path.basename(f)} {it['start']['time'] if 'start' in it else ''}"
            print(f"{'FAIL' if E else 'ok  '} {tag}: {info.get('start')} -> {info.get('end')}, route {info.get('route_km')} km, "
                  f"ridden {info.get('ridden_km')} km, {info.get('n_legs')} legs, rode {info.get('rode')}, "
                  f"max overlap O{info.get('max_level')}, min buffer {info.get('min_buffer')}")
            for e in E:
                print('     ', e)
            if args.show and info:
                for x in info['excursions']:
                    print(f"      {x['iid']} ({x['kind']}, O{x['level']}) {x['junction']}⇄{x['apex']}: enters on {x['enter']}"
                          f" [{'passes' if x['enter_passes_J'] else 'calls at'} {x['junction']}]; leaves on {x['leave']}"
                          f" [{'passes' if x['leave_passes_J'] else 'calls at'} {x['junction']}]")
                for x in info['ltd']:
                    print('      limited express:', x)
                print('      overnight waits:', '; '.join(info['overnight_waits']) or '-')
                print('      zero-buffer transfers:', '; '.join(info['tight']) or '-')
            out.append({'file': f, 'errors': E, 'info': {k: v for k, v in info.items() if k not in ('walk',)}})
    if args.json:
        json.dump(out, open(args.json, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f'{len(out)} itineraries, {bad} with violations')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
