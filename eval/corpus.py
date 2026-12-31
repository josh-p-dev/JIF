"""Reaction GIF benchmark corpus loader, synthetic generator, and Wikimedia fetcher."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageDraw

DEFAULT_QUERIES_PATH = Path(__file__).resolve().parent / "queries.json"
WIKIMEDIA_API_URL = "https://commons.wikimedia.org/w/api.php"
WIKIMEDIA_USER_AGENT = "JIF-EvalCorpus/0.1 (MITNC-1.0; local evaluation dataset builder)"

REQUIRED_QUERY_FIELDS = (
    "query_id",
    "query",
    "expected_facets",
    "persona_hint",
    "temporal_arc",
    "relevant_tags",
    "distractor_tags",
)
REQUIRED_FACET_FIELDS = ("expression", "energy", "pacing", "visual_cues")

_SYNTHETIC_ARCHETYPES: tuple[dict[str, Any], ...] = (
    {
        "motion": "freeze_pulse",
        "palette": ((236, 208, 120), (195, 72, 62)),
        "tags": ["smile", "tense"],
        "visual_cue": "smile_hold_then_red_pulse",
    },
    {
        "motion": "tremble",
        "palette": ((122, 162, 224), (220, 120, 70)),
        "tags": ["watch", "shake"],
        "visual_cue": "nervous_jitter",
    },
    {
        "motion": "slow_blink",
        "palette": ((160, 170, 185), (70, 82, 102)),
        "tags": ["blank", "blink"],
        "visual_cue": "still_then_slow_blink",
    },
    {
        "motion": "smirk_tilt",
        "palette": ((140, 198, 160), (62, 118, 92)),
        "tags": ["smirk", "calm"],
        "visual_cue": "subtle_tilt_smirk",
    },
    {
        "motion": "slow_nod",
        "palette": ((178, 160, 146), (92, 82, 74)),
        "tags": ["nod", "low"],
        "visual_cue": "downward_slow_nod",
    },
    {
        "motion": "buffer_ring",
        "palette": ((110, 128, 160), (225, 232, 244)),
        "tags": ["pause", "wait"],
        "visual_cue": "frozen_with_rotating_dot",
    },
    {
        "motion": "zoom_in",
        "palette": ((92, 62, 92), (242, 112, 96)),
        "tags": ["zoom", "face"],
        "visual_cue": "escalating_zoom",
    },
    {
        "motion": "bounce",
        "palette": ((248, 214, 72), (56, 184, 132)),
        "tags": ["bounce", "bright"],
        "visual_cue": "energetic_bounce",
    },
    {
        "motion": "fade_out",
        "palette": ((150, 158, 174), (34, 38, 48)),
        "tags": ["fade", "dim"],
        "visual_cue": "slow_fade_out",
    },
    {
        "motion": "double_take",
        "palette": ((230, 150, 92), (76, 98, 168)),
        "tags": ["turn", "snap"],
        "visual_cue": "side_look_snap_back",
    },
    {
        "motion": "clap",
        "palette": ((188, 210, 198), (94, 148, 118)),
        "tags": ["beat", "steady"],
        "visual_cue": "rhythmic_clap",
    },
    {
        "motion": "burst_rings",
        "palette": ((64, 78, 142), (255, 214, 102)),
        "tags": ["flash", "ring"],
        "visual_cue": "pause_then_expanding_rings",
    },
)


def load_benchmark_queries(path: Path | None = None) -> list[dict[str, Any]]:
    """Load and validate benchmark queries from JSON."""
    target = Path(path) if path is not None else DEFAULT_QUERIES_PATH
    data = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError(f"Expected non-empty query list in {target}")

    seen_ids: set[str] = set()
    for idx, entry in enumerate(data):
        if not isinstance(entry, dict):
            raise ValueError(f"Query entry {idx} must be an object")
        for field in REQUIRED_QUERY_FIELDS:
            if field not in entry:
                raise ValueError(f"Query entry {idx} missing required field {field!r}")
        qid = entry["query_id"]
        if not isinstance(qid, str) or not qid.strip():
            raise ValueError(f"Query entry {idx} has invalid query_id")
        if qid in seen_ids:
            raise ValueError(f"Duplicate query_id {qid!r}")
        seen_ids.add(qid)
        if not isinstance(entry["query"], str) or not entry["query"].strip():
            raise ValueError(f"Query {qid!r} must have a non-empty query string")
        facets = entry["expected_facets"]
        if not isinstance(facets, dict):
            raise ValueError(f"Query {qid!r} expected_facets must be a dict")
        for facet in REQUIRED_FACET_FIELDS:
            if facet not in facets:
                raise ValueError(f"Query {qid!r} expected_facets missing {facet!r}")
        if not isinstance(facets["visual_cues"], list):
            raise ValueError(f"Query {qid!r} expected_facets.visual_cues must be a list")
        if not isinstance(entry["persona_hint"], str):
            raise ValueError(f"Query {qid!r} persona_hint must be a str")
        if not isinstance(entry["temporal_arc"], bool):
            raise ValueError(f"Query {qid!r} temporal_arc must be a bool")
        if not isinstance(entry["relevant_tags"], list) or not all(
            isinstance(t, str) for t in entry["relevant_tags"]
        ):
            raise ValueError(f"Query {qid!r} relevant_tags must be a list[str]")
        if not isinstance(entry["distractor_tags"], list) or not all(
            isinstance(t, str) for t in entry["distractor_tags"]
        ):
            raise ValueError(f"Query {qid!r} distractor_tags must be a list[str]")

    return data


def _render_frame(
    motion: str,
    primary: tuple[int, int, int],
    accent: tuple[int, int, int],
    step: int,
    total_steps: int,
    size: int = 96,
) -> Image.Image:
    t = step / max(total_steps - 1, 1)
    img = Image.new("RGB", (size, size), color=(28, 30, 38))
    draw = ImageDraw.Draw(img)
    cx, cy = size // 2, size // 2

    if motion == "freeze_pulse":
        bg = accent if t > 0.65 and step % 2 == 0 else (28, 30, 38)
        draw.rectangle([0, 0, size, size], fill=bg)
        r = 26
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=primary)
        draw.arc([cx - 12, cy - 2, cx + 12, cy + 14], start=0, end=180, fill=(20, 20, 20), width=3)
    elif motion == "tremble":
        dx = int(4 * math.sin(step * 2.5))
        dy = int(2 * math.cos(step * 3.1))
        draw.ellipse([cx - 24 + dx, cy - 24 + dy, cx + 24 + dx, cy + 24 + dy], fill=primary)
        draw.rectangle([cx - 10 + dx, cy + 8 + dy, cx + 10 + dx, cy + 12 + dy], fill=accent)
    elif motion == "slow_blink":
        draw.ellipse([cx - 26, cy - 26, cx + 26, cy + 26], fill=primary)
        eye_h = 2 if 0.55 <= t <= 0.8 else 7
        draw.ellipse([cx - 13, cy - 6 - eye_h, cx - 5, cy - 6 + eye_h], fill=accent)
        draw.ellipse([cx + 5, cy - 6 - eye_h, cx + 13, cy - 6 + eye_h], fill=accent)
    elif motion == "smirk_tilt":
        dx = int(6 * t)
        draw.ellipse([cx - 24, cy - 24, cx + 24, cy + 24], fill=primary)
        draw.line([cx - 10, cy + 10, cx + 10 + dx, cy + 6 - dx // 2], fill=accent, width=3)
    elif motion == "slow_nod":
        dy = int(12 * math.sin(t * math.pi))
        draw.ellipse([cx - 24, cy - 24 + dy, cx + 24, cy + 24 + dy], fill=primary)
        draw.line([cx - 10, cy + 8 + dy, cx + 10, cy + 8 + dy], fill=accent, width=3)
    elif motion == "buffer_ring":
        draw.ellipse([cx - 22, cy - 22, cx + 22, cy + 22], outline=primary, width=3)
        angle = t * 2 * math.pi
        bx = cx + int(22 * math.cos(angle))
        by = cy + int(22 * math.sin(angle))
        draw.ellipse([bx - 5, by - 5, bx + 5, by + 5], fill=accent)
    elif motion == "zoom_in":
        r = int(14 + 26 * t)
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=primary, outline=accent, width=3)
    elif motion == "bounce":
        dy = int(-16 * abs(math.sin(t * 2 * math.pi)))
        draw.ellipse([cx - 20, cy - 10 + dy, cx + 20, cy + 30 + dy], fill=primary)
        draw.rectangle([cx - 30, cy + 30, cx + 30, cy + 34], fill=accent)
    elif motion == "fade_out":
        scale = max(0.15, 1.0 - 0.8 * t)
        col = tuple(int(c * scale) for c in primary)
        draw.ellipse([cx - 24, cy - 24, cx + 24, cy + 24], fill=col)
    elif motion == "double_take":
        dx = -12 if 0.2 <= t <= 0.55 else (10 if t > 0.55 else 0)
        draw.ellipse([cx - 24, cy - 24, cx + 24, cy + 24], fill=primary)
        draw.ellipse([cx - 8 + dx, cy - 10, cx - 2 + dx, cy - 4], fill=accent)
        draw.ellipse([cx + 4 + dx, cy - 10, cx + 10 + dx, cy - 4], fill=accent)
    elif motion == "clap":
        gap = int(20 * abs(math.cos(t * 2 * math.pi)))
        draw.rectangle([cx - 12 - gap, cy - 18, cx - 2 - gap, cy + 18], fill=primary)
        draw.rectangle([cx + 2 + gap, cy - 18, cx + 12 + gap, cy + 18], fill=accent)
    else:  # burst_rings
        if t < 0.4:
            draw.ellipse([cx - 10, cy - 10, cx + 10, cy + 10], fill=primary)
        else:
            for ring in range(3):
                rr = int(12 + ((t - 0.4) * 55) + ring * 8)
                draw.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=accent, width=2)

    return img


def generate_synthetic_reaction_corpus(
    output_dir: Path,
    count: int = 24,
) -> list[dict[str, Any]]:
    """Generate deterministic multi-frame animated GIFs with non-literal filenames."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    manifest: list[dict[str, Any]] = []
    frame_count = 8
    duration_ms = 120

    for idx in range(count):
        archetype = _SYNTHETIC_ARCHETYPES[idx % len(_SYNTHETIC_ARCHETYPES)]
        filename = f"clip_{idx + 1:03d}.gif"
        file_path = out / filename

        frames = [
            _render_frame(
                motion=archetype["motion"],
                primary=archetype["palette"][0],
                accent=archetype["palette"][1],
                step=step,
                total_steps=frame_count,
            )
            for step in range(frame_count)
        ]
        frames[0].save(
            file_path,
            save_all=True,
            append_images=frames[1:],
            duration=duration_ms,
            loop=0,
            optimize=False,
        )

        manifest.append(
            {
                "clip_id": f"clip_{idx + 1:03d}",
                "filename": filename,
                "path": str(file_path),
                "source": "synthetic",
                "license": "CC0-1.0",
                "attribution": "JIF synthetic evaluation corpus",
                "n_frames": frame_count,
                "duration_ms": duration_ms,
                "tags": list(archetype["tags"]),
                "motion_archetype": archetype["motion"],
                "visual_cue": archetype["visual_cue"],
            }
        )

    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=2),
        encoding="utf-8",
    )
    return manifest


