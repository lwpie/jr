#!/usr/bin/env python3
"""Extra check (beyond the junction graph): the same solver binary is also run
on the full STATION graph data/sgraph.txt (751 nodes, 782 edges, frontier 9).
This validates it there with a method that shares nothing with the solver:

  for each query (u, v, F) on the station graph
    1. contract the station graph in Python: keep u, v and every node whose
       degree is not 2; each run of degree-2 stations becomes one edge whose
       weight is the sum; a run that contains a forbidden station edge is
       dropped (a simple u-v path can only use such a run as a whole, because
       its inner stations are degree-2 non-terminals); runs that return to
       their own start are dropped (never on a simple path);
    2. enumerate every simple u-v path of the contracted multigraph with
       build/brute_dfs (plain DFS): best length, exact path count, top-10.
  The solver's bulk answer, kbest count and kbest top-10 lengths on the
  UNCONTRACTED station graph must match.

  xval_sgraph.py [n_random=120] [n_from_pipeline=120] [seed=2468]
"""
import json
import multiprocessing as mp
import os
import random
import subprocess
import sys

ROOT = __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))  # project root
SG = f"{ROOT}/data/sgraph.txt"
SOLVER = f"{ROOT}/build/solver"
BRUTE = f"{ROOT}/build/brute_dfs"
W = f"{ROOT}/tests/xval/sgraph"
K = 10


def read_graph(path):
    t = open(path).read().split()
    n, m = int(t[0]), int(t[1])
    return n, [(int(t[2 + 3 * i]), int(t[3 + 3 * i]), int(t[4 + 3 * i])) for i in range(m)]


N, EDGES = read_graph(SG)
INC = [[] for _ in range(N)]
for _i, (_a, _b, _w) in enumerate(EDGES):
    INC[_a].append(_i)
    INC[_b].append(_i)


def contract(u, v, F):
    keep = [len(INC[x]) != 2 for x in range(N)]
    keep[u] = keep[v] = True
    ids = {}
    out = []
    used = [False] * len(EDGES)
    for s in range(N):
        if not keep[s]:
            continue
        for e0 in INC[s]:
            if used[e0]:
                continue
            # walk the run starting with edge e0 out of s
            x, e, tot, bad = s, e0, 0, False
            while True:
                used[e] = True
                a, b, w = EDGES[e]
                tot += w
                bad = bad or (e in F)
                x = b if a == x else a
                if keep[x]:
                    break
                e = INC[x][0] if INC[x][1] == e else INC[x][1]
            if bad or x == s:
                continue
            for y in (s, x):
                ids.setdefault(y, len(ids))
            out.append((ids[s], ids[x], tot))
    ids.setdefault(u, len(ids))
    ids.setdefault(v, len(ids))
    return len(ids), out, ids[u], ids[v]


def task(a):
    qi, (u, v, f1, f2) = a
    if u == v:
        return qi, {"best": 0, "count": "1", "top": [0]}, 0
    F = {x for x in (f1, f2) if x >= 0}
    n2, e2, cu, cv = contract(u, v, F)
    g, q, o = f"{W}/c{qi}_g.txt", f"{W}/c{qi}_q.txt", f"{W}/c{qi}_o.jsonl"
    open(g, "w").write(f"{n2} {len(e2)}\n" + "".join(f"{a} {b} {w}\n" for a, b, w in e2))
    open(q, "w").write(f"1\n{cu} {cv} -1 -1\n")
    subprocess.run([BRUTE, g, q, o, str(K), "1", "1"], check=True)
    r = json.loads(open(o).read())
    for p in (g, q, o):
        os.remove(p)
    return qi, r, n2


def main():
    n_rand = int(sys.argv[1]) if len(sys.argv) > 1 else 120
    n_pipe = int(sys.argv[2]) if len(sys.argv) > 2 else 120
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 2468
    os.makedirs(W, exist_ok=True)
    rng = random.Random(seed)
    m = len(EDGES)
    qs = []
    for i in range(n_rand):
        u, v = rng.randrange(N), rng.randrange(N)
        k = i % 3
        if i % 5 == 0:   # forbid edges touching the terminals
            F = [rng.choice(INC[u])] + ([rng.choice(INC[v])] if k == 2 else [])
            F = list(dict.fromkeys(F))
        else:
            F = rng.sample(range(m), k)
        F = F + [-1] * (2 - len(F))
        qs.append((u, v, F[0], F[1]))
    src = []
    for name in ("p3_q.txt", "p2_q.txt", "p6a_q.txt", "p6c_q.txt"):
        p = f"{ROOT}/data/work/{name}"
        if os.path.exists(p):
            src += [tuple(int(x) for x in l.split()) for l in open(p).read().splitlines()[1:] if l.strip()]
    if src:
        qs += rng.sample(src, min(n_pipe, len(src)))
    qf = f"{W}/q.txt"
    open(qf, "w").write(f"{len(qs)}\n" + "".join("%d %d %d %d\n" % q for q in qs))
    subprocess.run([SOLVER, "bulk", SG, qf, f"{W}/bulk.txt", "8"], check=True, capture_output=True)
    subprocess.run([SOLVER, "kbest", SG, qf, f"{W}/kbest.jsonl", str(K), "8"], check=True, capture_output=True)
    bulk = [int(x) for x in open(f"{W}/bulk.txt").read().split()]
    kb = [json.loads(l) for l in open(f"{W}/kbest.jsonl")]
    with mp.Pool(8) as pool:
        res = pool.map(task, list(enumerate(qs)), chunksize=1)
    bad_best = bad_cnt = bad_len = bad_path = 0
    ex = []
    for qi, r, _ in res:
        u, v, f1, f2 = qs[qi]
        F = {x for x in (f1, f2) if x >= 0}
        if bulk[qi] != r["best"]:
            bad_best += 1
            ex.append((qs[qi], bulk[qi], r["best"]))
        bad_cnt += kb[qi]["count"] != r["count"]
        bad_len += [p["len"] for p in kb[qi]["paths"]] != r["top"]
        for p in kb[qi]["paths"]:  # path validity on the station graph
            ns, es = p["nodes"], p["edges"]
            ok = (len(ns) == len(es) + 1 and ns[0] == u and ns[-1] == v and len(set(ns)) == len(ns)
                  and not (set(es) & F)
                  and all({EDGES[e][0], EDGES[e][1]} == {ns[i], ns[i + 1]} for i, e in enumerate(es))
                  and sum(EDGES[e][2] for e in es) == p["len"])
            bad_path += not ok
    print(json.dumps({
        "section": "station_graph", "queries": len(qs), "random": n_rand, "from_pipeline_files": len(qs) - n_rand,
        "bulk_vs_contracted_brute_mismatch": bad_best, "count_mismatch": bad_cnt,
        "top10_lens_mismatch": bad_len, "invalid_paths": bad_path,
        "paths_checked": sum(len(x["paths"]) for x in kb),
        "no_path": bulk.count(-1), "u_eq_v": sum(1 for q in qs if q[0] == q[1]),
        "contracted_nodes_range": [min(r[2] for r in res if r[2]), max(r[2] for r in res)],
        "max_count": max(int(r[1]["count"]) for r in res)}))
    for e in ex[:5]:
        print("MISMATCH", e)
    sys.exit(1 if bad_best + bad_cnt + bad_len + bad_path else 0)


if __name__ == "__main__":
    main()
