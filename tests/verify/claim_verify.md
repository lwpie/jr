# Third-party claim 北小金 ⇄ 馬橋 ("Tight · 2 min" / "Relaxed · 3 min"): independent replication

Verifier's report, 2026-12-09.  Everything below was computed with the **explicit-walk reference**
(`tests/verify/ref_turnback.py`: `Walk` / `WalkTT` / `ref_search`, driven by `tests/verify/claim_ref.py`) and replayed
against the **raw timetable** (`tests/verify/claim_replay.py`, reads `data/parquet/tt_*.parquet` and the night file
directly, imports nothing from `src/`).  The search of `src/schedule.py` was not used for any verdict; it appears
only in two consistency checks (section 7).

The claim (`data/work/claim/claims.json`; first departure 12/31 → arrival 01/01):

    Tight   · 2 min default   馬橋 → 北小金   06:34 → 13:08 · 08:26 → 17:51 · 10:53 → 18:21
    Tight   · 2 min default   北小金 → 馬橋   09:43 → 19:45 · 11:48 → 20:36 · 12:48 → 21:38 · 15:29 → 22:53
    Relaxed · 3 min default   馬橋 → 北小金   05:08 → 13:18 · 06:16 → 16:41 · 10:24 → 19:29
    Relaxed · 3 min default   北小金 → 馬橋   09:43 → 19:45 · 12:48 → 21:55 · 15:29 → 23:43

Orchestrator's hypothesis **H\***: route `mf002` (1035.1 km) + turn-backs 日暮里⇄東京 (`160-2-1@東京`) and 代々木⇄新宿
(`160-4-yoyogi@新宿`) = the 1048.1 km plan, ordinary trains only, our timetable + night file, our overnight rule,
**every change of train 2 minutes**.

## 0. Result in short

| question | answer |
|---|---|
| H\* gives exactly the seven Tight pairs? | **Yes** (reference, all 72 + 69 first departures 04:00–16:00; Pareto list = the seven pairs, nothing else; seven raw replays clean) |
| Is H\* the only setting that does? | **No.** Indistinguishable by the seven numbers: (a) without the 代々木⇄新宿 turn-back (日暮里⇄東京 alone: identical arrival for every one of the 141 first departures), (b) limited expresses allowed inside turn-back sections, (c) small changes of the overnight rule, (d) **the transfer table**: not only "2 min everywhere" but also the project's researched table scaled to a 2-minute default (e.g. ×0.5 rounded down or with Python `round`, ×0.4 rounded up: 東京 京葉線 6–9 min, even 14) |
| What do the seven numbers pin down? | route mf002, the 日暮里⇄東京 turn-back out to **東京**, ordinary trains on the route proper, an overnight rule (not "wait anywhere"), and 2-minute changes at ordinary stations and at 新宿 and 高崎.  They do **not** pin 2-minute changes at 東京 京葉線, 武蔵小杉 or 大宮. |
| Relaxed = "every change 3 min" on the same plan? | **No.**  2 of 6 pairs exact (馬橋 10:24→19:29, 北小金 09:43→19:45); 1 pair better than a 3-minute minimum allows under our overnight rule (馬橋 05:08→13:18, computed 15:11); 3 pairs worse than computed (earlier itineraries exist: 30 / 17 / 18 min), and two 3-minute Pareto options are missing from the claim |
| What does reproduce Relaxed? | the researched table × 0.75 (default 4→3, 5→4, 東京 総武快速 / 武蔵小杉 10→8, 東京 京葉線 18→14; = `--min-transfer-scale 0.75`): 北小金→馬橋 **all three pairs exactly** (Pareto list identical); 馬橋→北小金 10:24→19:29 exact, 16:41 exact but the latest departure is 06:25 (claim: 06:16), 05:08→15:11 (claim 13:18; exact 13:18 if 拝島 counts as an all-night station).  No setting tried gives all six. |
| Raw replay | 7 (H\*) + 7 (researched ×0.5) + 34 + 7 (Relaxed block under ten models) itineraries: every leg is a train of the raw data, 0 violations |

## 1. Method

* `tests/verify/claim_ref.py` – per (route, direction, turn-back spec, limited-express mode, night file) the explicit
  walks are enumerated with the own matcher of `check_turnback.py`; per walk `ref_search` scans the raw records in
  time order (all arrival times kept, no dominance trick).  `f(d)` = earliest arrival when the first train boarded
  leaves exactly at `d`; Pareto list = pairs `(d, f(d))` with no later `d'` having `f(d') <= f(d)`.
  The transfer table is this file's own class `Tr` (not `schedule.Transfers`).  From `src/schedule.py` only the data
  loaders are used (`load_network`, `load_records`, `load_night`, `day_sets_for`), exactly as in `ref_turnback.py`.
