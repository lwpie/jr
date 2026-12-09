#!/usr/bin/env python3
"""Compare `solver bulk` answers with the ILP reference (and optionally with
the exhaustive DFS) on a query file, and adjudicate every mismatch with a
certificate instead of trusting either side.

  xval_compare.py <queries.txt> <bulk.txt> <ilp.txt> [brute.jsonl] [meta.json]

  bulk.txt   one answer per line (solver bulk output)
  ilp.txt    "index answer" per line (ref_check.py ilp output) or one answer per line
  brute.jsonl  build/brute_dfs output (third method)

Adjudication of a mismatch (answers are path lengths, larger is better):
  * the side with the larger answer must exhibit a path: the solver's top path
    comes from `solver kbest 1`, the ILP's from ilp_query(return_path=True);
    the path is re-checked here (simple, u..v, avoids F, weights sum);
  * a checked path longer than the other side's answer proves that side wrong.
"""
import json
import subprocess
import sys

ROOT = __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))  # project root
sys.path.insert(0, f"{ROOT}/src")
import ref_check as RC  # noqa: E402

G = f"{ROOT}/data/jgraph.txt"


def read_answers(path):
    out = {}
    for i, l in enumerate(open(path).read().split("\n")):
        t = l.split()
        if not t:
            continue
        if len(t) == 2:
            if t[1] != "NA":  # ref_check writes NA when HiGHS produced no answer
                out[int(t[0])] = int(t[1])
        else:
            out[i] = int(t[0])
    return out


def main():
    qpath, bpath, ipath = sys.argv[1:4]
    brpath = sys.argv[4] if len(sys.argv) > 4 else None
    mpath = sys.argv[5] if len(sys.argv) > 5 else None
    n, edges = RC.read_graph(G)
    raw = [tuple(int(x) for x in l.split()) for l in open(qpath).read().splitlines()[1:] if l.strip()]
    bulk = read_answers(bpath)
    ilp = read_answers(ipath)
    brute = [json.loads(l) for l in open(brpath)] if brpath else None
    meta = json.load(open(mpath))["queries"] if mpath else None
    assert len(bulk) == len(raw), (len(bulk), len(raw))
    stats = {"queries": len(raw), "ilp_answers": len(ilp), "bulk_vs_ilp_mismatch": 0,
             "bulk_vs_brute_mismatch": 0, "ilp_vs_brute_mismatch": 0,
             "no_path": 0, "u_eq_v": 0, "by_forbidden_count": {}}
    mism = []
    for i, (u, v, f1, f2) in enumerate(raw):
        k = (f1 >= 0) + (f2 >= 0)
        d = stats["by_forbidden_count"].setdefault(str(k), {"queries": 0, "mismatch": 0, "no_path": 0})
        d["queries"] += 1
        stats["no_path"] += bulk[i] == -1
        d["no_path"] += bulk[i] == -1
        stats["u_eq_v"] += u == v
        if i in ilp and ilp[i] != bulk[i]:
            stats["bulk_vs_ilp_mismatch"] += 1
            d["mismatch"] += 1
            mism.append(i)
        if brute:
            stats["bulk_vs_brute_mismatch"] += brute[i]["best"] != bulk[i]
            if i in ilp:
                stats["ilp_vs_brute_mismatch"] += brute[i]["best"] != ilp[i]
    if meta:
        stats["leaf_endpoint_queries"] = sum(1 for x in meta if x["u_leaf"] or x["v_leaf"])
        stats["bfs_no_path_flag_disagreements"] = sum(
            1 for i, x in enumerate(meta) if x["expect_no_path"] != (bulk[i] == -1))
        stats["u_eq_v_nonzero"] = sum(1 for i, (u, v, _, _) in enumerate(raw) if u == v and bulk[i] != 0)
    print(json.dumps(stats))
    for i in mism:
        u, v, f1, f2 = raw[i]
        F = frozenset(x for x in (f1, f2) if x >= 0)
        verdict = "undecided"
        if bulk[i] > ilp[i]:
            qf = f"{ROOT}/tests/xval/_adj_q.txt"
            of = f"{ROOT}/tests/xval/_adj_k.jsonl"
            open(qf, "w").write(f"1\n{u} {v} {f1} {f2}\n")
            subprocess.run([f"{ROOT}/build/solver", "kbest", G, qf, of, "1", "1"], check=True,
                           capture_output=True)
            p = json.loads(open(of).read())["paths"]
            if p and RC._is_simple_path(n, edges, u, v, p[0]["edges"], F) and \
                    sum(edges[e][2] for e in p[0]["edges"]) == bulk[i]:
                verdict = "ILP WRONG (solver's path is a valid simple path longer than the ILP answer)"
        else:
            tot, path = RC.ilp_query(n, edges, u, v, F, return_path=True)
            if path is not None and tot > bulk[i] and RC._is_simple_path(n, edges, u, v, path, F):
                verdict = "SOLVER WRONG (ILP path is a valid simple path longer than the solver answer)"
        print(json.dumps({"mismatch_query": i, "u": u, "v": v, "F": sorted(F), "bulk": bulk[i],
                          "ilp": ilp[i], "brute": brute[i]["best"] if brute else None,
                          "verdict": verdict}))
    sys.exit(1 if mism or stats["bulk_vs_brute_mismatch"] else 0)


if __name__ == "__main__":
    main()
