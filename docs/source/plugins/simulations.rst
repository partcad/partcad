.. _simulate:

###########
Simulations
###########

A **simulation plugin** teaches PartCAD to run a physics simulator. It is the
third kind of implementation declared in the same form as
:doc:`an output type </plugins/output>` -- a ``path`` to a script, the sandbox
that script needs, and the parameters it is handed -- and it is what turns an
object's claim about its *behaviour* into something that can be checked.

A part says what it **is**. ``multibody:`` is where a part, an assembly or a
scene says what it is supposed to **do** once it is placed in a world and the
world is switched on -- or, more often, what it is supposed *not* to do: not
fall over, not slide off, not come apart. It is one of the
:ref:`engineering analyses <engineering-analysis>`: ``pc cae multibody`` runs those, and ``pc qual test``
holds the object to them every time it runs, as its ``multibody`` check. A plugin is
what an analysis's :doc:`implementation </plugins/analyses>` is, declared in a
section of its own because what it is handed is a world and not a solid.

**PartCAD ships no simulator.** It ships the concept -- this section, the
sandbox a plugin runs in, and the export a scene reaches the simulator through
-- and a package supplies the physics.

What a simulation plugin is for
===============================

- **Proving a behavioural requirement.** A ``multibody:`` scenario that names a
  ``feature:`` of the object's ``requirements:`` becomes the evidence for that
  feature, which is otherwise a sentence no program can measure.
- **Catching what geometry cannot show.** A stack that stands, a gripper that
  holds, a robot that does not tip on a slope: nothing about the shapes says any
  of it.
- **Regression-testing motion.** The simulations run in ``pc qual test``, through the
  cache, so a change that makes a mechanism bind is a failed check rather than a
  discovery.
- **Wrapping one engine once.** A plugin brings the engine, the scene format it
  reads, and reports in the terms every engine does (:ref:`sim-state`), so every
  package writes the same kind of ``validation:`` whichever engine runs it.

Using one
=========

Declare the simulation on the object, naming the plugin by full path or leaving
it to the user configuration (``caeMultibodyImplementation``):

.. code-block:: yaml

  parts:            # or assemblies:, or scenes:
    <name>:
      multibody:
        <simulation name>:
          desc: <(optional) what this simulation is about>
          feature: <(optional) the requirement it stands behind, or a list of them>
          scene: <(optional) the scene to place this object in, by full path>
          offset: <(optional) OCCT Location object: where in that scene it goes>
          implementation: <(optional) the simulation plugin, by full path; caeMultibodyImplementation when left out>
          validation: <(optional) the criteria that hold when it went as it should>
          params: <(optional) parameter values handed to the plugin>

What each key means is in :ref:`sim-declaring`, the scene an object is placed in
and how to write one in :ref:`sim-scenes`, and what a ``validation:`` is
evaluated over in :ref:`sim-validation`.

Every run is also asked for a picture of the scene before and after, taken from
where the scene is rendered from: the ``viewport_origin`` and ``viewport_up`` of
its ``render: png:``, or of its package's when the scene states none; see
:doc:`/digital_thread/lifecycle/simulation`.

Then:

.. code-block:: shell

  pc cae multibody :bracket                      # every simulation the object declares
  pc cae multibody -f holds-the-shelf :bracket   # one of them
  pc cae multibody --json :bracket               # everything the simulator reported, not just the verdict
  pc qual test -f multibody :bracket             # the same runs, as a check

Every run is also asked for a picture of the scene before and after, taken from
where the scene is rendered from: the ``viewport_origin`` and ``viewport_up`` of
its ``render: png:``, or of its package's when the scene states none.

Writing one
===========

A simulation plugin is the third kind of implementation a package can declare,
beside the export and render ones of :ref:`output-files`, and it is declared in
exactly the same form -- a ``path`` to a script, the sandbox that script needs,
and the parameters it is handed:

.. code-block:: yaml

  analysis:
    <name>:
      kind: multibody
      desc: <(optional) textual description>
      url: <(optional) where to read about it: a product page, a datasheet, a standard>
      path: <the script that runs the simulation>
      package: <(optional) the package holding it, when it is not this one>
      format: <the file type the scene is exported to before the plugin starts>
      formatOptions: <(optional) export parameters for that conversion>
      pythonVersion: <(optional) the sandbox interpreter>
      pythonRequirements: <(optional) what that sandbox needs installed>
      pythonIndexUrls: <(optional) package indexes searched besides PyPI for them, https only>
      gpu: <(optional) true for an engine that needs an NVIDIA GPU>
      parameters: <(optional) the long form of its parameters: a type, bounds, allowed values, a description each>
      <anything else>: <a parameter handed to the script, with its default>

The contract is narrow on purpose: **a scene with the subject in it goes in, as
a file in the format** ``format:`` **names, and JSON carrying** ``before`` **and**
``after`` **comes out.** The scene arrives as a file because a simulator reads
its own model format and PartCAD already knows how to write several -- which is
also what keeps a plugin free of any CAD dependency.

The exporter for ``format:`` is looked up in the plugin's own package as well as
in the scene's, beneath it, which is how a plugin implements the format it
reads: an engine's scene format belongs to that engine's plugin, so each plugin
declares the ``export:`` that writes it beside the engine that runs it,
and a package that re-tunes that export for its own scenes still wins.
``formatOptions:`` is how the plugin asks for the export -- a physics run wants
every body free to move, the opposite of what a scene means on its own.

An engine that reads URDF needs no exporter of its own: ``format: urdf`` is
PartCAD's built-in one, and ``formatOptions: {names_file: true}`` has it write
``<file>.names.json`` beside the URDF -- which URDF name each PartCAD body and
joint became, each joint's map back to PartCAD's units, and, since a URDF
states no starting position, the value each joint starts at (``initial``) and
where each body starts (``pose``). The MJCF and SDFormat plugins' exporters
write the same file; PartCAD's ``naming`` and ``kinematics`` read it.

An engine that needs an NVIDIA GPU says ``gpu: true``. It runs where it can
reach one: in a container of the image it names, handed the GPU through the
NVIDIA Container Toolkit, and otherwise -- no toolkit, no image of its own
(PartCAD's carries no graphics stack), a container on another machine -- in
the next best sandbox on the host. A ``docker`` sandbox somebody chose
(``pythonSandbox``, ``useDocker``) is kept instead: the plugin runs in it, handed
the GPU where it can be and otherwise without one, and PartCAD warns why. On a
machine with no NVIDIA GPU its check is skipped rather than failed, as one that
names an image is on a machine with no container runtime. A requirement only its
publisher's index serves is found through ``pythonIndexUrls``
(``https://pypi.nvidia.com`` for Isaac Sim's), searched besides PyPI and never
instead of it.

The script runs in a PartCAD sandbox with two globals. ``request`` holds the
plugin's declared parameters, overridden by the ``params:`` of the declaration
being run, and then ``scene_file`` (the absolute path of the exported scene),
``scene_format``, ``scene_name``, ``subject`` (the full path of the object being
simulated), ``subject_kind`` and ``simulation`` (the declaration's name)
-- and, for a scene that states one, ``world``: its ``gravity`` in m/s^2 and the
``medium`` it is filled with, a material with its ``density`` and
``viscosity``. A scene format that writes the world down (MJCF, SDFormat) has it
in the file too; one that cannot (URDF) has it only here. A ``gravity`` among
the parameters is the declaration's own, and wins over the scene's.
``path`` is a directory the run may write anything into -- a trajectory, a log
-- which is kept and cached with the result: the run's *record*, which
``request`` names under ``record`` too. What the plugin wants an export to hand
out -- the model exactly as the simulator was handed it, the scene it was started
with -- it keeps there by type, through the record writer, and declares the
types on its file type, so that ``pc qual sim export`` can refuse one that is not
kept without running anything (see :ref:`pc qual sim export <qual-sim-export>`).
What ``pc qual sim render`` draws from is the two pictures and the recording the
run reports under ``snapshots`` and ``video`` -- read from the run directory, not
through ``keeps:`` -- so a plugin that records them is drawn as it is: the sheet
of the run, a frame of it, a trimmed recording, with no change to the plugin.
How its runs are drawn is a ``render:`` under its declaration, or a
``analysis: multibody: render:`` of its package (see :ref:`how a run's result is drawn
<record-render-config>`):

.. code-block:: yaml

  analysis:
    mujoco:
      kind: multibody
      path: simulate.py
      format: mjcf
      keeps: [mjcf]          # or a map: '{world: {directory: true, desc: ...}}'

.. code-block:: python

  import record

  kept = record.Record(request)
  kept.keep("mjcf", request["scene_file"])   # already in the run directory: kept where it is
  kept.write()

A file already in the run directory stays where it is; one elsewhere is copied
in, and a directory is kept whole. A plugin that declares no ``keeps:`` keeps
nothing, and goes on working unchanged; the states before and after are
exported as YAML or JSON whatever it keeps. The script sets ``output``, or
defines ``process(path, request)`` returning it:

.. code-block:: python

  output = {"success": True, "before": {...}, "after": {...}}
  output = {"success": False, "exception": "..."}

A success without ``before`` and ``after``, each an object, is refused. What is
inside those two is :ref:`the state <sim-state>`. Anything else beside them is the
plugin's own: PartCAD carries it to the ``validation:`` as ``result`` and reads none of it --
except ``warnings`` and ``notes``, lists of sentences logged as ``WARNING`` and
``INFO``: a summary of the run is a note. And except ``findings`` whose ``severity`` is
``error``, each with a ``message``: why the run is not to be trusted. They fail it whatever its
``validation:`` made of the numbers, as an analysis's do, where a ``success`` of false would throw
away what there is to look at.

.. _sim-engine-aero:

What a flow does to a body
--------------------------

An engine that lists ``aero`` in its ``reads:`` may be handed ``request["aero"]``, where a
scenario :ref:`states one <sim-aero>`: what a stream does to one body from every side it was
worked out from, as plain data.

``directions``, ``force``, ``moment``
  a list each, a row per side: which way the stream goes, of length one; the force in m², and
  the moment in m³, which times the pressure of the stream (half the density times the speed
  squared) are newtons and newton metres. All in the object's own frame.

``point``
  in mm and the object's frame, what the moments are about.

``members``
  where the flow says what each member of an assembly bears, one entry each: its ``name``, its own
  ``force`` and ``moment``, a row per side as above and about the same ``point``, and ``at``, in mm, where on
  it that acts. They add up to the whole.

``placement``
  where the object is in the scene as the run starts: an engine whose bodies have frames of
  their own finds the object's in the body's from it.

``body``
  the body it is of, by PartCAD's name; ``None`` for the only one that is free to move.

``between``
  which of the sides are next to each other, by their rows: two for a sweep of one angle, and four,
  in turn round it, for each step of one of two. Nothing is known but between them.

``from``, ``speed``, ``medium``
  whose answer it is, the speed in m/s it was worked out at, and in what: the ``material``, its
  ``density`` and its ``viscosity``. PartCAD refuses a flow of another medium than the run's.

``aero_table``, importable in the sandbox as ``naming`` and ``kinematics`` are, reads it, so
that every engine means the same between two sides:

.. code-block:: python

  import aero_table

  table = aero_table.Table(request["aero"])
  force, moment, off = table.at(stream)        # any length: only which way it goes counts
  pressure = 0.5 * density * speed ** 2        # of the stream less the body's own velocity

``off`` is how many degrees the stream is outside of what was swept, and nought between its
sides: past an end of a polar, on the half of it nobody asked about, out of the plane of a
sweep of one angle. What comes back there is of the nearest place that was swept, and is no
answer for this stream, so an engine that is pushed by it past ``aero_table.MARGIN`` stops
and says so as a finding of severity ``error`` (above), unless its package was told to go on.
``table.members`` is a table for each member, with a ``center``: where there are any, ask each with the medium's velocity less
that of the body *there*, and add them up. The force
takes the place of the engine's own drag on that body, and does not come on top of it.

.. _sim-state:

The state: ``before`` and ``after``
-----------------------------------

What an engine reports of the world at an instant is **PartCAD's contract and not
the plugin's vocabulary**: a criterion reads it, so one written against one engine
is judged against another; the Digital Thread draws each body where it puts it;
and an analysis of a part may be loaded with what acted on it. Lengths are in
millimetres, turns in degrees, and names are the ones PartCAD gave the bodies and
the joints, whatever the engine's own file had to call them
(``formatOptions: {names_file: true}`` is how a plugin gets them back):

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Key
     - What it is
   * - ``time``
     - simulated seconds at the reading
   * - ``bodies.<name>.pos``, ``bodies.<name>.quat``
     - where the body is in the world, ``[x, y, z]`` in mm, and how it is turned,
       ``[w, x, y, z]``
   * - ``bodies.<name>.mass``, ``bodies.<name>.com``
     - its mass, in kg, and its centre of mass in the world, in mm
   * - ``bodies.<name>.loads``
     - what acts on it: its weight, its contacts, what each of its joints passes it
       (:ref:`sim-loads`)
   * - ``joints.<name>.type``
     - ``revolute``, ``continuous``, ``prismatic``, ``ball`` ...
   * - ``joints.<name>.pos``, ``joints.<name>.vel``
     - degrees of a turn or mm of a move, and how fast that changes
   * - ``joints.<name>.effort``
     - what drives it, in N·m or N

A plugin may report more, and an engine may know less. **PartCAD checks a reading
when the run comes back** and says in a warning what of ``time``, ``bodies``, and
each body's ``pos`` and ``quat`` is missing -- never as a failure, since the run
happened -- and the rest is left out where the engine does not measure it, rather
than reported as nought. ``pc cae info multibody`` prints the table.

**What it can do.** Before a run that is not answered from the cache, PartCAD asks
the plugin what it can do, the way it asks a provider for its capabilities: the
script is run with ``request`` holding the plugin's declared parameters and
``"api": "caps"`` -- no scene, no subject -- and answers with what it can, under
``caps``, instead of ``before`` and ``after``:

.. code-block:: python

  def process(path, request):
      if request.get("api") == "caps":
          return {"success": True, "caps": {"friction": ["part", "face", "direction"]}}
      ...

The answer is remembered for as long as the context lives, so it is asked once
per plugin release. One capability is read so far: ``friction``, how finely the
engine applies friction. Every engine applies one per part. ``face`` is a
plugin whose engine applies friction to one collision element at a time, and
whose exporter writes a collision element per friction. ``direction`` is one
whose engine also applies a second coefficient across the direction the first
applies along.

The exporter reads a part's friction per face as its ``faceFriction`` property:
one ``[along, across, direction]`` per face, in ``TopExp::MapShapes`` order. It is
among the properties PartCAD resolves for an export, so the file type the plugin
reads has to declare ``properties: true`` (see :ref:`properties`), as a format
that states a mass or a friction does; one that does not is handed no friction
at all.
``direction`` is the angle of the face's lay, by the convention of
:ref:`cmf-friction` (the ``lay`` module turns it into a vector), or ``null`` for
a face that grips alike every way. Without ``direction`` in the plugin's
capabilities, each face comes with its lower figure both ways. Any other plugin,
including one that takes the request for a run and fails, gets one friction
per part, and the run warns about the parts that lose their faces' figures that
way (see :ref:`sim-engines`).

A parameter is declared as a default (``duration: 10.0``) or, to say what it is
and what it may be, in the long form under ``parameters:`` that an analysis
implementation's take (see :ref:`cae-section`); the script is handed each
default either way. ``pc sim params`` lists them, and ``pc sim info`` describes
the engine whole, as ``pc cae params multibody`` and ``pc cae info multibody`` do of the
one a scenario runs in::

  pc sim params -e //pub/feature/simulate/mujoco:mujoco
  pc cae info multibody -f sinks :block      # the engine that simulation runs in, and every simulation of the block

What :ref:`sim-validation` describes is the state every plugin of the index
reports, so a validation reads the same whichever of them ran.

.. _sim-feeds:

Handing over frames: a feed
===========================

A plugin that says ``feed:`` on its declaration hands over the run frame by
frame, as it has each one, and PartCAD draws the run itself -- from any
viewpoint, at any size, over any stretch, afterwards, without running it again
(:ref:`pc qual sim render <qual-sim-render>`). The frames go into a spool the
request names, through ``feed.Producer`` -- ``feed.py``, the copy beside PartCAD's
wrappers, which the wrapper puts on the path -- each written whole under its
number and taken while the plugin is still running, in a sandbox that shares
this machine's files and in one that is sent them alike. They are kept in the
cache under the run's key, never in a package or a record.

``feed: poses`` is the case of a run of rigid bodies, which ``partcad-sim-mujoco``
and ``partcad-sim-gazebo`` hand over: a time, and where each body PartCAD named
is:

.. code-block:: python

  import feed

  def process(path, request):
      producer = feed.Producer(request)
      for t in times:
          if producer.due(t):                      # at the feed's own rate, 25 a second
              producer.frame(t, {"block": {"pos": [x, y, z], "quat": [w, qx, qy, qz]}})
      ...

A frame's time, in seconds, is a number no further from nought than a billion
(``feed.MAX_TIME``), each later than the one before; a frame at any other is
refused and said, and the frames after it are held to the last one taken.

``feed: mesh`` is the case of what deforms -- a soft body, a free surface, a part
bending: a time and the points of a mesh, in millimetres, with, optionally, a
value or a colour per point, and its triangles said with the first frame and
with any frame whose connectivity changes:

.. code-block:: yaml

  analysis:
    plate:
      kind: multibody
      path: simulate.py
      format: stubfmt
      feed: mesh

.. code-block:: python

  import feed

  def process(path, request):
      producer = feed.Producer(request)
      producer.manifest(value={"name": "deflection", "unit": "mm"}, duration=2.0)
      for k, t in enumerate(times):
          if not producer.due(t):
              continue
          points, values = solve(t)                # (n, 3) millimetres, and n numbers
          producer.mesh_frame(t, points, triangles if k == 0 else None, values=values)
      if producer.problem:
          raise RuntimeError(producer.problem)
      return {"success": True, "before": {...}, "after": {...}}

``colours=`` hands a colour per point instead, as RGB or RGBA bytes. A frame is one file,
a fixed header that says its counts and the arrays after it, and it is held to
what it says before anything else of it is looked at: a frame of more than
16,777,216 points or 33,554,432 triangles, or longer than a gibibyte, a file whose
length is not what its counts say, a time that is no number or further from nought
than a billion seconds, a link, a FIFO or anything else in the spool is refused,
removed and said, and the run goes on with the frames after it. Each kind of
refusal is said once: the first, and how many more there were like it. When the
run ends it says how many of the frames it handed over were refused, and which. A
refused frame is left out, for either kind of feed: a video or a glTF of the run
is drawn from the frames it kept, a video showing the picture before a refused
frame in its place, so that it lasts as long as the run -- and the run is not
made again to look for it. A picture of the refused frame itself is what cannot
be drawn, and says so. A frame whose triangles were said by a refused frame has
none of its own, and is refused too, until a frame says its triangles again.
What was said of a run's feed is in the answer of every render of it, a run read
back from the cache included, as the Save dialog shows it. A spool the plugin replaced while it ran -- moved away, a link
put in its place -- is said too: nothing is read through what is there, and what
the run left in PartCAD's directory of spools, the spool moved away among it,
is removed when it ends.
**The daemon reads each frame's header and nothing else of it**: a frame is kept
in the cache as the file the plugin wrote, and put back into a drawing's spool a
piece at a time. **A drawing of the run is held to ``drawMaxTriangles``,
``drawMaxWork`` and ``drawMaxMemory`` by the frames' headers alone**, before any
frame is copied into its spool and before anything is started to draw it, a type
a package supplies as much as PartCAD's own: each frame's triangles, which the
frames after it that say none are drawn with; the frames times their
points; and what is held of them -- every frame it is handed, for a type that
takes frames (``frames: mesh``) and for ``-t glb``, whose targets hold them all,
else the largest, read twice over as a frame is. What reads its points is the
process that draws them: PartCAD's own drawing checks each frame again as it
reads it, and refuses a point or a value that is no number, a triangle on a
point the frame does not have, and a frame with no extent -- every point at one
place, nothing of it to draw -- naming the frame. Every drawing PartCAD starts --
its own and a type a package supplies -- runs under a limit on its address
space, set by PartCAD's wrapper in the process it starts, in a container as on
this machine: what that process has mapped when the limit is set (the
interpreter, NumPy, and the stacks and arenas its threads reserved, which grow
with the number of cores), plus ``drawMaxMemory``, plus a gibibyte of headroom.
It is a limit on address space, not on memory held, and it is well above
``drawMaxMemory``: with the setting at 1,000,000 bytes it was 1,466,978,880 bytes
where it was measured, and at the default 4 GiB, 6,326,284,288. A program the
drawing starts -- the encoder of a video, ``encode`` -- inherits that same limit
rather than one of its own. Where the platform has no such limit (macOS takes
one and does not enforce it; Windows has none) the drawing says so once, and a
type a package supplies is then held to the headers' bounds and to nothing else.

PartCAD draws a mesh run as it draws one of poses, with the built-in types: a
frame at ``--at`` and the sheet of the run, on PartCAD's ramp with a row saying
the value's range where the frames carry values, lit where they carry colours
or nothing; a video of every frame of the stretch, drawn once the run is over
(the run is watched by how far it has got, not live); and ``-t glb``, a glTF of
morph targets -- the mesh once, a target a frame, its points and its colours,
and a weights channel moving from each target to the next between their frames
-- which the Multibody tab's **3D** plays as it plays a run of poses, with the
scale its colours are on beside it, as the Analysis tab draws a result's. That
glTF holds every frame's points, and their colours, in full: **frames x points x
24 bytes** where it is coloured (12 where it is not), and its triangles once --
a mesh of 160,000 points over 40 frames is a file of 157 MB, and writing it
holds some ten times that (1.58 GB was measured). A video of the run is the
small form of what it shows, and ``vmesh`` (a type a package supplies, see
:ref:`a type that takes frames <output-frames>`) the small form of the mesh
itself; ``--from``, ``--to`` and ``--fps`` make any of them shorter. A trajectory (``-t csv``) is a
table of bodies, which a mesh has none of, and is refused saying so. A type a
package supplies can be handed the frames themselves (``frames: mesh``, see
:ref:`a type that takes frames <output-frames>`).

A run whose frames carry a value per point is drawn as an analysis's result
is: on white unless ``--background`` says another colour, with its legend, and
coloured on the values of what is drawn -- a frame at ``--at`` on its own lowest
and highest value, the sheet on those of its first and last frames, a video and
a glTF on those of the stretch they show. So two pictures of one run at two
times are on two scales unless ``--range <low>:<high>`` (the ``range`` of a
``analysis: multibody: render:`` type, two numbers) puts both on one; the legend then
says the range was asked. A run that hands over no values -- a mesh with
colours or none, a run of poses, a recording -- refuses ``--range``, saying why.

.. code-block:: shell

  PC_TELEMETRY_TYPE=none pc --no-ansi qual sim render -t png --at 0.2 --range 0:10 :plate
  PC_TELEMETRY_TYPE=none pc --no-ansi qual sim render -t png --at 1.96 --range 0:10 :plate

Neither plugin PartCAD maintains hands over a mesh today: MuJoCo and Gazebo move
rigid bodies. The nearest is MuJoCo's deformable bodies (``flexcomp``), whose
points MuJoCo works out every step (``mjData.flexvert_xpos``), which its plugin
could hand over for a model that has one; a soft-body engine such as SOFA would
be a plugin of its own. The feed is tested with a stub plugin, a plate bending
over fifty frames.

.. _sim-engine-table:

The engines there are
=====================

**PartCAD ships none of these.** A simulator is somebody's program with a
release cycle of its own, so PartCAD ships the concept -- this section, the
sandbox a plugin runs in, and the export a scene reaches it through -- and a
package supplies the physics. The public index has six, each under
``//pub/feature/simulate``, and each reports :ref:`the state <sim-state>`:

.. list-table::
   :header-rows: 1
   :widths: 24 20 18 38

   * - ``implementation:``
     - Engine
     - What it is handed
     - Where it runs, and what to know
   * - ``//pub/feature/simulate/mujoco:mujoco``
     - `MuJoCo <https://mujoco.org/>`_
     - MJCF
     - **The default.** A wheel, installed into the sandbox. Every joint type, every
       load, a fluid's drag and lift.
   * - ``//pub/feature/simulate/gazebo:gazebo``
     - `Gazebo <https://gazebosim.org/>`_
     - SDFormat
     - A ``gz`` on this machine, or the image it names. Friction per face and per
       direction; no medium.
   * - ``//pub/feature/simulate/pybullet:pybullet``
     - `Bullet <https://pybullet.org/>`_
     - URDF
     - A package installed into the sandbox. A fluid's lift, and not its drag.
   * - ``//pub/feature/simulate/physx:physx``
     - `PhysX 5 <https://github.com/NVIDIA-Omniverse/PhysX>`_, through
       `SAPIEN <https://sapien.ucsd.edu/>`_
     - URDF
     - A wheel, installed into the sandbox. A fluid's lift, and not its drag; a joint's
       friction is reported and not modelled.
   * - ``//pub/feature/simulate/isaac:isaac``
     - `NVIDIA Isaac Sim <https://developer.nvidia.com/isaac/sim>`_
     - URDF
     - An NVIDIA GPU, and NVIDIA's licence accepted (``accept_nvidia_eula``). As PhysX
       otherwise.
   * - ``//pub/feature/simulate/webots:webots``
     - `Webots <https://cyberbotics.com/>`_
     - a Webots world
     - A Webots on this machine, or the image it names. ``loads`` are a body's weight
       and a fluid's lift alone.

What each models is its own README's to say; the packages are ``partcad-sim-<engine>``
at `github.com/partcad <https://github.com/partcad>`_. MuJoCo's, Gazebo's and
Webots's carry their format as well: the
:doc:`export type </plugins/output>` that writes it and the
:doc:`application entry </plugins/applications>` that opens it, and the first two
the :doc:`importer </plugins/importers>` that reads it. Those that take URDF use
PartCAD's own.

An example
==========

``examples/feature_simulate`` is the worked example. Its scenes are arrangements
of blocks that each declare a ``multibody:`` scenario with a ``validation:`` over how
far anything moved: ``stable`` is supposed to stand, ``unstable``, ``slippery``
and ``tilted`` are supposed not to, and ``tank`` is filled with water so that
buoyancy and drag are exercised too.

.. code-block:: shell

  cd examples/feature_simulate
  pc cae multibody :stable                 # the stack that stands
  pc cae multibody --json :stable          # the body positions before and after
  pc qual test -f multibody                # all of them, as checks

:ref:`sim-engines` says what MuJoCo and Gazebo each model and what they do not, and
:ref:`sim-validation` what a criterion reads.

See :doc:`/digital_thread/lifecycle/simulation` for the whole chapter on
simulating, and :ref:`sim-declaring` for every key of the declaration.
