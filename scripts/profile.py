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
HEADER = "| Project | Full | Pre-release |\n| --- | --- | --- |\n"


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
    return "".join(c if c.isalnum() or c in " .,-/" else f"&#{ord(c)};" for c in value)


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
    return [latest[c][2] if c in latest else "—" for c in (False, True)]


def render(repos, catalog):
    originals, forks = catalog["original"], catalog["fork"]
    require(isinstance(originals, dict) and isinstance(forks, dict))
    require(originals.keys().isdisjoint(forks))
    order = {int(key): i for i, key in enumerate([*originals, *forks])}

    def rank(repo):
        return repo.fork, order.get(repo.id, len(order)), repo.name.lower()

    table = HEADER
    for repo in sorted(repos.values(), key=rank):
        group = forks if repo.fork else originals
        entry = group.get(str(repo.id), ["Unclassified", "Purpose pending review."])
        require(isinstance(entry, list) and len(entry) == 2)
        category, purpose = entry
        labels = [literal(category)]
        if repo.fork:
            labels[0] += " fork"
        if repo.archived:
            labels.append("archived")
        title = f"[{literal(repo.name)}]({WEB}{repo.name})"
        details = " · ".join(labels)
        stable, preview = releases(repo)
        table += (f"| {title} · {details}<br>{literal(purpose)} "
                  f"| {stable} | {preview} | <!-- {repo.id} -->\n")
    return table


def prune(body, repos):
    # A removal pass never creates new rows or changes a release cell.
    require(body.startswith(HEADER))
    keep = HEADER
    for row in body[len(HEADER):].splitlines(keepends=True):
        match = re.fullmatch(r"\| \[.+?\]\((https://github\.com/[^)]+)\) .+ \| <!-- (\d+) -->\n", row)
        require(match)
        repo = repos.get(int(match[2]))
        if repo and match[1] == WEB + repo.name:
            keep += row
    return keep


def update(mode, root=ROOT):
    readme = root / "README.md"
    require(not readme.is_symlink() and readme.is_file())
    original = readme.read_bytes()
    require(original.count(START) == original.count(END) == 1)
    left, rest = original.split(START)
    require(END in rest)
    block, right = rest.split(END)
    nl = b"\r\n" if block.startswith(b"\r\n") else b"\n"
    require(left.endswith(nl) and right.startswith(nl) and block.startswith(nl) and block.endswith(nl))
    body = block[len(nl):].replace(nl, b"\n").decode("utf-8")
    repos = inventory("asc")
    if mode == "prune":
        new = prune(body, repos)
    else:
        catalog = json.loads((root / "projects.json").read_bytes())
        new = render(repos, catalog)
    verify(repos)
    result = left + START + nl + new.encode().replace(b"\n", nl) + END + right
    if result == original:
        print("Project table is current.")
        return 0
    if mode == "check":
        print("Project table needs an update.")
        return 1
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as tmp:
        path = Path(tmp.name)
        try:
            tmp.write(result)
            tmp.close()
            path.chmod(stat.S_IMODE(readme.stat().st_mode))
            require(readme.read_bytes() == original)
            os.replace(path, readme)
        finally:
            path.unlink(missing_ok=True)
    print("Project table updated.")
    return 0


def main(root=ROOT):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("check", "write", "prune"))
    try:
        return update(parser.parse_args().mode, root)
    except HTTPError as error:
        print(f"GitHub HTTP {error.code}. No write. Check availability or rate limits.", file=sys.stderr)
    except (Invalid, HTTPException, OSError, KeyError, TypeError, ValueError, OverflowError, AttributeError):
        print("Incomplete or inconsistent data. No write.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
