#!/usr/bin/env python3
"""Unit tests on synthetic data for the night-file steps that read JR's train pages (2026-12-17):
src/jr_arrivals.py (JR 着 from the record's own page column, Dated.T copies untouched, linked first stops, the
overnight-span guard) and src/boundary_links.py (per-column absolute times across midnight, the boundary audit:
a page-proven junction is linked, and a wrong minute at the junction is reported, not lost) and
src/build_dated_notes.py step (g) (boundary_step: chain copy across the boundary in both directions; the build stops
when a page shows the two numbers as one run but our junction minute differs, early or late, on either side, or
when a night record runs through the page's junction).
Nothing is read from data/: pages and records are built here.
Run: .venv/bin/python -I tests/test_jr_pages_steps.py -v
"""
import copy
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))
import boundary_links as BL  # noqa: E402
import build_dated_notes as BDN  # noqa: E402
import jr_arrivals as JA  # noqa: E402

D0, D1 = '2026-12-31', '2027-01-01'


def m(hhmm):
    h, mm = hhmm.split(':')
    return int(h) * 60 + int(mm)


def page(url, numbers, rows, date=D0, title='t'):
    """rows: [(station, [cell per column: (arr, dep) or None])] -> a page dict as src/jr_pages.train_pages() gives"""
    pg = {'url': url, 'file': url, 'title': title, 'numbers': numbers, 'run_days': {date: True}, 'stops': [],
          'columns': [{'col': c, 'number': n, 'stops': []} for c, n in enumerate(numbers)]}
    for st, cells in rows:
        fa = next((c[0] for c in cells if c and c[0]), None)
        fd = next((c[1] for c in cells if c and c[1]), None)
        pg['stops'].append((st, fa, fd))
        for c, cell in enumerate(cells):
            if cell:
                pg['columns'][c]['stops'].append((len(pg['stops']) - 1, st, cell[0], cell[1]))
    return pg


def rec(tid, number, stops, nxt=(), prv=()):
    return {'train_id': tid, 'number': number, 'next': list(nxt), 'prev': list(prv),
            'stops': [{'sid': s, 'name': s, 'arr': m(a), 'dep': m(d)} for s, a, d in stops]}


def night(recs, allnight):
    return {'trains': recs, 'replacements': [], 'allnight_stations': sorted(allnight), 'counts': {}, 'note': ''}


def ident(x):
    return x


