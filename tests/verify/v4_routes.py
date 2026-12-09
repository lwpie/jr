#!/usr/bin/env python3
"""Check 4: every route file in out/routes/, every route in out/results.json, routes_*.parquet, and the fare ladder,
re-validated against tokyo_segments.parquet and pairs.parquet with independent code."""
import glob, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # needed with python -I
from common import *

g = Graph()
K, C = fare_tables()
errs = []
def E(*a):
    errs.append(a)
    if len(errs) <= 40: print("  ERROR", *a)

pp = {(a, b): r for a, b, *r in sql(f"select a_idx,b_idx,longest10,dist10,fare_ic,fare_ticket from '{PQ}/pairs.parquet'")}
assert len(pp) == g.n * (g.n - 1) // 2
line_of = {(min(i, j), max(i, j)): ln for i, j, e, f, ch, ln in g.edges}

def check_path(tag, st, total10):
    """st = list of station indices. simple, adjacent, km sum."""
    if len(set(st)) != len(st): E(tag, "not simple"); return False
    s = 0
    for x, y in zip(st, st[1:]):
        k = (min(x, y), max(x, y))
        if k not in g.w: E(tag, "non-adjacent", g.names[x], g.names[y]); return False
        s += g.w[k]
    if s != total10: E(tag, "km sum", s, "!= total10", total10); return False
    return True

def check_pair(tag, a, b, total10, dist10=None, ic=None, tk=None):
    L, d, pic, ptk = pp[(min(a, b), max(a, b))]
    if total10 > L: E(tag, "route longer than pairs.longest10", total10, L)
    if dist10 is not None and dist10 != d: E(tag, "dist10", dist10, d)
    if ic is not None and ic != pic: E(tag, "ic", ic, pic)
    if tk is not None and tk != ptk: E(tag, "ticket", tk, ptk)
    return L, d, pic, ptk

# ---------- ladder recomputed with ONE DuckDB query
lad_sql = sql(f"""
  with lv as (select fare_ticket, min(fare_ic) ic_lo, max(fare_ic) ic_hi, max(longest10) best_exact, count(*) n from '{PQ}/pairs.parquet' group by 1),
       cum as (select *, max(best_exact) over (order by fare_ticket rows between unbounded preceding and current row) best,
                         max(best_exact) over (order by fare_ticket rows between unbounded preceding and 1 preceding) prev from lv)
  select fare_ticket, ic_lo, ic_hi, best, best_exact, n, (prev is null or best > prev) frontier,
         (select count(*) from '{PQ}/pairs.parquet' p where p.fare_ticket <= cum.fare_ticket and p.longest10 = cum.best) n_arg
  from cum order by 1""")
lad_pq = sql(f"select fare_ticket,fare_ic,best10,best_exact10,n_pairs_at_fare,n_pairs,frontier from '{PQ}/ladder.parquet' order by 1")
if len(lad_sql) != len(lad_pq): E("ladder rows", len(lad_sql), len(lad_pq))
prev = -1
for (f, iclo, ichi, best, bex, n, fr, narg), (pf, pic, pbest, pbex, pn, pnarg, pfr) in zip(lad_sql, lad_pq):
    if (f, best, bex, n, bool(fr), narg) != (pf, pbest, pbex, pn, bool(pfr), pnarg): E("ladder row differs", (f, best, bex, n, fr, narg), (pf, pbest, pbex, pn, pfr, pnarg))
    if iclo != ichi: E("ticket level with two IC fares", f, iclo, ichi)
    if pic != iclo: E("ladder ic", f, pic, iclo)
    if pbest < prev: E("ladder not monotone", f)
    prev = pbest
# the ladder ordered by IC fare must give the same frontier
lad_ic = sql(f"""with lv as (select fare_ic, min(fare_ticket) t, max(longest10) b from '{PQ}/pairs.parquet' group by 1)
                 select t, max(b) over (order by fare_ic) from lv order by fare_ic""")
if [(t, b) for t, b in lad_ic] != [(r[0], r[3]) for r in lad_sql]: E("ladder by IC order differs from ladder by ticket order")
frontier = {r[0]: r[3] for r in lad_sql if r[6]}
print(f"ladder: {len(lad_sql)} levels, {len(frontier)} frontier levels; recomputed == ladder.parquet: {not errs}")

