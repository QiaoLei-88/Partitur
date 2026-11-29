"""Tests for project/bin/ptt: roles, tasks, supervision, and concurrent claims,
in a temporary records repository.

Run: python3 -m unittest discover -s tests   (from the repository root)
"""
import json
import os
import re
import runpy
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from support import PROJECT_BIN, copy_tools, load_tool

HERE = Path(__file__).resolve().parent.parent

# A calling Git (rebase --exec, a hook) exports variables such as GIT_DIR that
# would point the tests' git commands at its repository instead of theirs.
for _var in subprocess.run(["git", "rev-parse", "--local-env-vars"], capture_output=True,
                           text=True, check=True).stdout.split():
    os.environ.pop(_var, None)


def run(*args, cwd=None, check=True, env=None, input=None):
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, env=env, input=input)
    if check and r.returncode:
        raise AssertionError(f"{args} failed: {r.stderr}")
    return r


def real_process(method):
    """Run this case's ptt calls with real process identity and lock ownership."""
    method.real_process = True
    return method


def setUpModule():
    template = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(template.cleanup)
    PttCase.template = Path(template.name)
    rec = PttCase.template / "workspace"
    codex = PttCase.template / "queue tools" / "codex"
    codex.parent.mkdir()
    codex.write_text("""#!/usr/bin/env python3
import json, sys, time
from pathlib import Path
root = Path(__file__).parent
with (root / 'calls.jsonl').open('a') as f:
    f.write(json.dumps(sys.argv[1:]) + '\\n')
mode = (root / 'mode').read_text() if (root / 'mode').exists() else '0'
if mode == 'timeout':
    time.sleep(30)
else:
    if mode != '0':
        print('queue rejected by test executable', file=sys.stderr)
    sys.exit(int(mode))
""")
    codex.chmod(0o755)
    (rec / "bin").mkdir(parents=True)
    copy_tools(rec / "bin", "ptt", "pr")
    (rec / "tasks").mkdir()
    shutil.copy(HERE / "templates" / "charter.md", rec / "tasks" / "charter-template.md")
    root = rec / "tasks" / "open" / "T0000-design"
    root.mkdir(parents=True)
    shutil.copy(HERE / "templates" / "root-charter.md", root / "charter.md")
    run("git", "-C", str(rec), "init", "-q", "-b", "master")
    run("git", "-C", str(rec), "config", "user.email", "t@example.org")
    run("git", "-C", str(rec), "config", "user.name", "t")
    run("git", "-C", str(rec), "add", "-A")
    run("git", "-C", str(rec), "commit", "-qm", "init")


class PttCase(unittest.TestCase):
    """An isolated copy of the shared records fixture for each test."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        shutil.copytree(self.template, self.root, dirs_exist_ok=True)
        self.rec = self.root / "workspace"
        self.codex = self.root / "queue tools" / "codex"

    def env(self, base=None, session=None):
        """The environment of a session with the given ID (none by default)."""
        env = dict(os.environ if base is None else base)
        for key in ("PTT_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID",
                    "CODEX_SESSION_ID", "ANTIGRAVITY_CONVERSATION_ID"):
            env.pop(key, None)
        # Synthetic UUIDs must never reach the user's real Codex installation.
        env["PTT_CODEX_COMMAND"] = (base or {}).get("PTT_CODEX_COMMAND", str(self.codex))
        env["PTT_CODEX_QUEUE_TIMEOUT"] = "1"
        if session:
            env["PTT_SESSION_ID"] = session
        return env

    def ptt(self, *args, check=True, env=None, session=None):
        env = self.env(env, session)
        script = str(self.rec / "bin" / "ptt")
        argv = [script, *map(os.fspath, args)]
        method = getattr(type(self), self._testMethodName, None)
        if os.environ.get("PARTITUR_TEST_SUBPROCESS") == "1" or getattr(method, "real_process", False):
            return run("python3", *argv, check=check, env=env)

        stdout, stderr = StringIO(), StringIO()
        code = 0
        with ExitStack() as restore:
            restore.callback(os.chdir, os.getcwd())
            restore.enter_context(patch.dict(os.environ, env, clear=True))
            restore.enter_context(patch.object(sys, "argv", argv))
            restore.enter_context(patch.object(sys, "path", [str(self.rec / "bin"), *sys.path[1:]]))
            restore.enter_context(patch.dict(sys.path_importer_cache))
            restore.enter_context(patch.object(sys, "dont_write_bytecode", True))
            restore.enter_context(patch.dict(sys.modules))
            sys.modules.pop("partitur_loader", None)  # import the loader from this fixture
            restore.enter_context(patch.object(sys, "stdin", StringIO()))
            restore.enter_context(redirect_stdout(stdout))
            restore.enter_context(redirect_stderr(stderr))
            try:
                runpy.run_path(script, run_name="__main__")
            except SystemExit as exit_:
                if isinstance(exit_.code, int):
                    code = exit_.code
                elif exit_.code is not None:
                    print(exit_.code, file=sys.stderr)
                    code = 1
            finally:
                if sys.stderr is not stderr:  # quiet inbox redirects to /dev/null
                    sys.stderr.close()
        result = subprocess.CompletedProcess(["python3", *argv], code, stdout.getvalue(), stderr.getvalue())
        if check and code:
            raise AssertionError(f"{result.args} failed: {result.stderr}")
        return result

    def fill(self, charter):
        charter.write_text(re.sub(r"\{\{[^}]*\}\}", "filled", charter.read_text()))

    def refused(self, *args, session=None):
        r = self.ptt(*args, check=False, session=session)
        self.assertNotEqual(r.returncode, 0, args)
        return r.stderr

    def designer(self):
        return self.ptt("take", "designer").stdout.strip()

    def task(self, slug, by, kind="track", depends=None, requests=1):
        extra = ["--depends", depends] if depends else []
        if kind == "worker":
            extra.extend(["--requests", str(requests)])
        path = Path(self.ptt("mktask", slug, "--as", by, "--kind", kind, *extra).stdout.strip())
        self.fill(path)
        number = path.parent.name.split("-")[0]
        self.ptt("ready", number, "--as", by)
        return number

    def request_pins(self):
        """Register a real two-commit repository for request and reply fixtures."""
        code = self.root / "code"
        run("git", "init", "-q", "-b", "master", str(code))
        run("git", "-C", code, "config", "user.name", "Test")
        run("git", "-C", code, "config", "user.email", "test@example.org")
        run("git", "-C", code, "commit", "--allow-empty", "-qm", "base")
        base = run("git", "-C", code, "rev-parse", "HEAD").stdout.strip()
        run("git", "-C", code, "checkout", "-qb", "topic")
        run("git", "-C", code, "commit", "--allow-empty", "-qm", "topic", "-m", "Give the request a change.")
        head = run("git", "-C", code, "rev-parse", "HEAD").stdout.strip()
        table = self.rec / "pr/repos"
        table.parent.mkdir(exist_ok=True)
        table.write_text("code code master\n")
        self.ptt("record", "-m", "register code", str(table))
        return f"repo: code\nbase: {base}\nhead: {head}"

    def status_row(self, item, step, actor, seen):
        data = json.loads(self.ptt("status", "--json").stdout)
        self.assertEqual(data["format"], 2)
        row, = (r for r in data["rows"] if r["item"] == item)
        self.assertEqual((row["step"], row["actor"], row["seen"]), (step, actor, seen))
        if actor != "user" or not item.startswith("PR "):
            self.assertIsNone(row["detail"])
        text = self.ptt("status").stdout
        heading = "Waiting on " + ("the user" if actor == "user" else actor)
        visibility = {True: "seen", False: "unseen", None: "no read receipt"}[seen]
        section = text.split(heading + "\n", 1)[1].split("\nWaiting on ")[0]
        self.assertIn(f"  {item}: {step} ({visibility})", section)
        if row["carry"]:
            self.assertIn(row["carry"], text)
        else:
            self.assertIsNot(seen, False)
        return row

    def queue_calls(self):
        log = self.codex.parent / "calls.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


class Ptt(PttCase):
    """Shared records behavior, command dispatch and cross-command workflows."""

    def test_task_lifecycle(self):
        d = self.designer()
        self.assertIn("not a designer", self.refused("mktask", "x", "--as", "track-9"))
        path = Path(self.ptt("mktask", "wall-distance", "--as", d).stdout.strip())
        self.assertEqual(path.parent.name, "T0001-wall-distance")
        self.assertIn("kind: track", path.read_text())
        self.assertIn("Task T0001", path.read_text())
        self.assertIn("draft", self.refused("take", "T0001"))
        self.assertIn("placeholders", self.refused("ready", "T0001", "--as", d))
        self.fill(path)
        self.ptt("ready", "wall-distance", "--as", d)
        self.assertIn("is T0001-wall-distance", self.refused("take", "T0001-other"))
        holder = self.ptt("take", "wall-distance").stdout.strip()
        self.assertEqual(holder, "track-T0001")
        self.assertIn("held by track-T0001", self.refused("take", "T0001"))
        self.assertTrue((path.parent / "status.md").exists())
        me = self.ptt("whoami", holder).stdout
        self.assertIn("supervisor designer-g1", me)
        self.assertIn("no done report", self.refused("close", "T0001", "--as", d))
        self.ptt("done", "T0001", "--as", holder, "--requests", "000003")
        self.assertIn("reports done", self.ptt("inbox", d).stdout)
        self.assertIn("does not supervise", self.refused("close", "T0001", "--as", "integrator-1"))
        closed = self.ptt("close", "T0001", "--as", d)
        self.assertIn("A tasks/done/T0001-wall-distance/0004-close.md", closed.stderr)
        self.assertIn("R100 tasks/open/T0001-wall-distance/charter.md -> "
                      "tasks/done/T0001-wall-distance/charter.md", closed.stderr)
        self.assertIn("R100 tasks/open/T0001-wall-distance/status.md -> "
                      "tasks/done/T0001-wall-distance/status.md", closed.stderr)
        self.assertTrue((self.rec / "tasks" / "done" / "T0001-wall-distance").is_dir())
        listing = self.ptt("tasks", "--all").stdout
        self.assertIn("closed", listing)
        self.assertNotIn("done reported", listing)
        self.assertIn("holds nothing", self.ptt("whoami", holder).stdout)
        for args in (("done", "1", "--as", holder), ("reopen", "1", "--as", d, "--reason", "x"),
                     ("amend", "1", "--as", d, "--text", "x"), ("take", "1"),
                     ("cancel", "1", "--as", d, "--reason", "x")):
            self.refused(*args)
        log = run("git", "-C", str(self.rec), "log", "--format=%s").stdout
        self.assertIn("task T0001: taken by track-T0001", log)
        self.assertEqual(run("git", "-C", str(self.rec), "status", "--porcelain").stdout, "")

    def test_writing_commands_share_one_post_commit_diff(self):
        def measured(args, session, validation):
            trace = self.root / (args[0] + ".trace")
            env = dict(self.env(session=session), GIT_TRACE2_EVENT=str(trace))
            result = run(sys.executable, self.rec / "bin/ptt", *args, env=env)
            events = [json.loads(line) for line in trace.read_text().splitlines()]
            kinds = [e["name"] for e in events if e["event"] == "cmd_name"]
            # Git 2.28 calls its automatic maintenance child gc.
            kinds = ["maintenance" if k == "gc" else k for k in kinds]
            required = ["rev-parse", *validation, "add", "diff", "commit", "maintenance", "diff-tree"]
            self.assertEqual(kinds, required)
            self.assertEqual(sum(e["event"] == "start" for e in events), len(required))
            return result.stdout.strip()

        designer = self.ptt("take", "designer", session="D").stdout.strip()
        integrator = self.ptt("take", "integrator", session="I").stdout.strip()
        number = self.task("probe", designer, kind="worker")
        worker = measured(["take", number], "W", [])
        status = self.rec / "tasks/open/T0001-probe/status.md"
        status.write_text(status.read_text() + "\nUpdate.\n")
        measured(["record", "--as", worker, "-m", "update", str(status)], "W", ["cat-file", "status"])
        pins = self.request_pins()
        req = self.rec / "pr/open/000001-probe"
        req.mkdir(parents=True)
        (req / "0001-request.md").write_text(
            f"---\nkind: request\nsession: {worker}\ntask: {number}\n{pins}\n---\n")
        self.ptt("record", "--as", worker, "-m", "request", str(req), session="W")
        measured(["pr-settle", "merged", "1", "--as", integrator, "-m", "pr 000001: merged as cafe1234"],
                 "I", ["status", "ls-files"])
        self.ptt("done", number, "--as", worker, session="W")
        measured(["close", number, "--as", designer], "D", ["status", "ls-files"])

    def test_notes_on_unfilled_root_and_missing_integrator(self):
        r = self.ptt("take", "designer")
        self.assertEqual(r.stdout.strip(), "designer-g1")
        self.assertIn("T0000 is not filled in yet (charter.md", r.stderr)
        self.assertIn("fill them in place", r.stderr)
        self.assertIn("no session holds the integrator role", r.stderr)
        req = self.rec / "pr" / "open" / "000001-x"
        req.mkdir(parents=True)
        pins = self.request_pins()
        (req / "0001-request.md").write_text(f"---\n{pins}\n---\n")
        r = self.ptt("record", "-m", "submit", str(req))
        self.assertIn("request 000001-x waits", r.stderr)
        (req / "0002-review.md").write_text("x\n")
        self.assertNotIn("integrator", self.ptt("record", "-m", "review", str(req)).stderr)
        self.ptt("take", "integrator")
        req2 = self.rec / "pr" / "open" / "000002-y"
        req2.mkdir()
        (req2 / "0001-request.md").write_text(f"---\n{pins}\n---\n")
        self.assertNotIn("note:", self.ptt("record", "-m", "submit", str(req2)).stderr)
        self.ptt("leave", "designer-g1")
        charter = self.rec / "tasks" / "open" / "T0000-design" / "charter.md"
        self.fill(charter)
        self.fill(charter.parent / "status.md")
        self.ptt("record", "-m", "fill", str(charter.parent))
        self.assertNotIn("note:", self.ptt("take", "designer", session="S").stderr)

    def test_writes_report_path_and_commit(self):
        """Every record names what it wrote and the records commit, on
        standard error; standard output stays what scripts read."""
        d = self.designer()
        n = self.task("probe", d)
        r = self.ptt("amend", n, "--as", d, "--text", "scope narrowed")
        head = run("git", "-C", str(self.rec), "rev-parse", "--short", "HEAD").stdout.strip()
        self.assertEqual(r.stderr, f"recorded {head}: A tasks/open/T0001-probe/0002-amend.md\n")
        holder = self.ptt("take", n)
        self.assertRegex(holder.stderr, r"recorded [0-9a-f]+: A tasks/open/T0001-probe/0003-take.md, "
                         r"A tasks/open/T0001-probe/status.md\n")
        self.assertEqual(holder.stdout.strip(), "track-T0001")

    def test_record_report_failure_keeps_committed_files(self):
        ptt = load_tool(self.rec / "bin", "ptt")
        git = ptt["git"]
        def fail_listing(*args, **kwargs):
            if args[0] == "diff-tree":
                raise SystemExit("listing failed")
            return git(*args, **kwargs)
        ptt["record"].__globals__["git"] = fail_listing
        note = self.rec / "note.md"
        note.write_text("keep this\n")
        with ptt["lock"](), self.assertRaisesRegex(SystemExit, "listing failed"):
            ptt["record"]("keep committed note", add=[note], created=[note])
        self.assertEqual(note.read_text(), "keep this\n")
        self.assertEqual(run("git", "-C", str(self.rec), "show", "HEAD:note.md").stdout, "keep this\n")
        self.assertEqual(run("git", "-C", str(self.rec), "status", "--porcelain").stdout, "")

    def test_earlier_formats_and_missing_root_refused(self):
        old = self.rec / "tasks" / "open" / "0001-old"
        old.mkdir()
        self.assertIn("earlier Partitur format", self.refused("tasks"))
        old.rmdir()
        roles = self.rec / "roles" / "designer"
        roles.mkdir(parents=True)
        (roles / "0001-take.md").write_text("---\nby: designer-g1\n---\n")
        self.assertIn("roles/designer/", self.refused("who"))
        shutil.rmtree(roles)
        shutil.rmtree(self.rec / "tasks" / "open" / "T0000-design")
        self.assertIn("run Partitur's install", self.refused("take", "designer"))

    @real_process
    def test_take_and_cancel_race_stays_consistent(self):
        d = self.designer()
        for k in range(6):
            n = self.task(f"r{k}", d)
            ptt = str(self.rec / "bin" / "ptt")
            procs = [subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                      env=self.env())
                     for cmd in (["python3", ptt, "take", n],
                                 ["python3", ptt, "cancel", n, "--as", d, "--reason", "x"])]
            codes = [p.communicate() and p.returncode for p in procs]
            self.assertEqual(sorted(codes)[0], 0)
            self.assertNotEqual(sorted(codes)[1], 0, codes)
            line = [l for l in self.ptt("tasks", "--all").stdout.splitlines() if l.startswith(n)][0]
            self.assertIn("cancelled" if codes[1] == 0 else "held", line)
        self.assertEqual(run("git", "-C", str(self.rec), "status", "--porcelain").stdout, "")

    @real_process
    def test_record_alongside_task_changes(self):
        d = self.designer()
        notes = self.rec / "notes.txt"
        script = ("for i in $(seq 40); do echo $i >> notes.txt; "
                  f"python3 {self.rec / 'bin' / 'ptt'} record -m n$i notes.txt >/dev/null; done")
        loop = subprocess.Popen(["sh", "-c", script], cwd=self.rec, stderr=subprocess.PIPE,
                                text=True)
        for k in range(12):
            self.ptt("mktask", f"s{k}", "--as", d)
        errors = [x for x in loop.communicate()[1].splitlines() if not x.startswith("recorded ")]
        self.assertEqual(errors, [])
        git = lambda *a: run("git", "-C", str(self.rec), *a).stdout
        tracked = git("ls-tree", "-r", "--name-only", "HEAD")
        for k in range(12):
            self.assertIn(f"tasks/open/T{k + 1:04d}-s{k}/charter.md", tracked)
        self.assertEqual(git("status", "--porcelain"), "")
        self.assertEqual(git("log", "-1", "--format=%s", "--", "notes.txt").strip(), "n40")
        self.assertEqual(loop.returncode, 0)

    @real_process
    def test_failed_record_leaves_nothing(self):
        d = self.designer()
        (self.rec / ".git" / "index.lock").write_text("")
        env = dict(os.environ, PTT_LOCK_WAIT="0.5")
        r = run("python3", str(self.rec / "bin" / "ptt"), "mktask", "x", "--as", d,
                check=False, env=env)
        (self.rec / ".git" / "index.lock").unlink()
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((self.rec / "tasks" / "open" / "T0001-x").exists())
        self.assertEqual(run("git", "-C", str(self.rec), "status", "--porcelain").stdout, "")

    def test_records_worktree(self):
        wt = self.root / "wt"
        run("git", "-C", str(self.rec), "worktree", "add", "-q", str(wt))
        r = run("python3", str(wt / "bin" / "ptt"), "take", "designer", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("primary checkout", r.stderr)
        self.assertEqual(run("git", "-C", str(wt), "status", "--porcelain").stdout, "")

    def test_hints_name_commands_in_the_calling_tools_notation(self):
        """`/ptt-...` in Claude Code and Antigravity, `$ptt-...` in Codex, both when the
        tool is unknown (PTT_SESSION_ID alone, or no session variable)."""
        claude, codex = "/{}", "${}"
        both = "/{0} in Claude Code or Antigravity, ${0} in Codex"
        (self.rec / "project-code").write_text("prtr\n")
        for key, form in (("CLAUDE_CODE_SESSION_ID", claude), ("CODEX_THREAD_ID", codex),
                          ("CODEX_SESSION_ID", codex), ("ANTIGRAVITY_CONVERSATION_ID", claude),
                          ("PTT_SESSION_ID", both), (None, both)):
            with self.subTest(key=key):
                env_a = dict(self.env(), **({key: "A"} if key else {}))
                env_b = dict(self.env(), **({key: "B"} if key else {}))

                def native(*args, env=env_a, check=True):
                    return run("python3", str(self.rec / "bin" / "ptt"), *args,
                               env=env, check=check)

                holder = native("take", "integrator").stdout.strip()
                if key:
                    refusal = native("leave", holder, env=env_b, check=False).stderr
                    self.assertIn(f"continues {holder} in a new conversation, run "
                                  f"`ptt resume {holder}` first "
                                  f"({form.format(f'ptt-resume {holder}')})", refusal)
                    self.assertNotIn("/clear", refusal)
                handover = native("handover", holder).stdout
                if key:
                    generation = holder.split("-")[-1]
                    self.assertIn(f"/rename prtr-intg-{generation}-a-handed\n", handover)
                    self.assertEqual("internal conversation title" in handover,
                                     key == "ANTIGRAVITY_CONVERSATION_ID")
                else:
                    self.assertNotIn("/rename", handover)
                self.assertIn(f"`ptt resume {holder}` ({form.format(f'ptt-resume {holder}')})",
                              handover)
                native("leave", holder)

    def test_session_environment_precedence(self):
        keys = ("PTT_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID",
                "CODEX_SESSION_ID", "ANTIGRAVITY_CONVERSATION_ID")
        env = dict(self.env(), **{key: key for key in keys})
        ptt = ["python3", str(self.rec / "bin" / "ptt")]
        for key in (*keys, None):
            with self.subTest(key=key):
                holder = run(*ptt, "take", "integrator", env=env).stdout.strip()
                take = sorted((self.rec / "roles" / "integrator").glob("*-take.md"))[-1]
                if key is None:
                    self.assertNotIn("session_id:", take.read_text())
                else:
                    self.assertIn(f"\nsession_id: {key}\n", take.read_text())
                run(*ptt, "leave", holder, env=env)
                if key is not None:
                    env[key] = ""

    def test_batched_inbox_baselines_match_snapshot_differences(self):
        git = lambda *cmd: run("git", "-C", str(self.rec), *cmd).stdout.strip()
        first = git("rev-parse", "HEAD")
        directory = self.rec / "pr/open/000001-probe"
        directory.mkdir(parents=True)
        request = directory / "0001-request.md"
        request.write_text("original\n")
        git("add", "pr")
        git("commit", "-qm", "request")
        second = git("rev-parse", "HEAD")
        request.write_text("different\n")
        git("commit", "-qam", "edit")
        third = git("rev-parse", "HEAD")
        request.write_text("original\n")
        moved = self.rec / "pr/merged" / directory.name
        moved.parent.mkdir()
        directory.rename(moved)
        git("add", "pr")
        git("commit", "-qm", "move and restore")
        module = load_tool(self.rec / "bin", "ptt")
        head = git("rev-parse", "HEAD")

        def snapshot(revision):
            paths = [f"pr/{place}/{directory.name}/{request.name}" for place in ("open", "merged")]
            entries = git("ls-tree", "-r", revision, "--", *paths).splitlines()
            if not entries:
                return None
            self.assertEqual(len(entries), 1)
            metadata, path = entries[0].split("\t", 1)
            return Path(path).parts[1], metadata.split()[2]

        baselines = [first, second, third, head, second]
        actual = module["holder_diffs"](baselines)
        for base in baselines:
            before, after = actual[base]
            key = ("pr", directory.name, request.name)
            old = snapshot(base)
            new = snapshot(head)
            if base == head:
                self.assertEqual((before, after), ({}, {}))
            else:
                self.assertEqual((before.get(key), after[key]), (old, new))
        self.assertEqual(actual[second][0][key][1], actual[second][1][key][1])
        self.assertNotEqual(actual[third][0][key][1], actual[third][1][key][1])

    def test_status_readers_share_the_same_record_during_a_cache_miss(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        tool = load_tool(self.rec / "bin", "ptt")
        record = self.rec / "item.md"
        started, second_reader = Event(), Event()
        calls = []

        def read(path):
            calls.append(path)
            started.set()
            self.assertTrue(second_reader.wait(5))
            time.sleep(0.05)  # let the second reader reach the outstanding miss
            return "---\nby: me\n---\nbody"

        def body():
            second_reader.set()
            return tool["record_text"](record)

        with patch.object(Path, "read_text", read), ThreadPoolExecutor(max_workers=2) as pool:
            fields = pool.submit(tool["front_matter"], record)
            self.assertTrue(started.wait(5))
            text = pool.submit(body)
            self.assertEqual(fields.result(), ({"by": "me"}, "body"))
            self.assertTrue(text.result().endswith("body"))
            self.assertEqual(calls, [record])
        record.write_text("new")
        tool["clear_record_caches"]()
        self.assertEqual(tool["record_text"](record), "new")

    def test_claude_cancel_after_ended_hold_has_no_second_notice(self):
        (self.rec / "project-code").write_text("prtr\n")
        sd = "00000000-0000-4000-8000-00000000dddd"
        sw = "00000000-0000-4000-8000-00000000eeee"
        d = self.ptt("take", "designer", session=sd).stdout.strip()
        for ending in ("free", "leave"):
            with self.subTest(ending=ending):
                n = self.task(ending, d)
                w = self.ptt("take", n, session=sw).stdout.strip()
                if ending == "free":
                    result = self.ptt("free", n, "--as", d, "--force", "--reason", "gone",
                                      session=sd)
                else:
                    self.ptt("leave", w, session=sw)
                    result = self.ptt("approve-leave", n, "--as", d, session=sd)
                prefix = f"prtr-trck-t{int(n[1:])}"
                self.assertEqual(result.stderr.count(f"nudge: {prefix}-00eeee (Claude Code):"), 1)
                self.ptt("inbox", "--quiet", session=sw)
                result = self.ptt("cancel", n, "--as", d, "--reason", "unneeded", session=sd)
                self.assertNotIn("nudge:", result.stderr)
                self.assertNotIn("carry:", result.stderr)
                out = self.ptt("inbox", "--quiet", session=sw).stdout
                self.assertIn(f"/rename {prefix}-cancelled\n", out)
                self.assertEqual(self.ptt("inbox", "--quiet", session=sw).stdout, "")

    def test_status_token_covers_writing_commands(self):
        def status():
            return json.loads(self.ptt("status", "--json").stdout)

        token = Path(status()["status_token_path"])
        self.assertTrue(token.is_absolute())
        self.assertFalse(token.exists())
        commands = set()

        def observe(*args, session=None, changes_token=True):
            with self.subTest(args=args):
                commands.add(args[0])
                before = status()
                old = token.read_bytes() if token.exists() else None
                result = self.ptt(*args, session=session).stdout.strip()
                new = token.read_bytes()
                if status() != before:
                    self.assertNotEqual(old, new, "status changed without a new token")
                self.assertEqual(old != new, changes_token)
                return result

        d = observe("take", "designer", session="D")
        observe("seed-live")
        observe("seed-live", changes_token=False)
        charter = Path(observe("mktask", "probe", "--as", d))
        self.fill(charter)
        observe("ready", "1", "--as", d)
        holder = observe("take", "1", session="W")
        observe("amend", "1", "--as", d, "--text", "more")
        observe("inbox", "--quiet", session="W")
        observe("inbox", "--quiet", session="W", changes_token=False)
        observe("adopt", "1", "3", "--as", holder)
        observe("handover", holder, session="W")
        observe("resume", holder, session="X")
        observe("leave", holder)
        observe("approve-leave", "1", "--as", d)
        observe("inbox", "--quiet", session="X")  # the ended holder's mark
        holder = observe("take", "1")
        observe("done", "1", "--as", holder)
        observe("reopen", "1", "--as", d, "--reason", "more work")
        observe("done", "1", "--as", holder)
        observe("close", "1", "--as", d)

        charter = Path(observe("mktask", "another", "--as", d))
        self.fill(charter)
        observe("ready", "2", "--as", d)
        observe("take", "2")
        observe("free", "2", "--as", d, "--reason", "gone", "--force")
        observe("cancel", "2", "--as", d, "--reason", "withdrawn")
        observe("handover", d, session="D")
        pins = self.request_pins()
        request = self.rec / "pr/open/000001-example/0001-request.md"
        request.parent.mkdir(parents=True)
        request.write_text(f"---\n{pins}\n---\n")
        observe("record", "-m", "submit", str(request), "--as", d)
        observe("resume", changes_token=False)  # the preceding write already removed the handover
        observe("pr-settle", "closed", "1", "-m", "withdraw")
        observe("nudges", "off")
        (self.rec / ".git/ptt.lock.d").mkdir()
        observe("unlock", "--force", changes_token=False)

        for args in (("status",), ("who",), ("whoami", d), ("show", "1"), ("tasks",),
                     ("nudges",), ("resume",)):
            observe(*args, changes_token=False)
        tool = load_tool(self.rec / "bin", "ptt")
        self.assertEqual(commands, {name[4:].replace("_", "-") for name in tool
                                    if name.startswith("cmd_")})

    def test_handover_ranges_match_git_with_multiple_bases_and_a_merge(self):
        # A side branch can be the marker's base even after records history moves.
        module = load_tool(self.rec / "bin", "ptt")

        def git(*args):
            return run("git", "-C", str(self.rec), *args).stdout.strip()

        root = git("rev-parse", "HEAD")
        git("checkout", "-qb", "side")
        git("commit", "--allow-empty", "-qm", "side write", "-m", "by worker-T0001.2")
        side = git("rev-parse", "HEAD")
        git("checkout", "-q", "master")
        git("commit", "--allow-empty", "-qm", "main write", "-m", "by worker-T0001)")
        main = git("rev-parse", "HEAD")
        bases = {"worker-T0001": side, "worker-T0001.2": main, "worker-T0001.3": root,
                 "worker-T0002": "f" * 40}
        check = module["unchanged_handovers"]
        for merge in (False, True):
            if merge:
                git("merge", "-q", "--no-ff", "--no-edit", "side")
            head = git("rev-parse", "HEAD")
            for subset in (bases, {name: side for name in bases}):
                expected = {name for name, base in subset.items() if base != "f" * 40 and
                            not git("log", "-1", "--format=%H", "-E", "--grep",
                                    module["write_pattern"](name), f"{base}..{head}")}
                with patch("subprocess.Popen", wraps=subprocess.Popen) as commands:
                    self.assertEqual(check(head, subset), expected)
                    self.assertEqual(commands.call_count, 1)

    def test_session_name_codes(self):
        ptt = load_tool(self.rec / "bin", "ptt")
        for word, code in (("Partitur", "prtr"), ("Fynamiq", "fnmq"), ("Wobbleggs", "wblg"),
                           ("iConverge", "icnv"), ("abc", "abc"), ("Ab-c", "abc"),
                           ("worker", "wrkr"), ("track", "trck"), ("design", "dsgn")):
            self.assertEqual(ptt["short_code"](word), code, word)
        for holder, code in (("designer-g1", "dsgn-g1"), ("integrator-1", "intg-1"),
                             ("worker-T0008", "wrkr-t8"), ("worker-T0008-2", "wrkr-t8-2"),
                             ("track-T0007.1", "trck-t7.1"), ("design-T0012-3", "dsgn-t12-3")):
            self.assertEqual(ptt["holder_code"](holder), code, holder)
        self.assertEqual(ptt["project_code"](), ptt["short_code"](self.root.name))
        (self.rec / "project-code").write_text("Mine\n")
        self.assertEqual(ptt["project_code"](), "mine")
        (self.rec / "project-code").write_text("my code\n")
        with self.assertRaises(SystemExit):
            ptt["project_code"]()

    def test_nudge_targets_per_event_kind(self):
        (self.rec / "project-code").write_text("prtr\n")
        sd, sw, si = (f"00000000-0000-4000-8000-0000000{x}" for x in ("0d0d0", "0eeee", "0abcd"))
        d = self.ptt("take", "designer", session=sd).stdout.strip()
        n = self.task("probe", d)
        w = self.ptt("take", n, session=sw).stdout.strip()
        i = self.ptt("take", "integrator", session=si).stdout.strip()
        names = {d: "prtr-dsgn-g1-00d0d0", w: "prtr-trck-t1-00eeee", i: "prtr-intg-1-00abcd"}

        def nudged(r):
            found = re.findall(r"^nudge: (\S+) \(Claude Code\): new in your inbox "
                               r"\(records [0-9a-f]+\); run "
                               r"`workspace/bin/ptt inbox (\S+)`$", r.stderr, re.M)
            if found:
                for phrase in ("one nudge per target per turn", "its latest records commit",
                               "subscribe once with SendMessage notify_when_idle (no message)",
                               "on its idle notice", "if `ptt nudges` still says on",
                               "one line: nudged <session> (records <commit>)",
                               "No report or new topic"):
                    self.assertIn(phrase, r.stderr)
            for session, holder in found:
                self.assertEqual(session, names[holder])
            return [holder for _, holder in found]
        # an amendment, to the holder; never to the writer
        self.assertEqual(nudged(self.ptt("amend", n, "--as", d, "--text", "x", session=sd)), [w])
        # a subordinate's status update: none
        status = self.rec / "tasks" / "open" / "T0001-probe" / "status.md"
        status.write_text("progress\n")
        self.assertEqual(nudged(self.ptt("record", "-m", "s", str(status), session=sw)), [])
        # a note, to its recipient
        notes = self.rec / "handoff" / "notes"
        notes.mkdir(parents=True)
        (notes / "f.md").write_text("---\nto: designer\n---\n\nA finding.\n")
        self.assertEqual(nudged(self.ptt("record", "-m", "n", str(notes / "f.md"), session=sw)), [d])
        # A request nudges the integrator. Only the recorded decision nudges the requester.
        pr = self.rec / "pr" / "open" / "000001-probe"
        pr.mkdir(parents=True)
        (pr / "0001-request.md").write_text(f"---\nkind: request\nsession: {w}\n{self.request_pins()}\n---\n")
        self.assertEqual(nudged(self.ptt("record", "-m", "pr", str(pr), session=sw)), [i])
        (pr / "0002-review.md").write_text(f"---\nkind: review\nsession: {i}\n---\n")
        self.assertEqual(nudged(self.ptt("record", "-m", "rv", str(pr / "0002-review.md"),
                                         session=si)), [])
        (pr / "0003-decision.md").write_text(
            f"---\nkind: decision\nauthor: user\nrecorded_by: {i}\ndecision: changes-requested\n---\n")
        self.assertEqual(nudged(self.ptt("record", "-m", "decision", str(pr), session=si)), [w])
        # switched off: manual carry only, nothing lost; `who` shows the switch
        self.assertEqual(self.ptt("nudges").stdout, "nudges on\n")
        self.assertEqual(self.ptt("nudges", "off").stdout, "nudges off\n")
        r = self.ptt("amend", n, "--as", d, "--text", "y", session=sd)
        self.assertNotIn("nudge", r.stderr)
        self.assertIn(f"carry: in session {names[w]} (Claude Code) type /ptt-inbox", r.stderr)
        who = self.ptt("who").stdout
        self.assertEqual(who.splitlines()[0], "nudges      off")
        self.assertRegex(who, rf"{w} .*  unseen 3, ")
        self.assertEqual(self.ptt("nudges", "on").stdout, "nudges on\n")
        self.assertEqual(self.ptt("who").stdout.splitlines()[0], "nudges      on")
        # a done report, to the supervisor; a request moved, to its requester
        self.assertEqual(nudged(self.ptt("done", n, "--as", w, session=sw)), [d])
        self.assertEqual(nudged(self.ptt("pr-settle", "merged", "1", "-m", "pr 000001: merged as abcd", session=si)), [w])
        # a close, to the former holder
        self.assertEqual(nudged(self.ptt("close", n, "--as", d, session=sd)), [w])
        # a holder without a recorded session name gets a manual fallback
        self.ptt("leave", i, session=si)
        self.ptt("take", "integrator")
        (notes / "g.md").write_text("---\nto: integrator\n---\n\nLate.\n")
        r = self.ptt("record", "-m", "n", str(notes / "g.md"), session=sd)
        self.assertNotIn("nudge", r.stderr)
        self.assertIn("carry: in holder integrator-2 (no session name) (unknown tool) "
                      "type /ptt-inbox (Claude Code or Antigravity) or $ptt-inbox (Codex)", r.stderr)

    def test_recorded_session_tool_overrides_the_uuid_version(self):
        """Take and resume record the calling tool; a UUIDv4 recorded as
        Codex's is not mistaken for Claude Code's, while events without
        `session_tool` still fall back to the UUID version."""
        (self.rec / "project-code").write_text("prtr\n")
        sd = "00000000-0000-4000-8000-00000000dddd"
        si = "00000000-0000-4000-8000-00000000aaaa"
        ptt = ["python3", str(self.rec / "bin" / "ptt")]
        claude = dict(self.env(), CLAUDE_CODE_SESSION_ID=sd)
        codex = dict(self.env(), CODEX_THREAD_ID=si)
        d = run(*ptt, "take", "designer", env=claude).stdout.strip()
        i = run(*ptt, "take", "integrator", env=codex).stdout.strip()
        take = (self.rec / "roles" / "integrator" / "0001-take.md").read_text()
        self.assertIn(f"\nsession_id: {si}\nsession_name: prtr-intg-1-00aaaa\n"
                      "session_tool: codex\n", take)
        root = sorted((self.rec / "tasks" / "open" / "T0000-design").glob("*-take.md"))[-1]
        self.assertIn("\nsession_tool: claude\n", root.read_text())
        notes = self.rec / "handoff" / "notes"
        notes.mkdir(parents=True)
        (notes / "a.md").write_text("---\nto: integrator\n---\n\nA finding.\n")
        out = run(*ptt, "record", "-m", "note", str(notes / "a.md"), env=claude).stderr
        self.assertIn("carry: in session prtr-intg-1-00aaaa (Codex) type $ptt-inbox", out)
        self.assertNotIn("nudge:", out)
        holders = json.loads(self.ptt("status", "--json").stdout)["holders"]
        self.assertEqual({h["name"]: h["tool"] for h in holders},
                         {d: "claude", i: "codex"})
        # PTT_SESSION_ID names no tool: nothing recorded, the UUID version decides.
        self.ptt("leave", i)
        legacy = "00000000-0000-4000-8000-00000000bbbb"
        i = self.ptt("take", "integrator", session=legacy).stdout.strip()
        self.assertNotIn("session_tool", (self.rec / "roles" / "integrator" /
                                          "0003-take.md").read_text())
        (notes / "b.md").write_text("---\nto: integrator\n---\n\nAnother.\n")
        out = run(*ptt, "record", "-m", "note", str(notes / "b.md"), env=claude).stderr
        self.assertIn("nudge: prtr-intg-2-00bbbb (Claude Code):", out)
        later = "00000000-0000-4000-8000-00000000cccc"
        run(*ptt, "resume", i, env=dict(self.env(), CODEX_THREAD_ID=later))
        self.assertIn(f"\nsession_id: {later}\n", (self.rec / "roles" / "integrator" /
                                                    "0004-resume.md").read_text())
        self.assertIn("\nsession_tool: codex\n", (self.rec / "roles" / "integrator" /
                                                   "0004-resume.md").read_text())

    def test_note_carry_lines_follow_the_targets_current_tool(self):
        """All recipients use the same routing; a resume changes the tool,
        and a close keeps the ended hold's last address."""
        (self.rec / "project-code").write_text("prtr\n")
        sd = "00000000-0000-4000-8000-00000000dddd"
        sw = "00000000-0000-7000-8000-00000000eeee"
        si = "00000000-0000-4000-8000-00000000aaaa"
        d = self.ptt("take", "designer", session=sd).stdout.strip()
        n = self.task("probe", d)
        w = self.ptt("take", n, session=sw).stdout.strip()
        i = self.ptt("take", "integrator", session=si).stdout.strip()
        notes = self.rec / "handoff" / "notes"
        notes.mkdir(parents=True)

        def notice(to, sender):
            path = notes / f"note-{len(list(notes.iterdir()))}.md"
            path.write_text(f"---\nto: {to}\n---\n\nA finding.\n")
            return self.ptt("record", "-m", "note", str(path), session=sender).stderr

        out = notice("designer", sw)  # Codex cannot send to Claude Code
        self.assertIn("carry: in session prtr-dsgn-g1-00dddd (Claude Code) type /ptt-inbox", out)
        self.assertNotIn("nudge:", out)
        out = notice(n, sd)
        self.assertIn("carry: in session prtr-trck-t1-00eeee (Codex) type $ptt-inbox", out)
        self.assertNotIn("nudge:", out)
        out = notice("integrator", sd)
        self.assertIn("nudge: prtr-intg-1-00aaaa (Claude Code):", out)
        self.assertIn("For each session absent from ListAgents", out)
        self.assertNotIn("carry:", out)  # ListAgents decides the manual fallback

        resumed = "00000000-0000-7000-8000-00000000bbbb"
        self.ptt("resume", i, session=resumed)
        out = notice("integrator", sd)
        self.assertIn("carry: in session prtr-intg-1-00bbbb (Codex) type $ptt-inbox", out)
        self.assertNotIn("00aaaa", out)
        self.assertNotIn("nudge:", out)
        self.ptt("done", n, "--as", w, session=sw)
        out = self.ptt("close", n, "--as", d, session=sd).stderr
        self.assertIn("carry: in session prtr-trck-t1-00eeee (Codex) type $ptt-inbox", out)

        self.ptt("resume", i, session="custom-id")
        out = notice("integrator", sd)
        self.assertIn("(unknown tool) type /ptt-inbox (Claude Code or Antigravity) or "
                      "$ptt-inbox (Codex)", out)
        self.assertNotIn("nudge:", out)

    def test_codex_queue_timeout_setting(self):
        queue = load_tool(self.rec / "bin", "ptt")["queue_codex"]
        key = "PTT_CODEX_QUEUE_TIMEOUT"
        with patch.dict(os.environ), patch("subprocess.run") as command:
            command.return_value.returncode = 0
            os.environ.pop(key, None)
            self.assertTrue(queue("target", "notice"))
            self.assertEqual(command.call_args.kwargs["timeout"], 10)
            os.environ[key] = "0.5"
            self.assertTrue(queue("target", "notice"))
            self.assertEqual(command.call_args.kwargs["timeout"], 0.5)
            command.reset_mock()
            for invalid in ("bad", "0", "-1", "nan", "inf"):
                with self.subTest(invalid=invalid), patch("sys.stderr", new_callable=StringIO) as err:
                    os.environ[key] = invalid
                    self.assertFalse(queue("target", "notice"))
                    self.assertIn("record kept", err.getvalue())
            command.assert_not_called()

    def test_codex_queue_uses_uuid_configured_executable_and_default(self):
        sd = "00000000-0000-7000-8000-000000dddddd"
        sw = "00000000-0000-7000-8000-000000eeeeee"
        d = self.ptt("take", "designer", session=sd).stdout.strip()
        n = self.task("queue", d)
        w = self.ptt("take", n, session=sw).stdout.strip()
        result = self.ptt("amend", n, "--as", d, "--text", "first", session=sd)
        commit = run("git", "-C", str(self.rec), "rev-parse", "--short", "HEAD").stdout.strip()
        self.assertEqual(self.queue_calls(), [["queue", "--thread", sw, "--message",
                         f"new in your inbox (records {commit}); run `workspace/bin/ptt inbox {w}`"]])
        self.assertIn("accepted into queue; delivery unconfirmed", result.stderr)
        self.assertNotIn("carry:", result.stderr)
        # Unset override: PATH supplies the default executable, still isolated.
        env = self.env(session=sd)
        env.pop("PTT_CODEX_COMMAND")
        env["PATH"] = str(self.codex.parent) + os.pathsep + env["PATH"]
        run("python3", str(self.rec / "bin/ptt"), "amend", n, "--as", d,
            "--text", "default executable", env=env)
        self.assertEqual(len(self.queue_calls()), 2)
        self.assertEqual(self.queue_calls()[-1][0:3], ["queue", "--thread", sw])
        # Older records may have a UUID without a display name.
        take = self.rec / "tasks/open/T0001-queue/0002-take.md"
        take.write_text(re.sub(r"^session_name:.*\n", "", take.read_text(), flags=re.M))
        run("git", "-C", str(self.rec), "commit", "-qam", "legacy name")
        result = self.ptt("amend", n, "--as", d, "--text", "UUID alone", session=sd)
        self.assertIn(f"queued: {w} (Codex)", result.stderr)
        self.assertEqual(len(self.queue_calls()), 3)
        si = "00000000-0000-7000-8000-000000ffffff"
        self.ptt("take", "integrator", session=si)
        notes = self.rec / "handoff/notes"
        notes.mkdir(parents=True)
        for name, target in (("worker", n), ("integrator", "integrator")):
            (notes / (name + ".md")).write_text(f"---\nto: {target}\n---\nA finding.\n")
        self.ptt("record", "-m", "two recipients", str(notes), session=sd)
        self.assertEqual(len(self.queue_calls()), 5)
        self.assertEqual({call[2] for call in self.queue_calls()[-2:]}, {sw, si})

    def test_codex_queue_skips_disabled_unknown_and_cross_tool_targets(self):
        sd = "00000000-0000-7000-8000-000000dddddd"
        d = self.ptt("take", "designer", session=sd).stdout.strip()
        for sid in (None, "custom-id", "00000000-0000-4000-8000-000000cccccc",
                    "00000000-0000-7000-8000-000000eeeeee"):
            with self.subTest(sid=sid):
                n = self.task("target-" + str(len(list((self.rec / "tasks/open").iterdir()))), d)
                self.ptt("take", n, session=sid)
                if sid and "-7000-" in sid:
                    self.ptt("nudges", "off")
                result = self.ptt("amend", n, "--as", d, "--text", "manual", session=sd)
                self.assertIn("carry:", result.stderr)
                self.assertEqual(self.queue_calls(), [])
        self.ptt("nudges", "on")
        claude = "00000000-0000-4000-8000-000000aaaaaa"
        self.ptt("resume", d, session=claude)
        result = self.ptt("amend", n, "--as", d, "--text", "cross tool", session=claude)
        self.assertIn("(Codex) type $ptt-inbox", result.stderr)
        self.assertEqual(self.queue_calls(), [])

    def test_codex_queue_failures_keep_the_record_and_offer_manual_transfer(self):
        sd = "00000000-0000-7000-8000-000000dddddd"
        sw = "00000000-0000-7000-8000-000000eeeeee"
        d = self.ptt("take", "designer", session=sd).stdout.strip()
        n = self.task("failure", d)
        self.ptt("take", n, session=sw)
        for mode in ("missing", "permission", "2", "timeout"):
            with self.subTest(mode=mode):
                self.codex.chmod(0o644 if mode == "permission" else 0o755)
                (self.codex.parent / "mode").write_text(mode if mode in ("2", "timeout") else "0")
                env = {"PTT_CODEX_COMMAND": str(self.codex) + ("-absent" if mode == "missing" else "")}
                env = dict(os.environ, **env)
                before = run("git", "-C", str(self.rec), "rev-parse", "HEAD").stdout
                result = self.ptt("amend", n, "--as", d, "--text", mode, session=sd, env=env)
                self.assertNotEqual(before, run("git", "-C", str(self.rec), "rev-parse", "HEAD").stdout)
                self.assertIn("recorded ", result.stderr)
                self.assertIn("not confirmed", result.stderr)
                self.assertIn("record kept", result.stderr)
                self.assertIn("(Codex) type $ptt-inbox", result.stderr)
                self.assertNotIn("queued:", result.stderr)
                self.assertIn(mode, self.ptt("show", n).stdout)
        self.assertEqual(len(self.queue_calls()), 2)  # failed exit and timeout, no retries

    def test_codex_queue_follows_resume_and_does_not_repeat_ended_holds(self):
        sd = "00000000-0000-7000-8000-000000dddddd"
        old = "00000000-0000-7000-8000-000000aaaaaa"
        new = "00000000-0000-7000-8000-000000bbbbbb"
        d = self.ptt("take", "designer", session=sd).stdout.strip()
        for ending in ("close", "free"):
            with self.subTest(ending=ending):
                n = self.task(ending, d)
                w = self.ptt("take", n, session=old).stdout.strip()
                self.ptt("resume", w, session=new)
                if ending == "close":
                    self.ptt("done", n, "--as", w, session=new)
                    count = len(self.queue_calls())
                    self.ptt("close", n, "--as", d, session=sd)
                else:
                    count = len(self.queue_calls())
                    self.ptt("free", n, "--as", d, "--force", "--reason", "gone", session=sd)
                self.assertEqual(len(self.queue_calls()), count + 1)
                self.assertEqual(self.queue_calls()[-1][0:3], ["queue", "--thread", new])
                if ending == "free":
                    self.ptt("cancel", n, "--as", d, "--reason", "unneeded", session=sd)
                    self.assertEqual(len(self.queue_calls()), count + 1)
                self.assertTrue(all(call[2] != old for call in self.queue_calls()))

    def test_rename_line_in_the_calling_tools_notation(self):
        (self.rec / "project-code").write_text("prtr\n")
        for key, line in (("CLAUDE_CODE_SESSION_ID", "So that automatic messages reach this "
                           "session, rename it: /rename prtr-intg-{n}-abcdef\n"),
                          ("CODEX_THREAD_ID", "to show it, type: /rename "
                           "prtr-intg-{n}-abcdef\n"),
                          ("ANTIGRAVITY_CONVERSATION_ID", "to set the internal conversation title "
                           "(not the pane title), type: /rename prtr-intg-{n}-abcdef\n")):
            with self.subTest(key=key):
                env = dict(self.env(), **{key: f"0-0-0-0-{key[:2].lower()}00abcdef"})
                r = run("python3", str(self.rec / "bin" / "ptt"), "take", "integrator", env=env)
                n = r.stdout.strip().rsplit("-", 1)[1]
                self.assertIn("\n" + line.format(n=n), r.stderr)
                resumed = run("python3", str(self.rec / "bin" / "ptt"), "resume",
                              f"integrator-{n}", env=env)
                self.assertIn("\n" + line.format(n=n), resumed.stderr)
                run("python3", str(self.rec / "bin" / "ptt"), "leave", f"integrator-{n}",
                    env=env)


