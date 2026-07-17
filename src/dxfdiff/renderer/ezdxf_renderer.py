"""EzdxfRenderer — ezdxf による CadRenderer 実装（設計書 §6.2）.

PoC 用レンダラー。差分計算の前提となる描画方針:
- 全エンティティを黒・背景白のモノクロで描画（色差は構造差分で検出する）
- 線幅は既定で固定（アンチエイリアス・線幅差の誤検出を抑える）
- 変更前後で同一のビューウィンドウ・スケールを外部（パイプライン）から与える
"""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np

import ezdxf
from ezdxf import bbox as ezbbox
from ezdxf import recover

from dxfdiff.config import INSUNITS_NAMES, RenderProfile, insunits_to_mm
from dxfdiff.entities.model import BBox, NormalizedEntity
from dxfdiff.entities.normalizer import SUPPORTED_DXFTYPES, normalize_entity
from dxfdiff.renderer.base import (
    CadRenderer,
    DependencyReport,
    Finding,
    InspectionReport,
    LayoutInfo,
    RenderResult,
)

# 構造差分対象外だが ezdxf が描画できる種別（視覚差分にのみ反映される）
RENDER_ONLY_DXFTYPES = {
    "SPLINE", "ELLIPSE", "HATCH", "SOLID", "TRACE", "LEADER", "MLEADER",
    "POINT", "3DFACE", "REGION", "WIPEOUT", "XLINE", "RAY",
}


class DxfReadError(Exception):
    """DXF が読み込めない（設計書 §11.1 DXF_UNREADABLE）."""


