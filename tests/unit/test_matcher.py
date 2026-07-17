"""構造差分マッチング・分類のテスト（設計書 §8.4, §12.1）."""

from dxfdiff.config import DiffParams
from dxfdiff.entities.matcher import match_entities
from dxfdiff.entities.model import NormalizedEntity


def _line(x0, y0, x1, y1, layer="WALL", color=256, handle="1"):
    start, end = sorted([(x0, y0), (x1, y1)])
    return NormalizedEntity(
        kind="LINE", layer=layer, source_handle=handle,
        bbox_wcs=(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)),
        props={"start": list(start), "end": list(end)},
        attrs={"color": color, "lineweight": -1, "linetype": "ByLayer"})


def _text(x, y, value, layer="ANNO", handle="2"):
    return NormalizedEntity(
        kind="TEXT", layer=layer, source_handle=handle,
        bbox_wcs=(x, y, x + 4.0 * len(value), y + 5.0),
        props={"position": [x, y], "rotation": 0.0, "height": 5.0,
               "style": "Standard", "normalized_text": value},
        attrs={"color": 256, "lineweight": -1, "linetype": "ByLayer"})


PARAMS = DiffParams()
UNIT_MM = 1.0


def test_identical_sets_no_changes():
    before = [_line(0, 0, 100, 0), _text(10, 10, "A")]
    after = [_line(0, 0, 100, 0), _text(10, 10, "A")]
    result = match_entities(before, after, PARAMS, UNIT_MM)
    assert result.changes == []
    assert result.unchanged_count == 2


def test_added_and_deleted():
    before = [_line(0, 0, 100, 0)]
    after = [_text(200, 200, "NEW")]
    result = match_entities(before, after, PARAMS, UNIT_MM)
    kinds = sorted(c.change for c in result.changes)
    assert kinds == ["added", "deleted"]


def test_moved_line_classified():
    before = [_line(0, 0, 100, 0)]
    after = [_line(0, 5, 100, 5)]  # 全体を 5mm 平行移動
    result = match_entities(before, after, PARAMS, UNIT_MM)
    assert len(result.changes) == 1
    assert result.changes[0].change == "moved"


def test_stretched_line_is_geometry_change():
    before = [_line(0, 0, 100, 0)]
    after = [_line(0, 0, 130, 0)]  # 端点の片方だけ移動 = 形状変更
    result = match_entities(before, after, PARAMS, UNIT_MM)
    assert len(result.changes) == 1
    assert result.changes[0].change == "modified_geometry"


def test_text_change_classified():
    before = [_text(10, 10, "1200")]
    after = [_text(10, 10, "1250")]
    result = match_entities(before, after, PARAMS, UNIT_MM)
    assert len(result.changes) == 1
    change = result.changes[0]
    assert change.change == "modified_text"
    assert change.before.props["normalized_text"] == "1200"
    assert change.after.props["normalized_text"] == "1250"


def test_layer_only_change():
    before = [_line(0, 0, 100, 0, layer="WALL")]
    after = [_line(0, 0, 100, 0, layer="PART")]
    result = match_entities(before, after, PARAMS, UNIT_MM)
    assert [c.change for c in result.changes] == ["modified_layer"]


def test_attribute_only_change_and_ignore_flag():
    before = [_line(0, 0, 100, 0, color=256)]
    after = [_line(0, 0, 100, 0, color=1)]
    result = match_entities(before, after, PARAMS, UNIT_MM)
    assert [c.change for c in result.changes] == ["modified_attribute"]

    params = DiffParams(ignore_attributes=True)
    result = match_entities(before, after, params, UNIT_MM)
    assert result.changes == []


def test_symmetry_added_deleted_swap():
    """before/after を入れ替えると added と deleted が入れ替わる（設計書 §12.1）."""
    a = [_line(0, 0, 100, 0)]
    b = [_line(0, 0, 100, 0), _line(0, 50, 100, 50)]
    fwd = match_entities(a, b, PARAMS, UNIT_MM)
    rev = match_entities(b, a, PARAMS, UNIT_MM)
    assert [c.change for c in fwd.changes] == ["added"]
    assert [c.change for c in rev.changes] == ["deleted"]


def test_far_entity_not_matched():
    """探索半径 (50mm) を超える移動はマッチせず added + deleted になる."""
    before = [_line(0, 0, 10, 0)]
    after = [_line(500, 500, 510, 500)]
    result = match_entities(before, after, PARAMS, UNIT_MM)
    assert sorted(c.change for c in result.changes) == ["added", "deleted"]
