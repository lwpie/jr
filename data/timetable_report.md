# Timetable database report (mini-tokyo-3d, JR East, 2026-03-14 revision)

files: 56, train records: 19872, stop rows: 306444, JR-East station ids: 878
(open data before data/service_suspensions.json: 19884 train records, 306558 stop rows)
service suspension kururi_kururi_kazusakameyama (久留里線 久留里–上総亀山 (平山, 上総松丘, 上総亀山; 3.1 + 2.6 + 3.9 = 9.6 km), 2026-09-22..2027-03-31): 6 numbers dropped (12 records), 11 truncated at Kururi (22 records), 114 stop rows removed; calendars ['SaturdayHoliday', 'Weekday'] (expected block: OK)
station ids mapped to our sid: 873 (668 distinct sids of 751); unmapped (outside area): 5
unmapped names: 仙台 会津若松 原ノ町 喜多方 郡山
mapping coordinate check (>2 km from our coords): none

## 1. Train records per railway x calendar

| railway | Weekday | SaturdayHoliday | split parts | ltd-exp |
|---|---:|---:|---:|---:|
| Agatsuma | 32 | 34 | 0 | 10 |
| Chuo | 208 | 209 | 36 | 141 |
| ChuoRapid | 642 | 568 | 0 | 123 |
| ChuoSobuLocal | 681 | 519 | 34 | 8 |
| Hachiko | 153 | 145 | 0 | 0 |
| Ito | 76 | 82 | 0 | 26 |
| Itsukaichi | 104 | 92 | 0 | 0 |
| Joban | 307 | 305 | 0 | 132 |
| JobanLocal | 319 | 243 | 0 | 0 |
| JobanRapid | 343 | 339 | 0 | 132 |
| Joetsu | 70 | 72 | 0 | 10 |
| Karasuyama | 27 | 27 | 0 | 0 |
| Kashima | 32 | 32 | 0 | 0 |
| Kawagoe | 93 | 93 | 0 | 0 |
| KeihinTohokuNegishi | 686 | 577 | 0 | 0 |
| Keiyo | 296 | 292 | 0 | 44 |
| KeiyoFutamataBranch | 128 | 116 | 0 | 0 |
| KeiyoKoyaBranch | 157 | 142 | 0 | 0 |
| Kururi | 34 | 34 | 0 | 0 |
| Mito | 62 | 62 | 0 | 0 |
| Musashino | 288 | 263 | 0 | 0 |
| MusashinoKunitachiBranch | 5 | 7 | 0 | 0 |
| MusashinoNishiUrawaBranch | 6 | 6 | 0 | 0 |
| MusashinoOmiyaBranch | 7 | 8 | 0 | 0 |
| Nambu | 400 | 333 | 0 | 0 |
| NambuBranch | 80 | 80 | 0 | 0 |
| Narita | 72 | 72 | 0 | 0 |
| NaritaAbikoBranch | 80 | 80 | 0 | 0 |
| NaritaAirportBranch | 12 | 12 | 0 | 0 |
| Nikko | 51 | 50 | 0 | 0 |
| Ome | 332 | 297 | 0 | 0 |
| OsakiBranch | 5 | 0 | 0 | 5 |
| Ryomo | 116 | 117 | 0 | 0 |
| Sagami | 127 | 115 | 0 | 0 |
| SaikyoKawagoe | 509 | 451 | 0 | 0 |
| Shinetsu | 44 | 44 | 0 | 0 |
| ShonanShinjuku | 196 | 187 | 0 | 121 |
| Sobu | 152 | 146 | 0 | 22 |
| SobuRapid | 417 | 365 | 12 | 138 |
| SotetsuDirect | 92 | 92 | 0 | 0 |
| Sotobo | 219 | 213 | 8 | 39 |
| Suigun | 52 | 52 | 0 | 0 |
| SuigunBranch | 30 | 30 | 0 | 0 |
| Takasaki | 234 | 214 | 0 | 19 |
| Togane | 61 | 61 | 0 | 0 |
| Tokaido | 366 | 333 | 2 | 53 |
| TokaidoFreight | 3 | 0 | 0 | 3 |
| Tsurumi | 189 | 137 | 0 | 0 |
| TsurumiOkawaBranch | 18 | 6 | 0 | 0 |
| TsurumiUmiShibauraBranch | 48 | 34 | 0 | 0 |
| Uchibo | 189 | 183 | 0 | 9 |
| Utsunomiya | 331 | 310 | 0 | 0 |
| Yamanote | 522 | 515 | 0 | 0 |
| YamanoteFreight | 52 | 52 | 0 | 104 |
| Yokohama | 325 | 297 | 0 | 0 |
| Yokosuka | 335 | 312 | 0 | 66 |

