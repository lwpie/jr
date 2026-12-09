#!/usr/bin/env python3
"""Claim check, realism part: classify every change of train of the itineraries in out/claim/realism/.

Classes (how the two trains are connected physically)
  A  same / cross-platform (both official platform numbers on one island, or the documented cases below)
  B  different platforms of one station: stairs / concourse / footbridge
  C  long walk: 東京 京葉線⇄anything, 武蔵小杉 南武線⇄横須賀線・湘南新宿ライン, 大宮 埼京・川越線(地下)⇄anything
Verdict by the minutes available (arrival -> departure in the public timetable)
  A: ok from 2 minutes
  B: 2 minutes = doubtful (a run with the right door, fails with any delay), 3 or more = ok (tight but done)
     exception: 上総一ノ宮 2番線→1番線 in 2 minutes = ok, a timed connection that Yahoo!乗換案内 offers
  C: 東京 京葉線: <= 7 impossible, 8-11 doubtful, >= 12 ok;  武蔵小杉: <= 3 impossible, 4-5 doubtful, >= 6 ok;
     大宮 埼京・川越線: <= 2 impossible, 3-4 doubtful, >= 5 ok
Evidence and sources are in out/claim/realism.md.  Platform numbers: data/work/claim/platforms.json (JR East's
timetable site, see src/claim_platforms.py).

Run:  .venv/bin/python -I src/claim_realism_classify.py   -> out/claim/realism/classified.json (+ a text summary)
"""
import json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.path.join(ROOT, 'out/claim/realism')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from claim_realism import Table

ISLANDS = {   # platform numbers that share one island (sources: Wikipedia 駅構造 / Jorudan / JR 構内図, see realism.md)
    '国分寺': ['1 2', '3 4'], '安房鴨川': ['2 3'], '成東': ['0 1', '2 3'], '上総湊': ['1 2'],
    '蘇我': ['1 2', '3 4', '5 6'], '川越': ['3 4', '5 6'], '上総一ノ宮': ['2 3'], '拝島': ['2 3', '4 5'],
    '高崎': ['2 4', '5 6', '7 8'], '松戸': ['1 2', '3 4', '5 6'],
    '新宿': ['1 2', '3 4', '5 6', '7 8', '9 10', '11 12', '13 14', '15 16'], '東京': ['3 4', '5 6', '7 8', '9 10'],
    '品川': ['3 4'], '立川': ['1 2', '3 4', '5 6', '7 8'], '横浜': ['3 4', '5 6', '7 8', '9 10'],
    '千葉': ['1 2', '3 4', '5 6', '7 8', '9 10'], '西船橋': ['1 2', '3 4', '9 10', '11 12'],
    '南浦和': ['1 2', '3 4'], '木更津': ['2 3'], '津田沼': ['1 2', '3 4', '5 6'],
}
LONG = [('東京', {'Keiyo'}, None, (7, 11)), ('武蔵小杉', {'Nambu'}, {'Yokosuka', 'ShonanShinjuku'}, (3, 5)),
        ('大宮', {'SaikyoKawagoe', 'Kawagoe'}, None, (2, 4))]


def hm(m):
    m %= 1440
    return f'{m // 60:02d}:{m % 60:02d}'


def same_island(sid, pa, pb):
    if pa is None or pb is None:
        return None
    for isl in ISLANDS.get(sid, []):
        s = set(isl.split())
        if pa in s and pb in s:
            return True
    return False if sid in ISLANDS else None


