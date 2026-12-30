# Linters and the type checker

The commands are in [AGENTS.md](../../AGENTS.md) too; this is what each one covers and what not to change about how it
is configured.

## black, flake8 and isort

Lint/format (Python): **`black`, `flake8` and `isort` all gate.** Each is a `pre-commit` hook and a
`Lint (...)` job in `test.yml`, each pins the version `pyproject.toml` resolves so the hook and the job cannot
disagree, and the tree satisfies all three. Run them as CI runs them, from the repository root:

```bash
poetry run isort --check --diff --filter-files --settings-path pyproject.toml .
poetry run black --check --diff .
poetry run flake8 .
```

`.`, not a list of directories: **what is in scope is written down once, in `pyproject.toml`**, so that a hook,
a CI job and a command you type cannot come to disagree about it. The scope is PartCAD's own Python — `src/`,
`tests/`, `cad/`, `dev-tools/`, `ide/`, `tools/`, `docs/` and the root `conftest.py`. Two trees are held out,
and it is a deferred decision rather than an oversight:

* `examples/` is CAD part scripts written the way a *user* writes one — `from build123d import *`, and a
  `show_object` the runner injects at execution time. Essentially all 102 of flake8's findings there are that
  idiom (`F403`/`F405`/`F401`/`F821`), which is why `[tool.ruff.lint]` already waives those same three for
  `pc lint` of a part. Sorting their imports carries the wrappers' risk as well, and their rendered output is
  checked in.
* `features/` is `behave` step definitions, where every module defines several functions named `step_impl` and
  the decorator is what tells them apart. 29 of its 56 findings are `F811`, "redefinition of unused
  'step_impl'" — the framework's idiom, reported as a defect.

Covering either means waiving a code across a whole directory, which is a policy call and a change of its own.
Until then, do not "fix" a finding in those two trees as part of unrelated work.

A fourth job, `Lint (pre-commit)`, runs the hooks that have no job of their own — `shellcheck`, `hadolint`, the
YAML and workflow schema checks, the whitespace fixers, and the "a README's images are checked in" check. It
skips the three above and `pyright` (two red checks for one problem is noise) and `pytest`/`behave` (their own
jobs).

Four things about the configuration are load-bearing, and each of them was once silently not:

* **`--filter-files` for isort.** isort applies `extend_skip` / `extend_skip_glob` to files it *discovers* by
  walking a directory, and not to files handed to it by name — so without the flag, sorting a named
  `src/partcad/wrappers/*.py` reorders imports whose order is what the dynamic loader needs (the expat/VTK
  pin; the config comment has the detail). Pass a directory or pass the flag.
* **`Flake8-pyproject` for flake8.** flake8 has never read `pyproject.toml` on its own. Without that plugin the
  whole `[tool.flake8]` table is inert and flake8 checks at its built-in 79 columns, on a repository that
  formats at 120. It is in the `dev` group for exactly this reason, and the CI job installs it explicitly.
* **The `per-file-ignores` list is not a wish list.** Every entry is an idiom rather than a defect, and the
  first two are the same paths isort skips, for the same reason. `E501` is waived globally because *black* owns
  line length; `E722` and `E731` are deferred, not endorsed — see the comments in `pyproject.toml`.
* **Each of the three spells "skip this" differently, and two of the three spellings are traps.** isort needs
  `--filter-files` (above); black needs `force-exclude`, because `extend-exclude` applies only to files it
  discovered by walking; and flake8 has no equivalent at all — `extend-exclude` is discovery-only and it checks
  anything named on its command line regardless. That last one is why the `flake8` hook in
  `dev-tools/pre-commit-config.yaml` carries an `exclude:` of its own: `pre-commit` passes staged files by name.

## pyright

**`pyright` gates too**, as a `pre-commit` hook and the `Lint (pyright)` job, both at the version the `dev` group
pins exactly (a pyright release adds checks, so moving it is a change of its own):

```bash
poetry run pyright
```

It is configured under `[tool.pyright]`, which is also what Pylance reads -- so the editor and the gate agree, and
that table is the one place a mode or a rule is changed: once it exists, Pylance applies none of the editor's
`python.analysis.*` overrides. Three things set it apart from the three linters:

* **It needs the environment.** pyright resolves every import, so a package that is not installed is an error at
  each import of it and an unknown type wherever it is used. Run it with the project's interpreter (`poetry run`
  does; a bare `pyright` on a `PATH` without the venv finds the system Python and reports some 1,700 missing
  imports). The job installs the Poetry environment on the oldest supported Python, which `pythonVersion` states
  as well, so that the answer does not depend on who asks.
* **Its scope is `include` in the table, not the linters' scope.** `tests/` is held out until its own errors are
  fixed -- some 6,600, most of them a test using what it just fetched without saying it is not `None` -- and
  `incubator/` because its packages' dependencies are not installed here.
* **What it cannot see is said for it, not waived.** The modules `partcad/__init__.py` aliases from
  `partcad_utils` are imported again under `TYPE_CHECKING`; a wrapper and each `//builtin` directory is an
  execution environment, because they import their siblings as top-level modules in the sandbox; and OCP, one
  compiled module, is read from `cadquery-ocp-stubs`, pinned to the `cadquery-ocp-novtk` build123d resolves to. An
  error that really cannot be typed gets `# pyright: ignore[<rule>]` on its line, naming the rule; never a bare
  ignore, a file-wide one, or a rule turned down in the table to make a change pass.

## The jobs in CI

None of the five jobs is gated on `.github/actions/changed-scopes`, deliberately. They read the whole
repository, and several of the trees that covers sit in buckets that leave `pytest` false —
`ide/standalone/tests/*.py` is `ide`, `docs/*.py` and every `AGENTS.md` are `docs`, `dev-tools/pyinstaller` is
`packaging`. Gated, a change to any of those would skip the linters altogether. Each job is seconds on one
runner, `Lint (pyright)` a few minutes, most of them installing what it resolves imports against. They do keep `needs: set-matrix`, which is what makes the "a push to `devel` runs nothing unless the
commit is a version bump" rule apply to them as well.

**A `Lint (...)` job is only a gate once branch protection requires it.** A job added to `test.yml` does not
apply to a pull request whose branch was cut before the job existed — the check simply never runs there — and
GitHub will merge such a branch unless the check is *required* and branches must be up to date. That is not
hypothetical: #629 merged three unsorted files 83 seconds after the isort gate landed in #633, because its own
CI run predated the job. Adding a lint job therefore has a second half that lives in the repository settings
and not in this tree.
