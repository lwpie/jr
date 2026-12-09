# Independent verification of the turn-back engine (`src/schedule.py --turnback`)

This file has two parts. **Round 2** (below) verifies the engine change E1–E5 of 2026-12-08. **Round 1** (further
down, kept as written) is the first verification of the turn-back mode; its finding F1 is what E1 and E2
implement.

# Round 2 — engine change E1–E5

Date 2026-12-08. Verified file: `src/schedule.py`, sha256 `f8a70e1c…20e5555b` (as received; unchanged by this
verification). Rule table: `data/turnback_rules.json`, version `2026-12-08-v3` (57 instances), sha256 `72d3656d…`.

The change under test:

- **E1** after an excursion at J1, a hop from J1 into the section of a later excursion (boarding at J1, or staying on board);
- **E2** one train hop from inside the section of one excursion into the section of a later one ("chained");
- **E3** overlap mode `ends` and overlap levels O0–O3 in the output;
- **E4** `--ltdexp no|tb|all` (`tb`: a limited express may be used only on a hop that touches a turn-back section);
- **E5** rule table v3 as the default.

## Verdict

**PASS. No defect was found, and `src/schedule.py` was not changed.**

- The engine equals my explicit-walk reference in every comparison, now under the full walk definition (which
  includes the E1 and E2 hops), for overlap forbid / ends / allow and limited expresses no / tb / all:
  17,000 random cases, 74 hand cases with hand-computed results, 10,198 first-departure comparisons on 18 real
  routes (plus 1,256 per-walk, 3,863 if-missed and 441 full-slack comparisons), and 1,768 route directions of the
  turn-back route files with their listed excursions required.
- Every engine itinerary in those runs also passed my legality checker. The checker now knows `ends`, the
  overlap levels and `--ltdexp tb`.
- 53 of 53 engine mutants are detected (23 from round 1, 30 new ones for E1–E4).
- With `--turnback off` or no flag, the output is byte-identical to the previous code (98 files compared).
- The S1 matcher equals mine on 2,354 route files (28,248 combinations). The 鶴見問題 shape matches no instance of
  rule 160-2-7.
- The five headline plans are feasible with exactly the expected distances. All eight plans (both directions)
  and all 312 plans of their departures files replay correctly against the raw timetable.

Points you should know (none is an engine defect; details in section 6):

1. **mf002 forward with all three excursions (1050.7 km) arrives at 01/02 00:00**, after 43 h 08 min, for every
   feasible first departure. The reverse direction arrives 01/01 15:21.
2. **The engine's mf001 plan arrives 10 minutes after the riders' reported trip** (17:05 instead of 16:55), because
   two of their changes took 2 and 3 minutes and the model requires 4.
3. `ld210_1` and `pp_208_230` are feasible only with `--tb-overlap allow` (level O3), so not under the headline policy.
4. The `tb_*-noltd_*` route files still list the 神田 excursion, which cannot be ridden without a limited express.
5. `overlap_stations` is not cut when an excursion is required or ridden only part of the way.

## What was changed in the harness

| file | change |
|---|---|
| `tests/verify/check_turnback.py` | own `overlap_level()` (O0–O3 as defined in the task); the own matcher cuts for `ends` and returns a level per apex; limited-express modes no / tb / all; new checks `[o]` (overlap policy) and, for tb, `[d]` per limited-express hop; new fields checked: `overlap_level` (turnbacks[] and matched[]), `max_overlap_level`, `legs[].ltdexp`, `ltdexp_legs`; `matched[]` is now also checked when `--tb-require` is used; default apex of `--tb-require iid` = far end of that instance's own section |
| `tests/verify/ref_turnback.py` | reference default is now mode `walk`; limited-express modes; `compare` takes configs `mode:overlap:ltdexp` and `--require`; counts the plans that use the new hop shapes; `designed` reads the new route-file configs (`a-ends-ltd` …) and allows for further optional excursions |
| `tests/verify/attack_turnback.py` | 37 new hand cases (E1a–E4g); a second random generator `gen_multi` built around two or three junctions; configs forbid / ends / allow × no / tb / all; 30 new mutants (N1–N30); checker-power test extended; the obsolete in-memory candidate patch removed |
| `tests/verify/work/tbv2/` | scripts and logs of this round: `matchscan3.py`, `replay_headline.py`, `compare_all.sh`, `compare_extra.sh`, `designed_all.sh`, `headline_gen.sh`, `replay_all.sh`, `cli_flags.sh`, `run_regress_all.sh`, `summarize.py`, `final/`, `headline/`, `*.log` |

Independence is as in round 1: from `src/schedule.py` the checker and the reference use only the data loaders,
`Transfers`, `HOP_VIA`, `Network.adj` / `dist_from` and the time helpers. Nothing of `tests/tb_chain_fuzz.py` or
`tests/test_turnback.py` is used. `replay_headline.py` imports nothing from the project at all.

How the reference handles the new features:

- **E1, E2**: the reference enumerates explicit walks and accepts every train hop whose real path is a slice of the
  walk. A hop from J-after of one excursion into the next section, and a hop from inside one section into the next,
  are ordinary slices. No special case exists for them.
- **ends and levels**: the own matcher cuts the section before its first station equal to R[0] or R[n−1]. The level
  of every apex is computed by `overlap_level()` directly from the task's definition and, in the checker, a second
  time from the stations actually ridden.
- **tb**: per walk, a limited-express hop is kept only if one of its two ends lies strictly inside an excursion of
  that walk. The checker applies the same rule to every hop between two consecutive calls of an itinerary.

## 1. Reference == engine

### Hand cases

`attack_turnback.py hand`: 74 cases (37 from round 1, 37 new), each with a hand-computed expectation that the
engine and the reference must both meet; the checker must accept the engine's itinerary. **0 problems**
(`work/tbv2/attack_hand.log`). No expected value had to be corrected: engine and reference met all 37 new
expectations as first written.

