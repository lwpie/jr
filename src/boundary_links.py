#!/usr/bin/env python3
"""Through running across the regular / night-file boundary, decided from JR's train pages (2026-12-17).

Used by src/build_dated_notes.py, step (g).  Not a stand-alone step.

Why: the scheduler links next / prev only inside one record set (the regular records of one service day, or the
night file).  A train that JR runs through from a night-file record into a regular record (or the reverse) therefore
needs the regular side copied into the night file; otherwise the model forces a change of trains at the junction
(e.g. 1/1 403G -> 503G at 大崎 05:32 / 05:33: the 1-minute gap is below every transfer time).

Sides: a 'regular' record is an open-data SaturdayHoliday record of service day d (0 = 12/31, 1 = 1/1) that the
night file does not cancel on d (times + 1440 * d); a 'night' record is a record of the night file.  A candidate is a
pair A -> B (A ends at station X at ta, B starts at X at tb >= ta) with one side regular and the other night:
  (a) an open-data link a -> b (a.next has b) of day d with exactly one side cancelled on d; the cancelled side's
      stand-in = night records ending (a) / starting (b) at X within 15 min of the open-data time;
  (b) a regular record ending at X and a night record starting there 0-6 min later, or the reverse, on the same
      railway or on a railway pair the open data links somewhere at X, when neither end is already linked to
      another record of its set (ends that are linked are reported by the offline audit only);
  (p) every cached train page that lists n1 immediately followed by n2 (no split-train page: title without '／')
      and has a row X with 着 and 発 where a record of n1 ends within PAGE_TOL min of the 着 and a record of n2 starts
      within PAGE_TOL min of the 発 (one regular, one night; the tolerance catches a wrong minute in our data, which
      the decision below then reports instead of losing the pair).
A candidate whose second record leaves X before the first one arrives (possible only through the tolerance of (p))
is kept with outcome 'not linked: second departs before the first arrives'.
Decision, from the cached train pages (src/jr_pages.py; data/raw/jreast_day/urls.tsv), each page once for every
date of 12/31 and 1/1 its run calendar marks 'ok', its times on the absolute axis of that date (JR prints 12/31
trains past midnight as 24:xx-27:xx and then 04:xx: a time more than 10 h below the previous one gets +24 h):
  covers A  a row X whose 着 equals ta (or ta lies between its 着 and 発: night-file records keep 発 as arrival
            where the line table prints only 発), preceded by A's previous stop with A's departure there;
  covers B  a row X whose 発 equals tb, followed by B's second stop with B's departure (or arrival) there.
  link      a page covers A and B at the same row, its 着 / 発 there equal ta / tb, and its numbers list A's number
            immediately followed by B's number;
  separate  a page covers A at X and goes on from X otherwise, or ends at X; or covers B at X and arrives at X from
            elsewhere, or starts at X.  Exception, 山手線 trains at 大崎: those pages show at most two loops (page
            083291 2112G/2212G ends at 大崎 23:48 while 083332 shows 2212G -> 2312G; 2312G also has its own page
            119992 starting at 大崎), so there a page end counts only when the page starts with A's number, and a
            page start never counts (checked on the whole cache: every page end / start that another page of the
            same day contradicts is a 山手線 page at 大崎);
  undecided no such page is cached; conflict: both.
src/build_dated_notes.py step (g) links the 'link' pairs and stops the build if a pair found by (p) ends in anything
but 'separate' (a page shows the two numbers as one run at X, but our records do not fit it), or any pair ends in
'conflict'.
A 'link' is made only if every time the page prints equals our records: the night chain and the regular chain on
both sides of X (inside their sets), 発 against our departure, 着 against our arrival (first / last stop of a chain:
the time JR prints there only); otherwise it is reported as 'not linked: page times differ'.
"""
import re
from collections import defaultdict

DATES = {0: '2026-12-31', 1: '2027-01-01'}
YAMANOTE = 'JR-East.Yamanote'
GAP = 6
PAGE_TOL = 5            # minutes: source (p), our record end / start against the page's 着 / 発


def pm(s):
    if s is None:
        return None
    h, m = s.split(':')
    return int(h) * 60 + int(m)


def hm(m):
    return '-' if m is None else f'{m // 60:02d}:{m % 60:02d}'


