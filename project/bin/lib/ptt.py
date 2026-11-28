"""Roles and tasks of a Partitur project, kept as files in the records repository.

Usage (NAME is the holder name a session received when it took its role or
task; a task is given by its ID, `T0007` (also `0007` or `7`), sub-task
`T0007.1`, by its full name `T0007-slug`, or by its slug):
  ptt status [--json] [--cleanup]  what waits on whom across the project (read-only)
  ptt who                          whether nudges are on; who holds which role and task,
                                   its session name, and its unseen items (new since its
                                   inbox last looked)
  ptt nudges [on|off]              turn nudges on or off for every session, or show them
  ptt handover NAME                leave a handover marker: a fresh session continues
                                   NAME with `ptt resume NAME`; the marker puts NAME
                                   first in the list of `ptt resume`
  ptt handover --check [NAME]      print, and write nothing, the size facts of NAME's
                                   session (default: the holder bound to this session),
                                   each with its source or unknown: transcript, stored
                                   size, context tokens, window, used share, and
                                   compactions; facts only, no verdict
  ptt unlock [--force]             remove the records lock if its owner is gone
                                   (--force: held on a machine that no longer exists)
  ptt whoami [NAME]                what NAME (default: the holder bound to this
                                   session) holds: role or task, supervisor, session
  ptt inbox [NAME] [--quiet] [--hook]
                                  what is new for NAME since it last looked, and what
                                   waits on it; --quiet prints only what is new, and
                                   nothing on any error (for a prompt hook)
                                   --hook reads a prompt hook's JSON event on stdin:
                                   UserPromptSubmit (Codex), or PreInvocation
                                   (Antigravity: answers in JSON, `{}` when nothing
                                   is new or on any error; checks only a turn's
                                   first invocation)
  ptt tasks [--all]                tasks and their states
  ptt show TASK                    a task's charter, status, and events
  ptt take designer|integrator|TASK   take the root design task T0000 (designer),
                                   the integrator role, or a ready task; prints the
                                   holder name
  ptt resume [NAME]                continue as NAME in this new conversation; without
                                   NAME, only list the holders (those with a handover
                                   marker first, then by their last write), binding none
  ptt leave NAME [--status TEXT]   give up the integrator role or T0000 (designer), or
                                   ask to give up any other task
  ptt approve-leave TASK --as NAME   supervisor: accept a holder's request to leave
  ptt free TASK|ROLE --as NAME --reason TEXT
                                   supervisor (or --as user): free a task or role whose
                                   holder is gone
  ptt mktask SLUG --as NAME [--kind track|worker|design] [--depends TASK,TASK]
             [--tool claude|codex|agy|any]
                                   designer: create a draft task; prints its charter path
  ptt ready TASK --as NAME         designer: release a completed draft for taking
  ptt amend TASK --as NAME --text TEXT [--depends TASK,TASK] [--tool claude|codex|agy|any]
                                   designer: amend a released charter
  ptt adopt TASK N[,N] --as NAME [--text TEXT]
                                   holder: adopt the named amendment event numbers
  ptt done TASK --as NAME [--requests N,N] [--text TEXT]
                                   holder: report the task's acceptance met
  ptt close TASK --as NAME         supervisor: accept the report; the hold ends
  ptt reopen TASK --as NAME --reason TEXT   supervisor: reject the report
  ptt cancel TASK --as NAME --reason TEXT   supervisor: cancel a task nobody holds
  ptt seed-live                    install --update backfills live task records and holder markers
  ptt pr-move N merged|closed -m MESSAGE [--as NAME]
                                   integrator: move a decided request, recorded at once
  ptt record -m MESSAGE [--as NAME] PATH...
                                   commit exactly these paths of the records repository
                                   (request messages, status.md, handoff/integrator.md), under
                                   the same lock as every other change

Records: <records>/tasks/{open,done,cancelled}/TNNNN[.N...]-slug/ holds
charter.md (the designer's, from tasks/charter-template.md; frozen once
released), status.md (the holder's), and numbered event files
MMMM-<kind>.md, each written once. The task ID (T0007.2) and its directory
name never change. tasks/open/T0000-design/ is the root design task: it is
ready from the start, never done, closed, or cancelled, and its holders are
designer-g1, designer-g2, ...; other holders are named after the task
(design-T0007, track-T0007.1, and track-T0007.1-2 for the second take).
<records>/roles/integrator/ holds the integrator role's events. All
state is derived from the events. Every change runs under one lock (a
kernel file lock in the Git directory, released if the process dies), reads
the state, checks it, writes, and commits exactly its paths as one commit,
leaving everything else staged alone; if the commit fails, the change is
removed again. Every write to the
records repository goes through ptt (`ptt record` for request messages,
status.md, and handoff/integrator.md), so writes run one after another. Git commands
run by hand in the records repository while sessions work (stash,
checkout, a manual commit) are outside this guarantee.

Supervision: the holder of T0000 (the designer) supervises top-level tasks
T0001, T0002, ...; the holder of design task TN supervises TN.1, TN.2, ...;
the user supervises the designer, the
integrator, and any task whose supervisor is vacant (--as user). A holder
leaves a task only with its supervisor's approval. Nobody leaves, and no
design task is cancelled, while anything below it is unclear: a leave
request or done report waiting, or a holder with no record for STALE_DAYS.
Names given with --as are not authenticated: the records show who did what.

Sessions: PTT_SESSION_ID overrides the tool's ID: CLAUDE_CODE_SESSION_ID,
then CODEX_THREAD_ID, then CODEX_SESSION_ID, then ANTIGRAVITY_CONVERSATION_ID
(Antigravity, tool id agy) for shell commands. `inbox --hook`
uses the event's session_id (Antigravity: conversationId) instead, unless
PTT_SESSION_ID is set. Codex's
shell and hook IDs must identify the same session to find its bound holder.
`take` and `resume` bind the holder name to the ID. A write acting as a bound
holder (--as NAME, the NAME of `leave`) from another session is refused, and
so is any write from a session whose holder has since been resumed
elsewhere. Without a session ID (for example a plain terminal), nothing is
bound or checked. `inbox NAME` moves NAME's inbox mark only in the session
bound to NAME, or in a session without an ID; another session (one cleared
before its `resume`, or a supervisor looking) sees the same items, and they
stay new for NAME's own session. Hints name a skill command in the calling
tool's notation, known from those variables: `/ptt-...` in Claude Code and
Antigravity, `$ptt-...` in Codex, and both where none is set (PTT_SESSION_ID
alone names no tool). A charter may restrict `tool:` to claude, codex, or
agy (absent or any: unrestricted). `take` refuses a mismatch or unknown calling tool;
`ready` and later take offers print only the allowed tool's command.
`mktask --tool` sets it; `amend --tool` replaces it, without changing an
existing hold. Tool identity comes from those environment variables, not
from a session ID's shape; PTT_SESSION_ID alone identifies no tool.

Session names: `take` and `resume` with a session ID also give the session a
name, recorded in that event as `session_name` and never recomputed, and
print the line that renames the session (`/rename NAME`; in Claude Code,
nudges reach a session by that name). The name is
`<project>-<holder>-<hash>`, lowercase: the project code is
<records>/project-code (one line) if present, else the workspace root's
directory name shortened (keep the first letter, drop later vowels and `y`,
collapse repeated letters, keep four; a name of four characters or fewer is
kept: Partitur `prtr`); the holder part is the holder name shortened the same
way (designer-g2 `dsgn-g2`, integrator-1 `intg-1`, worker-T0008-2
`wrkr-t8-2`, track-T0007.1 `trck-t7.1`); the hash is six digits of the
session ID's last group of twelve (the last group of a UUID, else its last
twelve letters and digits), by default the last six. If another session has
recorded the same name, the window moves one digit towards the start, at
most seven windows, and only then grows longer. `resume` in the session
already bound records a name if the hold has none yet (bound before names).
`ready`, and the commands that free a role or task (`leave` of the designer
or integrator, `approve-leave`, `free`), print ready-to-paste lines that
start a session taking it: `claude -n <project>-<holder> "/ptt-take N"`
(the session name without its hash, until take gives the full one),
`codex '$ptt-take N'`, and `agy -i "/ptt-take N"`. Antigravity runs a start
line's command only in a workspace it already trusts.
An ending event records `ended_session_id` and `ended_session_name`: the
live name with its hash replaced by closed, cancelled, left, or freed;
collisions with another session add -2, -3, ... . Only the last bound
session gets its rename line, once through inbox (or its own root/role
leave output). Cancellation addresses the last holder if there was one.
An ending nudge uses the old live name, never an ended name.

Nudges: after each commit, every command that records prints a notice
for each holder other than the writer to whom the commit gave news:
an item its inbox shows as new (a subordinate's status.md update aside), or
the end of its hold by someone else. The line gives the holder's recorded
session name and tool: `take` and `resume` record the calling tool as
`session_tool`; for events without it (written before it), the tool is
inferred from the recorded ID (UUIDv4: Claude Code, UUIDv7: Codex;
otherwise unknown). Between Claude Code sessions a `nudge:`
line gives the text to send on an idle notice; the writer checks ListAgents
and carries the notice manually if the session is absent. Between Codex
sessions ptt runs `codex queue --thread UUID --message TEXT` with the
recorded UUID, without --resume. PTT_CODEX_COMMAND chooses one executable
path/name (default codex), not a shell command. Queue failures keep the
record and print a notice and carry line; success means accepted, not
delivered. Closed sessions may receive it on resume; the recipient first
checks the switch and its current binding (ptt-inbox step 3). Other targets
get a `carry:` line naming the session and its inbox skill; without a
session name it names the holder. `ptt nudges on|off` (default on) is kept
in the records' Git directory, beside the inbox marks; off, only manual
carry lines are printed. The inbox and `ptt who` show every item either way. A request moved to merged/
notifies its task's direct supervisor unless that supervisor is the
requester. No supervisor notice is added for closed requests or requests
without a task. The merge SHA uses pr's lookup (decision field, then local
main-branch merge); an unavailable SHA is shown as unknown.
"""
import argparse
import fcntl
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path
from threading import Lock

LIB = Path(__file__).resolve().parent         # bin/lib/, beside the commands
REC = LIB.parent.parent
TASKS = REC / "tasks"
ROLES = REC / "roles"
PLACES = ("open", "done", "cancelled")
TASK_DIR = re.compile(r"^T(\d{4}(?:\.\d+)*)-([a-z0-9][a-z0-9-]*)$")
ROOT = "0000"                      # the root design task, T0000-design
EVENT = re.compile(r"^(\d{4})-([a-z-]+)\.md$")
KINDS = ("track", "worker", "design")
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


def cmd_unlock(a):
    """Remove the records lock if its owner is gone; --force removes one held
    on another machine, for when that machine no longer exists."""
    import shutil
    path = git_dir() / "ptt.lock.d"
    owner = lock_owner(path)
    if not path.exists():
        print("the records are not locked")
        return
    alive = owner_alive(owner) if owner else None
    if alive is True:
        die(f"the lock is held by {describe(owner)}, which is running")
    if alive is None and not a.force:
        die((f"the lock is held by {describe(owner)}, another machine: run `ptt unlock` "
             f"there, or `ptt unlock --force` if {owner.get('host')} no longer exists")
            if owner else "the lock names no owner; `ptt unlock --force` removes it")
    shutil.rmtree(path)
    print("removed the lock of " + (describe(owner) if owner else "no owner"))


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


def seed_recorded_sessions():
    marker = git_dir() / "ptt-seeded-session-names"
    if marker.exists():
        return
    dirs = [ROLES / "integrator", *(d for _, _, d in all_tasks())]
    for directory in dirs:
        for event in events(directory):
            save_session_fields(event)
    write_status_marker(marker, "1\n")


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


def seed_pending_cleanup():
    marker = git_dir() / "ptt-seeded-pending-cleanup"
    if marker.exists():
        return
    pending = git_dir() / "ptt-pending-cleanup"
    pending.mkdir(exist_ok=True)
    pr = pr_tool()
    root = REC / "pr"
    legacy = []
    for state, directory in pr["requests"](root, ("merged", "closed")):
        cleanups = sorted(directory.glob("[0-9][0-9][0-9][0-9]-cleanup.md"))
        complete = front_matter(cleanups[-1])[0].get("complete") if cleanups else "no"
        if complete == "yes":
            continue
        if complete is None:
            legacy.append((state, directory))
        else:
            write_status_marker(pending / directory.name[:6], f"{state}/{directory.name}\n")
    if legacy:
        cleared = set()
        if (root / "repos").is_file():
            repo_checkouts()
            rows, actions = pr["gc_plan"](root, 0)
            active = {number for number, _ in actions}
            cleared = {number for number, _, _, _, outcome in rows
                       if outcome == "nothing left to remove" and number not in active}
        for state, directory in legacy:
            if directory.name[:6] not in cleared:
                write_status_marker(pending / directory.name[:6], f"{state}/{directory.name}\n")
    write_status_marker(marker, "1\n")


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


