#!/usr/bin/env python3
"""Targeted random differential test for the F1 hop kinds of the turn-back engine (src/schedule.py):
E-in from J2 of an earlier excursion (E1) and the chained hop section -> section (E-chain, E2).

The random generator of tests/verify/attack_turnback.py almost never produces these shapes, so this script draws
cases built around them: a main line with 2-3 junctions, a short section at each (a tree network, so every simple
path is the unique shortest path), and timetables made of "stories" (feeder into a section -> chained / J2 train
into a later section -> exit train to the end of the route) plus noise trains, records that reverse at a section's
far end, linked records and limited expresses.  Each case is checked with the harness' own diff_case()
(engine vs the explicit-walk reference in mode 'walk', legality checker, every first departure, open search,
departures / options / explain, if-missed / full-slack, every --tb-require apex, two required excursions,
--tb-disable), for both directions and the four configs a/grey x forbid/allow.

  .venv/bin/python -I tests/tb_chain_fuzz.py [--n 500] [--seed 1]
Only reads tests/verify (does not modify it).  Exit status 0 = no problem.
"""
import argparse, os, random, sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(HERE, 'verify'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
import attack_turnback as A   # noqa: E402
import schedule as S          # noqa: E402


def gen(rng, idx):
    n = rng.randint(6, 8)
    main = [f'M{i}' for i in range(n)]
    segs = [(main[i], main[i + 1], rng.randint(6, 15)) for i in range(n - 1)]
    js = sorted(rng.sample(range(1, n - 1), rng.randint(2, 3)))
    if rng.random() < 0.15:
        js[-1] = n - 1
    rules, secs = [], {}
    for bi, j in enumerate(js):
        zs = [f'{"PQR"[bi]}{q}' for q in range(1, rng.randint(1, 3) + 1)]
        prev = main[j]
        for z in zs:
            segs.append((prev, z, rng.randint(3, 9)))
            prev = z
        secs[j] = [main[j]] + zs
        core = main[max(0, j - 1):j + 2]
        tail = j == n - 1
        pat = core + (['$'] if tail else [])
        if rng.random() < 0.5:
            pat = (['^'] if tail else []) + core[::-1]
        rules.append(A.rule(f'e{bi}', pat, secs[j], rng.choice(['any', 'any', 'pass']),
                            rng.choice(['a', 'a', 'a', 'grey'])))
    adj = defaultdict(dict)
    for a, b, w in segs:
        adj[a][b] = adj[b][a] = w

    def path(a, b):                         # unique path in the tree
        prev, todo = {a: None}, [a]
        while todo:
            u = todo.pop()
            for v in adj[u]:
                if v not in prev:
                    prev[v] = u
                    todo.append(v)
        p = [b]
        while p[-1] != a:
            p.append(prev[p[-1]])
        return p[::-1]

    def sec_st(j, lo=1):
        return secs[j][rng.randint(lo, len(secs[j]) - 1)]

    recs, k = [], [0]

    def train(stations, t0, force_stops=(), typ=None, p_stop=0.5):
        """stations: the full station path (may reverse only at force_stops) -> records; returns arrival time"""
        stops = {0, len(stations) - 1} | {i for i in range(1, len(stations) - 1)
                                          if stations[i] in force_stops or rng.random() < p_stop}
        for i in range(1, len(stations) - 1):          # reversal points must be stops
            if stations[i - 1] == stations[i + 1]:
                stops.add(i)
        t, st = t0, []
        for i, s in enumerate(stations):
            if i:
                t += rng.randint(2, 5)
            if i in stops:
                dw = 0 if i in (0, len(stations) - 1) else rng.choice([0, 0, 1, 2, 6])
                st.append((s, t, t + dw))
                t += dw
        k[0] += 1
        typ = typ or ('JR-East.LimitedExpress' if rng.random() < 0.05 else 'JR-East.Local')
        rail = rng.choice(['L.A', 'L.B', 'L.C'])
        if len(st) >= 3 and rng.random() < 0.2:
            cut = rng.randint(1, len(st) - 2)
            a_id, b_id = f't{k[0]}a', f't{k[0]}b'
            recs.append(A.rec(a_id, st[:cut] + [(st[cut][0], st[cut][1], st[cut][1])], rail, nxt=[b_id], typ=typ))
            recs.append(A.rec(b_id, [(st[cut][0], st[cut][2], st[cut][2])] + st[cut + 1:], rail, prv=[a_id], typ=typ))
        else:
            recs.append(A.rec(f't{k[0]}', st, rail, typ=typ))
        return t

    def walk(*pts):
        out = [pts[0]]
        for a, b in zip(pts, pts[1:]):
            out += path(a, b)[1:]
        return out
    for _ in range(rng.randint(2, 4)):              # stories
        j1, j2 = sorted(rng.sample(js, 2))
        t = 600 + rng.randint(0, 60)
        start = main[rng.randint(0, j1)] if rng.random() < 0.8 else main[0]
        if rng.random() < 0.15:                      # one record out to e1's far end, reversing there into e2
            x, y = secs[j1][-1], sec_st(j2)
            t = train(walk(start, x, y), t, force_stops=(x,), p_stop=0.3) + rng.randint(0, 8)
        else:
            x = sec_st(j1)
            t = train(walk(start, x), t) + rng.randint(0, 8)
            r = rng.random()
            if r < 0.45:                                 # chained hop (possibly with stops in between)
                y = sec_st(j2)
                if rng.random() < 0.3 and x != secs[j1][1]:          # first back inside e1, then on (E-back + chain)
                    t = train(walk(x, secs[j1][1], y), t, force_stops=(secs[j1][1],), p_stop=0.3) + rng.randint(0, 8)
                elif rng.random() < 0.3 and len(secs[j2]) > 2:      # chain, then on board further out (E-out)
                    y = secs[j2][-1]
                    t = train(walk(x, y), t, force_stops=(secs[j2][1],), p_stop=0.3) + rng.randint(0, 8)
                else:
                    t = train(walk(x, y), t, p_stop=rng.choice([0.0, 0.3, 0.7])) + rng.randint(0, 8)
            elif r < 0.75:                               # back to J1 (stop), then J2 copy / E-in from J2
                y = sec_st(j2)
                t = train(walk(x, main[j1], y), t, force_stops=(main[j1],), p_stop=0.3) + rng.randint(0, 8)
            else:                                        # back to J1, change trains, then into e2
                t = train(walk(x, main[j1]), t) + rng.randint(0, 8)
                y = sec_st(j2)
                t = train(walk(main[j1], y), t, p_stop=0.4) + rng.randint(0, 8)
        if rng.random() < 0.25 and y != secs[j2][-1]:            # on board out to the far end and back
            far = secs[j2][-1]
            t = train(walk(y, far, main[j2], main[-1]), t, force_stops=(far,)) + rng.randint(0, 8)
        else:
            q = rng.randint(j2, n - 1) if rng.random() < 0.3 else n - 1
            t = train(walk(y, main[q]), t) + rng.randint(0, 8)
            if q < n - 1:
                train(walk(main[q], main[-1]), t)
    stations = sorted(adj)
    for _ in range(rng.randint(2, 10)):            # noise
        a, b = rng.sample(stations, 2)
        train(walk(a, b), 600 + rng.randint(0, 110))
    day_sets = [(recs, 0, 'day0')]
    tcfg = {'default': rng.choice([1, 2, 3, 4]), 'stations': {}, 'pairs': []}
    for s in stations:
        if rng.random() < 0.15:
            tcfg['stations'][s] = rng.choice([0, 5, 12, 30])
    if rng.random() < 0.4:
        ws = rng.randint(620, 700)
        we = ws + rng.randint(5, 40)
    else:
        ws = we = 10 ** 6
    Aset = {s for s in stations if rng.random() < 0.5}
    return A.Case(segs, main, {'rules': rules}, day_sets, tcfg, Aset, ws, we, {}, name=f'chain{idx}')


def usage(case, st):
    for rev in (False, True):
        for mode, ov in (('grey', 'allow'), ('a', 'forbid')):
            b = A.Bench(S, case, mode, ov, rev)
            rt = b.H.route
            for d in sorted({b.H.dep[h] for h in b.H.by_from[0]}):
                res = S.search(b.H, b.EP, d, latest_board=d)
                if res['best'] is None:
                    continue
                st['feasible plans'] += 1
                hs = S.chain(res, res['besth'])
                ch = [h for h in hs if b.H.hk[h] == S.HK_CH]
                e1 = [h for h in hs if b.H.hk[h] == S.HK_IN and rt.pkind[b.H.frm[h]] == S.PK_J2]
                st['plans with E-chain'] += bool(ch)
                st['plans with E-in from J2'] += bool(e1)
                st['E-chain on board'] += sum(res['how'][h] == 0 for h in ch)
                st['E-chain after E-back on board'] += sum(res['how'][h] == 0 and b.H.hk[res['par'][h]] == S.HK_BACK
                                                           for h in ch)
                st['E-in from J2 on board'] += sum(res['how'][h] == 0 for h in e1)
                st['E-chain into pass'] += sum(rt.exc[b.H.hexc[h]].kind == 'pass' for h in ch)
                st['E-chain out of pass'] += sum(rt.exc[rt.pexc[b.H.frm[h]]].kind == 'pass' for h in ch)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--n', type=int, default=500)
    ap.add_argument('--seed', type=int, default=1)
    args = ap.parse_args(argv)
    A.REF_MODE = 'walk'
    st = defaultdict(int)
    bad = nfail = 0
    for i in range(args.n):
        rng = random.Random(args.seed * 7919 + i)
        case = gen(rng, i)
        case.name = f'seed{args.seed}/chain{i}'
        usage(case, st)
        probs = A.diff_case(S, case, deep=True, rng=rng)
        if probs:
            bad += len(probs)
            nfail += 1
            print(f'FAIL {case.name}: {len(probs)} problem(s)')
            for p in probs[:5]:
                print('     ', p[:700])
            if nfail <= 2:
                print(A.describe(case))
            if nfail >= 3:
                break
    print('usage (configs grey:allow and a:forbid, both directions):', dict(st))
    print(f'RESULT chain-fuzz: {bad} problem(s) in {args.n} cases (seed {args.seed}, reference mode walk)')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
