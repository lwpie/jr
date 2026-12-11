#!/usr/bin/env python3
"""Timetable-feasibility sweep WITH turn-back specials (折り返し乗車の特例, 旅客営業規則 第160条の2 / 第160条の4第2項).

Builds on src/sweep.py (candidate routes, evaluation conventions, ladder analysis; imported, not modified) and
src/schedule.py (engine with --turnback / --tb-overlap / --ltdexp; imported, not modified).

Scheduler configurations  <mode>-<overlap>-<ltdexp>   ('off' = the rows of data/parquet/feasibility.parquet)
  a-forbid-no  a-ends-no (HEADLINE)  a-allow-no  grey-ends-no  a-ends-tb  a-allow-tb  grey-allow-tb (widest)

Steps (run with -I from the project root):
  match    S1: engine matcher (schedule.match_turnbacks) for every covered candidate route x direction x
           (mode a|grey, overlap forbid|ends|allow) -> data/parquet/tb_matches.parquet (one row per matched,
           dropped or unsupported instance)
  sweep    S2: feasibility with OPTIONAL turn-backs, same definition / window as src/sweep.py (first departure
           12/31 04:00-16:00 from R[0], any arrival, overnight rule) -> data/parquet/feasibility_tb.parquet,
           one row per (route_id, direction, cfg).  Rules: no matched excursion -> the 'off' row is copied
           (copied=true); the HEADLINE cfg is run for every covered route-direction with a match; every cfg is
           run for every route-direction infeasible under 'off'; otherwise an off-feasible route-direction is
           not run (skipped_monotone=true, feasible=true) unless an identical evaluation exists (cache key =
           riding order + matched excursions (iid, junction index, cut section, kind) + ltdexp mode; eval_key).
           Monotonicity (off-feasible => cfg-feasible, earliest arrival not later, latest feasible first
           departure not earlier) is asserted wherever both were computed.
           Column n_feasible_departures_by_midnight (first departures whose earliest arrival is <= 01/01 24:00)
           is set only on rows computed here and feasible; it is NULL (= not computed, NOT zero) on copied and
           skipped_monotone rows, on uncovered rows and on infeasible rows (documented 2026-12-10).
  ridden   S4: scheduled longest ridden distance at the minimum fare by branch and bound over the COMPLETE
           candidate list of 'variant_turnback.py enumerate' (lower-apex variants derived here), for
           a-forbid-no, a-ends-no, a-allow-no, a-ends-tb, a-allow-tb -> data/work/turnback_sweep/ridden_<cfg>.json
  report   S3: out/turnback_summary.md
  export   S5: out/turnback.json + out/itineraries/turnback/*.json (each validated with
           tests/verify/check_turnback.py)
  all      everything in order
Options: --jobs N (default 8), --limit N (debug: first N route ids per group)
Work files (resumable caches): data/work/turnback_sweep/ (eval/ = one JSON per evaluation key, cand/ = S4
candidate evaluations, enum/ = enumerator outputs, routes/ = candidate route files).
Overnight-wait policy: the all-night set is that of src/sweep.py (night file + this tree's data/night_wait_extra.json,
W.NIGHT_EXTRA); a non-empty policy is part of the eval / cand cache keys (with schedule.NIGHT_TIEBREAK, the version
of the plan tie-break: every exported plan comes from schedule.plan_search), the applied list is recorded as
flags.night_wait_extra in every itinerary and as meta.night_wait_extra in out/turnback.json.  The caches do NOT key
the night file or the transfer table: src/run_chain.py retires them before a rerun.
"""
import argparse, hashlib, json, os, subprocess, sys, time
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))
import schedule as S  # noqa: E402
import sweep as W  # noqa: E402

PQ = os.path.join(ROOT, 'data/parquet')
OUT = os.path.join(ROOT, 'out')
WORK = os.path.join(ROOT, 'data/work/turnback_sweep')
EVAL = os.path.join(WORK, 'eval')
CAND = os.path.join(WORK, 'cand')
ENUM = os.path.join(WORK, 'enum')
CROUTES = os.path.join(WORK, 'routes')
MATCHES = os.path.join(PQ, 'tb_matches.parquet')
FEAS_TB = os.path.join(PQ, 'feasibility_tb.parquet')
SUMMARY = os.path.join(OUT, 'turnback_summary.md')
EXPORT = os.path.join(OUT, 'turnback.json')
ITDIR = os.path.join(OUT, 'itineraries', 'turnback')
CHECKER = os.path.join(ROOT, 'tests/verify/check_turnback.py')
VARIANT = os.path.join(ROOT, 'src/variant_turnback.py')
RULES = S.DEF_TB_RULES
TIMES = os.path.join(WORK, 'times.json')
PY = sys.executable

CFGS = {'a-forbid-no': ('a', 'forbid', 'no'), 'a-ends-no': ('a', 'ends', 'no'), 'a-allow-no': ('a', 'allow', 'no'),
        'grey-ends-no': ('grey', 'ends', 'no'), 'a-ends-tb': ('a', 'ends', 'tb'), 'a-allow-tb': ('a', 'allow', 'tb'),
        'grey-allow-tb': ('grey', 'allow', 'tb')}
HEADLINE = 'a-ends-no'
CFG_DESC = {
    'off': 'no turn-backs (the plain 大回り sweep of src/sweep.py)',
    'a-forbid-no': 'turn-backs of the article wording; an excursion may not touch any station of the route (O0); no limited expresses',
    'a-ends-no': 'HEADLINE: turn-backs of the article wording; an excursion may share stations/segments with the route but not contain its first or last station (O0-O2); no limited expresses',
    'a-allow-no': 'turn-backs of the article wording; no overlap restriction (O0-O3); no limited expresses',
    'grey-ends-no': "as the headline plus the 尾久問題 instances (outside the article wording; only a community-reported oral JR answer); no limited expresses",
    'a-ends-tb': 'as the headline, but a limited express may be used on a hop that touches a turn-back section (the rider buys a 特急券 for that hop)',
    'a-allow-tb': 'no overlap restriction; limited express allowed on hops touching a turn-back section',
    'grey-allow-tb': 'widest: grey instances, no overlap restriction, limited express on turn-back hops'}
RIDDEN_CFGS = ['a-forbid-no', 'a-ends-no', 'a-allow-no', 'a-ends-tb', 'a-allow-tb']
OPT_CFG = {c: f"{m}-{o}-{'noltd' if l == 'no' else 'ltd'}" for c, (m, o, l) in CFGS.items()}
LADDER_CFGS = ['off', 'a-forbid-no', 'a-ends-no', 'a-allow-no', 'grey-ends-no', 'a-ends-tb']
MIDNIGHT = 2880          # 01/01 24:00 in absolute minutes
T_STEP = 30              # S4: threshold step (3.0 km)
T_START_BELOW = 30       # S4: first threshold = headline - 3.0 km
T_MAX_DROP = 150         # S4: give up 15 km below the headline (reported as incomplete)
PODIUM = 3               # S4: distinct feasible values
COMMUNITY = {'route': 'mf001', 'require': ['160-2-1@東京', '160-4-kanda@東京'], 'cfg': 'a-ends-tb',
             'note': "the community's published 1049.6 km ride (2023-24): 北小金-馬橋 champion route, 日暮里⇄東京 "
                     "and 神田⇄東京 turn-backs, 東京 15:15 特急かいじ35号 → 新宿 15:28"}
ARGS = None


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, file=sys.stderr, flush=True)


def rel(p):
    return os.path.relpath(p, ROOT)


def jdump(obj, path, indent=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=indent)
    os.replace(tmp, path)


