---
name: manuf-cost
description: Lay out what building N of a PartCAD part or assembly costs, as the basis an estimator quotes a customer from - what is bought, at the prices suppliers gave (/pc:manuf-buy), what is made and the cost drivers of each part (method, material, stock, size, mass, tolerance, the cutting length of its route), how many assembly steps it takes, and what is still unknown - as a costing CSV, a cost-basis sheet and a manifest naming the revision and the command behind every figure. Use for /pc:manuf-cost, or when the user asks what it costs to build something, for a cost roll-up, a costed bill of materials or an estimate, or when a quoting skill of another plugin, such as Claude for Manufacturing, needs the product's cost drivers. It leaves rates, margins and prices nobody gave blank, claims no total, and never orders.
---

# pc:manuf-cost
Gather what an estimator needs to put a price on building a product.
`$ARGUMENTS` names the object and how many are to be built, and may say where
to write.

This is the selling side. `/pc:manuf-buy` finds out what the bought lines cost;
`/pc:manuf-buy-rfq` asks a shop what the made ones would; this adds up what
building the product takes, made and bought, so somebody can quote it.

**PartCAD knows quantities, materials, sizes, masses and how parts are made. It
does not know a labour rate, a machine rate, an overhead or a margin, and
neither do you.** Leave each of those blank, and say so. A cost sheet with an
invented rate in it looks finished, and is the most expensive kind of wrong a
quote can be.

## 1. Settle what is asked

- **The object**: a part or an assembly. `pc --no-ansi info <object> 2>&1`.
- **The quantity**: ask if it was not said. Packs, price breaks and set-up make
  one of something cost more than a hundredth of a hundred.
- **Whether to ask suppliers for prices**: `/pc:manuf-buy` §5 says what a quote
  sends, and to whom. Ask before quoting a provider that is not the user's own.
- **Prices the user already has**: replies to a `/pc:manuf-buy-rfq`, a price list,
  earlier jobs. Use them, each with its source.
- **The destination**: as `/pc:manuf-buy-rfq` §1, defaulting to
  `./out/cost/<object>-<quantity>-<YYYY-MM-DD>/`.

## 2. Make sure PartCAD is available, and name the revision

As `/pc:manuf-buy-rfq` §2: resolve `pc`, pass `--no-ansi` and read both streams,
use the MCP server's tools where there is no shell, and record the PartCAD
version, the commit, a tag on it, and whether `pc ops rev status` shows anything
uncommitted. A quote is a promise about one revision; say which.

## 3. The lines

```sh
pc --no-ansi manuf bvb --json <object> 2>/dev/null     # every line, its count per product, and build or buy
pc --no-ansi bom --json <object> 2>/dev/null     # what is procured, given those choices
```

Sort every line into one of:

| kind | what | from |
| --- | --- | --- |
| `buy` | bought whole: a part, or a sub-assembly sold assembled | `pc bom`: kind `part` or `assembly` |
| `stock` | what a built part is cut from | `pc bom`: kind `stock` |
| `make` | a part built in the user's shop | `pc manuf bvb`: `choice` `build`, kind `part` |
| `made-to-order` | a part a manufacturer makes from its model | `pc manuf bvb`: `choice` `buy`, kind `part`, no `vendor` or `sku` |
| `assemble` | an assembly put together here | `pc manuf bvb`: `choice` `build`, kind `assembly` |
| `software` | a file the product ships with | `pc bom`: kind `software`; unpriced, like any line, unless the user gives a price -- zero included |

Both commands follow the user's Build vs Buy choices (`/pc:manuf-bvb`), in the
shop they use (`PC_SHOP`, `default` otherwise); say that they do, and which
lines were never chosen and so are bought. A line is *Incomplete* when its
`choice` is null and `pc bom` procures nothing for it -- neither the line itself
nor its stock: it goes under *Open items*, never into a subtotal. A null that
`pc bom` does list -- a part declared `manufacturable: false`, on itself or its
package, that has a vendor and SKU -- is a `buy` line like any other, priced
from the quote. A printed part names no stock, so no line of the bill of materials:
its material is its mass.

Multiply each count by the quantity. A bought line or a stock line is ordered
in whole SKUs, `ceil(count / count_per_sku)`. One piece of stock is counted per
part made from it, since PartCAD does not nest parts on a sheet yet, so a stock
quantity is an upper bound and the sheet says so.

## 4. What the bought lines cost

Follow `/pc:manuf-buy` §5 for the quote itself:

```sh
pc --no-ansi supply quote --cheapest --ignore-missing --json <object>#<quantity> 2>/dev/null
```

and take from it, per supplier, the `price` and `currency` of the cart, its
`expire`, `etaMin` and `etaMax`, `cart.skus` (how many of each SKU), and the
per-SKU `lines` where a distributor gives them. A line may be split between
suppliers, each with its own share, price and currency: keep every share as a
row of its own (§6), and add the shares' quantities up only to check that the
line is covered. A `made-to-order` line is priced by
the manufacturer that would make it, where the package has one that answers, or
by a shop's reply to a `/pc:manuf-buy-rfq`. Write a price into the sheet only from
a quote or from a figure the user gave, with its source and its date.

An entry without a `result` has no price yet (`status`, `/pc:manuf-buy` §5). Do not
leave the line out and do not count it as nothing: run the command again when its
`retryAfter` has passed, or put the line in the sheet as not quoted yet, and say so
beside the total.

