# ADR 0017: The Fruit Store checks every app each time it opens

Status: Accepted 2026-11-28 (owner's request). IMPLEMENTED and AUTOMATED.
NOT VERIFIED on a device
([record](../../quality/records/2026-11-28-store-checks-on-opening.md)).

## Context

The owner asked that opening the Fruit Store always check every app for a
new version, and show apps added to the Store since.

Before this change the Store re-downloaded its list (`config/catalog.json`,
[ADR 0010](0010-online-fruit-store-catalogue.md)), but only if the downloaded
copy was older than five minutes. Installed apps and mFruit OS were checked against
their GitHub releases only every `updater.check_interval_hours` (12 h), on
*Check now*, or by `mfruitctl check`. On 2026-11-28 mCode 0.3.0 was on GitHub
while the Store still offered 0.1.8. The catalogue sync that moves the
Store's pins runs every 6 to 12 hours on GitHub
([ADR 0014](0014-releases-and-catalogue-follow.md)), and an installed mCode
would see the release only at its next 12-hour check.

A full check costs one GitHub API call for mFruit OS and one for each app.
For a repository without releases (BTC Dashboard), it costs two: the release
list, then the tags. Unauthenticated, GitHub allows 60 API calls an hour per
internet address. Both boards and the development machine share that limit
at home. An ETag answer (304) still counts
([`github.py`](../../../mfruitos/updater/github.py)). A full check on every
Store visit would use up the limit after a few visits. After that, every
check and every install from GitHub would fail until the limit reset.

## Decision

- **Opening the Store starts two things in the background.** The list is
  downloaded again (`refresh_catalog(force=True)`; it is a small file from
  `raw.githubusercontent.com`, not the API). A *quick* update check of
  mFruit OS and every installed app also starts
  (`check_updates(quiet=True, quick=True)`). This happens once per visit: when
  an app's page or a question closes and the list shows again, the check
  does not run again. *Check again* at the bottom of the list starts both
  again. With `updater.auto_check` off, the Store does not check by itself.
- **The quick check reads release pages, not the API.**
  `GitHubClient.latest_release_tag` sends a HEAD request to
  `github.com/<owner>/<repo>/releases/latest` and reads where it redirects
  (`…/releases/tag/<tag>`, or `…/releases` when there is no release). This is
  the web site, so it costs no API calls, and it still works while the API
  limit is used up. For each repository, `UpdateService._reuse` keeps the
  last lookup when all of these hold:
  - the release the page names is one that lookup already listed (or, still,
    no release, or still not found);
  - that lookup is younger than the check interval;
  - pre-releases are off (the page never names a pre-release).

  Otherwise the API is asked, as in the full check. The 12-hour check,
  *Check now* and `mfruitctl check` stay full checks.
- **A job waits for the check.** The check runs in the jobs lane, so it
  never overlaps an install that changes the same records. An install
  chosen while it runs waits behind it. Its progress screen says *Waiting for
  the update check…*. Before this change, that install was refused with
  *Another update is running*. A job still never waits behind another job
  (`ScreenServices._waits_for_check`).
- **The list puts what changed first.** The first heading says what the check
  found (*Checking for updates…*, *Updates · checked 14:05*,
  *No updates · checked 14:05*, *Offline · …*, *GitHub busy · again at …*).
  Below it are:
  - **Updates**: mFruit OS when a newer version is out, and each app with a
    newer release, a newer Store pin, or new commits on its git branch. An
    app's row opens its page with the update selected. *Update all (N)*
    appears when two or more apps can be updated together. An app whose files
    are missing is not an update; it is listed with *Repair*.
  - **Available**: apps to install. An app this device has not listed before
    says **New** and comes first. `state/store-seen.json` records the IDs
    listed so far. The first visit, and a record that cannot be read, mark
    nothing as new.
  - **On this device**: installed apps with their version, apps saved but not
    in the menu, apps to repair, and uninstalled apps whose data is kept.

  The selection stays on the same app when the check or a new list adds
  rows above it. Home's Fruit Store entry shows the number of updates.

## Alternatives

- **A full API check on every visit.** It would be the simplest change, but
  a few visits would use up the shared hourly limit. Rejected.
- **A full check at most every N minutes.** This would still cost N+1 API
  calls per window, and a release published inside the window would stay
  unseen. Rejected.
- **A GitHub token on the devices.** This would raise the limit, but each
  device would hold a credential. It stays optional (`updater.github_token`).
- **Installing new apps from the newest release instead of the Store's pin.**
  ADR 0014 rejected this. A new install stays pinned. An installed app is
  offered its newer release by this check.

## Consequences

- A release reaches the Store the next time it is opened. The release page
  is read once per repository per visit; how long that takes on a board is
  NOT VERIFIED. The API is called only for repositories that changed.
- The quick check relies on github.com's `releases/latest` redirect, which
  is web behaviour, not a documented API. If it changes, the check notices
  that it cannot read the page and asks the API, so it costs API calls but
  stays correct (`test_an_unclear_release_page_falls_back_to_the_api`).
- The page shows GitHub's *latest* release. A newer release that is not
  marked latest, a new tag without a release, or a pre-release is seen at
  the repository's next API lookup. That lookup happens once the last one
  is older than the check interval, at the next Store visit or the next
  12-hour check. A quick check also counts as the device's last check, so
  this can take up to two check intervals.
- `state/store-seen.json` is a new state file
  ([Directory structure](../DIRECTORY_STRUCTURE.md)).
- Previews and the update self-test stub out the Store's list download and
  check. Before this change, they also downloaded the list from GitHub.

## Compatibility

- No setting, manifest field or cache format changed. `cache/updates.json`
  keeps its fields. A reused result keeps the `checked_at` of its lookup.
- The 12-hour background check is unchanged.
- Some Store row texts changed: an app to install no longer says
  *Download* (its heading says *Available*, and the question still asks
  *Install*), an update row reads *0.4.0 → 0.5.0*, and an installed app
  shows its version. The app's page keeps its rows. It also gains
  *Update now* for a git checkout behind its branch.
- An older mFruit OS ignores `state/store-seen.json`.

## Validation

- `tests/test_store_checks.py` covers the quick check (reuse, new release,
  stale lookup, pre-releases, offline, no release, missing repository,
  mFruit OS), a job waiting behind the check with real worker threads, the
  seen record, the Store's sections, *Update all*, the git update, the
  heading, *New*, the selection, and the Home badge.
- `tests/test_github.py` `LatestReleasePageTests` covers the redirect, a
  missing release, typed failures, the API limit, and a HEAD request with no
  redirect followed.
- Eight negative controls fail when their protection is removed.
- The release page was read live for MFruitOS, mCode, RadioConnect,
  ai-chatbot and whisplay-crypto-dashboard from the development machine.
- Previews 05, 37, 37a, 37b, 37d and 37e.
- NOT VERIFIED on a device: a Store visit on a board, its timing, and a
  release published while the Store is closed.
