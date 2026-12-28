"""Revisioned JIF session state with pin/undo/barge-in semantics."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from jif.contracts import JifTurn, Pin, validate_turn

try:
    from smartscript_depot.library.barge_in_turn import (  # type: ignore[import-not-found]
        BargeInTurnSmartScript,
        TurnStateMachine,
    )
except Exception:  # pragma: no cover - optional runtime integration
    BargeInTurnSmartScript = None
    TurnStateMachine = None


def _merge_unique(existing: list[Any], incoming: list[Any]) -> list[Any]:
    merged = list(existing)
    for item in incoming:
        if item not in merged:
            merged.append(item)
    return merged


@dataclass
class SessionState:
    revision: int = 0
    anchor_id: str | None = None
    pins: list[Pin] = field(default_factory=list)
    must: list[str] = field(default_factory=list)
    prefer: list[str] = field(default_factory=list)
    avoid: list[str] = field(default_factory=list)

    def copy(self) -> SessionState:
        return SessionState(
            revision=self.revision,
            anchor_id=self.anchor_id,
            pins=list(self.pins),
            must=list(self.must),
            prefer=list(self.prefer),
            avoid=list(self.avoid),
        )


class JifSession:
    """Manages revisioned search state, pins, constraints, undo, and barge-in."""

    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        self._state = SessionState()
        self._history: list[SessionState] = []
        self.tts_active: bool = False
        self.active_search_jobs: set[str] = set()
        self._turn_machine = TurnStateMachine() if TurnStateMachine is not None else None
        self._barge_in_script = (
            BargeInTurnSmartScript() if BargeInTurnSmartScript is not None else None
        )

    @property
    def state(self) -> SessionState:
        return self._state

    @property
    def revision(self) -> int:
        return self._state.revision

    @property
    def anchor_id(self) -> str | None:
        return self._state.anchor_id

    @property
    def pins(self) -> list[Pin]:
        return self._state.pins

    @property
    def must(self) -> list[str]:
        return self._state.must

    @property
    def prefer(self) -> list[str]:
        return self._state.prefer

    @property
    def avoid(self) -> list[str]:
        return self._state.avoid

    def pin(self, clip_id: str, facet: str) -> None:
        item = Pin(clip_id=clip_id, facet=facet)
        if item not in self._state.pins:
            self._state.pins.append(item)

    def unpin(self, clip_id: str, facet: str | None = None) -> None:
        self._state.pins = [
            p
            for p in self._state.pins
            if not (p.clip_id == clip_id and (facet is None or p.facet == facet))
        ]

    def apply_turn(self, turn: JifTurn | dict[str, Any]) -> SessionState:
        validated = validate_turn(turn)
        self._history.append(self._state.copy())
        next_state = self._state.copy()

        for target in validated.clear or ():
            if target == "pins":
                next_state.pins.clear()
            elif target == "must":
                next_state.must.clear()
            elif target == "prefer":
                next_state.prefer.clear()
            elif target == "avoid":
                next_state.avoid.clear()
            elif target == "anchor_id":
                next_state.anchor_id = None

        if validated.anchor_id is not None:
            next_state.anchor_id = validated.anchor_id
        if validated.pins is not None:
            next_state.pins = _merge_unique(next_state.pins, validated.pins)
        if validated.must is not None:
            next_state.must = _merge_unique(next_state.must, validated.must)
        if validated.prefer is not None:
            next_state.prefer = _merge_unique(next_state.prefer, validated.prefer)
        if validated.avoid is not None:
            next_state.avoid = _merge_unique(next_state.avoid, validated.avoid)

        next_state.revision += 1
        self._state = next_state
        return self._state

    def undo(self) -> SessionState:
        if self._history:
            self._state = self._history.pop()
        return self._state

    def barge_in(self) -> dict[str, Any]:
        self.tts_active = False
        backend = "fallback"
        if self._turn_machine is not None:
            backend = "smartscript_depot"
            for method_name in ("barge_in", "interrupt", "on_barge_in"):
                handler = getattr(self._turn_machine, method_name, None)
                if callable(handler):
                    try:
                        handler()
                    except Exception:
                        pass
                    break
        return {
            "tts_silenced": True,
            "active_search_jobs_preserved": len(self.active_search_jobs),
            "backend": backend,
        }
