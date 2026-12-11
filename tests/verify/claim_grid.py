#!/usr/bin/env python3
"""Hypothesis grid for the third-party claim (data/work/claim/claims.json): which route x turn-backs x limited
expresses x night trains x transfer model x overnight rule reproduces the claimed "first departure -> arrival"
options?  Every cell is computed with the explicit-walk reference (tests/verify/claim_ref.py -> ref_turnback.py);
the engine's search is not used.

Usage (project root):  .venv/bin/python -I tests/verify/claim_grid.py [--sets 'NAME;NAME;...'] [--out out/claim/replication/grid.json]
A cell = (walk set, direction, model): Pareto options over the first departures 04:00-16:00; compared with BOTH claim
blocks ('tight', 'relaxed'): n_exact = claimed pairs whose computed earliest arrival is exactly the claimed one,
match = the Pareto set equals the claimed list.
"""
import argparse, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import claim_ref as CR  # noqa: E402
# overnight spec 'std' in these research scripts means the announced all-night sections only (their labels say
# 'without 拝島'; 'std+拝島' adds it): no overnight-wait policy station unless --night-extra-stations asks for one
# (2026-12-11; claim_ref.data() otherwise adds the stations data/night_wait_extra.json enables)
CR._XS[0] = []

ROOT = CR.ROOT
HSTAR = '160-2-1@東京+160-4-yoyogi@新宿'
M_ALL = ['u1', 'u2', 'u3', 'u4', 'ours2', 'ours3', 'ours4']
M_FEW = ['u2', 'u3', 'ours2', 'ours3']
# name: (route, turn-back spec, ltdexp, night file, transfer models, overnight rules)
SETS = {
    'mf002/H*(req)':        ('out/routes/mf002.json', 'req:' + HSTAR, 'no', True, ['u0'] + M_ALL, ['std', 'free']),
    'mf002/H*(only)':       ('out/routes/mf002.json', 'only:' + HSTAR, 'no', True, M_ALL, ['std', 'free']),
    'mf002/none':           ('out/routes/mf002.json', 'none', 'no', True, M_ALL, ['std', 'free']),
    'mf002/nippori-tokyo':  ('out/routes/mf002.json', 'only:160-2-1@東京', 'no', True, M_ALL, ['std', 'free']),
    'mf002/yoyogi':         ('out/routes/mf002.json', 'only:160-4-yoyogi@新宿', 'no', True, M_ALL, ['std', 'free']),
    'mf002/apex-鶯谷':       ('out/routes/mf002.json', 'only:160-2-1@鶯谷+160-4-yoyogi@新宿', 'no', True, M_FEW, ['std']),
    'mf002/apex-上野':       ('out/routes/mf002.json', 'only:160-2-1@上野+160-4-yoyogi@新宿', 'no', True, M_FEW, ['std']),
    'mf002/apex-御徒町':     ('out/routes/mf002.json', 'only:160-2-1@御徒町+160-4-yoyogi@新宿', 'no', True, M_FEW, ['std']),
    'mf002/apex-秋葉原':     ('out/routes/mf002.json', 'only:160-2-1@秋葉原+160-4-yoyogi@新宿', 'no', True, M_FEW, ['std']),
    'mf002/apex-神田':       ('out/routes/mf002.json', 'only:160-2-1@神田+160-4-yoyogi@新宿', 'no', True, M_FEW, ['std']),
    'mf002/H*+kanda':       ('out/routes/mf002.json', 'only:' + HSTAR + '+160-4-kanda@東京', 'no', True, M_FEW, ['std']),
    'mf002/H*,ltdexp=all':  ('out/routes/mf002.json', 'req:' + HSTAR, 'all', True, M_FEW, ['std']),
    'mf002/H*,ltdexp=tb':   ('out/routes/mf002.json', 'req:' + HSTAR, 'tb', True, M_FEW, ['std']),
    'mf002/H*,no-night':    ('out/routes/mf002.json', 'req:' + HSTAR, 'no', False, M_FEW, ['std', 'free']),
    'mf002/opt':            ('out/routes/mf002.json', 'opt', 'no', True, ['u2', 'u3'], ['std']),
    'mf001/none':           ('out/routes/mf001.json', 'none', 'no', True, M_ALL, ['std', 'free']),
    'mf001/nippori-tokyo':  ('out/routes/mf001.json', 'only:160-2-1@東京', 'no', True, M_FEW, ['std']),
    'mf001/nippori-tokyo+kanda': ('out/routes/mf001.json', 'only:160-2-1@東京+160-4-kanda@東京', 'no', True, M_FEW, ['std']),
    'mf001/opt':            ('out/routes/mf001.json', 'opt', 'no', True, ['u2', 'u3'], ['std']),
    # ---- second round (after the first results): the 1050.7 plan, scaled / partial researched tables, overnight variants
    'mf002/H*+kanda,ltdexp=tb': ('out/routes/mf002.json', 'only:' + HSTAR + '+160-4-kanda@東京', 'tb', True, M_FEW, ['std']),
    'mf002/H*(req),tables':  ('out/routes/mf002.json', 'req:' + HSTAR, 'no', True,
                              ['oursx0.5', 'oursx0.75', 'pairs2', 'pairs3', 'stations2', 'stations3'],
                              ['std', 'std+拝島', 'std+ome']),
    'mf002/nippori-tokyo,tables': ('out/routes/mf002.json', 'only:160-2-1@東京', 'no', True,
                                   ['u2', 'u3', 'oursx0.5', 'oursx0.75'], ['std+拝島']),
    'mf002/H*(req),overnight': ('out/routes/mf002.json', 'req:' + HSTAR, 'no', True, ['u2', 'u3'],
                                ['std+拝島', 'std+ome', 'std@25:15-28:00', 'std@25:15-28:10', 'std@25:15-28:30',
                                 'std@25:00-28:15', 'std@25:30-28:15', 'std@24:30-28:30']),
}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--sets', default=None)
    ap.add_argument('--out', default=os.path.join(ROOT, 'out/claim/replication/grid.json'))
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--night-extra-stations', default='none',
                    help="overnight-wait extra stations added to 'std' (comma list or 'none'; default none)")
    args = ap.parse_args()
    CR._XS[0] = CR.NP.parse_override(args.night_extra_stations)
    claims = CR.load_claims()
    names = args.sets.split(';') if args.sets else list(SETS)
    res = json.load(open(args.out, encoding='utf-8')) if os.path.exists(args.out) else {}
    for name in names:
        route, tb, lx, night, mods, ovs = SETS[name]
        for dr in ('rev', 'fwd'):
            t0 = time.time()
            R, wts, A = CR.build_wts(route, dr == 'rev', tb, lx, night)
            models = {f'{m}|{ov}': CR.model(m, ov, A) for m in mods for ov in ovs}
            prof = CR.profile(wts, models, 240, 960, args.jobs)
            for mk, pf in prof.items():
                par = CR.pareto(pf)
                cell = {'set': name, 'route': route, 'tb': tb, 'ltdexp': lx, 'night_file': night, 'dir': dr,
                        'model': mk, 'n_walks': len(wts), 'walks': [w.walk.name for w in wts][:8],
                        'pareto': [f'{CR.hm0(d)}→{CR.hm0(a)}' + ('(+1)' if a >= 2880 else '') for d, a in par],
                        'walks_used': sorted({wts[pf[d][1]].walk.name for d, a in par}),
                        'profile': {CR.hm0(d): CR.hm(pf[d][0]) for d in sorted(pf)}}
                for blk in ('tight', 'relaxed'):
                    c = CR.compare_claim(par, pf, claims[blk][dr])
                    cell[blk] = {'match': c['match'], 'n_exact': sum(r['exact'] for r in c['rows']),
                                 'n': len(c['rows']),
                                 'rows': [[r['dep'], r['claimed_arr'], r['computed_arr'], r['status']] for r in c['rows']],
                                 'pareto_not_claimed': c['pareto_not_claimed']}
                res[f'{name}|{dr}|{mk}'] = cell
                print(f'{name:22s} {dr} {mk:11s} tight {cell["tight"]["n_exact"]}/{cell["tight"]["n"]}'
                      f'{"=" if cell["tight"]["match"] else " "} relaxed {cell["relaxed"]["n_exact"]}/{cell["relaxed"]["n"]}'
                      f'{"=" if cell["relaxed"]["match"] else " "}  ' + ' · '.join(cell['pareto']))
            print(f'#   {name} {dr}: {len(wts)} walks x {len(models)} models, {time.time() - t0:.0f}s', flush=True)
            with open(args.out, 'w', encoding='utf-8') as f:
                json.dump(res, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == '__main__':
    sys.exit(main())
