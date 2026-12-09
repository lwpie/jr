# Independent verification of `src/variant_turnback.py` v2 (turn-back specials, 折り返し乗車の特例)

Verified on 2026-12-08 against the outputs written at 15:21 UTC (`rules_version 2026-12-08-v3`,
`rules_sha 0ea01d2896f812416932a2da` = hash of the current `data/turnback_rules.json`; the script was last edited at
15:05, before those outputs).

**Verdict: every number in the outputs is confirmed.** 163 checks, 0 failures. No bug was found in
`src/variant_turnback.py`; nothing in `src/` or in the outputs was changed. Four sentences of the implementer's
summary do not match the files (section 9.1), and the headline configuration carries one caveat that changes how its
number should be presented (section 9.2): the `a-ends-noltd` value of 1050.7 km cannot be ridden without a limited
express at 神田; with non-limited-express trains only, the best value that fits a route is 1048.1 km.

## 1. What was written

| file | role |
|---|---|
| `tests/verify/tb_lib.py` | own reader of the v3 rule table, own matcher (both riding directions, `^`/`$`), options and apexes, `pre_section`, overlap levels O0-O3, claim sets (one claim per instance and per physical excursion), own bound on the total bonus, own timetable reader and static table of the `pass` instances. Imports nothing from `src/`. |
| `tests/verify/brute_tb.cpp` | exhaustive path enumerator with direct scoring in the 12 cfgs. No frontier DP, no variant graphs, no big-M, no search over claim sets on graphs. Mode `pairs`: all simple A-B paths of given pairs (pattern matching from scratch at every path). Mode `all`: every simple path between the 105 kept stations (junctions + rule stations), incremental pattern matching, 4 terminus modes x 12 cfgs. |
| `tests/verify/check_variant_turnback.py` | driver; prints PASS/FAIL. Log: `tests/verify/work/tb_full.log`; results: `tests/verify/work/tb2/verify_result.json`; exact values of all 281,625 pairs x 12 cfgs: `tests/verify/work/tb2/exact_all_pairs.json`. |
| `tests/verify/tb_routeaware.py` | informational what-if for section 9.2 (not part of the pass/fail checks). |

Commands (from the project root):

```
.venv/bin/python -I tests/verify/check_variant_turnback.py            # 684 s with the cached all-pairs table
tests/verify/work/tb2/run_all_table.sh 8                              # the all-pairs table alone: 2961 s wall
.venv/bin/python -I tests/verify/tb_routeaware.py
```

`src/variant_turnback.py` is only run through its `enumerate` subcommand (29 runs, outputs in
`tests/verify/work/tb2/enum_*.json`); its cache `data/work/turnback/` received new files, nothing else was written
outside `tests/verify/`.

## 2. Own reading of the rule table and of the 12 configurations (task item 1)

