"""Local-only dark-mode Web Studio for JIF built on Python stdlib HTTP server.

Strictly binds to loopback (``127.0.0.1``, ``localhost``, ``::1``) unless
``allow_lan=True`` is explicitly passed. Serves a self-contained SPA with the
``#12141a`` palette matching the Windows overlay, isolated ``GIPHY (Native)``
tab, Reply-Radar paste box, ``Why this?`` drawer, and strict ``clip_id``-only
media streaming (zero arbitrary path traversal).
"""

from __future__ import annotations

import argparse
import html
import json
import mimetypes
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from jif.contracts import JifTurn
from jif.pipeline import JifPipeline
from jif.stores.base import PermissionedStore, ReactionClip
from jif.ui.overlay_win import PALETTE

try:  # pragma: no cover - optional module until reply_radar lands
    from jif.reply_radar import ReplyRadar  # type: ignore[import-not-found]
except Exception:  # pragma: no cover - graceful optional fallback
    ReplyRadar = None  # type: ignore[assignment, misc]

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
VALID_AUDIENCES = frozenset({"default", "work_slack", "friends_discord", "public_x"})
_SAFE_CLIP_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_MAX_BODY_BYTES = 1024 * 64  # 64 KiB cap for JSON API bodies

_ALLOWED_MEDIA_MIMES: dict[str, str] = {
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


def validate_bind_host(host: str, *, allow_lan: bool = False) -> str:
    """Fail closed if ``host`` is non-loopback and ``allow_lan`` is False."""
    normalized = host.strip().lower()
    if not normalized:
        raise ValueError("Bind host must not be empty.")
    if normalized not in LOOPBACK_HOSTS and not allow_lan:
        raise ValueError(
            f"Refusing to bind JIF Web Studio to non-loopback host {host!r}. "
            "Pass allow_lan=True to explicitly opt in."
        )
    return host


def _sanitize_text(value: str, *, max_len: int = 240) -> str:
    """Strip control characters and truncate to a safe display length."""
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value)).strip()
    return cleaned[:max_len]


def _serialize_clip(clip: ReactionClip, *, is_native: bool = False) -> dict[str, Any]:
    """Convert a ``ReactionClip`` into a JSON-safe payload without leaking paths."""
    media_url = f"/media/{clip.clip_id}" if _SAFE_CLIP_ID_RE.match(clip.clip_id) else ""
    return {
        "clip_id": clip.clip_id,
        "store_id": clip.store_id,
        "title": clip.title,
        "tags": list(clip.tags),
        "description": clip.description,
        "attribution": clip.attribution,
        "media_url": media_url,
        "is_native": is_native,
    }


def _fallback_reply_radar(message: str) -> dict[str, Any]:
    """Deterministic local fallback when optional ``ReplyRadar`` is unavailable."""
    cleaned = _sanitize_text(message, max_len=500)
    if not cleaned:
        return {"concepts": [], "source": "fallback", "sanitized_message": ""}

    tokens = [
        tok.lower()
        for tok in re.findall(r"[A-Za-z0-9']{3,}", cleaned)
        if tok.lower() not in {"the", "and", "for", "that", "this", "with", "you", "are", "was"}
    ]
    lower = cleaned.lower()
    concepts: list[str] = []
    if any(w in lower for w in ("lol", "haha", "funny", "lmao", "rofl")):
        concepts.append("laughing reaction")
    if any(w in lower for w in ("congrats", "shipped", "launched", "win", "yay", "nice")):
        concepts.append("celebration applause")
    if any(w in lower for w in ("wait", "what", "bruh", "really", "seriously")):
        concepts.append("slow blink disbelief")
    if any(w in lower for w in ("sorry", "oops", "bug", "broke", "fail")):
        concepts.append("awkward cringe")
    if any(w in lower for w in ("thanks", "thank", "appreciate")):
        concepts.append("grateful nod")

    for tok in tokens:
        if len(concepts) >= 5:
            break
        if tok not in " ".join(concepts):
            concepts.append(tok)

    return {
        "concepts": concepts[:5],
        "source": "fallback",
        "sanitized_message": html.escape(cleaned, quote=True),
    }


