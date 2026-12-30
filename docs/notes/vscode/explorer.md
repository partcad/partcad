# The Explorer, showing an object and going to a declaration

A note of [ide/vscode/AGENTS.md](../../../ide/vscode/AGENTS.md).

## From an Explorer row to its declaration, and from `partcad.yaml` and ASSY files to the objects they name

A click on a row shows the object; a **double-click** opens the `partcad.yaml` that declares it with the cursor at
the start of the declaration, and **Go to Declaration** on the row's context menu does the same from the keyboard or
under `workbench.list.openMode: doubleClick`. A package's row goes to the `partcad.yaml` of the package it is listed
under, at its key under `dependencies:` -- or, for a subfolder, which nothing declares, to that same parent's file,
with the cursor left where it was: the parent's file is what the row is listed in, which is what was asked for. In the
other direction, every `partcad.yaml` links each declaration to the file its object is made from: the `path:` value,
or the name where the file is `<name>.<extension>`, and doing what **Edit** does on the row; and every other name of
an object in it -- each object and dependency declared, by its name, and each object a declaration points at -- to
that object, doing what "Edit" does on its row where it has a file to edit, and otherwise what a click on the row
does: the object shown, and no file opened. And every ASSY file links
each `part:`, `assembly:` and `scene:` to the object it places, doing what a double-click on the object's row does:
the object shown, and its declaration opened. A link is a `DocumentLink`, so it is underlined as links are and
followed with Ctrl+click, and every kind selects the object's row in the Explorer, as the click it stands for would
have.

**Which fields of a `partcad.yaml` name an object is `RULES` in `src/configReferences.ts`, kept by hand**: an alias's
or an enrich's `source:` (with `package:`, as `reference.source_of` puts them together), an extrude's or a scene's
`sketch:`, `visual:`, a scene's `medium:`, a material's `color:`, the colour, material and finish of `parameters:` and
`with:`, `implements:` and `inherits:` (and the `sketch:` of an instance of either), an interface's `alias:` -- or the
interface it is declared as outright -- and its `mates:`, a port's `sketch:`, and at the top level `cover:` and
`mates:`. A colour, material or finish is a reference only when it has a `:` in it, since `red` and `"#C91A09"` are
colours of their own (`object_dependencies._package_of`); a key or a value with `{{ }}` or `%...%` in it is no one
object as written. The schema marks some of these fields (`object-reference`) and not all, and each factory reads its
own, so there is no PartCAD table to copy: `configReferences.test.ts` holds `RULES` to the schema both ways it can --
every place the schema uses `object-reference` is mapped to the rule that reads it, so a new one fails until a rule
does, and every field a rule names is one the schema has. A field that names objects and is not marked is found by
nobody; mark it in the schema and the test says where the rule goes.

Those links run `partcad.showObject` with the reference and the `partcad.yaml` it is written in, and
`followObjectLink` resolves it against that file's package and selects the row -- a dependency's or a `cover:`
package's is a package row (`locatePackage`). A row with a file to edit (`itemPath`) then gets what a link to that file
gets, `editSource`; a package's file is its `partcad.yaml`, and since the daemon shows nothing for one, the package is
shown by its row's own command as well. Any other row is shown by its row's own command alone, with nothing to open.
A reference with parameters selects and shows the
object, not that instance of it. A name that is also the name of the object's file is the file's link (which shows
and selects as well); the two never share a span. `configReferences` reads through `outline` (`src/declarations.ts`),
the one reader of the file's block mappings, which `sectionsOf` is built on too: a key belongs to the nearest one
above it indented less, a scalar list item is an item of its key, and a `{...}` or `[...]` written whole on one line
is read as keys or items.

**A tree has no double-click event, so it is told by time** (`src/explorerClicks.ts`). VS Code runs a row's command
whenever the row is opened -- on the click, and again on the double-click that follows, skipping the second click
itself -- with the same arguments both times. So every row's `command` is `partcad.explorerClick` with the row, and
what the row does is its `open` (`PartcadItem.open`): the dispatcher runs `open`, unless the same row was clicked
within `DOUBLE_CLICK_MS`, and then goes to the declaration instead of showing the object a second time. Read a row's
action from `open`, never from `command`. The dispatcher is a contributed command, with the same `enablement` as
every other, because a tree checks the enablement of the command it runs and nothing else: the inspect command it
forwards to is run through `executeCommand`, which checks none.

