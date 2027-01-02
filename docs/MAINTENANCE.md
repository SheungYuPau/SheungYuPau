# Maintaining the public project index

## Release selection

The two columns in the [English](../README.md) and [Chinese](../README.zh-CN.md) profiles use [GitHub Releases](https://docs.github.com/en/rest/releases/releases#list-releases). For each repository the generator checks every page, drops drafts, and groups published records by the boolean `prerelease` flag. False goes under **Latest regular release**, true under **Latest pre-release**. The most recent `published_at` instant in UTC wins independently in each group. A tie goes to the higher numeric release ID. An em dash means the completed query found nothing in that group. Both pages show a notice when all listed projects lack a regular release. The first regular release removes it. The labels reflect publication status alone.

The whole table is sorted by the later of the two publication times, newest first. Projects with no public releases come last. Equal times and projects without releases are ordered by case-insensitive repository name. Both languages use the same records. A withdrawal can move a row down as well as change a link. A failed release request preserves the previous order and cells for all retained projects.

A numeric tag can be a pre-release. A backport published today can outrank a higher version published yesterday. The GitHub “Latest” badge, tag order, commit date, README claims and package versions do not decide either column. Withdrawing a release reveals the next published record in that channel. Moving a release between channels is picked up on the next successful run.

## Local use

Run from the repository root with Python 3.11 or newer. The tests and the pair check run offline.

```sh
python3 -I -B -m unittest discover -s tests
python3 -I -B scripts/profile.py prune
python3 -I -B scripts/profile.py write
python3 -I -B scripts/profile.py check
python3 -I -B scripts/profile.py pair
git diff -- README.md README.zh-CN.md
```

- `prune` removes rows whose public repository ID and URL no longer match. It makes no release requests. Use it first for urgent removals.
- `write` rebuilds the whole table between the two project markers, preserving surrounding bytes. Both languages use a single set of release records. The generator stages both outputs, replaces each file atomically and attempts to restore the first on a second-file error. A crash can still interrupt the pair. Keep all manual text outside the markers.
- `pair` checks reciprocal language links, ordered project IDs, repository links, release labels and destinations in both languages, plus the no-release notice. Run `write` to repair generated drift. A single Git commit carries the validated changes. Review the translations manually.
- `check` reads without writing. Exit 0 means current, 1 means a change is available. Exit 2 indicates an error. Do not publish stale results without reviewing them.
- API errors stop a pass before either file is written. If the release pass fails after successful pruning, the workflow can still save verified removals and reports a failed run. On a rate limit, wait for reset before retrying. Investigate repeated failures before changing any permissions.

## Coverage and classifications

The script queries the [public user repositories endpoint](https://docs.github.com/en/rest/repos/repos#list-repositories-for-a-user) without credentials. It requires public visibility, a false private flag and matching ownership. It checks the profile identity, public count and two independently ordered lists. It never looks up an absent project by a remembered name. Fork and archive flags come from GitHub. The account and profile repository IDs are identity checks. There is no list of permitted project IDs.

[projects.json](../projects.json) provides optional bilingual labels and descriptions keyed by immutable public repository ID. Its groups specify provenance only. Neither the group nor the order of entries affects row order. A project without a matching entry appears automatically as **Unclassified** in English and **待分类** in Chinese. Check its public README, license and, for actual dependencies, its manifest before adding one entry with both `en` and `zh` fields in the relevant group. Each field contains a plain-text pair of category and purpose. Reserve `original` for verified first-party projects. Shared hosts such as Obsidian and Android describe the audience and platform. They imply no dependency between projects. The linked projects retain their own rights and third-party notices.

GitHub profile pins are managed manually on GitHub. The generator neither reads nor edits pins. A pinned repository owned by another account stays outside the inventory. An eligible pinned project uses the same sorting, release lookup and catalog description as any other project. Edit its existing bilingual entry to update its description.

Keep project slugs, release tags, URLs and unpublished plans out of the catalog. Credit upstream authors where appropriate. Delete obsolete descriptions when retiring projects. The automatic pass only edits the two README tables and their release notices. Previously public history, copies and caches can survive removal. For a planned visibility change, pause the workflow and remove the row in both languages and any identifying descriptions in advance. After the change, verify the public page and run a fresh pass before resuming. A static page cannot guarantee instant withdrawal during API outages or scheduling delays.

## Operation and rollback

The job is enabled for this public repository only, pinned to both its full name and numeric ID, on the default `main` branch. The optional repository variable `PROFILE_REFRESH` can be absent or set to `enabled`. Any other nonempty value pauses updates. To run manually, use **Actions → Refresh public projects → Run workflow** on `main`. Inspect the resulting commit if any, then compare the rendered profile with the public API. The only write permission is repository contents. Checkout uses the repository token without persisting it. Of the shell steps, only the non-forced Git push receives that token. A concurrent edit or branch protection can block the push. Review and rerun on the current branch without bypassing protections.

The [schedule](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule) targets 03:37 and 15:37 UTC to limit stale links while avoiding the top of the hour. Runs can be late or dropped. GitHub may disable scheduling after 60 days without repository activity. Check Actions after an inactive period. For one page per endpoint each run takes six inventory requests plus one release request per project. The [unauthenticated rate limit](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api) is shared by IP. There is no cache, external service, PAT or model call.

To pause, disable the workflow or set `PROFILE_REFRESH` to `disabled`, then cancel any in-flight runs. Review the latest public inventory before reverting automation commits with `git revert` in reverse order. A blind revert may restore removed links. For a full rollback, revert the installation commit after reconciling later manual changes. Verify the profile, complete [LICENSE](../LICENSE), [usage notice](AI-USE-NOTICE.md) and [JSON](ai-usage.json). Retain the original license scope, credits and restrictions. Use truthful authorship for contributions. Automated updates identify the bot and make no claim of human review.
