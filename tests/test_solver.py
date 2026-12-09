#!/usr/bin/env python3
"""Randomised + hand-case tests for build/solver (bulk and kbest) against an
independent brute-force DFS enumerator of simple u-v paths."""
import json
import os
import random
import subprocess
import sys
import tempfile
from collections import Counter

ROOT = __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))  # project root
SOLVER = os.path.join(ROOT, "build", "solver")
WORK = os.path.join(ROOT, "tests", "work")


# ------------------------------------------------------------ brute force
def all_paths_from(n, edges, u, forb):
    """Return dict v -> list of (len, edge_seq, node_seq) of all simple u-v paths."""
    adj = [[] for _ in range(n)]
    for i, (a, b, w) in enumerate(edges):
        if i in forb:
            continue
        adj[a].append((b, i, w))
        adj[b].append((a, i, w))
    res = {v: [] for v in range(n)}
    res[u].append((0, (), (u,)))
    onpath = [False] * n
    onpath[u] = True
    es, ns = [], [u]

    def dfs(x, tot):
        for y, i, w in adj[x]:
            if onpath[y]:
                continue
            onpath[y] = True
            es.append(i)
            ns.append(y)
            res[y].append((tot + w, tuple(es), tuple(ns)))
            dfs(y, tot + w)
            es.pop()
            ns.pop()
            onpath[y] = False

    dfs(u, 0)
    return res


# ------------------------------------------------------------ io helpers
def write_graph(path, n, edges):
    with open(path, "w") as f:
        f.write(f"{n} {len(edges)}\n")
        for a, b, w in edges:
            f.write(f"{a} {b} {w}\n")


def write_queries(path, qs):
    with open(path, "w") as f:
        f.write(f"{len(qs)}\n")
        for u, v, f1, f2 in qs:
            f.write(f"{u} {v} {f1} {f2}\n")


def run(args):
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"solver failed: {args}\n{r.stderr}")


class Checker:
    def __init__(self):
        self.fail = 0
        self.checks = 0
        self.msgs = []

    def err(self, msg):
        self.fail += 1
        if len(self.msgs) < 30:
            self.msgs.append(msg)

    def check_graph(self, name, n, edges, fsets):
        os.makedirs(WORK, exist_ok=True)
        g = os.path.join(WORK, "g.txt")
        qf = os.path.join(WORK, "q.txt")
        write_graph(g, n, edges)
        qs = []
        for F in fsets:
            f1, f2 = (list(F) + [-1, -1])[:2]
            if len(F) == 1 and random.random() < 0.5:
                f1, f2 = -1, F[0]
            for u in range(n):
                for v in range(n):
                    qs.append((u, v, f1, f2))
        write_queries(qf, qs)
        # brute force
        brute = {}
        for F in fsets:
            fs = set(F)
            for u in range(n):
                byv = all_paths_from(n, edges, u, fs)
                for v in range(n):
                    brute[(u, v, frozenset(fs))] = byv[v]
        # bulk (vary thread count)
        out = os.path.join(WORK, "bulk.txt")
        run([SOLVER, "bulk", g, qf, out, str(random.choice([1, 3, 8]))])
        ans = [int(x) for x in open(out).read().split()]
        if len(ans) != len(qs):
            self.err(f"{name}: bulk returned {len(ans)} lines for {len(qs)} queries")
            return
        for (u, v, f1, f2), a in zip(qs, ans):
            fs = frozenset(x for x in (f1, f2) if x >= 0)
            paths = brute[(u, v, fs)]
            exp = max((p[0] for p in paths), default=-1)
            self.checks += 1
            if a != exp:
                self.err(f"{name}: bulk u={u} v={v} F={sorted(fs)} got {a} expected {exp} edges={edges}")
        # kbest
        for K in (1, 3, 10):
            out = os.path.join(WORK, f"kb{K}.jsonl")
            run([SOLVER, "kbest", g, qf, out, str(K), str(random.choice([1, 4, 8]))])
            lines = open(out).read().splitlines()
            if len(lines) != len(qs):
                self.err(f"{name}: kbest K={K} returned {len(lines)} lines")
                continue
            for (u, v, f1, f2), line in zip(qs, lines):
                self.checks += 1
                rec = json.loads(line)
                fs = frozenset(x for x in (f1, f2) if x >= 0)
                paths = brute[(u, v, fs)]
                tag = f"{name}: kbest K={K} u={u} v={v} F={sorted(fs)}"
                if rec["u"] != u or rec["v"] != v or rec["f"] != [f1, f2]:
                    self.err(f"{tag}: header mismatch {rec['u']},{rec['v']},{rec['f']}")
                if not isinstance(rec["count"], str) or int(rec["count"]) != len(paths):
                    self.err(f"{tag}: count {rec['count']} expected {len(paths)}")
                got = rec["paths"]
                explens = sorted((p[0] for p in paths), reverse=True)[:K]
                if [p["len"] for p in got] != explens:
                    self.err(f"{tag}: lens {[p['len'] for p in got]} expected {explens}")
                seen = set()
                valid_seqs = {p[1]: p for p in paths}
                for p in got:
                    es = tuple(p["edges"])
                    ns = tuple(p["nodes"])
                    if es in seen:
                        self.err(f"{tag}: duplicate path {es}")
                    seen.add(es)
                    # independent validity check
                    ok = len(ns) == len(es) + 1 and ns[0] == u and ns[-1] == v
                    ok = ok and len(set(ns)) == len(ns)
                    tot = 0
                    if ok:
                        for i, e in enumerate(es):
                            if not (0 <= e < len(edges)) or e in fs:
                                ok = False
                                break
                            a, b, w = edges[e]
                            if {a, b} != {ns[i], ns[i + 1]}:
                                ok = False
                                break
                            tot += w
                    if not ok or tot != p["len"]:
                        self.err(f"{tag}: invalid path {p}")
                    elif es not in valid_seqs:
                        self.err(f"{tag}: path not in brute set {p}")


