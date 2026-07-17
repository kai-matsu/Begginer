#!/usr/bin/env python3
"""正解ラベル付きテストセット生成スクリプト（設計書 §12.2）.

使い方:
    python tools/gen_testset.py --out testdata/

各ケースは以下の 3 点セットで生成される:
    <case_name>/before.dxf
    <case_name>/after.dxf
    <case_name>/expected.json   # 正解ラベル

ベース図面は A3 相当 (420x297mm) の 2D 図面で、LINE / ARC / CIRCLE /
LWPOLYLINE / TEXT / MTEXT / BLOCK+INSERT / 線形 DIMENSION を含む。
dxfdiff 本体には依存しない（ezdxf のみ）。
"""

from __future__ import annotations

import argparse
import json
import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import ezdxf
from ezdxf.document import Drawing

# ---------------------------------------------------------------------------
# ベース図面の座標定義（expected.json の bbox 計算にも使う）
# ---------------------------------------------------------------------------
FRAME = (0.0, 0.0, 420.0, 297.0)
WALLS = [  # 部屋の外形 4 辺
    ((60.0, 60.0), (360.0, 60.0)),    # L1 下辺
    ((60.0, 60.0), (60.0, 240.0)),    # L2 左辺
    ((60.0, 240.0), (360.0, 240.0)),  # L3 上辺
    ((360.0, 60.0), (360.0, 240.0)),  # L4 右辺
]
C1 = ((150.0, 150.0), 20.0)           # PART の円
A1 = ((260.0, 150.0), 25.0, 0.0, 180.0)  # 円弧
P1 = [(200.0, 80.0), (240.0, 80.0), (240.0, 110.0), (200.0, 110.0)]  # 閉ポリライン
T1 = ("PLAN VIEW", (170.0, 260.0), 7.0)   # 表題文字
T2 = ("1200", (320.0, 45.0), 5.0)         # 変更対象の注記文字
M1 = ("NOTE:\\PCHECK ALL", (300.0, 275.0), 5.0)  # MTEXT (\P = 改行)
VALVE_INSERTS = [(100.0, 220.0), (130.0, 220.0)]
DIM_P1, DIM_P2, DIM_BASE = (60.0, 30.0), (180.0, 30.0), (120.0, 42.0)
DIM_TEXT = "120"  # 明示上書き（縮尺ケースでも表示値が変わらないようにする）

Point = tuple[float, float]
Tf = Callable[[Point], Point]


def make_base(tf: Tf | None = None, rot_deg: float = 0.0, scale: float = 1.0,
              order: str = "normal", seed: int = 0) -> Drawing:
    """ベース図面を生成する。tf で全座標に変換を適用できる（位置合わせケース用）."""
    tf = tf or (lambda p: p)
    doc = ezdxf.new("R2018", setup=True)
    doc.header["$INSUNITS"] = 4  # mm
    for name, color in [("FRAME", 8), ("WALL", 7), ("PART", 4),
                        ("ANNO", 3), ("DIM", 1)]:
        doc.layers.add(name, color=color)

    # ブロック定義（VALVE: 円 + 十字線）
    valve = doc.blocks.new("VALVE")
    valve.add_circle((0, 0), 5.0)
    valve.add_line((-7, 0), (7, 0))
    valve.add_line((0, -7), (0, 7))

    msp = doc.modelspace()
    adders: list[Callable[[], None]] = []

    fx0, fy0, fx1, fy1 = FRAME
    frame_pts = [tf(p) for p in [(fx0, fy0), (fx1, fy0), (fx1, fy1), (fx0, fy1)]]
    adders.append(lambda: msp.add_lwpolyline(
        frame_pts, close=True, dxfattribs={"layer": "FRAME"}))

    for start, end in WALLS:
        s, e = tf(start), tf(end)
        adders.append(lambda s=s, e=e: msp.add_line(
            s, e, dxfattribs={"layer": "WALL"}))

    c, r = C1
    adders.append(lambda: msp.add_circle(tf(c), r * scale,
                                         dxfattribs={"layer": "PART"}))
    ac, ar, a0, a1 = A1
    adders.append(lambda: msp.add_arc(tf(ac), ar * scale, a0 + rot_deg,
                                      a1 + rot_deg, dxfattribs={"layer": "PART"}))
    poly_pts = [tf(p) for p in P1]
    adders.append(lambda: msp.add_lwpolyline(
        poly_pts, close=True, dxfattribs={"layer": "PART"}))

    for text, pos, height in (T1, T2):
        adders.append(lambda text=text, pos=pos, height=height: msp.add_text(
            text, dxfattribs={"layer": "ANNO", "height": height * scale,
                              "rotation": rot_deg}).set_placement(tf(pos)))

    mtext, mpos, mheight = M1
    adders.append(lambda: msp.add_mtext(
        mtext, dxfattribs={"layer": "ANNO", "char_height": mheight * scale,
                           "rotation": rot_deg}).set_location(tf(mpos)))

    for ins in VALVE_INSERTS:
        adders.append(lambda ins=ins: msp.add_blockref(
            "VALVE", tf(ins), dxfattribs={"layer": "PART", "rotation": rot_deg,
                                          "xscale": scale, "yscale": scale}))

    adders.append(lambda: msp.add_linear_dim(
        base=tf(DIM_BASE), p1=tf(DIM_P1), p2=tf(DIM_P2), angle=rot_deg,
        text=DIM_TEXT, dimstyle="EZDXF",
        dxfattribs={"layer": "DIM"}).render())

    if order == "shuffled":  # 再保存相当（ハンドル・順序が変わる）
        random.Random(seed).shuffle(adders)
    for add in adders:
        add()
    return doc


