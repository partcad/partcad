############
Output files
############

.. _output-files:

============
Output files
============

PartCAD writes an object out two ways, and the two are verbs: ``pc design
export`` writes it as **data for the next tool** -- the 3D and CAD files another
tool reads back in and goes on working with -- and ``pc design render`` writes a
**view of it for a person**: 2D projections, pictures, documents, and videos of
an object turning (see `Videos`_). Both are configured by a section of
``partcad.yaml`` named after the verb -- ``export:`` and ``render:`` -- with one
subsection per output file type:

.. code-block:: yaml

  export:
    <file type>:
      path: <(optional) the script that writes the file>
      package: <(optional) the package that script belongs to>
      # The environment the script runs in. Read from the package that ships
      # the script and from nowhere else, so these two say something only in
      # the package that also declares "path".
      pythonRequirements: # (optional) what that script's sandbox needs
        - <requirement>
      pythonVersion: <(optional) the sandbox interpreter to run it on>
      extension: <(optional) the extension used when the file name is derived>
      prefix: <(optional) where the file goes, relative to the package>
      exclude: <(optional) kinds of object not to write this type for>
      reproducible: <(optional) true to require the same bytes every time>
      visuals: <(optional, render: only) true if the script draws pictures; see below>
      compound: <(optional) true to be handed an assembly as one part>
      nickname: <(optional) a few words it is picked by in a list; see below>
      reads: <(optional) the options of one run the script reads; see below>
      <parameter name>: <value> # anything else is an export parameter

  render:
    <file type>:
      ... # the same fields, for the 2D projections

The two sections behave identically. Which one a file type belongs to is
decided by whichever built-in package implements it (see `Built-in
implementations`_) -- ``step`` is an ``export:`` type wherever it is written
down, ``png`` is a ``render:`` one. For a file type no built-in package
implements, the section it is declared in is what decides: declare a type of
your own under ``export:`` and it is an export type, under ``render:`` and it is
a render type.

``svg`` and ``dxf`` are **both**: two file types under one name each. Exported
(``pc design export -t svg``), a drawing is *data* another tool reads back --
every layer the projection has, the edges a picture hides on a ``Hidden`` layer
of their own, a sketch's own layers as it was read from its DXF, and what the
object is: its name, kind, package, the parameters it was built with, its units
and scale, in an SVG's ``<metadata>`` and in a DXF's header. Rendered (``pc design
render -t svg``), it is a *picture*: one layer of what is seen, each line still in
its colour, weight and dashes, no metadata, and the credit line. The command
says which. Of those that say neither, ``pc render`` and the IDE's 2D tab get the
picture, as they always did, and ``pc export`` and the IDE Explorer's "Export"
get the data: ``pc export -t dxf`` of a part carries its hidden edges on their
own layer, where it once had the visible ones alone, and nothing ``pc export``
writes carries the credit line. A sketch exported as a DXF and read back as a
sketch has the layers it had. Under a verb neither falls back to the other: for
``pc design render`` a package's ``render: svg:`` tunes the picture and nothing
else, and for ``pc design export`` its ``export: svg:`` the data. A command that
says neither reads both, as it always did, ``render:`` last: a package that
wrote ``export: svg: {line_weight: 7.0}`` before ``svg`` was both still has
``pc render`` draw its lines that heavy. ``pc export`` reads where to put the
file from both in the same way, and everything else from ``export:`` alone, as
``pc design export`` does.

For every other type, whichever section owns it, the other one is read first and
acts as a fallback, so the owning section always wins where both set the same
field.

For an ``export:`` type the fallback is history: a package that configured its
STEP or STL output under ``render:`` before ``export:`` existed keeps working.

For a ``render:`` type the fallback is what an export implementation *is*. An
export file is one a CAD tool can open as a part or a sketch, which is a
stricter thing to be than an output file in general -- so it also serves
wherever any output file would do, and a render request for a file type only
``export:`` implements uses that implementation.

Note that neither fallback has anything to do with which command was typed:
it is about where a file type's *configuration* is read from. Which command
writes it is the section that owns it, and each command holds to its own.
``pc design export`` writes the ``export:`` types and ``pc design render`` the
``render:`` ones; asked for the other's, each answers with the command that
writes it -- ``pc design export -t png`` says ``'png' is a render type, not an
export one: pc design render -t png`` -- and with no ``-t``, each writes the
types the object declares for its own verb, and ``pc design render`` the
documents (a README, an instruction book) besides. A package that still lists
``stl`` under ``render:`` is listing the STL *export*, re-tuned, and ``pc design
export`` writes it.

``pc export`` and ``pc render``, the names the two had before, still run and
are held to no verb: each writes whatever file type it is asked for, from either
section -- with no ``-t``, everything an object declares in both, and the
documents. Besides which options they offer and what the log line calls the
run, they differ in what they write: ``pc export`` writes every type as the
object's data -- an ``svg`` or a ``dxf`` as ``pc design export`` writes it --
and nothing with the credit line, and ``pc render`` writes the render, and its
line. Where each file goes, and which objects each writes, are as they always
were. See :doc:`/cli`.

What the two sections say, then, is what a file type *is*, and that is worth
getting right when publishing a package. Declare a type under ``export:`` and
you are promising geometry another tool can go on working with; declare it
under ``render:`` and you are promising something a person looks at. A drawing,
a picture or a report is the latter -- so declare it under ``render:``, where
``pc design render`` writes it, rather than under ``export:``, where it would
promise a part it cannot deliver.

``nickname`` is a few words a person knows a file type by where it is offered
beside others -- ``PNG``, ``Drawing, PDF``, ``CalculiX deck`` -- shown with the
package it comes from, ``<nickname> (<package>)``; a file type without one goes
by its name. Nothing lists the file types that way yet. The same key names a
solver and an engine of ``analysis:``. It is never handed to the
script, and declaring or changing it writes nothing again: it is in no cache key.

``reads`` says which options of one run the script reads, so that a run asking
it for one it does not read says so rather than handing it over to be ignored:
``pc design render -t dxf --style shaded`` draws the DXF it always drew, and
warns that ``'dxf' reads no '--style'``. It describes a script, so it is read
from the declaration that names the script's ``path`` for that object: a
package, or an object, that writes a file type with a script of its own says
what that script reads, and one that says nothing is warned about nothing. Each
entry is a group of options, as the command line offers them, or one option of
a group:

- ``camera``: ``viewport_origin``, ``viewport_up``, ``turn`` (``--view``,
  ``--viewport-origin``, ``--viewport-up``, ``--turn``);
- ``look``: ``style``, ``background``, ``visuals`` (``--style``,
  ``--background``, ``--no-visuals``);
- ``canvas``: ``size``, ``quality``, ``reproducible``, ``credit`` (``--size``,
  ``--quality``, ``--reproducible``, ``--no-credit``);
- ``overlays``: the ports, interfaces and callouts drawn on top (``--with-ports``
  and the rest);
- ``video``: ``fps``, ``duration``, ``speed``, ``append``, ``preset``.

A video says ``reads: [camera, look, size, quality, credit, video]`` -- it has a
size and a quality, and nothing ``reproducible`` would change -- and every export
says ``reads: []``.

