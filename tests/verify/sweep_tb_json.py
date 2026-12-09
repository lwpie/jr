#!/usr/bin/env python3
"""Verifier: internal consistency of out/turnback.json and out/turnback_summary.md with the itinerary files, the S4
work files and the verifier's own results (tests/verify/work/tbs/{bnb,deps}.json, replay of the plan files).
Run after sweep_tb_bnb.py and sweep_tb_deps.py:  .venv/bin/python -I tests/verify/sweep_tb_json.py
"""
import json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
W = os.path.join(ROOT, 'tests/verify/work/tbs')
OKS, BAD = [], []


def check(name, cond, detail=''):
    (OKS if cond else BAD).append(name)
    print(('  ok   ' if cond else '  FAIL ') + name + (f'  [{detail}]' if detail and not cond else ''))


def jl(p):
    return json.load(open(os.path.join(ROOT, p), encoding='utf-8'))


def main():
    J = jl('out/turnback.json')
    MD = open(os.path.join(ROOT, 'out/turnback_summary.md'), encoding='utf-8').read()
    bnb = jl('tests/verify/work/tbs/bnb.json')['result']
    deps = jl('tests/verify/work/tbs/deps.json')['result']
    import duckdb
    c = duckdb.connect()
    adj = {}
    for a, b, km in c.execute(f"select a, b, km from '{ROOT}/data/parquet/tokyo_segments.parquet'").fetchall():
        adj[(a, b)] = adj[(b, a)] = int(round(km * 10))
    rules = jl('data/turnback_rules.json')
    # ---- meta
    check('meta: rule table version 2026-12-08-v3, headline cfg a-ends-no',
          J['meta']['rule_table']['version'] == rules['version'] == '2026-12-08-v3' and J['meta']['headline_cfg'] == 'a-ends-no')
    check('meta.configs: exactly one headline cfg, a-ends-no',
          [x['name'] for x in J['meta']['configs'] if x['headline']] == ['a-ends-no'])
    # ---- rules block
    bad = []
    inst = {i['iid']: (i, r) for r in rules['rules'] for i in r['instances']}
    n_inst = 0
    for r in J['rules']:
        for i in r['instances']:
            n_inst += 1
            src, rule = inst[i['iid']]
            km = sum(adj[(a, b)] for a, b in zip(src['section'], src['section'][1:]))
            if i['section'] != src['section'] or i['junction'] != src['junction'] or i['pattern'] != src['pattern'] \
                    or round(i['round_trip_km'] * 10) != 2 * km or i['compound'] != ('pre_section' in src) \
                    or r['kind'] != rule['kind'] or r['grade'] != rule['grade']:
                bad.append(i['iid'])
    check(f'rules block: {n_inst} instances == rule table (pattern, junction, section, kind, grade), round_trip_km = 2 x section',
          not bad and n_inst == len(inst), bad[:5])
    # used_by flags against the table
    used = {}
    for cfg, tbs in c.execute(f"select cfg, rep_turnbacks from '{ROOT}/data/parquet/feasibility_tb.parquet' where feasible and len(rep_turnbacks) > 0").fetchall():
        for t in tbs:
            used.setdefault(t.split('@')[0], set()).add(cfg)
    for cfg in ('a-forbid-no', 'a-ends-no', 'a-allow-no', 'a-ends-tb', 'a-allow-tb'):
        for x in jl(f'data/work/turnback_sweep/ridden_{cfg}.json')['evaluated']:
            if x['feasible']:
                for t in x['require']:
                    used.setdefault(t.split('@')[0], set()).add(cfg)
    bad = [i['iid'] for r in J['rules'] for i in r['instances'] if sorted(used.get(i['iid'], ())) != i['used_by_feasible_plan_in']]
    check('rules block: used_by_feasible_plan_in = representative sweep plans (7 cfgs) + feasible S4 candidates (5 cfgs)', not bad, bad[:5])
    grey_head = [i['iid'] for r in J['rules'] if r['grade'] == 'grey' for i in r['instances'] if i['used_by_headline'] or i['used_by_optimum_in']]
    check('rules block: no grey instance is flagged as used by a headline / optimum', not grey_head, grey_head)
    # ---- ridden
    print('== ridden (S4)')
    for cfg, r in J['ridden'].items():
        b = bnb[cfg]
        w = jl(f'data/work/turnback_sweep/ridden_{cfg}.json')
        check(f'{cfg}: JSON optimum {r["optimum_km"]} / by midnight {r["optimum_by_midnight_km"]} == work file == own B&B '
              f'{b["v_star_km"]} / {b["v_star_by_midnight_km"]}',
              r['optimum_km'] == w['optimum_km'] == b['v_star_km'] and r['optimum_by_midnight_km'] == w['optimum_by_midnight_km'] == b['v_star_by_midnight_km'])
        check(f'{cfg}: optimiser bound {r["optimiser_bound_km"]} >= optimum; candidates above the optimum {r["proof"]["n_candidates_gt_optimum"]} '
              f'== own {b["n_above"]}, all refuted by the reference',
              r['optimiser_bound_km'] >= r['optimum_km'] and r['proof']['n_candidates_gt_optimum'] == b['n_above'] == b['n_above_refuted_by_reference']
              and r['proof']['all_above_optimum_refuted'])
        mine = sorted((tuple(x['pair']), tuple(x['labels'])) for x in b['optimal'])
        theirs = sorted(((x['a'], x['b']), tuple(sorted(x['require']))) for x in r['optimal'])
        check(f'{cfg}: optimal candidate(s) == own ({[x[1] for x in mine]})', mine == theirs, theirs)
        pod = [(p['ridden_km'], len(p['feasible']), p['n_evaluated_at_value']) for p in r['podium']]
        check(f'{cfg}: podium == own', pod == [(p['ridden_km'], p['n_feasible'], p['n_candidates']) for p in b['podium']], pod)
        row = next((l for l in MD.split('\n') if l.startswith(f'| {cfg} | {r["optimiser_bound_km"]} | {r["optimum_km"]} | {r["optimum_by_midnight_km"]} | ')), None)
        check(f'{cfg}: md S4 row (bound, optimum, by midnight, n above)', row is not None and f'| {b["n_above"]} (True) |' in row)
        pl = f"**{cfg}** podium: " + '; '.join(f"{p['ridden_km']} km ({p['n_feasible']} feasible of {p['n_candidates']} at this value)" for p in b['podium'])
        check(f'{cfg}: md podium line', pl in MD)
        if 'best' in r:
            bb = r['best']
            it = jl(bb['itinerary_file'])
            pv = bb['plan']
            same = (len(pv['legs']) == len(it['legs']) and all(a['train_id'] == x['train_id'] and a['dep_abs'] == x['dep_abs']
                                                               and a['arr_abs'] == x['arr_abs'] and a['from'] == x['from'] and a['to'] == x['to']
                                                               for a, x in zip(pv['legs'], it['legs']))
                    and pv['ridden_km'] == it['ridden_km'] == r['optimum_km'] and pv['dep_abs'] == it['start']['abs']
                    and pv['arr_abs'] == it['end']['abs'] and it['flags']['tb_require'] == sorted(bb['turnbacks_required'])
                    or False)
            check(f'{cfg}: JSON best.plan == itinerary file {os.path.basename(bb["itinerary_file"])} (legs, times, ridden km, required set)', same)
            for k in bb['departures']:
                d = deps[f'ridden {cfg} {k}']
                dv = bb['departures'][k]
                arr = sorted({x['arr'] for x in dv['departures']})
                line = (f"  - {k} ({dv['from']} → {dv['to']}): {dv['n_feasible_departures']} feasible first departures "
                        f"{dv['departures'][0]['dep'][6:]}–{dv['departures'][-1]['dep'][6:]}, arrivals {', '.join(arr)}; arriving by 24:00: {dv['n_arriving_by_midnight']}")
                check(f'{cfg} {k}: departures in JSON / md == reference ({d["n_feasible_first_departures_reference"]} feasible first departures, '
                      f'arrivals {d["arrivals"]})',
                      dv['n_feasible_departures'] == d['n_feasible_first_departures_reference'] and arr == d['arrivals']
                      and dv['n_arriving_by_midnight'] == d['n_by_midnight'] and line in MD)
    # ---- community
    print('== community / example')
    cm = J['community']
    it = jl(cm['itinerary_file'])
    check('community: 1049.6 km, feasible, plan == itinerary file, max overlap O2, one limited-express leg',
          cm['ridden_km'] == 1049.6 == it['ridden_km'] and cm['feasible'] and it['max_overlap_level'] == 2 and it['ltdexp_legs'] == 1
          and [l['train_id'] for l in cm['plan']['legs']] == [l['train_id'] for l in it['legs']])
    for k in ('fwd', 'rev'):
        d = deps[f'community {k}']
        check(f'community {k}: {cm["dirs"][k]["n_feasible_departures"]} departures, earliest arrival {cm["dirs"][k]["earliest_arr"]} == reference',
              cm['dirs'][k]['n_feasible_departures'] == d['n_feasible_first_departures_reference'] and cm['dirs'][k]['earliest_arr'] == d['arrivals'][0])
    s = (f"Community route (mf001 + 160-2-1@東京, 160-4-kanda@東京) under a-ends-tb: 1049.6 km, feasible True fwd: "
         f"{deps['community fwd']['n_feasible_first_departures_reference']} departures, earliest arrival {deps['community fwd']['arrivals'][0]}; "
         f"rev: {deps['community rev']['n_feasible_first_departures_reference']} departures, earliest arrival {deps['community rev']['arrivals'][0]}")
    check('community: md sentence', s in MD)
    ex = J['example']
    it = jl(ex['itinerary_file'])
    check('example: ld1040_1 under the headline cfg, plan == itinerary file, legs_around_turnback is a slice of the plan',
          ex['cfg'] == 'a-ends-no' and ex['route_id'] == 'ld1040_1' and ex['ridden_km'] == it['ridden_km']
          and [l['train_id'] for l in ex['plan']['legs']] == [l['train_id'] for l in it['legs']]
          and ex['legs_around_turnback'] == ex['plan']['legs'][ex['legs_window'][0]:ex['legs_window'][1]])
    row = c.execute(f"select essential_turnbacks, feasible, off_feasible from '{ROOT}/data/parquet/feasibility_tb.parquet' where route_id='ld1040_1' and cfg='a-ends-no' and direction=?", [ex['direction']]).fetchone()
    check('example: essential turn-backs == table row; focus 160-2-7b-c@横浜 is ridden in the plan',
          row[0] == ex['essential_turnbacks'] and row[1] and not row[2] and ex['focus_turnback'] in [f"{t['iid']}@{t['apex']}" for t in it['turnbacks']])
    # ---- validation block
    v = J['validation']
    check('validation block: 4 itineraries, 4 pass; files exist', v['n'] == 4 and v['pass'] == 4 and v['fail'] == 0
          and all(os.path.exists(os.path.join(ROOT, x['file'])) for x in v['results']))
    files = sorted(f for f in os.listdir(os.path.join(ROOT, 'out/itineraries/turnback')) if f.endswith('.json'))
    check('out/itineraries/turnback/*.json == the 4 validated files', files == sorted(os.path.basename(x['file']) for x in v['results']), files)
    # ---- champion comparison
    for k in ('fwd', 'rev'):
        d = deps[f'champion {k}']
        x = J['champion_comparison'][k]
        s = (f"- **{k}**: {d['boarding_departures']} boarding departures 04:00–16:00 tried one by one (first train fixed): feasible off "
             f"{d['feasible_off']}, with turn-backs {d['feasible_tb']}; earlier arrival with turn-backs: {d['earlier']}.")
        check(f'champion {k}: md sentence == reference numbers', s in MD and x['n_earlier'] == d['earlier'] == 0)
    json.dump({'n_ok': len(OKS), 'failed': BAD}, open(os.path.join(W, 'json_check.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f'\n{len(OKS)} checks ok, {len(BAD)} failed')
    return 1 if BAD else 0


if __name__ == '__main__':
    sys.exit(main())
