#!/usr/bin/env python3
"""Mirrored build tree for the STRICT overnight reading (announced all-night sections only).

The main tree computes the DEFAULT overnight-wait policy (data/night_wait_extra.json: 拝島 enabled).  The strict
results are computed in a mirrored tree (default variants/strict/, git-ignored) that has its own
data/night_wait_extra.json with every entry "enabled": false.  Every script derives ROOT from its own location
(os.path.abspath(__file__)), so variants/strict/src/<script> reads and writes only inside that tree.

Usage (from the main tree):
  .venv/bin/python -I src/strict_tree.py make   [--dir variants/strict]   create or refresh the tree
  .venv/bin/python -I src/strict_tree.py status [--dir variants/strict]   marker, policy, night-file sha256, code
                                                                         and input differences against the main tree
  (status also works from inside the tree: variants/strict/src/strict_tree.py status)

What the tree holds
  VARIANT               marker file, content "strict".  make refuses a target directory that exists without it.
  TREE_SOURCE.json      main tree path and the sha256 of every copied file (src/run_chain.py checks it).
  src/, tests/          real copies (without any 'work' folder, without __pycache__, and without the local-only
                        tests/ folders that git ignores, see code_excluded).
                        On refresh, files no longer in the main tree are removed; the tree's own tests/work and
                        tests/verify/work are left alone.
  data/*                every regular file directly under data/ (small: the largest is the night file, ~2 MB),
                        and data/routes/ when the main tree has it (optional local route files; no default reads
                        them since 2026-12-11, the scripts default to out/routes/mf001.json);
                        data/night_wait_extra.json is NOT copied but rewritten with every entry "enabled": false.
  WHITELIST             timetable-independent inputs from data/parquet/, out/, site/data/ (below, with producer and
                        reason).  Nothing computed under the timetable is copied in.
  symlinks              only .venv, build, data/raw, research (relative links into the main tree): no chain step
                        and no site builder writes there (see SYMLINKS).
  data/work/, out/...   created as real directories; filled by the tree's own chain (src/run_chain.py).

ORDER: run the main tree's timetable-independent builders first (build_data, build_graph, export_jgraph,
build_coords, the solver, pipeline all, build_timetable, build_dated_input, build_allnight_official, variant_tadpole,
oneday (writes out/oneday.json, which build_site_data requires), build_site_data), then `make` (again) before running the strict chain: the copies are snapshots, and
variants/strict/src/run_chain.py refuses to run when they differ from the main tree.  Then the strict tree's
src/run_chain.py, and its two page builders with --core <main>/site/data/core.json --out
<main>/site/data/{plans,turnback}_strict.json.
"""
import argparse, hashlib, json, os, shutil, stat, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MARKER = 'VARIANT'
VARIANT_NAME = 'strict'
SOURCE = 'TREE_SOURCE.json'
DEF_DIR = 'variants/strict'
POLICY = 'data/night_wait_extra.json'
NIGHT = 'data/allnight_official.json'

# ---------------------------------------------------------------------------------------------- symlinks
# (path, why nothing of the chain or the site builders writes there)
SYMLINKS = [
    ('.venv', 'Python environment; only pip writes there (the interpreter may add __pycache__ of site-packages, '
              'which does not depend on any result)'),
    ('build', 'compiled solver build/solver (g++, by hand); the chain compiles its helpers into data/work/*/'),
    ('data/raw', 'third-party downloads, read only (schedule.py stations.json, validate_itinerary.py, '
                 'sweep_tb_replay.py, build_site_turnback.py); only build_allnight_official/jr_pages, which the '
                 'tree never runs, touch data/raw/jreast_*'),
    ('research', 'notes; read by build_site_data.py (shuya_sections.json) and build_site_turnback.py '
                 '(turnback_practice.md); nothing writes there'),
]

# ---------------------------------------------------------------------------------------------- copied code
CODE_DIRS = ['src', 'tests']
OPT_DIRS = ['data/routes']      # copied when the main tree has them (local route files; nothing reads them by default)


def opt_dirs(main):
    return [d for d in OPT_DIRS if os.path.isdir(os.path.join(main, d)) and not os.path.islink(os.path.join(main, d))]


