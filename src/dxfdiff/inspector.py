"""事前検査 — 変更前後ペアの検査と相互チェック（設計書 §6.1）.

単一ファイルの検査は CadRenderer.inspect() に委譲し、このモジュールは
「ペアとしての」検査（単位不一致・フォント差・バージョン差など、
実変更ではない差分の原因になる非対称性の検出）を担当する。
"""

from __future__ import annotations

from pathlib import Path

from dxfdiff.renderer.base import CadRenderer, Finding, InspectionReport


class InspectionError(Exception):
    """比較を中止すべき検査エラー（設計書 §11.1 の ERROR 相当）."""


def inspect_pair(
    renderer: CadRenderer,
    before_path: Path,
    after_path: Path,
) -> tuple[InspectionReport, InspectionReport, list[Finding]]:
    """変更前後の検査結果と、相互比較の警告一覧を返す.

    どちらかに ERROR レベルの問題があれば InspectionError を送出する。
    """
    rep_b = renderer.inspect(before_path)
    rep_a = renderer.inspect(after_path)
    _tag(rep_b.findings, "before")
    _tag(rep_a.findings, "after")

    for rep in (rep_b, rep_a):
        if rep.has_error():
            msgs = "; ".join(f.message for f in rep.findings if f.level == "ERROR")
            raise InspectionError(f"{rep.path}: {msgs}")

    return rep_b, rep_a, cross_check(rep_b, rep_a)


def cross_check(rep_b: InspectionReport, rep_a: InspectionReport) -> list[Finding]:
    """変更前後の相互比較警告（設計書 §6.1 I-1, I-2, I-6）."""
    findings: list[Finding] = []
    if rep_b.dxf_version != rep_a.dxf_version:
        findings.append(Finding(
            "INFO", "VERSION_MISMATCH",
            f"DXF バージョンが異なります: {rep_b.dxf_version} / {rep_a.dxf_version}"))
    if rep_b.insunits != rep_a.insunits:
        findings.append(Finding(
            "WARN", "UNITS_MISMATCH",
            f"図面単位が異なります: {rep_b.units_name} / {rep_a.units_name}。"
            "before の単位を基準に比較します（自動換算は未実装: TODO）。"))
    fonts_b, fonts_a = set(rep_b.fonts), set(rep_a.fonts)
    if fonts_b != fonts_a:
        findings.append(Finding(
            "WARN", "FONT_MISSING",
            "使用フォント一覧が一致しません（片側のみの代替描画に注意）: "
            f"before={sorted(fonts_b - fonts_a)} after={sorted(fonts_a - fonts_b)}"))
    return findings


def _tag(findings: list[Finding], name: str) -> None:
    for f in findings:
        if f.file is None:
            f.file = name