def analyze_reply_radar(message: str) -> dict[str, Any]:
    """Parse ``message`` via optional ``ReplyRadar`` with safe fallback."""
    cleaned = _sanitize_text(message, max_len=500)
    if ReplyRadar is not None:
        try:
            radar = ReplyRadar()
            raw = radar.analyze(cleaned) if hasattr(radar, "analyze") else radar.suggest(cleaned)
            if isinstance(raw, dict):
                raw_concepts = raw.get("concepts", [])
            elif isinstance(raw, (list, tuple)):
                raw_concepts = list(raw)
            else:
                raw_concepts = []
            concepts = [_sanitize_text(c, max_len=80) for c in raw_concepts if str(c).strip()]
            return {
                "concepts": concepts[:8],
                "source": "reply_radar",
                "sanitized_message": html.escape(cleaned, quote=True),
            }
        except Exception:
            pass
    return _fallback_reply_radar(cleaned)


@dataclass
class WebStudioState:
    """In-memory state holding the pipeline, stores, and registered clip index."""

    pipeline: JifPipeline
    stores: Sequence[PermissionedStore] = field(default_factory=tuple)
    clip_registry: dict[str, Path] = field(default_factory=dict)

    def register_clips(self, clips: Sequence[ReactionClip]) -> None:
        """Register local file paths strictly keyed by safe ``clip_id``."""
        for clip in clips:
            if not _SAFE_CLIP_ID_RE.match(clip.clip_id):
                continue
            candidate = Path(clip.url_or_path)
            if candidate.is_file():
                self.clip_registry[clip.clip_id] = candidate.resolve()

    def resolve_media_path(self, clip_id: str) -> Path | None:
        """Look up a registered media file strictly by ``clip_id``."""
        if not clip_id or not _SAFE_CLIP_ID_RE.match(clip_id):
            return None
        path = self.clip_registry.get(clip_id)
        if path is None or not path.is_file():
            return None
        return path

    @property
    def clip_count(self) -> int:
        return len(self.clip_registry)


def build_studio_html() -> str:
    """Return the self-contained dark-mode Web Studio SPA HTML."""
    bg = PALETTE["bg"]
    surface = PALETTE["surface"]
    surface_alt = PALETTE["surface_alt"]
    border = PALETTE["border"]
    accent = PALETTE["accent"]
    accent_hover = PALETTE["accent_hover"]
    text = PALETTE["text"]
    muted = PALETTE["muted"]
    giphy_badge = PALETTE["giphy_badge"]

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>JIF Web Studio — Find the GIF You Mean</title>
<style>
  :root {{
    --bg: {bg};
    --surface: {surface};
    --surface-alt: {surface_alt};
    --border: {border};
    --accent: {accent};
    --accent-hover: {accent_hover};
    --text: {text};
    --muted: {muted};
    --giphy: {giphy_badge};
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.4;
  }}
  header {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 14px 20px;
    background: var(--surface);
    border-bottom: 1px solid var(--border);
  }}
  header h1 {{
    margin: 0;
    font-size: 18px;
    font-weight: 600;
    letter-spacing: 0.2px;
  }}
  .badge {{
    font-size: 11px;
    padding: 3px 8px;
    border-radius: 999px;
    background: var(--surface-alt);
    color: var(--muted);
    border: 1px solid var(--border);
  }}
  main {{
    max-width: 1120px;
    margin: 0 auto;
    padding: 20px;
    display: grid;
    gap: 16px;
  }}
  .controls {{
    display: grid;
    grid-template-columns: 1fr auto auto;
    gap: 10px;
    align-items: center;
  }}
  input, select, textarea, button {{
    background: var(--surface);
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 9px 12px;
    font-size: 14px;
  }}
  input:focus, select:focus, textarea:focus {{
    outline: none;
    border-color: var(--accent);
  }}
  button {{
    cursor: pointer;
    background: var(--accent);
    color: #fff;
    border: none;
    font-weight: 600;
  }}
  button:hover {{ background: var(--accent-hover); }}
  button.secondary {{
    background: var(--surface-alt);
    color: var(--text);
    border: 1px solid var(--border);
  }}
  .radar-box {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 12px;
    display: grid;
    gap: 8px;
  }}
  .radar-row {{
    display: flex;
    gap: 8px;
    align-items: center;
  }}
  .radar-row textarea {{
    flex: 1;
    min-height: 44px;
    resize: vertical;
  }}
  .chips {{
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }}
  .chip {{
    background: var(--surface-alt);
    border: 1px solid var(--border);
    color: var(--text);
    padding: 4px 10px;
    border-radius: 999px;
    font-size: 12px;
    cursor: pointer;
  }}
  .tabs {{
    display: flex;
    gap: 8px;
    border-bottom: 1px solid var(--border);
    padding-bottom: 8px;
  }}
  .tab {{
    background: var(--surface);
    color: var(--muted);
    border: 1px solid var(--border);
    padding: 7px 14px;
    border-radius: 8px;
    font-size: 13px;
    font-weight: 600;
  }}
  .tab.active {{
    background: var(--accent);
    color: #fff;
    border-color: var(--accent);
  }}
  .tab.giphy-tab.active {{
    background: var(--giphy);
    border-color: var(--giphy);
  }}
  .giphy-banner {{
    display: none;
    align-items: center;
    justify-content: space-between;
    padding: 10px 14px;
    border-radius: 8px;
    background: rgba(97, 87, 255, 0.14);
    border: 1px solid var(--giphy);
    font-size: 13px;
    font-weight: 600;
  }}
  .giphy-banner.visible {{ display: flex; }}
  .grid {{
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
    gap: 14px;
  }}
  .card {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    overflow: hidden;
    display: flex;
    flex-direction: column;
  }}
  .card img {{
    width: 100%;
    height: 150px;
    object-fit: cover;
    background: var(--surface-alt);
  }}
  .card-body {{
    padding: 10px;
    display: grid;
    gap: 6px;
  }}
  .card-title {{
    font-size: 13px;
    font-weight: 600;
  }}
  .card-actions {{
    display: flex;
    gap: 6px;
  }}
  .card-actions button {{
    flex: 1;
    padding: 5px 8px;
    font-size: 12px;
  }}
  .drawer {{
    display: none;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 14px;
  }}
  .drawer.open {{ display: block; }}
  .muted {{ color: var(--muted); font-size: 12px; }}
