"""Updater screens. Network work runs through ``os.run_task`` / ``os.start_job``."""

from __future__ import annotations

import logging
import os as filesystem
import time

from mfruitos import OS_APP_ID, OS_NAME, __version__
from mfruitos.apps.registry import SETTINGS_APPS
from mfruitos.launcher.ui.components import Item, back_item, section
from mfruitos.launcher.ui.screens.base import ListScreen
from mfruitos.launcher.ui.screens.dialogs import confirm
from mfruitos.system import system_setup
from mfruitos.updater.version import is_newer, parse_version

log = logging.getLogger(__name__)


def clock(timestamp: float) -> str:
    """"14:05" for today, otherwise as ``when`` says it."""
    then = time.localtime(timestamp)
    now = time.localtime()
    if (then.tm_yday, then.tm_year) == (now.tm_yday, now.tm_year):
        return time.strftime("%H:%M", then)
    return when(timestamp)


def when(timestamp: float) -> str:
    if not timestamp:
        return "never"
    now = time.localtime()
    then = time.localtime(timestamp)
    clock = time.strftime("%H:%M", then)
    if then.tm_yday == now.tm_yday and then.tm_year == now.tm_year:
        return f"today {clock}"
    if time.time() - timestamp < 2 * 86400 and (now.tm_yday - then.tm_yday) in (1, -364, -365):
        return f"yesterday {clock}"
    return time.strftime("%d %b %H:%M", then)


class UpdaterScreen(ListScreen):
    title = "Updater"

    def on_show(self) -> None:
        up = self.os.updater
        if up.check_due() and not up.busy:
            self.os.check_updates(quiet=True)

    def items(self) -> list[Item]:
        os = self.os
        up = os.updater
        self.subtitle = "Checking…" if up.busy else f"Checked {when(up.last_check)}"
        if up.online is False and not up.busy:
            rows = [
                Item("Internet unavailable", kind="info", icon="warning", tone="warning",
                     subtitle="Installed apps remain available"),
                Item("Last check", kind="info", value=when(up.last_check)),
                Item("Retry", lambda: os.check_updates(), icon="refresh"),
            ]
        else:
            rows = []
        infos = up.infos()
        system = infos.get(OS_APP_ID)
        rows.append(self._row(OS_NAME, system, __version__, os.open_system_update))
        for app in os.registry.apps():
            info = infos.get(app.id)
            if app.kind in ("os", "daemon"):
                rows.append(self._row(app.name, info, app.version,
                                      lambda a=app.id: os.open_app_updates(a)))
        count = sum(1 for info in infos.values() if info.channel in ("release", "git")
                    and info.update_available and not info.error)
        if count > 1:
            rows.append(Item(f"Update all ({count})", os.update_all, icon="download", tone="accent"))
        rows += [
            Item("Install app", lambda: os.push(InstallAppScreen(os)), kind="nav", icon="package"),
            Item("Check now", lambda: os.check_updates(), icon="refresh", enabled=not up.busy,
                 subtitle="Checking…" if up.busy else f"Last check {when(up.last_check)}"),
            back_item(),
        ]
        return rows

    @staticmethod
    def _row(name: str, info, installed: str, action) -> Item:
        if info is None:
            return Item(name, action, kind="nav", icon="dot", value=installed or "—", tone="muted")
        if info.update_available:
            value = "new" if info.channel == "git" else f"→ {info.latest}"
            return Item(name, action, kind="nav", icon="up", tone="accent", value=value)
        if info.error and info.error != "offline":
            return Item(name, action, kind="nav", icon="warning", tone="warning",
                        value=installed or "—", subtitle=info.error[:40])
        return Item(name, action, kind="nav", icon="check", tone="success",
                    value=(info.installed.split(" @ ")[-1] if info.channel == "git" else info.installed)
                    or "—")


