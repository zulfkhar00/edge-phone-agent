"""After Share, Instagram (since 3 Dec 2026) lands on the Reels feed with an upload bar and then a "Done posting ... Send"
snackbar lying over the tab bar. The post check must wait them out, never tap them, and still reach the profile.

The notice nodes come before the tab in each screen, so in the fake they are on top: a tap on a covered tab lands on the
notice (and is recorded), exactly like on the phone."""

from __future__ import annotations

import time

import pytest

import instagram_upload as iu
import phone
from fake_phone import N, FakePhone
from phone import Abort

TAB_BOX = [560, 1440, 680, 1515]      # the floating tab bar's Profile tab on phone-2 (centre 620,1478)
SNACK_BOX = [14, 1382, 706, 1505]     # the snackbar / upload bar over it
SEND_BOX = [600, 1415, 700, 1490]


def hit(name):
    return lambda p: p.state.setdefault("hit", []).append(name)


def after(polls: int, screen: str):
    """A node-less spec that moves the fake to `screen` once this screen has been looked at `polls` times."""
    def spec(p):
        k = f"polls:{p.screen}"
        p.state[k] = p.state.get(k, 0) + 1
        if p.state[k] >= polls:
            p.go(screen)
        return None
    return spec


def tab():
    return N("Profile", rid="profile_tab", box=TAB_BOX, go="profile")


def snack():
    return [N("Done posting. Want to send it directly to friends?", box=SNACK_BOX, go=hit("snackbar")),
            N("Send", box=SEND_BOX, go=hit("Send"))]


def screens(**extra):
    s = {
        "uploading": [after(3, "done"), N("Sharing to Reels… • 34.1%", box=SNACK_BOX, go=hit("upload bar")), tab()],
        "done": [*snack(), tab()],
        "home": [N("Instagram"), tab()],
        "profile": [N("Profile"), N(rid="profile_tab_layout", box=[0, 700, 720, 760]), tab()],
    }
    s.update(extra)
    return s


@pytest.fixture(autouse=True)
def fake_clock(monkeypatch, tmp_path):
    now = [1000.0]
    monkeypatch.setattr(time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    monkeypatch.setattr(time, "time", lambda: now[0])
    monkeypatch.setattr(phone, "SHOTS", tmp_path / "runs")


def test_upload_bar_then_a_lingering_snackbar_are_waited_out_with_back_never_tapped(capsys):
    p = FakePhone(screens(), "uploading", on_back={"done": "home"})
    assert iu.wait_upload_overlay(p) is True
    assert p.d.pressed == ["back"] and p.screen == "home" and p.taps == []
    iu.go_profile_tab(p)
    assert p.taps == ["Profile tab"] and p.screen == "profile" and "hit" not in p.state
    out = capsys.readouterr().out
    assert out.count("notice: Sharing to Reels") == 1 and "notice: Done posting" in out


def test_a_snackbar_that_goes_by_itself_needs_no_back():
    s = screens(done=[after(4, "home"), *snack(), tab()])
    p = FakePhone(s, "uploading")
    assert iu.wait_upload_overlay(p) is True
    assert p.d.pressed == [] and p.screen == "home" and p.taps == []


def test_the_snackbar_may_follow_the_upload_bar_a_moment_later():
    s = screens(uploading=[after(2, "gap"), N("Sharing to Reels… • 80%", box=SNACK_BOX), tab()],
                gap=[after(1, "done"), tab()], done=[after(2, "home"), *snack(), tab()])
    p = FakePhone(s, "uploading")
    assert iu.wait_upload_overlay(p) is True   # one clear look between the bar and the snackbar is not the end
    assert p.screen == "home"


def test_the_older_flow_without_any_notice_returns_at_once():
    p = FakePhone(screens(), "home")
    assert iu.wait_upload_overlay(p) is False
    assert p.d.pressed == [] and p.taps == []


def test_an_upload_bar_that_never_goes_fails_as_maybe_live():
    s = screens(uploading=[N("Sharing to Reels… • 12%", box=SNACK_BOX), tab()])
    p = FakePhone(s, "uploading")
    with pytest.raises(Abort, match="may be live"):
        iu.wait_upload_overlay(p, wait_s=60)
    assert p.taps == []


def test_a_snackbar_that_follows_to_home_gets_one_back_only_then_fails_as_maybe_live():
    s = screens(home=[*snack(), tab()])        # the notice stays up on Home too: a second Back there would close Instagram
    p = FakePhone(s, "done", on_back={"done": "home"})
    with pytest.raises(Abort, match="may be live"):
        iu.wait_upload_overlay(p, wait_s=120)
    assert p.d.pressed == ["back"] and p.taps == [] and "hit" not in p.state


def test_a_covered_profile_tab_is_never_tapped():
    p = FakePhone(screens(), "done")            # Back does nothing here: the snackbar stays over the tab
    with pytest.raises(Abort, match="could not find Profile tab"):
        iu.go_profile_tab(p, wait_s=30)
    assert p.taps == [] and "hit" not in p.state and p.d.pressed == ["back"]


def test_go_profile_tab_taps_through_once_the_notice_is_gone():
    s = screens(done=[after(3, "home"), *snack(), tab()])
    p = FakePhone(s, "done")
    iu.go_profile_tab(p)
    assert p.taps == ["Profile tab"] and p.screen == "profile" and "hit" not in p.state


def test_open_profile_reels_does_not_tap_the_profile_tab_again_when_already_there():
    p = FakePhone(screens(), "profile")
    iu.open_profile_reels(p)
    assert p.taps == ["profile Reels tab"]


def test_open_profile_reels_from_home_still_goes_through_the_tab():
    s = screens(home=[N("Instagram"), N("Profile", rid="profile_tab", box=TAB_BOX, go="profile")])
    p = FakePhone(s, "home")
    iu.open_profile_reels(p)
    assert p.taps == ["Profile tab", "profile Reels tab"]