def jload(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


# a non-empty overnight-wait policy enters the cache keys (an empty one leaves the keys exactly as before), with the
# version of the plan tie-break (schedule.plan_search; the cached plan fields depend on it)
POLICY_KEY = {'night_wait_extra': W.NIGHT_EXTRA, 'night_tiebreak': S.NIGHT_TIEBREAK} if W.NIGHT_EXTRA else {}


def keyhash(obj):
    return hashlib.sha1(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:24]


def record_time(stage, sec):
    t = jload(TIMES) if os.path.exists(TIMES) else {}
    if stage.endswith('_cpu_s'):
        t[stage] = round(sec, 1)
    else:                           # wall seconds of every run of the stage (later runs reuse the caches)
        old = t.get(stage, [])
        t[stage] = (old if isinstance(old, list) else [old]) + [round(sec, 1)]
    jdump(t, TIMES, 1)


_ST = {}


def stations_of(route_file):
    if route_file not in _ST:
        _ST[route_file] = jload(os.path.join(ROOT, route_file))['stations']
    return _ST[route_file]


def off_rows():
    rows = W.load_rows()
    if ARGS is not None and ARGS.limit:
        keep, per = set(), defaultdict(list)
        for r in rows:
            if r['route_id'] not in per[r['group']]:
                per[r['group']].append(r['route_id'])
        for g, ids in per.items():
            keep |= set(ids[:ARGS.limit])
        rows = [r for r in rows if r['route_id'] in keep]
    return rows


def tb_flags(mode, overlap, lx, require=(), disable=()):
    """the 'flags' block schedule.py would write (checker input)"""
    f = dict(W.FLAGS)
    f.update({'allow_ltdexp': lx == 'all', 'turnback': mode, 'tb_overlap': overlap, 'tb_rules': rel(RULES),
              'tb_require': list(require), 'tb_disable': list(disable), 'ltdexp': lx})
    return f


# ============================================================================= S1 match
def step_match():
    import pyarrow as pa, pyarrow.parquet as pq
    t0 = time.time()
    net = W.context()['net']
    rows = off_rows()
    out = []
    for r in rows:
        if not r['covered']:
            continue
        st = stations_of(r['route_file'])
        R = st[::-1] if r['direction'] == 'rev' else list(st)
        for mode in ('a', 'grey'):
            for ov in S.TB_OVERLAP:
                exc, info = S.match_turnbacks(R, net, S.TBConfig(mode, ov))
                base = {'route_id': r['route_id'], 'group': r['group'], 'direction': r['direction'], 'mode': mode,
                        'overlap': ov}
                for e in exc:
                    out.append(dict(base, status='matched', iid=e.iid, iids=e.iids, rule_id=e.rule_id, kind=e.kind,
                                    grade=e.grade, junction=e.junction, junction_idx=e.j, section=e.z,
                                    section_km=e.dz[-1] / 10, overlap_level=e.ovl[-1],
                                    overlap_stations=e.overlap_stations, reason=None))
                for d in info['dropped']:
                    out.append(dict(base, status='dropped', iid=d['iid'], reason=d['reason']))
                for u in info['unsupported']:
                    out.append(dict(base, status='unsupported', iid=u, reason='compound instance (pre_section)'))
    sch = pa.schema([('route_id', pa.string()), ('group', pa.string()), ('direction', pa.string()),
                     ('mode', pa.string()), ('overlap', pa.string()), ('status', pa.string()), ('iid', pa.string()),
                     ('iids', pa.list_(pa.string())), ('rule_id', pa.string()), ('kind', pa.string()),
                     ('grade', pa.string()), ('junction', pa.string()), ('junction_idx', pa.int32()),
                     ('section', pa.list_(pa.string())), ('section_km', pa.float32()),
                     ('overlap_level', pa.int32()), ('overlap_stations', pa.list_(pa.string())),
                     ('reason', pa.string())])
    pq.write_table(pa.Table.from_pylist([{k: x.get(k) for k in sch.names} for x in out], schema=sch), MATCHES)
    nm = sum(1 for x in out if x['status'] == 'matched')
    log(f'match: {len(out)} rows ({nm} matched excursions) -> {rel(MATCHES)} ({time.time() - t0:.1f} s)')
    record_time('match', time.time() - t0)


def load_matches():
    """(route_id, direction, mode, overlap) -> [matched row]"""
    import pyarrow.parquet as pq
    d = defaultdict(list)
    for x in pq.read_table(MATCHES).to_pylist():
        if x['status'] == 'matched':
            d[(x['route_id'], x['direction'], x['mode'], x['overlap'])].append(x)
    return d


# ============================================================================= S2 sweep
def plan_tb_fields(it):
    tbs = it.get('turnbacks') or []
    return {'rep_turnbacks': [f"{t['iid']}@{t['apex']}" for t in tbs],
            'rep_turnback_levels': [t['overlap_level'] for t in tbs],
            'rep_ridden10': int(round(it['ridden_km'] * 10)) if 'ridden_km' in it else int(round(it['total_km'] * 10)),
            'max_overlap_level': it.get('max_overlap_level', 0), 'ltdexp_legs': it.get('ltdexp_legs', 0),
            'rep_ltdexp_trains': [f"{l['train']} {l['from']}→{l['to']} {l['dep']}" for l in it['legs'] if l.get('ltdexp')]}


def evaluate_tb(task):
    """one route-direction under one effective tb configuration (cached by key)"""
    key, path, rid, rev, mode, ov, lx = task[:7]
    disable = task[7] if len(task) > 7 else []
    cf = os.path.join(EVAL, key + '.json')
    if os.path.exists(cf):
        return jload(cf)
    C = W.context()
    P = C['P']
    st = stations_of(path)
    res = {'key': key, 'route_id': rid, 'direction': 'rev' if rev else 'fwd', 'mode': mode, 'overlap': ov, 'ltdexp': lx,
           'disable': disable}
    t0 = time.time()
    try:
        rt = S.Route(st, C['net'], rid, rev, tb=S.TBConfig(mode, ov, disable=disable))
        H = S.Hops(rt, C['ds'], lx)
        n_st, n_ok, pairs, pareto = S.profile(H, P, W.T_FROM, W.T_UNTIL, jobs=1)
        res['n_departures_tried'] = n_st
        res['feasible'] = bool(pairs)
        res['n_feasible_departures'] = len(pairs)
        res['pairs'] = [list(p) for p in pairs]
        if pairs:
            res['earliest_dep'] = min(d for d, _ in pairs)
            res['latest_dep'] = max(d for d, _ in pairs)
            res['earliest_arr'] = min(a for _, a in pairs)
            res['latest_arr'] = max(a for _, a in pairs)
            res['best_duration_min'] = min(a - d for d, a in pairs)
            res['n_feasible_departures_by_midnight'] = sum(1 for _, a in pairs if a <= MIDNIGHT)
            res['arrives_after_midnight'] = res['earliest_arr'] > MIDNIGHT
            d, a = min(pairs, key=lambda x: (x[1], -x[0]))
            it = S.build_itinerary(H, P, S.plan_search(H, P, d, latest_board=d))   # tie-break (rule 5)
            assert it['feasible'] and it['end']['abs'] == a
            res['rep_dep'], res['rep_arr'] = d, a
            res['overnight_where'] = it['overnight']['where'] if it.get('overnight') else None
            res['n_transfers'] = it['n_transfers']
            res['allnight_special_legs'] = sum(1 for l in it['legs'] if l['train_id'].startswith(('Official.X.', 'AllNight.')))
            res.update(plan_tb_fields(it))
        else:
            ex = S.explain(H, P, W.T_FROM, latest_board=W.T_UNTIL)
            res['explain_furthest'] = ex['furthest_station']
            res['explain_furthest_index'] = ex['furthest_index']
            res['explain_furthest_off_route'] = ex.get('furthest_off_route')
            res['explain_time'] = ex.get('earliest_arrival')
            res['explain_reason'] = '; '.join(ex['diagnosis']) or None
            res['explain_no_train_segments'] = len(ex['segments_without_any_usable_train'])
            res['explain_no_train_list'] = ex['segments_without_any_usable_train']
    except Exception as e:      # noqa: BLE001 -- recorded, reported
        res['error'] = f'{type(e).__name__}: {e}'
    res['sec'] = round(time.time() - t0, 2)
    jdump(res, cf)
    return res


def run_pool(fn, tasks, label):
    import multiprocessing as mp
    W.context()
    out, t0 = [], time.time()
    if not tasks:
        return out
    with mp.get_context('fork').Pool(ARGS.jobs) as pool:
        for k, r in enumerate(pool.imap_unordered(fn, tasks, chunksize=1), 1):
            out.append(r)
            if k % 100 == 0 or k == len(tasks):
                log(f'  {label}: {k}/{len(tasks)} ({time.time() - t0:.0f} s)')
    return out


def tb_schema():
    import pyarrow as pa
    base = W.schema()
    extra = [('cfg', pa.string()), ('mode', pa.string()), ('overlap', pa.string()), ('ltdexp', pa.string()),
             ('matched_iids', pa.list_(pa.string())), ('n_matched', pa.int32()), ('copied', pa.bool_()),
             ('skipped_monotone', pa.bool_()), ('eval_key', pa.string()), ('off_feasible', pa.bool_()),
             ('rep_turnbacks', pa.list_(pa.string())), ('rep_turnback_levels', pa.list_(pa.int32())),
             ('essential_turnbacks', pa.list_(pa.string())),
             ('rep_ridden10', pa.int32()), ('max_overlap_level', pa.int32()), ('ltdexp_legs', pa.int32()),
             # n_feasible_departures_by_midnight: NULL = not computed (copied / skipped_monotone / uncovered rows)
             # or infeasible; never 0 for "none by midnight" on those rows
             ('rep_ltdexp_trains', pa.list_(pa.string())), ('n_feasible_departures_by_midnight', pa.int32()),
             ('arrives_after_midnight', pa.bool_()), ('explain_furthest_off_route', pa.bool_()),
             ('explain_no_train_list', pa.list_(pa.string()))]
    return pa.schema(list(base) + [pa.field(n, t) for n, t in extra])


STAT_KEYS = ('feasible', 'n_departures_tried', 'n_feasible_departures', 'earliest_dep', 'latest_dep', 'earliest_arr',
             'latest_arr', 'best_duration_min', 'rep_dep', 'rep_arr', 'overnight_where', 'n_transfers',
             'allnight_special_legs', 'explain_furthest', 'explain_furthest_index', 'explain_time', 'explain_reason',
             'explain_no_train_segments', 'error', 'sec', 'rep_turnbacks', 'rep_turnback_levels', 'rep_ridden10',
             'max_overlap_level', 'ltdexp_legs', 'rep_ltdexp_trains', 'n_feasible_departures_by_midnight',
             'arrives_after_midnight', 'explain_furthest_off_route', 'explain_no_train_list')
BASE_KEYS = ('route_id', 'group', 'a', 'b', 'total10', 'fare_ticket', 'direction', 'levels', 'route_file',
             'n_stations', 'covered', 'uncovered')


def eval_key(R, matched, lx):
    exc = sorted((m['iid'], m['junction_idx'], list(m['section']), m['kind']) for m in matched)
    return keyhash({'R': R, 'exc': exc, 'ltdexp': lx, **POLICY_KEY})


def step_sweep():
    import pyarrow as pa, pyarrow.parquet as pq
    t0 = time.time()
    os.makedirs(EVAL, exist_ok=True)
    rows0 = off_rows()
    M = load_matches()
    plan = []          # (off row, cfg, kind, key, task)
    need = {}          # key -> task
    for r in rows0:
        rev = r['direction'] == 'rev'
        st = stations_of(r['route_file']) if r['covered'] else None
        R = (st[::-1] if rev else list(st)) if st else None
        for cfg, (mode, ov, lx) in CFGS.items():
            if not r['covered']:
                plan.append((r, cfg, 'uncovered', None, []))
                continue
            m = M.get((r['route_id'], r['direction'], mode, ov), [])
            if not m:
                plan.append((r, cfg, 'copied', None, m))
                continue
            k = eval_key(R, m, lx)
            if cfg == HEADLINE or not r['feasible']:
                need.setdefault(k, (k, os.path.join(ROOT, r['route_file']), r['route_id'], rev, mode, ov, lx))
                plan.append((r, cfg, 'run', k, m))
            else:
                plan.append((r, cfg, 'maybe', k, m))
    todo = [t for k, t in need.items() if not os.path.exists(os.path.join(EVAL, k + '.json'))]
    log(f'sweep: {len(plan)} rows, {len(need)} distinct evaluations needed ({len(todo)} not cached)')
    run_pool(evaluate_tb, todo, 'tb sweep')
    res = {k: jload(os.path.join(EVAL, k + '.json')) for k in need}
    out, viol = [], []
    for r, cfg, kind, k, m in plan:
        mode, ov, lx = CFGS[cfg]
        row = {x: r.get(x) for x in BASE_KEYS}
        row.update(cfg=cfg, mode=mode, overlap=ov, ltdexp=lx, matched_iids=[x['iid'] for x in m], n_matched=len(m),
                   copied=False, skipped_monotone=False, eval_key=k, off_feasible=r.get('feasible'))
        if kind in ('uncovered', 'copied'):
            for x in STAT_KEYS:
                row[x] = r.get(x)
            row['copied'] = kind == 'copied'
            if r.get('feasible'):
                row.update(rep_turnbacks=[], rep_turnback_levels=[], rep_ridden10=r['total10'], max_overlap_level=0,
                           ltdexp_legs=0, rep_ltdexp_trains=[], arrives_after_midnight=r['earliest_arr'] > MIDNIGHT)
        elif kind == 'maybe' and k not in res:
            row['skipped_monotone'] = True
            row['feasible'] = True
        else:
            e = res[k]
            for x in STAT_KEYS:
                row[x] = e.get(x)
            if r.get('feasible'):               # monotonicity: off-feasible must stay feasible, never worse
                bad = []
                if e.get('error'):
                    bad.append(f"error {e['error']}")
                elif not e.get('feasible'):
                    bad.append('infeasible with turn-backs')
                else:
                    if e['earliest_arr'] > r['earliest_arr']:
                        bad.append(f"earliest arrival {S.fmt(e['earliest_arr'])} later than off {S.fmt(r['earliest_arr'])}")
                    if e['latest_dep'] < r['latest_dep']:
                        bad.append(f"latest feasible departure {S.fmt(e['latest_dep'])} earlier than off {S.fmt(r['latest_dep'])}")
                if bad:
                    viol.append({'route_id': r['route_id'], 'direction': r['direction'], 'cfg': cfg, 'key': k,
                                 'problems': bad})
        out.append(row)
    essential_pass(out, M)
    if viol:
        jdump(viol, os.path.join(WORK, 'monotonicity_violations.json'), 1)
        for v in viol[:20]:
            log('MONOTONICITY VIOLATION', v)
        raise SystemExit(f'{len(viol)} monotonicity violations (engine bug?) -> data/work/turnback_sweep/'
                         'monotonicity_violations.json; stopping')
    sch = tb_schema()
    order = {'mf': 0, 'ld': 1, 'pp': 2, 'lx': 3}
    cord = {c: i for i, c in enumerate(CFGS)}
    out.sort(key=lambda r: (order[r['group']], -r['total10'], r['route_id'], r['direction'], cord[r['cfg']]))
    pq.write_table(pa.Table.from_pylist([{k: r.get(k) for k in sch.names} for r in out], schema=sch), FEAS_TB)
    n_err = sum(1 for r in out if r.get('error'))
    log(f'sweep: {len(out)} rows -> {rel(FEAS_TB)}; errors {n_err}; monotonicity checked on '
        f"{sum(1 for r in out if r['off_feasible'] and r['eval_key'] in res and not r['copied'])} rows, 0 violations "
        f'({time.time() - t0:.0f} s)')
    cpu = sum(e.get('sec', 0) for e in res.values())
    record_time('sweep', time.time() - t0)
    record_time('sweep_eval_cpu_s', cpu)


def essential_pass(out, M):
    """for every route-direction that is feasible only thanks to turn-backs (computed rows): which excursion of the
    representative plan is indispensable?  Re-run with that excursion (all its alias instances) disabled; it is
    essential iff the route-direction then becomes infeasible.  Sets essential_turnbacks (iid@apex of the plan)."""
    tasks, need = {}, []
    for row in out:
        if not (row.get('feasible') and not row['off_feasible'] and row['eval_key'] and not row['skipped_monotone']
                and row.get('rep_turnbacks')):
            continue
        m = M[(row['route_id'], row['direction'], row['mode'], row['overlap'])]
        st = stations_of(row['route_file'])
        rev = row['direction'] == 'rev'
        R = st[::-1] if rev else list(st)
        row['_ess'] = []
        for t in row['rep_turnbacks']:
            iid = t.split('@')[0]
            e = next(x for x in m if iid in x['iids'])
            m2 = [x for x in m if x is not e]
            if not m2:
                row['_ess'].append((t, None))
                continue
            k = eval_key(R, m2, row['ltdexp'])
            row['_ess'].append((t, k))
            if k not in tasks:
                tasks[k] = (k, os.path.join(ROOT, row['route_file']), row['route_id'], rev, row['mode'],
                            row['overlap'], row['ltdexp'], sorted(e['iids']))
    todo = [t for k, t in tasks.items() if not os.path.exists(os.path.join(EVAL, k + '.json'))]
    log(f'essential: {len(tasks)} disabled-excursion evaluations ({len(todo)} not cached)')
    run_pool(evaluate_tb, todo, 'essential')
    for row in out:
        ess = row.pop('_ess', None)
        if ess is None:
            continue
        row['essential_turnbacks'] = [t for t, k in ess
                                      if k is None or not jload(os.path.join(EVAL, k + '.json')).get('feasible')]


def load_tb_rows():
    import pyarrow.parquet as pq
    return pq.read_table(FEAS_TB).to_pylist()


# ============================================================================= S4 ridden
def enum_file(ocfg, T):
    return os.path.join(ENUM, f'enum_{ocfg}_{T / 10:.1f}.json')


def run_enumerate(ocfg, T):
    f = enum_file(ocfg, T)
    cmd = [PY, '-I', rel(VARIANT), 'enumerate', '--cfg', ocfg, '--min-ridden', f'{T / 10:.1f}', '--out', rel(f),
           '--threads', str(ARGS.jobs)]
    if not os.path.exists(f):
        os.makedirs(ENUM, exist_ok=True)
        t0 = time.time()
        log('  ' + ' '.join(cmd))
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f'enumerate failed: {r.stderr[-2000:]}')
        log(f'  enumerate {ocfg} T={T / 10:.1f}: {time.time() - t0:.0f} s')
    d = jload(f)
    return d, ' '.join(cmd)


