.. _simulate:

###########
Simulations
###########

A **simulation plugin** teaches PartCAD to run a physics simulator. It is the
third kind of implementation declared in the same form as
:doc:`an output type </plugins/output>` -- a ``path`` to a script, the sandbox
that script needs, and the parameters it is handed -- and it is what turns an
object's claim about its *behaviour* into something that can be checked.

A part says what it **is**. ``qual: sim:`` is where a part, an assembly or a
scene says what it is supposed to **do** once it is placed in a world and the
world is switched on -- or, more often, what it is supposed *not* to do: not
fall over, not slide off, not come apart. ``pc qual test --simulation`` runs those, and ``pc qual test``
holds the object to them every time it runs, as its ``sim`` check.

**PartCAD ships no simulator.** It ships the concept -- this section, the
sandbox a plugin runs in, and the export a scene reaches the simulator through
-- and a package supplies the physics.

What a simulation plugin is for
===============================

- **Proving a behavioural requirement.** A ``qual: sim:`` entry that names a
  ``feature:`` of the object's ``requirements:`` becomes the evidence for that
  feature, which is otherwise a sentence no program can measure.
- **Catching what geometry cannot show.** A stack that stands, a gripper that
  holds, a robot that does not tip on a slope: nothing about the shapes says any
  of it.
- **Regression-testing motion.** The simulations run in ``pc qual test``, through the
  cache, so a change that makes a mechanism bind is a failed check rather than a
  discovery.
- **Wrapping one engine once.** A plugin brings the engine, the scene format it
  reads and the vocabulary it reports in, so every package using it writes the
  same kind of ``validation:``.

Using one
=========

Declare the simulation on the object, naming the plugin by full path:

.. code-block:: yaml

  parts:            # or assemblies:, or scenes:
    <name>:
      qual:
        sim:
          <simulation name>:
            desc: <(optional) what this simulation is about>
            scene: <(optional) the scene to place this object in, by full path>
            offset: <(optional) OCCT Location object: where in that scene it goes>
            path: <the simulation plugin, by full path; there is no default>
            validation: <(optional) a Python expression that is true when it went as it should>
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

  pc qual test --simulation :bracket                # every simulation the object declares
  pc qual test --simulation -f holds-the-shelf :bracket   # one of them
  pc qual test --simulation --json :bracket         # everything the simulator reported, not just the verdict
  pc qual test -f sim :bracket        # the same runs, as a check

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

  simulation:
    <name>:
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
declares the ``export:`` that writes it beside the ``simulation:`` that runs it,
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
``simulation: render:`` of its package (see :ref:`how a run's result is drawn
<record-render-config>`):

.. code-block:: yaml

  simulation:
    mujoco:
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
inside them, and anything else beside them, is the plugin's own vocabulary:
PartCAD carries it to the ``validation:`` expression and reads none of it --
except ``warnings`` and ``notes``, lists of sentences logged as ``WARNING`` and
``INFO``: a summary of the run is a note.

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
the engine whole::

  pc sim params -e //pub/feature/simulate/mujoco:mujoco
  pc sim info -f sinks :block      # the engine that simulation runs in, and every simulation of the block

The two plugins PartCAD maintains share one vocabulary, described in
:ref:`sim-validation`, and a plugin that reports the same is one whose
validations read the same.

An example
==========

**PartCAD ships none of these.** A simulator is somebody's program with a
release cycle of its own, so PartCAD ships the concept -- this section, the
sandbox a plugin runs in, and the export a scene reaches it through -- and a
package supplies the physics. :ref:`sim-engines` lists the two there are.

Each of the two is one package carrying everything its format needs -- the
:doc:`importer </plugins/importers>` that reads it, the
:doc:`export type </plugins/output>` that writes it, the
:doc:`application entry </plugins/applications>` that opens it, and the
simulation plugin that runs it:

.. list-table::
   :header-rows: 1

   * - package
     - engine
     - the type to name
   * - `partcad-sim-mujoco <https://github.com/partcad/partcad-sim-mujoco>`_
     - `MuJoCo <https://mujoco.org/>`_
     - ``sim-mujoco:mujoco``
   * - `partcad-sim-gazebo <https://github.com/partcad/partcad-sim-gazebo>`_
     - `Gazebo <https://gazebosim.org/>`_
     - ``sim-gazebo:gazebo``

``examples/feature_simulate`` is the worked example. Its scenes are arrangements
of blocks that each declare a ``qual: sim:`` entry with a ``validation:`` over how
far anything moved: ``stable`` is supposed to stand, ``unstable``, ``slippery``
and ``tilted`` are supposed not to, and ``tank`` is filled with water so that
buoyancy and drag are exercised too.

.. code-block:: shell

  cd examples/feature_simulate
  pc qual test --simulation :stable                 # the stack that stands
  pc qual test --simulation --json :stable          # the body positions before and after
  pc qual test -f sim                 # all of them, as checks

:ref:`sim-engines` says what each engine models and what it does not, and
:ref:`sim-validation` the vocabulary the two PartCAD maintains report in -- a
plugin that reports the same is one whose validations read the same.

See :doc:`/digital_thread/lifecycle/simulation` for the whole chapter on
simulating, and :ref:`sim-declaring` for every key of the declaration.