trains needing +1440 (start before 03:30 or wrap past midnight): 556
trains with decreasing times after normalisation: 0 []
totals: Weekday 10415, SaturdayHoliday 9457

## 2. Our stations with no SaturdayHoliday stop

99 of 751 stations unserved.

- 大糸線 (29/29): 一日市場 中萱 信濃大町 信濃常盤 信濃木崎 信濃松川 北大町 北松本 北細野 南大町 南神城 南豊科 安曇沓掛 安曇追分 島内 島高松 有明 松本 柏矢町 梓橋 海ノ口 白馬 神城 稲尾 穂高 簗場 細野 豊科 飯森
- 常磐線 (23/65): (臨)偕楽園 Jヴィレッジ いわき 久ノ浜 内郷 勿来 南中郷 双葉 四ツ倉 夜ノ森 大津港 大野 富岡 広野(常) 木戸 末続 植田 泉 浪江 湯本 磯原 竜田 草野(常)
- 中央東線 (18/68): すずらんの里 みどり湖 上諏訪 下諏訪 信濃境 塩尻 塩崎 富士見 小淵沢 岡谷 新府 日野春 穴山 竜王 茅野 長坂 青柳 韮崎
- 篠ノ井線 (15/15): 冠着 南松本 坂北 塩尻 姨捨 平田 広丘 明科 村井 松本 田沢 稲荷山 篠ノ井 聖高原 西条(篠)
- 中央東線(辰野支線) (6/6): 信濃川島 塩尻 小野(中) 岡谷 川岸 辰野
- 信越線(篠ノ井-長野) (5/5): 今井 安茂里 川中島 篠ノ井 長野
- 小海線 (5/5): 小淵沢 清里 甲斐大泉 甲斐小泉 野辺山
- 久留里線 (3/14): 上総亀山 上総松丘 平山
- 鹿島線 (1/6): 鹿島サッカースタジアム（臨）

## 3. Segment coverage (SaturdayHoliday)

676 of 782 segments have stopping service a->b and b->a.

### 3a. Segments with no stopping service in either direction, not passed by any non-stop hop (99)
- 中央東線 (18): すずらんの里-富士見, すずらんの里-青柳, みどり湖-塩尻, みどり湖-岡谷, 上諏訪-下諏訪, 上諏訪-茅野, 下諏訪-岡谷, 信濃境-富士見, 信濃境-小淵沢, 塩崎-竜王, 塩崎-韮崎, 小淵沢-長坂, 新府-穴山, 新府-韮崎, 日野春-穴山, 日野春-長坂, 甲府-竜王, 茅野-青柳
- 中央東線(辰野支線) (5): 信濃川島-小野(中), 信濃川島-辰野, 塩尻-小野(中), 岡谷-川岸, 川岸-辰野
- 久留里線 (3): 上総亀山-上総松丘, 上総松丘-平山, 久留里-平山
- 信越線(篠ノ井-長野) (4): 今井-川中島, 今井-篠ノ井, 安茂里-川中島, 安茂里-長野
- 大糸線 (28): 一日市場-中萱, 一日市場-梓橋, 中萱-南豊科, 信濃大町-北大町, 信濃大町-南大町, 信濃常盤-南大町, 信濃常盤-安曇沓掛, 信濃木崎-北大町, 信濃木崎-稲尾, 信濃松川-北細野, 信濃松川-安曇沓掛, 北松本-島内, 北松本-松本, 北細野-細野, 南神城-神城, 南神城-簗場, 南豊科-豊科, 安曇追分-有明, 安曇追分-細野, 島内-島高松, 島高松-梓橋, 有明-穂高, 柏矢町-穂高, 柏矢町-豊科, 海ノ口-稲尾, 海ノ口-簗場, 白馬-飯森, 神城-飯森
- 小海線 (4): 小淵沢-甲斐小泉, 清里-甲斐大泉, 清里-野辺山, 甲斐大泉-甲斐小泉
- 常磐線 (22): Jヴィレッジ-広野(常), Jヴィレッジ-木戸, いわき-内郷, いわき-草野(常), 久ノ浜-四ツ倉, 久ノ浜-末続, 内郷-湯本, 勿来-大津港, 勿来-植田, 南中郷-磯原, 南中郷-高萩, 双葉-大野, 双葉-浪江, 四ツ倉-草野(常), 夜ノ森-大野, 夜ノ森-富岡, 大津港-磯原, 富岡-竜田, 広野(常)-末続, 木戸-竜田, 植田-泉, 泉-湯本
- 篠ノ井線 (14): 冠着-姨捨, 冠着-聖高原, 南松本-平田, 南松本-松本, 坂北-聖高原, 坂北-西条(篠), 塩尻-広丘, 姨捨-稲荷山, 平田-村井, 広丘-村井, 明科-田沢, 明科-西条(篠), 松本-田沢, 稲荷山-篠ノ井
- 鹿島線 (1): 鹿島サッカースタジアム（臨）-鹿島神宮

