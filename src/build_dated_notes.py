#!/usr/bin/env python3
"""JR East's date-specific notes for the WHOLE of 2026-12-31 and 2027-01-01 -> the night file.

Called by src/build_allnight_official.py (after the night-window build, before the file is written; disable with
--no-dated-notes).  Not a stand-alone step.

Reads  data/raw/jreast_day/dated_notes.json  (all 時変 / 臨停 / 運休 / ◆運転 notes of the December-2026 line tables
                                               that apply to 12/31 or 1/1, plus the 山手線 through links at 大崎;
                                               made by src/build_dated_input.py, offline, from the official pages
                                               listed in data/jreast_day_urls.txt and cached under
                                               data/raw/jreast_day/ (read as data by src/jr_line_pages.py and
                                               src/jr_pages.py), checked train by train against JR's
                                               train-detail pages)
       data/parquet/tt_trains.parquet, tt_stops.parquet (via build_allnight_official.OpenTT and a name query)
Adds to the night-file dict (same format the scheduler reads, see src/schedule.py):
  (a) time changes (時変 / 臨停), status 'missing' (our data has the regular times): the regular SaturdayHoliday
      instance is copied with JR's times into 'replacements' (one record per open-data record, ids
      Dated.R.<railway>.<number>.d<day>), each carrying cancel {number, day, railways}.  The copy covers the WHOLE
      physical train of the open data: every record reachable over next / prev (other railways, other numbers:
      e.g. 3133M -> 3232M at 安房鴨川, 2213M -> 2013M 成田エクスプレス) is copied too, unchanged where JR's
      column does not reach, so that staying on board keeps working (the scheduler links next / prev only
      inside one day set).  JR's calls are matched to our stops by sid and regular time (+-2 min) and each
      matched stop is SHIFTED by JR's change: arr += JR arr - regular arr, dep += JR dep - regular dep (JR's line
      tables print only 発 at most intermediate stations, where dated_notes.json repeats it as arr; our open-data
      arrival, often 1 min earlier, keeps its dwell; where JR prints one time, our arr or dep must equal it, where
      it prints both, our dep must equal JR's regular departure, else the build fails).
      ONE RULE for JR calls our data does not have (2026-12-10): a call is kept only if it is at a station of our
      network that some train of our data serves (the regular open-data records of the SaturdayHoliday calendar
      or a train of the night file); calls elsewhere are dropped and listed (calls_dropped_not_served).  So the
      臨停 成田 of the 成田エクスプレス is inserted (in time order, into the record of the previous matched call,
      with JR's times), while the 常磐線 calls 南中郷 … いわき of 543M / 553M north of 高萩 (the open data ends at
      高萩, and no train of our data serves that section) are not -- the same reason that keeps 1561M / 438M / 677M
      out below.  A former terminus / origin that gets an inserted call after / before it takes JR's departure /
      arrival there (it no longer keeps dep = arr; b_tt_verify N1).  First / last stops of a record keep arr = dep.
      Status 'not_in_our_data' (no regular instance): by the same rule, added as an extra train when >= 2 of its
      calls are at stations our timetable serves (あずさ83号 9083M); otherwise reported (1561M, 438M, 677M:
      regular trains on sections without any train in our data).
  (b) not running ('◆ …は運休' / '◆ …運転' whose dates exclude the day), status 'still_in_our_data': a
      cancellation {number, day, railways} for all open-data records of that number linked by next / prev
      (e.g. 8027M Tokaido + Ito); keyed by (number, day, railways), so one train listed in two columns is
      cancelled once.  Records of another number linked to it are reported (linked_open_records*); in this data
      they are the other half of a renumbered train that JR lists as not running too (9051M / 9053M, ...).
  (c) extra trains ('◆ …運転' applying), status 'missing': new records in 'trains' (ids Dated.X.<number>.d<day>,
      split per railway like the night-window extras), type JR-East.LimitedExpress for limited expresses (the
      scheduler's limited-express rule applies), else by name.  Two dated extras with the same name and day whose
      end / start station coincide within 15 min (renumbered en route: 新宿さざなみ 9045M -> 9047M at 千葉,
      草津・四万 9082M at 渋川) are linked by next / prev.
  (d) through links at 大崎: the 12 confirmed 12/31 pairs at 大崎 (regular 山手線 train continuing as a 9xxxG night
      train): the first-number train (the night file's 時変 replacement if there is one, else a copy of the
      regular record) gets next -> the night train, which gets prev.  Because links only work inside one day set,
      the regular day-0 records of that trainset BEFORE it (its prev chain back to the first departure of the
      day; loop boundaries at 大崎 have 0-2 min gaps) are copied into 'replacements' as well (ids
      Dated.T.Yamanote.<number>.d0, cancel of the regular record, times unchanged).  The 1/1 pairs JR shows as separate
      trains (9301G, 9323G, 9366G) stay unlinked.
  (e) (2026-12-10, second round) JR's 着 minutes from the cached train page of the variant that runs that day, for the
      Dated.R copies (out['base_corrections']['dated_copies_jr_arrivals']).  Since 2026-12-17 only the page column
      of the record's own number is read (src/boundary_links.column_instances; on a page of two coupled portions the
      merged rows gave 2215M 東京 09:56, 2015M's arrival; the 2215M column prints 10:00), and when several cached
      columns of the number run that day, only those with a row at the record's first stop whose 発 is the record's
      first departure are kept (another train of the same number, 339M 上野－勝田, made the result depend on the
      cache).  The other night records get JR's earlier 着 in the last step of the build (src/jr_arrivals.py).
  (f) (2026-12-10, second round) BASE_CORRECTIONS: trains without a dated note whose open-data minutes are optimistic
      against JR's December 土曜・休日 line tables get JR's minutes on 12/31 and 1/1 as 'replacements' with ids
      Corr.R.<railway>.<number>.d<day> and a 'base_correction' field (not 'dated'; not counted as dated changes).
  (f2) (2026-12-17, fourth round) PAGE_CORRECTIONS: trains the scheduler runs whose open-data minutes or stops differ
      from JR's train page of the day at a stop inside the train (1881E 新橋, 439M 小俣 / 足利, 73M from 龍ケ崎市 on, the
      stops 1M 友部 and かいじ 3107M / 3111M / 3136M / 3140M / 3148M 勝沼ぶどう郷 that JR does not make on 12/31 and 1/1):
      the whole physical train is copied as in (f) (Corr.R ids, 'base_correction' field, cancel of that day) with the
      minutes of the page column of the number (着 and 発 at every stop); the listed line tables must have a column that
      equals the page; the build stops unless the differences found are exactly the expected ones
      (page_correction_step, tested on synthetic data).
  (f3) (2026-12-17, fourth round) trains JR's own train page does not run on the day: every open-data train the
      scheduler would run on day d after the steps above is cancelled on d when its strictly matching page columns
      (and the variant pages their calendars name) all mark d 'none'; the build stops on ambiguous evidence.  Kept
      apart from the 35 dated-note cancellations: entries in 'cancellations' with a 'page_calendar' field, block
      'page_calendar_cancellations', count page_calendar_cancellations (page_calendar_step).  Result on the cache of
      3464 lines: none (every train-day JR does not run is already cancelled by the night-window build or by (b); the
      74 earlier cancellations are checked against the pages too: 66 do not run per page; the 8 山手線 trains 2305G,
      2325G, 2361G, 2400G, 2407G, 2414G, 2423G, 2427G have a 'none' cell on 12/31 and a cell naming the page of the
      day, which lists them under 9305G ... 9427G with the same minutes: the night file's Official.X records).
      Since the repair of 2026-12-17 the build stops if a record of another number that still runs links into a
      train (f3) cancels, and a page of the day without the number counts as 'other_numbers', not 'none'.
  (g) (2026-12-17) through running across the regular / night-file boundary (src/boundary_links.py): every pair one
      record of which is regular and the other a night record, found as (a) an open-data link with one side
      cancelled, (b) a regular end and a night start (or the reverse) 0-6 min apart at one station with both ends
      free, or (p) a cached train page listing the two numbers, is decided from JR's train page of that day.  A pair
      the page shows as one run, with every printed time equal to our records, is linked: the regular record and its
      whole chain away from the junction (closure over next when the regular record is second, over prev when it is
      first) are copied into 'replacements' (ids Dated.T.<railway>.<number>.d<day>, dated.category
      'boundary_link_chain', cancel of that day, times unchanged) and the junction gets next / prev.  The build stops
      if the night record's end is already linked, a chain record is already cancelled or copied that day, another
      kept record links into the chain, a number is not unique on its railway (cancel_of), or the junction does not
      match the page.  Repeated until nothing is left to link; out['boundary_links'] lists the links with their proof
      (page, cached file, run date, 着 / 発, chain copied and its span) and every other pair with JR's evidence
      (separate / undecided / page times differ / second departs before the first arrives).  The build stops if a
      pair found on a page (source (p), times within 5 min) ends in anything but 'separate' (the page shows one run
      but our minutes do not fit it), or any pair in 'conflict'.  (Third round, 2026-12-17) a row of such a page
      whose 着 / 発 are within 5 min of our times but not equal never counts as separation (boundary_links.decide:
      'page_through_evidence', outcome 'not linked: page times differ'): the build stops on it, naming the pair,
      the page and both times.  Step (g) is boundary_step(), tested on synthetic data in
      tests/test_jr_pages_steps.py.  Result (2026-12-17, cache of 3464 lines, 2860 cached train pages read): 7 links
      at 大崎 (12/31 2212G->2312G, 2216G->2316G, 2217G->2317G, 2309G->9409G; 1/1 400G->500G, 402G->502G,
      403G->503G), 107 records copied; 98 pairs separate per JR's pages (e.g. 1/1 9323G->401G, 9366G->460G,
      9301G->561G), none undecided.  The count depends on the step (f2) copies: without them it was 82 (with 1043
      and with 2634 cached train pages too); the 16 more pairs each have a Corr.R copy on one side.
  Copies carry the open record's dest label (see dest_of), unless the copy ends elsewhere.
Entries the night-window build already applies (status applied / no_time_difference_applied, and the 35 night
運休) are NOT applied again: each is checked against the night file and listed under dated_notes.skipped.
Entries the train-detail page could not confirm are applied too and flagged confirmed = false.
Every added record carries 'dated' {category, jr_date, tables, note, confirmed}; the file gains a 'dated_notes'
info block (source, calendar statement, applied / skipped lists, counts) and counts.dated_*.
Result (2026-12-10): 25 time-change entries (23 replacements = 47 records incl. 13 unchanged records of the same
physical trains; 2 x あずさ83号 as extra trains), 35 cancellations, 65 extra trains (62 limited expresses + 9061E,
9960E, 9060E; 136 records + 4 あずさ83号 records = 140), 12 through links (190 copied 山手線 records), 240 entries
skipped (listed), 10 applied entries flagged unconfirmed; calls inserted: 成田 into the six 1/1 成田エクスプレス; calls
dropped as not served: 南中郷 … いわき (9 each) of 543M / 553M (since 2026-12-10: those two records end at 高萩 as in
the open data; nothing else in the night file changed).  These are the counts of 2026-12-10; on the cache of 3464
lines (2026-12-17): dated_extra_trains 67 (140 records, 62 limited expresses), dated_unconfirmed_applied 2;
dated_time_change_entries_applied 25, dated_replacement_records 47, dated_cancellations 35, dated_through_links 12
(190 records), dated_entries_skipped 240 as above.  NOTE for consumers: the copied records replace open-data records of the same number
on that day, so an itinerary that rides them shows the Dated.* id (same number, same times) instead of the
JR-East.* id; itineraries built before this change must be regenerated (tests/validate_itinerary.py reports their
legs on cancelled raw records).
Times: dated_notes.json gives HH:MM of the service day `day` (0 = 12/31, 1 = 1/1, after midnight 24:xx); the
night file uses absolute minutes = 1440 * day + HH:MM.
"""
import json, os
from collections import Counter, defaultdict