def page_instances(pages, sidf):
    """one instance per cached page and run date (12/31, 1/1 marked 'ok'): rows [(sid, name, arr, dep)] absolute"""
    out = []
    for p in pages:
        for day, date in DATES.items():
            if p['run_days'].get(date) is not True:
                continue
            rows, prev = [], None
            for n, a, d in p['stops']:
                ma, md = pm(a), pm(d)
                if prev is not None:
                    ma = ma + 1440 if ma is not None and ma < prev - 600 else ma
                    md = md + 1440 if md is not None and md < prev - 600 else md
                prev = md if md is not None else ma
                rows.append((sidf(n), n, None if ma is None else ma + 1440 * day,
                             None if md is None else md + 1440 * day))
            out.append({'url': p['url'], 'file': p['file'], 'title': p['title'], 'numbers': p['numbers'],
                        'date': date, 'day': day, 'rows': rows})
    return out


class World:
    """regular records (tt.recs of build_allnight_official.OpenTT) + night records + the cancels"""

    def __init__(self, tt, night, cancels):
        self.tt, self.recs = tt, tt.recs
        self.night = {r['train_id']: r for r in night}
        self.cancels = defaultdict(list)          # number -> [(day, railways)]
        for c in cancels:
            self.cancels[c['number']].append((int(c['day']), set(c.get('railways') or ())))

    def removed(self, rid, day):
        """the schedule.is_cancelled rule: same number, that day, railway listed (or no railways given)"""
        r = self.recs[rid]
        return any(d == day and (not rails or r['railway'] in rails) for d, rails in self.cancels.get(r['number'], ()))

    def side(self, kind, rid, day):
        if kind == 'night':
            r = self.night[rid]
            return {'kind': 'night', 'id': rid, 'number': r['number'], 'railway': r['railway'], 'day': day,
                    'stops': [(s['sid'], s['arr'], s['dep']) for s in r['stops']], 'next': list(r['next']),
                    'prev': list(r['prev'])}
        r, off = self.recs[rid], 1440 * day
        return {'kind': 'regular', 'id': rid, 'number': r['number'], 'railway': r['railway'], 'day': day,
                'stops': [(s, a + off, d + off) for s, a, d in r['stops']], 'next': list(r['next']),
                'prev': list(r['prev'])}

    def linked(self, S, key):
        """the records S is linked to by next / prev inside its own set"""
        if S['kind'] == 'night':
            return [x for x in S[key] if x in self.night]
        return [x for x in S[key] if x in self.recs and not self.removed(x, S['day'])]

    def chain(self, S, back):
        """S and the records of the same physical train before it (back) / after it, inside S's set, in time order"""
        out, cur, seen = [S], S, {S['id']}
        while True:
            nx = [x for x in self.linked(cur, 'prev' if back else 'next') if x not in seen]
            if len(nx) != 1:
                break
            cur = self.side(cur['kind'], nx[0], cur['day'])
            seen.add(cur['id'])
            out.append(cur)
        return out[::-1] if back else out


def column_instances(pages, sidf, all_dates=False):
    """one instance per cached page, run date (12/31, 1/1 marked 'ok') and column (train number): rows
    [(sid, name, arr, dep)] where that column prints a time, absolute minutes; the +24 h rule runs over the whole
    page in row order (a column that starts after the page passed midnight, e.g. 9301G 04:01 after 9201G 27:58, is
    put after it).  all_dates=True (2026-12-17, fourth round; src/build_dated_notes.py step (f3)): one instance for
    EVERY date of 12/31 and 1/1 whatever the run calendar says, with 'run' = the calendar cell of that date (True
    'ok' / False 'none' / 'NNNNNN.html' the page whose times run that day / 'other' / None not on the calendar) and
    'run_note' = the column's 運転日 text"""
    out = []
    for p in pages:
        for day, date in DATES.items():
            if not all_dates and p['run_days'].get(date) is not True:
                continue
            cells = sorted((k, c['col'], n, a, d) for c in p['columns'] for k, n, a, d in c['stops'])
            absol, prev = {}, None
            for k, ci, n, a, d in cells:
                ma, md = pm(a), pm(d)
                if prev is not None:
                    ma = ma + 1440 if ma is not None and ma < prev - 600 else ma
                    md = md + 1440 if md is not None and md < prev - 600 else md
                prev = md if md is not None else ma if ma is not None else prev
                absol[(k, ci)] = (None if ma is None else ma + 1440 * day, None if md is None else md + 1440 * day)
            for c in p['columns']:
                rows = [(sidf(n), n) + absol[(k, c['col'])] for k, n, a, d in c['stops']]
                out.append({'url': p['url'], 'file': p['file'], 'title': p['title'], 'numbers': [c['number']],
                            'page_numbers': p['numbers'], 'column': c['col'], 'date': date, 'day': day, 'rows': rows,
                            **({'run': p['run_days'].get(date), 'run_note': c.get('run_note', '')}
                               if all_dates else {})})
    return out


