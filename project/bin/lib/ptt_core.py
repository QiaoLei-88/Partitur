# Records, shared state, and helpers used by multiple command groups.

import fcntl
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path
from threading import Lock


REC = LIB.parent.parent
TASKS = REC / "tasks"
ROLES = REC / "roles"
PLACES = ("open", "done", "cancelled")
TASK_DIR = re.compile(r"^T(\d{4}(?:\.\d+)*)-([a-z0-9][a-z0-9-]*)$")
ROOT = "0000"                      # the root design task, T0000-design
EVENT = re.compile(r"^(\d{4})-([a-z-]+)\.md$")
STALE_DAYS = float(os.environ.get("PTT_STALE_DAYS", "7"))


def die(msg):
    sys.exit(f"ptt: {msg}")


def sibling(name):
    """The globals of the tool `name` (pr, test-run) beside this one, run afresh."""
    sys.dont_write_bytecode = True    # no __pycache__ among the records' files
    if str(LIB) not in sys.path:
        sys.path.insert(0, str(LIB))
    import partitur_loader
    return vars(partitur_loader.load(name, str(LIB)))


# Shared reads live for one command, or until its next records commit.
_record_caches = []


def record_cache(fn):
    cached = lru_cache(maxsize=None)(fn)
    _record_caches.append(cached.cache_clear)
    return cached


def clear_record_caches():
    for clear in _record_caches:
        clear()


# lru_cache permits concurrent misses for the same key. Status reads request
# messages from two threads. Serialize a miss for the same file while letting
# unrelated file reads overlap.
_read_locks = tuple(Lock() for _ in range(64))


@record_cache
def _read_record(path):
    return path.read_text()


def record_text(path):
    with _read_locks[hash(path) % len(_read_locks)]:
        return _read_record(path)


@record_cache
def front_matter(path):
    return parse_front_matter(record_text(path))


def parse_front_matter(text):
    lines = text.splitlines()
    fields, body = {}, ""
    if lines and lines[0] == "---":
        for i, line in enumerate(lines[1:], 1):
            if line == "---":
                body = "\n".join(lines[i + 1:]).strip()
                break
            key, sep, value = line.partition(":")
            if sep:
                fields[key.strip()] = value.strip()
    return fields, body


# --- records: lock, events, commits -----------------------------------------

@lru_cache(maxsize=None)
def git_dir():
    r = subprocess.run(["git", "-C", str(REC), "rev-parse", "--absolute-git-dir",
                        "--git-common-dir"],
                       capture_output=True, text=True)
    if r.returncode:
        die(f"{REC} is not a Git repository")
    own, common = r.stdout.splitlines()
    directory = (REC / common).resolve()
    need(Path(own).resolve() == directory, "ptt runs only in the primary checkout of the "
         "records repository, not in a linked worktree: all sessions must share one state")
    return directory


# The lock is a directory, `ptt.lock.d` in the records repository's Git
# directory: creating a directory is atomic wherever that directory lives, so
# sessions on several machines sharing the records repository exclude each
# other too. It names its owner (machine, process, process start), and a
# lock is removed only when its owner is known to be dead, never for its age:
# on this machine by checking the process, on another one only by `ptt unlock`
# run there, or by the user's `ptt unlock --force`. Older ptt versions took
# flock on `ptt.lock`; it is still taken, so that they are excluded during an
# update.

def machine_id():
    import socket
    for f in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        try:
            return Path(f).read_text().strip()
        except OSError:
            pass
    return socket.gethostname()


