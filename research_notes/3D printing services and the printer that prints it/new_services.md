# Services that run a customer's own machine program - extension of the November survey

All pages seen 2026-12-29 by unauthenticated GET unless marked otherwise. "Unverified" = search snippet or third party
only. No account made, no order placed, nothing uploaded, no MCP tool called.

Tiers used below
- **A** runs the customer's toolpath as sent (`.gcode`, `.gcode.3mf`)
- **B** takes the slicer project / a sliced 3MF and honours its settings, but may re-slice or override some
- **C** takes a mesh plus named settings (infill, walls, layer height)
- **D** slices with its own settings

Method: 20+ web searches; full crawl of the MCP registry (registry.modelcontextprotocol.io/v0/servers, 110,203 latest
entries, 338 matching print/CNC/laser patterns); then GETs of the own pages of 105 listed sites (some unreachable), llms.txt, terms, OpenAPI.

## 1. Takes the customer's program

### Tier A

**Newmatik GmbH** - Hennweiler, Germany. NEW, not in the November survey.
- https://www.newmatik.com/3d-printing (sitemap lastmod 2026-12-28), https://www.newmatik.com/de/3d-druck
- "STL, 3MF or ready-to-print G-code from your slicer"; "ready-to-print G-code and G-code 3MF that is compatible with our
  equipment"; "Print settings are taken from the file. The filament type must match the material you choose."; FAQ:
  "With G-code we keep your print settings and only check compatibility and the filament type."
- Public front-end strings: "Already sliced? Upload your .gcode or .gcode.3mf and we price it as it is." For customer
  G-code the quality, infill and supports controls are disabled. Refusals: UNSUPPORTED_PRINTER ("cannot be printed on
  our equipment. Upload the STL or 3MF instead"), MATERIAL_MISMATCH, GCODE_UNRECOGNISED (print time and filament must be
  readable in the file).
- Printers NOT named: "industrial FDM printers". No bed size on the page. 95 MB per file, quantity up to 500.
- `GET https://www.newmatik.com/api/print3d/catalog` answers without a key: formats [stl, 3mf, gcode, gcode.3mf],
  qualities 0.28/0.20/0.12, EUR. Its `materials` and `plates` lists were EMPTY on both reads. The front end reads
  `plates[].model`, `buildVolumeMm`, `activeCount`, `materials` from it, so when filled it would name the machines. Empty
  lists may mean nothing can be ordered right now (holiday, stock) - not established.
- That is the site's own undocumented backend (uploads/quotes/orders, captcha on quoting), not a public API. The company's
  MCP (https://www.newmatik.com/mcp, OAuth) only lists 3D-print orders, it cannot place them.
- Price: slicer result - material weight, machine time, set-up fee per plate and order; net plus VAT. Standard 10 working
  days, up to 24 h at +200 %. Checkout: log in, PO number.
- Region: "Prices are for delivery within Germany". Page's JSON-LD says Worldwide (via WebFetch) - conflict, ask.
- Open: which printers; whether private customers are served; whether their operator edits start/end code.

**X3D Studios** - Austin, US. CHANGED since the survey (another agent re-checks it).
- Orders, web and API, now REFUSE G-code, `.bgcode`, `.gcode.3mf` and a `.3mf` holding a sliced plate:
  https://x3dstudios.com/docs/file-formats ("Last updated December 28, 2026"), and on /farm "G-code is not accepted, a
  sliced .gcode.3mf included". The project 3MF is sliced "on its own printers and profiles". Some older pages still say
  a plate export prints as exported.
- EXCEPTION: reserving a printer by the hour. https://x3dstudios.com/farm: "Drag in the .gcode or .3mf you sliced for that
  printer. This is the one place we take G-code: a print order takes the model instead. Every file is checked for unsafe
  commands and temperatures before it runs." https://x3dstudios.com/blog/reserving-a-3d-printer-by-the-hour (updated Dec
  26, 2026): $1.50/h metered or $15 per started day, filament at cost, card on file, sliced file up to 100 MB, carrier rate
  + $3 handling to ship. Bambu H2S (340x320x340) and P2S, 4-tray AMS each.
- Web dashboard only: no reservation endpoint in https://x3dstudios.com/openapi.json. Fixed cost = published rates.

