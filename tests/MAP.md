# Choosing tests for Partitur

## At each commit

Start with the first row. For each changed path, add the tests from its
most specific row. Run the union once. An unlisted path calls for the
whole suite. Paths are relative to the checkout.

| Changed path | Tests |
| --- | --- |
| Any change | `test_repo.Repo` |
| `project/bin/ptt`, `project/bin/lib/ptt.py` | `test_ptt.Ptt`, `test_ptt.Holding`, `test_ptt.Tasks`, `test_ptt.Requests`, `test_ptt.Record`, `test_ptt.Reading`, `test_ptt.Seed`, `test_tools.RunGc`, `test_tools.Workspace` |
| `project/bin/pr`, `project/bin/lib/pr.py` | `test_ptt.Ptt`, `test_ptt.Holding`, `test_ptt.Tasks`, `test_ptt.Requests`, `test_ptt.Record`, `test_ptt.Reading`, `test_ptt.Seed`, `test_tools.Workspace`, `test_tools.RunGc`, `test_tools.BytecodeCache` |
| `project/bin/test-run`, `project/bin/lib/test-run.py` | `test_tools.RunGc`, `test_tools.Workspace` |
| `project/bin/lib/partitur_loader.py`, `tests/support.py` | Whole suite |
| `templates/` | `test_ptt.Ptt`, `test_ptt.Holding`, `test_ptt.Tasks`, `test_ptt.Requests`, `test_ptt.Record`, `test_ptt.Reading`, `test_ptt.Seed`, `test_tools.RunGc`, `test_tools.Workspace`, `test_tools.InstallProject`, `test_tools.InstalledTools`, `test_tools.InstallUser` |
| `bin/install`, `bin/bootstrap`, `SKILL.md`, `RELEASE-NOTES.md`, other files under `project/` (including `project/skills/`) | `test_tools.InstallProject`, `test_tools.InstalledTools`, `test_tools.InstallUser` |
| Other root `*.md`, `flows/`, `roles/`, `tests/MAP.md` | First row only |
| `tests/test_*.py` | Changed test classes, or their module when changes are shared across classes |

From the checkout root, pass the selected names to unittest with
`PYTHONPATH=tests`. For example, a change to `project/bin/test-run` runs:

```sh
PYTHONPATH=tests python3 -m unittest test_repo.Repo test_tools.RunGc test_tools.Workspace
```

## At a request and at review

Run the whole suite once at the head of a new request:

```sh
python3 -m unittest discover -s tests
```

This run includes installation tests that exercise the installed tools.
For a reply, select tests for the paths changed since the cited run and
cite both runs. At review, give a reason for a rerun, such as a different
merge tree, missing evidence, or a specific doubt, and run the smallest
selection that answers it.

## Whole suite through subprocesses

By default the `PttCase.ptt` helper runs the installed entry script as a fresh
module inside the test runner. Lock and concurrency cases still start
separate processes. For the following checks, run all ordinary command
calls through subprocesses too:

```sh
PARTITUR_TEST_SUBPROCESS=1 python3 -m unittest discover -s tests
```

- Before each release.
- When 64 commits have passed on `master` since the last such run. The
  integrator keeps the tested commit in `handoff/integrator.md` and counts
  with `git rev-list --count <tested-commit>..master`.
- At the head of a request changing `ptt.main()`, a tool entry script, the
  tool loader, or the records lock.

The entry point includes `run_main()`: argument and hook input handling, the
primary records checkout check, command dispatch, and acquisition of the
writer lock. A records-lock change includes its location, owner identity,
acquisition, release, stale-owner recovery, and refusal or force behavior.
