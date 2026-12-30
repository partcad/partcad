.. _engineering-analysis:

Analysis
########

.. toctree::
   :maxdepth: 2
   :hidden:

   analysis_fea.rst
   analysis_dynamic.rst
   analysis_thermal.rst
   analysis_cfd.rst
   simulation.rst
   analysis_warpage.rst


Analysis is what engineering says about a design before anything is made: what
it weighs and where its centre of mass is, how it carries a load, how a fluid
flows around it, how it behaves once gravity and contact are switched on. Each
answer is worked out from the design as it is now, so it is never an answer
about last week's version.

What PartCAD captures
=====================

Physical properties
-------------------

What an object weighs, its centre of mass, its inertia, its friction: stated in
a ``physics:`` section, lent by its :ref:`material <materials>` (a density, a
friction coefficient), or worked out from the solid -- and, for an assembly,
combined from its parts. ``pc info`` reports each value with where it came from,
and a requirement on one is checked against the same value (see
:doc:`/digital_thread/lifecycle/requirements`).

Engineering analyses
--------------------

A part says what holds it, what it carries and how it is heated and cooled, in a
section named after the analysis -- ``fea:`` for a finite element analysis,
``dynamic:`` for the frequencies it rings at, ``thermal:`` for heat transfer,
``cfd:`` for computational fluid dynamics -- because the conditions are a
property of the part rather than of the solver asked about it. Each section is a
map of named scenarios, one per question of that kind the part is asked. Each condition names an interface the
part implements, so it lands where the part connects. ``pc cae fea``, ``pc cae
dynamic``, ``pc cae thermal`` and ``pc cae cfd`` run the scenarios through the
implementation configured -- all of them, or one with ``-f`` -- and report what
each finds. A scenario may name the feature of the requirements it demonstrates
(``feature:``), which makes it evidence for that feature, as a simulation's is.
See :ref:`engineering-analysis` and :ref:`cae`.

A part printed on a filament printer has one more, ``pc cae warpage``: how far the
print comes out from its design. It declares no conditions, because how the part
is made already says them. See :doc:`/digital_thread/lifecycle/analysis_warpage`.

Multibody
---------

A part, an assembly or a scene says what it is supposed to *do* in a
``multibody:`` section, a map of scenarios like the others: the scene it is placed in, the engine that runs
it, and a ``validation:`` condition over what happened that holds when it went as
it should -- "after ten seconds on a 10° slope it is still upright". ``pc cae multibody``
runs them. (``dynamic:`` is the frequencies a part rings at, and another question.) A scenario may name the feature of the requirements it demonstrates
(``feature:``), which makes it evidence for that feature. See
:doc:`/digital_thread/lifecycle/simulation` and :ref:`simulate`.

Analysis and validation
=======================

An analysis answers a question; validation asks whether the answer is the one
that was needed. The same runs serve both: ``pc qual test`` runs every scenario of
every ``fea:``, ``dynamic:``, ``thermal:``, ``cfd:`` and ``multibody:``, as its
checks of the same names, and
fails an object any of whose scenarios finds a problem or does
not behave as it says (see :doc:`/digital_thread/lifecycle/qualification`).

.. _criteria:

Criteria
========

What the answer has to be is stated on the scenario, as its ``validation:``: one
or more **criteria**, each a Python expression that is true when the object is
what it has to be. It is written the same way for an analysis and for a
simulation, in any of three forms:

.. code-block:: yaml

  validation: peak_von_mises <= 120 and peak_displacement <= %thickness / 10%

  validation:                       # a list
    - peak_von_mises <= 120
    - peak_displacement <= %thickness / 10%

  validation:                       # each with a name
    strong-enough: peak_von_mises <= 120
    stiff-enough: peak_displacement <= %thickness / 10%
    load-landed: reaction >= 0.99 * weight

