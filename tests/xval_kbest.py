#!/usr/bin/env python3
"""Adversarial validation of `solver kbest` (and its "count") by the reviewer.

  xval_kbest.py real      30 random real queries, K=20: path validity, order,
                          distinctness, top-1 == bulk, lens/count == brute DFS,
                          u<->v swap; plus small-count pairs (count < K)
  xval_kbest.py nogood    k-th best == ILP optimum once the solver's first
                          k-1 paths are excluded by no-good cuts (4 queries)
  xval_kbest.py small     count / lens vs DFS on random small graphs
  xval_kbest.py swap300   count symmetric + count == brute DFS on the 300 set
  xval_kbest.py threads   byte-identical output for different thread counts

Independent pieces used: build/brute_dfs (plain C++ DFS), ref_check.dfs_query
(Python DFS), ref_check.ilp_query (HiGHS), and the path checker below.
"""
import json
import multiprocessing as mp
import os
import random
import subprocess
import sys
import time

ROOT = __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))  # project root
sys.path.insert(0, f"{ROOT}/src")
import ref_check as RC  # noqa: E402

G = f"{ROOT}/data/jgraph.txt"
SOLVER = os.environ.get("XVAL_SOLVER", f"{ROOT}/build/solver")  # override for mutation tests
BRUTE = f"{ROOT}/build/brute_dfs"
W = f"{ROOT}/tests/xval"
os.makedirs(W, exist_ok=True)


def sh(args):
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"failed: {args}\n{r.stderr}")
    return r


def write_graph(path, n, edges):
    with open(path, "w") as f:
        f.write(f"{n} {len(edges)}\n" + "".join(f"{a} {b} {w}\n" for a, b, w in edges))


def write_queries(path, qs):
    with open(path, "w") as f:
        f.write(f"{len(qs)}\n" + "".join(f"{a} {b} {c} {d}\n" for a, b, c, d in qs))


def kbest(graph, qs, K, tag, threads=8):
    qf, out = f"{W}/{tag}_q.txt", f"{W}/{tag}_kbest.jsonl"
    write_queries(qf, qs)
    sh([SOLVER, "kbest", graph, qf, out, str(K), str(threads)])
    return [json.loads(l) for l in open(out)]


def bulk(graph, qs, tag, threads=8):
    qf, out = f"{W}/{tag}_q.txt", f"{W}/{tag}_bulk.txt"
    write_queries(qf, qs)
    sh([SOLVER, "bulk", graph, qf, out, str(threads)])
    return [int(x) for x in open(out).read().split()]


def brute(graph, qs, K, tag, prune=1):
    qf, out = f"{W}/{tag}_q.txt", f"{W}/{tag}_brute.jsonl"
    write_queries(qf, qs)
    sh([BRUTE, graph, qf, out, str(K), str(prune), "8"])
    return [json.loads(l) for l in open(out)]


def check_path(n, edges, u, v, F, p):
    """Independent validity check of one returned path. Returns error or None."""
    es, ns = p["edges"], p["nodes"]
    if len(ns) != len(es) + 1:
        return "nodes/edges length"
    if ns[0] != u or ns[-1] != v:
        return "endpoints"
    if len(set(ns)) != len(ns):
        return "repeated node"
    if len(set(es)) != len(es):
        return "repeated edge"
    tot = 0
    for i, e in enumerate(es):
        if not (0 <= e < len(edges)):
            return "edge id range"
        if e in F:
            return "uses forbidden edge"
        a, b, w = edges[e]
        if {a, b} != {ns[i], ns[i + 1]}:
            return "edge does not join consecutive nodes"
        tot += w
    if tot != p["len"]:
        return f"len {p['len']} != weight sum {tot}"
    return None


def check_records(n, edges, qs, recs, K, errs, tag):
    """Structural checks on kbest records; returns number of paths checked."""
    npaths = 0
    for qi, ((u, v, f1, f2), r) in enumerate(zip(qs, recs)):
        F = {x for x in (f1, f2) if x >= 0}
        t = f"{tag} q{qi} ({u},{v},{sorted(F)})"
        if (r["u"], r["v"], r["f"]) != (u, v, [f1, f2]):
            errs.append(f"{t}: header")
        ps = r["paths"]
        cnt = int(r["count"])
        if len(ps) != min(K, cnt):
            errs.append(f"{t}: {len(ps)} paths, count {cnt}, K {K}")
        lens = [p["len"] for p in ps]
        if lens != sorted(lens, reverse=True):
            errs.append(f"{t}: not sorted descending")
        if len({frozenset(p["edges"]) for p in ps}) != len(ps):
            errs.append(f"{t}: duplicate paths")
        if len({tuple(p["nodes"]) + tuple(p["edges"]) for p in ps}) != len(ps):
            errs.append(f"{t}: duplicate (nodes,edges)")
        for p in ps:
            npaths += 1
            e = check_path(n, edges, u, v, F, p)
            if e:
                errs.append(f"{t}: invalid path: {e}: {p}")
    return npaths


