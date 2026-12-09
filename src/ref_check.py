#!/usr/bin/env python3
"""Independent reference checker for the longest-simple-path QUERY problem.

QUERY: multigraph G (parallel edges allowed, no self loops), query (u, v, F)
with |F| <= 2 forbidden edge ids.  Answer = max total weight of a simple
u-v path in G - F; 0 if u == v; -1 if no path exists.

Method A (ilp):  MILP via scipy.optimize.milp (HiGHS) with lazy generalized
                 subtour elimination constraints (GSEC).  HiGHS alone proved
                 unreliable on these models, so reachability is decided by
                 BFS, the model is first restricted to nodes that can lie on
                 a u-v path, it is solved under two HiGHS settings, and the
                 answer is the longest path that passes an explicit check
                 (see the note above MILP_OPTION_SETS).
Method B (dfs):  exhaustive DFS enumeration of all simple u-v paths
                 (max length, exact count, top-K lengths).

CLI:
  ref_check.py ilp <graph.txt> <queries.txt> <out.txt> [--sample N --seed S] [--jobs J]
                   (out: "index answer" per line; "index NA" if HiGHS gave no answer)
  ref_check.py dfs <graph.txt> <queries.txt> <out.jsonl> <K>
  ref_check.py gen <graph.txt> <Q> <seed> <queries_out.txt>     (random queries)
  ref_check.py selftest [--graphs G] [--seed S]
"""
import sys
import os
import json
import time
import heapq
import random
import argparse
import warnings
import multiprocessing as mp

import numpy as np
from scipy.optimize import milp, LinearConstraint, Bounds
from scipy.sparse import coo_matrix


# ----------------------------------------------------------------- I/O
def read_graph(path):
    with open(path) as f:
        toks = f.read().split()
    n, m = int(toks[0]), int(toks[1])
    edges = []
    for i in range(m):
        a, b, w = int(toks[2 + 3 * i]), int(toks[3 + 3 * i]), int(toks[4 + 3 * i])
        edges.append((a, b, w))
    return n, edges


def read_queries(path):
    with open(path) as f:
        toks = f.read().split()
    q = int(toks[0])
    out = []
    for i in range(q):
        u, v, f1, f2 = (int(t) for t in toks[1 + 4 * i: 5 + 4 * i])
        F = frozenset(x for x in (f1, f2) if x >= 0)
        out.append((u, v, F))
    return out


# ----------------------------------------------------------------- Method A: ILP
# REVIEW NOTE -- a single HiGHS solve is not trusted here.
# scipy 1.18.1 bundles HiGHS 1.12.0.  On real-graph models it returned status
# "Optimal" with a value BELOW a known feasible path under every option set
# that was tried (true values confirmed by exhaustive DFS and the frontier DP;
# tests/xval_highs_repro.py replays the first three cases):
#   defaults, cuts pooled over queries : (47,36,{}) 12297 vs 12401,
#                                        (59,7,{43,110}) 7702 vs 8641,
#                                        (16,82,{}) 10062 vs 10142
#   presolve off, pooled cuts          : (84,58,{49,92}) 9649 vs 9660
#   presolve off + mip_feasibility_tolerance 1e-9, no pooling
#                                      : (56,20,{75}) 9695 vs 9696
# In addition the default relative MIP gap (1e-4) lets HiGHS stop at a path
# 0.01% shorter than the optimum; reproduced with weights ~10^6 (6000008
# returned, 6000011 true).  On the real graph that is one whole unit: about
# 3% of random queries have a longest path over 10^4 units and a second-best
# exactly one unit shorter.
#
# What the reference does about it:
#   1. u == v and "v not reachable from u" are answered by BFS, without HiGHS.
#   2. Nodes that provably lie on no simple u-v path are removed first
#      (usable_nodes).  This keeps heavy cycles in unrelated parts of the
#      network out of the model; without it some queries needed hundreds of
#      lazy-cut rounds (minutes) when u and v sit in a small side branch.
#   3. Every returned length belongs to a path that is re-checked edge by edge
#      (_is_simple_path), so an answer can be too small but never too large.
#   4. The lazy-cut loop is run once per entry of MILP_OPTION_SETS (HiGHS
#      presolve on and off, both with mip_rel_gap = 0) and the longest checked
#      path wins.  In every failure listed above the other setting was right.
#      Disagreements are counted in STATS and reported on stderr.
#   5. The CLI "ilp" mode does not pool cuts across queries any more: pooled
#      models (hundreds to thousands of extra rows) were where most failures
#      occurred, and pooling made answers depend on worker scheduling.
MILP_OPTION_SETS = [
    {"mip_rel_gap": 0.0, "time_limit": 300.0},
    {"mip_rel_gap": 0.0, "time_limit": 300.0, "presolve": False},
]
STATS = {"queries": 0, "portfolio_disagreements": 0, "option_set_failures": 0}