def classify(sid, ra, rb, wait, pa, pb):
    """-> (class, verdict, note)"""
    for s, A, B, (imp, dbt) in LONG:
        if s == sid and ((ra in A and (B is None or rb in B)) or (rb in A and (B is None or ra in B))) and ra != rb:
            v = 'impossible' if wait <= imp else 'doubtful' if wait <= dbt else 'ok'
            return 'C', v, 'long walk'
    si = same_island(sid, pa, pb)
    if si:
        return 'A', 'ok' if wait >= 2 else 'doubtful', f'{pa}番線→{pb}番線: one island'
    if sid == '川越' and ra == 'Kawagoe' and rb == 'SaikyoKawagoe' and pb in ('3', '4') and pa is None:
        return 'A', 'ok' if wait >= 2 else 'doubtful', (f'→{pb}番線; arrival platform not published, the arriving '
                                                        'train turns back from 4番線 (same island); Yahoo offers it')
    if sid == '田端' and {ra, rb} == {'KeihinTohokuNegishi', 'Yamanote'}:
        return 'A', 'ok' if wait >= 2 else 'doubtful', 'same direction 京浜東北線/山手線: one island (1・2 / 3・4番線)'
    if ra == rb and sid in ('土浦', '君津', '上総湊') and pa is None and pb is None:
        return 'A?', 'ok' if wait >= 2 else 'doubtful', 'same line, connecting trains; platforms not published'
    note = f'{pa or "?"}番線→{pb or "?"}番線' if (pa or pb) else 'platforms not published; different platforms by layout'
    if sid == '上総一ノ宮' and wait == 2 and (pa, pb) == ('2', '1'):
        return 'B', 'ok', note + ': footbridge, but a timed connection that Yahoo!乗換案内 offers'
    return 'B', 'ok' if wait >= 3 else 'doubtful', note


def main():
    tab = Table(os.path.join(ROOT, 'data/transfer_times.json'))
    pl = json.load(open(os.path.join(ROOT, 'data/work/claim/platforms.json'), encoding='utf-8'))['legs']
    out = {}
    for fn in sorted(os.listdir(D)):
        if not fn.endswith('.json') or not fn.startswith(('tight_', 'relaxed3_', 'fit_', 'real_')):
            continue
        it = json.load(open(os.path.join(D, fn), encoding='utf-8'))
        L, rows = it['legs'], []
        for n, tr in enumerate(it['transfers']):
            a, b = L[n], L[n + 1]
            ra, rb = a['railway'].split('→')[-1], b['railway'].split('→')[0]
            ka = f"{a['from']}|{hm(a['dep_abs'])}|{a['train']}|{a['to']}"
            kb = f"{b['from']}|{hm(b['dep_abs'])}|{b['train']}|{b['to']}"
            pa, pb = pl.get(ka, {}).get('plat_to'), pl.get(kb, {}).get('plat_from')
            cls, v, note = classify(tr['sid'], ra, rb, tr['wait_min'], pa, pb)
            rows.append({'n': n + 1, 'sid': tr['sid'], 'arr': tr['arrive'], 'dep': tr['depart'], 'wait': tr['wait_min'],
                         'ours': tab.get(tr['sid'], ra, rb), 'rail_in': ra, 'rail_out': rb, 'train_in': a['train'],
                         'train_out': b['train'], 'from': a['from'], 'to': b['to'], 'plat_in': pa, 'plat_out': pb,
                         'class': cls, 'verdict': v, 'note': note,
                         'runs_in': pl.get(ka, {}).get('runs'), 'runs_out': pl.get(kb, {}).get('runs'),
                         'jr_times_match': (pl.get(kb, {}).get('jr_dep') == hm(b['dep_abs'])) if kb in pl else None})
        cnt = {v: sum(r['verdict'] == v for r in rows) for v in ('impossible', 'doubtful', 'ok')}
        first = {v: next((r for r in rows if r['verdict'] == v), None) for v in ('impossible', 'doubtful')}
        out[fn[:-5]] = {'dep': it['start']['time'], 'arr': it['end']['time'], 'n_changes': len(rows), 'counts': cnt,
                        'below_ours': sum(r['wait'] < r['ours'] for r in rows),
                        'first_impossible': first['impossible'], 'first_doubtful': first['doubtful'], 'changes': rows}
        f = lambda r: '-' if r is None else f"{r['sid']} {r['arr'][-5:]}→{r['dep'][-5:]} ({r['wait']} min)"
        print(f"{fn[:-5]:24s} {it['start']['time'][-5:]}→{it['end']['time'][-5:]}  changes {len(rows):2d}  "
              f"impossible {cnt['impossible']}  doubtful {cnt['doubtful']}  ok {cnt['ok']}  below ours "
              f"{out[fn[:-5]]['below_ours']:2d} | first impossible: {f(first['impossible'])} | first doubtful: "
              f"{f(first['doubtful'])}")
    json.dump(out, open(os.path.join(D, 'classified.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    sys.exit(main())
