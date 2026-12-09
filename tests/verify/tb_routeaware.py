#!/usr/bin/env python3
"""INFORMATIONAL what-if for the verification of src/variant_turnback.py v2 (not part of the pass/fail checks).

The optimiser's 'pass' flag (第160条の4) is static: an instance is claimable if SOME train hop runs through the junction
without stopping, wherever that hop comes from.  This script asks what the minimum-fare headline would be if the hop
also had to FIT THE ROUTE (necessary condition taken from the hop definitions of src/schedule.py, times ignored):
for a claimed pass excursion at route index j (junction J, section J, z1) in riding direction d at least one of
   E-in    a hop x -> z1 whose real path is  R_d[p..j] + [z1]                      (enters by passing J)
   E-exit  a hop z1 -> y whose real path is  [z1] + R_d[j..q]                      (leaves by passing J)
   E-chain a hop between z1 and a section station of ANOTHER claimed excursion whose real path is
           (that section back to its junction) + the route between the two junctions + [z1]   (or the reverse)
must exist in the allowed train class (noltd: non-limited-express only).  The whole claim set must work in one riding
direction.  Input: the paths emitted by check_variant_turnback.py (tests/verify/work/tb2/minfare_e.txt), i.e. every
minimum-fare path whose best claim set reaches the emission threshold of the cfg; since the what-if can only lower a
value, a what-if maximum >= that threshold is exact.
usage: .venv/bin/python -I tests/verify/tb_routeaware.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *            # noqa: E402,F401
import tb_lib as tb             # noqa: E402

TW = os.path.join(WORK, "tb2")
g = Graph()
names = g.names
raw, insts = tb.load_rules(os.path.join(ROOT, "data", "turnback_rules.json"), g)
hops, hop_ex, stops_at, hmeta = tb.load_hops(sql, PQ, os.path.join(ROOT, "data", "allnight_official.json"))
OVR = tb.real_path_overrides(g)
PT = tb.pass_table(g, insts, hops, OVR)
pass_apex = {iid: {l: set(t["apex"][l]) for l in tb.LTDS} for iid, t in PT.items()}
trees = {}


def real_path(x, y):
    if (x, y) in OVR:
        return OVR[(x, y)]
    ps = tb.all_shortest_paths(g, trees, g.idx[x], g.idx[y])
    return [names[s] for s in ps[0]] if len(ps) == 1 else None


# hops that pass the junction of a pass instance and end / start at its first section station
PASSHOPS = {}
for I in insts:
    if I.kind != "pass":
        continue
    J, z1 = I.junction, I.section[1]
    lst = []
    for (x, y), cl in hops.items():
        if x not in g.idx or y not in g.idx:
            continue
        if y == z1 and x != J:
            p = real_path(x, y)
            if p and p[-2] == J:
                lst.append(("in", p, cl))
        if x == z1 and y != J:
            p = real_path(x, y)
            if p and p[1] == J:
                lst.append(("out", p, cl))
    PASSHOPS[I.iid] = lst


def feasible(S, R, ltd):
    """S: list of Opt claimed on the route R (names) ridden in this order."""
    pos = {s: i for i, s in enumerate(R)}
    sec_of = {}                                   # section station -> (junction index, section prefix) of claimed excursions
    for o in S:
        I = o.inst
        for m in range(1, o.m + 1):
            sec_of.setdefault(I.section[m], []).append((pos[I.junction], I.section[:m + 1], I.iid))
    for o in S:
        I = o.inst
        if I.kind != "pass":
            continue
        j = pos[I.junction]
        z1 = I.section[1]
        ok = False
        for d, p, cl in PASSHOPS[I.iid]:
            if not (cl[0] or (ltd and cl[1])):
                continue
            if d == "in":
                body = p[:-1]                     # x .. J
                if R[max(0, j - len(body) + 1):j + 1] == body:
                    ok = True
                for j1, sec1, iid1 in sec_of.get(p[0], ()):
                    if iid1 != I.iid and j1 < j and p == sec1[::-1] + R[j1 + 1:j + 1] + [z1]:
                        ok = True
            else:
                body = p[1:]                      # J .. y
                if R[j:j + len(body)] == body:
                    ok = True
                for j2, sec2, iid2 in sec_of.get(p[-1], ()):
                    if iid2 != I.iid and j2 > j and p == [z1] + R[j:j2 + 1] + sec2[1:]:
                        ok = True
            if ok:
                break
        if not ok:
            return False
    return True


EP = []
for line in open(os.path.join(TW, "minfare_e.txt")):
    t = list(map(int, line.split()))
    EP.append((t[0], t[1], t[2], [names[s] for s in t[3:]]))
res = json.load(open(os.path.join(TW, "verify_result.json")))
out = {}
print(f"{len(EP)} emitted paths; hops through a pass junction: " + ", ".join(f"{k}: {len(v)}" for k, v in PASSHOPS.items()))
for cfg, thr in (("a-ends-noltd", 10240), ("a-ends-ltd", 10240), ("a-allow-ltd", 10250), ("a-forbid-noltd", 10180)):
    ltd = cfg.endswith("-ltd")
    best = {}
    for u, v, L, st in EP:
        us = tb.usable(insts, st, cfg, pass_apex)
        b0, _ = tb.best_claims(us)
        if L + b0 < thr:
            continue
        cur = best.get((u, v), (0, None))
        for S in sorted(tb.claim_sets(us, max(0, cur[0] - L + 1)), key=lambda S: -sum(o.bonus for o, _ in S)):
            val = L + sum(o.bonus for o, _ in S)
            if val <= cur[0]:
                break
            ops = [o for o, _ in S]
            if feasible(ops, st, ltd) or feasible(ops, st[::-1], ltd):
                cur = (val, (L, sorted(o.label for o in ops), max([lv for _, lv in S], default=0)))
                break
        best[(u, v)] = cur
    order = sorted(best.items(), key=lambda kv: -kv[1][0])
    top = [(names[p[0]], names[p[1]], val, info) for p, (val, info) in order[:5]]
    exact = top[0][2] >= thr
    print(f"{cfg}: static headline {res['headline'][cfg]['ridden10'] / 10:.1f} km; route-aware what-if best "
          f"{top[0][2] / 10:.1f} km ({top[0][0]}-{top[0][1]}, route {top[0][3][0] / 10:.1f} + {top[0][3][1]}, max level {top[0][3][2]})"
          f"{'' if exact else '  (below the emission threshold: only a lower bound)'}")
    for a, b, val, info in top[1:4]:
        print(f"      next pairs: {a}-{b} {val / 10:.1f} ({info[1] if info else '-'})")
    out[cfg] = {"static": res["headline"][cfg]["ridden10"], "route_aware": top[0][2], "pair": [top[0][0], top[0][1]],
                "route10": top[0][3][0], "claims": top[0][3][1], "max_level": top[0][3][2], "exact": exact, "threshold10": thr}
json.dump(out, open(os.path.join(TW, "routeaware.json"), "w"), ensure_ascii=False, indent=1)