The scenario holds when every criterion does, and the report says of each
whether it holds. One expression that is an ``and`` is judged conjunct by
conjunct, so the first form says as much as the second. A criterion with no name
is called by its number.

**What it reads.** For an analysis, what the implementation measured
(:ref:`the names <cae-validation>`); for a simulation, ``before``, ``after`` and
``result`` (:ref:`what the plugins report <sim-validation>`). Beside those, what
PartCAD knows of the object itself -- the numbers ``pc info`` reports, in full:

.. list-table::
   :header-rows: 1
   :widths: 22 14 64

   * - Name
     - Unit
     - What it is
   * - ``mass``
     - kg
     - What the object weighs, stated or worked out from its material.
   * - ``weight``
     - N
     - The same under the gravity the scenario is run in: the scene's, a ``fea:``
       scenario's ``gravity:``, or 9.8 m/s² where neither states one -- which is what a
       ``load:`` written as a mass is weighed at.
   * - ``center_of_mass``
     - mm
     - ``[x, y, z]`` in the frame the scenario is run in: the object's own for an
       analysis, the world's, where the scene puts the object, for a simulation.
   * - ``inertia``
     - kg·m²
     - ``ixx``, ``iyy``, ``izz``, ``ixy``, ``ixz``, ``iyz`` about the centre of mass, in
       the object's own frame.
   * - ``volume``
     - mm³
     - How much of it there is.
   * - ``bounds``
     - mm
     - ``[x_min, y_min, z_min, x_max, y_max, z_max]``, in the object's own frame.

A number an implementation measures under one of these names is the
implementation's. One PartCAD cannot find out -- a mass with no density -- is
not known, and a criterion that reads it does not hold and says so.

**A limit that follows the design.** ``%...%`` in a criterion is worked out
first, over the object's parameters as it is being judged, and its value put in
its place: ``%thickness / 10%`` is 0.3 for a 3 mm beam, and 0.5 once ``-p
thickness=5`` asks about a thicker one. It is the expression syntax of the rest
of ``partcad.yaml``, and ``pc lint`` reports one that names a parameter the object does
not have, where it is written. So a single ``%`` is not Python's remainder here:
write ``%%``, as in ``after["count"] %% 2 == 0``, on either side of a ``%...%``
or inside one, or ``divmod(a, b)[1]``. In a text of the expression, ``'50%%'``,
the two are two characters.

**A condition that follows the design.** What a scenario is asked under may be said the same way, where it is a
quantity: a load, a gravity, a temperature, a stream, a rotor's thrust, how much is let in, where the object stands.

.. code-block:: yaml

  parameters:
    thrust: 2.53
  cfd:
    hover:
      stream: {speed: 0}
      disk: {rotor: "%thrust% N"}
      validation: 4 * %thrust% >= weight

It is worked out before anything else reads it: a sweep is of what its points come to, a requirement's conditions are
held to it, and the answer is remembered by the number and not by the text. A name is no quantity -- what is held
(``fix:``), a scene, a material -- and neither is what is read ``from:`` another scenario, whose ``take:`` is an
expression already. An expression that cannot be worked out fails its own scenario, and ``pc lint`` says so where it is written.

**What a criterion decided by.** With ``--json``, each criterion of a verdict
says what it read (``reads``): ``after.bodies.block.pos[2]``, or
``peak_von_mises``. A list or a mapping that an expression walks, measures or
hands whole to a function is read whole, so ``all(... for b in after["bodies"])``
read every body. A criterion for the one body that matters is how a package says
which.

In the UI
=========

**Analysis** holds a tab for each discipline: **FEA**, finite element analysis of the
part's solid; **CFD**, of a fluid; **Multibody**, what becomes of the object once it is
placed in a world; and **Warpage**, how its print comes out. The first two hold a strip
of studies of their own, and each study lists the scenarios of one analysis:

.. list-table::
  :header-rows: 1
  :widths: 14 14 38 34

  * - Tab
    - Study
    - Scenarios
    - Asked of
  * - FEA
    - Static
    - ``fea:`` (``pc cae fea``)
    - a part
  * - FEA
    - Dynamic
    - ``dynamic:`` (``pc cae dynamic``)
    - a part
  * - FEA
    - Thermal
    - ``thermal:`` (``pc cae thermal``)
    - a part
  * - CFD
    - Internal
    - ``cfd:``, ``domain: self`` or ``inside`` (``pc cae cfd``)
    - a part or an assembly
  * - CFD
    - External
    - ``cfd:``, ``domain: around`` (``pc cae cfd``)
    - a part or an assembly
  * - Multibody
    -
    - ``multibody:`` (``pc cae multibody``)
    - a part, an assembly or a scene
  * - Warpage
    -
    - ``warpage:`` (``pc cae warpage``)
    - a part

A tab is enabled while the object declares scenarios it lists -- Warpage, for a part printed
on a filament printer, which declares nothing more for it -- and is disabled otherwise, with
the reason on hover; one that holds studies is enabled while any of them is, and opens on the
first that is, or on the one you last opened for that kind of object. Each
lists the scenarios down the left, runs the one selected with the solver chosen over it,
and shows what it produced and what it found. Each analysis has a chapter of its own:

:doc:`FEA </digital_thread/lifecycle/analysis_fea>`
  Does the part hold up under what it carries: the stress in it, and how far it
  moves. Read from ``fea:``, and listed on **FEA** > **Static**.

:doc:`Dynamic FEA </digital_thread/lifecycle/analysis_dynamic>`
  At which frequencies does it ring, held as it is held, and in what shape.
  Read from ``dynamic:``, and listed on **FEA** > **Dynamic**.

:doc:`Heat Transfer </digital_thread/lifecycle/analysis_thermal>`
  How hot does it get, heated and cooled as it is. Read from ``thermal:``, and
  listed on **FEA** > **Thermal**.

:doc:`CFD </digital_thread/lifecycle/analysis_cfd>`
  How does a fluid flow through it -- where the part *is* the fluid volume, or
  encloses it -- listed on **CFD** > **Internal**, and what does one push it with as
  it flows around it, on **CFD** > **External**. Read from ``cfd:``.

:ref:`Multibody <sim-in-the-ui>`
  Does it stand, fall, float or reach, once it is put down in a world and the world
  is switched on. Read from ``multibody:``, and played back.

:doc:`Warpage </digital_thread/lifecycle/analysis_warpage>`
  How far does a print come out from its design, as it cools and once it is off
  the bed. Read from ``manufacturing: fff:``, and held to the design's tolerance.

.. image:: /images/dt-analysis.png
  :width: 100%
  :align: center
  :alt: The Analysis group: its tabs, the scenario list, and the result of the one selected

These tabs are the exception to "every tab is a question": looking at one
**runs** the analysis (but for Warpage, which waits to be told: it can take
hours). That is why each is a chapter rather than a line -- what
it costs, what it needs installed and what its failure means are particular to
the analysis.

Multibody is on two tabs. Here a run is played, and nothing judged; whether the
object did what it says it does is a question of qualification, and
:ref:`Qualification → Multibody <sim-tab-qualification>` holds the same runs to their
criteria.

Where a scenario states a ``validation:``, a row of what the analysis measured is
green when every criterion that read it holds, and red when one that does not hold
read it, so a passing verdict says which numbers it passed on. How far the result can
be trusted, where the implementation says so (``quality``), is a quieter row under
them.


On the command line
===================

.. code-block:: shell

  pc info :bracket                     # the physical properties, and where each came from
  pc cae fea :bracket                  # every scenario of one analysis
  pc cae fea -f loaded :bracket        # one of them, by name
  pc cae thermal :heatsink             # another analysis
  pc cae warpage :bracket-printed      # how far a print comes out from its design
  pc cae multibody -a gearbox           # what it does once a world is switched on around it
  pc qual test -f fea :bracket         # an analysis as the check pc qual test makes of it

