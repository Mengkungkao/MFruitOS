# CONTINUE — current hand-off

Read this first, then [known issues](docs/quality/KNOWN_ISSUES.md). The rules
are in [docs/platform/DEVELOPMENT_RULES.md](docs/platform/DEVELOPMENT_RULES.md).
History: [docs/quality/records/](docs/quality/records/README.md) (the previous
hand-off is preserved verbatim in
[2026-10-01-handoff.md](docs/quality/records/2026-10-01-handoff.md)).

## Session 2026-11-28 — the Fruit Store checks every app each time it opens (committed 7a7cc47, 62aa4bb; version 1.7.0 prepared, uncommitted)

The owner: starting the Fruit Store must always check every app (and apps
added later) for a new version, and the Store's screen should be easier to
use ([ADR 0017](docs/platform/ADR/0017-fruit-store-checks-on-opening.md),
[record](docs/quality/records/2026-11-28-store-checks-on-opening.md)).

| # | Step | Status |
|---|---|---|
| F1 | `GitHubClient.latest_release_tag`: HEAD `github.com/<repo>/releases/latest`, no redirect followed, no API call, not stopped by the API limit | IMPLEMENTED, AUTOMATED; read live for 5 of the owner's repositories from the dev machine |
| F2 | `UpdateService.check(quick=True)` / `_reuse`: the API only for a release the last lookup did not list, a lookup older than the check interval, pre-releases on, or an unclear page; reused results keep their `checked_at` | IMPLEMENTED, AUTOMATED |
| F3 | Store opening: list downloaded again (`force=True`) + `check_updates(quiet=True, quick=True)`, once per visit (not when a page closes), follows `updater.auto_check`; *Check again* | IMPLEMENTED, AUTOMATED |
| F4 | Store list: status heading → Updates (mFruit OS, apps, git checkouts, *Update all (N)* from 2) → Available (**New** from `state/store-seen.json`, first) → On this device; selection kept by app ID; update rows open the page on the update; git *Update now* on the page; Home's Fruit Store badge + subtitle | IMPLEMENTED, AUTOMATED; previews 05, 37, 37a, 37b, 37d, 37e |
| F5 | An install waits behind the update check (`_waits_for_check`), never behind another job; *Update all* leaves out apps to repair | IMPLEMENTED, AUTOMATED (real worker threads, synchronized on events) |
| F6 | Previews/self-test no longer download the Store list or check (they did download the list before) | DONE |
| F7 | Negative controls: 8, each fails without its protection | DONE |
| F8 | On a board: open the Store, see the check, an update, *New*, an install during the check | NOT VERIFIED (not deployed) |

| F9 | Owner: "it doesn't show up new update on device". Cause: pushed as 1.6.2, whose release already existed, so `release.yml` published nothing; .130 (16:14) runs `1.6.2-local20261128002547`, its check worked (online, all apps at their newest: mCode 0.3.0, RadioConnect 0.6.2, AI Chatbot 1.1.1, mDisplay 0.4.1), mFruit OS latest v1.6.2. Version raised to **1.7.0** (`manifest.json`, `mfruitos/__init__.py`, CHANGELOG `## [1.7.0] - 2026-11-28` = release notes); check.sh all passed | DONE (uncommitted) |

Next: the owner commits and pushes 1.7.0. The release workflow then
publishes v1.7.0, which also carries the hotspot setup and its system setup
(polkit, `dnsmasq-base`, DNS rule, port 80), applied on devices by
`mfruit-system-apply`. On a 1.6.2 device: Settings → General → Software
Update → Check now (the 1.6.2 Store does not check on opening), update,
then open the Fruit Store and record F8.

## Session 2026-11-27 — Wi-Fi setup from a hotspot with QR codes (committed as 838d7ae; the board fixes as b904a1c)

The owner: when the device is not on Wi-Fi, it should make its own hotspot,
show a QR code, and a phone should scan, choose and join a network from a
local page ([ADR 0016](docs/platform/ADR/0016-hotspot-wifi-setup.md)).

