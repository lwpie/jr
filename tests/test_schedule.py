#!/usr/bin/env python3
"""Unit tests for src/schedule.py on synthetic mini-timetables.
Run: .venv/bin/python -I tests/test_schedule.py -v
"""
import os, sys, unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'src'))
import schedule as S  # noqa: E402

#   A - B - C - D - E      (route, 1.0 km each)
#        \ X /             off-route X: B-X 1.0, X-D 1.5  (B..D via X = 2.5 > 2.0 along the route)
#    B ---- D shortcut     only in NET_SC: B-D 1.5  (shorter than the route B-C-D)
SEGS = [('A', 'B', 10), ('B', 'C', 10), ('C', 'D', 10), ('D', 'E', 10), ('B', 'X', 10), ('X', 'D', 15)]
ROUTE = ['A', 'B', 'C', 'D', 'E']


def t(h):
    return S.pmin(h) if isinstance(h, str) else h


def rec(rid, stops, railway='R.Main', typ='JR-East.Local', nxt=(), prv=(), number=None):
    return {'id': rid, 'railway': railway, 'type': typ, 'number': number or rid, 'name': None,
            'direction': 'X', 'dest': stops[-1][0], 'next': list(nxt), 'prev': list(prv),
            'stops': [(s, t(a), t(d)) for s, a, d in stops]}


def run(records, segs=SEGS, route=ROUTE, reverse=False, start='04:00', tcfg=None, A=(), ws='25:15', we='28:15',
        days=((0, 'day0'),), latest_board=S.INF):
    net = S.Network(segs)
    rt = S.Route(route, net, 'test', reverse)
    H = S.Hops(rt, [(records, off, tag) for off, tag in days])
    tr = S.Transfers(tcfg or {'default': 4})
    P = S.Params(tr, S.pmin(ws), S.pmin(we), set(A))
    res = S.search(H, P, t(start), latest_board=latest_board)
    return H, P, res, S.build_itinerary(H, P, res)


class TestTransfers(unittest.TestCase):
    def base(self):
        return [rec('T1', [('A', '10:00', '10:00'), ('C', '10:10', '10:10')]),
                rec('T2', [('C', '10:13', '10:13'), ('E', '10:20', '10:20')]),
                rec('T3', [('C', '10:14', '10:14'), ('E', '10:22', '10:22')]),
                rec('T4', [('C', '10:16', '10:16'), ('E', '10:25', '10:25')], railway='R.Other')]

    def test_default_transfer(self):
        _, _, res, it = run(self.base())
        self.assertTrue(it['feasible'])
        self.assertEqual(it['end']['abs'], t('10:22'))          # T2 (3 min) is too tight, T3 (4 min) ok
        self.assertEqual([l['train'] for l in it['legs']], ['T1', 'T3'])
        self.assertEqual(it['transfers'][0]['buffer_min'], 0)

    def test_station_override(self):
        _, _, _, it = run(self.base(), tcfg={'default': 4, 'stations': {'C': 6}})
        self.assertEqual(it['end']['abs'], t('10:25'))

    def test_pair_override(self):
        cfg = {'default': 4, 'pairs': [{'sid': 'C', 'railways': ['Main', 'Other'], 'minutes': 9}]}
        recs = self.base()[:1] + self.base()[3:]                 # only T4 (R.Other) continues
        _, _, _, it = run(recs, tcfg=cfg)
        self.assertFalse(it['feasible'])                         # 6 min < 9
        cfg['pairs'][0]['minutes'] = 6
        _, _, _, it = run(recs, tcfg=cfg)
        self.assertTrue(it['feasible'])
        tr = S.Transfers({'default': 4, 'stations': {'C': 5},
                          'pairs': [{'sid': 'C', 'railways': ['Keiyo', '*'], 'minutes': 18}]})
        self.assertEqual(tr.get('C', 'JR-East.Yamanote', 'JR-East.Keiyo'), 18)
        self.assertEqual(tr.get('C', 'JR-East.Keiyo', 'JR-East.Yamanote'), 18)
        self.assertEqual(tr.get('C', 'JR-East.Yamanote', 'JR-East.Tokaido'), 5)
        self.assertEqual(S.Transfers({'default': 4}, scale=1.5).get('Z', 'a', 'b'), 6)

    def test_first_boarding_free(self):
        _, _, _, it = run([rec('T1', [('A', '04:00', '04:00'), ('E', '04:30', '04:30')])], start='04:00')
        self.assertTrue(it['feasible'])
        self.assertEqual(it['end']['abs'], t('04:30'))


