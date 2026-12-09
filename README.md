# 东京近郊区间最长「大回り」

一张最低票价的 JR 车票，在东京近郊区间里最远能合法地绕多远？这个仓库用穷尽搜索回答这个问题，再把答案放进 2026-12-31 → 2027-01-01 的真实时刻表，算出可以实际乘坐的方案，并做成一张面向没有背景的读者的讲解页。

个人研究项目，仅供参考。出行前请以 JR 和车站的公告为准。

## 主要结论

- **最低票价（160 円，2026-03-14 运价）的最长路线**：北小金 → 馬橋，1035.4 km，途经 344 个车站。与爱好者社区公开的结果逐站相同。
- **放宽票价**：每一档票价都有各自的最长路线，最高一档是 浪江 – 長野 1427.6 km（9570 円）。
- **时刻表**：最长路线在跨年夜两个方向都坐得完。北小金→馬橋 有 29 个可行的首班出发时刻，最早元旦 16:35 到；反向 47 个，最早 17:21 到。
- **折返特例**（旅客営業規則 第160条の2、第160条の4第2項）：路线和车票不变，实际乘车里程可到 1048.1 km（只坐普通列车）或 1050.7 km（加一张特急券）；最保守的读法是 1041.0 km。
- **换乘余量**：以上时刻按逐站调查的最少换乘时间表计算；另有 ×0.75、×0.5 两张缩短的表作对照，后者只是理论下限。

各结论的前提、口径和局限写在讲解页和 `tests/verify/*.md` 里。

## 仓库里有什么

| 目录 | 内容 |
|---|---|
| `src/` | 数据构建、最长路径求解器（`solver.cpp`，前沿动态规划）、固定路线的时刻表调度器（`schedule.py`）、全量扫描、折返特例、讲解页的数据构建 |
| `tests/` | 单元测试、交叉验证脚本；`tests/verify/` 是独立复核用的参考实现、检查器和复核报告 |
| `research/` | 规则、运价、区间范围、数据源许可、社区已有路线、折返特例等调研笔记 |
| `data/` | 手工整理的表：最少换乘时间（`transfer_times*.json`）、折返特例规则表（`turnback_rules.json`）、跨年夜占位方案（`allnight_spec.json`） |
| `site/` | 讲解页（静态 HTML/CSS/JS，中文） |

## 仓库里没有什么

本仓库是公开的，下面这些内容**没有提交**，需要在本地自行获取或重建：

- `data/raw/`：下载的第三方数据。
- `data/parquet/`、`data/sgraph.txt`、`data/jgraph.txt`、`data/allnight_official.json` 等：由上述数据派生的里程图、时刻表和跨年夜加开列车。
- `out/`、`site/data/`：计算结果、逐班乘车方案、讲解页的数据文件。没有 `site/data/*.json`，讲解页打不开完整内容。

原因是数据源的许可：

| 数据 | 用途 | 许可 |
|---|---|---|
| farert 数据库 | 营业里程、线路结构、运价 | 仅限个人使用，不得再分发 |
| mini-tokyo-3d（数据源自公共交通オープンデータセンター） | 平日/假日时刻表 | 代码 MIT；其中 JR 东日本的数据另有限制 |
| JR 东日本官方时刻表 | 跨年夜终夜运转与加开列车 | 禁止转载 |
| station_database | 车站坐标 | CC BY 4.0 |

细节见 `research/data_sources.md`。

## 复现

需要 Python 3.13、g++（C++17）。

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
mkdir -p build
```

把各数据源放到 `data/raw/{farert,mini-tokyo-3d,station_database,jreast_night}/` 之后，按顺序运行（每一步读取上一步写出的文件）：

```sh
.venv/bin/python src/build_data.py
.venv/bin/python src/build_graph.py
.venv/bin/python src/export_jgraph.py
g++ -O2 -std=c++17 -pthread -o build/solver src/solver.cpp
.venv/bin/python src/pipeline.py all
.venv/bin/python -I src/build_site_data.py
.venv/bin/python src/build_timetable.py
.venv/bin/python src/build_allnight_official.py
.venv/bin/python -I src/schedule.py departures out/routes/mf001.json [--reverse]
.venv/bin/python -I src/sweep.py all
.venv/bin/python -I src/variant_turnback.py
.venv/bin/python -I src/sweep_turnback.py all
.venv/bin/python -I src/plans_profiles.py all
.venv/bin/python -I src/build_site_plans.py
.venv/bin/python -I src/build_site_turnback.py
```

讲解页是纯静态文件，数据建好后在 `site/` 下起一个本地 HTTP 服务即可打开：

```sh
cd site && python3 -m http.server 8000
```

## 验证

- 求解器：与穷举 DFS、整数规划、k-best 证书互相核对（`tests/test_solver.py`、`tests/xval_*.py`）。
- 调度器：`tests/test_schedule.py`、`tests/test_turnback.py`，以及不共用搜索代码的参考实现 `tests/verify/ref_turnback.py`。
- 行程：`tests/verify/*replay*.py` 直接读原始时刻表逐班回放。
- 复核报告：`tests/verify/*.md`。

测试依赖本地重建的数据，仅克隆仓库无法直接运行。

## 局限

- 时刻表取 2026–27 年假日时刻表加官方公布的跨年夜列车，JR 仍可能调整。
- 最少换乘时间是调研和估计值，不是实测；推荐方案里有换乘没有余量。
- 折返段能否与路线重叠，条文没有规定，本项目按爱好者的通行做法处理；站务人员可能有不同理解。
- 2090 円以上各档的最长路线超出时刻表数据的覆盖范围，只有下限。
