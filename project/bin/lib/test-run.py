"""Create and clean up run records (Partitur, flows/evidence.md).

Usage:
  test-run new REPO_PATH [--root DIR]
  test-run gc [PATH...] [--root DIR] [--as NAME] [--request N] [--scratch DIR]

`new` creates <root>/<id>/ with id = <UTC timestamp>-<short commit SHA>, for
example 20261009T061500Z-7099ba2, writes run.md with the checkout's identity
and its creator (`by:`, the holder bound to this session by `ptt`, beside
this tool; `unknown` without one), and prints the directory path. Its
`builds:` field accepts `[]` as empty, one relative path, or an indented
block list of relative paths; `new` writes `builds: []`. The caller puts the
command, logs, outputs, exit status and counts there; large outputs are
recorded by SHA-256, size, and a compact numerical summary. A run directory
is written by one run and never reused. The default root is test-runs/ in
the workspace root (the parent of the records repository holding this tool's
directory).

`gc` is read-only: it prints a table of the run records and the commands that
would remove what may go, and removes nothing. A run's head is the request
whose branch or head it tested, else the task whose worktree it ran in
(worktrees/<task slug> by convention, or a path the task's charter or
amendments name); without a request, a worktree still present keeps the
head open. The head is concluded
when its request is merged or closed, or its task done or cancelled. A run is
cited when its id appears in a file of the records repository at HEAD, in a
records commit message, or in a commit message of a main branch in pr/repos.
- head open: the run is kept whole;
- cited, head concluded: its declared build directories may go; directories
  found by the transition rule (named build or build-*, or holding
  CMakeCache.txt) are marked inferred and may also go after inspection;
- not cited, head concluded: the whole directory may go;
- no head (a main branch, detached, or not found) and not cited: listed
  apart, never in the commands unless named.
Commands are given only for runs whose `by` is the caller (the holder bound
to this session, or --as NAME); others' runs and runs without `by` are shown
for information. Sizes and inferred build directories are inspected only for
proposed runs. A dash in the size column means the tree was not measured. PATHs (run records or other paths the user named) are
listed alone and given commands whatever their `by`. --request N limits the table
to runs whose head is request N. --scratch DIR lists the top-level entries of
a session's scratchpad with their sizes and the commands that would remove
them. Every command is static: `rm -rf -- '<absolute path>'` for a directory,
`rm -- '<absolute path>'` for anything else, without globs or variables.
"""
import argparse
import errno
import hashlib
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple, Optional

LIB = Path(__file__).resolve().parent         # bin/lib/, beside the commands
REC = LIB.parent.parent
WS = REC.parent


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def git_quiet(repo, *args, errors="strict"):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, errors=errors)
    return r.returncode, r.stdout


def sibling(name):
    """The tool `name` beside this one, loaded as a module, or None."""
    if not (LIB / f"{name}.py").is_file():
        return None
    sys.dont_write_bytecode = True    # no __pycache__ among the records' files
    if str(LIB) not in sys.path:
        sys.path.insert(0, str(LIB))
    try:
        import partitur_loader
        return partitur_loader.load(name, str(LIB))
    except (Exception, SystemExit):
        return None


def bound_holder():
    """The holder bound to this session by ptt, or None."""
    ptt = sibling("ptt")
    if ptt is None:
        return None
    try:
        return ptt.bound_here()
    except (Exception, SystemExit):
        return None


