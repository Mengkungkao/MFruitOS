"""The Fruit Store checks every app each time it opens (ADR 0017).

The owner asked for new versions and new apps to show as soon as the Store
opens (2026-11-28): mCode 0.3.0 was on GitHub while the Store still offered
0.1.8, because installed apps were checked only every 12 hours. A full check
asks GitHub's API once per app, and every device at home shares 60 API calls
an hour, so the Store's check reads each repository's release page (no API
call) and asks the API only about a release it has not seen. GitHub and the
daemon are faked; no network.
"""
import threading
import time
from types import SimpleNamespace
from unittest import mock
from unittest.mock import Mock, patch

from helpers import TempHomeTestCase
from mfruitos import OS_APP_ID, __version__
from mfruitos.apps.registry import AppEntry, AppRegistry
from mfruitos.launcher.services import CHECK_TASK, ScreenServices
from mfruitos.launcher.tasks import TaskRunner
from mfruitos.launcher.ui.screens.home import HomeScreen
from mfruitos.launcher.ui.screens.store import StoreAppScreen
from mfruitos.launcher.ui.screens.updater import InstallAppScreen
from mfruitos.system.settings import Settings
from mfruitos.updater import catalog
from mfruitos.updater.github import GitHubError, NotFoundError, OfflineError, Release
from mfruitos.updater.service import NO_RELEASES, UpdateInfo, UpdateService

NOW = 1_795_000_000.0
OS_REPO = "https://github.com/Mengkungkao/MFruitOS"
APP_REPO = "https://github.com/Mengkungkao/demo"


def releases(*versions):
    return [Release(v, f"v{v}", tarball_url="https://api.github.com/x") for v in versions]


