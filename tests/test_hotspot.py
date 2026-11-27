"""Wi-Fi setup from a hotspot: QR codes, nmcli parsing, the service, the page.

NetworkManager is replaced by ``FakeNmcli`` (a small model of the profiles,
the radio and nmcli's answers); the page runs as a real HTTP server on
127.0.0.1. Nothing touches the machine's Wi-Fi.
"""

from __future__ import annotations

import http.client
import json
import logging
import os
import queue
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlencode

import helpers
from helpers import ROOT, FakeClock, TempHomeTestCase
from mfruitos.system import capabilities, hotspot, portal, qr
from mfruitos.system.settings import Invalid, Settings

try:
    import cv2
    import numpy
except ImportError:          # decoding checks need OpenCV
    cv2 = None


def decode(image) -> str:
    """The text of the QR code in a PIL image, as a phone camera would read
    it (OpenCV's ArUco-based detector, else its classic one, at 1-3x)."""
    frame = cv2.cvtColor(numpy.array(image.convert("RGB")), cv2.COLOR_RGB2BGR)
    detectors = [cv2.QRCodeDetector()]
    if hasattr(cv2, "QRCodeDetectorAruco"):
        detectors.insert(0, cv2.QRCodeDetectorAruco())
    for factor in (1, 2, 3):
        big = cv2.resize(frame, None, fx=factor, fy=factor, interpolation=cv2.INTER_NEAREST)
        for detector in detectors:
            text = detector.detectAndDecode(big)[0]
            if text:
                return text
    return ""


# ============================================================ QR codes
class QrTests(unittest.TestCase):
    def test_wifi_text_escapes_special_characters(self):
        self.assertEqual(qr.wifi_text("mFruit-1A2B", "k7m2xq9p2x"),
                         "WIFI:T:WPA;S:mFruit-1A2B;P:k7m2xq9p2x;;")
        self.assertEqual(qr.wifi_text('a;b:c,d"e\\', "p;w"), 'WIFI:T:WPA;S:a\\;b\\:c\\,d\\"e\\\\;P:p\\;w;;')
        self.assertEqual(qr.wifi_text("Open", ""), "WIFI:T:nopass;S:Open;;")

    def test_sizes_and_limits(self):
        self.assertEqual(qr.QrCode("http://10.42.0.1/").size, 25)          # version 2
        self.assertEqual(qr.QrCode(qr.wifi_text("mFruit-1A2B", "k7m2xq9p2x")).size, 29)
        with self.assertRaises(ValueError):
            qr.QrCode("x" * 400)
        with self.assertRaises(ValueError):
            qr.QrCode("x", level="H")

    @unittest.skipIf(cv2 is None, "OpenCV not installed")
    def test_codes_decode(self):
        from mfruitos.launcher.ui.fonts import Fonts
        from mfruitos.launcher.ui.painter import Painter
        from mfruitos.launcher.ui.theme import DARK, LIGHT
        fonts = Fonts(os.path.join(ROOT, "assets", "fonts"))
        texts = [qr.wifi_text("mFruit-1A2B", "k7m2xq9p2x"), "http://10.42.0.1/",
                 "http://10.42.0.1:8080/", qr.wifi_text("Café; \"x\"", "pass:word,1"),
                 "y" * 150]
        for theme in (DARK, LIGHT):
            for text in texts:
                with self.subTest(theme=theme.name, text=text):
                    painter = Painter(theme, fonts)
                    modules = qr.matrix(text)
                    side = painter.qr(modules, 10, 40, 4 if len(modules) < 40 else 3)
                    self.assertEqual(side, (len(modules) + 4) * (4 if len(modules) < 40 else 3))
                    self.assertEqual(decode(painter.image), text)


