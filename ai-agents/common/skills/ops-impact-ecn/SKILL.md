---
name: ops-impact-ecn
description: Write up a design change of a PartCAD package as a draft engineering change notice for the people who did not make it - purchasing, quality, the shop floor, suppliers - from what `pc ops impact` finds since a revision (what changed, what it reaches, breaking findings, how far each shape moved, which tests fail), adding the reason from the commits, how each affected assembly's bill of materials changed, which drawings, files, requests for quotation and instructions it makes out of date, and which suppliers and people it touches, as `ecn.md`, a BOM delta CSV and a manifest. Use for /pc:ops-impact-ecn, or when the user asks for an ECN, ECO or ECR, a change notice, what to tell suppliers or the shop about a change, or what changed since a release or since an RFQ was sent - including when a quality or supply-chain skill of another plugin, such as Claude for Manufacturing, needs the engineering side of a change. It leaves the disposition and the effectivity to a person. To find what a change reaches while making it use /pc:ops-impact.
---

# pc:ops-impact-ecn
Turn a change into the notice everybody downstream of it reads. `$ARGUMENTS`
names the revision the change is measured from and, optionally, the objects
it is about (otherwise the whole package), and where to write.

`/pc:ops-impact` is how the person making a change finds out what it reaches.
This is how everybody else finds out: a notice is read by people who did not
make the change, and each of them asks one question -- *does this affect me?*
So it names every affected thing, not just the part that was edited, and every
claim in it comes from a command that can be run again. What it does not do is
decide. Whether parts already made or on order are used as they are, reworked
or scrapped (the **disposition**), and from which unit, lot or date the change
applies (the **effectivity**), are a person's decisions, and the notice leaves
them blank.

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

## 1. Settle what is compared

- **From**: the revision the notice is about change since -- a release tag, the
  tag a request for quotation went out from (`rfq/<object>/<date>`, if
  `/pc:manuf-buy-rfq` suggested one), a commit or a branch. If it was not said,
  list the candidates and ask:

  ```sh
  git -C <package dir> tag --sort=-creatordate | head
  pc --no-ansi ops rev list 2>&1                 # the revisions of the package, newest first
  ```

- **To**: by default the files on disk (`WORKTREE`), which includes what is not
  committed; `HEAD` for what is committed only, or `STAGED`. Say in the notice
  which, and whether anything was uncommitted (`pc ops rev status`).
- **The destination**: as `/pc:manuf-buy-rfq` §1, defaulting to
  `./out/ecn/<package>-<from>-<YYYY-MM-DD>/`.

Everything on the *after* side of the notice is of that one state, `<to>`, or
the pictures, bills of materials, tests and hashes would describe something
other than the change the impact was worked out for. So every object below is
named at it -- `<package>@<to>:<object>` -- and, where `<to>` is `WORKTREE`, by
its plain name, which is the same files (except for a bill of materials, §4). A
command that refuses an object named at a state is a check that was not run
against that state: say so under *Not checked*, and never run it on the plain
name instead. That is for objects of the subject's own repository. An object of
another repository is as `ops impact` loaded it -- its `states` in
`impact.json` say so -- and has no `<to>` of its own: name it by its plain name,
as the impact did, and say in the notice that it was taken as loaded.

Resolve `pc` as `/pc:sys-init` does, pass `--no-ansi`, and read both streams.
Without a shell, the MCP server's `ops_impact`, `ops_rev_diff`, `ops_rev_list`,
`ops_used_by`, `bom`, `qual_test` and `design_render` tools do what the commands
below do.

## 2. What the change reaches

Run the analysis `/pc:ops-impact` §5 describes, over the two states, with
everything it can measure and test:

```sh
mkdir -p <destination>
pc --no-ansi ops impact --since <from> --load --measure --test --json 2>/dev/null > <destination>/impact.json             # <to> is WORKTREE
pc --no-ansi ops impact --from <from> --to <to> --load --measure --test --json 2>/dev/null > <destination>/impact.json   # HEAD or STAGED
```

