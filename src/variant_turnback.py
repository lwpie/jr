#!/usr/bin/env python3
"""WHAT-IF variant v2: 折り返し乗車の特例 (turn-back specials, 旅客営業規則 第160条の2 / 第160条の4第2項).

The specials let the rider leave a 大回り route at a junction J where the route turns in a specified way, ride
an off-route section J, z1, ..., zk out to an apex and back to J.  Per station pair this script computes the
maximum ACTUALLY RIDDEN distance (a GRAPH UPPER BOUND; src/schedule.py decides later whether it can be ridden)

    ridden10(P, S) = route10(P) + sum over claimed turn-backs of 2 * dist10(J -> apex)   (+ 2 * len(pre_section))

over simple paths P from A to B and compatible claim sets S whose patterns occur on P, for 12 configurations
cfg = <mode>-<overlap>-<ltd>:
    mode     'a'      : rules of grade 'a' only;   'grey' : grades 'a' and 'grey' (尾久問題)
    overlap  (policy S1 of research/turnback_crosscheck.md; levels O0..O3 per excursion, see overlap_level())
             'forbid' : every excursion O0: the section is cut before its first station on P
             'ends'   : O0..O2 allowed, O3 not: an option (iid, apex) is unavailable for a pair (A, B) if A or B is
                        among z1..z_apex (or the pre_section); shorter apexes stay available      <- HEADLINE
             'allow'  : no restriction
    ltd      'noltd'  : a 'pass' instance (第160条の4) needs a NON-limited-express train hop through J;
             'ltd'    : a train hop of any class
Rule data: data/turnback_rules.json (read generically; version and sha are printed and stored).

PASS FLAGS (static, deliberately optimistic).  The stop-to-stop train hops are built with the scheduler's own
loader (src/schedule.py: SaturdayHoliday records + the official night file).  A hop x->y "enables" a pass
instance (junction J, section J,z1..zk, pattern [u, J, v]) if its real path (schedule.HOP_VIA where listed, else
any shortest path, as the scheduler's rule 1) runs  side..u|v, J, z1..z_m'  (into the section, hop ends at z_m')
or the reverse (out of the section).  Apex z_m is claimable if some enabling hop ends/starts at z_m' and z_m is
reachable from z_m' by further hops inside the section (outward for an entering hop, backward for a leaving
one).  Whether the far end of that hop fits the route is NOT checked (the scheduler does that per route).

METHOD (exact; the validated frontier-DP solver build/solver answers all path questions)
  An *option* = turn-back instance + apex.  For a set S of mutually compatible options a variant graph is
  derived from data/sgraph.txt: for every option, at every interior core station of its pattern all edges
  except the two pattern edges are deleted, at an anchored terminus ('^'/'$') all edges except the pattern
  edge (the variant then only applies to pairs having that station as A or B), and M = 1,000,000 (> total
  graph weight) is added to ONE pattern edge; under 'forbid' all edges at the claimed off-route stations are
  deleted.  longest(A, B) in the variant >= |S| * M  <=>  some simple A-B path realises every option of S
  (then route10 = result - |S| * M is the longest such path).  max over S of route10(S) + bonus(S) is exact.
  Compatibility of two options: different instances, different physical excursions (an excursion = (junction,
  first section station), pre_section likewise: two instances describing the SAME excursion -- e.g. 160-2-7c-*
  and 160-4-higashikanagawa, both 東神奈川->横浜 -- are counted once), no contradicting forced/deleted edges and
  (forbid) neither deletes a station of the other's pattern.  The v1 rule "options sharing an interior pattern
  station are incompatible" is checked generically to be implied by these (report: compatibility audit).
  Speed: every variant is written as a CONTRACTED graph (stations of degree != 2 become nodes, chains of degree-2
  stations become weighted edges); an endpoint inside a chain leaves towards one chain end with that chain edge
  forbidden (solver f1/f2), plus the direct ride along a common chain.  The empty variant is checked against
  pairs.parquet longest10 for EVERY evaluated pair; every reported route is recovered with 'solver kbest' and
  re-verified in Python against tokyo_segments; the headline routes are re-derived on the UNCONTRACTED graph.
  Search: per pair, sets are evaluated level-wise (a set is queried only if all its subsets one smaller are
  realised) with branch and bound: bound(S) = min route10 over its evaluated subsets + max bonus of any
  compatible superset of S valid for the pair.  In 'ends'/'allow' only the largest apex valid for the pair is
  searched per instance (same variant graph, larger bonus).  Ladder: thresholds = cumulative best of the pair's
  fare level -> exact level values; such pair values are only lower bounds (exact=False).

ENUMERATION (subcommand 'enumerate'): ALL triples (pair, route, claimed set S with apexes) with ridden10 >= T:
  the search above with the fixed threshold T-1 and no apex dominance yields every set S with
  real(S) + bonus(S) >= T (bounds are monotone under inclusion); for each such S 'solver kbest' on the
  forced-pattern variant is run with K = 256, 4096, ... until the K-th value is below T - bonus(S) + |S|M or the
  path count is exhausted.  Triples that differ only by an instance describing the same physical excursion are
  merged (alternatives listed in 'iids').

Outputs: data/parquet/pairs_turnback.parquet, out/variant_turnback.json, out/variant_turnback_report.txt,
  out/routes_turnback/tb_<cfg>_p<nn>.json (minimum-fare top 20 pairs), _r<nn> (top 20 routes = triples),
  _L<ticket> (fare-ladder level where the champion changes).  Cache: data/work/turnback/.

Usage: .venv/bin/python -I src/variant_turnback.py [--threads 8] [--force] [--rules PATH] [--skip-ladder]
                                                   [--full-selfcheck]
       .venv/bin/python -I src/variant_turnback.py enumerate --cfg CFG --min-ridden KM [--fare 160]
              [--pairs a_idx,b_idx ...] [--max N] [--brute] --out FILE.json
"""
import argparse
import hashlib
import itertools
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

import duckdb
import pyarrow as pa

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
import pipeline  # noqa: E402  (route helpers only)

DATA = os.path.join(ROOT, "data")
PQ = os.path.join(DATA, "parquet")
WORK = os.path.join(DATA, "work", "turnback")
OUT = os.path.join(ROOT, "out")
RDIR = os.path.join(OUT, "routes_turnback")
SGRAPH = os.path.join(DATA, "sgraph.txt")
SOLVER = os.path.join(ROOT, "build", "solver")
MBIG = 1_000_000
INT_LIMIT = (2 ** 31 - 1) // 4          # solver: total edge weight must be <= INT_MAX / 4
MODES = ("a", "grey")
OVERLAPS = ("forbid", "ends", "allow")
LTDS = ("noltd", "ltd")
CFGS = [(m, o, l) for m in MODES for o in OVERLAPS for l in LTDS]
HEADLINE = ("a", "ends", "noltd")
CHAMP = ("北小金", "馬橋", 10354)        # simple-path champion at the minimum fare (out/routes/mf001.json)
NTOP = 20
V1_JSON = os.path.join(WORK, "v1_variant_turnback.json")
NOTE = ("WHAT-IF variant '折り返し乗車の特例' (旅客営業規則 第160条の2 / 第160条の4第2項), v2: at listed junctions where "
        "the route turns in a listed way, the rider may ride out along an off-route section and back to the junction; "
        "ridden10 = route length + 2 x (junction -> apex) for every claimed turn-back (+ 2 x pre_section for the "
        "compound 羽沢横浜国大 rule).  All values are GRAPH UPPER BOUNDS; the timetable scheduler decides whether a "
        "route can be ridden.  cfg = mode-overlap-ltd: mode 'a' = article wording, 'grey' = also the 尾久問題 staff "
        "practice; overlap 'forbid' = excursions may not touch the route (O0), 'ends' = they may share stations / "
        "segments with the route but not contain its own first or last station (O0-O2; headline), 'allow' = no "
        "restriction; ltd 'noltd' = a 第160条の4 turn-back needs a non-limited-express train passing the junction, "
        "'ltd' = any train (static, optimistic flag: the far end of the train hop is not matched to the route).  "
        "Two instances describing the same physical excursion (same junction and first section station) count once.")

REPORT = []


def say(*a):
    s = " ".join(str(x) for x in a)
    REPORT.append(s)
    print(s, flush=True)


def cfg_name(cfg):
    return "-".join(cfg)


def parse_cfg(s):
    t = tuple(s.split("-"))
    if t not in CFGS:
        raise SystemExit(f"unknown cfg {s!r}; one of {', '.join(cfg_name(c) for c in CFGS)}")
    return t


def pq(name):
    return os.path.join(PQ, name + ".parquet")


def sha(*parts):
    h = hashlib.sha256()
    for p in parts:
        h.update(p if isinstance(p, bytes) else str(p).encode())
        h.update(b"\x00")
    return h.hexdigest()[:24]


def km(x):
    return f"{x / 10:.1f}"


# ============================================================================ base data
class Base:
    def __init__(self):
        with open(SGRAPH) as f:
            self.n, self.m = map(int, f.readline().split())
            self.edges = [tuple(map(int, f.readline().split())) for _ in range(self.m)]
        self.wtot = sum(w for *_, w in self.edges)
        self.c = duckdb.connect()
        self.sids = [r[0] for r in self.c.execute(f"select sid from '{pq('station_index')}' order by idx").fetchall()]
        assert len(self.sids) == self.n
        self.idx = {s: i for i, s in enumerate(self.sids)}
        self.inc = defaultdict(list)
        self.eid = {}
        for e, (u, v, w) in enumerate(self.edges):
            assert u != v and frozenset((u, v)) not in self.eid, "sgraph must be simple"
            self.inc[u].append(e)
            self.inc[v].append(e)
            self.eid[frozenset((u, v))] = e
        # independent segment lengths (km from tokyo_segments, not the solver graph file)
        self.segkm = {}
        for a, b, k in self.c.execute(f"select a,b,km from '{pq('tokyo_segments')}'").fetchall():
            self.segkm[frozenset((a, b))] = round(k * 10)
        cols = ["a_idx", "b_idx", "a", "b", "longest10", "dist10", "fare_ticket"]
        rows = self.c.execute(f"select {','.join(cols)}, sold from '{pq('pairs')}' order by a_idx,b_idx").fetchall()
        # self.pairs = the SOLD pairs only (every fare class / ladder / minimum-fare iteration); pairs with
        # sold = false (data/unsold_pairs.json, e.g. 北千住–綾瀬, 第16条の5; fares NULL) are kept in pairs_all so
        # that pair() still gives longest10 / dist10 for any two stations
        self.pairs_all = {(r[0], r[1]): r[:7] for r in rows}
        self.pairs = {(r[0], r[1]): r[:7] for r in rows if r[7]}
        self.ladder = self.c.execute(f"select fare_ticket, best10, frontier from '{pq('ladder')}' order by 1").fetchall()
        self.minf = min(r[6] for r in self.pairs.values())

    def w(self, u, v):
        return self.edges[self.eid[frozenset((u, v))]][2]

    def pair(self, a, b):
        return self.pairs_all[(min(a, b), max(a, b))]


# ============================================================================ rules
class Option:
    pass


def load_rules(B, path):
    raw = open(path, "rb").read()
    d = json.loads(raw)
    insts = []
    for r in d["rules"]:
        for ins in r["instances"]:
            pat = list(ins["pattern"])
            a0 = bool(pat) and pat[0] == "^"
            a1 = bool(pat) and pat[-1] == "$"
            core = [x for x in pat if x not in ("^", "$")]
            assert len(core) == len(pat) - a0 - a1, f"{ins['iid']}: anchor inside the pattern"
            assert len(core) >= 2, f"{ins['iid']}: pattern needs >= 2 stations"
            for nm in core + ins["section"] + ins.get("pre_section", []):
                assert nm in B.idx, f"{ins['iid']}: unknown station {nm}"
            sec = [B.idx[x] for x in ins["section"]]
            pre = [B.idx[x] for x in ins.get("pre_section", [])]
            cst = [B.idx[x] for x in core]
            assert len(set(cst)) == len(cst)
            for seq in (cst, sec, pre):
                for u, v in zip(seq, seq[1:]):
                    assert frozenset((u, v)) in B.eid, f"{ins['iid']}: {B.sids[u]}-{B.sids[v]} is not a segment"
            assert len(sec) >= 2 and B.sids[sec[0]] == ins["junction"], ins["iid"]
            assert ins["junction"] in core, f"{ins['iid']}: junction must be on the route pattern"
            assert len(set(sec)) == len(sec) and not (set(sec[1:]) & set(cst)), \
                f"{ins['iid']}: section stations must be off the pattern"
            if pre:
                assert B.sids[pre[0]] == ins.get("pre_junction") and ins["pre_junction"] in core, ins["iid"]
                assert not (set(pre[1:]) & set(cst)), ins["iid"]
            assert ins["turn_at"] in ("end", "any"), ins["iid"]
            assert r["kind"] in ("any", "pass") and r["grade"] in ("a", "grey"), r["id"]
            if r["kind"] == "pass":
                assert not a0 and not a1 and not pre, f"{ins['iid']}: pass instances are never anchored / compound"
                assert 0 < core.index(ins["junction"]) < len(core) - 1, f"{ins['iid']}: pass junction must be interior"
            insts.append({"iid": ins["iid"], "rule": r["id"], "kind": r["kind"], "grade": r["grade"],
                          "core": cst, "anc0": a0, "anc1": a1, "junction": B.idx[ins["junction"]],
                          "section": sec, "pre": pre, "turn_at": ins["turn_at"], "pattern": pat})
    ids = [i["iid"] for i in insts]
    assert len(set(ids)) == len(ids), "duplicate iid"
    return d, raw, insts


def path_len(B, seq):
    return sum(B.w(u, v) for u, v in zip(seq, seq[1:]))