_LOCAL_ONLY = {}


def local_only(top, name, root=None):
    """is <top>/<name>/ of the main tree a local folder that git ignores (.gitignore or .git/info/exclude)?  Asked
    once per folder with a read-only `git check-ignore`; without git (or outside a repository) nothing is excluded.
    root = the MAIN tree (default: this script's tree; the variant tree's run_chain passes its main tree, because
    the question is about the main tree's folders and the variant tree does not hold them)."""
    root = root or ROOT
    key = (root, top, name)
    if key not in _LOCAL_ONLY:
        import subprocess
        try:
            r = subprocess.run(['git', '-C', root, 'check-ignore', '-q', f'{top}/{name}/'], capture_output=True)
            _LOCAL_ONLY[key] = r.returncode == 0
        except OSError:
            _LOCAL_ONLY[key] = False
    return _LOCAL_ONLY[key]


def code_excluded(rel, root=None):
    """rel = path relative to the tree root; True for parts of src/ and tests/ that are not copied: __pycache__,
    every 'work' folder, and the local-only folders directly under tests/ that git ignores.  root as in local_only."""
    root = root or ROOT
    parts = rel.split(os.sep)
    if '__pycache__' in parts or 'work' in parts:
        return True
    return len(parts) >= 2 and parts[0] == 'tests' and os.path.isdir(os.path.join(root, 'tests', parts[1])) \
        and local_only('tests', parts[1], root)


# ---------------------------------------------------------------------------------------------- whitelist
# (path, kind, producer, why it does not depend on the night file, the overnight policy or the transfer table,
#  who reads it)
WHITELIST = [
    ('data/parquet/tokyo_segments.parquet', 'file', 'src/build_data.py',
     'farert distances of the station graph; build_data reads only data/raw/farert and data/segment_overrides.json',
     'schedule.load_network, variant_turnback.Base, variant_tadpole_turnback, pipeline.load_base (sweep routes), '
     'tests/validate_itinerary.py, tests/verify/sweep_tb_replay.py'),
    ('data/parquet/tokyo_stations.parquet', 'file', 'src/build_data.py',
     'station list of the graph (same source as above)',
     'pipeline.load_base (sweep routes/ladder), tests/validate_itinerary.py'),
    ('data/parquet/station_index.parquet', 'file', 'src/pipeline.py',
     'station index of the solver graph; pipeline reads only the graph tables, never the timetable',
     'sweep.step_sweep, variant_turnback.Base (also enumerate), variant_tadpole_turnback'),
    ('data/parquet/pairs.parquet', 'file', 'src/pipeline.py',
     'fares and longest simple path per pair (solver on data/sgraph.txt); no timetable input',
     'sweep (routes, sweep, ladder), variant_turnback.Base, variant_tadpole_turnback, plans_profiles via sweep'),
    ('data/parquet/ladder.parquet', 'file', 'src/pipeline.py',
     'fare ladder of the graph optimum per fare level; no timetable input',
     'sweep (ladder fallback, report), variant_turnback.Base'),
    ('data/parquet/pairs_tadpole.parquet', 'file', 'src/variant_tadpole.py',
     "6の字 graph values per pair; variant_tadpole reads pairs.parquet, sgraph.txt and the solver only (it does not "
     "import schedule)", 'variant_tadpole_turnback (base values and self-check)'),
    ('data/parquet/tt_station_map.parquet', 'file', 'src/build_timetable.py',
     'open-data timetable (station map); build_timetable reads data/raw/mini-tokyo-3d, the graph tables and '
     'data/service_suspensions.json, never the night file, the policy or a transfer table',
     'schedule.load_records, build_site_data, build_site_plans'),
    ('data/parquet/tt_trains.parquet', 'file', 'src/build_timetable.py', 'open-data timetable (trains); as above',
     'schedule.load_records, tests/verify/sweep_tb_replay.py, build_site_plans'),
    ('data/parquet/tt_stops.parquet', 'file', 'src/build_timetable.py', 'open-data timetable (calls); as above',
     'schedule.load_records, tests/verify/sweep_tb_replay.py, build_site_plans'),
    ('out/routes', 'dir', 'src/pipeline.py',
     'route files mf*/ld* (graph optima); no timetable input',
     'sweep (mf, ld groups, champion export), schedule.py departures (champion step), variant_turnback, '
     'sweep_turnback, plans_profiles (mf001, mf002), build_site_plans'),
    ('out/results.json', 'file', 'src/pipeline.py', 'graph results (pairs, ladder, routes); no timetable input',
     'build_site_data, build_site_turnback'),
    ('out/variant_tadpole.json', 'file', 'src/variant_tadpole.py', '6の字 graph variant (see pairs_tadpole)',
     'build_site_plans'),
    ('out/routes_variant', 'dir', 'src/variant_tadpole.py', '6の字 route files tp*.json (graph only)',
     'build_site_plans (tp001.json)'),
    ('site/data/core.json', 'file', 'src/build_site_data.py',
     'page core data: graph, fares, ladder, the HARD-CODED announced all-night sections (NIGHT), served segments '
     '(covered_edges: which segments some train runs over, independent of A and of transfer times)',
     'build_site_plans, build_site_turnback when run without --core (the strict page data are built with --core '
     "<main>/site/data/core.json, the main tree's file itself; the tree never runs build_site_data)"),
]
# the night file itself (data/allnight_official.json, made by src/build_allnight_official.py) is copied with the
# small data files: it lists trains, cancellations, allnight_stations and allnight_stations_outside_announced; the
# policy is applied only when it is loaded (schedule.load_night), so the file does not depend on the policy.

