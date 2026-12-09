#!/usr/bin/env python3
"""Generate the 300 cross-validation queries on the real junction graph.

  xval_gen.py <seed> <out_queries.txt> <out_meta.json>

Mix: 100 with no forbidden edge, 100 with one, 100 with two (distinct).
Each block contains random pairs, u == v, leaf endpoints, and (for the
forbidden blocks) forbidden sets that disconnect u from v, forbidden sets that
strip a terminal of its edges, and forbidden edges that lie on a longest path
neighbourhood (edges incident to u / v, the direct u-v chain).
The expected "no path" flag is computed here by a plain BFS, independently of
both implementations.
"""
import json
import random
import sys

ROOT = __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))  # project root


def read_graph(path):
    t = open(path).read().split()
    n, m = int(t[0]), int(t[1])
    return n, [(int(t[2 + 3 * i]), int(t[3 + 3 * i]), int(t[4 + 3 * i])) for i in range(m)]


def comp_of(n, edges, F, s):
    adj = [[] for _ in range(n)]
    for i, (a, b, _) in enumerate(edges):
        if i not in F:
            adj[a].append(b)
            adj[b].append(a)
    seen = {s}
    st = [s]
    while st:
        x = st.pop()
        for y in adj[x]:
            if y not in seen:
                seen.add(y)
                st.append(y)
    return seen


