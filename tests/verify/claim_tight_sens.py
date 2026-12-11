#!/usr/bin/env python3
"""How much do the seven 'Tight' pairs of the claim depend on changes of train that are shorter than the project's
researched minimum transfer times (data/transfer_times.json)?   Explicit-walk reference only (claim_ref.py).

For every claimed pair (direction, first departure d, arrival a) on the H* walk set with every change >= 2 min (u2):
  * the changes of the reference itinerary that are shorter than the researched minimum
  * per station S of those changes:  f(d) under "2 min everywhere, but the researched minimum at S" (station value
    and railway-pair values of S; 4 = the researched default where the table has no entry).  If f(d) > a, EVERY
    itinerary that leaves at d and arrives by a makes a change at S below the researched minimum (given 2 min
    elsewhere): S is 'needed'.
  * f(d) under the full researched table (ours4) = what the same first departure achieves with realistic changes

Usage (project root):  .venv/bin/python -I tests/verify/claim_tight_sens.py [--out out/claim/replication/tight_sens.json]
"""
import argparse, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import claim_ref as CR  # noqa: E402
# overnight spec 'std' in these research scripts means the announced all-night sections only (their labels say
# 'without 拝島'; 'std+拝島' adds it): no overnight-wait policy station unless --night-extra-stations asks for one
# (2026-12-11; claim_ref.data() otherwise adds the stations data/night_wait_extra.json enables)
CR._XS[0] = []

ROUTE = 'out/routes/mf002.json'
TB = 'req:160-2-1@東京+160-4-yoyogi@新宿'
OURS = json.load(open(CR.OURS, encoding='utf-8'))


def one_station(s):
    """2 min everywhere, the researched table at station s"""
    cfg = {'default': 2, 'stations': {s: OURS['stations'].get(s, OURS['default'])},
           'pairs': [p for p in OURS['pairs'] if p['sid'] == s]}
    return CR.Tr(cfg, None, name=f'u2+researched@{s}')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--out', default=os.path.join(CR.ROOT, 'out/claim/replication/tight_sens.json'))
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--night-extra-stations', default='none',
                    help="overnight-wait extra stations added to 'std' (comma list or 'none'; default none)")
    args = ap.parse_args()
    CR._XS[0] = CR.NP.parse_override(args.night_extra_stations)
    claims = CR.load_claims()
    ours4 = CR.parse_tr('ours4')
    res = []
    for dr in ('rev', 'fwd'):
        R, wts, A = CR.build_wts(ROUTE, dr == 'rev', TB)
        for ds, as_ in claims['tight'][dr]:
            d, a = CR.pm(ds), 1440 + CR.pm(as_)
            base = CR.profile(wts, {'u2': CR.model('u2', 'std', A), 'ours4': CR.model('ours4', 'std', A)},
                              jobs=args.jobs, deps=[d])
            arr, wi, legs = base['u2'][d]
            rows, ch = CR.describe_legs(wts[wi], legs, ours4)
            below = [c for c in ch if c['wait'] < c['min']]
            st = list(dict.fromkeys(c['station'] for c in below))
            got = CR.profile(wts, {s: (one_station(s), A, 1515, 1695) for s in st}, jobs=args.jobs, deps=[d])
            needed = {s: CR.hm(got[s][d][0]) for s in st if got[s][d][0] is None or got[s][d][0] > a}
            row = {'dir': dr, 'dep': ds, 'claimed_arr': as_, 'u2': CR.hm(arr), 'ours4': CR.hm(base['ours4'][d][0]),
                   'n_changes': len(ch), 'n_below_researched': len(below),
                   'below_researched': [f"{c['station']} {c['from_rail']}→{c['to_rail']} {c['arr'][-5:]}→{c['dep'][-5:]} "
                                        f"{c['wait']} min (researched {c['min']})" for c in below],
                   'researched_minimum_at_one_station': {s: CR.hm(got[s][d][0]) for s in st},
                   'needed_stations': needed}
            res.append(row)
            print(f'{dr} {ds} → {as_}: u2 {CR.hm(arr)[-5:]}; with the researched table (ours4) the same departure arrives '
                  f'{row["ours4"]}; {len(below)}/{len(ch)} changes below the researched minimum')
            print(f'   stations where the researched minimum ALONE loses the claimed arrival: '
                  + ('; '.join(f'{s} → {v}' for s, v in needed.items()) or 'none'))
            for c in below:
                if c['station'] in needed:
                    print(f"      {c['station']} {c['from_rail']}→{c['to_rail']} {c['arr'][-5:]}→{c['dep'][-5:]}: "
                          f"{c['wait']} min, researched {c['min']}")
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == '__main__':
    sys.exit(main())
