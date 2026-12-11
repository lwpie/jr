#!/usr/bin/env python3
"""Readers for the JR East December-2026 'デジタル時刻表' pages cached under data/raw/jreast_day/ (index: urls.tsv,
url -> file), with what src/build_dated_input.py needs beyond src/jr_pages.py: the 運転日 notes of every column and
their dates, the notes printed in single cells, the 前列車 / 始発 rows, train-detail pages with their 運転日 row, and
station timetable pages.  The HTML table readers of src/jr_pages.py are reused (same tokenisation, same cell text).
The pages are downloaded files and are parsed as DATA only (html.parser, nothing executed); nothing is fetched.

  line_file(tbl) / line_url(tbl)   cached file / URL of 'timetable-v/<tbl>.html' (tbl e.g. '240d2' = 常磐線 下り
                                   土曜・休日; d/u = 下り/上り, 1/2 = 平日/土曜・休日)
  parse_line(path)                 -> {title, columns: [{col, no, name, note, note_kind, note_body, prev, first,
                                       calls: [{station, ad ('着'/'発'), hhmm 'HHMM', cell_note}], cell_notes}]}
  note_kind(note)                  -> ('◆' | '時変' | '臨停' | note, rest)
  note_dates(body)                 -> set of datetime.date (2026-11-01 .. 2027-03-31) of a JR date expression
  classify(note)                   -> (kind, dates); kind:
                                       all       '全日' / '土休日' / '土曜・休日' / '' (every day of the table)
                                       weekday   '平日'
                                       run       '◆ <dates>運転'          (runs on <dates> only)
                                       cancel    '◆ <dates>は運休'        (does not run on <dates>)
                                       change    '時変 <dates>はこの時刻に変更'  (this column replaces the regular
                                                                            column of the same number on <dates>)
                                       extrastop '臨停 …停車は<dates>'     (extra stop on <dates>)
                                       unknown   anything else
  train_page(path)                 -> {title, numbers, names, notes (運転日 row), run_days, stops (raw rows)}
                                       run_days {'YYYY-MM-DD': True (runs with this page's times) / False (does
                                       not run) / 'NNNNNN.html' (runs with the times of that other page)}
  station_page(path)               -> {station, heading, line, direction ('下り', '外回り', …), holiday
                                       (土曜・休日 page), entries: [{hh, mm, url}]}  (url = the train page of the
                                       departure, absolute)
  cached(url)                      -> absolute path of the cached file of url, or None

Date rules of note_dates (JR wording): '12月30・31日' lists days, '12月29日～1月3日' a range, 'までの' / 'からの'
extend to the start / end of the window, a trailing 'の土曜・休日' / '土休日' / '土曜' / '休日' / '日曜' / '平日'
filters the listed days, 'X まで＜除く、土曜・休日と…＞' excludes.  土曜・休日 here means Saturday, Sunday or a
national holiday; the New-Year days 12/30-1/3 are NOT implied by it (JR's notes name them when meant, e.g.
'土曜・休日と12月30日～1月3日運転').  A year is 2026 for months >= 4, else 2027.
"""
import datetime as dt
import os
import re
from html.parser import HTMLParser

from jr_pages import RAW, _Line, _Train, _full, url_index  # noqa: F401  (shared HTML readers)

URLBASE = 'https://timetables.jreast.co.jp/2612/'
_IDX = None


def _idx():
    global _IDX
    if _IDX is None:
        _IDX = url_index()
    return _IDX


def cached(url):
    f = _idx().get(url)
    return os.path.join(RAW, f) if f else None


def line_url(tbl):
    return URLBASE + 'timetable-v/' + tbl + '.html'


def line_file(tbl):
    return cached(line_url(tbl))


def _read(path):
    if path.endswith('.gz'):
        import gzip
        return gzip.open(path, 'rb').read().decode('utf-8', 'replace')
    return open(path, encoding='utf-8', errors='replace').read()