class EzdxfRenderer(CadRenderer):
    def __init__(self) -> None:
        self._cache: dict[Path, "ezdxf.document.Drawing"] = {}

    # ------------------------------------------------------------------
    # 読み込み
    # ------------------------------------------------------------------
    def _load(self, file: Path):
        file = Path(file)
        if file in self._cache:
            return self._cache[file]
        try:
            doc = ezdxf.readfile(file)
        except IOError as e:
            raise DxfReadError(f"ファイルを開けません: {file}: {e}") from e
        except ezdxf.DXFStructureError:
            try:
                doc, auditor = recover.readfile(file)
            except Exception as e:  # noqa: BLE001
                raise DxfReadError(f"DXF として読み込めません（破損の可能性）: {file}") from e
        self._cache[file] = doc
        return doc

    def _layout(self, doc, layout: str):
        if layout in ("Model", "model", "Modelspace"):
            return doc.modelspace()
        if layout in doc.layouts:
            return doc.layouts.get(layout)
        raise KeyError(layout)

    # ------------------------------------------------------------------
    # inspect（設計書 §6.1）
    # ------------------------------------------------------------------
    def inspect(self, file: Path) -> InspectionReport:
        doc = self._load(file)
        rep = InspectionReport(path=Path(file))
        rep.dxf_version = doc.dxfversion

        # I-2 図面単位
        rep.insunits = int(doc.header.get("$INSUNITS", 0))
        rep.unit_mm, rep.units_explicit = insunits_to_mm(rep.insunits)
        rep.units_name = INSUNITS_NAMES.get(rep.insunits, f"code={rep.insunits}")
        if not rep.units_explicit:
            rep.findings.append(Finding(
                "WARN", "UNITS_MISSING",
                f"$INSUNITS が未設定または未対応 (code={rep.insunits})。mm と仮定します。"))

        # I-3 レイアウト一覧
        rep.layouts = [LayoutInfo(name=name, is_model_space=(name == "Model"))
                       for name in doc.layouts.names()]

        # I-5 レイヤー状態
        for layer in doc.layers:
            rep.layers[layer.dxf.name] = {
                "off": layer.is_off(),
                "frozen": layer.is_frozen(),
                "plot": bool(layer.dxf.get("plot", 1)),
            }
        hidden = [n for n, st in rep.layers.items() if st["off"] or st["frozen"]]
        if hidden:
            rep.findings.append(Finding(
                "INFO", "LAYERS_HIDDEN",
                f"非表示/フリーズレイヤーは描画から除外します: {', '.join(sorted(hidden))}"))

        # I-6 使用フォント
        rep.fonts = sorted({str(style.dxf.get("font", "")) or "(default)"
                            for style in doc.styles})

        # I-4 図面範囲（実エンティティから再計算。$EXTMIN/$EXTMAX は信用しない）
        msp = doc.modelspace()
        cache = ezbbox.Cache()
        extents = ezbbox.extents(msp, fast=True, cache=cache)
        if extents.has_data:
            rep.extents = (float(extents.extmin.x), float(extents.extmin.y),
                           float(extents.extmax.x), float(extents.extmax.y))
        else:
            rep.findings.append(Finding(
                "ERROR", "EXTENTS_INVALID", "図面範囲が計算できません（空図面の可能性）。"))

        # I-10〜I-12 エンティティ棚卸し
        for e in msp:
            dxftype = e.dxftype()
            rep.entity_counts[dxftype] = rep.entity_counts.get(dxftype, 0) + 1
            if dxftype not in SUPPORTED_DXFTYPES:
                rep.unsupported[dxftype] = rep.unsupported.get(dxftype, 0) + 1
            if dxftype == "ACAD_PROXY_ENTITY":
                pass  # 下の PROXY_ENTITY 警告で集計
            # I-11 3D 要素の簡易検出
            z = getattr(getattr(e.dxf, "start", None), "z", None) \
                or getattr(getattr(e.dxf, "center", None), "z", None) \
                or getattr(getattr(e.dxf, "insert", None), "z", None)
            if z and abs(float(z)) > 1e-9:
                rep.findings.append(Finding(
                    "WARN", "ENTITY_3D",
                    f"Z 座標が非ゼロのエンティティ ({dxftype} handle={e.dxf.handle})。"
                    "XY 平面へ投影します。"))

        if rep.unsupported:
            render_only = {k: v for k, v in rep.unsupported.items()
                           if k in RENDER_ONLY_DXFTYPES}
            skipped = {k: v for k, v in rep.unsupported.items()
                       if k not in RENDER_ONLY_DXFTYPES}
            if render_only:
                rep.findings.append(Finding(
                    "WARN", "ENTITY_UNSUPPORTED",
                    "構造差分の対象外です（視覚差分にのみ反映）: "
                    + ", ".join(f"{k}x{v}" for k, v in sorted(render_only.items()))))
            if skipped:
                rep.findings.append(Finding(
                    "WARN", "ENTITY_UNSUPPORTED",
                    "未対応のため比較から除外します: "
                    + ", ".join(f"{k}x{v}" for k, v in sorted(skipped.items()))))
        if rep.entity_counts.get("ACAD_PROXY_ENTITY"):
            rep.findings.append(Finding(
                "WARN", "PROXY_ENTITY", "プロキシオブジェクトは描画・比較から除外します。"))

        # I-9 外部参照・画像
        dep = self.resolve_dependencies(file)
        rep.findings.extend(dep.findings)
        return rep

    # ------------------------------------------------------------------
    def list_layouts(self, file: Path) -> list[LayoutInfo]:
        doc = self._load(file)
        return [LayoutInfo(name=name, is_model_space=(name == "Model"))
                for name in doc.layouts.names()]

    # ------------------------------------------------------------------
    # render（設計書 §6.2）
    # ------------------------------------------------------------------
    def render(
        self,
        file: Path,
        layout: str,
        profile: RenderProfile,
        window: BBox | None = None,
        scale_px_per_unit: float | None = None,
    ) -> RenderResult:
        import matplotlib

        matplotlib.use("Agg")
        from matplotlib.figure import Figure

        from ezdxf.addons.drawing import Frontend, RenderContext
        from ezdxf.addons.drawing.config import (
            BackgroundPolicy,
            ColorPolicy,
            Configuration,
            LineweightPolicy,
        )
        from ezdxf.addons.drawing.matplotlib import MatplotlibBackend

        doc = self._load(file)
        layout_obj = self._layout(doc, layout)
        findings: list[Finding] = []

        insunits = int(doc.header.get("$INSUNITS", 0))
        unit_mm, _ = insunits_to_mm(insunits)

        if window is None:
            extents = ezbbox.extents(layout_obj, fast=True)
            if not extents.has_data:
                raise ValueError("図面範囲が計算できません（EXTENTS_INVALID）")
            window = _expand_window(
                (float(extents.extmin.x), float(extents.extmin.y),
                 float(extents.extmax.x), float(extents.extmax.y)))

        xmin, ymin, xmax, ymax = window
        width_u, height_u = xmax - xmin, ymax - ymin

        # スケール s [px/図面単位] = dpi/25.4 [px/mm] × unit_mm [mm/図面単位]
        s = scale_px_per_unit if scale_px_per_unit is not None \
            else profile.dpi / 25.4 * unit_mm
        long_px = max(width_u, height_u) * s
        if long_px > profile.max_pixels:
            factor = profile.max_pixels / long_px
            s *= factor
            findings.append(Finding(
                "WARN", "IMAGE_DOWNSCALED",
                f"画像長辺が max_pixels={profile.max_pixels} を超えるため縮小しました "
                f"(実効 DPI ≈ {profile.dpi * factor:.0f})。"))
        effective_dpi = s * 25.4 / unit_mm

        w_px = max(2, int(round(width_u * s)))
        h_px = max(2, int(round(height_u * s)))

        # モノクロ黒・背景白・固定線幅（設計書 §6.2 の描画方針）
        config = Configuration(
            color_policy=ColorPolicy.BLACK,
            background_policy=BackgroundPolicy.WHITE,
            lineweight_policy=LineweightPolicy.ABSOLUTE,
            min_lineweight=profile.fixed_lineweight_mm * 300 / 25.4,  # 1/300 inch 単位
            lineweight_scaling=0.0 if profile.lineweight_policy == "fixed" else 1.0,
        )

        render_dpi = 100.0  # figsize 換算基準（出力画素数は w_px/h_px で確定）
        fig = Figure(figsize=(w_px / render_dpi, h_px / render_dpi), dpi=render_dpi)
        ax = fig.add_axes([0, 0, 1, 1])
        ax.set_axis_off()
        ctx = RenderContext(doc)
        backend = MatplotlibBackend(ax, adjust_figure=False)
        Frontend(ctx, backend, config=config).draw_layout(layout_obj, finalize=True)
        # 共通ビューウィンドウを強制（finalize が図面範囲に合わせた limits を上書きする）
        ax.set_xlim(xmin, xmax)
        ax.set_ylim(ymin, ymax)
        ax.set_aspect("auto")  # figsize が window と同比率なので auto で正確に一致する

        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=render_dpi, facecolor="white")
        buf.seek(0)

        from PIL import Image

        img = np.asarray(Image.open(buf).convert("L"), dtype=np.uint8)
        assert img.shape == (h_px, w_px), f"render size mismatch: {img.shape} != {(h_px, w_px)}"

        wcs_to_px = np.array([
            [s, 0.0, -s * xmin],
            [0.0, -s, s * ymax],   # 画像は上が +Y（行 0 = ymax）
            [0.0, 0.0, 1.0],
        ])
        return RenderResult(
            image=img,
            wcs_to_px=wcs_to_px,
            px_to_wcs=np.linalg.inv(wcs_to_px),
            profile=profile,
            window_wcs=window,
            effective_dpi=effective_dpi,
            findings=findings,
        )

    # ------------------------------------------------------------------
    # extract_entities（設計書 §6.5）
    # ------------------------------------------------------------------
    def extract_entities(self, file: Path, layout: str) -> list[NormalizedEntity]:
        doc = self._load(file)
        layout_obj = self._layout(doc, layout)
        result: list[NormalizedEntity] = []
        for e in layout_obj:
            ne = normalize_entity(e)
            if ne is not None:
                result.append(ne)
        return result

    # ------------------------------------------------------------------
    def resolve_dependencies(self, file: Path) -> DependencyReport:
        doc = self._load(file)
        rep = DependencyReport()
        rep.fonts_used = sorted({str(style.dxf.get("font", "")) or "(default)"
                                 for style in doc.styles})
        # XREF / 画像 / アンダーレイの検出（PoC は警告のみ。収集・解決は MVP: TODO）
        for block in doc.blocks:
            if block.block_record.is_xref:
                rep.xrefs.append(block.name)
        if "ACAD_IMAGE_DICT" in doc.rootdict or any(
                e.dxftype() == "IMAGE" for e in doc.modelspace()):
            rep.images.append("(IMAGE entities present)")
        if rep.xrefs:
            rep.findings.append(Finding(
                "WARN", "XREF_UNSUPPORTED",
                f"外部参照は PoC 未対応です（描画・比較から除外）: {', '.join(rep.xrefs)}"))
        if rep.images:
            rep.findings.append(Finding(
                "WARN", "XREF_UNSUPPORTED", "ラスター画像は PoC 未対応です（描画・比較から除外）。"))
        # フォント欠落検出は matplotlib の代替に委ねる（両ファイル同一設定のため
        # 相対差分には影響しない）。個別の欠落検出は MVP: TODO
        return rep

    # ------------------------------------------------------------------
    def block_definition_hashes(self, file: Path) -> dict[str, str]:
        """ブロック名 → 定義内エンティティ列の正規化ハッシュ（設計書 §6.6）."""
        import hashlib

        doc = self._load(file)
        result: dict[str, str] = {}
        for block in doc.blocks:
            name = block.name
            if name.startswith("*"):  # レイアウト・匿名ブロックは除外
                continue
            hashes = sorted(
                ne.key_hash() for ne in (normalize_entity(e) for e in block)
                if ne is not None
            )
            result[name] = hashlib.sha1("|".join(hashes).encode()).hexdigest()
        return result


def _expand_window(bbox: BBox, margin_ratio: float = 0.02) -> BBox:
    """描画範囲に長辺 margin_ratio のマージンを四周に付加する（設計書 §6.2）."""
    xmin, ymin, xmax, ymax = bbox
    margin = max(xmax - xmin, ymax - ymin) * margin_ratio
    margin = margin if margin > 0 else 1.0
    return (xmin - margin, ymin - margin, xmax + margin, ymax + margin)


def common_window(bbox_a: BBox, bbox_b: BBox, margin_ratio: float = 0.02) -> BBox:
    """変更前後の共通ビューウィンドウ = 両範囲の外接矩形＋マージン（設計書 §6.2）."""
    union = (min(bbox_a[0], bbox_b[0]), min(bbox_a[1], bbox_b[1]),
             max(bbox_a[2], bbox_b[2]), max(bbox_a[3], bbox_b[3]))
    return _expand_window(union, margin_ratio)
