#!/usr/bin/env python3
"""Longest 大回り乗車 routes in JR East 東京近郊区間 -- full pipeline.

Usage:  .venv/bin/python src/pipeline.py all            (P1..P7 + summary)
        .venv/bin/python src/pipeline.py p1|p2|p3|p4|p5|p6|p7|summary
Options: --p2-sample N   run P2 only on a random sample of N pairs
         --solver PATH   solver binary (default build/solver)
         --threads N     (default 8)

Each step reads its inputs from data/ (parquet / txt) written by the previous steps,
so single steps can be re-run.  Timings are accumulated in data/parquet/timings.json.

Unsold pairs (data/unsold_pairs.json; added 2026-12-10 after a cross-validation): JR sells no ticket between the
stations of such a pair (旅客営業規則 第16条の5: 常磐線 北千住・綾瀬).  P4 keeps the pair's row in
pairs.parquet (dist10, longest10 are facts of the network) but writes fare_ic = fare_ticket = NULL and
sold = false (sold = true for every other pair).  Every fare-based step (P5 ladder, P6 minimum-fare
class / ladder winners / counts, P7 export, summary) selects `sold` pairs only, so an unsold pair is in
no fare class.  results.json carries the list under fare.unsold and the count in stats.n_unsold_pairs.
"""
import argparse
import heapq
import json
import math
import os
import random
import re
import subprocess
import sys
import time
from collections import defaultdict

import duckdb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
PQ = os.path.join(DATA, "parquet")
OUT = os.path.join(ROOT, "out")
WORK = os.path.join(DATA, "work")
SGRAPH = os.path.join(DATA, "sgraph.txt")
JGRAPH = os.path.join(DATA, "jgraph.txt")
JJSON = os.path.join(DATA, "junction_graph.json")
FARE_DB = os.path.join(DATA, "raw", "farert", "jrdbNewest.txt")
TIMINGS = os.path.join(PQ, "timings.json")
UNSOLD = os.path.join(DATA, "unsold_pairs.json")

ARGS = None


def pq(name):
    return os.path.join(PQ, name + ".parquet")


def log(*a):
    print(*a, flush=True)


def con():
    return duckdb.connect()


def save_timing(key, sec, extra=None):
    t = json.load(open(TIMINGS)) if os.path.exists(TIMINGS) else {}
    t[key] = round(sec, 2)
    if extra:
        t.update(extra)
    json.dump(t, open(TIMINGS, "w"), indent=1)


def insert_rows(c, table, rows):
    """Bulk insert a list of tuples into an existing table (via Arrow; much faster than executemany)."""
    import pyarrow as pa
    rows = list(rows)
    names = [r[0] for r in c.execute(f"describe {table}").fetchall()]
    cols = list(zip(*rows)) if rows else [[] for _ in names]
    tbl = pa.table({n: list(col) for n, col in zip(names, cols)})
    c.register("_ins_tmp", tbl)
    c.execute(f"insert into {table} select * from _ins_tmp")
    c.unregister("_ins_tmp")


def run_solver(mode, graph, queries, out, k=None):
    cmd = [ARGS.solver, mode, graph, queries, out]
    if k is not None:
        cmd.append(str(k))
    cmd.append(str(ARGS.threads))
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


def read_bulk(path, n):
    with open(path) as f:
        vals = [int(x) for x in f.read().split()]
    assert len(vals) == n, (len(vals), n)
    return vals


def read_kbest(path):
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


# ------------------------------------------------------------------ base data
def load_base():
    c = con()
    sids = [r[0] for r in c.execute(f"select sid from '{pq('tokyo_stations')}' order by sid").fetchall()]
    idx = {s: i for i, s in enumerate(sids)}
    segs = c.execute(f"select a,b,km,line,lines,chiho,fare_km from '{pq('tokyo_segments')}'").fetchall()
    return sids, idx, segs


def seg_key(i, j):
    return (i, j) if i < j else (j, i)


def load_unsold(idx):
    """{(i, j) with i < j: entry} for data/unsold_pairs.json; fails on an unknown station."""
    if not os.path.exists(UNSOLD):
        return {}
    out = {}
    for e in json.load(open(UNSOLD, encoding="utf-8"))["pairs"]:
        a, b = e["pair"]
        assert a in idx and b in idx and a != b, f"unsold pair {a}-{b}: unknown station"
        out[seg_key(idx[a], idx[b])] = e
    return out


# ------------------------------------------------------------------ P1
def p1():
    t0 = time.time()
    sids, idx, segs = load_base()
    with open(SGRAPH, "w") as f:
        f.write(f"{len(sids)} {len(segs)}\n")
        for a, b, km, *_ in segs:
            f.write(f"{idx[a]} {idx[b]} {round(km * 10)}\n")
    c = con()
    c.execute("create table si(idx int, sid varchar)")
    insert_rows(c, "si", list(enumerate(sids)))
    c.execute(f"copy si to '{pq('station_index')}' (format parquet)")
    # degree check
    deg = defaultdict(int)
    for a, b, *_ in segs:
        deg[a] += 1
        deg[b] += 1
    bad = c.execute(f"select sid,degree from '{pq('tokyo_stations')}'").fetchall()
    nbad = sum(1 for s, d in bad if deg[s] != d)
    log(f"P1: {len(sids)} stations, {len(segs)} segments -> {SGRAPH}; degree mismatches: {nbad}")
    assert nbad == 0
    save_timing("p1_export", time.time() - t0)


