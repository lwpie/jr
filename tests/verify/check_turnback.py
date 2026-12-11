#!/usr/bin/env python3
"""Independent LEGALITY checker for itineraries produced by src/schedule.py with --turnback a|grey.

Independence: from src/schedule.py only the DATA LOADERS (load_network, load_records, load_night, day_sets_for,
load_transfers / Transfers), the HOP_VIA and HOP_VIA_RAILWAY tables, Network.dist_from (shortest distances) and the time helpers are
used.  Rule matching (S1), hop expansion, walk parsing, 'pass' bookkeeping, transfer / overnight checks and all
arithmetic are re-implemented here from the SEMANTICS text; nothing of match_turnbacks / Route / Hops / search /
build_itinerary is imported.

Usage (run from the project root with -I):
  check_turnback.py FILE [FILE ...] --route ROUTE.json [--rules PATH] [-v]
        [--turnback a|grey] [--tb-overlap forbid|ends|allow] [--ltdexp no|tb|all] [--night-extra-stations LIST|none]
  FILE = itinerary JSON ("plan --out"), plans JSON ("departures --out": every plan is checked) or options JSON
  (every option's itinerary and robust_x2 itinerary).  Settings default to the "flags" block stored in the JSON.
  Exit status 0 = every itinerary legal and arithmetically right, 1 = at least one violation.

Checks (letters as in the verification task):
  a  every leg is a real train: the record train_id ("@+1440" = day-1 instance; cancelled instances and trains of
     another day set are rejected; linked next/prev records with the same junction station are followed) calls at
     'from' exactly at dep and afterwards at 'to' exactly at arr
  b  every hop between consecutive calls is expanded to the stations really ridden (HOP_VIA_RAILWAY path for the
     train's railway, else HOP_VIA path, else the shortest path; all shortest paths are tried if it is not
     unique); the concatenation over all legs must be the route R (riding order) with zero or more excursions inserted: J, z1..zm, z(m-1)..z1, J for an excursion (j, z1..zk) that
     this file's own matcher derives from the rules file (both directions, '^'/'$', overlap policy, grade set, one
     excursion per (j, z1): any > pass, a > grey, longer), each excursion at most once, at most one per junction,
     and the turn (apex) must be a change of train (never on board across the direction change)
  c  kind 'pass': the train entering the section or the train leaving it runs through J without calling there
  d  legs connect (each leg starts where the previous one ended, in time order), every change of train respects
     the minimum transfer time of data/transfer_times.json (first boarding exempt), no wait at a station outside
     the all-night set intersects the overnight window (all-night set = the night file's allnight_stations, loaded
     WITHOUT the engine's overnight-wait policy, + the file's own flags.night_wait_extra (absent = none; each must
     be listed in data/night_wait_extra.json, read by tests/night_policy.py; --night-extra-stations overrides);
     transfer rows: allnight_station and, when present or extra stations apply, night_extra_station); limited expresses: ltdexp 'no' = none, 'all' = any,
     'tb' = every limited-express hop (between two consecutive calls) must touch a turn-back section, i.e. at
     least one of its two ends is a station INSIDE an excursion of the judged reading (not J itself)
  e  turnbacks[], ridden_km, total_km, per-leg km, overlap_stations, from_idx/to_idx, from_off/to_off, tb, tb_part,
     transfers[].off_route / wait / min_required / buffer, turnback_cfg.matched / unsupported, start / end /
     duration are recomputed and compared; also overlap_level (turnbacks[]: of the part ridden J..apex; matched[]:
     of the kept section), max_overlap_level, legs[].ltdexp and ltdexp_legs
  o  overlap policy (S1 tiers, own definition overlap_level()): forbid = every excursion ridden is O0, ends = O0-O2
     (no station of the part ridden is R[0] or R[n-1]), allow = anything
  r  every --tb-require item was ridden out to its apex (S5)
  n  tie-break fields of the overnight-wait policy (if present; older files without them pass): night_extra_use
     recomputed from the legs (waits at an extra station intersecting the window), night_extra_mode consistent with
     it (none / strict-equal: no such wait; from: none starts before night_extra_from)
"""
import argparse, json, os, sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, 'src'))
import schedule as S  # noqa: E402   data loaders, HOP_VIA(_RAILWAY), Network.dist_from, time helpers ONLY
sys.path.insert(0, os.path.join(ROOT, 'tests'))
import night_policy as NP  # noqa: E402   overnight-wait extra stations from the checked file's flags

GRADES = {'off': set(), 'a': {'a'}, 'grey': {'a', 'grey'}}
DEF_RULES = os.path.join(ROOT, 'data/turnback_rules.json')


