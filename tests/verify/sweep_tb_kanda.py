#!/usr/bin/env python3
"""Verifier: timing-free refutation of the S4 candidates that claim 神田⇄東京 (160-4-kanda), straight from the RAW
timetable parquet (own loader of sweep_tb_replay.Raw; nothing of src/ is imported).

第160条の4 (kind 'pass'): the excursion J -> apex -> J is legal only if the train that carries the rider over J into
the section, or the train that carries the rider out of the section over J, runs through J without a call.
For a candidate (route, claimed excursions) the rider's station sequence (walk) is fixed: the route with every
claimed excursion inserted.  A train hop (two consecutive calls x -> y, real path = unique shortest path or the
restated exception) can carry the rider over J without a call iff its path is a contiguous slice of the walk that
contains the walk index of J-before (entering) or J-after (leaving) strictly inside.  If NO such hop of an admissible
train exists in the whole two-day timetable, the candidate is infeasible whatever the times are.

Admissible: ltdexp 'no' = no limited express; 'tb' = a limited-express hop needs an end strictly inside an excursion
of the walk (always true for a hop into / out of the section).

Usage (project root):  .venv/bin/python -I tests/verify/sweep_tb_kanda.py
"""
import json, os, sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import sweep_tb_replay as RP   # noqa: E402  (the verifier's own raw loader)

# 2026-12-10 (c_numbers): work dir selectable (tbs = 12-08 evidence, tbs3 = corrected data)
W = os.path.join(HERE, 'work', os.environ.get('TBS_WORKDIR', 'tbs3'))
OKS, BAD = [], []


def check(name, cond, detail=''):
    (OKS if cond else BAD).append(name)
    print(('  ok   ' if cond else '  FAIL ') + name + (f'  [{detail}]' if detail else ''))


