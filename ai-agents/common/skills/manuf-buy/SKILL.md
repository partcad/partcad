---
name: manuf-buy
description: Work out what has to be procured for a PartCAD part, assembly or scene and what it costs - the bill of materials (`pc bom`), who can supply each line (`pc supply find`), quotes with prices, packs and delivery (`pc supply quote`, `--cheapest`), the providers there are (`pc list providers`, `pc supply caps`), and signing in to a store that needs the user's own account (`pc login`, DigiKey, Mouser, Octopart, McMaster-Carr). It quotes and never orders. Use for /pc:manuf-buy or when the user asks for a BOM or parts list, what to buy, where to buy it, who sells a part, how much it costs, or for a quote. To place an order use /pc:manuf-buy-order; to decide what to make instead of buy /pc:manuf-bvb.
---

# pc:manuf-buy
Say what has to be bought, from whom, and for how much. `$ARGUMENTS` names the
object, and how many of it are to be made.

This skill **never orders**. A quote spends nothing; an order is
`/pc:manuf-buy-order`, and only on the user's explicit word.

## 1. Work out which case you are in

- What the object is: `pc --no-ansi info <object> 2>&1`. `pc bom` and
  `pc supply` take parts, assemblies and scenes.
- How many are to be made. Ask if the user has not said: packs and price breaks
  depend on it.
- Where it can be bought. A part is bought by its `vendor:` and `sku:` (with
  `count_per_sku:` for a pack, or through an alias). A package names the
  stores it buys from under `suppliers:`, written from its own point of view:

  ```yaml
  suppliers:
    myGarage:                     # a provider of this package
    ../provider_store:myGarage:   # one next door
    //vendor/store:myGarage:      # one anywhere
  ```

  A part on its own is looked for at its own package's suppliers. A part inside
  an assembly is looked for first at the assembly's package's suppliers, then at
  its own package's.

## 2. Make sure PartCAD is available

Resolve a command as `/pc:sys-init` does (`pc`, then `partcad`, then
`python -m partcad_cli.click.command`). If none is found, stop and run
`/pc:sys-setup executable` first. Pass `--no-ansi` and read both streams
(`2>&1`).

## 3. The bill of materials

```sh
pc --no-ansi bom <object> 2>&1
pc --no-ansi bom --json <object> 2>&1               # {"assembly", "items": [...], "total", "totalSoftware"}
pc --no-ansi bom -p <name>=<value> <object> 2>&1    # for one set of its parameters
pc --no-ansi bom -P <package> <object> 2>&1
```

Each item has `name`, `kind`, `count`, `desc`, `vendor`, `sku`,
`count_per_sku`, `item_in_sku` and `cmf`. The kind is one of:

- `part`: bought.
- `stock`: what a made part is cut from.
- `assembly`: sold assembled, one line.
- `software`.

A printed or molded part needs nothing bought and is not listed. `-s` is
accepted and changes nothing.

`pc bom`, `pc supply find` and `pc supply quote` follow the Build vs Buy choices
(`/pc:manuf-bvb`) saved for the object they name. A line the user chose to build is
listed, looked for and quoted as what it is made of: a part as its stock, a
sub-assembly as its own lines. Anything that can be both and was not chosen is
bought. `pc --no-ansi manuf bvb <object> 2>&1` shows the choices; say which ones the
list follows. They belong to that one object: a line named on its own is quoted
as bought, whatever was chosen for it in an assembly. A scene has none of its
own, and `pc manuf bvb` refuses one: skip it there, and everything that can be bought
is.

## 4. Who supplies it

```sh
pc --no-ansi list providers 2>&1                           # this package's
pc --no-ansi list providers '<package>...' 2>&1             # and every package below it
pc --no-ansi supply find --list <object>#<count> 2>&1       # who would be asked; asks nobody
pc --no-ansi supply find <object>#<count> 2>&1
pc --no-ansi supply find --json --ignore-missing <object>#<count> 2>&1
pc --no-ansi supply caps -p '<package>:<provider>' 2>&1    # a manufacturer's capabilities
pc --no-ansi supply open --no-browser --json -p '<package>:<provider>' <object> 2>&1   # the item's page there
```

A spec is `<object>#<count>`; give several, separated by spaces. The count
defaults to 1. The `object[[,material],count]` in the help is not what is
parsed: write `#`.

- `-r` breaks every assembly down to its parts, instead of stopping at one sold
  assembled.
- `--provider <provider>` asks one provider only.
- `--list` names the providers that would be asked, whether or not they have the
  item, without running any. Use it to see who there is, not who sells it.
- `(4 of 10)` after a supplier is what it has of the line: the quote takes those
  from it and the rest from the suppliers after it. `--json` leaves it out.
- `--ignore-missing` names what nobody supplies instead of failing. In
  `--json`, such a line is `{}` where a supplied one is a list.
- `--qos <text>` is handed to providers as it is. PartCAD gives it no meaning,
  so use it only where a provider documents one.
- `supply open` opens the supplier's inventory in the user's browser, on the
  object if one is named. With `--no-browser` it only prints the address, which
  is what to give a user who is not at this machine. Not every supplier has one:
  `--json` then answers `"unsupported": true`, and `"login": true` for one the
  user has to `pc login` to first.