### 3b. Rapid/through-only gaps: no consecutive-stop service, only passed inside a longer non-stop hop (7)
- 常磐線: (臨)偕楽園-水戸 (passed a->b: True, b->a: True)
- 常磐線: (臨)偕楽園-赤塚 (passed a->b: True, b->a: True)
- 常磐線: 北千住-綾瀬 (passed a->b: True, b->a: True)
- 東北線(尾久経由): 尾久-日暮里 (passed a->b: True, b->a: True)
- 東海道線(西大井経由): 新川崎-鶴見 (passed a->b: True, b->a: True)
- 東海道線(西大井経由): 羽沢横浜国大-鶴見 (passed a->b: True, b->a: True)
- 鶴見線(武蔵白石-大川): 大川-武蔵白石 (passed a->b: True, b->a: True)

### 3c. One-direction-only stopping service (0)

(non-adjacent stop-to-stop hops in SaturdayHoliday data: 337 distinct pairs, path inferred by shortest km)

## 4. Junction-leg feasibility (SaturdayHoliday, direct trains incl. through-running via nt links)

SaturdayHoliday records: 9457, physical chains: 6800

route champion 北小金->馬橋 total10=10354 legs=51
n = trains/day running frm..to directly (stopping at both; every stop-to-stop hop follows the route leg itself, so parallel-line expresses are excluded); (L) = of which limited express; times = first/last dep from frm (arr at to); hh>=24 = after midnight

