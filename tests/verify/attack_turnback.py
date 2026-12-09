#!/usr/bin/env python3
"""Synthetic attacks on the turn-back semantics of src/schedule.py: tiny networks + timetables.

  attack_turnback.py hand                       hand-built corner cases with HAND-COMPUTED expectations; engine,
                                                reference (ref_turnback, explicit walks) and legality checker must
                                                all agree.  H* = first round (S0-S6), E1*-E4* = engine change E1-E4:
                                                hop from J after an excursion into a later section, chained hop
                                                section -> later section, overlap 'ends' / levels O0-O3, --ltdexp tb
  attack_turnback.py random [--n 1500] [--seed 1]
                                                randomised differential test.  Two generators (gen_any): the classic
                                                one (random network / rules with '^', '$', reversed patterns, pass /
                                                any, a / grey, duplicates on one (j, z1), compound, overlap links,
                                                HOP_VIA hop / random trains) and gen_multi (2-3 junctions, sections
                                                running back onto the route or entered from both ends, 'stories' of
                                                trains from one section into the next, many limited expresses).
                                                Per case, both directions: {a, grey} x {forbid, ends, allow} with
                                                ltdexp no, plus tb / all (case_configs): matcher incl. overlap
                                                levels, first-departure set, earliest arrival for EVERY first
                                                departure, open search, legality + arithmetic of every itinerary,
                                                departures / options / explain, 'if missed' / full-slack claims,
                                                --tb-require (every apex, every merged iid), --tb-disable
  attack_turnback.py mutants [--n 300] [--jobs 8]
                                                sensitivity of this harness: every textual mutant of the engine
                                                (M* first round, N* for E1-E4) must be detected
  attack_turnback.py checker                    the legality checker alone must reject what mutant engines produce
                                                and tampered / wrong-policy copies of correct itineraries
  attack_turnback.py gap                        the two shapes of the earlier finding F1 (now offered by the engine)
  attack_turnback.py coverage [--n 300]         what the random cases exercise
Run from the project root with -I.  Exit status 0 = no problem (mutants: every mutant detected).
"""
import argparse, os, random, sys, types
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, 'src'))
import check_turnback as C   # noqa: E402
import ref_turnback as RT    # noqa: E402
import schedule as S         # noqa: E402

INF = 1 << 30
REF_MODE = 'walk'          # reference definition the engine is compared with (see ref_turnback.WalkTT)
OVERLAPS = ('forbid', 'ends', 'allow')
SHAPES = defaultdict(int)  # engine plans (checker-verified) per new hop shape, over everything run in this process
GAPS = {'nochain': 0, 'walk': 0, 'compared': 0, 'examples': []}
ENGINE_SRC = os.path.join(ROOT, 'src/schedule.py')


def T(x):
    return S.pmin(x) if isinstance(x, str) else x


# ------------------------------------------------------------------------------------------- engine (or mutant)
MUTANTS = {
    'M1 on board across the reversal at the apex':
        ("return tmp[a][5] == tmp[b][4] and not (tmp[a][9] in outk and tmp[b][9] in backk)",
         "return tmp[a][5] == tmp[b][4]"),
    'M2 pass: copy S may leave on a train stopping at J':
        ("out += [(e.B[c][mx], to, km, HK_EXIT, e.idx) for c in e.copies if not (c == 'S' and py == j)]",
         "out += [(e.B[c][mx], to, km, HK_EXIT, e.idx) for c in e.copies]"),
    'M3 pass: entering at J counts as passing':
        ("c = ('P' if px < j else 'S') if e.kind == 'pass' else '-'", "c = 'P' if e.kind == 'pass' else '-'"),
    'M4 no turn-round at intermediate section stations':
        ("self.twin[O[m]] = B[m]", "pass"),
    'M5 no boarding at J after the excursion (J2 copies missing)':
        ("out.append((e.J2, q, cum[q] - cum[p], HK_J2, e.idx))", "pass"),
    'M6 exit arrives at main j (re-entry / double use possible)':
        ("to = e.J2 if py == j else py", "to = py"),
    'M7 overnight rule uses the junction instead of the section station':
        ("isA = [s in P.A for s in ST]", "isA = [rt.R[rt.pidx[i]] in P.A for i in range(rt.npos)]"),
    'M8 transfer time uses the junction instead of the section station':
        ("sid = ST[i]\n                bh, bs = -1, -INF", "sid = rt.R[rt.pidx[i]]\n                bh, bs = -1, -INF"),
    'M9 arriving at an off-route copy of the last station ends the trip':
        ("if tg[j] and a < best:", "if (tg[j] or ST[j] == rt.R[-1]) and a < best:"),
    'M12 turn-round twin loses the arrival-after-window label':
        ("            if a >= We and a < v[2]:\n                v[2], v[3] = a, c\n        if tg[j] and a < best:",
         "        if tg[j] and a < best:"),
    'M13 overlap=forbid does not cut':
        ("if cfg.overlap == 'forbid':", "if False:"),
    'M14 reversed pattern: ^ checked at the wrong end':
        ("R[i:i + L] == core[::-1] and (not head or i + L - 1 == n - 1) and \\",
         "R[i:i + L] == core[::-1] and (not head or i == 0) and \\"),
    'M15 dedupe prefers the shorter section':
        ("if (e.kind != 'any', e.grade != 'a', -e.k) < (b.kind != 'any', b.grade != 'a', -b.k):",
         "if (e.kind != 'any', e.grade != 'a', e.k) < (b.kind != 'any', b.grade != 'a', b.k):"),
    'M18 required excursion can be skipped':
        ("if self.req_j:\n            out = [h for h in out", "if False:\n            out = [h for h in out"),
    'M19 if-missed start label not copied to the turn-round twin':
        ("lab[twin[ii]] = {ri: list(lab[ii][ri])}", "pass"),
    'M20 extra_km not doubled':
        ("'extra_km': 2 * e.dz[apex] / 10", "'extra_km': e.dz[apex] / 10"),
    'M21 linked records stay on board across the reversal':
        ("if plain or cont(x, y)]", "if True]"),
    'M22 E-in accepted without the real-path check':
        ("if self._ok(x, y, km, lambda: R[px:j + 1] + z[1:my + 1]):", "if True:"),
    'M23 compound instance used silently':
        ("unsupported.append(iid)                 # compound instances are not modelled\n                continue",
         "unsupported.append(iid)"),
    'M24 E-exit accepted without the real-path check':
        ("if self._ok(x, y, km, lambda: z[1:mx + 1][::-1] + R[j:py + 1]):", "if True:"),
    'M25 grey rules used in mode a':
        ("TB_GRADES = {'off': (), 'a': ('a',), 'grey': ('a', 'grey')}",
         "TB_GRADES = {'off': (), 'a': ('a', 'grey'), 'grey': ('a', 'grey')}"),
    'M26 required junction at the route end: main n-1 still a target':
        ("self.targets = [e.J2 for e in req_end] if req_end else \\\n            [n - 1]",
         "self.targets = [n - 1] + [e.J2 for e in req_end] if req_end else \\\n            [n - 1]"),
    'M27 pass copy P and S share the back positions':
        ("B = [None] + [add(e.z[m], e.j, PK_BACK, e.idx, m) for m in range(1, e.k)] + [O[e.k]]\n"
         "                e.O[c], e.B[c] = O, B",
         "B = [None] + [add(e.z[m], e.j, PK_BACK, e.idx, m) for m in range(1, e.k)] + [O[e.k]]\n"
         "                B = e.B.get('P', B) if e.k > 1 else B\n"
         "                e.O[c], e.B[c] = O, B"),
    # ---- engine change E1 (hop from J after an excursion into a later section)
    'N1 E1 missing: no hop from J after an excursion into a later section':
        ("out += [(e1.J2, e.O[c][my], km, HK_IN, e.idx) for e1 in self.exc_at.get(px, ())]", "pass"),
    'N2 E1 also at the same junction (re-entry / two excursions at one junction)':
        ("if px < j:                          # the same hop from J2 of an excursion at px (F1, E1)", "if True:"),
    'N3 E1 enters copy S of a pass excursion although the train runs through its junction':
        ("out += [(e1.J2, e.O[c][my], km, HK_IN, e.idx) for e1 in self.exc_at.get(px, ())]",
         "out += [(e1.J2, e.O['S' if e.kind == 'pass' else c][my], km, HK_IN, e.idx) for e1 in self.exc_at.get(px, ())]"),
    # ---- E2 (chained hop)
    'N4 E2 missing: no chained hop':
        ("if j1 >= j2:\n                        continue", "if True:\n                        continue"),
    'N5 E2 chained hop between two sections of ONE junction':
        ("if j1 >= j2:\n                        continue", "if j1 > j2:\n                        continue"),
    'N6 E2 chained hop accepted without the real-path check':
        ("if self._ok(x, y, km, lambda: e1.z[a:0:-1] + R[j1:j2 + 1] + e2.z[1:b + 1]):", "if True:"),
    'N7 E2 chained hop enters copy S of a pass excursion':
        ("c2 = 'P' if e2.kind == 'pass' else '-'", "c2 = 'S' if e2.kind == 'pass' else '-'"),
    'N8 E2 chained hop only from copy P of a pass excursion':
        ("out += [(e1.B[c][a], e2.O[c2][b], km, HK_CH, e2.idx) for c in e1.copies]",
         "out += [(e1.B[c][a], e2.O[c2][b], km, HK_CH, e2.idx) for c in e1.copies[:1]]"),
    'N9 E2 on board from an out-going hop into a chained hop (reversal at the apex of the first section)':
        ("outk, backk = (HK_IN, HK_OUT, HK_CH), (HK_BACK, HK_EXIT, HK_CH)",
         "outk, backk = (HK_IN, HK_OUT, HK_CH), (HK_BACK, HK_EXIT)"),
    'N10 E2 on board from a chained hop into a back hop (reversal at the apex of the second section)':
        ("outk, backk = (HK_IN, HK_OUT, HK_CH), (HK_BACK, HK_EXIT, HK_CH)",
         "outk, backk = (HK_IN, HK_OUT), (HK_BACK, HK_EXIT, HK_CH)"),
    'N11 E2 chained hop may skip the junction of a required excursion':
        ("out = [h for h in out if not self._blocked(h[0], h[1], h[3], h[4])]",
         "out = [h for h in out if h[3] == HK_CH or not self._blocked(h[0], h[1], h[3], h[4])]"),
    'N12 E1 hop from J after an excursion may skip the junction of a required excursion':
        ("out = [h for h in out if not self._blocked(h[0], h[1], h[3], h[4])]",
         "out = [h for h in out if (h[3] == HK_IN and self.pkind[h[0]] == PK_J2) or "
         "not self._blocked(h[0], h[1], h[3], h[4])]"),
    'N13 E2 output: tb of a chained leg names only the section entered':
        ("for e in ((rt.pexc[H.frm[h]], H.hexc[h]) if kd == HK_CH else (H.hexc[h],)):", "for e in (H.hexc[h],):"),
    'N14 E2 output: tb_part of a chained leg is not link':
        ("if kd in (HK_BACK, HK_EXIT, HK_CH):\n                    parts.add('back')",
         "if kd in (HK_BACK, HK_EXIT):\n                    parts.add('back')"),
    # ---- E3 (overlap ends / levels)
    'N15 E3 ends cuts only before R[0]':
        ("m = next((m for m in range(1, len(z)) if z[m] in (R[0], R[-1])), len(z))",
         "m = next((m for m in range(1, len(z)) if z[m] in (R[0],)), len(z))"),
    'N16 E3 ends cuts only before R[n-1]':
        ("m = next((m for m in range(1, len(z)) if z[m] in (R[0], R[-1])), len(z))",
         "m = next((m for m in range(1, len(z)) if z[m] in (R[-1],)), len(z))"),
    'N17 E3 ends does not cut (= allow)':
        ("elif cfg.overlap == 'ends':", "elif False:"),
    'N18 E3 ends cuts like forbid':
        ("m = next((m for m in range(1, len(z)) if z[m] in (R[0], R[-1])), len(z))",
         "m = next((m for m in range(1, len(z)) if z[m] in pos), len(z))"),
    'N19 E3 level 2 (shared route edge) reported as 1':
        ("lv = max(lv, 3 if p in (0, n - 1) else 2 if q is not None and abs(p - q) == 1 else 1)",
         "lv = max(lv, 3 if p in (0, n - 1) else 1)"),
    'N20 E3 level 2 for any two route stations in a row (not neighbours on the route)':
        ("lv = max(lv, 3 if p in (0, n - 1) else 2 if q is not None and abs(p - q) == 1 else 1)",
         "lv = max(lv, 3 if p in (0, n - 1) else 2 if q is not None else 1)"),
    'N21 E3 level 3 only for the first station of the route':
        ("lv = max(lv, 3 if p in (0, n - 1) else 2 if q is not None and abs(p - q) == 1 else 1)",
         "lv = max(lv, 3 if p == 0 else 2 if q is not None and abs(p - q) == 1 else 1)"),
    'N22 E3 turnbacks[].overlap_level is that of the whole section, not of the part ridden':
        ("'overlap_level': e.ovl[apex], 'legs': ls", "'overlap_level': e.ovl[-1], 'legs': ls"),
    'N23 E3 required section: overlap level not cut at the apex':
        ("self.z, self.dz, self.ovl = self.z[:m + 1], self.dz[:m + 1], self.ovl[:m + 1]",
         "self.z, self.dz = self.z[:m + 1], self.dz[:m + 1]"),
    'N24 E3 max_overlap_level taken from the matched sections':
        ("out['max_overlap_level'] = max((t['overlap_level'] for t in tbs), default=0)",
         "out['max_overlap_level'] = max((t['overlap_level'] for t in rt.tb_info['matched']), default=0)"),
    # ---- E4 (--ltdexp tb)
    'N25 E4 tb = all (limited express usable as a plain hop)':
        ("ip = route.interps_sec if sec_ltd and 'LimitedExpress' in r['type'] else interps", "ip = interps"),
    'N26 E4 tb = no':
        ("skip_ltd = lx == 'no' or (lx == 'tb' and plain)", "skip_ltd = lx in ('no', 'tb')"),
    'N27 E4 tb keeps the J2 copy of a plain hop':
        ("got = self._ics[k] = tuple(h for h in self.interps(x, y) if h[3] in HK_SEC)",
         "got = self._ics[k] = tuple(h for h in self.interps(x, y) if h[3] != HK_M)"),
    'N28 E4 tb on a route without excursions uses limited expresses':
        ("skip_ltd = lx == 'no' or (lx == 'tb' and plain)", "skip_ltd = lx == 'no'"),
    'N29 E4 output: legs[].ltdexp always false':
        ("'ltdexp': any('LimitedExpress' in r['type'] for r in recs),", "'ltdexp': False,"),
    'N30 E4 tb: E-in from J after an excursion not offered to limited expresses':
        ("got = self._ics[k] = tuple(h for h in self.interps(x, y) if h[3] in HK_SEC)",
         "got = self._ics[k] = tuple(h for h in self.interps(x, y) if h[3] in HK_SEC and "
         "not (h[3] == HK_IN and self.pkind[h[0]] == PK_J2))"),
}


