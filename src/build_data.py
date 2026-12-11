#!/usr/bin/env python3
"""Parse the farert line table (TSV text) -> Parquet (via DuckDB), then derive the
Tokyo suburban-area (東京近郊区間) station graph.

Outputs (data/parquet/):
  farert_line_rows.parquet   every (line, station) row of the source, all JR
  tokyo_stations.parquet     one row per station in the Tokyo area
  tokyo_segments.parquet     one row per adjacent-station segment (deduplicated)
Run: .venv/bin/python -I src/build_data.py

Hand-made corrections (data/segment_overrides.json, sources in the file):
  Each entry names one section (a, b, line) of the farert table, its farert length old_km and the
  corrected km / fare_km.  They are applied to the parsed line rows BEFORE anything is written, by
  moving the cumulative 営業キロ of the station between two corrected sections, so that
  farert_line_rows.parquet and tokyo_segments.parquet agree.  The script fails if a section is
  missing or not adjacent, if old_km does not match the source, if a group's total length changes,
  if any row other than a station inside a group would move, or if the built segment does not carry
  the corrected km / fare_km.  Only 幹線 sections (calc_km = 0) are supported.
  Current content (found in the 2026-12 cross-validation against another enthusiast's independent
  project; evidence listed in the file): 武蔵野線
  南越谷–越谷レイクタウン 2.7 -> 2.8 km and 越谷レイクタウン–吉川 2.0 -> 1.9 km (sum 4.7 kept);
  越谷レイクタウン moves from 46.2 to 46.3 km from 府中本町.

Row order of tokyo_segments.parquet is (line, a, b).  It used to be (line, a) only, which left ties
(a station that is the smaller end of two sections of one line) in an arbitrary order that changed from
run to run; that order feeds the edge order of data/sgraph.txt and the chain numbering of
data/junction_graph.json, so those files were not reproducible.  No distance depends on it.
"""
import sys, os, collections, json
import duckdb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'data/raw/farert/jrdbNewest.txt')
OUT = os.path.join(ROOT, 'data/parquet')
OVERRIDES = os.path.join(ROOT, 'data/segment_overrides.json')


def load_overrides(path=OVERRIDES):
    return json.load(open(path, encoding='utf-8'))['overrides'] if os.path.exists(path) else []


def apply_overrides(rows, ovs):
    """Apply segment overrides to the parsed line rows in place.  Returns a log list."""
    log = []
    if not ovs:
        return log
    by = {(r['line'], r['station'] + r['samename']): r for r in rows}
    groups = collections.defaultdict(list)
    plan = []
    for o in ovs:
        ra, rb = by.get((o['line'], o['a'])), by.get((o['line'], o['b']))
        if ra is None or rb is None:
            raise SystemExit(f"segment override: section {o['a']}-{o['b']} not found on {o['line']}")
        lo, hi = (ra, rb) if ra['seq'] < rb['seq'] else (rb, ra)
        if hi['seq'] != lo['seq'] + 1:
            raise SystemExit(f"segment override: {o['a']}-{o['b']} are not adjacent on {o['line']}")
        if lo['calc_km'] or hi['calc_km']:
            raise SystemExit(f"segment override: {o['a']}-{o['b']} is a 地方交通線 section (unsupported)")
        old = round(hi['km'] - lo['km'], 1)
        if abs(old - o['old_km']) > 1e-9:
            raise SystemExit(f"segment override: {o['a']}-{o['b']} source length {old} != old_km {o['old_km']}")
        if abs(o['fare_km'] - o['km']) > 1e-9:
            raise SystemExit(f"segment override: {o['a']}-{o['b']} 幹線 section needs fare_km == km")
        groups[o['group']].append(o)
        plan.append((lo['seq'], o, lo, hi))
    for g, lst in groups.items():
        so, sn = round(sum(o['old_km'] for o in lst), 1), round(sum(o['km'] for o in lst), 1)
        if so != sn:
            raise SystemExit(f"segment override group {g!r}: total changes {so} -> {sn}")
    before = {id(r): r['km'] for r in rows}
    for _, o, lo, hi in sorted(plan, key=lambda t: (t[1]['line'], t[0])):
        hi['km'] = round(lo['km'] + o['km'], 1)
        log.append(f"override {o['line']} {o['a']}-{o['b']}: {o['old_km']} -> {o['km']} km "
                   f"(fare_km {o['fare_km']}); {hi['station']} cumulative {before[id(hi)]} -> {hi['km']}")
    # a moved row must be shared by two sections of one group (= a station inside the group)
    ends = collections.Counter()
    for _, o, lo, hi in plan:
        ends[(o['group'], id(lo))] += 1
        ends[(o['group'], id(hi))] += 1
    allowed = {k[1] for k, v in ends.items() if v == 2}
    moved = [r for r in rows if r['km'] != before[id(r)]]
    bad = [f"{r['line']} {r['station']}" for r in moved if id(r) not in allowed]
    if bad:
        raise SystemExit(f"segment override would move rows outside a group: {bad}")
    return log

