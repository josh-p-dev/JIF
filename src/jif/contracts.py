"""JSON Schema-backed boundary contracts for JIF v0.1.0."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker


class ContractValidationError(ValueError):
    """Raised when a JIF contract payload violates the JSON Schema."""


def _find_schema_path() -> Path:
    here = Path(__file__).resolve()
    for parent in (here.parent, *here.parents):
        candidate = parent / "schemas" / "jif-contracts.schema.json"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("Could not locate schemas/jif-contracts.schema.json")


def _build_format_checker() -> FormatChecker:
    checker = FormatChecker()
    if "date-time" not in checker.checkers:

        @checker.checks("date-time", ValueError)
        def _check_datetime(value: object) -> bool:
            if not isinstance(value, str):
                return True
            if "T" not in value and "t" not in value:
                return False
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed.tzinfo is not None

    return checker


@lru_cache(maxsize=1)
def _load_schema() -> dict[str, Any]:
    return json.loads(_find_schema_path().read_text(encoding="utf-8"))


@lru_cache(maxsize=8)
def _validator_for(def_name: str) -> Draft202012Validator:
    root = _load_schema()
    subschema = {"$ref": f"#/$defs/{def_name}", "$defs": root["$defs"]}
    return Draft202012Validator(subschema, format_checker=_build_format_checker())


def _validate_payload(def_name: str, payload: dict[str, Any]) -> None:
    if not isinstance(payload, dict):
        raise ContractValidationError(f"{def_name}: expected dict, got {type(payload).__name__}")
    errors = sorted(_validator_for(def_name).iter_errors(payload), key=lambda e: list(e.path))
    if errors:
        parts = []
        for err in errors:
            loc = ".".join(str(p) for p in err.path) or "<root>"
            parts.append(f"{loc}: {err.message}")
        raise ContractValidationError(f"{def_name} validation failed: {'; '.join(parts)}")


@dataclass(frozen=True)
class Pin:
    clip_id: str
    facet: str

    def to_dict(self) -> dict[str, Any]:
        return {"clip_id": self.clip_id, "facet": self.facet}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Pin:
        return cls(clip_id=data["clip_id"], facet=data["facet"])


@dataclass
class JifTurn:
    session_id: str
    base_revision: int
    text: str
    privacy: str
    personalization: str
    kind: str = "jif.turn.v1"
    anchor_id: str | None = None
    pins: list[Pin] | None = None
    reply_draft: str | None = None
    post_excerpt: str | None = None
    audience: str | None = None
    locale: str | None = None
    must: list[str] | None = None
    prefer: list[str] | None = None
    avoid: list[str] | None = None
    clear: list[str] | None = None
    source_ids: list[str] | None = None
    max_results: int | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "kind": self.kind,
            "session_id": self.session_id,
            "base_revision": self.base_revision,
            "text": self.text,
            "privacy": self.privacy,
            "personalization": self.personalization,
        }
        if self.anchor_id is not None:
            out["anchor_id"] = self.anchor_id
        if self.pins is not None:
            out["pins"] = [p.to_dict() for p in self.pins]
        for field_name in (
            "reply_draft",
            "post_excerpt",
            "audience",
            "locale",
            "must",
            "prefer",
            "avoid",
            "clear",
            "source_ids",
            "max_results",
        ):
            val = getattr(self, field_name)
            if val is not None:
                out[field_name] = list(val) if isinstance(val, list) else val
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> JifTurn:
        pins_raw = data.get("pins")
        pins = [Pin.from_dict(p) for p in pins_raw] if pins_raw is not None else None
        return cls(
            kind=data.get("kind", "jif.turn.v1"),
            session_id=data["session_id"],
            base_revision=data["base_revision"],
            text=data["text"],
            privacy=data["privacy"],
            personalization=data["personalization"],
            anchor_id=data.get("anchor_id"),
            pins=pins,
            reply_draft=data.get("reply_draft"),
            post_excerpt=data.get("post_excerpt"),
            audience=data.get("audience"),
            locale=data.get("locale"),
            must=list(data["must"]) if "must" in data else None,
            prefer=list(data["prefer"]) if "prefer" in data else None,
            avoid=list(data["avoid"]) if "avoid" in data else None,
            clear=list(data["clear"]) if "clear" in data else None,
            source_ids=list(data["source_ids"]) if "source_ids" in data else None,
            max_results=data.get("max_results"),
        )


@dataclass(frozen=True)
class ContextBudget:
    max_nodes: int
    max_depth: int
    max_model_calls: int
    max_tokens: int
    deadline_ms: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_nodes": self.max_nodes,
            "max_depth": self.max_depth,
            "max_model_calls": self.max_model_calls,
            "max_tokens": self.max_tokens,
            "deadline_ms": self.deadline_ms,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ContextBudget:
        return cls(
            max_nodes=data["max_nodes"],
            max_depth=data["max_depth"],
            max_model_calls=data["max_model_calls"],
            max_tokens=data["max_tokens"],
            deadline_ms=data["deadline_ms"],
        )


@dataclass
class ContextNeed:
    slot: str
    mode: str
    purpose: str
    decision: str
    scopes: list[str]
    fields: list[str]
    may_influence: list[str]
    processing: str
    budget: ContextBudget
    kind: str = "context.need.v1"

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "slot": self.slot,
            "mode": self.mode,
            "purpose": self.purpose,
            "decision": self.decision,
            "scopes": list(self.scopes),
            "fields": list(self.fields),
            "may_influence": list(self.may_influence),
            "processing": self.processing,
            "budget": self.budget.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ContextNeed:
        return cls(
            kind=data.get("kind", "context.need.v1"),
            slot=data["slot"],
            mode=data["mode"],
            purpose=data["purpose"],
            decision=data["decision"],
            scopes=list(data["scopes"]),
            fields=list(data["fields"]),
            may_influence=list(data["may_influence"]),
            processing=data["processing"],
            budget=ContextBudget.from_dict(data["budget"]),
        )


@dataclass(frozen=True)
class ContextSignal:
    field: str
    value: str | int | float | bool
    basis: str
    source_ref: str
    as_of: str
    qualifier: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "value": self.value,
            "basis": self.basis,
            "source_ref": self.source_ref,
            "as_of": self.as_of,
            "qualifier": self.qualifier,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ContextSignal:
        return cls(
            field=data["field"],
            value=data["value"],
            basis=data["basis"],
            source_ref=data["source_ref"],
            as_of=data["as_of"],
            qualifier=data.get("qualifier"),
        )


@dataclass
class ContextSlice:
    slot: str
    status: str
    signals: list[ContextSignal]
    may_influence: list[str]
    processing: str
    revision: str
    stop_reason: str
    kind: str = "context.slice.v1"

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "slot": self.slot,
            "status": self.status,
            "signals": [s.to_dict() for s in self.signals],
            "may_influence": list(self.may_influence),
            "processing": self.processing,
            "revision": self.revision,
            "stop_reason": self.stop_reason,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ContextSlice:
        return cls(
            kind=data.get("kind", "context.slice.v1"),
            slot=data["slot"],
            status=data["status"],
            signals=[ContextSignal.from_dict(s) for s in data["signals"]],
            may_influence=list(data["may_influence"]),
            processing=data["processing"],
            revision=data["revision"],
            stop_reason=data["stop_reason"],
        )


@dataclass(frozen=True)
class PlanEdit:
    facet: str
    operation: str
    value: str
    strength: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "facet": self.facet,
            "operation": self.operation,
            "value": self.value,
            "strength": self.strength,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlanEdit:
        return cls(
            facet=data["facet"],
            operation=data["operation"],
            value=data["value"],
            strength=data["strength"],
        )


@dataclass(frozen=True)
class SearchQuery:
    angle: str
    text: str

    def to_dict(self) -> dict[str, Any]:
        return {"angle": self.angle, "text": self.text}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SearchQuery:
        return cls(angle=data["angle"], text=data["text"])


@dataclass(frozen=True)
class VisualRubric:
    facet: str
    question: str
    levels: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {"facet": self.facet, "question": self.question, "levels": list(self.levels)}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> VisualRubric:
        return cls(facet=data["facet"], question=data["question"], levels=list(data["levels"]))


@dataclass(frozen=True)
class ClarifyPrompt:
    question: str
    options: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {"question": self.question, "options": list(self.options)}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ClarifyPrompt:
        return cls(question=data["question"], options=list(data["options"]))


@dataclass
class SearchPlan:
    meaning: str
    preserve: list[str]
    edits: list[PlanEdit]
    queries: list[SearchQuery]
    rubrics: list[VisualRubric]
    clarify: ClarifyPrompt | None = None
    kind: str = "jif.plan.v1"

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "meaning": self.meaning,
            "preserve": list(self.preserve),
            "edits": [e.to_dict() for e in self.edits],
            "queries": [q.to_dict() for q in self.queries],
            "rubrics": [r.to_dict() for r in self.rubrics],
            "clarify": self.clarify.to_dict() if self.clarify is not None else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SearchPlan:
        clarify_raw = data.get("clarify")
        clarify = ClarifyPrompt.from_dict(clarify_raw) if clarify_raw is not None else None
        return cls(
            kind=data.get("kind", "jif.plan.v1"),
            meaning=data["meaning"],
            preserve=list(data["preserve"]),
            edits=[PlanEdit.from_dict(e) for e in data["edits"]],
            queries=[SearchQuery.from_dict(q) for q in data["queries"]],
            rubrics=[VisualRubric.from_dict(r) for r in data["rubrics"]],
            clarify=clarify,
        )


def validate_turn(data: dict[str, Any] | JifTurn) -> JifTurn:
    payload = data.to_dict() if isinstance(data, JifTurn) else data
    _validate_payload("JifTurn", payload)
    return JifTurn.from_dict(payload)


def validate_context_need(data: dict[str, Any] | ContextNeed) -> ContextNeed:
    payload = data.to_dict() if isinstance(data, ContextNeed) else data
    _validate_payload("ContextNeed", payload)
    return ContextNeed.from_dict(payload)


def validate_context_slice(data: dict[str, Any] | ContextSlice) -> ContextSlice:
    payload = data.to_dict() if isinstance(data, ContextSlice) else data
    _validate_payload("ContextSlice", payload)
    return ContextSlice.from_dict(payload)


def validate_search_plan(data: dict[str, Any] | SearchPlan) -> SearchPlan:
    payload = data.to_dict() if isinstance(data, SearchPlan) else data
    _validate_payload("SearchPlan", payload)
    return SearchPlan.from_dict(payload)
