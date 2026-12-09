# Independent verification of `src/variant_turnback.py` (turn-back specials, 折り返し乗車の特例)

Verified on 2026-12-08 against the outputs written at 12:47 UTC (`rules_sha b32c749fe2ba76078e524bea`, which is the
hash of the current `data/turnback_rules.json`, version `2026-12-08-draft2`).

**Verdict: every published number is confirmed.** 84 checks, 0 failures. No bug was found in the numbers; nothing
in `src/variant_turnback.py` was changed. Four things need attention before publication (section 7): one spec
deviation (the "top 10" lists are per pair, not the 10 best routes), one reading that changes a ladder value if it
is taken literally (two articles for one excursion at 東神奈川), a caveat on the `exact = False` rows of the
parquet, and two inaccurate sentences in the implementer's summary.

## 1. What was written for the verification

| file | role |
|---|---|
| `tests/verify/tb_lib.py` | own reader of `data/turnback_rules.json`, own matcher (both riding directions, `^`/`$`), option/apex rules, `pre_section`, forbid condition, own bound on the total bonus, own passing-train flags. Imports nothing from `src/`. |
| `tests/verify/brute_tb.cpp` | exhaustive path enumerator with direct scoring. No frontier DP, no variant graphs, no big-M, no subset enumeration. Mode `pairs`: all simple A-B paths of given pairs. Mode `all`: every simple path between the 101 kept stations (junctions + rule stations). |
| `tests/verify/check_variant_turnback.py` | driver; prints PASS/FAIL. Log: `tests/verify/work/tb_full.log`, machine-readable results: `tests/verify/work/tb/verify_result.json`, exact values of all 281,625 pairs: `tests/verify/work/tb/exact_all_pairs.json`. |

Run: `.venv/bin/python -I tests/verify/check_variant_turnback.py` (11 min with the cached all-pairs table; the
table itself took 46 min wall / 13,854 CPU-s on the shared 8-core machine; `--skip-all` skips it).

Three independent routes to the same numbers were used:

1. **Exhaustive DFS** (`brute_tb`): every simple path is enumerated and scored. Independent of the solver.
2. **kbest certificate**: `build/solver kbest` on the *original* `data/sgraph.txt`, each path scored by the Python
   scorer; a value is certified when `L_K + BMAX(pair, cfg) <= best found` (any path not enumerated is no longer
   than `L_K` and cannot gain more than `BMAX`). Independent of the forced-variant trick.
3. **All-pairs table** (`brute_tb all`): 92,891,328,412 simple paths between kept stations, giving the exact value
   of every station pair in every cfg. Independent of the solver, of bounds and of the ladder pruning.

Reading used for "claimed turn-backs": at most one claimed instance per junction station (the largest). This is what
the implementer's numbers follow; see 7.2 for the one place where it matters.

## 2. Setup and static 'pass' flags (task item 5)

- Own station order and segment list (from `tokyo_segments.parquet`) equal `station_index.parquet` and
  `data/sgraph.txt`: 751 stations, 782 segments, 2506.2 km.
- Timetable: `SaturdayHoliday`, 1,695 distinct hops between consecutive stops, 0 stop records outside the graph,
  4 hops without a unique shortest path (ignored). A hop passes J when J is strictly inside its unique shortest path.

| instance | junction | non-ltd hops | ltd hops | stops at J | (i) non-ltd | (ii) incl. ltd | implementer |
|---|---|---|---|---|---|---|---|
| 160-4-kanda | 神田 | 337 | 116 | 1427 | yes | yes | same |
| 160-4-yoyogi | 代々木 | 854 | 111 | 919 | yes | yes | same |
| 160-4-higashikanagawa | 東神奈川 | 555 | 50 | 795 | yes | yes | same |
| 160-4-kuragano | 倉賀野 | 0 | 6 | 169 | no | yes | same |
| 160-4-shimmaebashi | 新前橋 | 0 | 0 | 182 | no | no | same |
| 160-4-shiojiri | 塩尻 | 0 | 0 | 0 | no | no | same |

