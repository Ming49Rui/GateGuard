"""Build a reviewed competition package. No implicit Git or artifacts scan."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "01_项目源代码"
MATERIAL = (
    ("01_项目介绍书", "项目介绍书.pdf"),
    ("02_技术设计报告", "技术设计报告.pdf"),
    ("03_答辩PPT", "答辩.pptx"),
    ("04_演示视频", "演示.mp4"),
    ("05_使用说明书", "使用说明书.pdf"),
    ("06_测试报告", "测试报告.pdf"),
)
FORBIDDEN = {"internal", ".git", "artifacts", ".venv", "__pycache__", "node_modules",
             ".gateguard", "tmp", "raw", "processed", "splits"}
SECRET = re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|\bsk-[A-Za-z0-9_-]{24,}|"
                    rb"(?i:authorization:\s*bearer\s+[a-z0-9._-]{24,})")


def checked(root, name):
    parts = PurePosixPath(name).parts
    if (not parts or "\\" in name or ":" in name or ".." in parts or name.startswith("/")
            or any(p.lower() in FORBIDDEN or p.lower().startswith(".env") for p in parts)
            or Path(name).suffix.lower() in {".key", ".pem", ".pfx", ".dpapi", ".crt",
                                            ".sqlite", ".sqlite3", ".db", ".img", ".zip"}):
        raise ValueError(f"Unsafe input: {name}")
    path = root / name
    if not path.is_file() or path.resolve() != path or path.is_symlink():
        raise ValueError(f"Missing or linked input: {name}")
    return path


def inputs(root, draft):
    manifest = checked(root, "deploy/release-files.txt")
    files = {}
    for name in manifest.read_text(encoding="utf8").splitlines():
        if not name or name.startswith("#"):
            continue
        if name not in {"README.md", "LICENSE", "LICENSE-DOCS.md", "THIRD_PARTY.md",
                        "pyproject.toml", ".gitattributes"} and name.split("/")[0] not in {
                "src", "frontend", "data", "schemas", "deploy", "scripts", "evidence",
                "tests", "examples", "docs", "LICENSES"}:
            raise ValueError(name)
        files[f"{SOURCE}/{name}"] = checked(root, name)
    # Follow only compiled Vite chunks referenced by this build, including lazy routes.
    pending = ["index.html", "mark.svg"]
    seen = set()
    while pending:
        item = pending.pop()
        if item in seen:
            continue
        seen.add(item)
        name = "frontend/dist/" + item
        path = checked(root, name)
        files[f"{SOURCE}/{name}"] = path
        if path.suffix in (".html", ".js"):
            pending.extend("assets/" + m for m in re.findall(
                r"""(?:/assets/|assets/|\./)([\w-]+-[\w-]{8}\.(?:js|css))["']""",
                path.read_text(encoding="utf8"), re.ASCII))
    if not all(any(n.startswith("assets/Drill-") and n.endswith(ext) for n in seen)
               for ext in (".js", ".css")):
        raise ValueError("Rebuild frontend/dist with npm run build")
    missing = []
    for i, (folder, filename) in enumerate(MATERIAL, 2):
        name = f"submission/{folder}/{filename}"
        if not (root / name).exists():
            missing.append(name)
            continue
        path = checked(root, name)
        with path.open("rb") as f:
            head = f.read(12)
        if path.suffix == ".pdf":
            valid = head.startswith(b"%PDF-")
        elif path.suffix == ".mp4":
            valid = head[4:8] == b"ftyp"
        else:
            with zipfile.ZipFile(path) as slides:
                valid = "ppt/presentation.xml" in slides.namelist() and slides.testzip() is None
        if not valid:
            raise ValueError(f"Invalid material: {name}")
        files[f"{i:02d}_{folder[3:]}/{filename}"] = path
    if missing and not draft:
        raise ValueError("Missing final materials: " + ", ".join(missing))
    return files, missing


def package(output, *, draft=False, root=ROOT):
    output = Path(output).resolve()
    if output.exists():
        raise FileExistsError(output)
    files, missing = inputs(root.resolve(), draft)
    prefix = "GateGuard-Preview/" if draft else "GateGuard-Competition/"
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        path = Path(tmp)/"build.zip"
        sums = []
        with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, src in sorted(files.items()):
                digest = hashlib.sha256()
                with src.open("rb") as reader, archive.open(prefix+name, "w", force_zip64=True) as writer:
                    if name.startswith(SOURCE+"/"):
                        data = reader.read()
                        if SECRET.search(data):
                            raise ValueError(f"Possible secret: {name}")
                        if src.suffix in {".sh", ".in"} or src.name == "Makefile":
                            data = data.replace(b"\r\n", b"\n")
                        writer.write(data)
                        digest.update(data)
                    else:
                        for block in iter(lambda: reader.read(1024*1024), b""):
                            writer.write(block)
                            digest.update(block)
                sums.append(f"{digest.hexdigest()}  {name}\n")
            archive.writestr(prefix+"SHA256SUMS", "".join(sums))
        with zipfile.ZipFile(path) as archive:
            if archive.testzip() or len(archive.namelist()) != len(files)+1:
                raise ValueError("Archive integrity check failed")
        # Exclusive creation also prevents overwriting a file created during the build.
        import shutil
        with path.open("rb") as src, output.open("xb") as dst:
            shutil.copyfileobj(src, dst)
    with output.open("rb") as f:
        return dict(output=str(output), files=len(files), draft=draft, missing=missing,
                    sha256=hashlib.file_digest(f, "sha256").hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    parser.add_argument("--draft", action="store_true", help="Allow missing deliverables in preview only")
    args = parser.parse_args()
    print(json.dumps(package(args.out, draft=args.draft), ensure_ascii=False, indent=2))