| # | frm -> to | km | lines | fwd n (L) | fwd first | fwd last | rev n (L) | rev first | rev last |
|---:|---|---:|---|---:|---|---|---:|---|---|
| 1 | 我孫子 -> 友部 | 67.5 | 常磐線 | 29 (0) | 05:43 (06:44) | 23:27 (24:34) | 26 (0) | 04:48 (05:53) | 22:54 (23:57) |
| 2 | 友部 -> 小山 | 50.2 | 水戸線 | 23 (0) | 05:14 (06:16) | 21:40 (22:43) | 24 (0) | 05:20 (06:21) | 22:14 (23:15) |
| 3 | 小山 -> 新前橋 | 84.4 | 両毛線 | 22 (0) | 05:53 (07:57) | 21:30 (23:21) | 23 (0) | 05:36 (07:12) | 21:53 (23:23) |
| 4 | 新前橋 -> 高崎 | 7.3 | 上越線 | 83 (3) | 05:00 (05:09) | 23:22 (23:31) | 81 (3) | 05:25 (05:35) | 24:06 (24:16) |
| 5 | 高崎 -> 倉賀野 | 4.4 | 高崎線 | 87 (0) | 05:10 (05:14) | 23:06 (23:10) | 82 (0) | 05:58 (06:03) | 25:08 (25:14) |
| 6 | 倉賀野 -> 大宮 | 70.3 | 高崎線 | 64 (0) | 05:14 (06:25) | 22:38 (23:48) | 61 (0) | 05:39 (06:50) | 23:51 (25:07) |
| 7 | 大宮 -> 高麗川 | 30.6 | 川越線 | **0** | - | - | **0** | - | - |
| 8 | 高麗川 -> 拝島 | 21.2 | 八高線 | 43 (0) | 05:09 (05:40) | 23:06 (23:31) | 43 (0) | 05:01 (05:26) | 23:39 (24:04) |
| 9 | 拝島 -> 八王子 | 9.9 | 八高線 | 44 (0) | 05:44 (05:59) | 23:14 (23:30) | 44 (0) | 04:45 (04:57) | 23:16 (23:28) |
| 10 | 八王子 -> 橋本(横) | 8.8 | 横浜線 | 110 (0) | 04:53 (05:04) | 24:11 (24:23) | 110 (0) | 04:46 (04:57) | 24:17 (24:29) |
| 11 | 橋本(横) -> 茅ケ崎 | 33.3 | 相模線 | 56 (0) | 05:12 (06:04) | 23:48 (24:39) | 56 (0) | 04:42 (05:31) | 23:49 (24:39) |
| 12 | 茅ケ崎 -> 大船 | 12.1 | 東海道線 | 151 (0) | 04:56 (05:08) | 23:35 (23:47) | 154 (0) | 05:10 (05:22) | 24:40 (24:53) |
| 13 | 大船 -> 横浜 | 22.1 | 根岸線 | 120 (0) | 04:43 (05:14) | 23:48 (24:19) | 121 (0) | 04:35 (05:06) | 24:24 (24:57) |
| 14 | 横浜 -> 東神奈川 | 1.8 | 東海道線 | 252 (0) | 04:21 (04:24) | 24:19 (24:24) | 253 (0) | 04:33 (04:35) | 24:35 (24:37) |
| 15 | 東神奈川 -> 鶴見 | 5.3 | 東海道線 | 184 (0) | 04:24 (04:30) | 24:24 (24:30) | 185 (0) | 04:41 (04:47) | 24:27 (24:35) |
| 16 | 鶴見 -> 浅野 | 3.0 | 鶴見線 | 63 (0) | 05:56 (06:03) | 23:15 (23:22) | 64 (0) | 06:09 (06:17) | 23:41 (23:49) |
| 17 | 浅野 -> 武蔵白石 | 1.1 | 鶴見線 | 44 (0) | 05:46 (05:49) | 23:22 (23:25) | 44 (0) | 06:06 (06:09) | 23:38 (23:41) |
| 18 | 武蔵白石 -> 浜川崎 | 1.6 | 鶴見線 | 37 (0) | 05:49 (05:52) | 23:25 (23:28) | 37 (0) | 06:04 (06:06) | 23:36 (23:38) |
| 19 | 浜川崎 -> 尻手 | 4.1 | 南武線(浜川崎支線) | 39 (0) | 05:27 (05:35) | 22:59 (23:07) | 39 (0) | 05:16 (05:23) | 22:46 (22:54) |
| 20 | 尻手 -> 川崎 | 1.7 | 南武線 | 147 (0) | 04:41 (04:43) | 24:18 (24:21) | 141 (0) | 04:48 (04:50) | 24:26 (24:28) |
| 21 | 川崎 -> 品川 | 11.4 | 東海道線 | 311 (5) | 04:34 (04:49) | 24:16 (24:25) | 314 (5) | 04:35 (04:44) | 24:10 (24:24) |
| 22 | 品川 -> 武蔵小杉 | 10.0 | 東海道線(西大井経由) | 110 (16) | 04:30 (04:40) | 23:59 (24:08) | 110 (16) | 05:34 (05:44) | 24:17 (24:27) |
| 23 | 武蔵小杉 -> 府中本町 | 20.4 | 南武線 | 130 (0) | 05:00 (05:32) | 23:45 (24:17) | 131 (0) | 04:59 (05:29) | 23:38 (24:08) |
| 24 | 府中本町 -> 立川 | 7.6 | 南武線 | 132 (0) | 04:55 (05:08) | 24:18 (24:31) | 131 (0) | 04:46 (04:58) | 24:02 (24:14) |
| 25 | 立川 -> 西国分寺 | 4.7 | 中央東線 | 175 (0) | 04:34 (04:39) | 24:33 (24:38) | 175 (0) | 04:34 (04:40) | 24:44 (24:49) |
| 26 | 西国分寺 -> 武蔵浦和 | 25.9 | 武蔵野線 | 108 (0) | 05:06 (05:31) | 24:06 (24:30) | 110 (0) | 05:12 (05:37) | 23:40 (24:05) |
| 27 | 武蔵浦和 -> 赤羽 | 10.6 | 埼京線 | 168 (0) | 05:02 (05:15) | 23:57 (24:10) | 168 (0) | 05:10 (05:23) | 24:13 (24:27) |
| 28 | 赤羽 -> 南浦和 | 9.3 | 東北線 | 215 (0) | 04:46 (04:58) | 24:47 (25:00) | 214 (0) | 04:30 (04:42) | 24:28 (24:40) |
| 29 | 南浦和 -> 新松戸 | 25.8 | 武蔵野線 | 118 (0) | 05:01 (05:29) | 23:53 (24:21) | 118 (0) | 05:14 (05:42) | 24:18 (24:46) |
| 30 | 新松戸 -> 西船橋 | 14.3 | 武蔵野線 | 118 (0) | 05:29 (05:45) | 24:22 (24:37) | 118 (0) | 04:59 (05:14) | 24:02 (24:17) |
| 31 | 西船橋 -> 千葉 | 18.6 | 総武線 | 110 (0) | 04:58 (05:24) | 24:36 (25:01) | 114 (0) | 04:28 (04:54) | 23:41 (24:06) |
| 32 | 千葉 -> 佐倉 | 16.1 | 総武線 | 100 (8) | 04:50 (05:07) | 24:05 (24:23) | 101 (7) | 05:12 (05:29) | 24:07 (24:23) |
| 33 | 佐倉 -> 成田 | 13.1 | 成田線 | 54 (4) | 05:08 (05:21) | 24:23 (24:37) | 54 (3) | 04:58 (05:11) | 23:54 (24:06) |
| 34 | 成田 -> 香取 | 30.5 | 成田線 | 21 (0) | 05:21 (05:57) | 22:58 (23:35) | 20 (0) | 05:47 (06:29) | 22:12 (22:46) |
| 35 | 香取 -> 松岸 | 31.8 | 成田線 | 18 (0) | 05:58 (06:39) | 23:35 (24:12) | 18 (0) | 05:12 (05:47) | 21:35 (22:10) |
| 36 | 松岸 -> 成東 | 40.4 | 総武線 | 21 (0) | 04:59 (05:43) | 22:00 (22:49) | 21 (0) | 06:18 (07:06) | 23:23 (24:07) |
| 37 | 成東 -> 大網 | 13.8 | 東金線 | 29 (0) | 04:56 (05:14) | 22:24 (22:44) | 29 (0) | 05:25 (05:42) | 22:28 (22:45) |
| 38 | 大網 -> 木更津 | 158.5 | 外房線/内房線 | **0** | - | - | **0** | - | - |
| 39 | 木更津 -> 蘇我 | 31.3 | 内房線 | 70 (1) | 05:00 (05:32) | 23:08 (23:39) | 71 (1) | 05:53 (06:24) | 24:16 (24:48) |
| 40 | 蘇我 -> 南船橋 | 17.0 | 京葉線 | 96 (0) | 04:50 (05:09) | 23:49 (24:08) | 95 (0) | 05:25 (05:45) | 24:36 (24:56) |
| 41 | 南船橋 -> 市川塩浜 | 7.8 | 京葉線 | 103 (0) | 05:00 (05:07) | 24:09 (24:16) | 103 (0) | 05:17 (05:24) | 24:47 (24:54) |
| 42 | 市川塩浜 -> 東京 | 18.2 | 京葉線 | 161 (0) | 05:07 (05:29) | 24:16 (24:38) | 161 (0) | 04:55 (05:17) | 24:24 (24:46) |
| 43 | 東京 -> 錦糸町 | 4.8 | 総武線 | 119 (4) | 05:04 (05:11) | 24:01 (24:10) | 119 (4) | 05:15 (05:23) | 24:21 (24:29) |
| 44 | 錦糸町 -> 秋葉原 | 3.4 | 総武線(錦糸町-御茶ノ水) | 205 (0) | 04:55 (05:02) | 24:27 (24:34) | 206 (0) | 04:31 (04:37) | 24:28 (24:34) |
| 45 | 秋葉原 -> 神田 | 0.7 | 東北線 | 469 (0) | 04:37 (04:38) | 24:42 (24:44) | 462 (0) | 04:47 (04:49) | 24:45 (24:47) |
| 46 | 神田 -> 御茶ノ水 | 1.3 | 中央東線 | 248 (0) | 04:40 (04:42) | 24:08 (24:10) | 248 (0) | 05:07 (05:09) | 24:25 (24:27) |
| 47 | 御茶ノ水 -> 代々木 | 7.0 | 中央東線 | 206 (0) | 04:44 (04:58) | 24:36 (24:51) | 206 (0) | 04:32 (04:47) | 24:14 (24:29) |
| 48 | 代々木 -> 新宿 | 0.7 | 中央東線 | 463 (0) | 04:42 (04:44) | 24:51 (24:53) | 456 (0) | 04:31 (04:32) | 24:41 (24:43) |
| 49 | 新宿 -> 池袋 | 4.8 | 山手線 | 494 (3) | 04:44 (04:53) | 24:44 (24:54) | 487 (3) | 04:34 (04:43) | 24:31 (24:41) |
| 50 | 池袋 -> 田端 | 5.2 | 山手線 | 254 (0) | 04:25 (04:34) | 24:21 (24:30) | 247 (0) | 05:01 (05:10) | 24:54 (25:03) |
| 51 | 田端 -> 日暮里 | 1.3 | 東北線 | 406 (0) | 04:25 (04:29) | 24:30 (24:33) | 400 (0) | 04:32 (04:36) | 24:51 (24:54) |