The first click's inspection opens a root-package object's source beside the viewer once its render has been asked
for, which can land after the declaration the second click opened, and would cover it. `Inspection.keepEditor`
(`src/inspection.ts`: what is left of the Inspector, which is no view any more -- see [object-header.md](./object-header.md))
is how every way to a declaration says so -- the double-click and **Go to Declaration** (both `goToRowDeclaration`)
and an ASSY link (`LinkHost.keepEditor`): an inspection that began before it opens no source. "Began" is when the
inspection was asked for, not when it was got to: the dispatcher hands the claim count it saw with the
click (`InspectOptions.claims`), and an inspect command takes it before it awaits anything, so a second click that
lands while the first is still on its way does not count as earlier.

**Where a declaration is is read off the text** (`src/declarations.ts`), the editor's buffer, saved or not -- never
asked of the daemon, for the reason `pc lint --file` is not: it is the client's own file, and a place in what the
user wrote is not a value PartCAD computes. It is a line scanner for block-style YAML with every `{% %}` and `{# #}`
blanked out, not a parser: a section is a key at column 0, its entries the keys at the indentation of its first line,
an entry's fields the one-line keys at the indentation of the first line under it. A key a loop makes
(`bolt_{{ i }}`) is matched as a pattern, the most literal one winning; a name nothing declares lands on its section.
The section each kind is declared in is `SECTION_OF`, a copy of `partcad_utils.object_names.SECTIONS` and the CMF
sections of `OBJECT_KIND_SECTIONS`, which `tests/partcad_client/test_vscode_declarations.py` holds to both.

A package's own `partcad.yaml` is in no listing of its own: the Explorer finds it in the listing of the package that
has it as a child, or, for the workspace's package, from `?/partcad/packageLoaded` (`setRoot`). A package the tree
lists in place of the workspace's (`openPackage`) has neither until something lists it as a child.

**A link is offered exactly where "Edit" is**, and there is one table of that: `EDITABLE_SOURCES` in
`PartcadItem.ts`, which `expandItems` decides `itemPath` by and the links decide by too, with the extension each type
is stored in for the file an undeclared `path:` implies. `packageConfigNavigation.test.ts` holds those extensions to
`PART_TYPE_CHOICES` and the conversion targets, which are held to PartCAD's tables in turn. The type and the path are
read from the text, so a link follows an edit before it is saved; the Explorer's listing of the package
(`packageWithConfig`) answers what the text leaves open -- a type or a path written as an expression, the file of a
format a plugin implements (`sim-gazebo:world`), whose extension the client cannot know. A provider is asked again
when the document changes, not when a listing arrives, so a link that needs the listing appears on the next edit.
A link is offered only to a file that is there.

Its target is `command:partcad.editObjectSource?[file, object]` rather than the file, so that it shows the object as
**Edit** does (`editSource`, which both call) and selects its row (`object` is its kind, its name and the
`partcad.yaml`, which says whose). The editor's link opener runs command links with no regard to `enablement`, so
both link commands refuse themselves while another application has the package (`PartcadExplorer.editing`); what they
do is `followSourceLink` and `followReference` in `packageConfigNavigation.ts`, against a `LinkHost` that is the
Explorer, so that they are tested without one.

**An ASSY reference is read off the text and resolved here** (`src/assyReferences.ts`, `src/resourcePaths.ts`). A node
is a mapping a `- ` starts, or the file's own; its `part:`, `assembly:` or `scene:` and its `package:` are put together
as `AssyFactory.node_object_name` does, and resolved against the package the file belongs to by a TypeScript twin of
`resolve_resource_path`. `src/test/fixtures/resourcePaths.json` is a table of references and what they resolve to:
`assyReferences.test.ts` holds the twin to it and `tests/partcad_client/test_vscode_resource_paths.py` holds PartCAD to
it, so a change to the rule is a change to the table. What the twin does not do is `Project.relocate`: the client
does not know the names packages declare, so a vendored copy's reference to its own declared name resolves to that
name. A value or a `package:` written as an expression is not linked. Every other reference is, whether or not its
package is listed yet; which object it is, is worked out when the link is followed. The package the file belongs to
is the one whose listing declares it (`declaringPackage`), or the one whose `partcad.yaml` is nearest above it.