def raw_info(task):
    place, number, d = task
    charter = front_matter(d / "charter.md")[0] if (d / "charter.md").exists() else {}
    info = dict(number=number, slug=d.name.split("-", 1)[1], dir=d, place=place,
                kind=charter.get("kind", "track"), tool=charter.get("tool", "any"),
                depends=parse_ids(charter.get("depends", "")),
                state="ready" if number == ROOT else "draft", holder=None, last_holder=None,
                takes=0, sessions=[],
                leave_request=None, done=None, amended=[], ready_changes={}, close_event=None)
    for e in events(d):
        k = e["kind"]
        if k == "release":
            info["state"] = "ready"
        elif k == "amend":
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
        if k == "merge":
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


def check_depends(number, refs):
    """Normalize, deduplicate, and validate dependencies of task `number`."""
    deps = []
    for ref in refs:
        n = get(ref)["number"] if not isinstance(ref, dict) else ref["number"]
        if n not in deps:
            deps.append(n)
    need(number != ROOT or not deps, f"task {tid(ROOT)}, the root design, has no dependencies")
    tasks = {i["number"]: i for i in infos()}
    for n in deps:
        need(n != ROOT, f"no task depends on {tid(ROOT)}, the root design, which never closes")
        need(n != number, f"task {tid(number)} cannot depend on itself")
        need(not number.startswith(n + "."), f"task {tid(number)} cannot depend on {tid(n)}, which contains it")
        need(not n.startswith(number + "."), f"task {tid(number)} cannot depend on its own subtask {tid(n)}")
        if n not in tasks:
            tasks[n] = get(n)
        need(tasks[n]["state"] != "cancelled", f"dependency {tid(n)} is cancelled")
    graph = {k: list(v["depends"]) for k, v in tasks.items()}
    graph[number] = deps
    seen, stack = set(), list(deps)
    while stack:
        n = stack.pop()
        need(n != number, f"dependencies of task {tid(number)} would form a cycle through {tid(n)}")
        if n not in seen:
            seen.add(n)
            stack.extend(graph.get(n, []))
    return deps


def holder_name(info):
    if info["number"] == ROOT:
        return f"designer-g{info['takes'] + 1}"
    base = f"{info['kind']}-{tid(info['number'])}"
    return base if info["takes"] == 0 else f"{base}-{info['takes'] + 1}"


def level(number):
    return 0 if number == ROOT else len(number.split("."))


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


def hash_windows(sid):
    """The candidate hashes of session ID `sid`, in order: six digits of
    its last group of twelve (random in UUIDv4 and v7), the last six first,
    each next one a digit towards the start; then longer ones."""
    m = UUID.fullmatch(sid.lower())
    group = m.group(1) if m else re.sub(r"[^a-z0-9]", "", sid.lower())[-12:]
    out = [group[i:i + 6] for i in range(len(group) - 6, -1, -1)]
    out += [group[-n:] for n in range(7, len(group) + 1)]
    return out or [group]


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


def new_session_name(holder, sid):
    """The name for session `sid` of `holder`, unique in the records; the
    caller holds the lock."""
    prefix = f"{project_code()}-{holder_code(holder)}"
    for h in hash_windows(sid):
        if not name_reserved(f"{prefix}-{h}", sid):
            return f"{prefix}-{h}"
    die(f"no unique session name for {holder} from session ID {sid}")


def session_name_of(d):
    """The session name the current hold in `d` last recorded, or None."""
    name = None
    for e in events(d, current_hold=True):
        if e["kind"] in ("take", "resume"):
            name = e.get("session_name")
        elif e["kind"] in ("leave", "close", "cancel"):
            name = None
    return name


def rename_line(name):
    """The line asking the user to give this session the name NAME in the
    calling tool, with the reason: in Claude Code, nudges reach a session
    by that name; Codex uses the recorded UUID and Antigravity gets carry
    lines, so there it only shows the name."""
    claude = f"so that automatic messages reach this session, rename it: /rename {name}"
    codex = f"to show it, type: /rename {name}"
    if calling_tool() == "claude":
        return claude[0].upper() + claude[1:]
    if calling_tool() in ("codex", "agy"):
        return codex
    return f"In Claude Code, {claude}; in Codex or Antigravity, {codex}"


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


def offer_role(role):
    """The take lines for `role`, now free."""
    take_lines(role, role_name(role, role_state(role)[1] + 1))


def show_session_name(name):
    """Print this session's name and the line that renames the session, on
    standard error (standard output stays the holder name)."""
    if name:
        print(f"session name: {name}\n{rename_line(name)}", file=sys.stderr)


def skill(command):
    """COMMAND (`ptt-resume NAME`) as the user types it in the calling tool:
    `/ptt-...` in Claude Code and Antigravity, `$ptt-...` in Codex, both
    when none is known."""
    if calling_tool() in ("claude", "agy"):
        return f"/{command}"
    if calling_tool() == "codex":
        return f"${command}"
    return f"/{command} in Claude Code or Antigravity, ${command} in Codex"


def read_hook_session():
    """Use the hook event's identity even when its process has no tool environment:
    Codex's UserPromptSubmit (`session_id`), or Antigravity's PreInvocation
    (`conversationId`), whose answer is JSON and which runs before every model
    call of a turn; only the first (`invocationNum` 0) checks the records."""
    import json
    try:
        event = json.load(sys.stdin)
    except ValueError:
        die("inbox --hook: expected a UserPromptSubmit or PreInvocation JSON event")
    if isinstance(event, dict) and event.get("hookEventName") == "PreInvocation":
        HOOK.update(format="agy", skip=event.get("invocationNum", 0) != 0)
        field = "conversationId"
    else:
        need(isinstance(event, dict) and event.get("hook_event_name") == "UserPromptSubmit",
             "inbox --hook: expected a UserPromptSubmit or PreInvocation event")
        field = "session_id"
    sid = event.get(field)
    need(isinstance(sid, str) and bool(sid.strip()) and "\n" not in sid and "\r" not in sid,
         f"inbox --hook: expected a nonempty {field} string")
    return sid


def hook_answer(text):
    """Antigravity's PreInvocation answer: `{}`, or the text as a system message."""
    import json
    if not text.strip():
        return "{}"
    return json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": text.strip()}}]})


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


@record_cache
def legacy_last_write(name):
    """Historical attribution for the one-time upgrade."""
    out = git("log", "-1", "--format=%ct", "-E", "--grep", write_pattern(name), check=False).stdout.strip()
    return int(out) if out else None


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


def check_session(name):
    """Refuse a write from this session that would act as a holder bound to
    another session, or that comes from a session its holder has left by a
    resume elsewhere."""
    sid = session_id()
    if not sid:
        return
    for holder, _, sessions in holdings():
        if sid in sessions[:-1] and sessions[-1] != sid:
            die(f"this session was {holder}, which has since continued in another session "
                f"(ptt resume); this session must no longer write. If it should be {holder} "
                f"again, run `ptt resume {holder}` here ({skill(f'ptt-resume {holder}')})")
        if holder == name and sessions[-1] and sessions[-1] != sid:
            die(f"{name} is bound to another session; if this session continues {name} "
                f"in a new conversation, run `ptt resume {name}` first ({skill(f'ptt-resume {name}')})")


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


def unclear(tasks):
    now = time.time()
    return [f"task {tid(i['number'])}: {step}" for i in tasks
            for _, step, _ in supervision_items(i, now)]


def must_supervise(name, number):
    sup = supervisor(number)
    if name == "user" or sup == name:
        return
    die(f"{name} does not supervise task {tid(number)} (its supervisor is "
        f"{sup or 'vacant; the user acts with --as user'})")


def must_be_clear(name, tasks=None):
    lines = unclear(subtree(name) if tasks is None else tasks)
    if lines:
        die(f"{name}: something below is unclear; settle it first: " + "; ".join(lines))


def need(cond, msg):
    if not cond:
        die(msg)


# --- commands -----------------------------------------------------------------

def bind(holder):
    """The session fields of a take or resume event by `holder`: the session
    ID and its new name; refuses a session that already holds something."""
    here = bound_here()
    need(not here, f"this session is {here}; one session holds one role or task (to work on "
         "another, use a fresh session, or leave first)")
    sid = session_id()
    return dict(session_id=sid, session_name=new_session_name(holder, sid),
                **session_tool_field()) if sid else {}


def session_tool_field():
    """The calling tool as an event field, when the environment names one."""
    return dict(session_tool=calling_tool()) if calling_tool() else {}


def bind_note(name):
    if not session_id():
        note(f"no session ID (only some agent tools give one): {name} is not bound to this "
             "session, and its writes are not checked")


def resume_list():
    """List the holders a session may continue as, each with its named
    resume; never choose one: continuing is the user's explicit instruction."""
    held = holdings()
    sid = session_id()
    marked = handovers({n: s[-1] if s else None for n, _, s in held}, clean=True)
    rows = []
    for n, _, s in held:
        if sid and s and s[-1] == sid:
            continue
        m = marked.get(n)
        t = last_write(n)
        busy = t is not None and time.time() - t < 600 and not m
        rows.append((0 if m else 1, -(t or 0), n,
                     f"handover left {ago(m.timestamp())}" if m else
                     f"last write {ago(t)}" + ("; may still be working" if busy else "")))
    if not rows:
        print("no holder to continue; `ptt who` lists the holders")
        return
    print("Which holder does this session continue as? Nothing is bound until the "
          "resume names it:")
    for k, (_, _, n, text) in enumerate(sorted(rows), 1):
        print(f"{k}. {n:16} {text}; continue: {skill(f'ptt-resume {n}')}")


def complete_lines(data):
    """DATA up to its last newline: a file still being written ends in a
    partial line, which is left out."""
    return data[:data.rfind(b"\n") + 1]


def json_lines(data):
    """The JSON objects of the complete lines of DATA; other lines are skipped."""
    import json
    for line in complete_lines(data).splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            yield entry


def claude_facts(sid):
    """The size facts of Claude Code session SID: a list of (fact, value,
    source). The transcript's format is undocumented: anything unexpected
    gives unknown."""
    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    where = f"{home}/projects/*/{sid}.jsonl"
    found = sorted((home / "projects").glob(f"*/{sid}.jsonl"))
    if len(found) != 1:
        why = "not found" if not found else f"{len(found)} files match"
        return [("transcript", "unknown", f"{why}: {where} (another machine's session "
                 "is not visible here)")]
    path = found[0]
    try:
        data = path.read_bytes()
    except OSError as err:
        return [("transcript", "unknown", f"unreadable: {err}")]
    facts = [("transcript", str(path), f"found by session ID: {where}"),
             ("stored size", f"{len(data):,} bytes", "file system")]
    usage, compactions = None, 0
    for entry in json_lines(data):
        compactions += (entry.get("type") == "system"
                        and entry.get("subtype") == "compact_boundary")
        message = entry.get("message")
        if (entry.get("type") == "assistant" and not entry.get("isSidechain")
                and isinstance(message, dict) and message.get("model") != "<synthetic>"):
            usage = message.get("usage")
    keys = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    if isinstance(usage, dict) and all(isinstance(usage.get(k), int) for k in keys):
        facts.append(("context tokens", f"{sum(usage[k] for k in keys):,}",
                      "the last assistant message's usage: input + cache read + "
                      "cache creation"))
    else:
        facts.append(("context tokens", "unknown",
                      "no assistant message with the expected usage fields"))
    facts += [("context window", "unknown", "no documented source a script can read"),
              ("used", "unknown", "needs the context window"),
              ("compactions", str(compactions), "records of type system, subtype "
               "compact_boundary")]
    return facts


def decoded(path):
    """The bytes of the file at PATH, decompressed if it ends in .zst, with
    a decoder already available (Python's compression.zstd, else the zstd
    program); None if none is."""
    import shutil
    data = path.read_bytes()
    if path.suffix != ".zst":
        return data
    try:
        from compression import zstd
        return zstd.decompress(data)
    except ImportError:
        pass
    except Exception:
        return None
    program = shutil.which("zstd")
    if not program:
        return None
    result = subprocess.run([program, "-dcq"], input=data, capture_output=True)
    return result.stdout if result.returncode == 0 else None