def _merged(chain):
    out = []
    for r in chain:
        for k, s in enumerate(r['stops']):
            if k == 0 and out and out[-1][0] == s[0]:
                out[-1] = (s[0], out[-1][1], s[2])
            else:
                out.append(s)
    return out


def _covers_a(rows, i, A):
    _, _, a, d = rows[i]
    ta = A['stops'][-1][1]
    if not ((a if a is not None else d) == ta or (a is not None and d is not None and a <= ta <= d)):
        return False
    if len(A['stops']) < 2 or i == 0:
        return False
    ps, _, pa, pd = rows[i - 1]
    return ps == A['stops'][-2][0] and (pd if pd is not None else pa) == A['stops'][-2][2]


def _covers_b(rows, i, B):
    _, _, a, d = rows[i]
    if (d if d is not None else a) != B['stops'][0][2] or len(B['stops']) < 2 or i == len(rows) - 1:
        return False
    ns, _, na, nd = rows[i + 1]
    return ns == B['stops'][1][0] and (nd == B['stops'][1][2] or na == B['stops'][1][1])


def compare(W, p, i, A, B):
    """every time page p prints vs the chain A (backwards) + B (forwards), aligned at row i (= X)"""
    ca, cb = W.chain(A, True), W.chain(B, False)
    ma, mb = _merged(ca), _merged(cb)
    seq = ma[:-1] + [(ma[-1][0], ma[-1][1], mb[0][2])] + mb[1:]
    j0, rows = len(ma) - 1, p['rows']
    diffs, n_cmp, extra = [], 2, []
    for step in (-1, 1):
        k, j = i + step, j0 + step
        while 0 <= k < len(rows) and 0 <= j < len(seq):
            sid, nm, a, d = rows[k]
            s, oa, od = seq[j]
            if sid != s:
                diffs.append(f'page row {nm} {hm(a)}/{hm(d)} where our chain has {s} {hm(oa)}/{hm(od)}')
                break
            if d is not None and j < len(seq) - 1:
                n_cmp += 1
                if d != od:
                    diffs.append(f'{nm} 発 JR {hm(d)} ours {hm(od)}')
            if a is not None and j > 0:
                n_cmp += 1
                if a != oa:
                    diffs.append(f'{nm} 着 JR {hm(a)} ours {hm(oa)}')
            k += step
            j += step
        if 0 <= k < len(rows) and not (diffs and diffs[-1].startswith('page row')):
            extra.append(f'page rows beyond our chain: {[r[1] for r in (rows[:k + 1] if step < 0 else rows[k:])]}')
    return {'compared_times': n_cmp, 'differences': diffs, 'page_rows_beyond_our_chain': extra,
            'chain_first': [x['id'] for x in ca], 'chain_second': [x['id'] for x in cb]}


def _through_row(p, row, A, B):
    """True if page instance p shows A -> B as one run at this row (the (p) rule): a non-split page (title without
    '／') whose numbers list A's number immediately followed by B's, a row at X with 着 and 発, and our A ending /
    B starting within PAGE_TOL min of them.  Such a row is never evidence of separation (see decide)."""
    sid, _, a, d = row
    ns = p['numbers']
    return ('／' not in p['title'] and A['number'] != B['number'] and a is not None and d is not None
            and sid == A['stops'][-1][0] == B['stops'][0][0]
            and any(x == A['number'] and y == B['number'] for x, y in zip(ns, ns[1:]))
            and abs(a - A['stops'][-1][1]) <= PAGE_TOL and abs(d - B['stops'][0][2]) <= PAGE_TOL)


