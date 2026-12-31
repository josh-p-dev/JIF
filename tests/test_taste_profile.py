"""Tests for local-only audience taste profile store and context isolation."""

from __future__ import annotations

from jif.contracts import (
    ContextBudget,
    ContextNeed,
    JifTurn,
    validate_context_slice,
)
from jif.pipeline import JifPipeline
from jif.stores.base import ReactionClip, StorePermissions
from jif.taste import TasteProfileStore


def _make_need(mode: str = "optional") -> ContextNeed:
    return ContextNeed(
        slot="reaction_ranking",
        mode=mode,
        purpose="rank local reaction clips",
        decision="reorder_local_results",
        scopes=["taste"],
        fields=["prefer_tag", "avoid_tag"],
        may_influence=["local_ranking"],
        processing="local_only",
        budget=ContextBudget(
            max_nodes=16,
            max_depth=2,
            max_model_calls=0,
            max_tokens=256,
            deadline_ms=100,
        ),
    )


class _SpyStore:
    def __init__(self, store_id: str = "spy_store") -> None:
        self.store_id = store_id
        self.permissions = StorePermissions(
            can_index=True,
            can_reorder=True,
            can_mix=True,
            can_ai_infer=True,
            requires_attribution=False,
            privacy_class="local",
        )
        self.queries: list[str] = []

    def search(self, query: str, *, limit: int = 20, offline: bool = False) -> list[ReactionClip]:
        self.queries.append(query)
        return [
            ReactionClip(
                clip_id="clip-1",
                store_id=self.store_id,
                title="Thumbs up",
                url_or_path="local://thumbs_up.gif",
                tags=("polite", "approval"),
            )
        ]


def test_profile_isolation_and_reset() -> None:
    with TasteProfileStore() as store:
        work_clip = ReactionClip(
            clip_id="w1",
            store_id="local",
            title="Polite nod",
            url_or_path="local://nod.gif",
            tags=("professional", "nod"),
        )
        discord_clip = ReactionClip(
            clip_id="d1",
            store_id="local",
            title="Chaos meme",
            url_or_path="local://chaos.gif",
            tags=("chaotic", "meme"),
        )
        store.record_pick(work_clip, audience="work_slack", query="ok")
        store.record_exclude("snark", audience="work_slack")
        store.record_pin("tone", "polite", audience="work_slack")

        store.record_pick(discord_clip, audience="friends_discord", query="lol")
        store.record_pick(discord_clip, audience="friends_discord", query="lmao")

        assert store.list_profiles() == ["friends_discord", "work_slack"]

        work_summary = store.summarize_profile("work_slack")
        assert work_summary["audience"] == "work_slack"
        assert work_summary["total_picks"] == 1
        assert work_summary["avoided_tags"] == ["snark"]
        assert [t["tag"] for t in work_summary["top_tags"]] == ["nod", "professional"]
        assert work_summary["revision"] == 3

        discord_summary = store.summarize_profile("friends_discord")
        assert discord_summary["audience"] == "friends_discord"
        assert discord_summary["total_picks"] == 2
        assert discord_summary["avoided_tags"] == []
        assert [t["tag"] for t in discord_summary["top_tags"]] == ["chaotic", "meme"]

        store.reset_profile("work_slack")
        assert store.list_profiles() == ["friends_discord"]
        assert store.summarize_profile("work_slack")["total_picks"] == 0
        assert store.summarize_profile("friends_discord")["total_picks"] == 2


def test_build_context_slice_forbidden_denied() -> None:
    with TasteProfileStore() as store:
        clip = ReactionClip(
            clip_id="c1",
            store_id="local",
            title="Wave",
            url_or_path="local://wave.gif",
            tags=("secret_tag",),
        )
        store.record_pick(clip, audience="work_slack")
        denied = store.build_context_slice(_make_need(mode="forbidden"), audience="work_slack")
        validate_context_slice(denied)
        assert denied.status == "denied"
        assert denied.signals == []
        assert denied.may_influence == []
        assert denied.processing == "local_only"
        assert denied.stop_reason == "policy"


def test_build_context_slice_valid_and_local_only() -> None:
    with TasteProfileStore() as store:
        clip = ReactionClip(
            clip_id="c2",
            store_id="local",
            title="High five",
            url_or_path="local://highfive.gif",
            tags=("celebrate", "teamwork"),
        )
        store.record_pick(clip, audience="work_slack")
        store.record_exclude("cringe", audience="work_slack")
        store.record_pin("expression", "smile", audience="work_slack")

        ctx_slice = store.build_context_slice(_make_need(mode="optional"), audience="work_slack")
        validate_context_slice(ctx_slice)
        assert ctx_slice.status == "ready"
        assert ctx_slice.processing == "local_only"
        assert ctx_slice.may_influence == ["local_ranking"]

        fields_and_values = {(s.field, s.value) for s in ctx_slice.signals}
        assert ("prefer_tag", "celebrate") in fields_and_values
        assert ("prefer_tag", "teamwork") in fields_and_values
        assert ("avoid_tag", "cringe") in fields_and_values
        assert ("pin_expression", "smile") in fields_and_values


def test_pipeline_integration_zero_taste_leakage() -> None:
    secret_prefer = "SECRET_TASTE_PREFER_XYZ9"
    secret_avoid = "SECRET_TASTE_AVOID_XYZ9"
    secret_pin = "SECRET_TASTE_PIN_XYZ9"

    with TasteProfileStore() as store:
        store.record_pick(
            ReactionClip(
                clip_id="s1",
                store_id="local",
                title="Secret clip",
                url_or_path="local://secret.gif",
                tags=(secret_prefer,),
            ),
            audience="work_slack",
        )
        store.record_exclude(secret_avoid, audience="work_slack")
        store.record_pin("vibe", secret_pin, audience="work_slack")

        spy_store = _SpyStore()
        pipeline = JifPipeline(
            stores=[spy_store],
            context_provider=store.as_context_provider(audience="work_slack"),
        )
        turn = JifTurn(
            kind="jif.turn.v1",
            session_id="sess-taste",
            base_revision=0,
            text="thumbs up gif",
            privacy="local_models",
            personalization="optional",
        )
        result = pipeline.run(turn)

        assert result.context_slice.processing == "local_only"
        assert result.context_slice.may_influence == ["local_ranking"]
        assert result.context_slice.status == "ready"
        assert len(spy_store.queries) == 1
        for query in (*spy_store.queries, *result.outbound_queries.values()):
            assert secret_prefer not in query
            assert secret_avoid not in query
            assert secret_pin not in query
