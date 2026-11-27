# Installing mFruit OS

This is the canonical guide for preparing a board, installing, verifying,
updating, rolling back and removing mFruit OS. Failures are diagnosed with
[Troubleshooting](../quality/TROUBLESHOOTING.md); physical checks are in
[Validation](../quality/VALIDATION.md).

The installer follows **check → install → verify → start → health check**
([Part I §14](DEVELOPMENT_RULES.md#14-installation-architecture)). On a
supported board it also installs the bundled
[Whisplay driver](../WHISPLAY_DRIVER.md) (SPI/I2C/I2S, sound card,
`whisplay-daemon`); no separate Whisplay checkout or installer is needed.

## Requirements

| | |
|---|---|
| Board | Raspberry Pi Zero 2 W (primary target), Orange Pi Zero 2W; the driver also supports Orange Pi Zero 3W, Radxa ZERO 3W and Radxa Cubie A7Z (not validated with mFruit OS) |
| HAT | PiSugar Whisplay |
| OS | Raspberry Pi OS / Debian 12+, Ubuntu 22.04+ (systemd); what was tested where: [Tested systems](#tested-systems) |
| Python | 3.9 or newer, with Pillow 9.0 or newer (Debian 11 and Raspberry Pi OS Bullseye ship Pillow 8.1 and are not supported; the installer stops there) |
| Hardware service | installed by mFruit OS: [Whisplay driver](../WHISPLAY_DRIVER.md) (`whisplay-daemon.service` runs as your normal user) |
| Network | needed on the first install for missing packages and the sound card build (kernel headers), unless an [offline pack](../WHISPLAY_DRIVER.md#offline-installation) is next to the code |
| Packages | Pillow (`python3-pil`), Python venv support (`python3-venv`), NetworkManager for Wi-Fi. Optional: `git` (updates for git-installed apps), `alsa-utils` (speaker test) |

Catalogue apps install their own dependencies into package-local
environments. The launcher needs no NumPy, web server or desktop stack.

## 1. Prepare the board

1. Install the board's official systemd-based image (Raspberry Pi OS; Orange
   Pi OS with Linux `6.1.31-sun50iw9` for the Zero 2W, Debian 1.0.2 or Ubuntu 22.04), enable SSH and
   use a normal user with sudo. Fit the Whisplay HAT.
2. Stop standalone app services that would compete for the display.
3. Log in as that user. The Whisplay driver is installed by mFruit OS in
   step 5; its own read-only check is
   `bash drivers/whisplay/install.sh --check` ([Whisplay driver](../WHISPLAY_DRIVER.md)).

A device prepared earlier with a PiSugar/Whisplay checkout needs nothing
extra: the next install moves `whisplay-daemon` to the bundled driver and
leaves the checkout in place.

Do not run the mFruit OS installer as root.

## 2. Get the source onto the device

Without internet on the board, copy the code and an offline pack onto the
SD card or a USB stick instead ([Offline installation](../WHISPLAY_DRIVER.md#offline-installation)).

For a published version:

```bash
git clone https://github.com/Mengkungkao/MFruitOS.git ~/MFruitOS
cd ~/MFruitOS
git log -1 --oneline
```

To test an unpublished development checkout, copy it into a separate
candidate directory (this deletes nothing on the device):

```bash
cd ~/MFruitOS
device_host=your-user@your-device-address
rsync -a --exclude=.git --exclude=__pycache__ --exclude='*.pyc' \
  --exclude=.pytest_cache ./ "$device_host:~/MFruitOS-candidate/"
```

`scripts/deploy.sh user@host` combines copy, install and restart for
development. Record the source commit and local changes with your results.

## 3. Preserve an existing installation

On a configured device, finish active updates and return to Home, then save
the current state:

```bash
backup_path="$HOME/mfruit-backups/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$backup_path" && chmod 700 "$backup_path"
[ -d "$HOME/.whisplay-os" ] && tar -C "$HOME" -czf "$backup_path/whisplay-os.tar.gz" .whisplay-os
systemctl cat whisplay-daemon.service > "$backup_path/daemon-service.txt"
readlink -f "$HOME/.whisplay-os/system/current"
```

The archive covers managed apps, settings, logs and data under the default
mFruit OS home. Data in companion app checkouts and a custom
`WHISPLAY_OS_HOME` must be preserved separately. Stop an app before backing up
data it is actively changing.

## 4. Check

```bash
bash scripts/setup-device.sh --check
```

Read-only: verifies Linux, a normal user, Python/Pillow, the source and
manifest version and systemd, reports the Whisplay driver's state, and, when
`whisplay-daemon` is installed, its user and a `health.ping` through
`/tmp/whisplay-daemon.sock`. It exits non-zero naming the failed prerequisite
and installs nothing.

## 5. Install

```bash
bash scripts/install.sh            # or: bash scripts/setup-device.sh --install
```

| Option | Effect |
|---|---|
| `--no-service` | install files only (no driver, no systemd changes); start manually with `PYTHONPATH=~/.whisplay-os/system/current python3 -m mfruitos` |
| `--no-driver` | do not install or update the Whisplay driver |
| `--reboot` | reboot without asking when the driver needs it (otherwise it asks; with `--yes` it only says so) |
| `--app ID` | also install this Fruit Store app and the system packages it needs (`scripts/setup-app.sh`; e.g. `whisplay-ai-chatbot`); repeatable. Without it the installer offers such apps (with `--yes` it skips them) ([App installation](../apps/INSTALLATION.md#apps-that-need-system-packages)) |
| `--radio` / `--no-radio` | set up a LoRa radio HAT for RadioConnect as part of the install, or do not offer it (otherwise it asks; with `--yes` it is skipped); see [Radio setup](#radio-setup-lora-apps) |
| `--no-power` | do not install mFruit OS's power management (`mfruit-power.service`, the power-off shutdown hook); PiSugar's own power manager, if any, is left alone ([ADR 0012](ADR/0012-own-power-management.md)) |
| `--no-wifi-setup` | do not install Wi-Fi from a phone (PiSugar's sugar-wifi-conf; [ADR 0013](ADR/0013-phone-wifi-setup.md)) |
| `--no-background-daemon` | keep whisplay-daemon's own desktop visible between apps |
| `--dev` | run directly from the checkout (development; keep the directory in place) |
| `--yes` | non-interactive; does not bypass sudo authorization |
| `--check-system` | read-only: compare the [system setup](#the-system-setup) of this version with the device and list what differs (no root needed; with `sudo` it also compares the files only root may read) |
| `--system-only` | only the system setup, for the version installed: no files copied, no questions, only changed services restarted. Run as root it needs `--user NAME` (`mfruit-system-apply.service` runs it that way) |

What the installer does, in order:

1. Checks the OS, Python, Pillow and venv support; missing Pillow/venv
   packages are installed with `apt-get` before any file is copied.
   Then runs `sudo bash drivers/whisplay/install.sh` on a supported board
   ([what it changes](../WHISPLAY_DRIVER.md#how-mfruit-os-sets-it-up-and-starts-it)).
2. Copies the code to `~/.whisplay-os/system/versions/<version>-local<date>`
   and points `system/current` at it; the previous version is recorded for
   rollback.
3. Creates `~/.whisplay-os/{config,apps,cache,logs,state,bin,inbox,…}` and a
   default `config/settings.json`; an existing settings file is kept.
4. Installs `mfruit-run`, `mfruitctl` and `boot-guard.sh` into
   `~/.whisplay-os/bin` and runs the offline self-test.
5. Installs Wi-Fi from a phone: the newest pinned PiSugar sugar-wifi-conf
   build that runs on this architecture and glibc (2.3.0 needs glibc 2.39,
   2.2.3 runs from 2.30), checked by SHA-256, from the offline pack or GitHub, into
   `~/.whisplay-os/system/tools/` (as the user; without it Settings → Wi-Fi
   from phone says *Not installed*).
   Provisions bundled ConnectWifi when no Wi-Fi app exists (an older copy is
   brought up to date by the launcher:
   [Update and rollback](../apps/UPDATE_ROLLBACK.md#apps-shipped-inside-mfruit-os)); a first install
   seeds the Apps menu with available starter games, Fruit Store and
   Settings. Reruns preserve existing apps, settings, order and launch policy.
6. With the service: the system changes listed below, then enables and starts
   `mfruit-power.service` (power management, before the daemon) and
   `whisplay-os.service`. When the driver enabled a bus or the sound card, the
   services are only enabled and the installer asks to reboot; after the
   reboot everything starts by itself.

### System changes and why they are needed

| Change | Why | Removed by `uninstall.sh` |
|---|---|---|
| `apt-get install python3-pil python3-venv network-manager dnsmasq-base` when missing | launcher rendering, package-local app environments, Wi-Fi settings; dnsmasq for the Wi-Fi setup hotspot (NetworkManager's shared mode) | no (shared system packages) |
| Whisplay driver: packages, boot overlays, sound card module and ALSA config, Orange Pi `gpio` udev rule, `/etc/sudoers.d/whisplay-daemon-power`, `/usr/local/share/whisplay`, `whisplay-daemon.service` ([details](../WHISPLAY_DRIVER.md#where-it-lives)) | the display, button, LED and audio | no; `sudo bash drivers/whisplay/uninstall.sh [--audio]` |
| `/etc/systemd/system/whisplay-os.service` | runs the launcher as your user after the daemon, with `Restart=always`, a 60 s watchdog, `ExecStartPre=boot-guard.sh`, `ExecStopPost=mfruitctl release`, and `CAP_NET_BIND_SERVICE` so the Wi-Fi setup hotspot's page can use port 80, where phones look for a sign-in page; the launcher keeps it to itself ([ADR 0016](ADR/0016-hotspot-wifi-setup.md)) | yes |
| `/etc/systemd/system/whisplay-daemon.service.d/mfruit-os.conf` (skipped with `--no-background-daemon`) | starts the daemon through `whisplay-daemon-mfruit.py` so its own UI stays in the background ([Host API](HOST_API.md#whisplay-user-interface-in-the-background)); the daemon restarts once, closing running apps | yes |
| `/etc/sudoers.d/whisplay-os` | allows exactly `systemctl restart whisplay-daemon.service`, `systemctl restart whisplay-os.service` (*Restart daemon* on the fallback screen), `systemctl poweroff` and `systemctl reboot` (the power service's safe shutdown and the power menu) without a password, validated with `visudo -c` | yes |
| `/etc/systemd/system/mfruit-power.service` (skipped with `--no-power`) | the power service as your user with the `i2c` group and `CAP_SYS_TIME` (only to move the clock forward from the battery board's clock at boot), started before the daemon, `Restart=always`, 60 s watchdog ([ADR 0012](ADR/0012-own-power-management.md)) | yes |
| `i2c-dev` kernel module loaded, and listed in `/etc/modules-load.d/mfruit-power.conf` unless `/etc/modules` or another list already has it (skipped with `--no-power`) | it makes the `/dev/i2c-N` files the power service opens; turning the bus on in the boot config does not load it on Raspberry Pi OS | the list file is removed; the module stays loaded until reboot |
| `/usr/lib/systemd/system-shutdown/mfruit-power-off` (root-owned copy of `scripts/mfruit-power-off`; skipped with `--no-power`) | switches a PiSugar off at the end of a power-off, after every filesystem is read-only; without it the halted Pi keeps draining the battery | yes |
| PiSugar's `pisugar-server.service` and `pisugar-poweroff.service` stopped and disabled, when present (listed in `~/.whisplay-os/state/pisugar-services-disabled`) | they drive the same battery board; two owners would fight over it | enabled again |
| PiSugar's `sugar-wifi-config.service` stopped and disabled, when present (same list; skipped with `--no-wifi-setup`) | it runs the same Bluetooth service as root all the time with the default key; mFruit OS runs it on demand as the user | enabled again |
| `/etc/polkit-1/rules.d/49-mfruit-wifi.rules`, and `/etc/polkit-1/localauthority/50-local.d/49-mfruit-wifi.pkla` where polkit reads `.pkla` files (before 0.106, such as Ubuntu 22.04, or with Debian's `polkitd-pkla`) | grants the target user the listed NetworkManager scan/control/settings actions and `wifi.share.protected`/`wifi.share.open` (the Wi-Fi setup hotspot), because the service has no interactive polkit session; polkit 0.105 ignores the JavaScript rule | yes |
| `/etc/NetworkManager/dnsmasq-shared.d/mfruit-hotspot.conf` (`address=/#/10.42.0.1`) | while the Wi-Fi setup hotspot runs, every name a phone looks up resolves to the device, so the phone opens the setup page by itself ([ADR 0016](ADR/0016-hotspot-wifi-setup.md)); NetworkManager reads it for shared connections only | yes |
| `/usr/local/bin/mfruitctl` symlink | `mfruitctl` on the PATH | yes |
| `mfruit-system-apply.service`: `/etc/systemd/system/mfruit-system-apply.service`, `/usr/local/lib/mfruit-os/mfruit-system-apply` (root-owned copy of `scripts/mfruit-system-apply`), `/etc/mfruit-os/system.conf` (user, folder, Python, repository, options), status and log in `/var/lib/mfruit-os/` | a System update from the Fruit Store also brings its system setup (this table), from the official release of that version, without a computer ([ADR 0015](ADR/0015-system-setup-from-releases.md)) | yes |
| Bluetooth rfkill soft block lifted (first install only) | fresh Raspberry Pi OS images can start with Bluetooth blocked; Settings > Bluetooth needs it on. systemd-rfkill keeps the state | no (turn it off in Settings) |

No other system files are changed by mFruit OS itself. Adopted daemon app registrations are
changed only through the daemon's `app.register` API and are restored on
uninstall ([Lifecycle](LIFECYCLE.md#launch-gate-and-intruder-eviction)).

## 6. Verify and health check

```bash
systemctl is-active mfruit-power.service whisplay-daemon.service whisplay-os.service
mfruitctl status
mfruitctl power
mfruitctl apps
PYTHONDONTWRITEBYTECODE=1 python3 -m mfruitos --self-test
mfruitctl screenshot /tmp/mfruit-home.png
journalctl -u whisplay-os.service -n 80 --no-pager
```

Expect the services active, the launcher at Home and the self-test passing.
On a board without a PiSugar, `mfruitctl power` reports `present: false` with
the reason; that is not an error. On the device, *Settings → General →
Diagnostics* runs the checks again (Microphone included), and *Settings →
Audio → Test speaker* and *Test microphone* check the sound both ways; a
failure says what to do ([Troubleshooting](../quality/TROUBLESHOOTING.md#symptoms)).
Screenshots and previews show mFruit OS's rendering; they do not verify the
physical LCD ([Validation](../quality/VALIDATION.md)). At Home, `mfruitctl key
down`, `mfruitctl key enter` and `mfruitctl back` exercise navigation over SSH;
they do not validate physical input.

## The service

```text
mfruit-power.service  →  whisplay-daemon.service  →  whisplay-os.service  →  mFruit OS  →  apps
```

`mfruitctl power` shows the battery and the power settings
([Configuration](CONFIGURATION.md#power-settings)); its log is
`~/.whisplay-os/logs/power.log` (and `journalctl -u mfruit-power`).

```bash
systemctl status whisplay-os
journalctl -u whisplay-os -f
tail -f ~/.whisplay-os/logs/launcher.log
```

To run the launcher interactively, stop the service first, keep the daemon
running, and restore the service afterwards:

```bash
sudo systemctl stop whisplay-os.service
PYTHONDONTWRITEBYTECODE=1 python3 -m mfruitos --debug   # Ctrl-C to stop
sudo systemctl start whisplay-os.service
```

## Updating mFruit OS

- **On the device:** *Settings → General → Software Update* (or *Fruit Store →
  Updates → mFruit OS*) installs a published GitHub release and restarts.
  **Versions** selects a release; **Roll back** restores the saved local build.
- **From a checkout:** `bash scripts/update.sh` (fast-forward `git pull`, then
  reinstall). For a copied checkout, transfer the candidate again and repeat
  steps 4–6.

A system update runs the new version's self-test before activation, keeps the
previous version, and arms the boot guard: if the new version fails to start
three times, `boot-guard.sh` (plain `sh`) switches `system/current` back and
the launcher reports the rollback. A healthy start is confirmed after 15 s.
Update the OS and all keyboard apps together so their SDK and key-hub
contract match ([SDK](../apps/SDK.md)). Releases are published by
`.github/workflows/release.yml` whenever `manifest.json` has a new version (the
first was 1.5.0, 2026-10-12; [ADR 0014](ADR/0014-releases-and-catalogue-follow.md)).
### The system setup

A system update replaces the code in your folder. What this installer sets
up as root (the [system changes](#system-changes-and-why-they-are-needed):
services, sudoers, polkit, the shutdown hook, the driver, packages) is the
**system setup**. From 1.6.0 it follows: once the update is confirmed
healthy, the launcher starts `mfruit-system-apply.service`, which downloads
the official release of the running version, checks its SHA-256 and runs its
`install.sh --system-only` as root ([ADR 0015](ADR/0015-system-setup-from-releases.md)).
It changes only what differs and restarts only what changed.
*Settings → General → Software Update → System setup* shows the state and
can apply it again; when the driver changed boot settings it offers
**Restart to finish setup**.

```bash
mfruitctl system-setup              # applied for this version? last result
mfruitctl system-setup check        # what differs on this device (read-only)
sudo bash ~/.whisplay-os/system/current/scripts/install.sh --check-system
                                    # also compares the files only root may read
mfruitctl system-setup apply        # apply it now (progress on the screen)
```

A device installed before 1.6.0 has no service yet; *System setup* says
*Needs a computer*. Once, over SSH (it asks for your password), run:

```bash
bash ~/.whisplay-os/system/current/scripts/install.sh --system-only
```

It sets up the service along with the rest of the system setup, without
copying files or asking questions. Add the options the device was installed
with, if any (`--no-power`, `--no-wifi-setup`, `--no-background-daemon`,
`--no-driver`); from then on they are recorded in `/etc/mfruit-os/system.conf`. Logs: `/var/lib/mfruit-os/system-setup.log`
and `journalctl -u mfruit-system-apply`.

### Manual rollback of a checkout installation

```bash
readlink -f ~/.whisplay-os/system/current
ls -1 ~/.whisplay-os/system/versions
```

Choose a retained directory recorded as good in your validation notes (not
merely the oldest) and run its `scripts/install.sh` as the same user; this
reinstalls its helpers and service wrapper with its code.

## Uninstalling and recovery

```bash
bash scripts/uninstall.sh          # remove service and code; keep apps, settings, logs
bash scripts/uninstall.sh --purge  # also delete ~/.whisplay-os (apps, data, logs)
```

The uninstaller removes the files listed above, restores adopted app
registrations and the daemon desktop. The Whisplay driver (`whisplay-daemon`)
and apps registered directly with it are never removed; the driver has its own
`drivers/whisplay/uninstall.sh`. Use `--purge` only when managed apps and
their data are intentionally being discarded.

## Ubuntu for Raspberry Pi

Ubuntu Server and Desktop for Raspberry Pi differ from Raspberry Pi OS in ways
the installer handles:

- **Device groups.** SPI, GPIO and I2C belong to `dialout` (Ubuntu's
  `99-gpio.rules`); there is no `gpio` group. The services list only groups
  that exist and add `dialout` there (systemd refuses a unit that names a
  missing group).
- **Sound card build.** Kernel headers come from `linux-headers-$(uname -r)`;
  the Whisplay driver installs `make` and `gcc` for the module build. On
  kernels 6.8 to 6.11 (Ubuntu 24.04: 6.8) it maps a function the bundled
  source still calls by its old name (`asoc_substream_to_rtd`).
- **Kernel updates.** Ubuntu installs kernel updates by itself
  (unattended-upgrades). The sound card module is built for one kernel, so
  after an update and reboot there is no sound until the installer runs again:
  `bash ~/.whisplay-os/system/current/scripts/install.sh` (the display and
  button keep working). Raspberry Pi OS needs the same after a kernel upgrade.
- **Wi-Fi.** Ubuntu Server leaves it to netplan; see below.

The boot files are `/boot/firmware/config.txt` and `cmdline.txt` (as on
Raspberry Pi OS Bookworm and later). Lines the installers add go to the
file's `[all]` section.

### Ubuntu Server: Wi-Fi and netplan

Settings → Wi-Fi works through NetworkManager. Ubuntu Server (also for
Raspberry Pi) configures Wi-Fi with netplan for systemd-networkd and
wpa_supplicant, and netplan tells NetworkManager to leave that interface
alone. The installer adds NetworkManager, but the interface stays with
netplan, so Settings → Wi-Fi cannot scan or join with it; the installer and
`setup-device.sh --check` say so. Nothing breaks, and SSH stays up.

To hand Wi-Fi to NetworkManager, keeping the network netplan has configured
(netplan writes the same network as a NetworkManager connection; checked with
`netplan generate` on Ubuntu 22.04, not yet on a device):

```bash
printf 'network:\n  version: 2\n  renderer: NetworkManager\n' | sudo tee /etc/netplan/90-networkmanager.yaml
sudo chmod 600 /etc/netplan/90-networkmanager.yaml
sudo netplan generate     # checks the configuration; nothing changes until the reboot
sudo reboot
```

Do this with a keyboard and screen or an Ethernet cable at hand the first
time: if the network does not come back, deleting the file and rebooting
returns to netplan's own setup. Ubuntu Desktop already uses NetworkManager.

## Tested systems

The matrix behind this list is in the
[2026-10-10 record](../quality/records/2026-10-10-distro-matrix.md); repeat it
with `tests/distro/run.sh` ([Testing](../quality/TESTING.md#other-distributions)).
Container runs use the distribution's own Python, Pillow, gpiod and codec
packages on arm64; they cannot show hardware, systemd or kernel behaviour.

| System | Python, Pillow | Automated (containers) | Boards running mFruit OS |
|---|---|---|---|
| Raspberry Pi OS Trixie / Debian 13 | 3.13, 11.1 | full suite, files-only install | Raspberry Pi Zero 2 W |
| 32-bit Raspberry Pi OS / Debian 13 armhf on a 64-bit kernel | 3.13 (32-bit), 11.1 | full suite, files-only install (the 32-bit phone setup build) | none |
| Raspberry Pi OS Bookworm / Debian 12 | 3.11, 9.4 | full suite, files-only install | none |
| Ubuntu 22.04 (Orange Pi OS Jammy, Ubuntu for Raspberry Pi) | 3.10, 9.0 | full suite, files-only install, sound card module build against the raspi kernel headers; on the Orange Pi, a complete offline install with sudo in a fresh `ubuntu:22.04` container (`tests/fresh_install/rehearse.sh`: 55 checks, real-daemon tests) | Orange Pi Zero 2W; no Raspberry Pi |
| Ubuntu 24.04 (Ubuntu for Raspberry Pi) | 3.12, 10.2 | full suite, files-only install, Whisplay driver install on a simulated Raspberry Pi (6.8 raspi kernel headers) | none |
| Debian 11 / Raspberry Pi OS Bullseye | 3.9, 8.1 | the installer stops: Pillow 8.1 is too old (with Pillow 9.0 the suite passes on Python 3.9) | not supported |

Both boards run the 2026-10-10 launcher code (a files-only install). The
system part of that day's installer changes (groups in the units, the polkit
`.pkla`, the sound card build tools, `config.txt` sections) has not been
installed on either board yet; it needs `sudo bash scripts/install.sh` there.

## Radio setup (LoRa apps)

Radio apps such as RadioConnect need the Waveshare SX126X LoRa HAT set
up once per device ([ADR 0007](ADR/0007-shared-radio-capability.md)). Remove
the HAT's M0/M1 jumpers first (those pins are also the Whisplay LCD's). Then,
over SSH as your normal user:

```bash
bash ~/.whisplay-os/system/current/scripts/setup-radio.sh --check   # report only
bash ~/.whisplay-os/system/current/scripts/setup-radio.sh           # asks before each change
```

`bash scripts/install.sh --radio` (or answering yes to its radio question)
runs the same script at the end of the install and needs nothing more:

1. packages, UART, serial console and `dialout` are set up; when the UART
   needs a reboot, the script records the settings in `radio.json`, installs
   the boot check `mfruit-radio-setup.service` (below) and the installer
   includes the reboot in its own;
2. at the next boot that service writes the module settings before
   whisplay-daemon starts (nothing has to be stopped);
3. the Fruit Store apps that need the radio (`requires: ["radio"]`, today
   RadioConnect) are queued in `state/pending-installs.json`; the launcher
   installs them by itself once the radio is ready and the network is up
   (after start-up, after each update check and every 10 minutes; at most
   5 attempts per app; the progress screen shows on the device).

Run by hand, `setup-radio.sh` offers the same next-boot service instead of a
second run. Without the radio set up, RadioConnect's install from the Fruit
Store fails cleanly and is rolled back.

### The module is checked at every boot

The LoRa module keeps its settings in its own memory; `radio.json` only
records what it was given. A module that is new, swapped for another or reset
to its factory settings (868 MHz, sending transparently) hears none of the
other radios, while every screen still shows the recorded frequency: on
2026-10-22 a new board found no radio to pair with for exactly that reason
([record](../quality/records/2026-10-22-radio-module-settings.md)). So nothing
trusts the record alone any more:

- `mfruit-radio-setup.service` runs at **every boot**, as the user (the
  groups of the serial port and the GPIO chip, never root), before
  whisplay-daemon takes the module's M0/M1 lines. It reads the module,
  compares every readable register with `radio.json` and writes the recorded
  settings back where they differ, then checks the read-back. It adds 1-3 s
  to the boot.
- `setup-radio.sh` always compares the module itself (stopping whisplay-daemon
  for a few seconds), and writes only what differs; `--check` reports the last
  boot check instead, because reading the module would stop the daemon.
- The result is in `shared/radio/module.json` (`ok`, `restored`, `no_reply`,
  `failed`, `invalid`, with the differences found). A module that did not
  answer or did not take its settings is a readiness problem: the Fruit Store
  and `mfruitctl catalog` show it next to the radio apps.
- The system setup (`install.sh`, also from System updates) installs the boot
  check wherever a radio is recorded, so radios set up before it get it too.

By hand, read-only (stops whisplay-daemon for a few seconds):
`sudo env PYTHONPATH=$HOME/.whisplay-os/system/current python3 -m
mfruitos.hosts.lora check --home $HOME/.whisplay-os`; the same with `ensure`
instead of `check` writes the recorded settings back where they differ.

Options: `--band au915|eu868|us915` (default `au915`, 920 MHz), `--frequency`,
`--air-speed` (default 2400), `--yes`, `--no-reboot` (never reboot; exit code 3 when a reboot is due). Use a band that is legal where you
are, and the same band, frequency and air rate on every radio.

| Change | Why | Undo |
|---|---|---|
| `apt-get install python3-serial python3-cryptography python3-numpy python3-yaml alsa-utils gpiod python3-libgpiod libcodec2-*` | serial port, encryption, voice codec, mode pins | shared system packages; remove by hand if unwanted |
| Raspberry Pi: `enable_uart=1` in `config.txt`; serial console removed from `cmdline.txt` (backups `*.mfruit.bak`); `serial-getty@ttyS0` disabled | the HAT talks on `/dev/ttyS0`; a console there corrupts packets | restore the `.mfruit.bak` files |
| Orange Pi: `console=` (and `extraargs`) in `orangepiEnv.txt`/`armbianEnv.txt` (backup `*.mfruit.bak`); `serial-getty@ttyS0` masked | same | restore the backup, `systemctl unmask serial-getty@ttyS0` |
| user added to `dialout` | apps open the serial port | `sudo gpasswd -d $USER dialout` |
| module registers written (persistent) where they differ: band frequency, air rate, power, addressed transmission, signal reports | every radio must match | run the setup again with other values |
| `~/.whisplay-os/shared/radio/radio.json` | the settings every radio app reads, and the boot check restores | written again by the next setup |
| `~/.whisplay-os/shared/radio/module.json` | what the last read of the module found | rewritten by every check |
| `/etc/systemd/system/mfruit-radio-setup.service` (enabled) | at every boot, as the user, before whisplay-daemon: gives the module the recorded settings where it differs | `uninstall.sh` removes it; by hand `sudo systemctl disable mfruit-radio-setup.service` |
| `~/.whisplay-os/state/pending-installs.json` (only with `install.sh --radio`) | radio apps the launcher installs by itself | removed when the apps are installed; delete it to cancel |

UART and console changes need a reboot; the script stops, asks to reboot, and
provisions at the next boot (the service above) or when run again. Comparing
or writing the module from the script stops whisplay-daemon for a few seconds
(closing an open app). Afterwards the launcher is restarted
unless an install job is running. `mfruitctl catalog` then shows the radio
apps without missing requirements.

## Upgrade notes

**1.6.0:** once per device installed before 1.6.0, so System updates also
bring their [system setup](#the-system-setup):
`bash ~/.whisplay-os/system/current/scripts/install.sh --system-only` (asks
for your password). Until then *Settings → General → Software Update* shows
*System setup: Needs a computer*.

**1.4.0:** update all keyboard apps to SDK 1.2.0 before restarting mFruit OS.
The launcher grabs keyboards exclusively; older direct-input apps otherwise
receive no keys. Reinstall so the updated daemon wrapper is used, which
forwards keyboard input to the daemon's Volume, Power and Wi-Fi pages.
