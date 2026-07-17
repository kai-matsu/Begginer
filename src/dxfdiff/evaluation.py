"""テストセットの定量評価（設計書 §12.2, §12.3）.

テストセットの構成:
    testset/
    ├── <case_name>/
    │   ├── before.dxf
    │   ├── after.dxf
    │   └── expected.json    # 正解ラベル

判定基準（設計書 §12.3）:
    検出領域と正解ラベルは「bbox の IoU >= 0.3 かつ kind 一致」で対応付ける。
    合格基準: recall >= 0.90 / precision >= 0.80 / kind 正解率 >= 0.80

実装ノート: 線 1 本の差分など bbox が細長い（面積がほぼゼロの）領域は
素の IoU が不安定なため、両 bbox を BBOX_INFLATE_MM だけ膨張させて
から IoU を計算する（位置と大きさの一致判定としては等価）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from dxfdiff.config import DiffParams, RenderProfile
from dxfdiff.entities.model import BBox

IOU_THRESHOLD = 0.3
BBOX_INFLATE_MM = 2.0
PASS_RECALL = 0.90
PASS_PRECISION = 0.80


@dataclass
class CaseResult:
    name: str
    expected: int
    detected: int
    true_positive: int
    kind_correct: int
    structural_only_ok: bool
    error: str | None = None

    @property
    def passed(self) -> bool:
        if self.error:
            return False
        if self.expected == 0:
            return self.detected == 0 and self.structural_only_ok
        return (self.true_positive == self.expected
                and self.detected == self.true_positive
                and self.structural_only_ok)


@dataclass
class EvaluationReport:
    cases: list[CaseResult] = field(default_factory=list)

    @property
    def all_passed(self) -> bool:
        return all(c.passed for c in self.cases)

    def totals(self) -> tuple[float, float, float]:
        tp = sum(c.true_positive for c in self.cases)
        expected = sum(c.expected for c in self.cases)
        detected = sum(c.detected for c in self.cases)
        kind_ok = sum(c.kind_correct for c in self.cases)
        recall = tp / expected if expected else 1.0
        precision = tp / detected if detected else 1.0
        kind_rate = kind_ok / tp if tp else 1.0
        return recall, precision, kind_rate

    def to_markdown(self) -> str:
        lines = [
            "| case | expected | detected | TP | kind一致 | 判定 |",
            "|---|---|---|---|---|---|",
        ]
        for c in self.cases:
            status = "ERROR: " + c.error if c.error else ("PASS" if c.passed else "FAIL")
            lines.append(f"| {c.name} | {c.expected} | {c.detected} "
                         f"| {c.true_positive} | {c.kind_correct} | {status} |")
        recall, precision, kind_rate = self.totals()
        lines += [
            "",
            f"- recall:    {recall:.3f} (基準 >= {PASS_RECALL})",
            f"- precision: {precision:.3f} (基準 >= {PASS_PRECISION})",
            f"- kind 正解率: {kind_rate:.3f}",
            f"- 総合判定: {'PASS' if self.all_passed else 'FAIL'} "
            f"({sum(c.passed for c in self.cases)}/{len(self.cases)} cases)",
        ]
        return "\n".join(lines)


def evaluate_testset(testset_dir: Path, out_dir: Path) -> EvaluationReport:
    from dxfdiff.pipeline import CompareError, run_compare

    report = EvaluationReport()
    case_dirs = sorted(d for d in Path(testset_dir).iterdir()
                       if d.is_dir() and (d / "expected.json").exists())
    for case_dir in case_dirs:
        expected = json.loads((case_dir / "expected.json").read_text(encoding="utf-8"))
        params = DiffParams(mode=expected.get("compare_mode", "strict"))
        profile = RenderProfile()
        case_out = out_dir / case_dir.name
        try:
            outcome = run_compare(
                case_dir / "before.dxf", case_dir / "after.dxf",
                params, profile, case_out, write_images=False)
        except (CompareError, Exception) as e:  # noqa: BLE001
            report.cases.append(CaseResult(
                name=case_dir.name, expected=len(expected.get("expected_regions", [])),
                detected=0, true_positive=0, kind_correct=0,
                structural_only_ok=False, error=str(e)))
            continue
        report.cases.append(_score_case(case_dir.name, expected, outcome.diff_json))
    return report


def _score_case(name: str, expected: dict, diff_json: dict) -> CaseResult:
    exp_regions = expected.get("expected_regions", [])
    det_regions = diff_json["regions"]

    matched_det: set[int] = set()
    tp = 0
    kind_correct = 0
    for exp in exp_regions:
        best_iou, best_i = 0.0, -1
        for i, det in enumerate(det_regions):
            if i in matched_det:
                continue
            iou = _bbox_iou(tuple(exp["bbox_wcs"]), tuple(det["bbox_wcs"]))
            if iou > best_iou:
                best_iou, best_i = iou, i
        if best_iou >= IOU_THRESHOLD:
            matched_det.add(best_i)
            tp += 1
            if det_regions[best_i]["kind"] == exp["kind"]:
                kind_correct += 1

    # structural_only の期待（省略時はチェックしない）
    structural_ok = True
    exp_structural = expected.get("expected_structural_only")
    if exp_structural is not None:
        actual = sorted(c["change"] for c in diff_json["structural_only"])
        structural_ok = actual == sorted(exp_structural)

    return CaseResult(
        name=name,
        expected=len(exp_regions),
        detected=len(det_regions),
        true_positive=tp,
        kind_correct=kind_correct,
        structural_only_ok=structural_ok,
    )


def _bbox_iou(a: BBox, b: BBox) -> float:
    a = _inflate(a, BBOX_INFLATE_MM)
    b = _inflate(b, BBOX_INFLATE_MM)
    ix0, iy0 = max(a[0], b[0]), max(a[1], b[1])
    ix1, iy1 = min(a[2], b[2]), min(a[3], b[3])
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter = (ix1 - ix0) * (iy1 - iy0)
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def _inflate(bbox: BBox, margin: float) -> BBox:
    return (bbox[0] - margin, bbox[1] - margin, bbox[2] + margin, bbox[3] + margin)
