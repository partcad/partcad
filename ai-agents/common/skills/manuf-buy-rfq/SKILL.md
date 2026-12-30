---
name: manuf-buy-rfq
description: Write a request for quotation for the lines of a PartCAD part or assembly that a supplier PartCAD cannot ask itself is to make - a machine shop, a print bureau, a contract manufacturer - as a folder holding a cover sheet, one CSV row per line (quantity, method, material, finish, stock, tolerance, size, mass, hash and qualification verdict), a STEP file, a drawing (`//builtin/draft`) and, for a printed part, a mesh of each, the assembly and its instructions when the supplier assembles it, the currency and the delivery country and city the user's configuration gives (`pc system locale`), and a manifest naming the revision and the command behind every file. Use for /pc:manuf-buy-rfq, or when the user asks for an RFQ, a request for quote, a drawing package, a technical data package or anything to send to a shop - including when a sourcing skill of another plugin, such as Claude for Manufacturing, needs the design files. It sends nothing and orders nothing. For quotes from the stores and manufacturers PartCAD can ask use /pc:manuf-buy.
---

# pc:manuf-buy-rfq
Write what a supplier quotes from. `$ARGUMENTS` names the object, and may say
how many are to be built, which lines go out (every made one, or "the CNC
parts", "only the sheet metal"), and where the folder goes.

`/pc:manuf-buy` asks the suppliers PartCAD has a provider for, and gets prices
back. Most shops have none: they are sent files and a cover sheet, and answer
by email. This skill writes that request.

A supplier quotes what is in front of them, so nothing in it may be a guess.
Every number comes out of PartCAD, from the object as it is at one revision,
and anything PartCAD does not know is written as *not stated*. An empty field
is how the person sending the request learns the design is incomplete; a
filled-in one is how the supplier learns it, after quoting the wrong thing.

The folder is for a person to review and send. Do not email it, upload it, or
run `pc supply order`.

## 1. Settle what is asked

- **The object**: a part or an assembly. `pc --no-ansi info <object> 2>&1`.
- **The quantity**: how many of it are to be built. Ask if it was not said: a
  shop's price turns on it more than on anything else.
- **Which lines go out**: every line made from its model that the user is not
  making in their own shop (§4), or those whose `method` the user named.
- **The destination**: a directory. Ask if it was not given, and suggest the
  folder the user's other tools read: a synced SharePoint or OneDrive folder
  when Claude for Manufacturing is to work from it. Otherwise
  `./out/rfq/<object>-<YYYY-MM-DD>/`. With only the `partcad` MCP server (no
  shell), it has to be inside the workspace the server serves. Each request is
  written into a directory of its own that is empty or does not exist yet: files
  of an earlier run left in `lines/1/` would read as line 1 of this one. When the
  directory has anything in it, pick another name (`-2`, `-3`, ...) or ask the
  user before clearing it; never clear it unasked.

## 2. Make sure PartCAD is available, and name the revision

Resolve a command as `/pc:sys-init` does (`pc`, then `partcad`, then
`python -m partcad_cli.click.command`). If none is found, stop and run
`/pc:sys-setup executable` first. Pass `--no-ansi` and read both streams
(`2>&1`). Without a shell, the MCP server's tools do the same: `info`, `bom`,
`design_export`, `design_render`, `assembly_instructions`, `qual_test`,
`ops_rev_status`, and `execute` for anything else.

```sh
pc --no-ansi version 2>&1
pc --no-ansi ops rev status 2>&1                       # what of the package is staged, and what is not
git -C <package dir> rev-parse HEAD                    # the commit
git -C <package dir> describe --tags --exact-match 2>/dev/null
```

A request sent from changes nobody committed describes a state nobody can go
back to, and `/pc:ops-impact-ecn` cannot later say what changed since. When
`ops rev status` shows anything of the package not committed, say so and ask
whether to go on. Suggest making a revision first (`pc ops rev new`, which runs
lint and the qualification tests: `/pc:ops-impact` §7 says how), and tagging
the commit the request goes out from (`rfq/<object>/<date>`). Do neither
yourself.

## 3. Where the user is

A shop quotes for a place as much as for a part: what it charges to deliver,
in which money, how long it takes, whether duties apply. PartCAD knows where the
user is when they have said so, from the IDE's first-start form ("PartCAD:
Region, Address and Location") or `pc system locale set`:

```sh
pc --no-ansi system locale show --json 2>/dev/null
```

It runs on this machine and asks no daemon, so the MCP server has no tool for
it: without a shell, ask the user for the country, state and city to deliver
to, the currency and the language, and assume none of them. Read `resolved`: the `country`
(ISO 3166-1), the `currency` (ISO 4217) and the `language`, each worked out from
the address or the locale where nothing was written; `configured.address`, the
user's address (`line1`, `line2`, `city`, `stateCode`, `zipCode`,
`countryCode`); and `manufacturingOrders`, whether they said they order
manufacturing (`place`). An address only for deliveries is `user.shippingAddress`
in `~/.partcad/config.yaml`; deliver to it when it is set, taking each field it
leaves out from the same field of `user`.

