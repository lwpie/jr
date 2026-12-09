#!/usr/bin/env python3
"""Check 6: (a) pairs_p2.parquet == pairs_p3.parquet == pairs.parquet on all pairs (own SQL);
(b) an independent re-implementation of the class decomposition (own chain walk, own junction-graph file,
    plain-Python assembly instead of SQL) compared with pairs.parquet on ALL pairs;
(c) junction_graph.json / jgraph.txt re-derived from tokyo_segments and compared (as multisets of chains)."""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # needed with python -I
from common import *

g = Graph()
errs = []
def E(*a):
    errs.append(a)
    if len(errs) <= 30: print("  ERROR", *a)

# ---- (a)
n_all = g.n * (g.n - 1) // 2
r = sql(f"""select count(*), count(*) filter (where p2.longest10 is distinct from p3.longest10_cls),
                   count(*) filter (where p.longest10 is distinct from p2.longest10), count(p2.a_idx), count(p3.a_idx), count(p.a_idx),
                   count(*) filter (where p.a_idx >= p.b_idx)
            from '{PQ}/pairs.parquet' p full join '{PQ}/pairs_p2.parquet' p2 using (a_idx,b_idx)
                 full join '{PQ}/pairs_p3.parquet' p3 using (a_idx,b_idx)""")[0]
print(f"(a) rows {r[0]} (expected {n_all}); P2!=P3: {r[1]}; pairs!=P2: {r[2]}; row counts p2/p3/pairs: {r[3]}/{r[4]}/{r[5]}")
if r[0] != n_all or r[1] or r[2] or not (r[3] == r[4] == r[5] == n_all) or r[6]: E("P2/P3/pairs disagree", r)

# ---- own chain decomposition
node_id, nodes = {}, []
for s in range(g.n):
    if g.deg[s] != 2:
        node_id[s] = len(nodes); nodes.append(s)
chains = []           # (pnode, qnode, [interior stations in order p->q], [cumulative pos of each interior], total len)
where = {}            # interior station -> (chain id, pos)
for s in nodes:
    for y, e, *_ in g.adj[s]:
        prev, cur, pos, mem, mpos = s, y, e, [], []
        while g.deg[cur] == 2:
            mem.append(cur); mpos.append(pos)
            (n1, e1, *_), (n2, e2, *_) = g.adj[cur]
            prev, cur, pos = (cur, n1, pos + e1) if n1 != prev else (cur, n2, pos + e2)
        # every chain is met from both ends: keep the direction with the smaller (start, first hop) key
        key_fwd, key_bwd = (s, mem[0] if mem else cur), (cur, mem[-1] if mem else s)
        if key_fwd < key_bwd or (key_fwd == key_bwd):
            if key_fwd == key_bwd and any(c[0] == node_id[s] and c[1] == node_id[cur] and not c[2] for c in chains):
                continue
            cid = len(chains)
            chains.append((node_id[s], node_id[cur], mem, mpos, pos))
            for m, p in zip(mem, mpos): where[m] = (cid, p)
assert len(where) + len(nodes) == g.n, "station on no chain"
assert sum(c[4] for c in chains) == sum(e[2] for e in g.edges), "chain lengths do not add up to the network length"
print(f"own decomposition: {len(nodes)} nodes, {len(chains)} chains, {sum(1 for c in chains if c[0]==c[1])} loop chains")

# ---- (c) compare with the pipeline's junction graph files
J = json.load(open(os.path.join(ROOT, "data", "junction_graph.json")))
def canon(pn, qn, names, L):
    a, b = (pn, tuple(names), qn), (qn, tuple(reversed(names)), pn)
    return min(a, b) + (L,)