# ============================================================ nmcli output
class ParsingTests(unittest.TestCase):
    def test_networks_one_per_name_strongest_first(self):
        output = ("Home:70:WPA2\nHome:85:WPA2\nCafe:40:\n:90:WPA2\n"
                  "Lab\\:5G:55:WPA3\nShop:x:WPA1 WPA2\n")
        networks = hotspot.parse_networks(output)
        self.assertEqual([(n.ssid, n.signal) for n in networks],
                         [("Home", 85), ("Lab:5G", 55), ("Cafe", 40), ("Shop", 0)])
        self.assertFalse(networks[2].secure)
        self.assertEqual(networks[1].key_mgmt, "sae")
        self.assertEqual(networks[3].key_mgmt, "wpa-psk")
        self.assertEqual(hotspot.Network("x", 1, "WPA2 WPA3").key_mgmt, "wpa-psk")

    def test_device_and_capability(self):
        self.assertEqual(hotspot.wifi_device("eth0:ethernet:connected\nwlan0:wifi:connected\n"
                                             "p2p-dev-wlan0:wifi-p2p:disconnected\n"),
                         ("wlan0", "connected"))
        self.assertEqual(hotspot.wifi_device("eth0:ethernet:connected\n"), ("", ""))
        self.assertTrue(hotspot.ap_supported("WIFI-PROPERTIES.AP:yes\n"))
        self.assertFalse(hotspot.ap_supported("WIFI-PROPERTIES.AP:no\n"))
        self.assertTrue(hotspot.ap_supported(""))      # too old to say

    def test_profiles_and_active(self):
        output = ("connection.id:Home\nconnection.uuid:u1\nconnection.timestamp:100\n"
                  "802-11-wireless.ssid:Home\n802-11-wireless.mode:infrastructure\n\n"
                  "connection.id:mfruit-hotspot\nconnection.uuid:u2\nconnection.timestamp:900\n"
                  "802-11-wireless.ssid:mFruit-1A2B\n802-11-wireless.mode:ap\n\n"
                  "connection.id:Office\nconnection.uuid:u3\nconnection.timestamp:300\n"
                  "802-11-wireless.ssid:Office\n802-11-wireless.mode:\n")
        self.assertEqual([(p.uuid, p.ssid) for p in hotspot.parse_profiles(output)],
                         [("u3", "Office"), ("u1", "Home")])
        self.assertEqual(hotspot.wifi_uuids("u1:802-11-wireless\nu9:ethernet\n"), ["u1"])
        active = hotspot.active_wifi("lo:u0:loopback:lo\nHome:u1:802-11-wireless:wlan0\n", "wlan0")
        self.assertEqual((active.uuid, active.name), ("u1", "Home"))
        self.assertIsNone(hotspot.active_wifi("Home:u1:802-11-wireless:wlan1\n", "wlan0"))
        self.assertEqual(hotspot.ipv4_address("IP4.ADDRESS[1]:10.42.0.1/24\n"), "10.42.0.1")
        self.assertEqual(hotspot.added_uuid(
            "Connection 'x' (0b1e9a7c-5a62-4a5e-9a3b-3d0c0e5e2a11) successfully added.\n"),
            "0b1e9a7c-5a62-4a5e-9a3b-3d0c0e5e2a11")

    def test_failures_in_words(self):
        self.assertEqual(hotspot.describe_failure(
            "Home", "Error: Connection activation failed: (7) Secrets were required, but not "
                    "provided."), "Wrong password for Home")
        self.assertEqual(hotspot.describe_failure("Gone", "Error: No network with SSID 'Gone' "
                                                          "found."), "Gone was not found")
        self.assertIn("system setup", hotspot.describe_failure("x", "Error: Not authorized"))
        self.assertIn("dnsmasq", hotspot.describe_ap_failure(
            "Error: Connection activation failed: (17) Shared connection service failed"))

    def test_the_reason_not_nmcli_s_hint(self):
        # nmcli's own output after a failed activation (Orange Pi, 2026-11-27):
        # the screen showed the hint line instead of the reason.
        failed = ("Error: Connection activation failed: (1) Unknown reason\n"
                  "Hint: use 'journalctl -xe NM_CONNECTION=4c1620ef-d080-427d-8f3b-2b0e4d0c5f11 "
                  "+ NM_DEVICE=wlan0' to get more details.\n ")
        self.assertEqual(hotspot.describe_ap_failure(failed),
                         "Hotspot did not start: (1) Unknown reason")
        self.assertEqual(hotspot.describe_failure("Home", failed),
                         "Could not join Home: (1) Unknown reason")
        self.assertEqual(hotspot.nmcli_reason("Error: Timeout expired (30 seconds)"),
                         "Timeout expired (30 seconds)")
        self.assertEqual(hotspot.nmcli_reason(""), "")

    def test_the_kernel_s_transmit_timeouts_and_the_chip(self):
        sys_net = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, sys_net, True)
        for queue_name, value in (("tx-0", "2\n"), ("tx-1", "1\n"), ("rx-0", None)):
            os.makedirs(os.path.join(sys_net, "wlan0", "queues", queue_name))
            if value is not None:
                with open(os.path.join(sys_net, "wlan0", "queues", queue_name, "tx_timeout"),
                          "w", encoding="ascii") as fp:
                    fp.write(value)
        self.assertEqual(hotspot.tx_timeouts("wlan0", sys_net), 3)
        self.assertIsNone(hotspot.tx_timeouts("wlan1", sys_net))
        self.assertIsNone(hotspot.tx_timeouts("", sys_net))
        os.makedirs(os.path.join(sys_net, "drivers", "unisoc_wifi"))
        os.makedirs(os.path.join(sys_net, "wlan0", "device"))
        os.symlink(os.path.join(sys_net, "drivers", "unisoc_wifi"),
                   os.path.join(sys_net, "wlan0", "device", "driver"))
        self.assertEqual(hotspot.chip_identity("wlan0", sys_net),
                         f"unisoc_wifi {os.uname().release}")
        self.assertEqual(hotspot.chip_identity("wlan1", sys_net),
                         f"unknown-driver {os.uname().release}")

    def test_a_damaged_stall_record_is_ignored(self):
        state = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, state, True)
        path = os.path.join(state, hotspot.STALL_FILE)
        chip = lambda device: "unisoc_wifi 6.1.31"           # noqa: E731
        for content in ("{not json", "[]", '{"stalled": []}', '{"stalled": {"device": 3}}',
                        '{"stalled": {"device": "", "chip": "unisoc_wifi 6.1.31"}}'):
            with open(path, "w", encoding="utf-8") as fp:
                fp.write(content)
            self.assertFalse(hotspot.stalled_before(state, "wlan0", chip), content)
        with open(path, "w", encoding="utf-8") as fp:
            json.dump({"stalled": {"device": "wlan0", "chip": "unisoc_wifi 6.1.31"}}, fp)
        self.assertTrue(hotspot.stalled_before(state, "wlan0", chip))
        self.assertTrue(hotspot.stalled_before(state, "", chip))
        self.assertFalse(hotspot.stalled_before(state, "wlan1", chip))

    def test_phones_from_the_arp_table(self):
        with tempfile.NamedTemporaryFile("w", delete=False) as fp:
            fp.write("IP address       HW type     Flags       HW address            Mask     Device\n"
                     "10.42.0.23       0x1         0x2         aa:bb:cc:dd:ee:01     *        wlan0\n"
                     "10.42.0.24       0x1         0x0         00:00:00:00:00:00     *        wlan0\n"
                     "192.168.1.1      0x1         0x2         aa:bb:cc:dd:ee:02     *        eth0\n")
        self.addCleanup(os.unlink, fp.name)
        self.assertEqual(hotspot.count_stations("wlan0", fp.name), 1)
        self.assertEqual(hotspot.count_stations("wlan0", fp.name + ".missing"), 0)

    def test_passwords_are_redacted_and_names_are_stable(self):
        line = hotspot.redacted(["nmcli", "device", "wifi", "connect", "Home", "password", "hunter22",
                                 "wifi-sec.psk", "s3cret!!"])
        self.assertNotIn("hunter22", line)
        self.assertNotIn("s3cret!!", line)
        with tempfile.TemporaryDirectory() as sys_net:
            os.makedirs(os.path.join(sys_net, "eth0"))
            os.makedirs(os.path.join(sys_net, "wlan0", "wireless"))
            with open(os.path.join(sys_net, "wlan0", "address"), "w") as fp:
                fp.write("dc:a6:32:12:1a:2b\n")
            self.assertEqual(hotspot.default_name(sys_net), "mFruit-1A2B")
            os.rename(os.path.join(sys_net, "wlan0"), os.path.join(sys_net, "wlx"))
            self.assertEqual(hotspot.default_name(sys_net), "mFruit-1A2B")
        self.assertTrue(hotspot.default_name("/nonexistent").startswith("mFruit-"))
        self.assertTrue(hotspot.valid_password(hotspot.new_password()))
        self.assertFalse(hotspot.valid_password("short"))


