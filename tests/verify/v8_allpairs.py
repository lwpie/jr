#!/usr/bin/env python3
"""SOLVER-INDEPENDENT check of longest10 for ALL station pairs (and of the route counts).
1. own chain decomposition of the station graph -> junction multigraph (85 nodes / 116 chains)
2. brute_all.cpp enumerates EVERY simple path of that multigraph (one unpruned DFS per source) and records, per
   ordered node pair and per (first chain, last chain), the longest path and the number of paths
3. a station-pair route = [A -> junction u along A's chain] + [junction path u..v] + [v -> B along B's chain]
   (or the direct ride when A and B share a chain).  A junction path u..v can use a chain incident to u only as its
   first chain and a chain incident to v only as its last chain, so "does not use A's/B's chain" is a condition on
   (first, last) only -> every station pair is answered from the table of step 2, without the solver.
usage: python -I tests/verify/v8_allpairs.py"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # needed with python -I
from common import *

g = Graph()
errs = []
def E(*a):
    errs.append(a)
    if len(errs) <= 30: print("  ERROR", *a)
nodes, node_id, chains, where = decompose(g)
gf, of = os.path.join(WORK, "own_jgraph.txt"), os.path.join(WORK, "v8_all.txt")
with open(gf, "w") as f:
    f.write(f"{len(nodes)} {len(chains)}\n")
    for c in chains: f.write(f"{c[0]} {c[1]} {c[4]}\n")
src, exe = os.path.join(VDIR, "brute_all.cpp"), os.path.join(VDIR, "brute_all")
if not os.path.exists(exe) or os.path.getmtime(exe) < os.path.getmtime(src):
    run(["g++", "-O2", "-std=c++17", "-pthread", "-o", exe, src])
t0 = time.time()
r = run([exe, gf, of, "8"])
print(f"brute_all: {r.stderr.strip()} in {time.time()-t0:.1f}s")
tab = {}
for line in open(of):
    u, v, i, j, best, cnt = map(int, line.split())
    tab.setdefault((u, v), []).append((i, j, best, cnt))
# symmetry: every path u->v reversed is a path v->u
for (u, v), lst in tab.items():
    if sorted((j, i, b, c) for i, j, b, c in lst) != sorted(tab.get((v, u), [])): E("table not symmetric", u, v)
    for i, j, b, c in lst:
        if u not in chains[i][:2] or v not in chains[j][:2]: E("first/last chain not incident", u, v, i, j)
print(f"table: {len(tab)} ordered junction pairs, symmetric: {not errs}")

memo = {}
def ans(u, v, forb):
    k = (u, v, forb)
    if k not in memo:
        best, cnt = -1, 0
        for i, j, b, c in tab.get((u, v), ()):
            if i not in forb and j not in forb:
                cnt += c
                if b > best: best = b
        memo[k] = (best, cnt)
    return memo[k]
def terms(s):
    if s in node_id: return [(node_id[s], 0, -1, -1)]
    cid, pos = where[s]
    c = chains[cid]
    return [(c[0], pos, cid, 0), (c[1], c[4] - pos, cid, 1)]
T = [terms(s) for s in range(g.n)]
t0 = time.time()
pp = {(a, b): L for a, b, L in sql(f"select a_idx,b_idx,longest10 from '{PQ}/pairs.parquet'")}
if len(pp) != g.n * (g.n - 1) // 2: E("pairs.parquet row count")
bad = 0
mycount = {}
want_count = {(a, b) for a, b in sql(f"select a_idx,b_idx from '{PQ}/pairs.parquet' where fare_ticket=(select min(fare_ticket) from '{PQ}/pairs.parquet')")}
want_count |= {(a, b) for a, b in sql(f"select distinct a_idx,b_idx from '{PQ}/routes_ladder.parquet'")}
for a in range(g.n):
    for b in range(a + 1, g.n):
        same = a in where and b in where and where[a][0] == where[b][0]
        best, cnt = (abs(where[a][1] - where[b][1]), 1) if same else (-1, 0)
        for ua, da, ca, sa in T[a]:
            for ub, db, cb, sb in T[b]:
                if same:
                    a_low = where[a][1] < where[b][1]
                    if not ((a_low and sa == 0 and sb == 1) or (not a_low and sa == 1 and sb == 0)):
                        continue          # A has to leave away from B, B is entered from its far side
                if ua == ub:
                    L, c = 0, 1
                else:
                    L, c = ans(ua, ub, frozenset((ca, cb)) - {-1})
                    if L < 0: continue
                cnt += c
                if da + db + L > best: best = da + db + L
        if best != pp[(a, b)]:
            bad += 1
            if bad <= 10: print("  MISMATCH", g.names[a], g.names[b], "exhaustive", best, "pairs.parquet", pp[(a, b)])
        if (a, b) in want_count: mycount[(a, b)] = cnt
print(f"ALL {len(pp)} station pairs recomputed from the exhaustive table in {time.time()-t0:.1f}s ({len(memo)} distinct junction sub-queries); longest10 mismatches: {bad}")
if bad: E("longest10 mismatches", bad)
# route counts: min-fare pairs (pipeline kbest output) and ladder pairs
nc = 0
for line in open(os.path.join(ROOT, "data", "work", "p6a_out.jsonl")):
    r = json.loads(line)
    nc += 1
    if mycount[(r["u"], r["v"])] != int(r["count"]): E("count", r["u"], r["v"], mycount[(r["u"], r["v"])], r["count"])
for a, b, c in sql(f"select distinct a_idx,b_idx,pair_count from '{PQ}/routes_ladder.parquet'"):
    nc += 1
    if mycount[(a, b)] != int(c): E("ladder pair count", a, b, mycount[(a, b)], c)
print(f"route counts compared for {nc} pairs (min-fare + ladder pairs): {'all equal' if not errs else 'MISMATCH'}")
print("CHECK8", "PASS" if not errs else "FAIL")
sys.exit(0 if not errs else 1)
