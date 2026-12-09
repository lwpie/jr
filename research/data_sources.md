# 可复用的机器可读数据源：许可证评估与实测

- 调查日：2026-12-08（所有命令均在本机当日实测）。目标乘车日：2026-12-31 → 2027-01-01。
- 用途：结果要发布在公开的讲解页面上，所以**许可证是否允许发布派生物**是第一筛选条件。
- 证据等级：**[A]** 一次资料已确认（官方页面/文件原文、许可证原文、本机实测输出）；**[B]** 二次资料（Wikipedia、第三方仓库的自述）；**[C]** 本报告的推断或计算。
- 未下载、未读取 farert 数据库。只读了本项目里已经存在的两份许可证文本（见 §5.1）。
- 数据读写按要求统一用 **DuckDB + Parquet**：所有样本都是 DuckDB 写出的 Parquet，放在 `research/samples/`（共 12 个文件，约 241 KB，清单见 §7）。

---

## 0. 结论

| 需求 | 推荐 | 许可证 | 理由（详见正文） |
|---|---|---|---|
| 车站坐标（主） | **国土数値情報 鉄道データ N02-25** 的 `Station` 图层 | CC BY 4.0（页面写明）＋站点规约 PDL1.0 | 官方数据；按「正式路线 × 车站」给出站台线段；本次 38 条线 1,032 个（线, 站）组合 100% 匹配 |
| 车站 ID 与同名站消歧 | **ja.wikipedia 车站条目标题**（附带 Wikidata QID） | 标题/QID 本身无版权问题；条目内容 CC BY-SA 4.0 | 标题全国唯一（同名站带括号）；同一次 API 调用可取 QID 与坐标 |
| 坐标校验（辅） | ja.wikipedia API 的 `coordinates`；再次是 Wikidata P625 | CC BY-SA 4.0 / CC0 | Wikidata 有 1.6–1.9 km 级错误（玉戸・矢祭山），不能做主源 |
| 営業キロ 校验（线・支线级） | **JR東日本 有価証券報告書 第39期**「線路及び電路施設」表（EDINET） | EDINET 规约＝PDL1.0（出典必记） | 一次资料，2026-03-31 时点；55 条区间里 43 条可直接对上，4 条可用合计对上 |
| 営業キロ 校验（车站级） | **en.wikipedia 线路条目的 Distance 表**；ja.wikipedia 车站条目 infobox 的 `キロ程` | CC BY-SA 4.0 | 没有找到开放许可的车站级 営業キロ 数据集；这两个是与主表分别维护的文本 |
| 路线颜色 | ja.wikipedia 线路条目 infobox `路線色` ＋ 条目「日本の鉄道ラインカラー一覧」 | CC BY-SA 4.0 | JR東日本 没有公布 hex；官方路线图 PDF 用 CMYK 定义颜色，hex 都是换算值 |
| 明确拒绝 | farert、ODPT 的 JR東日本 数据、m77so/jrfare、piuccio/open-data-jp-railway-stations、JR東日本 网站内容的转载 | — | 见 §5 |

**需要主流程注意的两件事（详见 §5.6）：**
1. 项目里现有的 `data/raw/farert/` 和由它派生的 `data/parquet/farert_line_rows.parquet`、`tokyo_stations.parquet`、`tokyo_segments.parquet` 等，按 farert 的许可条款**不能发布也不能用于公开成果**，需要用本报告的数据源重建。
2. `data/raw/mini-tokyo-3d/` 仓库虽是 MIT，但其 README 写明数据来自 ODPT，而 ODPT 上 JR東日本 的数据是「チャレンジ限定ライセンス」。发布由它派生的 JR東日本 数据有许可证风险。

---

## 1. 测试环境与通用注意事项

- 工具：`curl`、`duckdb` CLI v2.0.1、系统 `python3`（只用标准库）、`pdftotext`、`mutool`。User-Agent 一律 `omawari-research/0.1`。
- 下面的命令都假定在一个空目录里执行，先 `mkdir -p work scripts`。`duckdb -no-agent` 只是让本机的 CLI 输出普通表格，可省略。
- 我实际运行时在每条 DuckDB 命令前多加了一句 `SET extension_directory='<临时目录>';`，目的是不往 `~/.duckdb` 写扩展；除此之外与文中命令一致。
- 实测中遇到的访问问题：
  - `www.jreast.co.jp`：curl 与 WebFetch 都返回 **HTTP 403**。改用 `web.archive.org`（按精确 URL 查 CDX 可用；按前缀查询当天两次返回「Temporarily Offline」）。
  - ja.wikipedia API：约 80 次请求里出现 **8 次 HTTP 429**，`Retry-After` 为 13–41 秒（同一出口 IP 上可能还有别的任务在访问）。必须串行、每次间隔 ≥1.5 秒、遵守 `Retry-After`、加 `maxlag=5`，并把原始 JSON 连同 revid 缓存下来。
  - Overpass：主站第一次成功（50 秒），随后 **502**（「server is currently at capacity」），再后来又成功（54 秒）；两个镜像返回运行时错误，一个镜像可用但也出过 504。
  - GitHub API 未认证限额 60 次/小时（当时只剩 13 次）。取文件请直接用 `raw.githubusercontent.com`。
  - DuckDB spatial 的 `ST_Read('/vsizip//vsicurl/https://…zip/…')` **不可用**（`Could not open GDAL dataset`），需要先把文件取到本地。
  - DuckDB 2.0 里 `ST_Length_Spheroid` 等函数要求先 `SET geometry_always_xy = true;`，否则报错。

---

## 2. 车站坐标

### 2.1 国土数値情報 鉄道データ N02-25（推荐主源）

- 页面：<https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-N02-2025.html>；文件：<https://nlftp.mlit.go.jp/ksj/gml/data/N02/N02-25/N02-25_GML.zip>（14,903,774 字节，`Last-Modified: 2026-04-07`，支持 Range）。**[A]**
- 版本与时点 **[A]**：「最新のデータはデータ基準年度 2025年度（令和7年度）版です」「2026年4月：2025年度（令和7年度）版に更新しました。」「データ基準年月日　2025年（令和7年）12月31日時点」。
  - 也就是说它**不含 2026 年内的车站变更**。本次没有发现 東京近郊区間 内 2026 年有新站或改名（`research/area.md` 也是同样结论），但主流程应当做反向检查：Wikipedia 駅一覧 里有、N02 里没有的站要人工处理。**[C]**
- 许可证 **[A]**：页面「このデータの使用許諾条件」栏写「2020年（令和2年）以降：オープンデータ（CC_BY_4.0）」「上記以外：商用可」。站点规约（<https://nlftp.mlit.go.jp/ksj/other/agreement.html>，「本利用規約は、2026年（令和8年）3月23日から施行します。」）适用「公共データ利用規約（第1.0版）」（PDL1.0），出典写法为：
  - 「出典：国土交通省国土数値情報ダウンロードサイト（当該ページのURL）」
  - 加工后：「「国土数値情報（○○データ）」（国土交通省）（当該ページのURL）をもとに○○株式会社作成」
  - 注意：zip 内的元数据 XML 仍写着旧文案「利用に当たっての制限は、国土情報利用約款を参照してください。」，以页面的许可栏和现行规约为准。**[C]**
- 原始资料 **[A]**：「国土地理院「数値地図25000（空間データ基盤）」「電子地形図（タイル）」／（株）電気車研究会・鉄道図書刊行会「鉄道要覧」（国土交通省鉄道局監修）／各鉄道事業者の公式HP等」。品质栏：「位置正確度/絶対正確度（外部正確度）：誤率0%」。
- 结构 **[A]**：`N02-25_Station.geojson`（UTF-8，EPSG:6668，压缩后 375,657 字节）。属性：`N02_003` 路線名、`N02_004` 運営会社、`N02_005` 駅名、`N02_005c` 駅コード、`N02_005g` グループコード（「300m以内の距離にある駅かつ同じ名称の駅を一つのグループ」）。**几何是 LineString（站台线段），不是点**，取 `ST_Centroid`。
- 覆盖 **[A]（实测）**：全国 10,234 条；`N02_004='東日本旅客鉄道'` 有 **1,804 条 / 69 条线 / 1,623 个站名**。東京近郊区間 涉及的 38 条正式路线全部存在。
- 特点：
  - 线名是 鉄道要覧 的写法：`東海道線`、`中央線`、`東北線`、`総武線`、`信越線`（没有「本」字），其余与 Wikipedia 条目名相同。
  - 一行是「正式路线 × 车站」，所以 `京葉線` 的 `東京` 是京叶线地下站台的位置（距 Wikipedia 的东京站坐标 402 m），对画图是优点。
  - 同一（线, 站）可能有多行（多组站台）：例如 `山手線 新宿` 4 行、`東北線 上野` 4 行、`東海道線 東京` 4 行。按（线, 站）取平均即可。
  - 站名用小写「ヶ」：`茅ヶ崎`、`保土ヶ谷`、`市ヶ谷`、`阿佐ヶ谷`、`千駄ヶ谷`、`袖ヶ浦`、`箱根ヶ崎`（38 条线里共 12 个）；但 `龍ケ崎市` 是大写。Wikipedia（＝JR 正式表记）用大写「ケ」。匹配前统一把「ヶ」换成「ケ」。

