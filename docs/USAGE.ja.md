# ezncz 日本語ガイド

Netcad の NCZ 図面を Python、Rust、WebAssembly から読み取れます。まず [検証済みのファイル一覧](VALIDATION.md) で対象バージョンと確認範囲を確認してください。バイナリの配置と推定を含む項目は [NCZ_FORMAT.md](NCZ_FORMAT.md) にまとめています。

## 手元の図面を開く

ビルド済みの `dist/ezncz-viewer.html` がある場合は、この1ファイルをChromeで開き、NCZをドラッグ＆ドロップします。初回の読込にもサーバーやPythonは必要ありません。モデル空間のレイヤー切替、図形選択、地番・GISキー・文字の検索に対応しています。索引番号が分かる場合は `#61` のように入力できます。`File details` はヘッダー・座標系・診断、`Record JSON` は選択したレコードの情報を表示します。長いJSONは表示を省略します。

ブラウザ版は128 MiBまでのファイルが対象で、Web WorkerとOffscreenCanvasを使います。シンボルやブロック参照、スマートオブジェクトは簡易表示です。単体HTMLの生成手順は [WebAssembly](../README.md#webassembly) にあります。

ソースからビルドする場合は Python 3.10 以上、Rust 1.88 以上を用意します。次のコマンドはリポジトリのルートで実行します。

```sh
uv sync --locked --all-extras
uv run --all-extras ezncz info drawing.ncz --decode
uv run --all-extras ezncz convert drawing.ncz review.html
```

`review.html` をブラウザで開くと、レイヤーの検索・表示切替、ドラッグ移動、拡大縮小、選択した図形の情報表示ができます。左上の検索欄で地番・文字・GISクラス・参照キーを検索できます。合成サンプルの `ornek_imar_projesi.ncz` では `101/1` で検索すると区画を拡大し、クラス名・参照キー・先頭座標・頂点数を表示します。ファイルをサーバーに送信する必要はありません。

pip を使う場合は `python -m pip install .` で読込・SVG・HTMLが利用できます。変換機能をすべて使う場合は `python -m pip install ".[all]"` を実行します。PDFにはOS側のCairoライブラリも必要です。

## 共有資料のサンプルで試す

第三者の図面はソースや配布物に含めていません。[取得元とSHA-256](../tests/corpus.json) を確認し、必要なファイルを指定します。スクリプトは一致したデータだけを `.internal/corpus/` に保存します。取得済みファイルは再検査します。

```sh
uv run --all-extras python scripts/fetch_corpus.py turkiye.NCZ ornek_100.ncz ornek_imar_projesi.ncz
uv run --all-extras ezncz info .internal/corpus/turkiye.NCZ --decode
uv run --all-extras ezncz convert .internal/corpus/ornek_imar_projesi.ncz review.html
uv run --all-extras ezncz convert .internal/corpus/ornek_imar_projesi.ncz review.dxf --strict
```

`turkiye.NCZ` のモデル空間は2,667件、レイヤーは51件です。ヘッダーの宣言値は2,669件なので `count_mismatch` が出ます。`ornek_100.ncz` と `ornek_imar_projesi.ncz` は合成データで、後者では最終レイヤーのスタイル情報がないため `short_layer_table` が出ます。

## Pythonから地番・線分・GIS属性を取得する

```python
import ezncz

doc = ezncz.readfile(".internal/corpus/ornek_imar_projesi.ncz")
for layer in doc.layers:
    print(layer.id, layer.name, layer.rgb)

for entity in doc.query("LINE TEXT"):
    print(entity.type, entity.layer, entity.position)

for parcel in doc.query("POLYGON"):
    print(parcel.label, parcel.points, parcel.attributes)
    print(parcel.class_name, parcel.key, parcel.closed)
    print(parcel.area_xy, parcel.length_xy, parcel.path_value)

for note in doc.diagnostics:
    print(note.code, note.offset, note.message)
```

`layer.visible` は、保存したときにそのレイヤーが表示されていたかどうかです。8.x で保存した図面だけ `True` / `False` になり、それより古い図面では `None` です。根拠は2件の図面の埋め込みプレビューで、暫定の扱いです（[NCZ_FORMAT.md](NCZ_FORMAT.md#header-and-layers)）。読み取りと書き出しはすべてのレイヤーを残します。

- 座標は `(東方向, 北方向, 標高)` の順で、通常のCADのXYに合わせています。元の単位を維持し、角度はラジアンで返します。
- 閉じた面には始点が末尾に繰り返される形式と、フラグだけで閉じる形式があります。`closed` で判定してください。
- `area_xy` は頂点から計算した平面積、`length_xy` は折れ線の長さまたは区画の周長です。どちらも元のXY座標で計算します。`path_value` はファイルに保存された別の数値です。開いた折れ線にも値があり、登記面積としては未確認です。
- `attributes` は図形に書かれたクラス名と参照キーです。`doc.tables` で図中の表をまとめて取得できます。外部DBの行を自動取得する機能はありません。
- `doc.metadata.schemas` はテーブル定義、`doc.metadata.references` は外部参照情報、`doc.projection` は座標系の宣言です。外部ファイル、SQL、マクロは実行しません。
- `doc.raw(entity)` は元の図形ブロックを返します。直前の拡張レコードが必要な場合は `doc.catalog.records[entity.record_index].extension` の値を `doc.catalog.block_bytes(i)` に渡します。

## 大きな図面を選択して読む

```python
import ezncz

index = ezncz.scan(".internal/corpus/turkiye.NCZ")
print(index.version, index.counts, index.diagnostics)
for layer in index.layers:
    print(layer.name, index.counts["by_layer"].get(layer.id, 0))

part = index.decode(layers=[index.layers[0].id], strict=True)
print(part.bounds, part.counts)
if index.definitions:
    definition = index.decode(definition=0)
    print(definition.counts)
```

`scan` は入力全体のスナップショットを保持し、頂点配列を作る前に索引を作成します。モデル空間とブロック定義を分けて扱います。レイヤー名は大文字・小文字を区別します。

通常の解析では境界の分かる未対応図形を `UNKNOWN` として保持します。`strict=True` は選択した範囲の未対応・不正な図形で停止します。ブロック境界の破損は常に `NczError`、読込上限超過は `NczLimitError` になります。`ezncz.ParseLimits` で入力バイト数、ブロック数、頂点数、XMLサイズの上限を指定できます。

## 書き出し

```python
report = doc.to_dxf("drawing.dxf")
print(report.written, report.skipped, report.approximations)
doc.to_svg("drawing.svg")
doc.to_html("drawing.html")
doc.to_pdf("drawing.pdf")

# この合成サンプルに記録された座標系を明示
doc.to_geojson("drawing.geojson", source_crs="EPSG:5254")
doc.to_geopackage("drawing.gpkg", source_crs="EPSG:5254")
```

| 形式 | 座標・変換の扱い |
| --- | --- |
| DXF | R2010形式。元のXYと標高を保持します。平面化する場合は `flat=True` または `--flat` を指定します。 |
| SVG・HTML・PDF | 平面図のプレビューです。専用フォント、装飾線、シンボル、スマートオブジェクトの見た目には近似があります。 |
| GeoJSON | 指定した入力座標系からWGS 84の経度・緯度へ変換します。座標のないレコードは geometry が null です。 |
| GeoPackage | 入力座標系のXYを保ち、点・線・面・座標のないレコードを別テーブルに格納します。既存ファイルは `overwrite=True` で明示的に置換します。 |

GIS出力は2次元です。入力座標系を図面ごとに確認してください。EPSG:5254 はすべてのNCZに共通する設定ではありません。DXFではサイズゼロのシンボル、配置できない表要素、未解決のブロック参照などを省略し、変換結果に件数を記録します。絶対値が100万を超える有限の標高は `extreme_z` で警告し、元の数値を保持します。

Netcad本体のDXF・PDF出力との照合は未実施です。原本を保存し、用途に応じて図形と座標系を確認してください。NCZの書き戻しやNCNの読み込みは対象外です。
