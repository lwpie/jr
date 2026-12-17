#!/usr/bin/env python3
"""Build data/raw/jreast_day/dated_notes.json -- JR East's date-specific notes for the WHOLE of 2026-12-31 (day 0)
and 2027-01-01 (day 1) -- offline, from the official December-2026 pages cached under data/raw/jreast_day/.

This file is the input of src/build_dated_notes.py (run inside src/build_allnight_official.py).  Nothing is fetched:
as for every file under data/raw/, the pages are supplied by the user (their URLs: data/jreast_day_urls.txt; the
cache index data/raw/jreast_day/urls.tsv maps url -> file).  Pages are parsed as DATA by src/jr_line_pages.py.

Inputs
  data/raw/jreast_day/urls.tsv + cached pages   line tables timetable-v/<tbl>{d,u}{1,2}.html of the 38 tables in
                                                TABLES; train-detail pages train/NNN/NNNNNN.html; station timetable
                                                pages timetable/ttNNNN/NNNNNNN.html (土曜・休日)
  data/raw/jreast_night/night_events.csv        the earlier official capture of the night (12/31 ~19:00 -> 1/1
                                                ~09:00): fixes the calendar day of night-window instances
  data/parquet/tt_trains.parquet, tt_stops.parquet, tokyo_stations.parquet   our open SaturdayHoliday data
  the NIGHT-WINDOW night file                   src/build_allnight_official.py --no-dated-notes
                                                --no-train-page-links --no-jr-arrivals (built into a temporary file
                                                unless --night gives one): the statuses below say how each note
                                                relates to it
Output (--out, default data/raw/jreast_day/dated_notes.json)
  source, fetched_at, calendar_statement, time_convention, station_names, unmapped_stations, counts,
  time_changes, not_running, extra, unconfirmed, through_links, train_page_checks ([]), build (checks made),
  verification {by} (copied into the night file's dated_notes block)
Times: "HH:MM" of the SERVICE day `day` (after midnight 24:xx, 25:xx ...); absolute minutes of the night file =
1440 * day + HH:MM.  Service day of an instance = 0 if its first call is before 1/1 03:30.  `jr_date` is JR's
operating date of the note (a column of a '◆ 12月31日運転' night train leaving 03:30-03:59 has day 1).

Rules (every column of the 土曜・休日 tables d2 / u2, for jr_date 12/31 and 1/1; JR East runs the 土曜・休日
timetable on 12/30 - 1/3, see calendar_statement):
  時変 <dates>はこの時刻に変更, applying  -> time_changes kind '時変': the column replaces the regular column of the
                                        same number in the same table (overlapping stations) that day; every call
                                        carries JR's time, the regular time and changed (true / false)
  臨停 …停車は<dates>, applying          -> time_changes kind '臨停' (extra stop); the regular time of a call is the
                                        regular column's time at the same station (matched by station name)
  ◆ <dates>は運休, applying              -> not_running, basis '◆ …は運休'
  ◆ <dates>運転, not applying           -> not_running, basis '◆ …運転 (dates exclude this day)', only when our
                                        data still runs that number with >= 2/3 of the column's times equal and no
                                        other column of that number (全日, or dated and applying) runs it that day
  ◆ <dates>運転, applying               -> extra (unless a 時変 / 臨停 column of the number replaces it that day);
                                        < 2 calls at stations served by our tt_stops -> status outside_network
  a 'run' column whose instance is not on service day 0 / 1 is ignored; a note not understood -> unconfirmed.
  The 平日 tables d1 / u1 are scanned for dated columns applying to the day that the 土曜・休日 tables lack (->
  unconfirmed, for a human to look at).
  One physical train printed in several tables (through trains, e.g. 1640M in 216u2 and 220u2) or twice in one
  table is ONE entry (tables lists them; calls merged in time order).
  status (relation to the night-window data): time_changes missing (ours has the regular times) / contradicting /
  already_equal / applied (a night-window replacement has JR's times) / no_time_difference[_applied] /
  not_in_our_data;  not_running still_in_our_data / applied / not_in_our_data / other_instance;  extra missing /
  missing_renumbered / present_minor_diff / contradicting / in_open_data / applied / outside_network.
Train-detail checks (train_page_check of every ordinary time change, every not-running entry, the extra entries
with status missing / present_minor_diff / contradicting / missing_renumbered, and those with status outside_network
whose train page is reachable; the others stay not_checked): the train page is the one a cached
土曜・休日 station timetable page links at the column's departure and that lists the number (発 calls of the column
in order; at each station its pages of the table's direction first, those whose line name shares more words with
the table title first, then by URL); its 運行日 calendar says whether the page's times run on jr_date (True), not
(False) or another page's times do (variant page, followed when cached).  Entries without an agreeing check are
listed in unconfirmed (list, number, day, tables, reason); src/build_dated_notes.py applies them but flags them.
Through links at 大崎 (through_links): for the 山手線 candidates in OSAKI_CANDIDATES (regular trains of 12/31 that
reach 大崎 when a 9xxxG night train leaves there, night trains of 12/31 operation that leave 大崎 after 03:30, and
1/1 morning trains), and for every other checked train page that shows two numbers one of which is a night-window
extra train: the page for the date (variant if any) is read; a page with two numbers whose row of the change
station carries 着 under the first and 発 under the second gives a confirmed pair {pair, day, change_station,
arr_first_number, dep_second_number}; a page with one number gives a pair of one (confirmed false: JR shows the
train alone).

Departures of extra trains from the train page (2026-12-17, second round): a line table prints only 着 at some
stations (東海道線 上り 品川), and a call with one time gets it as both arr and dep, which made the 踊り子 extras leave
品川 1 min before JR's train page says (13:32着 13:33発).  For every extra entry whose train-page check agrees for the
date, a call that is not the first or last, is printed with 着 only in every table of the entry and has arr = dep
takes the 発 that the column of its number on that train page prints there, if the page's 着 equals the call's arr
and the 発 lies 1-10 min later and not after the next call; listed per entry as dep_from_train_page, counted in
counts.extra_calls_dep_from_train_page.

Page cache: --cache-lines N reads only the first N lines of data/raw/jreast_day/urls.tsv (append-only; also passed to
the night-window build); build.page_cache records the lines read and their sha256.

Checks made (the build stops on a failure): every table in TABLES is cached for d2 / u2; each list is non-empty;
every time_changes call has arr <= dep; every entry's day is 0 / 1 and its jr_date 2026-12-31 / 2027-01-01; every
confirmed through link has both times; the two calendar pages show the 土曜・休日 rule for 12/28 - 1/4; a --night
file must carry no 'dated' record.  Results under 'build'.

Not computed here (they are reports about the itineraries of the day, not inputs): which published plan legs ride
an affected train.  src/build_dated_notes.py reads from the three lists number, day, jr_date, tables, status,
calls, ours_records, kind, note_text, name, limited_express, direction, dest; and unconfirmed (list, number, day,
tables), through_links, calendar_statement.statement, source and verification.by.

Run:  .venv/bin/python -I src/build_dated_input.py [--out PATH] [--night NIGHT_WINDOW_FILE] [--cache-lines N]
Then: .venv/bin/python -I src/build_allnight_official.py   (reads the output through src/build_dated_notes.py)
"""
import argparse
import collections
import csv
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile

import duckdb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))
import jr_line_pages as L  # noqa: E402

