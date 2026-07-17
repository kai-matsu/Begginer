# DXF図面 視覚差分比較ツール PoC 詳細設計書

| 項目 | 内容 |
|---|---|
| 文書名 | DXF図面 視覚差分比較ツール PoC 詳細設計書 |
| 版 | 1.0（初版） |
| 対象フェーズ | 第1段階：PoC（技術検証） |
| 想定実装期間 | インターンシップ期間（4〜6週間、1〜2名） |
| 実装言語 | Python 3.11 以上 |

---

## 目次

1. [背景と目的](#1-背景と目的)
2. [スコープ](#2-スコープ)
3. [用語定義](#3-用語定義)
4. [全体アーキテクチャ](#4-全体アーキテクチャ)
5. [技術スタックと開発環境](#5-技術スタックと開発環境)
6. [モジュール設計](#6-モジュール設計)
7. [データ設計](#7-データ設計)
8. [アルゴリズム詳細](#8-アルゴリズム詳細)
9. [CLI・入出力仕様](#9-cli入出力仕様)
10. [HTMLレポート（簡易UI）設計](#10-htmlレポート簡易ui設計)
11. [エラー処理・警告仕様](#11-エラー処理警告仕様)
12. [テスト・評価計画](#12-テスト評価計画)
13. [リスクと対策](#13-リスクと対策)
14. [開発スケジュール](#14-開発スケジュール)
15. [将来拡張（MVP以降への接続）](#15-将来拡張mvp以降への接続)
16. [参考資料](#16-参考資料)

---

## 1. 背景と目的

### 1.1 背景

設計変更の確認作業では、「変更前後の図面のどこが変わったか」を目視で突き合わせており、
見落としや確認工数が課題となっている。市販製品 **MIIDEL**（共栄システムズ取扱、
Windows ローカルアプリ）は JPEG / PNG / TIFF / PDF / DWG / DXF など多形式の図面比較に対応し、
追加を赤、削除を青、変更なしを黒で表示する。ただし DXF / DWG 対応には別途 AutoCAD の
インストールとアカウントが必要である。

本 PoC は、**AutoCAD 等の外部 CAD に依存せず**、オープンソースライブラリのみで
「2D DXF 同士の視覚差分＋構造差分」が実用精度で実現できるかを検証する。

### 1.2 目的（PoC で証明したいこと）

| # | 検証項目 | 判断基準 |
|---|---|---|
| G1 | ezdxf によるレンダリングで、差分比較に足る描画品質が得られるか | 対象エンティティ（§2.1）が欠落なく描画される |
| G2 | 距離許容型の視覚差分で、アンチエイリアス・微小な線幅差による誤検出を抑制できるか | テストセットで適合率（precision）80% 以上 |
| G3 | 平行移動・回転・一様縮尺の自動位置合わせが機能するか | 位置ズレ注入ペアで残差 2px 以内に補正 |
| G4 | 構造差分により「どのエンティティが何から何へ変わったか」を提示できるか | テストセットで再現率（recall）90% 以上 |
| G5 | 視覚差分と構造差分の統合結果を、レビュー可能な形式で出力できるか | PNG / JSON / CSV / HTML の出力が揃う |
| G6 | 処理性能が実用範囲か | A3 相当・300dpi・エンティティ 5,000 個規模の比較が 30 秒以内 |

### 1.3 基本設計方針

1. **ハイブリッド方式**：視覚差分（見た目の変化）を主、CAD 構造差分（何のオブジェクトが変わったか）を補助とする。
2. **レンダラー交換可能設計**：CAD レンダラーを抽象インターフェース（`CadRenderer`）の背後に隔離し、
   PoC では `EzdxfRenderer` を実装。製品化段階で ODA SDK / AutoCAD 系レンダラーへ差し替え可能にする。
3. **共通条件レンダリング**：変更前後を必ず同一エンジン・同一描画プロファイルで描画し、
   描画条件差に起因する誤検出を排除する。
4. **PoC は CLI + 静的レポート**：インタラクティブビューアー（React + Canvas/WebGL）は MVP へ先送りし、
   PoC ではアルゴリズムの検証に工数を集中する。

---

## 2. スコープ

### 2.1 対象（PoC で実装するもの）

| 分類 | 内容 |
|---|---|
| 入力形式 | 2D DXF（ASCII / Binary、DXF R12〜R2018。ezdxf が読めるバージョン） |
| 比較空間 | モデル空間（既定）または名前指定した単一レイアウト |
| 対象エンティティ | LINE, ARC, CIRCLE, LWPOLYLINE, POLYLINE(2D), TEXT, MTEXT, INSERT（ブロック参照）, 基本的な DIMENSION（線形・平行・半径・直径・角度） |
| 事前検査 | DXF バージョン / 単位 / 範囲 / レイヤー状態 / 使用フォント / 未対応エンティティの検出と警告 |
| 位置合わせ | モードA：厳密比較（補正なし、既定）、モードB：自動補正（平行移動＋回転＋一様縮尺） |
| 視覚差分 | 前景マスク＋距離変換による距離許容型差分。追加=赤、削除=青、共通=黒/グレー |
| 構造差分 | エンティティ正規化＋空間インデックスによるマッチング。追加 / 削除 / 移動 / 形状変更 / 属性変更 / 文字変更 / ブロック定義変更 に分類 |
| 統合 | 視覚差分クラスタと構造差分エンティティの関連付け（変更箇所 ID 単位） |
| 出力 | オーバーレイ PNG、差分 JSON、差分 CSV、静的 HTML レポート、（オプション）PDF |
| 実行形態 | Python CLI（`dxfdiff` コマンド） |
| 評価 | 正解ラベル付きテストセット 20〜50 組による定量評価スクリプト |

### 2.2 対象外（MVP 以降。PoC では実装しない）

| 分類 | 内容 | 段階 |
|---|---|---|
| 入力形式 | DWG、PDF、画像（スキャン）、Office 文書 | MVP〜製品化 |
| エンティティ | SPLINE、ELLIPSE、HATCH、LEADER/MLEADER、属性付きブロックの属性差分詳細、3D ソリッド、ACIS、プロキシオブジェクト、画像、外部参照(XREF)、アンダーレイ、ビューポート内表示 | MVP〜 |
| 位置合わせ | モードC（アフィン・射影・局所歪み補正）、2点/3点手動位置合わせ | MVP |
| UI | React + Canvas/WebGL の対話型ビューアー、同期ズーム、点滅表示、スワイプ比較、雲マーク編集、コメント・承認ワークフロー | MVP〜 |
| 大判対応 | タイル描画・画像ピラミッド（PoC では最大解像度に上限を設けて回避） | MVP |
| その他 | 複数ページ／複数図面の自動ペアリング、バッチ比較、ジョブキュー、アクセス権・監査ログ、AI による誤検出学習 | 製品化 |

> **注**：対象外エンティティが入力に含まれる場合、比較を中断せず
> 「未対応エンティティ警告」を出したうえで、**レンダリング可能なものは視覚差分にのみ反映**し、
> 構造差分の対象からは除外する（§11 参照）。

### 2.3 前提条件

- 比較する 2 つの DXF は同一の図面単位（INSUNITS）であること。異なる場合は警告し、変換して続行する。
- SHX フォントは同梱しない。TEXT/MTEXT は ezdxf のフォント代替描画（両ファイルに同一設定を適用）で比較する。
- 入力ファイルはローカルファイルシステム上にあること（ネットワーク取得は行わない）。

---

## 3. 用語定義

| 用語 | 定義 |
|---|---|
| 視覚差分 | レンダリング画像同士の比較で得られる、見た目の追加・削除領域 |
| 構造差分 | DXF エンティティの正規化表現同士の比較で得られる、オブジェクト単位の差分 |
| 描画プロファイル (RenderProfile) | 両図面に共通適用する描画条件一式（解像度、背景色、線幅方針、フォント等） |
| 前景マスク | レンダリング画像から線・文字など「描かれている画素」を 1 とした二値画像 |
| 距離許容値 (tolerance) | 前景画素同士を「同一」とみなす最大距離。物理長（mm）で指定し px に換算 |
| 変更箇所 (ChangeRegion) | 近接する差分画素を連結成分としてまとめ、エンティティ差分を関連付けた最終出力単位 |
| WCS | DXF のワールド座標系。構造差分・出力 JSON の座標は WCS で表す |
| ピクセル座標 | レンダリング画像上の座標。WCS との相互変換行列を常に保持する |

---

## 4. 全体アーキテクチャ

### 4.1 コンポーネント構成

```
DXF変更前 ─┐
           ├─→ [1] Inspector（DXF解析・事前検査）── 警告一覧
DXF変更後 ─┘        │
                    ├─→ [2] CadRenderer（共通RenderProfileでレンダリング）
                    │        │  before.png / after.png（＋WCS↔px変換行列）
                    │        ▼
                    │   [3] Alignment（位置合わせ：モードA/B）
                    │        ▼
                    │   [4] VisualDiff（前景マスク＋距離許容差分＋クラスタリング）
                    │
                    └─→ [5] EntityExtractor（エンティティ正規化）
                             ▼
                        [6] EntityMatcher（空間インデックス＋スコアマッチング）
                             ▼
        [7] Integrator（視覚差分クラスタ × 構造差分の統合 → ChangeRegion）
                             ▼
        [8] Reporter（PNG / JSON / CSV / HTML / PDF 出力）
```

### 4.2 処理シーケンス

```mermaid
flowchart TD
    A[CLI: dxfdiff compare] --> B[Inspector: before/after を検査]
    B -->|致命的問題| Z[エラー終了 exit=2]
    B -->|警告のみ/問題なし| C[RenderProfile 決定<br>共通描画範囲・解像度の算出]
    C --> D1[Render before → PNG + 変換行列]
    C --> D2[Render after → PNG + 変換行列]
    D1 --> E{比較モード}
    D2 --> E
    E -->|A: strict| F[位置補正なし<br>transform = 単位行列]
    E -->|B: auto| G[phaseCorrelate で粗合わせ<br>→ ECC(Euclidean+scale) で微調整]
    F --> H[VisualDiff: マスク生成→距離変換→added/deleted]
    G --> H
    C --> I[EntityExtractor: 正規化エンティティ抽出]
    I --> J[EntityMatcher: STRtree 近傍検索<br>→ スコアマッチング → 分類]
    H --> K[Integrator: 差分クラスタと<br>エンティティを関連付け]
    J --> K
    K --> L[Reporter: PNG/JSON/CSV/HTML 出力]
    L --> M[exit=0 差分なし / exit=1 差分あり]
```

### 4.3 レンダラー抽象化（交換可能設計）

PoC の必須要件。以下の抽象インターフェースを最初に定義し、PoC では
`EzdxfRenderer` のみ実装する。差分エンジン・レポート層はこのインターフェース
にのみ依存し、ezdxf の API を直接呼ばない。

```python
class CadRenderer(ABC):
    @abstractmethod
    def inspect(self, file: Path) -> InspectionReport:
        """DXFメタ情報・依存関係・未対応要素を検査する"""

    @abstractmethod
    def list_layouts(self, file: Path) -> list[LayoutInfo]:
        """モデル空間・ペーパー空間レイアウトの一覧を返す"""

    @abstractmethod
    def render(self, file: Path, layout: str,
               profile: RenderProfile) -> RenderResult:
        """共通プロファイルでラスター描画し、画像とWCS↔px変換行列を返す"""

    @abstractmethod
    def extract_entities(self, file: Path, layout: str) -> list[NormalizedEntity]:
        """比較用に正規化したエンティティ一覧を返す"""

    @abstractmethod
    def resolve_dependencies(self, file: Path) -> DependencyReport:
        """フォント・XREF・画像など依存ファイルの充足状況を返す"""
```

- `render()` の戻り値 `RenderResult` は **画像（numpy 配列）と 3x3 アフィン変換行列
  （WCS→ピクセル）** を必ず対で持つ。以降のすべての座標変換はこの行列を使う。
- 将来 `OdaRenderer` / `AutoCadRenderer` を追加しても、[3]〜[8] は無変更で動作することを設計目標とする。

---

## 5. 技術スタックと開発環境

### 5.1 採用ライブラリ

| 用途 | ライブラリ | 選定理由 |
|---|---|---|
| DXF 読み書き・描画 | **ezdxf**（MIT） | DXF R12〜R2018 対応。`ezdxf.addons.drawing` で PNG/SVG/PDF 描画可。PoC に十分 |
| ラスター描画バックエンド | **matplotlib**（ezdxf drawing add-on 経由） | DPI 指定の PNG 出力が安定。導入が容易 |
| 画像処理・位置合わせ | **OpenCV (opencv-python-headless)** | `phaseCorrelate` / `findTransformECC` / `distanceTransform` / `connectedComponentsWithStats` を利用 |
| 数値計算 | **numpy** | 画像・行列演算 |
| 幾何計算・空間インデックス | **shapely**（STRtree） | エンティティ近傍検索・形状比較 |
| 割当最適化 | **scipy**（`linear_sum_assignment`） | エンティティマッチングの最適割当（小規模セル単位） |
| CLI | **click** | サブコマンド・オプション定義が簡潔 |
| HTML テンプレート | **Jinja2** | 静的 HTML レポート生成 |
| PDF 出力（オプション） | **pillow**（PNG→PDF 変換） | 追加依存を最小化 |
| テスト | **pytest** | 単体・結合テスト |

> **ezdxf の既知の制約**（公式ドキュメント記載）：AutoCAD とピクセル単位で一致する描画は保証されない。
> MTEXT の高度な書式、ACIS、3D 表示、ビューポート、縦書き文字に制約がある。
> PoC ではこれを前提とし、**両ファイルに同一の描画系を使うことで相対差分の正しさを担保**する
> （絶対的な見た目の再現性は問わない）。

### 5.2 開発環境

- Python 3.11+ / OS は Windows・Linux 両対応（開発は任意、動作確認は Windows を優先）
- パッケージ管理：`pyproject.toml`（pip / uv どちらでも可）
- Lint / Format：ruff
- CI（任意）：GitHub Actions で pytest + ruff

### 5.3 リポジトリ構成

```
Begginer/
├── README.md
├── docs/
│   └── poc_design.md          # 本書
├── pyproject.toml
├── src/dxfdiff/
│   ├── __init__.py
│   ├── cli.py                 # [CLI] click エントリポイント
│   ├── config.py              # 既定値・RenderProfile 定義
│   ├── inspector.py           # [1] 事前検査
│   ├── renderer/
│   │   ├── base.py            # CadRenderer 抽象クラス・RenderResult
│   │   └── ezdxf_renderer.py  # [2][5] EzdxfRenderer 実装
│   ├── alignment.py           # [3] 位置合わせ
│   ├── visual_diff.py         # [4] 視覚差分
│   ├── entities/
│   │   ├── model.py           # NormalizedEntity データクラス群
│   │   ├── normalizer.py      # 正規化ルール（文字列正規化含む）
│   │   └── matcher.py         # [6] マッチング・分類
│   ├── integrate.py           # [7] 統合（ChangeRegion 生成）
│   └── report/
│       ├── image_out.py       # オーバーレイ PNG 合成
│       ├── json_out.py        # diff.json
│       ├── csv_out.py         # diff.csv
│       ├── html_report.py     # report.html（Jinja2）
│       └── templates/report.html.j2
├── tests/
│   ├── unit/                  # モジュール単体テスト
│   ├── integration/           # E2E（CLI 実行）テスト
│   └── data/                  # 小型のテスト用 DXF
└── tools/
    ├── gen_testset.py         # テストセット生成スクリプト（§12）
    └── evaluate.py            # 精度評価スクリプト（§12）
```

---

## 6. モジュール設計

### 6.1 [1] Inspector（事前検査）

**責務**：比較前に両 DXF の状態を検査し、「実変更ではない差分」の原因を警告として顕在化する。

**入力**：DXF ファイルパス ×2
**出力**：`InspectionReport` ×2 ＋ 相互比較警告

検査項目（PoC 範囲）：

| # | 項目 | 取得元 | 判定 |
|---|---|---|---|
| I-1 | DXF バージョン | `doc.dxfversion` | 両者で異なれば INFO |
| I-2 | 図面単位 | HEADER `$INSUNITS` | 未設定→mm と仮定し WARN。両者不一致→WARN＋換算 |
| I-3 | レイアウト一覧 | `doc.layouts` | 指定レイアウトが無ければ ERROR |
| I-4 | 図面範囲 | `$EXTMIN/$EXTMAX` ＋ 実エンティティから再計算 | 範囲ゼロ・異常値→ERROR |
| I-5 | レイヤー状態 | LAYER テーブル（off / frozen / plot 不可） | 非表示レイヤーは既定で描画除外し、その旨を INFO |
| I-6 | 使用フォント | STYLE テーブル＋TEXT/MTEXT 走査 | 解決できないフォント→WARN（代替フォント名を明示） |
| I-7 | 線種・線幅・色 | LTYPE / エンティティ属性 | 情報収集のみ（構造差分で使用） |
| I-8 | BLOCK / INSERT | BLOCKS セクション | 情報収集のみ |
| I-9 | 外部参照・画像・アンダーレイ | XREF / IMAGE / UNDERLAY 定義 | 存在すれば WARN「PoC 未対応・描画から除外」 |
| I-10 | 未対応エンティティ | ENTITIES 走査（§2.2 の対象外種別） | 種別と件数を WARN 一覧化 |
| I-11 | 3D 要素 | Z 座標が非ゼロのエンティティ、3DSOLID 等 | WARN「Z は無視して XY 平面へ投影」 |
| I-12 | プロキシオブジェクト | ACAD_PROXY_ENTITY | WARN「描画・比較から除外」 |

**判定レベル**：`ERROR`（比較中止）／ `WARN`（続行するがレポート冒頭に表示）／ `INFO`。

### 6.2 [2] EzdxfRenderer（共通条件レンダリング）

**責務**：両 DXF を同一 `RenderProfile` で描画し、差分計算用ラスター画像を生成する。

**実装方針**：

- `ezdxf.addons.drawing`（`Frontend` + `MatplotlibBackend`）を使用する。
- **描画範囲の共通化**が最重要。以下の手順で両図面共通のビューウィンドウを決める。

```
1. before / after それぞれの描画対象レイアウトの実エンティティ範囲（bbox）を計算
   （ezdxf.bbox モジュール。$EXTMIN/$EXTMAX は不正確な場合があるため実測を優先）
2. 共通 bbox = 両 bbox の外接矩形（union）
3. margin = 共通 bbox の長辺 × 2% を四周に付加
4. スケール s [px/図面単位] = dpi / 25.4 × (1 図面単位の mm 換算値)
   ただし出力画像の長辺が max_pixels（既定 8000px）を超える場合は s を縮小し WARN
5. WCS→px 変換行列 M を確定し、両図面の描画に同一の M を使用する
```

- **色の扱い**：差分計算用画像は**全エンティティを黒・背景白のモノクロ**で描画する。
  色・線幅の違いは視覚差分に含めず、構造差分（属性変更）で検出する。
  これによりアンチエイリアスと色差による誤検出を根本的に減らす。
- **線幅の扱い**：既定は「一律 0.35mm 相当の固定線幅」で描画（`lineweight_policy=fixed`）。
  オプションで DXF の線幅を尊重するモードも用意するが、PoC の既定は固定とする。
- **DIMENSION**：ezdxf は寸法を匿名ブロック（`*D` ブロック）として描画するため、
  レンダリング上は自動的に反映される。構造差分は §6.5 で別途扱う。
- **非表示レイヤー**：off / frozen のレイヤーは描画しない（`plot` 不可レイヤーは既定で描画し、
  オプション `--respect-plot-flag` で除外可能）。
- 出力：`RenderResult { image: np.ndarray(H, W) uint8, wcs_to_px: 3x3, px_to_wcs: 3x3, profile: RenderProfile }`

### 6.3 [3] Alignment（位置合わせ）

**責務**：after 画像（および after のエンティティ座標）を before の座標系へ合わせる剛体（＋一様縮尺）変換を推定する。

| モード | CLI 指定 | 内容 |
|---|---|---|
| A: strict（既定） | `--mode strict` | 補正なし。変換は単位行列。移動自体を変更として検出したい改訂比較向け |
| B: auto | `--mode auto` | 平行移動＋回転＋一様縮尺のみ推定。図枠位置・原点・出力縮尺だけが違う図面向け |

**モード B のアルゴリズム**（詳細は §8.2）：

```
1. 粗合わせ: cv2.phaseCorrelate で平行移動量を推定（ダウンサンプル画像上で実施）
2. 微調整:   cv2.findTransformECC(motionType=MOTION_EUCLIDEAN) で回転＋平行移動を最適化
             縮尺差が疑われる場合（bbox サイズ比が 1±2% 超）は相似変換を推定
3. 検証:     変換後の前景マスク重なり率（IoU）を信頼度として算出
             信頼度 < 0.3 の場合は「位置合わせ失敗」警告を出し、補正なしで続行
```

- **意図的にホモグラフィ・局所歪み補正は実装しない**（DXF 同士では実変更を吸収する危険があるため。§2.2）。
- 推定した変換行列と信頼度は JSON レポートに記録する（`alignment` セクション、§7.4）。
- 同じ変換を **after のエンティティ WCS 座標にも適用**し、構造差分の座標比較を成立させる。

### 6.4 [4] VisualDiff（視覚差分）

**責務**：位置合わせ済みの 2 画像から、距離許容型の追加・削除画素を求め、変更箇所クラスタに集約する。

処理（詳細は §8.3）：

```python
before_mask = make_foreground_mask(before_img)   # 二値化: 画素値 < 128 を前景
after_mask  = make_foreground_mask(after_aligned)

dist_to_before = cv2.distanceTransform(~before_mask)  # 前景までの距離場
dist_to_after  = cv2.distanceTransform(~after_mask)

tol_px = max(1, round(tolerance_mm * dpi / 25.4))     # 既定 tolerance_mm=0.2

added   = after_mask  & (dist_to_before > tol_px)     # afterにあり、beforeの近傍にない
deleted = before_mask & (dist_to_after  > tol_px)     # beforeにあり、afterの近傍にない
common  = (before_mask | after_mask) & ~added & ~deleted
```

**クラスタリング**：`added | deleted` を `cluster_distance_mm`（既定 5mm）相当のカーネルで
膨張させてから `cv2.connectedComponentsWithStats` にかけ、近接差分を 1 つの
`ChangeRegion` にまとめる。面積が `min_region_px`（既定 9px）未満の成分はノイズとして棄却する。

**出力**：クラスタごとの `{bbox_px, bbox_wcs, added_px, deleted_px}` のリスト、
およびオーバーレイ画像用の分類マスク。

### 6.5 [5] EntityExtractor（エンティティ正規化）

**責務**：DXF エンティティを比較可能な正規化表現 `NormalizedEntity` へ変換する。

正規化ルール：

| 種別 | 正規化キー属性 | 備考 |
|---|---|---|
| LINE | layer, start(x,y), end(x,y), color, lineweight, linetype | start/end は座標順序を正規化（辞書順で小さい方を start に） |
| ARC | layer, center, radius, start_angle, end_angle, ... | 角度は [0,360) に正規化 |
| CIRCLE | layer, center, radius, ... | |
| LWPOLYLINE / POLYLINE | layer, 頂点列, closed フラグ, ... | 閉ポリラインは開始頂点を正規化（最小座標の頂点から）。バルジは頂点属性として保持 |
| TEXT / MTEXT | layer, position, rotation, height, style, normalized_text | MTEXT はインライン書式コード（`\P`, `{\f...;}`, `%%c` 等）を除去した平文で比較。改行は `\n` に統一 |
| INSERT | layer, block_name, insertion_point, rotation, scale(x,y), 属性値の辞書 | PoC では**展開せず INSERT 単位で比較**（仮想展開は MVP） |
| DIMENSION | layer, dimtype, defpoints, measured_value（実測値）, displayed_text（表示文字列。上書きされていれば `<>` 展開後） | 表示文字列と実測値を分離して保持 |

共通事項：

- 座標は指定レイアウトの WCS・図面単位に統一。Z 座標は捨てる（I-11 警告済み）。
- 浮動小数の比較には `geom_tol`（既定：図面単位で 1e-6 …完全一致判定用）と
  `match_tol_mm`（既定 0.5mm …マッチング許容、§8.4）の 2 段階の許容値を使う。
- **DXF ハンドル ID は同一性判定に使わない**（再保存で変わり得るため）。
  ただし出典参照用に `source_handle` として保持し、JSON に出力する。
- ブロック定義（BLOCKS セクション）は、定義内エンティティ列の正規化ハッシュを計算し、
  同名ブロックの定義変更検出（§6.6）に使う。

### 6.6 [6] EntityMatcher（構造差分）

**責務**：before / after の `NormalizedEntity` 集合をマッチングし、差分を分類する。

**アルゴリズム**（詳細は §8.4）：

```
1. 完全一致パス: 正規化タプルのハッシュが一致するペアを除外（大多数はここで消える）
2. 空間インデックス: 残った after エンティティを shapely STRtree に登録
3. before の残エンティティごとに、種別が同じ近傍候補（探索半径 search_radius_mm、既定 50mm）を取得
4. 候補ごとにマッチングスコア（0〜1）を計算:
     score = Σ w_i × sim_i
     （種別一致は前提。レイヤー 0.15 / 位置 0.30 / サイズ 0.20 /
       回転 0.10 / 形状 0.15 / 文字列 0.10 ※種別により重み表を切替）
5. 同一セル内で scipy.optimize.linear_sum_assignment により最適割当
   （score < match_threshold（既定 0.55）のペアは不成立）
6. 割当結果から分類:
     マッチなし(before側)      → deleted
     マッチなし(after側)       → added
     位置のみ相違              → moved
     形状属性が相違            → modified_geometry
     文字列が相違              → modified_text
     色/線幅/線種/レイヤーのみ → modified_attribute / modified_layer
     ブロック定義ハッシュ相違  → block_definition_changed（同名ブロックの全 INSERT に関連付け）
```

- モード B（auto）の場合、before 座標系に補正済みの after 座標でマッチングする。
  したがって「図面全体の平行移動」はマッチングを妨げず、モード A では moved として現れる。
- `modified_attribute` は既定で報告に含めるが、`--ignore-attributes` で抑制可能にする。

### 6.7 [7] Integrator（統合）

**責務**：視覚差分クラスタ（§6.4）と構造差分（§6.6）を突き合わせ、最終出力単位
`ChangeRegion` を生成する。

```
1. 各視覚差分クラスタの bbox_wcs と、構造差分エンティティの bbox_wcs の交差を判定
2. 交差するエンティティ差分をクラスタに関連付け（1クラスタ:Nエンティティ）
3. クラスタの種類ラベルを決定:
     関連エンティティが単一種別 → その分類名（例: 寸法文字変更）
     複数種別               → mixed
     関連エンティティなし     → visual_only（視覚差分のみ。未対応エンティティ由来など）
4. どのクラスタとも交差しない構造差分 → structural_only
   （見た目が同じで内部構造だけ変わったもの。既定では参考情報としてJSONにのみ出力）
5. ChangeRegion に ID（C-0001 形式）を採番し、信頼度を付与
     信頼度 = f(視覚差分面積, マッチングスコア, 位置合わせ信頼度)
```

### 6.8 [8] Reporter（出力）

| 出力 | 内容 |
|---|---|
| `diff_overlay.png` | 共通=グレー(#666)、追加=赤(#E00000)、削除=青(#0050D0) を合成。ChangeRegion の bbox に黄色枠＋ID ラベルを描画 |
| `before.png` / `after.png` | 共通プロファイルでの単体レンダリング結果（確認用） |
| `diff.json` | §7.4 のスキーマ。機械可読の全量データ |
| `diff.csv` | ChangeRegion 一覧の表形式（Excel でのレビュー用、UTF-8 BOM 付き） |
| `report.html` | §10 の静的レポート。上記画像・一覧を単一 HTML に埋め込み（画像は Base64 インライン） |
| `report.pdf`（オプション） | overlay PNG と差分一覧を PDF 化（`--pdf` 指定時） |

---

## 7. データ設計

### 7.1 RenderProfile

```json
{
  "layout": "Model",
  "dpi": 300,
  "max_pixels": 8000,
  "background": "white",
  "foreground_policy": "monochrome_black",
  "lineweight_policy": "fixed",
  "fixed_lineweight_mm": 0.35,
  "linetype_scale": "from_header",
  "render_frozen_layers": false,
  "render_off_layers": false,
  "respect_plot_flag": false,
  "font_fallback": "DejaVu Sans",
  "units_assumed_if_missing": "mm"
}
```

### 7.2 NormalizedEntity（例）

```json
{
  "kind": "TEXT",
  "layer": "DIM",
  "source_handle": "2AF",
  "bbox_wcs": [1250.0, 840.0, 1380.0, 910.0],
  "props": {
    "position": [1250.0, 840.0],
    "rotation": 0.0,
    "height": 3.5,
    "style": "Standard",
    "normalized_text": "1200"
  },
  "attrs": { "color": 256, "lineweight": -1, "linetype": "ByLayer" }
}
```

### 7.3 座標系の取り扱い

- `diff.json` 内の座標はすべて **before の WCS（図面単位）** で表す。
- 画像系出力（PNG/HTML）にはピクセル座標も併記する。変換は
  `px = M_before · [x, y, 1]^T`（`M_before` は §6.2 で確定した共通変換行列）。
- モード B では after 側に推定変換を適用済みのため、JSON の座標は補正後の値。
  併せて推定変換行列そのものを `alignment.transform` に記録する。

### 7.4 diff.json スキーマ（トップレベル）

```json
{
  "schema_version": "1.0",
  "tool_version": "0.1.0",
  "generated_at": "2026-07-17T10:00:00+09:00",
  "inputs": {
    "before": {"path": "...", "dxf_version": "AC1027", "units": "mm", "sha256": "..."},
    "after":  {"path": "...", "dxf_version": "AC1027", "units": "mm", "sha256": "..."}
  },
  "render_profile": { "...": "§7.1 の内容" },
  "warnings": [
    {"level": "WARN", "code": "FONT_MISSING",
     "message": "フォント 'extfont.shx' が見つかりません。'DejaVu Sans' で代替描画します。",
     "file": "after"}
  ],
  "alignment": {
    "mode": "auto",
    "transform": [[0.99998, -0.00021, 12.503], [0.00021, 0.99998, -3.120], [0, 0, 1]],
    "translation_mm": [12.5, -3.1],
    "rotation_deg": 0.012,
    "scale": 1.0000,
    "confidence": 0.94
  },
  "summary": {
    "regions_total": 12,
    "by_kind": {"added": 4, "deleted": 3, "modified_text": 2,
                 "moved": 2, "mixed": 1},
    "structural_only": 1,
    "added_px": 18342, "deleted_px": 9120
  },
  "regions": [ { "...": "§7.5 の ChangeRegion" } ],
  "structural_only": [ { "...": "視覚差分に現れなかった構造差分" } ]
}
```

### 7.5 ChangeRegion スキーマ

MIIDEL 型の「色分け表示」に加えて「何がどう変わったか」を説明できる形式とする。

```json
{
  "id": "C-0042",
  "kind": "modified_text",
  "kind_label_ja": "寸法文字変更",
  "bbox_wcs": [1250.0, 840.0, 1380.0, 910.0],
  "bbox_px": [3125, 2100, 3450, 2275],
  "visual": { "added_px": 903, "deleted_px": 939, "area_px": 1842 },
  "entities": [
    {
      "change": "modified_text",
      "kind": "DIMENSION",
      "layer": "DIM",
      "before": {"source_handle": "2AF", "displayed_text": "1200", "measured_value": 1200.0},
      "after":  {"source_handle": "31B", "displayed_text": "1250", "measured_value": 1250.0},
      "changed_props": ["displayed_text", "measured_value", "defpoints"],
      "match_score": 0.91
    }
  ],
  "confidence": 0.97
}
```

### 7.6 diff.csv 列定義

```
id, kind, kind_label_ja, layer, entity_kind,
bbox_wcs_xmin, bbox_wcs_ymin, bbox_wcs_xmax, bbox_wcs_ymax,
before_value, after_value, visual_area_px, confidence
```

---

## 8. アルゴリズム詳細

### 8.1 二値化（前景マスク生成）

- 入力はモノクロ黒描画・白背景（§6.2）なので、固定しきい値で十分：
  `mask = gray < 128`。
- 将来スキャン画像を扱う場合に備え、関数は差し替え可能にしておく（適応的二値化を追加できる構造）。

### 8.2 位置合わせ（モード B）

```
入力: before_img, after_img（同一プロファイル・同一サイズ）
出力: 3x3 相似変換行列 T, 信頼度 conf

1. 縮尺差の事前チェック
   rb, ra = 前景画素の重心からの RMS 半径（bbox 対角長は回転で伸びるため使わない。
   RMS 半径は回転不変）。ratio = ra / rb
   |ratio - 1| > 0.02 の場合のみ縮尺補正を有効化（それ以外は scale=1 固定）

※ 白背景・細線の CAD レンダリングは ECC の輝度勾配がほとんど立たないため、
   以降の 2〜3 は「前景を明るく反転し、縮小＋ガウシアンぼかしを掛けた作業画像」
   に対して実行する。

2. 粗い平行移動推定
   縮小した作業画像（長辺 1,600px 目安）＋ Hanning 窓で cv2.phaseCorrelate
   → (dx, dy) を縮小率で割り戻す

3. ECC 微調整
   warp0 = 平行移動 (dx, dy) を初期値とする 2x3 行列
   cv2.findTransformECC(before_work, after_work, warp0,
       motionType=cv2.MOTION_EUCLIDEAN,
       criteria=(EPS|COUNT, 200, 1e-6), gaussFiltSize=5)
   縮尺補正は手順 1 の ratio による事前スケーリングで行い、ECC 変換と合成する。
   （複数スケール候補 ±2% × 5 段階での探索は精度が不足した場合の拡張: TODO）

4. 信頼度
   conf = IoU(before_mask, warp(after_mask, T))
   conf < 0.3 → WARN "ALIGN_LOW_CONFIDENCE"、T=単位行列 に戻して続行

5. after のエンティティ座標へ T の WCS 版
   T_wcs = M_before⁻¹ · T · M_after を適用
```

**設計上の注意**：ホモグラフィ（`findHomography`）・局所歪み補正は DXF 同士では
使用しない。「柱が数 mm 移動した」という実変更を補正が吸収してしまうため。
これらはモード C（スキャン比較、MVP 以降）でのみ導入する。

### 8.3 距離許容型視覚差分

- 許容値は **物理長（mm）で指定**し、DPI から px に換算する：
  `tol_px = max(1, round(tolerance_mm × dpi / 25.4))`。
  既定 0.2mm・300dpi → 約 2.4px。これにより解像度を変えても検出感度が一定になる。
- `cv2.distanceTransform(src, DIST_L2, 3)` は「0 画素からの距離」を返すため、
  前景マスクを反転して入力する（前景までの距離場になる）。
- 擬似コード全体：

```python
def visual_diff(before_img, after_img, T, params):
    after_aligned = cv2.warpAffine(after_img, T[:2], size,
                                   flags=cv2.INTER_LINEAR,
                                   borderValue=255)          # 余白は背景色
    bm = before_img < 128
    am = after_aligned < 128
    d_b = cv2.distanceTransform((~bm).astype(np.uint8), cv2.DIST_L2, 3)
    d_a = cv2.distanceTransform((~am).astype(np.uint8), cv2.DIST_L2, 3)
    added   = am & (d_b > params.tol_px)
    deleted = bm & (d_a > params.tol_px)
    return added, deleted, bm, am
```

- **境界処理**：warp で画像外から入ってくる領域は背景色で埋める。画像端から
  `tol_px` 幅の帯は判定除外（distanceTransform の境界誤差対策）。

### 8.4 エンティティマッチングスコア

種別ごとの類似度関数（すべて 0〜1）：

| 項目 | 類似度 sim の定義 |
|---|---|
| レイヤー | 一致=1、不一致=0 |
| 位置 | `exp(-d / τ)`（d は代表点間距離 mm。τ = max(match_tol_mm, search_radius_mm / 5)、既定 10mm。※ τ=match_tol_mm (0.5mm) では数 mm の移動でスコアがほぼ 0 になり「移動」をマッチングできないため、探索半径に比例した緩い減衰とする） |
| サイズ | `min(a,b)/max(a,b)`（半径・文字高さ・bbox 対角長など種別代表寸法） |
| 回転 | `cos²(Δθ/2)` 相当（角度差 0°→1、90°→0.5、180°→0 ※線分は 180° 対称を考慮） |
| 形状 | LINE: 端点距離ベース。ポリライン: 頂点数一致＋頂点列距離。円/円弧: 中心距離＋半径差 |
| 文字列 | `1 - levenshtein(a, b) / max(len)`（正規化済み平文で比較） |

重み表（既定値。`config.py` で調整可能）：

| 種別 | layer | 位置 | サイズ | 回転 | 形状 | 文字列 |
|---|---|---|---|---|---|---|
| LINE/ARC/CIRCLE/POLYLINE | 0.15 | 0.30 | 0.20 | 0.10 | 0.25 | — |
| TEXT/MTEXT | 0.10 | 0.30 | 0.15 | 0.05 | — | 0.40 |
| INSERT | 0.10 | 0.35 | 0.15 | 0.10 | —(block_name 一致は前提) | 0.30(属性値) |
| DIMENSION | 0.10 | 0.30 | 0.10 | 0.05 | 0.15(defpoints) | 0.30(表示文字) |

分類ルール（マッチ成立ペアに対して）：

```
位置以外のスコアが全て ≥ 0.999          → moved
normalized_text が相違                  → modified_text
形状パラメータ（座標・半径・頂点）が相違 → modified_geometry
layer のみ相違                          → modified_layer
color/lineweight/linetype のみ相違      → modified_attribute
（複数該当時は modified_text > modified_geometry > moved > その他 の優先順で主分類、
 changed_props に全変更属性を列挙）
```

計算量対策：完全一致パス（ハッシュ照合、O(n)）で大半を除外後、残りを
STRtree 半径検索で候補圧縮。1 図面 5,000 エンティティ・変更 5% 程度なら
残存 250 前後であり、割当計算は十分軽い。

### 8.5 既定パラメータ一覧

| パラメータ | 既定値 | CLI オプション | 意味 |
|---|---|---|---|
| dpi | 300 | `--dpi` | レンダリング解像度 |
| max_pixels | 8000 | `--max-pixels` | 出力画像長辺の上限（超過時は縮小＋WARN） |
| tolerance_mm | 0.2 | `--tolerance-mm` | 視覚差分の距離許容値 |
| cluster_distance_mm | 5.0 | `--cluster-mm` | 差分画素クラスタリングの結合距離 |
| min_region_px | 9 | `--min-region-px` | ノイズ棄却する最小クラスタ面積 |
| match_tol_mm | 0.5 | `--match-tol-mm` | エンティティ位置類似度の基準距離 |
| search_radius_mm | 50 | `--search-radius-mm` | マッチング候補の探索半径 |
| match_threshold | 0.55 | `--match-threshold` | マッチ成立の最低スコア |
| mode | strict | `--mode {strict,auto}` | 位置合わせモード |

---

## 9. CLI・入出力仕様

### 9.1 コマンド体系

```
dxfdiff inspect  <file.dxf>                     # 単体検査（§6.1 の結果を表示）
dxfdiff layouts  <file.dxf>                     # レイアウト一覧
dxfdiff render   <file.dxf> -o out.png [opts]   # 単体レンダリング（デバッグ用）
dxfdiff compare  <before.dxf> <after.dxf> [opts]  # 本体
dxfdiff evaluate <testset_dir>                  # テストセット一括評価（§12）
```

### 9.2 `compare` の主要オプション

```
dxfdiff compare before.dxf after.dxf \
    --out ./result                # 出力ディレクトリ（既定 ./dxfdiff_out）
    --layout Model                # 比較レイアウト（既定 Model）
    --mode strict|auto            # 位置合わせモード（既定 strict）
    --dpi 300
    --tolerance-mm 0.2
    --ignore-attributes           # 色・線幅・線種のみの差分を報告しない
    --layers "WALL,DIM"           # 比較対象レイヤーの限定（省略時は全表示レイヤー）
    --exclude-layers "FRAME"      # 除外レイヤー（図枠除外などに使用）
    --pdf                         # report.pdf も出力
    --json-only                   # 画像出力を省略（バッチ・CI 用）
```

### 9.3 終了コード

| code | 意味 |
|---|---|
| 0 | 比較成功・差分なし |
| 1 | 比較成功・差分あり |
| 2 | 入力エラー（ファイル不存在、レイアウト不存在、DXF 読込不能） |
| 3 | 比較続行不能な内部エラー |

### 9.4 出力ディレクトリ構成

```
result/
├── report.html
├── diff_overlay.png
├── before.png
├── after.png
├── diff.json
├── diff.csv
└── report.pdf        （--pdf 時のみ）
```

---

## 10. HTMLレポート（簡易UI）設計

PoC では対話型ビューアーを作らず、**単一ファイルの静的 HTML**（依存 CDN なし、
画像 Base64 埋め込み）で最低限のレビュー体験を提供する。

### 10.1 画面構成（ワイヤーフレーム）

```
┌──────────────────────────────────────────────────────────┐
│ dxfdiff report   before: a.dxf   after: b.dxf   2026-07-17 │
│ モード: auto  位置合わせ信頼度: 0.94   警告: 2件 [展開▼]     │
├────────────────────────────┬─────────────────────────────┤
│ [表示切替] ◉オーバーレイ    │  差分一覧 (12件)              │
│           ○変更前 ○変更後  │ ┌─────────────────────────┐ │
│ [凡例] 追加■赤 削除■青     │ │C-0001 追加      LAYER:WALL│ │
│        共通■グレー         │ │C-0002 寸法文字変更 1200→1250│ │
│ ┌────────────────────┐    │ │C-0003 移動      LINE      │ │
│ │                     │    │ │  ...                     │ │
│ │   diff_overlay.png  │    │ └─────────────────────────┘ │
│ │   （CSSズーム・パン）│    │  行クリック → 左の該当領域へ │
│ │                     │    │  スクロール＆黄色枠を強調     │
│ └────────────────────┘    │                              │
├────────────────────────────┴─────────────────────────────┤
│ 警告一覧 / 実行パラメータ / 入力ファイル情報（折りたたみ）      │
└──────────────────────────────────────────────────────────┘
```

### 10.2 実装方針

- Jinja2 テンプレート 1 枚＋素の JavaScript（数百行以内）。フレームワークは使わない。
- 画像切替（オーバーレイ / 変更前 / 変更後）は `<img>` の差し替えのみ。
- ズーム・パンは CSS transform（`scale` / `translate`）で実装。ホイールズーム＋ドラッグパン。
- 差分一覧テーブルの行クリックで、該当 ChangeRegion の bbox に強調枠を重ねて表示し、
  ビューをその位置へ移動する（`diff.json` の内容をテンプレートで JS 変数に埋め込む）。
- **左右並列表示・同期ズーム・点滅・スワイプ比較は MVP へ先送り**（§2.2）。

---

## 11. エラー処理・警告仕様

### 11.1 警告コード一覧

| code | level | 発生条件 | 動作 |
|---|---|---|---|
| UNITS_MISSING | WARN | $INSUNITS 未設定 | mm と仮定して続行 |
| UNITS_MISMATCH | WARN | 両者の単位が不一致 | before の単位に換算して続行 |
| FONT_MISSING | WARN | フォント解決不能 | 代替フォントで両者を描画 |
| XREF_UNSUPPORTED | WARN | XREF / IMAGE / UNDERLAY を検出 | 描画・比較から除外 |
| ENTITY_UNSUPPORTED | WARN | 対象外エンティティ（§2.2）を検出 | 描画可能なら視覚差分のみ反映、構造差分から除外。種別・件数を列挙 |
| ENTITY_3D | WARN | Z 非ゼロ / 3D 系エンティティ | XY 投影 or 除外 |
| PROXY_ENTITY | WARN | プロキシオブジェクト | 除外 |
| ALIGN_LOW_CONFIDENCE | WARN | 位置合わせ信頼度 < 0.3 | 補正なしに戻して続行 |
| IMAGE_DOWNSCALED | WARN | max_pixels 超過 | 解像度を下げて続行（実効 dpi を明記） |
| LAYOUT_NOT_FOUND | ERROR | 指定レイアウト不存在 | exit=2 |
| DXF_UNREADABLE | ERROR | ezdxf で読込不能・破損 | exit=2 |
| EXTENTS_INVALID | ERROR | 図面範囲が計算不能（空図面等） | exit=2 |

### 11.2 方針

- WARN はすべて `diff.json` の `warnings` 配列と HTML レポート冒頭、および標準エラー出力へ出す。
- 「片方だけ代替フォント」「片方だけ依存欠落」のような**非対称な状態は必ず WARN 化**する。
  実変更でない差分の大量検出は PoC 評価を汚染するため、ここを省略しない（設計上の必須要件）。

---

## 12. テスト・評価計画

### 12.1 単体テスト（pytest）

| 対象 | 主なテスト観点 |
|---|---|
| normalizer | LINE 端点順序正規化、MTEXT 書式コード除去、閉ポリライン開始点正規化、角度正規化 |
| visual_diff | 同一画像→差分ゼロ、1px 線幅差→差分ゼロ（tol 内）、tol 超の線→検出、境界帯の除外 |
| alignment | 既知の平行移動/回転/縮尺を注入した合成画像で推定誤差 < 0.5px / 0.05° を確認 |
| matcher | 完全一致除外、moved/modified_* の分類、閾値境界、対称性（before/after 入替で added↔deleted） |
| inspector | 単位欠落、フォント欠落、未対応エンティティ検出 |
| reporter | JSON スキーマ妥当性（jsonschema で検証）、CSV 列数 |

### 12.2 テストセット（正解ラベル付き 20〜50 組）

実図面の入手に依存しないよう、**ezdxf でベース図面と変更をスクリプト生成**する
（`tools/gen_testset.py`）。各ケースは `before.dxf` / `after.dxf` /
`expected.json`（正解ラベル）の 3 点セット。

| カテゴリ | ケース例 | 件数目安 |
|---|---|---|
| 無変更 | 同一ファイル、再保存のみ（ハンドル再採番）、エンティティ順序入替 | 3 |
| 追加/削除 | 線・円・ポリライン・文字・INSERT の追加/削除 | 8 |
| 移動 | 単一エンティティの平行移動（0.1 / 0.5 / 5 / 50 mm の各距離） | 4 |
| 形状変更 | 線の延長、円の半径変更、ポリライン頂点追加 | 5 |
| 文字変更 | TEXT 内容変更、MTEXT 書式のみ変更（=差分なしが正解）、寸法値変更 | 5 |
| 属性変更 | 色のみ、レイヤーのみ、線種のみ | 3 |
| ブロック | ブロック定義変更、INSERT の位置/回転/尺度変更 | 4 |
| 位置合わせ | 図面全体の平行移動/回転/縮尺（モード B の検証） | 4 |
| ノイズ耐性 | 全エンティティを 0.01mm 揺らす（=差分なしが正解） | 2 |
| 複合 | 上記を混在させた「実務想定」ケース | 5〜10 |

`expected.json` 形式：

```json
{
  "case": "text_change_01",
  "compare_mode": "strict",
  "expected_regions": [
    {"kind": "modified_text", "bbox_wcs": [100, 50, 140, 60],
     "before_value": "1200", "after_value": "1250"}
  ]
}
```

### 12.3 評価指標と合格基準（`tools/evaluate.py`）

検出領域と正解ラベルの対応付けは「bbox の IoU ≥ 0.3 かつ kind 一致」で正解とみなす。

| 指標 | 定義 | 合格基準 |
|---|---|---|
| 再現率 (recall) | 正解変更のうち検出できた割合 | ≥ 90% |
| 適合率 (precision) | 検出のうち正解だった割合 | ≥ 80% |
| kind 正解率 | 正検出のうち分類ラベルまで一致した割合 | ≥ 80% |
| 位置合わせ残差 | モード B ケースでの補正後残差 | ≤ 2px |
| 処理時間 | A3・300dpi・5,000 エンティティ相当 | ≤ 30 秒 |

評価結果は `evaluate.py` が Markdown 表で出力し、PoC 最終報告に転記する。

### 12.4 参照実装との突き合わせ（任意）

環境が用意できる場合、AutoCAD の **COMPARE 機能**の結果をスクリーンショット目視で
突き合わせ、検出傾向の妥当性確認に使う（自動比較はしない。検証基準の一つという位置付け）。

---

## 13. リスクと対策

| # | リスク | 影響 | PoC での対策 |
|---|---|---|---|
| R1 | ezdxf の描画が AutoCAD と一致しない | 見た目基準の顧客要件を満たせない可能性 | 両者を同一エンジンで描画し「相対差分の正しさ」を検証目標にする。描画品質の限界は PoC 報告書に明記し、ODA/AutoCAD への切替判断材料とする |
| R2 | フォントが片方だけ代替される | 文字部の大量誤検出 | Inspector で使用フォントを検査し WARN。両ファイルに同一の代替設定を強制適用 |
| R3 | アンチエイリアス・線幅差の誤検出 | precision 低下 | モノクロ固定線幅描画＋距離許容型差分（§6.2, §8.3） |
| R4 | 自動位置合わせが実変更を吸収する | recall 低下・重大な見落とし | 既定を strict にし、auto でも剛体＋一様縮尺までに制限。変換行列と信頼度を必ずレポート |
| R5 | 大判図面でメモリ不足 | クラッシュ | max_pixels 上限で縮小＋WARN（タイル化は MVP） |
| R6 | 未対応エンティティ（HATCH/SPLINE 等）混入 | 構造差分の欠落 | 検出して WARN、視覚差分では拾える設計。件数を報告し MVP 要件へフィードバック |
| R7 | 再保存だけでハンドル・順序が変わる | 偽の差分 | ハンドル非依存の正規化マッチング（§6.5, §6.6）。テストセットに再保存ケースを含める |
| R8 | 微小変更がノイズ棄却される | recall 低下 | 許容値を物理長指定にし、min_region_px を小さく保つ。0.1〜0.5mm 移動ケースで感度を実測 |
| R9 | DIMENSION の内部構造が複雑 | 寸法差分の精度不足 | PoC では実測値＋表示文字列＋defpoints の比較に限定。詳細なジオメトリ比較は MVP |
| R10 | テスト用の実図面が入手できない | 評価の妥当性不足 | スクリプト生成テストセットを主とし、可能なら実図面数組を追加で確保 |

---

## 14. 開発スケジュール

インターンシップ 6 週間・1〜2 名を想定した週次計画（4 週間の場合は W5–W6 を縮約し、
DIMENSION・INSERT 対応と HTML レポートを簡略化する）。

| 週 | 作業 | マイルストーン |
|---|---|---|
| W1 | 環境構築、リポジトリ整備、`CadRenderer` インターフェース定義、Inspector 実装、ezdxf での単体レンダリング（`inspect` / `layouts` / `render` コマンド） | 任意の DXF を PNG 化できる |
| W2 | 共通描画範囲の算出、変換行列管理、VisualDiff（マスク・距離変換・クラスタリング）、オーバーレイ PNG 出力 | strict モードで赤青黒の差分 PNG が出る |
| W3 | Alignment モード B（phaseCorrelate + ECC）、テストセット生成スクリプト、単体テスト整備 | 位置ズレ図面の自動補正が動く |
| W4 | EntityExtractor / normalizer（LINE/ARC/CIRCLE/POLYLINE/TEXT/MTEXT）、EntityMatcher とマッチング分類 | 構造差分 JSON が出る |
| W5 | INSERT / DIMENSION 対応、Integrator（統合・ChangeRegion 生成）、CSV / JSON 出力確定 | 統合差分（C-XXXX）が出る |
| W6 | HTML レポート、evaluate.py による定量評価、パラメータ調整、PoC 報告書（精度実測値・ezdxf 限界の整理・MVP への提言） | 合格基準（§12.3）の判定と最終報告 |

---

## 15. 将来拡張（MVP以降への接続）

PoC の設計判断のうち、将来拡張を見込んで **今やっておくこと** と **やらないこと** を明確化する。

### 15.1 PoC でやっておくこと（拡張の布石）

- `CadRenderer` 抽象化（§4.3）— ODA SDK / AutoCAD / APS レンダラーの差し替え口
- 座標を物理単位で持つ diff.json スキーマ — ビューアー UI・PDF/画像比較でも再利用可能
- 描画プロファイルの明示的なデータ化 — CTB/STB 対応時の拡張点
- 二値化・位置合わせ関数の差し替え可能な構造 — モード C（スキャン比較）への布石
- 「共通ページ表現」を意識した RenderResult（raster + 変換行列 + 単位）— 多形式対応の基盤

### 15.2 MVP で追加する主な項目（本書スコープ外）

ペーパー空間・ビューポート、レイヤーフィルター UI、HATCH・SPLINE・属性付きブロック、
2点/3点手動位置合わせ、React + Canvas/WebGL の対話ビューアー（左右並列・同期ズーム・
点滅・スワイプ）、大判図面のタイル化と画像ピラミッド、PDF レポートの拡充、バッチ比較。

### 15.3 製品化で検討する項目

ODA Drawings SDK または AutoCAD/APS レンダラー、DWG 対応、PDF・画像との異形式比較
（共通ページ表現）、複数図面の自動ペアリング、ジョブキュー、アクセス権・監査ログ、
誤検出の学習・抑制（AI 適用領域）。

---

## 16. 参考資料

- MIIDEL 製品紹介（共栄システムズ）: https://www.kyoei.co.jp/fks/search/productlist/miidel.html
  - Windows 向けローカルアプリ。追加=赤 / 削除=青 / 変更なし=黒。JPEG/PNG/TIFF/PDF/AI/Office/DWG/DXF 対応。DXF・DWG 対応には AutoCAD のソフトウェアとアカウントが別途必要
- ezdxf ドキュメント: https://ezdxf.readthedocs.io/ （drawing add-on、bbox モジュール、既知の描画制約）
- OpenCV: `phaseCorrelate`, `findTransformECC`, `findHomography`, `distanceTransform`, `connectedComponentsWithStats`
- DXF リファレンス（Autodesk）: HEADER / TABLES / BLOCKS / ENTITIES / OBJECTS セクション構造
- AutoCAD COMPARE 機能（検証基準としての参照）
- Open Design Alliance Drawings SDK（製品化段階の候補）
- Autodesk Platform Services Design Automation API（製品化段階の候補）
