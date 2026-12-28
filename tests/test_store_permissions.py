from __future__ import annotations

import socket

import pytest

from jif.contracts import JifTurn
from jif.pipeline import JifPipeline
from jif.stores import (
    GiphyNativeStore,
    LocalReactionStore,
    ReactionClip,
    StorePermissionError,
    assert_store_allows,
)


def test_giphy_native_store_tos_fences_and_offline_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    store = GiphyNativeStore(api_key="test-key")
    clip = ReactionClip(
        clip_id="g-1",
        store_id=store.store_id,
        title="Giphy Cat",
        url_or_path="https://giphy.example/g-1.gif",
        attribution="Powered by GIPHY",
    )

    with pytest.raises(StorePermissionError):
        store.reorder([clip])

    with pytest.raises(StorePermissionError):
        store.mix_with([clip], [])

    with pytest.raises(StorePermissionError):
        store.submit_for_ai([clip])

    with pytest.raises(StorePermissionError):
        assert_store_allows(store, "can_index")

    def _forbid_socket(*args: object, **kwargs: object) -> None:
        raise AssertionError("Outbound socket forbidden in offline mode")

    monkeypatch.setattr(socket, "create_connection", _forbid_socket)
    monkeypatch.setattr(socket.socket, "connect", _forbid_socket)

    assert store.search("cat", offline=True) == []


def test_non_mixable_store_isolated_to_native_tab_results() -> None:
    class _StubGiphyStore(GiphyNativeStore):
        def search(
            self, query: str, *, limit: int = 20, offline: bool = False
        ) -> list[ReactionClip]:
            return [
                ReactionClip(
                    clip_id="giphy-99",
                    store_id=self.store_id,
                    title="Giphy Reaction",
                    url_or_path="https://giphy.example/99.gif",
                    attribution="Powered by GIPHY",
                )
            ]

    local_store = LocalReactionStore()
    local_store.add_clip(
        ReactionClip(
            clip_id="local-1",
            store_id="local",
            title="Local Reaction",
            url_or_path="local://1.gif",
            tags=("reaction",),
        )
    )
    giphy_store = _StubGiphyStore()
    pipeline = JifPipeline(stores=[local_store, giphy_store])

    turn = JifTurn(
        kind="jif.turn.v1",
        session_id="sess-mix",
        base_revision=0,
        text="reaction",
        privacy="local_models",
        personalization="off",
    )
    result = pipeline.run(turn)

    result_ids = {c.clip_id for c in result.results}
    native_ids = {c.clip_id for c in result.native_tab_results.get(giphy_store.store_id, [])}

    assert "local-1" in result_ids
    assert "giphy-99" not in result_ids
    assert "giphy-99" in native_ids
    local_store.close()


def test_local_reaction_store_fts5_and_permissions() -> None:
    store = LocalReactionStore()
    perms = store.permissions
    assert perms.can_index is True
    assert perms.can_reorder is True
    assert perms.can_mix is True
    assert perms.can_ai_infer is True

    count = store.index_clips(
        [
            ReactionClip(
                clip_id="c1",
                store_id="local",
                title="Surprised Cat",
                url_or_path="local://cat.gif",
                tags=("cat", "surprised"),
                description="A very surprised cat",
            ),
            ReactionClip(
                clip_id="c2",
                store_id="local",
                title="Sleepy Dog",
                url_or_path="local://dog.gif",
                tags=("dog", "sleepy"),
                description="A sleepy dog",
            ),
        ]
    )
    assert count == 2

    hits = store.search("cat")
    assert [c.clip_id for c in hits] == ["c1"]

    punct_hits = store.search("cat:dog?*()")
    assert {c.clip_id for c in punct_hits} == {"c1", "c2"}
    store.close()