Examples: 上野→東京 passes 神田 (168 non-ltd + 33 ltd), 新宿→四ツ谷 passes 代々木 (248 non-ltd),
横浜→新川崎 passes 東神奈川 (125 non-ltd), 熊谷→高崎 passes 倉賀野 (3 ltd only). 塩尻 has no stop record at all in the
timetable data, so its flag is a data gap, not a statement about real trains.

- Own bound on the total bonus (exhaustive search over instance sets that satisfy only necessary co-occurrence
  conditions): 48.0 km (forbid) and 54.2 km (allow), equal to the implementer's BMAX in all four cfgs.
- Own scorer self-test on 19 hand-made routes (anchors in both directions, `^...$`, apex rules for `turn_at any`,
  compound rule, forbid, grey grade, two articles at one junction): pass.

## 3. Route files (task item 1)

All 174 files in `out/routes_turnback/` (40 minimum-fare, 134 ladder champions; 196 claimed turn-backs) were
re-scored from scratch: simple path, adjacent stations, end points, `total10` from segment lengths, `n_stations`,
`direct10`, `fare_ticket`, every claimed `iid@apex` is a usable option of that route with the stated `extra10`,
junction and section, forbid condition, no two claims at one junction, `ridden10` arithmetic, and
**`ridden10` equals the best value my scorer finds for that route under its cfg**. 0 errors. The top lists and
ladder champions in `out/variant_turnback.json` refer to these files consistently.

Simple-path champion route `out/routes/mf001.json` (北小金-馬橋, 1035.4 km), own scoring:

| cfg | claimable on the champion route | its ridden | implementer |
|---|---|---|---|
| a-forbid, grey-forbid | 160-2-1 at 鶯谷 / 上野 / 御徒町 | 1041.0 km | 1041.0 |
| a-allow, grey-allow | 160-2-1 (any apex up to 東京), 160-4-kanda@東京 | 1049.6 km | 1049.6 |

The forbid winner is exactly the route of `mf001.json`; the allow winner is exactly the route of `mf002.json`
(1035.1 km), which additionally runs 原宿-代々木-千駄ケ谷 and so picks up 160-4-yoyogi.

## 4. Minimum fare, 607 pairs (task items 2 and 3)

**Exhaustive.** 2,322,965,083 simple paths enumerated and scored (109 s).
Exhaustive `longest10` equals `pairs.parquet` for all 607 pairs. For all 607 pairs and all four cfgs the exhaustive
best `ridden10` equals `pairs_turnback.ridden10` (2,428 values, 0 mismatches), and the reported `route10` is the
length of an exhaustive maximiser in every case. The C++ scorer and the Python scorer agree on all 2,428 maximising
paths.

**kbest certificates.** Attempted and closed for all 607 pairs x 4 cfgs = 2,428 (1,774 with K = 2,000, 82 with
K = 16,000, 572 by complete enumeration: 143 pairs have a single path). Every certified value equals the
reported value and the exhaustive value; no kbest path beats a reported value. `BMAX(pair, cfg)` is my own per-pair
bound (instances whose anchors, interior stations or off-route stations are incompatible with the two end points
are dropped). 44 of the 607 pairs have an end point that is a terminus anchor of some instance (品川, 大川, 尾久,
新子安, 新川崎, 日暮里, 東神奈川, 武蔵白石, 鶯谷, 鶴見; 羽沢横浜国大 has no minimum-fare pair); all are covered.

Sample (km; rank = rank among the 607 pairs in that cfg):

