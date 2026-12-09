"""Independent re-implementation of the turn-back (折り返し乗車の特例) scoring used by the verification of
src/variant_turnback.py v2 (rule table data/turnback_rules.json version 2026-12-08-v3, 12 configurations).
Written from scratch from the rule file ("note", "policy") and the task text; it does NOT import anything from src/.
Station graph = tests/verify/common.Graph (tokyo_segments.parquet).

The verifier's reading
  * a route R is a list of station names (simple path); R[0], R[-1] are its termini.
  * an instance MATCHES R iff its core pattern (pattern without '^'/'$') is a contiguous run of R read in one of the
    two riding directions and, in that direction, '^' => the run starts at the first station, '$' => the run ends at
    the last station (so an anchored pattern end is a terminus of R; an un-anchored end may be one too).
  * options of an instance = apexes: the far end of the section (turn_at 'end') or any station after the junction
    (turn_at 'any'); kind 'pass': only apexes that the static passing-train table allows for the ltd setting.
    bonus10 = 2 * length(junction..apex) + 2 * length(pre_section).
  * excursion stations of an option = section[1..apex] + pre_section[1:]; excursion segments likewise.
    overlap level on R: 3 = an excursion station is R[0] or R[-1]; else 2 = an excursion segment is a segment of R;
    else 1 = an excursion station is on R; else 0.
    overlap 'forbid' needs level 0, 'ends' level <= 2, 'allow' anything.
  * a claim set = options of pairwise different instances that all match R, are allowed by the overlap mode and
    describe pairwise different physical excursions; an excursion is identified by (junction, first section station)
    (and (pre_junction, first pre_section station) for the compound rule).  ridden10 = len(R) + sum of the bonuses.
  * cfg = '<a|grey>-<forbid|ends|allow>-<noltd|ltd>'.
"""
import heapq
import json

MODES = ("a", "grey")
OVERLAPS = ("forbid", "ends", "allow")
LTDS = ("noltd", "ltd")
CFGS = [f"{m}-{o}-{l}" for m in MODES for o in OVERLAPS for l in LTDS]
MAXLEVEL = {"forbid": 0, "ends": 2, "allow": 3}


class Opt:
    __slots__ = ("inst", "m", "apex", "bonus", "off", "edges", "label", "xkey")

    def __repr__(self):
        return f"<{self.label}+{self.bonus}>"


class Inst:
    __slots__ = ("iid", "rule", "kind", "grade", "a0", "a1", "core", "junction", "section", "pre", "turn_at", "opts",
                 "keys", "pattern")

    def __repr__(self):
        return f"<{self.iid}>"


def seqlen(g, names):
    return sum(g.km10(g.idx[u], g.idx[v]) for u, v in zip(names, names[1:]))


