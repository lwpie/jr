#!/usr/bin/env python3
"""Contract the Tokyo-area station graph into a junction graph.

nodes  = stations whose degree != 2 (junctions and dead ends)
chains = maximal runs of degree-2 stations between two nodes
Writes data/junction_graph.json and data/parquet/{jnodes,chains,chain_stations}.parquet
Run: .venv/bin/python -I src/build_graph.py
"""
import os, json, collections
import duckdb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PQ = os.path.join(ROOT, 'data/parquet')

def main():
    con = duckdb.connect()
    segs = con.execute(f"select a,b,km,line,chiho,fare_km from '{PQ}/tokyo_segments.parquet'").fetchall()
    adj = collections.defaultdict(list)
    for a, b, km, line, chiho, fkm in segs:
        k10, f10 = round(km * 10), round(fkm * 10)
        adj[a].append((b, k10, f10, line, chiho))
        adj[b].append((a, k10, f10, line, chiho))
    nodes = sorted(s for s in adj if len(adj[s]) != 2)
    nid = {s: i for i, s in enumerate(nodes)}
    chains, seen = [], set()
    for s in nodes:
        for (nxt, k10, f10, line, chiho) in adj[s]:
            if (s, nxt) in seen:
                continue
            st = [dict(name=s, pos=0, fpos=0)]
            lines, prev, cur, pos, fpos = [line], s, nxt, k10, f10
            any_chiho, all_chiho = chiho, chiho
            while True:
                st.append(dict(name=cur, pos=pos, fpos=fpos))
                if cur in nid:
                    break
                (n1, n2) = adj[cur]
                step = n2 if n1[0] == prev else n1
                prev, cur = cur, step[0]
                pos += step[1]; fpos += step[2]
                if step[3] not in lines: lines.append(step[3])
                any_chiho |= step[4]; all_chiho &= step[4]
            seen.add((s, nxt)); seen.add((cur, st[-2]['name']))
            chains.append(dict(id=len(chains), p=nid[s], q=nid[cur], len=pos, flen=fpos,
                               lines=lines, chiho=('all' if all_chiho else 'part' if any_chiho else 'none'),
                               stations=st))
    g = dict(nodes=nodes, chains=chains)
    with open(os.path.join(ROOT, 'data/junction_graph.json'), 'w', encoding='utf-8') as f:
        json.dump(g, f, ensure_ascii=False)
    con.execute("create table jn(id int, name varchar, degree int)")
    con.executemany("insert into jn values (?,?,?)", [(i, s, len(adj[s])) for s, i in nid.items()])
    con.execute("create table ch(id int, p int, q int, p_name varchar, q_name varchar, len10 int, flen10 int, n_inner int, lines varchar, chiho varchar)")
    con.executemany("insert into ch values (?,?,?,?,?,?,?,?,?,?)",
        [(c['id'], c['p'], c['q'], nodes[c['p']], nodes[c['q']], c['len'], c['flen'], len(c['stations']) - 2,
          '|'.join(c['lines']), c['chiho']) for c in chains])
    con.execute("create table cs(chain int, idx int, station varchar, pos10 int, fpos10 int)")
    con.executemany("insert into cs values (?,?,?,?,?)",
        [(c['id'], i, s['name'], s['pos'], s['fpos']) for c in chains for i, s in enumerate(c['stations'])])
    for t, fn in (('jn', 'jnodes'), ('ch', 'chains'), ('cs', 'chain_stations')):
        con.execute(f"copy {t} to '{PQ}/{fn}.parquet' (format parquet)")
    print(f"junction graph: {len(nodes)} nodes, {len(chains)} chains, total {sum(c['len'] for c in chains)/10} km, "
          f"cyclomatic={len(chains)-len(nodes)+1}")
    for c in chains:
        print(f"{c['id']:3d} {nodes[c['p']]:>8s} - {nodes[c['q']]:<8s} {c['len']/10:7.1f} km  inner={len(c['stations'])-2:2d}  {'/'.join(c['lines'])}{'  [地方]' if c['chiho']!='none' else ''}")

if __name__ == '__main__':
    main()
