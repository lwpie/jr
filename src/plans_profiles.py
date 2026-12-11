#!/usr/bin/env python3
"""Selectable plans under three transfer-margin profiles (std / x075 / x050).

The published plans (out/itineraries/champion_{fwd,rev}_plans.json, out/turnback.json) use the researched minimum
transfer times data/transfer_times.json ('std').  This script recomputes the same plans with two quicker derived
tables (data/transfer_times_x075.json, data/transfer_times_x050.json); everything else (routes, timetable, night
file, overnight window 25:15-28:15, first departures 12/31 04:00-16:00) is unchanged.  It imports src/schedule.py,
src/sweep.py and src/sweep_turnback.py and modifies none of them.

Steps (run with -I from the project root; every step is resumable, caches in data/work/profiles/):
  champion  A: `schedule.py departures out/routes/mf001.json [--reverse] --transfers T` for x075 / x050 ->
            out/itineraries/profiles/champion_{fwd,rev}_plans_{x075,x050}.json; the same command with the std table
            is written to data/work/profiles/ and asserted byte-identical to out/itineraries/champion_*_plans.json
  plans     B: full departures (sweep_turnback.best_run with a cached, profile-aware full_departures) for p1048,
            p1050, community x std/x075/x050 x fwd/rev -> data/work/profiles/dep_*.json
  whatif    D: p1048 / p1050, 馬橋 -> 北小金, overnight window ending 28:10 instead of 28:15
  export    C, E, F: annotations, recommended itineraries (out/itineraries/profiles/*.json), out/turnback_profiles.json,
            out/plans_profiles_summary.md; asserts the expected key numbers, the std reproduction of out/turnback.json
            and monotonicity (x050 <= x075 <= std per first departure)
  tbdeps    G: `schedule.py departures` (every feasible first departure with its full itinerary, miss analysis and
            recommended plan) for p1048, p1050, community x std/x075/x050 x fwd/rev ->
            out/itineraries/profiles/{plan}_{fwd,rev}_plans_{profile}.json + annot_{plan}_{dir}_{profile}.json;
            asserts: (dep, arr) sets = plans.{plan}.{prof}.departures, identical to the dep_* caches, recommended
            itinerary = plans.{plan}.{prof}.plan, required turn-backs / ridden_km / limited expresses per itinerary,
            monotonicity; adds plans.{plan}.{prof}.all_departures.{fwd,rev} and validation.all_departures_checks
            (also done by export)
  validate  replays every exported itinerary against the raw timetable (tests/verify/claim_replay.py with
            'file:<table>' as transfer model; std turn-back itineraries also tests/verify/sweep_tb_replay.py) and
            stores the results in out/turnback_profiles.json validation
  all       everything in order
Options: --jobs N (default 8), --force (ignore caches), --no-expect (do not stop on a difference from EXPECTED)
Overnight-wait policy: the all-night set is that of src/sweep.py (night file + this tree's data/night_wait_extra.json,
W.NIGHT_EXTRA; the schedule.py subprocesses read the same file); recorded as meta.flags.night_wait_extra, in every
itinerary's flags and in the dep_* / whatif_* caches (a cache made under another policy is recomputed).  The EXPECTED
numbers come in one set per policy (EXPECTED_SETS: strict = no extra station, default = 拝島), checked against the
night file of 2026-12-11; a policy without a set stops the run unless --no-expect.  The set used is recorded in
out/turnback_profiles.json validation.expected_numbers.
Plan tie-break (schedule.plan_search, rule 5): every plan comes from the selection; with a non-empty policy the
dep_* / whatif_* caches carry night_tiebreak = schedule.NIGHT_TIEBREAK and the departures files every plan's
night_extra_mode (older caches are recomputed).  Export checks (拝島 in the policy) that the main 05:08 plans of
p1048 / p1050 rev use the tie-break WHATIF_TIEBREAK and, in mode 'from', equal the what-if plans leg by leg.
"""
import argparse, filecmp, json, os, subprocess, sys, time
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))
import schedule as S  # noqa: E402
import sweep as W  # noqa: E402
import sweep_turnback as ST  # noqa: E402

PY = sys.executable
WORK = os.path.join(ROOT, 'data/work/profiles')
ITD = os.path.join(ROOT, 'out/itineraries/profiles')
EXPORT = os.path.join(ROOT, 'out/turnback_profiles.json')
SUMMARY = os.path.join(ROOT, 'out/plans_profiles_summary.md')
PUBLISHED_TB = os.path.join(ROOT, 'out/turnback.json')
CHAMP_ROUTE = 'out/routes/mf001.json'
PROFILES = {'std': 'data/transfer_times.json', 'x075': 'data/transfer_times_x075.json',
            'x050': 'data/transfer_times_x050.json'}
PROFILE_DESC = {'std': 'researched minimum transfer times (default 4 min, more at big stations)',
                'x075': 'std x 0.75, rounded to the nearest minute (halves to even); derived, not researched',
                'x050': 'std x 0.5, rounded to the nearest minute (halves to even); derived, not researched'}
DIRS = ('fwd', 'rev')
PLANS = {
    'p1048': {'route': 'out/routes/mf002.json', 'require': ['160-2-1@東京', '160-4-yoyogi@新宿'], 'cfg': 'a-ends-no',
              'ridden10': 10481, 'label': 'a-ends-no optimum', 'published': ('ridden', 'a-ends-no', 'best')},
    'p1050': {'route': 'out/routes/mf002.json', 'require': ['160-2-1@東京', '160-4-kanda@東京', '160-4-yoyogi@新宿'],
              'cfg': 'a-ends-tb', 'ridden10': 10507, 'label': 'a-ends-tb optimum',
              'published': ('ridden', 'a-ends-tb', 'best')},
    'community': {'route': 'out/routes/mf001.json', 'require': ['160-2-1@東京', '160-4-kanda@東京'], 'cfg': 'a-ends-tb',
                  'ridden10': 10496, 'label': 'community route', 'published': ('community',)},
}
WHATIF_W_END = '28:10'
# tie-break of the main 05:08 plans (p1048 / p1050 rev) with 拝島 in the policy: (night_extra_mode, night_extra_from)
WHATIF_TIEBREAK = {'std': ('from', '01/01 04:10'), 'x075': ('from', '01/01 04:10'), 'x050': ('strict-equal', None)}
WHATIF_DEP = S.pmin('05:08')
ARGS = None


# ----------------------------------------------------------------------------- expected key numbers (orchestrator)
def _e(n, window=None, pareto=None, arr_groups=None):
    d = {'n': n}
    if window:
        d['window'] = ['12/31 ' + window[0], '12/31 ' + window[1]]
    if pareto is not None:
        d['pareto'] = [('12/31 ' + a, b if '/' in b else '01/01 ' + b) for a, b in pareto]
    if arr_groups is not None:
        d['arr_groups'] = {('01/01 ' + k if '/' not in k else k): v for k, v in arr_groups.items()}
    return d


