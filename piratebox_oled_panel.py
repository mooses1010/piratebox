#!/usr/bin/env python3
"""The OLED's share of the touch panel (docs/TOUCH-PANEL.md): short faces that
answer the buttons, a smile while the LCD shows its heart, and plain page
turning when there is no LCD to use. Draws and remembers for seconds only: no
XP, no events, nothing saved.

Messages on the socket, from the LCD program or the input service:
  {"face", "text", "seconds", "asked"}   a face; `asked` also with Silly Mode off
  {"nav": 1-5}                           a button, while the LCD cannot be used
  {"locked": true, "code", "got"}        a touch on locked controls, LCD not in use
  {"silly": true|false}, {"status": true}
  {"flair": {...}}, {"play": key}, {"duet": name, "seconds"}   for Flair (docs/OLED-FLAIR.md)
"""
import time

from PIL import ImageDraw

from piratebox_expressions import EXPRESSIONS, FACE_CX, FACE_CY, draw_face

SOCKET = "/run/piratebox-sensors/touch.sock"
NAV_S = 30.0                         # then the pages turn by themselves again
LOCK_S = 10.0
STATUS_S = 20.0
NOT_NOW = ("level_up", "achievement", "mode_transition", "silly_toggle_banner", "status_check_banner")   # shown once: never covered
FACES = {"heart": "happy"}           # drawn with hearts beside it


