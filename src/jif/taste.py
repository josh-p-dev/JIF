"""Local-only SQLite audience taste profile store for JIF."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jif.contracts import (
    ContextNeed,
    ContextSignal,
    ContextSlice,
    validate_context_slice,
)
from jif.stores.base import ReactionClip


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class TasteProfileStore:
    """Local SQLite store managing isolated per-audience reaction taste profiles.

    All emitted ``ContextSlice`` objects are strictly hardcoded to
    ``processing="local_only"`` and ``may_influence=["local_ranking"]`` so taste
    signals never leak into outbound queries.
    """

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self._db_path = str(db_path)
        self._conn = sqlite3.connect(self._db_path)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS taste_profiles (
                    audience TEXT PRIMARY KEY,
                    revision INTEGER NOT NULL DEFAULT 0,
                    total_picks INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS taste_picks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    audience TEXT NOT NULL,
                    clip_id TEXT NOT NULL,
                    store_id TEXT NOT NULL,
                    query TEXT NOT NULL,
                    recorded_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS taste_tag_scores (
                    audience TEXT NOT NULL,
                    tag TEXT NOT NULL,
                    weight REAL NOT NULL DEFAULT 0.0,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (audience, tag)
                );

                CREATE TABLE IF NOT EXISTS taste_pins (
                    audience TEXT NOT NULL,
                    facet TEXT NOT NULL,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (audience, facet, value)
                );

                CREATE TABLE IF NOT EXISTS taste_excludes (
                    audience TEXT NOT NULL,
                    tag TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (audience, tag)
                );
                """
            )

    def _ensure_profile(self, audience: str, now: str) -> None:
        self._conn.execute(
            """
            INSERT INTO taste_profiles (audience, revision, total_picks, updated_at)
            VALUES (?, 0, 0, ?)
            ON CONFLICT(audience) DO NOTHING
            """,
            (audience, now),
        )

    def _bump_revision(self, audience: str, now: str, *, add_pick: bool = False) -> None:
        self._ensure_profile(audience, now)
        pick_inc = 1 if add_pick else 0
        self._conn.execute(
            """
            UPDATE taste_profiles
            SET revision = revision + 1,
                total_picks = total_picks + ?,
                updated_at = ?
            WHERE audience = ?
            """,
            (pick_inc, now, audience),
        )

    def _get_revision(self, audience: str) -> int:
        row = self._conn.execute(
            "SELECT revision FROM taste_profiles WHERE audience = ?",
            (audience,),
        ).fetchone()
        return int(row["revision"]) if row is not None else 0

    def record_pick(
        self,
        clip: ReactionClip,
        *,
        audience: str = "default",
        query: str = "",
    ) -> None:
        """Record a user selection of ``clip`` under ``audience``."""
        now = _utc_now_iso()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO taste_picks (audience, clip_id, store_id, query, recorded_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (audience, clip.clip_id, clip.store_id, query, now),
            )
            for raw_tag in clip.tags:
                tag = raw_tag.strip().lower()
                if not tag:
                    continue
                self._conn.execute(
                    """
                    INSERT INTO taste_tag_scores (audience, tag, weight, updated_at)
                    VALUES (?, ?, 1.0, ?)
                    ON CONFLICT(audience, tag)
                    DO UPDATE SET weight = weight + 1.0, updated_at = excluded.updated_at
                    """,
                    (audience, tag, now),
                )
            self._bump_revision(audience, now, add_pick=True)

    def record_pin(
        self,
        facet: str,
        value: str,
        *,
        audience: str = "default",
    ) -> None:
        """Record a pinned preference facet/value pair for ``audience``."""
        now = _utc_now_iso()
        clean_facet = facet.strip().lower()
        clean_value = value.strip()
        if not clean_facet or not clean_value:
            return
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO taste_pins (audience, facet, value, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(audience, facet, value)
                DO UPDATE SET updated_at = excluded.updated_at
                """,
                (audience, clean_facet, clean_value, now),
            )
            self._bump_revision(audience, now)

    def record_exclude(
        self,
        tag: str,
        *,
        audience: str = "default",
    ) -> None:
        """Record an excluded/avoided tag for ``audience``."""
        now = _utc_now_iso()
        clean_tag = tag.strip().lower()
        if not clean_tag:
            return
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO taste_excludes (audience, tag, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(audience, tag)
                DO UPDATE SET updated_at = excluded.updated_at
                """,
                (audience, clean_tag, now),
            )
            self._bump_revision(audience, now)

    def list_profiles(self) -> list[str]:
        """Return sorted list of all audience profile names."""
        rows = self._conn.execute(
            "SELECT audience FROM taste_profiles ORDER BY audience ASC"
        ).fetchall()
        return [str(row["audience"]) for row in rows]

    def summarize_profile(
        self,
        audience: str = "default",
        *,
        top_k: int = 10,
    ) -> dict[str, Any]:
        """Return a summary dict for ``audience``."""
        profile_row = self._conn.execute(
            "SELECT revision, total_picks FROM taste_profiles WHERE audience = ?",
            (audience,),
        ).fetchone()
        revision = int(profile_row["revision"]) if profile_row is not None else 0
        total_picks = int(profile_row["total_picks"]) if profile_row is not None else 0

        tag_rows = self._conn.execute(
            """
            SELECT tag, weight FROM taste_tag_scores
            WHERE audience = ?
            ORDER BY weight DESC, tag ASC
            LIMIT ?
            """,
            (audience, max(top_k, 0)),
        ).fetchall()
        avoid_rows = self._conn.execute(
            """
            SELECT tag FROM taste_excludes
            WHERE audience = ?
            ORDER BY tag ASC
            LIMIT ?
            """,
            (audience, max(top_k, 0)),
        ).fetchall()

        return {
            "audience": audience,
            "top_tags": [
                {"tag": str(r["tag"]), "weight": float(r["weight"])}
                for r in tag_rows
            ],
            "avoided_tags": [str(r["tag"]) for r in avoid_rows],
            "total_picks": total_picks,
            "revision": revision,
        }

    def reset_profile(self, audience: str) -> None:
        """Delete all recorded state for ``audience`` without affecting other profiles."""
        with self._conn:
            self._conn.execute("DELETE FROM taste_picks WHERE audience = ?", (audience,))
            self._conn.execute("DELETE FROM taste_tag_scores WHERE audience = ?", (audience,))
            self._conn.execute("DELETE FROM taste_pins WHERE audience = ?", (audience,))
            self._conn.execute("DELETE FROM taste_excludes WHERE audience = ?", (audience,))
            self._conn.execute("DELETE FROM taste_profiles WHERE audience = ?", (audience,))

    def build_context_slice(
        self,
        need: ContextNeed,
        *,
        audience: str = "default",
        top_k: int = 8,
    ) -> ContextSlice:
        """Build a schema-valid, strictly ``local_only`` ``ContextSlice`` for ``need``."""
        revision = str(self._get_revision(audience))
        if need.mode == "forbidden":
            denied = ContextSlice(
                kind="context.slice.v1",
                slot=need.slot,
                status="denied",
                signals=[],
                may_influence=[],
                processing="local_only",
                revision=revision,
                stop_reason="policy",
            )
            return validate_context_slice(denied)

        now = _utc_now_iso()
        limit = max(top_k, 0)
        signals: list[ContextSignal] = []

        tag_rows = self._conn.execute(
            """
            SELECT tag, weight, updated_at FROM taste_tag_scores
            WHERE audience = ?
            ORDER BY weight DESC, tag ASC
            LIMIT ?
            """,
            (audience, limit),
        ).fetchall()
        for row in tag_rows:
            signals.append(
                ContextSignal(
                    field="prefer_tag",
                    value=str(row["tag"]),
                    basis="observed",
                    source_ref=f"local:taste/{audience}/tag/{row['tag']}",
                    as_of=str(row["updated_at"]) or now,
                    qualifier=f"weight={row['weight']}",
                )
            )

        avoid_rows = self._conn.execute(
            """
            SELECT tag, updated_at FROM taste_excludes
            WHERE audience = ?
            ORDER BY tag ASC
            LIMIT ?
            """,
            (audience, limit),
        ).fetchall()
        for row in avoid_rows:
            signals.append(
                ContextSignal(
                    field="avoid_tag",
                    value=str(row["tag"]),
                    basis="declared",
                    source_ref=f"local:taste/{audience}/exclude/{row['tag']}",
                    as_of=str(row["updated_at"]) or now,
                    qualifier=None,
                )
            )

        pin_rows = self._conn.execute(
            """
            SELECT facet, value, updated_at FROM taste_pins
            WHERE audience = ?
            ORDER BY facet ASC, value ASC
            LIMIT ?
            """,
            (audience, limit),
        ).fetchall()
        for row in pin_rows:
            signals.append(
                ContextSignal(
                    field=f"pin_{row['facet']}",
                    value=str(row["value"]),
                    basis="declared",
                    source_ref=f"local:taste/{audience}/pin/{row['facet']}",
                    as_of=str(row["updated_at"]) or now,
                    qualifier=None,
                )
            )

        status = "ready" if signals else "empty"
        result = ContextSlice(
            kind="context.slice.v1",
            slot=need.slot,
            status=status,
            signals=signals,
            may_influence=["local_ranking"],
            processing="local_only",
            revision=revision,
            stop_reason="sufficient",
        )
        return validate_context_slice(result)

    def as_context_provider(
        self,
        audience: str = "default",
    ) -> Callable[[ContextNeed], ContextSlice]:
        """Return a callable compatible with ``JifPipeline(context_provider=...)``."""

        def _provider(need: ContextNeed) -> ContextSlice:
            return self.build_context_slice(need, audience=audience)

        return _provider

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> TasteProfileStore:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()
