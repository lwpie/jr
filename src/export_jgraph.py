#!/usr/bin/env python3
"""Export data/junction_graph.json -> data/jgraph.txt (solver input: 'N M' then M lines 'u v w', w in 0.1 km)."""
import os, json
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
g = json.load(open(os.path.join(ROOT, 'data/junction_graph.json'), encoding='utf-8'))
with open(os.path.join(ROOT, 'data/jgraph.txt'), 'w') as f:
    f.write(f"{len(g['nodes'])} {len(g['chains'])}\n")
    for c in g['chains']:
        f.write(f"{c['p']} {c['q']} {c['len']}\n")
print('wrote data/jgraph.txt', len(g['nodes']), len(g['chains']))
