"""The release list is explicit and must not pull the rest of the workspace."""
import json
from pathlib import Path
import runpy
import zipfile

import pytest

release = runpy.run_path(str(Path(__file__).resolve().parents[1]/"deploy/package_release.py"))


def test_release_includes_licenses_and_frontend_attributions():
    root = release["ROOT"]
    manifest = (root / "deploy/release-files.txt").read_text(encoding="utf8").splitlines()
    required = {
        "LICENSE", "LICENSE-DOCS.md", "THIRD_PARTY.md", "LICENSES/frontend-notices.txt",
        "LICENSES/GPL-2.0.txt", "LICENSES/LGPL-2.1.txt", "LICENSES/BSD-2-Clause.txt",
        "LICENSES/CC-BY-SA-4.0.txt", "docs/06_开源与数据来源/项目自主实现与第三方技术说明.md",
    }
    assert required.issubset(manifest)
    for name in required:
        assert release["checked"](root, name).stat().st_size > 0

    notices = (root / "LICENSES/frontend-notices.txt").read_text(encoding="utf8").splitlines()
    lock = json.loads((root / "frontend/package-lock.json").read_text(encoding="utf8"))
    for path, package in lock["packages"].items():
        if path and (not package.get("dev") or path == "node_modules/vite"):
            name = package.get("name", path.rsplit("node_modules/", 1)[-1])
            assert f"{name}@{package['version']} ({package['license']})" in notices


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
