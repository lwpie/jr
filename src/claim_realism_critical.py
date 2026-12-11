#!/usr/bin/env python3
"""Claim check, realism part: which short changes does each claimed (first departure -> arrival) pair really need?

The itinerary an engine prints under "every change 2 minutes" is the earliest-arrival chain, so it takes the first
possible train everywhere, also where a later train would reach the same final arrival.  A 2-minute change in the
printed plan is therefore not automatically needed.  This script finds, per claimed pair, a most forgiving
transfer table under which the pair still holds (route mf002 + turn-backs 160-2-1@東京, 160-4-yoyogi@新宿, ordinary
trains, our timetable and overnight rule; boarding exactly the claimed first train):

  start : every change 2 minutes.  (For the 'Relaxed' pairs too: is the claimed arrival reachable at all?)
  FIT   : what a fit rider who knows the stations can do when nothing is late: 3 minutes for a change (stairs /
          concourse), and for the three long walks 東京 京葉線⇄any 12, 武蔵小杉 南武線⇄横須賀線/湘南新宿ライン 6,
          大宮 埼京・川越線⇄any 5 (the smallest values out/claim/realism.md classifies as 'tight but possible').
  loop  : take the itinerary under the current table; among its changes with fewer minutes than FIT at a unit not
          yet decided (unit = station, or one of the three long-walk pairs), pick the least plausible one (largest
          value in data/transfer_times.json, then earliest) and raise that unit to FIT; if the claimed arrival is
          then missed, give it the largest value below FIT that still works and report it as CRITICAL.
  The final itinerary is written to out/claim/realism/fit_<set>_<dir>_<HHMM>.json: every change in it has at least
  FIT minutes except at the critical units.  The critical set is one minimal set, not necessarily the only one.
  'single' = units that are critical on their own (raising only that unit, all else 2 minutes, loses the arrival).

Run:  .venv/bin/python -I src/claim_realism_critical.py     -> out/claim/realism/critical.json + fit_*.json
"""
import json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import schedule as S
import claim_realism_floor as F

ROOT = S.ROOT
D = os.path.join(ROOT, 'out/claim/realism')
LONGP = [('東京', ['Keiyo', '*'], 12), ('武蔵小杉', ['Nambu', 'Yokosuka|ShonanShinjuku'], 6),
         ('大宮', ['SaikyoKawagoe|Kawagoe', '*'], 5)]
FIT_ST = 3


def table(vals):
    """vals: {unit: minutes}; unit = station name or ('pair', index into LONGP)"""
    st = {u: v for u, v in vals.items() if isinstance(u, str)}
    pairs = [{'sid': LONGP[u[1]][0], 'railways': LONGP[u[1]][1], 'minutes': v}
             for u, v in vals.items() if not isinstance(u, str)]
    return {'default': 2, 'stations': st, 'pairs': pairs}


def unit_of(sid, ra, rb):
    for i, (s, (pa, pb), _) in enumerate(LONGP):
        if s != sid:
            continue
        A, B = set(pa.split('|')), set(pb.split('|'))
        m = lambda P, r: '*' in P or r in P
        if (m(A, ra) and m(B, rb)) or (m(A, rb) and m(B, ra)):
            return ('pair', i)
    return sid


def uname(u):
    return u if isinstance(u, str) else LONGP[u[1]][0] + ' ' + '⇄'.join(LONGP[u[1]][1])


def fit_of(u):
    return FIT_ST if isinstance(u, str) else LONGP[u[1]][2]


