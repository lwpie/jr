#!/usr/bin/env python3
"""JR's published arrival (着) minutes for the records of the night file (2026-12-17).

Used by src/build_allnight_official.py as its last step (after every record and every through link exists; disable
with --no-jr-arrivals).  Not a stand-alone step.

Why: the line tables and the open data print no separate 着 at most intermediate stops, so the model takes the
departure (or the open data's minute) as the arrival.  Where JR's train page of the record's own day DOES print an
earlier 着, the night file takes it (decision of 2026-12-17).  Open-data records are not changed (they are only
compared elsewhere), and so are not the Dated.T copies of open-data records (made for through links, steps (d) / (g)
of src/build_dated_notes.py): a copy keeps the times of the open record it mirrors.

Page for a record (data/raw/jreast_day, urls.tsv; read by src/jr_pages.py; one instance per page, run date
12/31 / 1/1 that its calendar marks 'ok' and COLUMN of the page (since 2026-12-17, second round: one column per train
number; only the times printed in the record's own column are used, never those of another train on the same page,
src/boundary_links.column_instances), times on the absolute axis of that date: JR prints 12/31 trains past midnight as
24:xx-27:xx and then 04:xx, 1/1 trains as 00:xx-; a time more than 10 h below the previous one on the page gets
+24 h).  The record's own day is the date whose axis puts the page's times on the record's absolute minutes.  A page
instance matches when
  * the column's number is the record's number;
  * the record's stops are found on the page in order (by sid, by name where the sid is null), the first stop at a
    row whose 発 equals the record's first departure;
  * every 発 the page prints at a stop of the record equals the record's departure there, and the page prints a 発
    at every stop of the record but the last.  Exception (record boundary): at the record's LAST stop the page's 発 is
    the departure of the continuing record (or of the train beyond our data) and is not compared.
Stops of the column between two matched stops that the record does not have are listed (page_stops_not_in_record).
(Reading the column of the number replaces the earlier rule for pages of two coupled portions: 2215M 東京 prints
10:00着 in the 2215M column; 09:56 is 2015M's.)  Several matching instances (a 山手線 loop is on the page of the loop before it and on its own page): used if no two of them
print different 着 at a stop k >= 1, each 着 taken from the instance that prints it (the row names its page); else the
record is listed as ambiguous.
Rows, for each stop k >= 1 of a matched record where the page prints 着 ja:
  applied     prev dep (stop k-1) <= ja < our arr: arr := ja (departures are never changed);
  skipped     the same, but at a station outside allnight_stations the move [JR 着, our arr) overlaps the
              overnight span GUARD_SPAN = 24:30-29:00 (the union of every window W the project computes: default
              25:15-28:15, src/run_chain.py W_VARIANTS 24:30-29:00 / 25:00-28:30 / 25:30-28:00, the 28:10 what-if of
              src/plans_profiles.py): there the earlier arrival could start a forbidden wait (a wait intersects W iff
              arr < w_end and dep > w_start) or change the threshold tau of a night-extra station such as 拝島
              (src/schedule.py: allowed iff dep <= w_start or arr >= tau, w_start < tau < w_end).  Such a row stops
              the build unless it is listed in EDGE_SKIP (then recorded as skipped); EDGE_SKIP is empty (none on
              2026-12-17);
  report only ja > our arr (JR's 着 later than ours) or ja < prev dep; the first stop (k = 0: no previous
              departure; boarding only) with an earlier 着; and every row of a Dated.T copy.
Consistency: the first stop of a record linked by prev to a night record ending there takes the new arrival of that
record's last stop when the two arrivals were equal before (records split from one JR train describe the shared stop
twice); afterwards the build stops if two linked ends, or two records of the same number at the same station and
departure, had equal arrivals before and differ now, or if a Dated.T copy changed.
Records without a matching page are listed with the reason.  Output: out['jr_arrivals'] (rule, pages read, window
ends, applied / propagated / skipped / report-only rows with page URL and cached file, matched records, records
without a page, counts) and out['counts']['jr_arrivals_*'].
"""
from collections import Counter, defaultdict

import boundary_links as BL

GUARD_SPAN = (1470, 1740)    # 24:30-29:00: union of all windows (default 25:15-28:15, src/run_chain.py W_VARIANTS,
#                              src/plans_profiles.py WHATIF_W_END 28:10) and so of every threshold tau inside them
WINDOW_ENDS = (1680, 1690, 1695, 1710, 1740)  # 28:00, 28:10, 28:15 (default), 28:30, 29:00: reported per row
EDGE_SKIP = {}                               # (record id, stop index) -> note; rows in GUARD_SPAN, not applied
hm = BL.hm