def load_engine(mutant=None):
    if mutant is None:
        return S
    src = open(ENGINE_SRC, encoding='utf-8').read()
    old, new = MUTANTS[mutant]
    if src.count(old) != 1:
        raise RuntimeError(f'mutant {mutant}: pattern occurs {src.count(old)} times')
    src = src.replace(old, new)
    m = types.ModuleType('schedule_mut')
    m.__file__ = ENGINE_SRC
    exec(compile(src, ENGINE_SRC + ' [' + mutant + ']', 'exec'), m.__dict__)
    return m


# ------------------------------------------------------------------------------------------- cases
class Case:
    def __init__(self, segs, route, rules, day_sets, tcfg=None, A=(), ws=10 ** 6, we=10 ** 6, hop_via=None,
                 name=''):
        self.segs, self.route, self.rules, self.day_sets = segs, list(route), rules, day_sets
        self.tcfg, self.A, self.ws, self.we = tcfg or {'default': 4}, set(A), ws, we
        self.hop_via, self.name = hop_via or {}, name


def rec(rid, stops, railway='L.A', nxt=(), prv=(), typ='JR-East.Local'):
    return {'id': rid, 'railway': railway, 'type': typ, 'number': rid, 'name': None, 'direction': 'X',
            'dest': stops[-1][0], 'next': list(nxt), 'prev': list(prv),
            'stops': [(s, T(a), T(d)) for s, a, d in stops]}


def rule(iid, pattern, section, kind='any', grade='a', junction=None, **extra):
    inst = {'iid': iid, 'pattern': list(pattern), 'junction': junction or section[0], 'section': list(section),
            'turn_at': 'any'}
    inst.update(extra)
    return {'id': 'r-' + iid, 'article': 'art ' + iid, 'kind': kind, 'grade': grade, 'instances': [inst]}


_REFSIDE = {}                # (case, R, excursion signature, require, ltdexp, mode) -> RefSide


class RefSide:
    """the reference for one (riding order, excursion set, require, ltdexp): explicit walks + memoised searches.
    Shared between configs that match the same excursions (the engine side is always built per config)."""

    def __init__(self, R, geo, tt, P, excs, req, ltdexp, mode):
        self.P = P
        self.walks = RT.enumerate_walks(R, geo, excs, req)
        self.wts = [RT.WalkTT(w, tt, geo, ltdexp, mode=mode) for w in self.walks]
        self.memo = {}

    def search(self, d0, latest):
        k = (d0, latest)
        if k not in self.memo:
            best, legs, wk = None, None, None
            for wt in self.wts:
                a, l = RT.ref_search(wt, self.P, d0=d0, latest=latest)
                if a is not None and (best is None or a < best):
                    best, legs, wk = a, l, wt.walk
            self.memo[k] = (best, legs, wk)
        return self.memo[k]


class Bench:
    """one case, one config: engine objects + reference objects"""

    def __init__(self, ENG, case, mode, overlap, reverse, require=(), disable=(), ltdexp='no'):
        self.ENG, self.case = ENG, case
        self.mode, self.overlap, self.reverse, self.ltdexp = mode, overlap, reverse, ltdexp
        self.require, self.disable = list(require), list(disable)
        self.R = case.route[::-1] if reverse else list(case.route)
        for k in list(ENG.HOP_VIA):
            if k in getattr(ENG, '_syn_via', ()):
                del ENG.HOP_VIA[k]
        ENG._syn_via = set(case.hop_via)
        ENG.HOP_VIA.update(case.hop_via)
        self.hv = dict(case.hop_via)
        net_e = ENG.Network(case.segs)
        tb = ENG.TBConfig(mode, overlap, case.rules, require, disable)
        rt = ENG.Route(case.route, net_e, 'syn', reverse, tb=tb)
        self.H = ENG.Hops(rt, case.day_sets, ltdexp)
        self.EP = ENG.Params(ENG.Transfers(case.tcfg), case.ws, case.we, case.A)
        # reference side (original loaders only; cached per case)
        cc = case.__dict__.setdefault('_refcache', {})
        if 'base' not in cc:
            net = S.Network(case.segs)
            cc['base'] = (net, C.Geo(net, self.hv), C.TT(case.day_sets), S.Transfers(case.tcfg))
        self.net, self.geo, self.tt, self.tr = cc['base']
        self.P = (self.tr, case.A, case.ws, case.we)
        self.excs, self.unsup, self.dropped = C.match_excursions(self.R, self.geo, case.rules, mode, overlap,
                                                                 disable)
        req = []
        for item in self.require:
            iid, _, apex = item.partition('@')
            req.append((iid, apex or None))
        sig = (reverse, tuple((e['j'], e['iid'], tuple(e['section']), e['kind'],
                               tuple(sorted((i, tuple(sec)) for i, sec in e['own'].items())))
                              for e in self.excs), tuple(req), ltdexp, REF_MODE)
        if sig not in cc:
            cc[sig] = RefSide(self.R, self.geo, self.tt, self.P, self.excs, req, ltdexp, REF_MODE)
        self.side = cc[sig]
        self.walks, self.wts = self.side.walks, self.side.wts
        self._alt = {}
        self.ctx = C.Ctx(self.net, case.day_sets, self.tr, case.A, case.ws, case.we, case.rules, mode, overlap,
                         require=require, disable=disable, hop_via=self.hv, ltdexp=ltdexp)

    def alt(self, mode):
        if mode not in self._alt:
            self._alt[mode] = [RT.WalkTT(w, self.tt, self.geo, self.ltdexp, mode=mode) if len(w.exc) >= 2 else wt
                               for w, wt in zip(self.walks, self.wts)]
        return self._alt[mode]

    def ref(self, d0, latest=None, mode=None):
        if mode is None:
            return self.side.search(d0, latest)
        best, legs, wk = None, None, None
        for wt in self.alt(mode):
            a, l = RT.ref_search(wt, self.P, d0=d0, latest=latest)
            if a is not None and (best is None or a < best):
                best, legs, wk = a, l, wt.walk
        return best, legs, wk

    def eng(self, d0, latest=None):
        res = self.ENG.search(self.H, self.EP, d0, latest_board=d0 if latest is None else latest)
        return res['best'], self.ENG.build_itinerary(self.H, self.EP, res)

    def first_deps(self):
        e = sorted({self.H.dep[h] for h in self.H.by_from[0]})
        r = sorted(set().union(*[set(w.first_deps) for w in self.wts])) if self.wts else []
        return e, r


def note_shapes(res, b):
    """count the engine plans (already accepted by the checker) per new shape / overlap level / ltdexp use"""
    info = res['info']
    for k, v in (info.get('shapes') or {}).items():
        if v:
            SHAPES[k] += 1
    SHAPES['plans'] += 1
    if info.get('used'):
        SHAPES[f'level{info["max_level"]}:{b.overlap}'] += 1
    if (info.get('shapes') or {}).get('ltd_hops'):
        SHAPES[f'ltd:{b.ltdexp}'] += 1


def setup_verdicts(ENG, case, mode, overlap, reverse, require, disable):
    """(the engine accepts the config, the own matcher + walk enumeration accept it)"""
    try:
        ENG.Route(case.route, ENG.Network(case.segs), 'syn', reverse,
                  tb=ENG.TBConfig(mode, overlap, case.rules, require, disable))
        e_ok = True
    except ValueError:
        e_ok = False
    try:
        R = case.route[::-1] if reverse else list(case.route)
        excs, _, _ = C.match_excursions(R, C.Geo(S.Network(case.segs), case.hop_via), case.rules, mode, overlap,
                                        disable)
        RT.junction_options(excs, [(x.partition('@')[0], x.partition('@')[2] or None) for x in require])
        r_ok = True
    except ValueError:
        r_ok = False
    return e_ok, r_ok


def diff_config(ENG, case, mode, overlap, reverse, require=(), disable=(), deep=True, ltdexp='no'):
    """-> list of problems (strings) for one config"""
    tag = f'[{case.name} {mode}:{overlap}:{ltdexp}{" rev" if reverse else ""}' \
          f'{" req=" + ",".join(require) if require else ""}{" dis=" + ",".join(disable) if disable else ""}] '
    out = []
    try:
        b = Bench(ENG, case, mode, overlap, reverse, require, disable, ltdexp)
    except Exception as ex:      # noqa: BLE001
        e_ok, r_ok = setup_verdicts(ENG, case, mode, overlap, reverse, require, disable)
        if require and not e_ok and not r_ok:
            return []                                  # both sides reject this --tb-require: agreement
        return [tag + f'setup exception {type(ex).__name__}: {ex} (engine accepts: {e_ok}, reference accepts: {r_ok})']
    info = b.H.route.tb_info
    gm, xm = RT.matched_key(info['matched'], b.excs)
    if not require and gm != xm:
        out.append(tag + f'matcher: engine {gm} != own {xm}')
    if sorted(info['unsupported']) != sorted(b.unsup):
        out.append(tag + f'unsupported: engine {info["unsupported"]} != own {b.unsup}')
    if sorted(d['iid'] for d in info['dropped']) != sorted(b.dropped):
        out.append(tag + f'dropped: engine {info["dropped"]} != own {b.dropped}')
    fe, fr = b.first_deps()
    if fe != fr:
        out.append(tag + f'first departures: engine {fe} != reference {fr}')
    plans = []
    for d in sorted(set(fe) | set(fr)):
        try:
            eb, it = b.eng(d)
        except Exception as ex:      # noqa: BLE001
            out.append(tag + f'engine exception at dep {d}: {type(ex).__name__}: {ex}')
            continue
        rb, rlegs, rwk = b.ref(d)
        if eb != rb:
            out.append(tag + f'dep {d}: engine {eb} != reference {rb}'
                       + (f' (reference walk {rwk.name})' if rwk else ''))
        if REF_MODE == 's3' and len(b.excs) >= 2 and not require:      # how far is the old S3 from the wider definitions?
            GAPS['compared'] += 1
            for md in ('nochain', 'walk'):
                rx, xlegs, xwk = b.ref(d, mode=md)
                if rx != rb:
                    assert rx is not None and (rb is None or rx < rb), 'a wider definition cannot be worse'
                    GAPS[md] += 1
                    xres = C.check_itinerary({'feasible': True, 'legs': xlegs}, b.R, b.ctx, strict_fields=False)
                    if not xres['ok']:
                        out.append(tag + f'dep {d}: {md}-mode reference itinerary fails the checker: {xres["errors"][:3]}')
                    if len(GAPS['examples']) < 5 and md == 'nochain':
                        GAPS['examples'].append(f'{tag}dep {d}: S3 {rb} vs {md} {rx} ({xwk.name})')
        if eb is not None:
            res = C.check_itinerary(it, b.R, b.ctx)
            if not res['ok']:
                out.append(tag + f'dep {d}: engine itinerary fails the checker: {res["errors"][:3]}')
            else:
                plans.append((d, res))
                if ENG is S:
                    note_shapes(res, b)
        if rb is not None:
            rres = C.check_itinerary({'feasible': True, 'legs': rlegs}, b.R, b.ctx, strict_fields=False)
            if not rres['ok']:
                out.append(tag + f'dep {d}: REFERENCE itinerary fails the checker: {rres["errors"][:3]}')
    if fe or fr:                                       # open search: any first boarding
        try:
            eb, it = b.eng(0, INF)
        except Exception as ex:      # noqa: BLE001
            out.append(tag + f'engine exception in the open search: {type(ex).__name__}: {ex}')
            eb = 'x'
        rb, _, rwk = b.ref(0, INF)
        if eb != 'x' and eb != rb:
            out.append(tag + f'open search: engine {eb} != reference {rb}')
        elif eb not in (None, 'x'):
            res = C.check_itinerary(it, b.R, b.ctx)
            if not res['ok']:
                out.append(tag + f'open search: engine itinerary fails the checker: {res["errors"][:3]}')
    if deep and not require:                           # departures() / options() / explain() on section positions
        try:
            D = ENG.departures(b.H, b.EP, 0, INF, jobs=1)
            for p in D['plans']:
                d = p['start']['abs']
                if b.ref(d)[0] != p['end']['abs']:
                    out.append(tag + f'departures(): plan dep {d} arrives {p["end"]["abs"]}, reference {b.ref(d)[0]}')
                res = C.check_itinerary(p, b.R, b.ctx)
                if not res['ok']:
                    out.append(tag + f'departures(): plan dep {d} fails the checker: {res["errors"][:3]}')
            feas = {d for d in fe if b.ref(d)[0] is not None}
            # every plan is a feasible first departure; the plans are the first trains of the open searches
            if not {p['start']['abs'] for p in D['plans']} <= feas:
                out.append(tag + 'departures(): a plan starts at an infeasible first departure')
            if bool(D['plans']) != bool(feas):
                out.append(tag + f'departures(): {len(D["plans"])} plans but {len(feas)} feasible first departures')
            O = ENG.options(b.H, b.EP, 0, INF, jobs=1)
            for op in O['options']:
                if b.ref(op['dep_abs'])[0] != op['arr_abs']:
                    out.append(tag + f'options(): option dep {op["dep_abs"]} arr {op["arr_abs"]}, reference '
                                     f'{b.ref(op["dep_abs"])[0]}')
            if feas:                                   # Pareto front: latest departure for the earliest arrival ...
                best_arr = min(b.ref(d)[0] for d in feas)
                if not O['options'] or min(op['arr_abs'] for op in O['options']) != best_arr:
                    out.append(tag + f'options(): earliest arrival {best_arr} is not among the options')
                if max(op['dep_abs'] for op in O['options']) != max(feas):
                    out.append(tag + f'options(): latest feasible departure {max(feas)} is not among the options')
            ex = ENG.explain(b.H, b.EP, 0)
            if ex['feasible'] != (b.ref(0, INF)[0] is not None):
                out.append(tag + f'explain(): feasible={ex["feasible"]} but reference open search says otherwise')
        except Exception as ex_:      # noqa: BLE001
            out.append(tag + f'departures/options/explain exception {type(ex_).__name__}: {ex_}')
    if deep and plans and not require:
        todo = []
        # prefer plans that ride excursions (their transfers stand inside sections / at J2)
        plans.sort(key=lambda x: -len(x[1]['info'].get('used') or ()))
        for d, res in plans[:4]:
            try:
                plan = ENG.plan_for(b.H, b.EP, d)
                ENG.full_slack(b.H, b.EP, plan)
            except Exception as ex:      # noqa: BLE001
                out.append(tag + f'plan_for/full_slack exception at dep {d}: {type(ex).__name__}: {ex}')
                continue
            for t in plan['transfers']:                # make every transfer 'special' (full-slack check)
                t['off_route'] = t.get('off_route') or 'forced'
            todo.append((d, plan, res))
        acc = {'n_missed': 0, 'mismatches': []}
        if todo:
            RT.compare_missed(todo, b.R, b.geo, b.tt, b.P, b.excs, 1, acc, f'{mode}:{overlap}', mode=REF_MODE,
                              ltdexp=ltdexp)
        for m in acc['mismatches']:
            out.append(tag + f'{m}')
    return out


def has_ltd(case):
    return any('LimitedExpress' in r['type'] for recs, off, tag in case.day_sets for r in recs)


