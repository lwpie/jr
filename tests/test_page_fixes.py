#!/usr/bin/env python3
"""Unit tests on synthetic data for the night-file steps of 2026-12-17 (fourth round) that read JR's train pages:
src/build_dated_notes.py step (f3) page_calendar_step (open-data trains JR's own page does not run on the day are
cancelled; ambiguous evidence stops the build), step (f2) page_correction_step (minutes / stops from the train page
of the day, only the expected differences, the whole physical train copied) and src/jr_arrivals.missing_stops (a stop
the record's own page column prints inside the record is inserted, with the railway that serves it); since the
repair of 2026-12-17 also: a running record linking into a train (f3) cancels stops the build, a page of the day that
lists other numbers only is not a 'none', and src/schedule.py keeps the 浦和-新宿 path 9342M needs (EngineHop).
Since round 2 of 2026-12-17 also the page-data builder's night-file facts (src/build_site_plans.py corrected_trains,
check_ver_ltd_runday, check_ver_night_records: meta.dated.corrected and the verification constants, which are null
for a night file they were not checked on and stop the build when they do not fit the night file they name).
Nothing is read from data/: pages and records are built here.
Run: .venv/bin/python -I tests/test_page_fixes.py -v
"""
import copy
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))
import boundary_links as BL  # noqa: E402
import build_site_plans as BSP  # noqa: E402
import build_dated_notes as BDN  # noqa: E402
import jr_arrivals as JA  # noqa: E402

D0, D1 = '2026-12-31', '2027-01-01'
WEEKENDS = {'2026-12-05': True, '2026-12-06': True, '2026-12-12': True}      # Saturdays / Sunday: a regular page
BASE = 'https://example.invalid/2612/'


def m(hhmm):
    h, mm = hhmm.split(':')
    return int(h) * 60 + int(mm)


def ident(x):
    return x


def page(url, numbers, rows, run_days, title='t', notes=None):
    """rows: [(station, [cell per column: (arr, dep) or None])] -> a page dict as src/jr_pages.train_pages() gives"""
    pg = {'url': url, 'file': url, 'title': title, 'numbers': numbers, 'run_days': dict(run_days), 'stops': [],
          'columns': [{'col': c, 'number': n, 'stops': [], 'run_note': (notes or {}).get(n, '')}
                      for c, n in enumerate(numbers)]}
    for st, cells in rows:
        fa = next((c[0] for c in cells if c and c[0]), None)
        fd = next((c[1] for c in cells if c and c[1]), None)
        pg['stops'].append((st, fa, fd))
        for c, cell in enumerate(cells):
            if cell:
                pg['columns'][c]['stops'].append((len(pg['stops']) - 1, st, cell[0], cell[1]))
    return pg


def reg(rid, number, stops, nxt=(), prv=(), railway='R'):
    """an open-data record as build_allnight_official.OpenTT keeps it (service-day minutes)"""
    return {'id': rid, 'number': number, 'railway': railway, 'direction': 'D', 'type': 'JR-East.Local',
            'next': list(nxt), 'prev': list(prv), 'stops': [(s, m(a), m(d)) for s, a, d in stops]}


class TT:
    def __init__(self, recs):
        self.recs = {r['id']: r for r in recs}
        self.by_num = {}
        for r in recs:
            self.by_num.setdefault(r['number'], []).append(r)


def helpers(tt, night_ids=()):
    copied = {}
    closure, check_unique, copy_records, cancel_of = BDN.record_helpers(
        tt, set(night_ids), {}, lambda rid, stops: 'dest', copied)
    return copied, closure, check_unique, copy_records, cancel_of


