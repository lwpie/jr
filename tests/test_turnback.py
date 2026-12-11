#!/usr/bin/env python3
"""Tests for the turn-back specials (区間外乗車, --turnback) of src/schedule.py.
Run: .venv/bin/python -I tests/test_turnback.py -v          (real-data tests need data/parquet; ~1-2 min)
     TB_SYNTH_ONLY=1 .venv/bin/python -I tests/test_turnback.py -v      (synthetic tests only)

Synthetic network (km10):
    A -10- B -10- J -10- C -10- D        route A..D (junction J at index 2)
                  |
                  Y -10- Z               section J, Y, Z  (+ Z -10- D only in SEGS_OV, for overlap tests)
Two-excursion network SEGS2 / ROUTE2 (E-in from J2, E-chain): see the comment above TestEntryFromJ2.
Also: --tb-overlap ends + overlap levels (TestOverlapEnds), --ltdexp no|tb|all (TestLtdExp).
A targeted random differential test of the new hop kinds against tests/verify/ref_turnback (walk mode) is
tests/tb_chain_fuzz.py.
"""
import json, os, subprocess, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'src'))
import schedule as S  # noqa: E402

SEGS = [('A', 'B', 10), ('B', 'J', 10), ('J', 'C', 10), ('C', 'D', 10), ('J', 'Y', 10), ('Y', 'Z', 10)]
SEGS_OV = SEGS + [('Z', 'D', 10)]
ROUTE = ['A', 'B', 'J', 'C', 'D']


def t(h):
    return S.pmin(h) if isinstance(h, str) else h


def rec(rid, stops, railway='R.Main', nxt=(), prv=(), number=None, typ='JR-East.Local'):
    return {'id': rid, 'railway': railway, 'type': typ, 'number': number or rid, 'name': None,
            'direction': 'X', 'dest': stops[-1][0], 'next': list(nxt), 'prev': list(prv),
            'stops': [(s, t(a), t(d)) for s, a, d in stops]}


def rules(kind='any', grade='a', pattern=('B', 'J', 'C'), section=('J', 'Y', 'Z'), iid='t1', junction='J', more=()):
    return {'rules': [{'id': 'rule-' + iid, 'article': 'test article', 'kind': kind, 'grade': grade,
                       'instances': [{'iid': iid, 'pattern': list(pattern), 'junction': junction,
                                      'section': list(section), 'turn_at': 'any'}]}] + list(more)}


def run(records, mode='a', rl=None, route=ROUTE, segs=SEGS, overlap='forbid', require=(), disable=(), tcfg=None,
        start='04:00', A=(), reverse=False, ltdexp='no'):
    net = S.Network(segs)
    tb = S.TBConfig(mode, overlap, rl if rl is not None else rules(), require, disable)
    rt = S.Route(route, net, 'test', reverse, tb=tb)
    H = S.Hops(rt, [(records, 0, 'day0')], ltdexp)
    P = S.Params(S.Transfers(tcfg or {'default': 4}), 1515, 1695, set(A))
    res = S.search(H, P, t(start))
    return H, P, res, S.build_itinerary(H, P, res)


def consistent(tc, it, H=None):
    """structural checks every turn-back itinerary must pass"""
    legs = it['legs']
    tc.assertEqual(legs[0]['from'], it['from'])
    tc.assertEqual(legs[-1]['to'], it['to'])
    for a, b in zip(legs, legs[1:]):
        tc.assertEqual(a['to'], b['from'])
        tc.assertLessEqual(a['arr_abs'], b['dep_abs'])
    tc.assertAlmostEqual(sum(l['km'] for l in legs), it['ridden_km'], places=6)
    tc.assertAlmostEqual(it['ridden_km'], it['total_km'] + sum(x['extra_km'] for x in it['turnbacks']), places=6)
    for k, tr in enumerate(it['transfers']):
        tc.assertEqual(tr['off_route'], legs[k + 1]['from_off'])
        tc.assertGreaterEqual(tr['buffer_min'], 0)
    for x in it['turnbacks']:
        for k in x['legs']:
            tc.assertIn(x['iid'], legs[k]['tb'].split('+'))
    tc.assertEqual(it['max_overlap_level'], max([x['overlap_level'] for x in it['turnbacks']], default=0))
    tc.assertEqual(it['ltdexp_legs'], sum(l['ltdexp'] for l in legs))
    for l in legs:
        tc.assertEqual(l['tb'] is None, l['tb_part'] is None)


# -------------------------------------------------------------------------------------------------- synthetic
class TestNeeded(unittest.TestCase):
    """the C-D line has no platform at J: its trains run Y -> (J) -> C; the route turns at J"""

    def recs(self):
        return [rec('L1', [('A', '10:00', '10:00'), ('B', '10:05', '10:05'), ('J', '10:10', '10:10'),
                           ('Y', '10:15', '10:15')]),
                rec('L2', [('Z', '10:30', '10:30'), ('Y', '10:35', '10:35'), ('C', '10:45', '10:45'),
                           ('D', '10:50', '10:50')], railway='R.Branch')]

    def test_off_infeasible(self):
        self.assertFalse(run(self.recs(), mode='off')[3]['feasible'])
        it = run(self.recs(), mode='off')[3]
        self.assertNotIn('turnback_cfg', it)

    def test_needed_and_intermediate_turn(self):
        H, P, res, it = run(self.recs())
        self.assertTrue(it['feasible'])
        consistent(self, it)
        self.assertEqual(it['end']['abs'], t('10:50'))
        self.assertEqual([(l['from'], l['to']) for l in it['legs']], [('A', 'Y'), ('Y', 'D')])
        l1, l2 = it['legs']
        self.assertEqual((l1['from_off'], l1['to_off'], l1['tb'], l1['tb_part']), (False, True, 't1', 'out'))
        self.assertEqual((l2['from_off'], l2['to_off'], l2['tb'], l2['tb_part']), (True, False, 't1', 'back'))
        self.assertEqual((l1['to_idx'], l2['from_idx']), (2, 2))          # section positions report j
        self.assertEqual((l1['km'], l2['km']), (3.0, 3.0))
        self.assertTrue(it['transfers'][0]['off_route'])
        tb, = it['turnbacks']
        self.assertEqual((tb['apex'], tb['out_km'], tb['extra_km'], tb['legs']), ('Y', 1.0, 2.0, [0, 1]))
        self.assertEqual((it['total_km'], it['ridden_km']), (4.0, 6.0))
        self.assertEqual(it['turnback_cfg']['matched'][0]['section'], ['J', 'Y', 'Z'])

    def test_turn_at_far_end(self):
        recs = [rec('L1', [('A', '10:00', '10:00'), ('Z', '10:20', '10:20')]),            # through J and Y
                rec('L2', [('Z', '10:30', '10:30'), ('C', '10:45', '10:45'), ('D', '10:50', '10:50')])]
        _, _, _, it = run(recs)
        consistent(self, it)
        self.assertEqual(it['turnbacks'][0]['apex'], 'Z')
        self.assertEqual(it['ridden_km'], 8.0)
        self.assertEqual(it['legs'][0]['km'], 4.0)

    def test_plan_for_and_slack_inside_section(self):
        recs = self.recs() + [rec('L3', [('Y', '11:35', '11:35'), ('C', '11:45', '11:45'), ('D', '11:50', '11:50')],
                                  railway='R.Branch')]
        net = S.Network(SEGS)
        H = S.Hops(S.Route(ROUTE, net, 'test', tb=S.TBConfig('a', 'forbid', rules())), [(recs, 0, 'day0')])
        P = S.Params(S.Transfers({'default': 4}), 1515, 1695, set())
        it = S.plan_for(H, P, t('10:00'))
        consistent(self, it)
        tr, = it['transfers']
        self.assertEqual((tr['sid'], tr['off_route'], tr['if_missed_arrival_abs']), ('Y', True, t('11:50')))
        self.assertTrue(tr['delaying'])
        S.full_slack(H, P, it)
        self.assertEqual(tr['latest_dep_feasible_abs'], t('11:35'))
        self.assertEqual(tr['latest_dep_same_arrival_abs'], t('10:35'))
        D = S.departures(H, P, t('04:00'), t('16:00'), jobs=1)
        self.assertEqual(D['n_plans'], 1)
        self.assertIn('turnback_cfg', D)
        ex = S.explain(H, P, t('04:00'))
        self.assertTrue(ex['feasible'])


