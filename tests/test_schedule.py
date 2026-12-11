#!/usr/bin/env python3
"""Unit tests for src/schedule.py on synthetic mini-timetables.
Run: .venv/bin/python -I tests/test_schedule.py -v
"""
import json, os, sys, unittest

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


class TestProfileExactDepartures(unittest.TestCase):
    """(2026-12-10, second round) profile / departures list EVERY feasible first departure.  A short-turn train leaves
    first (A 10:00 -> C 10:10, then the through train from C), the through train leaves later (A 10:05 -> E 10:30):
    both first departures reach E at 10:30.  The old profile (boarding allowed until the end of the window) found
    only 10:05 from the 10:00 start and dropped 10:00."""

    def setUp(self):
        recs = [rec('S1', [('A', '10:00', '10:00'), ('B', '10:05', '10:05'), ('C', '10:10', '10:10')]),
                rec('T2', [('A', '10:05', '10:05'), ('B', '10:10', '10:10'), ('C', '10:15', '10:15'),
                           ('D', '10:22', '10:22'), ('E', '10:30', '10:30')]),
                rec('U3', [('A', '10:40', '10:40'), ('E', '11:10', '11:10')])]
        self.H = S.Hops(S.Route(ROUTE, S.Network(SEGS), 'test'), [(recs, 0, 'day0')])
        self.P = S.Params(S.Transfers({'default': 4}), S.pmin('25:15'), S.pmin('28:15'), set())

    def test_profile(self):
        n_st, n_ok, pairs, pareto = S.profile(self.H, self.P, t('04:00'), t('16:00'), jobs=1)
        self.assertEqual(n_st, 3)
        self.assertEqual(pairs, [(t('10:00'), t('10:30')), (t('10:05'), t('10:30')), (t('10:40'), t('11:10'))])
        self.assertEqual(n_ok, 3)
        self.assertEqual(pareto, [(t('10:05'), t('10:30')), (t('10:40'), t('11:10'))])   # 10:00 is dominated

    def test_departures(self):
        D = S.departures(self.H, self.P, t('04:00'), t('16:00'), jobs=1)
        self.assertEqual([(p['start']['abs'], p['end']['abs']) for p in D['plans']],
                         [(t('10:00'), t('10:30')), (t('10:05'), t('10:30')), (t('10:40'), t('11:10'))])
        self.assertEqual([p['train'] for p in D['plans'][0]['legs']], ['S1', 'T2'])
        self.assertEqual([p['pareto'] for p in D['plans']], [False, True, True])
        self.assertEqual([(x['dep_abs'], x['arr_abs']) for x in D['pareto']],
                         [(t('10:05'), t('10:30')), (t('10:40'), t('11:10'))])