def _adjacency(n, edges, F):
    adj = [[] for _ in range(n)]
    for i, (a, b, _) in enumerate(edges):
        if i not in F:
            adj[a].append(b)
            adj[b].append(a)
    return adj


def _reach(adj, s, banned=-1):
    """Nodes reachable from s without passing through node `banned`."""
    seen = [False] * len(adj)
    seen[s] = True
    st = [s]
    while st:
        x = st.pop()
        for y in adj[x]:
            if y != banned and not seen[y]:
                seen[y] = True
                st.append(y)
    return seen


def _reachable(n, edges, u, v, F):
    return _reach(_adjacency(n, edges, F), u)[v]


def usable_nodes(n, edges, u, v, F):
    """Nodes that may lie on a simple u-v path of G - F (None if there is none).

    A node w on a simple u-v path has two arms, one to u and one to v, that
    meet only in w.  Deleting any other single node c destroys at most one
    arm, so w still reaches u or v (if c is u it reaches v, if c is v it
    reaches u).  Nodes failing this test for some c are dropped.  The test is
    only used in that direction (it never drops a node of a u-v path), so it
    cannot change the answer; it just shrinks the model.
    """
    adj = _adjacency(n, edges, F)
    keep = _reach(adj, u)
    if not keep[v]:
        return None
    for c in range(n):
        if c == u:
            r = _reach(adj, v, banned=u)
        elif c == v:
            r = _reach(adj, u, banned=v)
        else:
            ra = _reach(adj, u, banned=c)
            rb = _reach(adj, v, banned=c)
            r = [a or b for a, b in zip(ra, rb)]
        for w in range(n):
            if w != c and not r[w]:
                keep[w] = False
    keep[u] = keep[v] = True
    return keep


