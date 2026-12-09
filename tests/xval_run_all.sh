#!/bin/bash
# Full cross-validation run (reviewer).  Writes tests/xval/RUN_LOG.txt.
#   bash tests/xval_run_all.sh
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
PY=$ROOT/.venv/bin/python
W=$ROOT/tests/xval
G=$ROOT/data/jgraph.txt
mkdir -p $W
cd $ROOT
exec > >(tee $W/RUN_LOG.txt) 2>&1
step() { echo; echo "===== $* ($(date +%H:%M:%S), load $(cut -d' ' -f1 /proc/loadavg))"; }
FAIL=0
chk() { if [ "$1" -ne 0 ]; then echo "!!! STEP FAILED (exit $1)"; FAIL=1; fi; }

step "build"
# build to a temporary name and rename, so a concurrent user of build/solver
# never sees a missing or half-written binary
g++ -O2 -std=c++17 -pthread -Wall -Wextra -o build/solver.new src/solver.cpp && mv build/solver.new build/solver; chk $?
g++ -O2 -std=c++17 -pthread -Wall -o build/brute_dfs.new tests/brute_dfs.cpp && mv build/brute_dfs.new build/brute_dfs; chk $?
./build/solver info $G | head -3

step "1a. tests/test_solver.py 2026 300"
$PY tests/test_solver.py 2026 300; chk $?
step "1b. ref_check.py selftest (300 graphs, seed 12345)"
$PY src/ref_check.py selftest; chk $?
step "1c. ref_check.py selftest --graphs 600 --seed 7"
$PY src/ref_check.py selftest --graphs 600 --seed 7; chk $?

step "2a. 40 reference queries: solver bulk vs stored ILP answers"
./build/solver bulk $G tests/ref_queries_real.txt $W/ref40_bulk.txt 8 2>/dev/null; chk $?
if diff -q $W/ref40_bulk.txt tests/ref_answers_real.txt >/dev/null; then echo "IDENTICAL 40/40"; else echo "DIFFERENT"; FAIL=1; fi
$PY src/ref_check.py ilp $G tests/ref_queries_real.txt $W/ref40_ilp.txt --jobs 8; chk $?
$PY tests/xval_compare.py tests/ref_queries_real.txt $W/ref40_bulk.txt $W/ref40_ilp.txt; chk $?

step "2b. 300 new queries (seed 777): solver bulk vs ILP vs exhaustive DFS"
$PY tests/xval_gen.py 777 $W/q300.txt $W/q300_meta.json; chk $?
./build/solver bulk $G $W/q300.txt $W/q300_bulk.txt 8 2>/dev/null; chk $?
( time ./build/brute_dfs $G $W/q300.txt $W/q300_brute.jsonl 20 1 8 ) 2>&1 | grep real; chk $?
$PY src/ref_check.py ilp $G $W/q300.txt $W/q300_ilp.txt --jobs 8; chk $?
$PY tests/xval_compare.py $W/q300.txt $W/q300_bulk.txt $W/q300_ilp.txt $W/q300_brute.jsonl $W/q300_meta.json; chk $?

step "2c. ILP on 1500 of the 5000 perf queries vs solver bulk (residual ILP failure rate)"
./build/solver bulk $G $W/perf5000_q.txt $W/perf5000_bulk.txt 8 2>/dev/null; chk $?
$PY src/ref_check.py ilp $G $W/perf5000_q.txt $W/perf1500_ilp.txt --sample 1500 --seed 5 --jobs 8; chk $?
$PY - <<'EOF'
W = "tests/xval/"
b = [int(x) for x in open(W + "perf5000_bulk.txt").read().split()]
rows = [l.split() for l in open(W + "perf1500_ilp.txt")]
na = [int(i) for i, a in rows if a == "NA"]
bad = [(int(i), b[int(i)], int(a)) for i, a in rows if a != "NA" and b[int(i)] != int(a)]
print(f'{{"section": "ilp_sample", "queries": {len(rows)}, "ilp_no_answer": {len(na)}, "bulk_vs_ilp_mismatch": {len(bad)}}}', bad[:5])
raise SystemExit(1 if bad or na else 0)
EOF
chk $?

step "3. kbest validation"
$PY tests/xval_kbest.py real; chk $?
$PY tests/xval_kbest.py nogood; chk $?
$PY tests/xval_kbest.py small; chk $?
$PY tests/xval_kbest.py dense; chk $?
$PY tests/xval_kbest.py swap300; chk $?
$PY tests/xval_kbest.py threads; chk $?
$PY tests/xval_kbest.py relabel; chk $?

step "4. HiGHS failure replay (root cause of the ILP mismatch)"
$PY tests/xval_highs_repro.py; chk $?

step "5. performance (5000 random real queries)"
$PY tests/xval_perf.py; chk $?

step "6. extra: station graph (data/sgraph.txt) vs contraction + exhaustive DFS"
if [ -f $ROOT/data/sgraph.txt ]; then $PY tests/xval_sgraph.py 120 120; chk $?; else echo "no sgraph.txt, skipped"; fi

step "done"
echo "OVERALL: $([ $FAIL -eq 0 ] && echo ALL STEPS PASSED || echo SOME STEP FAILED)"
exit $FAIL
