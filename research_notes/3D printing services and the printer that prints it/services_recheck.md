# 3D printing services re-check, 2026-12-29 (baseline 2026-11-22)

Question: can a service print the customer's own slice unmodified, on a named printer model, through an API?

Method: unauthenticated GETs only. No account, no POST, no key, no test print.
`[inference]` = my reading, not stated by the service. `[unverified]` = not confirmed.

## Answer

**No checked service prints a customer's own slice through an API today.**

- X3D Studios did on 22 November. It stopped on **17 December 2026** (HTTP 415 `gcode_not_accepted`).
- X3D still prints a customer's sliced file on a *reserved* printer, but only from a signed-in browser.
- 3DAPI prints a customer's *project* 3MF on a named printer (P1S, 0.4 mm, 0.20 mm) and hands back the adapted project.
- The other seven quote a model file. In the six whose API documents could be read, no field sets a printer, nozzle or layer height. JLC3DP's reference is behind approval.

| Service | Changed since 22 Nov | Customer slice via API | Virtual printer |
|---|---|---|---|
| X3D Studios | **Yes, reversed**: G-code refused since 17 Dec; new quote endpoint, webhooks, test key | **No** (reservation by browser only) | H2S / P2S, 0.4, textured PEI: exact for reservations, predictive for API orders |
| 3DAPI | Extended: v3.0.0 on 10 Dec | **No**; project 3MF yes | P1S, 0.4, 0.20 mm, supports on plate only |
| Craftcloud | Spec unchanged; catalogue slightly larger | No | None possible (181 vendors) |
| Slant 3D | API unchanged | No (STL only) | None published |
| Materialise OnSite | Unchanged | No | None published |
| Shapeways API | Unchanged | No | None published |
| JLC3DP | Unchanged in public; API docs behind approval | No evidence of it; not checkable | None published |
| PCBWay | Unchanged; API has no 3D printing | No | None published |
| Treatstock | Unchanged | No | None published; an offer names the printer model only |

## X3D Studios: changed

### G-code withdrawn, 17 Dec 2026

- https://x3dstudios.com/docs/api/changelog : "17 December | No G-code is accepted. POST /api/print/orders, POST /api/print/uploads, /farm/submit and MCP quote_print refuse a .gcode, a .bgcode, a .gcode.3mf plate export and a .3mf with a sliced plate inside, with 415 … Orders placed before today are unchanged."
- https://x3dstudios.com/openapi.json : "G-code is a 415: a .gcode, .bgcode or .gcode.3mf, and a .3mf with a sliced plate inside."
- https://x3dstudios.com/docs/file-formats (28 Dec): "the farm slices every order itself, on its own printers and profiles"; "We look inside to tell them apart… A plate export is refused, even under a plain .3mf name".
- Obsolete baseline points: "prints exactly as exported"; API multi-color/custom-color; "no webhooks"; "no separate price call"; formats `gcode.3mf`, `gcode`.

### A project does not carry its settings

https://x3dstudios.com/docs/integrations/bambu-studio (23 Dec): "Do you print with the settings saved in my project? Mostly not."
One colour: layer height and infill are the order fields; walls, supports, brim, speeds are X3D's profile; "We may move them" (plate position).
Own colours are website-only. API orders print in one colour, "read as a model and weighed by our slicer like an STL". `note` is free text, 1,000 characters.

### Reservations: the remaining customer-slice route, not an API

https://x3dstudios.com/docs/farm/reservations (24 Dec)

- "A sliced file: .3mf, .gcode or .gco. The farm does not slice for you on this path, the plate is yours, including its supports, its purge and its profile."
- Not byte-for-byte: "We may change three things in it: we turn down the fans after the print has finished, we turn off a heated chamber for plastics that print with a cool one, and we take out an automatic ejection sweep. The upload screen says which of them it did."
- Must be sliced for the booked model; another Bambu model "is a hard fail in validation" (422 with check results).
- `POST /api/farm/reserve` needs "your signed in browser session, not an API key"; "it is not part of this API". None of the 46 tools at /api/tools reserves or uploads a sliced job. The job-upload endpoint is undocumented.
- $1.50/h or $15/day, plus filament at raw cost (PLA $0.02/g, PETG $0.025, ABS $0.03, other $0.02). Card on file, balance charged on the 1st.
- Shipping: carrier rate plus $3 handling, or $3 per shipment. No pickup.
- Failed or cancelled print: no filament charge; machine time is billed. So the customer carries the time of a bad slice [inference; no explicit clause].

