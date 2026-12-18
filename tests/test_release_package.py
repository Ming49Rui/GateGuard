"""The release list is explicit and must not pull the rest of the workspace."""
from pathlib import Path
import runpy
import zipfile

import pytest

release = runpy.run_path(str(Path(__file__).resolve().parents[1]/"deploy/package_release.py"))


def test_preview_contents_and_final_gate(tmp_path):
    def put(name, data):
        p = tmp_path/name
        p.parent.mkdir(exist_ok=True, parents=True)
        p.write_text(data, encoding="utf8")
    put("deploy/release-files.txt", "src/main.py\nREADME.md\ndocs/assets/test.svg\n")
    put("README.md", "![test](docs/assets/test.svg)")
    put("docs/assets/test.svg", "<svg/>")
    put("internal/README.md", "private")
    put("src/main.py", "pass")
    put("src/hidden.py", "do not distribute")
    put("internal/notes.md", "private")
    put("frontend/dist/mark.svg", "logo")
    put("frontend/dist/index.html", '<script src="/assets/index-12345678.js"></script>')
    put("frontend/dist/assets/index-12345678.js", '"./Drill-12345678.js","assets/Drill-12345678.css"')
    for ext in ("js", "css"):
        put("frontend/dist/assets/Drill-12345678."+ext, "demo")
    out = tmp_path/"out.zip"
    with pytest.raises(ValueError, match="Missing final"):
        release["package"](out, root=tmp_path)
    assert not out.exists()
    report = release["package"](out, root=tmp_path, draft=True)
    assert len(report["missing"]) == 6
    with zipfile.ZipFile(out) as z:
        assert not any("internal" in n or "hidden" in n for n in z.namelist())
        assert len(z.namelist()) == 9
        assert "GateGuard-Preview/01_项目源代码/README.md" in z.namelist()
        assert "GateGuard-Preview/01_项目源代码/docs/assets/test.svg" in z.namelist()
    with pytest.raises(FileExistsError):
        release["package"](out, root=tmp_path, draft=True)
    put("src/main.py", "sk-" + "x"*36)
    with pytest.raises(ValueError, match="secret"):
        release["package"](tmp_path/"unsafe.zip", root=tmp_path, draft=True)


@pytest.mark.parametrize("name", ["src/../internal/a", "src/.env", "artifacts/log", "src/key.dpapi"])
def test_forbidden_inputs(tmp_path, name):
    with pytest.raises(ValueError, match="Unsafe"):
        release["checked"](tmp_path, name)