* Model notation: `u<N>` = every change N min; `ours<N>` = `data/transfer_times.json` with default N (`ours4` = project
  default); `oursx<F>` = that table × F rounded up; class tables `(a,b,c,d,e,f)` = minutes used where the researched
  table has 4 (default) / 5 (品川 新宿 横浜 千葉 立川 八王子 橋本 日暮里 南浦和 武蔵浦和 新松戸 川崎 高崎) / 6 (浜川崎 小山, 鶴見 鶴見線) /
  7 (大宮) / 10 (東京 総武快速, 武蔵小杉 南武⇄横須賀・湘南新宿) / 18 (東京 京葉線).  Overnight: `std` = 01:15–04:15 only at the
  night file's all-night stations; `free` = wait anywhere; `std+拝島`, `std+ome` (the 13 青梅線 stations that have
  New-Year night trains but are not in the all-night set), `std@HH:MM-HH:MM` = another window.
* Turn-back specs: `req:` = these required, other matching instances optional (what `--tb-require` does);
  `only:` = these and nothing else; `opt` = all optional; `none`.
* Walk sets for H\*: 2 walks (`only:`; 代々木⇄新宿 variants A/B) or 6 walks (`req:`; 神田⇄東京 optional – never
  usable without a limited express, so both give identical profiles).

## 2. H\* and the seven Tight pairs

`out/claim/replication/hstar_u2.json` (full profiles).  馬橋→北小金: 72 boarding departures 04:45–15:56;
北小金→馬橋: 69 departures 04:52–15:59.

| direction | first departures | earliest arrival (reference) |
|---|---|---|
| 馬橋→北小金 | 04:45 … **06:34** (9 departures) | 13:08 |
| | 06:42 … **08:26** (15) | 17:51 |
| | 08:35 … **10:53** (18) | 18:21 |
| | 11:03 … 15:56 (30) | infeasible within the 12/31 + 01/01 timetables |
| 北小金→馬橋 | 04:52 … **09:43** (29) | 19:45 |
| | 09:50 … **11:48** (15) | 20:36 |
| | 11:58 … **12:48** (6) | 21:38 |
| | 12:58 … **15:29** (16) | 22:53 |
| | 15:39, 15:49, 15:59 | infeasible |

* Each claimed pair: earliest arrival for that first departure = the claimed arrival (7/7).
* No later first departure reaches the same or an earlier arrival (7/7 are Pareto options).
* The Pareto list has no further entry: nothing is missing from the claim, no arrival after 24:00 of 01/01 occurs.

**Verdict on H\*: confirmed as a setting that reproduces the Tight block exactly.**

With the project's researched table (`ours4`) the same seven first departures arrive 19:40, 19:40, infeasible /
20:06, 24:00, 24:00, 24:00 (`out/claim/replication/tight_sens.json`).

## 3. Neighbouring hypotheses (what the seven numbers can and cannot tell apart)

360 cells (walk set × direction × model) in `out/claim/replication/grid.json` (`grid.log`, `grid2.log`), plus class
tables (`classes.json`) and a scale × rounding scan (`scale_scan.json`).

### 3.1 Route / turn-backs / trains / overnight (every change 2 min)

