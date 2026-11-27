# ADR 0016: Wi-Fi setup from a hotspot, with QR codes on the screen

Status: Accepted 2026-11-27 (owner's request). IMPLEMENTED and AUTOMATED.
On the Orange Pi Zero 2W the chip's driver cannot serve a hotspot; its
protection is DEVICE VERIFIED there ([below](#chips-that-stop-sending), KI-23,
[record](../../quality/records/2026-11-28-hotspot-orange-pi.md)). The hotspot
itself is NOT VERIFIED on any device (checklist H1–H11 in
[Validation](../../quality/VALIDATION.md#hardware-checklist--wi-fi-from-a-hotspot)).

## Context

A device that is not on a Wi-Fi network cannot reach the Fruit Store or
updates. Before this change it had two ways onto a network:

- **Choose a network…** (the bundled Wi-Fi app): the password is typed with
  one button or a keyboard.
- **Phone Setup** ([ADR 0013](0013-phone-wifi-setup.md)): needs the PiSugar
  app, or Chrome with Web Bluetooth (not Safari, so not an iPhone browser),
  and a key read off the screen.

The owner asked for the common setup pattern of small devices. When the
device has no Wi-Fi, it makes its own Wi-Fi network and shows a QR code. A
phone scans the code, opens a page served by the device, picks the network
and types its password there. Any phone with a camera and a browser can do
this, with no app to install.

The constraints:

- **One radio.** Boards such as the Pi Zero 2 W and Orange Pi Zero 2W have
  one Wi-Fi chip. While it is an access point it is not on any other network,
  and NetworkManager refuses to scan in access point mode.
- **Phones expect a captive portal.** A phone that joins a network without
  internet runs a connectivity check (Android `generate_204`, Apple
  `hotspot-detect.html`). Android then keeps using mobile data for anything
  not explicitly bound to the Wi-Fi, so a page typed into the browser may
  never reach the device. A page found through the connectivity check
  ("sign in to network") is opened by the system on that Wi-Fi.
- **The launcher runs as the user.** It has no root, no port below 1024, and
  only the NetworkManager actions polkit grants it.
- **A device out of reach must recover.** If a router is off for a minute,
  the device must not stay a hotspot forever. A board whose Wi-Fi drops
  often, such as the Pi Zero 2 W, must not fall into hotspot mode on every
  drop.

## Decision

- **A platform service owns it.** `mfruitos/system/hotspot.py`
  (`HotspotService`) is owned by the launcher runtime, like the phone setup.
  It talks to NetworkManager through `nmcli` only. Its screen
  (`launcher/ui/screens/hotspot.py`) shows its state. No app ID is involved
  and no daemon call was added.
- **When it runs.** It runs while **Settings → Wi-Fi → Hotspot Setup** is open
  (`want("screen")`), or on `mfruitctl hotspot start` (`want("remote")`). It is
  paused whenever an app or a daemon page owns the screen
  (`pause("app")`), so the Wi-Fi app never scans under a hotspot.
  - With `hotspot.mode` `offline` (the default), mFruit OS opens the screen
    by itself after `OFFLINE_GRACE_SEC` (120 s) without a default route. It
    only does so while its Home screen is showing (never over an app or a
    page the user is on).
  - A screen the user leaves while still offline is not opened again by
    itself until the device has been online.
  - Opening it by hand while connected first asks "The device leaves
    *network* while the hotspot is on".
- **Sequence.**
  1. Probe: NetworkManager runs, the Wi-Fi device is managed and on, and
     `WIFI-PROPERTIES.AP` is yes. Otherwise it reports *Not available* with
     the reason and changes nothing.
  2. Note the active client profile.
  3. Scan (`--rescan yes`). This is the list the page shows, marked with the
     saved networks.
  4. Make the profile `mfruit-hotspot`: `autoconnect no`, mode `ap`, band
     `bg`, `ipv4.method shared` on `10.42.0.1/24`, WPA2-PSK
     (`rsn`/`ccmp`), and `pmf disable`, which some chips (brcmfmac) need for
     access point mode.
  5. Activate it.
  6. Serve the page.
- **Name and password.** The hotspot is called `mFruit-XXXX`, where XXXX is
  the end of the chip's MAC address (`hotspot.name` overrides it). Its
  password is 10 random characters without look-alikes, made on first use
  (`hotspot.password`) and renewable from the screen's options.
- **The screen** shows two QR codes:
  1. a `WIFI:T:WPA;S:…;P:…;;` code that the iOS and Android cameras join
     directly, with the name and password also in text;
  2. the page URL.

  It switches to code 2 by itself when a phone has joined, which it sees as a
  complete ARP entry on the hotspot interface (`/proc/net/arp`, checked every
  3 s, only while the hotspot is up), or when the page was opened. The QR
  encoder (`system/qr.py`, byte mode, versions 1–10, level M) is standard
  library only; it comes from the owner's mCode Studio.
- **The page** (`system/portal.py`) is a `ThreadingHTTPServer` bound to the
  hotspot address only.
  - **Port:** 80 when allowed, else 8080; the QR code carries the port.
  - **Rendering:** on the server, with no scripts needed and nothing loaded
    from elsewhere, so it works in the phones' small sign-in browsers. Every
    SSID is HTML-escaped.
  - **Captive portal:** a request for any other host name gets a 302 to the
    page.
  - **Checks:** a choice is checked first (1–32 bytes; password 8–63
    characters or 64 hex; a secured network that is not saved needs one).
  - **Hand-over:** the answer ("Joining …; the hotspot closes now") is sent
    and flushed before the choice is handed to the service. Request bodies
    are capped at 4 KB, and passwords are never logged.
- **Joining.** The service takes the hotspot down, scans again, and joins:
  - A saved network with no password typed comes up on its own profile.
  - Anything else gets a **new** profile (key management `sae` for WPA3-only
    networks, `hidden` when it was not seen). If the new profile does not
    connect, it is deleted again.
  - **Existing profiles are never modified or deleted.** A newly typed
    password for a saved network goes into a second profile, which
    NetworkManager prefers once it has been used last.

  On success the screen shows *Connected* with the SSID and address, and the
  previous network is not brought back. On failure the hotspot comes back with
  the reason ("Wrong password for Home", "… was not found") shown on the screen
  and on the page.
- **Never stranded.** While the hotspot is up and no phone has been seen for
  `RECHECK_SEC` (300 s), it tries the saved networks, but only if there are
  any:
  1. The hotspot goes down and the chip scans.
  2. Up to two saved networks in range are tried, most recently used first.
  3. If none comes up, the hotspot returns with a fresh list.

  A phone that stays on the hotspot is never pushed off.
- **Leaving.**
  - Back takes the hotspot down and deletes its profile, then asks
    NetworkManager for the previous client profile (`-w 0`: NetworkManager
    carries on by itself).
  - A launcher that stopped while the hotspot ran leaves the profile behind.
    The next start removes it (`recover()`, before anything else), and
    NetworkManager's autoconnect does the rest.
  - Shutting the launcher down takes the hotspot down within 8 s.
- **System setup (root, `scripts/install.sh`, follows System updates).**
  - polkit also grants `org.freedesktop.NetworkManager.wifi.share.protected`
    and `.wifi.share.open`.
  - `dnsmasq-base` is installed when `dnsmasq` is missing, and offline packs
    carry it. NetworkManager's shared mode runs it.
  - `/etc/NetworkManager/dnsmasq-shared.d/mfruit-hotspot.conf` holds
    `address=/#/10.42.0.1`, so every name resolves to the device while a
    shared connection runs.
  - `whisplay-os.service` gets `AmbientCapabilities=CAP_NET_BIND_SERVICE`.
    The launcher clears its ambient set first thing in `main()`, while it is
    the only thread (`system/capabilities.py`), so the programs it starts
    (nmcli, installers, apps' hooks) do not inherit it.
  - `uninstall.sh` removes the DNS rule.

### Chips that stop sending

Found on the Orange Pi Zero 2W the day this was built (UWE5622, driver
`unisoc_wifi`, kernel 6.1.31; [KI-23](../../quality/KNOWN_ISSUES.md)).

**What happens.** No phone can join its hotspot. Two things were seen in the
board's logs:

- **A transmit stall.** Seconds after every start the kernel logs `transmit
  queue 0 timed out`. The chip still announces the network, so phones see
  it, but they cannot join.
- **A firmware crash.** Started while a scan was still running,
  wpa_supplicant's channel check before an access point is refused, and the
  Wi-Fi firmware crashes (`WCN Assert … pri20_offset`). After that the chip
  can neither rejoin the router nor make a hotspot until the board restarts.

The scan in question was mFruit OS's own, made just before the start. With
*Opens by itself*, one Wi-Fi drop on the Home screen would strand such a
device.

**Decisions:**

- **No scan of ours right before the first start.** The list comes from
  NetworkManager's cache (`nmcli … --rescan no`). A fresh scan happens only
  when NetworkManager knows no network.
  - *Scan again* and the recheck still scan before starting again. They only
    happen on a chip that kept its hotspot up.
- **The check while up.** The kernel counts transmit stalls per queue
  (`/sys/class/net/<device>/queues/tx-*/tx_timeout`, readable without
  root). `_bring_up` reads the count before the start, and the station check
  (every 3 s, only while the hotspot is up) reads it again. On a rise:
  1. The hotspot goes down at once.
  2. The service waits up to 45 s for the previous network, so it knows
     whether it came back.
  3. The chip is recorded in `~/.whisplay-os/state/hotspot.json` (device,
     driver, kernel release).
  4. The screen says *Not available: this Wi-Fi chip stops sending as a
     hotspot*.
- **A restart when the Wi-Fi is lost.** If the previous network did not come
  back (the firmware may have crashed), the screen adds *The Wi-Fi did not
  come back: restart the device*. Select then asks before restarting through
  the launcher's safe power-off path.
- **Remembered per chip.** While the record matches the device's driver and
  kernel, the service reports the hotspot unavailable from launcher start.
  - It is neither started nor opened by itself; the screen shows the reason,
    and *Check again* re-reads the record.
  - A system update that brings another driver or kernel makes the record
    stale, and the chip gets another try. Deleting the file also allows one
    more try ([Troubleshooting](../../quality/TROUBLESHOOTING.md)).
- **No list of bad drivers.** A device is marked only after its own hotspot
  stalled. No driver name is in the code.

## Alternatives

- **Only the Wi-Fi app or Phone Setup.** These stay available. Typing with one
  button is slow, and Phone Setup needs an app, or Chrome on Android
  (Web Bluetooth).
- **An open hotspot (no password).** One code fewer to scan, but anyone nearby
  could join and send the device to a network of their choosing. WPA2 with
  the password in the code costs the user nothing.
- **A second virtual interface (station and access point at once).** It would
  allow scanning and joining while the phone stays on the hotspot, but
  support depends on the chip and its firmware (brcmfmac only for some
  combinations; unknown for the Orange Pi's chip). It could be added later
  behind the same service.
- **Port 8080 without a capability, no DNS rule.** Less system change, but
  Android with mobile data would usually not reach the page, and no phone
  would open it by itself. This remains the fallback when the system setup
  has not been applied.
- **Redirecting port 80 with nftables, or lowering
  `net.ipv4.ip_unprivileged_port_start`.** Both need root at run time or open
  low ports to every program. The capability limited to the launcher process
  is narrower.
- **Existing captive-portal tools (wifi-connect, comitup).** These are extra
  services with their own dependencies (Rust or Python with D-Bus), and they
  would run as root. The launcher already owns
  the screen, settings and lifecycle this needs.

## Consequences

- A fresh device, or one moved to a new place, shows a code within about two
  minutes, and any phone can put it on a network.
- While the hotspot is up the device is not on any other network, so SSH
  over Wi-Fi drops (`mfruitctl hotspot start` says so).
- The network list is the one scanned before the hotspot came up. *Scan
  again* takes the hotspot down for a moment, and a phone on it rejoins by
  itself.
- The success of joining is shown on the device only, because the phone has
  left the hotspot by then.
- A newly typed password for a saved network leaves the older profile in
  place.
- The station check reads `/proc/net/arp` and the transmit-timeout count
  every 3 s while the hotspot is up. This is a third bounded poll next to the
  two in [Part II](../DEVELOPMENT_RULES.md#ui-thread-workers-and-resources),
  because no event says a phone joined or that the chip stopped sending.
- On a chip whose driver stops sending as an access point (the Orange Pi
  Zero 2W), Wi-Fi setup from a hotspot is not available; Choose a network
  and Phone Setup remain.

## Compatibility

Without the new system setup, the hotspot still starts where the user's
polkit grant allows `wifi.share.*`. On a desktop session that is often
already so; for the service it is not, and the screen then says
*Not allowed: apply the system setup*. The page uses port 8080. Devices
update their system setup after a System update
([ADR 0015](0015-system-setup-from-releases.md)). Boards installed before
1.6.0 need the one-time `install.sh --system-only`.

New settings keys (`hotspot.mode`, `hotspot.name`, `hotspot.password`)
default safely, and older versions ignore them. The Wi-Fi app, Phone Setup
and saved networks are unchanged. A board whose Wi-Fi chip has no
access point mode shows *Not available* and is never opened by itself.

## Validation

`tests/test_hotspot.py`, 56 tests:

- QR codes decoded with OpenCV, including from the rendered screen in both
  themes;
- nmcli parsing;
- the service against a NetworkManager model:
  - scan before access point mode, and never a scan as an access point;
  - the profile's settings;
  - the previous network asked back;
  - open, saved, new-password, wrong-password and hidden joins; existing
    profiles untouched, failed ones deleted, passwords not logged;
  - saved networks retried only without a phone;
  - unavailable chips and a failing hotspot cleaned up;
  - paused under apps, new password, rescan, leftover profile, close;
  - a chip that stops sending: down at once, previous network waited for,
    recorded, never started again (also after a restart), another chance
    with a new driver or kernel, nothing decided without the kernel's count,
    a restart offered when the Wi-Fi did not come back;
  - no scan of ours before the first start unless NetworkManager knows no
    network;
  - nmcli's reason shown instead of its "journalctl" hint;
- the page over real HTTP: escaping, captive redirects, checks, the answer
  before the hand-over, body cap, port fallback;
- the runtime: steering, opening by itself, not over apps or pages, the
  control command, the Wi-Fi page, buttons per state;
- settings and capability masks.

Twenty-two negative controls fail when their protection is removed (recorded in
`CONTINUE.md`). `tests/test_install_setup.py` covers the polkit actions, the
DNS rule and dnsmasq, the launcher capability, uninstall and offline packs.
On a device: H1–H11 in [Validation](../../quality/VALIDATION.md).
