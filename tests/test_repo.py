"""Checks on the repository's own files.

The private-terms check reads `.private-terms` (one term per line, case
insensitive) if the file exists; it is kept out of version control, so a
public clone skips that check.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# A calling Git (rebase --exec, a hook) exports variables such as GIT_DIR that
# would point the tests' git commands at its repository instead of theirs.
for _var in subprocess.run(["git", "rev-parse", "--local-env-vars"], capture_output=True,
                           text=True, check=True).stdout.split():
    os.environ.pop(_var, None)


def tracked():
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True,
                         text=True, check=True).stdout.split()
    return [ROOT / f for f in out if (ROOT / f).is_file()]


class Repo(unittest.TestCase):
    def test_map_names_every_test_class(self):
        """Every class selector in the path table must resolve, in both directions."""
        tests = ROOT / "tests"
        mapped = set()
        for line in (tests / "MAP.md").read_text().splitlines():
            if line.startswith("|"):
                selection = line.split("|")[2]
                mapped.update(re.findall(r"`([^`]+)`", selection))

        def classes_in(suite):
            for test in suite:
                if isinstance(test, unittest.TestSuite):
                    yield from classes_in(test)
                else:
                    yield type(test).__module__ + "." + type(test).__qualname__

        discovered = unittest.TestLoader().discover(str(tests))
        self.assertEqual(mapped, set(classes_in(discovered)))

    def test_map_names_every_tool_module(self):
        """Directory fallbacks must not hide a new tool with no test selection."""
        rows = (ROOT / "tests/MAP.md").read_text().splitlines()
        paths = {path for row in rows if row.startswith("|")
                 for path in re.findall(r"`([^`]+)`", row.split("|")[1])}
        tools = ROOT / "project/bin"
        modules = [*tools.rglob("*.py"), *tools.iterdir(), *(ROOT / "bin").iterdir()]
        expected = {p.relative_to(ROOT).as_posix() for p in modules if p.is_file()}
        self.assertFalse(expected - paths, sorted(expected - paths))

    def test_select_reads_the_index_and_includes_both_paths_of_a_rename(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def git(*args):
                return subprocess.check_output(["git", "-C", root, *args], text=True)
            def selection(*args):
                return subprocess.check_output([root / "tests/select", *args], text=True).split()

            git("init", "-q")
            (root / "tests").mkdir()
            for name in ("MAP.md", "select"):
                shutil.copy(ROOT / "tests" / name, root / "tests" / name)
            request = root / "project/bin/lib/ptt_requests.py"
            request.parent.mkdir(parents=True)
            request.write_text("# requests\n")
            test = root / "tests/test_pair.py"
            original = ("class One:\n    def test_one(self):\n        pass\n\n"
                        "class Two:\n    def test_two(self):\n        pass\n")
            test.write_text(original)
            git("add", ".")
            git("-c", "user.name=test", "-c", "user.email=test@example.org",
                "commit", "-qm", "base")
            self.assertEqual(selection(), ["test_repo.Repo"])
            request.write_text("# changed\n")
            test.write_text(original.replace("pass", "return", 1))
            git("add", ".")
            test.write_text("invalid unstaged syntax!")
            (root / "tests/MAP.md").write_text("unstaged map")
            self.assertEqual(selection(), ["test_repo.Repo", "test_ptt.Requests", "test_ptt.Ptt",
                                           "test_pair.One"])
            test.write_text("import unittest\n" + original)
            git("add", "tests/test_pair.py")
            self.assertEqual(selection(), ["test_repo.Repo", "test_ptt.Requests", "test_ptt.Ptt",
                                           "test_pair"])
            git("mv", str(request), str(request.with_name("ptt_seed.py")))
            self.assertEqual(selection(), ["test_repo.Repo", "test_ptt.Requests", "test_ptt.Ptt",
                                           "test_ptt.Seed", "test_pair"])
            git("-c", "user.name=test", "-c", "user.email=test@example.org",
                "commit", "-qm", "move")
            self.assertEqual(selection(), ["test_repo.Repo"])
            self.assertIn("test_ptt.Requests", selection("HEAD^"))
            bad_base = subprocess.run([root / "tests/select", "--", "--help"], capture_output=True)
            self.assertNotEqual(bad_base.returncode, 0)
            self.assertEqual(bad_base.stdout, b"")
            odd_name = root / "tests/test_two words.py"
            odd_name.touch()
            git("add", str(odd_name))
            self.assertEqual(selection(), ["discover", "-s", "tests"])
            git("restore", "--staged", "--", str(odd_name))
            git("rm", "tests/test_pair.py")
            self.assertEqual(selection(), ["discover", "-s", "tests"])

    def test_tests_ignore_a_calling_gits_repository(self):
        # git rebase --exec and hooks export GIT_DIR; the tests' own git
        # commands must still reach only their temporary repositories
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["git", "init", "-q", d], check=True)
            caller = Path(d) / ".git"
            def snapshot():
                return {p.relative_to(caller): p.read_bytes()
                        for p in caller.rglob("*") if p.is_file()}
            before = snapshot()
            env = dict(os.environ, GIT_DIR=str(caller), GIT_WORK_TREE=d)
            r = subprocess.run([sys.executable, "-m", "unittest", "test_ptt.Ptt.test_task_lifecycle",
                                "test_tools.Workspace.test_list_states"], cwd=ROOT / "tests", env=env,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(snapshot(), before)

    def test_skill_frontmatter(self):
        for f in [ROOT / "SKILL.md", *sorted((ROOT / "project" / "skills").glob("*/SKILL.md.in"))]:
            text = f.read_text()
            self.assertTrue(text.startswith("---\n"), f)
            head = text[4:text.index("\n---\n", 4)].split("\n")
            fields = dict(line.split(": ", 1) for line in head)
            # the commands that write or draft records are the user's to run (A12)
            explicit = f.parent.name not in ("ptt-inbox", "ptt-whoami") and f.parent != ROOT
            self.assertEqual(sorted(fields), ["description", *(["disable-model-invocation"]
                                                              if explicit else []), "name"], f)
            if explicit:
                self.assertEqual(fields["disable-model-invocation"], "true", f)
            # and Codex's equivalent beside it, for the same commands
            policy = f.parent / "agents" / "openai.yaml"
            self.assertEqual(policy.read_text() if policy.exists() else None,
                             "policy:\n  allow_implicit_invocation: false\n" if explicit else None,
                             f)
            self.assertEqual(fields["name"], f.parent.name if f.parent != ROOT else "partitur")
            description = fields["description"]
            if description.startswith('"'):
                description = json.loads(description)
            else:
                self.assertNotIn(": ", description, f"{f}: quote YAML descriptions with colons")
            self.assertLessEqual(len(description), 1024, f)

    def test_record_approval_wording_agrees(self):
        """Rule A12: a command or an AtE naming the records approves them;
        taking only by /ptt-take. Every skill must say the same."""
        rules = " ".join((ROOT / "templates" / "rules.md").read_text().split())
        self.assertIn("or an AtE naming the records", rules)
        self.assertIn("Taking a role or task (`/ptt-take`) is approved only by the command", rules)
        for skill in sorted((ROOT / "project" / "skills").glob("ptt-*/SKILL.md.in")):
            text = " ".join(skill.read_text().split())
            if skill.parent.name == "ptt-take":
                self.assertIn("only this command, typed in the session that takes", text)
            else:
                self.assertIn("The command, or an AtE naming these records, approves", text,
                              skill.parent.name)

    def test_note_is_user_invoked_and_recipient_explains_its_understanding(self):
        skills = ROOT / "project/skills"
        note = " ".join((skills / "ptt-note/SKILL.md.in").read_text().split())
        self.assertIn("the work it proposes still needs AtE", note)
        self.assertIn("Show no draft or approval question first", note)
        self.assertIn("no summary of the note", note)
        self.assertIn("A correction goes in a new note", note)
        inbox = " ".join((skills / "ptt-inbox/SKILL.md.in").read_text().split())
        self.assertIn("first state in one or two sentences your understanding", inbox)
        self.assertIn("then what that means for your work", inbox)

    def test_user_direction_overrides_cleanup_limits(self):
        """T0010: ownership and head rules limit only what a session proposes
        by itself; what the user names, any session cleans up."""
        disk = " ".join((ROOT / "project" / "skills" / "ptt-disk" / "SKILL.md.in").read_text().split())
        self.assertIn("when the user names run records or a scratchpad to clean up, do it", disk)
        evidence = " ".join((ROOT / "flows" / "evidence.md").read_text().split())
        self.assertIn("when the user names run records or a scratchpad to clean up, any session does it",
                      evidence)
        for name in ("ptt-done", "ptt-leave", "ptt-pr-review", "ptt-pr-cleanup"):
            text = (ROOT / "project" / "skills" / name / "SKILL.md.in").read_text()
            self.assertIn("ptt-disk", text, name)
        # T0010 amendment 0008; T0030 moved the cleanup rules from the rules
        # block to ptt-disk, which the block names.
        rules = " ".join((ROOT / "templates" / "rules.md").read_text().split())
        self.assertIn("Removing run records follows `ptt-disk`.", rules)
        self.assertIn("`test-run new` records the run's creator (`by:`)", disk)
        self.assertIn("a run nobody cites may go whole and a cited one keeps all but its declared and inferred build directories", disk)
        # T0057 moved the `builds:` syntax from the rules block to the
        # tool's help, which a project receives (flows/ is not installed).
        self.assertNotIn("`builds:` accepts", rules)
        for path in ("project/bin/lib/test-run.py", "flows/evidence.md"):
            self.assertIn("relative to the run directory",
                          " ".join((ROOT / path).read_text().split()), path)
        self.assertIn("as static removal commands run only on the user's AtE", disk)
        self.assertIn("a task's: `worktrees/<task slug>`", rules)
        self.assertIn("`by:`", evidence)
        self.assertIn("worktrees/<task slug>", evidence)
        self.assertIn("Run all listed commands", disk)
        self.assertIn("inspect each inferred directory of your own runs", disk)
        self.assertIn("Run only declared build-directory commands", disk)

    def test_read_only_start_after_take_and_resume(self):
        """T0010 amendment 0004: after a take or resume, a session goes on
        read-only by itself; the rules block, the flow, and both skills agree."""
        def text(*parts):
            return " ".join(ROOT.joinpath(*parts).read_text().split())
        rules = text("templates", "rules.md")
        self.assertIn("After taking or resuming a role or task, a session goes on read-only by itself", rules)
        self.assertIn("goes on read-only by itself", text("flows", "authorization.md"))
        take = text("project", "skills", "ptt-take", "SKILL.md.in")
        for phrase in ("Then go on by yourself, read-only (rules file)",
                       "wait for AtE", "end with a decision list asking for AtE",
                       "`<records>/bin/pr gc`", "list what waits on it"):
            self.assertIn(phrase, take)
        resume = text("project", "skills", "ptt-resume", "SKILL.md.in")
        self.assertIn("Then go on read-only as after a take", resume)
        self.assertIn("what remains, from `status.md`", resume)

    def test_holder_tracks_resources_across_sessions(self):
        section = "Started outside the tools"
        for name in ("root-status.md", "integrator.md"):
            self.assertIn("## " + section, (ROOT / "templates" / name).read_text())
        skills = ROOT / "project" / "skills"
        for name, phrases in (
                ("ptt-take", ("Add the section on first use", "command, PID",
                              "purpose, and run id", "Strike the line")),
                ("ptt-resume", ("report each unstruck entry", "lacks the section")),
                ("ptt-handover", ("missing or stale entry as unfinished work",
                                  "Leave running items in place"))):
            text = " ".join((skills / name / "SKILL.md.in").read_text().split())
            for phrase in (section, *phrases):
                self.assertIn(phrase, text, name)

    def test_cleanup_outcomes_precede_done_and_leave(self):
        def skill(name):
            path = ROOT / "project" / "skills" / name / "SKILL.md.in"
            return " ".join(path.read_text().split())

        done = skill("ptt-done")
        steps = ("test-run gc --as <name>", 'Read "Started outside the tools"',
                 "Show both inventories", "only the user's approved actions",
                 "Write both outcomes", "ptt record -m", "ptt done <N>")
        positions = [done.index(step) for step in steps]
        self.assertEqual(positions, sorted(positions))
        leave = skill("ptt-leave")
        self.assertLess(leave.index("`/ptt-done` step 2"), leave.index("Write both outcomes"))
        self.assertLess(leave.index("Write both outcomes"), leave.index("ptt leave <name>"))
        close = skill("ptt-close")
        self.assertLess(close.index("If either outcome is missing or unsettled, recommend reopening"),
                        close.index("ptt close <N>"))

    def test_rename_leads_the_closing_actions_until_the_name_matches(self):
        expected = " ".join("""
            After a take or resume, while the session does not carry its recorded name,
            the report's closing list of the user's actions starts with the rename line
            (in this session (`<tool>`) type `/rename <name>`); a labelled decision
            message still ends with its `ALL1 AtE` line. Claude Code checks its name
            with `ListAgents` before each report and repeats the item until it matches;
            Codex and Antigravity, which cannot check, give it once.
        """.split())
        paths = ["project/skills/ptt-take/SKILL.md.in",
                 "project/skills/ptt-resume/SKILL.md.in"]
        for path in paths:
            self.assertIn(expected, " ".join((ROOT / path).read_text().split()), path)
        self.assertIn("Introduce any decision options with their own question line",
                      (ROOT / paths[0]).read_text())
        # T0030: the rules block keeps the trigger and names the skill.
        self.assertIn("until the session carries it, each report's list of the user's actions "
                      "starts with the printed `/rename` line (`ptt-take` step 4)",
                      " ".join((ROOT / "templates/rules.md").read_text().split()))

    def test_rules_block_fits_its_budget(self):
        """T0030: the block every session loads each turn stays within 16 KB,
        so that a project's own rules fit beside it under a 24,000-byte limit
        per rules file. Command steps belong in their skills."""
        text = (ROOT / "templates" / "rules.md").read_text()
        begin = text.index("<!-- partitur rules begin")
        end = text.index("<!-- partitur rules end -->") + len("<!-- partitur rules end -->")
        self.assertLessEqual(len(text[begin:end].encode()), 16384)

    def test_rewrite_report_is_in_the_reply_skill(self):
        """T0057: the block keeps the recovery tag, which applies before
        review too, and names the skill that says what a reply gives."""
        rules = " ".join((ROOT / "templates" / "rules.md").read_text().split())
        self.assertIn("first tag the old head `recovery/<reason>/<branch slug>`; "
                      "under review, the reply shows the rewrite (`ptt-pr-reply`).", rules)
        reply = " ".join((ROOT / "project/skills/ptt-pr-reply/SKILL.md.in").read_text().split())
        self.assertIn("after a rewrite give the new `base` if it changed, the old-to-new "
                      "SHA map, and a `git range-diff <base>..<old head> <base>..<new head>` "
                      "summary", reply)
        self.assertIn("include the recovery tag, old-to-new SHA map, and range-diff summary",
                      reply)

    def test_rules_ask_for_reasoning_that_holds_for_every_case(self):
        """T0057: an observed effect is evidence and stays; it is not enough
        by itself. The wording is the one the user approved."""
        principle = ("A change or proposal is right only when its reasoning holds for "
                     "every case it admits: name the invariant it relies on and check "
                     "it wherever the same pattern occurs. The cases observed to work, "
                     "a passing test included, are evidence, not proof.")
        rules = " ".join((ROOT / "templates" / "rules.md").read_text().split())
        self.assertIn("require exact equality only when the contract promises it. "
                      + principle, rules)
        evidence = " ".join((ROOT / "flows" / "evidence.md").read_text().split())
        self.assertIn("are evidence, not proof *(Proposed, E11)*", evidence)
        index = (ROOT / "rules.md").read_text()
        self.assertRegex(index, r"\| E11 \| A change or proposal is right only when "
                                r"[^|]* \| Proposed \|")

    def test_request_and_reply_state_invariant_and_search(self):
        """T0057: the author's side of E11, where a reviewer can check it."""
        def text(*parts):
            return " ".join(ROOT.joinpath(*parts).read_text().split())
        submit = text("project", "skills", "ptt-pr-submit", "SKILL.md.in")
        for phrase in ("For each change, name the invariant it relies on",
                       "not only the case you tried",
                       "search for the same pattern elsewhere",
                       "the others are listed in the request, unchanged",
                       "## Invariants Per change: the invariant it relies on",
                       "with the search used (command and result)",
                       "go under Open items, unchanged"):
            self.assertIn(phrase, submit)
        self.assertLess(submit.index("## Commits"), submit.index("## Invariants"))
        self.assertLess(submit.index("## Invariants"), submit.index("## Verification"))
        self.assertIn("For each added or changed commit, give its invariant and the "
                      "search for the same pattern, as in the request (`ptt-pr-submit`).",
                      text("project", "skills", "ptt-pr-reply", "SKILL.md.in"))
        self.assertIn("a reply does so for added or changed commits *(Proposed, E11)*",
                      text("flows", "requests.md"))

    def test_review_checks_invariant_and_search(self):
        """T0057: the reviewer's side of E11. The comment form stays as it
        is (the user's decision); the review gains the check."""
        def text(*parts):
            return " ".join(ROOT.joinpath(*parts).read_text().split())
        review = text("project", "skills", "ptt-pr-review", "SKILL.md.in")
        self.assertIn(
            "Check each invariant the request states (`## Invariants`): does it "
            "hold for every case the change admits, and does the stated search "
            "find every site of the pattern? Repeat or widen the search where in "
            "doubt. A case or site it misses is a required comment; a site "
            "outside the request goes to the designer in a note.", review)
        self.assertIn("C1 (required): <comment> C2 (optional): <comment>", review)
        self.assertIn("a site outside the request a note to the designer *(Proposed, E11)*",
                      text("flows", "requests.md"))

    def test_rules_name_commands_in_the_sessions_tool(self):
        rules = " ".join((ROOT / "templates" / "rules.md").read_text().split())
        self.assertIn("Name a command for the user in your own tool's notation.", rules)

    def test_rules_refuse_abnormal_rare_costly_inputs(self):
        """T0042: refuse such an input instead of building handling for it."""
        rules = " ".join((ROOT / "templates" / "rules.md").read_text().split())
        self.assertIn("keep the smallest implementation meeting the agreed contract. "
                      "Refuse an abnormal, rare input that is costly to handle, with a "
                      "clear error; where it cannot be refused, report it to the "
                      "designer instead of inventing handling.", rules)

    def test_rules_place_every_decision_on_a_request(self):
        """T0042: the place of the user's decisions stands on its own, so it
        covers a changes decision too, not only merging, closing, or moving."""
        rules = " ".join((ROOT / "templates" / "rules.md").read_text().split())
        self.assertIn("follows only the user's decision with AtE, recorded first. "
                      "The user decides in the integrator's session.", rules)

    def test_merge_order_is_stated_amended_and_reviewed(self):
        """T0013: charter order reaches review without becoming a take dependency."""
        def text(*parts):
            return " ".join(ROOT.joinpath(*parts).read_text().split())
        charter = text("templates", "charter.md")
        for phrase in ("## Merge order", "after: <task or request>", "reason:",
                       "cleared when:", "Independent of other open tasks.",
                       "`depends:` instead gates taking"):
            self.assertIn(phrase, charter)
        draft = text("project", "skills", "ptt-mktask", "SKILL.md.in")
        for phrase in ("Independent of other open tasks.", "Sub-designers",
                       "amends the waiting task", "its `after:` decides",
                       "`before:` in the other charter is only a pointer",
                       "no extra note to the holder", "already has a request submitted",
                       "`to: integrator`", "A merged request cannot be reordered"):
            self.assertIn(phrase, draft)
        review = text("project", "skills", "ptt-pr-review", "SKILL.md.in")
        for phrase in ("`Merge order` and all amendments", "pr list all", "pr show",
                       "actual file overlap", "<prerequisite merge commit> <head>",
                       "conflicting charter orders", "unforeseen overlap", "`to: designer`",
                       "the integrator does not change the order",
                       "A charter without the section is \"not stated\"",
                       "mergeable as to order", "reason still holding",
                       "Merge order: <mergeable as to order"):
            self.assertIn(phrase, review)
        for path in (("project", "skills", "ptt-mktask", "SKILL.md.in"), ("flows", "tasks.md")):
            wording = text(*path)
            self.assertIn("waiting task", wording)
            self.assertIn("`depends:` gates taking", wording)
        # T0057 removed the sentence from the rules block: the charter
        # template and `ptt-mktask`, asserted above, state it where the
        # holder and the designer read it.
        self.assertNotIn("gates taking", text("templates", "rules.md"))
        for path in (("project", "skills", "ptt-pr-review", "SKILL.md.in"), ("flows", "requests.md")):
            self.assertIn("the finding in the review", text(*path))
        self.assertIn("merge order with reasons and clearing conditions",
                      text("flows", "handoff.md"))

    def test_decision_list_wording_agrees(self):
        """Rule A13: the options follow their question line, never another
        numbered list; a number that is not an option is asked again."""
        def text(*parts):
            return " ".join(ROOT.joinpath(*parts).read_text().split())
        rules = text("templates", "rules.md")
        self.assertIn("right after its question line, never after another numbered list", rules)
        self.assertIn("An answer that is not an option (a number, a label, a bare number when "
                      "labels were shown), or an option 1 the user saw that is not the "
                      "recommendation, means the user may have seen another rendering", rules)
        flow = text("flows", "authorization.md")
        self.assertIn("The list follows its question line directly, never another numbered list", flow)
        self.assertIn("A number that is not an option means the user may have seen another rendering", flow)
        self.assertIn("right after its question line", text("INSTALL.md"))
        self.assertIn("decision list right after its question line", text("project", "skills", "ptt-close", "SKILL.md.in"))
        review = text("project", "skills", "ptt-pr-review", "SKILL.md.in")
        self.assertIn("decision list right after its question line, never after another numbered list", review)
        self.assertIn("one that is not an option: ask again", review)
        self.assertIn("an option number, a label, or `ALL1` with AtE", review)
        # T0010 amendment 0011: ALL1 takes every recommendation; not for one decision.
        self.assertIn("\"`ALL1 AtE`: accept every recommendation\"", rules)
        self.assertIn("(`ALL1 B2 AtE`: B takes 2, the rest 1)", rules)
        self.assertIn("A single decision has no labels and no `ALL1` line", rules)
        self.assertIn("A single decision has no labels and no `ALL1` line", flow)
        self.assertIn("`ALL1 AtE`: accept every recommendation ```", flow)
        for name in ("ptt-close", "ptt-pr-cleanup", "ptt-pr-reply", "ptt-pr-review"):
            self.assertIn("ALL1 AtE", text("project", "skills", name, "SKILL.md.in"), name)
        self.assertIn("`ALL1 AtE` line", text("INSTALL.md"))
        # T0017: labelled decisions stay within one topic.
        self.assertIn("Two or more decisions of one topic in one message are labelled", rules)
        self.assertIn("(`A1 B2 AtE`)", rules)
        self.assertIn("a bare number when labels were shown", rules)
        self.assertIn("Two or more decisions of one topic in one message are labelled", flow)
        self.assertIn("- A1 Request changes", flow)
        for name in ("ptt-close", "ptt-pr-cleanup", "ptt-pr-reply", "ptt-pr-review"):
            self.assertIn("rules file", text("project", "skills", name, "SKILL.md.in"))
            self.assertIn("A1", text("project", "skills", name, "SKILL.md.in"), name)
        self.assertIn("label them (`A1`, `B2`)", text("INSTALL.md"))

    def test_review_all_selects_one_request_per_repository_before_decisions(self):
        """T0020: batch the reviews across repositories, not the decisions."""
        review = " ".join((ROOT / "project/skills/ptt-pr-review/SKILL.md.in").read_text().split())
        for phrase in ('group requests "waiting for review" by repository',
                       "`Merge order` and amendments", "before selecting",
                       "select only the first request in that order",
                       "lowest request number when no order is stated",
                       "leave that repository waiting until its order is resolved",
                       "continue with independent repositories",
                       "`waits: rebase after PR N merges`; do not review it",
                       "for every selected request in the same run, before asking for any decision",
                       "overview line per request, reviewed or waiting",
                       "a later `all` selects again from the current states and merge order"):
            self.assertIn(phrase, review)
        self.assertNotIn('Review every request "waiting for review", lowest first', review)
        flow = " ".join((ROOT / "flows/requests.md").read_text().split())
        for phrase in ("first request per repository in merge order",
                       "lowest request number when no order is stated",
                       "`waits: rebase after PR N merges`",
                       "Finish recording the selected reviews before asking for decisions"):
            self.assertIn(phrase, flow)
        for name, selection, reply in (
                ("README.md", "first waiting request per repository",
                 "`/ptt-pr-reply` likewise handles one request per message"),
                ("README.zh-CN.md", "按合并顺序选取每个仓库的首个待审请求",
                 "`/ptt-pr-reply` 同样每条消息只处理一个请求")):
            wording = " ".join((ROOT / name).read_text().split())
            self.assertIn("`/ptt-pr-review all`", wording, name)
            self.assertIn(selection, wording, name)
            self.assertIn(reply, wording, name)

    def test_request_decisions_stay_in_separate_messages(self):
        for name in ("ptt-pr-review", "ptt-pr-reply"):
            wording = " ".join((ROOT / "project/skills" / name / "SKILL.md.in").read_text().split())
            for phrase in ("one request per message",
                           "Use a numbered decision list for one decision",
                           "For several decisions on that request, label each question",
                           "decisions about different requests in separate messages"):
                self.assertIn(phrase, wording, name)
        for skill in (ROOT / "project/skills").glob("*/SKILL.md.in"):
            wording = " ".join(skill.read_text().split())
            self.assertNotIn("For several requests in one message", wording, skill)
            self.assertNotIn("With `all`, or any other decision in the same message", wording, skill)

    def test_close_reopens_an_incomplete_done_report(self):
        text = " ".join((ROOT / "project/skills/ptt-close/SKILL.md.in").read_text().split())
        self.assertIn("`1. Reopen` (the missing criteria) / `2. No decision, discuss further`", text)
        self.assertNotIn("`2. Wait`", text)
        self.assertIn('ptt reopen <N> --as <name> --reason "<missing criteria>"', text)
        self.assertIn("Wait only when no done report exists", text)

    def test_reports_take_one_topic_at_a_time(self):
        """T0021 amendment 0003: preserve the full agreed reporting rule."""
        rules = " ".join((ROOT / "templates/rules.md").read_text().split())
        expected = " ".join("""
            - Report to the user one topic at a time, concise and to the
            point: cut words, never parts. Read a change before reporting it.
            Start with an overview, one line per topic (about 20 to 30 Chinese
            characters or 15 English words) saying what happened and who acts
            next (`PR 24 merged into master; T13 to send its done report`),
            never only that something changed; mark the topic taken up. Then
            that topic alone: its goal in one line, where it stands, and the
            user's part, one of:
              - None: why, and who drives the work now.
              - An action, only for what this session cannot do itself (typing
                in another session, `/clear`, `/rename`, `/ptt-take`, a
                terminal it cannot reach): where, and the exact text ready to
                paste (in session `<name>` (`<tool>`) type `<command>`; in a
                terminal in `<directory>` run `<command>`), checked against
                the command's own arguments; without such text, the steps and
                what to check. Records this session can write are a decision
                (above), never a command for the user to type.
              - A decision: first its conflict, two sides (X against Y),
                wording or behaviour, apart from the background; then the
                options resolving it, each with its cost and gain, as its own
                decision list. The next topic follows the user's answer.

              Use short IDs without leading zeros (`PR 24`, `T13`), name a
              request with its task (`PR 29 (T18)`), and name every subject;
              no pronoun without a clear antecedent.
        """.split())
        self.assertIn(expected + " - A decision list comes right after its question line,", rules)
        action = expected[expected.index("- An action,"):expected.index(" Records this session can write")]
        for name in ("ptt-take", "ptt-resume"):
            skill = ROOT / "project/skills" / name / "SKILL.md.in"
            self.assertIn(action, " ".join(skill.read_text().split()), name)
        for name in ("ptt-take", "ptt-resume", "ptt-inbox"):
            text = " ".join((ROOT / "project/skills" / name / "SKILL.md.in").read_text().split())
            self.assertIn("Report as the rules file says: an overview line per item, "
                          "then one topic at a time.", text, name)

    def test_brief_reads_the_holders_scope_before_reporting(self):
        """T0017 amendment 0002: a user-only briefing, without new records."""
        text = " ".join((ROOT / "project/skills/ptt-brief/SKILL.md.in").read_text().split())
        self.assertIn("`<records>/bin/ptt status --cleanup`",
                      (ROOT / "project/skills/ptt-status/SKILL.md.in").read_text())
        for phrase in ("`<records>/bin/ptt whoami`", "If no holder is bound here",
                       "`<records>/bin/ptt status --cleanup`",
                       "`<records>/bin/ptt inbox`", "Designer:", "Integrator:",
                       "Task holder:", "Read the status records and notes",
                       "`<records>/bin/pr show N`",
                       "Mark missing or unread evidence Unknown",
                       "never report a change you have not read",
                       "overview line per item, then one topic at a time",
                       "Mark the items waiting on the user",
                       "first item waiting on the user alone",
                       "giving the action or decision as the rules file says",
                       "If no item needs the user, say why and who drives the work now",
                       "write no status, note, review, decision, or other record",
                       "do not carry out the reported next steps"):
            self.assertIn(phrase, text)

        self.assertNotIn("pr list", text)

    def test_handover_skill_assesses_read_only_and_records_only_on_ate(self):
        """T0029: advisory, user-typed; facts without a verdict; three options;
        records only on AtE; never a commit of code, a decision, or a clear."""
        skill = ROOT / "project/skills/ptt-handover"
        text = " ".join((skill / "SKILL.md.in").read_text().split())
        self.assertIn("disable-model-invocation: true", text)
        self.assertIn("allow_implicit_invocation: false", (skill / "agents/openai.yaml").read_text())
        for phrase in ("here the command alone approves none: the assessment writes nothing",
                       "every record waits for the user's AtE",
                       "never commits code, decides for the user, or clears the session",
                       "Assess, read-only; write, commit, and run nothing that records",
                       "Agreed but unrecorded", "a review in progress and the step it stands at",
                       "an open discussion and its options", "uncommitted changes",
                       "`<records>/bin/ptt handover --check NAME`",
                       "Draw no verdict from the numbers", "a compaction is normal",
                       "drawn from the unfinished work alone", "- hand over now:",
                       "- defer until a named step is done",
                       "- no decision, discuss further.",
                       "On AtE for handing over, and only then:",
                       'a section "Unfinished" of the status record',
                       "never commit code here", "run `<records>/bin/ptt handover NAME`",
                       "`/clear`, then `/ptt-resume NAME`", "`$ptt-resume NAME`",
                       "On deferring, record nothing"):
            self.assertIn(phrase, text)
        before, _, after = text.partition("On AtE for handing over, and only then:")
        for writing in ("ptt record", "ptt handover NAME`"):
            self.assertNotIn(writing, before.replace("ptt handover --check", ""), writing)
            self.assertIn(writing, after)
        rules = " ".join((ROOT / "templates/rules.md").read_text().split())
        self.assertIn("The user may also ask at any time with `/ptt-handover`", rules)
        flow = " ".join((ROOT / "flows/handoff.md").read_text().split())
        self.assertIn("at any time, for a handover with `/ptt-handover`", flow)
        for readme in ("README.md", "README.zh-CN.md"):
            self.assertIn("`/ptt-handover`", (ROOT / readme).read_text(), readme)

    def test_atomic_history_is_defined_once_and_checked_by_content(self):
        def text(*parts):
            return " ".join(ROOT.joinpath(*parts).read_text().split())
        rules = text("templates", "rules.md")
        expected = " ".join("""
            Commits are atomic: each is one logical change, complete and
            minimal. Complete: everything the change needs, its tests and
            documentation included, is in it, and nothing of it lies in
            another commit. Minimal: it holds no other change that stands on
            its own, even one serving the same feature (a refactoring the
            feature needs is its own commit, before the feature). A request's
            history records these changes, not how the work went: a fixup,
            work in progress, a revert, a later commit changing what an
            earlier commit of the branch introduced, a per-step document
            entry, and the like are folded into the commit they belong to; a
            commit holding more than one change is split. When in doubt, keep
            commits separate: folding later is easier than splitting. Check
            the commits' content (`git log -p <main>..HEAD`), not only their
            files, and status, staged changes, and whitespace before
            committing. Each commit message gives its intent and effect,
            which the diff cannot show. No `Co-Authored-By` or other AI
            attribution in commit, merge, or request texts.
        """.split())
        self.assertEqual(rules.split("- Commits are atomic: ")[1].split(" ## ")[0],
                         expected.removeprefix("Commits are atomic: "))
        submit = text("project", "skills", "ptt-pr-submit", "SKILL.md.in")
        self.assertIn("and its history atomic (rules file; `git log -p <main>..HEAD`)", submit)
        reply = text("project", "skills", "ptt-pr-reply", "SKILL.md.in")
        self.assertIn("Code changes go on the same branch: a change to an existing commit "
                      "of the branch is folded into that commit, and only a new logical "
                      "change is a new commit (rules file, atomic commits); the branch "
                      "is checked as for submitting", reply)
        review = text("project", "skills", "ptt-pr-review", "SKILL.md.in")
        expected_review = " ".join("""
            and the history (`git log -p <base>..<head>`), against
            atomicity (rules file). The author keeps commits separate when in
            doubt; the review settles that doubt. For each commit ask: is it
            complete, or does a later commit of the branch change what it
            introduced, or does it need something that lies in another commit?
            Is it minimal, or does it hold a change that stands on its own? For
            each pair of neighbouring commits ask whether they are one change.
            Each message gives its commit's intent and effect (rules file). A
            history that breaks atomicity gets a required comment naming the
            commits and the result intended (fold with fixup/autosquash, or
            split); that means recommending changes. Commits the review finds
            no reason to fold
            stay separate. A claim that each commit builds and passes on its own
            needs a run of each commit.
        """.split())
        self.assertIn(expected_review, review)
        for wording in (submit, reply, review):
            self.assertNotIn("git log --stat", wording)
            self.assertNotIn("fold fixups, drop WIP", wording)
            self.assertNotIn("Messy history (", wording)

    def test_reply_is_drafted_and_released_by_its_own_commands(self):
        """Replies to a review: /ptt-pr-draft-reply writes nothing, /ptt-pr-reply
        releases; /ptt-pr-submit no longer replies."""
        skills = ROOT / "project" / "skills"
        def text(name):
            return " ".join((skills / name / "SKILL.md.in").read_text().split())
        self.assertNotIn("draft reply", text("ptt-pr-submit"))
        self.assertNotIn("`reply [N]`", text("ptt-pr-submit"))
        self.assertIn("Write nothing", text("ptt-pr-draft-reply"))
        self.assertIn("/ptt-pr-reply", text("ptt-pr-draft-reply"))
        self.assertIn("The decision authorizes the specified edits, tests and recorded reply", text("ptt-pr-reply"))
        self.assertIn("kind: reply", text("ptt-pr-reply"))

    def test_review_decision_and_author_exception_in_the_skills(self):
        def text(*parts):
            return " ".join(ROOT.joinpath(*parts).read_text().split())

        timing = text("templates", "pr-README.md")
        self.assertIn("the user decides in the integrator's session", timing)
        self.assertIn("named comments only", timing)
        self.assertIn("Requests already open at upgrade", timing)
        self.assertIn("Pult show the step as the author's", timing)
        self.assertIn("The author carries out decided changes and replies", text("templates", "rules.md"))
        draft = text("project", "skills", "ptt-pr-draft-reply", "SKILL.md.in")
        self.assertIn("Without a changes decision, wait", draft)
        self.assertIn("Write nothing: no file, no commit, no recorded message", draft)
        self.assertIn("folds, splits, additions, recovery tag", draft)
        reply = text("project", "skills", "ptt-pr-reply", "SKILL.md.in")
        self.assertIn("Wait for a recorded changes decision for this round", reply)
        self.assertIn("Report only departures from the approved changes", reply)
        self.assertIn("## Resulting commits", reply)
        self.assertIn("## Departures from the plan", reply)
        for wording in (draft, reply):
            self.assertIn("even if the request has not yet moved", wording)
            self.assertIn("infeasible or harmful", wording)
            self.assertIn("Write no note or record", wording)
            self.assertNotIn("{fill:", wording)
        inbox = text("project", "skills", "ptt-inbox", "SKILL.md.in")
        self.assertIn("carry out a recorded changes decision and reply", inbox)
        review = text("project", "skills", "ptt-pr-review", "SKILL.md.in")
        self.assertIn("Changes as in review R (recommended)", review)
        self.assertIn("Apply only named comments", review)
        self.assertNotIn("response:", review)
        self.assertNotIn("review_flow:", text("project", "skills", "ptt-pr-submit", "SKILL.md.in"))

    def test_user_docs_describe_the_same_review_reply_sequence(self):
        cases = {
            "README.md": ("in the integrator's session", "The author receives the changes decision"),
            "README.zh-CN.md": ("你，在集成者会话", "作者收到修改决定后执行"),
            "GETTING-STARTED.md": ("asks you directly in the same session", "implements the approved changes"),
            "GETTING-STARTED.zh-CN.md": ("集成者直接在当前会话问你", "执行获准的修改并记录回复"),
        }
        for name, (decision, reply) in cases.items():
            wording = " ".join((ROOT / name).read_text().split())
            self.assertLess(wording.index(decision), wording.index(reply), name)
            self.assertNotIn("review_flow: response", wording)

    def test_reviews_and_done_reports_keep_evidence_separate(self):
        def text(*parts):
            return " ".join(ROOT.joinpath(*parts).read_text().split())
        self.assertIn("Reviews and done reports state separately what machines checked "
                      "(Tested), what a model reviewed, and what the user approved; "
                      "none substitutes for another.", text("templates", "rules.md"))
        review = text("project", "skills", "ptt-pr-review", "SKILL.md.in")
        for heading in ("## Model review", "## Machine verification (Tested)",
                        "## User approval"):
            self.assertIn(heading, review)
        self.assertIn("mark a pending decision as pending", review)
        self.assertIn("Keep evidence separate (rules file, reviews and done reports)", review)
        done = text("project", "skills", "ptt-done", "SKILL.md.in")
        self.assertIn("criterion by criterion", done)
        self.assertIn("Keep machine verification (Tested), model review, and user approval "
                      "separate (rules file, reviews and done reports), with references for each", done)

    def test_charter_acceptance_checks_the_goal_itself(self):
        def text(*parts):
            return " ".join(ROOT.joinpath(*parts).read_text().split())
        self.assertIn("A task's acceptance criteria include at least one check of the goal "
                      "itself, expressed as a command where one exists, that observes the "
                      "outcome (what the user does and what then happens); implementation "
                      "checks, a page loaded, an artefact present, or a request accepted do "
                      "not establish that goal.", text("templates", "rules.md"))
        charter = text("templates", "charter.md").split("## Acceptance", 1)[1]
        self.assertIn("CHECK of the goal itself, as a command where one exists", charter)
        self.assertIn("expected result; rules file, goal acceptance", charter)
        draft = text("project", "skills", "ptt-mktask", "SKILL.md.in")
        self.assertIn("Include at least one check of the goal itself, as a command where "
                      "one exists, with its expected result (rules file, goal acceptance)", draft)
        # T0030 amendment 0003: acceptance observes the outcome, before submitting.
        self.assertIn("every function the Goal and Scope promise the user, each as an "
                      "observable outcome", draft)
        submit = text("project", "skills", "ptt-pr-submit", "SKILL.md.in")
        self.assertIn("Before submitting, observe each acceptance criterion the request "
                      "claims as its outcome", submit)
        self.assertIn("states per item what was observed and how", submit)
        review = text("project", "skills", "ptt-pr-review", "SKILL.md.in")
        self.assertIn("a proxy is a finding, a required comment", review)
        for wording in (submit, review):
            self.assertIn("a headless browser acting and `tmux capture-pane` checking the effect",
                          wording)
            self.assertIn("never as met on a proxy", wording)
        done = text("project", "skills", "ptt-done", "SKILL.md.in")
        self.assertIn("this step observes nothing new", done)
        self.assertIn("observed only on a proxy, is not met unless the user confirmed it", done)

    def test_required_review_overrides_record_the_users_reason(self):
        def text(*parts):
            return " ".join(ROOT.joinpath(*parts).read_text().split())
        self.assertIn("A decision that overrides a required review comment names the "
                      "comment ID and the user's reason; ask the user for a missing "
                      "reason before recording or carrying out the decision.",
                      text("templates", "rules.md"))
        review = text("project", "skills", "ptt-pr-review", "SKILL.md.in")
        self.assertIn("check for required comments being overridden (rules file)", review)
        self.assertIn("Merge anyway (give the comment IDs and your reason)", review)
        self.assertLess(review.index("Obtain any missing reason from the user"),
                        review.index("Then write `MMMM-decision.md`"))
        self.assertIn("## Required comment overrides", review)
        self.assertIn("Each overridden comment ID and the user's reason", review)

    def test_markdown_links_resolve(self):
        for f in tracked():
            if not f.name.endswith((".md", ".md.in")):
                continue
            for target in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", f.read_text()):
                if not target.startswith(("http://", "https://")):
                    self.assertTrue((f.parent / target).exists(), f"{f}: {target}")

    def test_cited_rule_ids_exist(self):
        index = (ROOT / "rules.md").read_text()
        known = set(re.findall(r"^\| ([A-Z]\d+[a-z]?) \|", index, re.M))
        self.assertGreater(len(known), 50)
        docs = [ROOT / "model.md", ROOT / "SKILL.md", ROOT / "INSTALL.md", ROOT / "CONTRIBUTING.md",
                *ROOT.glob("roles/*.md"), *ROOT.glob("flows/*.md")]
        for f in docs:
            for cited in re.findall(r"\b([A-GNT]\d{1,2}[ab]?)\b", f.read_text()):
                self.assertIn(cited, known, f"{f.relative_to(ROOT)} cites {cited}")

    def test_no_private_terms(self):
        terms_file = ROOT / ".private-terms"
        if not terms_file.exists():
            self.skipTest("no .private-terms file")
        terms = [t.strip().lower() for t in terms_file.read_text().splitlines() if t.strip()]
        for f in tracked():
            try:
                text = f.read_text().lower()
            except UnicodeDecodeError:
                continue
            for t in terms:
                self.assertNotIn(t, text, f"{f.relative_to(ROOT)} contains a private term")


if __name__ == "__main__":
    unittest.main()
