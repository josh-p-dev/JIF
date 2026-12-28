"""JIF search pipeline enforcing S0 privacy, context, and store-permission fences."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from jif.contracts import (
    ContextBudget,
    ContextNeed,
    ContextSlice,
    JifTurn,
    validate_context_need,
    validate_context_slice,
    validate_turn,
)
from jif.stores import PermissionedStore, ReactionClip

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


class JifPipeline:
    """Coordinates contract validation, context isolation, and permissioned store search."""

    def __init__(
        self,
        stores: Sequence[PermissionedStore],
        context_provider: Callable[[ContextNeed], ContextSlice] | None = None,
    ) -> None:
        self._stores = list(stores)
        self._context_provider = context_provider

    def run(self, turn: JifTurn | dict[str, Any]) -> PipelineResult:
        """Execute a validated turn across active stores with all S0 fences enforced."""
        validated_turn = validate_turn(turn)
        context_need = self._build_context_need(validated_turn)
        context_slice = self._resolve_context_slice(validated_turn, context_need)
        outbound_query = self._build_outbound_query(validated_turn, context_slice)

        offline = validated_turn.privacy == "offline"
        scoring_mode = self._resolve_scoring_mode(offline=offline)
        active_stores = self._select_stores(validated_turn.source_ids)
        limit = validated_turn.max_results or 20

        results: list[ReactionClip] = []
        native_tab_results: dict[str, list[ReactionClip]] = {}
        outbound_queries: dict[str, str] = {}

        for store in active_stores:
            outbound_queries[store.store_id] = outbound_query
            clips = store.search(outbound_query, limit=limit, offline=offline)
            if not store.permissions.can_mix:
                native_tab_results[store.store_id] = list(clips)
            else:
                results.extend(clips)

        if (
            results
            and context_slice.signals
            and "local_ranking" in context_slice.may_influence
        ):
            results = self._boost_local_ranking(results, context_slice)

        if validated_turn.max_results is not None:
            results = results[: validated_turn.max_results]

        return PipelineResult(
            results=results,
            native_tab_results=native_tab_results,
            context_need=context_need,
            context_slice=context_slice,
            scoring_mode=scoring_mode,
            outbound_queries=outbound_queries,
        )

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

    def _resolve_context_slice(
        self,
        turn: JifTurn,
        context_need: ContextNeed,
    ) -> ContextSlice:
        if turn.personalization == "off":
            return validate_context_slice(
                ContextSlice(
                    slot=context_need.slot,
                    status="denied",
                    signals=[],
                    may_influence=[],
                    processing="local_only",
                    revision=str(turn.base_revision),
                    stop_reason="policy",
                )
            )

        if self._context_provider is not None:
            return validate_context_slice(self._context_provider(context_need))

        return validate_context_slice(
            ContextSlice(
                slot=context_need.slot,
                status="empty",
                signals=[],
                may_influence=[],
                processing=context_need.processing,
                revision=str(turn.base_revision),
                stop_reason="unavailable",
            )
        )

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
