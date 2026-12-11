#!/usr/bin/env python3
"""Replay of the claim-replication itineraries against the RAW timetable, with the transfer table of the hypothesis.

Imports nothing from src/ and nothing of the reference search: only the raw-data reader `Raw` (parquet tt_trains /
tt_stops / tokyo_segments + the night file, read directly), `min_transfer` and `pattern_hits` of
tests/verify/sweep_tb_replay.py.  Input = a plans file written by `claim_plans.py` (legs: from, to, dep_abs, arr_abs,
train_id only are trusted; number / type / railway / calls are re-read from the raw records).

Checks per itinerary:
  T1 every leg is a real train of its service day: record id (+ '@+1440' = 01/01 instance; linked next records with
     the same junction station), calls at 'from' / 'to' at exactly the stated minutes, not cancelled on that day
  T2 legs connect in space and time; starts at R[0], ends at R[-1]
  W1 the stations really ridden (every hop expanded: unique shortest path, or the VIA / VIA_RAILWAY table) equal the route with the
     claimed excursions inserted (J, z1..apex, ..z1, J); the instance's pattern occurs in the route
  W2 the turn at every apex is a change of train
  P1 kind 'pass' (第160条の4): the train entering the section or the train leaving it runs through J without a call
  L1 limited expresses: none unless the hypothesis allows them
  X1 every change of train waits >= the minimum of the hypothesis' transfer model ('u<N>' = N minutes everywhere,
     'ours<N>' = data/transfer_times.json with default N, 'oursx<F>' = that table x F rounded up, ',<station>=<M>');
     also reported: the project's researched minimum (ours4)
  N1 overnight rule: a wait intersecting 01:15-04:15 on 01/01 is at an all-night station of the night file (plan
     overnight 'std+<station>': that station added; 'free': not checked, the waits are only listed).  The
     overnight-wait extra stations of the checked file are added too: the plan's own 'night_wait_extra', else the
     file's flags.night_wait_extra (absent = none; each must be listed in data/night_wait_extra.json, read by
     tests/night_policy.py); --night-extra-stations LIST|none overrides them (negative controls)

Usage (project root):  .venv/bin/python -I tests/verify/claim_replay.py PLANS.json [--show] [--json OUT]
       [--night-extra-stations LIST|none]
"""
import argparse, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
from sweep_tb_replay import Raw, min_transfer, pattern_hits  # noqa: E402  raw readers only (no src/ import)
import night_policy as NP  # noqa: E402  (tests/night_policy.py; sweep_tb_replay put tests/ on sys.path)

OURS = json.load(open(os.path.join(ROOT, 'data/transfer_times.json'), encoding='utf-8'))
NIGHT = os.path.join(ROOT, 'data/allnight_official.json')
WS, WE = 25 * 60 + 15, 28 * 60 + 15


def hm(m):
    d, r = divmod(m, 1440)
    return f"{['12/31', '01/01', '01/02'][d]} {r // 60:02d}:{r % 60:02d}"


def tcfg_of(spec):
    """-> (table, scale): 'u<N>' | 'ours<N>' | 'oursx<F>' (+ ',<station>=<M>' for stations without pair entries)
    | 'file:<table.json>'"""
    parts = spec.split(',')
    base, scale = parts[0], 1.0
    if base.startswith('file:'):                       # an explicit table file (project-relative path)
        return json.load(open(os.path.join(ROOT, base[5:]), encoding='utf-8')), 1.0
    if base.startswith('u'):
        cfg = {'default': int(base[1:]), 'stations': {}, 'pairs': []}
    elif base.startswith('oursx'):
        cfg, scale = dict(OURS), float(base[5:])
    elif base.startswith('ours'):
        cfg = dict(OURS, default=int(base[4:] or 4))
    else:
        raise SystemExit(f'transfers spec {spec!r}')
    cfg['stations'] = dict(cfg.get('stations', {}))
    for p in parts[1:]:
        k, _, v = p.rpartition('=')
        if ':' in k or k.endswith('>') or scale != 1.0 or any(q['sid'] == k for q in cfg.get('pairs', [])):
            raise SystemExit(f'replay does not support the override {p!r}')
        cfg['stations'][k] = int(v)
    return cfg, scale


