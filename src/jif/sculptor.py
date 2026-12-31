"""Deterministic zero-latency conversational reaction sculptor."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from jif.contracts import JifTurn, Pin, validate_turn
from jif.session import JifSession

_ALL_CLEAR_TARGETS: tuple[str, ...] = ("pins", "must", "prefer", "avoid", "anchor_id")

_KNOWN_FACETS: tuple[str, ...] = (
    "expression",
    "energy",
    "pacing",
    "vibe",
    "pose",
    "framing",
    "lighting",
    "color",
    "mood",
    "caption",
    "text",
    "reaction",
)

_UNDO_RE = re.compile(r"\b(undo|revert|go back|step back)\b", re.IGNORECASE)
_RESET_RE = re.compile(r"\b(reset|start over|clear all|clear everything)\b", re.IGNORECASE)
_CLEAR_RE = re.compile(
    r"\b(?:clear|unpin|drop|remove)\s+(?:all\s+)?(pins?|must|prefer|avoid|anchor(?:_id)?)\b",
    re.IGNORECASE,
)

_PIN_RE = re.compile(
    r"\b(?:keep|pin|lock|preserve)\s+"
    r"(?:the\s+)?(?:(?P<facet>" + "|".join(_KNOWN_FACETS) + r")\s+(?:from|of|on)\s+)?"
    r"(?:clip\s*)?(?:#(?P<index>\d+)|(?P<clip_id>clip_\w+))\b",
    re.IGNORECASE,
)

_MUST_RE = re.compile(
    r"\b(?:must\s+(?:have|include|be)|require(?:s|d)?)\s+"
    r"([a-z0-9][a-z0-9 _-]{0,32}?)(?=[,;.]|\band\b|$)",
    re.IGNORECASE,
)

_AVOID_RE = re.compile(
    r"\b(?:lose|no|without|avoid|skip|drop|remove|exclude)\s+(?:the\s+)?"
    r"([a-z0-9][a-z0-9 _-]{0,32}?)(?=[,;.]|\band\b|$)",
    re.IGNORECASE,
)

_PACING_ENERGY_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"\b(slower(?:\s+beat|\s+pacing)?|slow\s+down|slow\s+pacing)\b",
            re.IGNORECASE,
        ),
        "slow_pacing",
    ),
    (
        re.compile(
            r"\b(faster(?:\s+beat|\s+pacing)?|snappier|quicker|fast\s+pacing)\b",
            re.IGNORECASE,
        ),
        "fast_pacing",
    ),
    (
        re.compile(
            r"\b(more\s+energy|higher\s+energy|high\s+energy|energetic)\b",
            re.IGNORECASE,
        ),
        "high_energy",
    ),
    (
        re.compile(
            r"\b(less\s+energy|lower\s+energy|low\s+energy|calmer|chill)\b",
            re.IGNORECASE,
        ),
        "low_energy",
    ),
    (re.compile(r"\b(more\s+subtle|subtler|subtle)\b", re.IGNORECASE), "subtle"),
    (re.compile(r"\b(more\s+dramatic|dramatic|bigger)\b", re.IGNORECASE), "dramatic"),
    (re.compile(r"\b(warmer|warm\s+tone)\b", re.IGNORECASE), "warm_tone"),
    (re.compile(r"\b(darker|dark\s+tone)\b", re.IGNORECASE), "dark_tone"),
    (re.compile(r"\b(tighter|closer|close\s+framing)\b", re.IGNORECASE), "close_framing"),
)

_AVOID_ALIASES: dict[str, str] = {
    "text": "text_overlay",
    "text overlay": "text_overlay",
    "caption": "text_overlay",
    "captions": "text_overlay",
    "subtitle": "text_overlay",
    "subtitles": "text_overlay",
    "watermark": "watermark",
    "watermarks": "watermark",
    "blur": "blurry",
    "blurry": "blurry",
}

_CLEAR_SKIP_TOKENS: frozenset[str] = frozenset(
    {"pin", "pins", "must", "prefer", "avoid", "anchor", "anchor_id", "all", "everything"}
)


def _append_unique(items: list[str], value: str) -> None:
    if value and value not in items:
        items.append(value)


def _normalize_token(raw: str) -> str:
    cleaned = re.sub(r"\s+", " ", raw.strip().lower()).strip(".,;:!? ")
    if not cleaned:
        return ""
    if cleaned in _AVOID_ALIASES:
        return _AVOID_ALIASES[cleaned]
    return re.sub(r"[^a-z0-9]+", "_", cleaned).strip("_")


def _resolve_clip_id(
    *,
    index_str: str | None,
    clip_id: str | None,
    visible_clip_ids: Sequence[str],
) -> str:
    if clip_id:
        return clip_id
    assert index_str is not None
    idx = int(index_str) - 1
    if 0 <= idx < len(visible_clip_ids):
        return visible_clip_ids[idx]
    return f"clip_{index_str}"


@dataclass(frozen=True)
class SculptDiff:
    """Structured delta produced by parsing a conversational sculpting turn."""

    added_pins: tuple[Pin, ...] = ()
    added_must: tuple[str, ...] = ()
    added_prefer: tuple[str, ...] = ()
    added_avoid: tuple[str, ...] = ()
    cleared: tuple[str, ...] = ()
    pills: tuple[str, ...] = ()
    reset_requested: bool = False
    undo_requested: bool = False


class ReactionSculptor:
    """Parses zero-latency refinement instructions and applies them to a JifSession."""

    def parse_refinement(
        self,
        text: str,
        *,
        visible_clip_ids: Sequence[str] = (),
    ) -> SculptDiff:
        raw = text.strip()
        if not raw:
            return SculptDiff()

        if _UNDO_RE.search(raw):
            return SculptDiff(pills=("undo",), undo_requested=True)

        added_pins: list[Pin] = []
        added_must: list[str] = []
        added_prefer: list[str] = []
        added_avoid: list[str] = []
        cleared: list[str] = []
        pills: list[str] = []
        reset_requested = False

        if _RESET_RE.search(raw):
            reset_requested = True
            for target in _ALL_CLEAR_TARGETS:
                _append_unique(cleared, target)
            _append_unique(pills, "reset")
        else:
            for match in _CLEAR_RE.finditer(raw):
                target = match.group(1).lower()
                if target == "pin":
                    target = "pins"
                elif target == "anchor":
                    target = "anchor_id"
                _append_unique(cleared, target)
                _append_unique(pills, f"clear:{target}")

        for match in _PIN_RE.finditer(raw):
            facet = (match.group("facet") or "expression").lower()
            clip_id = _resolve_clip_id(
                index_str=match.group("index"),
                clip_id=match.group("clip_id"),
                visible_clip_ids=visible_clip_ids,
            )
            pin = Pin(clip_id=clip_id, facet=facet)
            if pin not in added_pins:
                added_pins.append(pin)
                _append_unique(pills, f"pin:{pin.facet}@{pin.clip_id}")

        for match in _MUST_RE.finditer(raw):
            token = _normalize_token(match.group(1))
            if token:
                _append_unique(added_must, token)
                _append_unique(pills, f"must:{token}")

        for match in _AVOID_RE.finditer(raw):
            raw_phrase = match.group(1).strip().lower()
            if raw_phrase in _CLEAR_SKIP_TOKENS:
                continue
            token = _normalize_token(raw_phrase)
            if token and token not in _CLEAR_SKIP_TOKENS:
                _append_unique(added_avoid, token)
                _append_unique(pills, f"-{token}")

        for pattern, tag in _PACING_ENERGY_RULES:
            if pattern.search(raw):
                _append_unique(added_prefer, tag)
                _append_unique(pills, f"+{tag}")

        return SculptDiff(
            added_pins=tuple(added_pins),
            added_must=tuple(added_must),
            added_prefer=tuple(added_prefer),
            added_avoid=tuple(added_avoid),
            cleared=tuple(cleared),
            pills=tuple(pills),
            reset_requested=reset_requested,
            undo_requested=False,
        )

    def apply_to_session(
        self,
        session: JifSession,
        text: str,
        *,
        visible_clip_ids: Sequence[str] = (),
        privacy: str = "local_models",
        personalization: str = "on",
        audience: str | None = None,
    ) -> tuple[JifTurn | None, SculptDiff]:
        diff = self.parse_refinement(text, visible_clip_ids=visible_clip_ids)
        if diff.undo_requested:
            session.undo()
            return None, diff

        schema_personalization = "optional" if personalization == "on" else personalization

        turn = JifTurn(
            session_id=session.session_id,
            base_revision=session.revision,
            text=text,
            privacy=privacy,
            personalization=schema_personalization,
            audience=audience,
            pins=list(diff.added_pins) if diff.added_pins else None,
            must=list(diff.added_must) if diff.added_must else None,
            prefer=list(diff.added_prefer) if diff.added_prefer else None,
            avoid=list(diff.added_avoid) if diff.added_avoid else None,
            clear=list(diff.cleared) if diff.cleared else None,
        )
        validated = validate_turn(turn)
        session.apply_turn(validated)
        return validated, diff