First build or search the package's ASSY assemblies, as `/pc:ops-impact` §3
says: one that has not been built is invisible to `ops impact`, and the notice
would leave out exactly the products the change reaches.

From the JSON:

- `changed`: each object the change touched, `how` (`added`, `removed`,
  `declaration`, `source`), and whether its `geometry` or only its `prose` did.
- `affects`: each object reached, `reached` as `changed` or `via` the objects in
  between, with its `users` and its `findings`, each with a `severity`
  (`breaking`, `changed`, `verify`, `info`) and a `summary`; `measured` (volume
  and mass, `reference`, `current`, `percent`) where it moved; `tested`
  (`passed`, `failed`) where tests ran.
- `affected_by`: what the subject uses that changed. A dependency whose pin
  moved shows here.

Then, for the words of the notice:

```sh
pc --no-ansi ops rev diff --from <from> --to <to> <object> 2>&1   # what each changed object means at <to>, against then
git -C <package dir> log --format='%h %ad %an %s' --date=short <from>..HEAD -- .
pc --no-ansi comment list --json <object> 2>/dev/null       # review threads on it, if any
```

The commit messages are the reason for the change: quote them, and do not
paraphrase them into a reason they do not give. A review thread that asked for
the change is worth naming.

**The products**: follow each reached object's `users` upward until nothing
uses it (`pc --no-ansi ops used-by --load --json <object>` asks again for one).
Those at the top are the products the notice is about. A package of another
repository that pins this one is listed apart: the change does not reach it
until it moves its pin, and it is not tested here.

## 3. Pictures

A reader checks a picture faster than a table. Render each changed object at
both states, into directories of their own, since both files are named after
the object:

```sh
mkdir -p <destination>/views/before <destination>/views/after
pc --no-ansi design render -t png --view iso -O <destination>/views/before <package>@<from>:<object> 2>&1
pc --no-ansi design render -t png --view iso -O <destination>/views/after <package>@<to>:<object> 2>&1
```

For a part whose shape moved by more than its tolerance allows, `pc compare
--json --surface-distance 1 <package>@<from>:<part> <package>@<to>:<part>` says
where and by how much, point by point, beyond the volume and mass `--measure`
gave.

## 4. What it does to each bill of materials

For each product and each affected assembly someone orders or builds:

```sh
pc --no-ansi bom --json <package>@<from>:<assembly> 2>/dev/null > before.json
pc --no-ansi bom --json <package>@<to>:<assembly> 2>/dev/null > after.json      # @WORKTREE too, here
```

Name the *after* side at its state even when it is `WORKTREE`: that is what
makes the two comparable. Build vs Buy choices (`/pc:manuf-bvb`) are saved under
an object's plain name, so an assembly named at any state is listed with
nothing chosen -- every line that can be both bought and built, bought -- on
both sides alike, and a difference between the two is a difference in the
design. Compare them line by line by `name`, after dropping the `@<state or
commit id>` an item of this package may carry. A line is **added**,
**removed**, **quantity** changed (`count`), **source** changed (`vendor`,
`sku`, `count_per_sku`), or unchanged; only the first four go into
`bom-delta.csv`.

What the user will actually procure differs from that where they chose to build
a line: `pc --no-ansi manuf bvb --json <assembly>` lists those (`choice`
`build` on a line that is not `fixed`). At a state such a line is bought whole
on both sides, so a change inside it -- a quantity of a sub-assembly's parts, a
part's stock -- makes no delta above. Compare each one's own bill of materials
at both states, and the same again for any line the user builds inside it:

```sh
pc --no-ansi bom --json <package>@<from>:<built line> 2>/dev/null
pc --no-ansi bom --json <package>@<to>:<built line> 2>/dev/null
```

Report each delta under the line it belongs to, as what the shop procures for
it, and keep it out of the assembly's own delta. A built line one of whose two
bills of materials cannot be had is an unresolved delta: say so.