| change | cases | what they pin down |
|---|---|---|
| E1 | E1a–E1i | on board through J1 into the next section; changing at J1 (and not when J1 needs 30 min); second excursion of kind pass with the entering / leaving train stopping or not (all four combinations); first excursion of kind pass entered on a stopping train cannot be left on a train that calls at J1; a required excursion in between blocks the hop |
| E2 | E2a–E2n | chained hop; pass on either or both sides; no on-board reversal into a chained hop (one record, linked records) or out of one, but a change onto the same train after the transfer time; non-shortest real path rejected, accepted with a HOP_VIA entry; no chained hop between two sections of one junction; a chained hop over the junction of a required excursion is not usable |
| E3 | H7b, E3a–E3g | levels 1, 2 and 3 on separate networks; R[0] and R[n−1]; `ends` rides levels 1–2 and cuts before the terminus; two route stations in a row that are not neighbours on the route are level 1; level of the part ridden versus level of the section |
| E4 | E4a–E4g | chained limited express; limited express through J after an excursion; plain-route limited express only with `all`; no J2 copy; only the section hop of a longer limited express; `tb` without a matched excursion behaves like `no` |

### Random differential test

`attack_turnback.py random`. Each case is checked in both directions for {a, grey} × {forbid, ends, allow} with
limited expresses off. If the case has a limited express, `tb` is added on three of those pairs and `all` on two;
otherwise `tb` on one. Per config: matcher with levels, the first-departure set, the arrival for every first
departure, the open search, legality and arithmetic of every itinerary. On two or three configs also
`departures()`, `options()`, `explain()`, if-missed and full-slack, every `--tb-require iid@apex`, every merged
instance id as `--tb-require iid`, two required excursions, `--tb-disable`.

| seeds | cases | problems |
|---|---:|---:|
| 11, 12, 13, 14 | 4 × 2500 | 0 |
| 21, 22 | 2 × 2000 | 0 |
| 31, 32 (after one more story type was added to the generator) | 2 × 1500 | 0 |
| **total** | **17,000** | **0** |

What those cases exercised, counted over the 1,571,238 engine plans that were compared and legality-checked
(first-departure runs only):

| shape | plans |
|---|---:|
| chained hop (E2) | 45,235 (2,252 of them on a limited express) |
| hop from J after an excursion into a later section (E1) | 30,361 (22,026 staying on board through J) |
| riding a limited express with `tb` / with `all` | 35,880 / 38,932 |
| excursion of level 1 / 2 ridden under `ends` | 9,424 / 2,318 |
| excursion of level 1 / 2 / 3 ridden under `allow` | 12,529 / 3,109 / 13,036 |

The classic generator of round 1 is still 40 % of the cases. Its cases for a given seed are the same as before.

### Real data

`ref_turnback.py compare`. Ten configs per route direction: {a, grey} × {forbid, ends, allow} with limited
expresses off, and a:ends and grey:allow with `all` and with `tb`. Per-walk and if-missed runs use grey:allow:tb.

| run (log in `work/tbv2/final/`) | routes | first-dep comparisons (engine feasible) | per-walk (feasible) | if-missed | full-slack | problems |
|---|---|---:|---:|---:|---:|---:|
| `cmp_head` | mf001, mf002 | 890 (802) | 420 (259) | 460 | 18 | 0 |
| `cmp_full_mf001` (all 236 first departures; a:allow:all, a:ends:tb) | mf001 | 944 (152) | – | 301 | 0 | 0 |
| `cmp_full_mf002` (60 departures; a:ends:tb) | mf002 | 120 (93) | – | 309 | 24 | 0 |
| `cmp_named` | ld210_1, ld1040_1, pp_208_230, mf014 | 1930 (495) | 176 (28) | 586 | 80 | 0 |
| `cmp_more` | pp_353_422, pp_203_422, pp_146_352, mf018, lc_227_615, pp_422_455, ld3190_1, pp_199_352 | 2400 (811) | 336 (37) | 819 | 104 | 0 |
| `cmp_tbroutes` | tb_a-allow-ltd_L00260, tb_a-allow-ltd_p05, tb_a-allow-ltd_L06600, tb_a-forbid-ltd_L06930 | 610 (130) | 324 (6) | 147 | 24 | 0 |
| `req_A1` … `req_A4` (headline requirements, all 236 first departures) | mf001, mf002 | 1888 (312) | – | 1241 | 191 | 0 |
| `req_A1_noltd`, `req_A3_noltd` (神田 required, no limited express) | mf001, mf002 | 1416 (0) | – | 0 | 0 | 0 |
| **total** | **18 routes** | **10,198 (2,795)** | **1,256 (330)** | **3,863** | **441** | **0** |

Notes on the table:

- 0 arrival mismatches, 0 first-departure-set differences, 0 illegal itineraries, 0 matcher differences.
- The six `tb_*` files that round 1 used no longer exist: `out/routes_turnback` was regenerated at 15:04 with
  884 files and new names. I used four of the new files instead. `tb_*_L00160` has the same stations as mf002.
- Excursions actually ridden by the engine in these runs: 160-4-yoyogi@新宿, 160-2-1@東京, 160-2-7b-c@横浜,
  oku-grey-m@上野, 160-4-kanda@東京, 160-2-7c-c@横浜, 160-2-8a@安善.
- **Chained hops on real data** occur only when both 代々木 and 神田 are ridden. That is the case in `req_A3`
  (72 feasible plans, each with one chained limited-express hop 新宿⇄東京), in the per-walk runs of mf002 and in
  100 plans of section 7. Without a requirement no best plan on these routes uses a chained hop.
- **E1 hops do not occur in any real-data plan** of this round (round 1 found no such train hop in the timetable
  either). E1 is therefore verified on synthetic cases only: the hand cases E1a–E1i and 30,361 random plans.
- lc_227_615, ld3190_1, tb_a-allow-ltd_p05, tb_a-allow-ltd_L06600 and tb_a-forbid-ltd_L06930 are infeasible in every
  config, so they only confirm "infeasible = infeasible".

## 2. Mutants

`attack_turnback.py mutants` (`work/tbv2/mutants.log`, `mutants_seed2.log`): 53 textual mutants of the engine, each
run against the hand cases and 300 random cases. **53 of 53 detected, with two different seeds.**

The 30 new mutants:

| change | mutants |
|---|---|
| E1 | N1 hop missing; N2 also at the same junction (re-entry); N3 enters copy S of a pass excursion; N12 may skip a required junction |
| E2 | N4 chained hop missing; N5 between two sections of one junction; N6 no real-path check; N7 enters copy S; N8 only from copy P; N9 / N10 on-board reversal before / after the chained hop; N11 may skip a required junction; N13 `tb` names one section only; N14 `tb_part` not `link` |
| E3 | N15 / N16 `ends` cuts at one terminus only; N17 `ends` = allow; N18 `ends` = forbid; N19 level 2 reported as 1; N20 level 2 without a shared edge; N21 level 3 only for R[0]; N22 level of the whole section instead of the part ridden; N23 level not cut for a required apex; N24 `max_overlap_level` from the matched sections |
| E4 | N25 tb = all; N26 tb = no; N27 tb keeps the J2 copy; N28 tb without excursions uses limited expresses; N29 `legs[].ltdexp` always false; N30 tb drops the E1 hop |

Every new mutant N1–N30 is detected by the hand cases, and each is also detected by the random cases alone.
For N11 and N12 the 300 random cases of seed 1 are not enough, those of seed 2 are. The old mutants M15 and M26
are detected only by the random cases, as in round 1.

`attack_turnback.py checker` (`work/tbv2/attack_checker.log`): the checker alone, without the reference, rejects
the itineraries of 25 mutants that produce illegal trips and of 10 mutants that only report wrong fields, 21
tampered copies of a correct itinerary, and 4 correct itineraries judged under a narrower policy (level 3 under
`ends`, level 1 under `forbid`, plain-route limited express under `tb`, chained limited express under `no`).
0 misses.

## 3. Off mode

`work/tbv2/run_regress_all.sh` (`regress.log`), all run today on the same data:

| set | compared with | files | differ |
|---|---|---:|---:|
| `data/work/tb_baseline/run_baseline.sh`, no flag | `tb_baseline/before/` | 11 | 0 |
| the same with `--turnback off` | `tb_baseline/before/` | 11 | 0 |
| my `regress.sh` (20 commands: JSON, stdout, Markdown), no flag | the previous code, run today | 38 | 0 |
| the same with `--turnback off` | the previous code, run today | 38 | 0 |

The previous code's output today also equals its output from round 1 (38 files).

CLI flags (`work/tbv2/cli_flags.log`), all in off mode: `--ltdexp no` is byte-identical to no flag; `--ltdexp all`
is byte-identical to `--allow-ltdexp`; `--ltdexp tb` differs from no flag only by `flags.ltdexp`. `--allow-ltdexp
--ltdexp tb`, an unknown `--ltdexp` or `--tb-overlap` value, and `--tb-require` of a section that `ends` cuts away
are clean errors.

Existing suites: `tests/test_schedule.py` 17 tests OK; `tests/test_turnback.py` 54 tests OK;
`tests/validate_itinerary.py` on both champion plans files 29 + 47 plans, 0 errors, 0 warnings;
`tests/xcheck_optimality.py --skip-profile` 0 differing cases, 0 undetected mutations.

Speed was not re-measured. The machine ran other heavy jobs throughout (load 10–20 on 8 cores), so timings would
not be meaningful.

## 4. S1 matcher and rule 160-2-7

`work/tbv2/matchscan3.py` (`matchscan3.log`), rule table v3:

- **Every route file** of `out/routes` (162), `out/routes_pairs` (1308) and `out/routes_turnback` (884) × 2
  directions × {a, grey} × {forbid, ends, allow}: 28,248 combinations, 34,238 matched excursions, 76,148 apex
  levels. Compared: junction index, instance id, kept section, kind, grade, overlap stations, merged ids, level of
  the section and of every apex, unsupported and dropped lists. **0 differences.**
- Kept sections by level: forbid 5,586 × O0; ends 2,670 × O0, 8,932 × O1, 2,616 × O2; allow 2,618 × O0, 8,932 × O1,
  2,608 × O2, 276 × O3. So forbid keeps only O0 and ends never keeps O3.
- **Rule 160-2-7** against a hand-coded oracle that is not derived from the JSON. The oracle and both matchers
  agree on every route direction.
  - 20 route directions contain the 鶴見問題 shape (品川 → 西大井 → 武蔵小杉 → 新川崎 → 鶴見 → …). **None matches a
    160-2-7 instance.**
  - 636 route directions match one: 432 coming from 武蔵中原, 204 from 向河原.
  - No route file starts at 新川崎, 武蔵小杉 or 西大井 and runs to 鶴見. Those cases are covered by 31 synthetic
    station lists (4 orientations, 2 modes each): 10 鶴見問題 shapes that must match nothing, and 21 lists from
    武蔵中原 / 向河原 or starting at 新川崎 / 武蔵小杉 / 西大井, for all six right-hand sides. 0 differences.

## 5. Headline plans

All with `--turnback a --tb-overlap ends`, start 04:00 (`work/tbv2/headline_gen.sh`). Day 0 = 12/31, day 1 = 01/01.

| plan | direction | ridden km | trip | feasible first departures (of 118 on 12/31) | max level | limited express |
|---|---|---:|---|---|---|---|
| A1 mf001 + 160-2-1@東京 + 160-4-kanda@東京, `--ltdexp tb` | forward | 1049.6 | 12/31 04:52 → 01/01 17:05 | 29: 04:52–09:43 | O2 | かいじ35号 東京 15:15 → 新宿 15:28 (01/01) |
| | reverse | 1049.6 | 12/31 04:45 → 01/01 18:21 | 39: 04:45–10:24 | O2 | かいじ2号 新宿 08:44 → 東京 08:58 (12/31) |
| A2 mf001 + 160-2-1@東京, `--ltdexp no` | forward | 1047.0 | 12/31 04:52 → 01/01 17:05 | 29: 04:52–09:43 | O2 | none |
| | reverse | 1047.0 | 12/31 04:45 → 01/01 17:21 | 45: 04:45–11:23 | O2 | none |
| A3 mf002 + 160-2-1@東京 + 160-4-kanda@東京 + 160-4-yoyogi@新宿, `--ltdexp tb` | forward | 1050.7 | 12/31 04:52 → **01/02 00:00** | 66: 04:52–15:29 | O2 | かいじ2号 新宿 08:44 → 東京 08:58 (01/01), chained |
| | reverse | 1050.7 | 12/31 04:45 → 01/01 15:21 | 6: 04:45–06:05 | O2 | かいじ51号 東京 19:15 → 新宿 19:29 (12/31), chained |
| A4 mf002 + 160-2-1@東京 + 160-4-yoyogi@新宿, `--ltdexp no` | forward | 1048.1 | 12/31 04:52 → 01/01 20:06 | 66: 04:52–15:29 | O2 | none |
| | reverse | 1048.1 | 12/31 04:45 → 01/01 15:21 | 32: 04:45–09:25 | O2 | none |

