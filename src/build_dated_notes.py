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
      Dated.R copies (out['base_corrections']['dated_copies_jr_arrivals']).
  (f) (2026-12-10, second round) BASE_CORRECTIONS: trains without a dated note whose open-data minutes are optimistic
      against JR's December 土曜・休日 line tables get JR's minutes on 12/31 and 1/1 as 'replacements' with ids
      Corr.R.<railway>.<number>.d<day> and a 'base_correction' field (not 'dated'; not counted as dated changes).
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
the open data; nothing else in the night file changed).  NOTE for consumers: the copied records replace open-data records of the same number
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

    def closure(ids, same_number=None):
        seen, todo = set(), list(ids)
        while todo:
            x = todo.pop()
            if x in seen or x not in tt.recs:
                continue
            r = tt.recs[x]
            if same_number is not None and r['number'] != same_number:
                continue
            seen.add(x)
            todo += r['next'] + r['prev']
        return seen

    def check_unique(number, rails, recs):
        allr = {r['id'] for r in tt.by_num.get(number, []) if r['railway'] in rails}
        if allr != set(recs):
            raise SystemExit(f'dated notes: cancel {number} on {sorted(rails)} would hit {sorted(allr - set(recs))} too')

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

    def copy_records(ids, day, prefix, extra_fields, stop_times=None):
        """copy open-data records (service day `day`) into night records; links kept inside the set"""
        off = 1440 * day
        recs = []
        for rid in sorted(ids, key=lambda x: (tt.recs[x]['stops'][0][2], x)):
            r = tt.recs[rid]
            num = r['number']
            nid = f'{prefix}.{rid.split(".")[1]}.{num}.d{day}'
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
        cancels = cancel_of(chain, day)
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
    jr_sid = BA.sid_mapper(con)
    pages = J.train_pages()
    jr_arrivals = []
    for rec in new_reps:
        dd = rec['dated']
        if not dd['category'].startswith('time_change'):
            continue
        day = 0 if dd['jr_date'] == '2026-12-31' else 1
        off = 1440 * day
        cand = [p for p in pages if rec['number'] in p['numbers'] and p['run_days'].get(dd['jr_date']) is True]
        if len(cand) != 1:
            jr_arrivals.append({'record': rec['train_id'], 'page': None,
                                'note': f'{len(cand)} cached train pages run on {dd["jr_date"]}: arrivals unchanged'})
            continue
        pg = cand[0]
        rows, prev = [], None
        for name, a, d in pg['stops']:
            ma, md = pm(a), pm(d)
            if prev is not None:
                ma = ma + 1440 if ma is not None and ma < prev - 600 else ma
                md = md + 1440 if md is not None and md < prev - 600 else md
            prev = md if md is not None else ma
            rows.append((jr_sid(name), name, None if ma is None else ma + off, None if md is None else md + off))
        changed, unmatched, plan, differs = [], [], [], []
        S = rec['stops']
        for k, s in enumerate(S):
            hit = [r for r in rows if r[0] and r[0] == s['sid'] and
                   min(abs(t - s['dep']) for t in (r[2], r[3]) if t is not None) <= 5]
            if len(hit) != 1:
                unmatched.append(s['name'])
                continue
            _, nm, ja, jd = hit[0]
            if jd is not None and k < len(S) - 1 and jd != s['dep']:
                # a page of two coupled numbers (成田エクスプレス 2030M / 2230M) prints one 東京 departure, that of
                # the other portion: the page does not describe this record -> left unchanged, listed
                differs.append(f'{nm} JR 発 {hm(jd - off)} ours {hm(s["dep"] - off)}')
                continue
            if ja is None or k == 0 or ja == s['arr']:
                continue
            if ja > s['dep'] and k < len(S) - 1:
                raise SystemExit(f'dated notes: {rec["train_id"]} {nm}: JR 着 {hm(ja - off)} after our 発')
            plan.append((k, ja, f'{nm} {hm(s["arr"] - off)}->{hm(ja - off)}'))
        if differs:
            jr_arrivals.append({'record': rec['train_id'], 'page': None, 'file': pg['file'],
                                'note': f'not applied: departures differ from {pg["url"]} ({differs})'})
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
        jr_arrivals.append({'record': rec['train_id'], 'page': pg['url'], 'file': pg['file'],
                            'arrivals_changed': changed, 'stops_not_on_page': unmatched})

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

    # ================= merge and check
    new_reps_all = new_reps + corr_reps
    final_cancel = night_cancel | {(c['number'], c['day']) for c in new_cancels} | \
        {(r['cancel']['number'], r['cancel']['day']) for r in new_reps_all}
    for x in applied['not_running']:
        x['linked_open_records_not_cancelled'] = [p for p in x['linked_open_records']
                                                  if (tt.recs[p]['number'], x['day']) not in final_cancel]
    out['replacements'] += new_reps + corr_reps
    out['trains'] += new_trains
    out['cancellations'] += new_cancels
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
    out['counts'].update({'base_correction_trains': len(BASE_CORRECTIONS),
                          'base_correction_records': len(corr_reps)})
    out['base_corrections'] = {
        'cause': '2026-12-10, second round: open-data minutes optimistic against JR\'s December 土曜・休日 '
                 'line tables; every minute read from the cached official '
                 'pages (data/raw/jreast_day, urls.tsv) by src/jr_pages.py',
        'applied': corr_info, 'checked_equal': corr_equal,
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
        P(f"  base correction {x['number']} d{x['day']} {[s['table'] + '/' + str(s['col']) for s in x['sources']]}: "
          f"{x['records']}; {len(x['calls_changed'])} calls changed: {x['calls_changed']}")
    for x in corr_equal:
        P(f"  base check {x['number']} {x['record']} = {x['source']}: {x['result']}")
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
