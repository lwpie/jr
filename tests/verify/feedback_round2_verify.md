# Verification of the 2026-12-17 round: outside review, new night file, recompute

Verified on 2026-12-17 against the full recompute of that day (chain stamp `20261217a`, six steps, exit 0 in both
trees; night file `data/allnight_official.json` sha256 `6167907d…0472105` in both; the previous file was
`aa3d2825…`).

- **default** reading: `data/night_wait_extra.json` enables 拝島 (main tree).
- **strict** reading: JR's announced all-night sections only (mirrored tree `variants/strict/`, `src/strict_tree.py`).

**Verdict: no result error found, and no published time moved except one annotation.** Every departure and arrival
time of every plan is the same as before the new night file; the only changed time is one "latest departure for the
same arrival" on station 9 (23:13 → 23:18), explained by a new through link. Seven independent checks ran on the
finished outputs; findings that concern the page were fixed, the rest are listed in section 10.

The checks used the committed tools named below plus one-off comparison scripts that are not part of the
repository.

## 1. What the outside review raised and what was done

An outside review of the page on 2026-12-17 raised five points.

1. **Arrival minutes shown where JR prints only a departure.** At most intermediate stations the open data and
   JR's pages print only a departure; the page uses that minute as the arrival (trains usually arrive a minute or
   two earlier, so the transfer margins can only be conservative).
   - Done: the method section (#arr-li) and a note under each leg table of stations 8 and 9 say so. In the
     night file, JR-printed arrival minutes now replace the departure minute wherever JR's train page of the day
     prints one: 393 stops (16 more follow from them), in records of the night file only; the regular open data are
     unchanged. All published legs were compared with JR's train pages (section 7); the page says so with the
     number of legs.
   - Deliberately not changed: arrival minutes from a third-party route-search site were **not** adopted. Example:
     519S at 柏 on 12/31 departs 06:37; the site shows an arrival 06:35, but JR's own page prints only the
     departure there. The page names the example and says that adopting such minutes could make some arrivals
     earlier.
2. **Three through runs at 大崎 on 1/1.** 400G→500G, 402G→502G and 403G→503G (05:32–05:51) were changes of train
   in the model. The night file now joins every continuation across the boundary of the regular and the night data
   that JR's train page of the day shows as one run: 7 links (12/31: 2212G→2312G, 2216G→2316G, 2217G→2317G,
   2309G→9409G; 1/1: the three above), with 107 chain-copy records. 98 boundary pairs stay changes of train because
   JR's pages show two separate trains. The page (#dated-open) states both counts.
3. **A station that night trains pass without stopping drawn as a night station.** 東千葉 lies on the announced
   千葉–成田 section, but no night train stops there. The page now says everywhere that the overnight rule counts
   the 113 stations where a night train stops (map caption, overnight rule, method list, night list with a
   "passed without a stop" line, the "overnight station" tile of the timetable viewer). The night file has 0
   night-train stops at 東千葉. The map band still shows the whole announced section, which is what JR announces.
4. **Version dates for the comparison with another enthusiast's independent project.** The cross-check row now says
   that the item-by-item comparison used the 2026-12-10 version and that the 2026-12-11 update was checked for
   numbers and rules. Added in this round: the reproduction of that project's 13 departure/arrival pairs was made
   with the night data before 2026-12-17 and was not redone with the current night file. The project is not named
   on the page or in the repository.
5. **Over-broad wording of the rules and of "only on this night".** Rule texts were narrowed to what the articles
   say: 157(2) quoted (route choice regardless of the route printed on the ticket), the 2026-03-14 note on
   新幹線 sections, validity of 1 day (154) separate from no stopover (156), 155 「継続乗車」. "Only this night" was
   replaced by what was computed: on a regular day the longest route reaches at most 700.1 km
   (`src/oneday.py`, both directions, weekday and holiday timetables); other nights were not investigated, and
   whether stations stay open after the last train is not settled by the articles. The research notes were
   amended in the same sense.

## 2. The new night file

Counts from the file's `counts` block (built with `--cache-lines 3464`):