Quotes come back in the supplier's currency. The user's own is
`resolved.currency` in `pc --no-ansi system locale show --json 2>/dev/null`
(see `/pc:manuf-buy-rfq` §3): name it at the top of the cost basis, keep every
price in the currency it was given in, and convert nothing -- an exchange rate
is a figure nobody gave you. Never run
`pc supply order`.

## 5. What the made lines are driven by

For each `make` and `made-to-order` line:

```sh
pc --no-ansi info <part> 2>&1
```

record the `method`, the material, the `stock`, the size (`BoundingBox.size`:
whether it fits a machine), the volume and the mass (material used, for a
printed or cast part) and the `tolerance` (machining time rises steeply as it
tightens), each as `/pc:manuf-buy-rfq` §5 says where to find it. A part whose
`manufacturing:` names a machine (`cnc:`, `laser:`, `drill:`, `fff:`) can say
how much it takes to make, without writing anything beside the package. Write
it into a scratch directory inside the workspace -- the MCP server's
`design_cam` refuses a path outside it -- and remove that directory afterwards:

```sh
mkdir -p ./out/.pc-cost/cam
pc --no-ansi design cam --json -O ./out/.pc-cost/cam <part> 2>&1
```

A **cutter's** route -- `cnc:`, `laser:`, `drill:` -- follows the part's own
section for that machine, whoever does the cutting: its figures are the part's
as declared, and go in as such.

A **printed** part's route is for one printer, and which one is decided by the
part's **own** Build vs Buy choice, not by the one made for it in the
assembly's table: `pc design cam <part>` takes the part alone, where a choice
nobody made is `buy`; a part made to order is then routed for the printer of
the manufacturer that would make it, and one built here for the default
printer of the user's shop. Read the part's own choice first (`pc --no-ansi
manuf bvb --json <part>`, its line for itself), and the printer the command's
log names. Put print figures in only labelled with that printer and with whose
it is, as the log states it -- a supplier's, or the default printer of the
user's shop (which a part nobody would make to order is routed for, whatever
its choice) -- and leave them out when the log names none,
which is what a built part gets from a shop with no default printer
(`/pc:manuf-tools` records one). Never record a choice to change any of that
without the user's yes (`/pc:manuf-bvb`).

Each entry's `stats` says what the machine does: for a cutter, the `passes`,
the `depth` and the `cut_length` in millimetres; for a printer (`fff`), the
`layers`, the `print_time` in seconds, the `filament_length` in millimetres and
the `volume` of material it lays down in mm³ (less than the part's own where the
infill is not solid). Naming a part that declares no machine is an error: skip
those.

For each `assemble` line, count the steps and the parts placed in its
instructions (`pc --no-ansi instructions -t html -O ./out/.pc-cost <assembly>`):
assembly time is quoted from those.

## 6. Write the files

```
<destination>/
  costing.csv       one row per line
  cost-basis.md     the summary an estimator works from
  manifest.json     where every figure came from
```

### `costing.csv`

```
line,item,kind,description,quantity_per_build,quantity,count_per_sku,order_skus,vendor,sku,supplier,price_per,unit_price,currency,price_source,price_date,expires,extended_price,method,material,stock,tolerance_mm,size_x_mm,size_y_mm,size_z_mm,volume_mm3,mass_g,cut_length_mm,print_time_s,filament_mm,assembly_steps,notes
```

One row per line, and per supplier's share where a line is split: such a line
has a row for each supplier, all with the same `line` and `item`, each with its
own `quantity`, `order_skus`, `supplier`, prices, `currency` and source.

`price_per` says what `unit_price` is the price of: `sku` for a line ordered by
SKU, where `extended_price` is `order_skus × unit_price`; `part` for a line with
no SKU -- a made-to-order part a manufacturer or a shop priced per piece --
where `order_skus` stays empty and `extended_price` is `quantity × unit_price`.
All three stay empty where nobody gave a price, and no price field is filled
whose `price_source` is empty; the cells that say what the line is (`item`,
`quantity`, `vendor`, `sku`, ...) are filled on every row, priced or not.

### `cost-basis.md`

1. What is being costed: the object, the quantity, the revision.
2. **Known costs**: the priced lines, with their subtotal per currency and
   supplier, and when each quote expires.
3. **Unpriced lines**: bought lines and stock nobody priced, with vendor, SKU
   and order quantity, ready to be asked about (`/pc:manuf-buy-rfq` for a shop).
4. **Make**: each built part with what drives its cost.
5. **Assemble**: steps and parts placed, per assembly.
6. **Open items**: *Incomplete* lines, fields not stated, anything
   uncommitted, and the stock quantities that are upper bounds.
7. **Left for the estimator**, as blanks: labour and machine rates, set-up,
   scrap allowance, overhead, margin, lead time, how long the quote holds.

Do not add the subtotals into a total for the product: the lines that happen
to have prices are not what building it costs.

### `manifest.json`

The shape `/pc:manuf-buy-rfq` §6 gives, with `"kind": "manuf-cost"`, the quantity,
and every quote listed with the command that asked for it and when.

## 7. Report

Where the files are; how many lines are priced, by whom, and until when; the
open items; and what is left for the estimator. Do not present any figure as
the cost of the product.