def codex_facts(sid):
    """The size facts of Codex session SID, from its rollout file: a list of
    (fact, value, source). File-only, without a compatibility promise:
    anything unexpected gives unknown."""
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    roots = [home / "sessions", home / "archived_sessions"]
    where = " or ".join(f"{r}/**/rollout-*-{sid}.jsonl[.zst]" for r in roots)
    found = sorted(p for r in roots if r.is_dir()
                   for p in r.rglob(f"rollout-*-{sid}.jsonl*")
                   if p.name.endswith((".jsonl", ".jsonl.zst")))
    if len(found) != 1:
        why = "not found" if not found else f"{len(found)} files match"
        return [("transcript", "unknown", f"{why}: {where} (another machine's session "
                 "is not visible here)")]
    path = found[0]
    try:
        facts = [("transcript", str(path), "matched by session ID"),
                 ("stored size", f"{path.stat().st_size:,} bytes", "file system")]
        data = decoded(path)
    except OSError as err:
        return [("transcript", "unknown", f"unreadable: {err}")]
    rest = ["context tokens", "context window", "used", "compactions"]
    if data is None:
        return facts + [(f, "unknown", "no zstd decoder available") for f in rest]
    entries = list(json_lines(data))
    head = entries[0] if entries else {}
    if head.get("type") != "session_meta" or (head.get("payload") or {}).get("id") != sid:
        return facts + [(f, "unknown", "the first record is not this session's session_meta")
                        for f in rest]
    facts[0] = (facts[0][0], facts[0][1], "matched by session ID; session_meta.payload.id agrees")
    tokens = window = None
    for entry in entries:
        payload = entry.get("payload")
        if (entry.get("type") == "event_msg" and isinstance(payload, dict)
                and payload.get("type") == "token_count"
                and isinstance(payload.get("info"), dict)):
            info = payload["info"]
            last = (info.get("last_token_usage") or {}).get("total_tokens")
            if isinstance(last, int):
                tokens, window = last, info.get("model_context_window")
    source = "the latest token_count event"
    if tokens is None:
        facts.append(("context tokens", "unknown", "no token_count event with "
                      "last_token_usage.total_tokens"))
    else:
        facts.append(("context tokens", f"{tokens:,}",
                      f"{source}: info.last_token_usage.total_tokens"))
    if not isinstance(window, int) or window <= 0:
        facts.append(("context window", "unknown", f"{source}: no model_context_window"))
    else:
        facts.append(("context window", f"{window:,}", f"{source}: info.model_context_window"))
    if facts[-1][1] == "unknown" or tokens is None:
        facts.append(("used", "unknown", "needs context tokens and window"))
    else:
        facts.append(("used", f"{100 * tokens / window:.0f}%", "context tokens / window"))
    facts.append(("compactions", str(sum(e.get("type") == "compacted" for e in entries)),
                  "records of type compacted"))
    return facts


def handover_check(name):
    """Print the size facts of the session bound to holder NAME, each with
    its source or unknown. Reads only; writes nothing."""
    hits = [h for h in holdings() if h[0] == name]
    need(hits, f"{name} holds nothing")
    sessions = hits[0][2]
    sid = sessions[-1] if sessions else None
    tool = session_tool(sid)
    print(f"{name}: session {session_name_of(hits[0][1]) or 'unnamed'}, ID {sid or 'none'}, "
          f"{TOOL_LABELS.get(tool, tool)} (from the records)")
    if not sid:
        facts = [("transcript", "unknown", "no session is bound")]
    elif tool == "claude":
        facts = claude_facts(sid)
    elif tool == "codex":
        facts = codex_facts(sid)
    elif tool == "agy":
        facts = [("transcript", "unknown", "Antigravity transcripts are not read")]
    else:
        facts = [("transcript", "unknown", "the tool is not known from the records")]
    for fact, value, source in facts:
        print(f"  {fact + ':':16} {value}  ({source})")
    print("These are facts, not a verdict: whether to clear follows from unfinished "
          "work, not from the numbers.")


def cmd_handover(a):
    """Leave a handover marker for NAME, which puts it first in the list of
    `ptt resume` without a name; a fresh session continues it with `ptt
    resume NAME`. Only the session bound to NAME does. With --check, print
    the size facts of NAME's session instead (NAME defaults to the holder
    bound to this session) and write nothing."""
    global STATUS_CHANGED
    if a.check:
        name = a.name or bound_here()
        need(name, "no holder is bound to this session; name one: ptt handover --check NAME")
        handover_check(name)
        return
    need(a.name, "name the holder: ptt handover NAME")
    hits = [h for h in holdings() if h[0] == a.name]
    need(hits, f"{a.name} holds nothing")
    _, directory, sessions = hits[0]
    sid = session_id()
    need(not sid or not sessions or sessions[-1] in (sid, None),
         f"{a.name} is bound to another session; only that session leaves its handover")
    handover_dir().mkdir(exist_ok=True)
    marker = (f"session={(sessions[-1] if sessions else '') or ''}\n"
              f"commit={git('rev-parse', 'HEAD').stdout.strip()}\ntime={time.time()}\n")
    replace_text(handover_dir() / a.name, marker)
    STATUS_CHANGED = True
    if sid and sessions and sessions[-1] == sid:
        name = session_name_of(directory)
        if name:
            title = "internal conversation title" if calling_tool() == "agy" else "conversation title"
            print(f"To mark the handover in the {title}, type: /rename {name.rsplit('-', 1)[0]}-handed")
    print(f"handover left: a fresh session continues {a.name} with `ptt resume {a.name}` "
          f"({skill(f'ptt-resume {a.name}')})")


def cmd_resume(a):
    if not a.name:
        resume_list()
        return
    hits = [h for h in holdings() if h[0] == a.name]
    need(hits, f"{a.name} holds nothing; nothing to continue (`ptt who` lists the holders)")
    _, d, sessions = hits[0]
    sid = session_id()
    what = f"role {d.name}" if d.parent == ROLES else f"task {tid(TASK_DIR.match(d.name).group(1))}"
    if sid and sessions[-1] == sid:
        print(f"this session is already {a.name}")
        named = session_name_of(d)
        if not named:             # bound before session names existed
            named = new_session_name(a.name, sid)
            add_event(d, "resume", dict(by=a.name, session_id=sid, session_name=named,
                                        **session_tool_field()), "",
                      f"{what}: {a.name} names its session")
        show_session_name(named)
        return
    fields = dict(by=a.name, **bind(a.name))
    add_event(d, "resume", fields, "", f"{what}: {a.name} continues in a new session")
    remove_handover(handover_dir() / a.name)
    print(f"this session is {a.name}")
    show_session_name(fields.get("session_name"))
    bind_note(a.name)
    if sid:
        note(f"the session that was {a.name} before must no longer be used: its writes are "
             "refused from now on")


def cmd_take(a):
    if a.what == "integrator":
        holder, gen = role_state(a.what)
        need(not holder, f"{a.what} is held by {holder}; it must leave first "
             "(or the user frees it)")
        name = role_name(a.what, gen + 1)
        fields = dict(by=name, generation=gen + 1, **bind(name))
        add_event(ROLES / a.what, "take", fields, "", f"role {a.what}: taken by {name}")
        print(name)
        show_session_name(fields.get("session_name"))
        bind_note(name)
        return
    i = get(a.what)
    detail = (f" (held by {i['holder']})" if i["holder"] else "") + \
             (f" (waits for {', '.join(map(tid, i['blocked_by']))})" if i.get("blocked_by") else "")
    need(i["state"] == "ready", f"task {tid(i['number'])} is {i['state']}{detail}; cannot take it")
    need(i["tool"] in TOOL_CHOICES, "task tool must be claude, codex, agy, or any")
    need(i["tool"] == "any" or i["tool"] == calling_tool(),
         f"task {tid(i['number'])} requires tool {i['tool']}; "
         f"this session's tool is {calling_tool() or 'unknown'}")
    name = holder_name(i)
    status = i["dir"] / "status.md"
    extra = []
    if not status.exists():
        status.write_text(f"# Status of task {tid(i['number'])}\n\nWritten by the holder: what is "
                          "done (request numbers and merge commits), what is open, where it "
                          "stands. No review states.\n")
        extra = [status]
    fields = dict(by=name, **bind(name))
    add_event(i["dir"], "take", fields, "", f"task {tid(i['number'])}: taken by {name}",
              also=extra)
    print(name)
    show_session_name(fields.get("session_name"))
    bind_note(name)
    if i["number"] == ROOT:
        unfilled = [f for f in ("charter.md", "status.md")
                    if "{{" in (i["dir"] / f).read_text()]
        if unfilled:
            note(f"{tid(ROOT)} is not filled in yet ({' and '.join(unfilled)} still have "
                 "{{...}} placeholders); the designer's first step is to fill them in place "
                 "(the first fill-in is a direct edit, not an amendment)")
        if not role_state("integrator")[0]:
            note("no session holds the integrator role; requests wait until one takes it")


def cmd_leave(a):
    held = held_by(a.name)
    need(held, f"{a.name} holds nothing")
    must_be_clear(a.name)
    if held[0] == "task" and held[1]["number"] == ROOT:
        i = held[1]
        fields = dict(by=a.name, **end_session(i["dir"], "left"))
        add_event(i["dir"], "leave", fields, a.status or "",
                  f"task {tid(ROOT)}: {a.name} leaves the root design")
        print(f"{a.name} left the root design; the next `ptt take designer` is "
              f"designer-g{i['takes'] + 1}")
        offer_task(ROOT)
        if ended_rename(fields):
            print(ended_rename(fields))
        return
    if held[0] == "role":
        role = held[1]
        if role == "integrator":
            pending = []
            for d in sorted((REC / "pr" / "open").glob("*")):
                msgs = sorted(d.glob("[0-9][0-9][0-9][0-9]-*.md"))
                if msgs:
                    fm = front_matter(msgs[-1])[0]
                    if fm.get("kind") == "decision" and fm.get("decision") != "changes-requested":
                        pending.append(d.name[:6])
            need(not pending, "integrator cannot leave: decisions not carried out for "
                 "request(s) " + ", ".join(pending))
        fields = dict(by=a.name, **end_session(ROLES / role, "left"))
        add_event(ROLES / role, "leave", fields, a.status or "",
                  f"role {role}: {a.name} leaves")
        print(f"{a.name} left the {role} role")
        offer_role(role)
        if ended_rename(fields):
            print(ended_rename(fields))
        return
    i = held[1]
    need(not i["leave_request"], f"{a.name} already asked to leave task {tid(i['number'])}")
    need(not i["done"], f"task {tid(i['number'])} is reported done; its supervisor closes or reopens it")
    add_event(i["dir"], "leave-request", dict(by=a.name), a.status or "",
              f"task {tid(i['number'])}: {a.name} asks to leave")
    sup = supervisor(i["number"])
    print(f"asked to leave task {tid(i['number'])}; "
          + (f"{sup} must approve" if sup else "the supervisor is vacant; the user approves")
          + f" (ptt approve-leave {tid(i['number'])})")


def cmd_approve_leave(a):
    i = get(a.task)
    must_supervise(a.as_, i["number"])
    need(i["holder"] and i["leave_request"], f"nobody asked to leave task {tid(i['number'])}")
    if i["kind"] == "design":
        must_be_clear(i["holder"])
    add_event(i["dir"], "leave", dict(by=i["holder"], approved_by=a.as_,
              **end_session(i["dir"], "left")), "",
              f"task {tid(i['number'])}: {i['holder']} leaves, approved by {a.as_}")
    print(f"task {tid(i['number'])} is ready again")
    offer_task(i["number"])


def cmd_free(a):
    if a.what == "integrator":
        need(a.as_ == "user", "only the user frees a role (--as user)")
        holder, _ = role_state(a.what)
        need(holder, f"{a.what} is not held")
        add_event(ROLES / a.what, "leave", dict(by=holder, freed_by="user",
                  **end_session(ROLES / a.what, "freed")), a.reason,
                  f"role {a.what}: {holder} freed by the user")
        print(f"{a.what} is free")
        offer_role(a.what)
        return
    i = get(a.what)
    must_supervise(a.as_, i["number"])
    need(i["state"] == "held", f"task {tid(i['number'])} is not held")
    need(not i["done"], f"task {tid(i['number'])} is reported done; close or reopen it first")
    last = last_record(i)
    silent = last is not None and time.time() - last > STALE_DAYS * 86400
    need(silent or a.force, f"{i['holder']} has a record from the last {STALE_DAYS:g} days; "
         "it may still be working. Ask it to leave (approval), or use --force if you know "
         "it is gone")
    add_event(i["dir"], "leave", dict(by=i["holder"], freed_by=a.as_, forced=bool(a.force),
              **end_session(i["dir"], "freed")),
              a.reason,
              f"task {tid(i['number'])}: {i['holder']} freed by {a.as_}")
    print(f"task {tid(i['number'])} is ready again; its status.md shows where it stood")
    offer_task(i["number"])