# Two sets, keyed by the overnight-wait policy applied (W.NIGHT_EXTRA, data/night_wait_extra.json): the STRICT
# set (no extra station; variants/strict/) and the DEFAULT set (拝島 allowed; the main tree).  Both were checked
# on 2026-12-11 against `schedule.py departures` runs with the night file of sha256 c5e61aff... (7 through links
# at 大崎 added; the runs and their summary are local work files, not in the repository).
STRICT_EXPECTED = {
    ('champion', 'fwd', 'std'): _e(29, ('04:52', '09:43'), [('07:14', '16:35'), ('09:43', '20:27')]),
    ('champion', 'fwd', 'x075'): _e(29, ('04:52', '09:43'), [('07:14', '16:25'), ('08:46', '18:34'), ('09:43', '19:17')]),
    ('champion', 'fwd', 'x050'): _e(64, ('04:52', '15:09'), [('08:46', '16:05'), ('09:43', '19:05'), ('10:50', '20:06'),
                                                            ('13:48', '20:46'), ('15:09', '01/02 00:40')]),
    ('champion', 'rev', 'std'): _e(47, ('04:45', '11:43'), [('05:27', '17:21'), ('07:44', '18:21'), ('11:43', '21:21')]),
    ('champion', 'rev', 'x075'): _e(49, ('04:45', '12:03'), [('05:27', '16:41'), ('09:00', '18:21'), ('12:03', '19:40')]),
    ('champion', 'rev', 'x050'): _e(50, ('04:45', '12:13'), [('07:14', '16:01'), ('10:15', '18:21'), ('12:13', '19:29')]),
    ('p1048', 'fwd', 'std'): _e(66, ('04:52', '15:29'), [('09:43', '20:06'), ('10:30', '21:55'), ('15:29', '01/02 00:00')]),
    ('p1048', 'fwd', 'x075'): _e(66, None, [('09:43', '19:45'), ('12:48', '21:55'), ('15:29', '23:43')]),
    ('p1048', 'fwd', 'x050'): _e(66, None, [('09:43', '19:45'), ('11:48', '20:36'), ('12:48', '21:38'), ('15:29', '22:53')]),
    ('p1048', 'rev', 'std'): _e(32, ('04:45', '09:25'), [('05:08', '15:21'), ('06:05', '17:21'), ('09:25', '19:40')]),
    ('p1048', 'rev', 'x075'): _e(39, ('04:45', '10:24'), [('05:08', '15:11'), ('06:25', '16:41'), ('10:24', '19:29')]),
    ('p1048', 'rev', 'x050'): _e(42, ('04:45', '10:53'), [('06:34', '13:08'), ('08:26', '17:51'), ('10:53', '18:21')]),
    ('p1050', 'fwd', 'std'): _e(66, None, None, {'01/02 00:00': 66}),
    ('p1050', 'fwd', 'x075'): _e(66, None, [('15:29', '23:43')]),
    ('p1050', 'fwd', 'x050'): _e(66, None, [('15:29', '23:25')]),
    ('p1050', 'rev', 'std'): _e(6, ('04:45', '06:05'), None),
    ('p1050', 'rev', 'x075'): _e(8, ('04:45', '06:25'), [('05:08', '15:11'), ('06:25', '16:41')]),
    ('p1050', 'rev', 'x050'): _e(9, ('04:45', '06:34'), [('06:34', '13:08')]),
    ('community', 'fwd', 'std'): _e(29, None, None, {'17:05': 11, '21:08': 18}),
    ('community', 'fwd', 'x075'): _e(29, ('04:52', '09:43'), [('07:14', '16:55'), ('08:46', '18:54'), ('09:43', '19:45')]),
    ('community', 'fwd', 'x050'): _e(56, ('04:52', '13:48'), [('08:46', '16:35'), ('09:43', '19:45'), ('10:50', '20:46'),
                                                             ('13:48', '21:20')]),
    ('community', 'rev', 'std'): _e(39, None, None, {'18:21': 15, '21:21': 24}),
    ('community', 'rev', 'x075'): _e(39, ('04:45', '10:24'), [('08:26', '18:21'), ('10:24', '19:40')]),
    ('community', 'rev', 'x050'): _e(39, None, [('09:33', '18:21'), ('10:24', '19:29')]),
}
# std arrival-set check for p1050 rev (15:21 or 17:51)
STRICT_ARRSET = {('p1050', 'rev', 'std'): {'01/01 15:21', '01/01 17:51'}}
STRICT_STD_REC = {   # out/turnback.json recommended plans and departure counts (fwd, rev)
    'p1048': ('rev', '12/31 05:08', '01/01 15:21', (66, 32)),
    'p1050': ('rev', '12/31 05:08', '01/01 15:21', (66, 6)),
    'community': ('fwd', '12/31 07:14', '01/01 17:05', (29, 39)),
}
STRICT_CHAMP_REC_STD = {'fwd': ('12/31 07:14', '01/01 16:35'), 'rev': ('12/31 05:27', '01/01 17:21')}
STRICT_WHATIF = {('p1048', 'std'): '01/01 13:48', ('p1048', 'x075'): '01/01 13:18'}

# DEFAULT set (拝島 allowed): the strict set with the only keys that change.  The 05:08 departure 馬橋 -> 北小金 of
# p1048 / p1050 waits at 拝島 in the window for the 05:01 八高線 train: std 15:21 -> 13:48, x075 15:11 -> 13:18
# (x050 13:08 either way); every other key, count and recommended plan equals the strict set.
DEFAULT_EXPECTED = dict(STRICT_EXPECTED)
DEFAULT_EXPECTED.update({
    ('p1048', 'rev', 'std'): _e(32, ('04:45', '09:25'), [('05:08', '13:48'), ('06:05', '17:21'), ('09:25', '19:40')]),
    ('p1048', 'rev', 'x075'): _e(39, ('04:45', '10:24'), [('05:08', '13:18'), ('06:25', '16:41'), ('10:24', '19:29')]),
    ('p1050', 'rev', 'x075'): _e(8, ('04:45', '06:25'), [('05:08', '13:18'), ('06:25', '16:41')]),
})
DEFAULT_ARRSET = {('p1050', 'rev', 'std'): {'01/01 13:48', '01/01 17:51'}}
DEFAULT_STD_REC = dict(STRICT_STD_REC)
DEFAULT_STD_REC.update({'p1048': ('rev', '12/31 05:08', '01/01 13:48', (66, 32)),
                        'p1050': ('rev', '12/31 05:08', '01/01 13:48', (66, 6))})
DEFAULT_CHAMP_REC_STD = dict(STRICT_CHAMP_REC_STD)
# the what-if (window ending 28:10) gives the same 05:08 arrivals as the default main result
DEFAULT_WHATIF = dict(STRICT_WHATIF)

EXPECTED_SETS = {
    (): {'name': 'strict', 'EXPECTED': STRICT_EXPECTED, 'ARRSET': STRICT_ARRSET, 'STD_REC': STRICT_STD_REC,
         'CHAMP_REC_STD': STRICT_CHAMP_REC_STD, 'WHATIF': STRICT_WHATIF},
    ('拝島',): {'name': 'default', 'EXPECTED': DEFAULT_EXPECTED, 'ARRSET': DEFAULT_ARRSET, 'STD_REC': DEFAULT_STD_REC,
               'CHAMP_REC_STD': DEFAULT_CHAMP_REC_STD, 'WHATIF': DEFAULT_WHATIF},
}
# the set of this tree's policy (None: no expected numbers for it; main() then stops unless --no-expect)
EXPECTED_SET = EXPECTED_SETS.get(tuple(W.NIGHT_EXTRA))
_X = EXPECTED_SET or {}
EXPECTED = _X.get('EXPECTED', {})
EXPECTED_ARRSET = _X.get('ARRSET', {})
EXPECTED_STD_REC = _X.get('STD_REC', {})
EXPECTED_CHAMP_REC_STD = _X.get('CHAMP_REC_STD', {})
EXPECTED_WHATIF = _X.get('WHATIF', {})


# ----------------------------------------------------------------------------- helpers
def log(*a):
    print(time.strftime('%H:%M:%S'), *a, file=sys.stderr, flush=True)


rel = ST.rel
jdump = ST.jdump
jload = ST.jload


_DONE = set()


def fresh(path):
    """cache hit: exists and (without --force) or already (re)computed in this process"""
    return os.path.exists(path) and (not ARGS.force or path in _DONE)


# version of the plan tie-break of the overnight-wait policy (schedule.plan_search) the caches must carry ({} when
# no extra station is in force: the caches stay as before)
TIEBREAK_KEY = {'night_tiebreak': S.NIGHT_TIEBREAK} if W.NIGHT_EXTRA else {}


def policy_ok(doc):
    """a cached dict made under this tree's policy and plan tie-break?"""
    return doc.get('night_wait_extra', []) == W.NIGHT_EXTRA and doc.get('night_tiebreak') == \
        TIEBREAK_KEY.get('night_tiebreak')


def plans_fresh(path):
    """fresh() for a `schedule.py departures` output: with extra stations in force, every plan must carry the
    tie-break fields (night_extra_mode; older files are recomputed)"""
    if not fresh(path):
        return False
    return not W.NIGHT_EXTRA or all('night_extra_mode' in p for p in jload(path)['plans'])


def params_for(prof, w_end=None):
    C = W.context()
    tr = S.load_transfers(os.path.join(ROOT, PROFILES[prof]), 1.0, None)
    return S.Params(tr, S.pmin(W.W_START), S.pmin(w_end or W.W_END), C['P'].A)


_STD_T = None


def std_table():
    global _STD_T
    if _STD_T is None:
        _STD_T = S.load_transfers(os.path.join(ROOT, PROFILES['std']), 1.0, None)
    return _STD_T


def annotate(it):
    """per transfer: std_min (the researched table's minimum for that change) and below_std = wait < std_min"""
    T = std_table()
    rows = []
    for k, t in enumerate(it['transfers']):
        a, b = it['legs'][k], it['legs'][k + 1]
        ra, rb = a['rail_out'], b['rail_in']
        m = T.get(t['sid'], ra, rb)
        rows.append({'k': k, 'station': t['sid'], 'from_rail': S.short_rail(ra), 'to_rail': S.short_rail(rb),
                     'from_train': a['train'], 'to_train': b['train'], 'arrive': t['arrive'], 'depart': t['depart'],
                     'wait': t['wait_min'], 'min_profile': t['min_required'], 'std_min': m,
                     'below_std': t['wait_min'] < m})
    below = [r for r in rows if r['below_std']]
    worst = sorted(below, key=lambda r: (r['wait'] - r['std_min'], r['wait'], r['k']))[:3]
    return rows, {'n_below_std': len(below),
                  'worst_below_std': [{k: r[k] for k in ('station', 'from_rail', 'to_rail', 'arrive', 'depart', 'wait',
                                                         'std_min', 'from_train', 'to_train')} for r in worst]}


def worst_str(w):
    return '; '.join(f"{x['station']} {x['from_rail']}→{x['to_rail']} {x['arrive'][6:]}→{x['depart'][6:]} "
                     f"wait {x['wait']} < {x['std_min']}" for x in w) or '-'


