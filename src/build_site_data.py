#!/usr/bin/env python3
"""Build site/data/core.json for the explainer page from out/results.json.

Usage:  .venv/bin/python -I src/build_site_data.py [--out PATH] [--oneday PATH]
        (defaults: --out site/data/core.json, --oneday out/oneday.json)

Inputs : out/results.json (src/pipeline.py), data/junction_graph.json (src/build_graph.py),
         out/oneday.json (src/oneday.py: core.json 'oneday'; must match the current timetable, see read_oneday),
         research/shuya_sections.json, data/unsold_pairs.json, data/segment_overrides.json,
         data/service_suspensions.json, data/parquet/tokyo_segments.parquet (src/build_data.py),
         data/parquet/tt_station_map.parquet, tt_trains.parquet, tt_stops.parquet (src/build_timetable.py, so run
         after it), data/allnight_official.json (src/build_allnight_official.py; read through src/schedule.py);
         optional: data/raw/farert/jrdbNewest.txt (checks old_km of the overrides), tests/xval/RUN_LOG.txt
         (stats.xval; tests/xval_run_all.sh)
Output : site/data/core.json (compact; consumed by site/js/app.js)

Unsold pairs (data/unsold_pairs.json, 北千住–綾瀬 by 第16条の5) are already outside every fare class in
results.json (src/pipeline.py); this script copies fare.unsold and stats.n_unsold_pairs through and checks
that no unsold pair appears in the minimum-fare pair list, the routes or the ladder.
"""
import heapq
import json
import os
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, "out", "results.json")
JG = os.path.join(ROOT, "data", "junction_graph.json")
SHUYA = os.path.join(ROOT, "research", "shuya_sections.json")
OUT = os.path.join(ROOT, "site", "data", "core.json")

LINE_DISPLAY = {
    "中央東線": "中央本線",
    "中央東線(辰野支線)": "中央本線(辰野支線)",
    "東北線": "東北本線",
    "東北線(尾久経由)": "東北本線(尾久経由)",
    "総武線": "総武本線",
    "総武線(錦糸町-御茶ノ水)": "総武本線(御茶ノ水支線)",
    "東海道線": "東海道本線",
    "東海道線(西大井経由)": "東海道本線(品鶴線)",
    "南武線(浜川崎支線)": "南武支線",
    "信越線(高崎-横川)": "信越本線",
    "信越線(篠ノ井-長野)": "信越本線",
}

LINE_COLORS = {
    "山手線": "#9ACD32", "東海道本線": "#F68B1E", "東海道本線(品鶴線)": "#0067C0",
    "中央本線": "#F15A22", "総武本線": "#FFD400", "総武本線(御茶ノ水支線)": "#FFD400",
    "京葉線": "#C9242F", "武蔵野線": "#F15A22", "南武線": "#FFD400", "南武支線": "#FFD400",
    "横浜線": "#7FC342", "根岸線": "#00B2E5", "横須賀線": "#0067C0", "相模線": "#009793",
    "常磐線": "#00B261", "東北本線": "#F68B1E", "高崎線": "#F68B1E", "埼京線": "#00AC9A",
    "川越線": "#A8A39D", "八高線": "#A8A39D", "青梅線": "#F15A22", "五日市線": "#F15A22",
    "鶴見線": "#FFD400", "成田線": "#00B261", "内房線": "#00B2E5", "外房線": "#DB4028",
    "東金線": "#DB4028", "鹿島線": "#C56E2E", "久留里線": "#00B2E5", "水戸線": "#3A7CC3",
    "両毛線": "#FFD400", "上越線": "#00B3E6", "吾妻線": "#0F5474", "信越本線": "#00AAEE",
    "日光線": "#880022", "烏山線": "#00AF51", "水郡線": "#368C44", "伊東線": "#008803",
    "篠ノ井線": "#F18E41", "大糸線": "#A19FC8", "小海線": "#00A651",
}

# Six 2026-27 all-night sections as waypoint chains on the station graph.
NIGHT = [
    ("山手線", "山手線 全線", ["品川", "渋谷", "新宿", "池袋", "田端", "上野", "東京", "品川"]),
    ("京浜東北・根岸線", "京浜東北・根岸線 桜木町–大宮",
     ["大宮", "南浦和", "赤羽", "田端", "東京", "品川", "川崎", "鶴見", "横浜", "桜木町"]),
    ("中央・総武線各駅停車", "中央・総武線各駅停車 三鷹–千葉",
     ["三鷹", "新宿", "代々木", "御茶ノ水", "秋葉原", "錦糸町", "西船橋", "千葉"]),
    ("中央線快速電車", "中央線快速 三鷹–高尾", ["三鷹", "立川", "八王子", "高尾"]),
    ("横須賀線", "横須賀線 横浜–逗子", ["横浜", "保土ケ谷", "戸塚", "大船", "逗子"]),
    ("総武本線・成田線", "総武本線・成田線 千葉–成田", ["千葉", "佐倉", "成田"]),
]

