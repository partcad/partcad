# The object header, its drawers, and what the Requirements tab opens with

What says which object is on screen, and where its parameters are set. A note of
[ide/vscode/AGENTS.md](../../../ide/vscode/AGENTS.md). The tabs under it are in
[digital-thread.md](./digital-thread.md), and the daemon's half in
[../daemon/digital-thread.md](../daemon/digital-thread.md).

**There is no Inspector view.** It sat in a far corner of the window, away from what it explained. Everything it
did is in the Digital Thread now, where the object it describes is shown: a row at the very top of the panel
(`#object-header`), and a drawer between that row and the tab strip (`#object-drawer`). What it did that was no
view -- asking for the render and counting completions, cancelling a superseded render, opening the object's source
beside the viewer, `keepEditor`, `changeType` -- is `Inspection` in `src/inspection.ts`, with the behaviour and the
tests it had ([explorer.md](./explorer.md)).

## The row

`src/webview/objectHeader.ts`. Left to right: the kind's chip (the Explorer's icon and the name in capitals), the
path (the package in the description colour, `:`, the name bold; a package is its whole name), a copy button, a
chip per parameter whose applied value is not its default, and at the right the two toggles, **Parameters** (with a
badge counting what the object declares) and **Details**, each with a chevron and `aria-expanded`.

**The row is drawn from the show, and the daemon is asked the rest.** The kind, the package and the name are the
show's, so the row is there the moment anything is shown -- an object, a package, a declaration, software -- and is
what says what is on screen when no tab strip is drawn (a colour opened alone, an interface). The parameters are
`params.object`'s, asked on every show; until they are in, Parameters is disabled and says it is asking.

**The header's data comes from the daemon, not from the Explorer's row**, because the panel shows objects no row
was clicked for: a link in Contents, `pc ide view`, a topology finding's **Show**. The questions are four
`fetchTab`s under ids that are no tab's (`HeaderId` in `messages.ts`: `header`, `parameters`, `details`,
`description`), so each is answered by token, dropped when another object is shown and cancelled by the host's
`InFlight` as a tab's is:

| Id | Command | Method | Asked |
| --- | --- | --- | --- |
| `header` | `partcad.describeObject` | `describe.object` | on every show |
| `parameters` | `partcad.objectParams` | `params.object` with `json` | on every show of a kind that takes parameters (`PARAMETRIC_KINDS`) |
| `details` | `partcad.objectInfo` | `info.object` with `data` | the first time the Details drawer is open for a show |
| `description` | `partcad.describeObject` | `describe.object` with `images` | when the Requirements tab is looked at |

What was answered is kept while the *same declaration* is shown again (`declarationOf`: the package, the kind and
the name less its `;values`) -- an edit saved, other values applied -- so that a drawer does not empty while it is
asked again, and dropped for another object.

**The applied values are the show's** (`params`, `KEY_PARAMS` in `partcad_ide_client.protocol`): every parameter
the object was built with, which is how the header says what `pc ide view -p ...` was built with. A PartCAD older
than the key sends none, and `params.object`'s `applied` -- asked with the instance's name -- is used instead.
"Differs from its default" is a comparison of two texts (`valueText` in `src/common/objectParams.ts`, shared with
the host): nothing here says what a value means.

**One drawer at a time, remembered.** Opening one closes the other and a click on the open one closes it
(`afterClick`). Which is open is kept from one object to the next, as a strip keeps its tab, and across a reload
of the webview (`keptState`/`keepState` in `host.ts`, the one use of `vscode.setState`). A drawer the object on
screen does not have is not drawn and *stays remembered* (`drawnDrawer`), so the next object that has it opens on
it.

**A toggle that does not apply is disabled and says why, never hidden** (`toggleStates`), as the strips do for
tabs: Parameters for an object that declares none and for the kinds that take none; both for a shape that belongs
to no package, about which there is nothing to ask the daemon.

**Narrow, it drops what is said elsewhere.** The row is a CSS container: under one width the value chips go (they
are in the drawer), under a narrower one the kind's name goes and its icon stays. The package elides before the
name (`flex-shrink`), and the name and the two toggles always stay. The drawer has a capped height and scrolls
inside itself, pushing the tabs down.

The icons are drawn as SVG paths in the text colour (`kindIcons.ts`): a webview cannot name a theme icon and may
load no font. The kinds the Explorer draws from a file of `resources/` are copied from it, and
`viewerHeader.test.ts` holds each copy to its file; the four it draws with a theme icon (a part, a colour, a
material, a finish) are drawn after those.

## The Parameters drawer

`src/webview/parametersDrawer.ts`. A grid of cells that wraps with the width, one per declared parameter: the name,
a muted line with its type and bounds (`typeLine`), its `desc` as the tooltip, and a control chosen by the
declaration alone (`controlOf`): a checkbox for a `bool`; a segmented choice for an `enum` of up to four short
values and a `<select>` beyond that; a slider with a number field kept in step for an `int` or a `float` with both
`min` and `max`; otherwise a number field (`int`) or a decimal text field (`float`); a text field for a `string`.
An `array` is shown, read-only, with a note that it is edited in the declaration -- do not grow it into an editor.
An array the object is **shown with** is not lost for being read-only: **Apply** sends it back as the list it was
shown with, and the copied reference carries it. Only the field cannot change it.