# NOT copied (computed under the timetable or by a chain step; each tree computes its own):
NOT_COPIED = [
    'data/parquet/feasibility.parquet, feasibility_ladder_bounds.json (sweep.py)',
    'data/parquet/pairs_turnback.parquet, out/variant_turnback.json, out/variant_turnback_report.txt, '
    'out/routes_turnback/ (variant_turnback.py: its pass table reads the night file)',
    'data/parquet/tb_matches.parquet, feasibility_tb.parquet, out/turnback*.json|md (sweep_turnback.py)',
    'out/routes_pairs/ (sweep.py: pp_ from the graph, but lx_/lc_ chosen by feasibility; the chain rewrites it)',
    'out/itineraries*, out/feasibility_summary.md, out/plans_profiles_summary.md, out/turnback_profiles.json, '
    'out/variant_tadpole_tb.json',
    'data/work/* caches of any chain step',
    'data/parquet: chains, chain_stations, jnodes, farert_line_rows, pairs_p2, pairs_p3, routes_ladder, '
    'routes_minfare, station_coords, p6_meta.json, timings.json: timetable-independent but read by no chain '
    'step, validator or site builder that runs in the tree (not needed)',
]


# ---------------------------------------------------------------------------------------------- helpers
def die(msg):
    print(f'strict_tree: ERROR: {msg}', file=sys.stderr)
    sys.exit(2)


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def under(path, top):
    path, top = os.path.abspath(path), os.path.abspath(top)
    return path == top or path.startswith(top + os.sep)


class Guard:
    """every write goes through here: inside the target, and no existing ancestor (target included) a symlink"""

    def __init__(self, T):
        self.T = os.path.abspath(T)

    def check(self, path):
        p = os.path.abspath(path)
        if not under(p, self.T) or p == self.T and os.path.islink(p):
            die(f'refusing to write outside the target tree: {p}')
        cur = self.T
        if os.path.islink(cur):
            die(f'target {cur} is a symlink')
        rel = os.path.relpath(p, self.T)
        if rel == '.':
            return p
        parts = rel.split(os.sep)
        for k, part in enumerate(parts[:-1]):
            cur = os.path.join(cur, part)
            if os.path.islink(cur):
                die(f'refusing to write through the symlink {cur} (path {p})')
        return p

    def makedirs(self, d):
        self.check(os.path.join(d, 'x'))
        if os.path.islink(d):
            die(f'{d} is a symlink, expected a real directory')
        os.makedirs(d, exist_ok=True)

    def copy(self, src, dst):
        self.check(dst)
        if os.path.islink(dst):
            die(f'{dst} is a symlink, expected a real file')
        self.makedirs(os.path.dirname(dst))
        if os.path.exists(dst) and os.path.getsize(dst) == os.path.getsize(src) and sha256(dst) == sha256(src):
            return False
        tmp = dst + '.strict_tree_tmp'
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
        return True

    def remove(self, p):
        self.check(p)
        if os.path.islink(p) or os.path.isfile(p):
            os.remove(p)
        elif os.path.isdir(p):
            shutil.rmtree(p)

    def write_text(self, dst, text):
        self.check(dst)
        if os.path.islink(dst):
            die(f'{dst} is a symlink, expected a real file')
        self.makedirs(os.path.dirname(dst))
        tmp = dst + '.strict_tree_tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            f.write(text)
        os.replace(tmp, dst)