def sec_km10(net, sec):
    out = [0]
    for a, b in zip(sec, sec[1:]):
        out.append(out[-1] + net.adj[a][b])
    return out


def expand_candidates(net, enum, T):
    """enumerator entries -> candidates incl. every lower apex of every claimed section (value >= T), deduplicated"""
    import itertools
    cands = {}
    for e in enum['triples']:
        opts = []
        for t in e['turnbacks']:
            sec = t['section']
            assert sec[-1] == t['apex'] and sec[0] == t['junction'], t
            if 'pre_section' in t:
                raise RuntimeError(f'compound instance {t["iid"]} in a candidate (not supported by the scheduler)')
            cum = sec_km10(net, sec)
            assert 2 * cum[-1] == t['extra10'], (t, cum)
            opts.append([(t['iid'], t['junction'], sec[1], sec[m], 2 * cum[m], t['iids'], t['kind']) for m in range(1, len(sec))])
        for combo in itertools.product(*opts):
            val = e['route10'] + sum(c[4] for c in combo)
            if val < T:
                continue
            ck = (tuple(e['stations']), frozenset((c[1], c[2], c[3]) for c in combo))
            if ck in cands:
                continue
            cands[ck] = {'a': e['a'], 'b': e['b'], 'stations': e['stations'], 'route10': e['route10'],
                         'ridden10': val, 'derived': any(c[3] != t['apex'] for c, t in zip(combo, e['turnbacks'])),
                         'S': sorted([{'iid': c[0], 'junction': c[1], 'apex': c[3], 'extra10': c[4], 'iids': c[5],
                                       'kind': c[6]} for c in combo], key=lambda x: x['iid'])}
    out = list(cands.values())
    for c in out:
        c['require'] = [f"{x['iid']}@{x['apex']}" for x in c['S']]
        c['id'] = keyhash({'st': c['stations'], 'req': c['require']})[:16]
    out.sort(key=lambda c: (-c['ridden10'], -c['route10'], c['a'], c['b'], c['stations'], c['require']))
    return out


_RIDX = None


def route_index():
    """station tuple -> (route_id, route_file, same orientation?) over every swept route"""
    global _RIDX
    if _RIDX is None:
        _RIDX = {}
        for r in W.load_rows():
            st = tuple(stations_of(r['route_file']))
            _RIDX.setdefault(st, (r['route_id'], r['route_file'], True))
            _RIDX.setdefault(st[::-1], (r['route_id'], r['route_file'], False))
    return _RIDX


def cand_route_file(c, net):
    """route file (enumerator orientation a -> b) for a candidate; reuses an identical swept route id"""
    st = tuple(c['stations'])
    same = route_index().get(st)
    h = keyhash(list(st))[:8]
    rid = f"tbr_{c['a']}_{c['b']}_{h}"
    p = os.path.join(CROUTES, rid + '.json')
    if not os.path.exists(p):
        (sids, idx, seg, deg), junction_legs, verify_route = W.route_tools()
        ii = [idx[s] for s in st]
        L = verify_route(ii, seg)
        assert L == c['route10'], (rid, L, c['route10'])
        jdump({'id': rid, 'a': c['a'], 'b': c['b'], 'total10': L, 'stations': list(st),
               'junction_legs': junction_legs(ii, seg, deg, sids), 'n_stations': len(st),
               'same_as': ({'route_id': same[0], 'route_file': same[1], 'same_orientation': same[2]} if same else None)},
              p, 1)
    return p, rid, (same[0] if same else None), (same[2] if same else None)


def disable_list(R, net, mode, ov, require):
    exc, _ = S.match_turnbacks(R, net, S.TBConfig(mode, ov))
    want = {x.split('@')[0] for x in require}
    dis = []
    for e in exc:
        if not (want & set(e.iids)):
            dis += e.iids
    return sorted(set(dis))


def excursion_hops(H, rt):
    """per required excursion: number of usable hops entering / leaving it"""
    out = {}
    for e in rt.exc:
        if not e.required:
            continue
        n_in = n_out = 0
        for h in range(H.n):
            fe, te = rt.pexc[H.frm[h]], rt.pexc[H.to[h]]
            fk, tk = rt.pkind[H.frm[h]], rt.pkind[H.to[h]]
            if tk in (S.PK_OUT, S.PK_BACK) and te == e.idx and not (fk in (S.PK_OUT, S.PK_BACK) and fe == e.idx):
                n_in += 1
            if fk in (S.PK_OUT, S.PK_BACK) and fe == e.idx and not (tk in (S.PK_OUT, S.PK_BACK) and te == e.idx):
                n_out += 1
        d = {'kind': e.kind, 'junction': e.junction, 'hops_in': n_in, 'hops_out': n_out}
        if e.kind == 'pass':
            pin = set(p for p in e.O['P'][1:])
            sec = set(p for c in e.copies for p in e.O[c][1:] + e.B[c][1:])
            n_pin = sum(1 for h in range(H.n) if H.to[h] in pin and H.frm[h] not in sec)
            n_pout = sum(1 for h in range(H.n) if H.frm[h] in sec and H.to[h] not in sec and H.to[h] != e.J2
                         and not (rt.pkind[H.to[h]] == S.PK_MAIN and rt.pidx[H.to[h]] <= e.j))
            d.update(hops_in_passing_junction=n_pin, hops_out_passing_junction=n_pout)
        out[e.iid] = d
    return out


def eval_cand(task):
    """one S4 candidate direction (cached by effective key)"""
    key, path, rid, rev, mode, ov, lx, require, disable = task
    cf = os.path.join(CAND, key + '.json')
    if os.path.exists(cf):
        return jload(cf)
    C = W.context()
    P = C['P']
    st = stations_of(path)
    res = {'key': key, 'route_file': rel(path), 'direction': 'rev' if rev else 'fwd', 'mode': mode, 'overlap': ov,
           'ltdexp': lx, 'require': require, 'disable': disable}
    t0 = time.time()
    try:
        rt = S.Route(st, C['net'], rid, rev, tb=S.TBConfig(mode, ov, require=require, disable=disable))
        H = S.Hops(rt, C['ds'], lx)
        n_st, n_ok, pairs, pareto = S.profile(H, P, W.T_FROM, W.T_UNTIL, jobs=1)
        res.update(n_departures_tried=n_st, feasible=bool(pairs), n_feasible_departures=len(pairs),
                   pairs=[list(p) for p in pairs])
        if pairs:
            res['earliest_dep'] = min(d for d, _ in pairs)
            res['latest_dep'] = max(d for d, _ in pairs)
            res['earliest_arr'] = min(a for _, a in pairs)
            res['n_by_midnight'] = sum(1 for _, a in pairs if a <= MIDNIGHT)
            d, a = min(pairs, key=lambda x: (x[1], -x[0]))
            it = S.build_itinerary(H, P, S.plan_search(H, P, d, latest_board=d))   # tie-break (rule 5)
            assert it['feasible'] and it['end']['abs'] == a
            res['rep_dep'], res['rep_arr'] = d, a
            res['ridden10'] = int(round(it['ridden_km'] * 10))
            res['turnbacks'] = [f"{t['iid']}@{t['apex']}" for t in it['turnbacks']]
            res['max_overlap_level'] = it['max_overlap_level']
            res['ltdexp_legs'] = [{'train': l['train'], 'type': l['type'], 'from': l['from'], 'to': l['to'],
                                   'dep': l['dep'], 'arr': l['arr']} for l in it['legs'] if l.get('ltdexp')]
            res['overnight_where'] = it['overnight']['where'] if it.get('overnight') else None
        else:
            ex = S.explain(H, P, W.T_FROM, latest_board=W.T_UNTIL)
            res['explain'] = {k: ex.get(k) for k in ('furthest_station', 'furthest_index', 'furthest_off_route',
                                                     'n_route_stations', 'earliest_arrival', 'diagnosis',
                                                     'segments_without_any_usable_train',
                                                     'trains_passing_furthest_without_stop_after_arrival')}
            res['excursion_hops'] = excursion_hops(H, rt)
    except Exception as e:      # noqa: BLE001
        res['error'] = f'{type(e).__name__}: {e}'
    res['sec'] = round(time.time() - t0, 2)
    jdump(res, cf)
    return res


def refute_reason(d):
    if d.get('error'):
        return f"{d['direction']}: not schedulable ({d['error']})"
    ex = d['explain']
    parts = []
    for iid, h in (d.get('excursion_hops') or {}).items():
        if h['hops_in'] == 0 or h['hops_out'] == 0:
            parts.append(f"no usable train {'enters' if h['hops_in'] == 0 else 'leaves'} the {iid} section "
                         f"(in {h['hops_in']}, out {h['hops_out']} hops)")
        elif h['kind'] == 'pass' and h['hops_in_passing_junction'] == 0 and h['hops_out_passing_junction'] == 0:
            parts.append(f"no usable train runs through {h['junction']} without stopping into or out of the {iid} "
                         f"section (第160条の4: the entering or the leaving train must pass {h['junction']}; trains "
                         f"usable here: {'no limited expresses' if d.get('ltdexp') == 'no' else 'limited expresses allowed on turn-back hops'})")
    gaps = ex.get('segments_without_any_usable_train') or []
    if gaps:
        parts.append('route segments without any usable train: ' + ', '.join(gaps[:6]))
    parts += ex.get('diagnosis') or []
    where = (f"furthest {ex['furthest_station']} (route index {ex['furthest_index']}/{ex['n_route_stations'] - 1}"
             f"{', inside a section' if ex.get('furthest_off_route') else ''}) at {ex.get('earliest_arrival') or '-'}")
    return f"{d['direction']}: {where}; " + ('; '.join(dict.fromkeys(parts)) or 'cannot finish in time')


def cand_tasks(c, cfg, net):
    mode, ov, lx = CFGS[cfg]
    path, rid, same, _ = cand_route_file(c, net)
    tasks = []
    for rev in (False, True):
        st = stations_of(path)
        R = st[::-1] if rev else list(st)
        dis = disable_list(R, net, mode, ov, c['require'])
        try:
            rt = S.Route(st, net, rid, rev, tb=S.TBConfig(mode, ov, require=c['require'], disable=dis))
            eff = [(e.iid, e.j, e.z, e.kind, e.required) for e in rt.exc]
        except ValueError as e:
            eff = ['error', str(e)]
        key = keyhash({'R': R, 'eff': eff, 'ltdexp': lx, **POLICY_KEY})
        tasks.append((key, path, rid, rev, mode, ov, lx, c['require'], dis))
    return tasks


def cand_result(c, tasks):
    dirs = {}
    for t in tasks:
        d = jload(os.path.join(CAND, t[0] + '.json'))
        dirs[d['direction']] = d
    feas = [k for k, d in dirs.items() if d.get('feasible')]
    out = {'id': c['id'], 'a': c['a'], 'b': c['b'], 'ridden10': c['ridden10'], 'route10': c['route10'],
           'require': c['require'], 'derived_apex': c['derived'], 'route_file': dirs['fwd']['route_file'],
           'feasible': bool(feas), 'feasible_dirs': feas,
           'by_midnight': any(dirs[k].get('n_by_midnight') for k in feas),
           'dirs': {}}
    for k, d in dirs.items():
        if d.get('feasible'):
            if d['ridden10'] != c['ridden10'] or sorted(d['turnbacks']) != sorted(c['require']):
                raise SystemExit(f"S4 check failed: {c['id']} {k} scheduled ridden {d['ridden10']} / {d['turnbacks']} "
                                 f"!= candidate {c['ridden10']} / {c['require']}")
            out['dirs'][k] = {'feasible': True, 'n_feasible_departures': d['n_feasible_departures'],
                              'n_by_midnight': d['n_by_midnight'], 'earliest_dep': S.fmt(d['earliest_dep']),
                              'latest_dep': S.fmt(d['latest_dep']), 'earliest_arr': S.fmt(d['earliest_arr']),
                              'earliest_arr_abs': d['earliest_arr'], 'ridden10_scheduled': d['ridden10'],
                              'max_overlap_level': d['max_overlap_level'], 'ltdexp_legs': d['ltdexp_legs'],
                              'overnight': d['overnight_where']}
        else:
            out['dirs'][k] = {'feasible': False, 'reason': refute_reason(d)}
    if not feas:
        out['reason'] = ' | '.join(out['dirs'][k]['reason'] for k in ('fwd', 'rev'))
    return out