# Mini graph for the frontier-DP demo (0.1 km). Values are verified below against the network.
# 12 stations / 17 edges: 山手線 + 中央線 + 赤羽 (尾久経由 / 東北線 / 埼京線) + 錦糸町 (総武快速 / 総武緩行).
# Edge order (= processing order) chosen by a search over random orders: frontier <= 5 stations, and at its
# peak the unmerged choices (39) are 3x the merged states (13); merging happens in 12 of the 17 steps.
MINI_NODES = ["東京", "神田", "秋葉原", "御茶ノ水", "代々木", "新宿", "池袋", "田端", "日暮里", "品川", "赤羽", "錦糸町"]
MINI_EDGES = [  # in processing order
    ("田端", "赤羽", 61), ("池袋", "赤羽", 55), ("田端", "日暮里", 13), ("池袋", "田端", 52),
    ("新宿", "池袋", 48), ("秋葉原", "神田", 7), ("日暮里", "赤羽", 76), ("秋葉原", "錦糸町", 34),
    ("日暮里", "秋葉原", 38), ("秋葉原", "御茶ノ水", 9), ("東京", "錦糸町", 48), ("御茶ノ水", "神田", 13),
    ("東京", "品川", 68), ("代々木", "御茶ノ水", 70), ("代々木", "新宿", 7), ("品川", "代々木", 99),
    ("東京", "神田", 13),
]
# Edges that are a specific line rather than the network shortest path between their ends.
MINI_VIA = {("日暮里", "赤羽"): ["日暮里", "尾久", "赤羽"]}
MINI_VB = (640, 430)
MINI_XY = {  # hand-placed schematic coordinates (viewBox MINI_VB)
    "赤羽": (262, 40), "池袋": (112, 140), "田端": (330, 140), "日暮里": (472, 140), "秋葉原": (482, 236),
    "錦糸町": (575, 300), "神田": (482, 310), "東京": (482, 382), "品川": (300, 404), "代々木": (92, 322),
    "新宿": (70, 226), "御茶ノ水": (340, 268),
}

PRIORITY_LABELS = ["東京", "新宿", "大宮", "千葉", "横浜", "八王子", "高崎", "小山", "友部", "水戸", "成田",
                   "銚子", "安房鴨川", "木更津", "茅ケ崎", "我孫子", "新松戸", "立川", "蘇我", "西船橋", "宇都宮",
                   "松本", "長野", "白馬", "甲府", "熱海", "伊東", "浪江", "いわき", "日光", "水上", "黒磯"]


def disp(line):
    return LINE_DISPLAY.get(line, line)


def croute(r, rank=None):
    o = {"id": r["id"], "a": r["a"], "b": r["b"], "t": r["total10"], "d": r["dist10"],
         "fare": r["ticket"], "ic": r["ic"], "st": r["st"], "jn": r["jn"]}
    if rank is not None:
        o["rank"] = rank
    return o


