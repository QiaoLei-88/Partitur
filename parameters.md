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
See [nudges](flows/handoff.md#nudges-d18) for delivery,
failures, and sandbox approvals.

## Fixed by Partitur's tools and skills

Changing one of these means changing the tools or skills that use it.

| Name or format | Value | Rule |
| --- | --- | --- |
| Rules file | `<records>/PROJECT-RULES.md`, Partitur's rules as a marked block, the project's outside it; linked from the workspace root as `CLAUDE.md` (Claude Code) and `AGENTS.md` (Codex), and read by no tool under its own name (a project installed when it was `<records>/CLAUDE.md` has it renamed by `--update`) | F1, F10, F13 |
| Integrator's file | `<records>/handoff/integrator.md` | D15 |
| Tasks | `<records>/tasks/{open,done,cancelled}/TNNNN[.N...]-slug/`: `charter.md`, `status.md`, events `MMMM-<kind>.md`; template `<records>/tasks/charter-template.md` | G8-G12 |
| Task IDs | `T` + four-digit number + `.N` per level + `-slug` (`T0007.2-adapter-indexing`), the directory name, never changed; short forms `T0007.2`, `0007.2`, `7.2`, the slug | G10 |
| Root design task | `<records>/tasks/open/T0000-design/`, held by the designer, supervised by the user, never closed; `designer` names it in commands | D8, G10 |
| Role records | `<records>/roles/integrator/MMMM-<kind>.md` | G1 |
| Installed version | `<records>/.partitur-version`: the Partitur commit that installed or last updated the project (`partitur <commit>`), the clone it ran from (`source <path>`), and the tools installed (`tools <tool> [<tool>]`) | F12 |
| Installed manifest | `<records>/.partitur-manifest.json`, format 1: delivered entry kinds, SHA-256 hashes, link targets, tool ownership, version label, and release-notes baseline; update and uninstall use it without old Git history. Skipped local changes retain their previous baseline; project-owned seeded files stay. Legacy installs recover a baseline once from the installing commit in the current or recorded source clone. | F10, F12 |
| Prompt hooks | `.claude/settings.json` (Claude Code), `.codex/hooks.json` (Codex, trusted in Codex first), and the named hook `partitur-inbox` in `.agents/hooks.json` (Antigravity, `PreInvocation`, run from `.agents/`) in the workspace root, each running `ptt inbox --quiet`; other settings and named hooks there are kept | G17 |
| Session IDs | `PTT_SESSION_ID`, else `CLAUDE_CODE_SESSION_ID`, `CODEX_THREAD_ID`, `CODEX_SESSION_ID`, `ANTIGRAVITY_CONVERSATION_ID`; Codex's hook reads the event's `session_id`; take and resume record the calling tool as `session_tool` | G16 |
| Handover markers | `<records>/.git/ptt-handover/<holder name>`: left at a quiet point (`ptt handover`), orders the list of `ptt resume` without a name; lapse by events; not committed | G19 |
| Records lock | `<records>/.git/ptt.lock.d/`: names its owner (machine, process, start); removed only when the owner is known gone (`ptt unlock`) | F11 |
| Inbox markers | `<records>/.git/ptt-inbox/<holder name>`: the records commit a holder last looked at, moved only by its bound session (or a session without an ID); not committed | G17, G23 |
| Holder names | `designer-g<N>` (holders of `T0000`), `integrator-<N>`, `<kind>-<task ID>` (`track-T0007.1`), then `-2`, `-3` for later holders | G2 |
| Stale holder | no record for 7 days, listed for the supervisor | G6 |
| Request directories | `<records>/pr/{open,merged,closed}/NNNNNN-short-name/`, six-digit numbers | C1, C3a |
| Message files | `MMMM-<kind>.md`, four digits; kinds request, review, response, decision, reply, cleanup | C1 |
| Worktrees | `worktrees/<topic>` in the workspace root; a task's: `worktrees/<task slug>` | F2 |
| Run records | `test-runs/<UTC yyyymmddTHHMMSSZ>-<7-char sha>/` in the workspace root | E1, E7 |
| Recovery tags | `recovery/<reason>/<branch, / as ->`, then `-2`, `-3` | C8 |
| Archive tags | `archive/pr-NNNNNN` | C11 |
| Merge message | `Merge <branch> (pr NNNNNN)` | C18 |
| Cleanup cooldown | 14 days after the decision (`bin/pr gc --days N` overrides) | C11 |
| Authorization words | `AtE`, `AtEiYA` | A2, A3 |
| Skills | `ptt-take`, `ptt-resume`, `ptt-leave`, `ptt-whoami`, `ptt-status`, `ptt-inbox`, `ptt-mktask`, `ptt-done`, `ptt-close`; `ptt-pr-submit`, `ptt-pr-draft-reply`, `ptt-pr-reply`, `ptt-pr-review`, `ptt-pr-cleanup`; `ptt-disk` | G1, C1 |
| Tools | `<records>/bin/ptt` (roles and tasks), `bin/pr` (requests), `bin/test-run` | |

## Review messages

On a request marked `review_flow: response`, every new response cites
`review` (four-digit review number) and `head` (reviewed SHA). Its
`stance` is `agree` or a space-separated list of distinct disputed IDs
from that review's `C1 (required):` or `C2 (optional):` comment lines.
Previously recorded responses remain valid.

For "changes as reviewed if the author agrees", record a
`changes-requested` decision with `condition: author-agrees`, the same
`review` and `head`, and `response: none`. The author's one response
follows. Agreement authorizes the changes and reply immediately. With
disputes the undisputed changes stand; a subsequent decision covers only
the disputed IDs and cites the response number. Without the condition an
early decision closes the response step.

## Project status

`<records>/bin/ptt status --json` writes one JSON object to stdout. It
uses the same waiting rows as the terminal report and leaves inbox marks
in place. Additional fields may appear in format 1. Removing a field or
changing its type or meaning requires a new format number. Tool identifiers
are open strings. Adding a tool does not change the format number. Current
identifiers are `claude`, `codex`, and `agy` (Antigravity); `unknown` means
neither the records nor the session ID identify a tool.

| Field | Contents |
| --- | --- |
| `format`, `nudges` | Integer `1`; boolean project-wide nudge setting. |
| `rows[]` | `item` (short label), `step` (what happens next), `actor` (holder name, user, vacant role/task or unknown). User rows precede rows grouped by actor. `seen` is false for an event new to that actor's inbox, true for a known inbox event outside its unread items, null for a user, unbound actor, or step without an inbox event. `carry` gives the exact manual line when unseen, otherwise null. For an unseen item, `carry_command` has the target `tool` and ready-to-paste `text` (for example `$ptt-inbox` for `codex`). An unknown tool has null text and a manual fallback in `carry`. For other rows `carry_command` is null. On a request marked `review_flow: response`, a changes-requested review waits on its author until the response is recorded or the user decides early. A response waits on the user unless a conditional decision already covers the changes. Unmarked requests retain the author's stance in conversation. |
| `holders[]` | Live `name`, `role` and/or `task` (null when inapplicable), `kind`, `slug`, numeric `level`, `supervisor`, `session_id`, `session_name` (nullable), `tool` identifier (as `take` or `resume` recorded it; for older events inferred from the session ID), and integer `unseen` count. |
| `ended[]` | Ending events today and the preceding six local calendar dates, with `holder`, `date` (YYYY-MM-DD), `end` (closed, left, freed, cancelled), last live `session_name` and recorded `ended_session_name` (nullable). |
| `tasks[]` | All tasks with canonical `id`, `slug`, `state`, current `holder` (nullable), and ID lists `depends` and `blocked_by`. |
| `takeable[]` | `take` argument, next `holder` name and `start` object mapping each permitted tool’s display name to its complete command. In `launch[]`, each entry has a `tool` identifier and `args`, an ordered array of strings after the executable. In the workspace root, run the configured executable for that tool with these arguments unchanged. For example, `{"tool":"codex","args":["$ptt-take 12.1"]}` passes one argument. |
| `holders[].resume[]` | Arguments to start a fresh session that continues the named holder from the workspace root. Each entry has the same fields as a launch entry. Pass its `args` unchanged to the executable for its `tool`. A task offers its permitted tools, including any restriction from an amendment. The designer and integrator offer all known tools. Claude Code takes `-n`, the session name without its hash, and `/ptt-resume NAME`. Codex takes one argument, `$ptt-resume NAME`. Antigravity (`agy`) takes `-i` and `/ptt-resume NAME`. |
| `requests[]` | Open requests with integer `number`, `title`, recorded `task` and `repo`, protocol `step`, latest message `kind` and `author`, original `requester` and latest recording holder `writer` (nullable). |

`rows[].detail` is null unless a row describes a cleanup or review decision.
A cleanup row names the run creator (including an ended holder), gives the
count of run records with candidates, and waits on `user`. Its detail object
contains `holder` and an integer `count`, also shown in the terminal.
Status reads run headers, resolves their heads and citations, and counts
uncited runs of concluded heads or cited ones with a valid declared build
directory still present. It checks declared paths directly. It never walks
a run tree, infers directories, or measures sizes. The row disappears when
the last such candidate is gone. On demand, `ptt done` and `test-run gc`
also discover inferred directories and measure eligible candidates. All three
use the installed sibling `test-run` for inventory decisions.

A request waiting on the user's review decision has the following detail:

| Field | Meaning |
| --- | --- |
| `review` | Four-digit number of this round's review. |
| `recommendation` | `changes-requested`, `merge`, `reject`, or `unknown` for an unrecognized value. |
| `required` | Required comment IDs in review order. After a conditional decision, only required IDs still in dispute. |
| `author` | `none` (no recorded response yet), `agrees`, `disputes`, or `unknown` (a response without a recognized structured stance). |
| `disputed` | Disputed IDs in response order, including optional comments; empty otherwise. |

The terminal report puts these facts on one line under the step. "No
read receipt" means the step has no applicable inbox read marker.

`rows[].since` is the UTC time of the records event that started the
current step, in ISO 8601 (for example, `2026-11-22T09:30:00Z`). For a
request it is the commit of the latest message, also returned in
`requests[].since`. New task and role events store the UTC timestamp in `date:`.
A changed note records its holder in `from:` (`user` for an unbound writer)
and resets `updated:` to the recording time. Only the author may edit it.
Status uses the Git commit time for older date-only events and notes without
`updated:`. A
ready task waits from release or return by its holder, or from the closure
or dependency amendment that made it eligible. A missing event or a file
with no recorded commit gives `null`. Inactivity
alone has no event. The terminal appends the elapsed time for a known
start, in whole minutes, hours or days (for example, `for 2h`).

## Project choices with a default

Set in the rules file's "Project Rules" to differ.

| Choice | Default |
| --- | --- |
| AI attribution in commits and messages | none (C13) |
| Session names | the holder name from `/ptt-take` (G2), written in every message's `session:` field (C17) |