# ---------- out/routes/*.json
files = sorted(glob.glob(os.path.join(OUT, "routes", "*.json")))
n_ld = n_mf = 0
ld_seen = {}
for fp in files:
    r = json.load(open(fp))
    rid = os.path.basename(fp)[:-5]
    if r["id"] != rid: E(rid, "id mismatch")
    try:
        st = [g.idx[s] for s in r["stations"]]
    except KeyError as e:
        E(rid, "unknown station", e); continue
    if r["n_stations"] != len(st): E(rid, "n_stations")
    if (r["a"], r["b"]) != (r["stations"][0], r["stations"][-1]): E(rid, "endpoints", r["a"], r["b"])
    check_path(rid, st, r["total10"])
    L, d, ic, tk = check_pair(rid, st[0], st[-1], r["total10"], dist10=r["direct10"])
    # junction legs
    legs = r["junction_legs"]
    if sum(l["km10"] for l in legs) != r["total10"]: E(rid, "legs km sum")
    if legs[0]["frm"] != r["a"] or legs[-1]["to"] != r["b"] or any(x["to"] != y["frm"] for x, y in zip(legs, legs[1:])): E(rid, "legs not chained")
    pos = {s: k for k, s in enumerate(st)}
    for l in legs:
        i, j = pos[g.idx[l["frm"]]], pos[g.idx[l["to"]]]
        if not i < j: E(rid, "leg order"); continue
        if sum(g.km10(st[k], st[k + 1]) for k in range(i, j)) != l["km10"]: E(rid, "leg km", l)
        if any(g.deg[st[k]] != 2 for k in range(i + 1, j)): E(rid, "leg passes a junction", l)
        if j != len(st) - 1 and g.deg[st[j]] == 2: E(rid, "leg ends at a non-junction", l)
        ln = []
        for k in range(i, j):
            x = line_of[(min(st[k], st[k + 1]), max(st[k], st[k + 1]))]
            if not ln or ln[-1] != x: ln.append(x)
        if ln != l["lines"]: E(rid, "leg lines", l, ln)
    m = re.fullmatch(r"ld(\d+)_(\d+)", rid)
    if m:
        n_ld += 1
        f = int(m.group(1))
        if f not in frontier: E(rid, "level is not a frontier level")
        elif tk > f: E(rid, "pair fare above level", tk, f)
        elif L != frontier[f]: E(rid, "pair is not an argmax pair of the level", L, frontier[f])
        ld_seen.setdefault(f, {}).setdefault((st[0], st[-1]), []).append(r["total10"])
    elif re.fullmatch(r"mf\d{3}", rid):
        n_mf += 1
        if tk != min(frontier): E(rid, "not a min-fare pair")
    else:
        E(rid, "unexpected file name")
for f in frontier:
    if f not in ld_seen: E("frontier level without route file", f); continue
    for pr, tots in ld_seen[f].items():
        if max(tots) != frontier[f]: E("level", f, "pair", pr, "best route file != frontier km")
        if tots != sorted(tots, reverse=True): E("level", f, "routes of a pair not sorted")
    # the pair with the shortest direct distance among argmax pairs must be present
    i, j = sql(f"select a_idx,b_idx from '{PQ}/pairs.parquet' where fare_ticket<={f} and longest10={frontier[f]} order by dist10,a_idx,b_idx limit 1")[0]
    if (i, j) not in ld_seen[f] and (j, i) not in ld_seen[f]: E("level", f, "example pair missing")
print(f"route files: {len(files)} ({n_mf} mf, {n_ld} ld)")

# ---------- results.json
R = json.load(open(os.path.join(OUT, "results.json")))
if [s["sid"] for s in R["network"]["stations"]] != g.names: E("results.network.stations order")
if any(s["deg"] != g.deg[s["i"]] for s in R["network"]["stations"]): E("results.network deg")
if any(s["lat"] is None or s["lng"] is None for s in R["network"]["stations"]): E("results.network missing coords")
segs = {(min(a, b), max(a, b)): (w, R["network"]["lines"][li], bool(ch)) for a, b, w, li, ch in R["network"]["segments"]}
mine = {(min(i, j), max(i, j)): (e, ln, ch) for i, j, e, f, ch, ln in g.edges}
if segs != mine: E("results.network.segments differ from tokyo_segments")
if R["network"]["junctions"] != [i for i in range(g.n) if g.deg[i] >= 3]: E("results.network.junctions")
if R["fare"]["kansen"] != [[k, v, ticket(v)] for k, v in K if k <= 700]: E("results.fare.kansen")
if R["fare"]["chiho"] != [[k, v, ticket(v)] for k, v in C]: E("results.fare.chiho")
def check_robj(tag, r):
    st = r["st"]
    if (r["a"], r["b"]) != (st[0], st[-1]): E(tag, "endpoints")
    check_path(tag, st, r["total10"])
    check_pair(tag, r["a"], r["b"], r["total10"], r["dist10"], r["ic"], r["ticket"])
    if r["jn"] != [x for x in st if g.deg[x] >= 3]: E(tag, "jn")