class QuickCheckTests(TempHomeTestCase):
    """UpdateService.check(quick=True): the release page first, the API only when needed."""

    def setUp(self):
        super().setUp()
        self.settings = Settings(None)
        self.settings.set("system.repository", OS_REPO)
        self.github = Mock()
        self.lists = {"MFruitOS": releases(__version__), "demo": releases("1.1.0", "1.0.0")}
        self.pages = {"MFruitOS": f"v{__version__}", "demo": "v1.1.0"}
        self.github.releases.side_effect = lambda owner, repo, pre=False, **kw: self.lists[repo]

        def page(owner, repo):
            value = self.pages[repo]
            if isinstance(value, Exception):
                raise value
            return value
        self.github.latest_release_tag.side_effect = page
        self.app = AppEntry("demo", "Demo", "os", version="1.0.0", repository=APP_REPO)
        self.service = UpdateService(self.paths, self.settings, self.github, Mock(), __version__)

    def check(self, at, quick=True, app=None):
        with mock.patch("time.time", return_value=at):
            return self.service.check([app or self.app], quick=quick)

    def api_calls(self):
        return [c.args[1] for c in self.github.releases.call_args_list]

    def test_an_unchanged_release_is_not_asked_from_the_api_again(self):
        self.check(NOW, quick=False)
        self.assertEqual(self.api_calls(), ["MFruitOS", "demo"])
        self.check(NOW + 60)
        self.assertEqual(self.api_calls(), ["MFruitOS", "demo"], "no API call")
        info = self.service.info("demo")
        self.assertEqual((info.latest, info.update_available), ("1.1.0", True))
        self.assertEqual(info.versions, ["1.1.0", "1.0.0"])
        self.assertEqual(info.checked_at, NOW, "keeps the time of its lookup")
        self.assertEqual(self.service.last_check, NOW + 60)
        # survives a restart through the cache
        again = UpdateService(self.paths, self.settings, self.github, Mock(), __version__)
        self.assertEqual(again.info("demo").latest, "1.1.0")

    def test_a_new_release_is_found_at_once(self):
        """mCode 0.3.0: released, and the Store still offered 0.1.8."""
        self.check(NOW, quick=False)
        self.lists["demo"] = releases("1.2.0", "1.1.0", "1.0.0")
        self.pages["demo"] = "v1.2.0"
        self.check(NOW + 60)
        self.assertEqual(self.api_calls(), ["MFruitOS", "demo", "demo"])
        info = self.service.info("demo")
        self.assertEqual((info.latest, info.update_available, info.checked_at),
                         ("1.2.0", True, NOW + 60))

    def test_a_lookup_older_than_the_check_interval_is_made_again(self):
        # The page cannot show tags or a newer release that is not marked latest.
        self.check(NOW, quick=False)
        self.check(NOW + 12 * 3600)
        self.assertEqual(self.api_calls(), ["MFruitOS", "demo"] * 2)
        self.github.latest_release_tag.assert_not_called()

    def test_with_pre_releases_on_the_api_is_always_asked(self):
        self.settings.set("updater.include_prereleases", True)
        self.check(NOW, quick=False)
        self.check(NOW + 60)
        self.assertEqual(self.api_calls(), ["MFruitOS", "demo"] * 2)

    def test_without_an_earlier_lookup_the_api_is_asked(self):
        self.check(NOW)
        self.assertEqual(self.api_calls(), ["MFruitOS", "demo"])
        self.github.latest_release_tag.assert_not_called()

    def test_the_full_check_never_trusts_the_release_page(self):
        self.check(NOW, quick=False)
        self.check(NOW + 60, quick=False)
        self.assertEqual(self.api_calls(), ["MFruitOS", "demo"] * 2)
        self.github.latest_release_tag.assert_not_called()

    def test_an_update_installed_since_is_no_update(self):
        self.check(NOW, quick=False)
        self.check(NOW + 60, app=AppEntry("demo", "Demo", "os", version="1.1.0",
                                          repository=APP_REPO))
        self.assertFalse(self.service.info("demo").update_available)

    def test_offline_is_reported_as_offline(self):
        self.check(NOW, quick=False)
        self.pages["MFruitOS"] = OfflineError("cannot reach GitHub")
        self.check(NOW + 60)
        self.assertIs(self.service.online, False)
        self.assertEqual(self.service.info("demo").error, "offline")
        self.assertEqual(self.api_calls(), ["MFruitOS", "demo"])

    def test_an_unclear_release_page_falls_back_to_the_api(self):
        self.check(NOW, quick=False)
        self.pages["demo"] = GitHubError("unexpected redirect to /elsewhere")
        self.check(NOW + 60)
        self.assertEqual(self.api_calls(), ["MFruitOS", "demo", "demo"])

    def test_a_repository_without_releases_is_not_asked_again(self):
        """The adopted BTC Dashboard has no releases: two API calls each time."""
        self.lists["demo"] = []
        self.github.tags.return_value = []
        self.check(NOW, quick=False)
        self.assertEqual(self.service.info("demo").error, NO_RELEASES)
        self.pages["demo"] = None
        self.check(NOW + 60)
        self.assertEqual(self.api_calls(), ["MFruitOS", "demo"])
        self.assertEqual(self.service.info("demo").error, NO_RELEASES)
        # its first release is looked up
        self.pages["demo"] = "v1.0.1"
        self.lists["demo"] = releases("1.0.1")
        self.check(NOW + 120)
        self.assertEqual(self.service.info("demo").latest, "1.0.1")

    def test_a_missing_repository_is_not_asked_again(self):
        def lookup(owner, repo, pre=False, **kw):
            if repo == "demo":
                raise NotFoundError("not found")
            return self.lists[repo]
        self.github.releases.side_effect = lookup
        self.check(NOW, quick=False)
        self.pages["demo"] = NotFoundError("not found")
        self.check(NOW + 60)
        self.assertEqual(self.api_calls(), ["MFruitOS", "demo"])
        self.assertEqual(self.service.info("demo").error, "Repository not found")

    def test_mfruit_os_is_checked_the_same_way(self):
        self.check(NOW, quick=False)
        self.lists["MFruitOS"] = releases("9.0.0", __version__)
        self.pages["MFruitOS"] = "v9.0.0"
        self.check(NOW + 60)
        system = self.service.info(OS_APP_ID)
        self.assertEqual((system.latest, system.update_available), ("9.0.0", True))


