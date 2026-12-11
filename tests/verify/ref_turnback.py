#!/usr/bin/env python3
"""Independent REFERENCE for the earliest arrival with turn-back excursions, and the engine comparison.

Method (nothing of the engine's positions / hop interpretations / labels is used):
  1. own S1 matcher (check_turnback.match_excursions) -> excursions (j, z1..zk)
  2. enumerate EXPLICIT WALKS: per junction either no excursion or one excursion ridden to apex m (every m); the walk
     is R[0..j] + z1..zm + z(m-1)..z1 + J + R[j+1..].  kind 'pass' excursions are enumerated in two variants whose
     union is exactly the legal set: A = "the entering train runs through J" (no hop may depart from the walk index
     of J-before), B = "the leaving train runs through J" (no hop may arrive at the walk index of J-after).
  3. per walk a plain time-ordered scan over the raw records: position = index in the walk; a train hop x -> y is
     usable between walk indices a < b iff the walk slice a..b is what the hop rides (HOP_VIA_RAILWAY path for the
     record's railway, else HOP_VIA path, else length == shortest distance); staying on board = next hop of the same record (or of a next/prev-linked record with the
     same junction station) from the SAME walk index, never at an apex index (out and back are different rides);
     changing = an earlier arrival t at the same walk index with t + min transfer <= dep and the overnight rule
     (wait [t, dep] may intersect the window only at an all-night station); ALL arrival times are kept per
     (walk index, arriving railway) - no dominance trick.
  4. reference arrival = minimum over the walks.
  Since engine change E1-E4 (2026-12-08): the engine is compared with WalkTT mode 'walk' (every hop whose real path
  is a slice of the walk, incl. a hop from J after an excursion into a later section and a chained hop section ->
  later section); overlap 'ends' and the levels O0-O3 come from the own matcher; limited expresses follow
  ltdexp no | tb | all, where 'tb' keeps a limited-express hop only if one of its ends lies strictly inside an
  excursion of the walk.

Usage (project root, -I):
  ref_turnback.py compare ROUTE.json [ROUTE.json ...] [--ndep 8] [--configs a:forbid,a:ends:tb,grey:allow:all,...]
        [--ltdexp no,tb,all] [--require iid@apex,...] [--perwalk N] [--missed N] [--out result.json] [--jobs 8]
        configs = mode:overlap[:ltdexp]; overlap forbid | ends | allow; ltdexp no | tb | all
  ref_turnback.py pick            list the turn-back instances every route file can use (own matcher)
  --night-extra-stations LIST|none: overnight-wait extra stations added to the all-night set of BOTH the engine and
        the reference (default: the stations data/night_wait_extra.json enables, read by tests/night_policy.py;
        each must be listed there)
"""
import argparse, bisect, itertools, json, os, sys, time
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, 'src'))
import check_turnback as C  # noqa: E402
import night_policy as NP   # noqa: E402  (tests/night_policy.py; check_turnback put tests/ on sys.path)
import schedule as S        # noqa: E402  data loaders for the reference; the ENGINE under test for the comparison

INF = 1 << 30


# ------------------------------------------------------------------------------------------- explicit walks
class Walk:
    def __init__(self, R, geo, choice):
        """choice: iterable of (excursion, apex m, variant) with variant None | 'A' | 'B'"""
        by_j = {}
        for e, m, v in choice:
            assert e['j'] not in by_j, 'one excursion per junction'
            by_j[e['j']] = (e, m, v)
        self.W, self.kind = [], []
        self.apex, self.no_dep, self.no_arr = set(), set(), set()
        self.exc = []                       # (excursion, m, variant, jb, apex index, ja)
        for i, s in enumerate(R):
            self.W.append(s)
            self.kind.append(('main', i))
            if i in by_j:
                e, m, v = by_j[i]
                z = e['section']
                jb = len(self.W) - 1
                for q in range(1, m + 1):
                    self.W.append(z[q])
                    self.kind.append(('out' if q < m else 'apex', e['iid'], q))
                ap = len(self.W) - 1
                for q in range(m - 1, 0, -1):
                    self.W.append(z[q])
                    self.kind.append(('back', e['iid'], q))
                self.W.append(z[0])
                self.kind.append(('j2', e['iid'], 0))
                ja = len(self.W) - 1
                self.apex.add(ap)
                if v == 'A':
                    self.no_dep.add(jb)
                elif v == 'B':
                    self.no_arr.add(ja)
                self.exc.append((e, m, v, jb, ap, ja))
        self.cum = [0]
        for a, b in zip(self.W, self.W[1:]):
            self.cum.append(self.cum[-1] + geo.adj[a][b])
        self.name = '+'.join(f'{e["iid"]}@{e["section"][m]}{"/" + v if v else ""}' for e, m, v, *_ in self.exc) \
            or 'plain'
        self.sig = (tuple(self.W), tuple(sorted(self.no_dep)), tuple(sorted(self.no_arr)))


def junction_options(excs, require=()):
    """per junction: list of choices (None | (exc, m, variant)); require = [(iid, apex station or None)]"""
    reqd = {}
    for iid, apex in require:
        e = next((x for x in excs if iid in x['iids']), None)
        if e is None:
            raise ValueError(f'required {iid} does not match')
        apex = apex or e['own'][iid][-1]         # default: far end of the named instance's own (cut) section
        if apex not in e['section'][1:]:
            raise ValueError(f'required apex {apex} not in section of {iid}')
        if e['j'] in reqd:
            raise ValueError('two required excursions at one junction')
        reqd[e['j']] = (e, e['section'].index(apex))
    by_j = defaultdict(list)
    for e in excs:
        by_j[e['j']].append(e)
    opts = []
    for j in sorted(by_j):
        o = []
        if j in reqd:
            e, m = reqd[j]
            o = [(e, m, v) for v in (('A', 'B') if e['kind'] == 'pass' else (None,))]
        else:
            o = [None]
            for e in by_j[j]:
                for m in range(1, len(e['section'])):
                    for v in (('A', 'B') if e['kind'] == 'pass' else (None,)):
                        o.append((e, m, v))
        opts.append(o)
    return opts


def enumerate_walks(R, geo, excs, require=()):
    out = []
    for combo in itertools.product(*junction_options(excs, require)):
        out.append(Walk(R, geo, [c for c in combo if c is not None]))
    return out


