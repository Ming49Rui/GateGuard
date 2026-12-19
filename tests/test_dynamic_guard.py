"""Cross-platform registry checks. Actual BPF verification is deploy/platform/verify_scale.py."""
from pathlib import Path

import pytest

from gateguard.platform.resident import Channel, Protection, group_path


@pytest.mark.parametrize("count",[1,3,4,8])
def test_group_count(tmp_path,monkeypatch,count):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/"deploy/platform"))
    from verify_scale import bundle
    channel = Channel(1,0,0)
    calls = []
    def send(command,prefix):
        calls.append(command)
        return f"GROUP_OK epoch={len(calls)} bank=1"
    channel.request = send
    roles = [f"role{i}" for i in range(count)]
    files = [Path(f"/tmp/root/device{i}/sample") for i in range(64)]
    for i,role in enumerate(roles):
        text = bundle(role,"/tmp/root",files,i+1,set(range(i,64,count)))
        assert text.count("FILE ") == 64 and text.count("SCOPE ") == 64
        (tmp_path/role).write_text(text)
    assert channel.update(tmp_path,roles) == 1
    with pytest.raises(ValueError):
        channel.update(tmp_path,roles[1:])
    (tmp_path/"extra.txt").touch()
    with pytest.raises(ValueError):
        channel.update(tmp_path)
    assert len(calls) == 1


def test_cleanup_only_own_dynamic_groups(tmp_path,monkeypatch):
    token = "a"*32
    assert group_path(token,"diagnostician").name.endswith("-diagnostician")
    with pytest.raises(ValueError):
        group_path(token,"../x")
    lease = Protection(tmp_path,"b"*32,token)
    own = tmp_path/group_path(token,"probe7").name
    own.mkdir()
    monkeypatch.setattr(Path,"glob",lambda self,pattern: tmp_path.iterdir() if
                        pattern == "gg-shared-"+token+"-*" else iter(()))
    monkeypatch.setattr(Path,"read_text",lambda self:"")
    lease.drain()
    assert not own.exists()


def test_over_capacity(tmp_path):
    for i in range(9):
        (tmp_path/f"role{i}").touch()
    with pytest.raises(ValueError):
        Channel(0,0,0).update(tmp_path)

@pytest.mark.parametrize("outcome", ["protected", "missing_baseline", "allowed_denied", "forbidden_allowed"])
def test_fault_probe_checks_both_reads(tmp_path, monkeypatch, capsys, outcome):
    import io
    import runpy
    import sys
    from types import SimpleNamespace
    from gateguard.platform.power_policy import POLICY

    allowed, _ = POLICY["analyzer"]
    assert allowed.get("telemetry") == 0 and "reports" not in allowed
    nobody = SimpleNamespace(pw_gid=65534, pw_uid=65534)
    monkeypatch.setitem(sys.modules, "pwd", SimpleNamespace(getpwnam=lambda name: nobody))
    probe = runpy.run_module("gateguard.platform.fault_demo")["probe"]
    noop = lambda _: None
    probe.__globals__["os"] = SimpleNamespace(setgroups=noop, setgid=noop, setuid=noop)
    monkeypatch.setattr(sys, "stdin", io.StringIO("read\n"))
    samples = tmp_path/"telemetry/readings.jsonl"
    report = tmp_path/"reports/summary.txt"
    calls = []

    def read(path):
        calls.append(path)
        if len(calls) == 2 and outcome == "missing_baseline":
            return b""
        if len(calls) > 2:
            if path == samples and outcome == "allowed_denied":
                raise PermissionError
            if path == report and outcome != "forbidden_allowed":
                raise PermissionError
        return b"fixture"

    monkeypatch.setattr(Path, "read_bytes", read)
    if outcome == "protected":
        probe(tmp_path)
        assert calls == [samples, report]*11
        assert capsys.readouterr().out.splitlines() == ["ready", "protected"]
    else:
        with pytest.raises(PermissionError if outcome == "allowed_denied" else RuntimeError):
            probe(tmp_path)
        assert "protected" not in capsys.readouterr().out


@pytest.mark.parametrize("script,arguments", [
    ("verify_continuity", ["unused", "collector", "unused"]),
    ("verify_hot", ["unused", "unused"]),
    ("verify_resilience", ["--help"]),
    ("benchmark_linux", ["--help"]),
])
def test_probe_safe_path_import(tmp_path, script, arguments):
    """Do not depend on cwd, user site, or inherited PYTHONPATH for -BP workers."""
    import subprocess
    import sys
    entry = Path(__file__).resolve().parents[1]/"deploy/platform"/(script+".py")
    # Exit at the first user lookup before touching cgroups or credentials.
    code = """
import runpy,sys,types
def stop(name):
    assert name == 'nobody'
    print('entry reached')
    raise SystemExit(0)
sys.modules['pwd']=types.SimpleNamespace(getpwnam=stop)
sys.modules['resource']=types.ModuleType('resource')
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name='__main__')
"""
    result = subprocess.run([sys.executable, "-BPI", "-c", code, str(entry), *arguments],
                            cwd=tmp_path, capture_output=True, timeout=12)
    assert result.returncode == 0, result.stderr
    assert (b"--help" if arguments == ["--help"] else b"entry reached") in result.stdout