def cmd_mktask(a):
    held = held_by(a.as_)
    if not (held and held[0] == "task" and held[1]["kind"] == "design"):
        die(f"{a.as_} is not a designer; only a designer makes tasks")
    prefix = "" if held[1]["number"] == ROOT else held[1]["number"] + "."
    need(re.fullmatch(r"[a-z][a-z0-9-]*", a.slug),
         "slug: starts with a letter; lower-case letters, digits, hyphens")
    need(a.slug not in ("designer", "integrator") and not re.match(r"t\d", a.slug),
         "slug: `designer`, `integrator`, and t<digit>... are reserved for roles and task IDs")
    need(a.kind in KINDS, f"kind must be one of {', '.join(KINDS)}")
    open_tasks = all_tasks(("open",))
    need(not [t for t in open_tasks if t[2].name.split("-", 1)[1] == a.slug],
         f"an unfinished task is already named {a.slug}")
    siblings = [n for _, n, _ in open_tasks
                if n.startswith(prefix) and "." not in n[len(prefix):] and n != ROOT]
    archived = archive_number_file(prefix.rstrip("."))
    last = max([int(archived.read_text()) if archived.is_file() else 0,
                *(int(n[len(prefix):]) for n in siblings)])
    number = f"{prefix}{last + 1}" if prefix else f"{last + 1:04d}"
    depends = check_depends(number, [x.strip() for x in (a.depends or "").split(",") if x.strip()])
    d = TASKS / "open" / f"{tid(number)}-{a.slug}"
    d.mkdir(parents=True)        # fails if it exists: the lock makes this a bug
    template = TASKS / "charter-template.md"
    body = template.read_text() if template.exists() else "# Task {{NUMBER}}: {{TITLE}}\n"
    text = (f"---\ntask: {tid(number)}\nkind: {a.kind}\ndepends: {', '.join(map(tid, depends))}\n"
            + (f"tool: {a.tool}\n" if a.tool is not None else "")
            + f"designer: {a.as_}\ndate: {date.today().isoformat()}\n---\n\n"
            + body.replace("{{TITLE}}", a.slug.replace("-", " ").capitalize())
                  .replace("{{NUMBER}}", tid(number)))
    (d / "charter.md").write_text(text)
    record(f"task {tid(number)}: draft by {a.as_}", add=[d / "charter.md"], created=[d])
    print(d / "charter.md")


def cmd_ready(a):
    i = get(a.task)
    must_supervise(a.as_, i["number"])
    need(i["state"] == "draft", f"task {tid(i['number'])} is {i['state']}, not a draft")
    charter = (i["dir"] / "charter.md").read_text()
    need("{{" not in charter, f"the charter of task {tid(i['number'])} still has {{{{...}}}} "
         "placeholders; fill them in first")
    need(i["kind"] in KINDS, f"kind '{i['kind']}' must be one of {', '.join(KINDS)}")
    need(i["tool"] in TOOL_CHOICES, "task tool must be claude, codex, agy, or any")
    deps = check_depends(i["number"], i["depends"])
    need(deps == i["depends"], "write the charter's `depends:` as task IDs: "
         + ", ".join(map(tid, deps)))
    record(f"task {tid(i['number'])}: charter as released", add=[i["dir"] / "charter.md"])
    add_event(i["dir"], "release", dict(by=a.as_), "", f"task {tid(i['number'])}: released by {a.as_}")
    print(f"task {tid(i['number'])} is ready to take")
    offer_task(i["number"])


def cmd_amend(a):
    i = get(a.task)
    must_supervise(a.as_, i["number"])
    need(i["state"] not in ("draft", "closed", "cancelled"),
         f"task {tid(i['number'])} is {i['state']}: a draft is edited directly, a finished task "
         "is not amended")
    fields = dict(by=a.as_)
    if a.tool is not None:
        fields["tool"] = a.tool
    if a.depends is not None:
        fields["depends"] = ", ".join(map(tid, check_depends(
            i["number"], [x.strip() for x in a.depends.split(",") if x.strip()])))
    add_event(i["dir"], "amend", fields, a.text, f"task {tid(i['number'])}: amended by {a.as_}")
    print("amended; tell the holder, if any")


def cmd_adopt(a):
    i = get(a.task)
    need(i["state"] == "held" and i["holder"] == a.as_, f"{a.as_} does not hold task {tid(i['number'])}")
    numbers = [n.strip() for n in a.numbers.split(",")]
    need(all(re.fullmatch(r"[0-9]{1,4}", n) for n in numbers),
         "use comma-separated event numbers (1-4 digits each)")
    numbers = list(dict.fromkeys(f"{int(n):04d}" for n in numbers))
    evs = {f"{e['n']:04d}": e for e in events(i["dir"])}
    adopted = {n for e in evs.values() if e["kind"] == "adopt"
               for n in adopted_numbers(e)}
    for n in numbers:
        need(n in evs, f"task {tid(i['number'])} has no event {n}")
        need(evs[n]["kind"] == "amend", f"event {n} of task {tid(i['number'])} is not an amendment")
        need(n not in adopted, f"amendment {n} of task {tid(i['number'])} is already adopted")
    amends = ", ".join(numbers)
    add_event(i["dir"], "adopt", dict(by=a.as_, amends=amends), a.text or "",
              f"task {tid(i['number'])}: amendments {amends} adopted by {a.as_}")
    print(f"adopted: {amends}")


def cmd_done(a):
    i = get(a.task)
    not_root(i)
    need(i["state"] == "held" and i["holder"] == a.as_, f"{a.as_} does not hold task {tid(i['number'])}")
    need(not i["done"], f"task {tid(i['number'])} is already reported done")
    need(not i["leave_request"], f"{a.as_} asked to leave task {tid(i['number'])}; settle that first")
    add_event(i["dir"], "done", dict(by=a.as_, requests=a.requests or ""), a.text or "",
              f"task {tid(i['number'])}: {a.as_} reports done")
    print(f"reported; {supervisor(i['number']) or 'the user (supervisor vacant)'} "
          "closes or reopens")


def finish(i, kind, place, fields, body, message):
    """Write the closing event and move the task to `place`, as one commit."""
    dirty = git("status", "--porcelain", "--untracked-files=all", "--",
                str(i["dir"].relative_to(REC))).stdout.strip()
    need(not dirty, f"{i['dir'].relative_to(REC)} has uncommitted changes; commit them first "
         "(ptt record):\n" + dirty)
    evs = events(i["dir"])
    event = i["dir"] / f"{(evs[-1]['n'] if evs else 0) + 1:04d}-{kind}.md"
    fields = dict(fields, event=kind, date=record_time(),
                  **end_session(i["dir"], "closed" if kind == "close" else "cancelled"))
    text = "---\n" + "".join(f"{k}: {clean(v)}\n" for k, v in fields.items()) + "---\n"
    if body:
        text += "\n" + body.strip() + "\n"
    target = TASKS / place / i["dir"].name
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(event, "x") as f:
        f.write(text)
    waiting = []
    try:
        if kind == "close":
            for other in infos():
                if other.get("blocked_by") == [i["number"]]:
                    waiting.append(write_event(other["dir"], "ready-wait",
                                               dict(dependency=tid(i["number"]), ready_since=fields["date"])))
        os.rename(i["dir"], target)
    except BaseException:
        for path in [event, *waiting]:
            path.unlink(missing_ok=True)
        raise

    def undo():
        os.rename(target, i["dir"])
        (i["dir"] / event.name).unlink(missing_ok=True)
    record(message, add=[target, *waiting], remove=[i["dir"]], created=waiting, undo=undo,
           ending=target / event.name)


def not_root(i):
    need(i["number"] != ROOT, f"task {tid(ROOT)} is the root design; it is never done, "
         "closed, or cancelled (its holder leaves instead)")


def cmd_close(a):
    i = get(a.task)
    not_root(i)
    must_supervise(a.as_, i["number"])
    need(i["state"] == "held" and i["done"], f"task {tid(i['number'])} has no done report to accept")
    open_below = [x["number"] for x in infos() if x["number"].startswith(i["number"] + ".")
                  and x["state"] not in ("closed", "cancelled")]
    need(not open_below, "its subtasks are not closed: " + ", ".join(map(tid, open_below)))
    finish(i, "close", "done", dict(by=a.as_), "", f"task {tid(i['number'])}: closed by {a.as_}")
    print(f"task {tid(i['number'])} closed; {i['holder']} holds nothing now")


def cmd_reopen(a):
    i = get(a.task)
    not_root(i)
    must_supervise(a.as_, i["number"])
    need(i["state"] == "held" and i["done"], f"task {tid(i['number'])} has no done report to reopen")
    add_event(i["dir"], "reopen", dict(by=a.as_), a.reason,
              f"task {tid(i['number'])}: reopened by {a.as_}")
    print(f"task {tid(i['number'])} reopened; {i['holder']} continues")


def cmd_cancel(a):
    i = get(a.task)
    not_root(i)
    must_supervise(a.as_, i["number"])
    need(i["state"] in ("draft", "ready", "blocked"),
         f"task {tid(i['number'])} is {i['state']}" + (f" by {i['holder']}; free it first"
                                                if i["holder"] else ""))
    below = [x["number"] for x in infos() if x["number"].startswith(i["number"] + ".")
             and x["state"] not in ("closed", "cancelled")]
    need(not below, "its subtasks are not finished: " + ", ".join(map(tid, below)))
    dependents = [x["number"] for x in infos() if i["number"] in x["depends"]
                  and x["state"] not in ("closed", "cancelled")]
    need(not dependents, f"tasks {', '.join(map(tid, dependents))} depend on it; amend or cancel them first")
    finish(i, "cancel", "cancelled", dict(by=a.as_), a.reason,
           f"task {tid(i['number'])}: cancelled by {a.as_}")
    print(f"task {tid(i['number'])} cancelled")


def moved_merge_commit(number, subject, directory):
    match = re.match(rf"pr {number}: merged as ([0-9a-f]{{4,64}})\b", subject)
    if match:
        return match[1]
    decision = pr_tool()["decision"](directory, fields=message_fields) or {}
    return decision.get("merge_commit") or "unknown"


def merge_fields(directory, commit):
    return dict(request=directory.name[:6], request_dir=directory.name, merge_commit=commit)


def cmd_pr_move(a):
    number = a.request.lower().removeprefix("pr-").zfill(6)
    hits = sorted((REC / "pr" / "open").glob(f"{number}-*"))
    need(hits, f"request {number} is not in pr/open")
    src = hits[0]
    dirty = git("status", "--porcelain", "--untracked-files=all", "--",
                str(src.relative_to(REC))).stdout.strip()
    need(not dirty, f"{src.relative_to(REC)} has unrecorded changes; record them first:\n" + dirty)
    target = REC / "pr" / a.to / src.name
    target.parent.mkdir(parents=True, exist_ok=True)
    event = None
    header = src / "0001-request.md"
    if a.to == "merged" and header.is_file():
        task = front_matter(header)[0].get("task", "")
        if re.fullmatch(r"T\d{4}(?:\.\d+)*", task):
            directory = next((TASKS / "open").glob(f"{task}-*"), None)
            if directory:
                commit = moved_merge_commit(number, a.message, src)
                fields = merge_fields(src, commit)
                if commit == "unknown":
                    fields["notice_commit"] = request_merge(src)
                event = write_event(directory, "merge", fields)
    try:
        os.rename(src, target)
    except OSError:
        if event:
            event.unlink()
        raise
    record(a.message, add=[target, *([event] if event else [])], remove=[src],
           created=[event] if event else [], undo=lambda: os.rename(target, src))
    print(f"request {number} moved to pr/{a.to}")


@record_cache
def in_head(path):
    return git("cat-file", "-e", f"HEAD:{path.relative_to(REC)}", check=False).returncode == 0


