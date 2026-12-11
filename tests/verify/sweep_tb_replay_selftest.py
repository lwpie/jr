#!/usr/bin/env python3
"""Mutation self-test of tests/verify/sweep_tb_replay.py: the replay must reject tampered copies of a headline
itinerary (so that 'no violation' on the real files means something).
Usage: .venv/bin/python -I tests/verify/sweep_tb_replay_selftest.py"""
import copy, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import sweep_tb_replay as RP  # noqa: E402


def main():
    it0 = json.load(open(os.path.join(ROOT, 'out/itineraries/turnback/opt_a-ends-tb_rev_0508.json'), encoding='utf-8'))
    route = json.load(open(os.path.join(ROOT, 'out/itineraries/turnback/routes/tbr_北小金_馬橋_f4327e0f.json'), encoding='utf-8'))
    raw = RP.Raw(os.path.join(ROOT, 'data/allnight_official.json'))
    tcfg = json.load(open(os.path.join(ROOT, 'data/transfer_times.json'), encoding='utf-8'))
    rules = json.load(open(os.path.join(ROOT, 'data/turnback_rules.json'), encoding='utf-8'))
    E, info = RP.replay(it0, route, raw, tcfg, rules)
    assert not E, E
    kj = next(i for i, l in enumerate(it0['legs']) if l.get('ltdexp'))
    # a regular Chuo rapid 東京 -> 新宿 that calls at 神田, leaving 東京 after the rider arrives there
    arr_tokyo = it0['legs'][kj - 1]['arr_abs']
    cand = []
    for tid, r in raw.rec.items():
        if r['railway'] == 'JR-East.ChuoRapid' and r['type'] != 'JR-East.LimitedExpress':
            st = r['stops']
            names = [s[0] for s in st]
            if '東京' in names and '新宿' in names and names.index('東京') < names.index('新宿') and '神田' in names:
                d = st[names.index('東京')][2]
                if d >= arr_tokyo + 4:
                    cand.append((d, tid, st[names.index('新宿')][1], r['number'], r['type']))
    d, tid, a, num, typ = min(cand)

    def m_time(it):
        it['legs'][5]['dep_abs'] += 1
        it['legs'][5]['dep'] = RP.hm(it['legs'][5]['dep_abs'])

    def m_train(it):
        it['legs'][7]['train_id'] = it['legs'][8]['train_id']

    def m_regular_through_kanda(it):          # both trains now call at 神田 -> 第160条の4 violated
        l = it['legs'][kj]
        l.update(train_id=tid, dep_abs=d, arr_abs=a, dep=RP.hm(d), arr=RP.hm(a), train=num, type=typ.split('.')[-1], ltdexp=False)
        it['ltdexp_legs'] = 0

    def m_ltd_no(it):
        it['flags']['ltdexp'] = 'no'

    def m_forbid(it):
        it['flags']['tb_overlap'] = 'forbid'

    def m_km(it):
        it['legs'][3]['km'] += 0.1

    def m_apex(it):
        it['turnbacks'][0]['apex'] = '神田'

    def m_drop_tb(it):
        it['turnbacks'].pop()

    def m_ridden(it):
        it['ridden_km'] = 1052.0

    def m_require(it):
        it['flags']['tb_require'] = ['160-2-1@東京']

    def m_grey(it):
        it['turnbacks'][0]['iid'] = 'oku-grey-m'

    def m_level(it):
        it['turnbacks'][0]['overlap_level'] = 1

    def m_transfer(it):                        # previous leg arrives 3 minutes later than the raw train
        it['transfers'][2]['wait_min'] += 1

    def m_allnight(it):                        # pretend the overnight station is not an all-night station
        raw.allnight.discard(it['overnight']['where'])
        it['flags']['night_wait_extra'] = [x for x in it['flags'].get('night_wait_extra') or []
                                           if x != it['overnight']['where']]

    def m_extra_undeclared(it):                # an overnight-wait extra station the policy file does not list
        it['flags']['night_wait_extra'] = ['大宮']

    tests = [('time +1 min', m_time, 'T1'), ('wrong train id', m_train, 'T1'),
             ('regular train calling at 神田 instead of かいじ', m_regular_through_kanda, 'P1'),
             ('ltdexp=no with a limited express', m_ltd_no, 'L1'), ('tb_overlap=forbid', m_forbid, 'W1'),
             ('leg km', m_km, 'K1'), ('claimed apex shortened', m_apex, 'W1'), ('claimed turn-back removed', m_drop_tb, 'W1'),
             ('ridden_km', m_ridden, 'K1'), ('tb_require not ridden as required', m_require, 'Q1'),
             ('grey instance under --turnback a', m_grey, 'W1'), ('overlap level', m_level, 'O1'),
             ('transfer wait field', m_transfer, 'X1'), ('overnight wait at a non-all-night station', m_allnight, 'N1'),
             ('night_wait_extra names a station not listed in data/night_wait_extra.json', m_extra_undeclared, 'N1')]
    bad = 0
    for name, fn, code in tests:
        it = copy.deepcopy(it0)
        A0 = set(raw.allnight)
        fn(it)
        E, _ = RP.replay(it, route, raw, tcfg, rules)
        raw.allnight = A0
        hit = any(e.startswith(code) for e in E)
        bad += not hit
        print(('  ok   ' if hit else '  FAIL ') + f'{name}: {len(E)} violation(s), expected {code}: {E[0][:110] if E else "-"}')
    print(f'{len(tests)} mutations, {bad} not detected')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
