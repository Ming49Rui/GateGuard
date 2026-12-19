import importlib.util
import io
import json
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace

import pytest
from gateguard.platform import energy_data
from gateguard.platform.power_policy import task_candidate, selected_candidate, initial_standard
from gateguard.platform.runner import Runner, _snapshot

ROOT = Path(__file__).resolve().parents[1]


def lab(monkeypatch):
    if sys.platform == "win32":
        monkeypatch.setitem(sys.modules, "pwd", ModuleType("pwd"))
    spec = importlib.util.spec_from_file_location("task_lab", ROOT/"deploy/platform/task_lab.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("dataset", ["uci235","synthetic","ett","kelmarsh"])
def test_data_windows(dataset, monkeypatch):
    task = lab(monkeypatch)
    if dataset in ("ett","kelmarsh"):
        folder = ROOT/"artifacts/energy"
        if not (folder/(dataset+".jsonl")).exists():
            pytest.skip("operator-managed real sample not loaded")
        monkeypatch.setenv("GG_ENERGY_DIR",str(folder))
    rows = energy_data.samples(dataset)
    assert len(rows)==(90 if dataset=="kelmarsh" else 96)
    chosen = task.window(rows)
    assert 1 <= len(chosen)<=5 and len({v["device_id"] for v in chosen})==1
    assert task.summary(rows)["total"]==len(rows)
    if dataset=="ett":
        assert task.summary(rows)["oil_temperature"]["peak"]>0
        assert "voltage_v" not in rows[0]
    if dataset=="kelmarsh":
        assert task.summary(rows)["wind_speed_ms"]["peak"]>0
        assert "voltage_v" not in rows[0]
    status = _snapshot(dict(workflow={"basis":{}},telemetry=rows),"completed")
    assert len(status["telemetry"])==len(rows)


def test_unregistered_or_modified_sources(monkeypatch,tmp_path):
    monkeypatch.setenv("GG_ENERGY_DIR",str(tmp_path))
    with pytest.raises(ValueError):
        energy_data.samples("ett")
    (tmp_path/"ett.jsonl").write_text("{}")
    with pytest.raises(ValueError):
        energy_data.samples("ett")
    with pytest.raises(ValueError):
        energy_data.samples("../../etc/passwd")


@pytest.mark.parametrize("task", ["collect","daily","diagnose"])
def test_bound_selection(task):
    spec = dict(task=task,dataset="uci235",standard=initial_standard())
    stream = io.BytesIO()
    runner = SimpleNamespace(task_spec=spec,uses_guard=True,child=SimpleNamespace(stdin=stream))
    status = dict(allowed_actions=["approve"],candidate=task_candidate(**spec))
    chosen = [r for r in status["candidate"]["rules"] if r["required"]]
    sha = selected_candidate(**spec,rules=chosen)["sha256"]
    Runner._command(runner,status,"approve","admin",sha,rules=chosen)
    assert json.loads(stream.getvalue()[8:])["rules"]==chosen
    with pytest.raises(ValueError):
        Runner._command(runner,status,"approve","admin",sha,rules=chosen[:-1])
    with pytest.raises(ValueError):
        Runner._command(runner,status,"approve","admin","a"*64,rules=chosen)

# Test-only implementation of the Guard channel. All application file accesses
# are made by actual child processes. This checks IPC and policy construction,
# not kernel enforcement. Each child reads the latest serialized rule file.
EMULATE = r"""
import os,sys,json
from pathlib import Path
sys.path.insert(0,'deploy/platform')
from task_lab import worker,restricted
role,base,probe = sys.argv[1:]
root=Path(base)
original=Path.open
def observe(path,mode='r',*args,**kwargs):
    if root in path.parents:
        lines=(root.parent/'policies'/role).read_text().splitlines()
        action=int('a' in mode or 'w' in mode)
        permitted=any(s.startswith("RULE ") and s.endswith(f" {action} {path}") for s in lines)
        record=dict(policy_version="power-"+role,cgroup_id=int(lines[0].split()[1]),pid=os.getpid(),
                    ino=path.stat().st_ino,action=action,enforced=True,denied=not permitted)
        with original(root.parent/(role+'.audit'),'a') as fp:
            print(json.dumps(record),file=fp)
        if not permitted:
            raise PermissionError
    return original(path,mode,*args,**kwargs)
Path.open=observe
os.pread=lambda *args: (_ for _ in ()).throw(PermissionError())
restricted(Path(probe))
worker(role,root)
"""


@pytest.mark.parametrize("dataset,task", [
    ("uci235","collect"), ("synthetic","daily"), ("ett","diagnose"), ("kelmarsh","diagnose"),
    ("uci235","diagnose"),
])
def test_child_pipeline_with_mock_kernel(monkeypatch, dataset, task, tmp_path):
    monkeypatch.setenv("GG_LAB_TMP",str(tmp_path))
    from contextlib import nullcontext
    import subprocess
    import os
    module = lab(monkeypatch)
    monkeypatch.syspath_prepend(str(ROOT/"deploy/platform"))
    monkeypatch.setenv("PYTHONPATH",str(ROOT/"src"))
    monkeypatch.setenv("GG_ENERGY_DIR",str(ROOT/"artifacts/energy"))
    if dataset in ("ett","kelmarsh") and not (ROOT/"artifacts/energy"/(dataset+".jsonl")).exists():
        pytest.skip("operator-managed real sample not loaded")
    import power_acceptance
    monkeypatch.setattr(module, 'load_acceptance', lambda: power_acceptance)
    monkeypatch.setitem(sys.modules,"pwd",SimpleNamespace(getpwnam=lambda n: SimpleNamespace(pw_uid=1000)))
    monkeypatch.setattr(os,"chown",lambda *args:None,raising=False)
    monkeypatch.setattr(power_acceptance,"shared_target",lambda channel,role:nullcontext((role,channel)))
    ids = {}
    monkeypatch.setattr(module,"cgroup_id",lambda name:ids.setdefault(name,len(ids)+1))
    original = subprocess.Popen

    def start(args,**kwargs):
        return original([sys._base_executable,"-c",EMULATE,args[-2],args[-1],args[4]],**kwargs)

    monkeypatch.setattr(module,"subprocess",SimpleNamespace(Popen=start,PIPE=subprocess.PIPE))
    monkeypatch.setattr(module,"select",SimpleNamespace(select=lambda *args: (True,[],[])))

    class Channel:
        epoch = 0
        def poll(self): return None
        def clear(self): pass
        def update(self,folder,roles):
            self.folder=folder
            self.epoch+=1
            assert set(roles)==set(ids)
        def audit(self):
            rows=[]
            for file in self.folder.parent.glob("*.audit"):
                rows.extend(json.loads(line) for line in file.read_text().splitlines())
                file.unlink()
            return rows

    data = energy_data.samples(dataset)
    candidate = task_candidate(dataset,task)
    grants = [r for r in candidate["rules"] if r["required"] or task=="daily"]
    result = module.execute(data,grants,Channel())
    assert all(result["counts"].values())
    assert result["summary"]["total"]==len(data)
    assert all(s["processed"]==s["total"] for s in result["stages"])
    if task=="diagnose":
        d = result["diagnostic"]
        assert (d["before"],d["during"],d["after"],d["held"])==("denied","allowed","denied","denied")
        assert d["pid"]==result["stages"][-1]["pid"]


def test_deployed_task_imports_with_safe_path(tmp_path):
    import os
    import subprocess
    program = """
import sys, types, importlib.util
from pathlib import Path
if sys.platform == 'win32':
    sys.modules['pwd'] = types.ModuleType('pwd')
path = Path(sys.argv[1])
assert sys.flags.safe_path and str(path.parent) not in sys.path
spec = importlib.util.spec_from_file_location('trusted', path)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
lab = mod.load_task_lab()
assert Path(lab.__file__) == path.with_name('task_lab.py')
assert Path(lab.load_acceptance().__file__) == path
assert str(path.parent) not in sys.path
"""
    for name in ("task_lab", "power_acceptance"):
        (tmp_path/(name+".py")).write_text("raise AssertionError('unexpected local module')")
    subprocess.run([sys.executable, "-B", "-P", "-c", program,
                    str(ROOT/"deploy/platform/power_acceptance.py")],
                   cwd=tmp_path, check=True, env=dict(os.environ, PYTHONPATH=str(ROOT/"src")))