The trip column is the best arrival. Levels: 160-2-1@東京 is O2 (it shares the route edge 秋葉原–神田), the 神田 and
代々木 excursions are O1.

How these were verified:

- **Engine == reference for every first departure** (236 candidates, both days) with the requirements applied on
  both sides: `req_A1` … `req_A4`, 0 problems. The feasible sets, windows and best arrivals above are the same in
  the reference.
- **Negative control**: with 神田 required and `--ltdexp no`, engine and reference are infeasible for all 236 first
  departures on mf001 (ends and allow) and mf002. So 1049.6 and 1050.7 km need a limited express.
- **Replay against the raw timetable** (`work/tbv2/replay_headline.py`, `replay_all.log`). The script reads the
  parquet files, the night file, the transfer table and the rule table directly. It checks: train record and
  number, boarding and alighting minute, cancellations, linked records, the stations of every hop, the walk as
  route plus claimed excursions, km, the pass rule, the turn as a change of train, overlap level and policy,
  limited-express rule, transfer times and the overnight rule. All 8 plans and all 312 plans of the 8 departures
  files are OK.
- **Legality checker** on the same CLI files (`headline_checker.log`): 320 itineraries OK, 0 bad.

Turn-back legs (from the replay):

- **A1 forward**: 秋葉原 15:05 → 東京 15:09 山手線 1415G (calls at 神田); 東京 15:15 → 新宿 15:28 かいじ35号 5135M
  (runs through 神田); 新宿 15:34 → 東京 16:07 山手線 1513G; 東京 16:11 → 上野 16:18 山手線 1560G; 上野 16:24 → 松戸
  16:47 常磐線快速 1671H; 松戸 17:00 → 馬橋 17:05 1617K.
- **A1 reverse**: 松戸 05:05 → 上野 05:24 450H; 上野 05:28 → 東京 05:35 401G; 東京 05:43 → 新宿 06:16 山手線 506G;
  新宿 08:44 → 東京 08:58 かいじ2号 5102M (runs through 神田); 東京 09:02 → 秋葉原 09:06 山手線 872G (calls at 神田).
- **A2 forward**: 新宿 15:30 → 東京 16:03 山手線 1531G; 東京 16:09 → 上野 16:14 1628E; 上野 16:24 → 松戸 16:47 1671H;
  松戸 17:00 → 馬橋 17:05.
- **A3 forward**: 大崎 19:01 → 新宿 19:12 埼京線 1819F (runs through 代々木); 新宿 01/01 08:44 → 東京 08:58 かいじ2号
  (one hop out of 代々木・新宿 and into 神田・東京, through both junctions); 東京 09:02 → 秋葉原 09:06 872G; later
  新宿 22:37 → 東京 23:11 2201G; 東京 23:19 → 上野 23:24 1950E; 上野 23:31 → 松戸 23:50 2351H; 松戸 23:56 → 馬橋 24:00.
- **A3 reverse**: 秋葉原 19:00 → 東京 19:04 京浜東北線 1861C (calls at 神田); 東京 19:15 → 新宿 19:29 かいじ51号
  5151M (chained); 新宿 19:34 → 大崎 19:44 埼京線 1944K (runs through 代々木).
- **A4 forward**: 大崎 19:01 → 新宿 19:12 埼京線 1819F; 新宿 19:19 → 神田 19:31 中央線快速 1878T (both run through
  代々木). **A4 reverse**: 神田 19:08 → 新宿 19:20 中央線快速 1969T; 新宿 19:27 → 品川 19:46 山手線.

Pass rule in these plans: 神田 is entered on a train that calls there and left on a limited express that runs
through (A1 forward, A3 reverse), or the other way round (A1 reverse, A3 forward). 代々木 is always passed by
at least one of the two trains.

**Comparison with the riders' report** (A1 forward). All six reported trains exist in the raw timetable for 01/01
with exactly the reported times.

| riders | in the raw timetable | engine (A1 forward) |
|---|---|---|
| 秋葉原 15:05 → 東京 15:09 | 山手線 1415G | same train |
| 東京 15:15 → 新宿 15:28 かいじ35号 | 5135M, limited express, no call between | same train |
| 新宿 15:34 → 東京 16:07 山手線 | 1513G | same train |
| 東京 16:09 → 上野 16:14 | 1628E 宇都宮線, non-stop | 16:11 → 16:18 山手線 1560G |
| 上野 16:24 → 松戸 16:47 常磐線快速 | 1671H | same train |
| 松戸 16:50 → 馬橋 16:55 | 1531S | 17:00 → 17:05 1617K |

The two differences are changes of 2 minutes (東京) and 3 minutes (松戸); the model's minimum is 4. With
`--min-transfer-scale 0.5` the engine arrives 16:55 and uses the riders' last five trains. Its 秋葉原 → 東京 ride is
then the 14:46 山手線 instead of the 15:05 one, because the earlier part of the trip is also faster.

## 6. Observations and open issues

None of these is a defect of the engine against its stated semantics.

1. **A3 forward ends at 01/02 00:00.** On mf002 forward the rider reaches 新宿 at 19:12 on 12/31. In the raw
   timetable the only trains that run through 神田 on the 中央線 side are limited expresses: 8 from 新宿 to 東京
   (新宿 08:44–11:56) and 12 from 東京 to 新宿 (東京 15:15–22:45). So the plan waits 13 h 32 min at 新宿 for かいじ2号
   on 01/01 and reaches 馬橋 at 24:00. All 66 feasible first departures arrive then. Whether an arrival at 24:00
   on 01/01 counts as "within 12/31–1/1" is your call. The reverse direction has no such problem but only 6
   feasible first departures (04:45–06:05).
