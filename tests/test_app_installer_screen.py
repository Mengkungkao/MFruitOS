"""Catalogue navigation and restoration without a running hardware daemon."""

from types import SimpleNamespace
from unittest.mock import Mock, patch

from helpers import TempHomeTestCase
from mfruitos.apps.registry import AppEntry, AppRegistry
from mfruitos.launcher.services import ScreenServices
from mfruitos.launcher.ui.screens.apps import AppDetailScreen
from mfruitos.launcher.ui.screens.home import HomeScreen
from mfruitos.launcher.ui.screens.settings import WifiScreen
from mfruitos.launcher.ui.screens.store import StoreAppScreen
from mfruitos.launcher.ui.screens.updater import InstallAppScreen, UpdaterScreen
from mfruitos.system.settings import Settings


class AppInstallerScreenTests(TempHomeTestCase):
    def setUp(self):
        super().setUp()
        self.os = ScreenServices()
        self.os.settings = Settings(None)
        self.os.settings.set("apps.clean_menu", True)
        self.os.registry = AppRegistry(self.paths, self.os.settings, "1.4.0")
        self.os.push = Mock()
        self.os.pop = Mock()
        self.os.toast = Mock()
        self.os.flush_settings = Mock()
        self.os.refresh_registry = Mock()
        self.os.updater = Mock(busy=False, last_check=0, online=None, retry_at=0)
        self.os.home_screen = HomeScreen(self.os)
        self.os.home_screen.focus_key = Mock()
        self.os.start_job = Mock()
        self.os.run_task = Mock()
        self.os.check_updates = Mock()
        self.item = dict(id="demo", name="Demo", description="Example app")
        self.catalog = patch("mfruitos.updater.catalog.entries", return_value=[self.item])
        self.catalog.start()
        self.addCleanup(self.catalog.stop)

    def saved(self, app_id="demo", **kwargs):
        entry = AppEntry(app_id, app_id.title(), "daemon", **kwargs)
        self.os.registry._entries[app_id] = entry
        return entry

    def rows(self):
        return InstallAppScreen(self.os).items()

    def row(self, label="Demo", rows=None):
        rows = self.rows() if rows is None else rows
        return next(i for i in rows if i.label == label and i.kind != "section")

    @staticmethod
    def heading(rows, label):
        """The section heading the row ``label`` is listed under."""
        current = None
        for item in rows:
            if item.kind == "section":
                current = item.label
            elif item.label == label:
                return current
        raise AssertionError(f"{label} is not listed")

    def test_opening_the_store_downloads_the_list_in_the_background(self):
        tasks = []
        self.os.run_task = lambda name, fn, done, error=None, lane="quick": tasks.append(
            (name, fn, done, error, lane))
        self.os.check_updates = Mock()
        screen = InstallAppScreen(self.os)
        screen.redraw = Mock()
        screen.on_show()
        name, fn, done, error, lane = next(t for t in tasks if t[0] == "catalog-refresh")
        self.assertEqual(lane, "quick")
        fn()                               # every time it opens, not every 5 minutes
        self.os.updater.refresh_catalog.assert_called_once_with(force=True)
        done(False)
        screen.redraw.assert_not_called()
        done(True)
        screen.redraw.assert_called()
        error(OSError("offline"))          # the last list stays, no error toast
        self.os.toast.assert_not_called()

    def test_home_opens_installer_without_starting_an_install(self):
        entry = next(e for e in self.os.home_screen.entries() if e.key == "os.installer")
        self.os.open_home_entry(entry)
        self.assertIsInstance(self.os.push.call_args.args[0], InstallAppScreen)
        self.os.start_job.assert_not_called()

    def test_download_requires_confirmation_and_success_adds_app(self):
        rows = self.rows()
        row = self.row(rows=rows)
        self.assertEqual((self.heading(rows, "Demo"), row.value, row.subtitle),
                         ("Available", None, "Example app"))
        row.action()
        self.os.start_job.assert_not_called()
        dialog = self.os.push.call_args.args[0]
        self.assertEqual([i.label for i in dialog.items()], ["Cancel", "Install"])
        dialog.items()[1].action()
        call = self.os.start_job.call_args
        self.assertEqual(self.os.settings.get("apps.installed_ids"), [])
        progress = Mock()
        call.args[1](progress)
        self.os.updater.install_catalog.assert_called_once_with("demo", progress)
        call.kwargs["on_success"](SimpleNamespace(app_id="demo", version="1.0.0"))
        self.assertEqual(self.os.settings.get("apps.installed_ids"), ["demo"])
        self.os.updater.mark_installed.assert_called_once_with("demo", "1.0.0")
        self.os.refresh_registry.assert_called_once_with(query_daemon=True)

    def test_broken_catalogue_app_is_offered_for_repair_not_shown_installed(self):
        # The registration exists but the app's folder is gone (seen on the Pi):
        # "Installed" was a dead end; Repair reinstalls from the pinned source.
        self.saved(broken="Working directory missing")
        self.os.settings.set("apps.installed_ids", ["demo"])
        rows = self.rows()
        row = self.row(rows=rows)
        self.assertEqual((self.heading(rows, "Demo"), row.value),
                         ("On this device", "Repair"))
        row.action()
        dialog = self.os.push.call_args.args[0]
        self.assertNotIsInstance(dialog, AppDetailScreen)
        self.assertEqual([i.label for i in dialog.items()], ["Cancel", "Repair"])
        dialog.items()[1].action()
        progress = Mock()
        self.os.start_job.call_args.args[1](progress)
        self.os.updater.install_catalog.assert_called_once_with("demo", progress)

    def test_saved_app_is_restored_without_downloading_or_autostart(self):
        self.saved(enabled=False)
        self.os.settings.set("apps.order", ["other", "demo"])
        self.os.settings.set("apps.installed_ids", ["other"])
        self.os.settings.set_app_flag("demo", "hidden", True)
        self.os.settings.set_app_flag("demo", "autostart", True)
        row = self.row()
        self.assertEqual(row.value, "On device")
        row.action()
        dialog = self.os.push.call_args.args[0]
        self.assertEqual(dialog.items()[1].label, "Add")
        self.assertEqual(self.os.settings.get("apps.installed_ids"), ["other"])
        dialog.items()[1].action()
        self.os.restore_catalog_app("demo")  # Repeated requests do not duplicate IDs.
        self.assertEqual(self.os.settings.get("apps.installed_ids"), ["other", "demo"])
        self.assertEqual(self.os.settings.get("apps.order"), ["other", "demo"])
        flags = self.os.settings.app_flags("demo")
        self.assertTrue(flags["enabled"])
        self.assertFalse(flags["hidden"])
        self.assertFalse(flags["autostart"])
        self.os.start_job.assert_not_called()

    def test_installed_app_opens_management(self):
        self.saved(version="2.1.0")
        self.os.settings.set("apps.installed_ids", ["demo"])
        rows = self.rows()
        row = self.row(rows=rows)
        self.assertEqual((self.heading(rows, "Demo"), row.value, row.kind),
                         ("On this device", "2.1.0", "nav"))
        row.action()
        self.assertIsInstance(self.os.push.call_args.args[0], StoreAppScreen)
        self.os.start_job.assert_not_called()

    def test_a_newer_store_version_is_offered_as_an_update(self):
        """RadioConnect 0.4.0 stayed on the Pi after the Store list moved to
        0.5.0: an app without GitHub releases had no way to update (2026-10-05)."""
        self.item.update(native=True, version="0.5.0")
        self.saved(version="0.4.0")
        self.os.registry._entries["demo"].kind = "os"
        self.os.settings.set("apps.installed_ids", ["demo"])
        self.os.updater.info.return_value = None
        rows = self.rows()
        row = self.row(rows=rows)
        self.assertEqual((row.value, row.subtitle), ("Update", "0.4.0 → 0.5.0"))
        self.assertEqual(self.heading(rows, "Demo"), "Updates")
        row.action()
        page = self.os.push.call_args.args[0]
        self.assertIsInstance(page, StoreAppScreen)
        page.on_show()                     # opened on the update
        update = page.current_items()[page.selected]
        self.assertEqual(update.label, "Update to 0.5.0")
        update.action()
        dialog = self.os.push.call_args.args[0]
        self.assertEqual([i.label for i in dialog.items()], ["Cancel", "Update"])
        self.os.start_job.assert_not_called()
        dialog.items()[1].action()
        self.assertEqual(self.os.start_job.call_args.args[0], "Install app")

    def test_a_newer_release_shows_as_an_update_before_the_list_moves(self):
        """AI Chatbot 1.1.0 was released while the Store list still pinned
        1.0.2: the row said "Installed" next to "Update apps · 1 available"
        (Orange Pi, 2026-10-12). The app's page offers the release."""
        self.item.update(native=True, version="1.0.2")
        self.saved(version="1.0.2")
        self.os.registry._entries["demo"].kind = "os"
        self.os.settings.set("apps.installed_ids", ["demo"])
        self.os.updater.info.return_value = SimpleNamespace(
            channel="release", update_available=True, latest="1.1.0", error="")
        row = self.row()
        self.assertEqual((row.value, row.subtitle), ("Update", "1.0.2 → 1.1.0"))
        row.action()
        page = self.os.push.call_args.args[0]
        self.assertTrue(any(i.label == "Update to 1.1.0" for i in page.items()))
        # an older release than the list's pin does not hide the pin
        self.item.update(version="1.2.0")
        row = self.row()
        self.assertEqual(row.subtitle, "1.0.2 → 1.2.0")
        # and nothing newer anywhere is no update
        self.item.update(version="1.0.2")
        self.os.updater.info.return_value = SimpleNamespace(
            channel="release", update_available=False, latest="1.0.2", error="")
        rows = self.rows()
        self.assertEqual((self.heading(rows, "Demo"), self.row(rows=rows).value),
                         ("On this device", "1.0.2"))

    def test_same_or_older_store_version_is_no_update(self):
        self.os.settings.set("apps.installed_ids", ["demo"])
        self.os.updater.info.return_value = None
        for version, native in (("0.5.0", True), ("0.6.0", True), ("0.4.0", False)):
            with self.subTest(installed=version, native=native):
                self.item.update(native=native, version="0.5.0")
                self.saved(version=version)
                self.os.registry._entries["demo"].kind = "os"
                rows = self.rows()
                self.assertEqual((self.heading(rows, "Demo"), self.row(rows=rows).value),
                                 ("On this device", version))
                page = StoreAppScreen(self.os, "demo", self.item)
                self.assertFalse([i for i in page.items() if i.label.startswith("Update to")])

    def test_restore_rechecks_missing_or_broken_files(self):
        for entry in (None, self.saved(broken="Working directory missing")):
            with self.subTest(entry=entry):
                self.os.registry._entries = {"demo": entry} if entry else {}
                self.os.restore_catalog_app("demo")
                self.assertEqual(self.os.settings.get("apps.installed_ids"), [])
        self.os.flush_settings.assert_not_called()
        self.os.start_job.assert_not_called()

    def test_store_lists_every_app_on_the_device_except_settings_apps(self):
        # No app IDs are special-cased: a leftover daemon app (WiFi Config) or a
        # broken one is listed, so it can be uninstalled from its page.
        self.saved("custom")
        for app_id in ("connectwifi", "whisplay-wifi-config"):
            self.saved(app_id)
        self.saved("broken", broken="App files missing (wifi_config_app.py)")
        rows = self.rows()
        labels = [i.label for i in rows]
        self.assertEqual(labels, ["Not checked yet", "Available", "Demo",
                                  "On this device", "Broken", "Custom", "Whisplay-Wifi-Config",
                                  "", "Check again", "Update apps", "More sources",
                                  "Local packages", "Back"])
        broken = rows[labels.index("Broken")]
        self.assertEqual((broken.value, broken.subtitle),
                         ("Problem", "App files missing (wifi_config_app.py)"))
        broken.action()
        self.assertIsInstance(self.os.push.call_args.args[0], StoreAppScreen)
        next(i for i in self.rows() if i.label == "Update apps").action()
        self.assertIsInstance(self.os.push.call_args.args[0], UpdaterScreen)

    def test_wifi_uses_connectwifi_or_reports_missing_install(self):
        self.os.launch_app = Mock()
        self.os.open_system_page = Mock()
        self.os.show_message = Mock()
        screen = WifiScreen(self.os)
        self.saved("connectwifi")
        screen.choose_network()
        self.os.launch_app.assert_called_once_with("connectwifi", source="settings")
        self.os.registry._entries.clear()
        screen.choose_network()
        self.os.show_message.assert_called_once_with(
            "Wi-Fi", "Install Connect WiFi to choose a network.")
        self.os.open_system_page.assert_not_called()