def load_rules(path, g):
    """-> (raw json dict, [Inst]).  Names are kept as names; g (common.Graph) supplies segment lengths."""
    d = json.load(open(path, encoding="utf-8"))
    out = []
    for r in d["rules"]:
        for x in r["instances"]:
            I = Inst()
            I.iid, I.rule, I.kind, I.grade = x["iid"], r["id"], r["kind"], r["grade"]
            pat = list(x["pattern"])
            I.pattern = pat
            I.a0 = pat[0] == "^"
            I.a1 = pat[-1] == "$"
            I.core = pat[(1 if I.a0 else 0):(len(pat) - 1 if I.a1 else len(pat))]
            assert "^" not in I.core and "$" not in I.core and len(I.core) >= 2, I.iid
            assert len(set(I.core)) == len(I.core), I.iid
            I.junction = x["junction"]
            I.section = list(x["section"])
            I.pre = list(x.get("pre_section", []))
            I.turn_at = x["turn_at"]
            assert I.turn_at in ("end", "any") and I.kind in ("any", "pass") and I.grade in ("a", "grey"), I.iid
            assert I.section[0] == I.junction and I.junction in I.core and len(I.section) >= 2, I.iid
            assert len(set(I.section)) == len(I.section) and not (set(I.section[1:]) & set(I.core)), I.iid
            if I.pre:
                assert I.pre[0] == x["pre_junction"] and I.pre[0] in I.core and len(I.pre) >= 2, I.iid
                assert not (set(I.pre[1:]) & set(I.core)) and len(set(I.pre)) == len(I.pre), I.iid
            for seq in (I.core, I.section, I.pre):
                for s in seq:
                    assert s in g.idx, (I.iid, "unknown station", s)
                for u, v in zip(seq, seq[1:]):
                    assert (min(g.idx[u], g.idx[v]), max(g.idx[u], g.idx[v])) in g.w, (I.iid, "not a segment", u, v)
            I.keys = frozenset([(I.junction, I.section[1])] + ([(I.pre[0], I.pre[1])] if I.pre else []))
            pre10 = 2 * seqlen(g, I.pre) if I.pre else 0
            pre_edges = [frozenset(e) for e in zip(I.pre, I.pre[1:])]
            ks = [len(I.section) - 1] if I.turn_at == "end" else list(range(1, len(I.section)))
            I.opts = []
            for k in ks:
                o = Opt()
                o.inst, o.m, o.apex = I, k, I.section[k]
                o.bonus = 2 * seqlen(g, I.section[:k + 1]) + pre10
                o.off = frozenset(I.section[1:k + 1]) | frozenset(I.pre[1:])
                o.edges = [frozenset(e) for e in zip(I.section[:k + 1], I.section[1:k + 1])] + pre_edges
                o.label = f"{I.iid}@{o.apex}"
                o.xkey = (I.junction, tuple(I.section[:k + 1]), tuple(I.pre))
                I.opts.append(o)
            assert [o.bonus for o in I.opts] == sorted(o.bonus for o in I.opts)
            out.append(I)
    assert len({i.iid for i in out}) == len(out)
    return d, out


def matches(I, route, pos=None):
    """does instance I match the route (list of names)?  pos = optional {name: index} of the route."""
    if pos is None:
        pos = {s: i for i, s in enumerate(route)}
    n, L = len(I.core), len(route)
    p = pos.get(I.core[0])
    if p is None:
        return False
    q = pos.get(I.core[1])
    if q is None or abs(q - p) != 1:
        return False
    d = q - p
    for t in range(2, n):
        if pos.get(I.core[t]) != p + t * d:
            return False
    e = p + (n - 1) * d
    # riding direction d=+1: the route is read first->last; d=-1: last->first
    first, last = (0, L - 1) if d == 1 else (L - 1, 0)
    if I.a0 and p != first:
        return False
    if I.a1 and e != last:
        return False
    return True


def overlap_level(o, route, pos=None):
    if pos is None:
        pos = {s: i for i, s in enumerate(route)}
    if route[0] in o.off or route[-1] in o.off:
        return 3
    for e in o.edges:
        u, v = tuple(e)
        if u in pos and v in pos and abs(pos[u] - pos[v]) == 1:
            return 2
    if any(s in pos for s in o.off):
        return 1
    return 0


def cfg_parts(cfg):
    m, o, l = cfg.split("-")
    assert m in MODES and o in OVERLAPS and l in LTDS, cfg
    return m, o, l


def cfg_options(insts, cfg, pass_apex):
    """every option of the cfg (before looking at a route).  pass_apex[iid][ltd] = set of claimable apex names."""
    m, o, l = cfg_parts(cfg)
    out = []
    for I in insts:
        if I.grade == "grey" and m == "a":
            continue
        for op in I.opts:
            if I.kind == "pass" and op.apex not in pass_apex[I.iid][l]:
                continue
            out.append(op)
    return out


def usable(insts, route, cfg, pass_apex, pos=None):
    """-> [(Opt, level)] every option of the cfg claimable on the route."""
    m, o, l = cfg_parts(cfg)
    if pos is None:
        pos = {s: i for i, s in enumerate(route)}
    out = []
    for I in insts:
        if (I.grade == "grey" and m == "a") or I.core[0] not in pos or not matches(I, route, pos):
            continue
        for op in I.opts:
            if I.kind == "pass" and op.apex not in pass_apex[I.iid][l]:
                continue
            lv = overlap_level(op, route, pos)
            if lv <= MAXLEVEL[o]:
                out.append((op, lv))
    return out


