# dxfdiff — DXF図面 視覚差分比較ツール（PoC）

2つの2D DXFファイルを読み込み、**追加（赤）・削除（青）・共通（黒/グレー）** を
色分け表示する差分比較ツールの PoC（技術検証）プロジェクトです。

市販製品 [MIIDEL](https://www.kyoei.co.jp/fks/search/productlist/miidel.html)
と同種の「図面の見た目の差分」に加えて、DXF のエンティティ（LINE / CIRCLE /
TEXT / DIMENSION など）レベルの**構造差分**を組み合わせたハイブリッド方式を採用します。

## ドキュメント

- **[PoC 詳細設計書](docs/poc_design.md)** — 本 PoC で実装する範囲の設計書（アーキテクチャ、モジュール設計、アルゴリズム、データ仕様、テスト計画、スケジュール）

## PoC のゴール（要約）

1. 2つの 2D DXF を共通条件でレンダリングし、位置合わせのうえ距離許容型の視覚差分を出力できる
2. エンティティ正規化にもとづく構造差分（追加/削除/移動/変更の分類）を出力できる
3. 視覚差分と構造差分を統合した差分レポート（PNG / JSON / CSV / HTML）を生成できる
4. 正解ラベル付きテストセット（20〜50組）で検出精度を定量評価できる

## 技術スタック（PoC）

| 領域 | 採用技術 |
|---|---|
| DXF 解析・レンダリング | Python + [ezdxf](https://ezdxf.mozman.at/)（MIT License） |
| 位置合わせ・視覚差分 | OpenCV（phaseCorrelate / findTransformECC / distanceTransform） |
| 幾何計算・空間インデックス | Shapely（STRtree） |
| 実行形態 | CLI ツール + 静的 HTML レポート |
| テスト | pytest + スクリプト生成の正解ラベル付き DXF ペア |

> 本格的なビューアー UI（React + Canvas/WebGL）、DWG 対応、ODA / AutoCAD
> レンダラーへの差し替えは PoC の対象外（MVP 以降）です。設計書の
> 「将来拡張」章を参照してください。

## クイックスタート

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# 正解ラベル付きテストセット（25ケース）を生成
.venv/bin/python tools/gen_testset.py --out testdata

# 2つの DXF を比較（出力: diff_overlay.png / diff.json / diff.csv / report.html）
.venv/bin/dxfdiff compare testdata/mixed_01/before.dxf testdata/mixed_01/after.dxf \
    --out result

# 図面全体が平行移動・回転・縮尺変更されている場合は自動位置合わせ
.venv/bin/dxfdiff compare before.dxf after.dxf --mode auto --out result

# テストセット全体の精度評価（recall / precision / kind 正解率）
.venv/bin/dxfdiff evaluate testdata

# 単体・統合テスト
.venv/bin/python -m pytest tests
```

その他のコマンド: `dxfdiff inspect <file>`（事前検査）、`dxfdiff layouts <file>`、
`dxfdiff render <file> -o out.png`（単体レンダリング）。
オプション一覧は `dxfdiff compare --help` を参照（設計書 §9）。

## リポジトリ構成

```
docs/poc_design.md      設計書（本プロジェクトの仕様）
src/dxfdiff/            本体パッケージ
  ├─ cli.py             CLI エントリポイント（§9）
  ├─ pipeline.py        比較パイプライン統括（§4.2）
  ├─ inspector.py       事前検査（§6.1）
  ├─ renderer/          CadRenderer 抽象 + EzdxfRenderer（§4.3, §6.2）
  ├─ alignment.py       位置合わせ strict/auto（§6.3, §8.2）
  ├─ visual_diff.py     距離許容型視覚差分（§6.4, §8.3）
  ├─ entities/          正規化・マッチング・分類（§6.5, §6.6, §8.4）
  ├─ integrate.py       視覚×構造の統合（§6.7）
  ├─ evaluation.py      テストセット定量評価（§12.3）
  └─ report/            PNG / JSON / CSV / HTML / PDF 出力（§6.8, §10）
tools/gen_testset.py    テストセット生成（§12.2）
tools/evaluate.py       評価スクリプトの薄いラッパー
tests/                  単体・統合テスト（§12.1）
```