def walk_files(top, rel_base, excluded=None):
    """relative paths (to rel_base) of the regular files under top, not following symlinks"""
    out = []
    for d, dirs, files in os.walk(top):
        rd = os.path.relpath(d, rel_base)
        keep = []
        for x in sorted(dirs):
            r = os.path.normpath(os.path.join(rd, x))
            if os.path.islink(os.path.join(d, x)) or (excluded and excluded(r)):
                continue
            keep.append(x)
        dirs[:] = keep
        for x in sorted(files):
            r = os.path.normpath(os.path.join(rd, x))
            if excluded and excluded(r):
                continue
            if os.path.islink(os.path.join(d, x)):
                continue
            out.append(r)
    return out


def mirror(G, main, T, rel_top, excluded=None, purge_pycache=False):
    """copy main/rel_top -> T/rel_top; remove tree files not in main (excluded parts of the tree are left alone).
    -> (n copied, n unchanged, [removed])"""
    src_top, dst_top = os.path.join(main, rel_top), os.path.join(T, rel_top)
    if not os.path.isdir(src_top) or os.path.islink(src_top):
        die(f'{src_top} missing or not a real directory')
    G.makedirs(dst_top)
    files = walk_files(src_top, main, excluded)
    n_new = n_same = 0
    for r in files:
        if G.copy(os.path.join(main, r), os.path.join(T, r)):
            n_new += 1
        else:
            n_same += 1
    want = set(files)
    removed = []
    for d, dirs, fs in os.walk(dst_top, topdown=True):
        rd = os.path.relpath(d, T)
        keep = []
        for x in dirs:
            r = os.path.normpath(os.path.join(rd, x))
            full = os.path.join(d, x)
            if purge_pycache and x == '__pycache__':
                G.remove(full)
                continue
            if excluded and excluded(r):
                continue
            if os.path.islink(full):
                die(f'unexpected symlink inside a copied directory: {full}')
            keep.append(x)
        dirs[:] = keep
        for x in fs:
            r = os.path.normpath(os.path.join(rd, x))
            if excluded and excluded(r):
                continue
            if r not in want:
                G.remove(os.path.join(d, x))
                removed.append(r)
    # empty directories left behind by removals
    for d, dirs, fs in os.walk(dst_top, topdown=False):
        rd = os.path.relpath(d, T)
        if d != dst_top and not os.listdir(d) and not (excluded and excluded(rd)) \
                and not os.path.isdir(os.path.join(main, rd)):
            G.remove(d)
    return n_new, n_same, removed


def policy_entries(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding='utf-8') as f:
        d = json.load(f)
    return d


def enabled_of(d):
    if d is None:
        return []
    return sorted(e['station'] for e in d.get('stations', []) if e.get('enabled') is True)


def strict_policy(main_policy):
    d = {'_doc': (main_policy or {}).get('_doc', 'overnight-wait policy (see the main tree)'),
         '_variant': ('STRICT mirrored tree (src/strict_tree.py): every entry is "enabled": false, so the overnight '
                      'rule uses JR\'s announced all-night sections only (the behaviour before 2026-12-11).  '
                      'Rewritten by every `strict_tree.py make`; do not edit here.'),
         'stations': []}
    for e in (main_policy or {}).get('stations', []):
        e2 = dict(e)
        e2['enabled'] = False
        d['stations'].append(e2)
    return json.dumps(d, ensure_ascii=False, indent=1) + '\n'