2. **Minimum transfer times decide the last 10 minutes of A1.** See the comparison above. If the riders' 2- and
   3-minute changes at 東京 and 松戸 are considered realistic, the transfer table is conservative there.
3. **`ld210_1` and `pp_208_230` need level O3.** Their only usable section ends at the route's own last station
   (横浜, 安善). They are infeasible with `forbid` and `ends`, feasible with `allow`. `ld1040_1` and
   `tb_a-allow-ltd_L00260` are feasible with `ends`.
4. **`tb_*-noltd_*` route files list excursions that need a limited express.** For example
   `tb_a-ends-noltd_L00160` (= mf002) lists 160-4-kanda@東京 and 1050.7 km. Without a limited express that
   excursion cannot be ridden on this route; the scheduled figure is 1048.1 km. This concerns the route
   optimiser's files, not the scheduler.
5. **`overlap_stations` is not cut.** With `--tb-require 160-2-1@上野` on mf001, `matched[]` reports section
   日暮里–鶯谷–上野 and level 0 but still `overlap_stations` 秋葉原, 神田, 東京. `turnbacks[].overlap_stations` is
   likewise that of the whole kept section, not of the part ridden. This predates E1–E5. I did not change it,
   because other code may read the field; the checker expects the current behaviour.
6. **Default apex of `--tb-require iid`** is the far end of that instance's own section, also when a longer
   instance on the same (junction, first station) represents it. The checker and reference now follow this, and
   the random test requires every merged instance id.
7. The implementer's report says the riders' 15:05 train was a 京浜東北線快速. In the raw timetable the only
   train 秋葉原 15:05 → 東京 15:09 is 山手線 1415G. This changes nothing.

## 7. Designed excursions of the turn-back route files

`ref_turnback.py designed` (`work/tbv2/designed_all.sh`, `designed_all.log`): every file of the current
`out/routes_turnback` (884 files, 12 configs) in both directions, with all excursions listed in the file required
at their listed apex, plan from 04:00; `-ltd` files run with `--ltdexp tb`, `-noltd` files with `--ltdexp no`.

- 1768 route directions, **0 problems**: the engine's arrival equals the reference everywhere, and every feasible
  itinerary is legal.
- 844 are feasible. In each of those the distance of the listed excursions equals the file's `ridden10`, and their
  overlap level equals the file's.
- 100 feasible plans contain a chained hop and 220 a limited-express leg.
- 40 feasible plans ride one more excursion than the file lists (always 160-4-yoyogi@新宿, files `r04`, `r05`, `r15`,
  `r16`). In `r04`, `r05` and `r16` the 神田 excursion is only reachable by the chained limited express 新宿⇄東京,
  which brings the 代々木 excursion with it.

Feasible route directions per config (of 148; forbid: of 146). The grey configs give the same numbers as a.

| | forbid | ends | allow |
|---|---:|---:|---:|
| `-ltd` (`--ltdexp tb`) | 92 | 81 | 87 |
| `-noltd` (`--ltdexp no`) | 92 | 32 | 38 |

Under `a-ends-noltd` every file that lists 160-4-kanda@東京 is infeasible (108 route directions). That is item 4
of section 6.

## 8. Changes to `src/schedule.py`

None.

## Commands (project root)

```sh
PY=".venv/bin/python -I"
# legality of any turn-back output (settings are read from the file's flags)
$PY tests/verify/check_turnback.py tests/verify/work/tbv2/headline/plan_A1_fwd.json --route out/routes/mf001.json
# engine vs reference; configs are mode:overlap:ltdexp
$PY tests/verify/ref_turnback.py compare out/routes/mf001.json --ndep 20 --perwalk 5 --missed 3 \
    --configs a:forbid:no,a:ends:no,a:allow:no,grey:forbid:no,grey:ends:no,grey:allow:no,a:ends:all,grey:allow:all,a:ends:tb,grey:allow:tb
$PY tests/verify/ref_turnback.py compare out/routes/mf002.json --ndep 1000 --missed 4 --configs a:ends:tb \
    --require 160-2-1@東京,160-4-kanda@東京,160-4-yoyogi@新宿
sh tests/verify/work/tbv2/compare_all.sh head|named|more|req ; sh tests/verify/work/tbv2/compare_extra.sh headfull|tbroutes
$PY tests/verify/work/tbv2/summarize.py
sh tests/verify/work/tbv2/designed_all.sh        # all out/routes_turnback files, designed excursions required
# matcher, rule 160-2-7
$PY tests/verify/work/tbv2/matchscan3.py
# headline plans: generate, replay against the raw timetable
sh tests/verify/work/tbv2/headline_gen.sh plan ; sh tests/verify/work/tbv2/headline_gen.sh departures
sh tests/verify/work/tbv2/replay_all.sh
# synthetic
$PY tests/verify/attack_turnback.py hand | random --n 2500 --seed 11 | mutants --jobs 8 | checker | gap | coverage
# off mode
sh tests/verify/work/tbv2/run_regress_all.sh ; sh tests/verify/work/tbv2/cli_flags.sh
```

# Round 1 — first verification of the turn-back mode

The text below is the report of the first verification, kept as written. Read it with these changes in mind:

- **F1 is closed.** E1 and E2 implement both shapes of F1. The engine now equals the reference definition `walk`,
  not `s3`. `attack_turnback.py gap` shows the two cases G1 and G2 as feasible in the engine.
- The candidate patch and the option `--engine-patch` no longer exist. `--ref-mode s3` still exists, but the engine
  is no longer expected to match it.
- The rule table then was draft2. In v3 the instances of rule 160-2-7 have new ids (for example `160-2-7b-c`).
- The `tb_a-allow_*` and `tb_a-forbid_*` route files named below no longer exist; `out/routes_turnback` was regenerated.
- The checker's letters a–e and r are unchanged; round 2 added `o`.

Date 2026-12-08. Verified file: `src/schedule.py`, sha256 `e2b977e2…0ed1e8a` (unchanged by this verification).

## Verdict