class TestRailwayHopVia(unittest.TestCase):
    """(2026-12-10) a non-stop hop whose real path depends on the railway (HOP_VIA_RAILWAY)"""

    def setUp(self):
        self.saved = dict(S.HOP_VIA_RAILWAY)

    def tearDown(self):
        S.HOP_VIA_RAILWAY.clear()
        S.HOP_VIA_RAILWAY.update(self.saved)

    def test_synthetic(self):
        # R.Conn trains run B -> D over the connecting track via X (2.5 km), R.Main trains via C (2.0 km = shortest)
        S.HOP_VIA_RAILWAY.clear()
        S.HOP_VIA_RAILWAY[('R.Conn', 'D', 'B')] = ('D', 'X', 'B')      # stored the other way round: both directions
        via_x = ['A', 'B', 'X', 'D', 'E']
        recs = [rec('CN', [('A', '10:00', '10:00'), ('B', '10:02', '10:02'), ('D', '10:06', '10:06'),
                           ('E', '10:08', '10:08')], railway='R.Conn'),
                rec('MN', [('A', '11:00', '11:00'), ('B', '11:02', '11:02'), ('D', '11:05', '11:05'),
                           ('E', '11:07', '11:07')], railway='R.Main')]
        net = S.Network(SEGS)
        self.assertEqual(net.via('B', 'D', 'R.Conn'), ['B', 'X', 'D'])
        self.assertEqual(net.via('D', 'B', 'R.Conn'), ['D', 'X', 'B'])
        self.assertIsNone(net.via('B', 'D'))                            # no railway: rule 1 as before
        self.assertIsNone(net.via('B', 'D', 'R.Main'))
        _, _, _, it = run(recs, route=via_x)
        self.assertEqual([l['train'] for l in it['legs']], ['CN'])
        _, _, _, it = run(recs)                                         # A-B-C-D-E: only the R.Main train
        self.assertEqual([l['train'] for l in it['legs']], ['MN'])
        for route, rw, want in ((via_x, 'R.Conn', (1, 3)), (via_x, 'R.Main', None), (ROUTE, 'R.Conn', None),
                                (ROUTE, 'R.Main', (1, 3)), (ROUTE, None, (1, 3))):
            rt = S.Route(route, net)
            self.assertEqual(rt.usable('B', 'D', rw), want, (route, rw))
            self.assertEqual([h[:2] for h in rt.interps('B', 'D', rw)], [want] if want else [], (route, rw))

    @unittest.skipUnless(os.path.exists(os.path.join(S.PQ, 'tokyo_segments.parquet')), 'needs data/parquet')
    def test_omiya_connecting_tracks(self):
        """しもうさ号 / むさしの号 from 大宮 count as via 浦和・南浦和 (tariff path, research/rules.md R15), the 埼京線
        between the same stations runs via 与野本町"""
        net = S.load_network()
        tariff = ['大宮', 'さいたま新都心', '与野', '北浦和', '浦和', '南浦和', '武蔵浦和', '西浦和', '北朝霞', '新座']
        saikyo = ['大宮', '北与野', '与野本町', '南与野', '中浦和', '武蔵浦和', '西浦和', '北朝霞', '新座']
        shimousa, musashino = 'JR-East.MusashinoNishiUrawaBranch', 'JR-East.MusashinoOmiyaBranch'
        saikyo_rw = 'JR-East.SaikyoKawagoe'
        cases = [(shimousa, '武蔵浦和', True), (musashino, '北朝霞', True), (saikyo_rw, '武蔵浦和', False)]
        for rw, y, on_tariff in cases:
            for route, want in ((tariff, on_tariff), (saikyo, not on_tariff)):
                for reverse in (False, True):
                    rt = S.Route(route, net, 'omiya', reverse)
                    a, b = ('大宮', y) if not reverse else (y, '大宮')
                    self.assertEqual(rt.usable(a, b, rw) is not None, want, (rw, route[1], reverse))
                    self.assertEqual(bool(rt.interps(a, b, rw)), want, (rw, route[1], reverse))
        self.assertEqual(sum(net.adj[p][q] for p, q in zip(tariff, tariff[1:7])), 97)     # 9.7 km
        self.assertEqual(sum(net.adj[p][q] for p, q in zip(tariff, tariff[1:9])), 167)    # 16.7 km
        # whole searches: the trains are boarded at 大宮 and ridden non-stop
        recs = [rec('903E', [('大宮', '10:00', '10:00'), ('武蔵浦和', '10:14', '10:15'), ('南浦和', '10:18', '10:18')],
                    railway=shimousa),
                rec('2622M', [('大宮', '11:00', '11:00'), ('北朝霞', '11:20', '11:20')], railway=musashino),
                rec('L', [('北朝霞', '12:00', '12:00'), ('新座', '12:03', '12:03')], railway='JR-East.Musashino'),
                rec('S', [('大宮', '09:00', '09:00'), ('武蔵浦和', '09:12', '09:12')], railway=saikyo_rw),
                rec('L2', [('武蔵浦和', '09:30', '09:30'), ('西浦和', '09:33', '09:33'), ('北朝霞', '09:36', '09:36'),
                           ('新座', '09:39', '09:39')], railway='JR-East.Musashino')]
        for route, legs in ((tariff, ['2622M', 'L']), (saikyo, ['S', 'L2'])):
            rt = S.Route(route, net, 'omiya')
            H = S.Hops(rt, [(recs, 0, 'day0')])
            P = S.Params(S.Transfers({'default': 4}), S.pmin('25:15'), S.pmin('28:15'), set())
            it = S.build_itinerary(H, P, S.search(H, P, t('08:00')))
            self.assertEqual([l['train'] for l in it['legs']], legs, route[1])
            self.assertEqual(it['total_km'], round(rt.cum[-1] / 10, 1))
        # 903E: 大宮 -> 武蔵浦和 on the tariff route, never 武蔵浦和 -> 南浦和 (backwards); on the 埼京線 route not at all
        H = S.Hops(S.Route(tariff, net, 'omiya'), [(recs[:1], 0, 'day0')])
        self.assertEqual([(tariff[H.frm[h]], tariff[H.to[h]]) for h in range(H.n)], [('大宮', '武蔵浦和')])
        self.assertEqual(S.Hops(S.Route(saikyo, net, 'omiya'), [(recs[:1], 0, 'day0')]).n, 0)