def resolve(args):
    """-> (main root, tree root)"""
    if os.path.exists(os.path.join(ROOT, MARKER)):
        src = os.path.join(ROOT, SOURCE)
        if not os.path.exists(src):
            die(f'{ROOT} has a {MARKER} marker but no {SOURCE}')
        with open(src, encoding='utf-8') as f:
            main = json.load(f)['main_root']
        return main, ROOT
    T = args.dir if os.path.isabs(args.dir) else os.path.join(ROOT, args.dir)
    return ROOT, os.path.abspath(T)


def check_target(main, T):
    if os.path.exists(os.path.join(main, MARKER)):
        die(f'the main tree {main} itself carries a {MARKER} marker')
    if T == main or under(main, T):
        die(f'target {T} is the main tree or contains it')
    if under(T, main):
        first = os.path.relpath(T, main).split(os.sep)[0]
        if first in ('src', 'tests', 'data', 'out', 'site', 'build', '.venv', 'research', '.git', 'site_qa'):
            die(f'target {T} lies inside the main tree\'s {first}/')
    if os.path.islink(T):
        die(f'target {T} is a symlink')
    if os.path.exists(T):
        if not os.path.isdir(T):
            die(f'target {T} exists and is not a directory')
        m = os.path.join(T, MARKER)
        if not os.path.isfile(m) or os.path.islink(m):
            die(f'target {T} exists without a {MARKER} marker: refusing to touch it')
        with open(m, encoding='utf-8') as f:
            v = f.read().strip()
        if v != VARIANT_NAME:
            die(f'target {T} is a "{v}" tree, not "{VARIANT_NAME}"')


def human(n):
    for u in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or u == 'GB':
            return f'{n:.0f} {u}' if u == 'B' else f'{n:.1f} {u}'
        n /= 1024


def dir_size(p):
    return sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(p) for f in fs
               if not os.path.islink(os.path.join(d, f)))


