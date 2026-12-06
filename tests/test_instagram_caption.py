"""The share-screen caption check (instagram_upload.caption_matches): the keyboard's own capitalisation passes, real typing
errors still fail. q1168 (5 Dec 2026) failed because the keyboard turned "? cutpress keeps" into "? Cutpress keeps"."""

from __future__ import annotations

import instagram_upload as iu

Q1168 = ("you restarted that take how many times? cutpress keeps the best version of every line and drops the ums. "
         "0:59 of raw footage in, a 0:23 reel out. cutpress.app #contentcreator #videoediting #reels #creatortips")


def test_keyboard_capitalisation_after_a_sentence_end_passes():
    shown = Q1168.replace("? cutpress", "? Cutpress").replace(". cutpress.app", ". Cutpress.app")
    assert shown != Q1168
    assert iu.caption_matches(shown, Q1168)


def test_identical_caption_passes():
    assert iu.caption_matches(Q1168, Q1168)


def test_whitespace_runs_are_not_errors():
    assert iu.caption_matches("one take,  two mess-ups ", "one take, two mess-ups")


def test_typing_errors_still_fail():
    cap = "one take, two mess-ups and a long pause"
    assert not iu.caption_matches("one take, two mess-ips and a long pause", cap)  # changed letter
    assert not iu.caption_matches("one take, two mess-ups and a long", cap)  # cut short
    assert not iu.caption_matches("one take, two mess-ups and a long pausee", cap)  # extra letter
    assert not iu.caption_matches("", cap)


def test_no_field_fails():
    assert not iu.caption_matches(None, "anything")
