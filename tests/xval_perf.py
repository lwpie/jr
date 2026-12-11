#!/usr/bin/env python3
"""Bulk throughput on 5,000 random real-graph queries (tests/xval/perf5000_q.txt)
and a pruned-vs-unpruned consistency check (bulk vs kbest K=1)."""
import json
import os
import subprocess
import time

ROOT = __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))  # project root
G = f"{ROOT}/data/jgraph.txt"
S = f"{ROOT}/build/solver"
W = f"{ROOT}/tests/xval"
Q = f"{W}/perf5000_q.txt"


def run(args):
    t = time.perf_counter()
    subprocess.run(args, check=True, capture_output=True)
    return time.perf_counter() - t


for _f, _why in ((G, 'run src/export_jgraph.py first'), (S, 'compile build/solver first (g++, see README)'),
                 (Q, 'local review input (5,000 query lines of the real graph), not in the repository and not '
                     'produced by any script here; this check is optional')):
    if not os.path.exists(_f):
        raise SystemExit(f'xval_perf: {os.path.relpath(_f, ROOT)} not found: {_why}')
nq = int(open(Q).readline())
res = {"queries": nq, "loadavg_before": os.getloadavg()[0]}
walls = [run([S, "bulk", G, Q, f"{W}/perf5000_bulk.txt", "8"]) for _ in range(5)]
res["bulk_8_threads_wall_s"] = [round(x, 3) for x in walls]
best, med = min(walls), sorted(walls)[len(walls) // 2]
res["ms_per_query_best"] = round(1000 * best / nq, 4)
res["ms_per_query_median"] = round(1000 * med / nq, 4)
res["est_50000_queries_s_median"] = round(med / nq * 50000, 2)
# startup cost (edge-order search) measured with an empty query file
open(f"{W}/perf_empty_q.txt", "w").write("0\n")
res["startup_s"] = round(min(run([S, "bulk", G, f"{W}/perf_empty_q.txt", f"{W}/perf_empty_out.txt", "8"])
                             for _ in range(3)), 3)
w1 = run([S, "bulk", G, Q, f"{W}/perf5000_bulk1.txt", "1"])
res["bulk_1_thread_wall_s"] = round(w1, 3)
res["ms_per_query_1_thread"] = round(1000 * w1 / nq, 4)
res["output_identical_1_vs_8_threads"] = open(f"{W}/perf5000_bulk.txt").read() == open(f"{W}/perf5000_bulk1.txt").read()
wk = run([S, "kbest", G, Q, f"{W}/perf5000_k1.jsonl", "1", "8"])
res["kbest_K1_8_threads_wall_s"] = round(wk, 3)
b = [int(x) for x in open(f"{W}/perf5000_bulk.txt").read().split()]
k = [json.loads(l) for l in open(f"{W}/perf5000_k1.jsonl")]
res["bulk_vs_unpruned_kbest_top1_mismatch"] = sum(
    1 for a, r in zip(b, k) if a != (r["paths"][0]["len"] if r["paths"] else -1))
res["answers_minus1"] = b.count(-1)
res["answers_zero"] = b.count(0)
res["answer_max"] = max(b)
print(json.dumps(res))