import duckdb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PQ = os.path.join(ROOT, 'data/parquet')
NOTES = os.path.join(ROOT, 'data/raw/jreast_day/dated_notes.json')
LTD = 'JR-East.LimitedExpress'
DAY_START = 210
TOL = 2                 # regular-time tolerance when matching JR calls to our stops (minutes)
# Base corrections: train number -> December 土曜・休日 line tables (timetable-v/<id>.html) that print it.  The
# list comes from a 2026-12-10 comparison of all our calls with JR's December tables made during the cross-validation
# against another enthusiast's independent project (calls on trains without a dated note where our open data are
# optimistic); every minute applied is read from our cached copy of the official page, not from that project.
BASE_CORRECTIONS = [('421M', ['642d2', '240d2']), ('1223M', ['642d2', '240d2']), ('1199M', ['642d2', '240d2']),
                    ('763M', ['246d2', '240d2']), ('1435M', ['213d2'])]
# listed by that comparison too, but our record equals JR's 土休日 column (the comparison matched the 上り 401K
# 綾瀬 04:38 to our 下り 401K 綾瀬 04:58): checked at build time, not changed
BASE_CHECKED_EQUAL = [('401K', ['641d2'])]
LINK_GAP = 15           # max gap of a renumbered-en-route link between two dated extras (minutes)
# (2026-12-17, fourth round) PAGE_CORRECTIONS: trains the scheduler runs whose open-data minutes / stops differ from
# JR's train page of the day at a stop inside the train (comparison of all cached train pages with our records, found by
# the reviews of 2026-12-17).  The minutes come from the page column of the number, which prints 着 and 発 at every stop
# (the line tables print only 発 at most stops); the line tables listed must have a column of the number that equals
# the page wherever it prints the train (corroboration; its 運転日 / 臨停 / 時変 note is recorded).  Expected
# differences: our stop -> 'ours arr/dep -> JR arr/dep' (HH:MM of the service day, the same on 12/31 and 1/1) or
# 'ours arr/dep -> not on the page' (a stop JR does not make that day: the 臨停 notes of 1M 友部 and the かいじ
# 勝沼ぶどう郷 exclude 12/31 and 1/1); the build stops if the page shows anything else.
PAGE_CORRECTIONS = [
    ('1881E', 'train/065/068813.html', ['238u2', '101d2'], {'新橋': '14:53/14:53 -> 14:52/14:53'}),
    ('439M', 'train/020/023851.html', ['237d2'], {'小俣': '09:35/09:35 -> 09:34/09:35',
                                                  '足利': '09:44/09:45 -> 09:45/09:45'}),
    ('73M', 'train/075/076481.html', ['240d2'], {
        '龍ケ崎市': '19:03/19:03 -> 19:02/19:03', '牛久': '19:08/19:08 -> 19:07/19:07',
        '土浦': '19:20/19:20 -> 19:15/19:16', '石岡': '19:30/19:30 -> 19:25/19:26', '友部': '19:41/19:42 -> 19:37/19:37',
        '水戸': '19:51/19:52 -> 19:47/19:48', '勝田': '19:56/19:57 -> 19:52/19:53', '東海': '20:03/20:03 -> 19:58/19:59',
        '大甕': '20:08/20:09 -> 20:04/20:04', '常陸多賀': '20:12/20:13 -> 20:08/20:08',
        '日立': '20:16/20:17 -> 20:12/20:12', '高萩': '20:27/20:27 -> 20:23/20:23'}),
    ('1M', 'train/045/047901.html', ['240d2'], {'友部': '08:01/08:02 -> not on the page'}),
    ('3107M', 'train/050/054873.html', ['223d2'], {'勝沼ぶどう郷': '09:55/09:55 -> not on the page'}),
    ('3111M', 'train/050/054892.html', ['223d2'], {'勝沼ぶどう郷': '10:55/10:55 -> not on the page'}),
    ('3136M', 'train/060/063573.html', ['223u2'], {'勝沼ぶどう郷': '15:33/15:33 -> not on the page'}),
    ('3140M', 'train/060/063802.html', ['223u2'], {'勝沼ぶどう郷': '16:29/16:30 -> not on the page'}),
    ('3148M', 'train/060/063583.html', ['223u2'], {'勝沼ぶどう郷': '18:18/18:19 -> not on the page'}),
]


def pm(s):
    if s is None:
        return None
    h, m = s.split(':')
    return int(h) * 60 + int(m)


def hm(m):
    return '-' if m is None else f'{m // 60:02d}:{m % 60:02d}'


def merge_calls(calls, sidf, day):
    """calls of one entry -> [{name, sid, arr, dep, ra, rd}] in absolute minutes (ra / rd: regular times of the
    service day, None for an added 臨停 call).  A train spanning two tables lists the shared stretch twice:
    calls of the same station within 1 min are merged (arr = min, dep = max), then sorted by time."""
    off = 1440 * day
    out = []
    for i, c in enumerate(calls):
        a, d = pm(c.get('arr') or c.get('dep')), pm(c.get('dep') or c.get('arr'))
        ra = pm(c.get('regular_arr') or c.get('regular_dep')) if (c.get('regular_arr') or c.get('regular_dep')) else None
        rd = pm(c.get('regular_dep') or c.get('regular_arr')) if (c.get('regular_arr') or c.get('regular_dep')) else None
        x = {'name': c['station'], 'sid': sidf(c['station']), 'arr': a + off, 'dep': d + off, 'ra': ra, 'rd': rd, 'i': i}
        dup = next((p for p in out if p['name'] == x['name'] and
                    min(abs(p['arr'] - x['arr']), abs(p['dep'] - x['dep']), abs(p['dep'] - x['arr']),
                        abs(p['arr'] - x['dep'])) <= 1), None)
        if dup is None:
            out.append(x)
            continue
        dup['arr'], dup['dep'] = min(dup['arr'], x['arr']), max(dup['dep'], x['dep'])
        if x['ra'] is not None:
            dup['ra'] = x['ra'] if dup['ra'] is None else min(dup['ra'], x['ra'])
            dup['rd'] = x['rd'] if dup['rd'] is None else max(dup['rd'], x['rd'])
    out.sort(key=lambda x: (x['arr'], x['dep'], x['i']))
    flat = [v for x in out for v in (x['arr'], x['dep'])]
    if any(b < a for a, b in zip(flat, flat[1:])):
        raise SystemExit(f'dated notes: non-monotone calls after merging: {[(x["name"], x["arr"], x["dep"]) for x in out]}')
    return out


def record_helpers(tt, night_ids, meta, dest_of, copied):
    """the record helpers of apply (module level since 2026-12-17, third round, so that step (g) can be tested on
    synthetic data): tt = OpenTT (recs, by_num); night_ids = ids already in the night file; meta = open record id ->
    {name, direction}; dest_of(rid, stops) -> dest label; copied = dict (open record id, day) -> new id, filled here.
    -> (closure, check_unique, copy_records, cancel_of)"""

    def closure(ids, same_number=None, follow=('next', 'prev')):
        """open-data records reachable from ids over the links in `follow` (default: the whole physical train; step
        (g) walks one direction: next = the rest of the day after a junction, prev = the day before it)"""
        seen, todo = set(), list(ids)
        while todo:
            x = todo.pop()
            if x in seen or x not in tt.recs:
                continue
            r = tt.recs[x]
            if same_number is not None and r['number'] != same_number:
                continue
            seen.add(x)
            todo += [y for k in follow for y in r[k]]
        return seen

    def check_unique(number, rails, recs):
        allr = {r['id'] for r in tt.by_num.get(number, []) if r['railway'] in rails}
        if allr != set(recs):
            raise SystemExit(f'dated notes: cancel {number} on {sorted(rails)} would hit {sorted(allr - set(recs))} too')

    def copy_records(ids, day, prefix, extra_fields, stop_times=None):
        """copy open-data records (service day `day`) into night records; links kept inside the set"""
        off = 1440 * day
        recs = []
        base = Counter(f'{rid.split(".")[1]}.{tt.recs[rid]["number"]}' for rid in ids)
        for rid in sorted(ids, key=lambda x: (tt.recs[x]['stops'][0][2], x)):
            r = tt.recs[rid]
            num = r['number']
            nid = f'{prefix}.{rid.split(".")[1]}.{num}.d{day}'
            if base[f'{rid.split(".")[1]}.{num}'] > 1:      # (fourth round) two records of one number on one railway
                nid += '.' + rid.split('.SaturdayHoliday')[-1].lstrip('.')   # (3107M .1 / .2): the open id's suffix
            if nid in night_ids or any(x['train_id'] == nid for x in recs):
                raise SystemExit(f'dated notes: duplicate id {nid}')
            stops = stop_times[rid] if stop_times else [
                {'sid': s, 'name': s, 'arr': a + off, 'dep': d + off} for s, a, d in r['stops']]
            m = meta.get(rid, {})
            recs.append({'train_id': nid, 'railway': r['railway'], 'direction': m.get('direction') or r['direction'],
                         'type': r['type'] or 'JR-East.Local', 'number': num, 'name': m.get('name'),
                         'dest': dest_of(rid, stops), 'stops': stops, 'next': [], 'prev': [],
                         'open_record': rid, **extra_fields(r)})
            copied[(rid, day)] = nid
        idmap = {x['open_record']: x['train_id'] for x in recs}
        for x in recs:
            r = tt.recs[x['open_record']]
            x['next'] = [idmap[n] for n in r['next'] if n in idmap]
            x['prev'] = [idmap[p] for p in r['prev'] if p in idmap]
        return recs

    def cancel_of(recs_ids, day):
        byn = defaultdict(set)
        for rid in sorted(recs_ids):
            byn[tt.recs[rid]['number']].add(rid)
        res = {}
        for num, ids in sorted(byn.items()):
            rails = sorted({tt.recs[i]['railway'] for i in ids})
            check_unique(num, rails, ids)
            res[num] = {'number': num, 'day': day, 'railways': rails}
        return res

    return closure, check_unique, copy_records, cancel_of


