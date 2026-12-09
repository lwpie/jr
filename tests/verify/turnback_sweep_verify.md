# Independent verification of the turn-back sweep (`src/sweep_turnback.py`)

Verified on 2026-12-08 against `data/parquet/tb_matches.parquet`, `data/parquet/feasibility_tb.parquet` (both written
17:40), `out/turnback_summary.md`, `out/turnback.json`, `out/itineraries/turnback/` and the S4 work files in
`data/work/turnback_sweep/`. Rule table `data/turnback_rules.json` version 2026-12-08-v3.

## Verdict

**Every number in the summary and in the JSON is confirmed. No computational defect was found.**

- All counts were recomputed from the parquet files with own queries (86 checks, 0 failures).
- 6,636 distinct table rows were recomputed with the explicit-walk reference search: every row that flips to
  feasible, every covered row of the headline cfg, every computed row that stays infeasible in any cfg, and samples
  of the rest (section 1.3). Feasibility, earliest arrival, the arrival of the representative departure and the latest
  feasible first departure agree in every row.
- For all five S4 configurations **"v\* is the scheduled optimum under the model" is proven** (section 3). The
  candidate lists were rebuilt from an own exhaustive enumeration of all 2,322,965,083 simple paths of the 607
  minimum-fare pairs, without the optimiser.
- All 4 exported itineraries and all 312 plans of the headline candidates pass the legality checker and an own
  replay against the raw timetable parquet.
- Three sentences in the generated text were inaccurate. I corrected them in `src/sweep_turnback.py` and re-ran
  `report` and `export` (section 7). Nothing else in the outputs changed.
- Several statements are easy to misquote on a web page (section 6). The most important: "172 routes flip" is the
  union over all seven configurations; under the headline cfg it is 148.

## 0. What was written for the verification

| file | role | imports from `src/` |
|---|---|---|
| `tests/verify/sweep_tb_numbers.py` | every count of the summary / JSON from the parquet files with own DuckDB queries; table integrity | nothing |
| `tests/verify/sweep_tb_ref.py` | `matches`: own S1 matcher against `tb_matches.parquet`; `rows`: table rows against the explicit-walk reference; `essential`: the essential/incidental verdicts | data loaders only (through `ref_turnback.py`) |
| `tests/verify/sweep_tb_bnb.py` | S4: own complete candidate lists (`brute_tb` + own matcher), enumerator re-run, reference search of every candidate | data loaders only; `variant_turnback.py` is only run |
| `tests/verify/sweep_tb_deps.py` | every boarding departure of the headline candidates and of the champion comparison, by the reference | data loaders only |
| `tests/verify/sweep_tb_replay.py` | own replay of itineraries against `tt_trains` / `tt_stops` / `tokyo_segments` / night file / `transfer_times.json` | nothing |
| `tests/verify/sweep_tb_replay_selftest.py` | 14 tampered itineraries must be rejected by the replay | nothing |
| `tests/verify/sweep_tb_kanda.py` | timing-free refutation of the 神田 candidates from the raw timetable | nothing |
| `tests/verify/sweep_tb_skipped_engine.py` | sampled `skipped_monotone` rows actually run with the engine | the engine (on purpose) |
| `tests/verify/sweep_tb_json.py` | JSON / markdown / itinerary files / work files against my own results | nothing |
| `tests/verify/sweep_tb_run_all.sh` | runs everything | |

Existing verifier tools reused unchanged: `tests/verify/check_turnback.py` (legality, own matcher),
`tests/verify/ref_turnback.py` (reference search, mode `walk`), `tests/verify/brute_tb` (exhaustive path enumerator),
`tests/verify/tb_lib.py` (rule reader). Results and logs are in `tests/verify/work/tbs/`.

Limits of independence: the reference search and the checker use the record loaders of `src/schedule.py`
(`load_records`, `load_night`, `day_sets_for`). The replay and the 神田 argument read the parquet and JSON files
directly.

## 1. Feasibility table

### 1.1 Numbers recomputed from the parquet files

`sweep_tb_numbers.py`: 86 checks, 0 failures. It covers:

- Table integrity: 2,940 × 7 = 20,580 rows, one per (route, direction, cfg); base columns equal the off table; row
  kinds are exclusive (run / copied / skipped / not covered) and equal the published counts; copied rows carry the off
  statistics; skipped rows are off-feasible and never in the headline cfg; `matched_iids` equals
  `tb_matches.parquet`; no representative plan exceeds the overlap cap of its cfg; no limited-express leg in a
  `no` cfg; no grey instance in an `a` cfg.
- Monotonicity on 2,888 computed rows and nine inclusions between cfgs (feasibility and earliest arrival): no violation.
- (a) group table, row kinds, the 172 flips (set, pair, km, fare, cfg list, used / essential turn-backs, overlap
  level), the essential counts per cfg, the headline statistics (966 / 82 / 0 / 120 / 115 / 5 / 766) and all 30
  "earlier arrival" examples.