def small_heart(draw, x, y, r):
    draw.ellipse((x - r, y - r, x, y), fill="white")
    draw.ellipse((x, y - r, x + r, y), fill="white")
    draw.polygon([(x - r, y - r // 2 + 1), (x + r, y - r // 2 + 1), (x, y + r)], fill="white")


def draw_reply(draw, font_small, face, text="", warning=False):
    eyes, brows, mouth, decoration = EXPRESSIONS.get(FACES.get(face, face), EXPRESSIONS["idle"])
    draw_face(draw, eyes, brows, mouth, decoration)
    if face == "heart":
        small_heart(draw, FACE_CX - 50, FACE_CY, 8)
        small_heart(draw, FACE_CX + 50, FACE_CY, 8)
    if text:
        draw.text((64, 54), text, font=font_small, fill="white", anchor="ma")
    if warning:
        draw.rectangle((1, 1, 11, 11), outline="white")
        draw.text((4, 1), "!", font=font_small, fill="white")


def draw_locked(draw, font, font_small, code, got):
    draw.text((64, 2), "CONTROLS LOCKED", font=font_small, fill="white", anchor="ma")
    if code:
        draw.text((64, 18), "Tap in this order:", font=font_small, fill="white", anchor="ma")
        step = 16
        left = 64 - step * (len(code) - 1) // 2
        for i, c in enumerate(code):
            x = left + i * step
            if i < got:
                draw.rectangle((x - 6, 33, x + 6, 49), fill="white")
            draw.text((x, 35), c, font=font, fill="black" if i < got else "white", anchor="ma")
    else:
        draw.text((64, 24), "Open them on the", font=font_small, fill="white", anchor="ma")
        draw.text((64, 36), "admin page", font=font_small, fill="white", anchor="ma")


class Panel:
    def __init__(self, inbox, clock=time.monotonic):
        self.inbox, self.clock = inbox, clock
        self.face = None             # (face, text, until, asked)
        self.face_show = False       # it goes with an animation on the LCD, nobody pressed anything
        self.nav = None              # (position, until)
        self.lock = None             # (code, got, until)
        self.status_until = -1e9
        self.silly = None            # wanted state, for the daemon to write
        self.pages = ["status"]
        self.other = None            # takes messages that are not for the panel (piratebox_oled_flair.py)

    def hear(self, m):
        """One message -> True if the picture may change."""
        now = self.clock()
        num = lambda v, low, high: isinstance(v, (int, float)) and not isinstance(v, bool) and low <= v <= high  # noqa: E731
        if isinstance(m.get("face"), str) and (m["face"] in EXPRESSIONS or m["face"] in FACES):
            text = m.get("text") if isinstance(m.get("text"), str) else ""
            seconds = m["seconds"] if num(m.get("seconds"), 0.2, 15) else 3.0
            self.face = (m["face"], text[:22], now + seconds, m.get("asked") is True)
            self.face_show = m.get("from") == "show"
            self.nav = None          # the LCD is back in use
        elif m.get("nav") in (1, 2, 3, 4, 5) and num(m["nav"], 1, 5):
            self._turn(int(m["nav"]), now)
        elif m.get("locked") is True:
            code = m.get("code") if isinstance(m.get("code"), str) and len(m["code"]) <= 8 else ""
            self.lock, self.nav = (code, m["got"] if num(m.get("got"), 0, 8) else 0, now + LOCK_S), None
        elif m.get("locked") is False:
            self.lock = None
        elif isinstance(m.get("silly"), bool):
            self.silly = m["silly"]
        elif m.get("status") is True:
            self.status_until = now + STATUS_S
        else:
            return bool(self.other and self.other(m))
        return True

    def _turn(self, b, now):
        at = self.nav[0] if self.nav and now < self.nav[1] else None
        self.lock = None
        if b == 4:
            self.nav = None
        elif b == 5 or at is None:
            self.nav = (0, now + NAV_S)
        else:
            self.nav = (at + {1: -1, 2: 0, 3: 1}[b], now + NAV_S)

    def status_active(self):
        return self.clock() < self.status_until

    def page(self, page, tier, silly_on):
        """What goes over the daemon's own page: (page, extra) or None."""
        now = self.clock()
        if page in NOT_NOW:
            return None
        if self.lock and now < self.lock[2] and tier not in ("emergency", "fault"):
            return "panel", {"locked": self.lock[:2]}
        if self.nav and now < self.nav[1]:           # only pages of the serious rotation: they carry every warning
            return self.pages[self.nav[0] % len(self.pages)], None
        if self.face and now < self.face[2] and tier not in ("emergency", "fault") and (silly_on or self.face[3]):
            return "panel", {"face": self.face[:2], "warning": tier == "warning", "show": self.face_show}
        return None

    def wait(self, stopping, seconds, show):
        """Instead of stopping.wait(): the same time, but a message is shown at
        once. `show()` draws again; it is called when a message changed something
        and when a face is over."""
        end = self.clock() + seconds
        while not stopping.is_set():
            now = self.clock()
            if now >= end:
                return
            ends = [x for x in (self.face and self.face[2], self.lock and self.lock[2], self.nav and self.nav[1]) if x and now < x < end]
            heard = [self.hear(m) for m in self.inbox.take(min([end, *ends]) - now + (0.01 if ends else 0))]
            if not stopping.is_set() and (any(heard) or (ends and self.clock() >= min(ends))):
                show()


def render(draw, font, font_small, extra):
    if "locked" in extra:
        draw_locked(draw, font, font_small, *extra["locked"])
    else:
        draw_reply(draw, font_small, *extra["face"], extra.get("warning", False))


def good_night(saved, lively):
    """After a person has asked for the shutdown and the progress is written:
    [(picture, seconds)], two seconds in all. One still picture without Flair."""
    from PIL import Image, ImageFont
    try:
        small = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 9)
    except OSError:
        small = ImageFont.load_default()

    def face(name, text):
        img = Image.new("1", (128, 64))
        draw_reply(ImageDraw.Draw(img), small, name, text)
        return img

    bye, rest = "Log saved. Good night!" if saved else "Good night, Captain!", "Keep the power on!"
    if not lively:
        return [(face("sleeping", rest), 1.8)]
    out = [(face("happy", bye), 0.6), (face("waking", bye), 0.2), (face("sleeping", bye), 0.2), (face("waking", rest), 0.2), (face("sleeping", rest), 0.6)]
    last = out[-1][0]
    for half in (22, 12, 4, 1):                      # the lids close over the whole picture
        img = Image.new("1", (128, 64))
        img.paste(last.crop((0, 32 - half, 128, 32 + half)), (0, 32 - half))
        ImageDraw.Draw(img).rectangle((0, 32 - half, 127, 31 + half), outline="white")
        out.append((img, 0.04))
    return out


def picture(extra):
    """For the admin preview: 64 rows of 128 dots, as hex."""
    from PIL import Image, ImageFont
    try:
        font, small = (ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", n) for n in (11, 9))
    except OSError:
        font = small = ImageFont.load_default()
    img = Image.new("1", (128, 64))
    render(ImageDraw.Draw(img), font, small, extra)
    return img.tobytes().hex()