# ------------------------------------------------------------------------------------------- geometry
class Geo:
    """station graph helpers (own path enumeration; only Network.adj / dist_from are taken from the engine)"""

    def __init__(self, net, hop_via=None, hop_via_railway=None):
        self.net, self.adj = net, net.adj
        self.hop_via = S.HOP_VIA if hop_via is None else hop_via
        # (railway, x, y) -> waypoints: hops whose real path depends on the train's railway (since 2026-12-10; both directions)
        self.hop_via_railway = S.HOP_VIA_RAILWAY if hop_via_railway is None else hop_via_railway
        self._via, self._sp = {}, {}

    def dist(self, x, y):
        if x not in self.adj or y not in self.adj:
            return None
        return self.net.dist_from(x).get(y)

    def all_sp(self, x, y, limit=64):
        """every shortest path x..y (station lists)"""
        k = (x, y)
        if k in self._sp:
            return self._sp[k]
        d = self.net.dist_from(x)
        out = []
        if y in d:
            stack = [[y]]
            while stack and len(out) < limit:
                p = stack.pop()
                u = p[-1]
                if u == x:
                    out.append(p[::-1])
                    continue
                for v, w in self.adj[u].items():
                    if v in d and d[v] + w == d[u]:
                        stack.append(p + [v])
        self._sp[k] = out
        return out

    def via(self, x, y, railway=None):
        """real path of a non-stop hop listed for the train's railway in HOP_VIA_RAILWAY, else in HOP_VIA (either
        direction), else None.  railway None (callers that do not know the train) = HOP_VIA only."""
        hvr = self.hop_via_railway
        rw = railway if railway is not None and ((railway, x, y) in hvr or (railway, y, x) in hvr) else None
        k = (x, y, rw)
        if k not in self._via:
            if rw is not None:
                way, rev = hvr.get((rw, x, y)), False
                if way is None:
                    way, rev = hvr.get((rw, y, x)), True
            else:
                way, rev = self.hop_via.get((x, y)), False
                if way is None:
                    way, rev = self.hop_via.get((y, x)), True
            path = None
            if way is not None and all(s in self.adj and self.adj[s] for s in way):
                path = [way[0]]
                for a, b in zip(way, way[1:]):
                    sp = self.all_sp(a, b)
                    if len(sp) != 1:
                        raise ValueError(f'HOP_VIA {way}: shortest path {a}..{b} is not unique')
                    path += sp[0][1:]
                if rev:
                    path = path[::-1]
            self._via[k] = path
        return self._via[k]

    def real_paths(self, x, y, railway=None):
        """the station sequences a train hop x -> y (of a train of `railway`) may really have ridden"""
        v = self.via(x, y, railway)
        return [v] if v is not None else self.all_sp(x, y)

    def km10(self, path):
        return sum(self.adj[a][b] for a, b in zip(path, path[1:]))

    def slice_ok(self, W, cum, a, b, railway=None):
        """S3: the walk slice W[a..b] is what a train hop W[a] -> W[b] (of a train of `railway`) rides"""
        v = self.via(W[a], W[b], railway)
        if v is not None:
            return W[a:b + 1] == v
        d = self.dist(W[a], W[b])
        return d is not None and cum[b] - cum[a] == d


# ------------------------------------------------------------------------------------------- S1 matcher (own)
def overlap_level(R, J, zs):
    """policy S1 tier of one excursion out of J over the section stations zs = [z1..zm] (ridden to the apex zm)
    on the route R:  3 = one of z1..zm is R[0] or R[n-1];  else 2 = a section edge (J,z1), (z1,z2), .., (z_{m-1},z_m)
    is also an edge of R (adjacent in R, either order);  else 1 = some z_i is a station of R;  else 0"""
    if R[0] in zs or R[-1] in zs:
        return 3
    route_edges = {frozenset(p) for p in zip(R, R[1:])}
    path = [J] + list(zs)
    if any(frozenset(p) in route_edges for p in zip(path, path[1:])):
        return 2
    if set(zs) & set(R):
        return 1
    return 0


OVERLAPS = ('forbid', 'ends', 'allow')
MAX_LEVEL = {'forbid': 0, 'ends': 2, 'allow': 3}


def match_excursions(R, geo, rules, mode, overlap, disable=()):
    """-> (excursions, unsupported iids, dropped iids).  excursion = dict(iid, iids, rule_id, article, kind, grade,
    j, junction, section [J, z1..zk] (after the overlap cut), overlap_stations, dz[m] = km10 J..z_m,
    levels[m] = overlap level of the part J..z_m (levels[0] = 0), full_section (before the cut))
    overlap: forbid = cut before the first section station that lies on R, ends = cut before the first section
    station equal to R[0] or R[n-1], allow = no cut; nothing left -> dropped"""
    if overlap not in OVERLAPS:
        raise ValueError(f'overlap {overlap!r}')
    n = len(R)
    pos = {s: i for i, s in enumerate(R)}
    grades = GRADES[mode]
    disable = set(disable or ())
    cand, unsupported, dropped = [], [], []
    for rule in rules['rules']:
        if rule['grade'] not in grades:
            continue
        for inst in rule['instances']:
            if inst['iid'] in disable or rule['id'] in disable:
                continue
            pat = list(inst['pattern'])
            head = bool(pat) and pat[0] == '^'
            tail = bool(pat) and pat[-1] == '$'
            core = [s for s in pat if s not in ('^', '$')]
            L = len(core)
            hit = False
            for i in range(0, n - L + 1):
                sl = R[i:i + L]
                if sl == core:                       # forward: first core station at i, last at i+L-1
                    if (not head or i == 0) and (not tail or i + L - 1 == n - 1):
                        hit = True
                if sl == core[::-1]:                 # reversed: first core station at i+L-1, last at i
                    if (not head or i + L - 1 == n - 1) and (not tail or i == 0):
                        hit = True
            if not hit:
                continue
            sec = list(inst['section'])
            J = inst['junction']
            if sec[0] != J or J not in pos:
                raise ValueError(f'{inst["iid"]}: junction/section inconsistent')
            for a, b in zip(sec, sec[1:]):
                if b not in geo.adj.get(a, {}):
                    raise ValueError(f'{inst["iid"]}: section stations {a}-{b} not adjacent')
            if 'pre_section' in inst or 'pre_junction' in inst:
                unsupported.append(inst['iid'])      # compound: optional, must never be used silently
                continue
            full = list(sec)
            stop_at = set(pos) if overlap == 'forbid' else {R[0], R[-1]} if overlap == 'ends' else set()
            cut = len(sec)
            for m in range(1, len(sec)):
                if sec[m] in stop_at:
                    cut = m
                    break
            sec = sec[:cut]
            if len(sec) < 2:
                dropped.append(inst['iid'])
                continue
            ov = [s for s in sec[1:] if s in pos]
            levels = [0] + [overlap_level(R, J, sec[1:m + 1]) for m in range(1, len(sec))]
            assert max(levels) <= MAX_LEVEL[overlap] and (overlap != 'forbid' or not ov), (inst['iid'], levels)
            dz = [0]
            for a, b in zip(sec, sec[1:]):
                dz.append(dz[-1] + geo.adj[a][b])
            cand.append({'iid': inst['iid'], 'iids': [inst['iid']], 'rule_id': rule['id'],
                         'article': rule.get('article'), 'kind': rule['kind'], 'grade': rule['grade'], 'j': pos[J],
                         'junction': J, 'section': sec, 'overlap_stations': ov, 'dz': dz, 'levels': levels,
                         'full_section': full})
    best = {}
    own = {e['iid']: e['section'] for e in cand}
    for e in cand:                                   # one per (j, z1): any > pass, a > grey, longer
        key = (e['j'], e['section'][1])
        rank = (0 if e['kind'] == 'any' else 1, 0 if e['grade'] == 'a' else 1, -(len(e['section']) - 1))
        if key not in best:
            best[key] = (rank, e, [e['iid']])
        else:
            r0, e0, ids = best[key]
            ids.append(e['iid'])
            if rank < r0:
                best[key] = (rank, e, ids)
    out = []
    for key in sorted(best):
        rank, e, ids = best[key]
        e = dict(e)
        e['iids'] = ids
        e['own'] = {i: own[i] for i in ids}
        out.append(e)
    return out, unsupported, dropped