def arr_groups(plans):
    c = Counter((p['end']['abs'], p['end']['time']) for p in plans)
    return [{'arr': t, 'arr_abs': a, 'n': n} for (a, t), n in sorted(c.items())]


def dir_summary(D):
    """count, window, arrival groups, Pareto, recommended plan of one departures() result"""
    plans = D['plans']
    rec = next((p for p in plans if p['start']['abs'] == D['recommended_dep_abs']), None)
    return {'from': D['from'], 'to': D['to'], 'n_feasible_departures': D['n_plans'],
            'n_departures_tried': D['n_boarding_departures_tried'], 'search_window': D['window'],
            'first_dep': plans[0]['start']['time'] if plans else None,
            'last_dep': plans[-1]['start']['time'] if plans else None,
            'n_arriving_by_midnight': sum(1 for p in plans if p['end']['abs'] <= ST.MIDNIGHT),
            'arrival_groups': arr_groups(plans), 'pareto': D['pareto'],
            'recommended': None if rec is None else {'dep': rec['start']['time'], 'dep_abs': rec['start']['abs'],
                                                     'arr': rec['end']['time'], 'arr_abs': rec['end']['abs']}}


# ----------------------------------------------------------------------------- A champion
def champ_path(d, prof):
    if prof == 'std':
        return os.path.join(WORK, f'champion_{d}_plans_std.json')
    return os.path.join(ITD, f'champion_{d}_plans_{prof}.json')


def champ_cmd(d, prof, out):
    return [PY, '-I', 'src/schedule.py', 'departures', CHAMP_ROUTE] + (['--reverse'] if d == 'rev' else []) + \
        ['--transfers', PROFILES[prof], '--jobs', str(ARGS.jobs), '--out', rel(out)]


def step_champion():
    os.makedirs(ITD, exist_ok=True)
    os.makedirs(WORK, exist_ok=True)
    for prof in PROFILES:
        for d in DIRS:
            out = champ_path(d, prof)
            if plans_fresh(out):
                continue
            cmd = champ_cmd(d, prof, out)
            log('champion:', ' '.join(cmd[1:]))
            r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
            if r.returncode:
                raise SystemExit(r.stderr[-2000:])
            _DONE.add(out)
    for d in DIRS:
        pub = os.path.join(ROOT, f'out/itineraries/champion_{d}_plans.json')
        same = filecmp.cmp(champ_path(d, 'std'), pub, shallow=False)
        assert same, f'std champion {d} differs from {rel(pub)}'
        log(f'champion {d}: std run byte-identical to {rel(pub)}')


# ----------------------------------------------------------------------------- B plans
def dep_cache(plan, prof, d, tag=''):
    return os.path.join(WORK, f'dep_{plan}_{prof}_{d}{tag}.json')


def cfg_tb(plan):
    c = PLANS[plan]
    mode, ov, lx = ST.CFGS[c['cfg']]
    return mode, ov, lx


def disable_for(plan, d):
    c = PLANS[plan]
    mode, ov, _ = cfg_tb(plan)
    st = ST.stations_of(os.path.join(ROOT, c['route']))
    R = st[::-1] if d == 'rev' else list(st)
    return ST.disable_list(R, W.context()['net'], mode, ov, c['require'])


def hops_for(plan, rev, disable):
    c = PLANS[plan]
    mode, ov, lx = cfg_tb(plan)
    path = os.path.join(ROOT, c['route'])
    rid = os.path.basename(path)[:-5]
    rt = S.Route(ST.stations_of(path), W.context()['net'], rid, rev,
                 tb=S.TBConfig(mode, ov, require=c['require'], disable=disable))
    return S.Hops(rt, W.context()['ds'], lx)


def cached_full_departures(plan, prof):
    """drop-in for sweep_turnback.full_departures (same Route / Hops / departures call) with the profile's table,
    cached as JSON; the result is always the JSON round trip so first and resumed runs are identical"""
    P = params_for(prof)

    def fd(path, rid, rev, cfg, require, disable):
        assert cfg == PLANS[plan]['cfg'] and list(require) == PLANS[plan]['require']
        f = dep_cache(plan, prof, 'rev' if rev else 'fwd')
        if not fresh(f) or not policy_ok(jload(f)):
            mode, ov, lx = ST.CFGS[cfg]
            rt = S.Route(ST.stations_of(path), W.context()['net'], rid, rev,
                         tb=S.TBConfig(mode, ov, require=require, disable=disable))
            H = S.Hops(rt, W.context()['ds'], lx)
            t0 = time.time()
            D = S.departures(H, P, W.T_FROM, W.T_UNTIL, ARGS.jobs)
            D['disable'] = list(disable)
            if W.NIGHT_EXTRA:
                D['night_wait_extra'] = W.NIGHT_EXTRA
                D.update(TIEBREAK_KEY)
            jdump(D, f)
            _DONE.add(f)
            log(f'departures {plan} {prof} {"rev" if rev else "fwd"}: {D["n_plans"]} plans ({time.time() - t0:.0f} s)')
        D = jload(f)
        assert D['disable'] == list(disable)
        return D, None
    return fd


def run_plan(plan, prof):
    """sweep_turnback.best_run (the published recommendation rule) on the cached profile departures"""
    c = PLANS[plan]
    fd = cached_full_departures(plan, prof)
    path = os.path.join(ROOT, c['route'])
    feas = []
    for d in DIRS:
        D, _ = fd(path, os.path.basename(path)[:-5], d == 'rev', c['cfg'], c['require'], disable_for(plan, d))
        if D['n_plans']:
            feas.append(d)
    cand = {'id': plan, 'a': jload(path)['a'], 'b': jload(path)['b'], 'ridden10': c['ridden10'],
            'route10': jload(path)['total10'], 'require': c['require'], 'route_file': c['route'], 'feasible_dirs': feas}
    orig = ST.full_departures
    ST.full_departures = fd
    try:
        run = ST.best_run(cand, c['cfg'], W.context()['net'], c['label'])
    finally:
        ST.full_departures = orig
    return run


def step_plans():
    for plan in PLANS:
        for prof in PROFILES:
            run_plan(plan, prof)


# ----------------------------------------------------------------------------- D what-if 拝島
def whatif_one(plan, prof):
    f = os.path.join(WORK, f'whatif_{plan}_{prof}.json')
    if fresh(f):
        res = jload(f)
        if policy_ok(res):
            return res
    H = hops_for(plan, True, disable_for(plan, 'rev'))
    P = params_for(prof, WHATIF_W_END)
    n_st, n_ok, pairs, pareto = S.profile(H, P, W.T_FROM, W.T_UNTIL, ARGS.jobs)
    it = S.plan_for(H, P, WHATIF_DEP)
    res = {'plan': plan, 'profile': prof, 'direction': 'rev', 'from': H.route.R[0], 'to': H.route.R[-1],
           'w_end': WHATIF_W_END, 'n_feasible_departures': n_ok, 'n_departures_tried': n_st,
           'first_dep': S.fmt(pairs[0][0]) if pairs else None, 'last_dep': S.fmt(pairs[-1][0]) if pairs else None,
           'pareto': [{'dep': S.fmt(d), 'arr': S.fmt(a), 'dep_abs': d, 'arr_abs': a} for d, a in pareto],
           'departures': [{'dep': S.fmt(d), 'arr': S.fmt(a), 'dep_abs': d, 'arr_abs': a} for d, a in pairs],
           'itinerary_0508': it, **({'night_wait_extra': W.NIGHT_EXTRA} if W.NIGHT_EXTRA else {}), **TIEBREAK_KEY}
    jdump(res, f)
    _DONE.add(f)
    return res


def legs_key(it):
    """an itinerary's legs for a leg-by-leg comparison"""
    return [(l['train_id'], l['train'], l['from'], l['dep_abs'], l['to'], l['arr_abs']) for l in it['legs']]


def whatif_view(res, base_arr):
    it = res['itinerary_0508']
    out = {k: res[k] for k in ('w_end', 'n_feasible_departures', 'first_dep', 'last_dep', 'pareto')}
    out['n_feasible_departures_base'] = None
    if not it.get('feasible'):
        out['dep_0508'] = {'feasible': False}
        return out
    legs = it['legs']
    k9 = next((i for i, l in enumerate(legs) if str(l['train']).startswith('9545M') and l['from'] == '立川'
               and l['to'] == '拝島' and l['dep_abs'] == 1440 + S.pmin('03:59') and l['arr_abs'] == 1440 + S.pmin('04:10')),
              None)
    hachiko = None
    if k9 is not None and k9 + 1 < len(legs):
        n = legs[k9 + 1]
        if n['from'] == '拝島' and 'Hachiko' in n.get('railway', '') and n['dep_abs'] == 1440 + S.pmin('05:01'):
            hachiko = n
    night = [f"{l['train']} {l['from']} {l['dep'][6:]} → {l['to']} {l['arr'][6:]} [{l['railway']}]" for l in legs
             if 1440 + 60 <= l['arr_abs'] and l['dep_abs'] <= 1440 + 6 * 60]
    _, ann = annotate(it)
    out['dep_0508'] = {'feasible': True, 'dep': it['start']['time'], 'arr': it['end']['time'],
                       'arr_abs': it['end']['abs'], 'arr_main_result': S.fmt(base_arr) if base_arr else None,
                       'gain_min': (base_arr - it['end']['abs']) if base_arr else None,
                       'rides_9545M_tachikawa_0359_haijima_0410': k9 is not None,
                       'waits_at_haijima_until_0501_hachiko': hachiko is not None,
                       'haijima_wait_min': (hachiko['dep_abs'] - legs[k9]['arr_abs']) if hachiko else None,
                       'next_train_after_9545M': (f"{legs[k9 + 1]['train']} {legs[k9 + 1]['from']} "
                                                  f"{legs[k9 + 1]['dep'][6:]} [{legs[k9 + 1]['railway']}]")
                       if k9 is not None and k9 + 1 < len(legs) else None,
                       'overnight': it.get('overnight'), 'night_legs_01_00_06_00': night,
                       'n_transfers': it['n_transfers'], **ann}
    return out