def process_start(pid):
    """An identity of process `pid`'s start, so that a reused process number
    is not mistaken for the owner; None if it cannot be read."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        return boot + ":" + stat.rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        pass
    try:
        r = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True,
                           text=True)
    except OSError:
        return None
    return " ".join(r.stdout.split()) or None


def lock_owner(path):
    """The owner fields of the lock directory `path`, or None if it names no
    complete owner: it was removed meanwhile, or it is broken (its owner file
    is written before the directory appears, so it is never seen half made)."""
    try:
        owner = dict(line.split("=", 1) for line in (path / "owner").read_text().splitlines()
                     if "=" in line)
    except OSError:
        return None
    return owner if owner.get("machine") and owner.get("pid", "").isdigit() else None


def owner_alive(owner):
    """True or False for an owner on this machine, None for another machine."""
    if owner.get("machine") != machine_id():
        return None
    pid = int(owner.get("pid", "0"))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    start = process_start(pid)
    return not (start and owner.get("start") and start != owner["start"])


def describe(owner):
    since = float(owner.get("since", "0"))
    return (f"{owner.get('host', '?')} process {owner.get('pid', '?')}, holding it for "
            f"{time.time() - since:.0f} s")


def take_dir(path):
    """Create the directory `path` with this process as its owner, atomically:
    an owner file is written into a private directory renamed into place."""
    import shutil
    import socket
    tmp = path.with_name(f"{path.name}.{socket.gethostname()}.{os.getpid()}.tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    pid = os.getpid()
    (tmp / "owner").write_text(f"host={socket.gethostname()}\nmachine={machine_id()}\n"
                               f"pid={pid}\nstart={process_start(pid) or ''}\n"
                               f"since={time.time()}\n")
    try:
        os.rename(tmp, path)
        return True
    except OSError:
        shutil.rmtree(tmp, ignore_errors=True)
        return False


def release_dir(path):
    import shutil
    owner = lock_owner(path)
    if owner and owner.get("machine") == machine_id() and owner.get("pid") == str(os.getpid()):
        shutil.rmtree(path, ignore_errors=True)


def break_stale(path, owner):
    """Remove the lock `path` of `owner`, known dead, unless another process
    did so meanwhile; breakers exclude each other with a lock of their own."""
    import shutil
    breaker = path.with_name(path.name + ".break")
    if not take_dir(breaker):
        dead = lock_owner(breaker)
        if dead and owner_alive(dead) is False:
            shutil.rmtree(breaker, ignore_errors=True)
        return
    try:
        if lock_owner(path) == owner:
            shutil.rmtree(path, ignore_errors=True)
            print(f"ptt: removed a stale lock of {owner.get('host')} process "
                  f"{owner.get('pid')}, which is gone", file=sys.stderr)
    finally:
        release_dir(breaker)


def acquire(gitdir, wait=None):
    """Take the records lock in `gitdir`; die after `wait` seconds."""
    path = Path(gitdir) / "ptt.lock.d"
    wait = float(os.environ.get("PTT_LOCK_WAIT", "60")) if wait is None else wait
    deadline = time.time() + wait
    while not take_dir(path):
        owner = lock_owner(path)
        if owner and owner_alive(owner) is False:
            break_stale(path, owner)
            continue
        if time.time() > deadline:
            if owner and owner_alive(owner) is None:
                die(f"the records are locked by {describe(owner)}, another machine. If that "
                    f"command is gone, run `ptt unlock` on {owner.get('host')}; only if that "
                    "machine no longer exists, `ptt unlock --force` here")
            die(f"the records are locked by {describe(owner)}, still running; try again"
                if owner else "the records are locked, but the lock names no owner: it is "
                "broken, unless it was just removed (try again; if it stays, `ptt unlock "
                "--force`)")
        time.sleep(0.1)
    return path


@contextmanager
def lock():
    """Serialize all changes of every session sharing the records."""
    path = acquire(git_dir())
    try:
        with open(git_dir() / "ptt.lock", "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield
    finally:
        release_dir(path)


def git(*args, check=True, raise_=False, input=None):
    wait = float(os.environ.get("PTT_LOCK_WAIT", "60"))
    for _ in range(max(1, int(wait * 4))):
        r = subprocess.run(["git", "-C", str(REC), *args], capture_output=True, text=True, input=input)
        if "index.lock" not in r.stderr:
            break
        time.sleep(0.25)          # a git command outside ptt is busy
    if r.returncode and raise_:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
    if check and r.returncode:
        die(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r


ACTOR = None                       # the holder this command writes as, when known
HOOK = {}                          # the prompt hook event's format and whether to skip it
# A command can commit, announce nudges, and only then remove a marker.
# Publish once, after its last change, including on an error exit.
STATUS_CHANGED = False


def status_token_path():
    return git_dir() / "ptt-status-token"


def replace_text(path, text):
    """Readers on either machine see one complete value, even with concurrent writers."""
    tmp = path.with_name(f".ptt-{os.urandom(16).hex()}.tmp")
    stream = tmp.open("x")
    try:
        with stream:
            stream.write(text)
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def write_status_marker(path, text):
    global STATUS_CHANGED
    try:
        if path.read_bytes() == text.encode():
            return
    except FileNotFoundError:
        pass
    replace_text(path, text)
    STATUS_CHANGED = True


def remove_handover(path):
    global STATUS_CHANGED
    try:
        path.unlink()
    except FileNotFoundError:
        return
    STATUS_CHANGED = True


def write_holder_or_task_marker(group, name, value):
    directory = git_dir() / group
    directory.mkdir(exist_ok=True)
    write_status_marker(directory / name, str(value) + "\n")


def record_activity(message, changes, stamp):
    # Read attribution the same way as the legacy search, including at take,
    # where the new holder is named in the subject before it is bound.
    holder = r"(?:designer-g\d+|integrator-\d+|(?:worker|track|design)-T\d+(?:\.\d+)*(?:-\d+)?)"
    for name in set(re.findall(r"by (" + holder + r")(?![A-Za-z0-9.-])", message)):
        remove_handover(handover_dir() / name)
        write_holder_or_task_marker("ptt-holder-write", name, stamp)
    directories = set()
    for change in changes:
        for path in change.split("\t")[1:]:
            # Quoted Git paths still begin with the literal ASCII task prefix.
            parts = path.lstrip('"').split("/", 3)
            if len(parts) == 4 and parts[:2] == ["tasks", "open"] and TASK_DIR.fullmatch(parts[2]):
                directories.add(parts[2])
    for name in directories:
        if (TASKS / "open" / name).is_dir():
            write_holder_or_task_marker("ptt-task-write", name, stamp)
        else:
            (git_dir() / "ptt-task-write" / name).unlink(missing_ok=True)


def lookup_key(value):
    import hashlib
    return hashlib.sha256(value.encode()).hexdigest()


def save_session_fields(event):
    import json
    for field, id_field in (("session_name", "session_id"), ("ended_session_name", "ended_session_id")):
        if not event.get(field):
            continue
        key = lookup_key(event[field])
        path = git_dir() / "ptt-session-names" / key
        owners = json.loads(path.read_text()) if path.is_file() else []
        owner = event.get(id_field)
        if owner not in owners:
            owners.append(owner)
            write_holder_or_task_marker("ptt-session-names", key, json.dumps(owners))
    if event.get("session_tool") and event.get("session_id"):
        write_holder_or_task_marker("ptt-session-tools", lookup_key(event["session_id"]), event["session_tool"])


def index_recorded_sessions(changes):
    for line in changes:
        status, *paths = line.split("\t")
        if status not in ("A", "M"):
            continue
        path = Path(paths[-1])
        match = EVENT.fullmatch(path.name)
        parts = path.parts
        if not match or match[2] not in ("take", "resume", "leave", "close", "cancel"):
            continue
        if ((len(parts) == 4 and parts[0] == "tasks" and TASK_DIR.fullmatch(parts[2]))
                or (len(parts) == 3 and parts[:2] == ("roles", "integrator"))):
            save_session_fields(front_matter(REC / path)[0])


def cleanup_receipts(changes):
    pending = git_dir() / "ptt-pending-cleanup"
    for line in changes:
        status, *paths = line.split("\t")
        if status == "D":
            continue
        parts = paths[-1].split("/")
        if len(parts) != 4 or parts[0] != "pr" or parts[1] not in ("closed", "merged"):
            continue
        _, state, directory, filename = parts
        if not pr_tool()["REQUEST"].fullmatch(directory):
            continue
        receipt = pending / directory[:6]
        if filename == "0001-request.md" and (status == "A" or status.startswith("R")):
            pending.mkdir(exist_ok=True)
            write_status_marker(receipt, state + "/" + directory + "\n")
        elif re.fullmatch(r"\d{4}-cleanup\.md", filename):
            if front_matter(REC / paths[-1])[0].get("complete") == "yes":
                receipt.unlink(missing_ok=True)


def committed_changes():
    """Read the commit identity and its changed records in one Git snapshot."""
    from codecs import escape_decode
    lines = git("diff-tree", "--root", "--always", "--abbrev", "--format=%H %h %ct %P",
                "--raw", "-r", "-M", "HEAD").stdout.splitlines()
    full, short, stamp, *parents = lines[0].split()
    changes, before, after = [], {}, {}
    for line in lines[1:]:
        if not line:
            continue
        metadata, paths = line.split("\t", 1)
        _, _, old, new, status = metadata.split()
        changes.append(status + "\t" + paths)
        names = paths.split("\t")
        # Keep Git's original quoting for the printed change list. Notifications
        # use filesystem paths, as with a NUL-delimited inbox diff.
        names = [os.fsdecode(escape_decode(os.fsencode(name[1:-1]))[0])
                 if name.startswith('"') else name for name in names]
        first, last = tree_key(names[0]), tree_key(names[-1])
        if first and status != "A":
            before[first[0]] = (first[1], old)
        if last and status != "D":
            after[last[0]] = (last[1], new)
    return full, short, stamp, parents[0] if parents else None, changes, (before, after)


def record(message, add=(), remove=(), created=(), undo=None, prepare=None, activity=True, inbox_for=None, ending=None):
    """Commit exactly `add` and `remove` (paths in the working tree, files or
    directories) as one commit, leaving everything else staged alone. The
    caller holds the lock. If staging or committing fails, `undo` runs, or
    the paths in `created` are removed, the touched paths are unstaged, and
    nothing is recorded. The message names the writer, `(by NAME)`, unless
    it does.
    The commit's changed files are reported with its id, so that callers
    cite records as written, never inferred."""
    global STATUS_CHANGED
    import shutil
    if ACTOR and ACTOR != "user" and not re.search(rf"by {re.escape(ACTOR)}\b(?![.-])", message):
        message += f" (by {ACTOR})"
    rel = [str(p.relative_to(REC)) for p in (*add, *remove)]
    staged = []                   # deleted with `git rm` already: the commit takes them as they are
    for path in rel:
        if (REC / path).exists() or git("ls-files", "--", path).stdout.strip():
            continue
        if not git("ls-tree", "HEAD", "--", path, check=False).stdout.strip():
            gone = git("log", "-1", "--format=%h", "--diff-filter=D", "--", path,
                       check=False).stdout.strip()
            die(f"{path} is not in the records" + (f": already deleted (records {gone})"
                                                   if gone else ""))
        staged.append(path)
    try:
        if prepare:
            prepare()
        if len(staged) < len(rel):
            git("add", "-A", "--", *[x for x in rel if x not in staged], check=False, raise_=True)
        if git("diff", "--cached", "--quiet", "--", *rel, check=False).returncode == 0:
            return False
        git("commit", "-q", "-m", message, "--", *rel, check=False, raise_=True)
    except BaseException as err:
        git("reset", "-q", "--", *rel, check=False)
        if undo:
            undo()
        for p in created:
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            else:
                p.unlink(missing_ok=True)
        if isinstance(err, RuntimeError):
            die(f"commit failed, nothing recorded: {err}")
        raise
    STATUS_CHANGED = True
    clear_record_caches()
    full, commit, stamp, parent, changes, diff = committed_changes()
    if ending:
        record_ending(ending, full)
    if inbox_for:
        write_holder_or_task_marker("ptt-inbox-base", inbox_for, full)
    for change in changes:
        status, *paths = change.split("\t")
        parts = Path(paths[-1]).parts
        if (status != "D" and len(parts) == 4 and parts[0] == "tasks"
                and parts[1] in ("done", "cancelled") and parts[3] == "charter.md"
                and TASK_DIR.fullmatch(parts[2])):
            index_archived_task(REC.joinpath(*parts[:3]))
    index_recorded_sessions(changes)
    cleanup_receipts(changes)
    if activity:
        record_activity(message, changes, stamp)
    listed = [line.replace("\t", " ", 1).replace("\t", " -> ") for line in changes[:10]]
    if len(changes) > 10:
        listed.append(f"... ({len(changes)} files total)")
    print(f"recorded {commit}: {', '.join(listed)}", file=sys.stderr)
    announce_nudges(commit, parent, changes, diff)
    return True


def nudges_on():
    f = git_dir() / "ptt-nudges"
    return not f.exists() or f.read_text().strip() != "off"


def nudge_targets(parent, changes, diff):
    """(holder, session name, session ID) of each holder other than the writer
    to whom records `commit` gave news: an item its inbox shows as new, a
    subordinate's status.md update aside, or the end of its hold by someone
    else. The session name is None if none was recorded."""
    if not parent:
        return []
    out = []
    for name, d, sessions in holdings():
        if name == ACTOR:
            continue
        items = set()
        news(name, held_by(name), parent, items=items, diff=diff)
        if any(area != "tasks" or filename != "status.md" for area, _, filename in items):
            out.append((name, session_name_of(d), sessions[-1]))
    # Only newly added leave or close events can notify a former holder.
    for change in changes:
        status, *paths = change.split("\t")
        path = REC / paths[-1]
        if status != "A" or not re.fullmatch(r"\d{4}-(?:leave|close)\.md", path.name):
            continue
        directory = path.parent
        if directory == ROLES / "integrator":
            what = "the integrator role"
        elif directory.parent.parent == TASKS and TASK_DIR.fullmatch(directory.name):
            what = directory.name.split("-", 1)[0]
        else:
            continue
        for e in ended_holds(directories=[(what, directory)]):
            if e["path"] == path and e["name"] != ACTOR:
                out.append((e["name"], e["session_name"], e["sessions"][-1]))
    return list(dict.fromkeys(out))


TOOL_LABELS = {"claude": "Claude Code", "codex": "Codex", "agy": "Antigravity",
               "unknown": "unknown tool"}
INBOX_COMMANDS = {"claude": "/ptt-inbox", "codex": "$ptt-inbox", "agy": "/ptt-inbox"}
TOOL_CHOICES = ("claude", "codex", "agy", "any")


@record_cache
def marker_directory(group):
    directory = git_dir() / group
    return directory if directory.is_dir() else None


@record_cache
def saved_tool(sid):
    directory = marker_directory("ptt-session-tools")
    if directory is None:
        return None
    try:
        return (directory / lookup_key(sid)).read_text().strip()
    except FileNotFoundError:
        return None


def session_tool(sid, known=None):
    """A recorded session's tool: as its take or resume event recorded it;
    for events without `session_tool` (written before it), inferred from the
    UUID version; unfamiliar IDs stay unknown."""
    if not sid:
        return "unknown"
    tool = known or saved_tool(sid)
    if tool:
        return tool
    # shortcut for older records: UUID versions identified the tools of that time.
    if UUID.fullmatch(sid.lower()):
        return {"4": "claude", "7": "codex"}.get(sid[14], "unknown")
    return "unknown"


def queue_codex(sid, text):
    """Queue one local Codex notice; return acceptance, never delivery."""
    command = os.environ.get("PTT_CODEX_COMMAND", "codex")
    try:
        # Recording holds the records lock; bound how long a queue command can delay it.
        timeout = float(os.environ.get("PTT_CODEX_QUEUE_TIMEOUT", "10"))
        if not 0 < timeout < float("inf"):
            raise ValueError("PTT_CODEX_QUEUE_TIMEOUT must be a finite positive number of seconds")
        result = subprocess.run([command, "queue", "--thread", sid, "--message", text],
                                stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                errors="replace", timeout=timeout)
    except (OSError, ValueError, OverflowError, subprocess.SubprocessError) as err:
        note(f"Codex queue to {sid} not confirmed: {err}; record kept")
        return False
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        note(f"Codex queue to {sid} not confirmed (exit {result.returncode}): {detail}; record kept")
        return False
    return True


def carry_line(name, session, tool):
    address = f"session {session}" if session else f"holder {name} (no session name)"
    command = INBOX_COMMANDS.get(tool, "/ptt-inbox (Claude Code or Antigravity) or "
                                       "$ptt-inbox (Codex)")
    return f"in {address} ({TOOL_LABELS.get(tool, tool)}) type {command}"


def announce_nudges(commit, parent, changes, diff):
    """Queue Codex notices or print automatic/manual inbox notices.
    A failure here never undoes the commit."""
    try:
        targets = nudge_targets(parent, changes, diff)
        sender = (calling_tool() or session_tool(session_id())) if nudges_on() else None
    except Exception as err:
        note(f"nudge targets not computed: {err}")
        return
    if not targets:
        return
    inbox = REC.relative_to(REC.parent) / "bin" / "ptt"
    nudged = False
    for name, session, sid in targets:
        tool = session_tool(sid)
        text = f"new in your inbox (records {commit}); run `{inbox} inbox {name}`"
        if sender == "claude" and session and tool == "claude":
            print(f"nudge: {session} ({TOOL_LABELS[tool]}): {text}", file=sys.stderr)
            nudged = True
            continue
        if sender == "codex" and tool == "codex" and queue_codex(sid, text):
            print(f"queued: {session or name} (Codex): accepted into queue; delivery unconfirmed",
                  file=sys.stderr)
            continue
        print("carry: " + carry_line(name, session, tool), file=sys.stderr)
    if nudged:
        print("nudges: in Claude Code, collect this turn's nudge lines. Send one nudge per target "
              "per turn, using its latest records commit. For each target listed by ListAgents, "
              "subscribe once with SendMessage notify_when_idle (no message); on its idle notice, "
              "if `ptt nudges` still says on, send only its latest text after `): `. On sending, "
              "give the user one line: nudged <session> (records <commit>). No report or new topic. "
              "For each session absent from ListAgents, tell the user: "
              "in session <name> (Claude Code) type /ptt-inbox.",
              file=sys.stderr)


@record_cache
def event_paths(d):
    if not d.is_dir():
        return []
    return sorted(p for p in d.iterdir() if EVENT.fullmatch(p.name))


@record_cache
def events(d, current_hold=False):
    paths = event_paths(d)
    if current_hold:
        start = next((i for i in reversed(range(len(paths))) if paths[i].name.endswith("-take.md")), 0)
        paths = paths[start:]
    out = []
    for path in paths:
        match = EVENT.fullmatch(path.name)
        fm, body = front_matter(path)
        out.append(dict(fm, n=int(match[1]), kind=match[2], body=body, path=path))
    return out


def clean(value):
    value = str(value)
    if "\n" in value or "\r" in value:
        die("field values may not contain line breaks")
    return value


def record_time():
    """UTC record time, including a caller's explicit Git committer date."""
    if os.environ.get("GIT_COMMITTER_DATE"):
        ident = git("var", "GIT_COMMITTER_IDENT").stdout
        stamp = int(ident.rsplit(None, 2)[1])
    else:
        stamp = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(stamp))


