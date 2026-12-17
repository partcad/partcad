---
name: pc-ops-impact
description: Find what a change to a PartCAD object reaches - before the change, what uses the object (`pc ops used-by`); after it, what changed and what everything that uses it now risks (`pc ops impact` with --staged, --unstaged, --since or --from/--to, measured with --measure and tested with --test), compared with `pc ops rev status` and `pc ops rev diff` - then re-test what it reaches and, only on the user's word, stage it and make a revision with `pc ops rev new`. Use for /pc-ops-impact or when the user asks what uses a part, what a change breaks, what else needs re-testing or re-rendering, whether it is safe to change or remove an object, or to review a change before committing it. To add or update a dependency use /pc-ops-deps-add; to judge one object against its requirements use /pc-qual-test.
metadata:
  partcad: 0.10.107
---

# pc-ops-impact
Say what a change to an object reaches, and make sure everything it reaches
still does its job. `$ARGUMENTS` names the object (or nothing, for the whole
package) and, after the fact, which change.

An object is rarely used only where it was written. A bolt is placed by six
assemblies, an interface is implemented by twenty parts, a package is pinned by
another repository. A change that is right for the object in front of you can
break any of those, and nothing in the object's own file says so. Ask before
the change, when it is cheap to change course, and again after it, against
what actually changed.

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

## 1. Work out the case

- **Before a change**: what uses the object, so the user can decide whether and
  how to change it (§3).
- **After a change**: what changed, and what it reached (§4, §5).
- **Which change**: everything not committed (the default), what is staged
  (`--staged`), what is not staged yet (`--unstaged`), everything since a
  revision (`--since <rev>`), or any two states (`--from`, `--to`: a commit, a
  tag, a branch, `HEAD~1`, `STAGED` or `WORKTREE`). The package has to be in a
  git repository for there to be anything to compare against.

## 2. Make sure PartCAD is available

Resolve a command as `/pc-sys-init` does (`pc`, then `partcad`, then
`python -m partcad_cli.click.command`). If none is found, stop and run
`/pc-sys-setup executable` first. Pass `--no-ansi` and read both streams
(`2>&1`). Ask once whether an IDE is watching: `TERM_PROGRAM` is `vscode`, or
`pc --no-ansi ide state > /dev/null` answers rather than saying that no PartCAD
IDE is running.

## 3. Before the change: what uses it

```sh
pc --no-ansi ops used-by --load <object> 2>&1
pc --no-ansi ops used-by --load <object> --json 2>/dev/null   # objects[].{object, kind, count, how}
pc --no-ansi ops used-by -P <package> 2>&1                    # a package: who declares it, at which pin
```

Only what PartCAD has loaded is looked at; `--load` loads every package of the
workspace first, so pass it. Each user is listed with how it uses the object
(`placed`, `source (alias)`, `implements`, `sketch`, ...) and how many times.

**An assembly read from an ASSY file counts as a user only once it has been
built**: before that, neither `used-by` nor `impact` sees what its links place,
even with `--load`. So build the assemblies of the package first, or search
them, before saying nothing uses the object:

```sh
pc --no-ansi list all 2>&1                         # the assemblies there are
pc --no-ansi info -a <assembly> > /dev/null 2>&1   # builds it, for the running daemon
grep -rn '<object>' --include='*.assy' .           # or read the links directly
```

A package of another repository that pins this one to a commit is listed apart:
the change does not reach it until it moves its pin.

Tell the user what will be reached and how, before anything is edited. Removing
an object, removing a parameter, renaming a port or an interface that something
mates with are the changes that break a user outright.

## 4. After the change: what changed

```sh
pc --no-ansi ops rev status 2>&1               # what of the package is staged, what is not, and what else
pc --no-ansi ops rev diff <object> 2>&1        # what the object means now, against HEAD, as a unified diff
pc --no-ansi ops rev diff --staged 2>&1        # what a revision would be made of
```

`rev diff` compares the object written out as PartCAD reads it (rendered,
defaults left out), so a reformatted line is no difference and a change to a
file it is built from is one. It takes the same state options as `impact`,
`-U <n>` for context lines, `--exit-code` (1 when something changed) and
`--json`; `-p name=value` for an object's parameter.

## 5. After the change: what it reached

```sh
pc --no-ansi ops impact --load 2>&1                       # every change not committed, the whole package
pc --no-ansi ops impact --load <object> 2>&1              # only that object's change
pc --no-ansi ops impact --staged --load 2>&1              # what is staged
pc --no-ansi ops impact --since v1.2 --load 2>&1          # everything since a tag
pc --no-ansi ops impact --load --measure --test --json 2>/dev/null
```

Each object reached is one row, reached as `changed` or `via` the objects in
between, with findings by severity:

- **breaking**: an object or a parameter removed while something uses it, a
  reference that no longer resolves, a port removed while mated. Fix it or tell
  the user; do not carry on past it.
- **changed**: a shape that moved. `--measure` builds both states and says by how
  much (volume and mass).
- **verify**: requirements and qualification tests to run again, drawings now
  out of date. `--test` runs the tests.
- **info**: nothing but prose changed.

Read `--measure` and `--test` from `--json`: the text output does not print
what they found. In the JSON, each entry of `affects` has `findings`, each with
`severity`, `summary`, and `measured` (`volume`, `mass`: `reference`,
`current`, `percent`) or `tested` (`passed`, `failed`: the names of the checks
that failed). `--exit-code` exits 1 when anything reached is breaking, and only
then: a failed test does not change it.

## 6. Re-test what it reached

`--test` only runs the tests of a reached object whose shape changed and which
declares requirements or `qual:` tests. So test every object the impact listed
yourself:

```sh
pc --no-ansi qual test <reached object> 2>&1          # -a, -S, -s for an assembly, a scene, a sketch
```

A failure there is the change's finding. Report it with the object and the
check; whether the change or the user of it should give way is the user's
decision. Drawings and exports made from a reached object are re-made with
`/pc-des-render` and `/pc-des-export`; checked-in ones show up in `git status`
afterwards.

## 7. Make it a revision, only when asked

Staging and committing change the user's repository, so do them only when the
user says so, for exactly what they named:

```sh
pc --no-ansi ops rev stage <object> 2>&1            # its files and only its lines of partcad.yaml
pc --no-ansi ops rev new -m "Thicker flange" <object> 2>&1
```

`rev new` commits what is staged once lint and the qualification tests of it
pass, and refuses otherwise. It asks before committing anything else that is
staged and while changes of the object are left unstaged; do not answer those
for the user with `--include-others` or `-y`, and never pass `--skip-checks`
unless they asked for it by name. It does not push: a push leaves the machine
and is the user's to ask for. `pc --no-ansi ops rev list <object> 2>&1` shows the result.

## 8. Show it in the IDE

```sh
pc --no-ansi ide view --operations-used-by <object> 2>&1
pc --no-ansi ide view --operations-impact <object> 2>&1
```

The tabs have **Load workspace**, **Measure** and **Test** buttons for the same
options; the Revisions tab (`--operations-revisions`) stages and commits.

## 9. Report

What was compared (the two states); each object reached, how, and its findings;
what was measured and tested, with the numbers; every breaking finding first;
what was re-tested and re-rendered; and anything left for the user to decide.
Say whether ASSY assemblies were built or searched, since an unbuilt one is
invisible to these commands.
