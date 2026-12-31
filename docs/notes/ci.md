# What CI runs, and why it is shaped so

For whoever changes `.github/` or `dev-tools/ci/`, or wonders why a job did or did not run. The linters are in
[linting.md](./linting.md).

## How deep, which images, which jobs

CI fans these out over operating systems, and how much of that fan-out a run gets is decided in two places,
which answer two different questions.

`.github/actions/test-depth` answers **how deep**, in three tiers. A pull request gets `pr`: every image
except macOS, and the oldest and newest supported Python only. Both Windows images stay on every tier and
that is deliberate — Windows is where a path separator written on Linux goes wrong, so it is the platform a
pull request most needs, not the one to economise on. The merge queue gets `queue`, which is what a pull
request used to get — every current image, macOS included, and every Python in `PYTHONS` (3.10, 3.12, 3.14,
3.15: both ends of the supported range and every other release between; 3.11 and 3.13 are supported, not
run, and the `docker` sandbox still has an image of each, `SANDBOX_IMAGE_PYTHONS`) — so the coverage a
pull request drops is coverage the commit still earns before it lands, once per merge rather than once per
push. Everything else gets `deep`: the nightly schedule, a manual dispatch, any push, and a pull request
whose title or description contains `#deepTest`. `#deepTest` runs exactly what it ran before any of this
existed. It answers a second, narrower question the same way: `#images` rebuilds PartCAD's own container
images (see below).

A third gate, `.github/actions/container-images`, answers **which images this run is about**. PartCAD's
container images — the Python sandbox bases and the KiCad sandbox — are tagged with the release, and only the
version bump on `devel` writes those tags, so until this existed a change to `tools/containers` built the new
images and then tested against the last release's: a Dockerfile fix could not be proven on the pull request
that made it, which is how the `pycairo` fix sat in the repository while every PNG went on failing. Such a run
now builds and publishes `<release>-<branch>-<digest>-<commit>` and exports `PC_CONTAINER_IMAGE_TAG`, which
`partcad_utils.container_image.image_tag` reads and every reader of those images goes through — so the tests
in that run reach what that run built. It is turned on by a change under `tools/containers/` (a
`changed-scopes` bucket) or by `#images` in the pull request, and it is off otherwise, which is why an
ordinary pull request pays nothing extra for it -- it goes on building these images for `amd64` as a test,
the way it always did, and goes on rendering against the release's. A branch tag is safe to publish from an
unreviewed branch because nothing but that run asks for it -- the commit is in the name because a branch is not unique in time,
and two pushes to one branch would otherwise build, test and *delete* one tag between them; the release tag,
which somebody else pulls, is still only ever written by the bump. Both `CI` and `CI-Dev` call that action rather than deciding for themselves — they hand
the answer to the same `Container (KiCad)` build, and two answers would be two tags for one image.

Two consequences of that gate are worth knowing. **A test job does not build these images**: it pulls what
`Build Docker Containers` built, which is why every job that can reach a container waits for that one.
`.github/actions/sandbox-image` used to build a copy per job, for a reason the gate now answers; what is left
is a pull, plus a build for the one caller with no such job to wait for (`Examples via bundle` in
`Standalone`, which runs on the version bump in a *different* workflow from the one publishing that release's
images). Both that build and `Build Docker Containers` run `dev-tools/ci/build-sandbox-image.sh` — there is
one answer to "how is this image built", because two spellings of it do not fail when they drift, they
disagree: a job testing an image built differently from the one the run published, under a name saying they
are the same. A change to that script is a container change, like a change to a Dockerfile. The KiCad image and
the dev container are built by `devcontainers/ci` instead, always with `push: never`, and pushed by
`dev-tools/ci/push-image.sh`, which tries again: `docker push` gives up on the first 404 ghcr.io answers about a
layer it has just accepted (`unknown blob`), or hangs once every layer has arrived, and a release whose one push failed has no image. And **the branch
tags are cleaned up**: `CI` deletes the Python ones once its test jobs have passed (it is their only consumer; a red run
keeps them, because "Re-run failed jobs" builds no images and would find none),
and `prune-container-images.yml` sweeps nightly for the rest — the KiCad tag, which `CI` must not delete
because `CI-Dev` reads it too, whatever a failed or cancelled run left, and the `partcad-devcontainer` tags
`setup-devcontainer` has published on every non-bump run since long before any of this. The sweep keeps
anything that is not `<release>-<not py<N>>` and anything under a month old, so the release tags and the
moving `py<N>-<arch>` tags are out of its reach by construction.

