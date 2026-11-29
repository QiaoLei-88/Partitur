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
             [--tool claude|codex|agy|any] [--requests N (required for a worker)]
                                   designer: create a draft task; prints its charter path
  ptt ready TASK --as NAME         designer: release a completed draft for taking
  ptt amend TASK --as NAME --text TEXT [--depends TASK,TASK] [--tool claude|codex|agy|any]
             [--requests N (worker only)]
                                   designer: amend a released charter
  ptt adopt TASK N[,N] --as NAME [--text TEXT]
                                   holder: adopt the named amendment event numbers
  ptt done TASK --as NAME [--requests N,N] [--text TEXT]
                                   holder: report the task's acceptance met
  ptt close TASK --as NAME         supervisor: accept the report; the hold ends
  ptt reopen TASK --as NAME --reason TEXT   supervisor: reject the report
  ptt cancel TASK --as NAME --reason TEXT   supervisor: cancel a task nobody holds
  ptt seed-live                    install --update backfills live task records and holder markers
  ptt pr-settle merged|closed N -m MESSAGE [--merge-commit SHA] [--as NAME]
                                   integrator: record a decided request as merged or closed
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
import os
import sys
from contextlib import nullcontext
from pathlib import Path

LIB = Path(__file__).resolve().parent         # bin/lib/, beside the commands


def _load_command_groups():
    # Callers can load ptt by filename without putting its library on sys.path.
    # Keep the loader's ordinary import from leaving bytecode among the records.
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(LIB))
    try:
        from partitur_loader import code
    finally:
        sys.path.pop(0)
        sys.dont_write_bytecode = previous

    # Each invocation owns one module namespace. The installer redirects REC,
    # TASKS and ROLES on that module, and writers publish through STATUS_CHANGED.
    # Compile/cache each source independently, loading shared decorators first.
    for group in ("core", "holding", "tasks", "requests", "record", "reading", "seed"):
        exec(code(str(LIB / f"ptt_{group}.py")), globals())


_load_command_groups()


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


MUTATING = {"take", "resume", "leave", "approve-leave", "free", "mktask", "ready", "amend", "adopt",
            "done", "close", "reopen", "cancel", "record", "pr-settle", "seed-live"}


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
        tool=dict(choices=TOOL_CHOICES), requests=dict(type=int))
    add("ready", "task", as_=True)
    add("amend", "task", as_=True, text=dict(required=True), depends=dict(),
        tool=dict(choices=TOOL_CHOICES), requests=dict(type=int))
    add("adopt", "task", "numbers", as_=True, text=dict())
    add("done", "task", as_=True, requests=dict(), text=dict())
    add("close", "task", as_=True)
    add("reopen", "task", as_=True, reason=dict(required=True))
    add("cancel", "task", as_=True, reason=dict(required=True))
    # Only an explicit legacy invocation gets the old usage and argument order.
    if sys.argv[1:2] == ["pr-move"]:
        p = sub.add_parser("pr-move")
        p.add_argument("request")
        p.add_argument("to", choices=("merged", "closed"))
        p.set_defaults(cmd="pr-settle")
    else:
        p = sub.add_parser("pr-settle")
        p.add_argument("to", choices=("merged", "closed"))
        p.add_argument("request")
    p.add_argument("--merge-commit", metavar="SHA", help="merge commit if absent from the message and decision")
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
    if a.cmd in ("record", "pr-settle") and a.as_:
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