def build_model(names, segs, net):
    """core.json 'model': the hand-made corrections of the model and the size of the network.

    unsold     [a, b, rule reference]            data/unsold_pairs.json
    overrides  [a, b, old km, new km]            data/segment_overrides.json (old km = its old_km, checked against
                                                 the source database data/raw/farert/jrdbNewest.txt when that is
                                                 present, as src/build_data.py does before it applies the override)
    fareCheck  {from, to, yen, yenOld, via, group}   the observed fare that confirms the override (parsed from the
                                                 entries' sources) and the fare the source database's distances
                                                 would give; via = [a, b, old km, new km] of the override the fare's
                                                 route runs over (the entry whose source says it "pins this section
                                                 directly"), group = [from, to, km] of the unchanged total
                                                 (the entries' common "group": "<from>–<to> <km> km")
    suspended  [{from, to, since, until, note}]  data/service_suspensions.json (from / to = end stations of the stretch)
    net        {stations, segments, stationsServed, segmentsServed, segmentsServedNoLtd}: served = at least one train
               of our timetable (both service days 12/31 and 1/1 with their cancellations, plus the night file; after
               the suspension, which src/build_timetable.py has already applied to tt_stops) calls at the station /
               runs over the segment (a non-stop hop covers the segments of its real path, src/sweep.py
               covered_edges).  NoLtd: the same without limited expresses (what the scheduler may ride)."""
    import duckdb
    sys.path.insert(0, os.path.join(ROOT, "src"))
    import schedule as S
    import sweep as W
    D = os.path.join(ROOT, "data")
    U = json.load(open(os.path.join(D, "unsold_pairs.json"), encoding="utf-8"))
    unsold = [[p["pair"][0], p["pair"][1], p["article"]] for p in U["pairs"]]
    O = json.load(open(os.path.join(D, "segment_overrides.json"), encoding="utf-8"))
    con = duckdb.connect()
    overrides = [[o["a"], o["b"], o["old_km"], o["km"]] for o in O["overrides"]]
    # the old km against the source database (parsed only, as src/build_data.py does; skipped without the download)
    import build_data as BD
    if os.path.exists(BD.SRC):
        rows = BD.parse_lines(BD.SRC)
        by = {(r["line"], r["station"] + r["samename"]): r for r in rows}
        for o in O["overrides"]:
            ra, rb = by.get((o["line"], o["a"])), by.get((o["line"], o["b"]))
            if ra is None or rb is None or abs(ra["seq"] - rb["seq"]) != 1 \
                    or abs(round(abs(rb["km"] - ra["km"]), 1) - o["old_km"]) > 1e-9:
                raise SystemExit(f"segment override {o['a']}-{o['b']}: source database length != old_km {o['old_km']}")
    else:
        print(f"[model] {os.path.relpath(BD.SRC, ROOT)} not present: old_km of the overrides taken unchecked",
              file=sys.stderr)
    # the observed fare that confirms the corrected distances (one statement shared by the entries' sources)
    import re
    fc = set()
    for o in O["overrides"]:
        for src in o.get("sources", []):
            m = re.search(r"(\S+) → (\S+), ticket fare (\d+) yen", src)
            m3 = re.search(r"band 16–20 km → IC \d+ / ticket (\d+) yen", src)
            if m:
                fc.add((m.group(1), m.group(2), int(m.group(3)), int(m3.group(1)) if m3 else None))
    if len(fc) != 1 or None in next(iter(fc)):
        raise SystemExit(f"segment overrides: the fare that confirms them is not stated once and completely: {fc}")
    f_from, f_to, f_yen, f_old = next(iter(fc))
    fare_check = {"from": f_from, "to": f_to, "yen": f_yen, "yenOld": f_old}
    pinned = [o for o in O["overrides"] if any("pins this section directly" in x for x in o.get("sources", []))]
    groups = {o.get("group") for o in O["overrides"]}
    gm = re.fullmatch(r"(\S+)–(\S+) ([\d.]+) km", next(iter(groups)) or "") if len(groups) == 1 else None
    if len(pinned) != 1 or gm is None:
        raise SystemExit(f"segment overrides: expected one entry pinned by the fare ({len(pinned)}) and one group "
                         f"'<from>–<to> <km> km' ({groups})")
    if abs(sum(o["km"] for o in O["overrides"]) - float(gm.group(3))) > 1e-9 \
            or abs(sum(o["old_km"] for o in O["overrides"]) - float(gm.group(3))) > 1e-9:
        raise SystemExit(f"segment overrides: the sections do not add up to the group total {gm.group(0)}")
    q = pinned[0]
    fare_check["via"] = [q["a"], q["b"], q["old_km"], q["km"]]
    fare_check["group"] = [gm.group(1), gm.group(2), float(gm.group(3))]
    # the network of this page carries the new value
    idx = {n: i for i, n in enumerate(names)}
    for a, b, _old, new in overrides:
        k = [s for s in segs if {s[0], s[1]} == {idx[a], idx[b]}]
        if len(k) != 1 or k[0][2] != round(new * 10):
            raise SystemExit(f"segment {a}-{b} in out/results.json is {k}, not {new} km")
    SU = json.load(open(os.path.join(D, "service_suspensions.json"), encoding="utf-8"))
    smap = dict(con.execute(f"select station_id, any_value(sid) from '{os.path.join(D, 'parquet', 'tt_station_map.parquet')}' "
                            "group by 1").fetchall())
    suspended = []
    for s in SU["suspensions"]:
        ends = [smap[s["boundary_station_id"]], smap[s["suspended_station_ids"][-1]]]
        suspended.append({"from": ends[0], "to": ends[1], "since": s["period"]["from"], "until": s["period"]["to"],
                          "note": s["section"]})
    # served stations and segments
    snet = S.load_network()
    recs = S.load_records(W.FLAGS["calendar"])
    an, _A, cancels = S.load_night(W.NIGHT)
    ds = S.day_sets_for(recs, W.FLAGS["days"], an, cancels)
    ds_no = [([r for r in rs if "LimitedExpress" not in (r["type"] or "")], off, tag) for rs, off, tag in ds]
    seg_pairs = {frozenset((names[a], names[b])) for a, b, *_ in segs}
    cov = W.covered_edges(snet, ds) & seg_pairs
    cov_no = W.covered_edges(snet, ds_no) & seg_pairs
    calls = {sid for rs, _, _ in ds for r in rs for sid, _a, _d in r["stops"]} & set(names)
    if set(snet.adj) != set(names):
        raise SystemExit("tokyo_segments.parquet and out/results.json have different stations")
    sus_names = {smap[i] for s in SU["suspensions"] for i in s["suspended_station_ids"]}
    if calls & sus_names:
        raise SystemExit(f"a train still calls at a suspended station: {sorted(calls & sus_names)}")
    netm = {"stations": len(names), "segments": len(segs), "stationsServed": len(calls), "segmentsServed": len(cov),
            "segmentsServedNoLtd": len(cov_no)}
    print(f"[model] net {netm}", file=sys.stderr)
    return {"unsold": unsold, "overrides": overrides, "fareCheck": fare_check, "suspended": suspended, "net": netm}


