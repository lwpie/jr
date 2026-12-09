#!/usr/bin/env python3
"""Check 2: re-derive dist10 / longest10 / fare from scratch for 300 random pairs
(50 same-chain, 50 with a junction station, 50 with a dead-end-branch station, 150 uniform).
longest10 is computed twice: by the solver on my own graph file, and by an independent exhaustive DFS (brute.cpp).
usage: python -I tests/verify/v2_rederive.py [seed]"""
import os, sys, time, random
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # needed with python -I
from common import *

seed = int(sys.argv[1]) if len(sys.argv) > 1 else 20261208
rnd = random.Random(seed)
g = Graph()
K, C = fare_tables()
# own chain decomposition (only used to stratify the sample)
chain_of, chains = {}, []
for s in range(g.n):
    if g.deg[s] != 2:
        for y, *_ in g.adj[s]:
            prev, cur, mem = s, y, []
            while g.deg[cur] == 2:
                mem.append(cur)
                nxt = [z for z, *_ in g.adj[cur] if z != prev][0]
                prev, cur = cur, nxt
            if mem and mem[0] not in chain_of:
                cid = len(chains)
                chains.append((s, cur, mem))
                for m in mem: chain_of[m] = cid
assert len(chain_of) == sum(1 for d in g.deg if d == 2), "some degree-2 station is on no chain (isolated ring?)"
junc = [s for s in range(g.n) if g.deg[s] >= 3]
dead = [m for (p, q, mem) in chains if g.deg[p] == 1 or g.deg[q] == 1 for m in mem] + [s for s in range(g.n) if g.deg[s] == 1]
pairs = set()
def add(a, b):
    if a != b: pairs.add((min(a, b), max(a, b)))
big = [c for c in chains if len(c[2]) >= 2]
while len(pairs) < 50:
    c = rnd.choice(big); a, b = rnd.sample(c[2], 2); add(a, b)
n_same = len(pairs)
while len(pairs) < 100:
    add(rnd.choice(junc), rnd.randrange(g.n))
while len(pairs) < 150:
    add(rnd.choice(dead), rnd.randrange(g.n))
while len(pairs) < 300:
    add(rnd.randrange(g.n), rnd.randrange(g.n))
pairs = sorted(pairs)
print(f"seed {seed}: {len(pairs)} pairs; same-chain {sum(1 for a,b in pairs if chain_of.get(a,-1)==chain_of.get(b,-2))}, "
      f"with junction {sum(1 for a,b in pairs if g.deg[a]>=3 or g.deg[b]>=3)}, with dead-end-branch station {sum(1 for a,b in pairs if a in set(dead) or b in set(dead))}")

t0 = time.time()
sv = solver_bulk(g, pairs, "v2")
t1 = time.time()
br = brute(g, pairs, "v2")
t2 = time.time()
print(f"solver {t1-t0:.1f}s, brute force {t2-t1:.1f}s; brute completed {sum(r[3] for r in br)}/{len(br)}, total paths enumerated {sum(r[1] for r in br):,}")

INF = float("inf")
pp = {(a, b): r for a, b, *r in sql(f"select a_idx,b_idx,longest10,dist10,fare_ic,fare_ticket,a,b from '{PQ}/pairs.parquet'")}
bad = 0
cache = {}
for (a, b), s_l, (b_l, b_cnt, b_nodes, b_done) in zip(pairs, sv, br):
    L, d, ic, tk, na, nb = pp[(a, b)]
    assert (na, nb) == (g.names[a], g.names[b])
    if a not in cache:
        cache[a] = (g.dijkstra(a, "e"), g.dijkstra(a, "e", allow=False), g.dijkstra(a, "e", allow=True), g.pareto(a))
    de, dk, dc, lab = cache[a]
    f = min([band(K, ceil10(dk[b]))] if dk[b] < INF else [INF])
    if dc[b] < INF: f = min(f, band(C, ceil10(dc[b])))
    for ek, fk, hk, hc in lab[b]:
        f = min(f, route_fare(ek, fk, hk, hc, K, C))
    errs = []
    if de[b] != d: errs.append(f"dist own {de[b]} vs {d}")
    if s_l != L: errs.append(f"solver {s_l} vs longest10 {L}")
    if b_done and b_l != L: errs.append(f"brute {b_l} vs longest10 {L}")
    if not b_done and b_l > L: errs.append(f"partial brute found longer {b_l} > {L}")
    if f != ic or ticket(f) != tk: errs.append(f"fare own {f}/{ticket(f)} vs {ic}/{tk}")
    if L < d: errs.append("longest < dist")
    if errs:
        bad += 1
        print("  MISMATCH", na, nb, errs)
nd = sum(r[3] for r in br)
print(f"mismatching pairs: {bad}; brute-force-confirmed longest10: {nd}/{len(pairs)}")
ok = bad == 0 and nd >= 250
print("CHECK2", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