# ---------------------------------------------------------------------------
# 座標変換ヘルパー（位置合わせ・ノイズ耐性ケース用）
# ---------------------------------------------------------------------------
def translate_tf(dx: float, dy: float) -> Tf:
    return lambda p: (p[0] + dx, p[1] + dy)


def rotate_tf(cx: float, cy: float, deg: float) -> Tf:
    rad = math.radians(deg)
    cos_a, sin_a = math.cos(rad), math.sin(rad)

    def tf(p: Point) -> Point:
        x, y = p[0] - cx, p[1] - cy
        return (cx + x * cos_a - y * sin_a, cy + x * sin_a + y * cos_a)
    return tf


def scale_tf(cx: float, cy: float, s: float) -> Tf:
    return lambda p: (cx + (p[0] - cx) * s, cy + (p[1] - cy) * s)


def jitter_tf(mag: float, seed: int = 42) -> Tf:
    rng = random.Random(seed)
    return lambda p: (p[0] + rng.uniform(-mag, mag), p[1] + rng.uniform(-mag, mag))


# ---------------------------------------------------------------------------
# ケース定義
# ---------------------------------------------------------------------------
@dataclass
class Case:
    """1 テストケース。mutate は after 側 doc への変更操作."""

    name: str
    mutate: Callable[[Drawing], None] | None = None
    build_after: Callable[[], Drawing] | None = None  # mutate の代わりに全体を再構築
    mode: str = "strict"
    expected_regions: list[dict] = field(default_factory=list)
    # None = チェックしない / [] = 「構造のみ差分が無い」ことを検証する
    expected_structural_only: list[str] | None = field(default_factory=list)


def _find_line(msp, start: Point, end: Point):
    for e in msp.query("LINE"):
        s, t = e.dxf.start, e.dxf.end
        if (abs(s.x - start[0]) < 1e-6 and abs(s.y - start[1]) < 1e-6
                and abs(t.x - end[0]) < 1e-6 and abs(t.y - end[1]) < 1e-6):
            return e
    raise LookupError(f"line not found: {start}-{end}")


def _find_text(msp, value: str):
    for e in msp.query("TEXT"):
        if e.dxf.text == value:
            return e
    raise LookupError(f"text not found: {value}")


def _region(kind: str, bbox: tuple[float, float, float, float], **extra) -> dict:
    return {"kind": kind, "bbox_wcs": list(bbox), **extra}


def _text_bbox(text: str, pos: Point, height: float) -> tuple[float, float, float, float]:
    return (pos[0], pos[1], pos[0] + 0.8 * height * max(1, len(text)), pos[1] + height)