class AppUpdateScreen(ListScreen):
    def __init__(self, os, app_id: str):
        super().__init__(os)
        self.app_id = app_id

    def on_show(self) -> None:
        app = self.os.registry.get(self.app_id)
        if app is None:
            self.os.pop()
            return
        self.title = app.name

    def items(self) -> list[Item]:
        os = self.os
        app = os.registry.get(self.app_id)
        if app is None:
            return [back_item()]
        info = os.updater.info(app.id)
        if app.kind == "daemon":
            return self._git_items(app, info)
        rows = [Item("Installed", kind="info", value=app.version or "—")]
        if info and info.latest:
            rows.append(Item("Latest", kind="info", value=info.latest,
                             tone="accent" if info.update_available else "success"))
        if info and info.error and info.error != "offline":
            rows.append(Item("Problem", kind="info", subtitle=info.error, tone="warning",
                             icon="warning"))
        if info and info.update_available:
            rows.append(Item(f"Update to {info.latest}",
                             lambda: os.install_app_version(app.id, info.latest), icon="download",
                             tone="accent"))
        if app.repository:
            rows.append(Item("Versions", lambda: os.push(VersionListScreen(os, app.id)), kind="nav",
                             icon="list"))
            rows.append(Item("Reinstall", lambda: os.push(confirm(
                os, "Reinstall?", f"Download and reinstall {app.name} {app.version}.",
                "Reinstall", lambda: os.install_app_version(app.id, app.version), danger=False)),
                icon="refresh", enabled=bool(app.version)))
        if app.previous_version:
            rows.append(Item(f"Roll back to {app.previous_version}", lambda: os.push(confirm(
                os, "Roll back?", f"Switch {app.name} back to {app.previous_version}.",
                "Roll back", lambda: os.rollback_app(app.id), danger=False)), icon="rollback"))
        rows.append(back_item())
        return rows

    def _git_items(self, app, info) -> list[Item]:
        os = self.os
        if info is None or info.channel != "git":
            return [Item("Not managed", kind="info", icon="info",
                         subtitle="Not a git checkout or a package"),
                    Item("How to enable updates", lambda: os.show_message(
                        "Updates", "Give the app a manifest.json and publish GitHub releases, "
                        "or install it from a git clone. See docs/apps/PUBLISHING.md."), kind="nav"),
                    Item("Check now", lambda: os.check_updates(), icon="refresh"),
                    back_item()]
        rows = [Item("Tracking", kind="info", value=info.installed),
                Item("Commit updates", kind="info", tone="muted",
                     subtitle="No versioned releases; follows the branch")]
        if info.latest:
            rows.append(Item("Remote", kind="info", value=info.latest,
                             tone="accent" if info.update_available else "success"))
        if info.error and info.error != "offline":
            rows.append(Item("Problem", kind="info", subtitle=info.error, tone="warning",
                             icon="warning"))
        if info.update_available and not info.error:
            rows.append(Item("Update now", lambda: os.git_update(app.id), icon="download",
                             tone="accent"))
        from mfruitos.updater.gittrack import previous_commit
        previous = previous_commit(os.paths.state_dir, app.id)
        rows.append(Item("Roll back", lambda: os.push(confirm(
            os, "Roll back?", "Reset to the commit before the last update.", "Roll back",
            lambda: os.git_rollback(app.id), danger=False)), icon="rollback",
            enabled=bool(previous), subtitle=None if previous else "No previous update saved"))
        rows.append(Item("Check now", lambda: os.check_updates(), icon="refresh"))
        rows.append(back_item())
        return rows