# ------------------------------------------------------------------------------------------------- step (f3)
class PageCalendar(unittest.TestCase):
    def train(self):
        # 8027M: two records (railways T and I, linked), 8027M -> 9999M (another number) at C
        return [reg('JR-East.T.8027M.SH', '8027M', [('A', '09:00', '09:00'), ('B', '09:30', '09:31')],
                    nxt=['JR-East.I.8027M.SH'], railway='T'),
                reg('JR-East.I.8027M.SH', '8027M', [('B', '09:31', '09:31'), ('C', '10:00', '10:00')],
                    prv=['JR-East.T.8027M.SH'], nxt=['JR-East.I.9999M.SH'], railway='I'),
                reg('JR-East.I.9999M.SH', '9999M', [('C', '10:05', '10:05'), ('E', '10:30', '10:30')],
                    prv=['JR-East.I.8027M.SH'], railway='I')]

    def rows(self, a='09:00', b=('09:30', '09:31'), c='10:00'):
        return [('A', [(None, a)]), ('B', [b]), ('C', [(c, None)])]

    def run_step(self, regs, pages, cancels=()):
        tt = TT(regs)
        copied, closure, check_unique, _, _ = helpers(tt)
        return BDN.page_calendar_step(tt, [], list(cancels), pages, ident, closure, check_unique, copied,
                                      list(cancels), P=lambda *a: None)

    def partner_page(self, d0):
        return page(BASE + 'train/000/000009.html', ['9999M'], [('C', [(None, '10:05')]), ('E', [('10:30', None)])],
                    {**WEEKENDS, D0: d0, D1: True})

    def test_not_running_whole_train_cancelled(self):
        pg = page(BASE + 'train/000/000001.html', ['8027M'], self.rows(), {**WEEKENDS, D0: False, D1: True},
                  notes={'8027M': '１２月５・６・１２日運転'})
        cancels, info = self.run_step(self.train(), [pg, self.partner_page(False)])
        self.assertEqual([(c['number'], c['day'], c['railways']) for c in cancels],
                         [('8027M', 0, ['I', 'T']), ('9999M', 0, ['I'])])
        c = cancels[0]
        self.assertEqual(c['open_records'], ['JR-East.I.8027M.SH', 'JR-East.T.8027M.SH'])
        self.assertEqual(c['linked_open_records'], ['JR-East.I.9999M.SH'])     # reported; cancelled by its own page
        self.assertIn('１２月５・６・１２日運転', c['reason'])
        self.assertEqual(c['page_calendar']['evidence'][0]['calendar'], 'none')
        self.assertEqual(c['page_calendar']['evidence'][0]['page'], pg['url'])

    def test_running_partner_linking_into_cancelled_train_stops(self):
        # 9999M (another number, linked to 8027M by prev) still runs on 12/31: the build stops instead of cancelling
        pg = page(BASE + 'train/000/000001.html', ['8027M'], self.rows(), {**WEEKENDS, D0: False, D1: True})
        for pages in ([pg], [pg, self.partner_page(True)]):
            with self.assertRaises(SystemExit) as cm:
                self.run_step(self.train(), pages)
            self.assertIn('JR-East.I.9999M.SH', str(cm.exception))

    def test_partner_cancelled_earlier_is_fine(self):
        pg = page(BASE + 'train/000/000001.html', ['8027M'], self.rows(), {**WEEKENDS, D0: False, D1: True})
        cancels, info = self.run_step(self.train(), [pg], [{'number': '9999M', 'day': 0, 'railways': ['I']}])
        self.assertEqual([(c['number'], c['day']) for c in cancels], [('8027M', 0)])

    def test_page_of_the_day_with_other_numbers_is_not_none(self):
        # the 12/31 cell names a page without a column of 8027M (renumbered that day, as 山手線 2305G -> 9305G)
        pv = page(BASE + 'train/000/000001.html', ['8027M'], self.rows(), {**WEEKENDS, D0: '000006.html'})
        ren = page(BASE + 'train/000/000006.html', ['9027M'], [('A', [(None, '09:00')]), ('C', [('10:00', None)])],
                   {**WEEKENDS, D0: True})
        cancels, info = self.run_step(self.train(), [pv, ren])
        self.assertEqual(cancels, [])                                       # alone: kept
        self.assertEqual(info['counts'].get('undecided: other_numbers'), 1)
        none = page(BASE + 'train/000/000007.html', ['8027M'], self.rows(), {**WEEKENDS, D0: False})
        with self.assertRaises(SystemExit) as cm:                           # beside a 'none' cell: ambiguous
            self.run_step(self.train(), [pv, ren, none])
        self.assertIn('other_numbers', str(cm.exception))
        cancels, info = self.run_step(self.train(), [pv, ren], [{'number': '8027M', 'day': 0, 'railways': ['I', 'T']}])
        self.assertEqual(info['earlier_cancellations'][0]['page_result'],
                         'does not run under its number per page (the page of the day lists other numbers)')

    def test_running_kept(self):
        pg = page(BASE + 'train/000/000001.html', ['8027M'], self.rows(), {**WEEKENDS, D0: True, D1: True})
        cancels, info = self.run_step(self.train(), [pg])
        self.assertEqual(cancels, [])
        self.assertEqual(info['counts'].get('runs (strict page column)'), 2)

    def test_already_cancelled_skipped_and_checked(self):
        pg = page(BASE + 'train/000/000001.html', ['8027M'], self.rows(), {**WEEKENDS, D0: False, D1: True})
        cancels, info = self.run_step(self.train(), [pg], [{'number': '8027M', 'day': 0, 'railways': ['I', 'T']}])
        self.assertEqual(cancels, [])
        self.assertEqual(info['earlier_cancellations_checked'], {'does not run per page': 1})

    def test_variant_page_runs(self):
        pg = page(BASE + 'train/000/000001.html', ['8027M'], self.rows(), {**WEEKENDS, D0: '000002.html'})
        var = page(BASE + 'train/000/000002.html', ['8027M'], self.rows(b=('09:29', '09:31')),
                   {**WEEKENDS, D0: True})
        cancels, info = self.run_step(self.train(), [pg, var])
        self.assertEqual(cancels, [])

    def test_variant_page_not_cached_stops(self):
        # one strict page says 'none', another strict page sends the date to a page that is not cached: ambiguous
        pg = page(BASE + 'train/000/000001.html', ['8027M'], self.rows(), {**WEEKENDS, D0: False, D1: True})
        pv = page(BASE + 'train/000/000005.html', ['8027M'], self.rows(), {**WEEKENDS, D0: '000002.html', D1: True})
        with self.assertRaises(SystemExit) as cm:
            self.run_step(self.train(), [pg, pv])
        self.assertIn('000002.html', str(cm.exception))

    def test_no_none_cell_kept(self):
        # strict cells that only send the date elsewhere (not cached) or miss it prove nothing: kept, counted
        pv = page(BASE + 'train/000/000005.html', ['8027M'], self.rows(), {**WEEKENDS, D0: '000002.html'})
        cancels, info = self.run_step(self.train(), [pv])
        self.assertEqual(cancels, [])
        self.assertEqual(info['counts'], {'no page column of the number matches': 2,     # 9999M, both days
                                          'undecided: uncached': 1, 'undecided: unknown': 1})

    def test_loose_page_running_stops(self):
        pg = page(BASE + 'train/000/000001.html', ['8027M'], self.rows(), {**WEEKENDS, D0: False})
        other = page(BASE + 'train/000/000003.html', ['8027M'], self.rows(a='09:05', b=('09:35', '09:36'), c='10:05'),
                     {**WEEKENDS, D0: True})
        with self.assertRaises(SystemExit) as cm:
            self.run_step(self.train(), [pg, other])
        self.assertIn('loosely', str(cm.exception))

    def test_only_loose_not_running_stops(self):
        other = page(BASE + 'train/000/000003.html', ['8027M'], self.rows(a='09:05', b=('09:35', '09:36'), c='10:05'),
                     {**WEEKENDS, D0: False, D1: True})
        with self.assertRaises(SystemExit) as cm:
            self.run_step(self.train(), [other])
        self.assertIn('only loosely', str(cm.exception))

    def test_special_day_page_not_decisive(self):
        # a page running on one Saturday only (e.g. '１２月５日運転') with the regular minutes: its 'none' is no proof
        pg = page(BASE + 'train/000/000001.html', ['8027M'], self.rows(), {'2026-12-05': True, D0: False, D1: False})
        cancels, info = self.run_step(self.train(), [pg])
        self.assertEqual(cancels, [])
        self.assertEqual(info['counts'].get('no decisive page (only special-day pages that do not run it)'), 2)

    def test_time_axis_fixes_the_date(self):
        # a day-0 record leaving A at 24:30: JR files it under 1/1 printed 00:30 -> the 1/1 cell decides
        regs = [reg('JR-East.T.9001M.SH', '9001M', [('A', '24:30', '24:30'), ('B', '24:50', '24:50')], railway='T')]
        pg = page(BASE + 'train/000/000004.html', ['9001M'], [('A', [(None, '00:30')]), ('B', [('00:50', None)])],
                  {**WEEKENDS, D0: True, D1: False})
        cancels, info = self.run_step(regs, [pg])
        self.assertEqual([(c['number'], c['day']) for c in cancels], [('9001M', 0)])
        self.assertEqual(cancels[0]['page_calendar']['jr_date'], D0)
        self.assertEqual(cancels[0]['page_calendar']['evidence'][0]['date'], D1)