# configs run for every case: (mode, overlap, ltdexp, deep).  Overlap and grade only act on the matcher, ltdexp only
# on the hop interpretations, so 'tb' / 'all' are run on three (mode, overlap) pairs, and only if the case has a
# limited express (otherwise they equal 'no', which Hops must also show: one such config is always run with 'tb').
def case_configs(case):
    cf = [(m, o, 'no', (m, o) in (('grey', 'allow'), ('a', 'forbid'))) for m in ('a', 'grey') for o in OVERLAPS]
    if has_ltd(case):
        cf += [('grey', 'allow', 'tb', False), ('grey', 'allow', 'all', False), ('a', 'ends', 'tb', True),
               ('a', 'ends', 'all', False), ('grey', 'forbid', 'tb', False)]
    else:
        cf += [('grey', 'ends', 'tb', False)]
    return cf


def diff_case(ENG, case, deep=True, rng=None):
    out = []
    net = S.Network(case.segs)
    geo = C.Geo(net, case.hop_via)
    for reverse in (False, True):
        R = case.route[::-1] if reverse else list(case.route)
        for mode, overlap, lx, dp in case_configs(case):
            out += diff_config(ENG, case, mode, overlap, reverse, deep=deep and dp, ltdexp=lx)
            if not (deep and dp):
                continue
            excs, _, _ = C.match_excursions(R, geo, case.rules, mode, overlap)
            for e in excs:                         # S5: every apex of every excursion, plus the default apex
                for apex in e['section'][1:]:
                    out += diff_config(ENG, case, mode, overlap, reverse, require=[f'{e["iid"]}@{apex}'],
                                       deep=False, ltdexp=lx)
                for iid in e['iids']:              # default apex = far end of the named instance's own section
                    out += diff_config(ENG, case, mode, overlap, reverse, require=[iid], deep=False, ltdexp=lx)
            js = sorted({e['j'] for e in excs})
            if len(js) >= 2:                       # two required excursions at different junctions
                e1, e2 = excs[0], excs[-1]
                out += diff_config(ENG, case, mode, overlap, reverse,
                                   require=[f'{e1["iid"]}@{e1["section"][-1]}', f'{e2["iid"]}@{e2["section"][1]}'],
                                   deep=False, ltdexp=lx)
            if excs:                               # --tb-disable
                e = excs[0] if rng is None else rng.choice(excs)
                out += diff_config(ENG, case, mode, overlap, reverse, disable=[e['iid']], deep=False, ltdexp=lx)
    return out


# ------------------------------------------------------------------------------------------- hand cases
SEGS0 = [('A', 'B', 10), ('B', 'J', 10), ('J', 'C', 10), ('C', 'D', 10), ('D', 'E', 10), ('J', 'Y', 7), ('Y', 'Z', 7)]
SEGS1 = SEGS0 + [('Z', 'E', 10)]
ROUTE = ['A', 'B', 'J', 'C', 'D', 'E']
RULE = {'rules': [rule('t1', ['B', 'J', 'C'], ['J', 'Y', 'Z'])]}
RULE_PASS = {'rules': [rule('t1', ['B', 'J', 'C'], ['J', 'Y', 'Z'], kind='pass')]}


def hand_cases():
    """-> list of (name, case, [(mode, overlap, reverse, d0 | None (open), require, expected arrival | None,
                                 expected used excursions | None)])"""
    L = []

    def add(name, case, exps):
        case.name = name
        L.append((name, case, exps))
    # H1 needed excursion, turn at the intermediate station Y
    t1 = rec('T1', [('A', '10:00', '10:00'), ('B', '10:05', '10:05'), ('J', '10:10', '10:10'), ('Y', '10:14', '10:14')])
    t2 = rec('T2', [('Z', '10:20', '10:20'), ('Y', '10:25', '10:25'), ('C', '10:33', '10:33'), ('D', '10:38', '10:38'),
                    ('E', '10:43', '10:43')], 'L.B')
    add('H1 needed excursion', Case(SEGS0, ROUTE, RULE, [([t1, t2], 0, 'day0')]),
        [('a', 'forbid', False, T('10:00'), (), T('10:43'), [('t1', 'Y')]),
         ('grey', 'allow', False, None, (), T('10:43'), [('t1', 'Y')])])
    # H2 double use / re-entry after J2: out (non-stop through J), back to J, wait at J over the window, out again
    recs = [rec('T1', [('A', '10:00', '10:00'), ('Y', '10:14', '10:14')]),
            rec('T3', [('Y', '10:20', '10:20'), ('J', '10:24', '10:24')]),
            rec('T4', [('J', '11:40', '11:40'), ('Y', '11:44', '11:44')]),
            rec('T5', [('Y', '11:50', '11:50'), ('C', '11:58', '11:58'), ('D', '12:03', '12:03'), ('E', '12:08', '12:08')])]
    add('H2 re-entry after J2 (double use) is impossible',
        Case(SEGS0, ROUTE, RULE, [(recs, 0, 'day0')], A={'J'}, ws=T('10:30'), we=T('11:30')),
        [('a', 'forbid', False, T('10:00'), (), None, None)])
    add('H2b same, but Y is an all-night station: wait at Y',
        Case(SEGS0, ROUTE, RULE, [(recs, 0, 'day0')], A={'J', 'Y'}, ws=T('10:30'), we=T('11:30')),
        [('a', 'forbid', False, T('10:00'), (), T('12:08'), [('t1', 'Y')])])
    # H3 on board across the direction change, linked records (dwell 1 min < transfer 4)
    l1 = rec('L1', [('A', '10:00', '10:00'), ('B', '10:05', '10:05'), ('J', '10:10', '10:10'), ('Y', '10:14', '10:14')],
             nxt=['L2'])
    l2 = rec('L2', [('Y', '10:15', '10:15'), ('C', '10:23', '10:23'), ('D', '10:28', '10:28'), ('E', '10:33', '10:33')],
             prv=['L1'])
    add('H3 linked records: no on-board continuation across the reversal',
        Case(SEGS0, ROUTE, RULE, [([l1, l2], 0, 'day0')]), [('a', 'forbid', False, T('10:00'), (), None, None)])
    l2b = rec('L2', [('Y', '10:18', '10:18'), ('C', '10:26', '10:26'), ('D', '10:31', '10:31'), ('E', '10:36', '10:36')],
              prv=['L1'])
    add('H3b linked records, dwell = transfer time: a normal change of train',
        Case(SEGS0, ROUTE, RULE, [([l1, l2b], 0, 'day0')]),
        [('a', 'forbid', False, T('10:00'), (), T('10:36'), [('t1', 'Y')])])
    one = rec('R1', [('A', '10:00', '10:00'), ('B', '10:05', '10:05'), ('J', '10:10', '10:10'), ('Y', '10:14', '10:15'),
                     ('J', '10:19', '10:19'), ('C', '10:25', '10:25'), ('D', '10:30', '10:30'), ('E', '10:35', '10:35')])
    add('H3c out-and-back record: wait at J and re-board (no excursion)',
        Case(SEGS0, ROUTE, RULE, [([one], 0, 'day0')]), [('a', 'forbid', False, T('10:00'), (), T('10:35'), [])])
    add('H3d out-and-back record, 30 min at J: staying on board over the reversal is not allowed',
        Case(SEGS0, ROUTE, RULE, [([one], 0, 'day0')], tcfg={'default': 4, 'stations': {'J': 30}}),
        [('a', 'forbid', False, T('10:00'), (), None, None)])
    one4 = rec('R1', [('A', '10:00', '10:00'), ('B', '10:05', '10:05'), ('J', '10:10', '10:10'), ('Y', '10:14', '10:18'),
                      ('J', '10:22', '10:22'), ('C', '10:28', '10:28'), ('D', '10:33', '10:33'), ('E', '10:38', '10:38')])
    add('H3e out-and-back record, 4 min dwell at Y: change of train at Y onto the same train',
        Case(SEGS0, ROUTE, RULE, [([one4], 0, 'day0')], tcfg={'default': 4, 'stations': {'J': 30}}),
        [('a', 'forbid', False, T('10:00'), (), T('10:38'), [('t1', 'Y')])])
    rule_y = {'rules': [rule('t1', ['B', 'J', 'C'], ['J', 'Y'])]}          # Y is the far end (apex position)
    add('H3f linked records, reversal at the FAR END of the section: no on-board continuation',
        Case(SEGS0, ROUTE, rule_y, [([l1, l2], 0, 'day0')]), [('a', 'forbid', False, T('10:00'), (), None, None)])
    add('H3g out-and-back record, reversal at the far end, 30 min at J: not on board',
        Case(SEGS0, ROUTE, rule_y, [([one], 0, 'day0')], tcfg={'default': 4, 'stations': {'J': 30}}),
        [('a', 'forbid', False, T('10:00'), (), None, None)])
    add('H3h out-and-back record, far end, 4 min dwell: change of train onto the same train',
        Case(SEGS0, ROUTE, rule_y, [([one4], 0, 'day0')], tcfg={'default': 4, 'stations': {'J': 30}}),
        [('a', 'forbid', False, T('10:00'), (), T('10:38'), [('t1', 'Y')])])
    # H14 the transfer time of the SECTION station applies when turning there
    add('H14 transfer time at the turn-round station Y (20 min) is not met',
        Case(SEGS0, ROUTE, RULE, [([t1, t2], 0, 'day0')], tcfg={'default': 4, 'stations': {'Y': 20}}),
        [('a', 'forbid', False, T('10:00'), (), None, None)])
    add('H14b transfer time at Y exactly met (11 min)',
        Case(SEGS0, ROUTE, RULE, [([t1, t2], 0, 'day0')], tcfg={'default': 4, 'stations': {'Y': 11, 'J': 30}}),
        [('a', 'forbid', False, T('10:00'), (), T('10:43'), [('t1', 'Y')])])
    # H4 pass
    tj30 = {'default': 4, 'stations': {'J': 30}}
    p1 = rec('T1', [('A', '10:00', '10:00'), ('B', '10:05', '10:05'), ('J', '10:10', '10:10'), ('Y', '10:14', '10:14')])
    p1x = rec('T1', [('A', '10:00', '10:00'), ('Y', '10:14', '10:14')])
    p2 = rec('T2', [('Y', '10:20', '10:20'), ('J', '10:24', '10:24'), ('C', '10:30', '10:30'), ('D', '10:35', '10:35'),
                    ('E', '10:40', '10:40')])
    p2x = rec('T2', [('Y', '10:20', '10:20'), ('C', '10:30', '10:30'), ('D', '10:35', '10:35'), ('E', '10:40', '10:40')])
    add('H4 pass: both trains call at J', Case(SEGS0, ROUTE, RULE_PASS, [([p1, p2], 0, 'day0')], tcfg=tj30),
        [('a', 'forbid', False, T('10:00'), (), None, None)])
    add('H4-any: the same trains under kind any', Case(SEGS0, ROUTE, RULE, [([p1, p2], 0, 'day0')], tcfg=tj30),
        [('a', 'forbid', False, T('10:00'), (), T('10:40'), [('t1', 'Y')])])
    add('H4b pass: leaving train runs through J', Case(SEGS0, ROUTE, RULE_PASS, [([p1, p2x], 0, 'day0')], tcfg=tj30),
        [('a', 'forbid', False, T('10:00'), (), T('10:40'), [('t1', 'Y')])])
    add('H4c pass: entering train runs through J', Case(SEGS0, ROUTE, RULE_PASS, [([p1x, p2], 0, 'day0')], tcfg=tj30),
        [('a', 'forbid', False, T('10:00'), (), T('10:40'), [('t1', 'Y')])])
    add('H4c2 pass: both run through J', Case(SEGS0, ROUTE, RULE_PASS, [([p1x, p2x], 0, 'day0')], tcfg=tj30),
        [('a', 'forbid', False, T('10:00'), (), T('10:40'), [('t1', 'Y')])])
    rj = ['J', 'C', 'D', 'E']
    rule_j0 = {'rules': [rule('t1', ['^', 'J', 'C'], ['J', 'Y', 'Z'], kind='pass')]}
    b1 = rec('T1', [('J', '10:10', '10:10'), ('Y', '10:14', '10:14')])
    add('H4d pass, junction = route start: boarding at J counts as a stopping train',
        Case(SEGS0, rj, rule_j0, [([b1, p2], 0, 'day0')]),
        [('a', 'forbid', False, T('10:10'), (), None, None),            # must leave through J non-stop; T2 stops
         ('a', 'forbid', False, None, (), T('10:40'), [])])             # open search: simply board T2 at J 10:24
    add('H4e pass, junction = route start, leaving train runs through J',
        Case(SEGS0, rj, rule_j0, [([b1, p2x], 0, 'day0')]),
        [('a', 'forbid', False, T('10:10'), (), T('10:40'), [('t1', 'Y')])])
    # H5 required apex
    q1 = rec('T1', [('A', '10:00', '10:00'), ('B', '10:05', '10:05'), ('J', '10:10', '10:10'), ('Y', '10:14', '10:14'),
                    ('Z', '10:18', '10:18')])
    q2 = rec('T2', [('Z', '10:30', '10:30'), ('Y', '10:34', '10:34'), ('C', '10:42', '10:42'), ('D', '10:47', '10:47'),
                    ('E', '10:52', '10:52')])
    q3 = rec('T3', [('Y', '10:20', '10:20'), ('C', '10:28', '10:28'), ('D', '10:33', '10:33'), ('E', '10:38', '10:38')])
    qm = rec('M', [('J', '10:15', '10:15'), ('C', '10:20', '10:20'), ('D', '10:25', '10:25'), ('E', '10:30', '10:30')])
    add('H5 required apex', Case(SEGS0, ROUTE, RULE, [([q1, q2, q3, qm], 0, 'day0')]),
        [('a', 'forbid', False, T('10:00'), (), T('10:30'), []),
         ('a', 'forbid', False, T('10:00'), ('t1',), T('10:52'), [('t1', 'Z')]),
         ('a', 'forbid', False, T('10:00'), ('t1@Z',), T('10:52'), [('t1', 'Z')]),
         ('a', 'forbid', False, T('10:00'), ('t1@Y',), T('10:38'), [('t1', 'Y')])])
    # H6 junction at the route start / end ('^', both directions)
    rule_j0a = {'rules': [rule('t1', ['^', 'J', 'C'], ['J', 'Y', 'Z'])]}
    s1 = rec('T1', [('J', '10:10', '10:10'), ('Y', '10:14', '10:14')])
    s2 = rec('T2', [('Y', '10:20', '10:20'), ('C', '10:28', '10:28'), ('D', '10:33', '10:33'), ('E', '10:38', '10:38')])
    s3 = rec('T3', [('E', '10:00', '10:00'), ('D', '10:05', '10:05'), ('C', '10:10', '10:10'), ('Y', '10:18', '10:18')])
    s4 = rec('T4', [('Y', '10:25', '10:25'), ('J', '10:29', '10:29')])
    add('H6 junction = route start (j = 0) and, reversed, route end (j = n-1, trip ends at J2)',
        Case(SEGS0, rj, rule_j0a, [([s1, s2, s3, s4], 0, 'day0')]),
        [('a', 'forbid', False, T('10:10'), (), T('10:38'), [('t1', 'Y')]),
         ('a', 'forbid', True, T('10:00'), (), T('10:29'), [('t1', 'Y')])])
    add('H6b the same rule with $ written from the other side',
        Case(SEGS0, rj, {'rules': [rule('t1', ['C', 'J', '$'], ['J', 'Y', 'Z'])]}, [([s1, s2, s3, s4], 0, 'day0')]),
        [('a', 'forbid', False, T('10:10'), (), T('10:38'), [('t1', 'Y')]),
         ('a', 'forbid', True, T('10:00'), (), T('10:29'), [('t1', 'Y')])])
    add('H6c ^ on a junction that is not a terminus: no match',
        Case(SEGS0, ROUTE, rule_j0a, [([t1, t2], 0, 'day0')]), [('a', 'forbid', False, T('10:00'), (), None, None)])
    # H7 overlap: the section runs on to the route's last station E
    rule_ov = {'rules': [rule('t1', ['B', 'J', 'C'], ['J', 'Y', 'Z', 'E'])]}
    o1 = rec('T1', [('A', '10:00', '10:00'), ('B', '10:05', '10:05'), ('J', '10:10', '10:10'), ('E', '10:23', '10:23')])
    o2 = rec('T2', [('E', '10:30', '10:30'), ('J', '10:42', '10:42'), ('C', '10:47', '10:47'), ('D', '10:52', '10:52'),
                    ('E', '10:57', '10:57')])
    add('H7 overlap: reaching the off-route copy of the last station does not end the trip',
        Case(SEGS1, ROUTE, rule_ov, [([o1], 0, 'day0')]),
        [('a', 'allow', False, T('10:00'), (), None, None), ('a', 'forbid', False, T('10:00'), (), None, None)])
    add('H7b overlap=allow rides out to E and back; forbid cuts the section before E (40 min at J: no plain change)',
        Case(SEGS1, ROUTE, rule_ov, [([o1, o2], 0, 'day0')], tcfg={'default': 4, 'stations': {'J': 40}}),
        [('a', 'allow', False, T('10:00'), (), T('10:57'), [('t1', 'E')]),
         ('a', 'ends', False, T('10:00'), (), None, None),               # E = R[n-1]: ends cuts before it, as forbid
         ('a', 'forbid', False, T('10:00'), (), None, None)])
    # H8 waiting inside the section during the overnight window
    w1 = rec('T1', [('A', '10:00', '10:00'), ('B', '10:05', '10:05'), ('J', '10:10', '10:10'), ('Y', '10:14', '10:14'),
                    ('Z', '10:18', '10:18')])
    w2 = rec('T2', [('Y', '11:45', '11:45'), ('C', '11:53', '11:53'), ('D', '11:58', '11:58'), ('E', '12:03', '12:03')])
    w1b = rec('T1b', [('A', '11:31', '11:31'), ('B', '11:33', '11:33'), ('J', '11:35', '11:35'), ('Y', '11:37', '11:37'),
                      ('Z', '11:41', '11:41')])
    add('H8 waiting at a non-all-night section station during the window',
        Case(SEGS0, ROUTE, RULE, [([w1, w2], 0, 'day0')], A={'J', 'A', 'B'}, ws=T('10:30'), we=T('11:30')),
        [('a', 'forbid', False, T('10:00'), (), None, None)])
    add('H8b the same with Y all-night',
        Case(SEGS0, ROUTE, RULE, [([w1, w2], 0, 'day0')], A={'Y'}, ws=T('10:30'), we=T('11:30')),
        [('a', 'forbid', False, T('10:00'), (), T('12:03'), [('t1', 'Y')])])
    add('H8c second arrival after the window at the turn-round station (after-window label on the twin)',
        Case(SEGS0, ROUTE, RULE, [([w1, w1b, w2], 0, 'day0')], A={'J'}, ws=T('10:30'), we=T('11:30')),
        [('a', 'forbid', False, None, (), T('12:03'), [('t1', 'Y')]),
         # 10:00 exact: alight at J (all-night), wait there, enter the section on T1b after the window
         ('a', 'forbid', False, T('10:00'), (), T('12:03'), [('t1', 'Y')])])
    # H9 no second ride on an inner part of the section (back to Y, wait, out to Z again)
    n1 = rec('T1', [('A', '10:00', '10:00'), ('Z', '10:20', '10:20')])
    n2 = rec('T2', [('Z', '10:25', '10:25'), ('Y', '10:29', '10:29')])
    n3 = rec('T3', [('Z', '11:40', '11:40'), ('C', '11:55', '11:55'), ('D', '12:00', '12:00'), ('E', '12:05', '12:05')])
    n4 = rec('T4', [('Y', '11:32', '11:32'), ('Z', '11:36', '11:36')])
    add('H9 back to Y, wait, out to Z again: not allowed',
        Case(SEGS0, ROUTE, RULE, [([n1, n2, n3, n4], 0, 'day0')], A={'Y'}, ws=T('10:40'), we=T('11:30')),
        [('a', 'forbid', False, T('10:00'), (), None, None)])
    add('H9b the same with Z all-night',
        Case(SEGS0, ROUTE, RULE, [([n1, n2, n3, n4], 0, 'day0')], A={'Y', 'Z'}, ws=T('10:40'), we=T('11:30')),
        [('a', 'forbid', False, T('10:00'), (), T('12:05'), [('t1', 'Z')])])
    # H10 HOP_VIA inside an excursion: fare-graph shortcut B-Y (3), but the train really runs B-J-Y
    segs_v = SEGS0 + [('B', 'Y', 4)]
    v1 = rec('T1', [('A', '10:00', '10:00'), ('B', '10:05', '10:05'), ('Y', '10:14', '10:14')])
    add('H10 HOP_VIA path into the section (non-shortest real path)',
        Case(segs_v, ROUTE, RULE, [([v1, t2], 0, 'day0')], hop_via={('B', 'Y'): ('B', 'J', 'Y')}),
        [('a', 'forbid', False, T('10:00'), (), T('10:43'), [('t1', 'Y')])])
    add('H10b the same hop without the HOP_VIA entry is not usable',
        Case(segs_v, ROUTE, RULE, [([v1, t2], 0, 'day0')]), [('a', 'forbid', False, T('10:00'), (), None, None)])
    # H11 two sections at one junction: only one excursion per junction
    segs2 = SEGS0 + [('J', 'U', 6)]
    rules2 = {'rules': [rule('t1', ['B', 'J', 'C'], ['J', 'Y', 'Z']), rule('t2', ['B', 'J', 'C'], ['J', 'U'])]}
    d1 = rec('T1', [('A', '10:00', '10:00'), ('Y', '10:14', '10:14')])
    d2 = rec('T2', [('Y', '10:20', '10:20'), ('J', '10:24', '10:24'), ('U', '10:28', '10:28')])
    d3 = rec('T3', [('U', '10:35', '10:35'), ('C', '10:45', '10:45'), ('D', '10:50', '10:50'), ('E', '10:55', '10:55')])
    add('H11 two sections at one junction: the second excursion cannot follow the first',
        Case(segs2, ROUTE, rules2, [([d1, d2, d3], 0, 'day0')]), [('a', 'forbid', False, T('10:00'), (), None, None)])
    # H12 grade and dedupe
    rules_g = {'rules': [rule('g1', ['B', 'J', 'C'], ['J', 'Y', 'Z'], grade='grey')]}
    add('H12 grey rule: unusable in mode a, usable in mode grey',
        Case(SEGS0, ROUTE, rules_g, [([t1, t2], 0, 'day0')]),
        [('a', 'forbid', False, T('10:00'), (), None, None),
         ('grey', 'forbid', False, T('10:00'), (), T('10:43'), [('g1', 'Y')])])
    rules_d = {'rules': [rule('pz', ['B', 'J', 'C'], ['J', 'Y', 'Z'], kind='pass'),
                         rule('ay', ['B', 'J', 'C'], ['J', 'Y'], kind='any')]}
    z1 = rec('T1', [('A', '10:00', '10:00'), ('B', '10:05', '10:05'), ('J', '10:10', '10:10'), ('Y', '10:14', '10:14'),
                    ('Z', '10:18', '10:18')])
    z2 = rec('T2', [('Z', '10:25', '10:25'), ('C', '10:38', '10:38'), ('D', '10:43', '10:43'), ('E', '10:48', '10:48')])
    add('H12b dedupe on (j, z1): any (short) beats pass (long), so Z is out of reach',
        Case(SEGS0, ROUTE, rules_d, [([z1, z2], 0, 'day0')]), [('a', 'forbid', False, T('10:00'), (), None, None)])
    # H13 compound instances are never used
    rules_c = {'rules': [rule('c1', ['B', 'J', 'C'], ['J', 'Y', 'Z'], pre_junction='J', pre_section=['J', 'Y'])]}
    add('H13 compound instance: listed as unsupported, never used',
        Case(SEGS0, ROUTE, rules_c, [([t1, t2], 0, 'day0')]), [('a', 'forbid', False, T('10:00'), (), None, None)])
    for name, case, exps in new_hand_cases():
        add(name, case, exps)
    return L


