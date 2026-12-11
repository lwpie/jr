#!/usr/bin/env python3
"""WHAT-IF variant: the contested "6の字" (tadpole) reading of 大回り乗車.

Rule reading (contested -- JR answers are inconsistent; NOT part of the main results):
a route may END at a station B it has already passed once (A -> ... -> B -> loop -> B), on a ticket A->B.
Starting with a loop is never allowed.

Computation on the station graph data/sgraph.txt (node = station idx, edge id = line index):
for every station B of degree >= 3, every edge e = (n, B) incident to B and every other station A (A != B, A != n):
    q(A, B, e) = longest simple path A -> n in the graph without e  (the path may or may not pass B)  + w(e)
    tadpole10(A, B) = max(longest10(A, B), max_e q(A, B, e))
(A path that avoids B is an ordinary simple route A -> B, so tadpole10 >= longest10 anyway.)
One solver "bulk" query per (A, e) with e as forbidden edge.

Outputs
  data/parquet/pairs_tadpole.parquet  a, b (a = start, b = end junction), a_idx, b_idx, tadpole10, longest10,
                                      dist10, fare_ticket, via_neighbour (sid of n, NULL if the simple route wins),
                                      via_edge, loop (true if the best route really passes B twice)
  out/routes_variant/tpNNN.json       top-3 minimum-fare tadpole routes (route file format + "revisit": B)
  out/variant_tadpole.json            web-page export {note, minfare_top[10], ladder[]}
  report on stdout

Usage: .venv/bin/python -I src/variant_tadpole.py [--threads 8] [--force]   (--force re-runs the bulk solver)
"""
import argparse
import json
import os
import subprocess
import sys
import time
from collections import Counter, defaultdict

import duckdb
import pyarrow as pa

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
import pipeline  # noqa: E402  (route helpers only)

DATA = os.path.join(ROOT, "data")
PQ = os.path.join(DATA, "parquet")
WORK = os.path.join(DATA, "work")
OUT = os.path.join(ROOT, "out")
SGRAPH = os.path.join(DATA, "sgraph.txt")
SOLVER = os.path.join(ROOT, "build", "solver")
SIMPLE_OPT10 = 10354          # simple-path optimum at minimum fare (北小金 -> 馬橋)
FAN_REF = ("本千葉", "蘇我", 10519)   # published fan value
NOTE = ("WHAT-IF variant '6の字' (tadpole): the route may end at a station B it already passed once "
        "(A -> ... -> B -> loop -> B) on a ticket A->B. This reading is contested (JR answers are "
        "inconsistent) and is NOT part of the main simple-path results. Starting with a loop is never allowed.")


def pq(name):
    return os.path.join(PQ, name + ".parquet")


def run_solver(args, *extra):
    cmd = [SOLVER, *map(str, extra), str(args.threads)]
    t0 = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"solver failed: {cmd}\n{r.stderr}")
    return time.time() - t0


def write_queries(path, qs):
    with open(path, "w") as f:
        f.write(f"{len(qs)}\n")
        for q in qs:
            f.write(" ".join(map(str, q)) + "\n")