**实测命令**（只用 HTTP Range 取 zip 里的一个成员，脚本见附录 A.1；全程约 3 秒）：

```bash
python3 -I scripts/zipget.py \
  'https://nlftp.mlit.go.jp/ksj/gml/data/N02/N02-25/N02-25_GML.zip' \
  'UTF-8/N02-25_Station.geojson' work/N02-25_Station.geojson
# -> extracted N02-25_GML/UTF-8/N02-25_Station.geojson: 375657 compressed -> 3261590 bytes

duckdb -no-agent -c "
INSTALL spatial; LOAD spatial;
COPY (
  SELECT N02_003 AS line, N02_004 AS operator, N02_005 AS station,
         N02_005c AS station_code, N02_005g AS group_code,
         round(ST_X(ST_Centroid(geom)),6) AS lon, round(ST_Y(ST_Centroid(geom)),6) AS lat,
         ST_AsText(geom) AS platform_wkt
  FROM ST_Read('work/N02-25_Station.geojson')
  WHERE N02_004 = '東日本旅客鉄道'
  ORDER BY line, lat DESC
) TO 'work/n02_25_station_jreast.parquet' (FORMAT parquet, COMPRESSION zstd);
SELECT count(*) AS n_rows, count(DISTINCT line) AS n_lines, count(DISTINCT station) AS n_names
FROM 'work/n02_25_station_jreast.parquet';
SELECT line, station, group_code, lon, lat FROM 'work/n02_25_station_jreast.parquet'
WHERE line='八高線' ORDER BY lat LIMIT 4;"
```

返回：

```
n_rows=1804  n_lines=69  n_names=1623
八高線 | 八王子   | 003947 | 139.33882  | 35.655504
八高線 | 北八王子 | 003841 | 139.3634   | 35.669275
八高線 | 小宮     | 003726 | 139.368435 | 35.685915
八高線 | 拝島     | 003462 | 139.343729 | 35.721334
```

样本：`research/samples/n02_25_station_jreast.parquet`（1,804 行，81 KB）。

> 未实测的替代做法：直接 `curl -O` 整个 zip（14.9 MB）再解压。按任务要求本次没有整包下载。
> 同一个 zip 里还有 `N02-25_RailroadSection.geojson`（线路形状，压缩后 2.48 MB，JR東日本 4,147 条线段），讲解页面要画线路走向时可用，许可证相同。

### 2.2 Wikidata SPARQL（CC0；适合做 ID，不适合做坐标主源）

- 端点：<https://query.wikidata.org/sparql>。许可证 **[A]**（<https://www.wikidata.org/wiki/Wikidata:Licensing> 页脚）：「All structured data from the main, Property, Lexeme, and EntitySchema namespaces is available under the Creative Commons CC0 License」。
- **陷阱 1（实测）[A]**：用 `wdt:P137 wd:Q499071`（運営者＝東日本旅客鉄道，且 P31 属于 鉄道駅 的子类）只得到 1,693 个条目，N02 的 1,804 行里有 **48 行匹配不上**，漏掉的正是 品川・大宮・横浜・御茶ノ水・神田・荻窪・五反田・千葉・仙台 这些多家公司共用的大站。原因：这些条目的 P137 声明全部是 `DeprecatedRank`，`wdt:` 只返回 truthy 声明。改用 `p:P137/ps:P137`（全部 rank）后得到 1,734 个条目，**N02 的 1,804 行全部匹配**（同名且 3 km 以内）。
- **陷阱 2（实测）[A]**：坐标有粗大误差。与 N02 比较（38 条线，1,032 组合）：中位数 29 m、p95 111 m、p99 164 m，但
  - `玉戸駅`（水戸線，区间内）Q7680526：Wikidata (36.31529, 139.93887)，N02 (36.29856, 139.93855)，相差 **1.86 km**；station_database 与 ja.wikipedia 坐标都和 N02 一致（10–30 m）。
  - `矢祭山駅`（水郡線，区间外）相差 1.58 km；全 JR東日本 范围内还有 脇本 1.55 km、驫木 1.38 km、東名 0.58 km。
- **陷阱 3 [A]**：P81（接続路線）不可靠，例如 `品川駅` 的 P81 只有「東京メトロ南北線」。不要用它判断车站属于哪条线。
- 少数条目有多个 P625（武蔵小杉駅 3 个，浜川崎駅・二宮駅・久喜駅 各 2 个），要去重。
- Wikidata 的车站条目没有 営業キロ（实测 `北八王子駅` Q844347 的属性：P625、P137、P81、P197、P296 等，无距离）。

**实测命令**：

```bash
cat > work/jre_stations.rq <<'EOF'
SELECT ?item ?jawiki ?lat ?lon (GROUP_CONCAT(DISTINCT ?lineLabel; separator="|") AS ?lines)
WHERE {
  ?item p:P137/ps:P137 wd:Q499071 ;            # 運営者=東日本旅客鉄道。必须用 p:/ps:（全部 rank），不能用 wdt:
        p:P625/psv:P625 ?c .
  ?c wikibase:geoLatitude ?lat ; wikibase:geoLongitude ?lon .
  ?a schema:about ?item ; schema:isPartOf <https://ja.wikipedia.org/> ; schema:name ?jawiki .
  FILTER(REGEX(STR(?jawiki), "(駅|停留場|信号場)( \\(.*\\))?$"))
  OPTIONAL { ?item p:P81/ps:P81 ?line . ?line rdfs:label ?lineLabel FILTER(LANG(?lineLabel)="ja") }
}
GROUP BY ?item ?jawiki ?lat ?lon
EOF
curl -sS -G 'https://query.wikidata.org/sparql' -H 'Accept: text/csv' -A 'omawari-research/0.1' \
  --data-urlencode query@work/jre_stations.rq -o work/wikidata_jre_stations.csv -w 'HTTP %{http_code} %{size_download}B\n'
# -> HTTP 200 171312B（约 3 秒）

duckdb -no-agent -c "
COPY (SELECT replace(item,'http://www.wikidata.org/entity/','') AS qid, jawiki AS jawiki_title, lat, lon, lines AS p81_lines_ja
      FROM read_csv('work/wikidata_jre_stations.csv') ORDER BY jawiki)
  TO 'work/wikidata_jreast_stations.parquet' (FORMAT parquet, COMPRESSION zstd);
SELECT * FROM 'work/wikidata_jreast_stations.parquet'
WHERE jawiki_title IN ('大久保駅 (東京都)','大久保駅 (秋田県)','品川駅','箱根ケ崎駅');"
```

返回（1,740 行 / 1,734 个条目）：

```
Q801442   | 品川駅            | 35.628611 | 139.739167 | 東京メトロ南北線
Q116259   | 大久保駅 (東京都) | 35.7007   | 139.697    | 中央本線
Q11432075 | 大久保駅 (秋田県) | 39.871342 | 140.06315  | 奥羽本線
Q844354   | 箱根ケ崎駅        | 35.771389 | 139.346722 | 八高線
```

按 jawiki 标题查坐标（主流程更常用的方向）也已实测可用：

```sparql
SELECT ?title ?item ?lat ?lon WHERE {
  VALUES ?title { "大久保駅 (東京都)"@ja "箱根ケ崎駅"@ja "品川駅"@ja "玉戸駅"@ja }
  ?a schema:about ?item ; schema:isPartOf <https://ja.wikipedia.org/> ; schema:name ?title .
  ?item p:P625/psv:P625 ?c . ?c wikibase:geoLatitude ?lat ; wikibase:geoLongitude ?lon .
}
```

样本：`research/samples/wikidata_jreast_stations.parquet`（1,740 行）。

### 2.3 ja.wikipedia API：QID ＋ 坐标（CC BY-SA 4.0）

- 许可证 **[A]**：`action=query&meta=siteinfo&siprop=rightsinfo` 返回 `"text":"Creative Commons Attribution-Share Alike 4.0"`、`"url":"https://creativecommons.org/licenses/by-sa/4.0/deed.ja"`。
- 用法：主流程解析 駅一覧 表时会拿到每一行的**链接目标**（如 `[[大久保駅 (東京都)|大久保駅]]` 的 `大久保駅 (東京都)`）。把标题按 50 个一批送进下面的调用，一次得到 QID、坐标，并且自动解析重定向。
- 精度（实测）**[A]**：与 N02 比较，38 条线 1,032 组合全部在 500 m 以内，中位数 30 m、p95 106 m、最大 423 m（武蔵小杉＝横須賀線站台、京葉線 東京 402 m，都是站台位置的真实差异）。`玉戸駅` 这里是对的（30 m），比 Wikidata 可靠。

**实测命令**（纯 curl ＋ DuckDB）：