``credit`` is whether a render's picture says who drew it: "Rendered by PartCAD",
small, on every picture, drawing and frame of a video a render writes. A drawing
-- an SVG or a DXF, which have no margin -- gets a strip of its own under it: the
canvas (the viewBox and height, or the extents) is taller by the strip, and not
one element of the drawing moves or scales. A raster keeps the size it was asked
for: the line is drawn in its bottom left corner, in the margin the picture has,
smaller in a small picture and never cut off, and left out of one too small to
read it in, which the run says at INFO. It is grey, or black or white where the
background the picture was drawn on is too close to grey to read it against,
where anything but that background is under it, and where it is drawn below its
legible size - and every letter is outlined a pixel wide in that background's
colour, which is no change where the background is under it and is what the
letters are read against where an object, or anything else, is. A video decides
all of this once, for every frame. In an SVG or a DXF it
is line segments, the same on every machine; on a raster it is drawn into the
pixels, and into each frame of a video before the frame is encoded, so a picture
with it and one without differ only in the pixels of the line. It is ``true`` for
a render type unless the type says ``credit: false``
or the command ``--no-credit``, and every export, every 3D file, everything
``pc export`` writes (a PNG included, whatever a package's ``render:`` says),
the pictures an instruction book is illustrated with and the IDE's thumbnails
carry none.
Anything that *measures* a picture asks for ``--no-credit``. A package's own
render type is handed ``credit`` like ``reproducible``, and ``wrapper_common``
gives its script the function that draws the line (see
:doc:`plugins/output`); PartCAD does not stamp a file somebody else drew. Which links are kept, whether an assembly is written as one part,
and a ``--section`` cut are PartCAD's to do to the shape before any script is
handed it, so every file type takes them and none lists them. Like ``visuals``,
``reads`` is the word of the package whose script it is, read from its own
declaration; a file type that says nothing is warned about nothing, which is
every file type declared before there was a ``reads``.

The short form ``<file type>: <path>`` is the same as ``prefix: <path>``.

Where the file goes
-------------------

``prefix`` is the directory the file goes in, relative to the output directory
(``-O``) or, failing that, to the package. A ``prefix`` that carries an
extension names the file itself, which is the one way to give an object's output
a name of its own. Otherwise the file is named after the object, with the
extension the file type declares.

A ``prefix`` has to be a name every operating system can use: one carrying any
of ``< > : " | ? *`` or a control character -- none of which Windows allows in a
file name -- is an error, and the package fails to load. So is such a name in an
object's ``path:`` or in ``readme: path:``. The drive an absolute Windows path
starts with (``C:\``) is no part of a name, and is allowed.

An object whose name carries a ``/`` is written into a sub-directory of that
name, and the directories are created on the way. A package may declare an
object that way itself, and the objects another file materializes are named that
way whether it did or not -- a STEP assembly's components are the parts
``<assembly>/<component>``, a URDF's links ``<assembly>/<link>``:

.. code-block:: shell

  pc design export -t step -O ./ //pub/examples/partcad/produce_assembly_urdf:robot/wrist
  # ./robot/wrist.step

The separator in a *name* is always ``/``, whichever operating system reads it,
so the same command produces the same tree on Linux, macOS and Windows.

Every directory an output file needs is created on the way to writing it: the
sub-directories a name with a ``/`` in it asks for, and the directory around
them that ``-O``, ``prefix`` or ``output_dir`` named and nobody has made. There
is nothing to ask for -- the ``-p``/``--create-dirs`` flag that used to draw a
line between those two halves of one path is gone, and both halves are made.

Export parameters
-----------------

Every field that is not one of those listed above is a parameter of that file
type, handed to whatever implements it. Which parameters exist is therefore up
to the implementation, not to PartCAD. For example, the built-in STEP
implementation accepts ``comment``, which it places into the STEP file's
``FILE_DESCRIPTION`` header entity:

.. code-block:: yaml

  export:
    step:
      comment: Produced by ACME Corp. Not for manufacturing.

Every STEP file the package produces -- for any part or assembly in it -- then
carries that text.

Parameters may be declared per package, as above, or per object, in which case
the object's value wins:

.. code-block:: yaml

  parts:
    bracket:
      type: cadquery
      export:
        step:
          comment: Revision C.

A parameter can also be given for one command instead of written down. The two
that aim a 2D projection -- ``viewport_origin``, which is the direction the shape
is looked at from, and ``viewport_up``, which way is up in the picture -- are
``pc design render --viewport-origin``/``--viewport-up``, with ``--view`` naming the
common directions (see :doc:`/cli`). ``turn`` -- ``[x, y, z]`` degrees, or one
number about Z, that the object is turned by in front of that camera, through
its middle and about its own axes, the way the 3D view's *Animate* turns it -- is
``--turn``, and goes with any view: ``--view front --turn 0,0,45`` is the front
of the object turned an eighth of a turn. Every ``//builtin/render`` file type
takes it. Passed that way they layer on top of everything below, package and
object alike, for that run only.

The export of a projection -- ``pc design export -t svg`` or ``-t dxf``, and
``pc export`` -- is drawn from the viewpoint an object declares under
``render:`` when no ``export:`` entry of the package or the object says one:
an object whose ``render: svg:`` says ``viewport_origin: [0, 0, 100]`` exports
its top view. Only the viewpoint crosses; the export's line weights, precision
and everything else are its own.

Two names are not entirely the package's own, and the request has two keys of
PartCAD's own beside them.

Every implementation is handed the object it writes twice over, and asks for
neither. ``wrapped`` is the whole of it as live geometry, which is what a file of
geometry is written from. ``shape_tree`` is the tree that geometry was decoded
from, one node per object placed in it, nested as deeply as the assembly goes:
each node's ``name`` and ``label``, its ``location`` as data rather than baked
into the geometry, what it says about itself under ``properties`` (its
``color``, its ``material``, its ``physics``), the ``joint`` it moves on where
it has one, and on every part its own geometry, decoded, in its own frame, under
``shape``. Both come out of one decoding of each shape, so the second costs
nothing an implementation that ignores it would notice. A parameter of a
package's own cannot be called ``wrapped`` or ``shape_tree``.

``properties`` is a parameter -- with a caveat. A
file type that declares ``properties: true`` is handed, in place of the flag, an
index of what the shapes being written declare about themselves: their
``physics``, ``material`` and ``color``, keyed by the full ``<package>:<name>``
of each shape, so an implementation given a whole assembly tree can look up the
properties belonging to each node of it. A part and an assembly (or a scene) may
share a name, and so a full name: that one is then the part's, and the
assembly's own entry is also under its kind and full name,
``assembly:<package>:<name>`` (or ``scene:...``). ``kinematics.properties_of()``
in PartCAD's ``wrappers/`` directory is the lookup that knows this, and what
``kinematics.bodies()`` weighs every body by. Each shape's ``physics`` is complete:
what it states, what its material lends, and the ``mass``, ``centerOfMass`` and
``inertia`` its solid comes to at its ``density`` (see :ref:`properties`), so an
implementation writes those and works none of them out. A body made of several
shapes is the one thing left to it, and ``mass_properties.of_body()`` in
PartCAD's ``wrappers/`` directory -- on the path of every implementation -- adds
them up. Only shapes that declare something, or have a mass worked out for
them, appear.

With ``properties: true``, an implementation writing a :ref:`scene <scenes>`
that states a ``gravity:``, a ``medium:``, a ``surface:`` or a ``ground:`` is also
handed that scene's world, as ``world``: the ``gravity`` in
m/s²; the ``medium`` as its ``material``'s full name with its ``density`` (kg/m³)
and ``viscosity`` (Pa·s), resolved by PartCAD from the package that catalogues
it, its ``velocity`` (m/s) where it moves and the ``profile`` of that where it states one; the ``surface`` as its ``height``
(mm) and the fluid ``above`` it, said as the medium is; and the ``ground`` as its
``height`` (mm), its ``material`` and that material's ``friction``. A scene that
states none of it sends no ``world`` at all, so an implementation
that has never heard of it writes exactly what it always did. What a body
displaces of that medium is the ``volume`` and ``centerOfVolume`` each shape
with a solid in it is handed beside its mass (see :ref:`properties`).

With ``properties: true`` and ``faceFriction: true``, a part whose faces grip
differently by their material and finish (see :ref:`cmf-friction`) is also
handed ``faceFriction``: one ``[along, across, direction]`` per face, in
``TopExp::MapShapes`` order, for an implementation that writes a collision
element per friction. With ``faceFrictionDirection: true`` beside it, each face
comes with both figures and the angle of its lay; without it, with its lower
figure both ways and no direction. Both are PartCAD's to read and are not
passed through; a simulation sets them by what its plugin says its engine can
do (see :ref:`sim-engines`).

A part that states no mass and no density, and is made of nothing that states
a density, is weighed at the file type's ``density`` parameter, in kg/m³, or at
2700 kg/m³ (aluminium) where the file type declares none. A part that states
its mass keeps it, and the fallback decides nothing about it. That makes ``density``, after ``properties``
itself, the one other parameter PartCAD reads on an implementation's behalf
when ``properties: true`` is declared; it is still passed through as well.

.. code-block:: yaml

  export:
    urdf:
      properties: true

It is opt-in because building the index instantiates the whole assembly tree,
which defeats the shape cache for that subtree: an assembly whose geometry could
have been served from the cache has to be built anyway, so that its children
exist to be walked. An implementation with no use for the properties should not
pay for that. ``urdf`` is the one built-in file type that asks.

The caveat is that ``properties`` is *not* a reserved field name, and PartCAD
intercepts it by value rather than by declaration: a package
that declares an ordinary export parameter of its own named ``properties`` and
gives it the value ``true`` will find that value replaced by the index before
its implementation sees it. Any other value is passed through untouched, but the
name is best avoided for anything else.

.. _reproducible:

``reproducible`` is the third, and it is a field of the protocol rather than any
one format's parameter. It is a boolean, it defaults to ``false``, and it says
whether this file has to come out **byte-for-byte the same every time it is
written**, from the same object:

.. code-block:: yaml

  render:
    svg:
      reproducible: true

Unlike every other parameter, it is handed to the implementation whether or not
anybody declared it -- so an implementation reads ``request["reproducible"]``
without first checking that the key is there, and means by it what every other
implementation means. That is the whole point of it being here rather than in
each format's own list of options: a package that publishes a ``render:``
implementation of its own writes ``reproducible`` and it already means this.

What it does depends on the file type, and on four of them it does something
today:

``svg``, ``png``, ``jpeg``
  The render's projection goes through OpenCASCADE's **exact** hidden-line
  algorithm rather than the polygonal one (an ``svg`` *export* is drawn the
  exact way whatever ``reproducible`` says; see :ref:`projection <output-projection>`). The exact algorithm works from the surfaces;
  the polygonal one works from a triangulation, which is floating point all the
  way down, so the same shape meshed to the same deflection comes out with a
  slightly different silhouette on a different architecture.

  Every number written into the drawing is also rounded to the ``precision`` the
  file type claims (ten decimal places by default), and a negative zero is
  written as zero. Below that precision what is in the file is the last bit of
  an arithmetic rather than a measurement -- a stroke width that differs in its
  sixteenth digit, an arc rotated by half a femtodegree -- and it is a diff
  every time the drawing is produced somewhere new.

  For ``png`` and ``jpeg`` that settles the picture and not the encoding -- the
  bytes below the projection are svglib's, reportlab's and Pillow's.

``dxf``
  The same rounding, plus fixed header metadata: a DXF is otherwise stamped on
  every save with the time it was written and a fresh pair of GUIDs, and ezdxf
  derives the order of its ``CLASSES`` section from a ``set``, so it emits
  differently per process. Its projection is the exact one either way, unless
  its ``projection`` says otherwise (see below).

It is off by default because it is not free. The exact projection is the slower
of the two by a wide margin on anything large, and it is the one that can take
the sandbox down: every released OpenCASCADE reads past the end of an allocation
in the rejection table that algorithm sorts its edge crossings in
(`Open-Cascade-SAS/OCCT#1546
<https://github.com/Open-Cascade-SAS/OCCT/issues/1546>`_), which is a coin flip
on an assembly with enough edges. A picture produced to be looked at should be
the fastest correct one; a drawing that is *kept*, so that a diff answers
whether it changed, is the case that says so. Every image under ``examples/`` in
the PartCAD repository sets it.

The rest of the built-in file types accept it and write the same bytes either
way. They declare it all the same, so that an implementation which starts
reading it does not also have to start receiving it.

What it is not is a promise that two machines produce one file. It removes
everything PartCAD chooses -- which algorithm, how a number is written, the
clock, the GUIDs, the iteration order of a ``set`` -- and what is left is the
CAD kernel's own arithmetic. Two platforms that disagree about a transcendental
function in the last bit can still find one intersection more than each other
along a curved silhouette, and no amount of rounding makes those two drawings
the same file. So two renders on one machine are the same file, and two
machines agree on everything but the hardest subjects. That is why PartCAD's own
``Examples (PartCAD)`` job compares the checked-in drawings on one cell of its
matrix rather than on all of them.

.. _output-projection:

``projection`` names the hidden-line algorithm a 2D projection goes through, for
the four file types ``//builtin/render`` draws in lines and for a package's own
that names ``render_svg.py`` or ``render_dxf.py``:

``exact``
  OpenCASCADE's exact algorithm, which works from the surfaces: a hole is drawn
  as a circle, a fillet as an arc, a curved edge as the curve it is -- and a
  DXF writes them as ``CIRCLE``, ``ARC``, ``ELLIPSE`` and ``SPLINE`` entities.

``polygonal``
  The polygonal algorithm, which draws the edges of a triangulation of the
  surfaces: every curve is a chain of short straight lines. It is much faster on
  a large assembly, and it does not crash.

Unset, ``reproducible`` decides: exact when it is true, polygonal when it is
not. That is what the ``svg``, ``png`` and ``jpeg`` renders do. The ``dxf``
render, and both exports -- ``pc design export -t svg`` and ``-t dxf`` -- are
drawn the ``exact`` way whatever ``reproducible`` says, because what they are
for is to be read back: a DXF is what a laser cuts and another CAD tool edits,
an export is the object's data, and a circle there has to be a circle. On them
``reproducible`` keeps its one meaning and its default, ``false``: the numbers
are rounded, and a DXF's clock and GUIDs fixed, only when it is asked for.

That default belongs to PartCAD's own drawings, not to the ``dxf`` or ``svg``
file type: a package that writes one with an implementation of its own, or
names another package's, is handed no ``projection`` it did not declare, since another
implementation may mean something else by the word (a technical drawing reads
it as first- or third-angle projection).

.. code-block:: yaml

  render:
    dxf:
      projection: polygonal     # a large assembly, drawn in seconds and never crashing
    svg:
      projection: exact         # circles as circles, without fixing the bytes

The exact algorithm is the one that can take the sandbox down (the bug is the
one ``reproducible`` describes above). When the sandbox drawing a file the exact
way dies of a crash in native code, PartCAD does not report the file as failed:
it draws it again the polygonal way and warns, saying what crashed, why, and
what the file lost::

  WARNING: :bracket: The DXF was drawn with the polygonal hidden-line projection
  instead of the exact one it asked for, because the sandbox drawing it the exact
  way crashed (killed by signal 11 (SIGSEGV)). The cause: every released
  OpenCASCADE reads past the end of an array in its exact hidden-line algorithm
  (Open-Cascade-SAS/OCCT#1546), which takes the process down at random on a model
  with many edges. The effect on this file: its curves are chains of short
  straight lines drawn from a triangulation of the surfaces, rather than the
  circles, arcs and splines the exact projection writes. The crash is
  intermittent, so rendering it again may succeed the exact way;
  'projection: polygonal' on the file type draws it the polygonal way without
  trying.

A file drawn that way is not remembered in the cache, so the next render tries
the exact way again. It is a file whose ``projection`` says ``exact`` that is
drawn again: one drawn the exact way only because it is ``reproducible: true``
fails as it always has, because a drawing kept to be compared is not the same
drawing drawn another way. A ``dxf`` that says both falls back, and the warning
adds that it is not reproducible either.

.. _output-visuals:

``visuals`` says what an implementation writes is a **picture** of an object --
what it looks like -- rather than its geometry. With it, every part in what the
implementation is handed that declares a :ref:`visual <part-visual>` is drawn as
that visual:

.. code-block:: yaml

  render:
    poster:
      path: poster.py
      visuals: true

``//builtin/render`` says it of its ``svg``, ``png`` and ``jpeg`` -- the pictures the
IDE's 2D tab shows -- and of every video; not of ``dxf``, which is the projection
a laser cuts from and another CAD tool opens. It is the implementing package's
word about its own script, read from its declaration of the file type and from no
other layer: a package that only tunes ``svg`` keeps PartCAD's answer, and one
that declares a ``path`` of its own -- a drawing package's dimensioned ``svg`` --
answers for itself, and draws the parts as they are unless it says so. It counts
only in ``render:``: an export is what another tool computes with, and a visual
is not what the part is. It is not handed to the script.

The IDE's Draft tab goes further, and asks for its drawing with no visuals
whatever the file type says: a dimensioned drawing is of the object as it is.

.. _output-compound:

``compound`` says that an implementation is written for **one shape**: an
assembly or a scene is handed to it as its compound -- one part, every item in
it, in the colours and materials each states (see :ref:`part-compound`) --
rather than as the tree of what it places with the compound of it beside it. It
is PartCAD's own, like ``filter:``: the implementation is handed another object
and never sees the field. ``pc design export --compound`` asks the same of every file
type for one run.

.. code-block:: yaml

  export:
    print-job:
      path: slicer.py
      compound: true    # one body to slice, whatever it is made of

None of the built-in file types declares it, because each of them already reads
the whole of what it is handed: the ones written from geometry (``brep``,
``stl``, ``obj``, ...) from ``request["wrapped"]``, which is the compound of an
assembly already, and the ones written from structure (``step``, ``gltf``,
``urdf``) from ``request["shape_tree"]``, which is what they are for.

Custom implementations
----------------------

Declaring ``path`` for a file type replaces the implementation itself with a
script the package supplies. This is the same mechanism as a ``partType``
wrapper: the script runs inside a PartCAD sandbox, so it may import OCP,
build123d or CadQuery, and it is executed with two globals available --

- ``request`` -- the shape in ``request["wrapped"]``, every export parameter the
  configuration resolved to, ``shape_name``, ``shape_kind`` and ``shape_type``
  describing the object being written, and ``cache_dir``: a directory belonging
  to the implementing package, in which a script may keep what it downloads on
  first use (a converter pip cannot install, for one). It is not part of what
  the output is keyed on
- ``path`` -- the absolute path of the file to write

-- and reports what happened either by setting a global ``output``:

.. code-block:: python

  output = {"success": True, "files": []}
  # or
  output = {"success": False, "exception": "..."}

or by defining a function that returns the same thing, which is what lets one
implementation reuse another:

.. code-block:: python

  def process(path, request):
      ...
      return {"success": True, "exception": None, "files": []}

``files`` is what the implementation wrote besides ``path``, as paths relative
to the directory ``path`` is in -- the meshes a URDF file names, the ``.bin``
beside a ``.gltf`` -- and an empty list when it wrote nothing else. It is
optional, and what it buys is the cache: a file whose implementation says what
it wrote is kept, with everything it lists, and the same file asked for again
is put back rather than written again. An implementation that does not say is
run every time, because a file put back without the meshes beside it would be
worse than writing it again. Only files inside that directory can be listed.

Name them after ``path``: asked for ``robot.urdf``, write ``robot_meshes/...``
rather than ``meshes/...``. The part of each name that follows what it shares
with ``path`` is what is kept, so the same file asked for under another name
comes back with its companions named after that one. Names that share only the
directory come back only under the same name.

.. code-block:: yaml

  export:
    stl:
      path: my_stl_exporter.py
      pythonRequirements:
        - cadquery-ocp-novtk==7.9.3.1.1
      comment: Produced by ACME Corp.

``path`` is resolved relative to the package that declared it. A file type that
no built-in package implements may be declared this way too, and is then
nameable like any other: with ``pc design export -t`` when it is declared under
``export:``, and with ``pc design render -t`` under ``render:``.

What an implementation produces is cached -- an exported file or a picture
whose implementation says what it wrote, an analysis, a route, a simulation --
under a key that includes the version its script reports: a module-level
``CACHE_VERSION = <int>``, read without running the script. Raise it whenever a
change to the script changes what it produces, and
every result it produced before is produced again. Every implementation and
wrapper PartCAD ships states one. (Those results are keyed on the Python sources
of the package the implementation comes from as well -- see :ref:`caching` -- so
for them an edit already runs everything again on its own.)

The file types of one object that are asked for together -- ``pc design render`` of a
package that declares several -- are written by one sandbox process for each
environment they run in (the sandbox's own, or the layer over it that a file
type's ``pythonRequirements`` call for), so the CAD stack is imported once for
all of them, and only the ones the cache does not hold are written at all. Each implementation is run in it as it would be on its
own: in its package's directory, with ``sys.argv`` and ``sys.path`` as it would
have found them, and cached, logged and reported as a file of its own. A
package's implementations share that process with one another and never with
another package's, so an implementation that sets something process-wide for
itself -- an OpenCASCADE ``Interface_Static`` parameter, say -- should set it
every time it runs rather than count on a fresh process. One that changes
nothing about the shape it is handed except by meshing it may say so with a
module-level literal, read without running the script like ``CACHE_VERSION``:

.. code-block:: python

  TESSELLATION = ("relative", "tolerance", "angularTolerance")

-- how it meshes, and which of its parameters it meshes with. File types of one
object that declare the same, with the same values, are handed one decoding of
it, and each after the first finds that one's mesh on the shape; a script that
declares nothing is handed a decoding of its own. Declare it only once the file
written after another of its group has been seen to be the file written alone.

See ``examples/feature_export_custom`` for both halves of this.

Using another package's implementation
--------------------------------------

``pc design export -e <package>`` (and ``pc design render -e <package>``) reads the
``export:``/``render:`` sections of a further package on top of the built-in
ones, so an implementation declared in one package can be applied to the objects
of another without that package knowing about it:

.. code-block:: shell

  pc design export -t stl -e //acme/exporters --package //some/other/package -O ./ bracket

Where that package gives the type a script of its own, the type is that script as
the package declares it, and what the package asking says of its own ``stl``
stays with its own (see `Naming a file type elsewhere`_ for the rule): ``-e
//acme/exporters -t stl`` and ``-t //acme/exporters:stl`` are one run. That is
one command's worth of it. To have a package's own output written that
way every time, declare the file type and say where the implementation lives:
``package`` names the package, ``path`` the script inside it. The implementing
package is fetched like any other dependency, and its ``pythonRequirements`` are
installed into the sandbox before its implementation runs, so nothing has to be
installed by hand:

.. code-block:: yaml

  dependencies:
    pub:
      onlyInRoot: true
      type: git
      url: https://github.com/partcad/partcad-index.git
      track: main

  render:
    pdf:
      package: //pub/feature/render/draftwright
      path: render_draftwright.py
      title: Mounting Plate  # a parameter of that implementation

``examples/feature_render_custom`` is exactly this: three file types drawn by an
implementation published in the public index.

The sandbox comes with the implementation rather than from the package asking
for the file. Both ``pythonVersion`` and ``pythonRequirements`` are read from
the implementing package -- from the file type as *that* package declares it, or
from the package itself. A file type of the asking package's own name that runs
the script is the implementing package's type that runs it for the same
extension (``sheet: {package: //builtin/draft, path: render_draft.py,
extension: sheet.png}`` gets what the drawing's ``png`` needs). It could not be otherwise: the
caller may be a package of STEP files with no Python in it at all, and it has
never heard of what that script imports. Where the implementing package declares
no interpreter, it is a fixed default rather than whichever one PartCAD itself is
running on, which would otherwise scatter the sandbox across versions depending
on how PartCAD was installed.

A ``pythonRequirements`` the asking package states on a file type of its own
that runs somebody else's script is installed besides, for a module that script
is handed to import - and only that: what a built-in package declares for its
own script of the same name is nothing to another. ``pythonVersion`` stays the
implementing package's alone; set on the asking type it describes nothing, since
the interpreter is the one the script was written for.

Every sandbox already holds build123d and the OCP build it depends on,
``cadquery-ocp-novtk``, which is the one to name for a script that imports
``OCP`` and not CadQuery. Whatever an implementation asks for beyond that is
installed into a layer over the sandbox -- an environment of its own that sees
everything the sandbox holds -- shared by every implementation and every part
asking for the same packages. ``cadquery-ocp``, the OCP build CadQuery needs, is
one of those: the two builds write the same native module, so they cannot share
an environment, and naming CadQuery's without importing CadQuery gets a script a
layer carrying VTK that it never uses.

Bringing dependencies pip cannot install
----------------------------------------

A Python sandbox can bring whatever pip can install, which is not everything. A
native executable is not a Python package at all, and some Python packages
publish no wheel for some platforms -- gmsh publishes none for 64-bit ARM Linux
and no source distribution either. A package that needs one of those names an
image of its own, and PartCAD builds the ``docker`` sandbox from that image
instead of from its own:

.. code-block:: yaml

  dockerImage: ghcr.io/example/solver:1a2b3c4d5e6f

``dockerImage`` is read wherever ``pythonVersion`` is -- on the package, on a
part or sketch that runs a script, on a provider, and on a file type in
``export:``, ``render:``, ``cam:`` or ``analysis:``:

.. code-block:: yaml

  analysis:
    fea:
      path: solve_fea.py
      extension: glb
      dockerImage: ghcr.io/example/solver:1a2b3c4d5e6f

Like ``pythonVersion`` and ``pythonRequirements``, it is read from the
*implementing* package and from nowhere else, for the same reason: which
environment a script needs is known only to whoever wrote it.

The image is a **runtime, not a delivery mechanism**. PartCAD mounts the package
tree into it at run time, so a user who fetches a newer version of your package
gets that version and not one baked into an image months ago. An image that
carries the package's own code will be serving stale code the first time anybody
updates.

**Declaring an image does not excuse declaring requirements.** A
``dockerImage`` says where this runs *best*; it does not say where this runs at
all. Every package that names one still declares the complete
``pythonRequirements`` (or a ``requirements.txt``), so that the same package
works in a ``conda`` or ``venv`` sandbox on a host that already has the
non-Python pieces installed -- a workstation with ``ccx`` on its ``PATH``, a CI
runner where the job installed them. What the image is for is everything pip
cannot supply. What happens where neither is satisfied is an ordinary failure,
reported with whatever the implementation said was missing.

The same holds where the image simply cannot be pulled -- an offline machine, a
firewall, a registry that has not been logged in to. PartCAD says so once and
falls back to its own base image, because "runs best here" is not "runs only
here"; the package's requirements are then the whole of what it gets, which is
exactly the case the paragraph above is about.

**The declared image is part of what a shape is cached under.** An image is
named precisely for what pip cannot install, so two images carrying the same
interpreter and the same wheels are still two different native stacks. Changing
``dockerImage`` therefore rebuilds the shapes that were produced under the old
one rather than handing back what it built.

What is keyed is the *declaration*, never the image a sandbox ended up running.
Every sandbox type is expected to produce the same result from the same
declaration, so a shape -- or an analysis, a route or a simulation of it -- that
a ``conda`` sandbox produced is found again from ``docker``, ``remote`` or
``venv``, and the other way round. Falling back to PartCAD's own image, or
installing the requirements on a machine with no container runtime, keys
exactly as the image it stands in for; PartCAD's own base image, whose tag
carries the release and the architecture, is never in a key at all. A package
that declares no image keys exactly as it did before there was such a thing as
an image.

.. _docker-image-architecture:

Architecture, and the name PartCAD actually pulls
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

PartCAD appends the architecture of the machine to the name before pulling it,
so the name above is pulled as::

    ghcr.io/example/solver:1a2b3c4d5e6f-arm64

and falls back to the bare ``ghcr.io/example/solver:1a2b3c4d5e6f`` when there is
no such tag. One line in ``partcad.yaml`` therefore covers every architecture
your image is built for, and adding one later is a new tag rather than an edit
to every package that uses it.

Build the suffixed tags. The bare name exists so that a first experiment works
before its author has heard of any of this, and a package that only has one is
a package that works on the machine it was written on -- which is why the public
index does not accept them.

Pinning
^^^^^^^

Pin an **immutable** tag, whose content cannot change under it -- a digest, or a
tag derived from a hash of what the image was built from. An image that changes
under a fixed name changes what a part renders as, with nothing in the package
to say so, and nothing checked into a repository can be trusted to still mean
what it did.

Test against a moving one as well. A package whose continuous integration also
runs against, say, ``:latest`` finds out that a rebuilt base image broke it from
its own test run, rather than from a user's bug report after it bumps the pin.
The two uses do not conflict: what is pinned is what users get, what moves is
what the maintainer watches. Anything whose output is compared byte for byte --
the images checked in under ``examples/`` -- pins the immutable tag, or the
comparison fails for changes nobody made.

Building on PartCAD's images
^^^^^^^^^^^^^^^^^^^^^^^^^^^^

PartCAD publishes a base image per supported Python version and architecture,
carrying the interpreter and the service that runs scripts inside it. Build on
one of those, add what pip cannot install, and the result is an image PartCAD
knows how to talk to:

.. code-block:: dockerfile

  FROM ghcr.io/partcad/partcad-container-python:0.8.58-py3.11-arm64

  RUN apt-get update \
    && apt-get install --yes --no-install-recommends calculix-ccx \
    && rm -rf /var/lib/apt/lists/*

``tools/containers/README.md`` in the ``partcad`` repository states what the
base image guarantees, what a derived image may change, and how to check that
yours still conforms. Carry the ``partcad.*`` labels it documents: they are what
``pc system prune`` recognises, and an image without them is one PartCAD will
leave behind when it cleans up after itself.

A declaration naming one of PartCAD's own images can leave the release and the
interpreter for PartCAD to fill in: ``{version}`` is the release running it and
``{python}`` the interpreter its sandbox runs, so

.. code-block:: yaml

  dockerImage: "ghcr.io/partcad/partcad-container-python:{version}-py{python}-gstreamer"

is the image of whichever PartCAD is rendering -- which is how the video file
types of ``//builtin/render`` name the one they encode in (see `Videos`_). It is
read in a file type's ``dockerImage``, and what is cached keys on the declaration
as written, so a release does not move the key of anything rendered in it.

An image that is not built on one of those -- a simulator's, a distribution's --
needs a ``python3`` on its ``PATH``, which is all that Debian and Ubuntu install:
it is what runs the service PartCAD starts in every container. Say which version
it is with ``pythonVersion`` beside the ``dockerImage``. An implementation that
states none is given PartCAD's default, and under
:ref:`useDockerRemote <use-docker-remote>`, where the environment is built inside
the container, an image carrying another version is refused rather than used.
That environment is built with the image's ``python`` where it has one, as
PartCAD's own images do, and with its ``python3`` otherwise.

What it costs
^^^^^^^^^^^^^

A container runtime, and the size of the image. On a machine with neither a
container runtime nor the dependencies installed natively, the package cannot
run -- and says which of the two would fix it.

Built-in implementations
------------------------

The export and render formats PartCAD ships are not special-cased anywhere: they
are declared in exactly the form above by two packages that live inside the
``partcad`` installation and that every context can reach, ``//builtin/export``
and ``//builtin/render``. They are the bottom layer of the configuration, so a
package that sets a single parameter keeps the built-in implementation for
everything else, and a package that sets ``path`` replaces it.

Two of the other sections ship one the same way: ``//builtin/cam`` declares the
``gcode`` file type ``pc design cam`` writes (see :ref:`pc design cam <cam>`), and
``//builtin/open`` declares the applications ``pc ide open`` starts. ``analysis:`` is the
one that ships nothing, because PartCAD implements no solver.

``//builtin/export`` implements ``step``, ``brep``, ``stl``, ``3mf``, ``obj``,
``gltf``, ``iges``, ``threejs`` and ``urdf``. ``//builtin/render`` implements
``svg``, ``png``, ``jpeg`` and ``dxf`` -- a ``png`` or a ``jpeg`` drawn in lines
or shaded (see `Pictures: lines or shaded`_) -- and the videos ``mp4``, ``m4v``,
``mov``, ``qt``, ``mkv``, ``webm``, ``avi``, ``wmv``, ``asf`` and ``ogv`` (see
`Videos`_).
Reading their ``partcad.yaml`` is the most direct way to see what parameters each
file type takes and what a package's own implementation should look like.

.. _output-draft:

A third ships the drawing the Digital Thread's Draft tab shows, ``//builtin/draft``
(see :ref:`dt-design-draft`): ``svg``, ``pdf``, ``png`` and ``dxf`` under
``render:``, each a dimensioned drawing sheet of a part, an assembly or a sketch.
It is not a layer under anything: in ``//builtin/render`` those names are the
projections, and ``pdf`` is the assembly instruction book, so a file type of it is
written only where it is named -- ``pc design render -t //builtin/draft:pdf`` (see
`Naming a file type elsewhere`_), or ``pc design render -e //builtin/draft -t pdf``
(see `Using another package's implementation`_). The four are one sheet, laid
out once when they are written together, and its parameters are the same on each.
A package that wants its own ``pdf`` (or ``svg``, ``png``, ``dxf``) to be this
drawing every time says so as it would of any other package's implementation:

.. code-block:: yaml

  render:
    pdf:
      package: //builtin/draft
      path: render_draft.py
      # What the title block says; unset, a cell is empty and the title is the object's name.
      title: Bracket
      number: PC-0042            # Identification number
      revision: B
      drawn_by: A. Engineer      # Created by
      approved_by: null
      date: "2026-12-16"         # Date of issue
      company: null              # Legal owner
      material: AlMg3
      page: a3                   # a0 to a4; unset, A3 for a part or a sketch, A2 for an assembly
      orientation: null          # landscape (unset: all but A4) or portrait
      scale: null                # paper over model: 2, "1:2"; unset, the largest ISO 5455 scale that fits
      angle: third               # or first; 'projection: first' says it too
      iso: true                  # the isometric view
      hidden_lines: true         # hidden edges, dashed
      dimensions: true           # the overall sizes and a diameter per size of hole
      reproducible: false        # the views projected exactly, every number rounded: the same bytes each time
      credit: true               # "Rendered by PartCAD", in the margin under the frame

What it dimensions is the overall width and height of the front view, the depth
across the side view, and the diameter of each size of hole -- the end of a
cylindrical surface that goes all the way round: a hole, a shaft, a boss, but no
fillet -- once per drawing, largest first, ``3x ⌀8`` where three holes are that
size, and at most twelve sizes; every number measured on the model's exact
surfaces rather than read off the picture, and written to a thousandth. What it
leaves out - sizes past the twelfth, and a hole no view sees end on - the sheet
says itself, beside its title block (``2 more sizes of hole are not
dimensioned``), and so does a warning and the Draft tab. A figure is placed
where it touches no line of the drawing, no centre mark, no other figure and no
dimension line or arrowhead; a linear figure with no room between its extension
lines goes beside them. A diameter's figures are looked for by its holes out to
the frame, at a place where its leader also crosses no figure and no other
leader and passes no other hole; a size with no such place by any of its holes
goes in a column beside its view, one figure under another, each with its leader
-- which may then cross the drawing, and a warning says so for each that passes
another hole. Only a figure with no room left on the sheet at all is drawn over
anything, and named in a warning. A sketch is drawn as the one view it is, looking
along the normal of its plane, at true size: in one of the world's planes on that
plane's axes, in any other with its longest straight edge across the sheet; a
sketch that is a line is the view of its length. The views are projected as
``//builtin/render`` projects them (see :ref:`projection <output-projection>`):
the polygonal way unless ``reproducible`` or ``projection: exact`` asks for the
exact one, which keeps circles, arcs and ellipses as curves (the polygonal one
draws them as the chords of a triangulation, in the DXF as in the SVG) and on an
assembly takes minutes rather than seconds; only under ``reproducible`` is a
sheet the same bytes every time. Every letter, the figures and the title block
included, is ``stroke_text``: strokes, even in the DXF, which has no ``TEXT``
entity, so a sheet needs no font. ``dpi`` (150) is how finely the ``png`` is
rasterized, from 10 to 1200 dots per inch and no more than a hundred million
pixels -- so an A4 sheet up to 1017, A3 719 and A0 254, which is what a
refusal says of the page asked -- and the PNG says it in a ``pHYs`` chunk. ``material`` is the object's own ``material:`` unless it is
given, by its ``full`` name, else its ``formal`` one, else the name it is
declared under -- the name a result's legend gives it too; an assembly has none. A scale the views do not fit the page at is
refused, naming the largest that does. It reads ``reproducible`` and ``credit``
of the options ``pc design render`` takes, and says so of any other it is
given, as it says of a parameter it has none of (``titel:``). Its PDF and PNG
are written with svglib and reportlab, and its DXF with ezdxf, which are
installed into the sandbox the first time each is asked for; a type of a
package's own that runs ``render_draft.py`` gets what the script needs for the
extension it writes, whatever the type is called, and what its own
``pythonRequirements`` add.

It carries neither ``world`` nor ``mjcf``: an engine's own scene format belongs
to that engine's plugin package, beside the reader and the simulator that share
its knowledge of the format. Write ``sim-gazebo:world`` and ``sim-mujoco:mjcf``
(see `Naming a file type elsewhere`_), which resolve through the plugin.

Naming a file type elsewhere
----------------------------

A file type is ordinarily a bare name -- ``step``, ``png`` -- and every package
with an opinion about it is layered on top of the built-in one. It may also be
written as a full resource path, which names the package the implementation
lives in:

.. code-block:: shell

  pc design export -t sim-gazebo:world -S warehouse

.. code-block:: yaml

  scenes:
    warehouse:
      type: sim-gazebo:world     # the same spelling, for the reader
      path: warehouse.world

That is the spelling every other section resolved this way already takes --
``import:``, ``analysis:``, ``pc cae --implementation`` -- and it is here for
the same reason: a format PartCAD ships no implementation of has no other way to
be reached. Nothing in ``//builtin/export`` is going to write MJCF or SDFormat,
so ``pc design export -t mjcf`` on a package that never mentioned MJCF has nothing to
resolve, and ``pc design export -t sim-mujoco:mjcf`` has.

.. _output-named-implementation:

The named package goes in as a layer directly above the built-in one rather than
replacing the lot, because this section also decides where the file goes:
``output_dir`` and ``prefix`` are the caller's business whoever writes the file.
So a package that asks for somebody else's exporter still says where the result
lands, and still re-tunes any parameter it wants to.

The layers, lowest first: the built-in package; the package named with
``<package>:`` or ``-e``; the object's package; the object's own section; and the
command line. A layer's keys reach whatever implements the type, and the highest
layer that gives a ``path`` is the implementation -- so a package of the object's
own that gives ``sheet`` a script of its own is what ``-e <other> -t sheet``
draws. A type a package declares under both verbs (``//builtin/render``'s
``svg`` and ``dxf``) is the verb's wherever a package is named: ``pc design
render -e //builtin/render -t svg`` draws the projection, the export commands
write the export. An ``-e`` package that declares no such type contributes
nothing: ``pc render`` and ``pc export`` say nothing of it, as they never did,
and ``pc design export|render`` refuse it by name.

That holds for the drawing too. A package's ``svg:``, ``png:``, ``dxf:`` and
``pdf:`` say where its files of that type go and reach the drawing sheet of that
name as well -- its ``prefix``, its ``reproducible``, its ``exclude`` -- and the
sheet is written by its own extension (``bracket.draft.svg``), which keeps it off
the package's projection. To tune the sheet alone, declare a type that names it,
as ``examples/feature_render`` does:

.. code-block:: yaml

  render:
    drawing:
      package: //builtin/draft
      path: render_draft.py
      extension: drawing.svg
      title: Bracket

A layer that names a package's script brings that script and nothing else of the
package: not its ``extension``, ``prefix`` or ``exclude`` for the type, nor any
parameter it declares there. An ``extension`` left out is the type's own name
(``drawing`` would write ``bracket.drawing``), so a layer says the one it wants, as
this one does.

``readme``, ``pdf`` and ``html`` are the outputs ``render:`` accepts that no
implementation writes: PartCAD assembles them itself out of what the package
declares and the images the other file types leave behind (see ``pc design render`` in
:doc:`/cli`).

That holds for as long as nobody writes them. A ``pdf:`` or ``html:`` that names
a ``path`` is a package saying that this file is one of its own -- a drawing, a
datasheet -- and PartCAD produces it by running that implementation instead of
assembling the assembly instruction book over it. ``readme`` is the one that
cannot be taken over in practice, not because it is held apart but because
PartCAD ships no implementation of it to replace. See
``examples/feature_render_custom``, where ``pdf``, ``svg`` and ``dxf`` are all
technical drawings produced by an implementation another package publishes.

The package's ``readme`` takes its text from the top-level ``docs:`` section,
pictures each object it lists with the first image file type ``render:``
declares -- SVG where it declares none, and one that is not there yet is
rendered on demand -- and lists every
package this one has as a child: its ``dependencies:`` and its sub-folders that
are packages. Its ``exclude`` also takes ``packages``, which leaves that list
out -- where a package that depends on the public index would otherwise list
the index:

.. code-block:: yaml

  docs:
    name: <(optional) the title; the package's name by default>
    intro: <(optional) a paragraph under the title>
    usage: <(optional) a "Usage" section>
  render:
    readme:
      exclude: [packages]

``docs.name`` is only the title. The top-level ``name`` is the one that says
which package this is.

``urdf`` is the one built-in file type that is not a single file: it writes a
``.urdf`` plus the directory of mesh files it references, which is why
``Shape.convert()`` refuses it (there is no single payload to hand back). It is
written from ``shape_tree`` rather than from the geometry, one URDF link per
node: the geometry keeps the shape of the tree but nothing else about it, and
the link names, the mesh names and every joint origin come from what each node
says. See :ref:`sim-urdf` for what it writes.

``svg``, ``png`` and ``jpeg`` read one thing off ``shape_tree``: what colour each
part is drawn in. A part is drawn in the ``color`` it states (see
:ref:`properties`), a part inside an assembly that states one in the assembly's,
and anything that states none in goldenrod, ``#DAA520`` -- the colour OCCT draws
a shape nobody coloured, and the colour the IDE's Digital Thread draws it in as
well. A drawing of several colours is still one hidden-line drawing: a red part
in front of a goldenrod one hides it. Each colour is a layer of the SVG of its
own, ``Visible`` for goldenrod and ``Visible-RRGGBB`` for any other, and a
``color`` that is not ``#RRGGBB`` or ``#RRGGBBAA`` is drawn in goldenrod with a
warning saying so. That holds as much for a file type of a package's own that
names ``render_svg.py`` as its implementation, as ``examples/feature_interface``
does. ``dxf`` is the same drawing, with the same layers in the same colours (each
layer's true colour), written from the projected edges themselves: a line as a
``LINE``, a circle or an arc as a ``CIRCLE`` or an ``ARC``, an ellipse as an
``ELLIPSE`` and any other curve as a ``SPLINE``. How round a curve comes out is
the projection's to decide (see :ref:`projection <output-projection>`): the exact
one, which ``dxf`` asks for, draws a hole as a circle, and the polygonal one,
which works from a triangulation, as the straight edges of the triangles around
it.

.. _output-line-weights:

A sketch that records the **line weights** of its edges -- one read from a DXF
that states them, or from an SVG PartCAD drew from one (see
:ref:`sketch-line-weights`) -- is drawn at them. Each weight is a layer of its
own, beside the layer of the edges no weight was stated for:
``Visible-0.35mm`` for the edges drawn at 0.35 mm, in the same colour. A ``dxf``
writes the weight as the layer's line weight, the nearest of the values DXF has,
and turns on ``$LWDISPLAY`` so that an editor shows it; an ``svg`` strokes the
layer at the weight, in millimetres of the page, and marks the layer with
``data-partcad-line-weight``, which is what reading it back as a sketch reads.
The exact projection draws every edge at its own weight; the polygonal one draws
a face's edges from the face, so a face whose edges are of several weights is
drawn at the one most of them are. A drawing of anything that records none is
drawn as it always was.

The export file types write a part's colours, materials and finishes face by face where the format has room for them
-- ``step`` with its product structure, its names and PartCAD's own references, ``gltf`` as a material per set,
``3mf`` as base materials per triangle, ``urdf`` as a visual per set -- and the others say, once per file, that they
dropped them. :ref:`cmf-exports` says what each one writes.

.. _cae-section:

Analyses
--------

``analysis:`` is a third section of the same shape, and it is where an engineering
analysis is implemented. Its file types are what :ref:`pc cae <cae>` runs, and
every field means what it means above -- ``path`` and ``package`` name the
script, ``pythonRequirements`` and ``pythonVersion`` describe its sandbox,
``extension`` says what the model file is called, and everything else is a
parameter handed to the script:

.. code-block:: yaml

  analysis:
    fea:
      path: solve_fea.py
      pythonRequirements:
        - ccx2paraview==3.2.0
      extension: glb          # required: PartCAD has no default to guess at
      mesh_size: 2.0          # a parameter of this implementation

**An engine** that runs :doc:`simulations </plugins/simulations>` is declared in the same section, and says
that it is one with ``kind: multibody`` -- or is called ``multibody``. It is handed a scene rather than a
part, so it takes a few fields of its own, which that page lists:

.. code-block:: yaml

  analysis:
    mujoco:
      kind: multibody
      path: simulate_mujoco.py
      format: mjcf

.. _analysis-section-names:

This section was called ``cae:``, and an engine had one of its own, ``simulation:``. ``cae:`` means exactly what
``analysis:`` does and goes on being read. ``simulation:`` is **retired**: it is still read, a package that has it
is told once to move it, and a later release will not read it. A package that is to work with a PartCAD from before
``analysis:`` as well may state both, alike.

Each such field declares a parameter, with its value as the default and its
type read off that value. To say more about one -- what it is, its bounds, the
values it may take -- declare it under ``parameters:`` instead, in the long form
a part's parameters take. PartCAD keeps ``parameters:`` for itself and hands the
script each declaration's ``default`` under the parameter's name, so a script
reads ``mesh_size`` either way:

.. code-block:: yaml

  analysis:
    fea:
      path: solve_fea.py
      extension: glb
      parameters:
        mesh_size:
          type: float
          default: 2.0
          min: 0.1
          desc: The element size, in millimetres
        element:
          type: string
          default: tet10
          enum: [tet4, tet10]

Both forms are read from the implementing package alone: what a package using
it writes in its own ``analysis:`` section is a value for a parameter, not a
declaration of one. ``pc cae params`` lists the declarations, ``pc cae info``
describes the implementation whole, and ``-I``/``--impl-param`` is checked
against them (see :ref:`pc cae <cae-params>`). A simulation engine
declares its parameters the same two ways, which
``pc sim params`` and ``pc sim info`` list, and ``pc cae params multibody`` and ``pc cae info multibody``.

Three things are different from ``export:`` and ``render:``, and all three
follow from an analysis not being a file type of the object:

* **There is no built-in package.** PartCAD ships no solver, so ``analysis:`` has no
  bottom layer to fall back on and no fallback section either: an export
  implementation cannot stand in for one, and a ``fea`` declared under
  ``export:`` is an export format that happens to be called ``fea``. Which
  implementation runs by default is the user configuration option named after
  the analysis -- ``caeFeaImplementation``, ``caeDynamicImplementation``,
  ``caeThermalImplementation``, ``caeCfdImplementation``,
  ``caeWarpageImplementation``, ``caeMultibodyImplementation`` -- naming a package and a file type in it.
* **``extension`` is required.** Which model format an analysis writes -- a 3D
  field, a 2D plot -- is the implementation's decision, and guessing on its
  behalf would put a name on a file whose contents are something else.
* **The implementation reports findings.** Beside ``success`` it returns
  ``findings``, a JSON array of what it has to say about the part. An empty one
  is a pass, and is what the analysis checks of ``pc qual test`` require. What
  it has to say that is no finding -- the peak stress of a run that found
  nothing -- goes in ``notes``, which PartCAD logs as ``INFO``; ``warnings``
  are logged as ``WARNING``, and are for what the reader has to look at.

The file it writes is named after the analysis and the scenario as well as the
object -- ``bracket.fea.loaded.glb`` -- because a part has as many results as it
has scenarios of its analyses. What the analysis is *given* is one scenario of
the part's own section -- ``fea:``, ``dynamic:``, ``thermal:`` or ``cfd:`` --
which is a property of the part rather than of whoever analyses it; see
:ref:`pc cae <cae>` for the keys each takes and what units they are in. An
implementation is run once per scenario and is told nothing about the others,
so one written for a section of one set of conditions answers each scenario as
it always answered the section. Beside the request every implementation is
handed -- with a scenario's ``params:`` over the parameters configured here --
the analysis gets:

* ``analysis`` -- which of the four it is;
* the part's keys, each value in its stored unit: ``fix``/``outlet`` as
  interface -> instances, ``load`` in newtons, ``temperature`` in Celsius,
  ``heat`` in watts, ``convection`` in W/(m²·K);
* ``boundary`` -- one record per port a key landed on, with the port's
  ``location`` and the key's value on it, and ``faces``: the faces of
  ``wrapped`` the port covers, each an ``index`` with its ``centroid``, ``area``
  and outward ``normal`` (planar faces only), all in millimetres. ``area`` on the
  record is their sum;
* where the part states them, ``force`` on the record of each port a load with a
  direction landed on -- ``[x, y, z]`` newtons in the part's frame, beside the
  magnitude under ``load`` -- and ``gravity``, ``[x, y, z]`` m/s² in the part's
  frame;
* on the record of an inlet that says how much comes in or how fast, both ``flow``, in
  m³/s, and ``speed``, in m/s, whichever was stated, over the area the port covers: for
  an implementation that lists ``flow`` in ``reads:``;
* ``domain`` -- ``inside`` where the scenario says so. ``wrapped`` is then the solid of
  the cavity the object encloses, which PartCAD makes of it, and the records' ``faces``
  are that solid's: an implementation that solves a part that is the fluid itself solves
  this one with nothing more than ``domain.inside`` in its ``reads:``.

A direction and a gravity are things an implementation has to *read*, and one that does not
would pull every load straight down and weigh the part under its own gravity --
and answer as if it had been told to. So an implementation lists what it reads
of them in ``reads:``, which PartCAD keeps for itself rather than handing it on as
a parameter, and an analysis stating either is refused by one that does not list
it, saying which implementation and what to do about it:

.. code-block:: yaml

  analysis:
    fea:
      path: solve_fea.py
      extension: glb
      reads: [force, gravity]   # a load's direction, and the part's own gravity

A flow asked with ``domain: around`` is handed the world the object is in as
``world``, in the shape an exporter is (above): its scene's, with the scenario's
own ``medium:`` over that one's. There is always a medium in it. An
implementation is refused a world with a free surface unless its ``reads:``
lists ``surface``, beside the ``domain.around`` it has to list to be asked at all.
It is asked about one point at a time, in one frame, the scene's, and is given:

* ``wrapped`` and ``boundary`` -- the object where it stands in the scene, and its
  ports with it;
* ``stream`` -- ``speed`` in m/s and ``direction``, a vector of length one. The
  ``velocity`` of ``world``'s medium is the two of them;
* ``ground`` -- ``fixed`` or ``moving``, where there is one, at
  ``world: ground: height``;
* ``world: medium: profile`` -- where :ref:`the wind is slower near that ground
  <scene-wind-profile>`: its ``height`` (mm over the ground, where it goes at the
  stream's ``speed``), its ``roughness`` (mm) or its ``exponent``, and the ``minimum``
  height (mm) under which it is no slower than there, always stated: ``0`` is a law all
  the way down. Handed only to an implementation that lists ``profile`` in ``reads:``;
* ``reference`` -- the ``area`` (m²) and ``length`` (m) its coefficients are made
  with, and the ``point`` (mm) its ``moment`` is about;
* ``silhouette`` -- the object's shadow along the stream: its ``area`` (mm²),
  ``center``, ``width``, ``height``, and the object's ``length`` along the stream (mm);
* ``bodies`` -- the names of an assembly's members, in the order ``wrapped`` has them;
* ``surroundings`` -- whatever else is in the scene, where anything is: a wall of
  the flow, and not measured. An implementation that is given any lists
  ``surroundings`` in ``reads:``;
* a ``disk`` value, in newtons, on the record of each port one is on, for an
  implementation that lists ``disk``. What that port's sketch draws is what the rotor
  sweeps: its ``area`` (mm²), its ``centroid`` (mm) and, in ``normal``, the way the
  fluid is pushed. It is no surface of the object, so the record has no ``faces``;
* ``mass`` (kg), ``center_of_mass`` (mm) and ``inertia`` (kg·m², the three rows of its
  tensor about that point), of the object where it stands in the scene, for an
  implementation that lists ``mass``. Each is ``None`` where PartCAD does not know it.

``reads:`` lists ``ground.moving`` for one that can do that, ``sweep`` for one
that may be asked at several points, and ``still`` for one that may be asked of a fluid
whose ``speed`` is nought with no ``disk`` in it: about what floats, and no flow. It answers, under ``measurements``, with
``force`` (N) and ``moment`` (N·m) in the scene's frame, or with ``drag``, ``lift``
and ``side``, or, where it works out no lift, with a ``drag`` alone, and what turns on
a lift is then not worked out; with ``bodies``, a ``force`` and a ``moment`` for each name, the
moment about the ``reference`` point as the whole's is, and, where the solver left one of the two moving,
``unsettled``: a mapping of which (``force``, ``moment``) to how far off it was, as a part of it, ``{"force": 0.14}``.
PartCAD then lets no criterion, and no load read ``from:`` it, turn on that number. One whose numbers all stand still
leaves it out. And it answers with
``peak_pressure``, ``min_pressure`` and ``peak_speed`` where it has them. PartCAD
works out the coefficients and the margins (:ref:`cfd-around`), and an
implementation leaves them to it.

A simulation's engine lists what it reads of its scene's world the same way:
``wind``, for a medium that moves, ``profile``, for one that is slower near the ground,
``surface`` and ``ground``.

**A** ``warpage`` **implementation is asked something else**, since a print's
conditions are how it is made (:doc:`/digital_thread/lifecycle/analysis_warpage`).
Its ``extension`` is ``npz``, and instead of the part's keys, ``boundary`` and the
material's parameters it gets:

* ``route`` -- the part's program, as text;
* ``process`` -- ``nozzleTemperature``, ``bedTemperature``, ``chamberTemperature``
  and ``releaseTemperature`` in Celsius, ``coolingCoefficient`` in W/(m²·K),
  ``lineWidth`` and ``layerHeight`` in mm, ``feed`` and ``travel`` in mm/min;
* ``material`` -- ``youngsModulus``, ``poissonsRatio``, ``density``,
  ``thermalConductivity``, ``specificHeat`` and ``thermalExpansion`` in SI, and
  ``glassTransition`` in Celsius.

It writes a NumPy ``.npz`` with ``points`` (N, 3), where the material was laid, and
``displacement`` (N, 3), how far each ended up from there with the print off the
bed and cold, both in mm and in the program's frame, and, where it has it,
``stress`` (N,), the von Mises stress left there in MPa. PartCAD compares that
with the design, so an implementation holds nothing to a tolerance; its
``findings`` are for a field that is not to be trusted. These fields
go over a parameter of the same name: what the part is printed at is not the
implementation's to say.

**What the part is made of** fills the parameters of the substance. A parameter
the implementation takes -- ``youngs_modulus``, ``poissons_ratio``,
``yield_strength``, ``density``, ``conductivity`` -- that neither this section's
layers nor the scenario's ``params:`` nor the run states is the part's
material's, where it states it (``youngsModulus``, ``poissonsRatio``,
``yieldStrength``, ``density`` and ``thermalConductivity``; see
:ref:`materials`); the implementation's own default is what is left when
neither says. A statement here is about this analysis, and the material is a
statement about everything made of it, so the narrower one wins. A part that is
what its printer makes is analysed as its design, with the four of those that
are per unit of volume scaled by the fraction of the design the printer deposits
(see :ref:`additive`).

A ``cfd`` analysis is the exception, because what it meshes the part as is the
fluid that fills it: it takes ``density`` and ``viscosity`` from a part made of
a fluid -- a material that states a ``viscosity`` -- and nothing from a part
made of anything else, whose density is not that of what flows through it. A
fluid, in turn, fills nothing in any other analysis.

``wrapped`` is the part with every port's sketch imprinted on it, which is what
makes an inlet smaller than its face a face of its own; ``faces`` index it in the
order OCCT maps a shape's faces. ``cae_support``, beside the meta-wrapper and
importable from any implementation script, meshes it with gmsh with those faces
named, and draws a result as the glTF the Digital Thread shows -- the half of an
implementation that does not depend on the solver. A result is coloured per
point, which every viewer draws, and its triangles are cut wherever the field
crosses a stop of the colour ramp or the top or bottom of its scale, so that the
colour a viewer blends across a triangle is the colour of the value there: a
region past the top of the scale is drawn in the top colour all the way out to
where the field crosses it.

A result can also be **cut**: the Digital Thread's section sliders, on an analysis
tab, show the inside of the part. PartCAD does not solve again for that, and it
does not ask the implementation. It cuts the result itself, in its own process,
from the volume the result keeps beside its surface. ``cae_support`` keeps it
whenever the triangles it draws are what ``outer_triangles()`` returned, so an
implementation built on it needs no change. One that writes its glTF some other
way can be cut by writing the same, under ``extras.partcad`` of its one
primitive:

* ``field`` -- ``{low, high}``, the scale the colours are drawn on, which a cut
  is drawn on too;
* ``volume`` -- ``{values, cells, corners, points}``: the index of an accessor
  holding the value at every position (float), the index of one holding the
  corners of every cell (unsigned int, ``corners`` per cell, which is 4, 5, 6
  or 8, in gmsh's order), and how many positions -- the first ones -- the
  cells index. Those two accessors are the file's last two, behind the last two
  buffer views, so that PartCAD can send a result without them, the cut being
  made where the file is.

A result without them -- any other glTF, or an STL -- is cut as the surface it
is: clipped to the box with everything a point of it carries, colours and
texture included, and drawn hollow, the inside of its own walls showing where
the cut face would be. A cut result says what it was cut to, under ``section``.

.. _cae-result:

**The result, as values.** An implementation need not colour anything. It hands
over what it worked out in the run's record, through ``Record.result`` in
``cae_support`` (the *result record*, ``result.glb`` in the record, named in its
manifest under ``result``): its surface -- points in metres in the part's frame,
Z up, and triangles -- and, optionally, the volume it is the outside of; each
**field** with its name, its unit, its quantity as a legend says it and its kind
-- a scalar, a vector (three components, such as the displacement) or a tensor
(six, ``xx yy zz xy yz zx``) -- per point or per face, at each **step**, which is a
time or a mode with its frequency; the **limits** it was judged against, each
with its threshold, the peak the run reached, whether it held, and what the
threshold is called (``yield strength over a safety factor of 1.5``); and what
a picture shows unless it is asked otherwise (``default``). Every value is a
finite number -- the writer refuses one that is not, naming the field and where.
It holds no colours. PartCAD reads it back held to what one may be -- its size,
its names, its arrays bounded, a field that is not one left out and said -- and
colours it itself: the model the analysis hands back (what ``pc cae fea``, the
Analysis tabs and a qualification's picture read) is written by PartCAD from
the result, in its default field over its default range, where the
implementation wrote no model of its own; and ``pc cae render`` colours it again
for the field, range, step and deformation asked (see :ref:`pc cae render <cae-render>`). A
vector is coloured by its magnitude and a tensor by its von Mises equivalent.
``pc cae export -t vtu`` writes every field of it at every step as a VTK grid.

.. code-block:: python

  import cae_support

  kept = cae_support.Record(request)
  result = kept.result(points_m, triangles, cells=tetrahedra, corners=4)
  result.field("von_mises", per_node_mpa, unit="MPa", quantity="von Mises stress")
  result.field("displacement", per_node_mm_vectors, unit="mm", kind="vector")
  result.limit("von_mises", threshold=166.7, peak=120.0, unit="MPa",
               name="yield strength over a safety factor of 1.5", at=peak_xyz_mm)
  result.default("von_mises")
  kept.write()

An implementation that hands over its result this way says so on its file
type, with ``result: values``; one that does not say it hands back a model it
drew itself, as every implementation written before results did:

.. code-block:: yaml

  analysis:
    fea:
      path: solve_fea.py
      extension: glb
      result: values           # writes 'result.glb'; PartCAD colours it

``result:`` is PartCAD's, as ``keeps:`` is: no parameter of the script and in no
key of a run. What it changes is ``scale_to_allowable``, which four solver
packages took to colour their own model up to the allowable stress. For an
implementation that says ``result: values`` it is no parameter any more: the
range a picture is drawn over is the picture's (``range: allowable``, ``pc cae
render --range allowable``), and in no key of a run. PartCAD takes it out of the
request, says so once per package, and draws that run's model up to the
allowable, as it asked -- ``pc cae fea`` the model it hands back, and ``pc cae
render`` with the same ``-I`` its picture, unless ``--range`` asks for another.
An implementation that does not say ``result: values`` is handed it as it always
was, which is what it draws its own model by.

.. _cae-keeps:

**What a run keeps.** Beside its model, every run of an analysis leaves a
*record*: a directory PartCAD makes for the run and names in the request, under
``record``, which the implementation keeps the solver's own files in -- the deck
and the results CalculiX wrote, an OpenFOAM case directory -- and which is
cached whole with the model, under the same key, so that a run read back from
the cache brings them back too. ``pc cae export -t <type>`` hands a kept type out
byte for byte (see :ref:`pc cae export <cae-export>`). Which types a run keeps is
declared on the file type, in ``keeps:``, so that what an export can ask for is
known without running anything -- as a list, or as a map that says more of each:

.. code-block:: yaml

  analysis:
    fea:
      path: solve_fea.py
      extension: glb
      keeps: [inp, frd]        # CalculiX's deck and its results; no mesh

    cfd:
      path: solve_cfd.py
      extension: glb
      keeps:
        case:
          directory: true      # a directory, kept whole and handed out as its files
          desc: The OpenFOAM case, as it was run

A type that is not declared is refused by ``pc cae export``, naming the ones
that are; a declared one that a run did not write after all -- a solver that
stopped before writing its results -- leaves nothing of that run to hand out,
which fails the export: it is said, and the command exits 1 once what the other
runs kept is written. ``keeps:`` is
PartCAD's, as ``reads:`` is: it is not handed to the script as a parameter, and
it is no part of the run's key. An implementation that declares none keeps
nothing, and its record is its model alone, which is what an implementation
written before records leaves: it goes on working unchanged. The script keeps
its files through the record writer, ``Record`` in ``cae_support``, which copies
each into the record and writes the manifest that says which file is of which
type; see :doc:`/plugins/analyses`. A simulation engine declares ``keeps:`` the same way, for ``pc qual sim export``.

A run handed a **credential** (a ``license_key`` in the user's ``parameters:``,
or ``-I``) keeps nothing that holds it. Before the record is cached or handed
out, each of its files is searched for the credential, and a kept file or
directory that holds it is left out whole -- removed from the record and its
manifest, and said once by its name, never its value: ``the FEA run's
'solver.log' holds a credential it was handed, so it is not kept``. It is left
out rather than rewritten, so that what an export hands out is still byte for
byte what the solver wrote; ``pc cae export -t log`` then says this run kept no
``log``. A model that holds it is not handed out either, and the run is
answered without one.

.. _record-render-config:

**How a run's result is drawn.** ``pc cae render`` and ``pc qual sim render``
draw what a run left -- an analysis's coloured model, a simulation's pictures and
recording -- by file types of their own, nested under the domain's section rather
than beside a design's (decided in the design record, 8). ``//builtin/render``
declares them: ``png``, ``jpeg``, ``glb`` and the ten video types of a result,
and ``png``, ``jpeg`` and the ten video types of a run -- and, under
``analysis: multibody: export:``, ``csv``, the trajectory PartCAD writes of a run from its
poses (:ref:`pc qual sim export <qual-sim-export>`). A package re-tunes one, or adds one of its own
with a ``path``, the way it does a design's:

.. code-block:: yaml

  analysis:
    fea:                       # a solver, as above
      path: solve_fea.py
      extension: glb
      render:                  # how this implementation's results are drawn
        png: {background: "#F4F4F4"}
    render:                    # every result this package draws
      png: {size: 1920x1080, legend: true}
    multibody:
      render:                  # every simulation's run it draws
        webm: {quality: 80}

  parts:
    bracket:
      render:
        png: {viewport_origin: [1, -1, 0.6]}   # lends a result its viewpoint, and nothing else
      fea:
        loaded:
          fix: [mount]
          load: {hook: 150}
          render: {png: {size: 800x600}}      # this scenario's pictures alone

  assemblies:
    rover:
      qual:
        sim:
          climbs:
            path: //pub/feature/simulate/mujoco:mujoco
            render: {mp4: {from: 2, to: 8}}

They are layered lowest first: ``//builtin/render``; the package whose solver or
plugin ran, its ``analysis: render:`` (or ``analysis: multibody: render:``) and then the
implementation's own ``render:``; the package a ``<package>:<type>`` names; the
options package (``-e``); the object's package, then the object -- each first
lending what its own ``render:`` entry of the same type says of **how it is looked
at** (the camera, ``size``, ``background``, ``antialias``, ``perspective``,
``margin``, ``zoom``: one viewpoint, said once) and then its ``analysis: render:``,
and the package, for an analysis, its ``analysis: <analysis>: render:`` (``analysis: fea:
render:``: how the FEA of the parts it holds is drawn, whoever solves it); the
scenario's or the simulation's ``render:``; and the command line. ``render``
and ``export`` are reserved there: neither is ever the name of a solver or a
plugin, a parameter handed to one, or part of the key of a run -- so drawing a
result from elsewhere, or a run's recording at another size, runs nothing again.
A render is cached on its own, under the digest of what it is drawn from, its
file type and its resolved fields.

A result's types read ``legend`` (``false`` leaves the legend off, ``pc cae
render --no-legend``), ``field``, ``range`` (``auto``, ``allowable`` or
``[low, high]``), ``deformation`` and ``step``, the camera, ``size``,
``background``, ``quality`` and ``credit``, and a video ``fps`` and
``duration``; a run's read ``legend``, ``at``, ``size``, ``quality``, ``credit``,
and for a video ``from``, ``to`` and ``preset``. Each says so under ``reads:``
(with the groups ``data``, which is ``legend``, ``field``, ``range`` and
``deformation``, and ``moment``, which is ``at`` and ``step``),
and an option a run asks for that its type does not read is said, once, and not
used. ``at`` names the frame being shown at that time, and ``from`` and ``to``
take every frame the stretch touches. A run's
recording is from one viewpoint, so a camera, a section or a look asked of it on
the command line is refused, naming the viewpoint it is from.

.. _cam-section:

Routes
------

``cam:`` is a fourth section of the same shape, and it is where a route -- the
program a machine cuts an object with -- is implemented. Its file types are what
:ref:`pc design cam <cam>` produces, and every field means what it means above:

.. code-block:: yaml

  cam:
    gcode:
      path: post_gcode.py
      extension: nc           # required: PartCAD has no default to guess at
      feed: 2400              # a parameter of this implementation ...
      depth_per_pass: 3       # ... and of every object it routes

Two things are different from ``export:`` and ``render:``, and one thing is
different from ``analysis:``:

* **There is a built-in package**, unlike ``analysis:``. A route is arithmetic on the
  object's own outline rather than somebody else's program with a release cycle
  of its own, which is the test ``export:`` and ``render:`` already pass and a
  solver does not -- so PartCAD ships ``//builtin/cam``, whose ``gcode`` file
  type is what ``camImplementation`` names by default. Nothing has to be
  installed for ``pc design cam`` to work.
* **There is no fallback section.** A route is not a file another CAD tool opens
  as a part, so a ``gcode`` declared under ``render:`` is a render format that
  happens to be called ``gcode``, and neither section stands in for the other.
* **``extension`` is required**, for the reason it is required of an analysis:
  what a controller reads is the implementation's decision.

The file it writes is named after the object alone -- ``panel.nc`` -- because an
object has one route at a time and the extension already says what the file is.

**The parameters PartCAD knows by name -- the job: the tool, the depth, the feed
and the rest of the closed list below -- are also keys an object may set for
itself.** Nothing else is: not the parameters that describe the file rather than
the cut, and not a parameter a third-party implementation invented, however
squarely it describes the cut. PartCAD cannot check a name it has never heard of
against a list, which is why the list is closed and why the paragraphs after the
example spell out what is on it. That shared job half is what makes this section
and the object's own declaration layers of one namespace rather than two
different things:

.. code-block:: yaml

  # The package: what this shop does, for every object in it.
  cam:
    gcode:
      feed: 2400 mm/min
      safe_z: 8 mm

  parts:
    stock:
      type: build123d
      path: sheet.py

    panel:
      type: build123d
      path: panel.py
      # The object: what is true of this object, and nothing else. It goes in
      # the section that already says how the part is made, beside the machine
      # it belongs to.
      manufacturing:
        method: subtractive
        source: stock
        cnc:
          operation: profile
          diameter: 6 mm

``//builtin/cam`` is underneath both. So a package cutting twenty parts from one
sheet sets the feed once, and the one part that needs a smaller cutter says so
for itself.

The object's half lives in ``manufacturing:`` and not in a ``cam:`` section of
its own, and that is what makes the word mean one thing. It used to mean two --
the file types a package declares, and the job an object declared -- with the
ambiguity managed by keeping the two key sets disjoint. Now ``cam:`` is the
implementation registry and nothing else, and the job sits where the rest of
"how this is made" already was.

Within the object there are two scopes, and the difference is the point of
having two. What is written directly under ``manufacturing:`` is shared by every
machine the part names; what is written inside a machine's own subsection is
that machine's, and outranks the shared value:

.. code-block:: yaml

  manufacturing:
    method: subtractive
    source: stock
    feed: 1800            # whichever machine cuts it
    laser:
      kerf: 0.15
      power: 85           # the laser's own
    cnc:
      diameter: 3
      depth: 2

**Each machine takes only the keys it reads.** A laser has no ``diameter:`` --
it has no cutter, and ``kerf:`` is what it removes -- and no ``depth:`` or
``safe_z:``, because it cuts through in one pass and never moves in Z. A drill
has no ``depth:`` (how deep each hole goes is the geometry's to say), no
``feed:`` and no ``operation:``. Writing one of those inside that machine's own
subsection is refused with a sentence naming what it does take; writing it in
the shared scope is perfectly legal and simply not read by a machine that has no
use for it.

That distinction is the one a single flat list could not draw. ``tool:`` used to
be one key meaning three things, and a cutter diameter written on a laser-cut
part was a value silently ignored. It is ``diameter:`` now, it lives beside the
machine it belongs to, and on a laser it is an error.

Those are the keys that describe the **cut**. A file type's other parameters
describe the **file** -- ``//builtin/cam``'s ``units``, ``precision``,
``tolerance`` and ``comments`` -- and are set here or by a package rather than by
an object. The line is not tidiness: an object's section is checked against a
list, a list can only hold what PartCAD knows the name of, and PartCAD cannot
know the parameters of an implementation somebody else writes. So a package sets
those for its objects, and the closed set is what buys the error message.

**One key is neither: what a printer's route lays besides the part.**
``maxOverhangArea`` is how much of a print, in mm², may hang over air past what
its material holds up and still be printed by the routes this implementation
writes. It is a statement about the implementation, not a parameter of it: it
is never handed to the script, and the ``printability`` check reads it from the
package whose script writes the part's route and from no other layer.
``//builtin/cam``'s ``gcode`` states ``0``, because it lays no support -- no
brim, no raft -- and a package that re-tunes it cannot change that, any more
than it can make it lay support. An implementation that does lay support (a
slicer's) states how much it carries, ``.inf`` where that is whatever needs it:

.. code-block:: yaml

  cam:
    gcode:
      path: slice.py
      extension: gcode
      maxOverhangArea: .inf    # it lays support wherever a print needs it

One that states nothing leaves the overhangs of the parts it prints unjudged:
``printability`` fails them, naming the key, until the implementation states it
or each part states its own (``qual: topology: printability: maxOverhangArea``),
as it fails a part whose printer does not state the line it lays.

.. _cam-proxy:

A slicer of your own that is mostly somebody else's
---------------------------------------------------

A route implementation may hand its requests on to another package's with
``proxy:``, and do only what that one does not: say in its terms what your
machine needs, and finish the program that comes back.

.. code-block:: yaml

  cam:
    desktop-slicer:
      path: slicer.py
      proxy: //pub/feature/cam/prusaslicer:gcode   # <package>:<file type>

The script finds a function ``proxy(path, request)`` beside its ``path`` and its
``request``. It runs the implementation named, there and then, and returns its
answer:

.. code-block:: python

  def process(path, request):
      result = proxy(path, {**request, "infillPattern": "gyroid"})
      if result["success"]:
          with open(path, "a") as program:
              program.write("; checked by the night shift\n")
      return result

The request it hands on is the script's to change, and its own is left as it was.
Everything that one needs to run -- its ``dockerImage:``, its ``pythonVersion:``
and its requirements -- and what it says of itself -- its ``extension:``, its
``maxOverhangArea:``, its parameters and their defaults -- is this one's as well,
unless this one says otherwise. Its code is part of what a cached route is told
by, as this one's is. It may be a proxy itself; what comes back to where it
started is refused.

A printer that has a slicer of its own names one like this in its
``tool: fff: implementation:`` (see :ref:`tools-slicer`).

**What a slicer's program makes is read off the program.** A slicer answers with a
program and says nothing of what it lays, so for a part that *is* what its printer
makes PartCAD follows the program: every line that feeds filament is a bead, as
wide as what is fed. What the slicer marks as something else than the part -- its
skirt, brim, raft, support and prime tower -- is left out. It takes G-code that is
text, laid in layers, of the one part.

.. _drawing-ports:

Drawing the ports and the interfaces
------------------------------------

A port is a coordinate frame and an interface is a named set of them (see
:ref:`interfaces`), so neither of them is geometry and neither shows up in a
projection. The four projections ``//builtin/render`` implements draw them when
the file type asks:

.. code-block:: yaml

  render:
    svg:
      with_ports: true        # a marker and a name at every port
      with_interfaces: true   # every interface named, and joined to its ports
      with_internals: true    # on an assembly, what is inside it as well
      port_marker_size: 0.1   # the length of a port's +Z arrow ...
      port_label_size: 0.035  # ... and the cap height of the names, as a
                              # fraction of the projection's largest dimension

``pc design render --with-ports``, ``--with-interfaces``, ``--with-all`` and
``--with-internals`` ask for the same things for one invocation (see
:doc:`/cli`); declaring them on a file type asks for them permanently, which is
how a package keeps a drawing of its connections checked in beside the plain
one. The two add up rather than override: a file type declared with
``with_ports: true`` draws them whether or not the option was given.

On an assembly -- or a :ref:`scene <scenes>`, which is built the same way --
what is drawn is what the assembly says its ports are: the ones its ``map:``
externalizes and the ones it declares (see :ref:`assembly-ports`). Hiding the
rest is the point of externalizing anything. ``with_internals`` walks everything
inside it as well and places each child's ports where the assembly put the
child, so a connection that went wrong is visible as two frames that should have
met and did not.

The two flags reach every ``render:`` file type, this package's own and
another's alike, along with the ports themselves; what an implementation makes
of them is its own business, and one that ignores them draws nothing extra.
Nothing at all is collected for a file type that asks for neither -- and never
for an ``export:`` type, which is a file of geometry rather than a picture.

``examples/feature_interface`` declares four such drawings: two of a part and
two of the assembly it belongs to, each naming ``render_svg.py`` in
``//builtin/render`` as its implementation, in the manner of `Using another
package's implementation`_.

.. _shaded-pictures:

Pictures: lines or shaded
-------------------------

A ``png`` or a ``jpeg`` is drawn in one of two styles, which its ``style`` field
picks and ``pc design render --style`` picks for one run:

``lines``, the default
  The SVG projection, rasterized: the visible edges of the object, each in the
  colour of its part. What every picture under ``examples/`` is.

``shaded``
  The object lit and in perspective, the way the Digital Thread's 3D view draws
  it: its camera, its light rig, its material, each part in its colour over the
  ``background``. It is the very picture every frame of a video is (see
  `Videos`_), drawn by the same code from the same fields, so any frame of a
  video can be had as a picture of its own.

.. code-block:: shell

  pc design render -t png --style shaded bracket                          # 512x512, on white
  pc design render -t png --style shaded --size square --background '#1F1F1F' bracket
  pc design render -t png --style shaded --view front --turn 0,0,30 bracket

``size`` is ``<width>x<height>`` -- ``512x512`` by default -- or a name a video
takes too (``square``, ``reels``, ``1080p``, ...); ``width`` and ``height`` each
override a side of it. A drawing of lines is fitted into it and keeps its own
proportions; a shaded picture is exactly that size. ``background`` is white for
both, unless -- for a shaded picture only -- a scene states one or the PartCAD
configuration's ``look: background`` says one (see :ref:`scenes-look`).

``margin`` is how much of the picture is left empty on each side of the object:
``0.075`` -- 7.5% on each side, so that the object spans 85% of the picture. That
is what places that publish pictures of products hold them to: `Google Merchant
Center <https://support.google.com/merchants/answer/6183479>`_ recommends that
the product take up 75% to 90% of the image, and Amazon asks for its main image
to fill 85% or more of the frame. A drawing of lines is padded alike on every
side. A shaded picture is framed on the sphere around the object's box, on the
picture's narrower side -- the framing 3D viewers use for a thumbnail, because
the distance it gives does not depend on how the object is turned -- so no turn
of it, and no frame of a video, leaves the picture.

The rest is a shaded picture's alone:

``perspective``
  The vertical field of view, in degrees: the 3D view's 50 by default. ``0``,
  or ``false``, draws without perspective, framed the same -- what a picture
  measured off, or compared with a drawing, wants.

``zoom``
  Closer than ``margin`` frames the object (above 1), or further (below). The
  3D view frames the same sphere with no margin beyond it, so ``margin: 0`` is
  the object exactly as the 3D view frames it.

``viewport_origin``, ``viewport_up``
  Unset, the 3D view's: from the front right, a little above, whatever kind of
  shape it is -- not the corner a drawing of lines is looked at from. ``--view``
  and ``--turn`` aim it as they aim any projection.

``lighting``
  What lights it, written as a scene's ``lighting:`` is: ``studio`` (how
  strongly PartCAD's own lights light it, 1 as the 3D view does and 0 off),
  ``ambient`` (light from everywhere alike, as a colour) and ``lights`` of its
  own, each ``directional``, ``point`` or ``spot`` in its colour (see
  :ref:`scenes-look`). It stands over a scene's own lighting and over the
  configuration's ``look: lighting``, field by field. Unset, the picture is lit as
  the 3D view lights what it shows, so the two look alike:

  .. code-block:: yaml

    render:
      png:
        style: shaded
        lighting:
          studio: 0.6
          ambient: "#303030"
          lights:
            - type: directional
              direction: [-1, 1, -2]
              color: "#FFF4E0"

``antialias`` and ``line_weight``
  How many samples each way a pixel is the mean of (2; 1 is about four times as
  fast and has harder edges), and how wide a line that bounds no face is: so
  many pixels in a picture 512 across, and as much wider as a larger one is.

Drawing shaded adds nothing to the sandbox: it is numpy, which build123d brings
with it, and OCP, which every projection uses already. ``reproducible`` decides
nothing for it -- it is the same pixels every time on one machine, and on
another as the same as the tessellation OCCT makes there.

.. _videos:

Videos
------

``//builtin/render`` writes a video of an object turning, as the Digital
Thread's 3D view shows it with *Animate* ticked: every frame is a shaded picture
(see `Pictures: lines or shaded`_) over the editor's background, ``#1F1F1F`` --
unless a scene, the file type's ``background`` or the PartCAD configuration's
``look: background`` says another -- and lit as that picture is. It
turns about its middle, at thirty degrees a second about the vertical unless told
otherwise -- one turn every twelve seconds, which is how long a video is by
default -- and is encoded by `GStreamer <https://gstreamer.freedesktop.org/>`_
into whichever container the file type names:

========  ======================================  ==========================
Type      What it is                              Container
========  ======================================  ==========================
``mp4``   H.264 (or H.265), AAC sound             MP4 -- what every social
                                                  network takes
``m4v``   The same, under Apple's extension       MP4
``mov``   H.264 (or H.265, Motion JPEG), AAC      QuickTime
``qt``    The same, under QuickTime's old one     QuickTime
``mkv``   H.264, H.265, VP9, VP8 or Theora        Matroska
``webm``  VP9 (or VP8), Opus or Vorbis sound      WebM -- what a web page plays
``avi``   H.264, Motion JPEG or MPEG-4, MP3       AVI
``wmv``   Windows Media Video, no sound           ASF
``asf``   The same, under ASF's own extension     ASF
``ogv``   Theora, Vorbis or Opus sound            Ogg
========  ======================================  ==========================

``codec`` (``--codec``) picks among the codecs a container carries -- ``vp8`` in a
``webm``, ``h265`` in an ``mp4`` -- and a type asked one its container does not
carry is refused, naming those it does. Unset, a type writes the first it lists,
which is what a file saved to be played elsewhere is written in; the Digital
Thread asks ``vp8`` of every WebM it plays, a run's and an analysis's included,
because its player plays VP8 and, in some builds, no VP9.

None of them is written by a bare ``pc design render``, which writes what a package
declares; a package declares one, or a command names it:

.. code-block:: shell

  pc design render -t mp4 bracket                        # a Reel of the bracket turning
  pc design render -t webm --size landscape bracket      # 1920x1080, for a web page
  pc design render -t mp4 --speed 10,0,45 --duration 8 bracket
  pc design render -t mp4 --append --speed 90 bracket      # carry on the turn, faster

Every option is a field of the file type, so a package says it once:

.. code-block:: yaml

  render:
    mp4:
      size: reels                 # 1080x1920, the default
      fps: 30
      speed: [0, 0, 30]           # degrees a second about X, Y and Z
      duration: 12                # seconds; one turn of the fastest axis by default
      preset: medium              # ultrafast ... veryslow: encoding time against size
      quality: 65                 # 0-100; CRF 18 for H.264
      background: "#1F1F1F"
      fade_in: 0.5
      fade_out: 0.5
      text:
        - text: Bracket, rev C
          position: top
        - text: Machined from 6061
          start: 2
          end: 6
      logo: { path: images/logo.png, position: top-right, width: 0.2 }
      audio: { path: media/theme.mp3, start: 30, fade_out: 1 }
      title: Bracket, rev C

``pc design render`` sets ``size``, ``background``, ``fps``, ``duration``, ``speed``,
``append``, ``preset`` and ``quality`` for one run (``--size``, ``--fps``, ...),
on top of the package's and the object's, as ``--view`` and ``--turn`` do for
where the object is looked at from -- which a video takes too, and starts its
turn from. The fields of the picture each frame is -- ``margin``,
``perspective``, ``zoom``, ``antialias``, ``line_weight`` -- are a picture's. The full list, with what each
defaults to, is the comment above the video file types in ``//builtin/render``'s
``partcad.yaml``.

Any frame is a picture ``pc design render -t png`` draws: frame *k* is the one with the
video's fields and ``turn`` grown by ``speed`` × *k* / ``fps``. A video's result
says what to ask for -- under ``video.picture``, the fields of its first frame
-- so the frame two seconds into a turn at the default speed is::

    pc design render -t png --style shaded --size reels --background '#1F1F1F' --turn 0,0,60 bracket

What the video lays over its frames is its own: the text, the logo, the fades
and the filters.

``size``
  Where the video is going. ``reels`` -- 1080 by 1920, 9:16, full screen on a
  phone: Instagram Reels and Stories, YouTube Shorts, TikTok -- is the default,
  and ``shorts``, ``tiktok``, ``story`` and ``vertical`` are other names for it.
  ``portrait`` is the 4:5 a photo feed shows in line (1080 by 1350), ``square``
  1080 by 1080, ``pinterest`` 2:3, ``landscape`` or ``youtube`` 1920 by 1080; the
  broadcast names ``720p``, ``1080p``, ``1440p`` and ``4k``, and ``4:3``,
  ``21:9``, ``vertical-720p`` and ``vertical-4k``, are there too, and so is any
  ``<width>x<height>``.

``speed`` and ``turn``
  How fast the object turns about each of X, Y and Z, in degrees a second, and
  where it starts -- the ``turn`` every projection takes. Each axis turns at its
  own speed, so ``[0, 0, 30]`` is a turntable and ``[20, 0, 45]`` tumbles.

``preset`` and ``quality``
  The trade between how long encoding takes and how small the file comes out,
  in x264's names, which every encoder is told the nearest equivalent of; and
  how much of the picture survives the encoder. For H.264 and H.265 the quality
  is a CRF of 51 × (100 − quality) / 100, so the default 65 is CRF 18 -- visually
  lossless, which is what a video uploaded somewhere that encodes it again
  should be. ``bitrate``, in kbit/s, asks for a bitrate instead.

``append``
  Adds to the video already at the output path instead of writing it again.
  A video keeps where its turn stopped in one of its container's tags, and the
  part appended to it starts from there, so an object rendered in several runs --
  after each change to it, or at another speed, with other text -- plays as one
  turn. The text, the logo, the fades and the sound of the run are on its own
  part alone. An ``ogv`` keeps it as Vorbis comments, the key-value pairs every
  Ogg stream carries: ``PARTCAD_VIDEO=1``, ``PARTCAD_ANGLES=<x>,<y>,<z>``,
  ``PARTCAD_FRAMES`` and ``PARTCAD_FPS``, beside its ``TITLE``. A video that says
  nothing about its turn (one PartCAD did not write) is appended to from
  ``turn``, and a video of another size is fitted into the new one's frame,
  with bars.

``text``, ``logo``, ``audio`` and ``filters``
  What makes a recording a post. ``text`` is one or several texts over the
  picture, each shown throughout or between ``start`` and ``end``, at a
  ``position``, ``size``, ``font`` and ``color`` of its own, outlined and
  optionally shadowed or boxed. ``logo`` is an image in a corner. ``audio`` is an
  extract of a soundtrack -- anything GStreamer can play, from ``start`` seconds
  in, cut to the length of the video, faded and set to a ``volume``, and
  ``loop``-ed to fill a video longer than what is left of it. ``filters`` are
  GStreamer video filters the frames go through (``videobalance
  saturation=1.3``). A relative path is read from the package of the object.
  A sandbox that exchanges files rather than sharing them -- ``remote``, or
  ``docker`` with ``useDockerRemote`` -- is sent that package along with the
  render whenever ``logo`` or ``audio`` names a file in it, and nothing else of
  it.

  Which fields those are is the file type's to declare, as ``packageFiles``: a
  list of the fields that name files of the object's package -- each a path, a
  map with a ``path``, or a list of either. The video file types declare
  ``[logo, audio]``, and an implementation of a package's own that reads such a
  file declares its own. No other field sends the package, whatever it says: a
  line of ``text`` that is the name of a file is a line of text.

.. _video-encoders:

Where GStreamer comes from
^^^^^^^^^^^^^^^^^^^^^^^^^^

GStreamer is not something pip can install, so each video file type names
PartCAD's GStreamer image as its ``dockerImage`` (see `Bringing dependencies pip
cannot install`_): ``partcad-container-python`` with GStreamer in it, published
beside the plain one for the interpreter ``//builtin/render`` runs in. A machine
rendering in the ``docker`` sandbox -- the default wherever Docker runs --
renders its videos there and needs nothing else, and so does one rendering in a
``remote`` sandbox, whose service runs the image. Anywhere else it is the
machine's own ``gst-launch-1.0``: on the ``PATH``, where GStreamer's installers
put it on macOS and Windows, or wherever ``PC_GSTREAMER`` says, with the
``good``, ``bad``, ``ugly`` and ``libav`` plugins and the Pango text overlay. On
Debian and Ubuntu that is::

    apt install gstreamer1.0-tools gstreamer1.0-plugins-base-apps \
      gstreamer1.0-plugins-good gstreamer1.0-plugins-bad \
      gstreamer1.0-plugins-ugly gstreamer1.0-libav gstreamer1.0-x

**A machine with no GStreamer encodes with FFmpeg** -- the ``ffmpeg`` of the
``imageio-ffmpeg`` wheel, which the sandbox installs with pip, or one
``PC_FFMPEG`` names or the ``PATH`` holds. It is handed the same frames with the
same ``preset`` and ``quality`` and writes the same ten containers, so a video,
a recording trimmed by ``pc qual sim render`` and a frame read back from one need
neither GStreamer nor Docker. What it does not do is what GStreamer adds on the
way -- ``text``, a ``logo``, ``filters`` and an ``audio`` soundtrack: a video
asking for any of them on a machine with FFmpeg alone is refused, naming it,
rather than written without it. ``PC_VIDEO_ENCODER`` (``gstreamer`` or
``ffmpeg``) picks one where both are there.

A machine with neither is told so before anything is drawn, and ``pc
healthcheck`` says the same ahead of time (``GStreamer``).

What it costs
^^^^^^^^^^^^^

Every frame is drawn on the CPU, in the sandbox, as a shaded picture is: a part
takes a fraction of a second a frame at the default size, so a twelve-second Reel
is a minute or two on four cores. ``antialias: 1`` -- which draws each frame once rather than at
twice its size each way -- is about four times faster and has harder edges;
``threads`` is how many frames are drawn at once, one per core up to four. The
encoder's ``preset`` trades the other half.

A video is cached like any other file, keyed on the object and every field --
except one that reads a file: a soundtrack, a logo, or the video it is appended
to. What those hold is not in the question the cache keys on, so such a video is
made afresh every time. ``reproducible`` decides nothing for a video: a
container is stamped with the time it is written.