**PASS, with one reported gap in the semantics text (not a defect against it).**

- No illegal itinerary, no wrong arrival, no arithmetic error and no regression was found.
- The engine implements S0–S6 exactly as written. Against a reference built from the letter of S3 it agrees in
  every comparison: 5208 first-departure comparisons on 19 real routes, 348 route directions of the turn-back
  variant routes with their designed excursions required, and 14,420 random synthetic cases.
- With `--turnback off` (or no flag) the output is byte-identical to the previous code.
- **Gap F1:** the letter of S3 is narrower than the explicit-walk definition used for the legality checker. After
  an excursion at J1 the engine cannot board (or stay on) a train that runs from J1 non-stop into the section of
  a *later* excursion. The engine then reports a later arrival or "infeasible" for a trip that is legal.
  It never produces an illegal trip. With default flags this cannot happen on any of the 1644 route files.
- `src/schedule.py` was **not changed**. A 3-line candidate patch for F1 is given below and proven in memory, but
  whether to widen S3 is a decision about the semantics, so it is left to you.

## What was written

| file | purpose |
|---|---|
| `tests/verify/check_turnback.py` | independent legality checker (checks a–e, plus S5 require) |
| `tests/verify/ref_turnback.py` | independent reference (explicit walks) and the comparison drivers |
| `tests/verify/attack_turnback.py` | synthetic attacks: hand cases, random differential test, engine mutants |
| `tests/verify/work/tbv/` | logs and result files quoted below (`final/`, `cli/`, `reg_*`, `*.log`) |

Independence: from `src/schedule.py` the checker and the reference use only the data loaders, `Transfers`,
`HOP_VIA`, `Network.adj` / `dist_from` and the time helpers. Matching (S1), hop expansion, walk parsing, the
'pass' rule, transfer and overnight checks, the search and all arithmetic are re-implemented.

The reference does not use positions, copies or the two-label trick. It enumerates explicit walks (per junction:
no excursion, or one excursion to every apex), and handles kind 'pass' by two walk variants whose union is the
legal set: "no hop departs from J-before" and "no hop arrives at J-after". It keeps every arrival time per
(walk index, arriving railway).

## 1. Legality checker

`check_turnback.py FILE... --route ROUTE.json` accepts plan, departures and options files. It reads the settings
from the file's `flags` block.

- **a** every leg is resolved in the raw records (day offset, cancelled instances, linked records) at exactly the
  stated times.
- **b** every hop is expanded to the stations ridden; the concatenation must parse as R with excursions inserted,
  each from the checker's own matcher, each at most once, one per junction, and the turn must be a change of train.
- **c** kind 'pass': the entering or the leaving train has no call at J.
- **d** legs connect, minimum transfer times, overnight window at every waiting station, no limited express.
- **e** `turnbacks[]`, `ridden_km`, `total_km`, leg `km`, `overlap_stations`, `from_idx/to_idx`, `from_off/to_off`,
  `tb`, `tb_part`, `transfers[]` fields, `turnback_cfg.matched/unsupported`, start/end/duration.

Does the checker reject wrong itineraries on its own? `attack_turnback.py checker`: 13 engine mutants produce
wrong itineraries on the hand cases, and all are rejected with the expected error class. 16 tampered copies of a
correct itinerary (times, day suffix, disconnected legs, km, flags, turnbacks, transfer table, window, limited
express) are all rejected. 0 misses (`work/tbv/attack_checker.log`).

Engine output through the CLI (`work/tbv/cli_gen.sh`, files in `work/tbv/cli/`), every plan checked:

| file | config | plans | result | excursions ridden |
|---|---|---:|---|---|
| departures ld210_1 fwd / rev | a, allow | 15 / 38 | all ok | 160-4-yoyogi@新宿, 160-2-7c@横浜 |
| departures mf014 fwd / rev | grey, forbid / allow | 48 / 45 | all ok | oku-grey-m@上野 |
| departures pp_208_230 fwd / rev | a / grey, allow | 2 / 12 | all ok | 160-2-8a@安善, 160-4-yoyogi@新宿 |
| departures mf001 fwd | grey, allow | 29 | all ok | none |
| options mf001 rev, ld1040_1 fwd | grey / a, allow | 6 + 2 itineraries | all ok | 160-2-7b@横浜, 160-4-yoyogi@新宿 |
| plan mf001 rev `--tb-require 160-2-1` | a, forbid | 1 | ok | 160-2-1@御徒町 (1041.0 km) |
| plan pp_208_470 fwd / rev (2-station route) | a, forbid | 1 / 1 | ok | 160-2-8b@安善 |

The implementer's headline results are confirmed: ld210_1 forward 12/31 05:58 → 01/01 20:02 with 1080.7 km ridden;
pp_208_230 1020.3 km; mf014 feasible only with grey, 1034.2 km.

## 2. Reference comparison on real data

`ref_turnback.py compare` runs, per route and direction, the four configs (a/grey × forbid/allow). For every
chosen first departure d it compares `search(start=d, latest_board=d)` with the minimum over the explicit walks.
It also runs:

- **per-walk**: every excursion choice forced through `--tb-require iid@apex` plus `--tb-disable`, against the
  reference for exactly that walk;
- **if-missed**: every transfer's `if_missed_arrival_abs` from `plan_for()`, against the reference started from
  that standing point (section positions included);
- **full-slack**: for transfers at or next to a section, the `latest_dep_same_arrival` and `latest_dep_feasible`
  claims, each tested at the claimed minute and one minute later.

Every engine itinerary is also put through the legality checker, and every reference itinerary too.

| run (log in `work/tbv/final/`) | routes | first-dep comparisons (engine feasible) | per-walk (feasible) | if-missed | full-slack | problems |
|---|---|---:|---:|---:|---:|---:|
| `cmp_mf001` (all 236 first departures) | mf001 | 1888 (304) | 336 (35) | 228 | 0 | 0 |
| `cmp_named` | ld210_1, ld1040_1, pp_208_230, mf014 | 1240 (252) | 264 (32) | 841 | 115 | 0 |
| `cmp_more` | pp_353_422, pp_203_422, pp_146_352, mf018, lc_227_615, pp_422_455, ld3190_1, pp_199_352 | 1448 (522) | 560 (67) | 818 | 104 | 0 |
| `cmp_tbroutes` | tb_a-allow_001/002/006/007/104, tb_a-forbid_102 | 632 (374) | 880 (249) | 747 | 76 | 0 |
| **total** (38 route directions) | 19 routes | **5208 (1452)** | **2040 (383)** | **2634** | **295** | **0** |

