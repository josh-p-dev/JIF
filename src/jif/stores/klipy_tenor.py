"""KLIPY / Tenor-v2-compatible reaction GIF store with attribution and offline cache fencing."""

from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from jif.stores.base import ReactionClip, StorePermissions

KLIPY_API_ENDPOINT = "https://api.klipy.com/v2/search"
_WHITESPACE_RE = re.compile(r"\s+")
_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_MAX_RETRIES = 2
_BACKOFF_BASE_S = 0.5
_PROVIDER_ATTRIBUTION_LABELS = {
    "klipy": "KLIPY",
    "tenor": "Tenor",
}


def _attribution_for_provider(provider_name: str) -> str:
    """Return a clean attribution label for the configured provider."""
    normalized = provider_name.strip().lower()
    label = _PROVIDER_ATTRIBUTION_LABELS.get(normalized, provider_name.strip() or "KLIPY")
    return f"via {label}"


def _clean_text(raw: Any) -> str:
    """Normalize text values into clean single-line strings."""
    if raw is None:
        return ""
    return _WHITESPACE_RE.sub(" ", str(raw)).strip()


def _extract_tags(query: str, raw_tags: Any, title: str) -> tuple[str, ...]:
    """Derive normalized unique tags from API tags, query, and title."""
    seen: list[str] = []
    if isinstance(raw_tags, list):
        for item in raw_tags:
            tag = _clean_text(item).lower()
            if tag and tag not in seen:
                seen.append(tag)
    for source in (query, title):
        for token in re.findall(r"[A-Za-z0-9]+", source.lower()):
            if len(token) >= 2 and token not in seen:
                seen.append(token)
    return tuple(seen)


def _format_url(media_formats: dict[str, Any], key: str) -> str:
    """Extract a URL from a Tenor-v2 media_formats entry if present."""
    entry = media_formats.get(key)
    if isinstance(entry, dict):
        return _clean_text(entry.get("url"))
    return ""


def _format_dims(media_formats: dict[str, Any], key: str) -> tuple[int | None, int | None]:
    """Extract (width, height) from a Tenor-v2 media_formats entry if present."""
    entry = media_formats.get(key)
    if not isinstance(entry, dict):
        return (None, None)
    dims = entry.get("dims")
    if isinstance(dims, (list, tuple)) and len(dims) >= 2:
        try:
            return (int(dims[0]), int(dims[1]))
        except (TypeError, ValueError):
            return (None, None)
    return (None, None)