PQ = os.path.join(ROOT, 'data/parquet')
OUT = os.path.join(ROOT, 'data/raw/jreast_day/dated_notes.json')
NIGHT_CSV = os.path.join(ROOT, 'data/raw/jreast_night/night_events.csv')
TABLES = ('101 102 103 213 214 215 216 217 220 221 222 223 235 236 237 238 239 240 241 242 243 246 608 623 624 '
          '628 630 641 642 652 658 659 661 702 703 705 706 708').split()
DATES = {0: dt.date(2026, 12, 31), 1: dt.date(2027, 1, 1)}
DATE_S = {0: '2026-12-31', 1: '2027-01-01'}
DAY_START = 210
ALIAS = {'文挾': '文挟'}                   # JR spelling (挾) vs ours (挟)
# 山手線 through-link candidates (number, table, day of jr_date).  Regular trains of 12/31 that arrive at 大崎 when a
# 9xxxG night train leaves there; 1/1 morning trains that a night train may continue as; and the three night trains
# of 12/31 operation that leave 大崎 after 03:30 (service day 1).
OSAKI_CANDIDATES = [('2225G', '630d2', 0), ('2261G', '630d2', 0), ('2300G', '630u2', 0), ('2307G', '630d2', 0),
                    ('2327G', '630d2', 0), ('2205G', '630d2', 0), ('2214G', '630u2', 0), ('2223G', '630d2', 0),
                    ('401G', '630d2', 1), ('460G', '630u2', 1), ('561G', '630d2', 1),
                    ('9323G', '630d2', 0), ('9366G', '630u2', 0), ('9301G', '630d2', 0)]
OSAKI_PAIRS = {'2225G→9325G', '2261G→9361G', '2300G→9400G', '2307G→9407G', '2327G→9427G', '2205G→9305G',
               '2214G→9414G', '2223G→9423G', '9323G→401G', '9366G→460G', '9301G→561G'}
# train pages that show JR's calendar rule (土曜・休日 timetable on 12/30 - 1/3)
CAL_PAGES = ['https://timetables.jreast.co.jp/2612/train/000/000161.html',
             'https://timetables.jreast.co.jp/2612/train/115/119301.html']
PRESS = 'https://www.jreast.co.jp/press/2026/20261022_ho.pdf'


def hm(m):
    return None if m is None else f'{m // 60:02d}:{m % 60:02d}'


def tod(hhmm):
    return int(hhmm[:2]) * 60 + int(hhmm[2:])


def rel(p):
    return os.path.relpath(p, ROOT)


# ------------------------------------------------------------------------------------------------ JR columns
def night_lookup():
    """(tbl, train_no, 運転日 note, station, ad, hhmm) -> absolute minutes since 12/31 00:00 (night capture)"""
    d = {}
    with open(NIGHT_CSV, encoding='utf-8') as f:
        for r in csv.DictReader(f):
            if r['kind'] == 'time' and r['abs_min']:
                d[(r['tbl'], r['train_no'], ' '.join(r['op_note'].split()), r['station'], r['ad'], r['hhmm'])] = \
                    int(r['abs_min'])
    return d


def load_columns(sidf, nl):
    cols, missing = [], []
    for t in TABLES:
        for v in ('d2', 'u2', 'd1', 'u1'):
            tbl = t + v
            f = L.line_file(tbl)
            if not f:
                missing.append(tbl)
                continue
            pg = L.parse_line(f)
            for c in pg['columns']:
                if not c['calls']:
                    continue
                kind, dates = L.classify(c['note'])
                mins, base, prev = [], 0, None
                for m in (tod(x['hhmm']) for x in c['calls']):
                    if prev is not None and m + base < prev - 180:
                        base += 1440
                    prev = m + base
                    mins.append(m + base)
                early = mins[0] < DAY_START
                # calendar offset of the instance relative to JR's date of the note: from the night capture when
                # the column is in it (any call), else 0 (+1 day for columns starting before 03:30)
                delta, how = (0, 'day') if not early else (1, 'assumed: JR date = operating day (first call < 03:30)')
                for x, m in zip(c['calls'], mins):
                    if kind not in ('run', 'cancel', 'change', 'extrastop'):
                        break
                    a = nl.get((tbl, c['no'], ' '.join(c['note'].split()), x['station'], x['ad'], x['hhmm']))
                    if a is None:
                        continue
                    k = (a - m) // 1440
                    cal = DATES[0] + dt.timedelta(days=k)
                    cand = [d for d in (dates or ()) if d in (cal, cal - dt.timedelta(days=1))]
                    if cand:
                        delta = (cal - max(cand)).days
                        how = f'night capture ({x["station"]} {x["ad"]} {x["hhmm"]} = abs {a})'
                    break
                if not early and delta == 0 and mins[0] < 300 and how == 'day' and kind in ('run', 'cancel', 'change'):
                    how = 'CHECK: dated column starting 03:30-05:00 not in the night capture; JR date taken as calendar date'
                calls = [{'station': x['station'], 'sid': sidf(x['station']), 'ad': x['ad'], 'hhmm': x['hhmm'],
                          'm': m + 1440 * delta, 'cell_note': x['cell_note']} for x, m in zip(c['calls'], mins)]
                cols.append({'tbl': tbl, 'title': pg['title'], 'col': c['col'], 'no': c['no'], 'name': c['name'],
                             'ltd': '特急' in c['name'], 'note': c['note'], 'kind': kind, 'dates': dates,
                             'calls': calls, 'early': early, 'delta': delta, 'delta_how': how,
                             'url': L.line_url(tbl), 'raw_file': rel(f)})
    return cols, missing


def instance(c, jr_date):
    """-> (service day, [{station, sid, ad, abs}]) of column c running on JR date jr_date"""
    base = (jr_date - DATES[0]).days * 1440
    ab = [base + x['m'] for x in c['calls']]
    return (ab[0] - DAY_START) // 1440, [dict(x, abs=a) for x, a in zip(c['calls'], ab)]


def overlap(a, b):
    sa = {x['station'] for x in a['calls']}
    return any(x['station'] in sa for x in b['calls'])


