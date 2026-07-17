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