def parse_lines(path):
    rows, sec, seq = [], None, collections.Counter()
    with open(path, encoding='utf-8') as f:
        for lineno, ln in enumerate(f, 1):
            ln = ln.rstrip('\n')
            if ln.startswith('*'):
                sec = ln.split('\t')[0][1:].split()[0]
                continue
            if sec != 'line' or not ln.strip() or ln.startswith('#'):
                continue
            c = ln.split('\t')
            if len(c) < 22:
                continue
            if c[1] == 'branch':        # route-engine helper rows, not real stations
                continue
            line = c[2].strip()
            seq[line] += 1
            rows.append(dict(
                src_lineno=lineno, pref=c[0].strip(), company=c[1].strip(), line=line,
                line_yomi=c[3].strip(), station=c[4].strip(), yomi=c[5].strip(),
                km=float(c[6]), calc_km=float(c[7] or 0), transfers=c[8].strip(),
                samename=c[9].strip(), kinko=int(c[12] or 0), densha_tokutei=int(c[13] or 0),
                yamanote=int(c[14] or 0), seq=seq[line]))
    return rows

def main():
    rows = parse_lines(SRC)
    ovs = load_overrides()
    for m in apply_overrides(rows, ovs):
        print(m)
    con = duckdb.connect()
    con.execute("""create table line_rows(src_lineno int, pref varchar, company varchar, line varchar,
        line_yomi varchar, station varchar, yomi varchar, km double, calc_km double, transfers varchar,
        samename varchar, kinko int, densha_tokutei int, yamanote int, seq int)""")
    con.executemany("insert into line_rows values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [[r[k] for k in ('src_lineno','pref','company','line','line_yomi','station','yomi','km','calc_km',
                         'transfers','samename','kinko','densha_tokutei','yamanote','seq')] for r in rows])
    con.execute(f"copy line_rows to '{OUT}/farert_line_rows.parquet' (format parquet)")

    # station identity: name + homonym marker (e.g. 白石(函))
    con.execute("""create view r as select *, station || samename as sid,
                          (line like '%新幹線%') as is_shinkansen from line_rows""")
    # Tokyo area segments: consecutive rows of one conventional line, both flagged kinko=1
    con.execute("""
      create table seg_raw as
      select a.line, a.sid as a, b.sid as b,
             round(b.km - a.km, 1) as km,
             round(b.calc_km - a.calc_km, 1) as calc_km_raw,
             (a.calc_km <> 0 or b.calc_km <> 0) as chiho,
             a.seq as seq
      from r a join r b on a.line = b.line and b.seq = a.seq + 1
      where a.kinko = 1 and b.kinko = 1 and not a.is_shinkansen
    """)
    # dedupe physically identical sections listed under two line names (e.g. 代々木-新宿)
    con.execute("""
      create table seg as
      select least(a,b) as a, greatest(a,b) as b, km,
             min(line) as line, string_agg(distinct line, '|' order by line) as lines,
             bool_or(chiho) as chiho,
             max(case when chiho then calc_km_raw else km end) as fare_km,
             count(*) as n_dup
      from seg_raw group by least(a,b), greatest(a,b), km
    """)
    for o in ovs:   # the built segment must carry the corrected values
        got = con.execute("select km, fare_km from seg where a=least(?,?) and b=greatest(?,?)",
                          [o['a'], o['b'], o['a'], o['b']]).fetchall()
        if got != [(o['km'], o['fare_km'])]:
            raise SystemExit(f"segment override {o['a']}-{o['b']} not in tokyo_segments as expected: {got}")
    dup = con.execute("select a,b,km,lines from seg where n_dup>1 order by a").fetchall()
    par = con.execute("""select a,b,count(*) c, list(km), list(lines) from seg group by a,b having count(*)>1""").fetchall()
    con.execute(f"copy (select * from seg order by line, a, b) to '{OUT}/tokyo_segments.parquet' (format parquet)")
    con.execute("""
      create table st as
      with ends as (select a as sid from seg union all select b from seg)
      select e.sid, count(*) as degree,
             any_value(x.yomi) as yomi, any_value(x.pref) as pref
      from ends e left join (select sid, any_value(yomi) yomi, any_value(pref) pref from r where kinko=1 group by sid) x using(sid)
      group by e.sid
    """)
    con.execute(f"copy (select * from st order by sid) to '{OUT}/tokyo_stations.parquet' (format parquet)")
    n_st, = con.execute("select count(*) from st").fetchone()
    n_seg, tot = con.execute("select count(*), round(sum(km),1) from seg").fetchone()
    print(f"stations={n_st} segments={n_seg} total_km={tot}")
    print("duplicate sections merged:", dup)
    print("parallel distinct sections between same adjacent stations:", par)
    print("degree histogram:", con.execute("select degree, count(*) from st group by 1 order by 1").fetchall())
    print("junctions (deg>=3):", con.execute("select list(sid || ':' || degree order by sid) from st where degree>=3").fetchone()[0])
    print("leaves (deg=1):", con.execute("select list(sid order by sid) from st where degree=1").fetchone()[0])
    print("lines:", con.execute("select line, count(*), round(sum(km),1), bool_or(chiho) from seg group by 1 order by 1").fetchall())

if __name__ == '__main__':
    main()