def boundary_step(tt, base_night, base_cancels, pages, sidf, closure, cancel_of, copy_records, copied):
    """step (g) of apply (module level since 2026-12-17, third round, for tests on synthetic data).
    base_night: the night records so far (out trains + replacements + the dated / corrected records), in that order;
    base_cancels: every cancel so far (cancellations + the replacements' cancel fields); pages: src/jr_pages.train_pages();
    sidf: page station name -> sid; closure / cancel_of / copy_records / copied: from record_helpers.
    -> (bl_reps, bl_added, bl_rounds, not_linked); stops (SystemExit) as described in the module docstring."""
    import boundary_links as BL
    bl_reps, bl_added, bl_rounds = [], [], []

    def bl_world():
        return BL.World(tt, base_night + bl_reps, base_cancels + [r['cancel'] for r in bl_reps])

    for rnd in range(4):
        W = bl_world()
        aud = BL.audit(W, pages, sidf)
        todo_links = [c for c in aud if c['outcome'] == 'link'
                      and not any(e['compare']['differences'] for e in c['link_evidence'])]
        bl_rounds.append(len(todo_links))
        if not todo_links:
            break
        if rnd == 3:
            raise SystemExit(f'boundary links: still {len(todo_links)} links to make after 3 rounds')
        byid_now = {r['train_id']: r for r in base_night + bl_reps}
        for c in todo_links:
            n1, n2, day, X = c['numbers'][0], c['numbers'][1], c['day'], c['at']
            ev = c['link_evidence'][0]
            what = f"boundary link {n1} -> {n2} at {X} {c['arr']}/{c['dep']} d{day} ({ev['page']})"
            reg_first = c['first_is'] == 'regular'
            reg_id = c['first'] if reg_first else c['second']
            N = byid_now[c['second'] if reg_first else c['first']]
            if (N['prev'] if reg_first else N['next']):
                raise SystemExit(f'{what}: night record {N["train_id"]} is already linked '
                                 f'({N["prev"] if reg_first else N["next"]})')
            chain = closure([reg_id], follow=('prev',) if reg_first else ('next',))
            for x in sorted(chain):
                if W.removed(x, day) or (x, day) in copied:
                    raise SystemExit(f'{what}: chain record {x} is already removed or copied on day {day}')
                for y in tt.recs.values():
                    if y['id'] not in chain and not W.removed(y['id'], day) and (x in y['next'] or x in y['prev']):
                        raise SystemExit(f'{what}: {y["id"]} links into the chain record {x}')
            try:
                cancels = cancel_of(chain, day)      # stops if a number is not unique on its railway
            except SystemExit as e:
                raise SystemExit(f'{what}: step (g) chain copy: {e}')
            recs = copy_records(chain, day, 'Dated.T', lambda r: {
                'cancel': cancels[r['number']],
                'dated': {'category': 'boundary_link_chain', 'jr_date': BL.DATES[day],
                          'note': f'regular chain copied so that {n1} -> {n2} (one train at {X} on JR\'s train page '
                                  f'{ev["page"]}) runs through inside the night set', 'confirmed': True,
                          'boundary_link': f'{n1}->{n2}'}})
            C = next(x for x in recs if x['open_record'] == reg_id)
            if reg_first:
                ok = (not C['next'] and C['stops'][-1]['sid'] == X == N['stops'][0]['sid']
                      and BL.hm(C['stops'][-1]['arr']) == c['arr'] and BL.hm(N['stops'][0]['dep']) == c['dep'])
            else:
                ok = (not C['prev'] and C['stops'][0]['sid'] == X == N['stops'][-1]['sid']
                      and BL.hm(N['stops'][-1]['arr']) == c['arr'] and BL.hm(C['stops'][0]['dep']) == c['dep'])
            if not ok:
                raise SystemExit(f'{what}: junction times / stations of {C["train_id"]} and {N["train_id"]} do not '
                                 f'match the page')
            a, b = (C, N) if reg_first else (N, C)
            a['next'].append(b['train_id'])
            b['prev'].append(a['train_id'])
            bl_reps.extend(recs)
            byid_now.update({x['train_id']: x for x in recs})
            span = recs[0] if reg_first else recs[-1]
            bl_added.append({
                'numbers': [n1, n2], 'date': BL.DATES[day], 'day': day, 'at': X, 'arr': c['arr'], 'dep': c['dep'],
                'first': a['train_id'], 'second': b['train_id'], 'regular_side': reg_id,
                'page': ev['page'], 'file': ev['file'], 'page_run_date': ev['run_date'], 'page_numbers': ev['numbers'],
                'times_compared_with_page': ev['compare']['compared_times'],
                'page_rows_beyond_our_chain': ev['compare']['page_rows_beyond_our_chain'],
                'chain_copied': 'prev (the regular record is first)' if reg_first else
                                'next (the regular record is second)',
                'records_copied': len(recs), 'copies': [x['train_id'] for x in recs],
                'chain_span': (f'{recs[0]["number"]} {BL.hm(recs[0]["stops"][0]["dep"])} .. '
                               f'{recs[-1]["number"]} {BL.hm(recs[-1]["stops"][-1]["arr"])}'),
                'span_end_away_from_junction': f'{span["number"]} at {span["stops"][0 if reg_first else -1]["sid"]}',
                'sources': c['sources']})
    not_linked = []
    for c in aud:                                   # the final audit: nothing left to link
        if c['outcome'] == 'link':
            c['outcome'] = 'not linked: page times differ'
        not_linked.append(c)
    # (2026-12-17, second round) a pair that a JR page lists as n1 -> n2 through X (source (p), our record ends /
    # starts within boundary_links.PAGE_TOL min of the page's 着 / 発) must come out as linked or as separate per
    # another page; anything else means our records do not fit the page (a wrong minute in the night CSV or the
    # open data): the build stops instead of losing the link.  So does any 'conflict'.  (Third round) so does any
    # pair with 'page_through_evidence' (boundary_links.decide: a page that shows the two numbers as one run at X
    # with 着 / 発 within PAGE_TOL of our times but not equal; such a row never counts as separation).
    bad = [c for c in not_linked if c['outcome'] == 'conflict' or c.get('page_through_evidence') or
           (c['outcome'] != 'separate' and any(x.startswith('(p)') for x in c['sources']))]
    if bad:
        raise SystemExit('boundary links: step (g): pairs that a JR train page shows as one run at the junction but '
                         'that could not be linked (fix the data or the rule):\n' + '\n'.join(
                             f"  {c['numbers'][0]} -> {c['numbers'][1]} d{c['day']} at {c['at']} {c['arr']}/{c['dep']} "
                             f"({c['first']} -> {c['second']}): " + '; '.join(
                                 [c['outcome']] +
                                 [f"{e['page']} ({e['run_date']}) shows {c['numbers'][0]} {c['numbers'][1]} as one run "
                                  f"at {c['at']}: JR 着 {e['jr_arr']} 発 {e['jr_dep']}, ours {e['our_arr']} / "
                                  f"{e['our_dep']}; differences {e['compare']['differences']}"
                                  for e in c.get('page_through_evidence', [])] +
                                 [f"{e['page']} differences {e['compare']['differences']}"
                                  for e in c.get('link_evidence', [])] + [f"sources {c['sources']}"])
                             for c in bad))
    # (third round) a page junction n1 -> n2 at X that a night record of n1 / n2 runs through (X not its last /
    # first stop, time within PAGE_TOL): a wrong minute reordered the stops and no candidate could form
    inside = BL.junction_inside(W, pages, sidf)
    if inside:
        raise SystemExit('boundary links: step (g): JR train page junctions that our night records run through '
                         '(fix the data or the rule):\n' + '\n'.join(f'  {x}' for x in inside))
    return bl_reps, bl_added, bl_rounds, not_linked


def line_corroboration(num, page_rows, tables, line_page):
    """the line-table columns of `num` in `tables` that equal the page column wherever they print the train: every
    call at a page row of that name with the same minute (着 = the page's 着, 発 = its 発; a row printing one time
    stands for both), and every page row between the column's first and last call is a call of the column.
    page_rows: [(name, arr, dep)] (minutes, any day offset).  -> [{table, col, note, url}] per table; stops if a
    table has none"""
    out = []
    names = [n for n, a, d in page_rows]
    for t in tables:
        pg = line_page(t)
        if pg is None:
            raise SystemExit(f'page correction {num}: line table {t} not cached')
        ok = []
        for c in pg['columns']:
            if c['no'] != num or not c['calls']:
                continue
            good, idx = True, []
            for x in c['calls']:
                m = int(x['hhmm'][:2]) * 60 + int(x['hhmm'][2:])
                hit = [i for i, (n, a, d) in enumerate(page_rows) if n == x['station']]
                if len(hit) != 1:
                    good = False
                    break
                n, a, d = page_rows[hit[0]]
                jt = (a if a is not None else d) if x['ad'] == '着' else (d if d is not None else a)
                if jt is None or jt % 1440 != m:
                    good = False
                    break
                idx.append(hit[0])
            if good and idx:
                called = {c2['station'] for c2 in c['calls']}
                good = all(names[i] in called for i in range(min(idx), max(idx) + 1))
            if good:
                ok.append({'table': t, 'col': c['col'], 'note': c['note'], 'url': pg['url'], 'file': pg['file']})
        if not ok:
            raise SystemExit(f'page correction {num}: no column of line table {t} equals the train page')
        out += ok
    return out


def page_correction_step(tt, entries, inst, sidf, served, line_page, closure, cancel_of, copy_records, copied,
                         handled, urlbase='https://timetables.jreast.co.jp/2612/'):
    """step (f2) (2026-12-17, fourth round): base corrections from JR's train page (PAGE_CORRECTIONS).
    inst: src/boundary_links.column_instances (dates the run calendar marks 'ok'); served: stations some train of our
    data serves; handled(number, ids, day) -> True if an earlier step already cancels / copies the train that day.
    For each entry and day: exactly one instance of the page and date with a column of the number; the records of the
    number whose first stop is a row of that column with our first departure are the train on the page; the whole
    physical train (closure) is copied (ids Corr.R.<railway>.<number>.d<day>, cancel of that day, as step (f)): stops
    on the page get the page's minutes (a record's first stop: 発, arr = dep; last stop: 着, dep = arr; a row printing
    one time stands for 着 and 発), a stop inside a record that the column does not print is dropped, records of the
    closure off the page are copied unchanged.  The build stops if the differences found are not exactly the
    expected ones, if the page prints a stop at a station our data serves between two stops of a record that the
    record lacks, if a record's first / last stop is not on the page, if a minute moves by more than 15, if another
    record links into the train, or if the train is already handled.  -> (records, info list)"""
    recs_out, info = [], []
    for num, page, tables, expected in entries:
        url = urlbase + page
        corro = None
        for day in (0, 1):
            off = 1440 * day
            date = '2026-12-31' if day == 0 else '2027-01-01'
            cs = [c for c in inst if c['url'] == url and c['date'] == date and c['numbers'][0] == num]
            if len(cs) != 1:
                raise SystemExit(f'page correction {num} d{day}: {len(cs)} columns of {url} run on {date}')
            col = cs[0]
            rows = col['rows']
            if corro is None:
                corro = line_corroboration(num, [(n, a, d) for _, n, a, d in rows], tables, line_page)
            on_page = sorted(r['id'] for r in tt.by_num.get(num, []) if r['stops'] and any(
                row[0] == r['stops'][0][0] and row[3] == r['stops'][0][2] + off for row in rows))
            if not on_page:
                raise SystemExit(f'page correction {num} d{day}: no record of {num} starts on {url}')
            ids = sorted(closure(on_page))
            for y in tt.recs.values():
                if y['id'] not in ids and any(x in y['next'] or x in y['prev'] for x in ids):
                    raise SystemExit(f'page correction {num}: {y["id"]} links into {ids}')
            if handled(num, ids, day):
                raise SystemExit(f'page correction {num} d{day}: already handled by the night file / dated notes')
            stops, diffs, dropped = {}, {}, []
            for rid in ids:
                R = tt.recs[rid]['stops']
                if rid not in on_page:
                    stops[rid] = [{'sid': x, 'name': x, 'arr': a + off, 'dep': d + off} for x, a, d in R]
                    continue
                S, j = [], None
                for k, (sid, oa, od) in enumerate(R):
                    first, last = k == 0, k == len(R) - 1
                    lo = 0 if j is None else j + 1
                    m = next((i for i in range(lo, len(rows)) if rows[i][0] == sid and sid), None)
                    if first and m is not None and rows[m][3] != od + off:
                        m = next((i for i in range(lo, len(rows)) if rows[i][0] == sid and rows[i][3] == od + off),
                                 None)
                    if m is None:
                        if first or last:
                            raise SystemExit(f'page correction {num} d{day}: {rid} {"first" if first else "last"} '
                                             f'stop {sid} not on {url}')
                        key = f'{hm(oa)}/{hm(od)} -> not on the page'
                        if sid in diffs:
                            raise SystemExit(f'page correction {num} d{day}: {sid} twice')
                        diffs[sid] = key
                        dropped.append(f'{rid} {sid} {hm(oa)}/{hm(od)}')
                        continue
                    if j is not None:
                        miss = [rows[i][1] for i in range(j + 1, m) if rows[i][0] in served]
                        if miss:
                            raise SystemExit(f'page correction {num} d{day}: {url} prints {miss} between two stops of '
                                             f'{rid} (not in our record)')
                    j = m
                    _, nm, ja, jd = rows[m]
                    ja, jd = (ja if ja is not None else jd), (jd if jd is not None else ja)
                    na, nd = (jd, jd) if first else (ja, ja) if last else (ja, jd)
                    if abs(na - off - oa) > 15 or abs(nd - off - od) > 15:
                        raise SystemExit(f'page correction {num} d{day}: {sid} ours {hm(oa)}/{hm(od)} JR '
                                         f'{hm(na - off)}/{hm(nd - off)}')
                    if (na - off, nd - off) != (oa, od):
                        if sid in diffs:
                            raise SystemExit(f'page correction {num} d{day}: {sid} twice')
                        diffs[sid] = f'{hm(oa)}/{hm(od)} -> {hm(na - off)}/{hm(nd - off)}'
                    S.append({'sid': sid, 'name': sid, 'arr': na, 'dep': nd})
                flat = [v for x in S for v in (x['arr'], x['dep'])]
                if any(b < a for a, b in zip(flat, flat[1:])):
                    raise SystemExit(f'page correction {num} d{day}: {rid} non-monotone with JR minutes')
                stops[rid] = S
            if diffs != expected:
                raise SystemExit(f'page correction {num} d{day}: {url} no longer shows the expected differences: '
                                 f'expected {expected}, found {diffs}')
            cancels = cancel_of(ids, day)
            src = {'page': url, 'file': col['file'], 'column': col['column'], 'page_numbers': col['page_numbers'],
                   'run_date': date, 'line_tables_equal': corro}
            recs = copy_records(ids, day, 'Corr.R', lambda r: {
                'cancel': cancels[r['number']],
                'base_correction': {'reason': 'base_correction', 'jr_date': date,
                                    'note': 'open-data minutes / stops differ from JR\'s train page of the day '
                                            '(column of the number; 休日ダイヤ on 12/31 and 1/1); JR\'s page applied',
                                    'sources': [url] + [f'{x["table"]}/{x["col"]}' for x in corro]}},
                stop_times=stops)
            recs_out += recs
            info.append({'number': num, 'day': day, 'records': [r['train_id'] for r in recs], 'open_records': ids,
                         'sources': [src], 'calls_changed': [f'{k} {v}' for k, v in sorted(diffs.items())
                                                             if not v.endswith('not on the page')],
                         'stops_dropped': dropped, 'cancels': list(cancels.values()), 'from': 'train page'})
    return recs_out, info


