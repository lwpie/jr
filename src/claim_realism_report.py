#!/usr/bin/env python3
"""Claim check, realism part: write out/claim/realism.md from the JSON results in out/claim/realism/.

Inputs (all produced by the other src/claim_realism*.py / claim_platforms.py scripts):
  out/claim/realism/classified.json   every change of every itinerary with class / verdict / platforms
  out/claim/realism/critical.json     which short changes each claimed pair needs
  out/claim/realism/floor.json        Pareto options and per-first-train arrivals under the transfer tables
  out/turnback.json                   our own published model for the same route and turn-backs
Run:  .venv/bin/python -I src/claim_realism_report.py
"""
import json, os, sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.path.join(ROOT, 'out/claim/realism')
JA = {'JobanLocal': '常磐線各駅停車', 'JobanRapid': '常磐線快速', 'Joban': '常磐線', 'KeihinTohokuNegishi': '京浜東北線',
      'Yamanote': '山手線', 'ShonanShinjuku': '湘南新宿ライン', 'SaikyoKawagoe': '埼京・川越線', 'ChuoRapid': '中央線快速',
      'ChuoSobuLocal': '総武線各駅停車', 'Musashino': '武蔵野線', 'SobuRapid': '総武快速線', 'Sobu': '総武本線',
      'Narita': '成田線', 'Togane': '東金線', 'Sotobo': '外房線', 'Uchibo': '内房線', 'Keiyo': '京葉線',
      'Tokaido': '東海道線', 'Nambu': '南武線', 'Yokosuka': '横須賀線', 'Sagami': '相模線', 'Yokohama': '横浜線',
      'Ome': '青梅線', 'Hachiko': '八高線', 'Kawagoe': '川越線(八高線直通)', 'Takasaki': '高崎線', 'Ryomo': '両毛線',
      'Mito': '水戸線', 'MusashinoKunitachiBranch': 'むさしの号'}
PRINTED = [('tight_rev_0634', 'Tight', '馬橋 → 北小金', '06:34', '13:08'), ('tight_rev_0826', 'Tight', '馬橋 → 北小金', '08:26', '17:51'),
           ('tight_rev_1053', 'Tight', '馬橋 → 北小金', '10:53', '18:21'), ('tight_fwd_0943', 'Tight', '北小金 → 馬橋', '09:43', '19:45'),
           ('tight_fwd_1148', 'Tight', '北小金 → 馬橋', '11:48', '20:36'), ('tight_fwd_1248', 'Tight', '北小金 → 馬橋', '12:48', '21:38'),
           ('tight_fwd_1529', 'Tight', '北小金 → 馬橋', '15:29', '22:53'),
           ('relaxed3_rev_0508', 'Relaxed', '馬橋 → 北小金', '05:08', '13:18'), ('relaxed3_rev_0616', 'Relaxed', '馬橋 → 北小金', '06:16', '16:41'),
           ('relaxed3_rev_1024', 'Relaxed', '馬橋 → 北小金', '10:24', '19:29'), ('relaxed3_fwd_0943', 'Relaxed', '北小金 → 馬橋', '09:43', '19:45'),
           ('relaxed3_fwd_1248', 'Relaxed', '北小金 → 馬橋', '12:48', '21:55'), ('relaxed3_fwd_1529', 'Relaxed', '北小金 → 馬橋', '15:29', '23:43')]