# ------------------------------------------------------------------ P2
def p2():
    t0 = time.time()
    sids, idx, segs = load_base()
    n = len(sids)
    pairs = [(i, j) for i in range(n) for j in range(i + 1, n)]
    sample = ARGS.p2_sample
    if sample:
        random.seed(20261208)
        pairs = sorted(random.sample(pairs, sample))
    os.makedirs(WORK, exist_ok=True)
    qf, of = os.path.join(WORK, "p2_q.txt"), os.path.join(WORK, "p2_out.txt")
    write_queries(qf, [(i, j, -1, -1) for i, j in pairs])
    log(f"P2: {len(pairs)} station-graph queries, {ARGS.threads} threads ...")
    dt = run_solver("bulk", SGRAPH, qf, of)
    vals = read_bulk(of, len(pairs))
    assert all(v > 0 for v in vals), "unreachable pair"
    c = con()
    c.execute("create table p(a_idx int, b_idx int, longest10 int)")
    insert_rows(c, "p", [(i, j, v) for (i, j), v in zip(pairs, vals)])
    c.execute(f"copy (select * from p order by a_idx,b_idx) to '{pq('pairs_p2')}' (format parquet)")
    log(f"P2: done in {dt:.1f} s (solver wall), max longest10={max(vals)}")
    save_timing("p2_solver", dt, {"p2_queries": len(pairs), "p2_sampled": bool(sample)})


# ------------------------------------------------------------------ P3
def load_jgraph():
    g = json.load(open(JJSON))
    nodes, chains = g["nodes"], g["chains"]
    with open(JGRAPH) as f:
        hdr = f.readline().split()
        assert int(hdr[0]) == len(nodes) and int(hdr[1]) == len(chains)
        for e, line in enumerate(f):
            u, v, w = map(int, line.split())
            ch = chains[e]
            assert ch["id"] == e and {u, v} == {ch["p"], ch["q"]} and w == ch["len"], (e, line)
            assert (u, v) == (ch["p"], ch["q"])
    return nodes, chains


def p3():
    t0 = time.time()
    sids, idx, segs = load_base()
    nodes, chains = load_jgraph()
    node_of = {s: k for k, s in enumerate(nodes)}
    # specs per station: (node, chain(-1), d, x(pos or -1))
    specs = {}
    for s in nodes:
        specs[idx[s]] = [(node_of[s], -1, 0, -1)]
    seg10 = {seg_key(idx[a], idx[b]): round(km * 10) for a, b, km, *_ in segs}
    for ch in chains:
        st = ch["stations"]
        assert st[0]["name"] == nodes[ch["p"]] and st[-1]["name"] == nodes[ch["q"]]
        assert st[0]["pos"] == 0 and st[-1]["pos"] == ch["len"]
        for k in range(len(st) - 1):  # positions consistent with rounded segment km
            assert st[k + 1]["pos"] - st[k]["pos"] == seg10[seg_key(idx[st[k]["name"]], idx[st[k + 1]["name"]])]
        for s in st[1:-1]:
            i = idx[s["name"]]
            assert i not in specs
            x = s["pos"]
            specs[i] = [(ch["p"], ch["id"], x, x), (ch["q"], ch["id"], ch["len"] - x, x)]
    assert len(specs) == len(sids)
    chain_p = {ch["id"]: ch["p"] for ch in chains}
    chain_q = {ch["id"]: ch["q"] for ch in chains}

    c = con()
    c.execute("create table spec(i int, node int, chain int, d int, x int, to_p bool)")
    rows = []
    for i, lst in specs.items():
        # to_p = "leaves towards the p end": the first spec of an interior station.  (Deciding this by
        # node == chain p would mark BOTH specs on a loop chain p == q and lose the way round the loop.)
        for k, (node, e, d, x) in enumerate(lst):
            assert e < 0 or node == (chain_p[e] if k == 0 else chain_q[e])
            rows.append((i, node, e, d, x, e >= 0 and k == 0))
    insert_rows(c, "spec", rows)
    n = len(sids)
    c.execute(f"create table pr as select a.range::int a_idx, b.range::int b_idx from range({n}) a, range({n}) b where a.range<b.range")
    # all valid spec combinations
    c.execute("""
      create table combo as
      select pr.a_idx, pr.b_idx, sa.d + sb.d as dsum,
             least(sa.node, sb.node) qu, greatest(sa.node, sb.node) qv,
             case when sa.chain<0 and sb.chain<0 then -1
                  when sa.chain<0 then sb.chain when sb.chain<0 then sa.chain
                  else least(sa.chain, sb.chain) end f1,
             case when sa.chain>=0 and sb.chain>=0 and sa.chain<>sb.chain then greatest(sa.chain, sb.chain)
                  else -1 end f2
      from pr join spec sa on sa.i=pr.a_idx join spec sb on sb.i=pr.b_idx
      where not (sa.chain>=0 and sa.chain=sb.chain and
                 not ((sa.to_p and not sb.to_p and sa.x < sb.x) or (not sa.to_p and sb.to_p and sa.x > sb.x)))
    """)
    qs = c.execute("select distinct qu,qv,f1,f2 from combo where qu<>qv order by all").fetchall()
    os.makedirs(WORK, exist_ok=True)
    qf, of = os.path.join(WORK, "p3_q.txt"), os.path.join(WORK, "p3_out.txt")
    write_queries(qf, qs)
    log(f"P3: {c.execute('select count(*) from combo').fetchone()[0]} spec combos, {len(qs)} unique junction-graph queries")
    dt = run_solver("bulk", JGRAPH, qf, of)
    vals = read_bulk(of, len(qs))
    c.execute("create table qr(qu int,qv int,f1 int,f2 int,L int)")
    insert_rows(c, "qr", [q + (v,) for q, v in zip(qs, vals)])
    # direct rides between two interior stations on the same chain
    c.execute("""
      create table direct as select sa.i a_idx, sb.i b_idx, abs(sa.x - sb.x) dlen
      from spec sa join spec sb on sa.chain=sb.chain and sa.chain>=0 and sa.i<sb.i and sa.to_p and sb.to_p
    """)
    c.execute("""
      create table cls as
      select a_idx, b_idx, max(v)::int longest10_cls from (
        select c.a_idx, c.b_idx, c.dsum + (case when c.qu=c.qv then 0 else q.L end) v
        from combo c left join qr q using (qu,qv,f1,f2)
        where c.qu=c.qv or q.L >= 0
        union all select a_idx, b_idx, dlen from direct) group by all
    """)
    ncls = c.execute("select count(*) from cls").fetchone()[0]
    assert ncls == n * (n - 1) // 2, ncls
    c.execute(f"copy (select * from cls order by all) to '{pq('pairs_p3')}' (format parquet)")
    # cross-check against P2
    mm = c.execute(f"""select count(*), count(*) filter (where p.longest10 <> c.longest10_cls)
                  from '{pq('pairs_p2')}' p join cls c using (a_idx,b_idx)""").fetchone()
    log(f"P3: solver {dt:.1f} s; cross-check vs P2: {mm[0]} pairs compared, {mm[1]} mismatches")
    if mm[1]:
        log(c.sql(f"""select * from '{pq('pairs_p2')}' p join cls c using (a_idx,b_idx)
                      where p.longest10<>c.longest10_cls limit 20"""))
    save_timing("p3_total", time.time() - t0,
                {"p3_queries": len(qs), "p3_solver": round(dt, 2), "p2_p3_compared": mm[0], "p2_p3_mismatches": mm[1]})
    assert mm[1] == 0, "P2/P3 mismatch"


