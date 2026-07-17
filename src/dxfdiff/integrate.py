"""視覚差分と構造差分の統合（設計書 §6.7）.

視覚差分クラスタを基準に、bbox が交差する構造差分エンティティを関連付けて
ChangeRegion を生成する。どのクラスタとも交差しない構造差分は
structural_only（見た目が同じで内部構造のみ変更）として別出力する。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from dxfdiff.alignment import AlignmentResult
from dxfdiff.entities.matcher import MatchResult
from dxfdiff.entities.model import (
    ChangeRegion,
    EntityChange,
    bbox_intersects,
)
from dxfdiff.renderer.base import RenderResult
from dxfdiff.visual_diff import VisualDiffResult


@dataclass
class IntegratedResult:
    regions: list[ChangeRegion] = field(default_factory=list)
    structural_only: list[EntityChange] = field(default_factory=list)

    def summary(self) -> dict:
        by_kind: dict[str, int] = {}
        for r in self.regions:
            by_kind[r.kind] = by_kind.get(r.kind, 0) + 1
        return {
            "regions_total": len(self.regions),
            "by_kind": by_kind,
            "structural_only": len(self.structural_only),
            "added_px": sum(r.added_px for r in self.regions),
            "deleted_px": sum(r.deleted_px for r in self.regions),
        }


def integrate(
    visual: VisualDiffResult,
    matches: MatchResult,
    alignment: AlignmentResult,
    before_render: RenderResult,
    assoc_margin_wcs: float = 1.0,
) -> IntegratedResult:
    result = IntegratedResult()
    used_changes: set[int] = set()

    for idx, cluster in enumerate(visual.clusters, start=1):
        entities: list[EntityChange] = []
        for ci, change in enumerate(matches.changes):
            if bbox_intersects(cluster.bbox_wcs, change.bbox_wcs(),
                               margin=assoc_margin_wcs):
                entities.append(change)
                used_changes.add(ci)

        kind = _region_kind(entities)
        confidence = _confidence(cluster.added_px + cluster.deleted_px,
                                 entities, alignment)
        result.regions.append(ChangeRegion(
            id=f"C-{idx:04d}",
            kind=kind,
            bbox_wcs=cluster.bbox_wcs,
            bbox_px=cluster.bbox_px,
            added_px=cluster.added_px,
            deleted_px=cluster.deleted_px,
            entities=entities,
            confidence=confidence,
        ))

    # 視覚差分に現れなかった構造差分（既定では参考情報として JSON にのみ出力）
    result.structural_only = [
        c for i, c in enumerate(matches.changes) if i not in used_changes
    ]
    return result


def _region_kind(entities: list[EntityChange]) -> str:
    """クラスタの主分類（設計書 §6.7）: 単一種別ならその分類名、複数なら mixed."""
    kinds = {e.change for e in entities}
    if not kinds:
        return "visual_only"
    if len(kinds) == 1:
        return next(iter(kinds))
    return "mixed"


def _confidence(area_px: int, entities: list[EntityChange],
                alignment: AlignmentResult) -> float:
    """信頼度 = f(視覚差分面積, マッチングスコア, 位置合わせ信頼度)（設計書 §6.7）.

    PoC の簡易式。テストセットでの実測に基づく調整は TODO。
    """
    area_term = min(1.0, area_px / 100.0)  # 極小領域は信頼度を下げる
    scores = [e.match_score for e in entities if e.match_score is not None]
    match_term = sum(scores) / len(scores) if scores else 0.8
    return round(min(1.0, 0.2 + 0.4 * area_term + 0.4 * match_term)
                 * alignment.confidence, 4)
