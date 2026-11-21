"""Download verified official base images into a Docker-load archive without Docker.

Reads Resolve-BaseImages.py evidence, checks registry manifests and every blob,
then hashes uncompressed layer bytes against the image config's rootfs.diff_ids.
Layer tar members are never extracted. This is a base-image transport utility,
not the application release packager (which uses .NET GZipStream).
"""

import argparse
import gzip
import hashlib
import json
import shutil
import sys
import tarfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REGISTRY = "https://registry-1.docker.io"
MAX_BLOB_BYTES = 512 * 1024 * 1024
MAX_LAYER_BYTES = 1024 * 1024 * 1024
MAX_JSON_BYTES = 4 * 1024 * 1024
REPOSITORIES = {"docker.io/library/python": "python", "docker.io/library/nginx": "nginx"}
MANIFEST_ACCEPT = (
    "application/vnd.oci.image.manifest.v1+json, "
    "application/vnd.docker.distribution.manifest.v2+json"
)


def checked_digest(value: Any) -> str:
    if (
        not isinstance(value, str)
        or not value.startswith("sha256:")
        or len(value) != 71
        or any(character not in "0123456789abcdef" for character in value[7:])
    ):
        raise ValueError("Only lowercase SHA-256 digests are supported")
    return value


def file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest()


def checked_directory(path: Path) -> Path:
    boundary = (PROJECT_ROOT / ".artifacts").resolve()
    if not boundary.is_relative_to(PROJECT_ROOT):
        raise ValueError("Artifact boundary resolves outside the project")
    if not path.resolve().is_relative_to(boundary):
        raise ValueError("Base-image outputs must be inside project/.artifacts")
    path.mkdir(parents=True, exist_ok=True)
    for item in [path, *path.parents]:
        if item == PROJECT_ROOT:
            break
        if item.is_symlink() or item.is_junction():
            raise ValueError("Base-image outputs may not traverse directory links")
    return path.resolve()


def get_json(
    client: httpx.Client, url: str, headers: dict[str, str] | None = None
) -> tuple[dict[str, Any], bytes, httpx.Headers]:
    with client.stream("GET", url, headers=headers) as response:
        response.raise_for_status()
        content = bytearray()
        for chunk in response.iter_bytes():
            content.extend(chunk)
            if len(content) > MAX_JSON_BYTES:
                raise ValueError("Registry JSON is too large")
        payload = json.loads(content)
        if not isinstance(payload, dict):
            raise ValueError("Registry JSON must be an object")
        return payload, bytes(content), response.headers


def download_blob(
    client: httpx.Client,
    repository: str,
    token: str,
    digest: str,
    expected_size: int,
    cache: Path,
) -> Path:
    digest = checked_digest(digest)
    if not isinstance(expected_size, int) or not 0 <= expected_size <= MAX_BLOB_BYTES:
        raise ValueError("Registry blob size exceeds the allowed bound")
    destination = cache / digest[7:]
    if destination.exists():
        if destination.is_symlink() or not destination.is_file():
            raise ValueError("Cached blob is not an ordinary file")
        if destination.stat().st_size != expected_size or file_digest(destination) != digest:
            raise ValueError(
                "Cached blob failed size/digest validation; preserve it for inspection"
            )
        return destination
    partial = cache / f"{digest[7:]}.{uuid.uuid4().hex}.partial"
    print(f"Fetching {repository} blob {digest[7:19]} ({expected_size} bytes)", flush=True)
    hasher = hashlib.sha256()
    count = 0
    # httpx removes Authorization when redirecting to the registry's CDN host.
    # Each redirected blob is still verified against its official content hash.
    with client.stream(
        "GET",
        f"{REGISTRY}/v2/library/{repository}/blobs/{digest}",
        headers={"Authorization": f"Bearer {token}"},
    ) as response:
        response.raise_for_status()
        if response.url.scheme != "https":
            raise ValueError("Registry redirected a blob to a non-HTTPS URL")
        with partial.open("xb") as output:
            for chunk in response.iter_bytes(1024 * 1024):
                count += len(chunk)
                if count > expected_size:
                    raise ValueError("Registry blob exceeded its official size")
                output.write(chunk)
                hasher.update(chunk)
    if count != expected_size or f"sha256:{hasher.hexdigest()}" != digest:
        raise ValueError("Registry blob size or SHA-256 mismatch; partial evidence retained")
    # An existing verified concurrent writer is equivalent content. The source
    # has been fully checked and is closed before atomic cache publication.
    partial.replace(destination)
    return destination


