"""Settings > Wi-Fi > Hotspot Setup: a phone sets the Wi-Fi by scanning the screen.

While this screen is in the stack the runtime keeps the hotspot running
(``hotspot.want("screen")``); mFruit OS also opens it by itself after a
while without a network. The screen only shows the service's state: code 1
joins the hotspot, code 2 opens the setup page; it switches to code 2 by
itself once a phone has joined (docs/platform/ADR/0016-hotspot-wifi-setup.md).
"""

from __future__ import annotations

from functools import lru_cache

from mfruitos.launcher.ui.components import Item, back_item, draw_footer
from mfruitos.launcher.ui.painter import Painter
from mfruitos.launcher.ui.screens.base import ListScreen, Screen
from mfruitos.launcher.ui.screens.dialogs import ChoiceScreen, confirm
from mfruitos.launcher.ui.theme import SCREEN_W
from mfruitos.system import hotspot, qr

MODE_TEXT = {"offline": "When offline", "screen": "Never"}
# The Settings row, while it runs.
STATUS_TEXT = {
    hotspot.STARTING: "Starting…", hotspot.READY: "On, waiting for a phone",
    hotspot.CONNECTING: "Joining a network…", hotspot.CHECKING: "Looking for saved networks",
    hotspot.CONNECTED: "Wi-Fi set", hotspot.STOPPING: "Turning off", hotspot.FAILED: "Failed",
    hotspot.UNAVAILABLE: "Not available",
}
CONTENT_TOP = 42
CONTENT_BOTTOM = 246


@lru_cache(maxsize=8)
def _modules(text: str):
    """Encoding takes a moment on a small board: once per text."""
    return qr.matrix(text)


def subtitle(os) -> str:
    """One line for the Settings > Wi-Fi row."""
    service = os.hotspot
    if service.running() or service.state in (hotspot.CONNECTED, hotspot.FAILED):
        return STATUS_TEXT.get(service.state, service.state)
    available = service.available()
    if available is not None and not available[0]:
        return "Not available on this device"
    return "Scan a code with a phone"


