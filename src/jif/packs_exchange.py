"""Portable .jifpack archive export and import with fail-closed security."""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from jif.stores.base import (
    PermissionedStore,
    ReactionClip,
    StorePermissionError,
    assert_store_allows,
)
from jif.stores.local_folder import LocalReactionStore

SCHEMA_VERSION = "jifpack.v1"
MANIFEST_NAME = "jifpack.manifest.json"
MEDIA_PREFIX = "media/"

PRIVATE_KEYS = frozenset({"taste", "persona", "session_id", "local_only"})

_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def _strip_private_keys(value: Any) -> Any:
    """Recursively remove private/personal keys from metadata mappings."""
    if isinstance(value, Mapping):
        return {
            k: _strip_private_keys(v)
            for k, v in value.items()
            if str(k) not in PRIVATE_KEYS
        }
    if isinstance(value, list):
        return [_strip_private_keys(item) for item in value]
    if isinstance(value, tuple):
        return [_strip_private_keys(item) for item in value]
    return value


def _validate_archive_member_path(member_name: str, dest_root: Path) -> Path:
    """Validate a zip member name against zip-slip and return the resolved target path."""
    if not member_name or "\x00" in member_name:
        raise ValueError(f"Unsafe archive path: {member_name!r}")
    if member_name.startswith("/") or member_name.startswith("\\"):
        raise ValueError(f"Absolute path forbidden in archive: {member_name!r}")
    if _WINDOWS_DRIVE_RE.match(member_name):
        raise ValueError(f"Drive-letter path forbidden in archive: {member_name!r}")

    normalized = member_name.replace("\\", "/")
    parts = normalized.split("/")
    if any(part == ".." for part in parts):
        raise ValueError(f"Path traversal forbidden in archive: {member_name!r}")

    dest_resolved = dest_root.resolve()
    target = (dest_resolved / normalized).resolve()
    try:
        target.relative_to(dest_resolved)
    except ValueError as exc:
        raise ValueError(f"Archive path escapes destination: {member_name!r}") from exc
    return target


def _check_clip_export_allowed(
    clip: ReactionClip,
    store_by_id: Mapping[str, PermissionedStore | Any] | None,
) -> None:
    """Fail closed for GIPHY clips or stores/clips where can_index is not True."""
    if "giphy" in clip.store_id.lower():
        raise StorePermissionError(
            f"Refusing to export GIPHY clip {clip.clip_id!r} (store_id={clip.store_id!r})"
        )
    if store_by_id is not None and clip.store_id in store_by_id:
        assert_store_allows(store_by_id[clip.store_id], "can_index")
    elif clip.metadata.get("can_index") is False:
        raise StorePermissionError(
            f"Refusing to export clip {clip.clip_id!r} with metadata can_index=False"
        )


def export_jifpack(
    clips: Sequence[ReactionClip],
    output_zip: Path,
    *,
    pack_name: str,
    description: str = "",
    store_by_id: Mapping[str, PermissionedStore | Any] | None = None,
) -> dict[str, Any]:
    """Export local reaction clips into a portable ``.jifpack`` zip archive."""
    output_path = Path(output_zip)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    manifest_clips: list[dict[str, Any]] = []
    media_entries: list[tuple[str, bytes]] = []
    used_filenames: set[str] = set()

    for clip in clips:
        _check_clip_export_allowed(clip, store_by_id)

        source_path = Path(clip.url_or_path)
        if not source_path.is_file():
            raise FileNotFoundError(f"Clip media file not found: {source_path}")

        raw_bytes = source_path.read_bytes()
        sha256 = hashlib.sha256(raw_bytes).hexdigest()

        filename = source_path.name
        if filename in used_filenames:
            filename = f"{source_path.stem}_{sha256[:8]}{source_path.suffix}"
        used_filenames.add(filename)

        sanitized_meta = _strip_private_keys(dict(clip.metadata))
        license_str = str(sanitized_meta.get("license", ""))

        entry: dict[str, Any] = {
            "clip_id": clip.clip_id,
            "filename": filename,
            "sha256": sha256,
            "title": clip.title,
            "tags": list(clip.tags),
            "description": clip.description,
            "attribution": clip.attribution,
            "license": license_str,
        }
        if sanitized_meta:
            entry["metadata"] = sanitized_meta

        manifest_clips.append(entry)
        media_entries.append((f"{MEDIA_PREFIX}{filename}", raw_bytes))

    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "pack_name": pack_name,
        "description": description,
        "clips": manifest_clips,
    }

    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(MANIFEST_NAME, json.dumps(manifest, indent=2, sort_keys=True))
        for arcname, raw_bytes in media_entries:
            zf.writestr(arcname, raw_bytes)

    return {
        "schema_version": SCHEMA_VERSION,
        "pack_name": pack_name,
        "output_zip": str(output_path),
        "clip_count": len(manifest_clips),
        "manifest": manifest,
    }