# (2026-12-17, third round; kept out of the module docstring, which the night file quotes as its rule) a page row
# that _through_row accepts but that does not prove the link exactly (our 着 / 発 at X differ from the page by 1 to
# PAGE_TOL min, early or late, on either side) used to fall through _covers_a / _covers_b, which match one side
# exactly, and was read as 'the first train goes on' / 'the second train comes in from elsewhere', i.e. as evidence
# of separation from the very page that shows the through run.  Such a row now goes to 'page_through_evidence' and
# the pair's outcome is 'not linked: page times differ' (or 'conflict' if another page shows a separation), which
# src/build_dated_notes.py step (g) stops on.
def decide(W, by_num, A, B):
    """-> (outcome, link evidence, separate evidence, not decisive, page-through rows that do not match exactly)"""
    X = A['stops'][-1][0]
    yam = X == '大崎' and YAMANOTE in (A['railway'], B['railway'])
    link, sep, weak, thr = [], [], [], []
    seen = set()
    for p in by_num.get(A['number'], []) + by_num.get(B['number'], []):
        if id(p) in seen:
            continue
        seen.add(id(p))
        rows = p['rows']
        for i, (sid, nm, a, d) in enumerate(rows):
            if sid != X:
                continue
            ca, cb = _covers_a(rows, i, A), _covers_b(rows, i, B)
            tr = _through_row(p, rows[i], A, B)
            if not (ca or cb or tr):
                continue
            tag = {'page': p['url'], 'file': p['file'], 'run_date': p['date'], 'numbers': p['numbers'],
                   'jr_arr': hm(a), 'jr_dep': hm(d)}
            ns = p['numbers']
            consec = any(x == A['number'] and y == B['number'] for x, y in zip(ns, ns[1:]))
            exact = (ca and cb and a == A['stops'][-1][1] and d == B['stops'][0][2] and consec
                     and '／' not in p['title'])
            if tr and not exact:
                thr.append({**tag, 'our_arr': hm(A['stops'][-1][1]), 'our_dep': hm(B['stops'][0][2]),
                            'why': f'the page shows {A["number"]} -> {B["number"]} as one run at {X} '
                                   f'(着 {hm(a)} 発 {hm(d)}) but our records end / start at '
                                   f'{hm(A["stops"][-1][1])} / {hm(B["stops"][0][2])}',
                            'compare': compare(W, p, i, A, B)})
                continue
            if ca and cb:
                if a == A['stops'][-1][1] and d == B['stops'][0][2] and consec and '／' not in p['title']:
                    link.append({**tag, 'compare': compare(W, p, i, A, B)})
                else:
                    sep.append({**tag, 'why': f'page runs through X but numbers / times differ (numbers {ns})'})
            elif ca:
                if i < len(rows) - 1:
                    sep.append({**tag, 'why': f'the first train goes on from X to {rows[i + 1][1]} '
                                              f'{hm(rows[i + 1][2])}/{hm(rows[i + 1][3])}'})
                elif ns[0] == A['number'] or not yam:
                    sep.append({**tag, 'why': f'the page of the first train ({ns}) ends at X'})
                else:
                    weak.append({**tag, 'why': '山手線 page ending at 大崎 with the first number last (not decisive)'})
            else:
                if i > 0:
                    sep.append({**tag, 'why': f'the second train comes into X from {rows[i - 1][1]} '
                                              f'{hm(rows[i - 1][2])}/{hm(rows[i - 1][3])}'})
                elif not yam:
                    sep.append({**tag, 'why': f'the page of the second train ({ns}) starts at X'})
                else:
                    weak.append({**tag, 'why': '山手線 page starting at 大崎 (not decisive)'})
    outcome = ('conflict' if (link or thr) and sep else 'not linked: page times differ' if thr else
               'link' if link else 'separate' if sep else 'undecided')
    return outcome, link, sep, weak, thr