def step_whatif():
    for plan in ('p1048', 'p1050'):
        for prof in PROFILES:
            whatif_one(plan, prof)


# ----------------------------------------------------------------------------- G all departures of the turn-back plans
TB_TIMES = os.path.join(WORK, 'tbdeps_times.json')


def tb_path(plan, d, prof):
    return os.path.join(ITD, f'{plan}_{d}_plans_{prof}.json')


def annot_path(name, d, prof):
    return os.path.join(ITD, f'annot_{name}_{d}_{prof}.json')


def tb_cmd(plan, d, prof, out):
    """the `schedule.py departures` command of one turn-back plan (flags = meta.flags.plans[plan])"""
    c = PLANS[plan]
    mode, ov, lx = cfg_tb(plan)
    dis = disable_for(plan, d)
    cmd = [PY, '-I', 'src/schedule.py', 'departures', c['route']] + (['--reverse'] if d == 'rev' else []) + \
        ['--turnback', mode, '--tb-overlap', ov, '--tb-require', ','.join(c['require'])]
    if dis:
        cmd += ['--tb-disable', ','.join(dis)]
    if lx != 'no':
        cmd += ['--ltdexp', lx]
    return cmd + ['--transfers', PROFILES[prof], '--jobs', str(ARGS.jobs), '--out', rel(out)]


def write_annot(D, plans_file, name, d, prof):
    """annotation file (out/itineraries/profiles/annot_{name}_{d}_{prof}.json): per first departure every transfer
    with the profile's and the std table's minimum; returns (file, by_first_departure)"""
    annot = {}
    for p in D['plans']:
        rows, ann = annotate(p)
        if prof == 'std':
            assert all(r['std_min'] == r['min_profile'] for r in rows), (name, d, p['start']['time'])
        annot[S.hm(p['start']['abs'])] = {'dep': p['start']['time'], 'dep_abs': p['start']['abs'],
                                           'arr': p['end']['time'], 'arr_abs': p['end']['abs'],
                                           'pareto': p['pareto'], 'n_transfers': p['n_transfers'], **ann,
                                           'transfers': rows}
    af = annot_path(name, d, prof)
    jdump({'route_id': D['route_id'], 'direction': d, 'profile': prof, 'transfers_file': PROFILES[prof],
           'std_table': PROFILES['std'], 'plans_file': plans_file,
           'note': 'per first departure (key HH:MM on 12/31): every transfer with the minimum of this profile '
                   '(min_profile) and of the researched std table (std_min); below_std = wait < std_min',
           'by_first_departure': annot}, af, 1)
    return af, annot


def tbdeps_run():
    """`schedule.py departures` for every turn-back plan x profile x direction (cached in out/itineraries/profiles/)"""
    os.makedirs(ITD, exist_ok=True)
    times = jload(TB_TIMES) if os.path.exists(TB_TIMES) else {}
    for plan in PLANS:
        for prof in PROFILES:
            for d in DIRS:
                out = tb_path(plan, d, prof)
                if plans_fresh(out):
                    continue
                cmd = tb_cmd(plan, d, prof, out)
                log('tbdeps:', ' '.join(cmd[1:]))
                t0 = time.time()
                r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
                if r.returncode:
                    raise SystemExit(r.stderr[-2000:])
                _DONE.add(out)
                times[rel(out)] = round(time.time() - t0, 1)
                jdump(times, TB_TIMES, 1)
                log(f'tbdeps {plan} {d} {prof}: {jload(out)["n_plans"]} plans ({times[rel(out)]} s)')


def _req_pairs(plan):
    return sorted(tuple(x.split('@')) for x in PLANS[plan]['require'])


def tbdeps_attach(plans_out, ref_blocks):
    """checks the 18 departures files, writes their annotation files and adds plans_out[plan][prof]['all_departures']
    (additive).  ref_blocks: list of (name, plans dict) of independently produced plans.{plan}.{prof} blocks to
    compare the departure lists with (the on-disk out/turnback_profiles.json, the freshly built export).
    -> (checks, problems)"""
    checks, problems = [], []

    def chk(name, ok, detail=None):
        checks.append({'check': name, 'ok': bool(ok)} | ({'detail': detail} if detail is not None and not ok else {}))
        if not ok:
            problems.append(f'{name}: {detail}')
    for plan, c in PLANS.items():
        mode, ov, lx = cfg_tb(plan)
        by_prof = {d: {} for d in DIRS}
        for prof in PROFILES:
            blk = plans_out[plan][prof]
            alld = {}
            for d in DIRS:
                f = tb_path(plan, d, prof)
                D = jload(f)
                tag = f'{plan} {d} {prof}'
                pairs = {p['start']['abs']: p['end']['abs'] for p in D['plans']}
                by_prof[d][prof] = pairs
                # -- shape: the champion fields plus the turn-back fields
                miss = [k for k in ('criterion', 'recommended_dep_abs', 'pareto', 'flags', 'turnback_cfg', 'window')
                        if k not in D]
                rec = next((p for p in D['plans'] if p['start']['abs'] == D['recommended_dep_abs']), None)
                for p in D['plans']:
                    for k in ('legs', 'transfers', 'slack_summary', 'pareto', 'turnbacks', 'ridden_km',
                              'max_overlap_level', 'ltdexp_legs'):
                        if k not in p:
                            miss.append(f"{p['start']['time']}:{k}")
                    for t in p['transfers']:
                        for k in ('if_missed_arrival', 'if_missed_arrival_abs', 'if_missed_delay_min', 'critical',
                                  'delaying', 'phase', 'off_route'):
                            if k not in t:
                                miss.append(f"{p['start']['time']}:transfers.{k}")
                    for l in p['legs']:
                        for k in ('tb', 'tb_part', 'from_off', 'to_off', 'ltdexp'):
                            if k not in l:
                                miss.append(f"{p['start']['time']}:legs.{k}")
                    if (p['pareto'] or p is rec) and p['transfers'] and not p.get('full_slack'):
                        miss.append(f"{p['start']['time']}:full_slack")
                chk(f'{tag}: champion + turn-back fields present', rec is not None and not miss, miss[:10])
                fl = D['flags']
                chk(f'{tag}: flags = meta.flags.plans', (fl.get('turnback'), fl.get('tb_overlap'), fl.get('ltdexp'),
                                                         fl.get('tb_require'), fl.get('tb_disable')) ==
                    (mode, ov, lx, c['require'], disable_for(plan, d)), fl)
                # -- same as the cached sweep_turnback.full_departures run (API path of the existing export)
                cd = jload(dep_cache(plan, prof, d))
                same = all(D[k] == cd[k] for k in ('plans', 'pareto', 'recommended_dep_abs', 'n_plans',
                                                   'n_boarding_departures_tried', 'turnback_cfg', 'window'))
                chk(f'{tag}: identical to {rel(dep_cache(plan, prof, d))} (plans, pareto, recommended)', same)
                # -- 1. departures and arrivals = the existing list
                for rn, ref in ref_blocks:
                    lst = ref[plan][prof]['departures'][d]
                    want = {x['dep_abs']: x['arr_abs'] for x in lst['departures']}
                    chk(f'{tag}: (dep, arr) set = {rn} plans.{plan}.{prof}.departures.{d}', want == pairs,
                        sorted(set(want.items()) ^ set(pairs.items()))[:10])
                    chk(f'{tag}: recommended_dep_abs = {rn} plans.{plan}.{prof}.departures.{d}.recommended_dep_abs',
                        lst['recommended_dep_abs'] == D['recommended_dep_abs'],
                        (lst['recommended_dep_abs'], D['recommended_dep_abs']))
                # -- EXPECTED key numbers
                pr = []
                check_expected((plan, d, prof), dir_summary(D), None, pr)
                chk(f'{tag}: expected key numbers (n, window, Pareto, arrival groups)', not pr, pr)
                # -- 2. the exported recommended itinerary
                if d == blk['recommended_direction']:
                    pv = blk['plan']
                    it = next((p for p in D['plans'] if p['start']['abs'] == pv['dep_abs']), None)
                    key = lambda l: (l['train'], l['from'], l['to'], l['dep'], l['arr'])
                    ok = it is not None and [key(l) for l in it['legs']] == [key(l) for l in pv['legs']] and \
                        it['end']['abs'] == pv['arr_abs']
                    chk(f'{tag}: itinerary at {pv["dep"]} = plans.{plan}.{prof}.plan (legs train/from/to/dep/arr)',
                        ok)
                # -- 3. turn-backs, ridden km, limited expresses
                bad_tb, bad_km, bad_lx = [], [], []
                for p in D['plans']:
                    hm_ = S.hm(p['start']['abs'])
                    got = sorted((t['iid'], t['apex']) for t in p.get('turnbacks') or [])
                    if got != _req_pairs(plan):
                        bad_tb.append((hm_, got))
                    if p.get('ridden_km') != c['ridden10'] / 10:
                        bad_km.append((hm_, p.get('ridden_km')))
                    lxl = [l for l in p['legs'] if l.get('ltdexp')]
                    if lxl and (lx != 'tb' or any(not l.get('tb') for l in lxl)):
                        bad_lx.append((hm_, [l['train'] for l in lxl]))
                    if p['ltdexp_legs'] != len(lxl):          # an int (count) in the itinerary
                        bad_lx.append((hm_, 'ltdexp_legs count'))
                chk(f'{tag}: every itinerary rides exactly {_req_pairs(plan)}', not bad_tb, bad_tb[:5])
                chk(f'{tag}: every itinerary ridden_km = {c["ridden10"] / 10}', not bad_km, bad_km[:5])
                chk(f'{tag}: limited expresses only with ltdexp tb and only on turn-back hops', not bad_lx, bad_lx[:5])
                # -- annotation + export block
                af, annot = write_annot(D, rel(f), plan, d, prof)
                ra = annot[S.hm(rec['start']['abs'])]
                alld[d] = {'plans_file': rel(f), 'annotation_file': rel(af), 'n_plans': D['n_plans'],
                           'recommended_dep': {'dep': rec['start']['time'], 'dep_abs': rec['start']['abs'],
                                               'arr': rec['end']['time'], 'arr_abs': rec['end']['abs'],
                                               'n_transfers': rec['n_transfers'], 'n_below_std': ra['n_below_std']},
                           'n_ltdexp_legs_max': max((p['ltdexp_legs'] for p in D['plans']), default=0),
                           'command': ' '.join(tb_cmd(plan, d, prof, f)[1:])}
            blk['all_departures'] = alld
        for d in DIRS:
            pr, notes = [], []
            monotone(f'{plan} {d} (all-departures files)', by_prof[d], pr, notes)
            chk(f'{plan} {d}: monotone x050 <= x075 <= std per first departure, feasible sets grow '
                f"({notes[0]['pairs_checked']} pairs)", not pr, pr[:5])
    return checks, problems