```bash
curl -sS -G 'https://ja.wikipedia.org/w/api.php' -A 'omawari-research/0.1' \
  --data-urlencode 'action=query' --data-urlencode 'format=json' --data-urlencode 'formatversion=2' \
  --data-urlencode 'redirects=1' --data-urlencode 'prop=pageprops|coordinates' \
  --data-urlencode 'ppprop=wikibase_item' --data-urlencode 'colimit=max' \
  --data-urlencode 'titles=八王子駅|北八王子駅|小宮駅|拝島駅|東福生駅|箱根ケ崎駅|箱根ヶ崎駅|金子駅|東飯能駅|高麗川駅|大久保駅 (東京都)|小川町駅 (埼玉県)' \
  -o work/titles_batch.json -w 'HTTP %{http_code} %{size_download}B\n'

duckdb -no-agent -c "
SELECT p.title, p.pageprops.wikibase_item AS qid, p.coordinates[1].lat AS lat, p.coordinates[1].lon AS lon
FROM (SELECT unnest(query.pages) AS p FROM read_json('work/titles_batch.json')) ORDER BY 1;
SELECT r.\"from\" AS redirect_from, r.\"to\" AS redirect_to
FROM (SELECT unnest(query.redirects) AS r FROM read_json('work/titles_batch.json'));"
```

返回（节选）：

```
北八王子駅        | Q844347 | 35.66933333 | 139.36338889
大久保駅 (東京都) | Q116259 | 35.70072222 | 139.69736111
小川町駅 (埼玉県) | Q844858 | 36.058903   | 139.26079
箱根ケ崎駅        | Q844354 | 35.77138889 | 139.34672222
redirect: 箱根ヶ崎駅 -> 箱根ケ崎駅
```

另一种取法是 `generator=links`（线路条目里链接到的全部条目，需要 continue 翻页），脚本见附录 A.2。38 条线路条目共取到 2,585 行（1,576 个不同的车站条目），样本：`research/samples/jawiki_line_links_38lines.parquet`。

### 2.4 Seo-4d696b75/station_database（可作第三方对照，不建议做主源）

- 仓库：<https://github.com/Seo-4d696b75/station_database>；数据版本 `20261130`（`latest_info.json`），仓库 `pushed_at` 2026-12-07。**[A]**
- 许可证**自相矛盾** **[A]**：
  - `README.md` 末尾：「この 作品 は クリエイティブ・コモンズ 表示 4.0 国際 ライセンスの下に提供されています。」（CC BY 4.0）
  - `LICENSE.md`（<https://github.com/Seo-4d696b75/station_database/blob/main/LICENSE.md>，`@version 2021/09/08`）：「この 作品 は クリエイティブ・コモンズ 表示 - 継承 4.0 国際 ライセンスの下に提供されています。」（CC BY-SA 4.0）
  - GitHub API 识别为 `NOASSERTION`。保守起见按 CC BY-SA 4.0 对待。
- 来源 **[B]**（README）：「スマートフォン位置ゲーム「駅メモ！」で使用されているデータベースに準拠」；出典列有 駅データ.jp、駅メモ 官方站点的抓取（「公式サイトより各路線・駅のページをスクレイピング」）、国土数値情報。上游里含抓取内容，权利链不如官方数据干净。**[C]**
- 内容 **[A]**：`station.csv` 9,372 站、`line.csv` 636 线（含 `color`、`symbol`）、`register.csv` 11,106 行（线内顺序 `index`）。JR東日本（`company_code=2`）现役线 85 条、车站 1,660 个。没有 営業キロ。
- 精度（实测）**[A]**：与 N02 比较，1,797/1,804 行匹配，中位数 11 m、p95 85 m、最大 521 m。
- 缺点：线是运行系统而不是正式路线（`JR八高線(八王子～高麗川)`、`JR中央線(快速)`、`JR東北本線(宇都宮線)`）；多公司共用站的站名是合成写法，如 `四ツ谷(四ッ谷)`、`市ケ谷(市ヶ谷)`、`成田空港（成田第１ターミナル）`、`鹿島サッカースタジアム（臨）`，直接按站名连接会漏。上面不匹配的 7 行是 四ツ谷、市ヶ谷、鷹ノ巣、成田空港、空港第2ビル、鹿島サッカースタジアム、羽沢横浜国大，前 6 个都是这个原因。

**实测命令**（DuckDB httpfs 直接读远程 CSV）：

```bash
duckdb -no-agent -c "
INSTALL httpfs; LOAD httpfs;
SET VARIABLE base = 'https://raw.githubusercontent.com/Seo-4d696b75/station_database/main/out/main/';
SELECT l.name AS line, l.color, r.index, s.name, s.original_name, s.lat, s.lng
FROM read_csv(getvariable('base') || 'register.csv', nullstr='NULL') r
JOIN read_csv(getvariable('base') || 'line.csv',     nullstr='NULL') l ON l.code = r.line_code
JOIN read_csv(getvariable('base') || 'station.csv',  nullstr='NULL') s ON s.code = r.station_code
WHERE l.name = 'JR八高線(八王子～高麗川)' ORDER BY r.index LIMIT 4;"
```

返回：

```
JR八高線(八王子～高麗川) | #A8A39D | 1 | 八王子   | 八王子   | 35.655555 | 139.338998
JR八高線(八王子～高麗川) | #A8A39D | 2 | 北八王子 | 北八王子 | 35.669232 | 139.363348
JR八高線(八王子～高麗川) | #A8A39D | 3 | 小宮     | 小宮     | 35.685799 | 139.368481
JR八高線(八王子～高麗川) | #A8A39D | 4 | 拝島     | 拝島     | 35.721278 | 139.343468
```

### 2.5 OpenStreetMap / Overpass（ODbL；不推荐做数据源）

- 许可证 **[A]**（<https://www.openstreetmap.org/copyright/en>）：「OpenStreetMap is open data, licensed under the Open Data Commons Open Database License (ODbL)」「If you alter or build upon our data, you may distribute the result only under the same license.」
- 许可证问题 **[C]**：主表来自 Wikipedia（CC BY-SA 4.0）。把 OSM 数据并进同一张派生表，会同时触发 ODbL 和 CC BY-SA 两个互不兼容的「相同方式共享」要求。只把 OSM 当底图瓦片用（署名即可）没有这个问题。
- 数据问题（实测）**[A]**：
  - 按 `operator` 过滤车站节点会漏很多。八王子–高麗川 一带的包围盒只返回 16 个节点，北八王子・小宮・東福生・箱根ケ崎・金子・高麗川 以及 青梅線 的大部分站都不在结果里。
  - 改走路线 relation 的成员可以取全（relation 14323630「八高線 (八王子->高麗川)」返回 9 个 `stop_position` 节点），但 relation 是按运行系统、分方向建的，还混有「八高線 (古い)」这种旧 relation。
  - 服务可用性差（见 §1）。

**实测命令**（带端点回退；本次主站 54 秒返回 HTTP 200）：

```bash
cat > work/overpass_rel.ql <<'EOF'
[out:csv(::type,::id,name,ref,route,operator,colour,from,to,wikidata;true;",")][timeout:90];
relation["type"="route"]["route"~"^(train|railway|tracks)$"]["name"~"八高線|山手線|烏山線"](34.8,137.5,37.6,141.2);
out tags;
EOF
for ep in https://overpass-api.de/api/interpreter https://maps.mail.ru/osm/tools/overpass/api/interpreter; do
  curl -sS -m 150 -A 'omawari-research/0.1' --data-urlencode data@work/overpass_rel.ql "$ep" \
       -o work/osm_rel.csv -w "$ep HTTP %{http_code} %{size_download}B %{time_total}s\n"
  head -1 work/osm_rel.csv | grep -q '^@type' && break
done
duckdb -no-agent -c "SELECT \"@id\" AS rel_id, name, ref, route, colour, \"from\", \"to\", wikidata FROM read_csv('work/osm_rel.csv') LIMIT 6;"
```

返回（节选）：

```
1972920  | JR山手線               | JY | train | #B1CB39 | 品川   | 品川   | Q693036
14323630 | 八高線 (八王子->高麗川) |    | train | #A8A39D | 八王子 | 高麗川 |
```

样本：`research/samples/osm_route_relations.parquet`（10 行）、`osm_hachiko_stop_nodes.parquet`（9 行）。

### 2.6 其他候选（简评）

| 来源 | 实测 | 许可证 / 条件（原文） | 结论 |
|---|---|---|---|
| HeartRails Express API <https://express.heartrails.com/api.html> | `getStations&line=JR八高線` 返回 24 站，含 `x`/`y`、`prev`/`next` **[A]** | 「API は商用、非商用を問わず、無料でご利用になれます。」「アプリケーション内に 「HeartRails Express」 のクレジットを記載してください。」 | 是 API 使用条款，不是开放数据许可；线名是运行系统。不需要 |
| 駅データ.jp <https://ekidata.jp/agreement.php>（改定日：2025年6月4日） | 规约页可读；下载页写「データをダウンロードするには会員登録(無料)が必要です。」，本机无法实测下载 **[A]** | 第6条「加工、非加工にかかわらず、本件データを第三者へ提供することができる。但し、非加工で提供する場合は無償でなくてはならない。」 | 条款宽松，但要注册、没有 営業キロ，N02 已够用。不需要 |
| piuccio/open-data-jp-railway-stations <https://github.com/piuccio/open-data-jp-railway-stations> | README 可读（`master` 分支） **[A]** | 仓库没有 LICENSE 文件，只有 `package.json` 里的 `"license": "MIT"`；README：「generated using ekidata data and integrated with information coming from the Association for Open Data of Public Transportation … api-tokyochallenge.odpt.org」 | **拒绝**（见 §5.4） |
| ODPT 的 JR東日本 駅情報 <https://ckan.odpt.org/dataset/jreast__r_station> | 目录页可读；API 需要注册令牌，无法实测 **[A]** | 「公共交通オープンデータチャレンジ限定ライセンス」「【チャレンジ2026限定】」 | **拒绝**（见 §5.2） |