class VersionListScreen(ListScreen):
    """Available releases for an app (or the OS); select to install that version."""

    def __init__(self, os, app_id: str):
        super().__init__(os)
        self.app_id = app_id
        self.releases = None
        self.error = ""
        self.title = "Versions"

    def on_show(self) -> None:
        if self.releases is not None:
            return
        repository = self._repository()
        self.subtitle = "Loading…"

        def done(releases):
            self.releases = releases
            self.subtitle = f"{len(releases)} available"
            self.redraw()

        def failed(exc):
            self.releases = []
            self.error = str(exc)[:80]
            self.subtitle = ""
            self.redraw()
        self.os.run_task("releases", lambda: self.os.updater.releases_for(repository), done, failed)

    def _repository(self) -> str:
        if self.app_id == OS_APP_ID:
            return self.os.settings.get("system.repository")
        app = self.os.registry.get(self.app_id)
        return app.repository if app else ""

    def _installed(self) -> str:
        if self.app_id == OS_APP_ID:
            return __version__
        app = self.os.registry.get(self.app_id)
        return app.version if app else ""

    def items(self) -> list[Item]:
        if self.releases is None:
            return [Item("Loading releases…", kind="info", icon="refresh"), back_item()]
        if self.error:
            return [Item("Could not load versions", kind="info", icon="warning", tone="warning",
                         subtitle=self.error),
                    Item("Retry", self._retry, icon="refresh"), back_item()]
        if not self.releases:
            return [Item("No published versions", kind="info", icon="info",
                         subtitle="Publish a version tag or release"),
                    Item("Retry", self._retry, icon="refresh"), back_item()]
        installed = parse_version(self._installed())
        rows = []
        for index, release in enumerate(self.releases):
            version = parse_version(release.version)
            tag = "installed" if version == installed else ("latest" if index == 0 else "")
            rows.append(Item(release.version, lambda r=release: self._pick(r), icon="package",
                             value=tag, tone="success" if tag == "installed" else "accent",
                             subtitle=(release.published_at[:10] or release.source)))
        rows.append(back_item())
        return rows

    def _retry(self) -> None:
        self.releases = None
        self.error = ""
        self.on_show()
        self.redraw()

    def _pick(self, release) -> None:
        os = self.os
        installed = parse_version(self._installed())
        target = parse_version(release.version)
        verb = "Reinstall" if target == installed else (
            "Downgrade to" if installed and target < installed else "Update to")
        if self.app_id == OS_APP_ID:
            action = lambda: os.update_system(release.version)
        else:
            action = lambda: os.install_app_version(self.app_id, release.version)
        os.push(confirm(os, f"{verb} {release.version}?",
                        "The current version is kept and restored if anything fails.",
                        verb.split()[0], action, danger=False))


