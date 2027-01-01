# Provenance - who changed it, why, who qualified it and who released it: design

This is the design record for what Operations says about the people behind an object or a package: who changed it and
why, who ran the checks on it, who signed it off, and who released it as which version. Nothing of it is built. How to
*use* it will be the user documentation's job (`docs/source/digital_thread/lifecycle/operations.rst`,
`qualification.rst`, `change_management.rst`); this file is for whoever builds it.

Status words, as in [`cmf.md`](cmf.md): **built** is on `devel`; **decided** is agreed and not built yet; **proposed**
is not agreed; **open** is not decided at all.

## Contents

1. [Goal](#1-goal)
2. [What there is today](#2-what-there-is-today)
3. [Where each answer comes from](#3-where-each-answer-comes-from)
4. [Who changed it, and why](#4-who-changed-it-and-why)
5. [Who qualified it](#5-who-qualified-it)
6. [Sign-offs](#6-sign-offs)
7. [Versions and releases](#7-versions-and-releases)
8. [Packages nested in one repository](#8-packages-nested-in-one-repository)
9. [A versioned dependency](#9-a-versioned-dependency)
10. [Surfaces](#10-surfaces)
11. [Specifications](#11-specifications)
12. [Decisions, and what was turned down](#12-decisions-and-what-was-turned-down)
13. [Roadmap](#13-roadmap)
14. [Open questions and known issues](#14-open-questions-and-known-issues)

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
  the author's name and the commit time, read along the first-parent line. The body of the message, the email, the
  committer, co-authors, trailers, signatures and tags are not read.
- The qualification receipt, `partcad-qual.yaml` (`qual/receipt.py`), records what each object is (its hash) and the
  verdict of each check with the hash of that check. It holds no person and no time.
- A new revision is signed with the **client's** git identity (`partcad_utils.git_identity`, and its TypeScript twin in
  `ide/vscode/src/viewer/operations.ts`), never the daemon's. A comment is signed the same way.
- A release is a convention: `main` moves by fast-forward from `devel`. A fast-forward leaves nothing in git that says
  who did it.
- A package has no version. A `git` dependency is pinned to a commit with `revision:` and follows a branch with `track:`.
- `requirements:` is outside an object's hash (`shape._NON_GEOMETRIC_CONFIG_KEYS`).

## 3. Where each answer comes from

| Question | Source | Bound to |
| --- | --- | --- |
| Who changed it | the commit: author, committer, `Co-authored-by`, `.mailmap`, signature | commit id |
| Why | the commit's message and trailers; the comment threads and requirements it touched; the verdicts it moved | commit id |
| Who qualified it | `by` and `date` on each line of the qualification receipt | object hash and test hash |
| Who signed it off | `partcad-signoff.yaml`, one log per role | commit id and object hash |
| Who released it | the commit that set `version:` in `partcad.yaml`; the tagger, where it is tagged | commit id and version |

## 4. Who changed it, and why

**Proposed.** All of it is read from git where the repository is, by the daemon, with no change to any file format.

### 4.1 What a revision says

A row of `ops.rev.list` becomes:

```json
{"sha": "5e21...", "short": "5e216112", "summary": "Thicker flange", "time": 1798627861,
 "author": {"name": "Ada Lovelace", "email": "ada@example.com"},
 "committer": {"name": "Charles Babbage", "email": "charles@example.com"},
 "coAuthors": [{"name": "...", "email": "..."}],
 "signature": "none | present | good | bad",
 "version": "1.2.0+3", "tags": ["v1.2.0"], "signedOff": ["design"], "verdict": "passed",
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
- **what a merge commit merged**: the commits of its other parents that changed the subject, each with its author,
  since the first-parent line shows one row for all of them;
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

## 5. Who qualified it

**Decided.** Every verdict line of the qualification receipt gains who recorded it and when:

```yaml
tests:
  cad: {verdict: passed, version: 1, hash: 77e0..., by: Ada Lovelace <ada@example.com>, date: 2026-12-30 14:02:10 UTC}
```

- **`by` and `date` are ephemeral, and are rewritten if and only if something that is not ephemeral changed**: the
  line's `verdict`, `version`, `plugin`, `printer` or `hash`, or the object's own `hash`. A run that finds nothing new
  still leaves the file exactly as it was, which the pre-commit hook relies on.
- `by` is the client's git identity, sent with every request that can write a receipt (`qual.run`, `qual.report` with
  `verify`, `requirements.check` with `verify`, `qual.simulate`, `ops.rev.new`'s checks), as `author` is sent today.
  Where git names nobody, the line has a `date` and no `by`.
- `date` is written as a comment's is (`partcad_utils.comments.DATE_FORMAT`).
- **`by` is who recorded the verdict, not who computed it.** A verdict replayed from a cache somebody else filled is
  recorded by whoever ran the command that wrote the line.

## 6. Sign-offs

**Decided**, except where marked.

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
- **A role on the package is shorthand**: it is added to every object of the package that can hold requirements. An
  object's own definition of the same role replaces it, and `false` removes it there. There is no sign-off of a
  package as a whole.
- **Declaring a role moves no hash**, since `requirements:` is outside an object's. What it moves is the hash of the
  `signoff` check (section 6.3).

### 6.2 The log: `partcad-signoff.yaml`

Beside `partcad.yaml`, one log per object and role, one line per entry:

```yaml
bracket:
  design:
    - {revision: 5e2161123918f9c7..., hash: 9f2c..., by: Ada Lovelace <ada@example.com>, date: 2026-12-30 14:31:01 UTC, note: Flange OK for 5 kg}
    - {revision: 0c77a1e4b2f09d31..., hash: 1d07..., by: Ada Lovelace <ada@example.com>, date: 2026-11-01 16:20:45 UTC}
  quality:
    - {revision: 5e2161123918f9c7..., hash: 9f2c..., by: Grace Hopper <grace@example.com>, date: 2026-12-30 15:02:44 UTC}
```

- **A sign-off is always of a commit.** It is refused while the object has uncommitted changes, and `revision` is
  `HEAD`: what was reviewed. `hash` is what the object was there.
- **It stands wherever the object's hash is the same**, so a later commit that changed something else does not void
  it, and one that changed the object, or anything it is made of, does.
- **Every revision ever signed stays in the log.** Nothing is rewritten: taking a sign-off back is an entry with
  `revoked: true`, and the newest entry of a hash by a person decides. Entries are read in the order of their dates,
  not of their lines.
- **The file exists only where a sign-off is required.** A role nothing requires is refused, so a package with no such
  requirement never gets the file. It does not name its package: it is the one beside it.
- **The version is not stored.** It is read from the commit: "signed at `5e216112` (1.2.0+3), released in 1.3.0".
- **A sign-off is a commit of its own**, made by the command: the log and the receipt line it moves, and nothing else
  ("Sign off design of bracket at 5e216112"). Several objects signed in one command are one commit.

### 6.3 The check: `signoff`

A built-in basic check (`qual/basic/`), applied to an object only where a role is required of it:

```yaml
objects:
  bracket:
    hash: 9f2c...
    tests:
      signoff: {verdict: warned, version: 1, hash: c3d1..., by: ..., date: ...}
    signoffs:
      design:  {verdict: signed, by: Ada Lovelace <ada@example.com>, revision: 5e2161123918f9c7...}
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

### 6.4 Who somebody is

A name in a receipt or in the log is what a client's git said. Each is shown with how far it can be trusted, worked
out by the daemon:

- **asserted**: nothing more is known;
- **corroborated**: the commit that introduced the line has the same author;
- **verified**: that commit is signed, and git says the signature is good.

`by:` in a requirement is compared with the asserted email. It keeps an honest mistake out; it is no access control.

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

1. **The gate** (`ops.release.check`, which is also what the tab draws and what CI can ask). Refused when:
   - anything of what the release covers is not committed;
   - a qualification run of everything it covers would change a receipt, or leaves a failure in one;
   - the `signoff` check of any object it covers is not `passed`;
   - a versioned package it contains, or uses from the same repository, is not at a release (section 8);
   - the version is not higher than the one it replaces.

   Reported, and not refused: a `git` dependency that declares a version and is pinned between two releases of it.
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

## 10. Surfaces

**Proposed.** Each method is one entry of `partcad_utils.ops_views.COMMANDS`, and with it an entry of
`rpc/methods.py`, `rpc/turns.py` and `server_policy.METHOD_ACCESS`, an MCP tool, and a command of the extension
(`OPS_COMMANDS`).

| Method | Command | Role |
| --- | --- | --- |
| `ops.rev.list` (more in each row) | `pc ops rev list [--long]` | viewer |
| `ops.rev.show` | `pc ops rev show [REV] [OBJECT]` | viewer |
| `ops.rev.blame` | `pc ops rev blame [OBJECT] [--at STATE]` | viewer |
| `ops.rev.new` (`why`, `refs`, `answers`, `co_authors`) | `pc ops rev new --why --ref --answers --co-author` | editor |
| `ops.signoff.list` | `pc ops signoff list [OBJECT] [--role ROLE]` | viewer |
| `ops.signoff.add` | `pc ops signoff add OBJECT... --role ROLE [--note TEXT]` | editor |
| `ops.signoff.revoke` | `pc ops signoff revoke OBJECT --role ROLE` | editor |
| `ops.release.list` | `pc ops release list [OBJECT]` | viewer |
| `ops.release.show` | `pc ops release show VERSION` | viewer |
| `ops.release.check` | `pc ops release check [VERSION]` | viewer |
| `ops.release.new` | `pc ops release new VERSION [--recursive] [--tag]` | editor |
| `ops.release.tag` | `pc ops release tag VERSION` | editor |
| `ops.deps.add`, `ops.deps.update` (`version`, `to`) | `pc ops deps add --version`, `pc ops deps update --to` | editor |
| `requirements.check`, `requirements.add`, `requirements.remove` (the `signoffs` section) | `pc req list`, `pc req add signoff ROLE [--by EMAIL]` | as today |
| `ops.views` with `summary` | `pc ops summary` | viewer |

- **A write carries who asks**, whole (`author`: a name and an email), read from git on the client. The daemon never
  signs with its own.
- **A viewer sees emails.**
- **The MCP tools that write ask the user first**, and the skills say that an agent does not sign off or release on
  its own.
- **`ops.views` gains the view `releases`**, for every kind of subject.

### In the Digital Thread

Nothing is worked out in TypeScript: the daemon answers rows, and the host signs writes and formats dates.

- **Revisions.** Each row gains the version, a chip for each role signed at it, a mark for a signature, and the
  verdict. Above the comparison, the record of the revision: **Who**, **Why**, **Qualified**, **Signed off**,
  **Released**. Beside "This change" and "Since then", a third mode, **Who**, which is `ops.rev.blame`.
- **New revision.** A **Why** section: the reason, a reference, and the open comment threads of what is staged, to tick
  as answered.
- **Releases**, the fifth view. On top, **UNRELEASED**: the revisions since the last version, the roles not signed
  object by object with **Sign off...**, what the gate still refuses, and **Release...**. Below, the versions, newest
  first. A version selected says who released it, when and why, who signed each role of each object, the verdicts as
  the receipt committed there has them, what changed since the version before (`ops.rev.diff`, `ops.impact`), and
  which packages pin it. Of an object, it lists the versions that contain the object as it is now.
- **Requirements.** The roles are lines of the tab, with their verdicts, and are added and removed as any requirement.
- **Dependencies.** A column for the version at each pin, and how many releases behind.

## 11. Specifications

### 11.1 `requirements: signoffs:`

A mapping of role to `{by: [email, ...]}`, to `{}` or nothing for a role anybody may sign, or -- on an object only --
to `false`; or a list of roles. A role is a non-empty string without `:` or line breaks. Allowed of every kind that
declares requirements (`requirements.REQUIRED_OF`).

### 11.2 `partcad-signoff.yaml`

`{<object>: {<role>: [entry, ...]}}`, sorted by object and role, one entry a line, newest first as written. An entry:
`revision` (a full commit id), `hash` (the object's), `by` (`Name <email>`), `date`, and optionally `note` and
`revoked: true`. Written under a lock per file, as a receipt is. A file that is there and is not laid out so is left
as it is, and the command says so.

### 11.3 The qualification receipt

A verdict line gains `by` and `date` after its other keys. An object's entry gains `signoffs:`, of role to
`{verdict: signed | not-signed | not-authorized, by, revision}`. `merge` keeps `by` and `date` of a line whose other
keys and whose object's hash are what they were.

### 11.4 Why a sign-off or a release is refused

As `ops.rev.new` refuses: a usage error with `data.code`.

| Code | Of | Meaning |
| --- | --- | --- |
| `no-identity` | both | git names nobody on the client |
| `uncommitted` | both | the subject has changes that are not committed |
| `others-staged` | both | something else is staged, and would be committed with it |
| `not-required` | sign-off | nothing requires that role of that object |
| `not-authorized` | sign-off | the role says who may sign, and this is not one of them |
| `already-signed` | sign-off | the same person signed the same hash |
| `not-qualified` | release | a run would change a receipt, or leaves a failure |
| `not-signed` | release | a `signoff` check is not `passed`; `data.missing` says which roles of which objects |
| `inner-unreleased` | release | a versioned package it contains or uses is not at a release |
| `version-not-higher` | release | the version does not follow the one there |

## 12. Decisions, and what was turned down

- **Releases is a view of its own**, not a part of Revisions: it has its own list and its own writes.
- **A release is the commit that set the version.** Turned down: a release as a tag alone (a tag has to be pushed and
  fetched, can be moved, and needs a prefix per package); as where a branch is (nobody is recorded); as a record in a
  file (a file cannot name the commit it is in, which took a digest and a step to verify it); as a sign-off of a role
  of its own on the package.
- **The tag is optional.** It is what makes a consumer's lookup one request, and the release works without it.
- **Sign-offs are in a file of their own**, and only where they are required.
- **A role on the package is shorthand for a role on every object.** There is no sign-off of a package.
- **A sign-off is of a commit**, so nothing that is not committed can be signed. Turned down: signing the working
  tree, which left the commit to be found out afterwards.
- **A sign-off not made is a warning.** Turned down: a failure, which would stop every commit made before its review,
  and a per-role `before: commit`.
- **Who may sign is recorded and compared, not enforced**: an identity is what git says it is.
- **The receipt says who and when**, on the condition of section 5. Turned down: working it out from the history of
  the receipt, which is slower and is not there in a copy without history.
- **No forge is read.** Who reviewed a pull request, and who pushed a branch, are not here.
- **A version is exact**, and a dependency's `revision:` stays the pin.
- **A release refuses an inner package that is not at one, and reports a dependency of another repository that is
  not.**

## 13. Roadmap

1. **Reading git**: the richer rows, `ops.rev.show`, `ops.rev.blame`, the Why of a new revision. No file changes.
2. **The receipt's `by` and `date`**, and the identity every qualification request carries.
3. **Sign-offs**: the requirement, the log, the check, `pc ops signoff`, the Requirements tab's lines.
4. **Versions and releases**: `version:`, `+N`, the gate, `pc ops release`, the Releases view.
5. **Versioned dependencies**: `version:` on a dependency, resolving it, `ops.deps.update` release to release.
6. **Later**: a drawing's title block (`drawn_by`, `approved_by`, `revision`) filled from these; the
   `ops-impact-ecn` skill reading them; a skill for a release.

Each stage brings its documentation, the two translated catalogues, and the screenshots of the Operations tabs
(`docs/notes/screenshots.md`).

## 14. Open questions and known issues

What a review of the above against the code found. The first seven want a decision.

### Open

1. **A new PartCAD release can void every sign-off.** An object's hash covers the environment and the code that build
   it, so an upgrade moves hashes of objects nobody touched, and a sign-off stands only while the hash does.
   Proposed: an entry also records a hash of the design alone -- the declaration, the files, and the same of what it
   is made of, without the toolchain -- and a sign-off whose full hash moved while that one did not still stands,
   shown as "toolchain changed since". That is a second hash to compute and to keep right.
2. **A squashed or rebased merge orphans `revision`.** A sign-off made on a branch that is then squashed into `devel`
   names a commit that is in no history any more; so does a tag made before the merge. The hash still decides whether
   it stands, so nothing breaks, but the binding to a commit is lost. Proposed: a `revision` that `HEAD` does not
   descend from is shown as such, with the commit that introduced the entry in its place, and the documentation says
   to sign and to tag on the branch that is kept. `ops.release.tag` exists for tagging after a merge.
3. **Software and interfaces fall between the two files.** Software declares requirements and has no entry in a
   receipt (`_RECORDED_KINDS`); an interface has an entry and declares no requirements. So software could require a
   sign-off with nowhere to record the check, and an interface cannot require one. To decide: which of them are
   signed off at all.
4. **An object with parameters.** A receipt records instances (`bolt;length=10`), and a hash is an instance's. To
   decide: whether a sign-off is of the object as declared, at its defaults, or of each instance.
5. **On a PartCAD server the signer is whoever the client says.** An editor of a server can sign as anybody. The
   server knows who connected (`docs/design/server.md`); it could refuse a `by` that is not that person. To decide:
   whether it should, and what it compares where the deployment gives a subject and no email.
6. **A warning on every object between two releases.** With a role required and not yet signed, every commit of
   ordinary work carries `signoff: warned`, in the receipt and in every tab that shows verdicts. It is true, and it
   may teach people to ignore warnings. The alternative is a verdict of its own that is shown apart.
7. **Compatibility was left out on purpose**, and has to be settled before any of this ships: `author` becoming a
   mapping, the receipt's new keys read by an older PartCAD, and a package that uses `signoffs:` or `version:` having
   to say so in `partcad:`.

### Known, and accepted or to be handled in the build

8. **The gate is advisory unless CI asks it.** `version:` can be edited by hand, and a release made on a branch can be
   merged after `devel` moved on. `pc ops release check` at the commit, in CI, is the enforcement; nothing else is.
9. **Both the gate and `+N` need history.** A CI checkout at depth 1 cannot answer either, and says so rather than
   guess.
10. **Resolving a version without a tag fetches a branch's history**, once per `deps add` or `deps update`, which is
    slow on a large repository. It is the price of the tag being optional.
11. **Two branches signing the same role conflict in git**, both adding a line at the same place. One entry a line
    and reading by date make a union merge safe: `pc init` can write `partcad-signoff.yaml merge=union` into
    `.gitattributes`. The receipt conflicts where both branches moved the same object, as it does today.
12. **A renamed object loses its sign-offs**: the log is by name. Its old entries stay, under a name nothing declares,
    which lint says.
13. **An agent with a shell can sign as its user.** The MCP tools ask first; `pc ops signoff add` run by an agent does
    not. A skill's words are all that stand in the way.
14. **A signature is only as good as the keys on the machine that checks it**, which is the daemon's.
15. **The receipt grows** by a name and a date a line, and a PartCAD upgrade that moves hashes restamps every line as
    whoever ran the checks first afterwards.
16. **`@1.3.0` may also be a git ref.** The ref wins, as today; a package that tags `1.3.0` at another commit than the
    one that set the version is reported by the gate.
17. **A package that moved to another directory** has its versions found only back to the move, as its revisions are.
18. **The first `ops.rev.blame` of an object is slow**: it loads the object at every revision that touched it, and is
    fast after, from the cache `object_history` keeps.
19. **Rule 3 of section 8 needs to know what a package uses of its own repository**, which takes loading it
    (`usage.package_dependencies`) at release time.
20. **Removing the last requirement leaves the log behind.** It is a history, so nothing deletes it; lint says it is
    there for nothing.
