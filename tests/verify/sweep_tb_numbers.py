#!/usr/bin/env python3
"""Verifier (independent of src/sweep_turnback.py): recompute every count of out/turnback_summary.md /
out/turnback.json from the parquet tables with own DuckDB queries, and check the internal consistency of
data/parquet/feasibility_tb.parquet.

Run from the project root:  .venv/bin/python -I tests/verify/sweep_tb_numbers.py [--out FILE.json]
Nothing of src/sweep_turnback.py or src/sweep.py is imported.
"""
import argparse, json, os, re, sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PQ = os.path.join(ROOT, 'data/parquet')
CFGS = ['a-forbid-no', 'a-ends-no', 'a-allow-no', 'grey-ends-no', 'a-ends-tb', 'a-allow-tb', 'grey-allow-tb']
ALLC = ['off'] + CFGS
LADDER_CFGS = ['off', 'a-forbid-no', 'a-ends-no', 'a-allow-no', 'grey-ends-no', 'a-ends-tb']
HEAD = 'a-ends-no'
MIDNIGHT = 2880
OK, BAD = [], []


def check(name, cond, detail=''):
    (OK if cond else BAD).append((name, detail))
    print(('  ok   ' if cond else '  FAIL ') + name + (f'  [{detail}]' if detail and not cond else ''))
    return cond