</style>
</head>
<body>
<header>
  <h1>JIF Web Studio</h1>
  <span class="badge" id="statusBadge">Loopback Only · Ready</span>
</header>
<main>
  <section class="controls">
    <input id="searchInput" type="search" placeholder="Describe the reaction you mean..." />
    <select id="audienceSelect" aria-label="Audience">
      <option value="default">default</option>
      <option value="work_slack">work_slack</option>
      <option value="friends_discord">friends_discord</option>
      <option value="public_x">public_x</option>
    </select>
    <button id="searchBtn" type="button">Search</button>
  </section>

  <section class="radar-box">
    <div class="muted">Reply-Radar — paste a message to extract sanitized reaction concepts</div>
    <div class="radar-row">
      <textarea id="radarInput" placeholder="Paste incoming message..."></textarea>
      <button id="radarBtn" class="secondary" type="button">Analyze</button>
    </div>
    <div class="chips" id="radarChips"></div>
  </section>

  <div class="tabs" role="tablist">
    <button class="tab active" data-tab="blended" role="tab">Blended</button>
    <button class="tab giphy-tab" data-tab="giphy_native" role="tab">GIPHY (Native)</button>
  </div>

  <div class="giphy-banner" id="giphyBanner">
    <span>Powered by GIPHY</span>
    <span class="muted">Strictly isolated native tab</span>
  </div>

  <div class="grid" id="resultsGrid"></div>

  <aside class="drawer" id="whyDrawer">
    <div style="display:flex;justify-content:space-between;align-items:center;">
      <strong id="whyTitle">Why this?</strong>
      <button class="secondary" id="closeWhyBtn" type="button">Close</button>
    </div>
    <pre id="whyContent" style="white-space:pre-wrap;margin:8px 0 0;font-size:12px;"></pre>
  </aside>
</main>