Each analysis has a chapter of its own above, with the keys its section takes
and the packages that implement it. What follows here is what they have in
common.

Running an analysis
===================


A part can say what holds it, what it carries, how it is heated and where a
fluid goes through it, and PartCAD can put that question to a solver. There are
four such questions, each its own command: ``pc cae fea`` for a finite element
analysis, ``pc cae dynamic`` for its natural frequencies, ``pc cae thermal`` for
heat transfer, and ``pc cae cfd`` for computational fluid dynamics. (Two more
work differently and have a chapter each: ``pc cae warpage`` is asked of a print,
:doc:`/digital_thread/lifecycle/analysis_warpage`, and ``pc cae multibody`` of an
object in a world, :doc:`/digital_thread/lifecycle/simulation`.) The
conditions live on the part, in a section named after the analysis, because they
are a property of the part rather than of whoever analyses it -- a bracket is
bolted down at the same holes whichever solver is asked about it. A part is
asked more than one question of each kind -- a shelf bracket loaded, and the
same bracket knocked sideways -- so the section is a map of named
**scenarios**:

.. code-block:: yaml

  # partcad.yaml

  parts:
    bracket:
      type: build123d
      path: bracket.py
      fea:
        loaded:
          desc: A full shelf on it
          feature: carries-a-shelf   # the requirement it demonstrates
          fix:
            - m3-screw        # every instance of this interface is held still
          load:
            hook: 5 kg        # every instance of this one carries this
            rail:
              left: 30 N      # or one named instance at a time
              right: 30 N
        knocked:
          fix:
            - m3-screw
          load:
            hook: [0 N, 50 N, 0 N]   # a force with a direction
      dynamic:
        bolted-down:
          fix:
            - m3-screw        # held there, and left to ring
      thermal:
        in-use:
          temperature:
            m3-screw: 40 C    # held at a temperature
          heat:
            hook: 2 W         # heat put in through the port's surface

``pc cae fea :bracket`` runs every scenario of the analysis and ``-f`` runs one
(``pc cae fea -f loaded :bracket``); ``pc qual test`` holds the part to all of them.
Beside its conditions a scenario may say what it is (``desc:``), which feature
of the part's :ref:`requirements <requirements>` it demonstrates
(``feature:``, a name or a list -- the IDE's Requirements tab lists it there, as
it lists a simulation), who runs it (``implementation:``, below) and the
implementation's parameters for that scenario alone (``params:``, a finer
``mesh_size`` say). ``pc cae info fea`` says everything about the implementation
that runs an analysis, ``pc cae params fea`` lists the parameters it
declares, and ``-I``/``--impl-param <name>=<value>`` sets one for a single run of
``pc cae`` or ``pc qual test``, over ``params:`` (see :ref:`pc cae <cae-params>`). One that takes
longer than anybody waits by default says so with ``timeout:``, in seconds: PartCAD waits that long, and
``pc qual test --fast-only`` :ref:`passes it over <fast-only>`, and not the rest of what the object declares. Be generous with it: a
solve that takes longer than its ``timeout:`` is stopped when ``pc`` gives up on it, and :ref:`nothing of it is kept <timeout-lost>`.
A scenario cannot be named after any of those keys or after a
condition. A section written the way it was before scenarios -- ``fea:`` holding
``fix:`` and ``load:`` itself -- is still read, as one scenario named
``default``, and PartCAD says once that it is deprecated: move its conditions
under a name.