def cmd_new(a):
    try:
        sha = git(a.repo, "rev-parse", "HEAD")
        branch = git(a.repo, "branch", "--show-current") or "(detached)"
        dirty = git(a.repo, "status", "--porcelain")
        top = git(a.repo, "rev-parse", "--show-toplevel")
    except subprocess.CalledProcessError as e:
        sys.exit(f"test-run: {a.repo} is not a usable Git checkout: {e.stderr.strip()}")

    a.root.mkdir(parents=True, exist_ok=True)
    for _ in range(5):
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        run = a.root / f"{stamp}-{sha[:7]}"
        try:
            run.mkdir()
            break
        except FileExistsError:
            time.sleep(1)
    else:
        sys.exit("test-run: could not allocate a unique run id")

    (run / "run.md").write_text(
        "---\n"
        f"id: {run.name}\n"
        f"created: {stamp}\n"
        f"by: {bound_holder() or 'unknown'}\n"
        f"checkout: {top}\n"
        f"branch: {branch}\n"
        f"commit: {sha}\n"
        f"worktree_clean: {'no' if dirty else 'yes'}\n"
        "builds: []\n"
        "---\n\n"
        "# Test run\n\n"
        "## Purpose\n\n## Commands\n\n## Environment\n\n"
        "## Results\nExit status and passed/failed/skipped counts.\n\n"
        "## Files\nSmall files (logs, reports, diagnostic tables), kept in full.\n\n"
        "## Large outputs\n"
        "Not kept once the run's head is concluded and nothing cites it; record\n"
        "each with its hash and a compact numerical summary for tolerance-based\n"
        "comparison.\n\n"
        "| File | SHA-256 | Bytes | Summary |\n"
        "| --- | --- | --- | --- |\n"
    )
    print(run)


# --- gc ---------------------------------------------------------------------

def human(n):
    for unit in ("B", "K", "M", "G", "T"):
        if n < 1024 or unit == "T":
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1024


def removal(path):
    rm = ["rm", "-rf", "--"] if path.is_dir() and not path.is_symlink() else ["rm", "--"]
    return shlex.join(rm + [str(path)])


def largest_text(files):
    return ", ".join(f"{name} ({human(size)})" for size, name in files) or "-"


def run_header(run):
    path = run / "run.md"
    fields = {}
    builds = None
    builds_errors = []
    section = None
    if not path.is_file():
        return None
    try:
        stream = path.open(errors="replace")
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
        return None
    with stream:
        if stream.readline().rstrip("\r\n") != "---":
            return fields
        for line in stream:
            line = line.rstrip("\r\n")
            if line == "---":
                break
            if line[:1].isspace():
                item = line.strip()
                if section == "builds" and item:
                    match = re.fullmatch(r"-\s+(.+)", item)
                    if match:
                        builds.append(match.group(1).strip())
                    else:
                        builds_errors.append(
                            (item, "expected a '- path' list item")
                        )
                continue
            key, sep, value = line.partition(":")
            if sep:
                key, value = key.strip(), value.strip()
                section = key
                if key == "builds":
                    if value in ("", "[]"):
                        builds = []
                    elif value.startswith("[") and value.endswith("]"):
                        builds = []
                        builds_errors.append(
                            (value, "flow lists are not supported; "
                                     "use one path or a block list"))
                    else:
                        builds = [value]
                else:
                    fields[key] = value
    if builds is not None:
        fields["builds"] = builds
        fields["builds_errors"] = builds_errors
    return fields


def declared_build_dirs(run, header):
    """(valid, invalid) declarations; valid maps relative paths to written text.
    Duplicate and nested paths are pruned without changing written order."""
    invalid = list(header.get("builds_errors", []))
    candidates = {}
    if not header.get("builds"):
        return candidates, invalid
    root = run.resolve()
    for text in header["builds"]:
        if "\0" in text:
            invalid.append((text, "path contains a null byte"))
            continue
        rel = Path(text)
        if rel.is_absolute():
            invalid.append((text, "absolute path"))
            continue
        if ".." in rel.parts:
            invalid.append((text, "leaves the run record"))
            continue
        current = run
        problem = None
        for part in rel.parts:
            current /= part
            try:
                mode = current.lstat().st_mode
            except OSError:
                problem = "does not exist"
                break
            if stat.S_ISLNK(mode):
                problem = "path contains a symbolic link"
                break
        if problem:
            invalid.append((text, problem))
            continue
        if not current.is_dir():
            invalid.append((text, "not a directory"))
            continue
        resolved = current.resolve()
        if resolved == root:
            invalid.append((text, "must be below the run record"))
            continue
        if root not in resolved.parents:
            invalid.append((text, "leaves the run record"))
            continue
        candidates.setdefault(rel, text)

    valid = {relative: text for relative, text in candidates.items()
             if not any(parent in candidates for parent in relative.parents)}
    return valid, invalid