class JRArrivals(unittest.TestCase):
    def run_apply(self, recs, pages, allnight=('P', 'Q', 'R')):
        out = night(copy.deepcopy(recs), allnight)
        JA.apply(out, pages, ident, P=lambda *a: None)
        return out, {r['train_id']: r for r in out['trains']}

    def test_own_column_only(self):
        # column 0 (another train) prints Q 20:05着 first in the row; the record's own column prints 20:08着
        pg = page('p1', ['9002M', '9001M'], [('P', [None, (None, '20:00')]),
                                              ('Q', [('20:05', '20:06'), ('20:08', '20:11')]),
                                              ('R', [None, ('20:20', None)])])
        r = rec('Official.X.9001M', '9001M', [('P', '20:00', '20:00'), ('Q', '20:10', '20:11'), ('R', '20:20', '20:20')])
        out, R = self.run_apply([r], [pg])
        self.assertEqual(R['Official.X.9001M']['stops'][1]['arr'], m('20:08'))
        self.assertEqual([x['new_arr'] for x in out['jr_arrivals']['applied']], ['20:08'])

    def test_departure_mismatch_no_page(self):
        pg = page('p1', ['9001M'], [('P', [(None, '20:00')]), ('Q', [('20:08', '20:12')]), ('R', [('20:20', None)])])
        r = rec('Official.X.9001M', '9001M', [('P', '20:00', '20:00'), ('Q', '20:10', '20:11'), ('R', '20:20', '20:20')])
        out, R = self.run_apply([r], [pg])
        self.assertEqual(R['Official.X.9001M']['stops'][1]['arr'], m('20:10'))
        self.assertEqual(len(out['jr_arrivals']['records_without_page']), 1)

    def test_dated_t_copy_untouched(self):
        pg = page('p1', ['1001G'], [('P', [(None, '20:00')]), ('Q', [('20:08', '20:11')]), ('R', [('20:20', None)])])
        r = rec('Dated.T.Yamanote.1001G.d0', '1001G', [('P', '20:00', '20:00'), ('Q', '20:10', '20:11'),
                                                         ('R', '20:20', '20:20')])
        out, R = self.run_apply([r], [pg])
        self.assertEqual(R['Dated.T.Yamanote.1001G.d0']['stops'][1]['arr'], m('20:10'))
        self.assertEqual(out['jr_arrivals']['applied'], [])
        self.assertTrue(any(x['record'].startswith('Dated.T.') for x in out['jr_arrivals']['report_only']))

    def test_linked_first_stop_follows(self):
        pa = page('pa', ['9005M'], [('P', [(None, '20:00')]), ('Q', [('20:08', None)])])
        pb = page('pb', ['9006M'], [('Q', [(None, '20:12')]), ('R', [('20:20', None)])])
        a = rec('Official.X.9005M', '9005M', [('P', '20:00', '20:00'), ('Q', '20:10', '20:10')],
                nxt=['Official.X.9006M'])
        b = rec('Official.X.9006M', '9006M', [('Q', '20:10', '20:12'), ('R', '20:20', '20:20')],
                prv=['Official.X.9005M'])
        out, R = self.run_apply([a, b], [pa, pb])
        self.assertEqual(R['Official.X.9005M']['stops'][-1]['arr'], m('20:08'))
        self.assertEqual(R['Official.X.9006M']['stops'][0]['arr'], m('20:08'))
        self.assertEqual(len(out['jr_arrivals']['propagated']), 1)

    def test_guard_overnight_span(self):
        # 26:08 着 at S2 (no window end crossed, but inside 24:30-29:00): stops outside the all-night set
        pg = page('p1', ['9003M'], [('S1', [(None, '26:00')]), ('S2', [('26:08', '26:12')]), ('S3', [('26:20', None)])])
        r = rec('Official.X.9003M', '9003M', [('S1', '26:00', '26:00'), ('S2', '26:10', '26:12'),
                                              ('S3', '26:20', '26:20')])
        with self.assertRaises(SystemExit):
            self.run_apply([r], [pg], allnight=('S1', 'S3'))
        out, R = self.run_apply([r], [pg], allnight=('S1', 'S2', 'S3'))
        self.assertEqual(R['Official.X.9003M']['stops'][1]['arr'], m('26:08'))


class Columns(unittest.TestCase):
    def test_after_midnight_column(self):
        # a 12/31 page: 9201G arrives X 27:58, 9301G leaves X 04:01 (printed as 04:01, i.e. 28:01)
        pg = page('p', ['9201G', '9301G'], [('A', [(None, '27:50'), None]), ('X', [('27:58', None), (None, '04:01')]),
                                             ('B', [None, ('04:05', None)])])
        ins = {i['numbers'][0]: i for i in BL.column_instances([pg], ident)}
        self.assertEqual(ins['9201G']['rows'][-1][2], m('27:58'))
        self.assertEqual(ins['9301G']['rows'][0][3], m('28:01'))
        self.assertEqual(ins['9301G']['rows'][1][2], m('28:05'))
        pg1 = copy.deepcopy(pg)
        pg1['run_days'] = {D1: True}
        ins1 = {i['numbers'][0]: i for i in BL.column_instances([pg1], ident)}
        self.assertEqual(ins1['9301G']['rows'][0][3], m('28:01') + 1440)


class TT:
    def __init__(self, recs):
        self.recs = {r['id']: r for r in recs}
        self.by_num = {}
        for r in recs:
            self.by_num.setdefault(r['number'], []).append(r)


