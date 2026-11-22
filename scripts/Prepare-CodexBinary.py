"""Prepare the pinned official Linux/amd64 Codex executable without local Docker."""

import base64
import hashlib
import json
import shutil
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.171.0-linux-x64"
INTEGRITY = (
    "l66NZkQgdk2C3pbcfULDz42yEUB581MVA6I+Y43Wp4OIqEy73HCdmZ0GTjeAHY2ycuH4N00d9VsLrwT1jxshTw=="
)


def download_package(package: Path) -> None:
    url = f"https://registry.npmjs.org/@openai/codex/-/codex-{VERSION}.tgz"
    with httpx.Client(timeout=120, trust_env=False) as client:
        with client.stream("GET", url, headers={"Range": "bytes=0-0"}) as response:
            response.raise_for_status()
            if response.status_code != 206:
                raise ValueError("Registry must support range downloads")
            total = int(response.headers["content-range"].split("/")[-1])
        if total > 512 * 1024**2:
            raise ValueError("Codex package exceeds size budget")
        pieces = package.parent / "codex-download-pieces"
        pieces.mkdir(exist_ok=True)
        count = 8
        size = (total + count - 1) // count

        def fetch(index):
            start = index * size
            end = min(total - 1, start + size - 1)
            path = pieces / f"{index}.part"
            if path.exists():
                if path.is_symlink() or path.stat().st_size != end - start + 1:
                    raise ValueError("Incomplete cached piece; inspect before retry")
                return path
            with client.stream("GET", url, headers={"Range": f"bytes={start}-{end}"}) as response:
                response.raise_for_status()
                if (
                    response.status_code != 206
                    or response.headers.get("content-range") != f"bytes {start}-{end}/{total}"
                ):
                    raise ValueError("Registry range mismatch")
                with path.open("xb") as file:
                    received = 0
                    for chunk in response.iter_bytes(1024 * 1024):
                        received += len(chunk)
                        if received > end - start + 1:
                            raise ValueError("Range exceeded expected length")
                        file.write(chunk)
                    if received != end - start + 1:
                        raise ValueError("Incomplete registry range")
            print(f"Codex download piece {index + 1}/{count} complete", flush=True)
            return path

        with ThreadPoolExecutor(max_workers=count) as executor:
            paths = list(executor.map(fetch, range(count)))
        with package.open("xb") as output:
            for path in paths:
                with path.open("rb") as source:
                    shutil.copyfileobj(source, output, 1024 * 1024)


def main() -> None:
    output = ROOT / ".artifacts/release-inputs/codex"
    package = ROOT / ".cache/codex-linux-0.171.0.tgz"
    for candidate in (output, package):
        for path in (candidate, *candidate.parents):
            if path == ROOT:
                break
            if path.is_symlink() or path.is_junction():
                raise ValueError("Codex input/cache paths must not traverse links")
    output.mkdir(parents=True, exist_ok=True)
    if not package.exists():
        download_package(package)
    with package.open("rb") as file:
        actual = base64.b64encode(hashlib.file_digest(file, "sha512").digest()).decode()
    if actual != INTEGRITY:
        raise ValueError("Codex package integrity mismatch")
    target = output / "codex"
    if target.exists():
        raise ValueError("Prepared binary already exists; inspect before replacing")
    with tarfile.open(package, "r:gz") as archive:
        matches = [
            member
            for member in archive.getmembers()
            if member.isfile()
            and member.name == "package/vendor/x86_64-unknown-linux-musl/bin/codex"
        ]
        if len(matches) != 1 or matches[0].size > 384 * 1024**2:
            raise ValueError("Expected exactly one bounded Linux/amd64 executable")
        with archive.extractfile(matches[0]) as source, target.open("xb") as file:
            shutil.copyfileobj(source, file, 1024 * 1024)
    with target.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    metadata = {
        "version": VERSION,
        "package_sha512": INTEGRITY,
        "binary_sha256": digest,
        "binary_bytes": target.stat().st_size,
        "source": "https://registry.npmjs.org/@openai/codex",
    }
    (output / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(json.dumps(metadata))


if __name__ == "__main__":
    main()
