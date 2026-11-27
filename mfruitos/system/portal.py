"""The setup page a phone opens on the hotspot (docs/platform/ADR/0016-hotspot-wifi-setup.md).

A small HTTP server, bound to the hotspot's own address only, that lists the
networks scanned before the hotspot came up and takes the one the phone
chooses with its password. Everything is rendered on the server (no
scripts needed, nothing loaded from the internet), so it also works in the
small sign-in browsers phones open for a captive portal.

Requests for any other host name are answered with a redirect to the page:
with the system setup's DNS rule (every name points at the hotspot while it
runs) a phone's connectivity check then finds a "sign-in page" and opens it
by itself. Passwords are only handed to ``on_connect``, never logged.
"""

from __future__ import annotations

import html
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable
from urllib.parse import parse_qs, urlsplit

from mfruitos import OS_NAME

log = logging.getLogger("mfruitos.portal")

MAX_BODY = 4096
# The "Other network" choice: longer than the 32 bytes an SSID may have.
OTHER = "other-network-typed-in-the-name-field"


class PortalError(OSError):
    """No port could be bound."""


# ============================================================ checking a request
def check_choice(ssid: str, password: str, view: dict):
    """None when ``ssid``/``password`` can be tried, else what to tell the
    user. Open networks take no password; known secured ones need one
    unless the device has saved it."""
    if not ssid.strip():
        return "Choose a network, or type its name"
    if len(ssid.encode("utf-8")) > 32:
        return "A Wi-Fi name has at most 32 bytes"
    if any(ord(c) < 32 for c in ssid):
        return "That Wi-Fi name has characters a network cannot have"
    known = next((n for n in view.get("networks", ()) if n.get("ssid") == ssid), None)
    if password:
        hex_key = len(password) == 64 and all(c in "0123456789abcdefABCDEF" for c in password)
        if not hex_key and not (8 <= len(password) <= 63):
            return "A Wi-Fi password has 8 to 63 characters"
        if not password.isascii() or not password.isprintable():
            return "Type the password with plain letters, digits and symbols"
    elif known is not None and known.get("secure") and not known.get("saved"):
        return f"{ssid} needs its password"
    return None


# ============================================================ the pages
STYLE = """
:root{--bg:#f2f4f7;--card:#fff;--text:#111418;--muted:#5e6773;--line:#dadfe6;--accent:#0a6cff;
--error:#d62828;--ok:#1a9e50}
@media (prefers-color-scheme:dark){:root{--bg:#0a0c10;--card:#181b21;--text:#f4f6fa;
--muted:#969eaa;--line:#2a2f38;--accent:#2e8cff;--error:#ff4d4f;--ok:#34c76e}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);
font:16px/1.4 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
main{max-width:28rem;margin:0 auto;padding:20px 16px 40px}
h1{font-size:1.5rem;margin:.2em 0}p{margin:.4em 0}.muted{color:var(--muted);font-size:.9rem}
.card{background:var(--card);border-radius:14px;overflow:hidden;margin:14px 0}
.row{display:flex;align-items:center;gap:12px;padding:13px 14px;border-top:1px solid var(--line);
cursor:pointer}.row:first-child{border-top:0}.row input[type=radio]{width:20px;height:20px;
accent-color:var(--accent);margin:0}.name{flex:1;word-break:break-word}
.tag{font-size:.75rem;color:var(--muted)}
.bars{display:inline-flex;gap:2px;align-items:flex-end;height:14px}
.bars i{display:block;width:4px;background:var(--line);border-radius:1px}
.bars i.on{background:var(--text)}
label.field{display:block;padding:12px 14px;border-top:1px solid var(--line)}
label.field:first-child{border-top:0}
label.field span{display:block;font-size:.8rem;color:var(--muted);margin-bottom:4px}
input[type=text],input[type=password]{width:100%;font:inherit;padding:10px 12px;
border:1px solid var(--line);border-radius:10px;background:var(--bg);color:var(--text)}
button{width:100%;font:inherit;font-weight:600;padding:14px;border:0;border-radius:12px;
background:var(--accent);color:#fff;margin-top:6px}
.banner{border-radius:12px;padding:12px 14px;margin:14px 0;background:var(--card);
border-left:4px solid var(--error)}.banner.ok{border-left-color:var(--ok)}
.show{display:flex;gap:8px;align-items:center;font-size:.9rem;color:var(--muted);margin-top:8px}
"""