### 2.7 坐标源对比与推荐

| | N02-25 | ja.wikipedia API | Wikidata | station_database | OSM |
|---|---|---|---|---|---|
| 许可证 | CC BY 4.0 | CC BY-SA 4.0 | CC0 | CC BY 4.0 与 CC BY-SA 4.0 并存 | ODbL |
| 来源性质 | 政府整备 | 志愿者 | 志愿者 | 个人，含抓取 | 志愿者 |
| 粒度 | 正式路线 × 车站（站台线段） | 车站条目 1 点 | 车站条目 1 点 | 车站 1 点（跨公司合并） | 节点/站台，不统一 |
| JR東日本 覆盖 | 1,804 行 | 测试的 38 线 100% | 1,734 条目（要用 `p:`） | 1,660 站 | 标签不统一，按 operator 会漏 |
| 与 N02 的差 | — | 中位 30 m，最大 423 m | 中位 29 m，最大 **1,862 m** | 中位 11 m，最大 521 m | 未统计 |
| 时点 | 2025-12-31 | 实时 | 实时 | 2026-11-30 | 实时 |

**推荐**：坐标取 N02-25；车站 ID 取 ja.wikipedia 标题（同时记录 QID）；用 ja.wikipedia 坐标做 500 m 门限校验；Wikidata P625 只在前两者都缺时兜底。

### 2.8 站名匹配方案（同名站）

**问题规模（实测）[A]**：
- JR東日本 内部的同名异站只有 3 组，且都不会在 東京近郊区間 内相撞：大久保（中央線 / 奥羽線）、大沢（上越線 / 奥羽線）、根岸（根岸線 / 只見線）。
- 但放到全国，本次匹配到的 962 个车站条目里有 **80 个（8.3%）标题带括号消歧**，例如 `中野駅 (東京都)`、`神田駅 (東京都)`、`日野駅 (東京都)`、`高尾駅 (東京都)`、`大塚駅 (東京都)`、`橋本駅 (神奈川県)`、`中山駅 (神奈川県)`、`十日市場駅 (神奈川県)`、`小川町駅 (埼玉県)`、`梁川駅 (山梨県)`、`小野駅 (長野県)`。所以**不能按站名标签去 Wikidata 或别的全国数据里搜**。

**做法**：

1. **ID＝链接目标**。解析 駅一覧 表时取 wikilink 的目标而不是显示文字；用 §2.3 的调用（`redirects=1`）规范化，得到最终标题和 QID。标题就是全国唯一的车站 ID。
2. **连接键＝（正式路线, 规范化站名）**。N02 线名＝Wikipedia 线路条目名把「本線」换成「線」（東海道本線→東海道線、中央本線→中央線、東北本線→東北線、総武本線→総武線、信越本線→信越線；其余 33 条同名）。站名＝标题去掉末尾的「駅」和括号，再把「ヶ」换成「ケ」。
3. **距离门限**。N02 坐标与 Wikipedia 坐标相差 ≥500 m 的一律人工看。同名异站会在这里被拦下。
4. **合并**。跨线的同一车站按标题/QID 合并（N02 的 `group_code` 只在 300 m 内合并，東京 的京叶线站台会是另一组）。
5. **反向检查**。Wikipedia 表里有而 N02 没有的站（2026 年的变更、臨時駅 等）列出来人工处理。

**实测**（可在项目根目录直接运行）：

```bash
duckdb -no-agent -c "
CREATE MACRO norm(s) AS translate(s, 'ヶ', 'ケ');
CREATE MACRO km(lat1,lon1,lat2,lon2) AS 111.32*sqrt(pow(lat1-lat2,2)+pow((lon1-lon2)*cos(radians((lat1+lat2)/2)),2));
WITH wl AS (
  SELECT jawiki_line_article, jawiki_title, qid, lat, lon,
         regexp_replace(regexp_replace(jawiki_title, ' \(.*\)\$', ''), '駅\$', '') AS name
  FROM 'research/samples/jawiki_line_links_38lines.parquet'
), nn AS (
  SELECT line, station, avg(lat) AS lat, avg(lon) AS lon
  FROM 'research/samples/n02_25_station_jreast.parquet' GROUP BY 1,2
), j AS (
  SELECT wl.jawiki_line_article, nn.station, wl.jawiki_title, wl.qid,
         km(nn.lat,nn.lon,wl.lat,wl.lon) AS d_km
  FROM nn JOIN wl ON nn.line = replace(wl.jawiki_line_article,'本線','線')
                 AND norm(nn.station) = norm(wl.name)
)
SELECT count(*) AS pairs, count(DISTINCT jawiki_title) AS stations,
       count(*) FILTER (WHERE d_km >= 0.5) AS beyond_500m,
       round(median(d_km)*1000) AS med_m, round(max(d_km)*1000) AS max_m,
       count(DISTINCT jawiki_title) FILTER (WHERE jawiki_title LIKE '% (%') AS titles_with_disambiguator
FROM j;"
```

返回：`pairs=1032, stations=962, beyond_500m=0, med_m=30, max_m=423, titles_with_disambiguator=80`。
另外确认过：N02 侧 1,032 个（线, 站）组合**没有一个缺匹配**，也**没有一个对上多个候选标题**。逐行结果在 `research/samples/match_n02_x_jawiki_38lines.parquet`。

说明：这 38 条线是整条线（含区间外的部分，如 東北線 到 盛岡、常磐線 到 岩沼），所以 1,032 > 区间内的车站数。这里的候选集是「线路条目里出现的所有车站链接」，比主流程要用的「駅一覧 表的行」宽；主流程按表行做时还需要自己验证一次。**[C]**

---

## 3. 営業キロ 的独立校验源

先说结论：**没有找到开放许可、机器可读、到车站一级的 営業キロ 数据集**（查过 Wikidata、国土数値情報、ODPT 目录、GitHub、检索结果）。能用的是下面这些，按可信度排列。

### 3.1 JR東日本 有価証券報告書「線路及び電路施設」表（线・支线级，一次资料）**[A]**

- 文件：<https://disclosure2dl.edinet-fsa.go.jp/searchdocument/pdf/S100YC7N.pdf>（1,409,527 字节，本机 curl 直接 HTTP 200）。封面：「【提出日】2026年６月17日」「【事業年度】第39期(自 2025年４月１日 至 2026年３月31日)」「東日本旅客鉄道株式会社(E04147)」。
- 位置：PDF 第 47–50 页（页脚 47/182–50/182），「②　運輸事業　ａ　線路及び電路施設」。列：線路／区間／営業キロ(㎞)／単線、複線等別／駅数／軌間／電圧／変電所数。在来線 小计 6,108.0 km、1,618 站；合计 7,302.2 km、1,632 站。
- 注记原文：「区間欄中の(　)内の駅は、当該区間の駅数には含んでおりません。」
- 许可 **[A]**（EDINET 利用規約 <https://disclosure2dl.edinet-fsa.go.jp/guide/static/submit/WZEK0030.html>）：「本コンテンツ…は、どなたでも「公共データ利用規約（第1.0版）」（PDL1.0）に準拠した利用条件の下で、利用することができます。」出典写法：「出典：EDINET閲覧（提出）サイト（当該ページのURL）、PDL1.0（規約原文ページのURL）」。
  - PDL1.0 本文（<https://www.digital.go.jp/resources/open_data/public_data_license_v1.0>）另有一句：「数値データ、簡単な表・グラフ等は著作権による保護の対象ではありませんので、これらについては本利用ルールの適用はなく、自由に利用できます。」
  - **注意**同一规约的禁止事项：「スクレイピング等…を利用して本ウェブサイトからコンテンツを機械的に取得することは禁止します。…機械的に取得するには、API機能を利用してください」。所以这份 PDF **不要放进自动流水线反复抓**。做法：人工下载一次，把抽出的表存成 Parquet；或者注册 EDINET API。本次只下载了一次。

**实测命令**：

```bash
curl -sS -m 120 -A 'omawari-research/0.1' -o work/S100YC7N.pdf \
  'https://disclosure2dl.edinet-fsa.go.jp/searchdocument/pdf/S100YC7N.pdf' -w 'HTTP %{http_code} %{size_download}B\n'
pdftotext -layout work/S100YC7N.pdf work/S100YC7N.txt
grep -n '線路及び電路施設\|八高線' work/S100YC7N.txt
# -> 2772:  ａ    線路及び電路施設
# -> 2984:八高線    (八王子)〜(倉賀野)           92.0       単線     20        〃
```