**3dPrintsToronto** - Canada only (pickup, Canada Post), so out of region; the clearest wording found anywhere.
- https://3dprintstoronto.com/llms.txt, /blog/stl-to-print-ready-file (updated 2026-10-06): sliced `.3mf`, `.gcode.3mf` and
  raw `.gcode` "to keep your own settings"; Bambu profiles; $5 + 5-15 c/g + $3/machine-hour, $12 minimum. No API found.

### Tier A or B, not settled

**Hark Tech** - Basingstoke, UK; delivers in the UK only. NEW.
- https://harktech.co.uk/help/sliced-3mf-instant-quote, /printing.html, /llms-full.txt. Takes a **sliced 3MF** ("Export plate
  sliced file" of Bambu Studio / OrcaSlicer), reads Metadata/slice_info.config, prices on the slicer's grams and time.
  "This file already contains slice settings, so it prints with those"; "its embedded layer height cannot be changed".
- Bare `.gcode`/`.bgcode` refused: "G-code is already sliced for one particular printer, so we cannot print from it" - so it
  may re-slice for whichever machine is free. Nowhere promises the toolpath as sent.
- Creality K2 and Bambu A1 (help page of 2026-05-11); "four printers, two enclosed" now. One-colour PLA/PETG to
  380x380x400, others 260 mm. PLA 5.5p/g + 1.40 GBP/h, 6.90 GBP minimum.
- https://harktech.co.uk/openapi.json (`POST /api/agent/quote-file` with file_url of STL/3MF/STEP -> price, checkout_url; a
  person pays), MCP https://harktech.co.uk/mcp, no key; 120 requests/10 min. Whether the agent route keeps a sliced 3MF's
  settings as the web page does is not stated.

**3D Druck Berlin** - Berlin, ships across Germany. NEW, weak.
- https://www.3ddruckberlin.org/ and /faq: G-code may be uploaded, priced by hand within 24 h. Listed beside SLDPRT and F3D
  as "other formats"; never says it is run as sent. Bambu Lab, 0.4 mm nozzle (0.2 for detail), 330x320x320. No API.
- https://www.machdeinteil.de/3d-druck-preis-berechnen lists `.gcode` among accepted uploads, "converted where possible" -
  not a toolpath promise.

### Tier B - project 3MF, settings honoured

**BrallyWorks** - Orlando FL, ships US only. NEW (registry 2026-12-16).
- https://www.brallyworks.com/3d-printing/3mf-files.md, /3d-printing/design-guidelines.md, /ai.md, /llms.txt
- 3MF "you already sliced" in Bambu Studio / OrcaSlicer: keeps plates, layer height, infill, walls, supports "within the
  limits we accept"; "Print temperatures are set by us"; speeds capped, slower kept. Outside limits: "refused with the
  allowed range, never quietly changed". PrusaSlicer 3MF in part.
- Bambu, 0.4 nozzle, 256 cube; PLA, PLA+, PETG, ASA. MCP https://www.brallyworks.com/mcp without a key: check_printability,
  quote_print, create_upload_url...; quote valid 7 days; a person checks out. Best documented contract of tier B.

**ply (plyparts.com)** - US only. NEW (registry 2026-10-26).
- https://www.plyparts.com/services/multi-color-3d-printing, /services/fdm-3d-printing, /resources/faq
- Bambu/Orca/PrusaSlicer project 3MF "printed as set up"; "Settings saved in a 3MF project from your slicer are used
  automatically"; an engineer reviews, "Nothing changes without your OK". 0.08-0.28 mm layers, 5 filaments, 500 MB.
- Printer models not published. MCP https://www.plyparts.com/mcp, no sign-in, gives prices.

**3DNow** - Southampton, UK only. NEW (registry 2026-11-21).
- https://3dnow.uk terms: "Where a file you upload carries its own settings, we may print with them, and we may change any of
  them". 334x314x340. MCP https://3dnow.uk/mcp with OAuth, STL only, can order and pay within caps. Printer unnamed.

**moose3d.co.uk** (UK): 3MF of Bambu/Orca/PrusaSlicer, one plate - UNVERIFIED (site unreachable from here).

