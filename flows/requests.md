# Requests

How a change reaches a main branch. The procedures are the request skills
(submit, draft-reply and reply, review, cleanup); this file is the protocol
they implement.

## Layout

```
pr/
  repos               the repository table
  open/               waiting for review, decision, or changes
  merged/             merged into their repository's main branch
  closed/             rejected or withdrawn
    NNNNNN-short-name/  one request, in whichever of the three it is
      0001-request.md   requester: summary, repo, branch, base, head, worktree
      0002-review.md    integrator: analysis, comments C1..., recommendation
      0003-decision.md  user's decision, recorded by the integrator
      0004-reply.md     requester: resulting head and departures
      ...
      MMMM-cleanup.md   integrator: what was removed after the cooldown
```

One request system serves several repositories; each request names its
repository, and a table maps repositories to checkouts and main branches
(C12).

## Rules

1. **Write once.** A message is written by one session and not edited
   afterwards (C1). The one standing exception is renumbering after a
   collision (C3b). Any other correction is a one-off that needs the user's
   authorization and states its reason in the commit.
2. **State is derived.** Directory plus latest message give the state; a
   read-only helper reports it (C2). Status sections never copy it (D6).
3. **Numbers.** Request numbers by atomic `mkdir` *(Adopted, C3a)*; message
   numbers one above the highest present, checked again just before
   committing, and the later writer renumbers on a collision (C3b). Why:
   requester and reviewer do write the same number at the same moment.
4. **Pinned heads.** Every message names the head it refers to; a review of
   a moved branch is stale (C4).
5. **Review recommends.** The integrator's review ends in a recommendation;
   the user decides; the decision is a message of its own, quoting the user
   (C5, C16).
   The integrator checks the task's merge order and amendments against
   request states, ancestry and file overlap, records the finding in the
   review, and sends order questions to the designer *(Proposed, C20)*.
   It checks each invariant the request states against every case the
   change admits, and the stated search against the sites of the pattern;
   a case or site missed is a required comment, a site outside the
   request a note to the designer *(Proposed, E11)*.
   `/ptt-pr-review all` groups requests waiting for review by repository
   and reviews only the first request per repository in merge order
   (lowest request number when no order is stated) *(Proposed, C21)*.
   Requests of different
   repositories are reviewed in the same run; the others in each repository
   are listed as `waits: rebase after PR N merges`, not reviewed. An
   unresolved order question leaves that repository waiting for resolution.
   Finish recording the selected reviews before asking for decisions.
   Give an overview line per request, reviewed or waiting, then report one
   request per message with its own decision; the next report follows the
   user's answer. `/ptt-pr-reply` likewise handles one request per message.
6. **Direct decision.** Ask for the user's decision in the integrator's
   session as soon as the review is recorded. A changes decision specifies
   all changes as reviewed or names the approved comments. Record the
   decision first, then nudge the author to carry it out, verify and reply.
   Reply and re-review report departures from the approved changes and
   new findings (C7, proposed timing). If a decided change is infeasible
   or harmful, the author stops and explains why in its own session,
   without a note or record. The user may decide there or in the
   integrator's session. The integrator records the resulting decision.
   Until the author replies, `ptt status` and Pult show the author's step.
7. **Comments by ID**, continued across rounds, each marked required or
   optional; decisions and departures refer to those IDs (C6).
8. **Rewrites.** Rebase and fixup are routine on the request's branch. Tag
   the old head `recovery/<reason>/<branch-slug>` (`-2`, `-3` when
   repeated) before rewriting; the reply gives old-to-new SHAs and a
   `range-diff` summary (C8). Why: a rewritten head is otherwise unreachable,
   and the review that read it can no longer be checked.
9. **History quality.** Atomic commits are a review criterion; the aim is
   one logical change per commit, not fewer commits (C9). A request
   states, per change, the invariant it relies on and where else the same
   pattern occurs, with the search used; a reply does so for added or
   changed commits *(Proposed, E11)*.
10. **Merge.** `--no-ff`, only after the main branch is checked again to be
    an ancestor of the head, with the message `Merge <branch> (pr NNNNNN)`;
    the request directory is then moved and recorded in one step
    (`ptt pr-settle merged N`) (C10, C18, F11).
11. **Cleanup** after a cooldown: worktrees, branches, recovery tags;
    rejected heads kept as `archive/pr-NNNNNN` (C11). Run records have no
    cooldown: once the request is decided, each session offers to remove
    its own runs of it that nothing cites, and the declared or inferred
    build directories of those cited after inspecting the inferred ones
    (`test-run gc`, [evidence](evidence.md)) (E9; declared and inferred
    build directories *(Proposed)*).
12. **Withdrawal**: the user may withdraw a request; the integrator records
    it as a decision and moves the request to `closed/` *(Proposed, C19)*.
13. **No AI attribution** in commits, merges, or messages, unless the
    project chooses otherwise (C13; [parameters](../parameters.md)).

## Turns

| Latest message | Whose turn |
| --- | --- |
| request, reply | integrator: review |
| review | user: decide in the integrator's session |
| decision recorded, not yet carried out | integrator: merge or move the directory |
| decision: changes requested | requester: reply |
| decision: merged, rejected, or withdrawn | integrator: cleanup after the cooldown (C11) |
| cleanup | nobody: the request is finished |