# ------------------------------------------------------------------------------------------------ our data
class Ours:
    """our effective data of each service day: open SaturdayHoliday records minus the night-window file's
    cancellations / 時変 replacements, plus its extra and replacement trains"""
    def __init__(self, con, night):
        recs = {}
        for tid, rw, num, typ in con.execute(f"""select train_id, railway, number, type from '{PQ}/tt_trains.parquet'
                where calendar = 'SaturdayHoliday'""").fetchall():
            recs[tid] = {'id': tid, 'railway': rw, 'number': num, 'type': typ, 'stops': [], 'src': 'open'}
        for tid, sid, a, d in con.execute(f"""select s.train_id, s.sid, s.arr_min, s.dep_min from '{PQ}/tt_stops.parquet' s
                join '{PQ}/tt_trains.parquet' t using (train_id) where t.calendar = 'SaturdayHoliday'
                order by s.train_id, s.seq""").fetchall():
            recs[tid]['stops'].append((sid, a, d))
        self.night = night
        cancels = [('replacement ' + t['train_id'], t['cancel']) for t in night['replacements']]
        cancels += [(f"cancellation (superseded by {c.get('superseded_by')})", c) for c in night['cancellations']]
        self.by_day, self.dropped = {}, {}
        for day in (0, 1):
            lst, drop = [], {}
            for r in recs.values():
                why = next((w for w, c in cancels if c['number'] == r['number'] and int(c['day']) == day and
                            (not c.get('railways') or r['railway'] in c['railways'])), None)
                inst = dict(r, abs=[(s, None if a is None else a + 1440 * day, None if d is None else d + 1440 * day)
                                    for s, a, d in r['stops']], day=day)
                if why:
                    drop[r['id']] = (why, inst)
                    continue
                lst.append(inst)
            for t in night['trains'] + night['replacements']:
                first = t['stops'][0]['dep']
                tday = t['cancel']['day'] if t.get('cancel') else (0 if first < 1440 + DAY_START else 1)
                if tday != day:
                    continue
                lst.append({'id': t['train_id'], 'railway': t['railway'], 'number': t['number'], 'type': t['type'],
                            'src': 'allnight-replacement' if t.get('cancel') else 'allnight-extra', 'day': day,
                            'abs': [(s['sid'], s['arr'], s['dep']) for s in t['stops']]})
            self.by_day[day], self.dropped[day] = lst, drop
        self.served = {s for r in recs.values() for s, _, _ in r['stops'] if s}
        self.idx = {d: collections.defaultdict(list) for d in (0, 1)}
        for d in (0, 1):
            for r in self.by_day[d]:
                self.idx[d][r['number']].append(r)

    def match(self, number, day, calls):
        """JR instance vs our records of that number that day (nearest time within 90 min per mapped call)"""
        res = {'records': set(), 'n_cmp': 0, 'n_equal': 0, 'n_near': 0, 'diffs': [], 'missing': []}
        group = self.idx[day].get(number, [])
        for x in calls:
            if not x['sid']:
                continue
            cands = []
            for r in group:
                for s, a, d in r['abs']:
                    if s == x['sid']:
                        v = d if x['ad'] == '発' else a
                        if v is None:
                            v = a if v is d else d
                        cands.append((abs(v - x['abs']), v, a, d, r['id']))
            cands = [c for c in cands if c[0] <= 90]
            if not cands:
                res['missing'].append(x['station'])
                continue
            c = min(cands)
            res['n_cmp'] += 1
            res['records'].add(c[4])
            if c[1] == x['abs'] or x['abs'] in (c[2], c[3]):
                res['n_equal'] += 1
            else:
                res['diffs'].append((x['station'], x['ad'], hm(x['abs'] - 1440 * day), hm(c[1] - 1440 * day)))
            if abs(c[1] - x['abs']) <= 2:
                res['n_near'] += 1
        res['records'] = sorted(res['records'])
        return res

    def any_slot(self, day, calls):
        """our records (any number) that day whose stops coincide with >= 80 % of the JR calls (renumbered)"""
        cnt, tot = collections.Counter(), 0
        for x in calls:
            if not x['sid']:
                continue
            tot += 1
            for r in self.by_day[day]:
                for s, a, d in r['abs']:
                    if s == x['sid'] and x['abs'] in (a, d):
                        cnt[(r['id'], r['number'])] += 1
                        break
        return [(k, v, tot) for k, v in cnt.most_common(3) if tot and v >= 0.8 * tot and v >= 2]


# ------------------------------------------------------------------------------------------------ merging
PRIO = ['still_in_our_data', 'contradicting', 'missing', 'missing_renumbered', 'present_minor_diff',
        'no_time_difference', 'already_equal', 'in_open_data', 'applied', 'no_time_difference_applied',
        'other_instance', 'not_in_our_data', 'outside_network']


def tkey(x):
    t = x.get('dep') or x.get('arr') or '99:99'
    return int(t[:2]) * 60 + int(t[3:])


def merge_tables(lst):
    """one entry per (number, day, note) and physical train (entries sharing a station-time)"""
    groups = collections.OrderedDict()
    for e in lst:
        groups.setdefault((e['number'], e['day'], e['note_text']), []).append(e)
    out = []
    for es in groups.values():
        comps = []
        for e in es:
            key = {(x['station'], x.get('dep') or x.get('arr')) for x in e.get('calls', [])} or {e.get('jr_first')}
            hit = [c for c in comps if c['keys'] & key or (not e.get('calls') and c['es'][0].get('jr_first') ==
                                                           e.get('jr_first'))]
            if hit:
                hit[0]['es'].append(e)
                hit[0]['keys'] |= key
            else:
                comps.append({'es': [e], 'keys': set(key)})
        for c in comps:
            es2 = c['es']
            b = dict(es2[0])
            b['tables'] = [f"{e['tbl']}/{e['col']}" for e in es2]
            b['urls'] = sorted({e['url'] for e in es2})
            b['raw_files'] = sorted({e['raw_file'] for e in es2})
            if 'calls' in b:
                seen, calls = set(), []
                for e in es2:
                    for x in e['calls']:
                        k = (x['station'], x.get('arr'), x.get('dep'))
                        if k not in seen:
                            seen.add(k)
                            calls.append(x)
                b['calls'] = sorted(calls, key=tkey)
                if 'n_changed_calls' in b:
                    b['n_changed_calls'] = sum(1 for x in b['calls'] if x.get('changed'))
            st = sorted({e['status'] for e in es2}, key=lambda z: PRIO.index(z) if z in PRIO else 99)
            b['status'] = st[0]
            b['relation'] = ' | '.join(dict.fromkeys(f"[{e['tbl']}] {e['relation']}" if len(es2) > 1 else
                                                     e['relation'] for e in es2))
            b['ours_records'] = sorted({r for e in es2 for r in e.get('ours_records', [])})
            b['n_mapped'] = max(e.get('n_mapped', 0) for e in es2)     # 0 outside 'extra'
            for k in ('tbl', 'col', 'url', 'raw_file'):
                b.pop(k, None)
            b['url'], b['raw_file'] = b['urls'][0], b['raw_files'][0]
            out.append(b)
    return out


def calls_out(inst, day):
    return [{'station': x['sid'] or x['station'], 'jr_station': x['station'],
             'arr': hm(x['abs'] - 1440 * day) if x['ad'] == '着' else None,
             'dep': hm(x['abs'] - 1440 * day) if x['ad'] == '発' else None} for x in inst]


def merge_calls(cl):
    """着 and 発 rows of one station -> one call; a call with one time gets it as both arr and dep"""
    out = []
    for x in cl:
        if out and out[-1]['station'] == x['station'] and out[-1]['dep'] is None and x['dep'] is not None:
            out[-1]['dep'] = x['dep']
        else:
            out.append(dict(x))
    for x in out:
        if x['arr'] is None:
            x['arr'] = x['dep']
        if x['dep'] is None:
            x['dep'] = x['arr']
    return out