def write_event(d, kind, fields, body=""):
    """Create an event under the records lock. The caller commits its path."""
    paths = event_paths(d)
    n = int(paths[-1].name[:4]) + 1 if paths else 1
    path = d / f"{n:04d}-{kind}.md"
    fields = dict(fields, event=kind, date=record_time())
    if fields.get("ready_since") is True:
        fields["ready_since"] = fields["date"]
    text = "---\n" + "".join(f"{k}: {clean(v)}\n" for k, v in fields.items()) + "---\n"
    if body:
        text += "\n" + body.strip() + "\n"
    with open(path, "x") as f:
        f.write(text)
    return path


def add_event(d, kind, fields, body, message, also=(), *, activity=True):
    """Write the next event in d and commit it, with the new files in `also`;
    the caller holds the lock."""
    if d.parent == TASKS / "open" and kind in ("release", "leave", "amend"):
        task = task_info(d)
        if kind in ("release", "leave") or (task["state"] == "blocked" and "depends" in fields):
            depends = parse_ids(fields["depends"]) if "depends" in fields else task["depends"]
            if all(dependency_closed(dep) for dep in depends):
                fields = dict(fields, ready_since=True)
    new_dir = [] if d.exists() else [d]
    d.mkdir(parents=True, exist_ok=True)
    path = write_event(d, kind, fields, body)
    record(message, add=[path, *also], created=[path, *also, *new_dir], activity=activity,
           inbox_for=fields["by"] if kind == "take" else None,
           ending=path if kind == "leave" else None)
    return path