def _cache_key(provider_name: str, base_url: str, query: str, limit: int) -> str:
    """Return a deterministic filesystem-safe cache key for a search query."""
    payload = (
        f"{provider_name.strip().lower()}::{base_url.strip()}::"
        f"{query.strip().lower()}::{limit}"
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _clip_to_dict(clip: ReactionClip) -> dict[str, Any]:
    return {
        "clip_id": clip.clip_id,
        "store_id": clip.store_id,
        "title": clip.title,
        "url_or_path": clip.url_or_path,
        "tags": list(clip.tags),
        "description": clip.description,
        "attribution": clip.attribution,
        "metadata": clip.metadata,
    }


def _clip_from_dict(data: dict[str, Any], default_store_id: str) -> ReactionClip:
    return ReactionClip(
        clip_id=str(data["clip_id"]),
        store_id=str(data.get("store_id", default_store_id)),
        title=str(data.get("title", "")),
        url_or_path=str(data.get("url_or_path", "")),
        tags=tuple(str(t) for t in data.get("tags", ())),
        description=str(data.get("description", "")),
        attribution=data.get("attribution"),
        metadata=dict(data.get("metadata", {})),
    )


class KlipyTenorStore:
    """Search public reaction GIFs via KLIPY or any Tenor-v2-compatible endpoint.

    By default, ToS-conservative permissions are applied (``can_index=False``,
    ``can_ai_infer=False``). Callers may pass ``allow_ai_infer=True`` only when
    they explicitly hold a provider license permitting visual inference.
    """

    def __init__(
        self,
        *,
        provider_name: str = "klipy",
        base_url: str = KLIPY_API_ENDPOINT,
        store_id: str | None = None,
        api_key: str | None = None,
        allow_ai_infer: bool = False,
        http_client: Any = None,
        cache_dir: str | Path | None = None,
        user_agent: str = "JIF/0.2 (+https://github.com/josh-p-dev/JIF)",
        min_interval_s: float = 0.25,
        timeout_s: float = 15.0,
    ) -> None:
        normalized_provider = provider_name.strip().lower() or "klipy"
        self.provider_name = normalized_provider
        self.base_url = base_url.strip() or KLIPY_API_ENDPOINT
        self.store_id = store_id if store_id is not None else normalized_provider
        self._api_key = api_key
        self.permissions = StorePermissions(
            can_index=False,
            can_reorder=True,
            can_mix=True,
            can_ai_infer=bool(allow_ai_infer),
            requires_attribution=True,
            privacy_class="external_public",
        )
        self._http_client = http_client
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        self.user_agent = user_agent
        self.min_interval_s = max(0.0, float(min_interval_s))
        self.timeout_s = float(timeout_s)
        self._last_request_monotonic: float = 0.0

    def _throttle(self) -> None:
        if self.min_interval_s <= 0:
            return
        now = time.monotonic()
        elapsed = now - self._last_request_monotonic
        if self._last_request_monotonic > 0 and elapsed < self.min_interval_s:
            time.sleep(self.min_interval_s - elapsed)
        self._last_request_monotonic = time.monotonic()

    def _cache_path(self, query: str, limit: int) -> Path | None:
        if self.cache_dir is None:
            return None
        key = _cache_key(self.provider_name, self.base_url, query, limit)
        return self.cache_dir / f"{key}.json"

    def _load_cache(self, query: str, limit: int) -> list[ReactionClip] | None:
        path = self._cache_path(query, limit)
        if path is None or not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        items = payload.get("clips") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            return None
        return [_clip_from_dict(item, self.store_id) for item in items if isinstance(item, dict)]

    def _save_cache(self, query: str, limit: int, clips: list[ReactionClip]) -> None:
        path = self._cache_path(query, limit)
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "provider": self.provider_name,
            "query": query,
            "limit": limit,
            "clips": [_clip_to_dict(c) for c in clips],
        }
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    def _fetch_json(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        headers = {"User-Agent": self.user_agent, "Accept": "application/json"}
        if self._http_client is not None:
            self._throttle()
            if hasattr(self._http_client, "get"):
                resp = self._http_client.get(
                    url,
                    params=params,
                    headers=headers,
                    timeout=self.timeout_s,
                )
                if hasattr(resp, "raise_for_status"):
                    resp.raise_for_status()
                return resp.json() if hasattr(resp, "json") else resp
            return self._http_client(url, params=params, headers=headers, timeout=self.timeout_s)

        full_url = f"{url}?{urllib.parse.urlencode(params)}"
        last_exc: Exception | None = None
        for attempt in range(_MAX_RETRIES + 1):
            self._throttle()
            req = urllib.request.Request(full_url, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                last_exc = exc
                if exc.code in _RETRYABLE_STATUS_CODES and attempt < _MAX_RETRIES:
                    time.sleep(_BACKOFF_BASE_S * (2**attempt))
                    continue
                raise
            except urllib.error.URLError as exc:
                last_exc = exc
                if attempt < _MAX_RETRIES:
                    time.sleep(_BACKOFF_BASE_S * (2**attempt))
                    continue
                raise
        if last_exc is not None:
            raise last_exc
        raise RuntimeError(f"{self.provider_name} request failed without an exception")

    def _parse_response(self, payload: dict[str, Any], query: str) -> list[ReactionClip]:
        results = payload.get("results")
        if not isinstance(results, list):
            return []

        attribution = _attribution_for_provider(self.provider_name)
        clips: list[ReactionClip] = []
        for item in results:
            if not isinstance(item, dict):
                continue
            raw_formats = item.get("media_formats")
            media_formats = raw_formats if isinstance(raw_formats, dict) else {}

            gif_url = _format_url(media_formats, "gif")
            tinygif_url = _format_url(media_formats, "tinygif")
            webp_url = _format_url(media_formats, "webp")
            mp4_url = _format_url(media_formats, "mp4")
            primary_url = gif_url or tinygif_url or webp_url or mp4_url
            if not primary_url:
                continue

            primary_key = (
                "gif"
                if gif_url
                else ("tinygif" if tinygif_url else ("webp" if webp_url else "mp4"))
            )
            width, height = _format_dims(media_formats, primary_key)

            item_id = _clean_text(item.get("id"))
            description = _clean_text(item.get("content_description"))
            title = _clean_text(item.get("title")) or description or item_id
            tags = _extract_tags(query, item.get("tags"), title)

            clips.append(
                ReactionClip(
                    clip_id=f"{self.provider_name}:{item_id}",
                    store_id=self.store_id,
                    title=title,
                    url_or_path=primary_url,
                    tags=tags,
                    description=description,
                    attribution=attribution,
                    metadata={
                        "provider": self.provider_name,
                        "media_formats": media_formats,
                        "width": width,
                        "height": height,
                        "mp4_url": mp4_url,
                        "webp_url": webp_url,
                        "can_ai_infer": self.permissions.can_ai_infer,
                    },
                )
            )
        return clips

    def search(
        self,
        query: str,
        *,
        limit: int = 20,
        offline: bool = False,
    ) -> list[ReactionClip]:
        """Search KLIPY/Tenor-v2 for GIF reaction clips.

        When ``offline=True``, strictly reads from ``cache_dir`` and never opens
        any network connection.
        """
        bounded_limit = max(1, min(int(limit), 50))

        if offline:
            cached = self._load_cache(query, bounded_limit)
            return cached if cached is not None else []

        params: dict[str, Any] = {
            "q": query,
            "limit": bounded_limit,
        }
        if self._api_key:
            params["key"] = self._api_key

        payload = self._fetch_json(self.base_url, params)
        clips = self._parse_response(payload, query)
        self._save_cache(query, bounded_limit, clips)
        return clips