# two junctions J1, J2 with one-station sections Y, U (a tree: every simple path is the unique shortest path)
SEGS_G = [('A', 'B', 10), ('B', 'J1', 10), ('J1', 'C', 10), ('C', 'J2', 10), ('J2', 'D', 10), ('D', 'E', 10),
          ('J1', 'Y', 7), ('J2', 'U', 6)]
ROUTE_G = ['A', 'B', 'J1', 'C', 'J2', 'D', 'E']


def rules_g(k1='any', k2='any'):
    return {'rules': [rule('e1', ['B', 'J1', 'C'], ['J1', 'Y'], kind=k1),
                      rule('e2', ['C', 'J2', 'D'], ['J2', 'U'], kind=k2)]}


LTD = 'JR-East.LimitedExpress'


def new_hand_cases():
    """engine change E1-E4: hop from J after an excursion into a LATER section (E1), chained hop section -> later
    section (E2), overlap 'ends' and the levels O0-O3 (E3), --ltdexp tb (E4).  All expectations computed by hand.
    An expectation tuple may carry an 8th element: the ltdexp mode (default 'no')."""
    L = []
    both = [('e1', 'Y'), ('e2', 'U')]
    t1 = rec('T1', [('A', '10:00', '10:00'), ('Y', '10:14', '10:14')])                      # through B, J1
    t1s = rec('T1', [('A', '10:00', '10:00'), ('B', '10:05', '10:05'), ('J1', '10:10', '10:10'), ('Y', '10:14', '10:14')])
    t2 = rec('T2', [('Y', '10:20', '10:20'), ('J1', '10:24', '10:24'), ('U', '10:36', '10:36')])      # through J2
    t2x = rec('T2', [('Y', '10:20', '10:20'), ('U', '10:36', '10:36')])                     # through J1 and J2
    t2s = rec('T2', [('Y', '10:20', '10:20'), ('J1', '10:24', '10:24'), ('J2', '10:32', '10:32'), ('U', '10:36', '10:36')])
    t3 = rec('T3', [('U', '10:45', '10:45'), ('D', '10:53', '10:53'), ('E', '10:58', '10:58')])        # through J2
    t3s = rec('T3', [('U', '10:45', '10:45'), ('J2', '10:49', '10:49'), ('D', '10:53', '10:53'), ('E', '10:58', '10:58')])
    d = T('10:00')

    def G(recs, k1='any', k2='any', **kw):
        return Case(SEGS_G, ROUTE_G, rules_g(k1, k2), [(recs, 0, 'day0')], **kw)
    # ---- E1: from J after e1 into the section of e2
    L.append(('E1a after e1 the train calls at J1 and runs on, through J2, into the section of e2 (on board)',
              G([t1, t2, t3]), [('a', 'forbid', False, d, (), T('10:58'), both),
                                ('a', 'ends', False, d, (), T('10:58'), both),
                                ('grey', 'allow', False, d, (), T('10:58'), both)]))
    t2a = rec('T2a', [('Y', '10:20', '10:20'), ('J1', '10:24', '10:24')])
    t2b = rec('T2b', [('J1', '10:30', '10:30'), ('U', '10:42', '10:42')])
    t3l = rec('T3', [('U', '10:47', '10:47'), ('D', '10:55', '10:55'), ('E', '11:00', '11:00')])
    L.append(('E1b after e1 the rider changes at J1 onto a train into the section of e2',
              G([t1, t2a, t2b, t3l]), [('a', 'forbid', False, d, (), T('11:00'), both)]))
    L.append(('E1c the same with 30 min transfer time at J1: no',
              G([t1, t2a, t2b, t3l], tcfg={'default': 4, 'stations': {'J1': 30}}),
              [('a', 'forbid', False, d, (), None, None)]))
    tj2 = {'default': 4, 'stations': {'J2': 30}}
    L.append(('E1d e2 kind pass: the train from J1 runs through J2, the leaving train calls at J2: allowed',
              G([t1, t2, t3s], k2='pass', tcfg=tj2), [('a', 'forbid', False, d, (), T('10:58'), both)]))
    L.append(('E1e e2 kind pass: entering and leaving train both call at J2: not allowed (30 min at J2: no plain change)',
              G([t1, t2s, t3s], k2='pass', tcfg=tj2), [('a', 'forbid', False, d, (), None, None)]))
    L.append(('E1f e2 kind pass: entering train calls at J2, leaving train runs through: allowed',
              G([t1, t2s, t3], k2='pass', tcfg=tj2), [('a', 'forbid', False, d, (), T('10:58'), both)]))
    tj1 = {'default': 4, 'stations': {'J1': 30}}
    L.append(('E1g e1 kind pass, entered on a stopping train: leaving on a train that calls at J1 (and runs on into '
              'e2) is not allowed', G([t1s, t2, t3], k1='pass', tcfg=tj1), [('a', 'forbid', False, d, (), None, None)]))
    L.append(('E1h e1 kind pass, entered on a through train, leaving on a train that calls at J1 and runs on into e2',
              G([t1, t2, t3], k1='pass', tcfg=tj1), [('a', 'forbid', False, d, (), T('10:58'), both)]))
    # ---- E2: chained hop
    L.append(('E2a one hop from inside section e1 into section e2', G([t1, t2x, t3]),
              [('a', 'forbid', False, d, (), T('10:58'), both), ('grey', 'ends', False, d, (), T('10:58'), both)]))
    L.append(('E2b chained, e1 pass entered on a stopping train (the chained hop runs through J1): allowed',
              G([t1s, t2x, t3], k1='pass', tcfg=tj1), [('a', 'forbid', False, d, (), T('10:58'), both)]))
    L.append(('E2c chained into e2 pass (runs through J2), leaving train calls at J2: allowed',
              G([t1, t2x, t3s], k2='pass', tcfg=tj2), [('a', 'forbid', False, d, (), T('10:58'), both)]))
    L.append(('E2d both pass, stopping train in, chained hop, stopping train out: allowed (the chain passes both)',
              G([t1s, t2x, t3s], k1='pass', k2='pass', tcfg={'default': 4, 'stations': {'J1': 30, 'J2': 30}}),
              [('a', 'forbid', False, d, (), T('10:58'), both)]))
    rv1 = rec('RV', [('A', '10:00', '10:00'), ('Y', '10:14', '10:15'), ('U', '10:31', '10:31')])
    L.append(('E2e one record out to Y and on, chained, to U with 1 min at Y: on board across the reversal, no',
              G([rv1, t3]), [('a', 'forbid', False, d, (), None, None)]))
    rv1b = rec('RV', [('A', '10:00', '10:00'), ('Y', '10:14', '10:18'), ('U', '10:34', '10:34')])
    L.append(('E2f the same with 4 min at Y: a change of train onto the same train',
              G([rv1b, t3]), [('a', 'forbid', False, d, (), T('10:58'), both)]))
    rv2 = rec('RV', [('Y', '10:20', '10:20'), ('U', '10:36', '10:37'), ('D', '10:45', '10:45'), ('E', '10:50', '10:50')])
    L.append(('E2g chained hop, the same record reverses at U after 1 min: on board across the reversal, no',
              G([t1, rv2]), [('a', 'forbid', False, d, (), None, None)]))
    rv2b = rec('RV', [('Y', '10:20', '10:20'), ('U', '10:36', '10:40'), ('D', '10:48', '10:48'), ('E', '10:53', '10:53')])
    L.append(('E2h the same with 4 min at U', G([t1, rv2b]), [('a', 'forbid', False, d, (), T('10:53'), both)]))
    lk1 = rec('K1', [('A', '10:00', '10:00'), ('Y', '10:14', '10:14')], nxt=['K2'])
    lk2 = rec('K2', [('Y', '10:15', '10:15'), ('U', '10:31', '10:31')], prv=['K1'])
    L.append(('E2i linked records, reversal at Y into a chained hop after 1 min: no', G([lk1, lk2, t3]),
              [('a', 'forbid', False, d, (), None, None)]))
    segs_s = SEGS_G + [('Y', 'U', 20)]          # fare-graph shortcut Y-U (20 < 33 via J1, C, J2)
    L.append(('E2j chained hop whose real path is not the shortest one (shortcut Y-U): not usable',
              Case(segs_s, ROUTE_G, rules_g(), [([t1, t2x, t3], 0, 'day0')]), [('a', 'forbid', False, d, (), None, None)]))
    L.append(('E2k the same hop with a HOP_VIA entry for the real path',
              Case(segs_s, ROUTE_G, rules_g(), [([t1, t2x, t3], 0, 'day0')], hop_via={('Y', 'U'): ('Y', 'J1', 'J2', 'U')}),
              [('a', 'forbid', False, d, (), T('10:58'), both)]))
    # two sections at ONE junction: no chained hop between them
    segs2 = SEGS0 + [('J', 'U', 6)]
    rules2 = {'rules': [rule('t1', ['B', 'J', 'C'], ['J', 'Y', 'Z']), rule('t2', ['B', 'J', 'C'], ['J', 'U'])]}
    d1 = rec('T1', [('A', '10:00', '10:00'), ('Y', '10:14', '10:14')])
    d2x = rec('T2', [('Y', '10:20', '10:20'), ('U', '10:28', '10:28')])                     # through J
    d3 = rec('T3', [('U', '10:35', '10:35'), ('C', '10:45', '10:45'), ('D', '10:50', '10:50'), ('E', '10:55', '10:55')])
    L.append(('E2l two sections at one junction: no chained hop from one into the other',
              Case(segs2, ROUTE, rules2, [([d1, d2x, d3], 0, 'day0')]), [('a', 'forbid', False, d, (), None, None)]))
    # three junctions: a chained hop over the junction of a REQUIRED excursion is not usable
    segs3 = [('A', 'B', 10), ('B', 'J1', 10), ('J1', 'C', 10), ('C', 'J2', 10), ('J2', 'D', 10), ('D', 'J3', 10),
             ('J3', 'E', 10), ('E', 'F', 10), ('J1', 'Y', 7), ('J2', 'U', 6), ('J3', 'V', 5)]
    route3 = ['A', 'B', 'J1', 'C', 'J2', 'D', 'J3', 'E', 'F']
    rules3 = {'rules': [rule('e1', ['B', 'J1', 'C'], ['J1', 'Y']), rule('e2', ['C', 'J2', 'D'], ['J2', 'U']),
                        rule('e3', ['D', 'J3', 'E'], ['J3', 'V'])]}
    tx = rec('TX', [('Y', '10:20', '10:20'), ('V', '10:50', '10:50')])                      # e1 -> e3 over J2
    tu = rec('TU', [('Y', '10:22', '10:22'), ('U', '10:38', '10:38')])
    tv = rec('TV', [('U', '10:44', '10:44'), ('V', '11:04', '11:04')])
    e3a = rec('T3', [('V', '11:00', '11:00'), ('E', '11:08', '11:08'), ('F', '11:13', '11:13')])
    e3b = rec('T4', [('V', '11:10', '11:10'), ('E', '11:18', '11:18'), ('F', '11:23', '11:23')])
    L.append(('E2m three junctions: chained e1 -> e3; with e2 required the hop over J2 is not usable (chain e1 -> e2 -> e3)',
              Case(segs3, route3, rules3, [([t1, tx, tu, tv, e3a, e3b], 0, 'day0')]),
              [('a', 'forbid', False, d, (), T('11:13'), [('e1', 'Y'), ('e3', 'V')]),
               ('a', 'forbid', False, d, ('e2@U',), T('11:23'), [('e1', 'Y'), ('e2', 'U'), ('e3', 'V')])]))
    txa = rec('TX', [('Y', '10:20', '10:20'), ('J1', '10:24', '10:24'), ('V', '10:50', '10:50')])
    L.append(('E1i three junctions: after e1 a train from J1 runs into the section of e3; with e2 required that hop '
              'over J2 is not usable', Case(segs3, route3, rules3, [([t1, txa, e3a, e3b], 0, 'day0')]),
              [('a', 'forbid', False, d, (), T('11:13'), [('e1', 'Y'), ('e3', 'V')]),
               ('a', 'forbid', False, d, ('e2@U',), None, None)]))
    L.append(('E2n the same without the trains via U: with e2 required there is no itinerary',
              Case(segs3, route3, rules3, [([t1, tx, e3a, e3b], 0, 'day0')]),
              [('a', 'forbid', False, d, (), T('11:13'), [('e1', 'Y'), ('e3', 'V')]),
               ('a', 'forbid', False, d, ('e2@U',), None, None)]))
    # ---- E3: overlap tiers.  Y-D makes D reachable from J over the section J, Y, D (12 < 20 via C)
    segs_o = SEGS0 + [('Y', 'D', 5)]
    tjd = {'default': 4, 'stations': {'J': 40, 'D': 30}}
    o_in = rec('T1', [('A', '10:00', '10:00'), ('B', '10:05', '10:05'), ('J', '10:10', '10:10'), ('D', '10:16', '10:16')])
    o_out = rec('T2', [('D', '10:22', '10:22'), ('J', '10:28', '10:28'), ('C', '10:33', '10:33'), ('D', '10:38', '10:38'),
                       ('E', '10:43', '10:43')])
    L.append(('E3a O1: the section J, Y, D ends on a route station that is not a terminus: allow and ends ride it, '
              'forbid cuts it', Case(segs_o, ROUTE, {'rules': [rule('o1', ['B', 'J', 'C'], ['J', 'Y', 'D'])]},
                                     [([o_in, o_out], 0, 'day0')], tcfg={'default': 4, 'stations': {'J': 40}}),
              [('a', 'allow', False, d, (), T('10:43'), [('o1', 'D')]),
               ('a', 'ends', False, d, (), T('10:43'), [('o1', 'D')]),
               ('a', 'forbid', False, d, (), None, None)]))
    p_in = rec('T1', [('A', '10:00', '10:00'), ('B', '10:05', '10:05'), ('J', '10:10', '10:10'), ('D', '10:16', '10:16'),
                      ('C', '10:21', '10:21')])
    p_out = rec('T2', [('C', '10:27', '10:27'), ('D', '10:32', '10:32'), ('J', '10:38', '10:38'), ('C', '10:43', '10:43'),
                       ('D', '10:48', '10:48'), ('E', '10:53', '10:53')])
    L.append(('E3b O2: the section J, Y, D, C runs over the route edge D-C: allow and ends ride it, forbid cuts it',
              Case(segs_o, ROUTE, {'rules': [rule('o2', ['B', 'J', 'C'], ['J', 'Y', 'D', 'C'])]},
                   [([p_in, p_out], 0, 'day0')], tcfg=tjd),
              [('a', 'allow', False, d, (), T('10:53'), [('o2', 'C')]),
               ('a', 'ends', False, d, (), T('10:53'), [('o2', 'C')]),
               ('a', 'forbid', False, d, (), None, None)]))
    q_in = rec('T1', [('A', '10:00', '10:00'), ('B', '10:05', '10:05'), ('J', '10:10', '10:10'), ('D', '10:16', '10:16'),
                      ('E', '10:21', '10:21')])
    q_out = rec('T2', [('E', '10:27', '10:27'), ('D', '10:32', '10:32'), ('J', '10:38', '10:38'), ('C', '10:43', '10:43'),
                       ('D', '10:48', '10:48'), ('E', '10:53', '10:53')])
    L.append(('E3c O3: the section J, Y, D, E reaches the route\'s last station: only allow rides it; ends cuts '
              'before E (turning at D needs 30 min)',
              Case(segs_o, ROUTE, {'rules': [rule('o3', ['B', 'J', 'C'], ['J', 'Y', 'D', 'E'])]},
                   [([q_in, q_out], 0, 'day0')], tcfg=tjd),
              [('a', 'allow', False, d, (), T('10:53'), [('o3', 'E')]),
               ('a', 'ends', False, d, (), None, None),
               ('a', 'forbid', False, d, (), None, None)]))
    L.append(('E3d the same, turning at D allowed (4 min): ends rides J, Y, D (O1), forbid nothing',
              Case(segs_o, ROUTE, {'rules': [rule('o3', ['B', 'J', 'C'], ['J', 'Y', 'D', 'E'])]},
                   [([q_in, q_out], 0, 'day0')], tcfg={'default': 4, 'stations': {'J': 40}}),
              [('a', 'allow', False, d, (), T('10:53'), None),
               ('a', 'ends', False, d, (), T('10:53'), [('o3', 'D')]),
               ('a', 'forbid', False, d, (), None, None)]))
    # the section reaches the route's FIRST station: Y-A makes A reachable from J over J, Y, A (12 < 20 via B)
    segs_a = SEGS0 + [('Y', 'A', 5)]
    a_in = rec('T1', [('A', '10:00', '10:00'), ('B', '10:05', '10:05'), ('J', '10:10', '10:10'), ('A', '10:16', '10:16')])
    a_out = rec('T2', [('A', '10:22', '10:22'), ('J', '10:28', '10:28'), ('C', '10:33', '10:33'), ('D', '10:38', '10:38'),
                       ('E', '10:43', '10:43')])
    L.append(('E3e O3 at the other terminus: the section J, Y, A reaches the route\'s own first station',
              Case(segs_a, ROUTE, {'rules': [rule('o4', ['B', 'J', 'C'], ['J', 'Y', 'A'])]},
                   [([a_in, a_out], 0, 'day0')], tcfg={'default': 4, 'stations': {'J': 40}}),
              [('a', 'allow', False, d, (), T('10:43'), [('o4', 'A')]),
               ('a', 'ends', False, d, (), None, None),
               ('a', 'forbid', False, d, (), None, None)]))
    # two route stations in a row in the section that are NOT neighbours on the route: level 1, not 2
    segs_d = SEGS0 + [('J', 'D', 12)]
    L.append(('E3f O1: the section J, D is a direct track to a route station two stops on (no route edge shared)',
              Case(segs_d, ROUTE, {'rules': [rule('o5', ['B', 'J', 'C'], ['J', 'D'])]},
                   [([o_in, o_out], 0, 'day0')], tcfg={'default': 4, 'stations': {'J': 40}}),
              [('a', 'allow', False, d, (), T('10:43'), [('o5', 'D')]),
               ('a', 'ends', False, d, (), T('10:43'), [('o5', 'D')]),
               ('a', 'forbid', False, d, (), None, None)]))
    L.append(('E3g section J, Y, D, C (level 2) ridden only to D: the ridden part is level 1',
              Case(segs_o, ROUTE, {'rules': [rule('o2', ['B', 'J', 'C'], ['J', 'Y', 'D', 'C'])]},
                   [([o_in, o_out], 0, 'day0')], tcfg={'default': 4, 'stations': {'J': 40}}),
              [('a', 'allow', False, d, (), T('10:43'), [('o2', 'D')]),
               ('a', 'ends', False, d, (), T('10:43'), [('o2', 'D')]),
               ('a', 'allow', False, d, ('o2@D',), T('10:43'), [('o2', 'D')]),
               ('a', 'forbid', False, d, (), None, None)]))
    # ---- E4: limited expresses
    t2x_l = rec('T2', [('Y', '10:20', '10:20'), ('U', '10:36', '10:36')], typ=LTD)
    L.append(('E4a the chained hop is a limited express: no = unusable, tb / all = usable',
              G([t1, t2x_l, t3]),
              [('a', 'forbid', False, d, (), None, None, 'no'), ('a', 'forbid', False, d, (), T('10:58'), both, 'tb'),
               ('a', 'ends', False, d, (), T('10:58'), both, 'tb'), ('a', 'forbid', False, d, (), T('10:58'), both, 'all')]))
    t2_l = rec('T2', [('Y', '10:20', '10:20'), ('J1', '10:24', '10:24'), ('U', '10:36', '10:36')], typ=LTD)
    L.append(('E4b limited express Y -> J1 -> U: both hops touch a section (E-exit to J, E-in from J after e1)',
              G([t1, t2_l, t3]),
              [('a', 'forbid', False, d, (), None, None, 'no'), ('a', 'forbid', False, d, (), T('10:58'), both, 'tb'),
               ('a', 'forbid', False, d, (), T('10:58'), both, 'all')]))
    q1 = rec('T1', [('A', '10:00', '10:00'), ('B', '10:05', '10:05'), ('J', '10:10', '10:10'), ('Y', '10:14', '10:14'),
                    ('Z', '10:18', '10:18')])
    q3 = rec('T3', [('Y', '10:20', '10:20'), ('C', '10:28', '10:28'), ('D', '10:33', '10:33'), ('E', '10:38', '10:38')])
    qm = rec('M', [('J', '10:15', '10:15'), ('C', '10:20', '10:20'), ('D', '10:25', '10:25'), ('E', '10:30', '10:30')],
             typ=LTD)
    L.append(('E4c limited express along the plain route: usable with all, not with tb / no',
              Case(SEGS0, ROUTE, RULE, [([q1, q3, qm], 0, 'day0')]),
              [('a', 'forbid', False, d, (), T('10:30'), [], 'all'),
               ('a', 'forbid', False, d, (), T('10:38'), [('t1', 'Y')], 'tb'),
               ('a', 'forbid', False, d, (), T('10:38'), [('t1', 'Y')], 'no')]))
    s1 = rec('T1', [('A', '10:00', '10:00'), ('B', '10:05', '10:05'), ('J', '10:10', '10:10'), ('Y', '10:14', '10:14')])
    s4 = rec('T4', [('Y', '10:20', '10:20'), ('J', '10:24', '10:24')])
    qm2 = rec('M', [('J', '10:30', '10:30'), ('E', '10:45', '10:45')], typ=LTD)       # non-stop J -> E
    L.append(('E4d limited express boarded at J after the excursion (J2 copy of a plain hop): not with tb',
              Case(SEGS0, ROUTE, RULE, [([s1, s4, qm2], 0, 'day0')]),
              [('a', 'forbid', False, d, (), T('10:45'), None, 'all'), ('a', 'forbid', False, d, (), None, None, 'tb'),
               ('a', 'forbid', False, d, (), None, None, 'no')]))
    lb = rec('LB', [('A', '09:50', '09:50'), ('B', '09:55', '09:55')])
    lx = rec('LX', [('A', '10:00', '10:00'), ('B', '10:05', '10:05'), ('Y', '10:14', '10:14')], typ=LTD)
    L.append(('E4e limited express A -> B -> Y: with tb only its hop B -> Y (into the section) is usable',
              Case(SEGS0, ROUTE, RULE, [([lb, lx, q3], 0, 'day0')]),
              [('a', 'forbid', False, T('09:50'), (), T('10:38'), [('t1', 'Y')], 'tb'),
               ('a', 'forbid', False, d, (), None, None, 'tb'),
               ('a', 'forbid', False, d, (), T('10:38'), [('t1', 'Y')], 'all'),
               ('a', 'forbid', False, T('09:50'), (), None, None, 'no')]))
    lx2 = rec('LX', [('Y', '10:20', '10:20'), ('C', '10:28', '10:28'), ('D', '10:33', '10:33'), ('E', '10:38', '10:38')],
              typ=LTD)
    ld = rec('LD', [('C', '10:35', '10:35'), ('D', '10:40', '10:40'), ('E', '10:45', '10:45')])
    L.append(('E4f limited express Y -> C -> D -> E: with tb only its hop Y -> C (out of the section) is usable',
              Case(SEGS0, ROUTE, RULE, [([s1, lx2, ld], 0, 'day0')]),
              [('a', 'forbid', False, d, (), T('10:45'), [('t1', 'Y')], 'tb'),
               ('a', 'forbid', False, d, (), T('10:38'), [('t1', 'Y')], 'all'),
               ('a', 'forbid', False, d, (), None, None, 'no')]))
    L.append(('E4g no excursion matched (grey rule in mode a): tb behaves like no',
              Case(SEGS0, ROUTE, {'rules': [rule('g1', ['B', 'J', 'C'], ['J', 'Y', 'Z'], grade='grey')]},
                   [([q1, q3, qm], 0, 'day0')]),
              [('a', 'forbid', False, d, (), None, None, 'tb'), ('a', 'forbid', False, d, (), T('10:30'), [], 'all'),
               ('grey', 'forbid', False, d, (), T('10:38'), [('g1', 'Y')], 'tb')]))
    return L