| item | count |
|---|---|
| all-night stations | 113 (unchanged) |
| cancellations | 74 = 39 + 35 from dated notes (unchanged) |
| records (trains + replacements) | 714 (was 565: +107 chain copies, +42 corrected records, 0 removed) |
| extra trains / replacement trains | 124 / 16 |
| dated notes: changed / not running / extra (ordinary) / links | 23 / 35 / 67 (3) / 12; 23 links from train pages |
| through links at the boundary (12/31 + 1/1) | 7 (4 + 3), 107 chain-copy records; 98 pairs not linked (separate trains) |
| trains corrected from JR's December pages | 14 (5 from line tables, 9 from train pages), 62 records; 6 limited expresses lose one stop |
| JR arrival minutes applied / propagated / report only | 393 / 16 / 56, in 145 records (3 more change only through propagation) |
| missing stops added | 1 (9342M at 浦和) |

- **Limited-express audit:** all 278 limited-express numbers of the timetable data (294 trains, 588 train-days)
  were looked up on JR's train pages of 12/31 and 1/1: 574 run, 14 do not, and the 14 are already cancelled by
  JR's dated notes. 0 mismatches against the current night file.
- **Night records:** all 714 records were compared stop by stop with JR's train page of their day by a separate
  parser: 710 equal in departures, arrivals and stops; the other 4 (青梅線 night trains) take the 拝島 / 青梅
  arrival from JR's line table, where the train page prints only the departure.
- **Corrected trains:** 1199M, 1223M, 1435M, 421M, 763M (line tables, earlier) and 1881E, 1M, 3107M, 3111M,
  3136M, 3140M, 3148M, 439M, 73M (train pages, new). Differences are 1–8 minutes.
- **踊り子:** 10 records leave 品川 one minute later than before (13:33, 14:13 ×2, 16:23 ×2, 17:13 ×2, 18:13,
  19:43 ×2; only 5 of them are at HH:13).
- **9342M** (1/1 limited express) gets JR's 浦和 stop (02:25) and is filed under 湘南新宿ライン. The engine path
  浦和–赤羽–田端–池袋–新宿 is a `HOP_VIA` entry in `src/schedule.py`; the 赤羽–田端–池袋 part is not printed by
  JR and is inferred from the line JR files the train under. No published plan rides 9342M.
- **Metadata only:** 20 dated records changed `confirmed` false → true (`dated_unconfirmed_applied` 10 → 2). Their
  stops and times did not change; neither the engine nor the page reads the flag.

## 3. Recompute and what changed in the results

`src/run_chain.py`, stamp `20261217a`, six steps, exit 0, in both trees; the outputs it replaced are kept locally.
Compared with the previous run, column by column and leaf by leaf:

| output | compared | result |
|---|---|---|
| `feasibility.parquet` | 2,944 rows, 32 columns (run time `sec` aside), both trees | identical |
| `feasibility_tb.parquet` | 20,608 rows, 53 columns (`sec` aside), both trees | identical |
| `pairs_turnback.parquet`, `tb_matches.parquet`, ladder bounds | all | byte-identical |
| JSON outputs | 275 differing leaves (main), 252 (strict) | 0 unclassified; 0 result changes |

- The differing JSON leaves are: renamed records with identical boarding and alighting minutes (215 / 191),
  night-data provenance (20 / 20), run times (18 / 20), timestamps (3 / 3), the recorded sha of
  `src/schedule.py` in `out/oneday.json` (1 / 0), claimability diagnostic counts (12 / 12), spare-time notes
  (6 / 6).
- **The one changed time:** `p1048` forward plan 28 (北小金 09:43, std and ×0.75, both trees): the latest 品川
  departure that keeps the same arrival moved from 23:13 to 23:18 (extra wait 34 → 39 and 48 → 53 minutes). Cause:
  12/31 2217G (品川 23:18 → 大崎 23:21) now runs through as 2317G (大崎 23:23). Before, that was a 2-minute change at
  大崎, below the 大崎 minimum of 4 (std) and 3 (×0.75); with ×0.5 (minimum 2) it was already 23:18. The plan's
  legs and its arrival (20:06 / 19:45) are unchanged.
