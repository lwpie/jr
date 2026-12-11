#!/usr/bin/env python3
"""INDEPENDENT verification of src/variant_turnback.py v2 (turn-back specials what-if, rule table 2026-12-08-v3,
12 configurations <a|grey>-<forbid|ends|allow>-<noltd|ltd>).

Nothing is imported from src/.  Own rule reader / matcher / scorer / pass table: tests/verify/tb_lib.py.  Own
exhaustive path enumerator with direct scoring: tests/verify/brute_tb.cpp (no frontier DP, no variant graphs, no
big-M, no claim-set search over graphs).  src/variant_turnback.py is only RUN (subcommand 'enumerate') to obtain the
lists that are then compared with the own enumeration.

Steps (each prints PASS/FAIL lines; the evidence is summarised in tests/verify/turnback_variant_verify.md):
  0  setup: own graph == data/sgraph.txt == station_index; own reading of the rule table; own static table of the
     'pass' instances from the timetable parquet + night file; own bound BMAX; self-test of the own scorer
  1  every route file in out/routes_turnback re-scored; consistency of out/variant_turnback.json with the files
  2  minimum fare: exhaustive enumeration of ALL simple paths of all minimum-fare pairs (brute_tb pairs), 12 cfgs
  3  global checks on pairs_turnback.parquet
  4  ladder: reported ladder == cumulative max of the parquet rows; pruning argument; all-pairs exhaustive table
     (brute_tb all) -> exact value of EVERY station pair in every cfg -> every parquet row and the whole ladder
  5  enumerate subcommand against the own exhaustive enumeration of all (pair, route, claim set) triples: the
     implementer's top-20 route lists, 10 thresholds over all minimum-fare pairs, --max, and --pairs runs (two
     articles for one excursion, pairs above the minimum fare, grey cfgs)
  6  community figures; the text report against the json; differences against v1 (ladder and pair by pair)
The all-pairs table (about 50 min, 8 threads) is cached in tests/verify/work/tb2/ (run_all_table.sh builds it alone).
usage: .venv/bin/python -I tests/verify/check_variant_turnback.py [--skip-all] [--skip-enum] [--threads 8]
"""
import argparse
import glob
import json
import os
import random
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # needed with python -I
from common import *            # noqa: E402,F401  (verifier's helpers: Graph, sql, run, SOLVER, WORK ...)
import tb_lib as tb             # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--threads", type=int, default=8)
ap.add_argument("--skip-all", action="store_true", help="skip the all-pairs exhaustive table")
ap.add_argument("--skip-enum", action="store_true", help="skip running the implementer's enumerate subcommand")
ap.add_argument("--rules", default=os.path.join(ROOT, "data", "turnback_rules.json"))
args = ap.parse_args()

# 2026-12-10 (c_numbers): work dir selectable; tb2 keeps the evidence of the 12-08 run (607 pairs, old data),
# tb3 is the run on the corrected data (北千住-綾瀬 not sold, 越谷レイクタウン distances, dated timetable notes)
TW = os.path.join(WORK, os.environ.get("TB_WORKDIR", "tb3"))
os.makedirs(TW, exist_ok=True)
SGRAPH = os.path.join(ROOT, "data", "sgraph.txt")
NIGHT = os.path.join(ROOT, "data", "allnight_official.json")
PY = os.path.join(ROOT, ".venv", "bin", "python")
IMPL = os.path.join(ROOT, "src", "variant_turnback.py")
CFGS = tb.CFGS
CI = {c: i for i, c in enumerate(CFGS)}
FAILS = []
LOG = []
# (cfg, threshold km, --max or None): the enumerate runs of step 5
ENUM_CASES = [("a-ends-noltd", 1047.0, None), ("a-ends-noltd", 1036.0, None), ("a-ends-noltd", 1024.0, None),
              ("a-ends-ltd", 1049.6, None), ("a-ends-ltd", 1038.0, None), ("a-ends-ltd", 1024.0, None),
              ("a-allow-ltd", 1040.0, None), ("a-allow-ltd", 1025.0, None),
              ("a-forbid-noltd", 1030.0, None), ("a-forbid-noltd", 1018.0, None),
              # 2026-12-10: the thresholds the turn-back sweep (S4) used
              ("a-forbid-noltd", 1038.0, None), ("a-ends-noltd", 1047.7, None), ("a-ends-noltd", 1044.7, None),
              ("a-allow-noltd", 1047.7, None), ("a-allow-noltd", 1044.7, None), ("a-ends-ltd", 1047.7, None),
              ("a-allow-ltd", 1047.7, None),
              ("a-ends-noltd", 1036.0, 100), ("a-forbid-noltd", 1018.0, 300)]


MERGE_PAIRS = [("淵野辺", "矢部"), ("新横浜", "菊名"), ("大口", "東神奈川")]
MERGE_CASES = [("a-forbid-noltd", 983.0), ("a-ends-noltd", 986.0), ("a-ends-ltd", 986.0), ("a-allow-ltd", 986.0)]
XFARE_PAIRS = [("本千葉", "浜野"), ("国道", "桜木町"), ("国道", "横浜")]
XFARE_CASES = [("a-forbid-noltd", 1072.0), ("a-ends-noltd", 1073.0), ("a-ends-ltd", 1073.0), ("a-allow-ltd", 1075.0)]
GREY_PAIRS = [("大崎", "高輪ゲートウェイ"), ("日暮里", "鶯谷"), ("三河島", "鶯谷")]
GREY_CFGS = ["grey-forbid-noltd", "grey-ends-noltd", "grey-allow-ltd"]
# lowest thresholds (0.1 km) for which the own enumeration keeps every path (the enumerate thresholds must be >= these)
EMIT_FLOOR = {"a-ends-noltd": 10240, "a-ends-ltd": 10240, "a-allow-ltd": 10250, "a-forbid-noltd": 10180}


def say(*a):
    s = " ".join(str(x) for x in a)
    LOG.append(s)
    print(s, flush=True)


def check(ok, what, detail=""):
    say(("PASS " if ok else "FAIL ") + what + (f"  [{detail}]" if detail else ""))
    if not ok:
        FAILS.append(what)
    return ok


def km(x):
    return f"{x / 10:.1f}"


T00 = time.time()
# =============================================================================================== 0 setup
g = Graph()
names = g.names
idx = g.idx
si = sql(f"select idx, sid from '{PQ}/station_index.parquet' order by idx")
check([s for _, s in si] == names and [i for i, _ in si] == list(range(g.n)), "own station order == station_index.parquet")
with open(SGRAPH) as f:
    n_, m_ = map(int, f.readline().split())
    sg_edges = [tuple(map(int, f.readline().split())) for _ in range(m_)]
own_edges = {(min(i, j), max(i, j)): e for i, j, e, *_ in g.edges}
check(n_ == g.n and len(sg_edges) == len(own_edges) and all(own_edges.get((min(u, v), max(u, v))) == w for u, v, w in sg_edges),
      "data/sgraph.txt == own graph from tokyo_segments.parquet", f"{g.n} stations, {len(own_edges)} segments, total {km(sum(own_edges.values()))} km")
OWNG = os.path.join(TW, "own_graph.txt")
g.write_graph(OWNG)


def rlen(ids):
    return sum(g.km10(u, v) for u, v in zip(ids, ids[1:]))


rules_raw, insts = tb.load_rules(args.rules, g)
INST = {I.iid: I for I in insts}
impl = json.load(open(os.path.join(OUT, "variant_turnback.json")))
say(f"\n== 0. rule table: version {rules_raw.get('version')}, {len(insts)} instances; implementer's outputs: rules_version "
    f"{impl.get('rules_version')}, rules_sha {impl.get('rules_sha')}, script version {impl.get('version')}")
import hashlib  # noqa: E402
_h = hashlib.sha256()
_h.update(open(args.rules, "rb").read())
_h.update(b"\x00")
check(impl.get("rules_version") == rules_raw.get("version") == "2026-12-08-v3" and impl.get("rules_sha") == _h.hexdigest()[:24],
      "outputs were built from the current rule file (version 2026-12-08-v3, sha256 of the file)", _h.hexdigest()[:24])
r7 = [I for I in insts if I.rule == "160-2-7"]
far_ok = True
FAR = {"n": (True, ["新川崎"]), "k": (True, ["武蔵小杉", "新川崎"]), "w": (True, ["西大井", "武蔵小杉", "新川崎"]),
       "c": (False, ["武蔵中原", "武蔵小杉", "新川崎"]), "m": (False, ["向河原", "武蔵小杉", "新川崎"])}
NEAR = {"a": (["鶴見", "川崎"], False, "鶴見"), "b": (["鶴見", "国道"], False, "鶴見"),
        "c": (["鶴見", "新子安", "東神奈川", "大口"], False, "東神奈川"), "d": (["鶴見"], True, "鶴見"),
        "e": (["鶴見", "新子安"], True, "新子安"), "f": (["鶴見", "新子安", "東神奈川"], True, "東神奈川")}
for I in r7:
    nr, fr = I.iid[len("160-2-7")], I.iid[-1]
    a0, far = FAR[fr]
    near, a1, jun = NEAR[nr]
    far_ok &= (I.a0, I.a1, I.core, I.junction, I.turn_at, I.pre) == (a0, a1, far + near, jun, "end", []) and I.section[-1] == "横浜"
check(len(insts) == 57 and len(r7) == 30 and far_ok and len({I.iid for I in r7}) == 30,
      "own reading of the v3 table: 57 instances; 160-2-7 = 6 near sides x 5 far sides (新川崎 / 武蔵小杉 / 西大井 as terminus, "
      "武蔵中原 / 向河原 direction free), each with the expected anchors, junction and section",
      f"anchored {sum(1 for I in insts if I.a0 or I.a1)}, compound {sum(1 for I in insts if I.pre)}, grey "
      f"{sum(1 for I in insts if I.grade == 'grey')}, pass {sum(1 for I in insts if I.kind == 'pass')}, turn_at any "
      f"{[I.iid for I in insts if I.turn_at == 'any']}")
check(all(not (I.a0 or I.a1 or I.pre) and 0 < I.core.index(I.junction) < len(I.core) - 1 for I in insts if I.kind == "pass")
      and "oku-grey-u" in INST and "policy" in rules_raw,
      "pass instances are un-anchored, not compound, junction interior; oku-grey-u and the policy block are present")
jend = [I.iid for I in insts if (I.core[0] == I.junction and not I.a0) or (I.core[-1] == I.junction and not I.a1)
        or (I.pre and ((I.core[0] == I.pre[0] and not I.a0) or (I.core[-1] == I.pre[0] and not I.a1)))]
check(not jend, "a junction at the end of a pattern is always an anchored end (the route ends there: S4, only for kind 'any')",
      f"junction = anchored route end in {sum(1 for I in insts if I.junction in (I.core[0], I.core[-1]))} instances; offenders {jend}")
rs = {r["iid"]: r for r in impl["rules_static"]}
check(set(rs) == set(INST) and all(rs[i]["pattern"] == INST[i].pattern and rs[i]["junction"] == INST[i].junction
                                   and rs[i]["section"] == INST[i].section and rs[i]["turn_at"] == INST[i].turn_at
                                   and rs[i]["kind"] == INST[i].kind and rs[i]["grade"] == INST[i].grade for i in INST),
      "implementer's rules_static == own reading for every instance (pattern, junction, section, turn_at, kind, grade)")

