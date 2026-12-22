"""Check that skopeo works in the image without the CNI plugins."""

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.image,
    # CI runners have their own skopeo, installed with the CNI plugins.
    pytest.mark.skipif(
        not Path("/usr/local/lib/exoshell").is_dir(), reason="Not in the base image"
    ),
]


def add_blob(layout: Path, content: bytes) -> dict[str, object]:
    digest = hashlib.sha256(content).hexdigest()
    (layout / "blobs/sha256" / digest).write_bytes(content)
    return {"digest": f"sha256:{digest}", "size": len(content)}


def test_skopeo_copies_and_inspects_an_image(tmp_path: Path) -> None:
    assert not Path("/usr/lib/cni").exists()
    source = tmp_path / "source"
    (source / "blobs/sha256").mkdir(parents=True)
    (source / "oci-layout").write_text('{"imageLayoutVersion": "1.0.0"}')
    config = {
        "architecture": "amd64",
        "os": "linux",
        "rootfs": {"type": "layers", "diff_ids": []},
    }
    manifest = {
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.manifest.v1+json",
        "config": {
            "mediaType": "application/vnd.oci.image.config.v1+json",
            **add_blob(source, json.dumps(config).encode()),
        },
        "layers": [],
    }
    entry = {
        "mediaType": manifest["mediaType"],
        **add_blob(source, json.dumps(manifest).encode()),
        "annotations": {"org.opencontainers.image.ref.name": "test"},
    }
    (source / "index.json").write_text(
        json.dumps({"schemaVersion": 2, "manifests": [entry]})
    )
    target = f"oci:{tmp_path / 'target'}:test"

    subprocess.run(["skopeo", "copy", f"oci:{source}:test", target], check=True)
    result = subprocess.run(
        ["skopeo", "inspect", "--format", "{{.Digest}}", target],
        check=True,
        capture_output=True,
        text=True,
    )

    assert result.stdout.strip() == entry["digest"]
