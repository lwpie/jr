#!/usr/bin/env python3
"""Readers for JR East's official December-2026 timetable pages cached under data/raw/jreast_day/ (resolved through
data/raw/jreast_day/urls.tsv).  The pages are downloaded files: they are parsed as DATA only (html.parser, no
scripts).  Used by src/build_dated_notes.py for the base-minute corrections (trains without a
dated note whose open-data minutes are earlier than JR's December tables) and the dated copies' arrivals.

  line_page(tbl)   'timetable-v/<tbl>.html' (e.g. '240d2' = 常磐線 下り 土曜・休日) ->
                   {title, url, file, columns: [{col, no, name, note, calls: [{station, ad ('着'/'発'), hhmm}]}]}
  train_pages()    every cached 'train/NNN/NNNNNN.html' -> [{file, url, title, numbers, run_days, stops, columns}]
                   run_days {'YYYY-MM-DD': True (this page's times run that day) / False / 'NNNNNN.html' (runs with
                   the times of that other page)}; stops [(station, arr 'HH:MM' | None, dep 'HH:MM' | None)]: the
                   page's rows with the FIRST 着 and the first 発 printed in any column (the path of the physical
                   train; on a page of two numbers the junction row carries the first number's 着 and the second
                   number's 発); columns (2026-12-17) [{col, number, stops: [(row, station, arr, dep)]}]: the same
                   per column of the page (one column per train number, header row 駅名 / 時刻 / 番線), only the rows
                   where that column prints a time (row = index into stops); run_note (2026-12-17, fourth round) the
                   column's 運転日 text as printed ('' if the page has none); run_notes the whole 運転日 row
  train_page(url, file)   one of them
  cache_state()    {urls_tsv_lines, urls_tsv_sha256, cached_urls}: the part of urls.tsv that was read
  CACHE_LINES      None (read all of urls.tsv) or N: read only its first N lines (urls.tsv is append-only, so a
                   build can be repeated on the cache as it was; set by --cache-lines of the builders)
  all_days(note)   True for a line-table column note that means every day of the table's calendar
                   ('全日', '土休日', '土曜・休日', '')

Same parsing rules as src/jr_line_pages.py, the reader of src/build_dated_input.py, which builds
data/raw/jreast_day/dated_notes.json from the cached pages listed in data/jreast_day_urls.txt (checked equal on 5
line tables and all 255 cached train pages on 2026-12-10).
"""
import os
import re
from html.parser import HTMLParser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, 'data/raw/jreast_day')
URLBASE = 'https://timetables.jreast.co.jp/2612/'


CACHE_LINES = None
_STATE = {}


def url_index():
    """url -> cached file name (first line of urls.tsv whose file exists and is a real page); with CACHE_LINES = N
    only the first N lines of urls.tsv are read (the build stops if the file has fewer)"""
    import hashlib
    d = {}
    lines = open(os.path.join(RAW, 'urls.tsv'), 'rb').read().split(b'\n')
    if lines and lines[-1] == b'':
        lines.pop()
    if CACHE_LINES is not None:
        if len(lines) < CACHE_LINES:
            raise SystemExit(f'jr_pages: urls.tsv has {len(lines)} lines, fewer than --cache-lines {CACHE_LINES}')
        lines = lines[:CACHE_LINES]
    _STATE.update(urls_tsv_lines=len(lines),
                  urls_tsv_sha256=hashlib.sha256(b''.join(x + b'\n' for x in lines)).hexdigest())
    for ln in lines:
        p = ln.decode('utf-8').split('\t')
        if len(p) >= 2 and p[0].startswith('http'):
            f = os.path.join(RAW, p[1])
            if os.path.exists(f) and os.path.getsize(f) > 5000:
                d.setdefault(p[0], p[1])
    _STATE['cached_urls'] = len(d)
    return d


def cache_state():
    """the part of urls.tsv read by url_index (recorded in the built files)"""
    _idx()
    return dict(_STATE)


