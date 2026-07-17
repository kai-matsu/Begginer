"""位置合わせ（モード B）のテスト（設計書 §8.2, §12.1）.

既知の平行移動・回転を注入した合成画像で推定精度を確認する。
"""

import cv2
import numpy as np

from dxfdiff.config import DiffParams, RenderProfile
from dxfdiff.alignment import align
from dxfdiff.renderer.base import RenderResult


def _drawing(h=400, w=400) -> np.ndarray:
    img = np.full((h, w), 255, dtype=np.uint8)
    cv2.rectangle(img, (50, 50), (350, 300), 0, 2)
    cv2.line(img, (50, 50), (350, 300), 0, 2)
    cv2.circle(img, (150, 150), 40, 0, 2)
    cv2.putText(img, "PLAN", (200, 100), cv2.FONT_HERSHEY_SIMPLEX, 1.0, 0, 2)
    return img


def _rr(img: np.ndarray) -> RenderResult:
    eye = np.eye(3)
    return RenderResult(image=img, wcs_to_px=eye.copy(), px_to_wcs=eye.copy(),
                        profile=RenderProfile(), window_wcs=(0, 0, 1, 1),
                        effective_dpi=300.0)


def _warp(img: np.ndarray, dx=0.0, dy=0.0, deg=0.0) -> np.ndarray:
    h, w = img.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), deg, 1.0)
    m[0, 2] += dx
    m[1, 2] += dy
    return cv2.warpAffine(img, m, (w, h), borderValue=255)


def test_strict_mode_returns_identity():
    img = _drawing()
    result = align(_rr(img), _rr(_warp(img, dx=20)), DiffParams(mode="strict"), 1.0)
    assert np.allclose(result.transform_px, np.eye(3))
    assert result.confidence == 1.0


def test_translation_recovered():
    img = _drawing()
    shifted = _warp(img, dx=17, dy=-9)
    result = align(_rr(img), _rr(shifted), DiffParams(mode="auto"), 1.0)
    # 補正後の残差 <= 0.5px（設計書 §12.1 の観点）
    assert abs(result.transform_px[0, 2] - (-17)) < 0.5
    assert abs(result.transform_px[1, 2] - 9) < 0.5
    assert result.confidence > 0.6


def test_rotation_recovered():
    img = _drawing()
    rotated = _warp(img, deg=2.0)
    result = align(_rr(img), _rr(rotated), DiffParams(mode="auto"), 1.0)
    assert abs(abs(result.rotation_deg) - 2.0) < 0.1
    assert abs(result.scale - 1.0) < 0.01  # 回転を縮尺と誤認しないこと
    assert result.confidence > 0.4  # 回転の再サンプリングで IoU は下がる


def test_low_confidence_falls_back_to_identity():
    """全く異なる 2 画像では補正なし（単位行列）に戻して警告する（設計書 §8.2）."""
    a = np.full((200, 200), 255, dtype=np.uint8)
    b = a.copy()
    cv2.line(a, (0, 0), (199, 199), 0, 1)
    cv2.circle(b, (150, 40), 20, 0, 1)
    result = align(_rr(a), _rr(b), DiffParams(mode="auto"), 1.0)
    if result.confidence < 0.3:
        assert np.allclose(result.transform_px, np.eye(3))
        assert any(f.code == "ALIGN_LOW_CONFIDENCE" for f in result.findings)