class JobsWaitForTheCheckTests(TempHomeTestCase):
    """An install chosen while the Store's check runs waits for it, instead of
    "Another update is running"."""

    def services(self, tasks):
        os_ = ScreenServices()
        os_.tasks = tasks
        os_.push, os_.toast, os_.led, os_.backlight = Mock(), Mock(), Mock(), Mock()
        os_.loop = SimpleNamespace(post=lambda fn, *a: fn(*a), call_later=Mock())
        os_.refresh_registry, os_.request_render = Mock(), Mock()
        os_.paths = self.paths
        return os_

    def test_an_install_queues_behind_the_update_check(self):
        tasks = TaskRunner(lambda fn, *a: fn(*a))
        tasks.start(lanes=("jobs",))
        self.addCleanup(tasks.stop)
        os_ = self.services(tasks)
        release, started = threading.Event(), threading.Event()
        installed = threading.Event()

        def check():
            started.set()
            self.assertTrue(release.wait(10))
        tasks.submit(CHECK_TASK, check, None, None, lane="jobs")
        self.assertTrue(started.wait(10))
        order = []

        def work(progress):
            order.append("install")
            installed.set()
            return "ok"
        screen = os_.start_job("Install app", work, lambda r: "done")
        self.assertIsNotNone(screen, "not refused")
        self.assertEqual(screen.detail, "Waiting for the update check…")
        os_.toast.assert_not_called()
        self.assertFalse(installed.is_set(), "the check runs first")
        order.append("check done")
        release.set()
        self.assertTrue(installed.wait(10))
        self.assertEqual(order, ["check done", "install"])

    def test_a_job_never_waits_behind_another_job(self):
        tasks = TaskRunner(lambda fn, *a: fn(*a))
        tasks.submit = Mock()
        for running, pending in (("Install app", 0), (CHECK_TASK, 1)):
            with self.subTest(running=running, pending=pending):
                tasks.active["jobs"] = running
                tasks.pending = Mock(return_value=pending)
                os_ = self.services(tasks)
                self.assertIsNone(os_.start_job("Install app", Mock(), Mock()))
                os_.toast.assert_called_once_with("Another update is running")
                tasks.submit.assert_not_called()

    def test_check_updates_quick_asks_for_a_quick_check(self):
        tasks = TaskRunner(lambda fn, *a: fn(*a))          # not started: inline
        os_ = self.services(tasks)
        os_.registry = Mock()
        os_.registry.apps.return_value = [AppEntry("demo", "Demo", "os")]
        os_.updater = Mock(online=True)
        os_.request_render = Mock()
        os_.install_pending_apps = Mock()
        os_.check_updates(quiet=True, quick=True)
        os_.updater.check.assert_called_once_with(os_.registry.apps.return_value, quick=True)
        os_.check_updates(quiet=True)
        os_.updater.check.assert_called_with(os_.registry.apps.return_value)


class SeenListTests(TempHomeTestCase):
    def test_new_apps_are_the_ones_never_listed_before(self):
        home = self.paths.home
        self.assertEqual(catalog.note_seen(home, ["a", "b"]), [], "first visit: nothing new")
        self.assertEqual(catalog.note_seen(home, ["a", "b", "c"]), ["c"])
        self.assertEqual(catalog.note_seen(home, ["a", "b", "c"]), [])
        self.assertEqual(catalog.note_seen(home, ["c"]), [], "a removed app is remembered")
        self.assertEqual(catalog.note_seen(home, ["a"]), [])

    def test_an_unreadable_record_starts_again_without_new(self):
        home = self.paths.home
        self.write_json(catalog.seen_file(home), {"ids": "oops"})
        self.assertEqual(catalog.note_seen(home, ["a"]), [])
        self.assertEqual(catalog.note_seen(home, ["a", "b"]), ["b"])