# ------------------------------------------------------------------------------------------------- step (f2)
class PageCorrection(unittest.TestCase):
    URL = 'train/000/000010.html'

    def regs(self):
        # 439M: A -> B -> C -> D on railway R, linked to 440M (another number) at D
        return [reg('JR-East.R.439M.SH', '439M', [('A', '08:36', '08:36'), ('B', '09:35', '09:35'),
                                                  ('C', '09:44', '09:45'), ('X', '09:50', '09:50'),
                                                  ('D', '10:25', '10:25')], nxt=['JR-East.R.440M.SH']),
                reg('JR-East.R.440M.SH', '440M', [('D', '10:30', '10:30'), ('E', '10:40', '10:40')],
                    prv=['JR-East.R.439M.SH'])]

    def pages(self, b=('09:34', '09:35'), extra_row=False):
        rows = [('A', [(None, '08:36')]), ('B', [b]), ('C', [('09:45', '09:45')])]
        if extra_row:
            rows.append(('S', [('09:55', '09:55')]))
        rows.append(('D', [('10:25', None)]))
        return [page(BASE + self.URL, ['439M'], rows, {**WEEKENDS, D0: True, D1: True})]

    def line_page(self, t):
        return {'url': BASE + 'timetable-v/' + t + '.html', 'file': t, 'columns': [
            {'col': 3, 'no': '439M', 'note': '全日', 'calls': [{'station': s, 'ad': '発', 'hhmm': h} for s, h in
                                                             (('A', '0836'), ('B', '0935'), ('C', '0945'))] +
             [{'station': 'D', 'ad': '着', 'hhmm': '1025'}]}]}

    EXPECTED = {'B': '09:35/09:35 -> 09:34/09:35', 'C': '09:44/09:45 -> 09:45/09:45', 'X': '09:50/09:50 -> not on the page'}

    def run_step(self, pages, expected=None, served=('A', 'B', 'C', 'D', 'E', 'S'), line_page=None, handled=None):
        tt = TT(self.regs())
        copied, closure, check_unique, copy_records, cancel_of = helpers(tt)
        inst = BL.column_instances(pages, ident)
        entries = [('439M', self.URL, ['237d2'], expected or self.EXPECTED)]
        return tt, BDN.page_correction_step(tt, entries, inst, ident, set(served), line_page or self.line_page,
                                            closure, cancel_of, copy_records, copied,
                                            handled or (lambda n, i, d: False), urlbase=BASE)

    def test_applies_expected_differences(self):
        tt, (recs, info) = self.run_step(self.pages())
        by = {(r['open_record'], r['cancel']['day']): r for r in recs}
        self.assertEqual(len(recs), 4)                             # 439M + the linked 440M, both days
        c = by[('JR-East.R.439M.SH', 1)]
        self.assertEqual(c['train_id'], 'Corr.R.R.439M.d1')
        self.assertEqual([(s['sid'], s['arr'] - 1440, s['dep'] - 1440) for s in c['stops']],
                         [('A', m('08:36'), m('08:36')), ('B', m('09:34'), m('09:35')), ('C', m('09:45'), m('09:45')),
                          ('D', m('10:25'), m('10:25'))])          # X dropped
        o = by[('JR-East.R.440M.SH', 1)]                           # copied unchanged, link kept
        self.assertEqual([(s['sid'], s['arr'] - 1440, s['dep'] - 1440) for s in o['stops']],
                         [(s, a, d) for s, a, d in tt.recs['JR-East.R.440M.SH']['stops']])
        self.assertEqual((c['next'], o['prev']), ([o['train_id']], [c['train_id']]))
        self.assertEqual(c['cancel'], {'number': '439M', 'day': 1, 'railways': ['R']})
        self.assertEqual(c['base_correction']['sources'], [BASE + self.URL, '237d2/3'])
        self.assertEqual(info[0]['stops_dropped'], ['JR-East.R.439M.SH X 09:50/09:50'])

    def test_stops_when_page_differs_from_expected(self):
        with self.assertRaises(SystemExit) as cm:
            self.run_step(self.pages(b=('09:35', '09:35')))
        self.assertIn('no longer shows the expected differences', str(cm.exception))

    def test_stops_on_page_stop_missing_in_record(self):
        def lp(t):
            x = self.line_page(t)
            x['columns'][0]['calls'].insert(3, {'station': 'S', 'ad': '発', 'hhmm': '0955'})
            return x
        with self.assertRaises(SystemExit) as cm:
            self.run_step(self.pages(extra_row=True), line_page=lp)
        self.assertIn("['S']", str(cm.exception))

    def test_stops_without_line_table_column(self):
        def lp(t):
            x = self.line_page(t)
            x['columns'][0]['calls'][1]['hhmm'] = '0936'
            return x
        with self.assertRaises(SystemExit) as cm:
            self.run_step(self.pages(), line_page=lp)
        self.assertIn('no column of line table 237d2', str(cm.exception))

    def test_stops_when_already_handled(self):
        with self.assertRaises(SystemExit):
            self.run_step(self.pages(), handled=lambda n, i, d: d == 1)