XVAL_LOG = os.path.join(ROOT, "tests", "xval", "RUN_LOG.txt")


def read_xval():
    """The station 5 cross-check figures, read from the log of tests/xval_run_all.sh
    (tests/xval/RUN_LOG.txt, a local work file).  None when the log is absent: the page then hides those items.
    Every figure the page shows must be read here; a log without 'OVERALL: ALL STEPS PASSED' is not used."""
    import re
    if not os.path.exists(XVAL_LOG):
        return None
    t = open(XVAL_LOG, encoding="utf-8").read()
    if "OVERALL: ALL STEPS PASSED" not in t:
        sys.exit("tests/xval/RUN_LOG.txt does not end with 'OVERALL: ALL STEPS PASSED'")
    sec = {}
    for line in t.splitlines():
        if line.startswith('{"section"'):
            d = json.loads(line.split("} [")[0] + "}" if "} [" in line else line)
            sec.setdefault(d["section"], d)
    jl = [json.loads(l) for l in t.splitlines() if l.startswith('{"queries": 5000')]
    m_w = re.search(r"^max_frontier_width (\d+)$", t, re.M)
    sts = re.search(r"random graphs: (\d+), total checks=(\d+), failures=0", t)
    selft = [(int(a), int(b)) for a, b in re.findall(r"selftest: (\d+) graphs, (\d+) queries, 0 failures", t)]
    ilp = [int(x) for x in re.findall(r"^ilp: (\d+) queries, .* no answer: 0", t, re.M)]
    hw = re.search(r'wrong final answers per option set: \{"HiGHS defaults \(as originally shipped\)": (\d+).*\(of (\d+) models\)', t)
    if not (m_w and sts and len(selft) == 2 and len(ilp) == 3 and hw and len(jl) == 1):
        sys.exit("tests/xval/RUN_LOG.txt: a figure of station 5 could not be read")
    rnd = [(int(sts.group(1)), int(sts.group(2)))] + selft + [(sec[k]["graphs"], sec[k]["queries"])
                                                             for k in ("small_python_dfs", "small_cpp_brute", "dense_cpp_brute")]
    for k in ("small_python_dfs", "small_cpp_brute", "dense_cpp_brute"):
        if sec[k]["count_mismatch"] or sec[k]["bulk_mismatch"] or sec[k]["structural_errors"]:
            sys.exit(f"xval section {k} has mismatches")
    sg, rl, pf = sec["station_graph"], sec["relabel"], jl[0]
    if sg["bulk_vs_contracted_brute_mismatch"] or rl["bulk_mismatch"] or not pf["output_identical_1_vs_8_threads"]:
        sys.exit("xval: mismatch in station_graph / relabel / threads")
    threads = [int(m.group(1)) for m in (re.match(r"bulk_(\d+)_threads_wall_s$", k) for k in pf) if m]
    if len(threads) != 1:
        sys.exit("tests/xval/RUN_LOG.txt: thread count of the performance run not read")
    return {"source": "tests/xval/RUN_LOG.txt",
            "maxFrontier": int(m_w.group(1)),
            "msPerQuery": pf["ms_per_query_median"], "perfQueries": pf["queries"],
            "perfThreads": threads[0],
            "randGraphs": sum(g for g, _ in rnd), "randChecks": sum(c for _, c in rnd),
            "ilpQueries": sum(ilp), "highsWrong": int(hw.group(1)), "highsModels": int(hw.group(2)),
            "stationGraphQueries": sg["queries"], "relabel": rl["relabellings"]}