def make_options(B, insts, cfg, pass_apex):
    """all options (instance, apex) of cfg.  pass_apex[iid][ltd] = claimable apex indices of a 'pass' instance."""
    mode, overlap, ltd = cfg
    allowed_grades = {"a"} if mode == "a" else {"a", "grey"}
    opts = []
    for ins in insts:
        if ins["grade"] not in allowed_grades:
            continue
        sec = ins["section"]
        apexes = [len(sec) - 1] if ins["turn_at"] == "end" else list(range(1, len(sec)))
        if ins["kind"] == "pass":
            apexes = [k for k in apexes if k in pass_apex[ins["iid"]][ltd]]
        core = ins["core"]
        pe = [B.eid[frozenset((u, v))] for u, v in zip(core, core[1:])]
        for k in apexes:
            o = Option()
            o.ins = ins
            o.iid = ins["iid"]
            o.apex = sec[k]
            o.apex_k = k
            o.section = sec[:k + 1]
            o.extra_main = 2 * path_len(B, sec[:k + 1])
            o.extra_pre = 2 * path_len(B, ins["pre"]) if ins["pre"] else 0
            o.bonus = o.extra_main + o.extra_pre
            o.req = set(pe)
            o.interior = set(core[1:-1])
            o.core = set(core)
            o.anchors = set()
            forced = {}
            for k2, c in enumerate(core[1:-1], 1):
                forced[c] = {pe[k2 - 1], pe[k2]}
            if ins["anc0"]:
                forced[core[0]] = {pe[0]}
                o.anchors.add(core[0])
            if ins["anc1"]:
                forced[core[-1]] = {pe[-1]}
                o.anchors.add(core[-1])
            # the excursion: off-route stations and segments (section up to the apex, plus the pre_section)
            o.exc_st = set(o.section[1:]) | set(ins["pre"][1:])
            o.exc_edges = [(u, v) for u, v in zip(o.section, o.section[1:])] + \
                          [(u, v) for u, v in zip(ins["pre"], ins["pre"][1:])]
            # physical excursion keys (junction, first section station): one claim per key
            o.ekeys = {(ins["junction"], sec[1])} | ({(ins["pre"][0], ins["pre"][1])} if ins["pre"] else set())
            o.xkey = (ins["junction"], tuple(o.section), tuple(ins["pre"]))     # excursion incl. apex
            o.deleted_st = set(o.exc_st) if overlap == "forbid" else set()
            dele = set()
            for c, keep in forced.items():
                dele |= set(B.inc[c]) - keep
            for s in o.deleted_st:
                dele |= set(B.inc[s])
            o.dele = dele
            o.forced = forced
            o.medge = pe[0]
            o.junctions = {ins["junction"]} | ({ins["pre"][0]} if ins["pre"] else set())
            o.bad_end = set(o.interior)       # A or B there -> option invalid for the pair
            if overlap in ("forbid", "ends"):
                o.bad_end |= o.exc_st
            o.label = f"{o.iid}@{B.sids[o.apex]}"
            opts.append(o)
    for i, o in enumerate(opts):
        o.id = i
    return opts


def compat_matrix(opts, overlap):
    """-> (comp matrix, audit dict).  audit counts option pairs (of different instances) by reason."""
    n = len(opts)
    comp = [[False] * n for _ in range(n)]
    audit = Counter()
    interior_only = []
    for i in range(n):
        for j in range(i + 1, n):
            a, b = opts[i], opts[j]
            if a.ins is b.ins:
                continue
            edge_ok = not (a.dele & b.req) and not (b.dele & a.req)
            del_ok = not (a.deleted_st & b.core) and not (b.deleted_st & a.core)
            exc_ok = not (a.ekeys & b.ekeys)
            ok = edge_ok and del_ok and exc_ok
            comp[i][j] = comp[j][i] = ok
            if not exc_ok:
                audit["same physical excursion"] += 1
            if ok and (a.interior & b.interior):
                interior_only.append((a.label, b.label))       # v1 rule would exclude these, v2 does not
            if ok and (a.junctions & b.junctions):
                audit["same junction, different excursion, compatible"] += 1
    audit["excluded only by the v1 shared-interior-station rule"] = len(interior_only)
    return comp, dict(audit), interior_only


class CliqueTools:
    """Max-weight / counting of compatible subsets, decomposed into components of the INCOMPATIBILITY graph
    (options of different components are always compatible, so subsets combine freely)."""

    def __init__(self, opts, comp):
        self.opts, self.comp = opts, comp
        self.nb = [frozenset(j for j in range(len(opts)) if comp[i][j]) for i in range(len(opts))]
        self.memo = {}
        self.cmemo = {}

    def components(self, cand):
        cand = set(cand)
        out = []
        while cand:
            s = cand.pop()
            comp_, stack = {s}, [s]
            while stack:
                x = stack.pop()
                for y in list(cand):
                    if not self.comp[x][y]:
                        cand.discard(y)
                        comp_.add(y)
                        stack.append(y)
            out.append(frozenset(comp_))
        return out

    def _mwc(self, cand):
        if not cand:
            return 0
        r = self.memo.get(cand)
        if r is None:
            comps = self.components(cand)
            if len(comps) > 1:
                r = sum(self._mwc(c) for c in comps)
            else:
                o = min(cand)
                r = max(self._mwc(cand - {o}), self.opts[o].bonus + self._mwc(cand & self.nb[o]))
            self.memo[cand] = r
        return r

    def max_ext(self, S, valid):
        """max bonus of a compatible superset of S using options of `valid` only."""
        cand = frozenset(valid)
        for o in S:
            cand &= self.nb[o]
        return sum(self.opts[o].bonus for o in S) + self._mwc(cand - frozenset(S))

    def count(self, cand):
        """number of compatible subsets (incl. empty)."""
        def cnt(c):
            if not c:
                return 1
            r = self.cmemo.get(c)
            if r is not None:
                return r
            comps = self.components(c)
            if len(comps) > 1:
                r = 1
                for x in comps:
                    r *= cnt(x)
            else:
                o = min(c)
                r = cnt(c - {o}) + cnt(c & self.nb[o])
            self.cmemo[c] = r
            return r
        return cnt(frozenset(cand))


# ============================================================================ pass flags (timetable, scheduler loader)
def pass_table(B, insts):
    """V3: per 'pass' instance the train hops that run through the junction without stopping into / out of the
    section, by class (non-ltd / ltd) and pattern side; claimable apex indices per ltd setting."""
    import schedule as SCH
    t0 = time.time()
    net = SCH.load_network()
    recs = SCH.load_records("SaturdayHoliday")
    night_path = SCH.DEF_ALLNIGHT
    # only the train records are used here (no overnight rule, so the overnight-wait policy does not apply)
    night, _A, _cancels = SCH.load_night(night_path, extra=None)
    hops = defaultdict(lambda: [0, 0])          # (x, y) -> [non-ltd count, ltd count]
    hop_ex = {}
    stops_at = Counter()
    outside = 0
    for src, rs in (("regular", recs), ("night", night)):
        for r in rs:
            ltd = 1 if "LimitedExpress" in (r["type"] or "") else 0
            st = r["stops"]
            for s in st:
                stops_at[s[0]] += 1
            for k in range(len(st) - 1):
                x, y = st[k][0], st[k + 1][0]
                if x == y:
                    continue
                if x not in net.adj or y not in net.adj:
                    outside += 1
                    continue
                hops[(x, y)][ltd] += 1
                hop_ex.setdefault((x, y, ltd), f"{r.get('railway', '').split('.')[-1]} {r.get('number', '')}")
    INF = 1 << 30
    tab = {}
    for ins in insts:
        if ins["kind"] != "pass":
            continue
        J = B.sids[ins["junction"]]
        sec = [B.sids[x] for x in ins["section"]]
        core = [B.sids[x] for x in ins["core"]]
        ji = core.index(J)
        sides = [core[ji - 1], core[ji + 1]]
        dz = [0]
        for a, b in zip(sec, sec[1:]):
            dz.append(dz[-1] + net.adj[a][b])
        zi = {s: m for m, s in enumerate(sec) if m}
        cnt = Counter()                       # (cls, side, dir) -> number of train hops
        ex = defaultdict(list)
        ends = {0: defaultdict(set), 1: defaultdict(set)}    # cls -> dir -> section indices m'
        fwd = {0: set(), 1: set()}
        bwd = {0: set(), 1: set()}
        for (x, y), cl in hops.items():
            mx, my = zi.get(x), zi.get(y)
            if mx is not None and my is not None:            # hop inside the section
                via = net.via(x, y)
                if via is None and net.dist_from(x).get(y, INF) == abs(dz[my] - dz[mx]):
                    for c in (0, 1):
                        if cl[c]:
                            (fwd if mx < my else bwd)[c].add((mx, my))
                continue
            for d, (zend, far) in (("in", (y, x)), ("out", (x, y))):
                m = zi.get(zend)
                if m is None or far == J or far in zi:
                    continue
                via = net.via(x, y)
                for s in sides:
                    if via is not None:
                        path = via if d == "in" else via[::-1]
                        ok = path[-(m + 2):] == [s, J] + sec[1:m + 1]
                    else:
                        df = net.dist_from(far)
                        ok = df.get(s, INF) + net.adj[s][J] + dz[m] == df.get(zend, -1)
                    if not ok:
                        continue
                    for c in (0, 1):
                        if cl[c]:
                            cnt[(c, s, d)] += cl[c]
                            ends[c][d].add(m)
                            if len(ex[c]) < 3:
                                ex[c].append(f"{x}->{y} ({hop_ex.get((x, y, c), '')}; {cl[c]} hops)")
        k = len(sec) - 1
        apex = {}
        for name, classes in (("noltd", (0,)), ("ltd", (0, 1))):
            F = set().union(*(fwd[c] for c in classes))
            Bk = set().union(*(bwd[c] for c in classes))
            reach = set().union(*(ends[c]["in"] for c in classes))
            ch = True
            while ch:
                ch = False
                for a, b in F:
                    if a in reach and b not in reach:
                        reach.add(b)
                        ch = True
            back = set().union(*(ends[c]["out"] for c in classes))   # stations from which a passing exit is reachable
            ch = True
            while ch:
                ch = False
                for a, b in Bk:
                    if b in back and a not in back:
                        back.add(a)
                        ch = True
            apex[name] = {m for m in range(1, k + 1) if m in reach or m in back}
        tab[ins["iid"]] = {"iid": ins["iid"], "junction": J, "sides": sides, "section": sec,
                           "stops_at_junction": stops_at.get(J, 0),
                           "hops": {f"{'ltd' if c else 'non_ltd'}|{s}|{d}": n for (c, s, d), n in sorted(cnt.items())},
                           "non_ltd": sum(n for (c, _, _), n in cnt.items() if c == 0),
                           "ltd": sum(n for (c, _, _), n in cnt.items() if c == 1),
                           "examples_non_ltd": ex[0], "examples_ltd": ex[1],
                           "apex_noltd": sorted(apex["noltd"]), "apex_ltd": sorted(apex["ltd"]),
                           "claimable_noltd": [sec[m] for m in sorted(apex["noltd"])],
                           "claimable_ltd": [sec[m] for m in sorted(apex["ltd"])]}
    meta = {"records_regular": len(recs), "records_night": len(night),
            "night_file": os.path.relpath(night_path, ROOT), "hops": len(hops),
            "hop_records_outside_graph": outside, "seconds": round(time.time() - t0, 1)}
    pass_apex = {iid: {"noltd": set(t["apex_noltd"]), "ltd": set(t["apex_ltd"])} for iid, t in tab.items()}
    return tab, meta, pass_apex


