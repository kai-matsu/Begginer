"""構造差分 — エンティティマッチングと分類（設計書 §6.6, §8.4）.

手順:
1. 完全一致パス: 正規化ハッシュが一致するペアを除外（大多数はここで消える）
2. 空間インデックス (shapely STRtree) で近傍候補を検索
3. 種別別の重み付きスコアでマッチング（greedy 割当。Hungarian 化は TODO）
4. マッチ結果を added / deleted / moved / modified_* に分類
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field

from shapely import STRtree
from shapely.geometry import Point

from dxfdiff.config import DiffParams
from dxfdiff.entities.model import (
    POSITIONAL_PROPS,
    EntityChange,
    NormalizedEntity,
)

# 種別ごとのスコア重み（設計書 §8.4 の重み表）
WEIGHTS: dict[str, dict[str, float]] = {
    "_geometry": {"layer": 0.15, "position": 0.30, "size": 0.20,
                  "rotation": 0.10, "shape": 0.25},
    "TEXT": {"layer": 0.10, "position": 0.30, "size": 0.15,
             "rotation": 0.05, "text": 0.40},
    "INSERT": {"layer": 0.10, "position": 0.35, "size": 0.15,
               "rotation": 0.10, "text": 0.30},
    "DIMENSION": {"layer": 0.10, "position": 0.30, "size": 0.10,
                  "rotation": 0.05, "shape": 0.15, "text": 0.30},
}

GEOM_EPS = 1e-6  # 完全一致判定用の許容（図面単位。設計書 §6.5 geom_tol）


@dataclass
class MatchResult:
    changes: list[EntityChange] = field(default_factory=list)
    unchanged_count: int = 0
    changed_blocks: list[str] = field(default_factory=list)

    def by_change(self, kind: str) -> list[EntityChange]:
        return [c for c in self.changes if c.change == kind]


def match_entities(
    before: list[NormalizedEntity],
    after: list[NormalizedEntity],
    params: DiffParams,
    unit_mm: float,
    block_hashes_before: dict[str, str] | None = None,
    block_hashes_after: dict[str, str] | None = None,
) -> MatchResult:
    result = MatchResult()

    before = _filter_layers(before, params)
    after = _filter_layers(after, params)

    # --- 1. 完全一致パス（ハッシュ照合、O(n)） ---
    rest_b, rest_a, exact = _exact_match_pass(before, after)
    result.unchanged_count = exact

    # --- 2〜3. 空間インデックス + スコアマッチング ---
    pairs, unmatched_b, unmatched_a = _score_match(rest_b, rest_a, params, unit_mm)

    # --- 4. 分類 ---
    for b, a, score in pairs:
        result.changes.append(_classify_pair(b, a, score, params, unit_mm))
    for b in unmatched_b:
        result.changes.append(EntityChange(
            change="deleted", kind=b.kind, layer=b.layer, before=b, after=None))
    for a in unmatched_a:
        result.changes.append(EntityChange(
            change="added", kind=a.kind, layer=a.layer, before=None, after=a))

    # 属性のみ差分の抑制オプション（--ignore-attributes）
    if params.ignore_attributes:
        result.changes = [c for c in result.changes
                          if c.change != "modified_attribute"]

    # --- ブロック定義変更の検出（設計書 §6.6） ---
    if block_hashes_before is not None and block_hashes_after is not None:
        changed = sorted(
            name for name in set(block_hashes_before) & set(block_hashes_after)
            if block_hashes_before[name] != block_hashes_after[name])
        result.changed_blocks = changed
        for name in changed:
            # 影響を受けた全 INSERT を関連付ける
            for ne in after:
                if ne.kind == "INSERT" and ne.props.get("block_name") == name:
                    b_match = _find_insert(before, ne)
                    result.changes.append(EntityChange(
                        change="block_definition_changed", kind="INSERT",
                        layer=ne.layer, before=b_match, after=ne,
                        changed_props=["block_definition"]))
    return result


# ---------------------------------------------------------------------------
def _filter_layers(entities: list[NormalizedEntity],
                   params: DiffParams) -> list[NormalizedEntity]:
    result = entities
    if params.include_layers:
        allowed = {s.upper() for s in params.include_layers}
        result = [e for e in result if e.layer.upper() in allowed]
    if params.exclude_layers:
        denied = {s.upper() for s in params.exclude_layers}
        result = [e for e in result if e.layer.upper() not in denied]
    return result


def _exact_match_pass(
    before: list[NormalizedEntity], after: list[NormalizedEntity],
) -> tuple[list[NormalizedEntity], list[NormalizedEntity], int]:
    after_by_hash: dict[str, list[NormalizedEntity]] = defaultdict(list)
    for a in after:
        after_by_hash[a.key_hash()].append(a)
    rest_b: list[NormalizedEntity] = []
    exact = 0
    for b in before:
        bucket = after_by_hash.get(b.key_hash())
        if bucket:
            bucket.pop()
            exact += 1
        else:
            rest_b.append(b)
    rest_a = [a for bucket in after_by_hash.values() for a in bucket]
    return rest_b, rest_a, exact


def _score_match(
    rest_b: list[NormalizedEntity],
    rest_a: list[NormalizedEntity],
    params: DiffParams,
    unit_mm: float,
) -> tuple[list[tuple[NormalizedEntity, NormalizedEntity, float]],
           list[NormalizedEntity], list[NormalizedEntity]]:
    if not rest_b or not rest_a:
        return [], rest_b, rest_a

    search_radius_u = params.search_radius_mm / unit_mm
    tree = STRtree([Point(a.rep_point()) for a in rest_a])

    candidates: list[tuple[float, int, int]] = []
    for bi, b in enumerate(rest_b):
        pt = Point(b.rep_point())
        for ai in tree.query(pt.buffer(search_radius_u)):
            a = rest_a[int(ai)]
            if a.kind != b.kind:  # 種別一致は前提（設計書 §8.4）
                continue
            if a.kind == "INSERT" and \
                    a.props.get("block_name") != b.props.get("block_name"):
                continue  # INSERT は block_name 一致が前提
            score = _pair_score(b, a, params, unit_mm)
            if score >= params.match_threshold:
                candidates.append((score, bi, int(ai)))

    # greedy 割当（スコア降順）。セル単位の Hungarian 法への置換は TODO（設計書 §8.4）
    candidates.sort(reverse=True)
    used_b: set[int] = set()
    used_a: set[int] = set()
    pairs: list[tuple[NormalizedEntity, NormalizedEntity, float]] = []
    for score, bi, ai in candidates:
        if bi in used_b or ai in used_a:
            continue
        used_b.add(bi)
        used_a.add(ai)
        pairs.append((rest_b[bi], rest_a[ai], score))

    unmatched_b = [b for i, b in enumerate(rest_b) if i not in used_b]
    unmatched_a = [a for i, a in enumerate(rest_a) if i not in used_a]
    return pairs, unmatched_b, unmatched_a


def _decay_tau_mm(params: DiffParams) -> float:
    """距離類似度 exp(-d/τ) の減衰定数 τ。

    設計書 §8.4 の初期案は τ = match_tol_mm (0.5mm) だったが、それでは
    数 mm 移動したエンティティのスコアがほぼ 0 になり「移動」を
    マッチングできない。探索半径に比例した緩い減衰に補正している。
    """
    return max(params.match_tol_mm, params.search_radius_mm / 5.0)


def _pair_score(b: NormalizedEntity, a: NormalizedEntity,
                params: DiffParams, unit_mm: float) -> float:
    w = WEIGHTS.get(b.kind) or (WEIGHTS["TEXT"] if b.kind == "MTEXT"
                                else WEIGHTS["_geometry"])
    sims: dict[str, float] = {}
    sims["layer"] = 1.0 if b.layer == a.layer else 0.0

    # 位置: exp(-d / τ)（設計書 §8.4。τ は _decay_tau_mm 参照）
    d_mm = _dist(b.rep_point(), a.rep_point()) * unit_mm
    sims["position"] = math.exp(-d_mm / _decay_tau_mm(params))

    sb, sa = b.size_measure(), a.size_measure()
    sims["size"] = 1.0 if (sb == 0 and sa == 0) else \
        (min(sb, sa) / max(sb, sa) if max(sb, sa) > 0 else 0.0)

    rb = float(b.props.get("rotation", 0.0))
    ra = float(a.props.get("rotation", 0.0))
    delta = abs(rb - ra) % 360.0
    delta = min(delta, 360.0 - delta)
    if b.kind == "LINE":
        delta = min(delta, abs(180.0 - delta))  # 線分は 180° 対称
    sims["rotation"] = math.cos(math.radians(delta / 2.0)) ** 2

    if "shape" in w:
        sims["shape"] = _shape_similarity(b, a, params, unit_mm)
    if "text" in w:
        sims["text"] = _text_similarity(b, a)

    return sum(w[k] * sims.get(k, 0.0) for k in w)


def _shape_similarity(b: NormalizedEntity, a: NormalizedEntity,
                      params: DiffParams, unit_mm: float) -> float:
    tau = _decay_tau_mm(params)
    tol = tau / unit_mm

    def pt_sim(p: list[float], q: list[float]) -> float:
        return math.exp(-_dist(p, q) * unit_mm / tau)

    if b.kind == "LINE":
        return (pt_sim(b.props["start"], a.props["start"])
                + pt_sim(b.props["end"], a.props["end"])) / 2.0
    if b.kind in ("CIRCLE", "ARC"):
        r_sim = math.exp(-abs(b.props["radius"] - a.props["radius"]) / max(tol, 1e-9))
        return (pt_sim(b.props["center"], a.props["center"]) + r_sim) / 2.0
    if b.kind == "POLYLINE":
        pb, pa = b.props["points"], a.props["points"]
        if len(pb) != len(pa):
            return 0.3  # 頂点数不一致は弱い一致に留める
        return sum(pt_sim(p, q) for p, q in zip(pb, pa)) / len(pb)
    if b.kind == "DIMENSION":
        pb, pa = b.props["defpoints"], a.props["defpoints"]
        n = min(len(pb), len(pa))
        if n == 0:
            return 0.5
        return sum(pt_sim(p, q) for p, q in zip(pb[:n], pa[:n])) / n
    return 0.5


def _text_similarity(b: NormalizedEntity, a: NormalizedEntity) -> float:
    if b.kind == "INSERT":
        tb = "\n".join(f"{k}={v}" for k, v in sorted(b.props["attributes"].items()))
        ta = "\n".join(f"{k}={v}" for k, v in sorted(a.props["attributes"].items()))
    elif b.kind == "DIMENSION":
        tb, ta = b.props["displayed_text"], a.props["displayed_text"]
    else:
        tb, ta = b.props["normalized_text"], a.props["normalized_text"]
    if tb == ta:
        return 1.0
    n = max(len(tb), len(ta))
    if n == 0:
        return 1.0
    return 1.0 - _levenshtein(tb, ta) / n


def _classify_pair(b: NormalizedEntity, a: NormalizedEntity, score: float,
                   params: DiffParams, unit_mm: float) -> EntityChange:
    """マッチ成立ペアの分類（設計書 §8.4 分類ルール）.

    優先順: modified_text > modified_geometry > moved > modified_layer
            > modified_attribute
    """
    changed: list[str] = []
    positional = set(POSITIONAL_PROPS.get(b.kind, ()))

    text_changed = False
    geom_changed = False
    pos_changed = False
    for key in sorted(set(b.props) | set(a.props)):
        if _props_equal(b.props.get(key), a.props.get(key)):
            continue
        changed.append(key)
        if key in ("normalized_text", "displayed_text", "measured_value", "attributes"):
            text_changed = True
        elif key in positional:
            pos_changed = True
        else:
            geom_changed = True

    layer_changed = b.layer != a.layer
    if layer_changed:
        changed.append("layer")
    attr_changed = [k for k in b.attrs if b.attrs.get(k) != a.attrs.get(k)]
    changed.extend(attr_changed)

    # moved 判定: 全定義点が「同一の平行移動量」で動いた場合のみ moved とする。
    # 端点ごとに移動量が異なる（＝形が変わった）場合は modified_geometry。
    if pos_changed and not geom_changed and not _is_rigid_translation(b, a):
        geom_changed = True

    if text_changed:
        change = "modified_text"
    elif geom_changed:
        change = "modified_geometry"
    elif pos_changed:
        change = "moved"
    elif layer_changed:
        change = "modified_layer"
    elif attr_changed:
        change = "modified_attribute"
    else:
        change = "modified_attribute"  # 到達しない想定（完全一致は事前に除外済み）

    return EntityChange(change=change, kind=b.kind, layer=b.layer,
                        before=b, after=a, changed_props=changed,
                        match_score=round(score, 4))


def _is_rigid_translation(b: NormalizedEntity, a: NormalizedEntity) -> bool:
    """位置プロパティの全定義点が同一の平行移動量で動いたかを判定する."""
    pb = _positional_points(b)
    pa = _positional_points(a)
    if len(pb) != len(pa) or not pb:
        return False
    deltas = [(q[0] - p[0], q[1] - p[1]) for p, q in zip(pb, pa)]
    d0 = deltas[0]
    tol = GEOM_EPS * 10
    return all(abs(d[0] - d0[0]) < tol and abs(d[1] - d0[1]) < tol for d in deltas)


def _positional_points(ne: NormalizedEntity) -> list[list[float]]:
    points: list[list[float]] = []
    for key in POSITIONAL_PROPS.get(ne.kind, ()):
        value = ne.props.get(key)
        if value is None:
            continue
        if value and isinstance(value[0], (list, tuple)):  # points / defpoints
            points.extend(value)
        else:
            points.append(value)
    return points


def _props_equal(x, y) -> bool:
    if isinstance(x, float) and isinstance(y, float):
        return abs(x - y) <= GEOM_EPS
    if isinstance(x, (list, tuple)) and isinstance(y, (list, tuple)):
        return len(x) == len(y) and all(_props_equal(i, j) for i, j in zip(x, y))
    if isinstance(x, dict) and isinstance(y, dict):
        return set(x) == set(y) and all(_props_equal(x[k], y[k]) for k in x)
    return x == y


def _find_insert(entities: list[NormalizedEntity],
                 target: NormalizedEntity) -> NormalizedEntity | None:
    for ne in entities:
        if (ne.kind == "INSERT"
                and ne.props.get("block_name") == target.props.get("block_name")
                and _props_equal(ne.props.get("insertion_point"),
                                 target.props.get("insertion_point"))):
            return ne
    return None


def _dist(p, q) -> float:
    return math.hypot(p[0] - q[0], p[1] - q[1])


def _levenshtein(s: str, t: str) -> int:
    if s == t:
        return 0
    prev = list(range(len(t) + 1))
    for i, cs in enumerate(s, 1):
        cur = [i]
        for j, ct in enumerate(t, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1,
                           prev[j - 1] + (cs != ct)))
        prev = cur
    return prev[-1]