def load_graph():
    with open(SGRAPH) as f:
        n, m = map(int, f.readline().split())
        edges = [tuple(map(int, f.readline().split())) for _ in range(m)]
    return n, edges


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    t_all = time.time()
    os.makedirs(WORK, exist_ok=True)
    n, edges = load_graph()
    c = duckdb.connect()
    sids = [r[0] for r in c.execute(f"select sid from '{pq('station_index')}' order by idx").fetchall()]
    assert len(sids) == n
    inc = defaultdict(list)
    for eid, (u, v, w) in enumerate(edges):
        inc[u].append(eid)
        inc[v].append(eid)
    junc = sorted(b for b in range(n) if len(inc[b]) >= 3)

    # ---------------------------------------------------------- bulk queries
    qs = []
    for b in junc:
        for eid in inc[b]:
            u, v, w = edges[eid]
            nb = v if u == b else u
            for a in range(n):
                if a != b and a != nb:
                    qs.append((a, nb, eid, -1))
    qf, of = os.path.join(WORK, "tadpole_q.txt"), os.path.join(WORK, "tadpole_out.txt")
    write_queries(qf, qs)
    cached = (not args.force and os.path.exists(of)
              and sum(1 for _ in open(of)) == len(qs) and os.path.getmtime(of) > os.path.getmtime(SGRAPH))
    if cached:
        print(f"tadpole: reusing {of} ({len(qs)} results)")
        dt = 0.0
    else:
        print(f"tadpole: {len(junc)} junctions, {len(qs)} bulk queries, {args.threads} threads ...", flush=True)
        dt = run_solver(args, "bulk", SGRAPH, qf, of)
        print(f"tadpole: solver {dt:.1f} s")
    with open(of) as f:
        vals = [int(x) for x in f.read().split()]
    assert len(vals) == len(qs)

    # ---------------------------------------------------------- aggregate
    simple = {}
    # fare_ticket is NULL for pairs with sold = false (data/unsold_pairs.json): they keep their tadpole row but get
    # no fare level (excluded from the minimum-fare top and the ladder below)
    for a, b, L, d, ft in c.execute(f"select a_idx,b_idx,longest10,dist10,fare_ticket from '{pq('pairs')}'").fetchall():
        simple[(a, b)] = simple[(b, a)] = (L, d, ft)
    best = {}   # (a, b) -> (val, nb, eid)
    for (a, nb, eid, _), val in zip(qs, vals):
        if val <= 0:
            continue
        u, v, w = edges[eid]
        b = v if u == nb else u
        tot = val + w
        cur = best.get((a, b))
        if cur is None or tot > cur[0]:
            best[(a, b)] = (tot, nb, eid)
    rows = []
    n_below = 0
    for b in junc:
        for a in range(n):
            if a == b:
                continue
            L, d, ft = simple[(a, b)]
            tot, nb, eid = best.get((a, b), (-1, None, None))
            if tot < L:   # cannot happen unless the longest route is the single edge (a, b)
                n_below += 1
            loop = tot > L
            tp = max(tot, L)
            rows.append((sids[a], sids[b], a, b, tp, L, d, ft,
                         sids[nb] if loop else None, eid if loop else None, loop))
    names = ["a", "b", "a_idx", "b_idx", "tadpole10", "longest10", "dist10", "fare_ticket",
             "via_neighbour", "via_edge", "loop"]
    tbl = pa.table({k: list(col) for k, col in zip(names, zip(*rows))})
    c.register("tp", tbl)
    c.execute(f"copy (select * from tp order by b_idx, a_idx) to '{pq('pairs_tadpole')}' (format parquet)")
    print(f"tadpole: {len(rows)} ordered pairs -> {pq('pairs_tadpole')}; "
          f"{sum(r[-1] for r in rows)} pairs gain from a loop; single-edge cases below simple: {n_below}")

    # ---------------------------------------------------------- min-fare top + ladder
    minf = c.execute(f"select min(fare_ticket) from '{pq('pairs')}' where sold").fetchone()[0]
    top = c.execute(f"""select a,b,a_idx,b_idx,tadpole10,longest10,dist10,via_neighbour,via_edge,loop from tp
                        where fare_ticket={minf} order by tadpole10 desc, dist10, a, b limit 15""").fetchall()
    print(f"\nBest minimum-fare ({minf} yen) tadpole routes (simple-path optimum {SIMPLE_OPT10 / 10:.1f} km):")
    print(f"{'#':>3} {'start':<14}{'end (revisit)':<14}{'km':>8}{'gain':>7}{'pair simple':>12}{'direct':>8}  via")
    for k, (a, b, ai, bi, tp, L, d, nb, eid, loop) in enumerate(top, 1):
        print(f"{k:>3} {a:<14}{b:<14}{tp / 10:>8.1f}{(tp - SIMPLE_OPT10) / 10:>+7.1f}{L / 10:>12.1f}{d / 10:>8.1f}  {nb}")
    fa, fb, fv = FAN_REF
    r = c.execute(f"select tadpole10, longest10, fare_ticket, via_neighbour from tp where a='{fa}' and b='{fb}'").fetchone()
    print(f"published fan value {fa}->{fb} {fv / 10:.1f} km; computed: "
          f"{r[0] / 10:.1f} km (simple {r[1] / 10:.1f}, fare {r[2]}, via {r[3]})" if r else "fan reference pair not found")

    # ladder: tadpole variant = best of simple routes (all pairs) and tadpole routes (junction ends)
    lad = c.execute(f"""
      with s as (select fare_ticket f, max(longest10) m from '{pq('pairs')}' where sold group by 1),
           t as (select fare_ticket f, max(tadpole10) m from tp where fare_ticket is not null group by 1),
           lv as (select s.f, greatest(s.m, coalesce(t.m, 0)) tm, s.m sm from s left join t using (f)),
           cum as (select f, max(sm) over (order by f) simple10, max(tm) over (order by f) tadpole10 from lv)
      select f, simple10, tadpole10,
             simple10 > coalesce(lag(simple10) over (order by f), -1) sfront,
             tadpole10 > coalesce(lag(tadpole10) over (order by f), -1) tfront
      from cum order by f""").fetchall()
    ladder = [{"ticket": f, "simple10": s, "tadpole10": t} for f, s, t, sf, tf in lad if sf or tf]
    print("\nFare ladder frontier (levels where either variant improves):")
    print(f"{'ticket':>7}{'simple km':>11}{'tadpole km':>12}{'gain':>7}  tadpole example")
    for e in ladder:
        ex = c.execute(f"""select a||' -> '||b||' (direct '||(dist10/10.0)||' km)' from tp
                           where fare_ticket<={e['ticket']} and tadpole10={e['tadpole10']} and loop
                           order by dist10, a, b limit 1""").fetchone()
        print(f"{e['ticket']:>7}{e['simple10'] / 10:>11.1f}{e['tadpole10'] / 10:>12.1f}"
              f"{(e['tadpole10'] - e['simple10']) / 10:>+7.1f}  {ex[0] if ex else '(simple route)'}")

    # ---------------------------------------------------------- station sequences (top 10, kbest K=1)
    sids2, idx, seg, deg = pipeline.route_tools()
    assert sids2 == sids
    top10 = top[:10]
    kq = [(ai, nb_i, eid, -1) for a, b, ai, bi, tp, L, d, nb, eid, loop in top10
          for nb_i in [idx[nb]] if loop]
    assert len(kq) == len(top10), "a top route without loop -- extend the sequence export"
    kf, kof = os.path.join(WORK, "tadpole_kq.txt"), os.path.join(WORK, "tadpole_kout.jsonl")
    write_queries(kf, kq)
    run_solver(args, "kbest", SGRAPH, kf, kof, 1)
    kres = [json.loads(l) for l in open(kof) if l.strip()]
    segkm = {}
    for sa, sb, km in c.execute(f"select a,b,km from '{pq('tokyo_segments')}'").fetchall():
        segkm[frozenset((sa, sb))] = round(km * 10)
    rdir = os.path.join(OUT, "routes_variant")
    os.makedirs(rdir, exist_ok=True)
    minfare_top = []
    print("\nTop-3 station sequences (independent re-check on tokyo_segments):")
    for k, ((a, b, ai, bi, tp, L, d, nb, eid, loop), kr) in enumerate(zip(top10, kres), 1):
        p = kr["paths"][0]
        st = p["nodes"] + [bi]
        assert p["len"] + edges[eid][2] == tp, (p["len"], tp)
        # independent check: names + tokyo_segments sums, visit counts
        names_ = [sids[x] for x in st]
        km10 = sum(segkm[frozenset((names_[i], names_[i + 1]))] for i in range(len(names_) - 1))
        cnt = Counter(names_)
        ok = (km10 == tp and names_[0] == a and names_[-1] == b and cnt[b] == 2
              and all(v == 1 for s, v in cnt.items() if s != b)
              and len({frozenset((names_[i], names_[i + 1])) for i in range(len(names_) - 1)}) == len(names_) - 1)
        assert ok, f"re-check failed for {a}->{b}"
        minfare_top.append({"a": a, "b": b, "total10": tp, "gain10": tp - SIMPLE_OPT10, "st": st})
        if k <= 3:
            rid = f"tp{k:03d}"
            first_b = names_.index(b)
            obj = {"id": rid, "a": a, "b": b, "total10": tp, "direct10": d, "stations": names_,
                   "junction_legs": pipeline.junction_legs(st, seg, deg, sids), "n_stations": len(st),
                   "revisit": b, "variant": "tadpole (6の字) what-if", "loop_from_index": first_b}
            with open(os.path.join(rdir, rid + ".json"), "w") as f:
                json.dump(obj, f, ensure_ascii=False, indent=1)
            print(f"  {rid}: {a} -> {b}  {tp / 10:.1f} km, {len(st)} stops, first visit of {b} at position "
                  f"{first_b}, loop {(tp - sum(segkm[frozenset((names_[i], names_[i + 1]))] for i in range(first_b))) / 10:.1f} km; "
                  f"re-check OK (sum {km10 / 10:.1f} km, {b} x2, others x1, last = {b})")

    with open(os.path.join(OUT, "variant_tadpole.json"), "w") as f:
        json.dump({"note": NOTE, "min_ticket": minf, "simple_opt10": SIMPLE_OPT10,
                   "minfare_top": minfare_top, "ladder": ladder}, f, ensure_ascii=False)
    print(f"\nwrote {os.path.join(OUT, 'variant_tadpole.json')}; total {time.time() - t_all:.1f} s (solver {dt:.1f} s)")


if __name__ == "__main__":
    main()