LOOSE_TOL = 30          # step (f3): a page column 'matches loosely' (minutes, see page_calendar_step)
MIN_WEEKEND_OK = 2      # step (f3): a page whose calendar runs on fewer Saturdays / Sundays is a special-day page


def _variant_url(url, v):
    """run-calendar cell 'NNNNNN.html' of page url -> the URL of that page (same folder), else None"""
    return url.rsplit('/', 1)[0] + '/' + v if isinstance(v, str) and v.endswith('.html') else None


def _rec_abs(r, day):
    off = 1440 * day
    return {'train_id': r['id'], 'number': r['number'],
            'stops': [{'sid': s, 'name': s, 'arr': a + off, 'dep': d + off} for s, a, d in r['stops']]}


def _loose(rec, c, tol=LOOSE_TOL):
    """page column instance c shows the record loosely: >= 2 and >= half of the record's stops found on the column
    in order (by sid) at a printed time within tol min of ours"""
    rows, j, n = c['rows'], -1, 0
    for s in rec['stops']:
        k = next((m for m in range(j + 1, len(rows)) if rows[m][0] == s['sid'] and s['sid'] and
                  min([abs(t - s['dep']) for t in rows[m][2:] if t is not None] or [tol + 1]) <= tol), None)
        if k is not None:
            j, n = k, n + 1
    return n >= 2 and 2 * n >= len(rec['stops'])


def page_calendar_step(tt, base_night, base_cancels, pages, sidf, closure, check_unique, copied, check_cancels=(),
                       P=print):
    """step (f3) (2026-12-17, fourth round): open-data trains that JR's own train page does not run on the day.
    tt = OpenTT; base_night / base_cancels: the night records and every cancel so far (as boundary_step); pages:
    src/jr_pages.train_pages(); sidf: page station name -> sid; closure / check_unique / copied: from record_helpers.
    For every open-data record the scheduler would run on day d (no cancel of an earlier step hits it, not copied),
    whole trains (the records of one number linked by next / prev) together: the page column instances of the
    number (src/boundary_links.column_instances, every date, with its run-calendar cell) that match a record
    STRICTLY (src/jr_arrivals.align: the record's stops in order, the first at a row whose 発 is its first departure,
    every 発 printed equal to ours) decide.  The date of such an instance is fixed by its time axis (a page printed
    24:xx under 12/31 or 00:xx under 1/1 puts its times on one absolute axis only).
      runs           a strict instance whose cell is 'ok', or a cell naming another page ('NNNNNN.html', followed up
                     to 3 pages) whose column of the same number is 'ok' that day: kept;
      does not run   at least one strict instance and every strict instance (variants followed) 'none': the train is
                     cancelled on d: {number, day, railways} of all its records (check_unique), entry with the
                     evidence (page URL, cached file, column, the date's calendar cell, the 運転日 text as printed);
                     records of other numbers linked by next / prev are listed (linked_open_records), as in step (b),
                     and the build stops if one of them still runs that day (not cancelled by any step, not copied);
      no evidence    no strict instance: kept.
    A cell naming a page that has no column of the number that day ('other_numbers': the train runs under another
    number that day, e.g. 山手線 2305G -> 9305G on 12/31) is not a 'none': with 'none' cells beside it the build stops,
    alone it keeps the train ('undecided').
    A page whose run calendar marks fewer than MIN_WEEKEND_OK Saturdays / Sundays 'ok' is a special-day page (e.g. the
    255系 pages of 新宿わかしお 9051M / 9053M, '１２月５日運転', with the regular minutes): its 'none' is not decisive
    (on the cache of 3235 lines, before the regular pages 019131 / 019141 were cached, it alone would have cancelled
    9051M / 9053M / 9056M / 9058M on 12/31, which run).  A train with only such pages is kept and counted.
    The build stops instead of cancelling when the evidence is ambiguous: a strict cell says 'none' and another strict
    cell names a page that is not cached or is 'other' / missing, a page column of the number that matches the train
    only loosely (_loose: >= 2 and >= half of a record's stops within LOOSE_TOL min) runs that day (also through a
    variant page), or two records of the train get different answers; and it stops when a train has only loose (no
    strict) page columns, none of which runs that day.  Strict cells without any 'none' (not on the calendar,
    'other', a variant page not cached) prove nothing: the train is kept and counted ('undecided: ...').
    -> (cancels, info): cancels in the format of out['cancellations'] (field 'page_calendar' instead of 'dated');
    info: counts and the check of check_cancels (the earlier cancellations without a replacement record) against
    the pages (evidence only; 'does not run under its number per page' when the page of the day lists other numbers
    only)."""
    import boundary_links as BL
    import jr_arrivals as JA
    W = BL.World(tt, base_night, base_cancels)
    inst = BL.column_instances(pages, sidf, all_dates=True)
    by_num, by_page = defaultdict(list), defaultdict(list)
    for c in inst:
        by_num[c['numbers'][0]].append(c)
        by_page[(c['url'], c['date'])].append(c)
    cached = {p['url'] for p in pages}
    import datetime
    weekend_ok = {p['url']: sum(1 for k, v in p['run_days'].items() if v is True and
                                datetime.date.fromisoformat(k).weekday() >= 5) for p in pages}

    def ev(c, cell=None):
        return {'page': c['url'], 'file': c['file'], 'column': c['column'], 'page_numbers': c['page_numbers'],
                'date': c['date'], 'calendar': {True: 'ok', False: 'none', None: 'not on the calendar'}.get(
                    c['run'], c['run']) if cell is None else cell, 'run_note': c['run_note']}

    def verdict(c, num, depth=0):
        """-> ('ok' | 'none' | 'uncached' | 'unknown', [evidence]) for one instance, variant pages followed"""
        v = c['run']
        if v is True:
            return 'ok', [ev(c)]
        if v is False:
            if weekend_ok.get(c['url'], 0) < MIN_WEEKEND_OK:
                return 'special', [ev(c), {'page': c['url'], 'note': f'runs on {weekend_ok.get(c["url"], 0)} '
                                                                     'Saturdays / Sundays of its calendar: a '
                                                                     'special-day page, not decisive'}]
            return 'none', [ev(c)]
        u = _variant_url(c['url'], v)
        if u is None or depth >= 3:
            return 'unknown', [ev(c)]
        if u not in cached:
            return 'uncached', [ev(c), {'variant_page_not_cached': u}]
        res, evs = [], [ev(c)]
        for x in by_page[(u, c['date'])]:
            if x['numbers'][0] == num:
                r, e = verdict(x, num, depth + 1)
                res.append(r)
                evs += e
        if not res:         # (repair 2026-12-17) the day's page carries other numbers only: not a plain 'none'
            nums = sorted({x['numbers'][0] for x in by_page[(u, c['date'])]})
            return 'other_numbers', evs + [{'variant_page': u, 'note': f'no column of {num}; the page of the day '
                                                                      f'lists {nums}'}]
        for k in ('ok', 'uncached', 'unknown', 'other_numbers', 'special'):
            if k in res:
                return k, evs
        return 'none', evs

    cancels, decided, seen = [], [], set()
    stat = Counter()
    for r0 in sorted(tt.recs.values(), key=lambda r: r['id']):
        for day in (0, 1):
            if (r0['id'], day) in seen:
                continue
            ids = sorted(closure([r0['id']], same_number=r0['number']))
            for i in ids:
                seen.add((i, day))
            run = [i for i in ids if not W.removed(i, day) and (i, day) not in copied]
            if not run:
                continue
            num = r0['number']
            strict, loose = [], []
            for i in run:
                rec = _rec_abs(tt.recs[i], day)
                if len(rec['stops']) < 2:
                    continue
                for c in by_num.get(num, ()):
                    if JA.align(rec, c)[0] is not None:
                        strict.append((i, c))
                    elif _loose(rec, c):
                        loose.append((i, c))
            if not strict and not loose:
                stat['no page column of the number matches'] += 1
                continue
            sv = [(i, c) + verdict(c, num) for i, c in strict]
            lv = [(i, c) + verdict(c, num) for i, c in loose]
            what = f'page calendar: {num} d{day} ({", ".join(run)})'
            if any(x[2] == 'ok' for x in sv):
                stat['runs (strict page column)'] += 1
                per_rec = {i: {x[2] for x in sv if x[0] == i} for i in {x[0] for x in sv}}
                if any(v == {'none'} for v in per_rec.values()):
                    raise SystemExit(f'{what}: the records of the train get different answers from their pages: '
                                     f'{[(x[0], x[1]["url"], x[2]) for x in sv]}')
                continue
            if not sv:
                if any(x[2] == 'ok' for x in lv):
                    stat['runs (only loose page columns; times differ)'] += 1
                    continue
                raise SystemExit(f'{what}: only loosely matching page columns, none of which runs that day '
                                 f'(ambiguous): {[(x[1]["url"], x[1]["column"], x[2]) for x in lv]}')
            if all(x[2] == 'special' for x in sv):
                stat['no decisive page (only special-day pages that do not run it)'] += 1
                continue
            if not any(x[2] == 'none' for x in sv):
                stat['undecided: ' + ','.join(sorted({x[2] for x in sv}))] += 1      # nothing says 'none': kept
                continue
            bad = [x for x in sv if x[2] not in ('none', 'special')]
            if bad:
                raise SystemExit(f'{what}: strict page columns say "none" and {[(x[1]["url"], x[2], x[3]) for x in bad]}')
            lok = [x for x in lv if x[2] in ('ok', 'uncached', 'unknown')]
            if lok:
                raise SystemExit(f'{what}: strict page columns do not run it, but loosely matching columns '
                                 f'{[(x[1]["url"], x[1]["column"], x[2]) for x in lok]} (ambiguous)')
            allr = sorted({x['id'] for x in tt.by_num.get(num, ()) if x['id'] in ids})
            rails = sorted({tt.recs[i]['railway'] for i in allr})
            check_unique(num, rails, allr)
            partners = sorted({x for i in allr for x in tt.recs[i]['next'] + tt.recs[i]['prev']
                               if x not in allr and x in tt.recs})
            evid = []
            for i, c, v, e in sv:
                for x in e:
                    if x not in evid:
                        evid.append(x)
            date = BL.DATES[day]
            notes = sorted({x['run_note'] for x in evid if x.get('run_note')})
            cancels.append({'number': num, 'day': day, 'railways': rails, 'open_record': allr[0], 'open_records': allr,
                            'superseded_by': None,
                            'reason': f'JR\'s train page does not run it on {date} (run calendar '
                                      f'{"; ".join(sorted({x["page"] + " " + date + " = " + str(x["calendar"]) for x in evid if "page" in x}))}'
                                      f'; 運転日: {" / ".join(notes) or "-"})',
                            'page_calendar': {'jr_date': date, 'evidence': evid, 'strict_matches': len(sv),
                                              'loose_matches_not_running': len(lv)},
                            **({'linked_open_records': partners} if partners else {})})
            stat['does not run -> cancelled'] += 1
    # (repair 2026-12-17) a record of another number that still runs that day must not link into a cancelled train
    ckeys = {(c['number'], c['day'], r) for c in cancels for r in c['railways']}
    for c in cancels:
        day = c['day']
        for p in c.get('linked_open_records', ()):
            rp = tt.recs[p]
            if W.removed(p, day) or (p, day) in copied or (rp['number'], day, rp['railway']) in ckeys:
                continue
            raise SystemExit(f'page calendar: {c["number"]} d{day} does not run per its page, but {p} '
                             f'({rp["number"]}), which still runs that day, links into it by next / prev '
                             f'(decide by hand)')
    # evidence only: the earlier cancellations without a replacement record, checked the same way
    check = []
    for c in check_cancels:
        day, num = int(c['day']), c['number']
        ids = [r['id'] for r in tt.by_num.get(num, ()) if not c.get('railways') or r['railway'] in c['railways']]
        sv, pv = [], []
        for i in ids:
            rec = _rec_abs(tt.recs[i], day)
            if len(rec['stops']) >= 2:
                for x in by_num.get(num, ()):
                    if JA.align(rec, x)[0] is not None:
                        v = verdict(x, num)[0]
                        sv.append(v)
                        e = {'page': x['url'], 'column': x['column'], 'date': x['date'], 'result': v,
                             'run_note': x['run_note']}
                        if e not in pv:
                            pv.append(e)
        rest = set(sv) - {'special'}
        res = 'runs per page' if 'ok' in sv else 'does not run per page' if rest == {'none'} else \
            'does not run under its number per page (the page of the day lists other numbers)' \
            if rest and rest <= {'none', 'other_numbers'} else \
            'no strict page column' if not sv else 'undecided: ' + ','.join(sorted(set(sv)))
        check.append({'number': num, 'day': day, 'railways': c.get('railways'), 'page_result': res,
                      'dated': bool(c.get('dated')), **({'pages': pv} if pv else {})})
    info = {'counts': dict(sorted(stat.items())), 'cancelled': len(cancels),
            'earlier_cancellations_checked': dict(sorted(Counter(x['page_result'] for x in check).items())),
            'earlier_cancellations': check}
    P(f'  page calendar (f3): {dict(sorted(stat.items()))}; earlier cancellations: '
      f'{info["earlier_cancellations_checked"]}')
    return cancels, info



