"""比較パイプライン（設計書 §4.2 の処理シーケンス [1]〜[8] を統括する）.

CLI からは run_compare() を呼ぶ。CadRenderer 抽象にのみ依存し、
ezdxf 固有の処理は EzdxfRenderer に閉じる。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from dxfdiff.alignment import AlignmentResult, align
from dxfdiff.config import DiffParams, RenderProfile
from dxfdiff.entities.matcher import MatchResult, match_entities
from dxfdiff.entities.normalizer import apply_wcs_transform
from dxfdiff.inspector import InspectionError, inspect_pair
from dxfdiff.integrate import IntegratedResult, integrate
from dxfdiff.renderer.base import CadRenderer, Finding
from dxfdiff.renderer.ezdxf_renderer import EzdxfRenderer, common_window
from dxfdiff.report import csv_out, image_out, json_out
from dxfdiff.report.html_report import write_html_report
from dxfdiff.visual_diff import VisualDiffResult, compute_visual_diff


class CompareError(Exception):
    """比較続行不能なエラー（exit=2 相当。設計書 §9.3）."""


@dataclass
class CompareOutcome:
    diff_json: dict
    integrated: IntegratedResult
    alignment: AlignmentResult
    warnings: list[Finding]

    @property
    def has_diff(self) -> bool:
        return bool(self.integrated.regions or self.integrated.structural_only)


def run_compare(
    before_path: Path,
    after_path: Path,
    params: DiffParams,
    profile: RenderProfile,
    out_dir: Path,
    renderer: CadRenderer | None = None,
    write_images: bool = True,
    write_pdf: bool = False,
) -> CompareOutcome:
    renderer = renderer or EzdxfRenderer()
    out_dir.mkdir(parents=True, exist_ok=True)
    warnings: list[Finding] = []

    # [1] 事前検査（設計書 §6.1）
    try:
        rep_b, rep_a, cross_findings = inspect_pair(renderer, before_path, after_path)
    except InspectionError as e:
        raise CompareError(str(e)) from e
    warnings.extend(rep_b.findings)
    warnings.extend(rep_a.findings)
    warnings.extend(cross_findings)

    unit_mm = rep_b.unit_mm  # 単位不一致時は before 基準（換算は cross_check が警告）

    # [2] 共通条件レンダリング（設計書 §6.2: 同一ウィンドウ・同一スケール）
    assert rep_b.extents and rep_a.extents
    window = common_window(rep_b.extents, rep_a.extents)
    scale = profile.dpi / 25.4 * unit_mm
    rr_b = renderer.render(before_path, profile.layout, profile,
                           window=window, scale_px_per_unit=scale)
    rr_a = renderer.render(after_path, profile.layout, profile,
                           window=window, scale_px_per_unit=scale)
    warnings.extend(rr_b.findings)
    warnings.extend(rr_a.findings)

    # [3] 位置合わせ（設計書 §6.3）
    alignment = align(rr_b, rr_a, params, unit_mm)
    warnings.extend(alignment.findings)

    # [4] 視覚差分（設計書 §6.4）
    visual: VisualDiffResult = compute_visual_diff(
        rr_b, rr_a, alignment.transform_px, params)

    # [5][6] 構造差分（設計書 §6.5, §6.6）
    entities_b = renderer.extract_entities(before_path, profile.layout)
    entities_a = renderer.extract_entities(after_path, profile.layout)
    if params.mode == "auto":
        # after 側エンティティにも推定変換を適用して座標比較を成立させる
        entities_a = [apply_wcs_transform(ne, alignment.transform_wcs.tolist())
                      for ne in entities_a]
    matches: MatchResult = match_entities(
        entities_b, entities_a, params, unit_mm,
        block_hashes_before=renderer.block_definition_hashes(before_path),
        block_hashes_after=renderer.block_definition_hashes(after_path),
    )

    # [7] 統合（設計書 §6.7）
    assoc_margin = params.cluster_distance_mm / unit_mm
    integrated = integrate(visual, matches, alignment, rr_b,
                           assoc_margin_wcs=assoc_margin)

    # [8] 出力（設計書 §6.8）
    diff_json = json_out.build_diff_json(rep_b, rep_a, profile, warnings,
                                         alignment, integrated)
    json_out.write_diff_json(out_dir / "diff.json", diff_json)
    csv_out.write_diff_csv(out_dir / "diff.csv", integrated.regions)

    if write_images:
        overlay = image_out.save_overlay(out_dir / "diff_overlay.png",
                                         visual, integrated.regions)
        image_out.save_gray(out_dir / "before.png", rr_b.image)
        image_out.save_gray(out_dir / "after.png", rr_a.image)
        write_html_report(out_dir / "report.html", diff_json, overlay,
                          rr_b.image, rr_a.image, integrated.regions)
        if write_pdf:
            _write_pdf(out_dir / "report.pdf", overlay)

    return CompareOutcome(diff_json=diff_json, integrated=integrated,
                          alignment=alignment, warnings=warnings)


def _write_pdf(path: Path, overlay_bgr) -> None:
    from PIL import Image

    rgb = overlay_bgr[:, :, ::-1]  # BGR -> RGB
    Image.fromarray(rgb).save(path, "PDF", resolution=150.0)