class TestThroughAndGeometry(unittest.TestCase):
    def test_through_train_nt(self):
        recs = [rec('P1', [('A', '10:00', '10:00'), ('C', '10:10', '10:10')], railway='R.One', nxt=['P2'], number='9M'),
                rec('P2', [('C', '10:11', '10:11'), ('E', '10:20', '10:20')], railway='R.Two', prv=['P1'], number='9M')]
        _, _, _, it = run(recs)
        self.assertTrue(it['feasible'])
        self.assertEqual(it['n_legs'], 1)                        # 1 min at C is fine: stays on board
        self.assertEqual(it['legs'][0]['railway'], 'R.One→R.Two')
        # without the link the 1-minute connection is impossible
        recs[0]['next'], recs[1]['prev'] = [], []
        _, _, _, it = run(recs)
        self.assertFalse(it['feasible'])

    def test_through_link_needs_same_station(self):
        recs = [rec('P1', [('A', '10:00', '10:00'), ('C', '10:10', '10:10')], nxt=['P2']),
                rec('P2', [('D', '10:11', '10:11'), ('E', '10:20', '10:20')], prv=['P1'])]
        _, _, _, it = run(recs)
        self.assertFalse(it['feasible'])

    def test_rapid_skips(self):
        _, _, _, it = run([rec('R1', [('A', '10:00', '10:00'), ('C', '10:05', '10:06'), ('E', '10:12', '10:12')])])
        self.assertTrue(it['feasible'])
        self.assertEqual(it['n_legs'], 1)
        self.assertEqual(it['legs'][0]['n_stops'], 2)
        self.assertEqual(it['legs'][0]['km'], 4.0)

    def test_train_leaving_route(self):
        recs = [rec('L1', [('A', '10:00', '10:00'), ('B', '10:02', '10:02'), ('X', '10:04', '10:04'),
                           ('D', '10:07', '10:07'), ('E', '10:09', '10:09')]),
                rec('L2', [('B', '10:10', '10:10'), ('C', '10:12', '10:12'), ('D', '10:14', '10:14')]),
                rec('L3', [('D', '10:20', '10:20'), ('E', '10:22', '10:22')])]
        H, _, _, it = run(recs)
        self.assertEqual(it['end']['abs'], t('10:22'))
        self.assertEqual([l['train'] for l in it['legs']], ['L1', 'L2', 'L3'])
        # L1's D->E hop is usable in itself (boarding at D) but not reachable on board via X
        self.assertTrue(any(H.recs[H.rec[h]][0]['id'] == 'L1' and H.frm[h] == 3 for h in range(H.n)))

    def test_shortcut_and_backwards_unusable(self):
        segs = SEGS + [('B', 'D', 15)]
        recs = [rec('S1', [('A', '10:00', '10:00'), ('B', '10:02', '10:02'), ('D', '10:05', '10:05'),
                           ('E', '10:07', '10:07')]),
                rec('BK', [('A', '09:00', '09:00'), ('C', '09:05', '09:05'), ('B', '09:07', '09:07'),
                           ('E', '09:30', '09:30')])]
        H, _, _, it = run(recs, segs=segs)
        self.assertFalse(it['feasible'])
        hops = {(H.recs[H.rec[h]][0]['id'], H.frm[h], H.to[h]) for h in range(H.n)}
        self.assertEqual(hops, {('S1', 0, 1), ('S1', 3, 4), ('BK', 0, 2)})

    def test_ltdexp_excluded(self):
        recs = [rec('LX', [('A', '10:00', '10:00'), ('E', '10:10', '10:10')], typ='JR-East.LimitedExpress')]
        self.assertFalse(run(recs)[3]['feasible'])
        net = S.Network(SEGS)
        H = S.Hops(S.Route(ROUTE, net), [(recs, 0, 'd')], allow_ltdexp=True)
        self.assertEqual(H.n, 1)

    def test_reverse(self):
        recs = [rec('F', [('A', '10:00', '10:00'), ('E', '10:10', '10:10')]),
                rec('B', [('E', '11:00', '11:00'), ('C', '11:05', '11:05'), ('A', '11:10', '11:10')])]
        _, _, _, it = run(recs)
        self.assertEqual(it['legs'][0]['train'], 'F')
        _, _, _, it = run(recs, reverse=True)
        self.assertEqual((it['start']['sid'], it['end']['sid']), ('E', 'A'))
        self.assertEqual(it['legs'][0]['train'], 'B')
        self.assertEqual(it['end']['abs'], t('11:10'))
        self.assertEqual(it['direction'], 'reverse')


