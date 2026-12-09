#!/usr/bin/env python3
"""Run the independent legality checker tests/verify/check_turnback.py with ANOTHER transfer table.

check_turnback.py always reads the minimum transfer times from schedule.DEF_TRANSFERS (data/transfer_times.json)
plus the plan's flags (default_transfer, min_transfer_scale).  This wrapper only re-points that path before the
checker runs; nothing else of the checker is changed.

Usage (from the project root, with -I):
  check_claim_plans.py --route ROUTE.json [--transfers TABLE.json] FILE [FILE ...]   (other args as check_turnback)
Without --transfers the checker runs unchanged (our researched table).
"""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_turnback as C  # noqa: E402


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if '--transfers' in argv:
        k = argv.index('--transfers')
        path = os.path.abspath(argv[k + 1])
        del argv[k:k + 2]
        C.S.DEF_TRANSFERS = path
        print(f'transfer table: {os.path.relpath(path, C.ROOT)}')
    else:
        print(f'transfer table: {os.path.relpath(C.S.DEF_TRANSFERS, C.ROOT)} (unchanged)')
    return C.main(argv)


if __name__ == '__main__':
    sys.exit(main())