- (b) pair counts for all 8 configurations and the lists of pairs still infeasible.
- (c) all 33 ladder levels × 6 configurations: champion status, best feasible km, exact / LB label; markdown rows.
- (d) the 14 mf routes: infeasible in every `a` cfg, feasible in both grey cfgs, `oku-grey-m@上野` essential in
  every rescued direction.
- S1 counts: 15,478 rows, 11,786 matched; 1,992 covered route-directions; 1,600 with a match under a-ends, 582 under
  a-forbid.

Feasible routes (either direction), recomputed:

| group | routes | covered | off | a-forbid-no | **a-ends-no** | a-allow-no | grey-ends-no | a-ends-tb | a-allow-tb | grey-allow-tb |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| mf | 60 | 60 | 46 | 46 | **46** | 46 | 60 | 46 | 46 | 60 |
| ld | 102 | 39 | 23 | 23 | **37** | 39 | 37 | 37 | 39 | 39 |
| pp | 607 | 568 | 541 | 561 | **561** | 564 | 562 | 561 | 564 | 565 |
| lx | 701 | 329 | 66 | 68 | **180** | 184 | 180 | 180 | 184 | 184 |

Routes that are infeasible off and feasible under the cfg (my count; the summary only gives the union, 172):

| cfg | a-forbid-no | **a-ends-no** | a-allow-no | grey-ends-no | a-ends-tb | a-allow-tb | grey-allow-tb |
|---|---:|---:|---:|---:|---:|---:|---:|
| flipped routes | 22 | **148** | 157 | 163 | 148 | 157 | 172 |

Of the 172, 15 need a grey instance (14 mf routes and pp_146_352) and 9 need O3.

### 1.2 S1: own matcher against `tb_matches.parquet`

`sweep_tb_ref.py matches`: 1,992 covered route-directions × 2 modes × 3 overlap policies = 11,952 matcher calls with
`check_turnback.match_excursions`. 11,786 matched excursions. Junction index, section after the cut, kind, grade,
aliases, overlap level, overlap stations, section km, and the dropped and unsupported lists agree in all calls
(0 differences).

### 1.3 Rows against the explicit-walk reference

Per row the reference enumerates every explicit walk (per junction no excursion or one excursion to any apex; `pass`
excursions in both variants) and scans the timetable. Compared: feasible; earliest arrival for a first departure in
04:00–16:00; the arrival when the first train leaves at `rep_dep`; a feasible first departure exists at or after
`latest_dep` and none after it; number of boarding departures tried.

| run | rows | distinct reference evaluations | walks | wall / CPU | rows with a difference |
|---|---:|---:|---:|---|---:|
| headline-relevant (all mf routes, `ld*_1`, `ld*_2`, the pairs named in the summary; all 7 cfgs) | 1,344 | 614 | 7,736 | 452 s / 3,601 s | 0 |
| all flips (1,934) + 80 skipped + 80 random feasible + 80 infeasible + 80 copied | 2,254 | 1,017 | 8,503 | 453 s / 3,588 s | 0 |
| every covered row of the headline cfg a-ends-no (1,600 run + 392 copied) | 1,992 | 1,964 | 17,366 | 851 s / 6,775 s | 0 |
| every computed row that is infeasible, all 7 cfgs | 2,285 | 775 | 15,133 | 418 s / 3,321 s | 0 |

6,636 distinct rows in total (5,481 run, 604 copied, 551 skipped; 4,234 feasible and 2,402 infeasible in the
reference; per cfg: a-ends-no 1,992, a-ends-tb 811, grey-ends-no 809, grey-allow-tb 804, a-allow-no 802,
a-allow-tb 801, a-forbid-no 617). 4,370 reference evaluations over the four runs (some repeat between runs), 48,738 walk evaluations, about 4.8 CPU-hours.
So in the `feasible` column the reference has confirmed: every row that is feasible only with turn-backs (1,934),
every row that stays infeasible although an excursion matches (2,285), and the whole headline cfg (1,992).

### 1.4 The monotonicity shortcut (`skipped_monotone`)

- 551 skipped rows were evaluated with the reference (a-ends-tb, a-allow-tb, grey-allow-tb, a-forbid-no,
  a-allow-no). All are feasible, none arrives later than its off row, and the off row's latest departure stays
  feasible.
- 80 of them were also run with the engine exactly as the sweep would have (`sweep_tb_skipped_engine.py`): feasible,
  not later than off, last departure not earlier, arrival equal to the reference in all 80. One arrives earlier than
  off and 11 gain a later last departure, so the skipped rows are not simply "equal to off".
- Consequence: a skipped row has `feasible = true` and no statistics. `earliest_arr`, `arrives_after_midnight` and
  the representative plan are NULL there (966 rows in a-ends-tb, 976 in a-allow-tb and grey-allow-tb, 161 in
  a-forbid-no, 38 in a-allow-no).

### 1.5 Essential turn-backs

`sweep_tb_ref.py essential`: for all 1,934 rows that are feasible only with turn-backs, each excursion of the
representative plan was disabled (all its alias instances) and the reference re-run: 3,782 (row, excursion) pairs,
1,312 distinct evaluations. The essential / incidental verdict of the table agrees in all 3,782 (1,946 essential,
1,836 incidental).