The object is shown with `keepEditor` (an `InspectOptions` the inspect commands take as a fourth argument), since the
declaration is where the editor goes: the counter `keepEditor()` bumps covers an inspection that began before, as a
double-click's did, and cannot cover one started and navigated away from in one go.

**Selecting a row may mean listing and expanding every package above it** (`PartcadExplorer.reveal`). `TreeView.reveal`
needs `getParent`, and finds a row by its `id` (`rowKey`), since the tree makes new rows every time it is asked. A
broken row's id has the kind it was declared as in it too: one name can be broken as two kinds, and VS Code refuses a
tree with two rows of one id. The
parent of a row is the row of the package it is listed under, from the listing that has that package. `getParent` and
`getChildren` answer only from listings the tree has, so `locate` lists every package on the way first, the way
PartCAD finds a package by name (`Context.get_project`): from the root one segment at a time, each a subfolder or a
dependency key -- what a row shows -- with a name under the root's taken from there and any other from `//`. So
`//pub/std` asked of a workspace called `//pub/examples` is reached through its `pub` dependency, under the name
PartCAD loaded it as, which is the name the row has. `ensureListed` asks `partcad.loadPackageContents` and relies on
the listing arriving, as a notification, before the request is answered, which `convertObject` relies on too. A
`partcad.yaml` no listing names is found by going down into whichever listed package's directory holds it
(`packageOfConfig`). `reveal` opens the view, as `TreeView.reveal` always does, but leaves the focus in the editor;
selecting a row runs nothing, so a link shows the object itself.

**Every sketch with a file has Edit**: a DXF and an SVG, which already had an `itemPath` and no menu entry, and a
CadQuery or build123d script, which had neither. A script sketch keeps `sketchScript` as its context value with an
`itemPath` too, so the menus that tell a drawing from a script still can.

**"View in Digital Thread" on an editor's title bar goes back from the file to its object**
(`partcad.viewInDigitalThread`, `src/viewInDigitalThread.ts`), as "Open Preview" does for Markdown. It is on the bar of a
`partcad.yaml` and of an ASSY file, and shows what the file is as a click on its row would: a `partcad.yaml` its
package, an ASSY file the scene or the assembly its package declares with it as its `path:`. Opening such a file has
usually shown that already; what it is for is the user going from editor to editor while the panel stays on whatever
was shown last. Which object a file is, is looked up in the Explorer's listings (`objectsReadFrom`, the package found
as an ASSY link finds it), not asked of the daemon: `inspect.file` shows what it finds without selecting the row or
remembering it as the object on screen, and finds nothing for a `partcad.yaml`. The package is listed again first
(`ensureListed(pkg, true)`): the tree keeps a listing until the package is reloaded, and the declaration the user is
looking for may have been added or edited and saved since, which `list.all` reads before it answers. The row's own
command runs with `keepEditor` (`showRow`), because the file is open already and the inspection would open it again in
the first column.
A file several declarations read from -- one ASSY file declared twice, with other parameters -- asks which
(`chooseObject`), scenes first as `inspect.file` looks; the workspace's own package has no row and is shown in the
panel alone (`PartcadViewer.showPackage`), as `partcad.openPackageFolder` shows a package the Explorer does not list.

**It is "View", not "Open".** It is the editor's spelling of `pc ide view`, which shows an object in this same panel
from a terminal; "Edit in..." is the Explorer's submenu that hands an object's file to another application, FreeCAD and
the rest (`pc adhoc ide open`, [open-in-application.md](./open-in-application.md)). One verb for each keeps the two apart.