def ilp_query(n, edges, u, v, F, cut_pool=None, return_path=False, nogoods=None,
              option_sets=None, reduce=True):
    """Max-weight simple u-v path by MILP with lazy GSECs.

    Variables: x_e (usable edges), y_k (all nodes; y_u = y_v = 1 fixed).
      deg(u) = 1, deg(v) = 1, deg(k) = 2 y_k for k not in {u, v}.
    GSEC for node set S with u, v not in S and any k in S:
      sum_{e in E(S)} x_e <= sum_{j in S} y_j - y_k
    (a path restricted to S is a linear forest).  Valid for every query with
    u, v not in S, so cuts may be shared across queries via cut_pool.

    nogoods: optional list of edge-id lists, each a simple u-v path P to
    exclude with  sum_{e in P} x_e <= |P| - 1.  A simple u-v path cannot
    contain another u-v path as a proper subset, so each cut removes exactly
    that one path.  Used to re-derive the k-th longest path independently.

    option_sets: HiGHS option dicts to run (default MILP_OPTION_SETS); the
    longest checked path over all of them is returned.  See the note above.
    Returns -1 only if BFS finds no path (or, with nogoods, if every remaining
    path is excluded).
    """
    if u == v:
        return (0, [u]) if return_path else 0
    keep = usable_nodes(n, edges, u, v, F)
    if keep is None:  # BFS: v is not reachable from u in G - F
        return (-1, None) if return_path else -1
    if not reduce:
        keep = [True] * n
    allowed = [i for i, (a, b, _) in enumerate(edges) if i not in F and keep[a] and keep[b]]
    best, results = (-1, None), []
    for opts in (MILP_OPTION_SETS if option_sets is None else option_sets):
        try:
            r = _ilp_lazy(n, edges, u, v, F, allowed, cut_pool, nogoods, opts)
        except RuntimeError as exc:
            STATS["option_set_failures"] += 1
            print(f"ref_check: option set {opts} failed on ({u},{v},{sorted(F)}): {exc}",
                  file=sys.stderr)
            continue
        results.append(r[0])
        if r[0] > best[0]:
            best = r
    STATS["queries"] += 1
    if not results:
        raise RuntimeError(f"every HiGHS option set failed on ({u},{v},{sorted(F)})")
    if len(set(results)) > 1:
        STATS["portfolio_disagreements"] += 1
        print(f"ref_check: HiGHS option sets disagree on ({u},{v},{sorted(F)}): {results}; "
              f"keeping the longest checked path", file=sys.stderr)
    if best[0] < 0 and not nogoods:
        raise RuntimeError(f"milp says infeasible but a {u}-{v} path exists")
    return best if return_path else best[0]


def _ilp_lazy(n, edges, u, v, F, allowed, cut_pool, nogoods, options):
    """One lazy-cut loop under one HiGHS option set -> (length, edge ids) or (-1, None)."""
    ne = len(allowed)
    nv = ne + n
    eidx = {e: j for j, e in enumerate(allowed)}
    c = np.zeros(nv)
    for j, e in enumerate(allowed):
        c[j] = -edges[e][2]
    lb = np.zeros(nv)
    ub = np.ones(nv)
    lb[ne + u] = ub[ne + u] = 1.0
    lb[ne + v] = ub[ne + v] = 1.0

    # degree equalities
    rows, cols, vals = [], [], []
    for j, e in enumerate(allowed):
        a, b, _ = edges[e]
        rows += [a, b]
        cols += [j, j]
        vals += [1.0, 1.0]
    rhs_lo = np.zeros(n)
    rhs_hi = np.zeros(n)
    for k in range(n):
        if k == u or k == v:
            rhs_lo[k] = rhs_hi[k] = 1.0
        else:
            rows.append(k)
            cols.append(ne + k)
            vals.append(-2.0)
    # no-good cuts (extra rows n, n+1, ...): exclude given u-v paths
    n_base = n
    for P in (nogoods or []):
        P = sorted(set(P))
        if any(e not in eidx for e in P):
            continue  # that path uses an unusable edge: already excluded
        for e in P:
            rows.append(n_base)
            cols.append(eidx[e])
            vals.append(1.0)
        rhs_lo = np.append(rhs_lo, -np.inf)
        rhs_hi = np.append(rhs_hi, len(P) - 1.0)
        n_base += 1
    base = (rows, cols, vals, rhs_lo, rhs_hi)

    cuts = []  # list of (frozenset S, k)
    if cut_pool is not None:
        for (S, k) in cut_pool:
            if u not in S and v not in S:
                cuts.append((S, k))

    # incidence for cut construction
    def cut_row(S, k):
        cidx, cval = [], []
        for j, e in enumerate(allowed):
            a, b, _ = edges[e]
            if a in S and b in S:
                cidx.append(j)
                cval.append(1.0)
        for s in S:
            if s != k:
                cidx.append(ne + s)
                cval.append(-1.0)
        return cidx, cval

    integrality = np.ones(nv)
    while True:
        r, cl, vl = list(base[0]), list(base[1]), list(base[2])
        lo = list(base[3])
        hi = list(base[4])
        row = n_base
        for (S, k) in cuts:
            ci, cv = cut_row(S, k)
            r += [row] * len(ci)
            cl += ci
            vl += cv
            lo.append(-np.inf)
            hi.append(0.0)
            row += 1
        A = coo_matrix((vl, (r, cl)), shape=(row, nv)).tocsr()
        with warnings.catch_warnings():
            # scipy warns about options it passes to HiGHS verbatim
            warnings.simplefilter("ignore", RuntimeWarning)
            res = milp(c, constraints=LinearConstraint(A, lo, hi),
                       integrality=integrality, bounds=Bounds(lb, ub),
                       options=dict(options))
        if res.status == 2:  # infeasible
            return -1, None
        if res.status != 0 or res.x is None:
            raise RuntimeError(f"milp failed status={res.status} msg={res.message}")
        x = res.x
        chosen = [allowed[j] for j in range(ne) if x[j] > 0.5]
        # components of chosen edges
        par = list(range(n))

        def find(a):
            while par[a] != a:
                par[a] = par[par[a]]
                a = par[a]
            return a
        touched = set()
        for e in chosen:
            a, b, _ = edges[e]
            touched.add(a)
            touched.add(b)
            ra, rb = find(a), find(b)
            if ra != rb:
                par[ra] = rb
        comps = {}
        for t in touched:
            comps.setdefault(find(t), set()).add(t)
        ru = find(u)
        new_cuts = []
        for root, S in comps.items():
            if root == ru:
                continue
            S = frozenset(S)
            for k in S:
                new_cuts.append((S, k))
        if not new_cuts:
            total = sum(edges[e][2] for e in chosen)
            if not _is_simple_path(n, edges, u, v, chosen, F):
                raise RuntimeError(f"milp solution is not a simple {u}-{v} path: {chosen}")
            return total, chosen
        cuts.extend(new_cuts)
        if cut_pool is not None:
            cut_pool.extend(new_cuts)