class Heads:
    """Requests, tasks, and main branches, to find a run's head."""

    def __init__(self, ptt=None):
        self.ptt = ptt
        self.requests, self.mains, self.notes = None, {}, []
        self.tasks = None
        self.primary_dirs = {}
        self.checkout_repos = {}
        self.pr = sibling("pr")
        root = REC / "pr"
        if self.pr is None or not (root / "repos").is_file():
            self.requests = []
            self.notes.append(f"no request table ({root / 'repos'}): requests not consulted")
        else:
            try:
                self.pr.load_repos(root, read_text=ptt["record_text"] if ptt else Path.read_text)
            except SystemExit as e:
                self.requests = []
                self.notes.append(f"request table unreadable: {e}")
            else:
                for name in self.pr.REPOS:
                    self.mains[name] = (self.pr.MAIN[name], (WS / self.pr.CHECKOUT[name]).resolve())

        self.main_branches = {main for main, _ in self.mains.values()}

    def load_requests(self):
        if self.requests is not None:
            return
        fields_for = self.ptt["message_fields"] if self.ptt else self.pr.front_matter
        self.requests = []
        for state, directory in self.pr.requests(REC / "pr", self.pr.STATES):
            fields = [fields_for(p) for p in self.pr.messages(directory)]
            if fields:
                first = fields[0]
                self.requests.append(dict(number=directory.name[:6], state=state,
                                          repo=first.get("repo", "?"), branch=first.get("branch", "?"),
                                          heads={msg.get("head", "") for msg in fields} - {"", "?"}))

    def load_tasks(self):
        self.tasks = []
        if self.ptt is None:
            tool = sibling("ptt")
            self.ptt = vars(tool) if tool else None
        if self.ptt is None:
            self.notes.append("no ptt beside this tool: tasks not consulted")
            return
        try:
            for i in self.ptt["infos"]():
                self.tasks.append(dict(id=self.ptt["tid"](i["number"]), slug=i["slug"],
                                       state=i["state"], directory=i["dir"]))
        except (Exception, SystemExit) as e:
            self.notes.append(f"tasks unreadable: {e}")

    def task_text(self, task):
        if "text" not in task:
            directory = task["directory"]
            paths = [directory / "charter.md"] + [
                e["path"] for e in self.ptt["events"](directory) if e["kind"] == "amend"]
            try:
                task["text"] = "".join(self.ptt["record_text"](p) for p in paths if p.is_file())
            except UnicodeDecodeError:
                task["text"] = "".join(p.read_text(errors="replace") for p in paths if p.is_file())
        return task["text"]

    def repo_of(self, checkout):
        """The repository name whose checkout or worktree `checkout` is, or None."""
        if not checkout.is_dir():
            for name, (_, primary) in self.mains.items():
                if checkout == primary:
                    return name
            return None
        rc, common = git_quiet(checkout, "rev-parse", "--path-format=absolute", "--git-common-dir")
        if rc:
            return None
        for name, (_, primary) in self.mains.items():
            if primary not in self.primary_dirs:
                rc, other = git_quiet(primary, "rev-parse", "--path-format=absolute",
                                      "--git-common-dir")
                self.primary_dirs[primary] = other.strip() if rc == 0 else None
            if self.primary_dirs[primary] == common.strip():
                return name
        return None

    def task_of(self, rel):
        """The task whose worktree is `rel` (worktrees/<name>): by convention
        the task with slug <name>, the one not closed or cancelled if several
        share it; else a task whose charter or amendments name the path."""
        if self.tasks is None:
            self.load_tasks()
        if len(rel.parts) == 2:
            same = [t for t in self.tasks if t["slug"] == rel.parts[1]]
            live = [t for t in same if t["state"] not in ("closed", "cancelled")]
            if len(same) == 1 or len(live) == 1:
                return same[0] if len(same) == 1 else live[0]
        mention = re.compile(re.escape(str(rel)) + r"(?![\w.-])")
        named = [t for t in self.tasks if mention.search(self.task_text(t))]
        return named[0] if len(named) == 1 else None

    def find(self, h):
        """(head label, state, request number or None) for a run header; state
        is open, concluded, or none."""
        self.load_requests()
        checkout = Path(h.get("checkout", "")).expanduser() if h.get("checkout") else None
        branch, commit = h.get("branch", ""), h.get("commit", "")
        # A detached or common main-branch checkout can only match by commit.
        # If no request pins this commit, it cannot have a task/worktree head.
        main_or_detached = branch == "(detached)" or self.main_branches == {branch}
        if main_or_detached and not any(commit in r["heads"] for r in self.requests):
            return "none", "none", None
        if checkout and checkout not in self.checkout_repos:
            self.checkout_repos[checkout] = self.repo_of(checkout)
        repo = self.checkout_repos.get(checkout)
        mains = {self.mains[repo][0]} if repo else self.main_branches
        hits = [r for r in self.requests
                if (repo is None or r["repo"] == repo)
                and ((commit and commit in r["heads"])
                     or (branch and branch not in mains and branch != "(detached)"
                         and r["branch"] == branch))]
        if hits:
            open_ = [r for r in hits if r["state"] == "open"]
            r = (open_ or sorted(hits, key=lambda r: r["number"]))[-1]
            state = "open" if open_ else "concluded"
            return f"pr {r['number']} ({r['state']})", state, r["number"]
        if checkout and branch not in mains and branch != "(detached)":
            try:
                rel = checkout.resolve().relative_to(WS.resolve())
            except ValueError:
                rel = None
            if rel is not None and rel.parts[:1] == ("worktrees",):
                task = self.task_of(rel)
                if task:
                    concluded = task["state"] in ("closed", "cancelled")
                    return (f"{task['id']} ({task['state']})",
                            "concluded" if concluded else "open", None)
            if checkout.is_dir() and checkout != (self.mains[repo][1] if repo else None):
                return f"worktree {checkout}", "open", None
        return "none", "none", None