def _bars(signal: int) -> str:
    lit = 4 if signal >= 75 else 3 if signal >= 50 else 2 if signal >= 25 else 1
    return '<span class="bars" aria-label="signal %d%%">%s</span>' % (signal, "".join(
        '<i class="%s" style="height:%dpx"></i>' % ("on" if i < lit else "", 5 + i * 3)
        for i in range(4)))


def _document(title: str, body: str) -> bytes:
    return ("<!doctype html><html lang=en><head><meta charset=utf-8>"
            "<meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>{html.escape(title)}</title><style>{STYLE}</style></head>"
            f"<body><main>{body}</main></body></html>").encode("utf-8")


def render_page(view: dict, error: str = "", chosen: str = "", other: str = "") -> bytes:
    """The network list and the password field."""
    device = html.escape(view.get("ssid") or OS_NAME)
    networks = view.get("networks") or []
    parts = [f"<h1>Wi-Fi for {html.escape(OS_NAME)}</h1>",
             f"<p class=muted>Choose the network <b>{device}</b> should join.</p>"]
    message = error or view.get("error") or ""
    if message:
        parts.append(f'<div class=banner role=alert>{html.escape(message)}</div>')
    parts.append('<form method=post action="/connect"><div class=card>')
    for network in networks:
        ssid = network.get("ssid", "")
        tags = []
        if network.get("saved"):
            tags.append("Saved")
        tags.append("Secured" if network.get("secure") else "Open")
        checked = " checked" if ssid == chosen else ""
        parts.append(
            f'<label class=row><input type=radio name=network value="{html.escape(ssid)}"'
            f'{checked}><span class=name>{html.escape(ssid)}<br>'
            f'<span class=tag>{" · ".join(tags)}</span></span>'
            f'{_bars(int(network.get("signal") or 0))}</label>')
    other_checked = " checked" if chosen == OTHER or not networks else ""
    parts.append(
        f'<label class=row><input type=radio name=network value="{html.escape(OTHER)}"'
        f'{other_checked}><span class=name>Other network…<br>'
        '<span class=tag>Hidden, or not in this list</span></span></label></div>')
    parts.append(
        '<div class=card><label class=field><span>Network name (for Other network)</span>'
        f'<input type=text name=other value="{html.escape(other)}" autocomplete=off '
        'autocapitalize=off spellcheck=false maxlength=32></label>'
        '<label class=field><span>Password</span>'
        '<input type=password name=password id=pw autocomplete=off autocapitalize=off '
        'spellcheck=false maxlength=64>'
        '<span class=show><input type=checkbox id=showpw '
        "onclick=\"document.getElementById('pw').type=this.checked?'text':'password'\">"
        'Show password</span></label></div>')
    parts.append('<button type=submit>Connect</button></form>')
    if not networks:
        parts.append("<p class=muted>No networks were found before the hotspot started. "
                     "Choose <i>Scan again</i> on the device, or type the network's name.</p>")
    else:
        parts.append("<p class=muted>A saved network needs no password. Not in the list? "
                     "Choose <i>Scan again</i> on the device.</p>")
    return _document(f"{OS_NAME} Wi-Fi", "".join(parts))