Notes on the table:

- 0 arrival mismatches, 0 first-departure-set differences, 0 illegal itineraries, 0 matcher differences.
- The same runs also evaluate the wider "walk" definition (see F1): 0 differences on real data.
- The extra routes cover junctions at 鶴見 / 新子安 / 東神奈川 (160-2-7b/c/e/f, including the junction as route
  terminus), 日暮里 (160-2-1, oku-grey-m/w), 神田, 代々木, 品川 (160-2-3e, junction as terminus) and 武蔵白石.
- lc_227_615 and ld3190_1 (pass rules with 3- and 5-station sections) are infeasible in every config, so they only
  confirm "infeasible = infeasible". Feasible pass excursions with long sections are covered by the random tests.
- On mf001 the best plans never ride an excursion, so there the excursions are exercised by the per-walk runs.

Further real-data checks:

- **Matcher** (`work/tbv/matchscan.py`): own S1 matcher against the engine for all 1644 route files, both
  directions, four configs: 13,152 combinations, 11,236 matched excursions, 0 differences. No compound instance
  matches any route file.
- **Designed excursions** (`ref_turnback.py designed`, `work/tbv/designed.log`): all 174 files of
  `out/routes_turnback`, both directions, with every designed excursion required at its designed apex, plan from
  04:00. 348 route directions, 0 problems. 108 are feasible; each of those is legal, its arrival equals the
  reference, and its ridden km equals the route file's `ridden10`.

## 3. Regression (turnback off)

`work/tbv/regress.sh` runs 20 commands: departures, options, plan and explain on mf001, mf002, mf003, mf005,
mf014, ld210_1, ld1040_1/2 and pp_208_230, with variants for the window, `--allow-ltdexp`, a transfer scale,
`--no-allnight` and `--full-all --md`, plus three `render` calls. It was run three times: with the previous code
(`data/work/tb_baseline/schedule_orig.py.txt`, executed through `work/tbv/run_orig.py`), with the current code
without a flag, and with `--turnback off`.

- All 38 output files (17 JSON, 20 stdout, 1 Markdown) are byte-identical in the three runs.
- My `--turnback off` JSON equals the implementer's `before/`, `after_noflag/`, `after_off/` and `after_final/`
  (11 files each).
- It also equals `out/itineraries/champion_{fwd,rev}_plans.json` and `champion_{fwd,rev}.json`, which were written
  at 10:06–10:10, before the change. This ties the saved "original" to output that predates the implementer.
- `--turnback off --tb-overlap allow` is identical too. `--tb-require` without `--turnback` is a clean error.

Existing suites:

| command | result |
|---|---|
| `tests/test_schedule.py` | 17 tests OK |
| `tests/test_turnback.py` | 32 tests OK (106 s) |
| `tests/validate_itinerary.py` on both champion plans files, `--route out/routes/mf001.json` | 29 + 47 plans, 0 errors, 0 warnings |
| `tests/xcheck_optimality.py --skip-profile` | 0 differing cases, 0 undetected mutations |

Speed (`work/tbv/bench.py`, best of 5, machine shared with other jobs): off mode is within about 8 % of the
previous code and builds the same number of hops. With grey + allow the build takes about 1.5× and the search up
to 1.7× (mf001 reverse), inside the 2× budget.

## 4. Synthetic attacks

**Hand cases** (`attack_turnback.py hand`, 37 cases, each with a hand-computed expectation; engine, reference and
checker must all agree): 0 problems. They cover every corner named in the task:

| corner | cases | expected and found |
|---|---|---|
| double use, re-entry after J2 | H2, H9 | infeasible; feasible once the waiting station is all-night |
| on board across the reversal (linked records, one record, far end and intermediate) | H3, H3d, H3f, H3g | infeasible; H3b/e/h feasible when the dwell meets the transfer time |
| 'pass' with both trains calling at J | H4, H4d | infeasible; H4b/c/c2/e feasible when one train runs through |
| required apex | H5 | 10:30 free, 10:52 with `t1` / `t1@Z`, 10:38 with `t1@Y`; four error cases rejected |
| junction at route start / end, `^` and `$`, both directions | H6, H6b, H6c, H4d | trip ends at J2; no match on a non-terminus |
| overlap=forbid when the section touches the route | H7, H7b | off-route copy of the last station does not end the trip; forbid cuts |
| waiting inside a section during the window | H8, H8b, H8c | infeasible at a non-all-night station; after-window arrival usable |
| others | H10–H14 | HOP_VIA path into a section, two sections at one junction, grade, dedupe, compound, section transfer time |

**Random differential test** (`attack_turnback.py random`). Each case draws a network, rules ('^', '$', reversed
patterns, pass/any, a/grey, duplicate instances on one (j, z1), compound, overlap links, a HOP_VIA hop), trains
(non-stop runs, linked records, out-and-back records, limited expresses, a second day set), a transfer table and
an overnight window. Checked for both directions and four configs: matcher, first-departure set, arrival for
every first departure, open search, legality and arithmetic, if-missed and full-slack for every transfer, every
`--tb-require iid@apex`, two required excursions, `--tb-disable`; seeds 21–22 also check `departures()`,
`options()` and `explain()`.

| seeds | cases | problems |
|---|---:|---:|
| 1, 3 | 300 + 120 | 0 |
| 11, 12, 13, 14 | 4 × 2500 | 0 |
| 21, 22 (with departures / options / explain) | 2 × 2000 | 0 |
| **total** | **14,420** | **0** |

Coverage of 300 cases (`work/tbv/attack_coverage.log`): 6639 first departures, 3409 feasible plans, 553 riding an
excursion, 117 pass excursions ridden, 234 turns before the far end, 954 matched excursions at a route terminus,
710 plans waiting through the window, 469 legs over linked records.