mf = R["minfare"]
minf = min(frontier)
if mf["ticket"] != minf or R["fare"]["min_ticket"] != minf: E("min ticket")
pb = sql(f"select a_idx,b_idx,dist10,longest10 from '{PQ}/pairs.parquet' where fare_ticket={minf}")
if sorted((p["a"], p["b"], p["dist10"], p["longest10"]) for p in mf["pair_best"]) != sorted(pb): E("minfare.pair_best differs from pairs.parquet")
if [p["longest10"] for p in mf["pair_best"]] != sorted((p["longest10"] for p in mf["pair_best"]), reverse=True): E("pair_best not sorted")
routes = mf["routes"]
seen = set()
for k, r in enumerate(routes):
    tag = r["id"]
    if tag != f"mf{k+1:03d}": E(tag, "id/rank")
    check_robj(tag, r)
    if r["ticket"] != minf: E(tag, "not min fare")
    key = min(tuple(r["st"]), tuple(reversed(r["st"])))
    if key in seen: E(tag, "duplicate route")
    seen.add(key)
if [r["total10"] for r in routes] != sorted((r["total10"] for r in routes), reverse=True): E("minfare.routes not sorted desc")
first = {}
for r in routes: first.setdefault((r["a"], r["b"]), r["total10"])
for (a, b), t in first.items():
    if pp[(a, b)][0] != t: E("first route of pair != longest10", a, b)
# parquet copy of the same list
rm = sql(f"select rank,route_id,a,b,a_idx,b_idx,total10,dist10,skeleton_id,n_stations,stations from '{PQ}/routes_minfare.parquet' order by rank")
if len(rm) != len(routes): E("routes_minfare rows")
fam_of = {}
for row, r in zip(rm, routes):
    if (row[1], row[4], row[5], row[6], row[7], [g.idx[s] for s in row[10]], row[9]) != (r["id"], r["a"], r["b"], r["total10"], r["dist10"], r["st"], len(r["st"])): E("routes_minfare row differs", row[1])
    if (row[2], row[3]) != (g.names[row[4]], g.names[row[5]]): E("routes_minfare names", row[1])
    sk = tuple(r["jn"]); sk = min(sk, sk[::-1])
    fam_of.setdefault(row[8], set()).add(sk)
if any(len(v) != 1 for v in fam_of.values()): E("family with several skeletons")
if len({next(iter(v)) for v in fam_of.values()}) != len(fam_of): E("same skeleton in two families")
fams = mf["families"]
if sum(f["n_routes"] for f in fams) != len(routes) or len(fams) != len(fam_of): E("families count")
for f in fams:
    if tuple(f["junctions"]) != next(iter(fam_of[f["id"]])): E("family junctions", f["id"])
    if f["best10"] != max(e[2] for e in f["endpoints"]) or f["n_routes"] != len(f["endpoints"]): E("family stats", f["id"])
# first 60 route files == first 60 routes
for r in routes[:60]:
    j = json.load(open(os.path.join(OUT, "routes", r["id"] + ".json")))
    if [g.idx[s] for s in j["stations"]] != r["st"] or j["total10"] != r["total10"]: E("route file differs from results.json", r["id"])
# ladder in results.json
lj = R["ladder"]
if [(x["ticket"], x["ic"], x["best10"], x["best_exact10"], x["n_pairs"], x["frontier"]) for x in lj] != [(r[0], r[1], r[3], r[4], r[7], bool(r[6])) for r in lad_sql]:
    E("results.ladder differs from recomputed ladder")
n_lr = 0
for x in lj:
    if x["frontier"]:
        if not x.get("routes"): E("frontier level without routes", x["ticket"]); continue
        for r in x["routes"]:
            n_lr += 1
            check_robj(r["id"], r)
            if r["ticket"] > x["ticket"]: E(r["id"], "fare above level")
            j = json.load(open(os.path.join(OUT, "routes", r["id"] + ".json")))
            if [g.idx[s] for s in j["stations"]] != r["st"]: E("ladder route file differs", r["id"])
        if max(r["total10"] for r in x["routes"]) != x["best10"]: E("level best route != best10", x["ticket"])
    elif x.get("routes"): E("non-frontier level has routes", x["ticket"])
if n_lr != n_ld: E("ladder routes in results.json vs files", n_lr, n_ld)
rl = sql(f"select level_ticket,route_id,a_idx,b_idx,total10,dist10,pair_ticket,stations from '{PQ}/routes_ladder.parquet'")
if len(rl) != n_ld: E("routes_ladder rows")
for f, rid, a, b, t, d, ptk, st in rl:
    j = json.load(open(os.path.join(OUT, "routes", rid + ".json")))
    if j["stations"] != st or j["total10"] != t or pp[(a, b)][1] != d or pp[(a, b)][3] != ptk: E("routes_ladder row", rid)
print(f"results.json: {len(routes)} min-fare routes, {len(fams)} families, {n_lr} ladder routes checked")
print(f"errors: {len(errs)}")
print("CHECK4", "PASS" if not errs else "FAIL")
sys.exit(0 if not errs else 1)
