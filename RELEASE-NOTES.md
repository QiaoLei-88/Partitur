# Release notes

## Unreleased

## v0.2 (2026-12-01)

- A review checks each invariant a request states and its search for the
  pattern; a missed case or site is a required comment.

- A request states, per change, the invariant it relies on and where else
  the pattern occurs, with the search used; a reply does so for its commits.

- The rules block says when a change or proposal is right: its reasoning
  holds for every case it admits; observed cases are evidence, not proof (E11).

- Request and reply errors use the code repository's Git abbreviations
  for both the commit range and the listed commits. Unresolved SHAs print in full.

- Give each non-merge commit a body explaining its intent and effect.
  Requests and replies pinning a head now list and refuse commits missing a body.

- Review decisions in status JSON now include the integer request number
  in `rows[].detail.request`.

- Handover appends `-handed` to the full recorded session name. Panels can
  use the same command from `holders[].handover.rename` in status JSON.

- New worker charters require `mktask --requests N`. Status uses the planned
  and merged counts to prompt the next request or the done report.

- Take and named resume show the integrator how to list requests and give
  task holders the show commands for their open requests.

- Settle cleanup candidates from your own runs before reporting done.
  The command lists the outstanding paths. Correct misdeclared builds in the run record.

- Antigravity now identifies the internal conversation title in the rename
  instruction printed by take and resume.

- Panel authors can use the existing sections in [parameters.md](parameters.md)
  to locate a project's records, match session names and read its status,
  including during a records write.

- Use `ptt pr-settle merged|closed N`. The deprecated `ptt pr-move N merged|closed`
  remains available for at least one full release cycle from the first published notice.

- Request skills use a project's `tests/select` for path-based checks
  when the project provides one. Partitur contributors can run it after staging.

- `pr list` counts decided requests awaiting cleanup. Use `pr gc` to
  check cooldowns and see which removal commands are available.

- Status JSON format 2 lists unfinished tasks. Ordinary status skips the
  run inventory. Use `ptt status --cleanup` for the complete status plus
  cleanup reminders; the status and brief skills use this option.

- Taking, resuming and ending a hold record its conversation name and
  tool for direct lookup. Updating a project preserves earlier names.

- Moving a decided request marks its cleanup as pending. The cleanup
  receipt clears that reminder when the approved work is complete,
  including when there was nothing left to remove.

- Closing, cancelling or leaving a hold records its end in a seven-day
  journal. Updates initialize the journal from recent endings.

- A holder’s next records write removes its handover immediately. Updating
  a project checks existing handovers against their legacy history once.

- Tasks record when they become ready, including when their last dependency
  closes. Changing an already-satisfied dependency preserves the wait.

- Taking a task or role saves its inbox starting commit. Updates backfill
  that commit without marking any unread items as seen.

- Records writes keep separate timestamps for changes in open tasks and
  for the holders who made them. An update preserves old inactivity
  dates when it initializes these timestamps.

- Each project's designer should state in its rules what verification
  runs at a new request's head. The submit skill uses that rule and cites
  the run.

- Moving a merged request for an open task records its request number and
  merge commit in the task. Updating an older project backfills the last
  merge for which a held task still owes a done report.

- Status readers can discover a change token through `ptt status --json`
  (`status_token_path`) and read one small file to decide when to refresh.
  See “Project status” in `parameters.md` for the read order and heartbeat.

- Status takes wait times from recorded UTC timestamps. A date-only or
  unstamped record shows no elapsed time (`since: null` in JSON), without
  looking up the file's commit history. `ptt record` now stamps new request
  messages with the UTC recording time. An older request with only a
  calendar date starts showing elapsed time when its next message is recorded.

- The inbox and status show older notes without `from:` to their recipient.
  They no longer search commit subjects to infer the author.

- Handover now prompts you to rename the old conversation with the suffix
  `handed` before continuing the holder in a fresh session.

- After a task's last open request merges, `ptt status` asks its holder
  to write the done report. Reading the inbox clears Carry; recording
  the report passes the wait to the supervisor.

- `ptt status --json` `ended[]` entries give `seen` and `carry_command`,
  so a panel can offer the inbox command to an ended holder until its
  inbox has reported the end; Codex and Antigravity have no nudge for it.