def apply(out, tt, BA, P=print, path=NOTES):
    """out: the night-file dict built by build_allnight_official.main; tt: its OpenTT; BA: that module."""
    notes = json.load(open(path, encoding='utf-8'))
    con = duckdb.connect()
    ourset = {r[0] for r in con.execute(f"select sid from '{PQ}/tokyo_stations.parquet'").fetchall()}
    meta = {r[0]: {'name': r[1], 'direction': r[2]} for r in con.execute(
        f"select train_id, name_ja, direction from '{PQ}/tt_trains.parquet' where calendar = 'SaturdayHoliday'").fetchall()}
    # stations some train of our data serves: the regular open-data records + the night file's trains (one rule
    # for inserted calls of time changes and for 'not_in_our_data' entries, see the docstring)
    served = {s[0] for r in tt.recs.values() for s in r['stops'] if s[0]} | \
        {s['sid'] for r in out['trains'] + out['replacements'] for s in r['stops'] if s.get('sid')}

    def sidf(name):
        return name if name in ourset else None

    unconf = {(u['list'], u['number'], u['day'], tuple(u['tables'])) for u in notes['unconfirmed']}

    def confirmed(lst, e):
        return (lst, e['number'], e['day'], tuple(e['tables'])) not in unconf

    def day_of(rec):
        return 0 if rec['stops'][0]['dep'] < 1440 + DAY_START else 1

    # ---------------- what the night-window build already holds
    night_ids = {r['train_id'] for r in out['trains'] + out['replacements']}
    night_trains = defaultdict(list)            # (number, day) -> records (extra trains)
    for r in out['trains']:
        night_trains[(r['number'], day_of(r))].append(r)
    night_rep = defaultdict(list)               # (number, day) -> replacement records
    for r in out['replacements']:
        night_rep[(r['cancel']['number'], r['cancel']['day'])].append(r)
    night_cancel = {(c['number'], c['day']) for c in out['cancellations']} | set(night_rep)

    applied = {'time_changes': [], 'not_running': [], 'extra': [], 'through_links': []}
    skipped = []
    new_reps, new_trains, new_cancels = [], [], []
    cancel_keys = set()                          # (number, day, railways) added here
    copied = {}                                  # (open record id, day) -> new record id

    def skip(lst, e, why, check=None):
        skipped.append({'list': lst, 'number': e['number'], 'day': e['day'], 'tables': e.get('tables'),
                        'status': e.get('status'), 'reason': why, **({'check': check} if check else {})})

    open_dest = None

    def dest_of(rid, stops):
        """(2026-12-10, second round) the destination label the scheduler shows for the open record (schedule.load_records:
        names of dest_ids, else the direction, e.g. 熱海 for 1873E, InnerLoop / OuterLoop for the 山手線), unless
        the copy's terminus differs from the open record's (JR's change moves it), then the copy's own last stop."""
        nonlocal open_dest
        if open_dest is None:
            import schedule as S
            open_dest = {r['id']: r['dest'] for r in S.load_records()}
        if stops[-1]['sid'] == tt.recs[rid]['stops'][-1][0] and open_dest.get(rid):
            return open_dest[rid]
        return stops[-1]['name'] or ''

    closure, check_unique, copy_records, cancel_of = record_helpers(tt, night_ids, meta, dest_of, copied)

    # ================= (a) time changes
    for e in notes['time_changes']:
        st, key = e['status'], (e['number'], e['day'])
        if st in ('applied', 'no_time_difference_applied'):
            ok = key in night_rep
            skip('time_changes', e, 'already applied by the night-window build (replacement '
                 f'{", ".join(r["train_id"] for r in night_rep.get(key, [])) or "MISSING"})', 'ok' if ok else 'NOT FOUND')
            if not ok:
                raise SystemExit(f'dated notes: {key} marked {st} but the night file has no replacement')
            continue
        if st == 'already_equal':
            skip('time_changes', e, 'our open data already carries JR\'s changed times')
            continue
        if st == 'not_in_our_data':
            calls = merge_calls(e['calls'], sidf, e['day'])
            n_served = sum(1 for c in calls if c['sid'] in served)
            if n_served < 2:
                skip('time_changes', e, f'regular train not in our timetable and only {n_served} call(s) at stations '
                     'our timetable serves (section without any train in our data)')
                continue
            recs = emit_extra(e, calls, 'time_change_no_regular_instance', confirmed('time_changes', e), tt, BA,
                              night_ids | {x['train_id'] for x in new_trains})
            new_trains.extend(recs)
            applied['time_changes'].append(summary(e, recs, 'added as an extra train (no regular instance in our data)',
                                                   confirmed('time_changes', e)))
            continue
        if st != 'missing':
            raise SystemExit(f'dated notes: unknown time-change status {st}')
        if key in night_rep or key in night_cancel:
            raise SystemExit(f'dated notes: {key} is missing per the notes but the night file already handles it')
        ids = closure(e['ours_records'])
        day, off = e['day'], 1440 * e['day']
        hit = [i for i in ids if (tt.recs[i]['number'], day) in night_cancel or (i, day) in copied]
        if hit:
            raise SystemExit(f'dated notes: {key}: records of the same physical train already handled: {hit}')
        calls = merge_calls(e['calls'], sidf, day)
        stops = {rid: [{'sid': s, 'name': s, 'arr': a + off, 'dep': d + off} for s, a, d in tt.recs[rid]['stops']]
                 for rid in ids}
        mism, arr_only, n_set, inserted, dropped, last = [], [], 0, [], [], None
        pend = []
        ends0 = {rid: (S[0], S[-1]) for rid, S in stops.items()}   # original first / last stop objects
        jr_at = {}                                                  # id(stop object) -> matched JR call
        for c in calls:
            cand = []
            if c['sid'] and c['ra'] is not None:
                for rid in sorted(ids):
                    for k, s in enumerate(stops[rid]):
                        if s['sid'] != c['sid']:
                            continue
                        oa, od = tt.recs[rid]['stops'][k][1], tt.recs[rid]['stops'][k][2]
                        dd = min(abs(oa - c['ra']), abs(od - c['rd']), abs(oa - c['rd']), abs(od - c['ra']))
                        if dd <= TOL:
                            cand.append((rid, k, oa, od))
            if not cand:
                pend.append((c, last))
                continue
            for rid, k, oa, od in cand:
                first, lastk = k == 0, k == len(stops[rid]) - 1
                if not (first or lastk) and od != c['rd'] and not (c['ra'] == c['rd'] and oa == c['ra']):
                    mism.append(f'{c["name"]} ours {hm(oa)}/{hm(od)} JR regular {hm(c["ra"])}/{hm(c["rd"])}')
                if not (first or lastk) and (oa, od) != (c['ra'], c['rd']):
                    arr_only.append(c['name'])
                na, nd = oa + off + (c['arr'] - off - c['ra']), od + off + (c['dep'] - off - c['rd'])
                stops[rid][k]['arr'], stops[rid][k]['dep'] = min(na, nd), nd
                jr_at[id(stops[rid][k])] = c
                n_set += 1
            last = max(cand, key=lambda x: (x[0] in e['ours_records'], x[1]))[:2]
        for c, prv in pend:                                     # JR calls without a stop of ours: insert
            if c['sid'] is None:
                continue
            if c['sid'] not in served:                          # the one rule (docstring): not served -> dropped
                dropped.append(f'{c["name"]} {hm(c["arr"] - off)}/{hm(c["dep"] - off)}')
                continue
            if prv is None:
                raise SystemExit(f'dated notes: {e["number"]} d{day}: cannot place {c["name"]} (no earlier matched call)')
            rid = prv[0]
            S = stops[rid]
            k = next((j for j in range(len(S)) if S[j]['arr'] > c['arr']), len(S))
            S.insert(k, {'sid': c['sid'], 'name': c['name'], 'arr': c['arr'], 'dep': c['dep']})
            inserted.append(f'{c["name"]} {hm(c["arr"] - off)}/{hm(c["dep"] - off)} into {rid}')
        for rid, S in sorted(stops.items()):
            f0, l0 = ends0[rid]
            if S[-1] is not l0 and id(l0) in jr_at:             # former terminus, calls inserted after it (N1)
                l0['dep'] = max(l0['arr'], jr_at[id(l0)]['dep'])
            if S[0] is not f0 and id(f0) in jr_at:              # former origin, calls inserted before it
                f0['arr'] = min(f0['dep'], jr_at[id(f0)]['arr'])
            S[0]['arr'] = S[0]['dep']
            S[-1]['dep'] = S[-1]['arr']
            flat = [v for s in S for v in (s['arr'], s['dep'])]
            if any(b < a for a, b in zip(flat, flat[1:])):
                raise SystemExit(f'dated notes: {rid} d{day} non-monotone after applying JR times')
        cancels = cancel_of(ids, day)
        conf = confirmed('time_changes', e)
        recs = copy_records(ids, day, 'Dated.R', lambda r: {
            'cancel': cancels[r['number']],
            'dated': {'category': 'time_change' if r['number'] == e['number'] else 'time_change_same_physical_train',
                      'kind': e['kind'], 'jr_number': e['number'], 'jr_date': e['jr_date'], 'tables': e['tables'],
                      'note': e['note_text'], 'confirmed': conf}}, stop_times=stops)
        for x in recs:
            x['name'] = x['name'] or (e['name'] if x['number'] == e['number'] else None)
        new_reps.extend(recs)
        if mism:
            raise SystemExit(f'dated notes: {e["number"]} d{day}: our times differ from JR\'s regular column: {mism}')
        applied['time_changes'].append({**summary(e, recs, 'replacement', conf),
                                        'calls_set': n_set, 'calls_inserted': inserted,
                                        'calls_dropped_not_served': dropped,
                                        'arrival_not_printed_by_jr': arr_only,
                                        'cancels': list(cancels.values()),
                                        'changed': [f'{c["station"]} {c.get("regular_arr")}/{c.get("regular_dep")}'
                                                    f'->{c["arr"]}/{c["dep"]}' for c in e['calls'] if c.get('changed')]})

    # ================= (b) not running
    for e in notes['not_running']:
        st, key = e['status'], (e['number'], e['day'])
        if st == 'applied':
            ok = key in night_cancel
            skip('not_running', e, 'already cancelled by the night-window build', 'ok' if ok else 'NOT FOUND')
            if not ok:
                raise SystemExit(f'dated notes: {key} marked applied but the night file does not cancel it')
            continue
        if st != 'still_in_our_data':
            raise SystemExit(f'dated notes: unknown not-running status {st}')
        ids = closure(e['ours_records'], same_number=e['number'])
        rails = sorted({tt.recs[i]['railway'] for i in ids})
        check_unique(e['number'], rails, ids)
        ck = (e['number'], e['day'], tuple(rails))
        partners = sorted({x for i in ids for x in tt.recs[i]['next'] + tt.recs[i]['prev']
                           if x not in ids and x in tt.recs})      # (links to other operators' records: not in our data)
        conf = confirmed('not_running', e)
        if ck in cancel_keys:
            skip('not_running', e, 'same train already cancelled from another column of the line tables')
            continue
        if key in night_cancel:
            raise SystemExit(f'dated notes: {key} still_in_our_data per the notes but the night file cancels it')
        cancel_keys.add(ck)
        new_cancels.append({'number': e['number'], 'day': e['day'], 'railways': rails,
                            'open_record': sorted(ids)[0], 'open_records': sorted(ids), 'superseded_by': None,
                            'reason': f'JR does not run it on {e["jr_date"]} ({e["note_text"]}; {e["tables"]})',
                            'dated': {'category': 'not_running', 'jr_date': e['jr_date'], 'tables': e['tables'],
                                      'note': e['note_text'], 'confirmed': conf, 'limited_express': e['limited_express']},
                            **({'linked_open_records': partners} if partners else {})})
        applied['not_running'].append({'number': e['number'], 'day': e['day'], 'name': e['name'],
                                       'limited_express': e['limited_express'], 'tables': e['tables'],
                                       'railways': rails, 'open_records': sorted(ids), 'confirmed': conf,
                                       'linked_open_records': partners})

    # ================= (c) extra trains
    ex_by_entry = []
    for e in notes['extra']:
        st, key = e['status'], (e['number'], e['day'])
        if st == 'applied':
            ok = key in night_trains or key in night_rep
            skip('extra', e, 'already added by the night-window build', 'ok' if ok else 'NOT FOUND')
            if not ok:
                raise SystemExit(f'dated notes: extra {key} marked applied but not in the night file')
            continue
        if st in ('in_open_data', 'present_minor_diff', 'outside_network'):
            skip('extra', e, {'in_open_data': 'already in our open SaturdayHoliday data with JR\'s times',
                              'present_minor_diff': 'in our open SaturdayHoliday data (times differ slightly; not a '
                                                    'dated change, left as is)',
                              'outside_network': 'no call inside our network'}[st])
            continue
        if st != 'missing':
            raise SystemExit(f'dated notes: unknown extra status {st}')
        calls = merge_calls(e['calls'], sidf, e['day'])
        for r in night_trains.get(key, []):
            common = {(s['sid'], s['dep']) for s in r['stops']} & {(c['sid'], c['dep']) for c in calls if c['sid']}
            if common:
                raise SystemExit(f'dated notes: extra {key} {e["tables"]} overlaps night train {r["train_id"]}')
        conf = confirmed('extra', e)
        recs = emit_extra(e, calls, 'extra', conf, tt, BA, night_ids | {x['train_id'] for x in new_trains})
        new_trains.extend(recs)
        ex_by_entry.append((e, recs))
        applied['extra'].append(summary(e, recs, 'extra train', conf))

    # links between dated extras renumbered en route / split over two table columns
    ex_links = []
    for ea, ra in ex_by_entry:
        for eb, rb in ex_by_entry:
            if ea is eb or ea['day'] != eb['day'] or ea['name'] != eb['name']:
                continue
            a, b = ra[-1], rb[0]
            if a['stops'][-1]['sid'] and a['stops'][-1]['sid'] == b['stops'][0]['sid'] and \
                    0 <= b['stops'][0]['dep'] - a['stops'][-1]['arr'] <= LINK_GAP and not a['next'] and not b['prev']:
                a['next'].append(b['train_id'])
                b['prev'].append(a['train_id'])
                ex_links.append(f'{ea["number"]} -> {eb["number"]} at {b["stops"][0]["name"]} d{ea["day"]} '
                                f'({ea["name"]})')

    # ================= (d) through links at 大崎
    all_trains = out['trains'] + new_trains
    for tl in notes['through_links']:
        if not tl['confirmed'] or len(tl['pair']) != 2 or tl.get('day') != 0:
            skipped.append({'list': 'through_links', 'number': '->'.join(tl['pair']), 'day': tl.get('day'),
                            'reason': 'JR\'s train page shows it as a separate train (a 1/1 case): not linked'})
            continue
        a_no, b_no = tl['pair']
        day = tl['day']
        sid = tl['change_station']
        t_arr = pm(tl['arr_first_number'][0].split()[0]) + 1440 * day
        t_dep = pm(tl['dep_second_number'][0].split()[0]) + 1440 * day
        bs = [r for r in all_trains if r['number'] == b_no and r['stops'][0]['sid'] == sid
              and r['stops'][0]['dep'] == t_dep]
        if len(bs) != 1:
            raise SystemExit(f'dated notes: through link {a_no}->{b_no}: night train not found uniquely ({len(bs)})')
        b = bs[0]
        if b['prev']:
            raise SystemExit(f'dated notes: through link {a_no}->{b_no}: {b["train_id"]} already has prev {b["prev"]}')
        reg = [r for r in tt.by_num.get(a_no, []) if r['railway'] == b['railway']]
        if len(reg) != 1:
            raise SystemExit(f'dated notes: through link {a_no}->{b_no}: regular {a_no} not unique ({len(reg)})')
        reg = reg[0]
        rep = [r for r in out['replacements'] if r['cancel']['number'] == a_no and r['cancel']['day'] == day]
        if rep:                                   # 時変 replacement of the night-window build
            a_first = next(r for r in rep if not r['prev'])
            a = next(r for r in rep if not r['next'])
            chain_from = reg['prev']
            how = f'night-file replacement {a["train_id"]}'
        else:
            a_first = a = None
            chain_from = [reg['id']]
            how = 'copy of the regular record'
        chain = []
        todo = list(chain_from)
        while todo:                               # prev chain on day 0 (same physical train)
            x = todo.pop()
            if x not in tt.recs or any(x == c for c in chain):
                continue
            r = tt.recs[x]
            if (r['number'], day) in night_cancel or (x, day) in copied:
                break
            chain.append(x)
            todo += r['prev']
        for x in chain:                           # nobody else may link into the chain
            for y in tt.recs.values():
                if y['id'] not in chain and (y['number'], day) not in night_cancel and \
                        (x in y['next'] or x in y['prev']):
                    raise SystemExit(f'dated notes: through link {a_no}->{b_no}: {y["id"]} links into {x}')
        try:
            cancels = cancel_of(chain, day)
        except SystemExit as e:
            raise SystemExit(f'dated notes: step (d) through link {a_no}->{b_no} d{day}, chain copy: {e}')
        recs = copy_records(chain, day, 'Dated.T', lambda r: {
            'cancel': cancels[r['number']],
            'dated': {'category': 'through_link_chain', 'jr_date': tl['jr_date'],
                      'note': f'same trainset as {a_no} -> {b_no} (one train at {sid} on JR\'s train page '
                              f'{tl["url"]}); copied so that staying on board works inside the night set',
                      'confirmed': True}})
        if a is None:
            a = next(x for x in recs if x['open_record'] == reg['id'])
        elif recs:
            tail = next(x for x in recs if x['open_record'] == reg['prev'][0])
            tail['next'].append(a_first['train_id'])
            a_first['prev'].append(tail['train_id'])
        if a['stops'][-1]['sid'] != sid or a['stops'][-1]['arr'] != t_arr:
            raise SystemExit(f'dated notes: through link {a_no}->{b_no}: {a["train_id"]} does not end at {sid} '
                             f'{hm(t_arr)} ({a["stops"][-1]})')
        a['next'].append(b['train_id'])
        b['prev'].append(a['train_id'])
        new_reps.extend(recs)
        applied['through_links'].append({'pair': [a_no, b_no], 'day': day, 'at': sid,
                                         'arr': hm(t_arr), 'dep': hm(t_dep), 'first': a['train_id'],
                                         'first_is': how, 'second': b['train_id'],
                                         'chain_copied': len(recs),
                                         'chain_span': (f'{recs[0]["number"]} {hm(recs[0]["stops"][0]["dep"])} .. '
                                                        f'{recs[-1]["number"]}') if recs else ''})

    # ================= (e) JR's arrival minutes for the dated time-change copies (2026-12-10, second round)
    # The line tables print only 発 at most stations, so (a) kept the open data's dwell (arr = dep - 1 at many
    # stations).  JR's train page of the variant that runs on the day prints 着 and 発 at every station: where it
    # prints 着, the copy takes that minute (first stop of a record keeps arr = dep).  JR's 発 must equal ours.
    import jr_pages as J
    import boundary_links as BL
    jr_sid = BA.sid_mapper(con)
    pages = J.train_pages()
    columns = BL.column_instances(pages, jr_sid)          # (2026-12-17, second round) the number's own column only
    jr_arrivals = []
    for rec in new_reps:
        dd = rec['dated']
        if not dd['category'].startswith('time_change'):
            continue
        day = 0 if dd['jr_date'] == '2026-12-31' else 1
        off = 1440 * day
        cand = [p for p in columns if p['numbers'][0] == rec['number'] and p['date'] == dd['jr_date']]
        if len(cand) > 1:       # (2026-12-17) another train of the same number (339M 上野－勝田 / 大月－甲府): keep the
            s0 = rec['stops'][0]  # columns with a row at the record's first stop whose 発 is its first departure
            cand = [p for p in cand if any(sid == s0['sid'] and d is not None and d == s0['dep']
                                           for sid, n, a, d in p['rows'])]
        if len(cand) != 1:
            jr_arrivals.append({'record': rec['train_id'], 'page': None,
                                'note': f'{len(cand)} cached train page columns of the number run on {dd["jr_date"]}: '
                                        'arrivals unchanged'})
            continue
        pg = cand[0]
        rows = pg['rows']
        changed, unmatched, plan, differs = [], [], [], []
        S = rec['stops']
        for k, s in enumerate(S):
            hit = [i for i, r in enumerate(rows) if r[0] and r[0] == s['sid'] and
                   min(abs(t - s['dep']) for t in (r[2], r[3]) if t is not None) <= 5]
            if len(hit) != 1:
                unmatched.append(s['name'])
                continue
            _, nm, ja, jd = rows[hit[0]]
            if jd is not None and k < len(S) - 1 and jd != s['dep']:
                # the column of the number leaves a stop at another minute than our record: the page does not
                # describe this record -> left unchanged, listed (before 2026-12-17 the merged page rows gave the
                # other portion's 東京 departure for 成田エクスプレス 2230M / 2234M)
                differs.append(f'{nm} JR 発 {hm(jd - off)} ours {hm(s["dep"] - off)}')
                continue
            if ja is None or k == 0 or ja == s['arr']:
                continue
            if ja > s['dep'] and k < len(S) - 1:
                raise SystemExit(f'dated notes: {rec["train_id"]} {nm}: JR 着 {hm(ja - off)} after our 発')
            plan.append((k, ja, f'{nm} {hm(s["arr"] - off)}->{hm(ja - off)}'))
        if differs:
            jr_arrivals.append({'record': rec['train_id'], 'page': None, 'file': pg['file'], 'column': pg['column'],
                                'note': f'not applied: departures differ from {pg["url"]} column {pg["column"]} '
                                        f'({differs})'})
            continue
        for k, ja, txt in plan:
            changed.append(txt)
            S[k]['arr'] = ja
            if k == len(S) - 1:
                S[k]['dep'] = ja
        flat = [v for s in S for v in (s['arr'], s['dep'])]
        if any(b < a for a, b in zip(flat, flat[1:])):
            raise SystemExit(f'dated notes: {rec["train_id"]} non-monotone after JR arrivals')
        dd['jr_arrivals_from'] = pg['url']
        jr_arrivals.append({'record': rec['train_id'], 'page': pg['url'], 'file': pg['file'], 'column': pg['column'],
                            'page_numbers': pg['page_numbers'], 'arrivals_changed': changed,
                            'stops_not_on_page': unmatched})

    # ================= (f) base-minute corrections of trains without a dated note (2026-12-10, second round)
    # Our open-data minutes of these trains are later (departures) / earlier (arrivals) than JR's December
    # 土曜・休日 line tables, which apply to 12/31 and 1/1 (休日ダイヤ, see the calendar note): the whole physical
    # train is copied with JR's minutes into 'replacements' (ids Corr.R.<railway>.<number>.d<day>, field
    # 'base_correction', no 'dated' field: NOT a dated time change and not counted as one), cancel as in (a).
    # Times: 着 and 発 where JR prints both; a station with only 発 gets arr = dep (the night-window rule).
    corr_reps, corr_info = [], []
    for num, tbls in BASE_CORRECTIONS:
        calls, srcs = {}, []
        for t in tbls:
            pg = J.line_page(t)
            if pg is None:
                raise SystemExit(f'base correction {num}: line table {t} not cached')
            cols = [c for c in pg['columns'] if c['no'] == num and J.all_days(c['note'])]
            if len(cols) != 1:
                raise SystemExit(f'base correction {num}: {len(cols)} all-day columns in {t}')
            srcs.append({'table': t, 'col': cols[0]['col'], 'title': pg['title'], 'url': pg['url'], 'file': pg['file']})
            for x in cols[0]['calls']:
                m = pm(x['hhmm'][:2] + ':' + x['hhmm'][2:])
                m = m + 1440 if m < DAY_START else m
                sid = jr_sid(x['station'])
                slot = calls.setdefault(sid or x['station'], {'name': x['station'], 'sid': sid, 'arr': None, 'dep': None})
                f = 'arr' if x['ad'] == '着' else 'dep'
                if slot[f] is not None and slot[f] != m:
                    raise SystemExit(f'base correction {num}: {x["station"]} {x["ad"]} {hm(slot[f])} vs {hm(m)} in {t}')
                slot[f] = m
        ids = sorted(r['id'] for r in tt.by_num.get(num, []) if all(s[0] in calls for s in r['stops']))
        if not ids or closure(ids) != set(ids):
            raise SystemExit(f'base correction {num}: records {ids} are not one closed physical train ({closure(ids)})')
        for y in tt.recs.values():
            if y['id'] not in ids and any(x in y['next'] or x in y['prev'] for x in ids):
                raise SystemExit(f'base correction {num}: {y["id"]} links into {ids}')
        not_ours = sorted(c['name'] for c in calls.values()
                          if c['sid'] in served and not any(s[0] == c['sid'] for i in ids for s in tt.recs[i]['stops']))
        if not_ours:
            raise SystemExit(f'base correction {num}: JR calls at served stations missing from our records: {not_ours}')
        for day in (0, 1):
            off = 1440 * day
            if (num, day) in night_cancel or any((i, day) in copied for i in ids) or \
                    any(c['number'] == num and c['day'] == day for c in new_cancels):
                raise SystemExit(f'base correction {num} d{day}: already handled by the night file / dated notes')
            stops, changed = {}, []
            for rid in ids:
                S = []
                for k, (sid, oa, od) in enumerate(tt.recs[rid]['stops']):
                    c = calls[sid]
                    ja = c['arr'] if c['arr'] is not None else c['dep']
                    jd = c['dep'] if c['dep'] is not None else c['arr']
                    if abs(ja - oa) > 15 or abs(jd - od) > 15:
                        raise SystemExit(f'base correction {num}: {sid} ours {hm(oa)}/{hm(od)} JR {hm(ja)}/{hm(jd)}')
                    if k == 0:
                        ja = jd
                    if k == len(tt.recs[rid]['stops']) - 1:
                        jd = ja
                    if (ja, jd) != (oa, od):
                        changed.append(f'{sid} {hm(oa)}/{hm(od)}->{hm(ja)}/{hm(jd)}')
                    S.append({'sid': sid, 'name': sid, 'arr': ja + off, 'dep': jd + off})
                flat = [v for s in S for v in (s['arr'], s['dep'])]
                if any(b < a for a, b in zip(flat, flat[1:])):
                    raise SystemExit(f'base correction {num}: {rid} non-monotone with JR minutes')
                stops[rid] = S
            cancels = cancel_of(ids, day)
            jr_date = '2026-12-31' if day == 0 else '2027-01-01'
            recs = copy_records(ids, day, 'Corr.R', lambda r: {
                'cancel': cancels[r['number']],
                'base_correction': {'reason': 'base_correction', 'jr_date': jr_date,
                                    'note': 'open-data minutes differ from JR\'s December 土曜・休日 line table '
                                            '(休日ダイヤ on 12/31 and 1/1); JR\'s minutes applied',
                                    'sources': [f'{s["table"]}/{s["col"]}' for s in srcs]}}, stop_times=stops)
            corr_reps.extend(recs)
            corr_info.append({'number': num, 'day': day, 'records': [r['train_id'] for r in recs],
                              'open_records': ids, 'sources': srcs, 'calls_changed': changed,
                              'cancels': list(cancels.values())})
    corr_equal = []
    for num, tbls in BASE_CHECKED_EQUAL:                  # listed as optimistic by the comparison; JR agrees
        for t in tbls:
            pg = J.line_page(t)
            for c in (c for c in pg['columns'] if c['no'] == num and J.all_days(c['note'])):
                cs = [(jr_sid(x['station']), pm(x['hhmm'][:2] + ':' + x['hhmm'][2:])) for x in c['calls']]
                for r in tt.by_num.get(num, []):
                    mine = [(s, d) for s, a, d in r['stops']]
                    if mine == cs:
                        corr_equal.append({'number': num, 'record': r['id'], 'source': f'{t}/{c["col"]}',
                                           'url': pg['url'], 'result': 'equal: no correction'})
        if not any(x['number'] == num for x in corr_equal):
            raise SystemExit(f'base correction check {num}: no column of {tbls} equals our record')

    # ================= (f2) base corrections from JR's train page of the day (2026-12-17, fourth round)
    def handled(num, ids, day):
        nums = {tt.recs[i]['number'] for i in ids}
        return (any((n, day) in night_cancel for n in nums) or any((i, day) in copied for i in ids)
                or any(c['number'] in nums and c['day'] == day for c in new_cancels))
    n_line_corr = len(corr_info)
    pc_reps, pc_info = page_correction_step(tt, PAGE_CORRECTIONS, columns, jr_sid, served, J.line_page, closure,
                                            cancel_of, copy_records, copied, handled)
    corr_reps.extend(pc_reps)
    corr_info.extend(pc_info)

    # ================= (f3) trains JR's own train page does not run on the day (2026-12-17, fourth round)
    pcal_cancels, pcal_info = page_calendar_step(
        tt, out['trains'] + out['replacements'] + new_trains + new_reps + corr_reps,
        out['cancellations'] + new_cancels + [r['cancel'] for r in out['replacements'] + new_reps + corr_reps],
        pages, jr_sid, closure, check_unique, copied, out['cancellations'] + new_cancels, P)

    # ================= (g) through running across the regular / night-file boundary (2026-12-17; src/boundary_links.py)
    # A train JR runs through from a night-file record into a regular record (1/1 Official.R.403G.d1 -> 503G at 大崎
    # 05:32 / 05:33) or the reverse (12/31 2212G -> Official.R.2312G.d0 at 大崎 23:48 / 23:49) was cut there: links
    # work only inside one record set.  Every pair that JR's train page of that day shows as one run (boundary_links
    # rule, times checked against the whole page) is linked after copying the regular side and its whole chain away
    # from the junction (next chain when the regular record is second, prev chain when it is first) into the night
    # file as Dated.T copies with that day's cancels, times unchanged.  Repeated until the audit finds no further
    # link; the pairs left unlinked (separate per JR's page / undecided / page times differ) are recorded.
    import boundary_links as BL
    bl_reps, bl_added, bl_rounds, not_linked = boundary_step(
        tt, out['trains'] + out['replacements'] + new_trains + new_reps + corr_reps,
        out['cancellations'] + new_cancels + pcal_cancels +
        [r['cancel'] for r in out['replacements'] + new_reps + corr_reps],
        pages, jr_sid, closure, cancel_of, copy_records, copied)

    # ================= merge and check
    new_reps_all = new_reps + corr_reps + bl_reps
    final_cancel = night_cancel | {(c['number'], c['day']) for c in new_cancels + pcal_cancels} | \
        {(r['cancel']['number'], r['cancel']['day']) for r in new_reps_all}
    for x in applied['not_running']:
        x['linked_open_records_not_cancelled'] = [p for p in x['linked_open_records']
                                                  if (tt.recs[p]['number'], x['day']) not in final_cancel]
    out['replacements'] += new_reps + corr_reps + bl_reps
    out['trains'] += new_trains
    out['cancellations'] += new_cancels + pcal_cancels
    ids = [r['train_id'] for r in out['trains'] + out['replacements']]
    dup = [k for k, v in Counter(ids).items() if v > 1]
    if dup:
        raise SystemExit(f'dated notes: duplicate train ids {dup[:5]}')
    byid = {r['train_id']: r for r in out['trains'] + out['replacements']}
    for r in byid.values():
        for n in r['next']:
            x = byid.get(n)
            if x is None or x['stops'][0]['sid'] != r['stops'][-1]['sid'] or x['stops'][0]['dep'] < r['stops'][-1]['arr']:
                raise SystemExit(f'dated notes: bad link {r["train_id"]} -> {n}')
            if r['train_id'] not in x['prev']:
                raise SystemExit(f'dated notes: link {r["train_id"]} -> {n} not mirrored')
    cnt = {
        'dated_time_change_entries_applied': len(applied['time_changes']),
        'dated_replacement_records': sum(1 for r in new_reps if r['dated']['category'] != 'through_link_chain'),
        'dated_through_link_chain_records': sum(1 for r in new_reps if r['dated']['category'] == 'through_link_chain'),
        'dated_cancellations': len(new_cancels),
        'dated_extra_trains': len(applied['extra']) + sum(1 for x in applied['time_changes'] if x.get('how', '').startswith('added')),
        'dated_extra_records': len(new_trains),
        'dated_extra_ltdexp_trains': sum(1 for x in applied['extra'] if x['limited_express']),
        'dated_through_links': len(applied['through_links']),
        'dated_entries_skipped': len(skipped),
        'dated_unconfirmed_applied': sum(1 for k in ('time_changes', 'not_running', 'extra')
                                         for x in applied[k] if not x['confirmed']),
    }
    out['counts'].update(cnt)
    out['counts'].update({'base_correction_trains': len(BASE_CORRECTIONS) + len(PAGE_CORRECTIONS),
                          'base_correction_trains_from_line_tables': len(BASE_CORRECTIONS),
                          'base_correction_trains_from_train_pages': len(PAGE_CORRECTIONS),
                          'base_correction_records': len(corr_reps),
                          'base_correction_records_from_train_pages': len(pc_reps),
                          'page_calendar_cancellations': len(pcal_cancels)})
    out['page_calendar_cancellations'] = {
        'rule': ' '.join(page_calendar_step.__doc__.split()),
        'source': 'JR train pages train/NNN/NNNNNN.html cached in data/raw/jreast_day (urls.tsv), read by src/jr_pages.py; '
                  'applied by src/build_dated_notes.py step (f3); the entries are in cancellations (field page_calendar)',
        'train_pages_read': len(pages), **pcal_info,
        'cancelled': [{k: c[k] for k in ('number', 'day', 'railways', 'open_records', 'reason')} for c in pcal_cancels]}
    out['counts'].update({'boundary_links_added': len(bl_added), 'boundary_link_chain_records': len(bl_reps),
                          'boundary_pairs_not_linked': dict(sorted(Counter(c['outcome'] for c in not_linked).items()))})
    out['boundary_links'] = {
        'rule': ' '.join(BL.__doc__.split()),
        'source': 'JR train pages train/NNN/NNNNNN.html cached in data/raw/jreast_day (urls.tsv), read by src/jr_pages.py; '
                  'decided by src/boundary_links.py, applied by src/build_dated_notes.py step (g)',
        'train_pages_read': len(pages), 'links_per_round': bl_rounds,
        'added': bl_added, 'not_linked': not_linked}
    if bl_added:
        out['note'] += (f' Since 2026-12-17 also {len(bl_added)} through links across the regular / night-file '
                        'boundary that JR\'s train pages show as one run (' +
                        ', '.join(f'{x["numbers"][0]}->{x["numbers"][1]} at {x["at"]} d{x["day"]}' for x in bl_added) +
                        f'; {len(bl_reps)} regular records copied; see boundary_links).')
    out['base_corrections'] = {
        'cause': '2026-12-10, second round: open-data minutes optimistic against JR\'s December 土曜・休日 '
                 'line tables; every minute read from the cached official '
                 'pages (data/raw/jreast_day, urls.tsv) by src/jr_pages.py',
        'applied': corr_info, 'checked_equal': corr_equal,
        'train_page_corrections': PAGE_CORRECTIONS and
        f'since 2026-12-17 (fourth round) also {len(PAGE_CORRECTIONS)} trains from JR\'s train page of the day '
        f'(applied entries {n_line_corr + 1}..{len(corr_info)}, "from": "train page"; step (f2))',
        'dated_copies_jr_arrivals': jr_arrivals}
    out['note'] += (' Since 2026-12-10 also JR\'s date-specific notes for the whole of 12/31 and 1/1 '
                    '(data/raw/jreast_day/dated_notes.json via src/build_dated_notes.py; records with a "dated" field, '
                    'see dated_notes).  Calendar: JR East runs the 休日ダイヤ (土曜・休日 timetable) from 12/30 to 1/3 '
                    '(「12 月 30 日（水）から 1 月 3 日（日）までは休日ダイヤで運転します」, press release 2026-10-22; '
                    'train pages 1007G/1107G and 1033G/1133G), so both days use the SaturdayHoliday timetable.')
    out['dated_notes'] = {
        'source': os.path.relpath(path, ROOT), 'source_built_by': notes.get('source'),
        'verification': notes.get('verification', {}).get('by'),
        'calendar_statement': notes['calendar_statement']['statement'],
        'time_convention': 'night file: absolute minutes since 2026-12-31 00:00 = 1440 * day + HH:MM of dated_notes.json',
        'counts': cnt, 'extra_links': ex_links, 'applied': applied, 'skipped': skipped}
    P(f'\n== dated notes (whole day, {os.path.relpath(path, ROOT)})')
    P(f'  {cnt}')
    for x in applied['time_changes']:
        P(f"  time change {x['number']} d{x['day']} {x['how']}: {', '.join(x['records'])}"
          + ('' if x['confirmed'] else ' [unconfirmed]')
          + (f"; inserted {x['calls_inserted']}" if x.get('calls_inserted') else '')
          + (f"; dropped (not served) {x['calls_dropped_not_served']}" if x.get('calls_dropped_not_served') else ''))
    for x in applied['not_running']:
        P(f"  not running {x['number']} d{x['day']} {x['railways']}" + ('' if x['confirmed'] else ' [unconfirmed]')
          + (f"; linked records NOT cancelled: {x['linked_open_records_not_cancelled']}"
             if x['linked_open_records_not_cancelled'] else ''))
    for x in applied['extra']:
        P(f"  extra {x['number']} d{x['day']} {x['name']} {x['first']} -> {x['last']} "
          f"({'→'.join(r.split('.')[-1] for r in x['railways'])})" + ('' if x['confirmed'] else ' [unconfirmed]'))
    P(f'  links between dated extras: {ex_links or "none"}')
    for x in applied['through_links']:
        P(f"  through link {x['pair'][0]} -> {x['pair'][1]} at {x['at']} {x['arr']}/{x['dep']}: {x['first']} -> "
          f"{x['second']} ({x['first_is']}; {x['chain_copied']} earlier records of the trainset copied)")
    P(f"  skipped: {dict(Counter((s['list'], s['reason'][:40]) for s in skipped))}")
    for x in jr_arrivals:
        P(f"  JR arrivals {x['record']}: " + (f"{x['arrivals_changed']}" + (f" (stops not on the page: {x['stops_not_on_page']})"
                                                                          if x['stops_not_on_page'] else '')
                                              if x['page'] else x['note']))
    for x in corr_info:
        P(f"  base correction {x['number']} d{x['day']} "
          f"{[s['table'] + '/' + str(s['col']) if 'table' in s else s['page'] for s in x['sources']]}: "
          f"{x['records']}; {len(x['calls_changed'])} calls changed: {x['calls_changed']}"
          + (f"; stops dropped: {x['stops_dropped']}" if x.get('stops_dropped') else ''))
    for x in corr_equal:
        P(f"  base check {x['number']} {x['record']} = {x['source']}: {x['result']}")
    P(f"  boundary links (rounds {bl_rounds}): {len(bl_added)} added, {len(bl_reps)} regular records copied; "
      f"not linked: {out['counts']['boundary_pairs_not_linked']}")
    for x in bl_added:
        P(f"  boundary link {x['first']} -> {x['second']} at {x['at']} {x['arr']}/{x['dep']} ({x['file']}; "
          f"{x['records_copied']} records, {x['chain_span']})")
    return out


