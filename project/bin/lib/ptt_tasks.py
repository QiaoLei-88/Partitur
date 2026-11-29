# Creating, amending and settling tasks.

import os
import re
from datetime import date


KINDS = ("track", "worker", "design")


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


def check_requests(kind, value):
    if kind == "worker":
        need(request_count(value) is not None,
             "a worker task requires a planned request count of at least 1 (--requests N)")
    else:
        need(value is None, "--requests is only for worker tasks")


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
    check_requests(a.kind, a.requests)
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
            + (f"requests: {a.requests}\n" if a.requests is not None else "")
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
    check_requests(i["kind"], front_matter(i["dir"] / "charter.md")[0].get("requests"))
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
    if a.requests is not None:
        check_requests(i["kind"], a.requests)
        fields["requests"] = a.requests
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
    owned = sibling("test-run")["owned_inventory"](a.as_)
    candidates = [str(target.path) for run in owned for target in run.targets]
    if candidates:
        die(f"settle cleanup candidates from your runs before reporting done "
            f"(test-run gc --as {a.as_}):\n" + "\n".join(candidates))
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