# ---------------------------------------------------------------------------------------------- make
def cmd_make(args):
    main, T = resolve(args)
    if T == ROOT:
        die('make runs from the main tree, not from inside the variant tree')
    check_target(main, T)
    G = Guard(T)
    fresh = not os.path.exists(T)
    if fresh:
        parent = os.path.dirname(T)
        if not os.path.isdir(parent):
            os.makedirs(parent)              # e.g. variants/ (inside the main tree, git-ignored)
        os.mkdir(T)
        with open(os.path.join(T, MARKER), 'w', encoding='utf-8') as f:
            f.write(VARIANT_NAME + '\n')
    print(f'{"creating" if fresh else "refreshing"} {T} (main tree {main})')

    # missing inputs first: nothing is changed if one is missing
    missing = [p for p, kind, *_ in WHITELIST if not (os.path.isdir if kind == 'dir' else os.path.isfile)(
        os.path.join(main, p))]
    missing += [p for p, _ in SYMLINKS if not os.path.exists(os.path.join(main, p))]
    if not os.path.isfile(os.path.join(main, NIGHT)):
        missing.append(NIGHT)
    if missing:
        die('missing in the main tree: ' + ', '.join(missing))

    # symlinks
    links = {}
    for p, _why in SYMLINKS:
        dst = os.path.join(T, p)
        G.makedirs(os.path.dirname(dst))
        target = os.path.relpath(os.path.join(main, p), os.path.dirname(dst))
        if os.path.islink(dst):
            if os.readlink(dst) != target:
                G.remove(dst)
        elif os.path.exists(dst):
            die(f'{dst} exists as a real file/directory; expected the symlink -> {target}')
        if not os.path.islink(dst):
            G.check(dst)
            os.symlink(target, dst)
        links[p] = target

    # code
    rep = {}
    for d in CODE_DIRS:
        rep[d] = mirror(G, main, T, d, lambda rel: code_excluded(rel, main), purge_pycache=True)

    # small data files directly under data/ + data/routes/
    G.makedirs(os.path.join(T, 'data'))
    small = []
    for x in sorted(os.listdir(os.path.join(main, 'data'))):
        full = os.path.join(main, 'data', x)
        if os.path.isfile(full) and not os.path.islink(full) and x != os.path.basename(POLICY):
            small.append(os.path.join('data', x))
    for r in small:
        G.copy(os.path.join(main, r), os.path.join(T, r))
    stale_small = []
    for x in sorted(os.listdir(os.path.join(T, 'data'))):
        r = os.path.join('data', x)
        full = os.path.join(T, r)
        if os.path.isfile(full) and not os.path.islink(full) and r not in small and r != POLICY:
            G.remove(full)
            stale_small.append(r)
    route_dirs = opt_dirs(main)
    for d in route_dirs:
        rep[d] = mirror(G, main, T, d)

    # policy: every entry disabled
    mp = policy_entries(os.path.join(main, POLICY))
    G.write_text(os.path.join(T, POLICY), strict_policy(mp))

    # whitelisted inputs
    for p, kind, *_ in WHITELIST:
        if kind == 'dir':
            rep[p] = mirror(G, main, T, p)
        else:
            G.copy(os.path.join(main, p), os.path.join(T, p))

    # real directories the chain writes into
    for d in ('data/work', 'data/parquet', 'out', 'out/itineraries', 'site/data'):
        G.makedirs(os.path.join(T, d))

    # manifest
    files = {}
    for d in CODE_DIRS + route_dirs + [p for p, k, *_ in WHITELIST if k == 'dir']:
        for r in walk_files(os.path.join(T, d), T, code_excluded if d in CODE_DIRS else None):
            files[r] = sha256(os.path.join(T, r))
    for r in small + [p for p, k, *_ in WHITELIST if k == 'file']:
        files[r] = sha256(os.path.join(T, r))
    man = {'variant': VARIANT_NAME, 'main_root': main, 'made_at': time.strftime('%Y-%m-%d %H:%M:%S'),
           'made_by': 'src/strict_tree.py make', 'symlinks': links,
           'policy': {'file': POLICY, 'enabled': enabled_of(policy_entries(os.path.join(T, POLICY))),
                      'main_enabled': enabled_of(mp)},
           'inputs': sorted([p for p, *_ in WHITELIST] + small + route_dirs),
           'code_dirs': CODE_DIRS, 'files': files}
    G.write_text(os.path.join(T, SOURCE), json.dumps(man, ensure_ascii=False, indent=1) + '\n')

    # report
    for d in CODE_DIRS + route_dirs + [p for p, k, *_ in WHITELIST if k == 'dir']:
        n_new, n_same, removed = rep[d]
        print(f'  {d}/: {n_new} copied, {n_same} unchanged, {len(removed)} removed'
              + (f' ({", ".join(removed[:8])}{" ..." if len(removed) > 8 else ""})' if removed else ''))
    if stale_small:
        print(f'  removed stale data files: {", ".join(stale_small)}')
    print('\nsymlinks in the tree (whole tree walked, links not followed):')
    for p, tgt in all_symlinks(T):
        print(f'  {p} -> {tgt}   [resolves to {os.path.realpath(os.path.join(T, p))}]')
    print('\ncopied inputs:')
    for r in small:
        print(f'  {r:62s} {human(os.path.getsize(os.path.join(T, r))):>9s}')
    for d in route_dirs:
        print(f'  {d + "/":62s} {human(dir_size(os.path.join(T, d))):>9s}')
    for p, kind, prod, *_ in WHITELIST:
        full = os.path.join(T, p)
        sz = dir_size(full) if kind == 'dir' else os.path.getsize(full)
        n = f' ({len(os.listdir(full))} files)' if kind == 'dir' else ''
        print(f'  {p + ("/" if kind == "dir" else ""):62s} {human(sz):>9s}{n}   <- {prod}')
    print(f'\npolicy in the tree ({POLICY}): enabled {enabled_of(policy_entries(os.path.join(T, POLICY)))}; '
          f'main tree enabled {enabled_of(mp)}')
    print(f'night file sha256: tree {sha256(os.path.join(T, NIGHT))}  main {sha256(os.path.join(main, NIGHT))}')


