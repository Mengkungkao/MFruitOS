"""Wi-Fi setup from a hotspot: the device becomes a Wi-Fi network for a phone.

While Settings > Wi-Fi > Hotspot Setup is open (and, when the device has
been offline for a while, mFruit OS opens it by itself), the Wi-Fi chip
stops being a client and becomes an access point ``mFruit-XXXX`` with a
random WPA2 password (docs/platform/ADR/0016-hotspot-wifi-setup.md):

1. the networks around are scanned first (a chip in access point mode
   cannot scan, and NetworkManager refuses to);
2. the hotspot comes up through NetworkManager (``ipv4.method shared``: its
   DHCP and DNS); the LCD shows a code that joins it and one that opens the
   setup page (``system/portal.py``), served on the hotspot's address only;
3. the phone picks a network and sends its password; the hotspot goes down
   and the chip joins that network. A failure brings the hotspot back with
   the reason shown on the screen and on the page; nothing already saved
   on the device is changed (a typed password goes into a new profile,
   deleted again when it does not work);
4. while no phone has joined, the saved networks are tried every few
   minutes, so a router that was off does not leave the device stranded in
   hotspot mode; leaving the screen brings the previous connection back.

All NetworkManager work runs on one worker thread; state changes reach the
UI loop through ``post``. Everything runs as the user, through the polkit
grant ``scripts/install.sh`` writes (``wifi.share.*`` among others).

    python3 -m mfruitos.system.hotspot probe     can this device make a hotspot?
    python3 -m mfruitos.system.hotspot scan      the networks NetworkManager sees
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import queue
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

from mfruitos.system.settings import atomic_write_json

log = logging.getLogger("mfruitos.hotspot")

PROFILE_NAME = "mfruit-hotspot"     # the only NetworkManager profile this module makes for itself
AP_ADDRESS = "10.42.0.1"            # NetworkManager's shared-mode default, fixed here
AP_PREFIX = 24
PORTS = (80, 8080)                  # 80 when the launcher may bind it (captive portal)
NAME_PREFIX = "mFruit-"
PASSWORD_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"   # no 0/o, 1/l/i
PASSWORD_LENGTH = 10
MODES = ("screen", "offline")
OFFLINE_GRACE_SEC = 120.0           # offline this long on the Home screen: open the screen
RECHECK_SEC = 300.0                 # no phone this long: try the saved networks
STATION_POLL_SEC = 3.0              # while the hotspot is up: has a phone joined?
JOIN_WAIT_SEC = 45
AP_WAIT_SEC = 30
SCAN_TIMEOUT_SEC = 30
SAVED_TRIES = 2
STOP_WAIT_SEC = 8.0
STALL_FILE = "hotspot.json"         # in the state directory: chips that stopped sending
STALL_REASON = ("This Wi-Fi chip stops sending as a hotspot, so phones cannot join it. "
                "Use Choose a network or Phone Setup.")
WIFI_LOST = "The Wi-Fi did not come back: restart the device."

# States, as the screen shows them.
OFF, UNAVAILABLE, STARTING, READY, CONNECTING, CHECKING, CONNECTED, STOPPING, FAILED = (
    "off", "unavailable", "starting", "ready", "connecting", "checking", "connected", "stopping",
    "failed")


class HotspotError(Exception):
    """A step failed; the message is short enough for the screen."""


# ============================================================ nmcli output
@dataclass
class Network:
    ssid: str
    signal: int
    security: str
    saved: bool = False

    @property
    def secure(self) -> bool:
        return self.security.strip().lower() not in ("", "--", "none", "open")

    @property
    def key_mgmt(self) -> str:
        """What a new profile for it uses: WPA3-only networks need SAE."""
        words = self.security.upper().split()
        if any(w.startswith("WPA3") for w in words) and not any(
                w.startswith(("WPA1", "WPA2")) for w in words):
            return "sae"
        return "wpa-psk"


@dataclass
class Profile:
    """A NetworkManager Wi-Fi client profile (its password is never read)."""
    uuid: str
    name: str
    ssid: str
    last_used: int = 0


def split_fields(line: str) -> list:
    """nmcli -t separates fields with ':' and escapes ':' and '\\' with '\\'."""
    fields, current, escaped = [], "", False
    for char in line:
        if escaped:
            current += char
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ":":
            fields.append(current)
            current = ""
        else:
            current += char
    fields.append(current)
    return fields


def parse_networks(output: str) -> list:
    """``nmcli -t -f SSID,SIGNAL,SECURITY device wifi list``: one entry per
    SSID (its strongest radio), strongest first; hidden networks left out."""
    strongest: dict = {}
    for line in output.splitlines():
        fields = split_fields(line)
        if len(fields) < 3 or not fields[0]:
            continue
        ssid, signal, security = fields[0], fields[1], fields[2]
        try:
            strength = max(0, min(100, int(signal)))
        except ValueError:
            strength = 0
        known = strongest.get(ssid)
        if known is None or strength > known.signal:
            strongest[ssid] = Network(ssid, strength, security)
    return sorted(strongest.values(), key=lambda n: (-n.signal, n.ssid.lower()))


def wifi_device(output: str) -> tuple:
    """(device, state) of the first Wi-Fi interface in ``nmcli -t -f
    DEVICE,TYPE,STATE device``; ("", "") when there is none."""
    for line in output.splitlines():
        fields = split_fields(line)
        if len(fields) >= 3 and fields[1] == "wifi":
            return fields[0], fields[2]
    return "", ""


def ap_supported(output: str) -> bool:
    """From ``nmcli -t -f WIFI-PROPERTIES.AP device show DEV``. A
    NetworkManager too old to report it is given the benefit of the doubt."""
    for line in output.splitlines():
        name, _, value = line.partition(":")
        if name.strip() == "WIFI-PROPERTIES.AP":
            return value.strip().lower() == "yes"
    return True


def active_wifi(output: str, device: str):
    """The client profile active on ``device`` in ``nmcli -t -f
    NAME,UUID,TYPE,DEVICE connection show --active``, or None."""
    for line in output.splitlines():
        fields = split_fields(line)
        if len(fields) >= 4 and fields[2] == "802-11-wireless" and fields[3] == device:
            return Profile(fields[1], fields[0], "")
    return None


PROFILE_FIELDS = ("connection.id,connection.uuid,connection.timestamp,"
                  "802-11-wireless.ssid,802-11-wireless.mode")


def wifi_uuids(output: str) -> list:
    """Wi-Fi profiles in ``nmcli -t -f UUID,TYPE connection show``."""
    uuids = []
    for line in output.splitlines():
        fields = split_fields(line)
        if len(fields) >= 2 and fields[1] == "802-11-wireless":
            uuids.append(fields[0])
    return uuids


def parse_profiles(output: str) -> list:
    """``nmcli -t -f PROFILE_FIELDS connection show UUID...``: blank-line
    separated blocks of ``field:value`` (not escaped). Client profiles only
    (access point and ad-hoc ones are left out), the one used last first."""
    profiles = []
    for block in output.split("\n\n"):
        values = {}
        for line in block.splitlines():
            name, _, value = line.partition(":")
            values[name] = value
        ssid, uuid = values.get("802-11-wireless.ssid", ""), values.get("connection.uuid", "")
        mode = values.get("802-11-wireless.mode", "") or "infrastructure"
        if not ssid or not uuid or mode != "infrastructure":
            continue
        try:
            last_used = int(values.get("connection.timestamp") or 0)
        except ValueError:
            last_used = 0
        profiles.append(Profile(uuid, values.get("connection.id", ""), ssid, last_used))
    return sorted(profiles, key=lambda p: -p.last_used)


def ipv4_address(output: str) -> str:
    """The first address in ``nmcli -t -f IP4.ADDRESS device show DEV``."""
    for line in output.splitlines():
        name, _, value = line.partition(":")
        if name.startswith("IP4.ADDRESS"):
            address = value.split("/", 1)[0].strip()
            if address:
                return address
    return ""


def added_uuid(output: str) -> str:
    """From "Connection 'x' (UUID) successfully added."."""
    match = re.search(r"\(([0-9a-fA-F-]{36})\)", output)
    return match.group(1) if match else ""


AUTH_FAILURES = ("secrets were required", "802.1x supplicant", "802-11-wireless-security.psk",
                 "no secrets", "invalid passphrase", "wrong password")


def nmcli_reason(message: str) -> str:
    """The reason in an nmcli error: its ``Error:`` line, without the
    ``Hint: use 'journalctl …'`` line nmcli prints after a failed activation."""
    lines = [line.strip() for line in message.splitlines()]
    lines = [line for line in lines if line and not line.startswith("Hint:")]
    for line in lines:
        if line.startswith("Error:"):
            reason = line[len("Error:"):].strip()
            prefix = "Connection activation failed:"
            return reason[len(prefix):].strip() if reason.startswith(prefix) else reason
    return lines[0] if lines else ""


def describe_failure(ssid: str, message: str) -> str:
    """What the screen and the page say when joining ``ssid`` failed."""
    lowered = message.lower()
    if any(phrase in lowered for phrase in AUTH_FAILURES):
        return f"Wrong password for {ssid}"
    if "no network with ssid" in lowered or "not found" in lowered:
        return f"{ssid} was not found"
    if "not authorized" in lowered or "insufficient privileges" in lowered:
        return "Not allowed: apply the system setup (Settings > General > Software Update)"
    if "timeout" in lowered or "timed out" in lowered:
        return f"{ssid} did not answer in time"
    reason = nmcli_reason(message)
    return f"Could not join {ssid}: {reason[:60]}" if reason else f"Could not join {ssid}"


def describe_ap_failure(message: str) -> str:
    lowered = message.lower()
    if "not authorized" in lowered or "insufficient privileges" in lowered:
        return "Not allowed: apply the system setup (Settings > General > Software Update)"
    if "shared connection service" in lowered or "dnsmasq" in lowered:
        return "NetworkManager could not share the network: dnsmasq-base missing?"
    reason = nmcli_reason(message)
    return f"Hotspot did not start: {reason[:60]}" if reason else "Hotspot did not start"


def count_stations(device: str, path: str = "/proc/net/arp") -> int:
    """Phones the kernel has talked to on ``device`` (complete ARP entries).
    A joined phone asks the hotspot for an address and its connectivity
    checks within seconds; an entry outlives a phone that left by a few
    minutes, which only delays the next look for saved networks."""
    try:
        with open(path, encoding="ascii", errors="replace") as fp:
            lines = fp.read().splitlines()[1:]
    except OSError:
        return 0
    count = 0
    for line in lines:
        parts = line.split()
        if len(parts) < 6 or parts[5] != device:
            continue
        try:
            complete = int(parts[2], 16) & 0x2
        except ValueError:
            continue
        if complete and parts[3] != "00:00:00:00:00:00":
            count += 1
    return count


def tx_timeouts(device: str, sys_net: str = "/sys/class/net") -> Optional[int]:
    """How often the kernel's watchdog found ``device``'s transmit queues
    stuck (``queues/tx-*/tx_timeout``, readable without root); None when
    the kernel does not say. A chip whose driver stops sending as an access
    point keeps announcing the network, but no phone can join it."""
    base = os.path.join(sys_net, device, "queues")
    try:
        names = os.listdir(base) if device else []
    except OSError:
        return None
    total, seen = 0, False
    for name in names:
        if not name.startswith("tx-"):
            continue
        try:
            with open(os.path.join(base, name, "tx_timeout"), encoding="ascii") as fp:
                total += int(fp.read().strip() or "0")
            seen = True
        except (OSError, ValueError):
            continue
    return total if seen else None


def chip_identity(device: str, sys_net: str = "/sys/class/net") -> str:
    """``<driver> <kernel release>``: what a stalled-chip record is about, so
    a new driver or kernel is given another chance."""
    try:
        driver = os.path.basename(os.readlink(os.path.join(sys_net, device, "device", "driver")))
    except OSError:
        driver = "unknown-driver"
    return f"{driver} {os.uname().release}"


def stalled_before(state_dir: str, device: str = "", chip: Callable = chip_identity) -> bool:
    """The chip of ``device`` (any device when empty), with the same driver
    and kernel, stopped sending as a hotspot here before
    (``<state>/hotspot.json``; deleting the file allows another try)."""
    try:
        with open(os.path.join(state_dir, STALL_FILE), encoding="utf-8") as fp:
            record = json.load(fp).get("stalled") or {}
    except (OSError, ValueError, AttributeError):
        return False
    recorded = record.get("device") if isinstance(record, dict) else None
    if not isinstance(recorded, str) or not recorded or (device and recorded != device):
        return False
    return record.get("chip") == chip(recorded)


# ============================================================ running nmcli
def run_command(argv: list, timeout: float) -> subprocess.CompletedProcess:
    """subprocess.run in the C locale (messages are matched in English); a
    missing program or a timeout comes back as a failed result."""
    env = dict(os.environ, LC_ALL="C", LANG="C")
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env,
                              stdin=subprocess.DEVNULL, errors="replace")
    except FileNotFoundError:
        return subprocess.CompletedProcess(argv, 127, "", f"{argv[0]}: not installed")
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(argv, 124, "", f"{argv[0]} timed out")


_SECRET_ARGS = ("password", "wifi-sec.psk", "802-11-wireless-security.psk")


def redacted(argv) -> str:
    """The command for a log line, without the passwords in it."""
    out, hide = [], False
    for arg in argv:
        out.append("[hidden]" if hide else str(arg))
        hide = str(arg) in _SECRET_ARGS
    return " ".join(out)


class NetworkManager:
    """The nmcli calls the hotspot needs. ``runner(argv, timeout)`` returns a
    CompletedProcess (tests pass a fake); passwords never reach a log."""

    def __init__(self, runner: Callable = run_command):
        self.runner = runner

    def run(self, *args, timeout: float = 15.0) -> subprocess.CompletedProcess:
        argv = ["nmcli", *[str(a) for a in args]]
        result = self.runner(argv, timeout)
        if result.returncode != 0:
            log.debug("%s -> %s %s", redacted(argv), result.returncode,
                      (result.stderr or result.stdout or "").strip()[:200])
        return result

    @staticmethod
    def message(result) -> str:
        return ((result.stderr or "") + " " + (result.stdout or "")).strip()

    # ---------------------------------------------------------- queries
    def probe(self) -> tuple:
        """(ok, reason, device): can this device make a hotspot?"""
        result = self.run("-t", "-f", "DEVICE,TYPE,STATE", "device")
        if result.returncode == 127:
            return False, "NetworkManager (nmcli) is not installed", ""
        if result.returncode != 0:
            return False, "NetworkManager is not running", ""
        device, state = wifi_device(result.stdout)
        if not device:
            return False, "This device has no Wi-Fi", ""
        if state == "unmanaged":
            return False, f"NetworkManager does not manage {device}", device
        if state == "unavailable":
            radio = self.run("radio", "wifi").stdout.strip().lower()
            return False, ("Wi-Fi is turned off" if radio == "disabled"
                           else f"{device} is not available"), device
        if not ap_supported(self.run("-t", "-f", "WIFI-PROPERTIES.AP", "device", "show",
                                     device).stdout):
            return False, "This Wi-Fi chip cannot be a hotspot", device
        return True, "", device

    def active(self, device: str):
        return active_wifi(self.run("-t", "-f", "NAME,UUID,TYPE,DEVICE", "connection", "show",
                                    "--active").stdout, device)

    def scan(self, device: str, fresh: bool = True) -> list:
        """``fresh``: a new scan when NetworkManager allows one (it refuses a
        second sweep within seconds), else its cache. Not ``fresh``: only
        the networks NetworkManager already knows; the chip is not asked."""
        fields = ("-t", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list", "ifname", device)
        if fresh:
            result = self.run(*fields, "--rescan", "yes", timeout=SCAN_TIMEOUT_SEC)
            if result.returncode == 0:
                return parse_networks(result.stdout)
        result = self.run(*fields, "--rescan", "no", timeout=10)
        return parse_networks(result.stdout) if result.returncode == 0 else []

    def uuids(self) -> list:
        return wifi_uuids(self.run("-t", "-f", "UUID,TYPE", "connection", "show").stdout)

    def profiles(self, uuids: Optional[list] = None) -> list:
        """Saved Wi-Fi client profiles, the one used last first."""
        uuids = self.uuids() if uuids is None else uuids
        if not uuids:
            return []
        return parse_profiles(self.run("-t", "-f", PROFILE_FIELDS, "connection", "show",
                                       *uuids).stdout)

    def address(self, device: str) -> str:
        return ipv4_address(self.run("-t", "-f", "IP4.ADDRESS", "device", "show", device).stdout)

    # ---------------------------------------------------------- the hotspot
    def remove_ours(self) -> int:
        """Delete every profile named PROFILE_NAME (left by a launcher that
        stopped while the hotspot ran); returns how many."""
        result = self.run("-t", "-f", "NAME,UUID", "connection", "show")
        removed = 0
        for line in result.stdout.splitlines() if result.returncode == 0 else ():
            fields = split_fields(line)
            if len(fields) >= 2 and fields[0] == PROFILE_NAME:
                self.stop_ap(fields[1])
                removed += 1
        return removed

    def start_ap(self, device: str, ssid: str, password: str) -> str:
        """Make and activate the hotspot profile; returns its UUID. On a
        failure nothing is left behind and HotspotError says why."""
        result = self.run(
            "connection", "add", "type", "wifi", "ifname", device, "con-name", PROFILE_NAME,
            "autoconnect", "no", "ssid", ssid,
            "802-11-wireless.mode", "ap", "802-11-wireless.band", "bg",
            "ipv4.method", "shared", "ipv4.addresses", f"{AP_ADDRESS}/{AP_PREFIX}",
            "ipv6.method", "ignore",
            "wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", password, "wifi-sec.proto", "rsn",
            "wifi-sec.pairwise", "ccmp", "wifi-sec.group", "ccmp",
            # Protected management frames stop some chips' access point mode
            # (Raspberry Pi brcmfmac); phones join without them.
            "wifi-sec.pmf", "disable")
        uuid = added_uuid(result.stdout)
        if result.returncode != 0 or not uuid:
            log.warning("Hotspot: nmcli could not add the profile: %s", self.message(result)[:300])
            raise HotspotError(describe_ap_failure(self.message(result)))
        up = self.run("-w", AP_WAIT_SEC, "connection", "up", "uuid", uuid, timeout=AP_WAIT_SEC + 15)
        if up.returncode != 0:
            log.warning("Hotspot: nmcli could not start it: %s", self.message(up)[:300])
            self.stop_ap(uuid)
            raise HotspotError(describe_ap_failure(self.message(up)))
        return uuid

    def stop_ap(self, uuid: str) -> None:
        if uuid:
            self.run("connection", "down", "uuid", uuid, timeout=20)
            self.run("connection", "delete", "uuid", uuid, timeout=20)

    # ---------------------------------------------------------- joining
    def up(self, uuid: str, device: str, wait: int = JOIN_WAIT_SEC) -> tuple:
        """Activate a saved profile; (ok, message). ``wait`` 0 only asks
        NetworkManager to start (it carries on by itself)."""
        ifname = ("ifname", device) if device else ()
        result = self.run("-w", wait, "connection", "up", "uuid", uuid, *ifname,
                          timeout=wait + 15)
        return result.returncode == 0, self.message(result)

    def join(self, device: str, network: Network, password: str, hidden: bool) -> tuple:
        """Join ``network``; (ok, message).

        A saved network and no password: its own profile comes up. With a
        password (or a network not saved): a new profile is made for it and
        deleted again when joining fails. Profiles already on the device
        are never changed.
        """
        saved = [p for p in self.profiles() if p.ssid == network.ssid]
        if saved and not password:
            return self.up(saved[0].uuid, device)
        args = ["connection", "add", "type", "wifi", "ifname", device, "con-name", network.ssid,
                "ssid", network.ssid]
        if hidden:
            args += ["802-11-wireless.hidden", "yes"]
        if password:
            args += ["wifi-sec.key-mgmt", network.key_mgmt, "wifi-sec.psk", password]
        result = self.run(*args)
        uuid = added_uuid(result.stdout)
        if result.returncode != 0 or not uuid:
            return False, self.message(result)
        ok, message = self.up(uuid, device)
        if not ok:
            self.run("connection", "delete", "uuid", uuid, timeout=20)
        return ok, message


# ============================================================ credentials
def valid_password(value) -> bool:
    return isinstance(value, str) and value.isascii() and value.isprintable() \
        and 8 <= len(value) <= 63


def new_password() -> str:
    return "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(PASSWORD_LENGTH))


def default_name(sys_net: str = "/sys/class/net") -> str:
    """mFruit-XXXX: the end of the Wi-Fi chip's MAC address (the same name
    on every start), else of the host name."""
    try:
        names = sorted(os.listdir(sys_net))
    except OSError:
        names = []
    for name in names:
        base = os.path.join(sys_net, name)
        if os.path.isdir(os.path.join(base, "wireless")) or os.path.exists(
                os.path.join(base, "phy80211")):
            try:
                with open(os.path.join(base, "address"), encoding="ascii") as fp:
                    mac = fp.read().strip().replace(":", "")
            except OSError:
                continue
            if len(mac) >= 4 and mac[-4:] != "0000":
                return NAME_PREFIX + mac[-4:].upper()
    digest = hashlib.sha256(socket.gethostname().encode()).hexdigest()
    return NAME_PREFIX + digest[:4].upper()


def page_url(address: str, port: int) -> str:
    return f"http://{address}/" if port == 80 else f"http://{address}:{port}/"


# ============================================================ the service
class HotspotService:
    """Starts and stops the hotspot for whoever wants it.

    Calls arrive on the UI loop thread. ``want``/``unwant`` (the screen, a
    remote ``mfruitctl hotspot start``) and ``pause``/``resume`` (an app owns
    the screen) decide whether it runs; NetworkManager work runs on one
    worker thread, in order; results come back through ``post`` and are
    dropped when a newer decision has replaced them (``_generation``).
    ``on_change`` is called on the loop thread.
    """

    def __init__(self, paths, settings, post: Callable, call_later: Callable, nm=None,
                 portal_factory=None, stations: Callable = count_stations,
                 clock: Callable = time.monotonic, tx_stalls: Callable = tx_timeouts,
                 chip: Callable = chip_identity):
        self.paths = paths
        self.settings = settings
        self.post = post
        self.call_later = call_later
        self.nm = nm or NetworkManager()
        self.portal_factory = portal_factory or _default_portal
        self.stations_reader = stations
        self.clock = clock
        self.tx_stalls = tx_stalls
        self.chip = chip
        self.on_change: Callable[[], None] = lambda: None
        self.state = OFF
        self.detail = ""
        self.wanted: set = set()
        self.paused: set = set()
        self.capability: Optional[tuple] = None    # (ok, reason) of the last probe
        # What the screen and the page show.
        self.ssid = ""                 # the hotspot's name
        self.password = ""             # and password, while it is up (screens never write settings)
        self.url = ""                  # the setup page
        self.networks: list = []       # scanned before the hotspot came up
        self.error = ""                # why the last attempt to join failed
        self.joining = ""              # the network being joined
        self.connected_to = ""
        self.connected_ip = ""
        self.stations = 0              # phones on the hotspot
        self.page_seen = False         # the setup page was opened
        self.wifi_lost = False         # after a stall the previous network did not come back
        self._running = False
        self._finished = False         # joined a network: stays off until left
        self._failed = False
        self._generation = 0
        self._device = ""
        self._saved_count = 0
        self._last_activity = 0.0
        self._poll_timer = None
        self._recheck_timer = None
        self._tx_base: Optional[int] = None    # transmit timeouts before the hotspot came up
        self._view: dict = {"networks": [], "error": "", "ssid": "", "state": OFF}
        self._jobs: queue.Queue = queue.Queue()
        self._worker: Optional[threading.Thread] = None
        # Owned by the worker thread.
        self._w_profile = ""
        self._w_previous = None        # the client profile to bring back on leaving
        self._w_portal = None
        # A chip that stopped sending here before is not offered again (nor
        # opened by itself) until its driver or the kernel changes.
        if self.stalled_before():
            self.capability = (False, STALL_REASON)

    # ------------------------------------------------------------ queries
    def available(self):
        """(ok, reason) once probed, None before."""
        return self.capability

    # ------------------------------------------------------------ chips that stop sending
    def _stall_path(self) -> str:
        return os.path.join(self.paths.state_dir, STALL_FILE)

    def stalled_before(self, device: str = "") -> bool:
        return stalled_before(self.paths.state_dir, device, self.chip)

    def _record_stall(self, device: str, count: int) -> None:
        """Worker thread: remember the chip (a small atomic write)."""
        record = {"stalled": {"device": device, "chip": self.chip(device),
                              "transmit_timeouts": count,
                              "date": time.strftime("%Y-%m-%dT%H:%M:%S%z")}}
        try:
            atomic_write_json(self._stall_path(), record)
        except OSError as exc:
            log.warning("Hotspot: could not record the stalled chip: %s", exc)

    def credentials(self) -> tuple:
        name = self.settings.get("hotspot.name") or default_name()
        password = self.settings.get("hotspot.password")
        if not valid_password(password):
            password = new_password()
            self.settings.set("hotspot.password", password)
        return name, password

    def renew_password(self) -> str:
        password = new_password()
        self.settings.set("hotspot.password", password)
        if self._running and self.state == READY:
            self._restart_ap()
        return password

    def running(self) -> bool:
        return self._running

    def view(self) -> dict:
        """What the setup page shows: read from the page's own threads."""
        return self._view

    # ------------------------------------------------------------ wanting
    def want(self, reason: str) -> None:
        if reason not in self.wanted:
            self.wanted.add(reason)
            if self.capability is not None and not self.capability[0]:
                self.capability = None       # look again: Wi-Fi may be on now
        self._reconcile()

    def unwant(self, reason: str) -> None:
        self.wanted.discard(reason)
        if not self.wanted:
            self._finished = self._failed = self.wifi_lost = False
            self.error = ""
        self._reconcile()

    def pause(self, reason: str) -> None:
        if reason not in self.paused:
            self.paused.add(reason)
            self._reconcile()

    def resume(self, reason: str) -> None:
        if reason in self.paused:
            self.paused.discard(reason)
            self._reconcile()

    def retry(self) -> None:
        """After a failure: try again (the screen's select)."""
        self._failed = False
        self.capability = None
        self._reconcile()

    def should_run(self) -> bool:
        return (bool(self.wanted) and not self.paused and not self._finished
                and not self._failed and (self.capability is None or self.capability[0]))

    def _reconcile(self) -> None:
        if self.should_run() and not self._running:
            self._running = True
            self.error = ""
            self.page_seen = False
            self._set(STARTING, "Looking for networks")
            generation = self._next_generation()
            credentials = self.credentials()
            self._submit(lambda: self._start_job(generation, credentials))
        elif not self.should_run() and self._running:
            self._running = False
            self._cancel_timers()
            self._next_generation()
            self._set(STOPPING, "Bringing the Wi-Fi back")
            self._submit(lambda: self._stop_job(restore=True))
        elif not self._running and self.state != STOPPING:
            self._set(*self._idle_state())

    def _idle_state(self) -> tuple:
        if self.capability is not None and not self.capability[0]:
            return UNAVAILABLE, self.capability[1] + (f" {WIFI_LOST}" if self.wifi_lost else "")
        if self._failed:
            return FAILED, self.detail
        if self._finished:
            return CONNECTED, self.detail
        if self.wanted and self.paused:
            return OFF, "Paused while an app is open"
        return OFF, ""

    def _next_generation(self) -> int:
        self._generation += 1
        return self._generation

    def _current(self, generation: int) -> bool:
        return generation == self._generation and self._running

    def _set(self, state: str, detail: str) -> None:
        if (state, detail) != (self.state, self.detail):
            self.state, self.detail = state, detail
            self._update_view()
            self.on_change()

    def _update_view(self) -> None:
        self._view = {
            "ssid": self.ssid, "state": self.state, "error": self.error,
            "networks": [{"ssid": n.ssid, "signal": n.signal, "secure": n.secure,
                          "saved": n.saved} for n in self.networks],
        }

    # ------------------------------------------------------------ requests from the page
    def _connect_requested(self, ssid: str, password: str, hidden: bool) -> None:
        """Loop thread: the page asked to join ``ssid``."""
        if not self._running or self.state != READY:
            log.info("Hotspot: join request for %r ignored (state %s)", ssid, self.state)
            return
        network = next((n for n in self.networks if n.ssid == ssid), None) or \
            Network(ssid, 0, "WPA2" if password else "")
        self._cancel_timers()
        self.joining, self.error = ssid, ""
        self._set(CONNECTING, f"Joining {ssid}")
        log.info("Hotspot: the phone chose %r (%s); joining it", ssid,
                 "with a password" if password else "no password")
        generation, device = self._generation, self._device
        credentials = self.credentials()
        self._submit(lambda: self._connect_job(generation, device, network, password, hidden,
                                               credentials))

    def _page_request(self, page: bool) -> None:
        """Loop thread: a phone talks to the page (or its connectivity check)."""
        self._last_activity = self.clock()
        if page and not self.page_seen:
            self.page_seen = True
            self.on_change()

    # ------------------------------------------------------------ loop-thread results
    def _ready(self, generation: int, device: str, networks: list, url: str,
               credentials: tuple, saved_count: int, error: str,
               tx_base: Optional[int] = None) -> None:
        if not self._current(generation):
            return
        self._tx_base = tx_base
        self._device, self.networks, self.url = device, networks, url
        self.ssid, self.password = credentials          # what the hotspot really uses
        self._saved_count, self.error = saved_count, error
        self.stations = 0
        self._last_activity = self.clock()
        self._set(READY, "Waiting for a phone")
        self._update_view()
        self._poll_stations()
        self._arm_recheck(RECHECK_SEC)

    def _connected(self, generation: int, ssid: str, ip: str, by_itself: bool) -> None:
        if not self._current(generation):
            return
        self._running = False
        self._finished = True
        self._cancel_timers()
        self.connected_to, self.connected_ip, self.joining = ssid, ip, ""
        log.info("Hotspot: joined %r (%s)%s", ssid, ip or "no address yet",
                 " -- a saved network was back" if by_itself else "")
        self._set(CONNECTED, f"Connected to {ssid}")

    def _job_failed(self, generation: int, message: str) -> None:
        if not self._current(generation):
            return
        self._running = False
        self._failed = True
        self._cancel_timers()
        log.warning("Hotspot: %s", message)
        self._set(FAILED, message)

    def _unavailable(self, generation: int, reason: str) -> None:
        self.capability = (False, reason)
        if not self._current(generation):
            return
        self._running = False
        log.info("Hotspot unavailable: %s", reason)
        self._set(UNAVAILABLE, reason)

    def _stopped(self) -> None:
        if not self._running:
            self.stations, self.url = 0, ""
            self._set(*self._idle_state())

    # ------------------------------------------------------------ timers (loop thread)
    def _poll_stations(self) -> None:
        """Bounded: only while the hotspot is up (no event says a phone
        joined, nor that the chip stopped sending)."""
        self._poll_timer = None
        if not self._running or self.state != READY:
            return
        if self._tx_base is not None:
            stalls = self.tx_stalls(self._device)
            if stalls is not None and stalls > self._tx_base:
                self._chip_stalled(stalls - self._tx_base)
                return
        count = self.stations_reader(self._device)
        if count:
            self._last_activity = self.clock()
        if count != self.stations:
            self.stations = count
            self.on_change()
        self._poll_timer = self.call_later(STATION_POLL_SEC, self._poll_stations)

    def _chip_stalled(self, count: int) -> None:
        """The kernel found the chip's transmit queue stuck while it is the
        access point: phones see the network but cannot join, and the longer
        it stays up the less such a chip is able to join a network again
        (Orange Pi Zero 2W, KI-23). Down at once, previous network back,
        never offered again with this driver and kernel."""
        device = self._device
        log.warning("Hotspot: the Wi-Fi chip stopped sending as a hotspot (%d transmit "
                    "timeout(s) on %s, %s); taking it down, not offered again", count, device,
                    self.chip(device))
        self.capability = (False, STALL_REASON)
        self._running = False
        self._cancel_timers()
        self._next_generation()
        self._set(STOPPING, "Bringing the Wi-Fi back")

        def job():
            self._record_stall(device, count)
            back = None
            try:
                self._teardown_ap()
                back = self._restore_previous(JOIN_WAIT_SEC)
            except Exception as exc:      # isolation boundary: stopping must finish
                log.exception("Hotspot: stopping after the stall: %s", exc)
            self.post(lambda: self._after_stall(back))
        self._submit(job)

    def _after_stall(self, back: Optional[bool]) -> None:
        """Loop thread. ``back`` False: the previous network did not come
        back -- the chip's firmware may have crashed; only a restart helps."""
        self.wifi_lost = back is False
        if self.wifi_lost:
            log.warning("Hotspot: the Wi-Fi did not come back after the stall; "
                        "a restart of the device is offered")
        self._stopped()

    def _arm_recheck(self, delay: float) -> None:
        if self._recheck_timer is not None:
            self._recheck_timer.cancel()
        self._recheck_timer = None
        if self._saved_count:          # nothing to go back to otherwise
            self._recheck_timer = self.call_later(delay, self._recheck_due)

    def _recheck_due(self) -> None:
        self._recheck_timer = None
        if not self._running or self.state != READY:
            return
        quiet = self.clock() - self._last_activity
        if self.stations or quiet < RECHECK_SEC:
            self._arm_recheck(max(STATION_POLL_SEC, RECHECK_SEC - quiet) if not self.stations
                              else RECHECK_SEC)
            return
        self._cancel_timers()
        self._set(CHECKING, "Looking for saved networks")
        log.info("Hotspot: no phone for %.0f s; trying the saved networks", quiet)
        generation, device = self._generation, self._device
        credentials = self.credentials()
        self._submit(lambda: self._check_job(generation, device, credentials))

    def _cancel_timers(self) -> None:
        for name in ("_poll_timer", "_recheck_timer"):
            timer = getattr(self, name)
            if timer is not None:
                timer.cancel()
                setattr(self, name, None)

    def rescan(self) -> None:
        """Scan again: the hotspot goes down for a moment (a phone on it
        joins again by itself) and comes back with a new network list."""
        if self._running and self.state == READY:
            self._restart_ap(scan=True)

    def _restart_ap(self, scan: bool = False) -> None:
        """The hotspot comes up again: with a new password, or a new scan."""
        self._cancel_timers()
        self._set(STARTING, "Looking for networks" if scan else "Starting the hotspot again")
        generation, device = self._generation, self._device
        credentials = self.credentials()
        networks = list(self.networks)
        saved = self._saved_count

        def job():
            self._teardown_ap()
            found, count = networks, saved
            if scan:
                found = self.nm.scan(device)
                profiles = self.nm.profiles()
                self._mark_saved(found, profiles)
                count = len(profiles)
            self._bring_up(generation, device, found, count, credentials, "")
        self._submit(self._guarded(generation, job))

    # ------------------------------------------------------------ worker
    def _submit(self, job: Callable[[], None]) -> None:
        if self._worker is None or not self._worker.is_alive():
            self._worker = threading.Thread(target=self._work, name="hotspot", daemon=True)
            self._worker.start()
        self._jobs.put(job)

    def _work(self) -> None:
        while True:
            job = self._jobs.get()
            try:
                job()
            except Exception as exc:     # isolation boundary: report, keep the worker alive
                log.exception("Hotspot worker: %s", exc)

    def _guarded(self, generation: int, job: Callable[[], None]) -> Callable[[], None]:
        """A job whose failure takes the hotspot down, brings the previous
        network back and is reported on the screen."""
        def run():
            try:
                job()
            except HotspotError as exc:
                self._recover_after_failure()
                self.post(lambda m=str(exc): self._job_failed(generation, m))
            except Exception as exc:     # isolation boundary: same, with the trace logged
                log.exception("Hotspot: %s", exc)
                self._recover_after_failure()
                message = f"Hotspot failed: {str(exc)[:60] or type(exc).__name__}"
                self.post(lambda m=message: self._job_failed(generation, m))
        return run

    def _recover_after_failure(self) -> None:
        try:
            self._teardown_ap()
            self._restore_previous()
        except Exception as exc:         # isolation boundary: already failing
            log.warning("Hotspot: clean-up after a failure: %s", exc)

    def _start_job(self, generation: int, credentials: tuple) -> None:
        def job():
            ok, reason, device = self.nm.probe()
            if ok and self.stalled_before(device):
                ok, reason = False, STALL_REASON
            if not ok:
                self.post(lambda: self._unavailable(generation, reason))
                return
            self.post(lambda: setattr(self, "capability", (True, "")))
            if self._w_previous is None and not self._w_profile:
                self._w_previous = self.nm.active(device)
            # Before the chip becomes an access point; NetworkManager's list
            # first. An access point started while a scan of ours was still
            # running crashed the Orange Pi Zero 2W's Wi-Fi firmware (its own
            # channel check was refused; KI-23), so a fresh scan only when
            # NetworkManager knows no network.
            networks = self.nm.scan(device, fresh=False) or self.nm.scan(device)
            saved = self.nm.profiles()
            self._mark_saved(networks, saved)
            self._bring_up(generation, device, networks, len(saved), credentials, "")
        self._guarded(generation, job)()

    def _bring_up(self, generation: int, device: str, networks: list, saved_count: int,
                  credentials: tuple, error: str) -> None:
        ssid, password = credentials
        self.nm.remove_ours()
        tx_base = self.tx_stalls(device)      # the chip may stall as soon as it switches
        self._w_profile = self.nm.start_ap(device, ssid, password)
        address = self.nm.address(device) or AP_ADDRESS
        try:
            portal = self.portal_factory(address, PORTS, view=self.view,
                                         on_connect=self._from_page_connect,
                                         on_request=self._from_page_request)
        except OSError as exc:
            raise HotspotError(str(exc)[:80]) from exc
        self._w_portal = portal
        url = page_url(address, portal.port)
        log.info("Hotspot %r up on %s; setup page %s", ssid, device, url)
        self.post(lambda: self._ready(generation, device, networks, url, credentials, saved_count,
                                      error, tx_base))

    def _connect_job(self, generation: int, device: str, network: Network, password: str,
                     hidden: bool, credentials: tuple) -> None:
        def job():
            self._teardown_ap()
            networks = self.nm.scan(device)
            saved = self.nm.profiles()
            self._mark_saved(networks, saved)
            visible = any(n.ssid == network.ssid for n in networks)
            seen = next((n for n in networks if n.ssid == network.ssid), network)
            ok, message = self.nm.join(device, seen, password, hidden or not visible)
            if ok:
                self._w_previous = None
                ip = self.nm.address(device)
                self.post(lambda: self._connected(generation, network.ssid, ip, False))
                return
            error = describe_failure(network.ssid, message)
            log.warning("Hotspot: joining %r failed: %s", network.ssid, message[:200])
            self._bring_up(generation, device, networks, len(saved), credentials, error)
        self._guarded(generation, job)()

    def _check_job(self, generation: int, device: str, credentials: tuple) -> None:
        def job():
            self._teardown_ap()
            networks = self.nm.scan(device)
            saved = self.nm.profiles()
            self._mark_saved(networks, saved)
            by_ssid = {}
            for profile in saved:                # the one used last first
                by_ssid.setdefault(profile.ssid, profile)
            candidates = [by_ssid[n.ssid] for n in networks if n.ssid in by_ssid][:SAVED_TRIES]
            for profile in candidates:
                ok, message = self.nm.up(profile.uuid, device)
                if ok:
                    self._w_previous = None
                    ip = self.nm.address(device)
                    self.post(lambda p=profile: self._connected(generation, p.ssid, ip, True))
                    return
                log.info("Hotspot: saved network %r did not come up: %s", profile.ssid,
                         message[:120])
            self._bring_up(generation, device, networks, len(saved), credentials, "")
        self._guarded(generation, job)()

    def _stop_job(self, restore: bool, wait: int = 0) -> None:
        try:
            self._teardown_ap()
            if restore:
                self._restore_previous(wait)
        except Exception as exc:          # isolation boundary: stopping must finish
            log.exception("Hotspot: stopping: %s", exc)
        self.post(self._stopped)

    def _teardown_ap(self) -> None:
        portal, self._w_portal = self._w_portal, None
        if portal is not None:
            portal.stop()
        profile, self._w_profile = self._w_profile, ""
        if profile:
            self.nm.stop_ap(profile)
            log.info("Hotspot down")

    def _restore_previous(self, wait: int = 0) -> Optional[bool]:
        """``wait`` 0: NetworkManager carries on by itself; more: the log
        says whether the network really came back."""
        previous, self._w_previous = self._w_previous, None
        if previous is None:
            return None       # NetworkManager's own autoconnect picks a saved network
        ok, message = self.nm.up(previous.uuid, "", wait=wait)
        if ok:
            log.info("Hotspot: bringing back %r%s", previous.name, " (back)" if wait else "")
        else:
            log.warning("Hotspot: bringing back %r failed: %s", previous.name,
                        nmcli_reason(message)[:120])
        return ok

    @staticmethod
    def _mark_saved(networks: list, saved: list) -> None:
        names = {p.ssid for p in saved}
        for network in networks:
            network.saved = network.ssid in names

    # ------------------------------------------------------------ the page's threads
    def _from_page_connect(self, ssid: str, password: str, hidden: bool) -> None:
        self.post(lambda: self._connect_requested(ssid, password, hidden))

    def _from_page_request(self, page: bool) -> None:
        self.post(lambda: self._page_request(page))

    # ------------------------------------------------------------ lifecycle
    def recover(self) -> None:
        """Launcher start: a hotspot profile left by a launcher that stopped
        while it ran is removed, so NetworkManager joins the saved networks."""
        def job():
            removed = self.nm.remove_ours()
            if removed:
                log.warning("Hotspot: removed %d leftover %s profile(s)", removed, PROFILE_NAME)
        self._submit(job)

    def close(self) -> None:
        """Launcher shutdown: take the hotspot down (bounded) and ask
        NetworkManager for the previous network."""
        self.wanted.clear()
        self._cancel_timers()
        self._next_generation()
        self._running = False
        done = threading.Event()
        self._submit(lambda: self._stop_job(restore=True))
        self._submit(done.set)
        done.wait(timeout=STOP_WAIT_SEC)


def _default_portal(address, ports, **hooks):
    from mfruitos.system.portal import Portal
    return Portal(address, ports, **hooks)


# ============================================================ command line
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m mfruitos.system.hotspot",
                                     description="Wi-Fi setup from a hotspot (read-only checks)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("probe", help="can this device make a hotspot?")
    sub.add_parser("scan", help="the networks NetworkManager sees (its cache)")
    args = parser.parse_args(argv)
    nm = NetworkManager()
    ok, reason, device = nm.probe()
    if ok:
        from mfruitos.paths import resolve_paths
        if stalled_before(resolve_paths().state_dir, device):
            ok, reason = False, STALL_REASON
    if args.command == "probe":
        print(f"{device or '-'}: {'can make a hotspot' if ok else reason}; name {default_name()}")
        return 0 if ok else 1
    if not device:
        print(reason, file=sys.stderr)
        return 1
    result = nm.run("-t", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list", "ifname",
                    device, "--rescan", "no")
    for network in parse_networks(result.stdout):
        print(f"{network.signal:3d}  {network.security or 'open':12s}  {network.ssid}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
