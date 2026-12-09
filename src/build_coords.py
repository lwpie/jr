#!/usr/bin/env python3
"""Attach lat/lng to the Tokyo-area stations using Seo-4d696b75/station_database (CC BY 4.0).
Writes data/parquet/station_coords.parquet. Run: .venv/bin/python -I src/build_coords.py"""
import os, re, duckdb
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PQ, RAW = os.path.join(ROOT, 'data/parquet'), os.path.join(ROOT, 'data/raw/station_database')
PREF = ['北海道','青森県','岩手県','宮城県','秋田県','山形県','福島県','茨城県','栃木県','群馬県','埼玉県','千葉県','東京都','神奈川県','新潟県','富山県','石川県','福井県','山梨県','長野県','岐阜県','静岡県','愛知県']
con = duckdb.connect()
con.execute(f"create table sd as select * from read_csv('{RAW}/station.csv', header=true, all_varchar=true)")
con.execute(f"create table ln as select * from read_csv('{RAW}/line.csv', header=true, all_varchar=true)")
con.execute(f"create table rg as select * from read_csv('{RAW}/register.csv', header=true, all_varchar=true)")
con.execute("create table pref(code int, name varchar)")
con.executemany("insert into pref values (?,?)", [(i + 1, p) for i, p in enumerate(PREF)])
con.execute(f"create table st as select * from '{PQ}/tokyo_stations.parquet'")
con.create_function('basename', lambda s: re.sub(r'[（(][^（()）]*[)）]$', '', s).replace('ヶ', 'ケ'), ['VARCHAR'], 'VARCHAR')
con.create_function('norm', lambda s: s.replace('ヶ', 'ケ'), ['VARCHAR'], 'VARCHAR')
# candidates: same base name, open, served by a JR East line (company_code = 2)
con.execute("""
create table cand as
select s.sid, s.pref, d.code, d.name, d.lat::double lat, d.lng::double lng, p.name as dpref,
       exists(select 1 from rg join ln on ln.code = rg.line_code where rg.station_code = d.code and ln.company_code = '2') as jre
from st s join sd d on norm(d.original_name) = basename(s.sid) and d.closed = '0'
left join pref p on p.code = d.prefecture::int
""")
# manual aliases for names written differently in the two sources
ALIAS = {'四ツ谷': '1131102', '市ケ谷': '1131315', '(臨)偕楽園': '1122916', '空港第2ビル': '1132813',
         '成田空港': '1132705', '鹿島サッカースタジアム（臨）': '1132907'}
for sid, code in ALIAS.items():
    con.execute("""insert into cand select s.sid, s.pref, d.code, d.name, d.lat::double, d.lng::double, s.pref, true
                   from st s, sd d where s.sid = ? and d.code = ?""", [sid, code])
con.execute("""
create table pick as
select sid, arg_max(code, score) code, arg_max(lat, score) lat, arg_max(lng, score) lng, count(*) n, max(score) score
from (select *, (case when jre then 2 else 0 end) + (case when dpref = pref then 1 else 0 end) as score from cand)
group by sid
""")
print('matched', con.execute("select count(*) from pick").fetchone()[0], 'of', con.execute("select count(*) from st").fetchone()[0])
print('unmatched:', con.execute("select list(sid) from st where sid not in (select sid from pick)").fetchone()[0])
print('weak (score<3):', con.execute("select list(sid || ':' || score::varchar) from pick where score < 3").fetchone()[0])
print('ambiguous ties:', con.execute("""select list(sid) from (select sid from (select *, (case when jre then 2 else 0 end) + (case when dpref = pref then 1 else 0 end) as score from cand) c
     join pick p using(sid) where c.score = p.score group by sid having count(*) > 1)""").fetchone()[0])
con.execute(f"copy (select s.sid, s.yomi, s.pref, s.degree, p.code as sd_code, p.lat, p.lng from st s left join pick p using(sid) order by s.sid) to '{PQ}/station_coords.parquet' (format parquet)")
# sanity: segment geodesic length vs 営業キロ
con.execute(f"create table seg as select * from '{PQ}/tokyo_segments.parquet'")
print('largest geodesic/km mismatches:')
for r in con.execute("""
  select g.a, g.b, g.km, round(6371*2*asin(sqrt(pow(sin(radians(pb.lat-pa.lat)/2),2)+cos(radians(pa.lat))*cos(radians(pb.lat))*pow(sin(radians(pb.lng-pa.lng)/2),2))),2) as geo
  from seg g join pick pa on pa.sid=g.a join pick pb on pb.sid=g.b
  order by (geo - g.km) desc limit 8""").fetchall(): print('  ', r)
