from __future__ import annotations

import json
from pathlib import Path

import pytest

from gateguard.contracts import ContractError, ResourceCatalog, TargetSpec

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples" / "power_gateway"


@pytest.mark.parametrize(
    "name",
    [
        "target.invalid-missing-launch-info.json",
        "target.invalid-cgroup-path.json",
        "target.invalid-evidence-kind.json",
    ],
)
def test_invalid_target_is_rejected(name):
    data = json.loads((EXAMPLES / name).read_text(encoding="utf-8"))
    with pytest.raises(ContractError):
        TargetSpec.from_dict(data)


def test_invalid_resource_root_is_rejected():
    data = json.loads((EXAMPLES / "resources.invalid-root-relative.json").read_text(encoding="utf-8"))
    with pytest.raises(ContractError):
        ResourceCatalog.from_dict(data)
