# Verification of the two overnight readings (拝島 switch) and of the 大崎 through links

Verified on 2026-12-11 against the full recompute of that day (chain stamp `20261211a`, six steps, exit 0 in both
trees; night file `data/allnight_official.json` sha256 `aa3d2825…c4fa` in both).

- **default** reading: `data/night_wait_extra.json` enables 拝島 (main tree).
- **strict** reading: JR's announced all-night sections only (mirrored tree `variants/strict/`, `src/strict_tree.py`).

**Verdict: no result error found.** Every headline number reproduces under both readings. Four independent checks
and a completeness critic ran on the finished outputs; the page data and the page were audited separately. The open
points are listed in section 8.

The checks used the committed tools named below plus one-off comparison scripts that are not part of the
repository.

## 1. What changed on 2026-12-11

1. **Overnight policy.** A wait inside W = 01/01 01:15–04:15 is allowed at the stations of JR's announced
   sections and, by default, at 拝島. This is the project owner's judgement from practice; JR has not confirmed it.
2. **Tie-break.** The engine uses 拝島 only when needed and as late as possible (`src/schedule.py`, `plan_search`).
   A plan is marked `strict-equal` (same arrival without 拝島: the plan is the strict one), `from` (needs 拝島; the
   recorded minute is the latest arrival there that still keeps the arrival) or `full` (needs it through all of W).
3. **Through links.** 23 山手線 continuations at 大崎 on the night of 12/31 were added to the night file from JR's
   train pages (`src/build_allnight_official.py`, `train_page_links`).
