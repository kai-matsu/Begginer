"""E2E テスト: テストセット生成 → compare 実行 → 出力検証（設計書 §12.1）."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tools"))

from gen_testset import generate  # noqa: E402


@pytest.fixture(scope="module")
def testset(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("testset")
    generate(out, names=["identical_01", "add_line_01", "text_change_01"])
    return out


def _run_compare(case_dir: Path, out_dir: Path, *extra: str):
    return subprocess.run(
        [sys.executable, "-m", "dxfdiff.cli", "compare",
         str(case_dir / "before.dxf"), str(case_dir / "after.dxf"),
         "--out", str(out_dir), *extra],
        capture_output=True, text=True, cwd=REPO_ROOT)


def test_identical_pair_exits_zero(testset, tmp_path):
    proc = _run_compare(testset / "identical_01", tmp_path / "out", "--json-only")
    assert proc.returncode == 0, proc.stderr
    data = json.loads((tmp_path / "out" / "diff.json").read_text(encoding="utf-8"))
    assert data["summary"]["regions_total"] == 0
    assert data["structural_only"] == []


def test_added_line_detected_e2e(testset, tmp_path):
    out = tmp_path / "out"
    proc = _run_compare(testset / "add_line_01", out)
    assert proc.returncode == 1, proc.stderr  # 差分あり = exit 1（設計書 §9.3）

    data = json.loads((out / "diff.json").read_text(encoding="utf-8"))
    assert data["summary"]["regions_total"] == 1
    region = data["regions"][0]
    assert region["kind"] == "added"
    assert region["id"] == "C-0001"
    # 追加した線 (220,180)-(320,200) の近傍に bbox がある
    x0, y0, x1, y1 = region["bbox_wcs"]
    assert 215 < x0 < 225 and 315 < x1 < 325

    # 出力ファイル一式（設計書 §9.4）
    for name in ["diff.json", "diff.csv", "diff_overlay.png",
                 "before.png", "after.png", "report.html"]:
        assert (out / name).exists(), name


def test_text_change_detected_e2e(testset, tmp_path):
    out = tmp_path / "out"
    proc = _run_compare(testset / "text_change_01", out, "--json-only")
    assert proc.returncode == 1, proc.stderr
    data = json.loads((out / "diff.json").read_text(encoding="utf-8"))
    kinds = [r["kind"] for r in data["regions"]]
    assert "modified_text" in kinds
    region = next(r for r in data["regions"] if r["kind"] == "modified_text")
    entity = region["entities"][0]
    assert entity["before"]["props"]["normalized_text"] == "1200"
    assert entity["after"]["props"]["normalized_text"] == "1250"