What goes into the request is what PartCAD itself tells a supplier's plugin,
and no more: the **country**, the **state** and the **city** to deliver to, the
**currency** to quote in, and the **language** to answer in. The street, the
ZIP code, the user's name and their contacts go to a supplier too, in the end,
but only when the user says to put them in: ask, and leave them blank
otherwise. The `location` -- latitude and longitude -- never goes into the
request, the manifest or anything you send anywhere: PartCAD keeps it to choose
between a provider's shops, and tells nobody where the user is.

Use it, too, to choose between shops. When the user has several in mind and has
given where each is, say which is nearest -- as the crow flies, from the
`location` where one is configured, otherwise from the cities -- since a
nearer shop ships for less and sooner; and say when one is in another country
than the user, where duties and the Incoterms are for the sender to settle. Do
not look for shops near the user on the web, or anywhere else outside this
machine, unless they ask you to, and then by their city, never their
coordinates.

When `resolved.country` is empty, nobody has said where the user is: leave the
delivery and the currency blank, list them under *Open items*, and tell the user
they can set them with `pc system locale set --country <CC> --city <city>
--currency <CUR>` or the IDE's form. Do not run `pc system locale locate`, and never turn
`locationAccess` on: asking this computer where it is is the user's to allow.

## 4. The lines

```sh
pc --no-ansi manuf bvb --json <object> 2>/dev/null
```

Each of `lines` has `name`, `kind`, `count` (how many one product needs),
`choice` (`build`, `buy`, or null where it is *Incomplete*), `fixed`, `reason`,
`vendor` and `sku`. The choices are the user's, saved on this machine in the
shop they use (`~/.partcad/shops/<shop>/`, `default` unless `PC_SHOP` names
another) by the IDE's Build vs Buy tab or `pc manuf bvb` (`/pc:manuf-bvb`); a line
that can be both and was never chosen is bought. Do not change a choice to make
a request come out differently: ask. Run every command with the same `PC_SHOP`.

What goes out is every line that somebody has to *make* from its model, and
that the user is not making themselves:

- a part chosen `buy` that has no `vendor` and `sku`: it is **made to order**,
  from its model, by a manufacturer. `/pc:manuf-buy` quotes it where a
  manufacturer provider of the package would make it; this request is for the
  shops that have none, or for a second price;
- a line the user builds -- chosen or fixed `build` -- that their shop has no tool
  for. `pc --no-ansi manuf tools list --json 2>/dev/null` lists the shop's tools by type
  (`3d-printer`, `cnc`, `laser`, `drill`, ...); a part whose `manufacturing:`
  method needs a type the shop lacks is one to offer for the request. Offer it;
  do not send it out unasked, since the user may have the machine and not have
  recorded it (`/pc:manuf-tools` records it);
- any line the user names.

Multiply each `count` by the quantity. A line whose `choice` is null is not
dropped: it goes under *Open items* with its `reason` -- unless the reason is
that it, or its package, is declared `manufacturable: false` and `pc bom` buys
it by its vendor and SKU, which makes it a bought line like any other. A line bought by its
vendor and SKU is not a shop's to make, and goes in only as §6 says.

With the MCP server only, `execute(method="manufacturing.tree",
params={"object": "<object>"})` is the tree these lines are counted from (a
node per placement; stop at what is bought), and the top of `/pc:manuf-bvb` says where
the choices are saved. A part that is made to order is one the tree says can be
both bought and built and that carries no vendor and SKU of its own.