class Boundary(unittest.TestCase):
    def setUp(self):
        # regular 500G (1/1): X 05:35 -> Y 05:40; JR's 1/1 page: 400G Z 05:20 -> X 05:34着 05:35発 (500G) -> Y 05:40
        self.reg = {'id': 'R.500G', 'number': '500G', 'railway': 'R', 'next': [], 'prev': [],
                    'stops': [('X', m('05:35'), m('05:35')), ('Y', m('05:40'), m('05:40'))]}
        self.pg = page('p', ['400G', '500G'], [('Z', [(None, '05:20'), None]),
                                               ('X', [('05:34', None), (None, '05:35')]),
                                               ('Y', [None, ('05:40', None)])], date=D1)

    def audit(self, arr_x):
        n = {'train_id': 'Official.R.400G.d1', 'number': '400G', 'railway': 'R', 'next': [], 'prev': [],
             'stops': [{'sid': 'Z', 'arr': m('29:20'), 'dep': m('29:20')},
                       {'sid': 'X', 'arr': m(arr_x), 'dep': m(arr_x)}]}
        W = BL.World(TT([self.reg]), [n], [])
        return BL.audit(W, [self.pg], ident)

    def test_page_junction_links(self):
        res = [c for c in self.audit('29:34') if c['numbers'] == ['400G', '500G']]
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]['outcome'], 'link')
        self.assertEqual(res[0]['link_evidence'][0]['compare']['differences'], [])

    def test_wrong_minute_is_reported(self):
        # our 400G arrives 05:36, after 500G leaves: found through the page (tolerance), kept, not decided
        res = [c for c in self.audit('29:36') if c['numbers'] == ['400G', '500G']]
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]['outcome'], 'not linked: second departs before the first arrives')
        self.assertTrue(any(s.startswith('(p)') for s in res[0]['sources']))


def reg(rid, number, stops, nxt=(), prv=(), railway='R'):
    """an open-data record as build_allnight_official.OpenTT keeps it (service-day minutes)"""
    return {'id': rid, 'number': number, 'railway': railway, 'direction': 'D', 'type': 'JR-East.Local',
            'next': list(nxt), 'prev': list(prv), 'stops': [(s, m(a), m(d)) for s, a, d in stops]}


def nrec(tid, number, stops, railway='R'):
    """a night-file record (absolute minutes)"""
    return {'train_id': tid, 'number': number, 'railway': railway, 'next': [], 'prev': [],
            'stops': [{'sid': s, 'name': s, 'arr': m(a), 'dep': m(d)} for s, a, d in stops]}