def ridden_cfg(cfg, net, head10):
    ocfg = OPT_CFG[cfg]
    T = head10 - T_START_BELOW
    done = {}               # candidate id -> result
    enums = []
    state = None
    while True:
        enum, cmd = run_enumerate(ocfg, T)
        enums.append({'threshold_km': T / 10, 'complete': enum['complete'], 'count': enum['count'],
                      'covered_km': enum['covered10'] / 10, 'command': cmd, 'file': rel(enum_file(ocfg, T))})
        if not enum['complete']:
            raise SystemExit(f'enumerator incomplete for {ocfg} at {T / 10}')
        cands = expand_candidates(net, enum, T)
        log(f'ridden {cfg}: T = {T / 10:.1f} km, {enum["count"]} enumerated triples -> {len(cands)} candidates '
            f'(incl. lower apexes)')
        i = 0
        while True:
            # proven prefix: all candidates before the first unevaluated one
            j = 0
            while j < len(cands) and cands[j]['id'] in done:
                j += 1
            pre = [done[c['id']] for c in cands[:j]]
            fv = sorted({x['ridden10'] for x in pre if x['feasible']}, reverse=True)
            mid = [x for x in pre if x['feasible'] and x['by_midnight']]
            need_v = fv[PODIUM - 1] if len(fv) >= PODIUM else None
            if need_v is not None and mid:
                need_v = min(need_v, mid[0]['ridden10'])
                if j == len(cands) or cands[j]['ridden10'] < need_v:
                    state = 'done'
                    break
            if j == len(cands):
                state = 'exhausted'
                break
            batch = [c for c in cands[j:] if c['id'] not in done][:max(4, ARGS.jobs)]
            tasks = {c['id']: cand_tasks(c, cfg, net) for c in batch}
            todo = [t for ts in tasks.values() for t in ts if not os.path.exists(os.path.join(CAND, t[0] + '.json'))]
            run_pool(eval_cand, todo, f'ridden {cfg}') if len(todo) > 1 else [eval_cand(t) for t in todo]
            for c in batch:
                done[c['id']] = cand_result(c, tasks[c['id']])
                x = done[c['id']]
                log(f"  {cfg} {x['ridden10'] / 10:.1f} {x['a']}-{x['b']} {','.join(x['require'])}: "
                    f"{'FEASIBLE ' + ','.join(x['feasible_dirs']) if x['feasible'] else 'refuted'}")
            i += 1
        if state == 'done':
            break
        if T - T_STEP < head10 - T_MAX_DROP:
            log(f'ridden {cfg}: giving up at T = {T / 10}')
            break
        T -= T_STEP
    # results over the final complete candidate list
    ordered = [done[c['id']] for c in cands if c['id'] in done]
    j = 0
    while j < len(cands) and cands[j]['id'] in done:
        j += 1
    proven = [done[c['id']] for c in cands[:j]]
    feas = [x for x in proven if x['feasible']]
    vstar = feas[0]['ridden10'] if feas else None
    mid = [x for x in proven if x['feasible'] and x['by_midnight']]
    vmid = mid[0]['ridden10'] if mid else None
    fvals = sorted({x['ridden10'] for x in feas}, reverse=True)[:PODIUM]
    podium = [{'ridden_km': v / 10, 'candidates': [x for x in feas if x['ridden10'] == v],
               'n_evaluated_at_value': sum(1 for x in proven if x['ridden10'] == v)} for v in fvals]
    refuted_above = [x for x in proven if not x['feasible'] and vstar is not None and x['ridden10'] > vstar]
    # best candidate: at v*, prefer a by-midnight plan, then the earliest arrival
    best = None
    if vstar is not None:
        tops = [x for x in feas if x['ridden10'] == vstar]
        best = min(tops, key=lambda x: (not x['by_midnight'],
                                        min(d['earliest_arr_abs'] for d in x['dirs'].values() if d['feasible'])))
    best_mid = None
    if vmid is not None:
        tops = [x for x in mid if x['ridden10'] == vmid]
        best_mid = min(tops, key=lambda x: min(d['earliest_arr_abs'] for d in x['dirs'].values() if d['feasible']))
    return {'cfg': cfg, 'optimiser_cfg': ocfg, 'optimiser_headline_km': head10 / 10, 'state': state,
            'optimum_km': vstar / 10 if vstar else None,
            'optimum_by_midnight_km': vmid / 10 if vmid else None,
            'proof': {'final_threshold_km': T / 10, 'enumerations': enums,
                      'enumerator_complete': all(e['complete'] for e in enums),
                      'n_candidates_listed': len(cands),
                      'n_candidates_ge_optimum': sum(1 for c in cands if vstar is not None and c['ridden10'] >= vstar),
                      'n_candidates_gt_optimum': sum(1 for c in cands if vstar is not None and c['ridden10'] > vstar),
                      'n_refuted_above_optimum': len(refuted_above),
                      'n_evaluated': len(ordered), 'n_evaluated_feasible': sum(1 for x in ordered if x['feasible']),
                      'all_above_optimum_refuted': vstar is not None and len(refuted_above) == sum(
                          1 for c in cands if c['ridden10'] > vstar),
                      'n_candidates_gt_optimum_by_midnight': sum(1 for c in cands if vmid is not None and c['ridden10'] > vmid),
                      'ridden_check': 'scheduled ridden_km of every feasible candidate plan equals its ridden10 '
                                      '(asserted)'},
            'optimal': [x for x in feas if x['ridden10'] == vstar],
            'best': best, 'best_by_midnight': best_mid, 'podium': podium,
            'refuted': [x for x in ordered if not x['feasible']],
            'evaluated': ordered}


def full_departures(path, rid, rev, cfg, require, disable):
    C = W.context()
    mode, ov, lx = CFGS[cfg]
    st = stations_of(path)
    rt = S.Route(st, C['net'], rid, rev, tb=S.TBConfig(mode, ov, require=require, disable=disable))
    H = S.Hops(rt, C['ds'], lx)
    return S.departures(H, C['P'], W.T_FROM, W.T_UNTIL, ARGS.jobs), H


def dep_summary(D):
    plans = D['plans']
    return {'direction': 'rev' if D['direction'] == 'reverse' else 'fwd', 'from': D['from'], 'to': D['to'],
            'n_departures_tried': D['n_boarding_departures_tried'], 'n_feasible_departures': D['n_plans'],
            'n_arriving_by_midnight': sum(1 for p in plans if p['end']['abs'] <= MIDNIGHT),
            'departures': [dict(W.summary_view(p), arrives_after_midnight=p['end']['abs'] > MIDNIGHT,
                                pareto=p['pareto'], ridden_km=p.get('ridden_km'),
                                ltdexp=[f"{l['train']} {l['from']}→{l['to']} {l['dep'][6:]}" for l in p['legs']
                                        if l.get('ltdexp')]) for p in plans],
            'pareto': D['pareto'], 'recommended_dep_abs': D['recommended_dep_abs']}


def best_run(cand, cfg, net, label):
    """full departures for every feasible direction of a candidate; recommended direction/plan"""
    mode, ov, lx = CFGS[cfg]
    path = os.path.join(ROOT, cand['route_file'])
    rid = os.path.basename(path)[:-5]
    out = {'label': label, 'cfg': cfg, 'candidate': {k: cand[k] for k in ('id', 'a', 'b', 'ridden10', 'route10',
                                                                         'require', 'route_file')},
           'directions': {}}
    best = None
    for k in cand['feasible_dirs']:
        rev = k == 'rev'
        st = stations_of(path)
        R = st[::-1] if rev else list(st)
        dis = disable_list(R, net, mode, ov, cand['require'])
        D, H = full_departures(path, rid, rev, cfg, cand['require'], dis)
        rec = next(p for p in D['plans'] if p['start']['abs'] == D['recommended_dep_abs'])
        out['directions'][k] = dep_summary(D)
        out['directions'][k]['disable'] = dis
        rk = (rec['end']['abs'] <= MIDNIGHT, S.rank_key(rec))
        if best is None or rk > best[0]:
            best = (rk, k, rec, dis)
    _, k, rec, dis = best
    out['recommended_direction'] = k
    out['recommended_plan'] = rec
    out['flags'] = tb_flags(mode, ov, lx, cand['require'], dis)
    if POLICY_KEY:
        out['night_tiebreak'] = POLICY_KEY['night_tiebreak']
    return out


def step_ridden():
    t0 = time.time()
    net = W.context()['net']
    vt = jload(os.path.join(OUT, 'variant_turnback.json'))
    os.makedirs(CAND, exist_ok=True)
    for cfg in RIDDEN_CFGS:
        t1 = time.time()
        f = os.path.join(WORK, f'ridden_{cfg}.json')
        head10 = vt['minfare'][OPT_CFG[cfg]]['best']['ridden10']
        res = ridden_cfg(cfg, net, head10)
        if res['best'] is not None and cfg in ('a-ends-no', 'a-ends-tb'):
            log(f'ridden {cfg}: full departures run of the best candidate')
            res['best_run'] = best_run(res['best'], cfg, net, f'{cfg} optimum')
            if res['best_by_midnight'] is not None and res['best_by_midnight']['id'] != res['best']['id']:
                res['best_by_midnight_run'] = best_run(res['best_by_midnight'], cfg, net, f'{cfg} optimum by midnight')
        res['seconds'] = round(time.time() - t1, 1)
        jdump(res, f, 1)
        log(f"ridden {cfg}: optimum {res['optimum_km']} km (by midnight {res['optimum_by_midnight_km']}), "
            f"{res['proof']['n_evaluated']} evaluated, {res['seconds']} s")
    # community route under a-ends-tb
    cfg = COMMUNITY['cfg']
    champ = jload(os.path.join(OUT, 'routes', COMMUNITY['route'] + '.json'))
    c = {'a': champ['a'], 'b': champ['b'], 'stations': champ['stations'], 'route10': champ['total10'],
         'require': COMMUNITY['require'], 'derived': False}
    sec = {'160-2-1@東京': 116, '160-4-kanda@東京': 26}
    c['ridden10'] = champ['total10'] + sum(sec[x] for x in c['require'])
    c['id'] = keyhash({'st': c['stations'], 'req': c['require']})[:16]
    tasks = cand_tasks(c, cfg, net)
    for t in tasks:
        eval_cand(t)
    cr = cand_result(c, tasks)
    comm = {'note': COMMUNITY['note'], 'result': cr}
    if cr['feasible']:
        comm['run'] = best_run(cr, cfg, net, 'community route')
    jdump(comm, os.path.join(WORK, 'ridden_community.json'), 1)
    record_time('ridden', time.time() - t0)


def load_ridden():
    out = {}
    for cfg in RIDDEN_CFGS:
        f = os.path.join(WORK, f'ridden_{cfg}.json')
        if os.path.exists(f):
            out[cfg] = jload(f)
    f = os.path.join(WORK, 'ridden_community.json')
    return out, (jload(f) if os.path.exists(f) else None)


# ============================================================================= S3 analysis
def by_cfg(rows_tb, rows_off):
    d = {'off': W.by_route(rows_off)}
    tmp = defaultdict(list)
    for r in rows_tb:
        tmp[r['cfg']].append(r)
    for c in CFGS:
        d[c] = W.by_route(tmp[c])
    return d


def tb_used(dirs):
    """route-direction dict -> {dir: 'iid@apex (O<l>), ...'} for feasible directions with a computed plan"""
    out = {}
    for k, r in sorted(dirs.items()):
        if r.get('feasible'):
            if r.get('skipped_monotone'):
                out[k] = '(not run: off-feasible)'
            else:
                tbs = r.get('rep_turnbacks') or []
                lv = r.get('rep_turnback_levels') or []
                ess = r.get('essential_turnbacks')
                mark = (lambda t: '' if ess is None else (' [essential]' if t in ess else ' [incidental]'))
                out[k] = ', '.join(f'{t} (O{l}){mark(t)}' for t, l in zip(tbs, lv)) or '(no turn-back)'
                if ess is not None and not ess and tbs:
                    out[k] += ' (no single excursion is indispensable: alternatives)'
                if r.get('rep_ltdexp_trains'):
                    out[k] += ' + ltd ' + '; '.join(r['rep_ltdexp_trains'])
    return out


