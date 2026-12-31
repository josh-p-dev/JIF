"""JIF smartscript.v2.1 pack loader, static verifier, and deterministic helpers."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from smartscript_depot import verify_manifest_static

from jif.contracts import (
    ContextNeed,
    ContextSlice,
    JifTurn,
    PlanEdit,
    SearchPlan,
    SearchQuery,
    VisualRubric,
    validate_context_need,
    validate_context_slice,
    validate_search_plan,
)

PACKS_DIR: Path = Path(__file__).resolve().parents[2] / "packs"

_PACK_FILES: dict[str, str] = {
    "jif/plan": "plan.smartscript.json",
    "jif/select": "select.smartscript.json",
    "jif/context-descend": "context-descend.smartscript.json",
}


class CassetteStore:
    """Deterministic JSON record/replay store keyed by sha256(pack_id, canonical_input)."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self._entries: dict[str, dict[str, Any]] = {}
        if self.path is not None and self.path.is_file():
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._entries = {str(k): v for k, v in raw.items() if isinstance(v, dict)}

    @staticmethod
    def make_key(pack_id: str, canonical_input: dict[str, Any]) -> str:
        payload = json.dumps(
            {"pack_id": pack_id, "input": canonical_input},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def get(self, pack_id: str, canonical_input: dict[str, Any]) -> dict[str, Any] | None:
        key = self.make_key(pack_id, canonical_input)
        entry = self._entries.get(key)
        return json.loads(json.dumps(entry)) if entry is not None else None

    def put(self, pack_id: str, canonical_input: dict[str, Any], output: dict[str, Any]) -> str:
        key = self.make_key(pack_id, canonical_input)
        self._entries[key] = json.loads(json.dumps(output))
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps(self._entries, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
        return key


def list_jif_packs() -> dict[str, Path]:
    """Return mapping of pack ID to manifest path under ``PACKS_DIR``."""
    return {pack_id: PACKS_DIR / filename for pack_id, filename in _PACK_FILES.items()}


def verify_all_jif_packs() -> dict[str, Any]:
    """Run ``smartscript_depot.verify_manifest_static`` on every registered JIF pack."""
    packs = list_jif_packs()
    reports: dict[str, Any] = {}
    for pack_id, path in packs.items():
        reports[pack_id] = verify_manifest_static(path)
    return {
        "ok": all(report.ok for report in reports.values()),
        "packs": {pack_id: report for pack_id, report in reports.items()},
    }


def _clip_field(clip: Any, name: str, default: Any = None) -> Any:
    if isinstance(clip, dict):
        return clip.get(name, default)
    return getattr(clip, name, default)


def _clip_to_dict(clip: Any) -> dict[str, Any]:
    if isinstance(clip, dict):
        return dict(clip)
    return {
        "clip_id": _clip_field(clip, "clip_id", ""),
        "store_id": _clip_field(clip, "store_id", ""),
        "title": _clip_field(clip, "title", ""),
        "url_or_path": _clip_field(clip, "url_or_path", ""),
        "tags": list(_clip_field(clip, "tags", ()) or ()),
    }


def build_search_plan(
    turn: JifTurn,
    *,
    cassette: CassetteStore | None = None,
) -> SearchPlan:
    """Deterministically build (or replay via cassette) a schema-valid ``SearchPlan``."""
    canonical_input = turn.to_dict()
    if cassette is not None:
        cached = cassette.get("jif/plan", canonical_input)
        if cached is not None:
            return validate_search_plan(cached)

    base_text = turn.text.strip()
    must_items = [m.strip() for m in (turn.must or []) if m.strip()]
    prefer_items = [p.strip() for p in (turn.prefer or []) if p.strip()]
    avoid_items = [a.strip() for a in (turn.avoid or []) if a.strip()]
    pins = list(turn.pins or [])

    preserve: list[str] = []
    for pin in pins:
        if pin.facet not in preserve:
            preserve.append(pin.facet)
    preserve = preserve[:12]

    edits: list[PlanEdit] = []
    for item in must_items:
        edits.append(
            PlanEdit(facet="constraint", operation="set", value=item[:160], strength="must")
        )
    for item in prefer_items:
        edits.append(
            PlanEdit(facet="preference", operation="increase", value=item[:160], strength="prefer")
        )
    for item in avoid_items:
        edits.append(
            PlanEdit(facet="exclusion", operation="remove", value=item[:160], strength="avoid")
        )
    edits = edits[:16]

    queries: list[SearchQuery] = [
        SearchQuery(angle="literal", text=base_text[:160]),
    ]
    emotion_parts = [base_text, *must_items, *prefer_items]
    emotion_text = " ".join(p for p in emotion_parts if p).strip()
    queries.append(SearchQuery(angle="emotion_cue", text=f"{emotion_text} reaction"[:160]))

    action_parts = [base_text, *must_items]
    if pins:
        action_parts.extend(p.facet for p in pins[:2])
    queries.append(
        SearchQuery(
            angle="visual_action",
            text=f"{' '.join(action_parts)} animated clip"[:160],
        )
    )
    if avoid_items:
        queries.append(
            SearchQuery(
                angle="avoid_contrast",
                text=f"{base_text} clean no {avoid_items[0]}"[:160],
            )
        )
    queries = queries[:8]

    rubrics: list[VisualRubric] = [
        VisualRubric(
            facet="expression",
            question=(
                f"Does the clip clearly convey '{base_text[:120]}' "
                "through facial expression or posture?"
            ),
            levels=["off_target", "weak_match", "strong_match"],
        ),
        VisualRubric(
            facet="timing_or_loop",
            question="Is the motion timing punchy and does it loop cleanly for a chat reaction?",
            levels=["awkward_or_static", "acceptable", "crisp_loop"],
        ),
    ]
    if any("text" in a.lower() for a in avoid_items):
        rubrics.append(
            VisualRubric(
                facet="text_overlay",
                question="Is the clip free of distracting text overlays or captions?",
                levels=["heavy_text", "minor_text", "no_text"],
            )
        )
    rubrics = rubrics[:6]

    meaning_parts = [f"Reaction matching '{base_text}'"]
    if must_items:
        meaning_parts.append(f"must: {', '.join(must_items)}")
    if avoid_items:
        meaning_parts.append(f"avoid: {', '.join(avoid_items)}")
    meaning = "; ".join(meaning_parts)[:400]

    plan = SearchPlan(
        meaning=meaning,
        preserve=preserve,
        edits=edits,
        queries=queries,
        rubrics=rubrics,
        clarify=None,
    )
    validated = validate_search_plan(plan)
    if cassette is not None:
        cassette.put("jif/plan", canonical_input, validated.to_dict())
    return validated


def run_context_descend(
    need: ContextNeed,
    provider: Callable[[ContextNeed], ContextSlice] | None = None,
) -> ContextSlice:
    """Execute context descent while strictly enforcing ``forbidden`` and ``local_only`` fences."""
    validated_need = validate_context_need(need)

    if validated_need.mode == "forbidden":
        return validate_context_slice(
            ContextSlice(
                slot=validated_need.slot,
                status="denied",
                signals=[],
                may_influence=[],
                processing="local_only",
                revision="0",
                stop_reason="policy",
            )
        )

    if provider is None:
        return validate_context_slice(
            ContextSlice(
                slot=validated_need.slot,
                status="unavailable",
                signals=[],
                may_influence=[],
                processing=validated_need.processing,
                revision="0",
                stop_reason="unavailable",
            )
        )

    raw_slice = provider(validated_need)
    checked = validate_context_slice(raw_slice)

    # Enforce airlock: local_only processing may never influence outbound_query.
    if validated_need.processing == "local_only" or checked.processing == "local_only":
        safe_influence = [item for item in checked.may_influence if item != "outbound_query"]
        effective_processing = "local_only"
    else:
        safe_influence = list(checked.may_influence)
        effective_processing = checked.processing

    # Enforce budget max_nodes bound on returned signals.
    limited_signals = list(checked.signals[: validated_need.budget.max_nodes])
    stop_reason = checked.stop_reason
    if len(checked.signals) > validated_need.budget.max_nodes:
        stop_reason = "budget"

    return validate_context_slice(
        ContextSlice(
            slot=checked.slot,
            status=checked.status,
            signals=limited_signals,
            may_influence=safe_influence,
            processing=effective_processing,
            revision=checked.revision,
            stop_reason=stop_reason,
        )
    )


def select_with_provenance(
    clips: Sequence[Any],
    *,
    plan: SearchPlan,
    max_results: int = 20,
) -> list[dict[str, Any]]:
    """Filter to mixable clips, attach structured ``why_this`` provenance, and return top-K."""
    validated_plan = validate_search_plan(plan)
    query_angles = [q.angle for q in validated_plan.queries]
    rubric_facets = [r.facet for r in validated_plan.rubrics]

    selected: list[dict[str, Any]] = []
    for clip in clips:
        if _clip_field(clip, "can_mix", True) is False:
            continue
        item = _clip_to_dict(clip)
        store_id = str(item.get("store_id") or "")
        tags = [str(t) for t in (item.get("tags") or ())]
        item["why_this"] = {
            "pack_id": "jif/select",
            "store_id": store_id,
            "meaning": validated_plan.meaning,
            "query_angles": query_angles,
            "rubric_facets": rubric_facets,
            "matched_tags": tags[:5],
        }
        selected.append(item)
        if len(selected) >= max_results:
            break
    return selected
