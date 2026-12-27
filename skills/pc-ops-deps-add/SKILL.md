---
name: pc-ops-deps-add
description: Add a dependency to a PartCAD package - a folder beside it, a git repository or a tarball - with `pc ops deps add`, pinned to a commit and tracking a branch, then fetch it, check that it loads and that its objects resolve, and later move its pin, list or remove it (`pc ops deps list/update/remove`, `pc install`). Use for /pc-ops-deps-add or when the user asks to add, import, depend on, pull in, vendor, link or reference another package, library or repository, to update or bump a dependency, or to see or remove what a package depends on. To find an object in the public index (already reachable as //pub) use /pc-des-search; to bring in a single CAD file use /pc-des-import.
metadata:
  partcad: 0.10.152
---

# pc-ops-deps-add
Declare that a package uses another package, so that the other package's
objects can be named from this one, and leave it pinned so the package builds
the same way tomorrow. `$ARGUMENTS` names the dependency and where it is.

A dependency is a sub-package: declared as `extlib` in the package `//app`, it is
loaded as `//app/extlib`, and its part `cube` is `extlib:cube` from `//app` and
`//app/extlib:cube` from anywhere. Nothing is copied into the package; the
declaration is a few lines under `dependencies:` in `partcad.yaml`.

## The requirements are not yours to change

An object's `requirements:` are the requirements for its design -- what whoever
asked for it needs -- and not a description of the design. Never change a
requirement you did not introduce yourself in the task at hand, whatever its
kind (a feature, a parameter, a port, an interface, a physical property, a
match, a `has_` requirement): do not edit, relax, tighten, rename or remove it
-- in `partcad.yaml`, with `pc req`, or with any tool that writes it -- and
never to make a check pass. A requirement the design does not meet is a finding:
change the design, or report it with what was found instead. One that looks
wrong, contradictory or impossible is for whoever wrote it to change: say why,
and ask.

## 1. Work out which case you are in

1. **Find the package** that will declare it. PartCAD searches upward for
   `partcad.yaml`; `pc --no-ansi list packages 2>&1` lists the sub-packages of the
   one you are in. A dependency is declared in the package whose objects use it,
   which is not always the root; `-P <package>` selects another.
2. **Is it already reachable?** The public index is `//pub` wherever the root
   package declares `pub` (`pc init` does): `//pub/std/...` needs no dependency,
   and a sub-folder of the package with its own `partcad.yaml` is a sub-package
   already. List what is declared before adding anything:

   ```sh
   pc --no-ansi ops deps list 2>&1
   ```

   Adding a name that is already declared **replaces** that declaration without
   a word, so choose a new name or update the existing one (§5).
3. **What is the location?** It decides the kind of dependency (§3).

## 2. Make sure PartCAD is available

Resolve a command as `/pc-sys-init` does (`pc`, then `partcad`, then
`python -m partcad_cli.click.command`). If none is found, stop and run
`/pc-sys-setup executable` first.

Pass `--no-ansi` on every run, before the subcommand, and read both streams:
`pc --no-ansi ops deps add ... 2>&1`.

## 3. Add it

```sh
pc --no-ansi ops deps add extlib ../../extlib 2>&1
pc --no-ansi ops deps add metric https://github.com/partcad/partcad-standard-metric-m 2>&1
pc --no-ansi ops deps add pub https://github.com/partcad/partcad-index.git --track main 2>&1
pc --no-ansi ops deps add -P //app other ../other 2>&1      # declared by another package
```

`NAME` may hold letters, digits, `_`, `-`, `.` and `/`. `LOCATION` is read as
one of three things, and nothing else is asked:

- **A URL whose path ends in `.tar.gz` or `.tgz` -- a tarball** (`https://`,
  `http://`, `file://`): `type: tar` with `url:`. A URL ending in another
  archive suffix (`.tar.xz`, `.tar.bz2`, `.zip`, ...) is refused: PartCAD
  unpacks only gzip-compressed tarballs.
- **Any other URL -- a git repository** (`https://`, `ssh://`, `git://`,
  `file://`, or `git@host:org/repo.git`): `type: git`. PartCAD asks the remote
  for the branch (`--track BRANCH`, or the remote's default branch) and writes
  it as `track:`, with the commit at its tip as `revision:`. This needs the
  network; under `--offline`, or when the remote does not answer, nothing is
  added. `--track` on anything but git is refused.
- **Anything else -- a folder**: `type: local` with `path:`, relative to the
  directory of the package declaring it unless it is absolute (a Windows path
  with a drive letter, `C:\pkgs\std`, included). It has to be a PartCAD
  package already -- a directory holding a `partcad.yaml`, or that file -- and
  a path that does not exist or is not a package is refused.

`--rel-path DIR` writes `relPath:` on a git or tar dependency whose package is
in a sub-folder of the repository or archive. On a folder it is refused: name
the sub-folder in the path instead.

```sh
pc --no-ansi ops deps add shapes https://github.com/org/monorepo.git --rel-path cad/shapes 2>&1
```

What `pc ops deps add metric https://github.com/partcad/partcad-standard-metric-m`
wrote:

```yaml
dependencies:
  metric:
    url: https://github.com/partcad/partcad-standard-metric-m
    type: git
    track: main
    revision: 8c4ec4f6c46abcf4c832a7057f219f3549dbb8ce
```

A dependency's scripts run in the sandbox whenever one of its objects is built,
so a repository the user did not name themselves is added only on their word.

Some forms are written by hand, with keys the schema has
(`docs/source/config_package.rst`, "Dependencies" and "External packages"):

- `onlyInRoot: true` -- loaded only while this package is the workspace root,
  and ignored when another package imports this one; how `examples/partcad.yaml`
  declares `pub`.
- `type: external` with `plugin:` (and `subfolder:`) -- a package served by a
  repository plugin declared under `repositories:`.
- `desc:` -- what it is for.

## 4. Fetch it and check it resolves

```sh
pc --no-ansi install 2>&1                      # fetch the dependencies at their pins; prepare every object
pc --no-ansi ops deps list 2>&1                # declared: name, type, pin, location, branch
pc --no-ansi list packages 2>&1                # the new sub-package is listed
pc --no-ansi list parts extlib 2>&1            # what it holds (also assemblies, sketches, ...)
pc --no-ansi info extlib:cube 2>&1             # one object, resolved through the dependency
```

`pc install` builds nothing; it downloads (`fileFrom` files too) and resolves
every reference, so a reference into the new dependency that is misspelt fails
here. `ops deps list` prints the declared ones and, below them, what the package
uses without declaring it -- a name there is a dependency someone forgot.

Then name the new objects where they are needed: `part: extlib:cube` in an ASSY
link, `source: extlib:cube` in an alias. `/pc-des-assy-gen` places them.

## 5. Moving a pin, and removing a dependency

Loading a package never moves a dependency: a git dependency is used at its
`revision:` until someone moves it, and that is a diff in `partcad.yaml`.

```sh
pc --no-ansi ops deps update metric 2>&1    # this package's 'metric', to the tip of its branch
pc --no-ansi ops deps update 2>&1           # every tracked dependency of this package
pc --no-ansi ops deps update --all 2>&1     # of every package in the workspace (also `pc update`)
pc --no-ansi ops deps remove metric 2>&1    # take it out, naming what still uses it
```

`update` rewrites `revision:` and fetches those dependencies again -- them
alone: what they import stays as it was downloaded. `-r` fetches everything
below them again too, which with `--all` is the whole tree (all of `//pub`, if
the workspace imports it), so ask for it only when the user wants that. Run
`update` when the user wants the newer code, show them the diff, and
`pc install` to check it still resolves. A
dependency without `track:` has nowhere to write a pin -- add `track:` to it.
`--force-update` builds against the branch tips once without writing anything,
which is for trying, not for keeping. `pc update` is the same as
`pc ops deps update --all`; `pc upgrade`, which replaces PartCAD itself, is
`/pc-sys-healthcheck`. `remove` works on a broken dependency too -- one whose
folder has moved, say -- which is how it is taken back.

## 6. Show it in the IDE

In an IDE -- `TERM_PROGRAM` is `vscode`, or `pc --no-ansi ide state` answers
rather than saying no IDE is running -- open an object that uses the new
dependency on its Dependencies tab, which lists what it names and places:

```sh
pc --no-ansi ide view --operations-dependencies <object> 2>&1
```

The package's own list of dependencies (with Add, Update and Remove) is that
tab with the package selected in the Explorer; `pc ide view` cannot open it,
since it needs an object. Elsewhere, the `ops deps list` output is the view.

## 7. Report

Say what was declared, in which package, of which type, and for git the branch
and commit it is pinned to; what `pc install` fetched, and one object resolved
through it. Name anything refused (offline, an unreachable remote) with the
error verbatim, and anything left for the user to decide -- a pin to move, a
repository to trust.
