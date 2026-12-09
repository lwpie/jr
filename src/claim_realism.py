#!/usr/bin/env python3
"""Claim check, realism part: the changes of train behind the claimed options.

Reads the itineraries written by `schedule.py plan ... --out out/claim/realism/<plan>.json` (seven 'Tight' pairs with
every transfer = 2 min, six 'Relaxed' first departures with every transfer = 3 min; route mf002 + turn-backs
160-2-1@東京, 160-4-yoyogi@新宿) and writes

  out/claim/realism/changes.json       every change of every plan: station, arriving / departing train, railway,
                                       direction, minutes available, minutes our table data/transfer_times.json asks
  out/claim/realism/changes_distinct.json   distinct (station, railway in -> railway out, direction) with the minimum
                                       minutes available and the plans that use it

Run:  .venv/bin/python -I src/claim_realism.py
Nothing here calls the scheduler; it only reads its JSON output and data/transfer_times.json.
"""
import json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.path.join(ROOT, 'out/claim/realism')
PLANS = [  # (file stem, set, direction, claimed dep, claimed arr)
    ('tight_rev_0634', 'tight', 'rev', '06:34', '13:08'), ('tight_rev_0826', 'tight', 'rev', '08:26', '17:51'),
    ('tight_rev_1053', 'tight', 'rev', '10:53', '18:21'), ('tight_fwd_0943', 'tight', 'fwd', '09:43', '19:45'),
    ('tight_fwd_1148', 'tight', 'fwd', '11:48', '20:36'), ('tight_fwd_1248', 'tight', 'fwd', '12:48', '21:38'),
    ('tight_fwd_1529', 'tight', 'fwd', '15:29', '22:53'),
    ('relaxed3_rev_0508', 'relaxed', 'rev', '05:08', '13:18'), ('relaxed3_rev_0616', 'relaxed', 'rev', '06:16', '16:41'),
    ('relaxed3_rev_1024', 'relaxed', 'rev', '10:24', '19:29'), ('relaxed3_fwd_0943', 'relaxed', 'fwd', '09:43', '19:45'),
    ('relaxed3_fwd_1248', 'relaxed', 'fwd', '12:48', '21:55'), ('relaxed3_fwd_1529', 'relaxed', 'fwd', '15:29', '23:43'),
]


class Table:
    """data/transfer_times.json, read from its 'note' (pairs beat the station value; the largest matching pair)"""

    def __init__(self, path):
        c = json.load(open(path, encoding='utf-8'))
        self.default, self.stations, self.pairs = c['default'], c.get('stations', {}), c.get('pairs', [])

    @staticmethod
    def _m(pat, r):
        p = set(pat.split('|'))
        return '*' in p or r in p

    def get(self, sid, ra, rb):
        best = None
        for p in self.pairs:
            if p['sid'] != sid:
                continue
            a, b = p['railways']
            if (self._m(a, ra) and self._m(b, rb)) or (self._m(a, rb) and self._m(b, ra)):
                best = p['minutes'] if best is None else max(best, p['minutes'])
        return self.stations.get(sid, self.default) if best is None else best


def last(r):
    return r.split('→')[-1]


def first(r):
    return r.split('→')[0]


def main():
    tab = Table(os.path.join(ROOT, 'data/transfer_times.json'))
    allc, plans = [], []
    for stem, st, dr, cd, ca in PLANS:
        it = json.load(open(os.path.join(D, stem + '.json'), encoding='utf-8'))
        legs = it['legs']
        assert it['feasible'] and len(it['transfers']) == len(legs) - 1
        got = (it['start']['time'][-5:], it['end']['time'][-5:])
        plans.append({'plan': stem, 'set': st, 'dir': dr, 'claimed': [cd, ca], 'engine': list(got),
                      'default_transfer': it['flags']['default_transfer'], 'n_legs': len(legs),
                      'ridden_km': it.get('ridden_km'), 'overnight': it['overnight'].get('where')})
        for k, tr in enumerate(it['transfers']):
            a, b = legs[k], legs[k + 1]
            assert a['to'] == b['from'] == tr['sid'] and tr['wait_min'] == b['dep_abs'] - a['arr_abs']
            ra, rb = last(a['railway']), first(b['railway'])
            allc.append({'plan': stem, 'n': k + 1, 'sid': tr['sid'], 'arr': a['arr'], 'dep': b['dep'],
                         'wait': tr['wait_min'], 'ours': tab.get(tr['sid'], ra, rb), 'rail_in': ra, 'rail_out': rb,
                         'from': a['from'], 'to': b['to'], 'train_in': a['train'], 'train_out': b['train'],
                         'dest_in': a['dest'], 'dest_out': b['dest'], 'type_in': a['type'], 'type_out': b['type'],
                         'off_route': tr.get('off_route', False), 'tb_in': a.get('tb_part'), 'tb_out': b.get('tb_part'),
                         'allnight_station': tr['allnight_station'], 'arr_abs': a['arr_abs'], 'dep_abs': b['dep_abs']})
    dist = {}
    for c in allc:
        k = (c['sid'], c['rail_in'], c['rail_out'], c['from'], c['to'])
        d = dist.setdefault(k, {'sid': c['sid'], 'rail_in': c['rail_in'], 'rail_out': c['rail_out'], 'from': c['from'],
                                'to': c['to'], 'ours': c['ours'], 'min_wait': 10 ** 9, 'uses': []})
        d['min_wait'] = min(d['min_wait'], c['wait'])
        d['uses'].append({'plan': c['plan'], 'n': c['n'], 'arr': c['arr'][-5:], 'dep': c['dep'][-5:], 'wait': c['wait'],
                          'train_in': c['train_in'], 'train_out': c['train_out'], 'dest_in': c['dest_in'],
                          'dest_out': c['dest_out']})
    dl = sorted(dist.values(), key=lambda d: (d['min_wait'] - d['ours'], d['sid']))
    json.dump({'plans': plans, 'changes': allc}, open(os.path.join(D, 'changes.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    json.dump(dl, open(os.path.join(D, 'changes_distinct.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    for p in plans:
        cs = [c for c in allc if c['plan'] == p['plan']]
        below = [c for c in cs if c['wait'] < c['ours']]
        print(f"{p['plan']:20s} claimed {p['claimed'][0]}→{p['claimed'][1]}  engine {p['engine'][0]}→{p['engine'][1]}  "
              f"changes {len(cs)}  below ours {len(below)}  ≤2 min {sum(c['wait'] <= 2 for c in cs)}  "
              f"≤3 min {sum(c['wait'] <= 3 for c in cs)}  overnight {p['overnight']}")
    print(f'\n{len(allc)} changes, {len(dl)} distinct; distinct below our table: '
          f"{sum(d['min_wait'] < d['ours'] for d in dl)}\n")
    for d in dl:
        if d['min_wait'] >= d['ours']:
            continue
        ws = sorted({u['wait'] for u in d['uses']})
        print(f"{d['sid']:8s} {d['rail_in']:20s}→ {d['rail_out']:20s} ({d['from']}→·→{d['to']})  wait {ws}  ours {d['ours']}  "
              f"plans {len({u['plan'] for u in d['uses']})}")


if __name__ == '__main__':
    sys.exit(main())
