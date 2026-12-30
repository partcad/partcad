# No service runs your slice through an API any more; two still run it by hand

*29 December 2026. This re-checks the two reports of 22 November
([service APIs](3D%20printing%20service%20APIs%20for%20PartCAD.md),
[login and G-code](3D%20printing%20services%20login%20and%20gcode.md)) and replaces their ranking. PartCAD's side of it is
in [`docs/design/tools-and-shops.md`](../docs/design/tools-and-shops.md). The notes behind it, with every source, are in
[`research_notes`](../research_notes/3D%20printing%20services%20and%20the%20printer%20that%20prints%20it).*

**What changed.** In November, X3D Studios printed a customer's sliced file "exactly as exported" through its API. On
17 December it stopped: every G-code file is now refused with a 415
([changelog](https://x3dstudios.com/docs/api/changelog)). None of the services checked runs a customer's own program
through a public API today.

**What still works.** Two services run it when a person asks:

- **X3D Studios** rents a Bambu H2S or P2S by the hour, from a signed-in web page. "This is the one place we take G-code"
  ([farm](https://x3dstudios.com/farm)).
- **Newmatik**, in Germany, is new to this survey. It takes "ready-to-print G-code from your slicer" and says "print
  settings are taken from the file" ([3D printing](https://www.newmatik.com/3d-printing)). It does not say which
  printers it has.

**What to do.** With tools and shops in place, there are three ways to a print of known quality, best first:

1. **Your own printer**, in your shop. The program PartCAD validated is the one that runs.
2. **A rented printer**, as a tool in a shop of its own. The same, once PartCAD can write a program that a Bambu
   printer starts with.
3. **3DAPI**, the first provider to build. It slices for itself, but with the settings it is sent, on a named printer,
   and it hands back the file it will print. PartCAD can check that file against what it analysed.

## How a service is judged now

PartCAD now asks one question first: **what does the service do with what it is sent?** A provider's package describes
the service's printer as a virtual tool and answers with `takes:`.

| `takes:` | The service | What PartCAD's analysis is worth |
| --- | --- | --- |
| `program` | runs the program it is sent | it is an analysis of the print you get |
| `project` | slices it, with the settings that came in the file | close: same walls, layers and infill, another path |
| `model` | slices it its own way | a prediction, and PartCAD says so |

A service that names no printer can still sell a part. PartCAD then takes the part as its author declared it and says
that the service's print is unknown.

## The services, by what they do with your slice

### Runs your program

| Service | Printer | How you order | Why it is not a provider yet |
| --- | --- | --- | --- |
| **X3D Studios, rental** (Austin, US) | Bambu H2S, 340 × 320 × 340 mm, or P2S, 256 mm cube | Web page only. $1.50 an hour or $15 a day, filament at cost, shipping plus $3 | Their API reserves nothing: it "needs your signed in browser session, not an API key" ([reservations](https://x3dstudios.com/docs/farm/reservations)) |
| **Newmatik** (Hennweiler, DE) | "Industrial FDM printers", not named | Web page: log in, add a PO number. Delivery within Germany | Printers unknown, no public API |

X3D's rental is not quite byte for byte. It may turn the fans down after the print, turn off a heated chamber for
plastics that print cool, and remove an automatic ejection move, and it says which it did. It refuses files with commands
that would change the machine's settings or limits, a nozzle above 320 °C or a bed above 130 °C
([checks](https://x3dstudios.com/docs/farm/quality)). A failed print costs the machine time.

3dPrintsToronto also runs customers' G-code, but serves Canada only.

### Slices with your settings

| Service | Printer | API | What it changes |
| --- | --- | --- | --- |
| **3DAPI** (US and EU) | Bambu P1S, 0.4 mm nozzle, 0.2 mm layers, supports from the plate only ([requirements](https://public-api.dapi.digital/docs/guides/file-requirements.md)) | Quote and order; self-serve key after a review of 10 files | Writes its printer, process and filament settings into the file, and returns the result as [`production_version`](https://public-api.dapi.digital/docs/reference/quotes.md) |
| **BrallyWorks** (Orlando, US) | Bambu, 0.4 mm, 256 mm cube | Quote, no key; a person pays | Sets temperatures itself and caps speeds. Refuses what is out of range, "never quietly changed" ([3MF files](https://www.brallyworks.com/3d-printing/3mf-files.md)) |
| **Hark Tech** (Basingstoke, UK) | Creality K2, Bambu A1 | Quote, no key; a person pays | Unclear. Takes a *sliced* 3MF and says "it prints with those" settings; refuses bare G-code. UK only ([help](https://harktech.co.uk/help/sliced-3mf-instant-quote)) |
| **ply** (US) | Not named | Prices, no key | "Printed as set up"; an engineer reviews, "nothing changes without your OK" ([FAQ](https://www.plyparts.com/resources/faq)) |

The last three are new. All three are small and appeared recently, so expect some to change or vanish.

### Slices its own way

| Service | Changed since November | Virtual printer |
| --- | --- | --- |
| **X3D Studios, API orders** | Yes. G-code out; a quote call, webhooks and test keys in | H2S or P2S, whichever is free. It takes layer height, infill and nozzle as order fields, so the prediction is a good one |
| **Craftcloud** | Catalogue slightly larger (383 materials, 181 vendors) | None possible: 181 vendors |
| **Slant 3D** | No. STL only | None published |
| **Materialise OnSite**, **Shapeways**, **PCBWay**, **Treatstock** | No | None published |
| **JLC3DP** | No, in public. Its API reference is behind approval, so not checked | None published |

## What to build, in order

The November order was Craftcloud, 3DAPI, Slant 3D. It ranked services by how easily they could be called. You asked that
the print use the slicing PartCAD made and validated, and by that measure the order changes:

| Order | What | Why |
| --- | --- | --- |
| **1** | Teach `partcad/partcad-orca` about the printer: write Bambu's `.gcode.3mf` and a project `.3mf` | Everything below needs it. A Bambu printer starts with thousands of characters of commands that only its slicers can fill in, and PartCAD's own writer does not try |
| **2** | A **3DAPI** provider, `takes: project`. *Written: `partcad/svc-manufacturing-additive-3dapi`* | A named printer, scoped keys, and a file handed back that can be checked. If `production_version` differs from the settings analysed, the plugin refuses the quote |
| **3** | An **X3D Studios** provider for API orders, `takes: model`. *Written: `partcad/svc-manufacturing-additive-x3d`* | A named printer, and test keys that print and charge nothing, so it can be tested in CI. If they take G-code again, one word in the package changes |
| **4** | Send a program to the user's own printer (OctoPrint, Moonraker, PrusaLink) | The exact print, for everyone who has a printer |
| **5** | **BrallyWorks**, `takes: project` | The clearest rules of its tier, and a second source |
| **6** | **Craftcloud**, then **Slant 3D** | Reach and price, with no promise about the print |

**Two emails are worth sending before any of it**, and only you can send them:

- to **Newmatik**: which printers do you run, does your operator change the start or end of a customer's program, and is
  there an API? A good answer makes it the first `takes: program` provider;
- to **X3D Studios**: could the API reserve a printer? That is the one missing call.

The November advice to prototype G-code orders on X3D's API is withdrawn.

## Laser and router services

No cutting service that was checked takes a customer's G-code. The nearest is **FSH Labs** (US): "We cut your file as
sent", with no allowance for the width of the beam, so an outline PartCAD had already offset would be cut as it is
([API](https://www.fshlabs.com/agents/v1/openapi.json)). **Ponoko** publishes the beam's width for each material and leaves
non-metals to the customer. **SendCutSend** and **Andover Laser** offset the outline themselves, so an offset outline
would come out wrong there. A `laser` tool will therefore need two settings: the beam's width, and who allows for it.

`laser` and `cnc` tools can be kept in a shop today, but they carry no settings yet.

## What changed in PartCAD meanwhile

The branch is rebased from 0.10.35 (22 November) to 0.10.163 (29 December): 276 commits. Most of what the November reports
called missing is now there:

| November's gap | Now |
| --- | --- |
| Nothing can place an order | `pc supply order` shows the total and asks first. It never runs on the daemon, so no agent can spend money through one (#1012) |
| `pc config` prints saved keys and cookies | Shows only whether each is set (#1023, #1027) |
| The index has no place for manufacturers | `svc/manufacturing`, with SendCutSend in it |
| Slicers have no package | `partcad-prusa`, `partcad-cura` and `partcad-orca` (#1058) |
| A print is not checked | Overhangs, bridges, thin walls and print time (#1051), and warping (#1094, #1098), all read off the route |
| Build or buy is a choice in the IDE only | `pc bvb` (#1127), now `pc manuf bvb`; bills of materials, quotes and instructions follow it (#1007) |
| Models go out as STEP only | Still so. Slant 3D waits on STL |

November also advised against providers that work through a web session. The index has since taken one,
SendCutSend, which signs in with `pc login`. That is a decision the project has made, and it is not reopened here. It does
not extend to X3D's rental, where the session would start a paid machine.

**Added on this branch:** the `tool:` section, shops, `pc manuf shop`, `pc manuf tools`, `pc manuf bvb`, printer
detection, PartCAD's own programs for a printer with a bed, a start and an end, and providers that name their printer.
Later the same day, the plugins for 3DAPI and X3D Studios, in [`incubator/`](../incubator/README.md) (rows 2 and
3 of the table above). They were tested against made-up services, not the real ones. The 3DAPI plugin writes the project
`.3mf` itself, so it did not have to wait for row 1.

## What was not verified

- **No service was sent a file or an order**, and no account was made. Everything here is what the services publish.
- Newmatik's public catalogue listed no materials and no build plates on either visit. It may not be taking orders.
- X3D says its fleet is H2S and P2S, but its capacity call also lists 45 "printers outside the farm that take its
  orders". Which printers those are is not said, so an API order may not come off either model.
- 3DAPI's terms could not be read, and which of a project's settings it rewrites is not documented.
- PartCAD's own program for a printer **has not been run on one**. It is tested against its route, its bed and its limits.
- No list of small shops is complete. Search favours US and English-language sites.

The profiles that OrcaSlicer, Bambu Studio, PrusaSlicer and Cura ship are under copyleft licences, or none that is
stated. PartCAD should cite single figures from them and read the rest at run time from the slicer, not copy them. This is
a reading of the licences, not legal advice.
