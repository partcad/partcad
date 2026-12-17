---
name: pc-mfg-bvb
description: Help the user decide, line by line, which parts, stock and sub-assemblies of a PartCAD assembly or part they will build and which they will buy - from what each line can be (a vendor and SKU, a `manufacturing:` section, both or neither), who supplies it and at what price (`pc supply find`, `pc supply quote`) and how many are needed - and record the choices the user makes where the IDE's Manufacturing > Build vs Buy tab and `pc instructions` read them. Use for /pc-mfg-bvb or when the user asks whether to make or buy, build vs buy, what to print and what to order, or to switch a part to built or bought. To declare how a part is made use /pc-mfg-add; for the bill of materials and quotes /pc-mfg-buy; for the instructions that follow from the choices /pc-mfg-assy-instructions.
metadata:
  partcad: 0.10.107
---

# pc-mfg-bvb
Work out, with the user, what they build and what they buy. `$ARGUMENTS` names
the assembly or part, and how many of it are to be made.

The choice is the one input to manufacturing that is not in the package. The
package says what *can* be bought and how what can be made is made. Which of
the two this user does depends on the machines and the time they have, so it is
kept on their machine, and two people can build one product differently. No
`pc` command makes the choice, on purpose: it is nobody else's to guess. This
skill gathers the evidence, recommends, and records **only what the user said
yes to**.

Where it lives, one file per object the tab was opened on:

```
~/.partcad/garage/default/bvb/<the object's full name, percent-escaped>.json
{"choices": {"//pkg:panel": "build", "//pkg:screw": "buy"}, "object": "//pkg:robot"}
```

- A choice applies only to a line that can be **both** bought and built. A line
  that can be only one of them is fixed at that one. A line that can be neither
  is *Incomplete*: nobody can obtain it, so fix the package, not the choice. A
  line nobody chose defaults to **buy**, and a sub-assembly written inside its
  assembly's own file is always built.
- Lines are keyed by their full name, `<package>:<name>`, and `//:plate` is a
  part of the root package. The file belongs to the top object, so the choices
  saved for `//pkg:robot` do not apply to a book written for its sub-assembly
  `//pkg:arm` on its own.
- **Read by:** the IDE, which reads the file each time its Build vs Buy tab is
  shown, hands what it read to the Build and Assembly tabs, and rewrites the
  whole file on every switch; `pc instructions -r` and `-b`; and the MCP
  server's `instructions` tool.
  **Not read by** `pc bom`, `pc supply find` or `pc supply quote`, nor by the
  instruction book's own Bill of Materials and Stock. A part chosen to be built
  is still listed as bought there, and its stock is missing. Say so whenever it
  matters.

## 1. Work out which case you are in

- Only parts and assemblies are built or bought. Check with
  `pc --no-ansi info <object> 2>&1`.
- Its full name is in the line `Bill of materials of //pkg:robot:` that
  `pc --no-ansi bom <object> 2>&1` logs, and in the `assembly` field of
  `pc --no-ansi bom --json <object> 2>&1`.
- Ask how many are to be made if the user has not said. It changes the answer:
  packs, price breaks and the time a machine takes all scale with it.
- Ask which machines the user has (a printer, a router, a laser), unless they
  already said. "Build" needs one.

## 2. Make sure PartCAD is available

Resolve a command as `/pc-sys-init` does (`pc`, then `partcad`, then
`python -m partcad_cli.click.command`). If none is found, stop and run
`/pc-sys-setup executable` first. Pass `--no-ansi` and read both streams
(`2>&1`).

## 3. List the lines and what each can be

With PartCAD's MCP server, its `execute` tool runs the method the tab is drawn
from: `execute(method="manufacturing.tree", params={"object": "<object>"})`.
Every node is one link or one stock, with `name`, `kind`, `buy`, `build`,
`vendor`, `sku`, `offers` (the packs it is sold in), `problems`, `missing`,
`stock` (what a made part is cut from), `children` and `embedded`. Count the
nodes with the same `name` to get the quantity per product.

Without it, put the same table together from the command line:

```sh
pc --no-ansi bom --json <object> 2>&1     # what is bought, and how many
pc --no-ansi info <part> 2>&1             # for every part of the assembly
```

A part with a `vendor:` and an `sku:` (or bought through an alias) can be
bought. One with a `manufacturing:` section can be built, and what it needs is
its `source:` stock. `pc bom` leaves out a part that can only be built, such as
a print, so take the parts from the assembly's file, or from the book's
"What goes into it" (`/pc-mfg-assy-instructions`).

## 4. Gather the evidence for each line that can be both

```sh
pc --no-ansi supply find --ignore-missing <part>#<count> 2>&1
pc --no-ansi supply quote --cheapest --ignore-missing --json <part>#<count> 2>&1
pc --no-ansi cam --json -O <scratch dir> <part> 2>&1      # what building it takes
```

`<count>` is the count per product times the number of products. Quoting
follows `/pc-mfg-buy` (what a quote sends, and to whom). For building, weigh
whether the user has the machine, the stock line's price, and what `pc cam`
says: the filament length, the passes and the cut length. A part that has a
problem (`problems`, or a failing `pc qual test -f manufacturability`) cannot
really be built until `/pc-mfg-add` fixes it.

## 5. Recommend, ask, and record

Show one row per line: the line, how many, what it can be, the evidence (the
cheapest quote and its delivery, the machine it needs), and your
recommendation with its reason. Then ask the user to choose. Record nothing
until they say yes to the exact list, line by line.

Write with PartCAD's own module, using the Python that runs `pc` (the
interpreter on the first line of `command -v pc`, or `poetry run python` in a
checkout). It is the one definition of the path, the escaping and the format,
the same one the IDE's copy follows. Merge, so that switches flipped in the IDE
survive:

```sh
python - <<'EOF'
from partcad_utils import garage
top = "//pkg:robot"                       # the object's full name
choices = garage.load_bvb(top)
choices.update({"//pkg:panel": garage.BUILD, "//pkg:screw": garage.BUY})
print(garage.save_bvb(top, choices))      # the file it wrote
EOF
```

A standalone bundle has no Python to import that from. There, ask the user to
flip the switches in the IDE (§7), which is the other way the code supports.
Only if there is no IDE, write the same JSON by hand at
`~/.partcad/garage/default/bvb/` + `urllib.parse.quote(<full name>, safe="")` +
`.json`. Values other than `build` and `buy` are dropped when the file is read.
Taking a line back to its default is removing its key, again only on the
user's word.

## 6. Check it

```sh
python -c 'from partcad_utils import garage; print(garage.load_bvb("//pkg:robot"))'
mkdir -p <dir>
pc --no-ansi instructions -t html -r -b --ignore-manufacturability -O <dir> <assembly> 2>&1
```

Each line chosen *build* now has its "Make" page in the book, and each sub-
assembly chosen *build* has its steps. A line chosen *buy* has neither.

## 7. Show it in the IDE

In an IDE (`TERM_PROGRAM` is `vscode`, or `pc --no-ansi ide state` answers
rather than saying no IDE is running), open the tab after writing, so that it
reads the new file. A tab left open from before still holds the old choices,
and its next switch would write them back. The user can check every switch
there and flip any of them:

```sh
pc --no-ansi ide view --manufacturing-bvb <object> 2>&1
pc --no-ansi ide view --manufacturing-build <object> 2>&1    # what building it now takes
```

## 8. Report

The table of lines with the choice now saved for each, and which of them were
fixed rather than chosen. Name the file written. List the lines that are
Incomplete and what would fix them. Remind the user that `pc bom` and quotes
still count every line that can be bought as bought.