def build_cases() -> list[Case]:
    cases: list[Case] = []

    # --- 無変更（設計書 §12.2: 同一 / 再保存相当） ---
    cases.append(Case("identical_01"))
    cases.append(Case("resave_01",
                      build_after=lambda: make_base(order="shuffled", seed=7)))

    # --- 追加 / 削除 ---
    cases.append(Case(
        "add_line_01",
        mutate=lambda doc: doc.modelspace().add_line(
            (220, 180), (320, 200), dxfattribs={"layer": "WALL"}),
        expected_regions=[_region("added", (220, 180, 320, 200))]))
    cases.append(Case(
        "add_circle_01",
        mutate=lambda doc: doc.modelspace().add_circle(
            (330, 100), 15, dxfattribs={"layer": "PART"}),
        expected_regions=[_region("added", (315, 85, 345, 115))]))
    cases.append(Case(
        "add_text_01",
        mutate=lambda doc: doc.modelspace().add_text(
            "REV.A", dxfattribs={"layer": "ANNO", "height": 5}
        ).set_placement((250, 55)),
        expected_regions=[_region("added", _text_bbox("REV.A", (250, 55), 5))]))
    cases.append(Case(
        "add_insert_01",
        mutate=lambda doc: doc.modelspace().add_blockref(
            "VALVE", (200, 220), dxfattribs={"layer": "PART"}),
        expected_regions=[_region("added", (193, 213, 207, 227))]))
    cases.append(Case(
        "del_line_01",
        mutate=lambda doc: doc.modelspace().delete_entity(
            _find_line(doc.modelspace(), *WALLS[3])),
        expected_regions=[_region("deleted", (360, 60, 360, 240))]))
    cases.append(Case(
        "del_text_01",
        mutate=lambda doc: doc.modelspace().delete_entity(
            _find_text(doc.modelspace(), T1[0])),
        expected_regions=[_region("deleted", _text_bbox(*T1))]))

    # --- 移動（0.1 / 5 / 50 mm。設計書 §12.2 検出感度の確認） ---
    cases.append(Case(
        "move_line_0p1mm",
        mutate=lambda doc: _find_line(doc.modelspace(), *WALLS[0])
        .translate(0, 0.1, 0),
        expected_regions=[],  # 許容値 0.2mm 未満のため視覚差分なし
        expected_structural_only=["moved"]))
    cases.append(Case(
        "move_line_5mm",
        mutate=lambda doc: _find_line(doc.modelspace(), *WALLS[0])
        .translate(0, 5, 0),
        expected_regions=[_region("moved", (60, 60, 360, 65))]))
    # 50mm 移動では旧位置と新位置の間隙 (10mm) がクラスタ距離 5mm の膨張で
    # 連結されるため、新旧を包含する 1 領域として検出されるのが正しい粒度
    cases.append(Case(
        "move_circle_50mm",
        mutate=lambda doc: _mutate_circle(doc, dx=50),
        expected_regions=[_region("moved", (130, 130, 220, 170))]))
    # 80mm 移動は探索半径 (50mm) を超えるためマッチせず、削除＋追加として
    # 報告されるのが仕様どおりの動作（設計書 §8.5 search_radius_mm）
    cases.append(Case(
        "move_circle_80mm",
        mutate=lambda doc: _mutate_circle(doc, dx=80),
        expected_regions=[
            _region("deleted", (130, 130, 170, 170)),  # 旧位置
            _region("added", (210, 130, 250, 170)),    # 新位置
        ]))

    # --- 形状変更 ---
    cases.append(Case(
        "geom_radius_01",
        mutate=lambda doc: _mutate_circle(doc, radius=28),
        expected_regions=[_region("modified_geometry", (122, 122, 178, 178))]))
    cases.append(Case(
        "geom_extend_line_01",
        mutate=lambda doc: _extend_line(doc),
        expected_regions=[_region("modified_geometry", (360, 58, 390, 62))]))
    cases.append(Case(
        "geom_poly_vertex_01",
        mutate=lambda doc: _move_poly_vertex(doc),
        expected_regions=[_region("modified_geometry", (198, 78, 252, 122))]))

    # --- 文字変更 ---
    cases.append(Case(
        "text_change_01",
        mutate=lambda doc: _change_text(doc, T2[0], "1250"),
        expected_regions=[_region("modified_text", _text_bbox(*T2),
                                  before_value="1200", after_value="1250")]))
    cases.append(Case(
        "mtext_format_only_01",  # 書式のみの変更 = 差分なしが正解
        mutate=lambda doc: _change_mtext_format(doc)))

    # --- 属性変更（見た目は同じ → structural_only にのみ現れる） ---
    cases.append(Case(
        "attr_color_01",
        mutate=lambda doc: _set_circle_attr(doc, color=1),
        expected_structural_only=["modified_attribute"]))
    cases.append(Case(
        "layer_change_01",
        mutate=lambda doc: _set_line_layer(doc, WALLS[1], "PART"),
        expected_structural_only=["modified_layer"]))

    # --- ブロック定義変更（全 INSERT に波及） ---
    cases.append(Case(
        "blockdef_change_01",
        mutate=lambda doc: doc.blocks.get("VALVE").add_line((-5, -5), (5, 5)),
        expected_regions=[
            _region("block_definition_changed", (95, 215, 105, 225)),
            _region("block_definition_changed", (125, 215, 135, 225)),
        ],
        expected_structural_only=None))  # INSERT 単位の関連付けは境界依存のため領域のみ検証

    # --- 位置合わせ（モード B。図面全体の移動・回転・縮尺は変更なしが正解） ---
    cases.append(Case(
        "align_translate_01", mode="auto",
        build_after=lambda: make_base(tf=translate_tf(15, 10)),
        expected_structural_only=None))  # 補正残差による moved 分類は許容（TODO: 物理長閾値）
    cases.append(Case(
        "align_rotate_01", mode="auto",
        build_after=lambda: make_base(tf=rotate_tf(210, 148, 2.0), rot_deg=2.0),
        expected_structural_only=None))
    cases.append(Case(
        "align_scale_01", mode="auto",
        build_after=lambda: make_base(tf=scale_tf(210, 148, 1.05), scale=1.05),
        expected_structural_only=None))

    # --- ノイズ耐性（0.01mm ジッター = 差分なしが正解） ---
    cases.append(Case(
        "jitter_001mm_01",
        build_after=lambda: make_base(tf=jitter_tf(0.01)),
        expected_structural_only=None))  # 微小 moved の抑制は TODO（設計書 R8）

    # --- 複合（実務想定） ---
    def _mixed(doc: Drawing) -> None:
        msp = doc.modelspace()
        msp.add_line((220, 180), (320, 200), dxfattribs={"layer": "WALL"})
        msp.delete_entity(_find_text(msp, T1[0]))
        _change_text(doc, T2[0], "1250")

    cases.append(Case(
        "mixed_01",
        mutate=_mixed,
        expected_regions=[
            _region("added", (220, 180, 320, 200)),
            _region("deleted", _text_bbox(*T1)),
            _region("modified_text", _text_bbox(*T2),
                    before_value="1200", after_value="1250"),
        ]))
    return cases


