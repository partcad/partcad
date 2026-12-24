######
Scenes
######

.. _scenes:

What a scene is
===============


A scene is a placed arrangement of objects - a workcell, a table with parts laid
out on it, a simulation world. It is built out of the same files as an assembly,
and differs in intent: an assembly is a product that was put together, and a
scene states only where things are. A scene can also say what its world is
like, the gravity in it and the fluid it is filled with, and it is what a
simulation places an object in. A Gazebo world or a MuJoCo model is read as a
scene, and a scene is written out as either, through the engine's plugin
package. See :ref:`scenes` and :doc:`/digital_thread/lifecycle/simulation`.


A **scene** is a placed arrangement of objects: a workcell, a table with the
parts laid out on it, a simulation world. It is built the way an assembly is,
out of the very same files, and everything that works on an assembly works on a
scene -- it renders, it exports, it has a bill of materials, ``pc ide view``
shows it.

What separates the two is intent, and one rule follows from it. An assembly is a
*product*: it says what it is made of and, through the ``how:`` section of each
``connect:``, how it is put together, which is what the
assembly instruction book (``pc design render -t pdf``) is generated from. A scene
states only an end state. Nothing in it was assembled, so there is nothing to
say about the assembling, and ``how:`` is rejected rather than ignored (see
:doc:`/assy`).

Declare scenes
==============

.. code-block:: yaml

  scenes:
    <scene name>:
      type: <assy|walls>  # Assembly YAML read as a scene, or the walls of a room standing on a
                    # sketch (see "Rooms" below). An engine's own scene format is
                    # implemented by that engine's plugin package and named through it:
                    # "sim-gazebo:world" (a Gazebo world), "sim-mujoco:mjcf" (a MuJoCo model).
      desc: <(optional) textual description>
      url: <(optional) where to read about it: a product page, a datasheet, a standard>
      path: <(optional) the source file path>
      fileFrom: <(optional) "url" to download the source file instead of keeping it in the package>
      fileUrl: <(fileFrom=url only) the URL to download the source file from>
      fileHash: <the bytes to expect; required with "fileFrom", see "Files">
      parameters:  # (optional) same as for assemblies
        <param name>:
          type: <string|float|int|bool>
          default: <default value>
      dependencies: # (optional) the list of filenames the caching logic checks for changes
        - <macros.j2>
      offset: <(optional) OCCT Location object>
      manufacturable: <(optional) false by default; a scene is not a product to be made>
      gravity: <(optional) [x, y, z] in m/s^2; the engine's own, Earth's along -Z, by default>
      medium: <(optional) the material the scene is filled with; a vacuum by default>
      # or:
      medium:
        material: <the material>
        velocity: <(optional) [x, y, z] in m/s; at rest by default>
      surface: # (optional) where the medium ends; everywhere by default
        height: <in mm, along the world's up>
        above: <(optional) the material above it; a vacuum by default>
      ground: # (optional) the floor; none by default
        height: <in mm, along the world's up>
        material: <(optional) what it is made of>
      background: <(optional) the colour it is seen against; the editor's '#1F1F1F' by default>
      lighting:  # (optional) what lights it; PartCAD's own lights by default (see "Background and lighting")
        studio: <(optional) how strongly PartCAD's own lights light it: 1 by default, 0 (or false) for none>
        ambient: <(optional) light falling on every face alike, as a colour; none ('#000000') by default>
        lights:  # (optional) lights of its own
          - type: <(optional) directional|point|spot; point by default>
            color: <(optional) '#FFFFFF' by default>
            intensity: <(optional) 1 by default: a face turned squarely to it is drawn in its own colour>
            position: <(point and spot) [x, y, z] in mm>
            direction: <(directional and spot, optional) [x, y, z]; straight down, [0, 0, -1], by default>
            range: <(point and spot, optional) how far it reaches, in mm; unlimited by default>
            angle: <(spot, optional) the cone, in degrees from its axis to its edge; 45 by default>
            penumbra: <(spot, optional) how much of the cone its light fades over, 0 to 1; 0 by default>
      qual:  # (optional) how the scene is qualified, as any object is; see "Simulating a scene" below
        sim: <(optional) what the scene is supposed to do once the world is switched on>

      # 'sim-gazebo:world' only -- the reader's own parameters, declared by the
      # package that implements it and passed straight through to it
      ignoreCollision: <(optional) build a link from its visual geometry instead>
      modelPaths: <(optional) roots to resolve 'model://' references against>

The declaration points at the file that holds the scene and nothing else: there
is no assembly object in between. An ``.assy`` file in an ``assemblies:``
section is an assembly, and the very same file in a ``scenes:`` section is a
scene.

.. code-block:: yaml

  scenes:
    workcell:
      type: assy
      desc: The robot, the fixture and the bin, where they stand on the bench

    warehouse:
      type: sim-gazebo:world
      desc: A Gazebo world, used where it lies

Scenes take parameters, aliases and enriches exactly as assemblies do:

.. code-block:: yaml

  scenes:
    workcell_wide:
      type: enrich
      source: :workcell
      with:
        spacing: 900

A scene's ASSY file may place another scene (``scene:``) and weld what a link
places to the world (``fixed: true``), and neither is allowed in an assembly: in
a scene every element is a rigid body of its own, and in an assembly everything
is attached to it. See :ref:`assy-scenes` for the keys and :ref:`sim-bodies` for
the rule.

Gravity, and the fluid a scene is filled with
=============================================
A scene is a world as well as an arrangement, and may say things about that
world which an assembly cannot: the gravity in it, the fluid it is filled
with, and where that fluid ends and the floor is.

.. code-block:: yaml

  scenes:
    tank:
      type: assy
      gravity: [0, 0, -9.81]
      medium: //pub/std/manufacturing/material/fluid:water

``gravity:`` is a vector in **m/s^2**, in the scene's own frame: ``[0, 0, -9.81]``
is Earth with Z up, ``[0, 0, -1.62]`` the Moon, ``[0, 0, 0]`` free fall. It is
SI because every physical quantity PartCAD states is SI -- only lengths and
angles are millimetres and degrees (see the note under :ref:`materials`). A scene
that states none leaves it to the engine, whose own default is Earth's along -Z.
Anything but three numbers is an error, and a gravity above 1000 m/s^2 -- a
vector written in mm/s^2 by mistake is a thousand g -- is reported as one that
is probably in the wrong unit.

``medium:`` names a :ref:`material <materials>`, resolved the way a part's
material is (``:brine`` is the ``brine`` this package catalogues), and its
``density`` (kg/m^3) and ``viscosity`` (Pa*s) are what a simulation drags and
buoys what moves through the scene with.
``//pub/std/manufacturing/material/fluid`` catalogues ``air``, ``water`` and
``seawater``. A scene that names none is a vacuum, which is what every engine
assumes. A medium naming a material nothing answers to is an error rather than a
vacuum, and one whose material states neither a density nor a viscosity is
reported.

A medium that moves -- a wind, a current -- is a mapping, of the ``material`` and
its ``velocity``, a vector in **m/s** in the scene's own frame. A scene may also
say where the medium ends and where the floor is:

.. code-block:: yaml

  scenes:
    harbour:
      type: assy
      gravity: [0, 0, -9.81]
      medium:
        material: //pub/std/manufacturing/material/fluid:seawater
        velocity: [0.5, 0, 0]       # m/s: a current
      surface:
        height: 0                   # mm: seawater below, air above
        above: //pub/std/manufacturing/material/fluid:air
      ground:
        height: -4000               # mm
        material: :seabed           # whose 'mu' is what friction is taken against

``surface:`` is a free surface: the medium is below its ``height``, and what is
``above`` it is another fluid, or a vacuum where it says nothing. ``ground:`` is a
floor, level and without an end, at a ``height`` and of a ``material``. Both
heights are in millimetres along the world's **up**, which is the opposite of its
gravity: Z where the scene states none, and in most that do.

.. _scene-wind-profile:

A wind is slower near the ground, which matters to whatever is not as tall as the
place its speed was measured at. ``profile:`` says by how much:

.. code-block:: yaml

  scenes:
    field:
      type: assy
      gravity: [0, 0, -9.81]
      medium:
        material: //pub/std/manufacturing/material/fluid:air
        velocity: [20, 0, 0]
        profile:
          height: 10000             # mm: the 20 m/s are at 10 m, as a weather report's are
          roughness: 50             # mm: grass, with scattered obstacles
      ground: {height: 0}

``height:`` is how far over the ground it goes at the speed that is stated, and
beside it is one of two:

- ``roughness:``, the roughness length of the ground, for the logarithmic law
  ``V(z) = V ln((z + z0) / z0) / ln((height + z0) / z0)`` [#richards]_. The lengths of
  EN 1991-1-4:2005, table 4.1, are 3 mm for the sea, 10 for flat ground with nothing on it,
  50 for grass and scattered obstacles, 300 for a village or a forest and 1000 for a town.
- ``exponent:``, for the power law ``V(z) = V (z / height)^exponent``: 0.154 (1/6.5) over open
  ground and 0.25 over a built-up one, for an hour's mean wind [#asce]_.

Under a ``minimum:`` height, in mm, the wind is no slower than it is there. Near the ground the
mean wind is little and its gusts are not, so a code holds whatever is low to the wind at that
height. With a ``roughness:`` it is what EN 1991-1-4's table 4.1 has for that ground unless
you say otherwise: 1 m up to 10 mm, 2 m up to 50, 5 m up to 300, and 10 m over rougher
ground. With an ``exponent:``, which names no ground, it has to be stated: ASCE 7 has 4572 mm (15 ft).
``minimum: 0`` is either law all the way down, and too little wind for a chair.

The code's own logarithm is ``ln(z / z0)``, with nothing under its minimum height; ``ln((z + z0) / z0)``
goes on down to the ground. Over ``roughness: 50`` the two are both 1 at 10 m, and at 1 m,
which is held to 2 m, 0.700 here and 0.696 there.

It needs a ``ground:`` to be over. It is the wind of a level country: what a house or a hedge
upwind does to it is not in it, and stands in the scene if it matters. Which wind and which
ground a design is held to is a code's to say, or its author's.

Not every engine and not every solver reads all of that. One says what it does
under ``reads:`` in its package -- ``wind``, ``profile``, ``surface``, ``ground`` -- and a run is
**refused** by one that does not list what the scene states, before anything is
started: it would answer as if the wind had dropped, or the sea were everywhere,
and nothing in the answer would say so. A scene that states none of it is run as
it always was. A scene exported to a file, by contrast, says in the file what the
format can hold.

Plain worlds to put anything in come with PartCAD, in ``//builtin/scene``, each filled with a
fluid at 15 °C and with whatever is asked about standing in it: ``air``, ``ground-air`` (air over
a level floor at ``z = 0``), ``road`` (the same, for what is driven along it), ``water`` (deep and
fresh) and ``sea`` (seawater up to ``z = 0``). A flow names one as its ``scene:``, and so may a
simulation. None of their floors says what it is made of, so whether something slides is asked in
a scene of your own, whose ``ground:`` names a ``material:``.

``pc info`` reports the world a scene resolved to. What each engine makes of
either key, and what it does not model, is in :ref:`sim-scenes` and
:ref:`sim-engines`.

.. _scenes-look:

Background and lighting
=======================
A scene is also seen: a workcell against the wall of the factory it stands in,
lit by the lamps over its bench. It may say both, the way SDFormat's ``<scene>``
and ``<light>`` and MuJoCo's ``<light>`` and headlight do, under the names those
formats use:

.. code-block:: yaml

  scenes:
    workcell:
      type: assy
      background: "#20232A"
      lighting:
        studio: 0.3
        ambient: "#202020"
        lights:
          - type: spot
            position: [0, 0, 2500]
            direction: [0, 0, -1]
            angle: 35
            penumbra: 0.3
            intensity: 2
          - type: directional
            direction: [-1, 1, -2]
            color: "#FFF4E0"
            intensity: 0.6

``background:`` is a colour: any CSS colour (``"#20232A"``, ``slategray``,
``"rgb(32 35 42)"``), a colour a package catalogues (``:wall``, see :ref:`cmf-declarations`),
or ``[red, green, blue]`` from 0 to 1, as SDFormat and MuJoCo write one. It is
opaque: what would show through it is not the scene's to say.

``lighting:`` says what lights it. ``studio`` is how strongly PartCAD's own
lights light it -- the rig the 3D view has always been lit with, placed from the
size of what it shows, which is what MuJoCo's headlight is to a MuJoCo model: 1
as always, 0 or ``false`` off, anything else scales all of it. ``ambient`` is
light that falls on every face from everywhere alike, as a colour (SDFormat's
``<ambient>``). ``lights`` are the scene's own, each a ``directional`` light
shining along its ``direction`` from infinitely far, a ``point`` light shining
every way from its ``position``, or a ``spot`` shining from its ``position``
along its ``direction`` in a cone. Positions are millimetres in the scene's own
frame, as every placement in it is, and angles degrees. A light's ``intensity``
of 1 draws a face turned squarely to it in that face's own colour, and it does
not dim with distance short of its ``range``: a scene is drawn at every scale,
and a light that faded with the square of the distance would light a 10 mm part
and a 10 m hall alike in no way anybody declares.

What a scene leaves unsaid is **PartCAD's defaults**, which are also how
anything that is not a scene is seen: the editor's own background in the PartCAD
IDE, ``#1F1F1F``, lit by the studio alone, with no ambient light and no lights
of its own. A user may say otherwise for everything at once, in the ``look:``
section of the PartCAD configuration (``~/.partcad/config.yaml``), written as a
scene's look is but placing no lights -- a light stands somewhere in a scene, and
the configuration is about everything:

.. code-block:: yaml

  # ~/.partcad/config.yaml
  look:
    background: "#FFFFFF"      # PC_LOOK_BACKGROUND
    lighting:
      studio: 0.8              # PC_LOOK_LIGHTING_STUDIO
      ambient: "#202020"       # PC_LOOK_LIGHTING_AMBIENT

It is what the Digital Thread's 3D view and a shaded picture or a video
``pc design render`` draws are both seen as, so that the two draw one object one way.
Nearer words stand over it: in the 3D view, the VS Code extension's settings
(``partcad.viewer.background``, ``.studioLighting`` and ``.ambientLight``, see
:doc:`/tools_vscode`); in a render, the file type's own ``background`` and
``lighting`` (see :ref:`shaded-pictures`); and in both, a scene that states one.
Each field is looked up on its own -- a scene that states only ``studio`` keeps
the ``ambient`` the configuration or a setting says. A field of the
configuration that cannot be made sense of is said once and left to PartCAD.

A scene that is an ``alias`` or an ``enrich`` of another is seen as that one is,
under whichever of the two keys it states itself -- a ``lighting:`` of its own
replaces the other's whole. A colour either names by reference is the one its
own package catalogues: ``:wall`` in the scene being referred to is that
package's ``wall``, whichever package refers to it.

The Digital Thread's 3D view draws all of it, on every graphics backend, and so
does ``pc design render``: a shaded PNG or JPEG of the scene and its videos are drawn on
its background and lit by its lighting -- the studio scaled, the ambient colour,
its own lights in their colours -- as the 3D view lights them, unless the file
type's own ``background`` or ``lighting`` -- the package's, the shape's or
``--background`` -- says otherwise. A drawing of lines keeps its white paper and
is lit by nothing. Neither key is geometry, so changing either rebuilds nothing,
and ``pc info`` reports both.
A ``background`` or a light that cannot be made sense of is an error naming the
scene: a picture is refused rather than drawn on a colour nobody asked for, and
the 3D view says so and shows the scene as it would any other.

.. _scenes-walls:

Rooms: the walls standing on a plan
===================================
For laying out a space rather than making anything -- a floor plan, an apartment
for sale, the room a machine is going to stand in -- a scene can be the walls
standing on a sketch of its plan:

.. code-block:: yaml

  sketches:
    apartment-plan:
      type: dxf          # or any sketch, drawn from above

  scenes:
    apartment:
      type: walls
      sketch: apartment-plan
      height: 2700                    # mm
      thickness: 150                  # (optional) mm, behind each wall's face
      wall: //builtin/building:wall   # (optional) a room's walls
      interiorWall: //builtin/building:interior-wall  # (optional) the walls standing in it

The plan is made of **straight lines and arcs of circles**, on the XY plane, and
draws three kinds of thing, told apart by their geometry alone:

- An **outline** -- a face, or a closed wire inside no other -- is a **room**: its
  walls look into it, and are named ``wall-1``, ``wall-2``, ... in the order a walk
  around it meets them, numbered on from one room to the next.
- A **closed space** -- a hole in a face, or a closed wire inside an outline -- is a
  closet, a lift shaft, a column: a space walled in rather than looked into. Its
  walls look out, into the room around it, and are named ``enclosure-<k>-<n>``.
- A **standalone wall** -- a line, or lines joined end to end, that close
  nothing -- is a wall standing in a room, ``partition-<k>-<n>``: between two
  parts of it, or the two rooms of one outline.

Loose edges, as a DXF of lines nobody joined into polylines draws them, are joined
end to end first. The scene is one :ref:`wall <walls>` per edge, each standing
where its edge starts and turned the way the edge goes. A line is a straight wall
and an arc an arc wall of the arc's radius and length.

A wall's face is on the plan, and its thickness goes back from there, to the
left of the walk. Every wall of a room looks into it, whichever way round the
outline was drawn -- the walk goes clockwise -- and its thickness is outside: the
outline is the inside of the room, at the size it was drawn. Every wall of a
closed space looks out -- the walk goes anticlockwise -- and its thickness is
inside: the outline is the closed space's outside, and the room around it keeps
its size too. A standalone wall is walked the way it was drawn, and its
thickness is to the left of that: draw it the other way round to put its
thickness on the other side of the line.

A room's walls are ``//builtin/building:wall`` unless the scene says otherwise
(``wall``), and that is a **solid** -- a physical wall, which ``pc qual test``
checks, a simulation collides with and an export writes -- whose
:ref:`visual <part-visual>` is the one-sided surface of its face, seen from the
room. So a picture of the room taken from outside, in the 3D view or by
``pc design render``, is taken *through* the walls nearest the camera, and shows the far
walls from the inside, the way a dollhouse or a sales brochure shows a flat; from
straight above, every wall is seen edge-on, and the drawing is the plan. What
stands in the room -- the walls around its closed spaces, and its standalone
walls -- is seen from every side, and is ``//builtin/building:interior-wall``
unless the scene says otherwise (``interiorWall``): the same solid wall with no
visual, drawn as the solid it is, so that a closet, a shaft or a wall between two
rooms looks like walls from wherever it is seen. A STEP export of the same plan,
its simulation and its dimensioned drawing have every wall with its thickness.

Where two walls meet at a **right angle**, they meet the way they are built:
with nothing missing and nothing in both. Their thickness is outside the
outline, so at an outside corner of the room the two would leave a square of it
open, and at an inside corner both would fill one. So the wall *arriving* at the
corner, walking the outline clockwise, goes on past it by the thickness at an
outside corner (``extendEnd``), and stops short of it by the thickness at an inside
one -- or, if it is too short for that, the wall leaving the corner stops short of
its start. Only a straight wall moves: where the wall arriving is an arc -- the
end of a bay bulging out of the room, or of a column the room goes around -- the
straight wall leaving the corner goes on past its start, or stops short of it,
instead (``extendStart``). An arc's thickness follows its radius, so at an inside
corner it parts from that square along the curve and leaves a sliver of it open
outside both walls, where nothing overlaps. The faces, and the surfaces a picture
draws, stay on the outline: only the solids move. Walls that meet at any other
angle, and two arcs meeting, are left as they meet -- a gap outside an obtuse or
acute outside corner, an overlap inside the walls at such an inside one. The same
holds around a closed space, whose thickness is on the other side, and at the
corners of a standalone wall; its two ends are left as they were drawn.

A plan is refused, with the reason, rather than approximated where its walls
would stand in each other or could not be built: two outlines that touch (two
rooms side by side share one wall -- draw them as one outline with a line between
them), a closed space touching its room (it is a notch in the room's outline), a
closed wire inside a closed space, a spline (``edge 3 of ... is a B-spline``), or
anything not on the XY plane.

``sketch:``, ``height:`` and ``thickness:`` may be ``%...%`` expressions over the
scene's parameters, and PartCAD ships one such scene, ``//builtin/building:room``,
with the parameters ``sketch``, ``height`` and ``thickness`` (114.3 mm, 4.5 in, unless it is
told otherwise). Any package can use it without
declaring a scene of its own -- by name, or through an ``enrich``. Name the
sketch in full, because it belongs to your package and not to ``//builtin``:

.. code-block:: yaml

  scenes:
    living-room:
      type: enrich
      source: //builtin/building:room
      with:
        sketch: //my/apartment:living-room-plan
        height: 2600

A room's own :ref:`CMF <cmf>` -- its ``color``, ``material`` and ``finish``
parameters -- paints every wall of it, over whatever colour the wall states
itself:

.. code-block:: yaml

  colors:
    sage:
      display: "#7D8F69"
      manufacturable: false   # a picture: a room is never made

  scenes:
    living-room:
      type: enrich
      source: //builtin/building:room
      with:
        sketch: //my/apartment:living-room-plan
        color: //my/apartment:sage

That goes further than an assembly's CMF goes, which reaches only an item that
states none of its own, and on purpose: a room *is* its walls, and the wall
PartCAD ships states a colour -- a display-only warm grey -- so that a room
nobody painted is drawn in one.

``wall:`` names the part each wall is, ``//builtin/building:wall`` unless it says
otherwise. Whatever it names is asked for with the parameters ``length``,
``height`` and ``radius`` (see :ref:`walls`) -- ``thickness``, when the scene
states one, and ``extendStart``/``extendEnd`` at a corner, when it declares
both -- and with the room's CMF, so a wall of your own is an ``enrich`` of
that one, or a ``type: wall`` part declaring the same parameters. A wall of your
own with no thickness is the one-sided surface alone, and a room of it has no
walls anything collides with: give it a thickness, and the surface as its
``visual:``, the way ``//builtin/building:wall`` does. ``//builtin/building:wall-surface``
itself is :ref:`private <private-objects>`, and a room cannot be built of it.

A room is a scene, so it is not manufacturable, and its walls are not either:
see :ref:`walls` for what that excuses them from in ``pc qual test``.

Scene types a plugin adds
=========================
Beside ``assy`` and ``walls``, a scene may be declared in a format an :doc:`import plugin
</plugins/importers>` reads, and PartCAD itself ships none of them:

``sim-gazebo:world``
  An `SDFormat <http://sdformat.org/>`_ ``.world`` file, read as a scene
  directly. Declared by
  `partcad-sim-gazebo <https://github.com/partcad/partcad-sim-gazebo>`_.

``sim-mujoco:mjcf``
  A `MuJoCo <https://mujoco.org/>`_ model, which is the one format that is both
  a scene type and an assembly type -- the section that declares it is what
  decides which. Declared by
  `partcad-sim-mujoco <https://github.com/partcad/partcad-sim-mujoco>`_.

Both are read, written and opened by the same package that simulates the format.
:doc:`/plugins/importers` describes each in full, with the commands that import,
export and convert between them.

Simulating a scene
==================
A scene can be the thing a claim is about, not only the world another object is
tested in: a stack of blocks that stands, a pile that does not slide. It
declares ``multibody:`` exactly as a part or an assembly does, and ``pc cae multibody`` and
``pc qual test`` hold it to it. See
:ref:`Simulating a scene <qualifying-a-scene>` in the Qualification phase.

Agent skills
============

``/pc:des-scene-gen``
  Lays out a scene from a description. Every object is a basic part (see
  :ref:`basic_parts`) unless it needs more detail, is placed with ``location:``
  and is ``fixed: true`` unless it is mobile. The scene stands on a bottom
  surface whose underside is at z = 0 or above, except in space, which has
  none and no gravity. A building whose inside only is wanted stands on floor
  plans: the ``walls`` scenes of "Rooms" above, nested in an ``assy`` scene that
  places them with the floor and the furnishing. A building whose outside is
  modelled too gets solid walls instead, extruded from elevation sketches with
  the doors and windows cut out of them. See :doc:`/ai_agents/skills`.

.. rubric:: Sources

.. [#richards] P. J. Richards and R. P. Hoxey, "Appropriate boundary conditions for computational wind engineering
   models using the k-ε turbulence model", *Computational Wind Engineering 1*, 1993, pp. 145-153,
   `doi:10.1016/B978-0-444-81688-7.50018-8 <https://doi.org/10.1016/B978-0-444-81688-7.50018-8>`_. The lengths are from
   `EN 1991-1-4:2005 <https://structuraldynamics.ulb.be/DOS/en.1991.1.4.2005.pdf>`_, table 4.1.
.. [#asce] The exponents of ASCE 7 for a mean hourly wind, as
   `Zhou and Kareem <https://nathaz.nd.edu/journals/(2003)ClosuretoDefinitionofWindProfilesinASCE7.pdf>`_ set them out.