# ============================================================================ variant graphs
class Variant:
    """One variant graph (option set S under one overlap mode)."""

    def __init__(self, B, opts_S):
        self.B = B
        dele, medges, anchors = set(), [], set()
        for o in opts_S:
            dele |= o.dele
            medges.append(o.medge)
            anchors |= o.anchors
        for o in opts_S:
            assert not (o.req & dele)
        self.dele = frozenset(dele)
        self.medges = tuple(sorted(medges))
        self.k = len(opts_S)
        self.anchors = frozenset(anchors)
        self.key = (self.dele, self.medges)
        self._built = False

    def edges_full(self):
        B = self.B
        add = defaultdict(int)
        for e in self.medges:
            add[e] += MBIG
        return [(u, v, w + add[e]) for e, (u, v, w) in enumerate(B.edges) if e not in self.dele]

    def build(self):
        if self._built:
            return
        E = self.edges_full()
        tot = sum(w for *_, w in E)
        assert tot <= INT_LIMIT, "variant too heavy for the solver"
        assert self.k * MBIG <= INT_LIMIT
        adj = defaultdict(list)
        for i, (u, v, w) in enumerate(E):
            adj[u].append((v, w, i))
            adj[v].append((u, w, i))
        pinned = set()
        while True:
            nodes = sorted(x for x in adj if len(adj[x]) != 2 or x in pinned)
            nodeset = set(nodes)
            used = set()
            chains = []
            redo = False
            for p in nodes:
                for (y, w, ei) in adj[p]:
                    if ei in used:
                        continue
                    used.add(ei)
                    st, pos = [p], [0]
                    cur, d = y, w
                    prv_e = ei
                    while cur not in nodeset:
                        st.append(cur)
                        pos.append(d)
                        (a1, w1, e1), (a2, w2, e2) = adj[cur]
                        y2, w2_, e_ = (a2, w2, e2) if e1 == prv_e else (a1, w1, e1)
                        used.add(e_)
                        prv_e = e_
                        cur, d = y2, d + w2_
                    st.append(cur)
                    pos.append(d)
                    if cur == p:          # loop chain: pin an interior station
                        assert len(st) >= 3
                        pinned.add(st[len(st) // 2])
                        redo = True
                    chains.append((st, pos))
            if not redo and len(used) < len(E):   # pure cycles without a node
                for i, (u, v, w) in enumerate(E):
                    if i not in used:
                        pinned.add(u)
                        break
                redo = True
            if not redo:
                break
        self.nodes = [x for x in nodes if adj[x]]
        self.node_of = {x: k for k, x in enumerate(self.nodes)}
        self.chains = chains
        self.spec = {}
        for x in self.nodes:
            self.spec[x] = [(self.node_of[x], -1, 0, -1, False)]
        for ci, (st, pos) in enumerate(chains):
            L = pos[-1]
            for s, x in zip(st[1:-1], pos[1:-1]):
                assert s not in self.spec
                self.spec[s] = [(self.node_of[st[0]], ci, x, x, True), (self.node_of[st[-1]], ci, L - x, x, False)]
        lines = [f"{len(self.nodes)} {len(chains)}"]
        for st, pos in chains:
            lines.append(f"{self.node_of[st[0]]} {self.node_of[st[-1]]} {pos[-1]}")
        self.text = "\n".join(lines) + "\n"
        self._built = True

    def valid_pair(self, a, b):
        """graph-level check only (anchors); the endpoint rules of the options (bad_end) are NOT a property of the
        shared, cached graph and are checked by the callers from the options"""
        return self.anchors <= {a, b}

    def combos_full(self, a, b):
        """-> list of (query (qu,qv,f1,f2) or None, dsum, ea, eb); the path sets of the entries are disjoint and
        together are all simple a-b paths of the variant; value = dsum + L(query) (None: dsum only)."""
        self.build()
        out = []
        for ea in self.spec.get(a, []):
            na, ca, da, xa, tpa = ea
            for eb in self.spec.get(b, []):
                nb, cb, db, xb, tpb = eb
                if ca >= 0 and ca == cb:
                    if not ((tpa and not tpb and xa < xb) or (not tpa and tpb and xa > xb)):
                        continue
                    f1, f2 = ca, -1
                else:
                    fs = sorted(c for c in (ca, cb) if c >= 0)
                    f1 = fs[0] if fs else -1
                    f2 = fs[1] if len(fs) > 1 else -1
                if na == nb:
                    out.append((None, da + db, ea, eb))
                else:
                    out.append(((min(na, nb), max(na, nb), f1, f2), da + db, ea, eb))
        sa, sb = self.spec.get(a, []), self.spec.get(b, [])
        if sa and sb and sa[0][1] >= 0 and sa[0][1] == sb[0][1]:
            out.append((None, abs(sa[0][3] - sb[0][3]), None, None))
        return out

    def combos(self, a, b):
        return [(q, d) for q, d, _, _ in self.combos_full(a, b)]

    def part(self, s, entry):
        """stations from s along its chain to the contracted node of `entry` (s first)."""
        nk, ci, d, x, tp = entry
        if ci < 0:
            return [s]
        cst, _ = self.chains[ci]
        i = cst.index(s)
        return cst[i::-1] if tp else cst[i:]

    def full_len(self, st):
        """length of a station sequence in this variant graph (M included), None if an edge is deleted."""
        B = self.B
        tot = 0
        for u, v in zip(st, st[1:]):
            e = B.eid.get(frozenset((u, v)))
            if e is None or e in self.dele:
                return None
            tot += B.edges[e][2] + MBIG * self.medges.count(e)
        return tot

    def expand_combo(self, a, b, ea, eb, knodes, kedges):
        """station sequence of one combo entry (ea, eb) (None, None = direct ride) and contracted path."""
        if ea is None:
            cst, _ = self.chains[self.spec[a][0][1]]
            i, j = cst.index(a), cst.index(b)
            return cst[i:j + 1] if i < j else cst[j:i + 1][::-1]
        route = list(self.part(a, ea))
        if knodes is not None:
            ns, es = (knodes, kedges) if knodes[0] == ea[0] else (knodes[::-1], kedges[::-1])
            assert ns[0] == ea[0] and ns[-1] == eb[0]
            for k, e in enumerate(es):
                cst, _ = self.chains[e]
                x0 = self.nodes[ns[k]]
                seg = cst if cst[0] == x0 else cst[::-1]
                assert seg[0] == x0 and seg[-1] == self.nodes[ns[k + 1]]
                route += seg[1:]
        route += self.part(b, eb)[::-1][1:]
        return route


def write_q(path, qs):
    with open(path, "w") as f:
        f.write(f"{len(qs)}\n" + "".join(" ".join(map(str, q)) + "\n" for q in qs))


# ============================================================================ solver runs
class Runner:
    def __init__(self, B, args, rules_hash):
        self.B, self.args, self.rh = B, args, rules_hash
        self.variants = {}
        self.n_solver_runs = 0
        self.n_cached = 0
        self.n_queries = 0
        self.solver_time = 0.0
        self.kb = {}            # (variant key, q) -> [K used, paths (len, nodes, edges), count, complete]
        self.n_kbest_runs = 0
        os.makedirs(WORK, exist_ok=True)

    def variant(self, opts_S):
        v = Variant(self.B, opts_S)
        got = self.variants.get(v.key)
        if got is None:
            self.variants[v.key] = got = v
        return got

    def gfile(self, v):
        v.build()
        gh = sha(self.rh, v.text)
        gfile = os.path.join(WORK, f"g_{gh}.txt")
        if not os.path.exists(gfile):
            with open(gfile + f".tmp{os.getpid()}", "w") as f:
                f.write(v.text)
            os.replace(gfile + f".tmp{os.getpid()}", gfile)
        return gh, gfile

    def _run(self, job):
        v, qs = job
        gh, gfile = self.gfile(v)
        qtext = f"{len(qs)}\n" + "".join(f"{a} {b} {c} {d}\n" for a, b, c, d in qs)
        oh = sha(gh, qtext)
        ofile = os.path.join(WORK, f"o_{oh}.txt")
        if not self.args.force and os.path.exists(ofile):
            vals = [int(x) for x in open(ofile).read().split()]
            if len(vals) == len(qs):
                return vals, 0.0, True
        qfile = os.path.join(WORK, f"q_{oh}.txt")
        with open(qfile, "w") as f:
            f.write(qtext)
        t0 = time.time()
        thr = 1 if len(qs) < 4000 else self.args.threads
        r = subprocess.run([SOLVER, "bulk", gfile, qfile, ofile + ".tmp", str(thr)], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"solver failed on {gfile}: {r.stderr}")
        os.replace(ofile + ".tmp", ofile)
        os.remove(qfile)
        vals = [int(x) for x in open(ofile).read().split()]
        assert len(vals) == len(qs)
        return vals, time.time() - t0, False

    def evaluate(self, tasks):
        """tasks: list of (variant, a, b) -> list of raw longest values (-1 = no path)."""
        byv = defaultdict(list)
        for i, (v, a, b) in enumerate(tasks):
            byv[v.key].append(i)
        jobs, meta = [], []
        for key, ids in byv.items():
            v = self.variants[key]
            qset = {}
            per = []
            for i in ids:
                _, a, b = tasks[i]
                cs = v.combos(a, b)
                per.append(cs)
                for q, _ in cs:
                    if q is not None and q not in qset:
                        qset[q] = len(qset)
            qs = list(qset)
            jobs.append((v, qs))
            meta.append((ids, per, qset))
        res = [None] * len(tasks)
        t0 = time.time()
        big = [j for j in range(len(jobs)) if len(jobs[j][1]) >= 4000]
        small = [j for j in range(len(jobs)) if len(jobs[j][1]) < 4000]
        outs = {}
        for j in big:
            outs[j] = self._run(jobs[j]) if jobs[j][1] else ([], 0.0, True)
        with ThreadPoolExecutor(max_workers=self.args.threads) as ex:
            for j, r in zip(small, ex.map(lambda jj: self._run(jobs[jj]) if jobs[jj][1] else ([], 0.0, True), small)):
                outs[j] = r
        for j in range(len(jobs)):
            vals, dt, cached = outs[j]
            self.n_queries += len(jobs[j][1])
            if jobs[j][1]:
                self.n_cached += cached
                self.n_solver_runs += not cached
            ids, per, qset = meta[j]
            for i, cs in zip(ids, per):
                best = -1
                for q, dsum in cs:
                    if q is None:
                        val = dsum if dsum > 0 else -1
                    else:
                        L = vals[qset[q]]
                        val = dsum + L if L > 0 else -1
                    best = max(best, val)
                res[i] = best
        self.solver_time += time.time() - t0
        return res

    def _kbest_job(self, v, qs, K, thr):
        gh, gfile = self.gfile(v)
        tag = sha(gh, qs, "kbest", K)
        qf, of = os.path.join(WORK, f"kq_{tag}.txt"), os.path.join(WORK, f"ko_{tag}.jsonl")
        if self.args.force or not os.path.exists(of):
            write_q(qf, qs)
            r = subprocess.run([SOLVER, "kbest", gfile, qf, of + ".tmp", str(K), str(thr)],
                               capture_output=True, text=True)
            if r.returncode != 0:
                raise RuntimeError(r.stderr)
            os.replace(of + ".tmp", of)
            os.remove(qf)
            self.n_kbest_runs += 1
        res = {}
        lines = [l for l in open(of) if l.strip()]
        assert len(lines) == len(qs)
        for q, line in zip(qs, lines):
            d = json.loads(line)
            assert (d["u"], d["v"]) == (q[0], q[1])
            res[q] = ([(p["len"], p["nodes"], p["edges"]) for p in d["paths"]], int(d["count"]))
        return res

    def kbest_enum(self, items, kmax=1 << 20, k0=256):
        """items: list of (variant, a, b, need) -> per item (paths [(value, station sequence)] found with
        value >= need, sorted descending; covered = smallest value v such that ALL paths with value >= v are listed
        (= need when complete; larger only if the K cap kmax was hit))."""
        needq = {}
        per_item = []
        for v, a, b, need in items:
            cs = v.combos_full(a, b)
            per_item.append(cs)
            for q, dsum, _, _ in cs:
                if q is not None:
                    k = (v.key, q)
                    needq[k] = min(needq.get(k, 1 << 62), need - dsum)
        K = min(k0, kmax)
        while True:
            todo = defaultdict(list)
            open_ = 0
            for (vk, q), nd in needq.items():
                st = self.kb.get((vk, q))
                if st is not None:
                    Kd, paths, cnt = st
                    if cnt <= len(paths) or (paths and paths[-1][0] < nd) or Kd >= kmax:
                        continue                     # complete for this need, or the K cap is reached
                    open_ += 1
                    if Kd >= K:
                        continue                     # needs a larger K than this round's
                else:
                    open_ += 1
                todo[vk].append(q)
            if not open_:
                break
            if not todo:
                K = min(K * 16, kmax)
                continue
            jobs = list(todo.items())
            nthr = max(1, self.args.threads // max(1, len(jobs)))

            def run(job, K=K):
                vk, qs = job
                return self._kbest_job(self.variants[vk], qs, K, min(nthr, len(qs)) if len(qs) > 1 else 1)
            with ThreadPoolExecutor(max_workers=self.args.threads) as ex:
                outs = list(ex.map(run, jobs))
            for (vk, qs), res in zip(jobs, outs):
                for q in qs:
                    paths, cnt = res[q]
                    self.kb[(vk, q)] = (K, paths, cnt)
            if K >= kmax:
                break
            K = min(K * 16, kmax)
        result = []
        for (v, a, b, need), cs in zip(items, per_item):
            got = {}
            covered = need
            for q, dsum, ea, eb in cs:
                if q is None:
                    if dsum >= need:
                        st = v.expand_combo(a, b, ea, eb, None, None)
                        got[tuple(st)] = dsum
                    continue
                Kd, paths, cnt = self.kb[(v.key, q)]
                for L, nodes, edges in paths:
                    if dsum + L < need:
                        break
                    st = v.expand_combo(a, b, ea, eb, nodes, edges)
                    t = tuple(st)
                    assert t not in got, "duplicate path from two combos"
                    got[t] = dsum + L
                if not (cnt <= len(paths) or (paths and paths[-1][0] + dsum < need)):
                    covered = max(covered, paths[-1][0] + dsum + 1)      # ties at the K-th value may be missing
            out = []
            for t, val in got.items():
                assert t[0] == a and t[-1] == b and len(set(t)) == len(t), "expanded path not simple"
                assert v.full_len(t) == val, "expanded path length mismatch"
                out.append((val, list(t)))
            out.sort(key=lambda x: (-x[0], x[1]))
            result.append((out, covered))
        return result

    def kbest_full(self, items):
        """items: list of (variant, a, b, value) -> station sequence from 'solver kbest' on the UNCONTRACTED
        variant station graph (independent of the contraction)."""
        byv = defaultdict(list)
        for k, it in enumerate(items):
            byv[it[0].key].append(k)

        def run(job):
            key, ks = job
            v = self.variants[key]
            E = v.edges_full()
            text = f"{self.B.n} {len(E)}\n" + "".join(f"{u} {w_} {w}\n" for u, w_, w in E)
            gh = sha(self.rh, text, "full")
            gfile = os.path.join(WORK, f"gf_{gh}.txt")
            if not os.path.exists(gfile):
                with open(gfile, "w") as f:
                    f.write(text)
            qs = [(items[k][1], items[k][2], -1, -1) for k in ks]
            tag = sha(gh, qs, "kbestfull")
            qf, of = os.path.join(WORK, f"kfq_{tag}.txt"), os.path.join(WORK, f"kfo_{tag}.jsonl")
            if self.args.force or not os.path.exists(of):
                write_q(qf, qs)
                r = subprocess.run([SOLVER, "kbest", gfile, qf, of + ".tmp", "1", "1"], capture_output=True, text=True)
                if r.returncode != 0:
                    raise RuntimeError(r.stderr)
                os.replace(of + ".tmp", of)
                os.remove(qf)
            return [json.loads(l) for l in open(of) if l.strip()]
        jobs = list(byv.items())
        with ThreadPoolExecutor(max_workers=self.args.threads) as ex:
            outs = list(ex.map(run, jobs))
        result = [None] * len(items)
        for (key, ks), res in zip(jobs, outs):
            for k, d in zip(ks, res):
                v, a, b, value = items[k]
                p = d["paths"][0]
                assert p["len"] == value, (p["len"], value)
                st = p["nodes"]
                assert st[0] == a and st[-1] == b and v.full_len(st) == value
                result[k] = st
        return result

    def bulk_full(self, jobs):
        """jobs: list of (variant, [(a, b), ...]) -> raw values from 'solver bulk' on the UNCONTRACTED variant graph."""
        def run(job):
            v, prs = job
            E = v.edges_full()
            text = f"{self.B.n} {len(E)}\n" + "".join(f"{u} {w_} {w}\n" for u, w_, w in E)
            gh = sha(self.rh, text, "full")
            gfile = os.path.join(WORK, f"gf_{gh}.txt")
            if not os.path.exists(gfile):
                with open(gfile, "w") as f:
                    f.write(text)
            qs = [(a, b, -1, -1) for a, b in prs]
            tag = sha(gh, qs, "bulkfull")
            qf, of = os.path.join(WORK, f"bfq_{tag}.txt"), os.path.join(WORK, f"bfo_{tag}.txt")
            if self.args.force or not os.path.exists(of):
                write_q(qf, qs)
                r = subprocess.run([SOLVER, "bulk", gfile, qf, of + ".tmp", "1"], capture_output=True, text=True)
                if r.returncode != 0:
                    raise RuntimeError(r.stderr)
                os.replace(of + ".tmp", of)
                os.remove(qf)
            vals = [int(x) for x in open(of).read().split()]
            assert len(vals) == len(qs)
            return vals
        with ThreadPoolExecutor(max_workers=self.args.threads) as ex:
            return list(ex.map(run, jobs))


# ============================================================================ branch and bound
class Search:
    def __init__(self, B, runner, opts, cliq, cfg, dominance=True):
        self.B, self.R, self.opts, self.cq, self.cfg = B, runner, opts, cliq, cfg
        self.dominance = dominance and cfg[1] != "forbid"
        self.valid_cache = {}
        self.n_set_evals = 0

    def valid_opts(self, a, b):
        key = (a, b)
        r = self.valid_cache.get(key)
        if r is None:
            ids = [o.id for o in self.opts if a not in o.bad_end and b not in o.bad_end and o.anchors <= {a, b}]
            if self.dominance:
                # same variant graph for every apex of an instance (no deletions): keep the largest valid apex
                best = {}
                for i in ids:
                    o = self.opts[i]
                    if o.iid not in best or o.bonus > self.opts[best[o.iid]].bonus:
                        best[o.iid] = i
                ids = sorted(best.values())
            r = tuple(ids)
            self.valid_cache[key] = r
        return r

    def run(self, pairs, thr_fn, on_result=None):
        """pairs: list of (a, b).  thr_fn(pair, own best) -> threshold (a value must be > thr to matter).
        Returns dict pair -> {'best': (ridden, S, route10), 'exact': bool, 'evals': n, 'real': {S: route10}}."""
        B = self.B
        st = {}
        v0 = self.R.variant([])
        vals = self.R.evaluate([(v0, a, b) for a, b in pairs])
        for (a, b), val in zip(pairs, vals):
            L = B.pair(a, b)[4]
            assert val == L, f"empty variant {B.sids[a]}-{B.sids[b]}: {val} != longest10 {L}"
            st[(a, b)] = {"real": {frozenset(): val}, "best": (val, frozenset(), val), "exact": True,
                          "evals": 1, "valid": self.valid_opts(a, b)}
            if on_result:
                on_result((a, b), val)
        frontier = {p: [frozenset()] for p in pairs}
        while frontier:
            tasks, tmeta = [], []
            for p, prev in frontier.items():
                s = st[p]
                thr = thr_fn(p, s["best"][0])
                own = s["best"][0]
                seen = set()
                for T in prev:
                    mx = max(T) if T else -1
                    for o in s["valid"]:
                        if o <= mx or any(not self.cq.comp[o][t] for t in T):
                            continue
                        S = T | {o}
                        if S in seen:
                            continue
                        seen.add(S)
                        subs = [S - {x} for x in S]
                        rv = [s["real"].get(x) for x in subs]
                        if any(r is None for r in rv):
                            continue          # a subset was not realised (or pruned) -> S impossible / pruned
                        bound = min(rv) + self.cq.max_ext(S, s["valid"])
                        if bound <= thr:
                            if bound > own:
                                s["exact"] = False
                            continue
                        # validity from the options themselves: a cached Variant is shared by every option set
                        # with the same graph (e.g. two apexes under 'ends'), whose endpoint rules may differ
                        if not set().union(*(self.opts[x].anchors for x in S)) <= set(p):
                            continue
                        v = self.R.variant([self.opts[x] for x in sorted(S)])
                        tasks.append((v, p[0], p[1]))
                        tmeta.append((p, S, v))
            if not tasks:
                break
            vals = self.R.evaluate(tasks)
            self.n_set_evals += len(tasks)
            newf = defaultdict(list)
            for (p, S, v), val in zip(tmeta, vals):
                s = st[p]
                s["evals"] += 1
                need = v.k * MBIG
                if val >= need:
                    route = val - need
                    assert route <= s["real"][frozenset()], "forced route longer than the unconstrained one"
                    assert route < MBIG
                    s["real"][S] = route
                    newf[p].append(S)
                    ridden = route + sum(self.opts[x].bonus for x in S)
                    if ridden > s["best"][0] or (ridden == s["best"][0] and len(S) < len(s["best"][1])):
                        s["best"] = (ridden, S, route)
                        if on_result:
                            on_result(p, ridden)
                else:
                    assert val < need - MBIG + self.B.wtot + 1 or val < 0
            frontier = dict(newf)
        return st


# ============================================================================ independent verification
def occurs(names, pat):
    """does pattern `pat` (with '^'/'$') occur on route `names` (either riding direction)?"""
    core = [x for x in pat if x not in ("^", "$")]
    L = len(core)
    for seq in (core, core[::-1]):
        for i in range(len(names) - L + 1):
            if names[i:i + L] == seq:
                fwd = seq is core
                if pat[0] == "^" and not ((fwd and i == 0) or (not fwd and i + L == len(names))):
                    continue
                if pat[-1] == "$" and not ((fwd and i + L == len(names)) or (not fwd and i == 0)):
                    continue
                return True
    return False


def overlap_level(B, names, o):
    """S1 level of the excursion of option o on route `names`: 3 = contains the route's first/last station,
    2 = shares a segment with the route, 1 = shares a station, 0 = disjoint (junction excluded)."""
    st = {B.sids[x] for x in o.exc_st}
    if st & {names[0], names[-1]}:
        return 3
    redges = {frozenset(p) for p in zip(names, names[1:])}
    if any(frozenset((B.sids[u], B.sids[v])) in redges for u, v in o.exc_edges):
        return 2
    if st & set(names):
        return 1
    return 0


def usable_on(B, o, names, nameset, overlap):
    """is option o claimable on the route (pattern + anchors, junction on route, overlap mode)?"""
    if B.sids[o.ins["junction"]] not in nameset:
        return False
    core = [B.sids[x] for x in o.ins["core"]]
    if core[0] not in nameset:
        return False
    if not occurs(names, o.ins["pattern"]):
        return False
    st = {B.sids[x] for x in o.exc_st}
    if overlap == "forbid" and st & nameset:
        return False
    if overlap == "ends" and st & {names[0], names[-1]}:
        return False
    return True


def verify_route(B, names, a, b, claims, overlap, expect_route10, expect_ridden):
    """claims: list of option objects. Independent of the solver and of sgraph.txt (uses tokyo_segments).
    -> (route10, extra10, overlap levels per claim)"""
    assert names[0] == a and names[-1] == b, "endpoints"
    assert len(set(names)) == len(names), "not simple"
    k10 = 0
    for x, y in zip(names, names[1:]):
        k = frozenset((x, y))
        assert k in B.segkm, f"{x}-{y} not adjacent"
        k10 += B.segkm[k]
    assert k10 == expect_route10, (k10, expect_route10)
    onroute = set(names)
    extra = 0
    levels = []
    assert len({o.iid for o in claims}) == len(claims), "one claim per instance"
    keys = [k for o in claims for k in o.ekeys]
    assert len(set(keys)) == len(keys), "one claim per physical excursion"
    for o in claims:
        ins = o.ins
        assert occurs(names, ins["pattern"]), f"pattern of {o.iid} does not occur"
        sec = [B.sids[x] for x in o.section]
        e1 = 2 * sum(B.segkm[frozenset((x, y))] for x, y in zip(sec, sec[1:]))
        pre = [B.sids[x] for x in ins["pre"]]
        e2 = 2 * sum(B.segkm[frozenset((x, y))] for x, y in zip(pre, pre[1:])) if pre else 0
        assert e1 + e2 == o.bonus
        assert sec[0] in onroute and (not pre or pre[0] in onroute), "junction must be on the route"
        lv = overlap_level(B, names, o)
        if overlap == "forbid":
            assert lv == 0 and not (set(sec[1:]) & onroute) and not (set(pre[1:]) & onroute), f"{o.iid}: forbid"
        if overlap == "ends":
            assert lv <= 2 and not ((set(sec[1:]) | set(pre[1:])) & {a, b}), f"{o.iid}: ends"
        levels.append(lv)
        extra += e1 + e2
    assert k10 + extra == expect_ridden, (k10, extra, expect_ridden)
    return k10, extra, levels


# ============================================================================ configuration context
class Ctx:
    def __init__(self, B, runner, insts, pass_apex, cfg):
        self.cfg = cfg
        self.name = cfg_name(cfg)
        self.opts = make_options(B, insts, cfg, pass_apex)
        self.comp, self.audit, self.interior_only = compat_matrix(self.opts, cfg[1])
        self.cq = CliqueTools(self.opts, self.comp)
        allv = frozenset(range(len(self.opts)))
        self.bmax = self.cq.max_ext(frozenset(), allv)
        self.nsub = self.cq.count(allv)
        self.search = Search(B, runner, self.opts, self.cq, cfg, dominance=True)
        self.esearch = Search(B, runner, self.opts, self.cq, cfg, dominance=False)


def tb_entries(B, ctx, names, S):
    """claimed options -> list of dicts (sorted by label) incl. overlap level and apex maximality."""
    nameset = set(names)
    out = []
    for x in sorted(S, key=lambda x: ctx.opts[x].label):
        o = ctx.opts[x]
        same = [p for p in ctx.opts if p.ins is o.ins and usable_on(B, p, names, nameset, ctx.cfg[1])]
        out.append({"iid": o.iid, "junction": B.sids[o.ins["junction"]], "apex": B.sids[o.apex],
                    "extra10": o.bonus, "overlap_level": overlap_level(B, names, o),
                    "kind": o.ins["kind"], "apex_is_max": o.bonus >= max(p.bonus for p in same),
                    "section": [B.sids[y] for y in o.section],
                    **({"pre_section": [B.sids[y] for y in o.ins["pre"]], "pre_extra10": o.extra_pre}
                       if o.ins["pre"] else {})})
    return out


def merge_alternatives(B, ctx, triples):
    """triples: list of (pair, route idx list, S, route10, ridden10).  Triples whose claim sets describe the same
    physical excursions on the same route are merged; the representative prefers kind any > pass, grade a > grey."""
    groups = {}
    for t in triples:
        p, st, S, r10, rid = t
        key = (tuple(st), frozenset(ctx.opts[x].xkey for x in S))
        groups.setdefault(key, []).append(t)
    out = []
    for key, ts in groups.items():
        def pref(t):
            return sorted((ctx.opts[x].ins["kind"] != "any", ctx.opts[x].ins["grade"] != "a", ctx.opts[x].iid)
                          for x in t[2])
        ts.sort(key=pref)
        rep = ts[0]
        assert all(t[4] == rep[4] and t[3] == rep[3] for t in ts)
        alt = defaultdict(set)
        for t in ts:
            for x in t[2]:
                alt[ctx.opts[x].xkey].add(ctx.opts[x].iid)
        out.append((rep, {k: sorted(v) for k, v in alt.items()}))
    return out


def enumerate_triples(B, runner, ctx, pairs, T, nmax):
    """ALL (pair, route, S) with ridden10 >= T.  -> dict with entries (merged), raw count, completeness."""
    t0 = time.time()
    st = ctx.esearch.run(pairs, lambda p, own: T - 1)
    cand = []
    for p, s in st.items():
        for S, r in s["real"].items():
            bon = sum(ctx.opts[x].bonus for x in S)
            if r + bon >= T:
                cand.append((p, S, bon))
    items = []
    for p, S, bon in cand:
        v = runner.variant([ctx.opts[x] for x in sorted(S)])
        items.append((v, p[0], p[1], T - bon + v.k * MBIG))
    res = runner.kbest_enum(items, kmax=max(256, nmax + 1))
    raw = []
    covered = T
    for (p, S, bon), (v, a, b, need), (paths, cov) in zip(cand, items, res):
        covered = max(covered, cov - v.k * MBIG + bon)
        for val, stp in paths:
            r10 = val - v.k * MBIG
            raw.append((p, stp, S, r10, r10 + bon))
    raw = [t for t in raw if t[4] >= covered]         # keep exactly the completely covered range
    # Python re-verification of every triple (independent of the solver; tokyo_segments lengths)
    for p, stp, S, r10, rid in raw:
        names = [B.sids[x] for x in stp]
        verify_route(B, names, B.sids[p[0]], B.sids[p[1]], [ctx.opts[x] for x in S], ctx.cfg[1], r10, rid)
        for x, y in itertools.combinations(S, 2):
            assert ctx.comp[x][y]
    merged = merge_alternatives(B, ctx, raw)
    merged.sort(key=lambda m: (-m[0][4], -m[0][3], B.sids[m[0][1][0]], B.sids[m[0][1][-1]], m[0][1],
                               sorted(ctx.opts[x].label for x in m[0][2])))
    complete = covered <= T
    if len(merged) > nmax:
        cut = merged[nmax - 1][0][4]
        nxt = merged[nmax][0][4]
        covered = max(covered, cut + 1 if nxt == cut else cut)
        merged = merged[:nmax]
        complete = False
    entries = []
    for (p, stp, S, r10, rid), alt in merged:
        names = [B.sids[x] for x in stp]
        tbs = tb_entries(B, ctx, names, S)
        for e, x in zip(tbs, sorted(S, key=lambda x: ctx.opts[x].label)):
            e["iids"] = alt[ctx.opts[x].xkey]
        entries.append({"a": names[0], "b": names[-1], "a_idx": stp[0], "b_idx": stp[-1], "stations": names,
                        "route10": r10, "ridden10": rid, "turnbacks": tbs,
                        "max_overlap_level": max([e["overlap_level"] for e in tbs], default=0),
                        "best_for_route": False})
    best_r = {}
    for i, e in enumerate(entries):
        k = tuple(e["stations"])
        if k not in best_r:
            best_r[k] = i
            e["best_for_route"] = True
    return {"entries": entries, "raw_count": len(raw), "candidate_sets": len(cand), "complete": complete,
            "covered10": covered, "seconds": round(time.time() - t0, 1),
            "set_evals": sum(s["evals"] for s in st.values())}


PROOF = ("Completeness: every triple (P, S) with ridden10 >= T has route10(P) <= real(S) (the longest A-B path "
         "realising S), so real(S) + bonus(S) >= T.  The level-wise branch and bound over compatible claim sets "
         "(threshold T-1, no apex dominance) queries every S whose bound min{real(S - x)} + max bonus of a compatible "
         "superset exceeds T-1; real() is non-increasing under inclusion, so a pruned set has no superset reaching T "
         "and every S with real(S) + bonus(S) >= T is found exactly.  For each such S the simple A-B paths of the "
         "forced-pattern variant graph with value >= |S|*M are exactly the routes realising S (interior pattern "
         "stations keep only the pattern edges, anchors only the pattern edge, M on one pattern edge, 'forbid' "
         "deletes the excursion stations, and the pair is valid for every option of S).  On the contracted graph the "
         "A-B paths split into disjoint endpoint-chain combinations; 'solver kbest' returns each combination's paths "
         "in non-increasing order and K was raised (256, 4096, ...) until the K-th value fell below "
         "T - bonus(S) + |S|*M or the path count was exhausted.  Every triple was re-verified in Python against "
         "tokyo_segments (simple, adjacent, length, patterns+anchors, overlap mode, compatibility, arithmetic).")


# ============================================================================ brute-force self-checks of the enumerator
def brute_triples_kbest(B, runner, ctx, p, T):
    """independent of the forced-pattern graphs and of the set search: all routes of the ORIGINAL graph with
    route10 >= T - BMAX(cfg) (solver kbest on the empty variant), each scored directly in Python: every subset of
    the claimable options (distinct instances, distinct physical excursions) with ridden >= T."""
    v0 = runner.variant([])
    (paths, cov), = runner.kbest_enum([(v0, p[0], p[1], T - ctx.bmax)])
    assert cov <= T - ctx.bmax
    return score_paths(B, ctx, p, [stp for _, stp in paths], T), len(paths)


def score_paths(B, ctx, p, paths, T):
    out = set()
    for stp in paths:
        names = [B.sids[x] for x in stp]
        nameset = set(names)
        L = sum(B.segkm[frozenset((x, y))] for x, y in zip(names, names[1:]))
        if L + ctx.bmax < T:
            continue
        cl = [o for o in ctx.opts if usable_on(B, o, names, nameset, ctx.cfg[1])]

        def rec(i, chosen, keys, iids, bon):
            if i == len(cl):
                if L + bon >= T:
                    out.add((tuple(names), frozenset(o.label for o in chosen)))
                return
            rec(i + 1, chosen, keys, iids, bon)
            o = cl[i]
            if o.iid not in iids and not (o.ekeys & keys):
                rec(i + 1, chosen + [o], keys | o.ekeys, iids | {o.iid}, bon + o.bonus)
        rec(0, [], frozenset(), frozenset(), 0)
    return out


PATHDFS_CPP = r"""
// all simple a-b paths of a weighted undirected graph by plain DFS (chains of degree-2 stations contracted, DFS
// with a reachability cut); prints the number of paths and every path of length >= L0 ("len s0 s1 ...").
#include <bitset>
#include <cstdlib>
#include <cstdio>
#include <vector>
using namespace std;
typedef bitset<1024> BS;
struct Ch { int p, q, len; vector<int> st; };
int N, M, A, Bn; long long L0;
vector<vector<pair<int,int>>> G; vector<int> id, orig; vector<Ch> ch; vector<vector<pair<int,int>>> K;  // (to, chain)
vector<int> pn, pc; long long cnt = 0;
bool reach(int x, const BS &vis) {
    BS seen; seen[x] = 1; vector<int> st{x};
    while (!st.empty()) { int y = st.back(); st.pop_back(); if (y == id[Bn]) return true;
        for (auto &e : K[y]) if (!vis[e.first] && !seen[e.first]) { seen[e.first] = 1; st.push_back(e.first); } }
    return false;
}
void dfs(int x, BS &vis, long long len) {
    if (x == id[Bn]) { cnt++; if (len >= L0) { printf("%lld %d", len, orig[pn[0]]);
            for (size_t k = 0; k < pc.size(); k++) { const Ch &c = ch[pc[k]]; bool f = c.p == pn[k];
                if (f) for (int s : c.st) printf(" %d", s); else for (int i = (int)c.st.size() - 1; i >= 0; i--) printf(" %d", c.st[i]);
                printf(" %d", orig[pn[k + 1]]); }
            printf("\n"); } return; }
    for (auto &e : K[x]) { int y = e.first; if (vis[y]) continue; vis[y] = 1;
        if (y == id[Bn] || reach(y, vis)) { pn.push_back(y); pc.push_back(e.second); dfs(y, vis, len + ch[e.second].len); pn.pop_back(); pc.pop_back(); }
        vis[y] = 0; }
}
int main(int argc, char **argv) {
    FILE *f = fopen(argv[1], "r"); A = atoi(argv[2]); Bn = atoi(argv[3]); L0 = atoll(argv[4]);
    if (fscanf(f, "%d %d", &N, &M) != 2) return 2; G.assign(N, {});
    for (int i = 0; i < M; i++) { int u, v, w; if (fscanf(f, "%d %d %d", &u, &v, &w) != 3) return 2; G[u].push_back({v, w}); G[v].push_back({u, w}); }
    id.assign(N, -1);
    for (int i = 0; i < N; i++) if (G[i].size() != 2 || i == A || i == Bn) { id[i] = orig.size(); orig.push_back(i); }
    if (orig.size() > 1024) return 3;
    K.assign(orig.size(), {});
    vector<vector<char>> used(N);
    for (int i = 0; i < N; i++) used[i].assign(G[i].size(), 0);
    for (int p : orig) for (size_t k = 0; k < G[p].size(); k++) {
        if (used[p][k]) continue; used[p][k] = 1;
        Ch c; c.p = id[p]; c.len = G[p][k].second; int prev = p, cur = G[p][k].first;
        while (id[cur] < 0) { c.st.push_back(cur); int j = G[cur][0].first == prev ? 1 : 0;
            if (G[cur][0].first == G[cur][1].first) return 4;
            c.len += G[cur][j].second; prev = cur; cur = G[cur][j].first; }
        for (size_t j = 0; j < G[cur].size(); j++) if (G[cur][j].first == prev && !used[cur][j]) { used[cur][j] = 1; break; }
        c.q = id[cur]; if (c.q == c.p) continue;          // loop chains cannot be on a simple path
        int ci = ch.size(); ch.push_back(c); K[c.p].push_back({c.q, ci}); K[c.q].push_back({c.p, ci});
    }
    BS vis; vis[id[A]] = 1; pn.push_back(id[A]);
    if (reach(id[A], vis)) dfs(id[A], vis, 0);
    printf("COUNT %lld\n", cnt);
    return 0;
}
"""


def brute_dfs_paths(B, a, b, L0):
    """ALL simple a-b paths of the station graph enumerated by a plain DFS (embedded C++ helper, compiled into the
    work dir; independent of build/solver) -> (number of simple paths, [paths with route10 >= L0])."""
    exe = os.path.join(WORK, "pathdfs_" + sha(PATHDFS_CPP))
    if not os.path.exists(exe):
        src = exe + ".cpp"
        with open(src, "w") as f:
            f.write(PATHDFS_CPP)
        r = subprocess.run(["g++", "-O2", "-std=c++17", "-o", exe + ".tmp", src], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(r.stderr)
        os.replace(exe + ".tmp", exe)
    r = subprocess.run([exe, SGRAPH, str(a), str(b), str(L0)], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"pathdfs failed ({r.returncode})")
    paths, count = [], None
    for line in r.stdout.splitlines():
        if line.startswith("COUNT"):
            count = int(line.split()[1])
            continue
        xs = list(map(int, line.split()))
        st = xs[1:]
        assert st[0] == a and st[-1] == b and path_len(B, st) == xs[0]
        paths.append(st)
    assert count is not None
    return count, paths


def raw_keys(entries):
    """(route, claimed labels incl. alternatives) -> set of (route, frozenset(labels)) for every alternative"""
    out = set()
    for e in entries:
        choices = [[f"{iid}@{t['apex']}" for iid in t["iids"]] for t in e["turnbacks"]]
        for combo in itertools.product(*choices):
            out.add((tuple(e["stations"]), frozenset(combo)))
    return out


# ============================================================================ main (full run)
def champion_route(B):
    d = json.load(open(os.path.join(OUT, "routes", "mf001.json")))
    assert (d["a"], d["b"], d["total10"]) == CHAMP, "simple-path champion changed"
    return d["stations"]


def tb_list(opts, S):
    return [opts[x].label for x in sorted(S, key=lambda x: opts[x].label)]


def setup_common(args):
    B = Base()
    assert B.wtot < MBIG, "M must exceed the total graph weight"
    rules, raw, insts = load_rules(B, args.rules)
    rh = sha(raw)
    runner = Runner(B, args, rh)
    ptab, pmeta, pass_apex = pass_table(B, insts)
    return B, rules, raw, insts, rh, runner, ptab, pmeta, pass_apex


def print_pass_table(insts, ptab, pmeta):
    say(f"\nV3 'pass' instances (第160条の4) by train class: hops from the scheduler's loader (schedule.load_records "
        f"SaturdayHoliday: {pmeta['records_regular']} records + {pmeta['night_file']}: {pmeta['records_night']} "
        f"records; {pmeta['hops']} distinct stop-to-stop hops, {pmeta['hop_records_outside_graph']} hop records "
        f"outside the station graph ignored).  A hop enables the instance if its real path (schedule.HOP_VIA or a "
        f"shortest path) runs through J without stopping between a section station z_m' and the u/v side.  "
        f"Counts = train hops (in = into the section, out = out of it).  DELIBERATELY OPTIMISTIC: whether the "
        f"hop's far end fits a given route is not checked here (the scheduler does that per route).")
    say(f"  {'instance':<22}{'J':<6}{'stops@J':>8}  {'side':<8}{'non-ltd in/out':>15}{'ltd in/out':>12}"
        f"   claimable apex (noltd | ltd)")
    for ins in insts:
        if ins["kind"] != "pass":
            continue
        t = ptab[ins["iid"]]
        for k, s in enumerate(t["sides"]):
            h = t["hops"]
            nin, nout = h.get(f"non_ltd|{s}|in", 0), h.get(f"non_ltd|{s}|out", 0)
            lin, lout = h.get(f"ltd|{s}|in", 0), h.get(f"ltd|{s}|out", 0)
            tail = (f"   {','.join(t['claimable_noltd']) or 'NO'} | {','.join(t['claimable_ltd']) or 'NO'}"
                    if k == 0 else "")
            say(f"  {(t['iid'] if k == 0 else ''):<22}{(t['junction'] if k == 0 else ''):<6}"
                f"{(str(t['stops_at_junction']) if k == 0 else ''):>8}  {s:<8}{f'{nin}/{nout}':>15}"
                f"{f'{lin}/{lout}':>12}{tail}")
        if t["examples_non_ltd"]:
            say(f"  {'':<22}e.g. non-ltd: {'; '.join(t['examples_non_ltd'][:2])}")
        if t["examples_ltd"]:
            say(f"  {'':<22}e.g. ltd:     {'; '.join(t['examples_ltd'][:2])}")
        if not t["stops_at_junction"]:
            say(f"  {'':<22}(junction not covered by the timetable data)")


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "enumerate":
        return main_enumerate(sys.argv[2:])
    ap = argparse.ArgumentParser()
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--rules", default=os.path.join(DATA, "turnback_rules.json"))
    ap.add_argument("--skip-ladder", action="store_true")
    ap.add_argument("--chunk", type=int, default=3000, help="ladder: pairs per branch-and-bound chunk")
    ap.add_argument("--full-selfcheck", action="store_true",
                    help="enumerator self-check on more pairs/cfgs (about +5 min)")
    args = ap.parse_args()
    T0 = time.time()
    timings = {}
    B, rules, raw, insts, rh, runner, ptab, pmeta, pass_apex = setup_common(args)
    timings["pass_table_s"] = pmeta["seconds"]
    say(f"turn-back variant v2: rules {os.path.relpath(args.rules, ROOT)} version {rules.get('version')} "
        f"({len(insts)} instances, sha {rh}); graph {B.n} stations / {B.m} segments, total {km(B.wtot)} km; "
        f"M = {MBIG} (> total weight {B.wtot}; solver limit {INT_LIMIT})")
    anch = [i["iid"] for i in insts if i["anc0"] or i["anc1"]]
    say(f"  anchored instances: {len(anch)}; 160-2-7: {sum(1 for i in insts if i['rule'] == '160-2-7')} instances; "
        f"compound (pre_section): {', '.join(i['iid'] for i in insts if i['pre'])}")
    print_pass_table(insts, ptab, pmeta)

    ctx = {}
    say("\nConfigurations (options = instance x apex; BMAX = max total bonus of a compatible claim set):")
    for cfg in CFGS:
        c = ctx[cfg] = Ctx(B, runner, insts, pass_apex, cfg)
        say(f"  {c.name:<18} {len(c.opts):>3} options, {c.nsub:>9} compatible subsets, BMAX {km(c.bmax):>6} km; "
            f"audit {json.dumps(c.audit, ensure_ascii=False)}")
        assert not c.interior_only, f"{c.name}: options sharing an interior pattern station judged compatible: " \
                                    f"{c.interior_only[:5]}"
    say("  Compatibility audit: two options are incompatible if they describe the SAME physical excursion (same "
        "junction and first section station; e.g. 160-2-7c-* / 160-2-6c and 160-4-higashikanagawa, all 東神奈川->横浜: "
        "counted once), if one deletes an edge the other needs, or (forbid) one deletes a station of the other's "
        "pattern.  The v1 rule 'options sharing an interior pattern station are incompatible' is implied by these "
        "in every cfg (0 option pairs excluded only by it), so it stays correct with the v3 table (the 30 instances "
        "of 160-2-7 share 鶴見/新子安/東神奈川 and are mutually exclusive).")

    rows = []
    mpairs = sorted(k for k, r in B.pairs.items() if r[6] == B.minf)
    say(f"\n=== Scope 1: all {len(mpairs)} minimum-fare ({B.minf} yen) pairs, exact ===")
    res1 = {}
    for cfg in CFGS:
        t0 = time.time()
        q0, r0 = runner.n_queries, runner.n_solver_runs
        st = ctx[cfg].search.run(mpairs, lambda p, own: own)
        res1[cfg] = st
        dt = time.time() - t0
        timings[f"minfare_{cfg_name(cfg)}_s"] = round(dt, 1)
        nev = sum(s["evals"] for s in st.values())
        assert all(s["exact"] for s in st.values())
        say(f"  {cfg_name(cfg):<18} {nev} (pair, subset) evaluations, {runner.n_queries - q0} solver queries, "
            f"{runner.n_solver_runs - r0} solver runs, {dt:.1f} s")
    # recover + re-verify every maximiser
    t0 = time.time()
    items, meta = [], []
    for cfg in CFGS:
        opts = ctx[cfg].opts
        for p, s in res1[cfg].items():
            ridden, S, route = s["best"]
            v = runner.variant([opts[x] for x in sorted(S)])
            items.append((v, p[0], p[1], route + v.k * MBIG))
            meta.append((cfg, p, S, route, ridden))
    got = runner.kbest_enum(items, kmax=1, k0=1)
    best_paths = {}
    best_level = {}
    for (cfg, p, S, route, ridden), (paths, cov), it in zip(meta, got, items):
        assert paths and paths[0][0] == it[3], "maximiser not recovered"
        stp = paths[0][1]
        names = [B.sids[x] for x in stp]
        _, _, lv = verify_route(B, names, B.sids[p[0]], B.sids[p[1]], [ctx[cfg].opts[x] for x in S], cfg[1],
                                route, ridden)
        best_paths[(cfg, p)] = stp
        best_level[(cfg, p)] = max(lv, default=0)
    timings["minfare_recheck_s"] = round(time.time() - t0, 1)
    say(f"  re-check: {len(items)} maximising routes recovered with solver kbest (contracted variant graphs), all "
        f"verified in Python against tokyo_segments (simple, adjacent, endpoints, length, patterns+anchors, overlap "
        f"mode, one claim per instance/excursion, ridden arithmetic) in {time.time() - t0:.1f} s")

    def row(cfg, p, s, level):
        r = B.pair(*p)
        ridden, S, route = s["best"]
        return (r[2], r[3], r[0], r[1], r[6], r[5], r[4], cfg_name(cfg), ridden, route, ridden - route,
                tb_list(ctx[cfg].opts, S), bool(s["exact"]), level)
    for cfg in CFGS:
        for p, s in res1[cfg].items():
            rows.append(row(cfg, p, s, best_level[(cfg, p)]))

    # top 20 pairs per cfg
    top = {}
    for cfg in CFGS:
        lst = sorted(res1[cfg].items(), key=lambda kv: (-kv[1]["best"][0], B.pair(*kv[0])[5],
                                                         B.sids[kv[0][0]], B.sids[kv[0][1]]))
        top[cfg] = lst[:NTOP]

    # headline routes re-derived on the UNCONTRACTED graph + uncontracted cross-check of their variants
    t0 = time.time()
    hitems = []
    for cfg in CFGS:
        p, s = top[cfg][0]
        ridden, S, route = s["best"]
        v = runner.variant([ctx[cfg].opts[x] for x in sorted(S)])
        hitems.append((v, p[0], p[1], route + v.k * MBIG))
    fullp = runner.kbest_full(hitems)
    for cfg, stp, it in zip(CFGS, fullp, hitems):
        p, s = top[cfg][0]
        names = [B.sids[x] for x in stp]
        verify_route(B, names, B.sids[p[0]], B.sids[p[1]], [ctx[cfg].opts[x] for x in s["best"][1]], cfg[1],
                     s["best"][2], s["best"][0])
    xv = {}
    for cfg in CFGS:
        for p, s in top[cfg][:5]:
            v = runner.variant([ctx[cfg].opts[x] for x in sorted(s["best"][1])])
            xv[v.key] = v
    jobs = [(v, [p for p in mpairs if v.valid_pair(*p)]) for v in xv.values()]
    fullvals = runner.bulk_full(jobs)
    nx = nmis = 0
    for (v, prs), fv in zip(jobs, fullvals):
        cv = runner.evaluate([(v, a, b) for a, b in prs])
        for p, x, y in zip(prs, fv, cv):
            nx += 1
            if x != y:
                nmis += 1
                say(f"  MISMATCH {B.sids[p[0]]}-{B.sids[p[1]]}: uncontracted {x} contracted {y}")
    timings["uncontracted_checks_s"] = round(time.time() - t0, 1)
    xcheck = {"variants": len(jobs), "pair_queries": nx, "mismatches": nmis,
              "headline_routes_rederived_uncontracted": len(hitems)}
    say(f"  uncontracted: the {len(hitems)} headline routes re-derived with solver kbest on the uncontracted variant "
        f"graphs and re-verified; {len(jobs)} variant graphs (claim sets of the top-5 pairs of every cfg) re-solved "
        f"uncontracted for {nx} (variant, pair) queries: {nmis} mismatches ({time.time() - t0:.1f} s)")
    assert nmis == 0

    # champion analysis
    champ_names = champion_route(B)
    ca, cb = B.idx[CHAMP[0]], B.idx[CHAMP[1]]
    cpair = (min(ca, cb), max(ca, cb))
    champ_info = {}
    for cfg in CFGS:
        c = ctx[cfg]
        onr = set(champ_names)
        claim = [o.id for o in c.opts if usable_on(B, o, champ_names, onr, cfg[1])]
        bon = c.cq.max_ext(frozenset(), claim) if claim else 0
        # the maximising claim set on the champion route
        bestS, bestb = frozenset(), 0
        for k in range(1, len(claim) + 1):
            for S in itertools.combinations(claim, k):
                if all(c.comp[x][y] for x, y in itertools.combinations(S, 2)):
                    b_ = sum(c.opts[x].bonus for x in S)
                    if b_ > bestb:
                        bestS, bestb = frozenset(S), b_
        assert bestb == bon
        s = res1[cfg][cpair]
        pst = [B.sids[x] for x in best_paths[(cfg, cpair)]]
        champ_info[c.name] = {
            "route_claimable": [c.opts[x].label for x in claim], "route_ridden10": CHAMP[2] + bon,
            "route_turnbacks": tb_entries(B, c, champ_names, bestS),
            "pair_best_ridden10": s["best"][0], "pair_best_route10": s["best"][2],
            "pair_best_turnbacks": tb_entries(B, c, pst, s["best"][1]),
            "pair_best_max_overlap_level": best_level[(cfg, cpair)],
            "pair_best_same_route_as_mf001": pst == champ_names or pst == champ_names[::-1]}

    # top 20 routes (triples) per cfg from the enumerator; enumerator self-checks
    say(f"\n=== Top {NTOP} routes = distinct (route, claim set) triples over all {len(mpairs)} minimum-fare pairs "
        f"(enumerator) ===")
    t0 = time.time()
    top_routes = {}
    for cfg in CFGS:
        best1 = top[cfg][0][1]["best"][0]
        gap = 20
        while True:
            T = best1 - gap
            e = enumerate_triples(B, runner, ctx[cfg], mpairs, T, 100000)
            assert e["complete"]
            if len(e["entries"]) >= NTOP or gap > 2000:
                break
            gap *= 2
        ent = e["entries"]
        # first entry per pair == scope-1 value, and no pair above T is missing
        firsts = {}
        for x in ent:
            p = (min(x["a_idx"], x["b_idx"]), max(x["a_idx"], x["b_idx"]))
            firsts.setdefault(p, x["ridden10"])
        for p, s in res1[cfg].items():
            if s["best"][0] >= T:
                assert firsts.get(p) == s["best"][0], (cfg, p)
            else:
                assert p not in firsts
        top_routes[cfg] = {"threshold10": T, "count": len(ent), "raw_count": e["raw_count"],
                           "entries": ent[:NTOP], "pairs": len(firsts),
                           "distinct_routes": len({tuple(x["stations"]) for x in ent})}
        say(f"  {cfg_name(cfg):<18} T = {km(T)} km: {len(ent)} triples ({e['raw_count']} before merging alternative "
            f"instances of one excursion), {top_routes[cfg]['distinct_routes']} distinct routes, {len(firsts)} pairs; "
            f"first entry per pair == scope-1 value for all {len(firsts)}; {e['seconds']} s")
    timings["top_routes_s"] = round(time.time() - t0, 1)

    # enumerator self-check against brute force
    t0 = time.time()
    say("\n=== Enumerator self-check (independent of the forced-pattern graphs and of the set search) ===")
    selfcheck = []
    cases = []
    full = args.full_selfcheck
    for cfg in ((("a", "ends", "noltd"), ("a", "allow", "ltd"), ("a", "forbid", "noltd"), ("grey", "ends", "ltd"))
                if full else (HEADLINE, ("a", "forbid", "noltd"))):
        cases.append((cfg, cpair, res1[cfg][cpair]["best"][0] - 40))
    # pairs ranked 2..4 in the headline cfg, and one pair from the middle of the list
    hl = sorted(res1[HEADLINE].items(), key=lambda kv: -kv[1]["best"][0])
    for p, s in (hl[1:4] + [hl[len(hl) // 2]] if full else hl[1:2] + [hl[len(hl) // 2]]):
        cases.append((HEADLINE, p, s["best"][0] - 30))
    for cfg, p, T in cases:
        e = enumerate_triples(B, runner, ctx[cfg], [p], T, 100000)
        mine = raw_keys(e["entries"])
        brute, npaths = brute_triples_kbest(B, runner, ctx[cfg], p, T)
        ok = mine == brute
        first_ok = (not e["entries"] and res1[cfg][p]["best"][0] < T) or \
            (e["entries"] and e["entries"][0]["ridden10"] == res1[cfg][p]["best"][0])
        selfcheck.append({"method": "kbest-original-graph", "cfg": cfg_name(cfg), "pair": [B.sids[p[0]], B.sids[p[1]]],
                          "threshold10": T, "triples": len(e["entries"]), "alternatives_expanded": len(mine),
                          "brute_triples": len(brute), "paths_scored": npaths, "equal": ok, "first_entry_ok": bool(first_ok)})
        say(f"  {cfg_name(cfg):<18} {B.sids[p[0]]}-{B.sids[p[1]]} T={km(T)}: enumerator {len(e['entries'])} triples "
            f"({len(mine)} with alternatives expanded); brute force over {npaths} original-graph routes with "
            f"route10 >= T - BMAX: {len(brute)} -> {'EQUAL' if ok else 'DIFFERENT'}; first entry == pair optimum: "
            f"{bool(first_ok)}")
        assert ok and first_ok
    # plain DFS over ALL simple paths (embedded C++ helper, no solver): champion pair, ranks 2-3 of the headline
    # cfg, and a single-path pair (dead-end branch)
    v0 = runner.variant([])
    runner.kbest_enum([(v0, a, b, 1 << 40) for a, b in mpairs], kmax=1, k0=1)       # path counts only

    def kcount(p):
        return sum(1 if q is None else runner.kb[(v0.key, q)][2] for q, _, _, _ in v0.combos_full(*p))
    single = [p for p in mpairs if kcount(p) == 1]
    dfs_pairs = [cpair] + [p for p, _ in hl[1:(3 if full else 2)]] + single[:1]
    dcfgs = ((HEADLINE, ("a", "ends", "ltd"), ("a", "allow", "ltd"), ("a", "forbid", "noltd"), ("grey", "ends", "noltd"))
             if full else (HEADLINE, ("a", "ends", "ltd"), ("a", "forbid", "noltd")))
    for p in dfs_pairs:
        Ts = {cfg: res1[cfg][p]["best"][0] - 50 for cfg in dcfgs}
        L0 = min(Ts[cfg] - ctx[cfg].bmax for cfg in dcfgs)
        tt = time.time()
        nall, allp = brute_dfs_paths(B, p[0], p[1], L0)
        kc = kcount(p)
        say(f"  DFS {B.sids[p[0]]}-{B.sids[p[1]]}: {nall} simple paths (solver kbest count {kc}: "
            f"{'equal' if nall == kc else 'DIFFERENT'}), {len(allp)} with route10 >= {km(L0)} km, "
            f"{time.time() - tt:.1f} s")
        assert nall == kc
        for cfg in dcfgs:
            T = Ts[cfg]
            e = enumerate_triples(B, runner, ctx[cfg], [p], T, 100000)
            mine = raw_keys(e["entries"])
            brute = score_paths(B, ctx[cfg], p, allp, T)
            ok = mine == brute
            selfcheck.append({"method": "dfs-all-simple-paths", "cfg": cfg_name(cfg),
                              "pair": [B.sids[p[0]], B.sids[p[1]]], "threshold10": T, "simple_paths": nall,
                              "paths_scored": len(allp), "triples": len(e["entries"]),
                              "alternatives_expanded": len(mine), "brute_triples": len(brute), "equal": ok})
            say(f"    {cfg_name(cfg):<18} T={km(T)}: brute {len(brute)} triples, enumerator {len(e['entries'])} "
                f"({len(mine)} with alternatives expanded) -> {'EQUAL' if ok else 'DIFFERENT'}")
            assert ok
    timings["enum_selfcheck_s"] = round(time.time() - t0, 1)

    # ------------------------------------------------------------ scope 2: ladder
    levels = [f for f, *_ in B.ladder]
    simple_cum = {f: b for f, b, _ in B.ladder}
    lv_of = {f: k for k, f in enumerate(levels)}
    assert all(r[6] in lv_of for r in B.pairs.values()), "pair fare not on the ladder"
    ladder_res = {}
    pairs_eval = {}
    if not args.skip_ladder:
        say(f"\n=== Scope 2: fare ladder ({len(levels)} levels), bound ridden10 <= longest10 + BMAX ===")
        allp = sorted(B.pairs.values(), key=lambda r: (-r[4], r[5], r[2], r[3]))
        for cfg in CFGS:
            t0 = time.time()
            bmax = ctx[cfg].bmax
            best_at = [0] * len(levels)
            champ = [None] * len(levels)
            for r in allp:
                k = lv_of[r[6]]
                if r[4] > best_at[k]:
                    best_at[k] = r[4]
                    champ[k] = (r[4], (r[0], r[1]), frozenset(), r[4])
            for p, s in res1[cfg].items():
                k = lv_of[B.minf]
                if s["best"][0] > best_at[k]:
                    best_at[k] = s["best"][0]
                    champ[k] = (s["best"][0], p, s["best"][1], s["best"][2])

            def cum(k):
                return max(best_at[:k + 1])
            done = {p for p in res1[cfg]}
            evald = {}
            n_chunks = 0
            while True:
                cums = [cum(k) for k in range(len(levels))]
                todo = [r for r in allp if (r[0], r[1]) not in done and r[4] + bmax > cums[lv_of[r[6]]]]
                if not todo:
                    break
                chunk = todo[:args.chunk]
                n_chunks += 1
                cp = [(r[0], r[1]) for r in chunk]

                def on_result(p, val):
                    k = lv_of[B.pair(*p)[6]]
                    if val > best_at[k]:
                        best_at[k] = val
                        champ[k] = None
                st = ctx[cfg].search.run(cp, lambda p, own: max(own, cum(lv_of[B.pair(*p)[6]])), on_result)
                for p, s in st.items():
                    done.add(p)
                    evald[p] = s
                    k = lv_of[B.pair(*p)[6]]
                    if s["best"][0] == best_at[k] and (champ[k] is None or s["best"][0] > champ[k][0]):
                        champ[k] = (s["best"][0], p, s["best"][1], s["best"][2])
            assert all(c is not None for c in champ)
            ladder_res[cfg] = (best_at, champ)
            pairs_eval[cfg] = evald
            timings[f"ladder_{cfg_name(cfg)}_s"] = round(time.time() - t0, 1)
            say(f"  {cfg_name(cfg):<18} {n_chunks} chunks, {len(evald)} pairs evaluated beyond the minimum fare "
                f"({sum(1 for s in evald.values() if s['exact'])} with exact pair values), {time.time() - t0:.1f} s")

    # ladder champions: recover + verify routes
    ladder_out = []
    lad_paths = {}
    lad_level = {}
    if ladder_res:
        items, meta = [], []
        for cfg in CFGS:
            best_at, champ = ladder_res[cfg]
            opts = ctx[cfg].opts
            prev = None
            for k, f in enumerate(levels):
                kk = max(range(k + 1), key=lambda j: (best_at[j], -j))
                c = champ[kk]
                if prev is None or c[0] > prev:
                    ridden, p, S, route = c
                    v = runner.variant([opts[x] for x in sorted(S)])
                    items.append((v, p[0], p[1], route + v.k * MBIG))
                    meta.append((cfg, k, c))
                prev = max(prev or 0, c[0])
        t0 = time.time()
        got = runner.kbest_enum(items, kmax=1, k0=1)
        for (cfg, k, c), (paths, cov), it in zip(meta, got, items):
            ridden, p, S, route = c
            assert paths and paths[0][0] == it[3]
            stp = paths[0][1]
            _, _, lv = verify_route(B, [B.sids[x] for x in stp], B.sids[p[0]], B.sids[p[1]],
                                    [ctx[cfg].opts[x] for x in S], cfg[1], route, ridden)
            lad_paths[(cfg, k)] = (c, stp)
            lad_level[(cfg, k)] = max(lv, default=0)
        # the top ladder level of every cfg re-derived on the uncontracted graph
        titems, tmeta = [], []
        for cfg in CFGS:
            k = max(kk for (c_, kk) in lad_paths if c_ == cfg)
            c, stp = lad_paths[(cfg, k)]
            v = runner.variant([ctx[cfg].opts[x] for x in sorted(c[2])])
            titems.append((v, c[1][0], c[1][1], c[3] + v.k * MBIG))
            tmeta.append((cfg, c))
        for (cfg, c), stp in zip(tmeta, runner.kbest_full(titems)):
            verify_route(B, [B.sids[x] for x in stp], B.sids[c[1][0]], B.sids[c[1][1]],
                         [ctx[cfg].opts[x] for x in c[2]], cfg[1], c[3], c[0])
        timings["ladder_routes_s"] = round(time.time() - t0, 1)
        for k, f in enumerate(levels):
            e = {"ticket": f, "simple10": simple_cum[f]}
            for cfg in CFGS:
                best_at, champ = ladder_res[cfg]
                kk = max(range(k + 1), key=lambda j: (best_at[j], -j))
                ridden, p, S, route = champ[kk]
                kn = max(j for (c_, j) in lad_paths if c_ == cfg and j <= k)
                stp = lad_paths[(cfg, kn)][1]
                names = [B.sids[x] for x in stp]
                tbs = tb_entries(B, ctx[cfg], names, S)
                e[cfg_name(cfg)] = ridden
                e[cfg_name(cfg) + "_champ"] = {"a": names[0], "b": names[-1], "route10": route,
                                               "extra10": ridden - route, "turnbacks": tbs,
                                               "max_overlap_level": max([t["overlap_level"] for t in tbs], default=0),
                                               "fare": levels[kk], "new": (cfg, k) in lad_paths}
            ladder_out.append(e)
        # overlap level of the reported best: 0 without claims; recovered (kbest) for the exact rows with claims;
        # NULL for the lower-bound rows (exact=False) with claims
        t0 = time.time()
        litems, lmeta = [], []
        for cfg in CFGS:
            for p, s in pairs_eval[cfg].items():
                ridden, S, route = s["best"]
                if S and s["exact"]:
                    v = runner.variant([ctx[cfg].opts[x] for x in sorted(S)])
                    litems.append((v, p[0], p[1], route + v.k * MBIG))
                    lmeta.append((cfg, p))
        lev = {}
        for (cfg, p), (paths, cov), it in zip(lmeta, runner.kbest_enum(litems, kmax=1, k0=1), litems):
            assert paths and paths[0][0] == it[3]
            s = pairs_eval[cfg][p]
            _, _, lv = verify_route(B, [B.sids[x] for x in paths[0][1]], B.sids[p[0]], B.sids[p[1]],
                                    [ctx[cfg].opts[x] for x in s["best"][1]], cfg[1], s["best"][2], s["best"][0])
            lev[(cfg, p)] = max(lv)
        timings["ladder_levels_s"] = round(time.time() - t0, 1)
        say(f"  overlap levels of {len(litems)} exact ladder rows with claims recovered and verified "
            f"({time.time() - t0:.1f} s)")
        for cfg in CFGS:
            for p, s in pairs_eval[cfg].items():
                rows.append(row(cfg, p, s, 0 if not s["best"][1] else lev.get((cfg, p))))

    # ------------------------------------------------------------ route files
    os.makedirs(RDIR, exist_ok=True)
    written = set()
    sids2, idx2, seg, deg = pipeline.route_tools()
    assert sids2 == B.sids

    def write_route(cfg, tag, st_idx, route, ridden, S, extra=None):
        c = ctx[cfg]
        rid = f"tb_{c.name}_{tag}"
        names = [B.sids[x] for x in st_idx]
        r = B.pair(st_idx[0], st_idx[-1])
        tbs = tb_entries(B, c, names, S)
        obj = {"id": rid, "cfg": c.name, "a": names[0], "b": names[-1], "route10": route, "total10": route,
               "ridden10": ridden, "direct10": r[5], "fare_ticket": r[6], "stations": names,
               "junction_legs": pipeline.junction_legs(st_idx, seg, deg, B.sids), "n_stations": len(st_idx),
               "turnbacks": tbs, "max_overlap_level": max([t["overlap_level"] for t in tbs], default=0),
               "rules_version": rules.get("version"), "rules_sha": rh,
               "variant": "turn-back specials (折り返し乗車の特例) what-if v2; graph upper bound"}
        if extra:
            obj.update(extra)
        assert pipeline.verify_route(st_idx, seg) == route
        with open(os.path.join(RDIR, rid + ".json"), "w") as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
        written.add(rid + ".json")
        return rid

    minfare_json = {}
    for cfg in CFGS:
        c = ctx[cfg]
        tl = []
        for rank, (p, s) in enumerate(top[cfg], 1):
            stp = best_paths[(cfg, p)]
            ridden, S, route = s["best"]
            rid = write_route(cfg, f"p{rank:02d}", stp, route, ridden, S,
                              {"rank_minfare_pairs": rank, "list": "top pairs (best route of each pair)"})
            names = [B.sids[x] for x in stp]
            tbs = tb_entries(B, c, names, S)
            tl.append({"a": names[0], "b": names[-1], "route10": route, "ridden10": ridden,
                       "extra10": ridden - route, "turnbacks": tbs,
                       "max_overlap_level": max([t["overlap_level"] for t in tbs], default=0),
                       "route_file": rid, "dist10": B.pair(*p)[5]})
        rl = []
        for rank, x in enumerate(top_routes[cfg]["entries"], 1):
            stp = [B.idx[s] for s in x["stations"]]
            Sx = frozenset(next(o.id for o in c.opts if o.iid == t["iid"] and B.sids[o.apex] == t["apex"])
                           for t in x["turnbacks"])
            rid = write_route(cfg, f"r{rank:02d}", stp, x["route10"], x["ridden10"], Sx,
                              {"rank_minfare_routes": rank, "list": "top routes (distinct (route, claim set) triples)",
                               "best_for_route": x["best_for_route"]})
            rl.append({k: x[k] for k in ("a", "b", "route10", "ridden10", "turnbacks", "max_overlap_level",
                                         "best_for_route")} | {"route_file": rid})
        minfare_json[c.name] = {"bmax10": c.bmax, "best": tl[0], "top_pairs": tl, "top_routes": rl,
                                "top_routes_threshold10": top_routes[cfg]["threshold10"],
                                "top_routes_complete_count": top_routes[cfg]["count"],
                                "champion_pair": champ_info[c.name]}
    for (cfg, k), (c_, stp) in sorted(lad_paths.items(), key=lambda x: (CFGS.index(x[0][0]), x[0][1])):
        ridden, p, S, route = c_
        rid = write_route(cfg, f"L{levels[k]:05d}", stp, route, ridden, S, {"ladder_ticket": levels[k]})
        ladder_out[k][cfg_name(cfg) + "_champ"]["route_file"] = rid
    stale = [fn for fn in os.listdir(RDIR) if re.fullmatch(r"tb_.*\.json", fn) and fn not in written]
    for fn in stale:
        os.remove(os.path.join(RDIR, fn))

    # ------------------------------------------------------------ parquet
    names_ = ["a", "b", "a_idx", "b_idx", "fare_ticket", "dist10", "longest10", "cfg", "ridden10", "route10",
              "extra10", "turnbacks", "exact", "max_overlap_level"]
    tbl = pa.table({k: list(col) for k, col in zip(names_, zip(*rows))},
                   schema=pa.schema([("a", pa.string()), ("b", pa.string()), ("a_idx", pa.int64()),
                                     ("b_idx", pa.int64()), ("fare_ticket", pa.int64()), ("dist10", pa.int64()),
                                     ("longest10", pa.int64()), ("cfg", pa.string()), ("ridden10", pa.int64()),
                                     ("route10", pa.int64()), ("extra10", pa.int64()),
                                     ("turnbacks", pa.list_(pa.string())), ("exact", pa.bool_()),
                                     ("max_overlap_level", pa.int64())]))
    con = duckdb.connect()
    con.register("t", tbl)
    con.execute(f"copy (select * from t order by cfg, a_idx, b_idx) to '{pq('pairs_turnback')}' (format parquet)")

    # ------------------------------------------------------------ report
    report_tail(B, ctx, top, top_routes, minfare_json, champ_info, ladder_out, mpairs)
    counts = {"variant_graphs": len(runner.variants), "solver_runs": runner.n_solver_runs,
              "solver_runs_cached": runner.n_cached, "solver_queries": runner.n_queries,
              "kbest_runs": runner.n_kbest_runs, "minfare_pairs": len(mpairs),
              "ladder_pairs_evaluated": {cfg_name(c): len(pairs_eval.get(c, {})) for c in CFGS},
              "ladder_pairs_exact": {cfg_name(c): sum(1 for s in pairs_eval.get(c, {}).values() if s["exact"])
                                     for c in CFGS},
              "set_evaluations": {cfg_name(c): ctx[c].search.n_set_evals for c in CFGS},
              "compatible_subsets": {cfg_name(c): ctx[c].nsub for c in CFGS},
              "options": {cfg_name(c): len(ctx[c].opts) for c in CFGS},
              "pairs_turnback_rows": len(rows), "route_files": len(written), "uncontracted_crosscheck": xcheck}
    timings["total_s"] = round(time.time() - T0, 1)
    timings["solver_wall_s"] = round(runner.solver_time, 1)
    say(f"\ncounts: {json.dumps(counts, ensure_ascii=False)}")
    say(f"timings: {json.dumps(timings)}")
    rules_static = []
    for ins in insts:
        t = ptab.get(ins["iid"])
        rules_static.append({"iid": ins["iid"], "rule": ins["rule"], "kind": ins["kind"], "grade": ins["grade"],
                             "pattern": ins["pattern"], "junction": B.sids[ins["junction"]],
                             "section": [B.sids[x] for x in ins["section"]], "turn_at": ins["turn_at"],
                             **({"claimable_apex_noltd": t["claimable_noltd"], "claimable_apex_ltd": t["claimable_ltd"]}
                                if t else {})})
    outj = {"note": NOTE, "version": 2, "rules_version": rules.get("version"), "rules_sha": rh,
            "rules_path": os.path.relpath(args.rules, ROOT), "min_ticket": B.minf, "headline_cfg": cfg_name(HEADLINE),
            "cfgs": [cfg_name(c) for c in CFGS], "bmax10": {cfg_name(c): ctx[c].bmax for c in CFGS},
            "claimability": {"meta": pmeta, "instances": ptab,
                             "note": "static and deliberately optimistic: a hop counts if it runs through the junction "
                                     "between a section station and either pattern side; whether its far end fits "
                                     "the route is not checked"},
            "compatibility_audit": {cfg_name(c): ctx[c].audit for c in CFGS},
            "same_excursion_rule": "instances describing the same physical excursion (same junction and first "
                                   "section station, e.g. 160-2-7c-* / 160-2-6c and 160-4-higashikanagawa) are "
                                   "counted once",
            "simple_champion": {"a": CHAMP[0], "b": CHAMP[1], "total10": CHAMP[2], "per_cfg": champ_info},
            "rules_static": rules_static, "minfare": minfare_json, "enumerator_selfcheck": selfcheck,
            "ladder": ladder_out, "ladder_exact": bool(ladder_out),
            "pairs_turnback_note": "rows with exact=False (fares above the minimum) are LOWER BOUNDS of the pair value, "
                                   "not pair optima; ladder level values are exact",
            "counts": counts, "timings": timings}
    with open(os.path.join(OUT, "variant_turnback.json"), "w") as f:
        json.dump(outj, f, ensure_ascii=False)
    with open(os.path.join(OUT, "variant_turnback_report.txt"), "w") as f:
        f.write("\n".join(REPORT) + "\n")


def fmt_tbs(tbs):
    return ", ".join(f"{t['iid']}@{t['apex']}+{km(t['extra10'])}/O{t['overlap_level']}" for t in tbs) or "-"


def report_tail(B, ctx, top, top_routes, minfare_json, champ_info, ladder_out, mpairs):
    say(f"\n=== Minimum fare ({B.minf} yen): headline per configuration (graph upper bounds) ===")
    say("  turn-backs: iid@apex+extra km/O<overlap level>")
    say(f"  {'cfg':<18}{'BMAX':>6}  {'best pair':<16}{'ridden':>8}{'route':>8}{'maxO':>5}  turn-backs")
    for cfg in CFGS:
        m = minfare_json[cfg_name(cfg)]["best"]
        say(f"  {cfg_name(cfg):<18}{km(ctx[cfg].bmax):>6}  {m['a'] + '-' + m['b']:<16}{km(m['ridden10']):>8}"
            f"{km(m['route10']):>8}{m['max_overlap_level']:>5}  {fmt_tbs(m['turnbacks'])}")
    say(f"\nSimple-path champion {CHAMP[0]}-{CHAMP[1]} {km(CHAMP[2])} km (out/routes/mf001.json) in every cfg:")
    for cfg in CFGS:
        ci = champ_info[cfg_name(cfg)]
        say(f"  {cfg_name(cfg):<18} on the champion route: {km(ci['route_ridden10'])} km "
            f"[{fmt_tbs(ci['route_turnbacks'])}];  pair best {km(ci['pair_best_ridden10'])} km (route "
            f"{km(ci['pair_best_route10'])}{', = mf001 route' if ci['pair_best_same_route_as_mf001'] else ''}) "
            f"[{fmt_tbs(ci['pair_best_turnbacks'])}]")
    for cfg in CFGS:
        n = cfg_name(cfg)
        say(f"\n-- {n} (BMAX {km(ctx[cfg].bmax)} km): top {NTOP} PAIRS (best route of each pair):")
        say(f"  {'#':>2} {'A':<12}{'B':<12}{'ridden':>8}{'route':>8}{'extra':>7}{'O':>3}  turn-backs")
        for k, e in enumerate(minfare_json[n]["top_pairs"], 1):
            say(f"  {k:>2} {e['a']:<12}{e['b']:<12}{km(e['ridden10']):>8}{km(e['route10']):>8}"
                f"{km(e['extra10']):>7}{e['max_overlap_level']:>3}  {fmt_tbs(e['turnbacks'])}")
        tr = top_routes[cfg]
        say(f"   top {NTOP} ROUTES (distinct (route, claim set) triples over all {len(mpairs)} pairs; complete list "
            f"down to {km(tr['threshold10'])} km has {tr['count']} triples on {tr['distinct_routes']} routes of "
            f"{tr['pairs']} pairs; * = the best claim set of that route):")
        for k, e in enumerate(minfare_json[n]["top_routes"], 1):
            say(f"  {k:>2} {e['a']:<12}{e['b']:<12}{km(e['ridden10']):>8}{km(e['route10']):>8}"
                f"{km(e['ridden10'] - e['route10']):>7}{e['max_overlap_level']:>3}{'*' if e['best_for_route'] else ' '} "
                f"{fmt_tbs(e['turnbacks'])}  ({e['route_file']})")
    if ladder_out:
        say("\n=== Fare ladder (cumulative best ridden10 for tickets <= level; * = new champion; exact level values) ===")
        for grp in MODES:
            cf = [c for c in CFGS if c[0] == grp]
            hdr = "".join(f"{'-'.join(c[1:]):>14}" for c in cf)
            say(f"  mode {grp}:\n{'ticket':>7}{'simple':>9}{hdr}")
            for e in ladder_out:
                cells = "".join(f"{km(e[cfg_name(c)]):>13}{'*' if e[cfg_name(c) + '_champ']['new'] else ' '}"
                                for c in cf)
                say(f"{e['ticket']:>7}{km(e['simple10']):>9}{cells}")
        say("\n  champions where the value changes (cfg: pair [turn-backs], max overlap level):")
        for e in ladder_out:
            news = [f"{cfg_name(c)}: {e[cfg_name(c) + '_champ']['a']}-{e[cfg_name(c) + '_champ']['b']} "
                    f"[{fmt_tbs(e[cfg_name(c) + '_champ']['turnbacks'])}]"
                    for c in CFGS if e[cfg_name(c) + "_champ"]["new"] and c[0] == "a"]
            if news:
                say(f"  {e['ticket']:>5}: " + "; ".join(news))
        v1 = json.load(open(V1_JSON)) if os.path.exists(V1_JSON) else None
        if v1:
            say(f"\n  differences vs v1 (rules {v1['rules_version']}; v1 forbid -> v2 *-forbid-*, v1 allow -> "
                f"v2 *-allow-*; v1 used non-ltd pass flags):")
            nd = 0
            for e, e1 in zip(ladder_out, v1["ladder"]):
                assert e["ticket"] == e1["ticket"]
                diffs = []
                for c in CFGS:
                    old = e1.get(f"{c[0]}-{'forbid' if c[1] == 'forbid' else 'allow'}")
                    if old is not None and old != e[cfg_name(c)]:
                        diffs.append(f"{cfg_name(c)} {km(old)}->{km(e[cfg_name(c)])}")
                if diffs:
                    nd += 1
                    say(f"  {e['ticket']:>5}: " + "; ".join(diffs))
            say(f"  ({nd} of {len(ladder_out)} levels differ in at least one cfg)")
    say("\nNOTES\n"
        "  * All values are graph upper bounds; whether a route can be ridden is decided by src/schedule.py.\n"
        "  * pairs_turnback.parquet: rows with exact=False (fares above the minimum) are lower bounds of the pair "
        "value, never pair optima; the ladder level values are exact.\n"
        "  * Two instances describing the same physical excursion (same junction and first section station, e.g. "
        "160-2-7c-* and 160-4-higashikanagawa, both 東神奈川->横浜) are counted once.\n"
        "  * The pass flags are static and optimistic (see the claimability table): with noltd, 160-4-kanda is "
        "claimable because 上野東京ライン trains pass 神田 between 東京 and 秋葉原 (u side); on routes that run "
        "秋葉原-神田-御茶ノ水 in the other orientation only limited expresses may fit - the scheduler decides.")


# ============================================================================ enumerate subcommand
def main_enumerate(argv):
    ap = argparse.ArgumentParser(prog="variant_turnback.py enumerate")
    ap.add_argument("--cfg", required=True)
    ap.add_argument("--min-ridden", type=float, required=True, help="threshold in km (ridden10 >= round(10*km))")
    ap.add_argument("--fare", type=int, default=None, help="pairs of this ticket fare (default: the minimum fare)")
    ap.add_argument("--pairs", nargs="*", default=None, help="a_idx,b_idx ... instead of the fare class")
    ap.add_argument("--max", type=int, default=200000)
    ap.add_argument("--brute", action="store_true", help="also cross-check every listed pair by brute force")
    ap.add_argument("--out", required=True)
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--rules", default=os.path.join(DATA, "turnback_rules.json"))
    args = ap.parse_args(argv)
    cfg = parse_cfg(args.cfg)
    T = int(round(args.min_ridden * 10))
    t0 = time.time()
    B, rules, raw, insts, rh, runner, ptab, pmeta, pass_apex = setup_common(args)
    c = Ctx(B, runner, insts, pass_apex, cfg)
    assert not c.interior_only
    if args.pairs:
        pairs = []
        for s in args.pairs:
            a, b = map(int, s.split(","))
            p = (min(a, b), max(a, b))
            assert p in B.pairs, f"unknown pair {s}"
            pairs.append(p)
        fare = None
    else:
        fare = args.fare if args.fare is not None else B.minf
        pairs = sorted(k for k, r in B.pairs.items() if r[6] == fare)
        assert pairs, f"no pair has the fare {fare}"
    e = enumerate_triples(B, runner, c, pairs, T, args.max)
    ent = e["entries"]
    print(f"enumerate {c.name}: {len(pairs)} pairs, T = {km(T)} km: {len(ent)} triples "
          f"({e['raw_count']} before merging), complete={e['complete']}, covered down to {km(e['covered10'])} km, "
          f"{e['candidate_sets']} candidate (pair, set) combinations, {e['seconds']} s", file=sys.stderr)
    # self-check against pairs_turnback.parquet (exact rows; same rules)
    checks = {}
    pj = os.path.join(OUT, "variant_turnback.json")
    same_rules = os.path.exists(pj) and json.load(open(pj)).get("rules_sha") == rh
    if same_rules and os.path.exists(pq("pairs_turnback")):
        rows = B.c.execute(f"select a_idx, b_idx, ridden10, exact from '{pq('pairs_turnback')}' where cfg = ?",
                           [c.name]).fetchall()
        pv = {(r[0], r[1]): (r[2], r[3]) for r in rows}
        firsts = {}
        for x in ent:
            firsts.setdefault((min(x["a_idx"], x["b_idx"]), max(x["a_idx"], x["b_idx"])), x["ridden10"])
        n_ok = n_bad = n_cmp = 0
        for p in pairs:
            if p not in pv:
                continue
            val, exact = pv[p]
            n_cmp += 1
            f = firsts.get(p)
            if exact:
                ok = (f == val) if val >= e["covered10"] else (f is None or f < e["covered10"] or f == val)
                ok = ok and (f is None or f <= val)
            else:
                ok = f is None or f >= val or val < T
            n_ok += ok
            n_bad += not ok
        checks["parquet"] = {"pairs_compared": n_cmp, "ok": n_ok, "bad": n_bad}
        print(f"  check vs pairs_turnback.parquet: {n_cmp} pairs compared, {n_bad} inconsistent", file=sys.stderr)
        assert n_bad == 0
    else:
        checks["parquet"] = "skipped (pairs_turnback.parquet missing or built from another rule table)"
    if args.brute:
        bl = []
        for p in sorted({(min(x["a_idx"], x["b_idx"]), max(x["a_idx"], x["b_idx"])) for x in ent}):
            mine = raw_keys([x for x in ent if (min(x["a_idx"], x["b_idx"]), max(x["a_idx"], x["b_idx"])) == p])
            brute, npaths = brute_triples_kbest(B, runner, c, p, T)
            bl.append({"pair": [B.sids[p[0]], B.sids[p[1]]], "equal": mine == brute, "triples": len(mine),
                       "brute": len(brute), "paths_scored": npaths})
            print(f"  brute {B.sids[p[0]]}-{B.sids[p[1]]}: {len(brute)} vs {len(mine)} -> "
                  f"{'EQUAL' if mine == brute else 'DIFFERENT'} ({npaths} routes scored)", file=sys.stderr)
            assert mine == brute or not e["complete"]
        checks["brute"] = bl
    out = {"cfg": c.name, "rules_version": rules.get("version"), "rules_sha": rh, "fare": fare,
           "pairs": len(pairs), "min_ridden_km": args.min_ridden, "threshold10": T, "complete": e["complete"],
           "covered10": e["covered10"],
           "covered_note": "all triples with ridden10 >= covered10 are listed" if not e["complete"] else
           "all triples with ridden10 >= threshold10 are listed",
           "count": len(ent), "count_before_merging": e["raw_count"], "candidate_sets": e["candidate_sets"],
           "distinct_routes": len({tuple(x["stations"]) for x in ent}),
           "pairs_with_triples": len({(x["a_idx"], x["b_idx"]) for x in ent}),
           "proof": PROOF, "checks": checks, "bmax10": c.bmax, "seconds": round(time.time() - t0, 1),
           "fields": "a, b (route direction a -> b), stations, route10, ridden10 = route10 + sum extra10, "
                     "turnbacks[{iid, iids (instances describing the same excursion), junction, apex, extra10, "
                     "overlap_level, apex_is_max}], max_overlap_level, best_for_route",
           "triples": ent}
    with open(args.out, "w") as f:
        json.dump(out, f, ensure_ascii=False)
    print(f"wrote {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