In 1,816 incidental cases the arrival is the same without the excursion. In 20 it is later (for example lc_274_538
fwd: 01/01 17:43 with 代々木⇄新宿, 18:54 without). The summary said an incidental excursion "does not change the
arrival"; that sentence was corrected (section 7).

### 1.6 Two observations on the table

- **Earlier arrivals from 代々木⇄新宿 are real.** All 82 earlier arrivals under the headline cfg use
  `160-4-yoyogi@新宿`. Example mf035 reverse (17:21 → 13:48): 中央線快速 1969T 神田 19:08 → 新宿 19:20 runs through
  代々木, then 湘南新宿ライン 2855Y 新宿 19:31 → 武蔵小杉 19:50 also runs through 代々木. Without the special the
  rider changes at 四ツ谷 and 代々木 and reaches 武蔵小杉 at 20:04, which costs 3.5 h by the end. The plan passes the
  checker and the replay. The off sweep is pessimistic for routes through 代々木; this is the ordinary use of
  第160条の4.
- **Limited expresses change nothing in the sweep.** a-ends-tb has the same feasibility as a-ends-no in every row,
  and the same earliest arrival in all 676 rows where both were computed. Yet 102 representative plans of a-ends-tb
  ride a limited express (for example 成田エクスプレス10号 武蔵小杉 → 横浜). These are ties broken towards a
  surcharged train. For anything but S4, show the a-ends-no plan.

## 2. Exported itineraries

### 2.1 Legality checker and own replay

All four files pass `check_turnback.py` and `sweep_tb_replay.py`:

| file | plan | route km | ridden km | excursions | max overlap |
|---|---|---:|---:|---|---|
| `opt_a-ends-no_rev_0508.json` | 馬橋 12/31 05:08 → 北小金 01/01 15:21, 40 legs | 1035.1 | 1048.1 | 160-2-1@東京, 160-4-yoyogi@新宿 | O2 |
| `opt_a-ends-tb_rev_0508.json` | 馬橋 12/31 05:08 → 北小金 01/01 15:21, 41 legs | 1035.1 | 1050.7 | 160-2-1@東京, 160-4-kanda@東京, 160-4-yoyogi@新宿 | O2 |
| `community_fwd_0714.json` | 北小金 12/31 07:14 → 馬橋 01/01 17:05, 39 legs | 1035.4 | 1049.6 | 160-2-1@東京, 160-4-kanda@東京 | O2 |
| `example_ld1040_1_rev_1100.json` | 奥多摩 12/31 11:00 → 南橋本 01/01 21:47, 39 legs | 1100.3 | 1115.9 | 160-2-7b-c@横浜, 160-4-yoyogi@新宿 | O2 |

The replay checks, from the raw files only: each leg is a real train of its service day (record id, linked records,
train number, type, calls at exactly the stated minutes, number of hops, not cancelled); legs connect; the first
departure is in 04:00–16:00; the stations really ridden equal the route with the claimed excursions inserted; the
turn at each apex is a change of train; km per leg, per excursion and in total; for `pass` excursions the entering
or the leaving train runs through the junction; overlap level ≤ cap; limited-express policy; every transfer ≥ the
minimum transfer time; overnight waits only at all-night stations; the required set is exactly what was ridden.

The replay is not vacuous: `sweep_tb_replay_selftest.py` tampers with the 1050.7 km itinerary in 14 ways (time,
train id, a regular train calling at 神田 in place of かいじ, `ltdexp=no`, `tb_overlap=forbid`, km, apex, a removed
turn-back, grey instance, overlap level, transfer field, non-all-night station, …) and all 14 are rejected.

### 2.2 Trains at the junctions (from the raw timetable)

| plan | excursion | entering train | at J | leaving train | at J |
|---|---|---|---|---|---|
| 1048.1 | 日暮里⇄東京 (any) | 532H 常磐線快速 松戸 05:24 → 上野 05:43; then 561G 山手線 上野 05:47 → 東京 05:55 | calls | 508G 山手線 東京 06:00 → 新宿 06:33 | calls |
| 1048.1 | 代々木⇄新宿 (pass) | 1969T 中央線快速 神田 19:08 → 新宿 19:20 | **passes** | 1864G→1964G 山手線 新宿 19:27 → 品川 19:46 | calls |
| 1050.7 | 神田⇄東京 (pass) | 1861C 京浜東北線 秋葉原 19:00 → 東京 19:04 | calls | 5151M かいじ51号 東京 19:15 → 新宿 19:29 | **passes** |
| 1050.7 | 代々木⇄新宿 (pass) | 5151M かいじ51号 (same train, one hop from one section into the other) | **passes** | 1944K 埼京線 新宿 19:34 → 大崎 19:44 | **passes** |
| 1049.6 | 神田⇄東京 (pass) | 1415G 山手線 秋葉原 15:05 → 東京 15:09 | calls | 5135M かいじ35号 東京 15:15 → 新宿 15:28 | **passes** |
| 1049.6 | 日暮里⇄東京 (any) | 1513G 山手線 新宿 15:34 → 東京 16:07 | calls | 1560G 山手線 東京 16:11 → 上野 16:18; then 1671H 上野 16:24 → 松戸 16:47 | calls |
| example | 代々木⇄新宿 (pass) | 1429T 中央線快速 東京 14:36 → 新宿 14:49 | **passes** | 1462G→1562G 山手線 新宿 14:55 → 品川 15:14 | calls |
| example | 鶴見⇄横浜 (any) | 1547B 京浜東北線 鶴見 16:35 → 横浜 16:45 | calls | 1612S 横須賀線 横浜 16:55 → 武蔵小杉 17:06 | passes |

