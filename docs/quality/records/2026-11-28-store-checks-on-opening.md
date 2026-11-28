# 2026-11-28 — The Fruit Store checks every app each time it opens

## Problem

The owner: starting the Fruit Store must always check every app for a new
version, and show apps added to the Store later. The Store's screen should
also be easier to use.

## Evidence (before)

| What | Observed |
|---|---|
| mCode on GitHub | `github.com/Mengkungkao/mCode/releases/latest` → `v0.3.0` (read 2026-11-28 ~15:00 local) |
| `config/catalog.json` at `b904a1c` | mCode pinned at 0.1.8; the sync bot moved it to 0.3.0 later that day (`738dff5`, 03:58 UTC) |
| Store opening (`InstallAppScreen.on_show`, `b904a1c`) | list re-downloaded only when older than 5 minutes; no update check (installed apps: every 12 h, *Check now*, `mfruitctl check`) |
| Cost of a full check | one API call for mFruit OS and one for each app; two for a repository without releases (whisplay-crypto-dashboard: releases, then tags); 60 calls an hour per address, shared by both boards and the dev machine (`rate_limit` read: 48 left of 60 at the time) |
| Store screen (preview `37-install-app` at `b904a1c`) | one flat list: catalogue order, *Update apps* last; subtitles cut short by the right-hand value; Home's Fruit Store subtitle read *Apps, display, button, LED…* (the Settings text) and had no update count |

## Change ([ADR 0017](../../platform/ADR/0017-fruit-store-checks-on-opening.md))

- Opening the Store: list downloaded again and a quick update check of
  mFruit OS and every installed app, once per visit.
- Quick check: each repository's release page on github.com (no API call),
  and the API only for a release not seen before, a lookup older than the
  check interval, pre-releases on, or an unclear page.
- Store list in parts: status heading and Updates (with *Update all*),
  Available (with **New**), On this device. The selection is kept by app ID.
  Home's entry shows the update count.
- An install waits behind the check. *Update all* leaves out apps to repair.
- Previews and the self-test no longer reach GitHub.

## Live check of the release page (dev machine, no API calls)

`GitHubClient.latest_release_tag`, from the development machine:

| Repository | Result |
|---|---|
| Mengkungkao/MFruitOS | `v1.6.2` |
| Mengkungkao/mCode | `v0.3.0` |
| Mengkungkao/RadioConnect | `v0.6.2` |
| Mengkungkao/ai-chatbot | `v1.1.1` |
| Mengkungkao/whisplay-crypto-dashboard | `None` (no release) |
| Mengkungkao/does-not-exist-xyz | `NotFoundError` |

## Automated

Revision: working tree on `738dff5` (uncommitted), Ubuntu 24.04 aarch64
(Jetson, kernel 6.8.12-tegra), Python 3.12.3.

| Command | Result |
|---|---|
| `python3 -m unittest test_store_checks` (tests/) | 29 tests OK |
| `python3 -m unittest test_github` | 17 OK (5 new) |
| Store-related modules (`test_app_installer_screen`, `test_system_packages`, `test_fruit_store`, `test_update_flows`, `test_screen_services`) | 61 OK (tests that read rows by position now find them by label and section) |
| Negative controls (protection removed, test must fail) | 8 of 8 fail: no reuse; reuse ignoring the page; jobs refused behind the check; no check on opening; a check on every uncover; selection by index; first visit shows all as new; no Home badge |
| `python3 -m mfruitos --preview` | 63 screens; new 05, 37a, 37d, 37e; no network |
| `bash scripts/check.sh` (the CI checks, incl. real-daemon tests) | All checks passed: 874 tests OK, run twice (the second on the final tree) |

## Not verified

- No board ran this version. Not verified on a device: a Store visit, how
  long the check takes, a release published while the Store is closed, an
  install chosen during the check, *New* after the list gains an app.
- GitHub's `releases/latest` redirect is web behaviour, not a documented API.
  It was read live on this date only.
