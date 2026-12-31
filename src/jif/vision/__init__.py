"""JIF vision-grounded evaluation and ranking API."""

from jif.vision.contact_strip import (
    ContactStripArtifact,
    build_contact_strip,
    extract_animation_frames,
    select_keyframe_indices,
)
from jif.vision.ranker import (
    ClipProvenance,
    RankedClip,
    VisionRanker,
)
from jif.vision.still_gate import (
    StillGateScore,
    assert_clip_ai_allowed,
    rubrics_to_still_questions,
    score_clip_still_gate,
)
from jif.vision.video_judge import (
    TemporalJudgment,
    default_openrouter_video_backend,
    judge_clip_temporal,
    needs_temporal_judge,
)

__all__ = [
    "ClipProvenance",
    "ContactStripArtifact",
    "RankedClip",
    "StillGateScore",
    "TemporalJudgment",
    "VisionRanker",
    "assert_clip_ai_allowed",
    "build_contact_strip",
    "default_openrouter_video_backend",
    "extract_animation_frames",
    "judge_clip_temporal",
    "needs_temporal_judge",
    "rubrics_to_still_questions",
    "score_clip_still_gate",
    "select_keyframe_indices",
]
