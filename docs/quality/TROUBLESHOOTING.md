# Troubleshooting

Symptoms, where to look and what to do. Reading the launch log is explained in
[Lifecycle](../platform/LIFECYCLE.md#reading-the-lifecycle-log); installation
steps are in [Installation](../platform/INSTALLATION.md).

## First commands

```bash
systemctl status whisplay-os.service whisplay-daemon.service --no-pager
journalctl -u whisplay-os.service -u whisplay-daemon.service -n 150 --no-pager
mfruitctl status                       # launcher state, session, keyboards
tail -n 100 ~/.whisplay-os/logs/launcher.log
tail -n 100 ~/.whisplay-os/logs/updater.log
tail -n 100 ~/.whisplay-os/logs/launch-gate.log
tail -n 100 ~/.whisplay-os/logs/<app-id>.log
mfruitctl screenshot /tmp/screen.png   # what mFruit OS is drawing (not an app's frame)
```

Daemon-managed apps that are not mFruit OS packages may log to
`~/.whisplay-daemon/daemon-app.log` or their own log instead.

## Symptoms

| Symptom | Check / do |
|---|---|
| The daemon's "Opening app…" or desktop still appears | Rerun `install.sh` (adds the daemon drop-in). *Settings → General → Diagnostics* shows *Hardware desktop: background* when active. |
| The hardware desktop shows instead of mFruit OS | `systemctl status whisplay-os`; pick **mFruit OS** on the hardware desktop. *Developer → Daemon desktop* switches there on purpose. |
| "Hardware service unavailable" | The daemon is stopped or failed: `journalctl -u whisplay-daemon -n 50`. *Retry* waits for it; *Restart daemon* restarts it (sudoers rule). |
| Black screen, no sound, or the daemon restarts in a loop | `bash drivers/whisplay/install.sh --check` names the missing part (SPI, sound card, files, service); see [Whisplay driver](../WHISPLAY_DRIVER.md#troubleshooting). |
| "Application failed to start" | *Logs* on that screen, or the app log. Check the app's dependencies before reinstalling. |
| A different app than selected opened, or two apps | Find the `LAUNCH_REQUEST` and its `source` in `launcher.log`; `DENIED` lines in `launch-gate.log` and `INTRUDER` lines show starts mFruit OS blocked. Report with the [bug template](BUG_TEMPLATE.md). |
| `LAUNCH_REFUSED_BY_DAEMON` | The line records who held the screen; usually another app was still closing. Retry. |
| Keys do nothing in an app | SDK apps need SDK 1.2.0 (key hub) and must pass their `app_id`. Apps without the SDK get only Esc (exit) and Space (button) through the keyboard bridge; after updating mFruit OS, restart whisplay-daemon once so the wrapper has `mfruit.app.key`. `mfruitctl status` lists grabbed keyboards. |
| Fruit Store shows **Repair** | The app is registered but its folder is missing; Repair reinstalls it from the catalogue and keeps its settings. |
| Typed keys reach the console | Should not happen while mFruit OS runs (keyboards are grabbed); check Daemon desktop mode, then report. |
| Updater says "Internet unavailable" | Check the network; the check retries after 10 minutes. |
| *System setup: Needs a computer* (Settings → General → Software Update) | The device was installed before 1.6.0. Once, over SSH: `bash ~/.whisplay-os/system/current/scripts/install.sh --system-only` (asks for your password); afterwards System updates bring their system setup ([Installation](../platform/INSTALLATION.md#the-system-setup)). |
| *System setup: Failed* or *Not downloaded* | Its line says why; `/var/lib/mfruit-os/system-setup.log` has the details. *Apply system setup* tries again (it needs internet). `mfruitctl system-setup check` lists what differs on the device without changing anything. |
| "GitHub rate limit reached" | Anonymous access allows 60 requests/hour per IP; set `updater.github_token` ([Configuration](../platform/CONFIGURATION.md)). |
| Settings reset to defaults | A corrupt `settings.json` is kept as `settings.json.broken-<date>` and logged; fix or delete it. |
| Button feels slow | Single clicks wait for the double-click window (300 ms). Lower *Settings → Button → Click speed*, or set double/triple click to *Nothing*. |
| A system update rolled back by itself | The new version failed to start three times; `boot-guard` restored the previous one. See the journal for the failure. |
| Settings → Wi-Fi shows no networks, an old list, or cannot join | `systemd-run --user --pipe --wait nmcli -t -f permission,value general permissions` must show `wifi.scan:yes` and `network-control:yes`; if not, rerun `install.sh` (polkit 0.105, as on Ubuntu 22.04, reads only the `.pkla` file it writes). If `nmcli device` lists the Wi-Fi device as *unmanaged*, netplan owns it: [Ubuntu Server: Wi-Fi and netplan](../platform/INSTALLATION.md#ubuntu-server-wi-fi-and-netplan). |
| An app hears nothing; *Test microphone* says *busy: used by …* | *Settings → Audio → Test microphone* names the program holding the microphone (only one may record from the card). Close that app; a recorder an app left behind after it exited has parent PID 1 in `ps -eo pid,ppid,args`: `kill` it ([KI-21](KNOWN_ISSUES.md#ki-21-processes-an-app-leaves-behind-outlive-its-session)). |
| *Test microphone* or Diagnostics: *Whisplay sound card missing* | The audio chip did not answer when the board started. Restart the device. If it happens again, `dmesg \| grep -E "wm8960\|Ctlr Error"`: `Failed to issue reset` or bus errors point at the I2C bus, for example a battery board on it ([KI-22](KNOWN_ISSUES.md#ki-22-a-pisugar-3-on-the-orange-pi-opi2w-broke-the-whisplay-codecs-i2c)). |
| *Test microphone*: *very quiet* or *no sound at all* | Speak close to the device during the three seconds. If it stays quiet, restart the device and test again; `dmesg \| grep "Boot defaults"` shows whether the audio chip's settings were applied at start-up (*apply failed*: an I2C fault, as above). |
| No sound after a system update | A new kernel; the sound card module was built for the old one. Rerun `bash ~/.whisplay-os/system/current/scripts/install.sh` ([Ubuntu for Raspberry Pi](../platform/INSTALLATION.md#ubuntu-for-raspberry-pi)). |
| `whisplay-daemon.service` fails with status 216/GROUP | The unit names a group the system lacks (Ubuntu for Raspberry Pi has no `gpio`). Rerun `install.sh`: it lists only existing groups. |
| Hotspot Setup: *No hotspot on this device* | The line says why: no Wi-Fi, NetworkManager not managing it (netplan, see the Wi-Fi row above), Wi-Fi turned off, or a chip without access point mode (`nmcli -f WIFI-PROPERTIES device show wlan0`). `python3 -m mfruitos.system.hotspot probe` checks the same without changing anything. |
| Hotspot Setup: *This Wi-Fi chip stops sending as a hotspot* | The kernel found the chip's transmit queue stuck while it was the hotspot (`transmit queue 0 timed out` in `journalctl -k`; the Orange Pi Zero 2W's UWE5622, KI-23): phones see the network but cannot join, so mFruit OS took it down and recorded the chip in `~/.whisplay-os/state/hotspot.json`. Use *Choose a network…* or *Phone Setup*. A system update with another driver or kernel clears it by itself; deleting the file allows one more try. |
| No Wi-Fi after the hotspot went off; only a restart helps | The chip's firmware crashed (`WCN Assert … pri20_offset` in `journalctl -k` on the Orange Pi Zero 2W, KI-23): it happened when the hotspot started during a scan. Hotspot Setup offers the restart (*The Wi-Fi did not come back*); otherwise restart the device. NetworkManager then joins the saved network and the launcher removes the leftover `mfruit-hotspot` profile. On that image `/var/log` is in memory: copy `journalctl -u NetworkManager -u wpa_supplicant` and `journalctl -k` to the home folder before restarting if you can reach the board another way. |
| Hotspot Setup: *Not allowed: apply the system setup* | The polkit grant lacks `wifi.share.*`: Settings → General → Software Update → System setup, or once `bash ~/.whisplay-os/system/current/scripts/install.sh --system-only`. |
| Hotspot Setup: *NetworkManager could not share the network* | NetworkManager's shared mode needs `dnsmasq` (`dnsmasq-base`); the system setup installs it. A system `dnsmasq.service` that is running and listens on every interface takes port 53 from it: `systemctl is-active dnsmasq`; stop it or give it `bind-interfaces` and `except-interface=wlan0`. |
| The phone joined the hotspot but no page opened | Scan code 2 (the screen switches to it once a phone is on). The page opens by itself only with the system setup's DNS rule and port 80 (`http://10.42.0.1/` in code 2, not `:8080`); on Android with mobile data, a page typed in the browser may go out over mobile data. |
| `dnsmasq.service` fails on the Orange Pi | Port 53 is held by the DNS stub at 127.0.0.53; unrelated to mFruit OS. Wi-Fi still works. |

## Running the launcher interactively

```bash
sudo systemctl stop whisplay-os.service
PYTHONDONTWRITEBYTECODE=1 python3 -m mfruitos --debug   # from the checkout; Ctrl-C to stop
sudo systemctl start whisplay-os.service
```

Keep whisplay-daemon running; never run two launchers at once.

## Recovery

- Broken app: *Settings → Apps → app → Roll back*, or uninstall and reinstall.
- Broken mFruit OS version: the boot guard rolls back automatically; manual
  steps are in [Installation](../platform/INSTALLATION.md#manual-rollback-of-a-checkout-installation).
- Remove mFruit OS but keep data: `bash scripts/uninstall.sh`.