# ----------------------------------------------------------------------------------------------- line tables
def parse_line(path):
    p = _Line()
    p.feed(_read(path))
    title = p.title.replace('時刻表', '').replace('：JR東日本', '').strip('　 ')
    rows = [r for r in p.rows if r['td']]
    get = lambda key: next((r for r in rows if key in r['cls']), None)  # noqa: E731
    num, name, op = get('trainNumber'), get('trainName'), get('operatingDay')
    prev, first = get('previous'), get('firstTrain')
    n = len(num['td'])
    cols = []
    for i in range(n):
        note = _full(op['td'][i]) if op else ''
        kind, body = note_kind(note)
        cols.append({'col': i, 'no': num['td'][i]['txt'], 'name': name['td'][i]['txt'] if name else '',
                     'note': note, 'note_kind': kind, 'note_body': body,
                     'prev': _full(prev['td'][i]) if prev else '', 'first': _full(first['td'][i]) if first else '',
                     'calls': [], 'cell_notes': []})
    for r in rows:
        if r['cls']:
            continue
        label = r['th'][0]['txt'] if r['th'] else ''
        ad = r['th'][1]['txt'] if len(r['th']) > 1 else ''
        for i, c in enumerate(r['td'][:n]):
            if c['op']:
                cols[i]['cell_notes'].append({'row': label + (ad or ''), 'value': c['btn'] or c['txt'], 'note': c['op']})
            if ad not in ('着', '発'):
                continue
            v = c['btn'] or c['txt']
            if re.match(r'^\d{4}$', v):
                cols[i]['calls'].append({'station': label, 'ad': ad, 'hhmm': v, 'cell_note': c['op'] or None})
    return {'title': title, 'columns': cols}


def note_kind(note):
    m = re.match(r'^(◆|時変|臨停)\s*(.*)$', note)
    if m:
        return m.group(1), m.group(2)
    return note, ''


# ----------------------------------------------------------------------------------------------- date expressions
START, END = dt.date(2026, 11, 1), dt.date(2027, 3, 31)
HOLIDAYS = {dt.date(2026, 11, 3), dt.date(2026, 11, 23), dt.date(2027, 1, 1), dt.date(2027, 1, 11),
            dt.date(2027, 2, 11), dt.date(2027, 2, 23), dt.date(2027, 3, 21), dt.date(2027, 3, 22)}
QUAL = re.compile(r'(までの|からの|の)(毎日|土曜・休日|土休日|土曜|休日|日曜|平日)$')


def _ymd(m, d):
    return dt.date(2026 if m >= 4 else 2027, m, d)


def _days(a, b):
    out, x = set(), a
    while x <= b:
        out.add(x)
        x += dt.timedelta(days=1)
    return out


def is_sathol(x):
    return x.weekday() >= 5 or x in HOLIDAYS


def note_dates(body):
    body = body.replace('〜', '～').replace('~', '～')
    m = re.match(r'^(.*?)まで＜除く、(.*?)＞$', body)
    if m:                                # '2月26日まで＜除く、土曜・休日と12月30日～1月3日＞'
        until = note_dates(m.group(1) + 'までの毎日')
        ex = m.group(2)
        rest = re.sub(r'^土曜・休日と?', '', ex)
        excl = note_dates(rest) if rest else set()
        return {x for x in until if x not in excl and not ('土曜・休日' in ex and is_sathol(x))}
    out = set()
    for clause in re.split(r'と(?=\d)', body):
        clause = clause.strip('・ ')
        q = QUAL.search(clause)
        qual, how = None, None
        if q:
            qual, how = q.group(2), q.group(1)
            clause = clause[:q.start()]
        dates, month = set(), None
        for tok in re.finditer(r'(?:(\d+)月)?(\d+)日?(?:～(?:(\d+)月)?(\d+)日?)?', clause):
            m1, d1, m2, d2 = tok.groups()
            if m1:
                month = int(m1)
            if month is None:
                continue
            a = _ymd(month, int(d1))
            if d2:
                if m2:
                    month = int(m2)
                dates |= _days(a, _ymd(month, int(d2)))
            else:
                dates.add(a)
        if how == 'までの' and dates:
            dates = _days(START, max(dates))
        elif how == 'からの' and dates:
            dates = _days(min(dates), END)
        if qual in ('土曜・休日', '土休日'):
            dates = {x for x in dates if is_sathol(x)}
        elif qual == '土曜':
            dates = {x for x in dates if x.weekday() == 5}
        elif qual in ('休日', '日曜'):
            dates = {x for x in dates if x.weekday() == 6 or x in HOLIDAYS}
        elif qual == '平日':
            dates = {x for x in dates if not is_sathol(x)}
        out |= dates
    return out