def main():
    raw = RP.Raw(os.path.join(ROOT, 'data/allnight_official.json'))
    rules = json.load(open(os.path.join(ROOT, 'data/turnback_rules.json'), encoding='utf-8'))
    inst = {i['iid']: (i, r) for r in rules['rules'] for i in r['instances']}
    # every distinct hop of the raw data: (x, y, ltd) -> count, example
    hops = defaultdict(lambda: [0, None])
    for tid, r in raw.rec.items():
        ltd = r['type'] == 'JR-East.LimitedExpress'
        st = r['stops']
        for (x, _, d), (y, a, _) in zip(st, st[1:]):
            if x in raw.adj and y in raw.adj and x != y:
                h = hops[(x, y, ltd)]
                h[0] += 1
                h[1] = h[1] or f"{r['number']} {r['name'] or ''} {x} {d // 60:02d}:{d % 60:02d}".replace('  ', ' ')
    paths = {}
    for (x, y, ltd) in hops:
        if (x, y) not in paths:
            paths[(x, y)] = raw.hop(x, y)
    n_amb = sum(1 for p in paths.values() if p is None)
    print(f'raw timetable: {len(raw.rec)} records, {len(hops)} distinct (from, to, class) hops, {n_amb} hops without a unique shortest path')
    res = {}
    for J in ('神田', '代々木'):
        through = {k: v for k, v in hops.items() if paths[k[:2]] and J in paths[k[:2]][1:-1]}
        reg = sorted({(k[0], k[1]) for k in through if not k[2]})
        ltd = sorted({(k[0], k[1]) for k in through if k[2]})
        print(f'hops running through {J} without a call: regular {len(reg)} pairs, limited express {len(ltd)} pairs')
        if J == '神田':
            print('   regular:', ', '.join(f'{x}→{y} ×{hops[(x, y, False)][0]}' for x, y in reg))
            print('   limited express:', ', '.join(f'{x}→{y} ×{hops[(x, y, True)][0]}' for x, y in ltd))
            check('the only regular (non-limited-express) hops through 神田 without a call are 上野⇄東京',
                  set(reg) == {('上野', '東京'), ('東京', '上野')}, str(reg))
        res[J] = {'regular': [f'{x}→{y}' for x, y in reg], 'ltd': [f'{x}→{y}' for x, y in ltd]}
    amb_near = [k for k, p in paths.items() if p is None and ({'神田', '東京', '秋葉原', '御茶ノ水'} & set(k))]
    check('no hop touching 東京 / 神田 / 秋葉原 / 御茶ノ水 has an ambiguous shortest path', not amb_near, amb_near[:3])

    def walk_of(R, claims):
        """claims = [(iid, apex)] -> walk, {iid: (jb, apex index, ja)}"""
        pos = {s: i for i, s in enumerate(R)}
        byj = {}
        for iid, apex in claims:
            sec = inst[iid][0]['section']
            assert RP.pattern_hits(R, list(inst[iid][0]['pattern'])), (iid, 'pattern')
            byj[pos[sec[0]]] = (iid, sec[1:sec.index(apex) + 1])
        walk, spans = [], {}
        for i, s in enumerate(R):
            walk.append(s)
            if i in byj:
                iid, z = byj[i]
                jb = len(walk) - 1
                walk += z + z[-2::-1] + [s]
                spans[iid] = (jb, jb + len(z), len(walk) - 1)
        return walk, spans

    def pass_hops(walk, spans, iid, lx):
        """admissible hops that carry the rider over J of excursion iid without a call: (entering, leaving)"""
        jb, ap, ja = spans[iid]
        inside = set()
        for a, b, c_ in spans.values():
            inside |= set(range(a + 1, c_))
        idx = defaultdict(list)
        for i, s in enumerate(walk):
            idx[s].append(i)
        ent, lea = [], []
        for (x, y, ltd), (n, ex) in hops.items():
            if ltd and lx == 'no':
                continue
            p = paths[(x, y)]
            if p is None:
                continue
            for a in idx.get(x, ()):
                b = a + len(p) - 1
                if b < len(walk) and walk[a:b + 1] == p:
                    if ltd and lx == 'tb' and a not in inside and b not in inside:
                        continue
                    if a < jb < b and jb < b <= ap:
                        ent.append((x, y, ltd, n, ex))
                    if a < ja < b and ap <= a < ja:
                        lea.append((x, y, ltd, n, ex))
        return ent, lea

    print('== S4 candidates claiming 160-4-kanda (and, for comparison, the feasible ones)')
    out = []
    for cfg in ('a-ends-no', 'a-ends-tb'):
        lx = cfg.rsplit('-', 1)[1]
        rd = json.load(open(os.path.join(ROOT, f'data/work/turnback_sweep/ridden_{cfg}.json'), encoding='utf-8'))
        for x in rd['evaluated']:
            claims = [tuple(r.split('@')) for r in x['require']]
            if not any(i == '160-4-kanda' for i, _ in claims):
                continue
            st = json.load(open(os.path.join(ROOT, x['route_file']), encoding='utf-8'))['stations']
            per = {}
            for k, R in (('fwd', st), ('rev', st[::-1])):
                walk, spans = walk_of(R, claims)
                ent, lea = pass_hops(walk, spans, '160-4-kanda', lx)
                per[k] = {'entering': sorted({f"{a}→{b}{' (ltd)' if l else ''}" for a, b, l, n, e in ent}),
                          'leaving': sorted({f"{a}→{b}{' (ltd)' if l else ''}" for a, b, l, n, e in lea})}
            possible = {k: bool(v['entering'] or v['leaving']) for k, v in per.items()}
            e = {'cfg': cfg, 'ridden_km': x['ridden10'] / 10, 'require': x['require'], 'sweep_feasible': x['feasible'],
                 'sweep_feasible_dirs': x['feasible_dirs'], 'pass_hops': per, 'pass_possible': possible}
            out.append(e)
            tag = f"{cfg} {x['ridden10'] / 10} {'+'.join(x['require'])}"
            if not x['feasible']:
                check(f'{tag}: refuted by the sweep; raw timetable has NO admissible train through 神田 into/out of the section, either direction',
                      not any(possible.values()), str(per))
            else:
                check(f'{tag}: feasible in the sweep {x["feasible_dirs"]}; a passing train exists in those directions '
                      f"({'; '.join(k + ': ' + ', '.join(per[k]['entering'] + per[k]['leaving']) for k in x['feasible_dirs'])})",
                      all(possible[k] for k in x['feasible_dirs']))
    json.dump({'through': res, 'candidates': out, 'n_ok': len(OKS), 'failed': BAD},
              open(os.path.join(W, 'kanda.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f'\n{len(OKS)} checks ok, {len(BAD)} failed -> ' + os.path.relpath(os.path.join(W, 'kanda.json'), ROOT))
    return 1 if BAD else 0


if __name__ == '__main__':
    sys.exit(main())
