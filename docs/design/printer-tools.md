# Printer tools - the print that comes off a printer that exists: design

This is the design record for how the printer among a user's tools, or a service's, decides what a printed part is
routed, checked and analysed as. How to *use* it is the user documentation's job (`docs/source/config_printers.rst`);
this file is for whoever changes it. [`tools-and-shops.md`](tools-and-shops.md) is the record of tools and of the shops
they are kept in, and [`additive.md`](additive.md) that of the print itself; this one starts where the two meet.

Status words, as in [`cmf.md`](cmf.md): **built** is on this branch; **decided** is agreed and not built yet;
**proposed** is not agreed; **open** is not decided at all.

## Contents

1. [Goal](#1-goal)
2. [What PartCAD did before](#2-what-partcad-did-before)
3. [Which printer a part is printed on](#3-which-printer-a-part-is-printed-on)
4. [The part, and the part as it is printed](#4-the-part-and-the-part-as-it-is-printed)
5. [The program](#5-the-program)
6. [What a service has, and what its print is worth](#6-what-a-service-has-and-what-its-print-is-worth)
7. [The services there are, held to this](#7-the-services-there-are-held-to-this)
8. [Specifications](#8-specifications)
9. [Decisions, and what was turned down](#9-decisions-and-what-was-turned-down)
10. [Roadmap](#10-roadmap)

## 1. Goal

**The print that is delivered is the print that was validated.** PartCAD already derives everything it says of a printed
part - how long it takes, where it hangs over air, how much it warps, whether it holds - from its route
([additive.md, 9.3](additive.md#93-the-print-is-the-part)). A route is only the truth about a print if it is the route
that is printed. That takes three things:

- the route is written **for the printer that runs it**: its nozzle, its speeds, what it heats each material to, how it
  homes and starts and ends;
- the analysis is asked of **that** route, and not of one written for a printer of no kind;
- whoever prints it **runs what it was sent** - or PartCAD says that they do not, and how far off the analysis may be.

## 2. What PartCAD did before

A printed part carried its printer with it. `manufacturing: fff:` stated the walls and the infill, which are the part's,
beside the nozzle, the speeds and the temperatures, which are whoever's printer the author had. So:

- one package was right for one printer. Someone with another had to edit the part, which changed its hash and its
  receipt, to learn how long *their* print would take;
- the route had no homing, no heating beyond the part's own temperatures, and its Z was the design's: PartCAD's model of
  a print, and not a program;
- a part that was bought was analysed for the author's printer and sent to somebody else's as a STEP file, with nothing
  to say how the two relate.

## 3. Which printer a part is printed on

**Built** (`partcad.printers.choose_async`). It follows the user's Build vs Buy choice, with the default `procurement`
takes - what can be bought is bought until they say otherwise:

| The part | Its printer |
| --- | --- |
| is chosen to be built | the shop's default `3d-printer` |
| is bought by a vendor and an SKU | none: it is what it comes as |
| is made to order by a provider that names a printer | that one, the provider's `tools:` |
| is made to order by a provider that names none | none, and it is said that the print is unknown |
| can be had from nobody | the shop's default |

With no printer, the part is taken as it is declared, byte for byte as before. Which one it was, and why, is logged once
a request. In an assembly the choices are the assembly's own and each print in it is taken as that print is made.

One question, one answer: `pc design cam`, `pc cae`, `pc qual`, the CAM and Analysis tabs and the MCP server all come to
it through `printers.as_made_async`.

## 4. The part, and the part as it is printed

**Built.** The part as a printer makes it is a **second part**: the declaration, with the printer in it under a hidden
key, handed to the factory that makes the part. Everything that reads a printed part's `fff:` - the printability check,
the print time, the deposit, warpage, the material's knock-down - reads the merged settings and needs to know nothing
of printers. It is registered in no package.

**The declared part does not change.** Its hash, its file, its line in a bill of materials and its place in
`partcad-qual.yaml` are the same on every machine, whatever is in anyone's shop. The receipt records which printer a
verdict was reached on (`printer:`), and a verdict reached on another is not this one's.

How the two declarations meet (`printers.merged`), from the least said to the most:

1. the printer's `fff:`, its usual settings;
2. what the part states: layers, walls, infill, which way up - what the print *is*;
3. the printer's `materials:` for the part's material, for what it is printed *at* - temperatures and cooling. A figure
   tuned on this machine for this filament is worth more than the author's;
4. the machine's own `travel`, `acceleration` and `jerk`, always.

A part that states another nozzle or filament than the printer has, a layer it does not lay, or a temperature it does
not reach is refused, as is one bigger than its `volume`. Nothing is rounded to what the printer can do: that would be a
print nobody validated.

A printer states what a program and its analysis need - `nozzle`, `filament`, `layerHeight`, `lineWidth`, `feed`,
`travel`, `acceleration`, `jerk`, and both temperatures for each material it lists - or is refused, naming what is
missing. That is the rule `additive.md` set for the checks ("no limit is PartCAD's"), one step earlier.

`cooling:` turns a `fan:` into the convection coefficient `pc cae warpage` solves with, on the line between the fan
stopped and at full speed: two figures a user can measure, where one is a law nobody has for their printer.

## 5. The program

**Built** for PartCAD's own writer (`//builtin/cam/cam_fff.py`); **decided** for the slicer packages.

- **The route does not move.** Where the design is laid on the bed is worked out as the program is written: centred,
  its first layer on the plate. What is judged and what is deposited stay in the design's frame.
- **`gcode: start:` and `end:`** are the machine's own commands, with values between braces: `{nozzleTemperature}`,
  `{bedTemperature}`, `{minX}`... The names are a closed list, and an unknown one is refused when the tool is read, not
  when a print starts. PartCAD splits a template into text and names once, and a writer gets the pieces.
- After the start, the units, the modes and the temperatures are said again, without waiting, because a start may be one
  macro that sets its own. After the end, the heaters and the fan are off whatever it said.
- **A program with no `start:` says not to run it**, at its top and as a warning: it neither homes nor waits for heat.
- **A slicer is named by the printer**, `fff: implementation:` with `params:` for its profile. It outranks the part's: a
  part cannot know which slicer a printer needs. A Bambu printer is the case that settles it - its start is thousands of
  characters of template that only its slicers resolve, and it takes a `.gcode.3mf`, not text.
- **A slicer of one's own is a proxy to a real one** (`cam: <type>: proxy:`, `output.PROXY_KEY`). The slicer packages do
  not know of a printer, and a user whose printer needs one more thing should not have to fork a package to say it. The
  script gets `proxy(path, request)`, which runs the other implementation in the same process, and inherits what that
  one runs in and says of itself. Running both in one process is what makes it one sandbox, one image and one answer; a
  second run of a second implementation, the first one's output its input, would have had to say how a program travels
  between two containers. Turned down: hooks around an implementation (`before:`, `after:`), which is this with two
  scripts and no way to ask twice.
- **What a slicer's program makes is read off it** (`//builtin/cam/cam_program.py`). A slicer answers with a program and
  no geometry, so until this a part that *is* its print had none with any implementation but PartCAD's own. Making it by
  PartCAD's route at the same settings was turned down: it is another print, and the analysis is of the one that is
  printed. Each move that feeds is a bead of the width its filament comes to; what the slicer's comments say is skirt,
  brim, raft, support or tower is not the part; and the print is put where the design is, or refused where it is not its
  size. Checked against PartCAD's own program read back, and against PrusaSlicer 2.7.2's.
- **An implementation says it wrote for the printer** (`stats["printer"]`). One that was told of a printer and does not
  is warned about: it may have written a program with somebody else's start.

## 6. What a service has, and what its print is worth

**Built** (`providers: <name>: tools:`, `tool_kinds.TAKES`, the cart's `program`).

A provider that prints declares its printer the way a user does, as a **virtual** `3d-printer`, a part of its own
package, and says what it does with what it is sent:

| `takes:` | The service | PartCAD sends | The analysis is |
| --- | --- | --- | --- |
| `program` | runs the program | the program, the very bytes that were analysed | **of this print** |
| `project` | slices with the settings that came in the file | the design and the settings | close: walls, layers and infill are the same, the path is not |
| `model` | slices with its own | the design | what to expect of its print |

`model` is assumed where nothing is said. Anything short of `program` is said in the log, on every request.

- **The program is not written again to be sent.** `printers.program_async` is the route the analysis read.
- **A part the service's printer cannot print is not offered to it**, with the reason.
- `takes: program` with a printer that has no `start:` or `end:` and no slicer is an error of the provider's package: it
  would be sent a program that cannot start.

## 7. The services there are, held to this

Surveyed on 22 November and again on 29 December 2026, from what each publishes.

**No service runs a customer's own program through a public API today.** One did, X3D Studios, and stopped on
17 December. Two run it when a person asks them to:

| Service | `takes` | Its printer | What PartCAD can do |
| --- | --- | --- | --- |
| X3D Studios, a printer rented by the hour (US) | `program` | Bambu H2S or P2S | no provider: it is a signed-in web page. The rented printer is a **tool in a shop** of its own, and the user uploads what `pc design cam` wrote |
| Newmatik (DE) | `program` | not named | ask which printers, and whether there is an API |
| 3DAPI (US, EU) | `project` | Bambu P1S, 0.4 mm, 0.2 mm layers | a provider; needs a project writer |
| BrallyWorks (US) | `project` | Bambu, 256 mm cube, 0.4 mm; its own temperatures | a provider that quotes; a person pays |
| Hark Tech (UK) | `project`, perhaps `program` | Creality K2, Bambu A1 | ask |
| ply (US) | `project` | not named | ask |
| X3D Studios, orders by API (US) | `model`, told layers, infill and nozzle | Bambu H2S or P2S, whichever is free | a provider |
| Slant 3D, Craftcloud, Materialise OnSite, Shapeways, JLC3DP, Treatstock | `model` | none published | providers with no `tools:`: the part is as declared |

What follows for the design:

- **`takes` has to be a property of the provider's *tool*, not of the provider.** One company can run a program on one
  machine and slice for another. It is.
- **A rented printer is the user's printer.** Nothing about it is a purchase of a part, and a shop of its own keeps it
  apart from the one at home. This is the only way today to have a print by a third party that is exactly the one
  PartCAD validated.
- **Bambu printers are most of what there is**, and every one needs its own slicer to start. So the slicer packages
  (`partcad/partcad-orca` first) reading `request["printer"]`, and writing a `.gcode.3mf` and a project `.3mf`, is
  what stands between this design and a service.
- **A service that hands back the project it prints** (3DAPI's `production_version`) can be held to its virtual printer:
  its plugin compares the settings in that file with the ones that were analysed, and refuses a quote that differs.
  **Proposed**, as part of that plugin.

## 8. Specifications

Requirements use SHALL; each is pinned by the tests named.

**Requirement: a printer is complete.** A `3d-printer` SHALL state its volume and every setting a program and its
analysis need, for each material it lists; nothing SHALL be assumed. (`test_tool.py`.)
- *Scenario:* `volume:` on a `cnc` → refused: only a `3d-printer` has one.

**Requirement: every client sends the shop.** Every client SHALL send it with every method that asks of a print.
(`test_printers.py`, `test_mcp_server.py`, `shops.test.ts`.)

**Requirement: the printer follows the choice.** A printed part SHALL be routed, checked and analysed for the printer of
[section 3](#3-which-printer-a-part-is-printed-on), and SHALL be as declared where there is none. (`test_printers.py`.)
- *Scenario:* made to order by a service, a printer in the shop → the service's; `pc manuf bvb --build` → the shop's.

**Requirement: the declared part stays.** Being printed SHALL NOT change a part's hash, file, receipt entry or line item.
(`test_printers.py`.)

**Requirement: the print fits the printer.** A part of another nozzle or filament, beyond the printer's limits or bigger
than its volume SHALL be refused, naming both figures. (`test_printers.py`, `test_printer_route.py`.)

**Requirement: what is sent is what was analysed.** A provider that `takes: program` SHALL be sent the bytes the analysis
was of, and the cart SHALL name the printer. Any other SHALL be sent no program. (`test_printers_supply.py`.)
- *Scenario:* the program in the cart equals the file `pc design cam` writes for the same choice, byte for byte.

**Requirement: a program that cannot start says so.** (`test_printer_route.py`.)

## 9. Decisions, and what was turned down

- **The virtual printer is an ordinary tool.** A second format for services would be a second reader, and a service's
  printer could not be tried from a shop, which is how a user finds out what a service will make of a part.
- **A second part, not a changed one.** Changing `fff:` in place would have made a part's hash depend on whose machine it
  is read on, and a receipt committed by one person stale for the next.
- **A client that sends no tools gets the old answer**, rather than the daemon guessing at a shop: the daemon may be
  someone else's.
- **Refuse rather than adapt.** A layer height the printer does not lay could be moved to the nearest it does. The part
  would then be one its author has not seen, under its own name.
- **Copying slicer profiles into packages was turned down.** OrcaSlicer's, Bambu Studio's and PrusaSlicer's are AGPL-3.0,
  Cura's LGPL-3.0, and Prusa's settings repositories state no licence at all. A bed size or a nozzle temperature is a
  fact and is written down with its source; start and end templates are not copied. They are read at run time from the
  slicer that has them, in its own container. This is a reading of the licences and not legal advice.
- **Web sessions were turned down** for the rental at X3D Studios: automating a signed-in page to upload a file and start
  a paid printer is a purchase nobody confirmed, through an interface its owner does not offer.

## 10. Roadmap

| Step | Status |
| --- | --- |
| The printer chosen by Build vs Buy; the part as it is printed; assemblies | built |
| PartCAD's own program for a printer: bed, start, end, retraction | built |
| `providers: tools:` and `takes:`; the program in the cart | built |
| A slicer of one's own over a real one (`proxy:`); the print read off any slicer's program | built |
| The CLI, the MCP server and the IDE send the shop | built |
| `partcad-orca`, `-prusa` and `-cura` read `request["printer"]`: profile by name, start and end the slicer's own, `stats["printer"]` | decided |
| `partcad-orca` writes `.gcode.3mf`, and a project `.3mf` for `takes: project` | proposed |
| A 3DAPI provider, with its P1S as a virtual printer, held to `production_version` | proposed |
| Send a program to the user's own printer (OctoPrint, Moonraker, PrusaLink), a client's job on the user's machine | proposed |
| Several printers of one kind: print what is due on whichever is free | open |
