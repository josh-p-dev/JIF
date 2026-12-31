"""JIF search pipeline enforcing S0 privacy, context, and store-permission fences."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any

from jif.contracts import (
    ContextBudget,
    ContextNeed,
    ContextSlice,
    JifTurn,
    SearchPlan,
    validate_context_need,
    validate_turn,
)
from jif.packs import (
    CassetteStore,
    build_search_plan,
    run_context_descend,
    select_with_provenance,
)
from jif.stores import PermissionedStore, ReactionClip
from jif.vision import RankedClip, VisionRanker

_DEFAULT_CONTEXT_SLOT = "reaction_search"


@dataclass
class PipelineResult:
    """Output of a single JIF pipeline execution."""

    results: list[ReactionClip]
    native_tab_results: dict[str, list[ReactionClip]]
    context_need: ContextNeed
    context_slice: ContextSlice
    scoring_mode: str
    outbound_queries: dict[str, str]
    plan: SearchPlan | None = None
    ranked: list[RankedClip] = field(default_factory=list)
    why_by_clip: dict[str, dict[str, Any]] = field(default_factory=dict)
    pack_trace: list[str] = field(default_factory=list)


class JifPipeline:
    """Coordinates contract validation, context isolation, search planning, and vision ranking."""

    def __init__(
        self,
        stores: Sequence[PermissionedStore],
        context_provider: Callable[[ContextNeed], ContextSlice] | None = None,
        *,
        vision_ranker: VisionRanker | None = None,
        cassette: CassetteStore | None = None,
        enable_vision: bool = True,
    ) -> None:
        self._stores = list(stores)
        self._context_provider = context_provider
        self._vision_ranker = vision_ranker if vision_ranker is not None else VisionRanker()
        self._cassette = cassette
        self._enable_vision = enable_vision

    def run(self, turn: JifTurn | dict[str, Any]) -> PipelineResult:
        """Execute a validated turn across active stores with all S0 fences enforced."""
        last_result: PipelineResult | None = None
        for _stage, result in self.run_progressive(turn):
            last_result = result
        assert last_result is not None
        return last_result

    def run_progressive(
        self,
        turn: JifTurn | dict[str, Any],
    ) -> Iterator[tuple[str, PipelineResult]]:
        """Execute a turn in two stages: immediate ``recall`` followed by ``vision_ranked``."""
        validated_turn = validate_turn(turn)
        context_need = self._build_context_need(validated_turn)
        context_slice = run_context_descend(context_need, self._context_provider)
        outbound_query = self._build_outbound_query(validated_turn, context_slice)

        plan = build_search_plan(validated_turn, cassette=self._cassette)
        pack_trace: list[str] = ["jif/context-descend", "jif/plan"]

        offline = validated_turn.privacy == "offline"
        scoring_mode = self._resolve_scoring_mode(offline=offline)
        active_stores = self._select_stores(validated_turn.source_ids)
        store_by_id = {store.store_id: store for store in active_stores}
        limit = validated_turn.max_results or 20

        recall_results: list[ReactionClip] = []
        seen_clip_ids: set[str] = set()
        native_tab_results: dict[str, list[ReactionClip]] = {}
        outbound_queries: dict[str, str] = {}

        # Stage 1: Recall across isolated native tabs and mixable stores.
        for store in active_stores:
            outbound_queries[store.store_id] = outbound_query
            if not store.permissions.can_mix:
                clips = store.search(outbound_query, limit=limit, offline=offline)
                native_tab_results[store.store_id] = list(clips)
                continue

            angle_queries = (
                plan.queries
                if validated_turn.privacy == "cloud_allowed"
                else plan.queries[:1]
            )
            for angle_query in angle_queries:
                clips = store.search(angle_query.text, limit=limit, offline=offline)
                for clip in clips:
                    if clip.clip_id not in seen_clip_ids:
                        seen_clip_ids.add(clip.clip_id)
                        recall_results.append(clip)

        recall_limited = (
            recall_results[: validated_turn.max_results]
            if validated_turn.max_results is not None
            else list(recall_results)
        )
        recall_stage_result = PipelineResult(
            results=recall_limited,
            native_tab_results={k: list(v) for k, v in native_tab_results.items()},
            context_need=context_need,
            context_slice=context_slice,
            scoring_mode=scoring_mode,
            outbound_queries=dict(outbound_queries),
            plan=plan,
            ranked=[],
            why_by_clip={},
            pack_trace=list(pack_trace),
        )
        yield ("recall", recall_stage_result)

        # Stage 2: Vision ranking (strictly for can_ai_infer=True mixable clips) + provenance.
        ranked: list[RankedClip] = []
        final_results: list[ReactionClip] = list(recall_results)

        if self._enable_vision and final_results:
            ai_allowed_clips: list[ReactionClip] = []
            ai_blocked_clips: list[ReactionClip] = []
            for clip in final_results:
                store = store_by_id.get(clip.store_id)
                if store is not None and store.permissions.can_ai_infer:
                    ai_allowed_clips.append(clip)
                else:
                    ai_blocked_clips.append(clip)

            if ai_allowed_clips:
                vision_offline = validated_turn.privacy in ("offline", "local_models")
                ranked = self._vision_ranker.rank(
                    ai_allowed_clips,
                    plan=plan,
                    query=outbound_query,
                    context_slice=context_slice,
                    store_by_id=store_by_id,
                    offline=vision_offline,
                )
                final_results = [item.clip for item in ranked] + ai_blocked_clips
                if ranked and not offline:
                    scoring_mode = ranked[0].provenance.scoring_mode
        elif (
            final_results
            and context_slice.signals
            and "local_ranking" in context_slice.may_influence
        ):
            final_results = self._boost_local_ranking(final_results, context_slice)

        selected_items = select_with_provenance(
            final_results,
            plan=plan,
            max_results=limit,
        )
        pack_trace.append("jif/select")

        ranked_by_id = {item.clip.clip_id: item for item in ranked}
        why_by_clip: dict[str, dict[str, Any]] = {}
        for item in selected_items:
            clip_id = str(item.get("clip_id") or "")
            why = dict(item.get("why_this") or {})
            ranked_entry = ranked_by_id.get(clip_id)
            if ranked_entry is not None:
                why["vision"] = ranked_entry.provenance.to_dict()
            why_by_clip[clip_id] = why

        if validated_turn.max_results is not None:
            final_results = final_results[: validated_turn.max_results]

        final_stage_result = PipelineResult(
            results=final_results,
            native_tab_results=native_tab_results,
            context_need=context_need,
            context_slice=context_slice,
            scoring_mode=scoring_mode,
            outbound_queries=outbound_queries,
            plan=plan,
            ranked=ranked,
            why_by_clip=why_by_clip,
            pack_trace=pack_trace,
        )
        yield ("vision_ranked", final_stage_result)

    @staticmethod
    def _build_context_need(turn: JifTurn) -> ContextNeed:
        mode = "forbidden" if turn.personalization == "off" else turn.personalization
        processing = (
            "local_only"
            if turn.privacy in ("offline", "local_models")
            else "approved_destinations"
        )
        need = ContextNeed(
            slot=_DEFAULT_CONTEXT_SLOT,
            mode=mode,
            purpose="Personalize reaction clip ranking locally",
            decision="Rank candidate reaction clips for the current turn",
            scopes=["session_preferences"],
            fields=["tone", "audience", "favorite_tags"],
            may_influence=["local_ranking"],
            processing=processing,
            budget=ContextBudget(
                max_nodes=8,
                max_depth=2,
                max_model_calls=0,
                max_tokens=512,
                deadline_ms=250,
            ),
        )
        return validate_context_need(need)

    @staticmethod
    def _build_outbound_query(turn: JifTurn, context_slice: ContextSlice) -> str:
        parts = [turn.text.strip()]
        if turn.must:
            parts.extend(item.strip() for item in turn.must if item.strip())

        if (
            "outbound_query" in context_slice.may_influence
            and context_slice.processing == "approved_destinations"
        ):
            for signal in context_slice.signals:
                text = str(signal.value).strip()
                if text:
                    parts.append(text)

        return " ".join(part for part in parts if part)

    @staticmethod
    def _resolve_scoring_mode(*, offline: bool) -> str:
        if offline:
            return "metadata_only"
        try:
            import smartscript_depot
        except ImportError:
            return "metadata_only"
        if callable(getattr(smartscript_depot, "do", None)):
            return "smartscript_depot"
        return "metadata_only"

    def _select_stores(
        self,
        source_ids: list[str] | None,
    ) -> list[PermissionedStore]:
        if source_ids is None:
            return list(self._stores)
        allowed = set(source_ids)
        return [store for store in self._stores if store.store_id in allowed]

    @staticmethod
    def _boost_local_ranking(
        clips: list[ReactionClip],
        context_slice: ContextSlice,
    ) -> list[ReactionClip]:
        terms = [
            str(signal.value).strip().lower()
            for signal in context_slice.signals
            if str(signal.value).strip()
        ]
        if not terms:
            return clips

        def _score(clip: ReactionClip) -> int:
            haystack = " ".join(
                (clip.title, clip.description, " ".join(clip.tags))
            ).lower()
            return sum(1 for term in terms if term in haystack)

        return sorted(clips, key=_score, reverse=True)