def unpack_layer(blob: Path, media_type: str, expected_diff_id: str, directory: Path) -> Path:
    expected_diff_id = checked_digest(expected_diff_id)
    destination = directory / f"{expected_diff_id[7:]}.tar"
    if destination.exists():
        if destination.is_symlink() or file_digest(destination) != expected_diff_id:
            raise ValueError("Previously decoded layer failed diff_id validation")
        return destination
    if media_type in {
        "application/vnd.oci.image.layer.v1.tar+gzip",
        "application/vnd.docker.image.rootfs.diff.tar.gzip",
    }:
        open_layer = gzip.open
    elif media_type == "application/vnd.oci.image.layer.v1.tar":
        open_layer = open
    else:
        raise ValueError(f"Unsupported layer compression: {media_type}")
    partial = directory / f"{expected_diff_id[7:]}.{uuid.uuid4().hex}.partial"
    hasher = hashlib.sha256()
    count = 0
    with open_layer(blob, "rb") as source, partial.open("xb") as output:
        while chunk := source.read(1024 * 1024):
            count += len(chunk)
            if count > MAX_LAYER_BYTES:
                raise ValueError("Decoded layer exceeds its resource bound")
            output.write(chunk)
            hasher.update(chunk)
    if f"sha256:{hasher.hexdigest()}" != expected_diff_id:
        raise ValueError("Decoded layer differs from the official config rootfs.diff_ids")
    partial.replace(destination)
    return destination


def fetch_image(
    client: httpx.Client, evidence: dict[str, Any], cache: Path, run: Path
) -> tuple[dict[str, Any], dict[str, Path]]:
    repository = REPOSITORIES.get(evidence.get("repository"))
    if not repository or evidence.get("platform") != "linux/amd64":
        raise ValueError("Evidence must identify official Python/NGINX linux/amd64 images")
    reference = checked_digest(evidence.get("manifest_digest"))
    token_payload, _, _ = get_json(
        client,
        "https://auth.docker.io/token?service=registry.docker.io"
        f"&scope=repository:library/{repository}:pull",
    )
    token = token_payload.get("token")
    if not isinstance(token, str) or not token:
        raise ValueError("Official registry did not provide a public pull token")
    manifest, raw, headers = get_json(
        client,
        f"{REGISTRY}/v2/library/{repository}/manifests/{reference}",
        {"Authorization": f"Bearer {token}", "Accept": MANIFEST_ACCEPT},
    )
    if (
        f"sha256:{hashlib.sha256(raw).hexdigest()}" != reference
        or headers.get("docker-content-digest") != reference
        or manifest.get("schemaVersion") != 2
    ):
        raise ValueError("Official image manifest does not match the saved digest")
    config_descriptor = manifest.get("config", {})
    config_digest = checked_digest(config_descriptor.get("digest"))
    layers = manifest.get("layers")
    if config_digest != evidence.get("config_digest") or not isinstance(layers, list):
        raise ValueError("Official image manifest differs from the saved config evidence")
    descriptors = [{"digest": layer.get("digest"), "size": layer.get("size")} for layer in layers]
    if descriptors != evidence.get("layers"):
        raise ValueError("Official image layers differ from the saved manifest evidence")
    config_blob = download_blob(
        client, repository, token, config_digest, config_descriptor.get("size"), cache
    )
    if config_blob.stat().st_size > MAX_JSON_BYTES:
        raise ValueError("Image config exceeds its JSON resource bound")
    config = json.loads(config_blob.read_bytes())
    diff_ids = config.get("rootfs", {}).get("diff_ids")
    if (
        config.get("os") != "linux"
        or config.get("architecture") != "amd64"
        or config.get("rootfs", {}).get("type") != "layers"
        or not isinstance(diff_ids, list)
        or len(diff_ids) != len(layers)
    ):
        raise ValueError("Image config platform or root filesystem does not match its manifest")
    config_name = f"{config_digest[7:]}.json"
    files = {config_name: config_blob}
    layer_names = []
    for descriptor, diff_id in zip(layers, diff_ids, strict=True):
        blob = download_blob(
            client, repository, token, descriptor["digest"], descriptor["size"], cache
        )
        decoded = unpack_layer(blob, descriptor.get("mediaType", ""), diff_id, run)
        layer_name = f"{checked_digest(diff_id)[7:]}/layer.tar"
        layer_names.append(layer_name)
        files[layer_name] = decoded
    record = {
        "Config": config_name,
        "RepoTags": [f"fsm-base-{repository}:verified"],
        "Layers": layer_names,
    }
    return record, files