class TestOptional(unittest.TestCase):
    def recs(self, with_branch=True):
        r = [rec('M', [('A', '10:00', '10:00'), ('B', '10:30', '10:30'), ('J', '11:00', '11:00'),
                       ('C', '11:30', '11:30'), ('D', '12:00', '12:00')]),
             rec('L1', [('A', '10:01', '10:01'), ('B', '10:05', '10:05'), ('J', '10:10', '10:10'),
                        ('Y', '10:15', '10:15')])]
        if with_branch:
            r.append(rec('L2', [('Y', '10:35', '10:35'), ('C', '10:45', '10:45'), ('D', '10:50', '10:50')]))
        return r

    def test_saves_time(self):
        self.assertEqual(run(self.recs(), mode='off')[3]['end']['abs'], t('12:00'))
        _, _, _, it = run(self.recs())
        consistent(self, it)
        self.assertEqual(it['end']['abs'], t('10:50'))
        self.assertEqual(len(it['turnbacks']), 1)

    def test_skip_still_possible(self):
        _, _, _, it = run(self.recs(with_branch=False))
        consistent(self, it)
        self.assertEqual(it['end']['abs'], t('12:00'))
        self.assertEqual(it['turnbacks'], [])
        self.assertEqual(it['ridden_km'], it['total_km'])
        self.assertTrue(all(l['tb'] is None and not l['from_off'] and not l['to_off'] for l in it['legs']))

    def test_disable(self):
        _, _, _, it = run(self.recs(), disable=['t1'])
        self.assertEqual(it['end']['abs'], t('12:00'))
        self.assertEqual(it['turnback_cfg']['matched'], [])


class TestPass(unittest.TestCase):
    """kind 'pass' (第160条の4): the entering or the leaving train must run through J without stopping.
    J has a 30-minute transfer time so that changing trains at J itself is no alternative."""
    TC = {'default': 4, 'stations': {'J': 30}}

    def enter(self, stop):
        st = [('A', '10:00', '10:00'), ('B', '10:05', '10:05')] + ([('J', '10:10', '10:10')] if stop else []) + \
             [('Y', '10:15', '10:15')]
        return rec('IN', st, railway='R.In')

    def leave(self, stop):
        st = [('Y', '10:20', '10:20')] + ([('J', '10:25', '10:26')] if stop else []) + \
             [('C', '10:30', '10:30'), ('D', '10:35', '10:35')]
        return rec('OUT', st, railway='R.Out')

    def go(self, kind, ein, eout):
        return run([self.enter(ein), self.leave(eout)], rl=rules(kind=kind), tcfg=self.TC)[3]

    def test_four_combinations(self):
        for ein in (False, True):
            for eout in (False, True):
                with self.subTest(enter_stops_at_J=ein, leave_stops_at_J=eout):
                    it = self.go('pass', ein, eout)
                    self.assertEqual(it['feasible'], not (ein and eout))
                    if it['feasible']:
                        consistent(self, it)
                        self.assertEqual(it['end']['abs'], t('10:35'))
                        self.assertEqual(it['turnbacks'][0]['kind'], 'pass')
                    self.assertTrue(self.go('any', ein, eout)['feasible'])       # kind any: no condition
                    self.assertFalse(run([self.enter(ein), self.leave(eout)], mode='off', tcfg=self.TC)[3]['feasible'])

    def test_board_at_junction_is_stop(self):
        # standing at J and boarding a train that calls at J = entering on a stopping train (changing at J from
        # P to the Out line directly is made impossible by a 999-minute pair transfer time)
        tc = {'default': 4, 'pairs': [{'sid': 'J', 'railways': ['P', 'Out'], 'minutes': 999}]}
        recs = [rec('P', [('A', '09:00', '09:00'), ('J', '09:10', '09:10')], railway='R.P'),
                rec('IN', [('J', '10:10', '10:10'), ('Y', '10:15', '10:15')], railway='R.In'),
                self.leave(True)]
        self.assertFalse(run(recs, rl=rules(kind='pass'), tcfg=tc)[3]['feasible'])
        self.assertTrue(run(recs, rl=rules(kind='any'), tcfg=tc)[3]['feasible'])
        recs[2] = self.leave(False)
        it = run(recs, rl=rules(kind='pass'), tcfg=tc)[3]
        self.assertTrue(it['feasible'])
        consistent(self, it)

    def test_dedupe_prefers_any(self):
        rl = rules(kind='pass', iid='p1')
        rl['rules'] += rules(kind='any', iid='a1', section=('J', 'Y'))['rules']
        rt = S.Route(ROUTE, S.Network(SEGS), tb=S.TBConfig('a', 'forbid', rl))
        m, = rt.tb_info['matched']
        self.assertEqual((m['iid'], m['kind'], m['section'], sorted(m['iids'])), ('a1', 'any', ['J', 'Y'], ['a1', 'p1']))
        rl['rules'][1]['grade'] = 'grey'
        rt = S.Route(ROUTE, S.Network(SEGS), tb=S.TBConfig('a', 'forbid', rl))
        self.assertEqual(rt.tb_info['matched'][0]['iid'], 'p1')                # grey not enabled in mode a
        rt = S.Route(ROUTE, S.Network(SEGS), tb=S.TBConfig('grey', 'forbid', rl))
        self.assertEqual(rt.tb_info['matched'][0]['iid'], 'a1')                # any beats pass before grade


class TestSingleUse(unittest.TestCase):
    def recs(self):
        return [rec('L1', [('A', '10:00', '10:00'), ('Z', '10:20', '10:20')]),           # out to Z, through J, Y
                rec('L2', [('Z', '10:30', '10:30'), ('J', '10:40', '10:40')]),           # back to J (stops at J)
                rec('L3', [('J', '10:50', '10:50'), ('Y', '10:55', '10:55')]),           # out again to Y
                rec('L4', [('Y', '11:00', '11:00'), ('D', '11:10', '11:10')])]           # Y -> (J) -> C -> D

    def test_no_double_use(self):
        H, P, res, it = run(self.recs())
        self.assertFalse(it['feasible'])
        rt = H.route
        e = rt.exc[0]
        # reached J2 by L2, but L3 (J -> Y) is never boarded from there
        self.assertIsNotNone(res['lab'][e.J2])
        self.assertFalse(any(H.recs[H.rec[h]][0]['id'] == 'L3' and res['par'][h] != -2 for h in range(H.n)))

    def test_single_use_from_main_j(self):
        recs = self.recs() + [rec('L0', [('A', '10:30', '10:30'), ('J', '10:40', '10:40')])]
        _, _, _, it = run(recs)
        consistent(self, it)
        self.assertEqual([l['train'] for l in it['legs']], ['L0', 'L3', 'L4'])
        self.assertEqual(len(it['turnbacks']), 1)


class TestJunctionAtEnds(unittest.TestCase):
    def test_junction_first(self):
        route = ['J', 'C', 'D']
        rl = rules(pattern=('^', 'J', 'C'))
        recs = [rec('L1', [('J', '10:00', '10:00'), ('Y', '10:05', '10:05')]),
                rec('L2', [('Y', '10:10', '10:10'), ('C', '10:20', '10:20'), ('D', '10:25', '10:25')])]
        self.assertFalse(run(recs, mode='off', route=route)[3]['feasible'])
        H, P, res, it = run(recs, rl=rl, route=route)
        consistent(self, it)
        self.assertEqual(it['end']['abs'], t('10:25'))
        self.assertEqual(it['legs'][0]['from_idx'], 0)
        n, ok, pairs, _ = S.profile(H, P, t('04:00'), t('16:00'), jobs=1)
        self.assertEqual(pairs, [(t('10:00'), t('10:25'))])
        # '^' = that core station is a terminus: riding D, C, J the reversed core matches with J last
        self.assertEqual(run(recs, rl=rl, route=route, reverse=True)[3]['turnback_cfg']['matched'][0]
                         ['junction_idx'], 2)
        # ... but not if J is not a terminus
        self.assertEqual(run(recs, rl=rl, route=['B', 'J', 'C', 'D'])[3]['turnback_cfg']['matched'], [])

    def test_junction_last(self):
        route = ['A', 'B', 'J']
        rl = rules(pattern=('B', 'J', '$'))
        recs = [rec('L1', [('A', '10:00', '10:00'), ('Y', '10:10', '10:10')]),           # through J
                rec('L2', [('Y', '10:20', '10:20'), ('J', '10:25', '10:25')])]
        self.assertFalse(run(recs, mode='off', route=route)[3]['feasible'])
        H, P, res, it = run(recs, rl=rl, route=route)
        consistent(self, it)
        self.assertEqual(it['end'], {'sid': 'J', 'time': '12/31 10:25', 'abs': t('10:25')})
        self.assertEqual((it['legs'][-1]['to_idx'], it['legs'][-1]['to_off']), (2, False))
        self.assertIn(H.route.exc[0].J2, H.route.targets)
        # riding J, B, A: the reversed core (J, B) matches at 0 and '$' (J) is the first station -> j = 0
        self.assertEqual(run(recs, rl=rl, route=route, reverse=True)[3]['turnback_cfg']['matched'][0]
                         ['junction_idx'], 0)
        self.assertEqual(run(recs, rl=rl, route=['A', 'B', 'J', 'C'])[3]['turnback_cfg']['matched'], [])
        # '^' on the junction side works the same way
        self.assertEqual(run(recs, rl=rules(pattern=('^', 'J', 'B')), route=route)[3]['turnback_cfg']['matched'][0]
                         ['junction_idx'], 2)


