"""Shared helpers for the independent verification scripts (written from scratch; does not import src/pipeline.py)."""
import heapq, os, subprocess, sys
import duckdb

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PQ = os.path.join(ROOT, "data", "parquet")
OUT = os.path.join(ROOT, "out")
VDIR = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(VDIR, "work")
os.makedirs(WORK, exist_ok=True)
FARE_DB = os.path.join(ROOT, "data", "raw", "farert", "jrdbNewest.txt")
SOLVER = os.path.join(ROOT, "build", "solver")
BRUTE = os.path.join(VDIR, "brute")


def sql(q):
    c = duckdb.connect()
    try:
        return c.execute(q).fetchall()
    finally:
        c.close()


def r10(x):
    v = round(x * 10)
    assert abs(x * 10 - v) < 1e-6, x
    return int(v)


class Graph:
    def __init__(self):
        segs = sql(f"select a,b,km,fare_km,chiho,line from '{PQ}/tokyo_segments.parquet' order by a,b")
        names = sorted({s[0] for s in segs} | {s[1] for s in segs})
        st = [r[0] for r in sql(f"select sid from '{PQ}/tokyo_stations.parquet'")]
        assert sorted(st) == names and len(set(st)) == len(st), "station table and segment table disagree"
        self.names = names
        self.idx = {s: i for i, s in enumerate(names)}
        self.n = len(names)
        self.edges = []          # (i, j, ek10, fk10, chiho, line)
        self.adj = [[] for _ in names]
        self.w = {}
        for a, b, km, fkm, ch, line in segs:
            i, j = self.idx[a], self.idx[b]
            assert i != j and (min(i, j), max(i, j)) not in self.w, ("dup/loop", a, b)
            e, f = r10(km), r10(fkm)
            assert e > 0 and f >= e and (ch or f == e)
            self.edges.append((i, j, e, f, bool(ch), line))
            self.adj[i].append((j, e, f, bool(ch)))
            self.adj[j].append((i, e, f, bool(ch)))
            self.w[(min(i, j), max(i, j))] = e
        self.deg = [len(a) for a in self.adj]

    def km10(self, i, j):
        return self.w[(min(i, j), max(i, j))]

    def write_graph(self, path):
        """own solver-format graph file (independent of data/sgraph.txt)"""
        with open(path, "w") as f:
            f.write(f"{self.n} {len(self.edges)}\n")
            for i, j, e, *_ in self.edges:
                f.write(f"{i} {j} {e}\n")

    def dijkstra(self, src, key="e", allow=None):
        """min-sum distances from src. key 'e' = 営業キロ, 'f' = 運賃計算キロ. allow: None | True (chiho only) | False (kansen only)."""
        INF = float("inf")
        d = [INF] * self.n
        d[src] = 0
        h = [(0, src)]
        while h:
            dx, x = heapq.heappop(h)
            if dx > d[x]:
                continue
            for y, e, f, ch in self.adj[x]:
                if allow is not None and ch != allow:
                    continue
                nd = dx + (e if key == "e" else f)
                if nd < d[y]:
                    d[y] = nd
                    heapq.heappush(h, (nd, y))
        return d

    def pareto(self, src):
        """all Pareto-optimal (ek, fk) labels over walks from src (lexicographic label setting).
        returns per node a list of (ek, fk, hasK, hasC)."""
        lab = [[] for _ in range(self.n)]
        minfk = [float("inf")] * self.n
        h = [(0, 0, src, False, False)]
        while h:
            ek, fk, x, hk, hc = heapq.heappop(h)
            if fk > minfk[x]:
                continue
            if fk == minfk[x]:
                # equal fk: dominated unless same ek and a different flag combination
                if not any(l[0] == ek and l[1] == fk for l in lab[x]) or (ek, fk, hk, hc) in lab[x]:
                    continue
            lab[x].append((ek, fk, hk, hc))
            minfk[x] = fk
            for y, e, f, ch in self.adj[x]:
                nf = fk + f
                if nf <= minfk[y]:
                    heapq.heappush(h, (ek + e, nf, y, hk or not ch, hc or ch))
        return lab


def _num(s):
    s = s.strip().replace(",", "")
    return int(s) if s.isdigit() else 0


def fare_tables():
    """own parse of the two JR East tables: list of (first_km, ic) sorted."""
    sec, K, C = None, [], []
    with open(FARE_DB, encoding="utf-8") as f:
        for line in f:
            cols = line.rstrip("\r\n").split("\t")
            if cols[0].startswith("*"):
                sec = cols[0].strip()
                continue
            if cols[0].startswith("#"):
                continue
            if sec == "*t_farebspekm" and len(cols) > 14:
                k, v = _num(cols[0]), _num(cols[14])
                if k and v: K.append((k, v))
            elif sec == "*t_farelspekm" and len(cols) > 6:
                k, v = _num(cols[0]), _num(cols[6])
                if k and v: C.append((k, v))
    for T in (K, C):
        assert T == sorted(T) and len({k for k, _ in T}) == len(T)
        assert all(T[i][1] < T[i + 1][1] for i in range(len(T) - 1)), "fare table not increasing"
    return K, C