| setting (u2) | Tight | 馬橋→北小金 | 北小金→馬橋 |
|---|---|---|---|
| **H\*** (`req:` or `only:`) | **identical** | 06:34→13:08 · 08:26→17:51 · 10:53→18:21 | 09:43→19:45 · 11:48→20:36 · 12:48→21:38 · 15:29→22:53 |
| mf002 + 日暮里⇄東京 only (no 代々木⇄新宿) | **identical** (and identical `f(d)` for all 141 departures) | same | same |
| mf002 + 代々木⇄新宿 only | differs | 06:42→13:08 · 09:00→17:51 · 11:03→18:21 | 09:43→19:17 · 11:48→20:16 · 12:48→21:08 · 15:29→22:24 · 15:59→00:40(+1) |
| mf002 no turn-back / all optional | differs | as the line above | as the line above |
| apex 鶯谷 | differs | 06:42→13:08 · 08:46→17:51 · 11:03→18:21 | 09:43→19:27 · 11:48→20:16 · 12:48→21:20 · 15:29→22:32 · 15:59→00:40(+1) |
| apex 上野 | differs | 06:42→13:08 · 08:46→17:51 · 11:03→18:21 | 09:43→19:27 · 11:48→20:16 · 12:48→21:20 · 15:29→22:32 |
| apex 御徒町 | differs | 06:42→13:08 · 08:41→17:51 · 11:03→18:21 | 09:43→19:35 · 11:48→20:16 · 12:48→21:31 · 15:29→22:43 |
| apex 秋葉原 | differs | 06:34→13:08 · 08:41→17:51 · 10:53→18:21 | 09:43→19:45 · 11:48→20:27 · 12:48→21:31 · 15:29→22:43 |
| apex 神田 | differs (馬橋→北小金 identical, the other direction not) | 06:34→13:08 · 08:26→17:51 · 10:53→18:21 | 09:43→19:45 · 11:48→20:27 · 12:48→21:38 · 15:29→22:43 |
| H\* + 神田⇄東京, ordinary trains | infeasible | – | – |
| H\* + 神田⇄東京, limited express in sections (the 1050.7 plan) | differs | 06:34→13:08 | 15:29→23:25 |
| mf001 (champion), no turn-back / optional | differs | 05:08→13:08 · 07:24→16:01 · 10:15→17:51 · 12:13→19:29 | 08:46→16:05 · 09:43→18:05 · 10:50→20:06 · 13:48→20:36 · 15:09→00:14(+1) |
| mf001 + 日暮里⇄東京 | differs | 06:56→16:01 · 09:49→17:51 · 12:03→19:29 | 08:46→16:25 · 09:43→18:24 · 10:50→20:16 · 13:48→21:08 |
| H\*, limited expresses everywhere | differs | 06:34→12:58 · 08:26→16:41 · 10:53→18:01 | 09:43→19:45 · 11:48→20:36 · 12:48→21:38 · **15:39**→22:53 |
| H\*, limited expresses only inside turn-back sections | **identical** | same as H\* | same as H\* |
| H\*, no overnight rule (`free`) | differs | 06:34→13:08 · 08:26→16:41 · 10:53→18:21 · 14:03→22:40 · 15:15→23:31 | 05:17→14:34 · 09:43→16:35 · 12:48→20:36 · 15:29→22:53 |
| H\*, no night file (`--no-allnight`) | infeasible | – | – |
| H\*, 拝島 or all 青梅線 night-train stations all-night | **identical** | same | same |
| H\*, window 01:15–04:00 / 01:15–04:30 / 01:00–04:15 / 01:30–04:15 / 00:30–04:30 | **identical** (also identical `f(d)`) | same | same |

### 3.2 Transfer model (H\* route and turn-backs, our overnight rule)

| model | Tight | 馬橋→北小金 | 北小金→馬橋 |
|---|---|---|---|
| u0 | differs | 04:45→11:58 · 07:09→13:08 · 10:06→17:51 · 11:13→18:11 | 10:50→19:17 · 11:48→20:06 · 13:48→21:08 · 15:29→22:03 |
| u1 | differs (arrivals of the 馬橋 side equal, departures not) | 06:42→13:08 · 10:06→17:51 · 11:03→18:21 | 10:50→19:35 · 11:48→20:36 · 12:48→21:31 · 15:29→22:43 |
| **u2** | **identical** | | |
| u3 | differs | 05:08→15:11 · 06:25→16:11 · 10:24→19:29 | 09:43→19:45 · 11:48→20:46 · 12:48→21:38 · 15:29→23:25 |
| u4 | differs | 05:08→15:21 · 06:16→17:21 · 09:25→19:29 | 09:43→20:06 · 10:30→21:08 · 12:28→21:55 · 15:29→00:00(+1) |
| ours2 (researched table, default 2) | differs | 05:08→13:18 · 06:34→16:41 · 08:26→17:51 · 10:24→19:29 | 09:43→19:45 · 10:50→20:36 · 12:48→22:53 · 15:29→23:43 |
| ours4 (project default) | differs | 05:08→15:21 · 06:05→17:21 · 09:25→19:40 | 09:43→20:06 · 10:30→21:55 · 15:29→00:00(+1) |
| 2 min + the four railway-pair entries (東京 京葉 18 / 総武快速 10, 武蔵小杉 10, 鶴見 6) | differs (only 15:29→23:25) | identical | 09:43→19:45 · 11:48→20:36 · 12:48→21:38 · 15:29→23:25 |
| researched × 0.5 rounded **up** (2,3,3,4,5,9) = `--min-transfer-scale 0.5` | differs | 06:34→13:18 · 08:26→17:51 · 10:34→18:21 | … · 15:29→23:25 |
| researched × 0.5 rounded **down** (2,2,3,3,5,9) | **identical** | | |
| researched × 0.5, Python `round` (2,2,3,4,5,9) | **identical** | | |
| researched × 0.4 rounded up (2,2,3,3,4,8) = `--min-transfer-scale 0.4`; × 0.30 / 0.35 rounded up; × 0.40 / 0.45 rounded | **identical** | | |
| (2,2,6,3,5,9), (2,2,3,7,5,9), (2,2,3,3,8,9), (2,2,3,3,5,14) | **identical** | | |
| (2,2,3,3,10,9) or (2,2,3,3,5,18) | differs (only 15:29→23:25) | identical | |
| (2,**3**,3,3,5,9) | differs | 06:34→13:18 · 08:26→17:51 · 10:34→18:21 | … · 15:29→23:25 |