# ----------------------------------------------------------------- Method B: DFS
def build_adj(n, edges, F):
    adj = [[] for _ in range(n)]
    for i, (a, b, w) in enumerate(edges):
        if i in F:
            continue
        adj[a].append((b, w))
        adj[b].append((a, w))
    return adj


def dfs_query(n, edges, u, v, F, K):
    """Return (best, count, top-K lengths descending) over all simple u-v paths."""
    if u == v:
        return 0, 1, [0][:K] if K > 0 else []
    adj = build_adj(n, edges, F)
    visited = [False] * n
    visited[u] = True
    best = -1
    count = 0
    heap = []  # min-heap of size <= K
    sys.setrecursionlimit(10000)

    def rec(x, length):
        nonlocal best, count
        for (y, w) in adj[x]:
            if visited[y]:
                continue
            L = length + w
            if y == v:
                count += 1
                if L > best:
                    best = L
                if K > 0:
                    if len(heap) < K:
                        heapq.heappush(heap, L)
                    elif L > heap[0]:
                        heapq.heapreplace(heap, L)
                continue
            visited[y] = True
            rec(y, L)
            visited[y] = False
    rec(u, 0)
    return best, count, sorted(heap, reverse=True)


# ----------------------------------------------------------------- multiprocessing
_G = None


def _init_worker(n, edges):
    global _G
    _G = (n, edges)


def _ilp_task(item):
    idx, (u, v, F) = item
    n, edges = _G
    t0 = time.perf_counter()
    # No cut pool shared across queries: a per-worker pool made each answer
    # depend on which queries that worker happened to solve earlier, and the
    # pooled models are where HiGHS failed most often (see the note at
    # MILP_OPTION_SETS).
    before = STATS["portfolio_disagreements"]
    try:
        ans = ilp_query(n, edges, u, v, F)
    except RuntimeError as exc:
        print(f"ref_check: query {idx} ({u},{v},{sorted(F)}) has no ILP answer: {exc}", file=sys.stderr)
        ans = None
    return idx, ans, time.perf_counter() - t0, STATS["portfolio_disagreements"] - before