def band(T, km):
    assert km >= 1
    v = None
    for k, f in T:          # linear scan on purpose (independent of the pipeline's bisect)
        if k <= km:
            v = f
        else:
            break
    assert v is not None
    return v


def ceil10(x10):
    return max(1, (x10 + 9) // 10)


def ticket(ic):
    return ic if ic % 10 == 0 else ic + (10 - ic % 10)


def route_fare(ek10, fk10, hk, hc, K, C):
    """IC fare of ONE route with the given totals."""
    EK = ceil10(ek10)
    if hk and not hc:
        return band(K, EK)
    if hc and not hk:
        return band(C, EK)
    if EK <= 10:
        return band(C, EK)
    return band(K, ceil10(fk10))


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"failed: {cmd}\n{r.stderr[-2000:]}")
    return r


def ensure_brute():
    src = os.path.join(VDIR, "brute.cpp")
    if not os.path.exists(BRUTE) or os.path.getmtime(BRUTE) < os.path.getmtime(src):
        run(["g++", "-O2", "-std=c++17", "-pthread", "-o", BRUTE, src])


def brute(g, pairs, tag, threads=8, budget=4_000_000_000, hist=None):
    """independent brute force: returns list of (longest10, count, dfs_nodes, done)
    hist=(thr, top): also return per pair the exact [(len, count)...] of the longest routes (see brute.cpp)"""
    ensure_brute()
    gf = os.path.join(WORK, "own_graph.txt")
    g.write_graph(gf)
    qf, of = os.path.join(WORK, f"{tag}_bq.txt"), os.path.join(WORK, f"{tag}_bo.txt")
    with open(qf, "w") as f:
        for a, b in pairs:
            f.write(f"{a} {b}\n")
    hf = os.path.join(WORK, f"{tag}_bh.txt")
    run([BRUTE, gf, qf, of, str(threads), str(budget)] + ([hf, str(hist[0]), str(hist[1])] if hist else []))
    res = []
    for (a, b), line in zip(pairs, open(of)):
        u, v, L, cnt, nodes, done = line.split()
        assert (int(u), int(v)) == (a, b)
        res.append((int(L), int(cnt), int(nodes), int(done)))
    assert len(res) == len(pairs)
    if hist:
        hs = []
        for (a, b), line in zip(pairs, open(hf)):
            t = line.split()
            assert (int(t[0]), int(t[1])) == (a, b)
            hs.append([tuple(map(int, x.split(":"))) for x in t[2:]])
        return res, hs
    return res


def solver_bulk(g, pairs, tag, threads=8, solver=SOLVER):
    gf = os.path.join(WORK, "own_graph.txt")
    g.write_graph(gf)
    qf, of = os.path.join(WORK, f"{tag}_sq.txt"), os.path.join(WORK, f"{tag}_so.txt")
    with open(qf, "w") as f:
        f.write(f"{len(pairs)}\n")
        for a, b in pairs:
            f.write(f"{a} {b} -1 -1\n")
    run([solver, "bulk", gf, qf, of, str(threads)])
    vals = [int(x) for x in open(of).read().split()]
    assert len(vals) == len(pairs)
    return vals


def solver_kbest(g, pairs, tag, k, threads=8, solver=SOLVER):
    import json
    gf = os.path.join(WORK, "own_graph.txt")
    g.write_graph(gf)
    qf, of = os.path.join(WORK, f"{tag}_kq.txt"), os.path.join(WORK, f"{tag}_ko.jsonl")
    with open(qf, "w") as f:
        f.write(f"{len(pairs)}\n")
        for a, b in pairs:
            f.write(f"{a} {b} -1 -1\n")
    run([solver, "kbest", gf, qf, of, str(k), str(threads)])
    res = [json.loads(l) for l in open(of) if l.strip()]
    assert len(res) == len(pairs)
    return res


def decompose(g):
    """own chain decomposition: nodes = stations of degree != 2; chains = maximal runs of degree-2 stations.
    returns nodes (station idx list), node_id {station: node}, chains [(pnode, qnode, [interior], [pos], length)],
    where {interior station: (chain id, pos from p)}"""
    node_id, nodes = {}, []
    for s in range(g.n):
        if g.deg[s] != 2:
            node_id[s] = len(nodes); nodes.append(s)
    chains, where, seen_hops = [], {}, set()
    for s in nodes:
        for y, e, *_ in g.adj[s]:
            if (s, y) in seen_hops:
                continue                      # this chain was already walked from its other end
            prev, cur, pos, mem, mpos = s, y, e, [], []
            while g.deg[cur] == 2:
                mem.append(cur); mpos.append(pos)
                (n1, e1, *_), (n2, e2, *_) = g.adj[cur]
                prev, cur, pos = (cur, n1, pos + e1) if n1 != prev else (cur, n2, pos + e2)
            seen_hops.add((cur, prev))        # the first hop when walking back from the far end
            cid = len(chains)
            chains.append((node_id[s], node_id[cur], mem, mpos, pos))
            for m, p in zip(mem, mpos):
                assert m not in where
                where[m] = (cid, p)
    assert len(where) + len(nodes) == g.n, "station on no chain"
    assert sum(c[4] for c in chains) == sum(e[2] for e in g.edges), "chain lengths do not add up to the network length"
    return nodes, node_id, chains, where