mine = sorted(canon(g.names[nodes[c[0]]], g.names[nodes[c[1]]], [g.names[m] for m in c[2]], c[4]) for c in chains)
theirs = sorted(canon(J["nodes"][c["p"]], J["nodes"][c["q"]], [s["name"] for s in c["stations"][1:-1]], c["len"]) for c in J["chains"])
if mine != theirs: E("junction_graph.json chains differ from my decomposition")
if sorted(J["nodes"]) != sorted(g.names[s] for s in nodes): E("junction nodes differ")
jl = open(os.path.join(ROOT, "data", "jgraph.txt")).read().split("\n")
hdr = jl[0].split()
if (int(hdr[0]), int(hdr[1])) != (len(J["nodes"]), len(J["chains"])): E("jgraph header")
for c, line in zip(J["chains"], jl[1:]):
    u, v, w = map(int, line.split())
    if {u, v} != {c["p"], c["q"]} or w != c["len"]: E("jgraph.txt edge differs from chain", c["id"])
    for s in c["stations"]:
        pass
    # station positions inside the chain
    acc, ok = 0, c["stations"][0]["pos"] == 0
    for x, y in zip(c["stations"], c["stations"][1:]):
        acc += g.km10(g.idx[x["name"]], g.idx[y["name"]])
        ok = ok and y["pos"] == acc
    if not ok or acc != c["len"]: E("chain positions", c["id"])
print(f"(c) junction_graph.json / jgraph.txt consistent with my own decomposition: {not errs}")

# ---- (b) own class decomposition
gf = os.path.join(WORK, "own_jgraph.txt")
with open(gf, "w") as f:
    f.write(f"{len(nodes)} {len(chains)}\n")
    for c in chains: f.write(f"{c[0]} {c[1]} {c[4]}\n")
def terms(s):
    """ways to leave station s: (junction node reached, km to it, chain used or -1, side: 0 = towards p, 1 = towards q, -1 = is a node)"""
    if s in node_id: return [(node_id[s], 0, -1, -1)]
    cid, pos = where[s]
    c = chains[cid]
    return [(c[0], pos, cid, 0), (c[1], c[4] - pos, cid, 1)]
T = [terms(s) for s in range(g.n)]
qid, qlist = {}, []
def Q(u, v, f):
    if u > v: u, v = v, u
    k = (u, v) + f
    if k not in qid:
        qid[k] = len(qlist); qlist.append(k)
    return qid[k]
t0 = time.time()
plan = []    # per pair: (direct, [(dsum, query id or -1)])
for a in range(g.n):
    for b in range(a + 1, g.n):
        direct, opts = -1, []
        same = a in where and b in where and where[a][0] == where[b][0]
        if same:
            direct = abs(where[a][1] - where[b][1])
        for ua, da, ca, sa in T[a]:
            for ub, db, cb, sb in T[b]:
                if same:
                    # A must leave AWAY from B, and B must be entered from the far side
                    a_low = where[a][1] < where[b][1]
                    if not ((a_low and sa == 0 and sb == 1) or (not a_low and sa == 1 and sb == 0)):
                        continue
                forb = tuple(sorted({ca, cb} - {-1}))
                forb = forb + (-1,) * (2 - len(forb))
                opts.append((da + db, -1 if ua == ub else Q(ua, ub, forb)))
        plan.append((a, b, direct, opts))
qf, of = os.path.join(WORK, "v6_q.txt"), os.path.join(WORK, "v6_o.txt")
with open(qf, "w") as f:
    f.write(f"{len(qlist)}\n")
    for u, v, f1, f2 in qlist: f.write(f"{u} {v} {f1} {f2}\n")
run([SOLVER, "bulk", gf, qf, of, "8"])
ans = [int(x) for x in open(of).read().split()]
assert len(ans) == len(qlist)
pp = {(a, b): L for a, b, L in sql(f"select a_idx,b_idx,longest10 from '{PQ}/pairs.parquet'")}
bad = 0
for a, b, direct, opts in plan:
    best = direct
    for dsum, q in opts:
        if q < 0: best = max(best, dsum)
        elif ans[q] >= 0: best = max(best, dsum + ans[q])
    if best != pp[(a, b)]:
        bad += 1
        if bad <= 10: print("  MISMATCH", g.names[a], g.names[b], best, pp[(a, b)])
print(f"(b) own class decomposition: {len(qlist)} junction-graph queries, {len(plan)} pairs, {time.time()-t0:.1f}s; mismatches vs pairs.parquet: {bad}")
if bad: E("own class decomposition disagrees", bad)
if len(plan) != n_all: E("pair count")
print("CHECK6", "PASS" if not errs else "FAIL")
sys.exit(0 if not errs else 1)
