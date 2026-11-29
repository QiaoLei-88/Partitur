# Rebuilding live records from earlier project history.

import re
from pathlib import Path


def seed_recorded_sessions():
    marker = git_dir() / "ptt-seeded-session-names"
    if marker.exists():
        return
    dirs = [ROLES / "integrator", *(d for _, _, d in all_tasks())]
    for directory in dirs:
        for event in events(directory):
            save_session_fields(event)
    write_status_marker(marker, "1\n")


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


@record_cache
def legacy_last_write(name):
    """Historical attribution for the one-time upgrade."""
    out = git("log", "-1", "--format=%ct", "-E", "--grep", write_pattern(name), check=False).stdout.strip()
    return int(out) if out else None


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


def merged_task_requests(tasks):
    """Group historical merge headers for the open tasks being upgraded."""
    eligible = {tid(i["number"]): [] for i in tasks}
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
    return header, moved_merge_commit(number, subject, header.parent) or "unknown"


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
    marker = git_dir() / "ptt-seeded-task-merges-v3"
    if marker.is_file():
        return
    tasks = infos()
    merged = merged_task_requests(tasks)
    for task in tasks:
        headers = merged.get(tid(task["number"]), [])
        pending = pending_done_merge(task, headers) if headers else None
        count = task["requests_merged"]
        if pending:
            header, commit = pending
            directory = header.parent
            if not any(e["kind"] == "merge" and e.get("request_dir") == directory.name
                       for e in events(task["dir"])):
                fields = dict(merge_fields(directory, commit), seeded="yes")
                add_event(task["dir"], "merge", fields, "",
                          f"task {tid(task['number'])}: backfill merged request {directory.name[:6]}",
                          activity=False)
                count += 1
        # Older releases only seeded the last pending merge. Preserve its wait
        # and count earlier requests without scanning the archive on status reads.
        if count < len(headers):
            add_event(task["dir"], "merge-count", dict(total=len(headers)), "",
                      f"task {tid(task['number'])}: backfill historical request count", activity=False)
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
