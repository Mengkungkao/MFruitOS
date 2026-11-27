"""``mfruitctl`` — control mFruit OS from a shell.

    mfruitctl status                  show launcher state
    mfruitctl apps                    list installed apps
    mfruitctl launch <app_id>         open an app
    mfruitctl install <github repo>   install an app from GitHub (progress on the device)
    mfruitctl sideload <path>         install a local package (.tar.gz/.zip/folder)
    mfruitctl catalog                 list the Fruit Store catalogue (available/installed/broken;
                                      also downloads the online list in the background)
    mfruitctl catalog <app_id>        install or repair a catalogue app
    mfruitctl uninstall <app_id>      remove an app; its data is kept
    mfruitctl delete <app_id>         delete the data kept for an uninstalled app
    mfruitctl reset <app_id>          delete an installed app's data (fresh start)
    mfruitctl rollback <app_id>       switch an app back to its previous version
    mfruitctl jobs                    show the running install/update job
    mfruitctl check                   check for updates
    mfruitctl reload                  rescan apps
    mfruitctl tap|double|hold|quad    simulate a gesture
    mfruitctl next|prev|select|back   simulate a navigation action
    mfruitctl key up|down|enter|...   simulate a key on a keyboard (up down left right
                                      tab enter escape home space)
    mfruitctl screenshot <file.png>   save the current screen
    mfruitctl restart                 restart the launcher
    mfruitctl summon                  bring mFruit OS to the front (daemon desktop entry)
    mfruitctl release                 hand the screen back to the daemon (systemd ExecStopPost)
    mfruitctl wifi-setup [start|stop] Wi-Fi from a phone (PiSugar app over Bluetooth): run it
                                      without the screen, or show its state and key
    mfruitctl hotspot [start|stop]    Wi-Fi setup from a hotspot (scan the code on the screen):
                                      run it without the screen, or show its state, name and
                                      password. Over Wi-Fi, start ends this SSH session
    mfruitctl power                   battery state and power settings (mfruit-power.service)
    mfruitctl power set KEY VALUE     change a power setting, e.g. safe_shutdown_level 10
    mfruitctl power shutdown|reboot   power off or restart safely
    mfruitctl power probe             look for the battery board again
    mfruitctl power clock save|load   battery board clock <- system / system <- board
    mfruitctl system-setup            the system setup (services, permissions, driver) of
                                      this version: applied or not, and the last result
    mfruitctl system-setup check      compare it with this device (read-only;
                                      scripts/install.sh --check-system)
    mfruitctl system-setup apply      apply it from this version's release (as on the device:
                                      Settings > General > Software Update > System setup)
"""

from __future__ import annotations

import json
import sys

from mfruitos import OS_APP_ID
from mfruitos.paths import resolve_paths

GESTURE_ALIASES = {"tap": "single_click", "double": "double_click", "triple": "triple_click",
                   "hold": "long_press", "quad": "quad_click"}
ACTION_ALIASES = {"next": "next", "prev": "previous", "previous": "previous", "select": "select",
                  "back": "back", "home": "home"}


def _release() -> int:
    """Used by systemd after the launcher stops: if mFruit OS still owns the
    screen (crash), ask the daemon to reclaim it so the device never freezes."""
    from mfruitos.daemon.client import DaemonError, WhisplayDaemonClient
    from mfruitos.system.settings import Settings
    paths = resolve_paths()
    settings = Settings(paths.settings_file)
    settings.load()
    client = WhisplayDaemonClient(settings.get("daemon.socket_path"), timeout=2.0)
    try:
        if client.ping().get("foreground_app_id") == OS_APP_ID:
            client.request_exit(OS_APP_ID)
            print("asked whisplay-daemon to reclaim the screen")
    except DaemonError as exc:
        print(f"daemon not reachable: {exc}")
    return 0


def _system_setup(action: str) -> int:
    """Status and check run here; apply goes through the launcher (a job)."""
    import os
    import subprocess
    from dataclasses import asdict

    from mfruitos import __version__
    from mfruitos.system import system_setup
    if action == "check":
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return subprocess.call(["bash", os.path.join(root, "scripts", "install.sh"), "--check-system"])
    status = system_setup.read_status()
    print(json.dumps(dict(asdict(status), running=__version__, applied=status.applied(__version__),
                          log=system_setup.LOG_FILE), indent=2))
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0
    command, rest = argv[0], argv[1:]
    if command == "release":
        return _release()
    if command == "system-setup" and (not rest or rest[0] in ("status", "check")):
        return _system_setup(rest[0] if rest else "status")
    if command == "power":
        # The power service is its own process with its own socket.
        from mfruitos.power.__main__ import main as power_main
        return power_main(rest or ["status"])

    from mfruitos.launcher.control import send
    if command in GESTURE_ALIASES:
        cmd, args = "gesture", {"name": GESTURE_ALIASES[command]}
    elif command in ACTION_ALIASES:
        cmd, args = "action", {"name": ACTION_ALIASES[command]}
    elif command == "key" and rest:
        cmd, args = "key", {"name": rest[0]}
    elif command == "press":
        cmd, args = "button", {"pressed": True}
    elif command == "unpress":
        cmd, args = "button", {"pressed": False}
    elif command == "launch" and rest:
        cmd, args = "launch", {"app_id": rest[0]}
    elif command == "install" and rest:
        cmd, args = "install", {"repository": rest[0]}
    elif command == "sideload" and rest:
        cmd, args = "sideload", {"path": rest[0]}
    elif command in ("uninstall", "delete", "reset", "rollback") and rest:
        cmd, args = command, {"app_id": rest[0]}
    elif command == "wifi-setup":
        cmd, args = "wifi-setup", {"action": rest[0] if rest else "status"}
    elif command == "hotspot":
        cmd, args = "hotspot", {"action": rest[0] if rest else "status"}
    elif command == "system-setup" and rest[0] == "apply":
        cmd, args = "system-setup", {}
    elif command == "catalog":
        cmd, args = "catalog", {"app_id": rest[0] if rest else ""}
    elif command == "screenshot":
        cmd, args = "screenshot", {"path": rest[0] if rest else "/tmp/mfruit-screen.png"}
    elif command == "check":
        cmd, args = "check-updates", {}
    elif command in ("status", "apps", "reload", "restart", "summon", "jobs"):
        cmd, args = command, {}
    else:
        print(f"unknown command: {' '.join(argv)}\n\n{__doc__.strip()}", file=sys.stderr)
        return 2
    try:
        response = send(resolve_paths().control_socket, cmd, args)
    except OSError as exc:
        print(f"mFruit OS is not running ({exc})", file=sys.stderr)
        return 1
    print(json.dumps(response, indent=2))
    return 0 if response.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