# ---- task item 2: static table of the 'pass' instances, own derivation from the timetable parquet + night file
hops, hop_ex, stops_at, hmeta = tb.load_hops(sql, PQ, NIGHT)
OVR = tb.real_path_overrides(g)
PT_PURE = tb.pass_table(g, insts, hops)                    # pure shortest-path reading
PT = tb.pass_table(g, insts, hops, OVR)                    # with the one real-path correction (成田エクスプレス 渋谷-東京)
pass_apex = {iid: {l: set(t["apex"][l]) for l in tb.LTDS} for iid, t in PT.items()}
say(f"\n== 0b. static table of the 'pass' instances (own derivation: {hmeta['regular_records']} SaturdayHoliday records + "
    f"{hmeta['night_records']} night records, {hmeta['distinct_hops']} distinct stop-to-stop hops, {hmeta['null_sid']} stops without "
    f"a graph station)")
ic = impl["claimability"]
check(ic["meta"]["records_regular"] == hmeta["regular_records"] and ic["meta"]["records_night"] == hmeta["night_records"]
      and ic["meta"]["hops"] == hmeta["distinct_hops"], "record and hop counts == implementer's claimability.meta")
for I in insts:
    if I.kind != "pass":
        continue
    t, tp, it = PT[I.iid], PT_PURE[I.iid], ic["instances"][I.iid]
    mine = {f"{'ltd' if c else 'non_ltd'}|{s}|{d}": n for (c, s, d), n in t["counts"].items()}
    say(f"  {I.iid:<22} J={I.junction} (stop records at J: {stops_at.get(I.junction, 0)}), sides {t['sides']}")
    agg = {}
    for x, y, c, s, d, n, sure in tp["detail"]:
        agg.setdefault((x, y, s, d, sure), [0, 0])[c] += n
    for (x, y, s, d, sure), (cn, cl) in sorted(agg.items()):
        real = (x, y) not in OVR
        say(f"      {x}->{y}: side {s}, {d}, non-ltd {cn}, ltd {cl}, e.g. {hop_ex.get((x, y, 0)) or hop_ex.get((x, y, 1))}"
            f"{'' if sure else '  (only one of several shortest paths)'}"
            f"{'' if real else '  <- NOT through J in reality (real path ' + '-'.join(OVR[(x, y)][:1] + ['..'] + OVR[(x, y)][5:6] + ['..'] + OVR[(x, y)][-1:]) + '); excluded'}")
    say(f"      totals own {json.dumps(mine, ensure_ascii=False, sort_keys=True)}; claimable apex noltd {t['apex']['noltd']} / ltd {t['apex']['ltd']}")
    check(mine == it["hops"] and t["apex"]["noltd"] == it["claimable_noltd"] and t["apex"]["ltd"] == it["claimable_ltd"]
          and stops_at.get(I.junction, 0) == it["stops_at_junction"] and t["sides"] == it["sides"],
          f"pass table of {I.iid}: own counts by class/side/direction, stops at J and claimable apexes == implementer's",
          "" if mine == it["hops"] else f"own {mine} vs {it['hops']}")
    check(rs[I.iid].get("claimable_apex_noltd") == t["apex"]["noltd"] and rs[I.iid].get("claimable_apex_ltd") == t["apex"]["ltd"],
          f"rules_static claimable apexes of {I.iid}")
pure_diff = {iid: (PT_PURE[iid]["counts"], PT[iid]["counts"]) for iid in PT if PT_PURE[iid]["counts"] != PT[iid]["counts"]}
say("   pure shortest-path reading differs from the real-path reading for: "
    + ("; ".join(f"{iid}: " + ", ".join(f"{'ltd' if k[0] else 'non-ltd'}|{k[1]}|{k[2]} {a.get(k, 0)}->{b.get(k, 0)}" for k in sorted(set(a) | set(b)) if a.get(k, 0) != b.get(k, 0))
                 for iid, (a, b) in pure_diff.items()) or "nothing"))
check(all(PT_PURE[i]["apex"] == PT[i]["apex"] for i in PT), "the real-path correction changes counts only, no claimable apex")
unsure = [(iid, d) for iid, t in PT.items() for d in t["detail"] if not d[6]]
check(not unsure, "every counted hop qualifies on EVERY shortest path (no hop is counted through a tie)", str(unsure[:3]) if unsure else "")

# ---- own bonus bounds
BMAX = {}
for cfg in CFGS:
    b, how = tb.bmax(insts, cfg, pass_apex)
    BMAX[cfg] = b
    say(f"   own BMAX({cfg}) = {km(b)} km via {how};  implementer: {km(impl['bmax10'][cfg])} km")
check(all(BMAX[c] == impl["bmax10"][c] for c in CFGS), "own BMAX == implementer's BMAX in all 12 cfgs",
      ", ".join(f"{c} {km(BMAX[c])}" for c in CFGS[:6]))

# ---- structure of the claim rule: which instance pairs can match ONE route together
same_key, same_j = [], []
live = [I for I in insts if I.kind != "pass" or pass_apex[I.iid]["ltd"]]
for i, I in enumerate(live):
    for J in live[i + 1:]:
        if not tb._consistent([I, J]):
            continue
        if I.keys & J.keys:
            same_key.append((I, J))
        elif {I.junction} | ({I.pre[0]} if I.pre else set()) & ({J.junction} | ({J.pre[0]} if J.pre else set())):
            if I.junction == J.junction or (I.pre and I.pre[0] == J.junction) or (J.pre and J.pre[0] == I.junction):
                same_j.append((I, J))
say(f"   instance pairs that can match one route together AND describe the same excursion (junction, first section station): "
    f"{len(same_key)}: " + "; ".join(sorted({f'{I.rule}+{J.rule} @{sorted(I.keys & J.keys)[0][0]}' for I, J in same_key})))
say(f"   instance pairs that can match one route together with the SAME junction but different excursions (v1 'one claim per "
    f"junction' would drop one, v2 keeps both): {len(same_j)}" + (": " + "; ".join(f"{I.iid}+{J.iid}" for I, J in same_j[:6]) if same_j else ""))
check(all(I.junction == J.junction and I.section == J.section for I, J in same_key),
      "co-matching instances that share an excursion key have the same junction and the same section (counting once is exact)")


# ---- self-test of the own matcher / scorer on hand-made routes (expected values worked out by hand from the rule file)
def _sp(src_, dst_, avoid):
    """shortest station path src_..dst_ that avoids the stations `avoid` (to build longer hand-made routes)"""
    import heapq
    av = {g.idx[x] for x in avoid}
    dist, prev = {g.idx[src_]: 0}, {}
    h = [(0, g.idx[src_])]
    while h:
        dd, x = heapq.heappop(h)
        if dd > dist[x]:
            continue
        for y, e, *_ in g.adj[x]:
            if y not in av and dd + e < dist.get(y, 1 << 60):
                dist[y], prev[y] = dd + e, x
                heapq.heappush(h, (dd + e, y))
    out = [g.idx[dst_]]
    while out[-1] != g.idx[src_]:
        out.append(prev[out[-1]])
    return [names[x] for x in out[::-1]]


d = lambda *a: tb.seqlen(g, list(a))                     # noqa: E731


def _st(route, cfg, exp_bonus, claims=None, levels=None):
    ids = [g.idx[x] for x in route]
    assert all((min(u, v), max(u, v)) in g.w for u, v in zip(ids, ids[1:])) and len(set(route)) == len(route), ("self-test route", route)
    ok = True
    for r in (route, route[::-1]):                       # both riding directions must score the same
        sc = tb.score_route(insts, r, cfg, pass_apex)
        ok &= sc["bonus"] == exp_bonus
        ok &= claims is None or sorted(o.label for o, _ in sc["claims"]) == sorted(claims)
        ok &= levels is None or {o.label: lv for o, lv in sc["claims"]} == levels
    return ok


