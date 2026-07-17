"""diff.json の生成（設計書 §7.4 スキーマ）."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from dxfdiff import __version__
from dxfdiff.alignment import AlignmentResult
from dxfdiff.config import RenderProfile
from dxfdiff.integrate import IntegratedResult
from dxfdiff.renderer.base import Finding, InspectionReport

SCHEMA_VERSION = "1.0"


def build_diff_json(
    before_report: InspectionReport,
    after_report: InspectionReport,
    profile: RenderProfile,
    warnings: list[Finding],
    alignment: AlignmentResult,
    integrated: IntegratedResult,
) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "tool_version": __version__,
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "inputs": {
            "before": _input_info(before_report),
            "after": _input_info(after_report),
        },
        "render_profile": profile.to_dict(),
        "warnings": [f.to_dict() for f in warnings if f.level != "INFO"],
        "alignment": alignment.to_dict(),
        "summary": integrated.summary(),
        "regions": [r.to_dict() for r in integrated.regions],
        "structural_only": [c.to_dict() for c in integrated.structural_only],
    }


def write_diff_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _input_info(report: InspectionReport) -> dict:
    return {
        "path": str(report.path),
        "dxf_version": report.dxf_version,
        "units": report.units_name,
        "sha256": _sha256(report.path),
    }


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()