class TestOverlap(unittest.TestCase):
    def test_forbid_cuts(self):
        rl = rules(section=('J', 'Y', 'Z', 'D'))
        net = S.Network(SEGS_OV)
        rt = S.Route(ROUTE, net, tb=S.TBConfig('a', 'forbid', rl))
        m, = rt.tb_info['matched']
        self.assertEqual((m['section'], m['overlap_stations']), (['J', 'Y', 'Z'], []))
        rt = S.Route(ROUTE, net, tb=S.TBConfig('a', 'allow', rl))
        m, = rt.tb_info['matched']
        self.assertEqual((m['section'], m['overlap_stations']), (['J', 'Y', 'Z', 'D'], ['D']))
        rl = rules(section=('J', 'C', 'D'))            # section starts on the route -> dropped
        rt = S.Route(ROUTE, net, tb=S.TBConfig('a', 'forbid', rl))
        self.assertEqual((rt.tb_info['matched'], rt.tb_info['dropped'][0]['iid'], rt.npos), ([], 't1', 5))
        with self.assertRaisesRegex(ValueError, 'cut away'):
            S.Route(ROUTE, net, tb=S.TBConfig('a', 'forbid', rl, require=['t1']))

    def test_forbid_vs_allow_ride(self):
        # the apex D of the uncut section is the route's last station: L1 A -> D over J, Y, Z; back D -> ... no.
        # Instead: out to Z, the only way on is a train Z -> D (E-out to the overlap station D) then D -> C?  Not
        # forward.  So check the timetable effect on hops: Y -> D is an E-out hop only with overlap=allow.
        rl = rules(section=('J', 'Y', 'Z', 'D'))
        recs = [rec('X', [('Y', '10:00', '10:00'), ('D', '10:10', '10:10')])]
        for ov, n in (('forbid', 0), ('allow', 1)):
            H = run(recs, rl=rl, segs=SEGS_OV, overlap=ov)[0]
            self.assertEqual(sum(1 for h in range(H.n) if H.hk[h] == S.HK_OUT), n)


class TestRequire(unittest.TestCase):
    def recs(self):
        return [rec('M', [('A', '10:00', '10:00'), ('B', '10:05', '10:05'), ('J', '10:10', '10:10'),
                          ('C', '10:15', '10:15'), ('D', '10:20', '10:20')]),
                rec('E1', [('A', '11:00', '11:00'), ('Z', '11:20', '11:20')]),
                rec('E2', [('Z', '11:30', '11:30'), ('D', '11:50', '11:50')]),
                rec('F1', [('A', '12:00', '12:00'), ('Y', '12:10', '12:10')]),
                rec('F2', [('Y', '12:20', '12:20'), ('D', '12:30', '12:30')])]

    def test_require_forces_apex(self):
        self.assertEqual(run(self.recs())[3]['turnbacks'], [])
        _, _, _, it = run(self.recs(), require=['t1'])
        consistent(self, it)
        self.assertEqual((it['end']['abs'], it['turnbacks'][0]['apex']), (t('11:50'), 'Z'))
        self.assertEqual(it['turnback_cfg']['required'][0]['apex'], 'Z')
        _, _, _, it = run(self.recs(), require=['t1@Y'])
        consistent(self, it)
        self.assertEqual((it['end']['abs'], it['turnbacks'][0]['apex']), (t('12:30'), 'Y'))

    def test_require_no_turn_round_before_apex(self):
        recs = self.recs()[:1] + self.recs()[3:]                     # only the Y trains
        self.assertTrue(run(recs, require=['t1@Y'])[3]['feasible'])
        self.assertFalse(run(recs, require=['t1'])[3]['feasible'])  # apex Z; turning at Y is not allowed

    def test_require_skip_impossible(self):
        recs = self.recs()[:1]
        self.assertTrue(run(recs)[3]['feasible'])
        self.assertFalse(run(recs, require=['t1'])[3]['feasible'])
        H = run(recs, require=['t1'])[0]
        # no hop leaves J or runs through J on the main route
        self.assertFalse(any(H.route.pidx[H.frm[h]] <= 2 < H.route.pidx[H.to[h]] and H.hk[h] == S.HK_M
                             for h in range(H.n)))

    def test_require_at_route_end(self):
        route = ['A', 'B', 'J']
        rl = rules(pattern=('B', 'J', '$'))
        recs = [rec('M', [('A', '10:00', '10:00'), ('J', '10:10', '10:10')]),
                rec('L1', [('J', '10:20', '10:20'), ('Y', '10:25', '10:25')]),
                rec('L2', [('Y', '10:30', '10:30'), ('J', '10:35', '10:35')])]
        self.assertEqual(run(recs, rl=rl, route=route)[3]['end']['abs'], t('10:10'))
        _, _, _, it = run(recs, rl=rl, route=route, require=['t1@Y'])
        consistent(self, it)
        self.assertEqual(it['end']['abs'], t('10:35'))

    def test_require_errors(self):
        net = S.Network(SEGS)
        with self.assertRaisesRegex(ValueError, 'does not match'):
            S.Route(ROUTE, net, tb=S.TBConfig('a', 'forbid', rules(), require=['nope']))
        with self.assertRaisesRegex(ValueError, 'not in the section'):
            S.Route(ROUTE, net, tb=S.TBConfig('a', 'forbid', rules(), require=['t1@C']))
        with self.assertRaisesRegex(ValueError, 'does not match'):
            S.Route(ROUTE, net, tb=S.TBConfig('a', 'forbid', rules(grade='grey'), require=['t1']))
        with self.assertRaises(ValueError):
            S.TBConfig('off', require=['t1'])


class TestOnBoard(unittest.TestCase):
    def test_through_j2(self):
        # back train calls at J for 1 minute (< 4 min transfer): the rider stays on board J2 -> C -> D
        recs = [rec('IN', [('A', '10:00', '10:00'), ('Y', '10:10', '10:10')]),
                rec('BK', [('Y', '10:20', '10:20'), ('J', '10:25', '10:26'), ('C', '10:30', '10:30'),
                           ('D', '10:35', '10:35')])]
        _, _, _, it = run(recs)
        consistent(self, it)
        self.assertEqual(it['n_legs'], 2)
        self.assertEqual(it['legs'][1]['hop_kinds'], ['E-exit', 'J2', 'M'])
        self.assertEqual(it['legs'][1]['km'], 3.0)

    def test_through_j2_linked_records(self):
        recs = [rec('IN', [('A', '10:00', '10:00'), ('Y', '10:10', '10:10')]),
                rec('BK', [('Y', '10:20', '10:20'), ('J', '10:25', '10:25')], nxt=['BK2']),
                rec('BK2', [('J', '10:26', '10:26'), ('D', '10:35', '10:35')], prv=['BK'])]
        _, _, _, it = run(recs)
        consistent(self, it)
        self.assertEqual(it['n_legs'], 2)

    def test_no_continuation_across_direction_change_same_record(self):
        # one record runs out to Z and straight back: staying on board over the reversal is not allowed
        recs = [rec('RV', [('A', '10:00', '10:00'), ('Z', '10:20', '10:21'), ('D', '10:40', '10:40')])]
        H, _, _, it = run(recs)
        self.assertFalse(it['feasible'])
        self.assertEqual(sum(1 for h in range(H.n) if H.hk[h] == S.HK_EXIT), 1)     # the hop itself exists
        recs[0]['stops'][1] = ('Z', t('10:20'), t('10:24'))                          # 4 min: change trains
        _, _, _, it = run(recs)
        consistent(self, it)
        self.assertEqual(it['n_legs'], 2)

    def test_no_continuation_across_direction_change_linked(self):
        recs = [rec('O1', [('A', '10:00', '10:00'), ('Z', '10:20', '10:20')], nxt=['O2']),
                rec('O2', [('Z', '10:21', '10:21'), ('D', '10:40', '10:40')], prv=['O1'])]
        self.assertFalse(run(recs)[3]['feasible'])
        recs[1]['stops'][0] = ('Z', t('10:24'), t('10:24'))
        it = run(recs)[3]
        consistent(self, it)
        self.assertEqual(it['n_legs'], 2)

    def test_continuation_into_section_counts_as_stop(self):
        # on board A -> J (stop) -> Y: entering train stops at J (copy S of kind pass)
        recs = [rec('IN', [('A', '10:00', '10:00'), ('J', '10:10', '10:11'), ('Y', '10:15', '10:15')]),
                rec('OUT', [('Y', '10:20', '10:20'), ('J', '10:25', '10:26'), ('D', '10:35', '10:35')])]
        self.assertFalse(run(recs, rl=rules(kind='pass'), tcfg={'default': 4, 'stations': {'J': 30}})[3]['feasible'])
        it = run(recs, rl=rules(kind='any'), tcfg={'default': 4, 'stations': {'J': 30}})[3]
        consistent(self, it)
        self.assertEqual(it['legs'][0]['hop_kinds'], ['M', 'E-in'])
        self.assertEqual(it['legs'][1]['hop_kinds'], ['E-exit', 'J2'])
        self.assertEqual(it['n_legs'], 2)


