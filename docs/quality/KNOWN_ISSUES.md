# Known issues

Open problems with their status, evidence and next step. Status words follow
[Part I §20](../platform/DEVELOPMENT_RULES.md#20-quality-status-language).
Last reviewed **2026-10-02** against `f15afe5` plus that session's working
tree ([record](records/2026-10-02-baseline-and-launch-window.md)); KI-13 to KI-15 added 2026-10-10.

## Open

### KI-2 Application IDs special-cased in platform code

`connectwifi` is hard-coded in `launcher/services.py` (no Opening screen),
`apps/registry.py` (`SETTINGS_APPS`), `launcher/ui/screens/settings.py`,
`launcher/ui/screens/updater.py` and `provision.py`, contrary to Part I §33.
Behavior is correct today; the coupling blocks other Wi-Fi apps. Next: decide
[ADR 0006](../platform/ADR/0006-settings-provider-apps.md) (proposed
`settings_provider` manifest field), then migrate.

### KI-3 Duplicated launcher and SDK implementations

Gesture recognition, theme, fonts, RGB565 conversion and Wi-Fi/battery reads
exist in both `mfruitos/launcher/` / `mfruitos/system/` and `mfruitos/sdk/`.
Next: converge where behavior is identical, honoring SDK compatibility
([ADR 0003](../platform/ADR/0003-vendored-sdk-distribution.md)).

### KI-4 Manifest validation gaps

`persist` is validated only during installation (unsafe entries skipped with
a warning); `branch` and the `app_id` alias are accepted without being part of
the documented contract until 2026-10-02. Next: validate `persist` in
`validate_manifest` with a compatibility note ([Manifest](../apps/MANIFEST.md)).

### KI-7 Daemon desktop can turn a hold into a tap (external)

whisplay-daemon defect, documented as
[Host API fact 8](../platform/HOST_API.md#whisplay-daemon-facts-the-design-depends-on).
With the background wrapper installed (default) the desktop ignores the button
while mFruit OS runs, so users are not affected; tests no longer depend on it.
Report upstream if the desktop path matters to other users.

### KI-8 Adopted record left behind after a repair

Repairing a broken adopted app installs a managed package (which `mfruit-run`
prefers), but the saved original registration in `~/.whisplay-os/adopted/<id>/`
stays. Uninstalling mFruit OS restores that original, broken registration.
Next: retire the adopted record when a managed package replaces it, with a test.

### KI-9 Restarting the launcher interrupts a running install

The install pipeline runs on a worker thread; stopping or restarting
`whisplay-os.service` (or `mfruitctl restart`) during a job kills it, possibly
in the middle of its own rollback. Observed 2026-10-03 on the Pi: a catalogue
install was killed during its smoke test, leaving `apps/<id>/versions/<partial>`,
an empty `data/` and `apps/.work-*`; the registry then showed *Installation
incomplete*. No data was lost (fresh install) and the next install succeeded
after the residue was removed. Next: shutdown waits for or refuses to
interrupt the `jobs` lane (bounded), and start-up removes stale `.work-*`
directories and never-activated fresh installs with empty data. Until then:
check `mfruitctl jobs` before restarting.

### KI-10 Fruit Store tile shows the Settings description

On Home, the Fruit Store tile's subtitle reads "Apps, display, button, LED…":
`HomeScreen._subtitle` (`launcher/ui/screens/home.py`) gives every built-in
entry except the Updater the Settings text. Seen in a screenshot on the
Orange Pi, 2026-10-03. Cosmetic. Next: a subtitle for `os.installer`, with a
test.

### KI-11 Radio deaf while the screen is dimmed (stock LoRa HAT jumpers)

With the SX126X HAT's stock jumpers the radio's M0 is the LCD backlight pin
(header 15). Any brightness below 100% is PWM on that pin and screen-off holds
it high: the module then hears nothing (measured 0/20 at 80% and 15%, 40/40
at 100%: [record](records/2026-10-04-radio-over-the-air.md)). RadioConnect
pins the backlight at 100% while it is open, and mFruit OS dims only while it
is itself on screen, so today's use works. A radio app left running in the
background (Keep running) would miss messages whenever mFruit OS dims or turns
the screen off. Mitigated 2026-10-04: an app can turn on *Keep running* and
*Keep screen bright* (SDK 1.4.0, [ADR 0009](../platform/ADR/0009-app-background-request.md));
RadioConnect 0.5.0 offers this as **Settings → Listen in background**, and
mFruit OS then holds the backlight at 100% while it runs in the background.
Still open: the hardware conflict itself (rewire M0/M1 to free GPIOs), and
the lit screen while listening.

### KI-12 Uninstall does not stop an app the launcher adopted after a restart

Seen on the Pi Zero 2 W, 2026-10-05: RadioConnect was open, the launcher was
restarted (`systemctl restart whisplay-os`), and the app kept running as an
external session with no known pid (`mfruitctl status`: `"source":
"external", "pid": null`). `mfruitctl uninstall radioconnect` then removed the
code while the app kept running from the deleted directory; whisplay-daemon
refused to unregister it ("radioconnect is running") and the Fruit Store showed
it as broken. Stopping the process group and running Uninstall again cleaned
up (data kept). Next: give the external session its process group (the
daemon launched it under `mfruit-run <id>`) so `request_stop`/`force_stop`
work, or refuse Uninstall while an app is running; regression test with an
adopted session.

### KI-13 Power management only partly verified on a PiSugar

The power service, its PiSugar drivers and the power-off shutdown hook
([ADR 0012](../platform/ADR/0012-own-power-management.md)) are tested against
register-level fakes modelled on the boards' published interface
(2026-10-10, [record](records/2026-10-10-power-management.md)). On the Pi
Zero 2 W the service found a PiSugar 2 on I2C bus 1, read a plausible
voltage and level, and set the board's clock (DEVICE VERIFIED, 2026-10-10).
Fixed 2026-10-10: on a board that cannot sense external power, noise and
load changes in the voltage were reported as charging, which also cancelled
the low-battery countdown ([record](records/2026-10-10-battery-charging-judgement.md)).
The 14:31 "charging" reading in the first record came from that same rule,
so the −0.39 A it was read with most likely means discharging.
2026-10-12, the PiSugar 2 moved to the Orange Pi Zero 2W: it was looked for
on bus 1, which is the HDMI port there (fixed: the header's bus now comes from
the device tree, [record](records/2026-10-12-pisugar-orange-pi.md)). On the
right bus its clock (0x32) answers but its battery chip (0x75) gives no
reading, as on the Pi Zero after its 2026-10-10 17:04 boot; the screen now
says so and the service keeps looking. Why the chip is silent is NOT VERIFIED
(battery, switch or contact: needs the board in hand).
Still unknown: the current's sign (NOT VERIFIED on battery), the new charging
judgement's thresholds on a real PiSugar 2, plug and unplug detection, the battery curve fit, the button, the low-battery
shutdown, the board switching off at the end of a power-off, wake alarms,
and everything on a PiSugar 3 (press timing, output switch-off). Next: the
[power checklist](VALIDATION.md#hardware-checklist--power-management) P2–P8
on the Pi Zero's PiSugar 2, then on a PiSugar 3.

### KI-14 PiSugar's sugar-wifi-conf v2.3.0 build needs glibc 2.39

PiSugar's v2.3.0 release binaries (rebuilt 2026-10-09) for aarch64 and armv7
need glibc 2.39; v2.2.3 and earlier need 2.30. On the Orange Pi (Ubuntu
22.04, glibc 2.35) v2.3.0 exits at once ("GLIBC_2.39 not found",
[record](records/2026-10-10-phone-wifi-setup.md)). mFruit OS therefore
installs the newest pinned build that runs (v2.3.0 from glibc 2.39, else
v2.2.3), so Ubuntu 22.04 and Raspberry Pi OS Bookworm get v2.2.3 without
v2.3.0's advertising and SSH-tunnel fixes. Next: report to PiSugar (build
v2.3.0 against an older glibc); pin the fixed release when it exists. Also
open: Wi-Fi from a phone has not been tried with the PiSugar app itself, and
setting a Wi-Fi network over Bluetooth has not been done on a device.

### KI-15 Root-owned bytecode in a build stops the installer

Seen on the Orange Pi, 2026-10-10: the one-time `mfruit-radio-setup.service`
(and `setup-radio.sh`'s `sudo python3 -m mfruitos.hosts.lora provision`) runs
mFruit OS code as root without `PYTHONDONTWRITEBYTECODE`, so Python left
root-owned `__pycache__` folders inside that build. Later `install.sh`, which
deletes all but the two newest local builds as the user, could not remove
them, and under `set -e` the failed delete stopped the installer before its
system steps; `uninstall.sh` deletes the same folders the same way. Recovered
by hand (`sudo rm -rf` of that build). Proposed fix, not made yet: run the root
Python with bytecode writing off; let the installer remove such a build with
sudo after its containment check, or warn and go on.

2026-10-22: seen again on the new Orange Pi (the one-time unit's provisioning
at its first boot) and on both Orange Pis after a register dump run with sudo.
Since then the radio boot check runs as the user and `setup-radio.sh` runs its
root Python with `PYTHONDONTWRITEBYTECODE=1`, so the radio setup no longer
creates such files. Still open: the installer does not cope with ones already
there; remove them once with
`sudo find ~/.whisplay-os/system/versions -name __pycache__ -user root -prune -exec rm -rf {} +`
and `sudo find ~/.whisplay-os/system/versions -name '*.pyc' -user root -delete`.

### KI-16 An app that just exited can stay "running" in the launcher (fixed)

Seen on the Orange Pi (16:32) and the Pi Zero 2 W (17:23), 2026-10-10, with
RadioConnect 0.6.0 and *Keep running* on: after daemon `app.exit.request` the
process ended and the session went to IDLE, but `mfruitctl apps` kept
`"running": true` while the daemon's `app.list` said `false`. Installs were
refused ("RadioConnect is open"), and the backlight stayed held at 100 %
until `mfruitctl reload`. Root cause: the registry reads `app.list` when the
session ends, which can be before the process has gone; for ordinary apps
`_close_app_after_session` refreshes again once the process is gone (fixed
for them on 2026-10-03), but it returned early for apps that may keep
running, so nothing refreshed, and the same for an app adopted after a
launcher restart (session kind `external`). Fix (2026-10-10): for those apps
it now watches the process for up to 10 s without stopping it
(`AppLifecycle.wait_exited`), then refreshes. Tests:
`tests/test_app_close_refresh.py` (negative controls: the old early returns
fail them). DEVICE VERIFIED 2026-10-10 on the Pi Zero 2 W
(`1.4.0-local20261010235737`) and the Orange Pi (`1.4.0-local20261010235849`):
an adopted and a launched RadioConnect with *Keep running*, asked to exit,
were listed as not running 0.8 to 1.1 s later, without a reload.

### KI-17 Ubuntu for Raspberry Pi has not run on a board

mFruit OS's own suite passes on Ubuntu 22.04 and 24.04 userlands, files-only
installs work there, and on a simulated Raspberry Pi running Ubuntu 24.04 the
Whisplay driver installs: packages, `config.txt` lines in `[all]`, the sound
card module built against the 6.8.0-1065-raspi headers, its overlay, ALSA
configuration, and a daemon unit with existing groups only
([record](records/2026-10-10-distro-matrix.md)). Not verified on a board: the
module loading at boot and the codec working, the LCD and button through
`dialout`, `whisplay-daemon` starting, Bluetooth (Ubuntu may need
`pi-bluetooth`), Wi-Fi after handing it to NetworkManager
([netplan steps](../platform/INSTALLATION.md#ubuntu-server-wi-fi-and-netplan)).
Next: a Pi Zero 2 W with Ubuntu Server 24.04, the install and the
[validation checklists](VALIDATION.md).

### KI-18 The sound card module is not rebuilt after a kernel update

`drivers/whisplay/install.sh` builds the Whisplay sound card module for the
running kernel. After a kernel update and reboot (automatic on Ubuntu with
unattended-upgrades, by `apt upgrade` on Raspberry Pi OS) the module is
missing for the new kernel and there is no sound until the installer runs
again; display, button and LED keep working. Documented
([Ubuntu for Raspberry Pi](../platform/INSTALLATION.md#ubuntu-for-raspberry-pi),
[Troubleshooting](TROUBLESHOOTING.md)). Next: rebuild on kernel install (a
DKMS package, or a kernel postinst hook), or have the launcher notice and offer
the rebuild.

### KI-19 Whisplay's sound card source and Linux 6.8 to 6.11

The bundled source (upstream `c73051e`) calls `asoc_substream_to_rtd()` on
kernels before 6.12, but that name was removed in 6.8, so it did not compile
on Ubuntu 24.04's 6.8 kernel. mFruit OS maps the name with kbuild's `KCFLAGS`
on 6.8 to 6.11 (`soundcard_kcflags`, tested); the files stay upstream's. Next:
report to PiSugar (the switch belongs at 6.8, or 6.7 where both names exist).

### KI-20 A LoRa module without its settings went unnoticed (fixed in source)

Seen 2026-10-22: a newly installed Orange Pi found no radio to pair with. The
other board's module was on its factory settings (868 MHz, transparent, no
signal reports) while its `radio.json`, RadioConnect and `setup-radio.sh` all
said 920 MHz; the module had worked at 920 MHz until 2026-10-17. Why it lost
its settings is unknown (no mFruit OS or RadioConnect code writes them outside
provisioning; a swapped or replaced module would look the same). The platform
fault: nothing compared the module with the record after provisioning, and
provisioning compared the frequency only
([record](records/2026-10-22-radio-module-settings.md)). Fixed in source
(1.6.2): every boot compares all readable registers with `radio.json` and
writes them back where they differ, before whisplay-daemon starts, as the user
([Installation](../platform/INSTALLATION.md#the-module-is-checked-at-every-boot),
ADR 0007 amendment); `setup-radio.sh` compares the module itself;
`module.json` and the readiness check report a module that does not answer.
AUTOMATED (negative controls); DEVICE VERIFIED on the old Orange Pi: the
boot check restored its module at boot, then the two boards paired. NOT
VERIFIED: a System update installing the boot check.

### KI-21 Processes an app leaves behind outlive its session

Seen 2026-10-22 on the Orange Pi opi2w (mFruit OS 1.6.1): AI Chatbot 1.1.0
left a `sox` recorder running when it exited (a press, a quick release and
the 4-click exit in the same second, 16:46:59). The `sox` kept the Whisplay
capture device (`hw:whisplaysound,0`), so RadioConnect's `arecord` failed
with "Device or resource busy" and every press recorded 0 bytes until the
`sox` was killed by hand at about 16:52. The `sox` was still in the app's
process group and session (the daemon starts apps with
`start_new_session=True`), with parent PID 1. The platform gap:
`mfruit-run` waits for its direct child only, and
`AppLifecycle.ensure_stopped` returns `exited` once the wrapper has gone, so
nothing looks at the rest of the group. The app faults are fixed in the apps:
AI Chatbot 1.1.1 stops its recorders on exit; RadioConnect 0.6.1 says "mic
busy" and opens the card again on the next press. The platform part stays as
it is (the owner's decision, 2026-10-22); the change considered was to stop,
with TERM and then KILL, whatever is left in the app's process group once the
app has exited, which would also end helpers an app leaves running on
purpose. Workaround: kill the leftover process (`ps -eo pid,ppid,pgid,args`,
parent PID 1).

### KI-22 A PiSugar 3 on the Orange Pi opi2w broke the Whisplay codec's I2C

Seen 2026-10-22 on the Orange Pi Zero 2W `opi2w` with a PiSugar 3 (I2C bus
2, 0x57, firmware 1.3.4) under the Whisplay HAT: the kernel logged
`mv64xxx_i2c_fsm: Ctlr Error -- state: 0x2, status: 0x0` (a bus error at
START) for both the PiSugar and the WM8960 (0x1a), about two failed codec
writes each time the codec powered up or down. One boot had no sound card
(`wm8960 2-001a: Failed to issue reset`), another failed its boot defaults
(the microphone recorded near silence). The same error rate with
`mfruit-power` paused (8 and 9 errors over five power cycles), so the
polling is not the trigger; the Orange Pi .130 with a PiSugar 2 had none in
two hours. With the PiSugar 3 removed the errors stopped (0 after the next
boot). Not known: whether reseating it, another PiSugar 3 or USB power
straight to the board changes that. Diagnose with `dmesg | grep "Ctlr Error"`
(readable without root on these boards).

### KI-23 Wi-Fi setup from a hotspot: the Orange Pi Zero 2W's chip cannot serve it

IMPLEMENTED and AUTOMATED 2026-11-27
([ADR 0016](../platform/ADR/0016-hotspot-wifi-setup.md#chips-that-stop-sending)).
Tried on the Orange Pi Zero 2W (192.168.0.130; Ubuntu 22.04, kernel
6.1.31-sun50iw9, NetworkManager 1.36.6, wpa_supplicant 2.10, chip UWE5622 with
driver `unisoc_wifi`) on 2026-11-27/28:

- **Problem:** the hotspot comes up (NetworkManager: activated, dnsmasq
  running, the network visible with WPA2/CCMP), but no phone can join it
  (owner, five tries). After mFruit OS's hotspot went down, the chip could
  neither rejoin the router nor make the hotspot again until the board
  restarted (five times).
- **Evidence** (`~/hotspot-watch/`, `~/hotspot-exp/` on the board):
  - Started 0.5 s after a scan (as mFruit OS did), wpa_supplicant's own
    channel check before an access point was refused ("Reject scan trigger
    since one is already pending"). One second later the Wi-Fi firmware
    crashed: `WCN Assert in rf_marlin.c line 1016, pri20_offset ==
    NO_OFFSET`. Every command to the chip failed after that, and after the
    hotspot went down the interface stayed in AP mode. Reproduced on purpose
    (E1, 23:51).
  - Started straight from the connected network, with no scan of ours, the
    channel check ran and the firmware did not crash (E2, 23:49; probe,
    21:57). The board rejoined the router in 4 s. Even then the kernel logged
    one `NETDEV WATCHDOG: wlan0 (unisoc_wifi): transmit queue 0 timed out`
    seconds after the start.
  - The owner's phone could not join such a cleanly started hotspot either
    (00:10). The log of that run was lost because the board was switched off
    before it reached the disk, so the phone side is the owner's report only.
  - The same transmit timeout with `hostapd` on an Orange Pi Zero 3 (same
    chip and kernel) is reported on the Armbian forum.
- **Root cause:** the chip's driver and firmware do not work as an access
  point. The firmware crash is triggered by a refused channel check; the
  transmit stall happens on every start.
- **Protection:**
  - The first start takes NetworkManager's list of networks and no longer
    asks the chip for a scan just before. A fresh scan happens only when
    NetworkManager knows no network.
  - While mFruit OS's hotspot is up it reads the kernel's count
    (`/sys/class/net/<device>/queues/tx-*/tx_timeout`). A rise takes the
    hotspot down at once and waits for the previous network. The chip is
    recorded (driver and kernel) in `~/.whisplay-os/state/hotspot.json`.
  - From then on the screen says *Not available*, and the hotspot is never
    started or opened by itself on that chip until the driver or kernel
    changes.
  - If the previous network does not come back, the screen says so and
    offers a restart.
- **Verified on the board** (2026-11-28 00:26,
  [record](records/2026-11-28-hotspot-orange-pi.md)):
  - Started with `mfruitctl hotspot start`, the stall was seen 3 s after the
    start. The hotspot went down, `diswifi5G` was back 2.5 s later, and
    there was no firmware crash.
  - The chip was recorded, and a restarted launcher reported the hotspot
    unavailable without trying it.
- **Not verified:**
  - The same from the screen by hand, and the restart offer on the board.
  - It is not proven that the first start, without a scan of ours, never
    meets a scan NetworkManager starts by itself. That is most likely while
    the device is offline, when NetworkManager scans periodically; then the
    restart offer is the way back.
  - Not tried at all: the Pi Zero 2 W (brcmfmac; board unreachable), and iOS
    and Android with the DNS rule and port 80.

## Physical checks outstanding

Button feel and gestures, physical USB/Bluetooth key routing and hotplug,
Bluetooth pairing flows, LED colours, audio/radio behavior and reboot
appearance of the current build are **NOT VERIFIED**; follow the
[hardware checklist](VALIDATION.md#hardware-checklist--launch-lifecycle-and-input).
On the Raspberry Pi, four daemon registrations (Messenger, WalkieTalkie,
crypto dashboard, AI chatbot) point to checkouts that do not exist there and
show as broken until those apps are installed.

## Resolved

| Issue | Resolution | Evidence |
|---|---|---|
| Launch-window daemon-page test intermittently failing (2026-10-01) | root cause: daemon hold→tap race (KI-7), not mFruit OS; test now synchronizes on observed state; deterministic variant added | 20/20 dev-machine and 10/10 Pi iterations; negative control fails ([record](records/2026-10-02-baseline-and-launch-window.md)) |
| KI-1 Sideloaded package folders skipped the archive safety checks: escaping symlinks were copied, no limits applied, set-uid bits kept | `copy_package_dir` applies the archive rules before copying and normalizes permissions | 4 installer + 2 verifier regression tests; all 4 installer tests failed before the fix (2026-10-02) |
| KI-6 Tests touched real input devices (test runtimes tried to grab the machine's keyboards) | `Runtime(input_dir=…)`; every test runtime uses an empty directory | `test_runtimes_under_test_never_open_real_keyboards` (2026-10-02) |
| KI-5 Settings with no effect (`system.home_title`; `display.clock_24h` and its Display toggle) | keys, toggle and the per-minute clock tick removed; old files still load | `test_removed_keys_in_an_old_file_load_cleanly_and_are_dropped` (2026-10-02) |
| Plain Whisplay apps (Jump Game, Flappy Bird) could not be played or left with a keyboard: mFruit OS 1.4.0 holds the keyboards, so their own `/dev/input` reader and the daemon's Esc got nothing (reported by the user, 2026-10-03) | keyboard bridge: Esc through the daemon's Esc handling, Space as the app's button (`mfruit.app.key`) | `test_keys_reach_an_app_that_does_not_use_the_key_hub` (real daemon; failed before the fix) |
| App installer showed broken catalogue apps (registered, folder missing) as *Installed* with no way to fix them | such rows show **Repair** and reinstall from the pinned catalogue source | `test_broken_catalogue_app_is_offered_for_repair_not_shown_installed` (failed before the fix) |
| Full suite not recorded as passing after 2026-10-01 | full suite rerun | 349/349 on the dev machine and on the Raspberry Pi, 0 skipped (same record) |
