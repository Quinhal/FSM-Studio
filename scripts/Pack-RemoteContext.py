"""Package explicit deployment inputs; never include local settings or credentials."""

import hashlib
import json
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def safe_source(path: Path) -> bool:
    return (
        path.is_file()
        and not path.is_symlink()
        and "__pycache__" not in path.parts
        and not path.name.startswith(".env")
        and path.suffix in {".py", ".md", ".txt"}
    )


def safe_input(name: str) -> bool:
    path = Path(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name:
        return False
    return (
        name in {"requirements.txt", "codex/codex", "codex/metadata.json"}
        or (len(path.parts) == 2 and path.parts[0] == "wheels" and path.suffix == ".whl")
        or (
            len(path.parts) >= 2
            and path.parts[0] == "web"
            and path.suffix in {".html", ".js", ".css", ".svg", ".png", ".ico", ".woff2"}
            and not any(part.startswith(".") for part in path.parts)
        )
    )


def main() -> None:
    inputs = ROOT / ".artifacts/release-inputs"
    manifest = json.loads((inputs / "manifest.json").read_text(encoding="utf-8"))
    if (
        manifest["source_lock_sha256"]
        != hashlib.sha256((ROOT / "uv.lock").read_bytes()).hexdigest()
    ):
        raise ValueError("Dependency lock changed after input preparation")
    if (
        manifest["frontend_lock_sha256"]
        != hashlib.sha256((ROOT / "frontend/package-lock.json").read_bytes()).hexdigest()
    ):
        raise ValueError("Frontend lock changed after input preparation")
    paths = [ROOT / name for name in ("Dockerfile.remote", ".dockerignore", "docker-compose.yml")]
    paths.append(ROOT / "backend/__init__.py")
    paths.extend(path for path in (ROOT / "backend/app").rglob("*") if safe_source(path))
    paths.extend(
        path for path in (ROOT / "deploy").iterdir() if path.suffix in {".sh", ".py", ".conf"}
    )
    for item in manifest["files"]:
        if not safe_input(item["path"]):
            raise ValueError("Release manifest contains a non-build input")
        path = inputs / item["path"]
        if not path.resolve().is_relative_to(inputs.resolve()) or path.is_symlink():
            raise ValueError("Unsafe release manifest path")
        if hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
            raise ValueError("Release input changed: " + item["path"])
        paths.append(path)
    paths.append(inputs / "manifest.json")
    output = ROOT / ".artifacts/remote-context.tar.gz"
    with output.open("xb") as file, tarfile.open(fileobj=file, mode="w:gz") as archive:
        for path in sorted(set(paths)):
            if not path.resolve().is_relative_to(ROOT) or path.is_symlink():
                raise ValueError("Unsafe context path")
            info = archive.gettarinfo(str(path), arcname=path.relative_to(ROOT).as_posix())
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mode = 0o644
            with path.open("rb") as source:
                archive.addfile(info, source)
    print(
        json.dumps(
            {
                "archive": str(output),
                "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
                "files": len(paths),
            }
        )
    )


if __name__ == "__main__":
    main()
