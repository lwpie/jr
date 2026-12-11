#!/usr/bin/env python3
"""The six 'Relaxed · 3 min default' pairs of the claim (data/work/claim/claims.json) on the H* walk set
(mf002 + 日暮里⇄東京 + 代々木⇄新宿 required), explicit-walk reference only (claim_ref.py -> ref_turnback.py).

Per pair (direction, first departure d, claimed arrival a):
  A  earliest arrival f(d) under u3 (every change 3 min), ours3, ours2 (data/transfer_times.json, default 3 / 2) and
     oursx0.75 (that table x 0.75, rounded up = --min-transfer-scale 0.75: default 3, 5->4, 6->5, 7->6, 10->8, 18->14):
     exact | claim better than computed | claim worse than computed
  B  claim BETTER than u3:   proof that a change of train shorter than 3 minutes is needed (overnight rule kept):
       f_u3(d) > a, and min over every first departure 04:00-16:00 of f_u3 > a
     which changes:  an itinerary I arriving by a (model u2, else u0) and its changes shorter than 3 min;
       NECESSARY station S:   f(d) > a under "no minimum anywhere (u0) but 3 min at S"  => EVERY itinerary leaving at
                              d and arriving by a changes trains at S in less than 3 minutes
       SUFFICIENT set T:      f(d) <= a under "3 min everywhere but 2 min at the stations of T"
     the other way out:      f(d) under u3 WITHOUT the overnight rule (wait anywhere) and where that plan waits
  C  claim WORSE than u3:    the u3 itinerary the claim misses (written to the plans file for the raw replay) and the
       changes of that itinerary that are shorter than the project's researched minimum (ours4)

Usage (project root):  .venv/bin/python -I tests/verify/claim_relaxed.py [--out out/claim/replication/relaxed.json]
        [--plans out/claim/replication/plans_relaxed.json]
"""
import argparse, itertools, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import claim_ref as CR      # noqa: E402
import claim_plans as CP    # noqa: E402
# overnight spec 'std' in these research scripts means the announced all-night sections only (their labels say
# 'without 拝島'; 'std+拝島' adds it): no overnight-wait policy station unless --night-extra-stations asks for one
# (2026-12-11; claim_ref.data() otherwise adds the stations data/night_wait_extra.json enables)
CR._XS[0] = []

ROUTE = 'out/routes/mf002.json'
TB = 'req:160-2-1@東京+160-4-yoyogi@新宿'


def f1(wts, A, spec, d, overnight='std', jobs=8):
    """earliest arrival for first departure d under one model -> (arr, walk index, legs)"""
    return CR.profile(wts, {'m': CR.model(spec, overnight, A)}, jobs=jobs, deps=[d])['m'][d]


def fmany(wts, A, specs, d, overnight='std', jobs=8):
    got = CR.profile(wts, {s: CR.model(s, overnight, A) for s in specs}, jobs=jobs, deps=[d])
    return {s: got[s][d] for s in specs}


def sub3(changes):
    return [c for c in changes if c['wait'] < 3]


def chg_s(c):
    return f"{c['station']} {c['from_rail']}→{c['to_rail']} {c['arr'][-5:]}→{c['dep'][-5:]} ({c['wait']} min)"