### Say they ignore the customer's settings (tier D)
brylio.pl ("No G-code... Printer presets are ignored"; P2S, H2D), 3dprinthouse.eu, smartest-3dprint.de ("Fremde Druckprofile
und G-Code-Einstellungen werden nicht uebernommen"), 3dnaklik.si (H2C, P2S; prices from its own Bambu Studio G-code),
printport3d.com (unverified), slicedprint.de (unverified), drmaker3d.com, formnord.no.

## 2. Farm software, marketplaces, partner programmes
Nothing new lets an outsider send a pre-sliced job to somebody else's farm.
- Operator side only: SimplyPrint (MCP https://simplyprint.io/api/mcp), 3DPrinterOS MCP, AutoPrintFarm
  (https://api.autoprintfarm.com/mcp, 2026-12-11), Print Hive, O.D.I.N.
- Prusa Connect Farm: limited beta since April 2026, "not a marketplace or fulfillment service" - unverified.
- WATCH: Bambu Circle, announced for Formnext 2026: certified partners incl. on-demand printing, pilot in the Netherlands,
  Germany/France early 2027. No ordering API or file rules published.
  https://blog.bambulab.com/bambu-lab-to-present-the-bambu-circle-programme-and-showcase-h3c-and-r1-at-formnext-2026/
- Networks where the *maker* slices: Print It (https://api.printit.dev/openapi.json, `POST /v1/quote`, header X-PrintIt-Key,
  test keys; binding material/colour/infill/layer/walls/supports; "certified Orca profiles" per printer), Agent Print Desk
  (https://agentprintdesk.com/openapi.json, US shipping). 3dfabs, EX3D Prints, Project DIAMOnD: unverified, no toolpath.

## 3. Subtractive
**No CNC, router, plasma or laser service was found that takes a customer's G-code.** (Three searches, registry, 28 sites.)

| Service | What helps to declare a machine | Kerf |
| --- | --- | --- |
| OSH Cut (US) | `GET https://app.oshcut.com/api/v2/materials`, no key: 389 sheet rows, 289 enabled, with kerf_width, min_hole_size, min_rec_wall_thickness, min_rec_channel_gap, max_size_x/y, k_factor, thickness_tolerance. /api/capabilities. Machines named: Trumpf 3030 10 kW, Trumpf 7000 tube 7 kW, Mazak Optiplex 8 kW; +/-0.005 in. Spec https://app.oshcut.com/api/openapi.json, MCP https://app.oshcut.com/api/mcp; price call; a person orders | field is 0.006 in on every enabled row - looks like a constant, not a measurement |
| SendCutSend (US) | https://app.sendcutsend.com/sendcutsend-catalog.json (182 materials) and /sendcutsend-specs.json (tolerance, min hole, min bridge, hole to edge, bend k-factor). No ordering API | none in the JSON; they offset. Article: fibre 0.006-0.040 in, CO2 0.010-0.020 in |
| Fabworks (US) | https://www.fabworks.com/llms/specs.json (generated 2026-12-28), /llms/catalog.json; MCP quotes from STEP | none |
| Ponoko (US) | per-thickness material pages: kerf, min feature 1 mm, min part 6 mm, max sheet, thickness range (3 mm clear acrylic: 0.20 mm, 795x395 mm); +/-0.13 mm. No public API seen | metal offset by them; non-metals: customer offsets |
| FSH Labs (US) | https://www.fshlabs.com/agents/v1/openapi.json and /catalog, MCP, no key, price call. 904x447 mm, 1/16 in between cuts; acrylic, wood, Delrin, foam | CO2 0.1-0.2 mm, to 0.3 in thick acrylic. **"We cut your file as sent... We don't offset for kerf"** |
| MVG Frankfurt (DE) | https://mvg-frankfurt.de/openapi.json, /api/materials; +/-0.1 mm; orders with payment link | not stated |
| Andover Laser (UK) | MCP https://mcp.andoverlaser.co.uk/mcp, no sign-in; /guides/designing-for-laser-cutting/ | 0.1-0.3 mm fibre; they offset: "don't offset or compensate for kerf in your" drawing |
| cutlab.ee (EE, EU/US) | 3-axis router 4050x2070, 9 kW, 14 tools; https://agent.cutlab.ee/openapi.json; estimate + RFQ | router |

So a "virtual laser" for these is material + thickness + kerf + who offsets it + minimum features + bed. FSH Labs and
Ponoko's non-metals are the nearest to "runs my path": the beam follows the lines in the DXF/SVG, so PartCAD's own kerf
offset would be honoured.

## 4. New print APIs and MCP servers of 2026 (none takes G-code)
| Name | Region | Spec / MCP | Printers | Price call |
| --- | --- | --- | --- | --- |
| Make Parts Now | US | https://makepartsnow.com/api/agent/v1/openapi.json, self-serve key | Bambu P1S, H2S; Fuse 1; Makera Carvera | yes |
| AIURION | US | /api/agent/v1, MCP; infill, walls, layer, nozzle | not read | yes |
| Foundri Labs | US | MCP, no key | 256 cube FDM; Formlabs SLA | yes |
| Assista CNC | US | https://assistacnc.com/openapi.json, MCP | 340x320x340 | firm |
| hardcopylabs | US | MCP | Bambu P1S | yes |
| FabNet.ai | US | https://fabnet.ai/openapi.json, MCP; aggregator | - | yes |
| FabbyPrints | PL, EU | openapi.json, https://fabbyprints.com/mcp | Bambu H3C, H2D, H2C, X2D | yes |
| brylio.pl | PL, EU | openapi | Bambu P2S, H2D | yes |
| 3dprinthouse.eu | SK, EU | https://api.3dprinthouse.eu/agent/quotes | unnamed, 0.4 hardened | yes |
| Holman Makers Lab | NL | openapi, MCP | Bambu X2D | yes |
| Teilwunsch | DE | MCP, no sign-in | unnamed | yes |
| 3Descu | EU | MCP | 200+ unnamed | yes |
| Symbio3D (FR), Phoenix Additive, The Creative Parrot (UK) | | MCP | unnamed | not checked |
Dates in the registry: 2026-08 to 2026-12-27. Most are one-person shops weeks old; treat uptime and terms accordingly.

## 5. Published machine profiles and licences (not legal advice)
| Source | Licence as published | Checked |
| --- | --- | --- |
| OrcaSlicer resources/profiles | AGPL-3.0 (repo LICENSE.txt); no separate terms seen for profiles, no licence field in the P1S file | raw file |
| BambuStudio resources/profiles | AGPL-3.0 (repo LICENSE) | raw file |
| PrusaSlicer | AGPL-3.0 (repo LICENSE) | raw file |
| prusa3d/PrusaSlicer-settings-prusa-fff, -non-prusa-fff | NO licence file (usual names 404), none in the header of PrusaResearch/2.5.20.ini | raw files |
| Ultimaker/Cura resources/definitions | LGPL-3.0 (repo LICENSE); per-printer files carry machine_start_gcode | raw file |
| Ultimaker/fdm_materials (temperatures per material) | CC0-1.0 | raw file, README |
| SimplyPrint/slicer-profiles-db | no licence file found; copies the above | GitHub page |
| SimplyPrint/open-filament-database | MIT - unverified | snippet |

What the Orca files hold: printer_model, nozzle_diameter, printable_area, printable_height, bed_exclude_area, speed /
acceleration / jerk limits, retraction. Start, end, layer-change and filament-change G-code are separate template files named
by `include`. E.g. "Bambu Lab H2S 0.4 nozzle": 340x320, height 340.

Reading for an Apache-2.0 project:
- Facts (bed 340x320x340, 0.4 mm nozzle, PLA 220 C) are not protected by copyright in the US; write them down from the
  maker's data sheet or measure them, a few at a time, with the source named. Copying a whole profile *set* is different:
  selection and arrangement may be protected, and the EU database right can cover taking a substantial part.
- Start/end G-code templates are written work under AGPL/LGPL (or, for Prusa's settings repos, with no grant at all): do not
  paste them into Apache-2.0 files. Read them at run time from the slicer the user installed, keep them in a separately
  licensed plugin package, or write one's own.
- fdm_materials is CC0: may be shipped whole.
- G-code made by running the slicer is not made AGPL by the program (GNU FAQ, WhatCaseIsOutputGPL), but the template text
  copied into it is somebody's text; nothing was found that decides that case.

3MF Consortium: nothing on machine or printer profiles. The Toolpath Extension v1.0.0 (announced November 2026,
https://3mf.io/announcement/2026/11/toolpath-intro/) carries toolpaths and process profiles, aimed at laser powder bed; its
3-axis paths also cover non-planar deposition "such as directed energy deposition and extrusion". No FFF service takes it.

## 6. Could not be checked
api.github.com is not available here (raw files and pages were). moose3d.co.uk, 3dprintuk, eazy3dprint, 3dprintmonster.nl,
my3dconcepts and web.archive.org did not answer. Newmatik's terms page was not found. MCP tools were not called (POST), so
what each returns is from the services' own documentation. WebSearch is US-based; small local-language shops may be missed.
