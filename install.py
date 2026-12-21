"""Copy only the runtime files. No network, package manager or shell profile changes."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("client", choices=["workbuddy", "codebuddy", "both"])
parser.add_argument("--root", type=Path, default=Path.home(), help="Home or project root")
args = parser.parse_args()
source = Path(__file__).resolve().parent
files = ["SKILL.md", "scripts/inspector.py"]
if sys.version_info < (3, 9):
    sys.exit("Python 3.9+ required")
if not shutil.which("git"):
    sys.exit("Git required on PATH")
subprocess.run(["git", "--version"], check=True)
clients = ["workbuddy", "codebuddy"] if args.client == "both" else [args.client]
for client in clients:
    target = args.root.resolve() / ("." + client) / "skills" / "git-inspector"
    if target.exists():
        if all((target / f).is_file() and (target / f).read_bytes() ==
               (source / f).read_bytes() for f in files):
            print("Already installed", target)
            continue
        sys.exit(f"Existing skill differs. Back up and move it before reinstalling: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        stage = Path(temp) / "git-inspector"
        (stage / "scripts").mkdir(parents=True)
        for f in files:
            shutil.copyfile(source / f, stage / f)
        subprocess.run([sys.executable, stage / files[1], "--help"],
                       check=True, stdout=subprocess.DEVNULL)
        stage.rename(target)
    print("Installed", target)