def emit_extra(e, calls, category, conf, tt, BA, taken):
    day = e['day']
    tr = {'no': e['number'], 'name': e['name'], 'stops': [{k: c[k] for k in ('name', 'sid', 'arr', 'dep')} for c in calls],
          'tbls': [t.split('/')[0] for t in e['tables']], 'dest_note': e.get('dest') or calls[-1]['name'],
          'notes': [e['note_text']], 'cols': e['tables']}
    base = f'Dated.X.{e["number"]}.d{day}'
    k = 1
    while base in taken or f'{base}.1' in taken:
        k += 1
        base = f'Dated.X.{e["number"]}.d{day}.v{k}'
    recs = BA.emit_records(tr, tt, base, e.get('direction') or '', {})
    typ = LTD if e['limited_express'] else BA.train_type(e['name'])
    for r in recs:
        r['type'] = typ
        r['dated'] = {'category': category, 'jr_date': e['jr_date'], 'tables': e['tables'], 'note': e['note_text'],
                      'confirmed': conf}
    return recs


def summary(e, recs, how, conf):
    S = [s for r in recs for s in r['stops']]
    return {'number': e['number'], 'day': e['day'], 'name': e['name'], 'limited_express': e['limited_express'],
            'tables': e['tables'], 'how': how, 'confirmed': conf, 'records': [r['train_id'] for r in recs],
            'railways': [r['railway'] for r in recs],
            'first': f"{S[0]['name']} {hm(S[0]['dep'] - 1440 * e['day'])}",
            'last': f"{S[-1]['name']} {hm(S[-1]['arr'] - 1440 * e['day'])}"}