def cmd_record(a):
    paths = []
    for x in a.paths:
        p = (Path.cwd() / x).resolve() if not Path(x).is_absolute() else Path(x).resolve()
        need(p == REC or REC in p.parents, f"{x} is outside the records repository")
        paths.append(p)
    need(paths, "name the paths to record")
    new_requests = set()
    for p in paths:
        r = p.relative_to(REC).parts
        if len(r) >= 3 and r[:2] == ("pr", "open") and not in_head(REC / "pr" / "open" / r[2]):
            new_requests.add(r[2])
        if len(r) < 3 or r[0] not in ("tasks", "pr") or r[1] not in PLACES + ("merged", "closed"):
            continue
        target = REC / r[0] / r[1] / r[2]
        if in_head(target):
            continue                  # an existing task or request: a normal write
        number = r[2].split("-")[0]
        moved = [d for d in (REC / r[0]).glob(f"*/{number}-*")
                 if d.is_dir() and d != target and in_head(d)]
        need(not moved, f"{p.relative_to(REC)}: {number} is now {moved[0].relative_to(REC)} "
             "(moved by a decision); write there instead, and remove this stray copy" if moved
             else "")
    stamped = check_record_paths(paths)
    originals = {}

    def undo():
        for path, original in originals.items():
            path.write_bytes(original)

    def prepare():
        for path, content in stamped.items():
            originals[path] = path.read_bytes()
            path.write_bytes(content)

    if not record(a.message, add=paths, undo=undo, prepare=prepare):
        print("nothing to record")
    if new_requests and not role_state("integrator")[0]:
        note(f"no session holds the integrator role: request {', '.join(sorted(new_requests))} "
             f"waits until one takes it ({skill('ptt-take integrator')}, in a fresh session)")


NOTE_HEADER = "---\nto: designer\n---"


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


def check_commit_widths(name, repo, base, head):
    for field, value in (("base", base), ("head", head)):
        need(re.fullmatch(r"(?:[a-fA-F0-9]{40}|[a-fA-F0-9]{64})", value),
             f"{name}: {field} must name a full commit SHA")
    checkout = repo_checkouts().get(repo)
    need(checkout, f"{name}: unknown repo {repo!r} in pr/repos")
    commits = f"{base}^{{commit}}..{head}^{{commit}}"
    result = subprocess.run(
        ["git", "-C", str(REC.parent / checkout), "log", "--no-patch", "--no-show-signature",
         "--encoding=UTF-8", "-z", "--format=%h%x0a%B", commits, "--"], capture_output=True)
    if result.returncode:
        die(f"{name}: cannot check commits in {repo}: {result.stderr.decode(errors='replace').strip()}")
    try:
        log = result.stdout.decode("utf-8")
    except UnicodeDecodeError:
        die(f"{name}: a commit message in {repo} cannot be read as UTF-8")
    errors = []
    for entry in log.split("\0"):
        if not entry:
            continue
        sha, _, message = entry.partition("\n")
        for number, line in enumerate(message.split("\n"), 1):
            limit = 72 if number == 1 else 100
            if len(line) > limit:
                errors.append(f"{sha} line {number}: {len(line)} characters (limit {limit})")
    if errors:
        die(f"{name}: commit message too wide in {base[:7]}..{head[:7]} "
            "(subject limit 72, body limit 100)\n" + "\n".join(errors))


def check_review_messages(directory, changes):
    """Check this write against the recorded round while holding the records lock."""
    recorded = {Path(f).name for f in git("ls-tree", "-r", "--name-only", "HEAD", "--",
                                           str(directory)).stdout.splitlines()}

    def read(name):
        if name in changes:
            return front_matter(REC / directory / name)
        return parse_front_matter(git("show", f"HEAD:{directory}/{name}").stdout)

    messages = sorted(name for name in recorded | changes if EVENT.fullmatch(name))
    if "0001-request.md" not in messages:
        return
    request, _ = read("0001-request.md")
    marked = request.get("review_flow") == "response"
    if "0001-request.md" in changes:
        need(not marked, "new requests go directly to a decision; omit review_flow: response")
    if marked:
        pr = pr_tool()
    last_number = max((name[:4] for name in recorded if EVENT.fullmatch(name)), default="0000")
    for index, name in enumerate(messages):
        if name not in changes:
            continue
        fields, body = read(name)
        kind = name[5:-3]
        if name == "0001-request.md" or (kind == "reply" and fields.get("head")):
            base = request.get("base", "")
            if kind == "reply":
                for earlier in reversed(messages[:index + 1]):
                    if earlier.endswith("-reply.md") and "base" in (reply := read(earlier)[0]):
                        base = reply["base"]
                        break
            check_commit_widths(name, request.get("repo", ""), base, fields.get("head", ""))
        if not marked:
            need("response" not in (kind, fields.get("kind")),
                 f"{name}: reviews go directly to the user's decision; no response is recorded")
            if fields.get("kind") in ("decision", "reply"):
                need(fields["kind"] == kind, f"{name}: the message kind must match the filename")
        if kind not in ("response", "decision", "reply"):
            continue
        previous = messages[index - 1]
        prior, prior_body = read(previous)
        need(name[:4] > last_number and name[:4] > previous[:4]
             and (index + 1 == len(messages) or messages[index + 1][:4] != name[:4]),
             f"{name}: message number already recorded or taken; reread the request")
        if not marked:
            need(fields.get("kind") == kind, f"{name}: expected kind: {kind}")
            if kind == "reply":
                need(previous in recorded and previous not in changes and prior.get("kind") == "decision"
                     and prior.get("decision") == "changes-requested",
                     f"{name}: a reply follows a recorded changes decision")
            else:
                need("condition" not in fields and "response" not in fields,
                     f"{name}: record a direct decision without condition or response")
                need(ACTOR and ACTOR == role_state("integrator")[0] == fields.get("recorded_by")
                     and fields.get("author") == "user", f"{name}: the integrator records the user's decision")
            continue
        if name.endswith("-reply.md"):
            if pr["conditional"](prior):
                die(f"{name}: the conditional decision still needs the author's response")
            if (prior.get("kind") == "response" and index >= 2
                    and pr["conditional"](read(messages[index - 2])[0])):
                need(prior.get("stance") == "agree", f"{name}: disputed comments still need a decision")
            continue
        if name.endswith("-response.md"):
            review_name, review, review_body = previous, prior, prior_body
            if pr["conditional"](prior) and index >= 2:
                review_name = messages[index - 2]
                review, review_body = read(review_name)
            need(review.get("kind") == "review" and review.get("recommendation") == "changes-requested",
                 f"{name}: only an unanswered changes-requested review takes a response")
            need(fields.get("kind") == "response" and fields.get("review") == review_name[:4]
                 and review.get("head") and fields.get("head") == review["head"],
                 f"{name}: name the current review number and reviewed head")
            writer = request.get("session")
            need(writer and fields.get("author") == "requester" and fields.get("session") == writer
                 and ACTOR == writer and body,
                 f"{name}: the request author must give a stance")
            stance = fields.get("stance", "").split()
            comments = pr["review_comments"](review_body)
            need(stance == ["agree"] or (stance and set(stance) <= comments.keys()
                 and len(stance) == len(set(stance))),
                 f"{name}: stance must be agree or distinct disputed IDs from the current review")
        elif "condition" in fields:
            need(pr["conditional"](fields) and fields.get("decision") == "changes-requested"
                 and prior.get("kind") == "review" and prior.get("recommendation") == "changes-requested"
                 and fields.get("review") == previous[:4] and prior.get("head")
                 and fields.get("head") == prior["head"] and fields.get("response") == "none",
                 f"{name}: a conditional decision must cite the unanswered changes-requested review and head")
            integrator = role_state("integrator")[0]
            need(integrator and ACTOR == integrator and fields.get("recorded_by") == integrator
                 and fields.get("author") == "user",
                 f"{name}: the integrator records the user's conditional decision")
        elif prior.get("kind") == "response":
            need(fields.get("response") == previous[:4], f"{name}: cite response {previous[:4]}")
        elif prior.get("kind") == "review" and prior.get("recommendation") == "changes-requested":
            need(fields.get("response") == "none",
                 f"{name}: say `response: none` when deciding without the author's response")


def check_record_paths(paths):
    """Validate the selected records and prepare timestamped file contents."""
    rel = [str(p.relative_to(REC)) for p in paths]
    entries = iter(git("status", "-z", "--porcelain", "--untracked-files=all", "--",
                       *rel).stdout.split("\0"))
    files = []
    sources = {}
    for e in entries:
        files.append(e[3:])
        if e[:1] in ("R", "C"):
            sources[e[3:]] = next(entries)    # validate the original note's author
    requests = {}
    stamped = {}
    for f in files:
        path = Path(f)
        if len(path.parts) != 4 or path.parts[0] != "pr" or not (REC / path).is_file():
            continue
        if path.parts[1] == "open":
            requests.setdefault(path.parent, set()).add(path.name)
        pr = pr_tool()
        if (path.parts[1] in pr["STATES"] and pr["REQUEST"].fullmatch(path.parent.name)
                and pr["MESSAGE"].fullmatch(path.name) and not in_head(REC / path)):
            need(not (REC / path).is_symlink(), f"{f}: a request message must be a regular file")
            stamped[REC / path] = stamped_request_message(REC / path)
    for directory, changes in requests.items():
        check_review_messages(directory, changes)
    places = {t[1]: t[0] for t in all_tasks(("open",))}
    known = {n for n, place in places.items() if place == "open"} | {"integrator"}
    for f in sorted(set(files)):
        parts = Path(f).parts
        if len(parts) != 3 or parts[:2] != ("handoff", "notes") or parts[2] == ".gitkeep" \
                or not (REC / f).is_file():
            continue
        need(not (REC / f).is_symlink(), f"{f}: a note must be a regular file")
        to = note_recipient(REC / f)
        if to in known:
            stamped[REC / f] = stamped_note(REC / f, sources.get(f, f))
            continue
        archived = archived_task(to) if to else None
        if archived:
            places[to] = archived[0]
        lines = (REC / f).read_text().splitlines()
        why = (f"`to: {front_matter(REC / f)[0]['to']}` names a task that is "
               f"{places[to]}, with no holder" if to in places else
               f"`to: {front_matter(REC / f)[0]['to']}` names neither designer, integrator, "
               "nor an open task" if to else
               "front matter without `to:`" if lines[:1] == ["---"] else
               "a `to:` line outside front matter" if any(re.match(r"\s*to\s*:", x) for x in lines)
               else "no front matter")
        die(f"{f}: {why}; nothing recorded. A note begins with front matter naming its "
            f"recipient (designer, integrator, or an open task's ID such as T0007):\n{NOTE_HEADER}")
    return stamped


def stamped_request_message(path):
    """Stamp only the new message's header, preserving its body and line endings."""
    content = path.read_bytes()
    lines = content.splitlines(keepends=True)
    newline = b"\r\n" if lines and lines[0].endswith(b"\r\n") else b"\n"
    date_line = b"date: " + record_time().encode() + newline
    if not lines or lines[0].rstrip(b"\r\n") != b"---":
        return b"---" + newline + date_line + b"---" + newline + content
    end = next((i for i in range(1, len(lines)) if lines[i].rstrip(b"\r\n") == b"---"), None)
    need(end is not None, f"{path.name}: request message front matter needs a closing ---")
    header = [line for line in lines[:end]
              if b":" not in line or line.partition(b":")[0].strip() != b"date"]
    return b"".join(header + [date_line] + lines[end:])


def stamped_note(path, source):
    """Validate the author against HEAD before preparing a changed note."""
    author = ACTOR or "user"
    previous = git("show", f"HEAD:{source}", check=False)
    if previous.returncode == 0:
        owner = parse_front_matter(previous.stdout)[0].get("from")
        if not owner:
            subject = git("--literal-pathspecs", "log", "-1", "--diff-filter=A", "--format=%s",
                          "--", source).stdout
            writers = re.findall(r"\bby ([A-Za-z0-9.-]+)", subject)
            owner = writers[-1] if writers else "user"
        need(owner == author, f"{source}: only its author {owner} may edit this note")
    lines = path.read_bytes().decode().splitlines(keepends=True)
    end = next((i for i in range(1, len(lines)) if lines[i].rstrip("\r\n") == "---"), None)
    need(end is not None, f"{source}: note front matter needs a closing ---")
    header = [lines[0]]
    for line in lines[1:end]:
        key, sep, value = line.partition(":")
        if sep and key.strip() == "from":
            need(value.strip() == author, f"{source}: from: must name the recording holder {author}")
        elif not sep or key.strip() != "updated":
            header.append(line)
    newline = "\r\n" if lines[0].endswith("\r\n") else "\n"
    header.extend([f"from: {author}{newline}", f"updated: {record_time()}{newline}"])
    return "".join(header + lines[end:]).encode()