def render_joining(ssid: str, hotspot: str) -> bytes:
    body = (f"<h1>Joining {html.escape(ssid)}…</h1>"
            f"<div class='banner ok'>The hotspot <b>{html.escape(hotspot)}</b> closes now and "
            "your phone leaves it. The device's screen shows how it went.</div>"
            "<p>If it did not work, the hotspot comes back within a minute: join it again "
            "and this page says why.</p>")
    return _document("Joining…", body)


# ============================================================ the server
class _Handler(BaseHTTPRequestHandler):
    server_version = "mFruitOS"
    sys_version = ""
    protocol_version = "HTTP/1.0"
    timeout = 15

    def log_message(self, fmt, *args):        # never the default stderr line
        log.debug("%s %s", self.address_string(), fmt % args)

    @property
    def portal(self) -> "Portal":
        return self.server.portal

    def _ours(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        if host.startswith("["):
            return False
        return host.rsplit(":", 1)[0] in ("", self.portal.address)

    def _send(self, code: int, body: bytes, kind: str = "text/html; charset=utf-8",
              headers: dict = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _redirect(self) -> None:
        url = self.portal.url
        body = f'<a href="{html.escape(url)}">{html.escape(url)}</a>'.encode()
        self._send(302, body, headers={"Location": url})

    def do_GET(self):
        path = urlsplit(self.path).path
        ours = self._ours() and path in ("/", "/index.html")
        self.portal.on_request(ours)
        if not ours:
            self._redirect()       # connectivity checks: "a sign-in page is here"
            return
        self._send(200, render_page(self.portal.view()))

    do_HEAD = do_GET

    def do_POST(self):
        if not self._ours() or urlsplit(self.path).path != "/connect":
            self._redirect()
            return
        self.portal.on_request(True)
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_BODY:
            self._send(413, b"Too large")
            return
        fields = parse_qs(self.rfile.read(length).decode("utf-8", "replace"),
                          keep_blank_values=True)
        choice = fields.get("network", [""])[0]
        other = fields.get("other", [""])[0].strip()
        password = fields.get("password", [""])[0]
        view = self.portal.view()
        names = {n.get("ssid"): n for n in view.get("networks", ())}
        if choice == OTHER or (not choice and other):
            ssid = other
        else:
            ssid = choice
        known = names.get(ssid)
        if known is not None and not known.get("secure"):
            password = ""                  # an open network takes none
        problem = check_choice(ssid, password, view)
        if problem:
            self._send(200, render_page(view, problem, choice if choice else OTHER, other))
            return
        self._send(200, render_joining(ssid, view.get("ssid") or OS_NAME))
        self.wfile.flush()                # the answer is out before the hotspot goes down
        self.portal.on_connect(ssid, password, known is None)


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class Portal:
    """Serves the page on ``address`` at the first of ``ports`` that can be
    bound (80 needs CAP_NET_BIND_SERVICE; 0 picks a free port, for tests).
    ``view()`` returns what to show; ``on_connect(ssid, password, hidden)``
    and ``on_request(page)`` are called on the server's threads."""

    def __init__(self, address: str, ports, view: Callable[[], dict],
                 on_connect: Callable[[str, str, bool], None],
                 on_request: Callable[[bool], None] = lambda page: None):
        self.address = address
        self.view = view
        self.on_connect = on_connect
        self.on_request = on_request
        self._server = None
        problems = []
        for port in ports:
            try:
                self._server = _Server((address, port), _Handler)
                break
            except OSError as exc:
                problems.append(f"{port}: {exc.strerror or exc}")
        if self._server is None:
            raise PortalError("setup page: no port could be opened (" + "; ".join(problems) + ")")
        if problems:
            log.info("Setup page not on %s", "; ".join(problems))
        self._server.portal = self
        self.port = self._server.server_address[1]
        self.url = f"http://{address}/" if self.port == 80 else f"http://{address}:{self.port}/"
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        kwargs={"poll_interval": 0.5}, name="setup-page",
                                        daemon=True)
        self._thread.start()

    def stop(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            server.shutdown()
            server.server_close()
            self._thread.join(timeout=2)
