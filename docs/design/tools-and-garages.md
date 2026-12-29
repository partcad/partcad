# Tools and garages - what an object is made with, and the print that comes off it: design

This is the design record for how PartCAD knows what a user, or a service, makes things with: tools, the garages they
are kept in, and how the printer among them decides what a printed part is routed, checked and analysed as. How to
*use* it is the user documentation's job (`docs/source/config_tools.rst`); this file is for whoever changes it.
[`additive.md`](additive.md) is the record of the print itself, and this one starts where it stopped: at the printer.

Status words, as in [`cmf.md`](cmf.md): **built** is on this branch; **decided** is agreed and not built yet;
**proposed** is not agreed; **open** is not decided at all.

## Contents

1. [Goal](#1-goal)
2. [What PartCAD did before](#2-what-partcad-did-before)
3. [A tool is a part or an assembly](#3-a-tool-is-a-part-or-an-assembly)
4. [A garage](#4-a-garage)
5. [Which printer a part is printed on](#5-which-printer-a-part-is-printed-on)
6. [The part, and the part as it is printed](#6-the-part-and-the-part-as-it-is-printed)
7. [The program](#7-the-program)
8. [What a service has, and what its print is worth](#8-what-a-service-has-and-what-its-print-is-worth)
9. [The services there are, held to this](#9-the-services-there-are-held-to-this)
10. [Specifications](#10-specifications)
11. [Decisions, and what was turned down](#11-decisions-and-what-was-turned-down)
12. [Roadmap](#12-roadmap)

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
  to say how the two relate;
- the user's machine-local decisions had one place, `<state>/garage/default/bvb/`, named so that a second garage would
  be "a directory rather than a migration".

## 3. A tool is a part or an assembly

**Built** (`partcad.tool`, `partcad_utils.tool_kinds`, the schema's `tool`).

A tool is a thing with a shape, a mass and mating surfaces, and PartCAD has a word for that. So a tool is a part or an
assembly with a `tool:` section, in any package, and there is no registry of tools beside the objects:

```yaml
tool:
  type: driver
  interfaces:
    tip: ph2                 # an interface the object implements
    grip: [thumb, index]     # or instances of one
```

| `type` | Method | Has to name | May name | Settings of its own |
| --- | --- | --- | --- | --- |
| `cnc` | subtractive | | `spindle`, `bed` | open |
| `laser` | subtractive | | `head`, `bed` | open |
| `drill` | subtractive | | `spindle`, `bed` | |
| `saw` | subtractive | | `blade`, `bed` | |
| `3d-printer` | additive | | `head`, `bed` | [section 7](#7-the-program) |
| `driver` | assembly | `tip` | `grip` | |
| `holder` | assembly | `hold` | `grip` | |

- **An interface role is a name for what the object already implements**, never a declaration of an interface. It is
  written as an instance (`thumb`), as an interface (`ph2`, or a full path), which is every instance of it, or as both,
  and is resolved against the built object. A role naming something the object does not implement is an error that says
  what it does implement.
- **`driver` and `holder` have to name what they work with**, because without it nothing can place them; the machines do
  not, because nothing places a machine yet.
- **`grip` does not say whose.** The two points a screwdriver is held by are the same for fingers and for a gripper, and
  which hand comes is the business of whoever plans the assembly.
- The object's hash leaves `tool:` out (`_NON_GEOMETRIC_CONFIG_KEYS`): a changed temperature does not rebuild a printer.

## 4. A garage

**Built** (`partcad_utils.garage`, `pc manuf garage`, `pc manuf tools`, `pc manuf bvb`).

```text
<internal state dir>/garage/<garage>/garage.json    what it is, in a line
                                    /tools.json     {"tools": [{"object", "type", "default"}]}
                                    /bvb/<object>.json
```

- **`default` always exists** and cannot be removed or renamed. Others are created, and a garage that is named and is
  not there is an error: an empty one in its place would quietly analyse a part for no printer.
- **One is in use** at a time: the user configuration's `garage`, or `PC_GARAGE`. The garage commands take `--garage`.
- **An entry holds the full path and the type**, not the settings. The type is written down so that a client can list a
  garage, and find its default printer, without a daemon; the settings are read from the object every time, so that a
  corrected temperature is corrected everywhere.
- **At most one default of each type.** The first tool of a type becomes it. Removing the default leaves none: which of
  the others to use instead changes every print, and is the user's to say.
- **It is the client's**, like the choices beside it. It is sent with each request (`bvb`, `tools`) and never read by a
  daemon, which may be on another machine and may serve several users. A request with no `tools` comes from a client that
  knows of no printers, and is answered of the part as it is declared: that is what keeps an older client right.
- `pc bvb` became `pc manuf bvb`, since what is built, with what, and where is one subject. The old name is a hidden
  alias.

## 5. Which printer a part is printed on

**Built** (`partcad.printers.choose_async`). It follows the user's Build vs Buy choice, with the default `procurement`
takes - what can be bought is bought until they say otherwise:

| The part | Its printer |
| --- | --- |
| is chosen to be built | the garage's default `3d-printer` |
| is bought by a vendor and an SKU | none: it is what it comes as |
| is made to order by a provider that names a printer | that one, the provider's `tools:` |
| is made to order by a provider that names none | none, and it is said that the print is unknown |
| can be had from nobody | the garage's default |

With no printer, the part is taken as it is declared, byte for byte as before. Which one it was, and why, is logged once
a request. In an assembly the choices are the assembly's own and each print in it is taken as that print is made.

One question, one answer: `pc design cam`, `pc cae`, `pc qual`, the CAM and Analysis tabs and the MCP server all come to
it through `printers.as_made_async`.

## 6. The part, and the part as it is printed

**Built.** The part as a printer makes it is a **second part**: the declaration, with the printer in it under a hidden
key, handed to the factory that makes the part. Everything that reads a printed part's `fff:` - the printability check,
the print time, the deposit, warpage, the material's knock-down - reads the merged settings and needs to know nothing
of printers. It is registered in no package.

**The declared part does not change.** Its hash, its file, its line in a bill of materials and its place in
`partcad-qual.yaml` are the same on every machine, whatever is in anyone's garage. The receipt records which printer a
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

## 7. The program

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
- **An implementation says it wrote for the printer** (`stats["printer"]`). One that was told of a printer and does not
  is warned about: it may have written a program with somebody else's start.

## 8. What a service has, and what its print is worth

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

## 9. The services there are, held to this

Surveyed on 22 November and again on 29 December 2026; the evidence, with sources, is in
[`reports/3D printing services and the printer that prints it.md`](../../reports/3D%20printing%20services%20and%20the%20printer%20that%20prints%20it.md).

**No service runs a customer's own program through a public API today.** One did, X3D Studios, and stopped on
17 December. Two run it when a person asks them to:

| Service | `takes` | Its printer | What PartCAD can do |
| --- | --- | --- | --- |
| X3D Studios, a printer rented by the hour (US) | `program` | Bambu H2S or P2S | no provider: it is a signed-in web page. The rented printer is a **tool in a garage** of its own, and the user uploads what `pc design cam` wrote |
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
- **A rented printer is the user's printer.** Nothing about it is a purchase of a part, and a garage of its own keeps it
  apart from the one at home. This is the only way today to have a print by a third party that is exactly the one
  PartCAD validated.
- **Bambu printers are most of what there is**, and every one needs its own slicer to start. So the slicer packages
  (`partcad/partcad-orca` first) reading `request["printer"]`, and writing a `.gcode.3mf` and a project `.3mf`, is
  what stands between this design and a service.
- **A service that hands back the project it prints** (3DAPI's `production_version`) can be held to its virtual printer:
  its plugin compares the settings in that file with the ones that were analysed, and refuses a quote that differs.
  **Proposed**, as part of that plugin.

## 10. Specifications

Requirements use SHALL; each is pinned by the tests named.

**Requirement: a tool.** A part or an assembly with a `tool:` section SHALL name a known `type`, SHALL name every
interface its type has to have, and SHALL name only interfaces and instances it implements. (`test_tool.py`,
`test_tool_kinds.py`.)
- *Scenario:* a `driver` with no `tip` → refused, saying that a `driver` has to name its `tip`.
- *Scenario:* `tip: hex` on a screwdriver that implements `ph2` → refused, saying it implements `ph2`.
- *Scenario:* `volume:` on a `cnc` → refused: only a `3d-printer` has one.

**Requirement: a printer is complete.** A `3d-printer` SHALL state its volume and every setting a program and its
analysis need, for each material it lists; nothing SHALL be assumed. (`test_tool.py`.)

**Requirement: garages.** The `default` garage SHALL always exist and SHALL NOT be removed or renamed. A garage that
holds anything SHALL be removed only with `--force`. A garage that is named and does not exist SHALL be an error.
(`test_garage.py`, `test_manuf_commands.py`.)

**Requirement: tools in a garage.** `pc manuf tools add` SHALL keep a full path, SHALL refuse an object that is no
usable tool, and SHALL make the first of a type its default; there SHALL be at most one default of each type.
(`test_garage.py`, `test_manuf_commands.py`.)

**Requirement: the garage stays with its client.** A daemon SHALL read no garage; a request SHALL carry it, and its
effect SHALL end with the request. Every client SHALL send it with every method that asks of a print.
(`test_printers.py`, `test_mcp_server.py`, `garage.test.ts`.)

**Requirement: the printer follows the choice.** A printed part SHALL be routed, checked and analysed for the printer of
[section 5](#5-which-printer-a-part-is-printed-on), and SHALL be as declared where there is none. (`test_printers.py`.)
- *Scenario:* made to order by a service, a printer in the garage → the service's; `pc manuf bvb --build` → the garage's.

**Requirement: the declared part stays.** Being printed SHALL NOT change a part's hash, file, receipt entry or line item.
(`test_printers.py`.)

**Requirement: the print fits the printer.** A part of another nozzle or filament, beyond the printer's limits or bigger
than its volume SHALL be refused, naming both figures. (`test_printers.py`, `test_printer_route.py`.)

**Requirement: what is sent is what was analysed.** A provider that `takes: program` SHALL be sent the bytes the analysis
was of, and the cart SHALL name the printer. Any other SHALL be sent no program. (`test_printers_supply.py`.)
- *Scenario:* the program in the cart equals the file `pc design cam` writes for the same choice, byte for byte.

**Requirement: a program that cannot start says so.** (`test_printer_route.py`.)

## 11. Decisions, and what was turned down

- **Tools as objects, not as entries of the user's configuration.** A printer in `config.yaml` could not be shared,
  versioned, drawn or placed, and a service could not publish one.
- **The virtual printer is an ordinary tool.** A second format for services would be a second reader, and a service's
  printer could not be tried from a garage, which is how a user finds out what a service will make of a part.
- **A second part, not a changed one.** Changing `fff:` in place would have made a part's hash depend on whose machine it
  is read on, and a receipt committed by one person stale for the next.
- **A client that sends no tools gets the old answer**, rather than the daemon guessing at a garage: the daemon may be
  someone else's.
- **Refuse rather than adapt.** A layer height the printer does not lay could be moved to the nearest it does. The part
  would then be one its author has not seen, under its own name.
- **Copying slicer profiles into packages was turned down.** OrcaSlicer's, Bambu Studio's and PrusaSlicer's are AGPL-3.0,
  Cura's LGPL-3.0, and Prusa's settings repositories state no licence at all. A bed size or a nozzle temperature is a
  fact and is written down with its source; start and end templates are not copied. They are read at run time from the
  slicer that has them, in its own container. This is a reading of the licences and not legal advice.
- **Web sessions were turned down** for the rental at X3D Studios: automating a signed-in page to upload a file and start
  a paid printer is a purchase nobody confirmed, through an interface its owner does not offer.

## 12. Roadmap

| Step | Status |
| --- | --- |
| `tool:` on parts and assemblies, seven types, roles resolved against interfaces | built |
| Garages; `pc manuf garage`, `pc manuf tools`; `pc bvb` as `pc manuf bvb` | built |
| The printer chosen by Build vs Buy; the part as it is printed; assemblies | built |
| PartCAD's own program for a printer: bed, start, end, retraction | built |
| `providers: tools:` and `takes:`; the program in the cart | built |
| The CLI, the MCP server and the IDE send the garage | built |
| `partcad-orca`, `-prusa` and `-cura` read `request["printer"]`: profile by name, start and end the slicer's own, `stats["printer"]` | decided |
| `partcad-orca` writes `.gcode.3mf`, and a project `.3mf` for `takes: project` | proposed |
| A 3DAPI provider, with its P1S as a virtual printer, held to `production_version` | proposed |
| Send a program to the user's own printer (OctoPrint, Moonraker, PrusaLink), a client's job on the user's machine | proposed |
| Garages and tools shown and edited in the IDE | proposed |
| `laser` and `cnc` tools with settings: kerf and who offsets it, bed, spindle speeds; a cut routed for its machine | proposed |
| The driver and the holder an assembly step needs, named in the instructions and checked for reach | open |
| Several printers of one kind: print what is due on whichever is free | open |