class CatalogControlTests(TempHomeTestCase):
    """``mfruitctl catalog``: the App installer's Install/Repair from a shell."""

    def setUp(self):
        super().setUp()
        from mfruitos.launcher import ctl_handlers
        self.handle = ctl_handlers.handle
        self.rt = SimpleNamespace(registry=Mock(), tasks=Mock(), router=Mock(),
                                  install_catalog_app=Mock(), run_task=Mock(), updater=Mock())
        self.rt.tasks.busy.return_value = False
        self.rt.tasks.active = {}
        items = [dict(id="demo", name="Demo", description=""), dict(id="other", name="Other", description="")]
        self.catalog = patch("mfruitos.updater.catalog.entries", return_value=items)
        self.catalog.start()
        self.addCleanup(self.catalog.stop)
        self.entries = {"demo": AppEntry("demo", "Demo", "daemon", broken="Working directory missing")}
        self.rt.registry.get.side_effect = self.entries.get

    def test_lists_status_of_each_catalogue_app(self):
        rows = self.handle(self.rt, "catalog", {})["catalog"]
        self.assertEqual([(r["id"], r["status"]) for r in rows], [("demo", "broken"), ("other", "available")])

    def test_installs_or_repairs_through_the_same_job_as_the_screen(self):
        self.assertTrue(self.handle(self.rt, "catalog", {"app_id": "demo"})["ok"])
        self.rt.install_catalog_app.assert_called_once_with("demo")

    def test_refuses_unknown_running_or_busy(self):
        self.assertFalse(self.handle(self.rt, "catalog", {"app_id": "nope"})["ok"])
        self.entries["other"] = AppEntry("other", "Other", "os", running=True)
        self.assertFalse(self.handle(self.rt, "catalog", {"app_id": "other"})["ok"])
        self.rt.tasks.busy.return_value = True
        self.assertFalse(self.handle(self.rt, "catalog", {"app_id": "demo"})["ok"])
        self.rt.install_catalog_app.assert_not_called()


