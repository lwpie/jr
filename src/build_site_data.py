#!/usr/bin/env python3
"""Build site/data/core.json for the explainer page from out/results.json.

Usage:  .venv/bin/python -I src/build_site_data.py

Inputs : out/results.json, data/junction_graph.json, research/shuya_sections.json
Output : site/data/core.json (compact; consumed by site/js/app.js)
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


def main():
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
    shuya = json.load(open(SHUYA, encoding="utf-8"))
    src = {x["line"]: x for x in shuya if x["season"] == "2026-27" and x["category"] == "allnight"}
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
        night_sections.append({"line": key, "label": label, "from": s["from"], "to": s["to"],
                               "window": s["window"], "km10": km, "st": path, "seg": sg})
        night_st.update(path)
        night_seg.update(sg)
        print(f"[night] {label}: {len(path)} stations, {km/10:.1f} km : "
              + " ".join(names[i] for i in path), file=sys.stderr)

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

    ladder = []
    for row in res["ladder"]:
        o = {k: row[k] for k in ("ticket", "ic", "best10", "best_exact10", "n_pairs", "frontier")}
        if row.get("frontier") and row.get("routes"):
            o["route"] = croute(row["routes"][0])
            o["second10"] = row["routes"][1]["total10"] if len(row["routes"]) > 1 else None
            o["alt"] = [[r["a"], r["b"]] for r in row["routes"] if (r["a"], r["b"]) != (row["routes"][0]["a"], row["routes"][0]["b"])]
        ladder.append(o)

    core = {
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
                  "n_junctions": n_jct, "n_deadends": n_end, "n_cycles": cycles},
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
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(core, f, ensure_ascii=False, separators=(",", ":"))
    print(f"wrote {OUT}: {os.path.getsize(OUT)/1024:.0f} KB; jnodes {len(jnodes)} = {n_jct} junctions + "
          f"{n_end} dead ends, {len(chains)} chains, {cycles} cycles, "
          f"{sum(c['dead'] for c in chains)} dead-end chains", file=sys.stderr)


if __name__ == "__main__":
    main()
