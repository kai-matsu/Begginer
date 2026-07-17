"""DXF エンティティの正規化（設計書 §6.5）.

正規化ルールの要点:
- DXF ハンドル ID は同一性判定に使わない（source_handle として出典参照のみ）
- LINE は端点を辞書順で並べ替え、ARC の角度は [0, 360) に正規化
- 閉ポリラインは最小座標の頂点を先頭に回転して開始点を正規化
- TEXT / MTEXT はインライン書式コードを除去した平文 (normalized_text) で比較
- Z 座標は捨てて XY 平面へ投影する（Inspector が ENTITY_3D を警告済み）
"""

from __future__ import annotations

from typing import Any

from dxfdiff.entities.model import BBox, NormalizedEntity

# PoC の構造差分対象（設計書 §2.1）。それ以外は Inspector が WARN を出し、
# 視覚差分にのみ反映される。
SUPPORTED_DXFTYPES = {
    "LINE", "ARC", "CIRCLE", "LWPOLYLINE", "POLYLINE",
    "TEXT", "MTEXT", "INSERT", "DIMENSION",
}


def normalize_entity(entity: Any) -> NormalizedEntity | None:
    """ezdxf エンティティを NormalizedEntity へ変換する。未対応種別は None."""
    dxftype = entity.dxftype()
    handler = _HANDLERS.get(dxftype)
    if handler is None:
        return None
    try:
        return handler(entity)
    except Exception:
        # 個別エンティティの解析失敗は比較全体を止めない（呼び出し側で WARN 集計）
        return None


def _common_attrs(e: Any) -> dict[str, Any]:
    return {
        "color": int(e.dxf.get("color", 256)),
        "lineweight": int(e.dxf.get("lineweight", -1)),
        "linetype": str(e.dxf.get("linetype", "ByLayer")),
    }


def _bbox_of_points(points: list[tuple[float, float]], pad: float = 0.0) -> BBox:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)


def normalize_text_string(text: str) -> str:
    """文字列の正規化: 改行を \\n に統一し、前後空白を除去する."""
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def _norm_angle(deg: float) -> float:
    return deg % 360.0


def _line(e: Any) -> NormalizedEntity:
    p1 = (float(e.dxf.start.x), float(e.dxf.start.y))
    p2 = (float(e.dxf.end.x), float(e.dxf.end.y))
    start, end = sorted([p1, p2])  # 端点の座標順序を正規化（設計書 §6.5）
    return NormalizedEntity(
        kind="LINE", layer=e.dxf.layer, source_handle=e.dxf.handle,
        bbox_wcs=_bbox_of_points([start, end]),
        props={"start": list(start), "end": list(end)},
        attrs=_common_attrs(e),
    )


def _arc(e: Any) -> NormalizedEntity:
    c = (float(e.dxf.center.x), float(e.dxf.center.y))
    r = float(e.dxf.radius)
    return NormalizedEntity(
        kind="ARC", layer=e.dxf.layer, source_handle=e.dxf.handle,
        bbox_wcs=(c[0] - r, c[1] - r, c[0] + r, c[1] + r),
        props={
            "center": list(c), "radius": r,
            "start_angle": _norm_angle(float(e.dxf.start_angle)),
            "end_angle": _norm_angle(float(e.dxf.end_angle)),
        },
        attrs=_common_attrs(e),
    )


def _circle(e: Any) -> NormalizedEntity:
    c = (float(e.dxf.center.x), float(e.dxf.center.y))
    r = float(e.dxf.radius)
    return NormalizedEntity(
        kind="CIRCLE", layer=e.dxf.layer, source_handle=e.dxf.handle,
        bbox_wcs=(c[0] - r, c[1] - r, c[0] + r, c[1] + r),
        props={"center": list(c), "radius": r},
        attrs=_common_attrs(e),
    )


def _normalize_ring(points: list[list[float]]) -> list[list[float]]:
    """閉ポリラインの開始頂点を最小座標の頂点に正規化する."""
    if len(points) < 2:
        return points
    start = min(range(len(points)), key=lambda i: (points[i][0], points[i][1]))
    return points[start:] + points[:start]


