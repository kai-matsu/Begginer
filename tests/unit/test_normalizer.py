"""正規化ルールのテスト（設計書 §6.5, §12.1）."""

import ezdxf
import pytest

from dxfdiff.entities.normalizer import normalize_entity


@pytest.fixture
def msp():
    doc = ezdxf.new("R2018", setup=True)
    return doc.modelspace()


def test_line_endpoint_order_normalized(msp):
    """端点の並び順が違うだけの LINE は同一ハッシュになる."""
    l1 = msp.add_line((10, 10), (0, 0))
    l2 = msp.add_line((0, 0), (10, 10))
    n1, n2 = normalize_entity(l1), normalize_entity(l2)
    assert n1.props["start"] == [0.0, 0.0]
    assert n1.key_hash() == n2.key_hash()


def test_arc_angle_normalized(msp):
    arc = msp.add_arc((0, 0), 5, start_angle=-90, end_angle=450)
    n = normalize_entity(arc)
    assert n.props["start_angle"] == 270.0
    assert n.props["end_angle"] == 90.0


def test_closed_polyline_start_vertex_normalized(msp):
    """閉ポリラインは開始頂点によらず同一ハッシュになる."""
    pts = [(0, 0), (10, 0), (10, 10), (0, 10)]
    p1 = msp.add_lwpolyline(pts, close=True)
    p2 = msp.add_lwpolyline(pts[2:] + pts[:2], close=True)
    assert normalize_entity(p1).key_hash() == normalize_entity(p2).key_hash()


def test_mtext_format_codes_stripped(msp):
    """MTEXT のインライン書式コードは normalized_text に含めない."""
    m1 = msp.add_mtext("NOTE:\\PCHECK ALL", dxfattribs={"char_height": 5})
    m2 = msp.add_mtext("{\\C1;NOTE:}\\PCHECK ALL", dxfattribs={"char_height": 5})
    n1, n2 = normalize_entity(m1), normalize_entity(m2)
    assert n1.props["normalized_text"] == "NOTE:\nCHECK ALL"
    assert n1.props["normalized_text"] == n2.props["normalized_text"]
    assert n1.key_hash() == n2.key_hash()


def test_handle_not_part_of_identity(msp):
    """ハンドルが違っても内容が同じなら同一ハッシュ（設計書 §6.5）."""
    l1 = msp.add_line((0, 0), (1, 1))
    l2 = msp.add_line((0, 0), (1, 1))
    n1, n2 = normalize_entity(l1), normalize_entity(l2)
    assert n1.source_handle != n2.source_handle
    assert n1.key_hash() == n2.key_hash()


def test_unsupported_entity_returns_none(msp):
    spline = msp.add_spline([(0, 0), (5, 5), (10, 0)])
    assert normalize_entity(spline) is None
