"""距離許容型視覚差分のテスト（設計書 §8.3, §12.1）.

合成画像（白背景 255・黒前景 0）に対して直接検証する。
"""

import cv2
import numpy as np

from dxfdiff.config import DiffParams, RenderProfile
from dxfdiff.renderer.base import RenderResult
from dxfdiff.visual_diff import compute_visual_diff


def _render_result(img: np.ndarray, dpi: float = 300.0) -> RenderResult:
    eye = np.eye(3)
    return RenderResult(image=img, wcs_to_px=eye, px_to_wcs=eye,
                        profile=RenderProfile(), window_wcs=(0, 0, 1, 1),
                        effective_dpi=dpi)


def _blank(h=200, w=200) -> np.ndarray:
    return np.full((h, w), 255, dtype=np.uint8)


def test_identical_images_no_diff():
    img = _blank()
    cv2.line(img, (20, 20), (180, 20), 0, 2)
    result = compute_visual_diff(_render_result(img), _render_result(img.copy()),
                                 np.eye(3), DiffParams())
    assert not result.added.any()
    assert not result.deleted.any()
    assert result.clusters == []


def test_one_pixel_shift_within_tolerance():
    """1px のずれ（≈0.08mm @300dpi）は許容値 0.2mm 内なので差分なし."""
    before = _blank()
    after = _blank()
    cv2.line(before, (20, 100), (180, 100), 0, 2)
    cv2.line(after, (20, 101), (180, 101), 0, 2)
    result = compute_visual_diff(_render_result(before), _render_result(after),
                                 np.eye(3), DiffParams())
    assert result.clusters == []


def test_added_line_detected():
    before = _blank()
    after = _blank()
    cv2.line(before, (20, 50), (180, 50), 0, 2)
    cv2.line(after, (20, 50), (180, 50), 0, 2)
    cv2.line(after, (20, 150), (180, 150), 0, 2)  # 追加された線
    result = compute_visual_diff(_render_result(before), _render_result(after),
                                 np.eye(3), DiffParams())
    assert result.added.any()
    assert not result.deleted.any()
    assert len(result.clusters) == 1
    c = result.clusters[0]
    assert c.added_px > 0 and c.deleted_px == 0
    x0, y0, x1, y1 = c.bbox_px
    assert y0 >= 145 and y1 <= 155


def test_deleted_line_detected():
    before = _blank()
    after = _blank()
    cv2.line(before, (100, 20), (100, 180), 0, 2)
    result = compute_visual_diff(_render_result(before), _render_result(after),
                                 np.eye(3), DiffParams())
    assert len(result.clusters) == 1
    assert result.clusters[0].deleted_px > 0
    assert result.clusters[0].added_px == 0


def test_noise_below_min_region_rejected():
    before = _blank()
    after = _blank()
    after[100, 100] = 0  # 1px のノイズ（min_region_px=9 未満）
    result = compute_visual_diff(_render_result(before), _render_result(after),
                                 np.eye(3), DiffParams())
    assert result.clusters == []


def test_nearby_diffs_clustered_together():
    """クラスタ距離内の複数差分は 1 つの変更箇所にまとまる（設計書 §6.4）."""
    before = _blank(400, 400)
    after = _blank(400, 400)
    # 5mm = 59px @300dpi。20px 間隔の 2 本は 1 クラスタになる
    cv2.line(after, (100, 100), (200, 100), 0, 2)
    cv2.line(after, (100, 120), (200, 120), 0, 2)
    result = compute_visual_diff(_render_result(before), _render_result(after),
                                 np.eye(3), DiffParams())
    assert len(result.clusters) == 1