def step_tbdeps():
    tbdeps_run()
    if not os.path.exists(EXPORT):
        log('tbdeps: no out/turnback_profiles.json yet; the export step attaches the blocks')
        return
    out = jload(EXPORT)
    disk = jload(EXPORT)['plans']
    checks, problems = tbdeps_attach(out['plans'], [('out/turnback_profiles.json', disk)])
    if problems:
        for p in problems:
            log('FAIL', p)
        raise SystemExit(f'tbdeps: {len(problems)} failed checks; nothing exported')
    out['validation']['all_departures_checks'] = checks
    jdump(out, EXPORT, 1)
    write_summary(out)
    log(f'tbdeps: {len(checks)} checks ok -> {rel(EXPORT)}')


# ----------------------------------------------------------------------------- C/E/F export
def table_view(prof):
    t = jload(os.path.join(ROOT, PROFILES[prof]))
    by = {}
    for s, m in t.get('stations', {}).items():
        by.setdefault(m, []).append(s)
    return {'file': PROFILES[prof], 'description': PROFILE_DESC[prof], 'default': t['default'],
            'stations_by_minutes': {str(m): sorted(v) for m, v in sorted(by.items())},
            'pairs': [{'station': p['sid'], 'railways': p['railways'], 'minutes': p['minutes']} for p in t['pairs']],
            'factor': t.get('factor', 1.0), 'rounding': t.get('rounding')}


def expected_numbers_view(problems):
    """which EXPECTED set was asserted (recorded in out/turnback_profiles.json validation.expected_numbers)"""
    return {'policy_night_wait_extra': W.NIGHT_EXTRA,
            'set': EXPECTED_SET['name'] if EXPECTED_SET else None,
            'n_keys': len(EXPECTED), 'asserted': not ARGS.no_expect,
            'n_differences': len(problems),
            'note': ('src/plans_profiles.py EXPECTED_SETS: one set per overnight-wait policy; a run with --no-expect '
                     'exports even when numbers differ (then n_differences > 0 lists how many)')}


def check_expected(key, summ, plans_dep_arr, problems):
    e = EXPECTED.get(key)
    if e is None:
        return
    got_par = [(p['dep'], p['arr']) for p in summ['pareto']]
    if summ['n_feasible_departures'] != e['n']:
        problems.append(f"{key}: n {summ['n_feasible_departures']} != expected {e['n']}")
    if 'window' in e and [summ['first_dep'], summ['last_dep']] != e['window']:
        problems.append(f"{key}: window {summ['first_dep']}-{summ['last_dep']} != expected {e['window']}")
    if 'pareto' in e and got_par != e['pareto']:
        problems.append(f"{key}: Pareto {got_par} != expected {e['pareto']}")
    if 'arr_groups' in e:
        g = {x['arr']: x['n'] for x in summ['arrival_groups']}
        if g != e['arr_groups']:
            problems.append(f"{key}: arrival groups {g} != expected {e['arr_groups']}")
    if key in EXPECTED_ARRSET:
        g = {x['arr'] for x in summ['arrival_groups']}
        if g != EXPECTED_ARRSET[key]:
            problems.append(f'{key}: arrivals {g} != expected {EXPECTED_ARRSET[key]}')


def monotone(name, by_prof, problems, notes):
    """by_prof: profile -> {dep_abs: arr_abs}; arrival(x050) <= arrival(x075) <= arrival(std), feasible sets grow"""
    chain_ = ['std', 'x075', 'x050']
    n_checked = 0
    for a, b in zip(chain_, chain_[1:]):            # a slower, b quicker
        A, B = by_prof[a], by_prof[b]
        if not set(A) <= set(B):
            problems.append(f'{name}: feasible departures of {a} not contained in {b}: {sorted(set(A) - set(B))}')
        for d, arr in A.items():
            n_checked += 1
            if d in B and B[d] > arr:
                problems.append(f'{name}: dep {S.fmt(d)} arrives {S.fmt(B[d])} under {b} but {S.fmt(arr)} under {a}')
    notes.append({'what': name, 'n_feasible': {p: len(by_prof[p]) for p in chain_}, 'pairs_checked': n_checked})


def strip_ids(x):
    if isinstance(x, dict):
        return {k: strip_ids(v) for k, v in x.items() if k not in ('id', 'route_id', 'itinerary_file')}
    if isinstance(x, list):
        return [strip_ids(v) for v in x]
    return x


def export_block(plan, prof, run, dep_by_dir):
    """the shape of sweep_turnback.run_export_block (out/turnback.json ridden[cfg].best / community), with the
    itinerary saved under out/itineraries/profiles/ instead of out/itineraries/turnback/"""
    c = PLANS[plan]
    rec = run['recommended_plan']
    k = run['recommended_direction']
    path = os.path.join(ROOT, c['route'])
    pid = W.plan_id(f'{plan}_{prof}_{k}', rec)
    flags = dict(run['flags'])
    doc = dict(rec)
    doc['flags'] = dict(flags, transfers=PROFILES[prof])
    f = os.path.join(ITD, pid + '.json')
    jdump(doc, f, 1)
    rf = jload(path)
    blk = {'label': run['label'], 'cfg': run['cfg'], 'route_id': rf['id'],
           'same_as_route': (rf.get('same_as') or {}).get('route_id') if 'same_as' in rf else rf['id'],
           'a': rf['a'], 'b': rf['b'], 'route_km': rf['total10'] / 10,
           'ridden_km': run['candidate']['ridden10'] / 10, 'turnbacks_required': run['candidate']['require'],
           'stations': rf['stations'],
           'departures': {d: {kk: vv for kk, vv in v.items()} for d, v in run['directions'].items()},
           'recommended_direction': k, 'plan': ST.tb_plan_view(pid, rec, doc['flags']), 'itinerary_file': rel(f)}
    raw_blk = json.loads(json.dumps(blk))            # before the annotations (std comparison)
    # ---- C annotations (additive keys only)
    rows, ann = annotate(rec)
    for tv, r in zip(blk['plan']['transfers'], rows):
        tv['std_min'] = r['std_min']
        tv['below_std'] = r['below_std']
    blk['plan'].update(ann)
    for d, v in blk['departures'].items():
        by = {p['start']['abs']: annotate(p)[1] for p in dep_by_dir[d]['plans']}
        for x in v['departures']:
            x['n_below_std'] = by[x['dep_abs']]['n_below_std']
    blk['profile'] = prof
    blk['transfers_file'] = PROFILES[prof]
    blk['summary'] = {d: dir_summary(dep_by_dir[d]) for d in dep_by_dir}
    return blk, raw_blk, rec, f


