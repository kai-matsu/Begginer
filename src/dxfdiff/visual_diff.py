"""距離許容型の視覚差分（設計書 §6.4, §8.3）.

単純なピクセル XOR ではなく、前景マスクと距離変換を使い
「相手側の前景から tolerance_px 以内にある画素は同一」とみなす。
これによりアンチエイリアス・1〜2px の線幅差の誤検出を抑える。
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from dxfdiff.config import DiffParams
from dxfdiff.entities.model import BBox
from dxfdiff.renderer.base import RenderResult

FOREGROUND_THRESHOLD = 128  # モノクロ黒描画・白背景前提の固定しきい値（設計書 §8.1）


@dataclass
class VisualCluster:
    """近接する差分画素をまとめた 1 つの変更箇所候補."""

    bbox_px: tuple[int, int, int, int]
    bbox_wcs: BBox
    added_px: int
    deleted_px: int


@dataclass
class VisualDiffResult:
    added: np.ndarray      # bool (H, W)
    deleted: np.ndarray    # bool (H, W)
    common: np.ndarray     # bool (H, W)
    clusters: list[VisualCluster] = field(default_factory=list)
    tol_px: int = 1


def make_foreground_mask(image: np.ndarray) -> np.ndarray:
    """前景マスク生成。スキャン画像対応時は適応的二値化へ差し替える（設計書 §8.1）."""
    return image < FOREGROUND_THRESHOLD


def compute_visual_diff(
    before: RenderResult,
    after: RenderResult,
    transform_px: np.ndarray,
    params: DiffParams,
) -> VisualDiffResult:
    h, w = before.image.shape
    after_aligned = cv2.warpAffine(
        after.image, transform_px[:2].astype(np.float32), (w, h),
        flags=cv2.INTER_LINEAR, borderValue=255)  # 画像外から入る領域は背景色

    bm = make_foreground_mask(before.image)
    am = make_foreground_mask(after_aligned)

    dpi = before.effective_dpi
    tol_px = params.tol_px(dpi)

    # 前景までの距離場（マスクを反転して distanceTransform に渡す）
    d_b = cv2.distanceTransform((~bm).astype(np.uint8), cv2.DIST_L2, 3)
    d_a = cv2.distanceTransform((~am).astype(np.uint8), cv2.DIST_L2, 3)

    added = am & (d_b > tol_px)     # after にあり before の近傍にない
    deleted = bm & (d_a > tol_px)   # before にあり after の近傍にない
    common = (bm | am) & ~added & ~deleted

    # 境界処理: 画像端 tol_px 幅の帯は判定除外（distanceTransform の境界誤差対策）
    band = tol_px
    for m in (added, deleted):
        m[:band, :] = False
        m[-band:, :] = False
        m[:, :band] = False
        m[:, -band:] = False

    clusters = _cluster_diff(added, deleted, before, params)
    return VisualDiffResult(added=added, deleted=deleted, common=common,
                            clusters=clusters, tol_px=tol_px)


def _cluster_diff(
    added: np.ndarray,
    deleted: np.ndarray,
    before: RenderResult,
    params: DiffParams,
) -> list[VisualCluster]:
    """差分画素を膨張＋連結成分解析で「変更箇所」に集約する（設計書 §6.4）."""
    diff = (added | deleted).astype(np.uint8)
    if not diff.any():
        return []

    cluster_px = params.cluster_px(before.effective_dpi)
    ksize = 2 * cluster_px + 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ksize, ksize))
    dilated = cv2.dilate(diff, kernel)

    n_labels, labels = cv2.connectedComponents(dilated, connectivity=8)
    clusters: list[VisualCluster] = []
    for i in range(1, n_labels):
        member = (labels == i)
        a_cnt = int((added & member).sum())
        d_cnt = int((deleted & member).sum())
        if a_cnt + d_cnt < params.min_region_px:
            continue  # ノイズ棄却
        ys, xs = np.nonzero((added | deleted) & member)
        bbox_px = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
        clusters.append(VisualCluster(
            bbox_px=bbox_px,
            bbox_wcs=before.px_bbox_to_wcs(bbox_px),
            added_px=a_cnt,
            deleted_px=d_cnt,
        ))
    clusters.sort(key=lambda c: (-(c.added_px + c.deleted_px)))
    return clusters