Its `editor/title` entry is `navigation@-1000`. The `navigation` group is what puts it on the bar as an icon rather
than under "..."; VS Code sorts that group by order (`order || 0`) and then by title, and the editor's own actions
there are at 0 or above -- Markdown's preview `@1`, Git's "Open Changes" `@2`, "Split Editor" at 100000, and none of
the built-in extensions below 0 -- so a negative order is what makes it the leftmost: in the PartCAD IDE, and in VS
Code wherever no other extension asks for a lower one. The icon is
`resources/logo.svg`, which the bar draws in its own colours, as it draws any icon given as a file. The entry and the
Command Palette's share one `when`: `partcad.packageLoaded`, since nothing can be looked up before, and a `file:`
resource called `partcad.yaml` or ending in `.assy`, whatever language the editor shows it as.

## Changing an object's type: the Details drawer's Type list and "Convert to"

A part's, a sketch's or an assembly's **Type** row in the Digital Thread's Details drawer
([object-header.md](./object-header.md)) is a `<select>` of its own type and every type
`convert.object` converts that kind of object into, and the Explorer's per-item **"Convert to"** menu lists the
same types. Both end in one sequence. The targets are the CLI's lists (`pc convert part|sketch|assembly -t`),
copied into `PART_CONVERT_TARGETS`, `SKETCH_CONVERT_TARGETS` and `ASSEMBLY_CONVERT_TARGETS` in
`src/conversions.ts` with the extension each one is written in. `tests/partcad_client/test_vscode_conversions.py`
reads that file and fails when a copy disagrees with the CLI, with `object_types.PART_TYPE_EXTENSION`,
`SKETCH_TYPE_EXTENSION` or `ASSY_EXTENSION`, or when its `MESH_TYPES` are not `PART_TYPE_IS_MESH`'s. A new
conversion target is a line there, and an entry in `package.json` (below), and nothing else here.

Two conversions the daemon makes are **not offered, by choice**, and `pc convert` still makes both. An ASSY
assembly is converted into nothing: it is PartCAD's own way of stating an assembly, and every other form holds
less of it -- so of an assembly's conversions only URDF into ASSY is offered (`ASSEMBLY_SOURCE_TYPES`), and
`convertObject` refuses any other whoever asks. And an object whose parameters make it what it is -- a script, a
type a package implements, a `basic` sketch -- is not offered while it declares any (`PARAMETRIC_TYPES`), since
the conversion would make one fixed shape of their default values. An alias or an enrich declares no parameters
of its own (it is one instance of what it points at), so it is offered, and warned that it stops following it.

Picking another type asks before anything is done, in a modal dialog whose detail is the **potential issues of that
pair of types**: `PART_CONVERSION_ISSUES`, `SKETCH_CONVERSION_ISSUES` and `ASSEMBLY_CONVERSION_ISSUES`, hardcoded
tables in the same file. A row names the source types and the destination types it is about -- a list, `'any'`,
`{ except: [...] }`, or a predicate (`isPackageDefined`) -- with an optional `when` (the file-left-behind one only
applies to an object that has one), and every row a pair matches is shown, worst first. They are written per *kind*
of type (`SCRIPT_TYPES`, `MESH_TYPES`, `REFERENCE_TYPES`, ...) rather than per pair, because a matrix of forty
source types by eight targets is one nobody keeps up to date. Keep every row something a conversion was seen to do
or a property of the format: each was run with `pc convert` on a scratch package when the table was written. The
ones that used to be there and are not any more are worth knowing about, because each went with a fix rather than
a rewording: an OBJ part is read as a solid (as an STL is), a three.js part loads, the declaration keeps its
comments (`partcad.yaml_edit`), and no `manufacturable:` the declaration did not state is written into it
(`Project._as_declared`), so an object the package does not call manufacturable stays that way.
`conversions.test.ts` checks that every row is reachable and that every placeholder is filled in for every pair.