# ---------------------------------------------------------------- two excursions: E1 (J2 -> E-in) and E2 (chained)
#   A -10- B -10- J1 -10- C -10- J2 -10- D -10- E        route A..E (j1 = 2, j2 = 4)
#                 |                |
#                 Y -7- Z          U -6- V               sections e1 = J1, Y, Z and e2 = J2, U, V
SEGS2 = [('A', 'B', 10), ('B', 'J1', 10), ('J1', 'C', 10), ('C', 'J2', 10), ('J2', 'D', 10), ('D', 'E', 10),
         ('J1', 'Y', 7), ('Y', 'Z', 7), ('J2', 'U', 6), ('U', 'V', 6)]
ROUTE2 = ['A', 'B', 'J1', 'C', 'J2', 'D', 'E']


def rules2(k1='any', k2='any'):
    return {'rules': rules(kind=k1, pattern=('B', 'J1', 'C'), section=('J1', 'Y', 'Z'), iid='e1', junction='J1')['rules']
            + rules(kind=k2, pattern=('C', 'J2', 'D'), section=('J2', 'U', 'V'), iid='e2', junction='J2')['rules']}


def run2(recs, k1='any', k2='any', **kw):
    kw.setdefault('tcfg', {'default': 4, 'stations': {'J1': 30, 'J2': 30}})
    return run(recs, rl=rules2(k1, k2), route=ROUTE2, segs=SEGS2, **kw)


IN1 = ('T1', [('A', '10:00', '10:00'), ('Y', '10:14', '10:14')])                 # A -> (B, J1) -> Y
EX2 = ('T3', [('U', '10:45', '10:45'), ('D', '10:53', '10:53'), ('E', '10:58', '10:58')])   # U -> (J2) -> D -> E


class TestEntryFromJ2(unittest.TestCase):
    """E1: after e1 the rider stands at J2[e1] (or is on board there) and takes a hop J1 -> (C, J2) -> U into e2"""

    def test_on_board_through_j1(self):
        recs = [rec(*IN1), rec('T2', [('Y', '10:20', '10:20'), ('J1', '10:24', '10:25'), ('U', '10:36', '10:36')]),
                rec(*EX2)]
        self.assertFalse(run2(recs, mode='off')[3]['feasible'])
        _, _, _, it = run2(recs)
        consistent(self, it)
        self.assertEqual(it['end']['abs'], t('10:58'))
        self.assertEqual([l['train'] for l in it['legs']], ['T1', 'T2', 'T3'])
        l2 = it['legs'][1]
        self.assertEqual((l2['hop_kinds'], l2['tb'], l2['tb_part']), (['E-exit', 'E-in'], 'e1+e2', 'link'))
        self.assertEqual(l2['km'], 3.3)
        self.assertEqual([(x['iid'], x['apex'], x['legs']) for x in it['turnbacks']],
                         [('e1', 'Y', [0, 1]), ('e2', 'U', [1, 2])])
        self.assertAlmostEqual(it['ridden_km'], 6.0 + 1.4 + 1.2)

    def test_board_at_j1_after_e1(self):
        recs = [rec(*IN1), rec('T2a', [('Y', '10:20', '10:20'), ('J1', '10:24', '10:24')]),
                rec('T2b', [('J1', '10:28', '10:28'), ('U', '10:36', '10:36')], railway='R.Other'), rec(*EX2)]
        tc = {'default': 4}
        _, _, _, it = run2(recs, tcfg=tc)
        consistent(self, it)
        self.assertEqual(it['end']['abs'], t('10:58'))
        self.assertEqual([(l['train'], l['tb'], l['hop_kinds']) for l in it['legs']],
                         [('T1', 'e1', ['E-in']), ('T2a', 'e1', ['E-exit']), ('T2b', 'e2', ['E-in']),
                          ('T3', 'e2', ['E-exit', 'M'])])
        self.assertFalse(it['transfers'][1]['off_route'])               # changed at J1 itself
        # without e1 the same J1 -> U train is an ordinary E-in from main J1 (no J2 involved)
        recs2 = [rec('T0', [('A', '10:00', '10:00'), ('J1', '10:20', '10:20')])] + recs[2:]
        it = run2(recs2, tcfg=tc)[3]
        self.assertEqual((it['end']['abs'], [x['iid'] for x in it['turnbacks']]), (t('10:58'), ['e2']))

    def test_pass_e2_needs_through_train(self):
        # e2 kind pass: T2 runs through J2 -> entered on a passing train (copy P), T3 may stop at J2
        stop3 = ('T3', [('U', '10:45', '10:45'), ('J2', '10:48', '10:49'), ('D', '10:53', '10:53'),
                        ('E', '10:58', '10:58')])
        t2 = rec('T2', [('Y', '10:20', '10:20'), ('J1', '10:24', '10:25'), ('U', '10:36', '10:36')])
        it = run2([rec(*IN1), t2, rec(*stop3)], k2='pass')[3]
        consistent(self, it)
        self.assertEqual(it['end']['abs'], t('10:58'))
        # the J1 -> U train now calls at J2: both trains stop at J2 -> infeasible
        t2s = rec('T2', [('Y', '10:20', '10:20'), ('J1', '10:24', '10:25'), ('J2', '10:30', '10:31'),
                         ('U', '10:36', '10:36')])
        self.assertFalse(run2([rec(*IN1), t2s, rec(*stop3)], k2='pass')[3]['feasible'])
        self.assertTrue(run2([rec(*IN1), t2s, rec(*stop3)], k2='any')[3]['feasible'])

    def test_no_reentry_same_or_earlier_junction(self):
        # after e2 (J2[e2]) there is no hop into e1 (earlier junction) nor into e2 again
        recs = [rec('T0', [('A', '10:00', '10:00'), ('U', '10:20', '10:20')]),
                rec('T1', [('U', '10:25', '10:25'), ('J2', '10:28', '10:28')]),
                rec('T2', [('J2', '10:35', '10:35'), ('V', '10:45', '10:45')]),     # re-entry into e2
                rec('T3', [('V', '10:50', '10:50'), ('E', '11:10', '11:10')])]
        H, _, _, it = run2(recs, tcfg={'default': 4})
        self.assertFalse(it['feasible'])
        self.assertFalse(any(H.route.pkind[H.frm[h]] == S.PK_J2 and H.hk[h] == S.HK_IN for h in range(H.n)))

    def test_required_between_blocks(self):
        # with e2 required, a J2[e1] -> (J2) -> D hop skipping e2 is blocked, but J2[e1] -> U is fine
        recs = [rec(*IN1), rec('T2', [('Y', '10:20', '10:20'), ('J1', '10:24', '10:25'), ('U', '10:36', '10:36')]),
                rec(*EX2)]
        it = run2(recs, require=['e1@Y', 'e2@U'])[3]
        consistent(self, it)
        self.assertEqual(it['end']['abs'], t('10:58'))
        self.assertFalse(run2(recs, require=['e1@Y', 'e2@V'])[3]['feasible'])        # apex V never reached


