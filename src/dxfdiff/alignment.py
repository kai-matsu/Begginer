"""位置合わせ（設計書 §6.3, §8.2）.

- モード A (strict): 補正なし。移動自体を変更として検出する改訂比較向け。
- モード B (auto):   平行移動＋回転＋一様縮尺のみ推定。
  ホモグラフィ・局所歪み補正は DXF 同士では実変更を吸収する危険があるため
  意図的に実装しない（モード C はスキャン比較向けで MVP 以降）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from dxfdiff.config import DiffParams
from dxfdiff.renderer.base import Finding, RenderResult

MIN_CONFIDENCE = 0.3  # これ未満は「位置合わせ失敗」とし補正なしへ戻す（設計書 §8.2）


@dataclass
class AlignmentResult:
    mode: str
    transform_px: np.ndarray        # 3x3。after画像 → before画像座標系
    transform_wcs: np.ndarray       # 3x3。after WCS → before WCS
    translation_mm: tuple[float, float] = (0.0, 0.0)
    rotation_deg: float = 0.0
    scale: float = 1.0
    confidence: float = 1.0
    findings: list[Finding] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "mode": self.mode,
            "transform": [[round(v, 8) for v in row] for row in self.transform_wcs.tolist()],
            "translation_mm": [round(v, 4) for v in self.translation_mm],
            "rotation_deg": round(self.rotation_deg, 4),
            "scale": round(self.scale, 6),
            "confidence": round(self.confidence, 4),
        }


def align(before: RenderResult, after: RenderResult, params: DiffParams,
          unit_mm: float) -> AlignmentResult:
    if params.mode == "strict":
        eye = np.eye(3)
        return AlignmentResult(mode="strict", transform_px=eye.copy(),
                               transform_wcs=eye.copy(), confidence=1.0)
    return _align_auto(before, after, unit_mm)


def _align_auto(before: RenderResult, after: RenderResult,
                unit_mm: float) -> AlignmentResult:
    findings: list[Finding] = []
    b_img = before.image
    a_img = after.image

    # 1. 縮尺差の事前チェック（±2% 以内は scale=1 固定）
    #    前景画素の重心からの RMS 半径の比を使う（bbox 対角長と違い回転に不変）
    ratio = _foreground_rms_ratio(b_img, a_img)
    pre_scale = 1.0
    a_work = a_img
    if ratio is not None and abs(ratio - 1.0) > 0.02:
        pre_scale = 1.0 / ratio
        center = (a_img.shape[1] / 2.0, a_img.shape[0] / 2.0)
        m = cv2.getRotationMatrix2D(center, 0.0, pre_scale)
        a_work = cv2.warpAffine(a_img, m, (a_img.shape[1], a_img.shape[0]),
                                borderValue=255)

    # 作業画像: 白背景・細線の CAD 図面では ECC の勾配が立たないため、
    # 前景を明るく反転し、縮小＋ガウシアンぼかしで信号を広げる
    ws = min(1.0, 1600.0 / max(b_img.shape))
    wb = _work_image(b_img, ws)
    wa = _work_image(a_work, ws)

    # 2. 粗い平行移動推定: Hanning 窓付き phaseCorrelate
    #    phaseCorrelate(wa, wb) の戻り値は after→before 方向の平行移動量
    hann = cv2.createHanningWindow((wb.shape[1], wb.shape[0]), cv2.CV_32F)
    (dx, dy), _resp = cv2.phaseCorrelate(wa, wb, hann)

    # 3. ECC 微調整（回転＋平行移動）
    #    findTransformECC の warp は「template(before) 座標 → input(after) 座標」
    #    の写像なので、初期値は phase 結果の逆符号で与える
    criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-6)
    init_warp = np.array([[1, 0, -dx], [0, 1, -dy]], dtype=np.float32)
    candidates: list[np.ndarray] = []  # after→before（作業スケール px）の候補
    try:
        warp = init_warp.copy()
        cv2.findTransformECC(wb, wa, warp, cv2.MOTION_EUCLIDEAN, criteria, None, 5)
        candidates.append(_invert_warp(warp))

        # 3b. 縮尺残差の補正: 縮尺補正を行った場合のみ、アフィン ECC で追い込み
        #     相似変換（一様スケール＋回転）へ射影する。せん断は採用しない。
        if pre_scale != 1.0:
            warp_aff = warp.copy()
            cv2.findTransformECC(wb, wa, warp_aff, cv2.MOTION_AFFINE,
                                 criteria, None, 5)
            sim = _project_to_similarity(warp_aff)
            if sim is not None:
                candidates.append(_invert_warp(sim))
    except cv2.error:
        findings.append(Finding(
            "WARN", "ALIGN_LOW_CONFIDENCE",
            "ECC 位置合わせが収束しませんでした。平行移動のみで続行します。"))
    if not candidates:
        candidates.append(np.array([[1, 0, dx], [0, 1, dy], [0, 0, 1]], dtype=float))

    # 候補から前景 IoU が最大のものを採用（作業スケール→全解像度へ換算）
    def to_full(t: np.ndarray) -> np.ndarray:
        t_full = t.copy()
        t_full[:2, 2] /= ws
        return t_full

    t_euclid = max((to_full(t) for t in candidates),
                   key=lambda t: _mask_iou(b_img, a_work, t))

    # 事前スケール補正と合成: after(px) → scaled → euclid → before(px)
    center = (a_img.shape[1] / 2.0, a_img.shape[0] / 2.0)
    m_scale = np.vstack([cv2.getRotationMatrix2D(center, 0.0, pre_scale), [0, 0, 1]])
    t_px = t_euclid @ m_scale

    # 4. 信頼度 = 変換後前景マスクの IoU
    conf = _mask_iou(b_img, a_img, t_px)
    if conf < MIN_CONFIDENCE:
        findings.append(Finding(
            "WARN", "ALIGN_LOW_CONFIDENCE",
            f"位置合わせ信頼度が低いため補正なしで続行します (IoU={conf:.2f})。"))
        eye = np.eye(3)
        return AlignmentResult(mode="auto", transform_px=eye.copy(),
                               transform_wcs=eye.copy(), confidence=conf,
                               findings=findings)

    # 5. WCS 版の変換行列: T_wcs = M_before⁻¹ · T_px · M_after（設計書 §8.2）
    t_wcs = before.px_to_wcs @ t_px @ after.wcs_to_px

    scale = float(np.hypot(t_wcs[0, 0], t_wcs[1, 0]))
    rotation_deg = float(np.degrees(np.arctan2(t_wcs[1, 0], t_wcs[0, 0])))
    translation_mm = (float(t_wcs[0, 2]) * unit_mm, float(t_wcs[1, 2]) * unit_mm)

    return AlignmentResult(
        mode="auto", transform_px=t_px, transform_wcs=t_wcs,
        translation_mm=translation_mm, rotation_deg=rotation_deg,
        scale=scale, confidence=conf, findings=findings,
    )


def _invert_warp(warp_2x3: np.ndarray) -> np.ndarray:
    """2x3 ワープ行列を 3x3 に拡張して逆変換を返す."""
    t = np.vstack([warp_2x3.astype(float), [0, 0, 1]])
    return np.linalg.inv(t)


def _project_to_similarity(warp_2x3: np.ndarray) -> np.ndarray | None:
    """アフィン 2x3 行列を相似変換（一様スケール＋回転＋平行移動）へ射影する.

    特異値分解で回転成分 R を極分解し、スケールは特異値の幾何平均を使う。
    鏡映（det < 0）になる場合は None を返して破棄する。
    """
    a = warp_2x3[:, :2].astype(float)
    u, s, vt = np.linalg.svd(a)
    r = u @ vt
    if np.linalg.det(r) < 0:
        return None
    scale = float(np.sqrt(s[0] * s[1]))
    sim = np.hstack([scale * r, warp_2x3[:, 2:].astype(float)])
    return sim.astype(np.float32)


def _work_image(img: np.ndarray, scale: float) -> np.ndarray:
    """ECC / phaseCorrelate 用の作業画像（縮小・前景反転・ぼかし）."""
    if scale < 1.0:
        img = cv2.resize(img, None, fx=scale, fy=scale,
                         interpolation=cv2.INTER_AREA)
    inverted = (255 - img).astype(np.float32) / 255.0
    return cv2.GaussianBlur(inverted, (7, 7), 2.0)


def _foreground_rms_ratio(b_img: np.ndarray, a_img: np.ndarray) -> float | None:
    """前景画素の重心からの RMS 半径の比（回転不変な縮尺指標）."""
    def rms(img: np.ndarray) -> float | None:
        ys, xs = np.nonzero(img < 128)
        if len(xs) < 10:
            return None
        cx, cy = xs.mean(), ys.mean()
        return float(np.sqrt(((xs - cx) ** 2 + (ys - cy) ** 2).mean()))

    rb, ra = rms(b_img), rms(a_img)
    if not rb or not ra:
        return None
    return ra / rb


def _mask_iou(b_img: np.ndarray, a_img: np.ndarray, t_px: np.ndarray) -> float:
    h, w = b_img.shape
    warped = cv2.warpAffine(a_img, t_px[:2].astype(np.float32), (w, h), borderValue=255)
    bm = b_img < 128
    am = warped < 128
    # 線画は 1px のズレで IoU が急落するため、軽く膨張してから比較する
    kernel = np.ones((3, 3), np.uint8)
    bm = cv2.dilate(bm.astype(np.uint8), kernel).astype(bool)
    am = cv2.dilate(am.astype(np.uint8), kernel).astype(bool)
    union = (bm | am).sum()
    if union == 0:
        return 1.0
    return float((bm & am).sum() / union)