# --- roles ------------------------------------------------------------------

def role_info(role):
    directory = ROLES / role
    gen = sum(p.name.endswith("-take.md") for p in event_paths(directory))
    holder, sessions = None, []
    for e in events(directory, current_hold=True):
        if e["kind"] == "take":
            holder, sessions = e["by"], [e.get("session_id")]
        elif e["kind"] == "resume":
            sessions.append(e.get("session_id"))
        elif e["kind"] == "leave":
            holder, sessions = None, []
    return holder, gen, sessions


def role_state(role):
    return role_info(role)[:2]


def role_name(role, gen):
    return f"integrator-{gen}"


def tid(number):
    """A task's ID as people read it: T0007.2."""
    return "T" + number


# --- tasks ------------------------------------------------------------------

def key(number):
    return tuple(int(x) for x in number.split("."))


@record_cache
def all_tasks(places=PLACES):
    found = []
    for place in places:
        base = TASKS / place
        for d in base.iterdir() if base.is_dir() else []:
            m = TASK_DIR.match(d.name)
            if m and d.is_dir():
                found.append((place, m.group(1), d))
    return sorted(found, key=lambda t: key(t[1]))


def index_archived_task(directory):
    number = TASK_DIR.fullmatch(directory.name)[1]
    write_holder_or_task_marker("ptt-archived-tasks", number, directory.name)
    parent, _, leaf = number.rpartition(".")
    last = archive_number_file(parent)
    if int(leaf) > int(last.read_text() if last.is_file() else 0):
        write_holder_or_task_marker("ptt-archived-last", parent or ROOT, int(leaf))
    slug = directory.name.split("-", 1)[1]
    names = git_dir() / "ptt-archived-slugs" / slug
    names.mkdir(parents=True, exist_ok=True)
    write_status_marker(names / number, directory.name + "\n")


def archive_number_file(parent):
    return git_dir() / "ptt-archived-last" / (parent or ROOT)


@record_cache
def archived_task(number):
    if not re.fullmatch(r"\d+(?:\.\d+)*", number):
        return None
    try:
        dirname = (git_dir() / "ptt-archived-tasks" / number).read_text().strip()
    except FileNotFoundError:
        return None
    match = TASK_DIR.fullmatch(dirname)
    if match and match[1] == number:
        for place in ("done", "cancelled"):
            directory = TASKS / place / dirname
            if directory.is_dir():
                return place, number, directory
    return None


def dependency_closed(number):
    archived = archived_task(number)
    return archived is not None and archived[0] == "done"


def normalize(number):
    parts = number.split(".")
    return ".".join([parts[0].zfill(4)] + parts[1:])


def find_task(ref):
    """A task by ID (T0007.2, 0007.2, 7.2), full name (T0007.2-slug), or slug;
    `designer` names the root design task T0000."""
    tasks = all_tasks(("open",))
    if ref == "designer":
        ref = ROOT
    m = re.fullmatch(r"[Tt]?(\d+(?:\.\d+)*)(?:-([a-z0-9-]+))?", ref)
    if m:
        number, slug = normalize(m.group(1)), m.group(2)
        hits = [t for t in tasks if t[1] == number]
        if not hits:
            archived = archived_task(number)
            hits = [archived] if archived else []
        if hits and slug and hits[0][2].name != f"T{number}-{slug}":
            die(f"task {tid(number)} is {hits[0][2].name}, not {ref}")
    else:
        hits = [t for t in tasks if t[2].name.split("-", 1)[1] == ref]
        if not hits:
            # An explicit archived slug can name more than one finished task.
            if re.fullmatch(r"[a-z][a-z0-9-]*", ref):
                names = git_dir() / "ptt-archived-slugs" / ref
                if names.is_dir():
                    hits = sorted(filter(None, (archived_task(p.name) for p in names.iterdir())),
                                  key=lambda t: key(t[1]))
        if len(hits) > 1:
            unfinished = [t for t in hits if t[0] == "open"]
            if len(unfinished) == 1:
                hits = unfinished
            else:
                die(f"several tasks are named {ref}: " + ", ".join(tid(t[1]) for t in hits)
                    + "; use the ID")
    if not hits:
        die(f"task {ref} not found")
    return hits[0]


def parse_ids(text):
    """Task numbers from a list of IDs as written in a charter: T0007, T0007.1."""
    out = []
    for x in text.split(","):
        m = re.fullmatch(r"\s*[Tt]?(\d+(?:\.\d+)*)(?:-[a-z0-9-]+)?\s*", x)
        if m:
            out.append(normalize(m.group(1)))
        elif x.strip():
            out.append(x.strip())   # a slug; `ready` and `amend` refuse it unresolved
    return out


def adopted_numbers(event):
    return {n.strip().zfill(4) for n in event.get("amends", "").split(",")}


def request_count(value):
    try:
        count = int(value)
    except (TypeError, ValueError):
        return None
    return count if count >= 1 else None