Other facts from the replay:

- Limited-express legs: none in the 1048.1 plan and the example; one in the 1050.7 plan (かいじ51号) and one in the
  community plan (かいじ35号). On the かいじ hop the rider also covers part of the ticket route: 8.3 km (神田 → 代々木)
  in the 1050.7 plan, 9.0 km (神田 → 新宿) in the community plan.
- Overnight: 立川 23:37–04:46 (1048.1), 立川 00:08–04:46 (1050.7), 西船橋 00:37–02:03 and 千葉 02:27–04:50
  (community), 千葉 01:01–04:50 (example). All are all-night stations of the night file.
- Every plan has transfers with zero buffer (wait = minimum transfer time): 上野, 大網, 秋葉原, 我孫子 (4 min) and
  川崎 or 新宿 (5 min) in the two optimum plans. None is critical: the plan files say a missed train costs at most
  a later arrival (1048.1: up to 2 h; 1050.7: up to 2.5 h).

### 2.3 Every feasible first departure of the headline candidates

The engine CLI (`schedule.py departures` with the same require / disable settings) was run for both directions of
four candidates and every plan was checked and replayed: 66 + 32 (1048.1), 66 + 6 (1050.7), 29 + 39 (community),
29 + 45 (a-forbid-no optimum, 1041.0) = 312 plans, 0 violations in either tool.

The reference search confirms the departure lists of the summary one by one (`sweep_tb_deps.py`, 22 checks): every
exported (first departure, arrival) pair is reproduced, and the exported lists contain every feasible first
departure.

| candidate | direction | boarding departures | feasible | first–last | arrivals (count) | limited expresses |
|---|---|---:|---:|---|---|---|
| 1048.1 (a-ends-no) | fwd 北小金→馬橋 | 69 | 66 | 04:52–15:29 | 01/01 20:06 (29), 21:55 (6), 01/02 00:00 (31) | – |
| 1048.1 | rev 馬橋→北小金 | 72 | 32 | 04:45–09:25 | 01/01 15:21 (2), 17:21 (4), 19:40 (26) | – |
| 1050.7 (a-ends-tb) | fwd | 69 | 66 | 04:52–15:29 | 01/02 00:00 (66) | かいじ2号 新宿 01/01 08:44 → 東京 08:58 (all 66) |
| 1050.7 | rev | 72 | 6 | 04:45–06:05 | 01/01 15:21 (2), 17:51 (4) | かいじ51号 東京 19:15 (2), かいじ59号 東京 22:45 (4) |
| 1049.6 community | fwd | 69 | 29 | 04:52–09:43 | 01/01 17:05 (11), 21:08 (18) | かいじ35号 (11), かいじ51号 (18) |
| 1049.6 community | rev | 72 | 39 | 04:45–10:24 | 01/01 18:21 (15), 21:21 (24) | かいじ2号 (15), other 新宿→東京 あずさ/かいじ (24), ひたち 上野→東京 (2) |

Two things to know before quoting these:

- The forward 1050.7 plans all arrive at exactly 01/02 00:00 after a night at 新宿, 大崎, 大船 or 八王子. The sweep
  counts 24:00 as "by midnight". The reverse direction arrives 15:21, so the optimum does not depend on this.
- Two community-route reverse plans ride **two** limited expresses (ひたち 上野 → 東京 inside the 日暮里⇄東京
  section, then a 新宿 → 東京 train). `--ltdexp tb` allows a limited express on any hop that touches a section, not
  only where 第160条の4 needs it.

### 2.4 Champion comparison (S3 e)

Reference, every boarding departure with the first train fixed, plain route against all 21 optional walks:
forward 69 departures, 29 feasible both ways, identical arrivals (16:35 or 20:27); reverse 72 departures, 47 feasible
both ways, identical arrivals (17:21, 18:21, 21:21). No departure arrives earlier with turn-backs. Equal to the
exported per-departure table.

This holds for mf001 only. Other top routes do arrive earlier (mf004 reverse 17:21 → 15:21, mf035 reverse
17:21 → 13:48).

## 3. Branch-and-bound proofs (S4)

### 3.1 Method

`sweep_tb_bnb.py` does not rely on the optimiser for completeness:

1. `brute_tb` enumerates all 2,322,965,083 simple paths of the 607 pairs at 160 yen and scores each with a
   **superset** rule table written by the script: every station of every section may be the apex, and every `pass`
   instance counts as claimable (no static passing-train flag). It emits the paths whose best claim set reaches the
   cfg's threshold T: 13 paths. The longest simple path is 1035.4 km, as expected.
2. On each emitted path the own matcher gives the excursions; a candidate is a path plus a set of excursions with
   one apex each, with value ≥ T.
3. The enumerator was re-run at the sweep's thresholds. Its output is identical to the file the sweep used
   (`complete = true`), and after expanding lower apexes it equals the own list exactly in all five configurations.
   The superset adds nothing above T.
4. Every own candidate ≥ T was evaluated with the reference search in both directions, riding exactly its claim set,
   first departure 04:00–16:00: 200 distinct evaluations, 460 walks.

59 checks, 0 failures.

### 3.2 Result per configuration

| cfg | T | own candidates ≥ T | candidates above v\* | refuted by the reference (both directions) | v\* | by 01/01 24:00 | optimiser bound | proven |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| a-forbid-no | 1038.0 | 14 | 0 | – | **1041.0** | 1041.0 | 1041.0 | **yes** |
| a-ends-no (headline) | 1044.7 | 35 | 5 | 5 | **1048.1** | 1048.1 | 1050.7 | **yes** |
| a-allow-no | 1044.7 | 35 | 5 | 5 | **1048.1** | 1048.1 | 1050.7 | **yes** |
| a-ends-tb | 1047.7 | 8 | 0 | – | **1050.7** | 1050.7 | 1050.7 | **yes** |
| a-allow-tb | 1047.7 | 8 | 0 | – | **1050.7** | 1050.7 | 1050.7 | **yes** |

"Proven" means: under the model (rule table v3 with policy S1–S5, the SaturdayHoliday timetable plus the official
night file, minimum transfer times, overnight rule, first departure 12/31 04:00–16:00), no route of a minimum-fare
pair with any set of turn-backs has a larger ridden distance and a feasible direction, and a plan with v\* exists.
The three ingredients are independent of the sweep: the candidate list (own enumeration), the refutations
(reference search, plus 3.3), and the plan (replay).

- Reference and sweep agree on feasibility and earliest arrival, forward and reverse, on every candidate both
  evaluated (8 / 24 / 24 / 8 / 8).
- The podiums agree: a-forbid-no 1041.0 (1 of 1), 1040.7 (1 of 1), 1039.9 (1 of 1); a-ends-no and a-allow-no 1048.1
  (1 feasible of 3 candidates), 1047.0 (3 of 5), 1046.7 (1 of 3); a-ends-tb and a-allow-tb 1050.7 (1 of 1), 1049.6
  (2 of 2), 1048.1 (3 of 3). Every own candidate down to the third podium value was evaluated by the sweep.
- Optimal candidates: a-forbid-no mf001 (1035.4 km) + 160-2-1@御徒町; a-ends-no and a-allow-no the mf002 route
  (1035.1 km) + 160-2-1@東京 + 160-4-yoyogi@新宿; a-ends-tb and a-allow-tb the same route + 160-4-kanda@東京.

The five candidates above 1048.1 km in the no-limited-express configurations:

| ridden km | route km | claim set | reference fwd / rev |
|---:|---:|---|---|
| 1050.7 | 1035.1 | 160-2-1@東京 + 160-4-kanda@東京 + 160-4-yoyogi@新宿 | infeasible / infeasible |
| 1049.6 | 1035.4 | 160-2-1@東京 + 160-4-kanda@東京 (community route) | infeasible / infeasible |
| 1049.6 | 1034.0 | 160-2-1@東京 + 160-4-kanda@東京 + 160-4-yoyogi@新宿 | infeasible / infeasible |
| 1049.3 | 1035.1 | 160-2-1@東京 + 160-4-kanda@東京 | infeasible / infeasible |
| 1048.2 | 1034.0 | 160-2-1@東京 + 160-4-kanda@東京 | infeasible / infeasible |

### 3.3 The refutations do not depend on times

`sweep_tb_kanda.py` reads the raw timetable (9,631 records, 1,768 distinct hops) and shows:

- The only regular trains that run through 神田 without a call are 上野 ⇄ 東京 (168 + 169 hops). Limited expresses
  through 神田: 上野 ⇄ 東京 and 東京 ⇄ 新宿.
- For each of the 16 refuted candidates of a-ends-no that claim 神田⇄東京, and for the 2 refuted in a-ends-tb, no
  admissible train hop lies on the rider's station sequence and carries the rider over 神田 without a call, in
  either direction. So 第160条の4 cannot be met, whatever the times.
- For the 5 feasible 神田 candidates of a-ends-tb such a hop exists in each feasible direction (東京 ⇄ 新宿 limited
  express).

The two a-ends-tb refutations (1049.3 and 1048.2 km) are the mf002-type routes claiming 神田 without 代々木⇄新宿:
the only train through 神田 runs on to 新宿, which is off the route unless that excursion is ridden too.

## 4. Fare ladder

