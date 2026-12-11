#!/usr/bin/env python3
"""Itineraries of the explicit-walk reference for the claim replication, written as a plans file for
tests/verify/claim_replay.py (which re-reads everything from the raw timetable).

Usage (project root):
  .venv/bin/python -I tests/verify/claim_plans.py --route out/routes/mf002.json --tb 'req:160-2-1@東京+160-4-yoyogi@新宿'
        --model u2 --deps rev:06:34,rev:08:26,fwd:09:43 [--overnight std] [--ltdexp no] [--label NAME] --out FILE.json
  --deps claim:tight | claim:relaxed  = the claimed first departures of that block; pareto = every Pareto option
"""
import argparse, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import claim_ref as CR  # noqa: E402
# overnight spec 'std' in these research scripts means the announced all-night sections only (their labels say
# 'without 拝島'; 'std+拝島' adds it): no overnight-wait policy station unless --night-extra-stations asks for one
# (2026-12-11; claim_ref.data() otherwise adds the stations data/night_wait_extra.json enables)
CR._XS[0] = []


def plan_of(wts, wi, legs, R, route, dr, tb, mspec, overnight, ltdexp, night, label, M):
    wt = wts[wi]
    rows, changes = CR.describe_legs(wt, legs, M[0])
    return {'label': label, 'route': route, 'dir': dr, 'from': R[0], 'to': R[-1], 'tb': tb, 'walk': wt.walk.name,
            'excursions': [{'iid': e['iid'], 'apex': e['section'][m], 'variant': v} for e, m, v, *_ in wt.walk.exc],
            'transfers': mspec, 'overnight': overnight, 'ltdexp': ltdexp, 'night_file': night,
            'first_dep_abs': legs[0]['dep_abs'], 'arrival_abs': legs[-1]['arr_abs'],
            'first_dep': CR.hm(legs[0]['dep_abs']), 'arrival': CR.hm(legs[-1]['arr_abs']),
            'legs': rows, 'changes': changes}


def make(route, tb, mspec, deps, overnight='std', ltdexp='no', night=True, label=None, jobs=8):
    """deps: {'rev': [minutes] | 'pareto', 'fwd': ...} -> list of plans"""
    plans = []
    for dr, dl in deps.items():
        R, wts, A = CR.build_wts(route, dr == 'rev', tb, ltdexp, night)
        M = CR.model(mspec, overnight, A)
        if dl == 'pareto':
            pf = CR.profile(wts, {'m': M}, 240, 960, jobs)['m']
            dl = [d for d, a in CR.pareto(pf)]
        else:
            pf = CR.profile(wts, {'m': M}, jobs=jobs, deps=sorted(dl))['m']
        for d in dl:
            arr, wi, legs = pf[d]
            lab = f'{label or mspec} {dr} {CR.hm0(d)}'
            if arr is None:
                print(f'   {lab}: infeasible')
                continue
            plans.append(plan_of(wts, wi, legs, R, route, dr, tb, mspec, overnight, ltdexp, night, lab, M))
    return plans


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--route', default='out/routes/mf002.json')
    ap.add_argument('--tb', default='req:160-2-1@東京+160-4-yoyogi@新宿')
    ap.add_argument('--model', default='u2')
    ap.add_argument('--overnight', default='std')
    ap.add_argument('--ltdexp', default='no')
    ap.add_argument('--night', default='yes')
    ap.add_argument('--deps', default='claim:tight')
    ap.add_argument('--label')
    ap.add_argument('--out', required=True)
    ap.add_argument('--night-extra-stations', default='none',
                    help="overnight-wait extra stations added to 'std' (comma list or 'none'; default none)")
    args = ap.parse_args()
    CR._XS[0] = CR.NP.parse_override(args.night_extra_stations)
    claims = CR.load_claims()
    if args.deps.startswith('claim:'):
        blk = claims[args.deps.split(':', 1)[1]]
        deps = {dr: [CR.pm(d) for d, a in blk[dr]] for dr in ('rev', 'fwd')}
    elif args.deps == 'pareto':
        deps = {'rev': 'pareto', 'fwd': 'pareto'}
    else:
        deps = {}
        for x in args.deps.split(','):
            dr, _, t = x.partition(':')
            deps.setdefault(dr, []).append(CR.pm(t))
    plans = make(args.route, args.tb, args.model, deps, args.overnight, args.ltdexp, args.night == 'yes', args.label)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump({'plans': plans}, f, ensure_ascii=False, indent=1)
    for p in plans:
        print(f"{p['label']}: {p['first_dep']} -> {p['arrival']}  walk {p['walk']}, {len(p['legs'])} legs")
    return 0


if __name__ == '__main__':
    sys.exit(main())
