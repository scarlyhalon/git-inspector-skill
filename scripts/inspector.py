"""Local, read-only Git queries for agents. Python 3.9+."""
import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from fnmatch import fnmatchcase
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pathlib import Path


def git(*args, data=None, out=subprocess.PIPE, missing=False):
    command = ["git", "--no-pager", "--no-optional-locks", "--literal-pathspecs",
               "-c", "color.ui=false", "-c", "core.quotePath=false",
               "-c", "core.fsmonitor=false", "-c", "protocol.allow=never",
               "-c", "log.showSignature=false", "-C", opt.path, *args]
    result = subprocess.run(command, input=data, stdout=out, stderr=subprocess.PIPE,
                            env=dict(os.environ, LC_ALL="C", GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0"))
    if result.returncode:
        if missing and result.returncode == 1:
            return ""
        raise ValueError(result.stderr.decode(errors="replace").strip())
    if result.stdout is not None:
        return result.stdout.decode(errors="replace")


def encode(item):
    return json.dumps(item, ensure_ascii=False, separators=(",", ":"))


def revision(name):
    for ref in ("refs/heads/" + name, "refs/remotes/" + name):
        if ref in refs:
            name = ref
            break
    try:
        return git("rev-parse", "--verify", "--end-of-options", name + "^{commit}").strip()
    except ValueError as error:
        raise ValueError(f"Cannot resolve commit {name!r}. Check local refs and clone depth.") from error


def scope():
    if opt.commit:
        return ["--no-walk", revision(opt.commit)]
    if opt.branch:
        if "*" in opt.branch or "?" in opt.branch:
            matches = [r for r in refs if fnmatchcase(r.split("/", 2)[2], opt.branch)]
            if not matches:
                raise ValueError(f"No branches match {opt.branch!r}")
            return matches
        return [revision(opt.branch)]
    if opt.base:
        return [revision(opt.base) + ".." + revision(opt.tip)]
    return ["--branches", "--remotes"] if refs else []


def boundary(value):
    if value == "now":
        return now.timestamp()
    if value in ("today", "yesterday"):
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return (midnight - timedelta(days=int(value == "yesterday"))).timestamp()
    match = re.fullmatch(r"(\d+)([hdw])", value)
    if match:
        return now.timestamp() - int(match[1]) * {"h": 3600, "d": 86400, "w": 604800}[match[2]]
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def zone(value):
    if not value:
        return None
    if value in ("Z", "UTC"):
        return timezone.utc
    if re.fullmatch(r"[+-]\d\d:\d\d", value):
        return datetime.fromisoformat("2000-01-01T00:00:00" + value).tzinfo
    try:
        return ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError("Timezone unavailable. Use UTC or a numeric offset such as +08:00.")


def local_time(row):
    dt = datetime.fromisoformat(row[date_key])
    return dt.astimezone(tz) if tz else dt


def period(date, unit):
    if unit == "week":
        return date - timedelta(days=date.weekday())
    return date.replace(day=1) if unit == "month" else date


def bucket(row):
    return period(local_time(row).date(), opt.grain).isoformat()


def history():
    target = scope()
    if not target:
        return []
    args = ["log", "--no-notes", "--encoding=UTF-8", "-z",
            "--format=%H%x00%an%x00%ae%x00%aI%x00%cI%x00%P%x00%B"]
    if opt.no_merges:
        args.append("--no-merges")
    if opt.first_parent:
        args.append("--first-parent")
    if opt.query:
        args.extend(["-i", "--extended-regexp" if opt.regex else "--fixed-strings"])
        args.extend("--grep=" + q for q in opt.query)
        if opt.all_match:
            args.append("--all-match")
    if opt.pickaxe:
        args.extend(["--no-ext-diff", "--no-textconv", "--root",
                     ("-G" if opt.pickaxe_regex else "-S") + opt.pickaxe])
    followed = {}
    if opt.action == "file-history":
        follow = git("log", "--follow", "-M", "--name-only", "--format=commit:%H", "-z",
                     *target, "--", *opt.file).split("\0")
        sha = None
        for field in follow:
            if field.startswith("commit:"):
                sha = field[7:]
            elif field and sha:
                followed[sha] = field.removeprefix("\n")
                sha = None
    emails = {identity(e) for e in opt.email}
    author_names = {n.casefold() for n in opt.author}
    author_ids = {aliases["name:" + n] for n in author_names if "name:" + n in aliases}
    if opt.me:
        if not personal:
            raise ValueError("Configure identities or Git user.email before using --me")
        emails.update(personal)
    start = boundary(opt.since) if opt.since else float("-inf")
    end = boundary(opt.until) if opt.until else float("inf")
    if start >= end:
        raise ValueError("Expected since < until")
    paths = opt.file if opt.pickaxe else []
    raw = git(*args, *target, "--", *paths).split("\0")
    result = []
    for i in range(0, len(raw) - 1, 7):
        sha, name, email, authored, committed, parents, msg = raw[i:i+7]
        if opt.action == "file-history" and sha not in followed:
            continue
        if emails and identity(email, name) not in emails:
            continue
        if opt.author and name.casefold() not in author_names and identity(email, name) not in author_ids:
            continue
        if (opt.since or opt.until) and not start <= datetime.fromisoformat(
                authored if date_key == "authored" else committed).timestamp() < end:
            continue
        result.append(dict(hash=sha, author=name, email=email, authored=authored,
                           committed=committed, parents=parents.split(), message=msg))
        if followed:
            result[-1]["followed_path"] = followed[sha]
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
    paths = [] if opt.action == "file-history" else opt.file
    raw = git(*SHOW, "--format=commit:%H", "--raw", "--numstat", "-z", "--", *paths,
              data=hashes(rows))
    parse_stats(raw, by_id)
    if opt.action == "file-history":
        for r in rows:
            name = r.pop("followed_path")
            r["files"] = [f for f in r["files"] if f["path"] == name]
    if opt.file:
        rows[:] = [r for r in rows if r["files"]]


def parse_stats(raw, by_id):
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



def counted(row):
    return opt.include_merges or len(row["parents"]) < 2


def totals(rows):
    files = [f for r in rows for f in r["files"] if counted(r)]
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
    if stats["merges"] and not opt.include_merges:
        yield "Merge changes excluded from totals."
    if stats["shallow"]:
        yield "Partial history (shallow clone)."
    for row in rows:
        time = local_time(row).strftime("%H:%M:%S" if opt.grain == "day" else "%Y-%m-%d %H:%M:%S")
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


def with_diffs(items):
    if not opt.include_diff:
        yield from items
        return
    for i in range(0, len(items), 16):
        batch = items[i:i + 16]
        raw = git(*SHOW, "--format=%x00%H%x00", "-p", f"-U{opt.context}", "--",
                  *opt.file, data=hashes(batch)).split("\0")
        patches = dict(zip(raw[1::2], raw[2::2]))
        for row in batch:
            yield dict(row, diff=patches[row["hash"]].lstrip("\n"))


def subdir(root, *parts):
    path = root.joinpath(*parts)
    if not path.resolve().is_relative_to(root):
        raise ValueError("Output path escapes destination")
    path.mkdir(parents=True, exist_ok=True)
    return path


def archive(folder, rows, summary, formats):
    project = Path(opt.path).resolve().name or "repository"
    groups = {}
    for row in rows:
        groups.setdefault(bucket(row), []).append(row)
    for day, items in groups.items():
        dest = subdir(folder, project, day[:7])
        stats = dict(shallow=summary["shallow"], **totals(items))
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
                    record = dict(project=project, date=day, **stats)
                    if opt.grain_explicit or opt.tz or opt.hashes:
                        record["hashes"] = [r["hash"] for r in items]
                    stream.write(encode(record))
                elif fmt == "jsonl":
                    for row in with_diffs(items):
                        stream.write(encode(row) + "\n")
                else:
                    for line in render(project, day, with_diffs(items), stats, fmt == "md"):
                        stream.write(line + "\n")
    result = dict(summary, output=str(folder / project), days=len(groups), formats=sorted(formats))
    if opt.grain_explicit or opt.tz or opt.hashes:
        result.update(grain=opt.grain, periods=len(groups), days=len({local_time(r).date() for r in rows}))
    return result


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
        folder = subdir(root, f"export-{version}")
    with (folder / "commits.jsonl").open("x", encoding="utf8") as stream:
        for row in rows:
            stream.write(encode(row) + "\n")
    if opt.mode == "patch":
        with (folder / "changes.patch").open("xb") as stream:
            if rows:
                git(*SHOW, "--format=commit %H", "-p", f"-U{opt.context}", "--",
                    *opt.file, data=hashes(rows), out=stream)
    with (folder / "summary.json").open("x", encoding="utf8") as stream:
        stream.write(encode(summary))
    return dict(result, archive=result["output"], output=str(folder))


def load_identity():
    global personal, aliases
    personal, aliases = set(), {}
    project = Path(opt.path) / ".git-inspector.json"
    path = Path(opt.identity) if opt.identity else (
        project if project.is_file() else Path.home() / ".git-inspector.json")
    if opt.identity or path.is_file():
        config = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(config, dict):
            raise ValueError("Identity file must be a JSON object")
        for field in ("emails", "names"):
            values = config.get(field, [])
            if not isinstance(values, list) or not all(isinstance(x, str) and x for x in values):
                raise ValueError(f"{field} must be an array of nonempty strings")
        if not config.get("emails"):
            raise ValueError("Identity file needs at least one email")
        primary = config["emails"][0].casefold()
        personal.add(primary)
        aliases = {e.casefold(): primary for e in config["emails"]}
        aliases.update({"name:" + n.casefold(): primary for n in config.get("names", [])})
    elif opt.me:
        email = git("config", "--get", "user.email", missing=True).strip().casefold()
        if email:
            personal.add(email)


def identity(email, name=""):
    key = email.casefold()
    return aliases.get(key, aliases.get("name:" + name.casefold(), key))


def person(row):
    return row.get("person") or identity(row["email"], row["author"])


def tracking(text):
    def count(word):
        match = re.search(word + r" (\d+)", text)
        return int(match[1]) if match else 0
    return dict(ahead=count("ahead"), behind=count("behind"), gone="gone" in text)


def ref_details(tags=False):
    fmt = "%(refname)%00%(objectname)%00%(creatordate:iso8601-strict)%00%(authorname)%00%(subject)%00%(upstream:short)%00%(upstream:track)%00%(*objectname)"
    data = git("for-each-ref", "--format=" + fmt, "--sort=-creatordate",
               *(["refs/tags"] if tags else ["refs/heads", "refs/remotes"]))
    result = []
    for line in data.rstrip("\n").split("\n") if data else []:
        ref, sha, date, author, title, upstream, track, peeled = line.split("\0")
        item = dict(name=ref.split("/", 2)[2], hash=peeled or sha, date=date, title=title)
        if not tags:
            item.update(author=author, remote=ref.startswith("refs/remotes/"),
                        upstream=upstream or None, **tracking(track))
        result.append(item)
    return result


def status():
    raw = git("status", "--porcelain=v2", "-b", "-uall", "-z").split("\0")
    headers = {}
    counts = dict(staged=0, unstaged=0, untracked=0, conflicted=0)
    iterator = iter(raw)
    for line in iterator:
        if line.startswith("# "):
            key, _, value = line[2:].partition(" ")
            headers[key] = value
        elif line.startswith("u "):
            counts["conflicted"] += 1
        elif line.startswith("? "):
            counts["untracked"] += 1
        elif line.startswith(("1 ", "2 ")):
            counts["staged"] += line[2] != "."
            counts["unstaged"] += line[3] != "."
            if line.startswith("2 "):
                next(iterator)
    branch = headers.get("branch.head")
    if branch == "(detached)":
        branch = None
    info = git("for-each-ref", "--format=%(refname)%00%(upstream:short)%00%(upstream:track)",
               "refs/heads/" + branch) if branch else ""
    upstream, track = "", ""
    for line in info.splitlines():
        ref, remote, text = line.split("\0")
        if ref == "refs/heads/" + branch:
            upstream, track = remote, text
    return dict(branch=branch, upstream=upstream or None, **tracking(track), **counts)


def overview():
    state = status()
    head = git("rev-parse", "--verify", "-q", "HEAD", missing=True).strip()
    dates = git("log", "--all", "--format=%ct").splitlines()
    latest = None
    if head:
        sha, author, date, subject = git("log", "-1", "--format=%H%x00%an%x00%cI%x00%s",
                                         "HEAD", "--").rstrip("\n").split("\0")
        state["head"] = dict(hash=sha, author=author, date=date, title=subject)
        if git("tag", "--merged", "HEAD").strip():
            latest = git("describe", "--tags", "--abbrev=0", "HEAD").strip()
    else:
        state["head"] = None
    def when(fn):
        return datetime.fromtimestamp(fn(map(int, dates)), timezone.utc).isoformat() if dates else None
    return dict(state, head_commits=int(git("rev-list", "--count", "HEAD")) if head else 0,
                all_commits=len(dates), first=when(min), last=when(max),
                local_branches=sum(r.startswith("refs/heads/") for r in refs),
                remote_branches=sum(r.startswith("refs/remotes/") and not r.endswith("/HEAD") for r in refs),
                tags=len(git("tag").splitlines()), remotes=len(git("remote").splitlines()),
                latest_tag=latest, shallow=shallow)


def blame():
    ref = revision(opt.commit or opt.branch or "HEAD")
    data = git("blame", "--line-porcelain", ref, "--", opt.file[0])
    owners = defaultdict(list)
    latest = None
    for line in data.split("\n"):
        if line.startswith("author "):
            name = line[7:]
        elif line.startswith("author-mail "):
            email = identity(line[12:].strip("<>"), name)
        elif line.startswith("author-time "):
            stamp = int(line[12:])
            owners[email].append((name, stamp))
            if latest is None or stamp > latest[0]:
                latest = stamp, name, email
    total = sum(map(len, owners.values()))
    items = []
    for email, lines in owners.items():
        names = Counter(name for name, _ in lines)
        items.append(dict(email=email, author=names.most_common(1)[0][0], aliases=list(names),
                          lines=len(lines), share=len(lines) / total,
                          latest=datetime.fromtimestamp(max(t for _, t in lines), timezone.utc).isoformat()))
    return dict(lines=total, latest_author=latest[1] if latest else None,
                **page(sorted(items, key=lambda x: -x["lines"])))


def changes(a, b):
    raw = git("diff", *DIFF, "--raw", "--numstat", "-z", a, b, "--", *opt.file)
    record = {"files": []}
    parse_stats("commit:diff\0" + raw, {"diff": record})
    return record["files"]


def churn(files):
    return sum((f["added"] or 0) + (f["deleted"] or 0) for f in files)


def large(files):
    return len(files) >= opt.large_files or churn(files) >= opt.large_lines


def intervals(base, tip, path):
    raw = git("diff", *DIFF, "-U0", base, tip, "--", path)
    for start, count in re.findall(r"^@@ -(\d+)(?:,(\d+))? ", raw, re.M):
        yield int(start), int(start) + max(1, int(count or 1)) - 1


def compare():
    base, tip = revision(opt.base), revision(opt.tip)
    common = git("merge-base", base, tip, missing=True).strip()
    behind, ahead = map(int, git("rev-list", "--left-right", "--count",
                                 base + "..." + tip).split())
    files = changes(base, tip)
    result = dict(merge_base=common or None, ahead=ahead, behind=behind,
                  fast_forward=common == base, states=dict(Counter(f["status"] for f in files)),
                  **page(files))
    stats = totals([{"files": files, "parents": []}])
    for key in ("commits", "merges"):
        del stats[key]
    result.update(stats)
    if opt.risk or opt.estimate:
        def touched(side):
            return {p for f in changes(common, side) for p in (f["path"], f.get("old_path")) if p}
        shared = sorted(touched(base) & touched(tip)) if common else []
        rows = history()
        add_stats(rows)
        result.update(overlap=page(shared) if common else None, large_diff=large(files),
                      large_commits=page([r["hash"] for r in rows if large(r["files"])]))
        if opt.estimate and common:
            suspects = []
            for path in shared:
                left = list(intervals(common, base, path))
                right = list(intervals(common, tip, path))
                if not left or not right or any(a <= d and c <= b for a, b in left for c, d in right):
                    suspects.append(path)
            result["possible_conflicts"] = page(suspects)
    return result


def timeline(rows):
    periods = defaultdict(list)
    for row in rows:
        periods[bucket(row)].append(row)
    return [dict(period=key, authors=len({person(r) for r in group}), **totals(group))
            for key, group in sorted(periods.items(), reverse=True)]


def profiles(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[person(row)].append(row)
    result = []
    for email, items in groups.items():
        names = Counter(r["author"] for r in items)
        dates = [local_time(r) for r in items]
        result.append(dict(email=email, author=names.most_common(1)[0][0], aliases=list(names),
                           active_days=len({d.date() for d in dates}), first=min(dates).isoformat(),
                           last=max(dates).isoformat(), **totals(items)))
    return sorted(result, key=lambda x: -x["commits"])


def attribution(rows, modules):
    groups = {}
    for row in rows:
        if not counted(row):
            continue
        stamp = local_time(row)
        for f in row["files"]:
            key = f["path"]
            if modules:
                key = key.split("/")[0] if "/" in key else "(root)"
            if key not in groups:
                groups[key] = dict(path=key, changes=0, added=0, deleted=0, latest=stamp,
                                   people=Counter(), frequency=Counter())
            item = groups[key]
            item["changes"] += 1
            item["added"] += f["added"] or 0
            item["deleted"] += f["deleted"] or 0
            item["latest"] = max(stamp, item["latest"])
            item["people"][person(row)] += churn([f])
            item["frequency"][person(row)] += 1
    for item in groups.values():
        people = item.pop("people")
        freq = item.pop("frequency")
        item.update(churn=item["added"] + item["deleted"], authors=len(people),
                    latest=item["latest"].isoformat())
        if modules:
            weights = people if item["churn"] else freq
            total = sum(weights.values())
            cumulative = 0
            for factor, (_, amount) in enumerate(weights.most_common(), 1):
                cumulative += amount
                if cumulative * 2 >= total:
                    break
            top = [dict(email=email, weight=n, share=n / total) for email, n in weights.most_common(3)]
            item.update(top_author=top[0]["email"], share=top[0]["share"], bus_factor=factor,
                        top=top, weight="churn" if item["churn"] else "changes")
    return sorted(groups.values(), key=lambda item: -item["changes"])


def changelog(rows):
    types = "feat fix perf refactor docs test build ci chore style revert".split()
    groups = defaultdict(list)
    for row in rows:
        msg = row["message"]
        title = msg.partition("\n")[0]
        match = re.match(r"^(\w+)(?:\([^)]*\))?(!)?:\s+", title)
        kind = match[1] if match and match[1] in types else "other"
        breaking = bool((match and match[2]) or re.search(r"^BREAKING[ -]CHANGE:", msg, re.M))
        issues = list(dict.fromkeys(re.findall(r"#(\d+)\b", msg)))
        groups[kind].append(dict(hash=row["hash"], title=title, breaking=breaking, issues=issues))
    return {k: groups[k] for k in types + ["other"] if k in groups}


def metrics(rows):
    days = {local_time(r).date() for r in rows}
    people = {person(r) for r in rows}
    stats = totals(rows)
    return dict(commits=len(rows), added=stats["added"], deleted=stats["deleted"],
                active_days=len(days), authors=len(people),
                commits_per_author=len(rows) / len(people) if people else 0)


def trend(rows):
    today = datetime.now(tz).date() if tz else now.date()
    unit = opt.grain if opt.grain_explicit else "week"
    start = period(today, unit)
    prior = period(start - timedelta(days=1), unit)
    end = period(start + timedelta(days={"day": 1, "week": 7, "month": 32}[unit]), unit)
    def span(a, b):
        return metrics([r for r in rows if a <= local_time(r).date() < b])
    prev, cur = span(prior, start), span(start, end)
    delta = {k: v - prev[k] for k, v in cur.items()}
    pct = {k: n * 100 / prev[k] if prev[k] else None for k, n in delta.items()}
    return dict(previous_start=str(prior), current_start=str(start), end=str(end),
                previous=prev, current=cur, delta=delta, percent=pct)


def report_list(items):
    if opt.output:
        return dict(total=len(items), items=items, more=False, offset=0)
    return page(items)


def health(rows):
    sizes = [r["files"] for r in rows if counted(r)]
    bins = Counter()
    for files in sizes:
        n = churn(files)
        bins["0" if not n else "1-50" if n <= 50 else "51-200" if n <= 200 else "201+"] += 1
    people = Counter(map(person, rows))
    return dict(**metrics(rows), top=people.most_common(3),
                top_share=max(people.values(), default=0) / len(rows) if rows else None,
                large_share=sum(map(large, sizes)) / len(sizes) if sizes else None,
                size_distribution=dict(bins), modules=report_list(attribution(rows, True)),
                activity=report_list(timeline(rows)),
                definitions=dict(top_share="largest contributor commits / all commits by email",
                                 size_distribution="added + deleted lines per counted commit",
                                 large_share=f"files >= {opt.large_files} or churn >= {opt.large_lines} / counted commits",
                                 bus_factor="fewest emails reaching 50% of churn, file changes if zero churn",
                                 merges_in_changes=opt.include_merges, grain=opt.grain,
                                 activity="commits include merges unless filtered; days use selected date and zone"))


def report(data):
    data = dict(shallow=shallow, **data)
    if not opt.output:
        return data
    root = Path(opt.output).resolve()
    root.mkdir(parents=True, exist_ok=True)
    saved = []
    for fmt in sorted(formats):
        path = root / f"{opt.action}.{fmt}"
        n = 1
        while path.exists():
            n += 1
            path = root / f"{opt.action}-{n}.{fmt}"
        with path.open("x", encoding="utf8") as stream:
            if fmt == "json":
                stream.write(encode(data))
            else:
                print("#", opt.action.title(), file=stream)
                if shallow:
                    print("\nPartial history (shallow clone).", file=stream)
                if opt.action == "changelog":
                    for kind, entries in data["groups"].items():
                        print("\n##", kind, "\n", file=stream)
                        for entry in entries:
                            flag = "**BREAKING** " if entry["breaking"] else ""
                            issues = " ".join("#" + n for n in entry["issues"])
                            print("-", flag + markdown_text(entry["title"]), entry["hash"][:12], issues, file=stream)
                elif opt.action == "multi":
                    print("\n| Project | Commits | + | - | Active days |\n|---|---:|---:|---:|---:|", file=stream)
                    for item in data["projects"] + [dict(name="Total", **data["total"])]:
                        print(f"| {markdown_text(item['name'])} | {item['commits']} | {item['added']} | "
                              f"{item['deleted']} | {item['active_days']} |", file=stream)
                    for project in data["projects"]:
                        print("\n##", markdown_text(project["name"]), file=stream)
                        for commit in project["records"]:
                            print("-", commit["hash"][:12], markdown_text(commit["title"]), file=stream)
                else:
                    print("\n| Metric | Value |\n|---|---:|", file=stream)
                    for key, value in data.items():
                        if not isinstance(value, (list, dict)):
                            print(f"| {key} | {value} |", file=stream)
                    print("\n## Top contributors\n", file=stream)
                    for email, count in data["top"]:
                        print(f"- {markdown_text(email)} · {count} commits", file=stream)
                    print("\n## Change sizes\n", file=stream)
                    for size, count in data["size_distribution"].items():
                        print(f"- {size} lines · {count} commits", file=stream)
                    print("\n## Ownership\n\n| Module | Authors | Top email | Share | Bus factor |"
                          "\n|---|---:|---|---:|---:|", file=stream)
                    for item in data["modules"]["items"]:
                        print(f"| {markdown_text(item['path'])} | {item['authors']} | "
                              f"{markdown_text(item['top_author'])} | {item['share']:.1%} | "
                              f"{item['bus_factor']} |", file=stream)
                    print("\n## Activity\n\n| Period | Commits | Authors | + | - |"
                          "\n|---|---:|---:|---:|---:|", file=stream)
                    for item in data["activity"]["items"]:
                        print(f"| {item['period']} | {item['commits']} | {item['authors']} | "
                              f"{item['added']} | {item['deleted']} |", file=stream)
                    print("\n## Definitions\n", file=stream)
                    for key, value in data["definitions"].items():
                        print(f"- {key} · {value}", file=stream)
        saved.append(str(path))
    return dict(output=saved, shallow=shallow, commits=data.get("commits", data.get("total", {}).get("commits")))


def setup_repo(path):
    global refs, shallow
    opt.path = path
    refs = git("for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes").splitlines()
    shallow = git("rev-parse", "--is-shallow-repository").strip() == "true"
    load_identity()


def multi():
    global shallow
    projects = []
    all_rows = []
    for path in dict.fromkeys(str(Path(p).resolve()) for p in paths):
        setup_repo(path)
        rows = history()
        add_stats(rows)
        item = dict(name=Path(path).name, path=path, shallow=shallow, **metrics(rows))
        for row in rows:
            row["person"] = person(row)
        if opt.output or opt.mode == "detail":
            records = [dict(hash=r["hash"], author=r["author"], date=r[date_key],
                            title=r["message"].partition("\n")[0]) for r in rows]
            item["records"] = records if opt.output else page(records)
        projects.append(item)
        all_rows.extend(rows)
    shallow = any(p["shallow"] for p in projects)
    return report(dict(projects=projects, total=metrics(all_rows)))


def graph():
    target = scope()
    if not target:
        return dict(items=[], more=False)
    if opt.commit:
        target = [target[-1] + "^!"]
    args = ["log", "--graph", "--oneline", "--decorate=short", "--no-color",
            f"--skip={opt.offset}", f"-n{opt.limit + 1}", "--format=%x01%h%d %s"]
    if opt.first_parent:
        args.append("--first-parent")
    lines = []
    count = 0
    for line in git(*args, *target, "--", *opt.file).splitlines():
        count += "\x01" in line
        if count > opt.limit:
            break
        lines.append(line.replace("\x01", "")[:240])
    return dict(items=lines, offset=opt.offset, more=count > opt.limit)


def query():
    action = opt.action
    if action == "graph":
        return graph()
    if action == "overview":
        return overview()
    if action == "status" and opt.mode == "summary":
        return status()
    if action in ("branches", "tags") and opt.mode == "detail":
        return page(ref_details(action == "tags"))
    if action == "blame":
        return blame()
    if action == "compare":
        return compare()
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
    if action == "changelog":
        opt.no_merges = True
        rows = history()
        if opt.file:
            add_stats(rows)
        result = dict(commits=len(rows), groups=changelog(rows if opt.output else page(rows)["items"]))
        if not opt.output and (opt.offset or len(rows) > opt.limit):
            result.update(offset=opt.offset, more=opt.offset + opt.limit < len(rows))
        return report(result)
    rows = history()
    if action in ("health", "hotspots", "modules", "profiles", "trend"):
        add_stats(rows)
        if action == "profiles":
            return page(profiles(rows))
        if action == "trend":
            return trend(rows)
        if action == "health":
            return report(health(rows))
        return page(attribution(rows, action == "modules"))
    if action != "contributors" or opt.file:
        add_stats(rows)
    if action == "contributors":
        return page(Counter((r["author"], r["email"]) for r in rows).most_common())
    if action == "timeline":
        return page(timeline(rows))
    if opt.first_parent or opt.include_merges:
        for row in rows:
            if len(row["parents"]) > 1:
                row["merge_sources"] = row["parents"][1:]
    summary = dict(shallow=shallow,
                   **totals(rows))
    if opt.output:
        return export(rows, summary)
    if opt.mode == "summary" or action == "diffstat":
        return summary
    result = page(rows)
    if opt.mode == "compact":
        result["items"] = [[r["hash"][:12], r[date_key], r["author"],
                            r["message"].partition("\n")[0][:160]] for r in result["items"]]
    return dict(summary, **result)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    actions = ("history log search diffstat contributors diff branches status tags remotes filetypes "
               "file-history overview blame compare timeline hotspots modules profiles health "
               "trend changelog multi graph review")
    parser.add_argument("action", choices=actions.split())
    parser.add_argument("--path", action="append")
    parser.add_argument("--online", action="store_true")
    parser.add_argument("--provider", choices=["github", "gitlab"])
    parser.add_argument("--project")
    parser.add_argument("--number", type=int)
    parser.add_argument("--token-env")
    parser.add_argument("--api-base")
    target = parser.add_mutually_exclusive_group()
    for key in ("branch", "commit", "base"):
        target.add_argument("--" + key)
    target.add_argument("--all-branches", action="store_true", help="Default history scope")
    for key in ("tip", "since", "until", "output", "tz", "identity", "pickaxe"):
        parser.add_argument("--" + key)
    for key in ("email", "file", "author", "query"):
        parser.add_argument("--" + key, action="append", default=[])
    parser.add_argument("--no-merges", action="store_true")
    parser.add_argument("--date", choices=["author", "committer"], default="author")
    parser.add_argument("--mode", choices=["compact", "summary", "detail", "patch"], default="compact")
    for key, default in (("limit", 20), ("offset", 0), ("context", 3)):
        parser.add_argument("--" + key, type=int, default=default)
    parser.add_argument("--format", help="Comma-separated daily outputs: md,log,json,jsonl,patch")
    parser.add_argument("--include-diff", action="store_true", help="Embed changes in md, log or jsonl")
    parser.add_argument("--grain", "--group-by", choices=("day", "week", "month"))
    for flag in ("first-parent", "include-merges", "regex", "all-match", "pickaxe-regex",
                 "me", "risk", "estimate", "hashes"):
        parser.add_argument("--" + flag, action="store_true")
    parser.add_argument("--large-files", type=int, default=20)
    parser.add_argument("--large-lines", type=int, default=500)
    opt = parser.parse_args()
    if opt.action == "review":
        sys.dont_write_bytecode = True
        if not (opt.online and opt.provider and opt.project and opt.number and opt.number > 0):
            parser.error("review requires --online --provider --project --number (positive)")
        if opt.limit <= 0 or opt.offset < 0:
            parser.error("Use positive limit and nonnegative offset")
        try:
            from review_api import review
            print(encode(review(opt)))
        except (ImportError, OSError, ValueError, KeyError, TypeError) as error:
            sys.exit(f"Review unavailable: {error}")
        sys.exit(0)
    if not opt.path or (len(opt.path) > 1 and opt.action != "multi"):
        parser.error("Pass one --path, or use multi with repeated --path")
    paths = opt.path
    opt.path = paths[0]
    opt.grain_explicit = bool(opt.grain)
    opt.grain = opt.grain or "day"
    now = datetime.now()
    if opt.action in ("file-history", "blame") and len(opt.file) != 1:
        parser.error("Specify exactly one --file")
    if opt.action == "blame" and opt.base:
        parser.error("blame requires a single revision")
    if opt.action == "file-history":
        opt.mode = "detail"
    if opt.action == "compare" and not opt.base:
        parser.error("compare requires --base and --tip")
    if min(opt.large_files, opt.large_lines) <= 0:
        parser.error("Use positive risk thresholds")
    if opt.pickaxe_regex and not opt.pickaxe:
        parser.error("--pickaxe-regex requires --pickaxe")
    date_key = "authored" if opt.date == "author" else "committed"
    formats = set(opt.format.split(",")) if opt.format is not None else {"md"}
    reports = ("health", "changelog", "multi")
    if opt.action in reports and (opt.include_diff or opt.mode == "patch"):
        parser.error("Use history to export patches")
    if opt.action in reports and formats - {"md", "json"}:
        parser.error("Report formats: md,json")
    if formats - {"md", "log", "json", "jsonl", "patch"}:
        parser.error("Use --format md,log,json,jsonl,patch or a subset")
    if (opt.format or opt.include_diff) and not opt.output and not (
            opt.action in reports and formats == {"json"} and not opt.include_diff):
        parser.error("Export requires --output DIRECTORY")
    if opt.include_diff and not formats.intersection({"md", "log", "jsonl"}):
        parser.error("--include-diff needs md, log or jsonl")
    if opt.format and opt.mode == "patch":
        formats.add("patch")
    if bool(opt.base) != bool(opt.tip) or min(opt.offset, opt.context, opt.limit - 1) < 0:
        parser.error("Pair --base with --tip. Require limit >= 1, offset/context >= 0.")
    if opt.output and opt.action not in ("history", "log", "search", *reports):
        parser.error("Export with history, log or search")
    if opt.mode == "patch" and not opt.output:
        parser.error("Use history --mode patch --output NEW_FOLDER")
    if opt.action == "search" and not (opt.query or opt.pickaxe):
        parser.error("search requires --query")
    try:
        tz = zone(opt.tz)
        if opt.action == "multi":
            result = multi()
        else:
            setup_repo(opt.path)
            result = query()
        if shallow:
            result["shallow"] = True
        print(encode(result))
    except (OSError, ValueError, OverflowError) as error:
        sys.exit(str(error))