def connected(n, edges, F, u, v):
    adj = [[] for _ in range(n)]
    for i, (a, b, _) in enumerate(edges):
        if i not in F:
            adj[a].append(b)
            adj[b].append(a)
    seen, st = {u}, [u]
    while st:
        x = st.pop()
        for y in adj[x]:
            if y not in seen:
                seen.add(y)
                st.append(y)
    return v in seen


def real30(seed=4242):
    n, edges = RC.read_graph(G)
    m = len(edges)
    rng = random.Random(seed)
    qs = []
    for k in (0, 1, 2):
        while sum(1 for q in qs if (q[2] >= 0) + (q[3] >= 0) == k) < 10:
            u, v = rng.sample(range(n), 2)
            F = rng.sample(range(m), k)
            if not connected(n, edges, set(F), u, v):
                continue
            f = F + [-1] * (2 - k)
            qs.append((u, v, f[0], f[1]))
    return n, edges, qs


def cmd_real():
    K = 20
    n, edges, qs = real30()
    errs = []
    recs = kbest(G, qs, K, "real30")
    npaths = check_records(n, edges, qs, recs, K, errs, "real30")
    b = bulk(G, qs, "real30")
    top1_bad = sum(1 for r, a in zip(recs, b) if not r["paths"] or r["paths"][0]["len"] != a)
    t0 = time.time()
    br = brute(G, qs, K, "real30")
    tb = time.time() - t0
    lens_bad = sum(1 for r, x in zip(recs, br) if [p["len"] for p in r["paths"]] != x["top"])
    cnt_bad = sum(1 for r, x in zip(recs, br) if r["count"] != x["count"])
    best_bad = sum(1 for a, x in zip(b, br) if a != x["best"])
    # plain DFS with no pruning at all on the 5 smallest-count queries (cross-check
    # that the reachability cut inside brute_dfs does not hide anything)
    order = sorted(range(len(qs)), key=lambda i: int(recs[i]["count"]))[:5]
    t0 = time.time()
    br0 = brute(G, [qs[i] for i in order], K, "real30_noprune", prune=0)
    tb0 = time.time() - t0
    noprune_bad = sum(1 for i, x in zip(order, br0)
                      if (x["count"], x["top"]) != (br[i]["count"], br[i]["top"]))
    # swap u <-> v
    sw = kbest(G, [(v, u, f1, f2) for (u, v, f1, f2) in qs], K, "real30_swap")
    swap_cnt_bad = sum(1 for r, s in zip(recs, sw) if r["count"] != s["count"])
    swap_len_bad = sum(1 for r, s in zip(recs, sw)
                       if [p["len"] for p in r["paths"]] != [p["len"] for p in s["paths"]])
    npaths += check_records(n, edges, [(v, u, f1, f2) for (u, v, f1, f2) in qs], sw, K, errs, "real30_swap")
    counts = [int(r["count"]) for r in recs]
    ties = sum(1 for r in recs if len({p["len"] for p in r["paths"]}) < len(r["paths"]))
    print(json.dumps({
        "section": "real30", "queries": len(qs), "K": K, "paths_checked": npaths,
        "structural_errors": len(errs), "top1_vs_bulk_mismatch": top1_bad,
        "bulk_vs_brute_best_mismatch": best_bad,
        "top20_lens_vs_brute_mismatch": lens_bad, "count_vs_brute_mismatch": cnt_bad,
        "noprune_brute_checked": len(order), "noprune_mismatch": noprune_bad,
        "swap_count_mismatch": swap_cnt_bad, "swap_lens_mismatch": swap_len_bad,
        "count_min": min(counts), "count_max": max(counts),
        "queries_with_ties_in_top20": ties,
        "brute_seconds": round(tb, 1), "noprune_seconds": round(tb0, 1)}))
    for e in errs[:10]:
        print("ERR", e)

    # ---- pairs with few paths (count < K): the solver must return ALL paths
    allq = [(u, v, -1, -1) for u in range(n) for v in range(n) if u != v]
    r1 = kbest(G, allq, 1, "allpairs_k1")
    b1 = bulk(G, allq, "allpairs")
    ap_bad = sum(1 for r, a in zip(r1, b1) if r["paths"][0]["len"] != a)
    sym_bad = 0
    cnt = {}
    for (u, v, _, _), r in zip(allq, r1):
        cnt[(u, v)] = (r["count"], r["paths"][0]["len"])
    for (u, v), c in cnt.items():
        if cnt[(v, u)] != c:
            sym_bad += 1
    small = [q for q, r in zip(allq, r1) if int(r["count"]) < K]
    errs2 = []
    recs2 = kbest(G, small, K, "smallcount")
    np2 = check_records(n, edges, small, recs2, K, errs2, "smallcount")
    br2 = brute(G, small, K, "smallcount")
    sc_bad = sum(1 for r, x in zip(recs2, br2)
                 if r["count"] != x["count"] or [p["len"] for p in r["paths"]] != x["top"])
    from collections import Counter
    print(json.dumps({
        "section": "all_pairs_no_forbidden", "pairs": len(allq),
        "kbest_top1_vs_bulk_mismatch": ap_bad, "count_or_best_asymmetric_pairs": sym_bad,
        "pairs_with_count_lt_K": len(small),
        "count_histogram_lt_K": dict(sorted(Counter(int(r["count"]) for r in recs2).items())),
        "smallcount_paths_checked": np2, "smallcount_structural_errors": len(errs2),
        "smallcount_vs_brute_mismatch": sc_bad}))
    for e in errs2[:10]:
        print("ERR", e)
    return len(errs) + len(errs2) + top1_bad + lens_bad + cnt_bad + best_bad + noprune_bad \
        + swap_cnt_bad + swap_len_bad + ap_bad + sym_bad + sc_bad