Scale scan (`claim_extra.py scan`): 60 combinations of scale 0.30…1.00 × {floor, ceil, Python round, half up} = 41
distinct tables; **7** of them give exactly the Tight block: (2,2,2,3,3,6), (2,2,3,3,4,7), (2,2,3,3,4,8),
(2,2,2,3,4,7), (2,2,3,3,5,8), (2,2,3,3,5,9), (2,2,3,4,5,9) – all with default 2 **and** the "5-minute class" at 2.

With the base (2,2,3,4,5,9) and one station of the 5-minute class raised to 3 (`claim_extra.py fiveclass`): only
**新宿** (馬橋 … 10:34→18:21, 北小金 15:29→23:25) and **高崎** (馬橋 06:34→13:18) break the Tight block; the other eleven
(品川 横浜 千葉 立川 八王子 橋本 日暮里 南浦和 武蔵浦和 新松戸 川崎) do not.

Consequences:

* **Indistinguishable from H\* by the seven numbers:** no 代々木⇄新宿 turn-back; limited expresses inside turn-back
  sections; 拝島/青梅線 all-night; window ±15–45 min; and every transfer table with 2 minutes at the default-class
  stations, at 新宿 and at 高崎 and up to (6-class 6, 大宮 7, 東京 総武快速 / 武蔵小杉 8, 東京 京葉線 14).
* **Distinguishable:** other apex than 東京, no 日暮里⇄東京 turn-back, mf001, 1 or 3 minutes, researched table with
  default 2, `--min-transfer-scale 0.5`, no overnight rule, no night file, limited expresses on the route.
* The earlier reading "H\* means 東京 京葉線→総武快速 in 2 minutes, 武蔵小杉 in 2, 大宮 in 2" describes the itineraries
  the search happened to print, not something the claimed times require: with 東京 京葉線 9 min, 武蔵小杉 5, 大宮 4 the
  seven pairs are the same (replayed: `plans_tight_x050.json`).
* What the times do require (base u2, researched minimum restored at ONE station, `claim_tight_sens.py`): the
  claimed arrival is lost at 松戸 3→4, 上野 2→4 (常磐快速→京浜東北 07:01→07:03), 東京 3→4 (the turn 07:10→07:13), 大網 3→4,
  上総一ノ宮 2→4, 拝島 2→4, 川越 2→4 (馬橋 06:34); 安房鴨川 2→4 (馬橋 08:26); 東京 2→4 (turn 11:30→11:32), 新宿 2→5
  (埼京線→中央快速 12:05→12:07), 国分寺 2→4, 木更津 3→4 (馬橋 10:53: infeasible otherwise); 土浦 3→4, 高崎 3→5 (北小金
  11:48); 土浦 3→4 (北小金 12:48); 成東 2→4 (北小金 15:29); none for 北小金 09:43.

## 4. The Relaxed block

Walk set H\* (`req:`), our overnight rule.  `out/claim/replication/relaxed.json`, `relaxed.log`.

| claimed pair | every change 3 min (u3) | researched, default 3 (ours3) | researched, default 2 (ours2) | researched × 0.75 (oursx0.75) |
|---|---|---|---|---|
| 馬橋 05:08 → 13:18 | **15:11** – claim better by 113 min | 15:11 – claim better | 13:18 exact | 15:11 – claim better (13:18 exact if 拝島 all-night) |
| 馬橋 06:16 → 16:41 | **16:11** – claim worse by 30 min (06:25 → 16:11 too) | 16:41 exact, but 06:25 → 16:41 too | 16:41 exact, but 06:34 → 16:41 too | 16:41 exact, but 06:25 → 16:41 too |
| 馬橋 10:24 → 19:29 | exact | 19:40 – claim better by 11 min | exact | exact |
| 北小金 09:43 → 19:45 | exact | exact | exact | exact |
| 北小金 12:48 → 21:55 | **21:38** – claim worse by 17 min | 23:43 – claim better by 108 min | 22:53 – claim better by 58 min | exact |
| 北小金 15:29 → 23:43 | **23:25** – claim worse by 18 min | exact | exact | exact |
| Pareto list 馬橋→北小金 | 05:08→15:11 · 06:25→16:11 · 10:24→19:29 | 05:08→15:11 · 06:25→16:41 · 10:24→19:40 | 05:08→13:18 · 06:34→16:41 · 08:26→17:51 · 10:24→19:29 | 05:08→15:11 · 06:25→16:41 · 10:24→19:29 |
| Pareto list 北小金→馬橋 | 09:43→19:45 · 11:48→20:46 · 12:48→21:38 · 15:29→23:25 | 09:43→19:45 · 10:50→21:55 · 15:29→23:43 | 09:43→19:45 · 10:50→20:36 · 12:48→22:53 · 15:29→23:43 | **09:43→19:45 · 12:48→21:55 · 15:29→23:43 (= claim)** |