def run_hand(ENG, verbose=True):
    """-> number of problems"""
    bad = 0
    for name, case, exps in hand_cases():
        probs = []
        for mode, overlap, reverse, d0, require, exp_arr, exp_used, *more in exps:
            lx = more[0] if more else 'no'
            try:
                b = Bench(ENG, case, mode, overlap, reverse, require, ltdexp=lx)
                eb, it = b.eng(0, INF) if d0 is None else b.eng(d0)
                rb, rlegs, rwk = b.ref(0, INF) if d0 is None else b.ref(d0)
            except Exception as ex:      # noqa: BLE001
                probs.append(f'exception {type(ex).__name__}: {ex}')
                continue
            what = f'{mode}:{overlap}:{lx}{" rev" if reverse else ""} dep {"open" if d0 is None else S.hm(d0)}' \
                   f'{" require " + ",".join(require) if require else ""}'
            if eb != exp_arr:
                probs.append(f'{what}: engine {S.fmt(eb)} != expected {S.fmt(exp_arr)}')
            if rb != exp_arr:
                probs.append(f'{what}: REFERENCE {S.fmt(rb)} != expected {S.fmt(exp_arr)}')
            if eb is not None:
                res = C.check_itinerary(it, b.R, b.ctx)
                if not res['ok']:
                    probs.append(f'{what}: checker: {res["errors"][:3]}')
                elif exp_used is not None and sorted(res['info']['used']) != sorted(exp_used):
                    probs.append(f'{what}: excursions ridden {res["info"]["used"]} != expected {exp_used}')
        probs += diff_case(ENG, case, deep=True)
        if verbose:
            print(('ok   ' if not probs else 'FAIL ') + name)
            for p in probs[:6]:
                print('       ', p)
        bad += len(probs)
    # S5 error cases
    case = hand_cases()[0][1]
    for mode, overlap, req, why in (('a', 'forbid', ['nope'], 'unknown iid'), ('a', 'forbid', ['t1@Q'], 'apex not in section'),
                                    ('a', 'forbid', ['t1@J'], 'apex = junction')):
        try:
            Bench(ENG, case, mode, overlap, False, req)
            bad += 1
            print(f'FAIL --tb-require {req} ({why}) was accepted')
        except ValueError as ex:
            if verbose:
                print(f'ok   --tb-require {req} ({why}) -> error: {str(ex)[:90]}')
    cov = Case(SEGS1, ROUTE, {'rules': [rule('t1', ['B', 'J', 'C'], ['J', 'E'])]}, [([], 0, 'day0')])
    try:
        ENG.Route(cov.route, ENG.Network(SEGS1 + [('J', 'E', 99)]), 'x', False,
                  tb=ENG.TBConfig('a', 'forbid', cov.rules, ['t1'], ()))
        bad += 1
        print('FAIL --tb-require of an instance cut away by overlap=forbid was accepted')
    except ValueError as ex:
        if verbose:
            print(f'ok   --tb-require of an instance cut away by overlap=forbid -> error: {str(ex)[:90]}')
    return bad


