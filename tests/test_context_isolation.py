from __future__ import annotations

import socket

import pytest

from jif.contracts import ContextNeed, ContextSignal, ContextSlice, JifTurn, Pin
from jif.pipeline import JifPipeline
from jif.session import JifSession
from jif.stores import GiphyNativeStore, LocalReactionStore, ReactionClip, StorePermissions


class _SpyContextProvider:
    def __init__(self, slice_to_return: ContextSlice) -> None:
        self.read_count = 0
        self._slice = slice_to_return

    def __call__(self, need: ContextNeed) -> ContextSlice:
        self.read_count += 1
        return self._slice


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
                title="Happy cat",
                url_or_path="local://happy_cat.gif",
                tags=("cat", "happy"),
            )
        ]


def test_personalization_off_never_reads_context_provider() -> None:
    secret_slice = ContextSlice(
        kind="context.slice.v1",
        slot="reaction_ranking",
        status="ready",
        signals=[
            ContextSignal(
                field="project",
                value="SHOULD_NOT_BE_READ",
                basis="declared",
                source_ref="local:secret",
                as_of="2026-01-15T10:30:00Z",
                qualifier=None,
            )
        ],
        may_influence=["local_ranking"],
        processing="local_only",
        revision="1",
        stop_reason="sufficient",
    )
    spy_provider = _SpyContextProvider(secret_slice)
    store = LocalReactionStore()
    pipeline = JifPipeline(stores=[store], context_provider=spy_provider)

    turn = JifTurn(
        kind="jif.turn.v1",
        session_id="sess-off",
        base_revision=0,
        text="happy cat",
        privacy="offline",
        personalization="off",
    )
    result = pipeline.run(turn)

    assert spy_provider.read_count == 0
    assert result.context_need.mode == "forbidden"
    assert result.context_slice.status == "denied"
    assert result.context_slice.signals == []
    store.close()


def test_local_ranking_context_never_leaks_to_outbound_queries() -> None:
    secret = "SECRET_INTERNAL_PROJECT_X99"
    private_slice = ContextSlice(
        kind="context.slice.v1",
        slot="reaction_ranking",
        status="ready",
        signals=[
            ContextSignal(
                field="internal_codename",
                value=secret,
                basis="observed",
                source_ref="local:vault/note",
                as_of="2026-01-15T10:30:00Z",
                qualifier=None,
            )
        ],
        may_influence=["local_ranking"],
        processing="local_only",
        revision="2",
        stop_reason="sufficient",
    )
    spy_provider = _SpyContextProvider(private_slice)
    spy_store = _SpyStore()
    pipeline = JifPipeline(stores=[spy_store], context_provider=spy_provider)

    turn = JifTurn(
        kind="jif.turn.v1",
        session_id="sess-leak",
        base_revision=0,
        text="celebration gif",
        privacy="local_models",
        personalization="optional",
    )
    result = pipeline.run(turn)

    assert spy_provider.read_count == 1
    assert len(spy_store.queries) == 1
    for q in spy_store.queries:
        assert secret not in q
    for q in result.outbound_queries.values():
        assert secret not in q


def test_offline_privacy_blocks_outbound_sockets(monkeypatch: pytest.MonkeyPatch) -> None:
    def _forbid_socket(*args: object, **kwargs: object) -> None:
        raise AssertionError("Outbound socket forbidden in offline mode")

    monkeypatch.setattr(socket, "create_connection", _forbid_socket)
    monkeypatch.setattr(socket.socket, "connect", _forbid_socket)

    local_store = LocalReactionStore()
    local_store.add_clip(
        ReactionClip(
            clip_id="local-1",
            store_id="local",
            title="Cat dance",
            url_or_path="local://cat_dance.gif",
            tags=("cat", "dance"),
        )
    )
    giphy_store = GiphyNativeStore(api_key="dummy-key")
    pipeline = JifPipeline(stores=[local_store, giphy_store])

    turn = JifTurn(
        kind="jif.turn.v1",
        session_id="sess-offline",
        base_revision=0,
        text="cat dance",
        privacy="offline",
        personalization="off",
    )
    result = pipeline.run(turn)

    assert result.scoring_mode == "metadata_only"
    assert len(result.results) == 1
    assert result.native_tab_results.get("giphy_native", []) == []
    local_store.close()


def test_session_apply_turn_clear_undo_and_barge_in() -> None:
    session = JifSession(session_id="sess-state")
    session.pin("clip-a", "expression")

    turn1 = JifTurn(
        kind="jif.turn.v1",
        session_id="sess-state",
        base_revision=0,
        text="add must constraint",
        privacy="offline",
        personalization="off",
        must=["cat"],
        avoid=["text_overlay"],
    )
    state1 = session.apply_turn(turn1)
    assert state1.revision == 1
    assert Pin(clip_id="clip-a", facet="expression") in state1.pins
    assert "cat" in state1.must
    assert "text_overlay" in state1.avoid

    turn2 = JifTurn(
        kind="jif.turn.v1",
        session_id="sess-state",
        base_revision=1,
        text="clear pins only",
        privacy="offline",
        personalization="off",
        clear=["pins"],
    )
    state2 = session.apply_turn(turn2)
    assert state2.revision == 2
    assert state2.pins == []
    assert "cat" in state2.must

    restored = session.undo()
    assert restored.revision == 1
    assert Pin(clip_id="clip-a", facet="expression") in restored.pins

    session.tts_active = True
    session.active_search_jobs.add("job-42")
    barge_result = session.barge_in()
    assert session.tts_active is False
    assert "job-42" in session.active_search_jobs
    assert barge_result["tts_silenced"] is True
    assert barge_result["active_search_jobs_preserved"] == 1