def all_symlinks(T):
    out = []
    for d, dirs, files in os.walk(T):
        for x in dirs + files:
            full = os.path.join(d, x)
            if os.path.islink(full):
                out.append((os.path.relpath(full, T), os.readlink(full)))
    return sorted(out)


# ---------------------------------------------------------------------------------------------- status
def diff_dir(main, T, rel_top, excluded=None):
    a = set(walk_files(os.path.join(main, rel_top), main, excluded)) if os.path.isdir(os.path.join(main, rel_top)) else set()
    b = set(walk_files(os.path.join(T, rel_top), T, excluded)) if os.path.isdir(os.path.join(T, rel_top)) else set()
    changed = sorted(r for r in a & b if sha256(os.path.join(main, r)) != sha256(os.path.join(T, r)))
    return changed, sorted(a - b), sorted(b - a)


def cmd_status(args):
    main, T = resolve(args)
    print(f'tree: {T}')
    print(f'main: {main}')
    m = os.path.join(T, MARKER)
    if not os.path.isfile(m):
        print(f'marker: MISSING ({MARKER}) - not a variant tree (or not made yet)')
        return 1
    print(f'marker: {open(m, encoding="utf-8").read().strip()!r}')
    tp, mp = policy_entries(os.path.join(T, POLICY)), policy_entries(os.path.join(main, POLICY))
    print(f'policy in force in the tree ({POLICY}): enabled = {enabled_of(tp)}; listed = '
          f'{[(e["station"], e.get("enabled")) for e in (tp or {}).get("stations", [])]}')
    print(f'policy of the main tree: enabled = {enabled_of(mp)}')
    for lab, root in (('tree', T), ('main', main)):
        p = os.path.join(root, NIGHT)
        print(f'night file sha256 ({lab}): {sha256(p) if os.path.exists(p) else "MISSING"}')
    rc = 0
    for d in CODE_DIRS:
        ch, only_main, only_tree = diff_dir(main, T, d, lambda rel: code_excluded(rel, main))
        if ch or only_main or only_tree:
            rc = 1
        print(f'{d}/ differing from the main tree: {len(ch)} changed, {len(only_main)} only in main, '
              f'{len(only_tree)} only in the tree')
        for lab, xs in (('changed', ch), ('only in main', only_main), ('only in tree', only_tree)):
            for r in xs[:40]:
                print(f'    {lab}: {r}')
            if len(xs) > 40:
                print(f'    ... {len(xs) - 40} more')
    stale = []
    for p, kind, *_ in WHITELIST:
        if kind == 'dir':
            ch, a, b = diff_dir(main, T, p)
            if ch or a or b:
                stale.append(f'{p}/ ({len(ch)} changed, {len(a)} only in main, {len(b)} only in tree)')
        else:
            x, y = os.path.join(main, p), os.path.join(T, p)
            if not os.path.exists(y) or not os.path.exists(x) or sha256(x) != sha256(y):
                stale.append(p)
    for x in sorted(os.listdir(os.path.join(main, 'data'))):
        p = os.path.join('data', x)
        if p == POLICY or not os.path.isfile(os.path.join(main, p)):
            continue
        y = os.path.join(T, p)
        if not os.path.exists(y) or sha256(y) != sha256(os.path.join(main, p)):
            stale.append(p)
    print(f'copied inputs differing from the main tree: {stale or "none"}')
    if stale:
        rc = 1
    print('symlinks: ' + '; '.join(f'{p} -> {t}' for p, t in all_symlinks(T)))
    if rc:
        print('=> run `.venv/bin/python -I src/strict_tree.py make` in the main tree to refresh')
    return rc


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['make', 'status'])
    ap.add_argument('--dir', default=DEF_DIR, help=f'target tree (default {DEF_DIR}, relative to the main tree)')
    args = ap.parse_args()
    if args.cmd == 'make':
        cmd_make(args)
        return 0
    return cmd_status(args)


if __name__ == '__main__':
    sys.exit(main())