def raw_info(task):
    place, number, d = task
    charter = front_matter(d / "charter.md")[0] if (d / "charter.md").exists() else {}
    info = dict(number=number, slug=d.name.split("-", 1)[1], dir=d, place=place,
                kind=charter.get("kind", "track"), tool=charter.get("tool", "any"),
                depends=parse_ids(charter.get("depends", "")),
                state="ready" if number == ROOT else "draft", holder=None, last_holder=None,
                takes=0, sessions=[], requests_planned=request_count(charter.get("requests")),
                requests_merged=0,
                leave_request=None, done=None, amended=[], ready_changes={}, close_event=None)
    for e in events(d):
        k = e["kind"]
        if k == "release":
            info["state"] = "ready"
        elif k == "amend":
            if "requests" in e:
                info["requests_planned"] = request_count(e["requests"])
            if "tool" in e:
                info["tool"] = e["tool"]
            if "depends" in e:
                deps = parse_ids(e["depends"])
                if info["state"] == "ready" and info["ready_changes"] and deps != info["depends"]:
                    info["ready_changes"][e["path"]] = set(deps)
                info["depends"] = deps
            if info["holder"]:
                info["amended"].append(e["path"].name)
        elif k == "adopt":
            adopted = adopted_numbers(e)
            info["amended"] = [f for f in info["amended"] if f[:4] not in adopted]
        elif k == "take":
            info.update(state="held", holder=e["by"], leave_request=None, done=None, amended=[],
                        sessions=[e.get("session_id")])
            info["takes"] += 1
        elif k == "resume":
            info["sessions"].append(e.get("session_id"))
        elif k == "leave-request":
            info["leave_request"] = e
        elif k == "leave":
            info.update(state="ready", holder=None, leave_request=None, done=None, sessions=[])
        elif k == "done":
            info["done"] = e
        elif k == "reopen":
            info["done"] = None
        elif k in ("close", "cancel"):
            info.update(state="closed" if k == "close" else "cancelled",
                        last_holder=info["holder"], holder=None, leave_request=None,
                        sessions=[])
            if k == "close":
                info["close_event"] = e["path"]
        if k == "merge-count":
            info["requests_merged"] = int(e["total"])
        elif k == "merge":
            info["requests_merged"] += 1
            info["pending_merge"] = e
        elif k == "done":
            info["pending_merge"] = None
        if "ready_since" in e:
            info["ready_start"] = e["path"]
        if k in ("release", "leave"):
            info["ready_changes"] = {e["path"]: set(info["depends"])}
    return info


@record_cache
def infos(include_archived=False):
    """Task status with outstanding dependencies resolved against the archive."""
    tasks = all_tasks(PLACES if include_archived else ("open",))
    if len(tasks) < 8:
        out = [raw_info(task) for task in tasks]
    else:
        with ThreadPoolExecutor(max_workers=8) as readers:
            out = list(readers.map(raw_info, tasks))
    for i in out:
        if i["state"] == "ready" and i["number"] != ROOT:
            blocked = [dep for dep in i["depends"] if not dependency_closed(dep)]
            if blocked:
                i.update(state="blocked", blocked_by=blocked)
    return out


def task_info(d):
    for i in infos():
        if i["dir"] == d:
            return i
    die(f"task directory {d.name} not found")


def get(ref):
    task = find_task(ref)
    return task_info(task[2]) if task[0] == "open" else raw_info(task)


def holder_name(info):
    if info["number"] == ROOT:
        return f"designer-g{info['takes'] + 1}"
    base = f"{info['kind']}-{tid(info['number'])}"
    return base if info["takes"] == 0 else f"{base}-{info['takes'] + 1}"


def supervisor(number, task_holders=None):
    """The holder name supervising task `number`: "user" for the root design
    task, the holder of the parent design task otherwise, or None if vacant."""
    if number == ROOT:
        return "user"
    parent = ROOT if "." not in number else number.rsplit(".", 1)[0]
    return get(parent)["holder"] if task_holders is None else task_holders.get(parent)


def held_by(name):
    if role_state("integrator")[0] == name:
        return ("role", "integrator")
    for i in infos():
        if i["holder"] == name:
            return ("task", i)
    return None


def session_id():
    """This session's ID, if the agent tool gives one."""
    return (os.environ.get("PTT_SESSION_ID") or os.environ.get("CLAUDE_CODE_SESSION_ID")
            or os.environ.get("CODEX_THREAD_ID") or os.environ.get("CODEX_SESSION_ID")
            or os.environ.get("ANTIGRAVITY_CONVERSATION_ID") or None)


def calling_tool():
    """The calling tool, independent of an overridden session ID."""
    if os.environ.get("CLAUDE_CODE_SESSION_ID"):
        return "claude"
    if os.environ.get("CODEX_THREAD_ID") or os.environ.get("CODEX_SESSION_ID"):
        return "codex"
    if os.environ.get("ANTIGRAVITY_CONVERSATION_ID"):
        return "agy"
    return None


def short_code(word):
    """WORD in at most four letters: lowercase letters and digits, the first
    kept, later vowels and `y` dropped, repeated letters collapsed; a WORD of
    four or fewer is kept (Partitur `prtr`, worker `wrkr`)."""
    w = re.sub(r"[^a-z0-9]", "", word.lower())
    if len(w) <= 4:
        return w
    out = w[0]
    for c in w[1:]:
        if c not in "aeiouy" and c != out[-1]:
            out += c
    return out[:4]


def project_code(read_text=Path.read_text):
    f = REC / "project-code"
    if f.exists():
        lines = read_text(f).split("\n")
        code = lines[0].strip().lower()
        need(re.fullmatch(r"[a-z0-9]+", code), f"{f.relative_to(REC)}: one line of letters "
             "and digits, the project's code in session names")
        return code
    return short_code(REC.resolve().parent.name) or "ptt"


def holder_code(name):
    """The holder part of a session name: designer-g2 `dsgn-g2`, integrator-1
    `intg-1`, worker-T0008-2 `wrkr-t8-2`, track-T0007.1 `trck-t7.1`."""
    m = re.fullmatch(r"designer-g(\d+)", name)
    if m:
        return f"dsgn-g{m.group(1)}"
    m = re.fullmatch(r"integrator-(\d+)", name)
    if m:
        return f"intg-{m.group(1)}"
    m = re.fullmatch(r"([a-z]+)-T(\d+)((?:\.\d+)*)(-\d+)?", name)
    if m:
        return f"{short_code(m.group(1))}-t{int(m.group(2))}{m.group(3)}{m.group(4) or ''}"
    return re.sub(r"[^a-z0-9.]+", "-", name.lower()).strip("-")


UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-([0-9a-f]{12})")


def name_reserved(name, sid):
    import json
    try:
        owners = json.loads((git_dir() / "ptt-session-names" / lookup_key(name)).read_text())
    except FileNotFoundError:
        return False
    return any(owner != sid for owner in owners)


def end_session(d, suffix):
    """Fields recording the last bound session's ended name, under the write lock."""
    bindings = [e for e in events(d, current_hold=True) if e["kind"] in ("take", "resume")]
    if not bindings or not bindings[-1].get("session_name"):
        return {}
    bound = bindings[-1]
    sid = bound.get("session_id")
    prefix = bound["session_name"].rsplit("-", 1)[0] + "-" + suffix
    name, n = prefix, 1
    while name_reserved(name, sid):
        n += 1
        name = f"{prefix}-{n}"
    return dict(ended_session_id=sid, ended_session_name=name)


def ended_rename(fields):
    name = fields.get("ended_session_name")
    if name and fields.get("ended_session_id") == session_id():
        return f"To show that this session has ended, type: /rename {name}"
    return None


def session_name_of(d):
    """The session name the current hold in `d` last recorded, or None."""
    name = None
    for e in events(d, current_hold=True):
        if e["kind"] in ("take", "resume"):
            name = e.get("session_name")
        elif e["kind"] in ("leave", "close", "cancel"):
            name = None
    return name


def handover_rename(name):
    return f"/rename {name}-handed" if name else None


def rename_line(name):
    """The line asking the user to give this session the name NAME in the
    calling tool, with the reason: in Claude Code, nudges reach a session
    by that name; Codex uses the recorded UUID and Antigravity gets carry
    lines, so there it only shows the name."""
    claude = f"so that automatic messages reach this session, rename it: /rename {name}"
    codex = f"to show it, type: /rename {name}"
    if calling_tool() == "claude":
        return claude[0].upper() + claude[1:]
    agy = f"to set the internal conversation title (not the pane title), type: /rename {name}"
    if calling_tool() == "codex":
        return codex
    if calling_tool() == "agy":
        return agy
    return f"In Claude Code, {claude}; in Codex, {codex}; in Antigravity, {agy}"


