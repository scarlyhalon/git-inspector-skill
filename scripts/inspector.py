"""Local, read-only Git queries for agents. Python 3.9+."""
import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path


def git(*args, data=None, out=subprocess.PIPE):
    command = ["git", "--no-pager", "--no-optional-locks", "--literal-pathspecs",
               "-c", "color.ui=false", "-c", "core.quotePath=false",
               "-c", "log.showSignature=false", "-C", opt.path, *args]
    result = subprocess.run(command, input=data, stdout=out, stderr=subprocess.PIPE,
                            env=dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0"))
    if result.returncode:
        raise ValueError(result.stderr.decode(errors="replace").strip())
    if result.stdout is not None:
        return result.stdout.decode(errors="replace")


def encode(item):
    return json.dumps(item, ensure_ascii=False, separators=(",", ":"))


def branch(name):
    for ref in ("refs/heads/" + name, "refs/remotes/" + name):
        if ref in refs:
            return ref
    raise ValueError("Unknown branch: " + name)


def revision(name):
    if name == "HEAD" or re.fullmatch("[a-fA-F0-9]{4,64}", name):
        return git("rev-parse", "--verify", "--end-of-options", name + "^{commit}").strip()
    return branch(name)


def scope():
    if opt.commit:
        return ["--no-walk", revision(opt.commit)]
    if opt.branch:
        return [branch(opt.branch)]
    if opt.base:
        return [revision(opt.base) + ".." + revision(opt.tip)]
    return ["--branches", "--remotes"] if refs else []


def timestamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def history():
    target = scope()
    if not target:
        return []
    args = ["log", "--no-notes", "--encoding=UTF-8", "-z",
            "--format=%H%x00%an%x00%ae%x00%aI%x00%cI%x00%P%x00%B"]
    if opt.no_merges:
        args.append("--no-merges")
    if opt.query:
        args.extend(["-i", "--fixed-strings", "--grep=" + opt.query])
    emails = {e.casefold() for e in opt.email}
    start = timestamp(opt.since) if opt.since else float("-inf")
    end = timestamp(opt.until) if opt.until else float("inf")
    if start >= end:
        raise ValueError("Expected since < until")
    raw = git(*args, *target, "--").split("\0")
    result = []
    for i in range(0, len(raw) - 1, 7):
        sha, name, email, authored, committed, parents, msg = raw[i:i+7]
        if emails and email.casefold() not in emails:
            continue
        if opt.author and name.casefold() != opt.author.casefold():
            continue
        if not start <= timestamp(authored if date_key == "authored" else committed) < end:
            continue
        result.append(dict(hash=sha, author=name, email=email, authored=authored,
                           committed=committed, parents=parents.split(), message=msg))
    return result


DIFF = ["--no-ext-diff", "--no-textconv", "--no-color", "-M"]
SHOW = ["log", "--no-walk=unsorted", "--stdin", "--root", "--diff-merges=first-parent",
        "--no-notes", *DIFF]


def hashes(rows):
    return "".join(r["hash"] + "\n" for r in rows).encode()


def add_stats(rows):
    if not rows:
        return
    by_id = {r["hash"]: r for r in rows}
    for r in rows:
        r["files"] = []
    raw = git(*SHOW, "--format=commit:%H", "--raw", "--numstat", "-z", "--", *opt.file,
              data=hashes(rows))
    parts = iter(raw.split("\0"))
    for part in parts:
        if part.startswith("commit:"):
            files = by_id[part[7:]]["files"]
            statuses = {}
        elif part.lstrip("\n").startswith(":"):
            status = part.split()[-1][0]
            path = next(parts)
            if status in ("R", "C"):
                path = next(parts)
            statuses[path] = status
        elif part:
            plus, minus, path = part.lstrip("\n").split("\t", 2)
            item = {"added": None if plus == "-" else int(plus),
                    "deleted": None if minus == "-" else int(minus)}
            if not path:
                item["old_path"], path = next(parts), next(parts)
            files.append(dict(path=path, status=statuses.get(path), **item))
    if opt.file:
        rows[:] = [r for r in rows if r["files"]]


def totals(rows):
    files = [f for r in rows for f in r["files"] if len(r["parents"]) < 2]
    return dict(commits=len(rows), merges=sum(len(r["parents"]) > 1 for r in rows),
                unique_paths=len({f["path"] for f in files}), file_changes=len(files),
                added=sum(f["added"] or 0 for f in files),
                deleted=sum(f["deleted"] or 0 for f in files),
                binary_changes=sum(f["added"] is None for f in files))


def page(items):
    return dict(total=len(items), offset=opt.offset,
                items=items[opt.offset:opt.offset + opt.limit],
                more=len(items) > opt.offset + opt.limit)


def markdown_text(value):
    return re.sub(r"([\\|\x60*_[\]<>!~])", r"\\\1", value.replace("\n", "\\n"))


def block(text, language):
    fence = "\x60" * max(3, 1 + max(map(len, re.findall(r"\x60+", text)), default=0))
    return f"\n{fence}{language}\n{text.rstrip(chr(10))}\n{fence}\n"


def render(project, day, rows, stats, md):
    title = f"{project} · {day}"
    yield "# " + markdown_text(title) if md else title
    yield ""
    yield (f"{stats['commits']} commits · {stats['unique_paths']} paths · "
           f"+{stats['added']} -{stats['deleted']}")
    if stats["merges"]:
        yield "Merge changes excluded from totals."
    if stats["shallow"]:
        yield "Partial history (shallow clone)."
    for row in rows:
        time = row[date_key][11:19]
        label = f"{time} {row['hash'][:12]} {row['author']}"
        yield ""
        if md:
            yield "## " + markdown_text(label)
            yield block(row["message"], "text")
            if row["files"]:
                yield "| File | Status | + | - |\n|---|---|---:|---:|"
        else:
            yield label + " " + row["message"].partition("\n")[0]
        for f in row["files"]:
            path = (f["old_path"] + " → " if "old_path" in f else "") + f["path"]
            status = f["status"] or "?"
            a, d = ("—", "—") if f["added"] is None else (f["added"], f["deleted"])
            if md:
                yield f"| {markdown_text(path)} | {status} | {a} | {d} |"
            else:
                yield f"  {status} {path} +{a} -{d}"
        if row.get("diff"):
            yield block(row["diff"], "diff") if md else row["diff"]


def archive(folder, rows, summary, formats):
    project = Path(opt.path).resolve().name or "repository"
    groups = {}
    for row in rows:
        groups.setdefault(row[date_key][:10], []).append(row)
    for day, items in groups.items():
        dest = folder / project / day[:7]
        dest.mkdir(parents=True, exist_ok=True)
        stats = dict(shallow=summary["shallow"], **totals(items))
        if opt.include_diff:
            raw = git(*SHOW, "--format=%x00%H%x00", "-p", f"-U{opt.context}", "--",
                      *opt.file, data=hashes(items)).split("\0")
            patches = dict(zip(raw[1::2], raw[2::2]))
            items = [dict(r, diff=patches[r["hash"]].lstrip("\n")) for r in items]
        stem = day
        version = 1
        while any((dest / f"{stem}.{fmt}").exists() for fmt in formats):
            version += 1
            stem = f"{day}-{version}"
        for fmt in formats:
            path = dest / f"{stem}.{fmt}"
            if fmt == "patch":
                with path.open("xb") as stream:
                    git(*SHOW, "--format=commit %H", "-p", f"-U{opt.context}", "--",
                        *opt.file, data=hashes(items), out=stream)
                continue
            with path.open("x", encoding="utf8") as stream:
                if fmt == "json":
                    stream.write(encode(dict(project=project, date=day, **stats)))
                elif fmt == "jsonl":
                    for row in items:
                        stream.write(encode(row) + "\n")
                else:
                    for line in render(project, day, items, stats, fmt == "md"):
                        stream.write(line + "\n")
    return dict(summary, output=str(folder / project), days=len(groups), formats=sorted(formats))


def export(rows, summary):
    folder = Path(opt.output).resolve()
    if opt.format:
        return archive(folder, rows, summary, formats)
    folder.mkdir(parents=True, exist_ok=True)
    result = archive(folder, rows, summary, {"md"})
    root = folder
    version = 1
    while any((folder / name).exists() for name in ("commits.jsonl", "summary.json", "changes.patch")):
        version += 1
        folder = root / f"export-{version}"
        folder.mkdir(exist_ok=True)
    with (folder / "commits.jsonl").open("w", encoding="utf8") as stream:
        for row in rows:
            stream.write(encode(row) + "\n")
    if opt.mode == "patch":
        with (folder / "changes.patch").open("wb") as stream:
            if rows:
                git(*SHOW, "--format=commit %H", "-p", f"-U{opt.context}", "--",
                    *opt.file, data=hashes(rows), out=stream)
    (folder / "summary.json").write_text(encode(summary), encoding="utf8")
    return dict(result, archive=result["output"], output=str(folder))


def query():
    action = opt.action
    if action == "branches":
        return page([ref.split("/", 2)[-1] for ref in refs])
    if action == "tags":
        return page(git("tag", "-n").splitlines())
    if action == "status":
        return page(git("status", "--porcelain=v1", "-uall").splitlines())
    if action == "remotes":
        return page([re.sub(r"(://)[^/]*@", r"\1", x).split("?")[0]
                     for x in git("remote", "-v").splitlines()])
    if action == "filetypes":
        paths = git("ls-files", "--full-name", "-z").split("\0")[:-1]
        return page(Counter(Path(p).suffix[1:] or "(none)" for p in paths).most_common())
    if action == "diff":
        if opt.commit:
            cmd = ["show", "--format=", "--diff-merges=first-parent", "--root",
                   revision(opt.commit)]
        elif opt.base:
            cmd = ["diff", revision(opt.base), revision(opt.tip)]
        else:
            raise ValueError("diff requires --commit or --base and --tip")
        patch = git(*cmd, *DIFF, f"-U{opt.context}", "--", *opt.file)
        return page(patch.splitlines())
    rows = history()
    if action != "contributors" or opt.file:
        add_stats(rows)
    if action == "contributors":
        return page(Counter((r["author"], r["email"]) for r in rows).most_common())
    summary = dict(shallow=git("rev-parse", "--is-shallow-repository").strip() == "true",
                   **totals(rows))
    if opt.output:
        return export(rows, summary)
    if opt.mode == "summary" or action == "diffstat":
        return summary
    result = page(rows)
    if opt.mode == "compact":
        result["items"] = [[r["hash"][:12], r["authored"], r["author"],
                            r["message"].partition("\n")[0][:160]] for r in result["items"]]
    return dict(summary, **result)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices="history log search diffstat contributors diff branches status tags remotes filetypes".split())
    parser.add_argument("--path", required=True)
    target = parser.add_mutually_exclusive_group()
    for key in ("branch", "commit", "base"):
        target.add_argument("--" + key)
    target.add_argument("--all-branches", action="store_true", help="Default history scope")
    for key in ("tip", "author", "since", "until", "query", "output"):
        parser.add_argument("--" + key)
    for key in ("email", "file"):
        parser.add_argument("--" + key, action="append", default=[])
    parser.add_argument("--no-merges", action="store_true")
    parser.add_argument("--date", choices=["author", "committer"], default="author")
    parser.add_argument("--mode", choices=["compact", "summary", "detail", "patch"], default="compact")
    for key, default in (("limit", 20), ("offset", 0), ("context", 3)):
        parser.add_argument("--" + key, type=int, default=default)
    parser.add_argument("--format", help="Comma-separated daily outputs: md,log,json,jsonl,patch")
    parser.add_argument("--include-diff", action="store_true", help="Embed changes in md, log or jsonl")
    opt = parser.parse_args()
    date_key = "authored" if opt.date == "author" else "committed"
    formats = set(opt.format.split(",")) if opt.format is not None else {"md"}
    if formats - {"md", "log", "json", "jsonl", "patch"}:
        parser.error("Use --format md,log,json,jsonl,patch or a subset")
    if (opt.format or opt.include_diff) and not opt.output:
        parser.error("Export requires --output DIRECTORY")
    if opt.include_diff and not formats.intersection({"md", "log", "jsonl"}):
        parser.error("--include-diff needs md, log or jsonl")
    if opt.format and opt.mode == "patch":
        formats.add("patch")
    if bool(opt.base) != bool(opt.tip) or min(opt.offset, opt.context, opt.limit - 1) < 0:
        parser.error("Pair --base with --tip. Require limit >= 1, offset/context >= 0.")
    if opt.output and opt.action not in ("history", "log", "search"):
        parser.error("Export with history, log or search")
    if opt.mode == "patch" and not opt.output:
        parser.error("Use history --mode patch --output NEW_FOLDER")
    if opt.action == "search" and not opt.query:
        parser.error("search requires --query")
    try:
        refs = git("for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes").splitlines()
        print(encode(query()))
    except (OSError, ValueError) as error:
        sys.exit(str(error))