# ------------------------------------------------------------------------------------------- timetable index
class TT:
    """records per day set with next/prev links (same day set, junction station equal)"""

    def __init__(self, day_sets):
        self.sets = []
        for records, off, tag in day_sets:
            byid = {}
            for r in records:
                if len(r['stops']) >= 2:
                    byid[r['id']] = r
            nxt = defaultdict(set)
            for r in byid.values():
                for x in r['next']:
                    if x in byid:
                        nxt[r['id']].add(x)
                for x in r['prev']:
                    if x in byid:
                        nxt[x].add(r['id'])
            links = {}
            for a, bs in nxt.items():
                ok = sorted(b for b in bs if byid[a]['stops'][-1][0] == byid[b]['stops'][0][0])
                if ok:
                    links[a] = ok
            self.sets.append((byid, off, tag, links))


def is_ltd(r):
    return 'LimitedExpress' in (r['type'] or '')


def parse_tid(tid):
    if '@+' in tid:
        base, off = tid.rsplit('@+', 1)
        return base, int(off)
    return tid, 0


def resolve_leg(tt, leg, allow_ltdexp):
    """-> list of solutions; a solution = list of hops (x, y, dep_abs, arr_abs, record) from leg.from@dep to leg.to@arr
    staying on one physical train"""
    base, off = parse_tid(leg['train_id'])
    sols = []
    for byid, o, tag, links in tt.sets:
        if o != off or base not in byid:
            continue
        r0 = byid[base]
        for i, (sid, a, d) in enumerate(r0['stops'][:-1]):
            if sid != leg['from'] or d + off != leg['dep_abs']:
                continue
            stack = [(r0, i, [])]
            while stack:
                r, k0, hops = stack.pop()
                st = r['stops']
                hops = list(hops)
                done = False
                for k in range(k0, len(st) - 1):
                    hops.append((st[k][0], st[k + 1][0], st[k][2] + off, st[k + 1][1] + off, r))
                    if st[k + 1][0] == leg['to'] and st[k + 1][1] + off == leg['arr_abs']:
                        sols.append(hops)
                        done = True
                        break
                    if st[k + 1][1] + off > leg['arr_abs']:
                        done = True
                        break
                if done:
                    continue
                for b in links.get(r['id'], ()):
                    rb = byid[b]
                    if not allow_ltdexp and (is_ltd(r) != is_ltd(rb)):
                        pass                              # the limited-express check reports it
                    if rb['stops'][0][2] + off >= st[-1][1] + off:
                        stack.append((rb, 0, hops))
    return sols


# ------------------------------------------------------------------------------------------- walk parsing
def parse_walk(A, R, excs):
    """every way to read the station walk A as R with excursions inserted
    -> list of parses; parse = list of (exc, m, jb) with jb = walk index of J before the excursion"""
    n, N = len(R), len(A)
    by_j = defaultdict(list)
    for e in excs:
        by_j[e['j']].append(e)
    out = []
    stack = [(0, 0, False, ())]
    if not A or A[0] != R[0]:
        return out
    seen = set()
    while stack and len(out) < 8:
        wi, ri, after, used = stack.pop()
        key = (wi, ri, after, tuple((id(e), m, jb) for e, m, jb in used))
        if key in seen:
            continue
        seen.add(key)
        if wi == N - 1:
            if ri == n - 1:
                out.append(list(used))
            continue
        if ri + 1 < n and A[wi + 1] == R[ri + 1]:
            stack.append((wi + 1, ri + 1, False, used))
        if not after:
            for e in by_j.get(ri, ()):
                if any(u[0] is e for u in used):
                    continue
                z = e['section']
                for m in range(1, len(z)):
                    seq = z[1:m + 1] + z[m - 1::-1] if m > 1 else [z[1], z[0]]
                    if A[wi + 1:wi + 1 + len(seq)] == seq:
                        stack.append((wi + len(seq), ri, True, used + ((e, m, wi),)))
    return out


