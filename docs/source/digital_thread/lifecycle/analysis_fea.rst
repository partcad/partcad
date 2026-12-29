.. _dt-analysis-fea:

###
FEA
###

**FEA** is the question whether a part holds up under what it carries: a finite
element analysis of the solid, held where it is held and pulled on where it is
loaded, reporting the stress in it and how far it moves.

The question is asked by an ``fea:`` section on the part -- a map of named
**scenarios**, one per load case the part is asked about -- and answered by a
solver a package supplies. :doc:`/digital_thread/lifecycle/analysis` explains
what every analysis has in common; this page is what is particular to this one.

What the scenario says
======================

Two conditions, each naming :ref:`interfaces <interfaces>` the part implements,
so the declaration that says where the part connects is the one that says where
it is held and loaded:

``fix:``
  a list of interface types held still, or a map from a type to the instances
  of it meant.

``load:``
  a force per interface type, or per named instance. A number with a unit
  (``100 N``, ``5 kg``) or a bare number, which is a mass in kilograms weighed
  at 9.8 N/kg; or three of them, ``[x, y, z]`` in the part's own frame, which is
  a force *with a direction* -- what a simulation measures acting on a part.

An ``fea:`` scenario also takes ``gravity:``, the acceleration of free fall it
is analysed in, in m/s² and the part's own frame. That is for a part a
simulation found upside down or accelerating, whose weight is its mass times
``g - a``; without it the implementation weighs the part under its own gravity.

.. code-block:: yaml

  parts:
    bracket:
      type: build123d
      path: bracket.py
      fea:
        loaded:
          desc: A full shelf on it
          feature: carries-a-shelf   # the requirement it demonstrates
          fix:
            - m3-screw
          load:
            hook: 5 kg
        knocked:
          fix:
            - m3-screw
          load:
            hook: [0 N, 50 N, 0 N]

.. _cae-from:

Conditions another scenario works out
=====================================

A load is often somebody else's answer: what a storm pulls on a post with, what a
mechanism passes to a bracket. Instead of being copied into the scenario, it may be
read there, each time it is asked:

.. code-block:: yaml

  parts:
    post:
      fea:
        in-the-storm:
          desc: Bolted down, and holding its quarter of what the storm does to the roof
          fix: [post-foot]
          load:
            post-head:
              from: cfd/storm                                # <analysis>/<scenario>
              of: ":carport"
              at: yaw=45
              take: '[f / 4 for f in bodies["roof"]["force"]]'
              in: post-high-left

``from:``
  the scenario, by its analysis and its name: ``cfd/storm``, ``thermal/hot``,
  ``multibody/dropped``.

``of:``
  the object it is a scenario of: a part, an assembly or a scene. This one, if it is
  left out.

``at:``
  which point of a sweep, by the name the point has in the results. A sweep has an
  answer at each of its points, so one that is not told which is refused.