class InstallAppScreen(ListScreen):
    """The Fruit Store list (each app's page is ``store.StoreAppScreen``).

    Opening it downloads the app list again and starts a quick update check
    of mFruit OS and every installed app (``check_updates(quick=True)``), so
    new versions and new apps show up at once. The list has three parts:

    * **Updates** (its heading is the check's status): mFruit OS and each app
      with a newer version, and *Update all* when two or more can be updated
      together. An app's row opens its page on the update.
    * **Available**: apps to install; one this device has not listed before
      says *New*.
    * **On this device**: installed apps, apps saved but not in the menu,
      apps to repair, and uninstalled apps whose data is kept.

    Rows keep their place by app ID, so the selection stays on the same app
    when the check or the new list changes what is above it.
    """
    title = "Fruit Store"

    def __init__(self, os):
        super().__init__(os)
        self.missing: dict = {}          # app id -> device requirements still missing
        self.new_ids: set = set()        # apps listed for the first time on this device
        self._opened = False
        self._ids: list = []             # row IDs of the list last returned

    def _home(self):
        return getattr(getattr(self.os, "paths", None), "home", None)

    def on_show(self) -> None:
        self._check_requirements()
        if not self._opened:             # opened, not uncovered by a page closing
            self._opened = True
            self._note_seen()
            self.check()

    def check(self, asked: bool = False) -> None:
        """Download the list again and check every installed app (and mFruit
        OS). On opening (``asked`` False) the check is silent and follows
        ``updater.auto_check``; *Check again* always checks and says what it
        found."""
        os = self.os
        updater = getattr(os, "updater", None)
        if updater is None:
            return
        if hasattr(updater, "refresh_catalog"):
            def refreshed(changed):
                if changed:
                    self._check_requirements()
                    self._note_seen()
                    self.redraw()

            def failed(exc):
                # Offline or GitHub unavailable: the last list (or the bundled one) stays.
                log.info("Fruit Store list not refreshed: %s", exc)
            os.run_task("catalog-refresh", lambda: updater.refresh_catalog(force=True),
                        refreshed, failed)
        settings = getattr(os, "settings", None)
        if hasattr(os, "check_updates") and (asked or settings is None or
                                             settings.get("updater.auto_check")):
            os.check_updates(quiet=not asked, quick=True)

    def _check_again(self) -> None:
        self.check(asked=True)
        self.redraw()

    def _note_seen(self) -> None:
        from mfruitos.updater import catalog
        home = self._home()
        if not home:
            return
        ids = [item["id"] for item in catalog.entries(home)]

        def done(new):
            if new:
                self.new_ids.update(new)
                self.redraw()
        self.os.run_task("store-seen", lambda: catalog.note_seen(home, ids), done,
                         lambda exc: log.info("Fruit Store seen list not saved: %s", exc))

    def _check_requirements(self) -> None:
        from mfruitos.updater import catalog
        home = self._home()
        needing = [item for item in catalog.entries(home)
                   if item.get("requires") or item.get("system_packages")]
        if not needing:
            return

        def check():
            return {item["id"]: catalog.missing_requirements(item, home) for item in needing}

        def done(missing):
            self.missing = missing
            self.redraw()
        self.os.run_task("app-requirements", check, done, lambda exc: None)

    # ------------------------------------------------------------ the list
    def current_items(self) -> list[Item]:
        items = self.items()
        ids = [item.data.get("id") for item in items]
        if ids != self._ids and 0 <= self.selected < len(self._ids):
            key = self._ids[self.selected]
            if key is not None and key in ids:
                self.selected = ids.index(key)
        self._ids = ids
        return self._settle(items)

    def items(self) -> list[Item]:
        from mfruitos.updater import catalog
        os = self.os
        installed = {a.id for a in os.registry.apps()}
        local = {a.id: a for a in os.registry.all() if a.kind != "system"
                 and a.id not in SETTINGS_APPS}
        catalogue = {item['id']: item for item in catalog.entries(self._home())}
        entries = dict(catalogue)
        for app in local.values():
            entries.setdefault(app.id, dict(id=app.id, name=app.name,
                                           description=app.broken or "Saved on this device"))
        leftovers = {item.id: item for item in os.registry.leftovers()}
        updates, available, device = self._system_update(), [], []
        for app_id, item in entries.items():
            leftover = leftovers.pop(app_id, None)
            if leftover is not None and app_id not in local:
                device.append(self._leftover_row(leftover, catalogue.get(app_id)))
                continue
            saved = local.get(app_id)
            if saved is not None and app_id not in catalogue:
                # Not in the catalogue (sideloaded, adopted daemon apps, ...):
                # its page still offers updates, uninstall and delete.
                added = app_id in installed and not saved.broken
                update = self._update_text(None, saved) if added else None
                if update:
                    updates.append(self._update_row(saved.name, update, app_id))
                    continue
                device.append(Item(saved.name, lambda a=saved.id: self._open(a), kind="nav",
                                   icon="package", data={"id": app_id},
                                   value="Problem" if saved.broken else
                                   (saved.version or "Installed") if added else "On device",
                                   subtitle=saved.broken or saved.description or
                                   item['description'],
                                   tone="warning" if saved.broken else None))
                continue
            # Only catalogue apps reach here broken (saved apps are listed when intact).
            broken = saved is not None and bool(saved.broken)
            present = saved is not None and not broken
            added = app_id in installed and not broken
            pick = lambda i=item, p=present, a=added, b=broken: self._pick(i, p, a, b)
            if added:
                update = self._update_text(item, saved)
                if update:
                    updates.append(self._update_row(item['name'], update, app_id, item))
                else:
                    device.append(Item(item['name'], pick, kind="nav", icon="package",
                                       value=saved.version or "Installed",
                                       subtitle=item['description'], data={"id": app_id}))
            elif present or broken:
                device.append(Item(item['name'], pick, icon="package", data={"id": app_id},
                                   value="Repair" if broken else "On device",
                                   subtitle="App files are missing" if broken else
                                   "Saved; not in the Apps menu",
                                   tone="warning" if broken else "muted"))
            else:
                needs = self.missing.get(app_id)
                available.append(Item(item['name'], pick, icon="download", data={"id": app_id},
                                      value="New" if app_id in self.new_ids else None,
                                      tone="accent" if app_id in self.new_ids else
                                      "warning" if needs else None,
                                      subtitle=self._needs_label(app_id) if needs else
                                      item['description']))
        for leftover in leftovers.values():
            device.append(self._leftover_row(leftover, None))
        available.sort(key=lambda row: row.value != "New")      # stable: list order kept
        return self._sections(updates, available, device)

    def _sections(self, updates: list, available: list, device: list) -> list[Item]:
        os = self.os
        count = len(os.updatable_apps()) if hasattr(os, "updatable_apps") else 0
        if count > 1:
            updates.insert(0, Item(f"Update all ({count})", lambda: os.push(confirm(
                os, f"Update {count} apps?", "Each app keeps its data, and its current "
                "version is restored if anything fails.", "Update all", os.update_all,
                danger=False)), icon="download", tone="accent", data={"id": "update-all"}))
        rows = [section(self._status(bool(updates)))] + updates
        if available:
            rows += [section("Available")] + available
        if device:
            rows += [section("On this device")] + device
        busy = bool(getattr(os.updater, "busy", False))
        rows += [
            section(),
            Item("Check again", self._check_again, icon="refresh", enabled=not busy,
                 data={"id": "check", "disabled_reason": "Checking…"}),
            Item("Update apps", lambda: os.push(UpdaterScreen(os)), kind="nav", icon="updater",
                 subtitle="Versions, roll back, all apps", data={"id": "updater"}),
            Item("More sources", lambda: os.push(DiscoverScreen(os)), kind="nav", icon="search",
                 data={"id": "sources"}),
            Item("Local packages", lambda: os.push(LocalPackagesScreen(os)), kind="nav",
                 icon="package", data={"id": "packages"}),
            back_item(),
        ]
        return rows

    def _status(self, updates: bool) -> str:
        """The first heading: what the last (or running) check found."""
        up = self.os.updater
        if getattr(up, "busy", False):
            return "Checking for updates…"
        last = getattr(up, "last_check", 0)
        if not isinstance(last, (int, float)) or not last:
            return "Updates" if updates else "Not checked yet"
        checked = f"checked {clock(last)}"
        if getattr(up, "online", None) is False:
            return f"Offline · {checked}"
        retry = getattr(up, "retry_at", 0)
        if isinstance(retry, (int, float)) and retry > time.time():
            return f"GitHub busy · again at {time.strftime('%H:%M', time.localtime(retry))}"
        return f"Updates · {checked}" if updates else f"No updates · {checked}"

    def _system_update(self) -> list[Item]:
        info = self.os.updater.info(OS_APP_ID)
        latest = getattr(info, "latest", None)
        if not (isinstance(latest, str) and latest and is_newer(latest, __version__)):
            return []
        return [self._update_row(OS_NAME, f"{__version__} → {latest}", OS_APP_ID,
                                 action=self.os.open_system_update)]

    def _update_text(self, item: dict | None, saved) -> str | None:
        """"<installed> → <newer>" when the list's pin or a release is newer,
        "New commits" for a git checkout behind its branch, else None."""
        from mfruitos.updater import catalog
        info = self.os.updater.info(saved.id)
        if saved.kind == "os":
            newer = self._newest(catalog.newer_version(item, saved.version), info,
                                 saved.version)
            return f"{saved.version or '?'} → {newer}" if newer else None
        if getattr(info, "channel", None) == "git" and getattr(info, "update_available", False) \
                and not getattr(info, "error", ""):
            return "New commits"
        return None

    def _update_row(self, name: str, text: str, app_id: str, item: dict | None = None,
                    action=None) -> Item:
        return Item(name, action or (lambda: self._open(app_id, item, focus_update=True)),
                    kind="nav", icon="up", value="Update", tone="accent", subtitle=text,
                    data={"id": app_id})

    @staticmethod
    def _newest(pinned: str | None, info, installed: str) -> str | None:
        """The newer of the list's pin and the app's own newest release.

        The list's pin follows a release up to an hour later (the hourly
        catalogue sync), while the app's update check sees the release at
        once: the row must not say "Installed" when "Update apps" counts it.
        The release is compared with the installed version, not with the
        check's cached answer, which may predate the last install.
        """
        latest = getattr(info, "latest", None)
        released = latest if isinstance(latest, str) and latest and \
            is_newer(latest, installed or "0") else None
        if released and (pinned is None or is_newer(released, pinned)):
            return released
        return pinned

    def _packages_missing(self, app_id: str) -> bool:
        from mfruitos.updater import catalog
        return any(p.startswith(catalog.PACKAGES_MISSING) for p in self.missing.get(app_id, []))

    def _needs_label(self, app_id: str) -> str:
        return "Needs setup first" if self._packages_missing(app_id) else "Needs radio setup first"

    def _leftover_row(self, leftover, item: dict | None) -> Item:
        return Item(leftover.name, lambda: self._open(leftover.id, item), kind="nav",
                    icon="package", value="Data kept", tone="muted", data={"id": leftover.id},
                    subtitle="Uninstalled; install again or delete its data" if item else
                    "Uninstalled; its data can be deleted")

    def _open(self, app_id: str, item: dict | None = None, focus_update: bool = False) -> None:
        from mfruitos.launcher.ui.screens.store import StoreAppScreen
        self.os.push(StoreAppScreen(self.os, app_id, item, focus_update=focus_update))

    def _pick(self, item: dict, saved: bool, installed: bool, broken: bool = False) -> None:
        os = self.os
        if installed:
            self._open(item['id'], item)
            return
        from mfruitos.updater import catalog
        if not self.missing.get(item['id']):
            needs = ""
        elif self._packages_missing(item['id']):
            # The app's own install check stops until they are installed.
            needs = (f" It needs system packages first: run setup-app.sh {item['id']} once "
                     "over SSH, then install.")
        elif catalog.is_native(item):
            # A native package checks its own dependencies and stops if the
            # radio setup (which installs them) has not run.
            needs = (" Set up the LoRa radio first: run setup-radio.sh once over SSH, "
                     "then install.")
        else:
            needs = (" It needs the LoRa radio, which is not set up yet: run "
                     "setup-radio.sh once over SSH (you can do it afterwards).")
        if broken:
            os.push(confirm(os, item['name'], "This app is registered but its files are missing. "
                            "Download and install it again? Its settings are kept." + needs,
                            "Repair", lambda: os.install_catalog_app(item['id']), danger=False))
            return
        action = (lambda: os.restore_catalog_app(item['id'])) if saved else (
            lambda: os.install_catalog_app(item['id']))
        message = ("Add the saved app to your Apps menu. Its files and data are kept." if saved else
                   "Download and install this app. It will appear in Apps when finished." + needs)
        os.push(confirm(os, item['name'], message, "Add" if saved else "Install", action, danger=False))