# ------------------------------------------------------------------------------------------------ classification
def classify_all(cols, ours):
    hol = [c for c in cols if c['tbl'].endswith('2')]
    wkd = [c for c in cols if c['tbl'].endswith('1')]
    by_tn = collections.defaultdict(list)
    for c in hol:
        by_tn[(c['tbl'], c['no'])].append(c)
    time_changes, not_running, extra, unconfirmed = [], [], [], []
    run_absent = collections.Counter()

    def regular_of(c, jd):
        os_ = [o for o in by_tn[(c['tbl'], c['no'])] if o is not c and overlap(o, c)]
        rank = {'all': 0, 'run': 1, 'cancel': 2, 'extrastop': 3, 'change': 4}
        os_ = [o for o in os_ if not (o['kind'] in ('change', 'extrastop') and o['dates'] and jd in o['dates'])]
        return sorted(os_, key=lambda o: (rank.get(o['kind'], 9), o['col']))

    def overridden(c, jd):
        return [o for o in by_tn[(c['tbl'], c['no'])] if o is not c and o['kind'] in ('change', 'extrastop')
                and o['dates'] and jd in o['dates'] and overlap(o, c)]

    def first(c):
        return f"{c['calls'][0]['station']} {c['calls'][0]['hhmm']}"

    for jd in DATES.values():
        for c in hol:
            k = c['kind']
            applies = c['dates'] is not None and jd in c['dates']
            if k == 'unknown':
                unconfirmed.append({'number': c['no'], 'tbl': c['tbl'], 'col': c['col'], 'note': c['note'],
                                    'reason': 'note not understood'})
                continue
            if k in ('change', 'extrastop', 'cancel', 'run') and instance(c, jd)[0] not in (0, 1):
                continue
            if k in ('change', 'extrastop') and applies:
                day, inst = instance(c, jd)
                regs = regular_of(c, jd)
                reg_inst = instance(regs[0], jd)[1] if regs else []
                regmap = collections.defaultdict(list)
                for x in reg_inst:
                    regmap[(x['station'], x['ad'])].append(x)
                cl = []
                for x in inst:
                    r = regmap.get((x['station'], x['ad']))
                    rm = min(r, key=lambda y: abs(y['abs'] - x['abs']))['abs'] if r else None
                    cl.append({'station': x['station'], 'sid': x['sid'], 'ad': x['ad'],
                               'regular': hm(rm - 1440 * day) if rm is not None else None,
                               'changed': rm is None or rm != x['abs'], 'cell_note': x['cell_note']})
                stations_jr = {(x['station'], x['ad']) for x in inst}
                dropped = [f"{x['station']} {x['ad']} {hm(x['abs'] - 1440 * day)}" for x in reg_inst
                           if (x['station'], x['ad']) not in stations_jr]
                m_jr = ours.match(c['no'], day, inst)
                m_reg = ours.match(c['no'], day, reg_inst) if reg_inst else None
                chg_inst = [x for x, y in zip(inst, cl) if y['changed']]
                m_chg = ours.match(c['no'], day, chg_inst) if chg_inst else None
                applied_by = [r for r in m_jr['records'] if r.startswith('Official.R.')]
                if not chg_inst:
                    rl = ('no call time differs from the regular column (JR marks: ' +
                          ', '.join(f"{x['station']} {x['ad']} {x['hhmm']}" for x in inst if x['cell_note']) +
                          '); our data: ' + (', '.join(m_jr['records']) or 'not present') +
                          (f" ({m_jr['n_equal']}/{m_jr['n_cmp']} times equal)" if m_jr['n_cmp'] else ''))
                    status = 'no_time_difference' + ('_applied' if applied_by else '')
                elif m_chg and m_chg['n_cmp'] and m_chg['n_equal'] == m_chg['n_cmp'] and applied_by:
                    rl = f"applied by data/allnight_official.json replacement {', '.join(applied_by)}"
                    status = 'applied'
                elif m_chg and m_chg['n_cmp'] and m_chg['n_equal'] == m_chg['n_cmp']:
                    rl = 'our data already has these times (' + ', '.join(m_jr['records']) + ')'
                    status = 'already_equal'
                elif m_jr['n_cmp'] == 0:
                    rl = 'train not in our data (outside our network / not in the open data)'
                    status = 'not_in_our_data'
                elif m_reg and m_reg['n_cmp'] and m_reg['n_equal'] >= max(1, m_reg['n_cmp'] - 1):
                    rl = 'MISSING: our data has the regular times (' + ', '.join(m_reg['records']) + ')'
                    status = 'missing'
                else:
                    rl = 'CONTRADICTING: our times match neither the 時変 nor the regular column (' + \
                         ', '.join(m_jr['records']) + ')'
                    status = 'contradicting'
                calls = merge_calls(calls_out(inst, day))
                regs_m = merge_calls([{'station': y['sid'] or y['station'], 'jr_station': y['station'],
                                       'arr': y['regular'] if y['ad'] == '着' else None,
                                       'dep': y['regular'] if y['ad'] == '発' else None} for y in cl])
                for x, xx in zip(calls, regs_m):
                    x['regular_arr'], x['regular_dep'] = xx['arr'], xx['dep']
                    x['changed'] = (x['arr'], x['dep']) != (xx['arr'], xx['dep'])
                time_changes.append({
                    'number': c['no'], 'name': c['name'], 'limited_express': c['ltd'], 'line': c['title'],
                    'tbl': c['tbl'], 'col': c['col'], 'direction': c['title'].split()[-1], 'day': day,
                    'jr_date': jd.isoformat(), 'kind': '時変' if k == 'change' else '臨停', 'note_text': c['note'],
                    'calls': calls, 'n_changed_calls': sum(1 for y in cl if y['changed']),
                    'regular_col': regs[0]['col'] if regs else None, 'regular_calls_not_in_variant': dropped,
                    'relation': rl, 'status': status, 'ours_vs_jr_diffs': m_jr['diffs'][:12],
                    'ours_records': m_jr['records'], 'url': c['url'], 'raw_file': c['raw_file'],
                    'date_rule': c['delta_how']})
            elif k == 'cancel' and applies:
                day, inst = instance(c, jd)
                m = ours.match(c['no'], day, inst)
                dropped = [(rid, why) for rid, (why, r) in ours.dropped[day].items() if r['number'] == c['no']]
                if m['n_cmp'] and m['n_equal'] >= max(1, m['n_cmp'] // 2):
                    rl = 'MISSING CANCELLATION: still in our data that day (' + ', '.join(m['records']) + ')'
                    status = 'still_in_our_data'
                elif dropped:
                    rl = 'already cancelled by data/allnight_official.json: ' + '; '.join(
                        f'{rid} ({why})' for rid, why in dropped)
                    status = 'applied'
                elif not ours.idx[day].get(c['no']):
                    rl, status = 'not in our data (nothing to do)', 'not_in_our_data'
                else:
                    rl = 'number in our data that day but other times (' + ', '.join(
                        r['id'] for r in ours.idx[day][c['no']]) + ')'
                    status = 'other_instance'
                not_running.append({'number': c['no'], 'name': c['name'], 'limited_express': c['ltd'],
                                    'line': c['title'], 'tbl': c['tbl'], 'col': c['col'], 'day': day,
                                    'jr_date': jd.isoformat(), 'basis': '◆ …は運休', 'note_text': c['note'],
                                    'jr_first': first(c), 'relation': rl, 'status': status,
                                    'ours_records': m['records'], 'url': c['url'], 'raw_file': c['raw_file']})
            elif k == 'run' and not applies:
                day, inst = instance(c, jd)
                m = ours.match(c['no'], day, inst)
                if m['n_cmp'] >= 2 and m['n_equal'] >= max(2, (2 * m['n_cmp']) // 3):
                    other = [o for o in by_tn[(c['tbl'], c['no'])] if o is not c and (
                        o['kind'] == 'all' or (o['kind'] in ('run', 'change', 'extrastop') and jd in o['dates']))
                             and overlap(o, c)]
                    if other:
                        continue
                    not_running.append({'number': c['no'], 'name': c['name'], 'limited_express': c['ltd'],
                                        'line': c['title'], 'tbl': c['tbl'], 'col': c['col'], 'day': day,
                                        'jr_date': jd.isoformat(), 'basis': '◆ …運転 (dates exclude this day)',
                                        'note_text': c['note'], 'jr_first': first(c),
                                        'relation': 'MISSING: JR does not run it that day but our data does ('
                                                    + ', '.join(m['records']) + ')', 'status': 'still_in_our_data',
                                        'ours_records': m['records'], 'url': c['url'], 'raw_file': c['raw_file']})
                else:
                    run_absent[jd.isoformat()] += 1
            elif k == 'run' and applies and overridden(c, jd):
                continue
            elif k == 'run' and applies:
                day, inst = instance(c, jd)
                m = ours.match(c['no'], day, inst)
                if m['n_cmp'] and m['n_equal'] == m['n_cmp'] and len(m['missing']) <= max(0, len(inst) - m['n_cmp']):
                    srcs = sorted({r['src'] for r in ours.idx[day][c['no']] if r['id'] in m['records']})
                    rl = ('applied by data/allnight_official.json extra train ' if 'allnight-extra' in srcs else
                          'already in the open SaturdayHoliday data ') + ', '.join(m['records'])
                    status = 'applied' if 'allnight-extra' in srcs else 'in_open_data'
                elif m['n_cmp'] and m['n_equal'] >= m['n_cmp'] - 1 and m['n_equal'] >= 2:
                    rl = 'present with (near-)equal times: ' + ', '.join(m['records']) + \
                         f" ({m['n_equal']}/{m['n_cmp']} equal; diffs {m['diffs'][:4]})"
                    status = 'present_minor_diff'
                elif m['n_cmp']:
                    rl = (f"CONTRADICTING: number present, {m['n_equal']}/{m['n_cmp']} times equal "
                          f"({', '.join(m['records'])}; diffs {m['diffs'][:4]})")
                    status = 'contradicting'
                else:
                    sl = ours.any_slot(day, inst)
                    if not any(x['sid'] for x in inst):
                        rl, status = 'outside our network (no mapped station)', 'outside_network'
                    elif sl:
                        rl = 'MISSING under this number, but our data has a train in the same slot: ' + \
                             ', '.join(f'{k[0]} ({v}/{t} calls)' for k, v, t in sl)
                        status = 'missing_renumbered'
                    else:
                        rl, status = 'MISSING from our data', 'missing'
                extra.append({'number': c['no'], 'line': c['title'], 'tbl': c['tbl'], 'col': c['col'],
                              'direction': c['title'].split()[-1], 'day': day, 'jr_date': jd.isoformat(),
                              'type': ('LimitedExpress' if c['ltd'] else 'Rapid' if '快速' in c['name'] else 'Local'),
                              'name': c['name'], 'limited_express': c['ltd'],
                              'dest': c['calls'][-1]['station'], 'note_text': c['note'],
                              'calls': merge_calls(calls_out(inst, day)), 'relation': rl, 'status': status,
                              'ours_records': m['records'], 'url': c['url'], 'raw_file': c['raw_file'],
                              'date_rule': c['delta_how'],
                              'n_mapped': sum(1 for x in inst if x['sid'] in ours.served)})
        # 平日 tables: dated columns applying to jd that the 土曜・休日 tables lack
        hol_keys = {(c['tbl'][:4], c['no'], tuple(x['hhmm'] for x in c['calls'])) for c in hol}
        hol_nums = {(c['tbl'][:4], c['no']) for c in hol}
        for c in wkd:
            if c['kind'] in ('run', 'change', 'extrastop') and c['dates'] and jd in c['dates']:
                if (c['tbl'][:4], c['no'], tuple(x['hhmm'] for x in c['calls'])) in hol_keys:
                    continue
                day, inst = instance(c, jd)
                m = ours.match(c['no'], day, inst)
                unconfirmed.append({'number': c['no'], 'name': c['name'], 'tbl': c['tbl'], 'col': c['col'],
                                    'jr_date': jd.isoformat(), 'note': c['note'], 'first': first(c),
                                    'in_holiday_table_same_number': (c['tbl'][:4], c['no']) in hol_nums,
                                    'ours': f"{m['n_equal']}/{m['n_cmp']} equal {m['records']}",
                                    'reason': 'dated column applying to this day found only in the 平日 table'})
    time_changes = merge_tables(time_changes)
    not_running = merge_tables(not_running)
    extra = merge_tables(extra)
    for e in extra:
        if e['status'] != 'applied' and e.get('n_mapped', 0) < 2:
            e['status'] = 'outside_network'
            e['relation'] = (f"outside our timetable: only {e.get('n_mapped', 0)} call(s) at stations that have trains "
                             f"in our tt_stops; " + e['relation'])
    # 臨停: the regular time of each call is the regular column's time at the same STATION (the column with the
    # extra stop has one row more, so a row-wise pairing would shift the regular times by one station)
    for e in time_changes:
        if e['kind'] != '臨停':
            continue
        tbl = e['tables'][0].split('/')[0]
        reg = L.parse_line(L.line_file(tbl))['columns'][e['regular_col']]
        if reg['no'] != e['number'] or not L.classify(reg['note'])[0] == 'all':
            raise SystemExit(f"臨停 {e['number']}: regular column {tbl}/{e['regular_col']} is not a plain column")
        rd = {}
        for x in reg['calls']:
            rd.setdefault(x['station'], [None, None])[0 if x['ad'] == '着' else 1] = x['hhmm'][:2] + ':' + x['hhmm'][2:]
        n = 0
        for x in e['calls']:
            r = rd.get(x['jr_station'])
            ra, rdp = (r[0] or r[1], r[1] or r[0]) if r else (None, None)
            x['regular_arr'], x['regular_dep'] = ra, rdp
            x['changed'] = r is None or (ra, rdp) != (x['arr'], x['dep'])
            n += x['changed']
        e['n_changed_calls'] = n
    return time_changes, not_running, extra, unconfirmed, run_absent


# ------------------------------------------------------------------------------------------------ train pages
class TrainPages:
    """offline route to a train's detail page: cached 土曜・休日 station timetable pages -> the departure at the
    column's time -> the train page listing the number -> the variant page for the date when the calendar says so"""
    def __init__(self):
        self.by_station = collections.defaultdict(list)
        for url in sorted(L._idx()):
            if re.search(r'/2612/timetable/tt\d+/\d+\.html$', url):
                sp = L.station_page(L.cached(url))
                if sp['holiday'] and sp['station']:
                    self.by_station[sp['station']].append((url, sp))
        self._tp = {}

    def page(self, url):
        if url not in self._tp:
            f = L.cached(url)
            self._tp[url] = (f, L.train_page(f)) if f else (None, None)
        return self._tp[url]

    def confirm(self, tg):
        pg = L.parse_line(L.line_file(tg['tbl']))
        cols = [c for c in pg['columns'] if c['no'] == tg['number'] and (tg.get('col') is None or c['col'] == tg['col'])]
        if not cols:
            return {'number': tg['number'], 'tbl': tg['tbl'], 'jr_date': tg['jr_date'], 'error': 'column not found'}
        c = cols[0]
        res = {'number': tg['number'], 'tbl': tg['tbl'], 'jr_date': tg['jr_date'], 'column_note': c['note'],
               'purpose': tg['purpose']}
        cands = [x for x in c['calls'] if x['ad'] == '発' and x['station'] in self.by_station]
        for x in cands:
            hh, mm = int(x['hhmm'][:2]), x['hhmm'][2:]
            for su, sp in self.ranked(x['station'], pg['title']):
                for e in sp['entries']:
                    if e['hh'] != hh or e['mm'] != mm or not e['url']:
                        continue
                    tf, d = self.page(e['url'])
                    if not tf or tg['number'] not in d['numbers']:
                        continue
                    rd = d['run_days']
                    res.update({'station': x['station'], 'station_page': su, 'train_page': e['url'],
                                'train_raw_file': rel(tf), 'numbers': d['numbers'], 'notes': d['notes'],
                                'title': d['title'],
                                'run': {k: rd.get(k) for k in ('2026-12-30', '2026-12-31', '2027-01-01', '2027-01-02')},
                                'stops': stops_of(d)})
                    v = rd.get(tg['jr_date'])
                    if isinstance(v, str):
                        vu = e['url'].rsplit('/', 1)[0] + '/' + v
                        vf, dv = self.page(vu)
                        if vf:
                            res['variant'] = {'page': vu, 'raw_file': rel(vf), 'numbers': dv['numbers'],
                                              'notes': dv['notes'], 'title': dv['title'],
                                              'run': {k: dv['run_days'].get(k) for k in res['run']},
                                              'stops': stops_of(dv)}
                    return res
        res['error'] = 'train page not found via ' + (', '.join(dict.fromkeys(x['station'] for x in cands)) or
                                                       'any cached station page')
        return res

    def ranked(self, station, title):
        """the station's cached pages: those of the line table's direction (title's last word) first, then other
        directions; within each, pages whose line name shares more words with the title first, then by URL"""
        dirw, out = title.split()[-1], []
        for su, sp in self.by_station.get(station, []):
            alt = 0 if sp['direction'] == dirw else 50
            score = -sum(1 for w in re.split(r'[・（）() ]', title) if len(w) >= 2 and w[:2] in sp['line'])
            out.append((score + alt, su, sp))
        return [(su, sp) for _, su, sp in sorted(out, key=lambda z: z[:2])]


def stops_of(d):
    out = []
    for r in d['stops']:
        ts = re.findall(r'(\d{1,2}:\d{2}) ?(着|発)', ' '.join(r[1:]))
        out.append((r[0], [f'{a} {b}' for a, b in ts]))
    return out


def targets(tc, nr, ex):
    T, seen = [], set()

    def add(number, tbl, jr_date, purpose, col=None):
        if (number, tbl, jr_date) not in seen:
            seen.add((number, tbl, jr_date))
            T.append({'number': number, 'tbl': tbl, 'jr_date': jr_date, 'col': col, 'purpose': purpose})
    for e in tc:
        add(e['number'], e['tables'][0].split('/')[0], e['jr_date'], 'time_change', col=e.get('regular_col'))
    for e in nr:
        tbl, col = e['tables'][0].split('/')
        add(e['number'], tbl, e['jr_date'], 'not_running', col=int(col))
    for e in ex:
        if e['status'] in ('missing', 'present_minor_diff', 'contradicting', 'missing_renumbered', 'outside_network'):
            tbl, col = e['tables'][0].split('/')
            # outside_network: checked only when a cached station page leads to the train page (else not_checked)
            add(e['number'], tbl, e['jr_date'], 'extra_outside' if e['status'] == 'outside_network' else 'extra',
                col=int(col))
    for num, tbl, day in OSAKI_CANDIDATES:
        cs = [c for c in L.parse_line(L.line_file(tbl))['columns'] if c['no'] == num]
        if not cs:
            tbl = tbl[:3] + ('u2' if tbl[3] == 'd' else 'd2')
            cs = [c for c in L.parse_line(L.line_file(tbl))['columns'] if c['no'] == num]
        add(num, tbl, DATE_S[day], 'through_link', col=cs[0]['col'] if cs else None)
    return T


def norm_t(t):
    h, m = t.split(':')
    return f'{int(h):02d}:{m}'


def check(entry, kind, cf):
    r = cf.get((entry['number'], entry['jr_date']))
    if not r:
        return {'status': 'not_checked'}
    if 'error' in r:
        return {'status': 'not_found', 'error': r['error']}
    run = r['run'].get(entry['jr_date'])
    out = {'train_page': r['train_page'], 'train_raw_file': r['train_raw_file'], 'numbers': r['numbers'],
           'page_note': r['notes'], 'run_on_date': run, 'station_page': r['station_page']}
    v = r.get('variant')
    if v:
        out.update({'variant_page': v['page'], 'variant_raw_file': v['raw_file'], 'variant_numbers': v['numbers'],
                    'variant_note': v['notes']})
    if kind == 'not_running':
        if run is False:
            out['status'] = 'agrees (calendar: does not run that day)'
        elif isinstance(run, str) and v:
            out['status'] = f"runs with OTHER times that day (variant {v['numbers']}): check"
        else:
            out['status'] = f'DISAGREES: calendar says {run}'
    elif kind == 'extra':
        out['status'] = 'agrees (calendar: runs that day)' if run is True else f'DISAGREES: calendar says {run}'
    elif kind == 'time_change':
        if isinstance(run, str) and v:
            ok, tot, bad = 0, 0, []
            for c in entry['calls']:
                if not c.get('changed'):
                    continue
                ts = [t for s, tt in v['stops'] if s == c['jr_station'] for t in tt] or None
                if ts is None:
                    continue
                vs = {norm_t(x.split()[0]) + x.split()[1] for x in ts}
                want = []
                if c['arr'] and c['arr'] != c['dep']:
                    want.append(c['arr'] + '着')
                want.append(c['dep'] + '発' if c['dep'] else c['arr'] + '着')
                tot += 1
                # a station printed with 発 only in the line table may carry 着 + 発 on the train page
                if any(w in vs for w in want) or (c['dep'] and (c['dep'] + '着') in vs):
                    ok += 1
                else:
                    bad.append(f"{c['jr_station']}: line table {c['arr']}/{c['dep']}, train page {sorted(vs)}")
            out['changed_calls_checked'] = tot
            out['changed_calls_equal'] = ok
            cont = v['numbers'] != r['numbers']
            out['status'] = ('agrees (variant page for the date has the changed times)' if tot and ok == tot else
                             (f"agrees: no time differs; the variant page for the date shows the train as "
                              f"{' → '.join(v['numbers'])} (regular page: {' → '.join(r['numbers'])})" if cont else
                              'agrees: no time differs on the variant page (change concerns platform/notes)')
                             if not tot else 'DISAGREES at ' + '; '.join(bad))
            out['variant_stops_sample'] = [s for s in v['stops'] if s[0] in {c['jr_station'] for c in entry['calls']
                                                                               if c.get('changed')}][:6]
        elif run is True:
            out['status'] = 'calendar shows the regular page for that day (no variant): check'
        else:
            out['status'] = f'calendar says {run}'
    return out


def through_links(cf, night):
    recs = {r['number']: r for r in night['trains']}          # night-window extra trains
    res, seen = [], set()
    for (num, jd), r in sorted(cf.items()):
        if 'error' in r:
            continue
        run = r['run'].get(jd)
        page = r['variant'] if isinstance(run, str) and r.get('variant') else r
        raw = page.get('raw_file') or page.get('train_raw_file')
        d = L.train_page(os.path.join(ROOT, raw))
        nums = d['numbers']
        if r.get('purpose') != 'through_link' and not (len(nums) >= 2 and any(n in recs for n in nums)):
            continue
        url = page.get('page') or r['train_page']
        if len(nums) < 2:
            res.append({'pair': nums, 'queried': num, 'jr_date': jd, 'confirmed': False,
                        'note': f"JR's train page shows {nums[0]} alone ({d['title']}): it is not shown as continuing "
                                f"under another number", 'url': url, 'raw_file': raw,
                        'stops_first_last': [d['stops'][0][:2], d['stops'][-1][:2]] if d['stops'] else None})
            continue
        if tuple(nums) in seen or not any(n in recs for n in nums):
            continue
        seen.add(tuple(nums))
        chg = None
        for row in d['stops']:
            cells = row[1:]
            a, b = ' '.join(cells[:2]), ' '.join(cells[2:])
            if re.search(r'\d:\d{2}', a) and re.search(r'\d:\d{2}', b):
                chg = (row[0], re.findall(r'\d{1,2}:\d{2} ?[着発]', a), re.findall(r'\d{1,2}:\d{2} ?[着発]', b))
        rb = recs.get(nums[1])
        res.append({'pair': nums, 'queried': num, 'jr_date': jd, 'day': 0 if jd == DATE_S[0] else 1,
                    'change_station': chg[0] if chg else None, 'arr_first_number': chg[1] if chg else None,
                    'dep_second_number': chg[2] if chg else None, 'notes': d['notes'], 'title': d['title'],
                    'url': url, 'raw_file': raw, 'confirmed': bool(chg),
                    'in_our_data': (f"our {rb['train_id']} has prev {rb['prev'] or '[]'}" if rb else
                                    'second number not in the night file'),
                    'in_osaki_candidates': f'{nums[0]}→{nums[1]}' in OSAKI_PAIRS})
    return sorted(res, key=lambda x: (x.get('day', 9), x['pair']))


def calendar_statement(tp):
    out = {'pages': []}
    for url in CAL_PAGES:
        f, d = tp.page(url)
        if not f:
            raise SystemExit(f'calendar page not cached: {url}')
        rd = d['run_days']
        out['pages'].append({'url': url, 'raw_file': rel(f), 'numbers': d['numbers'], 'note': d['notes'],
                             'legend': 'このページに表示されている時刻で運転する日（太字で表示）',
                             'runs': {k: rd.get(k) for k in ('2026-12-28', '2026-12-29', '2026-12-30', '2026-12-31',
                                                              '2027-01-01', '2027-01-02', '2027-01-03',
                                                              '2027-01-04')}})
    # page 0 (土曜・休日運転) must run exactly on 12/30 - 1/3 of 12/28 - 1/4, page 1 (平日運転) exactly on the others
    for k, v in out['pages'][0]['runs'].items():
        hol = '2026-12-30' <= k <= '2027-01-03'
        if v is not hol or out['pages'][1]['runs'][k] is not (not hol):
            raise SystemExit(f'calendar pages do not show the 土曜・休日 timetable rule on {k}')
    out['statement'] = (
        'JR East applies the 土曜・休日 (holiday) timetable on 12/30 (Wed) - 1/3 (Sun), so on Thu 2026-12-31 and '
        'Fri 2027-01-01 alike.  Official JR East train-detail pages of the December timetable: a 「土曜・休日運転」 train '
        '(山手線 1007G/1107G, 大崎 10:04) is marked as running (bold) on 12/30, 12/31, 1/1, 1/2, 1/3 and not on '
        '12/28, 12/29, 1/4; a 「平日運転」 train (1033G/1133G, 大崎 10:00) runs 12/28, 12/29, 1/4 and not 12/30 - 1/3.  '
        f'The same rule in words, JR East press release 「冬の臨時列車の運転について」 (2026-10-22, p. 8, {PRESS}): '
        '「※12 月 30 日（水）から 1 月 3 日（日）までは休日ダイヤで運転します。」')
    return out


# ------------------------------------------------------------------------------------------------ main
NIGHT_WINDOW_FLAGS = ['--no-dated-notes', '--no-train-page-links', '--no-jr-arrivals']


def night_window_file(path):
    if path:
        return json.load(open(path, encoding='utf-8')), path
    with tempfile.TemporaryDirectory() as td:
        f = os.path.join(td, 'night_window.json')
        subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'src/build_allnight_official.py'), '--quiet',
                        *NIGHT_WINDOW_FLAGS, '--out', f], check=True)
        return json.load(open(f, encoding='utf-8')), 'built: src/build_allnight_official.py ' + ' '.join(NIGHT_WINDOW_FLAGS)


