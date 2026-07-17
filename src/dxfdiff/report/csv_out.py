"""diff.csv の生成（設計書 §7.6 列定義）. Excel レビュー用に UTF-8 BOM 付き."""

from __future__ import annotations

import csv
from pathlib import Path

from dxfdiff.entities.model import ChangeRegion

COLUMNS = [
    "id", "kind", "kind_label_ja", "layer", "entity_kind",
    "bbox_wcs_xmin", "bbox_wcs_ymin", "bbox_wcs_xmax", "bbox_wcs_ymax",
    "before_value", "after_value", "visual_area_px", "confidence",
]


def write_diff_csv(path: Path, regions: list[ChangeRegion]) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(COLUMNS)
        for r in regions:
            layer, entity_kind, before_v, after_v = _representative(r)
            writer.writerow([
                r.id, r.kind, r.kind_label_ja, layer, entity_kind,
                *(round(v, 4) for v in r.bbox_wcs),
                before_v, after_v,
                r.added_px + r.deleted_px, r.confidence,
            ])


def _representative(region: ChangeRegion) -> tuple[str, str, str, str]:
    """代表エンティティのレイヤー・種別・変更前後値を取り出す."""
    if not region.entities:
        return "", "", "", ""
    e = region.entities[0]
    before_v = _value_of(e.before) if e.before else ""
    after_v = _value_of(e.after) if e.after else ""
    return e.layer, e.kind, before_v, after_v


def _value_of(ne) -> str:
    props = ne.props
    for key in ("displayed_text", "normalized_text", "block_name", "radius"):
        if key in props and props[key] not in (None, ""):
            return str(props[key])
    return ""