Every key names :ref:`interfaces <interfaces>` the part implements, so the same
declaration that says where a part connects also says where it is held, pulled,
heated and cooled. A ``load`` is a force: write a number and a unit, or a bare
number for a mass in kilograms, which PartCAD weighs into newtons at 9.8 N/kg. A
``temperature`` is in Celsius, a ``heat`` a power in watts, a ``convection`` a
film coefficient in W/(m²·K). ``cfd:`` reads ``load:`` as where the flow is
driven in and ``outlet:`` as where it leaves; every other surface of the fluid
volume is a wall. :ref:`pc cae <cae>` lists every key each analysis takes.

A condition lands on the **surface its port stands for**. A port is a coordinate
frame, and a frame cannot say how wide an inlet is; a sketch can. An interface
that draws a port with a sketch -- a ``basic`` ``circle:`` for the end of a bore
-- has that sketch placed by the port's frame, Z out of the surface, and PartCAD
imprints it on the part before the solver runs: the implementation is handed the
faces each port covers, and a force or a power is spread over exactly their area.
A port with no sketch covers the face it lies on.

PartCAD ships no solver. The analysis is run by an implementation package,
declared in an ``analysis:`` section exactly as an export or a render implementation is
declared in its own (see :ref:`cae-section`), and named by the user
configuration option named after the analysis: ``caeFeaImplementation``,
``caeDynamicImplementation``, ``caeThermalImplementation`` and
``caeCfdImplementation``. The defaults, and the other implementations there are:

.. list-table::
   :header-rows: 1

   * - package
     - solver
     - analyses
   * - `partcad-cae-calculix <https://github.com/partcad/partcad-cae-calculix>`_
     - `CalculiX <https://www.calculix.de/>`_
     - ``fea`` (the default)
   * - `partcad-cae-elmer <https://github.com/partcad/partcad-cae-elmer>`_
     - `Elmer <https://www.elmerfem.org/>`_
     - ``fea``, ``dynamic`` (the default), ``thermal`` (the default), ``cfd``
   * - `partcad-cae-openfoam <https://github.com/partcad/partcad-cae-openfoam>`_
     - `OpenFOAM <https://www.openfoam.com/>`_
     - ``cfd`` (the default)
   * - `partcad-cae-code-aster <https://github.com/partcad/partcad-cae-code-aster>`_
     - `Code_Aster <https://www.code-aster.org/>`_
     - ``fea``, ``dynamic``, ``thermal``
   * - `partcad-cae-moose <https://github.com/partcad/partcad-cae-moose>`_
     - `MOOSE <https://mooseframework.inl.gov/>`_
     - ``fea``, ``dynamic``, ``thermal``, ``cfd``
   * - `partcad-cae-code-saturne <https://github.com/partcad/partcad-cae-code-saturne>`_
     - `code_saturne <https://www.code-saturne.org/>`_
     - ``cfd``
   * - `partcad-cae-fieldcraft <https://github.com/partcad/partcad-cae-fieldcraft>`_
     - `FieldCraft <https://github.com/tangency-labs/fieldcraft>`_
     - ``fea`` (and linear buckling), ``dynamic``, ``thermal``, ``cfd``

``caeWarpageImplementation`` is ``//pub/feature/cae/dawn:warpage``, which is not in
the index yet (see :doc:`/digital_thread/lifecycle/analysis_warpage`).
``caeMultibodyImplementation`` is ``//pub/feature/simulate/mujoco:mujoco``, one of
the :ref:`six engines <sim-engine-table>` there are.

Each package's README says what it needs and what every parameter means. Each
names a ``dockerImage`` carrying its solver and mesher, so a container runtime is
all it asks of a host that has neither installed -- and each also runs a solver
installed on the host, when there is no container runtime or it is turned off.
``partcad-cae-fieldcraft`` asks for neither: FieldCraft is one self-contained
executable per platform (Linux x86_64, macOS on Apple silicon, Windows x64), which
it fetches for the host it runs on and checks against the release's SHA-256. It
needs PartCAD 0.10.157 or later.
``pc cae fea --implementation`` overrides the choice for one run, and so does
choosing or typing another solver in "Analysed by" over the model in the IDE's
analysis tabs.