``take:``
  what of the answer is wanted: an expression over the same names a ``validation:`` of
  that scenario reads - what was measured, and the object's ``mass`` and the like - with no
  parameters (``%...%``) in it. Quote it where it begins with a ``[``, which YAML would read as a
  list of its own. What it comes to is in the
  condition's own unit - newtons for a ``load:``, degrees Celsius, watts - and for a
  ``load:`` it may be three of them, a force with a direction.

``in:``
  for a force with a direction, the member of ``of:`` whose own frame it is wanted in. It is
  needed where ``of:`` is an assembly, and is one of what that is put together of: a member of a
  member is not looked for.

A flow answers in the frame of its scene and a part is analysed in its own, so a force with a
direction is turned into the part's: by how the scene has placed the part, or the assembly
and the member in that. One component of it, as in ``take: force[0]``, is a number and is not turned.
A ``multibody:`` run moves its bodies, so a force it reports has no one frame: only numbers are
taken of one, and a load with a direction is worked out at an instant of it (see
:ref:`sim-loads`).

Any amount of any condition may be one of these: a ``load:``, a ``temperature:``, a
``heat:``. What can be refused is refused first; then the other scenario is asked and answers
from the cache where it can, and
what is solved here turns on the numbers it gave: when they change, this is solved again.
A scenario that would be made of its own answer, by however many others, is refused. The answer lists
what it was made of, under ``made_of`` and among its notes: which scenario of which object, who solved it,
and what the number came to.

A solver may leave what one member bears still moving, and only warn of it: what is asked of a flow is the whole object's.
A load that was read from such a member fails *this* scenario, whatever its own ``validation:`` says, since it was
solved with that very number. The finding names the member and how far off it still was (see ``bodies`` in :ref:`cfd-around`).

The other one is always asked as it is declared, by the implementation it names or your
configuration does. An ``-i`` or an ``-I`` of this run is this one's alone, and a run of the other with one
of its own is another answer, which is not used here. One that does not run fails this one, and in the
name of its own implementation: where that is excused for want of a container, this is too.

An interface's instance may itself be called ``from``: what tells the two apart is that a scenario
is a name and an amount begins with a digit.

It carries a number and nothing of what the number is worth. A flow that says it is not to
be trusted says so in a warning when it is asked from here, and is used all the same; and
how a roof's load is shared between four posts is arithmetic of yours, which ``take:``
states and nothing checks.

In the UI
=========

The scenarios are listed on **FEA** > **Static**, in the order they
are declared, with the first selected and a mark before each name saying how its
last run went: a green tick found nothing, a red cross found something, a red
exclamation could not run. A part with ``dynamic:`` or ``thermal:`` scenarios
too has them beside it, on **Dynamic** and **Thermal**. Selecting one **runs** it -- this is the exception to "every other tab
is a question" -- and shows the stress field over the model it produced, to
turn and zoom like any other geometry, with what the analysis found listed
under it.

Over the model, **Analysed by** names the solver: filled in with the
scenario's own ``implementation:`` or the configured default, offering the
others ``//pub/feature/cae`` registers for this analysis, and taking any other
name typed into it -- so a machine whose solver is elsewhere is one choice away
from an answer rather than stuck on an error. **Analyse** runs it again.

**Save**, after it, opens **Save to ...** (see :ref:`partcad-save-to`) for the
scenario on screen: what its run kept, by the types ``pc cae export`` writes
(``vtu`` of the result's fields, the solver's own files its implementation
keeps), and pictures of the result, by those ``pc cae render`` draws (PNG, JPEG,
the binary glTF of the coloured model, and the videos for a result of values) --
each as ``<nickname> (<package>)``, the package being whoever writes it. A picture
is drawn as the tab shows it: from its viewpoint, cut where its section cuts.
A video is the type's own file -- its own size, rate and codec, what ``pc cae
render -t <type>`` writes -- of what the tab shows (the field, step, range,
deformation and section), drawn once under a notification that says so many of
so many frames drawn, and kept. Before the scenario has run there is nothing to save, and the dialog says so.

Beside it, **Remeshed with** says whether the part is remade by a remesh plugin
before it is meshed (see `Remeshing it first`_), and with which: ticked, with
the scenario's own ``remesh:`` selected, for a scenario that has one, and
otherwise unticked, with ``//pub/feature/remesh/quadwild-bimdf:quadmesh``
waiting in the field. The field is enabled only while the box is ticked, offers
the plugins ``//pub/feature/remesh`` registers, and takes any other name typed
into it, parameters and all. Ticking it, unticking it or choosing another runs
the scenario that way, the way another solver does.

.. image:: /images/dt-analysis.png
  :width: 100%
  :align: center
  :alt: The Analysis group's FEA tab: the scenario list, the stress field, and "Analysed by"

A solver that hands its result over as values -- PartCAD colours it -- offers
beside the legend what else it can be drawn as: **Field**, **Step**, **Range**,
**Deformation** and **Play**, each asking ``pc cae render`` for the run drawn
that way and none of them solving again (see :doc:`/tools_vscode`). The
view panel beside it, brought out, holds the viewpoint and the **section** the
result is cut to, which a choice is drawn cut to as well:

.. figure:: /images/dt-analysis-controls.png
  :width: 100%
  :align: center
  :alt: The FEA tab of a result handed over as values: Field, Range, Deformation and Play beside the legend, and the view panel out

  Solved by a CalculiX that hands its result over as values, which the public index does not pin yet: the
  picture is taken from a copy of the examples naming it as a local package, ``//calculix_local:fea``, which
  is the name **Analysed by** shows. From ``examples/`` the tab names the index's CalculiX, which colours its
  model itself and offers none of these.

The tab is enabled for a part that declares ``fea:``, ``dynamic:`` or
``thermal:`` and disabled for everything else, which it says when the mouse is
over it.

On the command line
===================

.. code-block:: shell

  pc cae fea :bracket                                   # every scenario
  pc cae fea -f loaded :bracket                         # one of them
  pc cae fea -i //pub/feature/cae/elmer:fea :bracket    # with another solver
  pc ide view --analysis-fea --scenario loaded :bracket # the same, shown in the panel
  pc qual test -f fea :bracket                               # as the check pc qual test runs
  pc cae info fea :bracket                              # who analyses it, with what, and its scenarios
  pc cae params fea                                     # what the solver can be tuned with
  pc cae fea -I mesh_size=0.02 :bracket                 # a finer mesh, for this run only

What comes back is the model -- ``bracket.fea.loaded.glb``, in whichever format
the implementation chose -- and the **findings**, which ``pc qual test`` reports as
its ``fea`` check: a part any of whose scenarios found something fails. A run
that found nothing still says what it measured -- CalculiX logs the peak stress
as a share of the allowable, the peak displacement and the element count -- as
an ``INFO`` line, since a pass asks nothing of the reader. The numbers
themselves come back as data, ``measurements`` (and ``results``, the rows they
are shown in), and the editor's Analysis tab shows them above the model for as
long as it is on screen: *Peak von Mises stress: 58.28 MPa*, *Peak
displacement: 0.1655 mm*, *Reaction force: 49 N*.

Tuning the solver
=================

The solver's own settings -- ``mesh_size``, ``safety_factor``,
``max_displacement`` and the rest -- are parameters its package declares.
``pc cae params fea`` lists them, with each one's type, default, and bounds,
allowed values and description where the package gives them; ``pc info -P
//pub/feature/cae/calculix`` does too, and ``pc cae info fea :bracket``
describes the solver whole, with the value each parameter ends up with for the
bracket.

Each is set in three places, each over the one before: an ``analysis: fea:`` section
of the package (for every part of it), a scenario's ``params:`` (for that
question), and ``-I``/``--impl-param <name>=<value>`` on ``pc cae fea`` or
``pc qual test`` (for one run). ``-p`` sets the *part's* parameters instead. A
name the solver does not declare is an error, and a value is checked against
its type and bounds before anything runs::

  pc cae fea -I mesh_size=0.02 :bracket          # is the answer the same on a finer mesh?
  pc qual test -f fea -I fea.mesh_size=0.02 :bracket

