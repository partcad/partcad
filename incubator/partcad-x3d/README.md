# partcad-x3d

[X3D Studios](https://x3dstudios.com) as a [PartCAD](https://partcad.org) manufacturer: parts printed in PLA, PETG, ABS,
ASA or TPU and shipped to 25 countries.

```shell
pc qual test -f manufacturability bracket   # would X3D print it?
pc login x3d                                # takes an API key of your account
pc supply quote -p x3d bracket#2            # X3D's own price, postage included
pc supply order -p x3d <the quote's id>     # shows the total, and asks
```

Import it under any name, and name it as a supplier of what you have printed:

```yaml
dependencies:
  x3d:
    type: git
    url: https://github.com/partcad/partcad-x3d
suppliers:
  x3d:x3d:
```

## What is printed is X3D's slice, not PartCAD's

X3D takes a model and slices it itself: it has no way to be sent G-code or a slicer's project. PartCAD is told so
(`takes: model`), and plans and analyses the part on `h2s`, the printer declared here, whose settings are the ones
OrcaSlicer publishes for the printer and the profile X3D says it slices with. That makes the analysis one of a print
*like* the one you get, not of the same program.

| Of the part's `fff:` settings | X3D                                                                         |
| ----------------------------- | --------------------------------------------------------------------------- |
| `layerHeight`, `nozzle`       | follows them                                                                |
| `infill`                      | follows it, from 10% to 100%                                                |
| `toolAxis`                    | the model is sent the way up it was analysed, with a note asking to keep it |
| `walls`, `topLayers`, `bottomLayers`, `infillPattern` | cannot be told: `pc qual test` warns where a part has other ones than X3D's profile |

X3D moves what it does not take to the nearest it does, and says what it applied: `quote` refuses to go on when that is
not what it sent.

## Colours

The package declares every colour X3D stocks, under the name X3D sells it by, and a part names one:

```yaml
parts:
  knob:
    parameters:
      color: {type: string, default: "x3d:silk-gold"}
```

A plain `red` or `black` is taken as well where X3D has one, though PartCAD counts it as a picture and not a colour that
can be had. A colour is only offered in the materials X3D stocks it in: silk gold is a PLA.

## Ordering

* **An order is of one model.** A cart of several parts is several orders, each with its own postage. The quote says so.
* **A new live key only makes payment links.** The order is then placed and not paid for, X3D prints nothing until it
  is, and PartCAD shows where to pay. Turn card payments on for the key on X3D's page to have it charge your card.
* **A test key (`x3d_test_...`) prints nothing and charges nothing**, and is the way to try all of this.
* `order` asks for each price again first and orders nothing above the total you agreed to. If X3D takes an order for
  more than it had just quoted, or one part of several fails, what was ordered is cancelled, and the message says how
  that went for each.
* Ordering the same quote twice is one order: each is asked for under a name made of the quote. So an order that was
  cancelled needs a new quote.
* PartCAD gives a plugin three minutes to answer. A cart of many parts can need more: `PC_PLUGIN_QUERY_TIMEOUT=600`, and
  if it is cut off, order the same quote again, which goes on where it stopped.

## Parameters

| Parameter         | Default    | Meaning                                                                   |
| ----------------- | ---------- | ------------------------------------------------------------------------- |
| `apiKey`          |            | What `pc login` keeps                                                     |
| `defaultColor`    | `Black`    | For a part that says no `color:`                                          |
| `shippingSpeed`   | `standard` | `express` and `overnight` are within the United States only               |
| `supportRemoval`  | `false`    | Have X3D take the supports off, for a fee                                 |
| `apiUrl`          |            | X3D's address, for a test against another                                 |

The address and the phone number come from the `user:` section of PartCAD's configuration. Without a country there, a
quote is for the United States and says so.

## What has not been checked

This was written from X3D's documentation as of 29 December 2026, and is tested against a made-up X3D that answers what
that documentation shows. **Nothing was sent to X3D itself**: no key was used, no price was quoted, and nothing was
ordered. Before relying on it, log in with a test key, quote `bracket` and order it.

Not known, and stated in none of this: which version of its slicer X3D runs, and how it cools what it prints. `h2s`
says nothing of cooling, so an analysis of warpage (`pc cae warpage`) needs the part's own figures.

## Development

`printing.py`, `conftest.py` and `test_printing.py` are copies: edit the ones in `incubator/_shared_print` of the
[PartCAD repository](https://github.com/partcad/partcad) and run `copy.sh` there.

```shell
pytest -c /dev/null --rootdir . .
```