class HotspotScreen(Screen):
    title = "Hotspot"

    def __init__(self, os, auto: bool = False):
        super().__init__(os)
        self.auto = auto            # opened by mFruit OS because there was no network
        self.code = ""              # "join" or "page" once chosen; else it follows the phone

    def on_hotspot_change(self) -> None:
        self.redraw()

    # ------------------------------------------------------------ input
    def current_code(self) -> str:
        if self.code:
            return self.code
        service = self.os.hotspot
        return "page" if service.stations or service.page_seen else "join"

    def handle(self, action: str) -> bool:
        service = self.os.hotspot
        state = service.state
        if action in ("next", "previous"):
            if state == hotspot.READY:
                self.code = "join" if self.current_code() == "page" else "page"
                self.redraw()
            return True
        if action == "select":
            if state == hotspot.READY:
                self.os.push(HotspotOptionsScreen(self.os))
            elif state == hotspot.CONNECTED:
                self.os.pop()
            elif state == hotspot.UNAVAILABLE and service.wifi_lost:
                self._offer_restart()
            elif state in (hotspot.FAILED, hotspot.UNAVAILABLE):
                service.retry()
            return True
        return False

    def _offer_restart(self) -> None:
        """The chip stopped and took the Wi-Fi with it: a restart is the way back."""
        self.os.push(confirm(self.os, "Restart?",
                             "The Wi-Fi chip stopped working; a restart brings the Wi-Fi back. "
                             "Running apps are closed.", "Restart",
                             lambda: self.os.power_shutdown(reboot=True), danger=False))

    def footer_hints(self) -> list:
        """Only what a press does in this state."""
        service = self.os.hotspot
        state = service.state
        select = {hotspot.READY: "options", hotspot.CONNECTED: "done",
                  hotspot.FAILED: "try again",
                  hotspot.UNAVAILABLE: "restart" if service.wifi_lost else "check again"}.get(state)
        hints = []
        for gesture, label in self.os.hints(select=select or "select"):
            if label == "next":
                if state == hotspot.READY:
                    hints.append((gesture, "other code"))
            elif label == "select" and select is None:
                continue
            else:
                hints.append((gesture, label))
        return hints

    def footer(self, p: Painter) -> None:
        draw_footer(p, self.footer_hints())

    # ------------------------------------------------------------ drawing
    def draw(self, p: Painter) -> None:
        service = self.os.hotspot
        state = service.state
        if state == hotspot.READY:
            self._draw_code(p, service)
            return
        t = p.theme
        cx = SCREEN_W // 2
        headline, detail, icon, color = {
            hotspot.STARTING: ("Starting the hotspot", service.detail, "wifi", t.accent),
            hotspot.CONNECTING: (f"Joining {service.joining}…",
                                 "The hotspot is off meanwhile. If it does not work, it comes "
                                 "back with the reason.", "wifi", t.accent),
            hotspot.CHECKING: ("Looking for saved networks",
                               "No phone joined. The hotspot comes back if none answers.",
                               "search", t.accent),
            hotspot.CONNECTED: ("Connected", f"{service.connected_to}"
                                + (f"\n{service.connected_ip}" if service.connected_ip else ""),
                                "check", t.success),
            hotspot.STOPPING: ("Turning the hotspot off", "The Wi-Fi network comes back.",
                               "wifi", t.text_muted),
            hotspot.FAILED: ("Hotspot problem", service.detail, "warning", t.error),
            hotspot.UNAVAILABLE: ("No hotspot on this device", service.detail, "warning",
                                  t.warning),
        }.get(state, ("Hotspot off", service.detail or "Waiting", "wifi", t.text_muted))
        p.draw.ellipse((cx - 30, 52, cx + 30, 112), fill=t.surface_hi)
        p.icon(icon, cx - 17, 65, 34, color)
        y = 126
        for line in p.wrap(headline, 16, "bold", SCREEN_W - 32, max_lines=2):
            p.text(cx, y, line, 16, "bold", t.text, anchor="ma")
            y += 21
        y += 4
        for line in p.wrap(detail or "", 12, "regular", SCREEN_W - 36, max_lines=5):
            p.text(cx, y, line, 12, "regular", t.text_muted, anchor="ma")
            y += 16

    def _draw_code(self, p: Painter, service) -> None:
        t = p.theme
        cx = SCREEN_W // 2
        name, password = service.ssid, service.password
        page = self.current_code() == "page"
        text = service.url if page else qr.wifi_text(name, password)
        modules = _modules(text)
        top = CONTENT_TOP
        if service.error:
            for line in p.wrap(service.error, 12, "semibold", SCREEN_W - 32, max_lines=1):
                p.text(cx, top, line, 12, "semibold", t.error, anchor="ma")
            top += 18
        lines_h = 38
        count = len(modules) + 4
        scale = max(1, min(6, (CONTENT_BOTTOM - top - lines_h) // count))
        side = count * scale
        p.qr(modules, cx - side // 2, top, scale)
        y = top + side + 5
        if page:
            first = "2 · Open the setup page"
            second = service.url.replace("http://", "").rstrip("/")
        else:
            first = f"1 · Join {name}"
            second = f"Password {password}"
        p.text(cx, y, p.fit(first, 14, "bold", SCREEN_W - 28), 14, "bold", t.text, anchor="ma")
        p.text(cx, y + 18, p.fit(second, 12, "regular", SCREEN_W - 28), 12, "regular",
               t.text_muted, anchor="ma")


class HotspotOptionsScreen(ListScreen):
    """While the hotspot runs (this page keeps it running): scan again, a
    new password, and whether the setup opens by itself."""
    title = "Hotspot"

    def __init__(self, os):
        super().__init__(os)
        self.selected = 3           # Scan again: the first thing to do here

    def _scan_again(self) -> None:
        self.os.hotspot.rescan()
        self.os.pop()

    def _new_password(self) -> None:
        def renew():
            self.os.hotspot.renew_password()
            self.os.pop()
            self.os.toast("New password made")
        self.os.push(confirm(self.os, "New password?",
                             "Phones that joined the hotspot need the new code.", "New password",
                             renew, danger=False))

    def _mode(self) -> None:
        settings = self.os.settings
        self.os.push(ChoiceScreen(self.os, "Opens by itself", list(MODE_TEXT.items()),
                                  settings.get("hotspot.mode"),
                                  lambda value: settings.set("hotspot.mode", value)))

    def items(self) -> list:
        service = self.os.hotspot
        phones = service.stations
        return [
            Item("Name", kind="info", value=service.ssid),
            Item("Password", kind="info", value=service.password),
            Item("Phones", kind="info", value=str(phones) if phones else "None yet",
                 subtitle=service.url.replace("http://", "").rstrip("/") or None),
            Item("Scan again", self._scan_again, icon="refresh",
                 subtitle="A phone on it joins again by itself"),
            Item("New password", self._new_password, icon="lock"),
            Item("Opens by itself", self._mode, kind="nav",
                 value=MODE_TEXT.get(self.os.settings.get("hotspot.mode"), "")),
            back_item(),
        ]