_IDX = None


def _idx():
    global _IDX
    if _IDX is None:
        _IDX = url_index()
    return _IDX


# ----------------------------------------------------------------------------------------------- line tables
class _Line(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self.tr, self.cell, self.title, self._in_title = [], None, None, '', False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'title':
            self._in_title = True
        if tag == 'tr':
            self.tr = {'cls': a.get('class', ''), 'th': [], 'td': []}
        elif tag in ('td', 'th') and self.tr is not None:
            self.cell = {'tag': tag, 'cls': a.get('class', ''), 'txt': [], 'btn': [], 'op': [], 'mode': None}
        elif self.cell is not None:
            if tag == 'br':
                self.cell['txt'].append(' ')
            elif tag == 'button':
                self.cell['mode'] = 'btn'
            elif tag == 'span' and 'operating_text' in a.get('class', ''):
                self.cell['mode'] = 'op'

    def handle_endtag(self, tag):
        if tag == 'title':
            self._in_title = False
        if self.cell is not None and tag in ('button', 'span'):
            self.cell['mode'] = None
        if tag in ('td', 'th') and self.cell is not None and self.tr is not None:
            c = self.cell
            j = lambda xs: ' '.join(''.join(xs).split())  # noqa: E731
            self.tr[c['tag']].append({'cls': c['cls'], 'txt': j(c['txt']), 'btn': j(c['btn']), 'op': j(c['op'])})
            self.cell = None
        elif tag == 'tr' and self.tr is not None:
            self.rows.append(self.tr)
            self.tr = None

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self.cell is not None:
            m = self.cell['mode']
            (self.cell['btn'] if m == 'btn' else self.cell['op'] if m == 'op' else self.cell['txt']).append(data)


def _full(c):
    if c['btn'] or c['op']:
        return ' '.join(x for x in (c['btn'], c['op']) if x)
    return c['txt']


def line_page(tbl):
    url = URLBASE + 'timetable-v/' + tbl + '.html'
    f = _idx().get(url)
    if not f:
        return None
    p = _Line()
    p.feed(open(os.path.join(RAW, f), encoding='utf-8', errors='replace').read())
    rows = [r for r in p.rows if r['td']]
    get = lambda key: next((r for r in rows if key in r['cls']), None)  # noqa: E731
    num, name, op = get('trainNumber'), get('trainName'), get('operatingDay')
    n = len(num['td'])
    cols = [{'col': i, 'no': num['td'][i]['txt'], 'name': name['td'][i]['txt'] if name else '',
             'note': _full(op['td'][i]) if op else '', 'calls': []} for i in range(n)]
    for r in rows:
        if r['cls']:
            continue
        label = r['th'][0]['txt'] if r['th'] else ''
        ad = r['th'][1]['txt'] if len(r['th']) > 1 else ''
        if ad not in ('着', '発'):
            continue
        for i, c in enumerate(r['td'][:n]):
            v = c['btn'] or c['txt']
            if re.match(r'^\d{4}$', v):
                cols[i]['calls'].append({'station': label, 'ad': ad, 'hhmm': v})
    title = p.title.replace('時刻表', '').replace('：JR東日本', '').strip('　 ')
    return {'title': title, 'url': url, 'file': os.path.join('data/raw/jreast_day', f), 'columns': cols}


def all_days(note):
    return note.strip() in ('全日', '土休日', '土曜・休日', '')


# ----------------------------------------------------------------------------------------------- train pages
class _Train(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title, self.it = '', False
        self.cap, self.incap, self.capt, self.cells, self.tdcls, self.intd, self.txt, self.href = \
            None, False, '', {}, None, False, '', None
        self.rows, self.tr = [], None

    def handle_starttag(self, tag, a):
        a = dict(a)
        if tag == 'title':
            self.it = True
        if tag == 'caption':
            self.incap, self.capt = True, ''
        if tag == 'td' and self.cap:
            self.tdcls, self.intd, self.txt, self.href = a.get('class'), True, '', None
        if tag == 'a' and self.intd:
            self.href = a.get('href')
        if tag == 'tr':
            self.tr = []
        if tag in ('td', 'th') and self.tr is not None:
            self.tr.append('')
        if tag == 'br' and self.tr:
            self.tr[-1] += ' '

    def handle_endtag(self, tag):
        if tag == 'title':
            self.it = False
        if tag == 'caption':
            self.incap = False
            m = re.match(r'(\d{4})年(\d+)月', self.capt.strip())
            self.cap = (int(m.group(1)), int(m.group(2))) if m else None
        if tag == 'td' and self.intd:
            self.intd = False
            d = self.txt.strip()
            if self.cap and d.isdigit() and self.tdcls in ('ok', 'none', 'other'):
                k = f'{self.cap[0]}-{self.cap[1]:02d}-{int(d):02d}'
                self.cells[k] = True if self.tdcls == 'ok' else (self.href or 'other') if self.tdcls == 'other' else False
        if tag == 'table':
            self.cap = None
        if tag == 'tr' and self.tr is not None:
            r = [' '.join(x.split()) for x in self.tr]
            if any(r):
                self.rows.append(r)
            self.tr = None

    def handle_data(self, d):
        if self.it:
            self.title += d
        if self.incap:
            self.capt += d
        if self.intd:
            self.txt += d
        if self.tr is not None and self.tr:
            self.tr[-1] += d


def _stop(cells):
    """'10:57 着 10:58 発' / '10:48 発' / '11:31 着' -> (arr, dep)"""
    s = ' '.join(cells)
    a = re.search(r'(\d{1,2}:\d{2})\s*着', s)
    d = re.search(r'(\d{1,2}:\d{2})\s*発', s)
    return (a.group(1) if a else None), (d.group(1) if d else None)


def train_pages():
    return [train_page(url, f) for url, f in sorted(_idx().items())
            if re.search(r'/2612/train/\d+/\d+\.html$', url)]


def train_page(url, f):
    """one cached train page (f: file name under data/raw/jreast_day) -> the dict of train_pages()"""
    p = _Train()
    p.feed(open(os.path.join(RAW, f), encoding='utf-8', errors='replace').read())
    pg = {'file': os.path.join('data/raw/jreast_day', f), 'url': url, 'title': p.title.strip(),
          'run_days': p.cells, 'numbers': [], 'stops': [], 'columns': []}
    tcol = None                                   # indices of the 時刻 cells (header row 駅名 時刻 番線 ...)
    for r in p.rows:
        if r[0] == '列車番号':
            pg['numbers'] = ' '.join(r[1:]).split()
        elif r[0] == '運転日' and tcol is None:
            pg['run_notes'] = r[1:]
        elif r[0] == '駅名' and tcol is None:
            tcol = [i for i, x in enumerate(r) if x == '時刻']
            if len(tcol) != len(pg['numbers']):
                raise SystemExit(f'jr_pages: {f}: {len(tcol)} time columns for numbers {pg["numbers"]}')
            notes = pg.get('run_notes') or []
            pg['columns'] = [{'col': c, 'number': n, 'stops': [],
                              'run_note': notes[c] if len(notes) == len(pg['numbers']) else ' '.join(notes)}
                             for c, n in enumerate(pg['numbers'])]
        elif len(r) >= 2 and r[0] not in ('列車種別', '運転日') and re.search(r'\d{1,2}:\d{2}', ' '.join(r[1:])):
            a, d = _stop(r[1:])
            if a or d:
                pg['stops'].append((r[0], a, d))
                if tcol is None or len(r) <= max(tcol):
                    raise SystemExit(f'jr_pages: {f}: row {r[0]} outside the time columns')
                for c, i in enumerate(tcol):
                    ca, cd = _stop([r[i]])
                    if ca or cd:
                        pg['columns'][c]['stops'].append((len(pg['stops']) - 1, r[0], ca, cd))
    return pg