def note(text):
    """A notice for the user, on standard error so that standard output stays
    what scripts read (a holder name, a path)."""
    print(f"note: {text}", file=sys.stderr)


def cmd_tasks(a):
    def waiting(i):
        if i["holder"] is None:
            return "waits for " + ", ".join(map(tid, i["blocked_by"])) if i.get("blocked_by") else ""
        return "leave asked" if i["leave_request"] else "done reported" if i["done"] else ""
    rows = [(tid(i["number"]), i["kind"], i["state"],
             i["holder"] or (f"({i['last_holder']})" if i["last_holder"] else "-"),
             waiting(i), i["slug"]) for i in infos(include_archived=a.all)
            if a.all or i["state"] not in ("closed", "cancelled")]
    loose = []
    roots = ("tasks", "roles") if a.all else ("tasks/open", "roles")
    for line in git("--no-optional-locks", "-c", "core.preloadIndex=false", "-c", "index.threads=1",
                    "status", "--porcelain", "--untracked-files=all", "--", *roots,
                    check=False).stdout.splitlines():
        loose += line[3:].split(" -> ")
    if loose:
        print("warning: uncommitted in the records repository (an interrupted command, or a "
              "write not yet recorded):")
        for path in loose:
            print(f"  {path}")
        print("  inspect with `git -C <records> status`; to keep the change, record these "
              "paths with `ptt record -m <message> <paths>`; to drop it, run "
              "`git -C <records> reset -q -- <paths>` and `git -C <records> checkout -- <paths>`, "
              "and delete what is untracked (see flows/tasks.md, Recovery)")
    if not rows:
        print("no tasks")
        return
    header = ("task", "kind", "state", "holder", "waiting", "name")
    w = [max(len(str(r[k])) for r in rows + [header]) for k in range(len(header))]
    for r in [header] + rows:
        print("  ".join(str(c).ljust(x) for c, x in zip(r, w)).rstrip())


def cmd_show(a):
    d = find_task(a.task)[2]
    for p in [d / "charter.md", d / "status.md"] + [e["path"] for e in events(d)]:
        if p.exists():
            print(f"\n==> {p.name} <==\n{p.read_text()}", end="")


def unseen(name, held, base, diff):
    """Count this holder's unseen items and report the oldest commit time."""
    times = []
    lines = news(name, held, base, times=times, diff=diff)
    if not lines:
        return "unseen none"
    oldest = min(times, default=None)
    return f"unseen {len(lines)}" + (f", oldest {ago(oldest)}" if oldest else "")


def cmd_nudges(a):
    if a.state:
        write_status_marker(git_dir() / "ptt-nudges", a.state + "\n")
    print(f"nudges {'on' if nudges_on() else 'off'}")


def cmd_who(a):
    print(f"{'nudges':11} {'on' if nudges_on() else 'off'}")

    head, marks = valid_marks(name for name, _, _ in holdings())
    diffs = holder_diffs(set(marks.values()), head)

    def state(name, held, d):
        session = session_name_of(d)
        return (f"  session {session}" if session else "") + "  " + unseen(name, held, marks.get(name), diffs.get(marks.get(name)))
    holder = role_state("integrator")[0]
    print(f"{'integrator':11} {holder or '(free)'}"
          + (state(holder, ("role", "integrator"), ROLES / "integrator") if holder else ""))
    root = get(ROOT)
    print(f"{'designer':11} {root['holder'] or '(free)'}"
          + (state(root["holder"], ("task", root), root["dir"]) if root["holder"] else ""))
    for i in infos():
        if i["holder"] and i["number"] != ROOT:
            print(f"task {tid(i['number']):10} {i['holder']}  ({i['kind']}, {i['slug']})"
                  + state(i["holder"], ("task", i), i["dir"]))


def cmd_whoami(a):
    if a.name == "all":
        for holder in status_holders(infos())[0]:
            print(f"{holder['name']}  {holder['task'] or holder['role']}  "
                  f"session {holder['session_name'] or 'unknown'}  unseen {holder['unseen']}")
        print("use `ptt status`")
        return
    # Ended tasks have no current binding. Avoid loading their histories for
    # a single identity lookup; the all-holders report also needs their news.
    tasks = [raw_info(task) for task in all_tasks(("open",))]
    sid = session_id()
    for identity, held, _ in live_holders(tasks):
        if identity["name"] == a.name or (not a.name and sid and identity["session_id"] == sid):
            a.name = identity["name"]
            break
    else:
        if a.name:
            print(f"{a.name} holds nothing; take a role or task with `ptt take`")
        else:
            print("this session holds nothing" + ("" if sid else
                  " that ptt can see (no session ID); name the holder: ptt whoami NAME"))
        return
    if held[0] == "role":
        print(f"{a.name}: {identity['role']}; supervisor: the user")
    else:
        i = held[1]
        sup = identity["supervisor"]
        if sup == "user" and i["number"] != ROOT:
            sup = "vacant (the user acts until it is taken)"
        print(f"{a.name}: {identity['kind']} task {identity['task']}-{identity['slug']}, level "
              f"{identity['level']}, generation {i['takes']}; supervisor {sup}")
        print(f"charter: {(i['dir'] / 'charter.md').relative_to(REC.parent)}")
    if identity["session_id"]:
        print("session: " + ("this one" if identity["session_id"] == sid else
                             f"another one; continue here with `ptt resume {a.name}`"))
    name = identity["session_name"]
    if name:
        print(f"session name: {name}")
        if identity["session_id"] == sid:
            print(rename_line(name))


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


def valid_marks(names):
    """Resolve all recorded marks together; a missing commit falls back to the take."""
    marks = {}
    takes = {}
    for name in names:
        for group, values in (("ptt-inbox", marks), ("ptt-inbox-base", takes)):
            path = git_dir() / group / name
            if path.is_file():
                value = path.read_text().strip()
                if value and "\n" not in value:
                    values[name] = value
    revisions = dict.fromkeys(["HEAD", *marks.values(), *takes.values()])
    result = git("cat-file", "--batch-check=%(objectname) %(objecttype)",
                 input="".join(f"{value}^{{commit}}\n" for value in revisions))
    resolved = {rev: line.split()[0] for rev, line in zip(revisions, result.stdout.splitlines())
                if line.endswith(" commit")}
    bases = {name: resolved[rev] for name, rev in takes.items() if rev in resolved}
    bases.update({name: resolved[rev] for name, rev in marks.items() if rev in resolved})
    return resolved.get("HEAD"), bases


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
def request_merge(d):
    """Use pr's merge lookup: an explicit decision SHA, else the local main branch."""
    pr = pr_tool()
    decision = pr["decision"](d, fields=message_fields) or {}
    if decision.get("merge_commit"):
        return decision["merge_commit"]
    repo = front_matter(d / "0001-request.md")[0].get("repo")
    try:
        checkout = repo_checkouts().get(repo)
    except (OSError, SystemExit):
        return "unknown"
    if not checkout:
        return "unknown"
    return pr["merge_commit"](REC.parent / checkout, pr["MAIN"][repo], d.name[:6], decision) or "unknown"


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


def end_order(entry):
    path = Path(entry["path"])
    number = () if path.parts[0] == "roles" else key(TASK_DIR.fullmatch(path.parent.name)[1])
    return number, path.name


def save_end_notice(entry):
    import json
    if entry["line"]:
        text = json.dumps(entry, sort_keys=True)
        for group, value in (("ptt-ended-holder", entry["name"]),
                             ("ptt-ended-session", entry["sessions"][-1])):
            if value:
                write_holder_or_task_marker(group, lookup_key(value), text)


def seed_end_notices():
    marker = git_dir() / "ptt-seeded-end-notices"
    if marker.exists():
        return
    by_event = {(e["path"].parent.name, e["path"].name): e for e in ended_holds()}
    if by_event:
        # First additions in ancestry order distinguish later holds even when
        # commit clocks tie or go backwards. Moving an immutable file is not a new end.
        history = git("log", "--reverse", "--topo-order", "--format=%H", "--name-only",
                      "--no-renames", "--diff-filter=A", "--", "tasks", "roles/integrator")
        for line in history.stdout.splitlines():
            if re.fullmatch(r"[a-f0-9]{40,64}", line):
                commit = line
            elif line.startswith(("tasks/", "roles/integrator/")):
                path = Path(line)
                event = by_event.pop((path.parent.name, path.name), None)
                if event:
                    save_end_notice(stored_end(event, commit))
    write_status_marker(marker, "1\n")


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


def seed_endings():
    marker = git_dir() / "ptt-seeded-endings"
    if marker.exists():
        return
    entries = []
    for end in ended_holds(include_own=True):
        if recent_end(end):
            rel = str(end["path"].relative_to(REC))
            commit = git("log", "-1", "--format=%H", "--", rel).stdout.strip()
            if commit:
                entries.append(stored_end(end, commit))
    write_ending_journal(entries)
    write_status_marker(marker, "1\n")


def inbox_mark_file(name):
    return git_dir() / "ptt-inbox" / name


def inbox_mark(name):
    """The records commit up to which NAME's inbox reported its ended holds, or None."""
    mark_file = inbox_mark_file(name)
    return mark_file.read_text().strip() if mark_file.exists() else None


def unseen_ends(ends):
    """The paths of ENDS whose notice the holder's inbox has not yet reported,
    read without moving a marker. The inbox moves the marker to the records
    head when it reports an end, so an end is reported once the marker's tree
    has its event file, in any place of its task (a later cancellation moves
    the file; event files never change). An uncommitted end and a holder's
    own leave (no notice) count as reported."""
    checks = {}
    for e in ends:
        if not e["line"]:
            continue
        rel = e["path"].relative_to(REC)
        mark = inbox_mark(e["name"])
        paths = [rel]
        if rel.parts[0] == "tasks":
            paths += [Path("tasks", place, rel.parent.name, rel.name) for place in PLACES
                      if place != rel.parts[1]]
        checks[e["path"]] = [f"{mark}:{path}" for path in paths] if mark else []
    specs = list(dict.fromkeys(spec for values in checks.values() for spec in values))
    present = set()
    if specs:
        found = git("cat-file", "--batch-check=%(objecttype)",
                    input="".join(spec + "\n" for spec in specs)).stdout.splitlines()
        present = {spec for spec, value in zip(specs, found) if value == "blob"}
    return {path for path, values in checks.items() if not present.intersection(values)}


def inbox_ended(name, quiet):
    """For a NAME that holds nothing, or the session last bound to a hold
    that ended: say once that it ended, and move the marker."""
    import json
    sid = session_id()
    value = name or sid
    if not value:
        return False
    group = "ptt-ended-holder" if name else "ptt-ended-session"
    try:
        end = json.loads((git_dir() / group / lookup_key(value)).read_text())
    except FileNotFoundError:
        return False
    end["path"] = REC / end["path"]
    mark_file = inbox_mark_file(end["name"])
    if unseen_ends([end]):
        line = (f"{end['line']} (records {end['commit'][:7]}): {end['name']} holds nothing now; "
                f"record nothing more as {end['name']}. This session may be cleared.")
        print(f"ptt inbox for {end['name']}: {line}" if quiet else line)
        if ended_rename(end):
            print(ended_rename(end))
    elif quiet:
        return True
    else:
        print(f"{end['line']}; {end['name']} holds nothing now")
    if sid == end["sessions"][-1]:
        mark_file.parent.mkdir(exist_ok=True)
        write_status_marker(mark_file, head_commit() + "\n")
    return True


def inbox_moved(quiet):
    """Tell a session, once, that its holder continues in another session."""
    sid = session_id()
    if not sid:
        return False
    for name, d, sessions in holdings():
        if sid in sessions[:-1] and sessions[-1] != sid:
            flag = git_dir() / "ptt-inbox" / f"moved-{sid}"
            if flag.exists():
                return False
            commit = git("log", "-1", "--format=%h", "--", str(d.relative_to(REC)),
                         check=False).stdout.strip()
            line = (f"{name} continues in another session (records {commit}): this session "
                    f"holds nothing now; record nothing more as {name}, and close it.")
            print(f"ptt inbox for {name}: {line}" if quiet else line)
            flag.parent.mkdir(exist_ok=True)
            write_status_marker(flag, commit + "\n")
            return True
    return False


def short_task(number):
    return "T" + ".".join(str(i) for i in key(number))