class TestOvernight(unittest.TestCase):
    # W = 25:15 .. 28:15 (01/01 01:15-04:15)
    def recs(self):
        return [rec('E1', [('A', '23:00', '23:00'), ('C', '23:30', '23:30')]),
                rec('M1', [('C', '29:00', '29:00'), ('E', '29:10', '29:10')])]

    def test_wait_at_allnight_station(self):
        _, _, _, it = run(self.recs(), A={'C'})
        self.assertTrue(it['feasible'])
        self.assertEqual(it['end']['abs'], t('29:10'))
        self.assertEqual(it['overnight']['where'], 'C')
        self.assertTrue(it['transfers'][0]['allnight_station'])

    def test_wait_at_closed_station(self):
        _, _, _, it = run(self.recs(), A=set())
        self.assertFalse(it['feasible'])
        H = S.Hops(S.Route(ROUTE, S.Network(SEGS)), [(self.recs(), 0, 'd')])
        P = S.Params(S.Transfers({'default': 4}), 1515, 1695, set())
        ex = S.explain(H, P, t('04:00'))
        self.assertEqual(ex['furthest_station'], 'C')
        self.assertIn('stranded', ex['diagnosis'][0])

    def test_two_label_subtlety(self):
        # early arrival at C (non-A) must not block a later, legal arrival after W_end
        recs = [rec('P', [('A', '22:50', '22:50'), ('B', '22:55', '22:55')]),
                rec('T1', [('B', '23:00', '23:00'), ('C', '23:30', '23:30')]),
                rec('T5', [('B', '28:16', '28:16'), ('C', '28:20', '28:20')]),
                rec('T6', [('C', '28:30', '28:30'), ('E', '28:40', '28:40')])]
        _, _, _, it = run(recs, A={'B'})
        self.assertTrue(it['feasible'])
        self.assertEqual(it['end']['abs'], t('28:40'))
        self.assertEqual([l['train'] for l in it['legs']], ['P', 'T5', 'T6'])
        self.assertEqual(it['overnight']['where'], 'B')
        # with only the early C arrival available the ride is impossible
        _, _, _, it = run(recs, A=set())
        self.assertFalse(it['feasible'])

    def test_wait_touching_window_and_inside(self):
        recs = [rec('P', [('A', '25:00', '25:00'), ('C', '25:05', '25:05')]),
                rec('Q', [('C', '25:15', '25:15'), ('E', '25:20', '25:20')]),     # ends exactly at W start: ok
                rec('Q2', [('C', '25:16', '25:16'), ('E', '25:19', '25:19')])]    # would wait into W: not ok
        _, _, _, it = run(recs, start='25:00')
        self.assertTrue(it['feasible'])
        self.assertEqual([l['train'] for l in it['legs']], ['P', 'Q'])

    def test_on_train_during_window(self):
        recs = [rec('N', [('A', '25:00', '25:00'), ('C', '26:30', '26:31'), ('E', '28:30', '28:30')])]
        _, _, _, it = run(recs, start='24:50')
        self.assertTrue(it['feasible'])
        self.assertEqual(it['overnight']['where'], 'on train')

    def test_two_days_and_latest_board(self):
        recs = [rec('D', [('A', '10:00', '10:00'), ('E', '10:30', '10:30')])]
        _, _, _, it = run(recs, start='11:00', days=((0, 'day0'), (1440, 'day1')))
        self.assertEqual(it['end']['abs'], 1440 + t('10:30'))
        _, _, _, it = run(recs, start='11:00', days=((0, 'day0'), (1440, 'day1')), latest_board=t('25:15'))
        self.assertFalse(it['feasible'])


if __name__ == '__main__':
    unittest.main()
