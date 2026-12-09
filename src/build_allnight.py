#!/usr/bin/env python3
"""Synthesise New-Year's-Eve all-night trains from a small hand-editable spec.

Reads  data/allnight_spec.json, data/parquet/tt_trains.parquet, data/parquet/tt_stops.parquet
Writes data/allnight_trains.json
Run:   .venv/bin/python -I src/build_allnight.py [spec.json] [out.json]

Spec: {"note":..., "calendar":"SaturdayHoliday",
       "services":[{"name":..., "template":{"railway":"JR-East.Yamanote","direction":"OuterLoop"},
                    "from":sid, "to":sid, "loop":bool (from==to: full loop), "laps":int (loop only, default 2),
                    "first_dep":"25:00", "last_dep":"28:30", "headway_min":12,
                    "type": optional train type (default "JR-East.Local")}],
       "extra_allnight_stations":[sid,...]}
Times "HH:MM" are clock times of the day-0 service day (25:00 = 01/01 01:00); output times are absolute
minutes since day-0 00:00.  For every service, a real late-evening LOCAL train of that railway/direction
covering the section is chosen as template; its stop-to-stop running and dwell times are copied and one
train is emitted per headway.  The all-night station set A = every sid served by those trains plus
extra_allnight_stations.
"""
import json, os, sys

import duckdb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PQ = os.path.join(ROOT, 'data/parquet')
SPEC = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'data/allnight_spec.json')
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(ROOT, 'data/allnight_trains.json')
LATE_LO, LATE_HI = 19 * 60, 24 * 60   # "late evening": template departure from `from` in [19:00, 24:00)


def pmin(s):
    h, m = s.split(':')
    return int(h) * 60 + int(m)


def hm(m):
    return f'{m // 60:02d}:{m % 60:02d}'


def load_candidates(con, railway, direction, calendar):
    rows = con.execute(f"""
        select t.train_id, t.type, s.seq, s.sid, s.arr_min, s.dep_min
        from '{PQ}/tt_trains.parquet' t join '{PQ}/tt_stops.parquet' s using (train_id)
        where t.railway = ? and t.direction = ? and t.calendar = ? and t.type = 'JR-East.Local'
        order by t.train_id, s.seq""", [railway, direction, calendar]).fetchall()
    trains = {}
    for tid, typ, seq, sid, a, d in rows:
        trains.setdefault(tid, []).append((sid, a, d))
    return trains


def section(stops, frm, to, loop, laps):
    """Return the list of (sid, arr, dep) of the section frm..to (relative times), or None."""
    sids = [s[0] for s in stops]
    if loop:
        if len(stops) < 3 or sids[0] != sids[-1] or frm not in sids[:-1]:
            return None
        ring = stops[:-1]                      # one lap without the closing stop
        lap_len = stops[-1][1] - stops[0][2] + (stops[0][2] - stops[0][1])
        k = sids.index(frm)
        seq = []
        for lap in range(laps):
            for j in range(len(ring)):
                idx = (k + j) % len(ring)
                off = lap * lap_len + (lap_len if idx < k else 0)
                sid, a, d = ring[idx]
                seq.append((sid, a + off, d + off))
        sid, a, d = ring[k]
        seq.append((sid, a + laps * lap_len, d + laps * lap_len))
        return seq
    if frm not in sids:
        return None
    i = sids.index(frm)
    if to not in sids[i + 1:]:
        return None
    j = sids.index(to, i + 1)
    return stops[i:j + 1]


def main():
    spec = json.load(open(SPEC, encoding='utf-8'))
    cal = spec.get('calendar', 'SaturdayHoliday')
    con = duckdb.connect()
    out_trains, A, info = [], set(spec.get('extra_allnight_stations', [])), []
    for si, sv in enumerate(spec['services']):
        rw, dr = sv['template']['railway'], sv['template']['direction']
        frm, to = sv['from'], sv['to']
        loop = bool(sv.get('loop', frm == to))
        laps = int(sv.get('laps', 2)) if loop else 1
        cands = load_candidates(con, rw, dr, cal)
        best = None
        for tid, stops in cands.items():
            sec = section(stops, frm, to, loop, laps)
            if sec is None:
                continue
            d0 = sec[0][2]
            late = LATE_LO <= d0 < LATE_HI
            key = (late, d0 if late else -abs(d0 - LATE_HI))
            if best is None or key > best[0]:
                best = (key, tid, sec)
        if best is None:
            raise SystemExit(f'service {sv["name"]}: no {cal} local train of {rw}/{dr} covers {frm}->{to}')
        _, tid, sec = best
        base = sec[0][2]
        rel = [(sid, a - base, d - base) for sid, a, d in sec]
        rel[0] = (rel[0][0], 0, 0)
        t0, t1, hw = pmin(sv['first_dep']), pmin(sv['last_dep']), int(sv['headway_min'])
        n = 0
        for k, dep in enumerate(range(t0, t1 + 1, hw)):
            stops = [{'sid': sid, 'arr': dep + a, 'dep': dep + d} for sid, a, d in rel]
            out_trains.append({
                'train_id': f'AllNight.{si}.{rw.split(".")[-1]}.{dr}.{k:03d}',
                'railway': rw, 'direction': dr, 'type': sv.get('type', 'JR-East.Local'),
                'number': f'N{si}{k:03d}', 'name': sv['name'], 'dest': rel[-1][0],
                'stops': stops})
            A.update(s['sid'] for s in stops)
            n += 1
        info.append({'service': sv['name'], 'template_train': tid, 'template_dep': hm(base),
                     'section_stops': len(rel), 'run_min': rel[-1][1], 'trains': n,
                     'first_dep': sv['first_dep'], 'last_dep': sv['last_dep'], 'headway_min': hw})
        print(f'{sv["name"]}: template {tid} (dep {hm(base)}), {len(rel)} stops, '
              f'{rel[-1][1]} min, {n} trains {sv["first_dep"]}-{sv["last_dep"]} every {hw} min')
    res = {'note': spec.get('note', ''), 'spec': os.path.relpath(SPEC, ROOT), 'calendar': cal,
           'services': info, 'allnight_stations': sorted(A), 'trains': out_trains}
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(f'{len(out_trains)} all-night trains, {len(A)} all-night stations -> {OUT}')


if __name__ == '__main__':
    main()