class LocalPackagesScreen(ListScreen):
    title = "Packages"

    def __init__(self, os):
        super().__init__(os)
        self.packages = None
        self.error = ""

    def on_show(self) -> None:
        directory = filesystem.path.join(self.os.paths.home, "inbox")

        def read():
            if not filesystem.path.isdir(directory):
                return []
            with filesystem.scandir(directory) as entries:
                return sorted((e.name, e.path) for e in entries if
                              (e.is_file() and e.name.endswith((".tar.gz", ".tgz", ".tar", ".zip")))
                              or (e.is_dir() and filesystem.path.isfile(
                                  filesystem.path.join(e.path, "manifest.json"))))

        def done(packages):
            self.packages = packages
            self.error = ""
            self.redraw()

        def failed(exc):
            self.packages = []
            self.error = str(exc)
            self.redraw()
        self.os.run_task("local-packages", read, done, failed)

    def items(self) -> list[Item]:
        if self.packages is None:
            return [Item("Loading packages…", kind="info"), back_item()]
        rows = [Item(name, lambda p=path, n=name: self.os.push(confirm(
            self.os, "Install package?", f"{n}\nInstall this version, replacing any newer version. "
            "Only install packages you trust.", "Install", lambda: self.os.sideload(p),
            danger=False)), icon="package") for name, path in self.packages]
        if not rows:
            rows.append(Item("No local packages", kind="info", subtitle=self.error or
                             "Add a package to the inbox"))
        rows.append(Item("How to add packages", lambda: self.os.show_message(
            "Package inbox", "Copy an app archive or package folder to:\n"
            "~/.whisplay-os/\ninbox/\nThen choose Refresh."), kind="nav", icon="info"))
        rows += [Item("Refresh", self.on_show, icon="refresh"), back_item()]
        return rows


