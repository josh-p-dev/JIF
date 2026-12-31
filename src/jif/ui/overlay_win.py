"""Sleek dark-mode native Windows Ctrl+Alt+G overlay palette for JIF.

All ``tkinter`` and ``PIL.ImageTk`` imports are guarded so headless Linux CI
can import and test the pure controller/view-model helpers cleanly without a
display server.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from jif.session import JifSession
from jif.stores.base import ReactionClip
from jif.ui.clipboard_win import copy_clip_and_restore
from jif.ui.gif_player import DEFAULT_TILE_SIZE, AnimatedGifSequence
from jif.ui.hotkey_win import GlobalHotkeyManager, Win32FocusTracker
from jif.ui.state import OverlayState, TabName

try:  # pragma: no cover - GUI availability depends on OS/display
    import tkinter as tk
    from tkinter import TclError
except Exception:  # pragma: no cover - headless environments
    tk = None  # type: ignore[assignment]
    TclError = RuntimeError  # type: ignore[misc, assignment]

try:  # pragma: no cover - ImageTk may be absent on headless Linux builds
    from PIL import ImageTk
except Exception:  # pragma: no cover - headless environments
    ImageTk = None  # type: ignore[assignment]

PALETTE: dict[str, str] = {
    "bg": "#12141a",
    "surface": "#1c202a",
    "surface_alt": "#232836",
    "border": "#2d3343",
    "accent": "#6c8cff",
    "accent_hover": "#85a0ff",
    "text": "#e8ecf4",
    "muted": "#9aa4b8",
    "giphy_badge": "#6157ff",
    "chip_bg": "#252b3b",
}


@dataclass(frozen=True)
class OverlayAppConfig:
    """Configuration for the JIF dark-mode overlay palette."""

    title: str = "JIF — Find the GIF You Mean"
    hotkey: str = "Ctrl+Alt+G"
    columns: int = 3
    rows: int = 2
    tile_size: tuple[int, int] = DEFAULT_TILE_SIZE
    register_hotkey: bool = True
    trigger_paste: bool = False
    demo: bool = False
    fixture_dir: Path | None = None
    width: int = 860
    height: int = 640
    palette: dict[str, str] = field(default_factory=lambda: dict(PALETTE))


@dataclass(frozen=True)
class DemoClipBundle:
    """Container separating blended demo clips from native GIPHY demo clips."""

    blended: list[ReactionClip]
    giphy_native: list[ReactionClip]
    temp_dir: Path | None = None


def _render_demo_gif(
    path: Path,
    *,
    label: str,
    primary_rgb: tuple[int, int, int],
    accent_rgb: tuple[int, int, int],
    frame_count: int = 6,
    duration_ms: int = 120,
    size: tuple[int, int] = (240, 180),
) -> Path:
    """Generate a crisp multi-frame animated reaction GIF for ``--demo`` mode."""
    w, h = size
    frames: list[Image.Image] = []
    for idx in range(frame_count):
        img = Image.new("RGB", size, primary_rgb)
        draw = ImageDraw.Draw(img)
        offset = int((w - 60) * (idx / max(frame_count - 1, 1)))
        bar_y = 24 + (idx % 2) * 8
        draw.rounded_rectangle([14, 14, w - 14, h - 14], radius=16, outline=accent_rgb, width=4)
        draw.ellipse([24 + offset, bar_y, 64 + offset, bar_y + 40], fill=accent_rgb)
        draw.text((28, h // 2 - 8), label, fill=(240, 244, 252))
        draw.text((28, h - 38), f"frame {idx + 1}/{frame_count}", fill=(200, 210, 230))
        frames.append(img)

    frames[0].save(
        path,
        save_all=True,
        append_images=frames[1:],
        duration=duration_ms,
        loop=0,
    )
    return path


_DEMO_BLENDED_SPECS: tuple[dict[str, Any], ...] = (
    {
        "clip_id": "demo_slow_blink",
        "title": "Slow Blink Disbelief",
        "tags": ["disbelief", "blink", "deadpan", "awkward"],
        "colors": ((28, 34, 52), (108, 140, 255)),
        "score": 0.96,
        "scoring_mode": "multimodal_rerank",
        "rubric": {"semantic": 0.94, "temporal": 0.97, "reaction_fit": 0.96},
        "temporal_verdict": "smooth_loop_beat",
        "explanation": "Sustained eye-blink hold matches deadpan disbelief beat.",
    },
    {
        "clip_id": "demo_chef_kiss",
        "title": "Chef Kiss Approval",
        "tags": ["approval", "perfect", "happy", "celebrate"],
        "colors": ((24, 48, 44), (72, 209, 169)),
        "score": 0.93,
        "scoring_mode": "multimodal_rerank",
        "rubric": {"semantic": 0.92, "temporal": 0.93, "reaction_fit": 0.95},
        "temporal_verdict": "crisp_payoff",
        "explanation": "Clear gesture arc peaking on frame 4 for emphatic approval.",
    },
    {
        "clip_id": "demo_facepalm",
        "title": "Double Facepalm",
        "tags": ["facepalm", "fail", "cringe", "tired"],
        "colors": ((52, 28, 38), (244, 114, 146)),
        "score": 0.90,
        "scoring_mode": "multimodal_rerank",
        "rubric": {"semantic": 0.89, "temporal": 0.90, "reaction_fit": 0.91},
        "temporal_verdict": "escalating_drop",
        "explanation": "Rapid downward motion cues classic disappointment.",
    },
    {
        "clip_id": "demo_mind_blown",
        "title": "Galaxy Mind Blown",
        "tags": ["shock", "mindblown", "wow", "amazed"],
        "colors": ((36, 26, 62), (167, 139, 250)),
        "score": 0.88,
        "scoring_mode": "multimodal_rerank",
        "rubric": {"semantic": 0.87, "temporal": 0.88, "reaction_fit": 0.89},
        "temporal_verdict": "radial_burst",
        "explanation": "High visual energy transition fits sudden realization.",
    },
    {
        "clip_id": "demo_sip_tea",
        "title": "Calmly Sipping Tea",
        "tags": ["tea", "smug", "waiting", "text_overlay"],
        "colors": ((46, 38, 24), (245, 184, 76)),
        "score": 0.85,
        "scoring_mode": "multimodal_rerank",
        "rubric": {"semantic": 0.84, "temporal": 0.86, "reaction_fit": 0.85},
        "temporal_verdict": "steady_hold",
        "explanation": "Minimalist comedic pause; includes subtle caption overlay.",
    },
    {
        "clip_id": "demo_nod_yes",
        "title": "Subtle Agreeing Nod",
        "tags": ["nod", "agree", "yes", "respect"],
        "colors": ((24, 38, 56), (96, 165, 250)),
        "score": 0.82,
        "scoring_mode": "multimodal_rerank",
        "rubric": {"semantic": 0.81, "temporal": 0.83, "reaction_fit": 0.82},
        "temporal_verdict": "rhythmic_nod",
        "explanation": "Balanced two-beat nod works cleanly for quiet agreement.",
    },
)


def _clip_from_local_file(path: Path, idx: int) -> ReactionClip:
    tags = tuple(tok.lower() for tok in path.stem.replace("-", "_").split("_") if tok)
    return ReactionClip(
        clip_id=f"local_{idx}_{path.stem}",
        store_id="local_folder",
        title=path.stem.replace("_", " ").replace("-", " ").title(),
        url_or_path=str(path),
        tags=tags,
        description=f"Loaded from local fixture file {path.name}.",
        attribution="Local Reaction Folder",
        metadata={
            "score": round(max(0.5, 0.95 - idx * 0.04), 2),
            "license": "local-user-asset",
            "scoring_mode": "local_ingest",
            "rubric": {"semantic": 0.85, "temporal": 0.82, "reaction_fit": 0.84},
            "temporal_verdict": "local_animated",
            "explanation": f"Loaded from local fixture file {path.name}.",
            "can_mix": True,
        },
    )


def load_demo_clips(fixture_dir: Path | str | None = None) -> DemoClipBundle:
    """Load blended demo/fixture clips plus 2 strictly isolated GIPHY native items."""
    temp_dir: Path | None = None
    blended: list[ReactionClip] = []

    if fixture_dir is not None:
        folder = Path(fixture_dir)
        if folder.is_dir():
            media_files = sorted(
                p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in {".gif", ".webp"}
            )
            for idx, media_path in enumerate(media_files[:6]):
                blended.append(_clip_from_local_file(media_path, idx))

    if not blended:
        temp_dir = Path(tempfile.mkdtemp(prefix="jif_demo_"))
        for spec in _DEMO_BLENDED_SPECS:
            gif_path = temp_dir / f"{spec['clip_id']}.gif"
            _render_demo_gif(
                gif_path,
                label=spec["title"],
                primary_rgb=spec["colors"][0],
                accent_rgb=spec["colors"][1],
            )
            blended.append(
                ReactionClip(
                    clip_id=spec["clip_id"],
                    store_id="local_demo",
                    title=spec["title"],
                    url_or_path=str(gif_path),
                    tags=tuple(spec["tags"]),
                    description=spec["explanation"],
                    attribution="JIF Built-in Demo Generator",
                    metadata={
                        "score": spec["score"],
                        "license": "CC0-1.0 (Generated Demo)",
                        "scoring_mode": spec["scoring_mode"],
                        "rubric": dict(spec["rubric"]),
                        "temporal_verdict": spec["temporal_verdict"],
                        "explanation": spec["explanation"],
                        "can_mix": True,
                    },
                )
            )

    giphy_native = [
        ReactionClip(
            clip_id="giphy_demo_applause",
            store_id="giphy_native",
            title="Standing Ovation (GIPHY)",
            url_or_path="https://giphy.com/gifs/demo-standing-ovation",
            tags=("applause", "celebrate", "giphy"),
            description="Native GIPHY demo item.",
            attribution="Powered by GIPHY",
            metadata={
                "score": None,
                "license": "GIPHY API ToS (Native Tab Only)",
                "scoring_mode": "provider_native_order",
                "rubric": {},
                "temporal_verdict": "not_inspected_tos",
                "explanation": (
                    "Preserved in native GIPHY provider order; never mixed into Blended."
                ),
                "can_mix": False,
            },
        ),
        ReactionClip(
            clip_id="giphy_demo_mic_drop",
            store_id="giphy_native",
            title="Classic Mic Drop (GIPHY)",
            url_or_path="https://giphy.com/gifs/demo-mic-drop",
            tags=("micdrop", "win", "giphy"),
            description="Native GIPHY demo item.",
            attribution="Powered by GIPHY",
            metadata={
                "score": None,
                "license": "GIPHY API ToS (Native Tab Only)",
                "scoring_mode": "provider_native_order",
                "rubric": {},
                "temporal_verdict": "not_inspected_tos",
                "explanation": (
                    "Displayed strictly inside GIPHY (Native) with required attribution."
                ),
                "can_mix": False,
            },
        ),
    ]
    return DemoClipBundle(blended=blended, giphy_native=giphy_native, temp_dir=temp_dir)


def format_why_drawer_text(clip: ReactionClip) -> str:
    """Format provenance, scoring rubric, temporal verdict, and license metadata."""
    meta = clip.metadata or {}
    scoring_mode = meta.get("scoring_mode", "standard")
    temporal = meta.get("temporal_verdict", "n/a")
    explanation = meta.get("explanation", "No explanation recorded.")
    rubric = meta.get("rubric") or {}
    rubric_line = (
        ", ".join(f"{k}={v}" for k, v in rubric.items())
        if isinstance(rubric, dict) and rubric
        else "n/a"
    )
    license_text = meta.get("license") or "unspecified"
    attribution = clip.attribution or "unspecified"
    lines = [
        f"Title: {clip.title}",
        f"Store: {clip.store_id}  |  Scoring: {scoring_mode}",
        f"Rubric: {rubric_line}",
        f"Temporal verdict: {temporal}",
        f"Why: {explanation}",
        f"License: {license_text}",
        f"Attribution: {attribution}",
    ]
    return "\n".join(lines)


class OverlayController:
    """Headless controller bridging ``OverlayState``, filtering, and Win32 helpers."""

    def __init__(
        self,
        *,
        session: JifSession | None = None,
        config: OverlayAppConfig | None = None,
        focus_tracker: Win32FocusTracker | None = None,
        clipboard_backend: Any | None = None,
    ) -> None:
        self.config = config or OverlayAppConfig()
        self.state = OverlayState(session or JifSession(session_id="overlay"))
        self.focus_tracker = focus_tracker or Win32FocusTracker()
        self.clipboard_backend = clipboard_backend
        self._all_blended: list[ReactionClip] = []
        self._all_giphy_native: list[ReactionClip] = []

    @property
    def revision(self) -> int:
        return self.state.revision

    def load_results(
        self,
        blended: Sequence[ReactionClip],
        giphy_native: Sequence[ReactionClip] = (),
    ) -> bool:
        """Store master clip sets and push them through ``OverlayState`` isolation checks."""
        token = self.state.on_query_change(self.state.query)
        ok = self.state.apply_search_results(
            token,
            blended=blended,
            giphy_native=giphy_native,
        )
        if ok:
            self._all_blended = list(blended)
            self._all_giphy_native = list(giphy_native)
            if self.state.selected_clip_id is None and self._all_blended:
                self.state.selected_clip_id = self._all_blended[0].clip_id
        return ok

    def on_query_change(self, new_query: str) -> int:
        """Advance barge-in token and filter visible blended/native clips."""
        token = self.state.on_query_change(new_query)
        q = new_query.strip().lower()
        avoid = set(self.state.session.avoid)

        def _matches_blended(clip: ReactionClip) -> bool:
            tags = {str(t).lower() for t in clip.tags}
            if avoid and tags.intersection(avoid):
                return False
            if not q:
                return True
            hay = " ".join([clip.title.lower(), clip.clip_id.lower(), *sorted(tags)])
            return q in hay

        filtered_blended = [c for c in self._all_blended if _matches_blended(c)]
        # Never reorder GIPHY native results; pass through unchanged.
        self.state.apply_search_results(
            token,
            blended=filtered_blended,
            giphy_native=self._all_giphy_native,
        )
        return token

    def pin_expression(self, clip_id: str | None = None) -> int:
        """Pin the expression facet of the given or currently selected clip."""
        target = clip_id or self.state.selected_clip_id
        if target is None:
            visible = self.state.visible_clips()
            target = visible[0].clip_id if visible else "none"
        self.state.pin_facet(target, "expression")
        return self.state.revision

    def toggle_exclude_text_overlay(self) -> bool:
        """Toggle excluding ``text_overlay`` clips and refresh filtered results."""
        if "text_overlay" in self.state.session.avoid:
            self.state.remove_exclude("text_overlay")
            excluded = False
        else:
            self.state.exclude_facet("text_overlay")
            excluded = True
        self.on_query_change(self.state.query)
        return excluded

    def undo(self) -> int:
        """Undo the latest session turn and refresh filtered results."""
        self.state.undo()
        self.on_query_change(self.state.query)
        return self.state.revision

    def switch_tab(self, tab: TabName) -> None:
        self.state.switch_tab(tab)

    def select_clip(self, clip_id: str) -> None:
        self.state.selected_clip_id = clip_id

    def toggle_why_drawer(self, clip_id: str | None = None) -> bool:
        self.state.toggle_why_drawer(clip_id)
        return self.state.why_drawer_open

    def active_chips(self) -> list[str]:
        """Return human-readable active chip pills from the underlying session."""
        chips: list[str] = []
        for pin in self.state.session.pins:
            chips.append(f"Pinned: {pin.clip_id}:{pin.facet}")
        for tag in self.state.session.avoid:
            chips.append(f"Exclude: {tag}")
        return chips

    def find_clip(self, clip_id: str | None) -> ReactionClip | None:
        if not clip_id:
            return None
        for clip in (*self._all_blended, *self._all_giphy_native):
            if clip.clip_id == clip_id:
                return clip
        return None

    def selected_why_text(self) -> str:
        clip = self.find_clip(self.state.selected_clip_id)
        if clip is None:
            visible = self.state.visible_clips()
            clip = visible[0] if visible else None
        if clip is None:
            return "No clip selected."
        return format_why_drawer_text(clip)

    def copy_clip(self, clip_id: str) -> dict[str, Any]:
        clip = self.find_clip(clip_id)
        if clip is None:
            return {"mode": "none", "copied": False, "restored_focus": False, "paste_sent": False}
        return copy_clip_and_restore(
            clip.url_or_path,
            focus_tracker=self.focus_tracker,
            trigger_paste=self.config.trigger_paste,
            backend=self.clipboard_backend,
        )


class OverlayWindow:
    """Native Tkinter dark-mode floating palette for JIF."""

    def __init__(
        self,
        controller: OverlayController,
        *,
        root: Any | None = None,
    ) -> None:
        if tk is None:
            raise RuntimeError("tkinter is not available in this Python environment.")
        self.controller = controller
        self.cfg = controller.config
        self.pal = self.cfg.palette
        self.root = root if root is not None else tk.Tk()
        self._after_ids: list[str] = []
        self._photo_refs: dict[str, list[Any]] = {}
        self._hotkey_manager: GlobalHotkeyManager | None = None
        self._visible = True

        self._configure_root()
        self._build_ui()
        self._bind_events()
        self._start_hotkey_if_enabled()
        self.render()

    def _configure_root(self) -> None:
        self.root.title(self.cfg.title)
        self.root.geometry(f"{self.cfg.width}x{self.cfg.height}")
        self.root.configure(bg=self.pal["bg"])
        self.root.attributes("-topmost", True)

    def _build_ui(self) -> None:
        # Header
        header = tk.Frame(self.root, bg=self.pal["bg"], padx=16, pady=12)
        header.pack(fill="x")

        tk.Label(
            header,
            text=self.cfg.title,
            bg=self.pal["bg"],
            fg=self.pal["text"],
            font=("Segoe UI", 14, "bold"),
        ).pack(side="left")

        self.rev_label = tk.Label(
            header,
            text=f"rev {self.controller.revision}",
            bg=self.pal["surface_alt"],
            fg=self.pal["accent"],
            font=("Segoe UI", 9, "bold"),
            padx=8,
            pady=3,
        )
        self.rev_label.pack(side="right", padx=(8, 0))

        tk.Label(
            header,
            text=self.cfg.hotkey,
            bg=self.pal["surface"],
            fg=self.pal["muted"],
            font=("Segoe UI", 9),
            padx=8,
            pady=3,
        ).pack(side="right")

        # Search Bar
        search_frame = tk.Frame(self.root, bg=self.pal["bg"], padx=16)
        search_frame.pack(fill="x")
        self.search_var = tk.StringVar(value=self.controller.state.query)
        self.search_entry = tk.Entry(
            search_frame,
            textvariable=self.search_var,
            bg=self.pal["surface"],
            fg=self.pal["text"],
            insertbackground=self.pal["accent"],
            relief="flat",
            highlightthickness=1,
            highlightbackground=self.pal["border"],
            highlightcolor=self.pal["accent"],
            font=("Segoe UI", 11),
        )
        self.search_entry.pack(fill="x", ipady=8)
        self.search_entry.focus_set()

        # Chip Bar
        chip_frame = tk.Frame(self.root, bg=self.pal["bg"], padx=16, pady=8)
        chip_frame.pack(fill="x")

        tk.Button(
            chip_frame,
            text="Pin Expression",
            command=self._on_pin,
            bg=self.pal["surface"],
            fg=self.pal["text"],
            activebackground=self.pal["accent"],
            relief="flat",
            padx=10,
            pady=4,
        ).pack(side="left", padx=(0, 6))

        self.exclude_btn = tk.Button(
            chip_frame,
            text="Exclude Text Overlay",
            command=self._on_toggle_exclude,
            bg=self.pal["surface"],
            fg=self.pal["text"],
            activebackground=self.pal["accent"],
            relief="flat",
            padx=10,
            pady=4,
        )
        self.exclude_btn.pack(side="left", padx=(0, 6))

        tk.Button(
            chip_frame,
            text="Undo",
            command=self._on_undo,
            bg=self.pal["surface"],
            fg=self.pal["muted"],
            activebackground=self.pal["surface_alt"],
            relief="flat",
            padx=10,
            pady=4,
        ).pack(side="left", padx=(0, 12))

        self.pills_frame = tk.Frame(chip_frame, bg=self.pal["bg"])
        self.pills_frame.pack(side="left", fill="x", expand=True)

        # Tab Bar
        tab_frame = tk.Frame(self.root, bg=self.pal["bg"], padx=16, pady=4)
        tab_frame.pack(fill="x")

        self.blended_tab_btn = tk.Button(
            tab_frame,
            text="Blended (Modality-True)",
            command=lambda: self._on_tab("blended"),
            relief="flat",
            padx=12,
            pady=6,
            font=("Segoe UI", 9, "bold"),
        )
        self.blended_tab_btn.pack(side="left", padx=(0, 8))

        self.giphy_tab_btn = tk.Button(
            tab_frame,
            text="GIPHY (Native)",
            command=lambda: self._on_tab("giphy_native"),
            relief="flat",
            padx=12,
            pady=6,
            font=("Segoe UI", 9, "bold"),
        )
        self.giphy_tab_btn.pack(side="left")

        # Main Grid
        self.grid_frame = tk.Frame(self.root, bg=self.pal["bg"], padx=16, pady=8)
        self.grid_frame.pack(fill="both", expand=True)

        # Collapsible Why Drawer
        self.drawer_frame = tk.Frame(
            self.root,
            bg=self.pal["surface"],
            highlightthickness=1,
            highlightbackground=self.pal["border"],
            padx=14,
            pady=10,
        )
        self.drawer_label = tk.Label(
            self.drawer_frame,
            text="",
            bg=self.pal["surface"],
            fg=self.pal["text"],
            justify="left",
            anchor="w",
            font=("Consolas", 9),
        )
        self.drawer_label.pack(fill="x")

        # GIPHY mandatory footer banner (shown only on giphy_native tab)
        self.giphy_footer = tk.Frame(self.root, bg=self.pal["giphy_badge"], padx=16, pady=6)
        tk.Label(
            self.giphy_footer,
            text="Powered by GIPHY  •  Native provider order (never mixed into Blended)",
            bg=self.pal["giphy_badge"],
            fg="#ffffff",
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left")

    def _bind_events(self) -> None:
        self.search_entry.bind("<KeyRelease>", self._on_key_release)
        self.root.bind("<Escape>", self._on_escape)
        self.root.bind("<Return>", self._on_return)

    def _start_hotkey_if_enabled(self) -> None:
        if self.cfg.register_hotkey and sys.platform == "win32":
            self._hotkey_manager = GlobalHotkeyManager(
                hotkey=self.cfg.hotkey,
                on_hotkey=lambda: self.root.after(0, self.toggle_visibility),
            )
            self._hotkey_manager.start()

    def _cancel_animations(self) -> None:
        for after_id in self._after_ids:
            try:
                self.root.after_cancel(after_id)
            except Exception:
                pass
        self._after_ids.clear()
        self._photo_refs.clear()

    def _on_key_release(self, _event: Any) -> None:
        self.controller.on_query_change(self.search_var.get())
        self.render()

    def _on_pin(self) -> None:
        self.controller.pin_expression()
        self.render()

    def _on_toggle_exclude(self) -> None:
        self.controller.toggle_exclude_text_overlay()
        self.render()

    def _on_undo(self) -> None:
        self.controller.undo()
        self.render()

    def _on_tab(self, tab: TabName) -> None:
        self.controller.switch_tab(tab)
        self.render()

    def _on_why(self, clip_id: str) -> None:
        self.controller.toggle_why_drawer(clip_id)
        self.render()

    def _on_copy(self, clip_id: str) -> None:
        self.controller.select_clip(clip_id)
        self.controller.copy_clip(clip_id)
        self.hide()

    def _on_escape(self, _event: Any) -> None:
        self.hide()

    def _on_return(self, _event: Any) -> None:
        visible = self.controller.state.visible_clips()
        target = self.controller.state.selected_clip_id or (visible[0].clip_id if visible else None)
        if target:
            self._on_copy(target)

    def toggle_visibility(self) -> None:
        if self._visible:
            self.hide()
        else:
            self.controller.focus_tracker.capture_foreground()
            self.root.deiconify()
            self.root.lift()
            self.search_entry.focus_set()
            self._visible = True

    def hide(self) -> None:
        self.root.withdraw()
        self._visible = False

    def render(self) -> None:
        self._cancel_animations()
        self.rev_label.configure(text=f"rev {self.controller.revision}")

        # Active chip pills
        for child in self.pills_frame.winfo_children():
            child.destroy()
        for chip_text in self.controller.active_chips():
            tk.Label(
                self.pills_frame,
                text=chip_text,
                bg=self.pal["chip_bg"],
                fg=self.pal["accent"],
                font=("Segoe UI", 8, "bold"),
                padx=8,
                pady=2,
            ).pack(side="left", padx=(0, 6))

        # Exclude toggle highlight
        excl_active = "text_overlay" in self.controller.state.session.avoid
        self.exclude_btn.configure(
            bg=self.pal["accent"] if excl_active else self.pal["surface"],
            fg="#ffffff" if excl_active else self.pal["text"],
        )

        # Tab styling + GIPHY footer visibility
        active_tab = self.controller.state.active_tab
        self.blended_tab_btn.configure(
            bg=self.pal["accent"] if active_tab == "blended" else self.pal["surface"],
            fg="#ffffff" if active_tab == "blended" else self.pal["muted"],
        )
        self.giphy_tab_btn.configure(
            bg=self.pal["giphy_badge"] if active_tab == "giphy_native" else self.pal["surface"],
            fg="#ffffff" if active_tab == "giphy_native" else self.pal["muted"],
        )
        if active_tab == "giphy_native":
            self.giphy_footer.pack(fill="x", side="bottom")
        else:
            self.giphy_footer.pack_forget()

        # Grid tiles
        for child in self.grid_frame.winfo_children():
            child.destroy()

        clips = self.controller.state.visible_clips()[: self.cfg.columns * self.cfg.rows]
        if not clips:
            tk.Label(
                self.grid_frame,
                text="No matching clips.",
                bg=self.pal["bg"],
                fg=self.pal["muted"],
                font=("Segoe UI", 11),
            ).pack(pady=40)
        else:
            for idx, clip in enumerate(clips):
                r, c = divmod(idx, self.cfg.columns)
                self._render_tile(clip, r, c)

        # Why drawer
        if self.controller.state.why_drawer_open:
            self.drawer_label.configure(text=self.controller.selected_why_text())
            self.drawer_frame.pack(fill="x", padx=16, pady=(0, 8))
        else:
            self.drawer_frame.pack_forget()

    def _render_tile(self, clip: ReactionClip, row: int, col: int) -> None:
        card = tk.Frame(
            self.grid_frame,
            bg=self.pal["surface"],
            highlightthickness=1,
            highlightbackground=self.pal["border"],
            padx=8,
            pady=8,
        )
        card.grid(row=row, column=col, padx=6, pady=6, sticky="nsew")
        self.grid_frame.grid_columnconfigure(col, weight=1)

        img_label = tk.Label(
            card,
            bg=self.pal["surface_alt"],
            fg=self.pal["muted"],
            width=22,
            height=8,
        )
        img_label.pack(fill="x")
        img_label.bind("<Button-1>", lambda _e, cid=clip.clip_id: self._on_copy(cid))

        if clip.url_or_path and ImageTk is not None and Path(clip.url_or_path).exists():
            try:
                seq = AnimatedGifSequence.from_path(clip.url_or_path, tile_size=self.cfg.tile_size)
                photos = [ImageTk.PhotoImage(frame.image) for frame in seq.frames]
                self._photo_refs[clip.clip_id] = photos
                img_label.configure(image=photos[0], width=0, height=0)

                def _tick(
                    frame_idx: int = 0,
                    label: Any = img_label,
                    p_list: list[Any] = photos,
                    s: AnimatedGifSequence = seq,
                ) -> None:
                    if not label.winfo_exists():
                        return
                    next_idx = s.advance_index(frame_idx)
                    label.configure(image=p_list[next_idx])
                    after_id = self.root.after(s.frames[next_idx].duration_ms, _tick, next_idx)
                    self._after_ids.append(after_id)

                if len(photos) > 1:
                    after_id = self.root.after(seq.frames[0].duration_ms, _tick, 0)
                    self._after_ids.append(after_id)
            except Exception:
                img_label.configure(text=clip.title)
        else:
            fallback_text = (
                "Powered by GIPHY\n(Native Preview)"
                if clip.store_id.startswith("giphy")
                else clip.title
            )
            img_label.configure(text=fallback_text)

        meta_row = tk.Frame(card, bg=self.pal["surface"])
        meta_row.pack(fill="x", pady=(6, 0))

        score = clip.metadata.get("score")
        badge = f"{score:.2f}" if isinstance(score, (int, float)) else "GIPHY"
        tk.Label(
            meta_row,
            text=f"{clip.title}  [{badge}]",
            bg=self.pal["surface"],
            fg=self.pal["text"],
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        ).pack(side="left", fill="x", expand=True)

        tk.Button(
            meta_row,
            text="Why this?",
            command=lambda cid=clip.clip_id: self._on_why(cid),
            bg=self.pal["surface_alt"],
            fg=self.pal["accent"],
            relief="flat",
            font=("Segoe UI", 8),
            padx=6,
            pady=2,
        ).pack(side="right")

    def close(self) -> None:
        self._cancel_animations()
        if self._hotkey_manager is not None:
            self._hotkey_manager.stop()
            self._hotkey_manager = None
        try:
            self.root.destroy()
        except Exception:
            pass

    def run(self) -> None:
        try:
            self.root.mainloop()
        finally:
            self.close()


def launch_overlay(
    config: OverlayAppConfig | None = None,
    *,
    demo: bool = False,
    fixture_dir: Path | str | None = None,
    register_hotkey: bool = True,
) -> OverlayWindow:
    """Create and run the dark-mode JIF overlay window."""
    cfg = config or OverlayAppConfig(
        demo=demo,
        fixture_dir=Path(fixture_dir) if fixture_dir is not None else None,
        register_hotkey=register_hotkey,
    )
    controller = OverlayController(config=cfg)
    if cfg.demo or cfg.fixture_dir is not None:
        bundle = load_demo_clips(cfg.fixture_dir)
        controller.load_results(bundle.blended, bundle.giphy_native)
    window = OverlayWindow(controller)
    window.run()
    return window


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Launch the JIF dark-mode overlay palette.")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Load built-in animated demo reaction GIFs.",
    )
    parser.add_argument(
        "--fixture-dir",
        type=Path,
        default=None,
        help="Directory of local .gif/.webp files.",
    )
    parser.add_argument(
        "--no-hotkey",
        action="store_true",
        help="Disable global Ctrl+Alt+G hotkey hook.",
    )
    return parser.parse_args(argv)


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    args = _parse_args()
    launch_overlay(
        demo=args.demo or args.fixture_dir is None,
        fixture_dir=args.fixture_dir,
        register_hotkey=not args.no_hotkey,
    )
