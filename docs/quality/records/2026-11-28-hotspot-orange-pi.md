# Wi-Fi setup from a hotspot on the Orange Pi Zero 2W — 2026-11-27/28

## Scope

- **Source:** 838d7ae (Wi-Fi setup from a hotspot), then the uncommitted
  fixes of this record (deployed as `1.6.2-local20261127215658` and
  `1.6.2-local20261128002547`).
- **Device:** Orange Pi Zero 2W, 192.168.0.130.
  - OS: Ubuntu 22.04 (Orange Pi 1.0.2 Jammy), kernel 6.1.31-sun50iw9.
  - Network: NetworkManager 1.36.6, wpa_supplicant 2.10, dnsmasq 2.90.
  - Wi-Fi: UWE5622 (driver `unisoc_wifi`); one of managed or AP at a time.
- **System setup:** applied by the owner with `install.sh --system-only`.
  The DNS rule is present, and NetworkManager grants `wifi.share.*`.
- **Logs:** this image keeps `/var/log` in RAM, so a restart loses the
  journal. The test scripts saved `journalctl` output to the home folder
  first.

## Problem

The owner tried Hotspot Setup five times: from the screen, with the QR code
and by typing the password.

- No phone could join the hotspot.
- After mFruit OS's hotspot went down, the board could neither rejoin
  `diswifi5G` nor start the hotspot again. Five restarts were needed.
- The screen showed *Hotspot did not start: Hint: use 'journalctl …* instead
  of a reason.

## Evidence

Scripts in the owner's home folder on the dev machine; each was run on the
board, detached.

| Run | How the access point started | Result |
|---|---|---|
| `hotspot-probe.sh` 21:57 | straight from the connected network, 60 s | up in 3 s; `transmit queue 0 timed out` 2 s later; no phone attempt seen; back to `diswifi5G` in 0.4 s |
| `hotspot-watch.sh` 23:22 | mFruit OS's screen (scan just before) | `WCN Assert in rf_marlin.c line 1016, pri20_offset == NO_OFFSET` 1 s after the start, then `sprdwl … rsp timeout` for every command. Phone could not join. After the 5-minute recheck: interface still type AP; `connection up`, radio off/on and unmanaged/managed all failed; board restarted |
| `hotspot-exp.sh` E2 23:49 | straight from the connected network, 45 s | channel check ran (2 s before `AP-ENABLED`); one transmit timeout; no assert; interface back to managed; `diswifi5G` back in 4 s |
| `hotspot-exp.sh` E1 23:51 | 0.5 s after `nmcli … --rescan yes`, 45 s | wpa_supplicant "Reject scan trigger since one is already pending / Failed to initiate AP scan"; assert 1 s later; transmit timeouts kept rising; interface stuck in AP; restarted by the script |
| `hotspot-phone.sh` 00:10 | straight from the connected network, 90 s | owner: the phone could not join. The log was lost because the board was switched off before it reached the disk (`last`: crash) |

The same transmit timeout with `hostapd` on an Orange Pi Zero 3 (same chip
and kernel) is reported on the Armbian forum.

## Root cause

The UWE5622 driver and firmware do not serve an access point:

- Its transmit queue stalls seconds after every start.
- Its firmware crashes when wpa_supplicant's channel check before the access
  point is refused, because a scan is still running. mFruit OS's own scan
  just before the start caused that.

## Fix

- The first start uses NetworkManager's cached list. It scans only when that
  list is empty.
- The kernel's `queues/tx-*/tx_timeout` count is read before the start and
  in the 3 s station check. A rise does four things:
  1. The hotspot goes down at once.
  2. The previous network is waited for (45 s).
  3. The chip is recorded in `state/hotspot.json` (device, driver, kernel).
  4. The screen says *Not available* from then on.
- If the previous network does not come back, a restart is offered.
- The screen shows nmcli's reason instead of its hint line.

See [ADR 0016](../../platform/ADR/0016-hotspot-wifi-setup.md#chips-that-stop-sending)
and [KI-23](../KNOWN_ISSUES.md).

## Verification

- **Dev machine:** `bash scripts/check.sh`, all checks passed (840 tests, none
  skipped; 56 in `tests/test_hotspot.py`). Twenty-two negative controls each
  fail without their protection.
- **Board, 00:26** (`hotspot-h11.sh`: `mfruitctl hotspot start`, no screen,
  no phone):

  | Time | Event |
  |---|---|
  | 00:26:46 | hotspot up |
  | 00:26:49 | stall seen (`tx_timeout` 1 → 2), hotspot taken down |
  | 00:26:51.98 | `Hotspot: bringing back 'diswifi5G' (back)` |

  - The state is *unavailable* with the reason.
  - No `WCN Assert`.
  - `state/hotspot.json` names `unisoc_wifi 6.1.31-sun50iw9`.
  - After `systemctl restart whisplay-os.service`, `mfruitctl hotspot` says
    `available: false`, and no hotspot was started.

## Not verified

- The screen path by hand and the restart offer on the board. No crash
  happened in the verified run.
- Whether NetworkManager's own scans can still meet a first start. This is
  most likely while the device is offline.
- Phones joining on any other board: the Pi Zero 2 W was unreachable, and
  iOS and Android with the DNS rule and port 80 are untried.
