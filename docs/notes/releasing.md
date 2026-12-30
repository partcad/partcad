# Branches, the index and releases

How the `devel` and `main` branches of this repository and of `partcad/partcad-index` move, and which of them a
running PartCAD reads. The step-by-step order is in `docs/source/contributing.rst`.

**Every pull request targets `devel`; nothing merges to `main`**, which only moves by fast-forward from `devel`
and is the release (PyPI publishes from it). The same holds for `partcad/partcad-index`.

**Moving PartCAD's `main` starts the release; it does not finish it, and the index's `main` waits for it to.**
The fast-forward only triggers the `Deployment` workflow (`.github/workflows/deploy.yml`), which builds the
bundles, the IDE, the `.vsix` and the plugin before `Publish to PyPI` uploads anything -- and on `main` that job
enters the `pypi` environment, which has a required reviewer, so it waits for a maintainer however long that
takes, and the Marketplace, MCP Registry and `plugin-dist` publishes come after it. So the two `main` branches
move **in order, with a wait between them**: fast-forward PartCAD's `main`, let that run finish, confirm the
version is on PyPI, and only then fast-forward the index's `main`. Doing the two together publishes an index
whose packages require a PartCAD nobody can install yet: the index's `main` is what an *installed* PartCAD
reads, so `pc update` would hand every package created by `pc init` a `partcad:` floor above the newest release
on PyPI, and they would fail with `Incompatible PartCAD version!` until the upload landed -- or for good, if the
run failed or its approval never came. `docs/source/contributing.rst` has the step-by-step order, under
"Releasing the two repositories, in order".

A change that breaks packages in the index -- a key PartCAD stops accepting, a field read with a new meaning --
is made in the order "Branches, releases and breaking changes" in `docs/source/contributing.rst` gives: additive
first, released, the index's packages migrated through the index's `devel`, the old form retired last.
`examples/partcad.yaml` tracks the index unpinned on purpose, so that it breaks as soon as the two disagree; do
not pin it.

**PartCAD running from its sources reads the index's `devel`, not its `main`.** `develIndex` defaults to on for an
editable install (`is_editable_install`, so `poetry install`, `pip install -e`, the dev container, and `pytest`
everywhere, which puts `src` on the path) and to off for a wheel or a bundle (every user). CI does not leave it to
that: every workflow that runs `pc` sets `PC_DEVEL_INDEX` at its top, true on everything but `main` -- the wheel and
bundle jobs included -- and false on `main`, and hands it to each container it runs `pc` in
(`tests/dev_tools/test_ci_devel_index.py`). A called workflow inherits no `env`, so a new one says it for itself.
That is how a feature and the unreleased packages written for it are developed together;
`PC_DEVEL_INDEX=false` shows a checkout what users of `main` get. The VS Code extension's `partcad.develIndex`
follows suit when no settings file sets it: on for an extension running from its sources, and otherwise passed
on as nothing, so the PartCAD it starts decides (see [vscode/backend.md](./vscode/backend.md)).

**PartCAD running from a source checkout with changes in it counts as the next release** when it checks a
package's `partcad:` (and answers `partcad_version_at_least()` in a template): files modified locally, or commits
after the `Version updated` commit that wrote its version, make it the next patch release
(`partcad_utils.source_version`, asked of git once per process). That is what lets a package written for an
unmerged feature say `partcad: ">=N"` and be tried against the branch. `pc version` and `__version__` stay the
version in the sources, and the test suite sees that one too (`partcad_at_its_own_version` in `tests/conftest.py`):
whether a checkout has changes is a fact about the machine -- CI checks out a merge commit -- not about a test.