def _key(s):
    return s['sid'] if s.get('sid') else ('name', s.get('name'))


def _row_key(row):
    return row[0] if row[0] else ('name', row[1])


def align(rec, inst):
    """-> (list of page rows per record stop, rows skipped between them) or (None, reason)"""
    S, rows = rec['stops'], inst['rows']
    best = None
    for i, row in enumerate(rows):
        if _row_key(row) != _key(S[0]) or row[3] != S[0]['dep']:
            continue
        got, extra, gaps, j, why = [row], [], [0], i, None
        for k in range(1, len(S)):
            nxt = next((m for m in range(j + 1, len(rows)) if _row_key(rows[m]) == _key(S[k])), None)
            if nxt is None:
                why = f'stop {S[k]["name"] or S[k]["sid"]} not on the page after row {j}'
                break
            extra += [rows[m] for m in range(j + 1, nxt)]
            gaps.append(nxt - j - 1)
            j = nxt
            r = rows[j]
            if k < len(S) - 1:
                if r[3] is None:
                    why = f'page prints no 発 at {r[1]} where the record departs {hm(S[k]["dep"])}'
                    break
                if r[3] != S[k]['dep']:
                    why = f'{r[1]} 発 JR {hm(r[3])} ours {hm(S[k]["dep"])}'
                    break
            got.append(r)
        if why is None:
            return got, (extra, gaps)
        best = best or why
    return None, best or 'first stop / first departure not on the page'


def missing_stops(out, pages, sidf, st_rails, P=print):
    """(2026-12-17, fourth round; run by src/build_allnight_official.py just before apply(), with it) stops that the
    record's own page column prints inside the record and the record lacks.  Every night record is matched to the
    columns of its number on the cached train pages of its own day exactly as in apply() (align).  A row of a matching
    column between two matched stops, at a station of our network (a sid) where the column prints a time, is a missing
    stop: it is inserted there with JR's 着 / 発 (a row printing one time: arr = dep).  If the record's railway does
    not serve that station (tt_station_map), the record takes the one railway that serves all of its stops (e.g. a
    record on JR-East.SaikyoKawagoe gaining 浦和 -> JR-East.ShonanShinjuku).  The build stops when a missing stop
    cannot be placed: times out of order with the neighbouring stops, several matching columns that print different
    rows, no railway or several railways serving all stops, or a Dated.T copy (it mirrors an open-data record and is
    never changed).  Rows of stations outside our network are only listed.  -> out['missing_stops'] (rule, added
    rows with page URL, column, cached file, railway before / after; rows outside our network), counts
    missing_stops_added / missing_stops_records."""
    recs = sorted(out['trains'] + out['replacements'], key=lambda r: r['train_id'])
    inst = BL.column_instances(pages, sidf)
    by_num = defaultdict(list)
    for p in inst:
        by_num[p['numbers'][0]].append(p)
    added, outside = [], []
    for r in recs:
        found = []
        for p in by_num.get(r['number'], ()):
            got, extra = align(r, p)
            if got is None:
                continue
            rows, gaps = extra
            miss, pos = [], 0
            for k, g in enumerate(gaps):
                for x in rows[pos:pos + g]:
                    if x[2] is None and x[3] is None:
                        continue
                    if x[0]:
                        miss.append((k, x))
                    else:
                        outside.append({'record': r['train_id'], 'name': x[1], 'arr': hm(x[2]), 'dep': hm(x[3]),
                                        'page': p['url'], 'column': p['column'], 'run_date': p['date']})
                pos += g
            found.append((p, miss))
        if not found or not any(m for _, m in found):
            continue
        if len({tuple(m) for _, m in found}) > 1:
            raise SystemExit(f'missing stops: {r["train_id"]}: matching page columns print different rows '
                             f'{[(p["url"], p["column"], p["date"], m) for p, m in found]}')
        if r['train_id'].startswith('Dated.T.'):
            raise SystemExit(f'missing stops: {r["train_id"]} (a Dated.T copy of an open-data record) lacks '
                             f'{[x[1] for _, x in found[0][1]]} printed by {found[0][0]["url"]}')
        p, miss = found[0]
        rail0 = r['railway']
        for k, x in sorted(miss, key=lambda t: -t[0]):        # from the end: indices stay valid
            sid, nm, ja, jd = x
            a, d = (ja if ja is not None else jd), (jd if jd is not None else ja)
            S = r['stops']
            if not (S[k - 1]['dep'] <= a <= d <= S[k]['arr']):
                raise SystemExit(f'missing stops: {r["train_id"]}: cannot place {nm} {hm(a)}/{hm(d)} between '
                                 f'{S[k - 1]["sid"]} {hm(S[k - 1]["dep"])} and {S[k]["sid"]} {hm(S[k]["arr"])} '
                                 f'({p["url"]})')
            S.insert(k, {'sid': sid, 'name': nm, 'arr': a, 'dep': d})
            added.append({'record': r['train_id'], 'number': r['number'], 'seq': k, 'sid': sid, 'name': nm,
                          'arr': hm(a), 'dep': hm(d), 'between': [S[k - 1]['sid'], S[k + 1]['sid']],
                          'page': p['url'], 'file': p['file'], 'column': p['column'], 'run_date': p['date'],
                          'page_numbers': p['page_numbers']})
        need = [s['sid'] for s in r['stops'] if s.get('sid')]
        if any(rail0 not in st_rails.get(x, ()) for x in need):
            cand = sorted(set.intersection(*(set(st_rails.get(x, ())) for x in need)))
            if len(cand) != 1:
                raise SystemExit(f'missing stops: {r["train_id"]}: railway {rail0} does not serve all stops after '
                                 f'adding {[x[1] for _, x in miss]}, and {len(cand)} railways do ({cand})')
            r['railway'] = cand[0]
        for x in added:
            if x['record'] == r['train_id']:
                x['railway_before'], x['railway_after'] = rail0, r['railway']
        r['stops_added_from_jr_page'] = [f'{x[1]} {hm(x[2])}/{hm(x[3])} ({p["url"]})' for _, x in sorted(miss)]
    cnt = {'missing_stops_added': len(added), 'missing_stops_records': len({x['record'] for x in added})}
    out['counts'].update(cnt)
    out['missing_stops'] = {'rule': ' '.join(missing_stops.__doc__.split()), 'train_pages_read': len(pages),
                            'counts': cnt, 'added': added, 'outside_network': outside}
    P(f'\n== missing stops from train pages: {len(added)} added '
      + '; '.join(f'{x["record"]} {x["name"]} {x["arr"]}/{x["dep"]} ({x["railway_before"]} -> {x["railway_after"]})'
                  for x in added) + f'; {len(outside)} rows outside our network (listed)')
    return out


