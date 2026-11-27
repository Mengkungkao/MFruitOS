"""The launcher keeps its one capability to itself.

The system setup gives whisplay-os.service ``CAP_NET_BIND_SERVICE`` so the
hotspot's setup page can answer on port 80, where phones look for a
captive portal (docs/platform/ADR/0016-hotspot-wifi-setup.md). systemd puts
it in the *ambient* set, which every program the launcher starts would
inherit (nmcli, app installers, mfruitctl). Clearing the ambient set at
start keeps it in the launcher's own permitted and effective sets only.

Capabilities belong to each thread: this runs first, on the main thread,
before any other thread exists, so every later thread starts without it.
"""

from __future__ import annotations

import ctypes
import logging
import sys

log = logging.getLogger("mfruitos.capabilities")

PR_CAP_AMBIENT = 47
PR_CAP_AMBIENT_CLEAR_ALL = 4
CAP_NET_BIND_SERVICE = 10


def _status_mask(field: str, path: str = "/proc/self/status") -> int:
    try:
        with open(path, encoding="ascii") as fp:
            for line in fp:
                if line.startswith(field + ":"):
                    return int(line.split(":", 1)[1].strip(), 16)
    except (OSError, ValueError):
        pass
    return 0


def can_bind_low_ports() -> bool:
    """Whether this process may open ports below 1024."""
    return bool(_status_mask("CapEff") >> CAP_NET_BIND_SERVICE & 1)


def clear_ambient() -> bool:
    """Children no longer inherit the service's capabilities; True when the
    ambient set is empty afterwards (it usually is already)."""
    if not sys.platform.startswith("linux"):
        return True
    if not _status_mask("CapAmb"):
        return True
    try:
        prctl = ctypes.CDLL(None, use_errno=True).prctl
    except (OSError, AttributeError) as exc:
        log.warning("Cannot clear the ambient capabilities: %s", exc)
        return False
    if prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL, 0, 0, 0) != 0:
        log.warning("Cannot clear the ambient capabilities: errno %d", ctypes.get_errno())
        return False
    return not _status_mask("CapAmb")
