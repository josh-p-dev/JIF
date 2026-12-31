"""ReactionStash: save animated GIF/WebP clips from files or URLs into a local stash."""

from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from jif.stores.local_folder import LocalReactionStore

_GIF_MAGICS = (b"GIF87a", b"GIF89a")
_ALLOWED_SCHEMES = frozenset({"http", "https"})
_SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9_-]+")


def detect_animated_media_format(data: bytes) -> str:
    """Detect animated media format from magic bytes.

    Returns ``"gif"`` for GIF87a/GIF89a or ``"webp"`` for RIFF....WEBP.
    Raises ``ValueError`` for empty, HTML, or unrecognized bytes.
    """
    if not data:
        raise ValueError("Empty media payload")
    if data[:6] in _GIF_MAGICS:
        return "gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    raise ValueError("Invalid media magic bytes; expected GIF87a/GIF89a or RIFF/WEBP")


def _slugify_stem(raw_name: str, fallback: str) -> str:
    cleaned = _SAFE_STEM_RE.sub("_", raw_name).strip("_")
    return cleaned or fallback


def _normalize_tags(tags: Iterable[str]) -> list[str]:
    result: list[str] = []
    for tag in tags:
        text = str(tag).strip()
        if text and text not in result:
            result.append(text)
    return result


class ReactionStash:
    """Manage a local folder of stashed animated reaction clips with JSON sidecars."""

    def __init__(
        self,
        stash_dir: str | Path,
        *,
        store: LocalReactionStore | None = None,
    ) -> None:
        self.stash_dir = Path(stash_dir)
        self.store = store
        self.stash_dir.mkdir(parents=True, exist_ok=True)

    def _find_by_sha256(self, sha256: str) -> tuple[Path, Path] | None:
        for sidecar_path in sorted(self.stash_dir.glob("*.json")):
            try:
                meta = json.loads(sidecar_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if meta.get("sha256") == sha256:
                fmt = meta.get("format", "gif")
                media_path = sidecar_path.with_suffix(f".{fmt}")
                if media_path.exists():
                    return media_path, sidecar_path
        return None

    def _unique_stem(self, base_stem: str, sha256: str, ext: str) -> str:
        candidate = base_stem
        media_path = self.stash_dir / f"{candidate}.{ext}"
        sidecar_path = self.stash_dir / f"{candidate}.json"
        if not media_path.exists() and not sidecar_path.exists():
            return candidate
        short = sha256[:8]
        candidate = f"{base_stem}_{short}"
        if not (self.stash_dir / f"{candidate}.{ext}").exists() and not (
            self.stash_dir / f"{candidate}.json"
        ).exists():
            return candidate
        idx = 2
        while (self.stash_dir / f"{base_stem}_{short}_{idx}.{ext}").exists() or (
            self.stash_dir / f"{base_stem}_{short}_{idx}.json"
        ).exists():
            idx += 1
        return f"{base_stem}_{short}_{idx}"

    def _save_bytes(
        self,
        data: bytes,
        *,
        raw_stem: str,
        title: str | None,
        tags: Iterable[str],
        note: str,
        attribution: str | None,
        source_key: str,
        source_value: str,
        store: LocalReactionStore | None,
    ) -> dict[str, Any]:
        fmt = detect_animated_media_format(data)
        sha256 = hashlib.sha256(data).hexdigest()

        existing = self._find_by_sha256(sha256)
        if existing is not None:
            media_path, sidecar_path = existing
            return {
                "path": str(media_path),
                "sidecar_path": str(sidecar_path),
                "sha256": sha256,
                "format": fmt,
                "deduplicated": True,
            }

        base_stem = _slugify_stem(raw_stem, sha256[:12])
        stem = self._unique_stem(base_stem, sha256, fmt)
        media_path = self.stash_dir / f"{stem}.{fmt}"
        sidecar_path = self.stash_dir / f"{stem}.json"

        media_path.write_bytes(data)

        resolved_title = title if title is not None else stem.replace("_", " ").title()
        sidecar: dict[str, Any] = {
            "title": resolved_title,
            "tags": _normalize_tags(tags),
            "description": note,
            "note": note,
            "attribution": attribution,
            "sha256": sha256,
            "format": fmt,
            source_key: source_value,
        }
        sidecar_path.write_text(json.dumps(sidecar, indent=2), encoding="utf-8")

        active_store = store or self.store
        if active_store is not None:
            active_store.ingest_folder(self.stash_dir)

        return {
            "path": str(media_path),
            "sidecar_path": str(sidecar_path),
            "sha256": sha256,
            "format": fmt,
            "deduplicated": False,
        }

    def save_from_file(
        self,
        path: str | Path,
        *,
        title: str | None = None,
        tags: Iterable[str] = (),
        note: str = "",
        attribution: str | None = None,
        store: LocalReactionStore | None = None,
    ) -> dict[str, Any]:
        """Validate, deduplicate, stash, and optionally index a local animated media file."""
        src = Path(path)
        data = src.read_bytes()
        return self._save_bytes(
            data,
            raw_stem=src.stem,
            title=title,
            tags=tags,
            note=note,
            attribution=attribution,
            source_key="source_path",
            source_value=str(src),
            store=store,
        )

    def save_from_url(
        self,
        url: str,
        *,
        title: str | None = None,
        tags: Iterable[str] = (),
        note: str = "",
        attribution: str | None = None,
        offline: bool = False,
        http_client: Callable[[str], bytes] | None = None,
        store: LocalReactionStore | None = None,
    ) -> dict[str, Any]:
        """Download (when allowed), validate, deduplicate, stash, and optionally index a URL."""
        if offline:
            raise PermissionError("Network access is disabled while offline=True")

        parsed = urllib.parse.urlparse(url)
        if parsed.scheme.lower() not in _ALLOWED_SCHEMES:
            raise ValueError(f"Unsupported URL scheme: {parsed.scheme!r}; expected http or https")

        if http_client is not None:
            data = http_client(url)
        else:
            with urllib.request.urlopen(url) as resp:  # noqa: S310
                data = resp.read()

        url_name = Path(parsed.path).stem or "reaction"
        return self._save_bytes(
            data,
            raw_stem=url_name,
            title=title,
            tags=tags,
            note=note,
            attribution=attribution,
            source_key="source_url",
            source_value=url,
            store=store,
        )