def store_item(app_id, name, version="1.0.0"):
    return dict(id=app_id, name=name, description=f"{name} app", native=True, version=version)


class StoreListTests(TempHomeTestCase):
    """The Store list: what opening it starts, and its three parts."""

    def setUp(self):
        super().setUp()
        os_ = self.os = ScreenServices()
        os_.paths = self.paths
        os_.settings = Settings(None)
        os_.registry = AppRegistry(self.paths, os_.settings, "1.4.0")
        os_.push, os_.pop, os_.toast = Mock(), Mock(), Mock()
        os_.check_updates = Mock()
        os_.update_all = Mock()
        os_.open_system_update = Mock()
        os_.git_update = Mock()
        self.tasks = []
        os_.run_task = lambda name, fn, done, error=None, lane="quick": self.tasks.append(
            (name, fn, done))
        self.infos = {}
        self.now = time.time()
        os_.updater = Mock(busy=False, online=True, retry_at=0, last_check=self.now)
        os_.updater.info.side_effect = self.infos.get
        os_.updater.update_count.side_effect = lambda: sum(
            1 for i in self.infos.values() if i.update_available)
        self.items = [store_item("alpha", "Alpha"), store_item("beta", "Beta"),
                      store_item("gamma", "Gamma")]
        patcher = patch("mfruitos.updater.catalog.entries", side_effect=lambda home=None:
                        list(self.items))
        patcher.start()
        self.addCleanup(patcher.stop)

    def installed(self, app_id, version, kind="os"):
        self.os.registry._entries[app_id] = AppEntry(app_id, app_id.title(), kind,
                                                     version=version)
        self.os.settings.set("apps.installed_ids",
                             self.os.settings.get("apps.installed_ids") + [app_id])

    def update(self, app_id, installed, latest, channel="release"):
        self.infos[app_id] = UpdateInfo(app_id, app_id.title(), channel, installed=installed,
                                        latest=latest, update_available=True)

    def run_tasks(self, name):
        for task in [t for t in self.tasks if t[0] == name]:
            self.tasks.remove(task)
            task[2](task[1]())

    def open(self):
        screen = InstallAppScreen(self.os)
        screen.redraw = Mock()
        screen.on_show()
        return screen

    @staticmethod
    def layout(rows):
        return [(i.kind == "section" and "#" or "") + str(i.label) for i in rows]

    def test_opening_checks_every_app_once_per_visit(self):
        screen = self.open()
        self.os.check_updates.assert_called_once_with(quiet=True, quick=True)
        self.assertTrue(any(t[0] == "catalog-refresh" for t in self.tasks))
        screen.on_hide()                    # an app's page opened ...
        screen.on_show()                    # ... and closed: no second check
        self.os.check_updates.assert_called_once()
        self.open()                         # opened again from Home
        self.assertEqual(self.os.check_updates.call_count, 2)

    def test_with_automatic_checks_off_only_check_again_checks(self):
        self.os.settings.set("updater.auto_check", False)
        screen = self.open()
        self.os.check_updates.assert_not_called()
        next(i for i in screen.items() if i.label == "Check again").action()
        # asked for: it says what it found, or that the updater is busy
        self.os.check_updates.assert_called_once_with(quiet=False, quick=True)

    def test_updates_come_first_then_available_then_this_device(self):
        self.installed("alpha", "1.0.0")
        self.installed("beta", "1.0.0")
        self.installed("zeta", "2.0.0")          # sideloaded: not in the list
        self.update("alpha", "1.0.0", "1.2.0")
        self.update("zeta", "2.0.0", "2.1.0")
        screen = self.open()
        rows = screen.items()
        self.assertEqual(self.layout(rows), [
            f"#Updates · checked {time.strftime('%H:%M', time.localtime(self.now))}",
            "Update all (2)", "Alpha", "Zeta",
            "#Available", "Gamma",
            "#On this device", "Beta",
            "#", "Check again", "Update apps", "More sources", "Local packages", "Back"])
        alpha = rows[2]
        self.assertEqual((alpha.value, alpha.subtitle), ("Update", "1.0.0 → 1.2.0"))
        self.assertEqual(screen.current_items()[screen.selected].label, "Update all (2)",
                         "the first thing to do is selected")
        rows[1].action()
        dialog = self.os.push.call_args.args[0]
        self.assertEqual([i.label for i in dialog.items()], ["Cancel", "Update all"])
        self.os.update_all.assert_not_called()
        dialog.items()[1].action()
        self.os.update_all.assert_called_once()

    def test_an_app_to_repair_is_not_counted_as_an_update(self):
        """A preview showed "Update all (3)" above one update row: the other two
        apps' files were missing."""
        self.installed("alpha", "1.0.0")
        self.installed("beta", "1.0.0")
        self.os.registry._entries["beta"].broken = "App files missing (./run.sh)"
        self.update("alpha", "1.0.0", "1.2.0")
        self.update("beta", "1.0.0", "1.2.0")
        rows = self.open().items()
        labels = [i.label for i in rows]
        self.assertNotIn("Update all (2)", labels)
        beta = rows[labels.index("Beta")]
        self.assertEqual(beta.value, "Repair")
        self.assertLess(labels.index("On this device"), labels.index("Beta"))
        self.assertEqual([a.id for a, _ in self.os.updatable_apps()], ["alpha"])

    def test_one_update_opens_its_page_on_the_update(self):
        self.installed("alpha", "1.0.0")
        self.update("alpha", "1.0.0", "1.2.0")
        rows = self.open().items()
        self.assertNotIn("Update all (1)", [i.label for i in rows])
        next(i for i in rows if i.label == "Alpha").action()
        page = self.os.push.call_args.args[0]
        self.assertIsInstance(page, StoreAppScreen)
        page.on_show()
        self.assertEqual(page.current_items()[page.selected].label, "Update to 1.2.0")

    def test_a_git_checkout_behind_its_branch_is_an_update(self):
        self.installed("walkie", "", kind="daemon")
        self.update("walkie", "main @ 0b35885", "main @ 4c1d2e9", channel="git")
        rows = self.open().items()
        row = next(i for i in rows if i.label == "Walkie")
        self.assertEqual((row.value, row.subtitle), ("Update", "New commits"))
        row.action()
        page = self.os.push.call_args.args[0]
        page.on_show()
        update = page.current_items()[page.selected]
        self.assertEqual(update.label, "Update now")
        update.action()
        self.os.git_update.assert_called_once_with("walkie")

    def test_a_newer_mfruit_os_is_listed_with_the_apps(self):
        self.infos[OS_APP_ID] = UpdateInfo(OS_APP_ID, "mFruit OS", "system",
                                           installed=__version__, latest="99.0.0",
                                           update_available=True)
        rows = self.open().items()
        row = rows[1]
        self.assertEqual((row.label, row.subtitle), ("mFruit OS", f"{__version__} → 99.0.0"))
        row.action()
        self.os.open_system_update.assert_called_once()
        # the version now running is no update (the cache may say otherwise)
        self.infos[OS_APP_ID].latest = __version__
        self.assertNotIn("mFruit OS", [i.label for i in self.open().items()])

    def test_the_first_heading_says_what_the_check_found(self):
        today = time.time()
        self.os.updater.last_check = today
        clock = time.strftime("%H:%M", time.localtime(today))
        cases = [(dict(busy=True), "Checking for updates…"),
                 (dict(online=False), f"Offline · checked {clock}"),
                 (dict(retry_at=today + 600), "GitHub busy · again at " +
                  time.strftime("%H:%M", time.localtime(today + 600))),
                 (dict(), f"No updates · checked {clock}"),
                 (dict(last_check=0), "Not checked yet")]
        for changes, heading in cases:
            with self.subTest(heading=heading):
                updater = Mock(busy=False, online=True, retry_at=0, last_check=today)
                updater.info.side_effect = self.infos.get
                for key, value in changes.items():
                    setattr(updater, key, value)
                self.os.updater = updater
                self.assertEqual(self.open().items()[0].label, heading)

    def test_apps_new_since_the_last_visit_say_new_and_come_first(self):
        first = self.open()                                         # first visit
        self.run_tasks("store-seen")
        self.assertFalse([i for i in first.items() if i.value == "New"],
                         "the first visit (after an OS update, too) shows nothing as new")
        self.items.append(store_item("delta", "Delta"))             # added to the list later
        screen = self.open()
        self.run_tasks("store-seen")
        rows = screen.items()
        available = rows[[str(i.label) for i in rows].index("Available") + 1:]
        self.assertEqual([(i.label, i.value) for i in available[:4]],
                         [("Delta", "New"), ("Alpha", None), ("Beta", None), ("Gamma", None)])
        screen = self.open()                                        # the next visit
        self.run_tasks("store-seen")
        self.assertFalse([i for i in screen.items() if i.value == "New"])

    def test_an_app_added_while_the_store_is_open_says_new(self):
        screen = self.open()
        self.run_tasks("store-seen")
        self.items.append(store_item("delta", "Delta"))
        self.os.updater.refresh_catalog.return_value = True
        self.run_tasks("catalog-refresh")                           # the new list arrives
        self.run_tasks("store-seen")
        self.assertEqual(next(i for i in screen.items() if i.label == "Delta").value, "New")

    def test_the_selection_stays_on_its_app_when_the_list_changes(self):
        self.installed("alpha", "1.0.0")
        screen = self.open()
        while screen.current_items()[screen.selected].label != "Gamma":
            screen.handle("next")
        # The check finishes and puts an update above it.
        self.update("alpha", "1.0.0", "1.2.0")
        self.assertEqual(screen.current_items()[screen.selected].label, "Gamma")
        screen.handle("next")
        self.assertEqual(screen.current_items()[screen.selected].label, "Check again")