class DiscoverScreen(ListScreen):
    title = "Discover"

    def __init__(self, os):
        super().__init__(os)
        self.results = None
        self.error = ""

    def on_show(self) -> None:
        if self.results is not None:
            return

        def done(results):
            self.results = results
            self.redraw()

        def failed(exc):
            self.results = []
            self.error = str(exc)[:80]
            self.redraw()
        self.os.run_task("discover", self.os.updater.discover, done, failed)

    def items(self) -> list[Item]:
        if self.results is None:
            return [Item("Searching GitHub…", kind="info", icon="search"), back_item()]
        if self.error:
            return [Item("Search failed", kind="info", icon="warning", tone="warning",
                         subtitle=self.error), back_item()]
        if not self.results:
            return [Item("No apps found", kind="info", icon="info",
                         subtitle=f"topic: {self.os.settings.get('updater.discovery_topic')}"),
                    back_item()]
        installed = {a.repository.lower() for a in self.os.registry.apps() if a.repository}
        rows = []
        for item in self.results:
            url = f"https://github.com/{item['full_name']}"
            done = url.lower() in installed
            rows.append(Item(item["full_name"].split("/")[-1],
                             lambda u=url, n=item["full_name"]: self._install(u, n),
                             icon="package", value="installed" if done else (
                                 f"★{item['stars']}" if item.get("stars") is not None else ""),
                             tone="success" if done else "muted",
                             subtitle=item.get("description") or item["full_name"]))
        rows.append(back_item())
        return rows

    def _install(self, url: str, name: str) -> None:
        os = self.os
        os.push(confirm(os, "Install app?", f"{name}\nThe latest compatible release will be "
                                           f"downloaded, verified and installed.",
                        "Install", lambda: os.install_from_repository(url), danger=False))


