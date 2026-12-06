"""Upload one video as an Instagram Reel on the phone, end to end, checking every screen before tapping.

Steps (see flows/instagram_upload.md): copy to gallery -> Home "+" -> New reel gallery -> newest video
(must be dated today) -> editor Next -> share screen (caption, audience, all toggles off) -> Share ->
confirm it is at the top of the Home feed. Facebook, Your story, AI label, Save draft, location and
tag-people are never touched; if any toggle is on, the run aborts instead of guessing.

Usage:
  python instagram_upload.py VIDEO.mp4 --caption "text" --audience everyone
  python instagram_upload.py VIDEO.mp4 --caption "test" --audience close_friends --delete-after   # test mode
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import tomllib
from datetime import date
from pathlib import Path

from phone import SERIAL, Abort, Phone

PKG = "com.instagram.android"
_CONFIG = Path(__file__).parent / "config.toml"
CFG = tomllib.loads(_CONFIG.read_text()) if _CONFIG.exists() else {}  # missing only in CI / tests
AUDIENCE = {"everyone": "Everyone", "close_friends": "Close Friends"}
POPUPS = ("No, thanks", "Not now", "Not Now", "Remind me later")  # dismiss buttons for nag dialogs


PROMO_SHEETS = ("Stand out with a verified badge", "Meta One", "Meta Verified")  # paid-upsell sheets: close, never tap


def caption_matches(shown: str | None, caption: str) -> bool:
    """Whether the caption field shows the caption we typed. The keyboard capitalises a word after a sentence end
    ("how many times? cutpress keeps" -> "? Cutpress keeps", seen live on q1168; Threads had the same on q846), so a
    case difference is not a typing error, and neither is a run of whitespace. Missing or changed letters still are."""
    def norm(s: str | None) -> str:
        return re.sub(r"\s+", " ", s or "").strip().casefold()
    return shown is not None and norm(shown) == norm(caption)


def dismiss_popups(p: Phone) -> None:
    for _ in range(3):
        ns = p.nodes()
        if any(n["label"].startswith(PROMO_SHEETS) for n in ns):
            print("  closing a promo sheet with Back (never its button)", flush=True)
            p.d.press("back")
            time.sleep(1.5)
            continue
        hit = next((n for n in ns if n["label"] in POPUPS and n.get("clickable") == "true"), None)
        if hit is None:
            return
        p.tap_node(hit, f"dismiss '{hit['label']}'")


def discard_unfinished(p: Phone) -> None:
    """If a half-finished reel from an earlier aborted run is waiting, throw it away (never save it as a draft)."""
    if not p.find("Keep editing your draft?"):
        return
    p.tap_node(p.find("Keep editing", clickable=True), "Keep editing (to reach the discard option)")
    time.sleep(3)
    discard_session(p)


def discard_session(p: Phone) -> None:
    """Back out of an unfinished reel (share screen or editor) and choose Start over, never Save draft."""
    for _ in range(4):
        start_over = p.find("Start over")
        if start_over:
            p.tap_node(start_over, "Start over (discard)")
            time.sleep(2)
            return
        if p.find("New reel") and p.find("REEL"):  # back in the empty gallery: nothing to discard
            return
        p.d.press("back")
        time.sleep(2)
    p.fail("could not reach 'Start over' to discard the unfinished reel")


def open_profile_reels(p: Phone) -> None:
    """Profile tab, then the Reels tab of the profile grid (tapped once: a second tap opens a sort menu)."""
    p.wake()
    dismiss_popups(p)
    if p.by_id("profile_tab_layout") is None:  # not on the profile yet: go_profile_tab may already have brought us there
        go_profile_tab(p, wait_s=40)  # (a sheet or a posting notice may cover the tab bar)
        p.wait("profile", "Profile", timeout=20)
    tabs = None
    for _ in range(10):  # the grid's tab row renders a moment after the header
        tabs = p.by_id("profile_tab_layout")
        if tabs:
            break
        time.sleep(1.5)
        p.wake()
    if tabs is None:
        p.fail("profile tabs not found")
    x1, y1, x2, y2 = tabs["box"]
    p.tap(x1 + (x2 - x1) * 3 // 8, (y1 + y2) // 2, "profile Reels tab")
    time.sleep(2)
    if p.find("Most viewed"):  # the tab was already selected; tapping again opened its sort menu
        p.d.press("back")
        time.sleep(1)


def audience_value(ns: list[dict]) -> str:
    """The audience the share screen currently shows ("Everyone" / "Close Friends"). Older Instagram builds put it in an
    `inline_subtitle` node; newer ones (phone-2, Nov 2026) list the "Audience" label and its value as consecutive nodes."""
    by_id = next((n["label"] for n in ns if n.get("resource-id", "").endswith(":id/inline_subtitle")), "")
    if by_id:
        return by_id
    labels = [n["label"] for n in ns]
    if "Audience" in labels:
        nxt = labels[labels.index("Audience") + 1:][:1]
        if nxt and nxt[0] in AUDIENCE.values():
            return nxt[0]
    return ""


def keyboard_open(p: Phone) -> bool:
    return any(n.get("resource-id", "").endswith(("key_pos_space", "input_method_nav_back")) or n["label"] == "Space"
               for n in p.nodes())


def scroll(p: Phone, down: bool = True) -> None:
    if keyboard_open(p):
        p.fail("refusing to scroll while the keyboard is open (the swipe would type into the caption)")
    a, b = ("1300", "500") if down else ("500", "1300")
    p.adb("shell", "input", "swipe", "360", a, "360", b, "350")
    time.sleep(1.5)


def finish_share_sheets(p: Phone) -> None:
    """The one-time sheets that can sit between the share screen's button and the reel being published. Both are the owner's
    publish confirmation (they are only ever opened by our own tap on Share / Next), never a promo:
      * "About Reels" (2026-11-25, the first reel of an account, build 457): "Next" opens it; its Share button publishes.
      * "Update on your original audio ... Meta AI app" (2026-11-03): both its buttons share. Which one is the account owner's
        choice: [instagram].meta_ai_audio = "off" | "allow"."""
    end = time.time() + 14
    said_about = False
    while time.time() < end:
        nux = p.by_id("clips_nux_sheet_share_button")
        if nux is not None and not said_about:
            said_about = True
            p.tap_node(nux, "Share (About Reels notice)")
            end = max(end, time.time() + 8)   # the Meta AI notice may follow
        elif p.find("Turn off and share"):
            choice = (CFG.get("instagram") or {}).get("meta_ai_audio")
            if choice == "off":
                p.tap_node(p.find("Turn off and share"), "Turn off and share (Meta AI audio off)")
            elif choice == "allow":
                p.tap_node(p.by_id("clips_original_audio_nux_sheet_share_button"), "Share (Meta AI audio allowed)")
            else:
                p.tap_node(p.find("Dismiss"), "dismiss the Meta AI audio notice")
                p.fail("Instagram asks whether Meta AI may reuse our original audio; set [instagram] meta_ai_audio "
                       "= \"off\" or \"allow\" in config.toml (nothing was shared)")
            return
        time.sleep(1)


REEL_TILE = re.compile(r"^Reel by .+\. View Count \d[\d.,KMkm]*\.")


def share_screen_open(ns: list[dict]) -> bool:
    return any(n.get("resource-id", "").endswith(":id/share_button") or n["label"] == "Save draft" for n in ns)


def progress_labels(ns: list[dict]) -> list[str]:
    return [n["label"] for n in ns if re.match(r"(?i)^(sharing|posting|uploading|your reel (is|was|has)|reel shared|shared)\b", n["label"])]


# 3 Dec 2026 (phone-2, build 457: a server-side change, the app did not update): after Share, Instagram lands on the Reels
# feed and shows the upload as a bar at the bottom ("Sharing to Reels… • 34.1%"), then a snackbar "Done posting. Want to
# send it directly to friends?" with a Send button. Both lie over the tab bar, so the tap on the Profile tab hit the
# snackbar and the check gave up: 5 of 5 @cutpressapp reels on 3-4 Dec were live but ended "profile tabs not found".
# Neither is ever tapped (Send shares the reel with people); the flow waits for them and backs out of the feed.
UPLOAD_OVERLAY = re.compile(r"(?i)^(sharing to reels|done posting|want to send it directly)")
DONE_POSTING = re.compile(r"(?i)^done posting")


def upload_overlays(ns: list[dict]) -> list[dict]:
    return [n for n in ns if UPLOAD_OVERLAY.match(n["label"])]


def covering(ns: list[dict], x: int, y: int) -> list[dict]:
    """The upload bar, the 'Done posting' snackbar or a Send button lying over the point (x, y)."""
    return [n for n in ns if (UPLOAD_OVERLAY.match(n["label"]) or n["label"] == "Send")
            and n["box"][0] <= x <= n["box"][2] and n["box"][1] <= y <= n["box"][3]]


def wait_upload_overlay(p: Phone, wait_s: int = 300, linger_s: int = 20) -> bool:
    """After the share screen closed: wait until the upload bar and the 'Done posting' snackbar are off the tab bar. True when
    Instagram said 'Done posting'. A snackbar still up after linger_s is left with one Back (the Reels feed goes back to
    Home, which does not show it; a second Back on Home would close Instagram); its Send button is never tapped."""
    end = time.time() + wait_s
    seen: set[str] = set()
    done_at: float | None = None
    backs = clear = 0
    while time.time() < end:
        p.wake()
        ov = upload_overlays(p.nodes())
        for n in ov:
            key = re.sub(r"\s*[•·]?\s*[\d.,]+\s*%", "", n["label"])  # one line per notice, not one per percent
            if key not in seen:
                seen.add(key)
                print(f"  notice: {n['label']}", flush=True)
        if any(DONE_POSTING.match(n["label"]) for n in ov):
            done_at = done_at or time.time()
            if time.time() - done_at >= linger_s and backs < 1:
                backs += 1
                print("  the 'Done posting' notice still covers the tab bar: Back (never its Send button)", flush=True)
                p.d.press("back")
        if ov:
            clear = 0
        else:
            clear += 1
            # nothing ever shown (the older flow) or the snackbar came and went: done. After the upload bar alone, look
            # twice: the snackbar can follow it a moment later.
            if not seen or done_at is not None or clear >= 2:
                return done_at is not None
        time.sleep(2)
    p.fail(f"the upload bar / 'Done posting' notice still covers the tab bar {wait_s} s after Share (the reel may be live)")


def wait_share_done(p: Phone, wait_s: int = 90) -> None:
    """After Share: wait for the share screen to close (the upload then runs in the background). Prints the posting / shared
    notices it sees. Never taps Back on the share screen (that asks about saving a draft)."""
    end = time.time() + wait_s
    seen: set[str] = set()
    while time.time() < end:
        p.wake()
        ns = p.nodes()
        for lab in progress_labels(ns):
            if lab not in seen:
                seen.add(lab)
                print(f"  notice: {lab}", flush=True)
        if not share_screen_open(ns):
            return
        time.sleep(3)
    p.fail(f"the share screen is still open {wait_s} s after Share: the reel was not sent (nothing was published)")


def go_profile_tab(p: Phone, wait_s: int = 60) -> None:
    """Reach the profile tab even when a sheet, the Reels feed or an upload overlay covers the tab bar. The tab is never
    tapped while the upload bar, the 'Done posting' snackbar or its Send button lies over it (the tap would land on them)."""
    end = time.time() + wait_s
    backs = 0
    backed_for_cover = False
    while time.time() < end:
        p.wake()
        dismiss_popups(p)
        ns = p.nodes()
        if p.by_id("profile_tab_layout", ns) is not None:  # already on the profile
            return
        tab = p.by_id("profile_tab", ns) or next((n for n in ns if n["label"] == "Profile" and n.get("clickable") == "true"), None)
        if tab is not None:
            if not covering(ns, *tab["center"]):
                p.tap_node(tab, "Profile tab")
                return
            if not backed_for_cover and not share_screen_open(ns):  # once: Back leaves the Reels feed for Home, then wait
                backed_for_cover = True
                print("  a posting notice covers the Profile tab: Back (never its Send button)", flush=True)
                p.d.press("back")
        elif not share_screen_open(ns) and backs < 3:  # a full-screen viewer without the tab bar: Back out of it
            backs += 1
            p.d.press("back")
        time.sleep(2)
    p.fail("could not find Profile tab")


def reel_tiles(ns: list[dict]) -> list[dict]:
    """The reel tiles of the profile's Reels tab, newest first (reading order). Any view count, not just 0."""
    return sorted((n for n in ns if REEL_TILE.match(n.get("content-desc") or n["label"])), key=lambda n: (n["box"][1], n["box"][0]))