class Holding(PttCase):
    """Taking, resuming, handing over and leaving tasks and roles."""

    def test_integrator_gets_the_request_list_on_take_and_resume(self):
        hint = "requests: workspace/bin/pr list; read one with `pr show N`"
        taken = self.ptt("take", "integrator", session="A")
        holder = taken.stdout.strip()
        for result in (taken, self.ptt("resume", holder, session="B"),
                       self.ptt("resume", holder, session="B")):
            self.assertIn(hint, result.stderr.splitlines())

    def test_holder_gets_one_line_for_its_open_requests(self):
        designer = self.designer()
        task = self.task("work", designer)
        pins = self.request_pins()
        for n, scope in ((1, task), (2, "none"), (3, task), (4, task)):
            directory = self.rec / "pr/open" / f"{n:06d}-work"
            directory.mkdir(parents=True)
            (directory / "0001-request.md").write_text(
                f"---\nkind: request\ntask: {scope}\nsession: earlier\n{pins}\n---\n")
            self.ptt("record", "-m", "submit", str(directory))
        self.ptt("pr-settle", "closed", "4", "-m", "withdrawn")
        taken = self.ptt("take", task, session="A")
        resumed = self.ptt("resume", taken.stdout.strip(), session="B")
        for result in (taken, resumed):
            self.assertEqual([s for s in result.stderr.splitlines() if s.startswith("requests:")],
                             ["requests: pr show 1, pr show 3"])

    def test_holder_without_an_open_request_gets_no_request_hint(self):
        taken = self.ptt("take", "designer", session="A")
        for result in (taken, self.ptt("resume", taken.stdout.strip(), session="B")):
            self.assertNotIn("requests:", result.stderr)

    def test_role_conflicts_refused_and_generations(self):
        self.assertEqual(self.designer(), "designer-g1")
        self.assertIn("held by designer-g1", self.refused("take", "designer"))
        self.ptt("leave", "designer-g1")
        self.assertEqual(self.designer(), "designer-g2")
        self.assertEqual(self.ptt("take", "integrator").stdout.strip(), "integrator-1")
        self.assertIn("integrator  integrator-1", self.ptt("who").stdout)

    def test_leave_needs_supervisor_and_clear_subordinates(self):
        d = self.designer()
        n = self.task("probe", d)
        holder = self.ptt("take", n).stdout.strip()
        self.ptt("leave", holder, "--status", "half done; see status.md")
        self.assertIn("asks to leave", self.ptt("inbox", d).stdout)
        self.assertIn("your request to leave waits", self.ptt("inbox", holder).stdout)
        self.assertIn("already asked", self.refused("leave", holder))
        self.assertIn("asks to leave", self.refused("leave", d))
        self.ptt("approve-leave", n, "--as", d)
        self.assertEqual(self.ptt("take", n).stdout.strip(), "track-T0001-2")
        self.ptt("leave", d)

    def test_supervisor_frees_a_gone_holder_and_user_frees_a_role(self):
        d = self.designer()
        n = self.task("probe", d)
        self.ptt("take", n)
        self.assertIn("does not supervise", self.refused("free", n, "--as", "track-7",
                                                          "--reason", "x"))
        self.assertIn("may still be working", self.refused("free", n, "--as", d, "--reason", "x"))
        self.ptt("free", n, "--as", d, "--reason", "session gone", "--force")
        self.assertIn("ready", self.ptt("tasks").stdout)
        self.assertIn("its supervisor is user",
                      self.refused("free", "designer", "--as", d, "--reason", "x"))
        self.assertIn("may still be working",
                      self.refused("free", "designer", "--as", "user", "--reason", "x"))
        self.ptt("free", "designer", "--as", "user", "--reason", "session crashed", "--force")
        self.assertEqual(self.designer(), "designer-g2")
        self.assertIn("level 0, generation 2", self.ptt("whoami", "designer-g2").stdout)
        self.assertIn("only the user", self.refused("free", "integrator", "--as", d,
                                                    "--reason", "x"))

    def test_integrator_cannot_leave_with_decision_not_carried_out(self):
        self.ptt("take", "integrator")
        d = self.rec / "pr" / "open" / "000001-x"
        d.mkdir(parents=True)
        (d / "0002-decision.md").write_text("---\nkind: decision\ndecision: merge\n---\n")
        self.assertIn("not carried out", self.refused("leave", "integrator-1"))
        (d / "0002-decision.md").write_text("---\nkind: decision\ndecision: changes-requested\n---\n")
        self.ptt("leave", "integrator-1")

    @real_process
    def test_concurrent_take_has_one_winner(self):
        d = self.designer()
        n = self.task("race", d)
        procs = [subprocess.Popen(["python3", str(self.rec / "bin" / "ptt"), "take", n],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                  env=self.env())
                 for _ in range(4)]
        codes = [p.communicate() and p.returncode for p in procs]
        self.assertEqual(codes.count(0), 1, codes)
        takes = list((self.rec / "tasks" / "open").glob("T0001-*/[0-9][0-9][0-9][0-9]-take.md"))
        self.assertEqual(len(takes), 1)

    @real_process
    def test_concurrent_role_take_has_one_winner(self):
        procs = [subprocess.Popen(["python3", str(self.rec / "bin" / "ptt"), "take", "designer"],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                  env=self.env())
                 for _ in range(4)]
        codes = [p.communicate() and p.returncode for p in procs]
        self.assertEqual(codes.count(0), 1, codes)

    def test_unclear_subtree_blocks_leaving(self):
        d = self.designer()
        n = self.task("adapter", d, kind="design")
        sub = self.ptt("take", n).stdout.strip()
        mid = self.task("part", sub, kind="design")
        midh = self.ptt("take", mid).stdout.strip()
        leaf = self.task("leaf", midh)
        leafh = self.ptt("take", leaf).stdout.strip()
        self.ptt("leave", leafh)
        self.assertIn("asks to leave", self.refused("leave", d))
        self.assertIn("asks to leave", self.refused("leave", sub))
        self.ptt("approve-leave", leaf, "--as", midh)
        self.ptt("leave", sub)
        self.ptt("approve-leave", n, "--as", d)
        self.assertIn("vacant", self.ptt("whoami", midh).stdout)
        self.assertIn("is held", self.refused("cancel", n, "--as", d, "--reason", "x")
                      .replace("not finished", "is held"))

    def test_stale_holder_is_listed_and_blocks(self):
        d = self.designer()
        n = self.task("slow", d)
        old = dict(os.environ, GIT_COMMITTER_DATE="2020-01-01T00:00:00",
                   GIT_AUTHOR_DATE="2020-01-01T00:00:00")
        h = self.ptt("take", n, env=old).stdout.strip()
        self.assertIn(f"no record from {h}", self.ptt("inbox", d).stdout)
        self.assertIn("no record", self.refused("leave", d))
        self.ptt("free", n, "--as", d, "--reason", "gone")
        self.ptt("leave", d)

    def held_lock(self):
        """A ptt command holding the records lock: a pre-commit hook keeps it
        in `git commit` until killed."""
        hook = self.rec / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\nsleep 60\n")
        hook.chmod(0o755)
        note = self.rec / "note.txt"
        note.write_text("x\n")
        proc = subprocess.Popen(["python3", str(self.rec / "bin" / "ptt"), "record", "-m",
                                 "held", str(note)], env=self.env(), start_new_session=True,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        owner = self.rec / ".git" / "ptt.lock.d" / "owner"
        for _ in range(100):
            if owner.exists():
                break
            time.sleep(0.05)
        self.assertTrue(owner.exists())
        return proc, hook, owner

    def kill(self, proc, hook):
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        hook.unlink()
        (self.rec / ".git" / "index.lock").unlink(missing_ok=True)   # git's own, killed too
        run("git", "-C", str(self.rec), "reset", "-q")

    @real_process
    def test_lock_of_a_dead_process_is_removed(self):
        proc, hook, owner = self.held_lock()
        env = dict(self.env(), PTT_LOCK_WAIT="0.5")
        busy = run("python3", str(self.rec / "bin" / "ptt"), "take", "integrator",
                   env=env, check=False)
        self.assertIn("still running", busy.stderr)
        self.assertIn("which is running", self.refused("unlock"))
        self.kill(proc, hook)
        self.assertTrue(owner.exists())                 # left behind by the killed command
        r = self.ptt("take", "integrator")
        self.assertIn("removed a stale lock", r.stderr)
        self.assertFalse(owner.exists())

    @real_process
    def test_reused_process_number_does_not_keep_a_lock(self):
        proc, hook, owner = self.held_lock()
        self.kill(proc, hook)
        fields = owner.read_text().replace(f"pid={proc.pid}", f"pid={os.getpid()}")
        owner.write_text(re.sub(r"start=.*", "start=another process", fields))
        self.assertIn("removed the lock", self.ptt("unlock").stdout)
        self.assertIn("not locked", self.ptt("unlock").stdout)

    @real_process
    def test_lock_of_another_machine_is_removed_only_by_force(self):
        proc, hook, owner = self.held_lock()
        self.kill(proc, hook)
        owner.write_text(re.sub(r"machine=.*", "machine=elsewhere", owner.read_text()))
        env = dict(self.env(), PTT_LOCK_WAIT="0.3")
        r = run("python3", str(self.rec / "bin" / "ptt"), "take", "integrator",
                env=env, check=False)
        self.assertIn("another machine", r.stderr)
        self.assertIn("unlock --force", self.refused("unlock"))
        self.assertIn("removed the lock", self.ptt("unlock", "--force").stdout)
        self.ptt("take", "integrator")

    @real_process
    def test_broken_lock_is_removed_only_by_force(self):
        lock = self.rec / ".git" / "ptt.lock.d"
        # an empty one is replaced by the next command's lock; the others block it
        for name, text in (("", ""), ("stray", "x\n"),
                           ("owner", "host=h\nmachine=elsewhere\nsince=0\n"),
                           ("owner", "pid=1\n")):
            lock.mkdir()
            if name:
                (lock / name).write_text(text)
                env = dict(self.env(), PTT_LOCK_WAIT="0.3")
                r = run("python3", str(self.rec / "bin" / "ptt"), "take", "integrator",
                        env=env, check=False)
                self.assertIn("names no owner", r.stderr)
            self.assertIn("unlock --force", self.refused("unlock"))
            self.assertIn("removed the lock of no owner", self.ptt("unlock", "--force").stdout)
            self.assertFalse(lock.exists())
        self.ptt("take", "integrator")

    def test_sessions_bind_holders(self):
        d = self.ptt("take", "designer", session="A").stdout.strip()
        n = self.task("wall-distance", d)
        self.assertIn("this session is designer-g1", self.refused("take", n, session="A"))
        self.assertEqual(self.ptt("whoami", session="A").stdout.split(":")[0], d)
        self.assertIn("session: this one", self.ptt("whoami", d, session="A").stdout)
        self.assertIn("holds nothing", self.ptt("whoami", session="B").stdout)
        # a new conversation has a new ID: writes as d are refused until resumed
        self.assertIn("bound to another session", self.refused(
            "mktask", "x", "--as", d, session="B"))
        self.assertIn("another one", self.ptt("whoami", d, session="B").stdout)
        r = self.ptt("resume", d, session="B")
        self.assertIn(f"this session is {d}", r.stdout)
        self.assertIn("must no longer be used", r.stderr)
        self.ptt("mktask", "x", "--as", d, session="B")
        # the old session is refused, also for a plain record without --as
        self.assertIn("continued in another session", self.refused(
            "mktask", "y", "--as", d, session="A"))
        status = self.rec / "tasks" / "open" / "T0000-design" / "status.md"
        status.write_text("x\n")
        self.assertIn("continued in another session", self.refused(
            "record", "-m", "s", str(status), session="A"))
        self.ptt("record", "-m", "s", str(status), session="B")
        # resume refuses a name that holds nothing and a session that holds another
        self.assertIn("holds nothing", self.refused("resume", "worker-T0999", session="C"))
        w = self.ptt("take", n, session="C").stdout.strip()
        self.assertIn(f"this session is {w}", self.refused("resume", d, session="C"))
        self.assertIn("already", self.ptt("resume", w, session="C").stdout)
        # the user, and sessions without an ID, are not checked
        self.ptt("mktask", "z", "--as", d)
        self.assertIn("holds nothing that ptt can see", self.ptt("whoami").stdout)

    def test_native_sessions_bind_resume_and_refuse_old_writes(self):
        for key in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "CODEX_SESSION_ID",
                    "ANTIGRAVITY_CONVERSATION_ID"):
            with self.subTest(key=key):
                env_a = dict(self.env(), **{key: key + "-A"})
                env_b = dict(self.env(), **{key: key + "-B"})

                def native(*args, env=env_a, check=True):
                    return run("python3", str(self.rec / "bin" / "ptt"), *args,
                               env=env, check=check)

                holder = native("take", "integrator").stdout.strip()
                self.assertIn(holder, native("whoami").stdout)
                self.assertIn("one session holds one", native(
                    "take", "designer", check=False).stderr)
                self.assertIn("bound to another session", native(
                    "leave", holder, env=env_b, check=False).stderr)
                self.assertIn("already", native("resume", holder).stdout)
                native("resume", holder, env=env_b)
                self.assertIn("continued in another session", native(
                    "leave", holder, check=False).stderr)
                status = self.rec / "handoff" / "integrator.md"
                status.parent.mkdir(exist_ok=True)
                status.write_text(key + "\n")
                self.assertIn("continued in another session", native(
                    "record", "-m", "handover", str(status), check=False).stderr)
                native("record", "-m", "handover", str(status), env=env_b)
                native("leave", holder, env=env_b)

    def test_ended_names_reach_only_the_last_bound_session_once(self):
        (self.rec / "project-code").write_text("prtr\n")
        sd = "00000000-0000-4000-8000-00000000dddd"
        last = "00000000-0000-4000-8000-00000000eeee"
        d = self.ptt("take", "designer", session=sd).stdout.strip()
        for ending, suffix in (("close", "closed"), ("leave", "left"), ("free", "freed")):
            with self.subTest(ending=ending):
                n = self.task(ending, d)
                w = self.ptt("take", n, session="old").stdout.strip()
                self.ptt("resume", w, session=last)
                if ending == "close":
                    self.ptt("done", n, "--as", w, session=last)
                    result = self.ptt("close", n, "--as", d, session=sd)
                elif ending == "leave":
                    self.ptt("leave", w, session=last)
                    result = self.ptt("approve-leave", n, "--as", d, session=sd)
                else:
                    result = self.ptt("free", n, "--as", d, "--force", "--reason", "gone",
                                      session=sd)
                prefix = f"prtr-trck-t{int(n[1:])}"
                self.assertNotIn(f"nudge: {prefix}-{suffix}", result.stderr)
                self.assertIn(f"nudge: {prefix}-00eeee (Claude Code):", result.stderr)
                for sid in ("old", sd, None):
                    self.assertNotIn("/rename", self.ptt("inbox", w, session=sid).stdout)
                out = self.ptt("inbox", "--quiet", session=last).stdout
                self.assertIn(f"/rename {prefix}-{suffix}\n", out)
                self.assertEqual(self.ptt("inbox", "--quiet", session=last).stdout, "")
                self.assertNotIn("/rename", self.ptt("inbox", w, session="old").stdout)

    @patch.dict(os.environ, GIT_AUTHOR_DATE="2000-01-01T00:00:00+0000",
                GIT_COMMITTER_DATE="2000-01-01T00:00:00+0000")
    def test_own_leave_and_freed_roles_have_ended_names(self):
        (self.rec / "project-code").write_text("prtr\n")
        for role, code in (("designer", "dsgn-g"), ("integrator", "intg-")):
            with self.subTest(role=role):
                holder = self.ptt("take", role, session="own").stdout.strip()
                out = self.ptt("leave", holder, session="own").stdout
                self.assertIn(f"/rename prtr-{code}1-left", out)
                self.assertEqual(self.ptt("inbox", "--quiet", session="own").stdout, "")
                holder = self.ptt("take", role, session="freed").stdout.strip()
                self.ptt("free", role, "--as", "user", "--reason", "gone", "--force")
                out = self.ptt("inbox", "--quiet", session="freed").stdout
                self.assertIn(f"/rename prtr-{code}2-freed", out)
                self.assertEqual(self.ptt("inbox", "--quiet", session="freed").stdout, "")

    def test_ended_name_collision_is_recorded_and_does_not_change(self):
        (self.rec / "project-code").write_text("prtr\n")
        d = self.designer()
        n = self.task("collision", d)
        w = self.ptt("take", n, session="W").stdout.strip()
        other = self.rec / "roles" / "integrator" / "0001-leave.md"
        other.parent.mkdir(parents=True)
        other.write_text("---\nby: integrator-1\nevent: leave\nended_session_id: other\n"
                         "ended_session_name: prtr-trck-t1-closed\n---\n")
        self.ptt("record", "-m", "historical name", str(other))
        self.ptt("done", n, "--as", w, session="W")
        self.ptt("close", n, "--as", d)
        self.assertIn("ended_session_name: prtr-trck-t1-closed-2", self.ptt("show", n).stdout)
        (self.rec / "project-code").write_text("changed\n")
        self.assertIn("/rename prtr-trck-t1-closed-2", self.ptt("inbox", session="W").stdout)

    def test_status_token_published_after_resume_even_on_error(self):
        holder = self.ptt("take", "designer", session="D").stdout.strip()
        self.ptt("handover", holder, session="D")
        token = Path(json.loads(self.ptt("status", "--json").stdout)["status_token_path"])
        marker = self.rec / ".git/ptt-handover" / holder
        old = token.read_bytes()
        tool = load_tool(self.rec / "bin", "ptt")
        unlink = Path.unlink

        def remove(path, *args, **kwargs):
            if path == marker:
                self.assertEqual(token.read_bytes(), old)
                unlink(path)
                raise OSError("error after removing handover")
            return unlink(path, *args, **kwargs)

        with patch.dict(os.environ, self.env(session="X"), clear=True), \
                patch("sys.argv", ["ptt", "resume", holder]), patch.object(Path, "unlink", remove):
            with self.assertRaisesRegex(OSError, "error after removing handover"):
                tool["run_main"]()
        self.assertFalse(marker.exists())
        self.assertNotEqual(token.read_bytes(), old)

    def test_resume_without_a_name_lists_a_single_handover_and_binds_nothing(self):
        i = self.ptt("take", "integrator", session="A").stdout.strip()
        d = self.ptt("take", "designer", session="D").stdout.strip()
        self.assertIn("only that session", self.refused("handover", i, session="X"))
        self.ptt("handover", i, session="A")
        menu = self.ptt("resume", session="B").stdout
        self.assertRegex(menu, rf"1\. {i} +handover left just now; continue: "
                               rf"/ptt-resume {i} in Claude Code or Antigravity, \$ptt-resume {i} in Codex\n")
        self.assertRegex(menu, rf"2\. {d} +last write .*; continue: /ptt-resume {d} ")
        self.assertNotIn("this session is", menu)
        self.assertTrue((self.rec / ".git" / "ptt-handover" / i).exists())
        self.assertIn("is bound to another session", self.refused("leave", i, session="B"))
        self.assertEqual(self.ptt("inbox", "--quiet", session="A").stdout, "")
        # only the named resume binds
        r = self.ptt("resume", i, session="B")
        self.assertIn(f"this session is {i}", r.stdout)
        self.assertFalse((self.rec / ".git" / "ptt-handover" / i).exists())
        # the old session is told once, and its writes are refused
        quiet = self.ptt("inbox", "--quiet", session="A").stdout
        self.assertIn(f"{i} continues in another session", quiet)
        self.assertEqual(self.ptt("inbox", "--quiet", session="A").stdout, "")
        self.assertIn("continued in another session", self.refused("leave", i, session="A"))

    def test_handover_lapses_when_its_holder_writes_again(self):
        i = self.ptt("take", "integrator", session="A").stdout.strip()
        d = self.ptt("take", "designer", session="D").stdout.strip()
        self.ptt("handover", i, session="A")
        status = self.rec / "handoff" / "integrator.md"
        status.parent.mkdir(exist_ok=True)
        status.write_text("still here\n")
        self.ptt("record", "-m", "integrator: status", str(status), session="A")
        self.assertFalse((self.rec / ".git" / "ptt-handover" / i).exists())
        self.assertIn(f"(by {i})", run("git", "-C", str(self.rec), "log", "-1",
                                       "--format=%s").stdout)
        menu = self.ptt("resume", session="B").stdout
        self.assertIn("Which holder", menu)
        self.assertNotIn("handover left", menu)
        self.assertRegex(menu, rf"{i} +last write just now; may still be working")
        self.assertIn(d, menu)
        self.assertNotIn("this session is", menu)
        self.assertFalse((self.rec / ".git" / "ptt-handover" / i).exists())

    def test_resume_lists_two_handovers_instead_of_choosing(self):
        i = self.ptt("take", "integrator", session="A").stdout.strip()
        d = self.ptt("take", "designer", session="D").stdout.strip()
        self.ptt("handover", i, session="A")
        self.ptt("handover", d, session="D")
        menu = self.ptt("resume", session="B").stdout
        self.assertRegex(menu, rf"1\. ({i}|{d}) +handover left")
        self.assertRegex(menu, rf"2\. ({i}|{d}) +handover left")
        self.assertIn(f"this session is {d}", self.ptt("resume", d, session="B").stdout)
        menu = self.ptt("resume", session="C").stdout
        self.assertRegex(menu, rf"1\. {i} +handover left")
        self.assertNotIn("this session is", menu)

    CLAUDE_ID = "11111111-2222-4333-8444-555555555555"

    CODEX_ID = "019a2b3c-4d5e-7f60-8172-839405162738"

    def tool_homes(self, path=None):
        """An environment whose Claude Code and Codex stores are empty
        directories of the test, never the user's own."""
        env = dict(os.environ, HOME=str(self.root / "home"),
                   CODEX_HOME=str(self.root / "home" / "codex-home"))
        env.pop("CLAUDE_CONFIG_DIR", None)
        if path:
            env["PATH"] = path
        return env

    def snapshot(self):
        """What a read-only command must leave as it was: the records'
        commits, working tree, and files (the Git index aside, which git
        status may refresh), and every file of the tool stores."""
        files = {str(f.relative_to(self.root)): f.read_bytes() for f in self.root.rglob("*")
                 if f.is_file() and f.name != "index"}
        return (run("git", "-C", str(self.rec), "log", "--all", "--format=%H").stdout,
                run("git", "-C", str(self.rec), "status", "--porcelain", "--ignored").stdout,
                files)

    def check(self, *args, session=None, path=None):
        before = self.snapshot()
        out = self.ptt("handover", "--check", *args, env=self.tool_homes(path),
                       session=session).stdout
        self.assertEqual(self.snapshot(), before, "handover --check wrote something")
        return out

    def test_handover_check_reads_a_claude_code_transcript(self):
        i = self.ptt("take", "integrator", session=self.CLAUDE_ID).stdout.strip()
        missing = self.check(session=self.CLAUDE_ID)
        self.assertRegex(missing, rf"^{i}: session \S+-intg-1-555555, ID {self.CLAUDE_ID}, ")
        self.assertIn("Claude Code (from the records)", missing)
        self.assertRegex(missing, r"transcript: +unknown +\(not found: .*/home/\.claude/"
                                  rf"projects/\*/{self.CLAUDE_ID}\.jsonl")
        self.assertIn("facts, not a verdict", missing)

        def assistant(usage, **extra):
            return dict(type="assistant", message=dict(model="m", usage=usage), **extra)
        usage = dict(input_tokens=3, cache_read_input_tokens=200_000,
                     cache_creation_input_tokens=14_000, output_tokens=900)
        boundary = dict(type="system", subtype="compact_boundary",
                        compactMetadata=dict(trigger="auto", preTokens=1, postTokens=1))
        lines = [dict(type="user", message=dict(content="hi")),
                 assistant(dict(usage, input_tokens=1)), boundary,
                 dict(type="system", subtype="other"), boundary,
                 assistant(usage),
                 assistant(dict(usage, input_tokens=99_000), isSidechain=True),
                 dict(type="assistant", message=dict(model="<synthetic>", usage=dict(
                     input_tokens=0, cache_read_input_tokens=0, cache_creation_input_tokens=0))),
                 "not json"]
        text = "".join((json.dumps(l) if isinstance(l, dict) else l) + "\n" for l in lines)
        text += json.dumps(assistant(dict(usage, input_tokens=5_000_000)))[:-3]  # still being written
        transcript = self.root / "home" / ".claude" / "projects" / "-some-dir" / f"{self.CLAUDE_ID}.jsonl"
        transcript.parent.mkdir(parents=True)
        transcript.write_text(text)
        out = self.check(i)
        self.assertIn(f"transcript:      {transcript}  (found by session ID", out)
        self.assertIn(f"stored size:     {len(text.encode()):,} bytes  (file system)", out)
        self.assertIn("context tokens:  214,003  (the last assistant message's usage", out)
        self.assertRegex(out, r"context window: +unknown +\(no documented source")
        self.assertRegex(out, r"used: +unknown")
        self.assertIn("compactions:     2  (records of type system, subtype "
                      "compact_boundary)", out)
        # a changed format gives unknown, never an error
        transcript.write_text(json.dumps(assistant(dict(input=5))) + "\n")
        self.assertRegex(self.check(i), r"context tokens: +unknown")
        transcript.write_bytes(b"\x00\xff garbage")
        out = self.check(i)
        self.assertRegex(out, r"context tokens: +unknown")
        self.assertIn("compactions:     0", out)
        # a file found but unreadable gives unknown, never an error
        transcript.unlink()
        transcript.mkdir()
        self.assertRegex(self.check(i), r"transcript: +unknown +\(unreadable: .*"
                                        rf"{self.CLAUDE_ID}\.jsonl")

    def codex_rollout(self, folder, records, name=None):
        path = (self.root / "home" / "codex-home" / folder / "2026" / "11" / "22" /
                (name or f"rollout-2026-11-22T09-00-00-{self.CODEX_ID}.jsonl"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r) + "\n" for r in records))
        return path

    def codex_records(self, compactions=1):
        def count(tokens, window=258_400):
            return dict(type="event_msg", payload=dict(type="token_count", info=dict(
                last_token_usage=dict(total_tokens=tokens), model_context_window=window,
                total_token_usage=dict(total_tokens=10 * tokens))))
        return ([dict(type="session_meta", payload=dict(id=self.CODEX_ID, cli_version="0"))]
                + [count(250_000), dict(type="event_msg", payload=dict(type="token_count",
                                                                        info=None))]
                + [dict(type="compacted", payload=dict(message="..."))] * compactions
                + [count(64_600), dict(type="response_item", payload=dict(type="message"))])

    def test_handover_check_reads_a_codex_rollout(self):
        w = self.ptt("take", "integrator", session=self.CODEX_ID).stdout.strip()
        self.assertRegex(self.check(w), r"transcript: +unknown +\(not found: .*codex-home/"
                                        rf"sessions/\*\*/rollout-\*-{self.CODEX_ID}")
        path = self.codex_rollout("sessions", self.codex_records(compactions=2))
        with path.open("a") as f:
            f.write('{"type": "compacted", "payload"')       # still being written
        out = self.check(session=self.CODEX_ID)
        self.assertIn("Codex (from the records)", out)
        self.assertIn(f"transcript:      {path}  (matched by session ID; "
                      "session_meta.payload.id agrees)", out)
        self.assertIn(f"stored size:     {path.stat().st_size:,} bytes", out)
        self.assertIn("context tokens:  64,600  (the latest token_count event: "
                      "info.last_token_usage.total_tokens)", out)
        self.assertIn("context window:  258,400  (the latest token_count event: "
                      "info.model_context_window)", out)
        self.assertIn("used:            25%  (context tokens / window)", out)
        self.assertIn("compactions:     2  (records of type compacted)", out)
        # another session's header, or a changed format, gives unknown
        records = self.codex_records()
        records[0]["payload"]["id"] = "019a0000-0000-7000-8000-000000000000"
        self.codex_rollout("sessions", records)
        out = self.check(w)
        self.assertRegex(out, r"context tokens: +unknown +\(the first record is not")
        self.assertRegex(out, r"compactions: +unknown")
        records = self.codex_records()
        for r in records[1:]:
            if r["type"] == "event_msg":
                r["payload"]["info"] = dict(usage=1)
        self.codex_rollout("sessions", records)
        out = self.check(w)
        self.assertRegex(out, r"context tokens: +unknown +\(no token_count")
        self.assertRegex(out, r"context window: +unknown")
        self.assertRegex(out, r"used: +unknown")
        self.assertIn("compactions:     1", out)
        # two files for one session: none is chosen
        self.codex_rollout("archived_sessions", records)
        self.assertRegex(self.check(w), r"transcript: +unknown +\(2 files match")
        # a file found but unreadable gives unknown, never an error
        shutil.rmtree(self.root / "home" / "codex-home" / "archived_sessions")
        path.unlink()
        path.mkdir()
        self.assertRegex(self.check(w), r"transcript: +unknown +\(unreadable: .*"
                                        rf"{self.CODEX_ID}\.jsonl")

    def test_handover_check_reads_a_compressed_codex_rollout_only_with_a_decoder(self):
        w = self.ptt("take", "integrator", session=self.CODEX_ID).stdout.strip()
        plain = self.codex_rollout("archived_sessions", self.codex_records())
        zstd = shutil.which("zstd")
        if not zstd:
            self.skipTest("no zstd program to make the compressed file")
        run(zstd, "-q", "--rm", str(plain))
        packed = plain.with_name(plain.name + ".zst")
        out = self.check(w)
        self.assertIn(f"transcript:      {packed}", out)
        self.assertIn(f"stored size:     {packed.stat().st_size:,} bytes", out)
        self.assertIn("context tokens:  64,600", out)
        self.assertIn("compactions:     1", out)
        has_module = run("python3", "-c", "import compression.zstd", check=False).returncode == 0
        if has_module:
            return                # Python itself decodes: no environment lacks a decoder
        tools = self.root / "only git and python"
        tools.mkdir()
        for name in ("git", "python3"):
            (tools / name).symlink_to(shutil.which(name))
        out = self.check(w, path=str(tools))
        self.assertIn(f"stored size:     {packed.stat().st_size:,} bytes", out)
        self.assertRegex(out, r"context tokens: +unknown +\(no zstd decoder available\)")
        self.assertRegex(out, r"compactions: +unknown")

    def test_handover_check_without_a_known_session(self):
        i = self.ptt("take", "integrator").stdout.strip()
        self.assertIn("no holder is bound", self.refused("handover", "--check"))
        self.assertIn("nobody holds nothing", self.refused("handover", "--check", "nobody"))
        self.assertRegex(self.check(i), r"transcript: +unknown +\(no session is bound\)")
        d = self.ptt("take", "designer", session="D").stdout.strip()
        self.assertRegex(self.check(d), r"transcript: +unknown +\(the tool is not known")
        self.assertIn("name the holder", self.refused("handover"))
        sid = "00000000-0000-4000-8000-00000000abcd"
        env = dict(self.env(), ANTIGRAVITY_CONVERSATION_ID=sid)
        run("python3", str(self.rec / "bin" / "ptt"), "leave", i, env=env)
        i = run("python3", str(self.rec / "bin" / "ptt"), "take", "integrator",
                env=env).stdout.strip()
        out = self.check(i)
        self.assertIn(f"ID {sid}, Antigravity (from the records)", out)
        self.assertRegex(out, r"transcript: +unknown +\(Antigravity transcripts are not read\)")

    def test_unbound_holder_not_checked(self):
        d = self.ptt("take", "designer").stdout.strip()
        self.assertIn("not bound", self.ptt("take", "integrator").stderr)
        self.ptt("mktask", "x", "--as", d, session="B")
        self.ptt("resume", d, session="B")
        self.assertIn("bound to another session", self.refused(
            "mktask", "y", "--as", d, session="C"))
        self.assertTrue(list((self.rec / "tasks" / "open" / "T0000-design").glob("*-resume.md")))

    def test_session_name_hash_windows(self):
        windows = load_tool(self.rec / "bin", "ptt")["hash_windows"]
        v4 = windows("d28136ab-07f9-4957-bb62-fc56522ba145")
        self.assertEqual(v4[:8], ["2ba145", "22ba14", "522ba1", "6522ba", "56522b", "c56522",
                                  "fc5652", "22ba145"])
        self.assertEqual(v4[-1], "fc56522ba145")
        v7 = windows("01A1A3DB-A88F-7251-8000-0123456789AB")
        self.assertEqual(v7[:2], ["6789ab", "56789a"])
        self.assertEqual(windows("thread:42-Abcdefghijklm")[:2], ["hijklm", "ghijkl"])
        self.assertEqual(windows("A"), ["a"])

    def test_session_name_recorded_once_and_moves_on_collision(self):
        (self.rec / "project-code").write_text("prtr\n")
        a = "00000000-0000-4000-8000-111111123456"
        b = "00000000-0000-4000-8000-222222123456"
        r = self.ptt("take", "designer", session=a)
        self.assertEqual(r.stdout, "designer-g1\n")
        self.assertIn("session name: prtr-dsgn-g1-123456\n", r.stderr)
        take = self.rec / "tasks" / "open" / "T0000-design" / "0001-take.md"
        self.assertIn("\nsession_name: prtr-dsgn-g1-123456\n", take.read_text())
        # another session of the same holder with the same last six digits
        r = self.ptt("resume", "designer-g1", session=b)
        self.assertIn("session name: prtr-dsgn-g1-212345\n", r.stderr)
        # the first session's own earlier name is not a collision
        r = self.ptt("resume", "designer-g1", session=a)
        self.assertIn("session name: prtr-dsgn-g1-123456\n", r.stderr)
        n = self.task("probe", "designer-g1", kind="worker")
        self.ptt("take", n, session="00000000-0000-4000-8000-333333123456")
        self.ptt("take", "integrator", session="00000000-0000-4000-8000-444444abcdef")
        who = self.ptt("who").stdout
        self.assertIn("designer    designer-g1  session prtr-dsgn-g1-123456  unseen", who)
        self.assertIn("integrator  integrator-1  session prtr-intg-1-abcdef  unseen", who)
        self.assertIn("worker-T0001  (worker, probe)  session prtr-wrkr-t1-123456  unseen", who)
        me = self.ptt("whoami", session=a).stdout
        self.assertIn("session: this one\nsession name: prtr-dsgn-g1-123456\n", me)
        self.assertIn("In Claude Code, so that automatic messages reach this session, rename it: "
                      "/rename prtr-dsgn-g1-123456; in Codex, to show it, type: /rename "
                      "prtr-dsgn-g1-123456; in Antigravity, to set the internal conversation title "
                      "(not the pane title), type: /rename prtr-dsgn-g1-123456\n", me)
        other = self.ptt("whoami", "designer-g1", session=b).stdout
        self.assertIn("session name: prtr-dsgn-g1-123456\n", other)
        self.assertNotIn("/rename", other)
        # no session ID: no name
        self.ptt("leave", "integrator-1")
        r = self.ptt("take", "integrator")
        self.assertNotIn("session name", r.stderr)
        self.assertEqual(self.ptt("who").stdout.splitlines()[1],
                         "integrator  integrator-2  unseen none")

    def test_resume_names_a_session_bound_before_names(self):
        (self.rec / "project-code").write_text("prtr\n")
        sid = "00000000-0000-4000-8000-aaaaaa123456"
        self.ptt("take", "integrator", session=sid)
        # as a release before session names recorded it
        take = self.rec / "roles" / "integrator" / "0001-take.md"
        take.write_text(take.read_text().replace("session_name: prtr-intg-1-123456\n", ""))
        run("git", "-C", str(self.rec), "commit", "-qam", "old take")
        self.assertNotIn("session prtr", self.ptt("who").stdout)
        self.assertNotIn("/rename", self.ptt("handover", "integrator-1", session=sid).stdout)
        r = self.ptt("resume", "integrator-1", session=sid)
        self.assertIn("this session is already integrator-1", r.stdout)
        self.assertIn("session name: prtr-intg-1-123456\n", r.stderr)
        resume = self.rec / "roles" / "integrator" / "0002-resume.md"
        self.assertIn("\nsession_name: prtr-intg-1-123456\n", resume.read_text())
        self.assertIn("integrator-1  session prtr-intg-1-123456", self.ptt("who").stdout)
        # already named: printed again, nothing recorded
        r = self.ptt("resume", "integrator-1", session=sid)
        self.assertIn("session name: prtr-intg-1-123456\n", r.stderr)
        self.assertFalse((self.rec / "roles" / "integrator" / "0003-resume.md").exists())
        self.ptt("leave", "integrator-1", session=sid)

    def test_freed_roles_and_tasks_print_take_lines(self):
        (self.rec / "project-code").write_text("prtr\n")
        root = self.root.resolve()

        def lines(out, name, what):
            self.assertIn(f"to take it in a new session, in {root}:\n"
                          f"  Claude Code: claude -n {name} \"/ptt-take {what}\"\n"
                          f"  Codex: codex '$ptt-take {what}'\n", out)
        d = self.designer()
        path = Path(self.ptt("mktask", "probe", "--as", d, "--kind", "worker", "--requests", "1").stdout.strip())
        self.fill(path)
        lines(self.ptt("ready", "1", "--as", d).stdout, "prtr-wrkr-t1", "1")
        # a blocked task cannot be taken yet: no lines
        path = Path(self.ptt("mktask", "later", "--as", d, "--depends", "T0001").stdout.strip())
        self.fill(path)
        self.assertNotIn("new session", self.ptt("ready", "2", "--as", d).stdout)
        # a task left or freed: the next holder's name
        w = self.ptt("take", "1").stdout.strip()
        self.ptt("leave", w)
        lines(self.ptt("approve-leave", "1", "--as", d).stdout, "prtr-wrkr-t1-2", "1")
        self.ptt("take", "1")
        lines(self.ptt("free", "1", "--as", d, "--reason", "gone", "--force").stdout,
              "prtr-wrkr-t1-3", "1")
        # a sub-designer's subtask
        s = self.task("sub", d, kind="design")
        sd = self.ptt("take", s).stdout.strip()
        path = Path(self.ptt("mktask", "part", "--as", sd).stdout.strip())
        self.fill(path)
        lines(self.ptt("ready", "3.1", "--as", sd).stdout, "prtr-trck-t3.1", "3.1")
        # the roles
        i = self.ptt("take", "integrator").stdout.strip()
        lines(self.ptt("leave", i).stdout, "prtr-intg-2", "integrator")
        self.ptt("take", "integrator")
        lines(self.ptt("free", "integrator", "--as", "user", "--reason", "gone").stdout,
              "prtr-intg-3", "integrator")
        self.ptt("leave", sd)
        self.ptt("approve-leave", s, "--as", d)
        lines(self.ptt("leave", d).stdout, "prtr-dsgn-g2", "designer")


