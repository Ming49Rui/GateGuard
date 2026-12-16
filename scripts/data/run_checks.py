"""F 任务入口：一键跑完数据管道自检（fixture 版）。

与 B 的 `scripts/policy/run_demo.py` 同类：这里只做入口编排，不复制核心逻辑。
真正的实现在 `scripts/data/`（C 的 CLI 与 B 的流程都要调用它，不能分叉）。

用法（在仓库根执行）::

    python scripts/data/run_checks.py            # 全流程
    python scripts/data/run_checks.py --keep     # 保留上次 tmp/fixtures

退出码：0 全通过；2 任一步失败（08 §7 的"数据或参数错误"）。
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = sys.executable
OUT = ROOT / "tmp" / "fixtures"
DATASET = OUT / "processed" / "power-v1"


def run(args: list[str]) -> int:
    print("$ python " + " ".join(args), flush=True)
    proc = subprocess.run([PY, *args], cwd=ROOT)
    print(f"  -> exit={proc.returncode}\n", flush=True)
    return proc.returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GateGuard F 管道自检（fixture）")
    parser.add_argument("--keep", action="store_true", help="不重建 fixture 目录")
    args = parser.parse_args(argv)

    steps: list[list[str]] = []
    if not args.keep:
        steps.append(["scripts/data/make_fixtures.py", "--out", str(OUT.relative_to(ROOT))])
    steps += [
        [
            "scripts/data/split.py",
            "--raw", (OUT / "raw").relative_to(ROOT).as_posix(),
            "--out", DATASET.relative_to(ROOT).as_posix(),
            "--dataset-id", "power-v1",
            "--test-family", "fam-b",
            "--test-family", "fam-c",
            "--validation-family", "fam-e",
            "--development-family", "fam-d",
            "--force",
        ],
        ["scripts/data/validate.py", "--dataset", DATASET.relative_to(ROOT).as_posix()],
        ["scripts/data/validate.py", "--gate", DATASET.relative_to(ROOT).as_posix()],
        ["scripts/data/tests/test_quality.py"],
    ]

    failed = 0
    for step in steps:
        code = run(step)
        if code != 0:
            failed = code
            break
    if failed:
        print(f"失败：退出码 {failed}。先看上面最后一步的输出。", file=sys.stderr)
        return 2
    print("全部通过：fixture 生成 → 划分 → dataset 质检 → 九项准入 → 19 项自测")
    print("注意：这是 fixture 结果，不是真实 Linux 运行证据。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