# ============================================================ a NetworkManager model
class FakeNmcli:
    """Answers nmcli the way NetworkManager does, for the calls the hotspot
    makes; records every call. ``passwords`` are the real networks' keys."""

    def __init__(self):
        self.calls = []
        self.ap_support = "yes"
        self.device_state = "connected"
        self.ap_fails = ""
        self.in_range = {"Home": (80, "WPA2"), "Cafe": (45, "")}
        self.passwords = {"Home": "right-password", "Cafe": ""}
        self.profiles = {"u-home": {"name": "Home", "ssid": "Home", "mode": "infrastructure",
                                    "psk": "right-password", "timestamp": 100}}
        self.active = "u-home"
        self.next_uuid = 0
        self.scanned_as_ap = False
        self.cache_empty = False         # NetworkManager knows no network until a scan

    # ------------------------------------------------------------ helpers
    def _ap_active(self) -> bool:
        return self.active is not None and self.profiles.get(self.active, {}).get("mode") == "ap"

    def _new_uuid(self) -> str:
        self.next_uuid += 1
        return f"00000000-0000-4000-8000-{self.next_uuid:012d}"

    @staticmethod
    def ok(out=""):
        return subprocess.CompletedProcess([], 0, out, "")

    @staticmethod
    def fail(message, code=4):
        return subprocess.CompletedProcess([], code, "", message)

    def commands(self, *words):
        return [c for c in self.calls if all(w in c for w in words)]

    # ------------------------------------------------------------ nmcli
    def __call__(self, argv, timeout):
        self.calls.append(list(argv))
        args = list(argv[1:])
        if args[:1] == ["-w"]:
            args = args[2:]
        if args == ["-t", "-f", "DEVICE,TYPE,STATE", "device"]:
            return self.ok(f"wlan0:wifi:{self.device_state}\np2p-dev-wlan0:wifi-p2p:disconnected\n")
        if args == ["radio", "wifi"]:
            return self.ok("disabled\n" if self.device_state == "unavailable" else "enabled\n")
        if args == ["-t", "-f", "WIFI-PROPERTIES.AP", "device", "show", "wlan0"]:
            return self.ok(f"WIFI-PROPERTIES.AP:{self.ap_support}\n")
        if args[:4] == ["-t", "-f", "SSID,SIGNAL,SECURITY", "device"]:
            if self._ap_active():
                self.scanned_as_ap = True
                return self.fail("Error: Scanning not allowed while in AP mode.", 10)
            if self.cache_empty and args[-2:] == ["--rescan", "no"]:
                return self.ok("")
            return self.ok("".join(f"{s.replace(':', chr(92) + ':')}:{sig}:{sec}\n"
                                   for s, (sig, sec) in self.in_range.items()))
        if args == ["-t", "-f", "NAME,UUID,TYPE,DEVICE", "connection", "show", "--active"]:
            if self.active is None:
                return self.ok("")
            return self.ok(f"{self.profiles[self.active]['name']}:{self.active}:802-11-wireless:wlan0\n")
        if args == ["-t", "-f", "UUID,TYPE", "connection", "show"]:
            return self.ok("".join(f"{u}:802-11-wireless\n" for u in self.profiles))
        if args == ["-t", "-f", "NAME,UUID", "connection", "show"]:
            return self.ok("".join(f"{p['name']}:{u}\n" for u, p in self.profiles.items()))
        if args[:3] == ["-t", "-f", hotspot.PROFILE_FIELDS]:
            blocks = []
            for uuid in args[5:]:
                p = self.profiles[uuid]
                blocks.append(f"connection.id:{p['name']}\nconnection.uuid:{uuid}\n"
                              f"connection.timestamp:{p['timestamp']}\n"
                              f"802-11-wireless.ssid:{p['ssid']}\n802-11-wireless.mode:{p['mode']}\n")
            return self.ok("\n".join(blocks))
        if args == ["-t", "-f", "IP4.ADDRESS", "device", "show", "wlan0"]:
            if self._ap_active():
                return self.ok("IP4.ADDRESS[1]:10.42.0.1/24\n")
            return self.ok("IP4.ADDRESS[1]:192.168.1.20/24\n" if self.active else "")
        if args[:2] == ["connection", "add"]:
            values = dict(zip(args[2::2], args[3::2]))
            uuid = self._new_uuid()
            self.profiles[uuid] = {"name": values["con-name"], "ssid": values["ssid"],
                                   "mode": values.get("802-11-wireless.mode", "infrastructure"),
                                   "psk": values.get("wifi-sec.psk", ""), "timestamp": 0,
                                   "values": values}
            return self.ok(f"Connection '{values['con-name']}' ({uuid}) successfully added.\n")
        if args[:3] == ["connection", "up", "uuid"]:
            uuid = args[3]
            profile = self.profiles.get(uuid)
            if profile is None:
                return self.fail(f"Error: unknown connection '{uuid}'.", 10)
            if profile["mode"] == "ap":
                if self.ap_fails:
                    return self.fail(self.ap_fails)
                self.active = uuid
                return self.ok("Connection successfully activated\n")
            if profile["ssid"] not in self.in_range:
                return self.fail(f"Error: Connection activation failed: No network with SSID "
                                 f"'{profile['ssid']}' found.")
            self.active = None
            if profile["psk"] != self.passwords.get(profile["ssid"]):
                return self.fail("Error: Connection activation failed: (7) Secrets were "
                                 "required, but not provided.")
            self.active = uuid
            profile["timestamp"] = 1000 + self.next_uuid
            return self.ok("Connection successfully activated\n")
        if args[:3] == ["connection", "down", "uuid"]:
            if self.active == args[3]:
                self.active = None
            return self.ok()
        if args[:3] == ["connection", "delete", "uuid"]:
            self.profiles.pop(args[3], None)
            if self.active == args[3]:
                self.active = None
            return self.ok()
        raise AssertionError(f"unexpected nmcli call: {argv}")