与区间有关的行（节选；全部 67 行在 `research/samples/official_section_km_yuho_fy2025.parquet`）：

| 線路 | 区間 | 営業キロ |
|---|---|---:|
| 東海道線 | 東京〜熱海〔川崎及び横浜経由〕 | 104.6 |
| 東海道線 | (品川)〜(鶴見)〔新川崎経由〕 | 17.8 |
| 東海道線 | (鶴見)〜(東戸塚)〔横浜羽沢経由〕 | 16.0 |
| 中央線 | 神田〜代々木 | 8.3 |
| 中央線 | (新宿)〜塩尻〔みどり湖経由〕 | 211.8 |
| 中央線 | (岡谷)〜(塩尻)〔辰野経由〕 | 27.7 |
| 東北線 | (東京)〜(神田)〜盛岡〔王子及び仙台経由〕 | 535.3 |
| 東北線 | (日暮里)〜(赤羽)〔尾久経由〕 | 7.6 |
| 東北線 | (赤羽)〜(大宮)〔武蔵浦和経由〕 | 18.0 |
| 常磐線 | (日暮里)〜(岩沼)〔土浦経由〕 | 343.7 |
| 総武線 | (東京)〜銚子〔旭経由〕 | 120.5 |
| 総武線 | (錦糸町)〜(御茶ノ水) | 4.3 |
| 京葉線 | (東京)〜(蘇我) | 43.0 |
| 京葉線 | (市川塩浜)〜(南船橋)〔西船橋経由〕 | 11.3 |
| 武蔵野線 | (鶴見)〜(西船橋)〔東浦和経由〕… | 100.6 |
| 成田線 | (佐倉)〜(松岸) ／ (成田)〜(我孫子) ／ (成田)〜成田空港 | 75.4 ／ 32.9 ／ 10.8 |
| 八高線 | (八王子)〜(倉賀野) | 92.0 |
| 大糸線 | (松本)〜南小谷 | 70.1 |

- 这个 Parquet 是我**手工从 pdftotext 输出转录**的（表格跨行，没有写解析器）。做过两项检查：每个数字在 PDF 文本里的出现次数都够；按线合计后与 §3.2 的 38 条线合计全部相等。**[C]**
- 与 `research/area_sections.json`（55 条区间）对照的结果 **[C]**（DuckDB 连接，键＝线名 ＋ 起终点；命令在本小节末尾）：
  - **43 条直接相等**；
  - 4 条可用合计验证：中央本線 新宿–岡谷 200.1 ＋ 岡谷–塩尻（みどり湖経由）11.7 ＝ 211.8；京葉線 市川塩浜–西船橋 5.9 ＋ 西船橋–南船橋 5.4 ＝ 11.3；
  - 剩下 **8 条是登记区间的一部分**，有報 只能给上限，必须靠车站级来源验证：東海道本線 鶴見–羽沢横浜国大 8.8、武蔵野線 府中本町–西船橋 71.8、小海線 小淵沢–野辺山 23.4、大糸線 松本–白馬 59.7、東北本線 東京–黒磯 163.3、常磐線 日暮里–浪江 268.6、上越線 高崎–水上 59.1、水郡線 水戸–常陸大子 55.6。

对照命令（在项目根目录实测）：

```bash
duckdb -no-agent -c "
CREATE MACRO nl(s) AS replace(s,'本線','線');
CREATE MACRO ns(s) AS translate(s,'ヶ','ケ');
WITH a AS (SELECT id, line, \"from\" AS a_from, \"to\" AS a_to, via, eigyo_km FROM read_json('research/area_sections.json')),
     y AS (SELECT * FROM 'research/samples/official_section_km_yuho_fy2025.parquet'),
     x AS (SELECT a.*, y.eigyo_km AS yuho_km
           FROM a LEFT JOIN y ON nl(a.line)=y.line_yuho
            AND ((ns(a.a_from)=ns(y.y_from) AND ns(a.a_to)=ns(y.y_to)) OR (ns(a.a_from)=ns(y.y_to) AND ns(a.a_to)=ns(y.y_from))))
SELECT count(*) AS sections,
       count(*) FILTER (WHERE abs(yuho_km-eigyo_km) < 0.05) AS equal_km,
       count(*) FILTER (WHERE yuho_km IS NULL) AS no_registered_section,
       count(*) FILTER (WHERE abs(yuho_km-eigyo_km) >= 0.05) AS differ
FROM x;"
# -> sections=55, equal_km=43, no_registered_section=11, differ=1
```

`differ=1` 是 中央本線 岡谷–塩尻（みどり湖経由）11.7：起终点相同，被连到了 有報 的「(岡谷)〜(塩尻)〔辰野経由〕27.7」。它和 `no_registered_section` 的 11 条合起来，就是上面说的 4 条（用合计验证）＋ 8 条（部分区间）。

### 3.2 JR東日本「路線別ご利用状況」PDF（线合计，一次资料）**[A]**

- 官方页已搬到 <https://www.jreast.co.jp/company/data/rosen_avr/>；PDF 是 <https://www.jreast.co.jp/rosen_avr/pdf/rosen02.pdf>（「路線別ご利用状況（2020～2024年度）」）。直接访问 403，用快照 <https://web.archive.org/web/20261203231453/https://www.jreast.co.jp/rosen_avr/pdf/rosen02.pdf>。
- 时点：页面写「区間及び営業キロは2024年度末時点のデータを表記しています」。CDX 显示 2025-09-13 到 2026-12-03 的 4 个快照 digest 相同（`GNRTBRUV…`），即这段时间文件没变。
- 口径：页面写「路線の線名および区間は「鉄道事業基本計画」として届出しているものに準拠しています。」每条线只有一个合计 営業キロ（含货运支线），分段只给通过人员不给公里数。例：山手線 品川～田端（新宿経由）20.6；埼京線 池袋～赤羽 5.5；東海道本線 168.7；総武本線 145.4；中央本線 247.8；八高線 八王子～倉賀野 92.0；大糸線 松本～南小谷 70.1。
- 与 §3.1 的关系：两份官方文件共有的 38 条线，合计**全部相等** **[C]**（如 東海道 104.6＋17.8＋19.5＋16.0＋2.3＋8.5＝168.7）。所以它不提供新信息，作为 §3.1 转录的校验用。
- 许可 **[A]**：JR東日本 网站规约（快照 <https://web.archive.org/web/20261117005204/https://www.jreast.co.jp/site/rules.html/>）：「当サイト上に掲載されている全ての写真、社名ロゴ、画像、文章等のデータ等の利用については、複製・転用・転載・電磁的加工・送信・頒布・二次的使用・その他これらに類する全ての行為も含め、一切お断りいたします。」因此**不转载这份 PDF 及其表格**，只引用个别数字并注明出处；需要成表时用 EDINET 那份。样本目录里没有存它的派生表。

**实测命令**：

```bash
curl -sS -m 120 -A 'omawari-research/0.1' -o work/rosen02.pdf \
  'https://web.archive.org/web/20261203231453id_/https://www.jreast.co.jp/rosen_avr/pdf/rosen02.pdf' -w 'HTTP %{http_code} %{size_download}B\n'
pdftotext -layout work/rosen02.pdf work/rosen02.txt && grep -n '八高線\|山手線' work/rosen02.txt
# -> 1     山手線   品川～田端（新宿経由）               20.6    813,877 …
# -> 30   八高線    八王子～倉賀野                  92.0     6,268 …
```

### 3.3 en.wikipedia 线路条目的 Distance 表（车站级，CC BY-SA 4.0）**[B]**

- 与 ja.wikipedia 是不同编辑者分别维护的文本，可以抓出转录错误；但最终来源相同（JR 的公布值），不能算完全独立。
- 实测 **[A]**：`Hachikō Line`（rev 1380800686，2026-10-18）与 ja `八高線`（rev 111995997，2026-12-02）逐站比较累计 営業キロ，**24 站全部一致**（八王子 0.0 … 倉賀野 92.0、高崎 96.4）。结果在 `research/samples/hachiko_km_ja_vs_en.parquet`。
- 格式不统一 **[A]**：抽查 12 个条目（Tōkaidō Main Line、Chūō Main Line、Tōhoku Main Line、Utsunomiya Line、Musashino Line、Jōetsu Line、Jōban Line、Sōbu Main Line、Koumi Line、Ōito Line、Suigun Line、Karasuyama Line）都有 Distance 列，但只有一部分用 `{{lang|ja|…}}` 和 `{{cvt|…|km}}`，多数是裸数字、没有日文站名。
- 所以连接键应当用 **QID**：en 表里的车站链接 → en.wikipedia API `pageprops.wikibase_item` → 与 ja 侧的 QID 相连。比较**站间距离**而不是累计值（两边起点可能不同）。

**实测命令**（取 wikitext；ja 侧同理把域名换成 `ja.wikipedia.org`、标题换成 `八高線`）：

