# Checking and recording user-supplied paths.

import re
import subprocess
from functools import lru_cache
from pathlib import Path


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


def check_commit_messages(name, repo, base, head):
    full_sha = r"(?:[a-fA-F0-9]{40}|[a-fA-F0-9]{64})"
    for field, value in (("base", base), ("head", head)):
        need(re.fullmatch(full_sha, value),
             f"{name}: {field} must name a full commit SHA")
    checkout = repo_checkouts().get(repo)
    need(checkout, f"{name}: unknown repo {repo!r} in pr/repos")
    git_cmd = ["git", "-C", str(REC.parent / checkout)]

    @lru_cache(maxsize=None)
    def short_sha(sha):
        # A full hex string alone passes rev-parse even if the object is absent.
        resolved = subprocess.run([*git_cmd, "rev-parse", "--short", f"{sha}^{{object}}"],
                                  capture_output=True)
        return resolved.stdout.decode("ascii").strip() if resolved.returncode == 0 else sha

    commits = f"{base}^{{commit}}..{head}^{{commit}}"
    result = subprocess.run(
        [*git_cmd, "log", "--no-patch", "--no-show-signature",
         "--encoding=UTF-8", "-z", "--format=%H %P%x0a%B%x00%b", commits, "--"], capture_output=True)
    if result.returncode:
        detail = result.stderr.decode(errors="replace").strip()
        detail = re.sub(rf"\b{full_sha}\b", lambda match: short_sha(match[0]), detail)
        die(f"{name}: cannot check commits in {repo}: {detail}")
    try:
        log = result.stdout.decode("utf-8")
    except UnicodeDecodeError:
        die(f"{name}: a commit message in {repo} cannot be read as UTF-8")
    missing_bodies = []
    wide_lines = []
    fields = iter(log.split("\0"))
    for entry, body in zip(fields, fields):
        header, _, message = entry.partition("\n")
        sha, *parents = header.split()
        lines = message.split("\n")
        if len(parents) < 2 and not body.strip():
            missing_bodies.append(short_sha(sha))
        for number, line in enumerate(lines, 1):
            limit = 72 if number == 1 else 100
            if len(line) > limit:
                wide_lines.append(f"{short_sha(sha)} line {number}: {len(line)} characters (limit {limit})")
    errors = []
    if wide_lines:
        errors.append(f"commit message too wide in {short_sha(base)}..{short_sha(head)} "
                      "(subject limit 72, body limit 100)\n" + "\n".join(wide_lines))
    if missing_bodies:
        errors.append("missing commit message body: " + ", ".join(missing_bodies))
    if errors:
        die(f"{name}: " + "\n".join(errors))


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
            check_commit_messages(name, request.get("repo", ""), base, fields.get("head", ""))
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