def file_citations(ids):
    """Map run IDs to records files at HEAD that cite them."""
    cited = {i: [] for i in ids}
    if not ids:
        return cited
    args = []
    for i in sorted(ids):
        args += ["-e", i]
    rc, out = git_quiet(REC, "grep", "-I", "-F", "-o", *args, "HEAD", "--")
    if rc == 0:
        for line in out.splitlines():
            rest, found = line.rsplit(":", 1)
            path = rest[len("HEAD:"):]
            if found in cited and path not in cited[found]:
                cited[found].append(path)
    return cited


def citation_logs(mains):
    yield "records", REC, "HEAD"
    for name, (ref, repo) in mains.items():
        yield name, repo, ref


def add_log_citations(cited, mains):
    if not cited:
        return
    for name, repo, ref in citation_logs(mains):
        rc, out = git_quiet(repo, "log", "--format=%h%x00%B%x01", ref)
        if rc:
            continue
        for entry in out.split("\x01"):
            sha, _, body = entry.strip("\n").partition("\x00")
            for i in cited:
                if i in body:
                    cited[i].append(f"{name} {sha}")


def citations(ids, mains):
    cited = file_citations(ids)
    add_log_citations(cited, mains)
    return cited


def scan(roots, named):
    """The run records to consider: every directory under the roots, and the
    named paths."""
    runs = []
    for root in roots:
        if root.is_dir():
            runs += sorted(p for p in root.iterdir() if p.is_dir() and not p.is_symlink())
    for p in named:
        if p not in runs:
            runs.append(p)
    return runs