def champion_compare():
    """S3 (e): mf001 off vs a-ends-no (turn-backs optional), per first boarding departure (cached)"""
    f = os.path.join(WORK, 'champion_compare.json')
    if os.path.exists(f):
        cc = jload(f)
        if cc.get('night_wait_extra', []) == W.NIGHT_EXTRA and cc.get('night_tiebreak') == POLICY_KEY.get('night_tiebreak'):
            return cc
        log(f'champion_compare: cache made under overnight-wait policy {cc.get("night_wait_extra", [])}, '
            f'now {W.NIGHT_EXTRA}: recomputed')
    C = W.context()
    P = C['P']
    champ = jload(os.path.join(OUT, 'routes', 'mf001.json'))
    mode, ov, lx = CFGS[HEADLINE]
    out = {'route_id': 'mf001', 'cfg': HEADLINE, **POLICY_KEY}
    for k in ('fwd', 'rev'):
        rev = k == 'rev'
        H0 = S.Hops(S.Route(champ['stations'], C['net'], 'mf001', rev), C['ds'])
        H1 = S.Hops(S.Route(champ['stations'], C['net'], 'mf001', rev, tb=S.TBConfig(mode, ov)), C['ds'], lx)
        starts = sorted({H.dep[h] for H in (H0, H1) for h in H.by_from[0] if W.T_FROM <= H.dep[h] <= W.T_UNTIL})
        per, changed = [], []
        for d in starts:
            a0 = S.search(H0, P, d, latest_board=d)['best']
            r1 = S.search(H1, P, d, latest_board=d)
            a1 = r1['best']                     # (FULL rule: the arrival; a listed plan below comes from plan_search)
            per.append({'dep': S.fmt(d), 'dep_abs': d, 'arr_off': S.fmt(a0) if a0 else None,
                        'arr_tb': S.fmt(a1) if a1 else None, 'arr_off_abs': a0, 'arr_tb_abs': a1})
            if a1 is not None and (a0 is None or a1 < a0):
                it = S.build_itinerary(H1, P, S.plan_search(H1, P, d, latest_board=d))
                assert it['end']['abs'] == a1
                changed.append({'dep': S.fmt(d), 'arr_off': S.fmt(a0) if a0 else None, 'arr_tb': S.fmt(a1),
                                'turnbacks': [f"{t['iid']}@{t['apex']}" for t in it['turnbacks']],
                                'ridden_km': it['ridden_km'],
                                'legs': [f"{l['dep']} {l['from']} → {l['arr']} {l['to']} {l['train']}"
                                         + (f" [{l['tb']} {l['tb_part']}]" if l.get('tb') else '') for l in it['legs']],
                                **{x: it[x] for x in ('night_extra_mode', 'night_extra_use', 'night_extra_from',
                                                      'night_extra_from_abs') if x in it}})
            if a0 is not None and (a1 is None or a1 > a0):
                raise SystemExit(f'champion compare: departure {S.fmt(d)} arrives later with turn-backs (engine bug?)')
        lists = {}
        for name, H in (('off', H0), (HEADLINE, H1)):
            n, nok, pairs, pareto = S.profile(H, P, W.T_FROM, W.T_UNTIL, jobs=1)
            lists[name] = {'n_departures_tried': n, 'n_feasible_departures': len(pairs),
                           'first_dep': S.fmt(min(d for d, _ in pairs)) if pairs else None,
                           'last_dep': S.fmt(max(d for d, _ in pairs)) if pairs else None,
                           'arrivals': sorted({S.fmt(a) for _, a in pairs}),
                           'pairs': [[S.fmt(d), S.fmt(a)] for d, a in pairs]}
        out[k] = {'boarding_departures': len(starts), 'per_departure': per, 'changed': changed,
                  'feasible_lists': lists, 'n_feasible_off': sum(1 for x in per if x['arr_off_abs']),
                  'n_feasible_tb': sum(1 for x in per if x['arr_tb_abs']),
                  'n_earlier': len(changed)}
    jdump(out, f, 1)
    return out


def why_cat(rs):
    rs = rs or ''
    return ('route segment without any usable train (e.g. no stop at a junction)' if 'no usable train at all' in rs else
            'stranded (non-all-night station during W)' if 'stranded' in rs else
            'no usable departure after arrival (timetable ends: too long for 2 days)' if 'no usable departure' in rs else
            'transfer time / W rules' if 'cannot continue' in rs else (rs or 'other'))


def analysis():
    rows_off = W.load_rows()
    rows_tb = load_tb_rows()
    B = by_cfg(rows_tb, rows_off)
    allc = ['off'] + list(CFGS)
    A = {}
    # ---- (a) per group and cfg
    groups = ['mf', 'ld', 'pp', 'lx']
    gt = {}
    for g in groups:
        ids = [rid for rid, d in B['off'].items() if next(iter(d.values()))['group'] == g]
        e = {'routes': len(ids), 'covered': sum(W.route_status(B['off'][i]) != 'not covered' for i in ids)}
        for c in allc:
            e[c] = sum(W.route_status(B[c][i]) == 'feasible' for i in ids)
        gt[g] = e
    flips = []
    for rid, d0 in B['off'].items():
        if W.route_status(d0) != 'infeasible':
            continue
        fc = [c for c in CFGS if W.route_status(B[c][rid]) == 'feasible']
        if not fc:
            continue
        r0 = next(iter(d0.values()))
        flips.append({'route_id': rid, 'group': r0['group'], 'pair': f"{r0['a']}–{r0['b']}", 'km': r0['total10'] / 10,
                      'fare': r0['fare_ticket'], 'levels': r0['levels'], 'feasible_under': fc,
                      'per_cfg': {c: {'dirs': [k for k, v in B[c][rid].items() if v.get('feasible')],
                                      'used': tb_used(B[c][rid]),
                                      'max_overlap_level': max([v.get('max_overlap_level') or 0
                                                                for v in B[c][rid].values() if v.get('feasible')],
                                                               default=0)} for c in fc}})
    flips.sort(key=lambda x: (groups.index(x['group']), -x['km'], x['route_id']))
    # cross-cfg consistency (inclusions forbid<=ends<=allow, a<=grey, no<=tb)
    incl = [('a-forbid-no', 'a-ends-no'), ('a-ends-no', 'a-allow-no'), ('a-ends-no', 'grey-ends-no'),
            ('a-ends-no', 'a-ends-tb'), ('a-allow-no', 'a-allow-tb'), ('a-ends-tb', 'a-allow-tb'),
            ('a-allow-tb', 'grey-allow-tb')]
    inc_bad = []
    for x, y in incl:
        for rid in B['off']:
            for k, r in B[x][rid].items():
                r2 = B[y][rid].get(k)
                if r.get('feasible') and r2 is not None and r2.get('feasible') is False:
                    inc_bad.append(f'{rid} {k}: feasible under {x} but not under {y}')
    # headline run statistics changes (off-feasible route-directions run under the headline)
    st = {'rows_run': 0, 'earlier_arrival': 0, 'more_departures': 0, 'fewer_distinct_pairs': 0,
          'later_last_departure': 0, 'earlier_first_departure': 0, 'rep_uses_turnback': 0, 'examples': []}
    for r in rows_tb:
        if r['cfg'] != HEADLINE or r['copied'] or r['skipped_monotone'] or not r['off_feasible'] or not r['covered']:
            continue
        o = B['off'][r['route_id']][r['direction']]
        st['rows_run'] += 1
        if r['earliest_arr'] < o['earliest_arr']:
            st['earlier_arrival'] += 1
            st['examples'].append(f"{r['route_id']} {r['direction']}: earliest arrival {S.fmt(o['earliest_arr'])} → "
                                  f"{S.fmt(r['earliest_arr'])} using {', '.join(r['rep_turnbacks'] or []) or '-'}")
        st['more_departures'] += r['n_feasible_departures'] > o['n_feasible_departures']
        st['fewer_distinct_pairs'] += r['n_feasible_departures'] < o['n_feasible_departures']
        st['later_last_departure'] += r['latest_dep'] > o['latest_dep']
        st['earlier_first_departure'] += r['earliest_dep'] < o['earliest_dep']
        st['rep_uses_turnback'] += bool(r['rep_turnbacks'])
    ess = {}
    for c in CFGS:
        cnt = defaultdict(int)
        for r in rows_tb:
            if r['cfg'] == c and r.get('feasible') and r['off_feasible'] is False and r.get('rep_turnbacks') is not None:
                e = r.get('essential_turnbacks')
                key = ', '.join(sorted(e)) if e else '(alternatives; none indispensable alone)'
                cnt[key] += 1
        ess[c] = dict(sorted(cnt.items(), key=lambda x: -x[1]))
    A['a'] = {'groups': gt, 'flips': flips, 'inclusion_violations': inc_bad, 'headline_stats_change': st,
              'essential_by_cfg': ess,
              'row_kinds': {c: {'run': sum(1 for r in rows_tb if r['cfg'] == c and r['eval_key'] and not r['skipped_monotone']),
                                'copied': sum(1 for r in rows_tb if r['cfg'] == c and r['copied']),
                                'skipped_monotone': sum(1 for r in rows_tb if r['cfg'] == c and r['skipped_monotone']),
                                'uncovered': sum(1 for r in rows_tb if r['cfg'] == c and not r['covered'])}
                            for c in CFGS}}
    # ---- (b) minimum-fare pairs (pp)
    pp = [rid for rid in B['off'] if rid.startswith('pp_')]
    pb = {}
    for c in allc:
        s = defaultdict(int)
        for rid in pp:
            s[W.route_status(B[c][rid])] += 1
        pb[c] = {'pairs': len(pp), 'covered': len(pp) - s['not covered'], 'feasible': s['feasible'],
                 'infeasible': s['infeasible'], 'error': s['error']}
    still = {}
    for c in allc:
        lst = []
        for rid in pp:
            if W.route_status(B[c][rid]) != 'infeasible':
                continue
            r0 = next(iter(B[c][rid].values()))
            lst.append({'route_id': rid, 'pair': f"{r0['a']}–{r0['b']}", 'km': r0['total10'] / 10,
                        'dirs': {k: {'furthest': v.get('explain_furthest'), 'at': v.get('explain_time'),
                                     'reason': v.get('explain_reason'), 'category': why_cat(v.get('explain_reason')),
                                     'no_train_segments': v.get('explain_no_train_list'),
                                     'n_no_train_segments': v.get('explain_no_train_segments')}
                                 for k, v in sorted(B[c][rid].items())},
                        'matched': sorted({i for v in B[c][rid].values() for i in (v.get('matched_iids') or [])})})
        lst.sort(key=lambda x: -x['km'])
        still[c] = lst
    A['b'] = {'counts': pb, 'still_infeasible': still}
    # ---- (c) ladder
    lad = {c: W.ladder_analysis([r for r in rows_tb if r['cfg'] == c] if c != 'off' else rows_off) for c in LADDER_CFGS}
    levels = []
    for i, x0 in enumerate(lad['off']):
        L = x0['ticket']
        w = x0['winner']
        e = {'ticket': L, 'champion': w, 'champion_km': x0['best10'] / 10, 'champion_pair': x0['winner_pair'],
             'covered_upper_bound_km': x0['covered_upper_bound_km'],
             'champion_covered': x0['winner_status'] != 'not covered', 'per_cfg': {}}
        for c in LADDER_CFGS:
            x = lad[c][i]
            assert x['ticket'] == L
            f = x['tried'][-1] if x['longest_feasible'] else None
            rid = x['longest_feasible']
            rescue = None
            if rid and c != 'off' and W.route_status(B['off'][rid]) != 'feasible':
                rescue = tb_used(B[c][rid])
            e['per_cfg'][c] = {'champion_status': x['winner_status'], 'best_route': rid,
                               'best_km': f['km'] if f else None, 'best_pair': f['pair'] if f else None,
                               'best_dirs': f['dirs'] if f else None,
                               'exact': x['winner_status'] == 'feasible',
                               'rescued_by': rescue}
        levels.append(e)
    A['c'] = {'levels': levels, 'n_levels': len(levels)}
    # ---- (d) mf
    mf = sorted(rid for rid in B['off'] if rid.startswith('mf'))
    inf_off = [rid for rid in mf if W.route_status(B['off'][rid]) == 'infeasible']
    dd = []
    for rid in inf_off:
        r0 = next(iter(B['off'][rid].values()))
        e = {'route_id': rid, 'pair': f"{r0['a']}–{r0['b']}", 'km': r0['total10'] / 10,
             'off_stuck': {k: f"{v.get('explain_furthest')} {v.get('explain_time') or ''}".strip()
                           for k, v in sorted(B['off'][rid].items())},
             'status': {c: W.route_status(B[c][rid]) for c in CFGS},
             'used': {c: tb_used(B[c][rid]) for c in CFGS if W.route_status(B[c][rid]) == 'feasible'}}
        e['oku_needed'] = (all(e['status'][c] != 'feasible' for c in CFGS if CFGS[c][0] == 'a')
                           and any(e['status'][c] == 'feasible' for c in CFGS if CFGS[c][0] == 'grey'))
        e['oku_used'] = any('oku' in s for c, u in e['used'].items() for s in u.values())
        dd.append(e)
    other = []
    for rid in mf:
        if rid in inf_off:
            continue
        for c in CFGS:
            if W.route_status(B[c][rid]) != W.route_status(B['off'][rid]):
                other.append(f"{rid}: {W.route_status(B['off'][rid])} off → {W.route_status(B[c][rid])} under {c}")
        for k, r in B['off'][rid].items():
            if not r.get('feasible') and r['covered']:
                fc = [c for c in CFGS if B[c][rid][k].get('feasible')]
                if fc:
                    other.append(f"{rid} {k}: direction infeasible off, feasible under {', '.join(fc)} "
                                 f"({tb_used({k: B[fc[0]][rid][k]})[k]} under {fc[0]})")
    A['d'] = {'n_mf': len(mf), 'feasible': {c: sum(W.route_status(B[c][rid]) == 'feasible' for rid in mf) for c in allc},
              'infeasible_off': dd, 'n_oku_needed': sum(e['oku_needed'] for e in dd), 'other_changes': other}
    # ---- (e) champion
    A['e'] = champion_compare()
    return A


