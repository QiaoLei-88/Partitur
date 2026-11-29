# Listing tasks and holders, reading inboxes and reporting project status.

import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path


def level(number):
    return 0 if number == ROOT else len(number.split("."))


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


def end_order(entry):
    path = Path(entry["path"])
    number = () if path.parts[0] == "roles" else key(TASK_DIR.fullmatch(path.parent.name)[1])
    return number, path.name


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


def worker_request_step(task):
    if task["kind"] != "worker" or task["done"] or task["leave_request"]:
        return None
    merged, planned = task["requests_merged"], task["requests_planned"]
    if merged and not task.get("pending_merge"):
        return None  # A done report already settled the latest merge.
    if planned is None:
        return "submit the next request or write the done report"
    if merged < planned:
        return f"submit request {merged + 1} of {planned}"
    return "write the done report"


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
        step = worker_request_step(i)
        if step and tid(number) not in open_task_requests:
            event = i.get("pending_merge")
            if event:
                item = f"{tag} (PR {int(event['request'])} merged as {event['merge_commit']})"
                yield row(item, step, holder, event["path"], ("pr", event["request_dir"], "0001-request.md"))
            else:
                yield row(tag, step, holder)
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


def records_status():
    tasks, requests = infos(), open_requests()
    holders, unread = status_holders(tasks)
    marked = handovers({h["name"]: h["session_id"] for h in holders})
    for h in holders:
        stamp = marked.get(h["name"])
        h["handover"] = (dict(at=stamp.isoformat().replace("+00:00", "Z"), session_id=h["session_id"],
                              rename=handover_rename(h["session_name"]))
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
                            requests_planned=i["requests_planned"], requests_merged=i["requests_merged"],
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