def walk_kinds(A, R, used):
    """per walk index: ('main', i) | ('out', e, m) | ('apex', e, m) | ('back', e, m) | ('j2', e)"""
    kinds = []
    ri = 0
    um = {jb: (e, m) for e, m, jb in used}
    wi = 0
    kinds.append(('main', 0))
    while wi < len(A) - 1:
        if wi in um and kinds[wi][0] == 'main':
            e, m = um[wi]
            for q in range(1, m):
                kinds.append(('out', e, q))
            kinds.append(('apex', e, m))
            for q in range(m - 1, 0, -1):
                kinds.append(('back', e, q))
            kinds.append(('j2', e))
            wi += 2 * m
        else:
            ri += 1
            kinds.append(('main', ri))
            wi += 1
    return kinds


# ------------------------------------------------------------------------------------------- the checker
INSIDE = ('out', 'apex', 'back')           # walk kinds of the stations inside an excursion (J itself is not)


class Ctx:
    """everything a check needs: net, day_sets, transfers, all-night set, window, rules, config"""

    def __init__(self, net, day_sets, transfers, A, w_start, w_end, rules, mode, overlap, allow_ltdexp=False,
                 require=(), disable=(), hop_via=None, ltdexp=None, extra=None):
        """ltdexp: 'no' | 'tb' | 'all' (default: 'all' if allow_ltdexp else 'no'); extra = the overnight-wait extra
        stations included in A (only used for the night_extra_station field check; None = not checked)"""
        self.geo = Geo(net, hop_via)
        self.day_sets = day_sets
        self.tt = TT(day_sets)
        self.tr, self.A, self.ws, self.we = transfers, set(A), w_start, w_end
        self.extra = None if extra is None else set(extra)
        self.rules, self.mode, self.overlap = rules, mode, overlap
        self.ltdexp = ltdexp if ltdexp else ('all' if allow_ltdexp else 'no')
        if self.ltdexp not in ('no', 'tb', 'all'):
            raise ValueError(f'ltdexp {self.ltdexp!r}')
        self.allow_ltdexp = self.ltdexp == 'all'
        self.require, self.disable = list(require or ()), list(disable or ())


def r10(x):
    return int(round(x * 10))