All 33 frontier levels × 6 configurations were recomputed from the table (champion status, best feasible km,
exact / LB), equal to the JSON and the markdown. For the levels in coverage, every row of every champion `ld<L>_1`
and of the fallback routes used as lower bounds (`ld*_2`, lc_18_264, lc_414_538) is in the reference sample, all 7
configurations, both directions: no difference.

| ticket | champion | km | off | a-forbid-no | a-ends-no | a-allow-no | grey-ends-no | a-ends-tb | label confirmed |
|---:|---|---:|---|---|---|---|---|---|---|
| 160 | 北小金–馬橋 | 1035.4 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | exact everywhere |
| 200 | 本千葉–浜野 | 1049.0 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | exact everywhere |
| 210 | 国道–横浜 | 1075.7 | ✗ | ✗ | ✗ | ✓ | ✗ | ✗ | exact only with O3 (a-allow); else LB 1075.5 |
| 260 | 保土ケ谷–国道 | 1078.7 | ✗ | ✗ | ✓ | ✓ | ✓ | ✓ | exact from ends on; off / forbid LB 1078.5 |
| 350 | 国道–東戸塚 | 1083.6 | ✗ | ✗ | ✓ | ✓ | ✓ | ✓ | exact from ends on; LB 1083.4 |
| 440 | 国道–戸塚 | 1087.8 | ✗ | ✗ | ✓ | ✓ | ✓ | ✓ | exact from ends on; LB 1087.6 |
| 530 | 国道–本郷台 | 1089.8 | ✗ | ✗ | ✓ | ✓ | ✓ | ✓ | exact from ends on; LB 1089.6 |
| 810 | 南橋本–川井 | 1093.1 | ✗ | ✗ | ✓ | ✓ | ✓ | ✓ | exact from ends on; LB 1092.9 |
| 910 | 南橋本–白丸 | 1098.3 | ✗ | ✗ | ✓ | ✓ | ✓ | ✓ | exact from ends on; LB 1098.1 |
| 1040 | 南橋本–奥多摩 | 1100.3 | ✗ | ✗ | ✓ | ✓ | ✓ | ✓ | exact from ends on; LB 1100.1 |
| 1410 | 保土ケ谷–浜野 | 1114.7 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | exact everywhere |
| 1600 | 戸塚–浜野 | 1123.8 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | exact everywhere |
| 1790 | 本郷台–浜野 | 1125.8 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | exact everywhere |
| ≥ 2090 | not covered | | nc | nc | nc | nc | nc | nc | LB only; 2420 rises 1128.8 → 1136.2 from ends on |

- The rescuing excursion is essential in every rescued champion direction (reference, 1.5): 160-2-7c-c@横浜
  (東神奈川⇄横浜, O1) for 260–530, 160-2-7b-c@横浜 (鶴見⇄横浜, O2) for 810–1040, 160-2-7c-c@横浜 at O3 for 210.
- a-forbid-no rescues no ladder champion.
- At 2420 the new lower bound 1136.2 km (lc_414_538, 東戸塚–甲府) equals the covered-graph upper bound of
  `src/sweep.py`.
- "exact" refers to the **route length**. See 6.2.

## 5. Reality check against the published 1049.6 km ride

The community plan (mf001 + 日暮里⇄東京 + 神田⇄東京, forward, first train 07:14) has the same shape as the ride of
2023-12-31 / 2024-01-01. On the six published legs:

| published | our plan (2026-27 data) | difference |
|---|---|---|
| 秋葉原 15:05 → 東京 15:09 | 秋葉原 15:05 → 東京 15:09, 山手線 1415G | none |
| 東京 15:15 特急かいじ35号 → 新宿 15:28 | 東京 15:15 かいじ35号 5135M → 新宿 15:28 | none |
| 新宿 15:34 山手線 → 東京 16:07 | 新宿 15:34 山手線 1513G → 東京 16:07 | none |
| 東京 16:09 → 上野 16:14 | 東京 16:11 → 上野 16:18, 山手線 1560G | +2 / +4 min |
| 上野 16:24 常磐線快速 → 松戸 16:47 | 上野 16:24 常磐線快速 1671H → 松戸 16:47 | none |
| 松戸 16:50 → 馬橋 16:55 | 松戸 17:00 → 馬橋 17:05, 1617K | +10 min |

Cause of both differences: the minimum transfer time, not the timetable year. The published trains exist in the
2026 data (東京 16:09 → 上野 16:14 is 宇都宮線 1628E; 松戸 16:50 → 馬橋 16:55 is 1531S). The model asks for 4 minutes
at 東京 and at 松戸; the riders changed in 2 and 3 minutes. With `--min-transfer-scale 0.75` the plan arrives
16:55, and with 0.5 the last five legs are the published ones to the minute.

The published ride also confirms two modelling choices: it enters 神田⇄東京 on a train that calls at 神田 and leaves
on one that passes (the "enter-stop / leave-pass" reading), and it rides excursions to 東京 although 東京 is a
station of its own route (overlap O1 / O2).

## 6. Wording risks