def candidates(W, pages_i):
    """-> {(kind A, id A, kind B, id B, day): sources}"""
    tt, night = W.tt, W.night
    out = defaultdict(list)
    n_end, n_start = defaultdict(list), defaultdict(list)
    for r in night.values():
        n_end[r['stops'][-1]['sid']].append(r)
        n_start[r['stops'][0]['sid']].append(r)
    # (a) open-data links with one side cancelled
    for a in W.recs.values():
        for bn in a['next']:
            b = W.recs.get(bn)
            if b is None:
                continue
            for d in (0, 1):
                ra, rb = W.removed(a['id'], d), W.removed(bn, d)
                if ra == rb:
                    continue
                off, st = 1440 * d, a['stops'][-1][0]
                ta, tb = a['stops'][-1][1] + off, b['stops'][0][2] + off
                if ra:
                    for r in n_end[st]:
                        if abs(r['stops'][-1]['arr'] - ta) <= 15 and r['stops'][-1]['arr'] <= tb:
                            out[('night', r['train_id'], 'regular', bn, d)].append(f'(a) open link {a["id"]} -> {bn}')
                else:
                    for r in n_start[st]:
                        if abs(r['stops'][0]['dep'] - tb) <= 15 and r['stops'][0]['dep'] >= ta:
                            out[('regular', a['id'], 'night', r['train_id'], d)].append(f'(a) open link {a["id"]} -> {bn}')
    # (b) boundaries 0..GAP min with both ends free
    pairs = defaultdict(set)
    for r in W.recs.values():
        for n in r['next']:
            if n in W.recs:
                pairs[r['stops'][-1][0]].add((r['railway'], W.recs[n]['railway']))
    reg_end, reg_start = defaultdict(list), defaultdict(list)
    for r in W.recs.values():
        for d in (0, 1):
            if not W.removed(r['id'], d):
                reg_end[r['stops'][-1][0]].append((r['stops'][-1][1] + 1440 * d, r, d))
                reg_start[r['stops'][0][0]].append((r['stops'][0][2] + 1440 * d, r, d))
    for n in night.values():
        st, t = n['stops'][0]['sid'], n['stops'][0]['dep']
        for t2, r, d in reg_end.get(st, ()):
            if 0 <= t - t2 <= GAP and (r['railway'] == n['railway'] or (r['railway'], n['railway']) in pairs[st]):
                A, B = W.side('regular', r['id'], d), W.side('night', n['train_id'], d)
                if not W.linked(A, 'next') and not W.linked(B, 'prev'):
                    out[('regular', r['id'], 'night', n['train_id'], d)].append(f'(b) +{t - t2} min, both ends free')
        st, t = n['stops'][-1]['sid'], n['stops'][-1]['arr']
        for t2, r, d in reg_start.get(st, ()):
            if 0 <= t2 - t <= GAP and (r['railway'] == n['railway'] or (n['railway'], r['railway']) in pairs[st]):
                A, B = W.side('night', n['train_id'], d), W.side('regular', r['id'], d)
                if not W.linked(A, 'next') and not W.linked(B, 'prev'):
                    out[('night', n['train_id'], 'regular', r['id'], d)].append(f'(b) +{t2 - t} min, both ends free')
    # (p) page pairs with one side regular and one night
    by_n_night = defaultdict(list)
    for r in night.values():
        by_n_night[r['number']].append(r)
    for p in pages_i:
        if '／' in p['title']:
            continue
        for n1, n2 in zip(p['numbers'], p['numbers'][1:]):
            if n1 == n2:
                continue
            for sid, nm, a, d in p['rows']:
                if a is None or d is None or sid is None:
                    continue
                T = PAGE_TOL
                A = [('night', r['train_id'], p['day']) for r in by_n_night[n1]
                     if r['stops'][-1]['sid'] == sid and abs(r['stops'][-1]['arr'] - a) <= T]
                A += [('regular', r['id'], dd) for r in W.tt.by_num.get(n1, []) for dd in (0, 1)
                      if r['stops'][-1][0] == sid and abs(r['stops'][-1][1] + 1440 * dd - a) <= T
                      and not W.removed(r['id'], dd)]
                B = [('night', r['train_id'], p['day']) for r in by_n_night[n2]
                     if r['stops'][0]['sid'] == sid and abs(r['stops'][0]['dep'] - d) <= T]
                B += [('regular', r['id'], dd) for r in W.tt.by_num.get(n2, []) for dd in (0, 1)
                      if r['stops'][0][0] == sid and abs(r['stops'][0][2] + 1440 * dd - d) <= T
                      and not W.removed(r['id'], dd)]
                for ka, ia, da in A:
                    for kb, ib, db in B:
                        if {ka, kb} == {'night', 'regular'}:
                            day = da if ka == 'regular' else db
                            out[(ka, ia, kb, ib, day)].append(f'(p) page {p["url"].split("/2612/")[-1]} lists '
                                                              f'{n1} {n2} ({nm} {hm(a)}/{hm(d)})')
    return out