def claim_sets(us, need=0):
    """all claim sets (lists of (Opt, level)) from the usable options `us` with total bonus >= need (incl. the empty
    set when need <= 0): pairwise different instances and different physical excursions."""
    out = []
    n = len(us)
    suffix = [0] * (n + 1)
    for i in range(n - 1, -1, -1):
        suffix[i] = suffix[i + 1] + us[i][0].bonus

    def rec(i, chosen, keys, iids, bon):
        if bon + suffix[i] < need:
            return
        if i == n:
            out.append(list(chosen))
            return
        rec(i + 1, chosen, keys, iids, bon)
        op = us[i][0]
        if op.inst.iid not in iids and not (op.inst.keys & keys):
            chosen.append(us[i])
            rec(i + 1, chosen, keys | op.inst.keys, iids | {op.inst.iid}, bon + op.bonus)
            chosen.pop()
    rec(0, [], frozenset(), frozenset(), 0)
    return out


def best_claims(us):
    """max total bonus of a claim set and one maximising set."""
    best = [0, []]
    byi = {}
    for op, lv in us:                               # per instance only the largest usable apex can be optimal
        cur = byi.get(op.inst.iid)
        if cur is None or op.bonus > cur[0].bonus:
            byi[op.inst.iid] = (op, lv)
    cand = sorted(byi.values(), key=lambda t: -t[0].bonus)

    def rec(i, chosen, keys, bon):
        if bon > best[0]:
            best[0], best[1] = bon, list(chosen)
        if i == len(cand) or bon + sum(c[0].bonus for c in cand[i:]) <= best[0]:
            return
        op = cand[i][0]
        if not (op.inst.keys & keys):
            chosen.append(cand[i])
            rec(i + 1, chosen, keys | op.inst.keys, bon + op.bonus)
            chosen.pop()
        rec(i + 1, chosen, keys, bon)
    rec(0, [], frozenset(), 0)
    return best[0], best[1]


def score_route(insts, route, cfg, pass_apex, pos=None):
    us = usable(insts, route, cfg, pass_apex, pos)
    b, S = best_claims(us)
    return {"bonus": b, "claims": S, "usable": us}


# ------------------------------------------------------------------ own upper bound on the total bonus
def _consistent(insts_sel):
    """necessary condition for a set of instances to match ONE simple path together: the union of their pattern
    segments is a set of vertex-disjoint paths, every anchored station has degree 1 in it, at most two distinct
    anchored stations, and an instance anchored at both ends is the whole route (every other core lies inside it)."""
    deg, par = {}, {}

    def find(x):
        while par.setdefault(x, x) != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    edges = set()
    for I in insts_sel:
        for u, v in zip(I.core, I.core[1:]):
            edges.add(frozenset((u, v)))
    for e in edges:
        u, v = tuple(e)
        deg[u] = deg.get(u, 0) + 1
        deg[v] = deg.get(v, 0) + 1
        ru, rv = find(u), find(v)
        if ru == rv:
            return False
        par[ru] = rv
    if any(x > 2 for x in deg.values()):
        return False
    anch = set()
    for I in insts_sel:
        if I.a0:
            anch.add(I.core[0])
        if I.a1:
            anch.add(I.core[-1])
    if len(anch) > 2 or any(deg[a] != 1 for a in anch):
        return False
    for I in insts_sel:
        if I.a0 and I.a1:
            whole = set(I.core)
            if any(not set(J.core) <= whole for J in insts_sel):
                return False
    return True