- The claimability counts rise because that diagnostic counts the chain copies and corrected records on top of the
  regular records they replace and ignores cancellations; the claimable sets do not change.
- Every one of 51,750 (main) / 47,382 (strict) legs in the outputs matches its record in the new night file at
  boarding and alighting. No leg of the chain outputs rides a regular record that the night file cancels that day.
- No leg in either tree rides through any of the 7 new links; 16 legs per tree ride a link record but end before
  大崎.
- Legs on records whose arrivals changed: none in the 26 `*_plans` files; 18 legs per tree elsewhere (champion
  option files, `itineraries.json`, sweep and turn-back examples) ride Corr.R 763M (d0, d1) and 1435M (d1), where
  only intermediate stops changed. No boarding or alighting minute is affected. (The verifier's report gives 19;
  its own per-file list adds up to 18, and a recount gives 18.)
- Headline table (section 9): 28 items × 2 readings, 0 changed.

## 4. Default reading against strict

The rows where the readings differ are the same as on 2026-12-11, because the parquet files did not change:

| | `feasibility.parquet` | `feasibility_tb.parquet` |
|---|---|---|
| rows with a different result | 173 | 691 |
| earlier earliest arrival / more departures / shorter duration | 62 / 14 / 163 | 239 / 65 / 636 |
| any value worse | 0 | 0 |

- An in-process recompute of all 173 rows and of the 178 distinct evaluations behind 512 computed rows of
  `feasibility_tb` reproduced the parquet values with 0 mismatches. 3,821 and 3,711 first departures are new or
  earlier under default; every one of them waits at 拝島 inside W (04:10–05:01 after 9545M, or 23:31–05:44 after
  2267H). 0 departures lost, 0 later. 179 copied rows equal their source rows (358 of 358 checks).
- 1,198 plans per tree: 1,095 `strict-equal` plans have legs identical to strict; 15 `from` plans wait at 拝島
  04:10–05:01; no strict plan waits inside W outside the 113 stations (1,235 waits); 4,565 strict departures,
  0 violations.
- Three exports choose a different direction under the two readings (`pp_10_655`, `pp_438_549` on the
  alternatives, `ld200_1` on the fare ladder). All three are explained by 拝島 (a critical 1-minute transfer at
  拝島 on 12/31 21:47 → 21:52 that only a wait at 拝島 can recover, or the 04:10–05:01 wait); the default choice
  ranks at least as high.
- Mode counts are unchanged: 15 `from`, 1,097 `strict-equal`, 12 `full` (all robustness analyses), 74 unlabelled.

## 5. Replay of every exported itinerary

| | default | strict |
|---|---|---|
| checkable files | 91 | 91 |
| itineraries with legs | 1,124 | 1,124 |
| legs | 44,571 | 44,573 |
| errors (`validate_itinerary --ref`, `check_turnback`, `sweep_tb_replay`) | 0 | 0 |
| transfers checked against the table the file names | 43,372, none below | 43,374, none below |
| own scan of 01:15–04:15, policy of each file | 0 violations | 0 violations |

Inventory and every checker count equal 2026-12-11. Every leg on a Dated.T, Corr.R, Dated.R or Official record has
the night file's minutes (main 988 legs, strict 954).

Controls:

- Default files replayed with `--night-extra-stations none`: window errors on exactly the 15 plans that wait at
  拝島 inside W.
- 17 old-kind mutants rejected. New kinds, 47 checker runs, all rejected: a leg moved onto the open-data record that
  the night file cancels (6 mutants), the corrected 1435M departure set back to the open-data minute (4), and for
  each of the 7 links a continuation replaced by another train (7, on three-station mini routes, since no exported
  plan rides through a link). The through-ride controls pass for all 7 links.

## 6. Independent recompute

The earliest-arrival scan of 2026-12-11 (no search code shared with `src/schedule.py`) was re-run on the new night
file in both readings:

| part | cases | disagreements |
|---|---|---|
| every first departure of mf001, p1048, p1050, community; both directions, three tables, both readings | 3,384 | 0 |
| every row of `feasibility.parquet`, both readings (1,994 with timetable coverage) | 2,944 | 0 |
| differing rows of `feasibility_tb.parquet` plus 50 others (731 evaluated) | 741 | 0 |
| 「6の字」+ 折返 1058.0 km: both witnesses, both readings | 164 rows | 0 |
| tie-break: 15 `from` and 1,095 `strict-equal` plans | 1,110 | 0 |
| new links and corrected records: 7 queries through a link, 8 on Corr.R records | 15 | 0 |

Also in both readings: `sweep_tb_ref.py` on the headline rows (1,344 rows, 0 problem rows), `sweep_tb_bnb.py`
(44 checks, 0 failed; 1041.0 / 1048.1 / 1050.7 km), `sweep_tb_numbers.py` (85 checks, 0 failed). On each of the 7
link queries the new file gives an earlier arrival and a single leg on the joined train; the old file forces a
change at 大崎.

Dropped or reused: 8 mf002 cases with ×0.75 / ×0.5 (no chain output to compare); 10 sampled `feasibility_tb` rows
the chain did not schedule; for 11 `skipped_monotone` rows only `feasible` was compared; the brute-force path
enumeration of 2026-12-11 was reused (it depends on graph, fares and rules only; its stamp check accepted it).

## 7. Published legs against JR's train pages

All distinct legs of the four page-data files (train, boarding station and minute, alighting station and minute;
82,932 leg uses, 2,694 distinct; 2,037 board on 12/31, 655 on 1/1, 2 after midnight on 1/1 trains) were compared
with JR's train page of the right day (cached pages; no fetch was needed):