def ffm(m):
    return S.fmt(m) if m is not None else '-'


def step_report():
    t0 = time.time()
    A = analysis()
    RR, comm = load_ridden()
    times = jload(TIMES) if os.path.exists(TIMES) else {}
    rules = jload(RULES)
    L = ['# Turn-back sweep (折り返し乗車の特例, 第160条の2 / 第160条の4第2項), 2026-12-31 → 2027-01-01', '']
    L.append(f"Generated by src/sweep_turnback.py from data/parquet/feasibility_tb.parquet (rule table "
             f"{rules['version']}).  Same scheduler settings and feasibility definition as src/sweep.py: a "
             "route-direction is feasible if some first departure from R[0] between 12/31 04:00 and 16:00 completes it "
             "(any arrival inside the two-day timetable), with the overnight rule W = 25:15–28:15.  Turn-backs are "
             "OPTIONAL in this sweep (the rider may use any matched excursion or none), so feasibility can only grow."
             + (f"  Overnight-wait policy (data/night_wait_extra.json): waiting in W also allowed at "
                f"{', '.join(W.NIGHT_EXTRA)} (outside JR's announced all-night sections)." if W.NIGHT_EXTRA else
                "  Overnight-wait policy: none (announced all-night sections only)."))
    L.append('')
    L.append('Configurations:')
    for c in ['off'] + list(CFGS):
        L.append(f'- **{c}**: {CFG_DESC[c]}')
    L.append('')
    L.append('Overlap levels: O0 no section station on the route; O1 the section shares a station with the route; '
             "O2 it shares a segment; O3 it contains the route's own first or last station.")
    L.append('')
    # (a)
    a = A['a']
    L.append('## (a) Feasible routes (either direction) per group: off → each configuration')
    L.append('')
    L.append('| group | routes | covered | off | ' + ' | '.join(CFGS) + ' |')
    L.append('|---|---:|---:|---:|' + '---:|' * len(CFGS))
    for g, e in a['groups'].items():
        L.append(f"| {g} | {e['routes']} | {e['covered']} | {e['off']} | " + ' | '.join(str(e[c]) for c in CFGS) + ' |')
    L.append('')
    L.append('How the rows were obtained (route-directions per cfg): ' + '; '.join(
        f"{c}: run {v['run']}, copied (no matched excursion) {v['copied']}, skipped as off-feasible "
        f"{v['skipped_monotone']}, not covered {v['uncovered']}" for c, v in a['row_kinds'].items()) + '.  '
             'Column n_feasible_departures_by_midnight of data/parquet/feasibility_tb.parquet is filled only on rows '
             'that were run and are feasible; on copied, skipped, not covered and infeasible rows it is NULL '
             '(not computed), not 0.')
    L.append('')
    L.append(f"Every route that is infeasible without turn-backs but feasible under some configuration "
             f"({len(a['flips'])} routes).  Turn-backs listed are those of the representative plan (earliest arrival, "
             "latest such first departure) of each feasible direction.")
    L.append('')
    L.append('| route | group | pair | km | fare | feasible under | turn-backs used (first cfg listed) |')
    L.append('|---|---|---|---:|---:|---|---|')
    for f in a['flips']:
        c0 = f['feasible_under'][0]
        p = f['per_cfg'][c0]
        used = '; '.join(f'{k}: {v}' for k, v in p['used'].items())
        L.append(f"| {f['route_id']} | {f['group']} | {f['pair']} | {f['km']} | {f['fare']} | "
                 f"{', '.join(f['feasible_under'])} | {c0} (max O{p['max_overlap_level']}): {used} |")
    L.append('')
    L.append('Indispensable turn-backs of the route-directions that are feasible only with turn-backs (a turn-back is '
             '"essential" if the route-direction becomes infeasible when that excursion is disabled; the representative '
             'plans often also ride an incidental 代々木⇄新宿 excursion, i.e. one that is not needed for feasibility; it '
             'usually leaves the arrival unchanged but in a few route-directions the arrival is later without it):')
    L.append('')
    for c, d in a['essential_by_cfg'].items():
        L.append(f"- {c}: " + ('; '.join(f'{k} ×{v}' for k, v in d.items()) or 'none'))
    L.append('')
    hs = a['headline_stats_change']
    # Since 2026-12-10 n_feasible_departures counts every feasible first departure; a turn-back is optional, so every departure
    # feasible without turn-backs stays feasible with them and a smaller count on a computed row is impossible.
    if hs['fewer_distinct_pairs'] != 0:
        raise SystemExit(f"report: {hs['fewer_distinct_pairs']} computed headline rows have FEWER feasible first "
                         "departures than without turn-backs; impossible when turn-backs are optional (scheduler bug?)")
    L.append(f"Headline cfg {HEADLINE} run on {hs['rows_run']} off-feasible route-directions: earliest arrival earlier "
             f"in {hs['earlier_arrival']}, earlier first feasible departure in {hs['earlier_first_departure']}, later last "
             f"feasible departure in {hs['later_last_departure']}; feasible first departures more in "
             f"{hs['more_departures']} (never fewer: a turn-back is optional); the representative plan uses "
             f"a turn-back in {hs['rep_uses_turnback']}.")
    if hs['examples']:
        L.append('')
        L.append('Earlier arrivals: ' + '; '.join(hs['examples'][:30]) + ('; …' if len(hs['examples']) > 30 else ''))
    L.append('')
    L.append('Consistency between configurations (forbid ⊆ ends ⊆ allow, a ⊆ grey, no ⊆ tb, where both computed): '
             + (f"{len(a['inclusion_violations'])} violations: " + '; '.join(a['inclusion_violations'][:20])
                if a['inclusion_violations'] else 'no violation.'))
    L.append('')
    # (b)
    b = A['b']
    L.append(f"## (b) Best route of each of the {next(iter(b['counts'].values()))['pairs']} minimum-fare pairs")
    L.append('')
    L.append('| cfg | pairs | covered | feasible | infeasible | errors |')
    L.append('|---|---:|---:|---:|---:|---:|')
    for c, e in b['counts'].items():
        L.append(f"| {c} | {e['pairs']} | {e['covered']} | {e['feasible']} | {e['infeasible']} | {e['error']} |")
    L.append('')
    for c in ['off', HEADLINE, 'grey-allow-tb']:
        lst = b['still_infeasible'][c]
        cats = defaultdict(int)
        for x in lst:
            for v in x['dirs'].values():
                cats[v['category']] += 1
        L.append(f"### Still infeasible under {c}: {len(lst)} pairs")
        L.append('')
        if cats:
            L.append('Route-directions by first diagnosis: ' + ', '.join(f'{k}: {v}' for k, v in sorted(cats.items(), key=lambda x: -x[1])))
            L.append('')
        if c == 'off':
            continue
        L.append('| route | pair | km | matched excursions | fwd: furthest / reason | rev: furthest / reason |')
        L.append('|---|---|---:|---|---|---|')
        for x in lst:
            cells = []
            for k in ('fwd', 'rev'):
                v = x['dirs'].get(k, {})
                nt = v.get('no_train_segments') or []
                cells.append(f"{v.get('furthest')} {v.get('at') or ''} — {v.get('category')}"
                             + (f" ({', '.join(nt[:4])})" if nt else
                                f" ({v['n_no_train_segments']} segment(s); copied off row)" if v.get('n_no_train_segments') else ''))
            L.append(f"| {x['route_id']} | {x['pair']} | {x['km']} | {', '.join(x['matched']) or '-'} | {cells[0]} | {cells[1]} |")
        L.append('')
    # (c)
    cL = A['c']
    L.append(f"## (c) Fare ladder ({cL['n_levels']} frontier levels, as src/sweep.py ladder_analysis)")
    L.append('')
    L.append('Champion = ld<level>_1, the longest route of any pair with fare ≤ level.  Best feasible = the longest '
             'swept candidate (any group, fare ≤ level) feasible in some direction under the cfg.  "exact" = the '
             "level's champion itself is feasible (the value is the level optimum); otherwise the value is a LOWER "
             'BOUND from the candidate set.  Levels whose champion is not covered by the timetable data (2090 and above) '
             'are only bounded by the covered-graph bound of src/sweep.py.')
    L.append('')
    L.append('| ticket | champion | km | pair | ' + ' | '.join(f'champ {c}' for c in LADDER_CFGS) + ' | '
             + ' | '.join(f'best {c}' for c in LADDER_CFGS) + ' | rescue (cfg: turn-backs) |')
    L.append('|---:|---|---:|---|' + '---|' * len(LADDER_CFGS) + '---|' * len(LADDER_CFGS) + '---|')
    sym = {'feasible': '✓', 'infeasible': '✗', 'not covered': 'nc', 'error': 'err', '?': '?'}
    for e in cL['levels']:
        pc = e['per_cfg']
        best = [f"{v['best_km'] if v['best_km'] else '-'}{' (exact)' if v['exact'] else ' (LB)'}" for v in pc.values()]
        resc = []
        for c, v in pc.items():
            if v['rescued_by']:
                resc.append(f"{c}: {v['best_route']} " + '; '.join(f'{k} {s}' for k, s in v['rescued_by'].items()))
        L.append(f"| {e['ticket']} | {e['champion']} | {e['champion_km']} | {e['champion_pair']} | "
                 + ' | '.join(sym.get(v['champion_status'], v['champion_status']) for v in pc.values()) + ' | '
                 + ' | '.join(best) + ' | ' + ('<br>'.join(resc) or '-') + ' |')
    L.append('')
    # (d)
    d = A['d']
    L.append('## (d) Top-60 minimum-fare routes (mf001–mf060)')
    L.append('')
    L.append('Feasible routes (either direction): ' + ', '.join(f'{c} {v}' for c, v in d['feasible'].items()) + '.')
    L.append('')
    L.append(f"{len(d['infeasible_off'])} mf routes are infeasible without turn-backs; {d['n_oku_needed']} of them stay "
             "infeasible under every 'a' cfg and become feasible under a grey cfg (route through 尾久: no train "
             "calls at both 尾久 and 日暮里, so the rider turns back 日暮里⇄上野, oku-grey-*).")
    L.append('')
    L.append('| route | pair | km | off: stuck at (fwd / rev) | ' + ' | '.join(CFGS) + ' | grey plan turn-backs |')
    L.append('|---|---|---:|---|' + '---|' * len(CFGS) + '---|')
    for e in d['infeasible_off']:
        g = next((c for c in ('grey-ends-no', 'grey-allow-tb') if c in e['used']), None)
        L.append(f"| {e['route_id']} | {e['pair']} | {e['km']} | {e['off_stuck'].get('fwd')} / {e['off_stuck'].get('rev')} | "
                 + ' | '.join(sym.get(e['status'][c], e['status'][c]) for c in CFGS) + ' | '
                 + ('; '.join(f'{k}: {v}' for k, v in e['used'][g].items()) if g else '-') + ' |')
    L.append('')
    L.append('Other changes among mf routes: ' + ('; '.join(d['other_changes']) if d['other_changes'] else 'none.'))
    L.append('')
    # (e)
    e = A['e']
    L.append(f'## (e) Champion mf001 (北小金–馬橋 1035.4 km): off vs {HEADLINE} with turn-backs optional')
    L.append('')
    for k in ('fwd', 'rev'):
        x = e[k]
        lo, lt = x['feasible_lists']['off'], x['feasible_lists'][HEADLINE]
        L.append(f"- **{k}**: {x['boarding_departures']} boarding departures 04:00–16:00 tried one by one (first train "
                 f"fixed): feasible off {x['n_feasible_off']}, with turn-backs {x['n_feasible_tb']}; earlier arrival "
                 f"with turn-backs: {x['n_earlier']}.  Profile lists: off {lo['n_feasible_departures']} departures "
                 f"{(lo['first_dep'] or '-')[6:]}–{(lo['last_dep'] or '-')[6:]} arriving {', '.join(lo['arrivals'])}; "
                 f"{HEADLINE} {lt['n_feasible_departures']} departures {(lt['first_dep'] or '-')[6:]}–"
                 f"{(lt['last_dep'] or '-')[6:]} arriving {', '.join(lt['arrivals'])}.")
        for ch in x['changed']:
            L.append(f"  - first train {ch['dep']}: arrival {ch['arr_off']} → {ch['arr_tb']} using "
                     f"{', '.join(ch['turnbacks'])} (ridden {ch['ridden_km']} km)")
    L.append('')
    # S4
    if RR:
        L.append('## S4: scheduled longest ridden distance at the minimum fare (160 yen)')
        L.append('')
        L.append('Branch and bound over the complete enumerator list (variant_turnback.py enumerate; lower apexes '
                 'derived): candidates in descending ridden km, each scheduled in both directions with exactly its '
                 'claim set required (--tb-require) and every other matched excursion disabled.')
        L.append('')
        L.append('| cfg | optimiser bound | scheduled optimum | optimum arriving by 01/01 24:00 | final T | candidates > optimum (all refuted) | evaluated | optimal (route, turn-backs, directions) |')
        L.append('|---|---:|---:|---:|---:|---:|---:|---|')
        for c, r in RR.items():
            p = r['proof']
            opt = '; '.join(f"{x['a']}–{x['b']} route {x['route10'] / 10} + {', '.join(x['require'])} "
                            f"[{','.join(x['feasible_dirs'])}]" for x in r['optimal'])
            L.append(f"| {c} | {r['optimiser_headline_km']} | {r['optimum_km']} | {r['optimum_by_midnight_km']} | "
                     f"{p['final_threshold_km']} | {p['n_candidates_gt_optimum']} ({p['all_above_optimum_refuted']}) | "
                     f"{p['n_evaluated']} | {opt} |")
        L.append('')
        L.append('"Arriving by 01/01 24:00" counts an arrival at exactly 01/02 00:00 (= 01/01 24:00) as in time; plans '
                 'arriving later than that are excluded from that column.')
        L.append('')
        for c, r in RR.items():
            for lab in ('best_run', 'best_by_midnight_run'):
                if lab not in r:
                    continue
                b = r[lab]
                L.append(f"**{c}** {b['label']}: {b['candidate']['a']}–{b['candidate']['b']} "
                         f"{b['candidate']['ridden10'] / 10} km ({', '.join(b['candidate']['require'])}); recommended "
                         f"direction {b['recommended_direction']}, plan {b['recommended_plan']['start']['time']} → "
                         f"{b['recommended_plan']['end']['time']}.")
                for k, d in b['directions'].items():
                    deps = d['departures']
                    ltd = sorted({x for p in deps for x in p['ltdexp']})
                    L.append(f"  - {k} ({d['from']} → {d['to']}): {d['n_feasible_departures']} feasible first "
                             f"departures {deps[0]['dep'][6:]}–{deps[-1]['dep'][6:]}, arrivals "
                             f"{', '.join(sorted({p['arr'] for p in deps}))}; arriving by 24:00: "
                             f"{d['n_arriving_by_midnight']}" + (f"; limited expresses used: {'; '.join(ltd)}" if ltd else ''))
            L.append('')
        for c, r in RR.items():
            L.append(f"**{c}** podium: " + '; '.join(
                f"{p['ridden_km']} km ({len(p['candidates'])} feasible of {p['n_evaluated_at_value']} at this value)"
                for p in r['podium']))
            for x in r['refuted'][:12]:
                L.append(f"  - refuted {x['ridden10'] / 10} {x['a']}–{x['b']} {', '.join(x['require'])}: {x['reason']}")
            if len(r['refuted']) > 12:
                L.append(f"  - … {len(r['refuted']) - 12} more refuted (data/work/turnback_sweep/ridden_{c}.json)")
            L.append('')
        if comm:
            cr = comm['result']
            L.append(f"Community route (mf001 + {', '.join(COMMUNITY['require'])}) under {COMMUNITY['cfg']}: "
                     f"{cr['ridden10'] / 10} km, feasible {cr['feasible']} " +
                     '; '.join(f"{k}: {v.get('n_feasible_departures', 0)} departures, earliest arrival "
                               f"{v.get('earliest_arr', '-')}" if v['feasible'] else f"{k}: {v['reason']}"
                               for k, v in cr['dirs'].items()))
            L.append('')
    if times:
        # only the computing stages: the report/export times are recorded after this file is written, so listing
        # them would make a re-run of the report alone differ from the run that produced it
        L.append('Run times (s): ' + ', '.join(f'{k} {v}' for k, v in times.items() if k not in ('report', 'export')))
        L.append('')
    with open(SUMMARY, 'w', encoding='utf-8') as f:
        f.write('\n'.join(L) + '\n')
    jdump(A, os.path.join(WORK, 'analysis.json'))
    log(f'report -> {rel(SUMMARY)} ({time.time() - t0:.0f} s)')
    record_time('report', time.time() - t0)


