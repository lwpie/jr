#!/bin/sh
# Independent verification of the pipeline outputs.  usage: tests/verify/run_all.sh [prototype minfare_30.json]
# (about 9 minutes on 8 cores; every script can also be run alone with  .venv/bin/python -I tests/verify/<script>)
cd "$(dirname "$0")/../.." || exit 1
PY=.venv/bin/python
rc=0
if [ -n "$1" ]; then $PY -I tests/verify/v1_proto.py "$1" || rc=1; fi
for s in v3_fares v4_routes v6_p3 v8_allpairs v2_rederive v5_counts v7_tokutei; do
  echo "=== $s"; $PY -I tests/verify/$s.py || rc=1
done
[ $rc -eq 0 ] && echo "ALL VERIFICATION CHECKS PASSED" || echo "SOME VERIFICATION CHECKS FAILED"
exit $rc