G-code check, https://x3dstudios.com/docs/farm/quality :
- fails on M112, M502, M211 S0, M301/M304, G28.1, M851, nozzle > 320 °C, bed > 130 °C, sliced for another Bambu model;
- warns on M999, M500 and nozzle/bed above PLA 260/75, PETG 280/90, ABS and ASA 290/115, PC 310/120, TPU 260/70;
- build-volume check is advisory.

### Machines

https://x3dstudios.com/docs/farm/overview (23 Dec): "the fleet is H2S and P2S".

- H2S 340 × 320 × 340 mm ("Most farm work runs here"); P2S 256 × 256 × 256 mm.
- "Plates are sliced by OrcaSlicer running headless in our own service, using Bambu's own machine, process and filament presets… Default nozzle 0.4mm, default plate a textured PEI sheet".
- Contradiction: the changelog and billing page say "Bambu Studio on the farm's printer with supports on". Slicer version unpublished.
- 4-tray AMS on every machine. X3D picks the machine; no order field for it. Jobs may be re-sliced for another model.
- `GET /api/farm/capacity`, 2026-12-29T07:33Z: fleet total 6, plus 45 "Printers outside the farm that take its orders". The overview page says "no part of the job is handed to another farm". The two do not fit; models of the 45 are unknown.

### API now