# ============================================================================= S5 export
LEG_TB = ('from_idx', 'to_idx', 'from_off', 'to_off', 'tb', 'tb_part', 'hop_kinds', 'ltdexp')


def tb_plan_view(pid, it, flags):
    pv = W.plan_view(pid, it)
    for lv, l in zip(pv['legs'], it['legs']):
        for k in LEG_TB:
            lv[k] = l.get(k)
    for tv, t in zip(pv['transfers'], it['transfers']):
        tv['off_route'] = t.get('off_route')
    pv['turnbacks'] = [{k: v for k, v in t.items() if k != 'legs'} | {'leg_indices': t.get('legs')}
                       for t in it.get('turnbacks') or []]
    pv['ridden_km'] = it.get('ridden_km')
    pv['max_overlap_level'] = it.get('max_overlap_level')
    pv['ltdexp_legs'] = [{'train': l['train'], 'type': l['type'], 'from': l['from'], 'to': l['to'], 'dep': l['dep'],
                          'arr': l['arr'], 'railway': l['railway']} for l in it['legs'] if l.get('ltdexp')]
    pv['arrives_after_midnight'] = it['end']['abs'] > MIDNIGHT
    pv['flags'] = {k: flags[k] for k in ('turnback', 'tb_overlap', 'ltdexp', 'tb_require', 'tb_disable')}
    if 'transfers' in flags:        # (2026-12-10) the minimum-transfer table of the plan
        pv['flags']['transfers'] = flags['transfers']
    pv['flags']['night_wait_extra'] = flags.get('night_wait_extra', [])     # the overnight-wait policy applied
    return pv


VAL = []


def save_it(route_path, pid, it, flags):
    os.makedirs(os.path.join(ITDIR, 'routes'), exist_ok=True)
    rp = os.path.join(ITDIR, 'routes', os.path.basename(route_path))
    if not os.path.exists(rp):
        jdump(jload(route_path), rp, 1)
    doc = dict(it)
    doc['flags'] = flags
    p = os.path.join(ITDIR, pid + '.json')
    jdump(doc, p, 1)
    VAL.append((rp, p))
    return rel(p)


def validate_all():
    res = []
    for rp, p in VAL:
        cmd = [PY, '-I', rel(CHECKER), rel(p), '--route', rel(rp)]
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        res.append({'file': rel(p), 'route': rel(rp), 'command': ' '.join(cmd), 'exit': r.returncode,
                    'output_tail': (r.stdout + r.stderr).strip()[-600:]})
    return {'checker': rel(CHECKER), 'n': len(res), 'pass': sum(1 for x in res if x['exit'] == 0),
            'fail': sum(1 for x in res if x['exit'] != 0), 'results': res}


def run_export_block(run, pid_prefix):
    """departures summary + ONE recommended itinerary of a best_run() result"""
    rec = run['recommended_plan']
    k = run['recommended_direction']
    path = os.path.join(ROOT, run['candidate']['route_file'])
    pid = W.plan_id(f'{pid_prefix}_{k}', rec)
    # (2026-12-10) the cached runs (step ridden) predate the 'transfers' key; the sweep uses the std table
    flags = dict(run['flags'])
    flags.setdefault('transfers', rel(S.DEF_TRANSFERS))
    if flags.get('night_wait_extra', []) != W.NIGHT_EXTRA:
        raise SystemExit(f"export: cached run '{run['label']}' was made under overnight-wait policy "
                         f"{flags.get('night_wait_extra', '(not recorded)')}, this tree applies {W.NIGHT_EXTRA}: "
                         f"rerun step ridden (src/run_chain.py retires the caches)")
    if run.get('night_tiebreak') != POLICY_KEY.get('night_tiebreak'):
        raise SystemExit(f"export: cached run '{run['label']}' predates the plan tie-break version "
                         f"{POLICY_KEY.get('night_tiebreak')} of the overnight-wait policy: rerun step ridden")
    flags['night_wait_extra'] = W.NIGHT_EXTRA
    f = save_it(path, pid, rec, flags)
    rf = jload(path)
    return {'label': run['label'], 'cfg': run['cfg'], 'route_id': rf['id'],
            'same_as_route': (rf.get('same_as') or {}).get('route_id') if 'same_as' in rf else rf['id'],
            'a': rf['a'], 'b': rf['b'], 'route_km': rf['total10'] / 10,
            'ridden_km': run['candidate']['ridden10'] / 10, 'turnbacks_required': run['candidate']['require'],
            'stations': rf['stations'],
            'departures': {d: {kk: vv for kk, vv in v.items()} for d, v in run['directions'].items()},
            'recommended_direction': k, 'plan': tb_plan_view(pid, rec, flags), 'itinerary_file': f}


