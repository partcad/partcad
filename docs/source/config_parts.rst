#####
Parts
#####

==============
What a part is
==============


PartCAD has an ever-growing list of ways to define the part model:

- Basic shapes

  - ``cuboid``, ``cylinder``

- Files

  - `STEP <https://en.wikipedia.org/wiki/ISO_10303>`_
  - `BREP <https://en.wikipedia.org/wiki/Boundary_representation>`_
  - `STL <https://en.wikipedia.org/wiki/STL_(file_format)>`_
  - `3MF <https://en.wikipedia.org/wiki/3D_Manufacturing_Format>`_
  - `OBJ <https://en.wikipedia.org/wiki/Wavefront_.obj_file>`_
  - `glTF <https://www.khronos.org/gltf/>`_
  - `three.js JSON <https://threejs.org/>`_

- Scripts

  - `OpenSCAD <https://en.wikipedia.org/wiki/OpenSCAD>`_
  - `CadQuery <https://github.com/CadQuery/cadquery>`_
  - `build123d <https://github.com/gumyr/build123d>`_
  - `sdf <https://github.com/fogleman/sdf>`_


.. _parts:

=====
Parts
=====

Parts are declared in ``partcad.yaml`` using the following syntax:

.. code-block:: yaml

  parts:
    <part name>:
      type: <basic|scad|cadquery|build123d|chili3d|sdf|extrude|sweep|boolean
             |step|brep|iges|stl|3mf|obj|gltf|threejs|fcstd|f3d|sldprt|ipt|catpart|sat|pvz|usd|ifc
             |heightmap|pointcloud|voxels
             |kicad|compound|wall|alias|enrich|:<partType declared by this package>
             |<package>:<partType declared by that package>>
      desc: <(optional) textual description>
      url: <(optional) where to read about it: a product page, a datasheet, a standard>
      images: <(optional) the images this part was modeled from; see below>
      path: <(optional) the source file path, "{part name}.{ext}" otherwise>
      fileFrom: <(optional) "url" to download the source file instead of keeping it in the package>
      fileUrl: <(fileFrom=url only) the URL to download the source file from>
      # ... type-specific options ...
      offset: <(optional) OCCT Location object, e.g. "[[x_off,y_off,z_off], [x_rot,y_rot,z_rot], rot_angle]";
               any number in it may be an expression over the part's parameters, e.g. "%length / 2%">
      visual: <(optional) the part a picture of this one draws in its place; see "Visual" below>
      private: <(optional) true to keep this part to its package; see "Private objects">

      # The below syntax is similar to the one used for interfaces,
      # with the only exception being the word "implements" instead of "inherits".
      implements: # (optional) the list of interfaces to implement
        <interface name>: <instance name>
        <other interface name>: # instance name is implied to be be empty ("")
        <yet another interface>:
          <instance name>: <OCCT Location object> # e.g. [[x_off,y_off,z_off], [x_rot,y_rot,z_rot], rot_angle]
        <and another>:
          <instance name>: # "" for the unnamed one, whose ports keep their names
            location: <OCCT Location object> # or "port: <a port of this part>" instead
      # (optional) new names for ports and interface instances this part has:
      # for an enrich or an alias, those of what it points at. See
      # "New names for what an object has" under assemblies.
      map:
        <new port name>: [<port>]
        <new name>:
          port: <port>   # or interface: <interface> and instance: <instance>
          moveX: <(optional) mm>
          turnZ: <(optional) degrees>
      ports: # (optional) the list of ports in addition to the inherited ones
        <port name>: <OCCT Location object> # e.g. [[x_off,y_off,z_off], [x_rot,y_rot,z_rot], rot_angle]
        <other port name>: # [[x_off,y_off,z_off], [x_rot,y_rot,z_rot], rot_angle] is implied
        <another port name>:
          location: <OCCT Location object> # e.g. [[x_off,y_off,z_off], [x_rot,y_rot,z_rot], rot_angle]
          sketch: <(optional) name of the sketch used for visualization>
          selfScrew: <(optional) whether this port cuts its own way into what it is joined to, default: false>

      # What the shape this part produces reports about itself. See "Properties".
      properties: # (optional)
        material: <(optional) the name of the material this shape is made of>
        color: <(optional) "#RRGGBB" or "#RRGGBBAA">

        physics: # (optional) physical properties
          mass: ... # kg
          density: ... # kg/m^3, what the mass is computed from if 'mass' is not stated
          centerOfMass: [<x>, <y>, <z>] # mm, in the shape's own frame
          inertiaOrientation: [<roll>, <pitch>, <yaw>] # (optional) degrees
          inertia: # kg*m^2, about 'centerOfMass'
            ixx: ...
            ixy: ...
            ixz: ...
            iyy: ...
            iyz: ...
            izz: ...
          friction: ...        # coefficient, along 'frictionDirection'
          friction2: ...       # coefficient, across it
          frictionDirection: [<x>, <y>, <z>]
          contactStiffness: ... # N/m
          contactDamping: ...   # N*s/m
          minContactDepth: ...  # mm
          maxContactVelocity: ... # mm/s
          restitution: ...     # 0 is a dead stop, 1 a perfect bounce
          maxContacts: ...
          velocityDamping: ...
          selfCollide: <true|false>
          gravity: <true|false>

      # What this part contributes to every connection it takes part in.
      connect: # (optional)
        hold: <(optional) name of an interface, or the list of them, to hold this part by>
        holdInstance: <(optional) instance of each interface listed in "hold", in the same order>
        holdForceMin: <(optional) least force to hold this part with, in N, default: 3>
        holdForceMax: <(optional) most force to hold this part with, in N, default: 7>
        holdForce: <(optional) sets both "holdForceMin" and "holdForceMax">

Depending on the type of the part, the configuration may have different options.

``multiConnect`` says whether one instance of an interface may take more than
one object. It is ``false`` by default, because most joints are made once: a
stud takes one brick, a bolt hole takes one bolt, and two objects connected to
the same instance is a mistake ``pc qual test`` reports. Set it on the joints that
are not made once - a shaft carrying several parts along its length, a rail, a
bus bar:

.. code-block:: yaml

  interfaces:
    shaft:
      multiConnect: true

The ``threadStep``, ``selfScrew`` and ``multiConnect`` fields of an interface are inherited by the
interfaces that inherit it, and by the connections made through it. Two
interfaces that are connected have to agree on their thread unless one of them
cuts its own. See :doc:`/assy`.

The fields of the ``connect`` section are the defaults for the ``holdWith*`` and
``holdTo*`` fields of the ``how`` section of an Assembly YAML
``connect``/``connectPorts`` node. See :doc:`/assy`.

``images`` names the pictures a part was modeled from -- a technical drawing, a
photograph, a sketch -- as paths relative to the package. They are what
``pc design render -t readme`` puts beside the part, next to its own rendered image, so
that a reader of the README sees what the model was made to match. Assemblies,
sketches and interfaces take the same field, and it says nothing about how the
object is built: nothing reads these images but the README.

The ``properties`` section says what the shape this part produces is, as opposed
to ``parameters``, which say what is asked of the type that produces it. See
:ref:`properties` below.

See :ref:`location` for more information on the OCCT Location object.

.. _part-visual:

Visual
------

A part is what it is: the body ``pc qual test`` measures, a simulation collides with, an analysis meshes and an export
writes. Sometimes the right **picture** of it is something else, and ``visual:`` names the part a picture draws in
its place:

.. code-block:: yaml

  parts:
    wall:
      type: wall
      thickness: 100
      visual: wall-surface   # drawn as the one-sided surface of its face

    wall-surface:
      type: wall
      private: true          # geometry for a picture: nothing another package should build on

A wall in a floor plan is a solid with a thickness, and a plan draws it as a surface a room is seen into through
(this is ``//builtin/building:wall``). A part simplified to what a simulation collides with is drawn as the detailed
model it stands in for. A ``visual:`` is a reference to a part, written as an ASSY link writes one -- a name of this
package, ``:name``, ``//package:name``, with ``;parameter=value,...`` for an instance of it and ``%...%`` worked out
over this part's parameters -- and it may name a :ref:`private <private-objects>` part of the same package.
That is what lets every other package use the part: an assembly, an alias or an enrich in another package
places the public part, and it is drawn as its visual, private or not, because the visual is a reference the
part's own package wrote. What another package cannot do is name that private visual itself -- as a link, an
alias, or a ``visual:`` of its own.

**It is drawn only where a picture is drawn**, and only there:

- in the Digital Thread's **3D view**;
- in a ``render:`` file type whose implementation draws pictures: PartCAD's own SVG, PNG and JPEG (what the IDE's
  2D tab shows) and its videos. An implementation says so with ``visuals: true`` on its file type (see
  :ref:`visuals <output-visuals>`); one another package supplies draws each part as it is unless it says it too.

**Everywhere else the part is itself, and its visual leaves no trace**: in every export, in a DXF, in a
dimensioned drawing -- the IDE's Draft tab asks its drawing package for one of the parts as they are, whoever
implements it -- in every check ``pc qual test`` runs, in manufacturability, in an analysis, in a route, in a bill of
materials and in a simulation. The substitution is made on the way to a picture and kept nowhere else; a picture
is cached under the visuals it drew, so a picture of a part whose visual changed is drawn again.

What is drawn:

- The visual is asked for with **this part's own values** of every parameter it declares too, and the ones its
  reference names on top: a wall 4200 mm long is drawn as a surface 4200 mm long, in the wall's colour.
- It is drawn **where this part is**, as its own declaration builds it (its own ``offset`` included). The part keeps
  its name, its link, its placement and its ports: what the 3D view selects, and what a filter and a callout name.
- An ``alias`` or an ``enrich`` of a part with a visual is drawn as that visual, moved by its own ``offset``; one
  that scales the part is drawn as itself.
- A visual's own ``visual:`` is not followed, and a visual that cannot be had is reported and the part drawn as
  itself.

.. _basic_parts:

Basic shapes
------------

A part that is one primitive solid is declared by its dimensions alone, with
nothing to read and no script to run:

.. code-block:: yaml

  parts:
    <part name>:
      type: basic
      desc: <(optional) textual description>
      url: <(optional) where to read about it: a product page, a datasheet, a standard>
      # The below are mutually exclusive options
      cuboid: <(optional) edge size of a cube>
      cuboid: [<size along X>, <size along Y>, <size along Z>]  # alternative syntax
      cylinder: <(optional)>
        radius: <radius>
        height: <height, along Z>
      offset: <(optional) where to put it, as for any other part>

There must be exactly one field ``cuboid`` or ``cylinder``. Both solids are
built **centred on the origin**, the way build123d's ``Box`` and ``Cylinder`` and
CadQuery's ``box`` and ``cylinder`` are: a cylinder of height 10 runs from
``z = -5`` to ``z = 5``. A part is one solid, so it is placed the way any other
part is, by its ``offset`` (see :ref:`location`), which also turns it. Every
dimension, and every number in the ``offset``, may be an expression over the
part's ``parameters`` (see :ref:`parameters`), which is how a basic part is made
parametric:

.. code-block:: yaml

  parts:
    spacer:
      type: basic
      parameters:
        length:
          type: float
          default: 10
      cylinder:
        radius: 4
        height: "%length%"
      # Standing on the XY plane, whatever its length.
      offset: [[0, 0, "%length / 2%"], [0, 0, 1], 0]

A basic part is a homogeneous body, so it takes the ``material``, ``color`` and
``tolerance`` parameters.

Neither a basic part nor a basic sketch (see :ref:`sketches`) is built with a CAD
kernel: PartCAD writes its BREP itself, in milliseconds and without starting a
CAD sandbox. It is still the solid OCCT would have built from the same numbers,
and it renders, exports, measures and takes part in a boolean like one.

.. _boolean_parts:

Booleans
--------

A part may be two other parts combined, by the material both occupy, the
material either occupies, or the material only one of them occupies:

.. code-block:: yaml

  parts:
    <part name>:
      type: boolean
      operation: <and|or|xor>
      parts: [<the first part>, <the second part>]
      whole: <(optional) true to combine them by their solids, not by their volume>

Each of the two ``parts`` is a reference, resolved against the package the way
any reference is (``bracket``, ``:bracket``, ``//pub/acme:bracket;size=4``), so
either may be a part of another package, or one named with parameters.

**By volume**, the default, the operation is what a CAD system means by a
boolean: ``and`` is the material both parts occupy, ``or`` the material either
occupies, fused into one solid where the two touch or overlap, and ``xor`` the
material exactly one of them occupies -- each part with the other cut out of it,
side by side.

**By whole solids** (``whole: true``) each part is the set of its solids, and a
solid of one is *in* the other when it lies wholly inside it. Nothing is cut:
``and`` keeps the first part's solids that are in the second; ``or`` keeps all
of the first's, and the second's that are not in it; ``xor`` keeps the first's
that are not in the second, and the second's that are not in the first. That is
how one piece of a model made of several touching pieces is taken out of it --
a pinch bolt out of a hub's STEP file -- with a box around it, which by volume
would cut a slice of the hub along with the bolt. ``xor`` with what was taken
out is then the rest of the model, without it:

.. code-block:: yaml

  parts:
    hub-as-modelled:     # the vendor's file: the hub's body and its two pinch bolts
      type: step
      path: hub.step
    around-the-bolts:
      type: basic
      cuboid: [20, 12, 12]
      offset: [[0, 18, -10], [0, 0, 1], 0]
    pinch-bolts:
      type: boolean
      operation: and
      parts: [hub-as-modelled, around-the-bolts]
      whole: true
      parameters:
        material: {type: string, default: "//pub/std/manufacturing/material/metal:steel-1045"}
    hub-body:
      type: boolean
      operation: xor
      parts: [hub-as-modelled, pinch-bolts]
      whole: true
      parameters:
        material: {type: string, default: "//pub/std/manufacturing/material/metal:al-6061-t6"}

Every face and solid of the result is in the colour, material and finish it was
in in the part it came from (see :ref:`cmf`), carried through OCCT's history of
the operation. Where a solid of the result is a piece of both -- what ``and``
and ``or`` make by volume -- it is made of what the first part is made of, and so
is a face the two parts had in the same place. A face keeps its colour and finish
but not a material: what a face is made of is the solid it bounds. The part's own
``color``, ``material`` and ``finish`` parameters then complete what is left
unset, as any part's do -- or, with ``sourceCmf``, replace what the two parts
said. A boolean is not one homogeneous body, so it takes no ``tolerance``.

The operation runs in the Python sandbox, as an extrusion does, and the result
is cached under the two parts' own keys: editing either builds it again.

CAD Scripts
-----------

Define parts with CodeCAD scripts using the following syntax:

.. code-block:: yaml

  parts:
    <part name>:
      type: <scad|cadquery|build123d|chili3d|sdf>
      cwd: <alternative current working directory>
      showObject: <(optional) the name of the object to show using "show_object(...)">
      patch:
        # ...regexp substitutions to apply...
        "pattern": "repl"
      pythonRequirements: <(python scripts only) the list of dependencies to install>
      javascriptRequirements: <(JavaScript scripts only) the list of npm dependencies to install>
      javascriptVersion: <(JavaScript scripts only) Node.js major version, overriding the package's>
      chili3dVersion: <(Chili3D parts only) the version of Chili3D, overriding the package's>
      dependencies: # (optional) the list of filenames the caching logic checks for changes
        - <file1.py>
        - <file2.dat>
      parameters:
        <param name>:
          type: <string|float|int|bool>
          enum: <(optional) list of possible values>
          min: <(optional, int and float only) the smallest value>
          max: <(optional, int and float only) the largest value>
          default: <default value>

+--------------------------------------------------------------------------------------+---------------------------+-------------------------------------------------------------------------------------------------------------------------+
| Example                                                                              | Configuration             | Result                                                                                                                  |
+======================================================================================+===========================+=========================================================================================================================+
|                                                                                      | .. code-block:: yaml      | .. image:: https://github.com/partcad/partcad/blob/main/examples/produce_part_cadquery_primitive/cylinder.svg?raw=true  |
|| `CadQuery <https://github.com/CadQuery/cadquery>`_ or                               |                           |   :width: 128                                                                                                           |
|| `build123d <https://github.com/gumyr/build123d>`_ script                            |   parts:                  |                                                                                                                         |
|| in ``src/cylinder.py``                                                              |     src/cylinder:         |                                                                                                                         |
|                                                                                      |       type: cadquery      |                                                                                                                         |
|                                                                                      |       # type: build123d   |                                                                                                                         |
+--------------------------------------------------------------------------------------+---------------------------+-------------------------------------------------------------------------------------------------------------------------+
|| `OpenSCAD <https://en.wikipedia.org/wiki/OpenSCAD>`_ script                         | .. code-block:: yaml      | .. image:: https://github.com/partcad/partcad/blob/main/examples/produce_part_openscad/cube.svg?raw=true                |
|| in ``cube.scad``                                                                    |                           |   :width: 128                                                                                                           |
|                                                                                      |   parts:                  |                                                                                                                         |
|                                                                                      |     cube:                 |                                                                                                                         |
|                                                                                      |       type: scad          |                                                                                                                         |
+--------------------------------------------------------------------------------------+---------------------------+-------------------------------------------------------------------------------------------------------------------------+

Chili3D scripts
^^^^^^^^^^^^^^^

`Chili3D <https://github.com/xiangechen/chili3d>`_ scripts are JavaScript, not
Python, and live in ``.chili`` files:

.. code-block:: yaml

  parts:
    cube:
      type: chili3d

A ``.chili`` file is an ES module. PartCAD runs it in a sandboxed Node.js with
the Chili3D API already loaded, and takes whatever the script hands back as the
part. These are available as globals:

``chili3d``
  the Chili3D module namespace (``Plane``, ``XYZ``, ...)

``shapeFactory``
  a ready-made ``new chili3d.ShapeFactory()``

``wasm``
  the OCCT WebAssembly kernel, for what the high-level API does not cover

``show(...)``
  declare a shape (or an array of them) to be the part's result

``show_object(...)``
  an alias of ``show``, so a script reads like its CadQuery counterpart

``parameters``
  the part's build parameters, also injected as globals by name

.. code-block:: javascript

  const { Plane, XYZ } = chili3d;

  const box = shapeFactory.box(Plane.XY, 10, 10, 10).value;
  const hole = shapeFactory.cylinder(XYZ.unitZ, new XYZ(5, 5, 0), 3, 10).value;

  show(shapeFactory.booleanCut([box], [hole]).value);

A script that does not call ``show()`` may instead export its result as
``default``, ``shape``, ``result`` or ``part``. Either way the shape may be a
raw ``TopoDS_Shape``, the ``Result`` the Chili3D API returns, or the ``IShape``
inside it - PartCAD unwraps all of them, and reports the error a failed
``Result`` carries rather than producing an empty part.

The script is evaluated inside the PartCAD sandbox, so ``import`` works the way
it does in any Node.js project: by name for anything the package declares under
``javascriptRequirements``, and relative for a file next to the script.

.. code-block:: yaml

  javascriptRequirements:
    - "seedrandom@3.0.5"

Choosing versions
~~~~~~~~~~~~~~~~~

``javascriptVersion`` names the Node.js major version to render on, and
``chili3dVersion`` the version of Chili3D to render with. Both may be set on the
package and overridden on an individual part:

.. code-block:: yaml

  javascriptVersion: "22"
  chili3dVersion: "1.1.2"

  parts:
    cube:
      type: chili3d
    older_cube:
      type: chili3d
      chili3dVersion: "1.0.20"

``chili3dVersion`` takes an exact version, or any range or tag npm accepts
(``"^1.1"``, ``"latest"``). Naming ``chili3d`` under ``javascriptRequirements``
does the same thing; where both are given the dedicated option wins, and a
part's choice wins over its package's. Note that not every Chili3D release
publishes the WebAssembly kernel PartCAD needs - one that does not fails with a
message naming the version.

Unlike the Python script types, where PartCAD pins CadQuery and build123d and
overrides a package that asks for a different version, this really is the
package's choice. A Node.js sandbox is identified by the set of dependencies it
holds, so a package on its own Chili3D gets an environment of its own and
changes nothing for any other package - or for another part of the same one.

Two notes on how this differs from the Python script types:

* ``patch`` expressions are JavaScript regular expressions rather than Python
  ones. The syntax is nearly identical, but the replacement follows JavaScript's
  rules: a capture group is referenced as ``$1`` where Python would write
  ``\1``, and a literal dollar sign is written ``$$``.
* Chili3D is an input format only. A part can be *defined* by a ``.chili``
  script and then exported to STEP, STL, 3MF and everything else PartCAD
  writes, but no exporter produces a ``.chili`` file.

.. _cad-files:

CAD Files
---------

Define parts with CAD files using the following syntax:

.. code-block:: yaml

  parts:
    <part name>:
      type: <step|brep|iges|stl|3mf|obj|gltf|threejs|fcstd|f3d|sldprt|ipt|catpart|sat|pvz|usd|ifc|heightmap|pointcloud|voxels>
      binary: <(stl only) use the binary format>

.. list-table::
   :header-rows: 1

   * - ``type``
     - Format
     - File, by default
   * - ``step``
     - STEP
     - ``<name>.step``
   * - ``brep``
     - OpenCASCADE BREP
     - ``<name>.brep``
   * - ``iges``
     - IGES
     - ``<name>.iges``
   * - ``stl``
     - STL
     - ``<name>.stl``
   * - ``3mf``
     - 3MF
     - ``<name>.3mf``
   * - ``obj``
     - Wavefront OBJ, with the material libraries it names (see :ref:`OBJ files <obj-files>`)
     - ``<name>.obj``
   * - ``gltf``
     - glTF: a ``.gltf`` with its buffers, or a ``.glb`` (see :ref:`gltf-files`)
     - ``<name>.gltf``, or ``<name>.glb`` where that is the file there is
   * - ``threejs``
     - three.js JSON: the JSON model, a ``BufferGeometry``, or an ``Object`` (see below)
     - ``<name>.json``
   * - ``fcstd``
     - FreeCAD document
     - ``<name>.FCStd``
   * - ``f3d``
     - Autodesk Fusion design
     - ``<name>.f3d``
   * - ``sldprt``
     - SolidWorks part
     - ``<name>.SLDPRT``
   * - ``ipt``
     - Autodesk Inventor part
     - ``<name>.ipt``
   * - ``catpart``
     - CATIA V5 part
     - ``<name>.CATPart``
   * - ``sat``
     - ACIS or ShapeManager body: text ``.sat``, binary ``.sab``, ``.smt``, ``.smb``
     - ``<name>.sat``
   * - ``pvz``
     - Creo View package, every component's bodies as one part
     - ``<name>.pvz``
   * - ``usd``
     - OpenUSD stage: a ``.usd``, ``.usda`` or ``.usdc`` layer, or a ``.usdz`` package; the meshes it shows
     - ``<name>.usd``
   * - ``ifc``
     - IFC (Industry Foundation Classes): the elements of a building or a plant, with their ports (see :ref:`IFC files <ifc-files>`)
     - ``<name>.ifc``
   * - ``heightmap``
     - Heights on a grid: an ESRI ASCII grid, an image, a 2D NumPy array (see :ref:`measured-data`)
     - ``<name>.asc``
   * - ``pointcloud``
     - Points: LAS, LAZ, PLY, or text (see :ref:`measured-data`)
     - ``<name>.las``
   * - ``voxels``
     - Filled cells: a MagicaVoxel model, a binvox grid, a 3D NumPy array (see :ref:`measured-data`)
     - ``<name>.vox``

A file of another name or extension -- a ``.stp``, an ``.igs``, a binary ACIS
``.sab`` -- is named with ``path``:

.. code-block:: yaml

  parts:
    housing:
      type: sldprt         # reads housing.SLDPRT
    shaft:
      type: ipt
      path: vendor/Shaft.ipt

A CAD file published elsewhere (in a vendor's catalog, for example) does not
have to be committed to the package: see :ref:`files` for how to have PartCAD
download it on demand.

``gltf`` reads every mesh a `glTF <https://www.khronos.org/gltf/>`_ file draws,
including the compressed glTF made for the web -- see :ref:`gltf-files`.

``threejs`` makes its triangles into bodies the way ``gltf`` does (see
:ref:`gltf-files`): a solid for every piece of the mesh that closes, and a
surface, with a warning, for every piece that does not. ``threejs`` reads the three
forms of three.js' JSON: the JSON model of format 3, which is what ``pc design export -t
threejs`` writes; a ``BufferGeometry``; and an ``Object``, which is what the
three.js editor saves, with every mesh placed by the objects above it and an
instanced mesh once per instance. As with ``gltf``, two closed meshes that touch
are two solids, and a body drawn as several meshes that close only together is
one. A position stored as normalized integers (a quantized mesh) is read as
three.js reads it. A geometry three.js makes from parameters (a ``BoxGeometry``)
is not stored in the file and is not read, nor is a ``BatchedMesh``, nor are
points and lines; each is reported. Neither it nor OBJ has units: a coordinate
is read as the millimetres it says.

.. _obj-files:

An ``obj`` part is the polygons of a `Wavefront OBJ
<https://en.wikipedia.org/wiki/Wavefront_.obj_file>`_ file, made into bodies the
way a glTF's triangles are (see :ref:`gltf-files`): vertices at one place are
made one, polygons that share an edge are one piece, and a piece every edge of
which has a polygon on both sides is a solid, its faces turned to face out of
it; any other piece is a surface (a shell), which the part keeps with a warning.
The faces on either side of an edge share it, so the solid is one a boolean or a
fillet can work on. Each polygon is one face wherever it can be:

- a triangle, or a polygon whose corners lie on one plane, is a planar face --
  concave or not. A corner off the plane by no more than a millionth of the
  polygon's size, which is what writing coordinates to six significant digits
  does to a planar polygon, still leaves it planar: the face states that much
  tolerance;
- a quad that is not planar -- what 3ds Max, Blender and every subdivision
  modeller write -- is one face on the bilinear surface its four corners span:
  its four edges straight, and every corner exactly where the file puts it. It
  is not split into two triangles;
- any other polygon that is not planar becomes triangles that cover it and stay
  inside it, since no one surface through it would meet its neighbours' faces
  along straight edges; so does a quad that folds over itself (a dart);
- a polygon that crosses itself, or that bounds nothing, is left out, and
  counted in a warning;
- a planar polygon of more than four corners that is drawn with an image and
  whose texture coordinates lay it with a perspective, rather than flat, becomes
  triangles too, so that each is laid where the file lays it (see
  :ref:`cmf-texture-coordinates`).

A file of triangles only is read as fast as a glTF of them. A line ending in ``\``
goes on on the next one. Groups and objects (``g``, ``o``), normals and
smoothing groups are not read; texture coordinates (``vt``) are, where a face's
material is drawn with an image.

**Colours.** Each face is in the colour of the material it is drawn in
(``usemtl``), as the material library the file names (``mtllib``) declares it,
stated in the part's CMF in OBJ's own terms for the ``obj`` convention to
convert -- see :ref:`cmf-sources`, which also says how a package claims a
material's name as a colour, a material or a finish, and what of a library is
not read. The image a material's colour is drawn with (``map_Kd``) is laid on
each face as the file's texture coordinates say, and so are its normal, emissive
and metallic-roughness images (see :ref:`cmf-texture-coordinates`). The library
and its images are
part of what the part is read from: change one, and the part is read again;
``pc import part`` copies them into the package with the file. An OBJ export of a part writes a library beside the file (see
:ref:`cmf-exports`), which reads back as the colours, materials and finishes
the part had.

A CAD application's own file -- ``fcstd`` to ``pvz`` in the table -- is read
without the application that wrote it, and the part is what the file shows: the
bodies it displays, and not one its author hid, nor the sketches, axes and points
beside them. The geometry is the exact B-rep the application last computed, not
a mesh of it; the history -- features, sketches, constraints, parameters,
configurations -- is not carried over. In a `FreeCAD <https://www.freecad.org/>`_
document, what it shows is the shapes of the features nothing else in it
consumes, that are neither hidden nor suppressed: a PartDesign body's Pad, the
Pocket cut into it and the Fillet on top are three solids in the file, and the
part is the last of them. Objects placed through ``App::Link`` are not followed.
A Fusion design or a Creo View package can also be declared as an
:ref:`assembly <assembly-f3d-pvz>`, which keeps its components apart.

Those types are read with
`cadmpeg <https://github.com/cadmpeg/cadmpeg>`_, which converts each file to
STEP. It is not in the wheel: the first part read downloads the release PartCAD
pins, checks it against its published SHA-256, and keeps it in PartCAD's state
directory. A ``cadmpeg`` already on the ``PATH`` is used instead when it is that
release, which is what PartCAD's ``docker`` sandbox images carry; another
release is passed over, because the parts read with it are cached under the
pinned one. Each is a :ref:`partType <part-types>` PartCAD declares in
``//builtin/import``, which is also what a package does to teach PartCAD a format
of its own. Rhino ``.3dm`` and the two ``.prt`` formats, Siemens NX's and Creo
Parametric's, are not read yet: cadmpeg does not read their bodies into solids.

.. _usd-files:

A ``usd`` part is an `OpenUSD <https://openusd.org>`_ stage, and the part is the
meshes it shows. USD describes what a renderer draws rather than what is made, so
this is a surface and not necessarily a solid: it is built either way, and
PartCAD says when it is not one. What is read:

- **What.** The stage's default prim -- what a reference to the asset brings in --
  and not what sits beside it, such as the studio a thumbnail was rendered in;
  ``prim: /Path/To/Prim`` builds another, and ``prim: /`` the whole stage. Every
  mesh under it that is visible and of the purpose asked for (``purpose``:
  ``render``, the default, ``proxy`` or ``all``), through native instancing and
  point instancers. A subdivision surface is its control mesh; a cube, sphere,
  cylinder, cone or capsule is meshed; curves, points and volumes are left out,
  and counted.
- **Where.** In millimetres, by the stage's ``metersPerUnit``, with Z up: a Y-up
  stage is turned onto Z, as a glTF is.
- **When.** At the time a viewer opens the stage -- its start time code, or its
  earliest sample -- unless ``time`` names one, which also poses a skinned
  character.
- **As what.** Up to 20 000 triangles, each triangle is a face and two that share
  an edge share it: the part is drawn as lines, written to STEP, and made the
  solid it bounds where the mesh closes. Past that, the triangles of each look
  are one face that is only a triangulation: fast at any size, drawn by ``pc
  render --style shaded`` and written as STL, 3MF or glTF. ``surface`` chooses
  (``faces``, ``mesh`` or ``auto``), and ``maxTriangles`` (5 000 000) refuses a
  scene too large to build.
- **In what.** Each face's look, as the part's CMF (see :doc:`config_cmf`):
  the colour, roughness and metalness of the material bound to it - to its mesh,
  or to the subset of its faces a ``GeomSubset`` binds - and how see-through it
  is. A colour given by a texture is read off the image where the face lies on
  it, by its UVs, and one a primvar reader names off the primvar; each
  material's colours are its palette, by median cut, so that a part is drawn in
  at most 1024 looks. The shaders read are ``UsdPreviewSurface``, MaterialX's
  ``standard_surface``, OpenPBR and glTF PBR surfaces - in the stage, or in a
  MaterialX document (``.mtlx``) it references, which ``usd-core`` as published
  does not compose and the type reads itself - and NVIDIA's OmniPBR, OmniGlass
  and OmniSurface, or an MDL preset in the package that calls one; where no
  material is bound, or none of those, the face is in its
  ``displayColor`` and ``displayOpacity``, as USD says a renderer that cannot
  read a material draws it. A SimReady material's name
  (``opaque__metal__aluminium``) says what the face is made of. A shaded
  ``pc design render`` draws the roughness and metalness too.

Each look is stated under the ``usd`` convention, named as the material is, so
a package's colour, material or finish claims a USD material by its name
(``ids: {usd: Ceramic}``) and is drawn as its own declaration says; a name
nothing claims is drawn as the stage says it looks, and is display-only. A face
with no material is named ``displayColor``.

The stage is read with Pixar's own USD library, ``usd-core``, which the type
installs into the sandbox that builds the part and nowhere else, with Pillow to
read its images (PNG, JPEG, BMP, TGA, TIFF, DDS: not EXR or Ptex). A part may say
``reader: cadmpeg`` instead: `cadmpeg <https://github.com/cadmpeg/cadmpeg>`_
reads OpenUSD from 0.6.8 on, a release PartCAD fetches for this type alone, and
composes the stage itself. It reads what a render shows at the stage's static
values, and nothing of a point instancer; a cube or a sphere it reads as a
B-rep, which is left out and counted. Its looks are an appearance's name and
colour - a texture's mean, where one gives it - and no finish. Each parameter is
a part's own, declared under ``parameters`` like any other:

.. code-block:: yaml

  parts:
    kitchen:
      type: usd
      path: vendor/Kitchen_set.usdz
      parameters:
        prim:
          type: string
          default: /Kitchen_set/Props_grp
        reader:
          type: string
          default: usd-core   # or cadmpeg

A built part is kept, and built again when what it was read from changes: its
file, and every other file the stage was read from - the layers it composes
(sublayers, references, payloads), and the images, MaterialX documents and MDL
modules its looks come from - and every one of those the stage names that is not
there, so that one turning up builds the part again too. The type reports them as
it builds the part (it says ``reportsDependencies``, see :ref:`part-types`), by
``usd-core``'s own walk of the stage and what reading its looks opened, so a
stage of loose layers needs nothing listed for it. A stage that cannot be walked
is built every time rather than cached.

An ``iges`` part is read with `OpenCASCADE <https://dev.opencascade.org/>`_,
whose IGES reader is the counterpart of the writer ``pc design export -t iges`` uses, so
what PartCAD writes it reads back. The part is the solids the file shows, in the
colours it puts on them; an entity it blanks is left out. A solid stated as one
(a manifold solid B-rep, IGES entity 186) is read as it is. One stated only as
the faces that bound it -- trimmed surfaces with nothing to say they are one
body, which is how OpenCASCADE writes IGES by default and how many CAD
applications write it -- is sewn back together: the faces of each body, as the
file groups them, are joined across the gaps the file's own geometry admits, and
a shell that closes is the solid it bounds. It is a ``partType`` of
``//builtin/import`` too.

.. _ifc-files:

An ``ifc`` part is read from an `IFC <https://technical.buildingsmart.org/standards/ifc/>`_
file (ISO 16739, the Industry Foundation Classes) - how buildings and plants are
exchanged, as the elements they are made of: a wall, a slab, a beam, a pipe
segment, a fitting, a valve, a duct. IFC2X3, IFC4 and IFC4X3 are read, with
`IfcOpenShell <https://ifcopenshell.org>`_, which the type installs into the
sandbox that builds the part and nowhere else. IFC 4.3 is read whether a file's
header names it ``IFC4X3_ADD2``, as it was published, or plain ``IFC4X3``, as
some exporters write it. What is read:

- **What.** Every element of the file that is a thing of its own, where the file
  places it. An opening or a projection is part of the element it is cut into or
  added onto, and is built with it; a site, a building, a storey or a space is
  where things are, not one of them; a virtual element bounds a space rather than
  filling one; none of these is built on its own. A part of one element of a
  larger file names it in its ``element`` parameter - its GlobalId, or its name
  where no other element has it - and is that element alone, at its own origin:

  .. code-block:: yaml

    parts:
      elbow:
        type: ifc
        path: plant-room.ifc
        parameters:
          element:
            type: string
            default: 2TXMHo5wP3Iwo55PK8L$Xi   # or: Elbow

  An element drawn as several bodies - a hanger and the bolts through it, written
  as one element - is a part of several solids. Its ``body`` parameter, a number
  from 1, makes the part one of those solids, in the order they are found; asking
  for one past the last fails the part and says how many there are. That is what
  each part of such an element is in an ``ifc`` assembly that says
  ``bodies: parts`` (see :ref:`assembly-ifc`):

  .. code-block:: yaml

    parts:
      bolt:
        type: ifc
        path: hanger.ifc
        parameters:
          body:
            type: int
            default: 2

- **As what.** The exact geometry IfcOpenShell builds - extrusions,
  revolutions, sweeps, Booleans and B-reps, and an element's type's geometry
  where the type gives it - as an OpenCASCADE B-rep, in millimetres whatever unit
  the file measures in. A solid where the file states one; a surface the file
  states (a covering, terrain) is built too, and reported. A solid the file
  states only as the faces that bound it - an ``IfcFacetedBrep``, which is how
  most exporters write a product they have a mesh of, or a surface model that
  closes - comes from IfcOpenShell as loose faces, and is made back into that
  solid the way `partcad-ldraw <https://github.com/partcad/partcad-ldraw>`_
  makes one of a mesh: the faces are sewn into shells, a shell facing in being
  a cavity; where faces are laid over each other and sew into no shell, they
  are split into the regions they bound and the regions inside are kept, held
  to the volume the faces enclose and to every face of the file - a face
  beside the solid, or a piece of one sticking out of it, is part of the
  element too, and a solid without it is no solid of the element. What the
  kernel does not find a valid solid is left as the faces it was, so this never
  makes a part worse.
- **In what.** Each face in the colour its style gives it, named as the
  ``IfcSurfaceStyle`` is, and made of the material its element is made of - an
  ``IfcMaterial``, or a set of layers, profiles or constituents of one material
  - stated under the ``ifc`` convention (see :ref:`cmf-sources`), by which a
  package's colour or material claims an IFC name: ``ids: {ifc: Steel}``. An
  element of several materials - a wall of concrete and insulation - leaves the
  material unset on its faces, and ``pc info`` says what its layers are (parts
  made of layers are `partcad/partcad#1059
  <https://github.com/partcad/partcad/issues/1059>`_).
- **What it is.** What the file says of itself - its schema, the application that
  wrote it, the project, its unit - and of the element: its class, type, name,
  description, predefined type, the storey it is in, its material, and its
  property sets and quantities. ``pc info`` shows it as the file words it, under
  ``IFC`` and ``IfcElement`` (``IfcElements``, counted by class, for a part of
  several).

**Ports.** An element that carries a medium - a pipe, a fitting, a valve, a duct,
a cable carrier - is connected to the elements around it through ports
(``IfcDistributionPort``), each a point and a direction on it. The type reads
them with the element, in the part's own frame - named as the file names them,
and ``<element>/<port>`` in a part of several elements - and with what the file
says of each: which way the medium flows through it, the system it belongs to,
and which port of which element it is connected to. They are what the part *can*
be connected by, and a part's ports are the ones it declares (its ``ports:``,
see the syntax above, and :doc:`config_interfaces`), so:

- ``pc import part`` declares them: a part imported from an IFC file has a
  ``ports:`` entry for every port the file gives it, where the file puts it;
- ``pc info`` lists, besides the ports the part declares (``Ports``), the ones
  the file defines that the part does not declare (``UndeclaredPorts``), each
  where it is and with what the file says of it - so that a part added with
  ``pc add part`` says where it can be connected, and what to copy into its
  ``ports:``. A port is moved with the part's ``offset`` and ``scale``.

An IFC file of several elements is also an :ref:`assembly <assembly-ifc>`: a part
per element, placed as the file places them - and imported with ``pc import
assembly``, the parts the file connects are connected by their ports.

``iges`` and ``fcstd`` to ``pvz`` also **require a solid** (``requireSolid``, see
:ref:`part-types`). A body that did not come through whole -- a face whose geometry could not be
decoded, faces that do not close, a solid that comes back open or invalid -- is
not a part with a hole in it: it fails to build, and says what is wrong with it,
by the same check that only warns about any other part that is not a solid. So an
IGES surface model whose faces bound no solid is not an ``iges`` part.

+--------------------------------------------------------------------------------------+---------------------------+-------------------------------------------------------------------------------------------------------------------------+
| Example                                                                              | Configuration             | Result                                                                                                                  |
+======================================================================================+===========================+=========================================================================================================================+
|| CAD file                                                                            | .. code-block:: yaml      | .. image:: https://github.com/partcad/partcad/blob/main/examples/produce_part_step/bolt.svg?raw=true                    |
|| (`STEP <https://en.wikipedia.org/wiki/ISO_10303>`_ in ``screw.step``,               |                           |   :width: 128                                                                                                           |
|| `STL <https://en.wikipedia.org/wiki/STL_(file_format)>`_ in ``screw.stl``,          |   parts:                  |                                                                                                                         |
|| or `3MF <https://en.wikipedia.org/wiki/3D_Manufacturing_Format>`_ in ``screw.3mf``) |     screw:                |                                                                                                                         |
|                                                                                      |       type: step          |                                                                                                                         |
|                                                                                      |       # type: stl         |                                                                                                                         |
|                                                                                      |       # type: brep        |                                                                                                                         |
|                                                                                      |       # type: 3mf         |                                                                                                                         |
|                                                                                      |       # type: obj         |                                                                                                                         |
+--------------------------------------------------------------------------------------+---------------------------+-------------------------------------------------------------------------------------------------------------------------+

.. _measured-data:

Height maps, point clouds and voxels
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Measured data bounds no solid as it is: a height map is pixels, a scan is points, a voxel grid is cells. Each of
these types makes one, exact or smooth rather than a triangle per sample, so that a STEP file, a hidden-line drawing,
a boolean and a mass are what they would be for a part modelled by hand. All five -- ``heightmap``, ``dem``,
``pointcloud``, ``e57`` and ``voxels`` -- are ``partTypes`` of ``//builtin/import`` that ``requireSolid``, and read
several formats each, by the file's extension; a file of another name than the type's own extension is named with
``path``. What a format takes a library for, the type installs into its sandbox with pip; the native code those
libraries need -- GDAL, libE57Format -- comes inside their wheels, so nothing is installed beside PartCAD.

.. code-block:: yaml

  parts:
    terrain:
      type: dem
      path: N38W078.hgt              # an SRTM tile, georeferenced
      parameters:
        bounds: {type: string, default: "-77.45 38.50 -77.40 38.55"}  # the part of it to take
    site:
      type: pointcloud               # reads site.las
      parameters:
        classes: {type: string, default: "2"}  # the ground only
    figurine:
      type: voxels                   # reads figurine.vox
      parameters:
        size: {type: float, default: 2}         # a voxel is 2 mm

**A height field** -- what ``heightmap`` makes, and ``pointcloud`` by default -- is the solid under the heights: one
cubic B-spline face over the rectangle the grid covers, four flat sides and a flat base at z = 0. The surface's poles
stand on a regular grid (at the Greville abscissae of its knots), so it is a true height field, z(x, y), and has as
many poles as the grid has cells, up to ``maxPoles`` (256) along a side, a finer grid being averaged down to it. It
smooths: a step in the data comes out as a slope a pole's spacing wide. A missing height -- a no-data value, a
transparent pixel, a cell no point fell in -- is the nearest present one's. The part is centred on the origin, its
lowest height ``base`` mm above z = 0 (twice the cell, by default), and every height ``exaggeration`` times what it is
above the lowest.

A ``heightmap`` reads:

- an ESRI ASCII grid (``.asc``), what GIS tools export an elevation model as, at its own cell size, its heights in
  ``unit`` (``m`` by default; ``cm``, ``mm``, ``in``, ``ft``, ``us-ft``);
- an image (``.png``, ``.tif`` and what else Pillow reads), by its ``encoding``: ``gray`` (the default) is one
  channel -- integer levels from nought up to ``relief`` mm at the brightest the format holds, as a game engine reads a
  16-bit height map, or floating-point heights in ``unit``, as a GeoTIFF's are; ``terrarium`` and ``terrain-rgb`` are
  the AWS Terrain Tiles' and Mapbox's RGB encodings, in metres;
- a two-dimensional NumPy array (``.npy``) of heights in ``unit``.

The first row of a raster is its north edge, as an image is drawn, so the part looks from above as the file does. A
pixel is ``cell`` mm (one number, or two: along X and along Y), the grid's own where it says one, and a metre
otherwise. Georeferencing is not read: the part is in its own frame.

A ``dem`` is an elevation model as surveys publish one, in any raster format GDAL reads -- a GeoTIFF (``.tif``), an
SRTM tile (``.hgt``, named for its south-west corner, ``N38W078.hgt``), DTED (``.dt0``, ``.dt1``, ``.dt2``), ERDAS
Imagine (``.img``), an ESRI BIL (``.bil``) -- read with `rasterio <https://rasterio.readthedocs.io>`_. It is a
``heightmap``'s solid with what the file knows about itself: the cell from its georeferencing, in the units of a
projected reference system (feet included) or, in a geographic one, its degrees made metres at the raster's middle
latitude; its holes from its no-data value; which edge is north. ``band`` is the band read (1), and ``bounds`` --
``west south east north``, in the raster's own reference system -- takes the part of it a scene needs, since a tile is
usually far more: a whole SRTM tile is a degree a side. Heights are in ``unit`` (``m``); ``base``, ``exaggeration``
and ``maxPoles`` are a ``heightmap``'s.

A ``pointcloud`` reads LAS and LAZ (``.las``, ``.laz``, with `laspy <https://laspy.readthedocs.io>`_ and lazrs, which
the type installs into its sandbox), PLY (``.ply``, ASCII or binary; a mesh's faces are not read) and text (``.xyz``,
``.txt``, ``.csv``, ``.pts``: a point a line, x y z, then r g b). An ``e57`` is a terrestrial or mobile laser scan
(ASTM E57, ``.e57``), read with `pye57 <https://github.com/davidcaron/pye57>`_: every scan in the file, each moved
by its pose into the file's frame, in its colours where it has them; it takes everything a ``pointcloud`` takes, and
is a type of its own only because pye57 publishes no wheel for Linux on ARM or for macOS on Intel, where every other
point cloud is still read. Coordinates are in ``unit`` (``m``), at most
``maxPoints`` (20 000 000) are read, evenly through the file, and lidar is filtered by its points' classes:
``classes: 2`` keeps the ground, ``6`` the buildings, ``"3,4,5"`` the vegetation. What it makes is its ``as``:

- ``heightfield`` (the default): the points binned on the plan into cells ``cell`` mm wide (by default, about four
  points a cell), each cell as high as the ``statistic`` of its points -- ``max`` (the default: roofs and canopies),
  ``min`` (the ground under them) or ``mean`` -- and the part is that height field. What an airborne scan or a
  photogrammetry survey is made into.
- ``voxels``: the cells ``cell`` mm a side (by default, a 128th of the cloud's longest side) that hold at least
  ``minPoints`` points, as voxels (below). A scan's points lie on surfaces, so this is the scanned skin, a cell thick.
  Where the points have colours, each cell is in its points' mean colour, to 64 shades.

``origin: file`` keeps the points where the file has them, rather than centring the cloud on the origin: a height
field's lowest point at its measured height, and its base ``base`` mm under that. ``maxPoints`` is applied as the file
is read, so a survey larger than memory is never in memory whole, and ``classes`` keeps those of the points read that
are of its classes. A voxel grid of more than 2\ :sup:`27` cells is refused, before it is allocated: make the
``cell`` coarser.

**Voxels** -- what ``voxels`` makes, and ``pointcloud`` with ``as: voxels`` -- are exact: each filled cell is a box,
the boxes of one colour or label are taken greedily into as few larger boxes as the grid allows and fused into the
solids they make, and the part is those solids, one or more per colour. Two colours touching stay two solids, face
against face, so each keeps its look and a print in several materials has a body per material; cells of one colour
touching only along an edge are two solids, as a valid B-rep has to be. ``maxBoxes`` (50 000) refuses a grid too
fine to fuse in reasonable time. A ``voxels`` part reads:

- a MagicaVoxel model (``.vox``): every model its scene places, where it places it and turned as it says, each voxel
  in its palette's colour. Each colour is stated under the ``vox`` convention by its palette index, ``"1"`` to
  ``"255"``, so a package's colour, material or finish claims an index (``ids: {vox: "17"}``) and the voxels of that
  index are made of it (see :doc:`config_cmf`);
- a binvox grid (``.binvox``), as mesh voxelizers write one, at its own scale unless ``size`` says otherwise;
- a three-dimensional NumPy array (``.npy``): booleans, filled where true; integers, a solid per value other than
  nought -- the labels of a segmentation -- unless a ``threshold`` says they are densities; floats, filled at
  ``threshold`` (0.5) and above, a CT scan's or a simulation's density field;
- a volume as research and medical imaging tools write one, read the way an array is: NRRD (``.nrrd``, ``.nhdr``, as
  3D Slicer and ITK write it, with `pynrrd <https://github.com/mhe/pynrrd>`_) and NIfTI (``.nii``, ``.nii.gz``, with
  `nibabel <https://nipy.org/nibabel/>`_), each voxel the size its header says along each axis -- in the unit a NIfTI
  header states, and in millimetres for NRRD, which states none. The array's axes are the grid's; the volume's
  orientation in the scanner is not applied.

A voxel is ``size`` mm (one number, or three, along the file's axes), 1 mm unless the file says otherwise. The grid
is cut to its filled cells, its middle put over the origin and its bottom on z = 0 (``origin: file`` keeps it where
the file has it), and ``up: y`` turns a Y-up model onto Z, its voxels' sides with it. A detached NRRD header
(``.nhdr``) is read with the data file it names, and the part is built again when either changes.

.. _gltf-files:

glTF and compressed web assets
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

A ``gltf`` part is everything a `glTF 2.0 <https://www.khronos.org/gltf/>`_ file
draws: a ``.gltf`` with the buffers it names beside it, or one binary ``.glb``.
With no ``path`` the part is ``<name>.gltf``, or ``<name>.glb`` where that is the
file the package has (and, for a file ``fileFrom`` fetches, whichever its URL
ends in):

.. code-block:: yaml

  parts:
    bracket:
      type: gltf             # reads bracket.gltf, or bracket.glb
    pirate:
      type: gltf
      path: assets/pirate.glb
    chair:
      type: gltf
      fileFrom: url
      fileUrl: https://example.com/models/chair.glb

**Where it is.** The scene the file shows is read node by node, each mesh placed
by the transforms of the nodes above it, and glTF's metres and +Y up are restated
as PartCAD's millimetres and +Z up -- so what ``pc design export -t gltf`` writes reads
back where it was. A node's scale, a non-uniform one included, is made into the
mesh it scales.

**What it is made of.** A mesh file states only triangles, and a part is a body,
so the triangles are made into bodies:

- vertices at the very same place are made one, so a mesh drawn with a vertex
  per corner of each face -- as a mesh with hard edges always is -- is joined up
  again;
- a triangle with no area (two corners at one place, or all three on one line)
  is dropped, and counted;
- triangles that share an edge are one piece, so a file that draws three boxes in
  one mesh is three solids;
- a piece every edge of which has a triangle on both sides is a solid, its
  triangles turned to face out of it; any other piece is a surface (a shell),
  which the part keeps with a warning, as it does any part that is not a solid.

A body a file draws as several meshes -- a mesh per colour, which is how PartCAD's
own export and OpenCASCADE's writer draw one -- is one solid again: the pieces
that do not close on their own are put together before they are made into
bodies, while two closed bodies that merely touch stay two. Each triangle is a
planar face of the B-rep, and coplanar faces are not merged. A mesh the scene
draws many times is built once and placed many times.

**Colours.** Each face is in the colour of its triangle's material, stated in the
part's CMF in glTF's own terms -- the material's name, its base colour, its
roughness and metallic -- for the ``gltf`` convention to convert, and a package
claims a material by its name with ``ids: {gltf: <name>}``. A material PartCAD's
own export wrote is read as the references it keeps, so a part exported to glTF
and read back is in the colours, material and finish it had. A material's base
colour image (``baseColorTexture``) is laid on each face as the file's texture
coordinates say (see :ref:`cmf-texture-coordinates`), and so are its normal,
occlusion, emissive and metallic-roughness images where the same coordinates lay
them. See :ref:`cmf-sources`.

**Compressed web assets.** glTF made for delivery over the web is usually made
smaller by the tools that prepare it -- ``gltfpack``, ``gltf-transform``, the
exporters of Blender and three.js, 3D asset stores -- with one of these
extensions, and a file made that way is read like any other:

.. list-table::
   :header-rows: 1
   :widths: 30 35 35

   * - Extension
     - What it does to the file
     - How PartCAD reads it
   * - ``KHR_draco_mesh_compression``
     - Compresses each primitive with Google's `Draco <https://google.github.io/draco/>`_
     - Decoded by `DracoPy <https://github.com/seung-lab/DracoPy>`_, Python bindings
       to Draco's own decoder, which the sandbox installs the first time a
       Draco-compressed file is read, and never for any other
   * - ``EXT_meshopt_compression``, ``KHR_meshopt_compression``
     - Compresses buffer views with `meshoptimizer <https://meshoptimizer.org/>`_'s
       codecs: vertex data (both versions of the codec), triangle lists, index
       sequences, and the octahedral, quaternion, exponential and colour filters
     - Decoded by PartCAD itself, which is checked against meshoptimizer's own
       encoder and decoder
   * - ``KHR_mesh_quantization``
     - Stores positions as 8- or 16-bit integers, with the node's scale undoing it
     - Read as the numbers they stand for
   * - ``EXT_mesh_gpu_instancing``
     - Draws a node's mesh many times, a translation, rotation and scale per copy
     - Each copy is a body where its row puts it

Draco and quantization are lossy: what is read is what the file holds, which is
the model rounded to the precision it was compressed at. A file that *requires*
(``extensionsRequired``) any other extension is refused, and the error names it
-- unless the extension changes only how the file looks, which a shape does not
carry: its materials (``KHR_materials_*``), textures (``KHR_texture_transform``,
``KHR_texture_basisu``, ``EXT_texture_webp``, ``EXT_texture_avif``) and lights.

**What is not read.** Points and lines, animations, morph targets, nodes
``KHR_node_visibility`` hides, cameras and lights, vertex colours, and an image
of a material laid by other texture coordinates than its others.
A skinned mesh is read as it is bound, not in any pose a skeleton would put it
in. Each of these is reported once, as a warning, when the file has it.

**Size.** A face per triangle makes a large B-rep of a dense mesh: tens of
thousands of triangles build in a second or two, a few hundred thousand in tens of
seconds, and whatever is done to the faces afterwards -- a boolean, a section, a
STEP export -- is as slow as that many faces make it. A scanned or sculpted model
is best simplified before it is made a part.

A ``.gltf``'s buffers and images are part of its cache key, and ``pc import part``
copies them along with it -- refusing one that would replace a different file of
the same name already in the package. A buffer the ``.gltf`` names outside its own
directory -- an absolute path, or one that climbs out with ``..`` -- is not read,
and the part fails saying so. A ``.glb`` is imported as a ``.glb``.

A glTF file can also be declared as an :ref:`assembly <assembly-gltf>`, which
keeps its meshes apart, a part each, placed as its nodes place them.

.. _extrude:

Extrude
-------

Define parts by extruding a sketch using the following syntax:

.. code-block:: yaml

  parts:
    <part name>:
      type: extrude
      sketch: <name of the sketch to extrude>
      depth: <depth of the extrusion>

+---------------------------+-------------------------------------------------------------------------------------------------------------------------+
| Example                   | Result                                                                                                                  |
+===========================+=========================================================================================================================+
| .. code-block:: yaml      | .. image:: https://github.com/partcad/partcad/blob/main/examples/produce_part_extrude/dxf.svg?raw=true                  |
|                           |   :height: 256                                                                                                          |
|   parts:                  |                                                                                                                         |
|     dxf:                  |                                                                                                                         |
|       type: extrude       |                                                                                                                         |
|       sketch: dxf_01      |                                                                                                                         |
|       depth: 10           |                                                                                                                         |
+---------------------------+-------------------------------------------------------------------------------------------------------------------------+

.. _sweep:

Sweep
-----

Define parts by sweeping a sketch using the following syntax:

.. code-block:: yaml

  parts:
    <part name>:
      type: sweep
      sketch: <name of the sketch to sweep>
      axis: [[0, 0, 10], [10, 0, 0]] # the sweep path defined as a list of vectors
      ratio: <(optional, >0.5, <1.0) the placement of additional points along the vectors for better approximation>

+---------------------------------------------------------------------------+-------------------------------------------------------------------------------------------------------------------------+
| Example                                                                   | Result                                                                                                                  |
+===========================================================================+=========================================================================================================================+
| .. code-block:: yaml                                                      | .. image:: https://github.com/partcad/partcad/blob/main/examples/produce_part_sweep/pipe.svg?raw=true                   |
|                                                                           |   :height: 256                                                                                                          |
|   parts:                                                                  |                                                                                                                         |
|     pipe:                                                                 |                                                                                                                         |
|       type: sweep                                                         |                                                                                                                         |
|       sketch: section                                                     |                                                                                                                         |
|       axis: [[0, 0, 20], [0, 0, 20], [20, 0, 0], [20, 20, 0], [0, 20, 0]] |                                                                                                                         |
+---------------------------------------------------------------------------+-------------------------------------------------------------------------------------------------------------------------+

.. _walls:

Wall
----

A wall is what a room is laid out with when a space is planned rather than made: a
floor plan, an apartment for sale, the room a machine is going to stand in. It is
its **elevation** -- a rectangle as long and as high as it is, straight or bent
along an arc, with its doors and windows cut out of it by a sketch -- and what
that is depends on its ``thickness``:

- With **no thickness** (the default) it is a **surface**, not a body -- a sheet of
  faces -- and it is **one-sided**: drawn from the side it faces, and not there at
  all from the other. So a picture of a room taken from outside is taken through
  the walls nearest the camera, and shows the far walls from the inside. It is
  geometry for a picture.
- With a **thickness** it is a **solid**: the elevation extruded straight back
  through the thickness from the side it is seen from -- a prism of it for a
  straight wall, and along the radius for an arc wall. A physical wall: ``pc qual
  test`` measures it like any part, a simulation collides with it and an export
  writes it.

``//builtin/building:wall`` is a solid wall that is drawn as the surface of it:
its :ref:`visual <part-visual>` is the one-sided ``wall-surface`` beside it, which
is :ref:`private <private-objects>` to that package. A room laid out with it is
walled, and is still seen into from outside in the 3D view and in every picture.
``//builtin/building:interior-wall`` is the same solid wall with no visual, drawn
as the solid it is from every side: what the walls standing in a room are -- around
a closet or a shaft in its plan, and between its parts (see :ref:`scenes-walls`).

.. code-block:: yaml

  parts:
    <part name>:
      type: wall
      manufacturable: false  # required, here or on the package: a wall is never made
      length: <mm along its base; along the arc, for an arc wall>
      height: <mm>
      radius: <(optional) 0, the default, for a straight wall; the radius of an arc wall
               otherwise: positive bends it towards its front, negative away from it>
      openings: <(optional) the sketch its doors and windows are cut out by>
      thickness: <(optional) mm behind its face; 0, the default, is a one-sided surface>
      extendStart: <(optional) mm its solid goes on past its start; negative stops short of it>
      extendEnd: <(optional) the same, past its end>

The base of the wall starts at the origin and sets off along +X, and the wall
rises along +Z. Its **front** faces -Y, the way ``pc design render --view front`` looks
at it, so that a wall seen from the front is its openings as they were drawn,
the door on the left where it was drawn on the left. Walk along it from its
start, and the side it is seen from is the one on your right. An arc wall bends
towards its front for a positive ``radius`` -- the inside of a round room -- and
away from it for a negative one, the outside of a column a room goes around;
either way it is ``length`` long measured along the arc, and goes once around at
most. Its ``thickness`` goes back from its front, towards +Y: outside a room traced
clockwise, so that the face is where the plan drew it and the room is the size it
was drawn. An arc wall bending away from its front has to be thinner than its
radius.

``extendStart`` and ``extendEnd`` move the ends of a straight wall's solid along its
base -- on past either end by so many millimetres, or short of it for a negative
number -- and leave its face where it is. They are how two walls meet at a corner:
see :ref:`scenes-walls`, which sets them at every right-angle corner of a room. A
wall with no thickness, which is a face and nothing else, and an arc wall refuse
them.

The openings are a sketch drawn as if the wall were unrolled flat in front of
you: X along its base from 0 to ``length``, Y up from 0 to ``height``, on the XY
plane. Each face of the sketch, or each closed wire, is cut out of the wall; on an
arc wall, X is the distance along the arc, so a door 900 mm wide is 900 mm wide
whatever the radius. An opening may meet an edge of the wall -- a door stands on
the floor -- and one that reaches **beyond** it is an error saying how far, rather
than an opening quietly clipped to fit: a window drawn too wide is a mistake in
the drawing or in the wall, and either is worth hearing about. So is an opening
off the XY plane, and one that does not close.

Any of the five may be a ``%...%`` expression over the part's parameters, which is
how PartCAD's own wall is declared: ``//builtin/building:wall`` takes ``length``,
``height``, ``radius``, ``openings`` and ``thickness`` (114.3 mm -- 4.5 in, a 2x4 stud between two half-inch
drywall boards -- unless it is told
otherwise) as parameters, so any package can use a wall without declaring one:

.. code-block:: yaml

  parts:
    north-wall:
      type: enrich
      source: //builtin/building:wall
      with:
        length: 4200
        height: 2700
        openings: //my/apartment:north-windows  # in full: the sketch is yours, not //builtin's

A room is the walls standing on the outline of a sketch, each looking in: see
:ref:`scenes-walls`.

Whatever its thickness, a wall is **never manufacturable**, and has to say so. A
``type: wall`` part that does not state ``manufacturable: false`` -- itself, or
through its package -- is refused with a message saying what to add. ``pc qual
test``'s manufacturability check passes over it, and fails an assembly that is to
be made with a wall in it: put walls in a scene.

A wall with no thickness is a surface on purpose, and that is decided by the type
and its thickness and by nothing else the part could say:

- It is **not turned into a solid**, nor reported for not being one, as it is
  built (see "A part is a body, not a skin" in the contributor notes).
- The checks that ask whether a part is a body -- ``shell``, ``degenerate``,
  ``solidity`` and ``validity`` -- pass over it as not applicable, saying why. A
  straight wall is as flat as a sheet of paper, because that is what it is.
- It reports ``oneSided: true`` among its :ref:`properties <properties>`, and
  that is what everything that draws it reads: the 3D view in the IDE culls the
  backs of its faces, a shaded picture or a video (``--style shaded``) does the
  same frame by frame, and a drawing of lines leaves out the faces the camera
  would see from behind -- cutting a curved wall where it turns away -- so that
  from straight above every wall is seen edge-on and the drawing is the plan. An
  alias of a wall is one-sided too.

A wall with a thickness is a body like any other part, and the checks hold it to
being one. What a picture draws of it is its ``visual:``, if it says one.

A wall is coloured as any part is, by its :ref:`CMF <cmf>` ``color`` parameter
(and given a ``material`` or a ``finish`` the same way): what it is painted.
``//builtin/building:wall`` is a warm grey unless it is told otherwise -- the
display-only colour ``//builtin/building:wall``, which claims nothing, since a
wall is never made -- so ``wall;color=//my/apartment:sage`` is a sage wall. The
colour a wall is painted in need not be one anybody can buy, either; a colour
that is only a picture says so:

.. code-block:: yaml

  colors:
    sage:
      display: "#7D8F69"
      manufacturable: false

A wall papered or tiled is a wall in a colour drawn with an image (see :ref:`cmf-textures`): the image is laid on its
front, and the wall is still one-sided -- seen from behind, it is not there, image and all.

.. code-block:: yaml

  colors:
    wallpaper:
      display: {image: textures/wallpaper.jpg, size: 530}
      manufacturable: false

References
----------

It is also possible to declare new parts by referencing other parts that are
already defined elsewhere.

.. list-table::
  :header-rows: 1
  :widths: 10 50 40

  * - Method
    - Configuration
    - Description
  * - Alias
    - .. code-block:: yaml

        parts:
          <alias-name>:
            type: alias
            source: </path/to:existing-part>
    - Create a shallow clone of the existing part. For example, to make it
      easier to reference it locally.
  * - Enrich
    - .. code-block:: yaml

        parts:
          <enriched-part-name>:
            type: enrich
            source: </path/to:existing-part>
            with:
              <param1>: <value1>
              <param2>: <value2>
            offset: <OCCT-Location-obj>
    - Create an opinionated alternative to the existing part by initializing
      some of its parameters, and overriding any of its properties. For
      example, to avoid passing the same set of parameters many times.

Both are references rather than parts of their own. An ``enrich`` resolves to
the *instance* of the object it points at that has the values it asks for --
the same object PartCAD produces for ``<name>;<param>=<value>`` -- so that
instance belongs to the package declaring the source, and one instance serves
every enrich, in any package, that asks for the same values. An ``alias``
resolves to the object itself.

That is also what the shape cache is keyed on: a reference takes the key of
what it points at, so the geometry is stored once however many references lead
to it rather than once per reference. A reference that moves or scales what it
points at hands back different geometry and so keys differently -- on the
source's key, plus what it adds.

Because asking for a value is asking for the instance that has it, and an
instance is named ``<name>;<param>=<value>,...``, a ``with:`` value may not
contain ``,``, ``;`` or ``=``: such a value could not be named. The same holds
for what a parameter declares as its ``default:`` or offers in its ``enum:``.
A ``:`` or a ``//`` is fine -- a material reference such as
``//pub/std/materials:water`` or a URL is a value like any other, because only
a ``:`` *before* the parameters separates a package from the object it names.

A reference may also say what the object it points at carries where it is
used: its own analysis sections (``fea:``, ``dynamic:``, ``thermal:``, ``cfd:``,
see :ref:`pc cae <cae>`), each replacing the source's -- every scenario of it,
so a reference declaring one scenario is not asked the source's others as well.
A gear is loaded one way
in one gearbox and another way in the next, and the package that buys it is the
one that knows how -- the product a simulation measured the loads in. The
reference is analysed as its source's geometry, by its source's ports, under its
own conditions:

.. code-block:: yaml

  parts:
    knee-gear:
      type: alias
      source: //pub/robotics/parts/gobilda:motion/worm_gear_28t
      desc: The knee's worm gear, as the arm loads it
      fea:
        dropped:
          fix:
            //pub/robotics/parts/gobilda:4xM4-16mm-pattern-threaded-thru-4mm: [outer]
          load:
            "//pub/robotics/parts/gobilda:gear-28t;module=1.25,shift=0.2":
              "13-tooth": [0 N, -2.7 N, -155.2 N]

An enrich says which values it wants, and nothing about how the object is
built. ``path``, the requirements, the sandbox versions, the inputs of the
types that build one object out of another -- and ``parameters:``, which
``with:`` is the way to state -- belong to the declaration of the object
itself. Declaring one of them on an enrich is reported as ignored, and the
object it produces is the one it would have produced without it.

Both are available for :ref:`sketches` and :ref:`assemblies` too, spelled the
same way.

.. _part-compound:

Compound
--------

An assembly is kept as the tree of what it places -- a node per part, each with
its name, its placement and what it says about itself -- and that is what every
use of an assembly reads: the IDE shows and hides it a link at a time, a filter
selects from it, and STEP, glTF and URDF are written from it as a product
structure, a scene graph and a robot. A ``compound`` part is the other way to
have an assembly: **one part**, every item of the assembly placed in it as the
assembly places it, in the colours and materials each states.

.. code-block:: yaml

  parts:
    primitive_compound:
      type: compound
      source: primitive        # an assembly, of this package or another
      # parameters:            # if given, handed to the assembly as they are

It is a part like any other: built in a sandbox once and cached, keyed on the
assembly's own key, so an edit to anything inside the assembly builds it again.
Every item in it was built as a part of its own already, so the compound is not
closed into solids on the way out: a shell a STEP part was reported to be stays
the shell it was.

The same part can be had without declaring it: ``pc design export --compound`` writes
an assembly or a scene as its compound, ``pc import part --compound`` and ``pc
import assembly --compound`` import an assembly file as one part, and ``pc adhoc
convert part --compound`` converts one (see :doc:`cli`). ``pc import part``
without it refuses a file that holds an assembly. A file type whose implementation is written for
one shape says ``compound: true`` in its ``export:`` or ``render:`` declaration,
and an assembly is handed to it as its compound whatever the run asks.

.. _part-types:

Part types the package defines itself
-------------------------------------

The types above are the ones PartCAD implements. A package can also declare a
type of its own, in a ``partTypes`` section, and then build parts with it. This
is worth doing when a family of parts is produced the same way every time --
generated from a table, fetched from a catalogue, built by a modelling helper
the package already has -- and the difference between them is a handful of
parameters rather than a script each.

.. code-block:: yaml

  partTypes:
    box:
      kind: wrapper
      path: box_wrapper.py

  parts:
    demo:
      type: ":box"
      parameters:
        size:
          type: float
          default: 12

``kind`` is ``wrapper``, which is the default and currently the only kind. Its
``path`` (``<name>.py`` if left out) is a Python script that PartCAD runs in the
sandbox once per part, with the part's ``request`` in its globals -- the
resolved ``parameters`` among them -- and which leaves the geometry in a global
``output``:

.. code-block:: python

  if __name__ == "__partcad_part__":
      from build123d import Box

      size = float(request["parameters"].get("size", 10))
      output = {"shape": Box(size, size, size).wrapped}

Because the script runs in a sandbox it may import OCP, build123d or CadQuery;
``pythonRequirements`` on the ``partType`` says what that sandbox needs, exactly
as it does for a package. This is the same mechanism as a custom output
implementation (see :ref:`output-files`), pointed at building a shape rather
than writing a file.

A ``type`` beginning with ``:`` names a ``partType`` of the part's own package
and is expanded to ``<package path>:<name>`` when the package is loaded. Write
the package path out to use another package's type, which is what makes these
shareable: a package that declares a ``partType`` is a package other people can
import and build parts with. A ``partType`` is listed like any other object but
is never a shape in its own right -- it is how parts are made, not one of them.

A part built by a ``partType`` is cached like any other, and is keyed on the
version the script reports as well as on the part's own configuration -- a
module-level ``CACHE_VERSION = <int>``, read without running the script. Raise it
whenever a change to the script changes the parts it builds; an edit that does
not, a comment or a refactoring, then costs nobody a rebuild. A ``partType``
served by a repository plugin reports the plugin's version instead (see
:ref:`packages`). A script that states none keys as if it did not exist. Either
way the part is keyed on a number of PartCAD's as well, which PartCAD raises when
what it gives the script changes what the script builds.

See ``examples/produce_part_wrapper`` for the whole of the example above.

A ``partType`` that reads a file
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

A ``partType`` that declares an ``extension`` reads a file format: each part built
with it is one such file, declared exactly as a STEP or an STL part is.

.. code-block:: yaml

  # The package that teaches PartCAD the format...
  partTypes:
    rhino:
      path: read_part.py
      extension: 3dm
      dockerImage: ghcr.io/example/rhino-tools:1.2.3   # optional, see below

  # ...and one that uses it, having imported that package as 'rhino'.
  parts:
    slab:
      type: rhino:rhino          # reads slab.3dm
    panel:
      type: rhino:rhino
      path: vendor/panel.3dm     # relative to *this* package
      fileFrom: url              # or fetched, like any CAD file
      fileUrl: https://example.com/panel.3dm

The file belongs to the package that declares the part, not to the one that
declares the type: ``path`` is relative to the part's package, it defaults to
``<part name>.<extension>``, ``fileFrom`` fetches it, and it is what the part's
cache entry depends on, so editing it rebuilds the part. The script finds it as
``request["path"]``, an absolute path.

A format whose files name other files -- an OpenUSD stage that composes layers
and names textures -- is read from more than the one a part names, and those
are not known until the file is read. A ``partType`` whose script says which it
read declares ``reportsDependencies: true``; the script lists them as it builds
the part, absolute or relative to the directory of ``request["path"]``:

.. code-block:: python

  output["dependencies"] = ["layers/geometry.usda", "textures/wood.png"]

PartCAD keeps that list beside the part in its cache, and keys the part on the
content of every file in it from then on, so editing one of them builds the part
again, and that build reports the list afresh. Nothing has to be listed in the
part's configuration. The first build has no list to go by, which is no loss:
there is nothing cached for it to be read back from yet. A file the script looked
for and did not find belongs in the list too: it is keyed on as missing, so its
appearing builds the part again. A script that cannot tell what it read says
``output["dependencies"] = None``, and the part is then not cached at all. A
part's ``dependencies:`` is still read too, for the files a script does not report.

The script is a converter more often than not, and a converter is often a
program pip cannot install. Two things serve that. ``request["cache_dir"]`` is a
directory that belongs to the package declaring the type -- its own ``.cache``
directory, or one in PartCAD's state directory for the types PartCAD ships -- in
which a script can keep what it downloads on first use. And ``dockerImage``, on
the ``partType`` or on its package, is the image the ``docker`` sandbox runs the
script in when it can be pulled, read from the implementing package as it is for
an output implementation (see :ref:`output-files`) rather than from the part's.

A ``partType`` can instead say the program is in an image, with ``container:``
-- the image alone, or ``image``, ``name`` and ``command`` -- and its script then
runs in that image as it is, with nothing installed into it and no sandbox
around it: ``dockerImage`` and ``pythonRequirements`` are not read for it, and a
machine with no container runtime cannot build its parts. The image needs a
``python3`` and OCP, and the part is keyed on the image as declared, so it has to
be pinned. :doc:`/plugins/part_types` says what the image needs and how the
part's file and ``cache_dir`` reach it.

.. code-block:: yaml

  partTypes:
    rhino:
      path: read_part.py
      extension: 3dm
      container: ghcr.io/example/rhino-tools:1.2.3

Every part is held to one definition of a solid as it is built, whatever made
it: it has a solid in it, no faces that bound nothing, no open or invalid solid,
none with no volume. A part that misses it is built anyway and reported, because
a surface model is a legitimate thing to import and draw. A ``partType`` whose
parts are bodies by definition -- a converter from a native CAD format most of
all, where a part that misses it is one the converter read wrongly -- says so with
``requireSolid: true``, and then such a part fails to build instead, saying what
is wrong with it. Nothing about the check changes; only what its answer means:

.. code-block:: yaml

  partTypes:
    rhino:
      path: read_part.py
      extension: 3dm
      requireSolid: true

An ``import:`` reader declares the same key for the parts it registers (see
:ref:`assemblies`).

PartCAD ships ``partType`` s of its own in ``//builtin/import`` -- ``iges`` and
the CAD applications' files, ``fcstd`` to ``pvz`` (see :ref:`cad-files`) -- and a
part names one of those by its bare name, ``type: fcstd``, as if it were built
in. The SolidCraft plugin,
`partcad-solidcraft <https://github.com/partcad/partcad-solidcraft>`_, is a whole
package of them: SolidCraft designs, Rhino and IGES, downloading SolidCraft's
command line tool on demand or running in the image it publishes, with its tests
kept beside it in a folder PartCAD ignores (see :ref:`.pcignore <pcignore>`).

Should PartCAD implement a type natively that you find yourself writing again
and again, please file an issue on GitHub or write to
`support@partcad.org <mailto:support@partcad.org>`_.

.. _parameters:

Parameters
----------

Parameters are **inputs**. They are a request made of the object type that
produces the part - the ``width`` a CadQuery script extrudes to, the
``tolerance`` a mesh is faceted at - and they only mean anything if that type
accepts them. Two parts that differ in a parameter are different shapes, so a
parameter is part of what the shape cache is keyed on.

What comes back out is :ref:`properties`, and the two are not the same thing
even where they share a name: ``parameters.material`` asks for a part to be made
of something, and ``properties.material`` states what the part that came out is
made of.

Most parameters are the part's own invention. A script may call one whatever it
likes, and nothing outside that script knows what it means, so PartCAD lets a
part declare any name it wants. A few are **object-type parameters** instead:
contributed by the part *type* rather than declared out of nothing, with a
meaning PartCAD itself acts on. They are therefore only available on the types
that can honour them. There are two groups.

The **CMF parameters** - ``color``, ``material``, ``finish``, ``sourceCmf`` and
``cmfConvention`` - are accepted by every part type and every assembly type (see
:ref:`cmf-parameters`). Whatever a part is built from, its source may state CMF
of its own - a STEP file per solid and per face, a script per sub-shape - and
these complete it, or with ``sourceCmf`` replace it.

``tolerance`` is accepted only by the types that build a single homogeneous
body - one solid, made of one thing - because that is what has to be true for
one tolerance to be true of the whole part. A mesh is one body: an STL file is a
surface with nothing inside it to vary. So is a solid built by a script, and so
is one extruded from a single sketch. ``stl``, ``cadquery``, ``build123d``,
``sdf``, ``scad`` and ``extrude`` accept it. A STEP file is not one body, and
``step`` rejects it, as does ``kicad``, which is a STEP file behind a footprint;
how precisely such a part has to be made has an answer of its own, below: see
:ref:`tolerance-field`. Every other part type rejects it too, but for a
different reason: whether it should accept it has not been decided yet.

Declaring one of these under ``parameters:`` of a type that does not accept it
is an error, not a warning. It costs the package that one part - the rest of
the package loads and builds as usual - and the command that found it reports a
failure. No other parameter name is restricted anywhere: what is policed is the
handful of names PartCAD gives a meaning to, not the right to declare
parameters. It is the parameter's *name* that is policed, too, and not the
shape of its declaration - any parameter may carry ``color:`` and ``material:``
fields of its own describing what one of its values looks like, whatever the
part type.

``tolerance`` is the one of them that has a default, ``0.0``: it reads
back as that on any type that accepts it, whether or not a part declares one.
The default is applied when the value is read and is never written into the
part's ``parameters:`` section, because that section is part of what the shape
cache is keyed on - writing a default in would move the cache key of every part
that never mentioned a tolerance, for a value nobody set. A tolerance somebody
did declare keys the cache like any other input, because it is one.

A tolerance of ``0.0`` means nobody said. It reads as a demand for perfect
precision, which is not something a manufacturer can be asked for, so
:doc:`pc qual test </cli>` fails a part that is going to be *made* and has no
tolerance - including a part reached through an assembly in the package. A part
that is bought rather than made is not asked: it comes as it comes.

A CadQuery or build123d script is handed every parameter the part declares, each
as a variable of the same name, and the script has to assign that name at its
own top level for the value to land anywhere - a parameter the script never
mentions is a parameter nobody will read, so naming one is an error and usually
a typo. Object-type parameters are the one exception, because the part may be
required to declare one the script has no use for: a script that assigns
``material`` still receives the declared material, and a script that does not
mention it is left alone rather than refused. Nothing else is forgiven. An SDF
script takes its parameters differently - they are prepended to it as
assignments - so this never arose there.

Each part may have a list of parameters that are passed into the scripts to
modify the part.
The parameters can be of types ``string``, ``float``, ``int``, ``bool`` and ``array``.
The parameter values can be restricted by specifying the list of possible values
in ``enum``, and an ``int`` or a ``float`` parameter by the range it may take in
``min`` and ``max``. Both are enforced, the same way (below).
The initial parameter value is set using ``default``.

.. code-block:: yaml

  parts:
    <part name>:
      # ...
      parameters:
        <param name>:
          type: <string|float|int|bool|array>
          enum: <(optional) list of possible values>
          min: <(optional, int and float only) the smallest value it may take>
          max: <(optional, int and float only) the largest value it may take>
          default: <default value>

``min`` and ``max`` are both included: ``min: 1`` takes 1 and refuses 0.9. They
say where whatever the parameter feeds stops making sense -- the smallest plate
a hole pattern fits, the last grade a material's numbers were measured for --
and a value outside them is refused wherever it comes from: a reference
(``plate;holes=11``), an ASSY link's ``params:``, an override in the user's
configuration, or the declared ``default``. A value that is not one of what
``enum`` lists is refused the same way (``bolt;finish=gold`` of an ``enum:
[plain, zinc]``). An ``int`` or a ``float`` parameter compares the values it is
given as numbers, and so may list them as numbers, ``enum: [8.8, 9.8, 10.9,
12.9]``, or as the text that spells them, ``enum: ["8.8", "9.8", "10.9",
"12.9"]``, and means one thing by either: ``10.9``, ``10.90`` and ``"10.9"`` are
one value of a float, and ``10``, ``10.0`` and ``"10.0"`` another (an ``int``'s
``enum`` lists whole numbers). Every other type lists text, and ``pc lint``
reports a number in its ``enum``: a ``string`` parameter compares what was
written, and YAML reads ``1.50`` as the number 1.5 and ``010`` as 8, so
``enum: [1.50]`` would refuse the ``1.50`` it was written to allow. The message
names the parameter, the value, the bound or the
allowed values, and the object, and a reference outside them costs that one
instance, while a default outside them is a declaration no value can fix, and
refuses the object. ``pc lint`` reports that last case, and a ``min`` above the
``max``, where they are written. The same holds for every kind of
object that declares parameters -- a sketch, an assembly, a scene, a provider,
a colour, a material, a finish, and the construction parameters of an
interface, which state their ``type`` to be told apart from a freedom of
movement (see :ref:`interface-parameters`).

An ``array`` is a list however a reference hands it over -- ``holes=30,40`` in a
name or on the command line, ``holes: [30, 40]`` in an ASSY file's ``params:``,
a list from the editor -- and its items keep the order they were given in. Each
item is read as the type the items of the declared ``default`` share, so
``default: [10, 20]`` makes ``holes=30,40`` the integers ``[30, 40]``; with an
empty default, or none, the items are text. One list of values is therefore one
instance, named ``<part>;holes=30,40`` and cached as one, whichever way it was
written.

There are several parameter names that are reserved for values used in
visualization, simulation calculations and, if applicable, manufacturing
(also referred to as **MCFT parameters** using their first letters):

- ``material``, ``color`` and ``finish``

  The CMF parameters: each a reference to a declaration of its kind, as
  ``<package>:<name>`` (see :ref:`cmf`). Some materials are declared in
  ``//pub/std/manufacturing/material``. They are accepted by every part type, and
  fill in what the part's source leaves unset (see :ref:`cmf-parameters`). A
  part in another colour is another item. A request to a manufacturing API does
  not carry the declarations yet: each part in it is sent as its format and its
  file (see :ref:`providers`). Handing a provider the declarations, to match by
  what other systems call them (``ids``), is planned.

  A part drawn with a texture -- wood grain, a fabric, a printed label -- names
  a colour whose ``display`` is an image (see :ref:`cmf-textures`). The texture
  is how that colour is drawn, not a parameter of its own.

- ``tolerance``

  An object-type parameter as well, and the one with a default: omitting it is
  the same as writing ``0.0``, which is a claim to perfect precision and is
  what ``pc qual test`` rejects on a part that is to be manufactured. Give it a real
  value on anything you intend to have made.

  ``step`` and ``kicad`` parts state this as a ``tolerance:`` field instead of
  as a parameter, and their file may state it for them; see
  :ref:`tolerance-field`.

A part whose colour or finish differs from face to face, or whose material
differs from solid to solid, states that through its source: a STEP file, a
script or an OpenSCAD model that colours what it builds (see :ref:`cmf`). The
CMF parameters then complete what the source leaves unset.

The MCFT parameters are not required and have no impact on parts that have
``vendor`` and ``sku`` set and that are procured using providers of the type
``store``.

The MCFT parameters are a request, and the request is a manufacturing one: they
say what the part should be made of, and how well, for the provider that will
make it. They are not a claim about a shape that exists. A part read from a STEP
file that already states its material does not answer them, and the answer is
not what an exporter writes into a file. That is :ref:`properties`, below.

.. _tolerance-field:

Tolerance on the types that state it in the file
------------------------------------------------

``step`` and ``kicad`` reject the ``tolerance`` *parameter*, for the reason
above, which would leave them with no way to say how precisely a part has to be
made and nothing to answer :doc:`pc qual test </cli>` with. They have one, because a
STEP file has somewhere of its own to say it: AP242 carries the whole of GD&T -
a plus/minus tolerance on a dimension, a flatness or a position tolerance on a
feature - so PartCAD reads the file.

Plenty of STEP files carry none of it. For them - and only on the types whose
file could have carried it - the part declaration takes a ``tolerance:``
**field** of its own:

.. code-block:: yaml

  parts:
    bracket:
      type: step
      tolerance: 0.1   # millimetres

It is a field rather than a parameter because it asks nothing of the type that
produces the shape: the file is read the same way whether or not it is there,
and nothing is built differently for it. It is accepted only on the types that
take it; declaring it anywhere else is the same per-object error that declaring
a rejected parameter is, and says ``field`` rather than ``parameter`` so that
the two are not confused. An ``alias`` or an ``enrich`` may carry it and
ignores it, like everything else it carries that describes how its source is
built.

There are then three places a part's tolerance can come from, and PartCAD reads
them in this order:

1. The ``tolerance:`` field, where the type takes one. It outranks the file: it
   is written precisely because the file did not say, and a file that later
   starts saying something else is a change to look at rather than one to adopt
   silently.
2. What the file itself states. A file that states one tolerance answers with
   it, whatever unit it is written in - a file in inches is read as inches.
3. The ``tolerance`` parameter, for the homogeneous types that accept it, with
   its default of ``0.0``.

A file that tolerances several features differently has no single tolerance, and
PartCAD does not invent one: the tightest overstates what most of the part
needs, the loosest understates what one of its features does, and an average is
true of nothing. It reads back as ``NaN`` instead, which means *tolerated,
feature by feature* - and ``pc qual test`` accepts it. Such a part does say how
precisely it has to be made, in more detail than one number holds, and the file
is what goes to the manufacturer.

What ``pc qual test`` rejects is still only a part that could have said and did not:
``0.0`` on a type that takes the field or the parameter. A part whose type takes
neither and whose file states nothing is reported differently again, naming the
type - that is a fact about the part type rather than about the declaration.

The geometric uncertainty every STEP file carries
(``UNCERTAINTY_MEASURE_WITH_UNIT``, typically ``1e-07`` mm) is deliberately not
read. It is the precision the geometry was written to, not a tolerance anybody
is being held to, and reading it would give every STEP file ever exported a
manufacturing tolerance no shop can work to.

.. _part-validation:

Validation
----------

What a part's geometry has to measure, as a STEP file's *geometric validation
properties* state it -- what its writer measured, for whoever reads the file to
compare with what they read:

.. code-block:: yaml

  parts:
    <part name>:
      # ...
      validation:
        volume: 11762.417     # mm^3
        centroid: [0, 0, 0]   # mm, in the part's own frame

``pc qual test`` holds the part to it (see :ref:`test-validation`). A part a
``type: step`` assembly makes of a product the file states them for carries
them here (see :ref:`assembly_step_products`); any other part may declare them,
as a statement of what it has to measure. Nothing in it is built into the part.

.. _properties:

Properties
----------

Properties are **outputs**. They are what instantiating the object produced -
what the resulting shape reports about itself - and they are declared where the
shape cannot report them on its own. A mesh has no material and no mass, so the
only way a part read from an STL has either is to say so; a URDF import fills
this section in from what the file already stated.

.. code-block:: yaml

  parts:
    <part name>:
      # ...
      properties:
        material: <(optional) the name of the material this shape is made of>
        color: <(optional) "#RRGGBB" or "#RRGGBBAA">
        oneSided: <(optional) true to draw it from the front of its faces only>
        physics: # (optional)
          mass: ... # kg
          # ... see the full list under "Parts" above

Assemblies take the same section. Nothing in it takes part in the shape cache -
it says nothing about the geometry - which also means nothing notices when an
edit to the CAD invalidates it. It does travel with the shape: a property
declared on a part is carried on the shape that part produces, through the cache
and through every assembly that embeds it, so an export of a whole robot finds
each link's properties on the link. That is also where the properties inherit
the caching a name and a placement already have: an object's own are stamped on
from its configuration every time it is read, but the ones on the parts *inside*
a cached assembly are part of that assembly's cached tree, and editing them does
not invalidate it any more than renaming a part does. ``pc system reset``, or a
change to something the assembly does hash, is what picks them up.

``color`` is what a shape is drawn in: by ``pc design render``'s ``svg``, ``png`` and
``jpeg`` (see :doc:`/config_output`) and by the IDE's Digital Thread, in every
pane that draws the shape in 3D. An assembly that states one colours everything
inside it that states none, and a part inside it that states its own keeps it.
A shape that states no colour -- most of them -- is drawn in goldenrod,
``#DAA520``, which is the colour OCCT draws a shape nobody coloured. A
``material`` written here says nothing about how a part looks, so a part made of
one and stating no colour is goldenrod too. A part whose ``material`` parameter
names a CMF material that claims a colour (see :ref:`cmf-declarations`), and
whose ``color`` parameter names none, is drawn in that colour.

``oneSided`` is how a shape is drawn too, by the same three and by the IDE: from
the front of its faces only -- the side their normals point to -- and not at all
from behind. It is what a :ref:`wall <walls>` reports about itself, and it is
inherited the way a colour is, on its own: an assembly that states it makes
everything in it one-sided that does not say otherwise, whatever colour each of
them is. A drawing leaves out the faces the camera would see from behind before
it hides anything, so what is behind them shows; a face seen exactly edge-on is
kept.

Every ``physics`` property has a PartCAD name and a PartCAD unit, and the set of
them is closed. Lengths are millimetres and angles degrees, as everywhere else
in PartCAD; everything else is SI, so a mass is kilograms, a density kg/m³ and
an inertia tensor kg·m². Nothing is stored under the name of the format it came
from: a URDF import reads ``<inertial>`` and the friction and contact settings
of a ``<gazebo>`` block into these properties one value at a time, and a URDF
export writes each of them back into the element that states it. A URDF that
says something PartCAD has no property for stops the import instead of being
carried opaquely, and a property PartCAD holds that URDF cannot state is
reported when it is exported. See :ref:`sim-urdf`.

Most parts state none of these, and have most of them all the same. A shape
made of a :ref:`material <materials>` has the material's ``mu`` as its
``friction`` and the material's ``density`` as its ``density`` -- the same unit,
so nothing is converted -- and a shape with a solid in it has a mass, a centre
of mass and an inertia: its solid at that density. PartCAD works these out in
one order, everywhere:

=================  ==========================================================
property           where it comes from, first one that applies
=================  ==========================================================
``density``        stated; else the material's (below); else, for an export
                   only, the export's ``density`` parameter, else 2700 kg/m³
``mass``           stated; else the volume at that density
``centerOfMass``   stated; else the centroid of the solid
``inertia``        stated; else the solid's, scaled to the mass above
``friction``       stated; else the material's ``mu``
=================  ==========================================================

So a part that states its mass and nothing else still turns the way its solid
says it does, at the weight it says it is. The centre of mass is the solid's
centroid whatever it is made of -- a homogeneous solid balances there at any
density -- and the inertia is the solid's at the density that makes it weigh
its mass, stated or derived, so the three agree. A part that states no mass,
states no density and is made of nothing that does has no known mass, and
``pc info`` says so rather than inventing one; an export weighs it at the
export's ``density`` parameter, or at aluminium's 2700 kg/m³, because a
simulator handed a body with no mass makes one up regardless.

The material a part is made of is the one it declares -- its ``material``
parameter, which is what ``properties: material`` carries -- and, where it
declares none, the one its source makes every solid of it of: a STEP file's, a
script's, a part type's (see :ref:`cmf-sources`), converted into PartCAD's
references as the part is read. Its ``density`` then says where it came from
(``the material //pub/std/manufacturing/material/metal:steel-1018, which its
source makes every solid of``). A source that makes the solids of several
materials, or says what only some of them are made of, leaves the part with no
known mass: each material's solids would have to be measured apart, which they
are not yet, and ``pc info`` says which of the two it was. Finding that out
reads the part's geometry, from the cache or by building it, where a part that
declares its material is weighed from the cache alone.

``pc info`` reports all of this as ``MassProperties`` -- each value with its
unit and where it came from -- and an assembly's as its parts' added up in its
own frame. A part's values are cached, and go stale exactly when they should:
the entry is keyed on the part's own cache key, so an edit to its CAD is a new
one, and on what the derivation reads besides the geometry -- the density and
where it came from, and the values the part states -- so an edit to its
material's density, or to its stated mass, is a new one too, and an edit to
anything else is not. See :ref:`sim-physics` for what a simulation does with
them.

A file type that has a way to state these declares ``properties: true`` in its
``export:`` section, and is handed them keyed by the full name of the shape they
belong to -- already worked out in the order above, so that an exporter writes
a mass and never computes one. URDF is the one built-in format that does. Each
shape with a solid in it is handed its measured ``volume`` beside them, in
mm³, and that volume's centroid as ``centerOfVolume``, in mm: not properties a
part states, but what it displaces of the fluid a :ref:`scene <scenes>` is
filled with and where the fluid lifts it from, which is how a simulation buoys
it. A float states its mass and still pushes aside the whole of its solid, and
a float that states a low ``centerOfMass`` is still lifted from its middle --
which is what rights it -- so both are measured rather than worked back out of
a mass and a density.
