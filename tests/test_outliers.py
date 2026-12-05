"""Grid tiles have no ids, so scrolled screens are stitched by their view-count texts."""

from __future__ import annotations

import outliers


def t(*raws):
    return [{"raw": r, "views": outliers.count(r)} for r in raws]


def test_merge_drops_the_overlap():
    got = outliers.merge(t("1", "22.4K", "3", "331K", "61K", "6"), t("331K", "61K", "6", "7", "8", "9"))
    assert [x["raw"] for x in got] == ["1", "22.4K", "3", "331K", "61K", "6", "7", "8", "9"]


def test_merge_without_overlap_appends():
    assert [x["raw"] for x in outliers.merge(t("1", "2"), t("3"))] == ["1", "2", "3"]


def test_merge_same_screen_adds_nothing():
    assert len(outliers.merge(t("1", "2", "3"), t("1", "2", "3"))) == 3


def test_counts():
    assert outliers.count("331K") == 331000 and outliers.count("1,886") == 1886 and outliers.count("2.5M") == 2500000


def test_loop_length_finds_one_play():
    import random

    import reel_record as rr
    rnd = random.Random(1)
    play = [bytes(rnd.randrange(256) for _ in range(64)) for _ in range(int(7.5 * rr.FPS))]  # a 7.5 s reel
    frames = (play * 4)[: 25 * rr.FPS]  # 25 s of it looping
    assert rr.loop_length(frames) == 7.5
    assert rr.loop_length([bytes(64)] * 100) is None  # a still picture: no loop to see


# -- opening a profile (Instagram 456, Dec 2026: the handle moved from the action bar title to the profile header)

def _profile_phone(title_rid: str, handle: str = "submagic.co"):
    from fake_phone import FakePhone, N
    screens = {
        "profile": [N(handle, rid=title_rid), N("www.submagic.co"),
                    N("Reels", rid="profile_tab_icon_view", go="reels")],
        "reels": [N("Reels", rid="profile_tab_icon_view")],
    }
    return FakePhone(screens, start="profile")


def test_open_profile_reads_the_handle_from_the_profile_header(monkeypatch):
    monkeypatch.setattr(outliers.time, "sleep", lambda s: None)
    p = _profile_phone("profile_header_prominent_name")
    assert outliers.open_profile(p, "submagic.co") is True
    assert p.taps == ["profile Reels tab"]


def test_open_profile_still_reads_the_old_action_bar_title(monkeypatch):
    monkeypatch.setattr(outliers.time, "sleep", lambda s: None)
    assert outliers.open_profile(_profile_phone("action_bar_title"), "submagic.co") is True


def test_open_profile_full_name_in_the_header_and_handle_elsewhere(monkeypatch):
    from fake_phone import FakePhone, N
    monkeypatch.setattr(outliers.time, "sleep", lambda s: None)
    p = FakePhone({"profile": [N("Alex Hormozi", rid="profile_header_prominent_name"), N("hormozi"),
                               N("Reels", rid="profile_tab_icon_view", go="profile")]}, start="profile")
    assert outliers.open_profile(p, "hormozi") is True


def test_open_profile_wrong_account_or_missing_page(monkeypatch):
    from fake_phone import FakePhone, N
    monkeypatch.setattr(outliers.time, "sleep", lambda s: None)
    assert outliers.open_profile(_profile_phone("profile_header_prominent_name", "someone.else"), "submagic.co") is False
    gone = FakePhone({"x": [N("Sorry, this page isn't available.")]}, start="x")
    assert outliers.open_profile(gone, "submagic.co") is False


# -- recording: scrcpy must not try to play the sound on the Pi (it has no audio output; that ended every recording)

class _Proc:
    def __init__(self, args, stderr_lines):
        self.args = args
        self.stderr = iter(stderr_lines)

    def poll(self):
        return None

    def terminate(self):
        pass

    def wait(self, timeout=None):
        return 0


def _recorder(tmp_path, monkeypatch, stderr_lines):
    import reel_record as rr
    procs = []
    monkeypatch.setattr(rr.subprocess, "Popen", lambda args, **k: procs.append(_Proc(args, stderr_lines)) or procs[-1])
    return rr.Recorder("FAKE", tmp_path / "r.mp4", seconds=5), procs


def test_recorder_records_sound_without_playing_it_here(tmp_path, monkeypatch):
    rec, procs = _recorder(tmp_path, monkeypatch, ["WARN: [FFmpeg] track 1: codec frame size is not set\n"])
    rec.start()
    assert rec.started > 0
    assert "--audio-source=playback" in procs[0].args and "--no-audio-playback" in procs[0].args


def test_recorder_start_failure_says_why(tmp_path, monkeypatch):
    import pytest
    alsa = "ERROR: Could not open audio device: ALSA: Couldn't open audio device: Unknown error 524\n"
    rec, _ = _recorder(tmp_path, monkeypatch, [alsa, "WARN: [FFmpeg] track 1: codec frame size is not set\n"])
    with pytest.raises(RuntimeError, match="did not start recording: ERROR: Could not open audio device"):
        rec.start()
