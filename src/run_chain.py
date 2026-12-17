#!/usr/bin/env python3
"""Run the timetable-dependent chain inside the tree this script is located in.

    .venv/bin/python -I src/run_chain.py [--jobs N] [--steps a,b,c] [--stamp TEXT] [--list]
    variants/strict/.venv/bin/python -I variants/strict/src/run_chain.py ...     (the strict tree, src/strict_tree.py)

Steps (canonical order; --steps runs a subset, always in this order):
  champion         schedule.py options / departures for mf001 (both directions) + the three W variants
                   (the same commands as the hand-run regeneration of 2026-12-10, whose notes are local and not in
                   the repository) and their replay validation (tests/validate_itinerary.py)
  sweep            sweep.py all
  variant_turnback variant_turnback.py --force (its pass table reads the night file)
  sweep_turnback   sweep_turnback.py all
  tadpole_tb       variant_tadpole_turnback.py (full run)
  profiles         plans_profiles.py all --force (its first sub-step 'champion' runs exactly the commands of
                   that hand-run regeneration (local notes) and asserts that the std run is byte-identical to
                   out/itineraries/champion_{fwd,rev}_plans.json of the champion step)
  night            OPT-IN, main tree only, never in a VARIANT tree: build_allnight_official.py (rebuilds the night
                   file; the old one is COPIED to the retired folder first, never moved, so a failed build cannot
                   leave the tree without a night file and schedule.py silently falling back to the placeholder)

Before a step its old outputs, scratch files and caches are MOVED to data/work/retired_<stamp>/<step>/<same relative
path> (a second retirement of the same step under the same stamp goes to <step>.2, <step>.3, ...), so that no stale
result or cache survives a change of night file, policy or transfer table.  The only caches kept are the
content-addressed solver files of variant_tadpole_turnback (see KEEP_EVIDENCE: graph-only, keyed by the sha of the
graph text and of the query text).

Logs: data/work/chain/<step>.log (stdout + stderr of every command of the step; the previous log is retired with
the step).  Status: data/work/chain/status.json: per step start, end, exit code, duration, policy (enabled stations
of data/night_wait_extra.json and its sha256), sha256 of the night file and of the three transfer tables, commands,
retired paths, kept caches, and a scan of the outputs for the recorded flags.night_wait_extra: a recorded list that
differs from the tree's policy fails the step with exit 96 (stale or mixed result); an output that does not mention
night_wait_extra is only noted.  The run stops at the first failing command or step.

Safety checks before running (skipped by --list):
  * a lock file data/work/chain/LOCK (one run per tree);
  * the policy file data/night_wait_extra.json must exist (a missing file would silently mean "no extra station");
  * in a VARIANT tree: TREE_SOURCE.json must match the tree's copied inputs, the main tree's current inputs and
    the main tree's src/ and tests/ (else: run `src/strict_tree.py make` in the main tree, or --allow-stale);
    the 'night' step is refused;
  * upstream: a step whose inputs come from an earlier step not run now needs that step's last status entry with
    exit 0 and the same night-file / policy / transfer-table sha256 (else --allow-stale-upstream);
  * the policy file, the night file and the transfer tables must not change during the run.
"""
import argparse, datetime, fnmatch, glob, hashlib, json, os, re, shutil, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = os.path.join(ROOT, '.venv', 'bin', 'python')
MARKER = os.path.join(ROOT, 'VARIANT')
IS_VARIANT = os.path.exists(MARKER)
CHAIN = os.path.join(ROOT, 'data', 'work', 'chain')
STATUS = os.path.join(CHAIN, 'status.json')
LOCK = os.path.join(CHAIN, 'LOCK')
POLICY = 'data/night_wait_extra.json'
NIGHT = 'data/allnight_official.json'
TRANSFERS = ['data/transfer_times.json', 'data/transfer_times_x075.json', 'data/transfer_times_x050.json']
SOURCE = 'TREE_SOURCE.json'

I = 'out/itineraries'
W_VARIANTS = [('24:30', '29:00', 'W2430-2900'), ('25:00', '28:30', 'W2500-2830'), ('25:30', '28:00', 'W2530-2800')]


def py(script, *a):
    return [PY, '-I', script, *a]