### 6.1 Corrected in the generator (section 7)

1. "an incidental 代々木⇄新宿 excursion that does not change the arrival": false in 20 of 1,836 incidental cases.
2. "(尾久–日暮里 turn)" for the grey rescue of the mf routes: the turn-back is 日暮里⇄上野 on a route through 尾久.
3. cfg description "尾久問題 instances (outside the article wording, staff practice)": the rule table only says the
   community wiki reports an oral JR answer.

### 6.2 Not changed; to be handled where the numbers are quoted

1. **"172 routes flip to feasible"** is the union over all seven configurations. Headline cfg: 148. The first 14
   rows of the flips table are the mf routes, which are grey-only.
2. **Ladder "exact (the value is the level optimum)"** is the optimum of the route length. Kilometres ridden on
   turn-backs are not counted, and the longest ridden distance was computed only for the minimum fare (S4). The
   example plan's 1115.9 km at 1040 yen is a plan found, not an optimum.
3. **Ladder column a-allow-no**: "1075.7 (exact)" at 210 yen needs O3. Under the headline cfg the 210-yen value is
   the lower bound 1075.5.
4. **Headline optimum and overlap**: 1048.1 km needs O2 (日暮里⇄東京 runs over 秋葉原–神田, which the route also
   uses; 東京 is a station of the route) and O1 (新宿 is a station of the route). Without any overlap the proven
   value is 1041.0. The JSON caveats say this; a headline should too.
5. **"optimum arriving by 01/01 24:00"** counts an arrival at exactly 01/02 00:00. 31 of the 66 forward plans of the
   1048.1 candidate and all 66 forward plans of the 1050.7 candidate arrive at that minute.
6. **(b) "pairs still infeasible"** means the best route of the pair is infeasible. Other routes of the pair were
   not tried.
7. **(e)** "no first departure arrives earlier" is a statement about mf001.
8. **`rules[].ever_used`, `used_by_feasible_plan_in`** in the JSON mean "ridden by a representative sweep plan or by
   a feasible S4 candidate". They do not say a rule is unusable. 160-2-1 lists no grey cfg only because S4 was not
   run for grey; 160-4-higashikanagawa, 160-4-kuragano and 160-4-shimmaebashi match 50, 163 and 146 candidate
   routes under a-ends without being ridden by a representative plan.
9. **`counts.flips[].detail[].used`** lists incidental excursions too; `essential` is the field to show.
10. **a-ends-tb description** "the rider buys a 特急券 for that hop": a plan can contain more than one such hop
    (2.3), and on the かいじ hop the rider covers 8.3 km (9.0 km in the community plan) of the ticket route.
11. **`community.note`** calls the plan "the community's published ride". It is a reconstruction on the 2026-27
    timetable and arrives 10 minutes later than published (section 5).
12. **"optimiser bound 1050.7"** in the two no-limited-express rows of the S4 table is refuted, not attained.

Grey and O3 results are never placed in a headline field: `meta.configs` marks only a-ends-no, and no grey
instance is flagged `used_by_headline` or `used_by_optimum_in`.

## 7. Changes made

`src/sweep_turnback.py`, three string literals, no logic:

| where | before | after |
|---|---|---|
| `CFG_DESC['grey-ends-no']` | "… (outside the article wording, staff practice); …" | "… (outside the article wording; only a community-reported oral JR answer); …" |
| `step_report`, essential paragraph | "… an incidental 代々木⇄新宿 excursion that does not change the arrival):" | "… an incidental 代々木⇄新宿 excursion, i.e. one that is not needed for feasibility; it usually leaves the arrival unchanged but in a few route-directions the arrival is later without it):" |
| `step_report`, section (d) | "… feasible under a grey cfg (尾久–日暮里 turn)." | "… feasible under a grey cfg (route through 尾久: no train calls at both 尾久 and 日暮里, so the rider turns back 日暮里⇄上野, oku-grey-\*)." |

The third sentence was checked against the raw timetable: no record calls at both 尾久 and 日暮里.

Re-run: `sweep_turnback.py report` and `sweep_turnback.py export` (18:25–18:26). Compared with the backups in
`tests/verify/work/tbs/before_fix/`:

- `out/turnback_summary.md`: exactly these three sentences differ (and the run-time line).
- `out/turnback.json`: `meta.configs[4].description` and `meta.generated_at` differ; nothing else.
- The four itinerary files are byte-identical.
- The parquet files, the S4 work files and all do-not-modify inputs were not touched (modification times unchanged).

`sweep_tb_numbers.py` and `sweep_tb_json.py` were re-run on the regenerated files: 86 + 51 checks, 0 failures.

## 8. Numbers a web page may quote

