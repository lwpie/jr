"""Overnight-wait extra stations for the independent checkers (D3 of the 2026-12-11 overnight-wait policy).

The engine (src/schedule.py) adds the enabled stations of data/night_wait_extra.json to the all-night set A and
records the applied list in every output as flags.night_wait_extra.  A checker must not trust the engine's policy
code, so it takes the extra stations from the CHECKED FILE's own flags.night_wait_extra (absent = none), requires
each of them to be listed in this tree's data/night_wait_extra.json (enabled or not: a station the project never
declared cannot sneak in), and lets the command line override the list with --night-extra-stations LIST|none (used
for negative controls).  This module reads the policy file itself; it does not import src/schedule.py.
"""
import json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POLICY = os.path.join(ROOT, 'data/night_wait_extra.json')
HELP = ("overnight-wait extra stations to apply instead of the checked file's flags.night_wait_extra: a comma list "
        "of stations listed in data/night_wait_extra.json, or 'none'")


def declared(path=POLICY):
    """{station: entry} of every station listed in the policy file (enabled or not); {} if the file is missing"""
    if not os.path.exists(path):
        return {}
    d = json.load(open(path, encoding='utf-8'))
    out = {}
    for e in d.get('stations', []):
        st = e.get('station')
        if not isinstance(st, str) or not st or not isinstance(e.get('enabled'), bool):
            raise ValueError(f'{os.path.relpath(path, ROOT)}: malformed entry {e!r}')
        if st in out:
            raise ValueError(f'{os.path.relpath(path, ROOT)}: station {st} listed twice')
        out[st] = e
    return out


def parse_override(text):
    """--night-extra-stations value -> list of names ('none' / '' -> []); None -> None (no override)"""
    if text is None:
        return None
    t = text.strip()
    if t.lower() in ('none', ''):
        return []
    return [x.strip() for x in t.split(',') if x.strip()]


def extra_stations(flags, override=None, path=POLICY):
    """the extra all-night stations a checker applies: override (a list, e.g. from parse_override) if given, else
    flags['night_wait_extra'] (absent / None = none).  Each must be declared in the policy file -> sorted list;
    ValueError otherwise."""
    names = override if override is not None else ((flags or {}).get('night_wait_extra') or [])
    if isinstance(names, str):
        raise ValueError(f'night_wait_extra must be a list, got {names!r}')
    names = sorted(set(names))
    if names:
        dec = declared(path)
        bad = [s for s in names if s not in dec]
        if bad:
            raise ValueError(f'overnight-wait extra station(s) {", ".join(bad)} not listed in '
                             f'{os.path.relpath(path, ROOT)}')
    return names


def enabled(path=POLICY):
    """the stations the policy file enables, sorted: the default for reference tools that compute (rather than
    check a file), read here independently of src/schedule.py"""
    return sorted(st for st, e in declared(path).items() if e['enabled'])
