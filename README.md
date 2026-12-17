# 东京近郊区间最长「大回り」

一张最低票价的 JR 车票，在东京近郊区间里最远能合法地绕多远？这个仓库用穷尽搜索回答这个问题，再把答案放进 2026-12-31 → 2027-01-01 的真实时刻表，算出可以实际乘坐的方案，并做成一张面向没有背景的读者的讲解页。

个人研究项目，仅供参考。出行前请以 JR 和车站的公告为准。

## 主要结论

- **最低票价（160 円，2026-03-14 运价）的最长路线**：北小金 → 馬橋，1035.4 km，途经 344 个车站。与爱好者社区公开的结果逐站相同。最低票价的站对共 606 对（北千住–綾瀬 JR 不发售车票，旅客営業規則 第16条の5，不计入），这些站对之间不重复经过车站的路线合计 2,318,101,324 条。
- **放宽票价**：每一档票价都有各自的最长路线，最高一档是 浪江 – 長野 1427.6 km（9570 円）。
- **一天坐不完**：把最长路线放进平时的时刻表（2026 年 3 月改点后的平日和土休日时刻，不含跨年夜的加开列车），这条路线两个方向、两种日历里一天之内最远只到 700.1 km（`src/oneday.py`，`out/oneday.json`）；允许坐特急、换乘时间减半也坐不完；假如可以在任何车站过夜，最早第二天 15:35 到。所以这条路线必须跨过一夜。本项目只查了跨年夜这一夜，其他夜晚有没有整夜运行的列车、车站是否开放，没有调查。
- **时刻表**：最长路线在跨年夜两个方向都坐得完。北小金→馬橋 有 29 个可行的首班出发时刻，最早元旦 16:35 到；反向 47 个，最早 17:21 到。606 个最低票价站对里，539 对至少一个方向坐得完。JR 12 月时刻表对 12/31、1/1 的改时刻、停运、加开注记用于这两天的全天。
- **折返特例**（旅客営業規則 第160条の2、第160条の4第2項）：路线和车票不变，实际乘车里程可到 1048.1 km（只坐普通列车）或 1050.7 km（加一张特急券）；最保守的读法是 1041.0 km。1050.7 km 假定一程特急（かいじ）同时满足 代々木 和 神田 两处第160条の4 的折返，条文没有规定可不可以；不这样算时是爱好者实乘过的 1049.6 km。
- **「6の字」**（有争议，不进主结果）：本千葉 → 蘇我 1052.4 km；再加折返特例，只坐普通列车 1058.0 km（时刻表里排得出），加一程特急 1060.6 km（2026–27 年的时刻表里排不出）。
- **换乘余量**：以上时刻按逐站调查的最少换乘时间表计算；另有 ×0.75、×0.5 两张缩短的表作对照，后者只是理论下限。
- **拝島 夜间候车**：过夜规则默认除了 JR 公布的 6 个夜间运行线区，还允许在 拝島 站内候车（见下一节）。最长路线的全部方案不受影响。1048.1 km 和 1050.7 km 的推荐方案（馬橋 12/31 05:08 出发）因此元旦 13:48 到，只按公布线区计算是 15:21；「6の字」加折返的可行首班从 33 个变成 49 个，多出的 16 个要在 拝島 站内从 23:31 等到 05:44。

各结论的前提、口径和局限写在讲解页和 `tests/verify/*.md` 里。

## 过夜规则和 拝島 开关

计算时假定：1/1 01:15–04:15 之间，只能待在 JR 公布的跨年夜 6 个夜间运行线区上有夜间列车停靠的车站里（线区内的 東千葉 夜间列车不停，不算），或者一直在车上。这是本项目的设定，不是 JR 的规定；JR 的公告没有逐站写明车站的开放时间。

拝島（青梅線）不在公布的线区内，但元旦凌晨有临时列车停靠。`data/night_wait_extra.json` 把它列为额外允许候车的车站，默认启用。依据是项目作者根据实际经验的判断：大概率可以在站内候车；JR 没有公布，也没有确认。

两种设定各算了一套完整结果：

| | 默认（拝島 可以候车） | 只按公布的线区 |
|---|---|---|
| 在哪里计算 | 主目录 | 镜像目录 `variants/strict/`（`src/strict_tree.py make` 生成，那里的设定文件关掉 拝島） |
| 讲解页的数据 | `site/data/plans.json`、`turnback.json` | `site/data/plans_strict.json`、`turnback_strict.json` |
| 讲解页上 | 开关「拝島 夜间候车」选「可以」 | 选「不可以」 |