def rand_graph(rng):
    n = rng.randint(5, 11)
    m = rng.randint(1, 18)
    edges = []
    # sometimes reserve isolated nodes / disconnected pieces
    k = n if rng.random() < 0.6 else rng.randint(2, n)
    split = rng.randint(2, n - 1) if rng.random() < 0.25 else None
    wmax = rng.choice([3, 10, 100])
    for _ in range(m):
        if edges and rng.random() < 0.15:
            a, b, _w = rng.choice(edges)  # parallel edge
        else:
            if split is not None:
                if rng.random() < 0.5:
                    a, b = rng.sample(range(0, split), 2) if split >= 2 else (0, 1)
                else:
                    a, b = rng.sample(range(split, n), 2) if n - split >= 2 else rng.sample(range(n), 2)
            else:
                a, b = rng.sample(range(k), 2)
        edges.append((a, b, rng.randint(1, wmax)))
    # add a few leaves
    if rng.random() < 0.5 and len(edges) < 18:
        x = rng.randrange(n)
        y = rng.randrange(n)
        if x != y:
            edges.append((x, y, rng.randint(1, wmax)))
    rng.shuffle(edges)
    return n, edges


def fsets_for(rng, m):
    fs = [[]]
    for _ in range(2):
        fs.append([rng.randrange(m)])
    for _ in range(2):
        if m >= 2:
            fs.append(rng.sample(range(m), 2))
    fs.append([rng.randrange(m)] * 2)  # same edge twice
    return fs


def hand_cases():
    cases = []
    cases.append(("single_edge", 2, [(0, 1, 5)]))
    cases.append(("triangle", 3, [(0, 1, 1), (1, 2, 2), (0, 2, 4)]))
    cases.append(("two_parallel", 2, [(0, 1, 3), (0, 1, 7)]))
    cases.append(("parallel_plus", 3, [(0, 1, 3), (0, 1, 3), (1, 2, 1), (0, 2, 2)]))
    cases.append(("path", 6, [(i, i + 1, i + 1) for i in range(5)]))
    k4 = []
    w = 1
    for a in range(4):
        for b in range(a + 1, 4):
            k4.append((a, b, w))
            w += 1
    cases.append(("K4", 4, k4))
    grid = []
    for r in range(3):
        for c in range(3):
            x = 3 * r + c
            if c < 2:
                grid.append((x, x + 1, 1 + x))
            if r < 2:
                grid.append((x, x + 3, 10 - x))
    cases.append(("grid3x3", 9, grid))
    cases.append(("grid3x3_unit", 9, [(a, b, 1) for a, b, _ in grid]))
    return cases


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 2026
    ngraphs = int(sys.argv[2]) if len(sys.argv) > 2 else 300
    rng = random.Random(seed)
    random.seed(seed + 1)
    ch = Checker()
    for name, n, edges in hand_cases():
        m = len(edges)
        fs = [[]] + [[e] for e in range(m)] + ([[0, m - 1]] if m >= 2 else [])
        ch.check_graph(name, n, edges, fs)
    print(f"hand cases done: checks={ch.checks} failures={ch.fail}")
    for gi in range(ngraphs):
        n, edges = rand_graph(rng)
        ch.check_graph(f"rand{gi}", n, edges, fsets_for(rng, len(edges)))
    print(f"random graphs: {ngraphs}, total checks={ch.checks}, failures={ch.fail}")
    for m in ch.msgs:
        print("FAIL", m)
    sys.exit(1 if ch.fail else 0)


if __name__ == "__main__":
    main()
