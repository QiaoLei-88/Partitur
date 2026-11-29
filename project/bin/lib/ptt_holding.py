# Taking, resuming, handing over and leaving a role or task.

import os
import re
import subprocess
import sys
import time
from pathlib import Path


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


def hash_windows(sid):
    """The candidate hashes of session ID `sid`, in order: six digits of
    its last group of twelve (random in UUIDv4 and v7), the last six first,
    each next one a digit towards the start; then longer ones."""
    m = UUID.fullmatch(sid.lower())
    group = m.group(1) if m else re.sub(r"[^a-z0-9]", "", sid.lower())[-12:]
    out = [group[i:i + 6] for i in range(len(group) - 6, -1, -1)]
    out += [group[-n:] for n in range(7, len(group) + 1)]
    return out or [group]


def new_session_name(holder, sid):
    """The name for session `sid` of `holder`, unique in the records; the
    caller holds the lock."""
    prefix = f"{project_code()}-{holder_code(holder)}"
    for h in hash_windows(sid):
        if not name_reserved(f"{prefix}-{h}", sid):
            return f"{prefix}-{h}"
    die(f"no unique session name for {holder} from session ID {sid}")


def offer_role(role):
    """The take lines for `role`, now free."""
    take_lines(role, role_name(role, role_state(role)[1] + 1))


def show_binding(holder, name, task=None):
    """Keep binding and request hints on stderr for callers reading the holder name."""
    if name:
        print(f"session name: {name}\n{rename_line(name)}", file=sys.stderr)
    if task is None:
        print(f"requests: {REC.name}/bin/pr list; read one with `pr show N`", file=sys.stderr)
    else:
        numbers = [int(d.name[:6]) for d, r in open_requests()
                   if r["task"] == task or r["requester"] == holder]
        if numbers:
            print("requests: " + ", ".join(f"pr show {n}" for n in numbers), file=sys.stderr)


def unclear(tasks):
    now = time.time()
    return [f"task {tid(i['number'])}: {step}" for i in tasks
            for _, step, _ in supervision_items(i, now)]


def must_be_clear(name, tasks=None):
    lines = unclear(subtree(name) if tasks is None else tasks)
    if lines:
        die(f"{name}: something below is unclear; settle it first: " + "; ".join(lines))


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
    task = None if d.parent == ROLES else tid(TASK_DIR.match(d.name).group(1))
    what = f"task {task}" if task else f"role {d.name}"
    if sid and sessions[-1] == sid:
        print(f"this session is already {a.name}")
        named = session_name_of(d)
        if not named:             # bound before session names existed
            named = new_session_name(a.name, sid)
            add_event(d, "resume", dict(by=a.name, session_id=sid, session_name=named,
                                        **session_tool_field()), "",
                      f"{what}: {a.name} names its session")
        show_binding(a.name, named, task)
        return
    fields = dict(by=a.name, **bind(a.name))
    add_event(d, "resume", fields, "", f"{what}: {a.name} continues in a new session")
    remove_handover(handover_dir() / a.name)
    print(f"this session is {a.name}")
    show_binding(a.name, fields.get("session_name"), task)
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
        show_binding(name, fields.get("session_name"))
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
    show_binding(name, fields.get("session_name"), tid(i["number"]))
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