- `POST /api/print/quotes` (new: slices the file, orders nothing; 24 h validity; 30/hour), `POST|GET /api/print/orders`, `GET …/{code}`, `POST …/{code}/cancel`, `POST …/{code}/advance` (test orders), `POST /api/print/uploads`, `POST /api/price`, `POST /api/printability`, `GET /api/farm/capacity`, `GET /api/health`; webhooks; MCP.
- Bearer or `x-api-key`; `x3d_live_…`, `x3d_test_…` (since 23 Dec: nothing charged or printed). Since 28 Dec a new key only makes payment links until card payments are enabled with a monthly limit ($10 to $10,000). `Idempotency-Key`.
- Files: .stl, .3mf (model or project), .glb; 30 MB. STEP and OBJ refused.
- Fields: material pla|petg|abs|asa|tpu|tpu-85a|tpu-75a; color (required since 27 Nov; stock name or hex, non-stock +$20); quality standard|premium; layerHeight default 0.2, clamped to 20–75 % of nozzle (0.08–0.30 at 0.4); infill 10–100, default 20; nozzleDiameter 0.2/0.4/0.6/0.8, default 0.4; nozzleFlow standard|high; quantity 1–50; printSpeed; supportRemoval; shippingSpeed; note; address. No printer model, walls, pattern, orientation or support field.
- Quote: quoteId, expiresAt, estimatedCost, breakdown, measurement{source, grams, printHours, layers}, applied, shipsBy, arrives.
- Order (201): code, estimatedCost, currency, breakdown{print, shipping, smallCartFee, grams, printHours, weighedBy…}, applied{quantity, infill, nozzleDiameter, nozzleFlow, layerHeight, noteTruncated}, status, paid, charged, paymentUrl, checkoutUrl.
- No sliced file is returned.
- Statuses: PENDING_PAYMENT, RECEIVED, ACCEPTED, PRINTING, PRINTED, SHIPPED, DELIVERED, CANCELLED, REJECTED.
- Prices per gram: PLA $0.12, PETG $0.13, ABS/ASA $0.15, TPU $0.25/0.35/0.50; premium 1.8×; 0.2 nozzle 4.5×; $5 small-cart fee under $25. US standard $9/$18/$25; free from $150 up to 2 kg. International $30 up to 2 kg, then $10/kg. USD; Canada in CAD.
- US + AE AT AU BE CA CH DE DK ES FI FR GB IE IN IT JP MX NL NO NZ PT SE SG.
- Failure: "A plate that fails on our machine | Our cost, always." Terms (Canadian page, https://x3dstudios.com/ca/terms, 27 Dec): "we check that your file can be printed as you ordered it. If it cannot, we tell you and refund the order in full." US /terms redirects to /contact, so US terms were not read.

## 3DAPI: extended, core answer unchanged

- https://public-api.dapi.digital/docs/guides/file-requirements.md : "Files are printed on Bambu Lab P1S printers with a 0.4 mm nozzle. In a `.3mf`, include the full print settings: 0.20 mm layer height. P1S printer profile, 0.4 mm nozzle. Supports enabled, on the build plate only." "Plain mesh files… are sliced with these settings."
- Formats .stl .3mf .obj .step .stp, to 250 MiB. Walls at least 0.45 mm, manifold, flat bottom, "fits the P1S build plate and stays clear of its exclusion zone". Extension and header/structure checked (422 `invalid_file`).
- G-code: the words "gcode"/"g-code" occur nowhere in the OpenAPI or docs. Whether a `.gcode.3mf` renamed `.3mf` is refused [unverified].
- https://public-api.dapi.digital/docs/reference/quotes.md , `production_version`: "The copy 3DAPI adapted to the production printer (printer, process and filament settings written in)… This is the file that gets printed, and the one `price` is for. Null when your upload is printed as it is… It never changes once the quote is `ready`." `format`: "Always `3mf`: a mesh upload (STL, OBJ, STEP) becomes a 3MF project."
- So the readback is a project, not G-code [strong inference; no file inspected]. Each production center appears to slice it itself [inference]: the print-farm spec has no G-code or plate field. But the policies page says "sliced print files are shared only with the matched production center", which points the other way. Who slices, and with which version, is [unverified].
- Seller guide (designer side, https://www.dapi.digital/help/seller-guide): "The ideal file format is 3MF made with BambuSlicer for P1S/P2S/X1C, to preserve your exact print settings." So P2S and X1C may also print [inference]; the integrator docs name P1S only.
- Which settings get rewritten is not documented [unverified].

Changed, https://www.dapi.digital/changelog (v3.0.0, 10 Dec 2026): custom filaments for integrators (`/v2/custom-filaments`, `/v2/custom-filament-catalog`, optional slicer settings file .3mf/.json/.ini), prepaid extras and packaging, replacement requests, QC tickets, up to 8 colours on request (default 4), `on_hold` status. OpenAPI still "2.0.0", 2.27 MB (baseline copy about 1.6 MB).

Materials: `GET /v2/materials?limit=100`, still 23, FDM: PLA ×12, PETG ×11, by `mat_…` id. Filament brand behind a slot is not fixed.

Order: upload → quote (price only; no grams or hours) → shipping-estimate → `POST /v2/integrator/orders` (`mode` wallet|checkout; items with quote, quantity, slot→material). USD only. Worldwide except Russia, Belarus, Iran, Syria. No sandbox; $15 sample credit; 10 files reviewed before approval. Rates: US 7.49/9.99/14.99, UK 6.99/9.99/16.99, EU-Core 5.99/7.99/12.99, +$1.00 per extra item (rest in rates.json).

Who pays, two texts:
- Integrators: 3DAPI "decides who is at fault. When it is the Production Center, it pays for the replacement. Otherwise the replacement's production price and shipping come off your wallet."
- Sellers (https://www.dapi.digital/help/orders-support): "If it stems from the seller's design…, 3DAPI covers the cost, and the design gets removed until improvements are made."

Legal terms: `/terms`, `/end-customer-terms`, `/print-farm-agreement` are JavaScript shells; not read.

## Machine profiles for the virtual printers

OrcaSlicer `main`, `resources/profiles/BBL/machine`, fetched 2026-12-29 (release unknown). These are OrcaSlicer's values, not the services'. AGPL project; licence question as in the baseline.

| | P1S (3DAPI) | P2S (X3D) | H2S (X3D) |
|---|---|---|---|
| model_id | C12 | N7 | O1S |
| setting_id (0.4) | GM014 | GM049 | GM037 |
| printable area × height | 256×256 × 250 | 256×256 × 256 | 340×320 × 340 |
| bed_exclude_area | 18×28 mm front-left | none | none |
| layer height at 0.4 | 0.08–0.28 | 0.08–0.28 | 0.08–0.28 |
| gcode_flavor | marlin | marlin | marlin |
| chamber temp control | 0 | 0 | 1 |
| max speed X / accel | 500 / 20000 | 1000 / 20000 | 1000 / 20000 |
| default process | 0.20mm Standard @BBL X1C | … @BBL P2S | … @BBL H2S |
| default bed | Textured PEI Plate | Textured PEI Plate | Textured PEI Plate |

Start, end, layer-change and filament-change G-code live in separate files named by the machine JSON's `include` key, so a virtual printer has to resolve `inherits` *and* `include`.

Start sequences differ in kind, not only in temperatures:
- P1S (6,551 chars): bed then nozzle heat, AMS load (M620/M621), `G28 Z P0 T300`, nozzle to 140 °C, `G29 A X Y I J` over the first-layer rectangle, M970.3 vibration sweeps, `G29.1 Z{-0.04}` for textured PEI.
- P2S (11,752) and H2S (11,900): `M620 M` remap, M620.10/M620.11 flush parameters, plate and foreign-object detection (`gcode_claim_action` 74/75), chamber wait `M191`; H2S also heats the chamber (`M141`).
- All use slicer placeholders (`{nozzle_temperature_initial_layer[…]}`), so they are templates, not literal G-code.

## Craftcloud: spec unchanged

https://api.craftcloud3d.com/api-docs.json — v5, 33 operations, no `securityDefinitions`, 9 currencies, option enum (`infill_40/60/80/95/100`, tolerances, economy, expedited), `note` maxLength 1024. No G-code, 3MF, layer, nozzle or printer field. Catalogue: 383 materials (377), 3,881 configurations (3,874), 181 providers (177), FDM 1,483 (same). Catalogue `defaultLayerHeight`/`defaultInfill` are mostly 0.2/20 for FDM: descriptive, not orderable. Help article on formats and terms page: HTTP 403, not checked.

## Slant 3D: API unchanged

https://slant3dapi.com/v2/api/openapi.json — 2.0.0; `type` enum `["stl"]`, "currently only STL supported"; order items take file, filament, quantity; no layer, infill, nozzle or printer field; supports "Internally decided"; USD; 3 keys; 100 requests/min. `Order.options` still an undocumented nullable object. MCP server unchanged (STL up to 40 MB). The website's quote box says "STL, 3MF, STEP or OBJ" (not in the baseline notes; may not be new). "We slice, print, QC…".

## Materialise OnSite: unchanged

https://api.onsite.materialise.com/documentation/v1/swagger.json — same 16 operations and OAuth client credentials by application; product options are technology, material, finishing, colour, `keepPartOrientation`, `doNotHollow`; EUR/USD/GBP/PLN. No print settings, no G-code.

## Shapeways API: unchanged

https://api.shapeways.com/ still revision "20121123", materials "20130228". OAuth2 as before. Developer terms dated 9 August 2018, 5 % fee per API order. No print settings. Support page on formats: HTTP 403, not checked. Whether orders are still served after the relaunch [unverified].

## JLC3DP: public pages unchanged

FDM page still says "upload your STL files". https://api.jlcpcb.com lists a 3D Printing API (SLA, MJF, SLM, FDM, SLS, WJP) by application; help article still "Last updated on Nov 10, 2026". API reference is behind approval, so its formats and fields could not be checked.

## PCBWay: unchanged

https://www.pcbway.com/api_cooperation.html and https://api-partner.pcbway.com/Help list PCB, SMT, account and address calls only. No 3D printing API. Access by email.

## Treatstock: unchanged

"Currently, only STL, PLY and 3MF file formats are supported for manufacturing orders"; 3MF up to 5 MB; `private-key` / `public-upload-key`; connection limits 7/15/30. Marketplace; no settings or G-code. Price answers do name the vendor's printer (doc example: `"printer": "US 6: MakerBot Replicator"`) and the order picks it by `providerId`, so the machine model is known before ordering, but nothing about its nozzle or profile. The docs carry no date; their samples are from 2019–2020.

## Could not check

- Any behaviour that needs a key, an order or a POST, including X3D's 415 and 3DAPI's readback.
- 3DAPI legal terms; X3D US terms; JLC API reference; Craftcloud terms and format article; Shapeways format article; web.archive.org (blocked).
- OrcaSlicer release behind the profiles (GitHub API not enabled in this session).
- One web search for other services taking pre-sliced files with shipping found none. Printago takes `.gcode.3mf` but runs the user's own farm. Not a survey.
