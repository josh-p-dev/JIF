"""Tests for portable .jifpack export and import."""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from jif.packs_exchange import (
    MANIFEST_NAME,
    SCHEMA_VERSION,
    export_jifpack,
    import_jifpack,
)
from jif.stores.base import ReactionClip, StorePermissionError, StorePermissions
from jif.stores.local_folder import LocalReactionStore


class _NoIndexStore:
    store_id = "ephemeral_remote"
    permissions = StorePermissions(
        can_index=False,
        can_reorder=False,
        can_mix=False,
        can_ai_infer=False,
        requires_attribution=True,
        privacy_class="remote_restricted",
    )

    def search(self, query: str, *, limit: int = 20, offline: bool = False) -> list[ReactionClip]:
        return []


def _make_sample_gif(path: Path, payload: bytes = b"GIF89a-sample-bytes") -> str:
    path.write_bytes(payload)
    return hashlib.sha256(payload).hexdigest()


def test_round_trip_export_import_and_fts5_search(tmp_path: Path) -> None:
    media_file = tmp_path / "source" / "applause.gif"
    media_file.parent.mkdir(parents=True)
    expected_sha = _make_sample_gif(media_file)

    clip = ReactionClip(
        clip_id="local-applause-1",
        store_id="local",
        title="Standing Ovation",
        url_or_path=str(media_file),
        tags=("applause", "clapping", "bravo"),
        description="Audience giving a standing ovation",
        attribution="CC0 Creator",
        metadata={
            "license": "CC0-1.0",
            "taste": "secret-taste-profile",
            "persona": "private-persona",
            "session_id": "sess-123",
            "local_only": True,
            "nested": {"taste": "nested-secret", "safe": "ok"},
        },
    )

    pack_zip = tmp_path / "packs" / "cheers.jifpack"
    export_res = export_jifpack(
        [clip],
        pack_zip,
        pack_name="Cheers Pack",
        description="Celebratory reactions",
    )
    assert export_res["schema_version"] == SCHEMA_VERSION
    assert export_res["clip_count"] == 1
    assert pack_zip.is_file()

    # Private keys must be stripped from manifest
    with zipfile.ZipFile(pack_zip, "r") as zf:
        manifest = json.loads(zf.read(MANIFEST_NAME).decode("utf-8"))
    manifest_clip = manifest["clips"][0]
    assert manifest_clip["sha256"] == expected_sha
    assert manifest_clip["license"] == "CC0-1.0"
    for key in ("taste", "persona", "session_id", "local_only"):
        assert key not in manifest_clip["metadata"]
    assert "taste" not in manifest_clip["metadata"]["nested"]
    assert manifest_clip["metadata"]["nested"]["safe"] == "ok"

    # Import into fresh LocalReactionStore
    dest_dir = tmp_path / "imported"
    store = LocalReactionStore(":memory:")
    try:
        import_res = import_jifpack(pack_zip, dest_dir, store=store)
        assert import_res["pack_name"] == "Cheers Pack"
        assert len(import_res["imported"]) == 1

        extracted = dest_dir / "media" / "applause.gif"
        sidecar_path = extracted.with_suffix(".json")
        assert extracted.is_file()
        assert sidecar_path.is_file()

        sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
        for key in ("taste", "persona", "session_id", "local_only"):
            assert key not in sidecar
            assert key not in sidecar["metadata"]

        hits = store.search("ovation")
        assert len(hits) == 1
        assert hits[0].clip_id == "local-applause-1"
    finally:
        store.close()


@pytest.mark.parametrize(
    "bad_member",
    [
        "../evil.gif",
        "media/../../evil.gif",
        "/etc/passwd",
        "\\windows\\system32\\evil.dll",
        "C:\\Users\\evil.gif",
        "C:/Users/evil.gif",
    ],
)
def test_import_rejects_zip_slip(tmp_path: Path, bad_member: str) -> None:
    pack_zip = tmp_path / "slip.jifpack"
    with zipfile.ZipFile(pack_zip, "w") as zf:
        zf.writestr(
            MANIFEST_NAME,
            json.dumps(
                {
                    "schema_version": SCHEMA_VERSION,
                    "pack_name": "Evil",
                    "description": "",
                    "clips": [],
                }
            ),
        )
        zf.writestr(bad_member, b"boom")

    with pytest.raises(ValueError):
        import_jifpack(pack_zip, tmp_path / "dest")


def test_import_rejects_sha256_tamper(tmp_path: Path) -> None:
    media_file = tmp_path / "src.gif"
    _make_sample_gif(media_file, b"GIF89a-original")
    clip = ReactionClip(
        clip_id="local-1",
        store_id="local",
        title="Original",
        url_or_path=str(media_file),
    )
    pack_zip = tmp_path / "tampered.jifpack"
    export_jifpack([clip], pack_zip, pack_name="Tamper Test")

    # Rebuild archive with tampered media bytes
    rebuilt = tmp_path / "rebuilt.jifpack"
    with zipfile.ZipFile(pack_zip, "r") as zin, zipfile.ZipFile(rebuilt, "w") as zout:
        for item in zin.infolist():
            if item.filename == "media/src.gif":
                zout.writestr(item.filename, b"GIF89a-TAMPERED")
            else:
                zout.writestr(item.filename, zin.read(item.filename))

    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        import_jifpack(rebuilt, tmp_path / "dest")


def test_export_rejects_giphy_and_can_index_false(tmp_path: Path) -> None:
    media_file = tmp_path / "clip.gif"
    _make_sample_gif(media_file)

    giphy_clip = ReactionClip(
        clip_id="giphy-1",
        store_id="giphy",
        title="Giphy Clip",
        url_or_path=str(media_file),
    )
    with pytest.raises(StorePermissionError):
        export_jifpack([giphy_clip], tmp_path / "g.jifpack", pack_name="Bad")

    no_index_clip = ReactionClip(
        clip_id="rem-1",
        store_id="ephemeral_remote",
        title="Remote Clip",
        url_or_path=str(media_file),
    )
    with pytest.raises(StorePermissionError):
        export_jifpack(
            [no_index_clip],
            tmp_path / "r.jifpack",
            pack_name="Bad",
            store_by_id={"ephemeral_remote": _NoIndexStore()},
        )

    meta_blocked = ReactionClip(
        clip_id="meta-1",
        store_id="custom",
        title="Meta Blocked",
        url_or_path=str(media_file),
        metadata={"can_index": False},
    )
    with pytest.raises(StorePermissionError):
        export_jifpack([meta_blocked], tmp_path / "m.jifpack", pack_name="Bad")