`.github/actions/changed-scopes` answers **which jobs at all**, by sorting the changed files into buckets: a
documentation-only change runs the documentation build and nothing else, an `ai-agents/` change runs the
Claude Code plugin, a `.devcontainer/` change runs the container's behave and `pc` jobs but not its pytest, a `web/` change runs `Web`.
It is fail-safe — a path it does not recognise counts as both source and a dependency, so it runs everything a source change runs, the standalone bundles included. It does not turn on the five subjects that only their own directories turn on (the documentation, the extension, the IDE, the plugin, the website), and that is not a gap: each is built from fixed directories, so a path outside them cannot change what they contain —
and it is a job condition rather than a `paths:` filter, because `merge_group` supports no `paths:` filter
(so a trigger-level list is one the merge queue ignores, which is how a README typo used to freeze four
standalone bundles in the queue) and because a workflow skipped by `paths:` never creates the check run a
*required* check waits for, while a skipped job reports `skipped`, which counts as passing. Do not move these
gates back onto the triggers.

One bucket boundary in there is a deliberate trade rather than a fact, and it is the standalone bundles.
`Standalone` is gated on **dependencies** (`pyproject.toml`, `poetry.lock`, root `requirements*`) and on
`dev-tools/pyinstaller/`, `dev-tools/snap/`, `.snapcraft.yaml` and `install.sh` — not on `src/**`. Freezing
is the most expensive thing here, and what makes a bundle differ from a working wheel is nearly always what
went into it. A source change *can* break the freeze all the same (see `dev-tools/pyinstaller/README.md`),
and the safety net for that is what `devel` does after the merge: the version bump that follows it is the same tree
with a version on it, and `build-standalone.yml` freezes there. Short of `#deepTest` that bump is the only thing that
builds a bundle for a source change, so do not narrow what a push to `devel` runs.

## Version bumps and the dev container image

`docs/source/contributing.rst` explains both to contributors. Note that a push to `devel` runs no matrix at all unless
it is the version bump, a commit `Version X.Y.Z` by `github-actions[bot]` — the `set-matrix` job, and every job that
depends on it, is skipped otherwise. That holds for every workflow now, `Standalone` and `IDE` included. Those two used to run on the
merge as well: the same tree was built twice, minutes apart, and the first set of artifacts carried the version that
merge had just replaced. Neither carries a `paths:` filter on its push trigger any more, because the gate is what
decides and a filter in front of it could only ever hide it — a bump touches `pyproject.toml` and
`ide/vscode/package.json` today, and the day `dev-tools/bumpversion.toml` stops naming such a file nothing would ever
be built on `devel` again, with nothing to say so.

**A burst of merges gets one version bump, not one each.** `dev-tools/ci/bump-version.sh` waits until `devel` has been
quiet for ten minutes (half an hour at most), moves the largest part any commit since the last bump asked for, and does
nothing when there is no such commit. A bump is some 200 jobs, and several at once only slow each other down.

**A bump's message is `Version X.Y.Z` and the titles merged since the last release**, meaning since `main`, not since the
last bump: any bump may be the one released, and `deploy.yml` makes that list the GitHub release's notes. The workflows
tell a bump by the prefix `Version ` *and* the author, because an expression cannot match a number and a pull request may
be called "Version the cache"; `setup-devcontainer` checks the author and the whole first line, `bump-version.sh` the line.
A title's `[skip ci]` gets parentheses in the list instead of its brackets, or GitHub would run nothing for the bump.

**A release's dev container image is published by one job of one run, so nothing may depend on it being there.** The
`CI-Dev` run of the bump is what pushes `partcad-devcontainer:<release>`; when that job failed (0.10.142, 0.10.151),
every job that starts the dev container failed on every branch at that version. So each of them runs
`dev-tools/ci/prepare-devcontainer.sh` first, which puts the image this run built, or one it builds there and then, under
the pinned name when the pinned one is missing. It also builds the features, retrying:
they download, and `devcontainers/ci` tries once. A new job that uses `.devcontainer/devcontainer.json` needs that step.

## A job's result is not an exit code