def bmax(insts, cfg, pass_apex, ends=None):
    """upper bound on the total bonus of any route (of a route between the two stations `ends` if given).
    Exhaustive search over sets of options that satisfy only NECESSARY co-occurrence conditions."""
    m, overlap, l = cfg_parts(cfg)
    byi = {}
    for op in cfg_options(insts, cfg, pass_apex):
        I = op.inst
        if ends is not None:
            anc = ({I.core[0]} if I.a0 else set()) | ({I.core[-1]} if I.a1 else set())
            if not anc <= set(ends):
                continue
            if set(I.core[1:-1]) & set(ends):
                continue            # a route terminus cannot be an interior pattern station
            if overlap in ("forbid", "ends") and (op.off & set(ends)):
                continue
        byi.setdefault(I.iid, []).append(op)
    cand = []
    for iid, ops in byi.items():
        ops.sort(key=lambda o: o.bonus)
        cand.append((ops[0].inst, ops if overlap == "forbid" else ops[-1:]))
    cand.sort(key=lambda c: -c[1][-1].bonus)
    suffix = [0] * (len(cand) + 1)
    for i in range(len(cand) - 1, -1, -1):
        suffix[i] = suffix[i + 1] + cand[i][1][-1].bonus
    best = [0, []]

    def rec(i, chosen, tot):
        if tot > best[0]:
            best[0], best[1] = tot, [o.label for o in chosen]
        if i == len(cand) or tot + suffix[i] <= best[0]:
            return
        I, opts = cand[i]
        for o in reversed(opts):
            ok = not any(J.inst.keys & I.keys for J in chosen)
            if ok and overlap == "forbid":
                for oj in chosen:
                    if (o.off & set(oj.inst.core)) or (oj.off & set(I.core)):
                        ok = False
                        break
            if ok and not _consistent([J.inst for J in chosen] + [I]):
                ok = False
            if ok:
                rec(i + 1, chosen + [o], tot + o.bonus)
        rec(i + 1, chosen, tot)
    rec(0, [], 0)
    return best[0], best[1]


# ------------------------------------------------------------------ passing-train table (own derivation)
def shortest_tree(g, src):
    """Dijkstra from src: dist list and, per node, the list of predecessors on shortest paths."""
    INF = float("inf")
    dist = [INF] * g.n
    preds = [[] for _ in range(g.n)]
    dist[src] = 0
    h = [(0, src)]
    while h:
        d, x = heapq.heappop(h)
        if d > dist[x]:
            continue
        for y, e, *_ in g.adj[x]:
            nd = d + e
            if nd < dist[y]:
                dist[y] = nd
                preds[y] = [x]
                heapq.heappush(h, (nd, y))
            elif nd == dist[y] and x not in preds[y]:
                preds[y].append(x)
    return dist, preds


def all_shortest_paths(g, trees, x, y, cap=8):
    """every shortest station path x..y (index lists), at most `cap`."""
    if x not in trees:
        trees[x] = shortest_tree(g, x)
    dist, preds = trees[x]
    if dist[y] == float("inf"):
        return []
    out = []

    def rec(cur, acc):                  # acc = station list cur..y
        if len(out) >= cap:
            return
        if cur == x:
            out.append(acc)
            return
        for p in preds[cur]:
            rec(p, [p] + acc)
    rec(y, [y])
    return out


def is_ltd(typ):
    return "LimitedExpress" in (typ or "")


def load_hops(sql, pq_dir, night_path, calendar="SaturdayHoliday"):
    """own reading of the timetable: consecutive stops x -> y of one train record.
    -> hops {(x, y): [non-ltd count, ltd count]}, examples {(x, y, cls): 'railway number'}, stops_at {station: n},
       meta.  Regular records: tt_trains/tt_stops of the calendar; night records: 'trains' + 'replacements' of the
       night file (cancellations are NOT applied: a static table asks whether such a train exists at all)."""
    hops, ex, stops_at = {}, {}, {}
    meta = {"regular_records": 0, "night_records": 0, "null_sid": 0}
    rows = sql(f"""select s.train_id, s.seq, s.sid, t.type, t.railway, t.number from '{pq_dir}/tt_stops.parquet' s
                   join '{pq_dir}/tt_trains.parquet' t on s.train_id = t.train_id
                   where t.calendar = '{calendar}' order by s.train_id, s.seq""")
    recs = []
    cur_id, cur = None, None
    for tid, seq, sid, typ, rw, num in rows:
        if tid != cur_id:
            cur_id = tid
            cur = [typ, rw, num, []]
            recs.append(cur)
            meta["regular_records"] += 1
        cur[3].append(sid)
    nd = json.load(open(night_path, encoding="utf-8"))
    for t in list(nd.get("trains", [])) + list(nd.get("replacements", [])):
        recs.append([t.get("type", "JR-East.Local"), t["railway"], t.get("number", ""), [s["sid"] for s in t["stops"]]])
        meta["night_records"] += 1
    for typ, rw, num, st in recs:
        c = 1 if is_ltd(typ) else 0
        for s in st:
            if s is None:
                meta["null_sid"] += 1
            else:
                stops_at[s] = stops_at.get(s, 0) + 1
        for x, y in zip(st, st[1:]):
            if x is None or y is None or x == y:
                continue
            hops.setdefault((x, y), [0, 0])[c] += 1
            ex.setdefault((x, y, c), f"{rw.split('.')[-1]} {num}")
    meta["distinct_hops"] = len(hops)
    return hops, ex, stops_at, meta