引擎只在必要时才用 拝島：不用也能同样早到的方案，与只按公布线区算出的方案逐班相同；必须用的方案尽量晚到 拝島，并在页面上标 ☆。默认设定下没有任何路线或出发时刻变差：606 个最低票价站对里，35 对的最早到达提前，没有哪一对只有靠 拝島 才坐得完。

## 仓库里有什么

| 目录 | 内容 |
|---|---|
| `src/` | 数据构建、最长路径求解器（`solver.cpp`，前沿动态规划）、固定路线的时刻表调度器（`schedule.py`）、全量扫描、折返特例、整套时刻计算的驱动脚本（`run_chain.py`）、镜像目录工具（`strict_tree.py`）、讲解页的数据构建 |
| `tests/` | 单元测试、交叉验证脚本；`tests/verify/` 是独立复核用的参考实现、检查器和复核报告 |
| `research/` | 规则、运价、区间范围、数据源许可、社区已有路线、折返特例等调研笔记 |
| `data/` | 手工整理的表，见下 |
| `site/` | 讲解页（静态 HTML/CSS/JS，中文） |

`data/` 里提交的文件：

| 文件 | 内容 |
|---|---|
| `transfer_times.json`、`transfer_times_x075.json`、`transfer_times_x050.json` | 最少换乘时间表，以及按比例缩短的两张 |
| `turnback_rules.json` | 折返特例规则表 |
| `night_wait_extra.json` | 过夜规则的额外候车站（拝島，默认启用） |
| `segment_overrides.json` | 里程修正：越谷レイクタウン 两侧 2.8 / 1.9 km（来源数据库是 2.7 / 2.0 km；南柏 → 越谷レイクタウン 的票价 260 円与修正值相符，按数据库的值会是 350 円） |
| `unsold_pairs.json` | 不发售车票的站对 |
| `service_suspensions.json` | 停运区间（久留里–上総亀山） |
| `jreast_day_urls.txt` | 重建时要用到的 JR 东日本时刻表公开页面的网址清单（只有网址，没有页面内容） |
| `allnight_spec.json` | 跨年夜列车的占位方案（没有官方数据时由 `src/build_allnight.py` 使用） |
| `timetable_report.md` | 时刻表数据覆盖情况的摘要，由 `src/build_timetable.py` 生成 |

## 仓库里没有什么

本仓库是公开的，下面这些内容**没有提交**，需要在本地自行获取或重建：

- `data/raw/`：下载的第三方数据。
- `data/parquet/`、`data/sgraph.txt`、`data/jgraph.txt`、`data/allnight_official.json` 等：由上述数据派生的里程图、时刻表和跨年夜加开列车。
- `out/`、`site/data/`、`variants/`：计算结果、逐班乘车方案、讲解页的数据文件，以及只按公布线区计算的镜像目录。没有 `site/data/*.json`，讲解页打不开完整内容。

原因是数据源的许可：

| 数据 | 用途 | 许可 |
|---|---|---|
| farert 数据库 | 营业里程、线路结构、运价 | 仅限个人使用，不得再分发 |
| mini-tokyo-3d（数据源自公共交通オープンデータセンター） | 平日/假日时刻表 | 代码 MIT；其中 JR 东日本的数据另有限制 |
| JR 东日本官方时刻表 | 跨年夜终夜运转与加开列车、12/31 和 1/1 的日期注记 | 禁止转载 |
| station_database | 车站坐标 | CC BY 4.0 |

细节见 `research/data_sources.md`。

## 复现