class TestChained(unittest.TestCase):
    """E2: one hop from inside e1 (back side) over J1 .. J2 into e2"""
    T2X = ('T2', [('Y', '10:20', '10:20'), ('U', '10:36', '10:36')])            # Y -> (J1, C, J2) -> U

    def test_chained_hop(self):
        H, _, _, it = run2([rec(*IN1), rec(*self.T2X), rec(*EX2)])
        consistent(self, it)
        self.assertEqual(it['end']['abs'], t('10:58'))
        l2 = it['legs'][1]
        self.assertEqual((l2['hop_kinds'], l2['tb'], l2['tb_part'], l2['km'], l2['from_off'], l2['to_off']),
                         (['E-chain'], 'e1+e2', 'link', 3.3, True, True))
        self.assertEqual((l2['from_idx'], l2['to_idx']), (2, 4))
        self.assertEqual([(x['iid'], x['apex'], x['legs'], x['extra_km']) for x in it['turnbacks']],
                         [('e1', 'Y', [0, 1], 1.4), ('e2', 'U', [1, 2], 1.2)])
        self.assertTrue(all(tr['off_route'] for tr in it['transfers']))
        # pass on both sides: the chained hop passes J1 and J2 (enter-stop at J1 / leave-stop at J2 is fine)
        in_stop = ('T1', [('A', '10:00', '10:00'), ('J1', '10:10', '10:11'), ('Y', '10:14', '10:14')])
        ex_stop = ('T3', [('U', '10:45', '10:45'), ('J2', '10:48', '10:49'), ('E', '10:58', '10:58')])
        it = run2([rec(*in_stop), rec(*self.T2X), rec(*ex_stop)], k1='pass', k2='pass')[3]
        consistent(self, it)
        self.assertEqual(it['end']['abs'], t('10:58'))
        self.assertEqual({x['kind'] for x in it['turnbacks']}, {'pass'})

    def test_chained_not_shortest_or_backwards(self):
        # Z -> U over a non-shortest stop sequence does not exist; and in the reverse direction e2 comes first,
        # so the same trains are useless (forward only)
        self.assertFalse(run2([rec(*IN1), rec(*self.T2X), rec(*EX2)], reverse=True)[3]['feasible'])
        H = run2([rec(*self.T2X)])[0]
        self.assertEqual([S.HK_NAMES[H.hk[h]] for h in range(H.n)], ['E-chain'])

    def test_on_board_rules(self):
        # (a) on board E-back Z -> Y, then chained Y -> U: allowed
        t1z = ('T1', [('A', '10:00', '10:00'), ('Z', '10:12', '10:12')])
        bk = rec('T2', [('Z', '10:16', '10:16'), ('Y', '10:19', '10:20'), ('U', '10:36', '10:36')])
        it = run2([rec(*t1z), bk, rec(*EX2)])[3]
        consistent(self, it)
        self.assertEqual(it['legs'][1]['hop_kinds'], ['E-back', 'E-chain'])
        self.assertEqual(it['turnbacks'][0]['apex'], 'Z')
        # (b) chained Y -> U, then on board E-out U -> V: allowed
        out = rec('T2', [('Y', '10:20', '10:20'), ('U', '10:36', '10:37'), ('V', '10:40', '10:40')])
        exv = rec('T3', [('V', '10:45', '10:45'), ('E', '11:05', '11:05')])
        it = run2([rec(*IN1), out, exv])[3]
        consistent(self, it)
        self.assertEqual(it['legs'][1]['hop_kinds'], ['E-chain', 'E-out'])
        # (c) on board into e1 out to its apex Z and straight on with the chained hop (reversal at the apex, the
        #     one place where out- and back-position coincide): not allowed
        rv = rec('T1', [('A', '10:00', '10:00'), ('Z', '10:12', '10:13'), ('U', '10:33', '10:33')])
        self.assertFalse(run2([rv, rec(*EX2)])[3]['feasible'])
        rv['stops'][1] = ('Z', t('10:12'), t('10:16'))                          # 4 min = transfer time: change
        it = run2([rv, rec(*EX2)])[3]
        consistent(self, it)
        self.assertEqual((it['n_legs'], [l['hop_kinds'] for l in it['legs']][1]), (3, ['E-chain']))
        # (d) chained into e2 out to its apex V and straight back out over J2: not allowed on board
        rv2 = rec('T2', [('Y', '10:20', '10:20'), ('V', '10:38', '10:39'), ('D', '10:47', '10:47'),
                         ('E', '10:52', '10:52')])
        self.assertFalse(run2([rec(*IN1), rv2])[3]['feasible'])
        rv2['stops'][1] = ('V', t('10:38'), t('10:42'))
        it = run2([rec(*IN1), rv2])[3]
        consistent(self, it)
        self.assertEqual([l['hop_kinds'] for l in it['legs']], [['E-in'], ['E-chain'], ['E-exit', 'M']])

    def test_real_path(self):
        # a shortcut Y - U (5) makes Y -> U a hop over the shortcut, not over J1 .. J2: no chained interpretation
        recs = [rec(*IN1), rec(*self.T2X), rec(*EX2)]
        it = run(recs, rl=rules2(), route=ROUTE2, segs=SEGS2 + [('Y', 'U', 5)])[3]
        self.assertFalse(it['feasible'])

    def test_not_within_one_junction(self):
        # a second section at J1 (J1 - W): a hop Y -> (J1) -> W would ride two sections of ONE junction
        segs = SEGS2 + [('J1', 'W', 5)]
        rl = rules2()
        rl['rules'] += rules(pattern=('B', 'J1', 'C'), section=('J1', 'W'), iid='e1w', junction='J1')['rules']
        recs = [rec(*IN1), rec('T2', [('Y', '10:20', '10:20'), ('W', '10:30', '10:30')]),
                rec('T3', [('W', '10:40', '10:40'), ('E', '11:20', '11:20')])]
        H, _, _, it = run(recs, rl=rl, route=ROUTE2, segs=segs)
        self.assertEqual(len(H.route.exc), 3)
        self.assertFalse(it['feasible'])
        self.assertFalse(any(H.hk[h] == S.HK_CH for h in range(H.n)))

    def test_required(self):
        recs = [rec(*IN1), rec(*self.T2X), rec(*EX2)]
        self.assertFalse(run2(recs, require=['e1'])[3]['feasible'])         # apex Z: the chain leaves from Y
        self.assertTrue(run2(recs, require=['e1@Y'])[3]['feasible'])
        self.assertFalse(run2(recs, require=['e2'])[3]['feasible'])         # apex V never reached
        self.assertTrue(run2(recs, require=['e2@U'])[3]['feasible'])

    def test_required_in_between_is_not_skipped(self):
        # a third excursion e3 at C (between J1 and J2), required: the chained hop would skip it
        segs = SEGS2 + [('C', 'W', 5)]
        rl = rules2()
        rl['rules'] += rules(pattern=('J1', 'C', 'J2'), section=('C', 'W'), iid='e3', junction='C')['rules']
        recs = [rec(*IN1), rec(*self.T2X), rec(*EX2)]
        kw = dict(rl=rl, route=ROUTE2, segs=segs, tcfg={'default': 4, 'stations': {'J1': 30, 'J2': 30}})
        self.assertTrue(run(recs, **kw)[3]['feasible'])
        H, _, _, it = run(recs, require=['e3'], **kw)
        self.assertFalse(it['feasible'])
        self.assertFalse(any(H.hk[h] == S.HK_CH for h in range(H.n)))


