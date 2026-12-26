##########
Assemblies
##########

.. toctree::
   :maxdepth: 2
   :hidden:

   assy.rst


.. _assemblies:

What an assembly is
===================


Assemblies are parametrized instructions on how to put parts and other
assemblies together.

PartCAD is expected to have an ever-growing list of ways to define assemblies
using existing parts.

- ASSY: assembly YAML

  The native format. The idea behind ASSY is to create a simplistic way to
  enumerate parts, define their parameters and define how parts connect.

- STEP, Autodesk Fusion and Creo View

  A STEP file that carries an assembly structure, an Autodesk Fusion design
  (``.f3d``) or a Creo View package (``.pvz``), used as an assembly directly,
  with its components becoming parts of the package.

- glTF

  A `glTF <https://www.khronos.org/gltf/>`_ scene (``.gltf`` or ``.glb``) used
  as an assembly directly, a part per mesh, placed as its nodes place them --
  compressed web assets included.

- IFC

  An `IFC <https://technical.buildingsmart.org/standards/ifc/>`_ model
  (``.ifc``) of a building or a plant used as an assembly directly, a part per
  element, each with the ports the file gives it.

- URDF

  A `URDF <https://wiki.ros.org/urdf>`_ robot description used as an assembly
  directly. Its links become the same tree of placed parts an ASSY file
  produces, evaluated with every joint at its zero position. PartCAD can also
  write a URDF (plus the meshes it references) from any assembly.

  A URDF is a description of a *simulatable* robot. What it says about a link
  itself - mass, inertia, friction and contact, material and colour - becomes
  named PartCAD properties of the part that link turns into, and goes back out
  on export. What an assembly built out of rigid placements has nowhere to put -
  the motion of a joint, collision geometry, sensors, transmissions - is dropped,
  and reported. :ref:`sim-urdf` says what survives a round trip; the simulation
  `design record <https://github.com/partcad/partcad/blob/devel/docs/design/simulation.md>`__
  says what closing the gap would take.

For an assembly defined by a file another tool produced - the STEP, Fusion,
Creo View and URDF files above - nothing is copied into the package, so the file
stays the source of truth.


Declare assemblies
==================

Assemblies are defined using the ``partcad.yaml`` file in the package folder. The syntax for defining assemblies is as follows:

.. code-block:: yaml

  assemblies:
    <assembly name>:
      type: <assy|step|gltf|ifc|urdf|f3d|pvz>  # Assembly YAML, a STEP file with an assembly
                              # structure, a glTF scene, an IFC model, a URDF robot description,
                              # or a Fusion design or a Creo View package. A format a plugin
                              # package implements is named through it: "sim-mujoco:mjcf".
      path: <(optional) the source file path>
      url: <(optional) where to read about it: a product page, a datasheet, a standard>
      fileFrom: <(optional) "url" to download the source file instead of keeping it in the package>
      fileUrl: <(fileFrom=url only) the URL to download the source file from>
      parameters:  # (optional)
        <param name>:
          type: <string|float|int|bool>
          enum: <(optional) list of possible values>
          min: <(optional, int and float only) the smallest value>
          max: <(optional, int and float only) the largest value>
          default: <default value>
      dependencies: # (optional) the list of filenames the caching logic checks for changes
        - <macros.j2>
        - <other.assy>
      offset: <(optional) OCCT Location object, e.g. "[[x_off,y_off,z_off], [x_rot,y_rot,z_rot], rot_angle]">
      timeout: <(optional) seconds building this assembly may take without a word, default: 300;
               also what "--fast-only" leaves it out for>

      # What this assembly contributes to every connection it takes part in.
      connect: # (optional) same as for parts
        hold: <(optional) name of an interface, or the list of them, to hold this assembly by>
        holdInstance: <(optional) instance of each interface listed in "hold", in the same order>
        holdForceMin: <(optional) least force to hold this assembly with, in N, default: 3>
        holdForceMax: <(optional) most force to hold this assembly with, in N, default: 7>
        holdForce: <(optional) sets both "holdForceMin" and "holdForceMax">

      # The ports and interfaces of the things inside it that this assembly
      # presents as its own. See "Ports and interfaces of an assembly" below.
      map: # (optional)
        <new port name>: [<node>, <port of that node>]
        <new instance name>: [<node>, <interface that node implements>, <instance of it>]
        <another port name>: [<port of this assembly's own>]
        <a name near another>: # the long form, which also moves and turns
          node: <(optional) node; without it, what is named is this assembly's own>
          port: <port>  # or "interface: <interface>" and "instance: <instance>"
          moveX: <(optional) mm along X of what is named; moveY, moveZ alike>
          turnX: <(optional) degrees about X, after the moves; turnY, turnZ alike>

      # Declared the way a part declares them, for what the map cannot say.
      implements: # (optional) the list of interfaces to implement
        <interface name>:
          <instance name>: <OCCT Location object>
          <other instance>: { port: <a port of this assembly> }
      ports: # (optional) the list of ports in addition to the inherited ones
        <port name>: <OCCT Location object>

The ``assy`` type is used to define assemblies in `Assembly YAML` format, and
the ``step`` type reads the structure out of a STEP file (see :ref:`assembly_step`).
The ``urdf`` type reads a robot description as an assembly directly
(see :ref:`assembly-urdf`), ``gltf`` a glTF scene (see :ref:`assembly-gltf`), ``ifc`` an
IFC model (see :ref:`assembly-ifc`), and
``f3d`` and ``pvz`` a Fusion design and a Creo View package (see :ref:`assembly-f3d-pvz`). A format an engine's plugin package implements is named
through that package -- ``sim-mujoco:mjcf`` for a MuJoCo model, which is also a
:ref:`scene <scenes>` type, the section that declares it being what decides which
it is.
The ``path`` parameter specifies the source file path, and the ``parameters`` section allows for defining parameters that can be used within the assembly.
The source file does not have to be a part of the package: ``fileFrom`` and
``fileUrl`` pull it from a remote location on first use, exactly as they do for
:ref:`parts` (see :ref:`files`). This holds for every assembly type -- a vendor's
STEP assembly is declared with its URL and read from there.

``timeout`` is for an assembly that is known to be slow. PartCAD waits five
minutes for the daemon to say *something* while it works, and one large assembly
built or rendered in a sandbox can say nothing for longer than that; one that
declares ``timeout: 1800`` is waited on for half an hour instead, for as long as
it is being worked on. Be generous: when it runs out, ``pc`` gives up, and what
the daemon was working on for it :ref:`is stopped and lost <timeout-lost>`.
It never shortens the wait, and it does not change the assembly's cache key. Declaring it also marks the assembly as slow:
``--fast-only`` leaves it out of a render, a test or a listing, which is what a
sweep over a large tree in CI wants (see :ref:`fast-only`). A scene takes the
same key.

``dependencies`` is for the files the source file pulls in by itself -- a Jinja
macro file, another ``.assy`` it includes. The parts and assemblies an ``assy``
file links to need no listing there: an assembly's cache key covers theirs, so
editing one of them rebuilds every assembly using it. The same holds for the
sketch of an ``extrude`` or ``sweep`` part, and for the assembly a ``compound``
part is made from.

.. _assembly-ports:

Ports and interfaces of an assembly
===================================

An assembly is connected to other things the way a part is: by its ports, and by
the interfaces those ports belong to (see :ref:`interfaces`). What it does not
have is a part's way of getting them. A part is one solid and says where its
ports are on it; an assembly is made of parts that already carry ports, already
placed -- and an assembly's port is one of those, seen from outside.

So an assembly does not state a coordinate somebody worked out by hand. It says
which one it means:

.. code-block:: yaml

  assemblies:
    motor-mount:
      type: assy
      map:
        # a port of a node, under a name of this assembly's choosing
        output: [bracket, TR-thru-3-opening-m3]
        # an instance of an interface a node implements, under a new instance
        # name; the interface itself is what it is
        mount: [bracket, nema-17-motor-bracket-3, outer]

The key is the new name. The value names what is being externalized: two
elements are **a node and one of its ports**, three are **a node, an interface it
implements and the instance of it**. Nothing else changes as a result: a mapped
port is a port of this assembly like any other, and a mapped interface instance
brings in exactly what an ``implements:`` of the same interface would have --
the same port names (``mount-3mm-thru-opening-m3``), the same freedom of
movement, and the same ancestors, so an assembly that externalizes an
``m4-thru-3`` can be connected as an ``m4-thru`` like anything else.

An interface built from parameters -- ``//pub/std/imperial/dimensional-lumber:cuboid``,
which a board implements under the size it was built with -- may be named without them, and then stands for the one
parametrization of it the node implements, as it does in a connection (see :doc:`/assy`): a map of a node whose size
the assembly's own parameters decide cannot spell the size. The long form, ``{node: apron, interface:
//pub/std/imperial/dimensional-lumber:cuboid}``, names the node's unnamed instance of it.

What the map does **not** do is rename an interface. The interface is read off
the node and kept: it is a contract, and an assembly is in no position to
restate one. The *instance* name is the assembly's to choose, because an
instance is a place rather than a kind -- the bracket calls it ``outer``, and the
mount it is part of calls it ``mount``.

Which nodes can be named
------------------------

The first element is the **node name from the Assembly YAML file** -- a link's
``name:``, or the part or assembly name where the link has none (see
:doc:`/assy`) -- and not the name of the part. An assembly places the same part
six times; five of those are not the one being externalized.

The anonymous ``links:`` containers an ASSY file is built out of contribute
nothing to the name: they are the file's own structure rather than things, so
every node is named exactly as the file names it however deeply the file nests
it. A node inside a *named* container is reached through it, with ``/``::

  map:
    left-foot: [frame/bracket, L-30mm-slotted-3mm-thru-opening-m4]

A node name may be written in terms of the assembly's own parameters, the way
``ports:`` and ``implements:`` may be -- ``map: {mount: ["%which%", handle]}`` --
which is how an assembly parametrized by what it holds externalizes the right
one.

A sub-assembly that some package declares is a different matter: it is an object
with a boundary of its own, and the map does not reach inside it. To reach a
port in there, that sub-assembly externalizes it and this one maps *that*. A
boundary is crossed one object at a time, which is what keeps an assembly free
to be rearranged inside without breaking whatever connects to it.

What a map cannot say
---------------------

Some of an assembly's connections are not a port of anything inside it -- the
face a fixture is clamped by, a datum the whole product is aligned to. Those are
declared the way a part declares them, with ``ports:`` and ``implements:``,
which an assembly takes in exactly the same spelling as :ref:`parts`.

The two are read in order: the map first, then ``ports:``, then ``implements:``.
So a declaration may refer to what the map produced -- an ``implements:``
instance may sit at a mapped port instead of at a coordinate:

.. code-block:: yaml

  assemblies:
    motor-mount:
      type: assy
      map:
        output: [bracket, TR-thru-3-opening-m3]
      implements:
        my-mounting-face:
          front: { port: output }   # where the map put it

A ``ports:`` entry that uses a name the map already produced wins, and says so
in the log: two things under one name is a mistake worth hearing about.

The boundary
------------

What an assembly externalizes is what it *has*, everywhere: ``pc info`` lists
those ports, the viewer marks them, ``pc design render --with-ports`` draws them, a
``connect:`` in an ASSY file reaches them, and ``pc search --interface`` finds
the assembly by them. What is inside it and not externalized is its own
business. An assembly that declares no ``map:``, no ``ports:`` and no
``implements:`` therefore has no ports at all -- which is the answer to "what
can I connect to this", not a failure. An alias or an enrich of one is the
exception: it has the ports of what it points at (see `References`_). ``pc design render --with-internals`` looks
inside one anyway, for finding the connection that went wrong (see :doc:`/cli`).

.. _map-own:

New names for what an object has
--------------------------------

An entry with no node names something the object has of its own, and gives it a
name that says what it is for. That is what a ``map:`` is for on a part, and on
an enrich of anything: its own is what it points at, the same geometry with the
same ports. Anything else's own is what it declares in ``ports:`` and
``implements:``. In the list form that is ``[<port>]``; the long
form spells out by key what the list form says by position -- ``node``,
``port``, or ``interface`` and ``instance`` -- and is the one that can name an
interface of the object's own, since ``[<interface>, <instance>]`` would read as
a node and a port.

The long form also places the new name *near* what it names rather than on it:
``moveX``, ``moveY`` and ``moveZ`` in millimetres and ``turnX``, ``turnY`` and
``turnZ`` in degrees, in the frame of what is named -- the moves, then the
turns, the way an interface's freedom of movement is applied. A leg cut to
length from a standard post knows where its own corners are; the desk it is for
says where on it an apron goes:

.. code-block:: yaml

  parts:
    leg:
      type: enrich
      source: //pub/std/imperial/dimensional-lumber:lumber
      with: {width: 4, height: 4, length: 29.25}
      map:
        top: [y1-x0-z1]            # a corner of the post, by what it is for
        apron:
          port: x1-y1-z1
          moveY: "%-0.75 * 25.4%"  # in from the edge, and written in terms of 'with'
        apron-turned:
          port: x1-y1-z1
          turnZ: 90

An interface instance is mapped the same way, and the result is a new instance
of the same interface: ``corner: {interface: m3-thru, instance: TL, moveX: -1}``
adds ``corner`` beside ``TL``.

The names a map gives are *added* to what the object has. An enrich of a part
keeps every port and interface of what it points at, as it does without a
``map:``, unless it declares ``ports:`` or ``implements:`` of its own or moves
the geometry with ``offset:`` -- the rule it has always followed. An assembly,
which has no ports but the ones it states, has the ones its map names.

**An alias takes no** ``map:``, of any kind of object. An alias is the object it
names under another name and nothing more, so a declaration that gives it names
of its own is refused, and so is the package's ``partcad.yaml`` in ``pc lint``
and the editor. Declare it ``type: enrich`` with the same ``source`` instead: an
enrich with no ``with:`` is the same object, and its ``map:`` means exactly what
the alias's used to.

An entry that names a port of what an enrich points at follows the enrich's
``offset:``, since the port moves with the geometry it is on.
One that declares ``scale:`` cannot map those ports at all: where a port is on
the scaled geometry is not something a map can say, and it is reported.

Other assembly types
--------------------

``map:`` is written for ``assy``, where the node names are the ones somebody
wrote in the file. It works for ``step``, ``gltf``, ``ifc``, ``f3d``, ``pvz`` and ``urdf``
assemblies as best it can -- the nodes are then the components, the meshes or the links,
named as the imported file names them, which is not something this package
controls. Where that does not fit, those assemblies state their ports the way a
part does, with ``ports:`` and ``implements:``.

.. _assembly-manufacturing:

**Manufacturing.** ``assy`` is the only manufacturing method an assembly has:
it is put together by following the instructions in its own Assembly YAML file,
rather than made the way a part is. Every assembly of type ``assy`` gets that
method with the type, so ``manufacturing`` never has to be spelled out:

.. code-block:: yaml

  assemblies:
    motor-mount:
      type: assy
      manufacturable: true
      # manufacturing: { method: assy } is implied by the type

Whether an assembly is *held to* that -- whether ``pc qual test`` checks that its
parts can be obtained and its connection instructions followed -- is what
``manufacturable`` says, exactly as for parts.

The optional ``offset`` parameter specifies the location of the assembly using an OCCT Location object.
See "Implementation Detail" for more information on the OCCT Location object.

An assembly's declaration has no ``location:``; it is reported as an unexpected property and ignored. To move
everything an ``.assy`` file holds, put ``location:`` at the top of that file.

Here is an example of an assembly definition:

.. code-block:: yaml

  assemblies:
    example_assembly:
      type: assy
      path: example.assy
      parameters:
        length:
          type: float
          default: 100.0
      offset: [[x_off,y_off,z_off], [x_rot,y_rot,z_rot], rot_angle]

In this example, an assembly named ``example_assembly`` is defined with a parameter ``length`` and an offset.

.. _assembly-urdf:

URDF
====

The ``urdf`` type uses a `URDF <https://wiki.ros.org/urdf>`_ file - the robot
description format of ROS - as an assembly directly, with no conversion step:

.. code-block:: yaml

  assemblies:
    robot:
      type: urdf
      path: <(optional) the source file path, "<assembly name>.urdf" by default>
      ignoreCollision: <(optional) true, or a list of link names; false by default>
      packagePaths: # (optional) roots to resolve "package://" mesh references against
        - <../meshes>
      strict: <(optional) fail on an unknown "<gazebo>" setting; false by default>

``pc add assembly urdf <path>`` writes that declaration for a URDF that is
already inside the package. ``pc import assembly <path>`` is the other choice:
it converts instead of declaring, leaving the package with an ``stl`` part per
link, an interface pair per joint and an ``.assy``, exactly as
``pc convert assembly -t assy`` does below. Both commands work the way they do
for a STEP file - ``add`` points at a file, ``import`` turns one into PartCAD's
own objects.

**One part per shape, in one flat list.** A link that has a single ``<visual>``
(or ``<collision>``) becomes the part ``<assembly name>/<link name>``. A link
that has several becomes a *sub-assembly* of one part each, named
``<assembly name>/<link name>/<element name or index>``. Every link is a direct
child of the assembly, placed where the joints between it and the robot's root
link put it with **every joint at its zero position**, and each shape keeps the
offset its own ``<origin>`` gave it. The result is the same in-memory
representation an `Assembly YAML`_ file produces, so everything else -
rendering, export, BoM, inspection - treats the two alike. The assembly is the
container that holds the links, the robot's root link included; it is not one
of them and carries no properties of its own.

The joint tree deliberately does not become nesting. A URDF's tree is its
*kinematics*, and an assembly is one static configuration of it, so a link
hanging off another says nothing that the link's own placement does not already
say - while nesting per joint would make an arm as deep as it has joints. The
kinematics are not lost: **every link carries the joint that moves it**, from the
link it hangs off, with the joint's axis, limits and dynamics (``pc info``
lists them), and a link on a fixed joint is welded to its parent, so the
assembly is the robot's mechanism without being converted (see :ref:`sim-urdf`).
The only nesting left is the one that means something, a link whose several
shapes group together.

Those parts are ordinary parts. ``pc ide view robot/forearm`` and
``pc design export -t step robot/wrist`` work on them like on any other. They are not
declared in ``partcad.yaml`` - the URDF is what declares them - so a package
handed one of these names builds the assembly that owns it first.

**Nothing is rewritten that does not have to be.** A ``mesh`` reference becomes
a part that reads the very file the URDF named (``package://``, ``file://`` and
paths relative to the URDF file are all resolved), for the mesh formats PartCAD
reads - ``stl``, ``obj``, ``step``, ``brep`` and ``3mf``. The ``<origin>`` that
places it becomes a PartCAD location, not a transform baked into a copy of the
geometry. A mesh ``scale`` is honoured: URDF reads mesh coordinates as metres
after scaling, PartCAD works in millimetres. Only ``box``, ``cylinder`` and
``sphere`` are generated, because there is no file to point at.

A link that states both a visual and a collision shape is built from the
**collision** one: that is what a simulator resolves contact against, and a
model that bothers to state both means it to be the physical shape.
``ignoreCollision: true`` reverses that for every link, and a list of link names
reverses it for those links only.

What a link says about its physics becomes **named PartCAD properties** of the
part, one property per URDF value and in PartCAD's own units: ``<inertial>``
becomes ``mass``, ``centerOfMass`` and ``inertia``, and the friction and contact
settings of a ``<gazebo>`` block become ``friction``, ``contactStiffness`` and
the rest. Its ``<material>`` becomes ``material`` and ``color``. Nothing is
stashed under a container of its own, nothing records the link's name or its
parent - the part *is* named after the link, and the joint tree is this very
file - and URDF that PartCAD has no property for stops the import rather than
being carried opaquely. ``strict`` extends that to ``<gazebo>``, whose
vocabulary is open and where an unknown setting is otherwise only reported.

The geometry a link was *not* built from is kept too, as the part
``<assembly name>/<link name>/<visual|collision>``: defined and exportable, but
not placed in the assembly. What cannot be represented at all (transmissions,
sensors, calibration references) is counted and reported; ``pc info`` shows the
tally.

The reverse direction is ``pc design export -t urdf``, which writes a ``.urdf`` file
plus a directory of the STL files it references, from any part or assembly, and
``pc convert assembly`` rewrites the package around the assembly and switches
its declared type:

.. code-block:: shell

  pc convert assembly -t assy robot   # urdf -> assy
  pc convert assembly -t urdf logo    # assy -> urdf

What an export writes into each link, how a URDF's joints become interfaces,
and what a round trip keeps and loses are in :ref:`sim-urdf`. Neither direction
of the conversion has an ad-hoc equivalent: ``pc adhoc convert`` refuses both
formats, because an ASSY file is a set of references to the parts of a package
and a URDF becomes a part per link - neither means anything without one.

Assembly YAML
=============

Here is an example of an assembly defined using `Assembly YAML`:

+---------------------------------------------------+-------------------------------------------------------------------------------------------------------------------------+
| Configuration                                     | Result                                                                                                                  |
+===================================================+=========================================================================================================================+
| .. code-block:: yaml                              | .. image:: https://github.com/partcad/partcad/blob/main/examples/produce_assembly_assy/logo.svg?raw=true                |
|                                                   |   :width: 400                                                                                                           |
|   # partcad.yaml                                  |                                                                                                                         |
|   assemblies:                                     |                                                                                                                         |
|    logo:                                          |                                                                                                                         |
|      type: assy  # Assembly YAML                  |                                                                                                                         |
|                                                   |                                                                                                                         |
|   # logo.assy                                     |                                                                                                                         |
|   links:                                          |                                                                                                                         |
|   - part: /produce_part_cadquery_logo:bone        |                                                                                                                         |
|     location: [[0,0,0], [0,0,1], 0]               |                                                                                                                         |
|   - part: /produce_part_cadquery_logo:bone        |                                                                                                                         |
|     location: [[0,0,-2.5], [0,0,1], -90]          |                                                                                                                         |
|   - links:                                        |                                                                                                                         |
|     - part: /produce_part_cadquery_logo:head_half |                                                                                                                         |
|       name: head_half_1                           |                                                                                                                         |
|       location: [[0,0,2.5], [0,0,1], 0]           |                                                                                                                         |
|     - part: /produce_part_cadquery_logo:head_half |                                                                                                                         |
|       name: head_half_2                           |                                                                                                                         |
|       location: [[0,0,0], [0,0,1], -90]           |                                                                                                                         |
|     name: {{name}}_head                           |                                                                                                                         |
|     location: [[0,0,25], [1,0,0], 0]              |                                                                                                                         |
|   - part: /produce_part_step:bolt                 |                                                                                                                         |
|     location: [[0,0,7.5], [0,0,1], 0]             |                                                                                                                         |
+---------------------------------------------------+-------------------------------------------------------------------------------------------------------------------------+

The example above shows an assembly created using ``Assembly YAML``.
Other methods to define assemblies are coming soon (e.g. using ``CadQuery`` or ``build123d``).
The assembly file syntax is described in the ``Assembly YAML`` section of this documentation.

.. _assembly_step:

STEP
====

A STEP file that carries an assembly structure already says what an assembly
says: a tree of named components, each placed by a transform. The ``step`` type
reads it and uses it as the assembly itself, with no intermediate file:

.. code-block:: yaml

  assemblies:
    gearbox:
      type: step
      path: <(optional) the source file path, "{assembly name}.step" otherwise>
      precision: <(optional) decimal places each component's placement is rounded to, 5 by default>

``pc add assembly step <file>.step`` writes that declaration for an existing
file.

Every component of the STEP file becomes an ordinary PartCAD part, named
``<assembly name>/<component name>``. Those parts are inspected, rendered,
exported and referenced from other assemblies like any other part -- they are
simply declared by the STEP file rather than by ``partcad.yaml``:

.. code-block:: shell

  pc ide view :gearbox                # the assembly
  pc ide view :gearbox/output_shaft   # one component of it

They are listed with the parts the package declares -- by ``pc list parts``,
``pc list all``, the IDE's explorer, ``pc search`` and the MCP server's ``list``
tool -- before anything has built the assembly. Listing them reads the STEP
file, once: what it makes is cached under the file's content, the declaration
and the code that reads it (in the same cache as every other artifact, so
``--cache-bypass`` and the ``cache*`` settings apply), so a listing of a package
whose files have not changed reads none of them, and an edited file is read
again. A part the package declares under one of those names is the one listed,
and the one the assembly places. The same is true of every other assembly or
scene type that makes parts of its own file -- :ref:`glTF <assembly-gltf>`,
:ref:`IFC <assembly-ifc>`, :ref:`URDF <assembly-urdf>`, :ref:`f3d and pvz
<assembly-f3d-pvz>`, and every other ``import:`` type, including the ones a
package declares itself.

Components that are the same geometry in several places are recognized as one
part placed several times, which is what makes the bill of materials come out
right.

A part is usually one solid (see :ref:`parts-and-assemblies`), so a component
the file draws as several solids and nothing else -- a group of components the
file places, or one ``PRODUCT`` of several bodies -- is a nested assembly of a
part per solid, under the component's name: ``<component name>_solid1``,
``<component name>_solid2`` and so on. A whole file with no structure of its own
that is several solids -- a sensor and its bracket, a hanger and its bolts,
which many manufacturers' files are -- is read the same way, as one nested
assembly. What the file says of the component goes with it (see
:ref:`assembly_step_products`). A group's own components are read as the solids
it places, not one by one, unless the file states how they move (see
:ref:`assembly_step_kinematics`). A component with anything beside its solids (a
face, a shell no solid bounds, an edge or a point of no solid) is not taken
apart, so that nothing the file holds is dropped, and is judged as the part it
is. Read as a part (``pc import part``, a ``step`` part), a file is always the
one part it holds, whatever it is made of.

.. _assembly_step_whole:

A sub-assembly as one part
--------------------------

What a ``step`` assembly places is its parts, and a nested assembly is how
they are put together. Some of what a file draws as several solids is wanted
whole all the same -- a part made in one piece of two materials, which the file
draws as two bodies, or a sub-assembly bought as one thing and placed as one in
an assembly of your own. So every nested assembly is also a part,
``<assembly name>/<its name>``, named as the link that places it is:

.. code-block:: yaml

  assemblies:
    sensor-mount:
      type: step             # draws 'sensor' as the two bodies of a moulding
  parts:
    sensor:
      type: alias
      source: sensor-mount/sensor   # the two bodies, as one part

That part is the compound of what the nested assembly places (see
:ref:`part-compound`), at the nested assembly's own origin rather than where
the file puts it, and is what the file says the component is: a component the
file says is bought is bought as this part, whose SKU is all of it. It is made
only when it is asked for, and nothing lists it -- ``pc list parts`` and the
IDE's explorer name what the assembly places -- so it is had by its name. A name
a part of the assembly has already is that part's; of several nested
assemblies of one name, the first in the file has it.

Nothing is written into the package: the geometry PartCAD extracts for each
component is derived data and lives in PartCAD's own internal state directory.
The source file itself does not have to be in the package either -- with
``fileFrom``/``fileUrl`` (see :ref:`files`) a vendor's STEP assembly is declared
by its URL and downloaded the first time it is used:

.. code-block:: yaml

  assemblies:
    gearbox:
      type: step
      fileFrom: url
      fileUrl: https://example.com/vendor/catalog/gearbox.step

Compared to ``pc import assembly``
----------------------------------

``pc import assembly`` reads the very same file with the very same reader, but
it is a one-shot conversion: it writes a STEP file per component and an
``Assembly YAML`` file into the package, and from then on the package owns them
and the original file is never consulted again.

Use ``type: step`` when the STEP file is to remain the source of truth: a
vendor's file, a file regenerated by another CAD tool, or a file pulled from a
URL. Every change to it is picked up on the next use, and nothing has to be
kept in sync by hand.

Use ``pc import assembly`` when the structure is to be taken over: the resulting
parts and ``.assy`` file are ordinary package content that can be renamed,
re-arranged, given interfaces and connections, or replaced part by part.

The same holds for a glTF file (see :ref:`assembly-gltf`): ``pc import assembly
scene.glb`` writes a ``.glb`` per mesh, each an ordinary ``gltf`` part, and an
``.assy`` that places them.

.. _assembly_step_products:

What the file says of its parts
-------------------------------

A STEP file says more of each component than its shape and its name: what it
calls a ``PRODUCT`` -- the definition a component is an instance of -- is
described in the PDM entities every application protocol shares (the PDM Schema
Usage Guide, and the CAx-IF Recommended Practices built on it), and a
``type: step`` assembly makes each of its parts what its ``PRODUCT`` says it is.
``PRODUCT`` is the file's word for it: what the file describes that way becomes
a part, or a nested assembly (see :ref:`parts-and-assemblies`).

===============================================  ===================================================
the file states, of a ``PRODUCT``                the part made of it has
===============================================  ===================================================
its ``PRODUCT`` id -- its part number -- its     ``stepProduct``: ``id``, ``version``,
version, the categories that list it, the        ``categories``, ``organizations`` (by role) and
organizations it is assigned to, and its         ``attributes``, as the file states them;
user-defined attributes                          ``pc info`` shows them
that it is ``.BOUGHT.``, from an organization    ``vendor:`` that organization and ``sku:`` its part
in a supplier's role (``supplier``,              number, so that ``pc bom`` and ``pc supply`` order it
``manufacturer``, ``vendor``, ``wholesaler``)    (see :ref:`procurement`)
its ``density`` (a ``material property``), in    ``properties.physics.density`` in kg/m³, which is
whatever units the file states                   what weighs it (see :ref:`properties`)
its geometric validation properties: the         ``validation:``, which ``pc qual test`` holds its
``volume`` and ``centroid`` its writer measured  geometry to (see :ref:`test-validation`)
===============================================  ===================================================

A component the file draws as several solids is a nested assembly of a part
per solid (see :ref:`assembly_step`). The nested assembly has the component's
``stepProduct``, and each solid is weighed at the density the file states for
the component. A nested assembly is not ordered by name (see
:ref:`procurement`): what an assembly orders is the parts it places, so a
component that is bought is ordered as its solids. Each is one item of the
component's SKU, with its ``vendor:`` and ``sku:``, an ``item_in_sku:`` named by
its geometry and its look -- so the same solid of the same component is one
item whichever file, and whichever name in it, it comes from -- and, as
``count_per_sku:``, how many of that solid the component is made of. Ordering
it once gets every solid of it, and a component placed twice, from one file or
two, is ordered twice. Two components' solids of one geometry are two parts
where their part numbers, densities or suppliers differ. What the file measured
of the component is of all of its solids, which no one of them is: it is what
the nested assembly as one part (see :ref:`assembly_step_whole`) is held to,
and that part is bought by the component's ``vendor:`` and ``sku:`` too.

What a file does not say, ``components:`` says, part by part, without taking the
parts over -- what one is made of, how it is made, the ports it connects by, a
tolerance, a description:

.. code-block:: yaml

  assemblies:
    gearbox:
      type: step
      components:
        housing:                     # the part 'gearbox/housing'
          manufacturing:
            method: subtractive
          properties:
            material: //pub/std/manufacturing/material/metal:al-6061-t6
          implements:
            gearbox-mount:
              m1: [[0, 0, 0], [0, 0, 1], 0]

Each entry adds to the declaration of the part it names; ``properties`` are
merged one level deep, so a material added keeps the density the file states.
It may not change what the part *is* -- its ``type``, its ``name`` or its
``path``, which are the file's -- and an entry naming a part the file does not
make is reported. A package that wants a part to be something else altogether
declares it under the same name in ``parts:``: the assembly then places the
package's part, and that is the one listed. The same ``components:`` works on
every ``import:`` type.

AP242 edition 2 can say how two occurrences are **mated** -- bolted, welded,
glued, pressed, riveted (the *mating structure*, ISO/TS 10303-1815: a ``mated
assembly occurrence relationship`` and its ``mating types``). A part the file
mates to another is connected to it, rigidly: the connection says what holds
it, which is what an assembly that is to be made has to say of each of its
parts (see :ref:`test-connectivity`), it moves with the part it is mated to, and
``pc info`` lists the matings. It places nothing; the file's placement does.
AP242's **assembly constraints** (ISO 10303-109: coaxial, incident, parallel,
at a distance) are counted and reported, not kept: they say how the parts were
mated in the CAD tool that wrote the file, and none says which occurrence of a
product it is about without the representation relationships around it. No CAD
tool is known to write either, and nothing about them is a CAx-IF practice yet;
the kinematics below is what tools write to say how parts move.

The facts are read by ``wrappers/step_products.py``, and written into the parts
by ``AssemblyFactoryStep._part_config``. ``examples/produce_assembly_step`` is a
supplier's assembly of a plate and two cap screws stating all of them, used as
it is and imported.

.. _assembly_step_kinematics:

A STEP file that says how it moves
----------------------------------

AP242 (ISO 10303-242) can carry an assembly's **mechanism** besides its
placements: the kinematics of ISO 10303-105, *Kinematics*, which group the
components into *links*, each one rigid body, and join two links in each
*pair*, which is a frame on either link and the motion between the two frames.
Both ways of using a STEP file read it, and lay it out the same way
(``partcad.step_mechanism``):

* every link is an assembly of its own, holding its parts where the file draws
  them; the base link of the product's mechanism is placed at the origin, and
  every other link is joined (see :ref:`joints`) to the link nearer the base by
  the pair between them, its kind, its axis and its range as the joint's own;
* where the file draws a pair is where its joint starts, so every link still
  comes in where the file draws it; a pair whose two frames disagree with that,
  or that is drawn outside its own range, is reported;
* a pair whose freedoms are bounded one by one -- a spherical pair's yaw, pitch
  and roll, a planar pair's two moves and turn -- keeps each freedom's range,
  in the order the file bounds them;
* the mechanism of a sub-assembly, which no pair joins to the base, moves with
  the link that holds the sub-assembly: it is welded to it. The parts no link
  holds are placed where the file draws them;
* a named pose (a ``MECHANISM_STATE_REPRESENTATION``) is reported and not
  kept by ``pc import assembly``. A ``type: step`` assembly is built in one when
  it is asked for by its name, ``<assembly>;pose=<name>``: each joint starts at
  the pose's values, and each link is placed where they put it, carried by the
  links it is joined to. ``pc info`` lists the poses.

``pc import assembly`` writes that into the package: an assembly per link,
``<file>/links/<link>.assy``, and a top-level ``.assy`` that *connects* them.
The link nearer the base implements the interface ``<file>/pair-socket`` at the
pair's frame on it, the moving one ``<file>/pair-plug``, and the connection's
``motion:`` says the rest -- or, for a pair bounded freedom by freedom, the
moving link implements a plug of the pair's own, ``<file>/pairs/<pair>``,
declaring each freedom as a parameter with its range, and the connection names
them in ``dof:`` where their order is not the one the kind implies. A weld is a
connection that keeps nothing free.

Importing the same file again writes over the link files the last import
wrote, and no others: a link's ``.assy`` starts with a comment saying the import
wrote it, and one that does not, or that another declaration of the package also
names, stops the import before it writes anything into the package -- the parts
are read outside it, and copied in only once nothing is in the way. So does an
interface of a name the import gives one, unless a link the last import wrote
says the import declared it: each link's file records the interfaces the import
had it implement, and one added to its declaration by hand is somebody else's.
An interface the last import declared and this one does not -- the plug of a
pair the file no longer bounds freedom by freedom -- is removed, unless another
declaration of the package names it. The parts and the assembly's own ``.assy``
are written over as every ``pc import assembly`` writes them; an import of a
mechanism that fails before ``partcad.yaml`` declares its links puts back every
file it wrote, the parts included, and ``partcad.yaml`` as it was.

A ``type: step`` assembly builds the same layout every time it is used, with
nothing written: its children are the links, each a sub-assembly at the origin,
and each carries the joint that moves it. ``pc info`` lists the joints of
either, and ``pc design export -t urdf`` (or the MJCF and SDFormat exports of the
``sim-mujoco`` and ``sim-gazebo`` packages, which read a joint the same way)
writes the same links and joints for both -- the frames, the axes and the
ranges a simulator moves a mechanism by. Where a component's or the assembly's
product describes it, that is its ``desc``; ``pc import assembly --desc``
describes the assembly only.

Revolute, prismatic, cylindrical, screw, spherical, planar, universal,
unconstrained and rigid pairs are read, whether a pair is a simple record or a
complex one, and lengths and angles in whatever units the file's contexts
declare. The pair's six freedom flags decide which freedoms it keeps; a file
that leaves them unset gets the ones Part 105's text gives its kind. What has no
counterpart is left out, and the import says so of each: a pair that closes a
loop (PartCAD places each link once, against one already placed) and a higher
pair -- a cam, a gear, a rolling contact.

The reading is in ``wrappers/step_kinematics.py``, the layout in
``step_mechanism.py``, and what the import writes in
``actions/assembly/import_mechanism.py``. ``examples/feature_import`` uses one
both ways: an arm that turns on its base within 1.5 rad either side, carrying a
bracket whose bolts slide, from the `cadaclysm SDK
<https://github.com/rdeioris/cadaclysm-sdk>`_'s samples.

.. _assembly-gltf:

glTF
====

The ``gltf`` type uses a `glTF 2.0 <https://www.khronos.org/gltf/>`_ scene -- a
``.gltf`` with its buffers, or a ``.glb`` -- as an assembly, and keeps its node
tree:

.. code-block:: yaml

  assemblies:
    scene:
      type: gltf             # reads scene.gltf, or scene.glb
    kit:
      type: gltf
      fileFrom: url
      fileUrl: https://example.com/models/kit.glb

- a node that draws a mesh and has no children is a part, placed where the node
  puts it;
- a node with children is a sub-assembly, holding a part for its own mesh, if it
  draws one, and its children; a node drawn many times by
  ``EXT_mesh_gpu_instancing`` is a sub-assembly holding a part per copy;
- a node that does neither is left out, as is one ``KHR_node_visibility`` hides.

Each distinct mesh is one part, ``<assembly name>/<mesh name>``, placed as many
times as the scene draws it, which is what makes the bill of materials come out
right. Its geometry is a ``.glb`` holding that mesh and its materials and nothing
else, written to PartCAD's internal state directory, and the part is a ``gltf``
part read from it (see :ref:`gltf-files`) -- a solid per closed piece of the
mesh, each face in its material's colour. What a node does to its mesh that a
placement cannot -- scale it, stretch it, mirror it -- is made into that mesh's
file instead, so a mesh scaled two ways is two parts.

The compressed glTF the web delivers -- Draco, meshoptimizer, quantized and
instanced -- is read as the ``gltf`` part type reads it. Animations, skins and
morph targets are not: the assembly is the scene as its nodes place it, and what
it leaves out is reported.

``pc add assembly gltf scene.glb`` writes the declaration for an existing file,
and ``pc import assembly scene.glb`` converts the file into the package's own
parts and ``.assy`` instead (see the comparison under :ref:`assembly_step`).

.. _assembly-ifc:

IFC
===

The ``ifc`` type uses an `IFC <https://technical.buildingsmart.org/standards/ifc/>`_
model -- the elements of a building or a plant -- as an assembly:

.. code-block:: yaml

  assemblies:
    plant-room:
      type: ifc              # reads plant-room.ifc

Every element of the file that is a thing of its own - a wall, a beam, a pipe
segment, a fitting, a valve - is a part, ``<assembly name>/<element name>``,
placed where the file places it, side by side in one list. The spatial structure
(the site, the building, the storeys and spaces) is where the elements are and
not one of them; an opening is cut out of the element it is in; a virtual
element is not built. Each part's geometry is an IFC file holding that element
alone - its geometry and its type's, its material, property sets, styles, ports
and openings, at its own origin - written to PartCAD's internal state directory,
and the part is an ``ifc`` part read from it (see :ref:`IFC files <ifc-files>`), so
``pc info`` of one shows what the file says of the element. Each part declares
the ports its element has, where the file states them, each turned to face into
the part as every PartCAD port does: an IFC port faces out of its element.

A part is usually one solid (see :ref:`parts-and-assemblies`), so an element
drawn as several bodies -- what a manufacturer sells as one thing and writes as
one ``IfcBuildingElementProxy`` holding a hanger and the bolts through it -- is
a nested assembly of a part per body, ``<element name>_solid1`` and on, each the
element's file read with the ``ifc`` part type's ``body`` parameter and so each
one solid. The element is still a part as well, ``<assembly name>/<element
name>``: its file read whole, for the few that are wanted whole (a moulding of
two materials), placed nowhere and listed nowhere, as a ``step`` assembly's
nested assemblies are (see :ref:`assembly_step_whole`). An element with anything
but solids in it is left whole, and so is one with ports, which belong to the
element rather than to one of its bodies.