需要 Python 3.13、g++（C++17）。

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
mkdir -p build
```

### 需要自己准备的输入

| 路径 | 内容 | 谁读取 |
|---|---|---|
| `data/raw/farert/jrdbNewest.txt` | farert 数据库的线路表 | `src/build_data.py` 等 |
| `data/raw/mini-tokyo-3d/` | `stations.json`、`railways.json`、`train-timetables/jreast-*.json`（2026-03 改点后的时刻表） | `src/build_timetable.py`、`src/schedule.py` 等 |
| `data/raw/station_database/` | `station.csv`、`line.csv`、`register.csv` | `src/build_coords.py` |
| `data/raw/jreast_night/night_events.csv` | JR 东日本官方时刻表里跨年夜（12/31 傍晚到 1/1 上午）的列车，整理成一趟车 × 一个车站 × 到/发一行；各列见 `src/build_allnight_official.py` 开头的说明 | `src/build_allnight_official.py`、`src/build_dated_input.py` |
| `data/raw/jreast_day/` | `data/jreast_day_urls.txt` 所列页面的本地副本，加一个索引 `urls.tsv`（格式写在清单文件开头）。仓库里没有抓取页面的脚本，需要自己保存 | `src/build_dated_input.py`、`src/jr_line_pages.py`、`src/jr_pages.py` |

可选的本地输入，缺少时相应脚本会给出说明或跳过：`data/work/claim/claims.json`（`src/claim_*.py`、`tests/verify/claim_*.py` 核对的一组外部给出的出发、到达时刻）、`tests/xval/` 下的两个复核输入、`data/work/tb_baseline/`（`tests/test_turnback.py` 的一项回归对照）。

### 运行顺序

每一步读取上一步写出的文件：

```sh
.venv/bin/python src/build_data.py
.venv/bin/python src/build_graph.py
.venv/bin/python src/export_jgraph.py
.venv/bin/python src/build_coords.py
g++ -O2 -std=c++17 -pthread -o build/solver src/solver.cpp
.venv/bin/python src/pipeline.py all
.venv/bin/python -I src/build_timetable.py out/routes/mf001.json
.venv/bin/python -I src/build_dated_input.py
.venv/bin/python -I src/build_allnight_official.py
.venv/bin/python -I src/variant_tadpole.py
.venv/bin/python -I src/oneday.py
.venv/bin/python -I src/build_site_data.py
.venv/bin/python -I src/run_chain.py
.venv/bin/python -I src/strict_tree.py make
variants/strict/.venv/bin/python -I variants/strict/src/run_chain.py
.venv/bin/python -I src/build_site_plans.py
.venv/bin/python -I src/build_site_turnback.py
(cd variants/strict && .venv/bin/python -I src/build_site_plans.py --core ../../site/data/core.json --out ../../site/data/plans_strict.json)
(cd variants/strict && .venv/bin/python -I src/build_site_turnback.py --core ../../site/data/core.json --out ../../site/data/turnback_strict.json)
```

说明：

- `src/build_dated_input.py` 从本地保存的 JR 页面读出 12/31、1/1 的日期注记，写成 `data/raw/jreast_day/dated_notes.json`。`src/build_allnight_official.py` 再把这些注记（经 `src/build_dated_notes.py`）和跨年夜列车合成 `data/allnight_official.json`，并按 JR 的列车页面把 大崎 站接着开下一圈的 山手線 列车连成同一趟车。白天的时刻数据（开放数据）和夜间数据交界处的直通，也按 JR 当天的列车页面判定（`src/boundary_links.py`）：页面证明是同一趟车的就连起来，页面显示是两趟独立列车的仍按换车计算；一处页面证明的直通如果接不上，构建会停下来报错，而不是悄悄丢掉它。夜间数据里的列车，JR 当天的列车页面印有到站时刻的，改用 JR 公布的到站分钟（`src/jr_arrivals.py`，构建的最后一步；`--no-jr-arrivals` 关掉）。两个脚本都有 `--cache-lines N`：只读 `data/raw/jreast_day/urls.tsv` 的前 N 行，也就是把页面缓存冻结在某次构建时的状态，便于重现。这几步的单元测试是 `tests/test_jr_pages_steps.py` 和 `tests/test_page_fixes.py`（只用合成数据）。
- 现在用的夜间数据（2026-12-17 构建）是 `src/build_allnight_official.py --cache-lines 3464` 的结果，各项数目以文件里的 `counts` 为准：开放数据的时刻或停站和 JR 东日本 12 月时刻表网页上 土曜・休日 那一天的不一致、按 JR 的网页更正的车次 14 个（5 个取自线路时刻表，9 个取自列车页面；两天都更正，共 62 条记录），差别多是 1–8 分钟，其中 6 个特急车次是开放数据多一个 JR 页面上没有的停站；交界处按 JR 当天的列车页面接上的直通 7 处，页面显示是两趟独立列车、仍按换车计算的 98 对；改用 JR 公布的到站分钟 393 处（另有 16 处随之一起改）；10 趟「踊り子」在 品川 的发车时刻按 JR 的页面晚 1 分钟；另有 20 条日期注记的记录从「未确认」变为「已确认」，时刻没有变。元旦的临时特急 9342M（犬吠初日の出3号）补上了 JR 页面印有的 浦和 停站（02:25），因此归到 湘南新宿ライン；它在 浦和–赤羽–田端–池袋–新宿 的走法来自 `src/schedule.py` 的 `HOP_VIA`：赤羽–田端–池袋 这一段 JR 没有印出来，是从 JR 把这趟车归在哪条线推出来的。已发布的方案都不坐这趟车。这份文件要直接运行 `build_allnight_official.py` 并带上 `--cache-lines` 来重现：`src/run_chain.py` 的可选步骤 `night` 运行这个脚本时不带这个参数，会读整个页面缓存。
- 2026-12-17 对这份夜间数据另做了两项核对（结果是写在 `src/build_site_plans.py` 里的常量，带日期，并记着核对时那份夜间数据的 sha256；换了夜间数据而常量没有重新核对时，讲解页的数据里这两项是空的，页面不显示这两行；常量和它记着的那份夜间数据对不上时，数据脚本会停下来）：时刻数据里全部 278 个特急车次（294 趟列车，有 16 个车次各对应两趟）在 12/31 和 1/1 是否开行，逐一对照 JR 的列车页面，共 588 趟次，574 趟次开行、14 趟次不开行，时刻数据全部一致（不开行的 14 趟次早已按 JR 的日期注记停运）；夜间数据的全部 714 条记录，用另写的解析程序逐站对照 JR 列车页面上当天那一栏，710 条的发车、到站时刻和停站全部相同，其余 4 条是 青梅線 的夜间列车，在 拝島、青梅 的到站时刻取自 JR 的线路时刻表（列车页面在那里只印发车时刻），比发车早一分钟。另外，记录之间跨车次的 337 处衔接里，304 处在 JR 当天的列车页面上找到同样的衔接和时刻；其余 33 处 JR 没有同时印出前后两个车次的列车页面，沿用开放数据或夜间数据里的衔接。74 处停运都有 JR 的页面为据。重新计算（`20261217a`）以后又做了第三项核对：已发布方案去重后的 2,694 程列车逐程对照 JR 当天的列车页面（常量 `VER_ARRIVAL_LEGS`，同样记着夜间数据的 sha256，另外记着重新计算的标记；两者有一个对不上，讲解页的数据里这一项是空的，页面不显示这一句）。
- `src/oneday.py` 把两条最长的路线放进平时的时刻表（不用夜间数据），看一天之内能坐多远，写 `out/oneday.json`；`src/build_site_data.py` 把它读进讲解页的 `core.json`。
- `src/run_chain.py` 依次运行与时刻表有关的六步：最长路线两个方向的全部出发时刻和回放校验、全部候选路线的扫描、折返特例的路线、折返扫描、「6の字」加折返、三张换乘表。每一步的状态记在 `data/work/chain/status.json`，讲解页的数据脚本会检查它。`--list` 列出各步的命令和输出，`--steps` 只跑其中几步。在一台 8 核的机器上，两个目录同时各用 4 个进程，全部跑完约两小时。
- `src/strict_tree.py make` 建立或刷新镜像目录 `variants/strict/`；`status` 检查它与主目录是否一致。只想要默认设定时，可以跳过镜像目录，给 `build_site_plans.py` 和 `build_site_turnback.py` 加 `--no-alt`，讲解页就不显示开关。
- 单独算一条路线：`.venv/bin/python -I src/schedule.py departures out/routes/mf001.json [--reverse]`；加 `--no-night-extra` 是只按公布线区计算。

讲解页是纯静态文件，数据建好后在 `site/` 下起一个本地 HTTP 服务即可打开：

```sh
cd site && python3 -m http.server 8000
```

## 验证

- 求解器：与穷举 DFS、整数规划、k-best 证书互相核对（`tests/test_solver.py`、`tests/xval_*.py`）。
- 调度器：`tests/test_schedule.py`、`tests/test_turnback.py`、`tests/test_tadpole_onboard.py`（「6の字」最后一段可以不下车坐过去），以及不共用搜索代码的参考实现 `tests/verify/ref_turnback.py`。
- 夜间数据：`tests/test_jr_pages_steps.py`、`tests/test_page_fixes.py` 用合成的页面和记录检查读 JR 列车页面的各步（交界处的直通、到站分钟、补停站、按列车页面更正时刻和停站、按列车页面判定停运），以及讲解页数据脚本对夜间数据的检查（更正车次的计数；三项核对常量只用于核对过的那份夜间数据，逐程核对的一项还要求是同一次重新计算，换了就不发布；常量和那份夜间数据对不上就停下）。
- 行程：`tests/validate_itinerary.py`、`tests/verify/check_turnback.py`、`tests/verify/*replay*.py` 直接读原始时刻表逐班回放；过夜规则的额外候车站由 `tests/night_policy.py` 独立读取。
- 复核报告：`tests/verify/*.md`。两种过夜设定的复核见 `tests/verify/night_policy_verify.md`；2026-12-17 换了夜间数据以后的重新计算和复核（夜间数据核对、两个目录的结果对照、回放、独立重算、按 JR 列车页面逐程核对、页面审计）见 `tests/verify/feedback_round2_verify.md`。
- 交叉验证：与另一位爱好者独立开发的项目对照过：逐项对照的是它 2026-12-10 的版本；2026-12-11 的更新版另行核对了数字和规则：它同样得到 1041.0 km 和 1050.7 km，它的过夜规则和本项目「只按公布线区」的设定相同。1035.4、1035.1、1048.1 km 和「6の字」1052.4 km、加折返 1058.0 km 两边相同，路线逐站相同。对照中发现的本项目的几处问题（久留里線 停运区间仍有列车、北千住–綾瀬 未排除、越谷レイクタウン 的里程等）已经修正。对照用的材料只保存在本地，不在仓库里。

`tests/test_schedule.py`、`tests/test_turnback.py`、`tests/test_tadpole_onboard.py`，以及编译求解器之后的 `tests/test_solver.py`，在刚克隆的仓库里可以直接运行（依赖数据的用例会跳过）。其余脚本依赖本地重建的数据。

## 局限

- 时刻表取 2026–27 年假日时刻表加官方公布的跨年夜列车，JR 仍可能调整。
- 最少换乘时间是调研和估计值，不是实测；推荐方案里有换乘没有余量。
- 折返段能否与路线重叠，条文没有规定，本项目按爱好者的通行做法处理；站务人员可能有不同理解。
- 2090 円以上各档的最长路线超出时刻表数据的覆盖范围，只有下限。
- 久留里線 久留里–上総亀山 停运（代行巴士、出租车到 2027-03-31）。规则仍把它列在近郊区间内，路线计算保留它，时刻表里没有列车。
- 过夜规则、首班出发时段和到达不设截止时间，都是本项目计算的设定，不是 JR 的规定。拝島 能否在站内候车，JR 没有公布，也没有确认；带 ☆ 的方案实际乘坐前请先向车站确认。
- 大崎 站 山手線 列车接着开下一圈的衔接，已按 JR 的列车页面补上；元旦清晨 05:32–05:51 原来没有接上的 3 处（白天的时刻数据和夜间数据的交界处），从 2026-12-17 起构建的夜间数据里，也按 JR 当天的列车页面接上。2026-12-17 用这份夜间数据在两个目录里重新计算过（`run_chain.py` 的标记 `20261217a`），讲解页的数据也据此重建：所有方案的出发、到达时刻都没有变，只有第 9 站一个方案的一处「同样到达的最晚发车」从 23:13 变为 23:18（12/31 的 2217G 在 大崎 接着开成 2317G）。
- 到站时刻：开放数据和 JR 时刻表的网页在大多数中间站只公布发车时刻，这样的车站把发车时刻当作到站时刻；列车实际一般会早到一两分钟，所以换乘余量只会偏保守。换乘查询网站的到站时刻是第三方数据，没有采用。从 2026-12-17 起构建的夜间数据里，夜间数据自己的记录（夜间加开、当日加开、当日改时刻和按 JR 页面更正过的列车）在 JR 当天的列车页面印有到站时刻、原来按发车时刻记的地方，改用 JR 的到站时刻（393 处）；白天的开放数据没有改。已发布方案去重后的 2,694 程列车都对照过 JR 当天的列车页面：上车站的发车时刻全部相同，JR 在下车站印有到站时刻的 1,369 程，到站时刻也全部相同。
- 候选路线的扫描、票价阶梯的可行性和折返特例的计数只按默认的换乘时间表算过；×0.75、×0.5 两张表只用于最长路线和三个折返方案。
