"""Offline black-box tests for the inspector. Only temporary repositories are mutated."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/inspector.py"


class Suite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.repo = cls.root / "Project"
        cls.repo.mkdir()
        cls.git("init", "-b", "main")
        cls.git("config", "user.name", "Dev")
        cls.git("config", "user.email", "dev@example.org")
        cls.git("config", "core.autocrlf", "false")
        (cls.repo / "src").mkdir()
        (cls.repo / "src/a").write_bytes(b"seed\n")
        cls.git("add", ".")
        cls.git("commit", "--date=2024-01-31T23:00:00-05:00", "-m", "initial")
        cls.git("tag", "v1")
        cls.git("checkout", "-b", "feature/ui")
        cls.git("mv", "src/a", "src/页面")
        cls.git("commit", "--date=2024-02-02T09:00:00Z", "-m", "refactor: rename")
        (cls.repo / "src/页面").write_bytes(b"seed\nPmVersionPage\n")
        cls.git("add", ".")
        cls.git("commit", "--author=开发者 <DEV@example.org>", "--date=2024-02-03T09:00:00Z",
                "-m", "feat(ui)!: Page #42", "-m", "Body [abc]")
        cls.git("checkout", "main")
        (cls.repo / "blob").write_bytes(b"\x00abc")
        cls.git("add", ".")
        cls.git("commit", "--author=Other <other@example.org>", "--date=2024-02-04T09:00:00Z",
                "-m", "fix: binary", "-m", "BREAKING CHANGE: protocol")
        cls.git("tag", "before")
        cls.git("merge", "--no-ff", "feature/ui", "-m", "merge ui")
        cls.git("tag", "-a", "v2", "-m", "release")
        cls.git("update-ref", "refs/remotes/origin/main", "HEAD")
        cls.config = cls.root / "personal.json"
        cls.config.write_text(json.dumps(dict(emails=["dev@example.org", "other@example.org"])))

    @classmethod
    def git(cls, *args):
        return subprocess.check_output(["git", "-C", cls.repo, *args], encoding="utf8",
                                       stderr=subprocess.PIPE).strip()

    def run_cli(self, *args, repo=None, error=False, script=SCRIPT):
        result = subprocess.run([sys.executable, script, *args, "--path", repo or self.repo],
                                capture_output=True, env=dict(os.environ, HOME=str(self.root),
                                                              USERPROFILE=str(self.root)))
        self.assertEqual(result.returncode != 0, error, result.stderr.decode(errors="replace"))
        if error:
            self.assertNotIn(b"Traceback", result.stderr)
            return
        return json.loads(result.stdout)

    def test_queries(self):
        q = self.run_cli
        result = q("history", "--branch", "feature/*", "--limit", "1", "--offset", "1")
        self.assertEqual((result["total"], result["added"], result["items"][0][-1]),
                         (3, 2, "refactor: rename"))
        self.assertEqual(q("history", "--branch", "origin/main~1")["commits"], 2)
        self.assertEqual(q("history", "--branch", "v2^2", "--since", "2024-02-02T09:00:00Z",
                           "--until", "2024-02-03T09:00:00Z")["commits"], 1)
        self.assertEqual(q("history", "--since", "7d", "--date", "committer")["commits"], 5)
        detail = q("history", "--commit", "v2^2", "--mode", "detail")["items"][0]
        self.assertEqual(detail["message"].strip(), self.git("show", "-s", "--format=%B", "v2^2"))
        self.assertEqual(detail["files"][0]["added"], 1)
        self.assertIn("+PmVersionPage", q("diff", "--commit", "v2^2")["items"])
        self.assertEqual(q("search", "--query", "BODY", "--query", "fix")["total"], 2)
        self.assertEqual(q("search", "--query", "BODY", "--query", "fix", "--all-match")["total"], 0)
        self.assertEqual(q("search", "--query", "[abc]")["total"], 1)
        self.assertEqual(q("search", "--query", "^feat|^fix", "--regex")["total"], 2)
        for args in (["PmVersionPage"], ["Pm.*Page", "--pickaxe-regex"]):
            self.assertEqual(q("search", "--pickaxe", *args, "--query", "Body")["total"], 1)
        q("history", "--commit", "missing", error=True)
        q("history", "--branch", "--help", error=True)

    def test_file(self):
        q = self.run_cli
        rows = q("file-history", "--branch", "feature/ui", "--file", "src/页面")["items"]
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1]["files"][0]["old_path"], "src/a")
        item = q("blame", "--commit", "v2", "--file", "src/页面")
        self.assertEqual((item["lines"], item["total"], item["items"][0]["share"]), (2, 1, 1))

    def test_state(self):
        q = self.run_cli
        info = q("overview")
        self.assertEqual((info["head_commits"], info["all_commits"], info["tags"]), (5, 5, 3))
        self.assertEqual(info["latest_tag"], "v2")
        self.assertIsNone(q("status", "--mode", "summary")["upstream"])
        self.assertEqual(q("branches", "--mode", "detail")["total"], 3)
        self.assertEqual(q("tags", "--mode", "detail")["total"], 3)
        self.assertEqual(q("history")["binary_changes"], 1)
        with tempfile.TemporaryDirectory() as t:
            subprocess.check_call(["git", "init", "-q", "-b", "main", t])
            self.assertEqual(q("overview", repo=t)["head_commits"], 0)
            self.assertEqual(q("history", repo=t)["commits"], 0)
            (Path(t) / "a").write_bytes(b"abc")
            subprocess.check_call(["git", "-C", t, "add", "a"])
            (Path(t) / "a").write_bytes(b"abcd")
            (Path(t) / "b").touch()
            state = q("status", "--mode", "summary", repo=t)
            self.assertEqual([state[k] for k in ("staged", "unstaged", "untracked")], [1, 1, 1])

    def test_compare(self):
        q = self.run_cli
        diff = q("compare", "--base", "before", "--tip", "feature/ui", "--estimate", "--large-lines", "1")
        self.assertEqual((diff["ahead"], diff["behind"]), (2, 1))
        self.assertEqual(diff["merge_base"], self.git("rev-parse", "v1"))
        self.assertTrue(diff["large_diff"])
        self.assertEqual(diff["overlap"]["total"], 0)
        main = q("history", "--branch", "main", "--first-parent", "--mode", "detail")
        self.assertEqual(main["total"], 3)
        self.assertEqual(main["items"][0]["merge_sources"], [self.git("rev-parse", "feature/ui")])
        self.assertGreater(q("history", "--include-merges")["added"], q("history")["added"])

    def test_buckets(self):
        q = self.run_cli
        self.assertEqual(q("timeline", "--grain", "month", "--no-merges")["total"], 2)
        self.assertEqual(q("timeline", "--grain", "month", "--no-merges", "--tz", "UTC")["total"], 1)
        self.assertEqual(q("timeline", "--grain", "week", "--no-merges")["total"], 1)
        out = self.root / "out"
        for _ in range(2):
            q("history", "--output", out, "--format", "json", "--grain", "week",
              "--no-merges", "--tz", "UTC")
        record = json.loads((out / "Project/2024-01/2024-01-29-2.json").read_text())
        self.assertEqual(len(record["hashes"]), 4)

    def test_analysis(self):
        q = self.run_cli
        people = q("profiles")["items"]
        self.assertEqual(people[0]["commits"], 4)
        self.assertEqual(set(people[0]["aliases"]), {"Dev", "开发者"})
        self.assertEqual(q("profiles", "--identity", self.config)["total"], 1)
        self.assertEqual(q("history", "--me", "--identity", self.config)["total"], 5)
        self.assertEqual(q("history", "--email", "dev@example.org", "--identity", self.config)["total"], 5)
        module = q("modules")["items"][0]
        self.assertEqual((module["path"], module["share"], module["bus_factor"]), ("src", 1, 1))
        self.assertEqual(q("hotspots")["items"][0]["changes"], 2)
        result = q("health", "--large-files", "1")
        self.assertEqual(result["top_share"], .8)
        self.assertEqual(sum(result["size_distribution"].values()), 4)
        self.assertEqual(result["large_share"], 1)
        self.assertTrue(q("graph", "--limit", "2")["more"])
        current = q("trend", "--grain", "month", "--date", "committer")
        self.assertEqual(current["current"]["commits"], 5)
        self.assertIsNone(current["percent"]["commits"])
        self.assertEqual(current["delta"]["commits"], 5)
        with tempfile.TemporaryDirectory() as out:
            r = q("health", "--format", "md,json", "--output", out)
            self.assertEqual(len(r["output"]), 2)
            self.assertIn("bus_factor", (Path(out) / "health.md").read_text("utf8"))

    def test_release(self):
        q = self.run_cli
        args = ["changelog", "--base", "v1", "--tip", "v2"]
        data = q(*args)
        self.assertEqual(data["commits"], 3)
        self.assertTrue(data["groups"]["fix"][0]["breaking"])
        feature = data["groups"]["feat"][0]
        self.assertEqual(feature["issues"], ["42"])
        self.assertTrue(feature["breaking"])
        out = self.root / "release"
        q(*args, "--output", out, "--format", "md,json")
        self.assertIn("BREAKING", (out / "changelog.md").read_text("utf8"))
        self.assertEqual(json.loads((out / "changelog.json").read_text()), data)

    def test_multi_and_edges(self):
        q = self.run_cli
        with tempfile.TemporaryDirectory() as t:
            other = Path(t) / "Other"
            subprocess.check_call(["git", "clone", "-q", "--depth=1", self.repo.as_uri(), other])
            subprocess.check_call(["git", "-C", other, "checkout", "-q", "--detach"])
            self.assertIsNone(q("overview", repo=other)["branch"])
            self.assertTrue(q("history", repo=other)["shallow"])
            args = ["multi", "--path", other, "--identity", self.config, "--me"]
            result = q(*args)
            self.assertEqual(result["total"]["commits"], 6)
            self.assertEqual(result["total"]["authors"], 1)
            self.assertTrue(result["shallow"])
            q(*args, "--format", "md,json", "--output", t)
            self.assertIn("Project", (Path(t) / "multi.md").read_text("utf8"))
            self.assertEqual(len(json.loads((Path(t) / "multi.json").read_text("utf8"))["projects"]), 2)

    def test_review(self):
        from unittest.mock import patch
        from argparse import Namespace
        sys.path.insert(0, str(SCRIPT.parent))
        self.addCleanup(sys.path.pop, 0)
        import review_api
        self.run_cli("review", "--provider", "github", "--project", "o/p", "--number", "1", error=True)
        args = Namespace(provider="github", project="o/p", number=1, token_env=None,
                         api_base=None, limit=20, offset=0)
        samples = [dict(title="PR", state="closed", merged=True, commits=1),
                   [dict(user=dict(login="dev"))], [dict(sha="abc")]]
        with patch.object(review_api, "fetch", side_effect=samples):
            result = review_api.review(args)
            self.assertEqual((result["state"], result["reviewers"], result["items"]),
                             ("merged", ["dev"], ["abc"]))
        args.provider = "gitlab"
        samples = [dict(title="MR", state="opened", reviewers=[dict(username="user")]), [dict(id="def")]]
        with patch.object(review_api, "fetch", side_effect=samples) as fetch:
            self.assertEqual(review_api.review(args)["items"], ["def"])
            self.assertIn("o%2Fp", fetch.call_args.args[0])

    def test_upgrade(self):
        with tempfile.TemporaryDirectory() as t:
            args = [sys.executable, SCRIPT.parents[1] / "install.py", "both", "--root", t]
            subprocess.check_output(args)
            target = Path(t) / ".workbuddy/skills/git-inspector"
            (target / "SKILL.md").write_text("old")
            subprocess.check_output([*args, "--upgrade"])
            backup = next((Path(t) / ".workbuddy/skill-backups").glob("*/git-inspector/SKILL.md"))
            self.assertEqual(backup.read_text(), "old")
            self.assertTrue((target / "scripts/review_api.py").is_file())
            self.assertEqual((target / "SKILL.md").read_bytes(), (SCRIPT.parents[1] / "SKILL.md").read_bytes())

    def test_overlap_and_readonly(self):
        with tempfile.TemporaryDirectory() as t:
            def git(*args, check=True):
                return subprocess.run(["git", "-C", t, "-c", "user.name=Dev", "-c",
                                       "user.email=dev@example.org", *args],
                                      check=check, capture_output=True).stdout
            git("init", "-b", "main")
            for name in ("start", "feature", "main"):
                if name == "feature":
                    git("checkout", "-b", name)
                elif name == "main":
                    git("checkout", name)
                (Path(t) / "same").write_bytes(name.encode())
                git("add", "same")
                git("commit", "-m", name)
            git("remote", "add", "origin", "https://example.invalid/repo")
            git("config", "branch.main.remote", "origin")
            git("config", "branch.main.merge", "refs/heads/main")
            git("merge", "feature", check=False)
            def snapshot():
                return {str(p): p.read_bytes() for p in Path(t).rglob("*") if p.is_file()}
            before = snapshot()
            status = self.run_cli("status", "--mode", "summary", repo=t)
            self.assertEqual(status["conflicted"], 1)
            self.assertTrue(status["gone"])
            result = self.run_cli("compare", "--base", "main", "--tip", "feature", "--estimate", repo=t)
            self.assertEqual(result["possible_conflicts"]["items"], ["same"])
            self.run_cli("overview", repo=t)
            self.run_cli("history", repo=t)
            self.assertEqual(before, snapshot())
            self.assertEqual(len(self.run_cli("graph", "--commit", "HEAD", repo=t)["items"]), 1)

    def test_invalid_utf8_and_deleted_code(self):
        with tempfile.TemporaryDirectory() as t:
            subprocess.check_call(["git", "init", "-q", "-b", "main", t])
            data = (b"commit refs/heads/main\ncommitter Dev <dev@example.org> 1600000000 +0000\n"
                    b"data 4\nseed\nM 100644 inline bad\xff\ndata 7\nneedle\n\n"
                    b"commit refs/heads/main\ncommitter Dev <dev@example.org> 1600001000 +0000\n"
                    b"data 4\ndrop\nD bad\xff\n\n")
            subprocess.run(["git", "-C", t, "fast-import", "--quiet"], input=data, check=True)
            result = self.run_cli("search", "--pickaxe", "needle", "--mode", "detail", repo=t)
            self.assertEqual(result["total"], 2)
            self.assertEqual(result["items"][0]["files"][0]["deleted"], 1)
            self.assertEqual(result["items"][1]["files"][0]["added"], 1)

    def test_legacy(self):
        old = os.environ.get("INSPECTOR_BASELINE")
        if not old:
            self.skipTest("Set INSPECTOR_BASELINE to compare with 1.0")
        actions = "branches tags status remotes filetypes log history diffstat contributors".split()
        for cmd in [[a] for a in actions] + [["diff", "--commit", "HEAD"], ["search", "--query", "fix"],
                                            ["history", "--mode", "detail"]]:
            args = [*cmd, "--path", self.repo]
            self.assertEqual(subprocess.check_output([sys.executable, SCRIPT, *args]),
                             subprocess.check_output([sys.executable, old, *args]))