- leg 7 has no direct train; split points (trains/day): fwd 大宮 -(59)-> 川越 ; 川越 -(47)-> 高麗川 || rev 高麗川 -(46)-> 川越 ; 川越 -(55)-> 大宮
- leg 38 has no direct train; split points (trains/day): fwd 大網 -(10)-> 安房鴨川 ; 安房鴨川 -(13)-> 木更津 || rev 木更津 -(10)-> 上総一ノ宮 ; 上総一ノ宮 -(61)-> 大網

## 5. Spot checks (SaturdayHoliday)

- JR-East.Yamanote: InnerLoop: 255 trains, first 04:30, last start 24:22; OuterLoop: 260 trains, first 04:25, last start 24:24
- 小山->高崎 direct: 22 trains, first 05:53, last 21:30; per hour: {5: 1, 6: 1, 7: 1, 8: 2, 9: 1, 10: 1, 11: 1, 12: 1, 13: 1, 14: 1, 15: 1, 16: 2, 17: 1, 18: 2, 19: 2, 20: 2, 21: 1}
- 高崎->小山 direct: 23 trains, first 05:25, last 21:42; per hour: {5: 1, 6: 2, 7: 2, 8: 1, 9: 1, 10: 1, 11: 1, 12: 1, 13: 1, 14: 1, 15: 2, 16: 2, 17: 2, 18: 1, 19: 2, 20: 1, 21: 1}
- 小山->新前橋 direct: 22 trains, first 05:53, last 21:30; per hour: {5: 1, 6: 1, 7: 1, 8: 2, 9: 1, 10: 1, 11: 1, 12: 1, 13: 1, 14: 1, 15: 1, 16: 2, 17: 1, 18: 2, 19: 2, 20: 2, 21: 1}
- first departure / last arrival per railway:
  - KeihinTohokuNegishi: first dep 04:18, last arr 25:00 (577 records)
  - ChuoSobuLocal: first dep 04:24, last arr 25:04 (519 records)
  - Yamanote: first dep 04:25, last arr 25:03 (515 records)
  - ChuoRapid: first dep 04:27, last arr 24:56 (568 records)
  - JobanLocal: first dep 04:27, last arr 25:02 (243 records)
  - Joban: first dep 04:27, last arr 24:54 (305 records)
  - SaikyoKawagoe: first dep 04:30, last arr 24:54 (451 records)
  - Yokosuka: first dep 04:30, last arr 24:40 (312 records)
  - Tokaido: first dep 04:30, last arr 25:00 (333 records)
  - Yokohama: first dep 04:33, last arr 24:49 (297 records)
  - JobanRapid: first dep 04:33, last arr 24:52 (339 records)
  - Ome: first dep 04:35, last arr 24:53 (297 records)
  - Nambu: first dep 04:37, last arr 24:43 (333 records)
  - Utsunomiya: first dep 04:37, last arr 25:03 (310 records)
  - Sotobo: first dep 04:40, last arr 24:33 (213 records)
  - Sagami: first dep 04:42, last arr 24:39 (115 records)
  - Musashino: first dep 04:44, last arr 25:03 (263 records)
  - Hachiko: first dep 04:45, last arr 24:04 (145 records)
  - SobuRapid: first dep 04:45, last arr 24:40 (365 records)
  - Uchibo: first dep 04:45, last arr 24:48 (183 records)
  - NaritaAbikoBranch: first dep 04:47, last arr 24:33 (80 records)
  - Narita: first dep 04:50, last arr 24:37 (72 records)
  - Keiyo: first dep 04:50, last arr 24:58 (292 records)
  - Sobu: first dep 04:50, last arr 24:33 (146 records)
  - Togane: first dep 04:56, last arr 23:18 (61 records)
  - Ryomo: first dep 05:00, last arr 24:20 (117 records)
  - Ito: first dep 05:00, last arr 23:28 (82 records)
  - NambuBranch: first dep 05:01, last arr 23:07 (80 records)
  - Chuo: first dep 05:02, last arr 24:55 (209 records)
  - Suigun: first dep 05:03, last arr 23:49 (52 records)
  - Joetsu: first dep 05:04, last arr 24:12 (72 records)
  - Takasaki: first dep 05:06, last arr 25:14 (214 records)
  - Nikko: first dep 05:07, last arr 23:29 (50 records)
  - KeiyoKoyaBranch: first dep 05:11, last arr 24:49 (142 records)
  - Mito: first dep 05:14, last arr 23:33 (62 records)
  - Kawagoe: first dep 05:16, last arr 24:34 (93 records)
  - Kururi: first dep 05:17, last arr 23:22 (34 records)
  - Shinetsu: first dep 05:18, last arr 23:48 (44 records)
  - Agatsuma: first dep 05:22, last arr 23:05 (34 records)
  - Itsukaichi: first dep 05:22, last arr 24:36 (92 records)
  - Karasuyama: first dep 05:37, last arr 23:33 (27 records)
  - Tsurumi: first dep 05:44, last arr 23:49 (137 records)
  - KeiyoFutamataBranch: first dep 05:45, last arr 24:01 (116 records)
  - SotetsuDirect: first dep 05:47, last arr 23:51 (92 records)
  - ShonanShinjuku: first dep 05:55, last arr 24:05 (187 records)
  - YamanoteFreight: first dep 06:01, last arr 23:06 (52 records)
  - Kashima: first dep 06:02, last arr 23:01 (32 records)
  - SuigunBranch: first dep 06:12, last arr 23:03 (30 records)
  - TsurumiUmiShibauraBranch: first dep 06:37, last arr 21:04 (34 records)
  - MusashinoNishiUrawaBranch: first dep 07:15, last arr 21:08 (6 records)
  - TsurumiOkawaBranch: first dep 07:21, last arr 18:18 (6 records)
  - MusashinoKunitachiBranch: first dep 07:21, last arr 20:43 (7 records)
  - MusashinoOmiyaBranch: first dep 08:00, last arr 20:04 (8 records)
  - NaritaAirportBranch: first dep 08:12, last arr 21:47 (12 records)

