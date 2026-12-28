"""Opt-in isolated provider-native GIPHY store with fail-closed ToS fences."""

from __future__ import annotations

from typing import Any

import httpx

from jif.stores.base import ReactionClip, StorePermissions, assert_store_allows

_GIPHY_SEARCH_URL = "https://api.giphy.com/v1/gifs/search"
_GIPHY_ATTRIBUTION = "Powered by GIPHY"


class GiphyNativeStore:
    """Isolated GIPHY provider-native tab store; never indexed, mixed, or reordered."""

    permissions = StorePermissions(
        can_index=False,
        can_reorder=False,
        can_mix=False,
        can_ai_infer=False,
        requires_attribution=True,
        privacy_class="external_native",
    )

    def __init__(
        self,
        api_key: str | None = None,
        http_client: Any = None,
        store_id: str = "giphy_native",
    ) -> None:
        self._api_key = api_key
        self._http_client = http_client
        self.store_id = store_id

    def reorder(self, clips: list[ReactionClip]) -> list[ReactionClip]:
        """Fail closed: GIPHY results must never be reordered."""
        assert_store_allows(self, "can_reorder")
        return clips

    def mix_with(
        self,
        clips: list[ReactionClip],
        other: list[ReactionClip],
    ) -> list[ReactionClip]:
        """Fail closed: GIPHY results must never be mixed with other stores."""
        assert_store_allows(self, "can_mix")
        return [*clips, *other]

    def submit_for_ai(self, clips: list[ReactionClip]) -> Any:
        """Fail closed: GIPHY results must never be submitted for AI inference."""
        assert_store_allows(self, "can_ai_infer")
        return None

    def search(
        self,
        query: str,
        *,
        limit: int = 20,
        offline: bool = False,
    ) -> list[ReactionClip]:
        """Query GIPHY in online mode; return empty with zero sockets when offline."""
        if offline or (not self._api_key and self._http_client is None):
            return []

        params = {
            "api_key": self._api_key or "",
            "q": query,
            "limit": limit,
        }
        if self._http_client is not None:
            response = self._http_client.get(_GIPHY_SEARCH_URL, params=params)
        else:
            response = httpx.get(_GIPHY_SEARCH_URL, params=params, timeout=10.0)
        response.raise_for_status()
        payload = response.json()

        clips: list[ReactionClip] = []
        for item in payload.get("data", []):
            images = item.get("images", {})
            original = images.get("original", {})
            url = original.get("url") or item.get("url", "")
            clips.append(
                ReactionClip(
                    clip_id=str(item.get("id", "")),
                    store_id=self.store_id,
                    title=str(item.get("title", "")),
                    url_or_path=str(url),
                    attribution=_GIPHY_ATTRIBUTION,
                )
            )
        return clips
