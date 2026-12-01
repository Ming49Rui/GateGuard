"""Demonstrate B's offline chain. Outputs are fixtures, never Linux evidence."""

import argparse
import json
from pathlib import Path

from make_demo import create_demo
from gateguard.contracts import ContractError, Dataset
from gateguard.contracts.io import write_json
from gateguard.policy import Policy


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("tmp/b-demo"))
    args = parser.parse_args()
    try:
        if args.out.exists():
            raise ContractError("PRECONDITION_FAILED", "choose a new output directory", str(args.out))
        package, config = create_demo(args.out / "dataset")
        report = Dataset.validate(package)
        write_json(args.out / "dataset-validation.json", report.to_dict())
        if not report.passed:
            print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
            return 2
        result = Policy.learn(package, config, args.out / "policy")
        profile = json.loads(result.profile_path.read_text(encoding="utf-8"))
        samples = [json.loads(line) for line in (package / "normalized/normal-start/events.jsonl").read_text(encoding="utf-8").splitlines()]
        outputs = []
        for row in samples[:3]:
            outputs.append({"case": row["operation"] + " " + row["resource_id"], **Policy.judge(row, profile).to_dict()})
        wrong = dict(samples[0], operation="write", syscall="write")
        outputs.append({"case": "write config (synthetic decision probe)", **Policy.judge(wrong, profile).to_dict()})
        write_json(args.out / "decisions.json", outputs)
        explanations = [Policy.explain(profile, r["rule_id"]).to_dict() for r in profile["rules"]]
        write_json(args.out / "explanations.json", explanations)
        write_json(args.out / "replay.json", Policy.validate_replay(profile, package, "validation").to_dict())
        print("FIXTURE ONLY / 仅验证离线程序；没有执行 Linux 拦截或恢复。")
        print("数据结构检查:", report.status)
        print("精确规则数量:", len(profile["rules"]))
        for item in outputs:
            print(item["case"], "=>", item["verdict"], "enforced=", item["enforced"])
        print("输出目录:", args.out.absolute())
        return 0
    except ContractError as exc:
        print(json.dumps(exc.to_dict(), ensure_ascii=False, indent=2))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
