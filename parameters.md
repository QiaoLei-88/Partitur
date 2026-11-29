# Parameters

## Chosen at install

| Choice | Option | Default |
| --- | --- | --- |
| Agent tools | `--tool auto`, `claude`, `codex`, `agy` (Antigravity), or `all` | `auto`: on the first install, the tools found on this machine; later, the tools in the stamp |
| Release version | `--release TAG_OR_COMMIT` | run this clone's installer directly when omitted; with it, resolve an annotated `v0.N` tag or commit ID locally and install from a detached clone holding only that version and its release tags; existing directories with other refs or objects are refused unchanged |
| Release clones directory | `--releases-dir PATH`, with `--release` | `$XDG_DATA_HOME/partitur/releases`; `~/.local/share/partitur/releases` when `XDG_DATA_HOME` is unset, empty or relative; clones are named `partitur-<first seven commit digits>` and kept while projects link to them |
| Project name | `--name` | the workspace root's directory name |
| Records repository | `--records` | `workspace`, directly in the workspace root |
| Its main branch | `--branch` | `master` |
| Code repositories | `--repo NAME:CHECKOUT:MAIN` (exactly these) or `--add-repo NAME:CHECKOUT:MAIN` (in addition), repeatable; later, lines in `<records>/pr/repos` | every Git checkout directly in the workspace root, with its checked-out branch |
| Backups of forced changes | `--backup-to PATH` | `<workspace root>/partitur-backup-<UTC time>/` |

Fields of the repository table are separated by whitespace and may not
contain any.

## Sending Codex nudges

