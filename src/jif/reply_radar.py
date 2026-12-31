"""Privacy-safe situational chat-to-reaction-vibe detector (ReplyRadar)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from jif.contracts import VisualRubric

# Ordered PII / sensitive token patterns (more specific patterns first).
_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "url",
        re.compile(r"https?://[^\s<>\"']+|www\.[^\s<>\"']+", re.IGNORECASE),
    ),
    (
        "email",
        re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),
    ),
    (
        "uuid",
        re.compile(
            r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
        ),
    ),
    (
        "handle",
        re.compile(r"(?<![A-Za-z0-9._%+\-])@[A-Za-z0-9_][A-Za-z0-9_.\-]{1,31}\b"),
    ),
    (
        "phone",
        re.compile(
            r"(?<!\w)(?:\+?\d{1,3}[\s.\-]?)?(?:\(\d{3}\)|\d{3})[\s.\-]\d{3}[\s.\-]\d{4}(?!\w)"
        ),
    ),
    (
        "numeric_id",
        re.compile(r"\b\d{6,}\b"),
    ),
    (
        "quoted",
        re.compile(r'"[^"\n]{2,}"|\'[^\'\n]{2,}\''),
    ),
)

_EDGY_VIBES: frozenset[str] = frozenset({"petty_triumph", "sarcastic_agreement"})


@dataclass(frozen=True)
class ReactionIntentSuggestion:
    """Privacy-safe abstract reaction suggestion derived from a chat moment."""

    vibe_label: str
    safe_query: str
    concepts: list[str]
    rubrics: list[VisualRubric]
    confidence: float
    pii_redacted_count: int


@dataclass(frozen=True)
class _VibeTemplate:
    vibe_label: str
    safe_query: str
    concepts: tuple[str, ...]
    rubrics: tuple[VisualRubric, ...]
    keywords: tuple[str, ...]
    edgy: bool = False


_VIBE_TEMPLATES: tuple[_VibeTemplate, ...] = (
    _VibeTemplate(
        vibe_label="prod_outage",
        safe_query="this is fine fire chaos panic",
        concepts=("panic", "chaos", "disaster", "friday_deploy"),
        rubrics=(
            VisualRubric(
                facet="expression",
                question="Does the clip convey calm denial or sudden alarm amid chaos?",
                levels=["mild surprise", "strained calm", "full alarm"],
            ),
            VisualRubric(
                facet="setting",
                question="Does the visual show chaotic energy or things going wrong?",
                levels=["still", "hectic", "total meltdown"],
            ),
        ),
        keywords=(
            "outage",
            "prod",
            "production",
            "down",
            "deploy",
            "friday",
            "incident",
            "rollback",
            "500",
            "crash",
            "paged",
            "alert",
            "broken",
            "fire",
            "sev1",
            "hotfix",
        ),
    ),
    _VibeTemplate(
        vibe_label="first_pass_win",
        safe_query="celebration victory nailed it smooth",
        concepts=("victory", "shipped", "clean_win", "relief"),
        rubrics=(
            VisualRubric(
                facet="emotion",
                question="How clearly does the clip show effortless triumph or joy?",
                levels=["subtle nod", "happy relief", "big celebration"],
            ),
            VisualRubric(
                facet="pacing",
                question="Does the reaction land cleanly as a satisfying punchline?",
                levels=["flat", "smooth", "iconic"],
            ),
        ),
        keywords=(
            "shipped",
            "merged",
            "green",
            "passed",
            "first try",
            "first pass",
            "worked",
            "deployed",
            "launched",
            "nailed",
            "lgtm",
            "all tests",
            "zero errors",
        ),
    ),
    _VibeTemplate(
        vibe_label="awkward_corporate",
        safe_query="forced smile awkward office nod",
        concepts=("corporate", "awkward", "forced_smile", "buzzword"),
        rubrics=(
            VisualRubric(
                facet="expression",
                question="Does the subject wear a polite yet painfully strained smile?",
                levels=["genuine", "slightly stiff", "dead-eyed polite"],
            ),
        ),
        keywords=(
            "synergy",
            "circle back",
            "touch base",
            "alignment",
            "bandwidth",
            "leverage",
            "stakeholder",
            "action item",
            "per my last",
            "pivot",
            "moving forward",
            "deep dive",
            "deliverable",
            "offline",
            "sync",
        ),
    ),
    _VibeTemplate(
        vibe_label="cringe",
        safe_query="cringe wince secondhand embarrassment look away",
        concepts=("cringe", "wince", "embarrassment", "awkward"),
        rubrics=(
            VisualRubric(
                facet="expression",
                question="Does the clip show an involuntary wince or recoiling reaction?",
                levels=["mild discomfort", "clear wince", "full recoil"],
            ),
        ),
        keywords=(
            "cringe",
            "awkward",
            "embarrassing",
            "yikes",
            "oof",
            "oh no",
            "secondhand",
            "reply all",
            "wrong chat",
            "mistake",
            "uncomfortable",
            "ouch",
        ),
    ),
    _VibeTemplate(
        vibe_label="mind_blown",
        safe_query="mind blown slow realization shocked stare",
        concepts=("realization", "mind_blown", "epiphany", "shock"),
        rubrics=(
            VisualRubric(
                facet="emotion",
                question="Does the reaction capture a sudden shift into awe or realization?",
                levels=["curious", "surprised", "completely stunned"],
            ),
        ),
        keywords=(
            "realize",
            "realized",
            "mind blown",
            "wait a second",
            "oh wow",
            "just clicked",
            "never knew",
            "plot twist",
            "turns out",
            "shocked",
            "woah",
            "whoa",
            "eureka",
            "epiphany",
        ),
    ),
    _VibeTemplate(
        vibe_label="sarcastic_agreement",
        safe_query="slow clap deadpan sarcastic thumbs up",
        concepts=("sarcasm", "deadpan", "slow_clap", "irony"),
        rubrics=(
            VisualRubric(
                facet="tone",
                question="Does the delivery clearly read as dry or ironic rather than sincere?",
                levels=["ambiguous", "lightly dry", "unmistakably deadpan"],
            ),
        ),
        keywords=(
            "sure",
            "totally",
            "great idea",
            "shocking",
            "groundbreaking",
            "genius",
            "wow thanks",
            "because that works",
            "love that for us",
            "obviously",
            "classic",
            "what could go wrong",
            "of course",
        ),
        edgy=True,
    ),
    _VibeTemplate(
        vibe_label="tired_burnout",
        safe_query="exhausted sigh tired desk slump",
        concepts=("tired", "burnout", "exhausted", "over_it"),
        rubrics=(
            VisualRubric(
                facet="energy",
                question="Does the subject look visibly drained or done for the day?",
                levels=["sleepy", "weary", "completely depleted"],
            ),
        ),
        keywords=(
            "tired",
            "exhausted",
            "burnout",
            "burned out",
            "drained",
            "sleep",
            "coffee",
            "long week",
            "monday",
            "done for today",
            "no energy",
            "meeting",
            "back to back",
            "brain fog",
        ),
    ),
    _VibeTemplate(
        vibe_label="petty_triumph",
        safe_query="smug grin sipping tea petty victory",
        concepts=("smug", "petty", "told_you_so", "vindicated"),
        rubrics=(
            VisualRubric(
                facet="expression",
                question="Does the clip project playful smugness or quiet vindication?",
                levels=["subtle smirk", "confident grin", "iconic tea sip"],
            ),
        ),
        keywords=(
            "told you",
            "called it",
            "my fault",
            "turns out i was right",
            "knew it",
            "receipts",
            "as predicted",
            "vindicated",
            "karma",
            "finally admitted",
        ),
        edgy=True,
    ),
    _VibeTemplate(
        vibe_label="wholesome_hype",
        safe_query="cheering applause supportive proud celebration",
        concepts=("wholesome", "hype", "support", "applause"),
        rubrics=(
            VisualRubric(
                facet="warmth",
                question="Does the reaction feel genuinely encouraging and warm?",
                levels=["polite clap", "warm smile", "full cheering"],
            ),
        ),
        keywords=(
            "congrats",
            "congratulations",
            "proud",
            "awesome",
            "amazing",
            "thank you",
            "appreciate",
            "kudos",
            "shoutout",
            "team",
            "well deserved",
            "yay",
            "woo",
            "hype",
            "bravo",
        ),
    ),
    _VibeTemplate(
        vibe_label="confused_buffering",
        safe_query="confused blinking math loading buffering",
        concepts=("confused", "buffering", "blink", "puzzled"),
        rubrics=(
            VisualRubric(
                facet="expression",
                question="Does the clip clearly show puzzled hesitation or mental buffering?",
                levels=["slight tilt", "visibly puzzled", "loading screen stare"],
            ),
        ),
        keywords=(
            "confused",
            "what",
            "huh",
            "wait",
            "unclear",
            "makes no sense",
            "how",
            "why",
            "loading",
            "buffering",
            "lost",
            "elaborate",
            "question",
            "wtf",
            "???",
        ),
    ),
)

_FALLBACK_ORDER: tuple[str, ...] = (
    "confused_buffering",
    "mind_blown",
    "wholesome_hype",
    "first_pass_win",
    "tired_burnout",
)


def _score_template(template: _VibeTemplate, lowered: str) -> float:
    score = 0.0
    for kw in template.keywords:
        if " " in kw or kw == "???":
            if kw in lowered:
                score += 1.5
        elif re.search(rf"\b{re.escape(kw)}\b", lowered):
            score += 1.0
    return score


class ReplyRadar:
    """Deterministic, privacy-safe situational chat reaction recommender."""

    def sanitize_message(self, raw_text: str) -> tuple[str, int]:
        """Strip PII and sensitive tokens from a chat message.

        Redacts URLs, emails, UUIDs, ``@handles``, phone numbers, long numeric
        IDs (6+ digits), and quoted sensitive strings.

        Returns ``(sanitized_text, pii_redacted_count)``.
        """
        text = raw_text
        redacted_count = 0
        for label, pattern in _PII_PATTERNS:
            matches = pattern.findall(text)
            if matches:
                redacted_count += len(matches)
                text = pattern.sub(f"[REDACTED_{label.upper()}]", text)
        return text, redacted_count

    def suggest_reactions(
        self,
        raw_message: str,
        *,
        audience: str = "default",
        max_suggestions: int = 4,
    ) -> list[ReactionIntentSuggestion]:
        """Return 3-5 privacy-safe abstract reaction suggestions.

        ``safe_query`` values are strictly chosen from curated static templates
        and never interpolate raw user message text.
        """
        sanitized, redacted_count = self.sanitize_message(raw_message)
        lowered = sanitized.lower()

        is_work_slack = audience == "work_slack"
        pool = [
            tpl
            for tpl in _VIBE_TEMPLATES
            if not (is_work_slack and (tpl.edgy or tpl.vibe_label in _EDGY_VIBES))
        ]

        scored: list[tuple[float, int, _VibeTemplate]] = []
        for idx, tpl in enumerate(pool):
            scored.append((_score_template(tpl, lowered), -idx, tpl))
        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)

        target_count = max(3, min(5, max_suggestions))
        selected: list[tuple[float, _VibeTemplate]] = []
        seen_labels: set[str] = set()

        for score, _neg_idx, tpl in scored:
            if score > 0 and len(selected) < target_count:
                selected.append((score, tpl))
                seen_labels.add(tpl.vibe_label)

        # Pad to at least 3 suggestions with safe fallback templates.
        if len(selected) < 3:
            tpl_by_label = {tpl.vibe_label: tpl for tpl in pool}
            for label in _FALLBACK_ORDER:
                if len(selected) >= 3:
                    break
                if label in seen_labels or label not in tpl_by_label:
                    continue
                selected.append((0.0, tpl_by_label[label]))
                seen_labels.add(label)

        max_score = max((s for s, _ in selected), default=0.0)
        suggestions: list[ReactionIntentSuggestion] = []
        for score, tpl in selected:
            if score <= 0.0:
                confidence = 0.25
            else:
                confidence = round(min(0.98, 0.45 + 0.5 * (score / max(max_score, 1.0))), 2)
            suggestions.append(
                ReactionIntentSuggestion(
                    vibe_label=tpl.vibe_label,
                    safe_query=tpl.safe_query,
                    concepts=list(tpl.concepts),
                    rubrics=list(tpl.rubrics),
                    confidence=confidence,
                    pii_redacted_count=redacted_count,
                )
            )
        return suggestions