WHOLE = "run records, named paths, and scratchpad"
DECLARED = "declared build directories"
INFERRED = "inferred build directories"


@dataclass
class Target:
    group: str
    path: Path
    description: str = ""
    size: int = 0
    largest: list = field(default_factory=list)

    def count(self, path, info, seen):
        inode = (info.st_dev, info.st_ino)
        if inode in seen:
            return
        seen.add(inode)
        self.size += info.st_blocks * 512
        if self.group == INFERRED and stat.S_ISREG(info.st_mode):
            self.largest.append((info.st_size, os.path.relpath(path, self.path)))
            self.largest.sort(key=lambda item: (-item[0], item[1]))
            del self.largest[3:]


def measure_tree(root, seen, declared=None):
    """Measure an eligible tree once. For a cited run, discover targets in
    that same pass. Count hard links once per run and once across targets."""
    whole = declared is None
    declarations = {str(root / rel): Target(DECLARED, root / rel, text)
                    for rel, text in (declared or {}).items()}
    ancestors = {str(root / parent) for rel in (declared or {}) for parent in rel.parents}
    found = []
    initial = Target(WHOLE, root) if whole else None
    try:
        # Only an explicitly named, cited run can be a symlink at the root.
        info = root.lstat() if whole else root.stat()
    except OSError:
        return None, []
    stack = [(str(root), info, initial)]
    run_seen = set()
    total = 0
    while stack:
        path, info, target = stack.pop()
        inode = (info.st_dev, info.st_ino)
        if inode not in run_seen:
            total += info.st_blocks * 512
            run_seen.add(inode)
        children = []
        if stat.S_ISDIR(info.st_mode):
            # A queued child might have been replaced by a directory symlink.
            if path != str(root) and os.path.islink(path):
                continue
            try:
                with os.scandir(path) as entries:
                    for entry in entries:
                        try:
                            children.append((entry.path, entry.stat(follow_symlinks=False)))
                        except OSError:
                            continue
            except OSError:
                pass
            if target is None:
                target = declarations.get(path)
                if target is None and path != str(root) and path not in ancestors:
                    reasons = []
                    name = os.path.basename(path)
                    if name == "build" or name.startswith("build-"):
                        reasons.append("name")
                    marker = os.path.join(path, "CMakeCache.txt")
                    if any(child == marker and not os.path.isdir(child) for child, _ in children):
                        reasons.append("CMakeCache.txt")
                    if reasons:
                        target = Target(INFERRED, Path(path), ", ".join(reasons))
                        found.append(target)
            stack.extend((child, st, target) for child, st in reversed(sorted(children)))
        if target is not None:
            target.count(path, info, seen)
    targets = [initial] if whole else list(declarations.values()) + sorted(found, key=lambda t: t.path)
    return total, targets


class Run(NamedTuple):
    path: Path
    owner: str
    head: str
    state: str
    citations: list
    goes: str
    targets: list
    invalid: list
    size: Optional[int]


def invalid_note(invalid):
    if not invalid:
        return ""
    count = len(invalid)
    return f"{count} invalid declaration" + ("s" if count != 1 else "")