A scenario may also name its own, which is what it was written against:

.. code-block:: yaml

    fea:
      loaded:
        implementation: //pub/feature/cae/calculix:fea
        fix: [m3-screw]
        load: {hook: 5 kg}

That sits between the other two: ``-i`` on the command line wins, then the
scenario, then the user configuration. It is how a package ships an analysis that works
for whoever opens it, without every reader first pointing their own
configuration at the right place.

A **relative** package name here -- ``calculix:fea`` rather than
``//pub/feature/cae/calculix:fea`` -- means the package this one imported under
that name, and is resolved from the package the declaration is written in. That
is not where a name a *user* types is resolved from: ``pc cae fea -i
calculix:fea`` means the ``calculix`` beside the user, like every other name a
command line carries. The difference matters under ``pc qual test -P //...`` over a tree of
packages, which runs with the tree's root current while every part in it sits one
or more packages below.

What comes back from each scenario is two things: the model, written to
``<part>.<analysis>.<scenario>.<extension>`` in whichever format the
implementation chose (``bracket.fea.loaded.glb``), and the **findings** -- a
JSON array of what the analysis has to say about the part. ``pc qual test`` gains a
check per analysis -- ``fea``, ``dynamic``, ``thermal``, ``cfd`` -- that runs
every scenario of it and fails a part any of whose scenarios produced a finding,
naming the scenario; they apply only to a part that declares the matching
section, so a package of bolts pays nothing for them. There is one way to pass -- the
analysis ran and reported nothing -- and everything else **fails**: a malformed
section, a plugin that cannot be resolved (not a dependency, misspelt, declaring
no such file type), a plugin that resolves and cannot run (no mesher, no solver,
a sandbox that will not build, a crash), and an analysis that ran and found
something.

A run leaves more than its model: what the solver wrote in its own formats --
its deck, its results, a case directory -- that the implementation keeps, cached
with the run. ``pc cae export --fea -f loaded -t inp :bracket`` writes the deck
as the solver read it, byte for byte, for the next tool, and refuses a type the
implementation does not keep, naming the ones it does (see :ref:`pc cae export
<cae-export>`, and :ref:`what a run keeps <cae-keeps>` for how an implementation says what it
keeps). An export runs what is not cached and judges nothing.

The record also holds the **result** -- what the solver worked out, as values:
each field (von Mises stress, the displacement, the temperature, the velocity)
with its unit, at each step or mode, and the limits it was judged against with
the peak each reached (see :ref:`the result, as values <cae-result>`). PartCAD
colours it: the model the scenario hands back is the result's default field,
coloured by PartCAD, and ``pc cae render`` draws it from the same record:
``-t png`` (or ``jpeg``) is the coloured result with its legend -- what it is of,
whether the test failed, whether the material held or failed with the record's
own numbers (``Material held: steel - von Mises stress peaks at 120 MPa, under
its yield strength over a safety factor of 1.5 of 167 MPa (28% to spare)``), and
a colour bar with its numbers, its unit and the limit marked on it -- ``-t glb``
the coloured model itself, and a video a mode swinging, a transient's steps or
the part turning. ``--field``, ``--range auto|allowable|<low>:<high>``,
``--deformation`` and ``--step`` choose what is coloured. The colours are the
values', drawn unlit, so a pixel inside a face is the colour of the value there
whatever the viewpoint. Another viewpoint, size, section, field or range draws
again and solves nothing (see :ref:`pc cae render <cae-render>`), and ``pc cae
export -t vtu`` hands every field to ParaView::

  pc cae render --fea -f loaded -t png :bracket                 # bracket.fea.loaded.png
  pc cae render --fea -f loaded -t png --view front --no-legend :bracket
  pc cae render --fea -f loaded -t png --range allowable --deformation 50 :bracket
  pc cae render --dynamic -t webm --step 3 :bracket            # the third mode, swinging
  pc cae export --fea -f loaded -t vtu :bracket