ONEDAY = os.path.join(ROOT, "out", "oneday.json")
# the inputs out/oneday.json must record (src/oneday.py INPUTS): the file's own list must be exactly this set, and every
# sha256 must match the current file (so an edit of src/oneday.py or of the timetable makes the file stale)
ONEDAY_INPUTS = {"data/parquet/tt_trains.parquet", "data/parquet/tt_stops.parquet", "data/parquet/tt_station_map.parquet",
                 "data/parquet/tokyo_segments.parquet", "data/transfer_times.json", "out/routes/mf001.json",
                 "out/routes/mf002.json", "src/schedule.py", "src/oneday.py"}
# VERIFIED FACTS of out/oneday.json (src/oneday.py, reproduced 2026-12-17 against the engine runs of the review of the
# feedback): the build stops if the data say anything else.  Times = minutes after 00:00 of the first operating day.
ONEDAY_PINS = {
    "routes": ["mf001", "mf002"],
    "none_completes": ("day", "ltd"),            # 16 one-day runs (2 routes x 2 directions x 2 calendars x 2), none ends
    # mf001 SaturdayHoliday forward, one day: furthest 松岸 700.1 km, from 北小金 04:52, there at 24:12
    "furthest": {("mf001", "fwd", "SaturdayHoliday"): {"sid": "松岸", "km10": 7001, "dep": 292, "arr": 1452}},
    # ordinary timetable on two days, overnight waiting anywhere: mf001 ends on the second day 15:35 / 16:11
    "two": {("mf001", "fwd", "SaturdayHoliday"): 1440 + 15 * 60 + 35,
            ("mf001", "rev", "SaturdayHoliday"): 1440 + 16 * 60 + 11},
}


