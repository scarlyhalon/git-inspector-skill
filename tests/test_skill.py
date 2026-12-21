import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/inspector.py"


def run(*args):
    return subprocess.check_output(args, encoding="utf8", stderr=subprocess.PIPE)


class TestSkill(unittest.TestCase):
    def test_install(self):
        with tempfile.TemporaryDirectory() as temp:
            for _ in range(2):
                run(sys.executable, ROOT / "install.py", "both", "--root", temp)
            for app in (".codebuddy", ".workbuddy"):
                dest = Path(temp) / app / "skills/git-inspector"
                self.assertTrue((dest / "SKILL.md").is_file())
                run(sys.executable, dest / "scripts/inspector.py", "--help")
            (dest / "SKILL.md").write_text("custom")
            with self.assertRaises(subprocess.CalledProcessError):
                run(sys.executable, ROOT / "install.py", "both", "--root", temp)

    def test_daily_exports(self):
        with tempfile.TemporaryDirectory() as temp:
            repo = Path(temp) / "测试"
            repo.mkdir()
            out = Path(temp) / "records"
            run("git", "init", "-b", "main", repo)
            for day in ("2026-01-31", "2026-02-01"):
                (repo / "file a").write_bytes((day + "\n").encode())
                run("git", "-C", repo, "add", ".")
                run("git", "-C", repo, "-c", "user.name=Example", "-c", "user.email=a@example.org",
                    "commit", "--date", day + "T23:59:00-05:00", "-m", "edit", "-m", "正文 " + chr(96)*3)

            def export(*args):
                return json.loads(run(sys.executable, SCRIPT, "history", "--path", repo,
                                      "--output", out, "--limit", "1", *args))

            result = export("--format", "md,log,json,jsonl,patch", "--include-diff")
            self.assertEqual(result["days"], 2)
            for day in ("2026-01-31", "2026-02-01"):
                base = out / repo.name / day[:7] / day
                md = base.with_suffix(".md").read_text("utf8")
                self.assertIn("正文", md)
                self.assertIn("| file a |", md)
                for ext in (".md", ".log", ".patch"):
                    self.assertIn("+" + day, base.with_suffix(ext).read_text("utf8"))
                self.assertIn("+" + day, json.loads(base.with_suffix(".jsonl").read_text("utf8"))["diff"])
                self.assertEqual(json.loads(base.with_suffix(".json").read_text("utf8"))["commits"], 1)
            self.assertFalse((out / "summary.json").exists())
            export()
            self.assertTrue((out / "summary.json").exists())
            self.assertNotIn("diff --git", Path(str(base) + "-2.md").read_text("utf8"))
            self.assertEqual(md, base.with_suffix(".md").read_text("utf8"))
            with self.assertRaises(subprocess.CalledProcessError):
                export("--format", "bad")

    def test_history(self):
        with tempfile.TemporaryDirectory() as temp:
            repo = Path(temp) / "工作 project"
            repo.mkdir()

            def git(*args):
                return run("git", "-C", repo, *args).strip()

            def call(*args):
                return json.loads(run(sys.executable, SCRIPT, *args, "--path", repo))

            git("init", "-b", "main")
            git("config", "user.name", "Example")
            git("config", "user.email", "example@example.org")
            f = repo / "文件 a"
            for i in range(7):
                f.write_bytes(f"v{i}\n".encode())
                git("add", ".")
                git("commit", "-m", f"edit | {i}", "-m", "说明 Body")
            git("switch", "-c", "topic")
            git("mv", f.name, "target")
            git("commit", "-m", "rename")
            git("update-ref", "refs/remotes/origin/topic", "HEAD")
            git("switch", "main")
            git("branch", "-D", "topic")
            git("commit", "--allow-empty", "--author=Other <other@example.org>", "-m", "other")
            self.assertEqual(call("log", "--branch", "main")["total"], 8)
            self.assertEqual(call("log", "--branch", "origin/topic")["total"], 8)
            result = call("history", "--email", "example@example.org", "--limit", "2")
            self.assertEqual((result["total"], result["added"], result["deleted"]), (8, 7, 6))
            self.assertTrue(result["more"])
            self.assertEqual(call("search", "--query", "body", "--file", f.name)["total"], 7)
            folder = Path(temp) / "export"
            call("history", "--author", "Example", "--mode", "patch", "--output", folder)
            rows = [json.loads(line) for line in (folder / "commits.jsonl").read_text("utf8").splitlines()]
            self.assertEqual(len(rows), 8)
            self.assertTrue(any("说明 Body" in r["message"] for r in rows))
            self.assertTrue(any("old_path" in item for r in rows for item in r["files"]))
            patch = (folder / "changes.patch").read_text("utf8")
            for row in rows:
                self.assertIn(row["hash"], patch)
            self.assertIn("-v5\n+v6", patch)
            self.assertNotIn(git("rev-parse", "HEAD"), patch)
            git("merge", "--no-ff", "origin/topic", "-m", "join")
            self.assertEqual(call("diffstat")["merges"], 1)
            self.assertEqual(call("history", "--no-merges")["total"], 9)
            self.assertEqual(git("branch", "--show-current"), "main")
            self.assertEqual(git("status", "--porcelain"), "")
            for action in ("tags", "status", "remotes", "filetypes", "branches", "contributors"):
                call(action)
            self.assertTrue(call("diff", "--commit", "HEAD")["items"])


if __name__ == "__main__":
    unittest.main()
