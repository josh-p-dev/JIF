"""Tests for ReactionSculptor and SculptDiff."""

from __future__ import annotations

from jif.contracts import Pin, validate_turn
from jif.sculptor import ReactionSculptor, SculptDiff
from jif.session import JifSession


def test_parse_pin_avoid_and_pacing_pills() -> None:
    sculptor = ReactionSculptor()
    diff = sculptor.parse_refinement(
        "keep expression from #2, lose the text, slower beat",
        visible_clip_ids=["clip_a", "clip_2", "clip_c"],
    )
    assert isinstance(diff, SculptDiff)
    assert diff.added_pins == (Pin(clip_id="clip_2", facet="expression"),)
    assert diff.added_avoid == ("text_overlay",)
    assert diff.added_prefer == ("slow_pacing",)
    assert diff.pills == ("pin:expression@clip_2", "-text_overlay", "+slow_pacing")
    assert diff.undo_requested is False
    assert diff.reset_requested is False


def test_parse_undo_and_clear_pins() -> None:
    sculptor = ReactionSculptor()
    undo_diff = sculptor.parse_refinement("undo")
    assert undo_diff.undo_requested is True
    assert undo_diff.pills == ("undo",)

    clear_diff = sculptor.parse_refinement("clear pins")
    assert clear_diff.cleared == ("pins",)
    assert clear_diff.pills == ("clear:pins",)
    assert clear_diff.added_avoid == ()

    reset_diff = sculptor.parse_refinement("reset")
    assert reset_diff.reset_requested is True
    assert set(reset_diff.cleared) == {"pins", "must", "prefer", "avoid", "anchor_id"}


def test_multi_turn_sculpting_session() -> None:
    session = JifSession("sess-sculpt-1")
    sculptor = ReactionSculptor()
    visible = ["clip_1", "clip_2", "clip_3"]

    turn1, diff1 = sculptor.apply_to_session(
        session,
        "polite smile hiding dread",
        visible_clip_ids=visible,
    )
    assert turn1 is not None
    assert validate_turn(turn1).text == "polite smile hiding dread"
    assert session.revision == 1
    assert diff1.pills == ()

    turn2, diff2 = sculptor.apply_to_session(
        session,
        "keep expression from #2, lose the text, slower beat",
        visible_clip_ids=visible,
    )
    assert turn2 is not None
    assert validate_turn(turn2).pins == [Pin(clip_id="clip_2", facet="expression")]
    assert session.revision == 2
    assert session.pins == [Pin(clip_id="clip_2", facet="expression")]
    assert session.avoid == ["text_overlay"]
    assert session.prefer == ["slow_pacing"]
    assert diff2.pills == ("pin:expression@clip_2", "-text_overlay", "+slow_pacing")

    turn3, diff3 = sculptor.apply_to_session(session, "undo", visible_clip_ids=visible)
    assert turn3 is None
    assert diff3.undo_requested is True
    assert session.revision == 1
    assert session.pins == []
    assert session.avoid == []
    assert session.prefer == []

    turn4, _ = sculptor.apply_to_session(
        session,
        "keep energy from #1",
        visible_clip_ids=visible,
    )
    assert turn4 is not None
    assert validate_turn(turn4).pins == [Pin(clip_id="clip_1", facet="energy")]
    assert session.pins == [Pin(clip_id="clip_1", facet="energy")]

    turn5, diff5 = sculptor.apply_to_session(session, "clear pins", visible_clip_ids=visible)
    assert turn5 is not None
    assert validate_turn(turn5).clear == ["pins"]
    assert diff5.cleared == ("pins",)
    assert session.pins == []
