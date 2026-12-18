import json
from pathlib import Path

import pytest


def test_real_shared_receipts(monkeypatch):
    root = Path(__file__).resolve().parents[1]
    monkeypatch.syspath_prepend(str(root/"scripts"))
    from summarize_p0 import summary, block
    folder = root/"internal/06_实验原始记录/p0-20261214"
    result = summary(folder)
    assert result == json.loads((folder/"summary.json").read_bytes())
    assert result["hot_us"]["n"] == 20
    assert result["optimized"]["guarded"]["pipeline_ms"]["n"] == 10
    raw = json.loads((folder/"optimized.json").read_bytes())
    raw[-1]["final_epoch"] -= 1
    with pytest.raises(ValueError, match="epoch"):
        block(raw, True)


def test_reject_permissions_outside_template(tmp_path,monkeypatch):
    root = Path(__file__).resolve().parents[1]
    monkeypatch.syspath_prepend(str(root/"deploy/platform"))
    # Policy serialization itself needs no POSIX user lookup.
    import sys
    if sys.platform == "win32":
        from types import ModuleType
        monkeypatch.setitem(sys.modules, "pwd", ModuleType("pwd"))
    import power_acceptance as lab
    bad = dict(lab.POLICY, reporter=({"telemetry":0},"config"))
    with pytest.raises(ValueError,match="exceed"):
        lab.write_group(tmp_path,tmp_path,{},lab.POLICY,bad)
    with pytest.raises(ValueError,match="incomplete"):
        lab.write_group(tmp_path,tmp_path,{}, {},lab.POLICY)