def step_export():
    t0 = time.time()
    os.makedirs(ITD, exist_ok=True)
    problems, mono = [], []
    std_checks = []
    # ---- A + C champion
    champion = {}
    champ_files = {}
    champ_by = {d: {} for d in DIRS}
    for prof in PROFILES:
        champion[prof] = {}
        for d in DIRS:
            f = champ_path(d, prof)
            D = jload(f)
            summ = dir_summary(D)
            check_expected(('champion', d, prof), summ, None, problems)
            champ_by[d][prof] = {p['start']['abs']: p['end']['abs'] for p in D['plans']}
            af, annot = write_annot(D, rel(f) if prof != 'std' else f'out/itineraries/champion_{d}_plans.json',
                                    'champion', d, prof)
            rk = summ['recommended']
            ra = annot[S.hm(rk['dep_abs'])]
            champion[prof][d] = dict(summ, plans_file=rel(f) if prof != 'std' else
                                     f'out/itineraries/champion_{d}_plans.json',
                                     annotation_file=rel(af), command=' '.join(champ_cmd(d, prof, f)[1:]),
                                     recommended=dict(rk, n_transfers=ra['n_transfers'],
                                                      n_below_std=ra['n_below_std'],
                                                      worst_below_std=ra['worst_below_std']))
            champ_files[(d, prof)] = f
        if prof == 'std':
            for d in DIRS:
                r = champion['std'][d]['recommended']
                if d not in EXPECTED_CHAMP_REC_STD:      # no expected set for this policy (--no-expect)
                    continue
                ok = (r['dep'], r['arr']) == EXPECTED_CHAMP_REC_STD[d]
                std_checks.append({'check': f'champion {d} std recommended = {EXPECTED_CHAMP_REC_STD[d]}', 'ok': ok})
                if not ok:
                    problems.append(f"champion {d} std recommended {r['dep']} -> {r['arr']}")
    for d in DIRS:
        std_checks.append({'check': f'champion {d}: std run byte-identical to out/itineraries/champion_{d}_plans.json',
                           'ok': filecmp.cmp(champ_path(d, 'std'),
                                             os.path.join(ROOT, f'out/itineraries/champion_{d}_plans.json'),
                                             shallow=False)})
        monotone(f'champion {d}', champ_by[d], problems, mono)
    # ---- B plans
    pub = jload(PUBLISHED_TB)
    plans_out, rec_files = {}, []
    for plan, c in PLANS.items():
        plans_out[plan] = {}
        by_prof = {d: {} for d in DIRS}
        for prof in PROFILES:
            run = run_plan(plan, prof)
            deps = {d: jload(dep_cache(plan, prof, d)) for d in DIRS}
            for d in DIRS:
                summ = dir_summary(deps[d])
                check_expected((plan, d, prof), summ, None, problems)
                by_prof[d][prof] = {p['start']['abs']: p['end']['abs'] for p in deps[d]['plans']}
                assert all(p.get('ridden_km') == c['ridden10'] / 10 for p in deps[d]['plans']), (plan, prof, d)
            blk, raw_blk, rec, f = export_block(plan, prof, run, deps)
            rec_files.append((plan, prof, blk['recommended_direction'], f, rec))
            plans_out[plan][prof] = blk
            if prof == 'std':
                rows, _ = annotate(rec)
                assert all(r['std_min'] == r['min_profile'] for r in rows)
                node = pub
                for k in c['published']:
                    node = node[k]
                pubb = {k: v for k, v in node.items() if k in raw_blk}
                eq = strip_ids(pubb) == strip_ids(raw_blk)
                diff = sorted(k for k in raw_blk if strip_ids(raw_blk.get(k)) != strip_ids(node.get(k)))
                pv = blk['plan']
                got_key = (blk['recommended_direction'], pv['dep'], pv['arr'],
                           (blk['departures']['fwd']['n_feasible_departures'],
                            blk['departures']['rev']['n_feasible_departures']))
                kd, dep, arr, counts = EXPECTED_STD_REC.get(plan, got_key)   # no expected set: not compared
                key_ok = got_key == (kd, dep, arr, counts)
                lx_ok = True
                if plan == 'p1050':
                    lx_ok = any('かいじ 51号' in x['train'] or 'かいじ51号' in x['train'] for x in pv['ltdexp_legs'])
                std_checks.append({'check': f'{plan} std = published out/turnback.json block '
                                            f"{'.'.join(c['published'])} (ignoring id / route_id / itinerary_file)",
                                   'ok': eq, 'differing_keys': diff})
                std_checks.append({'check': f'{plan} std key numbers: {kd} {dep} -> {arr}, counts fwd/rev {counts}'
                                            + (' with かいじ51号' if plan == 'p1050' else ''),
                                   'ok': key_ok and lx_ok})
                if not (key_ok and lx_ok):
                    problems.append(f'{plan} std key numbers differ from out/turnback.json')
        for d in DIRS:
            monotone(f'{plan} {d}', by_prof[d], problems, mono)
    # ---- D what-if
    wi = {'description': (
        "What-if only (does not change any main result): the overnight window ends at 04:10 instead of 04:15 on 01/01 "
        "(--w-end 28:10).  Then the New-Year train 9545M 立川 03:59 → 拝島 04:10 arrives exactly at the end of the "
        "window, so waiting at 拝島 (not an all-night station of JR's announced sections) from 04:10 for the 05:01 "
        "八高線 train is allowed.  Same plans as p1048 / p1050, direction 馬橋 → 北小金 (rev), same search otherwise; "
        "dep_0508 = the earliest-arrival plan whose first train leaves 馬橋 at 05:08."
        + ("  Under this tree's overnight-wait policy 拝島 is already an all-night station (data/night_wait_extra.json), "
           "so the main results may already contain that wait; the what-if is kept for comparison."
           if '拝島' in W.NIGHT_EXTRA else '')),
          'w_end': WHATIF_W_END, 'w_end_main': W.W_END, 'night_wait_extra': W.NIGHT_EXTRA, 'plans': {}}
    for plan in ('p1048', 'p1050'):
        wi['plans'][plan] = {}
        for prof in PROFILES:
            res = whatif_one(plan, prof)
            D = jload(dep_cache(plan, prof, 'rev'))
            base = next((p['end']['abs'] for p in D['plans'] if p['start']['abs'] == WHATIF_DEP), None)
            v = whatif_view(res, base)
            v['n_feasible_departures_base'] = D['n_plans']
            wi['plans'][plan][prof] = v
            ex = EXPECTED_WHATIF.get((plan, prof))
            if ex is not None and v['dep_0508'].get('arr') != ex:
                problems.append(f"whatif {plan} {prof}: 05:08 -> {v['dep_0508'].get('arr')} != expected {ex}")
            if '拝島' in W.NIGHT_EXTRA:
                # tie-break (schedule.plan_search): where the main 05:08 plan needs 拝島 (mode 'from') it leans on it
                # as late as possible, from 04:10 = the what-if plan (window ending 28:10) leg by leg.  (x050: the
                # main plan is 'strict-equal' (405H 立川 04:46 → 拝島 04:59, no wait at 拝島 in the window) and the
                # what-if plan rides 9545M; same arrival, different legs - not compared.)
                main = next((p for p in D['plans'] if p['start']['abs'] == WHATIF_DEP), None)
                wit = res['itinerary_0508']
                same = main is not None and bool(wit.get('feasible')) and legs_key(main) == legs_key(wit)
                mode = None if main is None else main.get('night_extra_mode')
                v['dep_0508']['main_plan_equals_whatif_plan'] = same
                v['dep_0508']['main_plan_night_extra_mode'] = mode
                v['dep_0508']['main_plan_night_extra_from'] = None if main is None else main.get('night_extra_from')
                want = WHATIF_TIEBREAK.get(prof)
                if want is not None and (mode, v['dep_0508']['main_plan_night_extra_from']) != want:
                    problems.append(f'whatif {plan} {prof}: main 05:08 plan tie-break {mode} '
                                    f"{v['dep_0508']['main_plan_night_extra_from']} != expected {want}")
                if mode == 'from' and not same:
                    problems.append(f'whatif {plan} {prof}: the main 05:08 plan (mode from) differs from the what-if '
                                    f'plan leg by leg')
    # ---- G all departures of the turn-back plans (always fatal on a failed check)
    tbdeps_run()
    refs = [('export', plans_out)]
    if os.path.exists(EXPORT):
        refs.append(('out/turnback_profiles.json', jload(EXPORT)['plans']))
    tb_checks, tb_problems = tbdeps_attach(plans_out, refs)
    if tb_problems:
        for p in tb_problems:
            log('FAIL', p)
        raise SystemExit(f'{len(tb_problems)} failed all-departures checks; nothing exported')
    if problems and not ARGS.no_expect:
        for p in problems:
            log('DIFFERENCE', p)
        raise SystemExit(f'{len(problems)} differences from the expected numbers / asserts; nothing exported')
    # ---- E
    meta = {
        'generated_by': 'src/plans_profiles.py export', 'generated_at': time.strftime('%Y-%m-%d %H:%M'),
        'tables': {p: table_view(p) for p in PROFILES},
        'flags': {'calendar': W.FLAGS['calendar'], 'days': W.FLAGS['days'], 'night_file': W.FLAGS['allnight_file'],
                  'overnight_window': [W.W_START, W.W_END],
                  'overnight_rule': 'a wait intersecting the window is only allowed at an all-night station '
                                    '(the night file\'s allnight_stations + night_wait_extra)',
                  # overnight-wait policy applied (data/night_wait_extra.json; [] = announced sections only)
                  'night_wait_extra': W.NIGHT_EXTRA,
                  'first_departure_window': ['12/31 04:00', '12/31 16:00'],
                  'champion': {'route': CHAMP_ROUTE, 'turnback': 'off', 'ltdexp': 'no'},
                  'plans': {p: {'route': c['route'], 'cfg': c['cfg'], 'turnback': cfg_tb(p)[0],
                                'tb_overlap': cfg_tb(p)[1], 'ltdexp': cfg_tb(p)[2], 'tb_require': c['require'],
                                'tb_disable': {d: disable_for(p, d) for d in DIRS}, 'ridden_km': c['ridden10'] / 10}
                            for p, c in PLANS.items()}},
        'recommendation_rule': {
            'plan_within_direction': S.rank_key.__doc__.strip(),
            'direction (plans only)': 'sweep_turnback.best_run: the direction whose recommended plan maximises '
                                      '(arrives by 01/02 00:00, rank_key); ties keep the first of fwd, rev',
            'champion': 'per direction the recommended_dep_abs of schedule.py departures (= rank_key above), as '
                        'src/build_site_plans.py uses it'},
        'annotation': 'std_min = minimum transfer time of the researched std table for that change (station, '
                      'arriving railway, departing railway); below_std = wait < std_min; worst_below_std = the '
                      'three below-std changes with the smallest wait - std_min',
        'time_format': '"MM/DD HH:MM" plus *_abs = minutes since 2026-12-31 00:00',
        'profiles_order': list(PROFILES)}
    out = {'meta': meta, 'profiles': [{'id': p, **table_view(p)} for p in PROFILES], 'champion': champion,
           'plans': plans_out, 'whatif_haijima': wi,
           'validation': {'expected_numbers': expected_numbers_view(problems),
                          'std_reproduction': std_checks, 'monotonicity': {'ok': not problems, 'checked': mono},
                          'replay': None, 'all_departures_checks': tb_checks}}
    old = jload(EXPORT) if os.path.exists(EXPORT) else None
    if old and old.get('validation', {}).get('replay'):
        out['validation']['replay'] = old['validation']['replay']   # re-validated by the validate step
    jdump(out, EXPORT, 1)
    write_summary(out)
    log(f'export -> {rel(EXPORT)}, {rel(SUMMARY)} ({time.time() - t0:.0f} s); '
        f"std checks {sum(x['ok'] for x in std_checks)}/{len(std_checks)} ok")
    bad = [x for x in std_checks if not x['ok']]
    if bad:
        raise SystemExit(f'std reproduction failed: {bad}')