<script>
(() => {{
  let activeTab = "blended";
  let lastData = {{ blended: [], giphy_native: [], why_by_clip: {{}}, scoring_mode: "offline" }};

  const searchInput = document.getElementById("searchInput");
  const audienceSelect = document.getElementById("audienceSelect");
  const searchBtn = document.getElementById("searchBtn");
  const radarInput = document.getElementById("radarInput");
  const radarBtn = document.getElementById("radarBtn");
  const radarChips = document.getElementById("radarChips");
  const resultsGrid = document.getElementById("resultsGrid");
  const giphyBanner = document.getElementById("giphyBanner");
  const whyDrawer = document.getElementById("whyDrawer");
  const whyTitle = document.getElementById("whyTitle");
  const whyContent = document.getElementById("whyContent");

  function renderGrid() {{
    const isGiphy = activeTab === "giphy_native";
    giphyBanner.classList.toggle("visible", isGiphy);
    const items = isGiphy ? (lastData.giphy_native || []) : (lastData.blended || []);
    resultsGrid.innerHTML = "";
    if (!items.length) {{
      resultsGrid.innerHTML = '<div class="muted">No clips found for this query.</div>';
      return;
    }}
    items.forEach((clip) => {{
      const card = document.createElement("div");
      card.className = "card";
      if (clip.media_url) {{
        const img = document.createElement("img");
        img.src = clip.media_url;
        img.alt = clip.title || clip.clip_id;
        card.appendChild(img);
      }}
      const body = document.createElement("div");
      body.className = "card-body";
      const title = document.createElement("div");
      title.className = "card-title";
      title.textContent = clip.title || clip.clip_id;
      body.appendChild(title);

      const actions = document.createElement("div");
      actions.className = "card-actions";
      const whyBtn = document.createElement("button");
      whyBtn.className = "secondary";
      whyBtn.textContent = "Why this?";
      whyBtn.onclick = () => {{
        const info = (lastData.why_by_clip || {{}})[clip.clip_id]
          || {{ note: "No explanation metadata." }};
        whyTitle.textContent = "Why this? — " + (clip.title || clip.clip_id);
        whyContent.textContent = JSON.stringify(info, null, 2);
        whyDrawer.classList.add("open");
      }};
      const moreBtn = document.createElement("button");
      moreBtn.textContent = "More like this";
      moreBtn.onclick = () => {{
        searchInput.value = clip.title || (clip.tags || []).join(" ");
        runSearch();
      }};
      actions.appendChild(whyBtn);
      actions.appendChild(moreBtn);
      body.appendChild(actions);
      card.appendChild(body);
      resultsGrid.appendChild(card);
    }});
  }}

  async function runSearch() {{
    const q = encodeURIComponent(searchInput.value.trim() || "reaction");
    const aud = encodeURIComponent(audienceSelect.value || "default");
    const res = await fetch(`/api/search?q=${{q}}&audience=${{aud}}&offline=1`);
    lastData = await res.json();
    renderGrid();
  }}

  async function runRadar() {{
    const res = await fetch("/api/reply-radar", {{
      method: "POST",
      headers: {{ "Content-Type": "application/json" }},
      body: JSON.stringify({{ message: radarInput.value }}),
    }});
    const data = await res.json();
    radarChips.innerHTML = "";
    (data.concepts || []).forEach((concept) => {{
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "chip";
      chip.textContent = concept;
      chip.onclick = () => {{
        searchInput.value = concept;
        runSearch();
      }};
      radarChips.appendChild(chip);
    }});
  }}

  document.querySelectorAll(".tab").forEach((btn) => {{
    btn.addEventListener("click", () => {{
      document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      activeTab = btn.dataset.tab;
      renderGrid();
    }});
  }});

  searchBtn.addEventListener("click", runSearch);
  searchInput.addEventListener("keydown", (e) => {{ if (e.key === "Enter") runSearch(); }});
  radarBtn.addEventListener("click", runRadar);
  document.getElementById("closeWhyBtn").addEventListener(
    "click",
    () => whyDrawer.classList.remove("open"),
  );
}})();
</script>
</body>
</html>
"""


def _make_handler(state: WebStudioState) -> type[BaseHTTPRequestHandler]:
    class WebStudioHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Keep stdout/stderr clean during tests and normal local usage.
            return

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(raw)

        def _send_html(self, status: int, body: str) -> None:
            raw = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/":
                self._send_html(HTTPStatus.OK, build_studio_html())
                return

            if path == "/api/health":
                self._send_json(
                    HTTPStatus.OK,
                    {"status": "ok", "clip_count": state.clip_count},
                )
                return

            if path == "/api/search":
                qs = parse_qs(parsed.query)
                query = (qs.get("q") or [""])[0].strip() or "reaction"
                audience = (qs.get("audience") or ["default"])[0].strip()
                if audience not in VALID_AUDIENCES:
                    audience = "default"
                offline_raw = (qs.get("offline") or ["1"])[0].strip().lower()
                offline = offline_raw not in {"0", "false", "no"}
                privacy = "offline" if offline else "cloud_allowed"

                turn = JifTurn(
                    session_id="web-studio",
                    base_revision=0,
                    text=query,
                    privacy=privacy,
                    personalization="off",
                    audience=None if audience == "default" else audience,
                )
                result = state.pipeline.run(turn)
                state.register_clips(result.results)
                giphy_clips: list[ReactionClip] = []
                for store_id, clips in result.native_tab_results.items():
                    if "giphy" in store_id.lower():
                        giphy_clips.extend(clips)
                state.register_clips(giphy_clips)

                self._send_json(
                    HTTPStatus.OK,
                    {
                        "blended": [_serialize_clip(c, is_native=False) for c in result.results],
                        "giphy_native": [_serialize_clip(c, is_native=True) for c in giphy_clips],
                        "why_by_clip": result.why_by_clip,
                        "scoring_mode": result.scoring_mode,
                    },
                )
                return

            if path.startswith("/media/"):
                raw_id = unquote(path[len("/media/") :])
                # Strictly reject traversal tokens or nested slashes.
                if not raw_id or "/" in raw_id or "\\" in raw_id or ".." in raw_id:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Invalid clip_id"})
                    return
                media_path = state.resolve_media_path(raw_id)
                if media_path is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Media not found"})
                    return
                ext = media_path.suffix.lower()
                mime = _ALLOWED_MEDIA_MIMES.get(ext) or mimetypes.guess_type(media_path.name)[0]
                if not mime or not mime.startswith("image/"):
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Unsupported media type"})
                    return
                data = media_path.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(data)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path != "/api/reply-radar":
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
                return

            length_raw = self.headers.get("Content-Length", "0")
            try:
                content_length = int(length_raw)
            except ValueError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length"})
                return
            if content_length < 0 or content_length > _MAX_BODY_BYTES:
                self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "Body too large"})
                return

            raw_body = self.rfile.read(content_length) if content_length else b"{}"
            try:
                payload = json.loads(raw_body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON body"})
                return
            if not isinstance(payload, dict):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Expected JSON object"})
                return

            message = str(payload.get("message", ""))
            self._send_json(HTTPStatus.OK, analyze_reply_radar(message))

    return WebStudioHandler


def create_web_studio_server(
    pipeline: JifPipeline,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    allow_lan: bool = False,
    stores: Sequence[PermissionedStore] = (),
    initial_clips: Sequence[ReactionClip] = (),
) -> ThreadingHTTPServer:
    """Create a loopback-locked ``ThreadingHTTPServer`` for JIF Web Studio."""
    safe_host = validate_bind_host(host, allow_lan=allow_lan)
    state = WebStudioState(pipeline=pipeline, stores=list(stores))
    if initial_clips:
        state.register_clips(initial_clips)
    handler_cls = _make_handler(state)
    return ThreadingHTTPServer((safe_host, port), handler_cls)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for launching the local JIF Web Studio."""
    parser = argparse.ArgumentParser(description="Launch the local JIF Web Studio.")
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Loopback bind host (default: 127.0.0.1)",
    )
    parser.add_argument("--port", type=int, default=8765, help="Port to bind (default: 8765)")
    parser.add_argument(
        "--allow-lan",
        action="store_true",
        help="Explicitly allow binding to a non-loopback host.",
    )
    args = parser.parse_args(argv)

    pipeline = JifPipeline(stores=[])
    server = create_web_studio_server(
        pipeline,
        host=args.host,
        port=args.port,
        allow_lan=args.allow_lan,
    )
    host, port = server.server_address[:2]
    print(f"JIF Web Studio listening on http://{host}:{port}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