def main():
    seed = int(sys.argv[1])
    out_q, out_meta = sys.argv[2], sys.argv[3]
    rng = random.Random(seed)
    n, edges = read_graph(f"{ROOT}/data/jgraph.txt")
    m = len(edges)
    deg = [0] * n
    inc = [[] for _ in range(n)]
    for i, (a, b, _) in enumerate(edges):
        deg[a] += 1
        deg[b] += 1
        inc[a].append(i)
        inc[b].append(i)
    leaves = [x for x in range(n) if deg[x] == 1]
    inner = [x for x in range(n) if deg[x] > 1]
    full = comp_of(n, edges, set(), 0)
    assert len(full) == n, "graph expected connected"
    bridges = [e for e in range(m) if len(comp_of(n, edges, {e}, 0)) < n]
    nonbridge = [e for e in range(m) if e not in set(bridges)]
    # minimal 2-edge cuts made of two non-bridge edges
    cuts2 = []
    for i, e in enumerate(nonbridge):
        for f in nonbridge[i + 1:]:
            if len(comp_of(n, edges, {e, f}, 0)) < n:
                cuts2.append((e, f))

    qs = []  # (u, v, f1, f2, tag)

    def pair():
        u = rng.randrange(n)
        v = rng.randrange(n)
        while v == u:
            v = rng.randrange(n)
        return u, v

    def leafpair(i):
        # alternate: leaf->inner, inner->leaf, leaf->leaf
        if i % 3 == 0:
            return rng.choice(leaves), rng.choice(inner)
        if i % 3 == 1:
            return rng.choice(inner), rng.choice(leaves)
        return tuple(rng.sample(leaves, 2))

    def split_pair(F):
        """u, v on opposite sides of the disconnecting set F."""
        side = comp_of(n, edges, set(F), edges[F[0]][0])
        other = [x for x in range(n) if x not in side]
        u, v = rng.choice(sorted(side)), rng.choice(other)
        return (u, v) if rng.random() < 0.5 else (v, u)

    # ---- block A: no forbidden edge (100)
    for _ in range(80):
        qs.append((*pair(), -1, -1, "A_random"))
    for _ in range(5):
        x = rng.randrange(n)
        qs.append((x, x, -1, -1, "A_u_eq_v"))
    for i in range(15):
        qs.append((*leafpair(i), -1, -1, "A_leaf"))

    # ---- block B: one forbidden edge (100)
    for _ in range(50):
        qs.append((*pair(), rng.randrange(m), -1, "B_random"))
    for _ in range(5):
        x = rng.randrange(n)
        qs.append((x, x, rng.choice(inc[x]), -1, "B_u_eq_v"))
    for i in range(10):
        qs.append((*leafpair(i), rng.randrange(m), -1, "B_leaf"))
    for i in range(15):  # bridge between u and v -> no path
        e = rng.choice(bridges)
        u, v = split_pair([e])
        if i < 4:  # leaf terminal whose own edge is forbidden
            lf = rng.choice(leaves)
            e = inc[lf][0]
            other = rng.choice([x for x in range(n) if x != lf])
            u, v = (lf, other) if i % 2 == 0 else (other, lf)
        qs.append((u, v, e, -1, "B_disconnect"))
    for _ in range(10):  # forbid the direct chain between adjacent u, v
        e = rng.randrange(m)
        a, b, _ = edges[e]
        if rng.random() < 0.5:
            a, b = b, a
        qs.append((a, b, e, -1, "B_direct_chain"))
    for _ in range(10):  # forbid an edge incident to u or v, written as "-1 f"
        u, v = pair()
        qs.append((u, v, -1, rng.choice(inc[rng.choice([u, v])]), "B_incident_minus1_first"))

    # ---- block C: two distinct forbidden edges (100)
    for _ in range(45):
        qs.append((*pair(), *rng.sample(range(m), 2), "C_random"))
    for _ in range(5):
        x = rng.randrange(n)
        qs.append((x, x, *rng.sample(range(m), 2), "C_u_eq_v"))
    for i in range(10):
        qs.append((*leafpair(i), *rng.sample(range(m), 2), "C_leaf"))
    for _ in range(10):  # a real 2-edge cut (neither edge is a bridge) between u and v
        F = list(rng.choice(cuts2))
        rng.shuffle(F)
        qs.append((*split_pair(F), F[0], F[1], "C_disconnect_2cut"))
    for _ in range(5):  # a bridge plus a random second edge
        e = rng.choice(bridges)
        f = rng.choice([x for x in range(m) if x != e])
        u, v = split_pair([e])
        qs.append((u, v, f, e, "C_disconnect_bridge_plus"))
    for i in range(5):  # leaf terminal whose only edge is forbidden (+1 other) -> isolated
        x = rng.choice(leaves)
        other = rng.choice([y for y in range(n) if y != x])
        u, v = (x, other) if i % 2 == 0 else (other, x)
        f = rng.choice([e for e in range(m) if e != inc[x][0]])
        F = [inc[x][0], f] if i % 2 == 0 else [f, inc[x][0]]
        qs.append((u, v, F[0], F[1], "C_isolated_terminal"))
    for _ in range(10):  # two edges incident to u (u keeps >= 1 edge when deg >= 3)
        u = rng.choice([x for x in range(n) if deg[x] >= 3])
        v = rng.choice([y for y in range(n) if y != u])
        qs.append((u, v, *rng.sample(inc[u], 2), "C_two_incident_u"))
    for _ in range(10):  # one edge at u and one at v
        u, v = pair()
        f1, f2 = rng.choice(inc[u]), rng.choice(inc[v])
        while f2 == f1:
            u, v = pair()
            f1, f2 = rng.choice(inc[u]), rng.choice(inc[v])
        qs.append((u, v, f1, f2, "C_incident_u_and_v"))

    assert len(qs) == 300
    assert all((f1 < 0 and f2 < 0) for (_, _, f1, f2, _) in qs[:100])
    assert all(((f1 < 0) != (f2 < 0)) for (_, _, f1, f2, _) in qs[100:200])
    assert all((f1 >= 0 and f2 >= 0 and f1 != f2) for (_, _, f1, f2, _) in qs[200:])

    meta = []
    for (u, v, f1, f2, tag) in qs:
        F = {x for x in (f1, f2) if x >= 0}
        nopath = (u != v) and (v not in comp_of(n, edges, F, u))
        meta.append({"u": u, "v": v, "f": [f1, f2], "tag": tag, "expect_no_path": nopath,
                     "u_leaf": deg[u] == 1, "v_leaf": deg[v] == 1})
    with open(out_q, "w") as fh:
        fh.write(f"{len(qs)}\n")
        for (u, v, f1, f2, _) in qs:
            fh.write(f"{u} {v} {f1} {f2}\n")
    json.dump({"seed": seed, "bridges": bridges, "n_2cuts": len(cuts2), "queries": meta},
              open(out_meta, "w"))
    from collections import Counter
    print("tags:", dict(Counter(q[4] for q in qs)))
    print("u==v:", sum(q[0] == q[1] for q in qs),
          " leaf endpoint:", sum(x["u_leaf"] or x["v_leaf"] for x in meta),
          " expected no-path:", sum(x["expect_no_path"] for x in meta),
          " bridges:", len(bridges), " 2-edge cuts (non-bridge pairs):", len(cuts2))


if __name__ == "__main__":
    main()
