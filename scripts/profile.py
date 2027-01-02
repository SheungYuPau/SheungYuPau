"""Maintain the public project table. Python 3.11+, standard library only."""

import argparse
import json
import os
import re
import stat
import sys
import tempfile
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
OWNER = "SheungYuPau"
USER = f"/users/{OWNER}"
WEB = f"https://github.com/{OWNER}/"
START = b"<!-- projects:start -->"
END = b"<!-- projects:end -->"
FILES = {"en": "README.md", "zh": "README.zh-CN.md"}
HEADER = {
    "en": "| Project | Latest regular release | Latest pre-release |\n",
    "zh": "| 项目 | 最新正式版 | 最新预发行版 |\n",
}
NO_REGULAR = {
    "en": "**None of the listed projects has a regular release yet.**\n\n",
    "zh": "**目前，以下项目均未发布正式版。**\n\n",
}
UNKNOWN = {"en": ["Unclassified", "Purpose pending review."], "zh": ["待分类", "用途待核实。"]}
DIVIDER = "| --- | --- | --- |\n"


class Invalid(Exception):
    """Abort without logging response data, names, tags or URLs."""


def require(condition):
    if not condition:
        raise Invalid


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def get(path):
    request = Request("https://api.github.com" + path, headers={
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "public-profile-index",
        "Cache-Control": "no-cache",
    })
    with build_opener(NoRedirect).open(request, timeout=25) as response:
        require(response.status == 200)
        require(response.headers.get_content_type() == "application/json")
        links = ",".join(response.headers.get_all("Link", []))
        return json.load(response), links


def pages(path):
    # Follow page numbers only. A Link header must never choose the next host.
    sep = "&" if "?" in path else "?"
    seen = set()
    for page in range(1, 101):
        rows, links = get(f"{path}{sep}per_page=100&page={page}")
        require(type(rows) is list and len(rows) <= 100)
        for row in rows:
            require(isinstance(row, dict))
            key = row.get("id")
            require(type(key) is int and key > 0 and key not in seen)
            seen.add(key)
            yield row
        rels = set()
        for link in links.split(",") if links else []:
            match = re.fullmatch(r'<[^<>\s]+>;\s*rel="(first|last|prev|next)"', link.strip())
            require(match and match[1] not in rels)
            rels.add(match[1])
        if "next" not in rels:
            require("last" not in rels)
            if len(rows) < 100 or links:
                return
        require(rows)
    raise Invalid


@dataclass(frozen=True)
class Repo:
    id: int
    name: str
    fork: bool
    archived: bool