class SystemUpdateScreen(ListScreen):
    title = "System update"

    def __init__(self, os, read_setup=system_setup.read_status):
        super().__init__(os)
        self.read_setup = read_setup
        self.setup = None   # system_setup.SetupStatus, read when the screen shows

    def on_show(self) -> None:
        def done(status):
            self.setup = status
            self.redraw()
        self.os.run_task("system setup status", self.read_setup, done, lambda exc: None)

    def _setup_rows(self) -> list[Item]:
        """The system setup (services, permissions, driver) of this version:
        mfruit-system-apply brings it from the release (ADR 0015)."""
        os = self.os
        status = self.setup
        if status is None:
            return []
        if not status.installed:
            return [Item("System setup", lambda: os.show_message(
                "System setup", "This device's services and permissions were set up by an "
                "older installer, so updates cannot change them yet. Once, from a computer, "
                f"run on the device:\n{system_setup.SETUP_COMMAND}\nAfter that, updates "
                "bring them too.", icon="info"),
                kind="nav", icon="warning", tone="warning", subtitle="Needs a computer once")]
        if status.applied(__version__):
            rows = [Item("System setup", kind="info", icon="check", tone="success",
                         subtitle="Restart to finish" if status.reboot_required else "Up to date")]
            if status.reboot_required:
                rows.append(Item("Restart now", lambda: os.push(confirm(
                    os, "Restart now?", "The device restarts to finish the system setup.",
                    "Restart", lambda: os.power_shutdown(reboot=True), danger=False)),
                    icon="refresh", tone="accent"))
            return rows
        mine = parse_version(status.version) == parse_version(__version__)
        if mine and status.result in ("failed", "offline") and status.message:
            subtitle = ("Offline: " if status.result == "offline" else "Failed: ") + status.message
        else:
            subtitle = f"Needed for {__version__}"
        return [Item("System setup", kind="info", icon="warning", tone="warning",
                     subtitle=subtitle[:60]),
                Item("Apply setup", lambda: os.push(confirm(
                    os, "Apply system setup?", f"Services and permissions are brought to "
                    f"{__version__} from its release on GitHub. mFruit OS may restart.", "Apply",
                    os.apply_system_setup, danger=False)), icon="download", tone="accent")]

    def items(self) -> list[Item]:
        os = self.os
        info = os.updater.info(OS_APP_ID)
        # Against the running version, not the cached flag: after an update
        # the cache may still say "available" for the version now running.
        newer = bool(info and isinstance(info.latest, str) and info.latest
                     and is_newer(info.latest, __version__))
        rows = [Item("Current", kind="info", value=__version__)]
        if info and info.latest:
            rows.append(Item("Latest", kind="info", value=info.latest,
                             tone="accent" if newer else "success"))
        if info and info.error:
            rows.append(Item("Problem", kind="info", icon="warning", tone="warning",
                             subtitle=info.error.replace("offline:", "Offline: ")[:60]))
        if info and info.notes:
            rows.append(Item("Changes", lambda: os.show_message(f"{OS_NAME} {info.latest}",
                                                                info.notes), kind="nav",
                             icon="list"))
        if newer:
            rows.append(Item("Update now", lambda: os.push(confirm(
                os, f"Update to {info.latest}?",
                "mFruit OS restarts after the update. If the new version fails to start it is "
                "rolled back automatically.", "Update", lambda: os.update_system(info.latest),
                danger=False)), icon="download", tone="accent"))
        if os.settings.get("system.repository"):
            rows.append(Item("Versions", lambda: os.push(VersionListScreen(os, OS_APP_ID)),
                             kind="nav", icon="list"))
        record = os.installer.read_record(os.paths.system_dir)
        if record.get("previous_dir"):
            version = record.get("previous_version") or "previous build"
            rows.append(Item(f"Roll back to {version}", lambda: os.push(confirm(
                os, "Roll back system?", "Restore the saved build and restart mFruit OS.",
                "Roll back", os.rollback_system, danger=False)), icon="rollback"))
        rows += self._setup_rows()
        rows += [Item("Check now", lambda: os.check_updates(), icon="refresh"), back_item()]
        return rows