r_osaki = ["西大井", "品川"] + _sp("高輪ゲートウェイ", "大崎", ["品川", "西大井"])          # 山手線 the long way round to 大崎
r_okachi = ["田端", "西日暮里", "日暮里"] + _sp("三河島", "御徒町", ["日暮里", "鶯谷", "上野", "西日暮里", "田端"])
assert "秋葉原" in r_okachi and r_osaki[-8:-4] == ["千駄ケ谷", "代々木", "原宿", "渋谷"] and "新宿" not in r_osaki
YK = 2 * d("鶴見", "新子安", "東神奈川", "横浜")
selftests = [
    # '^' anchor at a dead end, both directions; '^...$'
    _st(["大川", "武蔵白石", "浜川崎"], "a-forbid-noltd", 2 * d("武蔵白石", "安善"), ["160-2-8a@安善"], {"160-2-8a@安善": 0}),
    _st(["大川", "武蔵白石"], "a-allow-noltd", 2 * d("武蔵白石", "安善"), ["160-2-8b@安善"]),
    # O3: 大川 -> 安善 direct is not a route of the graph (大川 hangs off 武蔵白石); a route that ENDS at 安善:
    _st(["大川", "武蔵白石", "安善"], "a-allow-noltd", 0, []),          # pattern needs 浜川崎 or the end at 武蔵白石
    # '$' anchor only when the pattern end is the route end; otherwise the un-anchored sibling
    _st(["西大井", "品川"], "a-forbid-noltd", 2 * d("品川", "大崎"), ["160-2-3e@大崎"]),
    _st(["西大井", "品川", "高輪ゲートウェイ"], "a-ends-noltd", 2 * d("品川", "大崎"), ["160-2-3@大崎"]),
    _st(["西大井", "品川", "大井町"], "a-allow-ltd", 0, []),
    # the route ends at 大崎: the excursion 品川->大崎 contains the route's own last station -> O3
    _st(r_osaki, "a-forbid-noltd", 2 * d("代々木", "新宿"), ["160-4-yoyogi@新宿"]),
    _st(r_osaki, "a-ends-noltd", 2 * d("代々木", "新宿"), ["160-4-yoyogi@新宿"], {"160-4-yoyogi@新宿": 0}),
    _st(r_osaki, "a-allow-noltd", 2 * d("品川", "大崎") + 2 * d("代々木", "新宿"), ["160-2-3@大崎", "160-4-yoyogi@新宿"],
        {"160-2-3@大崎": 3, "160-4-yoyogi@新宿": 0}),
    # turn_at 'any': forbid -> the apex stops before the first station on the route (御徒町 is the route's last station);
    # ends -> the apex stops before the route's own terminus 御徒町 (上野 is the last allowed apex, level 0);
    # allow -> 東京 (level 3: the excursion passes the terminus 御徒町)
    _st(r_okachi, "a-forbid-noltd", 2 * d("日暮里", "鶯谷", "上野"), ["160-2-1@上野"], {"160-2-1@上野": 0}),
    _st(r_okachi, "a-ends-noltd", 2 * d("日暮里", "鶯谷", "上野"), ["160-2-1@上野"], {"160-2-1@上野": 0}),
    _st(r_okachi, "a-allow-noltd", 2 * d("日暮里", "鶯谷", "上野", "御徒町", "秋葉原", "神田", "東京"), ["160-2-1@東京"], {"160-2-1@東京": 3}),
    _st(["田端", "西日暮里", "日暮里", "三河島"], "a-forbid-noltd", 2 * d("日暮里", "鶯谷", "上野", "御徒町", "秋葉原", "神田", "東京"),
        ["160-2-1@東京"], {"160-2-1@東京": 0}),
    # a terminus cannot be an interior pattern station
    _st(["日暮里", "三河島"], "a-allow-ltd", 0, []),
    # compound rule: pre_section + section; needs 羽沢横浜国大 as terminus
    _st(["羽沢横浜国大", "鶴見", "川崎"], "a-forbid-noltd", YK + 2 * d("鶴見", "新川崎", "武蔵小杉"), ["160-2-6a@横浜"], {"160-2-6a@横浜": 0}),
    _st(["羽沢横浜国大", "鶴見", "新川崎"], "a-forbid-noltd", 2 * d("新川崎", "武蔵小杉"), ["160-2-5@武蔵小杉"]),
    # 160-2-7 after the v3 narrowing: 新川崎 / 武蔵小杉 / 西大井 only as the route's terminus, 南武線 directions free
    _st(["新川崎", "鶴見", "川崎"], "a-forbid-noltd", YK, ["160-2-7a-n@横浜"]),
    _st(["武蔵小杉", "新川崎", "鶴見", "川崎"], "a-forbid-noltd", YK, ["160-2-7a-k@横浜"]),
    _st(["西大井", "武蔵小杉", "新川崎", "鶴見", "国道"], "a-forbid-noltd", YK, ["160-2-7b-w@横浜"]),
    # 鶴見問題: the route continues 西大井 -> 品川, so no 160-2-7 instance applies (the route below that ENDS at 品川
    # still gets 160-2-3e 品川・大崎, nothing at 鶴見)
    _st(["大井町", "品川", "西大井", "武蔵小杉", "新川崎", "鶴見", "川崎"], "a-allow-ltd", 0, []),
    _st(["品川", "西大井", "武蔵小杉", "新川崎", "鶴見", "川崎"], "a-allow-ltd", 2 * d("品川", "大崎"), ["160-2-3e@大崎"]),
    _st(["武蔵中原", "武蔵小杉", "新川崎", "鶴見", "川崎"], "a-forbid-noltd", YK, ["160-2-7a-c@横浜"]),
    _st(["武蔵新城", "武蔵中原", "武蔵小杉", "新川崎", "鶴見", "川崎", "蒲田"], "a-forbid-noltd", YK, ["160-2-7a-c@横浜"]),
    _st(["平間", "向河原", "武蔵小杉", "新川崎", "鶴見", "国道"], "a-forbid-noltd", YK, ["160-2-7b-m@横浜"]),
    _st(["向河原", "武蔵小杉", "新川崎", "鶴見"], "a-ends-noltd", YK, ["160-2-7d-m@横浜"]),
    # two articles, one excursion (東神奈川 -> 横浜): counted once
    _st(["武蔵中原", "武蔵小杉", "新川崎", "鶴見", "新子安", "東神奈川", "大口"], "a-allow-noltd", 2 * d("東神奈川", "横浜")),
    # the route ends at 新子安 (un-anchored pattern end 新子安 of 160-4-higashikanagawa) and 160-2-7a's excursion
    # 鶴見->新子安->東神奈川->横浜 contains that terminus: O3, so 'ends' drops it and 'allow' keeps both excursions
    # grey rule only in the grey cfgs; 尾久 as terminus is the grade-'a' rule instead; oku-grey-u (new in v3)
    _st(["赤羽", "尾久", "日暮里", "西日暮里"], "a-allow-noltd", 0, []),
    _st(["赤羽", "尾久", "日暮里", "西日暮里"], "grey-forbid-noltd", 2 * d("日暮里", "鶯谷", "上野"), ["oku-grey-w@上野"]),
    _st(["赤羽", "尾久", "日暮里", "鶯谷"], "grey-ends-noltd", 2 * d("鶯谷", "上野"), ["oku-grey-u@上野"]),
    _st(["尾久", "日暮里", "西日暮里"], "a-forbid-noltd", 2 * d("日暮里", "鶯谷", "上野"), ["160-2-2a@上野"]),
    _st(["尾久", "日暮里", "鶯谷"], "a-forbid-noltd", 2 * d("鶯谷", "上野"), ["160-2-2d@上野"]),
    _st(["尾久", "日暮里", "鶯谷", "上野"], "a-allow-ltd", 0, []),
    # pass instance claimable only with limited expresses (倉賀野: 熊谷-高崎 limited expresses)
    _st(["北藤岡", "倉賀野", "新町"], "a-allow-noltd", 0, []),
    _st(["北藤岡", "倉賀野", "新町"], "a-forbid-ltd", 2 * d("倉賀野", "高崎"), ["160-4-kuragano@高崎"]),
    # never claimable: no passing train at 新前橋, no data at 塩尻
    _st(["前橋", "新前橋", "群馬総社"], "grey-allow-ltd", 0, []),
    _st(["みどり湖", "塩尻", "小野(中)"], "grey-allow-ltd", 0, []),
    # 神田: route 秋葉原-神田-御茶ノ水, 東京 not on the route -> level 0
    _st(["浅草橋", "秋葉原", "神田", "御茶ノ水"], "a-forbid-noltd", 2 * d("神田", "東京"), ["160-4-kanda@東京"], {"160-4-kanda@東京": 0}),
]
check(all(selftests), f"own scorer self-test on {len(selftests)} hand-made routes (anchors, both directions, apex rules, compound, "
      f"160-2-7 far sides, 鶴見問題, overlap levels, grades, ltd flag, one claim per excursion)",
      str([i for i, x in enumerate(selftests) if not x]) if not all(selftests) else "")

pp_all = sql(f"select a, b, a_idx, b_idx, longest10, dist10, fare_ticket, coalesce(sold, true) from '{PQ}/pairs.parquet'")
PAIR = {(r[2], r[3]): r[:7] for r in pp_all}           # every pair (lookups of longest10 / dist10)
# 2026-12-10: pairs that are not sold (sold = false, NULL fares: 北千住-綾瀬) have no fare class and no ladder level
pp_rows = [r[:7] for r in pp_all if r[7] and r[6] is not None]
UNSOLD = {(r[2], r[3]) for r in pp_all if not (r[7] and r[6] is not None)}
check(len(UNSOLD) == 1 and all(PAIR[p][6] is None for p in UNSOLD), "exactly one unsold pair, with NULL fare",
      ", ".join(f"{PAIR[p][0]}-{PAIR[p][1]}" for p in UNSOLD))
minf = min(r[6] for r in pp_rows)
mpairs = sorted((r[2], r[3]) for r in pp_rows if r[6] == minf)
TB = {}
for a, b, ai, bi, fare, d10, l10, cfg, rid, r10, ex, tbs, exact, mol in sql(
        f"select a,b,a_idx,b_idx,fare_ticket,dist10,longest10,cfg,ridden10,route10,extra10,turnbacks,exact,max_overlap_level "
        f"from '{PQ}/pairs_turnback.parquet'"):
    TB[(ai, bi, cfg)] = (rid, r10, ex, list(tbs), exact, fare, l10, d10, a, b, mol)
rows_by_cfg = {c: {(k[0], k[1]): v for k, v in TB.items() if k[2] == c} for c in CFGS}
ladder = sql(f"select fare_ticket, best10 from '{PQ}/ladder.parquet' order by 1")
levels = [f for f, _ in ladder]
lv = {f: k for k, f in enumerate(levels)}
impl_lad = {e["ticket"]: e for e in impl["ladder"]}


def pkey(a, b):
    return (min(idx[a], idx[b]), max(idx[a], idx[b]))


# =============================================================================================== 1 route files
say("\n== 1. every route file in out/routes_turnback/")
files = sorted(glob.glob(os.path.join(OUT, "routes_turnback", "tb_*.json")))
nbad = n_claims = 0
route_of = {}
lvl_hist = {}
kinds = {"p": 0, "r": 0, "L": 0}
for fn in files:
    dj = json.load(open(fn))
    st, cfg = dj["stations"], dj["cfg"]
    errs = []
    tag = dj["id"].rsplit("_", 1)[-1]
    kinds[tag[0]] = kinds.get(tag[0], 0) + 1
    if os.path.basename(fn) != dj["id"] + ".json" or not dj["id"].startswith(f"tb_{cfg}_") or cfg not in CFGS:
        errs.append("id/cfg/file name")
    if st[0] != dj["a"] or st[-1] != dj["b"]:
        errs.append("endpoints")
    if len(set(st)) != len(st) or len(st) != dj["n_stations"]:
        errs.append("not simple / n_stations")
    if any(s not in g.idx for s in st):
        errs.append("unknown station")
        nbad += 1
        say("  ", os.path.basename(fn), errs)
        continue
    ids = [g.idx[s] for s in st]
    if any((min(u, v), max(u, v)) not in g.w for u, v in zip(ids, ids[1:])):
        errs.append("non-adjacent stations")
    else:
        L = rlen(ids)
        if L != dj["total10"] or L != dj["route10"]:
            errs.append(f"total10/route10 {dj['total10']}/{dj['route10']} != {L}")
        pos = {s: i for i, s in enumerate(st)}
        sc = tb.score_route(insts, st, cfg, pass_apex, pos)
        us = {o.label: (o, lv_) for o, lv_ in sc["usable"]}
        best_of_inst = {}
        for o, lv_ in sc["usable"]:
            best_of_inst[o.inst.iid] = max(best_of_inst.get(o.inst.iid, 0), o.bonus)
        tot, keys, iids, mx = 0, set(), set(), 0
        for t in dj["turnbacks"]:
            n_claims += 1
            lab = f"{t['iid']}@{t['apex']}"
            I = INST.get(t["iid"])
            if I is None or t["apex"] not in I.section[1:]:
                errs.append(f"unknown claim {lab}")
                continue
            m = I.section.index(t["apex"])
            if lab not in us:
                # say why: pattern/anchors, apex not an option of the cfg, or overlap level above the allowed cut
                why = "pattern or anchors do not occur" if not tb.matches(I, st, pos) else "apex not allowed (option missing in the cfg or beyond the overlap cut)"
                errs.append(f"claimed {lab} is not usable on this route under {cfg}: {why}")
                continue
            o, lv_ = us[lab]
            if t["extra10"] != o.bonus or t["junction"] != I.junction or t["section"] != I.section[:m + 1] or t["kind"] != I.kind:
                errs.append(f"extra10/junction/section/kind of {lab}")
            if I.pre and (t.get("pre_section") != I.pre or t.get("pre_extra10") != 2 * tb.seqlen(g, I.pre)):
                errs.append(f"pre_section of {lab}")
            if t["overlap_level"] != lv_:
                errs.append(f"overlap_level of {lab}: file {t['overlap_level']} own {lv_}")
            if t["apex_is_max"] != (o.bonus >= best_of_inst[I.iid]):
                errs.append(f"apex_is_max of {lab}")
            if I.iid in iids or (I.keys & keys):
                errs.append(f"{lab}: second claim of one instance / one physical excursion")
            iids.add(I.iid)
            keys |= I.keys
            tot += t["extra10"]
            mx = max(mx, lv_)
            lvl_hist[(cfg.split("-")[1], lv_)] = lvl_hist.get((cfg.split("-")[1], lv_), 0) + 1
        if dj["total10"] + tot != dj["ridden10"]:
            errs.append("ridden10 arithmetic")
        if dj["max_overlap_level"] != mx:
            errs.append(f"max_overlap_level {dj['max_overlap_level']} != {mx}")
        if dj["ridden10"] > L + sc["bonus"]:
            errs.append("ridden10 above the own optimum of this route")
        if tag[0] in "pL" and dj["ridden10"] != L + sc["bonus"]:
            errs.append(f"ridden10 {dj['ridden10']} != own optimum of this route {L + sc['bonus']}")
        if tag[0] == "r" and dj["best_for_route"] != (dj["ridden10"] == L + sc["bonus"]):
            errs.append("best_for_route flag")
        pr = PAIR[(min(ids[0], ids[-1]), max(ids[0], ids[-1]))]
        if pr[5] != dj["direct10"] or pr[6] != dj["fare_ticket"]:
            errs.append("direct10 / fare_ticket")
        if dj.get("rules_version") != rules_raw["version"] or dj.get("rules_sha") != impl["rules_sha"]:
            errs.append("rules_version / rules_sha")
        route_of[dj["id"]] = dj
    if errs:
        nbad += 1
        say("  ", os.path.basename(fn), errs)
