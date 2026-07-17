#!/usr/bin/env python3
"""テストセット一括評価スクリプト（設計書 §12.3）.

`dxfdiff evaluate` の薄いラッパー。結果を Markdown 表で出力する。

使い方:
    python tools/evaluate.py testdata/ [--out dxfdiff_out/evaluation]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dxfdiff.evaluation import evaluate_testset


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("testset_dir", type=Path)
    parser.add_argument("--out", type=Path, default=Path("dxfdiff_out/evaluation"))
    args = parser.parse_args()

    report = evaluate_testset(args.testset_dir, args.out)
    print(report.to_markdown())
    sys.exit(0 if report.all_passed else 1)


if __name__ == "__main__":
    main()
