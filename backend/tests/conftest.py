"""Isolated test files under the workspace, with inherited Windows sandbox ACLs."""

import shutil
from pathlib import Path
from uuid import uuid4

import pytest


@pytest.fixture
def tmp_path():
    # pytest's mode=0700 changes Windows ACLs and denies the sandbox token access.
    # Default mkdir permissions inherit the workspace ACL; no global ACL changes.
    root = (Path(__file__).resolve().parents[2] / ".tmp" / "test-data").resolve()
    root.mkdir(parents=True, exist_ok=True)
    directory = root / uuid4().hex
    directory.mkdir()
    try:
        yield directory
    finally:
        resolved = directory.resolve()
        if resolved.parent != root:
            raise RuntimeError("Refusing to clean a test path outside the workspace test root")
        shutil.rmtree(resolved)
