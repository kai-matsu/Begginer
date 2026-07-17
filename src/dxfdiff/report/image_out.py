"""オーバーレイ PNG の合成（設計書 §6.8）.

配色: 共通=グレー(#666666), 追加=赤(#E00000), 削除=青(#0050D0)。
ChangeRegion の bbox に黄色枠＋ID ラベルを描画する。
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from dxfdiff.entities.model import ChangeRegion
from dxfdiff.visual_diff import VisualDiffResult

# BGR (OpenCV)
COLOR_COMMON = (102, 102, 102)   # #666666
COLOR_ADDED = (0, 0, 224)        # #E00000
COLOR_DELETED = (208, 80, 0)     # #0050D0
COLOR_REGION = (0, 200, 240)     # 黄色系の枠


def compose_overlay(visual: VisualDiffResult,
                    regions: list[ChangeRegion]) -> np.ndarray:
    h, w = visual.added.shape
    img = np.full((h, w, 3), 255, dtype=np.uint8)
    img[visual.common] = COLOR_COMMON
    img[visual.deleted] = COLOR_DELETED
    img[visual.added] = COLOR_ADDED

    thickness = max(1, round(min(h, w) / 1000))
    for region in regions:
        x0, y0, x1, y1 = region.bbox_px
        pad = 4 * thickness
        cv2.rectangle(img, (x0 - pad, y0 - pad), (x1 + pad, y1 + pad),
                      COLOR_REGION, thickness)
        cv2.putText(img, region.id, (x0 - pad, max(12, y0 - pad - 4)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.4 * thickness,
                    COLOR_REGION, thickness, cv2.LINE_AA)
    return img


def save_overlay(path: Path, visual: VisualDiffResult,
                 regions: list[ChangeRegion]) -> np.ndarray:
    img = compose_overlay(visual, regions)
    cv2.imwrite(str(path), img)
    return img


def save_gray(path: Path, image: np.ndarray) -> None:
    cv2.imwrite(str(path), image)