``pc import assembly plant-room.ifc`` converts the file into the package's own
objects instead: an ``ifc`` part per element, under ``plant-room/``, each
declaring its ports, and a ``plant-room/<name>.assy`` that places them. An
element of several bodies is a nested assembly there as well, with a part per
body (each the element's file, with its ``body`` parameter declared) and the
element itself declared as a part beside them -- unless the element has the
assembly's own name, as the one element of a file named after it does, when the
assembly is that element. Where the
file connects two elements through their ports (``IfcRelConnectsPorts``), the
``.assy`` *connects* the two parts by those ports rather than placing each by
coordinates: the first part of each connected group is placed where the file
places it (``location:``), and every other one is connected to a part listed
before it (``connectPorts:``):

.. code-block:: yaml

  links:
    - part: plant-room/Pipe_A
      name: Pipe_A
      location: [[0.0, 0.0, 0.0], [0.57735, 0.57735, 0.57735], 120.0]
    - part: plant-room/Elbow
      name: Elbow
      connectPorts: {with: Inlet, name: Pipe_A, to: Outlet}
    - part: plant-room/Pipe_B
      name: Pipe_B
      connectPorts: {with: Inlet, name: Elbow, to: Outlet, toParams: {turnZ: -90.0}}
    - part: plant-room/Gate_valve
      name: Gate_valve
      connectPorts: {with: A, name: Pipe_B, to: Outlet, toParams: {moveZ: 3.0}}

Each part is declared with its ports where the file states them, each turned
round to face into the part (an IFC port faces out of its element), and ends up
exactly where the file puts it. PartCAD meets two ports face to face, along
one axis; a file states where each port is and which way it faces, and two that
it connects can still differ in two ways, which the connection says in its
``toParams`` (see :doc:`assy`):

- **turned about their axis** -- nothing in IFC makes two connected ports agree
  about which way is up, and an elbow turned about the pipe it is on goes another
  way. The turn the file has between them is ``turnZ``, in degrees;
- **apart along it** -- a gasket, a weld gap, a model drawn a millimetre short.
  That is ``moveZ``, in millimetres: positive for a gap, as it is wherever two
  ports face into their parts, and negative for two drawn into each other.

Anything else - two ports apart across their axis, or not facing each other -
is not a connection a part can be placed by as the file draws it: that part is
placed by its location instead, and a warning says how far off the two were. A
connection that closes a loop - two parts both placed by then - is stated as a
further joint (``alsoConnectPorts:``, see :doc:`assy`), which ``pc qual test``
checks.

An element made of layers of several materials - a wall of concrete and
insulation, an ``IfcMaterialLayerSet`` - is one part whose faces name no
material; ``pc info`` lists its layers. Parts made of layers are
`partcad/partcad#1059 <https://github.com/partcad/partcad/issues/1059>`_.

.. _assembly-f3d-pvz:

Autodesk Fusion and Creo View
=============================

The ``f3d`` and ``pvz`` types use an Autodesk Fusion design or a Creo View
package as an assembly the way ``step`` uses a STEP file, read without the
application that wrote it:

.. code-block:: yaml

  assemblies:
    enclosure:
      type: f3d            # reads enclosure.f3d
    gearbox:
      type: pvz
      path: vendor/gearbox.pvz

The file is converted to STEP, product structure and all, by the same cadmpeg
the ``f3d`` and ``pvz`` :ref:`part types <cad-files>` read with, and the tree is
read out of that the way a STEP assembly's is: a part per distinct body, named
after what the file called it where it called it anything, and a node per
placement of it. What the file does not show is not read -- a body its author
hid, the sketches and points beside the bodies -- and every part of the assembly
**requires a solid**, as those part types do: a body that did not come through
whole fails to build, by name, rather than leaving the assembly quietly a body
short.

The design's history does not survive, and neither do its joints, which the
conversion does not write into the STEP file it makes, though STEP has a place
for them (see :ref:`assembly_step_kinematics`): the assembly is the mechanism at
rest, as the file last placed it. cadmpeg 0.6.7 does not yet place a Fusion
component nested inside another component reliably, so a design with a deep
component tree can come out misplaced -- declare it as an ``f3d`` *part* to keep
its geometry as one shape.
Inventor (``.iam``) and SolidWorks (``.sldasm``) assemblies are not read: an
Inventor assembly names the files its parts are in, which cadmpeg deliberately
does not open, and cadmpeg 0.6.7 does not read a SolidWorks assembly's component
tree.

References
==========

It is also possible to declare assemblies by referencing other assemblies that are
already defined elsewhere. Both methods work the same way they do for
:ref:`parts`: an assembly takes parameters like anything else, so an assembly
with other values is another instance of the same assembly, and that is what an
``enrich`` of it asks for.

.. list-table::
  :header-rows: 1
  :widths: 10 50 40

  * - Method
    - Configuration
    - Description
  * - Alias
    - .. code-block:: yaml

        assemblies:
          <alias-name>:
            type: alias
            source: </path/to:existing-assembly>
    - Create a shallow clone of the existing assembly. For example, to make it
      easier to reference it locally.
  * - Enrich
    - .. code-block:: yaml

        assemblies:
          <enriched-assembly-name>:
            type: enrich
            source: </path/to:existing-assembly>
            with:
              <param1>: <value1>
    - Create an opinionated alternative to the existing assembly by setting
      some of its parameters, the same way a part is enriched.

Either one is joined by the ports of the assembly it points at -- the ones that
assembly's ``map:`` externalizes, under the same names -- as an alias or an
enrich of a part is. A chain of them, an alias of an alias or an enrich of an
alias, has the ports at the end of the chain. One that declares ``ports:`` or
``implements:`` of its own has those instead, as does an enrich that declares a
``map:`` (an alias takes none, see `New names for what an object has`_), and so
does one that moves the assembly with ``offset:``: the ports it points at would
no longer be where the assembly is.

Procurement
===========

Not every assembly has to be assembled: some are sold assembled, as a kit or as
a pre-built module. Such an assembly is declared purchasable the same way a part
is (see :ref:`procurement`):

.. code-block:: yaml

  assemblies:
    <assembly name>:
      # ...
      vendor: <(optional) the name of the vendor selling the assembly>
      sku: <(optional) the vendor's stock keeping unit (SKU) of the assembly>
      count_per_sku: <(optional) the number of assemblies in one SKU, 1 by default>

``vendor``, ``sku`` and ``count_per_sku`` have the same meaning as they do for
parts, with the assembly itself being what is ordered.

.. code-block:: yaml

  assemblies:
    gearbox:
      type: assy
      vendor: gobilda
      sku: "3103-0001-0001"  # shipped assembled

An assembly that has both ``vendor`` and ``sku`` set is considered purchasable,
and is not required to declare how it is manufactured: ``pc qual test`` only checks
that a supplier carries it. An assembly without them is manufactured by producing
its parts and putting them together, which requires everything it is procured
from -- its parts, and the sub-assemblies that are sold assembled -- to be
obtainable by itself.

Declaring an assembly purchasable does not stop it from being modelled and
rendered as usual: the links between its parts still describe what is inside the
box.

This is also where ``pc supply find`` and ``pc supply quote`` stop looking
inside. An assembly is otherwise procured as the objects it is made of, and the
same question is asked about each sub-assembly in turn: one that is sold
assembled is ordered as a single item, and one that is not is broken down
further. Pass ``--recursive`` to order the parts even where the assembly holding
them could have been bought whole -- for example to compare the cost of building
it against the cost of buying it.

.. code-block:: shell

  # A chassis that uses the gearbox above: the gearbox is quoted as one unit,
  # and everything nobody sells assembled is quoted as the parts it is made of
  $ pc supply quote //robot:chassis

  # Quote every part of the chassis instead, the gearbox taken apart too
  $ pc supply quote --recursive //robot:chassis

An assembly embedded in the parent's own source file (the nested ``links:`` of
an Assembly YAML file) is not an object of any package, so there is no name to
order it by. Such an assembly is always procured as its contents, and declaring
a vendor for it has no effect.
