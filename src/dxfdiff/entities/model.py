"""比較用データモデル（設計書 §7.2, §7.5）.

- NormalizedEntity: DXF エンティティの正規化表現。ハンドル ID には依存しない。
- EntityChange:     構造差分の 1 件（追加/削除/移動/変更…）。
- ChangeRegion:     視覚差分クラスタと構造差分を統合した最終出力単位。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

BBox = tuple[float, float, float, float]  # (xmin, ymin, xmax, ymax) WCS

# 構造差分の分類（設計書 §6.6）
CHANGE_KINDS = (
    "added",
    "deleted",
    "moved",
    "modified_geometry",
    "modified_text",
    "modified_attribute",
    "modified_layer",
    "block_definition_changed",
)

KIND_LABELS_JA: dict[str, str] = {
    "added": "追加",
    "deleted": "削除",
    "moved": "移動",
    "modified_geometry": "形状変更",
    "modified_text": "文字変更",
    "modified_attribute": "属性変更",
    "modified_layer": "レイヤー変更",
    "block_definition_changed": "ブロック定義変更",
    "mixed": "複合変更",
    "visual_only": "視覚差分のみ",
    "structural_only": "構造のみ変更",
}

# 種別ごとの「位置を表す」プロパティ名。moved 判定に使う（設計書 §8.4）
POSITIONAL_PROPS: dict[str, tuple[str, ...]] = {
    "LINE": ("start", "end"),
    "ARC": ("center",),
    "CIRCLE": ("center",),
    "POLYLINE": ("points",),
    "TEXT": ("position",),
    "MTEXT": ("position",),
    "INSERT": ("insertion_point",),
    "DIMENSION": ("defpoints",),
}


def bbox_union(a: BBox | None, b: BBox | None) -> BBox | None:
    if a is None:
        return b
    if b is None:
        return a
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def bbox_intersects(a: BBox, b: BBox, margin: float = 0.0) -> bool:
    return not (
        a[2] + margin < b[0] or b[2] + margin < a[0]
        or a[3] + margin < b[1] or b[3] + margin < a[1]
    )


@dataclass
class NormalizedEntity:
    """正規化済みエンティティ（設計書 §6.5, §7.2）."""

    kind: str                 # LINE / ARC / CIRCLE / POLYLINE / TEXT / MTEXT / INSERT / DIMENSION
    layer: str
    source_handle: str        # 出典参照用のみ。同一性判定には使わない（設計書 §6.5）
    bbox_wcs: BBox
    props: dict[str, Any]     # 種別固有の正規化プロパティ
    attrs: dict[str, Any] = field(default_factory=dict)  # color / lineweight / linetype

    _GEOM_NDIGITS = 6  # 完全一致ハッシュ用の丸め桁数（図面単位）

    def key_hash(self) -> str:
        """完全一致パス用の正規化ハッシュ（座標は丸めて比較）."""
        payload = json.dumps(
            [self.kind, self.layer, _round_deep(self.props, self._GEOM_NDIGITS),
             _round_deep(self.attrs, self._GEOM_NDIGITS)],
            sort_keys=True, ensure_ascii=False, default=str,
        )
        return hashlib.sha1(payload.encode("utf-8")).hexdigest()

    def rep_point(self) -> tuple[float, float]:
        """マッチング候補検索の代表点（bbox 中心）."""
        x0, y0, x1, y1 = self.bbox_wcs
        return ((x0 + x1) / 2.0, (y0 + y1) / 2.0)

    def size_measure(self) -> float:
        """サイズ類似度に使う代表寸法（bbox 対角長。種別固有値があれば優先）."""
        if "radius" in self.props:
            return float(self.props["radius"])
        if "height" in self.props:
            return float(self.props["height"])
        x0, y0, x1, y1 = self.bbox_wcs
        return float(((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5)

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "layer": self.layer,
            "source_handle": self.source_handle,
            "bbox_wcs": [round(v, 6) for v in self.bbox_wcs],
            "props": _round_deep(self.props, 6),
            "attrs": self.attrs,
        }


def _round_deep(value: Any, ndigits: int) -> Any:
    if isinstance(value, float):
        return round(value, ndigits)
    if isinstance(value, (list, tuple)):
        return [_round_deep(v, ndigits) for v in value]
    if isinstance(value, dict):
        return {k: _round_deep(v, ndigits) for k, v in value.items()}
    return value


@dataclass
class EntityChange:
    """構造差分 1 件。added/deleted は before/after の片側が None."""

    change: str                      # CHANGE_KINDS のいずれか
    kind: str                        # エンティティ種別
    layer: str
    before: NormalizedEntity | None
    after: NormalizedEntity | None
    changed_props: list[str] = field(default_factory=list)
    match_score: float | None = None

    def bbox_wcs(self) -> BBox:
        bbox = bbox_union(
            self.before.bbox_wcs if self.before else None,
            self.after.bbox_wcs if self.after else None,
        )
        assert bbox is not None
        return bbox

    def to_dict(self) -> dict:
        return {
            "change": self.change,
            "kind": self.kind,
            "layer": self.layer,
            "before": self.before.to_dict() if self.before else None,
            "after": self.after.to_dict() if self.after else None,
            "changed_props": self.changed_props,
            "match_score": self.match_score,
        }


@dataclass
class ChangeRegion:
    """最終出力単位（設計書 §7.5）. ID は C-0001 形式で採番する."""

    id: str
    kind: str                        # 主分類（mixed / visual_only を含む）
    bbox_wcs: BBox
    bbox_px: tuple[int, int, int, int]
    added_px: int
    deleted_px: int
    entities: list[EntityChange] = field(default_factory=list)
    confidence: float = 1.0

    @property
    def kind_label_ja(self) -> str:
        return KIND_LABELS_JA.get(self.kind, self.kind)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "kind_label_ja": self.kind_label_ja,
            "bbox_wcs": [round(v, 6) for v in self.bbox_wcs],
            "bbox_px": list(self.bbox_px),
            "visual": {
                "added_px": self.added_px,
                "deleted_px": self.deleted_px,
                "area_px": self.added_px + self.deleted_px,
            },
            "entities": [e.to_dict() for e in self.entities],
            "confidence": round(self.confidence, 4),
        }
