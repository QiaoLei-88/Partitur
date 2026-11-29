# Settling review requests.

import os
import re


def cmd_pr_settle(a):
    number = a.request.lower().removeprefix("pr-").zfill(6)
    hits = sorted((REC / "pr" / "open").glob(f"{number}-*"))
    need(hits, f"request {number} is not in pr/open")
    src = hits[0]
    dirty = git("status", "--porcelain", "--untracked-files=all", "--",
                str(src.relative_to(REC))).stdout.strip()
    need(not dirty, f"{src.relative_to(REC)} has unrecorded changes; record them first:\n" + dirty)
    if a.to == "merged":
        commit = moved_merge_commit(number, a.message, src) or a.merge_commit
        need(commit and re.fullmatch(r"[0-9a-fA-F]{4,64}", commit),
             "a merge commit SHA is required in the move message, decision, or --merge-commit")
    target = REC / "pr" / a.to / src.name
    target.parent.mkdir(parents=True, exist_ok=True)
    event = None
    header = src / "0001-request.md"
    if a.to == "merged" and header.is_file():
        task = front_matter(header)[0].get("task", "")
        if re.fullmatch(r"T\d{4}(?:\.\d+)*", task):
            directory = next((TASKS / "open").glob(f"{task}-*"), None)
            if directory:
                event = write_event(directory, "merge", merge_fields(src, commit))
    try:
        os.rename(src, target)
    except OSError:
        if event:
            event.unlink()
        raise
    record(a.message, add=[target, *([event] if event else [])], remove=[src],
           created=[event] if event else [], undo=lambda: os.rename(target, src))
    print(f"request {number} moved to pr/{a.to}")