def apply(out, pages, sidf, P=print):
    recs = sorted(out['trains'] + out['replacements'], key=lambda r: r['train_id'])
    byid = {r['train_id']: r for r in recs}
    A = set(out['allnight_stations'])
    before = {r['train_id']: [(s['arr'], s['dep']) for s in r['stops']] for r in recs}
    inst = BL.column_instances(pages, sidf)
    by_num = defaultdict(list)
    for p in inst:
        by_num[p['numbers'][0]].append(p)

    matched, no_page, applied, skipped, report = [], [], [], [], []
    plan = []                                     # (record, k, ja, row info)
    for r in recs:
        cls = '.'.join(r['train_id'].split('.')[:2])
        cands = by_num.get(r['number'], [])
        if not cands:
            no_page.append({'record': r['train_id'], 'class': cls,
                            'reason': 'no cached train page of 12/31 or 1/1 has a column of this number'})
            continue
        ok, fails = [], []
        for p in cands:
            got, extra = align(r, p)
            if got is None:
                fails.append(f'{p["url"].split("/2612/")[-1]} col {p["column"]} {p["date"]}: {extra}')
            else:
                ok.append((p, got, extra))      # extra = (page rows between our stops, count of them per stop)
        if not ok:
            no_page.append({'record': r['train_id'], 'class': cls,
                            'reason': 'no cached page of the record\'s day matches its departures',
                            'pages_tried': sorted(set(fails))})
            continue
        # several instances (a 山手線 loop is on the page of the loop before and on its own page): the 着 printed at
        # stops k >= 1 must agree where printed; the instance printing most of them is used
        clash = [k for k in range(1, len(r['stops'])) if len({got[k][2] for _, got, _ in ok} - {None}) > 1]
        if clash:
            no_page.append({'record': r['train_id'], 'class': cls,
                            'reason': 'several matching page instances print different 着',
                            'stops': [r['stops'][k]['name'] or r['stops'][k]['sid'] for k in clash],
                            'pages': [f'{p["url"]} col {p["column"]} {p["date"]}' for p, _, _ in ok]})
            continue
        ok.sort(key=lambda x: (-sum(1 for g in x[1][1:] if g[2] is not None), x[0]['url'], x[0]['date'],
                               x[0]['column']))
        p, got, extra = ok[0]
        src = [next((q for q in ok if q[1][k][2] is not None), ok[0]) for k in range(len(got))]
        served_extra = [f'{x[1]} {hm(x[2])}/{hm(x[3])}' for x in extra[0] if x[0] and (x[2] or x[3])]
        matched.append({'record': r['train_id'], 'class': cls, 'page': p['url'], 'file': p['file'],
                        'run_date': p['date'], 'page_numbers': p['page_numbers'], 'column': p['column'],
                        **({'other_matching_pages': sorted({f'{q["url"]} col {q["column"]} {q["date"]}'
                                                            for q, _, _ in ok[1:]})}
                           if len(ok) > 1 else {}),
                        **({'page_stops_not_in_record': served_extra} if served_extra else {})})
        S = r['stops']
        for k in range(len(got)):
            q = src[k][0]
            ja = src[k][1][k][2]
            if ja is None or ja == S[k]['arr']:
                continue
            info = {'record': r['train_id'], 'class': cls, 'number': r['number'], 'seq': k, 'sid': S[k]['sid'],
                    'name': S[k].get('name') or S[k]['sid'],
                    'position': 'first' if k == 0 else 'last' if k == len(S) - 1 else 'mid',
                    'old_arr': hm(S[k]['arr']), 'new_arr': hm(ja), 'old_arr_abs': S[k]['arr'], 'new_arr_abs': ja,
                    'minutes': S[k]['arr'] - ja, 'dep': hm(S[k]['dep']),
                    'prev_dep': hm(S[k - 1]['dep']) if k else None,
                    'page': q['url'], 'file': q['file'], 'run_date': q['date'], 'column': q['column'],
                    'page_numbers': q['page_numbers']}
            if k == 0:
                if ja < S[k]['arr']:
                    report.append({**info, 'why': 'first stop of the record (no previous departure; boarding only)'})
                else:
                    report.append({**info, 'why': 'first stop of the record, JR 着 later than ours'})
            elif cls == 'Dated.T':
                report.append({**info, 'why': 'Dated.T copy of an open-data record: kept equal to the open record it '
                                              'mirrors (open-data records are not changed)'})
            elif ja > S[k]['arr']:
                report.append({**info, 'why': 'JR 着 later than our arrival (not changed)'})
            elif ja < S[k - 1]['dep']:
                report.append({**info, 'why': 'JR 着 before our previous departure (not changed)'})
            else:
                cross = [w for w in WINDOW_ENDS if ja < w <= S[k]['arr']]
                if S[k]['sid'] not in A and ja < GUARD_SPAN[1] and S[k]['arr'] > GUARD_SPAN[0]:
                    why = (f'arrival would move from {hm(S[k]["arr"])} to {hm(ja)} at {info["name"]}, a station outside '
                           f'allnight_stations, inside the overnight span {hm(GUARD_SPAN[0])}-{hm(GUARD_SPAN[1])}'
                           + (f' (crossing the window end(s) {", ".join(hm(w) for w in cross)})' if cross else ''))
                    if (r['train_id'], k) not in EDGE_SKIP:
                        raise SystemExit(f'jr arrivals: {r["train_id"]} stop {k}: {why}; not listed in '
                                         'jr_arrivals.EDGE_SKIP - decide and list it there')
                    skipped.append({**info, 'why': why, 'note': EDGE_SKIP[(r['train_id'], k)]})
                    continue
                plan.append((r, k, ja, info))
    for r, k, ja, info in plan:
        r['stops'][k]['arr'] = ja
        applied.append(info)
    # consistency: a record's first stop takes the new arrival of the linked previous record's last stop
    propagated = []
    for a in recs:
        for bid in a['next']:
            b = byid.get(bid)
            if b is None or b['stops'][0]['sid'] != a['stops'][-1]['sid']:
                continue
            old_a, old_b = before[a['train_id']][-1][0], before[b['train_id']][0][0]
            new_a = a['stops'][-1]['arr']
            if old_a == old_b and new_a != old_a and b['stops'][0]['arr'] != new_a:
                if b['train_id'].startswith('Dated.T.'):
                    raise SystemExit(f'jr arrivals: {a["train_id"]} -> {b["train_id"]}: the shared stop would change '
                                     'a Dated.T copy')
                b['stops'][0]['arr'] = new_a
                propagated.append({'record': b['train_id'], 'seq': 0, 'sid': b['stops'][0]['sid'],
                                   'old_arr': hm(old_b), 'new_arr': hm(new_a), 'from': a['train_id']})
    pmap = {x['record']: x for x in propagated}
    for x in report:                              # first-stop rows whose arrival was set by the consistency rule
        if x['seq'] == 0 and x['record'] in pmap:
            x['set_by_consistency_rule'] = (f"arrival {pmap[x['record']]['new_arr']} of the shared stop, from "
                                            f"{pmap[x['record']]['from']}")
    # checks
    for r in recs:
        S = r['stops']
        flat = [v for s in S for v in (s['arr'], s['dep'])]
        if any(y < x for x, y in zip(flat, flat[1:])):
            raise SystemExit(f'jr arrivals: {r["train_id"]} non-monotone after applying JR arrivals')
        if [s['dep'] for s in S] != [d for _, d in before[r['train_id']]]:
            raise SystemExit(f'jr arrivals: {r["train_id"]}: a departure changed')
        if r['train_id'].startswith('Dated.T.') and [(s['arr'], s['dep']) for s in S] != before[r['train_id']]:
            raise SystemExit(f'jr arrivals: Dated.T copy {r["train_id"]} changed')
        for n in r['next']:
            b = byid.get(n)
            if b and before[r['train_id']][-1][0] == before[n][0][0] and S[-1]['arr'] != b['stops'][0]['arr']:
                raise SystemExit(f'jr arrivals: linked ends {r["train_id"]} -> {n} had equal arrivals, now differ')
            if b and b['stops'][0]['dep'] < S[-1]['arr']:
                raise SystemExit(f'jr arrivals: link {r["train_id"]} -> {n} departs before the arrival')
    grp_b, grp_a = defaultdict(set), defaultdict(set)
    for r in recs:
        for k, s in enumerate(r['stops']):
            g = (r['number'], _key(s), s['dep'])
            grp_b[g].add(before[r['train_id']][k][0])
            grp_a[g].add(s['arr'])
    bad = [g for g in grp_b if len(grp_b[g]) == 1 and len(grp_a[g]) > 1]
    if bad:
        raise SystemExit(f'jr arrivals: records of one number at one stop had equal arrivals, now differ: {bad[:5]}')

    cnt = {'jr_arrivals_records_matched': len(matched), 'jr_arrivals_records_without_page': len(no_page),
           'jr_arrivals_applied': len(applied), 'jr_arrivals_propagated': len(propagated),
           'jr_arrivals_skipped': len(skipped), 'jr_arrivals_report_only': len(report),
           'jr_arrivals_records_changed': len({x['record'] for x in applied})}
    out['counts'].update(cnt)
    out['jr_arrivals'] = {
        'rule': ' '.join(__doc__.split()),
        'source': 'JR train pages train/NNN/NNNNNN.html cached in data/raw/jreast_day (urls.tsv), read by '
                  'src/jr_pages.py; applied by src/jr_arrivals.py (last step of src/build_allnight_official.py)',
        'train_pages_read': len(pages), 'guard_span': [hm(w) for w in GUARD_SPAN],
        'window_ends': [hm(w) for w in WINDOW_ENDS],
        'counts': {**cnt,
                   'applied_by_class': dict(sorted(Counter(x['class'] for x in applied).items())),
                   'applied_by_position': dict(sorted(Counter(x['position'] for x in applied).items())),
                   'applied_by_minutes': dict(sorted(Counter(x['minutes'] for x in applied).items())),
                   'report_only_by_reason': dict(sorted(Counter(x['why'] for x in report).items())),
                   'without_page_by_class': dict(sorted(Counter(x['class'] for x in no_page).items()))},
        'applied': applied, 'propagated': propagated, 'skipped': skipped, 'report_only': report,
        'records_without_page': no_page, 'matched': matched}
    if applied:
        out['note'] += (f' Since 2026-12-17 JR\'s published 着 from the train page of the record\'s own day replaces '
                        f'the arrival at {len(applied)} stops of {cnt["jr_arrivals_records_changed"]} records '
                        f'(+{len(propagated)} shared first stops kept equal; see jr_arrivals).')
    P(f'\n== JR arrivals from train pages ({len(pages)} cached pages): {len(matched)} records matched, '
      f'{len(no_page)} without a page; {len(applied)} arrivals applied in {cnt["jr_arrivals_records_changed"]} '
      f'records, {len(propagated)} propagated, {len(skipped)} skipped, {len(report)} report-only')
    return out