`PTT_CODEX_COMMAND` in the sender's environment selects one queue-compatible
executable path or name, default `codex`. It accepts no shell syntax or
extra arguments. Export it in the shell that starts Codex so the session
inherits it, for example `export PTT_CODEX_COMMAND='/path/to/queue-compatible-codex'`.
`PTT_CODEX_QUEUE_TIMEOUT` bounds the wait for that executable in seconds
(default 10). It accepts a finite positive number, including fractions.
An invalid setting takes the queue failure path and prints a manual carry line.
See [nudges](flows/handoff.md#nudges-d18) for delivery,
failures, and sandbox approvals.

## Fixed by Partitur's tools and skills

Changing one of these means changing the tools or skills that use it.

To find an installed project's records, resolve the workspace root's
`CLAUDE.md` (Claude Code) or `AGENTS.md` (Codex or Antigravity) symlink.
When both links are installed they resolve to the same file,
`<records>/PROJECT-RULES.md`. Its parent is a direct child of the
workspace root. Check for the rules file, `<records>/.partitur-version`
and `<records>/bin/ptt` there. This also works with a custom `--records`
name.

| Name or format | Value | Rule |
| --- | --- | --- |
| Rules file | `<records>/PROJECT-RULES.md`, Partitur's rules as a marked block, the project's outside it. Each agent reads the workspace-root link for its tool. A project installed when the rules file was `<records>/CLAUDE.md` has it renamed by `--update`. | F1, F10, F13 |
| Integrator's file | `<records>/handoff/integrator.md` | D15 |
| Tasks | `<records>/tasks/{open,done,cancelled}/TNNNN[.N...]-slug/`: `charter.md`, `status.md`, events `MMMM-<kind>.md`; template `<records>/tasks/charter-template.md` | G8-G12 |
| Task IDs | `T` + four-digit number + `.N` per level + `-slug` (`T0007.2-adapter-indexing`), the directory name, never changed; short forms `T0007.2`, `0007.2`, `7.2`, the slug | G10 |
| Root design task | `<records>/tasks/open/T0000-design/`, held by the designer, supervised by the user, never closed; `designer` names it in commands | D8, G10 |
| Role records | `<records>/roles/integrator/MMMM-<kind>.md` | G1 |
| Installed version | `<records>/.partitur-version`: the Partitur commit that installed or last updated the project (`partitur <commit>`), the clone it ran from (`source <path>`), and the tools installed (`tools <tool> [<tool>]`) | F12 |
| Installed manifest | `<records>/.partitur-manifest.json`, format 1: delivered entry kinds, SHA-256 hashes, link targets, tool ownership, version label, and release-notes baseline; update and uninstall use it without old Git history. Skipped local changes retain their previous baseline; project-owned seeded files stay. Legacy installs recover a baseline once from the installing commit in the current or recorded source clone. | F10, F12 |
| Prompt hooks | `.claude/settings.json` (Claude Code), `.codex/hooks.json` (Codex, trusted in Codex first), and the named hook `partitur-inbox` in `.agents/hooks.json` (Antigravity, `PreInvocation`, run from `.agents/`) in the workspace root, each running `ptt inbox --quiet`; other settings and named hooks there are kept | G17 |
| Session IDs | `PTT_SESSION_ID`, else `CLAUDE_CODE_SESSION_ID`, `CODEX_THREAD_ID`, `CODEX_SESSION_ID`, `ANTIGRAVITY_CONVERSATION_ID`; Codex's hook reads the event's `session_id`; take and resume record the calling tool as `session_tool` | G16 |
| Request hints | Take and named resume print request hints on standard error. The integrator gets the list and show commands. A task holder gets one line with `pr show N` for each open request they submitted or that names their task, in number order. | C1 |
| Antigravity session title | On take and resume, the rename line sets the internal conversation title. The pane has its own title. | G21 |
| Handover markers | `<records>/.git/ptt-handover/<holder name>`: left at a quiet point (`ptt handover`), orders the list of `ptt resume` without a name; removed on the holder’s next records write; missing means no known handover; not committed | G19 |
| Handed-over conversation titles | In the bound session, `ptt handover NAME` prints `/rename` with `-handed` appended to the entire recorded session name, including its hash. The user sets the title before opening a fresh session. Only the displayed title changes; the binding and marker keep their usual lifetime. In Antigravity the title is internal to the conversation. | G19 |
| Records lock | `<records>/.git/ptt.lock.d/`: names its owner (machine, process, start); removed only when the owner is known gone (`ptt unlock`) | F11 |
| Task activity | `<records>/.git/ptt-task-write/<task directory name>` holds the Unix commit time of the last write in that open directory, including a designer's amendment. Missing means the last task write is unknown. |
| End journal | `<records>/.git/ptt-ended.json`: the ending commands record recent hold ends, including a later cancellation. A missing journal means recent ends are unknown. An update seeds the last seven local calendar dates from existing records. | G17 |
| Holder activity | `<records>/.git/ptt-holder-write/<holder name>` holds the Unix commit time of the last records write attributed to that holder. Missing means the holder's last write is unknown. |
| Session name reservations | `<records>/.git/ptt-session-names/<SHA-256 of name>`: IDs that recorded that live or ended name. Missing means no known reservation for the name. |
| Session tools | `<records>/.git/ptt-session-tools/<SHA-256 of session ID>`: recorded tool. Without the marker, a legacy UUID can identify its tool; otherwise the tool is unknown. |
| Inbox take base | `<records>/.git/ptt-inbox-base/<holder name>`: commit of that holder’s take. An update seeds this separately from the last read receipt. Missing means the take base is unknown. If neither a valid receipt nor a take base exists, the inbox reports no known unread changes. | G17 |
| Inbox markers | `<records>/.git/ptt-inbox/<holder name>`: the records commit a holder last looked at, moved only by its bound session (or a session without an ID); not committed | G17, G23 |
| Holder names | `designer-g<N>` (holders of `T0000`), `integrator-<N>`, `<kind>-<task ID>` (`track-T0007.1`), then `-2`, `-3` for later holders | G2 |
| Stale holder | no record for 7 days, listed for the supervisor | G6 |
| Request directories | `<records>/pr/{open,merged,closed}/NNNNNN-short-name/`, six-digit numbers | C1, C3a |
| Message files | `MMMM-<kind>.md`, four digits; kinds request, review, decision, reply, cleanup | C1 |
| Worktrees | `worktrees/<topic>` in the workspace root; a task's: `worktrees/<task slug>` | F2 |
| Run records | `test-runs/<UTC yyyymmddTHHMMSSZ>-<7-char sha>/` in the workspace root | E1, E7 |
| Recovery tags | `recovery/<reason>/<branch, / as ->`, then `-2`, `-3` | C8 |
| Archive tags | `archive/pr-NNNNNN` | C11 |
| Merge message | `Merge <branch> (pr NNNNNN)` | C18 |
| End notifications | The last applicable end is stored by holder and by its last bound session under `<records>/.git/ptt-ended-holder/` and `ptt-ended-session/`, independently of the seven-day status journal. Missing information gives no notification. Updating initializes notifications in records commit order; existing inbox receipts still suppress a previously reported end. |
| Archived task names | `<records>/.git/ptt-archived-tasks/<number>` gives the directory name for a direct check under `tasks/done` or `tasks/cancelled`. With no entry, closure is unknown and dependents remain blocked. Updating seeds existing archives. Archived slug lookups use `ptt-archived-slugs/<slug>/`. The largest archived child number under each parent is retained in `ptt-archived-last/<parent>`, so creating a task accounts for finished siblings. Updating reconstructs both from existing task directories. `tasks --all`, `test-run gc` and the update inspect archived tasks. |
| Pending request cleanup | `<records>/.git/ptt-pending-cleanup/<request number>` holds the decided request path until a recorded cleanup has `complete: yes`, including a cleanup with no commands to run. The `pr list` hint counts these requests. A missing set means pending cleanup is unknown and the hint is omitted. Explicit `pr gc` inspects archived requests, cooldowns, and checkout state to plan safe removals. An update checks legacy cleanup messages without an explicit outcome against the cleanup plan once. |
| Cleanup cooldown | 14 days after the decision (`bin/pr gc --days N` overrides) | C11 |
| Authorization words | `AtE`, `AtEiYA` | A2, A3 |
| Skills | `ptt-take`, `ptt-resume`, `ptt-leave`, `ptt-whoami`, `ptt-status`, `ptt-inbox`, `ptt-mktask`, `ptt-done`, `ptt-close`; `ptt-pr-submit`, `ptt-pr-draft-reply`, `ptt-pr-reply`, `ptt-pr-review`, `ptt-pr-cleanup`; `ptt-disk` | G1, C1 |
| Tools | `<records>/bin/ptt` (roles and tasks), `bin/pr` (requests), `bin/test-run`; their code in `bin/lib/<tool>.py` | |
| Bytecode cache | `$XDG_CACHE_HOME/partitur/bytecode/` (an absolute `XDG_CACHE_HOME`), else `~/.cache/partitur/bytecode/`: one file per tool, source hash, and Python version; never in a repository; deleting it is safe; not written under `python3 -B` or `PYTHONDONTWRITEBYTECODE` | |

With a session ID, `take` and `resume` record a conversation name of the
form `<project code>-<holder code>-<suffix>` and print the name and its
`/rename` line on stderr. The suffix usually consists of the last six
lowercase hex digits of the session UUID. If the name is reserved by a
different session, core tries six-digit windows successively farther to
the left in the final group of twelve digits, then suffixes of length
seven through twelve. For a non-UUID it uses up to the last twelve
lowercase ASCII letters and digits after stripping other characters.
Use the complete recorded `session_name` when matching a tool's
conversation title. A holder without a recorded name has a null value.

For a Claude Code handover, Pult composes `/rename <old session_name>-handed`,
`/clear` and `/ptt-resume <holder>` from the recorded holder and session
data. After a new binding, it offers `/rename <new session_name>`.
Core provides the same first command in `holders[].handover.rename`.
For a Carry action, use the command text supplied in the status JSON.

## Review messages

`ptt record` checks the commit messages in `base..head` of the request's
`repo` on a new request and on each reply that pins a head. A reply may
set a new base or inherit the most recent base from the request or a reply.
Each non-merge commit needs a body with at least one non-blank line. Git
treats the first paragraph as the subject. The body (`%b`) starts after
the blank line separating it from the subject. The check lists the short
SHA of every commit missing a body.
Reviewers assess whether the body explains the change's intent and effect.
In each message the first line may contain up to 72 Unicode code points
and each following line up to 100. A tab, a wide character and a combining
mark each count as one. The limits include trailing spaces, URLs and
trailers. Each overlong line is reported by short SHA, line number
(starting at 1), width and limit before anything is recorded.
Git chooses each abbreviation for the range and the listed commits in
the code repository. If Git cannot resolve an object, its full SHA is shown.

A review goes directly to the user in the integrator's session. The
integrator quotes the user's decision, including the review and either all
changes as reviewed or the selected comment IDs. The decision records each
overridden required ID and the user's reason. A changes decision authorizes
the author to implement, verify and reply. Closed and merged histories
retain their original message kinds and fields, including `response`.

## Project status

From the workspace root, run `<records>/bin/ptt status` for the terminal
report or add `--json` for one JSON object on stdout. Both forms accept
`--cleanup`. All four read the project without taking the records write
lock, changing records, moving inbox marks or updating the status token.
They can run during a write, so fields read at different times can
reflect different stages of that write. The cleanup inventory can refresh
its disposable run-header index, described below.

Success exits with status 0. On failure, check the nonzero exit status
before using stdout. Core reports a diagnostic on stderr (for example,
exit 1 for missing project records, exit 2 for an unrecognized option).
The panel can show the last diagnostic line.

In run `20261129T063507Z-0ae679b`, three calls on a one-task project
with an empty run inventory took 0.083–0.099 s for JSON and 0.092–0.115 s
for JSON with cleanup. These are elapsed times on that fixture. The
inventory cost depends on the project's runs and cache. With format 2
Pult refreshes cleanup separately at startup and about every ten minutes
per project, retaining the last successful cleanup rows.

Additional fields may appear in format 2. Removing a field or
changing its type or meaning requires a new format number. Tool identifiers
are open strings. Adding a tool does not change the format number. Current
identifiers are `claude`, `codex`, and `agy` (Antigravity); `unknown` means
neither the records nor the session ID identify a tool.

| JSON object | Fields | Meaning |
| --- | --- | --- |
| `status` | `format`, `nudges`, `status_token_path`, `rows`, `holders`, `ended`, `tasks`, `takeable`, `requests` | The current format is the integer 2. `nudges` is the project-wide boolean setting. The token path is absolute. The remaining fields are arrays of objects, empty when there are no entries. |
| `rows[]` | `item`, `step`, `actor`, `since`, `seen`, `carry`, `carry_command`, `detail` | Each waiting item has a short label, a next step and an actor (holder name, user, vacant role/task or unknown). User rows precede rows grouped by actor. `since` gives the start time explained below. `seen` is false for an event new to that actor's inbox, true for a known inbox event outside its unread items, and null for a user, unbound actor or step without an inbox event. An unseen row supplies the exact manual `carry` line and a command object. Otherwise both are null. |
| `rows[].carry_command` | `tool`, `text` | The target tool and the ready-to-paste command, such as `$ptt-inbox` for Codex. With an unknown tool the text is null and the manual line supplies a fallback. |
| `rows[].detail` | `request`, `review`, `recommendation`, `required`, `author`, `disputed` | The integer request number and review details for a request awaiting the user's review decision, explained below. A changes decision then waits on the author until a reply, which waits on the integrator for re-review. |
| `rows[].detail` | `holder`, `count` | A cleanup reminder identifies the creator and the number of run records with candidates. All other rows outside these two cases have null detail. |
| `holders[]` | `name`, `role`, `task`, `kind`, `slug`, `level`, `supervisor`, `session_id`, `session_name`, `tool`, `resume`, `unseen`, `handover` | Each live holder has a name, role and/or task (null where inapplicable), kind, slug, numeric depth and supervisor. Session ID and recorded conversation name can be null. The tool is recorded by take or resume, or inferred from a legacy session ID. The unseen count is an integer. |
| `holders[].handover` | `at`, `session_id`, `rename` | Null without a marker. Otherwise the object holds its UTC ISO 8601 time ending in `Z`, the session that left it, and the ready `/rename <recorded name>-handed` command (null without a recorded name). The marker applies while its hold and session binding continue. The holder's next attributed write removes it. Other holders' writes and status reads preserve it. A marker can exist while the session process still runs. |
| `holders[].resume[]` | `tool`, `args` | Start a fresh session to continue the holder from the workspace root. Pass the ordered string arguments unchanged to the executable for the given tool. A task offers the tools its charter and amendments permit. The designer and integrator offer all known tools. Claude Code takes `-n`, the session name without its hash, and `/ptt-resume NAME`. Codex takes one argument, `$ptt-resume NAME`. Antigravity takes `-i` and `/ptt-resume NAME`. |
| `ended[]` | `holder`, `end`, `date`, `session_name`, `ended_session_name`, `seen`, `carry_command` | Ends from today and the preceding six local calendar dates. Each gives the holder, ending (closed, left, freed or cancelled), local date (YYYY-MM-DD), last live name and recorded ended name (both nullable). Seen is true once the last bound session's inbox reports the end, and for the holder's own leave. |
| `ended[].carry_command` | `tool`, `text` | While unseen, the last bound session's tool and command text as in a waiting row. Null when seen or when no session is recorded. |
| `tasks[]` | `id`, `slug`, `state`, `holder`, `depends`, `blocked_by`, `requests_planned`, `requests_merged` | Unfinished tasks, with canonical ID, slug, state, current holder (nullable), and lists of dependency IDs and blocking IDs. |
| `takeable[]` | `take`, `holder`, `start`, `launch` | Argument to take an available role or task, next holder name, human-readable start lines and argument vectors for launchers. |
| `takeable[].start` | `Claude Code`, `Codex`, `Antigravity` | Map from each permitted tool's display name to its complete command. An offer can have a subset of these keys. |
| `takeable[].launch[]` | `tool`, `args` | From the workspace root, run the configured executable for the tool with these ordered string arguments unchanged. For example, `{"tool":"codex","args":["$ptt-take 12.1"]}` passes one argument. |
| `requests[]` | `number`, `title`, `task`, `repo`, `step`, `kind`, `author`, `requester`, `writer`, `since` | Each open request gives its integer number, title, recorded task and repository, protocol step, latest message kind and author, original requester, latest recording holder (nullable) and the start time described below. |

A holder's role is `designer` for the root design task, `integrator` for
the integration role and null for other tasks. Task holders have kind
`design`, `track` or `worker` and a canonical task ID such as `T0012.1`.
The integrator has kind `integrator` and a null task. Pult uses the role,
kind and task ID to label and order sessions.

A take offer uses `designer` for `T0000`, `integrator` for the free role,
or a short task number such as `12.1`. Pult matches a short number to
`tasks[].id` by padding its first component to four digits and prefixing
`T`, preserving each dotted component. In format 2 the task list contains
open tasks in states `draft`, `ready`, `blocked` or `held`. Format 1 also
listed archived tasks. Pult filters out `closed` and `cancelled` when
reading those entries.

Pult has an interim dependency on display wording when it identifies a
review decision for presentation by the integrator. For a row with actor
`user`, it matches the entire item as `PR <number>` or
`PR <number> (T<short task number>)` (for example, `PR 42 (T12.1)`).
It matches the entire step as `waiting for decision` or
`waiting for decision on <nonempty text>`. These strings are display
text. On cores that provide `rows[].detail.request`, readers can use
that integer to identify the request awaiting the user's review decision.

In Pult `305729f` the in-session handover buttons described above are
Claude Code only. Core supplies the tool-specific resume command in
`holders[].resume[].args`, including `$ptt-resume NAME` for Codex.

A reader discovers `status_token_path` with its first JSON status call.
The token is `ptt-status-token` in the records repository's Git directory.
Pult recognizes formats 1 and 2. Its panel requires the token field,
including when probing an older core. Once a reader
knows the path, it reads the token **before** starting the status call
whose result it will cache (including the first such call after discovery).
On success it remembers that value alongside the result. A write during
the call will then be visible at the next check. Checking takes one small
file read and starts no process. Compare the file's complete contents;
its timestamps and inode can repeat. A missing file is a distinct value:
the first covered write creates it.

A `ptt` command publishes a fresh opaque value by atomically replacing
the token file whenever it commits records, moves an inbox mark, writes
or removes a handover (including stale handovers cleaned by `ptt resume`),
or changes the nudges switch. It does so after its last change, including
when a later step of the command fails. Repeated inbox checks at the same
mark and status reads leave the token alone. A new value means status
may have changed. Readers also refresh on a slow heartbeat for changes
to run directories, code repositories, the clock, uncommitted records,
and writes that bypass `ptt` (including plain Git in the records).

Use `ptt pr-settle merged N` or `ptt pr-settle closed N` for a decided
request. The deprecated `ptt pr-move N merged|closed` spelling remains
available to sessions using older skills. Before removing it, check for
known sessions still using those skills and extend the transition if needed.
Removal requires a separate decision after at least one full release cycle
from the first published deprecation notice.

When `ptt pr-settle merged N` moves a request for an open task, the same
records commit adds `MMMM-merge.md` in that task directory. Its `request`,
`request_dir` and `merge_commit` identify the moved request and code merge.
The move subject supplies the commit, followed by the decision's `merge_commit`
and the explicit `--merge-commit SHA` fallback. A move to `merged` requires a
4–64 digit hexadecimal Git object name, including for a taskless request.
A missing SHA leaves the request in place. Existing events and legacy decisions
remain readable, including an old notification with an unknown merge commit.
`install --update` runs the locked `ptt seed-live` operation to backfill
the last merge still awaiting a done report for each open task, including
unheld tasks and tasks with an open request. A seeded event has `seeded: yes`; its recording
date is the update time. A `merge-count` event supplies the historical total when earlier merges lack
task-local events. It leaves the last merge wait intact. The Git directory's
`ptt-seeded-task-merges-v3` marker records completion. Repeating the operation preserves existing
records; a missing completion marker retries the migration.

A new worker charter requires `requests: N` (N >= 1). Use `ptt mktask
--requests N` to set the plan and `ptt amend --requests N` to revise it.
Design and track tasks reject this option. Each unfinished task reports its
effective `requests_planned` (null without a plan) and integer
`requests_merged`. Only merged requests naming that task count.

A held worker with a plan and no open request sees `submit request k of N`,
starting at 1 and advancing on each merge. Once the total has been reached,
the row reads `write the done report`. A worker with a legacy charter and no
plan sees `submit the next request or write the done report`.
Design and track tasks receive no request-progress row. After a merge the
item names the task, request and code merge commit from its task-local event. A new merge starts its own recorded wait;
a backfilled merge has no known start. Reading the merge notice clears
Carry. An open request hides the done-report wait. A done event after
the merge ends it, including after reopening the task.

Before recording a done report, `ptt done` checks the candidates that
`test-run gc --as NAME` identifies in that holder's runs. It lists each
outstanding path and exits with an error. Correct an erroneous `builds:`
declaration on a retained run with its reason in `run.md`.

`rows[].detail` is null unless a row describes a cleanup or review decision.
Use `ptt status --cleanup` (also with `--json`) for the whole status
with cleanup rows added. The default status omits these rows and does
not inspect run directories. A format 1 core refuses the option.
A cleanup row names the run creator (including an ended holder), gives the
count of run records with candidates, and waits on `user`. Its detail object
contains `holder` and an integer `count`, also shown in the terminal.
Status caches parsed run headers in the unversioned file
`test-runs/.partitur-run-headers-v1` (SHA-256 line and a JSON map keyed by
run directory name). Each cleanup check examines the current directories and each
`run.md` modification time, change time, size, and inode. Missing or corrupt
indexes are rebuilt from the headers and replaced atomically when writable.
Status resolves their heads and citations, and counts
uncited runs of concluded heads or cited ones with a valid declared build
directory still present. It checks declared paths directly. It never walks
a run tree, infers directories, or measures sizes. The row disappears when
the last such candidate is gone. For a detailed inventory, `test-run gc`
discovers inferred build directories and measures eligible candidates on
demand. Both the status counts and the detailed inventory use the installed
`test-run` tool's inventory logic.

A request waiting on the user's review decision has the following detail:

| Field | Meaning |
| --- | --- |
| `review` | Four-digit number of this round's review. |
| `recommendation` | `changes-requested`, `merge`, `reject`, or `unknown` for an unrecognized value. |
| `required` | Required comment IDs in review order. |
| `author` | Format 1 compatibility field. Always `"none"` on direct decisions. |
| `disputed` | Format 1 compatibility field. Always `[]` on direct decisions. |

An existing open request marked `review_flow: response` retains its earlier
turns. Its `author` is `none`, `agrees`, `disputes`, or `unknown` for an
unrecognized stance, and `disputed` lists the disputed IDs in response order. A conditional decision narrows its required IDs to those in dispute.

The terminal shows the review, recommendation and required IDs on one line
for a direct decision. "No
read receipt" means the step has no applicable inbox read marker.

`rows[].since` is the UTC time of the records event that started the
current step, in ISO 8601 (for example, `2026-11-22T09:30:00Z`). For a
request it comes from the latest message and is also returned in
`requests[].since`. Task and role events and request messages use `date:`.
`ptt record` sets `date:` to the UTC recording time on each new request
message, including messages drafted with only a calendar date. Existing
messages keep their dates. A request whose latest recorded message has
only a calendar date has `null` in both `rows[].since` and `requests[].since`
until its next message is recorded.
A changed note records its holder in `from:` (`user` for an unbound writer)
and resets `updated:` to the recording time. Only the author may edit it.
A note without `from:` has an unknown author and is shown to its recipient.
Status reads the stamp from the recorded version of the file. An absent,
date-only, or invalid stamp gives `null`, as does an unrecorded file.
When a release, return by a holder or dependency amendment starts a ready
wait, that event carries `ready_since`. Closing the last open dependency
adds a `ready-wait` event to the dependent in the same records commit.
An update seeds the current wait of a ready task from the ordered legacy
events. Missing or date-only legacy timestamps remain unknown.

A ready task waits from release or return by its holder, or from the closure
or dependency amendment that made it eligible. Inactivity alone has no
event. The terminal appends the elapsed time for a known
start, in whole minutes, hours or days (for example, `for 2h`).

## Project choices with a default

Set in the rules file's "Project Rules" to differ.

| Choice | Default |
| --- | --- |
| AI attribution in commits and messages | none (C13) |
| Session names | the holder name from `/ptt-take` (G2), written in every message's `session:` field (C17) |