def _lwpolyline(e: Any) -> NormalizedEntity:
    # 頂点は (x, y, bulge)。バルジ（円弧成分）は頂点属性として保持する
    pts = [[float(x), float(y), float(b)] for x, y, _sw, _ew, b in e.get_points()]
    closed = bool(e.closed)
    if closed:
        pts = _normalize_ring(pts)
    return NormalizedEntity(
        kind="POLYLINE", layer=e.dxf.layer, source_handle=e.dxf.handle,
        bbox_wcs=_bbox_of_points([(p[0], p[1]) for p in pts]),
        props={"points": pts, "closed": closed},
        attrs=_common_attrs(e),
    )


def _polyline(e: Any) -> NormalizedEntity:
    # 2D POLYLINE のみ対象。Z は捨てる
    pts = [[float(v.dxf.location.x), float(v.dxf.location.y),
            float(v.dxf.get("bulge", 0.0))] for v in e.vertices]
    closed = bool(e.is_closed)
    if closed:
        pts = _normalize_ring(pts)
    return NormalizedEntity(
        kind="POLYLINE", layer=e.dxf.layer, source_handle=e.dxf.handle,
        bbox_wcs=_bbox_of_points([(p[0], p[1]) for p in pts]),
        props={"points": pts, "closed": closed},
        attrs=_common_attrs(e),
    )


def _text(e: Any) -> NormalizedEntity:
    pos = (float(e.dxf.insert.x), float(e.dxf.insert.y))
    height = float(e.dxf.height)
    text = normalize_text_string(e.plain_text())  # %%c 等の制御コードを展開
    # bbox は文字高さと文字数からの概算（描画ベースの正確な bbox は MVP: TODO）
    width = height * 0.8 * max(1, len(text))
    return NormalizedEntity(
        kind="TEXT", layer=e.dxf.layer, source_handle=e.dxf.handle,
        bbox_wcs=(pos[0], pos[1], pos[0] + width, pos[1] + height),
        props={
            "position": list(pos),
            "rotation": _norm_angle(float(e.dxf.get("rotation", 0.0))),
            "height": height,
            "style": str(e.dxf.get("style", "Standard")),
            "normalized_text": text,
        },
        attrs=_common_attrs(e),
    )


def _mtext(e: Any) -> NormalizedEntity:
    pos = (float(e.dxf.insert.x), float(e.dxf.insert.y))
    height = float(e.dxf.char_height)
    # インライン書式コード（\P, {\f...;} 等）を除去した平文で比較（設計書 §6.5）
    text = normalize_text_string(e.plain_text(split=False))
    lines = text.split("\n") or [""]
    width = height * 0.8 * max(1, max(len(ln) for ln in lines))
    h_total = height * 1.2 * max(1, len(lines))
    return NormalizedEntity(
        kind="MTEXT", layer=e.dxf.layer, source_handle=e.dxf.handle,
        bbox_wcs=(pos[0], pos[1] - h_total, pos[0] + width, pos[1]),
        props={
            "position": list(pos),
            "rotation": _norm_angle(float(e.dxf.get("rotation", 0.0))),
            "height": height,
            "style": str(e.dxf.get("style", "Standard")),
            "normalized_text": text,
        },
        attrs=_common_attrs(e),
    )


def _insert(e: Any) -> NormalizedEntity:
    pos = (float(e.dxf.insert.x), float(e.dxf.insert.y))
    # PoC では展開せず INSERT 単位で比較する（仮想展開は MVP）
    attribs = {a.dxf.tag: normalize_text_string(a.dxf.text) for a in e.attribs}
    # bbox はブロック定義の範囲が未解決のため挿入点近傍の概算（正確化は MVP: TODO）
    pad = 10.0 * max(abs(float(e.dxf.get("xscale", 1.0))), 1.0)
    return NormalizedEntity(
        kind="INSERT", layer=e.dxf.layer, source_handle=e.dxf.handle,
        bbox_wcs=(pos[0] - pad, pos[1] - pad, pos[0] + pad, pos[1] + pad),
        props={
            "block_name": str(e.dxf.name),
            "insertion_point": list(pos),
            "rotation": _norm_angle(float(e.dxf.get("rotation", 0.0))),
            "scale": [float(e.dxf.get("xscale", 1.0)), float(e.dxf.get("yscale", 1.0))],
            "attributes": attribs,
        },
        attrs=_common_attrs(e),
    )


