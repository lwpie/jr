#!/usr/bin/env python3
"""Reproduce the HiGHS failures behind the ILP/DP mismatch found in review.

tests/xval/highs_bug_models.json holds real-graph queries together with the
subtour cuts (pooled from earlier queries of the same worker) that were active
when ref_check.ilp_query returned a value below the true optimum.  For each
model and for several HiGHS option sets this script

  1. rebuilds the first MILP of the lazy-cut loop independently of ref_check
     and checks that the true longest path (exhaustive DFS, same value as the
     frontier DP) is a FEASIBLE 0/1 point of it;
  2. solves that MILP once and reports when HiGHS calls a value "Optimal"
     that is below this feasible point;
  3. runs the whole lazy-cut loop through ref_check.ilp_query from the same
     pooled cuts and checks every cut in the final pool against the true path.

Since all cuts hold for the true path, every MILP of the loop contains it, so
a final answer below the true value is a solver failure, not a modelling
error.  (A single MILP of the loop may legitimately report MORE than the true
value: it is a relaxation until all subtours are cut off.)
"""
import json
import os
import sys
import warnings

import numpy as np
from scipy.optimize import milp, LinearConstraint, Bounds
from scipy.sparse import coo_matrix

ROOT = __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))  # project root
sys.path.insert(0, f"{ROOT}/src")
import ref_check as RC  # noqa: E402


def build(n, edges, u, v, F, cuts):
    allowed = [i for i in range(len(edges)) if i not in F]
    ne = len(allowed)
    nv = ne + n
    eidx = {e: j for j, e in enumerate(allowed)}
    c = np.zeros(nv)
    for j, e in enumerate(allowed):
        c[j] = -edges[e][2]
    lb, ub = np.zeros(nv), np.ones(nv)
    lb[ne + u] = ub[ne + u] = 1
    lb[ne + v] = ub[ne + v] = 1
    rows, cols, vals = [], [], []
    for j, e in enumerate(allowed):
        a, b, _ = edges[e]
        rows += [a, b]
        cols += [j, j]
        vals += [1.0, 1.0]
    lo, hi = [0.0] * n, [0.0] * n
    for k in range(n):
        if k in (u, v):
            lo[k] = hi[k] = 1.0
        else:
            rows.append(k)
            cols.append(ne + k)
            vals.append(-2.0)
    row = n
    for S, k in cuts:
        S = set(S)
        for j, e in enumerate(allowed):
            a, b, _ = edges[e]
            if a in S and b in S:
                rows.append(row)
                cols.append(j)
                vals.append(1.0)
        for s in S:
            if s != k:
                rows.append(row)
                cols.append(ne + s)
                vals.append(-1.0)
        lo.append(-np.inf)
        hi.append(0.0)
        row += 1
    A = coo_matrix((vals, (rows, cols)), shape=(row, nv)).tocsr()
    return c, A, np.array(lo), np.array(hi), lb, ub, eidx, ne, nv


def path_satisfies(n, edges, P, cuts):
    """Does the path P (edge ids) satisfy every pooled cut  x(E(S)) <= y(S) - y_k ?"""
    on = set()
    for e in P:
        on.add(edges[e][0])
        on.add(edges[e][1])
    for S, k in cuts:
        S = set(S)
        lhs = sum(1 for e in P if edges[e][0] in S and edges[e][1] in S)
        if lhs > len(S & on) - (1 if k in on else 0):
            return False
    return True


def main():
    warnings.simplefilter("ignore")
    n, edges = RC.read_graph(f"{ROOT}/data/jgraph.txt")
    mf = f"{ROOT}/tests/xval/highs_bug_models.json"
    if not os.path.exists(mf):
        raise SystemExit("xval_highs_repro: tests/xval/highs_bug_models.json not found: local review input (the MILP "
                         "models of an earlier review), not in the repository and not produced by any script here; "
                         "this check is optional")
    models = json.load(open(mf))
    option_sets = [
        ("HiGHS defaults (as originally shipped)", {}),
        ("mip_rel_gap=0", {"mip_rel_gap": 0.0}),
        ("mip_rel_gap=0, presolve off", {"mip_rel_gap": 0.0, "presolve": False}),
        ("mip_rel_gap=0, mip_feasibility_tolerance=1e-9",
         {"mip_rel_gap": 0.0, "mip_feasibility_tolerance": 1e-9}),
        ("current ref_check (best of MILP_OPTION_SETS)", None),
    ]
    nwrong = {name: 0 for name, _ in option_sets}
    for mdl in models:
        u, v, F = mdl["u"], mdl["v"], frozenset(mdl["F"])
        T, P = mdl["true_optimum"], mdl["true_path_edges"]
        assert RC._is_simple_path(n, edges, u, v, P, F)
        assert sum(edges[e][2] for e in P) == T
        cuts0 = [(frozenset(S), k) for S, k in mdl["cuts"]]
        # (a) the first MILP of the lazy loop, built here independently
        c, A, lo, hi, lb, ub, eidx, ne, nv = build(n, edges, u, v, F, mdl["cuts"])
        x = np.zeros(nv)
        for e in P:
            x[eidx[e]] = 1
            x[ne + edges[e][0]] = 1
            x[ne + edges[e][1]] = 1
        Ax = A @ x
        feasible = bool(np.all(Ax >= lo - 1e-9) and np.all(Ax <= hi + 1e-9)
                        and np.all(x >= lb) and np.all(x <= ub))
        print(f"query u={u} v={v} F={sorted(F)}: {len(cuts0)} pooled cuts; true longest path {T} "
              f"(exhaustive DFS = frontier DP) is a feasible point of the first MILP: {feasible}")
        for name, opts in option_sets:
            first = None
            if opts is not None:
                res = milp(c, constraints=LinearConstraint(A, lo, hi), integrality=np.ones(nv),
                           bounds=Bounds(lb, ub), options=dict(opts))
                first = None if res.x is None else int(round(-res.fun))
            # (b) the whole lazy-cut loop as ref_check runs it, starting from the
            #     same pooled cuts.  Every cut ever added is checked against the
            #     true path, so every MILP in the loop contains it and a final
            #     answer below T can only be a solver failure.  For the single
            #     option sets the node filter is switched off so that the models
            #     are the ones that originally failed; the last line is
            #     ref_check as it is now (node filter + best of both settings).
            pool = list(cuts0)
            if opts is None:
                ans = RC.ilp_query(n, edges, u, v, F, cut_pool=pool)
            else:
                ans = RC.ilp_query(n, edges, u, v, F, cut_pool=pool, option_sets=[opts], reduce=False)
            valid = path_satisfies(n, edges, P, pool)
            notes = []
            if first is not None and first < T:
                notes.append(f"first MILP 'optimal' = {first} < feasible {T}")
            if ans != T:
                notes.append("FINAL ANSWER WRONG")
                nwrong[name] += 1
            print(f"    {name:46s} final answer={ans:6d} true={T} all {len(pool)} cuts hold for the true path={valid}"
                  f"  {'; '.join(notes) if notes else 'ok'}")
    print("wrong final answers per option set:", json.dumps(nwrong), f"(of {len(models)} models)")


if __name__ == "__main__":
    main()