def check_itinerary(it, R, ctx, label='', strict_fields=True):
    """-> dict(ok, errors [str], warnings [str], info {...}).  R = route stations in RIDING order.
    strict_fields=False: only legality (a-d, r) is checked (for itineraries not produced by the engine)."""
    E, Wn = [], []
    geo = ctx.geo
    info = {}

    def err(s):
        E.append(f'{label}{s}')

    excs, unsupported, dropped = match_excursions(R, geo, ctx.rules, ctx.mode, ctx.overlap, ctx.disable)
    # S5: required excursions end at the required apex
    req = []
    for item in ctx.require:
        iid, _, apex = item.partition('@')
        e = next((x for x in excs if iid in x['iids']), None)
        if e is None:
            err(f'[r] required instance {iid} does not match this route / config')
            continue
        own_end = e['own'][iid][-1]
        apex = apex or own_end
        if apex not in e['section'][1:]:
            err(f'[r] required apex {apex} not in the section of {iid}')
            continue
        req.append((e, apex))
    info['matched'] = excs
    info['unsupported'] = unsupported
    if not it.get('feasible', True) or 'legs' not in it:
        return {'ok': not E, 'errors': E, 'warnings': Wn, 'info': info, 'feasible': False}
    legs = it['legs']
    # ---- a: every leg is a real train
    leg_hops = []
    for k, l in enumerate(legs):
        sols = resolve_leg(ctx.tt, l, ctx.allow_ltdexp)
        if not sols:
            err(f'[a] leg {k}: train {l["train_id"]} does not call at {l["from"]} {S.fmt(l["dep_abs"])} and then at '
                f'{l["to"]} {S.fmt(l["arr_abs"])} (unknown / cancelled / wrong day / wrong times)')
            leg_hops.append(None)
            continue
        if len(sols) > 1:
            Wn.append(f'{label}leg {k}: {len(sols)} ways to ride {l["train_id"]}; using the first')
        leg_hops.append(sols[0])
        for x, y, d, a, r in sols[0]:
            if is_ltd(r) and ctx.ltdexp == 'no':
                err(f'[d] leg {k}: limited express {r["id"]}')
        if strict_fields:
            if l.get('n_stops') is not None and l['n_stops'] != len(sols[0]):
                err(f'[e] leg {k}: n_stops {l["n_stops"]} != {len(sols[0])}')
            rails = []
            for h in sols[0]:
                sr = S.short_rail(h[4]['railway'])
                if not rails or rails[-1] != sr:
                    rails.append(sr)
            if l.get('railway') is not None and l['railway'] != '→'.join(rails):
                err(f'[e] leg {k}: railway {l["railway"]} != {"→".join(rails)}')
    if any(h is None for h in leg_hops):
        return {'ok': False, 'errors': E, 'warnings': Wn, 'info': info, 'feasible': True}
    # ---- d: legs connect
    if legs[0]['from'] != R[0]:
        err(f'[d] first leg starts at {legs[0]["from"]}, route starts at {R[0]}')
    if legs[-1]['to'] != R[-1]:
        err(f'[d] last leg ends at {legs[-1]["to"]}, route ends at {R[-1]}')
    for k in range(len(legs) - 1):
        a, b = legs[k], legs[k + 1]
        if a['to'] != b['from']:
            err(f'[d] leg {k} ends at {a["to"]} but leg {k + 1} starts at {b["from"]}')
        wait = b['dep_abs'] - a['arr_abs']
        ra, rb = leg_hops[k][-1][4]['railway'], leg_hops[k + 1][0][4]['railway']
        need = ctx.tr.get(b['from'], ra, rb)
        if wait < need:
            err(f'[d] transfer {k} at {b["from"]}: wait {wait} < minimum {need} ({ra} -> {rb})')
        if a['arr_abs'] < ctx.we and b['dep_abs'] > ctx.ws and b['from'] not in ctx.A:
            err(f'[d] transfer {k}: waiting at {b["from"]} (not all-night) {S.fmt(a["arr_abs"])}-'
                f'{S.fmt(b["dep_abs"])} intersects the overnight window')
        if strict_fields and 'transfers' in it:
            t = it['transfers'][k]
            exp = {'sid': b['from'], 'arrive_abs': a['arr_abs'], 'depart_abs': b['dep_abs'], 'wait_min': wait,
                   'min_required': need, 'buffer_min': wait - need, 'allnight_station': b['from'] in ctx.A}
            if ctx.extra is not None and (ctx.extra or 'night_extra_station' in t):
                exp['night_extra_station'] = b['from'] in ctx.extra
            for f, v in exp.items():
                if t.get(f) != v:
                    err(f'[e] transfer {k}: {f} = {t.get(f)!r}, expected {v!r}')
    # ---- n: the tie-break fields of the overnight-wait policy (absent in older files: not checked)
    if strict_fields:
        for e in night_extra_errors(it, legs, R, ctx):
            err(f'[n] {e}')
    # ---- b: the stations really ridden
    # alternative (walk, call indices, leg spans) if a shortest path is not unique
    walks = [([R[0]] if legs[0]['from'] == R[0] else [legs[0]['from']], {0}, [])]
    for k, hops in enumerate(leg_hops):
        new = []
        for A_, calls, spans in walks:
            cur = [(list(A_), set(calls))]
            start = len(A_) - 1
            for x, y, d, a, r in hops:
                paths = geo.real_paths(x, y, r['railway'])
                if not paths:
                    err(f'[b] leg {k}: no path {x}..{y} in the station graph')
                    cur = []
                    break
                if len(paths) > 1:
                    Wn.append(f'{label}leg {k}: hop {x}-{y} has {len(paths)} shortest paths; all tried')
                nxt = []
                for A2, c2 in cur:
                    if A2[-1] != x:
                        continue
                    for p in paths:
                        A3 = A2 + p[1:]
                        nxt.append((A3, c2 | {len(A3) - 1}))
                cur = nxt[:64]
            for A2, c2 in cur:
                new.append((A2, c2, spans + [(start, len(A2) - 1)]))
        walks = new[:64]
        if not walks:
            err(f'[b] leg {k}: the legs do not form a connected walk')
            break
    good = []
    for A_, calls, spans in walks:
        for used in parse_walk(A_, R, excs):
            good.append((A_, calls, spans, used))
    if not good:
        if walks:
            A_ = walks[0][0]
            # locate the first deviation for the message
            i = 0
            while i < min(len(A_), len(R)) and A_[i] == R[i]:
                i += 1
            err(f'[b] the stations ridden are not the route with allowed excursions inserted (first deviation from '
                f'the plain route at walk index {i}: ...{"-".join(A_[max(0, i - 2):i + 4])}; route there '
                f'...{"-".join(R[max(0, i - 2):i + 3])})')
        return {'ok': False, 'errors': E, 'warnings': Wn, 'info': info, 'feasible': True}
    # judge every parse; accept if one of them is fully legal
    verdicts = []
    for A_, calls, spans, used in good:
        e2 = []
        kinds = walk_kinds(A_, R, used)
        ends = {b for a, b in spans}
        js = [e['j'] for e, m, jb in used]
        if len(set(js)) != len(js):
            e2.append('[b] two excursions at one junction')
        for e, m, jb in used:
            ap, ja = jb + m, jb + 2 * m
            if ap not in ends:
                e2.append(f'[b] excursion {e["iid"]}: the turn at {A_[ap]} is not a change of train (on board across '
                          f'the direction change)')
            if e['kind'] == 'pass':
                p_in = jb not in calls                # the entering train runs through J (jb = 0 is a call)
                p_out = ja not in calls
                if not (p_in or p_out):
                    e2.append(f'[c] pass-excursion {e["iid"]}: both the entering and the leaving train call at '
                              f'{e["junction"]}')
        for e, apex in req:
            hit = [(x, m) for x, m, jb in used if x is e]
            if not hit:
                e2.append(f'[r] required excursion {e["iid"]} not ridden')
            elif e['section'][hit[0][1]] != apex:
                e2.append(f'[r] required excursion {e["iid"]} turned at {e["section"][hit[0][1]]}, not {apex}')
        # every train hop (between two consecutive calls) as walk indices
        hop_spans = []                                # (leg, hop index in the leg, walk index a, walk index b, record)
        cs = sorted(calls)
        for k, (s_, e_) in enumerate(spans):
            pts = [c for c in cs if s_ <= c <= e_]
            assert len(pts) == len(leg_hops[k]) + 1, 'calls / hops out of step'
            for hi, (a_, b_) in enumerate(zip(pts, pts[1:])):
                hop_spans.append((k, hi, a_, b_, leg_hops[k][hi][4]))
        shapes = defaultdict(int)
        for k, hi, a_, b_, r in hop_spans:
            ka, kb = kinds[a_], kinds[b_]
            ina, inb = ka[0] in INSIDE, kb[0] in INSIDE
            if is_ltd(r):
                shapes['ltd_hops'] += 1
                if ctx.ltdexp == 'tb' and not (ina or inb):
                    e2.append(f'[d] leg {k}: limited-express hop {A_[a_]}->{A_[b_]} ({r["id"]}) does not touch a '
                              f'turn-back section (ltdexp tb)')
            if ina and inb and ka[1] is not kb[1]:
                shapes['chain'] += 1                  # one hop from inside a section into a later section
                shapes['chain_ltd'] += is_ltd(r)
            if ka[0] == 'j2' and inb:
                shapes['j2in'] += 1                   # from J after an excursion into a later section
                shapes['j2in_onboard'] += hi > 0
        # overlap policy (S1 tiers), judged on the stations really ridden
        lvls = []
        for e, m, jb in used:
            lv = overlap_level(R, A_[jb], A_[jb + 1:jb + m + 1])
            lvls.append(lv)
            if lv > MAX_LEVEL[ctx.overlap]:
                e2.append(f'[o] excursion {e["iid"]}@{A_[jb + m]}: overlap level {lv} not allowed with overlap='
                          f'{ctx.overlap}')
            if lv != e['levels'][m]:
                e2.append(f'[o] excursion {e["iid"]}: level by walk {lv} != level by matcher {e["levels"][m]}')
        verdicts.append((e2, A_, calls, spans, used, kinds, hop_spans, dict(shapes), lvls))
    verdicts.sort(key=lambda v: len(v[0]))
    e2, A_, calls, spans, used, kinds, hop_spans, shapes, lvls = verdicts[0]
    for s in e2:
        err(s)
    if len(good) > 1:
        Wn.append(f'{label}{len(good)} readings of the walk; judged the best one')
    cumA = [0]
    for a, b in zip(A_, A_[1:]):
        cumA.append(cumA[-1] + geo.adj[a][b])
    total10 = geo.km10(R)
    extra10 = sum(2 * e['dz'][m] for e, m, jb in used)
    if cumA[-1] != total10 + extra10:
        err(f'[e] walk length {cumA[-1]} != route {total10} + extras {extra10}')
    info.update({'walk': A_, 'used': [(e['iid'], e['section'][m]) for e, m, jb in used], 'ridden10': cumA[-1],
                 'total10': total10, 'arr': legs[-1]['arr_abs'], 'dep': legs[0]['dep_abs'],
                 'spans': spans, 'calls': sorted(calls), 'parse': [(e['iid'], m, jb) for e, m, jb in used],
                 'shapes': shapes, 'levels': lvls, 'max_level': max(lvls, default=0),
                 'rail_out': [h[-1][4]['railway'] for h in leg_hops]})
    if not strict_fields:
        return {'ok': not E, 'errors': E, 'warnings': Wn, 'info': info, 'feasible': True}

    # ---- e: arithmetic and reported fields
    def want(name, got, exp):
        if got != exp:
            err(f'[e] {name} = {got!r}, expected {exp!r}')

    def idx_of(w):
        kd = kinds[w]
        return kd[1] if kd[0] == 'main' else kd[1]['j']

    def off_of(w):
        return kinds[w][0] in ('out', 'apex', 'back')
    rngs = [(e, jb, jb + m, jb + 2 * m) for e, m, jb in used]
    exp_tb_legs = defaultdict(list)
    for k, (l, (wa, wb)) in enumerate(zip(legs, spans)):
        if 'km' in l:
            if r10(l['km']) != cumA[wb] - cumA[wa]:
                err(f'[e] leg {k}: km {l["km"]} != ridden {(cumA[wb] - cumA[wa]) / 10}')
        want(f'leg {k} from_idx', l.get('from_idx'), idx_of(wa))
        want(f'leg {k} to_idx', l.get('to_idx'), idx_of(wb))
        want(f'leg {k} from_off', l.get('from_off'), off_of(wa))
        want(f'leg {k} to_off', l.get('to_off'), off_of(wb))
        touched, parts = [], set()
        for e, jb, ap, ja in rngs:
            if wa < ja and wb > jb:
                touched.append(e)
                exp_tb_legs[e['iid']].append(k)
                if wa < ap:
                    parts.add('out')
                if wb > ap:
                    parts.add('back')
        want(f'leg {k} tb', l.get('tb'), '+'.join(e['iid'] for e in touched) if touched else None)
        want(f'leg {k} tb_part', l.get('tb_part'), (parts.pop() if len(parts) == 1 else 'link') if parts else None)
        want(f'leg {k} ltdexp', l.get('ltdexp'), any(is_ltd(h[4]) for h in leg_hops[k]))
        for f, t in (('dep', l['dep_abs']), ('arr', l['arr_abs'])):
            if l.get(f) is not None and l[f] != S.fmt(t):
                err(f'[e] leg {k}: {f} string {l[f]} != {S.fmt(t)}')
    for k, t in enumerate(it.get('transfers', [])):
        want(f'transfer {k} off_route', t.get('off_route'), off_of(spans[k + 1][0]))
    want('total_km', r10(it.get('total_km', -1)), total10)
    want('ridden_km', r10(it.get('ridden_km', -1)), cumA[-1])
    want('ltdexp_legs', it.get('ltdexp_legs'), sum(1 for hs in leg_hops if any(is_ltd(h[4]) for h in hs)))
    want('max_overlap_level', it.get('max_overlap_level'), max(lvls, default=0))
    exp_tbs = []
    for e, m, jb in sorted(used, key=lambda u: (u[0]['j'], u[0]['section'][1])):
        exp_tbs.append({'iid': e['iid'], 'rule_id': e['rule_id'], 'article': e['article'], 'kind': e['kind'],
                        'grade': e['grade'], 'junction': e['junction'], 'junction_idx': e['j'],
                        'apex': e['section'][m], 'out_km': e['dz'][m] / 10, 'extra_km': 2 * e['dz'][m] / 10,
                        'overlap_stations': e['overlap_stations'], 'overlap_level': e['levels'][m],
                        'legs': exp_tb_legs[e['iid']]})
    got_tbs = it.get('turnbacks')
    if got_tbs is None:
        err('[e] no turnbacks[] in the itinerary')
    else:
        if len(got_tbs) != len(exp_tbs):
            err(f'[e] turnbacks: {[t["iid"] for t in got_tbs]} != {[t["iid"] for t in exp_tbs]}')
        else:
            for g, x in zip(got_tbs, exp_tbs):
                for f, v in x.items():
                    gv = g.get(f)
                    if f in ('out_km', 'extra_km'):
                        gv, v = r10(gv), r10(v)
                    if gv != v:
                        err(f'[e] turnbacks[{x["iid"]}].{f} = {g.get(f)!r}, expected {x[f]!r}')
    cfg = it.get('turnback_cfg')
    if cfg is None:
        err('[e] no turnback_cfg')
    else:
        want('turnback_cfg.mode', cfg.get('mode'), ctx.mode)
        want('turnback_cfg.overlap', cfg.get('overlap'), ctx.overlap)
        got_m = [{f: m_.get(f) for f in ('iid', 'junction', 'junction_idx', 'section', 'kind', 'grade',
                                            'overlap_stations', 'overlap_level', 'required')}
                 for m_ in cfg.get('matched', [])]
        # S5: a required section is cut at the apex (overlap_level = level of that part; overlap_stations stay those
        # of the whole kept section - the engine's convention), other excursions at a required junction are dropped
        req_apex = {e['iid']: apex for e, apex in req}
        req_j = {e['j'] for e, apex in req}
        exp_m = []
        for e in excs:
            if e['iid'] in req_apex:
                m_ = e['section'].index(req_apex[e['iid']])
            elif e['j'] in req_j:
                continue
            else:
                m_ = len(e['section']) - 1
            exp_m.append({'iid': e['iid'], 'junction': e['junction'], 'junction_idx': e['j'],
                          'section': e['section'][:m_ + 1], 'kind': e['kind'], 'grade': e['grade'],
                          'overlap_stations': e['overlap_stations'], 'overlap_level': e['levels'][m_],
                          'required': e['iid'] in req_apex})
        key = lambda x: (x['junction_idx'], x['section'][1] if len(x['section']) > 1 else '')
        if sorted(got_m, key=key) != sorted(exp_m, key=key):
            err(f'[e] turnback_cfg.matched {got_m} != own matcher {exp_m}')
        want('turnback_cfg.unsupported', sorted(cfg.get('unsupported', [])), sorted(unsupported))
    if 'start' in it:
        want('start', (it['start'].get('sid'), it['start'].get('abs')), (legs[0]['from'], legs[0]['dep_abs']))
        want('end', (it['end'].get('sid'), it['end'].get('abs')), (legs[-1]['to'], legs[-1]['arr_abs']))
        want('duration_min', it.get('duration_min'), legs[-1]['arr_abs'] - legs[0]['dep_abs'])
        want('n_legs', it.get('n_legs'), len(legs))
    return {'ok': not E, 'errors': E, 'warnings': Wn, 'info': info, 'feasible': True}