- `supply caps` works for a `manufacturer`. On a `store` it fails with a
  traceback.

## 5. Quotes

```sh
pc --no-ansi supply quote <object>#<count> 2>&1
pc --no-ansi supply quote --cheapest --ignore-missing --json <object>#<count> 2>&1
pc --no-ansi supply quote -p <provider> -r <assembly>#<count> 2>&1
```

`--cheapest` prices every way each part can be ordered (its own SKU, and every
pack or store its aliases name) and takes the cheapest. It fails when no
supplier has the quantity. `-q <text>` is `--qos`. The JSON is one entry per
supplier:

```json
{"<supplier>": {"cart": {"parts": ..., "qos": ..., "skus": [...]},
                "result": {"price": 12.5, "currency": "USD", "expire": 1765000000,
                           "cartId": "123456", "etaMin": ..., "etaMax": ...}}}
```

- A line can be in the cart of more than one supplier, each with its own share in
  `count`: `:screw#6 (of 10)` in the listing. Say who supplies how many, and add
  the shares up before saying that a line is covered.
- `expire`, `etaMin` and `etaMax` are Unix times; say them as dates.
- `price` is the whole cart, in `currency`.
- `cart.skus` says how many of each SKU to order, packs rounded up.
- A distributor's quote may add `lines`: per SKU, the packs, the quantity, the
  price and unit price, and whether it is in stock.
- `cartId` is what an order would refer to. It is `None` from a store that has
  no carts.
- **An entry with no `result` is not there yet, or failed.** Its `status` says
  which: `pending` (the supplier is at work on it, or gives no more prices for
  now), `connecting`, or `failed`, with `message` or `error`. It is not an error of
  the command, and not "no price": say how far it is. Run the same command again
  after `retryAfter` seconds; it goes on from there. `--wait` waits instead, which
  can be hours: only with the user's yes, and in the background.
- **The user's shop keeps every quote** until it runs out (`expire`, or a week), and
  the same command answers from it without asking the supplier again. So a price
  can be days old. `pc --no-ansi supply quote --list` shows what is kept, and
  `--refresh` asks anew: do that before anything is ordered.

What a quote sends: to a store, the vendors, SKUs and counts. To a
`manufacturer`, the part's model, its making settings and the `user:` section
of `~/.partcad/config.yaml` (names and address), because it ships what it
makes. Ask before quoting a manufacturer that is not the user's own package.

## 6. A store that needs the user's account

DigiKey, Mouser, Octopart and McMaster-Carr are PartCAD packages with a store
(`:digikey`, `:mouser`, `:octopart`, `:mcmaster`) and a catalogue of the same
range (`:digikey_repo` and so on). They are not in the public index yet.

1. Add one to the package as a dependency with `/pc:ops-deps-add`, from its
   repository under `https://github.com/partcad/`:
   `partcad-svc-commerce-digikey`, `partcad-svc-commerce-mouser`,
   `partcad-svc-commerce-octopart`, or `partcad-svc-commerce-mscmaster-carr`
   for McMaster-Carr (that is how it is spelled).
2. Put it under `suppliers:`.
3. The store and the catalogue keep their keys apart, so sign in to both.

Each needs the user's own API account, and signing in is the user's:

```sh
pc --no-ansi login --check '<package>:digikey' 2>&1   # do the saved credentials work?
pc --no-ansi login --agent '<package>:digikey' 2>&1   # exit 3: prints what the user has to do
pc login '<package>:digikey'                          # the user, in a browser
```

`--agent` (or `--non-interactive`) opens nothing. It prints where to sign in and
what to copy, and exits 3. The user then hands the values over with
`--set NAME=VALUE`, or runs the browser sign-in themselves. `--manual`,
`--browser` and `--timeout` adjust the browser sign-in. Credentials are saved
in `~/.partcad/config.yaml`.

Run `--set` only with values the user gave for that purpose. Never write a
credential into a package, a log or the conversation's summary.

These four stores quote but cannot take an order. Their cart is a list to paste
into the store's own website (`/pc:manuf-buy-order`).

## 7. Check it

- Every BOM line is either quoted, or named as supplied by nobody.
- The quantities quoted are the count per product times the number of products,
  rounded up to whole packs.
- The totals add up, and the quote has not expired.

## 8. Show it in the IDE

In an IDE (`TERM_PROGRAM` is `vscode`, or `pc --no-ansi ide state` answers
rather than saying no IDE is running):

```sh
pc --no-ansi ide view --manufacturing-bom <object> 2>&1
pc --no-ansi ide view --manufacturing-buy <object> 2>&1    # every supplier of every line, priced
```

## 9. Report

One row per line: the item, how many are needed, how many will be ordered
(packs), the supplier, the unit and line price, and the delivery window. Then
the total per supplier, when each quote expires, and every line nobody
supplies, with what would fix it: a supplier, a `vendor:`/`sku:`, or making it
(`/pc:manuf-add`, `/pc:manuf-bvb`). Nothing has been ordered; to order, use
`/pc:manuf-buy-order`.