def start_lines(command, holder, tool):
    """Start lines for people and the corresponding argument vectors for launchers."""
    name = f"{project_code(record_text)}-{holder_code(holder)}"
    lines, launch = {}, []
    if tool in ("any", "claude"):
        prompt = f"/{command}"
        lines[TOOL_LABELS["claude"]] = f'claude -n {name} "{prompt}"'
        launch.append(dict(tool="claude", args=["-n", name, prompt]))
    if tool in ("any", "codex"):
        prompt = f"${command}"
        lines[TOOL_LABELS["codex"]] = f"codex '{prompt}'"
        launch.append(dict(tool="codex", args=[prompt]))
    if tool in ("any", "agy"):
        prompt = f"/{command}"
        lines[TOOL_LABELS["agy"]] = f'agy -i "{prompt}"'
        launch.append(dict(tool="agy", args=["-i", prompt]))
    return lines, launch


def take_offer(what, holder, tool):
    lines, launch = start_lines(f"ptt-take {what}", holder, tool)
    return dict(take=what, holder=holder, start=lines, launch=launch)


def take_lines(what, holder, tool="any"):
    """Print ready-to-paste lines that start a session in the workspace root
    taking WHAT (`designer`, `integrator`, or a task as typed: `10`, `7.1`),
    whose holder will be `holder`. Claude Code names the new session by its
    session name without the hash, until take prints the full name and its
    /rename line; Codex and Antigravity cannot name a session at start, so
    their lines only take. A restricted task prints only its tool's line."""
    print(f"to take it in a new session, in {REC.parent}:")
    for label, line in take_offer(what, holder, tool)["start"].items():
        print(f"  {label}: {line}")


def offer_task(number):
    """The take lines for task `number`, if it can be taken now."""
    i = get(tid(number))
    if i["state"] == "ready":
        first, *rest = number.split(".")
        take_lines("designer" if number == ROOT else ".".join([str(int(first)), *rest]),
                   holder_name(i), i["tool"])


def skill(command):
    """COMMAND (`ptt-resume NAME`) as the user types it in the calling tool:
    `/ptt-...` in Claude Code and Antigravity, `$ptt-...` in Codex, both
    when none is known."""
    if calling_tool() in ("claude", "agy"):
        return f"/{command}"
    if calling_tool() == "codex":
        return f"${command}"
    return f"/{command} in Claude Code or Antigravity, ${command} in Codex"


def holdings():
    """(holder name, directory of its events, sessions bound since the take,
    the last one being the current binding) for every current holder."""
    out = []
    holder, _, sessions = role_info("integrator")
    if holder:
        out.append((holder, ROLES / "integrator", sessions))
    out += [(i["holder"], i["dir"], i["sessions"]) for i in infos() if i["holder"]]
    return out


def write_pattern(name):
    """Match the holder attribution anywhere in a records commit message."""
    return rf"by {re.escape(name)}([^A-Za-z0-9.-]|$)"


def marker_time(group, name):
    directory = marker_directory(group)
    if directory is None:
        return None
    try:
        return int((directory / name).read_text().strip())
    except (FileNotFoundError, ValueError):
        return None


def last_write(name):
    return marker_time("ptt-holder-write", name)


def ago(t):
    if t is None:
        return "no write found"
    d = max(0, time.time() - t)
    for unit, size in (("days", 86400), ("h", 3600), ("min", 60)):
        if d >= size:
            return f"{int(d // size)} {unit} ago"
    return "just now"


def handover_dir():
    return git_dir() / "ptt-handover"


def handovers(bindings, *, clean=False, legacy=False):
    """Read live holders' markers. Only the locked resume command removes stale ones."""
    directory = handover_dir()
    try:
        names = bindings.keys() & os.listdir(directory)
    except FileNotFoundError:
        return {}
    markers = {}
    for name in names:
        path = directory / name
        try:
            lines = path.read_text().splitlines()
        except FileNotFoundError:
            continue
        except UnicodeDecodeError:
            lines = []
        binding = bindings[name]
        fields = dict(line.split("=", 1) for line in lines if "=" in line)
        if not binding or fields.get("session") != binding:
            continue
        if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", fields.get("commit", "")):
            continue
        try:
            stamp = datetime.fromtimestamp(float(fields["time"]), timezone.utc)
        except (KeyError, ValueError, OverflowError, OSError):
            continue
        markers[name] = (fields["commit"], stamp)

    valid = set()
    if legacy and markers:
        head = head_commit()
        pending = {name: base for name, (base, _) in markers.items() if base != head}
        valid = set(markers) - pending.keys()
        if pending:
            valid.update(unchanged_handovers(head, pending))
    if not legacy:
        valid = set(markers)
    if clean:
        for name in names - valid:
            remove_handover(directory / name)
    return {name: markers[name][1] for name in valid}


def unchanged_handovers(head, bases):
    """Check every base..head range in one Git walk, including across merges."""
    commits = set(bases.values())
    revisions = [head, *(base + "^{commit}" for base in commits)]
    if len(commits) == 1:
        # This parent's entire history is outside every range.
        revisions.append("^" + next(iter(commits)) + "^")
    # Let Git stream in its default order. Requesting topological order can
    # make it read the entire repository before returning even the first row.
    args = ["git", "-C", str(REC), "log", "--ignore-missing", "--no-patch",
            "--no-show-signature", "--no-notes", "--log-size", "--format=%H %P%n%B", *revisions, "--"]
    graph = {}
    remaining = commits.copy()
    cursor = head
    with subprocess.Popen(args, stdout=subprocess.PIPE) as log:
        for size_line in log.stdout:
            size = int(size_line.split()[2])
            header, _, message = log.stdout.read(size).partition(b"\n")
            log.stdout.read(1)  # Git terminates each sized record with a newline.
            commit, *parents = header.decode("ascii").split()
            graph[commit] = (parents, message)
            # Once all bases occur on HEAD's unbroken single-parent prefix,
            # older history is outside every range. A merge or divergent tip
            # can require the full graph. Git also omits nonexistent tips.
            while cursor in graph:
                remaining.discard(cursor)
                chain, _ = graph[cursor]
                cursor = chain[0] if len(chain) == 1 else None
            if not remaining:
                log.stdout.close()
                break
        else:
            if log.wait():
                die("could not read the records history for handovers")

    def ancestors(start):
        seen = set()
        todo = [start]
        while todo:
            commit = todo.pop()
            if commit in graph and commit not in seen:
                seen.add(commit)
                todo.extend(graph[commit][0])
        return seen

    current = ancestors(head)
    valid = set()
    for base in commits & graph.keys():
        later = current - ancestors(base)
        for name, marker_commit in bases.items():
            if marker_commit == base:
                pattern = re.compile(write_pattern(name).encode("ascii"), re.MULTILINE)
                if not any(pattern.search(graph[commit][1]) for commit in later):
                    valid.add(name)
    return valid


def bound_here():
    """The holder bound to this session, or None."""
    sid = session_id()
    for name, _, sessions in holdings():
        if sid and sessions[-1] == sid:
            return name
    return None


def subtree(name):
    """Tasks below `name`, the holder of a design task: every task for the
    root designer, the descendants of its design task for a sub-designer."""
    held = held_by(name)
    if not (held and held[0] == "task" and held[1]["kind"] == "design"):
        return []
    n = held[1]["number"]
    if n == ROOT:
        return [i for i in infos() if i["number"] != ROOT]
    return [i for i in infos() if i["number"].startswith(n + ".")]