# ------------------------------------------------------------------------------------------- the S3 gap
def gap_cases():
    """minimal reproductions of the two itinerary shapes that the explicit-walk definition allows but the letter
    of S3 (and therefore the engine) does not offer"""
    segs = [('A', 'B', 10), ('B', 'J1', 10), ('J1', 'C', 10), ('C', 'J2', 10), ('J2', 'D', 10), ('D', 'E', 10),
            ('J1', 'Y', 7), ('J2', 'U', 6)]
    route = ['A', 'B', 'J1', 'C', 'J2', 'D', 'E']
    rules = {'rules': [rule('e1', ['B', 'J1', 'C'], ['J1', 'Y']), rule('e2', ['C', 'J2', 'D'], ['J2', 'U'])]}
    t1 = rec('T1', [('A', '10:00', '10:00'), ('Y', '10:14', '10:14')])
    t2 = rec('T2', [('Y', '10:20', '10:20'), ('J1', '10:24', '10:24'), ('U', '10:36', '10:36')])
    t2x = rec('T2', [('Y', '10:20', '10:20'), ('U', '10:36', '10:36')])
    t3 = rec('T3', [('U', '10:45', '10:45'), ('D', '10:53', '10:53'), ('E', '10:58', '10:58')])
    return [('G1 after excursion e1 the train calls at J1 and runs on, through J2, into the section of e2 '
             '(J2[e1] -> E-in of e2)', Case(segs, route, rules, [([t1, t2, t3], 0, 'day0')], name='G1')),
            ('G2 one hop from inside section e1 into section e2 (S3 "chained", optional)',
             Case(segs, route, rules, [([t1, t2x, t3], 0, 'day0')], name='G2'))]


def run_gap():
    for name, case in gap_cases():
        b = Bench(S, case, 'a', 'forbid', False)
        d = T('10:00')
        eb = b.eng(d)[0]
        print(name)
        print(f'   engine (src/schedule.py):            {S.fmt(eb)}')
        for md in RT.REF_MODES:
            rb, legs, wk = b.ref(d, mode=md)
            line = f'   reference, definition {md:8s}:        {S.fmt(rb)}'
            if rb is not None:
                res = C.check_itinerary({'feasible': True, 'legs': legs}, b.R, b.ctx, strict_fields=False)
                line += f'   legality checker: {"legal" if res["ok"] else res["errors"]};  ' + \
                        ', '.join(f'{l["train_id"]} {l["from"]}->{l["to"]}' for l in legs)
            print(line)
    return 0


# ------------------------------------------------------------------------------------------- checker power
def run_checker_power():
    """the legality checker ALONE (no reference) must reject the itineraries that mutant engines produce on the
    hand cases, and tampered copies of correct itineraries.  -> number of misses"""
    import copy
    import re
    misses = 0
    # mutants that produce itineraries the true semantics does not have -> expected error class
    expect = {'M1': 'b', 'M2': 'c', 'M3': 'c', 'M6': 'b', 'M7': 'd', 'M8': 'd', 'M9': 'b', 'M13': 'b',
              'M21': 'b', 'M22': 'b', 'M23': 'b', 'M25': 'b',
              'N2': 'b', 'N5': 'b', 'N6': 'b', 'N9': 'b', 'N10': 'b', 'N11': 'r', 'N12': 'r', 'N15': 'b', 'N16': 'b',
              'N17': 'b', 'N25': 'd', 'N27': 'd', 'N28': 'd'}
    # mutants that only report something wrong (the trip itself is legal): at least one itinerary must be rejected
    output_only = {'M20': 'e', 'N13': 'e', 'N14': 'e', 'N19': 'e', 'N20': 'e', 'N21': 'e', 'N22': 'e', 'N23': 'e',
                   'N24': 'e', 'N29': 'e'}
    for name in MUTANTS:
        key = name.split()[0]
        if key not in expect and key not in output_only:
            continue
        ENG = load_engine(name)
        cats = defaultdict(int)
        n_it = 0
        for cname, case, exps in hand_cases():
            for mode, overlap, reverse, d0, require, exp_arr, exp_used, *more in exps:
                lx = more[0] if more else 'no'
                try:
                    b = Bench(ENG, case, mode, overlap, reverse, require, ltdexp=lx)
                    eb, it = b.eng(0, INF) if d0 is None else b.eng(d0)
                except Exception:      # noqa: BLE001
                    continue
                if eb is None or (eb == exp_arr and key in expect):
                    continue                       # only itineraries the true semantics does not have
                n_it += 1
                bt = Bench(S, case, mode, overlap, reverse, require, ltdexp=lx)   # judge with the TRUE configuration
                res = C.check_itinerary(it, bt.R, bt.ctx)
                for e in res['errors']:
                    m = re.search(r'\[([a-eor])\]', e)
                    cats[m.group(1) if m else '?'] += 1
                if res['ok']:
                    cats['ACCEPTED'] += 1
        if key in expect:
            ok = expect[key] in cats and 'ACCEPTED' not in cats
            print(f'{"ok  " if ok else "MISS"} {name}: {n_it} wrong itineraries on the hand cases -> checker error '
                  f'classes {dict(cats)} (expected class [{expect[key]}])')
        else:
            ok = output_only[key] in cats
            print(f'{"ok  " if ok else "MISS"} {name}: {n_it} itineraries on the hand cases, wrong fields -> checker '
                  f'error classes {dict(cats)} (expected class [{output_only[key]}])')
        misses += not ok
    # tampering with a correct itinerary
    name, case, exps = hand_cases()[0]
    b = Bench(S, case, 'a', 'forbid', False)
    eb, good = b.eng(T('10:00'))
    assert C.check_itinerary(good, b.R, b.ctx)['ok']

    def tamper(what, f, cls):
        nonlocal misses
        it = copy.deepcopy(good)
        f(it)
        res = C.check_itinerary(it, b.R, b.ctx)
        hit = any(f'[{cls}]' in e for e in res['errors'])
        misses += not hit
        print(f'{"ok  " if hit else "MISS"} tamper: {what} -> {"; ".join(res["errors"][:2])[:230]}')
    tamper('leg 0 departs one minute later', lambda it: it['legs'][0].update(dep_abs=it['legs'][0]['dep_abs'] + 1), 'a')
    tamper('leg 1 on a day-1 instance that does not exist', lambda it: it['legs'][1].update(
        train_id=it['legs'][1]['train_id'] + '@+1440'), 'a')
    tamper('leg 1 boards at Z instead of Y (legs do not connect)', lambda it: it['legs'][1].update(
        **{'from': 'Z', 'dep_abs': T('10:20')}), 'd')
    tamper('ridden_km + 0.1', lambda it: it.update(ridden_km=it['ridden_km'] + 0.1), 'e')
    tamper('extra_km halved', lambda it: it['turnbacks'][0].update(extra_km=it['turnbacks'][0]['extra_km'] / 2), 'e')
    tamper('leg 0 km + 1', lambda it: it['legs'][0].update(km=it['legs'][0]['km'] + 1), 'e')
    tamper('to_off cleared', lambda it: it['legs'][0].update(to_off=False), 'e')
    tamper('tb cleared', lambda it: it['legs'][1].update(tb=None), 'e')
    tamper('transfer off_route cleared', lambda it: it['transfers'][0].update(off_route=False), 'e')
    tamper('apex renamed', lambda it: it['turnbacks'][0].update(apex='Z'), 'e')
    tamper('overlap_stations invented', lambda it: it['turnbacks'][0].update(overlap_stations=['E']), 'e')
    tamper('turnbacks emptied', lambda it: it.update(turnbacks=[]), 'e')
    tamper('min_required lowered', lambda it: it['transfers'][0].update(min_required=1), 'e')
    tamper('turnbacks[].overlap_level raised', lambda it: it['turnbacks'][0].update(overlap_level=1), 'e')
    tamper('max_overlap_level raised', lambda it: it.update(max_overlap_level=2), 'e')
    tamper('matched[].overlap_level raised', lambda it: it['turnback_cfg']['matched'][0].update(overlap_level=3), 'e')
    tamper('ltdexp_legs = 1', lambda it: it.update(ltdexp_legs=1), 'e')
    tamper('legs[1].ltdexp set', lambda it: it['legs'][1].update(ltdexp=True), 'e')
    b2 = Bench(S, case, 'a', 'forbid', False)
    b2.ctx.tr = S.Transfers({'default': 12})          # the same itinerary under a 12-minute table: wait 11 < 12
    res = C.check_itinerary(good, b2.R, b2.ctx)
    hit = any('[d]' in e for e in res['errors'])
    misses += not hit
    print(f'{"ok  " if hit else "MISS"} transfer time violated -> {res["errors"][0][:120]}')
    b3 = Bench(S, case, 'a', 'forbid', False)
    b3.ctx.ws, b3.ctx.we = T('10:15'), T('10:20')      # window inside the wait at Y, Y not all-night
    res = C.check_itinerary(good, b3.R, b3.ctx)
    hit = any('overnight' in e for e in res['errors'])
    misses += not hit
    print(f'{"ok  " if hit else "MISS"} overnight window inside the wait at Y -> {res["errors"][0][:140]}')
    case.day_sets[0][0][1]['type'] = 'JR-East.LimitedExpress'
    b4 = Bench(S, case, 'a', 'forbid', False)
    res = C.check_itinerary(good, b4.R, b4.ctx)
    hit = any('limited express' in e for e in res['errors'])
    misses += not hit
    print(f'{"ok  " if hit else "MISS"} limited express -> {res["errors"][0][:120]}')
    # policy: a correct itinerary of a wider policy judged under the narrower one
    hc = {n_: (c_, e_) for n_, c_, e_ in hand_cases()}

    def policy(what, cname, cfg_made, cfg_judged, cls):
        nonlocal misses
        case_ = hc[cname][0]
        bm = Bench(S, case_, *cfg_made[:2], False, ltdexp=cfg_made[2])
        eb_, it_ = bm.eng(T('10:00'))
        assert eb_ is not None and C.check_itinerary(it_, bm.R, bm.ctx)['ok'], what
        bj = Bench(S, case_, *cfg_judged[:2], False, ltdexp=cfg_judged[2])
        res_ = C.check_itinerary(it_, bj.R, bj.ctx)
        hit_ = any(f'[{cls}]' in e for e in res_['errors'])
        misses += not hit_
        print(f'{"ok  " if hit_ else "MISS"} policy: {what} -> {"; ".join(res_["errors"][:1])[:200]}')
    n3 = next(n_ for n_ in hc if n_.startswith('E3c'))
    n1 = next(n_ for n_ in hc if n_.startswith('E3a'))
    n4c = next(n_ for n_ in hc if n_.startswith('E4c'))
    n4a = next(n_ for n_ in hc if n_.startswith('E4a'))
    policy('level-3 excursion (allow) judged under ends', n3, ('a', 'allow', 'no'), ('a', 'ends', 'no'), 'b')
    policy('level-1 excursion (ends) judged under forbid', n1, ('a', 'ends', 'no'), ('a', 'forbid', 'no'), 'b')
    policy('limited express on the plain route (all) judged under tb', n4c, ('a', 'forbid', 'all'), ('a', 'forbid', 'tb'), 'd')
    policy('limited express on a chained hop (tb) judged under no', n4a, ('a', 'forbid', 'tb'), ('a', 'forbid', 'no'), 'd')
    print(f'RESULT checker power: {misses} miss(es)')
    return 1 if misses else 0


