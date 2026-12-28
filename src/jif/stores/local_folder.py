"""Offline-capable SQLite FTS5 store for local reaction clips."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable
from pathlib import Path

from jif.stores.base import ReactionClip, StorePermissions

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")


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

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        self._conn.close()
