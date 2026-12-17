---
name: pc-ops-comments
description: Work through the review comments left on a PartCAD object or package - read every thread with `pc comment list --json` (what each is about - a face, an edge, a CadQuery or build123d selection, a link of an assembly - and its attachments), act on the ones that ask for a clear change, and reply to each with what was changed using `pc comment add --reply`, signed the way the client signs (the user's `git config user.name`) and marked as written by an agent, never as if the person wrote it. Use for /pc-ops-comments or when the user asks to address, resolve, answer, go through or act on review comments, feedback or remarks on a part, assembly, sketch or package, or to leave a comment on one. To judge an object against its requirements use /pc-qual-test.
metadata:
  partcad: 0.10.107
---

# pc-ops-comments
Read what reviewers said about an object, do what was asked, and answer each
thread with what was done. `$ARGUMENTS` names the object, or nothing for the
package and everything in it.

A comment is a person's remark, written into the `comments:` of the declaration
it is about. It says nothing PartCAD builds or checks, so nothing but a reply
records that it was dealt with. The reply is signed with the name of whoever
runs this client, which makes it look like that person wrote it. So this skill
replies only with facts (what was changed, where, and what shows it), says that
an agent wrote it, and leaves every opinion, promise and disagreement to the
person.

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

- **One object**: `pc --no-ansi info <object> 2>&1` resolves it. Any object can
  carry comments: a part, an assembly, a scene, a sketch, an interface, a
  material, a colour, a plugin.
- **The package**: `pc comment list` with no object lists the package's own
  threads only. To find every object with comments, read `partcad.yaml`: each
  `comments:` key belongs to the declaration it sits in, and one at the top level
  to the package.
- **Leaving a new comment** rather than answering: §6 with no `--reply`.

## 2. Make sure PartCAD is available, and who signs

Resolve a command as `/pc-sys-init` does (`pc`, then `partcad`, then
`python -m partcad_cli.click.command`). If none is found, stop and run
`/pc-sys-setup executable` first. Pass `--no-ansi` and read both streams
(`2>&1`). Ask once whether an IDE is watching: `TERM_PROGRAM` is `vscode`, or
`pc --no-ansi ide state > /dev/null` answers rather than saying that no PartCAD
IDE is running.

Every comment is signed with `git config user.name`, asked in the package's
directory on this machine (the client's, never the daemon's, since a daemon can
be on somebody else's machine). Check it now:

```sh
git -C <package directory> config user.name
```

If it is empty, `pc comment add` refuses. Ask the user to set it; do not make one
up. `--author` exists for a name git should not give, and is used only with a
name the user gives you for themselves, never to sign as a reviewer or anybody
else.

## 3. Read the threads

```sh
pc --no-ansi comment list <object> 2>&1                   # readable
pc --no-ansi comment list <object> --json 2>/dev/null     # objects.<name>.threads[].{index, ref, about, comments}
```

Each thread has an `index` (what a reply names), a `ref` (what it is about) and
its comments oldest first, each with `name`, `date` (UTC), `text` (Markdown) and
`attachments` (paths relative to the object's `directory`, also in the JSON).
Open every attachment; view the images. `writable: false` means the object is a
plugin's or declared in a Jinja2 template: it can be read, not answered.

What a `ref` points at:

- none: the object as a whole;
- `face:12`, `edge:3`: a face or an edge of a part or a sketch, by the number
  OCCT gives it, from one. A number belongs to the shape it was written against:
  if the model has changed since, it may point at another face now;
- a selection, the way the part's script would write it: CadQuery
  `faces(">Z")`, `edges("|Z and >X")`; build123d `faces().sort_by(Axis.Z)[-1]`.
  Read it against the source to see which face it means;
- a link of an assembly or a scene by its ASSY name (`base`, `link#2`), or a
  deeper one as the names down to it joined with `:`.

No command prints where a numbered face is. In an IDE the 3D view pins each
thread to it (§7). Through the MCP server (`pc mcp`), `execute` with method
`comment.list` and `{"object": ..., "anchors": true}` gives each such thread an
`at`, a point on it in mm in the part's frame.

## 4. Sort them, and agree on what to do

A thread is open until a reply in it says what was done. There is no
"resolved" mark: the schema has no such key, and there is no command to delete
a thread (deleting one by hand renumbers every thread after it). So skip a
thread whose last comment already says it was done, and sort the rest:

- **A clear request** ("thicken this face to 2 mm", "chamfer the long edges"):
  something to change.
- **A question, a judgement or a disagreement** ("is base the right link to
  fix?"): the person answers it, not you. Draft the facts that bear on it if that
  helps, and leave it.
- **Unclear**: ask the user what the reviewer meant.

Show the user the list, one line per thread with what you propose, and act only
on what they agree to.

## 5. Act

Make each agreed change in the object's source the way its kind is changed (the
part's script or its declaration, the ASSY file), then check it did what the
comment asked: render the place the comment is about (`/pc-des-render`), measure
it with `pc --no-ansi info <object> 2>&1`, and run
`pc --no-ansi qual test <object> 2>&1`. A change that a reviewer asked for and
that breaks a requirement is reported, not committed to.

## 6. Reply

Draft each reply and show the drafts to the user before writing any. A reply:

- starts by saying an AI agent wrote it for the person who signs it;
- says what was changed, where, and what shows it (a measurement, a test, a
  render), in the past tense, without agreeing, promising or arguing for anyone;
- for a thread left to the person, is not written at all.

Re-list right before replying, because a reply names its thread by position and
a thread removed by hand moves every one after it. Then:

```sh
pc --no-ansi comment list <object> 2>&1        # confirm thread [1] is still the one
printf '%s\n' "_Written by an AI agent for <user.name>._" "" \
  "Chamfered both long top edges 1 mm (\`chamfer: 1\` in plate.py); \`pc qual test\` passes." |
  pc --no-ansi comment add <object> --reply 1 -m - 2>&1
```

- `-m` takes Markdown, and `-m -` reads it from standard input.
- `--reply <index>` answers that thread; its `ref` is inherited unless `--ref`
  says otherwise. Through MCP, `execute` `comment.add` with `answering` (the
  thread's first comment as `comment.list` gave it) is refused if the thread
  has moved, which the CLI does not check.
- Without `--reply` it starts a thread; `--ref` says what about, in the grammar
  above (`--ref 'faces(">Z")'`, `--ref face:6`, `--ref base`). A selection is
  checked before anything is written.
- `--attach <file>` (repeatable) adds a file that must already be inside the
  package; writing a render into the package to attach is a change the user has
  to agree to.
- `-P`, `-a`, `-S`, `-s`, `-i` and `--kind` say where and what the object is;
  `-p` is accepted, but a comment is on the declaration whatever its values.

Comments are not geometry: writing one rebuilds nothing.

## 7. Show it in the IDE

```sh
pc --no-ansi ide view --design-3d <object> 2>&1
```

Ask the user to tick **Comments** under the tree of what is on screen: every
thread is drawn as a callout pinned to what it is about, and with it ticked a
click on a face or a part starts a thread and a click on a thread answers it.
Callouts are on the 3D view, not on the other tabs.

## 8. Report

One line per thread: what was asked, what was changed (or why nothing was), the
reply as written, and the threads left to the person, with why.