def classify(note):
    kind, body = note_kind(note)
    if kind in ('土休日', '全日', '', '土曜・休日'):
        return 'all', None
    if kind == '平日':
        return 'weekday', None
    if kind == '◆':
        if '運休' in body:
            b = re.sub(r'は?運休.*$', '', body)
            if b.startswith('土曜・休日と'):
                return 'cancel', {x for x in _days(START, END) if is_sathol(x)} | note_dates(b[6:])
            return 'cancel', note_dates(b)
        if '運転' in body:
            b = re.sub(r'運転[^＞]*$', '', body)
            if b.startswith('土曜・休日と'):
                return 'run', {x for x in _days(START, END) if is_sathol(x)} | note_dates(b[6:])
            return 'run', note_dates(b)
        return 'unknown', None
    if kind == '時変':
        return 'change', note_dates(re.sub(r'は?この時刻に変更.*$', '', body))
    if kind == '臨停':
        return 'extrastop', note_dates(re.sub(r'^.*?停車は', '', body))
    return 'unknown', None


# ----------------------------------------------------------------------------------------------- train pages
def train_page(path):
    p = _Train()
    p.feed(_read(path))
    out = {'title': p.title.strip(), 'run_days': p.cells, 'numbers': [], 'names': [], 'notes': [], 'stops': []}
    for r in p.rows:
        if r[0] == '列車番号':
            out['numbers'] = r[1:]
        elif r[0] == '列車種別':
            out['names'] = r[1:]
        elif r[0] == '運転日':
            out['notes'] = r[1:]
        elif len(r) >= 2 and re.search(r'\d{1,2}:\d{2}', ' '.join(r[1:])):
            out['stops'].append(r)
    return out


# ----------------------------------------------------------------------------------------------- station pages
class _Station(HTMLParser):
    """departures of a station timetable page: rows <tr id="time_HH">, one <div class="timetable_time"> per
    departure with <span class="minute"> and a link to the train page"""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hour, self.cur, self.out, self.stack = None, None, [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'tr' and (a.get('id') or '').startswith('time_'):
            self.hour = int(a['id'][5:])
        if tag == 'div' and 'timetable_time' in (a.get('class') or ''):
            self.cur = {'hh': self.hour, 'mm': '', 'url': None}
        if self.cur is not None:
            if tag == 'a' and a.get('href'):
                m = re.search(r'train/(\d+/\d+\.html)', a['href'])
                if m:
                    self.cur['url'] = URLBASE + 'train/' + m.group(1)
            if tag == 'span':
                self.stack.append('mm' if (a.get('class') or '') == 'minute' else None)

    def handle_endtag(self, tag):
        if tag == 'span' and self.stack:
            self.stack.pop()
        if tag == 'div' and self.cur is not None:
            self.out.append(self.cur)
            self.cur, self.stack = None, []

    def handle_data(self, d):
        mode = next((m for m in reversed(self.stack) if m), None)
        if self.cur is not None and mode:
            self.cur[mode] += d.strip()


def station_page(path):
    t = _read(path)
    m = re.search(r'<title>\s*時刻表\s*(.+?)駅[\s　]', t)
    h = re.search(r'<h2>([^<]*)', t)
    head = ' '.join(h.group(1).split()) if h else ''
    p = _Station()
    p.feed(t)
    return {'station': m.group(1).strip() if m else None, 'heading': head,
            'line': head.split('駅', 1)[-1].split()[0] if '駅' in head and head.split('駅', 1)[-1].split() else '',
            'direction': (re.findall(r'\(([^()]*)\)\s*$', head) or [None])[0], 'holiday': bool(re.search(r'<h3 class="holiday">\s*土曜・休日', t)), 'entries': p.out}