```bash
curl -sS -G 'https://en.wikipedia.org/w/api.php' -A 'omawari-research/0.1' \
  --data-urlencode 'action=query' --data-urlencode 'format=json' --data-urlencode 'formatversion=2' \
  --data-urlencode 'prop=revisions' --data-urlencode 'rvprop=content|timestamp|ids' --data-urlencode 'rvslots=main' \
  --data-urlencode 'redirects=1' --data-urlencode 'titles=Hachikō Line' -o work/hachiko_en.json
```

表行长这样：`|{{STN|Kita-Hachiōji|x}}<br>{{lang|ja|北八王子}}` / `|align=right|{{cvt|3.1|km|abbr=values}}` / `|align=right|{{cvt|3.1|km|abbr=values}}`。

### 3.4 ja.wikipedia 车站条目 infobox 的 `キロ程`（车站级，CC BY-SA 4.0）**[B]**

- 与线路条目的 駅一覧 表是两处分别维护的文本。实测 **[A]**（`rvsection=0`）：
  - `北八王子駅`：`キロ程 = 3.1`、`起点駅 = [[八王子駅|八王子]]`
  - `高麗川駅`：`キロ程1 = 31.1`（八高線）、`キロ程2 = 30.6`（川越線）
  - `倉賀野駅`：`キロ程2 = 92.0&nbsp;km（[[八王子駅|八王子]]起点）<br />[[高麗川駅|高麗川]]から60.9`
  - `大久保駅 (東京都)`：`キロ程 = 1.4&nbsp;km（[[新宿駅|新宿]]起点）<br />[[千葉駅|千葉]]から47.8`
- 是自由文本，取第一个数字并配合 `所属路線N`/`起点駅N`。有的条目在第 0 节取不到（实测 `拝島駅` 没有返回这些字段），所以覆盖不完整，只能当补充。

### 3.5 Wikidata P2043（线合计，CC0）**[B]**

- 实测 **[A]**：運営者 为 JR東日本 的线路条目 101 个，其中 92 个带 P2043、84 个带 P465。例：八高線 92.0、烏山線 20.4、久留里線 32.2、相模線 33.3、赤羽線 5.5、鶴見線 9.7、京葉線 43.0、総武本線 120.5。
- 口径不一：山手線 34.5（环线运行系统）、中央本線 424.6（含 JR東海）、大糸線 105.4（含 JR西日本）、武蔵野線 117.1。数值多半是从 Wikipedia 搬来的，价值低于 §3.1。样本：`research/samples/wikidata_jreast_lines.parquet`。

### 3.6 用坐标做几何下界检查（CC BY 4.0，粗校验）**[C]**

- 站间 営業キロ 不应明显小于两站的直线距离。实测 八高線 22 个站间：営業キロ ÷ 直线距离 的范围是 **0.986–1.488**（合计 92.0 km 对直线 85.1 km）。建议规则：比值 < 0.95 或 > 2.5 的站间标红。它能抓到串行、漏行、小数点错位。
- N02 线路形状的总长**不适合**做精确校验。实测 22 条线：久留里線 32.20（官方 32.2）、吾妻線 55.30（55.3）、烏山線 20.41（20.4）、相模線 33.36（33.3）很接近，但 高崎線 79.99（74.7，+7.1%）、青梅線 39.36（37.2，+5.8%）、赤羽線 6.09（5.5，+10.8%）偏大，因为 N02 把并行线和站内线段都算进去了。

### 3.7 推荐的校验流程

1. **表内自洽**：駅間 之和＝累計 之差；同一车站在不同线路条目里出现时，分岔站的数值互相一致。
2. **线・支线合计** 对 `official_section_km_yuho_fy2025.parquet`（55 条里 47 条能验到）。
3. **车站级** 对 en.wikipedia 表（QID 连接，比站间距离），重点覆盖 §3.1 里验不到的 8 条区间。
4. **补充** 对车站条目 `キロ程`。
5. **几何下界**（§3.6）。
6. 任何一项不一致都人工对照 JR 时刻表等纸质资料，并在数据里记下改动。

---

## 4. 路线颜色（hex）

### 4.1 有没有官方 hex

- **没有找到 JR東日本 公布的 hex 色值表** **[C]**（官网 403，检索无结果）。
- 官方的「東京近郊路線図」PDF（<https://www.jreast.co.jp/map/pdf/map_tokyo.pdf>，快照 <https://web.archive.org/web/20261117035355/https://www.jreast.co.jp/map/pdf/map_tokyo.pdf>；PDF 元数据 CreationDate 2026-02-03、ModDate 2026-02-16、Adobe Illustrator、PDF/X-4）里，路线是用 **DeviceCMYK** 描的 **[A]**（`mutool trace` 实测）。线宽 9.118 的描边颜色有：`0 .03 .08 .4`（14 条）、`.9 .45 0 0`（12）、`.05 1 1 0`（7）、`0 .8 1 0`（6）、`0 .15 1 0`（5）、`0 .55 1 0`（4）、`.55 0 1 0`（4）、`.9 0 .05 0`（3）等。
- 因此流传的 hex 都是 CMYK 的换算值，换算方法不同数值就不同 **[C]**。例如 山手線：ja.wikipedia `#9acd32`、Mini Tokyo 3D `#80C342`、OSM `#B1CB39`、Wikidata `#9acd32`；八高線：ja.wikipedia `#a8a39d`、en 模块 `#a09d94`、Wikidata `#a9a9a9`。CMYK 值与具体哪条线的对应我没有逐一确认。
- 结论：讲解页面选一套自洽的即可，注明「非官方色值」。

### 4.2 推荐来源：ja.wikipedia（CC BY-SA 4.0）**[B]**

**(a) 线路条目 infobox 的 `路線色`**。一次 API 调用取 38 个条目的第 0 节，实测 36 个有 hex：

| 线 | 路線色 | 路線色2 | | 线 | 路線色 | 路線色2 |
|---|---|---|---|---|---|---|
| 山手線 | #9acd32 | | | 東北本線 | `mediumseagreen`（CSS 色名，是东北地区的颜色） | |
| 赤羽線 | #00ac9a | | | 常磐線 | #3333ff | |
| 南武線 | #ffd400 | | | 川越線 | #00ac9a | #a8a39d |
| 鶴見線 | #ffd400 | | | 高崎線 | #f68b1e | |
| 武蔵野線 | #f15a22 | | | 上越線 | #00b3e6 | |
| 横浜線 | #9acd32 | | | 吾妻線 | #0f5474 | |
| 根岸線 | #00b2e5 | | | 両毛線 | #ffd400 | |
| 横須賀線 | #0067C0 | | | 水戸線 | #3333ff | |
| 相模線 | #009793 | | | 日光線 | #880022 | |
| 伊東線 | #22aa33 | | | 烏山線 | #339966 | |
| 青梅線 | #f15a22 | | | 水郡線 | #368c44 | |
| 五日市線 | #f15a22 | | | 信越本線 | #80c241 | #00b3e6 |
| 八高線 | #a8a39d | #b4aa96 | | 総武本線 | #ffc20d | |
| 小海線 | #41934c | | | 京葉線 | #C9252F | |
| 篠ノ井線 | #d56a29 | | | 外房線 | #db4028 | |
| 大糸線 | #9370db | #0072ba | | 内房線 | #00b2e5 | |
| 東海道本線 | （空） | | | 成田線 | #00b261 | |
| 中央本線 | （空） | | | 鹿島線 | #c56e2e | |
| | | | | 久留里線 | #00B5AD | |
| | | | | 東金線 | #f15a22 | |

**(b) 条目「日本の鉄道ラインカラー一覧」**（rev 111206322，2026-09-29）的「東日本旅客鉄道（JR東日本）」一节。案内色 的出处脚注是 JR東日本「東京近郊路線図」PDF。页内注释写着鉄道PJ 有「このページの色を使う」的规则。用它补 (a) 的空缺和运行系统的颜色：

| 系统 | hex | | 系统 | hex |
|---|---|---|---|---|
| 東海道線・伊東線（JT） | #f68b1e | | 中央線快速・青梅線・五日市線（JC） | #f15a22 |
| 宇都宮線・高崎線（JU） | #f68b1e | | 中央・総武線各駅停車（JB） | #ffd400 |
| 京浜東北線・根岸線（JK） | #00b2e5 | | 中央本線（高尾以西／大月以西、辰野支線） | #0074be |
| 横須賀・総武快速線（JO） | #0067c0 | | 常磐線快速・各駅停車（JJ／JL） | #00b261 |
| 埼京線（JA） | #00ac9a | | 湘南新宿ライン（JS） | #e31f26 |
| 横浜線（JH） | #80c342 | | 上野東京ライン | #91278f |
| 八高線（高麗川 - 倉賀野） | #b4aa96 | | 信越本線（篠ノ井 - 長野） | #00b1dd |
| 大糸線（長野エリア） | #a583a1 | | 信越線（高崎 - 横川） | `yellowgreen` |