def last_record(task):
    return marker_time("ptt-task-write", task["dir"].name)


def inactive_step(holder, last, now):
    if last and now - last > STALE_DAYS * 86400:
        days = int((now - last) / 86400)
        return f"no record from {holder} for {days} days"


def supervision_items(i, now):
    if not i["holder"]:
        return
    if i["leave_request"]:
        yield "leave request", f"{i['holder']} asks to leave", i["leave_request"]["path"]
    if i["done"]:
        yield "done report", f"{i['holder']} reports done", i["done"]["path"]
    step = inactive_step(i["holder"], last_record(i), now)
    if step:
        yield "holder inactive", step, None


def must_supervise(name, number):
    sup = supervisor(number)
    if name == "user" or sup == name:
        return
    die(f"{name} does not supervise task {tid(number)} (its supervisor is "
        f"{sup or 'vacant; the user acts with --as user'})")


def need(cond, msg):
    if not cond:
        die(msg)


def moved_merge_commit(number, subject, directory):
    match = re.match(rf"pr {number}: merged as ([0-9a-fA-F]{{4,64}})\b", subject)
    if match:
        return match[1]
    decision = pr_tool()["decision"](directory, fields=message_fields) or {}
    commit = decision.get("merge_commit") or ""
    return commit if re.fullmatch(r"[0-9a-fA-F]{4,64}", commit) else None


def merge_fields(directory, commit):
    return dict(request=directory.name[:6], request_dir=directory.name, merge_commit=commit)


def note_recipient(path):
    """Whom the note at `path` is to: ROOT for `designer`, `integrator`, or
    a task number, as its front matter's `to:` names it; None without a
    `to:`; the text as written if it is none of these."""
    to = front_matter(path)[0].get("to", "").strip().lower()
    if not to:
        return None
    if to == "designer":
        return ROOT
    m = re.match(r"t?(\d+(?:\.\d+)*)", to)
    return normalize(m.group(1)) if m else to


def note(text):
    """A notice for the user, on standard error so that standard output stays
    what scripts read (a holder name, a path)."""
    print(f"note: {text}", file=sys.stderr)


def tree_key(path):
    parts = path.split("/")
    if parts[0] in ("tasks", "pr") and len(parts) == 4:
        return (parts[0], parts[2], parts[3]), parts[1]
    if len(parts) == 3 and parts[0] == "roles":
        return ("roles", parts[1], parts[2]), ""
    if parts[:2] == ["handoff", "notes"] and len(parts) == 3 and parts[2] != ".gitkeep":
        return ("notes", "", parts[2]), ""


def holder_diffs(bases, head=None):
    """Compare each distinct inbox baseline to HEAD in one Git invocation.
    diff-tree --stdin labels each comparison by its first commit. Use -R
    so the old and new blobs describe base -> HEAD, including reverted edits.
    Keys omit place so a move between task/request states is still one item.
    """
    if not bases:
        return {}
    head = head or head_commit()
    pairs = {base for base in bases if base and base != head}
    results = {base: ({}, {}) for base in bases}
    if not pairs:
        return results
    data = git("diff-tree", "--stdin", "-R", "--raw", "-r", "-z", "--no-abbrev", "--no-renames",
               "--", "tasks", "pr", "handoff/notes",
               input="".join(f"{base} {head}\n" for base in sorted(pairs))).stdout
    tokens = iter(data.split("\0"))
    for token in filter(None, tokens):
        if not token.startswith(":"):
            before, after = results[token]
            continue
        path = next(tokens)
        item = tree_key(path)
        if item:
            key, place = item
            _, _, old, new, kind = token.split()
            if kind != "A":
                before[key] = (place, old)
            if kind != "D":
                after[key] = (place, new)
    return results


@record_cache
def head_commit():
    return git("rev-parse", "HEAD").stdout.strip()


def note_for(f, name, held):
    """Whether the note handoff/notes/F is to NAME, holding `held`, and not
    by it: its `to:` names a role (`designer`, `integrator`) or a task;
    without one it is to the designer (D3)."""
    path = REC / "handoff" / "notes" / f
    if not path.is_file():
        return False
    to = note_recipient(path) or ROOT
    if to != ("integrator" if held == ("role", "integrator") else
              held[1]["number"] if held[0] == "task" else None):
        return False
    return front_matter(path)[0].get("from") != name


def unaddressed(f):
    """The inbox line's mark for a note without a `to:`, written before
    `ptt record` checked it."""
    return ("" if note_recipient(REC / "handoff" / "notes" / f) else
            "; it names no recipient (no `to:` in front matter), so it is the designer's")


@record_cache
def pr_tool():
    return sibling("pr")


@record_cache
def repo_checkouts():
    pr = pr_tool()
    pr["load_repos"](REC / "pr", read_text=record_text)
    return pr["CHECKOUT"]


def message_fields(path):
    return front_matter(path)[0]


@record_cache
def request_summary(state, directory):
    return pr_tool()["summarize"](state, directory,
                                  fields=message_fields, review_text=record_text)


@record_cache
def change_commit(base, path):
    fields = git("--literal-pathspecs", "log", "-1", "--format=%h %ct", f"{base}..HEAD",
                 "--", path, check=False).stdout.split()
    return (fields[0], int(fields[1])) if fields else ("", None)