def read_oneday(path, names, idx, top):
    """core.json 'oneday' from out/oneday.json (src/oneday.py): can the longest routes be ridden on one ordinary day?

    {source, variants: {day|ltd|two: {days, ltdexp, minTransferScale}},
     routes: [{id, from, to (core station indices), km10, runs: [{dir: fwd|rev, cal: Weekday|SaturdayHoliday,
               day, ltd, two: {ok, i, st, km10, dep, depLatest, arr}}]}]}
    day = one operating day of the ordinary timetable without night trains; ltd = the same with limited expresses
    and halved minimum transfer times; two = ordinary timetable on two consecutive days, waiting overnight allowed
    at any station.  ok = completes the route; i = furthest route position reached (route index in riding order,
    = last when ok), st = its core station index, km10 = distance along the route to it; dep = first departure
    (the earliest-arrival itinerary's), depLatest = latest first departure with the same arrival, arr = arrival at
    i; minutes after 00:00 of the first operating day (>= 1440: after midnight / second day)."""
    import hashlib
    d = json.load(open(path, encoding="utf-8"))
    if d["meta"].get("script") != "src/oneday.py" or set(d["meta"]["inputs"]) != ONEDAY_INPUTS:
        raise SystemExit(f"out/oneday.json records the inputs {sorted(d['meta']['inputs'])}, expected "
                         f"{sorted(ONEDAY_INPUTS)}: rerun .venv/bin/python -I src/oneday.py")
    for f, sha in d["meta"]["inputs"].items():
        h = hashlib.sha256(open(os.path.join(ROOT, f), "rb").read()).hexdigest()
        if h != sha:
            raise SystemExit(f"out/oneday.json is stale ({f} changed since): rerun .venv/bin/python -I src/oneday.py")
    pins = ONEDAY_PINS
    if [r["id"] for r in d["routes"]] != pins["routes"]:
        raise SystemExit(f"oneday: routes {[r['id'] for r in d['routes']]} != {pins['routes']}")
    tops = {r["id"]: r for r in top}
    routes = []
    for r in d["routes"]:
        st = json.load(open(os.path.join(ROOT, "out", "routes", f"{r['id']}.json"), encoding="utf-8"))["stations"]
        if r["id"] not in tops or [names[i] for i in tops[r["id"]]["st"]] != st or tops[r["id"]]["t"] != r["km10"]:
            raise SystemExit(f"oneday: route {r['id']} is not the route of that id in core.json top")
        runs = []
        for x in r["runs"]:
            R = st[::-1] if x["dir"] == "rev" else st
            o = {"dir": x["dir"], "cal": x["cal"]}
            for key in ("day", "ltd", "two"):
                v = x[key]
                if R[v["idx"]] != v["sid"] or v["completes"] != (v["idx"] == len(R) - 1) or \
                        not all(isinstance(v[q], int) for q in ("dep", "depLatest", "arr")):
                    raise SystemExit(f"oneday: {r['id']} {x['dir']} {x['cal']} {key}: inconsistent {v}")
                if key in pins["none_completes"] and v["completes"]:
                    raise SystemExit(f"oneday: VERIFIED FACT broken: {r['id']} {x['dir']} {x['cal']} {key} completes")
                o[key] = {"ok": v["completes"], "i": v["idx"], "st": idx[v["sid"]], "km10": v["km10"],
                          "dep": v["dep"], "depLatest": v["depLatest"], "arr": v["arr"]}
            k = (r["id"], x["dir"], x["cal"])
            f = pins["furthest"].get(k)
            if f is not None and {q: x["day"][q] for q in f} != f:
                raise SystemExit(f"oneday: VERIFIED FACT broken: {k} one day reaches "
                                 f"{ {q: x['day'][q] for q in f} }, expected {f}")
            t = pins["two"].get(k)
            if t is not None and (not x["two"]["completes"] or x["two"]["arr"] != t):
                raise SystemExit(f"oneday: VERIFIED FACT broken: {k} two days: arrival {x['two']['arr']}, expected {t}")
            runs.append(o)
        routes.append({"id": r["id"], "from": idx[r["from"]], "to": idx[r["to"]], "km10": r["km10"], "runs": runs})
    n_one = sum(1 for r in routes for x in r["runs"] for key in pins["none_completes"])
    if n_one != 16:
        raise SystemExit(f"oneday: {n_one} one-day runs, expected 16")
    variants = {k: {"days": v["days"], "ltdexp": v["ltdexp"], "minTransferScale": v["min_transfer_scale"]}
                for k, v in d["meta"]["variants"].items()}
    print(f"[oneday] {n_one} one-day runs, none completes; two days: "
          + ", ".join(f"{r['id']} {x['dir']} {x['cal']} {x['two']['arr']}" for r in routes for x in r["runs"]),
          file=sys.stderr)
    return {"source": "out/oneday.json", "variants": variants, "routes": routes}


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="build the page's core.json")
    ap.add_argument('--out', default=OUT, help='output path (default site/data/core.json)')
    ap.add_argument('--oneday', default=ONEDAY, help='one-day evidence (default out/oneday.json, src/oneday.py)')
    args = ap.parse_args(argv)
    out_path = os.path.abspath(args.out)
    PQD = os.path.join(ROOT, "data", "parquet")
    need = [(RES, "run src/pipeline.py all first"), (JG, "run src/build_graph.py first"),
            (os.path.join(PQD, "tt_station_map.parquet"), "run src/build_timetable.py first"),
            (os.path.join(PQD, "tt_stops.parquet"), "run src/build_timetable.py first"),
            (os.path.join(ROOT, "data", "allnight_official.json"), "run src/build_allnight_official.py first"),
            (os.path.abspath(args.oneday), "run .venv/bin/python -I src/oneday.py first (one-day evidence for the "
             "longest routes; needs out/routes from src/pipeline.py and the timetable of src/build_timetable.py)")]
    miss = [(f, why) for f, why in need if not os.path.exists(f)]
    if miss:
        raise SystemExit("build_site_data: missing input(s):\n" +
                         "\n".join(f"  {os.path.relpath(f, ROOT)}: {why}" for f, why in miss))
    res = json.load(open(RES, encoding="utf-8"))
    net = res["network"]
    st = net["stations"]
    names = [s["sid"] for s in st]
    idx = {n: i for i, n in enumerate(names)}
    lines = [disp(l) for l in net["lines"]]
    segs = net["segments"]

    adj = defaultdict(list)
    segidx = {}
    for k, (a, b, km, li, ch) in enumerate(segs):
        adj[a].append((b, km))
        adj[b].append((a, km))
        segidx[(a, b)] = segidx[(b, a)] = k

    def sp(s, t):
        dist = {s: 0}
        prev = {}
        pq = [(0, s)]
        while pq:
            d, u = heapq.heappop(pq)
            if u == t:
                break
            if d > dist[u]:
                continue
            for v, w in adj[u]:
                nd = d + w
                if nd < dist.get(v, 1 << 60):
                    dist[v] = nd
                    prev[v] = u
                    heapq.heappush(pq, (nd, v))
        path = [t]
        while path[-1] != s:
            path.append(prev[path[-1]])
        return path[::-1], dist[t]

    # ---- night network
    # sections[].st / seg and night.seg = the geographic path of each announced section (the map's band: trains run
    # through every station of it); night.st = the stations where a night train STOPS = the night file's
    # allnight_stations; sections[].pass = path stations no night train serves (JR: 東千葉駅には停車しません; station
    # indices like st, in path order), which is the night file's announced_sections[].missing, checked against path
    # minus served.
    shuya = json.load(open(SHUYA, encoding="utf-8"))
    src = {x["line"]: x for x in shuya if x["season"] == "2026-27" and x["category"] == "allnight"}
    nf = json.load(open(os.path.join(ROOT, "data", "allnight_official.json"), encoding="utf-8"))
    served = set(nf["allnight_stations"])
    ann = {a["section"]: a for a in nf["announced_sections"]}
    if set(ann) != {label for _k, label, _w in NIGHT} or len(ann) != len(nf["announced_sections"]):
        raise SystemExit(f"night: announced_sections of data/allnight_official.json {sorted(ann)} are not the six "
                         f"sections of this page {[label for _k, label, _w in NIGHT]}")
    night_sections = []
    night_st, night_seg = set(), set()
    for key, label, wps in NIGHT:
        path = [idx[wps[0]]]
        km = 0
        for u, v in zip(wps, wps[1:]):
            p, d = sp(idx[u], idx[v])
            path += p[1:]
            km += d
        sg = [segidx[(path[i], path[i + 1])] for i in range(len(path) - 1)]
        s = src[key]
        a = ann[label]
        pnames = [names[i] for i in dict.fromkeys(path)]
        if set(pnames) != set(a["stations"]):
            raise SystemExit(f"night: {label}: path on the network {sorted(set(pnames) - set(a['stations']))} / JR's "
                             f"station list {sorted(set(a['stations']) - set(pnames))} differ")
        pas = [n for n in pnames if n in set(a["missing"])]
        if set(pas) != set(a["missing"]) or set(pas) != {n for n in pnames if n not in served}:
            raise SystemExit(f"night: {label}: stations passed without a stop: announced_sections.missing "
                             f"{a['missing']} != path minus allnight_stations "
                             f"{[n for n in pnames if n not in served]}")
        night_sections.append({"line": key, "label": label, "from": s["from"], "to": s["to"],
                               "window": s["window"], "km10": km, "st": path, "seg": sg, "pass": [idx[n] for n in pas]})
        night_st.update(i for i in path if names[i] in served)
        night_seg.update(sg)
        print(f"[night] {label}: {len(path)} stations, {km/10:.1f} km, passed without a stop: {pas or '-'} : "
              + " ".join(names[i] for i in path), file=sys.stderr)
    got = {names[i] for i in night_st}
    if got != served:
        raise SystemExit(
            f"night: the stations served on the six announced sections ({len(got)}) differ from the night file's "
            f"allnight_stations ({len(served)}): only in the sections {sorted(got - served)}, only in "
            f"allnight_stations {sorted(served - got)}.  (The {len(nf.get('allnight_stations_outside_announced', []))} "
            f"青梅線 stations served outside the announced sections, allnight_stations_outside_announced, are kept "
            f"separately on purpose and belong to neither set.)")
    print(f"[night] {len(night_st)} all-night stations (= allnight_stations), {len(night_seg)} segments; passed "
          f"without a stop: {[names[i] for s in night_sections for i in s['pass']]}", file=sys.stderr)

    # ---- junction graph
    jg = json.load(open(JG, encoding="utf-8"))
    jnodes = [idx[n] for n in jg["nodes"]]
    chains = []
    for c in jg["chains"]:
        chains.append({"p": c["p"], "q": c["q"], "len": c["len"], "lines": [disp(l) for l in c["lines"]],
                       "chiho": c["chiho"], "st": [idx[s["name"]] for s in c["stations"]]})
    # dead-end branches: chains removed by iterative leaf pruning (outside the 2-core)
    deg = defaultdict(int)
    for c in chains:
        deg[c["p"]] += 1
        deg[c["q"]] += 1
    alive = [True] * len(chains)
    changed = True
    while changed:
        changed = False
        for k, c in enumerate(chains):
            if alive[k] and (deg[c["p"]] == 1 or deg[c["q"]] == 1):
                alive[k] = False
                deg[c["p"]] -= 1
                deg[c["q"]] -= 1
                changed = True
    for k, c in enumerate(chains):
        c["dead"] = not alive[k]
    node_deg = defaultdict(int)
    for c in jg["chains"]:
        node_deg[c["p"]] += 1
        node_deg[c["q"]] += 1
    n_end = sum(1 for k in range(len(jnodes)) if node_deg[k] == 1)
    n_jct = len(jnodes) - n_end
    cycles = len(chains) - len(jnodes) + 1

    # ---- mini graph check
    mini_edges = []
    for u, v, km in MINI_EDGES:
        via = MINI_VIA.get((u, v))
        if via:
            d = 0
            for x, y in zip(via, via[1:]):
                d += next(w for z, w in adj[idx[x]] if z == idx[y])
        else:
            _, d = sp(idx[u], idx[v])
        flag = "" if d == km else f"  (network shortest {d})"
        if flag:
            print(f"[mini] {u}-{v} {km}{flag}", file=sys.stderr)
        mini_edges.append([MINI_NODES.index(u), MINI_NODES.index(v), km])
    mini = {"nodes": MINI_NODES, "xy": [MINI_XY[n] for n in MINI_NODES], "vb": MINI_VB, "edges": mini_edges,
            "s": 0, "t": 1}

    # ---- min-fare results
    mf = res["minfare"]
    routes = mf["routes"]
    top = [croute(r, k + 1) for k, r in enumerate(routes[:40])]
    by_pair = {}
    for r in routes:
        by_pair.setdefault((r["a"], r["b"]), r)
    pair_routes = []
    for k, p in enumerate(mf["pair_best"][:25]):
        r = by_pair.get((p["a"], p["b"]))
        if r is None:
            print("[warn] missing route for pair", p, file=sys.stderr)
            continue
        o = croute(r)
        o["pairRank"] = k + 1
        pair_routes.append(o)

    unsold = {frozenset((u["a"], u["b"])) for u in res["fare"].get("unsold", [])}
    assert len(unsold) == res["stats"].get("n_unsold_pairs", 0)
    used = [frozenset((names[p["a"]], names[p["b"]])) for p in mf["pair_best"]]
    used += [frozenset((names[r["a"]], names[r["b"]])) for r in routes]
    used += [frozenset((names[r["a"]], names[r["b"]])) for row in res["ladder"] for r in row.get("routes", [])]
    assert not unsold & set(used), "an unsold pair is in a fare class"

    ladder = []
    for row in res["ladder"]:
        o = {k: row[k] for k in ("ticket", "ic", "best10", "best_exact10", "n_pairs", "frontier")}
        if row.get("frontier") and row.get("routes"):
            o["route"] = croute(row["routes"][0])
            o["second10"] = row["routes"][1]["total10"] if len(row["routes"]) > 1 else None
            o["alt"] = [[r["a"], r["b"]] for r in row["routes"] if (r["a"], r["b"]) != (row["routes"][0]["a"], row["routes"][0]["b"])]
        ladder.append(o)

    model = build_model(names, segs, net)
    oneday = read_oneday(os.path.abspath(args.oneday), names, idx, top)

    core = {
        "model": model,
        "meta": {"generated_at": res["meta"]["generated_at"], "source": "out/results.json",
                 "units": "km10 = 0.1 km"},
        "st": {
            "name": names,
            "yomi": [s["yomi"] for s in st],
            "lat": [round(s["lat"], 5) for s in st],
            "lng": [round(s["lng"], 5) for s in st],
            "deg": [s["deg"] for s in st],
        },
        "seg": segs,
        "lines": lines,
        "lineColors": LINE_COLORS,
        "priorityLabels": [idx[n] for n in PRIORITY_LABELS if n in idx],
        "fare": res["fare"],
        "stats": {**res["stats"], "n_jnodes": len(jnodes), "n_chains": len(chains),
                  "n_junctions": n_jct, "n_deadends": n_end, "n_cycles": cycles, "xval": read_xval()},
        "minfare": {
            "ticket": mf["ticket"], "ic": mf["ic"], "n_pairs": mf["n_pairs"],
            "champion_pair_count": int(mf["champion_pair_count"]),
            "all_pairs_count": int(mf["all_pairs_count"]),
            "within": mf.get("within"),
            "pair_best": mf["pair_best"][:60],
            "families": mf["families"][:12],
        },
        "champion": top[0],
        "top": top,
        "pairRoutes": pair_routes,
        "ladder": ladder,
        "jgraph": {"nodes": jnodes, "chains": chains},
        "night": {"sections": night_sections, "st": sorted(night_st), "seg": sorted(night_seg)},
        "mini": mini,
        "oneday": oneday,
    }
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(core, f, ensure_ascii=False, separators=(",", ":"))
    print(f"wrote {out_path}: {os.path.getsize(out_path)/1024:.0f} KB; jnodes {len(jnodes)} = {n_jct} junctions + "
          f"{n_end} dead ends, {len(chains)} chains, {cycles} cycles, "
          f"{sum(c['dead'] for c in chains)} dead-end chains", file=sys.stderr)


if __name__ == "__main__":
    main()