4. **Distance override.** 南越谷–越谷レイクタウン 2.8 km and 越谷レイクタウン–吉川 1.9 km are unchanged; the fare
   南柏 → 越谷レイクタウン of 260 yen agrees with them (the source database's 2.7 / 2.0 km would give 350 yen).

## 2. Strict reading against the results published on 2026-12-10

The only data difference between the two night files is the 23 links (289 trains on both sides, no stop changed).

| output | compared | result |
|---|---|---|
| `feasibility.parquet` | 2,944 rows, 31 columns (run time aside) | identical |
| `feasibility_tb.parquet` | 20,608 rows, 52 columns (run time aside) | 20,606 identical; 2 rows changed by a link |
| champion plan files | 98 plans and options | identical |
| profile plan files | 988 plans | legs and arrivals identical; 1 slack annotation changed by a link |
| route sets, pair tables, ladder bounds | all | byte-identical |

The two changed rows are one route (千駄ケ谷 → 新大久保, `pp_146_352` reverse, two settings): the representative
plan now stays on 9400G→9100G through 大崎 instead of changing there, one transfer fewer, same arrival. The changed
annotation is a later "latest departure for the same arrival" at 新宿 (03:17 → 03:37) through 9266G→9366G. Both
were reproduced by running the engine with the old and the new night file. Nothing got worse.

All 23 links were checked against the cached JR train pages: both train numbers consecutive on the page, the 大崎
times equal, the records end and start at the times on the page.

## 3. Default reading against strict

| | `feasibility.parquet` | `feasibility_tb.parquet` |
|---|---|---|
| rows | 2,944 | 20,608 |
| rows with a different result | 173 | 691 |
| feasible → infeasible | 0 | 0 |
| infeasible → feasible | 0 | 0 |
| earlier earliest arrival | 62 | 239 |
| more feasible first departures | 14 | 65 |
| shorter best duration | 163 | 636 |
| any value worse | 0 | 0 |

- Every differing row belongs to a route that passes 拝島 (from the route's own station list).
- Timetable-independent outputs (route enumeration, distances, turn-back route sets, pair tables) are identical.
- Per first departure, for the 173 differing rows: all 12,118 departures feasible under strict stay feasible under
  default and none arrives later; 3,768 arrive earlier; 53 departures are new.
- 1,198 itineraries per tree were paired. 1,095 `strict-equal` plans are identical leg by leg to the strict tree's
  plan. 15 `from` plans all wait at 拝島 01/01 04:10–05:01 (5 minutes inside W): they wait at 立川, ride 9545M
  03:59 → 拝島 04:10 and leave on the 05:01 八高線 train. In 「6の字」+ 折返, 16 first departures per witness are
  `full`: a wait at 拝島 from 12/31 23:31 to 01/01 05:44.
- No plan of the strict tree waits inside W outside the 113 announced stations (1,235 waits inside W scanned); no
  plan of the default tree waits outside those stations plus 拝島.
- Of the 606 minimum-fare pairs, 35 have an earlier earliest arrival under default; none is schedulable only with
  拝島.

## 4. Replay of every exported itinerary

Checkers: `tests/validate_itinerary.py --ref`, `tests/verify/check_turnback.py`, `tests/verify/sweep_tb_replay.py`,
each file under the policy it records (strict files with `--night-extra-stations none`).

| | default | strict |
|---|---|---|
| files | 91 | 91 |
| itineraries with legs | 1,124 | 1,124 |
| legs | 44,571 | 44,573 |
| errors | 0 | 0 |
| transfers checked against the table the file names | 43,372, none below the minimum | 43,374, none below |

Controls:

- Default files replayed with `--night-extra-stations none`: the overnight-window errors fall on exactly the 15
  `from` plans.
- 17 mutated plans (shifted departure, neighbouring train, dropped leg, overnight wait moved off the all-night set,
  transfer below the minimum): all rejected.
- An independent scan of where the traveller is at each minute of W, written without the checkers: 0 violations in
  both trees.

## 5. Independent recompute

A separate earliest-arrival scan (time-ordered pass over connections, no dominance pruning, the overnight rule as a
parameter: full, strict, or "拝島 only if reached at or after minute τ") shares no search code with
`src/schedule.py`, `ref_turnback.py` or `sweep_tb_ref.py`. For plain routes its connections come from the raw
timetable through `tests/validate_itinerary.py`'s own readers; for turn-back walks they come through
`tests/verify/ref_turnback.py`, which shares the engine's data loaders.

| part | cases | disagreements |
|---|---|---|
| every first departure of mf001, p1048, p1050, community; both directions, three transfer tables, both readings | 3,384 | 0 |
| every row of `feasibility.parquet`, both readings (1,994 rows with timetable coverage) | 2,944 | 0 |
| differing rows of `feasibility_tb.parquet` plus 40 others | 731 | 0 |
| 「6の字」+ 折返 1058.0 km: both witnesses, both readings | 164 rows | 0 |
| tie-break: 15 `from` plans (τ = 04:10 keeps the arrival, 04:11 loses it, strict is later); 1,095 `strict-equal` plans (strict reaches the same arrival) | 1,110 | 0 |

Also run in both readings: `tests/verify/sweep_tb_ref.py` on the headline rows (1,344 rows per reading, 0 problem
rows), `tests/verify/sweep_tb_bnb.py` (optimality of 1041.0 / 1048.1 / 1050.7 km: 44 checks, 0 failed, per
reading) and `tests/verify/sweep_tb_numbers.py` (85 of 85 after its sentence check was brought up to date).

## 6. Headline numbers

| item | default (拝島 allowed) | strict |
|---|---|---|
| 1035.4 km 北小金→馬橋, researched transfer table | 29 first departures, earliest arrival 16:35 | same |
| 1035.4 km 馬橋→北小金 | 47, earliest 17:21 | same |
| same, ×0.75 / ×0.5 tables | 16:25 and 16:41 / 16:05 and 16:01 | same |
| 1035.1 km runner-up, 馬橋→北小金 | 35, earliest 13:48 | 35, earliest 15:21 |
| 1041.0 km (turn-back off the route) | 29 / 45 departures, 16:45 / 17:21 | same |
| 1048.1 km, 馬橋 05:08 | arrives 13:48 (×0.75: 13:18) | 15:21 (×0.75: 15:11) |
| 1050.7 km, 馬橋 05:08 | arrives 13:48 (×0.75: 13:18) | 15:21 (×0.75: 15:11) |
| 1048.1 / 1050.7 km, ×0.5 table | 06:34 → 13:08 / 05:49 → 13:08 | same |
| 1049.6 km (riders' plan), 北小金 07:14 | arrives 17:05 (×0.75: 16:55; ×0.5: 08:46 → 16:35) | same |
| 「6の字」+ 折返 1058.0 km | 49 of 78 first departures; earliest 19:31 | 33 of 78; earliest 19:31 |
| 「6の字」+ 折返 1060.6 km with a limited express | not schedulable | not schedulable |
| minimum-fare pairs schedulable, without / with turn-backs | 539 / 559 of 606 | same |
| every count of the turn-back sweep | equal | equal |

## 7. Page data and page

- The four page data files (`plans.json`, `turnback.json`, `plans_strict.json`, `turnback_strict.json`) are rebuilt
  byte-identically by the builders, twice, and equal the chain outputs plan by plan (1,031 selectable plans per
  reading: 268 in the timetable section, 763 in the turn-back section).
- Under default, 8 of those 1,031 plans carry a ☆ (need 拝島); under strict, none.
- Every number rendered in both switch states was compared with an extraction from the chain outputs written
  without the builders' code; every first departure was selected in both states at 1280 and 390 px
  (4,124 selections) with 0 findings after repair; a separate regression with random selections and real pointer
  and key input found 0 problems.

## 8. Open points and limits

- 拝島 as an overnight station is a judgement, not something JR has announced or confirmed.
- The tie-break minimises when the reliance on 拝島 starts, not the number of minutes spent there.
- 12 robustness analyses (`robust_x2` in the champion option files) carry the label `full` although they never
  wait at 拝島; analyses are always labelled so. The page does not use that label for them.
- With `--night-extra-stations` set to a policy other than the file's own, `validate_itinerary.py` and
  `check_turnback.py` also report the files' label fields. As a policy control, count rule errors, not exit codes.
- Three more 山手線 continuations at 大崎 on 01/01 05:32–05:51 (400G, 402G, 403G into 500G, 502G, 503G) are not
  linked: the model changes trains there. This can only delay a result. None of the 1,198 exported plans per tree
  changes at 大崎 between 05:20 and 06:00 on 01/01; the bound itself was argued, not computed.
- The 「6の字」+ 折返 rows carry no legs, so the project's replay checkers do not cover them; they are covered by the
  independent scan of section 5 and by a leg check of the two stay-on-board plans.
- Rows of `feasibility_tb.parquet` outside sections 2, 3 and 5 (about 18,600 per reading) were not recomputed by a
  reference on this day; under strict they equal the 2026-12-10 results.
- The route sweep, the fare ladder and the turn-back counts exist for the researched transfer table only.