def inventory(direction):
    result = {}
    names = set()
    for r in pages(f"{USER}/repos?type=public&sort=full_name&direction={direction}"):
        if r.get("private") is True or r.get("visibility") in ("private", "internal"):
            continue
        require(r["private"] is False and r["visibility"] == "public")
        name = r["name"]
        require(re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", name) and name not in (".", ".."))
        require(r["owner"]["login"] == OWNER and r["full_name"] == f"{OWNER}/{name}")
        require(type(r["fork"]) is bool and type(r["archived"]) is bool)
        require(name.lower() not in names)
        names.add(name.lower())
        result[r["id"]] = Repo(r["id"], name, r["fork"], r["archived"])
    # Ensure the list is complete and belongs to the original public profile.
    require(result.pop(1193463313).name == OWNER)
    return result


def verify(repos):
    account, _ = get(USER)
    require(account["login"] == OWNER and account["id"] == 271468910)
    require(type(account["public_repos"]) is int and account["public_repos"] == len(repos) + 1)
    require(repos == inventory("desc"))


def literal(value):
    # Numeric entities survive GFM tables while keeping delimiters out of the source.
    require(isinstance(value, str) and value.strip())
    require(all(not unicodedata.category(c).startswith("C") for c in value))
    return "".join(c if c.isalnum() or c in " .,-/，。、" else f"&#{ord(c)};" for c in value)


@dataclass(frozen=True)
class ReleaseSummary:
    newest: datetime | None
    regular: str
    preview: str


def releases(repo):
    latest = {}
    base = WEB + repo.name + "/releases/tag/"
    for r in pages(f"/repos/{OWNER}/{repo.name}/releases"):
        if r["draft"] is True:
            continue
        channel = r["prerelease"]
        require(r["draft"] is False and type(channel) is bool)
        timestamp = r["published_at"]
        require(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)", timestamp))
        published = datetime.fromisoformat(timestamp).astimezone(timezone.utc)
        tag = r["tag_name"]
        label = literal(tag)
        require(not any(c.isspace() for c in tag) and not {".", ".."}.intersection(tag.split("/")))
        url = r["html_url"]
        require(url.startswith(base) and unquote(url[len(base):], errors="strict") == tag)
        require(not urlsplit(url).query and not urlsplit(url).fragment)
        # Build the destination from verified components, never raw API markup.
        link = f"[{label}]({base}{quote(tag, safe='/')})"
        entry = (published, r["id"], link)
        if channel not in latest or entry > latest[channel]:
            latest[channel] = entry
    newest = max((entry[0] for entry in latest.values()), default=None)
    regular, preview = (latest[c][2] if c in latest else "—" for c in (False, True))
    return ReleaseSummary(newest, regular, preview)


def render(repos, catalog):
    originals, forks = catalog["original"], catalog["fork"]
    require(isinstance(originals, dict) and isinstance(forks, dict))
    require(originals.keys().isdisjoint(forks))
    # One pass over the public releases serves both languages and the sort.
    summaries = {r.id: releases(r) for r in repos.values()}

    def by_publication(repo):
        newest = summaries[repo.id].newest
        return newest is not None, newest

    # The stable second sort retains name order for ties and unreleased projects.
    ordered = sorted(repos.values(), key=lambda r: r.name.lower())
    ordered.sort(key=by_publication, reverse=True)
    rows = {lang: [] for lang in FILES}
    for repo in ordered:
        group = forks if repo.fork else originals
        entry = group.get(str(repo.id), UNKNOWN)
        require(isinstance(entry, dict) and entry.keys() == FILES.keys())
        title = f"[{literal(repo.name)}]({WEB}{repo.name})"
        summary = summaries[repo.id]
        for lang in FILES:
            require(isinstance(entry[lang], list) and len(entry[lang]) == 2)
            category, purpose = map(literal, entry[lang])
            if repo.fork:
                category += " fork" if lang == "en" else "（fork）"
            elif str(repo.id) in originals:
                category += " · original" if lang == "en" else " · 原创"
            if repo.archived:
                category += " · archived" if lang == "en" else " · 已归档"
            rows[lang].append(f"| {title} · {category}<br>{purpose} "
                              f"| {summary.regular} | {summary.preview} | <!-- {repo.id} -->\n")
    return {lang: table(lang, values) for lang, values in rows.items()}


def table(lang, rows):
    empty = rows and all(row.split(" | ")[1] == "—" for row in rows)
    note = NO_REGULAR[lang] if empty else ""
    return note + HEADER[lang] + DIVIDER + "".join(rows)


def rows_of(lang, body):
    note, text = body.split(HEADER[lang] + DIVIDER)
    require(note in ("", NO_REGULAR[lang]))
    rows = text.splitlines(keepends=True)
    require(table(lang, rows) == body)
    for row in rows:
        match = re.fullmatch(
            r"\| (\[[^|]+\]\((https://github\.com/[^)]+)\)) · [^|]+ \| "
            r"([^|]+) \| ([^|]+) \| <!-- (\d+) -->\n", row)
        require(match)
        title, url, regular, preview, key = match.groups()
        yield int(key), url, (title, regular, preview), row


def signature(lang, body):
    return [(key, cells) for key, _, cells, _ in rows_of(lang, body)]


def prune(lang, body, repos):
    # Only remove absent ID/URL pairs. Never derive release cells from a failed query.
    keep = [row for key, url, _, row in rows_of(lang, body)
            if key in repos and url == WEB + repos[key].name]
    return table(lang, keep)


def split_page(original, other):
    require(original.count(START) == original.count(END) == 1)
    left, rest = original.split(START)
    require(END in rest and f"]({other})".encode() in left)
    block, right = rest.split(END)
    nl = b"\r\n" if block.startswith(b"\r\n") else b"\n"
    require(left.endswith(nl) and right.startswith(nl) and block.startswith(nl) and block.endswith(nl))
    body = block[len(nl):].replace(nl, b"\n").decode("utf-8")
    return left + START + nl, body, END + right, nl


def install(paths, originals, results):
    # Prepare both files before touching either. Restore the first if the second fails.
    changed = [lang for lang in FILES if originals[lang] != results[lang]]
    with tempfile.TemporaryDirectory(dir=paths["en"].parent) as tmp:
        for lang in changed:
            for ext, content in ((".new", results[lang]), (".old", originals[lang])):
                stage = Path(tmp) / (lang + ext)
                stage.write_bytes(content)
                stage.chmod(stat.S_IMODE(paths[lang].stat().st_mode))
        installed = []
        try:
            for lang in FILES:
                require(not paths[lang].is_symlink() and paths[lang].read_bytes() == originals[lang])
                if lang in changed:
                    os.replace(Path(tmp) / (lang + ".new"), paths[lang])
                    installed.append(lang)
        except (OSError, Invalid):
            for lang in installed:
                if paths[lang].read_bytes() == results[lang]:
                    os.replace(Path(tmp) / (lang + ".old"), paths[lang])
            raise


def update(mode, root=ROOT):
    paths = {lang: root / name for lang, name in FILES.items()}
    require(all(path.is_file() and not path.is_symlink() for path in paths.values()))
    originals = {lang: path.read_bytes() for lang, path in paths.items()}
    parts = {lang: split_page(data, FILES["zh" if lang == "en" else "en"])
             for lang, data in originals.items()}
    if mode == "pair":
        require(signature("en", parts["en"][1]) == signature("zh", parts["zh"][1]))
        print("Project links and both release columns agree.")
        return 0
    repos = inventory("asc")
    if mode == "prune":
        bodies = {lang: prune(lang, parts[lang][1], repos) for lang in FILES}
    else:
        bodies = render(repos, json.loads((root / "projects.json").read_bytes()))
    require(signature("en", bodies["en"]) == signature("zh", bodies["zh"]))
    verify(repos)
    results = {lang: left + bodies[lang].encode().replace(b"\n", nl) + right
               for lang, (left, _, right, nl) in parts.items()}
    if results == originals:
        print("Both project tables are current.")
        return 0
    if mode == "check":
        print("Project tables need an update.")
        return 1
    install(paths, originals, results)
    print("Project tables updated.")
    return 0


def main(root=ROOT):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("check", "write", "prune", "pair"))
    try:
        return update(parser.parse_args().mode, root)
    except HTTPError as error:
        print(f"GitHub HTTP {error.code}. Check availability or rate limits.", file=sys.stderr)
    except (Invalid, HTTPException, OSError, KeyError, IndexError, TypeError, ValueError, OverflowError, AttributeError):
        print("Incomplete or inconsistent data. Check the input and both files.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
