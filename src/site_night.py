#!/usr/bin/env python3
"""Overnight-wait reading of the page data (shared by src/build_site_plans.py and src/build_site_turnback.py).

The overnight rule (src/schedule.py rule 5) lets a rider wait during W = 01/01 01:15-04:15 only at an all-night
station.  The all-night set is JR's announced sections plus the enabled stations of this tree's
data/night_wait_extra.json.  The page shows two readings:
  default  拝島 enabled (the main tree; the project owner's judgement, not confirmed by JR)
  strict   no extra station (the mirrored tree variants/strict/, made by src/strict_tree.py)
A builder writes the reading of the tree it runs in; every chain output it reads must record the same policy.

nx (one plan's need of an extra overnight station; the page data contract):
  None                       the plan needs no extra station (engine night_extra_mode 'none' / 'strict-equal', or no
                             policy in force)
  {"m": "from" | "full",     engine night_extra_mode
   "f": minute | None,       night_extra_from (absolute minutes) for "from", None for "full"
   "u": [[st, arr, dep, inW], ...]}   the plan's waits at an extra station that intersect W: station index of the
                             page, arrival at it (= arr of the leg reaching it), departure (= dep of the next leg),
                             minutes inside W
Times are absolute minutes since 2026-12-31 00:00.

Where a chain output does not carry the engine's overnight fields for the plan the page shows (rows of the
feasibility sweep, the 保守 turn-back scenario, the stay-on-board reading of 6の字 + 折返), NightEngine recomputes
that plan with the unchanged engine of this tree (src/schedule.py plan_search, set up exactly as the chain step that
made the row) and checks that it reproduces the recorded arrival.  Nothing is written anywhere.
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POLICY = os.path.join(ROOT, 'data', 'night_wait_extra.json')
W = (25 * 60 + 15, 28 * 60 + 15)        # 01/01 01:15-04:15
# the two readings the page knows (enabled stations of the policy file -> variant name)
VARIANTS = {(): 'strict', ('拝島',): 'default'}
CHAIN_STEPS = ('champion', 'sweep', 'variant_turnback', 'sweep_turnback', 'tadpole_tb', 'profiles')


class NightError(SystemExit):
    pass


def tree_policy(root=ROOT):
    """sorted enabled stations of <root>/data/night_wait_extra.json ([] if the file is missing)"""
    p = os.path.join(root, 'data', 'night_wait_extra.json')
    if not os.path.exists(p):
        return []
    with open(p, encoding='utf-8') as f:
        d = json.load(f)
    out = []
    for e in d.get('stations', []):
        if not isinstance(e.get('station'), str) or not isinstance(e.get('enabled'), bool):
            raise NightError(f'site_night: malformed entry in {p}: {e!r}')
        if e['enabled']:
            out.append(e['station'])
    return sorted(out)


def policy_listed(root=ROOT):
    """every station of the policy file, enabled or not: the stations the two readings differ in (meta.night.extra
    of both readings' files; sorted)"""
    p = os.path.join(root, 'data', 'night_wait_extra.json')
    if not os.path.exists(p):
        return []
    with open(p, encoding='utf-8') as f:
        return sorted(e['station'] for e in json.load(f).get('stations', []))


def variant_of(extra):
    v = VARIANTS.get(tuple(sorted(extra)))
    if v is None:
        raise NightError(f'site_night: the page knows the readings {dict((k, v) for k, v in VARIANTS.items())}; '
                         f'this tree enables {extra}')
    return v


def check_recorded(label, recorded, extra):
    """a chain output's recorded policy (list of station names) must be this tree's"""
    if recorded is None or sorted(recorded) != sorted(extra):
        raise NightError(f'site_night: {label} was computed under the overnight-wait policy {recorded}, '
                         f'this tree applies {extra} (rerun the chain of this tree, or build in the right tree)')


def chain_state(root):
    """<root>/data/work/chain/status.json: every step of src/run_chain.py ended with exit code 0, all under one
    policy and one night file -> (policy list, night-file sha256, end time of the last step 'YYYY-MM-DD HH:MM').
    Raises NightError otherwise."""
    p = os.path.join(root, 'data', 'work', 'chain', 'status.json')
    if not os.path.exists(p):
        raise NightError(f'site_night: no chain status {p} (run src/run_chain.py in that tree)')
    with open(p, encoding='utf-8') as f:
        st = json.load(f).get('steps', {})
    pol, sha, ends = set(), set(), []
    for n in CHAIN_STEPS:
        e = st.get(n)
        if not e or e.get('exit_code') != 0 or not e.get('end'):
            raise NightError(f'site_night: chain step {n} of {root} has not ended with exit code 0 '
                             f'({None if not e else e.get("exit_code")})')
        pol.add(tuple(sorted(e.get('policy_enabled') or [])))
        sha.add(e.get('night_file_sha256'))
        ends.append(e['end'])
    if len(pol) != 1 or len(sha) != 1:
        raise NightError(f'site_night: the chain steps of {root} ran under different policies {pol} or night files {sha}')
    return list(pol.pop()), sha.pop(), max(ends).replace('T', ' ')[:16]


def meta_night(variant, extra_idx, allowed_idx):
    """meta.night of a page-data file (without alt / pp, which the default builders add); extra_idx = page indices
    of the stations the switch is about (policy_listed: the same in both readings); allowed_idx = page indices of
    the extra stations a plan of THIS file may wait at during W (tree_policy: the enabled ones; [] in the strict
    reading).  The page decides what a file allows from 'allowed' (since 2026-12-17)."""
    allowed = sorted(allowed_idx)
    if not set(allowed) <= set(extra_idx):
        raise NightError(f'site_night: allowed extra stations {allowed} are not among the listed ones {list(extra_idx)}')
    if bool(allowed) != (variant == 'default'):
        raise NightError(f'site_night: reading {variant} with allowed extra stations {allowed}')
    return {'variant': variant, 'extra': list(extra_idx), 'allowed': allowed, 'W': list(W)}


def leg_times(legs):
    """[(from, to, dep_abs, arr_abs)] of an engine itinerary's legs"""
    return [(l['from'], l['to'], l['dep_abs'], l['arr_abs']) for l in legs]


def nx_of(it, sidx, extra, legs=None, tag=''):
    """nx of one engine plan dict (keys night_extra_mode / night_extra_use / night_extra_from[_abs]).
    sidx: station name -> page index; extra: this tree's extra stations; legs: leg_times() of the same plan (each
    wait must sit between two of its legs, at the plan's own times) or None when the page data hold no legs."""
    mode = it.get('night_extra_mode')
    use = it.get('night_extra_use') or []
    if not extra:
        if mode is not None or use:
            raise NightError(f'site_night {tag}: overnight fields {mode} {use} in a tree without extra stations')
        return None
    if mode not in ('none', 'strict-equal', 'from', 'full'):
        raise NightError(f'site_night {tag}: night_extra_mode {mode!r} (the chain output predates the tie-break?)')
    if mode in ('none', 'strict-equal'):
        if use:
            raise NightError(f'site_night {tag}: mode {mode} with waits at an extra station {use}')
        return None
    if not use:
        raise NightError(f'site_night {tag}: mode {mode} without any wait at an extra station')
    f = None
    if mode == 'from':
        f = it.get('night_extra_from_abs')
        if f is None:
            raise NightError(f'site_night {tag}: mode from without night_extra_from_abs')
        if not W[0] < f < W[1]:
            raise NightError(f'site_night {tag}: night_extra_from {f} outside W')
    u = []
    for x in use:
        s, a, d, m = x['station'], x['arr_abs'], x['dep_abs'], x['minutes_inside_W']
        if s not in extra:
            raise NightError(f'site_night {tag}: wait at {s}, not an extra station of this tree {extra}')
        if not (a < W[1] and d > W[0]) or m != min(d, W[1]) - max(a, W[0]) or m <= 0:
            raise NightError(f'site_night {tag}: wait {x} does not intersect W as recorded')
        if mode == 'from' and not (d <= W[0] or a >= f):
            raise NightError(f'site_night {tag}: wait {x} breaks its own threshold {f}')
        if legs is not None and not any(legs[j][1] == s and legs[j][3] == a and legs[j + 1][0] == s and legs[j + 1][2] == d
                                        for j in range(len(legs) - 1)):
            raise NightError(f'site_night {tag}: wait {s} {a}-{d} is not between two legs of the plan')
        u.append([sidx[s], a, d, m])
    return {'m': mode, 'f': f, 'u': u}


def earliest(items, dep, arr):
    """the earliest-arrival item (ties: the latest departure, as src/sweep.py picks the representative plan)"""
    return min(items, key=lambda x: (arr(x), -dep(x))) if items else None


class NightEngine:
    """Recomputes plans whose chain output lacks the overnight fields (default reading only).  Each set-up mirrors
    the chain step that made the recorded row; every plan is checked against the recorded arrival."""

    def __init__(self, log=None):
        sys.path.insert(0, os.path.join(ROOT, 'src'))
        import schedule as S
        import sweep as SW
        self.S, self.SW = S, SW
        self.log = log or (lambda *a: print(*a, file=sys.stderr))
        self._C = None
        self.n_plans = 0

    def ctx(self):
        if self._C is None:
            self._C = self.SW.context()          # the sweep's network, day sets and Params (this tree's policy)
        return self._C

    def _plan(self, H, P, d, a, tag):
        S = self.S
        it = S.build_itinerary(H, P, S.plan_search(H, P, d, latest_board=d))
        if not it['feasible'] or it['start']['abs'] != d or it['end']['abs'] != a:
            raise NightError(f'site_night {tag}: recomputed plan {it["start"]["abs"] if it["feasible"] else None}'
                             f'->{it["end"]["abs"] if it["feasible"] else None} != recorded {d}->{a}')
        self.n_plans += 1
        return it

    def sweep_row_plan(self, row):
        """the representative plan of a row of data/parquet/feasibility.parquet (src/sweep.py evaluate: plan_search
        at rep_dep with latest_board = rep_dep on the route file, no turn-backs, no limited expresses)"""
        S, C = self.S, self.ctx()
        r = json.load(open(os.path.join(ROOT, row['route_file']), encoding='utf-8'))
        H = S.Hops(S.Route(r['stations'], C['net'], row['route_id'], row['direction'] == 'rev'), C['ds'])
        it = self._plan(H, C['P'], row['rep_dep'], row['rep_arr'], f"{row['route_id']} {row['direction']}")
        on = it.get('overnight')
        if (on['where'] if on else None) != row['overnight_where'] or it['n_transfers'] != row['n_transfers']:
            raise NightError(f"site_night {row['route_id']} {row['direction']}: recomputed plan differs from the row "
                             f"(overnight {on and on['where']} / {row['overnight_where']}, changes {it['n_transfers']} / "
                             f"{row['n_transfers']})")
        return it

    def turnback_dir(self, route_file, rid, rev, cfg, require, dirsum):
        """every first departure of one direction of a turn-back candidate (src/sweep_turnback.py eval_cand set-up:
        TBConfig(mode, overlap, require, disable)): -> (plan of the earliest arrival, [(dep, arrival FULL, arrival
        STRICT)]).  dirsum = the recorded summary (n_feasible_departures, earliest_arr_abs) it must reproduce."""
        import sweep_turnback as ST
        S, C = self.S, self.ctx()
        mode, ov, lx = ST.CFGS[cfg]
        st = json.load(open(os.path.join(ROOT, route_file), encoding='utf-8'))['stations']
        R = st[::-1] if rev else list(st)
        dis = ST.disable_list(R, C['net'], mode, ov, require)
        rt = S.Route(st, C['net'], rid, rev, tb=S.TBConfig(mode, ov, require=require, disable=dis))
        H, P = S.Hops(rt, C['ds'], lx), C['P']
        _n, _ok, pairs, _par = S.profile(H, P, self.SW.T_FROM, self.SW.T_UNTIL, jobs=1)
        if len(pairs) != dirsum['n_feasible_departures'] or min(a for _, a in pairs) != dirsum['earliest_arr_abs']:
            raise NightError(f'site_night {rid} {cfg}: {len(pairs)} departures / earliest '
                             f'{min(a for _, a in pairs)} != recorded {dirsum}')
        per = []
        for d, a in pairs:
            s = S.search(H, P, d, latest_board=d, tau=P.w_end)['best']      # the strict reading of the same plan
            per.append((d, a, s))
        d, a = min(pairs, key=lambda x: (x[1], -x[0]))
        return self._plan(H, P, d, a, f'{rid} {cfg}'), per

    def tadpole_onboard(self, witness, ltdexp, ob):
        """stay-on-board reading of one 6の字 + 折返 witness (src/variant_tadpole_turnback.py walk_engine / onboard):
        -> (earliest plan, [(dep, arrival FULL, arrival STRICT, plan or None)]) reproducing the recorded ob block;
        the plan (plan_search) is given for the departures that need an extra station (STRICT arrival differs)"""
        import variant_tadpole_turnback as VT
        S = self.S
        st = witness['stations']
        prefix, last = st[:-1], st[-2:]
        req = [c['label'] for c in witness['turnbacks']]
        Hw, Pw, bv, _ncl, _m = VT.walk_engine(VT.sched_args(None, req, ltdexp), prefix, last[1])
        _n, n_ok, pairs, _par = S.profile(Hw, Pw, S.pmin('04:00'), S.pmin('16:00'), 1)
        if [S.fmt(d)[6:] for d, _ in pairs] != ob['feasible_first_departures']:
            raise NightError('site_night tadpole: stay-on-board departures differ from the recorded ones')
        per = []
        for d, a in pairs:
            a_s = S.search(Hw, Pw, d, latest_board=d, tau=Pw.w_end)['best']
            per.append((d, a, a_s, self._plan(Hw, Pw, d, a, f'tadpole onboard {d}') if a_s != a else None))
        best_a = min(a for _, a in pairs)
        best_d = min(d for d, a in pairs if a == best_a)
        it = self._plan(Hw, Pw, best_d, best_a, 'tadpole onboard')
        for l in it['legs']:
            if l['to'] == bv:
                l['to'] = last[1]
        return it, per


LATE_KEYS = ('latest_dep_same_arrival_abs', 'latest_dep_feasible_abs', 'latest_dep_feasible_arrival')


class StrictPlans:
    """The strict partner's chain plan files, read to mark the 'latest departure' analysis of a plan that needs no
    extra station itself: the change after which a later train still works can rely on waiting at an extra station
    (e.g. 'latest still feasible 04:52' implies a night at 拝島).  lx() lists those changes.  Without a strict partner
    (strict reading, --no-alt) every lx is None."""

    def __init__(self, root_strict, root=ROOT):
        self.root_strict, self.root, self.cache, self.n = root_strict, root, {}, 0

    def lx(self, plans_file, p, tag=''):
        """indices of the changes of plan p (a plan of <root>/<plans_file> without nx) whose late values differ from
        the same plan (same first departure) of <root_strict>/<plans_file>; None without a partner or without late
        values; [] when nothing differs"""
        if self.root_strict is None or not p['transfers'] or 'latest_dep_feasible_abs' not in p['transfers'][0]:
            return None
        rel = os.path.relpath(os.path.join(self.root, plans_file), self.root) if os.path.isabs(plans_file) else plans_file
        if rel not in self.cache:
            fn = os.path.join(self.root_strict, rel)
            if not os.path.exists(fn):
                raise NightError(f'site_night {tag}: the strict partner has no {fn}')
            with open(fn, encoding='utf-8') as f:
                self.cache[rel] = {q['start']['abs']: q for q in json.load(f)['plans'] if q.get('feasible')}
        q = self.cache[rel].get(p['start']['abs'])
        if q is None:
            raise NightError(f'site_night {tag}: plan {p["start"]["abs"]} needs no extra station but is missing in the '
                             f'strict partner ({rel})')
        key = lambda t: (t['sid'], t['arrive'], t['depart'])
        if [key(t) for t in p['transfers']] != [key(t) for t in q['transfers']]:
            raise NightError(f'site_night {tag}: plan {p["start"]["abs"]} needs no extra station but its changes differ '
                             f'in the strict partner ({rel})')
        out = [k for k, (x, y) in enumerate(zip(p['transfers'], q['transfers']))
               if any(x.get(K) != y.get(K) for K in LATE_KEYS)]
        for k in out:
            a, b = p['transfers'][k].get('latest_dep_feasible_abs'), q['transfers'][k].get('latest_dep_feasible_abs')
            if a is not None and b is not None and a < b:
                raise NightError(f'site_night {tag}: change {k}: latest feasible departure {a} is earlier than the '
                                 f'strict partner\'s {b}')
        self.n += len(out)
        return out


class Pins:
    """Verified numbers of one builder, one set per reading ('strict' = the numbers published before 2026-12-11,
    'default' = 拝島 allowed).  check() collects every difference; finish() stops the build if there is any, so that
    one run lists them all."""

    def __init__(self, variant, sets, who):
        if variant not in sets:
            raise NightError(f'{who}: no verified numbers for the reading {variant}')
        self.v, self.sets, self.who, self.bad = variant, sets, who, []

    def want(self, name, key=None):
        s = self.sets[self.v][name]
        return s if key is None else s.get(key)

    def check(self, name, key, got):
        w = self.want(name, key)
        if got != w:
            self.bad.append(f'{name}{"" if key is None else " " + str(key)}: data {got!r} != verified ({self.v}) {w!r}')
            return False
        return True

    def finish(self):
        if self.bad:
            raise NightError(f'{self.who}: {len(self.bad)} difference(s) from the verified numbers of the {self.v} '
                             'reading:\n  ' + '\n  '.join(self.bad))