**Neither gate trusts pytest's exit code.** On Windows it disagrees with the run in both directions — exit `0`
with a test having failed (which is what #444 was written for), and exit `127` after a session where every test
passed (which is what `Pytest (windows-*, 3.12)` does today). So the `pytest` `pre-commit` hook and the
`Pytest` job both set `PYTEST_RESULT_MARKER` to a PID-unique path they then read, and the `pytest_sessionfinish`
hook in the repository's root `conftest.py` writes `success` into it only when pytest's **final** exit status is
clean **and** it counted no failed tests. It is the outermost wrapper and reads `session.exitstatus` rather than
the status it is handed, because pytest's terminal reporter can still raise that status after the inner session
hooks have run — `--max-warnings` being exceeded is how — and reading the argument would record a success for a
session pytest then failed. That hook belongs at the root and nowhere else: a copy scoped to one package's tests
records nothing for a run that does not collect that directory, and a gate reading no marker fails — which is
also what keeps a crash mid-suite from passing. Do not move it, do not make it a plain (non-wrapper) hook, and
do not let anything read the exit code instead.

The dev container's own jobs in `test-dev.yml` lost a run's result a second way, and it is worth recognising
because it looks like nothing: a `devcontainers/ci` `runCmd` is one script, so the step's result is the **last**
command's. `Run: pytest` ended with `echo DONE` and reported a passing job over a failed test — for as long as
nobody compared the job's colour with the JUnit it had just uploaded. `Run: behave` and `Run: pc` ended with
`coverage xml`, which succeeds after a failing run because coverage writes its data whatever the program exited
with. Every one of those scripts now starts with `set -e`, and the two that have a report to write keep the
status and `exit` it at the end. Do not end such a script with a command whose success is not the result.

## Coverage

**Coverage is merged in the repository, not by a service.** Codecov is gone: every suite uploads its raw
`.coverage` data as a `coverage-data-*` artifact, and the `Coverage` job in `test.yml` runs
`dev-tools/ci/coverage_report.py` over all of them — `coverage combine`, then the HTML report as the
`coverage-html-report` artifact, one pull-request comment edited in place (`dev-tools/ci/pr_comment.py`, found
by an invisible marker), and the gate. The merge is a **union of line numbers**, not an average of
percentages, which is the only reason the number means anything: these suites overlap heavily and each covers
what the others cannot. What makes that union possible is the `[paths]` section of `dev-tools/coverage.rc`,
mapping the three roots one file is recorded under — the checkout, `site-packages`, and either with Windows
separators — onto one; without it the report is produced, uploaded and commented on with every rate silently
too low. Every producer must also **measure with that same file**. `coverage.rc` sets `branch = True`, and
`coverage combine` refuses to mix branch data with statement-only data — it exits 1 with "Can't combine
statement coverage data with branch data", which is not a degraded report but no report at all. The suites
driving `coverage run` pass the file explicitly; the `Pytest` job measures through pytest-cov, which finds no
configuration here on its own (there is no `.coveragerc` and no `[tool.coverage]` table) and would default to
`branch = False` — so `addopts` in `pyproject.toml` names `--cov-config=dev-tools/coverage.rc`. That is the
whole reason it is there, and the first run of the `Coverage` job with real data from every suite died on its
absence.

A job joins the merged report by passing `coverage-data:` to `.github/actions/upload-test-results`
and nothing else; that prefix is the whole contract. Two details there are load-bearing rather than
incidental: the value is a **glob** (`.coverage*`) and the step runs on `always()`, because a suite that died
mid-run never reached its own `coverage combine` and what is on disk then is the parallel-mode parts — so a
bare filename on a `success()` step silently drops a whole job from the merge, and with it moves the
requirement's floor. That holds for the jobs driving `coverage run` themselves; the `Pytest` job measures
through pytest-cov, which writes **nothing** when its session fails, so a failed `Pytest` contributes no
coverage and no arrangement of the upload step changes that. And `always()` covers a job that *failed*, not
one the runner *killed*: a job that hits its own `timeout-minutes` never reaches the step at all, so
everything it had measured is absent from the merge rather than partially in it — however many data files
that would have been, which is not always one (an example sweep writes a `.coverage.<n>` per `coverage run`
before combining them). The merge takes that in its stride and produces the report over what did arrive.

**What runs in a sandbox is measured through `PC_SANDBOX_COVERAGE`**, because nothing else reaches it: a wrapper's
interpreter has no coverage.py, `python_env` sweeps `PYTHONPATH`, and `docker exec` inherits nothing. The variable
names a directory `dev-tools/ci/sandbox_coverage.py prepare` makes -- a `sitecustomize.py`
(`dev-tools/coverage-sandbox/`), a configuration derived from `coverage.rc`, coverage.py per interpreter -- which
`partcad.sandbox_coverage` puts on the `PYTHONPATH` of wrappers and of nothing else, so nothing is installed into the
environment under test. `collect` combines the result into `.coverage.sandbox`, which the upload's glob matches. A new
way of launching a wrapper has to apply `sandbox_coverage` too, or what it runs reads as uncovered. On in the `Pytest`
and `Behave` jobs on Linux with the oldest Python; not measured: JavaScript, a killed wrapper, `upload` mode and the
`remote` sandbox.

The merge also **records every in-scope file no job imported, at nought percent**, before writing any report:
coverage.py reports the files it saw, so without that a brand-new module with no test at all is absent from
the data rather than zero in it, and the gate finds nothing to hold it to.

The requirement is a floor under **patch** coverage — the statements the pull request touched — set to the
project's own statement rate in the same run. Nothing is stored between runs, so there is no baseline to
maintain and the bar cannot drift; a change touching no measured statement passes with a notice. Two things
it deliberately does not do: it does not fail a fork's pull request over the comment it cannot post (GitHub
gives such a run a read-only token; the job summary carries the same report and the gate still gates), and it
does not include `CI-Dev`'s coverage, because a `needs:` does not reach across workflows — the same fact the
KiCad image cleanup is built around.
