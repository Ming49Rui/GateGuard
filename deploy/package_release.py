"""Package current source and optional real acceptance evidence, without secrets."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import zipfile


def package(output):
    repo = Path(__file__).resolve().parents[1]
    output = Path(output).resolve()
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite {output}")
    listed = subprocess.check_output(["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"], cwd=repo)
    files = {p.decode("utf-8") for p in listed.split(b"\0") if p}
    evidence = repo / "artifacts/linux-acceptance"
    if evidence.is_dir():
        files.update(p.relative_to(repo).as_posix() for p in evidence.rglob("*") if p.is_file())
    proof = repo / "artifacts/runtime-session-proof.json"
    if proof.is_file():
        files.add(proof.relative_to(repo).as_posix())
    output.parent.mkdir(parents=True, exist_ok=True)
    checksums = []
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            path = repo / name
            if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(repo):
                continue
            if any(part in (".git", ".venv", "tmp", "__pycache__") for part in path.relative_to(repo).parts):
                continue
            if path.name.startswith(".env") or path.suffix.lower() in (".key", ".pem", ".btrfs", ".img"):
                continue
            data = path.read_bytes()
            # Shell scripts must remain executable by bash after Windows export.
            if path.suffix == ".sh":
                data = data.replace(b"\r\n", b"\n")
            archive.writestr("GateGuard/" + name, data)
            checksums.append(f"{hashlib.sha256(data).hexdigest()}  {name}\n")
        archive.writestr("GateGuard/SHA256SUMS", "".join(checksums))
    return {"output": str(output), "files": len(checksums), "bytes": output.stat().st_size,
            "sha256": hashlib.sha256(output.read_bytes()).hexdigest()}


if __name__ == "__main__":
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    print(json.dumps(package(parser.parse_args().out), ensure_ascii=False, indent=2))
