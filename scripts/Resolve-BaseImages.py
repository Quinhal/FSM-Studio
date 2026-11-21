"""Resolve official Docker Hub image digests without Docker or layer downloads.

Run from a PowerShell session initialized by scripts/Enter-Dev.ps1:
    uv run --locked python scripts/Resolve-BaseImages.py

Only Docker Hub's public token service and registry manifests are requested.
The response is useful for checking a mirror against the official amd64 image.
"""

import argparse
import hashlib
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
REGISTRY = "https://registry-1.docker.io"
TOKEN_ENDPOINT = "https://auth.docker.io/token"
ACCEPT = ", ".join(
    [
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    ]
)
DIGEST = re.compile(r"sha256:[a-f0-9]{64}\Z")
MAX_JSON_BYTES = 4 * 1024 * 1024
IMAGES = {"python": "3.12-slim-bookworm", "nginx": "stable-alpine"}


def get_json(
    client: httpx.Client, url: str, *, headers: dict[str, str] | None = None
) -> tuple[dict[str, Any], bytes, httpx.Headers]:
    with client.stream("GET", url, headers=headers) as response:
        response.raise_for_status()
        body = bytearray()
        for chunk in response.iter_bytes():
            body.extend(chunk)
            if len(body) > MAX_JSON_BYTES:
                raise ValueError("Registry JSON exceeds the allowed manifest size")
        document = json.loads(body)
        if not isinstance(document, dict):
            raise ValueError("Registry response is not a JSON object")
        return document, bytes(body), response.headers


def fetch_manifest(
    client: httpx.Client, repository: str, reference: str, token: str
) -> tuple[dict[str, Any], str]:
    document, raw, headers = get_json(
        client,
        f"{REGISTRY}/v2/library/{repository}/manifests/{reference}",
        headers={"Accept": ACCEPT, "Authorization": f"Bearer {token}"},
    )
    actual_digest = f"sha256:{hashlib.sha256(raw).hexdigest()}"
    reported = headers.get("docker-content-digest")
    if reported != actual_digest:
        raise ValueError("Official manifest content digest does not match response bytes")
    if reference.startswith("sha256:") and actual_digest != reference:
        raise ValueError("Official child manifest differs from its advertised digest")
    if document.get("schemaVersion") != 2:
        raise ValueError("Only schema version 2 image manifests are supported")
    return document, actual_digest


def resolve_image(client: httpx.Client, repository: str, tag: str) -> dict[str, Any]:
    token_response, _, _ = get_json(
        client,
        f"{TOKEN_ENDPOINT}?service=registry.docker.io&scope=repository:library/{repository}:pull",
    )
    token = token_response.get("token")
    if not isinstance(token, str) or not token:
        raise ValueError("Docker Hub did not provide a public pull token")
    index, index_digest = fetch_manifest(client, repository, tag, token)
    manifests = index.get("manifests")
    if not isinstance(manifests, list):
        # Without an index the architecture would require fetching a config
        # blob; refuse rather than guess, since this script is manifest-only.
        raise ValueError("Expected an official multi-platform manifest index")
    matches = [
        item
        for item in manifests
        if isinstance(item, dict)
        and isinstance(item.get("platform"), dict)
        and item["platform"].get("os") == "linux"
        and item["platform"].get("architecture") == "amd64"
        and item["platform"].get("variant", "") in {"", "v1"}
    ]
    if len(matches) != 1 or not DIGEST.fullmatch(str(matches[0].get("digest", ""))):
        raise ValueError("Official index must contain exactly one linux/amd64 image")
    manifest, manifest_digest = fetch_manifest(client, repository, matches[0]["digest"], token)
    config_digest = manifest.get("config", {}).get("digest", "")
    layers = manifest.get("layers")
    if not DIGEST.fullmatch(config_digest) or not isinstance(layers, list):
        raise ValueError("Official image manifest has invalid config/layers")
    if any(
        not isinstance(layer, dict)
        or not DIGEST.fullmatch(str(layer.get("digest", "")))
        or not isinstance(layer.get("size"), int)
        or layer["size"] < 0
        for layer in layers
    ):
        raise ValueError("Official image manifest has invalid layer metadata")
    return {
        "repository": f"docker.io/library/{repository}",
        "tag": tag,
        "platform": "linux/amd64",
        "index_digest": index_digest,
        "manifest_digest": manifest_digest,
        "config_digest": config_digest,
        "pinned_reference": f"docker.io/library/{repository}@{manifest_digest}",
        "layers": [{"digest": layer["digest"], "size": layer["size"]} for layer in layers],
        "compressed_layer_bytes": sum(layer["size"] for layer in layers),
    }


def output_path(raw_path: str) -> Path:
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = PROJECT_ROOT / candidate
    candidate = candidate.resolve()
    boundary = (PROJECT_ROOT / ".artifacts").resolve()
    if not boundary.is_relative_to(PROJECT_ROOT) or not candidate.is_relative_to(boundary):
        raise ValueError("Output must be within the project's .artifacts directory")
    if candidate == boundary or candidate.exists():
        raise ValueError("Output must be a new file; existing evidence is never overwritten")
    candidate.parent.mkdir(parents=True, exist_ok=True)
    return candidate


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", help="New JSON evidence file under project/.artifacts")
    arguments = parser.parse_args()
    try:
        destination = output_path(arguments.output) if arguments.output else None
        # Respect the caller's process proxy configuration; no insecure TLS or
        # hidden fallback mirrors are used and bearer tokens are never printed.
        with httpx.Client(
            timeout=httpx.Timeout(30, connect=15),
            follow_redirects=False,
            headers={"User-Agent": "fsm-release-manifest-verifier/1"},
        ) as client:
            resolved = [
                resolve_image(client, repository, tag) for repository, tag in IMAGES.items()
            ]
        evidence = {
            "resolved_at": datetime.now(UTC).isoformat(),
            "source": "Official Docker Hub registry manifests",
            "docker_used": False,
            "layers_downloaded": False,
            "images": resolved,
        }
        rendered = json.dumps(evidence, ensure_ascii=False, indent=2)
        if destination:
            with destination.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(rendered + "\n")
        print(rendered)
        return 0
    except (httpx.HTTPError, ValueError, OSError) as exc:
        # Do not emit request headers, tokens or caller proxy details.
        if isinstance(exc, httpx.HTTPStatusError):
            reason = f"official registry HTTP {exc.response.status_code}"
        elif isinstance(exc, httpx.HTTPError):
            reason = type(exc).__name__
        else:
            reason = str(exc)
        print(f"Manifest resolution failed: {reason}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