| class | legs |
|---|---|
| boarding departure equal | 2,694 of 2,694 |
| JR prints an arrival at the alighting station; ours equal | 1,369 |
| JR prints only a departure there; ours equal to it | 1,029 |
| JR prints only a departure there; ours earlier (291 from the open data, 1 from JR's line table: 9545M at 拝島) | 292 |
| through legs whose two numbers JR files on two pages (Yamanote, change of number at 大崎) | 4 |
| different departure / arrival later or earlier than JR's arrival / no page | 0 / 0 / 0 / 0 |

- 110 through legs, 106 confirmed on one page of the day; the 4 Yamanote legs (1864G→1964G, 2064G→2264G,
  2116G→2216G, 2266G→2366G, 新宿→品川 on 12/31) are confirmed by the arrival at 大崎 on one page and the departure
  one or two minutes later on the next.
- The 7 new links each appear as one run on one page of the right day; 2217G→2317G is 品川 23:18, 大崎 23:21 /
  23:23.
- The page sentence in #arr-legs now carries this count (2,694) through `VER_ARRIVAL_LEGS` in
  `src/build_site_plans.py`, tied to this night file and to chain stamp `20261217a`; with another night file or
  another recompute the builder publishes null and the page hides the sentence.

## 8. Page data and page

- The five page-data files are rebuilt byte-identically twice; against the previously published files 30 leaves
  differed after the recompute (new fields 16, regenerated builder text 6, build stamps 4, `openLinks` 3 → 0 2, the
  23:13 → 23:18 value 4); this round's final build adds `meta.arrivals.legsChecked` null → 2694 in both plans
  files and nothing else. `core.json` is byte-identical.
- Page against data (both readings): 14,718 / 14,717 checks of the page data against the chain outputs and
  10,537 / 10,529 checks of the rendered page against an extraction written without the builders' code, 0
  findings. With JavaScript off, 163 bound values are visible and all equal the default state.
- Page function: every first departure of stations 8 and 9 selected in both switch states at 1280 and 390 px
  (2,062 selections per width), 0 findings, 0 console errors.
- Fixed in this round: the cross-check table had become wider than its column at 1280 px (1,118 px in a 1,080 px
  box) because the two new rows did not wrap their source cell; it fits again (1,080 / 1,080). With JavaScript
  off, the boundary-link sentence and the two arrival sentences were hidden; they now show their current values
  as static fallbacks.

## 9. Headline numbers

| item | default (拝島 allowed) | strict |
|---|---|---|
| 1035.4 km 北小金→馬橋, researched transfer table | 29 first departures, earliest arrival 16:35 | same |
| 1035.4 km 馬橋→北小金 | 47, earliest 17:21 | same |
| same, ×0.75 / ×0.5 tables | 16:25 and 16:41 / 16:05 and 16:01 | same |
| 1035.1 km runner-up, 馬橋→北小金 | 35, earliest 13:48 | 35, earliest 15:21 |
| 1041.0 km | 29 / 45 departures, 16:45 / 17:21 | same |
| 1048.1 / 1050.7 km, 馬橋 05:08 | arrives 13:48 (×0.75: 13:18) | 15:21 (×0.75: 15:11) |
| 1048.1 / 1050.7 km, ×0.5 table | 06:34 → 13:08 / 05:49 → 13:08 | same |
| 1049.6 km (riders' plan), 北小金 07:14 | arrives 17:05 (×0.75: 16:55; ×0.5: 08:46 → 16:35) | same |
| 「6の字」+ 折返 1058.0 km | 49 of 78 first departures; earliest 19:31 | 33 of 78; earliest 19:31 |
| 「6の字」+ 折返 1060.6 km with a limited express | not schedulable | not schedulable |
| minimum-fare pairs schedulable, without / with turn-backs | 539 / 559 of 606 | same |

All equal to 2026-12-11.

## 10. Open points and limits

- 拝島 as an overnight station is a judgement, not something JR has announced or confirmed.
- 9342M's path 赤羽–田端–池袋 is inferred from the line JR files it under; JR prints only 大宮, 浦和, 新宿. No plan
  rides it.
- 98 pairs at the boundary of the regular and the night data stay changes of train because JR's pages show two
  separate trains. This can only delay a result.
- 11,182 regular record-days have no cached JR page of their number; their minutes are the open data's.
- The 4 Yamanote through legs rest on matching times on two consecutive pages; JR prints no link between them.
- Intermediate-stop minutes of legs are not compared by any check (only boarding and alighting minutes); corrected
  and JR-printed arrival minutes at stations passed through are therefore unchecked for the 18 Corr.R records that
  differ from their regular record.
- The latest-departure annotations ("错过这班会怎样", the 23:13 → 23:18 value) were traced from the records, not
  recomputed by the independent scan, which supports first departures only.
- Rows of `feasibility_tb.parquet` outside the 741 selected (19,867) were not recomputed by the independent scan;
  they equal the previous run except run time.
- The ×0.75 and ×0.5 profiles were compared from the exported files only, not recomputed in the default-vs-strict
  check.
- 12 robustness analyses (`robust_x2`) carry the label `full` without waiting at 拝島 (unchanged; the page does
  not use the label for them). `check_turnback.py` cannot check a single `robust_x2` itinerary on its own: its
  transfer scale is fixed.
- The reproduction of the other project's 13 departure/arrival pairs was made before this night file and was not
  redone; the pair changed by its 2026-12-11 update has not been re-compared with this page's engine.
- `out/claim/` (2026-12-09/10) is stale: the chain does not rewrite it and no page builder reads it; against the new
  night file 99 of its legs ride a regular record that is now cancelled that day (61 before).
- Not re-run this round: replay of strict files with 拝島 enabled, and the x075/x050 files against the std table
  (both run on 2026-12-11); mutants through `sweep_tb_replay`.
- The leg check of section 7 used cached JR pages only; whether JR changed a page after it was cached is not known.
- The route sweep, the fare ladder and the turn-back counts exist for the researched transfer table only.
- The exhaustive click-through of section 8 was repeated after the last page edits (see section 8); only Chromium
  was used, and real pointer / keyboard input, the dark colour scheme and slow-network behaviour were not re-run
  this round.
- The independent scan's extra queries for today's data cover the new 大崎 through links and corrected ordinary
  trains; they do not cover the corrected limited expresses or 9342M's inferred path. Why the reference
  aggregates of the two readings coincide in one of its summaries was not investigated.
- The third-party arrival minute quoted on the page as an example (519S at 柏, 06:35) was not re-checked this round.
- The 337 / 304 / 33 link counts and the 74 cancellations were taken from the data round's outputs, not re-run by
  the page audit.