class Loop:
    """post/call_later for the service, pumped by the test on its own thread."""

    def __init__(self):
        self.queue = queue.Queue()
        self.timers = []

    def post(self, fn):
        self.queue.put(fn)

    def call_later(self, delay, fn):
        timer = Mock()
        timer.fn, timer.delay = fn, delay
        self.timers.append(timer)
        return timer

    def pump(self, until=lambda: False, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                self.queue.get(timeout=0.02)()
            except queue.Empty:
                if until():
                    return True
        return until()

    def fire(self, fn_name):
        timers = [t for t in self.timers if not t.cancel.called and t.fn.__name__ == fn_name]
        self.timers = [t for t in self.timers if t not in timers]
        for timer in timers:
            timer.fn()
        return len(timers)


class FakePortal:
    def __init__(self, address, ports, view, on_connect, on_request):
        self.address, self.port = address, ports[0]
        self.view, self.on_connect, self.on_request = view, on_connect, on_request
        self.stopped = False

    def stop(self):
        self.stopped = True


class ServiceTests(TempHomeTestCase):
    def setUp(self):
        super().setUp()
        self.nm = FakeNmcli()
        self.loop = Loop()
        self.portals = []
        self.phones = 0
        self.clock = FakeClock()
        self.settings = Settings(None)
        self.tx_timeouts = 0                 # the kernel's count for wlan0's transmit queues
        self.chip = "unisoc_wifi 6.1.31-sun50iw9"
        self.service = self.make_service()
        self.changes = []
        self.service.on_change = lambda: self.changes.append(self.service.state)

    def make_service(self):
        """A service as the launcher makes one (a new one: a restarted launcher)."""
        def portal_factory(address, ports, **hooks):
            made = FakePortal(address, ports, **hooks)
            self.portals.append(made)
            return made
        service = hotspot.HotspotService(
            self.paths, self.settings, self.loop.post, self.loop.call_later,
            nm=hotspot.NetworkManager(self.nm), portal_factory=portal_factory,
            stations=lambda device: self.phones, clock=self.clock,
            tx_stalls=lambda device: self.tx_timeouts, chip=lambda device: self.chip)
        self.addCleanup(service.close)
        return service

    def ready(self):
        return self.loop.pump(lambda: self.service.state == hotspot.READY)

    def ap_profiles(self):
        return [p for p in self.nm.profiles.values() if p["mode"] == "ap"]

    def test_scans_first_then_brings_the_hotspot_up_with_its_page(self):
        self.service.want("screen")
        self.assertTrue(self.ready())
        calls = [" ".join(c) for c in self.nm.calls]
        scan = next(i for i, c in enumerate(calls) if "SSID,SIGNAL,SECURITY" in c)
        add = next(i for i, c in enumerate(calls) if "connection add" in c)
        self.assertLess(scan, add)                       # the chip cannot scan as an AP
        self.assertFalse(self.nm.scanned_as_ap)
        (profile,) = self.ap_profiles()
        values = profile["values"]
        name, password = self.service.credentials()
        self.assertTrue(name.startswith("mFruit-"))
        self.assertEqual(password, self.settings.get("hotspot.password"))
        self.assertEqual((values["con-name"], values["ssid"], values["wifi-sec.psk"]),
                         (hotspot.PROFILE_NAME, name, password))
        self.assertEqual(values["autoconnect"], "no")    # never comes up by itself
        self.assertEqual(values["802-11-wireless.mode"], "ap")
        self.assertEqual(values["ipv4.method"], "shared")
        self.assertEqual(values["wifi-sec.pmf"], "disable")
        self.assertEqual(self.service.url, "http://10.42.0.1/")
        self.assertEqual((self.service.ssid, self.service.password), (name, password))
        self.assertEqual(self.portals[0].address, "10.42.0.1")
        self.assertEqual([(n.ssid, n.saved) for n in self.service.networks],
                         [("Home", True), ("Cafe", False)])
        view = self.service.view()
        self.assertEqual([n["ssid"] for n in view["networks"]], ["Home", "Cafe"])
        self.assertNotIn(password, repr(view))           # the page never shows the hotspot key

    def test_leaving_takes_it_down_and_asks_for_the_previous_network(self):
        self.service.want("screen")
        self.assertTrue(self.ready())
        self.service.unwant("screen")
        self.assertTrue(self.loop.pump(lambda: self.service.state == hotspot.OFF))
        self.assertEqual(self.ap_profiles(), [])
        self.assertTrue(self.portals[0].stopped)
        restore = self.nm.commands("up", "u-home")[-1]
        self.assertEqual(restore[:3], ["nmcli", "-w", "0"])  # NetworkManager carries on
        self.assertEqual(self.nm.active, "u-home")

    def stall(self, service):
        """The kernel's watchdog finds the chip's transmit queue stuck."""
        self.tx_timeouts += 1
        self.assertGreaterEqual(self.loop.fire("_poll_stations"), 1)
        self.assertTrue(self.loop.pump(lambda: service.state == hotspot.UNAVAILABLE))

    def test_a_chip_that_stops_sending_is_taken_down_and_not_offered_again(self):
        # Orange Pi Zero 2W (unisoc_wifi), 2026-11-27: "transmit queue 0 timed
        # out" 2 s after the hotspot came up; phones saw it and could not join,
        # and after a few minutes the chip could not rejoin the router.
        self.tx_timeouts = 3                             # earlier ones do not count
        self.service.want("screen")
        self.assertTrue(self.ready())
        self.assertEqual(self.loop.fire("_poll_stations"), 1)
        self.assertEqual(self.service.state, hotspot.READY)
        self.stall(self.service)
        self.assertEqual(self.service.detail, hotspot.STALL_REASON)
        self.assertEqual(self.ap_profiles(), [])
        self.assertTrue(self.portals[0].stopped)
        restore = self.nm.commands("up", "u-home")[-1]
        self.assertEqual(restore[:3], ["nmcli", "-w", str(hotspot.JOIN_WAIT_SEC)])
        self.assertEqual(self.nm.active, "u-home")
        self.assertEqual(self.loop.fire("_poll_stations"), 0)    # the poll ended with it
        self.assertEqual(self.service.available(), (False, hotspot.STALL_REASON))
        with open(os.path.join(self.paths.state_dir, hotspot.STALL_FILE), encoding="utf-8") as fp:
            record = json.load(fp)["stalled"]
        self.assertEqual((record["device"], record["chip"], record["transmit_timeouts"]),
                         ("wlan0", self.chip, 1))
        adds = len(self.nm.commands("connection", "add"))
        # Opened again, or after a restart: never a hotspot on this chip again,
        # and never opened by itself (the runtime asks available()).
        self.service.unwant("screen")
        self.service.want("screen")
        self.assertTrue(self.loop.pump(lambda: self.service.state == hotspot.UNAVAILABLE))
        restarted = self.make_service()
        self.assertEqual(restarted.available(), (False, hotspot.STALL_REASON))
        restarted.want("screen")
        self.assertTrue(self.loop.pump(lambda: restarted.state == hotspot.UNAVAILABLE))
        self.assertEqual(restarted.detail, hotspot.STALL_REASON)
        self.assertEqual(len(self.nm.commands("connection", "add")), adds)
        self.assertEqual(self.ap_profiles(), [])

    def test_the_first_start_does_not_ask_the_chip_for_a_scan(self):
        # Orange Pi Zero 2W, 2026-11-27 23:51: an access point started 0.5 s
        # after a scan crashed the Wi-Fi firmware; started without one, it did not.
        self.service.want("screen")
        self.assertTrue(self.ready())
        calls = [" ".join(c) for c in self.nm.calls]
        add = next(i for i, c in enumerate(calls) if "connection add" in c)
        before = [c for c in calls[:add] if "SSID,SIGNAL,SECURITY" in c]
        self.assertTrue(before)
        self.assertTrue(all(c.endswith("--rescan no") for c in before), before)
        self.assertEqual([n.ssid for n in self.service.networks], ["Home", "Cafe"])

    def test_a_scan_only_when_network_manager_knows_no_network(self):
        self.nm.cache_empty = True
        self.service.want("screen")
        self.assertTrue(self.ready())
        self.assertTrue(self.nm.commands("SSID,SIGNAL,SECURITY", "--rescan", "yes"))
        self.assertEqual([n.ssid for n in self.service.networks], ["Home", "Cafe"])

    def test_a_restart_is_offered_when_the_wifi_does_not_come_back(self):
        self.service.want("screen")
        self.assertTrue(self.ready())
        del self.nm.in_range["Home"]                     # the chip cannot find it any more
        self.stall(self.service)
        self.assertTrue(self.service.wifi_lost)
        self.assertEqual(self.service.detail, f"{hotspot.STALL_REASON} {hotspot.WIFI_LOST}")
        self.service.unwant("screen")                    # leaving the screen forgets it
        self.assertFalse(self.service.wifi_lost)
        self.assertEqual(self.service.detail, hotspot.STALL_REASON)

    def test_a_new_driver_or_kernel_gets_another_chance(self):
        self.service.want("screen")
        self.assertTrue(self.ready())
        self.stall(self.service)
        self.chip = "unisoc_wifi 6.6.0-sun50iw9"         # a system update brought another kernel
        restarted = self.make_service()
        self.assertIsNone(restarted.available())
        restarted.want("screen")
        self.assertTrue(self.loop.pump(lambda: restarted.state == hotspot.READY))

    def test_without_the_kernel_s_count_nothing_is_decided(self):
        self.tx_timeouts = None                          # no queues/tx-*/tx_timeout
        self.service.want("screen")
        self.assertTrue(self.ready())
        self.assertEqual(self.loop.fire("_poll_stations"), 1)
        self.assertEqual(self.service.state, hotspot.READY)
        self.assertFalse(os.path.exists(os.path.join(self.paths.state_dir, hotspot.STALL_FILE)))

    def test_a_phone_joining_is_seen(self):
        self.service.want("screen")
        self.assertTrue(self.ready())
        self.phones = 1
        self.assertEqual(self.loop.fire("_poll_stations"), 1)
        self.assertEqual(self.service.stations, 1)
        self.portals[0].on_request(True)
        self.assertTrue(self.loop.pump(lambda: self.service.page_seen))

    def test_joining_an_open_network_from_the_page(self):
        self.service.want("screen")
        self.assertTrue(self.ready())
        self.portals[0].on_connect("Cafe", "", False)
        self.assertTrue(self.loop.pump(lambda: self.service.state == hotspot.CONNECTED))
        self.assertEqual((self.service.connected_to, self.service.connected_ip),
                         ("Cafe", "192.168.1.20"))
        self.assertEqual(self.ap_profiles(), [])
        self.assertFalse(self.nm.scanned_as_ap)
        cafe = [p for p in self.nm.profiles.values() if p["ssid"] == "Cafe"]
        self.assertEqual(len(cafe), 1)
        self.assertNotIn("wifi-sec.key-mgmt", cafe[0]["values"])
        calls = len(self.nm.calls)
        self.service.unwant("screen")                    # leaving keeps the new network
        self.loop.pump(timeout=0.3)
        self.assertEqual(self.service.state, hotspot.OFF)
        self.assertEqual(self.nm.calls[calls:], [])
        self.assertEqual(self.nm.profiles[self.nm.active]["ssid"], "Cafe")

    def test_a_wrong_password_brings_the_hotspot_back_and_changes_no_saved_profile(self):
        self.service.want("screen")
        self.assertTrue(self.ready())
        saved = dict(self.nm.profiles["u-home"])
        with self.assertLogs("mfruitos", logging.DEBUG) as logs:
            self.portals[0].on_connect("Home", "wrong-password", False)
            self.assertTrue(self.loop.pump(lambda: len(self.portals) == 2 and self.service.error))
        self.assertIn(hotspot.CONNECTING, self.changes)
        self.assertEqual(self.service.state, hotspot.READY)
        self.assertEqual(self.service.error, "Wrong password for Home")
        self.assertEqual(self.service.view()["error"], "Wrong password for Home")
        self.assertEqual(self.nm.profiles["u-home"], saved)     # untouched
        homes = [u for u, p in self.nm.profiles.items() if p["ssid"] == "Home"]
        self.assertEqual(homes, ["u-home"])                     # the new one is deleted again
        self.assertEqual(len(self.ap_profiles()), 1)            # hotspot back
        self.assertEqual(len(self.portals), 2)
        self.assertNotIn("wrong-password", "\n".join(logs.output))
        # Then the right one: a new profile for it; the old one is kept.
        self.portals[1].on_connect("Home", "right-password", False)
        self.assertTrue(self.loop.pump(lambda: self.service.state == hotspot.CONNECTED))
        self.assertEqual(self.nm.profiles["u-home"], saved)
        self.assertEqual(self.nm.profiles[self.nm.active]["psk"], "right-password")

    def test_a_saved_network_without_a_password_uses_its_own_profile(self):
        self.nm.active = None
        self.service.want("screen")
        self.assertTrue(self.ready())
        self.portals[0].on_connect("Home", "", False)
        self.assertTrue(self.loop.pump(lambda: self.service.state == hotspot.CONNECTED))
        self.assertEqual(self.nm.active, "u-home")
        self.assertEqual(set(self.nm.profiles), {"u-home"})     # nothing made, nothing left

    def test_a_network_not_in_range_is_joined_as_hidden_and_reported(self):
        self.service.want("screen")
        self.assertTrue(self.ready())
        self.portals[0].on_connect("Basement", "password123", True)
        self.assertTrue(self.loop.pump(lambda: len(self.portals) == 2 and self.service.error))
        self.assertEqual(self.service.state, hotspot.READY)
        self.assertEqual(self.service.error, "Basement was not found")
        add = next(c for c in self.nm.calls if "add" in c and "Basement" in c)
        self.assertIn("802-11-wireless.hidden", add)
        self.assertFalse([p for p in self.nm.profiles.values() if p["ssid"] == "Basement"])

    def test_saved_networks_are_tried_again_while_no_phone_is_there(self):
        del self.nm.in_range["Home"]                    # the router is off
        self.nm.active = None
        self.service.want("screen")
        self.assertTrue(self.ready())
        self.nm.in_range["Home"] = (75, "WPA2")         # and back
        self.phones = 1                                  # a phone stays on, setting up:
        self.loop.fire("_poll_stations")
        self.clock.advance(hotspot.RECHECK_SEC + 1)
        self.loop.fire("_poll_stations")
        self.assertEqual(self.loop.fire("_recheck_due"), 1)
        self.assertEqual(self.service.state, hotspot.READY)   # it is never pushed off
        self.phones = 0
        self.loop.fire("_poll_stations")
        self.clock.advance(hotspot.RECHECK_SEC)
        self.assertEqual(self.loop.fire("_recheck_due"), 1)
        self.assertTrue(self.loop.pump(lambda: self.service.state == hotspot.CONNECTED))
        self.assertEqual(self.service.connected_to, "Home")
        self.assertEqual(self.ap_profiles(), [])
        self.assertFalse(self.nm.scanned_as_ap)

    def test_no_saved_network_means_no_looking_again(self):
        self.nm.profiles.clear()
        self.nm.active = None
        self.service.want("screen")
        self.assertTrue(self.ready())
        self.assertEqual([t for t in self.loop.timers if t.fn.__name__ == "_recheck_due"], [])

    def test_a_saved_network_still_missing_brings_the_hotspot_back(self):
        del self.nm.in_range["Home"]
        self.service.want("screen")
        self.assertTrue(self.ready())
        self.clock.advance(hotspot.RECHECK_SEC + 1)
        self.loop.fire("_recheck_due")
        self.assertTrue(self.loop.pump(lambda: len(self.portals) == 2
                                       and self.service.state == hotspot.READY))
        self.assertEqual(len(self.ap_profiles()), 1)

    def test_a_chip_without_access_point_mode_changes_nothing(self):
        self.nm.ap_support = "no"
        self.service.want("screen")
        self.assertTrue(self.loop.pump(lambda: self.service.state == hotspot.UNAVAILABLE))
        self.assertEqual(self.service.detail, "This Wi-Fi chip cannot be a hotspot")
        self.assertEqual(self.nm.commands("add"), [])
        self.assertEqual(self.nm.commands("SSID,SIGNAL,SECURITY"), [])
        self.assertEqual(self.service.available(), (False, "This Wi-Fi chip cannot be a hotspot"))

    def test_wifi_turned_off_is_said(self):
        self.nm.device_state = "unavailable"
        self.service.want("screen")
        self.assertTrue(self.loop.pump(lambda: self.service.state == hotspot.UNAVAILABLE))
        self.assertEqual(self.service.detail, "Wi-Fi is turned off")

    def test_a_hotspot_that_does_not_start_is_reported_and_cleaned_up(self):
        self.nm.ap_fails = ("Error: Connection activation failed: (17) Shared connection "
                            "service failed")
        self.service.want("screen")
        self.assertTrue(self.loop.pump(lambda: self.service.state == hotspot.FAILED))
        self.assertIn("dnsmasq", self.service.detail)
        self.assertEqual(self.ap_profiles(), [])
        self.assertEqual(self.nm.active, "u-home")      # the previous network asked back
        self.nm.ap_fails = ""
        self.service.retry()
        self.assertTrue(self.ready())

    def test_paused_while_an_app_owns_the_screen(self):
        self.service.want("screen")
        self.assertTrue(self.ready())
        self.service.pause("app")
        self.assertTrue(self.loop.pump(lambda: self.service.state == hotspot.OFF))
        self.assertEqual(self.service.detail, "Paused while an app is open")
        self.assertEqual(self.ap_profiles(), [])
        self.service.resume("app")
        self.assertTrue(self.ready())

    def test_a_new_password_restarts_it_and_a_rescan_refreshes_the_list(self):
        self.service.want("screen")
        self.assertTrue(self.ready())
        old = self.settings.get("hotspot.password")
        new = self.service.renew_password()
        self.assertNotEqual(old, new)
        self.assertTrue(self.loop.pump(lambda: len(self.portals) == 2
                                       and self.service.state == hotspot.READY))
        (profile,) = self.ap_profiles()
        self.assertEqual(profile["psk"], new)
        self.nm.in_range["New"] = (60, "WPA2")
        self.service.rescan()
        self.assertTrue(self.loop.pump(lambda: len(self.portals) == 3
                                       and self.service.state == hotspot.READY))
        self.assertIn("New", [n.ssid for n in self.service.networks])
        self.assertFalse(self.nm.scanned_as_ap)

    def test_a_leftover_hotspot_profile_is_removed_at_start(self):
        self.nm.profiles["u-left"] = {"name": hotspot.PROFILE_NAME, "ssid": "mFruit-1A2B",
                                      "mode": "ap", "psk": "x" * 10, "timestamp": 0}
        self.nm.active = "u-left"
        done = threading.Event()
        self.service.recover()
        self.service._submit(done.set)
        self.assertTrue(done.wait(5))
        self.assertNotIn("u-left", self.nm.profiles)
        self.assertIn("u-home", self.nm.profiles)

    def test_close_takes_it_down(self):
        self.service.want("screen")
        self.assertTrue(self.ready())
        self.service.close()
        self.assertEqual(self.ap_profiles(), [])
        self.assertTrue(self.portals[0].stopped)

    def test_a_request_from_the_page_while_busy_is_ignored(self):
        self.service.want("screen")
        self.assertTrue(self.ready())
        self.portals[0].on_connect("Cafe", "", False)
        self.portals[0].on_connect("Home", "", False)   # second press, same page
        self.assertTrue(self.loop.pump(lambda: self.service.state == hotspot.CONNECTED))
        self.assertEqual(self.service.connected_to, "Cafe")
        self.assertEqual(self.nm.commands("up", "u-home"), [])


# ============================================================ the page
class PortalTests(unittest.TestCase):
    VIEW = {"ssid": "mFruit-1A2B", "state": "ready", "error": "",
            "networks": [{"ssid": "Home", "signal": 80, "secure": True, "saved": True},
                         {"ssid": "<b>Neighbour</b>", "signal": 50, "secure": True, "saved": False},
                         {"ssid": "Cafe", "signal": 30, "secure": False, "saved": False}]}

    def setUp(self):
        self.view = dict(self.VIEW)
        self.connects = []
        self.connected = threading.Event()     # on_connect runs on the server's thread
        self.requests = []

        def on_connect(*args):
            self.connects.append(args)
            self.connected.set()
        self.portal = portal.Portal("127.0.0.1", (0,), view=lambda: self.view,
                                    on_connect=on_connect, on_request=self.requests.append)
        self.addCleanup(self.portal.stop)

    def request(self, method, path, body=None, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.portal.port, timeout=5)
        headers = {"Host": host or f"127.0.0.1:{self.portal.port}"}
        if body is not None:
            body = urlencode(body).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        data = response.read().decode()
        conn.close()
        return response, data

    def test_the_page_lists_the_networks_escaped(self):
        response, page = self.request("GET", "/")
        self.assertEqual(response.status, 200)
        self.assertIn("Home", page)
        self.assertIn("&lt;b&gt;Neighbour&lt;/b&gt;", page)
        self.assertNotIn("<b>Neighbour</b>", page)
        self.assertIn("Saved", page)
        self.assertNotIn("http://", page.split("<body>", 1)[1].replace(
            "http://127.0.0.1", ""))                   # nothing loaded from elsewhere
        self.assertEqual(self.requests, [True])

    def test_connectivity_checks_are_sent_to_the_page(self):
        for host, path in (("connectivitycheck.gstatic.com", "/generate_204"),
                           ("captive.apple.com", "/hotspot-detect.html"),
                           (None, "/favicon.ico")):
            response, _ = self.request("GET", path, host=host)
            self.assertEqual(response.status, 302)
            self.assertEqual(response.getheader("Location"), self.portal.url)
        self.assertEqual(self.requests, [False, False, False])
        response, _ = self.request("POST", "/connect", {"network": "Home"}, host="example.com")
        self.assertEqual(response.status, 302)
        self.assertEqual(self.connects, [])

    def test_a_choice_is_answered_before_it_is_handed_over(self):
        response, page = self.request("POST", "/connect",
                                      {"network": "<b>Neighbour</b>", "password": "hunter2222"})
        self.assertEqual(response.status, 200)
        self.assertIn("Joining &lt;b&gt;Neighbour&lt;/b&gt;", page)
        # The answer is complete before the hand-over, so wait for it.
        self.assertTrue(self.connected.wait(5))
        self.assertEqual(self.connects, [("<b>Neighbour</b>", "hunter2222", False)])

    def test_choices_that_cannot_work_are_explained_on_the_page(self):
        cases = [({"network": "<b>Neighbour</b>"}, "needs its password"),
                 ({"network": "Home", "password": "short"}, "8 to 63 characters"),
                 ({"network": portal.OTHER, "other": ""}, "Choose a network"),
                 ({"network": portal.OTHER, "other": "x" * 33}, "32 bytes"),
                 ({"network": "Home", "password": "pässwörd123"}, "plain letters")]
        for fields, message in cases:
            with self.subTest(fields=fields):
                response, page = self.request("POST", "/connect", fields)
                self.assertEqual(response.status, 200)
                self.assertIn(message, page)
        self.assertEqual(self.connects, [])

    def handed_over(self, body):
        """POST a choice and wait until the page has handed it over."""
        self.connected.clear()
        self.request("POST", "/connect", body)
        self.assertTrue(self.connected.wait(5))

    def test_saved_open_and_other_networks(self):
        self.handed_over({"network": "Home"})                                 # saved: no password
        self.handed_over({"network": "Cafe", "password": "ignored1"})
        self.handed_over({"network": portal.OTHER, "other": " Attic ", "password": "password1"})
        self.handed_over({"network": portal.OTHER, "other": "Home"})
        self.assertEqual(self.connects, [("Home", "", False), ("Cafe", "", False),
                                         ("Attic", "password1", True), ("Home", "", False)])

    def test_the_last_failure_is_shown(self):
        self.view = dict(self.VIEW, error="Wrong password for Home")
        _, page = self.request("GET", "/")
        self.assertIn("Wrong password for Home", page)

    def test_a_large_body_is_refused(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.portal.port, timeout=5)
        conn.putrequest("POST", "/connect", skip_host=True)
        conn.putheader("Host", "127.0.0.1")
        conn.putheader("Content-Length", str(portal.MAX_BODY + 1))
        conn.endheaders()
        response = conn.getresponse()
        self.assertEqual(response.status, 413)
        conn.close()

    def test_the_next_port_when_one_is_taken_and_an_error_when_none_is_free(self):
        busy = socket.socket()
        busy.bind(("127.0.0.1", 0))
        busy.listen(1)
        self.addCleanup(busy.close)
        taken = busy.getsockname()[1]
        second = portal.Portal("127.0.0.1", (taken, 0), view=dict, on_connect=print)
        self.addCleanup(second.stop)
        self.assertNotEqual(second.port, taken)
        self.assertTrue(second.url.startswith("http://127.0.0.1:"))
        with self.assertRaises(portal.PortalError):
            portal.Portal("127.0.0.1", (taken,), view=dict, on_connect=print)


# ============================================================ the runtime
class RuntimeHotspotTests(TempHomeTestCase):
    def setUp(self):
        super().setUp()
        from mfruitos.launcher.runtime import Runtime
        self.rt = Runtime(self.paths, ROOT, socket_path=self.tmp + "/none.sock",
                          input_dir=helpers.NO_INPUT_DEVICES)
        self.rt.router.set_root(self.rt.home_screen)
        self.rt._booting = False
        self.service = Mock(state="off", detail="", wanted=set(), paused=set(), url="",
                            ssid="mFruit-1A2B", password="k7m2xq9p2x", stations=0,
                            page_seen=False, error="", networks=[], wifi_lost=False)
        self.service.available.return_value = None
        self.service.running.return_value = False
        self.service.credentials.return_value = ("mFruit-1A2B", "k7m2xq9p2x")
        self.rt.hotspot = self.service
        self.rt.focus = Mock(has_focus=True, mode="home", connected=True)
        self.rt.bluetooth = Mock()
        self.rt.bluetooth.devices.return_value = []

    def screens(self):
        from mfruitos.launcher.ui.screens.hotspot import HotspotScreen
        return [s for s in self.rt.router if isinstance(s, HotspotScreen)]

    def test_the_screen_and_apps_steer_it(self):
        from mfruitos.launcher.ui.screens.hotspot import HotspotScreen
        self.rt.push(HotspotScreen(self.rt))
        self.service.want.assert_called_with("screen")
        self.service.resume.assert_called_with("app")
        self.rt.apps.session = Mock()                   # an app is starting
        self.rt._hotspot_routes()
        self.service.pause.assert_called_with("app")
        self.rt.apps.session = None
        self.rt.focus.has_focus = False                 # a daemon page has the screen
        self.rt.on_focus_lost()
        self.service.pause.assert_called_with("app")
        self.rt.pop()
        self.service.unwant.assert_called_with("screen")

    def offline_refresh(self, now, online=False):
        with patch("mfruitos.system.system_info.has_default_route", return_value=online), \
                patch("mfruitos.launcher.runtime.time.monotonic", return_value=now):
            self.rt._check_offline_hotspot()

    def test_it_opens_by_itself_after_a_while_offline_on_the_home_screen(self):
        from mfruitos import system  # noqa: F401
        self.offline_refresh(1000.0)
        self.offline_refresh(1000.0 + 60)
        self.assertEqual(self.screens(), [])
        self.offline_refresh(1000.0 + 121)
        (screen,) = self.screens()
        self.assertTrue(screen.auto)
        self.service.want.assert_called_with("screen")
        self.rt.pop()                                   # the user left it: not again
        self.offline_refresh(1000.0 + 400)
        self.assertEqual(self.screens(), [])
        self.offline_refresh(1000.0 + 500, online=True)  # online again resets that
        self.offline_refresh(2000.0)
        self.offline_refresh(2000.0 + 121)
        self.assertEqual(len(self.screens()), 1)

    def test_a_chip_recorded_as_stalled_is_never_opened_by_itself(self):
        from mfruitos.launcher.runtime import Runtime
        with open(os.path.join(self.paths.state_dir, hotspot.STALL_FILE), "w",
                  encoding="utf-8") as fp:
            json.dump({"stalled": {"device": "wlan-test",
                                   "chip": hotspot.chip_identity("wlan-test")}}, fp)
        rt = Runtime(self.paths, ROOT, socket_path=self.tmp + "/none2.sock",
                     input_dir=helpers.NO_INPUT_DEVICES)
        self.addCleanup(rt.hotspot.close)
        self.assertEqual(rt.hotspot.available(), (False, hotspot.STALL_REASON))
        self.rt.hotspot = rt.hotspot                      # the real service, as built at start
        self.offline_refresh(1000.0)
        self.offline_refresh(1000.0 + 400)
        self.assertEqual(self.screens(), [])

    def test_it_does_not_open_over_an_app_another_page_or_when_not_wanted(self):
        from mfruitos.launcher.ui.screens.settings import SettingsScreen
        self.offline_refresh(1000.0)
        self.rt.apps.session = Mock()
        self.offline_refresh(1200.0)
        self.rt.apps.session = None
        self.rt.push(SettingsScreen(self.rt))
        self.offline_refresh(1300.0)
        self.rt.pop()
        self.service.available.return_value = (False, "This Wi-Fi chip cannot be a hotspot")
        self.offline_refresh(1400.0)
        self.service.available.return_value = None
        self.rt.settings.set("hotspot.mode", "screen")
        self.offline_refresh(1500.0)
        self.offline_refresh(1700.0)
        self.assertEqual(self.screens(), [])
        self.rt.settings.set("hotspot.mode", "offline")
        self.offline_refresh(1800.0)
        self.offline_refresh(2000.0)
        self.assertEqual(len(self.screens()), 1)

    def test_control_command(self):
        from mfruitos.launcher.ctl_handlers import handle
        response = handle(self.rt, "hotspot", {"action": "start"})
        self.service.want.assert_called_with("remote")
        self.assertEqual((response["name"], response["password"]), ("mFruit-1A2B", "k7m2xq9p2x"))
        handle(self.rt, "hotspot", {"action": "stop"})
        self.service.unwant.assert_called_with("remote")
        self.assertFalse(handle(self.rt, "hotspot", {"action": "explode"})["ok"])

    def test_the_wifi_page_offers_it_and_asks_before_leaving_a_network(self):
        from mfruitos.launcher.ui.screens.dialogs import MessageScreen
        from mfruitos.launcher.ui.screens.hotspot import HotspotScreen
        from mfruitos.launcher.ui.screens.settings import WifiScreen
        wifi = WifiScreen(self.rt)
        self.rt.push(wifi)
        row = next(i for i in wifi.items() if i.label == "Hotspot Setup")
        self.assertEqual(row.resolve("subtitle"), "Scan a code with a phone")
        self.service.available.return_value = (False, hotspot.STALL_REASON)
        unavailable = next(i for i in wifi.items() if i.label == "Hotspot Setup")
        self.assertEqual(unavailable.resolve("subtitle"), "Not available on this device")
        self.service.available.return_value = None
        wifi.ssid = "Home"
        row.action()
        self.assertIsInstance(self.rt.router.top, MessageScreen)
        self.assertIn("leaves Home", self.rt.router.top.message)
        self.rt.router.top.actions[1].action()           # Start
        self.assertIsInstance(self.rt.router.top, HotspotScreen)
        self.rt.pop()
        wifi.ssid = ""
        row.action()                                    # not connected: straight in
        self.assertIsInstance(self.rt.router.top, HotspotScreen)

    def test_screen_buttons_follow_the_state(self):
        from mfruitos.launcher.ui.screens.hotspot import HotspotOptionsScreen, HotspotScreen
        screen = HotspotScreen(self.rt)
        self.rt.push(screen)
        self.service.state = "ready"
        self.assertEqual(screen.current_code(), "join")
        self.service.stations = 1                       # a phone joined: the page code
        self.assertEqual(screen.current_code(), "page")
        screen.handle("next")
        self.assertEqual(screen.current_code(), "join")
        self.assertIn("other code", [label for _, label in screen.footer_hints()])
        screen.handle("select")
        self.assertIsInstance(self.rt.router.top, HotspotOptionsScreen)
        labels = [i.resolve("label") for i in self.rt.router.top.items()]
        for wanted in ("Name", "Password", "Scan again", "New password", "Opens by itself"):
            self.assertIn(wanted, labels)
        self.rt.pop()
        self.service.state = "failed"
        screen.handle("select")
        self.service.retry.assert_called_once_with()
        self.assertNotIn("other code", [label for _, label in screen.footer_hints()])
        self.service.state = "connecting"
        self.assertNotIn("select", [label for _, label in screen.footer_hints()])
        self.service.state = "connected"
        screen.handle("select")
        self.assertEqual(self.screens(), [])

    def test_the_screen_offers_a_restart_when_the_wifi_was_lost(self):
        from mfruitos.launcher.ui.screens.dialogs import MessageScreen
        from mfruitos.launcher.ui.screens.hotspot import HotspotScreen
        self.rt.power_shutdown = Mock()
        screen = HotspotScreen(self.rt)
        self.rt.push(screen)
        self.service.state = "unavailable"
        self.assertIn("check again", [label for _, label in screen.footer_hints()])
        self.service.wifi_lost = True
        self.assertIn("restart", [label for _, label in screen.footer_hints()])
        screen.handle("select")
        self.service.retry.assert_not_called()
        dialog = self.rt.router.top
        self.assertIsInstance(dialog, MessageScreen)
        self.assertEqual(dialog.actions[0].kind, "back")  # Cancel first: a stray select is safe
        self.rt.pop()
        self.rt.power_shutdown.assert_not_called()
        screen.handle("select")
        self.rt.router.top.actions[1].action()
        self.rt.power_shutdown.assert_called_once_with(reboot=True)

    @unittest.skipIf(cv2 is None, "OpenCV not installed")
    def test_the_codes_on_the_screen_can_be_read(self):
        from mfruitos.launcher.ui.screens.hotspot import HotspotScreen
        self.service.state = "ready"
        self.service.ssid, self.service.url = "mFruit-1A2B", "http://10.42.0.1/"
        self.rt.push(HotspotScreen(self.rt))
        for theme in ("dark", "light"):
            self.rt.settings.set("display.theme", theme)
            self.service.stations, self.service.error = 0, ""
            self.assertEqual(decode(self.rt.compose()), "WIFI:T:WPA;S:mFruit-1A2B;P:k7m2xq9p2x;;")
            self.service.error = "Wrong password for Home"
            self.assertEqual(decode(self.rt.compose()), "WIFI:T:WPA;S:mFruit-1A2B;P:k7m2xq9p2x;;")
            self.service.stations = 1
            self.assertEqual(decode(self.rt.compose()), "http://10.42.0.1/")


class SettingsAndCapabilityTests(unittest.TestCase):
    def test_settings(self):
        settings = Settings(None)
        self.assertEqual(settings.get("hotspot.mode"), "offline")
        for key, good, bad in (("hotspot.name", "Kitchen Pi", "x" * 33),
                               ("hotspot.password", "abcdefgh", "short"),
                               ("hotspot.mode", "screen", "always")):
            settings.set(key, good)
            self.assertEqual(settings.get(key), good)
            with self.assertRaises(Invalid):
                settings.set(key, bad)

    def test_capability_masks(self):
        with tempfile.NamedTemporaryFile("w", delete=False) as fp:
            fp.write("Name:\tpython3\nCapInh:\t0000000000000000\nCapEff:\t0000000000000400\n"
                     "CapAmb:\t0000000000000400\n")
        self.addCleanup(os.unlink, fp.name)
        self.assertEqual(capabilities._status_mask("CapAmb", fp.name), 1 << 10)
        self.assertEqual(capabilities._status_mask("CapBnd", fp.name), 0)

    @unittest.skipUnless(os.path.exists("/proc/self/status"), "Linux only")
    def test_clearing_the_ambient_set_is_harmless(self):
        script = ("import sys; sys.path.insert(0, sys.argv[1]);"
                  "from mfruitos.system import capabilities as c;"
                  "print(c.clear_ambient(), c._status_mask('CapAmb'))")
        out = subprocess.run([sys_executable(), "-c", script, ROOT], capture_output=True,
                             text=True, timeout=30).stdout.split()
        self.assertEqual(out, ["True", "0"])


def sys_executable():
    import sys
    return sys.executable


if __name__ == "__main__":
    unittest.main()