def classify(run, header, state, cites, named, mine, seen):
    """Only descend into an owned candidate or a path explicitly named."""
    if state == "open":
        return "nothing (head open)", [], [], None
    if state == "none":
        if cites:
            return "nothing (cited, no head)", [], [], None
        if not named:
            return "nothing (no head, not cited)", [], [], None
    if not cites:
        size, targets = measure_tree(run, seen) if mine else (None, [Target(WHOLE, run)])
        return "all", targets, [], size

    declared, invalid = declared_build_dirs(run, header)
    if mine:
        size, targets = measure_tree(run, seen, declared)
    else:
        size = None
        targets = [Target(DECLARED, run / rel, text) for rel, text in declared.items()]
    inferred = [target for target in targets if target.group == INFERRED]
    counts = [f"{len(paths)} {kind}" for kind, paths in
              (("declared", declared), ("inferred", inferred)) if paths]
    note = invalid_note(invalid)
    if counts:
        goes = "build: " + ", ".join(counts) + (f"; {note}" if note else "")
    else:
        goes = f"nothing ({note or 'cited, no build directory'})"
    return goes, targets, invalid, size


def inventory(headers, heads, caller, named=(), request=None):
    """Classify each header and measure the caller's candidates."""
    seen = set()
    cited = citations({r.name for r, h in headers.items() if h is not None}, heads.mains)
    for r, h in headers.items():
        if h is None:
            if r not in named:
                continue
            label, state, by, cites = "not a run record", "-", "-", []
        else:
            label, state, number = heads.find(h)
            if request is not None and number != request:
                continue
            by = h.get("by") or "-"
            cites = cited.get(r.name, [])
        mine = r in named or by == caller
        goes, targets, invalid, size = classify(r, h, state, cites, r in named, mine, seen)
        if not mine and state == "concluded":
            if goes.startswith("nothing"):
                goes = f"nothing (not yours; {invalid_note(invalid) or 'not inspected'})"
            else:
                goes = f"nothing (not yours; would go: {goes})"
        yield Run(r, by, label, state, cites, goes, targets, invalid, size)


def plan(a):
    """Rows and commands; nothing is executed."""
    caller = a.as_ or bound_holder()
    # Resolve the parent only: a named symbolic link is removed, not its target.
    named = [Path(os.path.realpath(os.path.dirname(os.path.abspath(p))),
                  os.path.basename(os.path.abspath(p))) for p in a.paths]
    for p in named:
        if not os.path.lexists(p):
            sys.exit(f"test-run: {p} does not exist")
    heads = Heads()
    runs = scan([] if named and a.request is None else [a.root.resolve()], named)
    headers = {r: run_header(r) for r in runs}
    rows, apart = [], []
    declared_rows, inferred_rows, invalid_rows = [], [], []
    commands = {group: [] for group in (DECLARED, INFERRED, WHOLE)}
    for run in inventory(headers, heads, caller, named, a.request):
        r, by, label, state, cites, goes, targets, invalid, size = run
        freed = 0
        mine = r in named or by == caller
        for target in targets if mine else ():
            if target.group == INFERRED:
                inferred_rows.append((r.name, by, str(target.path.relative_to(r)), target.description,
                                      largest_text(target.largest), target.size))
            elif target.group == DECLARED:
                declared_rows.append((r.name, by, target.description, target.size))
            commands[target.group].append((removal(target.path), target.size))
            freed += target.size
        invalid_rows.extend((r.name, by, text, problem) for text, problem in invalid)
        cited_by = ", ".join(cites[:2]) + (f" +{len(cites) - 2}" if len(cites) > 2 else "")
        row = (r.name, by, human(size) if size is not None else "-", label, state,
               cited_by or ("-" if headers[r] is None else "none"), goes, freed)
        (apart if state == "none" and not cites and r not in named else rows).append(row)
    return (caller, heads.notes, rows, apart, declared_rows, inferred_rows,
            invalid_rows, commands)


def table(rows, header, human_last=False):
    body = []
    for row in rows:
        values = [str(c) for c in row]
        if human_last:
            values[-1] = human(row[-1]) if row[-1] else "-"
        body.append(values)
    lines = [header] + body
    widths = [max(len(x[i]) for x in lines) for i in range(len(header))]
    for x in lines:
        print("  ".join(c.ljust(w) for c, w in zip(x, widths)).rstrip())