NIGHT_MODES = ('none', 'strict-equal', 'from', 'full')


def night_extra_errors(it, legs, R, ctx):
    """night_extra_use / night_extra_mode / night_extra_from of an itinerary (rule 5 of src/schedule.py, tie-break)
    recomputed from its legs: use = every wait at an extra station (ctx.extra) that intersects the window; mode none
    and strict-equal -> no such wait (none: also no extra station among the route stations R), from -> every such
    wait starts at night_extra_from or later.  Files without the fields pass."""
    out = []
    if 'night_extra_use' not in it and 'night_extra_mode' not in it:
        return out
    xs = ctx.extra or set()
    want = []
    for a, b in zip(legs, legs[1:]):
        s, t0, t1 = b['from'], a['arr_abs'], b['dep_abs']
        if s in xs and t0 < ctx.we and t1 > ctx.ws:
            want.append({'station': s, 'arr': S.fmt(t0), 'dep': S.fmt(t1), 'arr_abs': t0, 'dep_abs': t1,
                         'minutes_inside_W': min(t1, ctx.we) - max(t0, ctx.ws)})
    if it.get('night_extra_use') != want:
        out.append(f'night_extra_use {it.get("night_extra_use")!r} != recomputed from the legs {want!r}')
    m = it.get('night_extra_mode')
    if m not in NIGHT_MODES:
        out.append(f'night_extra_mode {m!r} not one of {NIGHT_MODES}')
    if m in ('none', 'strict-equal') and want:
        out.append(f'night_extra_mode {m} but the plan waits at an extra station inside the window')
    if m == 'none' and any(x in xs for x in R):
        out.append('night_extra_mode none but the route has an extra station')
    if m == 'from':
        tau = it.get('night_extra_from_abs')
        if not isinstance(tau, int) or not ctx.ws < tau < ctx.we or it.get('night_extra_from') != S.fmt(tau):
            out.append(f'night_extra_from {it.get("night_extra_from")!r} / {tau!r} is not a minute inside the window')
        elif any(w['arr_abs'] < tau for w in want):
            out.append('mode from but a wait at an extra station starts before night_extra_from')
        if not want:
            out.append('mode from but no wait at an extra station inside the window')
    elif 'night_extra_from' in it or 'night_extra_from_abs' in it:
        out.append(f'night_extra_from given with mode {m}')
    return out