# ============================================================================================ steps
def champion_cmds(jobs):
    """the champion commands of the hand-run regeneration of 2026-12-10 (local notes, not in the repository), plus
    --jobs for 'departures' (the plans files do not record it: the std run of plans_profiles with --jobs 4 was
    byte-identical to the run with the default 8)"""
    cmds = []
    for d in ('fwd', 'rev'):
        R = ['--reverse'] if d == 'rev' else []
        cmds.append(py('src/schedule.py', 'options', 'out/routes/mf001.json', *R, '--out', f'{I}/champion_{d}.json'))
        cmds.append(py('src/schedule.py', 'departures', 'out/routes/mf001.json', *R,
                       '--out', f'{I}/champion_{d}_plans.json', '--md', f'{I}/champion_{d}.md',
                       '--options-json', f'{I}/champion_{d}.json', '--jobs', str(jobs)))
        for ws, we, tag in W_VARIANTS:
            cmds.append(py('src/schedule.py', 'options', 'out/routes/mf001.json', *R, '--w-start', ws, '--w-end', we,
                           '--out', f'{I}/champion_{d}_{tag}.json'))
    files = [f'{I}/champion_{d}{x}.json' for d in ('fwd', 'rev') for x in ('_plans', '')] + \
            [f'{I}/champion_{d}_{t}.json' for d in ('fwd', 'rev') for _, _, t in W_VARIANTS]
    cmds.append(py('tests/validate_itinerary.py', *files, '--route', 'out/routes/mf001.json', '--ref'))
    return cmds


CHAMP_OUT = [f'{I}/champion_{d}{x}' for d in ('fwd', 'rev')
             for x in ('.json', '.md', '_plans.json') + tuple(f'_{t}.json' for _, _, t in W_VARIANTS)]

# keep-evidence for the only caches that survive (quoted from src/variant_tadpole_turnback.py)
KEEP_EVIDENCE = '''src/variant_tadpole_turnback.py: every solver file is named by a hash of its whole input
(graph text, query text, K); the solver (build/solver) reads nothing else, so a file's content is a pure function of
its name.  The graph text comes from the station graph and the rule options (class G, built from Bs.edges), not from
the timetable: the night file only decides WHICH graphs/queries are asked for (pass table, train-class check), and
a different question has a different name.  The policy (A) and the transfer tables enter only S.setup / S.profile
(timetable part), never these files.

    def h(*parts):
        x = hashlib.sha256()
        for p in parts:
            x.update(str(p).encode())
            x.update(b"\\0")
        return x.hexdigest()[:20]
    ...
        self.text = f"{Bs.n} {len(lines)}\\n" + "\\n".join(lines) + "\\n"
        self.key = h(self.text)

    def _graph_file(gtext, gkey):
        gf = os.path.join(WORK, f"g_{gkey}.txt")
        if not os.path.exists(gf):
            with open(gf + f".{os.getpid()}", "w") as f:
                f.write(gtext)
            os.replace(gf + f".{os.getpid()}", gf)

    def run_bulk(gtext, gkey, qs, threads):
        qtext = f"{len(qs)}\\n" + "".join(f"{a} {b} {f} -1\\n" for a, b, f in qs)
        of = os.path.join(WORK, f"o_{h(gkey, qtext)}.txt")
        if not os.path.exists(of):
            ...
            r = subprocess.run([SOLVER, "bulk", gf, qf, of + ".tmp", str(threads)], ...)
            os.replace(of + ".tmp", of)

    def run_kbest(gtext, gkey, qs, K, threads):
        of = os.path.join(WORK, f"k_{h(gkey, qtext, K)}.jsonl")
        ... (same pattern, solver kbest, written to .tmp and renamed)

    def pathdfs_exe():   exe = os.path.join(WORK, "pathdfs_" + vt.sha(vt.PATHDFS_CPP))   (compiled helper, named by
                         the hash of its C++ source)
Both g_ and o_/k_ are written to a temporary name and renamed, so an interrupted run leaves no partial file under a
final name.  Everything else in data/work/tadpole_tb/ (tt_*.json timetable route files, sc_*.txt self-check graphs,
*.q / *.tmp leftovers) is retired.'''