def fetch_wikimedia_reaction_corpus(
    cache_dir: Path,
    *,
    max_clips: int = 30,
    offline: bool = False,
) -> list[dict[str, Any]]:
    """Fetch CC0/Public-Domain animated reaction GIFs from Wikimedia Commons.

    When ``offline=True``, performs zero network calls and reads ``manifest.json``
    from ``cache_dir``.
    """
    cache = Path(cache_dir)
    manifest_path = cache / "manifest.json"

    if offline:
        if not manifest_path.exists():
            raise FileNotFoundError(f"Offline manifest not found: {manifest_path}")
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError(f"Expected list in manifest: {manifest_path}")
        return data[:max_clips]

    cache.mkdir(parents=True, exist_ok=True)
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrnamespace": "6",
        "gsrlimit": str(max_clips),
        "gsrsearch": 'filemime:"image/gif" (reaction OR blink OR nod OR laugh OR smile)',
        "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata",
    }

    headers = {"User-Agent": WIKIMEDIA_USER_AGENT}
    manifest: list[dict[str, Any]] = []
    with httpx.Client(timeout=20.0, headers=headers, follow_redirects=True) as client:
        resp = client.get(WIKIMEDIA_API_URL, params=params)
        resp.raise_for_status()
        pages = resp.json().get("query", {}).get("pages", {})

        for page in pages.values():
            info_list = page.get("imageinfo") or []
            if not info_list:
                continue
            info = info_list[0]
            ext = info.get("extmetadata") or {}
            license_name = (ext.get("LicenseShortName", {}) or {}).get("value", "")
            lower_lic = license_name.lower()
            if not any(tok in lower_lic for tok in ("cc0", "public domain", "pd")):
                continue
            url = info.get("url")
            if not url:
                continue
            title = page.get("title", "File:clip.gif")
            safe_name = f"wm_{page.get('pageid', len(manifest))}.gif"
            dest = cache / safe_name

            img_resp = client.get(url)
            img_resp.raise_for_status()
            dest.write_bytes(img_resp.content)

            artist = (ext.get("Artist", {}) or {}).get("value", "Unknown")
            manifest.append(
                {
                    "clip_id": f"wm_{page.get('pageid', len(manifest))}",
                    "title": title,
                    "filename": safe_name,
                    "path": str(dest),
                    "source": "wikimedia-commons",
                    "source_url": info.get("descriptionurl", url),
                    "license": license_name,
                    "attribution": artist,
                }
            )
            if len(manifest) >= max_clips:
                break

    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest
