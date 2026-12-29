.. _cmf:

###
CMF
###

CMF is the colour, the material and the finish an item is made in. PartCAD keeps all three as **CMF declarations** of
the packages that use them, and an item names the ones it is made in. What CMF means for a design, and where an item's
comes from, is :doc:`/digital_thread/lifecycle/design_cmf`; this page is the configuration reference.

.. _cmf-declarations:

=================
CMF declarations
=================

A package declares colours under ``colors:``, materials under ``materials:`` and finishes under ``finishes:``. Each is
addressed as ``<package>:<name>`` -- or ``:<name>``, or just ``<name>``, for one of the package that writes the
reference -- and each kind has a namespace of its own, so a colour and a material may share a name.
``pc info <reference>`` shows a declaration -- every one of the three kinds that has the name, where no object of the
package does -- and ``--color``, ``-m``/``--material`` or ``--finish`` says which one is meant (see :ref:`pc-info`).

All three take the same fields:

.. code-block:: yaml

  colors:            # or materials:, or finishes:
    <name>:
      desc: <(optional) what it is>
      url: <(optional) where to read about it>
      display: <(optional) how to draw it - a hint, see below>
      manufacturable: <(optional) false if this is only a picture; true by default>
      ids:           # (optional) what other systems call it
        <system>: <identifier>
      aliases: <(optional) other names of it in this package, one or a list>
      parameters:    # (optional) see "Parametric declarations"
        <name>: ...
      type: <(optional) alias|enrich, with a source - see "Aliases" and "Enriches">
      source: <(alias and enrich only) the declaration it is made from>
      with:          # (enrich only) the values of the source's parameters
        <name>: <value>

**A display is a hint; a declaration is a claim.** ``display`` is only how to draw the thing. A declaration with
``manufacturable: true`` -- the default -- claims that what it declares can be sourced or made as declared, and that
claim is what :ref:`manufacturability <cmf-manufacturability>` counts. A colour that is only a picture says
``manufacturable: false``, and an item made in it is not manufacturable.

**Colours.** ``display`` is any CSS colour -- ``"#C91A09"``, ``"#C91A0980"``, ``"rgb(201 26 9)"``, ``"hsl(4 91% 41%)"``,
``"oklch(52% 0.19 33)"``, ``"color(display-p3 0.8 0.1 0.05)"``, ``"firebrick"`` -- or the reference of another colour,
whose display it takes. Every one is read as the sRGB colour CSS Colour Level 4 defines for it; a colour outside sRGB is
clipped. Quote a value that starts with ``#``: unquoted, YAML reads it as a comment. The short form is the display:

.. code-block:: yaml

  colors:
    signal-red:
      desc: Acme's signal red, as sold in the 2026 catalogue
      display: "#C91A09"
      ids: {acme: "SR-200"}
    accent: "#2F6FB0"          # the short form: a display and nothing else

**Materials** add the facts of a substance (see :ref:`materials`) and two of their own: ``display``, the look of the
substance as it comes, and ``color``, the colour declaration it claims for its natural surface. A part made of it that
states no colour is that colour, and counts as specified:

.. code-block:: yaml

  colors:
    natural-aluminium:
      display: "#A8A9AD"
  materials:
    al-6061-t6:
      full: Aluminium 6061-T6
      density: 2700
      color: :natural-aluminium

**Finishes** name a process and a surface specification through ``ids`` -- ``{vdi3400: "27"}``, ``{spi: "B-2"}``,
``{moldtech: "MT-11010"}`` -- and may give a 3D view three hints, from 0 to 1 -- how rough and how metallic the surface
looks, and how strong its specular reflection is (see :ref:`cmf-light`):

.. code-block:: yaml

  finishes:
    satin:
      desc: Satin, VDI 3400 Ref 27
      ids: {vdi3400: "27"}
      display: {roughness: 0.6, metallic: 0}
    velvet:
      display: {roughness: 1, specular: 0}     # reflects nothing: no highlight, no room
    anodised-black: Black anodised, MIL-A-8625 Type II, Class 2    # the short form: a description

A part that states no finish is **as produced**; nothing has to be declared for it.

.. _cmf-friction:

How a surface grips
===================

Friction belongs to a surface, and a surface is a material with a finish. Planed timber slides at 0.17 and sawn timber
grips at 0.23. Both slide more easily along the grain than across it. So the figures belong to the pair. **The
package that introduces a material lists them**, under the material's ``friction:``, for every finish it can be given.
Each entry has two coefficients: ``along`` the surface's lay (the grain of timber, the tool marks of a machined
surface) and ``across`` it:

.. code-block:: yaml

  materials:
    douglas-fir-larch:
      mu: 0.17                                    # a surface in any finish not listed below
      friction:
        ":planed": {along: 0.17, across: 0.20}    # EN 1995-2, dry
        ":sawn": {along: 0.23, across: 0.30}
        ":sanded;grit=220": {along: 0.15, across: 0.18}   # this instance alone
        ":sanded": {along: 0.17, across: 0.20}    # every other grit
  finishes:
    planed:
      display: {roughness: 0.55, metallic: 0}
      parameters:
        direction: {type: float, default: 0}      # where the lay runs on a face
    sanded:
      parameters:
        grit: {type: int, default: 120}
        direction: {type: float, default: 0}

A finish names its own package's or another's (``<package>:<name>``), and may name parameter values: of the entries
for a face's finish, the one naming the most of the face's own values wins. An unstated value counts as its default.
A part as a whole grips with the lower of the two figures for the finish it is given; a simulation that can do
better gives each face its own figures (see :ref:`sim-engines`).

A finish says where its lay runs on a face with a ``direction`` parameter, an angle in degrees measured on the face:

* **Zero** is the part's +Z laid on the face, or its +X where +Z is the face's normal.
* **The angle turns counter-clockwise**, looking at the face from outside.
* **A lay is a line, not an arrow**, so 0 and 180 are the same lay.

So the grain of a board running along +Y is at 90 on every face along the board. A script giving its faces finishes
works the angle out with the ``lay`` module PartCAD puts beside it in the sandbox (``lay.angle(normal, along)``). A
surface with no lay -- end grain, a glaze -- takes a finish with no ``direction`` and grips with its lower figure
every way.

.. _cmf-textures:

Textures
========

A colour may be drawn with an image instead of a plain colour: wood grain, a fabric, a brushed or printed surface. That
is its ``display`` in the long form, a mapping that names a PNG or a JPEG in the package:

.. code-block:: yaml

  colors:
    walnut:
      desc: Walnut veneer, as Acme supplies it
      ids: {acme: "WV-12"}
      display:
        image: textures/walnut.jpg   # a PNG or a JPEG, relative to this partcad.yaml
        size: 300                    # (optional) mm one copy of the image covers across; or [width, height]
        color: "#5C3A21"             # (optional) what it is drawn as where an image cannot be

A texture is how the colour is drawn, and nothing more: like any display it is a hint, and whether the colour is a
claim is still its ``manufacturable``. A part is drawn with it by naming the colour, as for any other:
``color: :walnut``. Another colour whose ``display`` names this one is drawn with the same image.

``size`` is how much of a surface one copy of the image covers, in millimetres: a number is its width, its height
following the image's proportions, and ``[width, height]`` sets both. Unset, an image covers 100 mm across. A surface
is covered with copies of the image side by side, laid on each face as on the side of a box around the part: seen from
the axis the face looks along most, upright (its top towards +Z, or towards +Y on a face looking up or down), not
mirrored, and starting from the part's origin. So a face keeps its texture wherever the part is placed, and two faces
meeting at an edge carry one image across it. A curved face shows a seam where it turns from one side of that box to
another.

``color`` is what the colour is drawn as wherever an image cannot be: the lines of a drawing, a swatch, ``pc list``.
Unset, it is the mean colour of the image. The image is drawn opaque; ``color`` with an alpha (``"#5C3A2180"``) makes
the textured surface see-through.

Where it is drawn:

* ``pc design render`` of a PNG or a JPEG with ``style: shaded``, and every frame of a video, draw it.
* The IDE's *Digital Thread*, in its *Design > 3D* view, draws it; the CMF tab shows the image beside the colour.
* A drawing of lines -- SVG, DXF, and a PNG or a JPEG in the default ``style: lines`` -- draws the faces' edges in
  ``color``.
* ``pc design export`` writes ``color`` where a file holds a colour, and the image where a file holds one -- an OBJ, a glTF
  and a 3MF, laid as it is drawn (see :ref:`cmf-exports`).

A one-sided shape -- a wall (see :ref:`walls`) -- in such a colour is laid with the image on its front, and is still
not there from behind.

The image is part of every part drawn with it: it travels inside the part's geometry, to the sandbox that renders it
and into the glTF the IDE is sent, so keep it to what a surface needs -- a few hundred kilobytes, a thousand or two
pixels a side. An image larger than 16 MB, outside the package, or neither a PNG nor a JPEG is reported against the
colour, which is then drawn in no colour at all.

Colour standards are not shipped with PartCAD. A package that works to one declares the colours it uses, the way a
vendor declares its own. The one colour PartCAD ships is ``//builtin/color:rgba``, below.

.. _cmf-texture-coordinates:

An image the file lays itself
-----------------------------

A file a part is read from may bring an image of its own and say where on it each corner of each face is: an OBJ's
``map_Kd`` with its texture coordinates (``vt``), a glTF's ``baseColorTexture`` with its ``TEXCOORD_0``, a 3MF's
``<m:texture2d>`` with the ``<m:tex2coord>`` of a ``<m:texture2dgroup>`` each triangle names. Such an image
is a texture atlas, a decal, a label -- made for that model, and meaningful only where its maker put it -- so it is
laid as the file lays it, not by the box: every point of a face is where the file's own polygon puts it on the image.
Three corners lay a face by the one flat map they say, which is exact for a triangle and for a flat polygon its file
lays flat; four lay a quad as the four-cornered patch through them, which is also how an ``obj`` part makes a quad that
is not flat its face. A flat polygon of more corners, or a concave quad, that the file lays with a perspective is cut
into triangles, each laid by its own. Texture coordinates that name nothing the file defines leave the face laid by
the box, and an image that cannot be read leaves the faces in their colour: neither is a reason not to read the part. A face of such a material that the file gives no coordinates is laid by the box, at the 100 mm an
image covers unless stated.

