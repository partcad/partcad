---
name: manuf-bvb
description: Help the user decide, line by line, which parts, stock and sub-assemblies of a PartCAD assembly or part they will build and which they will buy - from what each line can be (a vendor and SKU, a `manufacturing:` section, both or neither), who supplies it and at what price (`pc supply find`, `pc supply quote`) and how many are needed - and record the choices the user makes where the IDE's Manufacturing > Build vs Buy tab and `pc instructions` read them. Use for /pc:manuf-bvb or when the user asks whether to make or buy, build vs buy, what to print and what to order, or to switch a part to built or bought. To declare how a part is made use /pc:manuf-add; for the bill of materials and quotes /pc:manuf-buy; for the instructions that follow from the choices /pc:manuf-assy-instructions.
---

# pc:manuf-bvb
Work out, with the user, what they build and what they buy. `$ARGUMENTS` names
the assembly or part, and how many of it are to be made.

The choice is the one input to manufacturing that is not in the package. The
package says what *can* be bought and how what can be made is made. Which of
the two this user does depends on the machines and the time they have, so it is
kept on their machine, and two people can build one product differently. `pc manuf bvb`
records a choice and never makes one: it is nobody else's to guess. This
skill gathers the evidence, recommends, and records **only what the user said
yes to**.

Where it lives, one file per object the tab was opened on:

```
~/.partcad/shops/default/bvb/<the object's full name, percent-escaped>.json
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
- `default` is the shop every user has. One who keeps several (`pc manuf shops
  list`) chooses in the one in use. To work in another, put `PC_SHOP=<alias>` before
  **every** command below, `tools list`, `bom`, `supply` and `instructions` included:
  `--shop` is an option of `pc manuf bvb` and `pc manuf tools` alone, and moves only
  the one command it is given to.
- It decides more than what is ordered: a printed part that is built is routed and
  analysed for the default printer of the shop (`/pc:manuf-tools`), and one that is
  made to order for the printer of the first service that would make it, where that
  service names one. One bought by its vendor and SKU is taken as it is declared.
- **Read by:** the IDE, which reads the file each time its Build vs Buy tab is
  shown and rewrites the whole file on every switch; `pc manuf bvb`; `pc bom`,
  `pc supply find` and `pc supply quote`, which list and quote what a built line
  is made of; `pc instructions`; `pc qual test`; and the MCP server's `bom`,
  `qual_test` and `instructions` tools, and its `execute` with a method that takes
  them, such as `supply.find` and `supply.quote.cart`.

## 1. Work out which case you are in

- Only parts and assemblies are built or bought. Check with
  `pc --no-ansi info <object> 2>&1`.
- Its full name is in the line `Bill of materials of //pkg:robot:` that
  `pc --no-ansi bom <object> 2>&1` logs, and in the `assembly` field of
  `pc --no-ansi bom --json <object> 2>&1`.
- Ask how many are to be made if the user has not said. It changes the answer:
  packs, price breaks and the time a machine takes all scale with it.
- See which machines the user has: `pc --no-ansi manuf tools list 2>&1`. Ask, if it
  lists none (a printer, a router, a laser), unless they already said, and offer
  `/pc:manuf-tools` to record them. "Build" needs one.

## 2. Make sure PartCAD is available

Resolve a command as `/pc:sys-init` does (`pc`, then `partcad`, then
`python -m partcad_cli.click.command`). If none is found, stop and run
`/pc:sys-setup executable` first. Pass `--no-ansi` and read both streams
(`2>&1`).

## 3. List the lines and what each can be

```sh
pc --no-ansi manuf bvb --json <object> 2>/dev/null
```

Each of `lines` has `name`, `kind`, `count` (how many one product needs),
`choice` (`build`, `buy`, or null where it is *Incomplete*), `fixed`, `reason`
(why it is fixed or incomplete), `vendor` and `sku`. A line that is not `fixed`
can be both, and is what there is to choose. What a sub-assembly is made of is
listed unless the sub-assembly is bought. The object itself is a line when it is
sold as it is: while that line is `buy`, `pc supply` buys it whole, whatever the
others say.

With PartCAD's MCP server, `execute(method="manufacturing.tree",
params={"object": "<object>"})` answers the tree these are drawn from, with the
packs a line is sold in (`offers`) and what a made part is cut from (`stock`).

## 4. Gather the evidence for each line that can be both

```sh
pc --no-ansi supply find --ignore-missing <part>#<count> 2>&1
pc --no-ansi supply quote --cheapest --ignore-missing --json <part>#<count> 2>&1
pc --no-ansi design cam --json -O <scratch dir> <part> 2>&1      # what building it takes
```

`<count>` is the count per product times the number of products. Quoting
follows `/pc:manuf-buy` (what a quote sends, and to whom). For building, weigh
whether the user has the machine, the stock line's price, and what `pc design cam`
says: the filament length, the passes and the cut length. Its log names the printer
the route is for. A line nobody chose is bought, so that may be a service's printer,
whose route is no evidence for printing it here: say so, and offer to choose `build`
and route it again. `pc design cam <part>` reads the choice made for the part itself,
and not one made for it in an assembly's table, so that is the one to record
(`pc manuf bvb --build <part> <part>`), beside the assembly's. Do not record either
without a yes. A part that has a
problem (its `reason`, or a failing `pc qual test -f manufacturability`) cannot
really be built until `/pc:manuf-add` fixes it.

## 5. Recommend, ask, and record

Show one row per line: the line, how many, what it can be, the evidence (the
cheapest quote and its delivery, the machine it needs), and your
recommendation with its reason. Then ask the user to choose. Record nothing
until they say yes to the exact list, line by line.

```sh
pc --no-ansi manuf bvb --build panel --buy screw <object> 2>&1
```

Both options may be repeated, and a line is its full name or its name alone.
What was chosen for the other lines stays, except inside a sub-assembly that is
now bought: those choices are forgotten, and named under `forgotten` with
`--json`. Tell the user which. A choice that would not be followed
(`--build` for a line that can only be bought, or anything for one inside what is
bought) is refused, with the reason, and then nothing is saved: fix the package, or
drop the line. `--reset <line>` takes a line back to its default, again only
on the user's word.

A sub-assembly that was bought hid what it is made of. Once one is saved as
*build*, list the lines again (step 3). For every line that is new and can be
both, go through steps 4 and 5 again: the user has not seen it, and it is bought
until they choose. Repeat until nothing new appears.

## 6. Check it

```sh
pc --no-ansi manuf bvb <object> 2>&1
pc --no-ansi bom <object> 2>&1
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
fixed rather than chosen. List the lines that are
Incomplete and what would fix them.