- 这一节**没有 水郡線**（用 (a) 的 #368c44）。
- 干线的建议取法 **[C]**：東海道本線→#f68b1e；東北本線（東京–黒磯）→#f68b1e；中央本線 東京側→#f15a22、高尾以西→#0074be；総武本線 錦糸町–千葉 可用 #ffd400（緩行）或 #0067c0（快速），千葉以東 #ffc20d；常磐線→#00b261（快速）或 #3333ff（中距離）。CSS 色名要先转成 hex。
- 同一条线两处数值不同的例子：横浜線 (a) #9acd32 / (b) #80c342；大糸線 (a) #9370db / (b) #a583a1。取哪个都行，保持一致。

**实测命令**：

```bash
curl -sS -G 'https://ja.wikipedia.org/w/api.php' -A 'omawari-research/0.1' \
  --data-urlencode 'action=query' --data-urlencode 'format=json' --data-urlencode 'formatversion=2' \
  --data-urlencode 'prop=revisions|pageprops' --data-urlencode 'ppprop=wikibase_item' \
  --data-urlencode 'rvprop=content|timestamp|ids' --data-urlencode 'rvslots=main' --data-urlencode 'rvsection=0' \
  --data-urlencode 'redirects=1' \
  --data-urlencode 'titles=東海道本線|山手線|赤羽線|南武線|鶴見線|武蔵野線|横浜線|根岸線|横須賀線|相模線|伊東線|中央本線|青梅線|五日市線|八高線|小海線|篠ノ井線|大糸線|東北本線|常磐線|川越線|高崎線|上越線|吾妻線|両毛線|水戸線|日光線|烏山線|水郡線|信越本線|総武本線|京葉線|外房線|内房線|成田線|鹿島線|久留里線|東金線' \
  -o work/line_infobox.json -w 'HTTP %{http_code}\n'
# 然后用正则  \|[ \t]*(路線色\d*)[ \t]*=[ \t]*([^\n|]*)  取值。
# 注意等号后面不能用 \s*：值为空时会吃掉换行、取到下一行（東海道本線、中央本線 就是空值）。
```

样本：`linecolor_jawiki_infobox_38lines.parquet`（38 行）、`linecolor_jawiki_list_jreast.parquet`（78 行，含区间外的线）。

### 4.3 其他颜色来源

| 来源 | 实测 | 评价 |
|---|---|---|
| en.wikipedia `Module:Adjacent stations/JR East`（CC BY-SA 4.0）<https://en.wikipedia.org/wiki/Module:Adjacent_stations/JR_East> | `index.php?title=Module:Adjacent stations/JR East&action=raw` 返回 31,885 字节 Lua；抽出 90 条线路颜色（如 Hachiko `a09d94`、Keiyo `d01827`、Musashino Line `eb5a28`、Chuo `dd6935`） **[A]** | 机器可读性最好，但数值与日文侧不同；作备选。样本 `linecolor_enwiki_module_jreast.parquet` |
| Wikidata P465（CC0） | 38 条线都有值，但多为 CSS 色名的近似（京葉線 `#dc143c`、小海線 `#008000`、常磐線 `#0000ff`）；成田線 有两个值 **[A]** | 不推荐 |
| station_database `line.csv` 的 `color` | 如 JR山手線 `#9ACD32`、JR中央線(快速) `#F15A22`、JR八高線 `#A8A39D`；JR中央本線(東京～塩尻) `#0000FF` **[A]** | 许可证不清（§2.4），不需要 |
| OSM relation 的 `colour` | JR山手線 `#B1CB39`、八高線 `#A8A39D`；烏山線 没有 **[A]** | 不全，ODbL，不需要 |
| Mini Tokyo 3D `railways.json` | 本地已有文件里 56 条 JR東日本 线有 `color`，数值与 (b) 基本一致（山手線 `#80C342`） **[A]** | 上游是 ODPT（§5.2），不用 |

---

## 5. 被拒绝的数据源

### 5.1 farert（Farert Database，作者 Sutezo）——拒绝 **[A]**

- 本次没有下载，也没有读取数据库本体。许可证文本来自项目里已有的两份文件（`data/raw/farert/利用許諾.txt`，落款「2025年8月1日 Sutezo」；`data/raw/farert/EULA.txt`）：
  - 「本データの使用は学習目的に限ります」
  - 「本データは第三者への譲渡,配布を禁じます」
  - 「本データは営利・非営利目的に関わらず2次利用を禁じます」
  - 「本データを使用した製作物の公開、譲渡、電子データ流通を禁ずる」
  - EULA：「データを改変し、独自の成果物として発表・公開すること。」列为禁止行为；「Use for commercial purposes or for creating derivative works is prohibited.」
- 结论：公开的讲解页面属于「本データを使用した製作物の公開」，直接被禁止。即使只用来做内部校验，也建议不用，以免成果的来源说不清。
- 仓库的公开 URL 我没有确认到（猜测的地址返回 404），上面的引文只对应本地那两份文件。**[C]**

### 5.2 ODPT（公共交通オープンデータセンター）的 JR東日本 数据——拒绝 **[A]**

- 目录页 <https://ckan.odpt.org/dataset/jreast__r_station> 与 <https://ckan.odpt.org/dataset/jreast__r_route>：许可证栏「公共交通オープンデータチャレンジ限定ライセンス」，说明「【チャレンジ2026限定】」「東日本旅客鉄道(JR東日本)の関東エリアの一部の路線についての駅情報を提供します。」
- 开发者站 <https://developer.odpt.org/terms>（页面是 JS 应用，文字取自其脚本包）：「一部の組織が提供するデータについては、「公共交通オープンデータチャレンジ限定ライセンス」が適用されており、公共交通オープンデータチャレンジ開催期間中、チャレンジへの作品応募を前提として、ご利用いただけます。」「このデータはチャレンジ期間中のみ利用できます。」
- 结论：用途和期间都受限，覆盖也只有关东的一部分线，没有 営業キロ。限定ライセンス 的全文没有取到（JS 页面）。

### 5.3 m77so/jrfare——拒绝 **[A]**

- <https://github.com/m77so/jrfare> 的 `readme.md`：「CC-BY-NC-SA-4.0」「一部のデータは「MARS for MS-DOS（SWA作）」のデータを基にしています．」
- 非商用 ＋ 相同方式共享，而且上游（SWA 的数据）的条件不明。不用。

### 5.4 piuccio/open-data-jp-railway-stations——拒绝 **[A]/[C]**

- 没有 LICENSE 文件；上游是 駅データ.jp 与 ODPT 的「api-tokyochallenge」数据（当年的比赛数据）。README 自己也写「the result is not complete」。许可证链不清、数据陈旧。

### 5.5 JR東日本 网站内容（PDF、路线图、网页表格）——不转载 **[A]**

- 规约原文见 §3.2。数字事实可以引用并注明出处；文件、图片、整张表不放进发布物。

### 5.6 项目内现有数据的提示（超出本任务，但与发布直接相关）**[A]/[C]**

- `src/build_data.py` 开头写着「Parse the farert line table (TSV text) -> Parquet (via DuckDB)」，输入是 `data/raw/farert/jrdbNewest.txt`，输出 `data/parquet/farert_line_rows.parquet`、`tokyo_stations.parquet`、`tokyo_segments.parquet`。`src/pipeline.py` 也引用同一个文件。按 §5.1，这些派生物都不能进入公开成果。我没有读这些 Parquet 的内容。
- `data/raw/mini-tokyo-3d/`：仓库 LICENSE 是 MIT（「Copyright (c) 2019-2026 Akihiko Kusanagi」），但 README 写「The data for this visualization are sourced from the Public Transportation Open Data Center」，构建还需要「Challenge 2026」的令牌。其中 JR東日本 的时刻表、车站数据若来自 §5.2 的限定数据，MIT 并不能消除上游的限制。**[C]** 这属于时刻表数据源的问题，需要负责那部分的环节单独确认。

---

## 6. 发布时的许可证组合与署名 **[C]**

- 组合：Wikipedia（CC BY-SA 4.0）＋ N02（CC BY 4.0 / PDL1.0）＋ Wikidata（CC0）＋ EDINET（PDL1.0）。CC BY 4.0 和 CC0 的内容可以并入 CC BY-SA 4.0 的派生物，所以**派生数据表整体按 CC BY-SA 4.0 发布**即可。不要并入 ODbL（OSM）数据。
- 建议的署名文字：
  - 「駅一覧・営業キロ：ウィキペディア日本語版 各路線記事（CC BY-SA 4.0）をもとに作成」，并附条目名、revid、取得日的清单（流水线里把 revid 存进 Parquet）。
  - 「駅座標：「国土数値情報（鉄道データ）」（国土交通省）（https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-N02-2025.html）をもとに作成」。
  - 「営業キロの照合：東日本旅客鉄道 有価証券報告書 第39期、出典：EDINET閲覧（提出）サイト、PDL1.0」。
  - 路线颜色：「ウィキペディア日本語版による非公式の色値」。

### 建议的 Parquet 表（DuckDB 读写）