The IDE's analysis tabs draw from the same record: the legend beside the model,
the conditions drawn where their ports land and the findings that say where they
are pinned there, and a field, a step or mode, a range and a deformation to
choose, each colouring the model again as ``pc cae render -t glb`` does, with
**Play** for the video -- none of them solving the scenario again.

Not running is deliberately not a skip. A skip says the question does not apply
here; a part that declares ``fea:`` has asked, and a plugin that was asked and
delivered nothing has failed. The consequence is the point: declaring ``fea:``
in a shared package makes ``pc qual test`` fail for everyone who has not installed
what that implementation needs. A package that does not want that should not
declare the section. What the failure carries is *why* -- the implementation's
own sentence, plus which implementation was asked and which machine it did not
work on, because "gmsh is not installed" is a puzzle and the same sentence under
``//pub/feature/cae/calculix:fea on Linux-aarch64`` is an answer.

There is **one** excuse, and it is the case where the implementation was never
given the environment it says it needs. An implementation naming a ``container:``
or a ``dockerImage`` is stating that a container is how what pip cannot install
arrives; on a machine with no container runtime that statement has nowhere to
land, nothing was ever asked, and the check skips with a ``WARNING`` carrying the
whole report rather than failing. It is narrow in both directions. An
implementation that names no image gets no excuse at all -- it said it runs in an
ordinary sandbox, and a machine with a working sandbox is a machine it was
supposed to work on. And a container runtime that *is* here removes the excuse
entirely: a registry that cannot be reached, an image that will not start, a
solver missing from the image are all things somebody can fix, and calling them
"unavailable" would hide exactly the failures a plugin's own CI exists to catch.

A Docker daemon running **Windows** containers does not count as a container
runtime for this, or for choosing a sandbox. Every image PartCAD builds, pulls or
documents is a Linux image, and such a daemon answers a ping and then fails every
pull with ``no matching manifest for windows/amd64``.

The same policy, from the same code, decides the ``multibody`` check: a simulator
that resolved and did not run is a failure, but for the one excuse, and a
simulation plugin that cannot be found is never excused. See "Running a
simulation" in :doc:`/digital_thread/lifecycle/simulation`.

``examples/feature_cae`` is the set of cases to check an implementation against
-- a cantilever analysed for stress, for its natural frequencies and for heat,
and a pipe for flow, one scenario each, each with a closed-form answer to compare
the solver with.
The pipe's inlet and outlet are drawn with the bore's circle, so the pressure
driving it is the inlet's force over exactly the bore's area. That example's
``README.md`` has what each implementation measured.

See :ref:`pc cae <cae>` for the command and the units it accepts.

Agent skills
============

``/pc:cae-fea-from-sim``
  Turns what a simulation measured into a stress analysis of one part. It runs
  the assembly's ``multibody:`` scenario, reads the forces and moments acting on the
  body the part is welded into at the end of the run, works out which of them
  load that part and where, and writes a new named scenario into the part's
  ``fea:`` section beside any already there. It is the bridge between the two
  halves of this phase: a simulation says what the world does to an assembly,
  and this turns that into the load case one part has to survive.

``/pc:qual-test``
  Runs every analysis scenario as part of giving each requirement a verdict, and
  reports a scenario that names a ``feature:`` as evidence for that feature.

``/pc:cae-add``
  Writes a scenario of ``fea:``, ``dynamic:``, ``thermal:`` or ``cfd:`` from the conditions *you* state
  -- where the part is held, what loads it and where, and the limits -- runs it,
  and reads the result against them. It never guesses a condition: how the part
  is really held and loaded is an engineering judgement, and a plausible-looking
  guess at it produces a plausible-looking number that is wrong. So it asks for
  each condition it is not given, and for loads that a simulation measured it
  hands over to ``/pc:cae-fea-from-sim``.
