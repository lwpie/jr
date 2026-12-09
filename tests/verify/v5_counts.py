#!/usr/bin/env python3
"""Check 5 (+ k-best completeness): for ALL minimum-fare pairs
  * exhaustive DFS (brute.cpp): longest route, exact number of simple routes, exact length distribution of the top routes
  * solver kbest with endpoints SWAPPED: count and top-K lengths must equal the forward run / the brute force
  * exact global ranking: is routes_minfare.parquet really the top-N list? exact #routes within 1/5/20 km of the champion
  * a second, pure-Python DFS for 5 pairs (3 trivial, 2 with ~3 million routes)
usage: python -I tests/verify/v5_counts.py [--pydfs N] [--k K]"""
import argparse, json, os, sys, time
from multiprocessing import Pool
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # needed with python -I
from common import *

ap = argparse.ArgumentParser()
ap.add_argument("--pydfs", type=int, default=2, help="number of non-trivial pairs for the pure-Python DFS (about 5 min each, run in parallel)")
ap.add_argument("--k", type=int, default=100)
A = ap.parse_args()
g = Graph()
errs = []
def E(*a):
    errs.append(a)
    if len(errs) <= 30: print("  ERROR", *a)

minf = sql(f"select min(fare_ticket) from '{PQ}/pairs.parquet'")[0][0]
mp = sql(f"select a_idx,b_idx,longest10,dist10 from '{PQ}/pairs.parquet' where fare_ticket={minf} order by 1,2")
pairs = [(a, b) for a, b, *_ in mp]
champ = max(r[2] for r in mp)
print(f"min ticket {minf}: {len(pairs)} pairs, champion {champ/10:.1f} km")

# ---- python DFS (independent of brute.cpp): contraction + DFS written separately
def py_count(args):
    u, v = args
    keep = [i for i in range(g.n) if g.deg[i] != 2 or i in (u, v)]
    kid = {s: k for k, s in enumerate(keep)}
    adj = [[] for _ in keep]
    for s in keep:
        for y, e, *_ in g.adj[s]:
            prev, cur, w = s, y, e
            while cur not in kid:
                (n1, e1, *_), (n2, e2, *_) = g.adj[cur]
                prev, cur, w = (cur, n1, w + e1) if n1 != prev else (cur, n2, w + e2)
            if cur != s:
                adj[kid[s]].append((kid[cur], w))
    nbm = [0] * len(keep)
    for k, lst in enumerate(adj):
        for y, _ in lst: nbm[k] |= 1 << y
    T = kid[v]; tb = 1 << T
    cnt = 0; best = -1
    def ok(x, vis):
        seen = 1 << x; fr = seen
        while fr:
            nx = 0
            while fr:
                low = fr & -fr
                nx |= nbm[low.bit_length() - 1]
                fr ^= low
            nx &= ~vis & ~seen
            if nx & tb: return True
            seen |= nx; fr = nx
        return False
    stack = [(kid[u], 1 << kid[u], 0)]
    while stack:
        x, vis, L = stack.pop()
        if x == T:
            cnt += 1
            if L > best: best = L
            continue
        for y, w in adj[x]:
            b = 1 << y
            if vis & b: continue
            if y == T or ok(y, vis | b):
                stack.append((y, vis | b, L + w))
    return u, v, best, cnt

