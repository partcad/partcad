---
name: manuf-assy-instructions
description: Write the assembly instruction book of a PartCAD assembly with `pc instructions` (PDF or HTML; the steps of built sub-assemblies with -r and the making of built parts with -b, as chosen in Build vs Buy), read it page by page and look at every step's picture, check it against the bill of materials, the Build vs Buy choices and the ASSY file, and fix what reads wrong where it comes from - a link's description, its connect and how, its exploded gap. Use for /pc:manuf-assy-instructions or when the user asks for assembly instructions, a build guide, a manual or booklet, step-by-step assembly, or to fix a step. To judge requirements (which also reads the book) use /pc:qual-test; for build or buy /pc:manuf-bvb; for the bill of materials and quotes /pc:manuf-buy.
---

# pc:manuf-assy-instructions
Produce an assembly's instruction book, read it as the person building the
thing would, and make it right. `$ARGUMENTS` names the assembly, and says
whether the user wants a PDF or HTML.

The book is written from the assembly itself. The ASSY file's links are the
steps in order, and each link says what it joins, how, and what to tell the
builder. Nothing about the book is declared separately, so a book that reads
wrong is fixed in the ASSY file and in `partcad.yaml`, never by editing the
PDF.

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

- `pc --no-ansi info <assembly> 2>&1` shows its type and its resolved
  connections. Only a `type: assy` assembly has a book. An assembly declared
  `manufacturable: false` (a model of something somebody else makes) is
  refused unless `--ignore-manufacturability` is given. Say that the book is
  then for a model.
- Which parts and sub-assemblies the user builds decides what goes in the book
  beyond its own steps. That is the Build vs Buy choice (`/pc:manuf-bvb`). Read it
  with `pc --no-ansi manuf bvb <assembly> 2>&1`.

## 2. Make sure PartCAD is available

Resolve a command as `/pc:sys-init` does (`pc`, then `partcad`, then
`python -m partcad_cli.click.command`). If none is found, stop and run
`/pc:sys-setup executable` first. Pass `--no-ansi` and read both streams
(`2>&1`).

## 3. Write it

```sh
mkdir -p <dir>
pc --no-ansi instructions -t pdf -O <dir> <assembly> 2>&1          # <dir>/<assembly>.pdf
pc --no-ansi instructions -t html -r -b -O <dir> <assembly> 2>&1   # <dir>/<assembly>.html, everything built
```

- `-t pdf|html`: PDF is the default.
- `-r` puts the steps of every sub-assembly that is built just before the step
  that adds it.
- `-b` puts how to make every part that is built just before the step that
  first needs it: the method, the stock, the machine settings and the route
  drawn.
- `-O` is where the file goes. Without it, the file goes into the current
  directory, which may be the package, so give one.
- `-P <package>` and `-p <name>=<value>` are as everywhere else.
- `--ignore-manufacturability` is for an assembly declared not manufacturable.

The command prints the path it wrote.

"Built" is the Build vs Buy choice. A part that can only be made (a print) is
built. One that can be bought too is bought until the user chooses otherwise,
so its "Make" page appears only once they have. The MCP server's
`instructions` tool always includes the making of built parts, as `-b` does.

## 4. Read it

Read the whole book, every page. A PDF can be read page by page with its
pictures as drawn. In the HTML, every picture is an inline
`data:image/svg+xml;base64,...` image. To look at one, decode it to a `.svg`
file and open that, or read the PDF of the same book. Check:

- **The opening page and the Bill of Materials**: the book lists every part that
  goes in, printed ones and those inside a bought sub-assembly included, and the
  stock the built parts are made from. `pc --no-ansi bom <assembly> 2>&1` lists
  what is bought: no printed parts, a bought sub-assembly as one line, and what
  the user chose to build as what it is made of. So the two lists differ, and
  the count of a part in both can differ too: `pc bom` leaves out those that come
  inside a bought sub-assembly.
- **Every step**: one per link, in the ASSY file's order, adding the part it
  says and joining it to what it says.
- **The step's text.** A link's `description:` is the instruction for that
  step. Without one, PartCAD composes a sentence from the connection ("Connect
  the X port of A to the Y port of B", or "Add A to B" for a link placed by
  coordinates). A `comment:` is shown beside the step as a note.
- **The step's picture.** The part being added is drawn apart from the rest by
  the connection's `exploded:` gap (half the larger of the two otherwise). It
  must be visible, not hidden behind the rest, and the right way up.
- **The Make pages** (with `-b`) say what the part's `manufacturing:` says.
  `/pc:manuf-add` fixes them there.

## 5. Check it with PartCAD

```sh
pc --no-ansi lint 2>&1                                       # or: lint --file <file>.assy
pc --no-ansi qual test -f connect <assembly> 2>&1            # can the instructions be followed
pc --no-ansi qual test -f connectivity <assembly> 2>&1       # is everything held in place
pc --no-ansi qual test -f manufacturability <assembly> 2>&1  # "Step '...' can't be followed"
```

An assembly that is to be made has every link after the first connected to
something, never placed by coordinates. `pc lint` reports each such link
("placed by coordinates, which says where it ends up but not what holds it
there"), but `pc instructions` writes the book anyway. A book of "Add A to B"
steps is the sign of this.

## 6. Fix it where it comes from

| What reads wrong | What to change |
| --- | --- |
| A step's instruction | the link's `description:`, written for whoever builds it: which faces meet, what is flush, how far in, which way up |
| The book's introduction | the assembly's `desc:` in `partcad.yaml` (else the ASSY file's top `description:`) |
| A sub-assembly's text | that container node's `description:` |
| How a part goes on | the `connect:` or `connectPorts:` of its link and its `how:` (`stage`, `pushForceMin`, `pushForceMax`, `pushDistance`, `turnDirection`, `turnTorqueMax`, `snapIn`, `selfScrew`, `threadStep`, `tool`, `holdWith…`, `holdTo…`) |
| The tools of a step missing or wrong | `how: tool:` of its connection: a tool by its path (`//builtin/tools:screwdriver`), or `driver`/`holder` for the default one of the user's shop (`/pc:manuf-tools`) |
| A step drawn crowded or far apart | the connection's `exploded:` gap, in mm |
| A link placed by coordinates | a `connect:` or `connectPorts:` (`/pc:des-assy-gen`, `/pc:des-interfaces-add`) |
| Two links of one part told apart badly | each link's `name:` |
| A Make page missing or extra | the Build vs Buy choice (`/pc:manuf-bvb`) and `-b` |

`comment:` is a note and never the instructions: whatever is needed to put the
thing together belongs in the fields above, where tools can read it.

Changing `description:`, `comment:` or `exploded:` changes the book and nothing
else. Changing a link from coordinates to a connection moves the part to where
its ports put it. Tell the user before you do that, and compare renders before
and after (`/pc:des-render`). After any change, write the book again (§3) and
read the steps that changed.

## 7. Show it in the IDE

In an IDE (`TERM_PROGRAM` is `vscode`, or `pc --no-ansi ide state` answers
rather than saying no IDE is running), the Assembly tab shows the same book
with Recursive, Build parts and Save:

```sh
pc --no-ansi ide view --manufacturing-assembly <assembly> 2>&1
pc --no-ansi ide view --manufacturing-build <assembly> 2>&1    # the same steps, as a list
```

## 8. Report

Give the file written and what it covers (the flags, and the Build vs Buy
choices it followed). List what was wrong and what was changed, step by step,
and what is still wrong with its reason, including the bill-of-materials gap
above if it applies. Say each check's verdict.