## 5. Does it all still pass

`--test` ran the tests of each reached object whose shape changed and that
declares requirements or `qual:` tests. As `/pc:ops-impact` §6 says, test the
rest of what was reached too:

```sh
pc --no-ansi qual test <package>@<to>:<reached object> 2>&1         # the plain name when <to> is WORKTREE
pc --no-ansi req list --json --verify <package>@<to>:<reached object> 2>/dev/null
```

Read each verdict from the exit status, not from the log: a check can fail
without logging an error, and a run that did not pass exits non-zero and ends
with `Qualification failed: <the checks>`. A warning is a finding, not a
failure. Report failures verbatim, and a breaking
finding of `ops impact` the same way: a change that breaks something or fails a
test is not one to release, and the notice says so first. A requirement whose
features are prose is judged by `/pc:qual-test`; name those and suggest it. A
run on the plain name or at `@WORKTREE` rewrites the package's qualification
receipt; leave it for the user to commit. A run on an object named at a commit,
`HEAD` or `STAGED` writes none.

## 6. What is out of date, and who is told

- **Files**: the drawings, STEP files and meshes of each changed object, and the
  assembly instructions of each affected assembly. A folder written by
  `/pc:manuf-buy-rfq` or `/pc:manuf-cost` from the old state is out of date when a
  hash in its `manifest.json` differs from what `pc --no-ansi ops hash
  <package>@<to>:<line>` prints, or when that command answers that the package
  declares no such object because the line was removed: name the folder, and
  the lines that moved or were removed.
- **Suppliers**: the `vendor` of each bought line added, removed or changed, and
  whoever makes each changed part that is made outside -- which PartCAD does not
  know, so leave it for the user rather than guessing.
- **People**: whoever builds each affected assembly (its instructions changed)
  and whoever inspects each changed part (what it is measured against changed).

## 7. Write the files

```
<destination>/
  ecn.md            the draft change notice
  bom-delta.csv     one row per changed line of each bill of materials
  impact.json       what `pc ops impact` answered, as it answered
  manifest.json     where every figure came from
  views/            before/ and after/ of each changed object
```

### `bom-delta.csv`

```
assembly,item,change,count_before,count_after,vendor_before,vendor_after,sku_before,sku_after,count_per_sku_before,count_per_sku_after,description
```

`change` is `added`, `removed`, `quantity` or `source`.

### `ecn.md`

As headings, in this order:

1. **Change**: the number left blank for the user's own system, a title, the
   package, the two states compared (as given and as commit ids), whether
   uncommitted changes are included, the date.
2. **Reason**: the commit messages, quoted, and any review thread that asked
   for it.
3. **Verdict**: breaking findings and failed tests first, verbatim; or that
   there are none.
4. **Changed objects**: each with how it changed, and for a shape the volume
   and mass before and after.
5. **Affected**: every product and assembly reached, how, and through what.
6. **Bill of materials**: the delta per assembly, in words and as a table, with
   any line that differs only by a Build vs Buy choice said to.
7. **Out of date** and **to notify**: §6.
8. **Not checked**: packages of other repositories, prose requirements left to
   `/pc:qual-test`, assemblies that could not be built, anything a command
   could not answer.
9. **Disposition** and **effectivity**: blank, for a person -- *use as is*,
   *rework* or *scrap* for each changed part already made or on order, and the
   unit, lot or date the change applies from.

### `manifest.json`

The shape `/pc:manuf-buy-rfq` §6 gives, with `"kind": "ops-impact-ecn"`, the two
states, the hash at `<to>` of each changed object, and every command whose output a
figure in `ecn.md` came from.

## 8. Report

Lead with the verdict -- breaking findings and failed tests -- then how many
objects changed and how many products that reaches, the bill-of-materials lines
that changed, what is out of date, and what is left for a person to decide.
Name the files. Nothing has been staged or committed.