def news(name, held, base, times=None, items=None, diff=None):
    """Lines concerning NAME since base, optionally collecting times or item keys."""
    if not base:
        return []
    if diff is None:
        if base.endswith("^"):  # the parent of a write being announced
            base = git("rev-parse", base).stdout.strip()
        diff = holder_diffs({base})[base]
    old, new = diff
    changed = {k: v for k, v in new.items() if old.get(k, (None, None))[1] != v[1]}
    moved = {k: v for k, v in new.items() if k in old and old[k][0] != v[0]}

    def sha(area, d, f):
        if items is not None:
            items.add((area, d, f))
            if times is None:   # status counts lines and keys; it never displays their SHA
                return ""
        place = new[(area, d, f)][0]
        path = f"{area}/{place}/{d}/{f}" if area != "notes" else f"handoff/notes/{f}"
        commit, stamp = change_commit(base, path)
        if times is not None and stamp is not None:
            times.append(stamp)
        return commit
    out = []
    mine = held[1] if held[0] == "task" else None
    below = {i["dir"].name: i for i in subtree(name)}
    for (area, d, f), (place, _) in sorted(changed.items()):
        if area == "tasks" and d in below:
            i = below[d]
            if f == "status.md":
                out.append(f"read {tid(i['number'])} status.md: updated by its holder "
                           f"({sha(area, d, f)})")
            elif EVENT.match(f) and EVENT.match(f).group(2) in ("done", "leave-request") \
                    and i["holder"] and (i["done"] if "done" in f else i["leave_request"]):
                kind = "a done report" if "done" in f else "a request to leave"
                sup = supervisor(i["number"]) or "user"
                target = "you" if sup == name else sup
                out.append(f"{tid(i['number'])}: {kind} waits on {target} ({sha(area, d, f)})")
        elif area == "tasks" and mine and d == mine["dir"].name and EVENT.match(f):
            kind = EVENT.match(f).group(2)
            if kind in ("amend", "reopen"):
                out.append(f"your task {tid(mine['number'])}: {kind} event {f}; read it with "
                           f"`ptt show {tid(mine['number'])}` ({sha(area, d, f)})")
        elif area == "notes" and note_for(f, name, held):
            out.append(f"read handoff/notes/{f}: a note to you{unaddressed(f)} "
                       f"({sha(area, d, f)})")
        elif area == "pr" and EVENT.match(f):
            msg = REC / "pr" / place / d / f
            first = REC / "pr" / place / d / "0001-request.md"
            if not msg.exists() or not first.exists():
                continue
            fm = front_matter(msg)[0]
            writer = fm.get("session") or fm.get("recorded_by")
            request = front_matter(first)[0]
            requester = request.get("session")
            kind = fm.get("kind", f.split("-", 1)[1].removesuffix(".md"))
            if requester == name and writer != name:
                if kind == "review" and request.get("review_flow") != "response":
                    continue
                out.append(f"request {d[:6]}: new {kind} {f[:4]} ({sha(area, d, f)})")
                # A request opened and merged since the last look has no move
                # in the tree diff. Its unread merge decision is the receipt.
                if items is not None and place == "merged" and fm.get("decision") == "merge":
                    items.add((area, d, "0001-request.md"))
            elif held == ("role", "integrator") and writer != name and kind == "response":
                info, _ = request_summary(place, msg.parent)
                step = f", {info['step']}" if info["message"] == f else ""
                out.append(f"request {d[:6]}: new response {f[:4]}{step} ({sha(area, d, f)})")
            elif held == ("role", "integrator") and writer != name and kind in ("request", "reply"):
                out.append(f"request {d[:6]}: new {kind} {f[:4]}, waiting for review "
                           f"({sha(area, d, f)})")
    for (area, d, f), (place, _) in sorted(moved.items()):
        if area != "pr" or f != "0001-request.md":
            continue
        request = REC / "pr" / place / d
        first = front_matter(request / f)[0]
        if first.get("session") == name:
            sha(area, d, f)
            out.append(f"request {d[:6]}: now {place}; record the outcome in your status")
        elif place == "merged":
            task = next((i for i in infos() if tid(i["number"]) == first.get("task")), None)
            if task and supervisor(task["number"]) == name:
                sha(area, d, f)
                merge = next((e for e in reversed(events(task["dir"]))
                              if e["kind"] == "merge" and e.get("request_dir") == d), {})
                sha_text = merge.get("notice_commit") or merge.get("merge_commit")
                if not sha_text:
                    decision = pr_tool()["decision"](request, fields=message_fields) or {}
                    sha_text = decision.get("merge_commit", "unknown")
                out.append(f"{tid(task['number'])}: request {d[:6]} merged as {sha_text}")
    return out


def ended_holds(include_own=False, directories=None):
    """Ending events (only those needing a notice by default), including a later cancellation:
    dicts with the holder's name, its sessions and last session name, the
    ending event, and a line saying so. A holder's own leave needs no notice."""
    out = []
    if directories is None:
        directories = [("the integrator role", ROLES / "integrator")]
        directories += [(tid(n), d) for _, n, d in all_tasks()]
    for what, d in directories:
        name, sessions, session_name = None, [], None
        for e in events(d):
            k = e["kind"]
            if k == "take":
                name, sessions = e["by"], [e.get("session_id")]
                session_name = e.get("session_name")
                tool = e.get("session_tool")
            elif k == "resume":
                sessions.append(e.get("session_id"))
                session_name = e.get("session_name")
                tool = e.get("session_tool")
            elif k in ("leave", "close", "cancel") and name:
                who = lambda f: "the user" if e.get(f) == "user" else e.get(f)
                if k == "close":
                    line = f"{what} was closed by {who('by')}"
                elif k == "cancel":
                    line = f"{what} was cancelled by {who('by')}"
                elif e.get("freed_by"):
                    line = f"{name} was freed from {what} by {who('freed_by')}"
                elif e.get("approved_by"):
                    line = f"{who('approved_by')} approved {name}'s leaving {what}"
                else:
                    line = None
                if line or include_own:
                    ending = {"close": "closed", "cancel": "cancelled", "leave": "left"}[k]
                    out.append(dict(name=name, sessions=sessions, path=e["path"], line=line,
                                    tool=session_tool(sessions[-1], tool),
                                    end="freed" if e.get("freed_by") else ending, date=e.get("date"),
                                    session_name=session_name,
                                    ended_session_id=e.get("ended_session_id"),
                                    ended_session_name=e.get("ended_session_name")))
                if not include_own:  # never nudge an ended name for a later cancellation
                    session_name = None
    return out


def end_day(stamp):
    if stamp and stamp.endswith("Z"):
        return datetime.fromisoformat(stamp[:-1] + "+00:00").astimezone().date().isoformat()
    return stamp


def recent_end(entry):
    day = end_day(entry["date"])
    return day and 0 <= (date.today() - date.fromisoformat(day)).days < 7


def stored_end(end, commit):
    return dict(end, path=str(end["path"].relative_to(REC)), commit=commit)


def write_ending_journal(entries):
    import json
    rows = [entry for entry in entries if recent_end(entry)]
    write_status_marker(git_dir() / "ptt-ended.json", json.dumps(rows, sort_keys=True) + "\n")


def journal_entries():
    import json
    journal = git_dir() / "ptt-ended.json"
    return json.loads(journal.read_text()) if journal.is_file() else []


def save_end_notice(entry):
    import json
    if entry["line"]:
        text = json.dumps(entry, sort_keys=True)
        for group, value in (("ptt-ended-holder", entry["name"]),
                             ("ptt-ended-session", entry["sessions"][-1])):
            if value:
                write_holder_or_task_marker(group, lookup_key(value), text)


def record_ending(path, commit):
    directory = path.parent
    what = "the integrator role" if directory.parent == ROLES else directory.name.split("-", 1)[0]
    events_here = ended_holds(include_own=True, directories=[(what, directory)])
    current = next((e for e in reversed(events_here) if e["path"] == path), None)
    if current is None:  # cancellation before the first take
        return
    entries = journal_entries()
    # When a task moves, its earlier end records move with it.
    if directory.parent.name in ("done", "cancelled"):
        for entry in entries:
            old = Path(entry["path"])
            if old.parent.name == directory.name:
                entry["path"] = str((directory / old.name).relative_to(REC))
    entry = stored_end(current, commit)
    save_end_notice(entry)
    entries.append(entry)
    write_ending_journal(entries)


def committed_fields(paths):
    """Read just these committed blobs together. Worktree edits cannot forge a wait."""
    from io import BytesIO
    result = {}
    batch = []
    for path in dict.fromkeys(paths):
        rel = str(path.relative_to(REC))
        if "\n" in rel:
            # Git 2.28 batch mode delimits input paths with newlines.
            blob = git("show", "HEAD:" + rel, check=False)
            if not blob.returncode:
                result[path] = parse_front_matter(blob.stdout)[0]
        else:
            batch.append((path, rel))
    if batch:
        specs = b"".join(os.fsencode("HEAD:" + rel) + b"\n" for _, rel in batch)
        data = BytesIO(subprocess.check_output(["git", "-C", str(REC), "cat-file", "--batch"],
                                               input=specs))
        for path, _ in batch:
            header = data.readline()
            if header.endswith(b" missing\n"):
                continue
            _, kind, size = header.split()
            blob = data.read(int(size))
            data.read(1)
            if kind == b"blob":
                result[path] = parse_front_matter(blob.decode())[0]
    return result


def record_since(path, fields=None):
    if fields is None:
        fields = committed_fields([path]).get(path, {})
    if fields.get("event") == "merge" and fields.get("seeded") == "yes":
        return None
    if path.parent == REC / "handoff/notes":
        stamp = fields.get("updated", "")
    else:
        stamp = fields.get("ready_since", fields.get("date", ""))
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", stamp):
        try:
            datetime.fromisoformat(stamp[:-1])
        except ValueError:
            return None
        return stamp
