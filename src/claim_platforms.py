#!/usr/bin/env python3
"""Claim check, realism part: official platform numbers (番線) of the trains at every change of train.

Source: JR East's own timetable site (timetables.jreast.co.jp, edition 2612 = December 2026): station page
timetable/list<code>.html -> 土曜・休日 timetable of each line/direction -> the train's page, which lists every stop
with its time and, at the larger stations, the platform number, plus a calendar of the days the train runs.
Only generic public pages are requested (station / train pages); nothing about the project goes into a request.
Downloads are cached under data/work/claim/jreast_tt/ (untrusted data: parsed as text only).

For every leg next to a change of train in the itineraries out/claim/realism/{tight,relaxed3,fit,real}_*.json (all
changes with --all; default: the changes with fewer minutes than data/transfer_times.json asks, for the fit_* / real_* files
the changes of at most 3 minutes) the train is looked up at its boarding station by
departure time, checked by train number and by the time at the alighting station, and the platform numbers at both
ends are stored.

Output: data/work/claim/platforms.json  {legs: {"from|HH:MM|train|to": {...}}, stations: {name: code}}
Run:  .venv/bin/python -I src/claim_platforms.py [--all] [--offline]
"""
import json, os, re, sys, time, unicodedata, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, 'data/work/claim/jreast_tt')
OUT = os.path.join(ROOT, 'data/work/claim/platforms.json')
BASE = 'https://timetables.jreast.co.jp/'
ED = '2612'
OFFLINE = '--offline' in sys.argv
N_REQ = [0]


def get(rel):
    """rel = path below BASE; cached"""
    fn = os.path.join(CACHE, rel.replace('/', '__'))
    if os.path.exists(fn):
        return open(fn, encoding='utf-8', errors='replace').read()
    if OFFLINE:
        return None
    time.sleep(0.35)
    N_REQ[0] += 1
    req = urllib.request.Request(BASE + rel, headers={'User-Agent': 'Mozilla/5.0 (compatible; timetable-reader)'})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            b = r.read()
    except Exception as e:            # 404 etc.
        print('  fetch failed', rel, e, file=sys.stderr)
        return None
    os.makedirs(CACHE, exist_ok=True)
    open(fn, 'wb').write(b)
    return b.decode('utf-8', errors='replace')


def norm(s):
    s = unicodedata.normalize('NFKC', s)
    s = re.sub(r'\(.*?\)', '', s).replace('ヶ', 'ケ').replace('ケ', 'ケ')
    return s.strip()


def txt(h):
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', h)).strip()


def parse_list(html):
    """station page -> [(line, direction, holiday timetable rel path)]"""
    out = []
    for row in re.findall(r'<tr>(.*?)</tr>', html, flags=re.S):
        m = re.search(r'<th>(.*?)</th>\s*<td>(.*?)</td>', row, flags=re.S)
        h = re.search(r'class="holiday"><a href="\.\./(\d+/timetable/tt\d+/\d+\.html)"', row)
        if m and h:
            out.append((txt(m.group(1)), txt(m.group(2)), h.group(1)))
    return out


def parse_tt(html, rel):
    """timetable page -> {(hour, minute): [train rel path]}"""
    d = {}
    base = rel.rsplit('/', 1)[0]
    for hh, body in re.findall(r'<tr id="time_(\d+)">(.*?)</tr>', html, flags=re.S):
        for href, mm in re.findall(r'<a href="([^"]+)"[^>]*>\s*<span class="minute">(\d+)</span>', body, flags=re.S):
            p = os.path.normpath(os.path.join(base, href))
            d.setdefault((int(hh), int(mm)), []).append(p)
    return d


def parse_train(html):
    """train page -> {numbers, types, days, stops: [{name, code, cols: [{arr, dep, plat}]}], runs: {'12/31': bool, ..}}"""
    m = re.search(r'<table id="tbl_train".*?</table>', html, flags=re.S)
    if not m:
        return None
    tb = m.group(0)
    info = {'numbers': [], 'types': [], 'days': [], 'stops': []}
    for row in re.findall(r'<tr class="train">(.*?)</tr>', tb, flags=re.S):
        th = txt(re.search(r'<th>(.*?)</th>', row, flags=re.S).group(1))
        tds = [txt(x) for x in re.findall(r'<td[^>]*>(.*?)</td>', row, flags=re.S)]
        if th == '列車番号':
            info['numbers'] = tds
        elif th == '列車種別':
            info['types'] = tds
        elif th == '運転日':
            info['days'] = tds
        elif th == '列車名':
            info['names'] = tds
    for row in re.findall(r'<tr class="time">(.*?)</tr>', tb, flags=re.S):
        th = re.search(r'<th class="time">(.*?)</th>', row, flags=re.S)
        if not th:
            continue
        cm = re.search(r'list(\d+)\.html', th.group(1))
        cells = re.findall(r'<td class="(time|platform)"[^>]*>(.*?)</td>', row, flags=re.S)
        cols, cur = [], None
        for kind, body in cells:
            if kind == 'time':
                cur = {'arr': None, 'dep': None, 'plat': None}
                for t, w in re.findall(r'(\d\d:\d\d)\s*(発|着)', txt(body)):
                    cur['dep' if w == '発' else 'arr'] = t
                cols.append(cur)
            elif cur is not None:
                p = unicodedata.normalize('NFKC', txt(body))
                cur['plat'] = p or None
        info['stops'].append({'name': norm(txt(th.group(1))), 'code': cm.group(1) if cm else None, 'cols': cols})
    runs = {}
    for cap, body in re.findall(r'<caption>(\d+年\d+月)</caption>(.*?)</table>', html, flags=re.S):
        y, mo = re.match(r'(\d+)年(\d+)月', cap).groups()
        for cls, day in re.findall(r'<td class="(ok|none)">\s*<span[^>]*>\s*(\d+)\s*</span>', body, flags=re.S):
            runs[f'{y}-{int(mo):02d}-{int(day):02d}'] = cls == 'ok'
    info['runs'] = {'12/31': runs.get('2026-12-31'), '01/01': runs.get('2027-01-01')}
    return info


