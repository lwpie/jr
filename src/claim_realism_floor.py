#!/usr/bin/env python3
"""Claim check, realism part: what the claimed first departures give when only the physically long changes are
given a floor, and under our own table.  Route mf002 + turn-backs 160-2-1@東京, 160-4-yoyogi@新宿 (the 1048.1 plan),
ordinary trains only, our timetable and overnight rule.

Transfer tables compared (minutes between arriving and departing train):
  U2     every change 2                                   (reproduces the claimed 'Tight' row)
  U3     every change 3
  WALK2  every change 2, except the three long walks at the published walking times:
         東京 京葉線⇄any 13 (Jorudan 標準乗換時間), 武蔵小杉 南武線⇄横須賀線/湘南新宿ライン 6, 大宮 埼京・川越線⇄any 5
  U3L    every change 3, the three long walks as in WALK2
  REAL   what a fit rider can do with every train on time and no margin (the smallest values out/claim/realism.md
         classifies as possible): 3 for a change between platforms, 2 at the stations where the changes of this
         route are same- / cross-platform or a timed connection a planner offers (上総一ノ宮, 川越, 安房鴨川, 成東,
         国分寺, 上総湊, 田端), long walks 東京 京葉線 12, 武蔵小杉 6, 大宮 5
  REAL4  REAL with 4 minutes at the larger stations (those with 5 or more in data/transfer_times.json, plus 東京
         and 上野)
  OURS   data/transfer_times.json (default 4)              (the project's published model)

For each table and direction: the Pareto options (first departure 04:00-16:00), the number of feasible first
departures, and for each claimed first departure the earliest arrival when boarding exactly that train.

Run:  .venv/bin/python -I src/claim_realism_floor.py      -> out/claim/realism/floor.json
"""
import argparse, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import schedule as S

ROOT = S.ROOT
LONG = lambda tk, ms, om: [
    {'sid': '東京', 'railways': ['Keiyo', '*'], 'minutes': tk},
    {'sid': '武蔵小杉', 'railways': ['Nambu', 'Yokosuka|ShonanShinjuku'], 'minutes': ms},
    {'sid': '大宮', 'railways': ['SaikyoKawagoe|Kawagoe', '*'], 'minutes': om}]
TABLES = {
    'U2': {'default': 2, 'stations': {}, 'pairs': []},
    'U3': {'default': 3, 'stations': {}, 'pairs': []},
    'WALK2': {'default': 2, 'stations': {}, 'pairs': LONG(13, 6, 5)},
    'U3L': {'default': 3, 'stations': {}, 'pairs': LONG(13, 6, 5)},
    'REAL': {'default': 3, 'stations': {s: 2 for s in ('上総一ノ宮', '川越', '安房鴨川', '成東', '国分寺', '上総湊', '田端')},
             'pairs': LONG(12, 6, 5)},
    'OURS': json.load(open(os.path.join(ROOT, 'data/transfer_times.json'), encoding='utf-8')),
}
TABLES['REAL4'] = {'default': 3, 'pairs': TABLES['REAL']['pairs'],
                   'stations': dict({s: 4 for s, v in TABLES['OURS']['stations'].items() if v >= 5},
                                    **{'東京': 4, '上野': 4}, **TABLES['REAL']['stations'])}


def args_for(reverse):
    return argparse.Namespace(
        route=os.path.join(ROOT, 'out/routes/mf002.json'), reverse=reverse, calendar='SaturdayHoliday', days=2,
        no_allnight=False, allnight=S.DEF_ALLNIGHT, transfers=os.path.join(ROOT, 'data/transfer_times.json'),
        min_transfer_scale=1.0, default_transfer=None, w_start='25:15', w_end='28:15', allow_ltdexp=False,
        ltdexp=None, turnback='a', tb_overlap='ends', tb_rules=S.DEF_TB_RULES,
        tb_require='160-2-1@東京,160-4-yoyogi@新宿', tb_disable=None)


def hhmm(a):
    return None if a is None else S.hm(a % 1440) + ('' if a < 2880 else ' (+2d)') if a >= 1440 else S.hm(a)


def main():
    import claims_input                       # local, hand-supplied table; clear message when missing
    claims = claims_input.load_claims(os.path.join(ROOT, 'data/work/claim/claims.json'))
    out = {'tables': TABLES, 'results': {},
           'night_wait_extra': S.night_extra_of(args_for(False))}     # overnight-wait policy applied
    for dr, rev in (('rev', True), ('fwd', False)):
        H, P0 = S.setup(args_for(rev))
        deps = sorted({d for st in ('tight', 'relaxed') for d, _ in claims[st][dr]})
        for name, cfg in TABLES.items():
            P = S.Params(S.Transfers(cfg), P0.w_start, P0.w_end, P0.A)
            n_st, n_ok, pairs, pareto = S.profile(H, P, S.pmin('04:00'), S.pmin('16:00'), jobs=8)
            exact = {}
            for d in deps:
                res = S.plan_search(H, P, S.pmin(d), latest_board=S.pmin(d))   # arrival = FULL; plan: tie-break
                exact[d] = hhmm(res['best'])
                if name == 'REAL' and res['best'] is not None:
                    it = S.build_itinerary(H, P, res, extra={'flags': dict(S.flags_dict(args_for(rev)), transfers='REAL')})
                    json.dump(it, open(os.path.join(ROOT, f"out/claim/realism/real_{dr}_{d.replace(':', '')}.json"), 'w',
                                       encoding='utf-8'), ensure_ascii=False, indent=1)
            r = {'n_tried': n_st, 'n_feasible': n_ok,
                 'first_last': [S.hm(pairs[0][0]), S.hm(pairs[-1][0])] if pairs else None,
                 'pareto': [[S.hm(d), hhmm(a)] for d, a in pareto],
                 'arrivals': sorted({hhmm(a) for _, a in pairs}), 'boarding_exactly': exact}
            out['results'][f'{dr}:{name}'] = r
            print(f"{dr} {name:6s} feasible {n_ok}/{n_st}  pareto " + ' · '.join(f'{d}→{a}' for d, a in r['pareto']))
            print('           boarding exactly: ' + ' · '.join(f'{d}→{a}' for d, a in exact.items()))
    json.dump(out, open(os.path.join(ROOT, 'out/claim/realism/floor.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)


if __name__ == '__main__':
    sys.exit(main())