HAS_NET = os.path.exists(os.path.join(S.PQ, 'tokyo_segments.parquet'))


class TestNightWaitPolicy(unittest.TestCase):
    """overnight-wait policy (2026-12-11): data/night_wait_extra.json adds stations outside JR's announced all-night
    sections (拝島 by default) to the all-night set A; flags.night_wait_extra records the applied list."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.night = os.path.join(self.tmp.name, 'night.json')
        with open(self.night, 'w', encoding='utf-8') as f:
            json.dump({'allnight_stations': ['東京', '立川'], 'trains': [], 'replacements': [], 'cancellations': []}, f)

    def tearDown(self):
        self.tmp.cleanup()

    def policy(self, entries, name='policy.json'):
        p = os.path.join(self.tmp.name, name)
        with open(p, 'w', encoding='utf-8') as f:
            json.dump({'_doc': 'test', 'stations': entries}, f, ensure_ascii=False)
        return p

    def test_policy_file(self):
        p = self.policy([{'station': '拝島', 'enabled': True}, {'station': '青梅', 'enabled': False},
                         {'station': '福生', 'enabled': True}])
        self.assertEqual(S.night_wait_extra(p), ['拝島', '福生'])
        self.assertEqual(S.night_wait_extra(os.path.join(self.tmp.name, 'missing.json')), [])
        with self.assertRaises(ValueError):
            S.night_wait_extra(self.policy([{'station': '拝島', 'enabled': 'yes'}], 'bad1.json'))
        with self.assertRaises(ValueError):
            S.night_wait_extra(self.policy([{'station': '拝島', 'enabled': True},
                                            {'station': '拝島', 'enabled': False}], 'bad2.json'))
        # the tree's own policy file: 拝島 listed (enabled in the main tree, disabled in variants/strict)
        with open(S.DEF_NIGHT_EXTRA, encoding='utf-8') as f:
            d = json.load(f)
        self.assertIn('拝島', [e['station'] for e in d['stations']])
        self.assertEqual(S.night_wait_extra(), sorted(e['station'] for e in d['stations'] if e['enabled']))

    @unittest.skipUnless(HAS_NET, 'network parquet missing')
    def test_load_night_on_off_list(self):
        _, A, _ = S.load_night(self.night)                          # 'policy' (default)
        self.assertEqual(A.extra, S.night_wait_extra())
        self.assertEqual(set(A), {'東京', '立川'} | set(S.night_wait_extra()))
        _, A, _ = S.load_night(self.night, extra=None)
        self.assertEqual((set(A), A.extra), ({'東京', '立川'}, []))
        recs, A, cancels = S.load_night(self.night, extra=['拝島'])
        self.assertEqual((set(A), A.extra, recs, cancels), ({'東京', '立川', '拝島'}, ['拝島'], [], []))
        _, A, _ = S.load_night(self.night, extra=[])
        self.assertEqual((set(A), A.extra), ({'東京', '立川'}, []))
        # Params keeps the marker (also through pickling, for the multiprocessing pools)
        import pickle
        P = S.Params(S.Transfers({'default': 4}), 1515, 1695, S.load_night(self.night, extra=['拝島'])[1])
        self.assertEqual((P.extra, pickle.loads(pickle.dumps(P.A)).extra), (frozenset({'拝島'}), ['拝島']))
        self.assertEqual(S.scaled(P, 2.0).extra, frozenset({'拝島'}))

    @unittest.skipUnless(HAS_NET, 'network parquet missing')
    def test_load_night_errors(self):
        with self.assertRaisesRegex(ValueError, 'unknown to the network'):
            S.load_night(self.night, extra=['どこでもない駅'])
        with self.assertRaisesRegex(ValueError, 'already all-night stations'):
            S.load_night(self.night, extra=['立川'])
        with self.assertRaises(ValueError):
            S.load_night(self.night, extra='拝島')                 # a bare string is not a list

    # 立川 (announced) - 拝島 (policy) - 東福生: arrive 拝島 04:10 on 1/1 (inside W), leave on the 05:01 train
    NET = [('立川', '拝島', 70), ('拝島', '東福生', 20)]
    R = ['立川', '拝島', '東福生']

    def haijima(self, A, extra=None):
        recs = [rec('9545M', [('立川', '27:59', '27:59'), ('拝島', '28:10', '28:10')], railway='JR-East.Ome'),
                rec('H1', [('拝島', '29:01', '29:01'), ('東福生', '29:05', '29:05')], railway='JR-East.Hachiko')]
        H = S.Hops(S.Route(self.R, S.Network(self.NET), 'haijima'), [(recs, 0, 'day0')])
        P = S.Params(S.Transfers({'default': 4}), 1515, 1695, A, extra)
        return H, P, S.build_itinerary(H, P, S.search(H, P, t('27:00')))

    def test_plan_needs_wait_at_haijima(self):
        A = S.NightSet({'立川', '東京', '拝島'}, ['拝島'])
        H, P, it = self.haijima(A)
        self.assertTrue(it['feasible'])
        self.assertEqual(it['end']['abs'], t('29:05'))
        tr = it['transfers'][0]
        self.assertEqual((tr['sid'], tr['allnight_station'], tr['night_extra_station']), ('拝島', True, True))
        self.assertEqual((it['overnight']['where'], it['overnight']['night_extra_station']), ('拝島', True))
        self.assertTrue(it['overnight']['pieces'][-1]['night_extra_station'])
        ex = S.explain(H, P, t('27:00'))
        self.assertTrue(ex['feasible'])
        # strict (no extra station): refused, and the output has no night_extra_* keys at all (as before)
        H, P, it = self.haijima(S.NightSet({'立川', '東京'}))
        self.assertFalse(it['feasible'])
        ex = S.explain(H, P, t('27:00'))
        self.assertEqual(ex['furthest_station'], '拝島')
        self.assertIn('stranded', ex['diagnosis'][0])
        self.assertNotIn('furthest_is_night_extra_station', ex)
        # an announced all-night station: allowed, no extra marker key when no extra station applies
        _, _, it = self.haijima(S.NightSet({'拝島'}))
        self.assertTrue(it['feasible'])
        self.assertNotIn('night_extra_station', it['transfers'][0])
        self.assertNotIn('night_extra_station', it['overnight'])
        # a plain set + explicit extra list marks the same
        _, P, it = self.haijima({'拝島', '立川'}, extra=['拝島'])
        self.assertTrue(it['transfers'][0]['night_extra_station'])

    def test_markdown_marks(self):
        A = S.NightSet({'立川', '拝島'}, ['拝島'])
        H, P, _ = self.haijima(A)
        it = S.plan_for(H, P, t('27:59'))
        md = '\n'.join(S.render_plan(it, 'x'))
        self.assertIn('拝島 ☆', md)
        self.assertIn('☆ = waiting in W allowed', md)
        _, P2, _ = self.haijima(S.NightSet({'立川', '拝島'}))
        md2 = '\n'.join(S.render_plan(S.plan_for(H, P2, t('27:59')), 'x'))
        self.assertNotIn('☆', md2)
        self.assertIn('拝島 ★', md2)

    def test_flags_recorded(self):
        import argparse
        base = dict(calendar='SaturdayHoliday', days=2, no_allnight=False, allow_ltdexp=False, ltdexp=None,
                    min_transfer_scale=1.0, default_transfer=None, w_start='25:15', w_end='28:15',
                    allnight=self.night, transfers=S.DEF_TRANSFERS)
        f = S.flags_dict(argparse.Namespace(**base))
        self.assertEqual(f['night_wait_extra'], S.night_wait_extra())
        self.assertEqual(S.flags_dict(argparse.Namespace(**base, no_night_extra=True))['night_wait_extra'], [])
        self.assertEqual(S.flags_dict(argparse.Namespace(**dict(base, no_allnight=True)))['night_wait_extra'], [])
        p = self.policy([{'station': '福生', 'enabled': True}, {'station': '拝島', 'enabled': False}])
        self.assertEqual(S.flags_dict(argparse.Namespace(**base, night_extra=p))['night_wait_extra'], ['福生'])
        # the key is present even when the list is empty, and nothing else changes
        g = S.flags_dict(argparse.Namespace(**base, no_night_extra=True))
        self.assertEqual(set(f) ^ set(g), set())
        self.assertEqual({k: v for k, v in f.items() if k != 'night_wait_extra'},
                         {k: v for k, v in g.items() if k != 'night_wait_extra'})


class TestNightTieBreak(unittest.TestCase):
    """the tie-break of the overnight-wait policy (rule 5, schedule.plan_search): FULL decides the arrival; the plan
    is the STRICT one when it is as fast, else the one of the largest threshold tau in (w_start, w_end) that keeps
    the arrival (waits at an extra station only allowed if they end by w_start or start at tau or later), else FULL"""
    WS, WE = 1515, 1695

    def setup(self, recs, route, segs, A, extra, tb=None):
        H = S.Hops(S.Route(route, S.Network(segs), 'tie', tb=tb), [(recs, 0, 'day0')])
        P = S.Params(S.Transfers({'default': 4}), self.WS, self.WE, S.NightSet(set(A) | set(extra), extra))
        return H, P

    # Q - 立川 (announced) - 拝島 (policy) - 東福生
    NET = [('Q', '立川', 30), ('立川', '拝島', 70), ('拝島', '東福生', 20)]
    R = ['Q', '立川', '拝島', '東福生']

    def haijima(self, late_arr='28:10', early=True, final='29:01'):
        recs = [rec('Q1', [('Q', '23:00', '23:00'), ('立川', '23:20', '23:20')], railway='R.Chuo')]
        if early:            # 立川 23:30 -> 拝島 24:00: FULL waits at 拝島 from 24:00 (largest slack)
            recs.append(rec('E1', [('立川', '23:30', '23:30'), ('拝島', '24:00', '24:00')], railway='R.Ome'))
        if late_arr:         # 9545M-like: 立川 27:59 -> 拝島 late_arr
            recs.append(rec('9545M', [('立川', '27:59', '27:59'), ('拝島', late_arr, late_arr)], railway='R.Ome'))
        recs.append(rec('H1', [('拝島', final, final), ('東福生', '29:05', '29:05')], railway='R.Hachiko'))
        return self.setup(recs, self.R, self.NET, {'立川'}, ['拝島'])

    def legs(self, it):
        return [(l['train'], l['from'], l['dep'], l['to'], l['arr']) for l in it['legs']]

    def test_no_extra_in_force_unchanged(self):
        H, P = self.haijima()
        P0 = S.Params(P.transfers, self.WS, self.WE, S.NightSet({'立川', '拝島'}))       # 拝島 announced
        r0, r1 = S.search(H, P0, t('22:00')), S.plan_search(H, P0, t('22:00'))
        self.assertIs(type(r1), dict)
        self.assertNotIn('night_extra', r1)
        self.assertEqual((r0['best'], r0['besth'], r0['par']), (r1['best'], r1['besth'], r1['par']))
        it = S.build_itinerary(H, P0, r1)
        self.assertFalse([k for k in it if k.startswith('night_extra')])
        self.assertNotIn('Overnight-wait policy', S.render_itinerary(it))

    def test_no_extra_station_on_route(self):
        recs = [rec('T1', [('A', '23:00', '23:00'), ('C', '24:00', '24:00')]),
                rec('T2', [('C', '29:00', '29:00'), ('E', '29:10', '29:10')])]
        H, P = self.setup(recs, ROUTE, SEGS, {'C'}, ['拝島'])
        res = S.plan_search(H, P, t('22:00'))
        self.assertEqual(res['night_extra']['mode'], 'none')
        it = S.build_itinerary(H, P, res)
        self.assertEqual((it['night_extra_mode'], it['night_extra_use']), ('none', []))
        self.assertNotIn('night_extra_from', it)
        self.assertIn('mode none', S.render_itinerary(it))

    def test_strict_equal(self):
        H, P = self.haijima(late_arr='28:20')            # arrives after w_end: strict reading as fast
        full = S.build_itinerary(H, P, S.search(H, P, t('22:00')))
        self.assertEqual(full['night_extra_use'][0]['arr_abs'], t('24:00'))      # FULL itself waits from 24:00
        res = S.plan_search(H, P, t('22:00'))
        it = S.build_itinerary(H, P, res)
        self.assertEqual((it['night_extra_mode'], it['night_extra_use']), ('strict-equal', []))
        self.assertEqual(it['end']['abs'], full['end']['abs'])
        self.assertIn(('9545M', '立川', '01/01 03:59', '拝島', '01/01 04:20'), self.legs(it))
        # identical to the strict reading (the extra station not in A at all)
        Ps = S.Params(P.transfers, self.WS, self.WE, S.NightSet({'立川'}))
        st = S.build_itinerary(H, Ps, S.plan_search(H, Ps, t('22:00')))
        self.assertEqual(self.legs(st), self.legs(it))
        pol = ('night_extra_station', 'allnight_station')          # A-dependent marks
        self.assertEqual([{k: v for k, v in x.items() if k not in pol} for x in st['transfers']],
                         [{k: v for k, v in x.items() if k not in pol} for x in it['transfers']])

    def test_threshold_found(self):
        H, P = self.haijima()
        full = S.search(H, P, t('22:00'))
        self.assertIsNone(S.search(H, P, t('22:00'), tau=self.WE)['best'])       # strict: infeasible
        res = S.plan_search(H, P, t('22:00'))
        self.assertEqual(res['best'], full['best'])
        self.assertEqual((res['night_extra']['mode'], res['night_extra']['from']), ('from', t('28:10')))
        it = S.build_itinerary(H, P, res)
        self.assertEqual((it['night_extra_mode'], it['night_extra_from'], it['night_extra_from_abs']),
                         ('from', '01/01 04:10', t('28:10')))
        self.assertEqual(it['night_extra_use'], [{'station': '拝島', 'arr': '01/01 04:10', 'dep': '01/01 05:01',
                                                  'arr_abs': t('28:10'), 'dep_abs': t('29:01'),
                                                  'minutes_inside_W': 5}])
        self.assertIn(('9545M', '立川', '01/01 03:59', '拝島', '01/01 04:10'), self.legs(it))
        self.assertIn('mode from 01/01 04:10', S.render_itinerary(it))
        # the plan of plan_for / departures is the selected one; the miss analysis keeps the FULL rule
        p = S.plan_for(H, P, t('23:00'))
        self.assertEqual((p['night_extra_mode'], self.legs(p)), ('from', self.legs(it)))
        tr = p['transfers'][-1]
        self.assertEqual(tr['sid'], '拝島')
        self.assertTrue(tr['critical'])
        tr1 = p['transfers'][0]                             # 立川: missing 9545M -> no other way (FULL)
        self.assertEqual(tr1['sid'], '立川')
        D = S.departures(H, P, t('22:00'), t('23:30'), jobs=1)
        self.assertEqual([x['night_extra_mode'] for x in D['plans']], ['from'])
        md = S.render_departures_md(dict(D, flags={'night_wait_extra': ['拝島']}))
        self.assertEqual(md.count('Overnight-wait policy (tie-break): mode from 01/01 04:10'), 1)

    def test_monotone_in_tau(self):
        H, P = self.haijima()
        full = S.search(H, P, t('22:00'))['best']
        arrs = [S.search(H, P, t('22:00'), tau=x)['best'] for x in range(self.WS + 1, self.WE)]
        key = [INF_ if a is None else a for a in arrs]
        self.assertEqual(key, sorted(key))
        ok = [x for x, a in zip(range(self.WS + 1, self.WE), arrs) if a == full]
        self.assertEqual(max(ok), t('28:10'))
        self.assertEqual(ok, list(range(self.WS + 1, t('28:10') + 1)))

    def test_full_only(self):
        H, P = self.haijima(late_arr=None)                # only the 24:00 arrival: the wait spans w_start
        res = S.plan_search(H, P, t('22:00'))
        it = S.build_itinerary(H, P, res)
        self.assertEqual(it['night_extra_mode'], 'full')
        self.assertNotIn('night_extra_from', it)
        self.assertEqual([(u['station'], u['minutes_inside_W']) for u in it['night_extra_use']], [('拝島', 180)])
        self.assertEqual(it['end']['abs'], t('29:05'))
        self.assertIsNone(S.search(H, P, t('22:00'), tau=self.WS + 1)['best'])

    def test_two_extra_stations(self):
        # Q - 拝島 - 東福生 - 牛浜, 拝島 and 東福生 both policy stations; the later chain needs tau <= 27:50
        net = [('Q', '拝島', 30), ('拝島', '東福生', 20), ('東福生', '牛浜', 20)]
        recs = [rec('A1', [('Q', '23:00', '23:00'), ('拝島', '23:30', '23:30')]),
                rec('A2', [('Q', '27:40', '27:40'), ('拝島', '27:50', '27:50')]),
                rec('B1', [('拝島', '24:10', '24:10'), ('東福生', '24:15', '24:15')], railway='R.B'),
                rec('B2', [('拝島', '28:00', '28:00'), ('東福生', '28:05', '28:05')], railway='R.B'),
                rec('C1', [('東福生', '29:30', '29:30'), ('牛浜', '29:35', '29:35')], railway='R.C')]
        H, P = self.setup(recs, ['Q', '拝島', '東福生', '牛浜'], net, set(), ['拝島', '東福生'])
        full = S.build_itinerary(H, P, S.search(H, P, t('22:00')))
        res = S.plan_search(H, P, t('22:00'))
        it = S.build_itinerary(H, P, res)
        self.assertEqual(it['end']['abs'], full['end']['abs'])
        self.assertEqual((it['night_extra_mode'], it['night_extra_from_abs']), ('from', t('27:50')))
        self.assertEqual([(u['station'], u['arr_abs'], u['dep_abs'], u['minutes_inside_W'])
                          for u in it['night_extra_use']],
                         [('拝島', t('27:50'), t('28:00'), 10), ('東福生', t('28:05'), t('29:30'), 10)])
        self.assertEqual([l['train'] for l in it['legs']], ['A2', 'B2', 'C1'])

    def test_turnback_route(self):
        # route A..D with the excursion J -> Y (apex, a policy station off the route); the turn at Y spans W
        net = [('A', 'B', 10), ('B', 'J', 10), ('J', 'C', 10), ('C', 'D', 10), ('J', 'Y', 10), ('Y', 'Z', 10)]
        rl = {'rules': [{'id': 'rule-t1', 'article': 'test', 'kind': 'any', 'grade': 'a',
                         'instances': [{'iid': 't1', 'pattern': ['B', 'J', 'C'], 'junction': 'J',
                                        'section': ['J', 'Y', 'Z'], 'turn_at': 'any'}]}]}
        recs = [rec('L1', [('A', '23:00', '23:00'), ('J', '23:10', '23:10'), ('Y', '23:15', '23:15')]),
                rec('L1b', [('A', '27:50', '27:50'), ('J', '28:00', '28:00'), ('Y', '28:05', '28:05')]),
                rec('L2', [('Y', '29:00', '29:00'), ('C', '29:10', '29:10'), ('D', '29:15', '29:15')],
                    railway='R.Branch')]
        H, P = self.setup(recs, ['A', 'B', 'J', 'C', 'D'], net, set(), ['Y'],
                          tb=S.TBConfig('a', 'forbid', rl))
        full = S.build_itinerary(H, P, S.search(H, P, t('22:00')))
        self.assertEqual([u['arr_abs'] for u in full['night_extra_use']], [t('23:15')])
        it = S.build_itinerary(H, P, S.plan_search(H, P, t('22:00')))
        self.assertEqual(it['end']['abs'], full['end']['abs'])
        self.assertEqual((it['night_extra_mode'], it['night_extra_from_abs']), ('from', t('28:05')))
        self.assertEqual([(l['train'], l['tb_part']) for l in it['legs']], [('L1b', 'out'), ('L2', 'back')])
        self.assertEqual([(u['station'], u['minutes_inside_W']) for u in it['night_extra_use']], [('Y', 10)])
        self.assertTrue(it['transfers'][0]['off_route'])

    def test_init_wait(self):
        # an init search (standing at 拝島 since 24:00 / since 28:10): the initial wait counts like a transfer
        H, P = self.haijima()
        i = H.route.R.index('拝島')
        r = S.plan_search(H, P, t('24:00'), init=(i, t('24:00'), 'R.Ome'))
        self.assertEqual(r['night_extra']['mode'], 'full')
        it = S.build_itinerary(H, P, r)
        self.assertEqual([(u['arr_abs'], u['dep_abs']) for u in it['night_extra_use']], [(t('24:00'), t('29:01'))])
        r = S.plan_search(H, P, t('28:10'), init=(i, t('28:10'), 'R.Ome'))
        self.assertEqual((r['night_extra']['mode'], r['night_extra']['from']), ('from', t('28:10')))


INF_ = S.INF


if __name__ == '__main__':
    unittest.main()
