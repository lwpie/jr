#!/usr/bin/env python3
"""WHAT-IF variant: the "6の字" (tadpole) route COMBINED with turn-back specials.

Added on 2026-12-10: this combination had not been computed before; the cross-validation against another
enthusiast's independent project, which reports it, showed the gap.  The script grew out of a one-off check of that
day and was independently re-checked.  Neither variant is part of the main results; both readings are contested.

Route model (= src/variant_tadpole.py): on a ticket A -> B of the MINIMUM-FARE class (pairs.parquet, sold = true,
fare_ticket = the minimum; B of degree >= 3) the route is
    A -> ... -> n -> B      with e = (n, B) the final section,
a simple path A -> n that does not use e (it may pass B once in the middle), followed by e.  A path that does not
pass B is an ordinary simple route (so the value is max(simple, 6の字) as in variant_tadpole).  Starting with a loop
is never allowed (A keeps the interior-station restriction of the rule table; B does not).

Turn-backs: the options (instance x apex) of data/turnback_rules.json built by src/variant_turnback.py (Base,
load_rules, pass_table, make_options, compat_matrix, CliqueTools; imported, not modified); ridden10 = route10 +
sum of the claimed bonuses.  Overlap reading: the page's default 'ends' (an excursion may share stations / sections
with the route but may not contain its first or last station).

Graph search (exact, per (A, B, e) and claim set S, on UNCONTRACTED variant graphs, work dir data/work/tadpole_tb/):
  * e is deleted; the query is the longest simple path A -> n (build/solver bulk) + w(e);
  * an option whose pattern avoids e: the standard forced construction of variant_turnback (at an interior core
    station keep only the two pattern edges, at an anchor only the pattern edge; +M on one pattern edge); an anchor
    at B is impossible (the route ends at B through e);
  * an option whose pattern contains e: B must be a core END; the rest of the pattern must end the path at n;
  * value >= |S'| M (S' = options that got an M edge)  <=>  every pattern realised;
  * level-wise set search with the bound real(subsets) + max compatible extension (as variant_turnback.Search);
  * every triple (A, B, e, S) with ridden >= T is expanded into ALL its station sequences (solver kbest, K grown
    x4 until the K-th value is below T) and each sequence is re-verified in Python on tokyo_segments (tadpole
    form, patterns, overlap levels, arithmetic).
Readings (two values are reported):
  ordinary   cfg a-ends-noltd; every 'pass' claim (第160条の4) must be realisable on THIS route by an ordinary
             train: a stop-to-stop hop of a non-limited-express record (SaturdayHoliday + night file, the
             scheduler's loaders) that runs through the junction J without stopping, either from a route station
             before J (its real path = the route up to J, then the section up to the hop's end: 'in') or from a
             section station to a route station after J ('out').  (variant_turnback's pass table is optimistic per
             side; here the hop's far end must fit the route.)  Turn-backs of kind 'any' (第160条の2) need no check.
  ltd1       cfg a-ends-ltd; the same check with limited expresses allowed, at most ONE claim relying on a
             limited-express hop (one limited-express ticket).
  The threshold T starts at --min-ridden and is lowered by --step until each reading has >= 2 distinct
  realisable values (maximum and next value).
Self-check: for the winning pair the set {(station sequence, claim set) with ridden >= T} is recomputed by an
independent enumeration: ALL simple paths A -> n of the graph without e by plain DFS (the embedded C++ helper of
variant_turnback, compiled into the work dir; not build/solver), every subset of the claimable options scored in
Python; the two sets must be equal.  Also: per-(A, B) base values reproduce pairs_tadpole.parquet.

Timetable (12/31-1/1, standard transfer table, sweep conventions: first departure 12/31 04:00-16:00, overnight
window 25:15-28:15, two service days), done conservatively WITHOUT changing the scheduler (src/schedule.py rejects
a repeated station): the simple PREFIX A .. n (it passes B once) is scheduled with the witness's turn-backs
required (--turnback a --tb-overlap ends --tb-require ..., --ltdexp no | tb), for every feasible first departure;
then the last ride n -> B is added with an ORDINARY CHANGE OF TRAIN at n (schedule.search with init = (n, arrival,
arriving railway): transfer time and overnight rule apply; ordinary trains only).  These "change-of-train" numbers
are upper bounds and are kept unchanged in the output.

Stay-on-board reading (exact; added 2026-12-10; fields 'onboard' in the output): the earliest arrival at B
over ALL valid rides of the whole walk A .. n, B, in which the rider may also stay on the train through n (the train
calls at n and continues to B, also along a 'next' chain, or passes n without stopping), may have boarded that
train anywhere before n, or may change at n.  Method, outside the engine (src/schedule.py is not changed): the
final B is given a virtual twin B' = B + VEND, and the engine is run unchanged on the SIMPLE walk A .. n, B':
  * network: the edge n - B' with the length of e (B' is a leaf, so no other distance changes);
  * timetable: for every record (of every day set, night file included) and every call k >= 1 at B whose
    stop-to-stop hop x -> B could lie on the walk (shortest-distance case: dist(x, B) = dist(x, n) + |e|, i.e. a
    shortest path x -> B ends with n, B; listed-path case (HOP_VIA / HOP_VIA_RAILWAY): the listed path ends with
    n, B, and the same path with B' is registered for x -> B'), a CLONE of the record truncated after call k with
    that call renamed B'.  The clone keeps id prefix, number, railway, type and minutes, and inherits every
    through link INTO the record ('prev', and every record whose 'next' names it).
Why this is exact: a ride of the walk ends with a leg that alights at the final B from some record r at call k.
The hop into that call is usable on the walk iff it is usable on the augmented walk as a hop into B' (the engine
judges a hop by its interpretation length against dist(x, y), or by the listed path; by the equalities above both
judgements agree, and a hop whose shortest path to B does not end with n, B can never end the walk).  Every other
hop is untouched.  The clone of r up to call k has the same calls and minutes as r, so a rider who boards r at any
earlier stop (or is carried into it by a through link) can be on the clone instead, and vice versa; so the set of
valid rides of A .. n, B and of A .. n, B' are the same up to the renaming, with the same transfer rule (a change
at n needs the transfer time; staying on board needs none), overnight rule, train classes and required turn-backs
(checked: the matched excursions equal those of the prefix route).  The engine's earliest-arrival profile on the
augmented walk is therefore the earliest arrival over all of them.  Duplicate records (r and its clone) only add
identical alternatives.  Self-checks: per first departure the stay-on-board arrival is <= the change-of-train
arrival, and its feasible set contains the change-of-train one.  Unit tests: tests/test_tadpole_onboard.py.

Overnight-wait policy (src/schedule.py rule 5, tie-break of plan_search): the stay-on-board earliest_plan comes from
schedule.plan_search on the walk (one search, so the rule applies as for any route).  The change-of-train rows join
two searches; their plan is chosen by the same rule on the JOINED plan (joined_plan): FULL = the row's arrival
(prefix earliest arrival at n, then the last ride; unchanged); for one overnight rule (FULL, STRICT, threshold tau)
the joined optimum is every label of the prefix at n (earliest arrival, earliest arrival >= thr, per arriving
railway: exact for the continuation, as inside schedule.search) continued by the last ride from n under the same
rule; STRICT equal -> 'strict-equal', else the largest tau in (w_start, w_end) with the same arrival -> 'from', else
'full'; no route position at an extra station -> 'none' (the piecewise plan).  So a prefix that reaches n later
without the extra station but still makes the same last train is chosen.  Every exported plan block (rows,
earliest_arrival_plan, onboard.earliest_plan) carries night_extra_mode, night_extra_use (from the joined plan, the
wait at n included) and night_extra_from for 'from', when an overnight-wait policy is in force.

Output: out/variant_tadpole_tb.json; report on stdout.
Usage: .venv/bin/python -I src/variant_tadpole_turnback.py [--threads 8] [--min-ridden 1056.0] [--step 1.0]
       [--timetable-only]   (redo only the timetable part from the witnesses in out/variant_tadpole_tb.json)
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from collections import defaultdict
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
import variant_turnback as vt  # noqa: E402
import schedule as S  # noqa: E402

WORK = os.path.join(ROOT, "data", "work", "tadpole_tb")
SOLVER = os.path.join(ROOT, "build", "solver")
OUTF = os.path.join(ROOT, "out", "variant_tadpole_tb.json")
M = vt.MBIG
READINGS = {"ordinary": {"cfg": "a-ends-noltd", "ltdexp": "no", "max_ltd_claims": 0},
            "ltd1": {"cfg": "a-ends-ltd", "ltdexp": "tb", "max_ltd_claims": 1}}
NOTE = ("WHAT-IF variant: '6の字' (the route may end at a station B it already passed once, on a ticket A->B) "
        "COMBINED with the turn-back specials (第160条の2 / 第160条の4第2項), overlap reading 'ends'. Both readings are "
        "contested and NOT part of the main results. Values are graph-level maxima over the minimum-fare class; "
        "the timetable check is given twice: with an ordinary change of train before the last section (upper bound, "
        "fields earliest_arrival / feasible_first_departures) and exact with staying on board through the last "
        "junction allowed (fields 'onboard').")


def h(*parts):
    x = hashlib.sha256()
    for p in parts:
        x.update(str(p).encode())
        x.update(b"\0")
    return x.hexdigest()[:20]


# ============================================================================ graph search (from d3max_tadpole_tb)
class G:
    """uncontracted variant graph for (e, S)."""

    def __init__(self, Bs, e, S_, overlap, a_idx, b_idx):
        self.ok = True
        self.k = 0                         # number of M edges
        dele = set()
        madd = defaultdict(int)
        n_, b_ = Bs.edges[e][0], Bs.edges[e][1]
        nb = n_ if b_ == b_idx else b_
        assert {n_, b_} == {nb, b_idx}
        self.nb = nb
        for o in S_:
            core = list(o.ins["core"])
            pe = [Bs.eid[frozenset((u, v))] for u, v in zip(core, core[1:])]
            if o.anchors - {a_idx, b_idx}:
                self.ok = False
                return
            if e in pe:
                if b_idx not in (core[0], core[-1]):
                    self.ok = False
                    return
                if core[0] == b_idx:
                    core = core[::-1]
                    pe = pe[::-1]
                anc_other = o.ins["anc0"] if core[0] == o.ins["core"][0] else o.ins["anc1"]
                assert core[-1] == b_idx and core[-2] == nb
                rest, rpe = core[:-1], pe[:-1]
                for k2 in range(1, len(rest) - 1):
                    dele |= set(Bs.inc[rest[k2]]) - {rpe[k2 - 1], rpe[k2]}
                if len(rest) >= 2:
                    dele |= set(Bs.inc[nb]) - {rpe[-1]}
                    madd[rpe[0]] += M
                    self.k += 1
                if anc_other:
                    if rest[0] != a_idx:
                        self.ok = False
                        return
                    if len(rest) >= 2:
                        dele |= set(Bs.inc[rest[0]]) - {rpe[0]}
            else:
                if b_idx in o.anchors:
                    self.ok = False          # the route ends at B through e, not through the pattern edge
                    return
                dele |= o.dele
                madd[o.medge] += M
                self.k += 1
            if overlap == "forbid":
                for s in o.deleted_st:
                    dele |= set(Bs.inc[s])
        if any(x in dele for x in madd):
            self.ok = False
            return
        lines = []
        self.fe = -1                       # id of e in the variant graph (passed to the solver as forbidden)
        for eid, (u, v, w) in enumerate(Bs.edges):
            if eid in dele:
                continue
            if eid == e:
                self.fe = len(lines)
            lines.append(f"{u} {v} {w + madd.get(eid, 0)}")
        self.text = f"{Bs.n} {len(lines)}\n" + "\n".join(lines) + "\n"
        self.key = h(self.text)


def _graph_file(gtext, gkey):
    os.makedirs(WORK, exist_ok=True)
    gf = os.path.join(WORK, f"g_{gkey}.txt")
    if not os.path.exists(gf):
        with open(gf + f".{os.getpid()}", "w") as f:
            f.write(gtext)
        os.replace(gf + f".{os.getpid()}", gf)
    return gf


def run_bulk(gtext, gkey, qs, threads):
    gf = _graph_file(gtext, gkey)
    qtext = f"{len(qs)}\n" + "".join(f"{a} {b} {f} -1\n" for a, b, f in qs)
    of = os.path.join(WORK, f"o_{h(gkey, qtext)}.txt")
    if not os.path.exists(of):
        qf = of + ".q"
        with open(qf, "w") as f:
            f.write(qtext)
        r = subprocess.run([SOLVER, "bulk", gf, qf, of + ".tmp", str(threads)], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(r.stderr)
        os.replace(of + ".tmp", of)
        os.remove(qf)
    vals = [int(x) for x in open(of).read().split()]
    assert len(vals) == len(qs)
    return vals


def run_kbest(gtext, gkey, qs, K, threads):
    gf = _graph_file(gtext, gkey)
    qtext = f"{len(qs)}\n" + "".join(f"{a} {b} {f} -1\n" for a, b, f in qs)
    of = os.path.join(WORK, f"k_{h(gkey, qtext, K)}.jsonl")
    if not os.path.exists(of):
        qf = of + ".q"
        with open(qf, "w") as f:
            f.write(qtext)
        r = subprocess.run([SOLVER, "kbest", gf, qf, of + ".tmp", str(K), str(threads)], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(r.stderr)
        os.replace(of + ".tmp", of)
        os.remove(qf)
    return [json.loads(line) for line in open(of) if line.strip()]


def verify(Bs, names, claims, overlap, route10, ridden10):
    """independent of the solver graph: tokyo_segments lengths, tadpole form, patterns, overlap -> levels."""
    a, b = names[0], names[-1]
    cnt = defaultdict(int)
    for s in names:
        cnt[s] += 1
    assert all(v == 1 for s, v in cnt.items() if s != b) and cnt[b] in (1, 2), "not a tadpole/simple route"
    secs = [frozenset(p) for p in zip(names, names[1:])]
    assert len(secs) == len(set(secs)), "section repeated"
    k10 = sum(Bs.segkm[s] for s in secs)
    assert k10 == route10, (k10, route10)
    nameset = set(names)
    extra, levels = 0, []
    keys = [k for o in claims for k in o.ekeys]
    assert len(set(keys)) == len(keys) and len({o.iid for o in claims}) == len(claims)
    for o in claims:
        assert vt.occurs(names, o.ins["pattern"]), f"pattern {o.iid}"
        lv = vt.overlap_level(Bs, names, o)
        if overlap == "forbid":
            assert lv == 0, o.iid
        if overlap == "ends":
            assert lv <= 2, o.iid
        sec = [Bs.sids[x] for x in o.section]
        pre = [Bs.sids[x] for x in o.ins["pre"]]
        e1 = 2 * sum(Bs.segkm[frozenset(p)] for p in zip(sec, sec[1:]))
        e2 = 2 * sum(Bs.segkm[frozenset(p)] for p in zip(pre, pre[1:])) if pre else 0
        assert e1 + e2 == o.bonus
        levels.append(lv)
        extra += e1 + e2
    assert k10 + extra == ridden10
    return levels


class Ctx:
    def __init__(self, Bs, insts, pass_apex, cfgs):
        self.cfgs = cfgs
        self.cfg = vt.parse_cfg(cfgs)
        self.overlap = self.cfg[1]
        self.opts = vt.make_options(Bs, insts, self.cfg, pass_apex)
        self.comp, _audit, _ = vt.compat_matrix(self.opts, self.overlap)
        self.cq = vt.CliqueTools(self.opts, self.comp)

    def valid(self, a, b):
        """options considered for the pair (as d3max_tadpole_tb / variant_turnback: per instance only the apex of
        the largest bonus outside 'forbid')"""
        ids = []
        for o in self.opts:
            bad_a = set(o.interior) | (set(o.exc_st) if self.overlap in ("forbid", "ends") else set())
            bad_b = set(o.exc_st) if self.overlap in ("forbid", "ends") else set()
            if a in bad_a or b in bad_b or not o.anchors <= {a, b}:
                continue
            ids.append(o.id)
        if self.overlap != "forbid":
            best = {}
            for i in ids:
                o = self.opts[i]
                if o.iid not in best or o.bonus > self.opts[best[o.iid]].bonus:
                    best[o.iid] = i
            ids = sorted(best.values())
        return tuple(ids)


def base_values(Bs, threads):
    """(A, B, e) candidates over the minimum-fare class and their values without claims (longest A -> n without e
    + w(e)); checked against pairs_tadpole.parquet"""
    cands = []
    for (ai, bi), r in Bs.pairs.items():          # Bs.pairs = sold pairs only
        if r[6] != Bs.minf:
            continue
        for a, b in ((ai, bi), (bi, ai)):
            if len(Bs.inc[b]) < 3:
                continue
            for e in Bs.inc[b]:
                u, v, w = Bs.edges[e]
                nb = u if v == b else v
                if nb != a:
                    cands.append((a, b, e, nb, w))
    base, byg, gcache = {}, defaultdict(list), {}
    for a, b, e, nb, w in cands:
        g = G(Bs, e, [], "allow", a, b)
        gcache[g.key] = g
        byg[g.key].append((a, b, e, nb, w, g.fe))
    for key, lst in byg.items():
        vals = run_bulk(gcache[key].text, key, [(a, nb, fe) for a, b, e, nb, w, fe in lst], threads)
        for (a, b, e, nb, w, fe), val in zip(lst, vals):
            base[(a, b, e)] = val + w if val >= 0 else -1
    tp = {(r[0], r[1]): r[2] for r in Bs.c.execute(
        f"select a_idx, b_idx, tadpole10 from '{vt.pq('pairs_tadpole')}' where fare_ticket = {Bs.minf}").fetchall()}
    mx = defaultdict(lambda: -1)
    for (a, b, e), v in base.items():
        mx[(a, b)] = max(mx[(a, b)], v)
    bad = [(k, mx[k], tp.get(k)) for k in mx if max(mx[k], Bs.pair(*k)[4]) != tp.get(k)]
    assert not bad, f"base values differ from pairs_tadpole.parquet: {bad[:5]}"
    return cands, base, len(mx)


def search(Bs, ctx, base, T, threads):
    """all (A, B, e, S) with ridden >= T, expanded into every station sequence -> list of records"""
    opts, comp, cq = ctx.opts, ctx.comp, ctx.cq
    triples, n_eval, st, frontier = [], 0, {}, {}
    for (a, b, e), v in base.items():
        if v < 0:
            continue
        vo = ctx.valid(a, b)
        if v + cq.max_ext(set(), vo) < T:
            continue
        st[(a, b, e)] = {"real": {frozenset(): v}, "valid": vo}
        frontier[(a, b, e)] = [frozenset()]
        if v >= T:
            triples.append((v, v, a, b, e, frozenset()))
    n_surv = len(st)
    while frontier:
        tasks = defaultdict(list)
        gcache = {}
        for p, prev in frontier.items():
            s = st[p]
            seen = set()
            for Tset in prev:
                mxo = max(Tset) if Tset else -1
                for o in s["valid"]:
                    if o <= mxo or any(not comp[o][t] for t in Tset):
                        continue
                    S_ = Tset | {o}
                    if S_ in seen:
                        continue
                    seen.add(S_)
                    rv = [s["real"].get(S_ - {x}) for x in S_]
                    if any(r is None for r in rv) or min(rv) + cq.max_ext(S_, s["valid"]) < T:
                        continue
                    g = G(Bs, p[2], [opts[x] for x in sorted(S_)], ctx.overlap, p[0], p[1])
                    if not g.ok:
                        continue
                    gcache[g.key] = g
                    tasks[g.key].append((p, S_, g.nb, g.fe, g.k))
        if not tasks:
            break
        newf = defaultdict(list)
        for key, lst in tasks.items():
            g = gcache[key]
            vals = run_bulk(g.text, key, [(p[0], nb, fe) for p, S_, nb, fe, k in lst], threads)
            n_eval += len(lst)
            for (p, S_, nb, fe, k), val in zip(lst, vals):
                if val >= k * M:
                    route = val - k * M + Bs.edges[p[2]][2]
                    assert route <= st[p]["real"][frozenset()]
                    st[p]["real"][S_] = route
                    newf[p].append(S_)
                    ridden = route + sum(opts[x].bonus for x in S_)
                    if ridden >= T:
                        triples.append((ridden, route, p[0], p[1], p[2], S_))
        frontier = dict(newf)
    recs = []
    for ridden, route, a, b, e, S_ in triples:
        claims = [opts[x] for x in sorted(S_)]
        g = G(Bs, e, claims, ctx.overlap, a, b)
        bonus = ridden - route
        K = 64
        while True:
            kr = run_kbest(g.text, g.key, [(a, g.nb, g.fe)], K, threads)[0]
            vals = [q["len"] - g.k * M + Bs.edges[e][2] for q in kr["paths"]]
            if len(vals) < K or vals[-1] + bonus < T:
                break
            K *= 4
        sel = [(v, q) for v, q in zip(vals, kr["paths"]) if v + bonus >= T]
        assert sel and sel[0][0] == route, "kbest did not recover the route"
        for v, q in sel:
            names = [Bs.sids[x] for x in q["nodes"]] + [Bs.sids[b]]
            levels = verify(Bs, names, claims, ctx.overlap, v, v + bonus)
            recs.append({"ridden10": v + bonus, "route10": v, "a": Bs.sids[a], "b": Bs.sids[b], "e": e,
                         "last_from": Bs.sids[g.nb], "loop": names.count(Bs.sids[b]) == 2,
                         "claims": claims, "levels": levels, "stations": names})
    return recs, {"triples_surviving_bound": n_surv, "of_triples": len(base), "variant_evaluations": n_eval,
                  "triples_at_or_above_T": len(triples)}


# ============================================================================ train-class check of 'pass' claims
class PassHops:
    """stop-to-stop hops of the scheduler's records (SaturdayHoliday + night file) that pass a 'pass' junction"""

    def __init__(self, Bs, insts):
        self.net = S.load_network()
        recs = S.load_records("SaturdayHoliday")
        night, _A, _c = S.load_night(S.DEF_ALLNIGHT, extra=None)     # records only (no overnight rule here)
        juncs = {Bs.sids[i["junction"]] for i in insts if i["kind"] == "pass"}
        self.by_j = defaultdict(set)          # J -> {(path tuple, ltd, example)}
        for r in recs + night:
            ltd = "LimitedExpress" in (r["type"] or "")
            st = r["stops"]
            for k in range(len(st) - 1):
                x, y = st[k][0], st[k + 1][0]
                if x == y or x not in self.net.adj or y not in self.net.adj:
                    continue
                p = self.path(x, y, r["railway"])
                if p is None:
                    continue
                for J in juncs.intersection(p[1:-1]):
                    self.by_j[J].add((tuple(p), ltd, f"{r['number']} {x}->{y}"))

    def path(self, x, y, railway):
        p = self.net.via(x, y, railway)
        if p is not None:
            return p
        try:
            return self.net.sp_path(x, y)
        except ValueError:
            return None

    def realisers(self, Bs, o, names):
        """-> {False: [examples of ordinary hops], True: [limited-express hops]} that realise option o on the route"""
        J = Bs.sids[o.ins["junction"]]
        sec = [Bs.sids[x] for x in o.section]           # J .. apex
        out = {False: [], True: []}
        for j in [i for i, s in enumerate(names) if s == J]:
            for p, ltd, ex in self.by_j.get(J, ()):
                k = p.index(J)
                ok = False
                # 'in': route ... J (passed) -> section station
                if k >= 1 and j - k >= 0 and list(p[:k + 1]) == names[j - k:j + 1] and \
                        list(p[k:]) == sec[:len(p) - k]:
                    ok = True
                # 'out': section station -> J (passed) -> route ...
                if k >= 1 and list(p[:k + 1]) == sec[:k + 1][::-1] and list(p[k:]) == names[j:j + len(p) - k]:
                    ok = True
                if ok:
                    out[ltd].append(ex)
        return out


