#!/usr/bin/env python3
"""Real-graph smoke/timing test for build/solver."""
import json, random, subprocess, sys, time
ROOT = __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))  # project root
G = f"{ROOT}/data/jgraph.txt"
S = f"{ROOT}/build/solver"
n, m = map(int, open(G).readline().split())
def gen(rng, q):
    qs = []
    for _ in range(q):
        u, v = rng.randrange(n), rng.randrange(n)
        k = rng.choice([0, 1, 2])
        f = rng.sample(range(m), k) + [-1] * (2 - k)
        qs.append((u, v, f[0], f[1]))
    return qs
def write(path, qs):
    with open(path, "w") as fh:
        fh.write(f"{len(qs)}\n" + "".join(f"{a} {b} {c} {d}\n" for a, b, c, d in qs))
rng = random.Random(int(sys.argv[1]) if len(sys.argv) > 1 else 1)
nb = int(sys.argv[2]) if len(sys.argv) > 2 else 2000
qs = gen(rng, nb)
write(f"{ROOT}/tests/real_q.txt", qs)
t = time.time()
r = subprocess.run([S, "bulk", G, f"{ROOT}/tests/real_q.txt", f"{ROOT}/tests/real_bulk.txt", "8"], capture_output=True, text=True)
dt = time.time() - t
print(r.stderr.strip())
ans = [int(x) for x in open(f"{ROOT}/tests/real_bulk.txt").read().split()]
print(f"bulk: {nb} queries in {dt:.3f}s = {1000*dt/nb:.3f} ms/query (wall, 8 threads); -1 answers: {ans.count(-1)}, max {max(ans)}")
t = time.time()
subprocess.run([S, "bulk", G, f"{ROOT}/tests/real_q.txt", f"{ROOT}/tests/real_bulk1.txt", "1"], check=True, capture_output=True)
dt1 = time.time() - t
print(f"bulk single-thread: {1000*dt1/nb:.3f} ms/query")
same = open(f"{ROOT}/tests/real_bulk1.txt").read() == open(f"{ROOT}/tests/real_bulk.txt").read()
print("deterministic across thread counts:", same)
kq = qs[:20]
write(f"{ROOT}/tests/real_kq.txt", kq)
t = time.time()
subprocess.run([S, "kbest", G, f"{ROOT}/tests/real_kq.txt", f"{ROOT}/tests/real_kbest.jsonl", "50", "8"], check=True, capture_output=True)
dt = time.time() - t
recs = [json.loads(l) for l in open(f"{ROOT}/tests/real_kbest.jsonl")]
ok = all((r["paths"][0]["len"] if r["paths"] else -1) == a for r, a in zip(recs, ans[:20]))
print(f"kbest K=50: 20 queries in {dt:.3f}s; top-1 matches bulk: {ok}; counts: {[r['count'] for r in recs[:6]]}")
