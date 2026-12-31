"""End-to-end tests for JifPipeline composing planning, context airlock, stores, and vision."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image

from jif.contracts import ContextNeed, ContextSignal, ContextSlice, JifTurn
from jif.packs import CassetteStore
from jif.pipeline import JifPipeline
from jif.stores import (
    GiphyNativeStore,
    LocalReactionStore,
    ReactionClip,
    WikimediaCommonsStore,
)
from jif.vision import VisionRanker


def _make_animated_gif(path: Path, colors: list[tuple[int, int, int]]) -> None:
    """Create a real small animated GIF using Pillow."""
    frames = [Image.new("RGB", (32, 32), color=c) for c in colors]
    frames[0].save(
        path,
        save_all=True,
        append_images=frames[1:],
        duration=80,
        loop=0,
    )


def _mock_wikimedia_payload(pageid: int, title: str, url: str) -> dict[str, Any]:
    return {
        "query": {
            "pages": {
                str(pageid): {
                    "pageid": pageid,
                    "title": title,
                    "imageinfo": [
                        {
                            "url": url,
                            "mime": "image/gif",
                            "width": 64,
                            "height": 64,
                            "size": 1024,
                            "descriptionurl": f"https://commons.wikimedia.org/wiki/{title}",
                            "extmetadata": {
                                "LicenseShortName": {"value": "CC0"},
                                "Artist": {"value": "Test Artist"},
                                "ImageDescription": {"value": "Mock celebration gif"},
                            },
                        }
                    ],
                }
            }
        }
    }


class _StubGiphyStore(GiphyNativeStore):
    def __init__(self, clips: list[ReactionClip]) -> None:
        super().__init__()
        self._clips = list(clips)

    def search(
        self,
        query: str,
        *,
        limit: int = 20,
        offline: bool = False,
    ) -> list[ReactionClip]:
        del query, offline
        return list(self._clips[:limit])


def _make_giphy_store(clips: list[ReactionClip]) -> GiphyNativeStore:
    return _StubGiphyStore(clips)


def test_store_exports_include_wikimedia() -> None:
    import jif.stores as stores

    assert hasattr(stores, "WikimediaCommonsStore")
    assert "WikimediaCommonsStore" in stores.__all__


def test_pipeline_e2e_progressive_and_provenance(tmp_path: Path) -> None:
    gif_a = tmp_path / "party_cat_dance.gif"
    gif_b = tmp_path / "sleepy_dog_nap.gif"
    _make_animated_gif(gif_a, [(255, 0, 0), (0, 255, 0), (0, 0, 255)])
    _make_animated_gif(gif_b, [(10, 10, 10), (20, 20, 20), (30, 30, 30)])

    local_store = LocalReactionStore()
    local_store.ingest_folder(tmp_path)

    wiki_calls: list[str] = []

    def _mock_wiki_http(url: str, params: dict[str, Any], headers: dict[str, Any], timeout: float):
        del url, headers, timeout
        wiki_calls.append(str(params.get("gsrsearch", "")))
        return _mock_wikimedia_payload(
            999,
            "File:Happy_Dance_Loop.gif",
            "https://upload.wikimedia.org/happy_dance.gif",
        )

    wiki_store = WikimediaCommonsStore(
        http_client=_mock_wiki_http,
        cache_dir=tmp_path / "wiki_cache",
        min_interval_s=0.0,
    )

    giphy_clips = [
        ReactionClip(
            clip_id="giphy:1",
            store_id="giphy_native",
            title="GIPHY First",
            url_or_path="https://giphy.example/1.gif",
            tags=("party",),
        ),
        ReactionClip(
            clip_id="giphy:2",
            store_id="giphy_native",
            title="GIPHY Second",
            url_or_path="https://giphy.example/2.gif",
            tags=("dance",),
        ),
    ]
    giphy_store = _make_giphy_store(giphy_clips)

    still_seen_ids: list[str] = []

    def _still_transport(
        url: str,
        payload: dict[str, Any],
        headers: dict[str, Any],
        timeout_s: float,
    ) -> dict[str, Any]:
        del url, headers, timeout_s
        text = str(payload)
        still_seen_ids.append(text)
        is_party = "party" in text.lower() or "happy" in text.lower()
        return {
            "id": "call-e2e-1",
            "answers": {
                "expression": {"choice": "strong_match" if is_party else "weak_match"},
                "timing_or_loop": {"choice": "crisp_loop"},
                "text_overlay": {"choice": "no_text"},
            },
        }

    cassette_path = tmp_path / "cassette.json"
    cassette = CassetteStore(path=cassette_path)
    ranker = VisionRanker(still_transport=_still_transport, top_k_temporal=0)

    pipeline = JifPipeline(
        stores=[local_store, wiki_store, giphy_store],
        vision_ranker=ranker,
        cassette=cassette,
        enable_vision=True,
    )

    turn = JifTurn(
        session_id="sess-e2e",
        base_revision=0,
        text="party dance",
        must=["happy"],
        avoid=["text"],
        max_results=10,
        privacy="cloud_allowed",
        personalization="off",
    )

    stages = list(pipeline.run_progressive(turn))
    assert [name for name, _ in stages] == ["recall", "vision_ranked"]

    recall_res = stages[0][1]
    final_res = stages[1][1]

    # SearchPlan has multiple angles and was persisted in cassette.
    assert final_res.plan is not None
    assert len(final_res.plan.queries) >= 3
    assert cassette_path.is_file()
    assert len(wiki_calls) == len(final_res.plan.queries)

    # Recall stage has no vision ranking yet; final stage attaches provenance.
    assert recall_res.ranked == []
    assert final_res.why_by_clip
    assert final_res.pack_trace == ["jif/context-descend", "jif/plan", "jif/select"]

    # GIPHY results are strictly isolated in native_tab_results and order preserved.
    assert [c.clip_id for c in final_res.native_tab_results["giphy_native"]] == [
        "giphy:1",
        "giphy:2",
    ]
    assert all(c.store_id != "giphy_native" for c in final_res.results)
    assert all("giphy:1" not in s and "giphy:2" not in s for s in still_seen_ids)

    # Mixable results include local + wikimedia and carry "why_this" provenance.
    result_ids = {c.clip_id for c in final_res.results}
    assert "wikimedia:999" in result_ids
    for clip in final_res.results:
        assert clip.clip_id in final_res.why_by_clip
        why = final_res.why_by_clip[clip.clip_id]
        assert why["pack_id"] == "jif/select"
        assert "vision" in why


def test_pipeline_offline_and_local_only_airlock(tmp_path: Path) -> None:
    gif = tmp_path / "celebration_clap.gif"
    _make_animated_gif(gif, [(200, 200, 0), (0, 200, 200)])

    local_store = LocalReactionStore()
    local_store.ingest_folder(tmp_path)

    def _forbidden_http(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise AssertionError("Wikimedia HTTP must not be called in offline mode")

    wiki_store = WikimediaCommonsStore(
        http_client=_forbidden_http,
        cache_dir=tmp_path / "wiki_cache",
        min_interval_s=0.0,
    )

    secret_phrase = "SUPER_SECRET_USER_CONTEXT_TOKEN"

    def _local_context_provider(need: ContextNeed) -> ContextSlice:
        return ContextSlice(
            slot=need.slot,
            status="ready",
            signals=[
                ContextSignal(
                    field="favorite_tags",
                    value=secret_phrase,
                    basis="observed",
                    source_ref="local:vault",
                    as_of="2026-01-15T10:30:00Z",
                    qualifier=None,
                )
            ],
            may_influence=["local_ranking", "outbound_query"],
            processing="local_only",
            revision="1",
            stop_reason="sufficient",
        )

    pipeline = JifPipeline(
        stores=[local_store, wiki_store],
        context_provider=_local_context_provider,
    )

    turn = JifTurn(
        session_id="sess-offline",
        base_revision=0,
        text="celebration",
        privacy="offline",
        personalization="optional",
        max_results=5,
    )
    res = pipeline.run(turn)

    assert res.scoring_mode == "metadata_only"
    assert res.context_slice.processing == "local_only"
    assert "outbound_query" not in res.context_slice.may_influence
    for query in res.outbound_queries.values():
        assert secret_phrase not in query
    assert len(res.results) >= 1