Then ask whether each line can be made at all:

```sh
pc --no-ansi qual test -f manufacturability <line> 2>&1
```

Read the verdict from the exit status, not from the log: a check can fail
without logging an error, and a run that did not pass exits non-zero and ends
with `Qualification failed: <the checks>`. A warning is a finding, not a
failure. A failing line goes under
*Open items*, not into the request as if it were fine. The run rewrites the
package's qualification receipt (§5); leave that for the user to commit.

## 5. What each line is

```sh
pc --no-ansi info <line> 2>&1
pc --no-ansi ops hash <line> 2>/dev/null
```

Take each field from what PartCAD reports, never from a description or a
picture:

| Field | Where |
| --- | --- |
| method | `manufacturing.method` in `CONFIGURATION` (`subtractive`, `additive`, `forming`, …) |
| stock | `manufacturing.source`: what it is cut from |
| material | `Material`, its formal and full names; the bare reference when it resolved to nothing |
| finish, colour | `CMF`; a colour marked `displayOnly` is how it is drawn, not a requirement |
| tolerance | the `tolerance` parameter, in millimetres |
| size | `BoundingBox.size`, in millimetres |
| volume | `Volume`, in mm³ |
| mass | `MassProperties.mass`, with its `source`; "unknown" where it says so |
| hash | `pc ops hash`: what the line is made of, which moves when anything it is made of does |
| qualified | the line's entry in the package's receipt, if its `hash` is the one `pc ops hash` printed, and otherwise "not qualified as it is"; see below |

The receipt is `partcad-qual.yaml` beside the package's `partcad.yaml`, unless
the package's `qual: receipt:` names another file, or says `false`, in which case
there is none and every line is "no receipt". An entry's `verdict` sums up the
tests recorded for that hash and nothing else: after §4 ran manufacturability
alone on a line nothing qualified before, `passed` means *manufacturability
passed*, and even a full run passes with checks `skipped` or `warned`. So
write which tests it stands for: `passed (full)` only when the full `pc
--no-ansi qual test <line>` ran on this hash in this task and every test in the
entry is `passed` or `not-applicable`; otherwise the names of the tests it
records as passed (`passed: manufacturability`), and `failed: <the tests>`
whenever one failed. Every `skipped` and `warned` test goes under *Open items*,
named. Run the full test first when the user wants the request to say a line is
qualified.

A line with parameters is read, exported and drawn with the same values each
time: `-p <name>=<value>`, or the name `"<line>;<name>=<value>"`, quoted.

The requirements a maker has to honour (a load it takes, a fit, a surface) are
in `pc --no-ansi req list --json <line> 2>/dev/null`. Quote them in the cover
sheet as they are written.

## 6. Write the files

The layout is fixed, so whatever reads it next (a person, or a sourcing skill
comparing bids) finds the same thing each time:

```
<destination>/
  cover.md          the request, for a person to read and send
  lines.csv         one row per line
  manifest.json     where everything came from
  lines/<n>/         everything of line <n> of lines.csv, one directory a line:
                     <name>.step, and <name>.3mf for a printed part;
                     <name>.draft.pdf and <name>.draft.dxf; <name>.png, an isometric picture
  assembly/          only when the supplier assembles: the STEP and the instructions
```

A file is named after its object, so two lines of one name from different
packages -- a `bracket` of `//pkgA` and one of `//pkgB` -- would write the same
file over each other in one directory. Hence a directory per line, by its
number in `lines.csv`. `-O` expects the directory to exist: `mkdir -p` it first.

```sh
mkdir -p <destination>/lines/<n>
pc --no-ansi design export -t step -O <destination>/lines/<n> <line> 2>&1
pc --no-ansi design export -t 3mf -O <destination>/lines/<n> <line> 2>&1          # additive only
pc --no-ansi design render -t //builtin/draft:pdf -O <destination>/lines/<n> <line> 2>&1
pc --no-ansi design render -t //builtin/draft:dxf -O <destination>/lines/<n> <line> 2>&1
pc --no-ansi design render -t png --view iso -O <destination>/lines/<n> <line> 2>&1
```

