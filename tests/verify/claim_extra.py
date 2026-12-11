#!/usr/bin/env python3
"""Three follow-up analyses of the claim replication (explicit-walk reference only; see claim_ref.py):

  scan       every table "researched table (data/transfer_times.json) x scale, rounded" for scale 0.30..1.00 (step
             0.05) and the rounding rules floor / ceil / Python round (half to even) / half up, against BOTH claim
             blocks, with our overnight rule and with 拝島 counted as an all-night station
             -> out/claim/replication/scale_scan.json
  fiveclass  Tight block: table (2,2,3,4,5,9) [= researched x 0.5, Python round] with ONE of the 13 stations of the
             researched "5-minute class" raised to 3 minutes: which big stations need a 2-minute change?
             -> out/claim/replication/tight_fiveclass.json
  rev0508    Relaxed pair 馬橋 05:08 -> 13:18: (a) 2 / 1 / 0 minutes everywhere but 3 minutes at 拝島 and 川越,
             (b) every single station of the route at 2 minutes with 3 minutes elsewhere
             -> out/claim/replication/relaxed_0508_extra.json

Usage (project root):  .venv/bin/python -I tests/verify/claim_extra.py scan | fiveclass | rev0508
"""
import json, math, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import claim_ref as CR        # noqa: E402
import claim_classes as CC    # noqa: E402
# overnight spec 'std' in these research scripts means the announced all-night sections only (their labels say
# 'without 拝島'; 'std+拝島' adds it): no overnight-wait policy station unless --night-extra-stations asks for one
# (2026-12-11; claim_ref.data() otherwise adds the stations data/night_wait_extra.json enables)
CR._XS[0] = []

ROUTE = 'out/routes/mf002.json'
ONLY = 'only:160-2-1@東京+160-4-yoyogi@新宿'
REQ = 'req:160-2-1@東京+160-4-yoyogi@新宿'
OUT = os.path.join(CR.ROOT, 'out/claim/replication')