def find_new_reel(p: Phone, caption: str, wait_s: int = 360) -> dict | None:
    """Poll the Reels grid (pull to refresh) until one of the newest 3 reels carries our caption. Opens it and returns the tile,
    leaving the reel viewer open."""
    end = time.time() + wait_s
    rx = re.compile(re.escape(caption[:25]))
    while time.time() < end:
        p.wake()
        if p.find("Most viewed"):  # the sort menu got opened; close it
            p.d.press("back")
            time.sleep(1)
        for tile in reel_tiles(p.nodes())[:3]:
            p.tap_node(tile, "reel tile")
            ns = p.wait("reel viewer", "More", timeout=20)
            if p.find(rx, ns):
                return tile
            p.d.press("back")  # not ours (an older reel): back to the grid, next tile
            time.sleep(2)
        time.sleep(10)
        p.adb("shell", "input", "swipe", "360", "900", "360", "1500", "300")  # pull to refresh
        time.sleep(4)
    return None


def upload(video: Path, caption: str, audience: str, delete_after: bool, preview: bool = False) -> None:
    p = Phone(SERIAL)
    today = f"{date.today():%B} {date.today().day}, {date.today().year}"  # e.g. "November 2, 2026"

    print("1. copy video to the gallery", flush=True)
    remote = p.push_video(video)
    try:
        _upload(p, remote, caption, audience, delete_after, today, preview)
    except Abort:
        try:
            if p.find("Share") or p.find("Edit video") or p.find("Start over") or p.find("Save draft"):
                discard_session(p)
        except Abort:
            pass
        raise
    finally:
        p.remove_video(remote)
        print("  removed the copied video from the phone", flush=True)