| pair | cfg | rank | K | L_1 | L_K | BMAX(pair) | L_K+BMAX | best found | reported | claims of the best |
|---|---|---|---|---|---|---|---|---|---|---|
| 北小金-馬橋 | a-forbid | 1 | 2000 | 1035.4 | 999.9 | 31.2 | 1031.1 | 1041.0 | 1041.0 | 160-2-1@御徒町 |
| 北小金-馬橋 | a-allow | 1 | 2000 | 1035.4 | 999.9 | 37.4 | 1037.3 | 1050.7 | 1050.7 | 160-2-1@東京, 160-4-kanda@東京, 160-4-yoyogi@新宿 |
| 北小金-馬橋 | grey-forbid | 1 | 2000 | 1035.4 | 999.9 | 31.2 | 1031.1 | 1041.0 | 1041.0 | 160-2-1@御徒町 |
| 北小金-馬橋 | grey-allow | 1 | 2000 | 1035.4 | 999.9 | 37.4 | 1037.3 | 1050.7 | 1050.7 | 160-2-1@東京, 160-4-kanda@東京, 160-4-yoyogi@新宿 |
| 三河島-鶯谷 | a-forbid | 12 | 2000 | 1018.5 | 984.0 | 22.2 | 1006.2 | 1018.5 | 1018.5 | - |
| 三河島-鶯谷 | a-allow | 2 | 2000 | 1018.5 | 984.0 | 37.4 | 1021.4 | 1031.5 | 1031.5 | 160-2-1@東京, 160-4-yoyogi@新宿 |
| 川崎新町-矢向 | a-forbid | 2 | 2000 | 1019.5 | 981.5 | 31.2 | 1012.7 | 1019.5 | 1019.5 | - |
| 川崎新町-矢向 | a-allow | 69 | 2000 | 1019.5 | 981.5 | 37.4 | 1018.9 | 1022.4 | 1022.4 | 160-2-1@東京, 160-4-kanda@東京 |
| 原宿-新宿 | a-forbid | 263 | 2000 | 1010.5 | 980.6 | 29.8 | 1010.4 | 1015.7 | 1015.7 | 160-2-1@御徒町 |
| 原宿-新宿 | a-allow | 3 | 2000 | 1010.5 | 980.6 | 37.4 | 1018.0 | 1025.7 | 1025.7 | 160-2-1@東京, 160-4-kanda@東京, 160-4-yoyogi@新宿 |
| 新子安-東神奈川 | a-forbid | 207 | 2000 | 1016.2 | 982.1 | 17.0 | 999.1 | 1016.2 | 1016.2 | - |
| 新子安-東神奈川 | a-allow | 4 | 2000 | 1016.2 | 982.1 | 33.8 | 1015.9 | 1025.6 | 1025.6 | 160-2-7e@横浜, 160-4-yoyogi@新宿 |
| 大川-新芝浦 | a-forbid | 4 | 2000 | 1018.1 | 980.8 | 32.4 | 1013.2 | 1019.3 | 1019.3 | 160-2-8a@安善 |
| 大川-新芝浦 | a-allow | 5 | 2000 | 1018.1 | 980.8 | 38.6 | 1019.4 | 1025.5 | 1025.5 | 160-2-1@東京, 160-2-8a@安善, 160-4-kanda@東京 |
| 品川-大井町 | a-forbid | 164 | 2000 | 1016.0 | 977.6 | 31.2 | 1008.8 | 1016.5 | 1016.5 | 160-2-1@御徒町, 160-2-3e@大崎 |
| 品川-大井町 | a-allow | 7 | 2000 | 1016.0 | 977.6 | 37.4 | 1015.0 | 1025.1 | 1025.1 | 160-2-1@東京, 160-2-3e@大崎, 160-4-kanda@東京 |
| 国道-鶴見 | a-forbid | 166 | 2000 | 1016.4 | 979.1 | 31.2 | 1010.3 | 1016.4 | 1016.4 | - |
| 国道-鶴見 | a-allow | 53 | 2000 | 1016.4 | 979.1 | 37.4 | 1016.5 | 1022.6 | 1022.6 | 160-2-1@東京, 160-4-kanda@東京 |
| 大崎-高輪ゲートウェイ | a-forbid | 57 | 2000 | 1017.3 | 986.7 | 27.2 | 1013.9 | 1017.3 | 1017.3 | - |
| 大崎-高輪ゲートウェイ | grey-forbid | 52 | 2000 | 1017.3 | 986.7 | 27.2 | 1013.9 | 1017.4 | 1017.4 | oku-grey-w@上野 |
| 大崎-高輪ゲートウェイ | a-allow | 154 | 16000 | 1017.3 | 958.7 | 37.4 | 996.1 | 1021.6 | 1021.6 | 160-2-3@大崎, 160-4-yoyogi@新宿 |
| 浅草橋-神田 | a-forbid | 320 | 2000 | 1008.4 | 982.5 | 27.2 | 1009.7 | 1015.1 | 1015.1 | 160-2-1@秋葉原 |
| 浅草橋-神田 | a-allow | 312 | 2000 | 1008.4 | 982.5 | 34.8 | 1017.3 | 1019.4 | 1019.4 | 160-2-1@東京 |
| 日暮里-鶯谷 | a-forbid | 55 | 2000 | 1017.3 | 978.3 | 22.2 | 1000.5 | 1017.3 | 1017.3 | - |
| 日暮里-鶯谷 | grey-allow | 328 | 2000 | 1017.3 | 978.3 | 30.2 | 1008.5 | 1018.7 | 1018.7 | 160-4-yoyogi@新宿 |
| 大口-東神奈川 | a-forbid | 448 | 2000 | 980.7 | 943.0 | 20.6 | 963.6 | 984.3 | 984.3 | 160-2-7f@横浜 |
| 大口-東神奈川 | a-allow | 463 | 2000 | 980.7 | 943.0 | 33.8 | 976.8 | 985.8 | 985.8 | 160-2-1@東京, 160-4-kanda@東京 |
| 東神奈川-横浜 | a-allow | 143 | 2000 | 1016.6 | 982.5 | 33.8 | 1016.3 | 1021.7 | 1021.7 | 160-2-1@東京, 160-4-kanda@東京 |
| 尾久-日暮里 | a-forbid | 403 | 2000 | 1010.2 | 969.5 | 22.2 | 991.7 | 1010.2 | 1010.2 | - |
| 尾久-日暮里 | a-allow | 419 | 2000 | 1010.2 | 969.5 | 25.8 | 995.3 | 1011.6 | 1011.6 | 160-4-yoyogi@新宿 |
| 大川-武蔵白石 | a-forbid | 520 | 1 (all) | 1.0 | 1.0 | 31.2 | - | 2.2 | 2.2 | 160-2-8b@安善 |