def par_str(par):
    return ' · '.join(f"{p['dep'][6:]}→{p['arr'][6:]}" + ('(+1)' if p['arr'].startswith('01/02') else '')
                      for p in par) or '-'


def write_summary(out):
    L = ['# Plans under three transfer-margin profiles', '',
         f"Generated by `src/plans_profiles.py` ({out['meta']['generated_at']}).  Profiles: "
         + '; '.join(f"**{p['id']}** `{p['file']}` (default {p['default']})" for p in out['profiles'])
         + '.  Everything else as in the published plans (window 25:15–28:15, first departures 12/31 04:00–16:00).'
         + '  Overnight-wait policy (data/night_wait_extra.json): '
         + (f"waiting in the window also allowed at {', '.join(out['meta']['flags'].get('night_wait_extra'))}."
            if out['meta']['flags'].get('night_wait_extra') else 'none (announced all-night sections only).'),
         '', 'n = feasible first departures; Pareto = dep→arr (arrival on 01/01 unless (+1)); n_below_std = changes of '
         'the recommended plan shorter than the researched std minimum.', '']
    profs = list(PROFILES)

    def table(title, rows):
        L.append(f'## {title}')
        L.append('')
        L.append('| | ' + ' | '.join(profs) + ' |')
        L.append('|---|' + '---|' * len(profs))
        for name, vals in rows:
            L.append(f'| {name} | ' + ' | '.join(str(v).replace('|', '/') for v in vals) + ' |')
        L.append('')
    ch = out['champion']
    rows = []
    for d in DIRS:
        s0 = ch['std'][d]
        rows += [(f"{d} ({s0['from']}→{s0['to']}) n", [ch[p][d]['n_feasible_departures'] for p in profs]),
                 (f'{d} window', [f"{ch[p][d]['first_dep'][6:]}–{ch[p][d]['last_dep'][6:]}" for p in profs]),
                 (f'{d} Pareto', [par_str(ch[p][d]['pareto']) for p in profs]),
                 (f'{d} recommended', [f"{ch[p][d]['recommended']['dep'][6:]}→{ch[p][d]['recommended']['arr']}"
                                       for p in profs]),
                 (f'{d} rec. n_below_std', [ch[p][d]['recommended']['n_below_std'] for p in profs]),
                 (f'{d} rec. worst changes', [worst_str(ch[p][d]['recommended']['worst_below_std']) for p in profs])]
    table('Champion mf001 (no turn-backs), 1035.4 km', rows)
    for plan, by in out['plans'].items():
        rows = []
        for d in DIRS:
            s0 = by['std']['summary'][d]
            rows += [(f"{d} ({s0['from']}→{s0['to']}) n", [by[p]['summary'][d]['n_feasible_departures'] for p in profs]),
                     (f'{d} window', [f"{by[p]['summary'][d]['first_dep'][6:]}–{by[p]['summary'][d]['last_dep'][6:]}"
                                      for p in profs]),
                     (f'{d} Pareto', [par_str(by[p]['summary'][d]['pareto']) for p in profs]),
                     (f'{d} arrival groups', [', '.join(f"{g['arr'][6:]}×{g['n']}" for g in by[p]['summary'][d]['arrival_groups'])
                                              if len(by[p]['summary'][d]['arrival_groups']) <= 4 else
                                              f"{len(by[p]['summary'][d]['arrival_groups'])} distinct" for p in profs])]
            if all('all_departures' in by[p] for p in profs):
                rows.append((f'{d} recommended (all-departures file)',
                             [f"{by[p]['all_departures'][d]['recommended_dep']['dep'][6:]}→"
                              f"{by[p]['all_departures'][d]['recommended_dep']['arr']}" for p in profs]))
        rows += [('recommended', [f"{by[p]['recommended_direction']} {by[p]['plan']['from']} {by[p]['plan']['dep']} → "
                                  f"{by[p]['plan']['to']} {by[p]['plan']['arr']}" for p in profs]),
                 ('rec. transfers / min buffer', [f"{by[p]['plan']['n_transfers']} / {by[p]['plan']['min_buffer_min']}"
                                                  for p in profs]),
                 ('rec. overnight', [(by[p]['plan']['overnight'] or {}).get('where') for p in profs]),
                 ('rec. limited express', [', '.join(f"{x['train']} {x['from']}→{x['to']} {x['dep'][6:]}"
                                                     for x in by[p]['plan']['ltdexp_legs']) or '-' for p in profs]),
                 ('rec. n_below_std', [by[p]['plan']['n_below_std'] for p in profs]),
                 ('rec. worst changes', [worst_str(by[p]['plan']['worst_below_std']) for p in profs])]
        c = PLANS[plan]
        table(f"{plan}: {c['route']} {c['cfg']}, require {', '.join(c['require'])}, {c['ridden10'] / 10} km", rows)
    wi = out['whatif_haijima']
    L.append('## What-if 拝島 (window ends 04:10 instead of 04:15; 馬橋 → 北小金)')
    L.append('')
    L.append(wi['description'])
    L.append('')
    L.append('| plan | profile | n | Pareto | 05:08 → arr (main result) | 9545M → 拝島, wait for 05:01 八高線 |')
    L.append('|---|---|---|---|---|---|')
    for plan, by in wi['plans'].items():
        for p, v in by.items():
            d = v['dep_0508']
            L.append(f"| {plan} | {p} | {v['n_feasible_departures']} (main {v['n_feasible_departures_base']}) | "
                     f"{par_str(v['pareto'])} | {d.get('arr')} ({d.get('arr_main_result')}) | "
                     f"{d.get('rides_9545M_tachikawa_0359_haijima_0410')} / {d.get('waits_at_haijima_until_0501_hachiko')} |")
    L.append('')
    val = out['validation']
    L.append('## Validation')
    L.append('')
    for x in val['std_reproduction']:
        L.append(f"- {'OK' if x['ok'] else 'FAIL'}: {x['check']}")
    L.append(f"- monotonicity (x050 ≤ x075 ≤ std per first departure, feasible sets grow): "
             f"{'OK' if val['monotonicity']['ok'] else 'FAIL'} ({len(val['monotonicity']['checked'])} route-directions)")
    rp = val.get('replay')
    if rp:
        for x in rp['runs']:
            L.append(f"- `{x['command']}`: {x['n']} itineraries, {x['n_fail']} with violations")
        if rp.get('below_std_crosscheck') is not None:
            L.append(f"- n_below_std cross-check against the replay's own count: {rp['below_std_crosscheck']}")
    else:
        L.append('- raw-timetable replay: run `src/plans_profiles.py validate`')
    with open(SUMMARY, 'w', encoding='utf-8') as f:
        f.write('\n'.join(L) + '\n')


