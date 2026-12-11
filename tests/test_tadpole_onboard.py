#!/usr/bin/env python3
"""Unit tests for the stay-on-board reading of src/variant_tadpole_turnback.py (augment / virtual twin B' of the
final station) on synthetic mini-timetables.  Each case compares
  old: prefix A .. n scheduled, then n -> B with an ordinary change of train at n (the published method), and
  new: the engine on the augmented walk A .. n, B' (staying on board through n allowed).
Run: .venv/bin/python -I tests/test_tadpole_onboard.py -v
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))
import schedule as S  # noqa: E402
import variant_tadpole_turnback as V  # noqa: E402

#   A - B - m1 - m2 - n - B        a "6の字": the route passes B, then returns to B from n (B - n is the last section)
#   lengths (km10): A-B 10, B-m1 10, m1-m2 10, m2-n 5, n-B 5   ->  dist(m2, B) = 10 via n; dist(m1, B) = 10 direct
SEGS = [('A', 'B', 10), ('B', 'm1', 10), ('m1', 'm2', 10), ('m2', 'n', 5), ('n', 'B', 5)]
PREFIX = ['A', 'B', 'm1', 'm2', 'n']
TR = {'default': 3}


def rec(rid, stops, nxt=(), prv=()):
    return {'id': rid, 'railway': 'R.Loop', 'type': 'JR-East.Local', 'number': rid, 'name': None, 'direction': 'X',
            'dest': stops[-1][0], 'next': list(nxt), 'prev': list(prv), 'stops': [tuple(s) for s in stops]}


def params():
    return S.Params(S.Transfers(TR), S.pmin('25:15'), S.pmin('28:15'), set())


def old_method(records, start):
    """prefix earliest arrival at n, then n -> B with a change of train (init label at n)"""
    net = S.Network(SEGS)
    P = params()
    H = S.Hops(S.Route(PREFIX, net, 'prefix'), [(records, 0, 'day0')])
    res = S.search(H, P, start, latest_board=start)
    if res['best'] is None:
        return None
    rail = H.rail[res['besth']]
    H2 = S.Hops(S.Route(['n', 'B'], net, 'last'), [(records, 0, 'day0')])
    return S.search(H2, P, res['best'], init=(0, res['best'], rail))['best']


def new_method(records, start):
    net2, ds2, walk, bv, _n = V.augment(S.Network(SEGS), [(records, 0, 'day0')], PREFIX, 'B')
    H = S.Hops(S.Route(walk, net2, 'walk'), ds2)
    res = S.search(H, params(), start, latest_board=start)
    return res['best'], (S.build_itinerary(H, params(), res) if res['best'] is not None else None)


T3 = rec('T3', [('n', 650, 650), ('B', 655, 655)])          # the next ordinary train n -> B


class TestOnBoard(unittest.TestCase):
    def test_stay_on_board_beats_change(self):
        # T1 calls at n 612/613 and continues to B 617; a change at n needs 3 min -> only T3 (655)
        T1 = rec('T1', [('A', 600, 600), ('B', 603, 603), ('m1', 606, 606), ('m2', 609, 609), ('n', 612, 613),
                        ('B', 617, 617)])
        recs = [T1, T3]
        self.assertEqual(old_method(recs, 600), 655)
        best, it = new_method(recs, 600)
        self.assertEqual(best, 617)
        self.assertEqual(len(it['legs']), 1)                  # one train from A to the final B
        self.assertEqual(V.strip_clone(it['legs'][0]['train_id']), 'T1')

    def test_through_train_only_if_boarded_before_n(self):
        # rider at m2 at 609 (T0).  T3b reaches n first (614); T2 leaves m2 613, calls at n 616 and runs to B 620.
        # At n the change 614 -> 616 is 2 < 3 min, so T2 can be used only by boarding it at m2.
        T0 = rec('T0', [('A', 600, 600), ('B', 603, 603), ('m1', 606, 606), ('m2', 609, 609)])
        T3b = rec('T3b', [('m2', 612, 612), ('n', 614, 614)])
        T2 = rec('T2', [('m2', 613, 613), ('n', 616, 616), ('B', 620, 620)])
        T4 = rec('T4', [('n', 700, 700), ('B', 705, 705)])
        recs = [T0, T3b, T2, T4]
        self.assertEqual(old_method(recs, 600), 705)
        best, it = new_method(recs, 600)
        self.assertEqual(best, 620)
        self.assertEqual([V.strip_clone(l['train_id']) for l in it['legs']], ['T0', 'T2'])
        self.assertEqual(it['legs'][1]['from'], 'm2')
        # standing at n since 614, T2 cannot be boarded there
        net2, ds2, walk, bv, _n = V.augment(S.Network(SEGS), [(recs, 0, 'day0')], PREFIX, 'B')
        H = S.Hops(S.Route(walk, net2, 'walk'), ds2)
        self.assertEqual(S.search(H, params(), 614, init=(walk.index('n'), 614, 'R.Loop'))['best'], 705)

    def test_change_at_n_is_better(self):
        # T1 waits at n until 640 (B 645); T5 leaves n 616 (B 620): the change 612 -> 616 (4 >= 3 min) wins
        T1 = rec('T1', [('A', 600, 600), ('B', 603, 603), ('m1', 606, 606), ('m2', 609, 609), ('n', 612, 640),
                        ('B', 645, 645)])
        T5 = rec('T5', [('n', 616, 616), ('B', 620, 620)])
        recs = [T1, T5, T3]
        self.assertEqual(old_method(recs, 600), 620)
        best, it = new_method(recs, 600)
        self.assertEqual(best, 620)
        self.assertEqual([l['train'] for l in it['legs']], ['T1', 'T5'])

    def test_train_passing_n_without_stopping(self):
        # T6 runs m2 -> B non-stop; its shortest path m2 .. B (10) goes via n, so it rides the last section
        T6 = rec('T6', [('A', 600, 600), ('B', 603, 603), ('m1', 606, 606), ('m2', 609, 609), ('B', 615, 615)])
        T7 = rec('T7', [('A', 600, 600), ('B', 603, 603), ('m1', 606, 606), ('m2', 609, 609), ('n', 613, 613)])
        recs = [T6, T7, T3]
        self.assertEqual(old_method(recs, 600), 655)
        self.assertEqual(new_method(recs, 600)[0], 615)

    def test_next_chain_into_last_section(self):
        # T8a ends at n 612 and continues as T8b (n 613 -> B 617); only T8a names the link (T8b.prev is empty)
        T8a = rec('T8a', [('A', 600, 600), ('B', 603, 603), ('m1', 606, 606), ('m2', 609, 609), ('n', 612, 612)],
                  nxt=['T8b'])
        T8b = rec('T8b', [('n', 613, 613), ('B', 617, 617)])
        recs = [T8a, T8b, T3]
        self.assertEqual(old_method(recs, 600), 655)
        best, it = new_method(recs, 600)
        self.assertEqual(best, 617)
        self.assertEqual(len(it['legs']), 1)
        self.assertEqual(it['legs'][0]['train'], 'T8a→T8b')

    def test_hop_not_via_n_is_not_used(self):
        # T9 runs m1 -> B non-stop over the direct section m1 - B (10 < 20 via n): not a ride of the walk
        T9 = rec('T9', [('A', 600, 600), ('B', 603, 603), ('m1', 606, 606), ('B', 609, 609)])
        T7 = rec('T7', [('A', 600, 600), ('B', 603, 603), ('m1', 606, 606), ('m2', 609, 609), ('n', 613, 613)])
        recs = [T9, T7, T3]
        net2, ds2, walk, bv, n_cl = V.augment(S.Network(SEGS), [(recs, 0, 'day0')], PREFIX, 'B')
        self.assertEqual(n_cl, 1)                             # only T3 (n -> B) is cloned
        self.assertEqual(new_method(recs, 600)[0], 655)
        self.assertEqual(old_method(recs, 600), 655)

    def test_second_service_day_keeps_day_suffix(self):
        # the same through train T1 on the day set of service day 1 (offset 1440): the clone ridden through n must
        # map back to the day-1 record id 'T1@+1440', not to the day-0 id 'T1'
        T1 = rec('T1', [('A', 600, 600), ('B', 603, 603), ('m1', 606, 606), ('m2', 609, 609), ('n', 612, 613),
                        ('B', 617, 617)])
        ds = [([T1, T3], 0, 'day0'), ([T1, T3], 1440, 'day1')]
        net2, ds2, walk, bv, _n = V.augment(S.Network(SEGS), ds, PREFIX, 'B')
        H = S.Hops(S.Route(walk, net2, 'walk'), ds2)
        res = S.search(H, params(), 2040, latest_board=2040)
        self.assertEqual(res['best'], 2057)
        it = S.build_itinerary(H, params(), res)
        self.assertEqual(len(it['legs']), 1)
        self.assertIn('#B', it['legs'][0]['train_id'])        # the engine rides the clone
        self.assertTrue(it['legs'][0]['train_id'].endswith('@+1440'))
        self.assertEqual(V.strip_clone(it['legs'][0]['train_id']), 'T1@+1440')
        self.assertEqual(V.strip_clone('X.1120M.SaturdayHoliday#B12@+1440'), 'X.1120M.SaturdayHoliday@+1440')
        self.assertEqual(V.strip_clone('X.1120M.SaturdayHoliday#B3'), 'X.1120M.SaturdayHoliday')

    def test_no_through_option_same_as_old(self):
        # without any through train both methods agree
        T7 = rec('T7', [('A', 600, 600), ('B', 603, 603), ('m1', 606, 606), ('m2', 609, 609), ('n', 613, 613)])
        recs = [T7, T3]
        self.assertEqual(old_method(recs, 600), 655)
        self.assertEqual(new_method(recs, 600)[0], 655)


class TestJoinedTieBreak(unittest.TestCase):
    """the overnight-wait tie-break (schedule rule 5) on the JOINED change-of-train plan (V.joined_plan).
    W = 1515-1695; A = {A, B, m2, n} + the extra station m1; transfer 3 min."""
    W0, W1 = 1515, 1695

    def setup(self, records, extra=('m1',)):
        net = S.Network(SEGS)
        P = S.Params(S.Transfers(TR), self.W0, self.W1, S.NightSet({'A', 'B', 'm2', 'n'} | set(extra), extra))
        H = S.Hops(S.Route(PREFIX, net, 'prefix'), [(records, 0, 'day0')])
        H2 = S.Hops(S.Route(['n', 'B'], net, 'last'), [(records, 0, 'day0')])
        return H, P, H2

    def piecewise(self, H, P, H2, d):
        """the row's arrival (FULL): prefix earliest arrival at n, then the last ride"""
        res = S.search(H, P, d, latest_board=d)
        return S.search(H2, P, res['best'], init=(0, res['best'], H.rail[res['besth']]))['best'], res['best']

    def test_strict_prefix_later_but_same_last_train(self):
        # FULL prefix: T1 to m1 1506, wait at m1 (extra) through W, T2 1700 -> n 1706.  STRICT prefix: get off T1 at
        # B 1503 (announced), T3 1700 -> n 1712.  Both make T4 n 1720 -> B 1725: the joined plan is STRICT although
        # the prefix alone would need m1 (its STRICT arrival at n is later)
        T1 = rec('T1', [('A', 1500, 1500), ('B', 1503, 1503), ('m1', 1506, 1506)])
        T2 = rec('T2', [('m1', 1700, 1700), ('m2', 1703, 1703), ('n', 1706, 1706)])
        T3 = rec('T3', [('B', 1700, 1700), ('m1', 1703, 1703), ('m2', 1706, 1706), ('n', 1712, 1712)])
        T4 = rec('T4', [('n', 1720, 1720), ('B', 1725, 1725)])
        H, P, H2 = self.setup([T1, T2, T3, T4])
        a, a_pre = self.piecewise(H, P, H2, 1500)
        self.assertEqual((a, a_pre), (1725, 1706))
        self.assertNotEqual(S.plan_search(H, P, 1500, latest_board=1500)['night_extra']['mode'], 'strict-equal')
        rp, r2, ne = V.joined_plan(H, P, H2, P, 1500, a)
        self.assertEqual(ne['mode'], 'strict-equal')
        self.assertEqual((rp['best'], r2['best']), (1712, 1725))
        it_p, it2 = S.build_itinerary(H, P, rp), S.build_itinerary(H2, P, r2)
        self.assertEqual([l['train'] for l in it_p['legs']] + [l['train'] for l in it2['legs']], ['T1', 'T3', 'T4'])
        self.assertEqual(it_p['night_extra_use'] + it2['night_extra_use'], [])

    def test_threshold_on_joined_plan(self):
        # only the m1 route makes T4 (n 1710): the latest start of the reliance is T5's arrival at m1 1653
        T1 = rec('T1', [('A', 1500, 1500), ('B', 1503, 1503), ('m1', 1506, 1506)])
        T2 = rec('T2', [('m1', 1700, 1700), ('m2', 1703, 1703), ('n', 1706, 1706)])
        T3 = rec('T3', [('B', 1700, 1700), ('m1', 1703, 1703), ('m2', 1706, 1706), ('n', 1712, 1712)])
        T5 = rec('T5', [('B', 1650, 1650), ('m1', 1653, 1653)])
        T4 = rec('T4', [('n', 1710, 1710), ('B', 1715, 1715)])
        H, P, H2 = self.setup([T1, T2, T3, T4, T5])
        a, _ = self.piecewise(H, P, H2, 1500)
        self.assertEqual(a, 1715)
        rp, r2, ne = V.joined_plan(H, P, H2, P, 1500, a)
        self.assertEqual(ne, {'mode': 'from', 'from': 1653})
        it_p, it2 = S.build_itinerary(H, P, rp), S.build_itinerary(H2, P, r2)
        self.assertEqual([l['train'] for l in it_p['legs']], ['T1', 'T5', 'T2'])
        use = it_p['night_extra_use'] + it2['night_extra_use']
        self.assertEqual([(u['station'], u['arr_abs'], u['dep_abs'], u['minutes_inside_W']) for u in use],
                         [('m1', 1653, 1700, 42)])
        f = V.night_fields(ne, use)
        self.assertEqual((f['night_extra_mode'], f['night_extra_from_abs']), ('from', 1653))

    def test_wait_at_n_counts(self):
        # n is the extra station: the prefix arrives at n 1506 and the last train leaves 1700; no tau keeps that
        # (the wait at n covers W from its start) -> 'full', the use is the wait at n (from the last ride's init)
        T1 = rec('T1', [('A', 1500, 1500), ('B', 1501, 1501), ('m1', 1502, 1502), ('m2', 1504, 1504), ('n', 1506, 1506)])
        T4 = rec('T4', [('n', 1700, 1700), ('B', 1705, 1705)])
        net = S.Network(SEGS)
        P = S.Params(S.Transfers(TR), self.W0, self.W1, S.NightSet({'A', 'B', 'm1', 'm2', 'n'}, ['n']))
        H = S.Hops(S.Route(PREFIX, net, 'prefix'), [([T1, T4], 0, 'day0')])
        H2 = S.Hops(S.Route(['n', 'B'], net, 'last'), [([T1, T4], 0, 'day0')])
        a, _ = self.piecewise(H, P, H2, 1500)
        rp, r2, ne = V.joined_plan(H, P, H2, P, 1500, a)
        self.assertEqual((a, ne['mode']), (1705, 'full'))
        use = S.build_itinerary(H, P, rp)['night_extra_use'] + S.build_itinerary(H2, P, r2)['night_extra_use']
        self.assertEqual([(u['station'], u['arr_abs'], u['dep_abs']) for u in use], [('n', 1506, 1700)])

    def test_no_policy_or_no_extra_position(self):
        T1 = rec('T1', [('A', 1500, 1500), ('B', 1503, 1503), ('m1', 1506, 1506)])
        H, P, H2 = self.setup([T1], extra=('Zoff',))           # extra station not on the walk
        self.assertIsNone(V.joined_plan(H, P, H2, P, 1500, 9999))
        P0 = S.Params(S.Transfers(TR), self.W0, self.W1, S.NightSet({'A'}, ()))
        self.assertIsNone(V.joined_plan(H, P0, H2, P0, 1500, 9999))


if __name__ == '__main__':
    unittest.main()