**Is the harness sensitive?** (`attack_turnback.py mutants`, `work/tbv/mutants.log`): 23 textual mutants of the
engine, one per semantic rule (on board across the reversal, both pass conditions, turn-round twin, J2 copies,
re-entry, overnight and transfer station, off-route target, after-window twin label, forbid cut, '^' in reverse,
dedupe order, required skip, if-missed twin, extra km, linked records, both real-path checks, compound, grade,
required target, shared pass copies). **23 of 23 detected**, with two different seeds.

## 5. Findings

### F1 — the letter of S3 is narrower than the explicit-walk definition (engine conforms to S3)

S3 says E-in hops start at a main position, and after an excursion "every M hop that starts at main j exists a
second time starting at J2[e]". By that letter, a rider at J2[e1] cannot take a hop that enters the section of a
later excursion e2, and a single hop from inside section 1 into section 2 ("chained") is optional. The engine
follows this. The explicit-walk definition (task item 1b / 2) allows both, and the legality checker accepts them.

Minimal reproduction (`attack_turnback.py gap`): main line A–B–J1–C–J2–D–E, sections J1–Y (e1) and J2–U (e2).

| case | trains | engine | reference "s3" | reference "walk" |
|---|---|---|---|---|
| G1 | T1 A→Y (through J1); T2 Y→J1→U (calls at J1, through J2); T3 U→D→E | infeasible | infeasible | 10:58, legal |
| G2 | as G1, but T2 runs Y→U without calling at J1 | infeasible | infeasible | 10:58, legal |

The reference therefore has three definitions (`ref_turnback.WalkTT`): `s3` (the letter), `nochain` (adds G1) and
`walk` (adds G1 and G2). All counts in this report are against `s3`. How far apart they are:

- **Random cases** (seeds 11–14, 21–22): of 1,176,262 first-departure comparisons with two or more matched
  excursions, 1166 differ under `nochain` and 2021 under `walk`. In every one the wider definition is earlier or
  feasible where S3 is not, and its itinerary passes the legality checker.
- **Real data, default flags** (`ref_turnback.py gapscan`, `work/tbv/gapscan.log`): in all 1644 route files, both
  directions, no train hop exists that would trigger G1 or G2. The 5208 real comparisons show 0 differences
  between `s3` and `walk`. So no current result is affected.
- **Real data with `--allow-ltdexp`** (`gapscan_ltdexp.log`): 43 route files have a G2-type hop in both
  directions, always a limited express 新宿↔東京 between the 代々木 and 神田 sections. No G1-type hop exists.

Candidate patch for G1 (not applied), in `Route.interps`, directly after the E-in `out.append`:

```python
                    for e1 in self.exc_at.get(px, ()):      # at J of an EARLIER excursion, after riding it
                        if e1.j < j:
                            out.append((e1.J2, e.O[c][my], km, HK_IN, e.idx))
```

Applied in memory (`--engine-patch --ref-mode nochain`) the engine equals the `nochain` reference in 1700 random
cases (seeds 1 and 31) and solves G1. I did not apply it because it changes the semantics beyond the authoritative
text and changes no current result.

### F2 — designed excursions that the timetable does not allow (result, not an engine defect)

In `out/routes_turnback`, 86 `a-allow` route directions (43 routes) have designed excursions. With all of them
required, 64 are infeasible (32 routes, both directions each) and 22 are feasible; the `grey-allow` set gives the
same numbers. Engine and reference agree on all of them. Example: tb_a-allow_001, listed with 1050.7 km ridden,
is infeasible in both directions as soon as 160-4-kanda@東京 is required. On that route (…御茶ノ水–神田–秋葉原…)
no regular train passes 神田 without calling on a hop usable for the excursion (`work/tbv/kanda_reason.py`: 0
entering, 0 leaving), so the 'pass' condition cannot be met. 160-2-1@東京 alone is feasible there (1048.1 km).
`ridden10` in those route files is therefore an upper bound from the route optimiser, not a scheduled distance.

### Smaller observations

- **S5** is implemented more strictly than its literal text: hops of other excursions that span a required
  junction are also removed. This matches "must ride" and the walk reference; the random tests with one and two
  required excursions agree.
- **Compound instances** (160-2-6*) are unsupported, listed under `unsupported`, never used (hand case H13, one
  mutant). None matches any of the 1644 route files.
- **overlap=allow** results revisit route stations by design. In ld210_1 and pp_208_230 the apex of an excursion
  is the route's own last station (横浜, 安善). The engine reports this in `overlap_stations`; whether JR accepts
  it is a rules question outside the engine.
- **`tb_part: 'link'`** and a `+`-joined `tb` for a leg touching two excursions are the implementer's convention;
  S6 does not define that case. The checker expects the same convention.

## 6. Changes to `src/schedule.py`

None.

## Commands (project root)

```sh
PY=".venv/bin/python -I"
# legality of any turn-back output
$PY tests/verify/check_turnback.py tests/verify/work/tbv/cli/dep_ld210_1_fwd.json --route out/routes/ld210_1.json
# engine vs reference
$PY tests/verify/ref_turnback.py compare out/routes/mf001.json --ndep 1000 --perwalk 12 --missed 3
$PY tests/verify/ref_turnback.py compare out/routes/ld210_1.json out/routes/ld1040_1.json \
    out/routes_pairs/pp_208_230.json out/routes/mf014.json --ndep 24 --perwalk 6 --missed 3
$PY tests/verify/ref_turnback.py designed            # all out/routes_turnback files, designed excursions required
$PY tests/verify/ref_turnback.py gapscan [--allow-ltdexp]
$PY tests/verify/work/tbv/matchscan.py
# synthetic
$PY tests/verify/attack_turnback.py hand | random --n 2500 --seed 11 | mutants | checker | gap | coverage
$PY tests/verify/attack_turnback.py random --engine-patch --ref-mode nochain --seed 31 --n 1500
# regression
sh tests/verify/work/tbv/regress.sh tests/verify/work/tbv/reg_orig ".venv/bin/python -I tests/verify/work/tbv/run_orig.py"
sh tests/verify/work/tbv/regress.sh tests/verify/work/tbv/reg_off ".venv/bin/python -I src/schedule.py" --turnback off
```