check(nbad == 0 and len(files) > 0, f"{len(files)} route files re-scored (simple path, adjacency, endpoints, total10, every claimed "
      f"pattern present with its anchors, apex inside the allowed cut of the cfg, extra10, overlap level of every claim, "
      f"max_overlap_level, apex_is_max, one claim per instance/excursion, ridden arithmetic, p/L files == own optimum of the route)",
      f"{n_claims} claimed turn-backs; files p/r/L = {kinds.get('p', 0)}/{kinds.get('r', 0)}/{kinds.get('L', 0)}; claims by (overlap mode, level): "
      + ", ".join(f"{k[0]}/O{k[1]}: {v}" for k, v in sorted(lvl_hist.items())))
check(all(k[1] <= tb.MAXLEVEL[k[0]] for k in lvl_hist), "no claim in a route file exceeds the level its overlap mode allows")


def tb_labels(tbs):
    return sorted(f"{t['iid']}@{t['apex']}" for t in tbs)


jbad = 0
for cfg in CFGS:
    mj = impl["minfare"][cfg]
    tl = mj["top_pairs"]
    jbad += mj["best"] != tl[0] or len(tl) != 20 or len(mj["top_routes"]) != 20
    for i, e in enumerate(tl, 1):
        dj = route_of.get(f"tb_{cfg}_p{i:02d}")
        jbad += not (dj is not None and e.get("route_file") == dj["id"] and (e["a"], e["b"], e["ridden10"], e["route10"]) ==
                     (dj["a"], dj["b"], dj["ridden10"], dj["total10"]) and e["extra10"] == e["ridden10"] - e["route10"]
                     and dj.get("rank_minfare_pairs") == i and tb_labels(e["turnbacks"]) == tb_labels(dj["turnbacks"])
                     and e["max_overlap_level"] == dj["max_overlap_level"]
                     and TB[pkey(e["a"], e["b"]) + (cfg,)][0] == e["ridden10"])
    for i, e in enumerate(mj["top_routes"], 1):
        dj = route_of.get(f"tb_{cfg}_r{i:02d}")
        jbad += not (dj is not None and e.get("route_file") == dj["id"] and (e["a"], e["b"], e["ridden10"], e["route10"]) ==
                     (dj["a"], dj["b"], dj["ridden10"], dj["total10"]) and dj.get("rank_minfare_routes") == i
                     and tb_labels(e["turnbacks"]) == tb_labels(dj["turnbacks"]) and e["best_for_route"] == dj["best_for_route"])
n_new = 0
for e in impl["ladder"]:
    for cfg in CFGS:
        ch = e[cfg + "_champ"]
        if ch["new"]:
            n_new += 1
            dj = route_of.get(ch.get("route_file"))
            jbad += not (dj is not None and {dj["a"], dj["b"]} == {ch["a"], ch["b"]} and dj["ridden10"] == e[cfg] and dj["cfg"] == cfg
                         and dj["total10"] == ch["route10"] and dj.get("ladder_ticket") == e["ticket"] and dj["fare_ticket"] == ch["fare"]
                         and tb_labels(ch["turnbacks"]) == tb_labels(dj["turnbacks"]) and ch["max_overlap_level"] == dj["max_overlap_level"])
check(jbad == 0 and 12 * 40 + n_new == len(files) == impl["counts"]["route_files"],
      "variant_turnback.json top-pair lists, top-route lists and ladder champions refer to the route files consistently",
      f"12 x (20 + 20) minimum-fare routes + {n_new} ladder champion routes = {len(files)} files")

# the simple-path champion route itself
champ = json.load(open(os.path.join(OUT, "routes", "mf001.json")))
say("   simple-path champion route out/routes/mf001.json:", champ["a"], "-", champ["b"], km(champ["total10"]), "km")
CHAMP_OWN = {}
for cfg in CFGS:
    sc = tb.score_route(insts, champ["stations"], cfg, pass_apex)
    ci = impl["simple_champion"]["per_cfg"][cfg]
    CHAMP_OWN[cfg] = (champ["total10"] + sc["bonus"], sorted((o.label, lv_) for o, lv_ in sc["claims"]))
    say(f"     {cfg:<18} own: ridden {km(champ['total10'] + sc['bonus'])} with {[f'{o.label}/O{lv_}' for o, lv_ in sc['claims']]}; "
        f"implementer: {km(ci['route_ridden10'])}")
    check(champ["total10"] + sc["bonus"] == ci["route_ridden10"] and sorted(ci["route_claimable"]) == sorted(o.label for o, _ in sc["usable"])
          and sorted((t["iid"] + "@" + t["apex"], t["overlap_level"]) for t in ci["route_turnbacks"]) == CHAMP_OWN[cfg][1],
          f"champion route under {cfg}: own ridden10, usable options, best claims and their levels == implementer's")

# =============================================================================================== brute force helpers
BT = os.path.join(VDIR, "brute_tb")
src = os.path.join(VDIR, "brute_tb.cpp")
if not os.path.exists(BT) or os.path.getmtime(BT) < os.path.getmtime(src):
    run(["g++", "-O3", "-std=c++17", "-pthread", "-o", BT + ".new", src])
    os.replace(BT + ".new", BT)
RT = os.path.join(TW, "rules_table.txt")
tb.write_rules_table(RT, g, insts, pass_apex)
RT_ANY = os.path.join(TW, "rules_table_any.txt")
tb.write_rules_table(RT_ANY, g, insts, pass_apex, force_any=True)


def brute_pairs(pairs, tag, rules=RT, emit=None, cache=False):
    """-> {(a,b): dict(count, longest, cfg -> [best ridden10, [route10 of maximisers], (ridden, len, path names)])}
    emit: {cfg: threshold10} -> also writes every path whose best claim set reaches the threshold of some cfg."""
    qf, of, pf, ef = (os.path.join(TW, f"{tag}_{x}.txt") for x in ("q", "o", "p", "e"))
    qtext = "".join(f"{a} {b}\n" for a, b in pairs)
    stamp = qtext + open(rules).read() + open(OWNG).read() + json.dumps(emit, sort_keys=True)
    if not (cache and os.path.exists(of + ".stamp") and open(of + ".stamp").read() == stamp
            and os.path.getmtime(of) >= os.path.getmtime(src)):
        with open(qf, "w") as f:
            f.write(qtext)
        cmd = [BT, "pairs", OWNG, rules, qf, of, pf, str(args.threads)]
        if emit is not None:
            cmd += [ef] + [str(emit.get(c, -1)) for c in CFGS]
        run(cmd)
        open(of + ".stamp", "w").write(stamp)
    res = {}
    for (a, b), line in zip(pairs, open(of)):
        t = list(map(int, line.split()))
        assert (t[0], t[1]) == (a, b)
        r = {"count": t[2], "longest": t[3]}
        k = 4
        for cfg in CFGS:
            n = t[k + 1]
            r[cfg] = [t[k], t[k + 2:k + 2 + n], None]
            k += 2 + n
        assert k == len(t)
        res[(a, b)] = r
    for line in open(pf):
        t = list(map(int, line.split()))
        res[(t[0], t[1])][CFGS[t[2]]][2] = (t[3], t[4], [names[s] for s in t[5:]])
    return res


def rescore_brute_paths(res):
    """the C++ scorer against the Python scorer on the maximising paths returned by brute_tb."""
    bad = 0
    for (a, b), r in res.items():
        memo = {}
        for cfg in CFGS:
            ridden, plen, st = r[cfg][2]
            key = (tuple(st), cfg)
            ids = [g.idx[s] for s in st]
            ok = (ids[0], ids[-1]) == (a, b) and len(set(ids)) == len(ids) and rlen(ids) == plen
            ok = ok and plen + tb.score_route(insts, st, cfg, pass_apex)["bonus"] == ridden == r[cfg][0]
            bad += not ok
    return bad


# =============================================================================================== 2 minimum fare
say("\n== 2. minimum fare: exhaustive enumeration of every simple path of every minimum-fare pair")
EMIT = {}
for cfg in CFGS:
    EMIT[cfg] = impl["minfare"][cfg]["top_routes_threshold10"]
for cfg, T in list(EMIT_FLOOR.items()) + [(c_, int(round(t_ * 10))) for c_, t_, _ in ENUM_CASES]:
    EMIT[cfg] = min(EMIT[cfg], T)
t0 = time.time()
BR = brute_pairs(mpairs, "minfare", emit=EMIT, cache=True)
say(f"   brute_tb pairs: {len(mpairs)} pairs at {minf} yen, {sum(r['count'] for r in BR.values()):,} simple paths enumerated and scored "
    f"in 12 cfgs ({time.time() - t0:.0f} s incl. cache check)")
check(all(BR[p]["longest"] == PAIR[p][4] for p in mpairs), "exhaustive longest10 == pairs.parquet longest10 for all minimum-fare pairs")
check(rescore_brute_paths(BR) == 0, "C++ scorer == Python scorer on the maximising path of every (pair, cfg)", f"{len(mpairs) * 12} paths")
HEAD = {}
for cfg in CFGS:
    mis = [(p, BR[p][cfg][0], TB[(p[0], p[1], cfg)][0]) for p in mpairs if BR[p][cfg][0] != TB[(p[0], p[1], cfg)][0]]
    for p, mine, theirs in mis[:10]:
        say(f"   MISMATCH {cfg} {names[p[0]]}-{names[p[1]]}: exhaustive {mine} vs pairs_turnback {theirs}")
    flagged = all(TB[(p[0], p[1], cfg)][4] for p in mpairs)
    check(not mis and flagged, f"{cfg}: exhaustive best ridden10 == pairs_turnback.ridden10 for all {len(mpairs)} pairs (all flagged exact)",
          f"{len(mis)} mismatches")
    r10bad = [p for p in mpairs if TB[(p[0], p[1], cfg)][1] not in BR[p][cfg][1] and len(BR[p][cfg][1]) < 16]
    order = sorted(mpairs, key=lambda p: (-BR[p][cfg][0], PAIR[p][5], names[p[0]], names[p[1]]))
    top = impl["minfare"][cfg]["top_pairs"]
    mine = [(names[p[0]], names[p[1]], BR[p][cfg][0]) for p in order[:20]]
    theirs = [(e["a"], e["b"], e["ridden10"]) for e in top]
    same = [x[2] for x in mine] == [x[2] for x in theirs] and all({m[0], m[1]} == {t[0], t[1]} for m, t in zip(mine, theirs))
    check(same and not r10bad, f"{cfg}: top-20 pairs (pairs and values) reproduced; reported route10 is the length of an exhaustive maximiser for every pair",
          f"best {mine[0][0]}-{mine[0][1]} {km(mine[0][2])} km, 2nd {mine[1][0]}-{mine[1][1]} {km(mine[1][2])}, 20th {km(mine[19][2])}; {len(r10bad)} route10 not found")
    bp = order[0]
    sc = tb.score_route(insts, BR[bp][cfg][2][2], cfg, pass_apex)
    HEAD[cfg] = {"a": names[bp[0]], "b": names[bp[1]], "ridden10": BR[bp][cfg][0], "route10": BR[bp][cfg][2][1],
                 "claims": [f"{o.label}+{km(o.bonus)}/O{lv_}" for o, lv_ in sorted(sc["claims"], key=lambda t: t[0].label)],
                 "unique": BR[order[1]][cfg][0] < BR[bp][cfg][0]}
    # overlap level stored in the parquet: when the own maximiser has the same route length and claim set
    same_lv = diff_lv = 0
    for p in mpairs:
        row = TB[(p[0], p[1], cfg)]
        scp = tb.score_route(insts, BR[p][cfg][2][2], cfg, pass_apex)
        if BR[p][cfg][2][1] == row[1] and sorted(o.label for o, _ in scp["claims"]) == sorted(row[3]):
            if max([lv_ for _, lv_ in scp["claims"]], default=0) == row[10]:
                same_lv += 1
            else:
                diff_lv += 1
    say(f"   {cfg}: max_overlap_level of the parquet row == level of the own maximiser in {same_lv} of the {same_lv + diff_lv} pairs "
        f"where both maximisers have the same route length and claim set ({diff_lv} differ: other routes of equal value)")