class Tasks(PttCase):
    """Task creation, dependencies, amendments and closure."""

    def test_root_design_task_stays_open(self):
        d = self.designer()
        self.assertIn("level 0, generation 1", self.ptt("whoami", d).stdout)
        self.assertIn("supervisor user", self.ptt("whoami", d).stdout)
        for args in (("done", "T0000", "--as", d), ("close", "designer", "--as", "user"),
                     ("cancel", "0", "--as", "user", "--reason", "x")):
            self.assertIn("root design", self.refused(*args))
        self.assertIn("designer    designer-g1", self.ptt("who").stdout)
        self.ptt("amend", "T0000", "--as", "user", "--text", "design document moved")
        self.assertIn("does not supervise", self.refused("amend", "T0000", "--as", d,
                                                         "--text", "x"))

    def test_adopt_clears_only_named_amendments_across_resume(self):
        d = self.designer()
        n = self.task("probe", d)
        holder = self.ptt("take", n, session="A").stdout.strip()
        for text in ("scope narrowed", "input clarified", "bounds specified"):
            self.ptt("amend", n, "--as", d, "--text", text)
        waiting = r"waits on you: amended since your take: (\d{4}-amend.md)"
        self.assertEqual(re.findall(waiting, self.ptt("inbox", holder).stdout),
                         ["0003-amend.md", "0004-amend.md", "0005-amend.md"])
        adopted = self.ptt("adopt", n, "3, 0005", "--as", holder,
                           "--text", "Updated the implementation and checks.", session="A")
        event = self.rec / "tasks" / "open" / "T0001-probe" / "0006-adopt.md"
        text = event.read_text()
        for field in (f"by: {holder}\n", "event: adopt\n", "amends: 0003, 0005\n",
                      "Updated the implementation and checks.\n"):
            self.assertIn(field, text)
        self.assertRegex(text, r"date: \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\n")
        self.assertIn("A tasks/open/T0001-probe/0006-adopt.md", adopted.stderr)
        self.assertEqual(re.findall(waiting, self.ptt("inbox", holder).stdout), ["0004-amend.md"])
        self.ptt("resume", holder, session="B")
        self.assertEqual(re.findall(waiting, self.ptt("inbox", holder).stdout), ["0004-amend.md"])
        self.assertIn("continued in another session", self.refused(
            "adopt", n, "4", "--as", holder, session="A"))
        self.ptt("adopt", n, "4", "--as", holder, session="B")
        self.assertEqual(re.findall(waiting, self.ptt("inbox", holder).stdout), [])
        self.ptt("amend", n, "--as", d, "--text", "one more requirement")
        self.assertEqual(re.findall(waiting, self.ptt("inbox", holder).stdout), ["0009-amend.md"])
        self.assertEqual(run("git", "-C", str(self.rec), "status", "--porcelain").stdout, "")

    def test_adopt_refuses_invalid_events_without_partial_writes(self):
        d = self.designer()
        n = self.task("probe", d)
        holder = self.ptt("take", n).stdout.strip()
        self.ptt("amend", n, "--as", d, "--text", "scope narrowed")
        before = run("git", "-C", str(self.rec), "rev-parse", "HEAD").stdout
        for numbers, actor, error in (("3", d, "does not hold"), ("3", "user", "does not hold"),
                                      ("9999", holder, "no event"), ("0", holder, "no event"),
                                      ("1", holder, "not an amendment"),
                                      ("2", holder, "not an amendment"),
                                      ("3,9999", holder, "no event"),
                                      ("3,2", holder, "not an amendment"),
                                      ("", holder, "event numbers"),
                                      ("3,", holder, "event numbers"),
                                      ("x", holder, "event numbers")):
            with self.subTest(numbers=numbers, actor=actor):
                self.assertIn(error, self.refused("adopt", n, numbers, "--as", actor))
                self.assertEqual(run("git", "-C", str(self.rec), "rev-parse", "HEAD").stdout, before)
                self.assertEqual(run("git", "-C", str(self.rec), "status", "--porcelain").stdout, "")
        self.ptt("adopt", n, "3,0003", "--as", holder)
        event = self.rec / "tasks" / "open" / "T0001-probe" / "0004-adopt.md"
        self.assertIn("\namends: 0003\n", event.read_text())
        self.ptt("amend", n, "--as", d, "--text", "input clarified")
        before = run("git", "-C", str(self.rec), "rev-parse", "HEAD").stdout
        for numbers in ("3", "5,3"):
            self.assertIn("already adopted", self.refused("adopt", n, numbers, "--as", holder))
            self.assertEqual(run("git", "-C", str(self.rec), "rev-parse", "HEAD").stdout, before)
            self.assertEqual(run("git", "-C", str(self.rec), "status", "--porcelain").stdout, "")
        self.assertIn("waits on you: amended since your take: 0005-amend.md",
                      self.ptt("inbox", holder).stdout)

    def test_designer_adopts_user_amendment_to_root_task(self):
        d = self.designer()
        self.ptt("amend", "T0000", "--as", "user", "--text", "design document moved")
        self.assertIn("waits on you: amended since your take: 0002-amend.md",
                      self.ptt("inbox", d).stdout)
        self.assertIn("does not hold", self.refused("adopt", "T0000", "2", "--as", "user"))
        self.ptt("adopt", "T0000", "2", "--as", d)
        event = self.rec / "tasks" / "open" / "T0000-design" / "0003-adopt.md"
        self.assertIn(f"by: {d}\n", event.read_text())
        self.assertNotIn("waits on you: amended", self.ptt("inbox", d).stdout)

    def test_root_task_has_no_dependencies(self):
        d = self.designer()
        self.assertIn("never closes", self.refused("mktask", "x", "--as", d, "--depends", "T0000"))
        self.task("first", d)
        self.assertIn("no dependencies", self.refused("amend", "T0000", "--as", "user",
                                                      "--text", "x", "--depends", "T0001"))

    def test_reserved_slugs_and_hand_written_depends(self):
        d = self.designer()
        for slug in ("designer", "integrator", "t1", "t2-x"):
            self.assertIn("reserved", self.refused("mktask", slug, "--as", d))
        self.task("first", d)
        path = Path(self.ptt("mktask", "second", "--as", d).stdout.strip())
        self.fill(path)
        path.write_text(path.read_text().replace("depends: \n", "depends: t1\n"))
        self.ptt("ready", "second", "--as", d)
        self.assertIn("waits for T0001", self.ptt("tasks").stdout)
        path = Path(self.ptt("mktask", "third", "--as", d).stdout.strip())
        self.fill(path)
        path.write_text(path.read_text().replace("depends: \n", "depends: first\n"))
        self.assertIn("as task IDs: T0001", self.refused("ready", "third", "--as", d))

    def test_sub_designer_scope(self):
        d = self.designer()
        n = self.task("adapter", d, kind="design")
        sub = self.ptt("take", n).stdout.strip()
        self.assertEqual(sub, "design-T0001")
        child = self.task("indexing", sub)
        self.assertEqual(child, "T0001.1")
        self.assertIn("does not supervise", self.refused("close", child, "--as", d))
        w = self.ptt("take", child).stdout.strip()
        self.assertIn("supervisor design-T0001", self.ptt("whoami", w).stdout)
        self.ptt("done", n, "--as", sub)
        self.assertIn("subtasks are not closed", self.refused("close", n, "--as", d))
        self.ptt("done", child, "--as", w)
        self.assertIn("reports done", self.refused("leave", sub))
        self.ptt("close", child, "--as", sub)
        self.ptt("close", n, "--as", d)

    def test_dependencies_block(self):
        d = self.designer()
        first = self.task("first", d)
        second = self.task("second", d, depends="1")
        self.assertIn("depends: T0001", (self.rec / "tasks" / "open" / "T0002-second" /
                                        "charter.md").read_text())
        self.assertIn("waits for T0001", self.ptt("tasks").stdout)
        self.assertIn("blocked", self.refused("take", second))
        h = self.ptt("take", first).stdout.strip()
        self.ptt("done", first, "--as", h)
        self.ptt("close", first, "--as", d)
        self.assertEqual(self.ptt("take", second).stdout.strip(), "track-T0002")

    def test_cancel_and_reopen(self):
        d = self.designer()
        n = self.task("x", d)
        h = self.ptt("take", n).stdout.strip()
        self.assertIn("free it first", self.refused("cancel", n, "--as", d, "--reason", "r"))
        self.ptt("done", n, "--as", h)
        self.ptt("reopen", n, "--as", d, "--reason", "acceptance 2 not met")
        self.assertNotIn("reports done", self.ptt("inbox", d).stdout)
        self.ptt("done", n, "--as", h, "--text", "criteria now met")
        self.assertIn("reports done", self.ptt("inbox", d).stdout)
        self.ptt("reopen", n, "--as", d, "--reason", "another missing criterion")
        self.ptt("free", n, "--as", d, "--reason", "rethink", "--force")
        self.ptt("cancel", n, "--as", d, "--reason", "superseded")
        self.assertTrue(any((self.rec / "tasks" / "cancelled").iterdir()))

    def test_field_values_without_line_breaks(self):
        d = self.designer()
        n = self.task("x", d)
        h = self.ptt("take", n).stdout.strip()
        self.assertIn("line breaks", self.refused("done", n, "--as", h, "--requests", "1\nby: x"))
        self.assertEqual(run("git", "-C", str(self.rec), "status", "--porcelain").stdout, "")

    def test_close_with_uncommitted_status_changes_nothing(self):
        d = self.designer()
        n = self.task("x", d)
        h = self.ptt("take", n).stdout.strip()
        self.ptt("done", n, "--as", h)
        status = next((self.rec / "tasks" / "open").glob("T0001-*/status.md"))
        status.write_text(status.read_text() + "more\n")
        self.assertIn("uncommitted", self.refused("close", n, "--as", d))
        self.assertIn("done reported", self.ptt("tasks").stdout)
        run("git", "-C", str(self.rec), "commit", "-qam", "status")
        self.ptt("close", n, "--as", d)
        self.assertTrue((self.rec / "tasks" / "done" / status.parent.name).is_dir())
        self.assertEqual(run("git", "-C", str(self.rec), "status", "--porcelain").stdout, "")

    def test_dependency_rules(self):
        d = self.designer()
        a = self.task("a", d)
        b = self.task("b", d, depends="a")
        self.assertIn("cycle", self.refused("amend", a, "--as", d, "--text", "x", "--depends", b))
        self.assertIn("itself", self.refused("amend", b, "--as", d, "--text", "x", "--depends", b))
        self.assertIn("depend on it", self.refused("cancel", a, "--as", d, "--reason", "x"))
        design = self.task("parent", d, kind="design")
        sub = self.ptt("take", design).stdout.strip()
        self.assertIn("contains it", self.refused("mktask", "c", "--as", sub, "--depends", design))
        path = Path(self.ptt("mktask", "e", "--as", d, "--depends", "1, a ,0001").stdout.strip())
        self.assertIn("depends: T0001\n", path.read_text())

    def test_names_and_free_with_done(self):
        d = self.designer()
        n = self.task("same", d)
        self.assertIn("already named", self.refused("mktask", "same", "--as", d))
        self.assertIn("starts with a letter", self.refused("mktask", "7-x", "--as", d))
        h = self.ptt("take", n).stdout.strip()
        self.ptt("done", n, "--as", h)
        self.assertIn("close or reopen", self.refused("free", n, "--as", d, "--reason", "x"))
        self.ptt("reopen", n, "--as", d, "--reason", "x")
        self.ptt("free", n, "--as", d, "--reason", "x", "--force")
        self.ptt("cancel", n, "--as", d, "--reason", "x")
        again = self.task("same", d)
        self.assertNotEqual(n, again)
        self.assertEqual(self.ptt("take", "same").stdout.strip(), f"track-{again}")
        self.ptt("free", again, "--as", d, "--reason", "gone", "--force")
        self.ptt("cancel", again, "--as", d, "--reason", "superseded")
        self.assertIn("several tasks are named same", self.refused("show", "same"))
        self.assertIn("charter.md", self.ptt("show", n).stdout)

    def test_cancel_refuses_uncommitted_task_content(self):
        d = self.designer()
        n = self.task("x", d)
        (next((self.rec / "tasks" / "open").glob("T0001-*")) / "notes.tmp").write_text("x\n")
        self.assertIn("uncommitted changes", self.refused("cancel", n, "--as", d, "--reason", "r"))

    def test_ready_since_follows_actual_dependency_transitions(self):
        designer = self.designer()
        first = self.task("first", designer)
        second = self.task("second", designer)
        third = self.task("third", designer)
        task = self.task("waiting", designer, depends=f"{first},{second}")

        def ready_rows():
            state = json.loads(self.ptt("status", "--json").stdout)
            return {r["item"]: r["since"] for r in state["rows"] if r["step"].startswith("ready to take")}

        def recorded_starts():
            directory = self.rec / "tasks/open/T0004-waiting"
            return [line.removeprefix("ready_since: ") for p in sorted(directory.glob("*.md"))
                    for line in p.read_text().splitlines() if line.startswith("ready_since: ")]

        def amend(deps, stamp):
            self.ptt("amend", task, "--as", designer, "--text", "dependencies", "--depends", deps,
                     env=dict(os.environ, GIT_COMMITTER_DATE=stamp))

        for dependency, stamp in ((first, "2020-02-08T12:00:00Z"), (second, "2020-02-07T12:00:00Z")):
            self.assertNotIn("T4", ready_rows())
            worker = self.ptt("take", dependency).stdout.strip()
            self.ptt("done", dependency, "--as", worker)
            self.ptt("close", dependency, "--as", designer, env=dict(os.environ, GIT_COMMITTER_DATE=stamp))
        self.assertEqual(ready_rows()["T4"], "2020-02-07T12:00:00Z")
        amend(first, "2020-02-09T12:00:00Z")
        self.assertEqual(ready_rows()["T4"], "2020-02-07T12:00:00Z")
        amend(third, "2020-02-10T12:00:00Z")
        self.assertNotIn("T4", ready_rows())
        amend("", "2020-02-11T12:00:00Z")
        self.assertEqual(ready_rows()["T4"], "2020-02-11T12:00:00Z")

        self.assertEqual(recorded_starts(), ["2020-02-07T12:00:00Z", "2020-02-11T12:00:00Z"])

    def test_cancel_renames_the_last_holder_but_not_an_unclaimed_task(self):
        (self.rec / "project-code").write_text("prtr\n")
        d = self.ptt("take", "designer", session="D").stdout.strip()
        n = self.task("cancelled", d)
        w = self.ptt("take", n, session="W").stdout.strip()
        self.ptt("free", n, "--as", d, "--force", "--reason", "gone", session="D")
        self.assertIn("/rename prtr-trck-t1-freed", self.ptt("inbox", session="W").stdout)
        result = self.ptt("cancel", n, "--as", d, "--reason", "unneeded", session="D")
        self.assertNotIn("nudge:", result.stderr)
        self.assertNotIn("/rename", self.ptt("inbox", w, session="D").stdout)
        out = self.ptt("inbox", "--quiet", session="W").stdout
        self.assertIn("/rename prtr-trck-t1-cancelled", out)
        self.assertEqual(self.ptt("inbox", "--quiet", session="W").stdout, "")
        n = self.task("unclaimed", d)
        result = self.ptt("cancel", n, "--as", d, "--reason", "unneeded", session="D")
        self.assertNotIn("/rename", result.stdout)
        self.assertNotIn("ended_session", self.ptt("show", n).stdout)

    def test_tool_bound_tasks_check_environment_and_amendments(self):
        d = self.designer()
        for tool, key, other in (("claude", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID"),
                                  ("codex", "CODEX_SESSION_ID", "CLAUDE_CODE_SESSION_ID"),
                                  ("agy", "ANTIGRAVITY_CONVERSATION_ID", "CODEX_THREAD_ID")):
            with self.subTest(tool=tool):
                path = Path(self.ptt("mktask", tool, "--as", d, "--tool", tool).stdout.strip())
                self.fill(path)
                n = path.parent.name.split("-")[0]
                ready = self.ptt("ready", n, "--as", d).stdout
                self.assertEqual("  Claude Code:" in ready, tool == "claude")
                self.assertEqual("  Codex:" in ready, tool == "codex")
                self.assertEqual("  Antigravity:" in ready, tool == "agy")
                for wrong in (None, "PTT_SESSION_ID", other):
                    env = dict(self.env(), **({wrong: "wrong"} if wrong else {}))
                    r = run("python3", str(self.rec / "bin/ptt"), "take", n, env=env, check=False)
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn(f"requires tool {tool}", r.stderr)
                    self.assertFalse((path.parent / "status.md").exists())
                env = dict(self.env(), **{key: tool})
                r = run("python3", str(self.rec / "bin/ptt"), "take", n, env=env)
                holder = r.stdout.strip()
                run("python3", str(self.rec / "bin/ptt"), "leave", holder, env=env)
                out = self.ptt("approve-leave", n, "--as", d).stdout
                self.assertEqual("  Claude Code:" in out, tool == "claude")
                self.assertEqual("  Codex:" in out, tool == "codex")
                self.assertEqual("  Antigravity:" in out, tool == "agy")
                replacement = {"claude": "codex", "codex": "claude", "agy": "codex"}[tool]
                self.ptt("amend", n, "--as", d, "--text", "switch tool", "--tool", replacement)
                refused = run("python3", str(self.rec / "bin/ptt"), "take", n, env=env, check=False)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn(f"requires tool {replacement}", refused.stderr)
                env = dict(self.env(), **{other: "replacement"})
                holder = run("python3", str(self.rec / "bin/ptt"), "take", n, env=env).stdout.strip()
                self.ptt("free", n, "--as", d, "--reason", "test", "--force")
                self.ptt("amend", n, "--as", d, "--text", "remove tool restriction", "--tool", "any")
                self.ptt("take", n)  # unknown tool now accepted
                self.ptt("free", n, "--as", d, "--reason", "test", "--force")

    def test_any_tool_and_invalid_tool_values(self):
        d = self.designer()
        path = Path(self.ptt("mktask", "any-tool", "--as", d, "--tool", "any").stdout.strip())
        self.fill(path)
        n = path.parent.name.split("-")[0]
        ready = self.ptt("ready", n, "--as", d).stdout
        self.assertIn("  Claude Code:", ready)
        self.assertIn("  Codex:", ready)
        self.assertIn("  Antigravity:", ready)
        for key in (None, "PTT_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "CODEX_SESSION_ID",
                    "ANTIGRAVITY_CONVERSATION_ID"):
            env = dict(self.env(), **({key: "test-id"} if key else {}))
            run("python3", str(self.rec / "bin/ptt"), "take", n, env=env)
            self.ptt("free", n, "--as", d, "--reason", "test", "--force")
        before = run("git", "-C", str(self.rec), "rev-parse", "HEAD").stdout
        self.assertIn("invalid choice", self.refused("mktask", "bad", "--as", d, "--tool", "other"))
        self.assertIn("invalid choice", self.refused("amend", n, "--as", d, "--text", "bad", "--tool", "other"))
        self.assertEqual(before, run("git", "-C", str(self.rec), "rev-parse", "HEAD").stdout)
        invalid = Path(self.ptt("mktask", "invalid", "--as", d, "--tool", "any").stdout.strip())
        self.fill(invalid)
        invalid.write_text(invalid.read_text().replace("tool: any", "tool: other"))
        self.assertIn("tool must be", self.refused("ready", "invalid", "--as", d))
        self.assertFalse(list(invalid.parent.glob("*-release.md")))
        # Invalid metadata is also refused at take, including an older released charter.
        path.write_text(path.read_text().replace("tool: any", "tool: other"))
        self.assertIn("tool must be", self.refused("take", n))


class Requests(PttCase):
    """Settling requests and recording the outcome for the task."""

    def test_record_and_pr_settle_accept_as(self):
        req = self.rec / "pr" / "open" / "000001-x"
        req.mkdir(parents=True)
        pins = self.request_pins()
        (req / "0001-request.md").write_text(f"---\n{pins}\n---\n")
        self.ptt("record", "-m", "pr 000001: submit", "--as", "track-T0001", str(req))
        run("git", "-C", str(self.rec), "config", "diff.renames", "false")
        moved = self.ptt("pr-settle", "merged", "1", "--merge-commit", "d00d123", "-m", "pr 000001: merged", "--as", "integrator-1")
        self.assertRegex(moved.stderr, r"recorded [0-9a-f]+: R100 "
                         r"pr/open/000001-x/0001-request.md -> pr/merged/000001-x/0001-request.md\n")
        log = run("git", "-C", str(self.rec), "log", "--format=%s").stdout
        self.assertIn("pr 000001: submit (by track-T0001)", log)
        self.assertIn("pr 000001: merged (by integrator-1)", log)

    def test_deprecated_pr_move_keeps_its_syntax_and_stays_out_of_help(self):
        help_text = self.ptt("--help").stdout
        self.assertIn("pr-settle", help_text)
        self.assertNotIn("pr-move", help_text)
        pins = self.request_pins()
        for number, outcome in ((1, "merged"), (2, "closed")):
            name = f"{number:06d}-compat"
            request = self.rec / "pr/open" / name
            request.mkdir(parents=True)
            (request / "0001-request.md").write_text(f"---\n{pins}\n---\n")
            self.ptt("record", "-m", "submit", str(request))
            args = ("pr-move", str(number), outcome, "-m", "settle", "--as", "integrator-1")
            extra = ("--merge-commit", "abc1234") if outcome == "merged" else ()
            result = self.ptt(*args, *extra)
            self.assertEqual(result.stdout, f"request {number:06d} moved to pr/{outcome}\n")
            self.assertNotIn("deprecated", result.stderr.lower())
            self.assertTrue((self.rec / "pr" / outcome / name / "0001-request.md").is_file())
            self.assertFalse(request.exists())
            self.assertEqual(run("git", "-C", self.rec, "log", "-1", "--format=%s").stdout,
                             "settle (by integrator-1)\n")

    def test_task_merge_event_and_legacy_backfill(self):
        designer = self.designer()
        number = self.task("probe", designer)
        holder = self.ptt("take", number).stdout.strip()
        task = self.rec / "tasks/open" / f"{number}-probe"
        pins = self.request_pins()

        def request(n):
            path = self.rec / "pr/open" / f"{n:06d}-probe"
            path.mkdir(parents=True)
            (path / "0001-request.md").write_text(
                f"---\n{pins}\ntask: {number}\nsession: {holder}\n---\n")
            self.ptt("record", "-m", "submit", str(path))
            return path

        first = request(1)
        merged = self.rec / "pr/merged"
        merged.mkdir()
        # A legacy move predates merge events and the open request hides its wait.
        run("git", "-C", self.rec, "mv", str(first), str(merged / first.name))
        run("git", "-C", self.rec, "commit", "-qm", "pr 000001: merged as 1234abcd")
        second = request(2)
        self.ptt("seed-live")
        event, = task.glob("*-merge.md")
        self.assertIn("merge_commit: 1234abcd", event.read_text())
        self.assertIn("seeded: yes", event.read_text())
        baseline = event.read_bytes()
        head = run("git", "-C", self.rec, "rev-parse", "HEAD").stdout
        (self.rec / ".git/ptt-seeded-task-merges-v3").unlink()
        self.ptt("seed-live")
        self.assertEqual(head, run("git", "-C", self.rec, "rev-parse", "HEAD").stdout)

        hook = self.rec / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        args = ("pr-settle", "merged", "2", "-m", "pr 000002: merged as deadbeef")
        self.assertIn("commit failed", self.refused(*args))
        self.assertTrue(second.exists())
        self.assertFalse((merged / second.name).exists())
        self.assertEqual(list(task.glob("*-merge.md")), [event])
        hook.unlink()
        self.ptt(*args)
        newest = max(task.glob("*-merge.md"))
        self.assertIn("request: 000002\n", newest.read_text())
        self.assertIn("merge_commit: deadbeef\n", newest.read_text())
        changed = run("git", "-C", self.rec, "show", "--format=", "--name-only",
                      "--no-renames", "HEAD").stdout.splitlines()
        self.assertIn(str(newest.relative_to(self.rec)), changed)
        self.assertIn("pr/merged/000002-probe/0001-request.md", changed)
        self.assertEqual(event.read_bytes(), baseline)

    def test_merge_notices_go_only_to_the_direct_supervisor_once(self):
        (self.rec / "project-code").write_text("prtr\n")
        sd = "00000000-0000-4000-8000-00000000dddd"
        ss = "00000000-0000-4000-8000-00000000eeee"
        si = "00000000-0000-4000-8000-00000000aaaa"
        d = self.ptt("take", "designer", session=sd).stdout.strip()
        parent = self.task("parent", d, kind="design")
        sub = self.ptt("take", parent, session=ss).stdout.strip()
        child = self.task("child", sub)
        worker = self.ptt("take", child, session="W").stdout.strip()
        top = self.task("top", d)
        tw = self.ptt("take", top, session="T").stdout.strip()
        integ = self.ptt("take", "integrator", session=si).stdout.strip()
        for holder, sid in ((d, sd), (sub, ss)):
            self.ptt("inbox", holder, session=sid)
        pins = self.request_pins()
        for number, task, requester, place, target in (
                (1, child, worker, "merged", sub),
                (2, top, tw, "merged", d),
                (3, child, sub, "merged", None),
                (4, None, worker, "merged", None),
                (5, child, worker, "closed", None)):
            with self.subTest(number=number):
                request = self.rec / "pr" / "open" / f"{number:06d}-change"
                request.mkdir(parents=True)
                task_line = f"task: {task}\n" if task else ""
                (request / "0001-request.md").write_text(
                    f"---\nkind: request\nsession: {requester}\n{pins}\n{task_line}---\n")
                self.ptt("record", "-m", "request", str(request))
                (request / "0002-decision.md").write_text(
                    f"---\nkind: decision\nauthor: user\nrecorded_by: {integ}\ndecision: "
                    f"{'merge' if place == 'merged' else 'reject'}\nmerge_commit: {'a' * 40}\n---\n")
                self.ptt("record", "-m", "decision", str(request), session=si)
                # Clear review/request notices; this check is specifically about the move.
                self.ptt("inbox", d, session=sd)
                self.ptt("inbox", sub, session=ss)
                moved = self.ptt("pr-settle", place, str(number), "-m", "move", session=si)
                notice = f"{task}: request {number:06d} merged as {'a' * 40}"
                for holder, sid in ((d, sd), (sub, ss)):
                    out = self.ptt("inbox", holder, session=sid).stdout
                    if holder == target:
                        self.assertIn(notice, out)
                        self.assertIn(f"inbox {holder}`", moved.stderr)
                    else:
                        self.assertNotIn(" merged as ", out)
                    self.assertNotIn(" merged as ", self.ptt("inbox", holder, session=sid).stdout)
                if not target:
                    # A self-authored request still has the requester's ordinary move notice.
                    self.assertNotIn(f"inbox {d}`", moved.stderr)
                    if requester != sub:
                        self.assertNotIn(f"inbox {sub}`", moved.stderr)

    def test_merge_move_requires_a_recorded_or_explicit_sha(self):
        d = self.ptt("take", "designer", session="D").stdout.strip()
        n = self.task("merged", d)
        w = self.ptt("take", n, session="W").stdout.strip()
        code = self.root / "code"
        run("git", "init", "-q", "-b", "main", str(code))
        run("git", "-C", str(code), "config", "user.name", "Test")
        run("git", "-C", str(code), "config", "user.email", "test@example.org")
        run("git", "-C", str(code), "commit", "--allow-empty", "-qm", "base")
        run("git", "-C", str(code), "checkout", "-qb", "feature")
        run("git", "-C", str(code), "commit", "--allow-empty", "-qm", "feature", "-m", "Exercise the merge.")
        run("git", "-C", str(code), "checkout", "-q", "main")
        run("git", "-C", str(code), "merge", "--no-ff", "feature", "-m", "Merge feature (pr 000001)")
        merge = run("git", "-C", str(code), "rev-parse", "HEAD").stdout.strip()
        base = run("git", "-C", code, "rev-parse", "feature^").stdout.strip()
        head = run("git", "-C", code, "rev-parse", "feature").stdout.strip()
        for number in (1, 2):
            request = self.rec / "pr" / "open" / f"{number:06d}-change"
            request.mkdir(parents=True)
            (self.rec / "pr" / "repos").write_text("code code main\n")
            (request / "0001-request.md").write_text(
                f"---\nkind: request\nsession: {w}\ntask: {n}\nrepo: code\nbase: {base}\nhead: {head}\n---\n")
            self.ptt("record", "-m", "request", str(self.rec / "pr"))
            self.ptt("inbox", d, session="D")
            args = ("pr-settle", "merged", str(number), "-m", "move")
            before = run("git", "-C", self.rec, "rev-parse", "HEAD").stdout
            for extra in ((), ("--merge-commit", "unknown")):
                self.assertIn("a merge commit SHA is required", self.refused(*args, *extra))
                self.assertTrue(request.is_dir())
                self.assertEqual(run("git", "-C", self.rec, "rev-parse", "HEAD").stdout, before)
                self.assertEqual(run("git", "-C", self.rec, "status", "--porcelain").stdout, "")
            if number == 1:
                self.ptt(*args, "--merge-commit", merge)
                expected = merge
            else:
                # Old records can have a committed move without an event or merge SHA.
                dest = self.rec / "pr/merged" / request.name
                run("git", "-C", self.rec, "mv", str(request), str(dest))
                run("git", "-C", self.rec, "commit", "-qm", "legacy move")
                expected = "unknown"
            self.assertIn(f"{n}: request {number:06d} merged as {expected}",
                          self.ptt("inbox", d, session="D").stdout)


class Record(PttCase):
    """Recording paths, including request messages and notes."""

    def test_record_root_lists_committed_files(self):
        (self.rec / "a.md").write_text("my note\n")
        (self.rec / "b.md").write_text("another session's note\n")
        template = self.rec / "tasks" / "charter-template.md"
        template.write_text(template.read_text() + "\nAn update.\n")
        r = self.ptt("record", "-m", "record root", str(self.rec))
        head = run("git", "-C", str(self.rec), "rev-parse", "--short", "HEAD").stdout.strip()
        self.assertEqual(r.stderr, f"recorded {head}: A a.md, A b.md, M tasks/charter-template.md\n")
        self.assertEqual(r.stdout, "")
        unchanged = self.ptt("record", "-m", "unchanged", str(self.rec))
        self.assertEqual((unchanged.stdout, unchanged.stderr), ("nothing to record\n", ""))

    def test_record_directory_lists_only_changed_files(self):
        notes = self.rec / "notes"
        notes.mkdir()
        (notes / "a.md").write_text("before\n")
        (notes / "unchanged.md").write_text("same\n")
        self.ptt("record", "-m", "initial notes", str(notes))
        (notes / "a.md").write_text("after\n")
        (notes / "z.md").write_text("new\n")
        r = self.ptt("record", "-m", "updated notes", str(notes))
        head = run("git", "-C", str(self.rec), "rev-parse", "--short", "HEAD").stdout.strip()
        self.assertEqual(r.stderr, f"recorded {head}: M notes/a.md, A notes/z.md\n")

    def test_record_output_limit(self):
        for count, suffix in ((10, ""), (11, ", ... (11 files total)")):
            with self.subTest(count=count):
                notes = self.rec / f"batch{count}"
                notes.mkdir()
                for i in range(count):
                    (notes / f"{i:02d}.md").write_text(f"note {i}\n")
                r = self.ptt("record", "-m", "many notes", str(notes))
                head = run("git", "-C", str(self.rec), "rev-parse", "--short", "HEAD").stdout.strip()
                expected = ", ".join(f"A {notes.name}/{i:02d}.md" for i in range(10)) + suffix
                self.assertEqual(r.stderr, f"recorded {head}: {expected}\n")

    def test_first_record_lists_files(self):
        run("git", "-C", str(self.rec), "update-ref", "-d", "refs/heads/master")
        r = self.ptt("record", "-m", "first record", str(self.rec))
        head = run("git", "-C", str(self.rec), "rev-parse", "--short", "HEAD").stdout.strip()
        paths = sorted([
            *(f"bin/lib/{p.name}" for p in (PROJECT_BIN / "lib").glob("*.py")),
            "bin/pr",
            "bin/ptt",
            "tasks/charter-template.md",
            "tasks/open/T0000-design/charter.md",
        ])
        committed = run("git", "-C", str(self.rec), "ls-tree", "-r", "--name-only", "HEAD")
        self.assertEqual(committed.stdout.splitlines(), paths)
        listed = [f"A {path}" for path in paths[:10]]
        if len(paths) > 10:
            listed.append(f"... ({len(paths)} files total)")
        self.assertEqual(r.stderr, f"recorded {head}: {', '.join(listed)}\n")

    def test_request_and_reply_commit_message_width(self):
        integrator = self.ptt("take", "integrator", session="I").stdout.strip()
        self.request_pins()
        code = self.root / "code"
        run("git", "-C", code, "config", "core.abbrev", "12")
        base = run("git", "-C", code, "rev-parse", "master").stdout.strip()
        directory = self.rec / "pr/open/000001-width"
        directory.mkdir(parents=True)

        def commit(message):
            run("git", "-C", code, "commit", "--allow-empty", "--cleanup=verbatim", "-qm", message)
            return run("git", "-C", code, "rev-parse", "HEAD").stdout.strip()

        def write(name, fields):
            path = directory / name
            path.write_text(f"---\nkind: {name[5:-3]}\n{fields}\n---\n")
            return ("record", "-m", name, str(path))

        subject = "界" * 71 + "\t"
        body = "x" * 99 + " "
        good = commit(f"{subject}\n\n{body}\n")
        bad_subject = commit(subject + "x")
        blank_body = commit("blank body\n\n \t\n")
        bad_body = commit(f"subject\n\n{body}x\n{body}xx")
        def short(sha):
            return run("git", "-C", code, "rev-parse", "--short", sha).stdout.strip()

        def check_refusal(args):
            before = run("git", "-C", self.rec, "rev-parse", "HEAD").stdout
            error = self.refused(*args)
            self.assertIn(f"commit message too wide in {short(base)}..{short(bad_body)} ", error)
            self.assertIn(f"{short(bad_subject)} line 1: 73 characters (limit 72)", error)
            self.assertIn(f"{short(bad_body)} line 3: 101 characters (limit 100)", error)
            self.assertIn(f"{short(bad_body)} line 4: 102 characters (limit 100)", error)
            missing = error.split("missing commit message body: ")[1].strip().split(", ")
            self.assertCountEqual(missing, [short(bad_subject), short(blank_body)])
            self.assertEqual(run("git", "-C", self.rec, "rev-parse", "HEAD").stdout, before)

        def decision(number):
            fields = f"author: user\nrecorded_by: {integrator}\ndecision: changes-requested"
            self.ptt(*write(f"{number:04}-decision.md", fields), session="I")

        request = f"repo: code\nbase: {base}\nhead: "
        self.assertIn("base must name a full commit SHA",
                      self.refused(*write("0001-request.md", f"repo: code\nhead: {good}")))
        unknown = "0" * len(base)
        error = self.refused(*write("0001-request.md", request + unknown))
        self.assertIn("cannot check commits in code", error)
        self.assertIn(unknown, error)
        self.assertIn(short(base), error)
        self.assertNotIn(base, error)
        check_refusal(write("0001-request.md", request + bad_body))
        self.ptt(*write("0001-request.md", request + good))
        decision(2)
        check_refusal(write("0003-reply.md", f"head: {bad_body}"))
        self.ptt(*write("0003-reply.md", f"head: {good}"))
        decision(4)
        # A rebase puts the long messages on the base side of the range.
        tip = commit("rebased topic\n\nExercise the new base.")
        self.ptt(*write("0005-reply.md", f"base: {bad_body}\nhead: {tip}"))
        decision(6)
        self.ptt(*write("0007-reply.md", f"head: {tip}"))

    def test_reword_to_record_request_and_reply(self):
        integrator = self.ptt("take", "integrator", session="I").stdout.strip()
        self.request_pins()
        code = self.root / "code"
        directory = self.rec / "pr/open/000001-bodies"
        directory.mkdir(parents=True)

        def git(*args):
            return run("git", "-C", code, *args).stdout.strip()

        def record_head(name, fields):
            head = git("rev-parse", "HEAD")
            path = directory / name
            path.write_text(f"---\nkind: {name[5:-3]}\n{fields}head: {head}\n---\n")
            return ("record", "-m", name, str(path))

        def check_missing(name, fields):
            before = run("git", "-C", self.rec, "rev-parse", "HEAD").stdout
            error = self.refused(*record_head(name, fields))
            self.assertIn(f"missing commit message body: {git('rev-parse', '--short', 'HEAD')}", error)
            self.assertEqual(run("git", "-C", self.rec, "rev-parse", "HEAD").stdout, before)

        request = "0001-request.md"
        fields = f"repo: code\nbase: {git('rev-parse', 'master')}\n"
        git("commit", "--allow-empty", "-qm", "First change")
        check_missing(request, fields)
        git("commit", "--amend", "--allow-empty", "-qm", "First change", "-m", "Explain the request.")
        self.ptt(*record_head(request, fields))

        decision = directory / "0002-decision.md"
        decision.write_text(f"---\nkind: decision\nauthor: user\nrecorded_by: {integrator}\n"
                            "decision: changes-requested\n---\n")
        self.ptt("record", "-m", "request changes", str(decision), session="I")
        reply = "0003-reply.md"
        git("checkout", "-qb", "revision")
        git("commit", "--allow-empty", "--cleanup=verbatim", "-qm", "Revision\n\n \t\n")
        check_missing(reply, "")
        git("commit", "--amend", "--allow-empty", "-qm", "Revision\nExplain the reply.")
        check_missing(reply, "")
        git("commit", "--amend", "--allow-empty", "-qm", "Revision", "-m", "Explain the reply.")
        git("checkout", "-q", "topic")
        git("merge", "--no-ff", "revision", "-m", "m" * 73)
        error = self.refused(*record_head(reply, ""))
        self.assertIn(f"{git('rev-parse', '--short', 'HEAD')} line 1: 73 characters", error)
        self.assertNotIn("missing commit message body", error)
        git("commit", "--amend", "--allow-empty", "-qm", "Merge revision")
        self.ptt(*record_head(reply, ""))
        recorded = run("git", "-C", self.rec, "show", f"HEAD:pr/open/{directory.name}/{reply}").stdout
        self.assertIn(f"head: {git('rev-parse', 'HEAD')}\n", recorded)

    def test_direct_decision_after_review(self):
        author = self.ptt("take", "designer", session="D").stdout.strip()
        integrator = self.ptt("take", "integrator", session="I").stdout.strip()
        directory = self.rec / "pr/open/000049-example"
        directory.mkdir(parents=True)
        pins = self.request_pins()
        head = run("git", "-C", self.root / "code", "rev-parse", "HEAD").stdout.strip()

        def write(name, fields, body, session, error=None):
            if name != "0001-request.md":
                fields += f"\nhead: {head}"
            path = directory / name
            path.write_text(f"---\nkind: {name[5:-3]}\n{fields}\n---\n\n{body}\n")
            args = ("record", "-m", name, str(path))
            if error:
                self.assertIn(error, self.refused(*args, session=session))
                path.unlink()
            else:
                self.ptt(*args, session=session)

        def check_turn(list_step, row_step, actor, seen):
            listing = run(str(self.rec / "bin/pr"), "list").stdout
            self.assertIn(list_step, next(line for line in listing.splitlines() if line.startswith("000049 ")))
            # status_row also checks the terminal section and requires exactly one row for this request.
            return self.status_row("PR 49", row_step, actor, seen)

        requester = f"author: requester\nsession: {author}"
        reviewer = f"author: reviewer\nsession: {integrator}"
        decision = f"author: user\nrecorded_by: {integrator}\ndecision: changes-requested"
        comments = "## Comments\nC1 (required): Add the release note.\nC2 (required): Rebase the branch."
        write("0001-request.md", requester + "\nreview_flow: response", "", "D", "omit review_flow")
        write("0001-request.md", requester + "\n" + pins, "", "D")
        write("0002-review.md", reviewer + "\nrecommendation: changes-requested", comments, "I")
        row = check_turn("waiting for decision", "waiting for decision", "user", None)
        self.assertEqual(row["detail"], dict(request=49, review="0002", recommendation="changes-requested",
                                             required=["C1", "C2"], author="none", disputed=[]))
        self.assertIn("    review 0002, changes-requested, required: C1, C2",
                      self.ptt("status").stdout.splitlines())
        self.assertNotIn("new review", self.ptt("inbox", session="D").stdout)
        write("0003-response.md", requester + "\nstance: agree", "", "D", "no response")
        write("0003-reply.md", requester, "", "D", "recorded changes decision")
        write("0003-decision.md", decision + "\ncondition: author-agrees", "", "I", "without condition")
        write("0003-decision.md", decision, "", "D", "integrator records")
        write("0003-decision.md", decision, "1 AtE: Changes as in review 0002.", "I")
        check_turn("waiting for author", "changes decided (the author)", author, False)
        self.assertIn("new decision 0003", self.ptt("inbox", session="D").stdout)
        write("0004-reply.md", requester, "Decision 0003 implemented as approved.", "D")
        check_turn("waiting for review", "waiting for review", integrator, False)

        write("0005-review.md", reviewer + "\nrecommendation: changes-requested",
              "## Comments\nC3 (required): Revise the note.\nC4 (required): Rebase again.", "I")
        selected = "Apply only C3.\n\n## Required comment overrides\nC4: The base already contains the fix."
        write("0006-decision.md", decision, selected, "I")
        check_turn("waiting for author", "changes decided (the author)", author, False)
        self.assertIn(selected, run(str(self.rec / "bin/pr"), "show", "49").stdout)
        write("0007-reply.md", requester, "Decision 0006 implemented as approved.", "D")
        write("0008-review.md", reviewer + "\nrecommendation: merge", "No departures.", "I")
        row = check_turn("waiting for decision", "waiting for decision", "user", None)
        self.assertEqual(row["detail"], dict(request=49, review="0008", recommendation="merge",
                                             required=[], author="none", disputed=[]))
        write("0009-decision.md", f"author: user\nrecorded_by: {integrator}\ndecision: merge", "1 AtE: Merge.", "I")
        check_turn("decided merge, not applied", "decided merge, not applied", integrator, True)

    def import_marked_request(self, directory, fields):
        # The old client wrote this marker before the records were opened by this version.
        path = directory / "0001-request.md"
        path.write_text(f"---\nkind: request\nreview_flow: response\n{fields}\n---\n")
        run("git", "-C", str(self.rec), "add", "--", str(path))
        run("git", "-C", str(self.rec), "commit", "-qm", "import marked request")

    def test_review_response_and_early_decision(self):
        author = self.ptt("take", "designer", session="D").stdout.strip()
        integrator = self.ptt("take", "integrator", session="I").stdout.strip()
        directory = self.rec / "pr/open/000001-probe"
        directory.mkdir(parents=True)
        pins = self.request_pins()
        head = run("git", "-C", self.root / "code", "rev-parse", "HEAD").stdout.strip()

        def message(name, fields, body="", writer="I", error=None):
            path = directory / name
            path.write_text(f"---\nkind: {name[5:-3]}\nhead: {head}\n{fields}\n---\n{body}\n")
            if error:
                self.assertIn(error, self.refused("record", "-m", name, str(path), session=writer))
                path.unlink()
            else:
                day = name[2:4]
                env = dict(os.environ, GIT_COMMITTER_DATE=f"2020-05-{day}T03:00:00+0300")
                self.ptt("record", "-m", name, str(path), session=writer, env=env)
                state = json.loads(self.ptt("status", "--json").stdout)
                row, = (r for r in state["rows"] if r["item"] == "PR 1")
                self.assertEqual(row["since"], f"2020-05-{day}T00:00:00Z")
                self.assertEqual(state["requests"][0]["since"], row["since"])

        def step():
            return run(str(self.rec / "bin/pr"), "list").stdout

        changes = f"session: {integrator}\nrecommendation: changes-requested"
        fields = f"author: requester\nsession: {author}"
        response = fields + "\nreview: 0002\nstance: agree"
        decision = f"author: user\nrecorded_by: {integrator}\ndecision: changes-requested"
        self.import_marked_request(directory, fields + "\n" + pins)
        message("0002-review.md", changes, "C1 (required): Check the bound.")
        self.assertIn("waiting for the author's response", step())
        self.status_row("PR 1", "waiting for the author's response", author, False)
        message("0003-response.md", response, "Agree with all changes as reviewed.",
                writer="I", error="request author")
        message("0003-response.md", response, "Agree with all changes as reviewed.", writer="D")
        self.assertIn("waiting for decision", step())
        row = self.status_row("PR 1", "waiting for decision", "user", None)
        self.assertEqual(row["detail"], dict(request=1, review="0002", recommendation="changes-requested",
                                             required=["C1"], author="agrees", disputed=[]))
        self.assertIn("review 0002, changes-requested, required: C1, author agrees",
                      self.ptt("status").stdout)
        self.assertIn("new response 0003, waiting for decision", self.ptt("inbox", session="I").stdout)
        message("0004-response.md", response, "Again.", writer="D", error="unanswered")
        message("0004-decision.md", decision + "\nresponse: none", error="cite response 0003")
        message("0004-decision.md", decision + "\nresponse: 0003")
        message("0005-reply.md", fields, writer="D")
        self.assertIn("waiting for review", step())
        message("0006-review.md", changes)
        message("0007-response.md", response, "Stale round.", writer="D", error="current review")
        message("0007-decision.md", decision, error="response: none")
        message("0007-decision.md", decision + "\nresponse: none")
        self.assertIn("response: none", run(str(self.rec / "bin/pr"), "show", "1").stdout)
        self.assertIn("waiting for author", step())
        self.status_row("PR 1", "changes decided (the author)", author, False)
        message("0008-response.md", fields + "\nreview: 0006", "Late.", writer="D", error="unanswered")
        message("0008-reply.md", fields, writer="D")
        message("0009-review.md", f"session: {integrator}\nrecommendation: merge")
        self.assertIn("waiting for decision", step())
        row = self.status_row("PR 1", "waiting for decision", "user", None)
        self.assertEqual(row["detail"], dict(request=1, review="0009", recommendation="merge",
                                             required=[], author="none", disputed=[]))
        message("0010-response.md", fields + "\nreview: 0009", "Agree.", writer="D", error="unanswered")

    def test_conditional_decision_only_returns_disputes_to_the_user(self):
        author = self.ptt("take", "designer", session="D").stdout.strip()
        integrator = self.ptt("take", "integrator", session="I").stdout.strip()
        (self.rec / "pr").mkdir()
        pins = self.request_pins()
        head = run("git", "-C", self.root / "code", "rev-parse", "HEAD").stdout.strip()
        request_fields = f"author: requester\nsession: {author}"
        decision = f"author: user\nrecorded_by: {integrator}\ndecision: changes-requested"
        condition = decision + "\ncondition: author-agrees\nreview: 0002\nresponse: none"
        response = request_fields + "\nreview: 0002"
        for number, stance in enumerate(("agree", "C2"), 1):
            directory = self.rec / f"pr/open/{number:06d}-probe"
            directory.mkdir(parents=True)
            item = f"PR {number}"

            def record(name, fields, session, body="", error=None):
                path = directory / name
                path.write_text(f"---\nkind: {name[5:-3]}\nhead: {head}\n{fields}\n---\n{body}\n")
                args = ("record", "-m", name, str(path))
                if error:
                    self.assertIn(error, self.refused(*args, session=session))
                    path.unlink()
                else:
                    self.ptt(*args, session=session)

            self.import_marked_request(directory, request_fields + "\n" + pins)
            record("0002-review.md", f"session: {integrator}\nrecommendation: changes-requested",
                   "I", "## Comments\nC1 (required): Add a note.\nC2 (required): Update the branch.")
            record("0003-decision.md", condition, "D", error="integrator")
            record("0003-decision.md", condition.replace("0002", "0001"), "I", error="cite")
            record("0003-decision.md", condition, "I")
            self.status_row(item, "waiting for the author's response", author, False)
            record("0004-reply.md", request_fields, "D", error="needs the author's response")
            for invalid in ("", "C3", "C2 C2"):
                record("0004-response.md", response + f"\nstance: {invalid}", "D",
                       "My stance.", error="stance must")
            record("0004-response.md", response + f"\nstance: {stance}", "D", "My stance.")
            record("0005-response.md", response + "\nstance: agree", "D", "Again.", error="unanswered")
            step = ("changes decided (the author)" if stance == "agree"
                    else "waiting for decision on C2")
            listing = run(str(self.rec / "bin/pr"), "list").stdout
            self.assertIn(step, next(line for line in listing.splitlines()
                                     if line.startswith(f"{number:06d} ")))
            self.assertIn("new response 0004, " + step, self.ptt("inbox", session="I").stdout)
            rows = json.loads(self.ptt("status", "--json").stdout)["rows"]
            user_rows = [row for row in rows if row["actor"] == "user"]
            if stance == "agree":
                self.status_row(item, step, author, True)
                self.assertEqual(user_rows, [])
            else:
                row = self.status_row(item, step, "user", None)
                self.assertEqual(row["detail"], dict(request=number, review="0002", recommendation="changes-requested",
                                                     required=["C2"], author="disputes", disputed=["C2"]))
                text = self.ptt("status").stdout
                self.assertIn("review 0002, changes-requested, required: C2, author disputes C2", text)
                self.assertNotIn("C1", text)
                self.assertEqual([row["item"] for row in user_rows], [item])
                record("0005-reply.md", request_fields, "D", error="still need a decision")
                record("0005-decision.md", decision + "\nresponse: 0004", "I")
                self.status_row(item, "changes decided (the author)", author, False)
            record("0006-reply.md", request_fields, "D")
            self.status_row(item, "waiting for review", integrator, False)

    def test_record_deletions(self):
        """A deletion is recorded after `rm` or after `git rm`; a path that is
        gone already, or never was, is refused and says which."""
        for name in ("a.md", "b.md"):
            (self.rec / name).write_text("x\n")
            self.ptt("record", "-m", f"add {name}", str(self.rec / name))
        (self.rec / "a.md").unlink()
        deleted = self.ptt("record", "-m", "delete a", str(self.rec / "a.md"))
        self.assertRegex(deleted.stderr, r"recorded [0-9a-f]+: D a.md\n")
        run("git", "-C", str(self.rec), "rm", "-q", "b.md")
        deleted = self.ptt("record", "-m", "delete b", str(self.rec / "b.md"))
        self.assertRegex(deleted.stderr, r"recorded [0-9a-f]+: D b.md\n")
        git = lambda *a: run("git", "-C", str(self.rec), *a).stdout
        self.assertEqual(git("ls-tree", "--name-only", "HEAD", "--", "a.md", "b.md"), "")
        self.assertEqual(git("status", "--porcelain"), "")
        gone = git("rev-parse", "--short", "HEAD").strip()
        r = self.ptt("record", "-m", "delete b again", str(self.rec / "b.md"),
                     check=False)
        self.assertIn(f"b.md is not in the records: already deleted (records {gone})", r.stderr)
        r = self.ptt("record", "-m", "typo", str(self.rec / "c.md"), check=False)
        self.assertIn("c.md is not in the records\n", r.stderr)

    def test_record_keeps_other_staged_changes(self):
        (self.rec / "a.txt").write_text("a\n")
        (self.rec / "b.txt").write_text("b\n")
        run("git", "-C", str(self.rec), "add", "b.txt")
        r = self.ptt("record", "-m", "a only", str(self.rec / "a.txt"))
        self.assertEqual(r.stdout, "")
        self.assertRegex(r.stderr, r"recorded [0-9a-f]+: A a.txt\n")
        self.assertIn("A  b.txt", run("git", "-C", str(self.rec), "status", "--porcelain").stdout)
        self.assertIn("outside", self.refused("record", "-m", "x", "/etc/hostname"))

    def test_stray_write_after_move_refused(self):
        req = self.rec / "pr" / "open" / "000001-x"
        req.mkdir(parents=True)
        pins = self.request_pins()
        (req / "0001-request.md").write_text(f"---\n{pins}\n---\n")
        self.ptt("record", "-m", "submit", str(req))
        merged = self.rec / "pr" / "merged" / "000001-x"
        self.assertIn("moved to pr/merged", self.ptt("pr-settle", "merged", "1", "-m", "pr 000001: merged as abcd").stdout)
        self.assertTrue((merged / "0001-request.md").exists())
        self.assertEqual(run("git", "-C", str(self.rec), "status", "--porcelain").stdout, "")
        req.mkdir()
        (req / "0004-reply.md").write_text("late\n")
        self.assertIn("now pr/merged/000001-x", self.refused("record", "-m", "reply",
                                                             str(req / "0004-reply.md")))

    def test_note_stamps_and_recorded_owner(self):
        designer = self.designer()
        note = self.rec / "handoff/notes/probe.md"
        note.parent.mkdir(parents=True)
        original = "---\nto: integrator\n---\n\nFirst.\n"
        note.write_text(original)
        first, second = "2020-01-02T03:04:05Z", "2021-02-03T04:05:06Z"
        for stamp in (first, second):
            self.ptt("record", "-m", "note", str(note), "--as", designer,
                     env=dict(os.environ, GIT_COMMITTER_DATE=stamp))
            text = note.read_text()
            self.assertEqual(text.count("updated:"), 1)
            self.assertIn(f"updated: {stamp}\n", text)
            self.assertEqual(text.count(f"from: {designer}\n"), 1)
            note.write_text(text + "More.\n")
        note.write_text(original)
        self.assertIn("only its author", self.refused("record", "-m", "edit", str(note)))
        self.assertEqual(note.read_text(), original)
        other = note.with_name("other.md")
        other.write_text(original.replace("to:", "from: another\nto:"))
        self.assertIn("from: must name", self.refused("record", "-m", "edit", str(note.parent),
                                                     "--as", designer))
        self.assertEqual(note.read_text(), original)

    def test_stamping_refuses_a_link_and_preserves_pending_notes_on_failure(self):
        notes = self.rec / "handoff/notes"
        notes.mkdir(parents=True)
        target = self.root / "outside.md"
        original = b"---\r\nto: designer\r\n---\r\n\r\nBody.\r\n"
        target.write_bytes(original)
        link = notes / "link.md"
        link.symlink_to(target)
        self.assertIn("regular file", self.refused("record", "-m", "note", str(notes)))
        self.assertEqual(target.read_bytes(), original)
        link.unlink()
        note = notes / "one.md"
        note.write_bytes(original)
        hook = self.rec / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        self.assertIn("nothing recorded", self.refused("record", "-m", "note", str(notes)))
        self.assertEqual(note.read_bytes(), original)

    def test_note_needs_a_recipient_in_front_matter(self):
        """Recording a note added or changed refuses one whose front matter
        names no role or open task, and records nothing; a deletion
        passes. A note written before the check, without `to:`, still goes
        to the designer, marked."""
        d = self.ptt("take", "designer", session="D").stdout.strip()
        n = self.task("probe", d)
        w = self.ptt("take", n, session="W").stdout.strip()
        done, cancelled = self.task("done", d), self.task("dropped", d)
        g = self.ptt("take", done, session="G").stdout.strip()
        self.ptt("done", done, "--as", g, session="G")
        self.ptt("close", done, "--as", d, session="D")
        self.ptt("cancel", cancelled, "--as", d, "--reason", "not needed", session="D")
        self.ptt("mktask", "draft", "--as", d)          # T0004, a draft: open, no holder
        notes = self.rec / "handoff" / "notes"
        notes.mkdir(parents=True)
        head = lambda: run("git", "-C", str(self.rec), "rev-parse", "HEAD").stdout
        header = "A note begins with front matter naming its recipient (designer, " \
                 "integrator, or an open task's ID such as T0007):\n---\nto: designer\n---\n"
        for text, why in (("bounds\n", "no front matter"),
                          ("to: T0001\n\nbounds\n", "a `to:` line outside front matter"),
                          ("---\nfrom: me\n---\n\nbounds\n", "front matter without `to:`"),
                          ("---\nto: T0099\n---\n\nbounds\n",
                           "`to: T0099` names neither designer, integrator, nor an open task"),
                          ("---\nto: wall-distance\n---\n\nbounds\n",
                           "`to: wall-distance` names neither designer, integrator, nor an "
                           "open task"),
                          ("---\nto: T0002\n---\n\nbounds\n",
                           "`to: T0002` names a task that is done, with no holder"),
                          ("---\nto: 3\n---\n\nbounds\n",
                           "`to: 3` names a task that is cancelled, with no holder")):
            (notes / "x.md").write_text(text)
            before = head()
            for target in (notes / "x.md", notes, self.rec):
                err = self.refused("record", "-m", "note", str(target), session="W")
                self.assertEqual(err, f"ptt: handoff/notes/x.md: {why}; nothing recorded. "
                                 + header, text)
                self.assertEqual(head(), before)
                self.assertEqual(run("git", "-C", str(self.rec), "status", "--porcelain",
                                     "--untracked-files=all").stdout, "?? handoff/notes/x.md\n")
        for to, who in (("designer", d), ("integrator", None), ("T0001", w), ("1", w),
                        ("t0000", d), ("T0004", None)):
            (notes / "x.md").write_text(f"---\nto: {to}\n---\n\nbounds\n")
            self.ptt("record", "-m", f"note to {to}", str(notes / "x.md"))
            for holder in (d, w):
                waits = "a note to you: handoff/notes/x.md;" in self.ptt("inbox", holder).stdout
                self.assertEqual(waits, holder == who, (to, holder))
        stamp = re.search(r"(?m)^updated: (.+)$", (notes / "x.md").read_text())[1]
        run("git", "-C", str(self.rec), "mv", str(notes / "x.md"), str(notes / "y.md"))
        renamed = self.ptt("record", "-m", "renamed", str(notes),
                           env=dict(os.environ, GIT_COMMITTER_DATE=stamp))
        self.assertIn("R100 handoff/notes/x.md -> handoff/notes/y.md", renamed.stderr)
        (notes / "x.md").write_text("changed without front matter\n")
        self.assertIn("no front matter", self.refused("record", "-m", "edit", str(notes / "x.md")))
        old = notes / "old.md"                          # written before the check
        old.write_text("to: T0001\n\nbounds\n")
        run("git", "-C", str(self.rec), "add", str(old))
        run("git", "-C", str(self.rec), "commit", "-qm", "old note")
        out = self.ptt("inbox", d).stdout
        mark = "; it names no recipient (no `to:` in front matter), so it is the designer's"
        self.assertIn(f"read handoff/notes/old.md: a note to you{mark} (", out)
        self.assertIn(f"waits on you: a note to you: handoff/notes/old.md{mark}; once read", out)
        self.assertNotIn("old.md", self.ptt("inbox", w).stdout)
        old.unlink()
        r = self.ptt("record", "-m", "old note read", str(old), session="D")
        self.assertIn("D handoff/notes/old.md", r.stderr)

    def test_record_stamps_new_request_messages_and_keeps_old_dates(self):
        directory = self.rec / "pr/open/000001-probe"
        directory.mkdir(parents=True)
        request = directory / "0001-request.md"
        original = b"---\nkind: request\ndate: 2019-10-21\n---\n"
        request.write_bytes(original)
        run("git", "-C", self.rec, "add", str(request))
        run("git", "-C", self.rec, "commit", "-qm", "legacy request")

        def check(expected):
            state = json.loads(self.ptt("status", "--json").stdout)
            row, = (r for r in state["rows"] if r["item"] == "PR 1")
            self.assertEqual(row["since"], expected)
            self.assertEqual(state["requests"][0]["since"], expected)

        check(None)
        review = directory / "0002-review.md"
        draft = b"---\r\nkind: review\r\ndate: 2019-10-22\r\n---\r\ndate: keep body\r\n"
        review.write_bytes(draft)
        hook = self.rec / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        self.assertIn("nothing recorded", self.refused("record", "-m", "review", str(directory)))
        self.assertEqual(review.read_bytes(), draft)
        hook.unlink()
        env = dict(os.environ, GIT_COMMITTER_DATE="2020-01-02T03:04:05+0300")
        self.ptt("record", "-m", "review", str(directory), env=env)
        stamp = "2020-01-02T00:04:05Z"
        self.assertEqual(review.read_bytes(), draft.replace(b"2019-10-22", stamp.encode()))
        self.assertEqual(request.read_bytes(), original)
        check(stamp)
        self.assertIn("nothing to record", self.ptt("record", "-m", "retry", str(review)).stdout)

        self.ptt("pr-settle", "merged", "1", "-m", "pr 000001: merged as abcd")
        merged = self.rec / "pr/merged" / directory.name
        self.assertEqual((merged / request.name).read_bytes(), original)
        cleanup = merged / "0003-cleanup.md"
        cleanup.write_text("---\ndate: 2099-01-01T00:00:00Z\n---\n")
        self.ptt("record", "-m", "cleanup", str(cleanup), env=env)
        self.assertEqual(cleanup.read_text(), f"---\ndate: {stamp}\n---\n")


class Reading(PttCase):
    """Task listings, status, identity and inbox output."""

    def test_read_commands_start_only_the_required_git_processes(self):
        designer = self.ptt("take", "designer", session="D").stdout.strip()
        integrator = self.ptt("take", "integrator", session="I").stdout.strip()
        number = self.task("probe", designer, kind="worker")
        worker = self.ptt("take", number, session="W").stdout.strip()
        status = self.rec / "tasks/open/T0001-probe/status.md"
        status.write_text(status.read_text() + "\nBenchmark update.\n")
        self.ptt("record", "--as", worker, "-m", "task status", str(status), session="W")
        pins = self.request_pins()
        req = self.rec / "pr/open/000001-probe"
        req.mkdir(parents=True)
        (req / "0001-request.md").write_text(
            f"---\nkind: request\nsession: {worker}\ntask: {number}\n{pins}\n---\n")
        self.ptt("record", "--as", worker, "-m", "request", str(req), session="W")
        self.ptt("pr-settle", "merged", "1", "--as", integrator,
                 "-m", "pr 000001: merged as cafe1234", session="I")
        receipt = self.rec / ".git/ptt-inbox" / worker
        receipt.parent.mkdir(exist_ok=True)
        before_merge = run("git", "-C", self.rec, "rev-parse", "HEAD^").stdout
        identity = ["rev-parse"]
        diff = identity + ["cat-file", "diff-tree"]
        for command, session, expected in (
                (["status"], "W", diff + ["cat-file"]),
                (["inbox", "--quiet"], "W", diff + ["log"]),
                (["inbox", "--quiet"], "X", identity),
                (["whoami"], "W", identity),
                (["who"], "W", diff + ["log"] * 3)):
            with self.subTest(command=command, session=session):
                receipt.write_text(before_merge)
                trace = self.root / ("-".join(command + [session]) + ".trace")
                env = dict(self.env(session=session), GIT_TRACE2_EVENT=str(trace))
                result = run(sys.executable, self.rec / "bin/ptt", *command, env=env)
                events = [json.loads(line) for line in trace.read_text().splitlines()]
                starts = [e for e in events if e["event"] == "start"]
                kinds = [e["name"] for e in events if e["event"] == "cmd_name"]
                self.assertEqual(len(starts), len(expected))
                self.assertEqual(kinds, expected)
                for event in starts:
                    argv = event["argv"]
                    if "log" in argv:
                        self.assertIn("-1", argv)
                        self.assertTrue(any(re.fullmatch(r"[0-9a-f]+\.\.HEAD", a) for a in argv))
                        self.assertIn("--", argv)
                if command == ["inbox", "--quiet"]:
                    self.assertEqual(bool(result.stdout), session == "W")

    def test_single_whoami_reads_only_live_task_histories(self):
        self.designer()
        archived = self.rec / "tasks/done/T0001-finished"
        archived.mkdir(parents=True)
        (archived / "0001-close.md").write_text("---\nevent: close\n---\n")
        tool = load_tool(self.rec / "bin", "ptt")
        read = Path.read_text
        paths = []

        def track(path):
            paths.append(path)
            return read(path)

        out = StringIO()
        with patch.object(Path, "read_text", track), redirect_stdout(out):
            tool["cmd_whoami"](SimpleNamespace(name="designer-g1"))
        self.assertIn("supervisor user", out.getvalue())
        self.assertFalse(any(archived in path.parents for path in paths))

    def test_holder_sees_amendments_since_its_take(self):
        d = self.designer()
        n = self.task("probe", d)
        self.ptt("amend", n, "--as", d, "--text", "before the take")
        holder = self.ptt("take", n).stdout.strip()
        self.assertNotIn("amended", self.ptt("inbox", holder).stdout)
        self.ptt("amend", n, "--as", d, "--text", "scope narrowed")
        out = self.ptt("inbox", holder).stdout
        self.assertRegex(out, r"amended since your take: \d{4}-amend.md; read it with `ptt show T0001`")
        self.ptt("leave", holder)
        self.ptt("approve-leave", n, "--as", d)
        self.assertNotIn("amended", self.ptt("inbox", self.ptt("take", n).stdout.strip()).stdout)

    def test_loose_task_files_are_reported(self):
        d = self.designer()
        stray = self.rec / "tasks" / "open" / "T0009-stray"
        stray.mkdir(parents=True)
        (stray / "charter.md").write_text("x\n")
        out = self.ptt("tasks").stdout
        self.assertIn("uncommitted in the records repository", out)
        self.assertIn("  tasks/open/T0009-stray/charter.md", out)

    def test_inbox_hook_uses_event_identity_and_keeps_override(self):
        holder = self.ptt("take", "designer", session="D").stdout.strip()
        task = self.task("hook", holder)
        worker = self.ptt("take", task, session="W").stdout.strip()
        self.ptt("amend", task, "--as", holder, "--text", "new requirement", session="D")

        def hook(payload, env=None, quiet=True):
            return run("python3", str(self.rec / "bin" / "ptt"), "inbox", "--hook",
                       *(["--quiet"] if quiet else []), input=payload, check=False,
                       env=self.env() if env is None else env)

        event = json.dumps(dict(hook_event_name="UserPromptSubmit", session_id="W"))
        for bad in ("not json", "[]", "{}", '{"session_id":"W"}',
                    '{"hook_event_name":"UserPromptSubmit","session_id":123}',
                    '{"hook_event_name":"UserPromptSubmit","session_id":""}'):
            result = hook(bad)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertIn("expected", hook("{}", quiet=False).stderr)
        env = dict(self.env(), CODEX_THREAD_ID="wrong", CODEX_SESSION_ID="wrong")
        result = hook(event, env=env)
        self.assertEqual(result.returncode, 0)
        self.assertIn(f"ptt inbox for {worker}", result.stdout)
        self.assertIn("amend event", result.stdout)
        self.assertEqual(hook(event).stdout, "")
        self.ptt("amend", task, "--as", holder, "--text", "another requirement", session="D")
        wrong = json.dumps(dict(hook_event_name="UserPromptSubmit", session_id="wrong"))
        self.assertIn("amend event", hook(wrong, env=self.env(session="W")).stdout)
        self.ptt("done", task, "--as", worker, session="W")
        self.ptt("close", task, "--as", holder, session="D")
        self.assertIn("was closed", hook(event).stdout)
        self.assertEqual(hook(event).stdout, "")

    def test_inbox_hook_answers_antigravity_in_json(self):
        """PreInvocation: JSON out, `{}` when nothing is new, on a later
        invocation of the same turn, and on any error."""
        holder = self.ptt("take", "designer", session="D").stdout.strip()
        task = self.task("hook", holder)
        worker = self.ptt("take", task, session="W").stdout.strip()

        def hook(payload, env=None):
            result = run("python3", str(self.rec / "bin" / "ptt"), "inbox", "--quiet", "--hook",
                         input=payload, check=False, env=self.env() if env is None else env)
            self.assertEqual((result.returncode, result.stderr), (0, ""))
            return json.loads(result.stdout)

        def event(number, sid="W"):
            return json.dumps(dict(hookEventName="PreInvocation", conversationId=sid,
                                   invocationNum=number, initialNumSteps=3, cwd="/elsewhere"))

        self.assertEqual(hook(event(0)), {})
        self.ptt("amend", task, "--as", holder, "--text", "new requirement", session="D")
        self.assertEqual(hook(event(1)), {})      # not the turn's first invocation
        env = dict(self.env(), ANTIGRAVITY_CONVERSATION_ID="other")
        answer = hook(event(0), env=env)
        text = answer["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertEqual(list(answer), ["injectSteps"])
        self.assertTrue(text.startswith(f"ptt inbox for {worker} (new in the records"), text)
        self.assertIn("amend event", text)
        self.assertEqual(hook(event(0)), {})      # the mark moved
        for bad in ('{"hookEventName":"PreInvocation"}',
                    '{"hookEventName":"PreInvocation","conversationId":""}',
                    '{"hookEventName":"PreInvocation","conversationId":7}'):
            self.assertEqual(hook(bad), {})
        shutil.rmtree(self.rec / ".git")
        self.assertEqual(hook(event(0)), {})

    def test_note_reaches_its_recipient_until_deleted(self):
        """A note goes to the role or task its `to:` names, not to its author;
        it waits on the recipient, also a later holder, until it is deleted."""
        d = self.ptt("take", "designer", session="D").stdout.strip()
        n = self.task("probe", d)
        w = self.ptt("take", n, session="W").stdout.strip()
        notes = self.rec / "handoff" / "notes"
        notes.mkdir(parents=True)
        (notes / "to-integrator.md").write_text("---\nto: integrator\n---\n\nmerge order\n")
        self.ptt("record", "-m", "note to the integrator", str(notes / "to-integrator.md"),
                 "--as", d, session="D")
        (notes / "to-task.md").write_text("---\nto: T0001\n---\n\nmind the bounds\n")
        self.ptt("record", "-m", "note to T0001", str(notes / "to-task.md"), "--as", d,
                 session="D")
        out = self.ptt("inbox", d).stdout
        self.assertNotIn("to-integrator", out)
        self.assertNotIn("to-task", out)
        out = self.ptt("inbox", w).stdout
        self.assertIn("read handoff/notes/to-task.md: a note to you", out)
        self.assertNotIn("to-integrator", out)
        i = self.ptt("take", "integrator", session="I").stdout.strip()
        out = self.ptt("inbox", i).stdout
        self.assertIn("waits on you: a note to you: handoff/notes/to-integrator.md", out)
        self.assertNotIn("to-task", out)
        (notes / "to-integrator.md").unlink()
        self.ptt("record", "-m", "note read", str(notes / "to-integrator.md"), "--as", i,
                 session="I")
        self.assertNotIn("to-integrator", self.ptt("inbox", i).stdout)

    def test_note_without_author_reaches_recipient_even_when_commit_names_them(self):
        designer = self.designer()
        notes = self.rec / "handoff/notes"
        notes.mkdir(parents=True)
        (notes / "legacy.md").write_text("---\nto: designer\n---\n")
        (notes / "own.md").write_text(f"---\nto: designer\nfrom: {designer}\n---\n")
        run("git", "-C", self.rec, "add", "handoff/notes")
        run("git", "-C", self.rec, "commit", "-qm", f"notes by {designer}")
        rows = json.loads(self.ptt("status", "--json").stdout)["rows"]
        self.assertEqual([(r["item"], r["actor"]) for r in rows if r["step"] == "read the note"],
                         [("note legacy.md", designer)])
        inbox = self.ptt("inbox", designer).stdout
        self.assertIn("a note to you: handoff/notes/legacy.md", inbox)
        self.assertNotIn("own.md", inbox)

    def test_decision_detail_for_imported_reviews_and_responses(self):
        # Import a records snapshot, including an older response without stance.
        directory = self.rec / "pr/open/000001-example"
        directory.mkdir(parents=True)
        (self.rec / "pr/repos").write_text("code code master\n")
        (directory / "0001-request.md").write_text("---\nkind: request\nreview_flow: response\n---\n")

        def put(name, fields, body):
            (directory / name).write_text(f"---\n{fields}\n---\n{body}\n")
            run("git", "-C", str(self.rec), "add", "--", str(directory))
            run("git", "-C", str(self.rec), "commit", "-qm", "import " + name)

        comments = ("## Comments\nC1 (required): Private comment.\nC2 (optional): Another comment.\n"
                    "## Recommendation\nC3 (required): Example outside comments.")
        put("0002-review.md", "kind: review\nrecommendation: reject", comments)
        row = self.status_row("PR 1", "waiting for decision", "user", None)
        self.assertEqual(row["detail"], dict(request=1, review="0002", recommendation="reject",
                                             required=["C1"], author="none", disputed=[]))
        put("0003-review.md", "kind: review\nrecommendation: changes-requested", comments)
        put("0004-response.md", "kind: response\nreview: 0003", "Agree with all changes as reviewed.")
        row = self.status_row("PR 1", "waiting for decision", "user", None)
        self.assertEqual(row["detail"], dict(request=1, review="0003", recommendation="changes-requested",
                                             required=["C1"], author="unknown", disputed=[]))
        put("0004-response.md", "kind: response\nreview: 0003\nstance: C2", "Private objection.")
        row = self.status_row("PR 1", "waiting for decision", "user", None)
        self.assertEqual(row["detail"], dict(request=1, review="0003", recommendation="changes-requested",
                                             required=["C1"], author="disputes", disputed=["C2"]))
        for args in (("status",), ("status", "--json")):
            report = self.ptt(*args).stdout
            for private in ("Private comment.", "Another comment.", "Private objection.", "C3"):
                self.assertNotIn(private, report)

        self.ptt("pr-settle", "closed", "1", "-m", "close imported request")
        listing = run(str(self.rec / "bin/pr"), "list", "all").stdout
        self.assertRegex(listing, r"(?m)^000001\s+closed\s")
        conversation = run(str(self.rec / "bin/pr"), "show", "1").stdout
        self.assertIn("review_flow: response", conversation)
        self.assertIn("0004-response.md", conversation)
        self.assertIn("Private objection.", conversation)

    def test_request_progress_follows_worker_plan_and_kind(self):
        designer = self.designer()
        pins = self.request_pins()
        for kind in ("track", "design"):
            self.assertIn("only for worker", self.refused(
                "mktask", kind + "-plan", "--as", designer, "--kind", kind, "--requests", "1"))
        for value in ([], ["--requests", "0"], ["--requests", "-1"]):
            self.assertIn("at least 1", self.refused(
                "mktask", "worker-plan", "--as", designer, "--kind", "worker", *value))
        request_number = 0
        for kind in ("worker", "design", "track"):
            task = self.task(kind + "-plan", designer, kind=kind, requests=2)
            holder = self.ptt("take", task).stdout.strip()
            if kind != "worker":
                self.assertIn("only for worker", self.refused(
                    "amend", task, "--as", designer, "--requests", "2", "--text", "plan"))
            else:
                self.assertIn("at least 1", self.refused(
                    "amend", task, "--as", designer, "--requests", "0", "--text", "plan"))

            def check(merged, expected):
                state = json.loads(self.ptt("status", "--json").stdout)
                entry, = (t for t in state["tasks"] if t["id"] == task)
                self.assertEqual(entry["requests_planned"], 2 if kind == "worker" else None)
                self.assertEqual(entry["requests_merged"], merged)
                steps = [r["step"] for r in state["rows"] if r["actor"] == holder and
                         (r["step"].startswith("submit ") or r["step"] == "write the done report")]
                self.assertEqual(steps, [expected] if expected else [])

            merged = 0
            check(0, "submit request 1 of 2" if kind == "worker" else None)
            for outcome in ("closed", "merged", "merged"):
                request_number += 1
                request = self.rec / "pr/open" / f"{request_number:06d}-work"
                request.mkdir(parents=True)
                (request / "0001-request.md").write_text(
                    f"---\nkind: request\nsession: {holder}\ntask: {task}\n{pins}\n---\n")
                self.ptt("record", "-m", "submit", str(request))
                check(merged, None)
                self.ptt("pr-settle", outcome, str(request_number), "-m", outcome,
                         "--merge-commit", "ab123456")
                merged += outcome == "merged"
                expected = ("submit request 1 of 2", "submit request 2 of 2", "write the done report")
                check(merged, expected[merged] if kind == "worker" else None)

    def test_status_waits_for_done_after_the_last_merge(self):
        designer = self.designer()
        integrator = self.ptt("take", "integrator", session="I").stdout.strip()
        pins = self.request_pins()
        marks = self.rec / ".git/ptt-inbox"
        stamp = "2026-01-02T03:04:05Z"

        def request(number, task, worker):
            directory = self.rec / "pr/open" / f"{number:06d}-probe"
            directory.mkdir(parents=True)
            (directory / "0001-request.md").write_text(
                f"---\nkind: request\nsession: {worker}\ntask: {task}\n"
                f"date: 2020-01-01T00:00:00Z\n{pins}\n---\n")
            self.ptt("record", "-m", "request", str(directory))
            return directory

        def no_wait():
            rows = json.loads(self.ptt("status", "--json").stdout)["rows"]
            self.assertFalse([r for r in rows if r["step"] == "write the done report"])

        def markers():
            return {p.name: p.read_bytes() for p in marks.glob("*")}

        for start, tool, key, command in ((1, "codex", "CODEX_THREAD_ID", "$ptt-inbox"),
                                          (6, "claude", "CLAUDE_CODE_SESSION_ID", "/ptt-inbox")):
            with self.subTest(tool=tool), patch.dict(os.environ, GIT_COMMITTER_DATE=stamp):
                task = self.task(tool, designer, kind="worker", requests=2)
                env = dict(self.env(), **{key: tool + "-session"})
                cli = ("python3", str(self.rec / "bin/ptt"))
                worker = run(*cli, "take", task, env=env).stdout.strip()
                request(start, task, worker)
                self.ptt("pr-settle", "closed", str(start), "-m", "withdrawn")
                request(start + 1, "none", worker)
                self.ptt("pr-settle", "merged", str(start + 1), "--merge-commit", "abcd0001", "-m", "taskless")
                no_wait()

                # The smaller request number merges last. All commit times tie.
                last = start + 2
                directory = request(last, task, worker)
                request(last + 1, task, worker)
                if tool == "codex":
                    run(*cli, "inbox", env=env)  # this reader saw the open request
                self.ptt("pr-settle", "merged", str(last + 1), "--merge-commit", "abcd0002", "-m", "earlier merge")
                no_wait()
                commit = "abc1234"
                decision = directory / "0002-decision.md"
                decision.write_text(f"---\nkind: decision\nauthor: user\nrecorded_by: {integrator}\ndecision: merge\n"
                                    + (f"merge_commit: {commit}\n" if tool == "claude" else "")
                                    + "---\n")
                self.ptt("record", "-m", "decide", str(decision), session="I")
                subject = f"pr {last:06d}: merged as {commit}" if tool == "codex" else "move"
                self.ptt("pr-settle", "merged", str(last), "-m", subject)
                item = f"T{int(task[1:])} (PR {last} merged as {commit})"
                before = markers()
                row = self.status_row(item, "write the done report", worker, False)
                self.assertEqual(row["since"], stamp)  # The merge event carries its own time.
                self.assertEqual(row["carry_command"], dict(tool=tool, text=command))
                self.assertEqual(before, markers())
                run(*cli, "inbox", env=env)
                before = markers()
                row = self.status_row(item, "write the done report", worker, True)
                self.assertIsNone(row["carry_command"])
                self.assertIsNone(row["carry"])
                self.assertEqual(before, markers())
                run(*cli, "done", task, "--as", worker, env=env)
                no_wait()
                self.status_row(f"T{int(task[1:])} done report", f"{worker} reports done",
                                designer, False)
                self.ptt("reopen", task, "--as", designer, "--reason", "more work")
                no_wait()  # the recorded done still follows that merge
                request(last + 2, task, worker)
                run(*cli, "inbox", env=env)
                self.ptt("pr-settle", "merged", str(last + 2), "--merge-commit", "abcd0003", "-m", "imported merge")
                self.status_row(f"T{int(task[1:])} (PR {last + 2} merged as abcd0003)",
                                "write the done report", worker, False)
                self.ptt("free", task, "--as", designer, "--force", "--reason", "end the hold")
                no_wait()

    def test_status_tracks_the_review_and_each_actors_inbox(self):
        designer = self.designer()
        task = self.task("probe", designer)
        sid = "00000000-0000-7000-8000-000000000001"
        worker = self.ptt("take", task, session=sid).stdout.strip()
        integ = self.ptt("take", "integrator", session="I").stdout.strip()
        request = self.rec / "pr/open/000045-probe"
        request.mkdir(parents=True)
        item = "PR 45 (T1)"
        def message(name, fields, writer):
            path = request / name
            path.write_text(f"---\nkind: {name[5:-3]}\n{fields}\n---\n")
            self.ptt("record", "-m", name, str(path), session=writer)
        message("0001-request.md", f"author: requester\nsession: {worker}\ntask: {task}\n{self.request_pins()}", sid)
        row = self.status_row(item, "waiting for review", integ, False)
        self.assertEqual(row["carry_command"], {"tool": "unknown", "text": None})
        self.assertIn("(unknown tool)", row["carry"])
        message("0002-review.md", f"author: reviewer\nsession: {integ}\nrecommendation: changes-requested", "I")
        self.status_row(item, "waiting for decision", "user", None)
        self.assertNotIn("new review", self.ptt("inbox", session=sid).stdout)
        message("0003-decision.md", f"author: user\nrecorded_by: {integ}\ndecision: changes-requested", "I")
        step = "changes decided (the author)"
        row = self.status_row(item, step, worker, False)
        name = self.ptt("whoami", worker).stdout.split("session name: ")[1].splitlines()[0]
        self.assertEqual(row["carry"], f"in session {name} (Codex) type $ptt-inbox")
        self.assertEqual(row["carry_command"], {"tool": "codex", "text": "$ptt-inbox"})
        self.assertNotIn(item, self.ptt("whoami", worker).stdout)
        self.assertNotIn(integ, self.ptt("whoami", worker).stdout)
        self.assertIn("use `ptt status`", self.ptt("whoami", "all").stdout)
        self.assertIn(item, self.ptt("inbox", session=sid).stdout)
        seen = self.status_row(item, step, worker, True)
        self.assertIsNone(seen["carry"])
        self.assertIsNone(seen["carry_command"])
        request_state, = json.loads(self.ptt("status", "--json").stdout)["requests"]
        self.assertEqual(request_state["step"], step)
        message("0004-reply.md", f"author: requester\nsession: {worker}", sid)
        self.status_row(item, "waiting for review", integ, False)
        for n, decision in enumerate(("merge", "reject", "withdraw"), 5):
            message(f"{n:04d}-decision.md", f"author: user\nrecorded_by: {integ}\ndecision: {decision}", "I")
            self.status_row(item, f"decided {decision}, not applied", integ, True)

    def test_status_uses_recorded_note_time_during_pending_edits(self):
        note = self.rec / "handoff/notes/old.md"
        note.parent.mkdir(parents=True)
        note.write_text("---\nto: designer\n---\nOlder note.\n")
        stamp = "2020-01-02T03:04:05Z"
        stamped = note.with_name("stamped.md")
        stamped.write_text(f"---\nto: designer\nupdated: {stamp}\n---\n")
        run("git", "-C", str(self.rec), "add", str(note.parent))
        run("git", "-C", str(self.rec), "commit", "-qm", "notes")
        run("git", "-C", str(self.rec), "commit", "-q", "--allow-empty", "-m", "empty")
        note.write_text("---\nto: designer\nupdated: 2030-02-03T04:05:06Z\n---\nChanged.\n")
        stamped.write_text("---\nto: designer\n---\nStamp removed.\n")
        rows = json.loads(self.ptt("status", "--json").stdout)["rows"]
        self.assertEqual({r["item"]: r["since"] for r in rows if r["step"] == "read the note"},
                         {"note old.md": None, "note stamped.md": stamp})

    def test_request_wait_uses_the_recorded_message_stamp(self):
        directory = self.rec / "pr/open/000001-probe"
        directory.mkdir(parents=True)
        path = directory / "0001-request.md"
        stamp = "2020-01-02T03:04:05Z"

        def message(date):
            path.write_text(f"---\nkind: request\ndate: {date}\n---\n")

        def check(expected):
            state = json.loads(self.ptt("status", "--json").stdout)
            row, = (r for r in state["rows"] if r["item"] == "PR 1")
            self.assertEqual(row["since"], expected)
            self.assertEqual(state["requests"][0]["since"], expected)

        message(stamp)
        check(None)
        run("git", "-C", self.rec, "add", str(path))
        run("git", "-C", self.rec, "commit", "-qm", "stamped request")
        message("2030-02-30T04:05:06Z")
        run("git", "-C", self.rec, "add", str(path))
        check(stamp)
        run("git", "-C", self.rec, "commit", "-qm", "invalid date")
        check(None)

    def test_status_time_on_project_sized_records(self):
        stamp = "2026-01-02T03:04:05Z"

        def event(d, number, kind, fields):
            (d / f"{number:04}-{kind}.md").write_text(
                f"---\nevent: {kind}\ndate: {stamp}\n{fields}---\n")

        holders = []
        for n in range(40):
            d = self.rec / "tasks/open" / (f"T{n:04}-probe" if n else "T0000-design")
            d.mkdir(exist_ok=True)
            (d / "charter.md").write_text("---\nkind: " + ("worker" if n else "design") + "\n---\n")
            event(d, 1, "release", "")
            for seq in range(2, 7):
                event(d, seq, "amend", "by: designer-g1\n")
            if n < 16:
                holder = f"worker-T{n:04}" if n else "designer-g1"
                event(d, 7, "take", f"by: {holder}\nsession_id: S{n}\n")
                holders.append(holder)
        for n in range(60):
            d = self.rec / "pr/open" / f"{n + 1:06}-request"
            d.mkdir(parents=True)
            (d / "0001-request.md").write_text(
                f"---\nkind: request\nauthor: requester\nsession: {holders[n % 16]}\n---\n")
        run("git", "-C", str(self.rec), "add", "tasks", "pr")
        run("git", "-C", str(self.rec), "commit", "-qm", "tasks and requests")
        before_notes = run("git", "-C", str(self.rec), "rev-parse", "HEAD").stdout
        notes = self.rec / "handoff/notes"
        notes.mkdir(parents=True)
        for n in range(20):
            (notes / f"note-{n}.md").write_text(
                f"---\nto: T{n % 16:04}\nfrom: user\nupdated: {stamp}\n---\n")
        run("git", "-C", str(self.rec), "add", ".")
        run("git", "-C", str(self.rec), "commit", "-qm", "synthetic records")
        mark = run("git", "-C", str(self.rec), "rev-parse", "HEAD").stdout
        marks = self.rec / ".git/ptt-inbox"
        marks.mkdir()
        for n, name in enumerate(holders):
            (marks / name).write_text(before_notes if n % 2 else mark)
        main = load_tool(self.rec / "bin", "ptt")["main"]
        output = StringIO()
        with patch("sys.argv", ["ptt", "status", "--json"]), patch.dict(os.environ, self.env(), clear=True):
            with patch.object(Path, "open", autospec=True, side_effect=Path.open) as reads, \
                    patch("subprocess.Popen", wraps=subprocess.Popen) as processes, redirect_stdout(output):
                main()

        report = json.loads(output.getvalue())
        self.assertEqual((len(report["tasks"]), len(report["requests"]), len(report["holders"])),
                         (40, 60, 16))
        self.assertEqual(sum(h["unseen"] for h in report["holders"]), 10)
        self.assertEqual(sum(r["item"].startswith("note ") for r in report["rows"]), 20)
        git_starts = sum(call.args[0][0] == "git" for call in processes.call_args_list)
        record_reads = sum(self.rec in call.args[0].parents for call in reads.call_args_list)
        # Counts for a cold status command on the fixed records above.
        self.assertLessEqual(git_starts, 8)
        self.assertLessEqual(record_reads, 392)

    def test_status_times_each_wait_from_its_record(self):
        def status(as_json):
            cmd = load_tool(self.rec / "bin", "ptt")["cmd_status"]
            output = StringIO()
            with patch("time.time", return_value=1578132000), redirect_stdout(output):
                cmd(SimpleNamespace(json=as_json))  # 2020-01-04 10:00 UTC
            return output.getvalue()

        def since(item):
            return next(r["since"] for r in json.loads(status(True))["rows"] if r["item"] == item)

        def at(stamp):
            return patch.dict(os.environ, GIT_COMMITTER_DATE=stamp)

        self.assertIsNone(since("T0"))
        self.assertIn("T0: ready to take (design) (no read receipt)\n", status(False))
        with at("2020-01-01T09:00:00Z"):
            designer = self.designer()
            task = self.task("probe", designer)
        with at("2020-01-04T08:00:00Z"):
            note = self.rec / "handoff/notes/probe.md"
            note.parent.mkdir(parents=True)
            note.write_text("---\nto: designer\n---\n")
            self.ptt("record", "-m", "note", str(note))
        self.assertEqual(since("T1"), "2020-01-01T09:00:00Z")
        self.assertEqual(since("note probe.md"), "2020-01-04T08:00:00Z")
        text = status(False)
        self.assertIn("T1: ready to take (probe) (no read receipt) for 3d\n", text)
        self.assertIn("note probe.md: read the note (unseen) for 2h\n", text)

        with at("2019-12-01T00:00:00Z"):
            worker = self.ptt("take", task).stdout.strip()
        self.assertIsNone(since("T1 holder inactive"))
        with at("2020-01-04T09:05:00Z"):
            self.ptt("amend", task, "--as", designer, "--text", "more")
        with at("2020-01-04T09:25:00Z"):
            self.ptt("done", task, "--as", worker)
        self.assertEqual(since("T1 amendment 3"), "2020-01-04T09:05:00Z")
        self.assertEqual(since("T1 done report"), "2020-01-04T09:25:00Z")
        self.ptt("reopen", task, "--as", designer, "--reason", "missing result")
        with at("2020-01-04T09:40:00Z"):
            self.ptt("leave", worker)
        self.assertEqual(since("T1 leave request"), "2020-01-04T09:40:00Z")
        with at("2020-01-04T09:59:00Z"):
            self.ptt("approve-leave", task, "--as", designer)
        self.assertEqual(since("T1"), "2020-01-04T09:59:00Z")
        self.assertIn("T1: ready to take (probe) (no read receipt) for 1m\n", status(False))
        request = self.rec / "pr/open/000001-probe"
        request.mkdir(parents=True)
        (request / "0001-request.md").write_text("---\nkind: request\n---\n")
        self.assertIsNone(since("PR 1"))
        self.assertIsNone(json.loads(status(True))["requests"][0]["since"])

    def test_status_launch_arguments_work_with_a_configured_executable(self):
        (self.rec / "project-code").write_text("prtr\n")
        d = self.designer()
        parent = self.task("parent", d, kind="design")
        sid = "00000000-0000-4000-8000-000000000001"
        sub = self.ptt("take", parent, session=sid).stdout.strip()
        child = self.task("child", sub)
        self.ptt("amend", parent, "--as", d, "--text", "more")
        state = json.loads(self.ptt("status", "--json").stdout)
        self.assertEqual(state["format"], 2)
        self.assertEqual({h["name"]: h["tool"] for h in state["holders"]},
                         {d: "unknown", sub: "claude"})
        row, = (r for r in state["rows"] if r["actor"] == sub)
        self.assertEqual(row["carry_command"], {"tool": "claude", "text": "/ptt-inbox"})
        self.assertIn("(Claude Code) type /ptt-inbox", row["carry"])
        wrapper = self.codex.with_name("configured agent")
        shutil.copy(self.codex, wrapper)
        offers = {offer["take"]: offer for offer in state["takeable"]}
        self.assertEqual(set(offers), {"1.1", "integrator"})
        for what, name in (("1.1", "prtr-trck-t1.1"), ("integrator", "prtr-intg-1")):
            offer = offers[what]
            commands = {entry["tool"]: entry["args"] for entry in offer["launch"]}
            self.assertEqual(commands, {"claude": ["-n", name, f"/ptt-take {what}"],
                                        "codex": [f"$ptt-take {what}"],
                                        "agy": ["-i", f"/ptt-take {what}"]})
            for args in commands.values():
                run(str(wrapper), *args, cwd=self.root)
                self.assertEqual(self.queue_calls()[-1], args)
            self.assertEqual(offer["start"], {"Claude Code": f'claude -n {name} "/ptt-take {what}"',
                                              "Codex": f"codex '$ptt-take {what}'",
                                              "Antigravity": f'agy -i "/ptt-take {what}"'})
        for tool in ("codex", "claude", "agy"):
            self.ptt("amend", child, "--as", sub, "--text", "tool restriction", "--tool", tool)
            state = json.loads(self.ptt("status", "--json").stdout)
            offer, = (o for o in state["takeable"] if o["take"] == "1.1")
            self.assertEqual([entry["tool"] for entry in offer["launch"]], [tool])

    def test_status_resume_arguments_continue_each_holder(self):
        (self.rec / "project-code").write_text("prtr\n")
        designer = self.designer()
        integrator = self.ptt("take", "integrator").stdout.strip()
        both = ("claude", "codex", "agy")
        expected = {designer: ("prtr-dsgn-g1", both), integrator: ("prtr-intg-1", both)}
        for index, tool in enumerate(("any", "claude", "codex", "agy"), 1):
            task = self.task(f"task-{index}", designer, kind="worker")
            holder = self.ptt("take", task, session=f"old-{index}").stdout.strip()
            if tool != "any":
                self.ptt("amend", task, "--as", designer, "--text", "change permitted tool",
                         "--tool", tool)
            expected[holder] = (f"prtr-wrkr-t{index}", both if tool == "any" else (tool,))

        state = json.loads(self.ptt("status", "--json").stdout)
        offers = {h["name"]: h["resume"] for h in state["holders"]}
        self.assertEqual(offers.keys(), expected.keys())
        for holder, (name, tools) in expected.items():
            self.assertEqual([entry["tool"] for entry in offers[holder]], list(tools))
            for entry in offers[holder]:
                tool = entry["tool"]
                with self.subTest(holder=holder, tool=tool):
                    run(str(self.codex), *entry["args"], cwd=self.root)
                    received = self.queue_calls()[-1]
                    command = f"ptt-resume {holder}"
                    args = {"claude": ["-n", name, f"/{command}"], "codex": [f"${command}"],
                            "agy": ["-i", f"/{command}"]}[tool]
                    self.assertEqual(received, args)
                    session = f"fresh-{tool}-{holder}"
                    _, target = received[-1].split()
                    self.ptt("resume", target, session=session)
                    self.assertIn("session: this one", self.ptt("whoami", holder, session=session).stdout)

    def test_status_supervision_notes_and_take_offers(self):
        d = self.ptt("take", "designer", session="D").stdout.strip()
        n = self.task("one", d)
        self.task("dependent", d, depends=n)
        self.status_row("T1", "ready to take (one)", "user", None)
        data = json.loads(self.ptt("status", "--json").stdout)
        self.assertEqual(data["tasks"][2]["blocked_by"], [n])
        offer, role = data["takeable"]
        self.assertEqual(offer["start"]["Codex"], "codex '$ptt-take 1'")
        self.assertIn("/ptt-take 1", offer["start"]["Claude Code"])
        self.assertEqual(role["take"], "integrator")
        old = dict(os.environ, GIT_COMMITTER_DATE="2020-01-01T00:00:00", GIT_AUTHOR_DATE="2020-01-01T00:00:00")
        w = self.ptt("take", n, session="W", env=old).stdout.strip()
        status = json.loads(self.ptt("status", "--json").stdout)
        stale, = (r for r in status["rows"] if r["item"] == "T1 holder inactive")
        self.status_row(stale["item"], stale["step"], d, None)
        self.assertIn(f"no record from {w}", stale["step"])
        self.ptt("amend", n, "--as", d, "--text", "more", session="D")
        self.status_row("T1 amendment 3", "awaiting adoption", w, False)
        self.ptt("adopt", n, "3", "--as", w, session="W")
        note = self.rec / "handoff/notes/one.md"
        note.parent.mkdir(parents=True)
        note.write_text(f"---\nto: {n}\n---\n\nFinding\n")
        self.ptt("record", "-m", "note", str(note), session="D")
        self.status_row("note one.md", "read the note", w, False)
        self.ptt("done", n, "--as", w, session="W")
        self.status_row("T1 done report", f"{w} reports done", d, False)
        inbox = self.ptt("inbox", session="W").stdout
        self.assertIn(f"your done report waits on {d}", inbox)
        self.assertNotIn("waits on you: T1 done report", inbox)
        self.ptt("reopen", n, "--as", d, "--reason", "missing criterion", session="D")
        self.ptt("leave", w, session="W")
        self.status_row("T1 leave request", f"{w} asks to leave", d, False)
        self.ptt("approve-leave", n, "--as", d, session="D")
        self.ptt("leave", d, session="D")
        ended = json.loads(self.ptt("status", "--json").stdout)["ended"]
        self.assertEqual({(e["holder"], e["end"]) for e in ended}, {(d, "left"), (w, "left")})
        self.assertTrue(all(e["session_name"] for e in ended))

    def test_only_the_direct_supervisor_has_the_subtask_action_in_its_inbox(self):
        root = self.designer()
        parent = self.task("parent", root, kind="design")
        sub = self.ptt("take", parent, session="S").stdout.strip()
        child = self.task("child", sub)
        old = dict(os.environ, GIT_COMMITTER_DATE="2020-01-01T00:00:00",
                   GIT_AUTHOR_DATE="2020-01-01T00:00:00")
        worker = self.ptt("take", child, session="W", env=old).stdout.strip()

        def check_inboxes(action):
            self.assertIn(action, self.ptt("inbox", sub).stdout)
            self.assertNotIn(action, self.ptt("inbox", root).stdout)

        check_inboxes(f"waits on you: T1.1 holder inactive: no record from {worker}")
        self.ptt("done", child, "--as", worker, session="W")
        check_inboxes(f"waits on you: T1.1 done report: {worker} reports done")
        self.ptt("reopen", child, "--as", sub, "--reason", "missing criterion", session="S")
        self.ptt("leave", worker, session="W")
        check_inboxes(f"waits on you: T1.1 leave request: {worker} asks to leave")

    def test_status_user_supervision_and_recent_ends(self):
        from datetime import date, timedelta
        designer = self.designer()
        role = self.ptt("take", "integrator").stdout.strip()
        root = self.rec / "tasks/open/T0000-design"
        candidates = ((root, designer, "T0"), (self.rec / "roles/integrator", role, "integrator"))
        for directory, name, label in candidates:
            for n, kind, item in ((2, "leave-request", "leave request"), (3, "done", "done report")):
                path = directory / f"{n:04d}-{kind}.md"
                path.write_text(f"---\nby: {name}\nevent: {kind}\ndate: {date.today()}\n---\n")
                stamp = f"2020-02-0{n}T12:00:00Z"
                self.ptt("record", "-m", kind, str(path), env=dict(os.environ, GIT_COMMITTER_DATE=stamp))
                step = f"{name} " + ("asks to leave" if n == 2 else "reports done")
                row = self.status_row(f"{label} {item}", step if label == "T0" else
                                      "awaiting supervisor decision", "user", None)
                self.assertIsNone(row["since"])  # Legacy date-only event.
        n = self.task("ended", designer)
        worker = self.ptt("take", n, session="W").stdout.strip()
        self.ptt("free", n, "--as", designer, "--reason", "gone", "--force")
        self.ptt("cancel", n, "--as", designer, "--reason", "superseded")
        data = json.loads(self.ptt("status", "--json").stdout)
        self.assertNotIn(n, [t["id"] for t in data["tasks"]])
        ends = [e for e in data["ended"] if e["holder"] == worker]
        self.assertEqual([e["end"] for e in ends], ["freed", "cancelled"])
        self.assertEqual(ends[0]["session_name"], ends[1]["session_name"])
        n = self.task("older", designer)
        older = self.ptt("take", n, session="older").stdout.strip()
        self.ptt("free", n, "--as", designer, "--reason", "gone", "--force")
        old = date.today() - timedelta(days=7)
        self.ptt("cancel", n, "--as", designer, "--reason", "superseded",
                 env=dict(os.environ, GIT_COMMITTER_DATE=f"{old}T12:00:00"))
        data = json.loads(self.ptt("status", "--json").stdout)
        self.assertEqual([e["end"] for e in data["ended"] if e["holder"] == older], ["freed"])
        self.assertEqual([e["end"] for e in data["ended"] if e["holder"] == worker],
                         ["freed", "cancelled"])

    def test_status_ended_entries_say_whether_the_end_was_seen(self):
        d = self.designer()
        marks = self.rec / ".git" / "ptt-inbox"

        def status_of(holder):
            before = {p.name: p.read_bytes() for p in marks.glob("*")} if marks.is_dir() else {}
            ended = json.loads(self.ptt("status", "--json").stdout)["ended"]
            after = {p.name: p.read_bytes() for p in marks.glob("*")} if marks.is_dir() else {}
            self.assertEqual(before, after)             # status never moves a marker
            entry, = [e for e in ended if e["holder"] == holder]
            return entry["seen"], entry["carry_command"]

        for tool, key, text in (("claude", "CLAUDE_CODE_SESSION_ID", "/ptt-inbox"),
                                ("codex", "CODEX_THREAD_ID", "$ptt-inbox"),
                                ("agy", "ANTIGRAVITY_CONVERSATION_ID", "/ptt-inbox")):
            with self.subTest(tool=tool):
                n = self.task(tool, d)
                env = dict(self.env(), **{key: f"{tool}-session"})
                ptt = ("python3", str(self.rec / "bin/ptt"))
                w = run(*ptt, "take", n, env=env).stdout.strip()
                run(*ptt, "done", n, "--as", w, env=env)
                self.ptt("close", n, "--as", d)
                self.assertEqual(status_of(w), (False, dict(tool=tool, text=text)))
                self.ptt("inbox", w)                    # another session: not the holder's
                self.assertEqual(status_of(w), (False, dict(tool=tool, text=text)))
                self.assertIn(f"was closed by {d}", run(*ptt, "inbox", "--quiet", env=env).stdout)
                self.assertEqual(status_of(w), (True, None))
                self.assertEqual(run(*ptt, "inbox", "--quiet", env=env).stdout, "")
                self.assertTrue((marks / w).is_file())
        n = self.task("sessionless", d)
        w = self.ptt("take", n).stdout.strip()
        self.ptt("free", n, "--as", d, "--force", "--reason", "gone")
        self.assertEqual(status_of(w), (False, None))
        i = self.ptt("take", "integrator", session="I").stdout.strip()
        self.ptt("leave", i, session="I")               # its own leave: nothing to carry
        self.assertEqual(status_of(i), (True, None))
        n = self.task("freed-then-cancelled", d)
        w = self.ptt("take", n, session="W").stdout.strip()
        self.ptt("free", n, "--as", d, "--force", "--reason", "gone")
        self.ptt("inbox", "--quiet", session="W")
        self.ptt("cancel", n, "--as", d, "--reason", "unneeded")
        ends = {e["end"]: (e["seen"], e["carry_command"])
                for e in json.loads(self.ptt("status", "--json").stdout)["ended"] if e["holder"] == w}
        unseen = (False, dict(tool="unknown", text=None))
        self.assertEqual(ends, {"freed": (True, None), "cancelled": unseen})
        self.ptt("inbox", "--quiet", session="W")
        ends = [e["seen"] for e in json.loads(self.ptt("status", "--json").stdout)["ended"]
                if e["holder"] == w]
        self.assertEqual(ends, [True, True])
        trace = self.root / "trace"
        self.ptt("status", "--json", env=dict(os.environ, GIT_TRACE=str(trace)))
        calls = trace.read_text().replace("'", "")
        self.assertEqual(calls.count("cat-file --batch-check=%(objecttype)"), 1)
        self.assertNotIn("merge-base --is-ancestor", calls)   # no history walk per end
        self.assertNotRegex(calls, r"log -1 --format=%H -- \S+-(leave|close|cancel)\.md")

    def test_inbox_shows_what_is_new_once(self):
        d = self.ptt("take", "designer", session="D").stdout.strip()
        n = self.task("probe", d)
        w = self.ptt("take", n, session="W").stdout.strip()
        i = self.ptt("take", "integrator", session="I").stdout.strip()
        for who in (d, w, i):
            self.ptt("inbox", who)                      # first look: sets the marker
        status = next((self.rec / "tasks" / "open").glob("T0001-*")) / "status.md"
        status.write_text("finding for the designer\n")
        self.ptt("record", "-m", "T0001 status", str(status), session="W")
        note = self.rec / "handoff" / "notes" / "t0001-x.md"
        note.parent.mkdir(parents=True)
        note.write_text("---\nto: designer\n---\n\nx\n")
        self.ptt("record", "-m", "note", str(note), session="W")
        req = self.rec / "pr" / "open" / "000001-x"
        req.mkdir(parents=True)
        (req / "0001-request.md").write_text(f"---\nkind: request\nsession: {w}\n{self.request_pins()}\n---\n")
        self.ptt("record", "-m", "pr 000001: submit", str(req), session="W")
        out = self.ptt("inbox", session="D").stdout     # the holder bound to the session
        self.assertIn("read T0001 status.md: updated by its holder", out)
        self.assertIn("read handoff/notes/t0001-x.md", out)
        self.assertNotIn("request 000001", out)
        self.assertIn("nothing new", self.ptt("inbox", d).stdout)
        self.assertIn("request 000001: new request 0001, waiting for review",
                      self.ptt("inbox", i).stdout)
        (req / "0002-review.md").write_text(f"---\nkind: review\nsession: {i}\n---\n")
        self.ptt("record", "-m", "pr 000001: review", str(req), session="I")
        self.assertNotIn("0002", self.ptt("inbox", i).stdout)
        self.assertEqual(self.ptt("inbox", "--quiet", session="W").stdout, "")
        (req / "0003-decision.md").write_text(
            f"---\nkind: decision\nauthor: user\nrecorded_by: {i}\ndecision: changes-requested\n---\n")
        self.ptt("record", "-m", "decision", str(req), session="I")
        quiet = self.ptt("inbox", "--quiet", session="W").stdout
        self.assertIn(f"ptt inbox for {w}", quiet)
        self.assertIn("request 000001: new decision 0003", quiet)
        self.assertEqual(self.ptt("inbox", "--quiet", session="W").stdout, "")
        self.ptt("pr-settle", "merged", "1", "-m", "pr 000001: merged as abcd", session="I")
        self.assertIn("request 000001: now merged", self.ptt("inbox", w).stdout)

    def test_inbox_tells_the_last_session_its_hold_ended(self):
        d = self.ptt("take", "designer", session="D").stdout.strip()
        a, b, c = (self.task(x, d) for x in ("a", "b", "c"))
        wa = self.ptt("take", a, session="A").stdout.strip()
        self.ptt("done", a, "--as", wa, session="A")
        self.ptt("close", a, "--as", d, session="D")
        quiet = self.ptt("inbox", "--quiet", session="A").stdout
        self.assertIn(f"T0001 was closed by {d} (records ", quiet)
        self.assertIn(f"{wa} holds nothing now; record nothing more as {wa}", quiet)
        self.assertEqual(self.ptt("inbox", "--quiet", session="A").stdout, "")
        self.assertIn(f"T0001 was closed by {d}; {wa} holds nothing now",
                      self.ptt("inbox", session="A").stdout)
        wb = self.ptt("take", b, session="B").stdout.strip()
        self.ptt("leave", wb, session="B")
        self.ptt("approve-leave", b, "--as", d, session="D")
        self.assertIn(f"{d} approved {wb}'s leaving T0002",
                      self.ptt("inbox", "--quiet", session="B").stdout)
        wc = self.ptt("take", c, session="C").stdout.strip()
        self.ptt("free", c, "--as", d, "--force", "--reason", "gone", session="D")
        self.assertIn(f"{wc} was freed from T0003 by {d}", self.ptt("inbox", wc).stdout)
        i = self.ptt("take", "integrator", session="I").stdout.strip()
        self.ptt("leave", i, session="I")               # its own leave: nothing to tell
        self.assertEqual(self.ptt("inbox", "--quiet", session="I").stdout, "")
        self.assertIn("this session holds nothing", self.ptt("inbox", session="X").stdout)

    def test_status_reports_live_handovers_without_touching_markers(self):
        integrator = self.ptt("take", "integrator", session="I").stdout.strip()
        designer = self.ptt("take", "designer", session="D").stdout.strip()
        directory = self.rec / ".git/ptt-handover"

        def snapshot():
            return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in directory.iterdir()}

        def status():
            before = snapshot()
            state = json.loads(self.ptt("status", "--json").stdout)
            self.assertEqual(snapshot(), before)
            return {h["name"]: h["handover"] for h in state["holders"]}

        name = next(h["session_name"] for h in json.loads(self.ptt("status", "--json").stdout)["holders"]
                    if h["name"] == designer)
        output = self.ptt("handover", designer, session="D").stdout
        rename = f"/rename {name}-handed"
        self.assertIn(f"type: {rename}\n", output)
        marker = directory / designer
        marker.write_text(re.sub(r"time=.+", "time=1577934245.125", marker.read_text()))
        expected = dict(at="2020-01-02T03:04:05.125000Z", session_id="D", rename=rename)
        self.assertEqual(status(), {designer: expected, integrator: None})
        self.ptt("handover", integrator, session="I")
        before = snapshot()
        text = self.ptt("status").stdout
        self.assertEqual(snapshot(), before)
        self.assertIn(f"({designer}, handover {expected['at']})", text)
        self.assertIn(f"integrator: {integrator} (handover ", text)

        path = self.rec / "handoff/integrator.md"
        path.parent.mkdir(exist_ok=True)
        path.write_text("Updated.\n")
        self.ptt("record", "-m", "status", str(path), session="I")
        self.assertEqual(status(), {designer: expected, integrator: None})
        original = marker.read_text()
        for bad in (original.replace("session=D", "session=elsewhere"),
                    re.sub(r"commit=.+", "commit=malformed", original),
                    original.replace("time=1577934245.125", "time=nan")):
            marker.write_text(bad)
            self.assertIsNone(status()[designer])

        # A well-formed marker is authoritative after the writer migration.
        marker.write_text(re.sub(r"commit=.+", "commit=" + "a" * 40, original))
        self.assertEqual(status()[designer], expected)
        marker.write_text(original)
        self.ptt("leave", designer, session="D")
        successor = self.ptt("take", "designer", session="E").stdout.strip()
        self.assertEqual(status(), {successor: None, integrator: None})
        self.assertFalse(marker.exists())

    def test_inbox_quiet_never_fails(self):
        self.assertEqual(self.ptt("inbox", "--quiet").stdout, "")
        shutil.rmtree(self.rec / ".git")
        r = self.ptt("inbox", "--quiet", session="X", check=False)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def test_who_shows_unseen_items_since_the_inbox_mark(self):
        d = self.ptt("take", "designer", session="D").stdout.strip()
        n = self.task("probe", d)
        w = self.ptt("take", n, session="W").stdout.strip()
        # never looked: counted from its take (the worker's status.md is new to d)
        who = self.ptt("who").stdout
        self.assertRegex(who, rf"designer    {d}  session \S+  unseen 1, oldest (just now|\d+ min ago)\n")
        self.assertIn(f"{w}  (track, probe)  session", who)
        self.assertRegex(who, rf"{w} .*  unseen none\n")
        # looking moves the mark; a later item is unseen again
        self.ptt("inbox", d, session="D")
        self.assertRegex(self.ptt("who").stdout, rf"designer    {d} .*  unseen none\n")
        self.ptt("amend", n, "--as", d, "--text", "more", session="D")
        self.ptt("amend", n, "--as", d, "--text", "and more", session="D")
        self.assertRegex(self.ptt("who").stdout, rf"{w} .*  unseen 2, oldest ")
        # a prompt hook's quiet inbox counts as seen
        self.ptt("inbox", w, "--quiet", session="W")
        self.assertRegex(self.ptt("who").stdout, rf"{w} .*  unseen none\n")

    def test_only_the_bound_session_moves_the_inbox_mark(self):
        d = self.ptt("take", "designer", session="D").stdout.strip()
        n = self.task("probe", d)
        w = self.ptt("take", n, session="W").stdout.strip()
        self.ptt("amend", n, "--as", d, "--text", "more", session="D")
        self.ptt("inbox", session="D")
        # another session (a cleared one, or a supervisor) sees the items; they stay new
        for args in ((), ("--quiet",)):
            out = self.ptt("inbox", w, *args, session="X").stdout
            self.assertIn("amend event", out)
            self.assertEqual("--quiet" not in args,
                             f"these items stay new for {w}'s own session" in out)
            self.assertRegex(self.ptt("who").stdout, rf"{w} .*  unseen 1, oldest ")
        self.assertNotIn("stay new", self.ptt("inbox", d, session="X").stdout)  # nothing new
        # the bound session moves the mark
        out = self.ptt("inbox", w, session="W").stdout
        self.assertIn("amend event", out)
        self.assertNotIn("stay new", out)
        self.assertRegex(self.ptt("who").stdout, rf"{w} .*  unseen none\n")
        self.assertIn(f"{w}: nothing new", self.ptt("inbox", session="W").stdout)
        # a session without an ID moves it
        self.ptt("amend", n, "--as", d, "--text", "and more", session="D")
        self.assertIn("amend event", self.ptt("inbox", w).stdout)
        self.assertRegex(self.ptt("who").stdout, rf"{w} .*  unseen none\n")
        self.assertIn(f"{w}: nothing new", self.ptt("inbox", w, session="W").stdout)


class Seed(PttCase):
    """Seeding and recovering live state from earlier records."""

    def test_pending_cleanup_tracks_move_partial_completion_and_upgrade(self):
        pins = self.request_pins()
        directory = self.rec / "pr/open/000001-probe"
        directory.mkdir(parents=True)
        (directory / "0001-request.md").write_text(f"---\n{pins}\n---\n")
        self.ptt("record", "-m", "submit", str(directory))
        self.ptt("pr-settle", "closed", "1", "-m", "withdrawn")
        pending = self.rec / ".git/ptt-pending-cleanup/000001"
        self.assertEqual(pending.read_text(), "closed/000001-probe\n")
        def listing():
            return run(str(self.rec / "bin/pr"), "list").stdout

        hint = "cleanup pending for 1 decided request"
        self.assertIn(hint, listing())
        pending.unlink()
        self.ptt("seed-live")
        self.assertEqual(pending.read_text(), "closed/000001-probe\n")
        self.assertIn(hint, listing())
        directory = self.rec / "pr/closed/000001-probe"
        for name, complete in (("0002-cleanup.md", "no"), ("0003-cleanup.md", "yes")):
            path = directory / name
            path.write_text(f"---\nkind: cleanup\ncomplete: {complete}\n---\n")
            self.ptt("record", "-m", "cleanup", str(path))
            self.assertEqual(pending.exists(), complete == "no")
            self.assertEqual(hint in listing(), complete == "no")
        self.ptt("seed-live")
        self.assertFalse(pending.exists())

    def test_upgrade_counts_all_legacy_merges_without_changing_the_last_wait(self):
        designer = self.designer()
        task = self.task("legacy", designer, kind="worker")
        directory = self.rec / "tasks/open" / f"{task}-legacy"
        charter = directory / "charter.md"
        charter.write_text(charter.read_text().replace("requests: 1\n", ""))
        holder = self.ptt("take", task).stdout.strip()
        pins = self.request_pins()
        for n in (1, 2):
            request = self.rec / "pr/merged" / f"{n:06d}-old"
            request.mkdir(parents=True)
            (request / "0001-request.md").write_text(f"---\n{pins}\ntask: {task}\n---\n")
            run("git", "-C", self.rec, "add", str(request), str(charter))
            run("git", "-C", self.rec, "commit", "-qm", f"pr {n:06d}: merged as a1b2c3d")
        (self.rec / ".git/ptt-seeded-task-merges-v2").write_text("1\n")
        self.ptt("seed-live")
        state = json.loads(self.ptt("status", "--json").stdout)
        row, = (r for r in state["rows"] if r["item"] == "T1 (PR 2 merged as a1b2c3d)")
        self.assertEqual((row["actor"], row["step"], row["since"]),
                         (holder, "submit the next request or write the done report", None))
        legacy, = (t for t in state["tasks"] if t["id"] == task)
        self.assertEqual((legacy["requests_planned"], legacy["requests_merged"]), (None, 2))
        head = run("git", "-C", self.rec, "rev-parse", "HEAD").stdout
        (self.rec / ".git/ptt-seeded-task-merges-v3").unlink()
        self.ptt("seed-live")
        self.assertEqual(run("git", "-C", self.rec, "rev-parse", "HEAD").stdout, head)
        self.ptt("amend", task, "--as", designer, "--requests", "3", "--text", "one more")
        steps = [r["step"] for r in json.loads(self.ptt("status", "--json").stdout)["rows"]]
        self.assertIn("submit request 3 of 3", steps)

    def test_upgrade_seeds_the_done_report_wait_before_a_task_is_taken(self):
        designer = self.designer()
        number = self.task("unheld", designer, kind="worker")
        task = self.rec / "tasks/open" / f"{number}-unheld"
        request = self.rec / "pr/merged/000001-probe"
        request.mkdir(parents=True)
        (request / "0001-request.md").write_text(
            f"---\n{self.request_pins()}\ntask: {number}\n---\n")
        run("git", "-C", self.rec, "add", str(request))
        run("git", "-C", self.rec, "commit", "-qm", "pr 000001: merged as a1b2c3d")
        (self.rec / ".git/ptt-seeded-task-merges").write_text("1\n")
        self.ptt("seed-live")
        event, = task.glob("*-merge.md")
        self.assertIn("seeded: yes", event.read_text())
        self.ptt("seed-live")
        self.assertEqual(list(task.glob("*-merge.md")), [event])
        holder = self.ptt("take", number).stdout.strip()
        rows = json.loads(self.ptt("status", "--json").stdout)["rows"]
        wait, = [row for row in rows if row["step"] == "write the done report"]
        self.assertEqual((wait["item"], wait["actor"], wait["since"]),
                         (f"T{int(number[1:])} (PR 1 merged as a1b2c3d)", holder, None))

    def test_seed_preserves_take_base_and_unread_amendment(self):
        designer = self.designer()
        task = self.task("backfill", designer)
        holder = self.ptt("take", task, session="W").stdout.strip()
        base = self.rec / ".git/ptt-inbox-base" / holder
        receipt = self.rec / ".git/ptt-inbox" / holder
        taken = run("git", "-C", self.rec, "rev-parse", "HEAD").stdout
        self.assertEqual(base.read_text(), taken)
        base.unlink()
        self.ptt("amend", task, "--as", designer, "--text", "unread")
        self.ptt("seed-live")
        self.assertFalse(receipt.exists())
        self.assertEqual(base.read_text(), taken)
        self.assertIn("amended since your take", self.ptt("inbox", session="W").stdout)
        accepted = receipt.read_bytes()
        self.ptt("seed-live")
        self.assertEqual(base.read_text(), taken)
        self.assertEqual(receipt.read_bytes(), accepted)

    def test_upgrade_preserves_taken_and_ended_session_names(self):
        import hashlib
        cli = (sys.executable, str(self.rec / "bin/ptt"))
        env = self.env()
        env["CODEX_THREAD_ID"] = "legacy-session"
        run(*cli, "take", "integrator", env=env)
        run(*cli, "leave", "integrator-1", env=env)
        marks = self.rec / ".git"
        directory = marks / "ptt-session-names"
        take, = (self.rec / "roles/integrator").glob("*-take.md")
        leave, = take.parent.glob("*-leave.md")
        live_name = re.search(r"(?m)^session_name: (.+)$", take.read_text())[1]
        old_name = re.search(r"(?m)^ended_session_name: (.+)$", leave.read_text())[1]
        paths = [directory / hashlib.sha256(name.encode()).hexdigest() for name in (live_name, old_name)]
        for path in paths:
            self.assertEqual(json.loads(path.read_text()), ["legacy-session"])
            path.unlink()
        self.ptt("seed-live")
        for path in paths:
            self.assertEqual(json.loads(path.read_text()), ["legacy-session"])
        tool = marks / "ptt-session-tools" / hashlib.sha256(b"legacy-session").hexdigest()
        self.assertEqual(tool.read_text(), "codex\n")

    def test_upgrade_preserves_task_and_holder_activity(self):
        designer = self.designer()
        number = self.task("slow", designer, kind="worker")
        old = dict(os.environ, GIT_COMMITTER_DATE="2020-01-01T00:00:00Z")
        holder = self.ptt("take", number, env=old).stdout.strip()
        marks = self.rec / ".git"
        task_time = marks / "ptt-task-write/T0001-slow"
        holder_time = marks / "ptt-holder-write" / holder
        self.assertEqual(task_time.read_text(), "1577836800\n")
        self.assertEqual(holder_time.read_text(), task_time.read_text())
        task_time.unlink()
        holder_time.unlink()
        self.ptt("seed-live")
        self.assertEqual(task_time.read_text(), "1577836800\n")
        self.assertEqual(holder_time.read_text(), task_time.read_text())
        self.assertIn(f"no record from {holder}", self.ptt("inbox", designer).stdout)
        self.ptt("amend", number, "--as", designer, "--text", "new scope")
        self.assertGreater(int(task_time.read_text()), 1577836800)
        self.assertEqual(holder_time.read_text(), "1577836800\n")
        self.assertIn("last 7 days", self.refused("free", number, "--as", designer, "--reason", "stale"))
        self.ptt("seed-live")
        self.assertEqual(holder_time.read_text(), "1577836800\n")

    def test_upgrade_backfills_legacy_ready_wait_without_editing_release(self):
        designer = self.designer()
        task = self.task("ready", designer)
        directory = self.rec / f"tasks/open/{task}-ready"
        release, = directory.glob("*-release.md")
        legacy = "\n".join(line for line in release.read_text().split("\n")
                           if not line.startswith("ready_since:"))
        release.write_text(legacy)
        run("git", "-C", self.rec, "commit", "-qam", "legacy fixture")
        self.ptt("seed-live")
        seeded, = directory.glob("*-ready-wait.md")
        date = re.search(r"(?m)^date: (.+)$", legacy)[1]
        self.assertIn(f"ready_since: {date}\n", seeded.read_text())
        self.assertEqual(release.read_text(), legacy)
        self.ptt("seed-live")
        self.assertEqual(list(directory.glob("*-ready-wait.md")), [seeded])

    def test_ending_journal_survives_moves_and_backfills_only_recent_ends(self):
        designer = self.designer()
        task = self.task("ended", designer)
        holder = self.ptt("take", task, session="W").stdout.strip()
        self.ptt("free", task, "--as", designer, "--reason", "gone", "--force")
        journal = self.rec / ".git/ptt-ended.json"
        first, = json.loads(journal.read_text())
        self.assertEqual(first["name"], holder)
        self.assertEqual(first["commit"], run("git", "-C", self.rec, "rev-parse", "HEAD").stdout.strip())
        self.ptt("cancel", task, "--as", designer, "--reason", "withdrawn")
        rows = json.loads(journal.read_text())
        self.assertEqual([e["end"] for e in rows], ["freed", "cancelled"])
        self.assertTrue(all((self.rec / e["path"]).is_file() for e in rows))

        old_task = self.task("old", designer)
        self.ptt("take", old_task)
        self.ptt("free", old_task, "--as", designer, "--force", "--reason", "old",
                 env=dict(os.environ, GIT_COMMITTER_DATE="2010-01-01T00:00:00Z"))
        self.assertEqual(json.loads(journal.read_text()), rows)
        journal.unlink()
        self.ptt("seed-live")
        recovered = json.loads(journal.read_text())
        self.assertEqual([(e["name"], e["end"], e["path"]) for e in recovered],
                         [(e["name"], e["end"], e["path"]) for e in rows])
        self.assertEqual(json.loads(self.ptt("status", "--json").stdout)["ended"][0]["holder"], holder)
        before = journal.read_bytes()
        self.ptt("seed-live")
        self.assertEqual(journal.read_bytes(), before)

    def test_inbox_recovers_old_end_once_after_upgrade(self):
        designer = self.designer()
        task = self.task("former", designer)
        worker = self.ptt("take", task, session="old").stdout.strip()
        self.ptt("free", task, "--as", designer, "--reason", "gone", "--force",
                 env=dict(os.environ, GIT_COMMITTER_DATE="2010-01-01T00:00:00Z"))
        self.assertEqual(json.loads(self.ptt("status", "--json").stdout)["ended"], [])
        for group in ("ptt-ended-holder", "ptt-ended-session"):
            for entry in (self.rec / ".git" / group).iterdir():
                entry.unlink()
        self.ptt("seed-live")
        self.assertIn(worker, self.ptt("inbox", "--quiet", session="old").stdout)
        self.assertEqual(self.ptt("inbox", "--quiet", session="old").stdout, "")
        self.assertEqual(self.ptt("inbox", "--quiet", session="unrelated").stdout, "")

    def test_update_removes_only_stale_legacy_handovers(self):
        designer = self.ptt("take", "designer", session="D").stdout.strip()
        integrator = self.ptt("take", "integrator", session="I").stdout.strip()
        self.ptt("handover", designer, session="D")
        self.ptt("handover", integrator, session="I")
        markers = self.rec / ".git/ptt-handover"
        before = (markers / integrator).read_bytes()
        run("git", "-C", self.rec, "commit", "--allow-empty", "-qm", f"legacy write by {designer}")
        self.ptt("seed-live")
        self.assertFalse((markers / designer).exists())
        self.assertEqual((markers / integrator).read_bytes(), before)
        self.ptt("seed-live")
        self.assertEqual((markers / integrator).read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