See :ref:`pc cae <cae-params>` for the details.

Remeshing it first
==================

A scenario may ask for the part to be remade by a **remesh plugin** before it
is meshed, and analysed as that: a quad remesh whose faces follow the part's
feature lines, say, rather than whatever faces its CAD kernel made. A remesh
plugin is a part type that reads a file, named in full, as
``<package>:<part type>``, with its parameters after it the way an object's
name carries its own:

.. code-block:: yaml

  fea:
    loaded:
      fix: [m3-screw]
      load: {hook: 30 N}
      remesh: //pub/feature/remesh/quadwild-bimdf:quadmesh;quadSize=2

or, the same thing, the plugin under ``plugin:`` and its parameters under
``with:`` -- a map, or a list of one-entry maps and ``<param>=<value>``
strings:

.. code-block:: yaml

      remesh:
        plugin: //pub/feature/remesh/quadwild-bimdf:quadmesh
        with:
          quadSize: 2
          remeshEdgeLength: 2

PartCAD writes the part out in the format the part type reads (STEP, for
QuadWild with Bi-MDF), makes a part of the plugin's type of that file, and
meshes that. The boundary conditions still land on the part's own ports, in its
own frame, and its material is still its own. ``dynamic:``, ``thermal:`` and
``cfd:`` scenarios take ``remesh:`` too.

For one run, ``--remesh`` names another remesh and ``--no-remesh`` meshes the
part as it is, over what the scenario says::

  pc cae fea --remesh "//pub/feature/remesh/quadwild-bimdf:quadmesh;quadSize=1" :bracket
  pc cae fea --no-remesh :bracket

Who runs it
===========

The default is `partcad-cae-calculix
<https://github.com/partcad/partcad-cae-calculix>`_, which runs
`CalculiX <https://www.calculix.de/>`_; ``caeFeaImplementation`` names another.
`Elmer <https://www.elmerfem.org/>`_, `Code_Aster
<https://www.code-aster.org/>`_ and `MOOSE <https://mooseframework.inl.gov/>`_
do this analysis too -- see the table in
:doc:`/digital_thread/lifecycle/analysis`.

An example
==========

`examples/feature_cae <https://github.com/partcad/partcad/tree/main/examples/feature_cae>`_
declares ``cantilever``: a 100 × 10 × 10 mm steel bar, clamped at one end and
pulled down by 100 N at the other, in a scenario named ``tip-load``. Its tip
deflection and its peak bending stress are both closed forms, and that
package's ``README.md`` prints what each solver measured beside the textbook
answer -- which is how an implementation is checked rather than believed.

Agent skills
============

``/pc:cae-fea-from-sim``
  Writes an ``fea:`` scenario from what a simulation of the assembly measured:
  it reads the forces and moments acting on the body the part is welded into,
  works out which of them load the part and where, and adds a scenario named
  after the simulation and the reading they came from. It is the one skill that
  produces a load case, and it produces it from a measurement rather than from a
  description.

``/pc:qual-test``
  Runs every scenario as part of giving each requirement a verdict, and reports
  one that names a ``feature:`` as evidence for that feature.

``/pc:cae-add``
  Writes an ``fea:`` scenario from the conditions you state, and asks for each
  one you do not: how a part is really held and loaded is an engineering
  judgement, and a plausible-looking guess at it produces a plausible-looking
  number that is wrong. It never invents a support or a load from a description
  of what the part is for.