def status(a, got):
    if got is None:
        return 'claim better than computed (computed: infeasible)'
    return 'exact' if got == a else 'claim better than computed' if a < got else 'claim worse than computed'


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--out', default=os.path.join(CR.ROOT, 'out/claim/replication/relaxed.json'))
    ap.add_argument('--plans', default=os.path.join(CR.ROOT, 'out/claim/replication/plans_relaxed.json'))
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--night-extra-stations', default='none',
                    help="overnight-wait extra stations added to 'std' (comma list or 'none'; default none)")
    args = ap.parse_args()
    CR._XS[0] = CR.NP.parse_override(args.night_extra_stations)
    claims = CR.load_claims()
    ours4 = CR.parse_tr('ours4')
    res, plans = [], []
    for dr in ('rev', 'fwd'):
        R, wts, A = CR.build_wts(ROUTE, dr == 'rev', TB)
        base = {m: CR.model(m, 'std', A) for m in ('u2', 'u3', 'ours2', 'ours3', 'oursx0.75')}
        base['u3|free'] = CR.model('u3', 'free', A)
        base['u3|std+拝島'] = CR.model('u3', 'std+拝島', A)
        base['oursx0.75|std+拝島'] = CR.model('oursx0.75', 'std+拝島', A)
        prof = CR.profile(wts, base, 240, 960, args.jobs)
        par = {m: CR.pareto(prof[m]) for m in prof}
        print(f'== {dr} ({R[0]} → {R[-1]})')
        for m in prof:
            print(f'   Pareto {m}: ' + ' · '.join(f'{CR.hm0(d)}→{CR.hm0(a)}' for d, a in par[m]))
        min_u3 = min(v[0] for v in prof['u3'].values() if v[0] is not None)

        def add_plan(spec, overnight, d, label):
            arr, wi, legs = f1(wts, A, spec, d, overnight, args.jobs)
            if arr is None:
                return None
            p = CP.plan_of(wts, wi, legs, R, ROUTE, dr, TB, spec, overnight, 'no', True, label, CR.model(spec, overnight, A))
            plans.append(p)
            return p
        for ds, as_ in claims['relaxed'][dr]:
            d, a = CR.pm(ds), 1440 + CR.pm(as_)
            row = {'dir': dr, 'dep': ds, 'claimed_arr': as_, 'models': {}}
            for m in ('u3', 'ours3', 'ours2', 'oursx0.75'):
                got = prof[m][d][0]
                later = [(x, prof[m][x][0]) for x in sorted(prof[m]) if x > d and prof[m][x][0] is not None
                         and prof[m][x][0] <= a]
                row['models'][m] = {'computed': CR.hm(got), 'status': status(a, got),
                                    'later_dep_not_worse_than_claim': [f'{CR.hm0(x)}→{CR.hm0(y)}' for x, y in later],
                                    'pareto': [f'{CR.hm0(x)}→{CR.hm0(y)}' for x, y in par[m]]}
                add_plan(m, 'std', d, f'relaxed {dr} {ds} under {m}')
            print(f'-- {dr} {ds} → claimed {as_}: ' + '; '.join(f'{m} {v["computed"][-5:]} [{v["status"]}]'
                                                               for m, v in row['models'].items()))
            fu3 = prof['u3'][d][0]
            if fu3 is None or a < fu3:
                B = {'f_u3': CR.hm(fu3), 'min_arrival_u3_any_first_departure': CR.hm(min_u3),
                     'proved_needs_sub3_change': (fu3 is None or fu3 > a) and min_u3 > a}
                # an itinerary that arrives by a
                wit = None
                for spec in ('u2', 'u1', 'u0'):
                    arr, wi, legs = f1(wts, A, spec, d, 'std', args.jobs)
                    if arr is not None and arr <= a:
                        wit = (spec, arr, wi, legs)
                        break
                B['witness_model'] = wit[0] if wit else None
                cands = []
                if wit:
                    rows, ch = CR.describe_legs(wts[wit[2]], wit[3], CR.parse_tr(wit[0]))
                    B['witness_arrival'] = CR.hm(wit[1])
                    B['witness_sub3_changes'] = [chg_s(c) for c in sub3(ch)]
                    cands = list(dict.fromkeys(c['station'] for c in sub3(ch)))
                    # witnesses under other models too (more candidates for the sufficient sets)
                    for spec in ('ours2', 'u0'):
                        arr2, wi2, legs2 = f1(wts, A, spec, d, 'std', args.jobs)
                        if arr2 is not None and arr2 <= a:
                            _, ch2 = CR.describe_legs(wts[wi2], legs2, CR.parse_tr(spec))
                            B[f'sub3_changes_of_{spec}_plan'] = [chg_s(c) for c in sub3(ch2)]
                            B[f'arrival_{spec}'] = CR.hm(arr2)
                    # necessary stations: u0 everywhere, 3 at S
                    nec = fmany(wts, A, [f'u0,{s}=3' for s in cands], d, 'std', args.jobs)
                    B['necessary'] = {s: {'arrival_if_3min_here_and_0_elsewhere': CR.hm(nec[f'u0,{s}=3'][0]),
                                          'necessary': nec[f'u0,{s}=3'][0] is None or nec[f'u0,{s}=3'][0] > a}
                                      for s in cands}
                    N = [s for s in cands if B['necessary'][s]['necessary']]
                    # the same with the claim's own floor of 2 minutes elsewhere
                    nec2 = fmany(wts, A, [f'u2,{s}=3' for s in cands], d, 'std', args.jobs)
                    B['necessary_given_2min_elsewhere'] = {
                        s: {'arrival': CR.hm(nec2[f'u2,{s}=3'][0]),
                            'necessary': nec2[f'u2,{s}=3'][0] is None or nec2[f'u2,{s}=3'][0] > a} for s in cands}
                    N2 = [s for s in cands if B['necessary_given_2min_elsewhere'][s]['necessary']]
                    # sufficient sets: 3 everywhere, 2 at T
                    suff = None
                    for k in range(1, len(cands) + 1):
                        combos = [c for c in itertools.combinations(cands, k) if set(N2) <= set(c) or k < len(N2)]
                        specs = ['u3,' + ','.join(f'{s}=2' for s in c) for c in combos]
                        got = fmany(wts, A, specs, d, 'std', args.jobs)
                        ok = [c for c, sp in zip(combos, specs) if got[sp][0] is not None and got[sp][0] <= a]
                        if ok:
                            suff = [{'stations_at_2min': list(c),
                                     'arrival': CR.hm(got['u3,' + ','.join(f'{s}=2' for s in c)][0])} for c in ok]
                            break
                    B['minimal_sufficient_sets'] = suff
                    B['necessary_stations'] = N
                    B['necessary_stations_given_2min_elsewhere'] = N2
                    if suff:
                        T = list(dict.fromkeys(s for x in suff for s in x['stations_at_2min']))
                        sp0 = 'u0,' + ','.join(f'{s}=3' for s in T)
                        j0 = f1(wts, A, sp0, d, 'std', args.jobs)[0]
                        allp = CR.profile(wts, {'m': CR.model(sp0, 'std', A)}, 240, 960, args.jobs)['m']
                        jmin = min((v[0] for v in allp.values() if v[0] is not None), default=None)
                        B['joint_necessity'] = {
                            'stations': T, 'model': sp0, 'arrival_this_departure': CR.hm(j0),
                            'best_arrival_any_first_departure': CR.hm(jmin),
                            'proved': (j0 is None or j0 > a) and (jmin is None or jmin > a)}
                        B['plans_with_one_2min_station'] = []
                        for x in suff:
                            sp = 'u3,' + ','.join(f'{s}=2' for s in x['stations_at_2min'])
                            pl = add_plan(sp, 'std', d, f'relaxed {dr} {ds} under {sp}')
                            B['plans_with_one_2min_station'].append(
                                {'model': sp, 'arrival': pl['arrival'],
                                 'changes_below_3min': [chg_s(c) for c in sub3(pl['changes'])]})
                # the other way out: no overnight rule
                arrf, wif, legsf = f1(wts, A, 'u3', d, 'free', args.jobs)
                B['f_u3_without_overnight_rule'] = CR.hm(arrf)
                if arrf is not None:
                    _, chf = CR.describe_legs(wts[wif], legsf, CR.parse_tr('u3'))
                    B['night_waits_of_that_plan'] = [f"{c['station']} {c['arr']} – {c['dep']} "
                                                     f"({'all-night' if c['station'] in A else 'NOT an all-night station'})"
                                                     for c in chf if c['overnight']]
                    if arrf <= a:
                        add_plan('u3', 'free', d, f'relaxed {dr} {ds} under u3 WITHOUT overnight rule')
                for sp in ('u3', 'oursx0.75'):
                    got = prof[f'{sp}|std+拝島'][d][0]
                    B[f'f_{sp}_if_拝島_counts_as_all_night'] = CR.hm(got)
                    if got is not None and got <= a:
                        add_plan(sp, 'std+拝島', d, f'relaxed {dr} {ds} under {sp}, 拝島 all-night')
                row['better_than_u3'] = B
                print(f'   BETTER than u3: f_u3({ds}) = {CR.hm(fu3)}, best u3 arrival of any first departure '
                      f'{CR.hm(min_u3)} > {as_}: sub-3-min change proved = {B["proved_needs_sub3_change"]}')
                if wit:
                    print(f'   witness ({wit[0]}, arrives {CR.hm(wit[1])}): changes < 3 min: ' +
                          '; '.join(B['witness_sub3_changes']))
                    print(f'   necessary (0 min elsewhere): {B["necessary_stations"]}; necessary (2 min elsewhere): '
                          f'{B["necessary_stations_given_2min_elsewhere"]}')
                    print(f'   minimal sufficient sets (3 min elsewhere, 2 min at): {B["minimal_sufficient_sets"]}')
                    if B.get('joint_necessity'):
                        j = B['joint_necessity']
                        print(f'   joint necessity: with NO minimum anywhere but 3 min at {j["stations"]}: this departure '
                              f'arrives {j["arrival_this_departure"]}, best of any first departure '
                              f'{j["best_arrival_any_first_departure"]} -> every itinerary arriving by {as_} has a '
                              f'change < 3 min at one of them: {j["proved"]}')
                        for x in B['plans_with_one_2min_station']:
                            print(f'   {x["model"]}: arrives {x["arrival"]}, changes < 3 min: {x["changes_below_3min"]}')
                print(f'   u3 without the overnight rule: {B["f_u3_without_overnight_rule"]}; waits inside 01:15-04:15: '
                      f'{B.get("night_waits_of_that_plan")}')
                print(f'   if 拝島 counted as an all-night station: u3 {B["f_u3_if_拝島_counts_as_all_night"]}, '
                      f'oursx0.75 {B["f_oursx0.75_if_拝島_counts_as_all_night"]}')
            elif a > fu3:
                arr, wi, legs = f1(wts, A, 'u3', d, 'std', args.jobs)
                rows, ch = CR.describe_legs(wts[wi], legs, ours4)
                below = [dict(c, s=chg_s(c)) for c in ch if c['wait'] < c['min']]
                Cc = {'f_u3': CR.hm(fu3), 'minutes_earlier_than_claim': a - fu3,
                      'changes_below_researched_minimum': [f"{c['s']} researched {c['min']}" for c in below],
                      'legs': [f"{r['dep']} {r['from']} → {r['arr']} {r['to']} {r['number']} [{CR.short(r['railway_in'])}]"
                               for r in rows]}
                # which single station, raised to the researched value, removes the earlier itinerary?
                st = list(dict.fromkeys(c['station'] for c in below))
                specs = {s: 'u3,' + f'{s}={max(c["min"] for c in below if c["station"] == s)}' for s in st}
                got = fmany(wts, A, list(specs.values()), d, 'std', args.jobs)
                Cc['u3_but_researched_minimum_at'] = {s: CR.hm(got[sp][0]) for s, sp in specs.items()}
                row['worse_than_u3'] = Cc
                print(f'   WORSE than u3: the u3 itinerary arrives {CR.hm(fu3)} ({a - fu3} min earlier); its changes '
                      f'below the researched minimum: {Cc["changes_below_researched_minimum"]}')
                print(f'   u3 but the researched minimum at one station: {Cc["u3_but_researched_minimum_at"]}')
            res.append(row)
        # the Pareto options under u3 that the claim does not list
        cl = {(CR.pm(x), 1440 + CR.pm(y)) for x, y in claims['relaxed'][dr]}
        for d, a in par['u3']:
            if (d, a) not in cl:
                add_plan('u3', 'std', d, f'u3 Pareto option not in the claim: {dr} {CR.hm0(d)}')
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    with open(args.plans, 'w', encoding='utf-8') as f:
        json.dump({'plans': plans}, f, ensure_ascii=False, indent=1)
    print(f'wrote {os.path.relpath(args.out, CR.ROOT)} and {os.path.relpath(args.plans, CR.ROOT)} ({len(plans)} plans)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