def _nogood_task(a):
    n, edges, q, rec = a
    u, v, f1, f2 = q
    F = frozenset(x for x in (f1, f2) if x >= 0)
    pool, out = [], []
    t0 = time.time()
    for k, p in enumerate(rec["paths"]):
        prev = [x["edges"] for x in rec["paths"][:k]]
        val = RC.ilp_query(n, edges, u, v, F, cut_pool=pool, nogoods=prev)
        out.append((k + 1, p["len"], val))
    return q, out, time.time() - t0


def cmd_nogood():
    K = 20
    n, edges, qs = real30()
    recs = [json.loads(l) for l in open(f"{W}/real30_kbest.jsonl")] if os.path.exists(
        f"{W}/real30_kbest.jsonl") else kbest(G, qs, K, "real30")
    # 2 queries per forbidden-set size; prefer queries with ties inside the top 20
    pick = []
    for k in (0, 1, 2):
        idx = [i for i, q in enumerate(qs) if (q[2] >= 0) + (q[3] >= 0) == k]
        idx.sort(key=lambda i: len({p["len"] for p in recs[i]["paths"]}))
        pick += idx[:2]
    with mp.Pool(min(6, len(pick))) as pool:
        res = pool.map(_nogood_task, [(n, edges, qs[i], recs[i]) for i in pick], chunksize=1)
    bad = 0
    total = 0
    ilp_higher = ilp_lower = 0
    for q, out, dt in res:
        # ilp > solver: the solver missed a path (the ILP path is validated inside
        #               ilp_query) -> solver bug.
        # ilp < solver: impossible for a correct ILP, because the solver's k-th path
        #               was validated and is not among the k-1 excluded ones
        #               -> ILP / HiGHS failure.
        hi = [(k, a, b) for (k, a, b) in out if b > a]
        lo = [(k, a, b) for (k, a, b) in out if b < a]
        total += len(out)
        ilp_higher += len(hi)
        ilp_lower += len(lo)
        bad += len(hi) + len(lo)
        print(json.dumps({"section": "nogood", "query": q, "ranks_checked": len(out),
                          "ilp_higher_than_solver": len(hi), "ilp_lower_than_solver": len(lo),
                          "solver_lens": [a for _, a, _ in out],
                          "ilp_lens": [b for _, _, b in out], "seconds": round(dt, 1)}))
    print(json.dumps({"section": "nogood_total", "queries": len(res), "ilp_solves": total,
                      "mismatches": bad, "ilp_higher_than_solver(solver bug)": ilp_higher,
                      "ilp_lower_than_solver(ILP failure)": ilp_lower}))
    return bad