- 57 instances: 41 anchored, 6 compound (`pre_section`), 4 grey (尾久問題, incl. the new `oku-grey-u`), 6 of kind
  `pass`; `turn_at any` only for `160-2-1`. `160-2-7` has 30 instances = 6 near sides x 5 far sides
  (新川崎 / 武蔵小杉 / 西大井 as the route's own end, 武蔵中原 / 向河原 with a free continuation); each has the
  expected anchors, junction and section. A junction at the end of a pattern is always an anchored end (25 instances).
- An instance matches a route if its core is a contiguous run of the route in one riding direction, `^`/`$` = that
  end is a terminus of the route. Options = apexes (`turn_at end`: far end only; `any`: every station of the
  section). Bonus = 2 x (junction to apex) + 2 x `pre_section`.
- Overlap level of a claimed option = the task's O0-O3 applied to the excursion stations and segments
  (`pre_section` included). forbid = O0 only, ends = O0-O2, allow = everything.
- Claim set = options of different instances and different physical excursions; an excursion is identified by
  (junction, first section station). Six instance pairs can match one route together and share an excursion, all
  東神奈川→横浜 (`160-2-6c/6f`, `160-2-7c-*/7f-*` with `160-4-higashikanagawa`); each has the same junction and the
  same section, so counting once is exact. No two instances that can match together share a junction with different
  excursions, so v1's "one claim per junction" and v2's rule give the same values with this table.
- The implementer's `rules_static` equals this reading for every instance. Own bound on the total bonus equals the
  implementer's BMAX in all 12 cfgs: 48.0 / 56.8 km (forbid, noltd / ltd) and 54.2 / 63.0 km (ends and allow).
- Own scorer self-test on 37 hand-made routes (anchors in both directions, apex rules under forbid / ends / allow,
  compound rule, the five far sides of `160-2-7`, 鶴見問題, grades, ltd flag, never-claimable instances): pass.

## 3. Static table of the `pass` instances (task item 2)

Own derivation from `tt_trains` / `tt_stops` (SaturdayHoliday: 9,463 records) and `data/allnight_official.json`
(149 extra trains + 19 replacements = 168 records): 1,702 distinct stop-to-stop hops, none outside the graph. A hop
counts if its path ends (or starts) with `side, J, z1` for a pattern neighbour `side` of the junction J. Counts are
train hops, into / out of the section.

| instance | J (stop records) | side | non-ltd in/out | ltd in/out | claimable apex noltd / ltd | hops |
|---|---|---|---|---|---|---|
| 160-4-kanda | 神田 (1497) | 秋葉原 | 168 / 169 | 33 / 33 | 東京 / 東京 | 上野⇔東京 |
| | | 御茶ノ水 | 0 / 0 | 8 / 12 | | 新宿⇔東京 |
| 160-4-yoyogi | 代々木 (991) | 原宿 | 179 / 179 | 27 / 28 | 新宿 / 新宿 | 渋谷⇔新宿 |
| | | 千駄ケ谷 | 248 / 248 | 15 / 14 | | 四ツ谷⇔新宿; ltd 東京⇔新宿, 錦糸町⇔新宿 |
| 160-4-higashikanagawa | 東神奈川 (815) | 新子安 | 279 / 276 | 25 / 25 | 横浜 / 横浜 | 川崎, 新川崎, 武蔵小杉, 品川, 東京 ⇔ 横浜 |
| | | 大口 | 0 / 0 | 0 / 0 | | |
| 160-4-kuragano | 倉賀野 (169) | 新町 | 0 / 0 | 3 / 3 | none / 高崎 | 熊谷⇔高崎 |
| 160-4-shimmaebashi | 新前橋 (182) | both | 0 | 0 | none / none | |
| 160-4-shiojiri | 塩尻 (0) | both | 0 | 0 | none / none | no timetable data at 塩尻 |

All counts, stop counts and claimable apexes equal the implementer's table.

- **No hop that the implementer counts fails to run through its junction.** Every counted hop qualifies on every
  shortest path (no ties), and each is a train that really passes J: 上野東京ライン at 神田, 中央線 limited expresses
  at 神田 and 代々木, 中央線快速 / 埼京線 / 湘南新宿ライン at 代々木, 東海道線 / 横須賀線 / 湘南新宿ライン at 東神奈川,
  高崎線 limited expresses at 倉賀野.
- **One hop must be excluded by hand, and the implementer does so.** A pure shortest-path reading counts
  成田エクスプレス 渋谷⇔東京 (15 + 15 ltd hops) as passing 神田 from the 御茶ノ水 side, because the shortest path of
  the fare graph is the 中央線. The train runs via 品川. The implementer gets this right through
  `schedule.HOP_VIA`; my own table needs the same correction (8 / 12 instead of 23 / 27). It changes counts only,
  no claimable apex. The table therefore depends on that hand-kept list.

## 4. Route files (task item 5)

All 884 files in `out/routes_turnback/` (240 top-pair `p`, 240 top-route `r`, 404 ladder `L`; 1,390 claimed
turn-backs) were re-scored from scratch: simple path, adjacent stations, end points, `total10` = `route10` from
segment lengths, `n_stations`, `direct10`, `fare_ticket`, rule version and hash; for every claim the pattern occurs
with its anchors, the apex is an option of the cfg (grade, ltd flag) and lies inside the cut that the overlap mode
allows, `extra10`, junction, section, `pre_section`, **overlap level**, `apex_is_max`; one claim per instance and
per excursion; `ridden10` arithmetic; `max_overlap_level`; for `p` and `L` files `ridden10` equals the best value my
scorer finds for that route, for `r` files `best_for_route` is right. 0 errors.

Claims by overlap mode and level: forbid O0 110; ends O0 28, O1 356, O2 252; allow O0 24, O1 356, O2 240, O3 24.
No claim exceeds the level its mode allows. The top-pair lists, top-route lists and ladder champions in
`out/variant_turnback.json` refer to these files consistently, and the text report shows the same ladder (84 rows)
and headline table as the json.

## 5. Minimum fare, 607 pairs (task item 3)

**Exhaustive.** 2,322,965,083 simple paths enumerated and scored in 12 cfgs (185 s, 8 threads). Exhaustive
`longest10` equals `pairs.parquet` for all 607 pairs. For all 607 pairs and all 12 cfgs the exhaustive best
`ridden10` equals `pairs_turnback.ridden10` (7,284 values, 0 mismatches; all rows are flagged exact), the reported
`route10` is the length of an exhaustive maximiser, and the top-20 pair lists are reproduced. The C++ scorer and the
Python scorer agree on all 7,284 maximising paths.

Headline per cfg (own values; the best pair is unique in every cfg; `a` and `grey` are identical here):

| cfg | best pair | ridden | = route + claims (level) | 2nd pair | 20th pair |
|---|---|---|---|---|---|
| a/grey-forbid-noltd, -ltd | 北小金-馬橋 | 1041.0 | 1035.4 + 160-2-1@御徒町 5.6 (O0) | 川崎新町-矢向 1019.5 | 1018.1 |
| a/grey-ends-noltd, -ltd | 北小金-馬橋 | 1050.7 | 1035.1 + 160-2-1@東京 11.6 (O2) + 160-4-kanda@東京 2.6 (O1) + 160-4-yoyogi@新宿 1.4 (O1) | 大川-新芝浦 1025.5 | 1023.5 |
| a/grey-allow-noltd, -ltd | 北小金-馬橋 | 1050.7 | same route and claims | 三河島-鶯谷 1031.5 (O3) | 1023.9 |

Side facts from the exhaustive values of the 607 pairs: ends exceeds forbid for 454 pairs (up to 9.7 km); allow
exceeds ends for 40 pairs, and these are exactly the rows with `max_overlap_level` 3; ltd exceeds noltd for 7 pairs
(all +8.8 km through 160-4-kuragano, e.g. 土呂-東大宮 1005.9 → 1014.7); grey exceeds a for one pair
(大崎-高輪ゲートウェイ: +0.1 forbid, +2.7 ends, 0 allow).

Simple-path champion route `out/routes/mf001.json` (1035.4 km), own scoring: 1041.0 km under forbid
(160-2-1@御徒町, O0) and 1049.6 km under ends and allow (160-2-1@東京 O2 + 160-4-kanda@東京 O1), equal to the
implementer's values, usable options and levels in all 12 cfgs.

## 6. Fare ladder and all pairs (task item 3)

- The reported ladder equals the cumulative maximum of the parquet rows (plus `longest10` of pairs that were not
  evaluated) at all 42 levels in all 12 cfgs; every champion has the level's value and a fare not above the level.
  With my own BMAX no pair with `longest10 + BMAX` above its level's best is missing from the parquet.
- **Complete re-derivation without solver, bounds or pruning.** `brute_tb all` enumerated 101,570,397,948 simple
  paths between the 105 kept stations (82,661,553,046 match at least one instance) and stored, per ordered pair and
  per (first chain, last chain), the best `length + bonus` for 4 terminus modes x 12 cfgs. **It took 2,961 s wall
  with 8 threads on the shared machine (about 3.7 CPU-hours)**; deriving the exact value of all 281,625 station
  pairs from the table takes 2 s. Checks:
  - the table is symmetric under path reversal (10,920 ordered pairs);
  - table values equal the per-pair exhaustive DFS on all 607 minimum-fare pairs and on 408 further pairs (random,
    pairs with a gain, pairs where ends differs from allow, pairs where ltd matters, anchored end points, end points
    inside sections, every ladder champion; 4,391,249,698 paths);
  - values are monotone for every pair: forbid ≤ ends ≤ allow, a ≤ grey, noltd ≤ ltd;
  - **all 495,636 parquet rows**: every one of the 14,677 `exact = True` rows equals the exhaustive value; every one
    of the 480,959 `exact = False` rows is ≤ it;
  - **own ladder from all 281,625 pairs equals the reported ladder at all 42 levels in all 12 cfgs** (504 values),
    and every reported champion pair attains the level value.

Own ladder (km), identical to `out/variant_turnback.json`; `grey` equals `a` at every level:

| ticket | simple | forbid-noltd | forbid-ltd | ends-noltd | ends-ltd | allow-noltd | allow-ltd |
|---|---|---|---|---|---|---|---|
| 160 | 1035.4 | 1041.0 | 1041.0 | 1050.7 | 1050.7 | 1050.7 | 1050.7 |
| 200 | 1049.0 | 1049.0 | 1049.0 | 1057.2 | 1057.2 | 1057.2 | 1057.2 |
| 210, 220 | 1075.7 | 1077.3 | 1077.3 | 1078.7 | 1078.7 | 1080.7 | 1080.7 |
| 260 | 1078.7 | 1078.7 | 1078.7 | 1092.4 | 1092.4 | 1092.4 | 1092.4 |
| 350 | 1083.6 | 1083.6 | 1083.6 | 1092.4 | 1092.4 | 1092.4 | 1092.4 |
| 440 | 1087.8 | 1087.8 | 1087.8 | 1092.8 | 1092.8 | 1092.8 | 1092.8 |
| 530 | 1089.8 | 1089.8 | 1089.8 | 1094.8 | 1094.8 | 1094.8 | 1094.8 |
| 620 | 1089.8 | 1089.8 | 1089.8 | 1097.2 | 1097.2 | 1097.2 | 1097.2 |
| 720 | 1089.8 | 1089.8 | 1089.8 | 1103.2 | 1103.2 | 1103.2 | 1103.2 |
| 810 | 1093.1 | 1093.1 | 1093.1 | 1108.7 | 1108.7 | 1108.7 | 1108.7 |
| 910 | 1098.3 | 1098.3 | 1098.3 | 1113.9 | 1113.9 | 1113.9 | 1113.9 |
| 1040, 1230 | 1100.3 | 1100.3 | 1100.3 | 1115.9 | 1115.9 | 1115.9 | 1115.9 |
| 1410 | 1114.7 | 1114.7 | 1114.7 | 1118.3 | 1118.3 | 1118.3 | 1118.3 |
| 1600 | 1123.8 | 1123.8 | 1123.8 | 1127.4 | 1127.4 | 1127.4 | 1127.4 |
| 1790, 1980 | 1125.8 | 1125.8 | 1125.8 | 1129.4 | 1129.4 | 1129.4 | 1129.4 |
| 2090 | 1132.7 | 1132.7 | 1132.7 | 1137.8 | 1137.8 | 1137.8 | 1137.8 |
| 2420 | 1153.8 | 1153.8 | 1153.8 | 1158.9 | 1158.9 | 1158.9 | 1158.9 |
| 2750 | 1170.9 | 1170.9 | 1170.9 | 1176.0 | 1176.0 | 1176.0 | 1176.0 |
| 3190 | 1214.7 | 1214.7 | 1214.7 | 1219.8 | 1219.8 | 1219.8 | 1219.8 |
| 3520 | 1231.4 | 1231.4 | 1231.4 | 1236.5 | 1236.5 | 1236.5 | 1236.5 |
| 3850 | 1248.4 | 1248.4 | 1248.4 | 1257.1 | 1257.1 | 1257.1 | 1257.1 |
| 4180 | 1262.7 | 1262.7 | 1262.7 | 1267.8 | 1267.8 | 1267.8 | 1267.8 |
| 4620 | 1282.5 | 1282.5 | 1282.5 | 1287.6 | 1287.6 | 1287.6 | 1287.6 |
| 5060 | 1296.8 | 1296.8 | 1296.8 | 1301.9 | 1301.9 | 1301.9 | 1301.9 |
| 5390 | 1313.2 | 1313.2 | 1313.2 | 1321.9 | 1321.9 | 1321.9 | 1321.9 |
| 5720 | 1322.4 | 1322.4 | 1322.4 | 1331.1 | 1331.1 | 1331.1 | 1331.1 |
| 5940 | 1339.4 | 1339.4 | 1339.4 | 1339.4 | 1339.4 | 1339.4 | 1339.4 |
| 6270 | 1342.3 | 1342.3 | 1342.3 | 1345.7 | 1345.7 | 1345.7 | 1345.7 |
| 6600 | 1346.3 | 1346.3 | 1346.3 | 1352.8 | 1361.6 | 1352.8 | 1361.6 |
| 6930 | 1353.3 | 1353.3 | 1361.5 | 1359.8 | 1368.6 | 1359.8 | 1368.6 |
| 7260 | 1368.1 | 1368.1 | 1376.9 | 1374.6 | 1383.4 | 1374.6 | 1383.4 |
| 7480 - 8690 | 1385.4 | 1385.4 | 1394.2 | 1391.9 | 1400.7 | 1391.9 | 1400.7 |
| 9020 | 1399.9 | 1399.9 | 1399.9 | 1406.4 | 1406.4 | 1406.4 | 1406.4 |
| 9350 | 1420.4 | 1420.4 | 1420.4 | 1426.9 | 1426.9 | 1426.9 | 1426.9 |
| 9570 | 1427.6 | 1427.6 | 1427.6 | 1434.1 | 1434.1 | 1434.1 | 1434.1 |

Facts over all 281,625 pairs (own exhaustive values, `a` cfgs):

| comparison | pairs that differ | largest difference |
|---|---|---|
| ends over forbid (noltd) | 252,480 | 34.9 km (羽沢横浜国大-鴨居) |
| allow over ends (noltd / ltd): the best needs an O3 excursion | 6,706 / 7,360 | 29.8 km (横浜-羽沢横浜国大) |
| ltd over noltd (forbid / ends / allow): 160-4-kuragano | 47,974 / 52,589 / 53,254 | 8.8 km |
| grey over a (forbid / ends / allow, noltd) | 25,531 / 3,466 / 3,192 | 4.4 km |

## 7. The `enumerate` subcommand (task item 4)

Own enumeration: `brute_tb pairs` writes every path of the 607 pairs whose best claim set reaches the threshold of
some cfg (586 paths); the Python scorer then lists every claim set of every such path at or above the threshold and
merges triples that describe the same excursions. Compared per entry: pair, route, set of excursions, `ridden10`,
`route10`, alternative instances (`iids`), overlap level of every claim, `max_overlap_level`, `apex_is_max`,
`best_for_route`, ordering (ridden then route length, descending), and the `complete` / `covered10` statements.

| cfg | threshold | implementer | own | routes | pairs | complete | result |
|---|---|---|---|---|---|---|---|
| a-ends-noltd | 1047.0 | 13 | 13 | 5 | 1 | yes | equal |
| a-ends-noltd | 1036.0 | 383 | 383 | 64 | 1 | yes | equal |
| a-ends-noltd | 1024.0 | 2,505 | 2,505 | 372 | 15 | yes | equal |
| a-ends-ltd | 1049.6 | 3 | 3 | 3 | 1 | yes | equal |
| a-ends-ltd | 1038.0 | 289 | 289 | 61 | 1 | yes | equal |
| a-ends-ltd | 1024.0 | 3,479 | 3,479 | 479 | 15 | yes | equal |
| a-allow-ltd | 1040.0 | 168 | 168 | 38 | 1 | yes | equal |
| a-allow-ltd | 1025.0 | 3,052 (23 at O3) | 3,052 | 420 | 7 | yes | equal |
| a-forbid-noltd | 1030.0 | 128 | 128 | 48 | 1 | yes | equal |
| a-forbid-noltd | 1018.0 | 1,043 | 1,043 | 417 | 21 | yes | equal |
| a-ends-noltd, `--max 100` | 1036.0 | 100 | 383 | | | no, covered 1041.6 | every own triple ≥ 1041.6 is listed, every listed one is mine |
| a-forbid-noltd, `--max 300` | 1018.0 | 300 | 1,043 | | | no, covered 1025.7 | same |

Further runs with `--pairs`, each equal to the own enumeration:

- **Two articles for one excursion** (淵野辺-矢部, 新横浜-菊名, 大口-東神奈川; four cfgs): 5 to 21 triples, 2 of them
  carry alternative instances (`160-2-7c-m` / `160-4-higashikanagawa`), `count_before_merging` 7 and 23.
- **Pairs above the minimum fare** (本千葉-浜野, 国道-桜木町, 国道-横浜; four cfgs): 8 to 21 triples; own pair maxima
  国道-横浜 1075.7 forbid / 1077.1 ends / 1080.7 allow (7 triples at O3), 国道-桜木町 1077.3 / 1078.7 / 1078.7.
- **Grey cfgs** (大崎-高輪ゲートウェイ, 日暮里-鶯谷, 三河島-鶯谷; 9 runs at pair optimum - 2.0 km): 2 to 5 triples
  each, 10 of them with a 尾久 grey instance.

The implementer's top-20 route lists in all 12 cfgs are the first 20 of my complete enumeration down to their stated
threshold: 63 / 67 / 66 / 70 triples at 1033.0 km (forbid: a-noltd, a-ltd, grey-noltd, grey-ltd) and 70 / 73 at
1042.7 km (ends and allow: noltd / ltd), all on 北小金-馬橋.

## 8. Community figures; what the v3 table changed against v1 (task item 6)

- **1049.6 km**: the champion route (1035.4 km) + 日暮里・東京 (+11.6) + 神田・東京 (+2.6) in every ends / allow cfg.
- **1434.1 km** (浪江-長野 with 160-2-1@東京 and 160-4-kanda@東京) is the top ladder level in every ends / allow cfg;
  **1427.6 km** without turn-backs and under forbid. Both also follow from my all-pairs table.
- **Ladder against v1**: 10 of 42 levels differ in at least one cfg, as the implementer reports.
  - 210 and 220 yen, ends: 1080.7 → 1078.7. v1's champion 国道-横浜 claims 東神奈川→横浜, which contains its own
    end 横浜 (O3); ends takes 国道-桜木町. allow keeps 1080.7, forbid keeps 1077.3.
  - 6600 yen, ends-ltd and allow-ltd: 1352.8 → 1361.6. 6930 yen: forbid-ltd 1353.3 → 1361.5 (+8.2, another pair,
    安茂里-後閑), ends-ltd and allow-ltd +8.8. 7260 to 8690 yen: all ltd cfgs +8.8. Cause: 160-4-kuragano@高崎,
    claimable only with limited expresses.
  - `*-forbid-noltd` and `*-allow-noltd` equal v1 at all 42 levels: the table edits change no level value.
- **Which 160-2-7 claims disappeared.** v1 had six instances `新川崎-鶴見-<near side>` with a free far side. From
  鶴見 backwards a route can only continue as 新川崎 (end), 武蔵小杉 (end), 武蔵中原.., 向河原.., 西大井 (end) or
  西大井-品川.. (checked on the graph: 新川崎, 武蔵小杉 and 西大井 have no other neighbours). v3 has an instance for
  each of these except the last, so the only claims that disappeared are those on routes that run
  **…品川-西大井-武蔵小杉-新川崎-鶴見-{川崎｜国道｜新子安…}** (鶴見問題).
  Pair by pair (my v1 exhaustive values against my v2 values, all 281,625 pairs): under forbid no pair changes;
  under allow 151 pairs are lower (0 at the minimum fare, none is a ladder champion), by up to 12.5 km in `a` and
  11.7 km in `grey`, most of them ending at 大井町 (44), 大森 (43), 蒲田 (23), 向河原 (21) or 川崎 (20). Example
  上溝-大井町: v1 1069.2 km = 1053.6 + 160-2-7b@横浜 14.2 + yoyogi 1.4 on a route through
  大崎-品川-西大井-武蔵小杉-新川崎-鶴見-国道; v3 1056.7 km on another route (武蔵中原-武蔵小杉-新川崎-鶴見-国道,
  `160-2-7b-c`).
- **`oku-grey-u`** (new) changes no pair value in grey-forbid-noltd or grey-allow-noltd.

## 9. Findings

### 9.1 Sentences of the implementer's summary that do not match the files (the files are right)

- "6930 to 8690 yen, ltd configs: forbid +8.8 km": at 6930 yen forbid-ltd gains 8.2 km (1353.3 → 1361.5), not 8.8.
- "No change from grey anywhere": true for every ladder level and for the best pair. Pair by pair grey raises
  25,531 pairs under forbid, 3,466 under ends and 3,192 under allow (noltd), by up to 4.4 km; at the minimum fare
  one pair (大崎-高輪ゲートウェイ).
- "noltd and ltd give the same 160-yen values": true for the best pair and the champion route; 7 of the 607 pairs
  gain 8.8 km with ltd.
- enumerate 1047.0: "Two triples give exactly 1047.0 with no shorter apex": three do (and two use the shorter apex
  神田). The counts 13 / 5 routes and the values are right.

### 9.2 The headline value 1050.7 km (`a-ends-noltd`) needs a limited express at 神田

The static `pass` flag asks whether some train passes the junction, not whether that train fits the route. The
implementer states this. Quantified with a what-if on the minimum-fare pairs (`tb_routeaware.py`: a claimed `pass`
excursion needs a passing hop whose path lies on the route, or a hop that links it with another claimed section;
times ignored, so this is still an upper bound):

| cfg | static value | value when the passing hop must fit the route |
|---|---|---|
| a-ends-noltd | 1050.7 | **1048.1** = 1035.1 + 160-2-1@東京 + 160-4-yoyogi@新宿 (no 神田 turn-back) |
| a-ends-ltd, a-allow-ltd | 1050.7 | 1050.7 (the 新宿⇔東京 limited express leaves 代々木・新宿 and enters 神田・東京 in one hop) |
| a-forbid-noltd | 1041.0 | 1041.0 |

The only non-limited-express trains through 神田 are 上野⇔東京; they fit a route only if it runs
上野-御徒町-秋葉原-神田, and no route near the top does. On the champion route `mf001` the same holds: 1047.0 km
without a limited express, 1049.6 km with the 東京→新宿 limited express, which is how the community figure was
ridden. Under this reading the runner-up pairs of ends-noltd drop by 2.6 km as well (大川-新芝浦 1025.5 → 1022.9).
The headline should therefore be shown as "1050.7 km (1049.6 km on the champion route), limited express needed for
神田・東京; 1048.1 km without", or the headline cfg should be `a-ends-ltd`. Whether any of these can be scheduled
is the scheduler's question and was not examined here.

### 9.3 Things to keep in mind (no error in the numbers)

- **`exact = False` rows are lower bounds, often far below the pair's optimum**: 211,954 of the 480,959 non-exact
  rows are strictly below the true value, by up to 9.2 km (forbid-noltd), 12.9 km (forbid-ltd), 29.4 km (ends and
  allow, noltd) and 35.6 km (ends and allow, ltd). Level values are exact. Exact values for all pairs are in
  `tests/verify/work/tb2/exact_all_pairs.json`.
- **`turn_at` against the scheduler's cut.** The optimiser lets only `160-2-1` turn before the far end; the
  scheduler cuts every section before the first forbidden station and never reads `turn_at`. A what-if table in
  which every section may be cut anywhere changes none of the 607 minimum-fare pairs in any cfg. It does change
  pairs above the minimum fare (上野-尾久 +2.2 km, 武蔵小杉-羽沢横浜国大 +10.2 km under forbid and ends); the effect
  on the ladder was not computed.
- **Compound instances** (`160-2-6*`) are counted by the optimiser and not supported by the scheduler. None appears
  in any route file; 72 parquet rows claim `160-2-6b` (all non-exact, all pairs ending at 羽沢横浜国大).
- **`max_overlap_level`** is the level of the one maximiser that was recovered. At the minimum fare this is
  harmless: the allow rows with level 3 are exactly the 40 pairs where allow exceeds ends.
- 160-4-shiojiri is unclaimable only because 塩尻 has no timetable data; 160-4-shimmaebashi has no passing train.

## 10. Not done

- `src/variant_turnback.py` was not re-run in full (it overwrites the published outputs); only `enumerate`.
- The implementer's run times (10 min cold, 5 min cached) were not measured.
- No timetable check of any route; the what-if of 9.2 ignores times and covers the minimum fare only.