def hm(m):
    m %= 1440
    return f'{m // 60:02d}:{m % 60:02d}'


def main():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from claim_realism import Table
    tab = Table(os.path.join(ROOT, 'data/transfer_times.json'))
    every = '--all' in sys.argv
    want = {}                         # leg key -> leg
    D = os.path.join(ROOT, 'out/claim/realism')
    for fn in sorted(os.listdir(D)):
        if not fn.endswith('.json') or not fn.startswith(('tight_', 'relaxed3_', 'fit_', 'real_')):
            continue
        it = json.load(open(os.path.join(D, fn), encoding='utf-8'))
        legs = it['legs']
        for n, tr in enumerate(it['transfers']):
            a, b = legs[n], legs[n + 1]
            ours = tab.get(tr['sid'], a['railway'].split('→')[-1], b['railway'].split('→')[0])
            if not (every or (tr['wait_min'] <= 3 if fn.startswith(('fit_', 'real_')) else tr['wait_min'] < ours)):
                continue
            for l in (a, b):
                k = f"{l['from']}|{hm(l['dep_abs'])}|{l['train']}|{l['to']}"
                want[k] = {'from': l['from'], 'to': l['to'], 'dep': hm(l['dep_abs']), 'arr': hm(l['arr_abs']),
                           'train': l['train'], 'railway': l['railway']}
    res = json.load(open(OUT, encoding='utf-8')) if os.path.exists(OUT) else {'legs': {}, 'stations': {}}
    codes = res['stations']
    top = get('index.html') or ''
    for code, name in re.findall(r'timetable/list(\d+)\.html"[^>]*>(.*?)</a>', top, flags=re.S):
        if txt(name):
            codes.setdefault(norm(txt(name)), code)
    # station codes known from pages already in the cache
    if os.path.isdir(CACHE):
        for fn in os.listdir(CACHE):
            if '__train__' in fn:
                t = parse_train(open(os.path.join(CACHE, fn), encoding='utf-8', errors='replace').read())
                for s in (t or {}).get('stops', []):
                    if s['code']:
                        codes.setdefault(s['name'], s['code'])
    todo = [k for k in sorted(want) if k not in res['legs'] or not res['legs'][k].get('found')]
    progress = True
    while todo and progress:
        progress, rest = False, []
        for k in todo:
            l = want[k]
            code = codes.get(norm(l['from']))
            if code is None:
                rest.append(k)
                continue
            lst = get(f'timetable/list{code}.html')
            if lst is None:
                res['legs'][k] = dict(l, found=False, why='no station page')
                continue
            h, m = int(l['dep'][:2]), int(l['dep'][3:])
            nums = set(l['train'].split(' ')[0].split('→'))
            found, cand_seen = None, []
            for line, direction, rel in parse_list(lst):
                page = get(rel)
                if page is None:
                    continue
                for trel in parse_tt(page, rel).get((h, m), []):
                    th = get(trel)
                    t = parse_train(th) if th else None
                    if not t:
                        continue
                    for s in t['stops']:
                        if s['code']:
                            codes.setdefault(s['name'], s['code'])
                    cand_seen.append('/'.join(t['numbers']))
                    names = [s['name'] for s in t['stops']]
                    if norm(l['from']) not in names or norm(l['to']) not in names:
                        continue
                    a = t['stops'][names.index(norm(l['from']))]
                    b = t['stops'][len(names) - 1 - names[::-1].index(norm(l['to']))]
                    for ci in range(len(a['cols'])):
                        ca = a['cols'][ci]
                        cb = b['cols'][ci] if ci < len(b['cols']) else {}
                        if ca.get('dep') != l['dep']:
                            continue
                        tb_ = cb.get('arr') or cb.get('dep')
                        num_ok = bool(nums & set(t['numbers']))
                        time_ok = tb_ == l['arr'] or (cb.get('arr') is None and cb.get('dep') is not None
                                                      and 0 <= (int(cb['dep'][:2]) * 60 + int(cb['dep'][3:])
                                                                - int(l['arr'][:2]) * 60 - int(l['arr'][3:])) <= 30)
                        if num_ok or time_ok:
                            found = dict(l, found=True, url=BASE + trel, jr_line=line, jr_direction=direction,
                                         jr_numbers=t['numbers'], jr_types=t['types'], jr_days=t['days'],
                                         number_match=num_ok, time_match=tb_ == l['arr'],
                                         jr_dep=ca.get('dep'), jr_arr=cb.get('arr'), jr_dep_at_to=cb.get('dep'),
                                         plat_from=ca.get('plat'), plat_to=cb.get('plat'), runs=t['runs'])
                            break
                    if found:
                        break
                if found:
                    break
            if found:
                res['legs'][k] = found
            else:
                res['legs'][k] = dict(l, found=False, why='no train at that minute matches', candidates=cand_seen)
            progress = True
            json.dump(res, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        todo = rest
    for k in todo:
        res['legs'][k] = dict(want[k], found=False, why='station code unknown')
    json.dump(res, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    got = [res['legs'][k] for k in want]
    print(f"legs wanted {len(want)}, found {sum(g.get('found', False) for g in got)}, requests {N_REQ[0]}")
    for g in got:
        if not g.get('found'):
            print('  NOT FOUND', g['from'], g['dep'], g['train'], '→', g['to'], g.get('why'), g.get('candidates', ''))


if __name__ == '__main__':
    sys.exit(main())
