#!/usr/bin/env python3
"""Check 1: prototype (independent pure-Python implementation) vs pairs.parquet, for every pair in the prototype output.
usage: python -I tests/verify/v1_proto.py <minfare_30.json>"""
import json, os, sys
import duckdb
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PQ = os.path.join(ROOT, "data", "parquet")
proto = json.load(open(sys.argv[1]))
best, direct, ncand = {}, {}, 0
for rec in proto:
    total10, a, b, direct10 = rec[0], rec[1], rec[2], rec[3]
    ncand += 1
    k = (min(a, b), max(a, b))
    if k not in best:
        best[k] = total10          # first occurrence = best (list sorted desc)
        direct[k] = direct10
    else:
        assert total10 <= best[k], ("not sorted desc", rec[:4])
        assert direct[k] == direct10
c = duckdb.connect()
rows = c.execute(f"select a,b,longest10,dist10,fare_ticket from '{PQ}/pairs.parquet' where dist10<=30").fetchall()
pp = {(min(a, b), max(a, b)): (L, d, f) for a, b, L, d, f in rows}
mm, missing, dmm = [], [], []
for k, t in best.items():
    if k not in pp:
        missing.append(k); continue
    if pp[k][0] != t: mm.append((k, t, pp[k][0]))
    if pp[k][1] != direct[k]: dmm.append((k, direct[k], pp[k][1]))
extra = [k for k in pp if k not in best]
top = max(best.items(), key=lambda kv: kv[1])
print(f"prototype: {ncand} candidates, {len(best)} pairs; pipeline pairs with dist10<=30: {len(pp)}")
print(f"longest10 mismatches: {len(mm)}; direct-distance mismatches: {len(dmm)}; proto pairs missing in pipeline(dist<=3.0): {len(missing)}; pipeline pairs (dist<=3.0) absent from proto: {len(extra)}")
for x in mm[:20]: print("  MISMATCH", x)
for x in dmm[:20]: print("  DIRECT MISMATCH", x)
for x in missing[:20]: print("  MISSING", x)
for x in extra[:3]: print("  EXTRA (absent from proto)", x, pp[x])
print(f"prototype champion: {top[0][0]} - {top[0][1]} {top[1]/10:.1f} km")
nf = sum(1 for k in best if k in pp and pp[k][2] != 160)
print(f"proto pairs whose pipeline ticket fare != 160: {nf}")
# pairs within 3.0 km that the prototype does not list must be pairs whose only route is the direct one
extra_bad = [k for k in extra if pp[k][0] != pp[k][1]]
n_direct_only = sum(1 for k in pp if pp[k][0] == pp[k][1])
print(f"pipeline pairs absent from proto with longest != direct: {len(extra_bad)} (must be 0); pipeline pairs with longest == direct: {n_direct_only}; of those present in proto: {sum(1 for k in best if pp[k][0]==pp[k][1])}")
ok = not mm and not dmm and not missing and not extra_bad and top[1] == 10354 and set(top[0]) == {"北小金", "馬橋"}
print("CHECK1", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
