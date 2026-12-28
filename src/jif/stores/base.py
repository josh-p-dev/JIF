"""Store permission model, clip representation, and fail-closed capability checks."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class StorePermissions:
    """Explicit capability and privacy flags for a reaction clip store."""

    can_index: bool
    can_reorder: bool
    can_mix: bool
    can_ai_infer: bool
    requires_attribution: bool
    privacy_class: str


@dataclass
class ReactionClip:
    """Normalized reaction clip metadata returned by a store."""

    clip_id: str
    store_id: str
    title: str
    url_or_path: str
    tags: tuple[str, ...] = ()
    description: str = ""
    attribution: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class StorePermissionError(PermissionError):
    """Raised when an operation violates a store's declared permissions."""


def assert_store_allows(store: Any, capability: str) -> None:
    """Fail closed unless ``store.permissions.<capability>`` is explicitly True."""
    permissions = getattr(store, "permissions", None)
    if getattr(permissions, capability, False) is not True:
        store_id = getattr(store, "store_id", type(store).__name__)
        raise StorePermissionError(f"Store {store_id!r} does not allow capability {capability!r}")


class PermissionedStore(Protocol):
    """Protocol implemented by all JIF reaction clip stores."""

    store_id: str
    permissions: StorePermissions

    def search(
        self,
        query: str,
        *,
        limit: int = 20,
        offline: bool = False,
    ) -> list[ReactionClip]: ...