class HomeStoreEntryTests(TempHomeTestCase):
    def test_home_shows_on_the_fruit_store_what_its_updates_list_holds(self):
        os_ = ScreenServices()
        os_.settings = Settings(None)
        os_.registry = AppRegistry(self.paths, os_.settings, "1.4.0")
        infos = {}
        os_.updater = Mock()
        os_.updater.info.side_effect = infos.get
        for app_id, broken in (("alpha", ""), ("beta", "App files missing (./run.sh)")):
            os_.registry._entries[app_id] = AppEntry(app_id, app_id.title(), "os",
                                                     version="1.0.0", broken=broken)
            infos[app_id] = UpdateInfo(app_id, app_id.title(), "release", installed="1.0.0",
                                       latest="1.1.0", update_available=True)
        infos[OS_APP_ID] = UpdateInfo(OS_APP_ID, "mFruit OS", "system", latest="99.0.0",
                                      update_available=True)
        os_.settings.set("apps.installed_ids", ["alpha", "beta"])
        home = HomeScreen(os_)

        def store():
            return next(e for e in home.entries() if e.key == "os.installer")
        self.assertEqual(store().badge, 2, "mFruit OS and Alpha; Beta needs Repair")
        self.assertEqual(home._subtitle(store()), ("2 updates available", "accent"))
        infos[OS_APP_ID].latest = __version__          # running it already
        infos["alpha"].update_available = False
        self.assertEqual(store().badge, 0)
        self.assertEqual(home._subtitle(store()), ("Get apps and updates", "muted"))

