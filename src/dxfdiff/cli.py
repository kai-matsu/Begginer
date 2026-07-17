"""dxfdiff CLI（設計書 §9）.

コマンド体系:
    dxfdiff inspect  <file.dxf>
    dxfdiff layouts  <file.dxf>
    dxfdiff render   <file.dxf> -o out.png
    dxfdiff compare  <before.dxf> <after.dxf> [opts]
    dxfdiff evaluate <testset_dir>
"""

from __future__ import annotations

import sys
from pathlib import Path

import click

from dxfdiff.config import DiffParams, RenderProfile
from dxfdiff.renderer.ezdxf_renderer import DxfReadError, EzdxfRenderer

EXIT_NO_DIFF = 0
EXIT_HAS_DIFF = 1
EXIT_INPUT_ERROR = 2
EXIT_INTERNAL_ERROR = 3


@click.group()
@click.version_option()
def main() -> None:
    """DXF図面 視覚差分比較ツール (PoC)."""


@main.command()
@click.argument("file", type=click.Path(exists=True, path_type=Path))
def inspect(file: Path) -> None:
    """DXF の事前検査結果を表示する（設計書 §6.1）."""
    renderer = EzdxfRenderer()
    try:
        rep = renderer.inspect(file)
    except DxfReadError as e:
        raise click.ClickException(str(e)) from e
    click.echo(f"path        : {rep.path}")
    click.echo(f"dxf_version : {rep.dxf_version}")
    click.echo(f"units       : {rep.units_name} (1 unit = {rep.unit_mm} mm)")
    click.echo(f"extents     : {rep.extents}")
    click.echo(f"layouts     : {', '.join(li.name for li in rep.layouts)}")
    click.echo(f"layers      : {len(rep.layers)}")
    click.echo("entities    : "
               + ", ".join(f"{k}x{v}" for k, v in sorted(rep.entity_counts.items())))
    for f in rep.findings:
        click.echo(f"[{f.level}] {f.code}: {f.message}")


@main.command()
@click.argument("file", type=click.Path(exists=True, path_type=Path))
def layouts(file: Path) -> None:
    """レイアウト一覧を表示する."""
    for li in EzdxfRenderer().list_layouts(file):
        kind = "model" if li.is_model_space else "paper"
        click.echo(f"{li.name}\t({kind})")


@main.command()
@click.argument("file", type=click.Path(exists=True, path_type=Path))
@click.option("-o", "--output", type=click.Path(path_type=Path), required=True)
@click.option("--layout", default="Model", show_default=True)
@click.option("--dpi", default=300, show_default=True)
def render(file: Path, output: Path, layout: str, dpi: int) -> None:
    """単体レンダリング（デバッグ用）."""
    import cv2

    profile = RenderProfile(layout=layout, dpi=dpi)
    rr = EzdxfRenderer().render(file, layout, profile)
    cv2.imwrite(str(output), rr.image)
    click.echo(f"saved: {output} ({rr.image.shape[1]}x{rr.image.shape[0]} px, "
               f"effective dpi={rr.effective_dpi:.0f})")


@main.command()
@click.argument("before", type=click.Path(exists=True, path_type=Path))
@click.argument("after", type=click.Path(exists=True, path_type=Path))
@click.option("--out", "out_dir", type=click.Path(path_type=Path),
              default=Path("./dxfdiff_out"), show_default=True,
              help="出力ディレクトリ")
@click.option("--layout", default="Model", show_default=True)
@click.option("--mode", type=click.Choice(["strict", "auto"]), default="strict",
              show_default=True, help="位置合わせモード（設計書 §6.3）")
@click.option("--dpi", default=300, show_default=True)
@click.option("--tolerance-mm", default=0.2, show_default=True,
              help="視覚差分の距離許容値")
@click.option("--cluster-mm", default=5.0, show_default=True)
@click.option("--min-region-px", default=9, show_default=True)
@click.option("--match-tol-mm", default=0.5, show_default=True)
@click.option("--search-radius-mm", default=50.0, show_default=True)
@click.option("--match-threshold", default=0.55, show_default=True)
@click.option("--max-pixels", default=8000, show_default=True)
@click.option("--ignore-attributes", is_flag=True,
              help="色・線幅・線種のみの差分を報告しない")
@click.option("--layers", default="", help="比較対象レイヤー（カンマ区切り）")
@click.option("--exclude-layers", default="", help="除外レイヤー（カンマ区切り）")
@click.option("--pdf", "write_pdf", is_flag=True, help="report.pdf も出力する")
@click.option("--json-only", is_flag=True, help="画像出力を省略（バッチ・CI 用）")
def compare(before: Path, after: Path, out_dir: Path, layout: str, mode: str,
            dpi: int, tolerance_mm: float, cluster_mm: float, min_region_px: int,
            match_tol_mm: float, search_radius_mm: float, match_threshold: float,
            max_pixels: int, ignore_attributes: bool, layers: str,
            exclude_layers: str, write_pdf: bool, json_only: bool) -> None:
    """2つの DXF を比較し差分レポートを出力する."""
    from dxfdiff.pipeline import CompareError, run_compare

    params = DiffParams(
        mode=mode, tolerance_mm=tolerance_mm, cluster_distance_mm=cluster_mm,
        min_region_px=min_region_px, match_tol_mm=match_tol_mm,
        search_radius_mm=search_radius_mm, match_threshold=match_threshold,
        ignore_attributes=ignore_attributes,
        include_layers=[s.strip() for s in layers.split(",") if s.strip()],
        exclude_layers=[s.strip() for s in exclude_layers.split(",") if s.strip()],
    )
    profile = RenderProfile(layout=layout, dpi=dpi, max_pixels=max_pixels)

    try:
        outcome = run_compare(before, after, params, profile, out_dir,
                              write_images=not json_only, write_pdf=write_pdf)
    except (CompareError, DxfReadError, KeyError) as e:
        click.echo(f"ERROR: {e}", err=True)
        sys.exit(EXIT_INPUT_ERROR)

    for f in outcome.warnings:
        if f.level != "INFO":
            click.echo(f"[{f.level}] {f.code}: {f.message}", err=True)

    summary = outcome.diff_json["summary"]
    click.echo(f"変更箇所: {summary['regions_total']} 件 "
               f"(構造のみ: {summary['structural_only']} 件)")
    for kind, count in sorted(summary["by_kind"].items()):
        click.echo(f"  {kind}: {count}")
    click.echo(f"出力: {out_dir}")
    sys.exit(EXIT_HAS_DIFF if outcome.has_diff else EXIT_NO_DIFF)


@main.command()
@click.argument("testset_dir", type=click.Path(exists=True, path_type=Path))
@click.option("--out", "out_dir", type=click.Path(path_type=Path),
              default=Path("./dxfdiff_out/evaluation"), show_default=True)
def evaluate(testset_dir: Path, out_dir: Path) -> None:
    """正解ラベル付きテストセットを一括評価する（設計書 §12.3）."""
    from dxfdiff.evaluation import evaluate_testset

    report = evaluate_testset(testset_dir, out_dir)
    click.echo(report.to_markdown())
    sys.exit(EXIT_NO_DIFF if report.all_passed else EXIT_HAS_DIFF)


if __name__ == "__main__":
    main()