def pass_table(g, insts, hops, real_path_override=None):
    """own static table of the 'pass' instances.  A hop x -> y ENTERS the section of an instance (junction J, section
    J, z1..zk, pattern [.., u, J, v, ..]) if y = z_m (m >= 1), x is neither J nor a section station, and the path the
    train really takes ends with  s, J, z1..z_m  for a pattern neighbour s of J (s = u or v); it LEAVES the section
    if the reversed statement holds for y -> x.  Real path = real_path_override[(x, y)] if given, else the shortest
    path of the station graph; the hop is counted 'sure' if EVERY shortest path qualifies, 'any' if at least one does.
    Apex z_m is claimable if an entering hop ends at z_m' <= ... and z_m can be reached from there by hops inside the
    section (outwards), or a leaving hop starts at z_m' and z_m' can be reached from z_m by hops inside the section
    (towards the junction).
    -> {iid: dict(counts {(cls, side, dir): n}, detail [(x, y, cls, side, dir, n, sure)], apex {'noltd': [..],
        'ltd': [..]})}"""
    real_path_override = real_path_override or {}
    trees = {}
    out = {}
    for I in insts:
        if I.kind != "pass":
            continue
        J, sec = I.junction, I.section
        ji = I.core.index(J)
        sides = [I.core[ji - 1], I.core[ji + 1]] if 0 < ji < len(I.core) - 1 else []
        zi = {s: m for m, s in enumerate(sec) if m}
        counts, detail = {}, []
        ent = {0: set(), 1: set()}      # cls -> section indices reached by an entering hop
        lea = {0: set(), 1: set()}
        fwd = {0: set(), 1: set()}
        bwd = {0: set(), 1: set()}
        for (x, y), cl in hops.items():
            if x not in g.idx or y not in g.idx:
                continue
            if x in zi and y in zi:                         # hop inside the section
                ps = all_shortest_paths(g, trees, g.idx[x], g.idx[y])
                lo, hi = sorted((zi[x], zi[y]))
                if any([g.names[s] for s in p] in (sec[lo:hi + 1], sec[lo:hi + 1][::-1]) for p in ps):
                    for c in (0, 1):
                        if cl[c]:
                            (fwd if zi[x] < zi[y] else bwd)[c].add((zi[x], zi[y]))
                continue
            for d, zend, far in (("in", y, x), ("out", x, y)):
                m = zi.get(zend)
                if m is None or far == J or far in zi:
                    continue
                if (x, y) in real_path_override:
                    ps = [[g.idx[s] for s in real_path_override[(x, y)]]]
                else:
                    ps = all_shortest_paths(g, trees, g.idx[x], g.idx[y])
                for s in sides:
                    tail = [s, J] + sec[1:m + 1]
                    want = tail if d == "in" else tail[::-1]
                    hit = [([g.names[t] for t in p][-len(want):] == want) if d == "in"
                           else ([g.names[t] for t in p][:len(want)] == want) for p in ps]
                    if not any(hit):
                        continue
                    for c in (0, 1):
                        if cl[c]:
                            counts[(c, s, d)] = counts.get((c, s, d), 0) + cl[c]
                            detail.append((x, y, c, s, d, cl[c], all(hit)))
                            (ent if d == "in" else lea)[c].add(m)
        apex = {}
        for name, classes in (("noltd", (0,)), ("ltd", (0, 1))):
            F = set().union(*(fwd[c] for c in classes))
            Bk = set().union(*(bwd[c] for c in classes))
            reach = set().union(*(ent[c] for c in classes))
            ch = True
            while ch:
                ch = False
                for a, b in F:
                    if a in reach and b not in reach:
                        reach.add(b)
                        ch = True
            back = set().union(*(lea[c] for c in classes))
            ch = True
            while ch:
                ch = False
                for a, b in Bk:                             # hop a -> b towards the junction (a > b)
                    if b in back and a not in back:
                        back.add(a)
                        ch = True
            apex[name] = [sec[m] for m in range(1, len(sec)) if m in reach or m in back]
        out[I.iid] = {"junction": J, "sides": sides, "counts": counts, "detail": sorted(detail), "apex": apex}
    return out