# ------------------------------------------------------------------------------------------- per-walk timetable
REF_MODES = ('s3', 'nochain', 'walk')
LTDEXP = ('no', 'tb', 'all')


def ltd_mode(v):
    """False / None -> 'no', True -> 'all', else one of LTDEXP"""
    v = {False: 'no', None: 'no', True: 'all'}.get(v, v)
    if v not in LTDEXP:
        raise ValueError(f'ltdexp {v!r}')
    return v


class WalkTT:
    """the train hops usable on one explicit walk.
    mode 'walk'    : every hop whose real path is a slice of the walk (the pure explicit-walk definition)
    mode 'nochain' : as 'walk', but no single hop from inside one section to inside another section (S3 "chained",
                     optional in the semantics)
    mode 's3'      : the letter of the OLD S3: a hop that ENTERS a section must leave from a main position (S3 E-in:
                     "main p -> O[e,c,m]"); after an excursion (position J2) only M hops exist.  So in addition to
                     'nochain' no hop runs from the J-after index of one excursion into the section of a later one.
    Since engine change E1/E2 the engine is compared with 'walk' (the default).
    allow_ltdexp: 'no' (False) = limited-express records are not used, 'all' (True) = like any train, 'tb' = a
                     limited-express hop is usable only if it touches a turn-back section of THIS walk: at least one
                     of its two ends is a walk index strictly inside an excursion (J-before < index < J-after)."""

    def __init__(self, walk, tt, geo, allow_ltdexp=False, mode='walk'):
        self.walk = walk
        lx = ltd_mode(allow_ltdexp)
        W, cum = walk.W, walk.cum
        rng_of = {}
        for e, m, v, jb, ap, ja in walk.exc:
            for x in range(jb + 1, ja):
                rng_of[x] = jb

        def enters_ok(a, b):
            if mode == 'walk' or b not in rng_of or a > rng_of[b]:
                return True                    # not a hop that enters a section from outside
            if mode == 'nochain':
                return a not in rng_of
            return walk.kind[a][0] == 'main'
        idx = defaultdict(list)
        for i, s in enumerate(W):
            idx[s].append(i)
        cache = {}
        conns = []                      # (dep, arr, a, b, set index, record id, stop index)
        self.last_k, self.rail, self.links, self.offs = {}, {}, [], []
        for si, (byid, off, tag, links) in enumerate(tt.sets):
            self.links.append(links)
            self.offs.append(off)
            for r in byid.values():
                ltd = C.is_ltd(r)
                if ltd and lx == 'no':
                    continue
                st = r['stops']
                self.last_k[(si, r['id'])] = len(st) - 1
                self.rail[(si, r['id'])] = r['railway']
                for k in range(len(st) - 1):
                    x, y = st[k][0], st[k + 1][0]
                    rw = r['railway'] if ((r['railway'], x, y) in geo.hop_via_railway or
                                          (r['railway'], y, x) in geo.hop_via_railway) else None   # railway-specific path
                    pr = cache.get((x, y, rw))
                    if pr is None:
                        pr = cache[(x, y, rw)] = [(a, b) for a in idx.get(x, ()) for b in idx.get(y, ())
                                                  if a < b and a not in walk.no_dep and b not in walk.no_arr
                                                  and geo.slice_ok(W, cum, a, b, rw) and enters_ok(a, b)]
                    for a, b in pr:
                        if ltd and lx == 'tb' and a not in rng_of and b not in rng_of:
                            continue                   # a limited express on the plain route: not with 'tb'
                        conns.append((st[k][2] + off, st[k + 1][1] + off, a, b, si, r['id'], k))
        conns.sort()
        self.conns = conns
        self.deps = [c[0] for c in conns]
        self.single_pass = all(c[1] > c[0] for c in conns)
        self.first_deps = sorted({c[0] for c in conns if c[2] == 0})


def ref_search(wt, P, d0=None, latest=None, init=None, min_dep=None):
    """P = (transfers, all-night set, w_start, w_end).
    first boarding at walk index 0 with d0 <= dep <= latest (latest None = d0), or init = (walk index, t, railway)
    and only departures >= min_dep.  -> (earliest arrival at the last walk index | None, legs)"""
    tr, A, ws, we = P
    walk = wt.walk
    W = walk.W
    last = len(W) - 1
    conns = wt.conns
    arrs = {}                 # walk index -> railway -> sorted [(t, conn index)]
    aboard = {}               # (set, record, stop index, walk index) -> conn that carried the rider there
    reached = {}              # conn index -> (parent conn or -1, how)
    best, best_c = None, None
    if init is not None:
        arrs[init[0]] = {init[2]: [(init[1], -1)]}
        lo = bisect.bisect_left(wt.deps, min_dep)
    else:
        if latest is None:
            latest = d0
        lo = bisect.bisect_left(wt.deps, d0)
    changed = True
    while changed:
        changed = False
        for ci in range(lo, len(conns)):
            dep, arr, a, b, si, rid, k = conns[ci]
            if best is not None and dep >= best:
                break
            if ci in reached:
                continue
            par = None
            key = (si, rid, k, a)
            if key in aboard and a not in walk.apex:
                par = (aboard[key], 'ride')
            elif a == 0 and init is None:
                if d0 <= dep <= latest:
                    par = (-1, 'first')
            else:
                L = arrs.get(a)
                if L:
                    st = W[a]
                    rc = wt.rail[(si, rid)]
                    free = st in A or dep <= ws
                    for rl, lst in L.items():
                        i = bisect.bisect_right(lst, (dep - tr.get(st, rl, rc), INF)) - 1
                        if i < 0:
                            continue
                        if free or lst[i][0] >= we:
                            par = (lst[i][1], 'board')
                            break
            if par is None:
                continue
            reached[ci] = par
            changed = True
            aboard[(si, rid, k + 1, b)] = ci
            if k + 1 == wt.last_k[(si, rid)]:
                for nb in wt.links[si].get(rid, ()):
                    aboard[(si, nb, 0, b)] = ci
            bisect.insort(arrs.setdefault(b, {}).setdefault(wt.rail[(si, rid)], []), (arr, ci))
            if b == last and (best is None or arr < best):
                best, best_c = arr, ci
        if wt.single_pass:
            break
    if best is None:
        return None, None
    chain = []
    c = best_c
    while c is not None and c >= 0:
        chain.append(c)
        c = reached[c][0]
    chain.reverse()
    legs = []
    for c in chain:
        dep, arr, a, b, si, rid, k = conns[c]
        if legs and reached[c][1] == 'ride':
            legs[-1].update({'to': W[b], 'arr_abs': arr, 'wb': b})
            legs[-1]['recs'].append(rid)
        else:
            off = wt.offs[si]
            legs.append({'from': W[a], 'to': W[b], 'dep_abs': dep, 'arr_abs': arr, 'wa': a, 'wb': b,
                         'train_id': rid + (f'@+{off}' if off else ''), 'recs': [rid]})
    return best, legs


