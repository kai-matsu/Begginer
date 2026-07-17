"""CadRenderer 抽象インターフェース（設計書 §4.3）.

差分エンジン・レポート層はこのモジュールの型にのみ依存する。
PoC では EzdxfRenderer を実装し、製品化段階で OdaRenderer /
AutoCadRenderer を追加してもパイプライン側は無変更で動くことを設計目標とする。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from dxfdiff.config import RenderProfile
from dxfdiff.entities.model import BBox, NormalizedEntity


@dataclass
class Finding:
    """検査・処理中の警告 1 件（設計書 §11.1 の警告コード表を参照）."""

    level: str    # INFO | WARN | ERROR
    code: str     # 例: FONT_MISSING, UNITS_MISMATCH
    message: str
    file: str | None = None  # "before" | "after" | None

    def to_dict(self) -> dict:
        return {"level": self.level, "code": self.code,
                "message": self.message, "file": self.file}


@dataclass
class LayoutInfo:
    name: str
    is_model_space: bool


@dataclass
class InspectionReport:
    """事前検査結果（設計書 §6.1）."""

    path: Path
    dxf_version: str = ""
    insunits: int = 0
    units_name: str = "unitless"
    unit_mm: float = 1.0            # 1図面単位あたりの mm
    units_explicit: bool = False
    layouts: list[LayoutInfo] = field(default_factory=list)
    extents: BBox | None = None     # 実エンティティから再計算した範囲
    layers: dict[str, dict] = field(default_factory=dict)   # name -> {off, frozen, plot}
    fonts: list[str] = field(default_factory=list)
    entity_counts: dict[str, int] = field(default_factory=dict)
    unsupported: dict[str, int] = field(default_factory=dict)  # 種別 -> 件数
    findings: list[Finding] = field(default_factory=list)

    def has_error(self) -> bool:
        return any(f.level == "ERROR" for f in self.findings)


@dataclass
class DependencyReport:
    """依存ファイル（フォント・XREF・画像）の充足状況（設計書 §6.1 I-6, I-9）."""

    fonts_used: list[str] = field(default_factory=list)
    fonts_missing: list[str] = field(default_factory=list)
    xrefs: list[str] = field(default_factory=list)
    images: list[str] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)


@dataclass
class RenderResult:
    """レンダリング結果。画像と WCS↔px 変換行列を必ず対で持つ（設計書 §6.2）."""

    image: np.ndarray               # uint8 grayscale (H, W)。背景=255, 前景=0 付近
    wcs_to_px: np.ndarray           # 3x3 アフィン行列
    px_to_wcs: np.ndarray           # 3x3 アフィン行列（逆変換）
    profile: RenderProfile
    window_wcs: BBox                # 描画したビューウィンドウ（マージン込み）
    effective_dpi: float            # max_pixels 制限で縮小された場合の実効 DPI
    findings: list[Finding] = field(default_factory=list)

    def wcs_point_to_px(self, x: float, y: float) -> tuple[float, float]:
        v = self.wcs_to_px @ np.array([x, y, 1.0])
        return float(v[0]), float(v[1])

    def wcs_bbox_to_px(self, bbox: BBox) -> tuple[int, int, int, int]:
        x0, y0 = self.wcs_point_to_px(bbox[0], bbox[1])
        x1, y1 = self.wcs_point_to_px(bbox[2], bbox[3])
        return (int(min(x0, x1)), int(min(y0, y1)),
                int(max(x0, x1)) + 1, int(max(y0, y1)) + 1)

    def px_bbox_to_wcs(self, bbox: tuple[int, int, int, int]) -> BBox:
        v0 = self.px_to_wcs @ np.array([bbox[0], bbox[1], 1.0])
        v1 = self.px_to_wcs @ np.array([bbox[2], bbox[3], 1.0])
        return (min(v0[0], v1[0]), min(v0[1], v1[1]),
                max(v0[0], v1[0]), max(v0[1], v1[1]))


class CadRenderer(ABC):
    """CAD レンダラー抽象インターフェース（設計書 §4.3）."""

    @abstractmethod
    def inspect(self, file: Path) -> InspectionReport:
        """DXF メタ情報・未対応要素を検査する（設計書 §6.1）."""

    @abstractmethod
    def list_layouts(self, file: Path) -> list[LayoutInfo]:
        """モデル空間・ペーパー空間レイアウトの一覧を返す."""

    @abstractmethod
    def render(
        self,
        file: Path,
        layout: str,
        profile: RenderProfile,
        window: BBox | None = None,
        scale_px_per_unit: float | None = None,
    ) -> RenderResult:
        """共通プロファイルでラスター描画する。

        window / scale_px_per_unit をパイプラインから与えることで、
        変更前後を同一ビューウィンドウ・同一スケールで描画する（設計書 §6.2）。
        省略時は当該ファイル単体の範囲から自動決定する。
        """

    @abstractmethod
    def extract_entities(self, file: Path, layout: str) -> list[NormalizedEntity]:
        """比較用に正規化したエンティティ一覧を返す（設計書 §6.5）."""

    @abstractmethod
    def resolve_dependencies(self, file: Path) -> DependencyReport:
        """フォント・XREF・画像など依存ファイルの充足状況を返す."""

    @abstractmethod
    def block_definition_hashes(self, file: Path) -> dict[str, str]:
        """ブロック名 → 定義内容の正規化ハッシュ。定義変更検出に使う（設計書 §6.6）."""
