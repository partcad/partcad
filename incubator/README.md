# Incubator: PartCAD packages waiting for repositories of their own

A PartCAD plugin is a package, and a package belongs in a repository of its own that the
public index (`partcad/partcad-index`) pins. The packages here are not there yet: each
directory is one future repository, named as it will be, and moves out whole, with its
history:

```shell
git subtree split --prefix incubator/partcad-svc-commerce-digikey -b digikey
git push git@github.com:partcad/partcad-svc-commerce-digikey.git digikey:main
```

A repository needs what a directory here does not carry: a `LICENSE` (Apache 2.0, as the
scripts say), a `.gitignore` for `__pycache__/`, a `.gitattributes` with `* text=auto eol=lf`
where its tests hold a shared file to a digest (Git for Windows checks out CRLF otherwise, and
the digest differs), and a CI job running its `pytest`. The
index's `svc/commerce/partcad.yaml` then pins it beside the other stores (see
[Into the index](#into-the-index)). Nothing here is built, packaged or tested by
PartCAD's CI (the linters still read it); each package's tests are run by hand, as below.

## How a print warps

[`partcad-cae-dawn`](partcad-cae-dawn/README.md) runs [Dawn](https://github.com/jjcremmers/dawn),
which follows a printer's program line by line, as PartCAD's `warpage` analysis. It is what
`caeWarpageImplementation` names by default, `//pub/feature/cae/dawn:warpage`, so it belongs in the
index beside the other analyses once it has a repository.

It runs with Dawn 2026.12, and **no print has been measured against it**: its README says what has
been checked and what has not. Two things are left besides: its image is not published, and Dawn's
documentation does not say how the program is handed a license key, which its author has to be asked.

```shell
cd incubator/partcad-cae-dawn && pytest -c /dev/null --rootdir . .
```

## What flows around an object

Three packages were incubated here and have moved out, with their history. Each answers a `cfd:`
scenario with `domain: around`, and the index pins them under `//pub/feature/cae`:

| Repository | Answers | By |
| --- | --- | --- |
| [partcad/partcad-cae-screening](https://github.com/partcad/partcad-cae-screening) | what a wind pushes a bluff body with (`bluff`), what a rotor takes (`rotor`), where something floats and whether it comes back (`hydrostatics`) | closed forms over exact geometry, in seconds and with no solver |
| [partcad/partcad-cae-aerosandbox](https://github.com/partcad/partcad-cae-aerosandbox) | how a wing flies | AeroSandbox's vortex lattice, over the wings cut back out of the object's solids |
| [partcad/partcad-cae-capytaine](https://github.com/partcad/partcad-cae-capytaine) | how something afloat moves in waves | Capytaine's boundary elements |

What each was held to, and what it was not, is in its README. `floating.py` is one file in the first
and the last, and the last one's tests hold it to the first's where the two are side by side.

## Slicers as a printed part's route

Three `cam:` implementations were incubated here and have moved out, with their history: each
writes a printed part's route with a slicer rather than with PartCAD's own (`//builtin/cam:gcode`),
sliced with what the part's printer states (`fff:`) over a profile of the package's own, with
support wherever the print needs it -- so each declares `maxOverhangArea: .inf`, which PartCAD's
`printability` check reads, and PartCAD's `print-time` check times the slicer's own program.

| Repository | Slicer | The printer's profile | Runtime image |
| --- | --- | --- | --- |
| [partcad/partcad-prusa](https://github.com/partcad/partcad-prusa) | PrusaSlicer | a config exported from PrusaSlicer (`profile:`) | Debian's `prusa-slicer`, every architecture |
| [partcad/partcad-cura](https://github.com/partcad/partcad-cura) | CuraEngine | one of Cura's printer definitions, or a `.def.json` (`definition:`), and Cura's settings (`settings:`) | Cura's AppImage, amd64 |
| [partcad/partcad-orca](https://github.com/partcad/partcad-orca) | OrcaSlicer | its machine, process and filament presets, by name or exported (`machinePreset:` ...) | OrcaSlicer's AppImage, amd64 |

Every one of them was run against its real slicer before it moved out: PrusaSlicer 2.7, CuraEngine
5.8.1 and OrcaSlicer 2.3.1, the last two from the AppImages their images unpack, each held to a
pinned SHA-256. Each builds and publishes its image from its own repository, under a tag that is a
digest of what it is built from, which its `partcad.yaml` pins. They share a toolkit
([`_shared_slicer/slicer.py`](_shared_slicer/README.md)) the way the distributors share theirs:
the job, the model on the bed, finding and running the slicer, and reading the program back.

## Print services as manufacturers

Two services that print what they are sent, each a `manufacturer` provider that says what it prints on (`tools:`), so
that PartCAD plans, checks and analyses a part for that printer. They were incubated here and have repositories of
their own:

| Package | Service | It is sent | So its print is |
| --- | --- | --- | --- |
| [partcad/svc-manufacturing-additive-3dapi](https://github.com/partcad/svc-manufacturing-additive-3dapi) | [3DAPI](https://dapi.digital): PLA and PETG on a Bambu Lab P1S | a slicer's project, with the walls, layers and infill the part was analysed with (`takes: project`) | sliced by 3DAPI with those settings: the file it says it will print is read back and compared, and refused where it differs |
| [partcad/svc-manufacturing-additive-x3d](https://github.com/partcad/svc-manufacturing-additive-x3d) | [X3D Studios](https://x3dstudios.com): five plastics on a Bambu Lab H2S or P2S | a mesh, and the settings it has a field for (`takes: model`) | sliced by X3D its own way: the analysis is what to expect of it |

Both were written from the services' documentation. X3D's has since logged in, priced, ordered and cancelled at X3D
itself, with a test key; no live key was used and nothing has been printed. **Nothing has been sent to 3DAPI**, so that
one does not belong in the index before somebody with an account has quoted and ordered its `bracket`.
The project the first one writes was sliced by OrcaSlicer 2.3.1, which kept every setting it was given. They share a
toolkit ([`_shared_print/printing.py`](_shared_print/README.md)): the model as a mesh, the way up it is printed; the
part's settings and colour; the calls, the money and the quote; and what an order keeps to. Both need PartCAD 0.10.165,
the first with `tools:` in a provider.

## Distributors as both a store and a catalogue

PartCAD knows a distributor two ways, and few of the ones in the index are both:

* a **store** - a `store` provider, asked `avail`, `quote` and `open` for a `vendor` and a `sku`;
* a **catalogue** - a repository plugin serving the distributor's products as parts, with
  their geometry, each saying the `vendor` and `sku` to buy it by and listing the store as its
  supplier.

IKEA (`partcad-svc-commerce-ikea`) is both, with its catalogue drawn from models on model
sites. The question here was which distributors are both **natively**: one purpose-built API
that answers the categories, the search, the 3D models and the prices.

### What was evaluated

Eleven distributors, each researched against its official developer documentation and, where
one was published, its OpenAPI or GraphQL schema (DigiKey's and Mouser's Swagger files,
Nexar's introspection, TrustedParts' and OnlineComponents' OpenAPI, McMaster-Carr's Postman
collection, PartsTech's OpenAPI).

| | API | Categories | Search | 3D models | Prices & stock | Access | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **DigiKey** | Product Information v4, REST | yes, a tree | yes, per category, parametric | links only; mostly a CAD partner's page | yes, per packaging, by locale | free app, OAuth2; 1,000 calls/day | **built** - store and catalogue |
| **Octopart** (Nexar) | GraphQL | yes, a tree (free) | yes, per category | yes: STEP inside the KiCad library | every authorized seller's offers | free app, small monthly part quota | **built** - the best catalogue |
| **McMaster-Carr** | Product Information, REST | no | no: lookup by part number | **yes, STEP for almost every part** | price breaks, USD; no stock | approved customers, client certificate | **built** - by part number |
| **Mouser** | Search API, REST | no | yes | no | yes | free key; 1,000 calls/day | **built** - store, search only |
| Arrow | ItemService v4, REST | no | part-number prefix only | no | yes; ordering API | by request, ~a week | store-only candidate |
| TrustedParts.com | Inventory API v2, REST | no | by MPN only | no | every authorized seller's offers | free key, by request | store-only candidate |
| OnlineComponents.com | Master Electronics `wapi` v1 | strings only | by part number | no | yes; cart, order, quote APIs | self-serve key | store-only candidate |
| MISUMI | none public (a partner API in Japan, punch-out/EDI elsewhere) | - | - | website only, configured, login | - | partnership | not a fit today |
| Grainger | none public (per contract; a customer API team formed in 2026) | - | - | website only | punch-out, EDI | account rep | not a fit today |
| Fastenal | a gated developer portal, contents unknown | ? | ? | website only | punch-out, EDI | registration | worth registering to see |
| PartsTech | REST, OpenAPI | automotive (PCdb) | by vehicle only | none | per store; punch-out | partners only | not a fit: automotive, terms |

**None of them hands out a STEP file freely over an API.** McMaster-Carr comes closest, to
its approved customers; Octopart's comes inside an ECAD library and may depend on the plan;
DigiKey's are mostly links to SnapEDA or Ultra Librarian, which want a sign-in of their own;
Mouser, Arrow, TrustedParts and OnlineComponents have none. The one documented, headless way
to a manufacturer's STEP by part number found is **TraceParts' API**
(`api-gateway.traceparts.com`, an API key by request) - a catalogue of its own rather than a
distributor, and the natural next plugin (see [Next](#next)).

Every one of these APIs wants each user's own credentials and forbids sharing them, and
most limit how long their answers may be kept. So every plugin here logs in with the user's
own keys (`pc login`), lists nothing - a catalogue is searched, never enumerated - and keeps
answers briefly: prices an hour, products and searches a day.

### What was built

Four packages, each one script serving both plugins, on a toolkit they share
([`_shared/distributor.py`](_shared/README.md)) built on PartCAD's own `plugin_models`. All four
have repositories of their own now; what is left here is the toolkit they share.

| Package | Store | Catalogue | Models |
| --- | --- | --- | --- |
| [`partcad-svc-commerce-digikey`](https://github.com/partcad/partcad-svc-commerce-digikey) | DigiKey numbers, and any manufacturer's part by MPN, in your currency | DigiKey's categories, searched | where DigiKey links a model file; else SnapMagic's, by an alias of its `snapmagic` package |
| [`partcad-svc-commerce-octopart`](https://github.com/partcad/partcad-svc-commerce-octopart) | the cheapest authorized offer among every distributor | Octopart's categories, searched; parts are `<MPN>~<manufacturer>` | the STEP in the KiCad library |
| [`partcad-svc-commerce-mscmaster-carr`](https://github.com/partcad/partcad-svc-commerce-mscmaster-carr) (McMaster-Carr) | McMaster-Carr numbers, by the pack | by part number | McMaster-Carr's STEP; a mock server to test against |
| [`partcad-svc-commerce-mouser`](https://github.com/partcad/partcad-svc-commerce-mouser) | Mouser numbers, and any manufacturer's part by MPN | searched, nothing to build | none |

What they have in common, and what is new about them:

* **A catalogue part says how to buy it.** Every part carries `vendor` and `sku` (and
  `count_per_sku` for a pack), and every category lists the package's own store as its
  supplier, so `pc supply quote` of a catalogue part, or of an assembly made of them, finds
  the store with nothing more to declare.
* **One part, one alias per pack.** Where a distributor sells one manufacturer's part in
  several packagings (DigiKey's cut tape, reel and Digi-Reel), the catalogue serves the part
  once, as `<MPN>~<manufacturer>`, bought by its MPN from whoever has it, and each packaging as
  an alias of it with its own SKU and `count_per_sku`. PartCAD treats a part as bought when an
  alias of it that names a vendor and an SKU is loaded, and orders it by the alias whose pack
  suits the quantity - so an assembly links the part, not a packaging of it.
* **A store quotes more than its own catalogue.** A part declared anywhere with a
  manufacturer as its `vendor` and the manufacturer's part number as its `sku` is looked up by
  that MPN - the cheapest packaging (DigiKey, Mouser) or the cheapest authorized seller
  (Octopart) for the quantity. Octopart's parts are named and bought that way, so its
  catalogue is quoted by DigiKey's and Mouser's stores as well as its own.
* **A quote is for the quantity actually ordered**: raised to the minimum and to the order
  multiple, at the price break it then reaches, in the currency the distributor says - and
  stock is said per line, never refused.
* **A product with no model is found, not served**: a search lists it, says it has no 3D
  model and says the `vendor` and `sku` to quote it by, without claiming a part it cannot build.

### Status

All four are tested against their APIs' documented shapes, answered from tables, none
touching the network. DigiKey (with SnapMagic), Octopart and McMaster-Carr have also been run
end to end in PartCAD 0.9.22 - a search, a part built from its model, a quote - against servers
standing in for their APIs: McMaster-Carr's is `mock_mcmaster.py` in its repository, over TLS
with a client certificate, and each plugin takes an `api` parameter to be pointed at one. None
has been run against a live API yet, for want of credentials here; a run with real keys should
confirm what the documentation could not: DigiKey's media types for model files, whether
Octopart's KiCad downloads need a sign-in on the user's plan, McMaster-Carr's pack wording, and
Mouser's `RawPrice`. Each package's README says what it cannot do yet.

Two things PartCAD itself could do better, found on the way:

* **A catalogue that is searched, not listed, was invisible to `pc list packages`.** Fixed in
  PartCAD along with this work: `pc list packages <package>` lists a package's sub-packages
  (a catalogue's categories among them) with the descriptions their plugin gives, a package
  that searches itself counts as having something in it, and `-a/--all` lists a complete
  subtree. A search is recursive by default, and a plugin whose search at the top covers its
  tree (`searchScope: tree`) is asked once rather than once per category.
* **A store and its catalogue keep their credentials apart.** `pc login` saves a plugin's
  keys under that plugin's name, so a package whose provider and repository use one API is
  logged in to twice. A package-level credential, or a provider that names the repository it
  shares keys with, would make it once.
* **`distributor.py` is a copy in each package**, kept byte-identical by a digest, which is
  how `plugin_models` started. `_shared/` here is the copy to edit, and `_shared/copy.sh`
  puts it into the incubated packages and into the checkouts of the graduated ones named on
  its command line. Once these packages have proved themselves it belongs in PartCAD's
  wrappers as `plugin_distributors.py`, tested with the rest of PartCAD.
* **A relative reference climbed one level only.** Fixed in PartCAD along with this work:
  `resolve_resource_path` resolves every `..` (`//a/b/c` + `../..` is `//a`), so a
  catalogue's categories could name their package's store relatively (`../..:digikey`). The
  plugins still name it by the index's path (`provider_name` in `distributor.py`) until a
  PartCAD release that has the fix is the oldest one they support.

### Next

* Live runs with real keys, then the index (below).
* **TraceParts**, as a catalogue of its own (`partcad-repo-traceparts`, beside the model
  sites): manufacturers' catalogues, categories, and a STEP by part number over a documented
  API. It is what would give Mouser's, Grainger's and Fastenal's products geometry, by their
  manufacturers' part numbers.
* **TrustedParts.com and OnlineComponents.com** as store-only packages: a few dozen lines each
  on the same toolkit, quoting by MPN (TrustedParts every authorized seller, OnlineComponents
  its own stock, with a cart).
* Carts: Octopart's `supOctocart` and Mouser's cart API can answer a quote's `cartId`.
* Fastenal: register at its developer portal to see what it offers.

## Places in Google Earth

A repository plugin of another kind was incubated here and has moved out, with its history,
to [partcad/partcad-repo-google-earth](https://github.com/partcad/partcad-repo-google-earth): it
serves a place in Google Earth - named by its middle and its size - as parts, the ground from
Google's Elevation API and what stands on it from Google's Photorealistic 3D Tiles, each a solid
made when it is built, with the user's own Google Maps Platform key (`pc login`). Nothing of
Google's is in the package, and its metadata says `"persist": false`, so PartCAD keeps none of
what it serves beyond the process that fetched it. The index publishes it as
`//pub/collection/google-earth`, beside the other collections, once a PartCAD that keeps a
package's answers for the process only is released.

## A part type: TorchCAD programs

A part type was incubated here and has moved out, with its history, to
[partcad/partcad-torchcad](https://github.com/partcad/partcad-torchcad): a part is a
[TorchCAD](https://github.com/IDEALLab/TorchCAD) program, a YAML file of parameters, primitives and
operations on them, built on the CPU into a solid per body it outputs. The index publishes it as
`//pub/feature/cad/torchcad`, beside the other CAD programs. Its Linux PyTorch is named by file, a
line per Python and architecture, because `partTypes:` takes no `pythonIndexUrls` as a simulation
does; with that it would be one line.

## A render type: MPEG V-DMC of a mesh sequence

[`partcad-render-vdmc`](partcad-render-vdmc/README.md) is incubated here now, and is the first
package of its kind: a **render type** a package supplies, `vmesh` ("MPEG V-DMC"), for the two
subjects that have frames of a mesh - a simulation whose plugin hands over a mesh (`feed: mesh`) and
an analysis's steps or modes. It says `frames: mesh`, so PartCAD hands it the frames rather than
drawing anything itself, and it encodes them with the MPEG V-DMC reference software
(MPEGGroup/mpeg-vdmc-tm, BSD, (c) ISO/IEC), which its `Dockerfile` builds at a pinned commit, the
licences kept beside the binaries. Its geometry and connectivity come back through the reference
decoder within half a step of the grid it codes positions on; a value or a colour per point does not,
as the reference encoder carries none. Its README has what the encoder was verified to read, and the
round trip. Its repository will be `partcad/partcad-render-vdmc`, and its image is published from
there; nothing here publishes it.

## A part and an assembly type: Claude's 3D Builds

The package that reads Claude's 3D Builds was incubated here and has moved out, to
[partcad/partcad-3d-builds](https://github.com/partcad/partcad-3d-builds): `type: 3d-build:partdown`
is a Partdown design (`.part`) as a part, and an assembly of them (`.asm`) as an assembly or as one
part, built on the user's own machine by [UpPart](https://github.com/pzfreo/uppart) (Apache-2.0),
an independent compiler. Its place in the index is `//pub/feature/cad/3d-build`, beside csgrs.

## Into the index

Once a package has a repository, `svc/commerce/partcad.yaml` in `partcad/partcad-index`
pins it beside the other stores:

```yaml
  # DigiKey: quotes DigiKey part numbers, and any manufacturer's part by MPN;
  # and DigiKey's range, by DigiKey's categories. Needs an API app of the user's own.
  digikey:
    desc: DigiKey, quoted for your country; and its range, by DigiKey's categories.
    type: git
    url: https://github.com/partcad/partcad-svc-commerce-digikey
    track: main
    revision: <commit>
```

and the same for `octopart`, `mcmaster` (whose repository's name still has a typo to fix
first: `partcad-svc-commerce-mscmaster-carr`) and `mouser`.

The slicers go in a `feature/cam/partcad.yaml` of their own, beside `feature/render` and the
rest, under the names their packages declare (`//pub/feature/cam/prusaslicer`, `cura`,
`orcaslicer`):

```yaml
dependencies:
  prusaslicer:
    desc: G-code sliced by PrusaSlicer, with support wherever the print needs it.
    type: git
    url: https://github.com/partcad/partcad-prusa
    track: main
    revision: <commit>
```

The print services go in `svc/manufacturing/partcad.yaml`, beside SendCutSend:

```yaml
  # 3DAPI: prints PLA and PETG from a project with the part's own settings. Needs an integrator account.
  3dapi:
    desc: 3DAPI, prints on Bambu Lab P1S printers with the settings a part was analysed with.
    type: git
    url: https://github.com/partcad/svc-manufacturing-additive-3dapi
    track: main
    revision: <commit>
  # X3D Studios: prints PLA, PETG, ABS, ASA and TPU, sliced its own way. Needs an account.
  x3d:
    desc: X3D Studios, prints in five plastics and ships to 25 countries.
    type: git
    url: https://github.com/partcad/svc-manufacturing-additive-x3d
    track: main
    revision: <commit>
```

The render type goes in a `render/partcad.yaml` of its own, as `//pub/render/vdmc`:

```yaml
dependencies:
  vdmc:
    desc: MPEG V-DMC (ISO/IEC 23090-29) of a mesh sequence - a run's mesh, an analysis's steps or modes.
    type: git
    url: https://github.com/partcad/partcad-render-vdmc
    track: main
    revision: <commit>
```

## Testing

Each package's tests run in its own repository's CI, and by hand there with `pytest`; they need
PartCAD's `plugin_models`, which `conftest.py` finds in an installed `partcad` (`pip install
--no-deps partcad` is enough), in `$PARTCAD_WRAPPERS`, or in a PartCAD checkout beside the
package's own. The toolkit's own tests run here:

```shell
(cd incubator/_shared && pytest -c /dev/null --rootdir . .)
(cd incubator/_shared_slicer && pytest -c /dev/null --rootdir . .)
```

So do the print services', which need no PartCAD, and the CAD kernel (`cadquery-ocp-novtk`) for the tests of a model:

```shell
(cd incubator/_shared_print && pytest -c /dev/null --rootdir . .)
```

and so do the render type's, with PartCAD's sources on the path (its round trip is skipped,
saying why, unless `PC_VDMC_BIN` names a build of the reference software):

```shell
(cd incubator/partcad-render-vdmc && PYTHONPATH=$PWD/../../src pytest -c /dev/null --rootdir . tests)
```

`-c /dev/null` keeps this repository's own pytest configuration, which is PartCAD's, out of
it. The shared files are edited in `_shared/` and copied out with `_shared/copy.sh`, into
checkouts of the packages' repositories beside this one:

```shell
incubator/_shared/copy.sh ../partcad-svc-commerce-digikey ../partcad-svc-commerce-octopart \
  ../partcad-svc-commerce-mscmaster-carr ../partcad-svc-commerce-mouser
incubator/_shared_slicer/copy.sh ../partcad-prusa ../partcad-cura ../partcad-orca
incubator/_shared_print/copy.sh ../svc-manufacturing-additive-x3d ../svc-manufacturing-additive-3dapi
```

A slicer package's image tag is a digest of its `Dockerfile` and its `verify_image.py`, neither
of which the shared files are part of, so copying them out moves no pin.