Under "every change 3 min" the claim also lacks the Pareto options 馬橋 06:25→16:11 and 北小金 11:48→20:46.

### 4.1 馬橋 05:08 → 13:18 is better than a 3-minute minimum allows (our overnight rule)

* u3: `f(05:08)` = 15:11 and the best arrival of **any** first departure 04:00–16:00 is 15:11.  So every itinerary
  arriving by 13:18 contains a change of train shorter than 3 minutes (or breaks the overnight rule).
* Which change: of all 345 stations tried one at a time at 2 minutes (3 elsewhere), exactly two reach 13:18:
  * **拝島** 青梅線 405H (立川 04:46 → 拝島 04:59) → 八高線 461E (拝島 **05:01**): 2 min
  * **川越** 八高・川越線 563E→562H (拝島 05:30 → 川越 06:17) → 川越線 612F (川越 **06:19**): 2 min
  Both lead to 川越 06:19 → 指扇 → 大宮 06:55 → 高崎線 827M 07:07 → 高崎 08:31 → … → 北小金 13:18.
* Conversely "2 minutes everywhere but 3 at 拝島 and at 川越" gives 15:11 for every first departure: with a
  2-minute floor every itinerary arriving by 13:18 uses one of these two changes.  (With 1-minute changes allowed
  elsewhere 13:18 is reachable without them – 我孫子, 大宮, 新宿, 品川, 秋葉原 in 1 minute – which no "3 min" setting has.)
* The other way out is the overnight rule, not the transfer time: New-Year night trains 9256T (八王子 02:23 → 立川
  02:33) and 9545M (立川 03:59 → **拝島 04:10**) bring the rider to 拝島 51 minutes before the 05:01 八高線 train; the wait
  04:10–04:15 lies inside our window and 拝島 is not in the night file's all-night set
  (`allnight_stations_outside_announced`).  With 拝島 all-night, or a window ending by 04:10, u3 and oursx0.75 both
  give exactly 05:08 → 13:18 (replayed).  The Tight block does not change under these variants (section 3.1).

### 4.2 The three pairs that are worse than "every change 3 min": the itineraries the claim misses

All changes ≥ 3 minutes, replayed against the raw timetable (`replay_relaxed.txt`, every call listed there).