# --- mutate ヘルパー ---
def _mutate_circle(doc: Drawing, dx: float = 0.0, radius: float | None = None) -> None:
    for e in doc.modelspace().query("CIRCLE"):
        if abs(e.dxf.center.x - C1[0][0]) < 1e-6 and abs(e.dxf.radius - C1[1]) < 1e-6:
            if dx:
                e.translate(dx, 0, 0)
            if radius is not None:
                e.dxf.radius = radius
            return
    raise LookupError("circle C1 not found")


def _extend_line(doc: Drawing) -> None:
    line = _find_line(doc.modelspace(), *WALLS[0])
    line.dxf.end = (390.0, 60.0)


def _move_poly_vertex(doc: Drawing) -> None:
    for e in doc.modelspace().query("LWPOLYLINE"):
        pts = [(p[0], p[1]) for p in e.get_points()]
        if len(pts) == 4 and abs(pts[0][0] - P1[0][0]) < 1e-6 \
                and abs(pts[0][1] - P1[0][1]) < 1e-6:
            new_pts = list(pts)
            new_pts[2] = (250.0, 120.0)  # (240,110) -> (250,120)
            e.set_points([(x, y) for x, y in new_pts], format="xy")
            return
    raise LookupError("polyline P1 not found")


def _change_text(doc: Drawing, old: str, new: str) -> None:
    _find_text(doc.modelspace(), old).dxf.text = new


def _change_mtext_format(doc: Drawing) -> None:
    for e in doc.modelspace().query("MTEXT"):
        e.text = "{\\C1;NOTE:}\\PCHECK ALL"  # 色コード付与のみ（平文は同一）
        return
    raise LookupError("mtext M1 not found")


def _set_circle_attr(doc: Drawing, color: int) -> None:
    for e in doc.modelspace().query("CIRCLE"):
        if abs(e.dxf.center.x - C1[0][0]) < 1e-6:
            e.dxf.color = color
            return
    raise LookupError("circle C1 not found")


def _set_line_layer(doc: Drawing, wall: tuple[Point, Point], layer: str) -> None:
    _find_line(doc.modelspace(), *wall).dxf.layer = layer


# ---------------------------------------------------------------------------
def generate(out_dir: Path, names: list[str] | None = None) -> list[str]:
    generated = []
    for case in build_cases():
        if names and case.name not in names:
            continue
        case_dir = out_dir / case.name
        case_dir.mkdir(parents=True, exist_ok=True)

        before = make_base()
        before.saveas(case_dir / "before.dxf")

        if case.build_after is not None:
            after = case.build_after()
        else:
            after = make_base()
            if case.mutate is not None:
                case.mutate(after)
        after.saveas(case_dir / "after.dxf")

        expected: dict = {
            "case": case.name,
            "compare_mode": case.mode,
            "expected_regions": case.expected_regions,
        }
        if case.expected_structural_only is not None:
            expected["expected_structural_only"] = case.expected_structural_only
        (case_dir / "expected.json").write_text(
            json.dumps(expected, ensure_ascii=False, indent=2), encoding="utf-8")
        generated.append(case.name)
    return generated


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("testdata"),
                        help="出力ディレクトリ (default: testdata/)")
    parser.add_argument("--cases", nargs="*", default=None,
                        help="生成するケース名（省略時は全ケース）")
    args = parser.parse_args()
    names = generate(args.out, args.cases)
    print(f"{len(names)} cases generated in {args.out}/")
    for name in names:
        print(f"  - {name}")


if __name__ == "__main__":
    main()