Nothing has to be declared for it: the image is drawn wherever images are drawn (above), as the colour named after
the file's material -- in its mean colour where an image cannot be, with the opacity the file says. It is multiplied
by the colour the file states beside it (``Kd``, ``baseColorFactor``), as those formats say, in the IDE, in a shaded
picture and in that mean colour alike, and every export that writes the image writes that colour under it. A material
library Blender wrote (a ``# Blender`` comment at its top) is the exception, read as Blender reads it: Blender writes
the base colour an image is linked over as ``Kd`` -- a grey 0.8 whatever the image -- and ignores it when it reads one
back. A package that claims the material's name for a colour of its own (``ids: {obj: <name>}``) draws it as
that colour says instead -- with that colour's image, laid by the box -- since claiming a name is saying what it is.

Where each face is on the image travels with the part: wherever ``offset`` or ``scale`` moves it, through a STEP file
PartCAD writes and reads back (``partcad.cmf``, which carries the file's image too), and into the OBJ, glTF and 3MF
exports, which lay it the same way.

A material's other images are laid with its colour's, where the file lays them by the same texture coordinates (one
laid by others is not read, and the part says so); a material with some of them and no colour image is laid by
theirs, and drawn in its colour. They are a glTF material's normal, occlusion, emissive and metallic-roughness
textures, and an OBJ material's ``norm`` (or, in a library Blender wrote, its ``map_Bump``, as Blender reads it),
``map_Ke``, and ``map_Pr`` and ``map_Pm`` where they are the green and blue channels of one file (``-imfchan g``,
``-imfchan b``), which is how glTF packs the two. The IDE's 3D view and a shaded ``pc design render`` draw each of them as
glTF says: the normal map bends the surface point by point, the occlusion image dims the light from everywhere (not
the lamps'), the emissive one multiplies the face's ``emission``, and the metallic-roughness image's green and blue
scale the roughness and the metalness its finish says -- a face with no finish has none for it to scale. They travel
through STEP and into the glTF, OBJ and 3MF exports -- all but the occlusion image into an OBJ, whose material library
has no place for one. A 3MF says the metallic-roughness image as the Materials and Properties Extension does, as its
two channels in two grey images, and keeps the other three, which that extension has no place for, in a part of the
package only PartCAD reads (see :ref:`cmf-exports`).

.. _cmf-light:

Light
=====

A surface is lit by more than its colour, its roughness and its metalness. Four more values say the rest, each in the
declaration it belongs to, and each optional: a package that says none of them is drawn exactly as before.

.. code-block:: yaml

  colors:
    led-green:
      display: {color: "#30FF40", emission: 2}          # glows in its own colour, at a strength of 2
    trans-red:
      display: {color: "#C91A09", transmission: 0.8}    # a clear, tinted colour
  materials:
    pc:
      full: Polycarbonate
      ior: 1.586            # its refractive index, from 1
      transmission: 0.89    # how much light it lets through as it comes, from 0 to 1
  finishes:
    gloss:
      display: {roughness: 0.05, specular: 1}

``specular`` (a finish's ``display``)
  How strong the specular reflection is of what is no metal of the surface, from 0 to 1: 0 reflects nothing, 1 -- the
  default -- is what the index makes it. A coat or a polish changes it and the substance does not, so it is a finish's.

``ior`` (a material)
  The substance's refractive index, from 1 -- 1.5 when unset, which is glass and most plastics; 1.33 is water, 2.4
  diamond. With the specular strength it makes how much light the surface reflects head on, ``((n - 1) / (n + 1))²``
  times the specular strength: 4% at the defaults, which is what every surface was drawn with before. A metal has
  none, since its reflection is its colour; leave it out.

``transmission`` (a material, and a colour's long-form ``display``)
  How much of the light the surface does not reflect goes through it rather than into it, from 0 to 1: what is behind
  it shows through, tinted by its colour. A metal lets nothing through, whatever is said.

``emission`` (a colour's long-form ``display``)
  The light the surface gives off, added to what it reflects: a strength from 0 (0 is none), in the colour itself, or
  a CSS colour, which it glows in at a strength of 1.

Which of them a face is drawn with follows from what its part says:

* **The index is always the material's.** A colour cannot change what a substance refracts.
* **A colour a part states is a pigment.** It hides what the material lets through: a part of ``material: :pc`` with
  ``color: :red`` is opaque red, unless the colour says a ``transmission`` itself, as ``:trans-red`` does.
* **A part that states no colour is drawn as its material comes**: in the colour the material claims and with what
  that colour says, letting through what the material does where the colour says nothing of it. A part of
  ``material: :pc`` alone is clear.
* **The specular strength is the finish's**, and the **emission is the colour's** -- a material glows only as the
  colour it claims does.

A material's ``ior`` and ``transmission`` are numbers like its density (see :ref:`cmf-parametric`): they may be
expressions of its parameters, and an ``ior`` below 1 or a ``transmission`` outside 0 to 1 refuses the material.

Where it is drawn and written:

* ``pc design render`` of a PNG or a JPEG with ``style: shaded``, and every frame of a video, light a face by all four, and
  show what is behind a face that lets light through, tinted by it.
* The IDE's *Digital Thread*, in its *Design > 3D* view, does the same on every renderer -- WebGL, WebGPU and the
  canvas painter. Below 100% on the *Opacity* slider a face is drawn plain, without its glow and without what it lets
  through. The CMF tab says what each set and each declaration says of it.
* ``pc list`` and ``pc info`` say it: ``pc list materials`` shows ``pc`` as ``- (ior 1.586, transmission 0.89)``, its
  display (none) and then how it is lit.
* ``pc design export`` to glTF writes glTF's own forms -- ``emissiveFactor``, ``KHR_materials_emissive_strength``,
  ``KHR_materials_ior``, ``KHR_materials_specular``, ``KHR_materials_transmission`` -- and a ``gltf`` part reads them
  back (see :ref:`cmf-exports`). STEP carries them in ``partcad.cmf``, and OBJ in its Phong model. A 3MF says what
  its display properties can -- a translucent set's index, a reflectance head on -- and keeps the rest in a part of
  the package only PartCAD reads, so a ``pc design export`` to 3MF read back by PartCAD is lit as it was.

A face that lets light through is drawn as a blend, not a refraction: what is behind it is seen tinted and dimmed, not
bent.

Aliases
=======

A declaration may be another name for one elsewhere -- in its own package or another -- which is how a package of
models gives a vendor's colours short names of its own:

.. code-block:: yaml

  colors:
    stone:
      type: alias
      source: "//pub/universe/lego:Medium Stone Grey"

``aliases:`` gives a declaration other names in its own package instead. Either way a reference through an alias is the
declaration it names: an item made in ``:stone`` is the same item as one made in
``//pub/universe/lego:Medium Stone Grey``.

Enriches
========

An alias *is* the declaration it names. An **enrich** is a declaration of its own, made from another one: it takes
every field of the declaration it names, and says what is different about it. It is how a catalogue names one grade of
a parametric material, and how a package reuses another package's values under names and ids of its own:

.. code-block:: yaml

  materials:
    al-6061-t6:
      type: enrich
      source: ":al-6061"             # any reference, in any package; an alias is followed to what it names
      with: {temper: T6}             # values for the source's parameters
      desc: Aluminium 6061 in the T6 temper   # its own fields win over the source's

What it takes is the source *instance* -- ``:al-6061;temper=T6`` here, its fields rendered with those values -- with
everything but the six keys that are not about the substance: ``type``, ``source``, ``with`` and ``parameters``, which
make the source a reference or a template, and ``aliases`` and ``ids``, which are names of the source. An id says what
another system calls *one* declaration, so a converter reading a STEP file's or LDraw's names finds one declaration
under it and not two; an enrich states the ids it answers to itself. A reference among what it takes -- a material's
``color``, a ``display`` that names a colour -- is made absolute against the source's package, so it goes on naming
what it named there, and an image a colour is drawn with is read from the source's package too.

**Its name is its own.** An item made of ``:al-6061-t6`` is made of ``//<its package>:al-6061-t6``, not of
``:al-6061;temper=T6``, so a catalogue can rework how a grade is computed without renaming what its users already
name. That is the difference to choose by: write an alias for another *name* of the same declaration, and an enrich
for a declaration that is to stay one under its own name. ``pc info`` and the IDE's CMF tab say what an enrich is made
from (``Enriches: //pub/...:al-6061;temper=T6``).

An enrich is made when it is first named rather than as its package loads, since its source may be in a package
nothing else loads. An enrich of an enrich works, and a chain of them that leads back to itself is reported, naming
every link of it, rather than resolved.

.. _cmf-parametric:

Parametric declarations
=======================

A declaration may take parameters, which its fields name as ``%<parameter>%`` -- PartCAD's own expression syntax (see
:ref:`expressions`), since ``partcad.yaml`` is rendered as a Jinja2 template before any reference gives a value:

.. code-block:: yaml

  colors:
    rgba:
      parameters:
        color: {type: string, default: "DAA520FF"}
      display: "#%color%"
      manufacturable: false

``//builtin/color:rgba;color=C91A09FF`` is that declaration, shipped with PartCAD: the quick way to draw something in
a colour without claiming anything, and what PartCAD reads a hex or CSS colour as. A parametric declaration named
without values is its defaults, under its plain name: ``//builtin/color:rgba`` is goldenrod. Its second parameter,
``name``, keeps what a part's source called the colour where nothing in scope claims that name -- an OBJ's or a glTF's
material, ``//builtin/color:rgba;color=CC1A0AFF,name=red_paint`` -- so that an export can call it that again; it changes
nothing about what the colour is.

**A field may be computed.** A field that is nothing but an expression is the value it comes to, a number staying a
number -- which is what lets a material state its grades by what they are made of rather than one by one. The
functions an expression has for that work a value out of a table of the values somebody measured
(``interpolate``, ``pick``, ``interpolate_color``; see :ref:`expressions` for all of them), which is what a catalogue
should prefer to a formula nobody measured:

.. code-block:: yaml

  colors:
    brass:
      parameters:
        zinc: {type: float, default: 0.3, min: 0.05, max: 0.4, desc: "zinc, mass fraction"}
      display: "%interpolate_color(zinc, [0.05, 0.4], ['#B87333', '#E1C16E'])%"
  materials:
    abs:
      parameters:
        butadiene: {type: float, default: 0.2, min: 0.15, max: 0.25, desc: "butadiene, mass fraction"}
      density: "%interpolate(butadiene, [0.15, 0.25], [1050, 1040])%"   # a line between two measured grades
    al-6061:
      parameters:
        temper: {type: string, default: T6, enum: [O, T4, T6]}
      yieldStrength: "%pick(temper, ['O', 'T4', 'T6'], [55e6, 145e6, 276e6])%"   # typical, per temper

A material's numbers -- ``density``, ``viscosity``, ``youngsModulus``, ``poissonsRatio``, ``yieldStrength``,
``thermalConductivity``, ``specificHeat``, ``thermalExpansion``, ``glassTransition``, ``mu``, ``ior``,
``transmission`` and the two under ``fff:`` -- may be expressions, and what each comes to is held to
the range a number written out has to lie in (a density above 0, a Poisson's ratio from 0 to below 0.5, an index from
1, a transmission from 0 to 1, an overhang angle from 0 to below 90). An instance whose number falls
outside it, or is not a number at all -- an expression that cannot be evaluated is left as the text it was written
as -- is refused, naming the field, the value and the instance, rather than weighing anything at it. So give every
numeric parameter the ``min`` and ``max`` its model holds between (see :ref:`parameters`): a reference outside them is
refused before anything is computed, with the bound it broke, and ``pc lint`` reports a default outside them --
and an expression that fails with the defaults, or comes to a number out of its range or to no number at all,
where it is written (see :ref:`expressions`). A
parameter that names a condition rather than numbering it -- a temper, a heat treatment -- lists the conditions in
``enum``, and a reference naming any other is refused the same way: ``al-6061;temper=T7`` is an error, not a
material whose ``pick`` fails. A condition that is numbered -- a bolt's property class -- is a ``float`` that lists
the numbers it may be, ``grade: {type: float, default: 8.8, enum: [8.8, 9.8, 10.9, 12.9]}``, which is the same list
as ``enum: ["8.8", "9.8", "10.9", "12.9"]``.

Write a number with an exponent the way YAML reads it as one, with a point and a sign: ``69.0e+9``. YAML reads
``69e9`` as text: PartCAD still reads such a material at the number the text spells, as it always has, but ``pc lint``
reports it, since the schema asks for a number. Inside an expression either spelling is a number.

**Declarations stack.** An enrich may declare parameters of its own: its fields are rendered with them -- its
``source`` and its ``with:`` values included -- so it can offer the parameters a user thinks in and map them onto the
ones its source is written in:

.. code-block:: yaml

  materials:
    abs-high-impact:
      type: enrich
      source: ":abs"
      parameters:
        izod: {type: float, default: 30, min: 15, max: 45, desc: "notched Izod, kJ/m^2 (ISO 180/1A)"}
      with:
        butadiene: "%round(interpolate(izod, [15, 45], [0.15, 0.25]), 3)%"

``:abs-high-impact`` is the default grade and ``:abs-high-impact;izod=45`` another; each is a declaration of its own,
made from ``:abs;butadiene=0.2`` and ``:abs;butadiene=0.25``. A parameter value is written into the name of the
instance it asks for, so give the values a computed ``with:`` produces a fixed precision (``round``), and the same
composition is one instance however it was reached.

An expression may not reach outside the declaration it is in, so a relation used by many entries of one file -- a
mixture's density from its fractions -- can be written once as a Jinja2 ``{% macro %}`` at the top of the file that
writes the expression text for each of them (see :ref:`templates`).

.. _cmf-names:

Names
=====

A CMF declaration is named as the specification it comes from names it -- ``Medium Stone Grey``,
``PA12, glass filled``, ``6061-T6 (SS)`` -- with no leading or trailing space. Inside a *reference*, the characters a
reference gives a meaning to are written percent-encoded:

==========  ========  ==========  ========
Character   Written   Character   Written
==========  ========  ==========  ========
``:``       ``%3A``   ``%``       ``%25``
``;``       ``%3B``   ``*``       ``%2A``
``,``       ``%2C``   ``?``       ``%3F``
``=``       ``%3D``   ``[``       ``%5B``
``#``       ``%23``   ``]``       ``%5D``
==========  ========  ==========  ========

So the colour declared as ``PA12, glass filled`` is referred to as ``:PA12%2C glass filled``. A name with a space is
quoted on a command line.

.. _cmf-parameters:

==============
CMF parameters
==============

Every part type and every assembly type accepts five parameters, whether or not its declaration mentions them:

``color``, ``material``, ``finish``
  A reference to a declaration of that kind. A colour that is no declaration but a colour (``"#C91A09"``, ``red``) is
  read as the display-only ``//builtin/color:rgba`` of it, with a warning.

``sourceCmf``
  What of the CMF the part's source -- its file, script or OpenSCAD model -- states is kept: ``keep`` (the default)
  keeps it all, and the parameters fill what it leaves unset; ``drop`` keeps none of it, and the parameters are all of
  the part's CMF; a list (``[color]``) keeps all but the components it names.

``cmfConvention``
  The converter that reads the source's CMF, when the source came from a tool other than the type's default.

.. code-block:: yaml

  parts:
    bracket:
      type: step
      path: bracket.step
      parameters:
        material: {type: string, default: //pub/std/manufacturing/material/metal:al-6061-t6}
        color: {type: string, default: ":anodised-black"}

    bracket-red:              # the same bracket, as an item of its own in another colour
      type: enrich
      source: :bracket
      with:
        color: ":signal-red"

A reference names a variant with them too -- ``:bracket;color=:signal-red`` -- and so does an ASSY link's ``params:``.
A variant is an item of its own, with its own line in the bill of materials.

An assembly's colour, material and finish are passed on to its links, each to a link whose ``params:`` do not set it
and whose item does not state it already: ``bracket-red`` linked into a black assembly stays red. A sub-assembly passes
them on in turn. CMF an assembly sets -- its own parameters, a link's ``params:`` -- draws the assembly; it does not
specify the items in it, and the assembly is then manufacturable only if it declares a ``vendor`` and an ``sku`` of its
own. A variant that is to be made or bought as such is declared as a part, as ``bracket-red`` is above, and linked by
name.

.. _cmf-sources:

What a part's source says
=========================

A part's source states CMF of its own, and the CMF parameters fill in what it leaves out (``sourceCmf`` says whether
they replace it instead):

``step`` and ``kicad``
  The colours a STEP file puts on its faces, solids and products, and the materials on its products, read through
  OpenCASCADE's XCAF reader. The geometry is what it was before.

``iges``
  The colours an IGES file puts on its entities, read through the IGES side of the same XCAF reader and in STEP's
  terms, which the package's ``cmfConvention`` converts as it does a STEP part's. A face sewn into a solid (see
  :ref:`cad-files`) keeps its colour; a solid the file states as one keeps the colour stated of it, and one sewn out
  of faces is in the colours of its faces.

The CAD applications' files (``fcstd``, ``f3d``, ``sldprt``, ``ipt``, ``catpart``, ``sat``, ``pvz``)
  What the STEP file cadmpeg converts each one to states, read the same way: for these part types and for the ``f3d``
  and ``pvz`` assemblies alike, in STEP's own terms, which the package's ``cmfConvention`` converts as it does a STEP
  part's. A FreeCAD document is read from the shapes in its archive where it can be, and those carry no colours --
  FreeCAD keeps them apart, in the document's view data, which is not read -- so only one read through its STEP file
  has any (see :ref:`cad-files`).

``build123d`` and ``cadquery``
  build123d's ``.color`` and ``.material`` on what a script shows and on the children of a compound; CadQuery's
  ``cq.Assembly`` colours and the ``color`` (and ``alpha``) option of ``show_object``. Every part script is also handed
  ``set_cmf`` beside ``show_object``, which states CMF in PartCAD's own terms, by reference, of the part, of one of its
  solids, or of one of its faces:

  .. code-block:: python

    from build123d import Box, Cylinder, Pos

    body = Box(10, 10, 10)
    peg = Pos(0, 0, 10) * Cylinder(2, 6)
    set_cmf(peg, color=":blue", material="//pub/std/manufacturing/material/plastic:pla")
    top = max(body.faces(), key=lambda face: face.center().Z)
    set_cmf(top, color=":signal-red")
    show_object([body, peg])

  What is said of a face wins over what is said of its solid, and what is said of a child over what is said of the
  compound holding it.

``scad``
  An OpenSCAD model's ``color()``, where the OpenSCAD in use writes colours into the 3MF it exports (the development
  snapshots since 2024 do; the 2021.01 release does not, and its parts are read as before). Each colour is an object of
  the 3MF, and the part is all of them.

``3mf`` and other meshes
  Each object of a 3MF in the display colour of its base material, and each triangle that names a base material of
  its own in that one's. A triangle that names a texture group of the Materials and Properties Extension is drawn
  with its image, laid where the group puts each corner (see :ref:`cmf-texture-coordinates`): over its object's base
  material, or over the one a ``<m:multiproperties>`` layers it on, multiplied by a colour that layering multiplies it
  by, and in white where it is in none. An image the package does not have is dropped, and the faces are read.
  How each base material is lit is read from its display properties: a ``<m:pbmetallic>``'s roughness and
  metalness; a ``<m:pbspecular>``'s glossiness, as one less the roughness, and its reflectance head on, where it is
  grey, as a specular strength (or, where it reflects more than a surface of index 1.5 does, as an index); a
  ``<m:translucent>``'s index and roughness, and, where it absorbs nothing, a transmission of 1. A texture group's
  ``<m:pbmetallictexturedisplayproperties>`` is the image's metallic-roughness image, its two images put back into one
  as glTF packs them, and its factors the roughness and metalness of the faces it draws. A 3MF PartCAD wrote is read
  with PartCAD's own part of it as well (see :ref:`cmf-exports`), which says the rest exactly as it was.

``gltf``
  Each face in the material of its triangle's primitive, as glTF states it, under the ``gltf`` convention: the
  material's name is how the face looks, which a package claims with ``ids: {gltf: <name>}`` on a colour, a material
  or a finish, as an OBJ's (one with no name is the colour it draws, as ``#RRGGBB``); its base colour -- glTF's linear
  factor, restated as sRGB -- is what the face is drawn in; and its roughness and metallic factors are the finish's
  display; its ``emissiveFactor`` and the ``KHR_materials_emissive_strength``, ``KHR_materials_ior``,
  ``KHR_materials_specular`` and ``KHR_materials_transmission`` it uses are how it is lit (see :ref:`cmf-light`). Only
  what a material states is read: one that leaves out roughness or metallic does not have glTF's defaults stated for
  it. Its base colour's image (``baseColorTexture``, a PNG or a JPEG, from the file, a ``data:`` URI or a file beside
  a ``.gltf``) is laid as the file lays it, by the texture coordinates it names (``TEXCOORD_n``) as
  ``KHR_texture_transform`` moves, turns and scales them (see :ref:`cmf-texture-coordinates`); one drawn with an image
  and no colour factor is drawn elsewhere in the image's mean colour. The material that covers most of a solid is the
  solid's, and the faces in another say theirs. A material PartCAD's own export wrote is read as the references it
  keeps under ``extras.partcad`` -- the colour, material and finish the part had, whatever ``cmfConvention`` says. Its
  other images (normal, occlusion, metallic-roughness and emissive maps), an image of another kind (WebP, KTX2) and
  vertex colours are not read. The parts of a ``gltf`` assembly, and of one ``pc import assembly`` makes of a glTF
  file, are read the same way.

  .. code-block:: yaml

    colors:
      signal-red:
        display: "#C91A09"
        ids:
          gltf: RedPaint          # a glTF material named 'RedPaint' is this colour

``obj``
  Each face in the material it is drawn in (``usemtl``), under the ``obj`` convention: the material's name is how the
  face looks, which a package claims with ``ids: {obj: <name>}`` on a colour, a material or a finish -- or on several
  of them; what the material library (``mtllib``) beside the file says of it is what the face is drawn in -- its
  diffuse colour ``Kd``, taken as the colour it displays, with the opacity ``d`` (or ``Tr``), and the image
  ``map_Kd`` draws it with, laid by the face's texture coordinates (``vt``) as the statement's ``-o`` and ``-s`` move
  and scale them (see :ref:`cmf-texture-coordinates`) -- and its PBR roughness ``Pr`` and metallic ``Pm`` are the
  finish's display. A material the library does not declare, or one whose library is not there, is a name with no
  colour, and the face is left uncoloured rather than in the colour of the rest of its body. A library PartCAD's own
  OBJ export wrote also carries the references the part had, which are read as they are (see :ref:`cmf-exports`).

  The rest of a library is the Phong model, which PartCAD's light says otherwise (see :ref:`cmf-light`): each value
  is read as what it means there, and only where the material's illumination model (``illum``) lights a surface with
  it, since nearly every writer states all of them whatever the model.

  .. list-table::
    :header-rows: 1

    * - Statement
      - Read as
    * - ``Ns`` (the highlight's exponent, 0 to 1000)
      - The roughness PartCAD draws that highlight with, ``(2 / (Ns + 2))^(1/4)``, where ``Pr`` says none -- except
        under ``illum 0`` or ``1``, which have no highlight.
    * - ``Ks`` (the highlight's colour)
      - The specular strength: how much of the light the highlight reflects, as a share of what the index reflects
        head on (0.04 at 1.5), at most all of it -- said only where it is less. ``illum 0`` and ``1`` have none: 0.
    * - ``Ni`` (the optical density)
      - The index, from 1, under ``illum 5``, ``6`` or ``7``, which reflect as Fresnel does or refract: the models that
        use it. An index below 1 is said not to be carried.
    * - ``Tf`` (the transmission filter)
      - The transmission, the share of light the filter lets through, under ``illum 6`` or ``7``, which refract the
        light they let through. A coloured filter is carried as its mean; the light through is tinted by the colour.
    * - ``Ke`` (the emissive colour)
      - The emission: the light the surface gives off, in that colour, at the strength of its brightest channel
        where that is more than 1.

  What else a material states that changes how it looks is not carried, and the part says what it left out, once:
  its other images (``bump``, ``norm``, ``map_Ks`` and the other maps), a ``map_Kd`` it cannot draw (not there,
  outside the file's directory, neither a PNG nor a JPEG) and the options of one that change more than where it lies
  (``-clamp``, ``-mm``, ...), and the PBR extension's sheen, clearcoat and anisotropy. The ambient colour ``Ka`` is
  not read and not said. Vertex colours are not read.

  .. code-block:: yaml

    colors:
      signal-red:
        display: "#C91A09"
        ids:
          obj: red_paint          # 'usemtl red_paint' is this colour
    materials:
      glass:
        ids:
          obj: glass_pane         # ... and 'usemtl glass_pane' is made of this

A package's own part type (``partTypes:`` of kind ``wrapper``)
  Its script may hand back, beside the shape, what each face (and solid) of it is in, as plain data in its own terms,
  for the convention it names to convert:

  .. code-block:: python

    output = {
        "shape": shape,
        "cmf": {
            "convention": "ldraw",
            "faces": [{"color": "4", "rgba": [201, 26, 9, 1.0]}, None, ...],
            "solids": [{"material": "abs"}, ...],
        },
    }

  One entry per face, in the order OpenCASCADE's ``TopExp::MapShapes`` visits them; ``None`` for a face it says
  nothing of. ``solids`` is the same for the solids, and is where a material is said: a solid is what is made of
  one, and a material said only of its faces leaves the solid's unspecified. A list that does not match the shape's
  faces (or solids) is dropped, and said to be.

  A set need not name anything. One that says only how a face is drawn -- ``{"rgba": [201, 26, 9, 1.0]}``, with a
  ``roughness`` and a ``metallic`` if it likes -- draws the face in that colour as the display-only
  ``//builtin/color:rgba;color=C91A09FF``, claims nothing, and is not reported as unclaimed: it is how a script with
  no name for a colour says what colour a face is. A material that claims a colour does not draw over it, as it does
  not draw over a colour the source named.

``pc import`` of a STEP assembly keeps each part's colours and material in the part file it writes, and an instance's
own colour - an overriding style on one occurrence - becomes its link's ``params: {color: ..., sourceCmf: color}``.

.. _cmf-conventions:

Conventions
-----------

A source names colours, materials and finishes in its own terms, and they are converted into declarations as the part
is built. A name is looked up in the ``ids`` of the declarations of the part's own package, under the key of the
source's convention:

.. code-block:: yaml

  colors:
    signal-red:
      display: "#C91A09"
      ids:
        step: "#C91A09"           # a STEP file's faces of this colour are this one
        build123d: "#FF0000"      # and so is build123d's Color(1, 0, 0)
  materials:
    al-6061:
      ids:
        step: Aluminium 6061      # a STEP product made of 'Aluminium 6061'

The builtin conventions are ``partcad`` (references, as ``set_cmf`` writes them), ``step``, ``build123d``,
``cadquery``, ``openscad``, ``3mf``, ``gltf``, ``obj`` (an OBJ material's name, see :ref:`the obj part type <obj-files>`),
``ldraw``, ``usd`` (a USD material's name, see :ref:`the usd part type <usd-files>`),
``ifc`` (an ``IfcMaterial``'s name and an ``IfcSurfaceStyle``'s, see :ref:`the ifc part type <ifc-files>`)
and ``vox`` (a MagicaVoxel palette index, ``"1"`` to ``"255"``, see :ref:`the voxels part type <measured-data>`);
each type uses its own, and a part's ``cmfConvention`` parameter names another. A colour nothing claims is drawn as the source drew it, as the display-only
``//builtin/color:rgba`` of its value; a material or a finish nothing claims is left for the parameters. Either is
reported once per part.

What a glTF, an OBJ or a USD file calls a material is one name for how a surface looks -- its colour, its finish and
what it is made of at once -- so a colour, a material and a finish declaration may each claim it, and it is reported
only when none does. Nothing claims it as a colour, and the colour it is drawn in keeps its name
(``//builtin/color:rgba;color=CC1A0AFF,name=red_paint``).

.. _cmf-finish-agreement:

A face in a finish is drawn as the finish's ``display:`` says, and a face that says otherwise is **an error**. That is
a source stating a roughness, a metalness or a specular strength for a name a finish declaration claims, and a face
that names no finish but states one of those values while the finish it takes says another -- the part's ``finish``
parameter, or the finish its source states for the whole part. One of the two is wrong and PartCAD cannot tell which,
so the error names the part, each face set by what its source calls it, the finish, and both values; the finish's
are drawn. Values within 0.01 of each other are the same one: a file writes them as 8-bit channels, and an OBJ
library its roughness as a specular exponent, so a value that went through a file is never exactly the one that came
in. Make the two agree -- the declaration's ``display:``, or the source -- or, to draw the part's finish over what the
source states, say ``sourceCmf: [finish]``.

A package declares conventions of its own, each a variation on a builtin one:

.. code-block:: yaml

  cmfConventions:
    solidworks:
      extends: step              # reads what a STEP file states
      ids: solidworks            # looked up under 'ids: {solidworks: ...}'
      catalogs: [//pub/acme]     # and in these packages too, after the part's own
      caseFold: true

  parts:
    housing:
      type: step
      path: housing.step
      parameters:
        cmfConvention: {type: string, default: solidworks}

.. _cmf-exports:

What the exports write
======================

``pc design export`` writes a part's CMF into every file type that has somewhere to put it, face by face:

``step``
  The product structure and names of what is exported -- a product per part and per assembly, a part placed twice
  one product placed twice -- through OpenCASCADE's XCAF writer. Each face's display colour, as sRGB, on the product,
  a solid or the face, whichever says it once; the material on the product where every solid of it is made of one,
  named by its reference, with what its declaration says it is and its density; and PartCAD's own references for
  every face and solid, with how each is lit -- its roughness, metalness and specular strength, its index, transmission
  and emission -- and an image a file laid itself (see :ref:`cmf-texture-coordinates`), with where each face is on it,
  as a user-defined attribute of the product (``partcad.cmf``). Read back as a ``step`` part,
  that attribute is what the part's CMF is read from -- the same colours, materials and finishes on every face and
  solid, by reference, whatever ``cmfConvention`` says -- for as long as the file still draws each face in the colour
  the attribute says. A file another tool has edited since is read by value, saying so.

``gltf``
  A material per set: named after its colour, material and finish, its display as glTF's (linear) base colour, its
  finish's roughness and metallic, how it is lit where that is said (see :ref:`cmf-light`) -- its emission as
  ``emissiveFactor`` and ``KHR_materials_emissive_strength``, and ``KHR_materials_ior``, ``KHR_materials_specular`` and
  ``KHR_materials_transmission`` -- and the references under the material's ``extras.partcad``, which is what a
  ``gltf`` part reads back (see :ref:`cmf-sources`). A set drawn with an image is written with it: its faces are a
  mesh of their own with ``TEXCOORD_0``, laid as PartCAD draws it, by the box or as the file it was read from laid it,
  and a material whose ``baseColorTexture`` is the image, embedded once, over a white base colour.

``3mf``
  A base material per set, with its name and its display colour, named by the mesh object and by every triangle in
  another one; and where any set has a finish, the base materials' display properties (the Materials and Properties
  Extension's ``<m:pbmetallic>``), with the roughness and metalness of each that states them. PartCAD's own mesh reader
  reads it back, triangle by triangle. A set drawn with an image is drawn with it, as that extension draws one: the
  image in the package, a ``<m:texture2d>`` naming it and a ``<m:texture2dgroup>`` of the places on it each corner of
  each triangle is, laid as PartCAD draws it -- named by a triangle itself where it is in its object's base material
  and its image is not tinted, and otherwise by a ``<m:multiproperties>`` that layers its base material, the image
  (``mix``) and the tint (``multiply``). PartCAD reads all of it back.

  The rest of how a set is lit is written where the Materials and Properties Extension says it. A base material group
  has one kind of display properties, and each kind means something of its own, so a set is shown by the kind that
  says most of it, a group per kind where the part needs more than one: a set that lets light through and is no metal
  by ``<m:translucent>``, a clear medium of its index and roughness -- clear because nothing says it absorbs any of
  the light, and the extension's attenuation is per metre, which a share of light is not without a thickness; a set
  that is no metal and says a specular strength or an index by ``<m:pbspecular>``, whose ``specularcolor`` is what the
  surface reflects head on -- which is what those two make of it -- and its glossiness one less its roughness; every
  other by ``<m:pbmetallic>``, as before. A metallic-roughness image (see :ref:`cmf-texture-coordinates`) is its
  texture group's ``<m:pbmetallictexturedisplayproperties>``: the extension reads a roughness image and a metalness
  image each from its red channel, so glTF's one image is written as two grey ones, its green and its blue,
  multiplied by the finish the faces say.

  What neither 3MF specification has a place for is kept in a part of the package only PartCAD reads,
  ``3D/PartCAD/cmf.json``, with the images it names beside it: an emission, which no display properties say; a
  specular strength or an index beside a metalness; a share of light let through short of all of it; and a texture's
  normal, occlusion and emissive images (and its metallic-roughness image as it was, where it could not be split). It is an attachment of PartCAD's own relationship type that no ``requiredextensions`` names, so the
  package stays a valid 3MF that every other reader reads, without it. PartCAD reads it back, so a part exported to a
  3MF and read back is lit as it was. The export warns, once per part, naming what other readers will not see. A
  part that says only colours and finishes is written exactly as before.

``obj``
  A material per set, in a material library (``.mtl``) beside the file and named after it: named after the set's
  colour, material and finish, its display as the diffuse colour ``Kd`` and the opacity ``d``, its finish's roughness
  ``Pr`` and metalness ``Pm``, the rest of how it is lit as the Phong model says it and an ``obj`` part reads it
  (above): ``Ns`` of the roughness, ``Ks`` of the specular strength, ``Ke`` of the emission, and ``Ni`` and ``Tf`` of
  the index and the transmission with the ``illum`` that uses them (``5``, or ``7`` where it lets light through) --
  and the references after its ``newmtl`` in a comment (``# partcad.cmf {...}``), which other readers skip and an
  ``obj`` part reads back (see :ref:`cmf-sources`). A set drawn with an image is written with it: the image beside the
  file, named by the material's ``map_Kd`` over a white ``Kd``, and a texture coordinate (``vt``) per corner of each of
  its triangles, laid as PartCAD draws it. A part that states no CMF is written as before, with no library.

``urdf``
  A ``<visual>`` per set of a part whose faces are in several, each in its display colour; a part in one is one
  visual, as before.

``stl``, ``threejs``, ``iges`` and ``brep`` carry no CMF, and exporting a part that states any says, once per
file, that it is not in the file. ``mjcf`` is written by ``partcad/partcad-sim-mujoco``, which writes what it writes.

A face nobody coloured is written uncoloured, so that the reading tool draws it in its own default, rather than in the
goldenrod PartCAD draws it in. A face in a colour drawn with an image (see :ref:`cmf-textures`) is written with the
image by the OBJ, glTF and 3MF exports (above), and in the colour it is drawn as where an image cannot be by the
others. STEP carries an image only where a file laid it itself, in ``partcad.cmf``: a colour declaration's image comes
back with its reference.

.. _cmf-check:

Checking it
===========

``pc qual test`` runs the ``cmf`` check on what a package says is to be made (``manufacturable: true``): every solid of a
part in a material and every face in a colour -- a material's colour claim counts -- each a declaration that claims it
can be had, and a finish that is one too where one is stated. It also reports an assembly that sets CMF and is not
bought whole. It warns, for now; an object or a package that says so fails instead:

.. code-block:: yaml

  cmf:
    require: true

``pc info`` of a part says what its CMF comes to: each set of colour, material and finish, how many faces and solids
are in it, which of its components are display-only, and what is left unspecified.
