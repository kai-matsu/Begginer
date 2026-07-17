"""静的 HTML レポートの生成（設計書 §10）.

依存 CDN なしの単一ファイル HTML。画像は Base64 でインライン埋め込みする。
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

import cv2
import numpy as np
from jinja2 import Environment, PackageLoader, select_autoescape

from dxfdiff.entities.model import ChangeRegion


def write_html_report(
    path: Path,
    diff_json: dict,
    overlay_img: np.ndarray,
    before_img: np.ndarray,
    after_img: np.ndarray,
    regions: list[ChangeRegion],
) -> None:
    env = Environment(
        loader=PackageLoader("dxfdiff.report", "templates"),
        autoescape=select_autoescape(["html"]),
    )
    template = env.get_template("report.html.j2")

    region_rows = []
    regions_js = []
    for r in regions:
        before_v, after_v, layer = _values(r)
        region_rows.append({
            "id": r.id,
            "kind_label_ja": r.kind_label_ja,
            "layer": layer,
            "before_value": before_v,
            "after_value": after_v,
            "confidence": r.confidence,
        })
        regions_js.append({"id": r.id, "bbox_px": list(r.bbox_px)})

    html = template.render(
        before_path=diff_json["inputs"]["before"]["path"],
        after_path=diff_json["inputs"]["after"]["path"],
        generated_at=diff_json["generated_at"],
        alignment=diff_json["alignment"],
        warnings=diff_json["warnings"],
        regions=region_rows,
        regions_json=json.dumps(regions_js, ensure_ascii=False),
        overlay_b64=_png_b64(overlay_img),
        before_b64=_png_b64(before_img),
        after_b64=_png_b64(after_img),
        img_w=overlay_img.shape[1],
        img_h=overlay_img.shape[0],
        profile_json=json.dumps(diff_json["render_profile"], ensure_ascii=False),
        alignment_json=json.dumps(diff_json["alignment"], ensure_ascii=False),
    )
    path.write_text(html, encoding="utf-8")


def _png_b64(img: np.ndarray) -> str:
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise RuntimeError("PNG エンコードに失敗しました")
    return base64.b64encode(buf.tobytes()).decode("ascii")


def _values(region: ChangeRegion) -> tuple[str, str, str]:
    if not region.entities:
        return "", "", ""
    e = region.entities[0]

    def val(ne) -> str:
        if ne is None:
            return ""
        for key in ("displayed_text", "normalized_text", "block_name", "radius"):
            v = ne.props.get(key)
            if v not in (None, ""):
                return str(v)
        return ""

    return val(e.before), val(e.after), e.layer
