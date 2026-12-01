"""Export B's canonical schema and small positive/negative contract fixtures."""

import copy
from pathlib import Path
import tempfile

from make_demo import create_demo
from gateguard.contracts import export_schema
from gateguard.contracts.io import strict_json, write_json


def main():
    root = Path(__file__).resolve().parents[1]
    write_json(root / "schemas/contracts-3.1.schema.json", export_schema())
    (root / "tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="b-export-", dir=root / "tmp") as work:
        package, _ = create_demo(Path(work) / "dataset")
        raw = (package / "runs/normal-start/events.jsonl").read_bytes().splitlines()[0]
        event = strict_json(raw, "fixture")
        invalid = copy.deepcopy(event)
        invalid.pop("target_path")
        conflict = copy.deepcopy(event)
        conflict["errno"] = 13
        values = [("valid-event.json", event, True), ("invalid-missing-target-path.json", invalid, False),
                  ("invalid-success-errno.json", conflict, False)]
        cases = []
        for name, value, valid in values:
            write_json(root / "schemas/fixtures" / name, value)
            cases.append({"file": name, "model": "Event", "valid": valid})
        write_json(root / "schemas/fixtures/cases.json", cases)
    print("Exported schema 3.1 and three explicitly labelled fixture cases.")


if __name__ == "__main__":
    main()
