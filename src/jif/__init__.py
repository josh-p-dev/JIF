"""JIF — Modality-true semantic reaction GIF finder."""

from jif.contracts import ContextNeed, ContextSlice, JifTurn, SearchPlan
from jif.pipeline import JifPipeline, PipelineResult
from jif.session import JifSession
from jif.stores import (
    GiphyNativeStore,
    LocalReactionStore,
    ReactionClip,
    StorePermissionError,
    StorePermissions,
)

__version__ = "0.1.0"

__all__ = [
    "ContextNeed",
    "ContextSlice",
    "GiphyNativeStore",
    "JifPipeline",
    "JifSession",
    "JifTurn",
    "LocalReactionStore",
    "PipelineResult",
    "ReactionClip",
    "SearchPlan",
    "StorePermissionError",
    "StorePermissions",
    "__version__",
]