def run_ilp(graph, queries_path, out_path, sample=None, seed=0, jobs=None, verbose=True):
    """Writes "index answer" per query; "index NA" if HiGHS produced no answer."""
    n, edges = read_graph(graph)
    qs = read_queries(queries_path)
    idxs = list(range(len(qs)))
    if sample is not None and sample < len(qs):
        rng = random.Random(seed)
        idxs = sorted(rng.sample(idxs, sample))
    jobs = jobs or min(8, os.cpu_count() or 1)
    t0 = time.perf_counter()
    with mp.Pool(jobs, initializer=_init_worker, initargs=(n, edges)) as pool:
        res = pool.map(_ilp_task, [(i, qs[i]) for i in idxs], chunksize=1)
    wall = time.perf_counter() - t0
    res.sort(key=lambda r: r[0])
    with open(out_path, "w") as f:
        for i, a, _, _ in res:
            f.write(f"{i} {'NA' if a is None else a}\n")
    times = [t for _, _, t, _ in res]
    if verbose:
        print(f"ilp: {len(res)} queries, wall {wall:.2f}s with {jobs} procs, "
              f"avg per-query CPU {np.mean(times):.3f}s, max {np.max(times):.3f}s, "
              f"no answer: {sum(1 for r in res if r[1] is None)}, "
              f"queries where the HiGHS option sets disagreed: {sum(r[3] for r in res)}",
              file=sys.stderr)
    return [(i, a, t) for i, a, t, _ in res], wall


def run_dfs(graph, queries_path, out_path, K):
    n, edges = read_graph(graph)
    qs = read_queries(queries_path)
    with open(out_path, "w") as f:
        for (u, v, F) in qs:
            best, cnt, top = dfs_query(n, edges, u, v, F, K)
            f.write(json.dumps({"best": best, "count": str(cnt), "top": top}) + "\n")


def gen_queries(graph, Q, seed, out_path):
    n, edges = read_graph(graph)
    rng = random.Random(seed)
    with open(out_path, "w") as f:
        f.write(f"{Q}\n")
        for _ in range(Q):
            u = rng.randrange(n)
            v = rng.randrange(n)
            while v == u:
                v = rng.randrange(n)
            k = rng.randint(0, 2)
            F = rng.sample(range(len(edges)), k) + [-1, -1]
            f.write(f"{u} {v} {F[0]} {F[1]}\n")


# ----------------------------------------------------------------- selftest
def random_graph(rng):
    n = rng.randint(2, 9)
    m = rng.randint(1, min(16, 3 * n))
    edges = []
    # bias toward connected-ish graphs with parallel edges
    for i in range(m):
        if edges and rng.random() < 0.15:
            a, b, _ = rng.choice(edges)  # parallel edge
        else:
            a = rng.randrange(n)
            b = rng.randrange(n - 1)
            if b >= a:
                b += 1
        w = rng.randint(1, 30) if rng.random() < 0.8 else rng.randint(1, 3)
        edges.append((a, b, w))
    return n, edges


def _selftest_graph(args):
    gi, seed = args
    rng = random.Random(seed * 100003 + gi)
    n, edges = random_graph(rng)
    m = len(edges)
    pool = []  # shared cut pool per graph (exercises cut reuse across queries)
    nq = 0
    for u in range(n):
        for v in range(n):
            k = rng.randint(0, min(2, m))
            F = frozenset(rng.sample(range(m), k))
            a = ilp_query(n, edges, u, v, F, cut_pool=pool if rng.random() < 0.5 else None)
            b, cnt, top = dfs_query(n, edges, u, v, F, 3)
            nq += 1
            if a != b or (b >= 0 and top[0] != b) or ((b < 0) != (cnt == 0)):
                return gi, nq, (n, edges, u, v, sorted(F), a, b)
            if u != v and a >= 0:
                # verify the returned path explicitly
                tot, path = ilp_query(n, edges, u, v, F, return_path=True)
                if tot != a or not _is_simple_path(n, edges, u, v, path, F):
                    return gi, nq, (n, edges, u, v, sorted(F), "bad path", path)
            if u != v:
                # the node filter must keep every node of every simple u-v path
                keep = usable_nodes(n, edges, u, v, F)
                on = _nodes_on_paths(n, edges, u, v, F)
                if (keep is None) != (not on):
                    return gi, nq, (n, edges, u, v, sorted(F), "usable_nodes reachability", keep)
                if keep is not None and any(not keep[w] for w in on):
                    return gi, nq, (n, edges, u, v, sorted(F), "usable_nodes dropped a path node", keep)
    return gi, nq, None