# ------------------------------------------------------------------------------------------- parallel evaluation
_G = {}


def _walk_task(args):
    wi, deps, inits = args
    walk = _G['walks'][wi]
    wt = WalkTT(walk, _G['tt'], _G['geo'], _G['allow_ltdexp'], _G['mode'])
    out = {'first_deps': wt.first_deps, 'n_conns': len(wt.conns), 'res': {}, 'init': {}}
    for d in deps:
        out['res'][d] = ref_search(wt, _G['P'], d0=d)
    for key, (idx, t, rail, min_dep) in inits.items():
        out['init'][key] = ref_search(wt, _G['P'], init=(idx, t, rail), min_dep=min_dep)[0]
    return wi, out


def eval_walks(walks, tt, geo, P, deps, allow_ltdexp=False, jobs=8, inits=None, mode='walk'):
    """-> {walk index: {'first_deps', 'res': {d: (arr, legs)}, 'init': {...}}}"""
    _G.update({'walks': walks, 'tt': tt, 'geo': geo, 'P': P, 'allow_ltdexp': allow_ltdexp, 'mode': mode})
    tasks = [(i, list(deps), (inits or {}).get(i, {})) for i in range(len(walks))]
    if jobs > 1 and len(tasks) > 1:
        import multiprocessing as mp
        with mp.get_context('fork').Pool(min(jobs, len(tasks))) as pool:
            got = pool.map(_walk_task, tasks, chunksize=1)
    else:
        got = [_walk_task(t) for t in tasks]
    return dict(got)


# ------------------------------------------------------------------------------------------- engine under test
def engine_setup(stations, reverse, net, day_sets, P, mode, overlap, rules, require=(), disable=(), rid='x',
                 allow_ltdexp=False):
    tb = S.TBConfig(mode, overlap, rules, require, disable)
    rt = S.Route(stations, net, rid, reverse, tb=tb)
    H = S.Hops(rt, day_sets, allow_ltdexp)
    EP = S.Params(P[0], P[2], P[3], P[1])
    return H, EP


def engine_plan(H, EP, d):
    res = S.search(H, EP, d, latest_board=d)
    return res['best'], S.build_itinerary(H, EP, res, keep_rails=True)


def spread_items(xs, n):
    if len(xs) <= n:
        return list(xs)
    return [xs[round(i * (len(xs) - 1) / max(1, n - 1))] for i in range(n)]