| 文件 | 主键 | 主要列 |
|---|---|---|
| `stations.parquet` | `station_id`（jawiki 标题） | `qid`, `name`, `lat`, `lon`, `coord_source`, `jawiki_lat`, `jawiki_lon`, `coord_diff_m` |
| `line_stations.parquet` | `line`, `branch`, `seq` | `station_id`, `km_cum`, `km_interval`, `src_title`, `src_revid`, `src_timestamp` |
| `lines.parquet` | `line` | `kind`（幹線/地方交通線）, `n02_line`, `color_hex`, `color_source` |
| `xcheck_official.parquet` | `line`, `section` | 官方值、表内合计、差 |
| `xcheck_enwiki.parquet` | `qid_from`, `qid_to` | 两侧站间距离、差、`en_revid` |

---

## 7. 样本文件（`research/samples/`，全部由 DuckDB 写出）

| 文件 | 行数 | 来源 / 许可证 | 列 |
|---|---:|---|---|
| `n02_25_station_jreast.parquet` | 1,804 | N02-25，JR東日本 全部行 / CC BY 4.0 | line, operator, station, station_code, group_code, lon, lat, platform_wkt |
| `wikidata_jreast_stations.parquet` | 1,740 | Wikidata SPARQL（2026-12-08）/ CC0 | qid, jawiki_title, lat, lon, p81_lines_ja |
| `wikidata_jreast_lines.parquet` | 106 | Wikidata SPARQL / CC0 | qid, jawiki_title, label_ja, p2043_length, unit, p465_hex |
| `jawiki_line_links_38lines.parquet` | 2,585 | ja.wikipedia API `generator=links` / CC BY-SA 4.0 | jawiki_line_article, jawiki_title, qid, lat, lon |
| `match_n02_x_jawiki_38lines.parquet` | 1,032 | 上两者的匹配结果（§2.8） | jawiki_line_article, n02_station, n02_lat, n02_lon, jawiki_title, qid, diff_m |
| `official_section_km_yuho_fy2025.parquet` | 67 | 有価証券報告書 第39期，手工转录 / PDL1.0 | line_yuho, section, y_from, y_to, eigyo_km, source, source_url, as_of |
| `hachiko_km_ja_vs_en.parquet` | 24 | ja / en Wikipedia 八高線 / CC BY-SA 4.0 | station, jawiki_title, km_ja_table, km_en_table, agree |
| `linecolor_jawiki_infobox_38lines.parquet` | 38 | ja.wikipedia 线路条目 infobox / CC BY-SA 4.0 | jawiki_title, qid, color1, color2, revid, rev_timestamp |
| `linecolor_jawiki_list_jreast.parquet` | 78 | ja.wikipedia「日本の鉄道ラインカラー一覧」/ CC BY-SA 4.0 | section, label, symbol, hex, wikitext_revid |
| `linecolor_enwiki_module_jreast.parquet` | 90 | en.wikipedia Module / CC BY-SA 4.0 | key, hex, title |
| `osm_route_relations.parquet` | 10 | Overpass / ODbL（仅作样本，勿并入成果） | @type, @id, name, ref, route, operator, colour, from, to, wikidata |
| `osm_hachiko_stop_nodes.parquet` | 9 | Overpass / ODbL（同上） | @type, @id, @lat, @lon, name, railway, public_transport, operator, wikidata |

读取示例：`duckdb -c "SELECT * FROM 'research/samples/official_section_km_yuho_fy2025.parquet' WHERE line_yuho='中央線'"`。

`linecolor_jawiki_list_jreast.parquet` 是粗解析的结果，个别行的 `symbol` 列混进了备注文字，使用前请对照原条目。

---

## 8. 未决问题

1. N02-25 的时点是 2025-12-31。2026 年内 東京近郊区間 是否有车站新设、改名、废止，本报告没有找到，但也没有逐站核对；主流程要做 §2.8 第 5 步的反向检查。
2. §3.1 里验不到的 8 条「部分区间」的 営業キロ，只能靠 en.wikipedia 和车站条目来交叉验证，两者与主表同源。若要一次资料，需要人工查 JR 时刻表的 営業キロ 栏（有版权，只能核对不能转载）。
3. en.wikipedia 的 38 条线路表格式不统一，本次只完整比对了 八高線。其余线路需要按 QID 连接的通用解析器，工作量未估。
4. JR東日本 路线颜色没有官方 hex。CMYK 值与各条线的对应关系没有逐一确认。
5. farert 仓库的公开 URL 没有确认到；ODPT「チャレンジ限定ライセンス」的全文没有取到。
6. 项目里已有的 farert 派生 Parquet 和 Mini Tokyo 3D 时刻表数据的处置（§5.6），需要负责的环节决定。

---

## 附录 A. 脚本

### A.1 `scripts/zipget.py`——用 HTTP Range 只取远程 zip 的一个成员

```python
# usage: python3 -I zipget.py <zip-url> <member-suffix> <out-path>
import sys, struct, zlib, urllib.request
url, want, out = sys.argv[1:4]
UA={'User-Agent':'omawari-research/0.1'}
def rng(a,b):
    return urllib.request.urlopen(urllib.request.Request(url,headers={**UA,'Range':f'bytes={a}-{b}'}),timeout=120).read()
size=int(urllib.request.urlopen(urllib.request.Request(url,method='HEAD',headers=UA),timeout=60).headers['Content-Length'])
tail=rng(size-65536,size-1)
i=tail.rfind(b'PK\x05\x06')
n,cdsize,cdoff=struct.unpack('<HII',tail[i+10:i+20])
cd=rng(cdoff,cdoff+cdsize-1)
p=0
while p<len(cd):
    (sig,vm,vn,fl,cm,mt,md,crc,cs,us,nl,el,cl,dn,ia,ea,off)=struct.unpack('<IHHHHHHIIIHHHHHII',cd[p:p+46])
    name=cd[p+46:p+46+nl].decode('utf-8' if fl&0x800 else 'cp932','replace')
    p+=46+nl+el+cl
    if name.endswith(want):
        lh=rng(off,off+29)
        lnl,lel=struct.unpack('<HH',lh[26:30])
        data=rng(off+30+lnl+lel, off+30+lnl+lel+cs-1)
        raw=zlib.decompress(data,-15) if cm==8 else data
        assert len(raw)==us and (zlib.crc32(raw)&0xffffffff)==crc
        open(out,'wb').write(raw)
        print(f'extracted {name}: {cs} compressed -> {us} bytes -> {out}')
        break
else:
    sys.exit('member not found')
```

N02-25 zip 的成员（实测列出）：`N02-25_GML/UTF-8/N02-25_Station.geojson`（375,657 → 3,261,590 字节）、`N02-25_GML/UTF-8/N02-25_RailroadSection.geojson`（2,479,353 → 14,239,859 字节）、`N02-25_GML/KS-META-N02-25.xml`，以及 Shift-JIS / UTF-8 两套 Shapefile 和 GML。

### A.2 `scripts/wp_line_links.py`——线路条目里链接到的车站条目（带 QID、坐标、429 退避）

```python
# usage: python3 -I wp_line_links.py out.csv 八高線 中央本線 ...
import sys, json, csv, time, urllib.parse, urllib.request, urllib.error
API='https://ja.wikipedia.org/w/api.php'; UA={'User-Agent':'omawari-research/0.1'}
def get(q):
    for attempt in range(6):
        try:
            return json.load(urllib.request.urlopen(urllib.request.Request(API+'?'+urllib.parse.urlencode(q),headers=UA),timeout=60))
        except urllib.error.HTTPError as e:
            if e.code not in (429,503): raise
            wait=int(e.headers.get('Retry-After') or 0) or 5*(2**attempt)
            print(f'HTTP {e.code}; sleeping {wait}s', file=sys.stderr); time.sleep(wait)
    raise SystemExit('gave up')
out=csv.writer(open(sys.argv[1],'w',newline='',encoding='utf-8'))
out.writerow(['line_article','title','qid','lat','lon'])
for line in sys.argv[2:]:
    pages={}; cont={}
    while True:
        d=get({'action':'query','format':'json','formatversion':'2','generator':'links','titles':line,
           'gplnamespace':'0','gpllimit':'max','prop':'pageprops|coordinates','ppprop':'wikibase_item',
           'colimit':'max','redirects':'1','maxlag':'5',**cont})
        for p in d.get('query',{}).get('pages',[]):
            e=pages.setdefault(p['title'],{})
            if 'pageprops' in p: e['qid']=p['pageprops'].get('wikibase_item')
            if 'coordinates' in p: e['lat']=p['coordinates'][0]['lat']; e['lon']=p['coordinates'][0]['lon']
        if 'continue' not in d: break
        cont=d['continue']; time.sleep(1.5)
    n=0
    for t,e in sorted(pages.items()):
        if '駅' in t and e.get('lat') is not None:
            out.writerow([line,t,e.get('qid'),e['lat'],e['lon']]); n+=1
    print(line, len(pages), 'links ->', n, 'station-like with coordinates', file=sys.stderr)
    time.sleep(1.5)
```

实测输出（节选）：`八高線 473 links -> 42`、`中央本線 1144 links -> 155`、`東北本線 1340 links -> 245`、`東海道本線 1761 links -> 319`、`常磐線 1046 links -> 144`。分两批跑完 38 条线，共遇到 7 次 429，每次按 `Retry-After` 等 13–41 秒后继续。