say("   headline per cfg (own exhaustive values):")
for cfg in CFGS:
    h = HEAD[cfg]
    say(f"     {cfg:<18} {h['a']}-{h['b']} {km(h['ridden10'])} km = route {km(h['route10'])} + {', '.join(h['claims']) or '-'}"
        f"{'' if h['unique'] else '  (tie)'}")
    b = impl["minfare"][cfg]["best"]
    check({h["a"], h["b"]} == {b["a"], b["b"]} and h["ridden10"] == b["ridden10"] and h["unique"],
          f"{cfg}: headline pair and value == implementer's best; the best pair is unique")

# informational: the scheduler's 'cut' reading (any station of any section may be the apex)
t0 = time.time()
BRA = brute_pairs(mpairs, "minfare_any", rules=RT_ANY, cache=True)
say(f"   what-if 'every section may be cut anywhere' (the scheduler's reading of forbid/ends; turn_at ignored), {time.time() - t0:.0f} s:")
ANY_INFO = {}
for cfg in CFGS:
    diff = [(p, BRA[p][cfg][0] - BR[p][cfg][0]) for p in mpairs if BRA[p][cfg][0] != BR[p][cfg][0]]
    bestp = max(mpairs, key=lambda p: BRA[p][cfg][0])
    ANY_INFO[cfg] = (len(diff), max([x for _, x in diff], default=0), BRA[bestp][cfg][0])
    say(f"     {cfg:<18} {len(diff)} of {len(mpairs)} pairs would gain (max +{km(max([x for _, x in diff], default=0))} km); "
        f"best pair value {km(BRA[bestp][cfg][0])} km (turn_at reading: {km(HEAD[cfg]['ridden10'])})")
check(all(BRA[p][cfg][0] >= BR[p][cfg][0] for p in mpairs for cfg in CFGS), "what-if 'cut anywhere' never gives less than the turn_at reading")

# =============================================================================================== 3 global checks
say("\n== 3. global checks on pairs_turnback.parquet")
check(not any((k[0], k[1]) in UNSOLD for k in TB), "no pairs_turnback row for an unsold pair (2026-12-10)")
check(all(set(mpairs) <= set(rows_by_cfg[c]) for c in CFGS), "all minimum-fare pairs present in every cfg",
      "rows per cfg " + ", ".join(f"{c} {len(rows_by_cfg[c])}" for c in CFGS))
viol = {"ge_longest": 0, "extra": 0, "route_le": 0, "tb_extra": 0, "pairmeta": 0, "level": 0, "claims": 0,
        "mono_overlap": 0, "mono_grade": 0, "mono_ltd": 0}
opt_bonus = {o.label: o for I in insts for o in I.opts}
for (ai, bi, c), (rid, r10, ex, tbs, exact, fare, l10, d10, a, b, mol) in TB.items():
    pr = PAIR.get((ai, bi))
    if pr is None or (pr[0], pr[1], pr[4], pr[5], pr[6]) != (a, b, l10, d10, fare):
        viol["pairmeta"] += 1
    viol["ge_longest"] += rid < l10
    viol["extra"] += ex != rid - r10
    viol["route_le"] += r10 > l10
    m, ov, lt = c.split("-")
    try:
        os_ = [opt_bonus[t] for t in tbs]
        viol["tb_extra"] += sum(o.bonus for o in os_) != ex
        # the claims are options of the cfg, of different instances and different excursions
        bad = len({o.inst.iid for o in os_}) != len(os_) or sum(len(o.inst.keys) for o in os_) != len(set().union(*[o.inst.keys for o in os_]) if os_ else set())
        bad |= any(o.inst.grade == "grey" and m == "a" for o in os_)
        bad |= any(o.inst.kind == "pass" and o.apex not in pass_apex[o.inst.iid][lt] for o in os_)
        bad |= any((o.off & {a, b}) for o in os_) if ov in ("forbid", "ends") else False
        viol["claims"] += bad
    except KeyError:
        viol["tb_extra"] += 1
    # max_overlap_level: 0 without claims; NULL only for non-exact rows with claims; within the mode's limit
    if not tbs:
        viol["level"] += mol != 0
    elif mol is None:
        viol["level"] += bool(exact)
    else:
        viol["level"] += not (0 <= mol <= tb.MAXLEVEL[ov]) or (not exact)
    if exact:
        for c2, key in ((f"{m}-{ {'forbid': 'ends', 'ends': 'allow'}.get(ov, '')}-{lt}", "mono_overlap"),
                        (f"grey-{ov}-{lt}" if m == "a" else "", "mono_grade"), (f"{m}-{ov}-ltd" if lt == "noltd" else "", "mono_ltd")):
            o2 = TB.get((ai, bi, c2))
            if o2 is not None and o2[4]:
                viol[key] += rid > o2[0]
check(not any(viol.values()), "pairs_turnback: pair metadata == pairs.parquet, ridden10 >= longest10, extra10 == ridden10 - route10, "
      "route10 <= longest10, extra10 == sum of the listed options, listed options are options of the cfg (grade, ltd flag, "
      "no excursion through an end point under forbid/ends, one per instance/excursion), max_overlap_level (0 without claims, "
      "NULL only for non-exact rows with claims, within the mode's limit), forbid <= ends <= allow, a <= grey, noltd <= ltd "
      "(rows flagged exact)", str(viol))

# =============================================================================================== 4 ladder
say("\n== 4. fare ladder")
check([e["ticket"] for e in impl["ladder"]] == levels and all(impl_lad[f]["simple10"] == b for f, b in ladder) and len(levels) == 42,
      "ladder levels / simple10 == ladder.parquet (42 levels)")
best_long = [0] * len(levels)
for r in pp_rows:
    k = lv[r[6]]
    if r[4] > best_long[k]:
        best_long[k] = r[4]
REP_CUM = {}
for cfg in CFGS:
    at = list(best_long)
    for p, v in rows_by_cfg[cfg].items():
        k = lv[v[5]]
        if v[0] > at[k]:
            at[k] = v[0]
    cum, m = [], 0
    for k in range(len(levels)):
        m = max(m, at[k])
        cum.append(m)
    REP_CUM[cfg] = cum
    champ_ok = True
    for k, f in enumerate(levels):
        ch = impl_lad[f][cfg + "_champ"]
        key = pkey(ch["a"], ch["b"])
        v = rows_by_cfg[cfg].get(key)
        val = v[0] if v else PAIR[key][4]
        champ_ok &= val == cum[k] and PAIR[key][6] <= f and ch["route10"] + ch["extra10"] == cum[k] and PAIR[key][6] == ch["fare"]
    rows = rows_by_cfg[cfg]
    miss_g = [r for r in pp_rows if (r[2], r[3]) not in rows and r[4] + BMAX[cfg] > cum[lv[r[6]]]]
    check(all(impl_lad[f][cfg] == cum[k] for k, f in enumerate(levels)) and champ_ok and not miss_g,
          f"{cfg}: reported ladder == cumulative max of pairs_turnback rows; champions have the level's value and a fare <= level; "
          f"pruning argument (every pair with longest10 + own BMAX > level best was evaluated)",
          f"{len(rows) - len(mpairs)} ladder pairs evaluated, {len(miss_g)} missing, top {km(cum[-1])} km")

