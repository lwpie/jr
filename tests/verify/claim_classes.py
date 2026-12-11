#!/usr/bin/env python3
"""Transfer tables derived from the project's researched table (data/transfer_times.json) CLASS BY CLASS, against both
blocks of the claim.  A table is written (a, b, c, d, e, f) = the minutes used where the researched table has
4 (default), 5 (品川 新宿 横浜 千葉 立川 八王子 橋本 日暮里 南浦和 武蔵浦和 新松戸 川崎 高崎), 6 (浜川崎 小山, 鶴見 鶴見線), 7 (大宮),
10 (東京 総武快速, 武蔵小杉 南武⇄横須賀/湘南新宿) and 18 (東京 京葉線).  Explicit-walk reference only (claim_ref.py).

Usage (project root):  .venv/bin/python -I tests/verify/claim_classes.py 'NAME=a,b,c,d,e,f' ... [--overnight std,std+拝島]
        [--tb only:160-2-1@東京+160-4-yoyogi@新宿] [--out FILE.json]
"""
import argparse, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import claim_ref as CR  # noqa: E402
# overnight spec 'std' in these research scripts means the announced all-night sections only (their labels say
# 'without 拝島'; 'std+拝島' adds it): no overnight-wait policy station unless --night-extra-stations asks for one
# (2026-12-11; claim_ref.data() otherwise adds the stations data/night_wait_extra.json enables)
CR._XS[0] = []

OURS = json.load(open(CR.OURS, encoding='utf-8'))
CLASSES = (4, 5, 6, 7, 10, 18)


def table(vals, name):
    m = dict(zip(CLASSES, vals))
    cfg = {'default': m[OURS['default']], 'stations': {s: m[v] for s, v in OURS['stations'].items()},
           'pairs': [dict(p, minutes=m[p['minutes']]) for p in OURS['pairs']]}
    return CR.Tr(cfg, None, name=name)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('tables', nargs='+')
    ap.add_argument('--overnight', default='std')
    ap.add_argument('--tb', default='only:160-2-1@東京+160-4-yoyogi@新宿')
    ap.add_argument('--route', default='out/routes/mf002.json')
    ap.add_argument('--out')
    ap.add_argument('--night-extra-stations', default='none',
                    help="overnight-wait extra stations added to 'std' (comma list or 'none'; default none)")
    args = ap.parse_args()
    CR._XS[0] = CR.NP.parse_override(args.night_extra_stations)
    claims = CR.load_claims()
    tabs = {}
    for t in args.tables:
        name, _, v = t.rpartition('=')
        vals = tuple(int(x) for x in v.split(','))
        tabs[f'{name or "t"} ({",".join(map(str, vals))})'] = table(vals, name)
    res = {}
    for ovn in args.overnight.split(','):
        cells = {k: {} for k in tabs}
        for dr in ('rev', 'fwd'):
            R, wts, A = CR.build_wts(args.route, dr == 'rev', args.tb)
            prof = CR.profile(wts, {k: CR.model(t, ovn, A) for k, t in tabs.items()}, 240, 960)
            for k, pf in prof.items():
                par = CR.pareto(pf)
                c = {'pareto': [f'{CR.hm0(d)}→{CR.hm0(a)}' for d, a in par]}
                for blk in ('tight', 'relaxed'):
                    cc = CR.compare_claim(par, pf, claims[blk][dr])
                    c[blk] = {'n_exact': sum(r['exact'] for r in cc['rows']), 'n': len(cc['rows']), 'match': cc['match']}
                cells[k][dr] = c
        for k, c in cells.items():
            s = lambda blk: ' '.join(f"{dr} {c[dr][blk]['n_exact']}/{c[dr][blk]['n']}{'=' if c[dr][blk]['match'] else ' '}"
                                     for dr in ('rev', 'fwd'))
            print(f"{ovn:9s} {k:40s} tight {s('tight')} | relaxed {s('relaxed')} | rev {' · '.join(c['rev']['pareto'])} "
                  f"| fwd {' · '.join(c['fwd']['pareto'])}", flush=True)
            res[f'{ovn}|{k}'] = c
    if args.out:
        old = json.load(open(args.out, encoding='utf-8')) if os.path.exists(args.out) else {}
        old.update(res)
        with open(args.out, 'w', encoding='utf-8') as f:
            json.dump(old, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == '__main__':
    sys.exit(main())
