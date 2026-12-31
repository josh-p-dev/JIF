"""Unit tests for privacy-safe ReplyRadar."""

from __future__ import annotations

import pytest

from jif.contracts import VisualRubric
from jif.reply_radar import ReactionIntentSuggestion, ReplyRadar


class TestSanitizeMessage:
    def test_redacts_all_pii_types_and_counts(self) -> None:
        radar = ReplyRadar()
        raw = (
            "Ping @alice_dev or bob.smith@example.com about https://internal.corp/incident/42 "
            "call +1 (415) 555-0199 ticket 987654321 uuid 550e8400-e29b-41d4-a716-446655440000 "
            'with token "super_secret_value"'
        )
        sanitized, count = radar.sanitize_message(raw)

        assert count == 7
        assert "@alice_dev" not in sanitized
        assert "bob.smith@example.com" not in sanitized
        assert "https://internal.corp/incident/42" not in sanitized
        assert "415" not in sanitized
        assert "555-0199" not in sanitized
        assert "987654321" not in sanitized
        assert "550e8400-e29b-41d4-a716-446655440000" not in sanitized
        assert "super_secret_value" not in sanitized

    def test_clean_message_has_zero_redactions(self) -> None:
        radar = ReplyRadar()
        msg = "Prod deploy on Friday went sideways again"
        sanitized, count = radar.sanitize_message(msg)
        assert sanitized == msg
        assert count == 0


class TestSuggestReactions:
    @pytest.mark.parametrize(
        ("message", "expected_top_vibe"),
        [
            ("Prod outage right after our Friday deploy, rollback alert fired!", "prod_outage"),
            ("All tests green, shipped and merged on the first pass!", "first_pass_win"),
            ("Let's circle back for stakeholder alignment on synergy.", "awkward_corporate"),
            ("Yikes, I hit reply all in the wrong chat, so embarrassing.", "cringe"),
            ("Wait a second, it just clicked — mind blown plot twist!", "mind_blown"),
            ("Oh sure, totally a groundbreaking idea, what could go wrong.", "sarcastic_agreement"),
            ("Exhausted and burned out after back to back meetings all week.", "tired_burnout"),
            ("Told you so, I called it and kept the receipts.", "petty_triumph"),
            ("Congrats team, well deserved, so proud and awesome work!", "wholesome_hype"),
            ("Huh? I am confused, this makes no sense???", "confused_buffering"),
        ],
    )
    def test_diverse_chat_moments_map_to_expected_vibes(
        self, message: str, expected_top_vibe: str
    ) -> None:
        radar = ReplyRadar()
        suggestions = radar.suggest_reactions(message)

        assert 3 <= len(suggestions) <= 5
        assert suggestions[0].vibe_label == expected_top_vibe
        for item in suggestions:
            assert isinstance(item, ReactionIntentSuggestion)
            assert item.safe_query
            assert item.concepts
            assert item.rubrics
            assert all(isinstance(r, VisualRubric) for r in item.rubrics)
            assert 0.0 <= item.confidence <= 1.0

    def test_work_slack_excludes_edgy_vibes(self) -> None:
        radar = ReplyRadar()
        for msg in (
            "Told you so, I called it, vindicated and karma!",
            "Sure, totally groundbreaking, obviously what could go wrong.",
        ):
            suggestions = radar.suggest_reactions(msg, audience="work_slack")
            assert 3 <= len(suggestions) <= 5
            labels = {s.vibe_label for s in suggestions}
            assert "petty_triumph" not in labels
            assert "sarcastic_agreement" not in labels

    def test_no_raw_pii_or_unique_words_leak_into_safe_query(self) -> None:
        radar = ReplyRadar()
        sentinel_words = (
            "fluffernutter",
            "secretcorp",
            "zqxjkp",
            "123456789",
            "janedoe",
        )
        raw = (
            'fluffernutter prod outage! Email janedoe@secretcorp.io '
            'call 555-867-5309 id 123456789 "zqxjkp"'
        )
        suggestions = radar.suggest_reactions(raw)
        assert suggestions
        for item in suggestions:
            assert item.pii_redacted_count == 4
            lowered_query = item.safe_query.lower()
            for word in sentinel_words:
                assert word not in lowered_query