# ----------------------------------------------------------------------------- validation
def replay_plan(label, route, d, prof, it, ltdexp):
    # night_wait_extra: the overnight-wait extra stations the plan was made with (claim_replay adds them to 'std')
    return {'label': label, 'route': route, 'dir': d, 'transfers': 'file:' + PROFILES[prof], 'overnight': 'std',
            'night_wait_extra': (it.get('flags') or {}).get('night_wait_extra', W.NIGHT_EXTRA),
            'ltdexp': ltdexp, 'night_file': True, 'first_dep_abs': it['start']['abs'], 'arrival_abs': it['end']['abs'],
            'excursions': [{'iid': t['iid'], 'apex': t['apex']} for t in it.get('turnbacks') or []],
            'legs': [{k: l[k] for k in ('from', 'to', 'dep_abs', 'arr_abs', 'train_id')} for l in it['legs']]}


def step_validate():
    out = jload(EXPORT)
    RD = os.path.join(WORK, 'replay')
    os.makedirs(RD, exist_ok=True)
    files, expect_below = [], {}
    for prof in PROFILES:
        for d in DIRS:
            D = jload(champ_path(d, prof))
            ps = []
            for p in D['plans']:
                lab = f"champion {d} {prof} {S.hm(p['start']['abs'])}"
                ps.append(replay_plan(lab, CHAMP_ROUTE, d, prof, dict(p, flags=D.get('flags')), 'no'))
                expect_below[lab] = annotate(p)[1]['n_below_std']
            f = os.path.join(RD, f'champion_{d}_{prof}.json')
            jdump({'plans': ps}, f, 1)
            files.append((f'champion {d} {prof} (every plan of {rel(champ_path(d, prof))})', f))
    ps = []
    for plan, by in out['plans'].items():
        for prof, blk in by.items():
            it = jload(os.path.join(ROOT, blk['itinerary_file']))
            lab = f"{plan} {prof} {blk['recommended_direction']} {S.hm(it['start']['abs'])}"
            ps.append(replay_plan(lab, PLANS[plan]['route'], blk['recommended_direction'], prof, it,
                                  cfg_tb(plan)[2]))
            expect_below[lab] = blk['plan']['n_below_std']
    f = os.path.join(RD, 'recommended_turnback.json')
    jdump({'plans': ps}, f, 1)
    files.append(('recommended turn-back plans (out/itineraries/profiles/p*_ / community_*)', f))
    for plan in PLANS:                     # every plan of the 18 all-departures files of the turn-back plans
        for prof in PROFILES:
            for d in DIRS:
                D = jload(tb_path(plan, d, prof))
                ps = []
                for p in D['plans']:
                    lab = f"{plan} {d} {prof} {S.hm(p['start']['abs'])}"
                    ps.append(replay_plan(lab, PLANS[plan]['route'], d, prof, dict(p, flags=D.get('flags')),
                                          cfg_tb(plan)[2]))
                    expect_below[lab] = annotate(p)[1]['n_below_std']
                f = os.path.join(RD, f'tb_{plan}_{d}_{prof}.json')
                jdump({'plans': ps}, f, 1)
                files.append((f'{plan} {d} {prof} (every plan of {rel(tb_path(plan, d, prof))})', f))
    ps = []
    for plan, by in out['whatif_haijima']['plans'].items():
        for prof in by:
            it = whatif_one(plan, prof)['itinerary_0508']
            ps.append(replay_plan(f'whatif {plan} {prof} rev 05:08', PLANS[plan]['route'], 'rev', prof, it,
                                  cfg_tb(plan)[2]))
    f = os.path.join(RD, 'whatif_haijima.json')
    jdump({'plans': ps}, f, 1)
    files.append(('what-if 拝島 05:08 plans (expected: only N1 at 拝島, since the checker fixes the window at '
                  '01:15-04:15)' if '拝島' not in W.NIGHT_EXTRA else
                  'what-if 拝島 05:08 plans (拝島 is an overnight-wait extra station of this tree: no N1 expected)', f))
    runs, xcheck_bad = [], []
    for desc, f in files:
        jo = f[:-5] + '_result.json'
        cmd = [PY, '-I', 'tests/verify/claim_replay.py', rel(f), '--json', rel(jo)]
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        res = jload(jo)
        fails = [x for x in res if x['errors']]
        codes = Counter(e.split(':')[0] for x in fails for e in x['errors'])
        for x in res:
            if x['label'] in expect_below and x['info'].get('n_below_ours') != expect_below[x['label']]:
                xcheck_bad.append((x['label'], x['info'].get('n_below_ours'), expect_below[x['label']]))
        runs.append({'what': desc, 'checker': 'tests/verify/claim_replay.py',
                     'transfer_model': "per plan 'file:<profile table>' (claim_replay X1 reads that table)",
                     'command': '.venv/bin/python -I ' + ' '.join(cmd[2:]), 'exit': r.returncode, 'n': len(res),
                     'n_fail': len(fails), 'error_codes': dict(codes),
                     'failures': [{'label': x['label'], 'errors': x['errors']} for x in fails][:20],
                     'tail': r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr[-300:]})
        log(f"replay {desc}: {len(res)} itineraries, {len(fails)} with violations {dict(codes)}")
    # std turn-back itineraries also with the turn-back replay (run here for std only; sweep_tb_replay reads the table
    # from flags.transfers of the file and also accepts --transfers)
    for plan, by in out['plans'].items():
        blk = by['std']
        cmd = [PY, '-I', 'tests/verify/sweep_tb_replay.py', blk['itinerary_file'], '--route', PLANS[plan]['route'],
               '--expect-km', str(PLANS[plan]['ridden10'] / 10)]
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        runs.append({'what': f'{plan} std recommended plan (turn-back replay: R1 T1 T2 W1 W2 K1 P1 O1 L1 X1 N1 Q1)',
                     'checker': 'tests/verify/sweep_tb_replay.py',
                     'transfer_model': 'data/transfer_times.json (fixed in the checker; used for std only)',
                     'command': '.venv/bin/python -I ' + ' '.join(cmd[2:]), 'exit': r.returncode, 'n': 1,
                     'n_fail': int(r.returncode != 0), 'tail': r.stdout.strip().splitlines()[-1] if r.stdout.strip()
                     else r.stderr[-300:]})
        log(f'sweep_tb_replay {plan} std: exit {r.returncode}')
    out['validation']['replay'] = {
        'runs': runs,
        'below_std_crosscheck': 'OK (claim_replay n_below_ours = n_below_std for every replayed plan)'
        if not xcheck_bad else f'MISMATCH {xcheck_bad[:10]}',
        'not_covered': 'tests/verify/sweep_tb_replay.py and tests/verify/check_turnback.py read data/transfer_times.json '
                       'only, so they were run on the std itineraries only; x075 / x050 turn-back itineraries are '
                       'covered by claim_replay (T1 T2 W1 W2 K1 P1 L1(no) X1 N1) with the profile table.'}
    jdump(out, EXPORT, 1)
    write_summary(out)


def main():
    global ARGS
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('step', choices=['champion', 'plans', 'whatif', 'tbdeps', 'export', 'validate', 'all'])
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--no-expect', action='store_true')
    ARGS = ap.parse_args()
    if EXPECTED_SET is None and not ARGS.no_expect:
        raise SystemExit(f'plans_profiles: no expected numbers for the overnight-wait policy {W.NIGHT_EXTRA} '
                         f'(EXPECTED_SETS has {[list(k) for k in EXPECTED_SETS]}); add a set or run with --no-expect')
    log(f"expected numbers: set {EXPECTED_SET['name'] if EXPECTED_SET else None} for the overnight-wait policy "
        f"{W.NIGHT_EXTRA}" + (' (not asserted: --no-expect)' if ARGS.no_expect else ''))
    ST.ARGS = W.ARGS = argparse.Namespace(jobs=ARGS.jobs, limit=0)
    os.makedirs(WORK, exist_ok=True)
    steps = ['champion', 'plans', 'whatif', 'tbdeps', 'export', 'validate'] if ARGS.step == 'all' else [ARGS.step]
    for s in steps:
        t = time.time()
        globals()[f'step_{s}']()
        log(f'[{s}] {time.time() - t:.0f} s')


if __name__ == '__main__':
    main()