def scan():
    claims = CR.load_claims()
    rules = {'floor': lambda x: math.floor(x + 1e-9), 'ceil': lambda x: math.ceil(x - 1e-9),
             'pyround': lambda x: round(x), 'halfup': lambda x: math.floor(x + 0.5 + 1e-9)}
    scales = [round(0.30 + 0.05 * i, 2) for i in range(15)]
    tuples = {}
    for s in scales:
        for rn, fn in rules.items():
            tuples.setdefault(tuple(max(0, fn(v * s)) for v in CC.CLASSES), []).append(f'{rn}x{s:.2f}')
    print(len(tuples), 'distinct tables from', len(scales) * len(rules), 'scale x rounding combinations')
    keys, res = list(tuples), {}
    for dr in ('rev', 'fwd'):
        R, wts, A = CR.build_wts(ROUTE, dr == 'rev', ONLY)
        for ovn in ('std', 'std+拝島'):
            prof = CR.profile(wts, {t: CR.model(CC.table(t, str(t)), ovn, A) for t in keys}, 240, 960)
            for t, pf in prof.items():
                par = CR.pareto(pf)
                for blk in ('tight', 'relaxed'):
                    c = CR.compare_claim(par, pf, claims[blk][dr])
                    res.setdefault((t, ovn), {})[(blk, dr)] = (sum(r['exact'] for r in c['rows']), c['match'])
                res[(t, ovn)][('par', dr)] = [f'{CR.hm0(d)}→{CR.hm0(a)}' for d, a in par]
    out = []
    for t in keys:
        row = {'table': list(t), 'from': tuples[t]}
        for ovn in ('std', 'std+拝島'):
            r = res[(t, ovn)]
            row[ovn] = {'tight': [r[('tight', 'rev')], r[('tight', 'fwd')]],
                        'relaxed': [r[('relaxed', 'rev')], r[('relaxed', 'fwd')]],
                        'rev': r[('par', 'rev')], 'fwd': r[('par', 'fwd')]}
        out.append(row)
    with open(os.path.join(OUT, 'scale_scan.json'), 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print('TIGHT: Pareto set identical in both directions (our overnight rule):')
    for row in out:
        a = row['std']['tight']
        if a[0][1] and a[1][1]:
            print('   ', tuple(row['table']), row['from'])
    print('RELAXED: fwd Pareto set identical (our overnight rule); rev exact pairs without / with 拝島 all-night:')
    for row in out:
        a, b = row['std']['relaxed'], row['std+拝島']['relaxed']
        if a[1][1]:
            print('   ', tuple(row['table']), row['from'], f'| rev {a[0][0]}/3 | rev with 拝島 {b[0][0]}/3 '
                  f'{" · ".join(row["std+拝島"]["rev"])}')
    both = [tuple(r['table']) for r in out if any(r[o]['relaxed'][0][1] and r[o]['relaxed'][1][1]
                                                  for o in ('std', 'std+拝島'))]
    print('RELAXED: Pareto set identical in BOTH directions under either overnight variant:', both or 'none')


def fiveclass():
    claims = CR.load_claims()
    five = [s for s, v in CC.OURS['stations'].items() if v == 5]

    def tab(extra):
        t = CC.table((2, 2, 3, 4, 5, 9), 'x')
        t.stations = dict(t.stations)
        t.stations.update(extra)
        t._c = {}
        return t
    models = {s: tab({s: 3}) for s in five}
    models['all 13 at 3'] = tab({s: 3 for s in five})
    out = {}
    for dr in ('rev', 'fwd'):
        R, wts, A = CR.build_wts(ROUTE, dr == 'rev', ONLY)
        prof = CR.profile(wts, {k: (t, A, 1515, 1695) for k, t in models.items()}, 240, 960)
        for k, pf in prof.items():
            par = CR.pareto(pf)
            c = CR.compare_claim(par, pf, claims['tight'][dr])
            out.setdefault(k, {})[dr] = (c['match'], [f'{CR.hm0(d)}→{CR.hm0(a)}' for d, a in par])
    for k, v in out.items():
        print(f"{k:14s} rev {'=' if v['rev'][0] else 'X'} fwd {'=' if v['fwd'][0] else 'X'}  "
              + ('' if v['rev'][0] else 'rev ' + ' · '.join(v['rev'][1]) + '  ')
              + ('' if v['fwd'][0] else 'fwd ' + ' · '.join(v['fwd'][1])))
    with open(os.path.join(OUT, 'tight_fiveclass.json'), 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)


def rev0508():
    R, wts, A = CR.build_wts(ROUTE, True, REQ)
    d, a = CR.pm('05:08'), 1440 + CR.pm('13:18')
    out = {}
    specs = ['u2,拝島=3,川越=3', 'u1,拝島=3,川越=3', 'u0,拝島=3,川越=3']
    prof = CR.profile(wts, {s: CR.model(s, 'std', A) for s in specs}, 240, 960)
    for s in specs:
        pf = prof[s]
        best = min(v[0] for v in pf.values() if v[0] is not None)
        print(f'{s}: f(05:08) = {CR.hm(pf[d][0])} | best arrival of any first departure {CR.hm(best)} | Pareto '
              + ' · '.join(f'{CR.hm0(x)}→{CR.hm0(y)}' for x, y in CR.pareto(pf)))
        out[s] = {'f_0508': CR.hm(pf[d][0]), 'best_any_first_departure': CR.hm(best)}
        if pf[d][0] is not None and pf[d][0] <= a:
            rows, ch = CR.describe_legs(wts[pf[d][1]], pf[d][2], CR.parse_tr(s))
            out[s]['changes_below_3'] = [f"{c['station']} {c['from_rail']}→{c['to_rail']} {c['arr'][-5:]}→{c['dep'][-5:]} "
                                         f"({c['wait']})" for c in ch if c['wait'] < 3]
            print('    changes < 3 min of that plan:', out[s]['changes_below_3'])
    st = list(dict.fromkeys(R)) + ['鶯谷', '上野', '御徒町']
    got = CR.profile(wts, {s: CR.model(f'u3,{s}=2', 'std', A) for s in st}, deps=[d])
    ok = {s: CR.hm(got[s][d][0]) for s in st if got[s][d][0] is not None and got[s][d][0] <= a}
    better = {s: CR.hm(got[s][d][0]) for s in st if got[s][d][0] is not None and got[s][d][0] < 1440 + CR.pm('15:11')}
    print(f'single stations at 2 min (3 elsewhere) that reach 13:18: {ok} of {len(st)} stations tried')
    print(f'single stations at 2 min that improve on 15:11 at all: {better}')
    out['singles_reaching_1318'], out['singles_improving'], out['n_stations_tried'] = ok, better, len(st)
    with open(os.path.join(OUT, 'relaxed_0508_extra.json'), 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd not in ('scan', 'fiveclass', 'rev0508'):
        sys.exit(__doc__)
    {'scan': scan, 'fiveclass': fiveclass, 'rev0508': rev0508}[cmd]()