STEPS = [
    {'name': 'champion', 'needs': [],
     'cmds': champion_cmds,
     'outputs': CHAMP_OUT,
     'scratch': [], 'caches': [], 'keep': [],
     'why': 'the published champion files; tests/validate_itinerary.py replays all 10.  No cache.'},
    {'name': 'sweep', 'needs': [],
     'cmds': lambda j: [py('src/sweep.py', 'all', '--jobs', str(j))],
     'outputs': ['out/routes_pairs', 'data/parquet/feasibility.parquet', 'data/parquet/feasibility_ladder_bounds.json',
                 'out/feasibility_summary.md', 'out/itineraries.json', f'{I}/sweep'],
     # tags of sweep.py: kbest1(.., 'pp' | 'lx' | f'lc{rnd}'), bulk(.., f'cov{rnd}_{L}'); other sweep_* files in
     # data/work (e.g. sweep_restore_*, sweep_tb_ref.orig_*) are not sweep.py's and are left alone
     'scratch': [f'data/work/sweep_{t}_{x}' for t in ('pp', 'lx', 'lc[0-9]*', 'cov[0-9]*_[0-9]*')
                 for x in ('q.txt', 'out.jsonl', 'out.txt')] + ['data/work/sgraph_covered.txt'],
     'caches': [], 'keep': [],
     'why': 'sweep.py constants RPAIRS (pp_ by step routes; lx_ / lc_ chosen by feasibility, so the whole folder is '
            'retired: step_routes deletes only pp_*), FEAS, BOUNDS, SUMMARY, EXPORT, VALDIR; scratch: kbest1/bulk '
            'query and output files in WORK (sweep_<tag>_*; the covered-graph ones depend on the timetable) and '
            'COV_GRAPH.  No cache.'},
    {'name': 'variant_turnback', 'needs': [],
     'cmds': lambda j: [py('src/variant_turnback.py', '--threads', str(j), '--force')],
     'outputs': ['data/parquet/pairs_turnback.parquet', 'out/variant_turnback.json', 'out/variant_turnback_report.txt',
                 'out/routes_turnback'],
     'scratch': [], 'caches': ['data/work/turnback'], 'keep': [],
     'why': 'the earlier hand-run command (--force).  The pass table reads the night file (schedule.load_night), '
            'so the result depends on it.  Cache WORK = data/work/turnback retired whole (as in the earlier hand-run '
            'regeneration): with --force its o_/ko_/kfo_/bfo_ files are recomputed anyway, and its '
            'gf_ files are written without a temporary name (a partial file of an interrupted run would be reused).'},
    {'name': 'sweep_turnback', 'needs': ['sweep', 'variant_turnback'],
     'cmds': lambda j: [py('src/sweep_turnback.py', 'all', '--jobs', str(j))],
     'outputs': ['data/parquet/tb_matches.parquet', 'data/parquet/feasibility_tb.parquet', 'out/turnback_summary.md',
                 'out/turnback.json', f'{I}/turnback'],
     'scratch': [], 'caches': ['data/work/turnback_sweep'], 'keep': [],
     'why': 'sweep_turnback.py constants MATCHES, FEAS_TB, SUMMARY, EXPORT, ITDIR; cache WORK = data/work/turnback_sweep '
            '(eval/ keyed by riding order + excursions + ltdexp only - NOT by night file, policy or transfer table; '
            'cand/, enum/ (thresholds from the timetable headline), routes/, ridden_*.json, analysis.json, times.json) '
            'retired whole ("fresh caches").'},
    {'name': 'tadpole_tb', 'needs': [],
     'cmds': lambda j: [py('src/variant_tadpole_turnback.py', '--threads', str(j))],
     'outputs': ['out/variant_tadpole_tb.json'],
     'scratch': [], 'caches': ['data/work/tadpole_tb'],
     'keep': [('data/work/tadpole_tb', ['g_*.txt', 'o_*.txt', 'k_*.jsonl', 'pathdfs_*'])],
     'why': 'the earlier hand-run command; OUTF; cache WORK = data/work/tadpole_tb retired except the content-addressed '
            'solver files (KEEP_EVIDENCE).  Full run on purpose, not a --timetable-only rerun: '
            'the output therefore has no key elapsed_timetable_only_s (not a regression); about 30 min '
            'instead of 1 min, less with the kept solver files.'},
    {'name': 'profiles', 'needs': ['champion', 'sweep', 'sweep_turnback'],
     'cmds': lambda j: [py('src/plans_profiles.py', 'all', '--jobs', str(j), '--force')],
     'outputs': [f'{I}/profiles', 'out/turnback_profiles.json', 'out/plans_profiles_summary.md'],
     'scratch': [], 'caches': ['data/work/profiles'], 'keep': [],
     'why': 'the earlier hand-run command; plans_profiles.py constants ITD (also its tbdeps cache), EXPORT, SUMMARY; '
            'cache WORK = data/work/profiles (dep_*, whatif_*, champion_*_std, tbdeps_times.json, replay/) retired '
            'whole.'},
]
NIGHT_STEP = {'name': 'night', 'needs': [],
              'cmds': lambda j: [py('src/build_allnight_official.py')],
              'outputs': [], 'copy_first': [NIGHT], 'scratch': [], 'caches': [], 'keep': [],
              'why': 'OPT-IN (--steps night), main tree only.  build_allnight_official.py writes OUT = '
                     'data/allnight_official.json (and runs build_dated_notes via jr_pages on the cached JR pages).'}
