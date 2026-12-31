"""Offline-capable SQLite FTS5 store for local reaction clips."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from PIL import Image

from jif.stores.base import ReactionClip, StorePermissions

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")
_SUPPORTED_SUFFIXES = frozenset({".gif", ".webp"})
_DEFAULT_FRAME_DURATION_MS = 100


def inspect_media_file(path: Path) -> dict[str, Any]:
    """Inspect a .gif or .webp file with Pillow and return metadata + content hash."""
    raw = path.read_bytes()
    sha256 = hashlib.sha256(raw).hexdigest()
    size_bytes = len(raw)

    with Image.open(path) as img:
        width = img.width
        height = img.height
        frame_count = int(getattr(img, "n_frames", 1))
        img_format = img.format
        loop = img.info.get("loop", 0)

        duration_ms = 0
        for i in range(frame_count):
            img.seek(i)
            frame_dur = img.info.get("duration")
            if frame_dur is None:
                duration_ms += _DEFAULT_FRAME_DURATION_MS
            else:
                duration_ms += int(frame_dur)

    return {
        "width": width,
        "height": height,
        "frame_count": frame_count,
        "duration_ms": duration_ms,
        "is_animated": frame_count > 1,
        "loop": loop,
        "format": img_format,
        "sha256": sha256,
        "size_bytes": size_bytes,
    }


def _derive_title_and_tags(file_path: Path) -> tuple[str, tuple[str, ...]]:
    stem_clean = file_path.stem.replace("_", " ").replace("-", " ")
    parent_clean = file_path.parent.name.replace("_", " ").replace("-", " ")
    stem_tokens = [tok for tok in _TOKEN_RE.findall(stem_clean) if tok]
    parent_tokens = [tok for tok in _TOKEN_RE.findall(parent_clean) if tok]
    title = " ".join(stem_tokens).title() if stem_tokens else file_path.stem
    tags: list[str] = []
    for tok in (*stem_tokens, *parent_tokens):
        low = tok.lower()
        if low not in tags:
            tags.append(low)
    return title, tuple(tags)


class LocalReactionStore:
    """SQLite FTS5 store for user-owned local reaction clips."""

    permissions = StorePermissions(
        can_index=True,
        can_reorder=True,
        can_mix=True,
        can_ai_infer=True,
        requires_attribution=False,
        privacy_class="local",
    )

    def __init__(self, db_path: str | Path = ":memory:", store_id: str = "local") -> None:
        self.store_id = store_id
        self._conn = sqlite3.connect(str(db_path))
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS clips (
                    clip_id TEXT PRIMARY KEY,
                    store_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    url_or_path TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    description TEXT NOT NULL,
                    attribution TEXT,
                    metadata_json TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS clips_fts USING fts5(
                    clip_id UNINDEXED,
                    title,
                    tags,
                    description
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS file_index (
                    path TEXT PRIMARY KEY,
                    clip_id TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    mtime_ns INTEGER NOT NULL,
                    size_bytes INTEGER NOT NULL
                )
                """
            )

    def add_clip(self, clip: ReactionClip) -> None:
        """Insert or replace a single clip in both metadata and FTS5 tables."""
        with self._conn:
            self._upsert_clip(clip)

    def index_clips(self, clips: Iterable[ReactionClip]) -> int:
        """Index multiple clips in a single transaction and return the count."""
        count = 0
        with self._conn:
            for clip in clips:
                self._upsert_clip(clip)
                count += 1
        return count

    def _upsert_clip(self, clip: ReactionClip) -> None:
        store_id = clip.store_id or self.store_id
        tags_text = " ".join(clip.tags)
        self._conn.execute(
            """
            INSERT OR REPLACE INTO clips (
                clip_id, store_id, title, url_or_path,
                tags_json, description, attribution, metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clip.clip_id,
                store_id,
                clip.title,
                clip.url_or_path,
                json.dumps(list(clip.tags)),
                clip.description,
                clip.attribution,
                json.dumps(clip.metadata),
            ),
        )
        self._conn.execute("DELETE FROM clips_fts WHERE clip_id = ?", (clip.clip_id,))
        self._conn.execute(
            """
            INSERT INTO clips_fts (clip_id, title, tags, description)
            VALUES (?, ?, ?, ?)
            """,
            (clip.clip_id, clip.title, tags_text, clip.description),
        )

    def search(
        self,
        query: str,
        *,
        limit: int = 20,
        offline: bool = True,
    ) -> list[ReactionClip]:
        """Search local clips via FTS5 with punctuation-safe token sanitization."""
        _ = offline
        tokens = _TOKEN_RE.findall(query)
        if not tokens:
            rows = self._conn.execute(
                "SELECT * FROM clips LIMIT ?",
                (limit,),
            ).fetchall()
        else:
            fts_query = " OR ".join(f'"{token}"' for token in tokens)
            rows = self._conn.execute(
                """
                SELECT c.*
                FROM clips_fts AS f
                JOIN clips AS c ON c.clip_id = f.clip_id
                WHERE clips_fts MATCH ?
                ORDER BY bm25(clips_fts)
                LIMIT ?
                """,
                (fts_query, limit),
            ).fetchall()
        return [self._row_to_clip(row) for row in rows]

    @staticmethod
    def _row_to_clip(row: sqlite3.Row) -> ReactionClip:
        return ReactionClip(
            clip_id=row["clip_id"],
            store_id=row["store_id"],
            title=row["title"],
            url_or_path=row["url_or_path"],
            tags=tuple(json.loads(row["tags_json"])),
            description=row["description"],
            attribution=row["attribution"],
            metadata=json.loads(row["metadata_json"]),
        )

    def get_clip(self, clip_id: str) -> ReactionClip | None:
        """Return a single clip by clip_id, or None if not found."""
        row = self._conn.execute(
            "SELECT * FROM clips WHERE clip_id = ?",
            (clip_id,),
        ).fetchone()
        return self._row_to_clip(row) if row is not None else None

    def count(self) -> int:
        """Return the number of indexed clips in the store."""
        row = self._conn.execute("SELECT COUNT(*) FROM clips").fetchone()
        return int(row[0]) if row is not None else 0

    def ingest_folder(
        self,
        folder: str | Path,
        *,
        recursive: bool = True,
        prune: bool = False,
    ) -> dict[str, int]:
        """Incrementally ingest .gif and .webp files from a folder."""
        root = Path(folder)
        candidates = root.rglob("*") if recursive else root.glob("*")
        media_files = sorted(
            p for p in candidates if p.is_file() and p.suffix.lower() in _SUPPORTED_SUFFIXES
        )

        stats = {"indexed": 0, "skipped": 0, "pruned": 0, "duplicates": 0}
        with self._conn:
            for file_path in media_files:
                resolved = str(file_path.resolve())
                file_stat = file_path.stat()
                mtime_ns = file_stat.st_mtime_ns
                size_bytes = file_stat.st_size

                existing = self._conn.execute(
                    "SELECT clip_id, mtime_ns, size_bytes FROM file_index WHERE path = ?",
                    (resolved,),
                ).fetchone()
                if (
                    existing is not None
                    and int(existing["mtime_ns"]) == mtime_ns
                    and int(existing["size_bytes"]) == size_bytes
                ):
                    stats["skipped"] += 1
                    continue

                media_info = inspect_media_file(file_path)
                sha256 = str(media_info["sha256"])

                dup_row = self._conn.execute(
                    "SELECT clip_id FROM file_index WHERE sha256 = ? LIMIT 1",
                    (sha256,),
                ).fetchone()
                if dup_row is not None and (
                    existing is None or str(dup_row["clip_id"]) != str(existing["clip_id"])
                ):
                    self._conn.execute(
                        """
                        INSERT OR REPLACE INTO file_index (
                            path, clip_id, sha256, mtime_ns, size_bytes
                        ) VALUES (?, ?, ?, ?, ?)
                        """,
                        (resolved, str(dup_row["clip_id"]), sha256, mtime_ns, size_bytes),
                    )
                    stats["duplicates"] += 1
                    continue

                clip_id = f"local-{sha256[:16]}"
                title, tags = _derive_title_and_tags(file_path)
                description = ""
                attribution: str | None = None

                sidecar_path = file_path.with_suffix(".json")
                if sidecar_path.is_file():
                    try:
                        sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError):
                        sidecar = {}
                    if isinstance(sidecar, dict):
                        if sidecar.get("title"):
                            title = str(sidecar["title"])
                        if isinstance(sidecar.get("tags"), list):
                            tags = tuple(str(t) for t in sidecar["tags"])
                        if sidecar.get("description") is not None:
                            description = str(sidecar["description"])
                        if sidecar.get("attribution") is not None:
                            attribution = str(sidecar["attribution"])

                clip = ReactionClip(
                    clip_id=clip_id,
                    store_id=self.store_id,
                    title=title,
                    url_or_path=resolved,
                    tags=tags,
                    description=description,
                    attribution=attribution,
                    metadata={"can_ai_infer": True, **media_info},
                )
                self._upsert_clip(clip)
                self._conn.execute(
                    """
                    INSERT OR REPLACE INTO file_index (
                        path, clip_id, sha256, mtime_ns, size_bytes
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (resolved, clip_id, sha256, mtime_ns, size_bytes),
                )
                stats["indexed"] += 1

            if prune:
                rows = self._conn.execute("SELECT path, clip_id FROM file_index").fetchall()
                for row in rows:
                    row_path = str(row["path"])
                    row_clip_id = str(row["clip_id"])
                    if not Path(row_path).exists():
                        self._conn.execute("DELETE FROM file_index WHERE path = ?", (row_path,))
                        remaining = self._conn.execute(
                            "SELECT 1 FROM file_index WHERE clip_id = ? LIMIT 1",
                            (row_clip_id,),
                        ).fetchone()
                        if remaining is None:
                            self._conn.execute(
                                "DELETE FROM clips WHERE clip_id = ?", (row_clip_id,)
                            )
                            self._conn.execute(
                                "DELETE FROM clips_fts WHERE clip_id = ?", (row_clip_id,)
                            )
                        stats["pruned"] += 1

        return stats

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        self._conn.close()