class RadioRequirementTests(AppInstallerScreenTests):
    """Catalogue apps that need the LoRa radio say so before installing."""

    def setUp(self):
        super().setUp()
        self.item["requires"] = ["radio"]
        self.os.run_task = lambda name, fn, done, error=None, lane="quick": done(fn())

    def screen(self, problems):
        with patch("mfruitos.updater.catalog.missing_requirements", return_value=problems):
            screen = InstallAppScreen(self.os)
            screen.redraw = Mock()
            screen.on_show()
        return screen

    def test_missing_radio_setup_is_shown_and_explained_before_install(self):
        screen = self.screen(["The radio is not set up"])
        row = self.row(rows=screen.items())
        self.assertEqual((row.value, row.subtitle, row.tone),
                         (None, "Needs radio setup first", "warning"))
        row.action()
        dialog = self.os.push.call_args.args[0]
        self.assertIn("LoRa radio", dialog.message)
        self.assertEqual(dialog.items()[1].label, "Install")     # still installable

    def test_a_native_radio_app_asks_for_the_radio_setup_before_installing(self):
        self.item.update(native=True, version="0.4.0")
        self.row(rows=self.screen(["The radio is not set up"]).items()).action()
        dialog = self.os.push.call_args.args[0]
        self.assertIn("Set up the LoRa radio first", dialog.message)

    def test_ready_radio_shows_the_normal_description(self):
        row = self.row(rows=self.screen([]).items())
        self.assertEqual(row.subtitle, "Example app")

    def test_shipped_catalogue_requirements_are_known(self):
        from mfruitos.updater import catalog
        self.catalog.stop()
        try:
            catalog.bundled.cache_clear()
            needs = {item["id"]: catalog.requirements(item) for item in catalog.entries()}
        finally:
            self.catalog.start()
        self.assertEqual(needs["radioconnect"], ["radio"])
        self.assertEqual(needs["whisplay-crypto-dashboard"], [])
        with self.assertRaises(catalog.CatalogError):
            catalog.requirements({"id": "x", "requires": ["jetpack"]})