**馬橋 06:16 → 北小金 16:11** (claim 16:41; overnight 横浜 00:21–04:35):
馬橋 06:16 512S → 松戸 06:21/06:26 682H → 上野 06:45/06:54 1825E → 東京 06:59/07:13 602G → 新宿 07:48/07:54 731T →
西国分寺 08:27/08:37 845E → 武蔵浦和 09:02/09:08 810K → 赤羽 09:22/09:25 710A → 南浦和 09:37/09:44 953E → 西船橋
10:27/10:32 928B → 船橋 10:35/10:38 907F → 成田 11:30/11:40 2445M → 松岸 12:52/13:53 360M → 成東 14:40/15:34 650M →
大網 15:52/16:24 265M → 上総一ノ宮 16:46/16:50 3247M→3146M → 上総湊 19:24/19:42 1124M → 君津 20:06/20:24 5030F → 蘇我
21:04/21:08 2124Y → 東京 22:02/22:06 2065F → 錦糸町 22:14/22:20 2139B → 秋葉原 22:27/22:34 2235B → 神田 22:36/22:44
2279T → 新宿 22:56/23:01 2282K → 大崎 23:12/23:23 2366G → 品川 23:27/23:32 737M → 川崎 23:40/23:50 2349F → 武蔵小杉
00:02/00:09 2347S → 横浜 00:21/04:35 457B → 大船 05:06/05:10 721M → 茅ケ崎 05:22/**05:25** 571F → 橋本 06:25/06:43 535K →
八王子 06:55/06:58 620H → 立川 07:08/07:15 691T → 拝島 07:27/07:34 761E→760H → 川越 08:42/**08:45** 880F → 大宮
09:07/**09:11** 1838E → 高崎 10:32/10:37 443M → 小山 12:23/13:06 749M → 友部 14:14/14:20 640M → 土浦 15:06/15:11 1190M →
我孫子 15:48/15:59 1522K → 北小金 16:11.
Lost if the researched minimum is restored at 茅ケ崎 (3→4), 川越 (3→4) or 大宮 (4→7): then 16:41 (at 東京: 19:29).

**北小金 12:48 → 馬橋 21:38** (claim 21:55; overnight 大船 23:47–04:43):
… 錦糸町 07:38 710F → 東京 07:46/**07:52** 709Y (京葉線, 6 min) → 蘇我 08:42 … 西国分寺 19:41 1826T → 新宿 20:12/20:16 1917G →
東京 20:49/20:52 2004G → 上野 21:00/21:07 2151H → 松戸 21:26/21:34 2029K → 馬橋 21:38.
Lost if 東京 keeps a researched value (→ 21:55), or 南浦和 / 赤羽 / 武蔵浦和 / 西国分寺 (→ 21:46), or 土浦 (→ 23:25).

**北小金 15:29 → 馬橋 23:25** (claim 23:43; overnight 立川 00:25–04:56):
… 錦糸町 09:19 808F → 東京 09:27/**09:34** 903A (京葉線, 7 min) → 蘇我 10:15 … 西国分寺 21:33 2186T → 新宿 22:02/22:05 2123G →
上野 22:31/22:35 1651E → 東京 22:40/22:45 1257M → 松戸 23:12/23:20 2211K → 馬橋 23:25.
Lost if 東京, 津田沼, 南浦和 or 新宿 keeps a researched value (→ 23:43).

(Full leg lists: `out/claim/replication/replay_relaxed.txt`, labels "relaxed rev 06:16 under u3",
"relaxed fwd 12:48 under u3", "relaxed fwd 15:29 under u3".)

### 4.3 A station-aware table explains most of the Relaxed block

Scale scan: 8 of the 41 tables give the 北小金→馬橋 Relaxed list exactly – (3,4,4,5,7,12), (3,4,5,5,7,13),
(3,4,4,5,7,13), (3,4,5,6,8,14), (3,4,4,5,8,14), (3,4,5,5,8,14), (3,4,5,5,8,15), (3,4,5,6,8,15), i.e. the researched
table × 0.65–0.85 with default 3 and the 5-minute class at 4 (× 0.75 rounded up = `--min-transfer-scale 0.75`).
All of them give 馬橋→北小金 05:08→15:11 · 06:25→16:41 · 10:24→19:29 (with 拝島 all-night: 05:08→13:18 · 06:25→16:41 ·
10:24→19:29).  Class perturbations around (3,4,5,5,8,14) (`classes.json`): 5-class 3 → 12:48→21:38, 15:29→23:25
(as u3); 5-class 5 → 馬橋 10:24→19:40; 大宮 3 → 馬橋 06:25→16:11; 10-class 10 → 北小金 10:50→21:55; 18-class 9 or
pairs removed → extra option 北小金 10:50→20:46.  So the Relaxed numbers of the 北小金 side need 東京 京葉線 well above
9 minutes and 東京 総武快速 / 武蔵小杉 below 10: a table of the researched kind, not a flat 3 minutes.

Remaining discrepancy under every table tried: the claim's **06:16** for the 16:41 arrival.  Wherever
`f(06:16)` = 16:41, 06:25 reaches 16:41 as well (馬橋 06:25 620K → 松戸 06:30/06:34 2322M → 上野 06:54/07:02 1525E →
東京 07:07/07:13 602G, then the same trains).  松戸 ≥ 5 would remove it but turns 北小金 09:43→19:45 into 19:55
(松戸 19:36/19:40 is needed there); 上野 ≥ 9, 東京 ≥ 7 or 池袋 ≥ 5 alone do not remove it.

**Verdict on the Relaxed block:** not "every change 3 minutes" on the 1048.1 plan; consistent with a station-aware
3-minute-default table (researched × ~0.75) for 4 pairs outright, for the 16:41 arrival but not its departure, and
for 13:18 only with a slightly more permissive overnight rule at 拝島 or a 2-minute change at 拝島 / 川越.

## 5. Replays against the raw timetable

`tests/verify/claim_replay.py` (checks T1 real train/record/day/cancellation, T2 connection, W1 stations ridden =
route + excursions, W2 change at the apex, P1 第160条の4 pass rule, L1 no limited express, X1 transfer ≥ model,
N1 overnight rule, K1 km).  Results: **0 violations in 55 itineraries**; every leg exists in the raw data.

| file | plans | model | result |
|---|---|---|---|
| `plans_tight_hstar.json` → `replay_tight_hstar.txt/.json` | 7 Tight pairs under H\* | u2 | 7 ok |
| `plans_tight_x050.json` → `replay_scaled.txt/.json` | 7 Tight pairs | researched × 0.5 Python round (`data/work/claim/replication/ours_x050_pyround.json`) | 7 ok |
| `plans_relaxed_x075.json` → `replay_scaled.txt/.json` | 6 Relaxed departures + 06:25 | researched × 0.75 Python round, 拝島 all-night | 7 ok |
| `plans_relaxed.json` → `replay_relaxed.txt/.json` | 6 Relaxed departures under u3 / ours3 / ours2 / oursx0.75, the 05:08 variants (拝島=2, 川越=2, no overnight rule, 拝島 all-night), the u3 Pareto options | as labelled | 34 ok |

All plans: route 1035.1 km, ridden 1048.1 km, no limited express.

The seven H\* itineraries of the reference (ties with the engine's printed plans are possible: same arrival, other trains):

| pair | legs | 日暮里⇄東京 (out / turn / back) | 代々木⇄新宿 (out / turn / back; which train passes 代々木) | overnight wait | changes: =2 min / below researched |
|---|---|---|---|---|---|
| 馬橋 06:34 → 13:08 | 43 | 619B 上野 07:03 → 東京 07:10 / 3 min / 602G 東京 07:13 | 2033T 神田 20:56 → 新宿 21:08 / 4 min / 2060G 新宿 21:12; entering passes | 八王子 00:29–04:33 | 9 / 19 of 42 |
| 馬橋 08:26 → 17:51 | 40 | 1140M 松戸 08:36 → 東京 09:04 / 12 / 908G 09:16 | 2339T 神田 23:12 → 新宿 23:24 / 7 / 2342K 23:31; both pass | 大崎 23:42–04:59 | 4 / 7 of 39 |
| 馬橋 10:53 → 18:21 | 42 | 1160M 松戸 11:02 → 東京 11:30 / 2 / 1166G 11:32 | 559T 神田 05:45 → 新宿 05:57 / 2 / 504G 05:59; entering passes | 東京 00:38–05:04 | 5 / 10 of 41 |
| 北小金 09:43 → 19:45 | 44 | 1228M 日暮里 18:57 → 東京 19:07 / 4 / 1951H 19:11 | 2249K 大崎 23:17 → 新宿 23:29 / 17 / 2252T 23:46; both pass | 東京 00:29–05:11 | 3 / 6 of 43 |
| 北小金 11:48 → 20:36 | 41 | 1909G 新宿 19:25 → 東京 19:58 / 5 / 1239M 20:03 | 507G 大崎 05:43 → 新宿 05:59 / 6 / 596T 06:05; leaving passes | 品川 00:25–05:30 | 5 / 12 of 40 |
| 北小金 12:48 → 21:38 | 44 | 1986H 日暮里 20:39 → 東京 20:49 / 3 / 2004G 20:52 | 639K 大崎 06:54 → 新宿 07:06 / 5 / 694T 07:11; both pass | 大船 23:47–04:43 | 3 / 12 of 43 |
| 北小金 15:29 → 22:53 | 45 | 2160H 日暮里 21:52 → 東京 22:04 / 12 / 2281H 22:16 | 222M 大崎 08:02 → 新宿 08:14 / 2 / 726H 08:16; both pass | 立川 00:25–04:40 | 10 / 17 of 44 |

Night-file records used by these seven: 9316A 大船 23:10 → 横浜 and 403G 品川 05:30 → 大崎 (北小金 11:48); all overnight
waits are at all-night stations.

## 6. Open issues

1. The Relaxed departure 06:16 (for 16:41) is not reproduced by any setting; every model that gives 16:41 lets
   06:25 arrive at 16:41 too.
2. 馬橋 05:08 → 13:18 hinges on 拝島: a 2-minute change (拝島 or 川越) or the wait 04:10–04:15 at 拝島 after night train
   9545M.  The project's all-night set leaves out the 13 青梅線 stations that have New-Year night trains
   (`allnight_stations_outside_announced`); whether a rider may wait there is a modelling decision the claim is
   sensitive to, the project's own results under u3 are too (05:08 → 15:11 vs 13:18).
3. The third party's table cannot be identified: uniform 2 and seven scaled researched tables give the same Tight
   block; eight scaled tables give the same Relaxed 北小金 side.  No single rounding rule tried gives both blocks
   completely (Python `round` × 0.5 and × 0.75: Tight 7/7, Relaxed 4/6 + the two cases above).
4. The 代々木⇄新宿 turn-back cannot be confirmed from the numbers (identical profiles with and without it), so the
   claim may describe the 1046.7 km or the 1048.1 km plan.
5. Scope of this check: the timetable itself (SaturdayHoliday records applied to 12/31 and 01/01 + night file) is
   taken as given; reference and engine share the data loaders.  The realism of 2-minute changes is not judged
   here beyond the comparison with the researched table (section 2, last line; section 3.2).

## 7. Commands (project root, `.venv/bin/python -I`)

    # H*: full profiles, Pareto, comparison with the claim                         (12 s)
    tests/verify/claim_ref.py profile --tb 'req:160-2-1@東京+160-4-yoyogi@新宿' --models u2 --claim tight --all \
        --out out/claim/replication/hstar_u2.json
    # hypothesis grid: 23 walk sets x transfer / overnight models, both blocks       (~50 min on 8 cores)
    tests/verify/claim_grid.py                       # -> out/claim/replication/grid.json
    #   (run here in two rounds, logs grid.log and grid2.log; the second round was
    #    --sets 'mf002/H*+kanda,ltdexp=tb;mf002/nippori-tokyo,tables;mf002/H*(req),overnight;mf002/H*(req),tables')
    # class tables derived from the researched table
    tests/verify/claim_classes.py 'pyround x0.5=2,2,3,4,5,9' 'floor x0.5=2,2,3,3,5,9' 'ceil x0.5=2,3,3,4,5,9' ... --out out/claim/replication/classes.json
    tests/verify/claim_classes.py 'pyround x0.75=3,4,4,5,8,14' 'ceil x0.75=3,4,5,6,8,14' ... --overnight 'std,std+拝島' --out out/claim/replication/classes.json
    tests/verify/claim_extra.py scan | fiveclass | rev0508        # scale scan, 5-minute class, the 05:08 -> 13:18 pair
    # Tight block: dependence on changes below the researched minimum
    tests/verify/claim_tight_sens.py                 # -> out/claim/replication/tight_sens.json
    # Relaxed block: table of section 4, proofs, plans                              (~4 min)
    tests/verify/claim_relaxed.py                    # -> relaxed.json, plans_relaxed.json, log relaxed.log
    # itineraries + raw replay
    tests/verify/claim_plans.py --model u2 --deps claim:tight --label 'H* tight' --out out/claim/replication/plans_tight_hstar.json
    tests/verify/claim_plans.py --model file:data/work/claim/replication/ours_x050_pyround.json --deps claim:tight \
        --label 'tight, researched x0.5 pyround' --out out/claim/replication/plans_tight_x050.json
    tests/verify/claim_plans.py --model file:data/work/claim/replication/ours_x075_pyround.json --overnight 'std+拝島' \
        --deps 'rev:05:08,rev:06:16,rev:06:25,rev:10:24,fwd:09:43,fwd:12:48,fwd:15:29' --out out/claim/replication/plans_relaxed_x075.json
    tests/verify/claim_replay.py out/claim/replication/plans_tight_hstar.json --show --calls
    tests/verify/claim_replay.py out/claim/replication/plans_tight_x050.json out/claim/replication/plans_relaxed_x075.json --show --calls
    tests/verify/claim_replay.py out/claim/replication/plans_relaxed.json --show --calls

Consistency checks with the engine (not used for the verdicts): `src/schedule.py options out/routes/mf002.json
[--reverse] --turnback a --tb-overlap ends --tb-require '160-2-1@東京,160-4-yoyogi@新宿' --transfers
data/work/claim/uniform_transfers.json --default-transfer 2`: the Pareto options equal the reference's and all
42 + 66 `feasible_departures` pairs equal the reference profile.  With `--transfers
data/work/claim/replication/ours_x050_pyround.json` / `ours_x075_pyround.json` the engine's Pareto options equal the
reference's as well (Tight block; 05:08→15:11 · 06:25→16:41 · 10:24→19:29 and 09:43→19:45 · 12:48→21:55 · 15:29→23:43).

Files written: `tests/verify/claim_ref.py`, `claim_grid.py`, `claim_classes.py`, `claim_extra.py`,
`claim_tight_sens.py`, `claim_relaxed.py`, `claim_plans.py`, `claim_replay.py`, this file; results under
`out/claim/replication/`; four derived transfer tables under `data/work/claim/replication/`
(`ours_x050_pyround.json`, `ours_x050_floor.json`, `ours_x075_pyround.json`, `ours_x075_ceil.json`).
