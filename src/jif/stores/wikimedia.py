"""Wikimedia Commons reaction GIF store with attribution and offline cache fencing."""

from __future__ import annotations

import hashlib
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from jif.stores.base import ReactionClip, StorePermissions

API_ENDPOINT = "https://commons.wikimedia.org/w/api.php"
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")
_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
_MAX_RETRIES = 2
_BACKOFF_BASE_S = 0.5


def _strip_html(raw: str | None) -> str:
    """Strip HTML tags and unescape HTML entities into clean single-line text."""
    if not raw:
        return ""
    text = _HTML_TAG_RE.sub(" ", str(raw))
    text = html.unescape(text)
    return _WHITESPACE_RE.sub(" ", text).strip()


def _clean_title(title: str) -> str:
    """Remove leading 'File:' prefix and extension from a Commons title."""
    cleaned = title.strip()
    if cleaned.lower().startswith("file:"):
        cleaned = cleaned[5:]
    cleaned = re.sub(r"\.[A-Za-z0-9]{2,5}$", "", cleaned)
    return _WHITESPACE_RE.sub(" ", cleaned.replace("_", " ")).strip()


def _extract_tags(query: str, title: str) -> tuple[str, ...]:
    """Derive normalized unique tags from the search query and clip title."""
    seen: list[str] = []
    for source in (query, title):
        for token in re.findall(r"[A-Za-z0-9]+", source.lower()):
            if len(token) >= 2 and token not in seen:
                seen.append(token)
    return tuple(seen)


def _ext_value(extmetadata: dict[str, Any], key: str) -> str:
    """Safely extract a string value from MediaWiki imageinfo extmetadata."""
    entry = extmetadata.get(key)
    if isinstance(entry, dict):
        return _strip_html(entry.get("value"))
    if isinstance(entry, str):
        return _strip_html(entry)
    return ""


def _cache_key(query: str, limit: int) -> str:
    """Return a deterministic filesystem-safe cache key for a search query."""
    payload = f"{query.strip().lower()}::{limit}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:24]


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


class WikimediaCommonsStore:
    """Search and optionally download public GIFs from Wikimedia Commons."""

    permissions = StorePermissions(
        can_index=True,
        can_reorder=True,
        can_mix=True,
        can_ai_infer=True,
        requires_attribution=True,
        privacy_class="external_public",
    )

    def __init__(
        self,
        *,
        store_id: str = "wikimedia",
        http_client: Any = None,
        cache_dir: str | Path | None = None,
        user_agent: str = "JIF/0.2 (+https://github.com/josh-p-dev/JIF)",
        min_interval_s: float = 0.25,
        timeout_s: float = 15.0,
    ) -> None:
        self.store_id = store_id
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
        return self.cache_dir / f"{_cache_key(query, limit)}.json"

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
        raise RuntimeError("Wikimedia Commons request failed without an exception")

    def _parse_response(self, payload: dict[str, Any], query: str) -> list[ReactionClip]:
        pages = payload.get("query", {}).get("pages", {})
        if not isinstance(pages, dict):
            return []

        clips: list[ReactionClip] = []
        for page in pages.values():
            if not isinstance(page, dict):
                continue
            imageinfo_list = page.get("imageinfo")
            if not isinstance(imageinfo_list, list) or not imageinfo_list:
                continue
            info = imageinfo_list[0]
            if not isinstance(info, dict):
                continue
            image_url = str(info.get("url") or "")
            if not image_url:
                continue

            pageid = page.get("pageid", "")
            raw_title = str(page.get("title") or "")
            title = _clean_title(raw_title)
            raw_ext = info.get("extmetadata")
            extmetadata = raw_ext if isinstance(raw_ext, dict) else {}

            license_short = _ext_value(extmetadata, "LicenseShortName") or "Unknown"
            artist = _ext_value(extmetadata, "Artist") or "Unknown"
            description = _ext_value(extmetadata, "ImageDescription")
            attribution = f"{artist} ({license_short}) via Wikimedia Commons"

            clips.append(
                ReactionClip(
                    clip_id=f"wikimedia:{pageid}",
                    store_id=self.store_id,
                    title=title,
                    url_or_path=image_url,
                    tags=_extract_tags(query, title),
                    description=description,
                    attribution=attribution,
                    metadata={
                        "license": license_short,
                        "artist": artist,
                        "mime": info.get("mime", ""),
                        "width": info.get("width"),
                        "height": info.get("height"),
                        "size": info.get("size"),
                        "page_url": info.get("descriptionurl", ""),
                        "can_ai_infer": True,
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
        """Search Wikimedia Commons for GIF reaction clips.

        When ``offline=True``, strictly reads from ``cache_dir`` and never opens
        any network connection.
        """
        bounded_limit = max(1, min(int(limit), 50))

        if offline:
            cached = self._load_cache(query, bounded_limit)
            return cached if cached is not None else []

        params = {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrnamespace": 6,
            "gsrsearch": f"{query} filemime:image/gif",
            "gsrlimit": bounded_limit,
            "prop": "imageinfo",
            "iiprop": "url|mime|size|extmetadata",
        }
        payload = self._fetch_json(API_ENDPOINT, params)
        clips = self._parse_response(payload, query)
        self._save_cache(query, bounded_limit, clips)
        return clips

    def download_clip(
        self,
        clip: ReactionClip,
        dest_dir: str | Path,
        *,
        offline: bool = False,
    ) -> Path:
        """Download a clip image to ``dest_dir``, failing closed when ``offline=True``."""
        target_dir = Path(dest_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", clip.clip_id)
        dest_path = target_dir / f"{safe_id}.gif"
        if dest_path.exists():
            return dest_path
        if offline:
            raise RuntimeError(
                f"Offline mode forbids downloading clip {clip.clip_id!r} "
                f"(not present at {dest_path})"
            )

        headers = {"User-Agent": self.user_agent}
        self._throttle()
        req = urllib.request.Request(clip.url_or_path, headers=headers)
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            dest_path.write_bytes(resp.read())
        return dest_path