(All 2,428 minimum-fare certificates and the 14 ladder certificates of section 5 are in
`tests/verify/work/tb/verify_result.json`.)

**Global check on `pairs_turnback.parquet`** (139,106 rows = 35,938 / 33,615 / 35,938 / 33,615 per cfg): pair
metadata equals `pairs.parquet`; `ridden10 >= longest10`; `extra10 = ridden10 - route10`; `route10 <= longest10`;
`extra10` equals the sum of the listed options; forbid <= allow and a <= grey wherever both rows are exact; all
minimum-fare rows are flagged exact. 0 violations. In every cfg 北小金-馬橋 is the unique maximum over the 607
minimum-fare rows: 1041.0 km (forbid; runner-up 川崎新町-矢向 1019.5) and 1050.7 km (allow; runner-up 三河島-鶯谷
1031.5). The implementer's top-10 lists (pairs and values) are reproduced from the exhaustive values.

## 5. Fare ladder (task item 4)

- The reported ladder equals the cumulative maximum of the parquet rows (plus `longest10` of pairs that were not
  evaluated) at all 42 levels in all four cfgs; every reported champion pair has the level's value and a fare not
  above the level.
- **Pruning argument:** with my own BMAX (48.0 / 54.2 km) no pair with `longest10 + BMAX > reported best of its
  level` is missing from the parquet (35,331 / 33,008 / 35,331 / 33,008 ladder pairs evaluated; 0 missing).
- **kbest certificates on ladder champions** (three levels per cfg, plus the one forbid level that claims a
  turn-back), all closed and equal to the reported pair value:

| level | pair | cfg | K | L_1 | L_K | BMAX(pair) | best found | reported | claims |
|---|---|---|---|---|---|---|---|---|---|
| 200 | 本千葉-浜野 | a-forbid, grey-forbid | 16000 | 1049.0 | 994.5 | 31.2 | 1049.0 | 1049.0 | - |
| 200 | 本千葉-浜野 | a-allow, grey-allow | 2000 | 1049.0 | 1019.3 | 37.4 | 1057.2 | 1057.2 | 160-2-1@東京, 160-4-kanda@東京 |
| 210 | 国道-桜木町 | a-forbid, grey-forbid | 2000 | 1073.7 | 1012.4 | 31.2 | 1077.3 | 1077.3 | 160-2-7c@横浜 |
| 3190 | 川岸-片倉 | a-forbid, grey-forbid | 2000 | 1214.7 | 1180.6 | 31.2 | 1214.7 | 1214.7 | - |
| 3190 | 川岸-片倉 | a-allow, grey-allow | 2000 | 1214.7 | 1180.6 | 37.4 | 1219.8 | 1219.8 | 160-2-1@東京, 160-4-kanda@東京 |
| 9570 | 浪江-長野 | a-forbid, grey-forbid | 2000 | 1427.6 | 1385.5 | 31.2 | 1427.6 | 1427.6 | - |
| 9570 | 浪江-長野 | a-allow, grey-allow | 2000 | 1427.6 | 1385.5 | 37.4 | 1434.1 | 1434.1 | 160-2-1@東京, 160-4-kanda@東京 |

- **Complete re-derivation without solver, bounds or pruning.** `brute_tb all` enumerated 92,891,328,412 simple
  paths between the 101 kept stations (72,094,168,704 of them match at least one instance) and stored, per ordered
  pair and per (first chain, last chain), the best `length + bonus` for the four cfgs and the four terminus modes.
  The exact value of every one of the 281,625 station pairs follows from this table (a station inside a chain
  leaves through one of the two chain ends; its chain is excluded as first/last chain). Checks:
  - the table is symmetric under path reversal (10,100 ordered pairs);
  - table values equal the per-pair exhaustive DFS on all 607 minimum-fare pairs and on 267 further pairs (random
    pairs, pairs with a gain, pairs with anchored end points, every ladder champion pair; 2,889,688,615 paths);
  - **all 139,106 parquet rows**: every `exact = True` row equals the exhaustive value (2,753 / 1,479 / 2,742 / 789
    rows per cfg), every `exact = False` row is <= the exhaustive value;
  - **own ladder from all 281,625 pairs equals the reported ladder at all 42 levels in all four cfgs**, and every
    reported champion pair attains the level value.

Own ladder (km), identical to `out/variant_turnback.json`:

| ticket | simple | a-forbid = grey-forbid | a-allow = grey-allow |
|---|---|---|---|
| 160 | 1035.4 | 1041.0 | 1050.7 |
| 200 | 1049.0 | 1049.0 | 1057.2 |
| 210, 220 | 1075.7 | 1077.3 | 1080.7 |
| 260 | 1078.7 | 1078.7 | 1092.4 |
| 350 | 1083.6 | 1083.6 | 1092.4 |
| 440 | 1087.8 | 1087.8 | 1092.8 |
| 530 | 1089.8 | 1089.8 | 1094.8 |
| 620 | 1089.8 | 1089.8 | 1097.2 |
| 720 | 1089.8 | 1089.8 | 1103.2 |
| 810 | 1093.1 | 1093.1 | 1108.7 |
| 910 | 1098.3 | 1098.3 | 1113.9 |
| 1040, 1230 | 1100.3 | 1100.3 | 1115.9 |
| 1410 | 1114.7 | 1114.7 | 1118.3 |
| 1600 | 1123.8 | 1123.8 | 1127.4 |
| 1790, 1980 | 1125.8 | 1125.8 | 1129.4 |
| 2090 | 1132.7 | 1132.7 | 1137.8 |
| 2420 | 1153.8 | 1153.8 | 1158.9 |
| 2750 | 1170.9 | 1170.9 | 1176.0 |
| 3190 | 1214.7 | 1214.7 | 1219.8 |
| 3520 | 1231.4 | 1231.4 | 1236.5 |
| 3850 | 1248.4 | 1248.4 | 1257.1 |
| 4180 | 1262.7 | 1262.7 | 1267.8 |
| 4620 | 1282.5 | 1282.5 | 1287.6 |
| 5060 | 1296.8 | 1296.8 | 1301.9 |
| 5390 | 1313.2 | 1313.2 | 1321.9 |
| 5720 | 1322.4 | 1322.4 | 1331.1 |
| 5940 | 1339.4 | 1339.4 | 1339.4 |
| 6270 | 1342.3 | 1342.3 | 1345.7 |
| 6600 | 1346.3 | 1346.3 | 1352.8 |
| 6930 | 1353.3 | 1353.3 | 1359.8 |
| 7260 | 1368.1 | 1368.1 | 1374.6 |
| 7480 - 8690 | 1385.4 | 1385.4 | 1391.9 |
| 9020 | 1399.9 | 1399.9 | 1406.4 |
| 9350 | 1420.4 | 1420.4 | 1426.9 |
| 9570 | 1427.6 | 1427.6 | 1434.1 |