EX = None
ALL_SECONDS = None
if not args.skip_all:
    say("\n   all-pairs exhaustive table (brute_tb all): one unpruned DFS per kept node, every simple K-path scored in 4 terminus "
        "modes x 12 cfgs")
    af = os.path.join(TW, "all_table.txt")
    t0 = time.time()
    fresh = (os.path.exists(af) and os.path.exists(af + ".rules") and os.path.getmtime(af) >= os.path.getmtime(src)
             and open(af + ".rules").read() == open(RT).read() + open(OWNG).read())
    if not fresh:
        r = subprocess.run([BT, "all", OWNG, RT, af + ".tmp", str(args.threads)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[-2000:]
        os.replace(af + ".tmp", af)
        open(af + ".rules", "w").write(open(RT).read() + open(OWNG).read())
        open(af + ".stderr", "w").write(r.stderr.strip().splitlines()[-1] + f"\nwall seconds {time.time() - t0:.0f}\n")
    say("   " + " | ".join(open(af + ".stderr").read().strip().splitlines()) + f"  ({time.time() - t0:.0f} s incl. cache check)")
    try:
        ALL_SECONDS = open(af + ".stderr").read().strip().splitlines()[1]
    except IndexError:
        pass
    chains, where, tab = {}, {}, {}
    Kset = set()
    for line in open(af):
        t = line.split()
        if t[0] == "C":
            cid, p, q, ln, nint = map(int, t[1:6])
            chains[cid] = (p, q, ln)
            Kset.add(p)
            Kset.add(q)
            for x in t[6:]:
                s, off = map(int, x.split(":"))
                assert s not in where
                where[s] = (cid, off)
        else:
            v = list(map(int, t[1:]))
            tab.setdefault((v[0], v[1]), []).append((v[2], v[3], v[4:]))
    assert len(Kset) + len(where) == g.n and not (Kset & set(where)), "chain table does not cover every station once"
    assert sum(c[2] for c in chains.values()) == sum(own_edges.values()), "chain lengths"
    for s, (cid, off) in where.items():          # offsets are real distances along real segments
        assert g.deg[s] == 2 and 0 < off < chains[cid][2]
    # every station of an instance that has an option in some cfg is a kept node (so a route terminus inside a chain
    # is never a pattern, excursion or anchor station)
    rule_st = {s for I in insts if I.kind != "pass" or pass_apex[I.iid]["ltd"] for s in I.core + [o_.apex for o_ in I.opts] + I.pre
               + [x for o_ in I.opts for x in o_.off]}
    assert all(idx[s] in Kset for s in rule_st), "a rule station is not a kept node"
    NC = 12
    swap = [0, 2, 1, 3]
    asym = 0
    for (x, y), lst in tab.items():
        back = {(f, l): v for f, l, v in tab.get((y, x), [])}
        for f, l, v in lst:
            w = back.get((l, f))
            if w is None or any(v[m * NC + c] != w[swap[m] * NC + c] for m in range(4) for c in range(NC)):
                asym += 1
    check(asym == 0, "all-pairs table is symmetric under path reversal (every K-path is scored from both ends, with the incremental "
          "matcher seeing the patterns in the opposite order)", f"{len(tab)} ordered K-pairs, {len(Kset)} kept nodes, {len(chains)} chains")

    def terms(s):
        if s in Kset:
            return [(s, 0, -1, 1, 0)]
        cid, off = where[s]
        p, q, ln = chains[cid]
        return [(p, off, cid, 0, 0), (q, ln - off, cid, 0, 1)]
    TERMS = [terms(s) for s in range(g.n)]
    memo = {}

    def ans(x, y, ca, cb, mode):
        k = (x, y, ca, cb, mode)
        r = memo.get(k)
        if r is None:
            r = [-1] * NC
            for f, l, v in tab.get((x, y), ()):
                if f != ca and l != cb:
                    seg = v[mode * NC:(mode + 1) * NC]
                    r = [max(p_, q_) for p_, q_ in zip(r, seg)]
            memo[k] = r
        return r

    def exact_pair(a, b):
        same = a in where and b in where and where[a][0] == where[b][0]
        best = [abs(where[a][1] - where[b][1])] * NC if same else [-1] * NC
        for x, da, ca, ta, sa in TERMS[a]:
            for y, db, cb, tb_, sb in TERMS[b]:
                if same:
                    a_low = where[a][1] < where[b][1]
                    if not ((a_low and sa == 0 and sb == 1) or (not a_low and sa == 1 and sb == 0)):
                        continue        # A leaves away from B, B is reached from its far side
                if x == y:
                    r = [0] * NC        # a K-path of one node cannot contain a pattern (>= 2 kept stations)
                else:
                    r = ans(x, y, ca, cb, ta | (tb_ << 1))
                dd = da + db
                for c in range(NC):
                    if r[c] >= 0 and dd + r[c] > best[c]:
                        best[c] = dd + r[c]
        return best
    t0 = time.time()
    EX = {}
    for a in range(g.n):
        for b in range(a + 1, g.n):
            EX[(a, b)] = exact_pair(a, b)
    say(f"   exact ridden10 of all {len(EX)} station pairs x 12 cfgs derived from the table in {time.time() - t0:.0f} s")
    check(all(min(EX[p]) >= PAIR[p][4] for p in EX), "exhaustive value >= longest10 for every pair and cfg")
    mono = 0
    for p, v in EX.items():
        for c, cfg in enumerate(CFGS):
            m, ov, lt = cfg.split("-")
            if ov != "allow":
                mono += v[c] > v[CI[f"{m}-{'ends' if ov == 'forbid' else 'allow'}-{lt}"]]
            if m == "a":
                mono += v[c] > v[CI[f"grey-{ov}-{lt}"]]
            if lt == "noltd":
                mono += v[c] > v[CI[f"{m}-{ov}-ltd"]]
    check(mono == 0, "exhaustive values monotone: forbid <= ends <= allow, a <= grey, noltd <= ltd (all pairs)")
    check(all(EX[p][ci] == BR[p][c][0] for p in mpairs for ci, c in enumerate(CFGS)),
          "all-pairs table == per-pair exhaustive DFS on all minimum-fare pairs (two enumerations, two matchers)")
    rnd = random.Random(20261208)
    allk = sorted(EX)
    anchor_st = sorted({s for I in insts for s in (([I.core[0]] if I.a0 else []) + ([I.core[-1]] if I.a1 else []))})
    off_st = sorted({s for I in insts for o in I.opts for s in o.off})
    improved = [p for p in allk if EX[p][CI["grey-allow-ltd"]] > PAIR[p][4]]
    ends_matter = [p for p in allk if EX[p][CI["a-ends-ltd"]] != EX[p][CI["a-allow-ltd"]]]
    ltd_matter = [p for p in allk if EX[p][CI["a-ends-ltd"]] != EX[p][CI["a-ends-noltd"]]]
    sample = set(rnd.sample(allk, 50)) | set(rnd.sample(improved, 40)) | set(rnd.sample(ends_matter, min(60, len(ends_matter))))
    sample |= set(rnd.sample(ltd_matter, min(40, len(ltd_matter))))
    sample |= {p for p in allk if names[p[0]] in anchor_st and names[p[1]] in anchor_st}
    sample |= set(rnd.sample([p for p in allk if names[p[0]] in anchor_st or names[p[1]] in anchor_st], 50))
    sample |= set(rnd.sample([p for p in allk if names[p[0]] in off_st or names[p[1]] in off_st], 60))
    for cfg in CFGS:                     # every ladder champion pair
        for f in levels:
            ch = impl_lad[f][cfg + "_champ"]
            sample.add(pkey(ch["a"], ch["b"]))
    sample = sorted(sample - set(mpairs))
    t0 = time.time()
    BS = brute_pairs(sample, "sample", cache=True)
    check(rescore_brute_paths(BS) == 0, "C++ scorer == Python scorer on the maximising paths of the sample")
    mism = [(p, c) for p in sample for ci, c in enumerate(CFGS) if EX[p][ci] != BS[p][c][0]]
    check(not mism and all(BS[p]["longest"] == PAIR[p][4] for p in sample),
          f"all-pairs table == per-pair exhaustive DFS on {len(sample)} further pairs (random, improved, pairs where ends != allow, "
          f"where ltd matters, anchored end points, end points inside sections, all ladder champions)",
          f"{sum(r['count'] for r in BS.values()):,} paths, {time.time() - t0:.0f} s, {len(mism)} mismatches {mism[:3]}")
    # every row of pairs_turnback against the exhaustive value
    OWN_LAD = {}
    for ci, cfg in enumerate(CFGS):
        rows = rows_by_cfg[cfg]
        ne = [p for p, v in rows.items() if v[4] and v[0] != EX[p][ci]]
        nl = [p for p, v in rows.items() if not v[4] and v[0] > EX[p][ci]]
        under = sum(1 for p, v in rows.items() if not v[4] and v[0] < EX[p][ci])
        for p in (ne + nl)[:8]:
            say(f"     {cfg} {names[p[0]]}-{names[p[1]]}: reported {rows[p][0]} exact-flag {rows[p][4]} exhaustive {EX[p][ci]}")
        check(not ne and not nl, f"{cfg}: all {len(rows)} pairs_turnback rows: exact rows == exhaustive value, non-exact rows <= exhaustive value",
              f"{sum(1 for v in rows.values() if v[4])} exact rows; {under} non-exact rows strictly below the true value (lower bounds, as flagged)")
        at = [0] * len(levels)
        who = [None] * len(levels)
        for p, v in EX.items():
            if p in UNSOLD:                 # 2026-12-10: no fare, no ladder level
                continue
            k = lv[PAIR[p][6]]
            if v[ci] > at[k]:
                at[k], who[k] = v[ci], p
        cum, m, cwho = [], 0, []
        for k in range(len(levels)):
            if at[k] > m:
                m, w_ = at[k], who[k]
            cum.append(m)
            cwho.append(w_)
        OWN_LAD[cfg] = (cum, cwho)
        diff = [(levels[k], cum[k], REP_CUM[cfg][k]) for k in range(len(levels)) if cum[k] != REP_CUM[cfg][k]]
        champ_ok = all(EX[pkey(impl_lad[f][cfg + "_champ"]["a"], impl_lad[f][cfg + "_champ"]["b"])][ci] == cum[k] for k, f in enumerate(levels))
        check(not diff and champ_ok, f"{cfg}: OWN ladder from the exhaustive values of all 281,625 pairs == reported ladder at all "
              f"{len(levels)} levels; every reported champion pair attains the level value",
              str(diff[:5]) if diff else f"160: {km(cum[0])}, top {km(cum[-1])} km ({names[cwho[-1][0]]}-{names[cwho[-1][1]]})")
    json.dump({"cfgs": CFGS, "EX": {f"{a},{b}": v for (a, b), v in EX.items()}}, open(os.path.join(TW, "exact_all_pairs.json"), "w"))
    json.dump({c: OWN_LAD[c][0] for c in CFGS}, open(os.path.join(TW, "own_ladder.json"), "w"))


# =============================================================================================== 5 enumerate
say("\n== 5. enumeration of all (pair, route, claim set) triples above a threshold")
EPATHS = []
for line in open(os.path.join(TW, "minfare_e.txt")):
    t = list(map(int, line.split()))
    EPATHS.append((t[0], t[1], t[2], [names[s] for s in t[3:]]))
say(f"   own emission: {len(EPATHS)} paths whose best claim set reaches the threshold of at least one cfg "
    f"(thresholds {', '.join(f'{c} {km(EMIT[c])}' for c in CFGS)})")
_us_memo = {}


def own_triples(cfg, T, paths=None, floor=None):
    """-> merged {(route tuple, frozenset(xkey)): dict(ridden, route10, alt {xkey: set(iid)}, lv {label: level}, a, b)}, raw count"""
    assert T >= (EMIT if floor is None else floor)[cfg], "threshold below the emission threshold of this cfg"
    merged, raw = {}, 0
    for u, v, L, st in (EPATHS if paths is None else paths):
        if L + BMAX[cfg] < T:
            continue
        k = (u, v, L, tuple(st), cfg)
        us = _us_memo.get(k)
        if us is None:
            us = _us_memo[k] = tb.usable(insts, st, cfg, pass_apex)
        for S in tb.claim_sets(us, T - L):
            raw += 1
            key = (tuple(st), frozenset(o.xkey for o, _ in S))
            e = merged.get(key)
            rid = L + sum(o.bonus for o, _ in S)
            if e is None:
                e = merged[key] = {"ridden": rid, "route10": L, "alt": {}, "lv": {}, "pair": (u, v)}
            assert e["ridden"] == rid
            for o, lv_ in S:
                e["alt"].setdefault(o.xkey, set()).add(o.inst.iid)
                e["lv"][o.label] = lv_
    return merged, raw


def compare_enum(cfg, T, ent, complete, covered10, nmax=None, label="", paths=None, floor=None):
    """implementer's entries against the own enumeration.  -> (ok, text)"""
    mine, raw = own_triples(cfg, T, paths, floor)
    errs = []
    theirs = {}
    route_best = {}
    for st, _ in mine:
        pass
    for (st, xk), e in mine.items():
        route_best[st] = max(route_best.get(st, 0), e["ridden"])
    seen_route = set()
    prev = None
    for e in ent:
        st = tuple(e["stations"])
        if st not in route_best and st[::-1] in route_best:
            st = st[::-1]
        xk = frozenset((t["junction"], tuple(t["section"]), tuple(t.get("pre_section", []))) for t in e["turnbacks"])
        key = (st, xk)
        if key in theirs:
            errs.append("duplicate entry")
        theirs[key] = e
        me = mine.get(key)
        if me is None:
            errs.append(f"entry not in the own enumeration: {e['a']}-{e['b']} {e['ridden10']} {tb_labels(e['turnbacks'])}")
            continue
        if (e["ridden10"], e["route10"]) != (me["ridden"], me["route10"]) or pkey(e["a"], e["b"]) != me["pair"]:
            errs.append("ridden10/route10/pair differ")
        if e["ridden10"] != e["route10"] + sum(t["extra10"] for t in e["turnbacks"]):
            errs.append("arithmetic")
        mx = 0
        for t in e["turnbacks"]:
            x = (t["junction"], tuple(t["section"]), tuple(t.get("pre_section", [])))
            if sorted(me["alt"][x]) != sorted(t["iids"]) or t["iid"] not in t["iids"]:
                errs.append(f"alternatives of {t['iid']}@{t['apex']}: {t['iids']} vs own {sorted(me['alt'][x])}")
            lab = f"{t['iid']}@{t['apex']}"
            if me["lv"].get(lab) != t["overlap_level"]:
                errs.append(f"overlap level of {lab}: {t['overlap_level']} vs own {me['lv'].get(lab)}")
            mx = max(mx, t["overlap_level"])
            us = _us_memo[(me["pair"][0], me["pair"][1], me["route10"], st, cfg)]
            bi = max(o.bonus for o, _ in us if o.inst.iid == t["iid"])
            if t["apex_is_max"] != (t["extra10"] >= bi):
                errs.append(f"apex_is_max of {lab}")
        if e["max_overlap_level"] != mx:
            errs.append("max_overlap_level")
        if e["best_for_route"] != (tuple(e["stations"]) not in seen_route):
            errs.append("best_for_route is not 'first entry of this route'")
        if e["best_for_route"] and e["ridden10"] != route_best[st]:
            errs.append("best_for_route entry is not the route's best claim set")
        seen_route.add(tuple(e["stations"]))
        k_ = (-e["ridden10"], -e["route10"])
        if prev is not None and k_ < prev:
            errs.append("ordering (ridden10 desc, route10 desc)")
        prev = k_
    full = {k for k, e in mine.items() if e["ridden"] >= covered10}
    missing = full - set(theirs)
    if missing:
        errs.append(f"{len(missing)} own triples with ridden10 >= covered10 are not listed")
    if complete:
        if covered10 > int(round(T)) or set(theirs) != set(mine):
            errs.append(f"complete=True but the lists differ (theirs {len(theirs)}, own {len(mine)})")
    else:
        if nmax is None and set(theirs) == set(mine) and covered10 <= T:
            errs.append("complete=False although the list is complete")
        if nmax is not None and len(ent) > nmax:
            errs.append("more entries than --max")
    npairs = len({e["pair"] for e in mine.values()})
    nroutes = len({k[0] for k in mine})
    nalt = sum(1 for e in mine.values() if any(len(v) > 1 for v in e["alt"].values()))
    text = (f"{label}{cfg} T={km(T)}: implementer {len(ent)} triples (complete={complete}, covered {km(covered10)}); own {len(mine)} merged "
            f"triples ({raw} before merging, {nalt} with alternative instances) on {nroutes} routes of {npairs} pairs; levels "
            f"{dict(sorted(__import__('collections').Counter(max(e['lv'].values(), default=0) for e in mine.values()).items()))}")
    return errs, text, mine


for cfg, fl in EMIT_FLOOR.items():
    cnt = []
    for T in range(fl, fl + 300, 10):
        mine, raw = own_triples(cfg, T)
        cnt.append(f"{km(T)}: {len(mine)}")
    say(f"   own number of triples by threshold, {cfg}: " + ", ".join(cnt))

# (a) the implementer's top-20 route lists (complete lists down to the stated threshold) in all 12 cfgs
for cfg in CFGS:
    mj = impl["minfare"][cfg]
    T = mj["top_routes_threshold10"]
    mine, raw = own_triples(cfg, T)
    order = sorted(mine.items(), key=lambda kv: (-kv[1]["ridden"], -kv[1]["route10"]))
    ok = len(mine) == mj["top_routes_complete_count"]
    for (key, me), e in zip(order[:20], mj["top_routes"]):
        ok &= (me["ridden"], me["route10"]) == (e["ridden10"], e["route10"])
    # the listed 20 are triples of the own enumeration with the same claims
    for e in mj["top_routes"]:
        dj = route_of[e["route_file"]]
        st = tuple(dj["stations"])
        xk = frozenset((t["junction"], tuple(t["section"]), tuple(t.get("pre_section", []))) for t in e["turnbacks"])
        ok &= (st, xk) in mine or (st[::-1], xk) in mine
    cut20 = order[19][1]["ridden"]
    ties = sum(1 for _, me in order if me["ridden"] == cut20)
    check(ok, f"{cfg}: top-20 route list == first 20 of the own complete enumeration down to {km(T)} km (count, ridden10, route10, "
          f"each listed triple exists)", f"own {len(mine)} triples on {len({k[0] for k in mine})} routes of {len({e['pair'] for e in mine.values()})} "
          f"pair(s); 20th value {km(cut20)} ({ties} triples tie at it)")

# (b) the enumerate subcommand
ENUM_RES = []
if not args.skip_enum:
    for cfg, Tkm, nmax in ENUM_CASES:
        T = int(round(Tkm * 10))
        of = os.path.join(TW, f"enum_{cfg}_{T}{'' if nmax is None else '_max' + str(nmax)}.json")
        t0 = time.time()
        cmd = [PY, "-I", IMPL, "enumerate", "--cfg", cfg, "--min-ridden", f"{Tkm}", "--out", of, "--threads", str(args.threads)]
        if nmax is not None:
            cmd += ["--max", str(nmax)]
        r = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
        if r.returncode != 0:
            check(False, f"enumerate {cfg} T={Tkm} ran", r.stderr[-600:])
            continue
        ej = json.load(open(of))
        errs, text, mine = compare_enum(cfg, T, ej["triples"], ej["complete"], ej["covered10"], nmax)
        hdr_ok = (ej["cfg"] == cfg and ej["threshold10"] == T and ej["count"] == len(ej["triples"]) and ej["pairs"] == len(mpairs)
                  and ej["rules_sha"] == impl["rules_sha"] and ej["distinct_routes"] == len({tuple(x["stations"]) for x in ej["triples"]}))
        if nmax is None:
            hdr_ok &= ej["complete"] and ej["covered10"] == T
        else:
            hdr_ok &= (not ej["complete"]) and ej["covered10"] > T
        check(not errs and hdr_ok, f"enumerate {text}{'' if nmax is None else ' --max ' + str(nmax)}: same multiset of (pair, route, claim set, "
              f"ridden10), alternatives, overlap levels, apex_is_max, best_for_route, ordering, 'complete' truthful",
              f"{time.time() - t0:.0f} s" + ("; " + "; ".join(errs[:4]) if errs else ""))
        ENUM_RES.append({"cfg": cfg, "T": T, "max": nmax, "impl": len(ej["triples"]), "own": len(mine), "complete": ej["complete"],
                         "covered10": ej["covered10"], "routes": len({k[0] for k in mine}), "pairs": len({e["pair"] for e in mine.values()}),
                         "ok": not errs and hdr_ok})

    # (c) pairs whose best routes carry TWO articles for one excursion (160-2-7c-* / 160-2-7f-* and 160-4-higashikanagawa,
    #     both 東神奈川 -> 横浜): the merging of alternative instances, with --pairs
    mp_ = [pkey(a, b) for a, b in MERGE_PAIRS]
    memit = {c: int(round(t * 10)) for c, t in MERGE_CASES}
    brute_pairs(mp_, "merge", emit=memit, cache=True)
    MPATHS = []
    for line in open(os.path.join(TW, "merge_e.txt")):
        t = list(map(int, line.split()))
        MPATHS.append((t[0], t[1], t[2], [names[s_] for s_ in t[3:]]))
    for cfg, Tkm in MERGE_CASES:
        T = int(round(Tkm * 10))
        of = os.path.join(TW, f"enum_merge_{cfg}_{T}.json")
        t0 = time.time()
        r = subprocess.run([PY, "-I", IMPL, "enumerate", "--cfg", cfg, "--min-ridden", f"{Tkm}", "--out", of, "--threads", str(args.threads),
                            "--pairs"] + [f"{a},{b}" for a, b in mp_], capture_output=True, text=True, cwd=ROOT)
        if r.returncode != 0:
            check(False, f"enumerate --pairs {cfg} T={Tkm} ran", r.stderr[-600:])
            continue
        ej = json.load(open(of))
        errs, text, mine = compare_enum(cfg, T, ej["triples"], ej["complete"], ej["covered10"], None, paths=MPATHS, floor=memit)
        nalt = sum(1 for e in ej["triples"] if any(len(t["iids"]) > 1 for t in e["turnbacks"]))
        check(not errs and ej["complete"] and ej["count"] < ej["count_before_merging"] and nalt > 0,
              f"enumerate --pairs ({', '.join(a + '-' + b for a, b in MERGE_PAIRS)}) {text}: equal; {nalt} listed triples carry alternative "
              f"instances (count_before_merging {ej['count_before_merging']})", f"{time.time() - t0:.0f} s" + ("; " + "; ".join(errs[:4]) if errs else ""))
        ENUM_RES.append({"cfg": cfg, "T": T, "max": None, "impl": len(ej["triples"]), "own": len(mine), "complete": ej["complete"],
                         "covered10": ej["covered10"], "routes": len({k[0] for k in mine}), "pairs": len({e["pair"] for e in mine.values()}),
                         "ok": not errs, "pairs_arg": True, "with_alternatives": nalt})

    # (d) pairs above the minimum fare (ladder champions of 200 / 210 yen and v1's 210-yen champion 国道-横浜, whose
    #     excursion 東神奈川 -> 横浜 contains its own end station: O3), with --pairs
    xp_ = [pkey(a, b) for a, b in XFARE_PAIRS]
    xemit = {c: int(round(t * 10)) for c, t in XFARE_CASES}
    BX = brute_pairs(xp_, "xfare", emit=xemit, cache=True)
    XPATHS = []
    for line in open(os.path.join(TW, "xfare_e.txt")):
        t = list(map(int, line.split()))
        XPATHS.append((t[0], t[1], t[2], [names[s_] for s_ in t[3:]]))
    for cfg, Tkm in XFARE_CASES:
        T = int(round(Tkm * 10))
        of = os.path.join(TW, f"enum_xfare_{cfg}_{T}.json")
        t0 = time.time()
        r = subprocess.run([PY, "-I", IMPL, "enumerate", "--cfg", cfg, "--min-ridden", f"{Tkm}", "--out", of, "--threads", str(args.threads),
                            "--pairs"] + [f"{a},{b}" for a, b in xp_], capture_output=True, text=True, cwd=ROOT)
        if r.returncode != 0:
            check(False, f"enumerate --pairs {cfg} T={Tkm} ran", r.stderr[-600:])
            continue
        ej = json.load(open(of))
        errs, text, mine = compare_enum(cfg, T, ej["triples"], ej["complete"], ej["covered10"], None, paths=XPATHS, floor=xemit)
        best = {p: max([e["ridden"] for e in mine.values() if e["pair"] == p], default=None) for p in xp_}
        bok = all(best[p] is None or best[p] == BX[p][cfg][0] for p in xp_)
        check(not errs and ej["complete"] and bok,
              f"enumerate --pairs ({', '.join(a + '-' + b for a, b in XFARE_PAIRS)}) {text}: equal; pair maxima "
              + ", ".join(f"{names[p[0]]}-{names[p[1]]} {km(BX[p][cfg][0])}" for p in xp_),
              f"{time.time() - t0:.0f} s" + ("; " + "; ".join(errs[:4]) if errs else ""))
        ENUM_RES.append({"cfg": cfg, "T": T, "max": None, "impl": len(ej["triples"]), "own": len(mine), "complete": ej["complete"],
                         "covered10": ej["covered10"], "routes": len({k[0] for k in mine}), "pairs": len({e["pair"] for e in mine.values()}),
                         "ok": not errs, "pairs_arg": True, "xfare": True})

    # (e) grey cfgs on pairs where the 尾久 instances matter (incl. oku-grey-u, new in v3), one run per pair
    gp_ = [pkey(a, b) for a, b in GREY_PAIRS]
    gemit = {c: min(BR[p][c][0] for p in gp_) - 20 for c in GREY_CFGS}
    brute_pairs(gp_, "grey", emit=gemit, cache=True)
    GPATHS = []
    for line in open(os.path.join(TW, "grey_e.txt")):
        t = list(map(int, line.split()))
        GPATHS.append((t[0], t[1], t[2], [names[s_] for s_ in t[3:]]))
    gres = []
    for p in gp_:
        for cfg in GREY_CFGS:
            T = BR[p][cfg][0] - 20
            of = os.path.join(TW, f"enum_grey_{p[0]}_{p[1]}_{cfg}.json")
            r = subprocess.run([PY, "-I", IMPL, "enumerate", "--cfg", cfg, "--min-ridden", f"{T / 10:.1f}", "--out", of, "--threads", str(args.threads),
                                "--pairs", f"{p[0]},{p[1]}"], capture_output=True, text=True, cwd=ROOT)
            if r.returncode != 0:
                gres.append((p, cfg, ["did not run: " + r.stderr[-300:]], 0, 0))
                continue
            ej = json.load(open(of))
            errs, text, mine = compare_enum(cfg, T, ej["triples"], ej["complete"], ej["covered10"], None,
                                            paths=[x for x in GPATHS if (x[0], x[1]) == p], floor=gemit)
            ngrey = sum(1 for e in ej["triples"] if any(t["iid"].startswith("oku-grey") for t in e["turnbacks"]))
            if not ej["complete"] or ej["triples"][0]["ridden10"] != BR[p][cfg][0]:
                errs.append("complete flag / first entry != pair optimum")
            gres.append((p, cfg, errs, len(ej["triples"]), ngrey))
            ENUM_RES.append({"cfg": cfg, "T": T, "max": None, "impl": len(ej["triples"]), "own": len(mine), "complete": ej["complete"],
                             "covered10": ej["covered10"], "routes": len({k[0] for k in mine}), "pairs": 1, "ok": not errs,
                             "pairs_arg": True, "grey": ngrey, "pair": [names[p[0]], names[p[1]]]})
    check(all(not e for _, _, e, _, _ in gres) and sum(n for *_, n in gres) > 0,
          f"enumerate in grey cfgs, one pair per run, T = pair optimum - 2.0 km ({len(gres)} runs): equal to the own enumeration",
          "; ".join(f"{names[p[0]]}-{names[p[1]]} {c}: {n} triples ({ng} with a 尾久 grey instance){' ' + str(e[:2]) if e else ''}" for p, c, e, n, ng in gres))

# =============================================================================================== 6 community / v1
say("\n== 6. community figures and differences against v1")
c_ok = all(CHAMP_OWN[c][0] == 10496 and [x[0] for x in CHAMP_OWN[c][1]] == ["160-2-1@東京", "160-4-kanda@東京"]
           for c in CFGS if "-forbid-" not in c)
c_ok &= all(CHAMP_OWN[c][0] == 10410 and [x[0] for x in CHAMP_OWN[c][1]] == ["160-2-1@御徒町"] for c in CFGS if "-forbid-" in c)
check(c_ok and champ["total10"] == 10354, "community figure 1049.6 km: the simple champion route (1035.4 km) + 160-2-1 日暮里・東京 (+11.6) + "
      "160-4 神田・東京 (+2.6) in every ends/allow cfg; 1041.0 km (160-2-1 to 御徒町) under forbid",
      f"levels {CHAMP_OWN['a-ends-noltd'][1]}")
top = impl_lad[levels[-1]]
t_ok = all(top[c] == (14276 if "-forbid-" in c else 14341) for c in CFGS) and top["simple10"] == 14276
t_ok &= all({top[c + "_champ"]["a"], top[c + "_champ"]["b"]} == {"浪江", "長野"} for c in CFGS)
check(t_ok, "community figure 1434.1 km (浪江-長野 with turn-backs) = top ladder level in every ends/allow cfg; 1427.6 km without "
      "(simple) and under forbid", f"claims {tb_labels(top['a-ends-noltd_champ']['turnbacks'])}")
if EX is not None:
    check(all(OWN_LAD[c][0][-1] == (14276 if "-forbid-" in c else 14341) for c in CFGS), "the same two figures from the own all-pairs table")
# which 160-2-7 claims disappeared with the v3 table: v1 had six instances 新川崎-鶴見-<near side> with a free far side.
# From 鶴見 backwards a simple path can only continue as listed below, so the v3 instances (-n, -k, -w, -c, -m) cover
# every continuation except ...品川-西大井-武蔵小杉-新川崎-鶴見 (鶴見問題), which is exactly what was removed.
nbr = lambda s: sorted(names[y] for y, *_ in g.adj[idx[s]])      # noqa: E731
check(nbr("新川崎") == sorted(["鶴見", "武蔵小杉"]) and nbr("武蔵小杉") == sorted(["新川崎", "西大井", "武蔵中原", "向河原"])
      and nbr("西大井") == sorted(["武蔵小杉", "品川"]),
      "160-2-7 narrowing: the far side of a route through 新川崎-鶴見 is 新川崎 (end), 武蔵小杉 (end), 武蔵中原.., 向河原.., 西大井 (end) "
      "or 西大井-品川..; only the last one (鶴見問題) has no instance in v3",
      f"neighbours: 新川崎 {nbr('新川崎')}, 武蔵小杉 {nbr('武蔵小杉')}, 西大井 {nbr('西大井')}")
# the text report shows the same ladder and headline numbers as the json
rep = open(os.path.join(OUT, "variant_turnback_report.txt"), encoding="utf-8").read().splitlines()
rbad, nrow = 0, 0
for mname in tb.MODES:
    i0 = rep.index(f"  mode {mname}:")
    cols = [f"{mname}-{c}" for c in rep[i0 + 1].split()[2:]]
    rbad += cols != [c for c in CFGS if c.startswith(mname + "-")]
    for k, f in enumerate(levels):
        t = rep[i0 + 2 + k].replace("*", " ").split()
        nrow += 1
        rbad += int(t[0]) != f or t[1] != km(impl_lad[f]["simple10"]) or [x for x in t[2:]] != [km(impl_lad[f][c]) for c in cols]
        stars = [x.endswith("*") for x in rep[i0 + 2 + k].split()[2:]]
        rbad += stars != [impl_lad[f][c + "_champ"]["new"] for c in cols]
i0 = next(i for i, x in enumerate(rep) if x.startswith("=== Minimum fare"))
for k, c in enumerate(CFGS):
    t = rep[i0 + 3 + k].split()
    b = impl["minfare"][c]["best"]
    rbad += not (t[0] == c and t[1] == km(BMAX[c]) and t[2] == f"{b['a']}-{b['b']}" and t[3] == km(b["ridden10"]) and t[4] == km(b["route10"])
                 and int(t[5]) == b["max_overlap_level"])
check(rbad == 0, "out/variant_turnback_report.txt: ladder tables (both modes, 42 levels, values and new-champion marks) and the headline "
      "table == out/variant_turnback.json", f"{nrow} ladder rows, 12 headline rows")
V1J = os.path.join(ROOT, "data", "work", "turnback", "v1_variant_turnback.json")
V1X = os.path.join(WORK, "tb", "exact_all_pairs.json")
if os.path.exists(V1J):
    v1 = json.load(open(V1J))
    say(f"   v1 outputs: rules {v1.get('rules_version')}; ladder differences v1 -> v2 (v1 forbid/allow used the non-ltd pass flags):")
    nd = 0
    DIFFS = []
    for e in impl["ladder"]:
        e1 = next(x for x in v1["ladder"] if x["ticket"] == e["ticket"])
        ds = []
        for c in CFGS:
            m, ov, lt = c.split("-")
            old = e1.get(f"{m}-{'forbid' if ov == 'forbid' else 'allow'}")
            if old != e[c]:
                ds.append(f"{c} {km(old)}->{km(e[c])}")
        if ds:
            nd += 1
            DIFFS.append((e["ticket"], ds))
            say(f"     {e['ticket']:>5}: " + "; ".join(ds))
    say(f"     ({nd} of {len(levels)} levels differ in at least one cfg)")
    same_noltd = all(e1.get(f"{c.split('-')[0]}-{'forbid' if 'forbid' in c else 'allow'}") == e[c]
                     for e in impl["ladder"] for e1 in [next(x for x in v1["ladder"] if x["ticket"] == e["ticket"])]
                     for c in CFGS if c.endswith("-noltd") and "-ends-" not in c)
    check(same_noltd, "v1 ladder == v2 ladder at all levels for *-forbid-noltd and *-allow-noltd (the v3 table edits change no level value)")
if EX is not None and os.path.exists(V1X):
    old = json.load(open(V1X))["EX"]
    say("   pair-by-pair: own v1 exhaustive values (rule table draft2, one claim per junction) against the own v2 values:")
    for v1i, c in ((0, "a-forbid-noltd"), (1, "a-allow-noltd"), (2, "grey-forbid-noltd"), (3, "grey-allow-noltd")):
        ci = CI[c]
        lower = [(p, old[f"{p[0]},{p[1]}"][v1i] - v[ci]) for p, v in EX.items() if v[ci] < old[f"{p[0]},{p[1]}"][v1i]]
        higher = [(p, v[ci] - old[f"{p[0]},{p[1]}"][v1i]) for p, v in EX.items() if v[ci] > old[f"{p[0]},{p[1]}"][v1i]]
        lower.sort(key=lambda t: -t[1])
        higher.sort(key=lambda t: -t[1])
        say(f"     {c}: {len(lower)} pairs lower than in v1 (max -{km(lower[0][1]) if lower else '0'} km"
            + (f", e.g. {names[lower[0][0][0]]}-{names[lower[0][0][1]]}" if lower else "") + f"); {len(higher)} pairs higher (max +"
            + (f"{km(higher[0][1])} km, e.g. {names[higher[0][0][0]]}-{names[higher[0][0][1]]}" if higher else "0 km") + ")"
            + f"; minimum-fare pairs lower: {sum(1 for p, _ in lower if PAIR[p][6] == minf)}, higher: {sum(1 for p, _ in higher if PAIR[p][6] == minf)}")
        json.dump({"lower": [[names[p[0]], names[p[1]], x] for p, x in lower[:200]], "higher": [[names[p[0]], names[p[1]], x] for p, x in higher[:200]]},
                  open(os.path.join(TW, f"v1_diff_{c}.json"), "w"), ensure_ascii=False)

say(f"\n{'ALL CHECKS PASSED' if not FAILS else 'FAILED CHECKS: ' + '; '.join(FAILS)}   (total {time.time() - T00:.0f} s)")
json.dump({"fails": FAILS, "bmax": BMAX, "headline": HEAD, "enum": ENUM_RES, "any_info": ANY_INFO, "all_seconds": ALL_SECONDS,
           "pass_table": {iid: {"counts": {f"{'ltd' if c else 'non_ltd'}|{s}|{d_}": n for (c, s, d_), n in t["counts"].items()}, "apex": t["apex"]}
                          for iid, t in PT.items()}},
          open(os.path.join(TW, "verify_result.json"), "w"), ensure_ascii=False, indent=1)
open(os.path.join(TW, "verify_log.txt"), "w").write("\n".join(LOG) + "\n")
sys.exit(1 if FAILS else 0)