@record_cache
def open_requests():
    pr = pr_tool()
    result = []
    for state, directory in pr["requests"](REC / "pr", ("open",)):
        info, _ = request_summary(state, directory)
        if info:
            result.append((directory, info))
    return result


def merged_task_requests(tasks, requests):
    """Group merged request headers for held tasks with no open request."""
    open_tasks = {r["task"] for _, r in requests}
    eligible = {tid(i["number"]): [] for i in tasks
                if i["holder"] and tid(i["number"]) not in open_tasks}
    if eligible:
        for _, directory in pr_tool()["requests"](REC / "pr", ("merged",)):
            header = directory / "0001-request.md"
            if header.is_file():
                task = front_matter(header)[0].get("task")
                if task in eligible:
                    eligible[task].append(header)
    return eligible


def pending_done_merge(task, headers):
    """Find the last recorded merge or done by commit order, even after reopen."""
    done = next((e["path"] for e in reversed(events(task["dir"])) if e["kind"] == "done"), None)
    paths = [*headers, done] if done else headers
    # Stop at the first commit adding one of these records. A move into
    # pr/merged adds its header there when rename detection is disabled.
    record = git("--literal-pathspecs", "log", "-1", "--topo-order", "--no-renames",
                 "--diff-filter=A", "--format=%s", "--name-only", "-z", "--",
                 *(str(p.relative_to(REC)) for p in paths)).stdout
    if not record:
        return None
    subject, names = record.rstrip("\0").split("\0\n", 1)
    added = [REC / name for name in names.split("\0")]
    if done in added:
        return None
    header = added[0]
    number = header.parent.name[:6]
    return header, moved_merge_commit(number, subject, header.parent)


def seed_activity():
    marker = git_dir() / "ptt-seeded-activity"
    if marker.exists():
        return
    for task in infos():
        if task["place"] != "open":
            continue
        directory = task["dir"]
        # A prior installation may already have backfilled a merge event.
        # Importing history is not evidence that the task is active today.
        exclusions = [":(exclude)" + str(e["path"].relative_to(REC))
                      for e in events(directory) if e.get("seeded") == "yes" and e["kind"] in ("merge", "ready-wait")]
        stamp = git("log", "-1", "--format=%ct", "--", str(directory.relative_to(REC)),
                    *exclusions, check=False).stdout.strip()
        if stamp:
            write_holder_or_task_marker("ptt-task-write", directory.name, stamp)
    for name, _, _ in holdings():
        stamp = legacy_last_write(name)
        if stamp is not None:
            write_holder_or_task_marker("ptt-holder-write", name, stamp)
    write_status_marker(marker, "1\n")


def seed_inbox_bases():
    marker = git_dir() / "ptt-seeded-inbox-bases"
    if marker.exists():
        return
    for name, directory, _ in holdings():
        if (git_dir() / "ptt-inbox-base" / name).is_file():
            continue
        # A receipt is separate: its absence must still resolve to the take.
        take = next(e for e in reversed(events(directory)) if e["kind"] == "take")
        commit = git("log", "-1", "--format=%H", "--", str(take["path"].relative_to(REC))).stdout.strip()
        if commit:
            write_holder_or_task_marker("ptt-inbox-base", name, commit)
    write_status_marker(marker, "1\n")


def seed_ready_waits():
    marker = git_dir() / "ptt-seeded-ready-waits"
    if marker.exists():
        return
    tasks = infos(include_archived=True)
    closes = {i["number"]: i["close_event"] for i in tasks if i["close_event"]}
    for task in tasks:
        if task["state"] != "ready" or any("ready_since" in e for e in events(task["dir"])):
            continue
        path = ready_event(task["ready_changes"], closes)
        if path:
            stamp = record_since(path)
            add_event(task["dir"], "ready-wait", dict(ready_since=stamp or "unknown", seeded="yes"),
                      "", f"task {tid(task['number'])}: backfill ready wait", activity=False)
    write_status_marker(marker, "1\n")


def cmd_seed_live(a):
    """Backfill live task facts once, under the same records lock as writers."""
    archive = git_dir() / "ptt-seeded-archived-tasks"
    if not archive.exists():
        for _, _, directory in all_tasks(("done", "cancelled")):
            index_archived_task(directory)
        write_status_marker(archive, "1\n")
    migrated = git_dir() / "ptt-seeded-handovers"
    if not migrated.exists():
        handovers({name: sessions[-1] for name, _, sessions in holdings()}, clean=True, legacy=True)
        write_status_marker(migrated, "1\n")
    seed_activity()
    seed_inbox_bases()
    seed_ready_waits()
    seed_endings()
    seed_end_notices()
    seed_recorded_sessions()
    seed_pending_cleanup()
    marker = git_dir() / "ptt-seeded-task-merges"
    if marker.is_file():
        return
    tasks = [i for i in infos() if i["holder"]]
    merged = merged_task_requests(tasks, [])
    for task in tasks:
        headers = merged.get(tid(task["number"]), [])
        pending = pending_done_merge(task, headers) if headers else None
        if pending is None:
            continue
        header, commit = pending
        directory = header.parent
        if any(e["kind"] == "merge" and e.get("request_dir") == directory.name
               for e in events(task["dir"])):
            continue
        fields = dict(merge_fields(directory, commit), seeded="yes")
        add_event(task["dir"], "merge", fields, "",
                  f"task {tid(task['number'])}: backfill merged request {directory.name[:6]}", activity=False)
    write_status_marker(marker, "1\n")


def ready_event(changes, close_events):
    """First event of the current uninterrupted wait to be taken."""
    if not changes:
        return None
    dependencies = set().union(*changes.values())
    if not dependencies:
        return next(iter(changes))
    closes = {close_events[n]: n for n in dependencies if n in close_events}
    paths = [str(p.relative_to(REC)) for p in (*changes, *closes)]
    # Commit order decides readiness even when clocks tie or go backwards.
    history = git("log", "--reverse", "--topo-order", "--no-renames", "--diff-filter=A",
                  "--format=%x00", "--name-only", "--", *paths).stdout
    closed = set()
    required = None
    start = None
    for commit in history.split("\0"):
        files = commit.strip().splitlines()
        if not files:
            continue
        for name in files:
            path = REC / name
            if path in changes:
                required = changes[path]
            else:
                closed.add(closes[path])
        if required is None or not required <= closed:
            start = None
        elif start is None:
            start = path
    return start


def waiting_rows(tasks, requests):
    """Actionable steps. The event key matches the inbox item across directory moves."""
    now = time.time()
    by_number = {i["number"]: i["holder"] for i in tasks}
    integrator = role_state("integrator")[0]

    def row(item, step, actor, path=None, event=None, report=None, detail=None, review_detail=None):
        return dict(item=item, step=step, actor=actor, path=path, event=event,
                    report=report, detail=detail or f"{item}: {step}", review_detail=review_detail)

    for directory, r in requests:
        tag = f"PR {int(directory.name[:6])}"
        if re.fullmatch(r"T\d+(?:\.\d+)*", r["task"]):
            tag += f" ({short_task(r['task'][1:])})"
        actor = {"integrator": integrator or "integrator", "requester": r["requester"],
                 "user": "user"}.get(r["actor"]) or "unknown"
        yield row(tag, r["step"], actor, directory / r["message"],
                  ("pr", directory.name, r["message"]), review_detail=r["detail"])

    if integrator:
        step = inactive_step(integrator, last_write(integrator), now)
        if step:
            yield row("integrator", step, "user")
        # Older or imported role records may have a pending report for the user.
        for e in reversed(events(ROLES / "integrator", current_hold=True)):
            if e["kind"] == "take":
                break
            if e["kind"] in ("done", "leave-request"):
                kind = "done report" if e["kind"] == "done" else "leave request"
                yield row(f"integrator {kind}", "awaiting supervisor decision", "user", e["path"],
                          report=(integrator, kind))
                break

    open_task_requests = {r["task"] for _, r in requests}
    for i in tasks:
        number, holder, directory = i["number"], i["holder"], i["dir"].name
        tag = short_task(number)
        for kind, step, path in supervision_items(i, now):
            event = ("tasks", directory, path.name) if path else None
            yield row(f"{tag} {kind}", step, supervisor(number) or "user", path, event,
                      report=(holder, kind) if path else None)
        if i["state"] == "ready":
            yield row(tag, f"ready to take ({i['slug']})", "user",
                      i.get("ready_start"))
        if not holder:
            continue
        event = i.get("pending_merge")
        if event and tid(number) not in open_task_requests:
            request = event["request_dir"]
            item = f"{tag} (PR {int(event['request'])} merged as {event['merge_commit']})"
            yield row(item, "write the done report", holder, event["path"], ("pr", request, "0001-request.md"))
        for f in i["amended"]:
            detail = f"amended since your take: {f}; read it with `ptt show {tid(number)}`"
            yield row(f"{tag} amendment {int(f[:4])}", "awaiting adoption", holder, i["dir"] / f,
                      ("tasks", directory, f), detail=detail)

    notes = REC / "handoff/notes"
    files = sorted(p for p in notes.iterdir() if p.name != ".gitkeep" and p.is_file()) if notes.is_dir() else []
    for path in committed_fields(files):
        f = path.name
        to = note_recipient(path) or ROOT
        if to == "integrator":
            name, held = integrator, ("role", "integrator")
        else:
            name, held = by_number.get(to), ("task", {"number": to})
        if name and not note_for(f, name, held):
            continue
        actor = name or ("integrator" if to == "integrator" else tid(to))
        detail = (f"a note to you: handoff/notes/{f}{unaddressed(f)}; once read and "
                  "any outcome recorded where it belongs, delete it (rm, then ptt record)")
        yield row(f"note {f}", "read the note", actor, path, ("notes", "", f), detail=detail)


def holder_identity(name, held, task_holders):
    task = held[1] if held[0] == "task" else None
    if task:
        number = task["number"]
        d, sid = task["dir"], task["sessions"][-1]
        role = "designer" if number == ROOT else None
    else:
        role = held[1]
        d, sid = ROLES / role, role_info(role)[2][-1]
    return dict(name=name, role=role, task=tid(number) if task else None,
                kind=task["kind"] if task else role, slug=task["slug"] if task else role,
                level=level(number) if task else 0,
                supervisor=(supervisor(number, task_holders) or "user") if task else "user",
                session_id=sid, session_name=session_name_of(d))


def live_holders(tasks):
    task_holders = {i["number"]: i["holder"] for i in tasks}
    live = [(i["holder"], ("task", i), i["dir"]) for i in tasks if i["holder"]]
    integ = role_state("integrator")[0]
    if integ:
        live.insert(0, (integ, ("role", "integrator"), ROLES / "integrator"))
    for name, held, d in live:
        yield holder_identity(name, held, task_holders), held, d


def status_holders(tasks):
    holders, unread = [], {}
    live = list(live_holders(tasks))
    head, bases = valid_marks(h["name"] for h, _, _ in live) if live else (None, {})
    diffs = holder_diffs(set(bases.values()), head)
    for identity, held, d in live:
        name = identity["name"]
        items = set()
        identity["tool"] = session_tool(identity["session_id"])
        permitted = "any" if identity["role"] else held[1]["tool"]
        _, identity["resume"] = start_lines(f"ptt-resume {name}", name, permitted)
        base = bases.get(name)
        identity["unseen"] = len(news(name, held, base, items=items, diff=diffs.get(base)))
        holders.append(identity)
        unread[name] = items
    return holders, unread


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