def import_jifpack(
    pack_zip: Path,
    dest_dir: Path,
    *,
    store: LocalReactionStore | None = None,
) -> dict[str, Any]:
    """Import and verify a ``.jifpack`` archive into ``dest_dir`` (and optional store)."""
    zip_path = Path(pack_zip)
    dest_root = Path(dest_dir)
    dest_root.mkdir(parents=True, exist_ok=True)

    imported: list[ReactionClip] = []

    with zipfile.ZipFile(zip_path, "r") as zf:
        member_names = zf.namelist()
        for member in member_names:
            _validate_archive_member_path(member, dest_root)

        if MANIFEST_NAME not in member_names:
            raise ValueError(f"Archive missing required {MANIFEST_NAME}")

        try:
            manifest = json.loads(zf.read(MANIFEST_NAME).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid JSON in {MANIFEST_NAME}") from exc

        if not isinstance(manifest, dict):
            raise ValueError(f"{MANIFEST_NAME} must be a JSON object")
        if manifest.get("schema_version") != SCHEMA_VERSION:
            raise ValueError(
                f"Unsupported jifpack schema_version: {manifest.get('schema_version')!r}"
            )

        clips_raw = manifest.get("clips")
        if not isinstance(clips_raw, list):
            raise ValueError(f"{MANIFEST_NAME} 'clips' field must be a list")

        member_set = set(member_names)
        for entry in clips_raw:
            if not isinstance(entry, dict):
                raise ValueError("Manifest clip entry must be a JSON object")

            filename = str(entry.get("filename", ""))
            expected_sha = str(entry.get("sha256", ""))
            arcname = f"{MEDIA_PREFIX}{filename}"

            target_path = _validate_archive_member_path(arcname, dest_root)
            if arcname not in member_set:
                raise ValueError(f"Manifest references missing media file: {arcname}")

            raw_bytes = zf.read(arcname)
            actual_sha = hashlib.sha256(raw_bytes).hexdigest()
            if actual_sha != expected_sha:
                raise ValueError(
                    f"SHA-256 mismatch for {arcname}: expected {expected_sha}, got {actual_sha}"
                )

            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_bytes(raw_bytes)

            sanitized_meta = _strip_private_keys(entry.get("metadata", {}))
            if not isinstance(sanitized_meta, dict):
                sanitized_meta = {}
            sanitized_meta["sha256"] = actual_sha
            if "license" in entry:
                sanitized_meta["license"] = str(entry.get("license", ""))

            sidecar = {
                "clip_id": str(entry.get("clip_id", f"local-{actual_sha[:16]}")),
                "title": str(entry.get("title", target_path.stem)),
                "tags": [str(t) for t in entry.get("tags", [])],
                "description": str(entry.get("description", "")),
                "attribution": entry.get("attribution"),
                "license": str(entry.get("license", "")),
                "sha256": actual_sha,
                "metadata": sanitized_meta,
            }
            sidecar_path = target_path.with_suffix(".json")
            sidecar_path.write_text(
                json.dumps(sidecar, indent=2, sort_keys=True),
                encoding="utf-8",
            )

            clip = ReactionClip(
                clip_id=sidecar["clip_id"],
                store_id=store.store_id if store is not None else "local",
                title=sidecar["title"],
                url_or_path=str(target_path.resolve()),
                tags=tuple(sidecar["tags"]),
                description=sidecar["description"],
                attribution=sidecar["attribution"],
                metadata=sanitized_meta,
            )
            if store is not None:
                store.add_clip(clip)
            imported.append(clip)

    return {
        "schema_version": SCHEMA_VERSION,
        "pack_name": str(manifest.get("pack_name", "")),
        "dest_dir": str(dest_root),
        "imported": imported,
        "manifest": manifest,
    }
