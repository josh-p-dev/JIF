"""Overlay state controller wrapping JifSession with strict GIPHY isolation."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from jif.contracts import Pin
from jif.session import JifSession, SessionState
from jif.stores.base import ReactionClip, StorePermissionError

TabName = Literal["blended", "giphy_native"]


def _is_giphy_or_non_mixable(clip: ReactionClip) -> bool:
    return clip.store_id.startswith("giphy") or clip.metadata.get("can_mix") is False


class OverlayState:
    """UI state controller enforcing barge-in token fencing and GIPHY tab isolation."""

    def __init__(self, session: JifSession) -> None:
        self.session = session
        self.query: str = ""
        self.active_tab: TabName = "blended"
        self.blended_clips: list[ReactionClip] = []
        self.giphy_native_clips: list[ReactionClip] = []
        self.selected_clip_id: str | None = None
        self.why_drawer_open: bool = False
        self.active_job_token: int = 0

    @property
    def revision(self) -> int:
        return self.session.revision

    def on_query_change(self, new_query: str) -> int:
        """Advance the job token, trigger barge-in, and update the current query."""
        self.active_job_token += 1
        self.session.barge_in()
        self.query = new_query
        return self.active_job_token

    def apply_search_results(
        self,
        job_token: int,
        *,
        blended: Sequence[ReactionClip],
        giphy_native: Sequence[ReactionClip] = (),
    ) -> bool:
        """Apply search results unless stale or blended contains GIPHY/non-mixable clips."""
        if job_token != self.active_job_token:
            return False

        for clip in blended:
            if _is_giphy_or_non_mixable(clip):
                raise StorePermissionError(
                    f"Clip {clip.clip_id!r} from store {clip.store_id!r} "
                    "cannot enter blended results"
                )

        self.blended_clips = list(blended)
        self.giphy_native_clips = list(giphy_native)
        return True

    def pin_facet(self, clip_id: str, facet: str) -> SessionState:
        """Pin a clip facet on the underlying session and advance revision."""
        return self.session.apply_turn(
            {
                "kind": "jif.turn.v1",
                "session_id": self.session.session_id,
                "base_revision": self.session.revision,
                "text": f"pin {clip_id}:{facet}",
                "privacy": "offline",
                "personalization": "off",
                "pins": [Pin(clip_id=clip_id, facet=facet).to_dict()],
            }
        )

    def exclude_facet(self, tag: str) -> SessionState:
        """Add an excluded tag to session ``avoid`` constraints and advance revision."""
        return self.session.apply_turn(
            {
                "kind": "jif.turn.v1",
                "session_id": self.session.session_id,
                "base_revision": self.session.revision,
                "text": f"exclude {tag}",
                "privacy": "offline",
                "personalization": "off",
                "avoid": [tag],
            }
        )

    def remove_exclude(self, tag: str) -> SessionState:
        """Remove an excluded tag from session ``avoid`` constraints and advance revision."""
        remaining = [item for item in self.session.avoid if item != tag]
        return self.session.apply_turn(
            {
                "kind": "jif.turn.v1",
                "session_id": self.session.session_id,
                "base_revision": self.session.revision,
                "text": f"unexclude {tag}",
                "privacy": "offline",
                "personalization": "off",
                "clear": ["avoid"],
                "avoid": remaining,
            }
        )

    def undo(self) -> SessionState:
        """Undo the last session state change and restore the prior revision."""
        return self.session.undo()

    def switch_tab(self, tab: TabName) -> None:
        """Switch between the blended and GIPHY native result tabs."""
        if tab not in ("blended", "giphy_native"):
            raise ValueError(f"Unsupported tab: {tab!r}")
        self.active_tab = tab

    def toggle_why_drawer(self, clip_id: str | None = None) -> None:
        """Toggle the why-drawer and optionally update the selected clip ID."""
        if clip_id is not None:
            self.selected_clip_id = clip_id
        self.why_drawer_open = not self.why_drawer_open

    def visible_clips(self) -> list[ReactionClip]:
        """Return clips strictly for the currently active tab."""
        if self.active_tab == "blended":
            return list(self.blended_clips)
        return list(self.giphy_native_clips)
