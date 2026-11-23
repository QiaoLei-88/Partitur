# Local requests

This directory is the request record for {{PROJECT}}'s code repositories. It
lives in the records repository `{{RECORDS}}/`, not in the code
repositories. Each request names its repository in the `repo` field of its
first message; the repositories, their primary checkouts (relative to the
workspace root), and main branches are listed in `repos`, one per line,
fields separated by whitespace (no field may contain any). Add a repository
by adding a line.

```
pr/
  repos     the repository table
  open/     requests waiting for review, decision, or changes
  merged/   requests merged into their repository's main branch
  closed/   requests rejected or withdrawn
```

Each request is a directory `NNNNNN-short-name` holding its conversation as
numbered message files, one file per message:

```
000001-docs-terminology/
  0001-request.md   requester: summary, authorization, branch, head, checks
  0002-review.md    integrator: analysis, comments C1, C2, ..., recommendation
  0003-response.md  requester: one stance on a changes-requested review
  0004-decision.md  user: approved changes, recorded by the integrator
  0005-reply.md     requester: resulting head, evidence and departures
  0006-review.md    integrator: follow-up check and recommendation
  0007-decision.md  user's decision, recorded before the merge
  0008-cleanup.md   integrator: branches, worktrees, tags removed later
```

A review never changes a code repository and only recommends. Merging,
requesting changes, rejecting, and withdrawing follow the user's decision,
which is recorded as its own message before anything is merged or moved.
Test runs made for a review are kept under `test-runs/` in the workspace
root and cited by id (see `bin/test-run`); once the request is decided,
`bin/test-run gc --request NNNNNN` lists the ones that may go.

Rules:

- A message file is written once by one session and never edited. The one
  standing exception: a session that finds its new message's number taken
  renames its own file to the next free number in a new commit.
- Each file starts with a front-matter header naming its kind, author role,
  session (the holder name from `/ptt-take`), date, and the head commit it
  refers to; a request also names the task it serves.
- New requests include `review_flow: response`. Review timing: for a
  request with `review_flow: response`, a review requesting changes goes to
  its author for one recorded `response` before the user decides. The
  recorded review authorizes that response alone, however the author
  learns of it. All changes agreed as reviewed take one line. Otherwise
  identify the comments, give reasons for disagreements and name any
  different intended change. The integrator asks once: changes as in
  review N (the author agrees), or only the disputed comments with both
  views and options. No rebuttal review. A merge recommendation needs no
  response. The user may decide early; the decision records that no
  response was received (`response: none`; otherwise it cites the
  response number). With `condition: author-agrees`, the decision cites
  the review and the author still responds. Agreement activates the
  approved changes and reply immediately; only disputed IDs return to
  the user. A decision requesting changes authorizes the author to
  carry out and record the approved reply. Brief only departures from the
  response with `ptt-pr-draft-reply` (without a response, brief any
  changes the decision leaves open). Reply and re-review report only
  departures from the approved changes; keep the evidence in the records.
  For a request without the marker, use the earlier timing: stance in
  conversation, decision, draft-reply brief, approved reply.
- Reviewer comments carry IDs (`C1`, `C2`, ...) continued across rounds,
  each marked required or optional; replies cite the decision and identify departures by ID.
- A request changes state only when the integrator, after the user's
  decision, moves its directory between `open/`, `merged/`, and `closed/`.
  Numbers are never reused.
- Status records (a task's `status.md`) never copy a request's state;
  `bin/pr list` gives it.
- A merged request naming a task gives its direct supervisor an inbox
  notice and nudge, unless that supervisor authored the request; requests
  without a task and requests closed without merge give no supervisor
  notice.

The read-only helper `bin/pr` lists requests and prints conversations:

```bash
bin/pr list                 # open requests and whose turn it is
bin/pr list all --branch docs/terminology
bin/pr show 1               # whole conversation of 000001, in order
bin/pr path 1               # directory of 000001, wherever it is
bin/pr gc                   # removable branches, worktrees, recovery tags
```

Without the helper, `tail -n +1 pr/*/000001-*/[0-9][0-9][0-9][0-9]-*.md`
prints the same conversation. Development worktrees of the code
repositories live under `worktrees/` in the workspace root.

Branches, worktrees, and `recovery/` tags of decided requests are removed
after a cooldown (default 14 days) with the `ptt-pr-cleanup` skill;
rejected and withdrawn heads are kept as `archive/pr-NNNNNN` tags.

The procedures are the `ptt-pr-submit`, `ptt-pr-draft-reply`,
`ptt-pr-reply`, `ptt-pr-review`, and `ptt-pr-cleanup` skills.
