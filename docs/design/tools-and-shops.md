# Tools and shops - what an object is made and put together with: design

This is the design record for how PartCAD knows what a user makes things with: tools, the shops they are kept in, and
what the steps of an assembly are done with. How to *use* it is the user documentation's job
(`docs/source/config_tools.rst`); this file is for whoever changes it.

Status words, as in [`cmf.md`](cmf.md): **built** is on this branch; **decided** is agreed and not built yet;
**proposed** is not agreed; **open** is not decided at all.

## Contents

1. [Goal](#1-goal)
2. [A tool is a part or an assembly](#2-a-tool-is-a-part-or-an-assembly)
3. [A shop](#3-a-shop)
4. [What a step is done with](#4-what-a-step-is-done-with)
5. [In the IDE](#5-in-the-ide)
6. [Specifications](#6-specifications)
7. [Decisions, and what was turned down](#7-decisions-and-what-was-turned-down)
8. [Roadmap](#8-roadmap)

## 1. Goal

A package says what an object is. What it is made with - this screwdriver, that vise, the router in the corner - is
whoever makes it's, and differs from one machine, and one workshop, to the next. PartCAD kept one such thing on the
user's machine already, what they build and what they buy (`<state>/garage/default/bvb/`), named so that a second
workshop would be "a directory rather than a migration". This gives that directory the rest of what is in a workshop:
tools, described well enough to plan with, and a place to choose them in.

## 2. A tool is a part or an assembly

**Built** (`partcad.tool`, `partcad_utils.tool_kinds`, the schema's `tool`).

A tool is a thing with a shape, a mass and mating surfaces, and PartCAD has a word for that. So a tool is a part or an
assembly with a `tool:` section, in any package, and there is no registry of tools beside the objects:

```yaml
tool:
  type: driver
  interfaces:
    tip: phillips-2-tip                 # an interface the object implements
    grip: [thumb, index]     # or instances of one
```

| `type` | Method | Has to name | May name | Settings of its own |
| --- | --- | --- | --- | --- |
| `cnc` | subtractive | | `spindle`, `bed` | open |
| `laser` | subtractive | | `head`, `bed` | open |
| `drill` | subtractive | | `spindle`, `bed` | |
| `saw` | subtractive | | `blade`, `bed` | |
| `3d-printer` | additive | | `head`, `bed` | [below](#8-roadmap) |
| `driver` | assembly | `tip` | `grip` | |
| `holder` | assembly | `hold` | `grip` | |

- **An interface role is a name for what the object already implements**, never a declaration of an interface. It is
  written as an instance (`thumb`), as an interface (`phillips-2-tip`, or a full path), which is every instance of it, or as both,
  and is resolved against the built object. A role naming something the object does not implement is an error that says
  what it does implement.
- **`driver` and `holder` have to name what they work with**, because without it nothing can place them; the machines do
  not, because nothing places a machine yet.
- **`grip` does not say whose.** The two points a screwdriver is held by are the same for fingers and for a gripper, and
  which hand comes is the business of whoever plans the assembly.
- The object's hash leaves `tool:` out (`_NON_GEOMETRIC_CONFIG_KEYS`): a changed temperature does not rebuild a printer.
- **PartCAD comes with one**, `//builtin/tools:screwdriver`, so that an assembly can name a tool before anybody has
  modelled theirs. It is a STEP file made for this, of no brand and with no maker's dimensions, and `//builtin/tools`
  depends on no other package: it is there without a network.

## 3. A shop

**Built** (`partcad_utils.shops`, `pc manuf shops`, `pc manuf tools`, `pc manuf bvb`).

```text
<internal state dir>/shops/<alias>/shop.json    {"name", "desc"}
                                  /tools.json   {"tools": [{"object", "type", "default"}]}
                                  /bvb/<object>.json
```

- **An alias and a name.** The alias is what refers to a shop: the directory, the `shop` option, `PC_SHOP`, `--shop`,
  the IDE's `partcad.shop`. It is ASCII letters, digits, `.`, `_` and `-`, and no two differ only in case, because some
  file systems cannot tell those apart. The name is what people read, in any words of any language, and nothing looks a
  shop up by it - so it can be changed at any time with nothing to update.
- **`default` always exists**, is called "My garage" until it is given another name, and can neither be removed nor be
  given another alias. A shop that is named and is not there is an error: an empty one in its place would quietly make
  things with nothing.
- **One is in use** at a time: the user configuration's `shop`, or `PC_SHOP`, or the workspace's own choice in the IDE.
  The shop commands take `--shop`.
- **An entry holds the full path and the type**, not what the tool says of itself. The type is written down so that a
  client can list a shop without a daemon; the rest is read from the object every time, so that what is corrected in a
  package is corrected everywhere.
- **At most one default of each type.** A tool added to a type without one becomes it. Removing the default leaves none:
  which of the others to use instead is the user's to say.
- **It is the client's**, like the choices in it. It is sent with each request (`bvb`, `tools`) and never read by a
  daemon, which may be on another machine and may serve several users.
- **`garage/` becomes `shops/`** once, by whichever client looks first. A released PartCAD wrote the choices under
  `garage/default/bvb/`, which is a shop as it is. The rename is a single one, so nothing is ever in both.
- `pc bvb` became `pc manuf bvb`, since what is built, with what, and where is one subject. The old name is a hidden
  alias.

## 4. What a step is done with

**Built** (`how: tool:`, `partcad.tool.wanted`, the instructions).

A connection already says how a part goes on: the force, the torque, the thread, what it is held by. It now says with
what, as one tool or a list:

```yaml
how:
  tool: [//builtin/tools:screwdriver, holder]
  turnTorqueMax: 0.4
```

- **A path or a type.** A path is the tool the author means, and travels with the package. A type is "whatever you use
  for that": the default tool of that type in the shop of whoever builds it.
- **Only a `driver` or a `holder`** puts things together. Naming a `cnc` is a mistake, and is said to be one.
- **A tool is no part of the assembly.** It is in no bill of materials and in nothing that is built, a file naming one
  that cannot be found still builds, and its hash does not depend on whose shop it is read in. `pc qual test` (the
  `connect` check) is what looks the tools up and fails what is not one.
- **It does not say how the part moves**, so a connection with only a `tool:` is still one that does not say whether
  the part is pushed, snapped or screwed in.
- The instructions list the tools on the first page and draw them at each step. A type nobody keeps a tool of is said
  in words, since there is nothing to draw.

## 5. In the IDE

**Built** (`ide/vscode/src/PartcadShops.ts`, "My Shops").

The view reads and writes the same files as `pc manuf`, with rules of its own copied from `partcad_utils/shops.py` and
held to it by tests, because a shop has to be there before a daemon is. Which shop a *workspace* uses is a setting of
that workspace: two projects open at once are made in two places as often as not, and a choice kept for the user would
have each window change the other's.

## 6. Specifications

Requirements use SHALL; each is pinned by the tests named.

**Requirement: a tool.** A part or an assembly with a `tool:` section SHALL name a known `type`, SHALL name every
interface its type has to have, and SHALL name only interfaces and instances it implements. (`test_tool.py`,
`test_tool_kinds.py`.)
- *Scenario:* a `driver` with no `tip` → refused, saying that a `driver` has to name its `tip`.
- *Scenario:* `tip: hex` on a screwdriver that implements `phillips-2-tip` → refused, saying it implements `phillips-2-tip`.

**Requirement: shops.** A shop SHALL be referred to by its alias and shown by its name. The `default` shop SHALL always
exist and SHALL NOT be removed or given another alias. A shop that holds anything SHALL be removed only with `--force`.
A shop that is named and does not exist SHALL be an error. (`test_shops.py`, `test_manuf_commands.py`, `shops.test.ts`.)
- *Scenario:* `garage/default/bvb/` left by a released PartCAD → its choices are the default shop's.
- *Scenario:* a workspace whose `partcad.shop` is `../elsewhere` → refused, and nothing outside `shops/` is read.

**Requirement: tools in a shop.** `pc manuf tools add` SHALL keep a full path, SHALL refuse an object that is no
usable tool, and SHALL make the first of a type its default; there SHALL be at most one default of each type.
(`test_shops.py`, `test_manuf_commands.py`.)

**Requirement: the shop stays with its client.** A daemon SHALL read no shop; a request SHALL carry it, and its
effect SHALL end with the request. (`test_connect_tools.py`, `test_mcp_server.py`, `shops.test.ts`.)

**Requirement: what a step is done with.** A connection SHALL name tools by type or by path; the instructions SHALL show
them at that step; what is no tool, or puts nothing together, SHALL fail the `connect` check and SHALL NOT keep the
assembly from being built. (`test_connect_tools.py`.)
- *Scenario:* `tool: driver`, no driver in the shop → the step says to use a driver.

## 7. Decisions, and what was turned down

- **Tools as objects, not as entries of the user's configuration.** A tool in `config.yaml` could not be shared,
  versioned, drawn or placed.
- **An alias beside the name**, rather than a directory named by whatever a shop is called. A name with a slash, a
  colon or an accent in it is a file that one operating system cannot make and another spells differently, and a name
  that is also a key is one nobody can change.
- **"Shop" rather than "garage"** for what every command and file calls it: a laboratory and a factory floor have tools
  too. The one everybody starts with is called My garage.
- **The tool is written on the connection, not on the part.** The same screw is driven by hand here and by a robot
  there, and a link that is pushed on takes no driver.

## 8. Roadmap

| Step | Status |
| --- | --- |
| `tool:` on parts and assemblies, seven types, roles resolved against interfaces | built |
| Shops; `pc manuf shops`, `pc manuf tools`; `pc bvb` as `pc manuf bvb` | built |
| Shops and tools shown and edited in the IDE | built |
| `//builtin/tools:screwdriver` | built |
| `how: tool:`, checked, and shown in the instructions | built |
| What a `3d-printer` prints at, and a print routed and analysed for it ([printer-tools.md](printer-tools.md)) | built |
| Whether a tool reaches what it drives, and what it is held by | open |
| `laser` and `cnc` tools with settings: kerf and who offsets it, bed, spindle speeds; a cut routed for its machine | proposed |