# ------------------------------------------------------------------ fares
def _num(s):
    s = s.strip().replace(",", "")
    return int(s) if s and s.lstrip("-").isdigit() else 0


def load_fare_tables():
    sec = None
    kansen, chiho = [], []
    with open(FARE_DB, encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            if line.startswith("*"):
                sec = line.split("\t")[0]
                continue
            if line.startswith("#") or not line.strip():
                continue
            cols = line.split("\t")
            if sec == "*t_farebspekm":
                km, fare = _num(cols[0]), _num(cols[14]) if len(cols) > 14 else 0
                if km and fare:
                    kansen.append((km, fare))
            elif sec == "*t_farelspekm":
                km, fare = _num(cols[0]), _num(cols[6]) if len(cols) > 6 else 0
                if km and fare:
                    chiho.append((km, fare))
    kansen.sort()
    chiho.sort()
    return kansen, chiho


def lookup(table, km):
    lo, hi, best = 0, len(table) - 1, None
    while lo <= hi:
        m = (lo + hi) // 2
        if table[m][0] <= km:
            best = table[m][1]
            lo = m + 1
        else:
            hi = m - 1
    assert best is not None
    return best


def ticket(ic):
    return (ic + 9) // 10 * 10


def fare_of(ek10, fk10, chiho10, kansen, chiho):
    EK = max(1, -(-ek10 // 10))
    FK = max(1, -(-fk10 // 10))
    if chiho10 == 0:
        ic = lookup(kansen, EK)
    elif chiho10 == ek10:
        ic = lookup(chiho, EK)
    elif EK <= 10:
        ic = lookup(chiho, EK)
    else:
        ic = lookup(kansen, FK)
    return ic, ticket(ic)


# ------------------------------------------------------------------ P4
def p4():
    t0 = time.time()
    sids, idx, segs = load_base()
    n = len(sids)
    kansen, chiho = load_fare_tables()
    exp = {1: (155, 160), 3: (155, 160), 4: (199, 200), 6: (199, 200), 7: (209, 210), 10: (209, 210), 11: (253, 260), 15: (253, 260)}
    for km, (ic, tk) in exp.items():
        assert lookup(kansen, km) == ic and ticket(lookup(kansen, km)) == tk, (km, lookup(kansen, km))
    adj = [[] for _ in range(n)]
    for a, b, km, line, lines, ch, fkm in segs:
        i, j = idx[a], idx[b]
        ek, fk, cc = round(km * 10), round(fkm * 10), round(km * 10) if ch else 0
        adj[i].append((j, ek, fk, cc))
        adj[j].append((i, ek, fk, cc))

    def dijkstra(src, mode, only=None):
        # mode 'f': minimise (fk, ek); mode 'e': minimise (ek, fk).  returns per node (ek, fk, chiho_ek) or None
        # only: None = all segments, False = 幹線 segments only, True = 地方交通線 segments only
        best = [None] * n
        h = [((0, 0), 0, 0, 0, src)]
        while h:
            key, ek, fk, cc, x = heapq.heappop(h)
            if best[x] is not None:
                continue
            best[x] = (ek, fk, cc)
            for y, e, f, c in adj[x]:
                if only is not None and (c > 0) != only:
                    continue
                if best[y] is None:
                    ne, nf, nc = ek + e, fk + f, cc + c
                    heapq.heappush(h, (((nf, ne) if mode == "f" else (ne, nf)), ne, nf, nc, y))
        return best

    # Cheapest route = minimum over four candidate routes.  The first two (shortest 運賃計算キロ, shortest 営業キロ)
    # are not sufficient in general: a mixed route of 7-10 km is charged by the 地方交通線 table (220 yen) while a
    # slightly longer 幹線-only route would cost 210, and a 地方交通線-only route is charged by its own table.
    # tests/verify/v3_fares.py re-derives every fare with an exact Pareto search and must agree.
    unsold = load_unsold(idx)
    rows = []
    for a in range(n):
        bf, be = dijkstra(a, "f"), dijkstra(a, "e")
        bk, bc = dijkstra(a, "e", False), dijkstra(a, "e", True)
        for b in range(a + 1, n):
            cands = []
            for lab in (bf[b], be[b], bk[b], bc[b]):
                if lab is None:
                    continue
                ek, fk, cc = lab
                ic, tk = fare_of(ek, fk, cc, kansen, chiho)
                cands.append((ic, tk, fk))
            ic, tk, fk = min(cands)
            if (a, b) in unsold:     # no ticket is sold: the pair has no fare (fk10 kept as a distance)
                ic, tk = None, None
            rows.append((a, b, be[b][0], fk, ic, tk, (a, b) not in unsold))
    for (a, b), e in sorted(unsold.items()):
        log(f"P4: unsold pair {sids[a]} - {sids[b]} ({e['article']}): fare set to NULL, sold = false")
    c = con()
    c.execute("create table f(a_idx int,b_idx int,dist10 int,fk10 int,fare_ic int,fare_ticket int,sold bool)")
    insert_rows(c, "f", rows)
    c.execute("create table si(idx int, sid varchar)")
    insert_rows(c, "si", list(enumerate(sids)))
    p2src = pq("pairs_p2")
    n_p2 = c.execute(f"select count(*) from '{p2src}'").fetchone()[0]
    primary = p2src if n_p2 == n * (n - 1) // 2 else pq("pairs_p3")
    col = "longest10" if primary == p2src else "longest10_cls"
    c.execute(f"""copy (select f.a_idx, f.b_idx, sa.sid a, sb.sid b, l.{col}::int longest10, f.dist10, f.fk10,
                     f.fare_ic, f.fare_ticket, f.sold
              from f join '{primary}' l using (a_idx,b_idx) join si sa on sa.idx=f.a_idx join si sb on sb.idx=f.b_idx
              order by f.a_idx, f.b_idx) to '{pq('pairs')}' (format parquet)""")
    log(f"P4: pairs.parquet written ({len(rows)} rows) using longest from {os.path.basename(primary)}")
    n_unsold, n_bad = c.execute(f"""select count(*) filter (where not sold),
              count(*) filter (where (fare_ticket is null) <> (not sold) or (fare_ic is null) <> (not sold))
              from '{pq('pairs')}'""").fetchall()[0]
    assert n_unsold == len(unsold) and n_bad == 0, (n_unsold, n_bad)
    log(c.sql(f"select fare_ticket, count(*) n, max(longest10) from '{pq('pairs')}' where sold group by 1 order by 1 limit 8"))
    save_timing("p4_fares", time.time() - t0, {"primary_longest_source": os.path.basename(primary)})


# ------------------------------------------------------------------ P5
def p5():
    t0 = time.time()
    c = con()
    c.execute(f"create view P as select * from '{pq('pairs')}'")
    c.execute("""
      create table lad as
      with lv as (select fare_ticket f, min(fare_ic) ic, max(longest10) best_exact10, count(*) n_at from P where sold group by 1),
      cum as (select f, ic, best_exact10, n_at, max(best_exact10) over (order by f) best10 from lv)
      select f fare_ticket, ic fare_ic, best10, best_exact10, n_at n_pairs_at_fare,
        (select count(*) from P where P.sold and P.fare_ticket<=cum.f and P.longest10=cum.best10) n_pairs,
        best10 > coalesce(lag(best10) over (order by f), -1) frontier
      from cum order by f
    """)
    c.execute(f"copy lad to '{pq('ladder')}' (format parquet)")
    log("P5 frontier:")
    log(c.execute("""
      select l.fare_ticket, l.fare_ic, l.best10/10.0 km, l.n_pairs,
             (select a||' - '||b||' (dist '||(dist10/10.0)||' km, fare '||fare_ticket||')' from P
              where P.sold and P.fare_ticket<=l.fare_ticket and P.longest10=l.best10 order by dist10, a, b limit 1) example
      from lad l where frontier order by 1""").fetchall().__str__().replace("), (", "),\n ("))
    save_timing("p5_ladder", time.time() - t0)


# ------------------------------------------------------------------ P6
def route_tools():
    sids, idx, segs = load_base()
    seg = {}
    for a, b, km, line, lines, ch, fkm in segs:
        seg[seg_key(idx[a], idx[b])] = (round(km * 10), line)
    deg = defaultdict(int)
    for a, b, *_ in segs:
        deg[idx[a]] += 1
        deg[idx[b]] += 1
    return sids, idx, seg, deg


def verify_route(st, seg):
    assert len(set(st)) == len(st), "not simple"
    return sum(seg[seg_key(st[k], st[k + 1])][0] for k in range(len(st) - 1))


def junctions_of(st, deg):
    return [x for x in st if deg[x] >= 3]


def canon_skel(j):
    t = tuple(j)
    return min(t, t[::-1])


def junction_legs(st, seg, deg, sids):
    legs, start, km, lines = [], 0, 0, []
    for k in range(1, len(st)):
        d, line = seg[seg_key(st[k - 1], st[k])]
        km += d
        if not lines or lines[-1] != line:
            lines.append(line)
        if deg[st[k]] != 2 or k == len(st) - 1:
            legs.append({"frm": sids[st[start]], "to": sids[st[k]], "km10": km, "lines": lines})
            start, km, lines = k, 0, []
    return legs


WRITTEN_ROUTES = set()


def remove_stale_route_files():
    """Route files of an earlier run must not survive: a level / rank that no longer exists would look valid.
    (Done after writing, so that readers never see the directory half empty.)"""
    rdir = os.path.join(OUT, "routes")
    stale = [fn for fn in os.listdir(rdir) if re.fullmatch(r"(mf\d{3}|ld\d+_\d+)\.json", fn) and fn not in WRITTEN_ROUTES]
    for fn in stale:
        os.remove(os.path.join(rdir, fn))
    return len(stale)


def write_route_json(rid, a, b, total10, direct10, st, seg, deg, sids):
    os.makedirs(os.path.join(OUT, "routes"), exist_ok=True)
    obj = {"id": rid, "a": sids[a], "b": sids[b], "total10": total10, "direct10": direct10,
           "stations": [sids[x] for x in st], "junction_legs": junction_legs(st, seg, deg, sids),
           "n_stations": len(st)}
    with open(os.path.join(OUT, "routes", rid + ".json"), "w") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    WRITTEN_ROUTES.add(rid + ".json")


def p6():
    t0 = time.time()
    sids, idx, seg, deg = route_tools()
    c = con()
    P = pq("pairs")
    minfare = c.execute(f"select min(fare_ticket) from '{P}' where sold").fetchone()[0]
    mpairs = c.execute(f"""select a_idx,b_idx,longest10,dist10 from '{P}' where sold and fare_ticket={minfare}
                           order by longest10 desc, a_idx, b_idx""").fetchall()
    pinfo = {(a, b): (L, d) for a, b, L, d in mpairs}
    os.makedirs(WORK, exist_ok=True)
    WRITTEN_ROUTES.clear()
    TOPN, WINDOWS, K0 = 400, (10, 50, 200), 100
    qf, of = os.path.join(WORK, "p6a_q.txt"), os.path.join(WORK, "p6a_out.jsonl")
    write_queries(qf, [(a, b, -1, -1) for a, b, *_ in mpairs])
    log(f"P6a: min ticket {minfare}: {len(mpairs)} pairs, kbest K={K0} ...")
    dt_a = run_solver("kbest", SGRAPH, qf, of, K0)
    res = {(r["u"], r["v"]): r for r in read_kbest(of)}
    assert set(res) == set(pinfo)
    # A fixed K per pair is NOT enough for a global top-N list: one pair can own more than K of the N
    # longest routes (the champion pair owns far more than 100 of the top 400).  So K is raised for
    # every pair whose list is cut off (count > paths returned) while its last path is still at or above
    # the global cut-off length = min(length of the N-th longest candidate, champion - widest window).
    # The N-th candidate length can only grow when candidates are added, so the loop converges, and
    # afterwards both the top-N list and the "within x km of the champion" counts are exact.
    k_cur, rounds = K0, 0
    while True:
        lens = sorted((p["len"] for r in res.values() for p in r["paths"]), reverse=True)
        cut = min(lens[TOPN - 1] if len(lens) >= TOPN else -1, lens[0] - max(WINDOWS))
        need = sorted(k for k, r in res.items() if int(r["count"]) > len(r["paths"]) and r["paths"][-1]["len"] >= cut)
        if not need:
            break
        rounds += 1
        k_cur *= 4
        qf2, of2 = os.path.join(WORK, f"p6a_ext{rounds}_q.txt"), os.path.join(WORK, f"p6a_ext{rounds}_out.jsonl")
        write_queries(qf2, [(a, b, -1, -1) for a, b in need])
        log(f"P6a: round {rounds}: {len(need)} pair(s) cut off above {cut / 10:.1f} km, kbest K={k_cur} ...")
        dt_a += run_solver("kbest", SGRAPH, qf2, of2, k_cur)
        for r in read_kbest(of2):
            k = (r["u"], r["v"])
            assert k in res and r["count"] == res[k]["count"] and len(r["paths"]) >= len(res[k]["paths"])
            assert [p["len"] for p in r["paths"][:len(res[k]["paths"])]] == [p["len"] for p in res[k]["paths"]]
            res[k] = r
    cands, total_count, counts = [], 0, {}
    truncated_pairs = []  # pairs with more routes than were extracted (all of those are below the cut-off)
    for (a, b), r in res.items():
        L, d = pinfo[(a, b)]
        counts[(a, b)] = int(r["count"])
        total_count += int(r["count"])
        assert r["paths"][0]["len"] == L, (a, b, r["paths"][0]["len"], L)
        for p in r["paths"]:
            st = p["nodes"]
            assert st[0] == a and st[-1] == b
            assert verify_route(st, seg) == p["len"]
            cands.append((p["len"], a, b, tuple(st)))
        if int(r["count"]) > len(r["paths"]):
            truncated_pairs.append((a, b, r["paths"][-1]["len"]))
    cands.sort(key=lambda t: (-t[0], t[1], t[2], t[3]))
    seen, top = set(), []
    for L, a, b, st in cands:
        key = min(st, st[::-1])
        if key in seen:
            continue
        seen.add(key)
        top.append((L, a, b, list(st)))
        if len(top) == TOPN:
            break
    champ = top[0]
    champ_L = champ[0]
    # a cut-off pair can only hide routes strictly shorter than its last extracted route
    assert all(lastL < top[-1][0] for a, b, lastL in truncated_pairs) or len(top) < TOPN, "top-N list incomplete"
    # counts within 1/5/20 km of the champion (distinct routes)
    within = {}
    for w in WINDOWS:
        s = set()
        for L, a, b, st in cands:
            if L >= champ_L - w:
                s.add(min(st, st[::-1]))
        exact = all(lastL < champ_L - w for a, b, lastL in truncated_pairs)
        assert exact
        within[w] = (len(s), exact)
    # families
    fam = {}
    rows = []
    for rank, (L, a, b, st) in enumerate(top, 1):
        sk = canon_skel(junctions_of(st, deg))
        if sk not in fam:
            fam[sk] = len(fam) + 1
        rows.append((rank, f"mf{rank:03d}", sids[a], sids[b], a, b, L, pinfo[(a, b)][1], fam[sk], len(st), [sids[x] for x in st]))
    c.execute("""create table rm(rank int, route_id varchar, a varchar, b varchar, a_idx int, b_idx int, total10 int,
                 dist10 int, skeleton_id int, n_stations int, stations varchar[])""")
    insert_rows(c, "rm", rows)
    c.execute(f"copy rm to '{pq('routes_minfare')}' (format parquet)")
    for rank, rid, _, _, a, b, L, d, _, _, _ in rows[:60]:
        write_route_json(rid, a, b, L, d, top[rank - 1][3], seg, deg, sids)

    # c. ladder winners
    frontier = c.execute(f"select fare_ticket, best10 from '{pq('ladder')}' where frontier order by 1").fetchall()
    lq, lmeta = [], []
    for f, best in frontier:
        prs = c.execute(f"""select a_idx,b_idx,dist10,fare_ticket from '{P}' where sold and fare_ticket<={f} and longest10={best}
                        order by dist10, a_idx, b_idx limit 3""").fetchall()
        for a, b, d, ft in prs:
            lq.append((a, b, -1, -1))
            lmeta.append((f, a, b, d, ft, best))
    qf, of = os.path.join(WORK, "p6c_q.txt"), os.path.join(WORK, "p6c_out.jsonl")
    write_queries(qf, lq)
    dt_c = run_solver("kbest", SGRAPH, qf, of, 3)
    resc = read_kbest(of)
    assert len(resc) == len(lmeta)
    lrows, nper = [], defaultdict(int)
    for (f, a, b, d, ft, best), r in zip(lmeta, resc):
        assert (r["u"], r["v"]) == (a, b)
        assert r["paths"][0]["len"] == best
        for p in r["paths"]:
            st = p["nodes"]
            assert verify_route(st, seg) == p["len"]
            nper[f] += 1
            rid = f"ld{f}_{nper[f]}"
            lrows.append((f, rid, sids[a], sids[b], a, b, p["len"], d, ft, len(st), [sids[x] for x in st], r["count"]))
            write_route_json(rid, a, b, p["len"], d, st, seg, deg, sids)
    c.execute("""create table rl(level_ticket int, route_id varchar, a varchar, b varchar, a_idx int, b_idx int, total10 int,
                 dist10 int, pair_ticket int, n_stations int, stations varchar[], pair_count varchar)""")
    insert_rows(c, "rl", lrows)
    c.execute(f"copy rl to '{pq('routes_ladder')}' (format parquet)")

    # d. pairs table consistency for every exported route's pair (longest = top path)
    chk = c.execute(f"""select count(*) from (select a_idx,b_idx,max(total10) m from rm group by all) r
                   join '{P}' p using (a_idx,b_idx) where r.m > p.longest10""").fetchone()[0]
    assert chk == 0
    champ_pair = (champ[1], champ[2])
    meta = {"min_ticket": minfare, "n_minfare_pairs": len(mpairs), "all_pairs_count": str(total_count),
            "champion_pair_count": str(counts[champ_pair]),
            "within": {str(w): {"n_routes": v[0], "exact": v[1]} for w, v in within.items()},
            "n_families_top400": len(fam), "truncated_pairs": len(truncated_pairs),
            "top_n": len(top), "top_n_exact": True, "kbest_rounds": rounds, "kbest_max_k": k_cur,
            "n_candidate_routes": len(cands), "top_n_last10": top[-1][0],
            "champion_pair_routes_in_top_n": sum(1 for t in top if (t[1], t[2]) == (champ[1], champ[2]))}
    json.dump(meta, open(os.path.join(PQ, "p6_meta.json"), "w"), indent=1)
    n_stale = remove_stale_route_files()
    if n_stale:
        log(f"P6: removed {n_stale} stale route file(s) of an earlier run")
    log(f"P6: {len(top)} min-fare routes, {len(fam)} families, {len(lrows)} ladder routes; "
        f"total min-fare route count {total_count}, champion pair count {counts[champ_pair]}")
    save_timing("p6_routes", time.time() - t0, {"p6a_solver": round(dt_a, 2), "p6c_solver": round(dt_c, 2)})


# ------------------------------------------------------------------ P7
def p7():
    t0 = time.time()
    sids, idx, seg, deg = route_tools()
    _, _, segs = load_base()
    c = con()
    coords = {r[0]: r[1:] for r in c.execute(f"select sid,lat,lng from '{pq('station_coords')}'").fetchall()}
    yomi = {r[0]: r[1] for r in c.execute(f"select sid,yomi from '{pq('tokyo_stations')}'").fetchall()}
    lines = sorted({s[3] for s in segs})
    li = {l: k for k, l in enumerate(lines)}
    stations = [{"i": i, "sid": s, "yomi": yomi.get(s), "lat": coords.get(s, (None, None))[0],
                 "lng": coords.get(s, (None, None))[1], "deg": deg[i]} for i, s in enumerate(sids)]
    segments = [[idx[a], idx[b], round(km * 10), li[line], int(bool(ch))] for a, b, km, line, lines_, ch, fkm in segs]
    kansen, chiho = load_fare_tables()
    P = pq("pairs")
    fare_of_pair = {(a, b): (ic, tk, d) for a, b, ic, tk, d in
                    c.execute(f"select a_idx,b_idx,fare_ic,fare_ticket,dist10 from '{P}' where sold").fetchall()}
    unsold = [{"a": a, "b": b, "dist10": d, "longest10": L, "article": load_unsold(idx)[seg_key(ai, bi)]["article"]}
              for ai, bi, a, b, d, L in c.execute(
                  f"select a_idx,b_idx,a,b,dist10,longest10 from '{P}' where not sold order by 1,2").fetchall()]
    assert len(unsold) == len(load_unsold(idx))

    def route_obj(rid, a, b, total10, stations_sid):
        st = [idx[s] for s in stations_sid]
        ic, tk, d = fare_of_pair[(min(a, b), max(a, b))]
        return {"id": rid, "a": a, "b": b, "total10": total10, "dist10": d, "ticket": tk, "ic": ic,
                "st": st, "jn": junctions_of(st, deg)}

    meta6 = json.load(open(os.path.join(PQ, "p6_meta.json")))
    minf = meta6["min_ticket"]
    rm = c.execute(f"select route_id,a_idx,b_idx,total10,skeleton_id,stations from '{pq('routes_minfare')}' order by rank").fetchall()
    routes = [route_obj(r[0], r[1], r[2], r[3], r[5]) for r in rm]
    fams = defaultdict(lambda: {"junctions": None, "best10": 0, "n_routes": 0, "endpoints": []})
    for r, ro in zip(rm, routes):
        f = fams[r[4]]
        if f["junctions"] is None:
            f["junctions"] = list(canon_skel(ro["jn"]))
        f["best10"] = max(f["best10"], r[3])
        f["n_routes"] += 1
        f["endpoints"].append([r[1], r[2], r[3]])
    families = [{"id": k, **v} for k, v in sorted(fams.items(), key=lambda kv: (-kv[1]["best10"], kv[0]))]
    pair_best = [{"a": a, "b": b, "dist10": d, "longest10": L} for a, b, d, L in c.execute(
        f"select a_idx,b_idx,dist10,longest10 from '{P}' where sold and fare_ticket={minf} order by longest10 desc, dist10, a_idx, b_idx").fetchall()]
    min_ic = c.execute(f"select min(fare_ic) from '{P}' where sold").fetchone()[0]
    rl = c.execute(f"select level_ticket,route_id,a_idx,b_idx,total10,stations from '{pq('routes_ladder')}' order by level_ticket, route_id").fetchall()
    rl_by = defaultdict(list)
    for f, rid, a, b, t, st in rl:
        rl_by[f].append(route_obj(rid, a, b, t, st))
    ladder = []
    for f, ic, best, bex, npairs, fr in c.execute(
            f"select fare_ticket,fare_ic,best10,best_exact10,n_pairs,frontier from '{pq('ladder')}' order by 1").fetchall():
        row = {"ticket": f, "ic": ic, "best10": best, "best_exact10": bex, "n_pairs": npairs, "frontier": bool(fr)}
        if fr:
            row["routes"] = sorted(rl_by[f], key=lambda r: int(r["id"].split("_")[1]))
        ladder.append(row)
    timings = json.load(open(TIMINGS)) if os.path.exists(TIMINGS) else {}
    n = len(sids)
    res = {
        "meta": {"generated_by": "src/pipeline.py", "units": "km10 = 0.1 km",
                 "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                 "notes": ["Area: JR East 東京近郊区間 (graph of tokyo_segments.parquet).",
                           "Route = simple path (no station twice) between two different stations; fare = cheapest A-B route.",
                           "Fares: JR East tables in force since 2026-03-14 (幹線/地方交通線, IC & ticket). 特定区間 special fares are ignored.",
                           "Fare = cheapest of: min-運賃計算キロ route, min-営業キロ route, shortest 幹線-only route, shortest 地方交通線-only route.",
                           "Pairs between which no ticket is sold (fare.unsold, data/unsold_pairs.json: 北千住–綾瀬, 第16条の5) have no fare and are in no fare class.",
                           "Longest route per pair computed on the station graph (P2) and cross-checked by class decomposition on the junction graph (P3)."],
                 "p2_p3_mismatches": timings.get("p2_p3_mismatches")},
        "network": {"stations": stations, "segments": segments, "lines": lines,
                    "junctions": [i for i in range(n) if deg[i] >= 3]},
        "fare": {"kansen": [[k, ic, ticket(ic)] for k, ic in kansen if k <= 700],
                 "chiho": [[k, ic, ticket(ic)] for k, ic in chiho],
                 "min_ticket": minf, "min_ic": min_ic, "unsold": unsold},
        "minfare": {"ticket": minf, "ic": min_ic, "n_pairs": len(pair_best), "pair_best": pair_best,
                    "routes": routes, "families": families,
                    "champion_pair_count": meta6["champion_pair_count"], "all_pairs_count": meta6["all_pairs_count"],
                    "within": meta6["within"],
                    "top_n_exact": meta6.get("top_n_exact"), "top_n_last10": meta6.get("top_n_last10"),
                    "champion_pair_routes_in_top_n": meta6.get("champion_pair_routes_in_top_n")},
        "ladder": ladder,
        "stats": {"n_stations": n, "n_segments": len(segs), "total_km10": sum(s[2] for s in segments),
                  "n_pairs": n * (n - 1) // 2, "n_unsold_pairs": len(unsold), "n_queries": {"p2": timings.get("p2_queries"), "p3": timings.get("p3_queries")},
                  "timings": timings},
    }
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "results.json"), "w") as f:
        json.dump(res, f, ensure_ascii=False, separators=(",", ":"))
    log(f"P7: out/results.json written ({os.path.getsize(os.path.join(OUT, 'results.json')) // 1024} KiB)")
    save_timing("p7_export", time.time() - t0)


# ------------------------------------------------------------------ summary
def summary():
    sids, idx, seg, deg = route_tools()
    c = con()
    P = pq("pairs")
    m6 = json.load(open(os.path.join(PQ, "p6_meta.json")))
    tm = json.load(open(TIMINGS))
    L = []
    top = c.execute(f"select route_id,a,b,total10,dist10,stations from '{pq('routes_minfare')}' order by rank limit 1").fetchone()
    jn = [sids[x] for x in junctions_of([idx[s] for s in top[5]], deg)]
    L.append(f"Minimum fare: ticket {m6['min_ticket']} yen ({m6['n_minfare_pairs']} station pairs)")
    L.append(f"CHAMPION: {top[1]} - {top[2]}: {top[3] / 10:.1f} km (direct {top[4] / 10:.1f} km), {len(top[5])} stations")
    L.append("  junctions: " + " > ".join(jn))
    L.append(f"  simple routes for champion pair: {m6['champion_pair_count']}; all min-fare pairs: {m6['all_pairs_count']}")
    L.append("Top-15 minimum-fare pairs (longest, direct):")
    for a, b, l, d in c.execute(f"select a,b,longest10,dist10 from '{P}' where sold and fare_ticket={m6['min_ticket']} order by longest10 desc, dist10, a, b limit 15").fetchall():
        L.append(f"  {a} - {b}: {l / 10:.1f} km (direct {d / 10:.1f})")
    for w, v in m6["within"].items():
        L.append(f"Min-fare routes within {int(w) / 10:g} km of champion: {v['n_routes']}" + ("" if v["exact"] else " (lower bound, K=100 truncation)"))
    if "top_n" in m6:
        L.append(f"Top-{m6['top_n']} min-fare route list: exact (kbest K raised to {m6['kbest_max_k']} in {m6['kbest_rounds']} extra round(s)); "
                 f"rank {m6['top_n']} = {m6['top_n_last10'] / 10:.1f} km; {m6['champion_pair_routes_in_top_n']} of them belong to the champion pair")
    L.append("Top-10 families (top-400 routes):")
    for sk, best, n, eps in c.execute(f"""select skeleton_id, max(total10), count(*), string_agg(distinct a||'-'||b, ', ')
                                     from '{pq('routes_minfare')}' group by 1 order by 2 desc, 1 limit 10""").fetchall():
        L.append(f"  fam {sk}: best {best / 10:.1f} km, {n} routes, endpoints {eps[:120]}")
    L.append("Fare ladder frontier (ticket / IC: longest km, pairs, example):")
    for f, ic, b, n, ex in c.execute(f"""select l.fare_ticket, l.fare_ic, l.best10, l.n_pairs,
            (select a||' - '||b||' (direct '||(dist10/10.0)||' km)' from '{P}' p where p.sold and p.fare_ticket<=l.fare_ticket and p.longest10=l.best10
             order by dist10,a,b limit 1) from '{pq('ladder')}' l where frontier order by 1""").fetchall():
        L.append(f"  {f:>5} / {ic:>5}: {b / 10:7.1f} km  [{n}]  {ex}")
    for a, b, e in c.execute(f"select a, b, dist10 from '{P}' where not sold order by a_idx, b_idx").fetchall():
        L.append(f"Unsold pair (no ticket, no fare class): {a} - {b} (direct {e / 10:.1f} km)")
    L.append(f"P2/P3 cross-check: {tm.get('p2_p3_compared')} pairs compared, {tm.get('p2_p3_mismatches')} mismatches")
    L.append("Timings (s): " + ", ".join(f"{k}={v}" for k, v in tm.items() if isinstance(v, (int, float)) and not isinstance(v, bool)))
    s = "\n".join(L)
    print(s)
    open(os.path.join(OUT, "summary.txt"), "w").write(s + "\n")
    return s


STEPS = {"p1": p1, "p2": p2, "p3": p3, "p4": p4, "p5": p5, "p6": p6, "p7": p7, "summary": summary}


def main():
    global ARGS
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=list(STEPS) + ["all"])
    ap.add_argument("--p2-sample", type=int, default=0)
    ap.add_argument("--solver", default=os.path.join(ROOT, "build", "solver"))
    ap.add_argument("--threads", type=int, default=8)
    ARGS = ap.parse_args()
    os.makedirs(PQ, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    steps = list(STEPS) if ARGS.step == "all" else [ARGS.step]
    t0 = time.time()
    for s in steps:
        ts = time.time()
        if ARGS.step == "all" and s == "summary":
            save_timing("all_total", time.time() - t0)   # before the summary, which prints the timings
        STEPS[s]()
        log(f"[{s}] {time.time() - ts:.1f} s")


if __name__ == "__main__":
    main()