def step_export():
    t0 = time.time()
    VAL.clear()
    if os.path.isdir(ITDIR):
        for fn in os.listdir(ITDIR):
            if fn.endswith('.json'):
                os.remove(os.path.join(ITDIR, fn))
    A = jload(os.path.join(WORK, 'analysis.json')) if os.path.exists(os.path.join(WORK, 'analysis.json')) else analysis()
    RR, comm = load_ridden()
    rules = jload(RULES)
    rows_tb = load_tb_rows()
    net = W.context()['net']
    # ---- rules
    used_feas = defaultdict(set)
    for r in rows_tb:
        if r.get('feasible') and r.get('rep_turnbacks'):
            for t in r['rep_turnbacks']:
                used_feas[t.split('@')[0]].add(r['cfg'])
    used_head = defaultdict(set)
    for c, r in RR.items():
        for x in r['evaluated']:
            if x['feasible']:
                for t in x['require']:
                    used_feas[t.split('@')[0]].add(c)
        for x in r['optimal']:
            for t in x['require']:
                used_head[t.split('@')[0]].add(c)
    rl = []
    for rule in rules['rules']:
        inst = []
        for i in rule['instances']:
            sec = i['section']
            ok = all(b in net.adj.get(a, {}) for a, b in zip(sec, sec[1:]))
            km10 = sec_km10(net, sec)[-1] if ok else None
            inst.append({'iid': i['iid'], 'pattern': i['pattern'], 'junction': i['junction'], 'section': sec,
                         'round_trip_km': 2 * km10 / 10 if km10 is not None else None,
                         'compound': 'pre_section' in i, 'turn_at': i.get('turn_at'),
                         'used_by_feasible_plan_in': sorted(used_feas.get(i['iid'], ())),
                         'used_by_optimum_in': sorted(used_head.get(i['iid'], ())),
                         'used_by_headline': HEADLINE in used_head.get(i['iid'], ())})
        rl.append({'rule_id': rule['id'], 'article': rule.get('article'), 'text': rule.get('text'),
                   'comment': rule.get('comment'), 'kind': rule['kind'], 'grade': rule['grade'], 'instances': inst,
                   'ever_used': any(x['used_by_feasible_plan_in'] for x in inst),
                   'used_by_headline': any(x['used_by_headline'] for x in inst)})
    # ---- ridden
    ridden = {}
    for c, r in RR.items():
        e = {'cfg': c, 'description': CFG_DESC[c], 'optimiser_cfg': r['optimiser_cfg'],
             'optimiser_bound_km': r['optimiser_headline_km'], 'optimum_km': r['optimum_km'],
             'optimum_by_midnight_km': r['optimum_by_midnight_km'], 'state': r['state'],
             'proof': {k: v for k, v in r['proof'].items()},
             'optimal': [{k: x[k] for k in ('a', 'b', 'route10', 'ridden10', 'require', 'feasible_dirs', 'by_midnight',
                                            'route_file', 'dirs')} for x in r['optimal']],
             'podium': [{'ridden_km': p['ridden_km'], 'n_evaluated_at_value': p['n_evaluated_at_value'],
                         'feasible': [{k: x[k] for k in ('a', 'b', 'route10', 'require', 'feasible_dirs', 'by_midnight',
                                                         'route_file', 'dirs')} for x in p['candidates']]}
                        for p in r['podium']],
             'refuted': [{'ridden_km': x['ridden10'] / 10, 'a': x['a'], 'b': x['b'], 'route_km': x['route10'] / 10,
                          'require': x['require'], 'reason': x['reason']} for x in r['refuted']]}
        if 'best_run' in r:
            e['best'] = run_export_block(r['best_run'], f'opt_{c}')
        if 'best_by_midnight_run' in r:
            e['best_by_midnight'] = run_export_block(r['best_by_midnight_run'], f'optmid_{c}')
        ridden[c] = e
    community = None
    if comm:
        community = {'note': comm['note'], 'cfg': COMMUNITY['cfg'], 'ridden_km': comm['result']['ridden10'] / 10,
                     'require': COMMUNITY['require'], 'feasible': comm['result']['feasible'],
                     'dirs': comm['result']['dirs']}
        if 'run' in comm:
            community.update(run_export_block(comm['run'], 'community'))
    # ---- example: rescued ladder champion (鶴見⇄横浜 preferred)
    example = None
    lv = A['c']['levels']
    for cfg in (HEADLINE, 'a-allow-no'):
        cands = []
        for e in lv:
            pc = e['per_cfg']
            if pc['off']['champion_status'] == 'infeasible' and pc[cfg]['champion_status'] == 'feasible':
                cands.append(e)
        if not cands:
            continue
        rows = {(r['route_id'], r['direction']): r for r in rows_tb if r['cfg'] == cfg}

        jof = {i['iid']: i['junction'] for rule in rules['rules'] for i in rule['instances']}

        def uses_tsurumi(e):
            """an essential (else: used) turn-back 鶴見 ⇄ 横浜 in the plan of some direction"""
            for k in ('fwd', 'rev'):
                r = rows.get((e['champion'], k), {})
                ts = r.get('essential_turnbacks') or r.get('rep_turnbacks') or []
                if any(jof.get(t.split('@')[0]) == '鶴見' and t.endswith('@横浜') for t in ts):
                    return True
            return False
        cands.sort(key=lambda e: (not uses_tsurumi(e), -e['champion_km']))
        ch = cands[0]
        rid = ch['champion']
        r0 = rows[(rid, 'fwd')]
        path = os.path.join(ROOT, r0['route_file'])
        mode, ov, lx = CFGS[cfg]
        best = None
        for k in ('fwd', 'rev'):
            if not rows[(rid, k)].get('feasible'):
                continue
            st = stations_of(r0['route_file'])
            rt = S.Route(st, net, rid, k == 'rev', tb=S.TBConfig(mode, ov))
            H = S.Hops(rt, W.context()['ds'], lx)
            D = S.departures(H, W.context()['P'], W.T_FROM, W.T_UNTIL, ARGS.jobs)
            rec = next(p for p in D['plans'] if p['start']['abs'] == D['recommended_dep_abs'])
            rk = (rec['end']['abs'] <= MIDNIGHT, S.rank_key(rec))
            if best is None or rk > best[0]:
                best = (rk, k, rec, D)
        _, k, rec, D = best
        flags = dict(tb_flags(mode, ov, lx), transfers=rel(S.DEF_TRANSFERS))     # the std table
        pid = W.plan_id(f'example_{rid}_{k}', rec)
        f = save_it(path, pid, rec, flags)
        ess = rows[(rid, k)].get('essential_turnbacks') or []
        focus = next((t for t in ess if jof.get(t.split('@')[0]) == '鶴見'), ess[0] if ess else None)
        fiid = focus.split('@')[0] if focus else None
        tl = [i for i, l in enumerate(rec['legs']) if l.get('tb') and (fiid is None or fiid in l['tb'].split('+'))]
        if not tl:
            tl = [i for i, l in enumerate(rec['legs']) if l.get('tb')]
        lo, hi = max(0, tl[0] - 3), min(len(rec['legs']), tl[-1] + 4)
        pv = tb_plan_view(pid, rec, flags)
        example = {'cfg': cfg, 'cfg_note': ('feasible under the headline cfg' if cfg == HEADLINE else
                                            f'no ladder champion is rescued under {HEADLINE}; shown under {cfg}'),
                   'ticket': ch['ticket'], 'route_id': rid, 'pair': ch['champion_pair'], 'km': ch['champion_km'],
                   'uses_tsurumi_yokohama': uses_tsurumi(ch), 'direction': k,
                   'focus_turnback': focus, 'essential_turnbacks': ess,
                   'essential_note': 'essential = the route-direction is infeasible when this excursion is disabled '
                                     '(the recommended plan may differ from the representative plan of the sweep, '
                                     'but every plan of an off-infeasible route-direction rides some turn-back)',
                   'turnbacks': pv['turnbacks'], 'ridden_km': pv['ridden_km'],
                   'n_feasible_departures': D['n_plans'], 'departures': dep_summary(D)['departures'],
                   'legs_around_turnback': pv['legs'][lo:hi], 'legs_window': [lo, hi],
                   'transfers_around_turnback': pv['transfers'][lo:max(lo, hi - 1)],
                   'plan': pv, 'itinerary_file': f}
        break
    # ---- counts
    a = A['a']
    tbr = {(r['route_id'], r['direction'], r['cfg']): r for r in rows_tb}

    def flip_detail(f, c):
        out_ = {'cfg': c, 'dirs': f['per_cfg'][c]['dirs'], 'max_overlap_level': f['per_cfg'][c]['max_overlap_level'],
                'used': {}, 'essential': {}, 'ltdexp': {}}
        for k in out_['dirs']:
            r = tbr[(f['route_id'], k, c)]
            out_['used'][k] = r.get('rep_turnbacks')
            out_['essential'][k] = r.get('essential_turnbacks')
            if r.get('rep_ltdexp_trains'):
                out_['ltdexp'][k] = r['rep_ltdexp_trains']
        return out_
    flips = []
    for f in a['flips']:
        cs = [f['feasible_under'][0]] + ([HEADLINE] if HEADLINE in f['feasible_under'][1:] else [])
        flips.append({k: f[k] for k in ('route_id', 'group', 'pair', 'km', 'fare', 'levels', 'feasible_under')}
                     | {'detail': [flip_detail(f, c) for c in cs]})
    counts = {'groups': a['groups'], 'row_kinds': a['row_kinds'], 'flips': flips,
              'flips_note': "detail = the first cfg (in the order of meta.configs) under which the route is feasible, "
                            "plus the headline cfg; used = turn-backs of the representative plan per direction, "
                            "essential = those whose removal makes that direction infeasible",
              'essential_by_cfg': a['essential_by_cfg'],
              'headline_stats_change': {k: v for k, v in a['headline_stats_change'].items() if k != 'examples'},
              'minfare_pairs': A['b']['counts'],
              'minfare_still_infeasible': {c: [{'route_id': x['route_id'], 'pair': x['pair'], 'km': x['km'],
                                                'dirs': {k: {kk: v[kk] for kk in ('furthest', 'at', 'category',
                                                                                    'no_train_segments')}
                                                         for k, v in x['dirs'].items()}}
                                               for x in A['b']['still_infeasible'][c]]
                                           for c in (HEADLINE, 'grey-allow-tb')},
              'mf': A['d']}
    log('export: validating itineraries ...')
    val = validate_all()
    out = {'meta': {
        'generated_by': 'src/sweep_turnback.py export', 'generated_at': time.strftime('%Y-%m-%d %H:%M'),
        'rule_table': {'file': rel(RULES), 'version': rules['version'], 'preamble': rules.get('preamble'),
                       'policy': rules.get('policy'), 'not_modelled': rules.get('not_modelled'),
                       'sources': rules.get('sources')},
        'configs': [{'name': c, 'mode': CFGS[c][0] if c != 'off' else 'off',
                     'overlap': CFGS[c][1] if c != 'off' else None, 'ltdexp': CFGS[c][2] if c != 'off' else 'no',
                     'description': CFG_DESC[c], 'headline': c == HEADLINE} for c in ['off'] + list(CFGS)],
        'headline_cfg': HEADLINE,
        # overnight-wait policy applied on top of the night file's allnight_stations (data/night_wait_extra.json)
        'night_wait_extra': W.NIGHT_EXTRA,
        'night_wait_extra_policy': [e for e in W.policy_entries() if e.get('station') in W.NIGHT_EXTRA],
        'policy_notes': [
            'Turn-backs are optional in the sweep; in the ridden-distance search the claimed set is required exactly.',
            "Overlap levels: O0 no section station on the route, O1 shares a station, O2 shares a segment, O3 contains "
            "the route's own first or last station.  Headline = 'ends' (O0-O2).",
            "'grey' = 尾久問題 instances (outside the article wording, reported separately, never in headlines).",
            "ltdexp 'tb' = a limited express may be used only on a hop that touches a turn-back section; the rider "
            "pays a limited-express surcharge for it.",
            'Feasible = some first departure 12/31 04:00-16:00 completes the route under the overnight rule; arrivals '
            'after 01/01 24:00 are flagged (arrives_after_midnight).'],
        'feasibility_window': {'first_departure': ['12/31 04:00', '12/31 16:00'], 'overnight_W': [W.W_START, W.W_END],
                               'midnight_abs': MIDNIGHT},
        'generated_from': [rel(FEAS_TB), rel(MATCHES), rel(W.FEAS), rel(RULES), 'out/variant_turnback.json',
                           'data/work/turnback_sweep/ridden_*.json', 'src/schedule.py', 'src/sweep.py',
                           'src/variant_turnback.py (enumerate)'],
        'time_format': '"MM/DD HH:MM" plus *_abs = minutes since 2026-12-31 00:00'},
        'rules': rl, 'counts': counts, 'ladder': A['c'], 'champion_comparison': A['e'],
        'ridden': ridden, 'community': community, 'example': example,
        'caveats': [
            'All results use the ODPT-derived SaturdayHoliday timetable for both days plus the official New-Year night '
            'file; real operations may differ.',
            'Turn-back interpretation follows research/turnback_crosscheck.md section 5; overlap with the own route '
            '(O1/O2) is an assumption the articles do not address; O3 is excluded from the headline.',
            "The 尾久問題 ('grey') instances are outside the wording of the articles and only reported separately.",
            'Compound instances (pre_section, 羽沢横浜国大) are not supported by the scheduler and never used.',
            'Ladder values are exact only where the level champion itself is feasible; otherwise they are lower bounds '
            'from the swept candidate set (best route per pair only).',
            'Feasibility in the sweep allows any arrival inside the two-day timetable; plans arriving after 01/01 24:00 '
            'are flagged and the ridden optimum is also given without them.',
            "turnbacks[].overlap_stations in raw itineraries is not cut to the part ridden; use overlap_level.",
            'Data is for personal use only and not for redistribution.'],
        'validation': val}
    jdump(out, EXPORT)
    log(f"export -> {rel(EXPORT)}; validation pass {val['pass']} fail {val['fail']} ({time.time() - t0:.0f} s)")
    record_time('export', time.time() - t0)
    if val['fail']:
        for x in val['results']:
            if x['exit']:
                log('  FAIL', x['command'], x['output_tail'])


def main():
    global ARGS
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('step', choices=['match', 'sweep', 'ridden', 'report', 'export', 'all'])
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--limit', type=int, default=0)
    ARGS = ap.parse_args()
    W.ARGS = ARGS
    os.makedirs(WORK, exist_ok=True)
    steps = ['match', 'sweep', 'ridden', 'report', 'export'] if ARGS.step == 'all' else [ARGS.step]
    for s in steps:
        t = time.time()
        globals()[f'step_{s}']()
        log(f'[{s}] {time.time() - t:.0f} s')


if __name__ == '__main__':
    main()