def rand_graph_big(rng):
    """Larger 'small' graphs for brute_dfs: parallel edges, leaves, weight ties."""
    n = rng.randint(8, 18)
    m = rng.randint(n - 1, min(34, 2 * n + 2))
    edges = []
    # random spanning-ish backbone so that most pairs are connected
    perm = list(range(n))
    rng.shuffle(perm)
    for i in range(1, n):
        if len(edges) < m and rng.random() < 0.9:
            edges.append((perm[rng.randrange(i)], perm[i]))
    while len(edges) < m:
        if edges and rng.random() < 0.15:
            edges.append(rng.choice(edges))
        else:
            a, b = rng.sample(range(n), 2)
            edges.append((a, b))
    wmax = rng.choice([1, 3, 20, 1000, 2000000])
    rng.shuffle(edges)
    return n, [(a, b, rng.randint(1, wmax)) if rng.random() < 0.5 else (b, a, rng.randint(1, wmax))
               for a, b in edges]


def cmd_small(ngraphs=200, seed=99):
    rng = random.Random(seed)
    g = f"{W}/small_g.txt"
    # (1) ref_check's random graphs vs ref_check.dfs_query (Python DFS)
    bad_cnt = bad_len = bad_bulk = nq = 0
    errs = []
    for gi in range(ngraphs):
        n, edges = RC.random_graph(rng)
        m = len(edges)
        write_graph(g, n, edges)
        qs = []
        for u in range(n):
            for v in range(n):
                k = rng.randint(0, min(2, m))
                F = rng.sample(range(m), k) + [-1] * (2 - k)
                if k == 1 and rng.random() < 0.5:
                    F = F[::-1]
                qs.append((u, v, F[0], F[1]))
        recs = kbest(g, qs, 5, "small", threads=rng.choice([1, 2, 8]))
        b = bulk(g, qs, "small", threads=rng.choice([1, 2, 8]))
        check_records(n, edges, qs, recs, 5, errs, f"small{gi}")
        for (u, v, f1, f2), r, a in zip(qs, recs, b):
            F = frozenset(x for x in (f1, f2) if x >= 0)
            best, cnt, top = RC.dfs_query(n, edges, u, v, F, 5)
            nq += 1
            bad_cnt += int(r["count"]) != cnt
            bad_len += [p["len"] for p in r["paths"]] != top
            bad_bulk += a != best
    print(json.dumps({"section": "small_python_dfs", "graphs": ngraphs, "queries": nq,
                      "count_mismatch": bad_cnt, "top5_lens_mismatch": bad_len,
                      "bulk_mismatch": bad_bulk, "structural_errors": len(errs)}))
    for e in errs[:10]:
        print("ERR", e)
    # (2) larger graphs (8..18 nodes, up to 34 edges) vs build/brute_dfs
    bad2_cnt = bad2_len = bad2_bulk = nq2 = 0
    errs2 = []
    widths = []
    maxcount = 0
    for gi in range(ngraphs):
        n, edges = rand_graph_big(rng)
        m = len(edges)
        write_graph(g, n, edges)
        info = sh([SOLVER, "info", g]).stdout.split()
        widths.append(int(info[info.index("max_frontier_width") + 1]))
        qs = []
        for u in range(n):
            for v in range(n):
                k = rng.randint(0, 2)
                F = rng.sample(range(m), k) + [-1] * (2 - k)
                qs.append((u, v, F[0], F[1]))
        recs = kbest(g, qs, 20, "small", threads=8)
        b = bulk(g, qs, "small", threads=8)
        br = brute(g, qs, 20, "small", prune=gi % 2)
        check_records(n, edges, qs, recs, 20, errs2, f"big{gi}")
        for r, a, x in zip(recs, b, br):
            nq2 += 1
            bad2_cnt += r["count"] != x["count"]
            bad2_len += [p["len"] for p in r["paths"]] != x["top"]
            bad2_bulk += a != x["best"]
            maxcount = max(maxcount, int(x["count"]))
    from collections import Counter
    print(json.dumps({"section": "small_cpp_brute", "graphs": ngraphs, "queries": nq2,
                      "count_mismatch": bad2_cnt, "top20_lens_mismatch": bad2_len,
                      "bulk_mismatch": bad2_bulk, "structural_errors": len(errs2),
                      "frontier_width_histogram": dict(sorted(Counter(widths).items())),
                      "max_path_count": maxcount}))
    for e in errs2[:10]:
        print("ERR", e)
    return bad_cnt + bad_len + bad_bulk + len(errs) + bad2_cnt + bad2_len + bad2_bulk + len(errs2)