def _dimension(e: Any) -> NormalizedEntity:
    defpoints = []
    for attr in ("defpoint", "defpoint2", "defpoint3", "defpoint4", "defpoint5"):
        if e.dxf.hasattr(attr):
            p = e.dxf.get(attr)
            defpoints.append([float(p.x), float(p.y)])
    try:
        measurement = e.get_measurement()
        measured_value = float(measurement)
    except (TypeError, Exception):
        measured_value = None  # 角度寸法等で Vec3 が返る場合は PoC では未対応: TODO
    raw_text = str(e.dxf.get("text", ""))
    # "<>"・空文字は実測値表示。上書き文字列のみ displayed_text として保持
    if raw_text in ("", "<>") and measured_value is not None:
        displayed = _format_measurement(measured_value)
    else:
        displayed = normalize_text_string(raw_text)
    return NormalizedEntity(
        kind="DIMENSION", layer=e.dxf.layer, source_handle=e.dxf.handle,
        bbox_wcs=_bbox_of_points([(p[0], p[1]) for p in defpoints], pad=5.0)
        if defpoints else (0.0, 0.0, 0.0, 0.0),
        props={
            "dimtype": int(e.dimtype),
            "defpoints": defpoints,
            "measured_value": measured_value,
            "displayed_text": displayed,
        },
        attrs=_common_attrs(e),
    )


def _format_measurement(value: float) -> str:
    """実測値の表示文字列化（PoC は小数点以下の 0 を落とすだけの簡易実装）."""
    return f"{value:.4f}".rstrip("0").rstrip(".")


_HANDLERS = {
    "LINE": _line,
    "ARC": _arc,
    "CIRCLE": _circle,
    "LWPOLYLINE": _lwpolyline,
    "POLYLINE": _polyline,
    "TEXT": _text,
    "MTEXT": _mtext,
    "INSERT": _insert,
    "DIMENSION": _dimension,
}


# ---------------------------------------------------------------------------
# 位置合わせ変換の適用（設計書 §6.3: auto モードでは after のエンティティ座標にも
# 推定変換を適用してから構造差分を取る）
# ---------------------------------------------------------------------------

def apply_wcs_transform(ne: NormalizedEntity, m: "list[list[float]]") -> NormalizedEntity:
    """3x3 相似変換行列（WCS）を座標プロパティへ適用した複製を返す."""
    import numpy as np

    mat = np.asarray(m, dtype=float)
    scale = float(np.hypot(mat[0, 0], mat[1, 0]))  # 相似変換前提

    def tp(p: list[float]) -> list[float]:
        v = mat @ np.array([p[0], p[1], 1.0])
        return [float(v[0]), float(v[1])] + list(p[2:])  # bulge 等の付随値は保持

    props = dict(ne.props)
    for key in ("start", "end", "center", "position", "insertion_point"):
        if key in props:
            props[key] = tp(props[key])
    for key in ("points", "defpoints"):
        if key in props:
            props[key] = [tp(p) for p in props[key]]
    if "radius" in props:
        props["radius"] = float(props["radius"]) * scale

    corners = [(ne.bbox_wcs[0], ne.bbox_wcs[1]), (ne.bbox_wcs[2], ne.bbox_wcs[3]),
               (ne.bbox_wcs[0], ne.bbox_wcs[3]), (ne.bbox_wcs[2], ne.bbox_wcs[1])]
    tcorners = [tp(list(c)) for c in corners]
    bbox = (min(c[0] for c in tcorners), min(c[1] for c in tcorners),
            max(c[0] for c in tcorners), max(c[1] for c in tcorners))

    return NormalizedEntity(kind=ne.kind, layer=ne.layer, source_handle=ne.source_handle,
                            bbox_wcs=bbox, props=props, attrs=dict(ne.attrs))
