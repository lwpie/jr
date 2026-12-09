#!/usr/bin/env python3
"""Check 3 (and the fare half of check 2): own fare tables + own exact minimum-fare computation for ALL pairs,
compared with pairs.parquet; plus a table of well-known pairs.
Exact minimum fare over all simple routes:
  F1 = kansen(ceil(min 営業キロ over 幹線-only routes))
  F2 = chiho (ceil(min 営業キロ over 地方交通線-only routes))
  F3 = min over Pareto-optimal (営業キロ, 運賃計算キロ) routes of the fare of that route
  (see the long comment in the code for why min(F1,F2,F3) is exact unless an 'ambiguous' case is flagged)."""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # needed with python -I
from common import *

g = Graph()
K, C = fare_tables()
print("kansen bands (first km -> IC/ticket):", [(k, v, ticket(v)) for k, v in K[:20]])
print("chiho  bands (first km -> IC/ticket):", [(k, v, ticket(v)) for k, v in C[:20]])
exp = {1: (155, 160), 3: (155, 160), 4: (199, 200), 6: (199, 200), 7: (209, 210), 10: (209, 210), 11: (253, 260), 15: (253, 260)}
for km, (ic, tk) in exp.items():
    assert band(K, km) == ic and ticket(band(K, km)) == tk, km
assert all(band(K, km) == ticket(band(K, km)) for km in range(101, 700)), ">=101 km IC must equal ticket"
# pipeline index == my index (sorted sid)
si = sql(f"select idx, sid from '{PQ}/station_index.parquet' order by idx")
assert [s for _, s in si] == g.names and [i for i, _ in si] == list(range(g.n)), "station_index differs from sorted sid order"

t0 = time.time()
INF = float("inf")
mine = {}
ambiguous, f3_only = [], 0
for s in range(g.n):
    dk = g.dijkstra(s, "e", allow=False)
    dc = g.dijkstra(s, "e", allow=True)
    de = g.dijkstra(s, "e")
    lab = g.pareto(s)
    for t in range(s + 1, g.n):
        f1 = band(K, ceil10(dk[t])) if dk[t] < INF else INF
        f2 = band(C, ceil10(dc[t])) if dc[t] < INF else INF
        f3, lb = INF, INF
        assert lab[t] and min(l[0] for l in lab[t]) == de[t]
        for ek, fk, hk, hc in lab[t]:
            f3 = min(f3, route_fare(ek, fk, hk, hc, K, C))
            # lower bound for any route dominated by this label if that route were mixed
            lb = min(lb, band(C, ceil10(ek)) if ceil10(ek) <= 10 else band(K, ceil10(fk)))
        best = min(f1, f2, f3)
        if lb < best:
            ambiguous.append((g.names[s], g.names[t], lb, best))
        if f3 < min(f1, f2):
            f3_only += 1
        mine[(s, t)] = (de[t], best)
print(f"own exact fares for {len(mine)} pairs in {time.time()-t0:.1f}s; ambiguous (lower bound < value): {len(ambiguous)}; pairs where only a mixed route gives the minimum: {f3_only}")
for a in ambiguous[:10]: print("  AMBIGUOUS", a)

rows = sql(f"select a_idx,b_idx,dist10,fare_ic,fare_ticket,fk10 from '{PQ}/pairs.parquet'")
assert len(rows) == len(mine) == g.n * (g.n - 1) // 2
bad_d = bad_f = bad_t = 0
ex = []
for a, b, d, ic, tk, fk in rows:
    md, mf = mine[(a, b)]
    if md != d: bad_d += 1
    if mf != ic:
        bad_f += 1
        if len(ex) < 15: ex.append((g.names[a], g.names[b], "pipeline", ic, "mine", mf, "dist10", d))
    if ticket(ic) != tk: bad_t += 1
print(f"ALL PAIRS: dist10 mismatches {bad_d}, fare_ic mismatches {bad_f}, ticket!=roundup(ic) {bad_t}")
for e in ex: print("  FARE MISMATCH", e)

def show(a, b, note=""):
    i, j = sorted((g.idx[a], g.idx[b]))
    r = sql(f"select dist10, fk10, fare_ic, fare_ticket, longest10 from '{PQ}/pairs.parquet' where a_idx={i} and b_idx={j}")[0]
    print(f"  {a}-{b}: dist {r[0]/10:.1f} km, fare-km {r[1]/10:.1f}, IC {r[2]} / ticket {r[3]} (own: IC {mine[(i,j)][1]}), longest {r[4]/10:.1f} km {note}")
    return r
print("Well-known pairs:")
known = [("東京", "新宿", 103, 253, 260, ""), ("東京", "横浜", 288, 528, 530, ""), ("東京", "大宮", 303, 616, 620, ""),
         ("東京", "千葉", 392, 715, 720, ""), ("東京", "高尾", 531, 1034, 1040, ""), ("上野", "水戸", 1175, 2090, 2090, ""),
         ("東京", "熱海", 1046, 2090, 2090, ""), ("上総亀山", "木更津", 322, 715, 720, "(地方交通線 only, 32.2 -> 33 km band)"),
         ("八王子", "高麗川", 311, 616, 620, "(地方交通線 only)"), ("東京", "烏山", 1416, 2750, 2750, "(mixed: 121.2 幹線 + 20.4 地方 = 143.6 運賃計算キロ)"),
         ("北小金", "馬橋", 29, 155, 160, ""), ("品川", "横浜", 220, 440, 440, "(特定区間 candidate)"),
         ("新宿", "八王子", 371, 715, 720, "(特定区間 candidate)"), ("上野", "成田", 664, 1221, 1230, "(特定区間 candidate)"),
         ("新宿", "高尾", None, None, None, "(特定区間 candidate)"), ("渋谷", "横浜", None, None, None, "(特定区間 candidate)")]
okk = True
for a, b, d, ic, tk, note in known:
    r = show(a, b, note)
    if d is not None and (r[0], r[2], r[3]) != (d, ic, tk):
        okk = False
        print(f"     !! expected dist10 {d}, IC {ic}, ticket {tk}")
ok = bad_d == 0 and bad_f == 0 and bad_t == 0 and not ambiguous and okk
print("CHECK3", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