Side facts from the exhaustive values (all 281,625 pairs): pairs whose ridden distance exceeds `longest10`:
91,873 (a-forbid), 96,213 (grey-forbid), 255,267 (a-allow), 255,331 (grey-allow); largest gain for one pair
29.8 km (forbid, 羽沢横浜国大-鶴見: the 8.8 km direct ride plus the compound rule) and 34.9 km (allow,
羽沢横浜国大-鴨居).

## 6. The 10 best distinct routes at the minimum fare

The task asked for the "top 10 distinct routes" of each cfg. The implementer exported the best route of each of
the 10 best *pairs*. The 10 best *routes* are all routes of 北小金-馬橋 (own enumeration; the list is complete
because no path that was not enumerated can exceed 1031.1 km under forbid / 1037.3 km under allow):

| # | a-forbid = grey-forbid: ridden (route), claims | a-allow = grey-allow: ridden (route), claims |
|---|---|---|
| 1 | 1041.0 (1035.4) 160-2-1@御徒町 | 1050.7 (1035.1) 160-2-1@東京, 160-4-kanda@東京, 160-4-yoyogi@新宿 |
| 2 | 1040.7 (1035.1) 160-2-1@御徒町 | 1049.6 (1035.4) 160-2-1@東京, 160-4-kanda@東京 |
| 3 | 1039.9 (1034.3) 160-2-1@御徒町 | 1049.6 (1034.0) 160-2-1@東京, 160-4-kanda@東京, 160-4-yoyogi@新宿 |
| 4 | 1039.6 (1034.0) 160-2-1@御徒町 | 1048.1 (1033.9) 160-2-1@東京, 160-4-kanda@東京 |
| 5 | 1039.6 (1034.0) 160-2-1@御徒町 | 1047.0 (1034.0) 160-2-1@東京, 160-4-yoyogi@新宿 |
| 6 | 1039.5 (1033.9) 160-2-1@御徒町 | 1046.9 (1031.3) 160-2-1@東京, 160-4-kanda@東京, 160-4-yoyogi@新宿 |
| 7 | 1038.5 (1032.9) 160-2-1@御徒町 | 1046.3 (1030.7) 160-2-1@東京, 160-4-kanda@東京, 160-4-yoyogi@新宿 |
| 8 | 1038.4 (1032.8) 160-2-1@御徒町 | 1045.9 (1034.3) 160-2-1@東京 |
| 9 | 1036.9 (1031.3) 160-2-1@御徒町 | 1045.9 (1032.9) 160-2-1@東京, 160-4-yoyogi@新宿 |
| 10 | 1036.6 (1031.0) 160-2-1@御徒町 | 1045.2 (1031.0) 160-2-1@東京, 160-4-kanda@東京 |

