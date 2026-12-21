"""Run with python tests/benchmark.py. Synthetic one-line edits, no network."""
import json
import math
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/inspector.py"


def populate(repo, n):
    subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
    commits = (f"commit refs/heads/main\ncommitter Dev <dev@example.org> {1600000000+i} +0000\n"
               f"data 4\nedit\nM 100644 inline file\ndata 8\n{i:07d}\n\n" for i in range(n))
    subprocess.run(["git", "-C", repo, "fast-import", "--quiet"], check=True,
                   input="".join(commits).encode())


def measure(repo, n, action, runs):
    samples = []
    for _ in range(runs):
        start = time.perf_counter()
        data = json.loads(subprocess.check_output(
            [sys.executable, SCRIPT, action, "--path", repo]))
        samples.append(time.perf_counter() - start)
        assert data.get("commits", data.get("head_commits")) == n
    print(n, action, runs, "runs, P95 seconds",
          round(sorted(samples)[math.ceil(.95 * runs) - 1], 3), flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        for size in (10000, 100000):
            path = Path(temp) / str(size)
            populate(path, size)
            if size == 10000:
                measure(path, size, "overview", 20)
            measure(path, size, "history", 20 if size == 10000 else 3)
