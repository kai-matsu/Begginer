"""既定値・描画プロファイル・差分パラメータの定義（設計書 §7.1, §8.5）."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict


@dataclass(frozen=True)
class RenderProfile:
    """両図面に共通適用する描画条件一式（設計書 §7.1）."""

    layout: str = "Model"
    dpi: int = 300
    max_pixels: int = 8000
    background: str = "white"
    foreground_policy: str = "monochrome_black"
    lineweight_policy: str = "fixed"
    fixed_lineweight_mm: float = 0.35
    linetype_scale: str = "from_header"
    render_frozen_layers: bool = False
    render_off_layers: bool = False
    respect_plot_flag: bool = False
    font_fallback: str = "DejaVu Sans"
    units_assumed_if_missing: str = "mm"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class DiffParams:
    """差分計算パラメータ（設計書 §8.5 既定値）."""

    mode: str = "strict"  # strict | auto
    tolerance_mm: float = 0.2
    cluster_distance_mm: float = 5.0
    min_region_px: int = 9
    match_tol_mm: float = 0.5
    search_radius_mm: float = 50.0
    match_threshold: float = 0.55
    ignore_attributes: bool = False
    include_layers: list[str] = field(default_factory=list)
    exclude_layers: list[str] = field(default_factory=list)

    def tol_px(self, dpi: float) -> int:
        """視覚差分の距離許容値を px に換算する（設計書 §8.3）."""
        return max(1, round(self.tolerance_mm * dpi / 25.4))

    def cluster_px(self, dpi: float) -> int:
        return max(1, round(self.cluster_distance_mm * dpi / 25.4))


# DXF $INSUNITS コード → 1図面単位あたりの mm 換算値。
# 未対応コードは 1.0 (mm) と仮定し UNITS_MISSING 警告を出す（設計書 §6.1 I-2）。
INSUNITS_TO_MM: dict[int, float] = {
    1: 25.4,        # inch
    2: 304.8,       # feet
    4: 1.0,         # mm
    5: 10.0,        # cm
    6: 1000.0,      # m
    8: 0.0254,      # microinch
    9: 0.0254 * 1000 / 1000,  # mil = 1/1000 inch
    10: 914.4,      # yard
    14: 100.0,      # dm ではなく… DXF code 14 = decimeters
}
INSUNITS_NAMES: dict[int, str] = {
    0: "unitless", 1: "inch", 2: "feet", 4: "mm", 5: "cm", 6: "m",
    8: "microinch", 9: "mil", 10: "yard", 14: "dm",
}


def insunits_to_mm(code: int) -> tuple[float, bool]:
    """(mm換算値, 単位が明示されていたか) を返す."""
    if code in INSUNITS_TO_MM:
        return INSUNITS_TO_MM[code], True
    return 1.0, False
