# Maintaining the public project index

## Release selection

The two columns in the [profile](../README.md) use [GitHub Releases](https://docs.github.com/en/rest/releases/releases#list-releases). For each repository the generator checks every page, drops drafts, and groups published records by the boolean `prerelease` flag. False goes under **Full**, true under **Pre-release**. The most recent `published_at` instant in UTC wins independently in each group. A tie goes to the higher numeric release ID. An em dash means the completed query found nothing in that group.

A numeric tag can be a pre-release. A backport published today can outrank a higher version published yesterday. The GitHub “Latest” badge, tag order, commit date, README claims and package versions do not decide either column. Withdrawing a release reveals the next published record in that channel. Moving a release between channels is picked up on the next successful run.

## Local use

Run from the repository root with Python 3.11 or newer. Only the tests are offline.

```sh
python3 -I -B -m unittest discover -s tests
python3 -I -B scripts/profile.py prune
python3 -I -B scripts/profile.py write
python3 -I -B scripts/profile.py check
git diff -- README.md
```

- `prune` removes rows whose public repository ID and URL no longer match. It makes no release requests. Use it first for urgent removals.
- `write` rebuilds the whole table between the two project markers, preserving surrounding bytes. It replaces the file atomically only after validation. Keep all manual text outside those markers.
- `check` reads without writing. Exit 0 means current, 1 means a change is available. Exit 2 indicates an error. Do not publish stale results without reviewing them.
- A failed pass leaves its input intact. If the release pass fails after successful pruning, the workflow can still save verified removals and reports a failed run. On a rate limit, wait for reset before retrying. Investigate repeated failures before changing any permissions.

## Coverage and classifications

The script queries the [public user repositories endpoint](https://docs.github.com/en/rest/repos/repos#list-repositories-for-a-user) without credentials. It requires public visibility, a false private flag and matching ownership. It checks the profile identity, public count and two independently ordered lists. It never looks up an absent project by a remembered name. Fork and archive flags come from GitHub. The account and profile repository IDs are identity checks. There is no list of permitted project IDs.

[projects.json](../projects.json) provides optional editorial labels, short descriptions and ordering, keyed by immutable public repository ID. A project without a matching entry appears automatically as **Unclassified**. Check its public README, license and, for actual dependencies, its manifest before adding a plain-text pair of category and purpose to the relevant group. Reserve `original` for verified first-party projects. Shared hosts such as Obsidian and Android describe the audience and platform. They imply no dependency between projects. The linked projects retain their own rights and third-party notices.

Keep project slugs, release tags, URLs and unpublished plans out of the catalog. Credit upstream authors where appropriate. Delete obsolete descriptions when retiring projects. The automatic pass only edits README.md. Previously public history, copies and caches can survive removal. For a planned visibility change, pause the workflow and remove the row and any identifying descriptions in advance. After the change, verify the public page and run a fresh pass before resuming. A static page cannot guarantee instant withdrawal during API outages or scheduling delays.

## Operation and rollback

The job runs only in this public repository on the default `main` branch with the repository variable `PROFILE_REFRESH` set to `enabled`. Leave it unset until the owner separately approves automation. After activation, use **Actions → Refresh public projects → Run workflow** on `main`. Inspect the resulting commit if any, then compare the rendered profile with the public API. The only write permission is repository contents. Checkout uses the repository token without persisting it. Of the shell steps, only the non-forced Git push receives that token. A concurrent edit or branch protection can block the push. Review and rerun on the current branch without bypassing protections.

The [schedule](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule) targets 03:37 and 15:37 UTC to limit stale links while avoiding the top of the hour. Runs can be late or dropped. GitHub may disable scheduling after 60 days without repository activity. Check Actions after an inactive period. For one page per endpoint each run takes six inventory requests plus one release request per project. The [unauthenticated rate limit](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api) is shared by IP. There is no cache, external service, PAT or model call.

To pause, disable the workflow or unset the variable and cancel any in-flight runs. Review the latest public inventory before reverting automation commits with `git revert` in reverse order. A blind revert may restore removed links. For a full rollback, revert the installation commit after reconciling later manual changes. Verify the profile, complete [LICENSE](../LICENSE), [usage notice](AI-USE-NOTICE.md) and [JSON](ai-usage.json). Retain the original license scope, credits and restrictions. Use truthful authorship for contributions. Automated updates identify the bot and make no claim of human review.
