"""Background local visual pre-indexer with SQLite SHA-256 fingerprint cache."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import ImageFilter, ImageStat

from jif.stores.base import ReactionClip, StorePermissionError
from jif.stores.local_folder import LocalReactionStore
from jif.vision.contact_strip import _l1_frame_delta, extract_animation_frames
from jif.vision.still_gate import assert_clip_ai_allowed

_DEFAULT_FRAME_DURATION_MS = 100


@dataclass(frozen=True)
class VisualFingerprint:
    """Deterministic local visual fingerprint for a single media asset."""

    sha256: str
    frame_count: int
    duration_ms: int
    width: int
    height: int
    mean_luma: float
    contrast: float
    motion_energy: float
    peak_beat_ms: int
    loop_seam_delta: float
    edge_text_density: float
    cached_facets: dict[str, float] = field(default_factory=dict)


def _derive_facets(
    *,
    mean_luma: float,
    contrast: float,
    motion_energy: float,
    loop_seam_delta: float,
    edge_text_density: float,
) -> dict[str, float]:
    """Derive normalized [0.0, 1.0] heuristic visual facets from raw metrics."""
    motion_norm = min(1.0, motion_energy / 80.0)
    static_norm = max(0.0, 1.0 - motion_norm)
    text_norm = min(1.0, edge_text_density / 0.25)
    contrast_norm = min(1.0, contrast / 90.0)
    bright_norm = min(1.0, mean_luma / 255.0)
    dark_norm = max(0.0, 1.0 - bright_norm)
    loop_smooth = max(0.0, 1.0 - min(1.0, loop_seam_delta / 80.0))

    return {
        "static": round(static_norm, 4),
        "motion": round(motion_norm, 4),
        "high_motion": round(motion_norm, 4),
        "text_overlay": round(text_norm, 4),
        "high_contrast": round(contrast_norm, 4),
        "bright": round(bright_norm, 4),
        "dark": round(dark_norm, 4),
        "loop_smooth": round(loop_smooth, 4),
    }


def compute_visual_fingerprint(path: str | Path) -> VisualFingerprint:
    """Extract real Pillow frames and compute a deterministic ``VisualFingerprint``."""
    file_path = Path(path)
    raw = file_path.read_bytes()
    sha256 = hashlib.sha256(raw).hexdigest()

    frames = extract_animation_frames(file_path)
    if not frames:
        raise ValueError(f"Source image contains no decodable frames: {file_path}")

    frame_count = len(frames)
    width, height = frames[0][0].size

    if frame_count == 1:
        duration_ms = _DEFAULT_FRAME_DURATION_MS
    else:
        last_ts = frames[-1][1]
        avg_step = last_ts / max(1, frame_count - 1)
        duration_ms = int(round(last_ts + max(avg_step, 1.0)))

    lumas: list[float] = []
    contrasts: list[float] = []
    edge_densities: list[float] = []
    for img, _ in frames:
        gray = img.convert("L")
        stat = ImageStat.Stat(gray)
        lumas.append(float(stat.mean[0]))
        contrasts.append(float(stat.stddev[0]))

        edges = gray.filter(ImageFilter.FIND_EDGES)
        edge_stat = ImageStat.Stat(edges)
        edge_densities.append(float(edge_stat.mean[0]) / 255.0)

    mean_luma = sum(lumas) / len(lumas)
    contrast = sum(contrasts) / len(contrasts)
    edge_text_density = sum(edge_densities) / len(edge_densities)

    if frame_count <= 1:
        motion_energy = 0.0
        peak_beat_ms = int(frames[0][1])
        loop_seam_delta = 0.0
    else:
        deltas: list[tuple[float, int]] = []
        for idx in range(1, frame_count):
            delta = _l1_frame_delta(frames[idx - 1][0], frames[idx][0])
            deltas.append((delta, int(frames[idx][1])))
        motion_energy = sum(d for d, _ in deltas) / len(deltas)
        peak_delta, peak_beat_ms = max(deltas, key=lambda item: (item[0], -item[1]))
        _ = peak_delta
        loop_seam_delta = _l1_frame_delta(frames[-1][0], frames[0][0])

    cached_facets = _derive_facets(
        mean_luma=mean_luma,
        contrast=contrast,
        motion_energy=motion_energy,
        loop_seam_delta=loop_seam_delta,
        edge_text_density=edge_text_density,
    )

    return VisualFingerprint(
        sha256=sha256,
        frame_count=frame_count,
        duration_ms=duration_ms,
        width=width,
        height=height,
        mean_luma=round(mean_luma, 4),
        contrast=round(contrast, 4),
        motion_energy=round(motion_energy, 4),
        peak_beat_ms=peak_beat_ms,
        loop_seam_delta=round(loop_seam_delta, 4),
        edge_text_density=round(edge_text_density, 4),
        cached_facets=cached_facets,
    )


class VisualPreIndexer:
    """SQLite-backed visual fingerprint cache keyed by content SHA-256."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self._conn = sqlite3.connect(str(db_path))
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS visual_fingerprints (
                    sha256 TEXT PRIMARY KEY,
                    frame_count INTEGER NOT NULL,
                    duration_ms INTEGER NOT NULL,
                    width INTEGER NOT NULL,
                    height INTEGER NOT NULL,
                    mean_luma REAL NOT NULL,
                    contrast REAL NOT NULL,
                    motion_energy REAL NOT NULL,
                    peak_beat_ms INTEGER NOT NULL,
                    loop_seam_delta REAL NOT NULL,
                    edge_text_density REAL NOT NULL,
                    cached_facets_json TEXT NOT NULL
                )
                """
            )

    def get(self, sha256: str) -> VisualFingerprint | None:
        """Fetch a cached ``VisualFingerprint`` by SHA-256, or ``None`` if absent."""
        row = self._conn.execute(
            "SELECT * FROM visual_fingerprints WHERE sha256 = ?",
            (sha256,),
        ).fetchone()
        if row is None:
            return None
        return VisualFingerprint(
            sha256=str(row["sha256"]),
            frame_count=int(row["frame_count"]),
            duration_ms=int(row["duration_ms"]),
            width=int(row["width"]),
            height=int(row["height"]),
            mean_luma=float(row["mean_luma"]),
            contrast=float(row["contrast"]),
            motion_energy=float(row["motion_energy"]),
            peak_beat_ms=int(row["peak_beat_ms"]),
            loop_seam_delta=float(row["loop_seam_delta"]),
            edge_text_density=float(row["edge_text_density"]),
            cached_facets=json.loads(str(row["cached_facets_json"])),
        )

    def put(self, fp: VisualFingerprint) -> None:
        """Insert or replace a ``VisualFingerprint`` in the SQLite cache."""
        with self._conn:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO visual_fingerprints (
                    sha256, frame_count, duration_ms, width, height,
                    mean_luma, contrast, motion_energy, peak_beat_ms,
                    loop_seam_delta, edge_text_density, cached_facets_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fp.sha256,
                    fp.frame_count,
                    fp.duration_ms,
                    fp.width,
                    fp.height,
                    fp.mean_luma,
                    fp.contrast,
                    fp.motion_energy,
                    fp.peak_beat_ms,
                    fp.loop_seam_delta,
                    fp.edge_text_density,
                    json.dumps(fp.cached_facets),
                ),
            )

    def preindex_clip(
        self,
        clip: ReactionClip,
        store: Any = None,
    ) -> tuple[VisualFingerprint, bool]:
        """Pre-index a clip's visual fingerprint, skipping when SHA-256 is already cached.

        Fail-closed: calls ``assert_clip_ai_allowed(clip, store)`` before reading pixels.
        Returns ``(fingerprint, cache_hit)``.
        """
        assert_clip_ai_allowed(clip, store)

        meta_sha = clip.metadata.get("sha256")
        if isinstance(meta_sha, str) and meta_sha:
            cached = self.get(meta_sha)
            if cached is not None:
                return cached, True

        file_path = Path(clip.url_or_path)
        sha256 = hashlib.sha256(file_path.read_bytes()).hexdigest()
        cached = self.get(sha256)
        if cached is not None:
            return cached, True

        fp = compute_visual_fingerprint(file_path)
        self.put(fp)
        return fp, False

    def preindex_folder(
        self,
        folder: str | Path,
        *,
        store: LocalReactionStore | None = None,
        recursive: bool = True,
    ) -> dict[str, int]:
        """Ingest a folder via ``LocalReactionStore`` and pre-index all allowed clips."""
        owns_store = store is None
        active_store = store if store is not None else LocalReactionStore()
        stats = {"fingerprinted": 0, "cached_hits": 0, "skipped": 0}
        try:
            active_store.ingest_folder(folder, recursive=recursive)
            clips = active_store.search("", limit=100_000)
            for clip in clips:
                try:
                    _, cache_hit = self.preindex_clip(clip, store=active_store)
                except (StorePermissionError, OSError, ValueError):
                    stats["skipped"] += 1
                    continue
                if cache_hit:
                    stats["cached_hits"] += 1
                else:
                    stats["fingerprinted"] += 1
        finally:
            if owns_store:
                active_store.close()
        return stats

    def score_from_cache(
        self,
        clip_sha256: str,
        prefer: Sequence[str] = (),
        avoid: Sequence[str] = (),
    ) -> float:
        """Return a facet-adjusted score in ``[-1.0, 1.0]`` from cached visual facets."""
        fp = self.get(clip_sha256)
        if fp is None:
            return 0.0
        score = 0.0
        for facet in prefer:
            score += float(fp.cached_facets.get(facet.lower(), 0.0))
        for facet in avoid:
            score -= float(fp.cached_facets.get(facet.lower(), 0.0))
        return round(max(-1.0, min(1.0, score)), 4)

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        self._conn.close()