**Changes are applied explicitly** (the owner's decision). Nothing is shown again until **Apply** is pressed or
Enter is pressed in a field. Apply posts `applyParameters`, and the host runs the Explorer's inspect command for
the kind with the values (`PartcadViewer.applyParameters`), which is what the Inspector's Update did -- except that
it passes `keepEditor`, since applying a value is no navigation and the source is already where the user left it.
The drawer stays open; the show that comes back carries the new values and the grid starts from them. Apply is
enabled only while a field holds something other than what is applied (`isPending`).

**Values are sent as typed** and read by the daemon (`assignments`): only what differs from its default, a flag as
the boolean it is. Nothing is parsed or held to its bounds here beyond what the HTML controls do.

**The grid is not rebuilt for an answer equal to the one on screen**: every show asks again, and somebody may be
typing (`ParametersDrawer.show`, as the CAM tab's form).

## The Details drawer

`src/webview/detailsDrawer.ts`. Two columns, stacked where the panel is narrow.

Left, a property list (`propertyRows`): Kind; **Type**, which is the list the Inspector had -- the same options
(`typeOptions`), the same conversion (`convertObject.ts`, its dialog, `typeUnchanged`) and the same reasons when it
is not offered (`whyNotConvertible`), the reason written under the type rather than only in a tooltip; Package,
which opens the package as a click on its folder does; Source, which opens the file where there is one; Declared
in, which goes to the declaration; and what the Inspector showed for the kind -- an alias's target and its package,
software's path and hash, a package's parent and git address, a declaration's display and whether it can be made.
The description is here only for the kinds with no Requirements tab (`DESCRIBED_HERE`: interface, colour, material,
finish).

**Whether a type can be changed is the host's to add** (`typeChangeOf` in `src/viewer/header.ts`), to the daemon's
answer: it turns on whether the object's file is in the workspace, which only this window knows.

Right, a scrollable monospace box with what `pc info` says of the object as it is shown, under the exact command,
with Copy. `info.object` only logged; with `data` it answers `{text, command, errors}` instead, so the CLI's
output does not change. The show's name carries the applied values (`bracket;thickness=6.5`), so it is asked about
that instance.

## Description and images, at the top of the Requirements tab

`src/webview/describe.ts`, put above the tab's summary by `RequirementsView.setLead` for every kind that has the
tab (`REQUIRED_KINDS`). **Description** is the object's `desc`, with an Edit button that turns it into a textarea
with Save and Cancel, in the style of the tab's forms. **Images** is the object's `images:` as thumbnails -- the
bytes come from the daemon, since a webview fetches nothing -- each opening its file and each removable, and an
**Attach** tile that picks a file or takes a drop. Not for software or a package, whose declarations have no
`images:` (`description.takes_images`, read off the schema).

Both are written by `describe.edit`, the way `requirements.add` writes: comments kept, the package reloaded. Both
are read-only, saying why, wherever the tab's requirements are -- the daemon's `editable` is the one answer.

**An attached file outside the package is copied into `<package>/images/`**, by the daemon, under its own name --
or with a number after it where that name is taken by other bytes; the same bytes again are the same file. The
host decides which it is (`withinPackage`): a file picked inside the package is added by its path, and anything
else, a file dropped on the tile included, is sent as bytes.
The copy is made **inside the edit, under the lock that writes the list**, so two attaches at once both land, and
a link in `images/` is never written through. A copy whose edit failed is removed again, through the directory and not a path, **still under that
lock** (`describe_edit` takes `Project._editing()` around the edit and its cleanup), so a request on another context
never declares a file that is about to be taken back.

## Software, and the kinds' tab sets

Software opens in the panel like every other kind, shown by the host (`PartcadViewer.showSoftware`, as a package
and a declaration are: there is no render to wait for): the header, and two tabs, **Requirements** and
**Operations**. It opens on Requirements unless Operations was the tab last opened, which is why Requirements is
not `secondary` for it (`isSecondaryGroup`). Which groups each kind has is `panelGroups` in `messages.ts`.

Which requirements a kind is offered is the daemon's to say (`kinds`, `physics_fields`, `has_names`, from
`partcad.requirements.REQUIRED_OF`), and the tab leaves the rest out, as it always did for a package. A sketch's
physics is its size: the daemon says to call the list **Size** (`labels`) and to ask for X and Y (`vector_axes`).

## `pc ide state`

The `inspector` entry is kept, with the fields it had (the owner's decision: scripts and agents read it). It is
filled from the panel (`PartcadViewer.inspectorState`, `shownForState` in `src/viewer/header.ts`): the object on
screen, the Details drawer's rows as `properties`, each field of the Parameters drawer as `value`, and what the
object is shown with as `applied`. `live` keeps its meaning. The viewer's own entry gains `header`: the reference,
the drawer open and what each toggle says.

## Tests

`src/test/suite/viewerHeader.test.ts` (the row, the drawers, the description, the tab sets),
`viewerHeaderHost.test.ts` (the host's half, the state, that the view is gone), and on the Python side
`tests/partcad_client/test_vscode_object_header.py`, which holds the kinds, the show's key, the methods asked and
the kind flags to PartCAD's, and `tests/partcad_service_json_rpc/test_object_header_rpc.py`.