# ------------------------------------------------------------------------------------------- random cases
def gen_case(rng, idx=0):
    n = rng.randint(4, 7)
    main = [f'M{i}' for i in range(n)]
    segs = [(main[i], main[i + 1], rng.randint(6, 15)) for i in range(n - 1)]
    lo, hi = 0, n - 1
    if n >= 5 and rng.random() < 0.3:
        lo, hi = rng.randint(0, 1), n - 1 - rng.randint(0, 1)
    route = main[lo:hi + 1]
    track = list(segs)                          # edges trains can run on
    rules, hop_via = [], {}
    for bi in range(rng.randint(1, 3)):
        r = rng.random()
        j = lo if r < 0.15 else hi if r < 0.3 else rng.randint(lo, hi) if r < 0.95 else rng.randrange(n)
        k = rng.randint(1, 3)
        zs = [f'{"PQR"[bi]}{q}' for q in range(1, k + 1)]
        prev = main[j]
        blen = []
        for z in zs:
            w = rng.randint(3, 9)
            segs.append((prev, z, w))
            track.append((prev, z, w))
            blen.append(w)
            prev = z
        sec = [main[j]] + zs
        if rng.random() < 0.35:                 # the far end touches the main line: overlap
            cand = [i for i in range(n) if abs(i - j) >= 2]
            if cand:
                t = rng.choice(cand)
                w = rng.randint(3, 9)
                segs.append((zs[-1], main[t], w))
                track.append((zs[-1], main[t], w))
                if rng.random() < 0.7:
                    sec.append(main[t])
                    if rng.random() < 0.3 and 0 <= t + 1 < n and t + 1 != j:
                        sec.append(main[t + 1])
        elif rng.random() < 0.2 and 0 < j:      # fare-graph shortcut main[j-1] - z1, real track via J (HOP_VIA)
            a_, z1 = main[j - 1], zs[0]
            mj = next(w for x, y, w in segs if (x, y) == (main[j - 1], main[j]))
            s = abs(mj - blen[0]) + 1
            if s < mj + blen[0]:
                segs.append((a_, z1, s))
                hop_via[(a_, z1)] = (a_, main[j], z1)
        a, b = max(lo, j - rng.randint(0, 1)), min(hi, j + rng.randint(0, 1))
        if a == b:
            if b < hi:
                b += 1
            elif a > lo:
                a -= 1
        core = main[a:b + 1] if lo <= j <= hi else main[max(0, j - 1):j + 2]
        head = (a == lo and rng.random() < 0.5) or rng.random() < 0.06
        tail = (b == hi and rng.random() < 0.5) or rng.random() < 0.06
        if rng.random() < 0.5:
            pat = (['^'] if head else []) + core + (['$'] if tail else [])
        else:
            pat = (['^'] if tail else []) + core[::-1] + (['$'] if head else [])
        kind, grade = rng.choice(['any', 'any', 'pass']), rng.choice(['a', 'a', 'grey'])
        extra = {}
        if rng.random() < 0.05:
            extra = {'pre_junction': main[j], 'pre_section': sec[:2]}
        rules.append(rule(f'i{bi}', pat, sec, kind, grade, **extra))
        if rng.random() < 0.3:                  # a second instance on the same (j, z1)
            rules.append(rule(f'i{bi}x', pat, sec[:rng.randint(2, len(sec))], rng.choice(['any', 'pass']),
                              rng.choice(['a', 'grey'])))
    rng.shuffle(rules)
    net = S.Network(segs)
    geo = C.Geo(net, hop_via)
    try:
        for x, y in hop_via:
            geo.via(x, y)
    except ValueError:                          # a waypoint pair without a unique shortest path: draw again
        return gen_case(rng, idx)
    tadj = defaultdict(dict)
    for x, y, w in track:
        tadj[x][y] = w
        tadj[y][x] = w
    stations = sorted(tadj)
    recs = []
    span0 = 600
    for ti in range(rng.randint(8, 34)):
        cur = rng.choice(stations)
        path = [cur]
        for _ in range(rng.randint(1, 8)):
            nb = [v for v in tadj[cur] if len(path) < 2 or v != path[-2]]
            if not nb or rng.random() < 0.04:
                nb = list(tadj[cur])            # turn back (dead end, or a rare reversal)
                if rng.random() < 0.5:
                    break
            cur = rng.choice(nb)
            path.append(cur)
        if len(path) < 2:
            continue
        stops = [0] + [i for i in range(1, len(path) - 1) if rng.random() < 0.6] + [len(path) - 1]
        # every hop must ride its real path: the unique shortest path, or a HOP_VIA path
        ok = False
        while not ok:
            ok = True
            for a_, b_ in zip(stops, stops[1:]):
                sub = path[a_:b_ + 1]
                x, y = sub[0], sub[-1]
                via = geo.via(x, y) if x != y else None
                good = (via == sub) if via is not None else (x != y and geo.all_sp(x, y) == [sub])
                if not good and b_ - a_ > 1:
                    stops = sorted(set(stops) | {a_ + 1})
                    ok = False
                    break
                if not good:                    # a single edge that is not the real path of its end points
                    stops = None
                    break
            if stops is None:
                break
        if stops is None:
            continue
        t = span0 + rng.randint(0, 110)
        st = []
        for i, s in enumerate(path):
            if i:
                t += rng.randint(2, 5)
            if i in stops:
                dw = 0 if i in (0, len(path) - 1) else rng.choice([0, 0, 0, 1, 2, 6])
                st.append((s, t, t + dw))
                t += dw
        typ = 'JR-East.LimitedExpress' if rng.random() < 0.05 else 'JR-East.Local'
        rail = rng.choice(['L.A', 'L.B', 'L.C'])
        if len(st) >= 3 and rng.random() < 0.25:    # split into two linked records
            cut = rng.randint(1, len(st) - 2)
            a_id, b_id = f't{ti}a', f't{ti}b'
            how = rng.choice(['both', 'next', 'prev'])
            r1 = rec(a_id, st[:cut] + [(st[cut][0], st[cut][1], st[cut][1])], rail,
                     nxt=[b_id] if how in ('both', 'next') else [], typ=typ)
            r2 = rec(b_id, [(st[cut][0], st[cut][2], st[cut][2])] + st[cut + 1:],
                     rail if rng.random() < 0.6 else rng.choice(['L.A', 'L.B', 'L.C']),
                     prv=[a_id] if how in ('both', 'prev') else [], typ=typ)
            recs += [r1, r2]
        else:
            recs.append(rec(f't{ti}', st, rail, typ=typ))
    day_sets = [(recs, 0, 'day0')]
    if rng.random() < 0.2:
        day_sets.append((recs, rng.choice([37, 60]), 'day1'))
    tcfg = {'default': rng.choice([1, 2, 3, 4]), 'stations': {}, 'pairs': []}
    for s in stations:
        if rng.random() < 0.2:
            tcfg['stations'][s] = rng.choice([0, 5, 12, 30])
    if rng.random() < 0.3:
        tcfg['pairs'].append({'sid': rng.choice(stations), 'railways': ['L.A', 'L.B|L.C'], 'minutes': 9})
    if rng.random() < 0.55:
        ws = rng.randint(610, 700)
        we = ws + rng.randint(5, 45)
    else:
        ws = we = 10 ** 6
    A = {s for s in stations if rng.random() < 0.5}
    return Case(segs, route, {'rules': rules}, day_sets, tcfg, A, ws, we, hop_via, name=f'case{idx}')