ORDER = ['night'] + [s['name'] for s in STEPS]
BYNAME = {s['name']: s for s in STEPS + [NIGHT_STEP]}
DEFAULT_STEPS = [s['name'] for s in STEPS]


# ============================================================================================ helpers
def now():
    return datetime.datetime.now().isoformat(timespec='seconds')


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def under(p, top):
    p, top = os.path.abspath(p), os.path.abspath(top)
    return p == top or p.startswith(top + os.sep)


def no_symlink_on_path(p):
    """True if no existing component of p below ROOT is a symlink"""
    rel = os.path.relpath(os.path.abspath(p), ROOT)
    cur = ROOT
    for part in rel.split(os.sep):
        cur = os.path.join(cur, part)
        if os.path.islink(cur):
            return False
    return True


def jdump(obj, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def policy_state():
    p = os.path.join(ROOT, POLICY)
    if not os.path.exists(p):
        return {'file': POLICY, 'exists': False, 'enabled': [], 'sha256': None}
    with open(p, encoding='utf-8') as f:
        d = json.load(f)
    en = sorted(e['station'] for e in d.get('stations', []) if e.get('enabled') is True)
    return {'file': POLICY, 'exists': True, 'enabled': en, 'sha256': sha256(p)}


def inputs_state():
    st = {'policy': policy_state()}
    n = os.path.join(ROOT, NIGHT)
    st['night_file'] = {'file': NIGHT, 'sha256': sha256(n) if os.path.exists(n) else None}
    st['transfers'] = {t: (sha256(os.path.join(ROOT, t)) if os.path.exists(os.path.join(ROOT, t)) else None)
                       for t in TRANSFERS}
    return st


def same_inputs(a, b):
    return (a['policy']['enabled'] == b['policy']['enabled'] and a['policy']['sha256'] == b['policy']['sha256']
            and a['night_file']['sha256'] == b['night_file']['sha256'] and a['transfers'] == b['transfers'])


def tree_name():
    if IS_VARIANT:
        with open(MARKER, encoding='utf-8') as f:
            return f.read().strip()
    return 'main'


def expand(rel):
    """glob relative to ROOT -> existing relative paths (files, dirs or links)"""
    if any(c in rel for c in '*?['):
        return sorted(os.path.relpath(p, ROOT) for p in glob.glob(os.path.join(ROOT, rel)))
    return [rel] if os.path.lexists(os.path.join(ROOT, rel)) else []


def retire_plan(step):
    """-> list of (relative path, mode 'move'|'copy') that exist now"""
    plan = []
    for rel in step.get('copy_first', []):
        plan += [(r, 'copy') for r in expand(rel)]
    for rel in step['outputs'] + step['scratch']:
        plan += [(r, 'move') for r in expand(rel)]
    keep = {d: pats for d, pats in step['keep']}
    for c in step['caches']:
        if c in keep:
            full = os.path.join(ROOT, c)
            if os.path.isdir(full):
                for x in sorted(os.listdir(full)):
                    if not any(fnmatch.fnmatch(x, p) for p in keep[c]):
                        plan.append((os.path.join(c, x), 'move'))
        else:
            plan += [(r, 'move') for r in expand(c)]
    log = os.path.join('data/work/chain', step['name'] + '.log')
    if os.path.lexists(os.path.join(ROOT, log)):
        plan.append((log, 'move'))
    return plan


def kept_now(step):
    out = []
    for d, pats in step['keep']:
        full = os.path.join(ROOT, d)
        if os.path.isdir(full):
            n = sum(1 for x in os.listdir(full) if any(fnmatch.fnmatch(x, p) for p in pats))
            out.append({'dir': d, 'patterns': pats, 'n_files': n})
    return out


def retire(step, stamp):
    plan = retire_plan(step)
    if not plan:
        return None, []
    base = os.path.join(ROOT, 'data', 'work', f'retired_{stamp}')
    dest = os.path.join(base, step['name'])
    k = 1
    while os.path.exists(dest):
        k += 1
        dest = os.path.join(base, f"{step['name']}.{k}")
    done = []
    for rel, mode in plan:
        src = os.path.join(ROOT, rel)
        if not under(src, ROOT) or not no_symlink_on_path(os.path.dirname(src)):
            raise SystemExit(f'run_chain: refusing to retire {src}: outside the tree or behind a symlink')
        dst = os.path.join(dest, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if mode == 'copy':
            shutil.copy2(src, dst)
        else:
            os.rename(src, dst) if os.stat(os.path.dirname(src)).st_dev == os.stat(os.path.dirname(dst)).st_dev \
                else shutil.move(src, dst)
        done.append({'path': rel, 'mode': mode})
    return os.path.relpath(dest, ROOT), done


MARK_RE = re.compile(r'"night_wait_extra"\s*:\s*(\[[^\]]*\])')


def policy_marks(step, policy):
    """in every JSON / Markdown output, the recorded flags.night_wait_extra lists; a list that differs from the
    tree policy fails the step (exit 96, see run()); a file that does not mention night_wait_extra is only noted"""
    res = []
    files = []
    for rel in step['outputs']:
        full = os.path.join(ROOT, rel)
        if os.path.isdir(full):
            if rel in ('out/routes_pairs', 'out/routes_turnback'):
                continue                       # route files carry no flags
            files += [os.path.relpath(os.path.join(d, f), ROOT) for d, _, fs in os.walk(full) for f in fs
                      if f.endswith(('.json', '.md'))]
        elif rel.endswith(('.json', '.md')) and os.path.exists(full):
            files.append(rel)
    for rel in sorted(files):
        if rel.endswith('/routes') or '/routes/' in rel:
            continue
        txt = open(os.path.join(ROOT, rel), encoding='utf-8', errors='replace').read()
        lists = []
        for m in MARK_RE.finditer(txt):
            try:
                lists.append(sorted(json.loads(m.group(1))))
            except ValueError:
                lists.append(None)
        mention = 'night_wait_extra' in txt
        bad = [x for x in lists if x != policy]
        res.append({'file': rel, 'n_records': len(lists), 'mentioned': mention, 'n_differing': len(bad),
                    'differing_values': sorted({json.dumps(x, ensure_ascii=False) for x in bad})[:5]})
    return res


# ============================================================================================ checks
def check_variant_source(args):
    """VARIANT tree: copies must equal TREE_SOURCE.json and the main tree's current files"""
    problems = []
    srcf = os.path.join(ROOT, SOURCE)
    if not os.path.exists(srcf):
        return [f'{SOURCE} missing (make the tree with src/strict_tree.py make)']
    with open(srcf, encoding='utf-8') as f:
        man = json.load(f)
    main = man['main_root']
    if not os.path.isdir(main):
        problems.append(f'main tree {main} not found (cannot compare)')
        main = None
    for rel, h in man['files'].items():
        t = os.path.join(ROOT, rel)
        if not os.path.exists(t) or sha256(t) != h:
            problems.append(f'tree copy changed since make: {rel}')
        if main:
            m = os.path.join(main, rel)
            if not os.path.exists(m):
                problems.append(f'gone from the main tree: {rel}')
            elif sha256(m) != h:
                problems.append(f'main tree changed since make: {rel}')
    if main:
        # new files in the main tree's code / input directories
        sys.path.insert(0, os.path.join(ROOT, 'src'))
        import strict_tree as STT
        for d in STT.CODE_DIRS:
            # exclusions are decided in the MAIN tree: its local-only folders under tests/ are not in this tree
            for r in STT.walk_files(os.path.join(main, d), main, lambda rel: STT.code_excluded(rel, main)):
                if r not in man['files']:
                    problems.append(f'new in the main tree since make: {r}')
        for p, kind, *_ in STT.WHITELIST:
            if kind == 'dir':
                for r in STT.walk_files(os.path.join(main, p), main):
                    if r not in man['files']:
                        problems.append(f'new in the main tree since make: {r}')
        for x in os.listdir(os.path.join(main, 'data')):
            r = os.path.join('data', x)
            if os.path.isfile(os.path.join(main, r)) and r != POLICY and r not in man['files']:
                problems.append(f'new in the main tree since make: {r}')
    pol = policy_state()
    if tree_name() == 'strict' and pol['enabled']:
        problems.append(f'strict tree with enabled policy stations {pol["enabled"]}')
    return problems


def check_upstream(names, cur, status):
    problems = []
    for n in names:
        for u in BYNAME[n]['needs']:
            if u in names:
                continue
            e = status.get('steps', {}).get(u)
            if e is None:
                problems.append(f'{n} needs {u}: no status entry (run it with this chain first)')
            elif e.get('exit_code') != 0:
                problems.append(f'{n} needs {u}: its last run failed or did not finish')
            elif not same_inputs(e['inputs'], cur):
                problems.append(f'{n} needs {u}: its last run used another night file / policy / transfer table')
    return problems


# ============================================================================================ main
def describe(names, jobs):
    st = inputs_state()
    print(f'tree: {ROOT}  ({tree_name()})')
    print(f'policy: {POLICY} enabled = {st["policy"]["enabled"]}  sha256 {st["policy"]["sha256"]}')
    print(f'night file: {NIGHT} sha256 {st["night_file"]["sha256"]}')
    for n in names:
        s = BYNAME[n]
        print(f'\n== {n}' + (f'   (needs: {", ".join(s["needs"])})' if s['needs'] else ''))
        print(f'   {s["why"]}')
        for c in s['cmds'](jobs):
            print('   $ ' + ' '.join(os.path.relpath(x, ROOT) if x == PY else x for x in c))
        for lab, key in (('copied to the retired folder first', 'copy_first'), ('outputs (retired, then rewritten)', 'outputs'),
                         ('scratch (retired)', 'scratch'), ('caches (retired)', 'caches')):
            if s.get(key):
                print(f'   {lab}: ' + ', '.join(s[key]))
        for d, pats in s['keep']:
            print(f'   caches KEPT: {d}/{{{",".join(pats)}}}  (content-addressed; evidence: KEEP_EVIDENCE in this script)')
        plan = retire_plan(s)
        print(f'   would retire now: {len(plan)} path(s)' + (': ' + ', '.join(
            f'{r}{" (copy)" if m == "copy" else ""}' for r, m in plan[:12]) + (' ...' if len(plan) > 12 else '')
            if plan else ''))
        kn = kept_now(s)
        if kn:
            print('   kept now: ' + ', '.join(f"{k['dir']} {k['n_files']} files" for k in kn))
    print(f'\nretired folder: data/work/retired_<stamp>/<step>/;  logs: data/work/chain/<step>.log;  status: '
          f'{os.path.relpath(STATUS, ROOT)}')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--jobs', type=int, default=4, help='worker processes / threads per step (default 4)')
    ap.add_argument('--steps', help=f'comma list of {",".join(ORDER)} (default: {",".join(DEFAULT_STEPS)})')
    ap.add_argument('--list', action='store_true', help='print the steps, commands, outputs and retired paths; run nothing')
    ap.add_argument('--stamp', help='name of the retired folder data/work/retired_<stamp>/ (default: date and time now)')
    ap.add_argument('--allow-stale', action='store_true', help='VARIANT tree: run even if the copies differ from the main tree')
    ap.add_argument('--allow-stale-upstream', action='store_true',
                    help='run a step although an upstream step was not run with the current inputs')
    args = ap.parse_args()
    names = DEFAULT_STEPS if not args.steps else [x.strip() for x in args.steps.split(',') if x.strip()]
    bad = [n for n in names if n not in BYNAME]
    if bad:
        ap.error(f'unknown step(s) {bad}; known: {ORDER}')
    names = [n for n in ORDER if n in names]
    if args.jobs < 1:
        ap.error('--jobs must be >= 1')
    if args.list:
        describe(names, args.jobs)
        return 0
    if 'night' in names and IS_VARIANT:
        raise SystemExit('run_chain: the night file is never rebuilt in a VARIANT tree (rebuild it in the main tree, '
                         'then refresh this tree with src/strict_tree.py make)')
    if args.stamp is not None:
        if not re.fullmatch(r'[A-Za-z0-9_.-]+', args.stamp):
            ap.error('--stamp: letters, digits, _ . - only')
        stamp = args.stamp
    else:
        stamp = time.strftime('%Y%m%d_%H%M%S')
    if not os.path.exists(os.path.join(ROOT, NIGHT)):
        raise SystemExit(f'run_chain: {NIGHT} missing (schedule.py would fall back to the placeholder file)')
    if not os.path.exists(PY):
        raise SystemExit(f'run_chain: {PY} missing')
    if not os.path.exists(os.path.join(ROOT, POLICY)):
        # schedule.night_wait_extra() reads a missing file as "no extra station" (= the strict reading); a chain run
        # in such a checkout would silently compute strict results where the default policy is meant
        raise SystemExit(f'run_chain: {POLICY} missing (the overnight-wait policy of this tree; the main tree tracks '
                         'it in git, src/strict_tree.py writes the strict tree\'s own copy)')
    if IS_VARIANT:
        probs = check_variant_source(args)
        if probs:
            print('run_chain: the tree is not in step with the main tree:', file=sys.stderr)
            for p in probs[:40]:
                print('  ' + p, file=sys.stderr)
            if len(probs) > 40:
                print(f'  ... {len(probs) - 40} more', file=sys.stderr)
            if not args.allow_stale:
                raise SystemExit('run_chain: refresh with `.venv/bin/python -I src/strict_tree.py make` in the main '
                                 'tree (or pass --allow-stale)')
    os.makedirs(CHAIN, exist_ok=True)
    if not no_symlink_on_path(CHAIN):
        raise SystemExit(f'run_chain: {CHAIN} is behind a symlink')
    # lock
    if os.path.exists(LOCK):
        try:
            pid = int(open(LOCK).read().split()[0])
            os.kill(pid, 0)
            raise SystemExit(f'run_chain: another run (pid {pid}) holds {LOCK}')
        except (ValueError, ProcessLookupError, IndexError):
            print(f'run_chain: removing stale lock {LOCK}', file=sys.stderr)
            os.remove(LOCK)
    with open(LOCK, 'x') as f:
        f.write(f'{os.getpid()} {now()}\n')
    try:
        return run(names, args, stamp)
    finally:
        os.remove(LOCK)


def run(names, args, stamp):
    status = json.load(open(STATUS, encoding='utf-8')) if os.path.exists(STATUS) else {}
    status.setdefault('steps', {})
    status.setdefault('history', [])
    status['tree'] = tree_name()
    status['root'] = ROOT
    cur = inputs_state()
    up = check_upstream(names, cur, status)
    if 'night' in names:                  # a new night file makes every upstream result not run now stale
        up += [f'{n} needs {u}: not run after the night step' for n in names for u in BYNAME[n]['needs']
               if u not in names]
    if up:
        for p in up:
            print('run_chain: ' + p, file=sys.stderr)
        if not args.allow_stale_upstream:
            raise SystemExit('run_chain: upstream not current (run those steps too, or --allow-stale-upstream)')
    run_rec = {'started': now(), 'stamp': stamp, 'steps': names, 'jobs': args.jobs, 'tree': tree_name(),
               'argv': sys.argv[1:], 'upstream_warnings': up}
    status['history'].append(run_rec)
    jdump(status, STATUS)
    for n in names:
        s = BYNAME[n]
        st_in = inputs_state()
        if n != 'night' and not same_inputs(st_in, cur):
            raise SystemExit('run_chain: the policy file, the night file or a transfer table changed during the run')
        print(f'{now()} [{n}] retiring old outputs/caches ...', flush=True)
        dest, done = retire(s, stamp)
        e = {'step': n, 'start': now(), 'end': None, 'exit_code': None, 'duration_s': None, 'stamp': stamp,
             'jobs': args.jobs, 'inputs': st_in, 'policy_enabled': st_in['policy']['enabled'],
             'night_file_sha256': st_in['night_file']['sha256'],
             'commands': [' '.join(os.path.relpath(x, ROOT) if x == PY else x for x in c) for c in s['cmds'](args.jobs)],
             'log': os.path.relpath(os.path.join(CHAIN, n + '.log'), ROOT), 'retired_to': dest,
             'retired': done, 'kept_caches': kept_now(s)}
        status['steps'][n] = e
        jdump(status, STATUS)
        t0 = time.time()
        rc = 0
        with open(os.path.join(CHAIN, n + '.log'), 'w', encoding='utf-8') as lf:
            lf.write(f'# run_chain step {n}  tree {ROOT} ({tree_name()})  stamp {stamp}\n'
                     f'# policy enabled {st_in["policy"]["enabled"]}  night sha256 {st_in["night_file"]["sha256"]}\n')
            for c in s['cmds'](args.jobs):
                line = ' '.join(os.path.relpath(x, ROOT) if x == PY else x for x in c)
                lf.write(f'\n# {now()} $ {line}\n')
                lf.flush()
                print(f'{now()} [{n}] $ {line}', flush=True)
                t1 = time.time()
                r = subprocess.run(c, cwd=ROOT, stdout=lf, stderr=subprocess.STDOUT)
                lf.write(f'# exit {r.returncode} after {time.time() - t1:.1f} s\n')
                lf.flush()
                if r.returncode != 0:
                    rc = r.returncode
                    break
        missing = [o for o in s['outputs'] if not os.path.exists(os.path.join(ROOT, o))] if rc == 0 else []
        if missing and rc == 0:
            rc = 97
        e.update({'end': now(), 'exit_code': rc, 'duration_s': round(time.time() - t0, 1),
                  'missing_outputs': missing})
        if n == 'night':
            e['night_file_sha256_after'] = inputs_state()['night_file']['sha256']
            cur = inputs_state()
        if rc == 0:
            e['policy_marks'] = policy_marks(s, st_in['policy']['enabled'])
            unmarked = [m['file'] for m in e['policy_marks'] if not m['mentioned']]
            differ = [m['file'] for m in e['policy_marks'] if m['n_differing']]
            if unmarked:
                print(f'{now()} [{n}] note: {len(unmarked)} output file(s) do not mention night_wait_extra: '
                      + ', '.join(unmarked[:6]) + (' ...' if len(unmarked) > 6 else ''), flush=True)
            if differ:                     # a recorded list != the tree policy = a stale or mixed result
                rc = 96
                e['exit_code'] = rc
                e['policy_mismatch'] = differ
                print(f'{now()} [{n}] FAIL: night_wait_extra differs from the tree policy '
                      f'{st_in["policy"]["enabled"]} in: ' + ', '.join(differ[:6])
                      + (' ...' if len(differ) > 6 else ''), flush=True)
        status['steps'][n] = e
        jdump(status, STATUS)
        print(f'{now()} [{n}] exit {rc} ({e["duration_s"]} s)' + (f'; missing outputs {missing}' if missing else ''),
              flush=True)
        if rc != 0:
            run_rec.update({'ended': now(), 'failed_step': n})
            jdump(status, STATUS)
            print(f'run_chain: stopped at {n} (see {e["log"]})', file=sys.stderr)
            return 1
    run_rec['ended'] = now()
    jdump(status, STATUS)
    return 0


if __name__ == '__main__':
    sys.exit(main())