def spread(xs, n):
    xs = sorted(xs)
    if n <= 0:
        return []
    if len(xs) <= n:
        return xs
    if n == 1:
        return [xs[len(xs) // 2]]
    return sorted({xs[round(i * (len(xs) - 1) / (n - 1))] for i in range(n)})


def parse_configs(text):
    """'a:forbid,grey:allow:tb' -> [(mode, overlap, ltdexp)]; ltdexp defaults to 'no'"""
    out = []
    for c in text.split(','):
        p = c.split(':')
        mode, overlap, lx = p[0], p[1], (p[2] if len(p) > 2 else 'no')
        if mode not in ('a', 'grey') or overlap not in C.OVERLAPS or lx not in LTDEXP:
            raise ValueError(f'config {c!r}')
        out.append((mode, overlap, lx))
    return out


def matched_key(excs_engine, excs_own):
    """comparable (engine matched[], own excursions) incl. overlap level of the kept section and merged iids"""
    gm = sorted((m['junction_idx'], m['iid'], tuple(m['section']), m['kind'], m['grade'],
                 tuple(m['overlap_stations']), m.get('overlap_level'), tuple(sorted(m['iids'])))
                for m in excs_engine)
    xm = sorted((e['j'], e['iid'], tuple(e['section']), e['kind'], e['grade'], tuple(e['overlap_stations']),
                 e['levels'][-1], tuple(sorted(e['iids']))) for e in excs_own)
    return gm, xm


def compare_route(path, reverse, configs, ndep, perwalk, missed, jobs, data, log=print, require=(),
                  ref_mode='walk'):
    """engine vs reference for one route / direction; configs = [(mode, overlap, ltdexp)]; require = ['iid@apex']
    applied to every config (engine: --tb-require; reference: only walks riding exactly that).  -> result dict"""
    net, day_sets, tr, A, ws, we, rules, rules_path = data
    geo = C.Geo(net)
    tt = C.TT(day_sets)
    P = (tr, A, ws, we)
    route = json.load(open(path, encoding='utf-8'))
    R = list(route['stations'])[::-1] if reverse else list(route['stations'])
    rid = route.get('id', os.path.basename(path))
    tag = f'{rid} {"rev" if reverse else "fwd"}'
    require = list(require or ())
    req = [(x.partition('@')[0], x.partition('@')[2] or None) for x in require]
    out = {'route': rid, 'reverse': reverse, 'configs': {}, 'mismatches': [], 'n_compared': 0, 'n_feasible': 0,
           'n_perwalk': 0, 'n_missed': 0, 'illegal': [], 'matcher_diff': [], 'n_checked_legal': 0,
           'require': require, 'ref_mode': ref_mode, 'shapes': defaultdict(int), 'skipped': []}
    eng, exc_cfg, walk_idx, walks = {}, {}, {}, []
    dep_pool = set()
    live = []
    for cfg in configs:
        mode, overlap, lx = cfg
        cfgname = ':'.join(cfg)
        excs, unsup, dropped = C.match_excursions(R, geo, rules, mode, overlap)
        try:
            H, EP = engine_setup(route['stations'], reverse, net, day_sets, P, mode, overlap, rules_path, require,
                                 rid=rid, allow_ltdexp=lx)
        except ValueError as ex:
            # the only legitimate reason: a required instance does not match / was cut away in this config
            mine = all(any(iid in e['iids'] for e in excs) for iid, _ in req)
            (out['mismatches'] if mine else out['skipped']).append(
                {'kind': 'engine setup', 'config': cfgname, 'error': str(ex), 'own_matcher_has_required': mine})
            continue
        live.append(cfg)
        eng[cfg] = (H, EP)
        exc_cfg[cfg] = excs
        if not require:                       # own matcher vs the engine's matched list (with S5 the checker does it)
            gm, xm = matched_key(H.route.tb_info['matched'], excs)
            if gm != xm or sorted(H.route.tb_info['unsupported']) != sorted(unsup) or \
                    sorted(d['iid'] for d in H.route.tb_info['dropped']) != sorted(dropped):
                out['matcher_diff'].append({'config': cfgname, 'engine': gm, 'own': xm})
        ws_ = enumerate_walks(R, geo, excs, req)
        ids = []
        for w in ws_:
            k = next((i for i, x in enumerate(walks) if x.sig == w.sig), None)
            if k is None:
                walks.append(w)
                k = len(walks) - 1
            ids.append(k)
        walk_idx[cfg] = ids
        # departures: feasible ones (engine profile) + others, spread over the day
        cand = sorted({H.dep[h] for h in H.by_from[0]})
        n_st, n_ok, pairs, pareto = S.profile(H, EP, 0, INF, jobs)
        feas = sorted({d for d, a in pairs})
        infeas = [d for d in cand if d not in set(feas)]
        nf = min(len(feas), max(ndep - 2, (ndep * 3) // 4))
        pick = set(spread(feas, nf)) | set(spread(infeas, ndep - nf))
        if ndep >= 1000:
            pick = set(cand)
        dep_pool |= pick
        out['configs'][cfgname] = {
            'matched': [f'{e["iid"]}@{e["j"]}:{"-".join(e["section"])}:O{e["levels"][-1]}' for e in excs],
            'unsupported': unsup, 'dropped': dropped, 'n_walks': len(ws_), 'n_first_deps': len(cand),
            'n_feasible_deps': len(feas), 'engine_first_deps': cand,
            'first_feasible': S.fmt(feas[0]) if feas else None, 'last_feasible': S.fmt(feas[-1]) if feas else None,
            'best_arrival': S.fmt(min(a for d, a in pairs)) if pairs else None}
    deps = sorted(dep_pool)
    t0 = time.time()
    ref = {}                                  # ltdexp -> walk index -> results
    for lx in sorted({c[2] for c in live}):
        need = sorted({i for c in live if c[2] == lx for i in walk_idx[c]})
        got = eval_walks([walks[i] for i in need], tt, geo, P, deps, allow_ltdexp=lx, jobs=jobs, mode=ref_mode)
        ref[lx] = {need[k]: v for k, v in got.items()}
    log(f'  {tag}: {len(walks)} distinct walks x {len(deps)} departures x {len(ref)} ltdexp modes, reference '
        f'({ref_mode}) {time.time() - t0:.1f}s')
    for cfg in live:
        mode, overlap, lx = cfg
        H, EP = eng[cfg]
        cfgname = ':'.join(cfg)
        ids = walk_idx[cfg]
        rf = ref[lx]
        ctx = C.Ctx(net, day_sets, tr, A, ws, we, rules, mode, overlap, require=require, ltdexp=lx)
        # first-departure sets
        rfd = sorted(set().union(*[set(rf[i]['first_deps']) for i in ids]))
        efd = out['configs'][cfgname].pop('engine_first_deps')
        if rfd != efd:
            out['mismatches'].append({'kind': 'first-departure set', 'config': cfgname,
                                      'only_engine': sorted(set(efd) - set(rfd)),
                                      'only_ref': sorted(set(rfd) - set(efd))})
        used_count = defaultdict(int)
        shp = defaultdict(int)
        for d in deps:
            eb, it = engine_plan(H, EP, d)
            rb, rw = None, None
            for i in ids:
                a = rf[i]['res'][d][0]
                if a is not None and (rb is None or a < rb):
                    rb, rw = a, i
            out['n_compared'] += 1
            if eb is not None:
                out['n_feasible'] += 1
                res = C.check_itinerary(it, R, ctx)
                out['n_checked_legal'] += 1
                if not res['ok']:
                    out['illegal'].append({'config': cfgname, 'dep': d, 'who': 'engine', 'errors': res['errors'][:8]})
                for u in res['info'].get('used', ()):
                    used_count[f'{u[0]}@{u[1]}'] += 1
                for k_, v_ in (res['info'].get('shapes') or {}).items():
                    if v_:
                        shp[k_] += 1                   # number of engine plans with that shape
            if rb is not None:
                rres = C.check_itinerary({'feasible': True, 'legs': rf[rw]['res'][d][1]}, R, ctx,
                                         strict_fields=False)
                if not rres['ok']:
                    out['illegal'].append({'config': cfgname, 'dep': d, 'who': 'reference', 'walk': walks[rw].name,
                                           'errors': rres['errors'][:8]})
            if eb != rb:
                mm = {'kind': 'arrival', 'config': cfgname, 'dep': d, 'dep_s': S.fmt(d), 'engine': eb, 'ref': rb,
                      'engine_s': S.fmt(eb), 'ref_s': S.fmt(rb), 'ref_walk': walks[rw].name if rw is not None else None,
                      'repro': f'.venv/bin/python -I src/schedule.py plan {os.path.relpath(path, ROOT)}'
                               f'{" --reverse" if reverse else ""} --turnback {mode} --tb-overlap {overlap} '
                               f'--ltdexp {lx} --start {S.hm(d)} --latest-board {S.hm(d)}'
                               + (f' --tb-require {",".join(require)}' if require else '')}
                if rb is not None and (eb is None or rb < eb):
                    mm['better'] = 'reference'
                    mm['better_legal'] = rres['ok']
                    mm['ref_legs'] = [{k: l[k] for k in ('from', 'to', 'dep_abs', 'arr_abs', 'train_id')}
                                      for l in rf[rw]['res'][d][1]]
                else:
                    mm['better'] = 'engine'
                    mm['better_legal'] = res['ok']
                    mm['engine_used'] = res['info'].get('used')
                out['mismatches'].append(mm)
        out['configs'][cfgname]['excursions_ridden_by_engine'] = dict(used_count)
        out['configs'][cfgname]['plans_with_shape'] = dict(shp)
        for k_, v_ in shp.items():
            out['shapes'][k_] += v_
    out['shapes'] = dict(out['shapes'])
    # ---- per-walk comparison through --tb-require / --tb-disable (the last config only)
    if perwalk and live and not require:
        cfg = live[-1]
        mode, overlap, lx = cfg
        excs = exc_cfg[cfg]
        pw_deps = spread([d for d in deps], perwalk)
        groups = defaultdict(list)                 # choice without variant -> walk indices
        for i in walk_idx[cfg]:
            w = walks[i]
            groups[tuple((e['iid'], e['section'][m]) for e, m, v, *_ in w.exc)].append(i)
        for choice, ids in sorted(groups.items()):
            chosen = {iid for iid, _ in choice}
            rq = [f'{iid}@{apex}' for iid, apex in choice]
            disable = [x for e in excs if e['iid'] not in chosen for x in e['iids']]
            try:
                H, EP = engine_setup(route['stations'], reverse, net, day_sets, P, mode, overlap, rules_path,
                                     rq, disable, rid, allow_ltdexp=lx)
            except ValueError as ex:
                out['mismatches'].append({'kind': 'per-walk setup', 'choice': list(choice), 'error': str(ex)})
                continue
            ctx = C.Ctx(net, day_sets, tr, A, ws, we, rules, mode, overlap, require=rq, disable=disable, ltdexp=lx)
            for d in pw_deps:
                eb, it = engine_plan(H, EP, d)
                rb = min((ref[lx][i]['res'][d][0] for i in ids if ref[lx][i]['res'][d][0] is not None), default=None)
                out['n_perwalk'] += 1
                out['n_perwalk_feasible'] = out.get('n_perwalk_feasible', 0) + (eb is not None)
                if eb is not None:
                    res = C.check_itinerary(it, R, ctx)
                    if not res['ok']:
                        out['illegal'].append({'config': f'{":".join(cfg)} require={rq} disable={disable}',
                                               'dep': d, 'who': 'engine', 'errors': res['errors'][:8]})
                if eb != rb:
                    out['mismatches'].append({
                        'kind': 'per-walk arrival', 'config': ':'.join(cfg), 'require': rq,
                        'disable': disable, 'dep': d, 'dep_s': S.fmt(d), 'engine': eb, 'ref': rb,
                        'engine_s': S.fmt(eb), 'ref_s': S.fmt(rb)})
    # ---- 'if the booked train is missed' / latest departures (continue_best from a standing position)
    if missed and live:
        cfg = live[-1]
        mode, overlap, lx = cfg
        H, EP = eng[cfg]
        excs = exc_cfg[cfg]
        ctx = C.Ctx(net, day_sets, tr, A, ws, we, rules, mode, overlap, require=require, ltdexp=lx)
        todo, plain_ = [], []
        for d in deps:
            eb, it = engine_plan(H, EP, d)
            if eb is None:
                continue
            res = C.check_itinerary(it, R, ctx)
            if not res['ok']:
                continue
            (todo if res['info'].get('used') else plain_).append((d, res))
        todo = (spread_items(todo, missed) + spread_items(plain_, missed))[:missed]
        full = []
        for d, res in todo:
            plan = S.plan_for(H, EP, d)
            S.full_slack(H, EP, plan)
            full.append((d, plan, res))
        todo = full
        compare_missed(todo, R, geo, tt, P, excs, jobs, out, ':'.join(cfg), mode=ref_mode, ltdexp=lx, require=req)
    return out


def compare_missed(todo, R, geo, tt, P, excs, jobs, out, cfgname, mode='walk', ltdexp='no', require=()):
    """engine if_missed_arrival_abs of every transfer (and, for transfers at section / J2 positions, the
    latest-departure claims of full_slack) vs the reference started from the standing point: all explicit walks
    that agree with the stations ridden so far"""
    allw = enumerate_walks(R, geo, excs, require)
    inits = defaultdict(dict)
    meta = {}
    for d, plan, res in todo:
        A_, spans, calls = res['info']['walk'], res['info']['spans'], set(res['info']['calls'])
        legs = plan['legs']
        arr = plan['end']['abs']
        for k, t in enumerate(plan['transfers']):
            stand = spans[k][1]
            a, b = legs[k], legs[k + 1]
            rail = res['info']['rail_out'][k]
            prior_calls = {c for c in calls if c <= stand}
            qs = {'miss': b['dep_abs'] + 1}
            special = t.get('off_route') or a.get('tb') or b.get('tb')
            if special:
                qs.update({'same': t['latest_dep_same_arrival_abs'], 'same+1': t['latest_dep_same_arrival_abs'] + 1,
                           'feas': t['latest_dep_feasible_abs'], 'feas+1': t['latest_dep_feasible_abs'] + 1})
            cands = []
            for wi, wk in enumerate(allw):
                if wk.W[:stand + 1] != A_[:stand + 1]:
                    continue
                ok = True
                for e, m, v, jb, ap, ja in wk.exc:
                    if v == 'A' and jb < stand < ja and jb in prior_calls:
                        ok = False          # entered the section on a train that called at J: only B is legal
                if ok:
                    cands.append(wi)
                    for q, md in qs.items():
                        inits[wi][(d, k, q)] = (stand, a['arr_abs'], rail, md)
            meta[(d, k)] = (t, cands, qs, arr, special)
    got = eval_walks(allw, tt, geo, P, [], allow_ltdexp=ltdexp, jobs=jobs, inits=inits, mode=mode)

    def refv(d, k, q, cands):
        return min((got[wi]['init'][(d, k, q)] for wi in cands if got[wi]['init'][(d, k, q)] is not None),
                   default=None)
    for (d, k), (t, cands, qs, arr, special) in meta.items():
        rb = refv(d, k, 'miss', cands)
        out['n_missed'] += 1
        if rb != t['if_missed_arrival_abs']:
            out['mismatches'].append({'kind': 'if-missed', 'config': cfgname, 'dep': d, 'transfer': k,
                                      'sid': t['sid'], 'off_route': t.get('off_route'),
                                      'engine': t['if_missed_arrival_abs'], 'ref': rb})
        if special:
            out['n_slack'] = out.get('n_slack', 0) + 1
            s0, s1 = refv(d, k, 'same', cands), refv(d, k, 'same+1', cands)
            f0, f1 = refv(d, k, 'feas', cands), refv(d, k, 'feas+1', cands)
            bad = []
            if s0 is None or s0 > arr:
                bad.append(f'latest_dep_same_arrival {t["latest_dep_same_arrival_abs"]}: reference arrival {s0} > {arr}')
            if s1 is not None and s1 <= arr:
                bad.append(f'one minute after latest_dep_same_arrival the reference still arrives {s1} <= {arr}')
            if f0 is None:
                bad.append(f'latest_dep_feasible {t["latest_dep_feasible_abs"]}: reference infeasible')
            elif S.fmt(f0) != t['latest_dep_feasible_arrival']:
                bad.append(f'latest_dep_feasible_arrival {t["latest_dep_feasible_arrival"]} != reference {S.fmt(f0)}')
            if f1 is not None:
                bad.append(f'one minute after latest_dep_feasible the reference is still feasible ({f1})')
            for x in bad:
                out['mismatches'].append({'kind': 'full-slack', 'config': cfgname, 'dep': d, 'transfer': k,
                                          'sid': t['sid'], 'off_route': t.get('off_route'), 'what': x})


# ------------------------------------------------------------------------------------------- CLI
_XS = [None]          # --night-extra-stations (None = the policy file's enabled stations)


TURNBACK_JSON = os.path.join(ROOT, 'out/turnback.json')


def recorded_extra(path=TURNBACK_JSON):
    """the overnight-wait extra stations a sweep_turnback output was made with: meta.night_wait_extra of
    out/turnback.json (absent = none, as D3 reads a missing flags.night_wait_extra)"""
    if not os.path.exists(path):
        raise SystemExit(f'{os.path.relpath(path, ROOT)} not found: cannot tell which overnight-wait policy the checked '
                         'results were made with (give --night-extra-stations LIST|none)')
    J = json.load(open(path, encoding='utf-8'))
    return NP.extra_stations({'night_wait_extra': (J.get('meta') or {}).get('night_wait_extra') or []})


def checked_extra(override=None, checked=TURNBACK_JSON):
    """the overnight-wait extra stations a tool that CHECKS stored sweep_turnback results applies (D3): `override`
    (a list from --night-extra-stations) if given; else the list the results record (out/turnback.json
    meta.night_wait_extra, absent = none; the same sweep run wrote data/parquet/feasibility_tb.parquet and the
    ridden_* caches).  If that differs from the stations data/night_wait_extra.json now enables, stop with a clear
    message instead of reporting numeric mismatches.  Call it in the main process before any worker starts."""
    if override is not None:
        return NP.extra_stations({}, override)
    rec = recorded_extra(checked)
    if rec != NP.enabled():
        raise SystemExit(f'{os.path.relpath(checked, ROOT)} was made under overnight-wait extra stations {rec}, '
                         f'but data/night_wait_extra.json now enables {NP.enabled()}: the checked results belong to '
                         f'another policy (rerun the sweep, or check them with --night-extra-stations '
                         f'{",".join(rec) or "none"})')
    return rec


def load_real(flags=None, night_extra=None):
    """night_extra: list of overnight-wait extra stations (default: those the policy file enables, for tools that
    compute both sides themselves; tools that check stored results pass checked_extra())"""
    flags = flags or {}
    net, recs = C.real_data()
    xs = NP.extra_stations({}, NP.enabled() if night_extra is None else night_extra)
    an, A, cancels = S.load_night(S.DEF_ALLNIGHT, extra=xs)
    day_sets = S.day_sets_for(recs, 2, an, cancels)
    tr = S.load_transfers(S.DEF_TRANSFERS, 1.0, None)
    rules = json.load(open(C.DEF_RULES, encoding='utf-8'))
    return net, day_sets, tr, A, S.pmin('25:15'), S.pmin('28:15'), rules, C.DEF_RULES


def cmd_pick(args):
    net, _ = C.real_data()
    geo = C.Geo(net)
    rules = json.load(open(C.DEF_RULES, encoding='utf-8'))
    import glob
    rows = []
    for f in sorted(glob.glob(os.path.join(ROOT, 'out/routes/*.json')) +
                    glob.glob(os.path.join(ROOT, 'out/routes_pairs/*.json'))):
        r = json.load(open(f, encoding='utf-8'))
        if 'stations' not in r:
            continue
        ex, un, dr = C.match_excursions(r['stations'], geo, rules, 'grey', 'allow')
        exf, _, drf = C.match_excursions(r['stations'], geo, rules, 'grey', 'forbid')
        rows.append((os.path.relpath(f, ROOT), [f'{e["iid"]}({"+".join(e["iids"])})@{e["junction"]}' for e in ex],
                     [e['iid'] for e in exf], un))
    for row in rows:
        print(json.dumps(row, ensure_ascii=False))


def cmd_gapscan(args):
    """Where could the letter of S3 (after an excursion only M hops; no chained hop) lose a legal itinerary?
    For every route file and both directions: is there a real train hop that leaves J of one matched excursion
    (or a station inside its section) and arrives inside the section of a LATER excursion, with the route in
    between as its real path?  Also lists routes with two different sections at one junction."""
    import glob
    net, day_sets, tr, A, ws, we, rules, _ = load_real()
    geo = C.Geo(net)
    pairs = defaultdict(int)
    for recs, off, tag in day_sets:
        for r in recs:
            if C.is_ltd(r) and not args.allow_ltdexp:
                continue
            st = r['stops']
            for k in range(len(st) - 1):
                pairs[(st[k][0], st[k + 1][0])] += 1
    by_from = defaultdict(set)
    for x, y in pairs:
        by_from[x].add(y)
    n_routes = n_multi = n_samej = 0
    hits = []
    files = args.routes or sorted(glob.glob(os.path.join(ROOT, 'out/routes/*.json')) +
                                  glob.glob(os.path.join(ROOT, 'out/routes_pairs/*.json')) +
                                  glob.glob(os.path.join(ROOT, 'out/routes_turnback/*.json')) +
                                  glob.glob(os.path.join(ROOT, 'out/routes_variant/*.json')))
    for f in files:
        r = json.load(open(f, encoding='utf-8'))
        if 'stations' not in r or len(r['stations']) < 2 or len(set(r['stations'])) != len(r['stations']):
            continue
        n_routes += 1
        for rev in (False, True):
            R = r['stations'][::-1] if rev else list(r['stations'])
            cum = [0]
            for a, b in zip(R, R[1:]):
                cum.append(cum[-1] + net.adj[a][b])
            excs, _, _ = C.match_excursions(R, geo, rules, 'grey', 'allow')
            if len(excs) < 2:
                continue
            n_multi += 1
            for e1 in excs:
                for e2 in excs:
                    if e1 is e2 or e1['j'] > e2['j']:
                        continue
                    if e1['j'] == e2['j']:
                        n_samej += 1
                        continue
                    j1, j2 = e1['j'], e2['j']
                    mid = R[j1:j2 + 1]
                    for m1 in range(0, len(e1['section'])):          # m1 = 0: boarding / on board at J after e1
                        x = e1['section'][m1]
                        for m2 in range(1, len(e2['section'])):
                            y = e2['section'][m2]
                            if y not in by_from.get(x, ()):
                                continue
                            S_ = e1['section'][m1:0:-1] + mid + e2['section'][1:m2 + 1]
                            via = geo.via(x, y)
                            ok = (S_ == via) if via is not None else (geo.km10(S_) == geo.dist(x, y))
                            if ok:
                                hits.append((os.path.relpath(f, ROOT), 'rev' if rev else 'fwd', e1['iid'], e2['iid'],
                                             x, y, pairs[(x, y)], 'J2->E-in' if m1 == 0 else 'chained'))
    print(f'{n_routes} route files, {n_multi} route directions with >= 2 matched excursions (grey, allow), '
          f'{n_samej} ordered pairs of different sections at ONE junction')
    print(f'hops that the letter of S3 does not offer but the explicit-walk definition would: {len(hits)} '
          f'(route direction, excursion pair, hop)')
    summary = defaultdict(set)
    for h in hits:
        summary[(h[7], h[2], h[3], h[4], h[5])].add(h[0])
    for k, v in sorted(summary.items()):
        print(f'   {k}: {len(v)} route files, e.g. {sorted(v)[:3]}')
    return 0


_D = {}


def _designed_task(job):
    """one turn-back variant route (out/routes_turnback) in one direction, with ALL its designed excursions
    required (iid@apex): engine plan (start 04:00, latest boarding 25:15) vs reference, + legality"""
    path, rev = job
    net, day_sets, tr, A, ws, we, rules, rules_path = _D['data']
    geo, tt = _D['geo'], _D['tt']
    P = (tr, A, ws, we)
    d = json.load(open(path, encoding='utf-8'))
    parts = d['cfg'].split('-')                # 'a-allow' (old files) or 'a-ends-ltd' / 'a-ends-noltd'
    mode, overlap = parts[0], parts[1]
    lx = 'tb' if len(parts) > 2 and parts[2] == 'ltd' else 'no'
    require = [f'{t["iid"]}@{t["apex"]}' for t in d['turnbacks']]
    R = d['stations'][::-1] if rev else list(d['stations'])
    out = {'route': d['id'], 'rev': rev, 'cfg': d['cfg'], 'require': require, 'problems': []}
    try:
        H, EP = engine_setup(d['stations'], rev, net, day_sets, P, mode, overlap, rules_path, require, (), d['id'],
                             allow_ltdexp=lx)
    except ValueError as ex:
        out['problems'].append(f'engine setup: {ex}')
        return out
    res = S.search(H, EP, 240, latest_board=1515)
    it = S.build_itinerary(H, EP, res)
    eb = res['best']
    excs, _, _ = C.match_excursions(R, geo, rules, mode, overlap)
    walks = enumerate_walks(R, geo, excs, [tuple(x.split('@')) for x in require])
    rb, rlegs = None, None
    for w in walks:
        a, legs = ref_search(WalkTT(w, tt, geo, lx), P, d0=240, latest=1515)
        if a is not None and (rb is None or a < rb):
            rb, rlegs = a, legs
    out.update({'engine': eb, 'ref': rb, 'n_walks': len(walks)})
    if eb != rb:
        out['problems'].append(f'arrival: engine {S.fmt(eb)} != reference {S.fmt(rb)}')
    ctx = C.Ctx(net, day_sets, tr, A, ws, we, rules, mode, overlap, require=require, ltdexp=lx)
    if eb is not None:
        chk = C.check_itinerary(it, R, ctx)
        if not chk['ok']:
            out['problems'].append(f'engine itinerary: {chk["errors"][:4]}')
        out['ridden10'] = chk['info'].get('ridden10')
        out['shapes'] = chk['info'].get('shapes')
        out['ltdexp_legs'] = it.get('ltdexp_legs')
        # the earliest plan may ride further (optional) excursions besides the designed ones: they are listed, and
        # the route file's figures are compared for the designed part
        designed = {t['iid'] for t in d['turnbacks']}
        more = [t for t in it.get('turnbacks', []) if t['iid'] not in designed]
        out['extra_excursions'] = [f'{t["iid"]}@{t["apex"]}' for t in more]
        extra10 = sum(C.r10(t['extra_km']) for t in more)
        got_lv = max((t['overlap_level'] for t in it.get('turnbacks', []) if t['iid'] in designed), default=0)
        want_lv = max((t.get('overlap_level', 0) for t in d['turnbacks']), default=0)
        if 'max_overlap_level' in d and got_lv != want_lv:
            out['problems'].append(f'overlap level of the designed excursions {got_lv} != route file {want_lv}')
        want = d['ridden10']
        if (chk['info'].get('ridden10') or 0) - extra10 != want:
            out['problems'].append(f'ridden {chk["info"].get("ridden10")} - extra {extra10} != route file ridden10 {want}')
        if C.r10(it['total_km']) != d['total10']:
            out['problems'].append(f'total_km {it["total_km"]} != route file total10 {d["total10"]}')
    return out


def cmd_designed(args):
    import glob
    import multiprocessing as mp
    data = load_real(night_extra=_XS[0])
    _D.update({'data': data, 'geo': C.Geo(data[0]), 'tt': C.TT(data[1])})
    files = args.routes or sorted(glob.glob(os.path.join(ROOT, 'out/routes_turnback/*.json')))
    jobs = [(f, rev) for f in files for rev in (False, True)]
    with mp.get_context('fork').Pool(args.jobs) as pool:
        res = pool.map(_designed_task, jobs, chunksize=1)
    bad = [r for r in res if r['problems']]
    feas = [r for r in res if r.get('engine') is not None]
    for r in bad[:30]:
        print('PROBLEM', json.dumps(r, ensure_ascii=False)[:900])
    by = defaultdict(lambda: [0, 0])
    for r in res:
        by[r['cfg']][0] += 1
        by[r['cfg']][1] += r.get('engine') is not None
    print('per cfg (route directions, feasible with all designed excursions required):',
          {k: tuple(v) for k, v in sorted(by.items())})
    ex = [r for r in res if r.get('extra_excursions')]
    print(f'{len(ex)} feasible plan(s) also ride an excursion that the route file does not list:',
          sorted({(r['route'], tuple(r['extra_excursions'])) for r in ex})[:12])
    print('feasible plans with a chained hop:', sum(1 for r in res if (r.get('shapes') or {}).get('chain')),
          '; with a limited-express leg:', sum(1 for r in res if r.get('ltdexp_legs')))
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
    print(f'RESULT designed: {len(bad)} problem(s) in {len(res)} route directions ({len(feas)} feasible; every feasible '
          f'itinerary legality-checked, arrival == reference, ridden km of the designed part == route file)')
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['compare', 'pick', 'gapscan', 'designed'])
    ap.add_argument('--allow-ltdexp', action='store_true')
    ap.add_argument('routes', nargs='*')
    ap.add_argument('--ndep', type=int, default=8)
    ap.add_argument('--configs', default='a:forbid,a:ends,a:allow,grey:forbid,grey:ends,grey:allow',
                    help='mode:overlap[:ltdexp],...  (ltdexp no|tb|all, default no)')
    ap.add_argument('--ltdexp', default=None, help="comma list: every config is run with each of these ltdexp modes")
    ap.add_argument('--require', default=None, help='iid@apex,... required in every config (engine and reference)')
    ap.add_argument('--ref-mode', choices=REF_MODES, default='walk')
    ap.add_argument('--perwalk', type=int, default=0, help='per-walk comparison (--tb-require/--tb-disable) at N deps')
    ap.add_argument('--missed', type=int, default=0, help="check 'if missed' arrivals of N plans that ride excursions")
    ap.add_argument('--dirs', default='fwd,rev')
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--out')
    ap.add_argument('--night-extra-stations', help="overnight-wait extra stations (comma list or 'none'; default: "
                                                   'those data/night_wait_extra.json enables)')
    args = ap.parse_args(argv)
    _XS[0] = NP.parse_override(args.night_extra_stations)
    if args.cmd == 'pick':
        return cmd_pick(args)
    if args.cmd == 'gapscan':
        return cmd_gapscan(args)
    if args.cmd == 'designed':
        return cmd_designed(args)
    data = load_real(night_extra=_XS[0])
    print(f'overnight-wait extra stations: {sorted(getattr(data[3], "extra", []))}', flush=True)
    configs = parse_configs(args.configs)
    if args.ltdexp:
        configs = [(m, o, lx) for lx in args.ltdexp.split(',') for m, o, _ in configs]
    require = [x for x in (args.require or '').split(',') if x]
    results = []
    bad = 0
    for path in args.routes:
        for dr in args.dirs.split(','):
            t0 = time.time()
            r = compare_route(path, dr == 'rev', configs, args.ndep, args.perwalk, args.missed, args.jobs, data,
                              require=require, ref_mode=args.ref_mode)
            results.append(r)
            nb = len(r['mismatches']) + len(r['illegal']) + len(r['matcher_diff'])
            bad += nb
            print(f'{r["route"]} {dr}: compared {r["n_compared"]} (engine feasible {r["n_feasible"]}), per-walk '
                  f'{r["n_perwalk"]} (feasible {r.get("n_perwalk_feasible", 0)}), if-missed {r["n_missed"]} (+{r.get("n_slack", 0)} full-slack), legality-checked {r["n_checked_legal"]}; '
                  f'mismatches {len(r["mismatches"])}, illegal {len(r["illegal"])}, matcher diffs '
                  f'{len(r["matcher_diff"])}; plans with new shapes {r["shapes"]}  [{time.time() - t0:.0f}s]')
            for c, v in r['configs'].items():
                print(f'     {c}: matched {v["matched"]} unsupported {v["unsupported"]} dropped {v["dropped"]} walks '
                      f'{v["n_walks"]} first deps {v["n_first_deps"]} feasible {v["n_feasible_deps"]} '
                      f'[{v["first_feasible"]} .. {v["last_feasible"]}, best arrival {v["best_arrival"]}] ridden '
                      f'{v["excursions_ridden_by_engine"]} shapes {v["plans_with_shape"]}')
            for m in r['skipped'][:6]:
                print('     SKIPPED', json.dumps(m, ensure_ascii=False)[:300])
            for m in r['mismatches'][:6]:
                print('     MISMATCH', json.dumps(m, ensure_ascii=False)[:1500])
            for m in r['illegal'][:6]:
                print('     ILLEGAL', json.dumps(m, ensure_ascii=False)[:1500])
            for m in r['matcher_diff'][:3]:
                print('     MATCHER', json.dumps(m, ensure_ascii=False)[:1500])
            sys.stdout.flush()
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as f:
            json.dump(results, f, ensure_ascii=False, indent=1)
    tot = defaultdict(int)
    for r in results:
        for k, v in r['shapes'].items():
            tot[k] += v
    print(f'RESULT: {bad} problem(s) over {sum(r["n_compared"] for r in results)} first-departure comparisons '
          f'({sum(r["n_feasible"] for r in results)} feasible), '
          f'{sum(r["n_perwalk"] for r in results)} per-walk comparisons, {sum(r["n_missed"] for r in results)} '
          f'if-missed comparisons (+{sum(r.get("n_slack", 0) for r in results)} full-slack); engine plans with shape: '
          f'{dict(tot)}; reference mode {args.ref_mode}')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
