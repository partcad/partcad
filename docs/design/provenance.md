# Provenance - who changed it, why, who qualified it and who released it: design

This is the design record for what Operations says about the people behind an object or a package: who changed it and
why, who ran the checks on it, who signed it off, and who released it as which version. Nothing of it is built. How to
*use* it will be the user documentation's job (`docs/source/digital_thread/lifecycle/operations.rst`,
`qualification.rst`, `change_management.rst`); this file is for whoever builds it.

Status words, as in [`cmf.md`](cmf.md): **built** is on `devel`; **decided** is agreed and not built yet; **proposed**
is not agreed; **open** is not decided at all.

Compatibility with PartCAD releases before this one is not a goal of it: every file format below may change what an
older release wrote or read.

## Contents

1. [Goal](#1-goal)
2. [What there is today](#2-what-there-is-today)
3. [Where each answer comes from](#3-where-each-answer-comes-from)
4. [Who changed it, and why](#4-who-changed-it-and-why)
5. [What the receipts cover](#5-what-the-receipts-cover)
6. [Sign-offs](#6-sign-offs)
7. [Versions and releases](#7-versions-and-releases)
8. [Packages nested in one repository](#8-packages-nested-in-one-repository)
9. [A versioned dependency](#9-a-versioned-dependency)
10. [What `pc init` installs](#10-what-pc-init-installs)
11. [Surfaces](#11-surfaces)
12. [Specifications](#12-specifications)
13. [Decisions, and what was turned down](#13-decisions-and-what-was-turned-down)
14. [Roadmap](#14-roadmap)
15. [Open questions and known issues](#15-open-questions-and-known-issues)

## 1. Goal

Operations answers four questions of a subject at a state: Revisions, Dependencies, Used By and Impact. None of them
says much about people. This adds the fifth question, asked of an object or of a package alike:

> Who changed it, why, who checked it, who approved it, and who released it as what?

Every answer has to be bound to something that cannot drift: a **git commit id**, an **object hash**, or a **package
version**. Nothing is to be stored that git already records, and nothing is read from a forge (GitHub, GitLab): a
project decides for itself whether it wants sign-offs and versions at all, and the public index wants neither.

## 2. What there is today

**Built.**

- A revision row is `{sha, short, summary, author, time}` (`package_versions.revisions`): the first line of the message,
  the author's name and the commit time, read along the first-parent line and shown as a flat list. The body of the
  message, the email, the committer, co-authors, trailers, signatures and tags are not read.
- The qualification receipt, `partcad-qual.yaml` (`qual/receipt.py`), records what each sketch, interface, part,
  assembly and scene is (its hash) and the verdict of each check with the hash of that check. Software has no entry.
  It holds no person, no time and no PartCAD version. Checks run on an object at its default parameters.
- Requirements are declared by a part, an assembly, a scene, a sketch, software and a package
  (`requirements.REQUIRED_OF`); an interface declares none. `requirements:` is outside an object's hash.
- A new revision is signed with the **client's** git identity (`partcad_utils.git_identity`, and its TypeScript twin in
  `ide/vscode/src/viewer/operations.ts`), never the daemon's. A comment is signed the same way.
- A release is a convention: `main` moves by fast-forward from `devel`. A fast-forward leaves nothing in git that says
  who did it. A package has no version. A `git` dependency is pinned to a commit with `revision:`.
- `partcad:` is a version *expression*: which PartCAD releases can read the package. Nothing says which one it was
  qualified with.
- `pc init` installs a git pre-commit hook that runs `pc qual test --pre-commit` (`pre_commit_hook.py`), as a block
  between two marker lines. It writes no `.gitattributes`.

## 3. Where each answer comes from

| Question | Source | Bound to |
| --- | --- | --- |
| Who changed it | the commit: author, committer, `Co-authored-by`, `.mailmap`, signature | commit id |
| Why | the commit's message and trailers; the comment threads and requirements it touched; the verdicts it moved | commit id |
| Who qualified it | `by`, `date` and `partcad` on each line of the qualification receipt | object hash and test hash |
| Who signed it off | `partcad-signoff.yaml`, a log | commit id and object hash |
| Who released it | the commit that set `version:` in `partcad.yaml`; the tagger, where it is tagged | commit id and version |

## 4. Who changed it, and why

**Proposed**, except 4.5, which is **decided**. All of it is read from git where the repository is, by the daemon,
with no change to any file format.

### 4.1 What a revision says

A row of `ops.rev.list` becomes:

```json
{"sha": "5e21...", "short": "5e216112", "summary": "Thicker flange", "time": 1798627861,
 "author": {"name": "Ada Lovelace", "email": "ada@example.com"},
 "committer": {"name": "Charles Babbage", "email": "charles@example.com"},
 "coAuthors": [{"name": "...", "email": "..."}],
 "signature": "none | present | good | bad",
 "version": "1.2.0+3", "refs": ["devel", "origin/main", "v1.2.0"], "signedOff": ["design"], "verdict": "passed",
 "how": ["declaration"]}
```

- `committer` is there only when it differs from the author: a change somebody else landed.
- Identities go through the repository's `.mailmap`, so one person is one person.
- `signature` is `present` where git on that machine has no key to check it with. pygit2 reads a signature and does
  not verify one, so `good` and `bad` come from `git verify-commit` and are left out where it cannot say.
- `version` is the package's at that commit (section 7.2), `signedOff` the roles whose log names that commit
  (section 6), `verdict` the object's or the package's as the receipt committed there records it. All three are blob
  reads at the commit: nothing is loaded.

### 4.2 One revision in full: `ops.rev.show`

The row above, and:

- **the whole message**, its trailers apart (`Refs:`, `Fixes:`, `Reviewed-by:`, `Signed-off-by:`, and the ones
  section 4.4 writes);
- **the comment threads** the revision added to or answered, and **the requirements** it added, changed or removed,
  read off the comparison `ops.rev.diff` already makes;
- **the verdicts it moved**: the receipt at the commit against the receipt at its parent (`manufacturability: failed →
  passed`), each with who recorded it;
- **the sign-offs made of it** and **the versions that contain it**.

### 4.3 Who last changed each thing: `ops.rev.blame`

For an object: each field of its declaration, and each range of lines of each file it is built from, with the revision
that last changed it.

- The declaration is judged **by field, as `pc copy` writes it**, not by line: a reformatted line or a moved comment is
  nobody's change. `revisions._how_at` already loads the object at a commit and at its parent to say *how* it changed;
  it is extended to say *which fields*, and that is cached by commit as `how` is.
- Source files are blamed by line (libgit2), collapsed into ranges.
- For a package: each object with the revision that last changed it, which is the first row of each object's history.

### 4.4 Saying why when the revision is made

`ops.rev.new` takes, beside the message: `why` (prose, which becomes the body), `refs` (free strings: an engineering
change number, an issue), `answers` (comment threads of the staged objects, by their first comment), and `co_authors`.
All but the prose are written as git trailers, which every git tool reads and a rebase keeps:

```
Thicker flange

The 2 mm flange cracked at 5 kg in the drop test.

Refs: ECN-0042
Answers: bracket face:12 (Ada Lovelace, 2026-11-19 14:31:01 UTC)
Co-authored-by: Charles Babbage <charles@example.com>
```

The trailer names are one list in `partcad_utils`, since the daemon writes them and every reader parses them.

### 4.5 The revisions as a tree

The list of revisions is drawn as a tree, with the lines of the history in its margin, as git tools draw one.

- **What is in it.** The revisions of the subject that `HEAD` descends from, through any parent and not the first
  alone, with the merges that join them; and the commits a sign-off or a tag of the package names that `HEAD` does
  *not* descend from -- what a squashed or rebased merge leaves behind. "All branches" adds what the other local and
  remote branches have. History is simplified as `git log -- <path>` simplifies it: a commit that changed nothing of
  the subject is passed over, and its line is drawn through.
- **What a row carries, beside section 4.1**: `parents`, the rows it is joined to; `lane`, the column its dot is in;
  `through`, the lanes that pass it; `release`, whether it is on the first-parent line, which is the one versions are
  counted along and is drawn apart; `orphan`, that `HEAD` does not descend from it.
- **An orphan says where it stands.** A sign-off of a commit that is in no history any more still stands wherever the
  object's hash is the one it signed. The row of the orphan carries `standsAt`, the first revision on `HEAD`'s line
  where the receipt records that hash, and the tree draws a dashed line between the two: signed there, stands here. A
  commit the repository no longer has is a row with no place in the tree, under the revision that introduced the
  entry that names it.
- **The daemon lays it out.** Lanes are worked out in Python and sent with the rows; the webview draws them and the
  command prints them (`pc ops rev list --graph`). A page ends with the lanes that are open, which the next one goes
  on from.
- **What does not change.** A version is still the commit on the first-parent line that set it, and `+N` is still
  counted along that line (sections 7 and 8).

## 5. What the receipts cover

**Decided.**

### 5.1 Every kind of object

Software and interfaces are treated as every other object is, in both files:

- **Software has an entry in the qualification receipt** (`_RECORDED_KINDS`), at its hash
  (`object_hash.of_declaration`), and checks of its own to begin with: that its file is there, that it is not empty,
  and that it is the file the declaration's hash says it is.
- **An interface declares requirements** (`requirements.REQUIRED_OF`), sign-offs among them.
- **The `signoff` check applies to all six kinds** (section 6.3).

### 5.2 Every parameter value, or none

A verdict and a sign-off are about an object, and an object with parameters is every value they may take. So a check
runs on every instance the declaration says to test, and **a receipt has one entry per object and none per instance**.
A run of one instance (`pc qual test 'bolt;length=10'`) reports and records nothing.

The values of one parameter that are tested, by the first of these its declaration has:

| The parameter declares | Values tested |
| --- | --- |
| `valuesToTest: [...]` | those, and the default |
| `stepToTest: <step>` | the default, and every step from it both ways as far as `min` and `max`, which are tested too |
| `min` or `max` | the default, and each of the two it declares |
| none of these | the default |

```yaml
parameters:
  length: {type: int, default: 20, min: 10, max: 50}            # 20, 10, 50
  width:  {type: float, default: 4, min: 2, max: 8, stepToTest: 2}   # 4, 2, 6, 8
  grade:  {type: string, default: "8.8", enum: ["8.8", "10.9"], valuesToTest: ["10.9"]}   # 8.8, 10.9
```

- **The instances tested are every combination** of those values: 3 x 4 x 2 = 24 above. How many is known from the
  declaration, without building anything, and every command that runs them says it first.
- **`stepToTest` needs both `min` and `max`**, and is refused without them; neither `valuesToTest` nor `stepToTest` may
  name a value the parameter cannot take.
- **The object's hash, in both receipts, is the hash of the hashes of those instances**, in a fixed order. An object
  without parameters has one instance, and its hash is what it was. So a range made wider, a value added to test, or a
  change to any instance moves the hash, and with it every verdict and every sign-off. `pc ops hash bracket` prints
  it; `pc ops hash 'bracket;length=10'` prints the instance's, which is what the cache is kept under.
- **A verdict is the worst of the instances'**, and a line that is not `passed` says at which:

  ```yaml
  bracket:
    kind: part
    hash: 9f2c...
    instances: 24
    tests:
      printability: {verdict: failed, version: 1, hash: 2b64..., at: [length=50;width=2;grade=10.9], by: ..., date: ..., partcad: ...}
  ```

- **An instance that cannot be made** makes the object `not-made`, as one object that cannot be made does today.

### 5.3 Who, when, and with which PartCAD

Every verdict line gains who recorded it, when, and the PartCAD that did:

```yaml
tests:
  cad: {verdict: passed, version: 1, hash: 77e0..., by: Ada Lovelace <ada@example.com>, date: 2026-12-30 14:02:10 UTC, partcad: 0.10.170}
```

- **The three are ephemeral, and are rewritten if and only if something that is not ephemeral changed**: the line's
  `verdict`, `version`, `plugin`, `printer`, `hash` or `at`, or the object's own `hash`. A run that finds nothing new
  still leaves the file exactly as it was, which the pre-commit hook relies on.
- `by` is the client's git identity, sent with every request that can write a receipt (`qual.run`, `qual.report` with
  `verify`, `requirements.check` with `verify`, `qual.simulate`, `ops.rev.new`'s checks), as `author` is sent today.
  Where git names nobody, the line has no `by`.
- `date` is written as a comment's is (`partcad_utils.comments.DATE_FORMAT`). `partcad` is the version `pc version`
  prints.
- **`by` is who recorded the verdict, not who computed it.** A verdict replayed from a cache somebody else filled is
  recorded by whoever ran the command that wrote the line.

### 5.4 The PartCAD a package is qualified with: `partcadVersion:`

An object's hash covers the code that builds it, so another PartCAD release may move the hash of an object nobody
touched, and a verdict and a sign-off stand only while the hash does. That is not prevented. It is made a change
somebody makes on purpose, in a commit that says so.

```yaml
partcad: ">=0.10.150"        # which PartCAD can read the package, as today
partcadVersion: 0.10.170     # the one it is qualified, signed off and released with
```

- **`partcadVersion:` is one exact version**, a new top-level key. It has to satisfy `partcad:`.
- **A package that says none is warned about** whenever something of it is signed off or released: the next PartCAD
  upgrade may void the signature, and nothing in the history will say why.
- **A package that says one is written to by that PartCAD alone.** Another release can read it and build it; a
  qualification run with it writes no receipt and says so, and a sign-off or a release with it is refused
  (`partcad-mismatch`). So moving to a new PartCAD takes changing the key: a one-line commit in the history, after
  which the checks are run again and the sign-offs made again.
- **Both receipts record the PartCAD that wrote each line** (section 5.3, section 6.2), whatever the key says.

## 6. Sign-offs

**Decided.**

### 6.1 The requirement

A sign-off is a requirement, declared in `requirements:` beside the features and the physical properties:

```yaml
requirements:                      # on the package: shorthand for every object of it
  signoffs:
    quality: {}
parts:
  bracket:
    requirements:
      signoffs:
        design: {by: [ada@example.com, charles@example.com]}
  jig:
    requirements:
      signoffs:
        quality: false             # not required of this one
```

- **A role is an arbitrary string**, listed explicitly. `signoffs: [design, quality]` is the short form.
- **`by:` is optional**: who may sign, by email. Without it anybody may.
- **A role on the package is shorthand**: it is added to every object of the package, of every kind. An object's own
  definition of the same role replaces it, and `false` removes it there. There is no sign-off of a package as a whole.
- **Declaring a role moves no hash**, since `requirements:` is outside an object's. What it moves is the hash of the
  `signoff` check (section 6.3).

### 6.2 The log: `partcad-signoff.yaml`

Beside `partcad.yaml`: a list, one entry a line, each added at the end.

```yaml
- {object: bracket, role: design, revision: 0c77a1e4b2f0..., hash: 1d07..., by: Ada Lovelace <ada@example.com>, date: 2026-11-01 16:20:45 UTC, partcad: 0.10.168}
- {object: bracket, role: design, revision: 5e2161123918..., hash: 9f2c..., by: Ada Lovelace <ada@example.com>, date: 2026-12-30 14:31:01 UTC, partcad: 0.10.170, note: Flange OK for 5 kg}
- {object: bracket, role: quality, revision: 5e2161123918..., hash: 9f2c..., by: Grace Hopper <grace@example.com>, date: 2026-12-30 15:02:44 UTC, partcad: 0.10.170}
```

- **A sign-off is always of a commit.** It is refused while the object has uncommitted changes, and `revision` is
  `HEAD`: what was reviewed. `hash` is what the object was there, every instance of it (section 5.2).
- **It stands wherever the object's hash is the same**, so a later commit that changed something else does not void
  it, and one that changed the object, or anything it is made of, does.
- **Every revision ever signed stays in the log**, for every role. Nothing is rewritten: taking a sign-off back is an
  entry with `revoked: true`, and the newest entry of a hash by a person decides. Entries are read in the order of
  their dates and the same entry twice is read once, so the order of the lines means nothing.
- **A line is whole by itself**, which is what lets git merge two branches that each signed something by keeping both
  lines (section 10). A layout nested by object and role would have merged into a file with a key twice.
- **The file exists only where a sign-off is required.** A role nothing requires is refused, so a package with no such
  requirement never gets the file. It does not name its package: it is the one beside it.
- **The version is not stored.** It is read from the commit: "signed at `5e216112` (1.2.0+3), released in 1.3.0".
- **A sign-off is a commit of its own**, made by the command: the log and the receipt line it moves, and nothing else
  ("Sign off design of bracket at 5e216112"). Several objects signed in one command are one commit.

### 6.3 The check: `signoff`

A built-in basic check (`qual/basic/`), applied to an object of any kind where a role is required of it:

```yaml
objects:
  bracket:
    hash: 9f2c...
    tests:
      signoff: {verdict: warned, version: 1, hash: c3d1..., by: ..., date: ..., partcad: ...}
    signoffs:
      design:  {verdict: signed, by: Ada Lovelace <ada@example.com>, revision: 5e2161123918...}
      quality: {verdict: not-signed}
```

- **Its hash is what the verdict turns on**: the roles required, who may sign each, and the entries of the log that
  are of this object's hash. So adding a sign-off moves it, the check is judged again, and the receipt changes: the
  two files always say the same thing.
- **`passed`** when every role is signed; **`warned`** when one is not; **`failed`** when the newest signer of a role
  is not among those who may sign it. Not signed is a warning because work has to be committed before it can be
  reviewed, and the pre-commit hook stops a commit on a failure. The release is what requires a pass (section 7.3).
- **`signoffs:`**, beside `features:`, is each role as the check found it, and goes with the check's verdict.
- It builds nothing: an object's hash and two files.

### 6.4 A renamed object keeps its sign-offs

An object that is renamed keeps its old name among its `aliases:`, and a sign-off is looked for under every name the
object has: its own, each of its `aliases:`, and the name of an object of the same package that is an alias of it and
changes nothing about it. The hash decides, as always, so this takes an object's hash not to depend on what it is
called. An entry under a name that is nobody's any more is left where it is, and lint says so.

### 6.5 Who somebody is

A name in a receipt or in the log is what a client's git said. Each is shown with how far it can be trusted, worked
out by the daemon:

- **asserted**: nothing more is known;
- **corroborated**: the commit that introduced the line has the same author;
- **verified**: that commit is signed, and git says the signature is good.

`by:` in a requirement is compared with the asserted email. It keeps an honest mistake out; it is no access control.

**A PartCAD server knows who connected**, and refuses a sign-off, a release or a tag signed as somebody else
(`identity-mismatch`), so that nobody signs as a colleague by accident. `--force` (`force`) signs all the same, and
the entry then also says who was connected (`as:`).

## 7. Versions and releases

**Decided.**

### 7.1 A package has a version

```yaml
version: 1.3.0
```

A new top-level key of `partcad.yaml`: a literal, never a template expression, so that it can be read from a commit
without rendering the file. It is read as a PEP 440 version, which PartCAD already reads `partcad:` with. It is in no
hash -- not the package's, not an object's, not a check's -- so that a release rewrites no receipt and voids no
sign-off.

### 7.2 A release is the commit that set it

- **The release of version V is the commit, on the first-parent line, in which `version:` became V.** Who released it
  is that commit's author, when is its date, why is its message.
- **Every commit has a version**: V at that commit, and `V+N` after it, where N counts the package's own revisions
  since (section 8 says which count). `+N` is PEP 440's local version, so the two compare as they should.
- **The releases of a package are a walk** over the commits that changed its `partcad.yaml`, keeping those where
  `version:` changed, cached by commit id.
- **Nothing else is stored.** There is no release file and no digest to verify.

### 7.3 Making one: `ops.release.new`

`pc ops release new 1.3.0`, or `--major`, `--minor`, `--patch`:

1. **The gate** (`ops.release.check`: also what the tab draws, what the hook of section 10 runs and what CI can ask).
   Refused when:
   - anything of what the release covers is not committed;
   - a qualification run of everything it covers would change a receipt, or leaves a failure in one;
   - the `signoff` check of any object it covers is not `passed`;
   - a versioned package it contains, or uses from the same repository, is not at a release (section 8);
   - the package says a `partcadVersion:` and this PartCAD is another;
   - the version is not higher than the one it replaces.

   Reported, and not refused: a package that says no `partcadVersion:` (section 5.4); a `git` dependency that declares
   a version and is pinned between two releases of it.
2. **The commit.** `version:` is rewritten as `ops.deps.update` rewrites a `revision:` -- one plain line, comments and
   order kept -- and committed alone as "Release 1.3.0", with the client's identity and the reason as the body.
3. **The tag, when asked for** (`--tag`, or `pc ops release tag 1.3.0` later): annotated, by the same identity, at that
   commit. `v1.3.0` for a package at the root of its repository, `<directory>/v1.3.0` for one below it.
4. **Nothing is pushed.** The answer says what to push: the commit to the release branch by fast-forward, as
   `change_management.rst` has it, and the tag.

## 8. Packages nested in one repository

**Decided.** A commit id is the repository's and a version is one package's; a package imported brings everything
below it as its sub-packages; and checking out the commit that released one package fixes every other at whatever
state it was in. Five rules follow.

1. **A package without `version:` belongs to the nearest package above it that has one.** One `version:` at the top
   versions the repository as a whole; an inner package that declares its own is versioned on its own.
2. **A release covers its package and every package below it that has no version of its own**: the gate runs over all
   of them.
3. **A release requires every versioned package it contains, and every one of the same repository it uses, to be at a
   release itself** -- at `+0`. `--recursive` releases those first, innermost first, each in a commit of its own.
   Without this `hardware 2.0.0` could contain `brackets 1.3.0+2`, and nobody released that bracket.
4. **`+N` counts a package's own revisions**: the commits that changed something of what rule 2 says it covers. A
   commit that changed nothing but a versioned package below it is not one, or releasing an inner package would
   un-release the one around it.
5. **`version:` is a literal** (section 7.1), in every one of them.

| | One version at the top | Versions of their own |
| --- | --- | --- |
| A release | one commit, for everything | one commit per package |
| The tip of `main` | a release of everything | a release of the package released last; the others may be mid-change |
| A consumer that says no `version:` | as today | may be given unreleased work |

## 9. A versioned dependency

**Decided.**

```yaml
dependencies:
  hardware:                          # the top package
    type: git
    url: https://github.com/acme/hardware.git
    version: 2.0.0
    revision: 8c1517c6a65e0316...    # written by PartCAD: the commit that set 2.0.0
  corner:                            # an inner package, by itself
    type: git
    url: https://github.com/acme/hardware.git
    relPath: brackets/corner
    version: 1.3.0
    revision: 5e2161123918f9c7...
```

- **`version:` is what was asked for; `revision:` stays the pin** and is all that loading reads.
- **Loading checks one thing**: that the `partcad.yaml` at `relPath` in that commit says that version. A dependency is
  cloned at depth 1, and this needs no more. A mismatch is an error.
- **`ops.deps.add` and `ops.deps.update` turn a version into a commit**: by the tag where there is one, which is one
  request to the remote; otherwise by fetching the history of the branch the dependency tracks, once, and finding the
  commit that set it.
- **`ops.deps.update` moves a versioned dependency from release to release**, never to the tip of its branch; `--to`
  names one. A dependency without `version:` is moved as it is today.
- **`ops.deps.list` says the version** at each pin and how many releases behind it is.
- **`<package>@1.3.0` names the package at that version** wherever a revision is written: a git ref of that name
  first, as today, then the version. A package on a branch of its own (`v2`) has its versions looked for on the branch
  the dependency tracks.
- **A version is exact.** No ranges, no solver: two consumers of two versions get two instances, as two revisions do.

## 10. What `pc init` installs

**Decided.**

- **The pre-commit hook gains the gate.** PartCAD's block of it runs `pc ops release check --pre-commit` after `pc
  qual test --pre-commit`. It does nothing unless what is staged changes a `version:`; then it runs the gate of
  section 7.3 on what is staged, and stops the commit where the gate refuses. So a version edited by hand is held to
  what `pc ops release new` is.
- **The hook asks the same of the sign-off log as of the receipt**: that the index holds it as it is on disk.
- **`.gitattributes` gains a rule**, between marker lines as the hook's block is:

  ```
  partcad-signoff.yaml merge=union
  ```

  Two branches that each added a sign-off then merge into a file with both, with no conflict. `.gitattributes` is
  committed, so every clone has the rule; the hook is per clone, as it is today.
- **The qualification receipt gets no such rule**: it is a state and not a log, and two versions of one line cannot
  both be kept.

## 11. Surfaces

**Proposed.** Each method is one entry of `partcad_utils.ops_views.COMMANDS`, and with it an entry of
`rpc/methods.py`, `rpc/turns.py` and `server_policy.METHOD_ACCESS`, an MCP tool, and a command of the extension
(`OPS_COMMANDS`).

| Method | Command | Role |
| --- | --- | --- |
| `ops.rev.list` (more in each row, `graph`) | `pc ops rev list [--long] [--graph] [--all]` | viewer |
| `ops.rev.show` | `pc ops rev show [REV] [OBJECT]` | viewer |
| `ops.rev.blame` | `pc ops rev blame [OBJECT] [--at STATE]` | viewer |
| `ops.rev.new` (`why`, `refs`, `answers`, `co_authors`) | `pc ops rev new --why --ref --answers --co-author` | editor |
| `ops.signoff.list` | `pc ops signoff list [OBJECT] [--role ROLE]` | viewer |
| `ops.signoff.add` | `pc ops signoff add OBJECT... --role ROLE [--note TEXT] [--force]` | editor |
| `ops.signoff.revoke` | `pc ops signoff revoke OBJECT --role ROLE [--force]` | editor |
| `ops.release.list` | `pc ops release list [OBJECT]` | viewer |
| `ops.release.show` | `pc ops release show VERSION` | viewer |
| `ops.release.check` | `pc ops release check [VERSION] [--pre-commit]` | viewer |
| `ops.release.new` | `pc ops release new VERSION [--recursive] [--tag] [--force]` | editor |
| `ops.release.tag` | `pc ops release tag VERSION [--force]` | editor |
| `ops.deps.add`, `ops.deps.update` (`version`, `to`) | `pc ops deps add --version`, `pc ops deps update --to` | editor |
| `requirements.check`, `requirements.add`, `requirements.remove` (the `signoffs` section) | `pc req list`, `pc req add signoff ROLE [--by EMAIL]` | as today |
| `ops.hash` (an object's, over its instances) | `pc ops hash` | viewer |
| `ops.views` with `summary` | `pc ops summary` | viewer |

- **A write carries who asks**, whole (`author`: a name and an email), read from git on the client. The daemon never
  signs with its own. `--force` is what section 6.5 says, and nothing else.
- **A viewer sees emails.**
- **The MCP tools that write ask the user first**, and the skills say that an agent does not sign off or release on
  its own.
- **`ops.views` gains the view `releases`**, for every kind of subject.
- **`pc qual test` says how many instances it runs** before it runs them, and `pc lint` says of a declaration how many
  its parameters come to.

### In the Digital Thread

Nothing is worked out in TypeScript: the daemon answers rows and lanes, and the host signs writes and formats dates.

- **Revisions.** The list is the tree of section 4.5: the lanes in its margin, the release line apart, orphans joined
  by a dashed line to where they stand, and a switch for all branches. Each row gains the version, a chip for each
  branch and tag at it and for each role signed at it, a mark for a signature, and the verdict. Above the comparison,
  the record of the revision: **Who**, **Why**, **Qualified**, **Signed off**, **Released**. Beside "This change" and
  "Since then", a third mode, **Who**, which is `ops.rev.blame`.
- **New revision.** A **Why** section: the reason, a reference, and the open comment threads of what is staged, to tick
  as answered.
- **Releases**, the fifth view. On top, **UNRELEASED**: the revisions since the last version, the roles not signed
  object by object with **Sign off...**, what the gate still refuses or warns of, and **Release...**. Below, the
  versions, newest first. A version selected says who released it, when and why, who signed each role of each object,
  the verdicts as the receipt committed there has them, what changed since the version before (`ops.rev.diff`,
  `ops.impact`), and which packages pin it. Of an object, it lists the versions that contain the object as it is now.
- **Requirements.** The roles are lines of the tab, with their verdicts, and are added and removed as any requirement,
  for an interface and for software too.
- **The qualification tabs** say of an object with parameters how many instances were run, and at which a check did
  not pass.
- **Dependencies.** A column for the version at each pin, and how many releases behind.

## 12. Specifications

### 12.1 `requirements: signoffs:`

A mapping of role to `{by: [email, ...]}`, to `{}` or nothing for a role anybody may sign, or -- on an object only --
to `false`; or a list of roles. A role is a non-empty string without `:` or line breaks. Allowed of a part, an
assembly, a scene, a sketch, an interface, software and a package.

### 12.2 A parameter's `valuesToTest:` and `stepToTest:`

`valuesToTest` is a list of values the parameter can take. `stepToTest` is a positive number, of an `int` or a `float`
that declares both `min` and `max`; its values are `default + k * step` for every whole `k` that stays within the two,
and the two themselves. A parameter declares one of them or neither. Both are part of the declaration that `pc copy`
writes, and of no instance's hash.

### 12.3 `partcad-signoff.yaml`

A list, one entry a line, in the order written. An entry: `object` (its name when it was signed), `role`, `revision`
(a full commit id), `hash` (the object's, over its instances), `by` (`Name <email>`), `date`, `partcad`, and optionally
`note`, `revoked: true` and `as` (who was connected to a server, where that was somebody else). Written under a lock
per file, as a receipt is. A file that is there and is not laid out so is left as it is, and the command says so.

### 12.4 The qualification receipt

- `_RECORDED_KINDS` gains software. An entry is an object's; none is an instance's.
- An entry gains `instances` (how many were tested, left out for one) and `signoffs:`, of role to `{verdict: signed |
  not-signed | not-authorized, by, revision}`.
- A verdict line gains `at` (the instances it is not `passed` at), then `by`, `date` and `partcad`. `merge` keeps the
  last three of a line whose other keys and whose object's hash are what they were.

### 12.5 `partcad.yaml`

`version:` (section 7.1), `partcadVersion:` (section 5.4), and on a `git` dependency `version:` (section 9).

### 12.6 Why a sign-off or a release is refused

As `ops.rev.new` refuses: a usage error with `data.code`.

| Code | Of | Meaning |
| --- | --- | --- |
| `no-identity` | both | git names nobody on the client |
| `identity-mismatch` | both | on a server: signed as somebody other than who is connected, without `force` |
| `partcad-mismatch` | both | the package says a `partcadVersion:`, and this PartCAD is another |
| `uncommitted` | both | the subject has changes that are not committed |
| `others-staged` | both | something else is staged, and would be committed with it |
| `not-required` | sign-off | nothing requires that role of that object |
| `not-authorized` | sign-off | the role says who may sign, and this is not one of them |
| `already-signed` | sign-off | the same person signed the same hash |
| `not-qualified` | release | a run would change a receipt, or leaves a failure |
| `not-signed` | release | a `signoff` check is not `passed`; `data.missing` says which roles of which objects |
| `inner-unreleased` | release | a versioned package it contains or uses is not at a release |
| `version-not-higher` | release | the version does not follow the one there |

## 13. Decisions, and what was turned down

- **Releases is a view of its own**, not a part of Revisions: it has its own list and its own writes.
- **A release is the commit that set the version.** Turned down: a release as a tag alone (a tag has to be pushed and
  fetched, can be moved, and needs a prefix per package); as where a branch is (nobody is recorded); as a record in a
  file (a file cannot name the commit it is in, which took a digest and a step to verify it); as a sign-off of a role
  of its own on the package.
- **The tag is optional.** It is what makes a consumer's lookup one request, and the release works without it.
- **Sign-offs are in a file of their own**, and only where they are required.
- **The log is a flat list.** Turned down: nesting it by object and role, which reads better and does not survive a
  merge that keeps both sides.
- **A role on the package is shorthand for a role on every object.** There is no sign-off of a package.
- **A sign-off is of a commit**, so nothing that is not committed can be signed. Turned down: signing the working
  tree, which left the commit to be found out afterwards.
- **A sign-off not made is a warning**, for now. Turned down: a failure, which would stop every commit made before its
  review, and a per-role `before: commit`.
- **Who may sign is recorded and compared, not enforced**, except that a server holds a signer to who is connected.
- **The receipt says who, when and with which PartCAD**, on the condition of section 5.3. Turned down: working it out
  from the history of the receipt, which is slower and is not there in a copy without history.
- **A PartCAD upgrade voids what was signed, and says so.** Turned down: a second hash of the design without the
  toolchain, under which a sign-off would survive an upgrade -- a second thing to compute and to keep right. What is
  done instead is `partcadVersion:`, which makes the upgrade a commit.
- **Every kind is treated alike**, software and interfaces included.
- **A verdict and a sign-off cover every parameter value tested, or nothing.** Turned down: an entry per instance.
- **Revisions are a tree**, and a commit left behind by a squash is shown in it, joined to where its sign-off stands.
- **A renamed object keeps its sign-offs through its aliases.**
- **No forge is read.** Who reviewed a pull request, and who pushed a branch, are not here.
- **A version is exact**, and a dependency's `revision:` stays the pin.
- **A release refuses an inner package that is not at one, and reports a dependency of another repository that is
  not.**
- **No compatibility** with the releases before it.

## 14. Roadmap

1. **Reading git**: the richer rows, the tree, `ops.rev.show`, `ops.rev.blame`, the Why of a new revision. No file
   changes.
2. **The receipt**: software's entry and checks, an interface's requirements, `by`, `date` and `partcad`, the
   identity every qualification request carries, `partcadVersion:`.
3. **Parameters**: `valuesToTest`, `stepToTest`, the instances a check runs on, an object's hash over them, one entry
   per object.
4. **Sign-offs**: the requirement, the log, the check, `pc ops signoff`, the Requirements tab's lines, aliases,
   `.gitattributes`.
5. **Versions and releases**: `version:`, `+N`, the gate, `pc ops release`, the hook, the Releases view.
6. **Versioned dependencies**: `version:` on a dependency, resolving it, `ops.deps.update` release to release.
7. **Later**: a drawing's title block (`drawn_by`, `approved_by`, `revision`) filled from these; the
   `ops-impact-ecn` skill reading them; a skill for a release.

Stage 3 comes before stage 4 because a sign-off is of the hash stage 3 defines. Each stage brings its documentation,
the two translated catalogues, and the screenshots of the Operations tabs (`docs/notes/screenshots.md`).

## 15. Open questions and known issues

What a second review of the above against the code found.

### Open

1. **`partcadVersion:` as read here is an interpretation.** There is no such key today, and `partcad:` is an
   expression that refuses to *load*. Section 5.4 makes the new key refuse only to *write, sign and release*, so that
   a library pinned to one PartCAD can still be used by somebody on another. The other reading is `partcad: "==X"`,
   which needs no new key and shuts every consumer on another release out. To confirm.
2. **A team on a pinned package has to run one PartCAD exactly.** With `partcadVersion:` said, a colleague on another
   release cannot commit a change to an object: their run writes no receipt, and the hook finds the receipt stale.
   PartCAD releases often. To decide: whether that is the point, or whether the hook lets such a commit through with
   a warning and leaves the receipt to whoever has the right release.
3. **Somebody who uses a signed package on another PartCAD cannot check its signatures.** Their PartCAD gives the
   objects other hashes than the ones in the publisher's receipts. The `partcad` on each line is what lets that be
   told apart from a tampered or stale receipt, and nothing more is done with it yet.
4. **The number of instances multiplies.** Three values of each of six parameters is 729 instances, each built and
   each put to every check and every simulation, on every cold run, which the pre-commit hook is. Nothing in section
   5.2 bounds it. Candidates: a refusal above a number the package sets; a per-object choice between every
   combination, each parameter varied alone from the defaults, and pairs; a way to say which checks vary with which
   parameters.
5. **Combinations that are not valid.** The smallest of one parameter with the largest of another may be no object at
   all, and an instance that cannot be made fails the object. There is no way to say which combinations are meant.
6. **What is tested of an `enum`, a `bool`, a `string` and an `array`** that says no `valuesToTest`: the default alone,
   as written here, or every value of an `enum` and both of a `bool`.
7. **An instance somebody uses that nobody tested.** An assembly that places `bolt;length=12` uses an instance that
   `10, 20, 50` does not cover, and the bolt's package cannot know. Proposed: lint says so of the assembly.
8. **What a server compares a signer with.** A principal has an id and a name (`server/app.py`); whether it has an
   email depends on the deployment. To decide: what is compared where there is none, and whether a new revision and a
   comment are held to the same rule as a sign-off.
9. **Whether an alias in another package shares a sign-off.** Section 6.4 stops at the package, since the log is the
   package's. A package that aliases another's bracket and requires `quality` of everything would sign it itself.
10. **Nothing renames an object and leaves the alias.** Section 6.4 assumes it is done by hand. A `pc` command that
    renames and adds the alias would make the assumption true.

### Known, and accepted or to be handled in the build

11. **A hook is per clone and can be skipped**, and a merge made on a forge runs none. The gate in CI is still the
    enforcement for a branch others push to; the hook catches the version edited by hand.
12. **A merge can leave a receipt stale with no conflict**: two branches that each signed, or each changed a part of
    one assembly, merge cleanly into a receipt that a run would change. Git runs no pre-commit hook on a merge that
    has no conflict. It is so today for objects; sign-offs add a case.
13. **A forge may not apply `merge=union`** to a merge made in its web interface. To be checked for the ones people
    use; where it does not, the conflict is two lines to keep.
14. **The tree costs more than the list.** It walks every parent and not the first alone, and of an object it loads
    each commit it passes once (`revisions._how_at`, cached by commit). Paging has to carry the open lanes. An orphan
    is drawn only while the repository still has the commit, which `git gc` ends.
15. **Both the gate and `+N` need history.** A CI checkout at depth 1 cannot answer either, and says so.
16. **Resolving a version without a tag fetches a branch's history**, once per `deps add` or `deps update`.
17. **Software's file may be somewhere else** (`fileFrom: url`): the check that it is not empty downloads it.
18. **`stepToTest` on a `float`** has to give the same values on every machine: they are worked out as whole steps
    from the default and rounded to the digits the step is written with.
19. **A simulation per instance.** The `requirements` check runs the scenarios a feature needs; over many instances
    that is many simulations. Part of item 4.
20. **An object's hash must not depend on its name**, for section 6.4. The module says it does not ("by hash, not by
    name"); `CacheHash` is given the name, and what it does with it is to be checked first.
21. **An agent with a shell can sign as its user.** The MCP tools ask first; `pc ops signoff add` run by an agent does
    not. A skill's words are all that stand in the way.
22. **A signature is only as good as the keys on the machine that checks it**, which is the daemon's.
23. **The receipt grows** by a name, a date and a version a line.
24. **`@1.3.0` may also be a git ref.** The ref wins, as today; a package that tags `1.3.0` at another commit than the
    one that set the version is reported by the gate.
25. **A package that moved to another directory** has its versions found only back to the move, as its revisions are.
26. **Rule 3 of section 8 needs to know what a package uses of its own repository**, which takes loading it
    (`usage.package_dependencies`) at release time.
27. **Removing the last requirement leaves the log behind.** It is a history, so nothing deletes it; lint says it is
    there for nothing.
28. **Clocks.** The newest entry of a hash decides, by its date, and the dates are each machine's own.