def cmd_gc(a):
    if a.request is not None:
        m = re.fullmatch(r"(?:pr-?)?0*(\d{1,6})", a.request.strip(), re.IGNORECASE)
        if not m:
            sys.exit(f"test-run: invalid request number: {a.request!r}")
        a.request = m.group(1).zfill(6)
    (caller, notes, rows, apart, declared_rows, inferred_rows,
     invalid_rows, commands) = plan(a)
    print(f"caller: {caller or 'unknown (no bound holder; --as NAME)'}")
    for n in notes:
        print(f"note: {n}")
    header = ("run", "by", "size", "head", "state", "cited by", "goes", "frees")
    if rows:
        print()
        table(rows, header, human_last=True)
    if apart:
        print("\nno head, not cited (information only; removed only when named):")
        table(apart, header, human_last=True)
    if not rows and not apart:
        print("no run records")
    if declared_rows:
        print("\ndeclared build directories:")
        table(declared_rows, ("run", "by", "path", "size"), human_last=True)
    if inferred_rows:
        print("\ninferred build directories:")
        table(inferred_rows,
              ("run", "by", "inferred path", "reason", "largest files", "size"),
              human_last=True)
    if invalid_rows:
        print("\ninvalid build declarations:")
        table(invalid_rows, ("run", "by", "entry", "reason"))
    if a.scratch:
        scratch = Path(os.path.abspath(a.scratch))
        entries = sorted(scratch.iterdir()) if scratch.is_dir() else []
        print(f"\nscratchpad {scratch}:")
        if not entries:
            print("  empty or not found")
        for p in entries:
            size, _ = measure_tree(p, set())
            size = size or 0
            print(f"  {human(size):>7}  {p.name}{'/' if p.is_dir() and not p.is_symlink() else ''}")
            commands["run records, named paths, and scratchpad"].append(
                (removal(p), size))
    print_commands(commands)


def print_commands(commands):
    entries = [(name, items) for name, items in commands.items() if items]
    total = sum(size for _, items in entries for _, size in items)
    count = sum(len(items) for _, items in entries)
    print(f"\ncommands ({count}, frees {human(total)}):" if entries
          else "\ncommands: none")
    for name, items in entries:
        group_total = sum(size for _, size in items)
        print(f"{name} ({len(items)}, frees {human(group_total)}):")
        for command, _ in items:
            print(f"  {command}")


def read_header_index(path):
    """A checksum covers both the stat keys and the cached fields."""
    try:
        digest, payload = path.read_bytes().split(b"\n", 1)
        if hashlib.sha256(payload).hexdigest().encode() == digest:
            entries = json.loads(payload)
            if isinstance(entries, dict):
                return entries
    except (OSError, ValueError, RecursionError):
        pass
    return None


def write_header_index(path, entries):
    payload = json.dumps(entries, separators=(",", ":")).encode()
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + ".",
                                         delete=False) as stream:
            temp = Path(stream.name)
            stream.write(hashlib.sha256(payload).hexdigest().encode() + b"\n" + payload)
        temp.replace(path)
        temp = None
    except OSError:
        pass                        # a read-only run collection still works
    finally:
        if temp is not None:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass


def owned_headers(owner=None, *, indexed=False):
    """Only status consults the index. Detailed inventory always reads the source."""
    headers = {}
    root = WS / "test-runs"
    if not root.is_dir():
        return headers
    index = root / ".partitur-run-headers-v1"
    old = read_header_index(index) if indexed else None
    current = {}
    with os.scandir(root) as entries:
        paths = sorted(Path(entry.path) for entry in entries if entry.is_dir(follow_symlinks=False))
    for path in paths:
        if indexed:
            try:
                info = (path / "run.md").stat()
            except OSError as error:
                if error.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP, errno.EBADF):
                    continue
                raise
            if not stat.S_ISREG(info.st_mode):
                continue
            key = [info.st_mtime_ns, info.st_ctime_ns, info.st_size, info.st_ino]
            cached = old.get(path.name) if old else None
            if cached and cached[0] == key:
                header = cached[1]
            else:
                header = run_header(path)
            current[path.name] = [key, header]
        else:
            header = run_header(path)
        by = (header or {}).get("by")
        if by and by not in ("unknown", "-") and (owner is None or owner == by):
            headers[path] = header
    if indexed and current != old:
        write_header_index(index, current)
    return headers