Record in `lines.csv` and `manifest.json` the path of each file as it was
written -- list the directory rather than predicting the name.

`//builtin/draft` is PartCAD's own drawing: front, top and right views and an
isometric one on an ISO sheet with a title block, the overall size and every
size of hole dimensioned, measured on the model. It needs nothing from the
index. It is not a fully toleranced drawing, and the cover sheet says so: **the
STEP file is the master**. Where the user wants more dimensions, a drawing
package of the index draws the sheet instead (`-e
//pub/feature/render/draftwright`, as `/pc:des-render` describes); it needs a
network the first time, and may exit non-zero having written a usable file, so
check for the file. Never draw or annotate one yourself.

A part cut from a sheet along a sketch is cut along the sketch: export it too
(`pc --no-ansi design export -t dxf -O <destination>/lines/<n> <sketch>`, in the
line's own directory), and say
which part it is the outline of. A machine program (`pc design cam`) is the
shop's business, not the request's, unless the user asks for one.

When the supplier is to assemble it as well:

```sh
mkdir -p <destination>/assembly
pc --no-ansi design export -t step -O <destination>/assembly <assembly> 2>&1
pc --no-ansi instructions -r -b -t pdf -O <destination>/assembly <assembly> 2>&1
```

and add the bought lines to `lines.csv` as `buy`, with their `vendor` and
`sku`, so the supplier can say whether they source them too.

### `lines.csv`

```
line,part,description,make_or_buy,quantity_per_build,quantity,method,material,finish,colour,stock,tolerance_mm,size_x_mm,size_y_mm,size_z_mm,volume_mm3,mass_g,vendor,sku,hash,qualified,step,drawing,mesh
```

`part` is the full name (`//package:part`), with its parameter values when it
has any. Paths are relative to the destination. An empty cell is something
PartCAD does not know.

### `cover.md`

In this order:

1. What is requested: the object, its description, the quantity, the revision
   (commit, tag if any, and whether anything was uncommitted).
2. Where it goes and in what terms (§3): deliver to the city, state and
   country; quote in the currency; answer in the language; every dimension in
   millimetres -- worth saying to a shop in a country that works in inches. The
   street, ZIP code and contact only where the user said to put them in.
3. A table of the lines: part, quantity, method, material, finish, tolerance,
   drawing, qualified.
4. The requirements each line is held to, quoted.
5. **Open items**: every line that is *Incomplete* or failed a check, every
   field not stated that matters to its method (a tolerance for a machined
   part, a material for anything), a delivery country or currency nobody has
   configured, and anything uncommitted.
6. Left for the sender, as blanks: the date the quote is due, the delivery
   date, inspection and certificates required, payment terms, the Incoterms and
   who pays shipping and duties when the shop is in another country, and
   whatever of the address and contact the user kept out.

### `manifest.json`

```json
{
  "kind": "manuf-buy-rfq",
  "created": "<UTC time, ISO 8601>",
  "partcad": "<pc version>",
  "package": "<//package>",
  "object": "<name, with parameter values>",
  "quantity": 10,
  "deliverTo": {"country": "NL", "state": null, "city": "Amsterdam"},
  "currency": "EUR",
  "language": "en",
  "revision": {"commit": "<sha>", "tag": "<tag or null>", "uncommitted": false},
  "lines": [{"name": "//package:bracket", "hash": "<pc ops hash>", "qualified": "passed: manufacturability"}],
  "files": [
    {"path": "lines/1/bracket.step", "of": "//package:bracket", "line": 1,
     "command": "pc --no-ansi design export -t step -O <destination>/lines/1 bracket"}
  ],
  "open": ["<each open item, as in cover.md>"]
}
```

Every file is listed with the command that wrote it, so anyone can write it
again from the same commit, and a skill reading the folder can say where a
figure came from. `deliverTo` holds what §3 lets a request carry and nothing
finer: never the `location`. The hashes are what `/pc:ops-impact-ecn` later compares with:
a line whose hash has moved is one the supplier quoted in a form it no longer
has.

## 7. Report

Where the folder is, how many lines it holds and of what; the open items first,
since they are what the user settles before sending; and any drawing that could
not be made. Do not call the request ready to send while anything is open.