if __name__ == "__main__":
    t0 = time.time()
    res, hist = brute(g, pairs, "v5", hist=(champ - 200, 600))
    print(f"brute force over {len(pairs)} pairs: {time.time()-t0:.1f}s, {sum(r[1] for r in res):,} routes enumerated, all complete: {all(r[3] for r in res)}")
    if not all(r[3] for r in res): E("brute force incomplete")
    bcount = {p: r[1] for p, r in zip(pairs, res)}
    for (a, b, L, d), r in zip(mp, res):
        if r[0] != L: E("longest10 brute", g.names[a], g.names[b], r[0], L)

    # ---- pipeline's forward kbest output
    fwd = {}
    pf = os.path.join(ROOT, "data", "work", "p6a_out.jsonl")
    for line in open(pf):
        r = json.loads(line)
        fwd[(r["u"], r["v"])] = r
    if set(fwd) != set(pairs): E("p6a_out.jsonl pair set differs")
    # ---- my own kbest run with swapped endpoints
    t0 = time.time()
    rev = solver_kbest(g, [(b, a) for a, b in pairs], "v5rev", A.k)
    print(f"solver kbest K={A.k} with swapped endpoints: {time.time()-t0:.1f}s")
    n_trunc = 0
    for (a, b), r, h in zip(pairs, rev, hist):
        if (r["u"], r["v"]) != (b, a): E("kbest order"); continue
        c_rev, c_fwd, c_br = int(r["count"]), int(fwd[(a, b)]["count"]), bcount[(a, b)]
        if not (c_rev == c_fwd == c_br): E("count", g.names[a], g.names[b], "swapped", c_rev, "forward", c_fwd, "brute", c_br)
        exp = []
        for L, c in h:
            exp += [L] * c
        lr = [p["len"] for p in r["paths"]]
        lf = [p["len"] for p in fwd[(a, b)]["paths"]]
        k = min(A.k, c_br)
        kf = min(len(lf), k)
        if len(lr) != k: E("kbest returned", len(lr), "paths, expected", k)
        if lr != exp[:k]: E("kbest (swapped) lengths differ from exhaustive distribution", g.names[a], g.names[b])
        if lf[:kf] != exp[:kf]: E("pipeline kbest lengths differ from exhaustive distribution", g.names[a], g.names[b])
        seen = set()
        for p in r["paths"]:
            st = p["nodes"]
            if st[0] != b or st[-1] != a or len(set(st)) != len(st) or sum(g.km10(x, y) for x, y in zip(st, st[1:])) != p["len"]: E("bad kbest path")
            seen.add(tuple(st))
        if len(seen) != len(r["paths"]): E("kbest duplicate paths")
        if {tuple(reversed(p["nodes"])) for p in r["paths"] if p["len"] > lr[-1]} != {tuple(p["nodes"]) for p in fwd[(a, b)]["paths"] if p["len"] > lr[-1]} and len(lf) == len(lr):
            E("forward and swapped kbest path sets differ (above the tie at rank K)", g.names[a], g.names[b])
        n_trunc += c_br > A.k
    tot = sum(bcount.values())
    print(f"counts: forward == swapped == brute for all pairs: {not errs}; total {tot:,}; champion pair {max(zip((r[2] for r in mp), (bcount[(r[0], r[1])] for r in mp)))[1]:,}; pairs with more than K routes: {n_trunc}")

    # ---- exact global ranking from the exhaustive length distributions
    allh = {}
    for h in hist:
        for L, c in h: allh[L] = allh.get(L, 0) + c
    within = {w: sum(c for L, c in allh.items() if L >= champ - w) for w in (10, 50, 200)}
    print("EXACT number of min-fare routes within 1 / 5 / 20 km of the champion:", within[10], "/", within[50], "/", within[200])
    rm = sql(f"select rank,total10,a_idx,b_idx from '{PQ}/routes_minfare.parquet' order by rank")
    N = len(rm)
    exact = []
    for L in sorted(allh, reverse=True):
        exact += [L] * allh[L]
        if len(exact) >= N: break
    # (each pair's distribution is exact down to champ-200 and for at least its top 600 routes, so the top N<=600 is exact)
    got = [r[1] for r in rm]
    first_bad = next((k for k in range(N) if got[k] != exact[k]), None)
    print(f"routes_minfare.parquet: {N} routes; exact length of rank {N}: {exact[N-1]/10:.1f} km, file has {got[-1]/10:.1f} km")
    if first_bad is not None:
        E(f"routes_minfare is NOT the true top-{N}: first wrong rank {first_bad+1} (file {got[first_bad]/10:.1f} km, exact {exact[first_bad]/10:.1f} km)")
    # per pair: how many routes are >= the true N-th length (needed K)
    thr = exact[N - 1]
    need = sorted(((sum(c for L, c in h if L >= thr), p) for p, h in zip(pairs, hist)), reverse=True)[:5]
    print(f"routes per pair with length >= true rank-{N} length ({thr/10:.1f} km):", [(g.names[p[0]] + "-" + g.names[p[1]], n) for n, p in need])
    m6 = json.load(open(os.path.join(PQ, "p6_meta.json")))
    if int(m6["all_pairs_count"]) != tot: E("p6_meta all_pairs_count", m6["all_pairs_count"], tot)
    for w in (10, 50, 200):
        v = m6["within"][str(w)]
        if v.get("exact", True) and v["n_routes"] != within[w]: E(f"p6_meta within {w}: {v['n_routes']} claimed exact, true {within[w]}")
        if not v.get("exact", True): print(f"  note: p6_meta within[{w}] = {v['n_routes']} is flagged as a lower bound; exact value is {within[w]}")

    # ---- pure-Python DFS on 5 pairs
    triv = [p for p in pairs if bcount[p] == 1][:2]
    two = sql(f"select a_idx,b_idx from '{PQ}/pairs.parquet' where a in ('岡谷','塩尻') and b in ('岡谷','塩尻')")
    nontriv = sorted((c, p) for p, c in bcount.items() if c > 2)[:A.pydfs]
    job = triv + [tuple(two[0])] + [p for _, p in nontriv]
    t0 = time.time()
    with Pool(min(len(job), 6)) as pool:
        out = pool.map(py_count, job)
    two_b = brute(g, [tuple(two[0])], "v5two")[0]
    kb2 = solver_kbest(g, [tuple(two[0])], "v5two", 5)[0]
    for u, v, best, cnt in out:
        ref = bcount.get((u, v), two_b[1])
        refL = dict(((a, b), L) for a, b, L, d in mp).get((u, v), two_b[0])
        print(f"  python DFS {g.names[u]}-{g.names[v]}: {cnt:,} routes, longest {best/10:.1f} km (brute.cpp: {ref:,})")
        if cnt != ref or best != refL: E("python DFS disagrees", u, v, cnt, ref, best, refL)
    if int(kb2["count"]) != two_b[1]: E("kbest count for 岡谷-塩尻", kb2["count"], two_b[1])
    print(f"python DFS: {time.time()-t0:.1f}s")
    print(f"errors: {len(errs)}")
    print("CHECK5", "PASS" if not errs else "FAIL")
    sys.exit(0 if not errs else 1)