def cmd_swap300():
    n, edges = RC.read_graph(G)
    qs = RC.read_queries(f"{W}/q300.txt")
    raw = [tuple(int(x) for x in l.split()) for l in open(f"{W}/q300.txt").read().splitlines()[1:]]
    K = 20
    errs = []
    a = kbest(G, raw, K, "q300fw")
    b = kbest(G, [(v, u, f1, f2) for (u, v, f1, f2) in raw], K, "q300sw")
    np_ = check_records(n, edges, raw, a, K, errs, "q300fw")
    np_ += check_records(n, edges, [(v, u, f1, f2) for (u, v, f1, f2) in raw], b, K, errs, "q300sw")
    swap_cnt = sum(1 for x, y in zip(a, b) if x["count"] != y["count"])
    swap_len = sum(1 for x, y in zip(a, b)
                   if [p["len"] for p in x["paths"]] != [p["len"] for p in y["paths"]])
    out = {"section": "swap300", "queries": len(raw), "paths_checked": np_,
           "structural_errors": len(errs), "swap_count_mismatch": swap_cnt,
           "swap_lens_mismatch": swap_len}
    bad = len(errs) + swap_cnt + swap_len
    if os.path.exists(f"{W}/q300_brute.jsonl"):
        br = [json.loads(l) for l in open(f"{W}/q300_brute.jsonl")]
        out["count_vs_brute_mismatch"] = sum(1 for x, y in zip(a, br) if x["count"] != y["count"])
        out["top20_lens_vs_brute_mismatch"] = sum(
            1 for x, y in zip(a, br) if [p["len"] for p in x["paths"]] != y["top"])
        out["zero_count_queries"] = sum(1 for x in a if x["count"] == "0")
        bad += out["count_vs_brute_mismatch"] + out["top20_lens_vs_brute_mismatch"]
    print(json.dumps(out))
    for e in errs[:10]:
        print("ERR", e)
    return bad


def cmd_threads():
    raw = [tuple(int(x) for x in l.split()) for l in open(f"{W}/q300.txt").read().splitlines()[1:]]
    write_queries(f"{W}/thr_q.txt", raw)
    outs = {}
    for t in (1, 3, 8):
        sh([SOLVER, "bulk", G, f"{W}/thr_q.txt", f"{W}/thr_bulk{t}.txt", str(t)])
        sh([SOLVER, "kbest", G, f"{W}/thr_q.txt", f"{W}/thr_kbest{t}.jsonl", "20", str(t)])
        outs[t] = (open(f"{W}/thr_bulk{t}.txt").read(), open(f"{W}/thr_kbest{t}.jsonl").read())
    # repeat the 8-thread run a few times
    rep = 0
    for i in range(5):
        sh([SOLVER, "kbest", G, f"{W}/thr_q.txt", f"{W}/thr_kbest_rep.jsonl", "20", "8"])
        sh([SOLVER, "bulk", G, f"{W}/thr_q.txt", f"{W}/thr_bulk_rep.txt", "8"])
        rep += open(f"{W}/thr_kbest_rep.jsonl").read() != outs[8][1]
        rep += open(f"{W}/thr_bulk_rep.txt").read() != outs[8][0]
    bad = sum(outs[t] != outs[1] for t in (3, 8)) + rep
    print(json.dumps({"section": "threads", "queries": len(raw),
                      "bulk_identical_1_3_8": outs[1][0] == outs[3][0] == outs[8][0],
                      "kbest_identical_1_3_8": outs[1][1] == outs[3][1] == outs[8][1],
                      "repeat_runs_differing": rep}))
    return bad