# ------------------------------------------------------------------ rule table for tests/verify/brute_tb.cpp
REAL_PATH_OVERRIDE_WAYPOINTS = {
    # 成田エクスプレス 渋谷 -> 東京 runs 山手貨物線 -> 品川 -> 総武快速線(地下), NOT the 中央線 through 代々木 / 神田 (the
    # shortest path of the fare graph); verifier's own knowledge of the network, the only hop of this kind that touches
    # a 'pass' junction (found by listing every hop that the pure shortest-path reading counts)
    ("渋谷", "東京"): ("渋谷", "品川", "東京"),
    ("東京", "渋谷"): ("東京", "品川", "渋谷"),
}


def real_path_overrides(g):
    trees = {}
    out = {}
    for k, way in REAL_PATH_OVERRIDE_WAYPOINTS.items():
        path = [way[0]]
        for a, b in zip(way, way[1:]):
            ps = all_shortest_paths(g, trees, g.idx[a], g.idx[b])
            assert len(ps) == 1, ("override leg not unique", a, b)
            path += [g.names[s] for s in ps[0]][1:]
        out[k] = path
    return out


def write_rules_table(path, g, insts, pass_apex, force_any=False):
    """rule table for brute_tb: per instance its options with an 'ltd only' flag; instances without any option in
    any cfg are left out.  force_any=True: WHAT-IF table in which every station of every section may be the apex
    (the scheduler's 'cut' semantics), used for an informational comparison only."""
    keyid = {}
    lines = []
    n = 0
    for I in insts:
        opts = []
        if force_any and I.turn_at == "end":
            pre10 = 2 * seqlen(g, I.pre) if I.pre else 0
            cand = [(I.section[k], 2 * seqlen(g, I.section[:k + 1]) + pre10, frozenset(I.section[1:k + 1]) | frozenset(I.pre[1:]))
                    for k in range(1, len(I.section))]
        else:
            cand = [(o.apex, o.bonus, o.off) for o in I.opts]
        for apex, bonus, off in cand:
            if I.kind == "pass":
                # a shorter apex of a pass section is claimable iff the full table says so (force_any keeps the flags
                # of the far end for nearer stations only if they are claimable themselves)
                if apex in pass_apex[I.iid]["noltd"]:
                    lo = 0
                elif apex in pass_apex[I.iid]["ltd"]:
                    lo = 1
                else:
                    continue
            else:
                lo = 0
            opts.append((bonus, lo, sorted(g.idx[s] for s in off)))
        if not opts:
            continue
        keys = [keyid.setdefault(k, len(keyid)) for k in sorted(I.keys)]
        n += 1
        lines.append(f"{I.iid} {0 if I.grade == 'a' else 1} {int(I.a0)} {int(I.a1)} {len(I.core)} "
                     + " ".join(str(g.idx[s]) for s in I.core) + f" {len(keys)} " + " ".join(map(str, keys)) + f" {len(opts)}")
        for bonus, lo, off in opts:
            lines.append(f"{bonus} {lo} {len(off)} " + " ".join(map(str, off)))
    with open(path, "w") as f:
        f.write(f"{n}\n" + "\n".join(lines) + "\n")
    return keyid
