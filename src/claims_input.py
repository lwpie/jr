#!/usr/bin/env python3
"""The local, hand-supplied claim table read by the claim scripts (src/claim_check.py, src/claim_realism_critical.py,
src/claim_realism_floor.py; tests/verify/claim_ref.py has its own reader with the same message).

data/work/claim/claims.json is NOT in the repository: it holds a third party's claimed (departure, arrival) options
for the pair 北小金–馬橋 and is supplied by hand.  Shape:
  {"tight":   {"fwd": [["HH:MM", "HH:MM"], ...], "rev": [...]},
   "relaxed": {"fwd": [...], "rev": [...]},
   "directions": {"fwd": "<from>→<to>", "rev": "<from>→<to>"},
   "note": "..."}                                   (note optional)
Without the file the claim scripts cannot run; nothing else of the project reads it.
"""
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLAIMS = os.path.join(ROOT, 'data', 'work', 'claim', 'claims.json')
HELP = ('a local, hand-supplied table (not in the repository) of a third party\'s claimed options for 北小金–馬橋: '
        '{"tight"|"relaxed": {"fwd"|"rev": [["HH:MM","HH:MM"], ...]}, "directions": {"fwd": ..., "rev": ...}}')


def check(d, path):
    """the shape above, or SystemExit naming what is wrong"""
    hm = re.compile(r'\d{2}:\d{2}$')
    bad = []
    if not isinstance(d, dict):
        bad.append('not a JSON object')
    else:
        for m in ('tight', 'relaxed'):
            for k in ('fwd', 'rev'):
                v = (d.get(m) or {}).get(k) if isinstance(d.get(m), dict) else None
                if not isinstance(v, list) or not all(isinstance(x, list) and len(x) == 2 and all(
                        isinstance(t, str) and hm.match(t) for t in x) for x in v):
                    bad.append(f'{m}.{k} is not a list of ["HH:MM", "HH:MM"]')
        if not isinstance(d.get('directions'), dict) or not {'fwd', 'rev'} <= set(d['directions']):
            bad.append('directions.fwd / directions.rev missing')
    if bad:
        raise SystemExit(f'{os.path.relpath(path, ROOT)}: {"; ".join(bad)}.\nExpected {HELP}')
    return d


def load_claims(path=CLAIMS):
    if not os.path.exists(path):
        raise SystemExit(f'{os.path.relpath(path, ROOT)} not found: {HELP}')
    with open(path, encoding='utf-8') as f:
        return check(json.load(f), path)