def create_archive(run: Path, manifest: list[dict[str, Any]], files: dict[str, Path]) -> Path:
    manifest_path = run / "manifest.json"
    with manifest_path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(manifest, stream, separators=(",", ":"))
    archive = run / "fsm-verified-base-images.tar.gz"
    # gzip compression here is only for transporting official base image bytes;
    # application release archives continue to use the required .NET helper.
    with tarfile.open(archive, "x:gz", compresslevel=3, format=tarfile.PAX_FORMAT) as bundle:
        bundle.add(manifest_path, arcname="manifest.json", recursive=False)
        for archive_name, source in files.items():
            bundle.add(source, arcname=archive_name, recursive=False)
    return archive


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", default=".artifacts/base-images-official.json")
    arguments = parser.parse_args()
    run = None
    try:
        evidence_path = Path(arguments.evidence)
        if not evidence_path.is_absolute():
            evidence_path = PROJECT_ROOT / evidence_path
        evidence_path = evidence_path.resolve()
        if not evidence_path.is_relative_to(PROJECT_ROOT / ".artifacts"):
            raise ValueError("Evidence must be inside project/.artifacts")
        evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
        images = evidence.get("images")
        if not isinstance(images, list) or sorted(
            image.get("repository", "") for image in images
        ) != sorted(REPOSITORIES):
            raise ValueError("Evidence must contain exactly official Python and NGINX")
        base = checked_directory(PROJECT_ROOT / ".artifacts" / "base-images")
        cache = checked_directory(base / "blobs")
        run = checked_directory(
            base / (datetime.now(UTC).strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8])
        )
        print(f"Base-image transport evidence: {run}", flush=True)
        shutil.copyfile(evidence_path, run / "source-evidence.json")
        records = []
        files = {}
        with httpx.Client(
            timeout=httpx.Timeout(120, connect=30),
            follow_redirects=True,
            max_redirects=5,
            headers={"User-Agent": "fsm-base-image-transport/1", "Accept-Encoding": "identity"},
        ) as client:
            for image in images:
                record, image_files = fetch_image(client, image, cache, run)
                records.append(record)
                files.update(image_files)
        archive = create_archive(run, records, files)
        digest = file_digest(archive)[7:]
        (run / (archive.name + ".sha256")).write_text(
            f"{digest}  {archive.name}\n", encoding="utf-8"
        )
        metadata = {
            "archive": str(archive),
            "archive_sha256": digest,
            "archive_bytes": archive.stat().st_size,
            "source_evidence_sha256": file_digest(evidence_path)[7:],
            "platform": "linux/amd64",
            "docker_used": False,
            "docker_load_verified": False,
            "images": [
                {
                    "tag": record["RepoTags"][0],
                    "expected_image_id": "sha256:" + record["Config"][:-5],
                }
                for record in records
            ],
        }
        (run / "transport.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(metadata, indent=2), flush=True)
        return 0
    except (httpx.HTTPError, ValueError, OSError, EOFError) as exc:
        reason = type(exc).__name__ if isinstance(exc, httpx.HTTPError) else str(exc)
        print(f"Base-image transport failed: {reason}; retained evidence: {run}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