# ------------------------------------------------------------------------------------------------- missing stops
class MissingStops(unittest.TestCase):
    def setUp(self):
        self.pg = page(BASE + 'train/000/000020.html', ['9342M'],
                       [('O', [(None, '02:15')]), ('U', [('02:25', '02:25')]), ('S', [('02:54', None)])],
                       {**WEEKENDS, D1: True})
        self.rec = {'train_id': 'Official.X.9342M', 'number': '9342M', 'railway': 'Saikyo', 'next': ['N'],
                    'prev': [], 'stops': [{'sid': 'O', 'name': 'O', 'arr': m('26:15'), 'dep': m('26:15')},
                                          {'sid': 'S', 'name': 'S', 'arr': m('26:54'), 'dep': m('26:54')}]}
        self.rails = {'O': {'Saikyo', 'Shonan', 'Takasaki'}, 'U': {'Shonan', 'Takasaki'}, 'S': {'Saikyo', 'Shonan'}}

    def run_ms(self, rec, rails=None):
        out = {'trains': [rec], 'replacements': [], 'counts': {}}
        JA.missing_stops(out, [self.pg], ident, rails or self.rails, P=lambda *a: None)
        return out

    def test_stop_inserted_and_railway(self):
        out = self.run_ms(copy.deepcopy(self.rec))
        r = out['trains'][0]
        self.assertEqual([(s['sid'], s['arr'], s['dep']) for s in r['stops']],
                         [('O', m('26:15'), m('26:15')), ('U', m('26:25'), m('26:25')), ('S', m('26:54'), m('26:54'))])
        self.assertEqual(r['railway'], 'Shonan')
        self.assertEqual(r['next'], ['N'])
        self.assertEqual(out['counts'], {'missing_stops_added': 1, 'missing_stops_records': 1})
        self.assertEqual(out['missing_stops']['added'][0]['railway_before'], 'Saikyo')

    def test_railway_kept_when_it_serves_the_stop(self):
        rails = {k: v | {'Saikyo'} for k, v in self.rails.items()}
        out = self.run_ms(copy.deepcopy(self.rec), rails)
        self.assertEqual(out['trains'][0]['railway'], 'Saikyo')

    def test_stops_when_railway_ambiguous(self):
        rails = dict(self.rails, S={'Saikyo', 'Shonan', 'Takasaki'})
        with self.assertRaises(SystemExit) as cm:
            self.run_ms(copy.deepcopy(self.rec), rails)
        self.assertIn('2 railways', str(cm.exception))

    def test_stops_when_it_cannot_be_placed(self):
        self.pg['columns'][0]['stops'][1] = (1, 'U', '02:25', '02:58')      # 発 after our next arrival
        with self.assertRaises(SystemExit) as cm:
            self.run_ms(copy.deepcopy(self.rec))
        self.assertIn('cannot place U', str(cm.exception))

    def test_stops_on_dated_t_copy(self):
        r = copy.deepcopy(self.rec)
        r['train_id'] = 'Dated.T.Saikyo.9342M.d1'
        with self.assertRaises(SystemExit):
            self.run_ms(r)