- Before reporting done or leaving, holders show both the disk inventory
  and their own outstanding entries, then record the cleanup decisions and
  results. A supervisor checks both outcomes before closing a task.
  `ptt done` now confirms the report without repeating the cleanup inventory.
- Holders record what they start outside Partitur in their status record.
  Handover checks those entries and resume reports what is still open.
- Requests and replies pinning a head now refuse commit messages with a
  subject longer than 72 characters or a body line longer than 100.
- The rules block asks sessions to refuse an abnormal, rare input that is
  costly to handle, with a clear error, and to report one that cannot be
  refused to the designer instead of inventing handling. Six passages
  of the block are worded more tightly without changing what they
  require.
- The rules block asks each commit message to give its intent and effect,
  which the diff cannot show; a review can now require a missing reason.
- `ptt`, `pr`, and `test-run` start faster: their code moved to
  `<records>/bin/lib/` and is compiled once into a bytecode cache outside
  the project, `~/.cache/partitur/bytecode/` (or under an absolute
  `XDG_CACHE_HOME`), named by each source's hash. Command names, paths, and
  output are unchanged; deleting the cache is safe.
- Repeated status checks reuse unchanged run headers for cleanup counts.
- For new requests the user decides directly in the integrator's session
  after review. A changes decision authorizes the author to implement and
  reply. Decision rows show the review, recommendation and required IDs.
  Status JSON retains format 1, with `author: "none"` and `disputed: []`
  on direct decisions. Existing requests marked `review_flow: response` retain their earlier
  protocol through completion.
- `ptt status` reports run cleanup counts per holder in the terminal and JSON.
- `test-run gc` measures proposed runs in one pass. Other runs are listed without sizes.
- `ptt status` compares holders' inbox marks in one Git call and reuses
  recent history to report wait times faster on large projects.
- Task and role events now record UTC time in `date:`. Recording a changed
  note fills in its author (`from:`) and refreshes its UTC update time
  (`updated:`). Only the original author can edit a note.
- `install --tool agy` installs for Antigravity: it links `AGENTS.md` and
  `.agents/skills/` (shared with Codex, kept while either remains) and adds
  a `PreInvocation` inbox hook to `.agents/hooks.json`. `--tool all` now
  includes Antigravity. Start `agy` once in the workspace root and trust it
  before using start lines.
- Take and resume record the session's tool, so nudges and `ptt status`
  no longer guess it from the session ID; older records still do.
- `ptt` knows Antigravity (`agy`): `tool: agy` restricts a task to it,
  start lines read `agy -i "/ptt-take N"` (also in `launch[]` and
  `resume[]`), and its sessions get `carry:` lines, not nudges.
- `ptt inbox --quiet --hook` also answers Antigravity's `PreInvocation`
  event, in JSON, once per turn.
- `ptt status` shows which review and comment IDs await a decision, with the
  author's stance. JSON format 1 includes these details in `rows[].detail`.
- Approve changes as reviewed if the author agrees. Agreement authorizes the
  reply immediately. Only disputed comment IDs return to the user.
- `ptt status --json` includes `holders[].resume[]` with arguments for
  starting a fresh session for each holder in a permitted tool.
- `ptt status` shows how long each step has waited. In JSON format 1,
  `rows[].since` and `requests[].since` give the UTC start time, or
  `null` when no recorded event gives a start.
- New requests record the author's response before the review decision.
  Unmarked requests keep their earlier timing.
- Claude Code batches idle nudges per target and reports each send in one line.
- A pending session rename comes first in the report's closing actions.
- Reports ask for a decision on records the session can write.
- Run `ptt status` for the next actor on each open item, or `ptt status --json`
  for format 1, including tool identifiers, launch arguments and inbox commands.
  Use `/ptt-status` to report the flow in a session.
  `/ptt-whoami all` points to status for one release. Clear and resume holders
  after updating their skills.
- A designer's inbox now lists done reports, leave requests and inactive
  holders under "waits on you" only for tasks the designer directly
  supervises. A sub-designer handles those items for its own tasks.
- `/ptt-handover` advises whether clearing a session is safe, with its size facts
  from `ptt handover --check`; it records and hands over only on AtE.