class StepG(unittest.TestCase):
    """build_dated_notes.boundary_step on synthetic records and pages (no project data)"""

    def run_step(self, regs, nights, cancels, pages):
        tt = TT(regs)
        copied = {}
        closure, _, copy_records, cancel_of = BDN.record_helpers(
            tt, {r['train_id'] for r in nights}, {}, lambda rid, stops: 'dest', copied)
        res = BDN.boundary_step(tt, nights, cancels, pages, ident, closure, cancel_of, copy_records, copied)
        return tt, res

    # --- night first (1/1 400G night -> 500G regular -> 600G regular), the regular next chain is copied
    def night_first(self, arr_x='29:34'):
        regs = [reg('JR-East.R.400G.SH', '400G', [('Z', '05:20', '05:20'), ('X', '05:34', '05:34')],
                    nxt=['JR-East.R.500G.SH']),
                reg('JR-East.R.500G.SH', '500G', [('X', '05:35', '05:35'), ('Y', '05:40', '05:40')],
                    nxt=['JR-East.R.600G.SH'], prv=['JR-East.R.400G.SH']),
                reg('JR-East.R.600G.SH', '600G', [('Y', '05:40', '05:45'), ('W', '06:00', '06:00')],
                    prv=['JR-East.R.500G.SH'])]
        nights = [nrec('Official.R.400G.d1', '400G', [('Z', '29:20', '29:20'), ('X', arr_x, arr_x)])]
        cancels = [{'number': '400G', 'day': 1, 'railways': ['R']}]
        pg = page('https://example.invalid/2612/train/000/000001.html', ['400G', '500G'],
                  [('Z', [(None, '05:20'), None]), ('X', [('05:34', None), (None, '05:35')]),
                   ('Y', [None, ('05:40', None)])], date=D1)
        return regs, nights, cancels, [pg]

    # --- regular first (12/31 2212G regular <- 2112G regular, -> 2312G night), the regular prev chain is copied
    def regular_first(self, dep_x='23:49'):
        regs = [reg('JR-East.R.2112G.SH', '2112G', [('W', '22:30', '22:30'), ('Y', '22:45', '22:46')],
                    nxt=['JR-East.R.2212G.SH']),
                reg('JR-East.R.2212G.SH', '2212G', [('Y', '22:46', '22:46'), ('X', '23:48', '23:48')],
                    nxt=['JR-East.R.2312G.SH'], prv=['JR-East.R.2112G.SH']),
                reg('JR-East.R.2312G.SH', '2312G', [('X', '23:49', '23:49'), ('V', '23:55', '23:55')],
                    prv=['JR-East.R.2212G.SH'])]
        nights = [nrec('Official.R.2312G.d0', '2312G', [('X', dep_x, dep_x), ('V', '24:57', '24:57')])]
        cancels = [{'number': '2312G', 'day': 0, 'railways': ['R']}]
        pg = page('https://example.invalid/2612/train/000/000002.html', ['2212G', '2312G'],
                  [('Y', [(None, '22:46'), None]), ('X', [('23:48', None), (None, '23:49')]),
                   ('V', [None, ('24:57', None)])], date=D0)
        return regs, nights, cancels, [pg]

    def test_chain_copy_regular_second(self):
        regs, nights, cancels, pages = self.night_first()
        tt, (reps, added, rounds, not_linked) = self.run_step(regs, nights, cancels, pages)
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0]['numbers'], ['400G', '500G'])
        by = {r['open_record']: r for r in reps}
        self.assertEqual(sorted(by), ['JR-East.R.500G.SH', 'JR-East.R.600G.SH'])   # 400G is not copied
        for rid, c in by.items():
            o = tt.recs[rid]
            self.assertEqual(c['number'], o['number'])
            self.assertEqual([(s['sid'], s['arr'], s['dep']) for s in c['stops']],
                             [(s, a + 1440, d + 1440) for s, a, d in o['stops']])
            self.assertEqual(c['cancel'], {'number': o['number'], 'day': 1, 'railways': ['R']})
            self.assertEqual(c['dated']['category'], 'boundary_link_chain')
        c5, c6, n4 = by['JR-East.R.500G.SH'], by['JR-East.R.600G.SH'], nights[0]
        self.assertEqual((n4['next'], c5['prev'], c5['next'], c6['prev'], c6['next']),
                         ([c5['train_id']], [n4['train_id']], [c6['train_id']], [c5['train_id']], []))
        W = BL.World(tt, nights + reps, cancels + [r['cancel'] for r in reps])
        for rid in by:
            self.assertTrue(W.removed(rid, 1))       # the originals are cancelled that day ...
            self.assertFalse(W.removed(rid, 0))      # ... and only that day
        self.assertEqual(rounds, [1, 0])
        self.assertFalse([c for c in not_linked if c['outcome'] != 'separate'])

    def test_chain_copy_regular_first(self):
        regs, nights, cancels, pages = self.regular_first()
        tt, (reps, added, rounds, not_linked) = self.run_step(regs, nights, cancels, pages)
        self.assertEqual(len(added), 1)
        by = {r['open_record']: r for r in reps}
        self.assertEqual(sorted(by), ['JR-East.R.2112G.SH', 'JR-East.R.2212G.SH'])   # the prev chain
        for rid, c in by.items():
            o = tt.recs[rid]
            self.assertEqual(c['number'], o['number'])
            self.assertEqual([(s['sid'], s['arr'], s['dep']) for s in c['stops']], list(o['stops']))   # day 0
            self.assertEqual(c['cancel'], {'number': o['number'], 'day': 0, 'railways': ['R']})
        c1, c2, n3 = by['JR-East.R.2112G.SH'], by['JR-East.R.2212G.SH'], nights[0]
        self.assertEqual((c1['next'], c2['prev'], c2['next'], n3['prev']),
                         ([c2['train_id']], [c1['train_id']], [n3['train_id']], [c2['train_id']]))
        W = BL.World(tt, nights + reps, cancels + [r['cancel'] for r in reps])
        self.assertTrue(all(W.removed(rid, 0) and not W.removed(rid, 1) for rid in by))

    def assert_stops(self, regs, nights, cancels, pages, *needles):
        with self.assertRaises(SystemExit) as cm:
            self.run_step(regs, nights, cancels, pages)
        msg = str(cm.exception)
        for x in needles:
            self.assertIn(x, msg)
        return msg

    def test_stop_first_arrives_early(self):
        # our night 400G arrives X 1 min early (05:33 < page 05:34): the page row must not count as separation
        regs, nights, cancels, pages = self.night_first('29:33')
        self.assert_stops(regs, nights, cancels, pages, '400G -> 500G', 'page times differ', pages[0]['url'],
                          '着 29:34', '発 29:35', 'ours 29:33 / 29:35')

    def test_stop_first_arrives_late(self):
        regs, nights, cancels, pages = self.night_first('29:36')
        self.assert_stops(regs, nights, cancels, pages, '400G -> 500G', 'second departs before the first arrives')

    def test_stop_second_departs_late(self):
        regs, nights, cancels, pages = self.regular_first('23:50')
        self.assert_stops(regs, nights, cancels, pages, '2212G -> 2312G', 'page times differ', pages[0]['url'],
                          '着 23:48', '発 23:49', 'ours 23:48 / 23:50')

    def test_stop_second_departs_early(self):
        regs, nights, cancels, pages = self.regular_first('23:48')
        self.assert_stops(regs, nights, cancels, pages, '2212G -> 2312G', 'page times differ', pages[0]['url'],
                          'ours 23:48 / 23:48')

    def test_through_row_is_not_separation(self):
        # the audit itself: the "n1 n2" page row with a 1-min difference is never separate evidence
        for maker, t in ((self.night_first, '29:33'), (self.regular_first, '23:50')):
            regs, nights, cancels, pages = maker(t)
            W = BL.World(TT(regs), nights, cancels)
            res = [c for c in BL.audit(W, pages, ident) if any(s.startswith('(p)') for s in c['sources'])]
            self.assertEqual(len(res), 1)
            self.assertEqual(res[0]['outcome'], 'not linked: page times differ')
            self.assertNotIn('separate_evidence', res[0])
            self.assertEqual(res[0]['page_through_evidence'][0]['page'], pages[0]['url'])

    def test_stop_night_record_runs_through_junction(self):
        # a wrong minute reordered the night record's stops: 400G now passes X (05:32) and ends at Q (05:33)
        regs, nights, cancels, pages = self.night_first()
        nights[0]['stops'] = [{'sid': s, 'name': s, 'arr': m(a), 'dep': m(a)}
                              for s, a in (('Z', '29:20'), ('X', '29:32'), ('Q', '29:33'))]
        self.assert_stops(regs, nights, cancels, pages, '400G -> 500G', pages[0]['url'],
                          'Official.R.400G.d1', 'instead of ending there')
        # and the second record: 2312G now starts at Q and passes X 1 min late
        regs, nights, cancels, pages = self.regular_first()
        nights[0]['stops'] = [{'sid': s, 'name': s, 'arr': m(a), 'dep': m(a)}
                              for s, a in (('Q', '23:49'), ('X', '23:50'), ('V', '24:57'))]
        self.assert_stops(regs, nights, cancels, pages, '2212G -> 2312G', 'Official.R.2312G.d0',
                          'instead of starting there')


if __name__ == '__main__':
    unittest.main()