def deps_from_train_page(extra, cf):
    """the 着-only calls of the extra entries get the 発 of their train page (see the docstring); -> count"""
    import jr_pages as J
    lines, n = {}, 0
    for e in extra:
        chk = e.get('train_page_check') or {}
        r = cf.get((e['number'], e['jr_date']))
        if not r or 'error' in r or r['run'].get(e['jr_date']) is not True or not chk.get('status', '').startswith('agrees'):
            continue
        ad = collections.defaultdict(set)
        for t in e['tables']:
            tbl, col = t.split('/')
            if tbl not in lines:
                lines[tbl] = L.parse_line(L.line_file(tbl))
            for c in lines[tbl]['columns']:
                if c['col'] == int(col):
                    for x in c['calls']:
                        ad[x['station']].add(x['ad'])
        pg = J.train_page(r['train_page'], os.path.basename(r['train_raw_file']))
        cols = [c for c in pg['columns'] if c['number'] == e['number']]
        if len(cols) != 1:
            continue
        C, done = e['calls'], []
        for k in range(1, len(C) - 1):
            c = C[k]
            if ad.get(c['jr_station']) != {'着'} or c['arr'] != c['dep']:
                continue
            rows = [x for x in cols[0]['stops'] if x[1] == c['jr_station']]
            if len(rows) != 1 or rows[0][2] is None or rows[0][3] is None:
                continue
            mn = lambda t: int(t.split(':')[0]) * 60 + int(t.split(':')[1])  # noqa: E731
            ja, jd, ours = mn(rows[0][2]), mn(rows[0][3]), mn(c['arr'])
            gap = (jd - ja) % 1440
            if ja % 1440 != ours % 1440 or not 1 <= gap <= 10:
                continue
            dep = ours + gap
            nxt = C[k + 1]['arr'] or C[k + 1]['dep']
            if nxt and dep > mn(nxt):
                continue
            done.append({'station': c['jr_station'], 'line_table': f"{c['arr']}着 only",
                         'train_page': f"{rows[0][2]}着 {rows[0][3]}発", 'dep': f'{c["dep"]} -> {hm(dep)}'})
            c['dep'] = hm(dep)
        if done:
            e['dep_from_train_page'] = {'page': r['train_page'], 'calls': done}
            n += len(done)
    return n


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--out', default=OUT)
    ap.add_argument('--night', help='night-window file (src/build_allnight_official.py --no-dated-notes '
                                    '--no-train-page-links --no-jr-arrivals --out PATH); built into a temporary file '
                                    'when absent')
    ap.add_argument('--cache-lines', type=int, default=None,
                    help='read only the first N lines of data/raw/jreast_day/urls.tsv (append-only): the page cache '
                         'as it was (also passed to the night-window build); default: all')
    args = ap.parse_args()
    import jr_pages as J
    J.CACHE_LINES = args.cache_lines
    if args.cache_lines is not None:
        NIGHT_WINDOW_FLAGS.extend(['--cache-lines', str(args.cache_lines)])
    night, night_src = night_window_file(args.night)
    if any(r.get('dated') for k in ('trains', 'replacements', 'cancellations') for r in night[k]):
        raise SystemExit('--night must be the night-window file (built with --no-dated-notes)')

    _argv, sys.argv = sys.argv, sys.argv[:1]
    import build_allnight_official as BAO       # read-only use: sid_mapper
    sys.argv = _argv
    con = duckdb.connect()
    _sidf = BAO.sid_mapper(con)

    def sidf(name):
        return _sidf(ALIAS.get(name, name))
    cols, missing = load_columns(sidf, night_lookup())
    miss2 = [t for t in missing if t.endswith('2')]
    if miss2:
        raise SystemExit(f'土曜・休日 line tables not cached: {miss2}')
    unmapped = sorted({x['station'] for c in cols if c['tbl'][4] == '2' for x in c['calls'] if not x['sid']})
    ours = Ours(con, night)
    time_changes, not_running, extra, unconfirmed, run_absent = classify_all(cols, ours)

    tp = TrainPages()
    cf = {}
    for tg in targets(time_changes, not_running, extra):
        r = tp.confirm(tg)
        k = (r['number'], r['jr_date'])
        if 'error' in r and tg['purpose'] == 'extra_outside':
            continue
        if k not in cf or 'error' in cf[k]:
            cf[k] = r
    for kind, lst in (('time_change', time_changes), ('not_running', not_running), ('extra', extra)):
        for e in lst:
            e['train_page_check'] = check(e, kind, cf)
    tls = through_links(cf, night)
    n_dep = deps_from_train_page(extra, cf)
    for key, lst in (('time_changes', time_changes), ('not_running', not_running), ('extra', extra)):
        for e in lst:
            st = e['train_page_check']['status']
            if st in ('not_checked', 'not_found') or st.startswith('DISAGREES') or 'check' in st:
                unconfirmed.append({'list': key, 'number': e['number'], 'day': e['day'], 'name': e['name'],
                                    'limited_express': e['limited_express'], 'status_vs_ours': e['status'],
                                    'tables': e['tables'], 'reason': 'line table only' if st == 'not_checked' else
                                    f"train page: {st}" + (f" - {e['train_page_check'].get('error', '')}"
                                                           if st == 'not_found' else '')})

    # checks
    checks = {'line_tables_cached': len(TABLES) * 4 - len(missing), 'weekday_tables_not_cached': missing,
              'night_window_file': night_src, 'page_cache': J.cache_state()}
    for name, lst in (('time_changes', time_changes), ('not_running', not_running), ('extra', extra)):
        if not lst:
            raise SystemExit(f'{name}: empty')
        for e in lst:
            if e['day'] not in (0, 1) or e['jr_date'] not in (DATE_S[0], DATE_S[1]):
                raise SystemExit(f"{name} {e['number']}: day {e['day']} / jr_date {e['jr_date']}")
    for e in time_changes:
        for x in e['calls']:
            if tkey({'dep': x['arr']}) > tkey({'dep': x['dep']}):
                raise SystemExit(f"time change {e['number']} d{e['day']} {x['jr_station']}: arr after dep")
    for t in tls:
        if t['confirmed'] and not (t['arr_first_number'] and t['dep_second_number']):
            raise SystemExit(f"through link {t['pair']}: times missing")
    checks['train_pages_checked'] = sum(1 for r in cf.values() if 'error' not in r)
    checks['train_pages_not_found'] = sorted(f'{k[0]} {k[1]}' for k, r in cf.items() if 'error' in r)

    cnt = lambda lst, f: dict(collections.Counter(f(e) for e in lst))  # noqa: E731
    tpc = collections.Counter((k, e['train_page_check']['status'].split(' (')[0].split(':')[0])
                              for k, lst in (('time_changes', time_changes), ('not_running', not_running),
                                             ('extra', extra)) for e in lst).most_common()
    out = {
        'source': 'JR East デジタル時刻表 2026年12月 (https://timetables.jreast.co.jp/2612/timetable-v/XXX{d2,u2,d1,u1}'
                  f'.html, {len(TABLES)} line tables; data per 交通新聞社「JR時刻表」2026年12月号), with the train-detail '
                  'pages (train/NNN/NNNNNN.html) and 土曜・休日 station timetable pages (timetable/ttNNNN/NNNNNNN.html); '
                  'raw pages in data/raw/jreast_day/ (see urls.tsv; URL list data/jreast_day_urls.txt); parsed by '
                  'src/jr_line_pages.py, built by src/build_dated_input.py; table 295 上野東京ライン is not read (its '
                  'trains appear in tables 101/238/239/240)',
        'fetched_at': 'see data/raw/jreast_day/urls.tsv (fetch time per page; 2026-12-10 JST)',
        'calendar_statement': calendar_statement(tp),
        'time_convention': 'HH:MM of the service day (day 0 = 2026-12-31, day 1 = 2027-01-01); after midnight '
                           '24:xx…; day 0 equals data/allnight_official.json absolute minutes, day 1 = absolute - 1440.  '
                           'For night-window entries `day` is the service day the times are written in, NOT JR\'s '
                           'operating day: a column of a ◆12月31日運転 train leaving 03:30-03:59 has day 1 with 03:xx, '
                           'one of a ◆1月1日運転 train leaving 01:20-03:20 has day 0 with 25:xx-27:xx.  (day, HH:MM) '
                           'always gives the absolute minute; use `jr_date` for JR\'s date.',
        'station_names': 'our tt_stops sid (mapped with src/build_allnight_official.sid_mapper); calls that cannot be '
                         'mapped keep the JR name (outside our network)',
        'unmapped_stations': unmapped,
        'counts': {
            'time_changes': len(time_changes), 'time_changes_by_status': cnt(time_changes, lambda e: e['status']),
            'time_changes_ordinary': sum(1 for e in time_changes if not e['limited_express']),
            'not_running': len(not_running), 'not_running_by_status': cnt(not_running, lambda e: e['status']),
            'not_running_ordinary': sum(1 for e in not_running if not e['limited_express']),
            'extra': len(extra), 'extra_by_status': cnt(extra, lambda e: e['status']),
            'extra_ordinary': sum(1 for e in extra if not e['limited_express']),
            'unconfirmed': len(unconfirmed), 'extra_calls_dep_from_train_page': n_dep,
            'jr_dated_runs_not_applying_and_absent_from_ours': dict(run_absent),
            'train_page_checks': {f'{a}: {b}': n for (a, b), n in tpc},
            'through_links': len(tls), 'through_links_confirmed': sum(1 for t in tls if t['confirmed']),
            'through_links_not_shown_by_jr': [t['queried'] for t in tls if not t['confirmed']]},
        'time_changes': time_changes, 'not_running': not_running, 'extra': extra, 'unconfirmed': unconfirmed,
        'through_links': tls, 'train_page_checks': [], 'build': checks,
        'verification': {'by': 'src/build_dated_input.py (train-detail page checks: counts.train_page_checks; build checks: '
                               'build)'},
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps(out['counts'], ensure_ascii=False, indent=1))
    print('->', args.out)


if __name__ == '__main__':
    main()