def cmd_relabel(reps=20, seed=31337):
    """Answers must not depend on node / edge numbering.  Each relabelling makes
    the solver pick a different edge order, slot assignment and frontier."""
    n, edges = RC.read_graph(G)
    m = len(edges)
    raw = [tuple(int(x) for x in l.split()) for l in open(f"{W}/q300.txt").read().splitlines()[1:]]
    base_b = bulk(G, raw, "relabel_base")
    base_k = kbest(G, raw, 5, "relabel_base")
    rng = random.Random(seed)
    g = f"{W}/relabel_g.txt"
    bad_b = bad_c = bad_l = 0
    widths = []
    errs = []
    for r in range(reps):
        npi = list(range(n))
        rng.shuffle(npi)           # old node -> new node
        eorder = list(range(m))
        rng.shuffle(eorder)        # new edge id -> old edge id
        epi = {old: new for new, old in enumerate(eorder)}
        e2 = []
        for old in eorder:
            a, b, w = edges[old]
            a, b = npi[a], npi[b]
            e2.append((a, b, w) if rng.random() < 0.5 else (b, a, w))
        write_graph(g, n, e2)
        info = sh([SOLVER, "info", g]).stdout.split()
        widths.append(int(info[info.index("max_frontier_width") + 1]))
        q2 = [(npi[u], npi[v], epi.get(f1, -1), epi.get(f2, -1)) for (u, v, f1, f2) in raw]
        b = bulk(g, q2, "relabel")
        k = kbest(g, q2, 5, "relabel")
        check_records(n, e2, q2, k, 5, errs, f"relabel{r}")
        bad_b += sum(1 for x, y in zip(b, base_b) if x != y)
        bad_c += sum(1 for x, y in zip(k, base_k) if x["count"] != y["count"])
        bad_l += sum(1 for x, y in zip(k, base_k)
                     if [p["len"] for p in x["paths"]] != [p["len"] for p in y["paths"]])
    from collections import Counter
    print(json.dumps({"section": "relabel", "relabellings": reps, "queries_each": len(raw),
                      "bulk_mismatch": bad_b, "count_mismatch": bad_c, "top5_lens_mismatch": bad_l,
                      "structural_errors": len(errs),
                      "frontier_width_histogram": dict(sorted(Counter(widths).items()))}))
    for e in errs[:10]:
        print("ERR", e)
    return bad_b + bad_c + bad_l + len(errs)


def cmd_dense(ngraphs=60, seed=555):
    """Dense graphs: wide frontiers (up to 12 slots), many mate pointers, slot
    reuse, lots of parallel edges and weight ties.  Checked against brute_dfs."""
    rng = random.Random(seed)
    g = f"{W}/dense_g.txt"
    bad_cnt = bad_len = bad_bulk = nq = 0
    errs = []
    widths = []
    maxcount = 0
    for gi in range(ngraphs):
        n = rng.randint(7, 11)
        allp = [(a, b) for a in range(n) for b in range(a + 1, n)]
        m = min(len(allp), rng.randint(2 * n, 36))
        es = rng.sample(allp, m)
        for _ in range(rng.randint(0, 4)):
            es.append(rng.choice(es))  # parallel edges
        wmax = rng.choice([1, 2, 9, 500])
        edges = [(a, b, rng.randint(1, wmax)) if rng.random() < 0.5 else (b, a, rng.randint(1, wmax))
                 for a, b in es]
        rng.shuffle(edges)
        m = len(edges)
        write_graph(g, n, edges)
        info = sh([SOLVER, "info", g]).stdout.split()
        widths.append(int(info[info.index("max_frontier_width") + 1]))
        qs = []
        for _ in range(24):
            u, v = rng.randrange(n), rng.randrange(n)
            k = rng.randint(0, 2)
            F = rng.sample(range(m), k) + [-1] * (2 - k)
            qs.append((u, v, F[0], F[1]))
        recs = kbest(g, qs, 20, "dense", threads=8)
        b = bulk(g, qs, "dense", threads=8)
        br = brute(g, qs, 20, "dense", prune=1)
        check_records(n, edges, qs, recs, 20, errs, f"dense{gi}")
        for r, a, x in zip(recs, b, br):
            nq += 1
            bad_cnt += r["count"] != x["count"]
            bad_len += [p["len"] for p in r["paths"]] != x["top"]
            bad_bulk += a != x["best"]
            maxcount = max(maxcount, int(x["count"]))
    from collections import Counter
    print(json.dumps({"section": "dense_cpp_brute", "graphs": ngraphs, "queries": nq,
                      "count_mismatch": bad_cnt, "top20_lens_mismatch": bad_len,
                      "bulk_mismatch": bad_bulk, "structural_errors": len(errs),
                      "frontier_width_histogram": dict(sorted(Counter(widths).items())),
                      "max_path_count": maxcount}))
    for e in errs[:10]:
        print("ERR", e)
    return bad_cnt + bad_len + bad_bulk + len(errs)


if __name__ == "__main__":
    cmd = sys.argv[1]
    rc = {"real": cmd_real, "nogood": cmd_nogood, "small": cmd_small,
          "swap300": cmd_swap300, "threads": cmd_threads, "relabel": cmd_relabel,
          "dense": cmd_dense}[cmd]()
    sys.exit(1 if rc else 0)