class TestOverlapEnds(unittest.TestCase):
    """--tb-overlap ends and the overlap levels (policy S1)"""

    def matched(self, section, overlap, segs=SEGS_OV + [('Y', 'B', 10)]):
        rt = S.Route(ROUTE, S.Network(segs), tb=S.TBConfig('a', overlap, rules(section=section)))
        return [(m['section'], m['overlap_stations'], m['overlap_level']) for m in rt.tb_info['matched']], rt

    def test_levels_and_cuts(self):
        sec = ('J', 'Y', 'Z', 'D')                        # D = R[-1]
        self.assertEqual(self.matched(sec, 'forbid')[0], [(['J', 'Y', 'Z'], [], 0)])
        self.assertEqual(self.matched(sec, 'ends')[0], [(['J', 'Y', 'Z'], [], 0)])
        self.assertEqual(self.matched(sec, 'allow')[0], [(['J', 'Y', 'Z', 'D'], ['D'], 3)])
        sec = ('J', 'C', 'D')                             # J-C is an edge of R; D = R[-1]
        self.assertEqual(self.matched(sec, 'forbid')[0], [])
        self.assertEqual(self.matched(sec, 'ends')[0], [(['J', 'C'], ['C'], 2)])
        self.assertEqual(self.matched(sec, 'allow')[0], [(['J', 'C', 'D'], ['C', 'D'], 3)])
        sec = ('J', 'Y', 'B')                             # B on R, Y-B is not an edge of R
        self.assertEqual(self.matched(sec, 'forbid')[0], [(['J', 'Y'], [], 0)])
        self.assertEqual(self.matched(sec, 'ends')[0], [(['J', 'Y', 'B'], ['B'], 1)])
        self.assertEqual(self.matched(sec, 'allow')[0], [(['J', 'Y', 'B'], ['B'], 1)])
        sec = ('J', 'B', 'A')                             # A = R[0]: ends cuts there as well
        self.assertEqual(self.matched(sec, 'ends')[0], [(['J', 'B'], ['B'], 2)])
        self.assertEqual(self.matched(sec, 'allow')[0], [(['J', 'B', 'A'], ['B', 'A'], 3)])
        self.assertEqual(S.overlap_levels(['J', 'C', 'D'], ROUTE, {s: i for i, s in enumerate(ROUTE)}), [0, 2, 3])
        # a section whose first station is the route's end: dropped with ends
        rt = self.matched(('J', 'D'), 'ends', SEGS + [('J', 'D', 5)])[1]
        self.assertEqual((rt.tb_info['matched'], rt.tb_info['dropped'][0]['iid']), ([], 't1'))
        with self.assertRaisesRegex(ValueError, 'cut away by --tb-overlap ends'):
            S.Route(ROUTE, S.Network(SEGS + [('J', 'D', 5)]),
                    tb=S.TBConfig('a', 'ends', rules(section=('J', 'D')), require=['t1']))
        with self.assertRaises(ValueError):
            S.TBConfig('a', 'sometimes')

    def test_ridden_level_vs_section_level(self):
        # allow keeps J-Y-Z-D (level 3), the rider turns at Z (level 0); Z-D is long so the exit runs Z..J..D
        segs = SEGS + [('Z', 'D', 50)]
        rl = rules(section=('J', 'Y', 'Z', 'D'))
        recs = [rec('L1', [('A', '10:00', '10:00'), ('Z', '10:20', '10:20')]),
                rec('L2', [('Z', '10:30', '10:30'), ('C', '10:45', '10:45'), ('D', '10:50', '10:50')])]
        for ov, lv_sec in (('allow', 3), ('ends', 0)):
            it = run(recs, rl=rl, segs=segs, overlap=ov)[3]
            consistent(self, it)
            self.assertEqual(it['turnback_cfg']['matched'][0]['overlap_level'], lv_sec)
            self.assertEqual((it['turnbacks'][0]['apex'], it['turnbacks'][0]['overlap_level'],
                              it['max_overlap_level']), ('Z', 0, 0))
        it = run(TestOptional().recs(with_branch=False))[3]
        self.assertEqual((it['turnbacks'], it['max_overlap_level']), ([], 0))

    def test_ends_rides_level_2(self):
        # section J, C (an edge of R): with ends the rider may go J -> C and back to J, then on
        rl = rules(section=('J', 'C', 'D'))
        recs = [rec('L1', [('A', '10:00', '10:00'), ('B', '10:05', '10:05'), ('J', '10:10', '10:10'),
                           ('C', '10:15', '10:15')]),
                rec('L2', [('C', '10:20', '10:20'), ('J', '10:25', '10:25')]),
                rec('L3', [('J', '10:30', '10:30'), ('C', '10:35', '10:35'), ('D', '10:40', '10:40')])]
        self.assertEqual(run(recs, rl=rl, mode='off')[3]['end']['abs'], t('10:40'))
        it = run(recs, rl=rl, overlap='ends', require=['t1'])[3]
        consistent(self, it)
        self.assertEqual((it['end']['abs'], it['turnbacks'][0]['overlap_level'], it['max_overlap_level'],
                          it['ridden_km']), (t('10:40'), 2, 2, 6.0))
        self.assertFalse(run(recs, rl=rl, overlap='forbid', require=())[3]['turnback_cfg']['matched'])


class TestLtdExp(unittest.TestCase):
    """--ltdexp no | tb | all"""
    LTD = 'JR-East.LimitedExpress'

    def recs(self, exit_stops_at_j=False, main_ltd=False):
        st = [('Y', '10:20', '10:20')] + ([('J', '10:25', '10:25')] if exit_stops_at_j else []) + \
             [('D', '10:35', '10:35')]
        r = [rec('L1', [('A', '10:00', '10:00'), ('Y', '10:15', '10:15')]), rec('X', st, typ=self.LTD)]
        if main_ltd:
            r.append(rec('XM', [('A', '09:00', '09:00'), ('D', '09:30', '09:30')], typ=self.LTD))
        return r

    def test_section_hops(self):
        self.assertFalse(run(self.recs(), ltdexp='no')[3]['feasible'])
        for lx in ('tb', 'all', True):
            with self.subTest(ltdexp=lx):
                it = run(self.recs(), ltdexp=lx)[3]
                consistent(self, it)
                self.assertEqual((it['end']['abs'], it['ltdexp_legs']), (t('10:35'), 1))
                self.assertEqual([l['ltdexp'] for l in it['legs']], [False, True])

    def test_never_as_main_hop(self):
        # an express A -> D on the main route: usable with all, never with tb (M hop)
        it = run(self.recs(main_ltd=True), ltdexp='all')[3]
        self.assertEqual((it['end']['abs'], it['turnbacks']), (t('09:30'), []))
        it = run(self.recs(main_ltd=True), ltdexp='tb')[3]
        self.assertEqual(it['end']['abs'], t('10:35'))
        H = run(self.recs(main_ltd=True), ltdexp='tb')[0]
        self.assertFalse(any(H.recs[H.rec[h]][0]['id'] == 'XM' for h in range(H.n)))

    def test_no_j2_copy(self):
        # the express stops at J after the section: Y -> J is E-exit (ok), J -> C -> D would be the J2 copy of an
        # M hop (not with tb): the rider must leave it at J; a local J -> D completes the trip
        it = run(self.recs(exit_stops_at_j=True), ltdexp='all')[3]
        self.assertEqual((it['end']['abs'], it['n_legs']), (t('10:35'), 2))
        self.assertFalse(run(self.recs(exit_stops_at_j=True), ltdexp='tb')[3]['feasible'])
        recs = self.recs(exit_stops_at_j=True) + [rec('L3', [('J', '10:40', '10:40'), ('D', '10:50', '10:50')])]
        it = run(recs, ltdexp='tb')[3]
        consistent(self, it)
        self.assertEqual((it['end']['abs'], [l['train'] for l in it['legs']], it['ltdexp_legs']),
                         (t('10:50'), ['L1', 'X', 'L3'], 1))
        self.assertEqual(it['legs'][1]['hop_kinds'], ['E-exit'])

    def test_off_mode_tb_is_no(self):
        recs = self.recs(main_ltd=True)
        net = S.Network(SEGS)
        P = S.Params(S.Transfers({'default': 4}), 1515, 1695, set())
        for mode in ('off', 'a'):
            # no matched excursion (mode off, or a pattern that does not match): tb = no
            tb = S.TBConfig(mode, 'forbid', rules(pattern=('X1', 'X2')))
            H = S.Hops(S.Route(ROUTE, net, 'test', tb=tb), [(recs, 0, 'day0')], 'tb')
            self.assertFalse(any('LimitedExpress' in H.recs[H.rec[h]][0]['type'] for h in range(H.n)))
            self.assertIsNone(S.search(H, P, t('04:00'))['best'])
        with self.assertRaises(ValueError):
            S.Hops(S.Route(ROUTE, net), [(recs, 0, 'day0')], 'maybe')

    def test_flags(self):
        import argparse
        base = dict(calendar='c', days=2, no_allnight=True, min_transfer_scale=1.0, default_transfer=None,
                    w_start='25:15', w_end='28:15', allnight='x', tb_overlap='forbid', tb_rules=None,
                    tb_require=None, tb_disable=None)
        f = lambda **kw: S.flags_dict(argparse.Namespace(**{**base, **kw}))
        self.assertNotIn('ltdexp', f(turnback='off', allow_ltdexp=False, ltdexp=None))
        self.assertEqual(f(turnback='off', allow_ltdexp=True, ltdexp=None)['allow_ltdexp'], True)
        self.assertEqual(f(turnback='off', allow_ltdexp=False, ltdexp='tb')['ltdexp'], 'tb')
        d = f(turnback='a', allow_ltdexp=False, ltdexp=None)
        self.assertEqual((d['ltdexp'], d['allow_ltdexp']), ('no', False))
        d = f(turnback='a', allow_ltdexp=False, ltdexp='all')
        self.assertEqual((d['ltdexp'], d['allow_ltdexp']), ('all', True))


class TestCompound(unittest.TestCase):
    def test_unsupported_never_used(self):
        rl = rules()
        rl['rules'][0]['instances'][0].update({'pre_junction': 'J', 'pre_section': ['J', 'Y']})
        recs = TestNeeded().recs()
        _, _, _, it = run(recs, rl=rl)
        self.assertFalse(it['feasible'])
        self.assertEqual((it['turnback_cfg']['unsupported'], it['turnback_cfg']['matched']), (['t1'], []))
        with self.assertRaisesRegex(ValueError, 'compound'):
            run(recs, rl=rl, require=['t1'])


class TestOffUnchanged(unittest.TestCase):
    def test_route_without_matches_has_no_extra_positions(self):
        rt = S.Route(ROUTE, S.Network(SEGS), tb=S.TBConfig('a', 'forbid', rules(pattern=('X1', 'X2'))))
        self.assertEqual((rt.npos, rt.exc, rt.twin), (5, [], None))
        rt = S.Route(ROUTE, S.Network(SEGS))
        self.assertIsNone(rt.tb)