def _nodes_on_paths(n, edges, u, v, F):
    """Set of nodes lying on at least one simple u-v path (by enumeration)."""
    adj = [[] for _ in range(n)]
    for i, (a, b, _) in enumerate(edges):
        if i not in F:
            adj[a].append(b)
            adj[b].append(a)
    on, stack, visited = set(), [u], [False] * n
    visited[u] = True

    def rec(x):
        for y in adj[x]:
            if visited[y]:
                continue
            if y == v:
                on.update(stack)
                on.add(v)
                continue
            visited[y] = True
            stack.append(y)
            rec(y)
            stack.pop()
            visited[y] = False
    rec(u)
    return on


def _is_simple_path(n, edges, u, v, path, F):
    if any(e in F for e in path):
        return False
    if len(set(path)) != len(path):
        return False
    inc = [[] for _ in range(n)]
    for e in path:
        a, b, _ = edges[e]
        inc[a].append(e)
        inc[b].append(e)
    # walk from u along unused edge ids; nodes must be distinct
    used, seen, x = set(), {u}, u
    while x != v:
        nxt = [e for e in inc[x] if e not in used]
        if len(nxt) != 1:
            return False
        e = nxt[0]
        used.add(e)
        a, b, _ = edges[e]
        x = b if a == x else a
        if x in seen:
            return False
        seen.add(x)
    return len(used) == len(path)


def selftest(graphs=300, seed=12345):
    t0 = time.perf_counter()
    with mp.Pool(min(8, os.cpu_count() or 1)) as pool:
        res = pool.map(_selftest_graph, [(g, seed) for g in range(graphs)], chunksize=4)
    total = sum(r[1] for r in res)
    fails = [r for r in res if r[2] is not None]
    print(f"selftest: {graphs} graphs, {total} queries, {len(fails)} failures, "
          f"{time.perf_counter() - t0:.1f}s")
    for f in fails[:5]:
        print("FAIL graph", f[0], f[2])
    return len(fails) == 0


# ----------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("ilp")
    p.add_argument("graph"); p.add_argument("queries"); p.add_argument("out")
    p.add_argument("--sample", type=int, default=None)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--jobs", type=int, default=None)
    p = sub.add_parser("dfs")
    p.add_argument("graph"); p.add_argument("queries"); p.add_argument("out")
    p.add_argument("K", type=int)
    p = sub.add_parser("gen")
    p.add_argument("graph"); p.add_argument("Q", type=int)
    p.add_argument("seed", type=int); p.add_argument("out")
    p = sub.add_parser("selftest")
    p.add_argument("--graphs", type=int, default=300)
    p.add_argument("--seed", type=int, default=12345)
    a = ap.parse_args()
    if a.cmd == "ilp":
        run_ilp(a.graph, a.queries, a.out, a.sample, a.seed, a.jobs)
    elif a.cmd == "dfs":
        run_dfs(a.graph, a.queries, a.out, a.K)
    elif a.cmd == "gen":
        gen_queries(a.graph, a.Q, a.seed, a.out)
    elif a.cmd == "selftest":
        ok = selftest(a.graphs, a.seed)
        sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
