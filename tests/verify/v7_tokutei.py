#!/usr/bin/env python3
"""Information only (not a pass/fail check): 特定区間 fares are deliberately ignored by the pipeline.
List the 特定区間 station pairs that are still active in the fare DB (section *t_farespp, 2026-03 column) and lie in
the network, compare with pairs.parquet, and say whether applying them would change the fare ladder frontier."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # needed with python -I
from common import *

g = Graph()
rows, sec = [], None
with open(FARE_DB, encoding="utf-8") as f:
    for line in f:
        cols = line.rstrip("\r\n").split("\t")
        if cols[0].startswith("*"):
            sec = cols[0].strip(); continue
        if sec != "*t_farespp" or cols[0].startswith("#") or len(cols) < 6: continue
        a, b, f10 = cols[0].strip(), cols[1].strip(), cols[5].strip().replace(",", "")
        if a in g.idx and b in g.idx and f10.isdigit() and int(f10) > 0:
            rows.append((a, b, int(f10)))
lad = sql(f"select fare_ticket, best10 from '{PQ}/ladder.parquet' order by 1")
def best_at(f):
    v = -1
    for t, b in lad:
        if t <= f: v = b
    return v
print(f"active 特定区間 pairs inside the network: {len(rows)}")
n_lower = n_front = 0
for a, b, sp in rows:
    i, j = sorted((g.idx[a], g.idx[b]))
    d, tk, L = sql(f"select dist10, fare_ticket, longest10 from '{PQ}/pairs.parquet' where a_idx={i} and b_idx={j}")[0]
    tag = ""
    if sp < tk:
        n_lower += 1
        if L > best_at(sp):
            n_front += 1; tag = "  <-- would beat the ladder at this fare"
    print(f"  {a}-{b}: {d/10:.1f} km, pipeline ticket {tk}, 特定 {sp}, longest {L/10:.1f} km (ladder best at <= {sp} yen: {best_at(sp)/10:.1f}){tag}")
print(f"pairs whose 特定 fare is below the pipeline fare: {n_lower}; of those that would change the ladder frontier: {n_front}")
