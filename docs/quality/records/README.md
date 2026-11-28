# Validation and investigation records

Dated evidence. Each record describes the revision and devices it names; it
is **not** a statement about the current checkout
([Part I §21](../../platform/DEVELOPMENT_RULES.md#21-quality-records)). Current
open problems are in [known issues](../KNOWN_ISSUES.md); the record format is
in [Validation](../VALIDATION.md#what-a-record-contains).

Name new records `YYYY-MM-DD-topic.md` and add them to the top of this list.

| Date | Record | Scope |
|---|---|---|
| 2026-11-28 | [The Fruit Store checks every app each time it opens](2026-11-28-store-checks-on-opening.md) | Quick check from the release pages (no API calls unless a release changed), Store list in Updates / Available (New) / On this device, install waits behind the check; automated only |
| 2026-11-28 | [Wi-Fi setup from a hotspot on the Orange Pi Zero 2W](2026-11-28-hotspot-orange-pi.md) | UWE5622 cannot serve a hotspot: transmit stall on every start, firmware crash when started during a scan; first start without a scan, stall check, chip recorded as *Not available*; verified on the board without a phone |
| 2026-10-22 | [A new board found no radio to pair with](2026-10-22-radio-module-settings.md) | 1.6.2: one module back on factory settings (868 MHz) while `radio.json` said 920; the module is now compared at every boot; register dumps of both Orange Pis |
| 2026-10-13 | [Settings → Wi-Fi shown twice](2026-10-13-wifi-chooser.md) | 1.6.1: the Wi-Fi app (1.2.0) opens on the network list from Settings; bundled apps follow the OS; both boards checked |
| 2026-10-12 | [The system setup follows System updates](2026-10-12-system-setup.md) | 1.6.0: `install.sh --check-system`/`--system-only`, `mfruit-system-apply.service` from the official release; which board lacked what |
| 2026-10-12 | [New software from the Fruit Store](2026-10-12-store-updates.md) | releases publish themselves, the Store list follows them; Orange Pi updated from its screens (AI Chatbot 1.1.0, mFruit OS 1.5.3) |
| 2026-10-12 | [PiSugar 2 on the Orange Pi](2026-10-12-pisugar-orange-pi.md) | no battery shown: header I2C is bus 2 there (bus 1 is HDMI); silent battery chip told apart; device fix verified |
| 2026-10-11 | [AI Chatbot 1.1.0 face](2026-10-11-ai-chatbot-face.md) | lip sync from the voice actually playing, listening/thinking poses; Pi Zero measurements of mouth vs microphone (app framebuffer, not the LCD) |
| 2026-10-10 | [Other distributions](2026-10-10-distro-matrix.md) | Ubuntu 22.04/24.04 and Debian 11/12/13 suites without root; a simulated Raspberry Pi on Ubuntu 24.04; ten bugs fixed (groups, sound card build, polkit 0.105, Python 3.9, Pillow floor, ...) |
| 2026-10-10 | [Battery shown as charging](2026-10-10-battery-charging-judgement.md) | PiSugar 2 (four LEDs) judged charging from voltage noise; new judgement, regression tests with negative control (automated only) |
| 2026-10-10 | [Wi-Fi from a phone](2026-10-10-phone-wifi-setup.md) | PiSugar's sugar-wifi-conf installed and run by mFruit OS; BLE checks from the dev machine against the Orange Pi |
| 2026-10-10 | [Own power management, rename to mFruit OS](2026-10-10-power-management.md) | mFruit power service and PiSugar drivers (automated only; no PiSugar device reachable) |
| 2026-10-05 | [Radio auto-setup](2026-10-05-radio-autosetup.md) | Queued RadioConnect installed by the launcher on the Pi; next-boot radio service verified only with `systemd-analyze` |
| 2026-10-05 | [Online Fruit Store list](2026-10-05-online-catalogue.md) | Store list downloaded from GitHub, bundled fallback; Pi Zero 2 W check with a simulated online-only entry |
| 2026-10-04 | [Radio over the air](2026-10-04-radio-over-the-air.md) | Pi ↔ Orange Pi at 920 MHz: 100% delivery with the backlight at 100%, 0% when dimmed (radio M0 = backlight pin) |
| 2026-10-03 | [Bundled Whisplay driver and offline installation](2026-10-03-bundled-whisplay-driver.md) | Whisplay driver in `drivers/whisplay`, offline packs; dev machine and Orange Pi (no privileged step run) |
| 2026-10-03 | [Fruit Store](2026-10-03-fruit-store.md) | WiFi Config leftover explained; uninstall/delete/reset; Pi check |
| 2026-10-03 | [Radio deaf: LCD DC line](2026-10-03-radio-deaf-dc-line.md) | Messenger "Radio deaf: check M0/M1": root cause, daemon-wrapper fix, Pi check |
| 2026-10-03 | [Keyboard bridge and App installer repair](2026-10-03-keyboard-bridge-and-repair.md) | Jump/Flappy Bird keyboard play and exit; Repair for broken catalogue apps; Pi install |
| 2026-10-02 | [Baseline and launch-window investigation](2026-10-02-baseline-and-launch-window.md) | full suite on a dev machine and the Raspberry Pi; root cause and fix of the intermittent launch-window test; Pi install |
| 2026-10-01 | [Installer validation hand-off](2026-10-01-handoff.md) | previous `CONTINUE.md`, archived verbatim: Raspberry Pi install of `cfe8ac2`, installer validation |
| 2026-09-30 | [Orange Pi checkpoint](2026-09-30-orange-pi-checkpoint.md) | Wi-Fi/RGB follow-up and 1.4.0 deployment on the Orange Pi |
| 2026-09-30 | [Validation](2026-09-30-validation.md) | mFruit OS and companion apps, cleanup, app standards |
| 2026-09-30 | [Settings and package validation](2026-09-30-settings-validation.md) | Settings spacing, package update flows, live install/rollback |
| 2026-09-30 | [Git integration](2026-09-30-git-integration.md) | merging upstream commits across six repositories |
