"""config の既定値・単位換算のテスト（設計書 §8.5）."""

from dxfdiff.config import DiffParams, RenderProfile, insunits_to_mm


def test_default_params_match_design():
    p = DiffParams()
    assert p.mode == "strict"
    assert p.tolerance_mm == 0.2
    assert p.cluster_distance_mm == 5.0
    assert p.min_region_px == 9
    assert p.match_threshold == 0.55


def test_tol_px_conversion():
    p = DiffParams(tolerance_mm=0.2)
    # 0.2mm @ 300dpi ≈ 2.36px → round = 2
    assert p.tol_px(300) == 2
    # 解像度を変えても最低 1px は確保する
    assert p.tol_px(50) == 1


def test_insunits_mapping():
    assert insunits_to_mm(4) == (1.0, True)      # mm
    assert insunits_to_mm(1) == (25.4, True)     # inch
    mm, explicit = insunits_to_mm(0)             # 未設定 → mm と仮定
    assert mm == 1.0 and explicit is False


def test_render_profile_is_serializable():
    d = RenderProfile().to_dict()
    assert d["dpi"] == 300
    assert d["foreground_policy"] == "monochrome_black"
