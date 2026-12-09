#!/bin/sh
# Re-runs the independent verification of the turn-back sweep (see tests/verify/turnback_sweep_verify.md).
# Run from the project root.  About 50 minutes on 8 cores (the reference sweeps dominate).
set -e
PY=".venv/bin/python -I"
W=tests/verify/work/tbs
R=out/itineraries/turnback/routes
mkdir -p $W/plans
$PY tests/verify/sweep_tb_numbers.py                                   # tables, counts, md/json numbers
$PY tests/verify/sweep_tb_ref.py matches                               # S1: own matcher vs tb_matches.parquet
$PY tests/verify/sweep_tb_ref.py rows --select headline                # reference: headline-relevant rows
$PY tests/verify/sweep_tb_ref.py rows --select flips,skipped,random,infeasible,copied --n 80
$PY tests/verify/sweep_tb_ref.py rows --select cfg:a-ends-no           # reference: every covered row of the headline cfg
$PY tests/verify/sweep_tb_ref.py rows --select infeasible --n 0 --out $W/ref_infeasible_all.json
$PY tests/verify/sweep_tb_ref.py essential --select all                # essential_turnbacks
$PY tests/verify/sweep_tb_skipped_engine.py                            # skipped rows actually run with the engine
$PY tests/verify/sweep_tb_bnb.py                                       # S4 proofs (own exhaustive candidates + reference)
$PY tests/verify/sweep_tb_deps.py                                      # per-departure lists, champion comparison
$PY tests/verify/sweep_tb_kanda.py                                     # timing-free refutation from the raw timetable
$PY tests/verify/sweep_tb_replay_selftest.py                           # the replay rejects tampered itineraries
for f in opt_a-ends-no_rev_0508:tbr_北小金_馬橋_f4327e0f opt_a-ends-tb_rev_0508:tbr_北小金_馬橋_f4327e0f \
         community_fwd_0714:tbr_北小金_馬橋_c927d6a8 example_ld1040_1_rev_1100:ld1040_1; do
  it=${f%%:*}; rt=${f##*:}
  $PY tests/verify/check_turnback.py out/itineraries/turnback/$it.json --route $R/$rt.json
  $PY tests/verify/sweep_tb_replay.py out/itineraries/turnback/$it.json --route $R/$rt.json --show --json $W/replay_$it.json
done
# every feasible first departure of the headline candidates: engine CLI -> checker + own replay
gen() { n=$1; rt=$2; km=$3; shift 3
  $PY src/schedule.py departures $rt "$@" --out $W/plans/$n.json > $W/plans/$n.log 2>&1
  $PY tests/verify/check_turnback.py $W/plans/$n.json --route $rt | tail -1
  $PY tests/verify/sweep_tb_replay.py $W/plans/$n.json --route $rt --expect-km $km --json $W/plans/replay_$n.json | tail -1; }
A=$R/tbr_北小金_馬橋_f4327e0f.json; C=$R/tbr_北小金_馬橋_c927d6a8.json
gen optno_fwd $A 1048.1 --turnback a --tb-overlap ends --ltdexp no --tb-require '160-2-1@東京,160-4-yoyogi@新宿' --tb-disable 160-4-kanda
gen optno_rev $A 1048.1 --reverse --turnback a --tb-overlap ends --ltdexp no --tb-require '160-2-1@東京,160-4-yoyogi@新宿' --tb-disable 160-4-kanda
gen opttb_fwd $A 1050.7 --turnback a --tb-overlap ends --ltdexp tb --tb-require '160-2-1@東京,160-4-kanda@東京,160-4-yoyogi@新宿'
gen opttb_rev $A 1050.7 --reverse --turnback a --tb-overlap ends --ltdexp tb --tb-require '160-2-1@東京,160-4-kanda@東京,160-4-yoyogi@新宿'
gen comm_fwd $C 1049.6 --turnback a --tb-overlap ends --ltdexp tb --tb-require '160-2-1@東京,160-4-kanda@東京'
gen comm_rev $C 1049.6 --reverse --turnback a --tb-overlap ends --ltdexp tb --tb-require '160-2-1@東京,160-4-kanda@東京'
gen forbid_fwd out/routes/mf001.json 1041.0 --turnback a --tb-overlap forbid --ltdexp no --tb-require '160-2-1@御徒町' --tb-disable 160-4-kanda
gen forbid_rev out/routes/mf001.json 1041.0 --reverse --turnback a --tb-overlap forbid --ltdexp no --tb-require '160-2-1@御徒町' --tb-disable 160-4-kanda
$PY tests/verify/sweep_tb_json.py                                      # json / md / itinerary files / own results
$PY $W/coverage.py
