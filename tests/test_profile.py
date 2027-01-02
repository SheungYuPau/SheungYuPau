"""Offline CLI tests. No GitHub credentials or network access are needed."""

import html
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import profile as p
from scripts.profile import get as fetch


def repo(key=7, name="demo", **changes):
    return dict({"id": key, "name": name, "owner": {"login": p.OWNER},
                 "full_name": p.OWNER + "/" + name, "fork": False, "archived": False,
                 "visibility": "public", "private": False, "description": "<script>BAD"},
                **changes)


def release(key=1, tag="v1", day=1, pre=False, project="demo", **changes):
    return dict({"id": key, "draft": False, "prerelease": pre, "tag_name": tag,
                 "published_at": f"2026-01-{day:02}T12:00:00Z", "name": "BAD",
                 "html_url": p.WEB + project + "/releases/tag/" + quote(tag, safe="")},
                **changes)


class Index(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.file = self.root / "README.md"
        self.zh = self.root / "README.zh-CN.md"
        self.zh.write_bytes(b"[English](README.md)\n" + p.START + b"\n" + p.END + b"\nRights\n")
        self.file.write_bytes(b"[Chinese](README.zh-CN.md)\r\nIntro\r\n" + p.START + b"\r\n" + p.END + b"\r\nRights\r\n")
        self.catalog = self.root / "projects.json"
        self.catalog.write_text('{"original":{"7":{"en":["Tool","Check text."],"zh":["工具","检查文本。"]}},"fork":{}}')
        self.repos = [repo(1193463313, p.OWNER), repo()]
        self.records = []
        self.by_repo = {}
        self.requests = []
        self.count = 2
        mock = patch.object(p, "get", side_effect=self.api)
        self.get = mock.start()
        self.addCleanup(mock.stop)

    def api(self, path):
        self.requests.append(path)
        if path == p.USER:
            return {"id": 271468910, "login": p.OWNER, "public_repos": self.count}, ""
        if path.startswith(p.USER + "/repos?type=public&"):
            return self.repos, ""
        self.assertTrue(path.startswith("/repos/" + p.OWNER + "/"))
        self.assertIn("/releases?per_page=100&page=1", path)
        return self.by_repo.get(path.split("/")[3], self.records), ""

    def cli(self, mode="write", code=0):
        out = io.StringIO()
        with patch.object(sys, "argv", ["profile.py", mode]), redirect_stdout(out), redirect_stderr(out):
            self.assertEqual(p.main(self.root), code, out.getvalue())
        self.assertNotIn("BAD", out.getvalue())
        return self.file.read_text()

    def unchanged_error(self, mode="write"):
        before = self.file.read_bytes(), self.zh.read_bytes()
        self.cli(mode, 2)
        self.assertEqual(before, (self.file.read_bytes(), self.zh.read_bytes()))

    def test_idempotent_preserves_manual_bytes(self):
        before = self.file.read_bytes()
        self.cli("check", 1)
        self.assertEqual(self.file.read_bytes(), before)
        self.cli()
        result = self.file.read_bytes()
        self.assertTrue(result.startswith(b"[Chinese](README.zh-CN.md)\r\nIntro\r\n" + p.START + b"\r\n"))
        self.assertTrue(result.endswith(b"\r\n" + p.END + b"\r\nRights\r\n"))
        self.assertNotIn(b"\n", result.replace(b"\r\n", b""))
        with patch.object(p.os, "replace") as replace:
            for mode in ("check", "prune", "write"):
                self.cli(mode)
            replace.assert_not_called()

    def test_new_fork_archive_no_releases(self):
        self.repos.append(repo(9, "new_repo", fork=True, archived=True))
        self.count += 1
        result = self.cli()
        self.assertIn("Unclassified fork · archived", result)
        self.assertIn("Check text. | — | — |", result)
        self.assertIn("待分类（fork） · 已归档", self.zh.read_text())
        self.assertNotIn("BAD", result + self.zh.read_text())
        self.assertNotIn(f"{p.OWNER}/{p.OWNER}", result)
        self.assertEqual(2, sum("/releases?" in path for path in self.requests))

    def test_public_only(self):
        self.repos += [repo(10, "BAD-a", private=True), repo(11, "BAD-b", visibility="internal"),
                       repo(12, "BAD-c", visibility="private")]
        self.assertNotIn("BAD", self.cli() + self.zh.read_text())
        self.assertNotIn("BAD", str(self.requests))

    def assert_order(self, *expected):
        self.cli("pair")
        for lang, path in (("en", self.file), ("zh", self.zh)):
            body = path.read_text().split("<!-- projects:start -->\n")[1].split("<!-- projects:end -->")[0]
            self.assertEqual([key for key, _ in p.signature(lang, body)], list(expected))

    def test_order_across_forks_channels_and_unreleased(self):
        self.repos.extend([repo(8, "Zulu", fork=True, archived=True),
                           repo(9, "beta"), repo(10, "Alpine", fork=True), repo(11, "abc")])
        self.count = len(self.repos)
        self.records = [release(1, "v100", 1), release(2, "v2", 3, True)]
        self.by_repo = {
            "Zulu": [release(3, "v1", 4, project="Zulu")],
            "beta": [release(4, "v900", 5, project="beta", draft=True)],
            "Alpine": [],
            "abc": [release(5, "v77", 2, project="abc")],
        }
        text = self.cli()
        self.assert_order(8, 7, 11, 10, 9)
        self.assertIn("Unclassified fork · archived", text)
        self.assertIn("Tool · original", text)
        self.assertIn("工具 · 原创", self.zh.read_text())
        self.assertNotIn("v900", text)
        self.assertEqual(sum("/releases?" in path for path in self.requests), 5)

    def test_order_ties_ignore_api_order_catalog_and_pin_metadata(self):
        self.repos.extend([repo(8, "zulu", pinned=True), repo(9, "alpha", fork=True)])
        self.count = len(self.repos)
        self.records = [release(50, "v1", 2)]
        self.by_repo = {
            "alpha": [release(1, "v2", pre=True, project="alpha",
                              published_at="2026-01-02T20:00:00+08:00")],
            "zulu": [release(99, "v99", 2, project="zulu")],
        }
        before = self.cli()
        self.assert_order(9, 7, 8)
        self.repos.reverse()
        self.repos[1]["pinned"] = False
        self.assertEqual(before, self.cli("check"))
        self.repos[1]["pinned"] = True
        catalog = json.loads(self.catalog.read_text())
        new = {"en": ["Guide", "New examples."], "zh": ["指南", "新增示例。"]}
        catalog["original"] = {"8": new, **catalog["original"]}
        self.catalog.write_text(json.dumps(catalog))
        self.assertIn("New examples.", self.cli())
        self.assertIn("新增示例。", self.zh.read_text())
        self.assert_order(9, 7, 8)
        self.by_repo["zulu"].append(release(100, "v3", 4, True, project="zulu"))
        self.assertIn("[v3](", self.cli())
        self.assert_order(8, 9, 7)

    def test_order_recomputed_on_withdrawal_and_channel_change(self):
        self.repos.append(repo(8, "other"))
        self.count += 1
        self.by_repo["other"] = [release(1, "v5", 2, project="other")]
        self.records = [release(2, "v1", 1), release(3, "v2", 3, True)]
        self.cli()
        self.assert_order(7, 8)
        self.records[1]["draft"] = True
        self.assertNotIn("[v2](", self.cli())
        self.assert_order(8, 7)
        self.records[1].update(draft=False, prerelease=False)
        self.assertRegex(self.cli(), r"\| \[v2\]\(.+?\) \| — \|")
        self.assert_order(7, 8)
        self.records.clear()
        self.cli()
        self.assert_order(8, 7)
        self.by_repo["other"].clear()
        self.cli()
        self.assert_order(7, 8)

    def test_order_failed_late_repo_preserves_both_snapshots(self):
        self.repos.append(repo(8, "zulu"))
        self.count += 1
        self.by_repo["zulu"] = [release(1, "v5", 2, project="zulu")]
        self.cli()
        self.assert_order(8, 7)
        self.records = [release(2, "v7", 3)]
        self.by_repo["zulu"] = [release(project="zulu", published_at=None)]
        self.unchanged_error()
        self.assert_order(8, 7)

    def test_date_order_not_tag_order_and_flags_not_spelling(self):
        self.records = [release(7, "v99", 1), release(6, "3.0", 5, True),
                        release(5, "v2-rc", 3), release(9, "BAD", 6, draft=True)]
        for _ in range(2):
            result = self.cli()
            self.assertRegex(result, r"\| \[v2-rc\]\(.+?\) \| \[3\.0\]\(")
            self.assertNotIn("v99", result)
            self.assertNotIn("BAD", result)
            self.records.reverse()

    def test_timezone_then_id_tiebreak(self):
        self.records = [release(8, "a", published_at="2026-01-02T01:00:00+08:00"),
                        release(3, "b", published_at="2026-01-01T18:00:00Z"),
                        release(4, "c", published_at="2026-01-01T13:00:00-05:00")]
        self.assertIn("[c](", self.cli())

    def test_withdrawal_deletion_and_preview_only(self):
        self.records = [release(2, "next", 2, True), release()]
        self.assertIn("[v1](", self.cli())
        self.assertNotIn(p.NO_REGULAR["zh"], self.zh.read_text())
        self.records[1]["draft"] = True
        self.assertIn("| — | [next](", self.cli())
        self.assertIn(p.NO_REGULAR["zh"], self.zh.read_text())
        self.assertIn("| — | [next](", self.zh.read_text())
        self.records.clear()
        self.assertIn("| — | — |", self.cli())
        self.assertNotIn("[next](", self.file.read_text() + self.zh.read_text())

    def test_prune_does_not_refresh_remaining_cells(self):
        self.repos.append(repo(8, "old"))
        self.count += 1
        self.cli()
        self.repos.pop()
        self.count -= 1
        self.requests.clear()
        self.records = [release()]
        result = self.cli("prune")
        self.assertNotIn("old", result + self.zh.read_text())
        self.assertIn("Check text. | — | — |", result)
        self.assertFalse(any("/releases?" in path for path in self.requests))
        self.get.side_effect = HTTPError("BAD", 429, "BAD", {}, None)
        self.unchanged_error()

    def test_transfer_or_reuse_cannot_inherit_old_entry(self):
        self.cli()
        self.repos[-1] = repo(123, "demo")
        self.assertNotIn("demo", self.cli("prune"))
        self.assertIn("Unclassified", self.cli())

    def test_visibility_changes_during_refresh(self):
        def changing(path):
            if "direction=desc" in path:
                return self.repos[:1], ""
            return self.api(path)
        self.get.side_effect = changing
        self.unchanged_error()
        self.unchanged_error("prune")

    def test_missing_profile_short_list_and_invalid_owner(self):
        self.count = 3
        self.unchanged_error()
        self.count = 2
        self.repos[-1]["owner"]["login"] = "BAD"
        self.unchanged_error()
        self.repos = [repo()]
        self.unchanged_error()

    def test_http_rate_limits_or_failure_never_mean_empty(self):
        self.records = [release()]
        self.cli()
        for code in (301, 403, 404, 429, 500):
            def limited(path):
                if "/releases?" in path:
                    raise HTTPError("BAD", code, "BAD", {}, None)
                return self.api(path)
            self.get.side_effect = limited
            self.unchanged_error()

    def test_malformed_responses(self):
        for bad in (None, {}, [release(), release()], [release(published_at=None)],
                    [release(published_at="2026-01-01")], [release(prerelease=0)],
                    [release(draft=None)], [release(tag="BAD\n")], [release(tag="a/../Bad")],
                    [release(html_url="https://example.org/BAD")]):
            self.records = bad
            self.unchanged_error()

    def test_tag_display_is_literal_and_url_is_encoded(self):
        tag = "v3/a|b](evil)<img>&" + chr(96) + "$(whoami)"
        self.records = [release(tag=tag)]
        value = self.cli()
        self.assertIn("[" + p.literal(tag) + "](", value)
        self.assertEqual(tag, html.unescape(p.literal(tag)))
        self.assertIn("/releases/tag/" + quote(tag), value)
        self.assertNotIn("$(whoami)", value)
        self.assertNotIn("<img>", value)

    def test_both_endpoints_paginate_without_trusting_link_urls(self):
        next_link = '<https://example.org/BAD>; rel="next"'
        calls = []
        def paged(path):
            calls.append(path)
            if path == p.USER:
                return self.api(path)
            if "/releases?" in path:
                return ([release()], next_link) if path.endswith("page=1") else ([release(2, "v2", 2)], "")
            return (self.repos[:1], next_link) if path.endswith("page=1") else (self.repos[1:], "")
        self.get.side_effect = paged
        self.assertIn("[v2](", self.cli())
        self.assertEqual(3, sum("page=2" in path for path in calls))
        self.assertNotIn("BAD", str(calls))

    def test_broken_pagination_or_markers_do_not_write(self):
        self.get.side_effect = None
        self.get.return_value = self.repos, "broken"
        self.unchanged_error()
        self.get.return_value = self.repos, '<https://example.org/>; rel="next"'
        self.unchanged_error()
        self.get.reset_mock()
        for bad in (b"manual only", p.END + p.START, p.START * 2 + p.END):
            self.file.write_bytes(bad)
            self.unchanged_error()
        self.get.assert_not_called()

    def test_fetch_has_no_credentials_and_will_not_redirect(self):
        # Use the actual HTTP adapter with a fake transport, independent of CLI fixtures.
        response = io.BytesIO(b"[]")
        response.status = 200
        response.headers = Message()
        response.headers["Content-Type"] = "application/json"
        with patch.dict(p.os.environ, GITHUB_TOKEN="unused", GH_TOKEN="unused"), patch.object(p, "build_opener") as opener:
            opener.return_value.open.return_value = response
            self.assertEqual(fetch("/users/example/repos"), ([], ""))
            req = opener.return_value.open.call_args.args[0]
            self.assertEqual(req.full_url, "https://api.github.com/users/example/repos")
            self.assertFalse(req.has_header("Authorization"))
            self.assertIsNone(opener.call_args.args[0].redirect_request(req))

    def test_rename_and_visibility_removal(self):
        self.cli()
        self.repos[-1] = repo(7, "renamed")
        self.assertNotIn("demo", self.cli("prune"))
        self.assertIn("renamed", self.cli())
        self.count = 1
        self.repos[-1].update(private=True, visibility="private")
        self.requests.clear()
        self.assertNotIn("renamed", self.cli("prune") + self.zh.read_text())
        self.assertNotIn("renamed", self.cli())
        self.assertNotIn("renamed", str(self.requests))

    def test_repeated_pages_and_late_page_fail_closed(self):
        self.records = [release()]
        self.cli()
        def truncated(path):
            if "/releases?" not in path:
                return self.api(path)
            if "page=2" in path:
                raise TimeoutError("BAD")
            return [release(2, "new")], '<https://example.org/>; rel="next"'
        self.get.side_effect = truncated
        self.unchanged_error()

    def test_concurrent_manual_edit_survives(self):
        def edit(path):
            if "direction=desc" in path:
                self.file.write_bytes(b"Manual edit")
            return self.api(path)
        self.get.side_effect = edit
        self.cli("write", 2)
        self.assertEqual(self.file.read_bytes(), b"Manual edit")

    def test_pair_rejects_drift_without_fetching(self):
        self.records = [release(tag="v1")]
        self.cli()
        self.assertEqual(sum("/releases?" in url for url in self.requests), 1)
        original = self.zh.read_text()
        self.requests.clear()
        self.cli("pair")
        for target in ("[v1]", "/tag/v1", "<!-- 7 -->", "README.md", "最新正式版"):
            self.zh.write_text(original.replace(target, "BAD"))
            self.unchanged_error("pair")
        self.assertEqual(self.requests, [])
        self.cli("check", 1)
        self.cli()
        self.assertEqual(original, self.zh.read_text())
        self.assertTrue(original.endswith("\nRights\n"))

    def test_second_file_error_rolls_back_first(self):
        replace = p.os.replace
        def failing(source, target):
            if target == self.zh:
                raise OSError("BAD")
            replace(source, target)
        with patch.object(p.os, "replace", side_effect=failing) as calls:
            self.unchanged_error()
            self.assertEqual(calls.call_count, 3)

    def test_missing_translation_or_marker_fails_both(self):
        self.cli()
        self.catalog.write_text('{"original":{"7":{"en":["Tool","BAD"]}},"fork":{}}')
        self.unchanged_error()
        self.zh.write_bytes(self.zh.read_bytes().replace(p.END, b""))
        self.get.reset_mock()
        self.unchanged_error("prune")
        self.unchanged_error()
        self.get.assert_not_called()

    def test_public_template_and_notices(self):
        for name, other in [("README.md", "README.zh-CN.md"), ("README.zh-CN.md", "README.md")]:
            readme = (p.ROOT / name).read_bytes()
            self.assertEqual(readme.count(p.START), 1)
            self.assertEqual(readme.count(p.END), 1)
            self.assertIn(f"]({other})".encode(), readme.split(p.START)[0])
            footer = readme.split(p.END)[1]
            for link in (b"(LICENSE)", b"(docs/AI-USE-NOTICE.md)", b"(docs/ai-usage.json)"):
                self.assertIn(link, footer)
        license_text = (p.ROOT / "LICENSE").read_text()
        notice = json.loads((p.ROOT / "docs/ai-usage.json").read_text())
        self.assertEqual(notice, json.JSONDecoder().raw_decode(license_text[license_text.index("{"):])[0])
        self.assertEqual(notice["rider"]["version"], "R1")