# ------------------------------------------------------------------------------------------- real-data context
_DATA = {}


def real_data(calendar='SaturdayHoliday'):
    if calendar not in _DATA:
        _DATA[calendar] = (S.load_network(), S.load_records(calendar))
    return _DATA[calendar]


def real_ctx(flags, rules_path=None, mode=None, overlap=None, require=None, disable=None, ltdexp=None,
             transfers=None, night_extra=None):
    """Ctx from a schedule.py 'flags' block (+ overrides); transfer table = `transfers`, else flags 'transfers'
    (files written with --transfers), else the default table; overnight-wait extra stations = `night_extra` (list),
    else flags 'night_wait_extra' (absent = none), each listed in data/night_wait_extra.json"""
    net, recs = real_data(flags.get('calendar', 'SaturdayHoliday'))
    days = flags.get('days', 2)
    A, extra = set(), []
    if flags.get('allnight', True):
        path = flags.get('allnight_file') or os.path.relpath(S.DEF_ALLNIGHT, ROOT)
        an, A, cancels = S.load_night(os.path.join(ROOT, path), extra=None)    # announced set only (loader)
        extra = NP.extra_stations(flags, night_extra)
        bad = [x for x in extra if x not in net.adj]
        if bad:
            raise ValueError(f'overnight-wait extra station(s) not in the network: {bad}')
        A = set(A) | set(extra)
        day_sets = S.day_sets_for(recs, days, an, cancels)
    else:
        day_sets = S.day_sets_for(recs, days)
    tp = transfers or flags.get('transfers')
    tp = os.path.join(ROOT, tp) if tp else S.DEF_TRANSFERS
    tr = S.load_transfers(tp, flags.get('min_transfer_scale', 1.0), flags.get('default_transfer'))
    rp = rules_path or os.path.join(ROOT, flags.get('tb_rules') or 'data/turnback_rules.json')
    rules = json.load(open(rp, encoding='utf-8'))
    return Ctx(net, day_sets, tr, A, S.pmin(flags.get('w_start', '25:15')), S.pmin(flags.get('w_end', '28:15')),
               rules, mode or flags.get('turnback', 'off'), overlap or flags.get('tb_overlap', 'forbid'),
               False, require if require is not None else flags.get('tb_require', ()),
               disable if disable is not None else flags.get('tb_disable', ()),
               ltdexp=ltdexp or flags.get('ltdexp') or ('all' if flags.get('allow_ltdexp') else 'no'), extra=extra)