Which objects get the list is `whyNotConvertible`, and the reason is written under the type for the ones that do not
(`typeChangeOf` in `src/viewer/header.ts`, asked of the declaration the daemon's `describe.object` answers, so that
an object shown by name is offered what a row's would be):
a part with no file (`basic`, `extrude`, ...) is refused by the conversion ("Source file ... does not exist"),
while a sketch without one is drawn by PartCAD and converted from that drawing; an object whose file is outside
the workspace belongs to a package the workspace imports, which the daemon would rewrite in place (it refuses only
a revision); and one with no file at all -- an alias, an enrich, a `basic` sketch -- is offered only in `//`, the
one package known to be the workspace's without a file to go by.

The menu is one submenu, `partcad.submenu.convert`, with an entry per type something can become
(`OFFERED_TARGETS`, one `partcad.convertTo.<type>` command each, hidden from the Command Palette, where there is no
row to convert). A menu is declared once for every row, so what a row can become travels on the row:
`PartcadItem` appends `;convertTo:<type>` for each of them to its context value (`convertToTokens`), the submenu
is attached where `viewItem =~ /;convertTo:/`, and each entry shows where its own type is named. Every other clause
compares the value **before** those tokens -- `viewItem =~ /^part(;|$)/`, never `viewItem == part`, which would
stop matching a part the moment it could become something. `src/test/suite/convertMenu.test.ts` holds every clause
in `package.json` to that, and the entries to the commands and the labels.

The sequence is `src/convertObject.ts`: refused while something is edited in another application
(`PartcadExplorer.editing`), asked, then `partcad.convertObject` under a progress notification, then
`partcad.loadPackageContents` for the package -- **whether or not the conversion worked**, since one that fails
part-way may already have rewritten the declaration -- and the object handed back as the Explorer now lists it
(`PartcadExplorer.findObject`, built by `expandItems` like the row). `Inspection.changeType` inspects that, so the
Digital Thread renders the converted file and its header is asked again, with the new type; when
nothing was converted the panel is told `typeUnchanged`, naming the object, and its webview puts the list back only if that
object is still the one shown. The drawer reaches it through `partcad.changeShownType` and the menu through
`partcad.convertTo.<type>`, and either shows the object again only when the converted object is the one on screen
(`PartcadViewer.shows`, which is the panel's to say: it also shows what nothing was inspected for) -- the user may
have moved on while it was converted. `convert.object` reloads the package it wrote itself, as `filter.object` and `copy.object` do, so the
reload does not depend on a stat noticing a write inside one tick.

## Finding who sells an object: "Find in..."

On the parts and the assemblies that declare a `vendor` **and** an `sku` (`orderedBy` in `src/findIn.ts`), which
`PartcadItem` marks with `;findIn` after the value the other menus compare, as it marks what an object can be converted
into. Off the declaration alone: an object bought through an alias, or an alias of one that is sold, says so only once
the packages naming it are loaded, and drawing a row loads nothing.

**Nothing is asked until the entry is picked, and then about that object alone.** That is why it is a list the editor
puts up (a quick pick) and not a submenu: VS Code reads a menu's entries from `package.json` once for every row, so a
submenu could not name one object's suppliers, and working them out for every row of a tree would load the package of
every store. The list is `supply.find.list` -- `pc supply find --list` -- which names who would be asked and
runs no provider; closing it before it arrives cancels the request.

**Picking a supplier opens its inventory on the object, and it is `pc` that opens it**: `partcad.supplyOpen` runs
`pc supply open --json`, for the reason `pc ide open` is run. Which browser that is, on which profile, and what a
supplier may have opened are decided in `partcad_client.browser`, and nothing of it is repeated here. `pc` rather than a
request over this connection for a second reason: what `pc login` saves is read by a `pc` that starts after it, while
the context behind this connection was made before. What it prints is read by `readInventoryAnswer`
(`common/supplyOpen.ts`), which is pure. A supplier that wants a login gets a **Log In** button, which runs `pc login` as
a task in a terminal (`common/loginTask.ts`), because it talks to the user the whole time, and then opens the inventory
once more and no more than that. A page `pc` could not open here is offered as a link, `http(s)` only. A supplier with no
`open`, and a `pc` from before the command, fall back to `supply.find` with that `provider`, and what it answers is a
message. That is sent `ignore_missing`, so that "it does not have it" is an answer
rather than an error the daemon logs, and neither is sent the Build vs Buy choices: the menu asks who sells the object,
which is the same whatever the user decided to build. The list is a method of its own so that a service from before it
refuses, which is said with what to do about it: a parameter of `supply.find` it would have ignored, and asked every
supplier.

`findIn` takes what of the editor it uses as an argument, as `convertObject` does; `src/test/suite/findIn.test.ts` runs
it that way, and holds the menu entry to the rows it is for.