def records_status():
    tasks, requests = infos(), open_requests()
    holders, unread = status_holders(tasks)
    marked = handovers({h["name"]: h["session_id"] for h in holders})
    for h in holders:
        stamp = marked.get(h["name"])
        h["handover"] = (dict(at=stamp.isoformat().replace("+00:00", "Z"), session_id=h["session_id"])
                         if stamp else None)
    by_name = {h["name"]: h for h in holders}
    rows = []
    waiting = list(waiting_rows(tasks, requests))
    paths = {r["path"] for r in waiting if r["path"]}
    fields = committed_fields(sorted(paths))
    since = {path: record_since(path, fields.get(path, {})) for path in paths}
    for r in waiting:
        path = r["path"]
        actor, event = r["actor"], r["event"]
        seen = event not in unread[actor] if actor in unread and event else None
        carry = carry_command = None
        if seen is False:
            h = by_name[actor]
            tool = h["tool"]
            carry = carry_line(actor, h["session_name"], tool)
            carry_command = dict(tool=tool, text=INBOX_COMMANDS.get(tool))
        rows.append(dict(item=r["item"], step=r["step"], actor=actor, seen=seen,
                         since=since.get(path), carry=carry, carry_command=carry_command,
                         detail=r["review_detail"]))
    rows.sort(key=lambda r: (r["actor"] != "user", r["actor"]))

    takeable = []
    for i in tasks:
        if i["state"] == "ready":
            what = "designer" if i["number"] == ROOT else short_task(i["number"])[1:]
            takeable.append(take_offer(what, holder_name(i), i["tool"]))
    integ, generation = role_state("integrator")
    if not integ:
        takeable.append(take_offer("integrator", role_name("integrator", generation + 1), "any"))
    ended = []
    for e in sorted(journal_entries(), key=end_order):
        if recent_end(e):
            e["path"] = REC / e["path"]
            ended.append((e, dict(holder=e["name"], end=e["end"], date=end_day(e["date"]),
                                  session_name=e["session_name"],
                                  ended_session_name=e["ended_session_name"])))
    unseen = unseen_ends([e for e, _ in ended])
    for e, entry in ended:
        entry["seen"], entry["carry_command"] = e["path"] not in unseen, None
        if not entry["seen"] and e["sessions"][-1]:
            tool = session_tool(e["sessions"][-1], e["tool"])
            entry["carry_command"] = dict(tool=tool, text=INBOX_COMMANDS.get(tool))
    ended = [entry for _, entry in ended]
    return dict(format=2, nudges=nudges_on(), rows=rows, holders=holders, ended=ended,
                tasks=[dict(id=tid(i["number"]), slug=i["slug"], state=i["state"],
                            holder=i["holder"], depends=list(map(tid, i["depends"])),
                            blocked_by=list(map(tid, i.get("blocked_by", [])))) for i in tasks if i["place"] == "open"],
                takeable=takeable, requests=[dict(number=int(d.name[:6]), title=r["title"],
                    task=r["task"], repo=r["repo"], step=r["step"], kind=r["kind"],
                    author=r["author"], requester=r["requester"], writer=r["writer"],
                    since=since[d / r["message"]])
                    for d, r in requests])


def project_status(cleanup=False):
    if not cleanup or not (REC.parent / "test-runs").is_dir():
        return records_status()
    tool = sibling("test-run")
    with ThreadPoolExecutor(max_workers=1) as pool:
        inventory = pool.submit(tool["cleanup_by_holder"], globals())
        state = records_status()
        counts = inventory.result()
        cleanup = []
        for owner, count in sorted(counts.items()):
            noun = "run record" if count == 1 else "run records"
            cleanup.append(dict(item=f"{owner} has {count} {noun} to clean up",
                                step="waits on the user's decision", actor="user",
                                seen=None, since=None, carry=None, carry_command=None,
                                detail=dict(holder=owner, count=count)))
    state["rows"] = cleanup + state["rows"]
    return state


def wait_duration(since, now):
    if since is None:
        return ""
    start = datetime.strptime(since, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    minutes = max(0, int(now - start.timestamp()) // 60)
    if minutes >= 1440:
        return f" for {minutes // 1440}d"
    if minutes >= 60:
        return f" for {minutes // 60}h"
    return f" for {minutes}m"


def decision_line(detail):
    required = ", ".join(detail["required"]) or "none"
    summary = f"review {detail['review']}, {detail['recommendation']}, required: {required}"
    if "author" not in detail:
        return summary
    stance = {"none": "no response yet", "unknown": "stance unknown",
              "agrees": "author agrees", "disputes": "author disputes"}[detail["author"]]
    if detail["disputed"]:
        stance += " " + ", ".join(detail["disputed"])
    return f"{summary}, {stance}"


def cmd_status(a):
    import json
    state = project_status(getattr(a, "cleanup", False))
    if a.json:
        # Include both stance fields on direct decisions as well.
        for row in state["rows"]:
            detail = row["detail"]
            if detail and "review" in detail and "author" not in detail:
                detail.update(author="none", disputed=[])
        state["status_token_path"] = str(status_token_path())
        print(json.dumps(state, ensure_ascii=False))
        return
    print("Waiting on the user")
    if not any(r["actor"] == "user" for r in state["rows"]):
        print("  none")
    now = time.time()
    actor = "user"
    for r in state["rows"]:
        if r["actor"] != actor:
            actor = r["actor"]
            print(f"Waiting on {actor}")
        seen = {True: "seen", False: "unseen", None: "no read receipt"}[r["seen"]]
        print(f"  {r['item']}: {r['step']} ({seen}){wait_duration(r['since'], now)}")
        if r["detail"] and "review" in r["detail"]:
            print(f"    {decision_line(r['detail'])}")
        if r["carry"]:
            print(f"    {r['carry']}")
    print("Flow")
    handover_labels = {}
    for h in state["holders"]:
        handover_labels[h["name"]] = "handover " + h["handover"]["at"] if h["handover"] else "no handover"
        if h["role"] == "integrator":
            print(f"  integrator: {h['name']} ({handover_labels[h['name']]})")
    for i in state["tasks"]:
        if i["state"] in ("closed", "cancelled"):
            continue
        detail = i["holder"] or ", ".join(short_task(dep[1:]) for dep in i["blocked_by"])
        if i["holder"]:
            detail += ", " + handover_labels[i["holder"]]
        print(f"  {short_task(i['id'][1:])} {i['slug']}: {i['state']}"
              + (f" ({detail})" if detail else ""))
    for offer in state["takeable"]:
        print(f"  Take {offer['take']} as {offer['holder']} in {REC.parent}:")
        for label, command in offer["start"].items():
            print(f"    {label}: {command}")


def cmd_inbox(a):
    name = a.name or bound_here()
    if not name:
        if inbox_moved(a.quiet):
            return
        if not inbox_ended(None, a.quiet) and not a.quiet:
            print("this session holds nothing" + ("" if session_id() else
                  " that ptt can see (no session ID); name the holder: ptt inbox NAME"))
        return
    held = held_by(name)
    if not held:
        if not inbox_ended(name, a.quiet) and not a.quiet:
            print(f"{name} holds nothing")
        return
    head, bases = valid_marks([name])
    base = bases.get(name)
    new = news(name, held, base, diff=holder_diffs({base}, head)[base])
    if a.quiet:
        if new:
            print(f"ptt inbox for {name} (new in the records since it last looked):")
            for line in new:
                print(f"- {line}")
    else:
        print(f"{name}, new since you last looked:" if new else f"{name}: nothing new")
        for line in new:
            print(f"- {line}")
        for row in waiting_rows(infos(), open_requests()):
            if row["actor"] == name:
                print(f"waits on you: {row['detail']}")
            elif row["report"] and row["report"][0] == name:
                report = "request to leave" if row["report"][1] == "leave request" else "done report"
                print(f"your {report} waits on {row['actor']}")
    if session_id() and bound_here() != name:
        if new and not a.quiet:
            print(f"this session is not bound to {name}: these items stay new "
                  f"for {name}'s own session")
        return
    mark = inbox_mark_file(name)
    mark.parent.mkdir(exist_ok=True)
    write_status_marker(mark, head + "\n")


MUTATING = {"take", "resume", "leave", "approve-leave", "free", "mktask", "ready", "amend", "adopt",
            "done", "close", "reopen", "cancel", "record", "pr-move", "seed-live"}


def check_format(include_archived=False):
    """Refuse records this ptt would misread rather than silently ignore them."""
    places = PLACES if include_archived else ("open",)
    old = [d for place in places for d in sorted((TASKS / place).glob("[0-9]*-*"))
           if d.is_dir()]
    need(not old, f"{old[0].relative_to(REC) if old else ''}: a task directory in an earlier "
         "Partitur format (no T prefix); rename each to T<number>-<slug> and write its "
         "`depends:` as T IDs, then record the change")
    roles = [e for e in (ROLES / "designer").glob("[0-9][0-9][0-9][0-9]-*.md")]
    need(not roles, "roles/designer/ holds designer role records of an earlier Partitur "
         "format; the designer is now the holder of task T0000. Move them out of the "
         "records' tasks and roles (for example to an archive directory), then record the "
         "change")
    need(any(n == ROOT for _, n, _ in all_tasks(("open",))),
         f"the root design task T{ROOT} (tasks/open/T{ROOT}-design/) is missing; "
         "run Partitur's install for this project")


def main():
    import io
    from contextlib import redirect_stdout
    if sys.argv[1:2] == ["inbox"] and "--quiet" in sys.argv:
        out, failed = io.StringIO(), False
        try:                      # a prompt hook: never fail, never print an error
            sys.stderr = open(os.devnull, "w")
            with redirect_stdout(out):
                run_main()
        except BaseException:
            failed = True
        if HOOK.get("format") == "agy":
            print("{}" if failed else hook_answer(out.getvalue()))
        else:
            sys.stdout.write(out.getvalue())
        sys.exit(0)
    run_main()


def run_main():
    global ACTOR, STATUS_CHANGED
    ap = argparse.ArgumentParser(prog="ptt", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, *positional, as_=False, **options):
        p = sub.add_parser(name)
        for x in positional:
            p.add_argument(x)
        if as_:
            p.add_argument("--as", dest="as_", required=True)
        for opt, kw in options.items():
            p.add_argument("--" + opt, **kw)
        return p
    add("seed-live")
    add("who")
    add("status", json=dict(action="store_true"), cleanup=dict(action="store_true"))
    add("nudges")
    sub.choices["nudges"].add_argument("state", nargs="?", choices=("on", "off"))
    add("whoami")
    sub.choices["whoami"].add_argument("name", nargs="?")
    add("tasks", all=dict(action="store_true"))
    add("inbox", quiet=dict(action="store_true"), hook=dict(action="store_true"))
    add("unlock", force=dict(action="store_true"))
    add("handover", check=dict(action="store_true"))
    sub.choices["handover"].add_argument("name", nargs="?")
    sub.choices["inbox"].add_argument("name", nargs="?")
    add("show", "task")
    add("take", "what")
    add("resume")
    sub.choices["resume"].add_argument("name", nargs="?")
    add("leave", "name", status=dict())
    add("approve-leave", "task", as_=True)
    add("free", "what", as_=True, reason=dict(required=True), force=dict(action="store_true"))
    add("mktask", "slug", as_=True, kind=dict(default="track"), depends=dict(),
        tool=dict(choices=TOOL_CHOICES))
    add("ready", "task", as_=True)
    add("amend", "task", as_=True, text=dict(required=True), depends=dict(),
        tool=dict(choices=TOOL_CHOICES))
    add("adopt", "task", "numbers", as_=True, text=dict())
    add("done", "task", as_=True, requests=dict(), text=dict())
    add("close", "task", as_=True)
    add("reopen", "task", as_=True, reason=dict(required=True))
    add("cancel", "task", as_=True, reason=dict(required=True))
    p = sub.add_parser("pr-move")
    p.add_argument("request")
    p.add_argument("to", choices=("merged", "closed"))
    p.add_argument("-m", "--message", required=True)
    p.add_argument("--as", dest="as_", help="the writer's holder name, added to the message")
    p = sub.add_parser("record")
    p.add_argument("-m", "--message", required=True)
    p.add_argument("--as", dest="as_", help="the writer's holder name, added to the message")
    p.add_argument("paths", nargs="+")
    a = ap.parse_args()
    if a.cmd == "inbox" and a.hook:
        sid = read_hook_session()
        if HOOK.get("skip"):
            return
        os.environ["PTT_SESSION_ID"] = os.environ.get("PTT_SESSION_ID") or sid
    if a.cmd in ("record", "pr-move") and a.as_:
        a.message += f" (by {a.as_})"
    need((REC / ".git").exists(), f"{REC} is not the records repository (no .git)")
    git_dir()  # Validate the checkout before accessing any records or markers.
    run = globals()["cmd_" + a.cmd.replace("-", "_")]
    writing = a.cmd in MUTATING or (a.cmd == "handover" and not a.check)
    with lock() if writing else nullcontext():
        clear_record_caches()
        check_format(include_archived=a.cmd == "seed-live" or (a.cmd == "tasks" and a.all))
        if a.cmd in MUTATING:
            actor = a.name if a.cmd in ("leave", "resume") else getattr(a, "as_", None)
            if a.cmd not in ("take", "resume"):
                check_session(None if actor == "user" else actor)
            ACTOR = actor or bound_here()
        STATUS_CHANGED = False
        try:
            run(a)
        finally:
            if STATUS_CHANGED:
                replace_text(status_token_path(), os.urandom(16).hex() + "\n")


if __name__ == "__main__":
    main()