## v0.1 (2026-11-18)

- Decisions overriding required review comments record their IDs and user reasons.
- Charters require a check of the goal itself, with a command where available.
- Reviews and done reports separate test results, model review, and approval.
- Review replies brief the plan after the decision, with details on request.
- Atomic history is complete and minimal; request skills inspect commit content.
  Clear and resume running holders after updating the rules and skills.
- README is for people; GETTING-STARTED.md shows the process by one example.
  Install and update with `install --release`, never `git pull`: INSTALL.md.
- `install --release TAG_OR_COMMIT` prepares a detached clone containing
  only the selected version and its release tags. A matching clean clone
  is reused; an incompatible existing path is refused unchanged. Clones
  default to `$XDG_DATA_HOME/partitur/releases`, or
  `~/.local/share/partitur/releases` when `XDG_DATA_HOME` is unset, empty
  or relative; `--releases-dir PATH` overrides the directory.
- Installed manifests let update and uninstall work without old Git history.
  Legacy installs migrate once; keep their source clone until migrated.
- A tag-pinned `bin/bootstrap` installs with one command, keeping the
  release clone and removing its temporary seed. See `bin/install --help`.
- Run records declare build directories in `builds:`; `test-run gc` shows
  declared and inferred groups with details. Clear and resume running holders.
- `/ptt-pr-review all` reviews one request per repository in merge order;
  others wait to rebase. Reviews across repositories complete in one run.
- Reviews and replies discuss one request per message, each with its decision.
  After updating the skills, clear and resume existing holders.
- Reports give goals, status, actions or decisions with tradeoffs. Short IDs
  omit leading zeros and pair requests with tasks.
- After updating the reporting rules and skills, clear and resume running
  holders to load them.
- Release notes use version headings backed by annotated `v0.N` tags;
  install shows those tags alongside the installed and source commits.
- Project updates print new release notes entries and required actions;
  plain install counts them, preserving the comparison until `--update`.

## Before version tags

- Codex sessions queue local inbox notices by recorded UUID (PR 29).
  Acceptance is not delivery; a closed session may receive one on resume.
- If a wrapper rejects queueing, export `PTT_CODEX_COMMAND` as one
  compatible executable path before starting Codex (PR 29).
- Queue failures keep records and give manual carry instructions (PR 29).
  Timeouts are not retried; other tools or machines still need transfer.
- Nudged sessions recheck the switch and their binding before reading
  inboxes (PR 29). Clear and resume after updating these rules and skills.
- Cancellation after a free or approved leave sends no further notice;
  the last bound session still sees it once in its inbox (PR 29).
- Take and resume repeat the recorded rename line in their final report
  when needed (PR 28); Codex always shows it. Apply that line to rename.
- Use `/ptt-brief` (Codex: `$ptt-brief`) for a briefing from this holder's
  records, including items needing your decision (PR 27).
- Reports give a short overview, then discuss one topic at a time with
  short IDs and named subjects (PR 27). Clear and resume to load the rule.
- Tasks may restrict taking to Claude Code or Codex with `tool:` (PR 26).
  Existing holders and resumes are unaffected.
- Merged task requests notify their direct supervisor (PR 26).
  The supervisor coordinates any effects on other tasks.
- Incomplete done reports offer Reopen before another report (PR 26).
  Wait is only for a task that has not reported done.
- Ended sessions receive names ending in closed, cancelled, left, or
  freed (PR 26). Apply the rename line shown to the last bound session.
- Use `/ptt-note` (Codex: `$ptt-note`) to record your message immediately
  (PR 25). A correction goes in a new note.
- Notices include manual carry instructions for unreachable sessions;
  inbox readers explain their understanding of notes first (PR 25).
- Task charters state merge order separately from take dependencies;
  reviews check that order and actual file overlap (PR 24).
- The rules index documents named resume and inbox ownership (PR 23).
  These rules remain labelled Proposed.
- Only the bound session (or a caller without a session ID) marks inbox
  items seen; unnamed resume lists holders without binding (PR 21).
- After updating these rules and skills, clear and resume running holders
  by name. Restart if new commands are not discovered by the agent tool.
