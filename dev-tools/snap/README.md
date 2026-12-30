# The PartCAD snap

A third way to install the PartCAD command line tools, next to the [wheels on PyPI](../../docs/source/installation.rst)
and the [standalone bundle](../pyinstaller/README.md). It is not a third *build* — the snap wraps the very same
PyInstaller bundle the standalone archives ship, so there is one frozen artifact and one answer to the question of what
was released.

**Published by the release, once the store is set up.** CI builds these snaps on every release and `deploy.yml`
uploads both architectures to the Snap Store's stable channel after the release is approved. The first upload needs
four things done once, by hand, on the store's side — the name, the classic confinement review, the `pc` alias and
the credentials — and until they are, `snap install partcad` does not work and the upload fails the release's
`publish-snap` job. See [Publishing](#publishing).

| | wheels | standalone bundle | snap |
| --- | --- | --- | --- |
| Install | `pip install -U partcad` | `curl -fsSL .../install.sh \| sh` | `snap install --classic partcad` |
| Needs Python | yes, 3.10-3.15 | no | no |
| Platforms | Linux, macOS, Windows | one build per supported OS version | linux amd64 and arm64 |
| Carries a conda | no | yes | yes, from the bundle |
| Sees the host's conda/git | yes | yes | no, see below |
| Upgrades | `pip install -U` | re-run `install.sh` | automatic, by snapd |
| Root to install | no | no | yes |

## Files

- `../../.snapcraft.yaml` — the recipe. It has to sit at the repository root. The directory `snapcraft` runs in is
  the project directory: it is what gets copied into the build environment and what `source:` resolves against, and
  snapcraft looks for the recipe only at four paths within it — the root itself (as `snapcraft.yaml` or
  `.snapcraft.yaml`), `snap/`, or `build-aux/snap/`. Keeping it here instead would mean running snapcraft from
  `dev-tools/`, which would leave `dist/standalone/partcad` outside the project directory. Of the root-level
  spellings, the dotfile is the one that leaves no directory behind.
- `build.sh` — makes sure the bundle exists, checks it, and drives `snapcraft`.

## One base, two architectures

The standalone bundles fan out over OS versions because a frozen bundle only runs on the OS version that built it
and newer. The snap does not need that axis: a `core24` snap carries its own Ubuntu 24.04 runtime onto whatever
distribution the user has, so one base covers every Linux. What it does fan out over is the architecture, because
the payload is a native frozen bundle — `amd64` and `arm64`, each packed on a runner of that architecture from the
matching `ubuntu-24.04` bundle. There is no cross-building.

The build *host* still has to be the base's release, which is why the CI job is pinned to the `ubuntu-24.04` images
rather than `ubuntu-latest`.

## Building

From the repository root, on Ubuntu 24.04 (the release matching the snap's `core24` base):

```bash
sudo snap install snapcraft --classic
dev-tools/snap/build.sh
```

That builds the standalone bundle first if `dist/standalone/partcad` is not already there, which takes a while and
pulls in the CAD dependencies — see [the standalone README](../pyinstaller/README.md). Pass `--no-bundle` when the
bundle is already in place; that is what CI does, after unpacking the archive its `build` job produced.

`snapcraft` runs in **destructive mode** by default: it builds directly on the machine, which is fast and needs no
container, and which is why the host has to be the same Ubuntu release as the base. On any other distribution, or to
keep the build off the host, use LXD instead:

```bash
dev-tools/snap/build.sh --use-lxd
```

The result lands in `dist/snap/`: `partcad_<version>_<arch>.snap` and its `.sha256`, for the architecture of the
machine you built on. Install it locally with

```bash
sudo snap install --dangerous --classic dist/snap/partcad_<version>_<arch>.snap
sudo snap alias partcad.pc pc
```

`--dangerous` because a locally built snap is unsigned; `--classic` because of the confinement, below.

## Commands

The snap declares four apps: one per executable in the bundle, and the server:

| app | command after `snap install` | what it is |
| --- | --- | --- |
| `partcad` | `partcad` | the CLI |
| `pc` | `partcad.pc` | the same CLI under the name people actually type |
| `json-rpc` | `partcad.json-rpc` | the JSON-RPC service the VS Code extension launches |
| `server` | `partcad.server` | that service as a server (`--http`), for clients on other machines |

Only the app whose name matches the snap gets the bare name; the rest are namespaced. `snap alias partcad.pc pc` fixes
that locally, and an automatic alias for `pc` is something the Snap Store has to grant.

## Confinement

The snap is **classic**, and there is no strict-confinement version of it to fall back to. PartCAD is a developer tool
that works on the user's own files: it reads and writes CAD projects anywhere on disk, clones git repositories,
provisions conda sandboxes and runs CAD scripts in them, and serves a daemon over a socket that the VS Code extension
connects to. Strict confinement would cut all of that off at the snap's own directories.

What it does not buy back is the host's `conda` and `git` — see the section on those below. Classic confinement is
about reaching the user's *files*, not about inheriting the user's shell.

The price is a manual review before the Snap Store will publish it — see [Publishing](#publishing). A locally built
or CI-built `.snap` installs with `--dangerous --classic` without one.

For the same reason, snapcraft's `classic` and `library` linters are switched off in `.snapcraft.yaml`, and its
`enable-patchelf` build attribute is deliberately left unset: PyInstaller's shared libraries find each other through
`$ORIGIN` and the bundle's own bootloader, so rewriting their rpaths would break the bundle rather than fix it. The
comments in `.snapcraft.yaml` say the same at the point where it matters.

## Where it keeps its state

Where every other installation of PartCAD keeps it. PartCAD keeps its cache, its conda sandboxes, its git/tar clones,
its daemons' sockets and the Build vs Buy choices in one *internal state directory*, and finds it the same way
whichever way it was installed: `pc --internal-state-dir <dir>` (which is how an editor passes its own setting), then
`PC_INTERNAL_STATE_DIR`, then `internalStateDir` in `~/.partcad/config.yaml`, then `~/.partcad`. Move it with

```bash
pc system set internal-state-dir /data/partcad     # pc system set internal-state-dir --default undoes it
```

The snap used to set `PC_INTERNAL_STATE_DIR` to `$SNAP_USER_COMMON` (`~/snap/partcad/common`), and does not any more.
A snap, a standalone bundle and a wheel on one machine are one user's PartCAD: with the variable, the snap's `pc` could
see none of the daemons and none of the cache the others had made, and — the variable outranking the configuration —
it ignored the directory its user had chosen. What the change costs is that `snap remove --purge` no longer takes
PartCAD's state with it: that lives in the state directory, which outlives any one installation, as it does for the
others. Remove that directory by hand for nothing to be left behind.

The CI job checks all of it, because nothing about `pc version` succeeding would show which directory was used, and
snapd creates `~/snap/partcad/common` for every snap it runs whether the app uses it or not: it asserts that snapd
does not export the variable, that `pc init` and `pc list` left their state in `~/.partcad` and none in the snap's
directory, and that after `pc system set internal-state-dir <dir>` the next command's daemon starts in
`<dir>/workspaces/<uid>/`.

The user *configuration* file and the telemetry id never move with the state directory. One configuration keeps
applying across the snap, the standalone bundle and the wheels, and it is what names the state directory in the first
place. The telemetry id identifies a user, so an id that moved with the state directory would make one machine look
like several. `UserConfig.get_generated_id_path()` is the single definition of where it lives — it used to be derived
independently by the writer and by `pc system telemetry info`/`clear`, which agreed only for as long as nothing set
`PC_INTERNAL_STATE_DIR`. This snap was the first thing that did, which is how the split was found;
`tests/partcad/unit/test_telemetry_id_path.py` pins it.

## The host's conda and git are not found, and that is fine

A snap does not carry the user's shell environment, so a conda installed under `$HOME` — the usual place — is not
visible to it, and neither is a git outside the standard system prefixes.

For conda that no longer costs anything, and this section used to say it did. The snap wraps the standalone bundle,
the bundle carries its own conda (see the standalone README), and a payload inside the snap is visible to it whatever
the user's shell says — so `pythonSandbox` defaults to `conda` here as everywhere else and CAD scripts get their
sandbox. The CI job asserts exactly that. What the snap still does not get is the user's *own* conda, and with it the
package cache they have already filled: it builds its sandbox from scratch the first time, into the internal state
directory — or finds the one a standalone bundle or the IDE on the same machine already built there.

git is accepted rather than worked around: git dependencies are cloned through `libgit2` as everywhere else, and what
the snap cannot see is the user's git configuration. `pc healthcheck` reports it missing, and the CI job runs the
check for the record without letting that half fail the build.

Anyone who needs their git configuration, or wants to share a conda package cache they already have, should use the
standalone bundle or the wheels, which run with the user's own environment.

## What ships in it

Everything the standalone bundle carries, unchanged: the interpreter, every Python dependency including the optional
extras, the conda that provisions the CAD sandbox, and OpenSCAD on amd64 (the arm64 bundle carries none — see the
standalone README). No CAD kernel: the bundle stopped freezing one in, and every shape is built in the sandbox.

## CI

The `Standalone` workflow (`.github/workflows/build-standalone.yml`) builds both snaps in its `snap` job, from the
`partcad-standalone-ubuntu-24.04-x86_64` and `partcad-standalone-ubuntu-24.04-arm64` artifacts its `build` job
produced, then installs each and runs it. Taking the `ubuntu-24.04` bundle rather than whatever `ubuntu-latest` built
is what keeps the payload and the `core24` runtime on the same libraries; a bundle frozen against a newer glibc than
the base provides would install and then fail to start, and the "install and run" step is what would catch it.

A pull request packs amd64; a push to `devel` packs both. The job runs on the release path too — `deploy.yml` calls
this workflow — because what it packs there is what the release publishes, so a snap that no longer builds holds the
release up, and does so on the version tag's rehearsal, before anything reaches `main`. It is skipped in the merge
queue.

<a name="publishing"></a>

## Publishing

`deploy.yml` publishes in two jobs. `check-snap` runs on the version tag's rehearsal and on `main`: it downloads both
`partcad-snap-<arch>` artifacts and checks that `partcad_<version>_amd64.snap` and `partcad_<version>_arm64.snap` are
there, of the version being released, and match their checksums. `publish-snap` runs on `main` only, after
`publish-to-pypi` — and through it the maintainer who approves the release, as `publish-image` does — and for each
architecture runs

```bash
snapcraft upload dist/snap/partcad_<version>_<arch>.snap --release=stable
```

unless `snapcraft revisions` says the store has that version for that architecture already, or that stable carries a
newer one there, so that a re-run of an older release -- or of one that failed half way -- cannot move stable backwards.

Four things have to be done once, by hand, before the first upload can succeed. Until they are, `publish-snap` fails
on every release, after everything else has been published:

1. **Register the name**: `snapcraft register partcad`, from the Snap Store account that is to own it.
2. **Ask for classic confinement**: a post in the [store-requests](https://forum.snapcraft.io/c/store-requests)
   category of the Snapcraft forum, saying why PartCAD needs it (the [Confinement](#confinement) section above is the
   argument). The store accepts no upload of a classic snap until a reviewer has granted it.
3. **Ask for the `pc` alias** in the same place, so that `snap install partcad` gives `pc` and not only `partcad.pc`
   (see [Commands](#commands)).
4. **Give CI the credentials**: export them with
   `snapcraft export-login --snaps=partcad --acls=package_access,package_push,package_update,package_release credentials.txt`,
   and store the file's contents as the `SNAPCRAFT_STORE_CREDENTIALS` secret of a `snap-store` environment in the
   repository settings, whose deployment branches are restricted to `main`. An environment's secrets reach only the
   jobs that enter it, which is why the rehearsal never sees this one. Exported credentials expire (`--expires` says
   when); repeat this step when the upload starts failing to authenticate, and delete the file.