| # | Step | Status |
|---|---|---|
| H1 | `system/qr.py` (encoder from mCode, `wifi_text`), `Painter.qr`, `qr` icon | IMPLEMENTED, AUTOMATED (decoded with OpenCV, both themes, from the rendered screen) |
| H2 | `system/hotspot.py`: nmcli layer + `HotspotService`. Steps: probe → scan → `mfruit-hotspot` AP profile → page; join a new profile per typed password, deleted on failure, saved profiles never changed; saved networks retried after 5 min without a phone; previous network asked back; leftover profile removed at start | IMPLEMENTED, AUTOMATED (`FakeNmcli` model); profile arguments checked with `nmcli --offline`; probe/parsers run read-only on the dev machine |
| H3 | `system/portal.py`: page on the hotspot address only, port 80 → 8080, captive redirects, checks, answer flushed before the hand-over | IMPLEMENTED, AUTOMATED (real HTTP on 127.0.0.1) |
| H4 | Screen `launcher/ui/screens/hotspot.py` (code 1 join, code 2 page, switches when a phone joins; options: Scan again, New password, Opens by itself), Settings → Wi-Fi row (asks before leaving a network), opens by itself after 120 s offline on Home (`hotspot.mode` `offline`, default), paused under apps/daemon pages, `mfruitctl hotspot`, previews 61–67 | IMPLEMENTED, AUTOMATED |
| H5 | System setup: polkit `wifi.share.protected/open`, `dnsmasq-base`, `/etc/NetworkManager/dnsmasq-shared.d/mfruit-hotspot.conf`, launcher `CAP_NET_BIND_SERVICE` (cleared from children by `system/capabilities.py`), uninstall, offline pack, rehearsal `verify.sh` | IMPLEMENTED, AUTOMATED (installer block tests); not run as root anywhere |
| H6 | Negative controls (9, all fail without their protection): teardown before scanning, failed profile deleted, saved profile not modified, no retry while a phone is on, previous network asked back, SSID escaping, answer before hand-over, no reopening after Back, pause under apps | DONE |
| H7 | Orange Pi Zero 2W .130 (owner deployed `1.6.2-local20261127215658`, system setup applied): hotspot up in ~4 s, visible, WPA2/CCMP, dnsmasq running; **no phone can join** (owner, 5 tries); after mFruit OS's hotspot went down the chip could not rejoin diswifi5G nor start the hotspot again until a restart (5 times) | DEVICE VERIFIED (the failure) |
| H8 | Cause, reproduced with `~/hotspot-exp.sh` (on the board and in the owner's home here): E1, AP started 0.5 s after `nmcli … --rescan yes` (what mFruit OS did) → wpa_supplicant "Reject scan trigger since one is already pending / Failed to initiate AP scan" → 1 s later `WCN Assert in rf_marlin.c line 1016, pri20_offset == NO_OFFSET` → interface stuck in AP, only a restart helps. E2, AP started straight from the connected network → channel check ran, no assert, rejoined in 4 s, but still one `transmit queue 0 timed out`. Owner's phone could not join an E2-style hotspot either (`~/hotspot-phone.sh`, 00:10; its log was lost: board switched off before the write reached the disk) | DEVICE VERIFIED (E1/E2 logs in `~/hotspot-exp/`, `~/hotspot-watch/` on .130); phone part owner-reported |
| H9 | Fix: nmcli's reason instead of its "Hint: journalctl" line on the screen (`nmcli_reason`), full nmcli text in the launcher log | IMPLEMENTED, AUTOMATED |
| H10 | Fix: first start lists NetworkManager's cache (`scan(fresh=False)`), fresh scan only when it knows no network; `tx_timeouts` (sysfs `queues/tx-*/tx_timeout`) read before the AP and in the 3 s station poll → a rise: hotspot down at once, previous network waited for (`-w 45`), chip recorded in `state/hotspot.json` (device, driver + kernel), *Not available* from then on (also after a restart, never opened by itself), another try after a driver/kernel change; previous network not back → *The Wi-Fi did not come back: restart the device*, select → confirm → `power_shutdown(reboot=True)`; Wi-Fi page row *Not available on this device*; preview 68 | IMPLEMENTED, AUTOMATED (56 tests; 12 new negative controls + the 9 earlier + 1 for H9, all fail without their protection) |
| H11 | Test fix: two portal tests raced the hand-over (assertion before the server thread called `on_connect`; failed once in a full run) → wait on an event | DONE (15 runs OK) |
| H12 | On .130 (deployed `1.6.2-local20261128002547`): `~/hotspot-h11.sh` = `mfruitctl hotspot start` → up 00:26:46, stall seen 00:26:49, down, diswifi5G back 00:26:51.98, no assert, `state/hotspot.json` written; after a launcher restart `available: false`, nothing started ([record](docs/quality/records/2026-11-28-hotspot-orange-pi.md)) | DEVICE VERIFIED (without the screen and without a phone) |
| H13 | The same from the screen by hand; the restart offer on a board; Pi Zero 2 W (brcmfmac); iPhone/Android captive behaviour | NOT VERIFIED |

Next: on .130 Hotspot Setup now says *Not available* (recorded chip; delete
`~/.whisplay-os/state/hotspot.json` there to try once more). The hotspot
itself still needs a board whose chip serves one (Pi Zero 2 W). `.130` keeps `/var/log` in RAM: test scripts there save `journalctl` to `~`
before any restart and restart with `sudo -n /usr/bin/systemctl reboot` (the
only reboot sudoers allows without a password). The owner commits and decides
when to release.

## Session 2026-10-22 (night) — mDisplay in the Fruit Store (uncommitted; the owner commits)

The owner built **mDisplay** (`~/mDisplay`, own repository and hand-off) and
asked to add it to the Fruit Store. v0.1.0 on GitHub had been made by hand
without a package (the app's release workflow had stopped on a pasted file);
0.1.1, the same app, was released by its workflow with
`mdisplay-0.1.1.tar.gz` + `SHA256SUMS`.

| # | Step | Status |
|---|---|---|
| S1 | `config/catalog.json`: native entry `mdisplay` 0.1.1 (`ref` ca64e44, release asset, SHA-256 b5765e6e…0501), `system_packages` libsdl2-2.0-0, python3-numpy, python3-pil; description says it needs a desktop on HDMI (no requirement name exists for that) | DONE |
| S2 | Download checked against SHA256SUMS and GitHub's digest; manifest 0.1.1, min OS 1.4.0; `check-app.py` on the unpacked package; installed and uninstalled through `UpdateService.install_catalog` in a scratch home (verified, install.sh + test.sh passed); `catalog-sync.py --dry-run`: "mdisplay: 0.1.1 is the newest release" | DONE (dev machine) |
| S3 | On a board: Store shows mDisplay, *Needs setup first*, `setup-app.sh mdisplay`, install, launch | NOT VERIFIED |

Next: commit and push (devices see the entry next time the Store opens).

## Session 2026-10-22 (evening) — Test microphone in Settings (uncommitted; the owner commits)

The owner asked for a microphone test in Settings after opi2w's microphone
failed three ways in one afternoon with nothing on the device saying so
(leftover recorder holding it, KI-21; Whisplay card missing after a boot and
I2C bus errors from a PiSugar 3, KI-22; RadioConnect recording one channel,
fixed in RadioConnect 0.6.2).

| # | Step | Status |
|---|---|---|
| T1 | `mfruitos/system/diagnostics.py`: `find_microphone` (Whisplay card first; *Whisplay sound card missing* when the driver is installed and its card is not there, instead of passing on another card), stereo recording at 48 kHz, per-channel levels and verdict (`MIC_QUIET_DB` -30, `MIC_DEAD_DB` -80), `mic_holder` (who has `/dev/snd/pcmC<N>D0c` open), `check_microphone` (Diagnostics row), `record_microphone`, `play_recording` | IMPLEMENTED, AUTOMATED |
| T2 | `MicTestScreen` (Settings → Audio and Diagnostics → Test microphone): speak 3 s, played back, Left/Right bars, advice; select tests again; no playback after the user left; footer offers only what a press does; `mic` icon; previews 52b–52d | IMPLEMENTED, AUTOMATED (`tests/test_mic_test.py`, 18; negative controls: no missing-card rule, one channel, no left-screen guard each fail their test) |
| T3 | On a board | NOT VERIFIED (not deployed) |

## Session 2026-10-22 (later) — RadioConnect's mic recorded nothing on opi2w

An AI Chatbot `sox` recorder outlived the app (4-click exit in the same second
as a quick press) and held the Whisplay capture device; RadioConnect's
`arecord` got "Device or resource busy" and recorded 0 bytes per press. Fixed
in the apps and pushed for release: AI Chatbot 1.1.1 kills recorders on exit
(`src/device/audio.ts`, `scripts/test-recorder-exit.js`); RadioConnect 0.6.1
reports a busy mic and reopens the card on the next press (its CONTINUE.md
M1). The orphan was killed on the board by hand. The platform gap is KI-21;
the owner chose to leave the platform as it is.

## Session 2026-10-22 — new Orange Pi found no radio to pair with (1.6.2, uncommitted)

The owner installed a new Orange Pi (`opi2w`, `ssh orangepi@192.168.0.248`,
same image as the old one: same machine-id) and could not pair it with the
old one (`orangepi@192.168.0.130`)
([record](docs/quality/records/2026-10-22-radio-module-settings.md), KI-20).

| # | Step | Status |
|---|---|---|
| M1 | Cause: the old board's module was on factory settings (868 MHz, transparent; register dump), its `radio.json` said 920 MHz; nothing compared the module with the record. Why it lost its settings: unknown (swap or reset; no code writes it) | FOUND (dumps run by the owner with sudo) |
| M2 | Boot check: `python3 -m mfruitos.hosts.lora ensure` in `mfruit-radio-setup.service`, every boot, as the user, before whisplay-daemon; all readable registers (`sx126x.differences`); `module.json` + readiness; `setup-radio.sh` always compares the module, `record` for the next boot; `install.sh` system setup installs the unit where `radio.json` exists; full read-back in `provision`; no root bytecode from the radio setup (KI-15) | IMPLEMENTED, AUTOMATED (negative controls; check.sh green, 763); version 1.6.2, CHANGELOG, ADR 0007 amendment, Installation |
| M3 | Boards | Old board: `try-boot-check.sh` run; at boot the check found 868 MHz/transparent and restored 920 MHz before whisplay-daemon (`module.json` `restored`); the boards then paired both ways (16:29:46, -32 dBm). DEVICE VERIFIED. Its unit runs `~/mfruit-radio-fix` until 1.6.2 is installed. New board: script NOT run (old one-time unit, root-owned bytecode still there) |

Next (owner): commit and push (1.6.2 = release). Then on each board update to
1.6.2 from the screen; the old board first needs the one-time
`bash ~/.whisplay-os/system/current/scripts/install.sh --system-only` (it has
no `mfruit-system-apply` yet), which also points its unit at `system/current`;
on the new board the System update's system setup installs the boot check.
Then `rm -rf ~/mfruit-radio-fix` on both. Consider giving each board its own
`/etc/machine-id` (`sudo rm /etc/machine-id && sudo systemd-machine-id-setup`).

## Session 2026-10-13 — Settings → Wi-Fi shown twice (1.6.1, uncommitted)

The owner: on both boards *Choose a network…* opened a second copy of the
Wi-Fi settings instead of the networks
([record](docs/quality/records/2026-10-13-wifi-chooser.md)).

| # | Step | Status |
|---|---|---|
| W1 | Wi-Fi app 1.2.0: started by mFruit OS (`MFRUIT_HOME`) it opens on the network list; Back, Esc, 4× and a successful connection return to Settings → Wi-Fi; on its own it keeps its menu. Same change in `~/ConnectWifi` (uncommitted, 144 tests) | IMPLEMENTED, AUTOMATED (negative controls), DEVICE VERIFIED on both boards with `mfruitctl key` |
| W2 | Bundled apps follow the OS: `updater/bundled.py`, `ScreenServices.update_bundled_apps` (start-up and update timer; once per version; not while open; not GitHub copies or after a roll back from that version) | IMPLEMENTED, AUTOMATED, DEVICE VERIFIED on the Orange Pi (launcher start, 1.1.0 → 1.2.0, hidden kept) |
| W3 | Settings → Wi-Fi reads the network again when the Wi-Fi app closes | IMPLEMENTED, AUTOMATED; not checked on a board (needs joining another network) |
| W4 | Boards | Pi Zero: **1.6.0 release** kept (system setup applied by the owner), Wi-Fi 1.2.0. Orange Pi: `1.6.1-local` build (reports 1.6.1: a 1.6.1 release is not offered there, only later ones), Wi-Fi 1.2.0 |

Next: commit and push when the owner asks (manifest 1.6.1 + CHANGELOG
section = release; the Pi Zero then updates from its screen, and its system
setup follows); commit the ConnectWifi change in `~/ConnectWifi` too. If the
release differs from this tree, reinstall the Orange Pi from the release.

## Session 2026-10-12 (evening) — the system setup follows System updates (1.6.0)

The owner: what still needed a computer after 1.5.x (the parts `install.sh`
sets up as root) must update from the device too, and which device lacked
what ([ADR 0015](docs/platform/ADR/0015-system-setup-from-releases.md),
[record](docs/quality/records/2026-10-12-system-setup.md)).

| # | Step | Status |
|---|---|---|
| S1 | `install.sh --check-system` (read-only diff) and `--system-only` (system setup only, only what differs, only changed services restart; as root with `--user`, never runs the user's Python); one owner of the system setup stays `install.sh` | IMPLEMENTED, AUTOMATED |
| S2 | `mfruit-system-apply.service` + `scripts/mfruit-system-apply` (root): version from the user's files only, release from root's `/etc/mfruit-os/system.conf` repository, SHA-256, safe unpack, `install.sh --system-only`; sudoers `systemctl start mfruit-system-apply.service` | IMPLEMENTED, AUTOMATED (fake GitHub) |
| S3 | Launcher: once per version after a confirmed System update; Settings → General → Software Update → System setup; `mfruitctl system-setup [check|apply]` | IMPLEMENTED, AUTOMATED |
| S4 | Driver installer writes `~/.whisplay-daemon` as the user | IMPLEMENTED, AUTOMATED |
| S5 | Release v1.6.0 | DONE by `release.yml`; the service's download/checksum/unpack checked against it from the dev machine |
| S6 | Boards | Pi Zero (still 1.4.0): `--check-system` from the 1.6.0 package: everything matches except the three new service files (and sudoers/polkit, unreadable without root). Orange Pi: offline, unchecked. One-time `--system-only` NOT yet run on either |

Next: on each board, once (asks for the owner's password; add the options it
was installed with): `bash ~/.whisplay-os/system/current/scripts/install.sh
--system-only` after updating to 1.6.0 from the screen; then
`mfruitctl system-setup` should say applied for 1.6.0, and later System
updates apply it by themselves. Run the rehearsal on the Orange Pi
(`tests/fresh_install/rehearse.sh`, new system setup checks in `verify.sh`).

## Session 2026-10-12 (later) — new software from the Fruit Store, without a computer

The owner: every device must get new software and updates from the Fruit
Store alone; the Orange Pi had AI Chatbot 1.0.2 and was not offered 1.1.0
([ADR 0014](docs/platform/ADR/0014-releases-and-catalogue-follow.md),
[record](docs/quality/records/2026-10-12-store-updates.md)).

| # | Step | Status |
|---|---|---|
| U1 | Cause: no release existed (1.1.0 never tagged; RadioConnect and mFruit OS never released); pins edited by hand | FIXED: `release.yml` in ai-chatbot, RadioConnect, MFruitOS publishes each new manifest version after its tests; `scripts/catalog-sync.py` (hourly) moves the owner's pins after checking SHA-256, manifest and OS version |
| U2 | Releases | DONE: AI Chatbot 1.1.0, RadioConnect 0.6.0, mFruit OS 1.5.0, 1.5.1, 1.5.2, 1.5.3; catalogue pins moved by the sync |
| U3 | Found while testing on the Orange Pi and fixed (each with a failing-without test): Store row "Installed" beside an available update (1.5.1); rate-limited check waited 12 h (1.5.2); System update offered the running version (1.5.3); packages over the 100 MB download limit are neither built nor pinned | IMPLEMENTED, AUTOMATED (713) |
| U4 | Orange Pi, from its screens: AI Chatbot 1.0.2 → 1.1.0 (verified, `.env` kept), mFruit OS 1.4.0-local → 1.5.1 → 1.5.3 (verified, boot guard confirmed) | DEVICE VERIFIED |
| U5 | Pi Zero OS update | NOT VERIFIED: its Wi-Fi dropped every SSH session; offered 1.5.3 on its screen after *Check now* |

Next: update the Pi Zero from its screen (Settings > General > Software
Update > Check now > Update now); bump `manifest.json` versions to publish
(no tags by hand); never poll the GitHub API from this network in loops
(60 calls/hour shared with the boards; use `github.com/<repo>/releases/latest`).

## Session 2026-10-12 — PiSugar 2 moved to the Orange Pi: no battery shown

The owner moved the PiSugar 2 to the Orange Pi Zero 2W and asked for the
battery to show there, and for the PiSugar on the pin-map page
([record](docs/quality/records/2026-10-12-pisugar-orange-pi.md)).

| # | Step | Status |
|---|---|---|
| P1 | Cause: the power service only looked on I2C bus 1; on the Orange Pi Zero 2W that is HDMI, the header is bus 2. Fix: header bus from the device tree (`i2c1`), tried when the configured bus has no board, found bus saved (the shutdown hook reads it) | IMPLEMENTED, AUTOMATED (negative controls), DEVICE VERIFIED on the Orange Pi: found on bus 2, 84% in the status bar. Uncommitted |
| P2 | PiSugar 2 clock answering while its battery chip does not (seen at 00:05 on the Orange Pi, and on the Pi Zero since 2026-10-10): "PiSugar 2: no reading" with what to check, re-checked every 30 s | IMPLEMENTED, AUTOMATED. NOT VERIFIED on a device (the chip answered by the time the code ran); cause of the silence unknown (KI-13) |
| P3 | Pin-map page: both boards, a PiSugar 2 section | DONE (artifact, private) |

Next: set the PiSugar 2's LED count on the Orange Pi (`mfruitctl power set
model pisugar2-4led` or `-2led`) once the owner checks the board; commit when
asked.

## Session 2026-10-11 — AI Chatbot face: lip sync and a livelier cat (ai-chatbot repo)

The owner asked, on the Pi Zero 2 W, for the chatbot's face to be cooler and
livelier: mouth moving while it talks, not while it listens. Work is in
`~/ai-chatbot` (uncommitted); details and measurements in the
[record](docs/quality/records/2026-10-11-ai-chatbot-face.md).

| # | Step | Status |
|---|---|---|
| F1 | Mouth driven by the voice actually playing: Node works out each clip's openness envelope (`speech-envelope.ts`), `playAudioData` announces start (with `at`) / envelope / end, the UI's `FaceAnimator` follows it; shut between words and always while listening | IMPLEMENTED, AUTOMATED (14 Python + 16 Node checks, negative controls), DEVICE VERIFIED on the Pi Zero in the app framebuffer: real replies lead the voice 50-60 ms, shut in silence, listening keeps it shut. NOT VERIFIED on the LCD panel itself |
| F2 | Livelier face: listening tilt + wider eyes, thinking looks up, glances, curious tilts, quick/double/slow blinks, head lift on loud syllables | IMPLEMENTED, AUTOMATED (bounds, caches, whisker clearance); seen in framebuffer captures |
| F3 | AI Chatbot 1.1.0 sideloaded on the Pi Zero (previous 1.0.1, the owner's earlier rollback target); left open | DONE. Not released: no tag, Fruit Store still pins 1.0.2; Orange Pi not updated |

Next: the owner looks at the panel and holds a conversation; adjust
`WHISPLAY_FACE_SYNC_MS` (default 80) if the mouth looks early or late; commit,
tag `v1.1.0` and move the catalogue pin when the owner asks.

## Session 2026-10-10 (evening) — other distributions: Ubuntu, Orange Pi Ubuntu, Ubuntu for Raspberry Pi

The owner asked to test and debug everything so far and make sure installing
works on Ubuntu, Orange Pi Ubuntu and Ubuntu for Raspberry Pi. No Ubuntu
Raspberry Pi board exists here: those parts are container and simulated-board
evidence only (KI-17).

| # | Step | Status |
|---|---|---|
| X1 | Matrix: full `check.sh` and RadioConnect's suite as a normal user in Ubuntu 22.04/24.04 and Debian 11/12/13 arm64 roots (new `tests/distro/run.sh`, no root/Docker) | DONE before the fixes: Ubuntu 22.04, 24.04, Debian 13 green (658); Debian 12's real-daemon teardown needed `pkill` (procps, missing in the container only); Debian 11 failed (below). Rerun after the fixes: see the record |
| X2 | Bugs found and fixed (all with regression tests and negative controls, uncommitted): daemon unit named a missing `gpio` group (Ubuntu for Pi: 216/GROUP, no display); sound card build had no `make`/`gcc` and did not compile on 6.8-6.11 kernels (KCFLAGS mapping, KI-19); Wi-Fi polkit rule ignored by polkit 0.105 (now also `.pkla`, plus a session-less check); runtime `float \| None` broke Python 3.9 (check.sh guard); Pillow 9.0 now required and checked; failed first install claimed a restore and left a self-loop; 32-bit userland got the 64-bit phone tool; `config.txt` appends now go into `[all]`; uninstall deletes code only where mFruit OS code is; RadioConnect: too-old libcodec2 (0.9) crashed `available()`, a font-dependent test | DONE in the source; check.sh green (674) on the dev machine |
| X3 | Simulated Raspberry Pi on Ubuntu 24.04 (fake device tree, Ubuntu's real config.txt): `drivers/whisplay/install.sh` as root | DONE: packages, SPI kept, module built for 6.8.0-1065-raspi, overlay, ALSA config, `[all]` lines, unit groups `audio video i2c input dialout`. NOT on a board |
| X4 | Netplan: Ubuntu Server's Wi-Fi is unmanaged for NetworkManager (netplan writes NM_UNMANAGED=1), so SSH is safe but Settings > Wi-Fi cannot change it | DOCUMENTED + detected by install.sh and setup-device.sh; hand-over steps checked with `netplan generate` only |
| X5 | Boards and rehearsal after the fixes | DONE: Orange Pi (Ubuntu 22.04) full suite 674 OK, preflight passes; Docker fresh offline install on the Orange Pi (`rehearse.sh --suite`): 55 checks, 0 failed, 4 real-daemon modules OK; Pi Zero preflight passes, suite found a test reaching `raspi-config` (fixed, 22 driver tests then OK there). Files-only installs on both boards (backups in `~/mfruit-backups/*-before-distro-fixes/`), launcher restarted via sudoers; RadioConnect reopened |
| X6 | KI-16 (found while deploying): a Keep-running or adopted app that exits stayed "running" | FIXED + DEVICE VERIFIED on both boards (cleared in 0.8-1.1 s without reload; `tests/device/keep_running_exit.py`) |
| X7 | 32-bit: Debian 13 armhf root on this host (64-bit kernel, 32-bit userland, like 32-bit Raspberry Pi OS) | DONE: full suite, RadioConnect suite, files-only install; the old phone-setup choice (aarch64) could not start there, the fixed one (armv7) runs. `tests/distro/run.sh` takes `MFRUIT_DISTRO_ARCH=armhf` |
| X8 | Final matrix on the final tree | DONE: mFruit OS 681 tests green on Ubuntu 22.04/24.04, Debian 12/13, Debian 13 armhf and Debian 11 (Python 3.9 + Pillow 9.0.1); RadioConnect 716 on all but armhf, where a pre-existing test race failed once (fixed: wait on the counter, not a fixed sleep) |

## Session 2026-10-10 (later) — battery shown as charging; RadioConnect listen before talk

The owner reported that RadioConnect sometimes shows the battery charging with
no charger, and asked for listen before talk on the devices.

| # | Step | Status |
|---|---|---|
| C1 | Battery "charging" on battery. RadioConnect only shows the PiSugar socket's `battery_charging`, which `mfruit-power.service` decided for the Pi Zero's PiSugar 2 (no power sensing) with PiSugar's sample-to-sample voltage rule. Noise and load recovery fired it, and each false "charging" also cancelled the low-battery countdown | FIXED, uncommitted: `mfruitos/power/charging.py` (0.1 V step, or three rising minute averages); `ChargingJudgementTests` 5 tests, negative control 4 of 5 fail on the old rule; check.sh green (655). ADR 0012 amended, KI-13, CHANGELOG, [record](docs/quality/records/2026-10-10-battery-charging-judgement.md). NOT VERIFIED on the PiSugar 2: the Pi Zero was unreachable all session |
| C3 | RadioConnect status bar: radios in range instead of signal bars | DONE in `~/RadioConnect` (row U4), on the Orange Pi. Found while deploying: KI-16, a just-exited app can stay "running" in the launcher (install refused, backlight held) until `mfruitctl reload`; recorded, not fixed |
| C4 | SDK 1.5.0: `Row.mark`, a status light after a list row's label (for RadioConnect's in-range light after each name) | DONE, uncommitted: `mfruitos/sdk/ui/chrome.py`, 3 tests in `tests/test_sdk.py`, synced into the template and RadioConnect; SDK.md version row, CHANGELOG; check.sh green (658). Messenger, WalkieTalkie, ConnectWifi, the AI Chatbot and the dashboard stay on 1.4.0 (compatible; reported stale by check-app until synced) |
| C2 | Listen before talk in RadioConnect 0.6.0 | DONE in `~/RadioConnect` (uncommitted; its `CONTINUE.md` row L2): 699 tests; Orange Pi runs the 0.6.0 sideload. Its module does not answer the channel-level query, so it listens to heard traffic only. Not yet in the Fruit Store list |

Devices at 17:26: the owner's install put this work on the Pi Zero
(`1.4.0-local20261010170726`), but since its 17:04 boot **nothing answers on
its I2C bus 1** (a read-only scan found no device, not even the PiSugar's
clock), so the power service reports "no PiSugar battery board found". It
answered at 14:31. Either the PiSugar is off the board or its battery is flat
and the board unpowered. RadioConnect 0.6.0 now runs on both boards.

Next (owner):
1. On each board, the system part: `bash ~/MFruitOS/scripts/install.sh` as your
   normal user (it asks for the sudo password): units with existing groups, the
   polkit `.pkla` on Ubuntu 22.04, build tools. It restarts the daemon once (the
   unit's groups changed), closing open apps.
2. Ubuntu for Raspberry Pi on a real Pi Zero 2 W (KI-17): install, reboot, the
   validation checklists; Wi-Fi hand-over if Ubuntu Server
   (docs/platform/INSTALLATION.md#ubuntu-server-wi-fi-and-netplan).
3. Reattach or charge the Pi Zero's PiSugar (not on I2C since 17:04), then
   check Settings → Battery on battery and on the charger.
4. RadioConnect 0.6.0 with today's three fixes on both boards; two radios
   contending (hold talk on one) is the real listen-before-talk check.
5. Commit and push both repos, then pin RadioConnect 0.6.0 in `config/catalog.json`;
   report KI-19 to PiSugar.

## Session 2026-10-10 — own power management, rename to mFruit OS, phone Wi-Fi setup

The user asked: (1) go through PiSugar's pisugar-power-manager-rs and create
mFruit OS's own power management; (2) rename "MFruit OS" to "mFruit OS"
everywhere; (3) read PiSugar's sugar-wifi-conf, understand its config and
install it to mFruit OS. Baseline before any change: check.sh green, 521 tests.

| # | Step | Status |
|---|---|---|
| N1 | Rename in this repo: brand word `MFruit` -> `mFruit` (841 occurrences, 177 files; upstream driver files untouched), logo letter `m`, README screenshots re-rendered | DONE, check.sh green (521) |
| P1 | `mfruitos/hosts/pisugar/` chip drivers (stdlib I2C) + register-level fakes | DONE (31 tests) |
| P2 | `mfruitos/power/` service: config (+ PiSugar config import), policies, JSON API + PiSugar socket, shutdown hook `scripts/mfruit-power-off` | DONE (39 + 4 tests; contract test with the bundled daemon's own PiSugar client) |
| P3 | Launcher: `PowerLink`, status bar from events, Settings > Battery, low-battery countdown, power menu, board button actions, `mfruitctl power` | DONE (15 tests; preview screens 56-59) |
| P4 | install/uninstall: `mfruit-power.service`, shutdown hook, sudoers, PiSugar services disabled/restored, `--no-power`; docs: ADR 0012, Architecture, Host API, Configuration, Installation, Security, Directory structure, Testing, Validation checklist P1–P8, KI-13, CHANGELOG, record | DONE (check.sh green); fresh-install rehearsal expectations added but the rehearsal NOT run |
| N2 | Rename in the user's app repos, local and uncommitted: ai-chatbot (119), RadioConnect (210), Messenger (128), WalkieTalkie (137), ConnectWifi (80), whisplay-crypto-dashboard (108) | DONE: RadioConnect and the template stay byte-identical to the SDK and app contract; tests pass: RadioConnect 680, Messenger 189, WalkieTalkie 647, ConnectWifi 137, dashboard 86, chatbot Python 10 (its image test needs cairosvg, missing here before and after; no TS/JS changed). Devices show the new name in apps only after new releases |
| W1 | Phone Wi-Fi setup: PiSugar sugar-wifi-conf v2.3.0 pinned (SHA-256), installer/offline pack, mFruit config + key, `WifiSetupService` (on demand, as the user, Bluetooth restored, paused for BT pairing), Settings > Wi-Fi from phone, `mfruitctl wifi-setup`, ADR 0013 + docs | DONE: check.sh green, 643 tests |
| W2 | Found on the Orange Pi: PiSugar's v2.3.0 build needs glibc 2.39 (KI-14) → pin v2.3.0 and v2.2.3, install the newest that runs (glibc check) | DONE, tests updated |
| D1 | Orange Pi (Pi Zero offline all day): build `1.4.0-local20261010122215` via `install.sh --no-service` + sudoers launcher restart; backup `~/mfruit-backups/20261010-030735-before-power-wifisetup/` | DONE: full suite on the board 644 OK (Python 3.10, Pillow 9.0.1), dev machine check.sh 644 OK; power service by hand (no PiSugar, no i2c group → reason shown, retries, PiSugar socket, launcher link, update watch); phone setup v2.2.3 end to end over BLE from the dev machine (info, commands, wrong key refused twice, no password in the log, Bluetooth restored, paused for Bluetooth settings). Left clean: power service stopped (unit not installed), phone setup off. Records: [power](docs/quality/records/2026-10-10-power-management.md), [phone setup](docs/quality/records/2026-10-10-phone-wifi-setup.md) |

| U1 | Owner: merge `~/MFruitOS-candidate` into one synced folder; move Wi-Fi from phone into Settings > Wi-Fi as **Phone Setup** | DONE: Settings > Wi-Fi opens the Wi-Fi page (Choose a network…, Phone Setup); Orange Pi `~/MFruitOS` fast-forwarded to `30d9ec4` and mirrored from this tree (same `git status`/diff/untracked hashes), candidate folder removed; `scripts/deploy.sh <host> [--sync-only]` keeps it that way. The owner's own full install (12:36) put `mfruit-power.service` on the Orange Pi; its update watch was broken under systemd, fixed and verified there. KI-15 recorded (root-owned bytecode stops install.sh; not fixed) |

| U2 | Pi Zero 2 W: Wi-Fi range short (owner's report); no `/dev/i2c-1` | Wi-Fi: ASSESSED only. The signal fell from −69 to −92 dBm during the check, with no undervoltage, driver errors or disconnects. The Pi is 2.4 GHz only. Owner to A/B test the HAT, battery and enclosure near the antenna, and optionally switch Wi-Fi power save off. I2C: FIXED in source and AUTOMATED. The installer loads `i2c-dev` now and at boot, and the error message names it (record). DEVICE VERIFIED after the owner's install (`1.4.0-local20261010143048`): `/dev/i2c-1` present, and the service found a **PiSugar 2** (38 %, 3.85 V, charging) and set its clock. KI-13 narrowed. Next: P2–P8 on that PiSugar 2. The current reads −0.39 A while charging, so its sign needs checking on battery. The PiSugar 2 under the board is also a Wi-Fi suspect |

Next for this work (needs the owner):
1. On a board with a PiSugar (and sudo): `bash scripts/install.sh` installs
   `mfruit-power.service`, the shutdown hook and the sudoers line; then the
   power checklist P1–P8 and the phone checklist W1–W6
   ([Validation](docs/quality/VALIDATION.md)). The Orange Pi still needs that
   install for the power unit (its user is not in the `i2c` group; the unit
   adds the group itself).
2. Try Wi-Fi from a phone with the PiSugar app (W2–W4).
3. Commit and push: this repo and the six renamed app repos (all local,
   uncommitted). Apps show the new name on devices only after new releases.
4. KI-14: ask PiSugar to build sugar-wifi-conf v2.3.0 against an older glibc.

Decisions taken without the user (autonomous session; revisit if wrong):
identifiers stay (`MFruitOS` repo/folders/URLs, `mfruitos`, `mfruit-os`,
`MFRUIT_*`); historical records renamed too; the power manager is an
independent MIT implementation (PiSugar's code is GPL v3); safe shutdown on at
5 % by default; sugar-wifi-conf runs only on demand as the user, never as a
root service.

## Session 2026-10-02/03 — constitution, docs architecture, CI, fixes, Pi install

The user supplied the project constitution, target architecture and
documentation tree, then asked to continue for two hours and to install and
test on the Raspberry Pi. The user committed and pushed the first half
(`15fec1c`, `f15afe5`); everything below that is still uncommitted.

| # | Checkpoint | Status |
|---|---|---|
| 0 | Baseline full suite (dev machine) | AUTOMATED: 348/348, 0 skipped |
| 1 | Launch-window test root cause and fix | DONE: daemon hold→tap race (not mFruit OS); 20/20 dev + 10/10 Pi iterations; negative control fails |
| 2 | Docs restructure into `docs/platform`, `docs/apps`, `docs/quality`; constitution; ADRs; agent entry files | DONE (link check passes) |
| 3 | `scripts/check.sh`, `scripts/check-docs.py`, `.github/workflows/ci.yml` | DONE locally (check.sh green with pinned Whisplay `1066486`); CI NOT VERIFIED until pushed (Python 3.9 job never run: no 3.9 here) |
| 4 | KI-1 sideloaded-folder safety (`verifier.copy_package_dir`) + 6 regression tests (4 installer, 2 verifier) | DONE; all 4 installer tests failed before the fix |
| 5 | KI-6 test keyboard isolation; KI-5 dead settings removed; ADR 0006 proposed for KI-2 | DONE (KI-2 awaits the user's decision) |
| 6 | Pi: backup, full suite, install, live check — final tree | DONE: 357/357 on the Pi; active `1.4.0-local20261002153118`; live launch/exit OK |

| 7 | User report: games ignore the keyboard; installer shows broken apps as installed | DONE: keyboard bridge + Repair; Pi active `1.4.0-local20261002160133`, games verified with `mfruitctl key` ([record](docs/quality/records/2026-10-03-keyboard-bridge-and-repair.md)) |

| 8 | Repair the broken catalogue apps on the Pi | DONE: `mfruitctl catalog` added; dashboard, Messenger, WalkieTalkie installed and launch/exit OK. Incident: a launcher restart killed a running install (KI-9) — **always check `mfruitctl jobs` before restarting** |

Evidence: [2026-10-02 record](docs/quality/records/2026-10-02-baseline-and-launch-window.md).
Pi backup: `~/mfruit-backups/20261002-145215-before-docs-restructure/`; the
previous build `1.4.0-local20260930185444` stays in `system/versions/`.

## Radio work (resumed 2026-10-03) — radio capability + Messenger pairing/SOS (started 2026-10-03)

User decisions: one-time SSH `scripts/setup-radio.sh` (no passwordless root);
band **AU915**; Messenger scope **pairing + SOS** first; **pair once for both**
apps (shared identity/contacts).

| Step | Work | Status |
|---|---|---|
| R1 | `mfruitos/hosts/lora/` — SX126X provisioning (ported from WalkieTalkie), M0/M1 board lines, readiness check | DONE (8 tests) |
| R2 | `mfruitos/sdk/radio/` (SDK 1.3.0) — shared store `~/.whisplay-os/shared/radio/`: `radio.json` (setup), `device.json` (Device ID/name), `keys.json` (WalkieTalkie format), `contacts.json`; crypto moved from WalkieTalkie | DONE (SDK 1.3.0; 11 tests) |
| R3 | `scripts/setup-radio.sh` — packages (libcodec2, serial, cryptography), UART, serial console, getty, dialout, reboot, provision AU915 | DONE (bash -n; not yet run on a device) |
| R4 | catalogue `requires: ["radio"]`; App installer / `mfruitctl catalog` readiness | DONE (installer + CLI; tests) |
| R5 | docs: ADR 0007, Host API, SDK, Installation, Configuration, Security | DONE (ADR 0007 + docs) |
| M1 | Messenger: shared identity, pairing (4-digit code), encrypted text | DONE in Messenger repo (uncommitted): shared identity, pairing, encrypted text; 185 tests pass |
| M2 | Messenger: SOS broadcast until acknowledged, alarm, I'm OK | DONE in Messenger repo (uncommitted): SOS send/receive, alarm, I'm OK, countdown; screens checked as PNG |
| W1 | WalkieTalkie: use the shared store, migrating existing keys (keep old files) | DONE in WalkieTalkie repo (uncommitted): SDK 1.3.0, `app/store/shared_radio.py`, main.py uses shared ID/keys/contacts/radio.json; 643 tests pass (incl. ID/name changes shared) |
| F1 | User report: Messenger "Radio deaf: check M0/M1" | DONE: wrapper `park_dc_low` (LCD DC = radio M1); deployed to the Pi, mode pins 100% transparent at idle; apps' check tolerates frame blips (not deployed) ([record](docs/quality/records/2026-10-03-radio-deaf-dc-line.md)) |
| T1 | Launch-window test failed once in check.sh (hold turned tap moved the daemon selection to gamma) | DONE: re-select beta before each retry; 6/6 runs, check.sh green (401) |
| D1 | Pi: run setup-radio (needs the user's sudo password), deploy, test | PARTLY: new Messenger + WalkieTalkie sideloaded and start with the radio transparent (868 MHz, module as before); `setup-radio.sh` NOT run yet (user's sudo); no over-the-air test |

Facts: both apps carry their own SX126X driver and `provision_radio.py`;
Messenger read `../WalkieTalkie/config.yaml` (breaks under managed installs);
WalkieTalkie Device ID is assigned and stored, Messenger's is crc32(hostname).
Only one radio (the Pi) is reachable, so no over-the-air test between two radios.

## Fruit Store (started 2026-10-03, user request)

User: WiFi Config appeared on the menu (a Sep 30 daemon registration whose
Whisplay example `wifi_config_app.py` no longer exists); add uninstall and
delete (two functions, two confirmations) and turn the App installer into
the **Fruit Store** (install, update, roll back, reset, uninstall, delete).
Then: a new project merging Messenger and WalkieTalkie into one app.

| Step | Work | Status |
|---|---|---|
| S1 | Installer: `uninstall` keeps data (`uninstalled.json`), `delete_data`, `reset_data`; failed reinstall never deletes kept data | DONE (6 tests, negative control) |
| S2 | Registry: `leftovers()`, hide "(removed)" ghosts, daemon app with a missing script is broken | DONE (3 tests) |
| S3 | Wrapper `mfruit.app.unregister` + client + lifecycle fallback | DONE (3 real-daemon tests, local + upstream 1066486) |
| S4 | Services `uninstall_app`/`delete_app_data`/`reset_app`; Fruit Store screens (`store.py`); Settings > Apps uninstall uses the same flow; `mfruitctl uninstall/delete/reset/rollback` | DONE (9 store + ctl tests) |
| S5 | Docs, check.sh, deploy to Pi, uninstall WiFi Config there | DONE: check.sh 422 OK; WiFi Config uninstalled + data deleted on the Pi through the Fruit Store ([record](docs/quality/records/2026-10-03-fruit-store.md)) |
| S6 | Fruit Store catalogue: RadioConnect in, Messenger and WalkieTalkie out (user) | DONE: native catalogue entries (`"native": true`, pinned `ref` 959354d + SHA-256, `version` 0.4.0); installed from the catalogue on the Pi (fresh OS image, hostname now pizero2w: no UART yet, so radio offline until setup-radio.sh) and reinstalled over the sideloaded copy on the Orange Pi (verified=True, data kept); check.sh 427 + new tests |
| P1 | New project **RadioConnect** (`/home/meng/RadioConnect`): Messenger + WalkieTalkie in one app (user: WalkieTalkie v3 + SOS protocol; keep the old apps) | R0, R1 (Chats), L1 (standalone lifecycle on both devices) DONE; Talk redesign, voice/text delivery ticks, pairing-loss fix and unpairing (0.3.2) on both devices, texts ✓✓ both ways; R2 SOS next — see RadioConnect/CONTINUE.md |

## Whisplay driver in mFruit OS (2026-10-03, user request)

User: replace the external PiSugar/Whisplay driver with an mFruit OS-owned
one; change nothing else; then: installing offline from the GitHub code
copied to an SD card must work too. Canonical:
[docs/WHISPLAY_DRIVER.md](docs/WHISPLAY_DRIVER.md),
[ADR 0008](docs/platform/ADR/0008-bundled-whisplay-driver.md), evidence:
[record](docs/quality/records/2026-10-03-bundled-whisplay-driver.md).

| Step | Work | Status |
|---|---|---|
| W1 | `drivers/whisplay/`: 48 upstream files of `c73051e` unmodified (runtime, daemon, sound card), `upstream.sha256`, `UPSTREAM.md` (taken/left out, licences) | DONE; checksums in check.sh |
| W2 | `drivers/whisplay/install.sh` (replaces Whisplay's 7 installers; `--check`, `--rollback`), `uninstall.sh`, `scripts/whisplay-driver-sync.sh` | DONE; detection/boot-config/staged-copy tests |
| W3 | `scripts/install.sh` runs the driver (`--no-driver`), reboot handling; `setup-device.sh --check` reports it; recovery display finds `/usr/local/share/whisplay` | DONE |
| W4 | Tests/CI use the bundled daemon (no Whisplay clone); driver SPI/GPIO tests | DONE: check.sh 461 OK |
| W5 | Offline packs: `scripts/offline.sh`, `scripts/make-offline-pack.sh`; sound card failure no longer fatal | DONE; real pack built on the Orange Pi (207 MB), resolves on an empty system |
| W7 | One-script fresh install: `tests/fresh_install/rehearse.sh` (offline, disposable container on the Orange Pi's Docker); fixed missing DejaVu fonts (daemon pages crashed on a fresh 22.04), Bluetooth packages, reboot prompt/`--reboot`, sound card built in a temp copy | DONE: 47/47 checks + real-daemon tests against the installed driver |
| W8 | Reinstalled boards: Pi Bluetooth rfkill block (Settings lifts it, waits for BlueZ; first install lifts it); Orange Pi Wi-Fi app (provision when the registered folder is gone; re-register a managed app with a stale cwd) | DONE, deployed to both boards (`--no-service` + sudoers restart); Pi fresh driver install all OK |
| R9 | Over-the-air Pi ↔ Orange Pi at 920 MHz (both `setup-radio.sh`): RadioConnect pairing + voice both ways; link test 40/40, 40/40, 20/20 (200 B) with backlight 100%, 0/20 when dimmed (M0 = backlight pin, KI-11); `scripts/radio-link-test.py` | DONE ([record](docs/quality/records/2026-10-04-radio-over-the-air.md)); long range NOT VERIFIED |
| R10 | Background listening (user: a switch in the app): per-app `screen_bright`, backlight hold, control `app.background`, SDK 1.4.0 `background` (ADR 0009); RadioConnect 0.5.0 Settings › Listen in background (in `/home/meng/RadioConnect`, uncommitted) | DONE and DEVICE VERIFIED on the Pi: switch on → leave → text from the Orange Pi received and acknowledged 8 min later in the background (✓✓), reopened the same process, switch off ([record](docs/quality/records/2026-10-04-radio-over-the-air.md)); mFruit OS 483 tests, RadioConnect 680 |
| R11 | RadioConnect Store install failed on the fresh Pi (`meng@192.168.0.33`, hostname pizero): its install.sh exits "needs: serial" (no python3-serial, no UART), rolled back cleanly | IMPLEMENTED: `install.sh --radio/--no-radio` (asks by default) runs `setup-radio.sh --no-reboot`; exit 3 joins the install reboot. `--check --no-reboot` run on the Pi (exit 3 as expected); full `install.sh --radio` NOT VERIFIED on a device (needs the user's sudo) |
| R12 | Fruit Store finds new apps without an OS update (user; ai-chatbot missing on a fresh OS): online `config/catalog.json` from `system.repository` HEAD, `updater.online_catalog`, per-entry validation and `min_os_version` (ADR 0010) | IMPLEMENTED, AUTOMATED (check.sh 493), deployed to the Pi (`1.4.0-local20261005103400`) and checked with a simulated entry ([record](docs/quality/records/2026-10-05-online-catalogue.md)). ai-chatbot itself still needs packaging (Node build; no install.sh) before it can be listed |
| R13 | `install.sh --radio` finishes by itself (user): next-boot `mfruit-radio-setup.service` writes the module settings (`python3 -m mfruitos.hosts.lora boot-unit`), radio apps queued in `state/pending-installs.json` and installed by the launcher (`updater/autoinstall.py`, `ScreenServices.install_pending_apps`); task lanes are free before their callbacks run | IMPLEMENTED, AUTOMATED (check.sh 507). Pi: queued RadioConnect installed by itself after a launcher restart (verified=True, data kept, progress screenshots); boot unit only `systemd-analyze verify` (installing it needs sudo) — next-boot provisioning NOT VERIFIED. Found KI-12 (uninstall of an adopted running app). Committed `1d18b35` |
| R14 | Fruit Store updates for installed native catalogue apps (`catalog.newer_version`; Store row *Update*, page *Update to X*, `mfruitctl catalog` `update`); RadioConnect pin 0.4.0 → 0.5.0 (`29694c4`, sha256 `8751ab02…`, archive id/version checked) | IMPLEMENTED, AUTOMATED (check.sh 521, negative control). Pi: candidate `1.4.0-local20261005121024`, new Store list loaded → radioconnect installed with update 0.5.0 offered; the update itself NOT run (RadioConnect open on the device). Uncommitted: GitHub `main` serves the old list until pushed (the Pi re-downloads it after 5 min) |
| R15 | AI Chatbot in the Fruit Store (user: prebuilt release, system packages via an mFruit OS installer option, keys copied by the user): ai-chatbot `e6de86e`/`v1.0.0` native package + release workflow (asset sha256 `15de0dd7…`); mFruit OS catalogue field `system_packages` (ADR 0011), `scripts/setup-app.sh`, `install.sh --app ID`, Store *Needs setup first* | IMPLEMENTED, AUTOMATED; release built and published by GitHub Actions. Pi: package accepted by the verifier, install hook reports missing packages, Node download verified; `setup-app.sh --check` lists libsox-fmt-mp3 mpg123 python3-cairosvg. NOT VERIFIED: packages installed (needs the user's sudo), the app installed from the Store and running with a real `.env` ([record](docs/quality/records/2026-10-05-ai-chatbot-store.md)). Committed `8fbf9b4` |
| R16 | AI Chatbot installs from its own release only (user: nothing from PiSugar's whisplay-ai-chatbot): ai-chatbot `57be5b9`/`v1.0.1` keeps the font + emoji zip in `python/` (ASSETS.md), bundles Node.js 20.19.5 in `runtime/`, install.sh downloads nothing, cat faces drawn over the emoji, test.sh checks them; catalogue pin 1.0.1 (`c8ead71c…`), mFruit OS `1b2dafd` | DONE, AUTOMATED (offline Installer lifecycle, check.sh) and DEVICE VERIFIED for install/start/exit: Orange Pi sideload; Pi Zero Store update 1.0.0 → 1.0.1, app started with a dummy `.env` (removed) on the bundled Node, LCD/UI/sound card up, clean exit. NOT VERIFIED: LCD looked at, a conversation with the user's real `.env` (none on the boards) ([record](docs/quality/records/2026-10-05-ai-chatbot-1.0.1.md)) |
| R17 | AI Chatbot on the boards (user: Pi Zero no voice, Orange Pi not listening): causes `.env` (Pi `TTS_SERVER=piper` not installed; OPi `ASR_SERVER=opeai`, `OPENAI_VOICE_MODEL=tt-1-hd`) and an app bug (sox ignores an early SIGINT, kept the mic: "Device or resource busy"). ai-chatbot `364eaa6`/`v1.0.2`: recorder stop escalates until exit, setup problems on the idle screen; `.env` fixed on both boards (backups `.env.backup-20261006`); catalogue pin 1.0.2 (`72b9af93…`) | DONE, AUTOMATED (negative control), DEVICE VERIFIED on both boards: real-sox stop/restart 5 rounds, loopback speaker→mic→ASR 10/10 words. NOT VERIFIED: a button conversation by the user, LCD look of the setup text ([record](docs/quality/records/2026-10-06-ai-chatbot-1.0.2.md)) |
| W6 | Device: changeover / fresh install / checklist D1–D8 | Orange Pi changeover DONE (user ran install.sh 2026-10-03 17:23; D1, D2, lifecycle, D6 verified over SSH). Fresh install, offline install, D3–D5, D7, D8 NOT VERIFIED |

The user plans to wipe the Orange Pi to a fresh image next: its data and the
offline pack are saved on the dev machine in
`~/mfruit-backups/orangepi-20261003-before-wipe/` (restore radio keys from
there if the pairing is wanted). After the reflash: copy the dev machine's SSH
key again (`ssh-copy-id`), then the fresh/offline install test.
Non-root device tests passed on the Orange Pi (record); backup taken in
`~/mfruit-backups/20261003-072228-before-bundled-driver`. Claude Code blocks
using a password typed into the chat, so the user runs the install step.
To finish W6 on the Orange Pi (user, with sudo password):
`cd ~/MFruitOS && bash scripts/install.sh`, then
`bash drivers/whisplay/install.sh --check` and checklist D1–D8. Check
`mfruitctl jobs` first (KI-9). New installs no longer get Whisplay's demo
games (user to decide whether they belong in the Fruit Store).

## Next steps (in order)

0. Whisplay driver W6 above (device install with the user's sudo).
1. User decision: commit and push (CI then runs for the first time; check
   both jobs, especially Python 3.9).
2. User decision on [ADR 0006](docs/platform/ADR/0006-settings-provider-apps.md)
   (KI-2, `settings_provider` manifest field); implement if accepted.
3. Companion app repos must refresh `.claude/rules/mfruit-os-app.md` from
   `docs/apps/APP_CONTRACT.md` (their `check-app.py` reports a difference until
   then). Not done without the user's go-ahead.
4. Physical checks of the installed Pi build (hardware checklist, incl. item 19:
   games with a real keyboard). KI-8 adopted-record clean-up; KI-9 make
   shutdown safe during install jobs. AI Chatbot 1.0.2 with the user's fixed
   `.env` is on both boards: the user tries a conversation (button).
5. Backlog: KI-4 `persist` validation (compatibility change; decide strictness),
   KI-3 launcher/SDK duplication, then host extraction steps 1–2
   ([ADR 0005](docs/platform/ADR/0005-incremental-host-boundary-extraction.md)).

## Standing facts

- Deploy with `bash scripts/deploy.sh <user@host> [--no-service|--sync-only]`:
  the device keeps one folder, `~/MFruitOS`, an exact copy of this checkout
  (the owner's choice, 2026-10-10; `~/MFruitOS-candidate` is gone). The Pi Zero's
  `~/MFruitOS` is a git clone too (at `8b7fc49` on 2026-10-10).

- Raspberry Pi Zero 2 W: `ssh jarvis@192.168.0.33` (key-based; unreachable
  2026-10-03 afternoon); Whisplay at upstream `1066486`; sudoers allows `systemctl restart whisplay-os.service`
  and `whisplay-daemon.service`. Orange Pi not tested this session.
- `~/ai-chatbot/Whisplay` on the dev machine is a copy vendored in the
  ai-chatbot repository, not a Whisplay git checkout.
- Never run two real-daemon test suites at once (they share fake-app clean-up).
- Physical checks remain the user's ([Validation](docs/quality/VALIDATION.md)).

## Pause notes (radio work)

- **Nothing from the radio work is deployed to the Pi, committed, or pushed.**
  MFruitOS tree: `scripts/setup-radio.sh` never run on a device; full
  `check.sh` not rerun since the radio changes (only focused tests).
- **Messenger** (`~/Messenger`, uncommitted): SDK 1.3.0 synced; new
  `messaging/{security,pairing,emergency}.py`, `controls/menus.py`; 185 tests.
  Not run on a board; no two-radio over-the-air test yet; manifest/README/docs
  (docs/EMERGENCY.md) not written; SOS is received only while Messenger is the
  foreground app (platform has no background notifications: add to roadmap).
- **WalkieTalkie** (`~/WalkieTalkie`, uncommitted): W1 done 2026-10-03 —
  `app/store/shared_radio.py` + `main.py`; factory reset now also unpairs in
  Messenger (shared keys). W1b done: a Device ID or name changed in
  WalkieTalkie (Settings, or the pairing clash move) is written to the shared
  `device.json` (`shared_radio.save_identity`); 643 tests pass, negative
  control: the two ID-change tests fail without it.
- `check.sh` re-run after the radio work: green (401 tests). Still to do: README/INSTALL docs for
  Messenger; catalogue refs for Messenger/WalkieTalkie are pinned to old
  commits (update after the user commits+pushes them); AU915 legality is the
  user's responsibility to confirm.