def realisable(Bs, ph, rec, max_ltd_claims):
    """(ok, per-claim realisers) for the reading: every pass claim realisable; at most max_ltd_claims of them
    only by a limited express"""
    info, n_ltd = [], 0
    for o in rec["claims"]:
        if o.ins["kind"] != "pass":
            info.append({"claim": o.label, "kind": o.ins["kind"], "needs": "none"})
            continue
        r = ph.realisers(Bs, o, rec["stations"])
        if r[False]:
            info.append({"claim": o.label, "kind": "pass", "needs": "ordinary", "e.g.": sorted(r[False])[:3]})
        elif r[True]:
            n_ltd += 1
            info.append({"claim": o.label, "kind": "pass", "needs": "limited_express", "e.g.": sorted(r[True])[:3],
                         "all": sorted(set(r[True]))})
        else:
            info.append({"claim": o.label, "kind": "pass", "needs": "impossible"})
            return False, info
    return n_ltd <= max_ltd_claims, info


# ============================================================================ independent self-check (plain DFS)
def pathdfs_exe():
    exe = os.path.join(WORK, "pathdfs_" + vt.sha(vt.PATHDFS_CPP))
    if not os.path.exists(exe):
        os.makedirs(WORK, exist_ok=True)
        src = exe + ".cpp"
        with open(src, "w") as f:
            f.write(vt.PATHDFS_CPP)
        r = subprocess.run(["g++", "-O2", "-std=c++17", "-o", exe + ".tmp", src], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(r.stderr)
        os.replace(exe + ".tmp", exe)
    return exe


def selfcheck(Bs, ctx, a_name, b_name, T, recs):
    """ALL simple paths A -> n of the graph without e (plain DFS), each + B, every compatible subset of the claimable
    options scored in Python -> must equal the search's (sequence, claim set) set with ridden >= T for the pair"""
    a, b = Bs.idx[a_name], Bs.idx[b_name]
    valid = [ctx.opts[i] for i in ctx.valid(a, b)]
    bmax = ctx.cq.max_ext(set(), [o.id for o in valid])
    exe = pathdfs_exe()
    brute, n_paths = set(), 0
    for e in Bs.inc[b]:
        u, v, w = Bs.edges[e]
        nb = u if v == b else v
        if nb == a:
            continue
        lines = [f"{x} {y} {z}" for k, (x, y, z) in enumerate(Bs.edges) if k != e]
        gf = os.path.join(WORK, f"sc_{h(e, len(lines))}.txt")
        with open(gf, "w") as f:
            f.write(f"{Bs.n} {len(lines)}\n" + "\n".join(lines) + "\n")
        r = subprocess.run([exe, gf, str(a), str(nb), str(T - w - bmax)], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"pathdfs failed ({r.returncode})")
        for line in r.stdout.splitlines():
            if line.startswith("COUNT"):
                n_paths += int(line.split()[1])
                continue
            xs = list(map(int, line.split()))
            names = [Bs.sids[x] for x in xs[1:]] + [b_name]
            L = sum(Bs.segkm[frozenset(p)] for p in zip(names, names[1:]))
            assert L == xs[0] + w
            nameset = set(names)
            cl = [o for o in valid if vt.usable_on(Bs, o, names, nameset, ctx.overlap)]

            def rec_(i, chosen, keys, iids, bon):
                if i == len(cl):
                    if L + bon >= T:
                        brute.add((tuple(names), frozenset(o.label for o in chosen)))
                    return
                rec_(i + 1, chosen, keys, iids, bon)
                o = cl[i]
                if o.iid not in iids and not (o.ekeys & keys):
                    rec_(i + 1, chosen + [o], keys | o.ekeys, iids | {o.iid}, bon + o.bonus)
            rec_(0, [], frozenset(), frozenset(), 0)
    mine = {(tuple(r["stations"]), frozenset(o.label for o in r["claims"])) for r in recs
            if r["a"] == a_name and r["b"] == b_name}
    return {"pair": [a_name, b_name], "threshold10": T, "simple_paths_enumerated": n_paths,
            "brute_entries": len(brute), "search_entries": len(mine), "equal": brute == mine,
            "only_brute": [[len(s), sorted(c)] for s, c in list(brute - mine)[:5]],
            "only_search": [[len(s), sorted(c)] for s, c in list(mine - brute)[:5]]}


# ============================================================================ timetable (conservative)
def sched_args(route_path, tb_require=None, ltdexp="no"):
    return SimpleNamespace(route=route_path, reverse=False, calendar="SaturdayHoliday", days=2, no_allnight=False,
                           allnight=S.DEF_ALLNIGHT, transfers=S.DEF_TRANSFERS, min_transfer_scale=1.0,
                           default_transfer=None, w_start="25:15", w_end="28:15", allow_ltdexp=False, ltdexp=ltdexp,
                           turnback="a" if tb_require else None, tb_overlap="ends", tb_rules=S.DEF_TB_RULES,
                           tb_require=",".join(tb_require) if tb_require else None, tb_disable=None)


def ltd_legs(it):
    return [f"{x['train']} {x['from']}→{x['to']} {x['dep']}" for x in it["legs"] if x.get("ltdexp")]


def night_fields(ne, use):
    """the output fields of the overnight-wait tie-break (as schedule.build_itinerary writes them)"""
    out = {"night_extra_use": use, "night_extra_mode": ne["mode"]}
    if ne["mode"] == "from":
        out["night_extra_from"] = S.fmt(ne["from"])
        out["night_extra_from_abs"] = ne["from"]
    return out


def joined_search(H, P, H2, P2, d, tau):
    """earliest arrival of the change-of-train plan (prefix A .. n leaving R[0] exactly at d, then the last ride
    n -> B) under ONE overnight rule (tau None = FULL, else schedule.search's threshold rule with tau): every label of
    the prefix at n (earliest arrival and earliest arrival >= thr, per arriving railway; these two dominate every
    other arrival at n for the continuation, as inside schedule.search) is continued by the last ride under the same
    rule.  -> (arrival, prefix result with best/besth = the label used, last-ride result) or None"""
    rt = H.route
    rp = S.search(H, P, d, full=True, latest_board=d, tau=tau)
    cands = set()
    for j in range(rt.npos):
        if rt.istgt[j] and rp["lab"][j]:
            for rl, v in rp["lab"][j].items():
                for t, h in ((v[0], v[1]), (v[2], v[3])):
                    if h >= 0:
                        cands.add((t, h, rl))
    got = None
    for t, h, rl in sorted(cands):          # ties: the earliest arrival at n first
        r2 = S.search(H2, P2, t, init=(0, t, rl), tau=tau)
        if r2["best"] is not None and (got is None or r2["best"] < got[0]):
            got = (r2["best"], dict(rp, best=t, besth=h), r2)
    return got


def joined_plan(H, P, H2, P2, d, a_full):
    """schedule.plan_search's tie-break (rule 5) on the joined change-of-train plan whose arrival (FULL rule) is a_full.
    -> None when no overnight-wait policy is in force or neither piece has a position at an extra station (the
    piecewise plan stands, mode 'none'); else (prefix result, last-ride result, {'mode', 'from'})"""
    if not P.extra or not (S.has_extra_position(H, P) or S.has_extra_position(H2, P2)):
        return None
    full = joined_search(H, P, H2, P2, d, None)
    if full is None or full[0] != a_full:     # the piecewise FULL arrival is exact (see joined_search)
        raise SystemExit(f"tadpole joined plan: FULL arrival {full and full[0]} != row arrival {a_full} (dep {d})")

    def at(tau):
        r = joined_search(H, P, H2, P2, d, tau)
        return r if r is not None and r[0] == a_full else None
    r = at(P.w_end)
    if r is not None:
        return r[1], r[2], {"mode": "strict-equal", "from": None}
    lo, hi = P.w_start + 1, P.w_end - 1
    got = at(lo) if lo <= hi else None
    if got is not None:
        while lo < hi:                       # invariant: tau = lo reaches a_full; every tau > hi does not
            mid = (lo + hi + 1) // 2
            r = at(mid)
            if r is not None:
                lo, got = mid, r
            else:
                hi = mid - 1
        return got[1], got[2], {"mode": "from", "from": lo}
    return full[1], full[2], {"mode": "full", "from": None}


def timetable(Bs, wit, ltdexp, tag, jobs):
    """prefix A .. n with the witness's turn-backs required, then n -> B by an ordinary change of train"""
    st = wit["stations"]
    prefix, last = st[:-1], st[-2:]
    os.makedirs(WORK, exist_ok=True)
    pf, lf = os.path.join(WORK, f"tt_{tag}_prefix.json"), os.path.join(WORK, f"tt_{tag}_last.json")
    with open(pf, "w") as f:
        json.dump({"id": f"tadpole_tb_{tag}_prefix", "a": prefix[0], "b": prefix[-1], "stations": prefix}, f,
                  ensure_ascii=False)
    with open(lf, "w") as f:
        json.dump({"id": f"tadpole_tb_{tag}_last", "a": last[0], "b": last[1], "stations": last}, f, ensure_ascii=False)
    req = [c["label"] for c in wit["turnbacks"]]
    H, P = S.setup(sched_args(pf, req, ltdexp))
    n_st, n_ok, pairs, _par = S.profile(H, P, S.pmin("04:00"), S.pmin("16:00"), jobs)
    H2, P2 = S.setup(sched_args(lf, None, "no"))
    rows = []
    for d, a_pre in pairs:
        it = S.plan_for(H, P, d)
        assert it["feasible"] and it["end"]["abs"] == a_pre
        assert round(it["ridden_km"] * 10) == wit["ridden10"] - Bs.segkm[frozenset(last)], (it["ridden_km"], wit)
        leg = it["legs"][-1]
        # the row's arrival (FULL rule): prefix earliest arrival at n, then the last ride (unchanged)
        res = S.search(H2, P2, a_pre, init=(0, a_pre, leg["railway"]))
        row = {"first_dep": S.fmt(d), "prefix_arr": S.fmt(a_pre)}
        if res["best"] is None:
            row.update({"prefix_last_train": leg["train"], "ltdexp_legs": ltd_legs(it), "final_arr": None})
            rows.append(row)
            continue
        jp = joined_plan(H, P, H2, P2, d, res["best"])
        if jp is None:                  # no overnight-wait policy in force / no extra station on the walk
            it_p, it2, t_n, ne = it, S.build_itinerary(H2, P2, res), a_pre, {"mode": "none", "from": None}
        else:
            rp, r2, ne = jp
            it_p, it2, t_n = S.build_itinerary(H, P, rp), S.build_itinerary(H2, P2, r2), rp["best"]
        l2 = it2["legs"][0]
        row.update({"prefix_last_train": it_p["legs"][-1]["train"], "ltdexp_legs": ltd_legs(it_p),
                    "final_arr": S.fmt(res["best"]), "final_arr_abs": res["best"],
                    "last_ride": f"{l2['train']} {l2['from']} {l2['dep']} → {l2['to']} {l2['arr']}",
                    "change_at": last[0], "wait_min": l2["dep_abs"] - t_n})
        if t_n != a_pre:                # the plan reaches n later than the earliest arrival there (tie-break)
            row["plan_arr_at_n"] = S.fmt(t_n)
        if P.extra:
            row.update(night_fields(ne, it_p["night_extra_use"] + it2["night_extra_use"]))
        rows.append(row)
    ok = [r for r in rows if r["final_arr"]]
    best = min(ok, key=lambda r: (r["final_arr_abs"], r["first_dep"])) if ok else None
    out = {"prefix": f"{prefix[0]} .. {prefix[-1]} ({len(prefix)} stations)", "last_ride": f"{last[0]} -> {last[1]}",
           "ltdexp": ltdexp, "tb_require": req, "first_departures_tried": n_st, "prefix_feasible": n_ok,
           "feasible_first_departures": [r["first_dep"][6:] for r in ok],
           "earliest_arrival": best["final_arr"] if best else None,
           "earliest_arrival_plan": best, "status": "feasible" if ok else "not shown feasible",
           "rows": rows}
    # stay-on-board reading (exact): the engine on the augmented walk prefix + [B'] (see the module docstring)
    Hw, Pw, bv, n_cl, matched = walk_engine(sched_args(None, req, ltdexp), prefix, last[1])
    if exc_key(matched) != exc_key((H.route.tb_info or {}).get("matched", [])):
        raise SystemExit(f"{tag}: the walk matches other excursions than the prefix route")
    ob, ob_arr = onboard(Hw, Pw, bv, last[1], last[0], jobs)
    ob["clone_records"] = n_cl
    for r in rows:
        d = S.pmin(r["first_dep"][6:])
        a = ob_arr.get(d)
        r["onboard_final_arr"] = S.fmt(a) if a is not None else None
        r["onboard_final_arr_abs"] = a
        if r["final_arr"] is not None:          # a change at n is one of the rides of the walk
            assert a is not None and a <= r["final_arr_abs"], (tag, r, a)
    assert set(out["feasible_first_departures"]) <= set(ob["feasible_first_departures"]), tag
    assert ob["first_departures_tried"] == n_st, (ob["first_departures_tried"], n_st)
    out["onboard"] = ob
    if not ok:
        out["diagnosis"] = diagnose(wit, prefix, jobs)
    return out


# ============================================================================ timetable: stay on board through n
VEND = "#end"          # suffix of the virtual twin B' of the final B (no station or record id contains '#')
CLONE = "#B"           # record id suffix of a clone: <id>#B<k>


CLONE_RE = re.compile(r"#B\d+")


def strip_clone(tid):
    """clone id -> record id; removes only the clone marker, so the day suffix of schedule ('@+1440') is kept:
    '<id>#B<k>@+1440' -> '<id>@+1440'"""
    return CLONE_RE.sub("", tid)


def augment(net, day_sets, prefix, b):
    """-> (net2, day_sets2, walk, bv, n_clones): the simple walk prefix + [B'] and its network / timetable (see the
    module docstring, 'Stay-on-board reading').  Registers the listed paths of x -> B' in schedule.HOP_VIA /
    HOP_VIA_RAILWAY (keys contain B', so no existing lookup changes)."""
    n = prefix[-1]
    bv = b + VEND
    assert b in net.adj[n], f"{n} - {b} is not a section"
    assert bv not in net.adj and n != b
    w = net.adj[n][b]
    segs = [(u, v, k) for u in net.adj for v, k in net.adj[u].items() if u < v] + [(n, bv, w)]
    net2 = S.Network(segs)
    elig = {}

    def eligible(x, railway):
        key = (x, S.hop_via_railway_key(x, b, railway))
        if key not in elig:
            vp = net.via(x, b, railway)
            if vp is not None:                    # listed real path: usable only if it ends with n, B
                ok = len(vp) >= 2 and vp[-2] == n
                if ok:
                    way = tuple(vp[:-1]) + (bv,)
                    rk = key[1]
                    if rk is not None:
                        S.HOP_VIA_RAILWAY[(rk, x, bv)] = way
                    else:
                        S.HOP_VIA[(x, bv)] = way
                    assert net2.via(x, bv, railway) == list(way), (x, b, railway)
            else:                                 # rule 1: some shortest path x -> B ends with n, B
                dx = net.dist_from(x)
                ok = b in dx and n in dx and dx[b] == dx[n] + w
            elig[key] = ok
        return elig[key]

    out, n_cl = [], 0
    for records, off, tag in day_sets:
        for r in records:
            assert "#" not in r["id"], r["id"]
        into = {}                                 # record id -> ids of records whose 'next' names it
        for r in records:
            for nx in r["next"]:
                into.setdefault(nx, set()).add(r["id"])
        clones = []
        for r in records:
            st = r["stops"]
            for k in range(1, len(st)):
                if st[k][0] != b or st[k - 1][0] == b or not eligible(st[k - 1][0], r["railway"]):
                    continue
                c = dict(r)
                c["id"] = f"{r['id']}{CLONE}{k}"
                c["stops"] = list(st[:k]) + [(bv, st[k][1], st[k][2])]
                c["next"] = []
                c["prev"] = sorted(set(r["prev"]) | into.get(r["id"], set()))
                clones.append(c)
        n_cl += len(clones)
        out.append((list(records) + clones, off, tag))
    return net2, out, list(prefix) + [bv], bv, n_cl


def walk_engine(args, prefix, b):
    """the engine (src/schedule.py, unchanged) set up exactly as schedule.setup(args) but on the augmented walk
    prefix + [B'] -> (H, P, bv, n_clones, matched excursions)"""
    net = S.load_network()
    recs = S.load_records(args.calendar)
    an, A, cancels = S.load_night(args.allnight, extra=S.night_extra_of(args))
    day_sets = S.day_sets_for(recs, args.days, an, cancels)
    net2, ds2, walk, bv, n_cl = augment(net, day_sets, prefix, b)
    rt = S.Route(walk, net2, "walk", False, tb=S.tb_config(args))
    H = S.Hops(rt, ds2, S.ltdexp_of(args))
    tr = S.load_transfers(args.transfers, args.min_transfer_scale, args.default_transfer)
    P = S.Params(tr, S.pmin(args.w_start), S.pmin(args.w_end), A)
    return H, P, bv, n_cl, (rt.tb_info or {}).get("matched", [])


def exc_key(matched):
    return sorted((m["iid"], m["junction"], tuple(m["section"]), m["required"], tuple(m["iids"])) for m in matched)


def onboard(H, P, bv, b, n, jobs):
    """earliest-arrival profile of the augmented walk + the earliest plan -> dict.  Plan legs: train_id = the first
    record the leg rides, as in schedule itineraries ('@+1440' = an open-data record of service day 1; a clone is
    mapped back to its record), from / to stations (B' shown as B), dep_abs / arr_abs in minutes since 12/31 00:00,
    turnback = the excursion iid(s) the leg rides and turnback_part (out / back / link)."""
    n_st, n_ok, pairs, _par = S.profile(H, P, S.pmin("04:00"), S.pmin("16:00"), jobs)
    arr = {d: a for d, a in pairs}
    out = {"first_departures_tried": n_st, "n_feasible": n_ok,
           "feasible_first_departures": [S.fmt(d)[6:] for d, _ in pairs],
           "window": [S.fmt(pairs[0][0]), S.fmt(pairs[-1][0])] if pairs else None,
           "earliest_arrival": None, "earliest_arrival_abs": None, "status": "feasible" if pairs else "not shown feasible"}
    if not pairs:
        return out, arr
    best_a = min(a for _, a in pairs)
    best_d = min(d for d, a in pairs if a == best_a)
    it = S.build_itinerary(H, P, S.plan_search(H, P, best_d, latest_board=best_d))   # tie-break (rule 5)
    assert it["feasible"] and it["end"]["abs"] == best_a
    legs = []
    for l in it["legs"]:
        to = b if l["to"] == bv else l["to"]
        legs.append({"train": l["train"], "train_id": strip_clone(l["train_id"]), "type": l["type"],
                     "railway": l["railway"], "from": l["from"], "dep": l["dep"], "dep_abs": l["dep_abs"], "to": to,
                     "arr": l["arr"], "arr_abs": l["arr_abs"], "km": l["km"], "turnback": l.get("tb"),
                     "turnback_part": l.get("tb_part"), "ltdexp": bool(l.get("ltdexp"))})
    last = legs[-1]
    out.update({"earliest_arrival": S.fmt(best_a), "earliest_arrival_abs": best_a,
                "earliest_plan": {"first_dep": S.fmt(best_d), "arr": S.fmt(best_a),
                                  "ridden_km": it["ridden_km"], "n_legs": len(legs),
                                  "through_last_junction": last["from"] != n,
                                  "last_leg": f"{last['train']} {last['from']} {last['dep']} → {last['to']} {last['arr']}",
                                  "legs": legs,
                                  **{k: it[k] for k in ("night_extra_mode", "night_extra_use", "night_extra_from",
                                                        "night_extra_from_abs") if k in it}}})
    return out, arr


def diagnose(wit, prefix, jobs):
    """for every 'pass' claim that needs a limited express: the earliest arrival at the boarding station x of the
    realising limited-express hops (prefix A .. x with the claims of kind 'any' before x required) vs the departures
    of those hops from x in the day sets"""
    out = []
    recs = S.load_records("SaturdayHoliday")
    night, _A, cancels = S.load_night(S.DEF_ALLNIGHT, extra=None)    # records only (no overnight rule here)
    sets = S.day_sets_for(recs, 2, night, cancels)
    for t in wit["turnbacks"]:
        ck = t.get("train_check") or {}
        if ck.get("needs") != "limited_express":
            continue
        hops = sorted({tuple(e.split(" ", 1)[1].split("->")) for e in ck.get("all", ck.get("e.g.", []))})
        for x, y in hops:
            if x not in prefix:
                continue
            k = prefix.index(x)
            req = [u["label"] for u in wit["turnbacks"] if u["train_check"]["needs"] == "none"
                   and u["junction"] in prefix[:k + 1]]
            pf = os.path.join(WORK, f"tt_diag_{h(tuple(prefix[:k + 1]))}.json")
            with open(pf, "w") as f:
                json.dump({"id": "diag", "a": prefix[0], "b": x, "stations": prefix[:k + 1]}, f, ensure_ascii=False)
            H, P = S.setup(sched_args(pf, req or None, "no"))
            _n, _k, pairs, _p = S.profile(H, P, S.pmin("04:00"), S.pmin("16:00"), jobs)
            deps = sorted({(st_[k2][2] + off, r["number"], r.get("name")) for rs, off, _t in sets for r in rs
                           if "LimitedExpress" in (r["type"] or "")
                           for st_ in [r["stops"]] for k2 in range(len(st_) - 1)
                           if st_[k2][0] == x and st_[k2 + 1][0] == y})
            out.append({"claim": t["label"], "hop": f"{x} -> {y}", "required_before": req,
                        "earliest_arrival_at_" + x: S.fmt(min(a for _, a in pairs)) if pairs else None,
                        "limited_express_departures": [f"{S.fmt(d)} {n} {nm or ''}".strip() for d, n, nm in deps]})
    return out


# ============================================================================ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--min-ridden", type=float, default=1056.0, help="first threshold (km)")
    ap.add_argument("--step", type=float, default=1.0, help="threshold decrement (km) until 2 values per reading")
    ap.add_argument("--floor", type=float, default=1040.0, help="give up below this threshold (km)")
    ap.add_argument("--timetable-only", action="store_true",
                    help="recompute only the timetable part from the witnesses of an existing out/variant_tadpole_tb.json")
    args = ap.parse_args()
    t0 = time.time()
    if args.timetable_only:
        result = json.load(open(OUTF, encoding="utf-8"))
        result["note"] = NOTE
        Bs = vt.Base()
        run_timetable(Bs, result, args)
        result["elapsed_timetable_only_s"] = round(time.time() - t0, 1)
        with open(OUTF, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
        print(f"wrote {os.path.relpath(OUTF, ROOT)} (timetable part only)")
        return
    Bs = vt.Base()
    rules, _raw, insts = vt.load_rules(Bs, os.path.join(ROOT, "data", "turnback_rules.json"))
    _tab, _meta, pass_apex = vt.pass_table(Bs, insts)
    cands, base, n_pairs_dir = base_values(Bs, args.threads)
    print(f"rules {rules['version']}; minimum fare {Bs.minf} yen: {sum(1 for r in Bs.pairs.values() if r[6] == Bs.minf)} "
          f"sold pairs, {len(cands)} (A, B, e) tadpole candidates; base values = pairs_tadpole.parquet for "
          f"{n_pairs_dir} ordered pairs", flush=True)
    ph = PassHops(Bs, insts)
    result = {"note": NOTE, "rules_version": rules["version"], "min_ticket": Bs.minf, "overlap": "ends",
              "definition": "src/variant_tadpole.py (A -> ... -> n -> B, e = (n, B) the last section; simple A -> n "
                            "without e; B of degree >= 3; max(simple, 6の字))",
              "readings": {}}
    for rd, spec in READINGS.items():
        ctx = Ctx(Bs, insts, pass_apex, spec["cfg"])
        T = round(args.min_ridden * 10)
        while True:
            recs, stats = search(Bs, ctx, base, T, args.threads)
            best = {}                        # station sequence -> (ridden, rec, info) realisable in this reading
            refuted = []
            for r in recs:
                ok, info = realisable(Bs, ph, r, spec["max_ltd_claims"])
                r["check"] = info
                if not ok:
                    refuted.append(r)
                    continue
                k = tuple(r["stations"])
                if k not in best or r["ridden10"] > best[k]["ridden10"]:
                    best[k] = r
            vals = sorted({r["ridden10"] for r in best.values()}, reverse=True)
            print(f"[{rd}: {spec['cfg']}] T = {T / 10:.1f}: {stats['triples_surviving_bound']} of {stats['of_triples']} "
                  f"(A,B,e) survive the bound, {stats['variant_evaluations']} variant evaluations, {len(recs)} "
                  f"(sequence, claim set) entries, {len(refuted)} refuted by the train-class check; realisable values "
                  f"{[v / 10 for v in vals[:4]]}", flush=True)
            if len(vals) >= 2 or T - round(args.step * 10) < round(args.floor * 10):
                break
            T -= round(args.step * 10)
        top = vals[0] if vals else None
        wits = sorted((r for r in best.values() if r["ridden10"] == top), key=lambda r: (r["a"], r["b"], r["last_from"]))
        nxt = vals[1] if len(vals) > 1 else None
        graph_vals = sorted({r["ridden10"] for r in recs}, reverse=True)
        sc = selfcheck(Bs, ctx, wits[0]["a"], wits[0]["b"], T, recs)
        print(f"  self-check {sc['pair']}: {sc['simple_paths_enumerated']} simple paths (all e), brute "
              f"{sc['brute_entries']} = search {sc['search_entries']}: {sc['equal']}", flush=True)
        assert sc["equal"], sc

        def wjson(r):
            first_b = r["stations"].index(r["b"])
            return {"ridden10": r["ridden10"], "route10": r["route10"], "a": r["a"], "b": r["b"],
                    "loop_station": r["b"] if r["loop"] else None, "loop_from_index": first_b if r["loop"] else None,
                    "last_section_from": r["last_from"], "n_stations": len(r["stations"]),
                    "turnbacks": [{"label": o.label, "iid": o.iid, "junction": Bs.sids[o.ins["junction"]],
                                   "apex": Bs.sids[o.apex], "km": o.bonus / 10, "overlap_level": lv,
                                   "section": [Bs.sids[x] for x in o.section], "train_check": ck}
                                  for o, lv, ck in zip(r["claims"], r["levels"], r["check"])],
                    "stations": r["stations"]}
        refuted_top = sorted({(r["ridden10"], tuple(o.label for o in r["claims"])) for r in refuted}, reverse=True)[:6]
        result["readings"][rd] = {
            "cfg": spec["cfg"], "ltdexp_for_timetable": spec["ltdexp"],
            "max_ltd_claims": spec["max_ltd_claims"], "threshold10": T, "search": stats,
            "value10": top, "n_sequences_at_value": len(wits),
            "next_value10": nxt, "n_sequences_at_next": sum(1 for r in best.values() if r["ridden10"] == nxt),
            "graph_values_before_train_check10": graph_vals[:6],
            "refuted_by_train_check": [{"ridden10": v, "claims": list(c)} for v, c in refuted_top],
            "witnesses": [wjson(r) for r in wits], "selfcheck": sc}
        print(f"  -> {rd}: {top / 10:.1f} km ({len(wits)} sequences), next {nxt / 10 if nxt else None} km; witness "
              f"{wits[0]['a']} -> {wits[0]['b']} (last section from {wits[0]['last_from']}), "
              f"{', '.join(o.label + f' +{o.bonus / 10:.1f}' for o in wits[0]['claims'])}", flush=True)
    run_timetable(Bs, result, args)
    result["elapsed_s"] = round(time.time() - t0, 1)
    with open(OUTF, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    print(f"wrote {os.path.relpath(OUTF, ROOT)} ({result['elapsed_s']} s)")


def run_timetable(Bs, result, args):
    # the overnight-wait policy of this tree (data/night_wait_extra.json) used by every timetable run below
    result["night_wait_extra"] = S.night_extra_of(sched_args(None))
    for rd, spec in READINGS.items():
        R = result["readings"][rd]
        R["timetable"] = []
        for k, w in enumerate(R["witnesses"]):
            wit = {"stations": w["stations"], "ridden10": w["ridden10"], "turnbacks": w["turnbacks"]}
            tt = timetable(Bs, wit, spec["ltdexp"], f"{rd}_{k}", args.threads)
            tt["witness"] = f"{w['a']} -> {w['b']} via {w['last_section_from']}"
            R["timetable"].append(tt)
            print(f"  timetable {rd} witness {k} ({tt['witness']}, ltdexp {spec['ltdexp']}): prefix feasible "
                  f"{tt['prefix_feasible']} of {tt['first_departures_tried']}; {tt['status']}: "
                  f"{len(tt['feasible_first_departures'])} first departures {tt['feasible_first_departures'][:3]}"
                  f"{'…' if len(tt['feasible_first_departures']) > 3 else ''}, earliest arrival {tt['earliest_arrival']}",
                  flush=True)
            ob = tt["onboard"]
            print(f"    stay on board allowed: {ob['status']}: {ob['n_feasible']} of {ob['first_departures_tried']} first "
                  f"departures, window {ob['window']}, earliest arrival {ob['earliest_arrival']}"
                  + (f" (last leg {ob['earliest_plan']['last_leg']})" if ob.get("earliest_plan") else "")
                  + f"; {ob['clone_records']} clone records", flush=True)
            for dg in tt.get("diagnosis", []):
                print(f"    diagnosis {dg['claim']} ({dg['hop']}): " + ", ".join(
                    f"{k2} {v}" for k2, v in dg.items() if k2.startswith("earliest")) +
                    f"; limited expresses {dg['hop']}: {dg['limited_express_departures']}", flush=True)


if __name__ == "__main__":
    main()