# ---- second generator: built around the shapes of engine change E1-E4 (the classic generator above hardly ever
# produces a hop from one section into a later one).  Own code; nothing of tests/tb_chain_fuzz.py is used.
def fix_stops(geo, path, stops):
    """add stops until every hop between consecutive stops rides its real path (the unique shortest path or a
    HOP_VIA path); None if a single edge is not the real path of its end points"""
    stops = sorted(set(stops))
    while True:
        for a_, b_ in zip(stops, stops[1:]):
            sub = path[a_:b_ + 1]
            x, y = sub[0], sub[-1]
            via = geo.via(x, y) if x != y else None
            good = (via == sub) if via is not None else (x != y and geo.all_sp(x, y) == [sub])
            if good:
                continue
            if b_ - a_ == 1:
                return None
            stops = sorted(set(stops) | {a_ + 1 + (b_ - a_ - 1) // 2})
            break
        else:
            return stops


def emit_train(rng, geo, recs, tid, path, t0, p_stop=0.6, ltd_p=0.05, force=(), link_p=0.25):
    """append the record(s) of a train running over `path` from time t0; -> arrival time at the last station (t0 if
    the train could not be built)"""
    if len(path) < 2:
        return t0
    stops = [0, len(path) - 1] + [i for i in range(1, len(path) - 1)
                                  if path[i] in force or path[i - 1] == path[i + 1] or rng.random() < p_stop]
    stops = fix_stops(geo, path, stops)
    if stops is None:
        return t0
    t, st = t0, []
    for i, s_ in enumerate(path):
        if i:
            t += rng.randint(2, 5)
        if i in stops:
            dw = 0 if i in (0, len(path) - 1) else rng.choice([0, 0, 0, 1, 2, 4, 6])
            st.append((s_, t, t + dw))
            t += dw
    typ = 'JR-East.LimitedExpress' if rng.random() < ltd_p else 'JR-East.Local'
    rail = rng.choice(['L.A', 'L.B', 'L.C'])
    if len(st) >= 3 and rng.random() < link_p:      # two linked records
        cut = rng.randint(1, len(st) - 2)
        how = rng.choice(['both', 'next', 'prev'])
        recs.append(rec(f'{tid}a', st[:cut] + [(st[cut][0], st[cut][1], st[cut][1])], rail,
                        nxt=[f'{tid}b'] if how in ('both', 'next') else [], typ=typ))
        recs.append(rec(f'{tid}b', [(st[cut][0], st[cut][2], st[cut][2])] + st[cut + 1:],
                        rail if rng.random() < 0.6 else rng.choice(['L.A', 'L.B', 'L.C']),
                        prv=[f'{tid}a'] if how in ('both', 'prev') else [], typ=typ))
    else:
        recs.append(rec(tid, st, rail, typ=typ))
    return st[-1][1]


def gen_multi(rng, idx=0):
    """2-3 junctions on one route, a section at each (some run back onto the route: overlap levels 1-3; some are
    entered from both ends by two different rules, like 日暮里・東京 / 神田・東京), and timetables made of 'stories'
    feeder -> section 1, connector section 1 (or its junction) -> section 2, exit section 2 -> route, in either
    riding direction, with many non-stop runs, limited expresses, linked and reversing records, plus noise."""
    n = rng.randint(5, 9)
    main = [f'M{i}' for i in range(n)]
    segs = [(main[i], main[i + 1], rng.randint(6, 15)) for i in range(n - 1)]
    lo, hi = 0, n - 1
    if n >= 7 and rng.random() < 0.25:
        lo, hi = rng.randint(0, 1), n - 1 - rng.randint(0, 1)
    route = main[lo:hi + 1]
    cand = list(range(lo, hi + 1))
    js = sorted(rng.sample(cand, 3 if len(cand) >= 6 and rng.random() < 0.35 else 2))
    rules, hop_via, secs = [], {}, []           # secs: (junction main index, section station list incl. J)

    def pattern(j):
        a, b = max(lo, j - rng.randint(0, 1)), min(hi, j + rng.randint(0, 1))
        if a == b:
            if b < hi:
                b += 1
            else:
                a -= 1
        core = main[a:b + 1]
        head = (a == lo and rng.random() < 0.5) or rng.random() < 0.04
        tail = (b == hi and rng.random() < 0.5) or rng.random() < 0.04
        if rng.random() < 0.5:
            return (['^'] if head else []) + core + (['$'] if tail else [])
        return (['^'] if tail else []) + core[::-1] + (['$'] if head else [])
    for bi, j in enumerate(js):
        zs = [f'{"PQR"[bi]}{q}' for q in range(1, rng.randint(1, 3) + 1)]
        prev = main[j]
        for z in zs:
            segs.append((prev, z, rng.randint(3, 9)))
            prev = z
        sec = [main[j]] + zs
        r = rng.random()
        if r < 0.3:                             # the branch runs back onto the main line at t and along it
            ts = [i for i in range(n) if abs(i - j) >= 2]
            if ts:
                t = rng.choice(ts)
                segs.append((zs[-1], main[t], rng.randint(3, 9)))
                if rng.random() < 0.75:
                    sec.append(main[t])
                    step = rng.choice([1, -1])
                    u = t + step
                    while 0 <= u < n and u != j and rng.random() < 0.45 and len(sec) < 7:
                        sec.append(main[u])
                        u += step
                if lo <= t <= hi and t not in js and rng.random() < 0.5:
                    back = [main[t]] + zs[::-1]         # a second rule entering the same branch from the other end
                    back = back[:rng.randint(2, len(back))]
                    rules.append(rule(f'b{bi}', pattern(t), back, rng.choice(['any', 'pass']), rng.choice(['a', 'a', 'grey'])))
                    secs.append((t, back))
        elif r < 0.4 and j > 0:                 # fare-graph shortcut main[j-1] - z1, real track via J (HOP_VIA)
            mj = next(w for x, y, w in segs if (x, y) == (main[j - 1], main[j]))
            bl = next(w for x, y, w in segs if (x, y) == (main[j], zs[0]))
            sh = abs(mj - bl) + 1
            if sh < mj + bl:
                segs.append((main[j - 1], zs[0], sh))
                hop_via[(main[j - 1], zs[0])] = (main[j - 1], main[j], zs[0])
        kind, grade = rng.choice(['any', 'any', 'pass']), rng.choice(['a', 'a', 'a', 'grey'])
        rules.append(rule(f'i{bi}', pattern(j), sec, kind, grade))
        secs.append((j, sec))
        if rng.random() < 0.2:                  # a second instance on the same (j, z1)
            rules.append(rule(f'i{bi}x', pattern(j), sec[:rng.randint(2, len(sec))], rng.choice(['any', 'pass']),
                              rng.choice(['a', 'grey'])))
    if rng.random() < 0.2:                      # a second section at one of the junctions (only one may be ridden)
        j = rng.choice(js)
        zs = [f'S{q}' for q in range(1, rng.randint(1, 2) + 1)]
        prev = main[j]
        for z in zs:
            segs.append((prev, z, rng.randint(3, 9)))
            prev = z
        rules.append(rule('s0', pattern(j), [main[j]] + zs, rng.choice(['any', 'pass']), rng.choice(['a', 'a', 'grey'])))
        secs.append((j, [main[j]] + zs))
    if rng.random() < 0.12:                     # a direct track J - main[t], shorter than the main line: the section
        j = rng.choice(js)                      # [J, main[t]] has two route stations in a row that are not neighbours
        ts = [i for i in range(lo, hi + 1) if abs(i - j) >= 2]
        if ts:
            t = rng.choice(ts)
            dm = sum(w for (x, y, w) in segs[:n - 1][min(j, t):max(j, t)])
            if dm > 4:
                segs.append((main[j], main[t], rng.randint(3, dm - 1)))
                sec = [main[j], main[t]]
                u = t + (1 if t > j else -1)
                if lo <= u <= hi and rng.random() < 0.4:
                    sec.append(main[u])
                rules.append(rule('d0', pattern(j), sec, rng.choice(['any', 'any', 'pass']), 'a'))
                secs.append((j, sec))
    rng.shuffle(rules)
    net = S.Network(segs)
    geo = C.Geo(net, hop_via)
    try:
        for x, y in hop_via:
            geo.via(x, y)
    except ValueError:
        return gen_multi(rng, idx)
    tadj = defaultdict(dict)
    for x, y, w in segs:
        if (x, y) not in hop_via:
            tadj[x][y] = w
            tadj[y][x] = w
    stations = sorted(tadj)
    recs = []
    ltd_p = 0.3 if rng.random() < 0.35 else 0.05
    tn = [0]

    def tid():
        tn[0] += 1
        return f't{tn[0]}'

    def mpath(a, b):                            # along the main line, either direction
        return main[a:b + 1] if a <= b else main[b:a + 1][::-1]
    for _ in range(rng.randint(2, 5)):          # stories
        (ja, sa), (jb, sb) = rng.sample(secs, 2)
        if sa[1] == sb[1]:
            continue
        fwd = rng.random() < 0.5                # riding direction of this story along the main line
        if ja != jb and (ja < jb) != fwd:       # (ja == jb: two sections at ONE junction - an illegal combination
            (ja, sa), (jb, sb) = (jb, sb), (ja, sa)   # that the trains nevertheless offer)
        first, last = (lo, hi) if fwd else (hi, lo)
        ma, mb = rng.randint(1, len(sa) - 1), rng.randint(1, len(sb) - 1)
        t = 600 + rng.randint(0, 70)
        start = first if rng.random() < 0.6 else main.index(rng.choice(mpath(first, ja)))
        feeder = mpath(start, ja) + sa[1:ma + 1]
        r = rng.random()
        if r < 0.12:                            # one record: out to sa[ma], reversing there, on into section b
            t = emit_train(rng, geo, recs, tid(), feeder + sa[ma - 1::-1] + mpath(ja, jb)[1:] + sb[1:mb + 1], t,
                           p_stop=0.3, ltd_p=ltd_p)
        else:
            t = emit_train(rng, geo, recs, tid(), feeder, t, p_stop=0.4, ltd_p=ltd_p) + rng.randint(0, 9)
            m0 = rng.randint(ma, len(sa) - 1) if rng.random() < 0.3 else ma       # the connector may start deeper
            if r < 0.3:                         # connector from J itself (boarding at J after the excursion)
                t2 = emit_train(rng, geo, recs, tid(), sa[m0:0:-1] + [sa[0]], t, p_stop=0.4, ltd_p=ltd_p)
                t = emit_train(rng, geo, recs, tid(), mpath(ja, jb) + sb[1:mb + 1], t2 + rng.randint(0, 9),
                               p_stop=0.2, ltd_p=ltd_p)
            else:                               # from inside section a: chained (or calling at J: on board)
                force = (sa[0],) if rng.random() < 0.3 else ()
                tail_ = []
                if ja != jb and rng.random() < 0.12:    # the same record reverses at sb[mb] and runs out again
                    tail_ = sb[mb - 1::-1] + mpath(jb, last)[1:]
                t = emit_train(rng, geo, recs, tid(), sa[m0:0:-1] + mpath(ja, jb) + sb[1:mb + 1] + tail_, t,
                               p_stop=0.15, ltd_p=ltd_p, force=force)
        t += rng.randint(0, 9)
        if rng.random() < 0.25 and mb < len(sb) - 1:      # further out on another train first
            m2 = rng.randint(mb + 1, len(sb) - 1)
            t = emit_train(rng, geo, recs, tid(), sb[mb:m2 + 1], t, ltd_p=ltd_p) + rng.randint(0, 9)
            mb = m2
        end = last if rng.random() < 0.7 else main.index(rng.choice(mpath(jb, last)))
        emit_train(rng, geo, recs, tid(), sb[mb:0:-1] + mpath(jb, end), t, p_stop=0.4, ltd_p=ltd_p)
    for _ in range(rng.randint(1, 4)):          # trains along the whole route
        a_, b_ = (lo, hi) if rng.random() < 0.5 else (hi, lo)
        emit_train(rng, geo, recs, tid(), mpath(a_, b_), 600 + rng.randint(0, 150), p_stop=0.7, ltd_p=ltd_p)
    for _ in range(rng.randint(4, 14)):         # noise: random runs over the track graph
        cur = rng.choice(stations)
        path = [cur]
        for _ in range(rng.randint(1, 8)):
            nb = [v for v in tadj[cur] if len(path) < 2 or v != path[-2]]
            if not nb or rng.random() < 0.05:
                nb = list(tadj[cur])
                if rng.random() < 0.5:
                    break
            cur = rng.choice(nb)
            path.append(cur)
        emit_train(rng, geo, recs, tid(), path, 600 + rng.randint(0, 150), ltd_p=ltd_p)
    rng.shuffle(recs)
    day_sets = [(recs, 0, 'day0')]
    if rng.random() < 0.15:
        day_sets.append((recs, rng.choice([37, 60]), 'day1'))
    tcfg = {'default': rng.choice([1, 2, 3, 4]), 'stations': {}, 'pairs': []}
    for s_ in stations:
        if rng.random() < 0.15:
            tcfg['stations'][s_] = rng.choice([0, 5, 12, 30])
    if rng.random() < 0.3:
        tcfg['pairs'].append({'sid': rng.choice(stations), 'railways': ['L.A', 'L.B|L.C'], 'minutes': 9})
    if rng.random() < 0.5:
        ws = rng.randint(610, 720)
        we = ws + rng.randint(5, 45)
    else:
        ws = we = 10 ** 6
    A = {s_ for s_ in stations if rng.random() < 0.5}
    return Case(segs, route, {'rules': rules}, day_sets, tcfg, A, ws, we, hop_via, name=f'case{idx}')


MULTI_SHARE = 0.6           # share of gen_multi cases in the random test (the rest: the classic gen_case)


def gen_any(seed, i):
    """case i of a seed -> (case, rng); the flavour is drawn from its own stream, so the classic cases of a seed are
    the same as in the earlier verification"""
    rng = random.Random(seed * 1000003 + i)
    if random.Random(seed * 7919 + i * 31 + 5).random() < MULTI_SHARE:
        case = gen_multi(rng, i)
    else:
        case = gen_case(rng, i)
    return case, rng


def describe(case):
    L = [f'  segs={case.segs}', f'  route={case.route}', f'  rules={case.rules}', f'  tcfg={case.tcfg}',
         f'  A={sorted(case.A)} W=[{case.ws},{case.we}] hop_via={case.hop_via}']
    for recs, off, tag in case.day_sets:
        L.append(f'  day set {tag} +{off}:')
        for r in recs:
            L.append(f'    {r["id"]} {r["railway"]} {r["type"].split(".")[-1]} next={r["next"]} prev={r["prev"]} '
                     + ' '.join(f'{s}@{a}/{d}' for s, a, d in r['stops']))
    return '\n'.join(L)


def run_random(ENG, n, seed, verbose=True, stop_after=3, stats=None):
    bad = 0
    nfail = 0
    for i in range(n):
        case, rng = gen_any(seed, i)
        case.name = f'seed{seed}/case{i}'
        probs = diff_case(ENG, case, deep=True, rng=rng)
        if stats is not None:
            stats['cases'] += 1
        if probs:
            bad += len(probs)
            nfail += 1
            if verbose:
                print(f'FAIL {case.name}: {len(probs)} problem(s)')
                for p in probs[:5]:
                    print('     ', p[:700])
                if nfail <= 2:
                    print(describe(case))
            if nfail >= stop_after:
                break
    return bad


def coverage(n, seed):
    """how much the random cases exercise: feasible plans, excursions ridden, kinds, pass, overnight, new shapes"""
    st = defaultdict(int)
    for i in range(n):
        case, rng = gen_any(seed, i)
        for reverse in (False, True):
            for mode, overlap, lx, dp in case_configs(case):
                try:
                    b = Bench(S, case, mode, overlap, reverse, ltdexp=lx)
                except Exception:      # noqa: BLE001
                    st['setup errors'] += 1
                    continue
                st['configs'] += 1
                st['excursions matched'] += len(b.excs)
                st['pass excursions matched'] += sum(e['kind'] == 'pass' for e in b.excs)
                st['excursions at a terminus'] += sum(e['j'] in (0, len(b.R) - 1) for e in b.excs)
                st['excursions with overlap'] += sum(bool(e['overlap_stations']) for e in b.excs)
                for e in b.excs:
                    st[f'matched sections of level {e["levels"][-1]} ({overlap})'] += 1
                st['unsupported'] += len(b.unsup)
                for d in b.first_deps()[0]:
                    eb, it = b.eng(d)
                    st['first departures'] += 1
                    if eb is None:
                        continue
                    st['feasible plans'] += 1
                    res = C.check_itinerary(it, b.R, b.ctx)
                    tbs = it.get('turnbacks') or []
                    st['plans riding an excursion'] += bool(tbs)
                    st['plans riding 2+ excursions'] += len(tbs) >= 2
                    st['pass excursions ridden'] += sum(t['kind'] == 'pass' for t in tbs)
                    st['turns before the far end'] += sum(
                        t['apex'] != next(m['section'][-1] for m in it['turnback_cfg']['matched']
                                          if m['iid'] == t['iid']) for t in tbs)
                    st['plans waiting through the window'] += bool(it.get('overnight') and it['overnight']['pieces'])
                    st['legs over linked records'] += sum('→' in l['train'] for l in it['legs'])
                    sh = res['info'].get('shapes') or {}
                    st['plans with a chained hop (E2)'] += bool(sh.get('chain'))
                    st['plans with a chained limited-express hop'] += bool(sh.get('chain_ltd'))
                    st['plans with a hop from J after e1 into a later section (E1)'] += bool(sh.get('j2in'))
                    st['  of these on board through J'] += bool(sh.get('j2in_onboard'))
                    st[f'plans riding a limited express, ltdexp={lx}'] += bool(sh.get('ltd_hops'))
                    if tbs:
                        st[f'plans by max overlap level {it.get("max_overlap_level")} ({overlap})'] += 1
    return dict(st)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['hand', 'random', 'mutants', 'coverage', 'gap', 'checker'])
    ap.add_argument('--n', type=int, default=None)
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--only', help='mutants: comma list of name prefixes')
    ap.add_argument('--jobs', type=int, default=1, help='mutants: parallel processes')
    ap.add_argument('--ref-mode', choices=RT.REF_MODES, default='walk')
    args = ap.parse_args(argv)
    global REF_MODE
    REF_MODE = args.ref_mode
    if args.cmd == 'gap':
        return run_gap()
    if args.cmd == 'checker':
        return run_checker_power()
    E0 = S
    if args.cmd == 'hand':
        bad = run_hand(E0)
        print(f'RESULT hand: {bad} problem(s) in {len(hand_cases())} cases')
        return 1 if bad else 0
    if args.cmd == 'random':
        n = args.n or 1500
        st = {'cases': 0}
        bad = run_random(E0, n, args.seed, stats=st)
        if REF_MODE == 's3':
            print(f'old S3 letter vs wider definitions, over {GAPS["compared"]} first departures with >= 2 excursions '
                  f'matched: {GAPS["nochain"]} differ under nochain (J2 -> E-in of a later excursion), {GAPS["walk"]} '
                  f'under walk (+ chained single hops)')
            for x in GAPS['examples']:
                print('   e.g.', x)
        print('engine plans accepted by the checker, by shape:', dict(sorted(SHAPES.items())))
        print(f'RESULT random: {bad} problem(s) in {st["cases"]} cases (seed {args.seed}, reference mode {REF_MODE})')
        return 1 if bad else 0
    if args.cmd == 'coverage':
        for k, v in coverage(args.n or 300, args.seed).items():
            print(f'  {k}: {v}')
        return 0
    n = args.n or 300
    names = [x for x in MUTANTS if not args.only or any(x.startswith(o) for o in args.only.split(','))]
    _MJ.update({'n': n, 'seed': args.seed})
    if args.jobs > 1 and len(names) > 1:
        import multiprocessing as mp
        with mp.get_context('fork').Pool(min(args.jobs, len(names))) as pool:
            rows = pool.map(_mutant_job, names, chunksize=1)
    else:
        rows = [_mutant_job(x) for x in names]
    missed = []
    for name, h, r in rows:
        print(f'{"detected" if h or r else "MISSED  "}  {name}: hand problems {h}, random problems {r}')
        if not (h or r):
            missed.append(name)
    print(f'RESULT mutants: {len(missed)} undetected of {len(names)}: {missed}')
    return 1 if missed else 0


_MJ = {}


def _mutant_job(name):
    ENG = load_engine(name)
    h = run_hand(ENG, verbose=False)
    r = run_random(ENG, _MJ['n'], _MJ['seed'], verbose=False, stop_after=1)
    return name, h, r


if __name__ == '__main__':
    sys.exit(main())