def main():
    import claims_input                       # local, hand-supplied table; clear message when missing
    claims = claims_input.load_claims(os.path.join(ROOT, 'data/work/claim/claims.json'))
    ours = S.Transfers(json.load(open(os.path.join(ROOT, 'data/transfer_times.json'), encoding='utf-8')))
    out = {'fit': {'station': FIT_ST, 'pairs': [list(p) for p in LONGP]}, 'pairs': [],
           'night_wait_extra': S.night_extra_of(F.args_for(False))}     # overnight-wait policy applied
    for dr, rev in (('rev', True), ('fwd', False)):
        args = F.args_for(rev)
        H, P0 = S.setup(args)

        def run(vals, d, full=False):
            P = S.Params(S.Transfers(table(vals)), P0.w_start, P0.w_end, P0.A)
            if not full:
                return S.search(H, P, S.pmin(d), latest_board=S.pmin(d))['best']
            return S.plan_search(H, P, S.pmin(d), latest_board=S.pmin(d)), P     # a plan: tie-break (rule 5)

        def itin(vals, d):
            res, P = run(vals, d, full=True)
            return S.build_itinerary(H, P, res, extra={'flags': dict(S.flags_dict(args), transfers='FIT-greedy')})

        for st in ('tight', 'relaxed'):
            for d, a in claims[st][dr]:
                tgt = S.pmin(a) + 1440
                base = run({}, d)
                rec = {'set': st, 'dir': dr, 'dep': d, 'claimed_arr': a,
                       'arr_every_change_2': F.hhmm(base), 'reachable_at_2': base is not None and base <= tgt}
                if not rec['reachable_at_2']:
                    out['pairs'].append(rec)
                    print(st, dr, d, a, 'NOT reachable even with 2 minutes everywhere:', F.hhmm(base), flush=True)
                    continue
                vals, crit, decided = {}, [], set()
                while True:
                    it = itin(vals, d)
                    cand = []
                    for k, tr in enumerate(it['transfers']):
                        la, lb = it['legs'][k], it['legs'][k + 1]
                        ra, rb = la['railway'].split('→')[-1], lb['railway'].split('→')[0]
                        u = unit_of(tr['sid'], ra, rb)
                        if u in decided or tr['wait_min'] >= fit_of(u):
                            continue
                        cand.append((-ours.get(tr['sid'], ra, rb), k, u))
                    if not cand:
                        break
                    u = min(cand)[2]
                    decided.add(u)
                    got = None
                    for v in range(fit_of(u), 2, -1):
                        r = run({**vals, u: v}, d)
                        if r is not None and r <= tgt:
                            got = v
                            break
                    if got:
                        vals[u] = got
                    if got != fit_of(u):
                        r1 = run({u: fit_of(u)}, d)
                        crit.append({'unit': uname(u), 'fit': fit_of(u), 'max_minutes_that_still_work': got or 2,
                                     'critical_on_its_own': r1 is None or r1 > tgt,
                                     'arr_if_only_this_unit_at_fit': F.hhmm(r1)})
                it['claim'] = {'set': st, 'dir': dr, 'dep': d, 'arr': a}
                it['fit_table'] = table(vals)
                fn = f"fit_{st}_{dr}_{d.replace(':', '')}.json"
                json.dump(it, open(os.path.join(D, fn), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
                short = []
                for k, tr in enumerate(it['transfers']):
                    la, lb = it['legs'][k], it['legs'][k + 1]
                    ra, rb = la['railway'].split('→')[-1], lb['railway'].split('→')[0]
                    u = unit_of(tr['sid'], ra, rb)
                    if tr['wait_min'] < fit_of(u):
                        short.append({'n': k + 1, 'sid': tr['sid'], 'arr': tr['arrive'][-5:], 'dep': tr['depart'][-5:],
                                      'wait': tr['wait_min'], 'fit': fit_of(u), 'rail_in': ra, 'rail_out': rb,
                                      'train_in': la['train'], 'train_out': lb['train']})
                rec.update({'critical': crit, 'arr_fit_greedy': it['end']['time'][-5:], 'file': fn,
                            'first_dep': it['start']['time'][-5:], 'changes_below_fit': short,
                            'n_changes': len(it['transfers']),
                            'min_wait': min(t['wait_min'] for t in it['transfers'])})
                out['pairs'].append(rec)
                print(st, dr, f'{d}→{a}', 'at 2:', F.hhmm(base), '| fit-greedy arrival', rec['arr_fit_greedy'],
                      '| critical:', ', '.join(f"{c['unit']}≤{c['max_minutes_that_still_work']}"
                                               f"{'' if c['critical_on_its_own'] else ' (jointly)'}" for c in crit)
                      or 'none', flush=True)
                for s in short:
                    print(f"      {s['sid']} {s['arr']}→{s['dep']} {s['wait']} min  {s['rail_in']} {s['train_in']} → "
                          f"{s['rail_out']} {s['train_out']}", flush=True)
    json.dump(out, open(os.path.join(D, 'critical.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    sys.exit(main())