EVID = {   # station -> (layout / evidence, sources)
    ('東京', 'C'): ('京葉地下ホーム (京1–4番線) ⇄ 総武地下ホーム (1–4番線): platform centres 440 m apart in a straight line '
                  '(nearest points 346 m), both deep underground at opposite ends of the station. JR East: 「徒歩で10分〜15分ほど」; '
                  'Jorudan 標準乗換時間 13分 (moving walkway alone 約4分); Yahoo offers 19:07→19:23, skipping the 19:09 and '
                  '19:17 trains; riders’ logs: 9–11 min connections「小走りで…なんとか間に合うレベル」, some miss it', 'N02, J1, Jo1, Y, R'),
    ('武蔵小杉', 'C'): ('南武線 1・2番線 ⇄ 横須賀線・湘南新宿ライン 3・4番線: platform centres 374 m apart (nearest points 294 m), '
                    '連絡通路 with moving slopes. Guide: 「およそ5～6分程度」; Yahoo offers 20:41→20:57, skipping the 20:43 and '
                    'the 20:47 (6 min) trains', 'N02, W1, Y'),
    ('大宮', 'C'): ('埼京・川越線 地下ホーム 19–22番線 ⇄ 高崎線 6–9番線 (1F) via the 2F concourse; the trains of the plans use '
                  '20番線→8番線 and 6番線→21番線. Guide: 「最短でも５分程度」; Yahoo offers 06:08→06:26, skipping 06:10', 'JR, W2, Y, N02'),
    ('新宿', 'B'): ('埼京線・湘南新宿ライン 1–4番線, 中央線快速 上り 7・8 / 下り 11・12番線, 山手線 14・15番線: different islands, '
                  'concourse. Jorudan 標準乗換時間: 埼京線・湘南新宿ライン→中央線 4分, 中央線→山手線 3分; Yahoo offers 12:05着 (1番線) → '
                  '12:13発 (12番線), skipping 12:07', 'JR, Jo2, Y'),
    ('品川', 'B'): ('東海道線上り 6番線 → 山手線外回り 3番線; 山手線内回り 1番線 → 京浜東北線南行 5番線 / 東海道線下り 12番線: '
                  'different islands, concourse. Jorudan 標準乗換時間 3分', 'JR, Jo3'),
    ('上野', 'B'): ('常磐線快速 12番線 → 京浜東北線南行 4番線: four islands apart on the elevated level, over the concourse', 'JR'),
    ('日暮里', 'B'): ('山手線 10・11番線 ⇄ 常磐線 3・4番線: separate islands, overbridge. Jorudan 標準乗換時間 3分', 'Jo4'),
    ('東京', 'B'): ('常磐線 (上野東京ライン) 9・10番線 → 山手線内回り 4番線; 京浜東北線南行 6番線 → 山手線内回り 4番線; 山手線外回り 5番線 '
                  '→ 京浜東北線北行 3番線 / 山手線内回り 4番線: neighbouring islands, stairs. Jorudan 標準乗換時間 東海道線ホーム→山手線 4分',
                  'JR, Jo5'),
    ('横浜', 'B'): ('京浜東北線 3・4番線 ⇄ 横須賀線・湘南新宿ライン 9・10番線: three islands apart, underground passage. Yahoo offers '
                  '23:01着→23:07発 (6 min) and not the 23:05 arrival', 'JR, Y'),
    ('千葉', 'B'): ('総武本線 8・9番線 → 総武線各駅停車 1・2番線: over the 3F concourse. Yahoo offers 17:15→17:27, skipping 17:17', 'JR, Y'),
    ('武蔵浦和', 'B'): ('武蔵野線 1・2番線 ⇄ 埼京線 3–6番線: different levels, platform centres 119 m apart', 'JR, N02'),
    ('立川', 'B'): ('青梅線 1・2番線 / 中央線 3–6番線: different islands, 橋上 concourse (plans: 1→5, 3→5, 4→1番線)', 'JR'),
    ('西船橋', 'B'): ('武蔵野線 9–12番線 (高架) ⇄ 総武線各駅停車 1–4番線: different levels. Yahoo offers 10:10→10:17, skipping 10:12', 'JR, Y'),
    ('西国分寺', 'B'): ('中央線 1・2番線 ⇄ 武蔵野線 3・4番線 (upper level, crossing): direct stairs', 'N02'),
    ('南浦和', 'B'): ('京浜東北線 1–4番線 ⇄ 武蔵野線 5・6番線 (upper level): stairs', 'JR'),
    ('拝島', 'B'): ('青梅線 2・3番線 / 八高線 4・5番線: two islands, 橋上駅舎. Yahoo offers 04:59→05:30, skipping the 05:01 train', 'JR, Wk, Y'),
    ('高崎', 'B'): ('islands 2・4 / 5・6 / 7・8番線, 橋上駅舎; plans: 両毛線 5–7番線 → 高崎線 2・4番線, 高崎線 2番線 → 両毛線 7番線. '
                  'Yahoo offers 07:50→08:07, skipping the 07:52 train', 'JR, Wk, Y'),
    ('松戸', 'B'): ('islands 1・2 / 3・4 / 5・6番線; plans: 6→3番線, 1→4番線. Yahoo offers 20:30→20:41, skipping the 20:32 train', 'JR, Wk, Y'),
    ('上総一ノ宮', 'B'): ('1番線 (単式) / 2・3番線 (島式), footbridge; the 2-minute change 2番線→1番線 (14:31→14:33) is a timed '
                      'connection that Yahoo offers', 'JR, Wk, Y'),
    ('安房鴨川', 'A'): ('2・3番線 are one island (外房線 3番線 → 内房線 2番線); Yahoo offers 19:09→19:11', 'JR, Wk, Y'),
    ('国分寺', 'A'): ('1・2番線 and 3・4番線 are islands: 特快 ⇄ 快速 of one direction across the platform', 'JR'),
    ('成東', 'A'): ('東金線 0番線 is a notch of the 1番線 platform (総武本線 銚子方面 from 1番線): same platform; a rider’s log has a '
                  '1-minute change here. Yahoo did not show the 14:40→14:42 connection', 'JR, Wk, R'),
    ('川越', 'A'): ('3・4番線 are one island; the 大宮 trains leave from 3番線, the arrival platform of the 八高線 train is not '
                  'published but the next 八高線 departure after each arrival leaves from 4番線; Yahoo offers 05:46→05:48 and '
                  '06:17→06:19. The 3-minute change 08:42→08:45 leaves from 5番線 (other island)', 'JR, Y, R'),
    ('蘇我', 'B'): ('islands 1・2 / 3・4 / 5・6番線; plan: 内房線 1番線 → 京葉線 4番線 (stairs). 京葉線 5番線 → 内房線 6番線 is cross-platform', 'JR, Wk'),
    ('大崎', 'B'): ('山手線 1–4番線 ⇄ 埼京線・湘南新宿ライン 5–8番線: different islands, concourse', 'JR'),
    ('大網', 'B'): ('東金線 3・4番線 and 外房線 1・2番線 form a V, platform centres 76 m apart', 'JR, N02'),
}
DEFAULT_B = ('different platforms / islands of one station (stairs or concourse); platform numbers not all published', 'JR')
SOURCES = [
    ('JR', 'JR East timetable site, edition 2612 (December 2026): station timetables and train pages with platform numbers (番線) '
           'and the calendar of running days, e.g. https://timetables.jreast.co.jp/timetable/list0866.html (新宿). '
           'Looked up by src/claim_platforms.py for 275 legs: all found, train numbers and times equal to our data, all '
           'running on 12/31 and 1/1. Result: data/work/claim/platforms.json'),
    ('J1', 'JR East (JRE MALL Media) 「東京駅から舞浜駅の乗換案内」 (updated 2024-11-20): 「在来線や新幹線の東京駅から京葉線の東京駅までの移動は、'
           '徒歩で10分〜15分ほどを要します。」 https://media.jreast.co.jp/articles/905'),
    ('Jo1', 'Jorudan 東京駅乗換道順ガイド【京葉線・武蔵野線－横須賀線・総武線快速】: 「標準乗換時間13分」, 「動く歩道を直進 (約4分)」 '
            'https://mb.jorudan.co.jp/os/noritxt/tokyo/keiyo_line-yokosuka_line.html (same value in the opposite direction)'),
    ('Jo2', 'Jorudan 新宿駅乗換道順ガイド: 【埼京線・湘南新宿ライン－中央線】「標準乗換時間4分」, 【中央線－山手線】「標準乗換時間3分」 '
            'https://mb.jorudan.co.jp/os/noritxt/shinjuku/st.html'),
    ('Jo3', 'Jorudan 品川駅乗換道順ガイド: 【東海道本線－山手線】「標準乗換時間3分」; 【山手線－京浜東北線】 内回り[1番線]⇒横浜方面[5番線] '
            '「標準乗換時間3分」, 外回り[3番線]⇒大宮方面[4番線] 1分 https://mb.jorudan.co.jp/os/noritxt/shinagawa/st.html'),
    ('Jo4', 'Jorudan 日暮里駅乗換道順ガイド【山手線－常磐線】「標準乗換時間3分」 https://mb.jorudan.co.jp/os/noritxt/nippori/st.html'),
    ('Jo5', 'Jorudan 東京駅乗換道順ガイド【東海道本線－山手線】「標準乗換時間4分」 https://mb.jorudan.co.jp/os/noritxt/tokyo/st.html'),
    ('W1', '乗り換えルート案内 (個人サイト) 【武蔵小杉駅】南武線から横須賀線への乗り換えルート: 「横須賀線ホームまでの所要時間はおよそ５～６分程度です。」 '
           'https://wadattsu261.com/?p=165799'),
    ('W2', '同 【JR大宮駅】高崎線・湘南新宿ラインから埼京・川越線への乗り換えルート: 「最短でも５分程度掛かります」 '
           'https://wadattsu261.com/content/omiya-takasaki-shonanshinjukuline-saikyo-kawagoe-transfer-information/'),
    ('Y', 'Yahoo!乗換案内 route searches for 2026-12-31 / 2027-01-01 with standard settings (transit.yahoo.co.jp), one per change, '
          'between the stations next to the transfer station, so that the planner has to change there: it shows whether the '
          'planner offers the 2-minute connection of the plan or a later train'),
    ('N02', '国土数値情報 鉄道データ N02-25, Station layer (platform line segments per line × station): straight-line distance between '
            'the platforms of two lines (research/samples/n02_25_station_jreast.parquet; research/data_sources.md)'),
    ('Wk', 'Japanese Wikipedia, 駅構造 of 上総一ノ宮駅, 拝島駅, 高崎駅, 松戸駅, 上総湊駅, 安房鴨川駅, 成東駅, 蘇我駅 (which platform numbers '
           'share an island, how platforms are connected)'),
    ('R', 'Project research notes research/itineraries.md §5 and §8 (riders’ logs of the 北小金–馬橋 trip): 東京駅 京葉地下→総武地下 '
          '「11分で乗り換えでしたが、小走りで向かってなんとか間に合うレベル。ここで乗り換えに失敗し遅れをとる方がちらほら」 and 接続 9～11 分; '
          '成東 1 分 (同一ホーム); 川越 同一ホーム 3 分; 品川 3 分, 赤羽 2 分, 鶴見 2 分 made; its conclusion: per-station minimum transfer times '
          'instead of one global value. Also 乗りものニュース 2024-12-30 (京葉線ホーム 約600 m, 時刻表の標準 20分 from the Shinkansen) '
          'https://trafficnews.jp/post/135902'),
]


