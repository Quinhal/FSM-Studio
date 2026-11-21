"""Offline checks for manifest/blob verification and safe Docker archive creation."""

import gzip
import hashlib
import importlib.util
import io
import json
import tarfile
from pathlib import Path

import httpx
import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "Fetch-BaseImages.py"
SPEC = importlib.util.spec_from_file_location("fetch_base_images", SCRIPT)
assert SPEC and SPEC.loader
transport = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(transport)


def digest(content: bytes) -> str:
    return "sha256:" + hashlib.sha256(content).hexdigest()


def fixture_image():
    layer_buffer = io.BytesIO()
    with tarfile.open(fileobj=layer_buffer, mode="w") as layer:
        # Deliberately unsafe layer member: this utility must never extract it.
        member = tarfile.TarInfo("../../must-not-extract")
        member.size = 3
        layer.addfile(member, io.BytesIO(b"abc"))
    uncompressed = layer_buffer.getvalue()
    blob = gzip.compress(uncompressed, mtime=0)
    config = json.dumps(
        {
            "os": "linux",
            "architecture": "amd64",
            "rootfs": {"type": "layers", "diff_ids": [digest(uncompressed)]},
        }
    ).encode()
    manifest = json.dumps(
        {
            "schemaVersion": 2,
            "config": {"digest": digest(config), "size": len(config)},
            "layers": [
                {
                    "digest": digest(blob),
                    "size": len(blob),
                    "mediaType": "application/vnd.oci.image.layer.v1.tar+gzip",
                }
            ],
        }
    ).encode()
    evidence = {
        "repository": "docker.io/library/python",
        "platform": "linux/amd64",
        "manifest_digest": digest(manifest),
        "config_digest": digest(config),
        "layers": [{"digest": digest(blob), "size": len(blob)}],
    }
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.host == "auth.docker.io":
            return httpx.Response(200, json={"token": "fixture"})
        assert request.headers["Authorization"] == "Bearer fixture"
        if "/manifests/" in request.url.path:
            return httpx.Response(
                200, content=manifest, headers={"Docker-Content-Digest": digest(manifest)}
            )
        content = config if request.url.path.endswith(digest(config)) else blob
        return httpx.Response(200, content=content)

    return evidence, handler, uncompressed, blob, calls


def test_archive_preserves_config_and_layers_without_extracting(tmp_path):
    cache = tmp_path / "cache"
    run = tmp_path / "run"
    cache.mkdir()
    run.mkdir()
    evidence, handler, uncompressed, _, calls = fixture_image()
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        record, files = transport.fetch_image(client, evidence, cache, run)
    assert record["RepoTags"] == ["fsm-base-python:verified"]
    assert record["Config"] == evidence["config_digest"][7:] + ".json"
    assert record["Layers"] == [digest(uncompressed)[7:] + "/layer.tar"]
    archive = transport.create_archive(run, [record], files)
    with tarfile.open(archive, "r:gz") as bundle:
        manifest_file = bundle.extractfile("manifest.json")
        assert manifest_file is not None
        assert json.load(manifest_file) == [record]
        layer_file = bundle.extractfile(record["Layers"][0])
        assert layer_file is not None and layer_file.read() == uncompressed
        assert set(bundle.getnames()) == {"manifest.json", record["Config"], *record["Layers"]}
    assert not (tmp_path / "must-not-extract").exists()
    assert len(calls) == 4  # Public token, immutable manifest, config, compressed layer.


def test_rejects_corrupt_cached_blob_without_network(tmp_path):
    expected = digest(b"official")
    (tmp_path / expected[7:]).write_bytes(b"modified")
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: pytest.fail("network used"))
    ) as client:
        with pytest.raises(ValueError, match="Cached blob failed"):
            transport.download_blob(client, "python", "fixture", expected, 8, tmp_path)


def test_diff_id_mismatch_leaves_partial_and_no_published_layer(tmp_path):
    _, _, _, blob, _ = fixture_image()
    source = tmp_path / "blob"
    source.write_bytes(blob)
    wrong = "sha256:" + "0" * 64
    with pytest.raises(ValueError, match="rootfs.diff_ids"):
        transport.unpack_layer(
            source, "application/vnd.oci.image.layer.v1.tar+gzip", wrong, tmp_path
        )
    assert not (tmp_path / (wrong[7:] + ".tar")).exists()
    assert len(list(tmp_path.glob("*.partial"))) == 1


def test_blob_digest_mismatch_is_not_published(tmp_path):
    expected = digest(b"official")
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, content=b"tampered"))
    ) as client:
        with pytest.raises(ValueError, match="SHA-256 mismatch"):
            transport.download_blob(client, "python", "fixture", expected, 8, tmp_path)
    assert not (tmp_path / expected[7:]).exists()
    assert len(list(tmp_path.glob("*.partial"))) == 1