# -------------------------------------------------------------------------------------------------- real data
# A 1062.3 km result that another enthusiast's independent project once accepted and later rejected: on top of this
# 1035.1 km route (the station sequence of our own mf002, reversed) it rode 新川崎 -> 鶴見 -> 横浜 -> 鶴見 and on to
# 新子安 -> 横浜 again (第160条の2第7号 used although the route does NOT turn at 鶴見 towards 川崎 / 国道 / 大口: a second
# reversal at 鶴見).  The rule text is quoted in research/turnback_text.md; 鶴見問題 in research/turnback_crosscheck.md.
TSURUMI_REJECTED_ROUTE = """
馬橋 北松戸 松戸 金町 亀有 綾瀬 北千住 南千住 三河島 日暮里 西日暮里 田端 駒込 巣鴨 大塚 池袋 目白 高田馬場 新大久保 新宿
大久保(中) 東中野 中野 高円寺 阿佐ケ谷 荻窪 西荻窪 吉祥寺 三鷹 武蔵境 東小金井 武蔵小金井 国分寺 西国分寺 新小平 新秋津 東所沢
新座 北朝霞 西浦和 武蔵浦和 北戸田 戸田(北) 戸田公園 浮間舟渡 北赤羽 赤羽 川口 西川口 蕨 南浦和 東浦和 東川口 南越谷
越谷レイクタウン 吉川 吉川美南 新三郷 三郷(武蔵) 南流山 新松戸 新八柱 東松戸 市川大野 船橋法典 西船橋 船橋 東船橋 津田沼 幕張本郷
幕張 新検見川 稲毛 西千葉 千葉 東千葉 都賀 四街道 物井 佐倉 酒々井 成田 久住 滑河 下総神崎 大戸 佐原 香取 水郷 小見川 笹川
下総橘 下総豊里 椎柴 松岸 猿田 倉橋 飯岡 旭(総) 干潟 八日市場 飯倉 横芝 松尾 成東 求名 東金 福俵 大網 永田 本納 新茂原 茂原
八積 上総一ノ宮 東浪見 太東 長者町 三門 大原 浪花 御宿 勝浦 鵜原 上総興津 行川アイランド 安房小湊 安房天津 安房鴨川 太海 江見
和田浦 南三原 千歳(房) 千倉 九重 館山 那古船形 富浦(房) 岩井 安房勝山 保田 浜金谷 竹岡 上総湊 佐貫町 大貫 青堀 君津 木更津 巌根
袖ケ浦 長浦 姉ケ崎 五井 八幡宿 浜野 蘇我 千葉みなと 稲毛海岸 検見川浜 海浜幕張 幕張豊砂 新習志野 南船橋 二俣新町 市川塩浜 新浦安
舞浜 葛西臨海公園 新木場 潮見 越中島 八丁堀 東京 新日本橋 馬喰町 錦糸町 両国 浅草橋 秋葉原 神田 御茶ノ水 水道橋 飯田橋 市ケ谷
四ツ谷 信濃町 千駄ケ谷 代々木 原宿 渋谷 恵比寿 目黒 五反田 大崎 品川 大井町 大森 蒲田 川崎 尻手 矢向 鹿島田 平間 向河原 武蔵小杉
新川崎 鶴見 新子安 東神奈川 横浜 桜木町 関内 石川町 山手 根岸(岸) 磯子 新杉田 洋光台 港南台 本郷台 大船 藤沢 辻堂 茅ケ崎 北茅ケ崎
香川 寒川 宮山 倉見 門沢橋 社家 厚木 海老名 入谷 相武台下 下溝 原当麻 番田 上溝 南橋本 橋本(横) 相原 八王子みなみ野 片倉 八王子
豊田 日野 立川 西立川 東中神 中神 昭島 拝島 東福生 箱根ケ崎 金子 東飯能 高麗川 武蔵高萩 笠幡 的場 西川越 川越 南古谷 指扇 西大宮
日進(川) 大宮 宮原 上尾 北上尾 桶川 北本 鴻巣 北鴻巣 吹上 行田 熊谷 籠原 深谷 岡部 本庄 神保原 新町 倉賀野 高崎 高崎問屋町 井野
新前橋 前橋 前橋大島 駒形 伊勢崎 国定 岩宿 桐生 小俣 山前 足利 あしかがフラワーパーク 富田(両) 佐野 岩舟 大平下 栃木 思川 小山
小田林 結城 東結城 川島 玉戸 下館 新治 大和 岩瀬 羽黒 福原 稲田 笠間 宍戸 友部 岩間 羽鳥 石岡 高浜 神立 土浦 荒川沖
ひたち野うしく 牛久 龍ケ崎市 藤代 取手 天王台 我孫子 北柏 柏 南柏 北小金""".split()
# instances whose junction or section lies around 鶴見 (第160条の2第4-7号)
TSURUMI_AREA = {'羽沢横浜国大', '武蔵小杉', '新川崎', '鶴見', '新子安', '東神奈川', '横浜'}


@unittest.skipIf(os.environ.get('TB_SYNTH_ONLY') or
                 not os.path.exists(os.path.join(ROOT, 'data/parquet/tokyo_segments.parquet')),
                 'real-data tests disabled')
class TestTsurumiDoubleReversal(unittest.TestCase):
    """regression: a route that passes 鶴見 from 新川崎 towards 新子安・横浜 may not ride 鶴見 -> 横浜 -> 鶴見"""

    @classmethod
    def setUpClass(cls):
        cls.net = S.load_network()
        with open(S.DEF_TB_RULES, encoding='utf-8') as f:
            cls.rules = json.load(f)
        cls.inst = {i['iid']: i for r in cls.rules['rules'] for i in r['instances']}

    def matches(self, R, mode, overlap, reverse=False):
        """every instance of the rules file the route touches: matched (incl. merged iids), unsupported, dropped"""
        rt = S.Route(R, self.net, 'tsurumi', reverse, tb=S.TBConfig(mode, overlap, self.rules))
        info = rt.tb_info
        return ([i for m in info['matched'] for i in m['iids']] + list(info['unsupported']) +
                [d['iid'] for d in info['dropped']])

    def near_tsurumi(self, iid):
        i = self.inst[iid]
        return i['junction'] in TSURUMI_AREA or bool(TSURUMI_AREA & set(i['section'][1:]))

    def test_whole_route(self):
        R = TSURUMI_REJECTED_ROUTE
        self.assertEqual(len(R), 342)
        self.assertEqual(S.Route(R, self.net).cum[-1], 10351)                # 1035.1 km, a simple path of our graph
        self.assertIn(['武蔵小杉', '新川崎', '鶴見', '新子安', '東神奈川', '横浜', '桜木町'],
                      [R[k:k + 7] for k in range(len(R) - 6)])
        for mode in ('a', 'grey'):
            for overlap in S.TB_OVERLAP:
                for reverse in (False, True):
                    got = self.matches(R, mode, overlap, reverse)
                    self.assertTrue(got, 'the route matches other instances (日暮里, 代々木, ...): matcher works')
                    self.assertEqual([i for i in got if self.near_tsurumi(i)], [], (mode, overlap, reverse))

    def test_local_shapes(self):
        tail = ['新川崎', '鶴見', '新子安', '東神奈川', '横浜', '桜木町']
        for head in ([], ['武蔵小杉'], ['西大井', '武蔵小杉'], ['向河原', '武蔵小杉'], ['武蔵中原', '武蔵小杉']):
            for R in (head + tail, head + tail[:-1]):              # on past 横浜, or ending at 横浜
                for mode in ('a', 'grey'):
                    for overlap in S.TB_OVERLAP:
                        for reverse in (False, True):
                            self.assertEqual(self.matches(R, mode, overlap, reverse), [], (R, mode, overlap, reverse))
        # control: the same approach turning at 鶴見 towards 川崎 is the case 第160条の2第7号 allows
        got = self.matches(['新川崎', '鶴見', '川崎', '尻手'], 'a', 'forbid')
        self.assertIn('160-2-7a-n', got)
        # 鶴見問題 (rules v3, research/turnback_crosscheck.md P1): coming from 品川 via 西大井 (西大井 is not "以遠"), no
        # 160-2-7 instance may match, whatever the 鶴見 side does; the pre-v3 table (pattern from an unanchored 新川崎)
        # matched these.  Added by the verifier of the railway-specific hop paths (2026-12-10): the shapes above never matched the pre-v3 table either.
        for far in (['川崎', '蒲田'], ['国道'], ['新子安', '東神奈川', '大口'], [], ['新子安'], ['新子安', '東神奈川']):
            R = ['大崎', '品川', '西大井', '武蔵小杉', '新川崎', '鶴見'] + far
            for mode in ('a', 'grey'):
                for overlap in S.TB_OVERLAP:
                    for reverse in (False, True):
                        got = self.matches(R, mode, overlap, reverse)
                        self.assertEqual([i for i in got if i.startswith('160-2-7')], [], (R, mode, overlap, reverse))