def owned_inventory(owner):
    headers = owned_headers(owner)
    if headers:
        yield from inventory(headers, Heads(), owner)


RUN_ID = re.compile(r"[0-9]{8}T[0-9]{6}Z-[0-9a-f]{7}")


def cleanup_by_holder(ptt=None):
    """Batch the citations of generated run IDs, sharing records reads with status.
    Named and older IDs use the same exact search as the detailed inventory."""
    matches = re.compile(f"(?=({RUN_ID.pattern}))")
    heads = Heads(ptt)
    refs = list(citation_logs(heads.mains))
    with ThreadPoolExecutor(max_workers=min(8, len(refs) + 2)) as readers:
        # A literal prefilter returns complete matching lines, including two
        # IDs that share digits between a hash suffix and the next timestamp.
        files = readers.submit(git_quiet, REC, "grep", "--threads=4", "-I", "-h",
                               "-F", "-e", "Z-", "HEAD", "--", errors="replace")
        logs = [readers.submit(git_quiet, repo, "log", "--no-notes", "--no-decorate",
                               "--format=%B", ref, errors="replace") for _, repo, ref in refs]
        headers = readers.submit(owned_headers, indexed=True)
        heads.load_requests()
        runs = headers.result()
        cited = set()
        for query in [files, *logs]:
            rc, text = query.result()
            if rc == 0:
                cited.update(matches.findall(text))
    other = {p.name for p in runs if not RUN_ID.fullmatch(p.name)}
    if other:
        cited.update(i for i, places in citations(other, heads.mains).items() if places)
    counts = {}
    for path, header in runs.items():
        # Test the cheap metadata rule before resolving the head; most cited
        # records have no remaining declared build directory.
        _, targets, _, _ = classify(path, header, "concluded", path.name in cited,
                                    named=False, mine=False, seen=None)
        if targets and heads.find(header)[1] == "concluded":
            owner = header["by"]
            counts[owner] = counts.get(owner, 0) + 1
    return counts


def report_done_cleanup(owner):
    """Print this holder's open heads and reviewable commands after done."""
    commands = {group: [] for group in (DECLARED, INFERRED, WHOLE)}
    for run in owned_inventory(owner):
        if run.state == "open":
            print(f"{run.path.name}: kept (head open: {run.head})")
        if run.targets:
            print(f"{run.path.name}: {run.goes}")
            for target in run.targets:
                commands[target.group].append((removal(target.path), target.size))
    if any(commands.values()):
        print_commands(commands)
        print("Report these candidates to the user and ask before removing them.")


def main():
    ap = argparse.ArgumentParser(prog="test-run", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("new")
    p.add_argument("repo", type=Path)
    p.add_argument("--root", type=Path, default=WS / "test-runs")
    p = sub.add_parser("gc")
    p.add_argument("paths", nargs="*", help="run records or other paths the user named")
    p.add_argument("--root", type=Path, default=WS / "test-runs")
    p.add_argument("--as", dest="as_", metavar="NAME",
                   help="the caller's holder name (default: the holder bound to this session)")
    p.add_argument("--request", metavar="N", help="only runs whose head is request N")
    p.add_argument("--scratch", metavar="DIR", help="the session's scratchpad")
    a = ap.parse_args()
    cmd_new(a) if a.cmd == "new" else cmd_gc(a)


if __name__ == "__main__":
    main()