def itineraries_of(doc):
    """(label, itinerary) for a plan / departures / options document"""
    if 'plans' in doc:
        return [(f'plan {p.get("start", {}).get("time", k)}: ', p) for k, p in enumerate(doc['plans'])]
    if 'options' in doc:
        out = []
        for k, o in enumerate(doc['options']):
            out.append((f'option {k} itinerary: ', o['itinerary']))
            out.append((f'option {k} robust_x2: ', o['robust_x2']))
        return out
    return [('', doc)]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('files', nargs='+')
    ap.add_argument('--route', required=True)
    ap.add_argument('--rules')
    ap.add_argument('--turnback', choices=['a', 'grey', 'off'])
    ap.add_argument('--tb-overlap', choices=list(OVERLAPS))
    ap.add_argument('--ltdexp', choices=['no', 'tb', 'all'], help='default: flags.ltdexp of the file')
    ap.add_argument('--transfers', help='transfer table file (default: flags.transfers of the file, else '
                                        'data/transfer_times.json); the exported plans files of the profiles '
                                        'record it in flags.transfers')
    ap.add_argument('--night-extra-stations', help=NP.HELP)
    ap.add_argument('-v', action='store_true')
    args = ap.parse_args(argv)
    xo = NP.parse_override(args.night_extra_stations)
    route = json.load(open(args.route, encoding='utf-8'))
    bad = 0
    for f in args.files:
        doc = json.load(open(f, encoding='utf-8'))
        flags = doc.get('flags', {})
        try:
            ctx = real_ctx(flags, args.rules, args.turnback, args.tb_overlap, ltdexp=args.ltdexp,
                           transfers=args.transfers, night_extra=xo)
            f2 = dict(flags)
            f2['min_transfer_scale'] = 2 * flags.get('min_transfer_scale', 1.0)
            ctx2 = real_ctx(f2, args.rules, args.turnback, args.tb_overlap, ltdexp=args.ltdexp,
                            transfers=args.transfers, night_extra=xo)   # robust_x2: x 2
        except ValueError as e:       # e.g. flags.night_wait_extra names a station this tree's policy does not list
            bad += 1
            print(f'{f}: BAD, cannot set up the check: {e}')
            continue
        R = list(route['stations'])
        if doc.get('direction') == 'reverse':
            R = R[::-1]
        n_ok = n_bad = n_inf = 0
        used_all = defaultdict(int)
        for label, it in itineraries_of(doc):
            res = check_itinerary(it, R, ctx2 if 'robust_x2' in label else ctx, label)
            if not res['feasible']:
                n_inf += 1
            for w in res['warnings']:
                if args.v:
                    print('   warning:', w)
            if res['ok']:
                n_ok += 1
                for u in res['info'].get('used', ()):
                    used_all[u] += 1
                if args.v and res['feasible']:
                    print(f'   ok {label}{S.fmt(res["info"]["dep"])} -> {S.fmt(res["info"]["arr"])} '
                          f'used {res["info"]["used"]} levels {res["info"]["levels"]} shapes '
                          f'{res["info"]["shapes"]} ridden {res["info"]["ridden10"] / 10} km')
            else:
                n_bad += 1
                for e in res['errors'][:20]:
                    print('   ERROR', e)
        bad += n_bad
        print(f'{f}: {n_ok} ok ({n_inf} infeasible), {n_bad} BAD; mode={ctx.mode} overlap={ctx.overlap} '
              f'ltdexp={ctx.ltdexp}; ' + (f'night_extra={sorted(ctx.extra)}; ' if ctx.extra else '') +
              f'excursions ridden: {dict(used_all)}')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