# ------------------------------------------------------------------------------- engine path the night file needs
class EngineHop(unittest.TestCase):
    def test_engine_path_of_9342m_hop(self):
        # the night file's 9342M (大宮, 浦和 inserted by jr_arrivals.missing_stops, 新宿) is a 湘南新宿ライン train;
        # its 浦和-新宿 hop needs src/schedule.py's HOP_VIA entry, else the engine routes it via 十条 (埼京線)
        import schedule as S
        way = S.HOP_VIA.get(('浦和', '新宿')) or S.HOP_VIA.get(('新宿', '浦和'))
        self.assertIsNotNone(way)
        self.assertEqual(way[0], '浦和')
        self.assertTrue({'赤羽', '田端', '池袋'} <= set(way))


# ------------------------------------------------------------------------------- page data: night-file facts
class PlansMeta(unittest.TestCase):
    def night(self):
        """a night file with 3 corrected numbers (2 from line tables, 1 from a train page that drops one stop of a
        limited express), 4 records and 2 limited-express train-days cancelled by the dated notes"""
        applied = [{'number': '421M', 'day': d, 'records': [f'Corr.R.J.421M.d{d}']} for d in (0, 1)] + \
                  [{'number': '763M', 'day': 0, 'records': ['Corr.R.J.763M.d0']},
                   {'number': '1M', 'day': 0, 'from': 'train page', 'records': ['Corr.R.J.1M.d0'],
                    'stops_dropped': ['JR-East.Joban.1M.SaturdayHoliday 友部 08:01/08:02']}]
        return {'counts': {'base_correction_trains': 3, 'base_correction_trains_from_line_tables': 2,
                           'base_correction_trains_from_train_pages': 1},
                'base_corrections': {'applied': applied},
                'trains': [{'train_id': 'Official.X.9342M', 'type': 'JR-East.LimitedExpress'}],
                'replacements': [{'train_id': 'Corr.R.J.421M.d0', 'type': 'JR-East.Local'},
                                 {'train_id': 'Corr.R.J.763M.d0', 'type': 'JR-East.Local'},
                                 {'train_id': 'Corr.R.J.1M.d0', 'type': 'JR-East.LimitedExpress'}],
                'dated_notes': {'applied': {'not_running': [
                    {'number': '8027M', 'day': 0, 'limited_express': True},
                    {'number': '8027M', 'day': 1, 'limited_express': True},
                    {'number': '2404C', 'day': 0, 'limited_express': False}]}}}

    SHA = 'a' * 64
    LTD = {'numbers': 3, 'trains': 4, 'trainDays': 8, 'run': 6, 'notRun': 2, 'asOf': 'x', 'nightSha': SHA}
    REC = {'records': 4, 'equal': 3, 'fromLineTable': 1, 'asOf': 'x', 'nightSha': SHA}

    @staticmethod
    def pub(ver):
        """what the builder publishes: the constant without its nightSha"""
        return {k: v for k, v in ver.items() if k != 'nightSha'}

    def test_corrected(self):
        self.assertEqual(BSP.corrected_trains(self.night()),
                         {'trains': 3, 'fromTables': 2, 'fromPages': 1, 'stopDropped': 1})

    def test_corrected_none_without_counts(self):
        n = self.night()
        n['counts'] = {}
        self.assertIsNone(BSP.corrected_trains(n))

    def test_corrected_none_for_a_night_file_from_before_the_page_corrections(self):
        # the night file installed until 2026-12-17: base_correction_trains alone, every correction from a line table
        n = self.night()
        n['base_corrections']['applied'] = [x for x in n['base_corrections']['applied'] if x.get('from') != 'train page']
        n['counts'] = {'base_correction_trains': 2, 'base_correction_records': 3}
        self.assertIsNone(BSP.corrected_trains(n))
        # ... but a train-page correction that the counts block does not count still stops the build
        n = self.night()
        n['counts'] = {'base_correction_trains': 3}
        with self.assertRaises(SystemExit):
            BSP.corrected_trains(n)

    def test_corrected_stops_on_disagreement(self):
        n = self.night()
        n['counts']['base_correction_trains_from_train_pages'] = 2
        n['counts']['base_correction_trains'] = 4
        with self.assertRaises(SystemExit):
            BSP.corrected_trains(n)
        n = self.night()
        n['base_corrections']['applied'].pop(2)                       # 763M gone: 2 numbers, counts say 3
        with self.assertRaises(SystemExit):
            BSP.corrected_trains(n)
        n = self.night()
        del n['base_corrections']
        with self.assertRaises(SystemExit):
            BSP.corrected_trains(n)

    def test_corrected_stops_when_dropped_stop_not_of_a_limited_express(self):
        n = self.night()
        n['replacements'][2]['type'] = 'JR-East.Local'
        with self.assertRaises(SystemExit):
            BSP.corrected_trains(n)

    def test_night_records(self):
        self.assertEqual(BSP.check_ver_night_records(self.night(), self.SHA, self.REC), self.pub(self.REC))

    def test_checks_null_for_another_night_file(self):
        # checked on another night file: published as null (the page hides the row), whatever the file holds
        n = self.night()
        n['replacements'].append({'train_id': 'Dated.X.J.9999M.d1'})
        del n['dated_notes']
        self.assertIsNone(BSP.check_ver_night_records(n, 'b' * 64, self.REC))
        self.assertIsNone(BSP.check_ver_ltd_runday(n, 'b' * 64, self.LTD))
        self.assertIsNone(BSP.check_ver_night_records(self.night(), self.SHA, self.pub(self.REC)))

    def test_night_records_stale_constant_stops(self):
        n = self.night()
        n['replacements'].append({'train_id': 'Dated.X.J.9999M.d1'})
        with self.assertRaises(SystemExit):
            BSP.check_ver_night_records(n, self.SHA, self.REC)
        with self.assertRaises(SystemExit):
            BSP.check_ver_night_records(self.night(), self.SHA, dict(self.REC, equal=2))

    def test_ltd_runday(self):
        self.assertEqual(BSP.check_ver_ltd_runday(self.night(), self.SHA, self.LTD), self.pub(self.LTD))

    def test_ltd_runday_stale_constant_stops(self):
        n = self.night()
        n['dated_notes']['applied']['not_running'].append({'number': '9041M', 'day': 1, 'limited_express': True})
        with self.assertRaises(SystemExit):
            BSP.check_ver_ltd_runday(n, self.SHA, self.LTD)
        for bad in (dict(self.LTD, run=5), dict(self.LTD, trainDays=10, run=8)):
            with self.assertRaises(SystemExit):
                BSP.check_ver_ltd_runday(self.night(), self.SHA, bad)

    ARR = {'legs': 12, 'asOf': 'x', 'chainStamp': 'S1', 'nightSha': SHA}

    def test_arrival_legs(self):
        # published only for the night file AND the chain run it was checked on
        self.assertEqual(BSP.check_ver_arrival_legs(self.SHA, {'S1'}, self.ARR), 12)
        self.assertIsNone(BSP.check_ver_arrival_legs('b' * 64, {'S1'}, self.ARR))
        self.assertIsNone(BSP.check_ver_arrival_legs(self.SHA, {'S2'}, self.ARR))
        self.assertIsNone(BSP.check_ver_arrival_legs(self.SHA, {'S1', 'S2'}, self.ARR))
        for bad in (dict(self.ARR, legs=0), dict(self.ARR, legs='12'), dict(self.ARR, chainStamp='')):
            with self.assertRaises(SystemExit):
                BSP.check_ver_arrival_legs(self.SHA, {'S1'}, bad)

    def test_constants_shape(self):
        self.assertEqual(set(BSP.VER_LTD_RUNDAY), set(self.LTD))
        self.assertEqual(set(BSP.VER_NIGHT_RECORDS), set(self.REC))
        self.assertEqual(set(BSP.VER_ARRIVAL_LEGS), set(self.ARR))
        self.assertEqual(BSP.VER_ARRIVAL_LEGS['nightSha'], BSP.VER_NIGHT_RECORDS['nightSha'])
        self.assertRegex(BSP.VER_LTD_RUNDAY['nightSha'], r'^[0-9a-f]{64}$')
        self.assertEqual(BSP.VER_LTD_RUNDAY['nightSha'], BSP.VER_NIGHT_RECORDS['nightSha'])


if __name__ == '__main__':
    unittest.main()