The implementer's 10th entry is 1018.6 km (forbid, 八丁畷-矢向) and 1024.6 km (allow, 大川-浅野): correct as the
10th best *pair*, but not the 10th best route.

## 7. Findings

### 7.1 Spec deviation: "top 10" is per pair
`minfare.<cfg>.top` in `out/variant_turnback.json` and `tb_<cfg>_001..010.json` are the best route of each of the
10 best pairs. Each entry is correct, but a page that labels them "top 10 routes" would be wrong: routes 2-10 by
ridden distance all belong to 北小金-馬橋 (section 6). Either label the list "top 10 pairs" or export the route list.

### 7.2 Two articles for the same excursion are counted once; the literal formula would count twice
160-2-7c (and 160-2-6c) and 160-4-higashikanagawa can match the same route and both describe the excursion
東神奈川→横浜→東神奈川. These are the only instance pairs that can match one route together while overlapping in an
interior pattern station (checked generically). The implementer counts the excursion once (options that share an
interior pattern station are incompatible); so do I. The task text read literally ("claimable iff its pattern
occurs", "sum over claimed turn-backs") would add 3.6 km a second time:
- minimum fare: 15 of 607 pairs under forbid (for example 中山-十日市場 987.7 instead of 984.1 km), none under
  allow; the top 10 is unaffected;
- ladder: the 210/220 yen champions (国道-桜木町 under forbid, 国道-横浜 under allow) match both articles, so the
  literal reading would give 1080.9 and 1084.3 km instead of 1077.3 and 1080.7 km.
Counting once is the physically meaningful reading and should be stated on the page.

### 7.3 `exact = False` rows of `pairs_turnback.parquet` are lower bounds, often far below the pair's optimum
This is as flagged, but it is most of the table: 33,185 / 32,136 / 33,196 / 32,826 non-exact rows per cfg. Of
these, 7,381 / 19,354 / 7,390 / 19,353 are strictly below the true pair value, by up to 9.2 km (forbid,
川口-桜木町) and 29.4 km (allow, 東所沢-矢部). Level values are exact; per-pair values outside the minimum fare
must not be shown as pair optima. Exact values for all pairs are in `tests/verify/work/tb/exact_all_pairs.json`
(index order a-forbid, a-allow, grey-forbid, grey-allow; 0.1 km).

### 7.4 Two sentences of the implementer's summary are inaccurate (the files are right)
- "The grey cfgs give exactly the same results as the a cfgs everywhere: the 尾久 rules never help." True for the
  top 10 and for every ladder level. Not true pair by pair: at the minimum fare 大崎-高輪ゲートウェイ is 1017.4 km
  under grey-forbid against 1017.3 km under a-forbid (the parquet has this), and over all pairs the grey rules
  raise 25,531 pairs under forbid and 3,116 under allow, by up to 4.4 km.
- "Allow adds about +3.6 to +15.6 km per level." At 5,940 yen it adds nothing (1339.4 km in every cfg).

### 7.5 Things that are by specification, worth a line on the page
- Under allow an excursion may run over the route itself or over another excursion: 160-2-1@東京 and
  160-4-kanda@東京 are often claimed together (the 神田-東京 track is then ridden four extra times), and
  三河島-鶯谷 (second at the minimum fare under allow) turns back at 東京 past its own destination 鶯谷.
- 160-4-shiojiri is unclaimable only because 塩尻 is missing from the timetable data; 160-4-kuragano is passed by
  limited expresses only (6 hops); 160-4-shimmaebashi by nothing.

### 7.6 Latent limitation (no effect with the current rule file)
The implementer's compatibility rule "options that share an interior pattern station are incompatible" is only
right while every such co-matching pair is the same excursion. If a later correction of the rule file adds two
instances with different junctions that can match one route and overlap, the script would under-count. The checker
tests this generically and would fail on such a file.

## 8. Not done
- `src/variant_turnback.py` was not re-run (it overwrites the published outputs); the outputs on disk carry the
  hash of the current rule file.
- Whether a suitable passing train exists for a concrete route at a concrete time is outside the static flags and
  was not examined.