def allnight_of(plan, raw, extra=()):
    """all-night set of the plan's overnight spec: std | std+<station>.. | std+ome | free (None = no rule);
    extra = the overnight-wait extra stations of the checked file (added to every non-free spec)"""
    base = plan.get('overnight', 'std').split('@')[0]
    if '@' in plan.get('overnight', ''):
        raise SystemExit('replay supports only the standard window')
    parts = base.split('+')
    if parts[0] == 'free':
        return None
    A = set(raw.allnight) | (set(extra) if raw.allnight else set())
    for x in parts[1:]:
        if x == 'ome':
            A |= set(json.load(open(NIGHT, encoding='utf-8')).get('allnight_stations_outside_announced', []))
        else:
            A.add(x)
    return A


def replay(plan, raw, rules, flags=None, override=None):
    """flags = the file's flags block (for night_wait_extra); override = --night-extra-stations list or None"""
    E, info = [], {}

    def err(code, msg):
        E.append(f'{code}: {msg}')
    fl = dict(flags or {})
    if 'night_wait_extra' in plan:
        fl['night_wait_extra'] = plan['night_wait_extra']
    try:
        xs = NP.extra_stations(fl, override)
    except ValueError as e:
        err('N1', str(e))
        xs = []
    route = json.load(open(os.path.join(ROOT, plan['route']), encoding='utf-8'))
    R = list(route['stations'])
    for a, b in zip(R, R[1:]):
        if b not in raw.adj[a]:
            err('R1', f'route stations {a}-{b} not adjacent')
    if plan['dir'] == 'rev':
        R = R[::-1]
    total = raw.km(R)
    if total != route['total10']:
        err('R1', f'route km {total / 10} != route file {route["total10"] / 10}')
    tcfg, tscale = tcfg_of(plan['transfers'])
    A_plan = allnight_of(plan, raw, xs)
    info['night_wait_extra'] = xs
    lx = plan.get('ltdexp', 'no')
    # ---- T1
    legs = []
    for li, l in enumerate(plan['legs']):
        tid, _, off = l['train_id'].partition('@+')
        off = int(off) if off else 0
        day = off // 1440
        r = raw.rec.get(tid)
        if r is None:
            err('T1', f'leg {li}: no raw record {tid}')
            return E, info
        if raw.cancelled(r, day):
            err('T1', f'leg {li}: {tid} is cancelled on day {day}')
        if r['night'] and off:
            err('T1', f'leg {li}: night-file record with a day offset')
        if off not in (0, 1440):
            err('T1', f'leg {li}: day offset {off} (only 12/31 and 01/01 instances exist)')
        k0 = next((k for k, (sid, a, d) in enumerate(r['stops']) if sid == l['from'] and d + off == l['dep_abs']), None)
        if k0 is None:
            err('T1', f"leg {li}: {tid} has no call at {l['from']} departing {hm(l['dep_abs'])}")
            return E, info
        cur, k, done, guard = r, k0, False, 0
        calls = [(l['from'], None, l['dep_abs'], cur['railway'])]
        recs, nums, types = [tid], [cur['number']], [cur['type']]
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
            calls[-1] = (calls[-1][0], calls[-1][1], cur['stops'][0][2] + off, calls[-1][3])
            guard += 1
        if not done:
            err('T1', f"leg {li}: {tid} does not reach {l['to']} at {hm(l['arr_abs'])}")
            return E, info
        for (s1, a1, d1, _), (s2, a2, d2, _) in zip(calls, calls[1:]):
            if a2 < d1:
                err('T1', f'leg {li}: time runs backwards {s1} {d1} -> {s2} {a2}')
        legs.append({'calls': calls, 'ltd': any('LimitedExpress' in t for t in types), 'recs': recs,
                     'rail_in': raw.rec[recs[0]]['railway'], 'rail_out': raw.rec[recs[-1]]['railway'],
                     'number': '→'.join(dict.fromkeys(nums)), 'type': types[0].split('.')[-1],
                     'name': raw.rec[recs[0]]['name'], 'night_record': raw.rec[recs[0]]['night'],
                     'dep': l['dep_abs'], 'arr': l['arr_abs'], 'from': l['from'], 'to': l['to'], 'day': day})
    # ---- T2
    if legs[0]['from'] != R[0]:
        err('T2', f"starts at {legs[0]['from']}, route starts at {R[0]}")
    if legs[-1]['to'] != R[-1]:
        err('T2', f"ends at {legs[-1]['to']}, route ends at {R[-1]}")
    for a, b in zip(legs, legs[1:]):
        if a['to'] != b['from']:
            err('T2', f"legs do not connect: {a['to']} / {b['from']}")
        if b['dep'] < a['arr']:
            err('T2', f"leg leaves {b['from']} {hm(b['dep'])} before the previous one arrives {hm(a['arr'])}")
    # ---- W1
    walk, bounds, call_idx, leg_km = [legs[0]['from']], [0], {0}, []
    for li, g in enumerate(legs):
        k10 = 0
        for (s1, _, _, _), (s2, _, _, rw2) in zip(g['calls'], g['calls'][1:]):
            p = raw.hop(s1, s2, rw2)          # railway-specific path (HOP_VIA_RAILWAY) of the record that provides the call at s2
            if p is None:
                err('W1', f'leg {li}: hop {s1}->{s2} has no unique shortest path')
                return E, info
            walk += p[1:]
            k10 += raw.km(p)
            call_idx.add(len(walk) - 1)
        bounds.append(len(walk) - 1)
        leg_km.append(k10)
    inst = {i['iid']: (i, rule) for rule in rules['rules'] for i in rule['instances']}
    pos = {s: i for i, s in enumerate(R)}
    claims = []
    for x in plan.get('excursions') or []:
        i, rule = inst[x['iid']]
        if rule['grade'] != 'a':
            err('W1', f"{x['iid']}: grade {rule['grade']}")
        if not pattern_hits(R, list(i['pattern'])):
            err('W1', f"{x['iid']}: pattern {i['pattern']} does not occur in the route")
        sec = list(i['section'])
        for m in range(1, len(sec)):
            if sec[m] in (R[0], R[-1]):          # overlap policy 'ends'
                sec = sec[:m]
                break
        if x['apex'] not in sec[1:]:
            err('W1', f"{x['iid']}: apex {x['apex']} not in the section {sec}")
            continue
        m = sec.index(x['apex'])
        claims.append({'iid': x['iid'], 'kind': rule['kind'], 'article': rule.get('article'), 'j': pos[sec[0]],
                       'J': sec[0], 'z': sec[1:m + 1]})
    exp, spans = [], {}
    byj = {c['j']: c for c in claims}
    if len(byj) != len(claims):
        err('W1', 'two excursions at one junction')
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
    ridden = raw.km(walk)
    extra = sum(2 * raw.km([c['J']] + c['z']) for c in claims)
    if ridden != total + extra or ridden != sum(leg_km):
        err('K1', f'ridden {ridden / 10} vs total+extra {(total + extra) / 10} vs legs {sum(leg_km) / 10}')
    # ---- W2, P1
    bset = set(bounds)
    exc_info = []
    for c in claims:
        jb, ap, ja = spans[c['iid']]
        if ap not in bset:
            err('W2', f"{c['iid']}: no change of train at the apex {walk[ap]}")
        li_in = next(i for i in range(len(legs)) if bounds[i] <= jb < bounds[i + 1])
        li_out = next(i for i in range(len(legs)) if bounds[i] < ja <= bounds[i + 1])
        li_apex_in = next(i for i in range(len(legs)) if bounds[i] < ap <= bounds[i + 1])
        li_apex_out = next(i for i in range(len(legs)) if bounds[i] <= ap < bounds[i + 1])
        in_pass, out_pass = jb not in call_idx, ja not in call_idx
        if c['kind'] == 'pass' and not (in_pass or out_pass):
            err('P1', f"{c['iid']}: both the entering and the leaving train call at {c['J']}")

        def leg_s(i):
            g = legs[i]
            return f"{g['number']} {g['from']} {hm(g['dep'])} -> {g['to']} {hm(g['arr'])}"
        exc_info.append({'iid': c['iid'], 'article': c['article'], 'kind': c['kind'], 'junction': c['J'],
                         'apex': walk[ap], 'extra_km': 2 * raw.km([c['J']] + c['z']) / 10,
                         'out_leg': leg_s(li_apex_in), 'back_leg': leg_s(li_apex_out),
                         'enter_leg': leg_s(li_in), 'enter_passes_J': in_pass, 'enter_boards_at_J': bounds[li_in] == jb,
                         'leave_leg': leg_s(li_out), 'leave_passes_J': out_pass,
                         'leave_alights_at_J': bounds[li_out + 1] == ja,
                         'turn_wait_min': legs[li_apex_out]['dep'] - legs[li_apex_in]['arr']})
    # ---- L1
    for li, g in enumerate(legs):
        if g['ltd'] and lx == 'no':
            err('L1', f"leg {li}: limited express {g['number']} with ltdexp=no")
    # ---- X1, N1
    changes, night = [], []
    for li, (a, b) in enumerate(zip(legs, legs[1:])):
        w = b['dep'] - a['arr']
        need = min_transfer(tcfg, tscale, a['to'], a['rail_out'], b['rail_in'])
        ours = min_transfer(OURS, 1.0, a['to'], a['rail_out'], b['rail_in'])
        if w < need:
            err('X1', f"transfer at {a['to']} {hm(a['arr'])} -> {hm(b['dep'])}: {w} min < {need}")
        over = a['arr'] < WE and b['dep'] > WS
        if over:
            night.append({'station': a['to'], 'arr': hm(a['arr']), 'dep': hm(b['dep']),
                          'allnight': a['to'] in raw.allnight, 'night_extra': a['to'] in xs})
            if A_plan is not None and a['to'] not in A_plan:
                err('N1', f"wait at {a['to']} {hm(a['arr'])}-{hm(b['dep'])} intersects the overnight window; "
                          f"not an all-night station")
        changes.append({'station': a['to'], 'from_rail': a['rail_out'].split('.')[-1],
                        'to_rail': b['rail_in'].split('.')[-1], 'arr': hm(a['arr']), 'dep': hm(b['dep']), 'wait': w,
                        'min_model': need, 'min_ours': ours, 'overnight': over,
                        'from_train': a['number'], 'to_train': b['number']})
    info.update(start=hm(legs[0]['dep']), end=hm(legs[-1]['arr']), route_km=total / 10, ridden_km=ridden / 10,
                n_legs=len(legs), excursions=exc_info, overnight=night, changes=changes,
                n_below_ours=sum(1 for c in changes if c['wait'] < c['min_ours']),
                n_night_records=sum(1 for g in legs if g['night_record']),
                legs=[{'number': g['number'], 'type': g['type'], 'name': g['name'],
                       'rail': '→'.join(dict.fromkeys(c[3].split('.')[-1] for c in g['calls'])),
                       'from': g['from'], 'to': g['to'], 'dep': hm(g['dep']), 'arr': hm(g['arr']), 'km': k / 10,
                       'records': g['recs'], 'service_day': '12/31' if g['day'] == 0 else '01/01',
                       'night_file': g['night_record'], 'ltd': g['ltd'],
                       'calls': [f"{c[0]} {hm(c[2])[-5:] if i == 0 else hm(c[1])[-5:]}" for i, c in enumerate(g['calls'])]}
                      for g, k in zip(legs, leg_km)])
    if plan.get('first_dep_abs') is not None and plan['first_dep_abs'] != legs[0]['dep']:
        err('T2', 'first departure differs from the plan header')
    if plan.get('arrival_abs') is not None and plan['arrival_abs'] != legs[-1]['arr']:
        err('T2', 'arrival differs from the plan header')
    return E, info


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('files', nargs='+')
    ap.add_argument('--show', action='store_true')
    ap.add_argument('--calls', action='store_true', help='with --show: every call of every leg')
    ap.add_argument('--json')
    ap.add_argument('--night-extra-stations', help=NP.HELP)
    args = ap.parse_args()
    xo = NP.parse_override(args.night_extra_stations)
    rules = json.load(open(os.path.join(ROOT, 'data/turnback_rules.json'), encoding='utf-8'))
    raws, out, bad = {}, [], 0
    for f in args.files:
        doc = json.load(open(f, encoding='utf-8'))
        for plan in doc['plans']:
            nf = NIGHT if plan.get('night_file', True) else None
            if nf not in raws:
                raws[nf] = Raw(nf)
            E, info = replay(plan, raws[nf], rules, doc.get('flags'), xo)
            bad += bool(E)
            print(f"{'FAIL' if E else 'ok  '} {plan['label']}: {info.get('start')} -> {info.get('end')}, route "
                  f"{info.get('route_km')} km, ridden {info.get('ridden_km')} km, {info.get('n_legs')} legs, model "
                  f"{plan['transfers']}; changes below the project's researched minimum: {info.get('n_below_ours')}"
                  f"/{len(info.get('changes', []))}; night-file trains: {info.get('n_night_records')}")
            for e in E:
                print('      ', e)
            if args.show and info:
                for x in info['excursions']:
                    print(f"      turn-back {x['iid']} ({x['kind']}) {x['junction']}⇄{x['apex']} +{x['extra_km']} km: "
                          f"out {x['out_leg']}; turn {x['turn_wait_min']} min; back {x['back_leg']}; entering train "
                          f"{'passes' if x['enter_passes_J'] else 'calls at'} {x['junction']}, leaving train "
                          f"{'passes' if x['leave_passes_J'] else 'calls at'} {x['junction']}")
                print('      overnight: ' + ('; '.join(f"{n['station']} {n['arr']} - {n['dep']} "
                                                       f"({'all-night' if n['allnight'] else 'extra (policy)' if n.get('night_extra') else 'NOT all-night'})"
                                                       for n in info['overnight']) or 'no wait inside 01:15-04:15'))
                for g in info['legs']:
                    print(f"      {g['dep']} {g['from']} -> {g['arr']} {g['to']}  {g['number']} {g['type']} [{g['rail']}]"
                          f" {g['km']} km{' (night file)' if g['night_file'] else ''}")
                    if args.calls:
                        print('            ' + ' '.join(g['calls']))
                for c in info['changes']:
                    flag = '  << below researched minimum' if c['wait'] < c['min_ours'] else ''
                    print(f"      change {c['station']} {c['from_rail']}→{c['to_rail']} {c['arr'][-5:]}→{c['dep'][-5:]} "
                          f"wait {c['wait']} (model {c['min_model']}, researched {c['min_ours']}){flag}")
            out.append({'file': f, 'label': plan['label'], 'errors': E, 'info': info})
    if args.json:
        with open(args.json, 'w', encoding='utf-8') as fo:
            json.dump(out, fo, ensure_ascii=False, indent=1)
    print(f'{len(out)} itineraries, {bad} with violations')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