def junction_inside(W, pages, sidf):
    """(2026-12-17, third round) page junctions that our night records run through instead of ending / starting
    there.  A non-split page (title without '／') whose column of n1 ends at station X and whose next column (n2,
    another number) starts at X shows n1 -> n2 as one run at X.  If a night record of n1 passes X (X not its last
    stop) with 着 within PAGE_TOL of the page's, or a night record of n2 passes X (X not its first stop) with 発 within
    PAGE_TOL, a wrong minute in the night CSV has moved X off the record's end (the stops are ordered by time), and
    no candidate (p) can form: the link would be lost without a trace.  -> list of messages (step (g) stops)."""
    by_n = defaultdict(list)
    for r in W.night.values():
        by_n[r['number']].append(r)
    cols = defaultdict(list)
    for c in column_instances(pages, sidf):
        cols[(c['url'], c['date'])].append(c)
    out = []
    for (url, date), cs in sorted(cols.items()):
        cs.sort(key=lambda c: c['column'])
        if '／' in cs[0]['title']:
            continue
        for c1, c2 in zip(cs, cs[1:]):
            n1, n2 = c1['numbers'][0], c2['numbers'][0]
            if n1 == n2 or not c1['rows'] or not c2['rows']:
                continue
            (x1, nm, a1, d1), (x2, _, a2, d2) = c1['rows'][-1], c2['rows'][0]
            if x1 is None or x1 != x2:
                continue
            ja, jd = (a1 if a1 is not None else d1), (d2 if d2 is not None else a2)
            for n, t, first in ((n1, ja, False), (n2, jd, True)):
                if t is None:
                    continue
                for r in by_n.get(n, ()):
                    st = r['stops']
                    for k, s in enumerate(st):
                        if s['sid'] != x1 or k == (0 if first else len(st) - 1):
                            continue
                        ours = s['dep'] if first else s['arr']
                        if abs(ours - t) <= PAGE_TOL:
                            out.append(f'{n1} -> {n2} at {nm} ({url}, {date}: JR 着 {hm(ja)} 発 {hm(jd)}): night '
                                       f'record {r["train_id"]} of {n} passes {nm} at {hm(s["arr"])}/{hm(s["dep"])} '
                                       f'(stop {k + 1} of {len(st)}) instead of {"starting" if first else "ending"} '
                                       'there')
    return out


def audit(W, pages, sidf):
    """-> list of decided candidates (dicts), sorted"""
    pages_i = page_instances(pages, sidf)
    by_num = defaultdict(list)
    for p in pages_i:
        for n in set(p['numbers']):
            by_num[n].append(p)
    res = []
    for (ka, ia, kb, ib, day), src in sorted(candidates(W, pages_i).items()):
        A, B = W.side(ka, ia, day), W.side(kb, ib, day)
        if A['stops'][-1][0] != B['stops'][0][0]:
            continue
        if B['stops'][0][2] < A['stops'][-1][1]:          # only through the tolerance of (p): kept, not decided
            outcome, link, sep, weak, thr = 'not linked: second departs before the first arrives', [], [], [], []
        else:
            outcome, link, sep, weak, thr = decide(W, by_num, A, B)
        row = {'numbers': [A['number'], B['number']], 'day': day, 'date': DATES[day], 'at': A['stops'][-1][0],
               'arr': hm(A['stops'][-1][1]), 'dep': hm(B['stops'][0][2]), 'first': ia, 'first_is': ka,
               'second': ib, 'second_is': kb, 'sources': sorted(set(src)), 'outcome': outcome,
               'first_end_linked_to': W.linked(A, 'next'), 'second_start_linked_to': W.linked(B, 'prev')}
        if link:
            row['link_evidence'] = link
        if sep:
            row['separate_evidence'] = sep
        if weak:
            row['not_decisive'] = weak
        if thr:
            row['page_through_evidence'] = thr
        res.append(row)
    return res