| number | cfg | status |
|---|---|---|
| Longest ridden distance at 160 yen: **1048.1 km** (mf002 route 北小金–馬橋 1035.1 km + 日暮里⇄東京 11.6 + 代々木⇄新宿 1.4) | a-ends-no (headline) | proven optimum under the model |
| The same without any overlap: **1041.0 km** (mf001 1035.4 + 日暮里⇄御徒町 5.6) | a-forbid-no | proven optimum |
| The same with O3 allowed: 1048.1 km | a-allow-no | proven optimum |
| With a limited express on turn-back hops: **1050.7 km** (mf002 route + 日暮里⇄東京 + 神田⇄東京 2.6 + 代々木⇄新宿) | a-ends-tb, a-allow-tb | proven optimum |
| Community route 1049.6 km (mf001 + 日暮里⇄東京 + 神田⇄東京), needs a limited express | a-ends-tb | feasible, both directions; infeasible without a limited express (proven) |
| Graph bound 1050.7 km without a limited express | a-ends-no | refuted: no regular train runs through 神田 on these routes |
| Recommended 1048.1 plan: 馬橋 12/31 05:08 → 北小金 01/01 15:21; 32 reverse and 66 forward first departures | a-ends-no | confirmed (reference + replay) |
| Recommended 1050.7 plan: 馬橋 12/31 05:08 → 北小金 01/01 15:21 with かいじ51号 東京 19:15 → 新宿 19:29; 6 reverse first departures | a-ends-tb | confirmed |
| Feasible routes, off → headline: mf 46 → 46, ld 23 → 37, pp 541 → 561, lx 66 → 180 | a-ends-no | confirmed (every covered row by the reference) |
| Routes that become feasible: 148 (22 without overlap, 157 with O3, 163 / 172 with grey) | per cfg | confirmed |
| Minimum-fare pairs with a feasible best route: 541 → 561 of 568 covered (607 pairs) | a-ends-no | confirmed |
| Top-60: no change under any `a` cfg; all 14 infeasible routes feasible with the grey instance oku-grey-m | grey only | confirmed; not a headline |
| Ladder, route km: 260 / 350 / 440 / 530 yen = 1078.7 / 1083.6 / 1087.8 / 1089.8 km; 810 / 910 / 1040 yen = 1093.1 / 1098.3 / 1100.3 km | a-ends-no | exact (champion feasible) |
| Ladder 210 yen: 1075.5 km | a-ends-no | lower bound (1075.7 exact only with O3) |
| Ladder 160 / 200 / 1410 / 1600 / 1790 yen: 1035.4 / 1049.0 / 1114.7 / 1123.8 / 1125.8 km | all | exact, unchanged by turn-backs |
| Ladder 2420 yen: 1136.2 km (2090: 1125.8; higher levels unchanged) | a-ends-no | lower bound |
| Champion mf001: no first departure arrives earlier with turn-backs (29 forward, 47 reverse feasible) | a-ends-no | confirmed |
| 82 already-feasible route-directions arrive earlier thanks to 代々木⇄新宿 (up to 3 h 33 min, mf035 reverse) | a-ends-no | confirmed |
| Example: ld1040_1 奥多摩 12/31 11:00 → 南橋本 01/01 21:47, 1115.9 km ridden | a-ends-no | a plan found (best-found, not an optimum) |

## 9. Open issues

1. The headline depends on policy: overlap O1 / O2, the enter-stop / leave-pass reading of 第160条の4, and one
   out-and-back per excursion. The published ride does the same, but the articles do not address it.
2. `--ltdexp tb` lets a limited express be used on any hop touching a section and lets it cover route kilometres.
   If the intended policy is "only where 第160条の4 needs a passing train", the 1050.7 result is unaffected (the
   かいじ hop is exactly that), but some listed plans would change.
3. Skipped rows carry no arrival and no after-midnight flag. Only one route-direction of the off table arrives after
   midnight (lx_145_695 reverse, 01/02 00:52; its forward direction is in time), so no route-level number is
   affected.
4. The ridden-distance optimum exists for the minimum fare only. For the other ladder levels only the route length
   is known.
5. The candidate set is the best route per pair (plus ladder fallbacks). A pair reported infeasible may have a
   shorter feasible route.
6. Recommended plans have zero-buffer transfers (2.2). The minimum-transfer model is still more cautious than the
   riders of the published trip (section 5).
7. Infeasibility outside S4 rests on the reference search, which shares the timetable loader with the engine. The
   S4 refutations and all feasible plans are also checked from the raw files.
8. The S4 result is for the 607 pairs at 160 yen and for first departures 12/31 04:00–16:00, as defined.

## 10. Re-running

`tests/verify/sweep_tb_run_all.sh` from the project root. Individual run times on this machine (8 cores):

| step | wall time |
|---|---|
| `sweep_tb_numbers.py` | 3 s |
| `sweep_tb_ref.py matches` | 48 s |
| `sweep_tb_ref.py rows` (four selections) | 452 s + 453 s + 851 s + 418 s |
| `sweep_tb_ref.py essential` | 136 s |
| `sweep_tb_bnb.py` | 140 s (of which `brute_tb` 116 s) |
| `sweep_tb_deps.py` | 74 s |
| `sweep_tb_kanda.py`, `sweep_tb_json.py`, replays, self-test | under 1 minute together |
| engine `departures` for 8 candidate-directions + checker + replay | about 4 minutes |