def _upload(p: Phone, remote: str, caption: str, audience: str, delete_after: bool, today: str, preview: bool = False) -> None:

    print("2. open Instagram -> Create", flush=True)
    p.wake()
    p.d.app_start(PKG, stop=True)
    p.wait("home screen", "Home", "Reels", "Profile", timeout=30)
    dismiss_popups(p)
    p.tap_node(p.by_id("action_bar_left_button"), "Create (+)")
    time.sleep(2)
    if p.find("Keep editing your draft?"):
        discard_unfinished(p)
        if not p.find("New reel"):  # "Start over" usually lands back in the gallery already
            p.d.app_start(PKG, stop=True)
            p.wait("home screen", "Home", timeout=30)
            p.tap_node(p.by_id("action_bar_left_button"), "Create (+) again")

    # Since 2026-11-03 "+" can open on the POST tab ("New post"), and the new INSTANTS tab pushes REEL off the
    # right edge of the tab strip: select the REEL tab by its id (uiautomator taps its visible part).
    end = time.time() + 10
    while time.time() < end and not p.find("New reel"):
        if p.find("New post") or p.by_id("cam_dest_feed"):
            reel_tab = p.d(resourceId=f"{PKG}:id/cam_dest_clips")
            if reel_tab.exists:
                print("  '+' opened on New post: switching to the REEL tab", flush=True)
                reel_tab.click()
                time.sleep(3)
                continue
        time.sleep(1)

    print("3. New reel gallery -> newest video", flush=True)
    p.wait("New reel gallery", "New reel", "REEL")
    tiles: list[dict] = []
    end = time.time() + 20  # thumbnails load a few seconds after the gallery opens
    while time.time() < end and not tiles:
        tiles = sorted((n for n in p.nodes() if n["label"].startswith("Unselected Video thumbnail")),
                       key=lambda n: (n["box"][1], n["box"][0]))
        if not tiles:
            time.sleep(1.5)
    if not tiles:
        p.fail("no video tiles in the gallery")
    if today not in tiles[0]["label"]:
        p.fail(f"newest video tile is not from today ({tiles[0]['label'][:80]!r})")
    time.sleep(2)  # tiles are listed a moment before they accept taps
    for attempt in range(2):
        p.tap_node(tiles[0], "newest video")
        end = time.time() + 12
        while time.time() < end and not p.find("Edit video"):
            time.sleep(1)
        if p.find("Edit video"):
            break

    print("4. editor -> Next", flush=True)
    p.wait("reel editor", "Next", "Edit video", timeout=20)
    p.tap_node(p.by_id("clips_right_action_button"), "Next")

    print("5. share screen", flush=True)
    ns = p.wait("share screen", "New reel", "Save draft", timeout=30)  # its share button may say "Share" or "Next"
    p.tap_node(p.by_id("caption_input_text_view", ns), "caption field")
    p.d(resourceId=f"{PKG}:id/caption_input_text_view").clear_text()
    time.sleep(0.5)
    p.type_text(caption)
    # commit the caption: a "Done" check mark (since 2026-11-03) or an "OK" button; then make sure the keyboard is
    # gone, because the scroll below is a swipe and on the keyboard it would gesture-type letters into the caption
    done = p.find("Done") or p.find("OK", clickable=True)
    if done:
        p.tap_node(done, f"{done['label']} (commit caption)")
        time.sleep(1.5)
    for _ in range(2):
        if not keyboard_open(p):
            break
        p.d.press("back")
        time.sleep(1.5)
    if keyboard_open(p):
        p.fail("the keyboard would not close after the caption")
    field = p.by_id("caption_input_text_view")
    shown = field.get("text") if field is not None else None
    if not caption_matches(shown, caption):
        p.fail(f"caption field shows {shown!r}, expected {caption!r}")
    if shown != caption:
        print(f"  note: the keyboard changed the caption's case or spacing: {shown!r}", flush=True)

    scroll(p)
    want = AUDIENCE[audience]
    ns = p.wait("share screen settings", "Audience", "Facebook", "Your story")
    current = audience_value(ns)
    if current != want:
        p.tap_node(p.find("Audience", ns), "Audience row")
        ns = p.wait("audience screen", "Who can see your reel", want)
        row = p.find(want, ns)
        # the radio button sits at the right end of the row
        p.tap(660, row["center"][1], f"audience '{want}' radio")
        ok = p.find("OK", clickable=True)
        if ok:
            p.tap_node(ok, "OK (audience info)")
        p.d.press("back")
        time.sleep(1.5)
        ns = p.wait("share screen settings", "Audience", "Facebook")
        current = audience_value(ns)
        if current != want:
            p.fail(f"audience did not stick (shows {current!r})")

    xml = p.d.dump_hierarchy()
    toggles_on = re.findall(r'checkable="true" checked="true"', xml)
    if toggles_on:
        p.fail(f"{len(toggles_on)} toggle(s) are on (Facebook / Your story / AI label); refusing to share")

    if preview:
        shot = Path(__file__).parent / "runs" / f"preview-instagram-{time.strftime('%m%d-%H%M%S')}{'-' + os.environ['PHONE_ID'] if os.environ.get('PHONE_ID') else ''}.png"
        shot.parent.mkdir(exist_ok=True)
        p.d.screenshot(str(shot))
        print(f"6. PREVIEW  (audience: {want}, caption: {caption!r}): share screen is filled, NOT sharing; screenshot {shot}", flush=True)
        discard_session(p)   # Start over, never Save draft
        print("RESULT " + json.dumps({"app": "instagram", "preview": True, "shot": str(shot), "audience": want, "chars": len(caption)}), flush=True)
        return

    print(f"6. SHARE  (audience: {want}, caption: {caption!r})", flush=True)
    p.tap_node(p.by_id("share_button"), "Share")
    finish_share_sheets(p)

    print("7. confirm it on the profile's Reels tab", flush=True)
    wait_share_done(p)
    if wait_upload_overlay(p):
        print("  Instagram says: Done posting", flush=True)
    go_profile_tab(p)
    open_profile_reels(p)
    tile = find_new_reel(p, caption, wait_s=360)
    if tile is None:
        p.fail(f"no reel with the caption {caption[:25]!r} among the newest reels on the profile after 6 minutes")
    print("  OK: reel found with the right caption", flush=True)
    ns = p.nodes()  # the reel viewer is open on the new reel

    if delete_after:
        print("8. delete the test reel", flush=True)
        p.tap_node(p.find("More", ns), "reel menu")
        ns = p.wait("reel menu", "Delete")
        p.tap_node(next(n for n in ns if n["label"] == "Delete"), "Delete")
        p.wait("delete confirm", "Delete reel?")
        p.tap_node(p.by_id("igds_alert_dialog_primary_button"), "Delete (confirm)")
        time.sleep(3)
        print("  deleted", flush=True)

    print("done", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("video", type=Path)
    ap.add_argument("--caption", required=True)
    ap.add_argument("--audience", choices=AUDIENCE, default="everyone")
    ap.add_argument("--account", help="switch to this already-logged-in account first")
    ap.add_argument("--delete-after", action="store_true", help="for tests: delete the reel once verified")
    ap.add_argument("--preview", action="store_true", help="rehearse: fill the share screen, screenshot, Start over; never tap Share")
    a = ap.parse_args()
    try:
        if a.account:
            import accounts
            p = Phone(SERIAL)
            accounts.switch(p, "instagram", a.account)
        upload(a.video, a.caption, a.audience, a.delete_after, a.preview)
    except Abort as e:
        print(f"ABORTED: {e}", flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