def ja(r):
    return JA.get(r, r)


def t5(s):
    return s[-5:]


def main():
    C = json.load(open(os.path.join(D, 'classified.json'), encoding='utf-8'))
    K = json.load(open(os.path.join(D, 'critical.json'), encoding='utf-8'))
    FL = json.load(open(os.path.join(D, 'floor.json'), encoding='utf-8'))['results']
    TB = json.load(open(os.path.join(ROOT, 'out/turnback.json'), encoding='utf-8'))['ridden']['a-ends-no']['best']
    o = []
    w = o.append

    # ---------------------------------------------------------------- distinct changes of the 13 printed plans
    grp = {}
    for stem, *_ in PRINTED:
        for r in C[stem]['changes']:
            if r['wait'] >= r['ours']:
                continue
            g = grp.setdefault((r['sid'], r['rail_in'], r['rail_out']),
                               {'ours': r['ours'], 'class': Counter(), 'waits': {}, 'plats': Counter(), 'plans': set(),
                                'dirs': set()})
            g['class'][r['class']] += 1
            g['waits'].setdefault(r['wait'], Counter())[r['verdict']] += 1
            g['plats'][f"{r['plat_in'] or '?'}→{r['plat_out'] or '?'}"] += 1
            g['plans'].add(stem)
            g['dirs'].add(f"{r['from']}→·→{r['to']}")
    order = {'C': 0, 'B': 1, 'A': 2, 'A?': 3}
    rows = sorted(grp.items(), key=lambda kv: (order[kv[1]['class'].most_common(1)[0][0]],
                                               min(kv[1]['waits']) - kv[1]['ours'], kv[0]))
    n_inst = sum(sum(c.values()) for g in grp.values() for c in g['waits'].values())
    tot = Counter()
    for stem, *_ in PRINTED:
        for r in C[stem]['changes']:
            tot[r['verdict']] += 1
    all_changes = sum(C[s]['n_changes'] for s, *_ in PRINTED)

    # ---------------------------------------------------------------- text
    w('# Claim check — could a person make the changes behind the claimed options?')
    w('')
    w('Generated by `src/claim_realism_report.py` from the results in `out/claim/realism/` (see “Files” at the end). '
      'Route and assumptions throughout: `out/routes/mf002.json` with the turn-backs 日暮里⇄東京 (160-2-1@東京) and 代々木⇄新宿 '
      '(160-4-yoyogi@新宿), 1048.1 km ridden, ordinary trains only, our timetable (SaturdayHoliday, 12/31 → 1/1) and '
      'overnight rule. “Tight” = every change of train 2 minutes, which reproduces the seven claimed Tight pairs exactly.')
    w('')
    w('## 1. Bottom line')
    w('')
    w('- **The printed 2-minute itineraries cannot be ridden as printed.** Six of the seven contain a change that is '
      'physically impossible in the minutes given (東京 京葉線⇄総武快速線 in 2–6 minutes, 武蔵小杉 南武線⇄横須賀線 in 2–3 minutes, '
      '大宮 埼京線地下ホーム→高崎線 in 2 minutes), and each of the seven has 3–5 further doubtful changes, nearly all of them '
      '2-minute changes between different platforms (§5.1).')
    w('- **Most of those short changes are not needed, though.** An earliest-arrival search takes the first possible train '
      'everywhere, also where a later train reaches the same final arrival. With the three long walks given their real '
      'walking times and every other change still 2 minutes, all seven Tight pairs come out unchanged (table WALK2 in §6). '
      'What decides each pair is a handful of specific 2-minute changes (§5).')
    w('- **Tight row, judged by what each pair really needs:** 3 of 7 pairs are rideable by a fit rider when every train '
      'is on time (馬橋 08:26→17:51, 北小金 09:43→19:45, 北小金 12:48→21:38; the first two also with 4 minutes at the larger '
      'stations); 4 are not (馬橋 06:34→13:08 and 10:53→18:21, 北小金 11:48→20:36 and 15:29→22:53): each needs at least one '
      '2-minute change between different islands, which Yahoo!乗換案内 does not offer either. The nearest rideable versions '
      'are 馬橋 06:25→13:18, 馬橋 10:34→18:21, 北小金 11:48→20:46, 北小金 15:29→23:25.')
    w('- **Relaxed row:** it is not “3 minutes everywhere” (that gives 馬橋 05:08→15:11, 06:25→16:11; 北小金 11:48→20:46, '
      '15:29→23:25), but all six claimed pairs are rideable by a fit rider on time: five hold with every change at least '
      '3 minutes and the long walks at walking pace (two of them are later than necessary), and 馬橋 05:08→13:18 needs '
      'one 2-minute cross-platform change at 川越.')
    w('- **“Rideable” here means no margin at all.** Every one of these plans has 5–14 changes below the minimum of our own '
      'table; one late train or one crowded staircase on New Year’s Eve costs between 10 minutes and several hours, or the '
      'trip. Our '
      'published model for the same route gives 馬橋 05:08→15:21 / 06:05→17:21 / 09:25→19:40 and 北小金 09:43→20:06 / '
      '10:30→21:55 / 15:29→24:00 (§7).')
    w('')
    w('## 2. What was done')
    w('')
    w('1. The 13 itineraries were generated with `schedule.py plan` (7 Tight pairs with `--default-transfer 2`, the 6 Relaxed '
      'first departures with `--default-transfer 3`, both on the empty table `data/work/claim/uniform_transfers.json`): '
      '`out/claim/realism/tight_*.json`, `relaxed3_*.json`.')
    w(f'2. Every change of train was extracted ({all_changes} changes in the 13 plans; {n_inst} of them, {len(grp)} distinct '
      'station × line pairs, have fewer minutes than `data/transfer_times.json` asks) and the official platform numbers '
      'of both trains were read from JR East’s timetable site (`src/claim_platforms.py`).')
    w('3. Each change was put into one of three classes and judged by the minutes available (§3, §4).')
    w('4. Because a printed short change is not necessarily a needed one, the search was repeated per claimed pair with '
      'realistic minimum times, to find the short changes the pair cannot do without (`src/claim_realism_critical.py`, §5), '
      'and with seven whole tables (`src/claim_realism_floor.py`, §6).')
    w('')
    w('How our own table was derived: `research/itineraries.md` collects riders’ logs of this trip (§5 “错过换乘与险情”, §8) '
      'and concludes that minimum transfer times should be set per station, because 1–3 minute changes were made at '
      'same-platform or small stations (川越 3 分, 品川 3 分, 赤羽 2 分, 鶴見 2 分) while 東京駅 京葉⇄総武地下 needs about 10 minutes '
      'and 小山 5 minutes already means running. `research/data_sources.md` has no transfer times; it documents the N02 '
      'platform geometry used below. `data/transfer_times.json`: default 4, larger stations 5, 大宮 7, 東京 京葉線 18, '
      '東京 総武快速線 10, 武蔵小杉 南武線⇄横須賀線 10.')
    w('')
    w('## 3. Classes and thresholds')
    w('')
    w('| class | what it is | verdict by minutes available |')
    w('|---|---|---|')
    w('| A | same or cross-platform: both official platform numbers on one island (or the documented cases 川越, 田端) | '
      '2 minutes or more: possible |')
    w('| B | different platforms of one station: stairs, concourse or footbridge | 2 minutes: **doubtful** (a run with the '
      'right door, lost with any delay; the planner does not offer it); 3 minutes or more: possible, tight, done by riders. '
      'Exception: 上総一ノ宮 2番線→1番線 in 2 minutes counts as possible (timed connection that Yahoo offers) |')
    w('| C | long walk | 東京 京葉線: ≤ 7 **impossible**, 8–11 doubtful, ≥ 12 possible. 武蔵小杉 南武線⇄横須賀線・湘南新宿ライン: '
      '≤ 3 impossible, 4–5 doubtful, ≥ 6 possible. 大宮 埼京・川越線: ≤ 2 impossible, 3–4 doubtful, ≥ 5 possible |')
    w('')
    w('The minutes are differences of public timetable times, which are whole minutes: a “2-minute” change is a window of '
      'roughly 1½ to 3 minutes door to door. At through stations the public timetable gives only the departure time of '
      'the arriving train, so the real window is up to a minute longer there.')
    w('')
    w('Confidence in “impossible”:')
    w('')
    w('| change | minutes in the plans | confidence | why |')
    w('|---|---|---|---|')
    w('| 東京 京葉線 ⇄ 総武快速線 | 2, 3, 4 | certain | 440 m between platform centres plus about ten levels of escalators; '
      'the moving walkway alone is about 4 minutes |')
    w('| 東京 京葉線 ⇄ 総武快速線 | 6, 7 | high (about 90%) | riders who had 9–11 minutes describe a trot that some miss; '
      '6–7 minutes would need a sprint on a clear path, not available on 12/31 or 1/1 |')
    w('| 武蔵小杉 南武線 ⇄ 横須賀線・湘南新宿ライン | 2 | certain | 300–370 m in a straight line between the platforms |')
    w('| 武蔵小杉 南武線 ⇄ 横須賀線・湘南新宿ライン | 3 | high (about 90%) | walking time 5–6 minutes; Yahoo does not offer a '
      '6-minute connection here |')
    w('| 大宮 埼京・川越線 20番線 → 高崎線 8番線 | 2 | high (about 90%) | basement → 2F concourse → 1F platform, 「最短でも５分程度」; '
      'Yahoo skips it |')
    w('')
    w('## 4. The changes below our table, classified')
    w('')
    w(f'All {len(grp)} distinct changes (station, arriving line → departing line) of the 13 printed plans that have fewer '
      'minutes than our table asks. “minutes” lists every value that occurs with its verdict; “platforms” are the official '
      'ones of the trains in the plans (`?` = not published for that stop).')
    w('')
    w('| class | station | change | minutes in the plans → verdict | ours | platforms |')
    w('|---|---|---|---|---:|---|')
    seen_ev = []
    for (sid, ra, rb), g in rows:
        cls = g['class'].most_common(1)[0][0]
        mins = '; '.join(f"{k}: {'/'.join(sorted(v))}" for k, v in sorted(g['waits'].items())).replace('ok', 'possible')
        plats = ', '.join(p for p, _ in g['plats'].most_common(4))
        w(f"| {cls} | {sid} | {ja(ra)} → {ja(rb)} | {mins} | {g['ours']} | {plats} |")
        key = (sid, cls[0]) if (sid, cls[0]) in EVID else (sid, 'B') if (sid, 'B') in EVID else None
        if key and key not in seen_ev:
            seen_ev.append(key)
    w('')
    w('Stations without an entry in the evidence list below (八王子, 川崎, 橋本, 茅ケ崎, 神田, 秋葉原, 錦糸町, 赤羽, 津田沼, 船橋, 君津, '
      '木更津, 土浦) are class B by their layout (separate islands or levels, 橋上 concourse or footbridge); in the plans they '
      'have 3 minutes or more, except 神田 中央線→山手線 and 錦糸町 各駅停車→快速 with 2 minutes once each.')
    w('')
    w('Evidence by station (sources at the end):')
    w('')
    for key in seen_ev:
        ev = EVID[key]
        w(f'- **{key[0]}** ({key[1]}) — {ev[0]}. [{ev[1]}]')
    w('')
    w(f'Over all {all_changes} changes of the 13 printed plans: {tot["impossible"]} impossible, {tot["doubtful"]} doubtful, '
      f'{tot["ok"]} possible.')
    w('')
    w('Timed connections among them (JR lets the two trains meet; platform evidence above): 国分寺 特快→快速 (2番線→1番線, '
      '08:11→08:13 and 12:25→12:27), 安房鴨川 外房線→内房線 (3番線→2番線, 19:09→19:11), 成東 東金線→総武本線 (0番線→1番線, '
      '14:40→14:42), 川越 八高線直通→埼京線快速 (→3番線, 05:46→05:48), 上総一ノ宮 快速→普通 (2番線→1番線 over the footbridge, '
      '14:31→14:33). These are the 2-minute changes a rider can count on when the trains are on time.')
    w('')

    # ---------------------------------------------------------------- per printed plan
    w('## 5. Per plan')
    w('')
    w('### 5.1 The itineraries as printed')
    w('')
    w('| row | direction | engine result | claimed | changes | impossible | doubtful | possible | below our table | '
      'first impossible change | first doubtful change |')
    w('|---|---|---|---|---:|---:|---:|---:|---:|---|---|')
    f = lambda r: '—' if r is None else (f"{r['arr'][:5]} {r['sid']} {t5(r['arr'])}→{t5(r['dep'])} ({r['wait']} min, "
                                         f"{ja(r['rail_in'])}→{ja(r['rail_out'])})")
    for stem, row, direction, d, a in PRINTED:
        c = C[stem]
        got = f"{t5(c['dep'])}→{t5(c['arr'])}"
        w(f"| {row} | {direction} | {got} | {d}→{a} | {c['n_changes']} | {c['counts']['impossible']} | "
          f"{c['counts']['doubtful']} | {c['counts']['ok']} | {c['below_ours']} | {f(c['first_impossible'])} | "
          f"{f(c['first_doubtful'])} |")
    w('')
    w('“Where the plan breaks” is the earlier of the last two columns. Counted over the seven Tight plans: '
      + ', '.join(f"{n} {v.replace('ok', 'possible')}" for v, n in sorted(Counter(r['verdict'] for s, row, *_ in PRINTED if row == 'Tight'
                                                         for r in C[s]['changes']).items()))
      + '; over the six 3-minute plans: '
      + ', '.join(f"{n} {v.replace('ok', 'possible')}" for v, n in sorted(Counter(r['verdict'] for s, row, *_ in PRINTED if row == 'Relaxed'
                                                         for r in C[s]['changes']).items())) + '.')
    w('')
    w('The Relaxed rows here are the plans of “every change 3 minutes” for the claimed first departures; three of them '
      'arrive at a different time than claimed (05:08→15:11, 06:16→16:11, 15:29→23:25 against 13:18, 16:41, 23:43), and '
      '12:48→21:38 is earlier than the claimed 21:55. Their impossible changes are again the long walks (東京 4–7 minutes, '
      '武蔵小杉 3 minutes).')
    w('')
    w('### 5.2 What each claimed pair really needs')
    w('')
    w('Per claimed pair, the search was repeated boarding the claimed first train, with 3 minutes for every change and '
      '12 / 6 / 5 minutes for the long walks at 東京 京葉線 / 武蔵小杉 / 大宮, and each station was allowed to go back to '
      '2 minutes only if the claimed arrival is lost otherwise. The changes listed are therefore the ones the pair '
      'cannot do without (one minimal set; itineraries in `out/claim/realism/fit_*.json`).')
    w('')
    w('| row | direction | claimed | needed changes under 3 minutes (platforms) | arrival if they are not made | verdict |')
    w('|---|---|---|---|---|---|')
    VERD = {
        ('tight', 'rev', '06:34'): ('上野 07:01→07:03 常磐線快速 12番線 → 京浜東北線 4番線 (B, doubtful); 拝島 04:59→05:01 青梅線 2番線 → '
                                    '八高線 4番線 (B, doubtful); 高崎 07:50→07:52 高崎線 2番線 → 両毛線 7番線 (B, doubtful; the '
                                    'alternative is 大宮 06:08→06:10, impossible); 上総一ノ宮 14:31→14:33 (timed); 川越 05:46→05:48 (A)',
                                    '上野 missed: 17:51. 上野 made, 拝島 or 高崎 missed: 13:18',
                                    '**computationally right, not rideable**: three 2-minute changes between different '
                                    'islands, none offered by Yahoo. Rideable neighbour: 06:25→13:18'),
        ('tight', 'rev', '08:26'): ('安房鴨川 19:09→19:11 外房線 3番線 → 内房線 2番線 (A, timed)', '18:21',
                                    '**rideable as computed** by a fit rider on time; every other change can have 3 minutes '
                                    'or more (4 at the larger stations) and the long walks 9–15 minutes'),
        ('tight', 'rev', '10:53'): ('新宿 12:05→12:07 埼京線 1番線 → 中央線特快 12番線 (B, doubtful; Jorudan 4 min, Yahoo takes '
                                    'the 12:13); 国分寺 12:25→12:27 (A); 田端 11:45→11:47 (A)',
                                    'no itinerary at all (the trip cannot be completed from this departure)',
                                    '**computationally right, not rideable**: the whole trip hangs on one 2-minute change '
                                    'across 新宿. Last rideable departure: 10:34→18:21'),
        ('tight', 'fwd', '09:43'): ('none', '—', '**rideable as computed** with 3 minutes or more everywhere, also with 4 '
                                    'at the larger stations'),
        ('tight', 'fwd', '11:48'): ('松戸 20:30→20:32 常磐線快速 1番線 → 各駅停車 4番線 (B, doubtful; Yahoo takes the 20:41); '
                                    '上総湊 08:58→09:00 (A)', '20:46',
                                    '**10 minutes too early**: realistic arrival 20:46'),
        ('tight', 'fwd', '12:48'): ('none', '—', '**rideable as computed** with 3 minutes or more everywhere (eight changes '
                                    'of exactly 3 minutes; with 4 at the larger stations 21:55)'),
        ('tight', 'fwd', '15:29'): ('大崎 07:53→07:55 山手線 → 湘南新宿ライン 8番線, 新宿 08:08→08:10 湘南新宿ライン 4番線 → 中央線快速 8番線, '
                                    '秋葉原 08:28→08:30 京浜東北線 → 総武線各駅停車 (three B, doubtful, in a row; the printed '
                                    'alternative is 武蔵小杉 in 2 and 東京 in 3 minutes, impossible); 蘇我 09:45→09:47 (A), '
                                    '成東 14:40→14:42 (A)', '23:25',
                                    '**computationally right, not rideable**: realistic arrival 23:25'),
        ('relaxed', 'rev', '05:08'): ('川越 06:17→06:19 八高線直通 → 埼京線快速 3番線 (A)', '15:11',
                                      '**rideable**, but not under a 3-minute rule: with 3 minutes everywhere this train '
                                      'gives 15:11'),
        ('relaxed', 'rev', '06:16'): ('none', '—', '**rideable**; equals “3 minutes everywhere, long walks 13 / 6 / 5” exactly. '
                                      'With the cross-platform connections a fit rider reaches 13:18 from this train'),
        ('relaxed', 'rev', '10:24'): ('none', '—', '**rideable** with 3 minutes or more everywhere (18:21 with the '
                                      'cross-platform connections)'),
        ('relaxed', 'fwd', '09:43'): ('none', '—', '**rideable** with 3 minutes or more everywhere'),
        ('relaxed', 'fwd', '12:48'): ('none', '—', '**rideable**, 17 minutes later than needed (3 minutes everywhere gives 21:38)'),
        ('relaxed', 'fwd', '15:29'): ('none', '—', '**rideable**, 18 minutes later than needed (3 minutes everywhere gives 23:25)'),
    }
    for p in K['pairs']:
        direction = '馬橋 → 北小金' if p['dir'] == 'rev' else '北小金 → 馬橋'
        v = VERD[(p['set'], p['dir'], p['dep'])]
        w(f"| {p['set'].capitalize()} | {direction} | {p['dep']}→{p['claimed_arr']} | {v[0]} | {v[1]} | {v[2]} |")
    w('')
    w('Machine result behind this table (`out/claim/realism/critical.json`): units left under their realistic value, '
      '“alone” = losing the arrival even when every other change is 2 minutes.')
    w('')
    w('| row | dir | claimed | critical units (max minutes that still work) |')
    w('|---|---|---|---|')
    for p in K['pairs']:
        cr = ', '.join(f"{c['unit']} ≤ {c['max_minutes_that_still_work']}{' (alone)' if c['critical_on_its_own'] else ''}"
                       for c in p.get('critical', [])) or 'none'
        w(f"| {p['set']} | {p['dir']} | {p['dep']}→{p['claimed_arr']} | {cr} |")
    w('')

    # ---------------------------------------------------------------- tables
    w('## 6. The same first trains under seven transfer tables')
    w('')
    w('Earliest arrival on 1/1 when boarding exactly the claimed first train (`out/claim/realism/floor.json`).')
    w('')
    names = [('U2', 'every change 2 (= Tight)'), ('WALK2', '2, long walks 13 / 6 / 5'), ('U3', 'every change 3'),
             ('U3L', '3, long walks 13 / 6 / 5'), ('REAL', 'fit rider, on time'),
             ('REAL4', 'REAL, 4 at the larger stations'), ('OURS', 'our table (default 4)')]
    w('| direction | first train | ' + ' | '.join(f'{n}<br>{d}' for n, d in names) + ' |')
    w('|---|---|' + '---|' * len(names))
    for dr, direction in (('rev', '馬橋 → 北小金'), ('fwd', '北小金 → 馬橋')):
        deps = list(FL[f'{dr}:U2']['boarding_exactly'])
        for d in deps:
            cells = []
            for n, _ in names:
                a = FL[f'{dr}:{n}']['boarding_exactly'].get(d)
                cells.append('no itinerary' if a is None else a.replace('00:00 (+2d)', '24:00'))
            w(f'| {direction} | {d} | ' + ' | '.join(cells) + ' |')
    w('')
    w('Pareto options (latest first departure per arrival) and number of feasible first departures 04:00–16:00:')
    w('')
    w('| table | 馬橋 → 北小金 | feasible | 北小金 → 馬橋 | feasible |')
    w('|---|---|---:|---|---:|')
    for n, dsc in names:
        r, fw = FL[f'rev:{n}'], FL[f'fwd:{n}']
        pp = lambda x: ' · '.join(f'{d}→{a}'.replace('00:00 (+2d)', '24:00') for d, a in x['pareto'])
        w(f"| {n} ({dsc}) | {pp(r)} | {r['n_feasible']}/{r['n_tried']} | {pp(fw)} | {fw['n_feasible']}/{fw['n_tried']} |")
    w('')
    w('- REAL = 3 minutes between platforms; 2 minutes at 上総一ノ宮, 川越, 安房鴨川, 成東, 国分寺, 上総湊, 田端 (the same- / '
      'cross-platform and timed connections of §4); 東京 京葉線 12, 武蔵小杉 6, 大宮 埼京・川越線 5 '
      '(`data/work/claim/real_transfers.json`). Every change of the REAL itineraries (`out/claim/realism/real_*.json`) was '
      'classified again with the official platforms: none is doubtful or impossible.')
    w('- REAL4 = REAL with 4 minutes at the stations that have 5 or more in our table (新宿, 品川, 横浜, 千葉, 立川, 八王子, 橋本, '
      '日暮里, 南浦和, 武蔵浦和, 川崎, 高崎, 大宮, 小山, 新松戸, 浜川崎) and at 東京 and 上野.')
    w('- WALK2 equals U2 in every cell: the impossible long walks of the printed plans are avoidable. The whole difference '
      'between U2 and REAL comes from 2-minute changes between different islands (上野, 拝島, 高崎, 新宿, 松戸, 大崎, 秋葉原).')
    w('- REAL is an upper bound on what can be ridden, not a recommendation. Its plans still depend on 2-minute '
      'connections: 馬橋 06:25→13:18 becomes 16:41 if 上総一ノ宮 14:31→14:33 fails and 15:11 if 川越 06:17→06:19 fails; '
      '馬橋 08:26→17:51 becomes 18:21 without 安房鴨川; 馬橋 10:34→18:21 has no itinerary without the cross-platform change '
      'at 国分寺 12:25→12:27; 北小金 11:48→20:46 becomes 21:38 without 上総湊 08:58→09:00.')
    w('')

    # ---------------------------------------------------------------- our own model
    w('## 7. Context: our own model for the same route and turn-backs')
    w('')
    w('From `out/turnback.json` (ridden → a-ends-no → best; `data/transfer_times.json`, default 4):')
    w('')
    w('| direction | feasible first departures | first – last | arrivals (number of departures) | Pareto |')
    w('|---|---:|---|---|---|')
    for k, direction in (('rev', '馬橋 → 北小金'), ('fwd', '北小金 → 馬橋')):
        Dp = TB['departures'][k]
        arr = Counter(x['arr'] for x in Dp['departures'])
        fa = lambda s: '24:00' if s.endswith('01/02 00:00') else t5(s)
        w(f"| {direction} | {Dp['n_feasible_departures']} of {Dp['n_departures_tried']} | "
          f"{t5(Dp['departures'][0]['dep'])} – {t5(Dp['departures'][-1]['dep'])} | "
          + ', '.join(f'{fa(a)} ({n})' for a, n in sorted(arr.items())) + ' | '
          + ' · '.join(f"{t5(p['dep'])}→{fa(p['arr'])}" for p in Dp['pareto']) + ' |')
    w('')
    w('Comparison with the claim:')
    w('')
    w('- 馬橋 → 北小金: our last feasible first departure is 09:25; the claim goes on to 10:53 (Tight) and 10:24 (Relaxed). '
      'Our best arrival is 15:21, the claim has 13:08 / 13:18. Nearly all of that gap is one change: 川越 06:17→06:19, the '
      'cross-platform connection from the 八高線 train to the 埼京線 rapid. Our table asks 4 minutes there, the next train '
      'leaves at 06:41 and the 08:36 両毛線 from 高崎 is missed (next 09:43). With 2 minutes at 川越 and everything else as '
      'in our table the 05:08 train arrives at 13:48.')
    w('- 北小金 → 馬橋: the first trains are the same (04:52–15:29 with us, 66 of 69); the claim arrives 21–67 minutes '
      'earlier per option (19:45 / 20:36 / 21:38 / 22:53 against 20:06 / 21:55 / 24:00).')
    w('- Our table is deliberately more careful than REAL: 4–5 minutes at ordinary stations, 東京 京葉線 18, 武蔵小杉 10, '
      '大宮 7. It describes a plan one can keep for 31–35 hours; REAL describes the best case.')
    w('')
    w('## 8. Caveats')
    w('')
    w('- Platform numbers are those of JR East’s December 2026 timetable pages for the regular Saturday/holiday trains; '
      'a platform change on the day turns a cross-platform change into a staircase.')
    w('- The arrival platform is not published for some stops (shown as `?`); for 川越 it is inferred from the next '
      'departure of the same train set. Island groupings come from Wikipedia’s 駅構造 sections and Jorudan’s guides, not '
      'from a site visit.')
    w('- Yahoo!乗換案内 was queried once per change with its standard settings; “does not offer” means that the planner '
      'proposed a later train from the same arrival. For 成東 the planner showed no connection at 14:40 at all.')
    w('- “Doubtful” is a judgement: a lone fit rider at the right door can cover two staircases in 2 minutes in an empty '
      'station. The thresholds for the three long walks are derived from walking times and riders’ reports, not measured.')
    w('- The critical sets of §5.2 are minimal sets found greedily; where a unit is marked jointly critical another '
      'combination of 2-minute changes may serve instead. The arrivals of §6 do not depend on that choice.')
    w('- Which table produced the Relaxed row was not investigated here. Observation from §6: its three 北小金 → 馬橋 pairs '
      'are exactly the REAL4 arrivals of those first trains (19:45 / 21:55 / 23:43), 馬橋 05:08→13:18 is the REAL value, '
      '06:16→16:41 the U3L value and 10:24→19:29 the U3 value, so no single table tried here gives all six.')
    w('')
    w('## Sources')
    w('')
    for k, s in SOURCES:
        w(f'- **{k}** — {s}')
    w('')
    w('## Files')
    w('')
    w('| file | content |')
    w('|---|---|')
    for fn, c in [
        ('out/claim/realism/tight_*.json, relaxed3_*.json', 'the 13 itineraries of step 1 (`schedule.py plan`)'),
        ('out/claim/realism/changes.json, changes_distinct.json', 'every change of the 13 plans with our table’s value (`src/claim_realism.py`)'),
        ('data/work/claim/platforms.json, data/work/claim/jreast_tt/', 'official platform numbers and running days per leg; cached pages (`src/claim_platforms.py`)'),
        ('out/claim/realism/classified.json', 'class and verdict of every change of every itinerary (`src/claim_realism_classify.py`)'),
        ('out/claim/realism/critical.json, fit_*.json', 'needed short changes per claimed pair and the itinerary that has them (`src/claim_realism_critical.py`)'),
        ('out/claim/realism/floor.json, real_*.json', 'arrivals and Pareto options under the seven tables; REAL itineraries (`src/claim_realism_floor.py`)'),
        ('data/work/claim/real_transfers.json', 'the REAL table in the format of `--transfers`'),
    ]:
        w(f'| `{fn}` | {c} |')
    w('')
    open(os.path.join(ROOT, 'out/claim/realism.md'), 'w', encoding='utf-8').write('\n'.join(o))
    print(f'wrote out/claim/realism.md ({len(o)} lines); distinct below-table changes {len(grp)}, instances {n_inst}, '
          f'verdicts {dict(tot)} of {all_changes}')


if __name__ == '__main__':
    sys.exit(main())
