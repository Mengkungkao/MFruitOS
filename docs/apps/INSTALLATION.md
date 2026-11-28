# Installing apps

The ways an app gets onto an mFruit OS device, and what each one does. All
native installs run through the same pipeline
([Update and rollback](UPDATE_ROLLBACK.md#the-pipeline)); afterwards the app is
registered with whisplay-daemon through `mfruit-run`, enabled, and **not** set
to autostart.

| Path | Start from | Result |
|---|---|---|
| Curated catalogue | *Home → Fruit Store*, or `mfruitctl catalog [<id>]` | checksum-pinned source snapshot, prepared as a managed package |
| Local package | `~/.whisplay-os/inbox/` → *Fruit Store → Local packages*, or `mfruitctl sideload <path>` | native package from an archive or folder |
| GitHub release | *Fruit Store → More sources*, or `mfruitctl install github.com/owner/repo` | native package from a release |
| Git checkout | an app cloned and registered by its own installer | adopted app with commit-tracking updates |
| Adopted daemon app | any app registered directly with whisplay-daemon | launchable through the gate; not a native package |

## The Fruit Store on the device

*Home → Fruit Store* (its entry shows how many updates there are). Each time
it opens, the Store downloads its list again and checks mFruit OS and every
installed app for a newer version, in the background
([ADR 0017](../platform/ADR/0017-fruit-store-checks-on-opening.md)). The list
has three parts:

| Part | What is in it | Select |
|---|---|---|
| **Updates** (the heading says what the check found and when) | mFruit OS when a newer version is out; each app with a newer release, a newer Store version or new commits on its git branch; **Update all (N)** when two or more can be updated together | the app's page, on its update (mFruit OS: System update) |
| **Available** | apps to install; one this device has not listed before says **New** and comes first; *Needs setup first* / *Needs radio setup first* when the device lacks something | asks, then installs |
| **On this device** | installed apps with their version, *On device* (saved, not in the menu), *Repair* (files missing), *Data kept* (uninstalled) | the app's page, or asks to add or repair |

Below them: **Check again** (the same download and check), **Update apps**
(every app's versions and roll back), **More sources** and **Local packages**.

The check reads each repository's release page on github.com, and asks
GitHub's API only about a release it has not seen
([Update and rollback](UPDATE_ROLLBACK.md#update-checks)). An install chosen
while the check runs waits for it. With `updater.auto_check` off, the Store
checks only on *Check again*.

## Curated catalogue

`config/catalog.json` lists reviewed apps with a pinned commit (`ref`), the
archive `url`, its `sha256`, the Python `entry` and pip `dependencies`.

The Fruit Store downloads the same file from the default branch of
`system.repository` each time it is opened (GitHub's CDN may still serve a
copy up to 5 minutes old), and `mfruitctl catalog` does when it lists (at most
every 5 minutes), so a new app appears without an OS update. A usable
download replaces the list shipped with the OS (an app removed online leaves
the Store list; installed apps stay) and is kept in `cache/catalog.json`.
Offline, the last downloaded list, or the shipped one, is shown. Entries this
OS version cannot use (unknown `requires`, a newer `min_os_version`, a
malformed pin) are left out and logged. `updater.online_catalog: false` turns
this off ([ADR 0010](../platform/ADR/0010-online-fruit-store-catalogue.md)).

Installing one:

1. downloads the archive over HTTPS and refuses it unless the SHA-256 matches;
2. checks that the declared Python entry exists inside the package;
3. **replaces** the app's own `install.sh`, `update.sh`, `uninstall.sh`,
   `run.sh`, `test.sh` and `manifest.json` with generated ones: a package-local
   `.venv` with the listed dependencies, a `run.sh` that execs the entry, a
   compile-and-import smoke test, and a manifest with version `1.0.0`,
   `min_os_version` 1.4.0, `exit_gesture: none`, `disable_esc_exit_key: true`
   and `persist: [config.yaml, .env, models]`;
4. copies the current platform SDK into the package as `mfruit_sdk/`;
5. runs the normal pipeline (hooks, smoke test, activation).

An entry marked `"native": true` (RadioConnect) is a native mFruit OS package
and is installed exactly as published: steps 2–4 are skipped. Only its
`manifest.json` `id` and `version` must match the entry's `id` and `version`.
Its own hooks run, and it updates from its GitHub releases like any native
app. When the Fruit Store list names a newer `version` than the installed one,
the app is listed under **Updates** and its page offers **Update to
<version>** (the same pinned install; data kept, previous version restored on
failure), so an app without GitHub releases still gets new versions. For the
owner's apps the list's pins follow their releases by themselves
([Publishing](PUBLISHING.md#the-curated-catalogue)). `mfruitctl catalog` reports it as `update`.

A catalogue app that is registered but whose files are missing shows
**Repair**; it runs the same installation. From a shell, `mfruitctl catalog`
lists each entry as `available`, `installed` or `broken` (with `source`:
`online` or `bundled`), and
`mfruitctl catalog <id>` installs or repairs it (follow it with
`mfruitctl jobs`).

`scripts/install.sh --radio` queues the entries with `requires: ["radio"]`;
the launcher installs them through the same job once the radio is ready
([radio setup](../platform/INSTALLATION.md#radio-setup-lora-apps)).

### Apps that need system packages

An entry may list `system_packages`: Debian packages the app needs from the
system (AI Chatbot: sox, mpg123, python3-cairosvg, …). The Store never runs
sudo, so until they are installed the entry shows **Needs setup first** and
its install dialog names the command. Install them once over SSH:

```bash
bash ~/.whisplay-os/system/current/scripts/setup-app.sh whisplay-ai-chatbot          # asks first
bash ~/.whisplay-os/system/current/scripts/setup-app.sh --check whisplay-ai-chatbot  # report only
```

It installs only the missing packages, with sudo through `scripts/offline.sh`
(an offline pack when there is one, otherwise apt-get), then queues the app;
the launcher installs it by itself, through the same job as the Store's
Install. `scripts/install.sh --app <id>` does the same while installing mFruit
OS, and without `--app` the installer offers such apps. The app's own
`install.sh` still checks what it needs and stops with the same instruction.

AI Chatbot keeps its API keys out of the package: copy your `.env` to
`~/.whisplay-os/apps/whisplay-ai-chatbot/data/.env`. Until then the app shows
"Add your API keys".

Entries with `requires: ["radio"]` (RadioConnect) show **Needs
radio setup first** until the LoRa radio is set up
([radio setup](../platform/INSTALLATION.md#radio-setup-lora-apps)). An
adopted entry can still be installed first; RadioConnect's own install check
stops with that instruction, and the previous state is kept. Apart from that, the catalogue does not configure hardware: a radio, Codec2 or audio setup that
an app needs is still the user's step. Apps already on disk but missing from
the menu can be restored with **Add** (files and data kept, autostart off).

## Local packages

Copy a `.tar.gz`, `.tgz`, `.tar` or `.zip` archive, or a package folder with
`manifest.json` at its root, into `~/.whisplay-os/inbox/`, then choose it in
*Fruit Store → Local packages*, or run `mfruitctl sideload /absolute/path`.
Installing a lower version downgrades the app; the same version reinstalls it.
Archives and folders go through the same safety checks
([Security](../platform/SECURITY.md#implemented-protections)).

## GitHub releases

A repository needs a root manifest and a semantic-version release or tag
whose version equals the manifest version ([Publishing](PUBLISHING.md)).
Discovery lists repositories with the topic in `updater.discovery_topic`
(default `whisplay-app`) and those in `updater.sources`.

## Git checkouts and adopted apps

An app installed by `git clone` and its own installer appears as a daemon app.
mFruit OS adopts it: the original daemon registration is saved in
`~/.whisplay-os/adopted/<id>/` and the app is re-registered with `mfruit-run`
so the launch gate applies; uninstalling mFruit OS restores the original. If
the app folder is inside a Git repository, mFruit OS offers commit-tracking
updates ([Update and rollback](UPDATE_ROLLBACK.md#apps-installed-as-git-checkouts)).
Adoption alone does not make an app a native package
([Migrating an existing app](MIGRATING_EXISTING_APP.md)).

## Where installed files go

```text
~/.whisplay-os/apps/<id>/current -> versions/<version>-<random>/
~/.whisplay-os/apps/<id>/data/        (WHISPLAY_OS_APP_DATA)
~/.whisplay-os/logs/<id>.log
```

Full layout: [Directory structure](../platform/DIRECTORY_STRUCTURE.md#data-on-a-device).