def fmt(m):
    if m is None:
        return None
    d, r = divmod(m, 1440)
    return f"{'12/31' if d == 0 else '01/0%d' % d} {r // 60:02d}:{r % 60:02d}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=os.path.join(ROOT, 'tests/verify/work/tbs3/numbers.json'))
    # 2026-12-10 (c_numbers): the same checks on another state, e.g. the snapshot before the source fixes
    ap.add_argument('--pq', default=PQ, help='parquet dir (default data/parquet)')
    ap.add_argument('--outdir', default=os.path.join(ROOT, 'out'), help="dir that stands for 'out/' (json, md, route files)")
    args = ap.parse_args()
    pq = args.pq
    od = args.outdir

    def opath(p):                                   # route_file 'out/...' -> file in --outdir
        return os.path.join(od, p[4:]) if p.startswith('out/') else os.path.join(ROOT, p)
    import duckdb
    c = duckdb.connect()
    c.execute(f"create view off as select * from '{pq}/feasibility.parquet'")
    c.execute(f"create view tb as select * from '{pq}/feasibility_tb.parquet'")
    c.execute(f"create view mt as select * from '{pq}/tb_matches.parquet'")
    J = json.load(open(os.path.join(od, 'turnback.json'), encoding='utf-8'))
    MD = open(os.path.join(od, 'turnback_summary.md'), encoding='utf-8').read()
    res = {}

    # ------------------------------------------------------------------ table integrity
    print('== table integrity')
    n_off, = c.execute('select count(*) from off').fetchone()
    n_tb, = c.execute('select count(*) from tb').fetchone()
    # 2026-12-10: row counts are no longer pinned (2940 before the fixes); reported in numbers.json
    n_routes, = c.execute('select count(distinct route_id) from off').fetchone()
    check(f'feasibility.parquet has 2 rows per route ({n_off} = 2 x {n_routes})', n_off == 2 * n_routes, n_off)
    check(f'feasibility_tb.parquet has {n_off} x 7 rows', n_tb == n_off * 7, n_tb)
    res['rows'] = {'off': n_off, 'tb': n_tb, 'routes': n_routes}
    check('one tb row per (route, direction, cfg)',
          c.execute('select count(*) from (select route_id, direction, cfg from tb group by all having count(*) > 1)').fetchone()[0] == 0)
    check('tb cfg set', sorted(x[0] for x in c.execute('select distinct cfg from tb').fetchall()) == sorted(CFGS))
    # base columns copied unchanged from the off table
    base = ['group', 'a', 'b', 'total10', 'fare_ticket', 'levels', 'route_file', 'n_stations', 'covered', 'uncovered']
    cond = ' or '.join(f't."{k}" is distinct from o."{k}"' for k in base)
    n, = c.execute(f'select count(*) from tb t join off o using (route_id, direction) where {cond}').fetchone()
    check('base columns of every tb row equal the off row', n == 0, n)
    n, = c.execute('select count(*) from tb t join off o using (route_id, direction) where t.off_feasible is distinct from o.feasible').fetchone()
    check('off_feasible equals feasibility.parquet.feasible', n == 0, n)
    n, = c.execute("select count(*) from tb where (mode || '-' || overlap || '-' || ltdexp) <> cfg").fetchone()
    check('cfg = mode-overlap-ltdexp', n == 0, n)
    n, = c.execute('select count(*) from tb where error is not null').fetchone()
    check('no error rows', n == 0, n)
    # kinds are exclusive and complete
    kinds = c.execute("""select cfg,
        sum(case when not covered then 1 else 0 end) unc,
        sum(case when covered and copied then 1 else 0 end) cop,
        sum(case when covered and skipped_monotone then 1 else 0 end) skp,
        sum(case when covered and not copied and not skipped_monotone and eval_key is not null then 1 else 0 end) run,
        sum(case when covered and not copied and not skipped_monotone and eval_key is null then 1 else 0 end) other,
        sum(case when copied and skipped_monotone then 1 else 0 end) both_
        from tb group by 1""").fetchall()
    rk = {r[0]: {'run': r[4], 'copied': r[2], 'skipped_monotone': r[3], 'uncovered': r[1]} for r in kinds}
    check('row kinds are exclusive and complete', all(r[5] == 0 and r[6] == 0 for r in kinds))
    check('row_kinds == JSON counts.row_kinds', rk == J['counts']['row_kinds'], rk)
    res['row_kinds'] = rk
    # uncovered rows: feasible NULL
    n, = c.execute('select count(*) from tb where not covered and feasible is not null').fetchone()
    check('uncovered rows have feasible NULL', n == 0, n)
    # copied rows: n_matched = 0 and all statistics equal the off row
    n, = c.execute('select count(*) from tb where copied and n_matched <> 0').fetchone()
    check('copied rows have no matched excursion', n == 0, n)
    n, = c.execute('select count(*) from tb where covered and not copied and n_matched = 0').fetchone()
    check('covered rows without a matched excursion are all copied', n == 0, n)
    stat = ['feasible', 'n_departures_tried', 'n_feasible_departures', 'earliest_dep', 'latest_dep', 'earliest_arr',
            'latest_arr', 'rep_dep', 'rep_arr', 'overnight_where', 'n_transfers', 'explain_furthest']
    cond = ' or '.join(f't.{k} is distinct from o.{k}' for k in stat)
    n, = c.execute(f'select count(*) from tb t join off o using (route_id, direction) where t.copied and ({cond})').fetchone()
    check('copied rows carry the off statistics', n == 0, n)
    n, = c.execute("select count(*) from tb where copied and feasible and (rep_ridden10 <> total10 or len(rep_turnbacks) <> 0 or max_overlap_level <> 0)").fetchone()
    check('copied feasible rows: ridden = route km, no turn-back', n == 0, n)
    # skipped rows: only off-feasible, feasible = true, no statistics
    n, = c.execute('select count(*) from tb where skipped_monotone and (not off_feasible or not feasible or rep_dep is not null or cfg = ?)', [HEAD]).fetchone()
    check('skipped rows: off-feasible, set feasible, no stats, never in the headline cfg', n == 0, n)
    # matched_iids equals tb_matches
    n, = c.execute("""with m as (select route_id, direction, mode, overlap, list(iid order by iid) ids from mt
                                 where status = 'matched' group by all)
        select count(*) from tb t left join m using (route_id, direction, mode, overlap)
        where t.covered and list_sort(t.matched_iids) is distinct from coalesce(m.ids, [])""").fetchone()
    check('matched_iids of every covered row equals tb_matches.parquet', n == 0, n)
    n, = c.execute('select count(*) from tb where covered and n_matched <> len(matched_iids)').fetchone()
    check('n_matched = len(matched_iids)', n == 0, n)
    # run rows: representative plan fields
    n, = c.execute("""select count(*) from tb where eval_key is not null and not skipped_monotone and feasible and
        (rep_arr <> earliest_arr or rep_dep < earliest_dep or rep_dep > latest_dep or rep_dep < 240 or latest_dep > 960
         or earliest_dep < 240 or arrives_after_midnight is distinct from (earliest_arr > 2880)
         or len(rep_turnbacks) <> len(rep_turnback_levels))""").fetchone()
    check('run rows: rep_arr = earliest_arr, departures inside 04:00-16:00, after-midnight flag', n == 0, n)
    # overlap cap of the representative plan
    cap = {'forbid': 0, 'ends': 2, 'allow': 3}
    bad = c.execute("""select cfg, route_id, direction, max_overlap_level from tb where feasible and max_overlap_level >
        (case overlap when 'forbid' then 0 when 'ends' then 2 else 3 end)""").fetchall()
    check('max_overlap_level of every representative plan <= cap of its cfg', not bad, bad[:5])
    bad = c.execute("""select count(*) from tb where feasible and rep_turnback_levels is not null
        and coalesce(list_max(rep_turnback_levels), 0) <> max_overlap_level""").fetchone()[0]
    check('max_overlap_level = max(rep_turnback_levels)', bad == 0, bad)
    bad = c.execute("select count(*) from tb where ltdexp = 'no' and (coalesce(ltdexp_legs, 0) <> 0 or len(coalesce(rep_ltdexp_trains, [])) <> 0)").fetchone()[0]
    check("no limited-express leg in any ltdexp='no' cfg", bad == 0, bad)
    bad = c.execute("select count(*) from tb where mode = 'a' and feasible and list_contains(list_transform(coalesce(rep_turnbacks, []), lambda x: x like 'oku-grey%'), true)").fetchone()[0]
    check("no grey instance in any 'a' cfg plan", bad == 0, bad)
    # ridden arithmetic of representative plans from the rule table (round trip J..apex)
    rules = json.load(open(os.path.join(ROOT, 'data/turnback_rules.json'), encoding='utf-8'))
    seg = {}
    cols = [x[0] for x in c.execute(f"describe select * from '{pq}/tokyo_segments.parquet'").fetchall()]
    res['segment_cols'] = cols
    # ------------------------------------------------------------------ monotonicity / inclusion
    print('== monotonicity and inclusion')
    viol = c.execute("""select t.cfg, t.route_id, t.direction from tb t join off o using (route_id, direction)
        where o.feasible and t.eval_key is not null and not t.skipped_monotone
          and (not t.feasible or t.earliest_arr > o.earliest_arr or t.latest_dep < o.latest_dep)""").fetchall()
    n_mono, = c.execute("select count(*) from tb t join off o using (route_id, direction) where o.feasible and t.eval_key is not null and not t.skipped_monotone").fetchone()
    check(f'monotonicity (off-feasible => feasible, earliest arrival not later, last departure not earlier) on {n_mono} computed rows', not viol, viol[:5])
    res['monotonicity_rows'] = n_mono
    n, = c.execute("select count(*) from tb t join off o using (route_id, direction) where o.feasible and t.covered and not t.feasible").fetchone()
    check('no off-feasible row is infeasible in any cfg', n == 0, n)
    incl = [('a-forbid-no', 'a-ends-no'), ('a-ends-no', 'a-allow-no'), ('a-ends-no', 'grey-ends-no'),
            ('a-ends-no', 'a-ends-tb'), ('a-allow-no', 'a-allow-tb'), ('a-ends-tb', 'a-allow-tb'),
            ('a-allow-tb', 'grey-allow-tb'), ('grey-ends-no', 'grey-allow-tb'), ('a-forbid-no', 'grey-allow-tb')]
    for x, y in incl:
        v = c.execute("""select a.route_id, a.direction, a.feasible, b.feasible, a.earliest_arr, b.earliest_arr
            from tb a join tb b using (route_id, direction) where a.cfg = ? and b.cfg = ? and a.covered and
            ((a.feasible and not b.feasible) or (a.earliest_arr is not null and b.earliest_arr is not null
              and b.earliest_arr > a.earliest_arr))""", [x, y]).fetchall()
        check(f'inclusion {x} <= {y}: feasibility and earliest arrival (where both computed)', not v, v[:4])

    # ------------------------------------------------------------------ (a) groups
    print('== (a) groups / flips')
    c.execute("""create view st as
        select route_id, any_value("group") g, 'off' cfg, bool_and(covered) cov, coalesce(bool_or(feasible), false) feas,
               any_value(a) a, any_value(b) b, any_value(total10) total10, any_value(fare_ticket) fare
        from off group by route_id
        union all
        select route_id, any_value("group"), cfg, bool_and(covered), coalesce(bool_or(feasible), false),
               any_value(a), any_value(b), any_value(total10), any_value(fare_ticket)
        from tb group by route_id, cfg""")
    groups = {}
    for g, cfg, n, cov, feas in c.execute('select g, cfg, count(*), sum(cov::int), sum((cov and feas)::int) from st group by all').fetchall():
        e = groups.setdefault(g, {})
        e['routes'], e['covered'] = n, cov
        e[cfg] = feas
    check('group table == JSON counts.groups', groups == J['counts']['groups'],
          json.dumps(groups, ensure_ascii=False))
    res['groups'] = groups
    # the md table
    for g, e in groups.items():
        line = f"| {g} | {e['routes']} | {e['covered']} | {e['off']} | " + ' | '.join(str(e[x]) for x in CFGS) + ' |'
        check(f'md group row {g}', line in MD, line)
    rk_md = 'How the rows were obtained (route-directions per cfg): ' + '; '.join(
        f"{x}: run {v['run']}, copied (no matched excursion) {v['copied']}, skipped as off-feasible "
        f"{v['skipped_monotone']}, not covered {v['uncovered']}" for x, v in ((x, rk[x]) for x in CFGS)) + '.'
    check('md row-kind sentence', rk_md in MD)
    # flips
    fl = c.execute("""select o.route_id, o.g, o.a, o.b, o.total10, o.fare,
            list(t.cfg) filter (where t.feas) cf
        from st o join st t using (route_id) where o.cfg = 'off' and o.cov and not o.feas and t.cfg <> 'off'
        group by all having count(*) filter (where t.feas) > 0""").fetchall()
    mine = {r[0]: {'group': r[1], 'pair': f'{r[2]}–{r[3]}', 'km': r[4] / 10, 'fare': r[5],
                   'feasible_under': [x for x in CFGS if x in r[6]]} for r in fl}
    theirs = {f['route_id']: {k: f[k] for k in ('group', 'pair', 'km', 'fare', 'feasible_under')} for f in J['counts']['flips']}
    check(f'flips: {len(mine)} routes, same set / pair / km / fare / cfg list as JSON', mine == theirs,
          f'{len(mine)} vs {len(theirs)}')
    check('md says the same number of flips', f'feasible under some configuration ({len(mine)} routes)' in MD)
    n_md = sum(1 for rid in mine if re.search(r'^\| ' + re.escape(rid) + r' \| ', MD, re.M))
    check('every flip route has a row in the md', n_md == len(mine), n_md)
    res['flips'] = {'n': len(mine), 'by_group': {g: sum(1 for v in mine.values() if v['group'] == g) for g in ('mf', 'ld', 'pp', 'lx')},
                    'by_cfg_set': dict(sorted(((k, v) for k, v in
                                               _count(','.join(v['feasible_under']) for v in mine.values()).items()),
                                              key=lambda x: -x[1]))}
    # flips detail: used / essential of the JSON equal the table rows
    tbrow = {(r[0], r[1], r[2]): r[3:] for r in c.execute(
        'select route_id, direction, cfg, feasible, rep_turnbacks, essential_turnbacks, max_overlap_level, rep_ltdexp_trains from tb').fetchall()}
    bad = []
    for f in J['counts']['flips']:
        for d in f['detail']:
            dirs = [k for k in ('fwd', 'rev') if tbrow[(f['route_id'], k, d['cfg'])][0]]
            if sorted(dirs) != sorted(d['dirs']):
                bad.append((f['route_id'], d['cfg'], 'dirs'))
            for k in dirs:
                r = tbrow[(f['route_id'], k, d['cfg'])]
                if r[1] != d['used'][k] or r[2] != d['essential'][k]:
                    bad.append((f['route_id'], d['cfg'], k, r[1], d['used'][k]))
            mo = max([tbrow[(f['route_id'], k, d['cfg'])][3] or 0 for k in dirs], default=0)
            if mo != d['max_overlap_level']:
                bad.append((f['route_id'], d['cfg'], 'max_overlap', mo))
    check('flip details (dirs, used, essential, max overlap) equal the table', not bad, bad[:4])
    # a flip under an 'ends' cfg must not use O3; under forbid only O0
    bad = c.execute("""select t.cfg, t.route_id, t.direction, t.max_overlap_level from tb t join off o using (route_id, direction)
        where t.feasible and not o.feasible and ((t.overlap = 'forbid' and t.max_overlap_level > 0) or (t.overlap = 'ends' and t.max_overlap_level > 2))""").fetchall()
    check('flipped rows respect the overlap cap', not bad, bad[:4])
    # every flipped (off-infeasible, cfg-feasible) row rides at least one turn-back and has an essential verdict
    bad = c.execute("""select count(*) from tb t where t.feasible and off_feasible = false and
        (rep_turnbacks is null or len(rep_turnbacks) = 0 or essential_turnbacks is null)""").fetchone()[0]
    check('every off-infeasible feasible row rides a turn-back and has essential_turnbacks', bad == 0, bad)
    bad = c.execute("""select count(*) from tb t where essential_turnbacks is not null and
        len(list_filter(essential_turnbacks, lambda x: not list_contains(rep_turnbacks, x))) > 0""").fetchone()[0]
    check('essential_turnbacks is a subset of rep_turnbacks', bad == 0, bad)
    # essential counts
    ess = {}
    for cfg in CFGS:
        cnt = defaultdict(int)
        for e, in c.execute("select essential_turnbacks from tb where cfg = ? and feasible and off_feasible = false and rep_turnbacks is not null", [cfg]).fetchall():
            cnt[', '.join(sorted(e)) if e else '(alternatives; none indispensable alone)'] += 1
        ess[cfg] = dict(cnt)
    check('essential_by_cfg == JSON', ess == {k: dict(v) for k, v in J['counts']['essential_by_cfg'].items()},
          json.dumps(ess, ensure_ascii=False)[:300])
    res['essential_by_cfg'] = ess
    for cfg in CFGS:
        s = f'- {cfg}: ' + '; '.join(f'{k} ×{v}' for k, v in sorted(ess[cfg].items(), key=lambda x: -x[1]))
        got = next((l for l in MD.split('\n') if l.startswith(f'- {cfg}: 160') or l.startswith(f'- {cfg}: oku')), '')
        check(f'md essential line {cfg}', sorted(got[len(f'- {cfg}: '):].split('; ')) == sorted(s[len(f'- {cfg}: '):].split('; ')), got[:80])
    # headline stats change
    hs = c.execute("""select count(*), sum((t.earliest_arr < o.earliest_arr)::int), sum((t.n_feasible_departures > o.n_feasible_departures)::int),
        sum((t.n_feasible_departures < o.n_feasible_departures)::int), sum((t.latest_dep > o.latest_dep)::int),
        sum((t.earliest_dep < o.earliest_dep)::int), sum((len(t.rep_turnbacks) > 0)::int),
        sum((t.earliest_arr > o.earliest_arr)::int), sum((t.latest_dep < o.latest_dep)::int), sum((t.earliest_dep > o.earliest_dep)::int)
        from tb t join off o using (route_id, direction)
        where t.cfg = ? and t.covered and not t.copied and not t.skipped_monotone and o.feasible""", [HEAD]).fetchone()
    mine = dict(zip(['rows_run', 'earlier_arrival', 'more_departures', 'fewer_distinct_pairs', 'later_last_departure',
                     'earlier_first_departure', 'rep_uses_turnback'], hs[:7]))
    check('headline_stats_change == JSON', mine == J['counts']['headline_stats_change'], mine)
    res['headline_stats_change'] = dict(mine, later_arrival=hs[7], earlier_last_departure=hs[8], later_first_departure=hs[9])
    check('headline stats: no later arrival / earlier last departure', hs[7] == 0 and hs[8] == 0, hs[7:])
    s = (f"Headline cfg {HEAD} run on {mine['rows_run']} off-feasible route-directions: earliest arrival earlier "
         f"in {mine['earlier_arrival']}, earlier first feasible departure in {mine['earlier_first_departure']}, later last "
         f"feasible departure in {mine['later_last_departure']}; feasible first departures more in "
         f"{mine['more_departures']} (never fewer: a turn-back is optional); the representative plan uses "
         f"a turn-back in {mine['rep_uses_turnback']}.")
    # the sentence states 'never fewer', so the own recount of rows with fewer feasible first departures must be 0
    check('md headline-stats sentence', s in MD and mine['fewer_distinct_pairs'] == 0,
          f"fewer={mine['fewer_distinct_pairs']}; expected: {s}")
    s = f"the representative plan uses a turn-back in {mine['rep_uses_turnback']}."
    check('md rep-uses-turnback number', s in MD)
    # which turn-backs give the earlier arrivals
    ea = c.execute("""select t.route_id, t.direction, o.earliest_arr, t.earliest_arr, t.rep_turnbacks
        from tb t join off o using (route_id, direction)
        where t.cfg = ? and t.covered and not t.copied and not t.skipped_monotone and o.feasible and t.earliest_arr < o.earliest_arr
        order by o.earliest_arr - t.earliest_arr desc""", [HEAD]).fetchall()
    res['earlier_arrivals'] = {'n': len(ea), 'by_turnbacks': _count(','.join(sorted(x[4])) for x in ea),
                               'max_gain_min': max(x[2] - x[3] for x in ea),
                               'top': [(x[0], x[1], fmt(x[2]), fmt(x[3]), x[4]) for x in ea[:6]]}
    for rid, k, a0, a1, tbs in ea[:30]:
        pass
    ex = re.search(r'^Earlier arrivals: (.*)$', MD, re.M).group(1)
    mdx = set(re.findall(r'(\S+) (fwd|rev): earliest arrival (\d\d/\d\d \d\d:\d\d) → (\d\d/\d\d \d\d:\d\d) using ([^;]*)', ex))
    mine_x = {(x[0], x[1], fmt(x[2]), fmt(x[3]), ', '.join(x[4]) or '-') for x in ea}
    check(f'md "Earlier arrivals" examples ({len(mdx)}) are all in my list', mdx <= mine_x, list(mdx - mine_x)[:3])

    # ------------------------------------------------------------------ (b) minimum-fare pairs
    print('== (b) minimum-fare pairs')
    pb = {}
    for cfg, n, cov, feas, inf in c.execute("""select cfg, count(*), sum(cov::int), sum((cov and feas)::int), sum((cov and not feas)::int)
            from st where route_id like 'pp\\_%' escape '\\' group by 1""").fetchall():
        pb[cfg] = {'pairs': n, 'covered': cov, 'feasible': feas, 'infeasible': inf, 'error': 0}
    check('minfare pair counts == JSON', pb == J['counts']['minfare_pairs'], pb)
    res['minfare_pairs'] = pb
    for cfg in ALLC:
        e = pb[cfg]
        check(f'md pair row {cfg}', f"| {cfg} | {e['pairs']} | {e['covered']} | {e['feasible']} | {e['infeasible']} | 0 |" in MD)
    n_pp_group, = c.execute("select count(distinct route_id) from off where \"group\" = 'pp'").fetchone()
    n_pp_id, = c.execute("select count(distinct route_id) from off where route_id like 'pp\\_%' escape '\\'").fetchone()
    # 2026-12-10: the number of minimum-fare pairs comes from pairs.parquet (sold pairs only; 607 -> 606)
    n_minf, = c.execute(f"""select count(*) from '{pq}/pairs.parquet' where {'coalesce(sold, true) and ' if 'sold' in
        [x[0] for x in c.execute(f"describe select * from '{pq}/pairs.parquet'").fetchall()] else ''}
        fare_ticket = (select min(fare_ticket) from '{pq}/pairs.parquet')""").fetchone()
    check(f'{n_minf} pp routes by id and by group (= sold minimum-fare pairs of pairs.parquet)',
          n_pp_group == n_minf and n_pp_id == n_minf, (n_pp_group, n_pp_id))
    res['n_minfare_pairs'] = n_minf
    still = {}
    for cfg in (HEAD, 'grey-allow-tb', 'a-allow-no', 'grey-ends-no', 'a-forbid-no'):
        still[cfg] = [r[0] for r in c.execute("""select route_id from st where route_id like 'pp\\_%' escape '\\' and cfg = ? and cov and not feas
            order by total10 desc""", [cfg]).fetchall()]
    for cfg in (HEAD, 'grey-allow-tb'):
        check(f'still infeasible under {cfg}: same list as JSON',
              still[cfg] == [x['route_id'] for x in J['counts']['minfare_still_infeasible'][cfg]], still[cfg])
        check(f'md heading: still infeasible under {cfg}: {len(still[cfg])} pairs',
              f'### Still infeasible under {cfg}: {len(still[cfg])} pairs' in MD)
    res['minfare_still_infeasible'] = still
    # diagnosis of the still-infeasible rows (table values)
    inf_rows = c.execute("""select route_id, direction, a, b, total10, matched_iids, explain_furthest, explain_time, explain_reason,
        explain_no_train_list, explain_no_train_segments, copied from tb where cfg = ? and route_id in (select route_id from st where
        route_id like 'pp\\_%' escape '\\' and cfg = ? and cov and not feas) order by total10 desc, route_id, direction""", [HEAD, HEAD]).fetchall()
    res['headline_infeasible_pairs'] = [{'route_id': r[0], 'direction': r[1], 'pair': f'{r[2]}–{r[3]}', 'km': r[4] / 10,
                                         'matched': r[5], 'furthest': r[6], 'at': r[7], 'reason': r[8],
                                         'no_train': r[9], 'n_no_train': r[10], 'copied': r[11]} for r in inf_rows]
    # which cfg rescues each of the 7
    resc = {}
    for rid in still[HEAD]:
        resc[rid] = [x[0] for x in c.execute("select cfg from st where route_id = ? and feas and cfg <> 'off'", [rid]).fetchall()]
    res['headline_infeasible_rescued_under'] = resc

    # ------------------------------------------------------------------ (d) mf
    print('== (d) top-60')
    mf = {cfg: n for cfg, n in c.execute("select cfg, sum((cov and feas)::int) from st where g = 'mf' group by 1").fetchall()}
    check('mf feasible counts == JSON', mf == J['counts']['mf']['feasible'], mf)
    s = 'Feasible routes (either direction): ' + ', '.join(f'{x} {mf[x]}' for x in ALLC) + '.'
    check('md mf sentence', s in MD)
    inf_off = [r[0] for r in c.execute("select route_id from st where g = 'mf' and cfg = 'off' and cov and not feas order by 1").fetchall()]
    check('mf infeasible off: same 14 routes as JSON', inf_off == [e['route_id'] for e in J['counts']['mf']['infeasible_off']], inf_off)
    stt = {(r[0], r[1]): r[2] for r in c.execute("select route_id, cfg, feas from st where g = 'mf'").fetchall()}
    oku = [rid for rid in inf_off if all(not stt[(rid, x)] for x in CFGS if x.startswith('a-'))
           and all(stt[(rid, x)] for x in CFGS if x.startswith('grey-'))]
    check('all 14 stay infeasible under every a cfg and are feasible under both grey cfgs', len(oku) == len(inf_off) == 14, len(oku))
    bad = c.execute("""select route_id, direction, cfg, rep_turnbacks, essential_turnbacks from tb where "group" = 'mf' and feasible and off_feasible = false
        and not list_contains(essential_turnbacks, 'oku-grey-m@上野')""").fetchall()
    check('every rescued mf direction has oku-grey-m@上野 as an essential turn-back', not bad, bad[:3])
    n, = c.execute("""select count(*) from tb t join off o using (route_id, direction) where t."group" = 'mf' and t.covered
        and t.feasible is distinct from o.feasible and t.mode = 'a'""").fetchone()
    check("no mf route-direction changes status under any 'a' cfg", n == 0, n)
    other = c.execute("""select count(*) from st t join st o using (route_id) where o.cfg = 'off' and t.g = 'mf' and o.feas and not t.feas""").fetchone()[0]
    check('no mf route loses feasibility', other == 0)
    res['mf'] = {'feasible': mf, 'infeasible_off': inf_off}
    # off stuck places of the 14
    stuck = c.execute("select route_id, direction, explain_furthest, explain_time from off where route_id in (select route_id from st where g='mf' and cfg='off' and not feas) order by 1, 2").fetchall()
    bad = []
    for e in J['counts']['mf']['infeasible_off']:
        for k in ('fwd', 'rev'):
            m = next(f"{x[2]} {x[3] or ''}".strip() for x in stuck if x[0] == e['route_id'] and x[1] == k)
            if m != e['off_stuck'][k]:
                bad.append((e['route_id'], k, m, e['off_stuck'][k]))
    check('mf off-stuck stations equal feasibility.parquet', not bad, bad[:3])

    # ------------------------------------------------------------------ (c) ladder
    print('== (c) ladder')
    lad = c.execute(f"select fare_ticket, best10 from '{pq}/ladder.parquet' where frontier order by 1").fetchall()
    n_lad_all, = c.execute(f"select count(*) from '{pq}/ladder.parquet'").fetchone()
    check(f'ladder.parquet: {n_lad_all} rows, {len(lad)} frontier levels == JSON n_levels', len(lad) == J['ladder']['n_levels'] == 33, len(lad))
    # route identity: the station sequence (orientation-free) -- duplicates across groups merged
    import hashlib
    rf = {r[0]: r[1] for r in c.execute('select distinct route_id, route_file from off').fetchall()}
    key = {}
    for rid, p in rf.items():
        st = json.load(open(opath(p), encoding='utf-8'))['stations']
        key[rid] = min(tuple(st), tuple(st[::-1]))
    info = {r[0]: r[1:] for r in c.execute("select route_id, g, total10, fare, a, b from st where cfg = 'off'").fetchall()}
    status = defaultdict(dict)
    for rid, cfg, cov, feas in c.execute('select route_id, cfg, cov, feas from st').fetchall():
        status[cfg][rid] = 'not covered' if not cov else ('feasible' if feas else 'infeasible')
    levels = []
    bad = []
    for (L, best10), e in zip(lad, J['ladder']['levels']):
        champ = f'ld{L}_1'
        row = {'ticket': L, 'champion': champ, 'champion_km': best10 / 10, 'per_cfg': {}}
        if champ not in info:
            bad.append((L, 'champion not swept'))
            continue
        if info[champ][1] != best10:
            bad.append((L, 'champion km', info[champ][1], best10))
        # is the champion really the longest route of fare <= L in the candidate set?
        longer = [rid for rid, v in info.items() if v[2] is not None and v[2] <= L and v[1] > best10]
        if longer:
            bad.append((L, 'longer candidate than champion', longer[:3]))
        for cfg in LADDER_CFGS:
            # best feasible: the longest candidate with fare <= L feasible in some direction
            cands = [(v[1], rid) for rid, v in info.items() if v[2] is not None and v[2] <= L and status[cfg][rid] == 'feasible']
            bkm = max(x[0] for x in cands) if cands else None
            brids = sorted(rid for k_, rid in cands if k_ == bkm)
            row['per_cfg'][cfg] = {'champion_status': status[cfg][champ], 'best_km': bkm / 10 if bkm else None,
                                   'best_routes': brids, 'exact': status[cfg][champ] == 'feasible'}
            t = e['per_cfg'][cfg]
            if t['champion_status'] != status[cfg][champ] or t['best_km'] != (bkm / 10 if bkm else None) \
                    or t['exact'] != (status[cfg][champ] == 'feasible'):
                bad.append((L, cfg, t['champion_status'], status[cfg][champ], t['best_km'], bkm))
            if t['best_route'] not in brids and key.get(t['best_route']) not in {key[x] for x in brids}:
                bad.append((L, cfg, 'best route', t['best_route'], brids))
            if t['exact'] and t['best_km'] != best10 / 10:
                bad.append((L, cfg, 'exact but best_km differs'))
        if e['ticket'] != L or e['champion'] != champ or e['champion_km'] != best10 / 10:
            bad.append((L, 'header'))
        levels.append(row)
    check('ladder: champion status, best feasible km, exact flag per level and cfg == JSON (33 x 6)', not bad, bad[:5])
    res['ladder'] = levels
    # md ladder rows
    sym = {'feasible': '✓', 'infeasible': '✗', 'not covered': 'nc'}
    badmd = []
    for row in levels:
        pc = row['per_cfg']
        s = (f"| {row['ticket']} | {row['champion']} | {row['champion_km']} | " )
        cells = ' | '.join(sym[pc[x]['champion_status']] for x in LADDER_CFGS) + ' | ' + ' | '.join(
            f"{pc[x]['best_km'] if pc[x]['best_km'] else '-'}{' (exact)' if pc[x]['exact'] else ' (LB)'}" for x in LADDER_CFGS)
        line = next((l for l in MD.split('\n') if l.startswith(s)), None)
        if line is None or cells not in line:
            badmd.append(row['ticket'])
    check('md ladder rows (status symbols, best km, exact/LB labels)', not badmd, badmd)

    # ------------------------------------------------------------------ matches table
    print('== S1 table counts')
    nm = c.execute("select count(*), sum((status = 'matched')::int) from mt").fetchone()
    res['tb_matches'] = {'rows': nm[0], 'matched': nm[1]}
    cov_rd, = c.execute('select count(*) from off where covered').fetchone()
    by = {f'{m}-{o}': n for m, o, n in c.execute("select mode, overlap, count(*) from (select distinct route_id, direction, mode, overlap from mt where status = 'matched') group by all").fetchall()}
    res['tb_matches'].update(covered_route_directions=cov_rd, route_directions_with_match=by)
    # 2026-12-10: S1 counts no longer pinned (12-08: 15478 / 11786 / 1992 / a-ends 1600 / a-forbid 582); compared with the
    # snapshot by a one-off diff script on 2026-12-10 (not kept in the repository)
    print(f'   S1: {nm[0]} rows, {nm[1]} matched, {cov_rd} covered route-directions, with a match {by}')
    res['after_midnight'] = {cfg: n for cfg, n in c.execute("select cfg, count(*) from tb where arrives_after_midnight group by 1").fetchall()}
    res['after_midnight_off'] = c.execute('select count(*) from off where feasible and earliest_arr > 2880').fetchone()[0]

    res['n_ok'], res['n_fail'] = len(OK), len(BAD)
    res['failed'] = [list(map(str, x)) for x in BAD]
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    json.dump(res, open(args.out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f'\n{len(OK)} checks ok, {len(BAD)} failed -> {os.path.relpath(args.out, ROOT)}')
    return 1 if BAD else 0


def _count(it):
    d = defaultdict(int)
    for x in it:
        d[x] += 1
    return dict(d)


if __name__ == '__main__':
    sys.exit(main())