@unittest.skipIf(os.environ.get('TB_SYNTH_ONLY') or not os.path.exists(os.path.join(ROOT, 'data/parquet')),
                 'real-data tests disabled')
class TestRealData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.net = S.load_network()
        recs = S.load_records()
        an, A, cancels = S.load_night(S.DEF_ALLNIGHT)
        cls.ds = S.day_sets_for(recs, 2, an, cancels)
        cls.P = S.Params(S.load_transfers(S.DEF_TRANSFERS, 1.0, None), 1515, 1695, A)

    def H(self, path, rev, mode='off', overlap='forbid', require=(), ltdexp='no'):
        with open(os.path.join(ROOT, path), encoding='utf-8') as f:
            r = json.load(f)
        rt = S.Route(r['stations'], self.net, r['id'], rev, tb=S.TBConfig(mode, overlap, require=require))
        return S.Hops(rt, self.ds, ltdexp)

    def plan(self, H):
        """as 'schedule.py plan' (start 04:00, latest first boarding 25:15)"""
        it = S.build_itinerary(H, self.P, S.search(H, self.P, 240, latest_board=1515))
        if it['feasible']:
            consistent(self, it)
        return it

    def feasible(self, H):
        return S.profile(H, self.P, 240, 960, jobs=1)[2]

    def check_best(self, H):
        d, a = min(self.feasible(H), key=lambda x: (x[1], -x[0]))
        it = S.plan_for(H, self.P, d)
        self.assertEqual(it['end']['abs'], a)
        consistent(self, it)
        return it

    def test_off_mode_cli_regression(self):
        base = os.path.join(ROOT, 'data/work/tb_baseline/before')
        if not os.path.isdir(base):
            self.skipTest('no baseline dir')
        tmp = os.path.join(ROOT, 'data/work/tb_baseline/test_tmp')
        os.makedirs(tmp, exist_ok=True)
        cmds = [('plan_mf002_fwd.json', ['plan', 'out/routes/mf002.json']),
                ('plan_ld210_1_fwd.json', ['plan', 'out/routes/ld210_1.json']),
                ('plan_mf003_rev.json', ['plan', 'out/routes/mf003.json', '--reverse']),
                ('opt_mf001_fwd.json', ['options', 'out/routes/mf001.json']),
                ('explain_mf014_fwd.json', ['explain', 'out/routes/mf014.json'])]
        # the baseline predates the overnight-wait policy (2026-12-11): run without it (--no-night-extra) and compare
        # byte for byte after dropping the one new flag field flags.night_wait_extra (= [])
        for name, cmd in cmds:
            for extra in ([], ['--turnback', 'off']):
                out = os.path.join(tmp, name)
                subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'src/schedule.py')] + cmd + extra +
                               ['--no-night-extra', '--out', out], cwd=ROOT, check=True, capture_output=True)
                with self.subTest(cmd=name, extra=extra):
                    with open(out, encoding='utf-8') as f, open(os.path.join(base, name), 'rb') as g:
                        d = json.load(f)
                        self.assertEqual(d['flags'].pop('night_wait_extra'), [])
                        self.assertEqual(json.dumps(d, ensure_ascii=False, indent=1).encode('utf-8'), g.read())

    def test_ld210_1(self):
        """国道-横浜: 新川崎 -> 鶴見 -> 新子安 -> 東神奈川 -> 大口 needs 160-2-7c-c (横須賀線 does not stop at 鶴見); its
        section 東神奈川-横浜 ends at the route's own last station 横浜 (overlap level 3): only --tb-overlap allow"""
        got = {}
        for rev in (False, True):
            self.assertEqual(self.feasible(self.H('out/routes/ld210_1.json', rev)), [])
            for ov in ('forbid', 'ends', 'allow'):
                H = self.H('out/routes/ld210_1.json', rev, 'a', ov)
                got[rev, ov] = bool(self.feasible(H))
                if ov == 'allow':
                    self.assertEqual(sorted(i for m in H.route.tb_info['matched'] for i in m['iids']),
                                     ['160-2-7c-c', '160-4-higashikanagawa', '160-4-yoyogi'])
                if got[rev, ov]:
                    it = self.check_best(H)
                    tb = {x['iid']: x for x in it['turnbacks']}
                    self.assertIn('160-2-7c-c', tb)
                    self.assertEqual((tb['160-2-7c-c']['overlap_level'], it['max_overlap_level']), (3, 3))
        print('\n  ld210_1 feasible with --turnback a: ' + str(got), file=sys.stderr)
        self.assertEqual(got, {(r, ov): ov == 'allow' for r in (False, True) for ov in ('forbid', 'ends', 'allow')})

    def test_mf001_tokyo_turnbacks(self):
        """champion 北小金-馬橋 1035.4 km: 160-2-1@東京 + 160-4-kanda@東京 with a limited express (神田 is passed only by
        中央線 特急 on this route's side) = 1049.6 km; 160-2-1@東京 alone without one = 1047.0 km"""
        for rev in (False, True):
            it = self.plan(self.H('out/routes/mf001.json', rev, 'a', 'ends', ['160-2-1@東京', '160-4-kanda@東京'], 'tb'))
            self.assertEqual((it['ridden_km'], it['max_overlap_level'], it['ltdexp_legs']), (1049.6, 2, 1))
            self.assertEqual(sorted((x['iid'], x['apex'], x['overlap_level']) for x in it['turnbacks']),
                             [('160-2-1', '東京', 2), ('160-4-kanda', '東京', 1)])
            ltd, = [l for l in it['legs'] if l['ltdexp']]
            self.assertIn('160-4-kanda', ltd['tb'])
            self.assertFalse(self.plan(self.H('out/routes/mf001.json', rev, 'a', 'ends',
                                              ['160-2-1@東京', '160-4-kanda@東京']))['feasible'])
            it = self.plan(self.H('out/routes/mf001.json', rev, 'a', 'ends', ['160-2-1@東京']))
            self.assertEqual((it['ridden_km'], it['ltdexp_legs']), (1047.0, 0))

    def test_mf002_chained_ltdexp(self):
        """mf002: the 代々木 and 神田 sections are linked by ONE limited-express hop 新宿 <-> 東京 (E-chain)"""
        for rev in (False, True):
            req = ['160-2-1@東京', '160-4-kanda@東京', '160-4-yoyogi@新宿']
            it = self.plan(self.H('out/routes/mf002.json', rev, 'a', 'ends', req, 'tb'))
            self.assertEqual(it['ridden_km'], 1050.7)
            link, = [l for l in it['legs'] if l['tb_part'] == 'link']
            self.assertEqual((link['hop_kinds'], link['ltdexp'], set(link['tb'].split('+'))),
                             (['E-chain'], True, {'160-4-kanda', '160-4-yoyogi'}))
            it = self.plan(self.H('out/routes/mf002.json', rev, 'a', 'ends', ['160-2-1@東京', '160-4-yoyogi@新宿']))
            self.assertEqual(it['ridden_km'], 1048.1)

    def test_pp_208_230(self):
        """大川-安善: 大川支線 trains do not stop at 武蔵白石 (160-2-8a, section 武蔵白石-安善 overlaps the route)"""
        got = {}
        for rev in (False, True):
            self.assertEqual(self.feasible(self.H('out/routes_pairs/pp_208_230.json', rev)), [])
            for ov in ('forbid', 'allow'):
                H = self.H('out/routes_pairs/pp_208_230.json', rev, 'a', ov)
                got[rev, ov] = bool(self.feasible(H))
                if got[rev, ov]:
                    it = self.check_best(H)
                    self.assertIn('160-2-8a', [x['iid'] for x in it['turnbacks']])
        print('\n  pp_208_230 feasible with --turnback a: ' + str(got), file=sys.stderr)
        self.assertTrue(any(got.values()))

    def test_mf014(self):
        """日暮里 turn onto the 尾久 line: grade a has no rule (尾久問題), grey (oku-grey-m) is expected to work"""
        for rev in (False, True):
            self.assertEqual(self.feasible(self.H('out/routes/mf014.json', rev, 'a')), [])
        got = {rev: bool(self.feasible(self.H('out/routes/mf014.json', rev, 'grey'))) for rev in (False, True)}
        print('\n  mf014 feasible with --turnback grey: ' + str(got), file=sys.stderr)
        self.assertTrue(any(got.values()))
        for rev in (False, True):
            if got[rev]:
                it = self.check_best(self.H('out/routes/mf014.json', rev, 'grey'))
                self.assertEqual([x['iid'] for x in it['turnbacks']], ['oku-grey-m'])


if __name__ == '__main__':
    unittest.main()
