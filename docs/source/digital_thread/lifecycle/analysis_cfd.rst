.. _dt-analysis-cfd:

###
CFD
###

**CFD** is the question how a fluid flows through an object, or around it: a
computational fluid dynamics analysis, reporting the flow and the pressure. It is
asked of a part or of an assembly, since a fluid meets either as one body.

Where the fluid is, a scenario says as its ``domain:``:

``self``
  the part itself. The solid handed to the solver is the volume the fluid
  occupies -- a bore, a duct, a plenum -- not the wall around it. It is what a
  part's scenario means that does not say, and what the rest of this page is
  about.

``inside``
  the cavity the solids enclose, closed at the ports the fluid passes: a manifold
  put together from a body and its fittings, where no single part is the fluid. It takes
  the same conditions as ``self``; see :ref:`cfd-inside`.

``around``
  the world around the object: the wind on a chair, the air under a car, the
  water a hull is in. Nothing flows through a port of it, so it takes none of the
  conditions below, and has :ref:`its own <cfd-around>`.

An assembly states ``inside`` or ``around``: no assembly is the fluid. A solver
answers a flow only where it says it reads its ``domain:``, and is refused by name
otherwise.

The question is asked by a ``cfd:`` section on the object, a map of named
scenarios, and answered by a solver a package supplies.
:doc:`/digital_thread/lifecycle/analysis` explains what every analysis has in
common.

What the scenario says
======================

``load:``
  where the flow is driven in, as a force on the inlet's surface -- so the
  pressure driving it is that force over exactly the port's area.

``flow:``
  or how much of it comes in there: ``1.5 L/min``, ``0.02 m³/s``, ``5 gpm`` (US) - m³/s
  if it does not say. The pressure that takes is then what is found, as ``pressure_drop``.

``speed:``
  or how fast it comes in, over the whole of the inlet: ``3 m/s``.

``outlet:``
  where it leaves, at the reference pressure.

``fix:``
  walls, where one has to be named.

An inlet is driven one way: what pushes the fluid in and how much of it comes in are
each other's answer. A solver takes ``flow:`` and ``speed:`` only where it says it reads
``flow``.

**Every surface that is neither an inlet nor an outlet is a wall**, held
no-slip, so a bore's lateral surface is a wall without being named -- and could
not be named by a sketch anyway, a sketch being flat where that surface is a
cylinder.

.. code-block:: yaml

  parts:
    duct:
      type: build123d
      path: duct.py          # the fluid volume, not the pipe around it
      cfd:
        through:
          desc: Driven in at the inlet, leaving at the outlet
          load:
            duct-inlet: 0.005 N
          outlet:
            - duct-outlet

A condition lands on the surface its port stands for, and for an inlet that
matters more than anywhere else: a port is a coordinate frame, and a frame
cannot say how wide an inlet is. An interface that draws its port with a sketch
-- a ``basic`` ``circle:`` for the end of a bore -- has that sketch imprinted on
the part before the solver runs, and the force is spread over exactly the area
it covers.

.. _cfd-inside:

A flow through an assembly
==========================

A manifold is a body, a valve and two fittings, and what flows is in none of them. With
``domain: inside`` the fluid is what they enclose:

.. code-block:: yaml

  assemblies:
    manifold:
      type: assy
      implements:
        hose-end:                       # drawn with a sketch, across the opening
          in: [[0, 0, 0], [0, 0, 1], 0]
          out: [[0, 0, 120], [0, 0, 1], 0]
      cfd:
        rated:
          domain: inside
          flow: {hose-end: {in: 12 L/min}}
          outlet: {hose-end: out}
          validation: pressure_drop <= 20000

PartCAD makes the solid of the cavity, exactly, out of the members' own faces, and the solver
is handed it as it is a part that is the fluid itself. What closes the cavity is what the
ports of the inlets and the outlets are **drawn with**, so each of their interfaces has to draw
a sketch across the whole of its opening: one as wide as the bore, or wider. What is wider
than the opening counts for nothing - an inlet's area is the opening's.

* **Members have to meet.** Two with a gap between them hold nothing, and the run says so rather
  than solving a leak. Model the seal, or bring them together.
* **What stands in the cavity** - a valve's ball, a filter's frame - is a wall in it.
* **A hollow that no port opens** is not in the flow.
* A part may be asked it as well: one that is the walls, and not the bore.

.. _cfd-around:

A flow around an object
=======================

With ``domain: around`` the object stands still in a stream, and the scenario says
what the stream is, what the object stands on, and what the answer is measured by:

.. code-block:: yaml

  assemblies:
    chair:
      type: assy
      cfd:
        gale:
          desc: A fresh gale, from five sides
          domain: around
          scene: //builtin/scene:ground-air    # the world: a medium, gravity, a floor
          stream:
            speed: 20 m/s
            yaw: [0, 45, 90, 135, 180]                 # degrees; a sweep
          ground: fixed
          reference: {area: frontal, length: 0.9 m}
          validation:
            - min(tipping_margin) >= 1.5
            - min(sliding_margin) >= 1.5

``scene:``, ``medium:``
  the world, as a :ref:`scene <scenes>` says it, and a medium of the scenario's own
  over the scene's. One of the two has to name a fluid. The scene places the object
  if it has a ``subject`` in it, as a simulation's does, and whatever else is in the
  scene stands in the stream beside it; only the object is measured.

``offset:``
  where the object is, as a simulation's ``offset:`` says it: a point, an axis and an
  angle. A scene that says so itself is not told twice.

``stream:``
  ``speed`` (m/s; ``km/h``, ``mph`` and ``kn`` are converted), and which way the fluid
  goes: ``direction``, in the scene's frame, ``[1, 0, 0]`` unless it says; turned by
  ``yaw`` degrees about the world's up; and tilted by ``pitch``, positive where the
  stream goes up as well. A vehicle at speed is the same flow. Left out, the stream is
  the medium's own ``velocity``. In a scene whose medium has a :ref:`profile
  <scene-wind-profile>` the speed is the one at the profile's ``height``, and it is less
  below: so is every speed that is worked out - ``tipping_speed`` and the rest - and what
  the coefficients are made with.

``ground:``
  ``none``; ``fixed``, a floor the fluid sticks to, as the ground does; or ``moving``, a
  floor that goes with the fluid, as a road under a car. The floor is the scene's: one
  that has a ``ground:`` has a ``fixed`` one until the scenario says otherwise.

``reference:``
  what the coefficients are made with: ``area``, ``frontal`` for the object's shadow
  along the stream, which PartCAD measures, or an area (m² unless it says); ``length``
  (mm unless it says), its own along the level stream if left out; and ``point``, what the
  moments are about -- a port's name, or a place on the object in mm, and its centre of
  mass if left out.

``disk:``
  ``{prop-mount: 6 N}``: the fluid is pushed along each such port's axis, over the
  circle its sketch draws, with that thrust. A rotor in the stream, without its blades.
  ``stream: {speed: 0}`` is then a hover: the fluid goes as fast as the rotors make it.
  The thrust itself is no part of the force on the object, which is what the fluid does
  to its surface.

**What floats**, and how it moves in waves, is asked with ``stream: {speed: 0}`` and no
``disk:``, in a scene with a ``surface:`` -- ``//builtin/scene:sea`` has one -- of an
implementation that answers for a fluid that stands still.

**A sweep.** ``speed``, ``yaw`` and ``pitch`` may each be a list, and the scenario is
asked at every combination of them, each of its **points** a run of its own: another
angle solves one more and no more. A scenario of more than 64 is refused. Everything
measured is then a list, in the order of the points, and a criterion reads it as one.

What it measures
----------------

A solver answers with a force and a moment, and with pressures where it has them.
PartCAD works out the rest, from those and from what it knows of the object -- its
mass, its centre of mass, what it is made of and what it stands on -- so that every
solver's answer comes to the same names:

.. list-table::
  :header-rows: 1
  :widths: 34 12 54

  * - Name
    - Unit
    - What it is
  * - ``drag``, ``lift``, ``side``
    - N
    - the force along the stream; across it, upright; and across it, level
  * - ``force``, ``moment``
    - N, N·m
    - as vectors in the scene's frame, the moment about ``reference: point:``
  * - ``cd``, ``cl``, ``cs``, ``cm``
    -
    - the first three over ``dynamic_pressure`` and the reference area; the pitching
      moment, more of it turning the nose up, over the reference length as well
  * - ``drag_area``, ``frontal_area``
    - m²
    - ``drag`` over ``dynamic_pressure``, which vehicles are compared by; and the
      object's shadow
  * - ``dynamic_pressure``, ``reynolds``
    - Pa,
    - what the coefficients were made with; these and ``frontal_area`` are not said of a fluid that stands still
  * - ``center_of_pressure``
    - mm
    - where the force acts
  * - ``peak_pressure``, ``min_pressure``, ``peak_speed``
    - Pa, m/s
    - of the field, where the solver has one
  * - ``bodies``
    -
    - what each member of an assembly bears: its ``force`` and its ``moment``. One that the
      solver left moving says so beside it, ``unsettled: {force: 0.14}``, and how far off it
      was. A criterion that reads that load reaches no verdict, and the others are no worse for it
  * - ``tipping_margin``, ``sliding_margin``, ``liftoff_margin``
    -
    - on a ground, what holds the object over what moves it: it stays while each is
      over 1
  * - ``overturning_moment``, ``restoring_moment``
    - N·m
    - the two the first of those is made of, about the edge it goes over first
  * - ``tipping_speed``, ``sliding_speed``, ``liftoff_speed``
    - m/s
    - the speed at which each margin comes to 1, the coefficients being the same at
      every speed
  * - ``neutral_point``, ``static_margin``
    - mm,
    - of a sweep of ``pitch``: where the lift's change acts, and how far ahead of that
      the centre of mass is, in reference lengths
  * - ``lift_slope``
    - 1/rad
    - of a sweep of ``pitch``: how much ``cl`` rises in a radian
  * - ``cl_max``
    -
    - the most ``cl`` comes to before the object stalls, where the implementation says
  * - ``induced_speed``, ``disk_loading``
    - m/s, N/m²
    - of the rotors a ``disk:`` states: how much faster than the stream the fluid goes
      through them, and their thrust over their area
  * - ``ideal_power``, ``rotor_power``
    - W
    - the least that thrust can be had for, and what they take by a stated figure of
      merit
  * - ``draught``, ``freeboard``, ``heel``, ``trim``
    - mm, mm, degrees, degrees
    - where it floats: how deep, how far its deck's edge is over the surface, and how
      far it leans from how it is drawn
  * - ``displacement``
    - kg
    - how much of the medium is in the object's place
  * - ``metacentric_height``, ``gz``, ``righting_range``
    - mm, mm, degrees
    - whether it comes back when it is pushed over: at first, its righting arm at each of
      ``heel_angles``, and how far over it still does
  * - ``downflooding_angle``, ``downflooding_trim``
    - degrees, degrees
    - of a boat that is open at the top: how far it can be heeled, and how far trimmed, before
      water comes in over its rim, where the two above end
  * - ``net_buoyancy``, ``trim_moment``
    - N, N·m
    - of what is wholly under: what lifts it, less its weight, and what turns it
  * - ``strouhal_frequency``
    - Hz
    - about how often a bluff body sheds vortices: 0.2 times the speed over its width, and
      the speed is the wind's in the middle of it where that depends on the height. A first
      look, by a factor of two either way -- flat plates have been measured at half
      of it

A margin of what nothing works against -- a stream that presses the object down does not
lift it off -- has no number. A criterion reads 1000 for it, and for its speed, so that
``min(liftoff_margin) >= 2`` means what it says; ``--json --whole`` has that number under
``measurements``. Wherever the results are shown it is said in words, "nothing lifts it".

``neutral_point`` and ``static_margin`` are a reading for small angles: the lift across the
stream as it is tilted, with an arm along the level one. Within 10° either way that is out by
1.5 % of the distance from the reference point, and by the drag over what the lift changes in
a radian, which is under 1 % for a wing and much more for a bluff body. A sweep past the
stall has no such point.

What cannot be worked out is not there, and why is said: a margin needs the object's mass,
and sliding a ``mu`` of both the material that stands on the ground and the ground's, of
which the lower is taken: how well one thing grips another is a number of the two of
them. A scene whose ``ground:`` names no material leaves it not known.

A solver says what it reads of this (``reads:``, see :ref:`cae-section`), and one that
does not is refused by name: a sweep, a moving ground, a disk, whatever else is in the
scene.

These answer it so far, and **none is in the public index yet**:

.. list-table::
  :header-rows: 1
  :widths: 20 60 20

  * - Implementation
    - What it is
    - Takes
  * - `bluff <https://github.com/partcad/partcad/tree/devel/incubator/partcad-cae-screening>`_
    - Arithmetic: each face the stream meets, pushed square to itself with a flat
      plate's coefficient, or the scenario's own over the object's shadow. No flow is solved,
      and there is no lift in it. Incubated in PartCAD's own repository.
    - seconds
  * - `openfoam <https://github.com/partcad/partcad-cae-openfoam>`_
    - The averaged equations of the flow, over a mesh of the world around the object: the
      force on it and on each member, and the pressure on its surface. In a branch of its
      repository.
    - minutes to hours
  * - `rotor <https://github.com/partcad/partcad/tree/devel/incubator/partcad-cae-screening>`_
    - What a ``disk:`` does to the fluid and what that takes, by its momentum. Nothing of the
      object, nor of one rotor in another's wake. In the same package as ``bluff``.
    - seconds
  * - `hydrostatics <https://github.com/partcad/partcad/tree/devel/incubator/partcad-cae-screening>`_
    - Where the object floats, or hangs, and whether it comes back when it is pushed over:
      its weight and what it displaces, with no flow. In the same package.
    - seconds
  * - `aerosandbox <https://github.com/partcad/partcad/tree/devel/incubator/partcad-cae-aerosandbox>`_
    - A vortex lattice over the wings it reads back out of the object's solids, and a model of
      their aerofoils: lift, its drag, the moment and the stall. No fuselage is in it.
      Incubated likewise.
    - seconds
  * - `capytaine <https://github.com/partcad/partcad/tree/devel/incubator/partcad-cae-capytaine>`_
    - How what floats moves in waves, and the periods it rolls, pitches and heaves at by
      itself, by boundary elements. The water has no viscosity in it. Incubated likewise.
    - minutes

Ask the first whether a question is worth an answer from the second. It is no safe side
to stand on: a corner holds the wind, as that between a chair's seat and its back does, and
an open frame that is one solid is pushed harder than a plate of its size. And do not ask it of
what lies along the wind, a roof or a panel: that is lifted, which it leaves out.

**The second's answer is as good as its mesh.** One too coarse gives a number like any
other. It says what it can of that as findings, which fail the scenario whatever its
``validation:`` says -- a thin member with too few cells across it, a force that still
swings -- and it solves the scenario on a mesh twice as coarse as well: how far the force
moved between the two is ``mesh_sensitivity`` in its ``quality``, and past 10 % of the force
is one of those findings. Refine the mesh (``-I mesh_size=0.0125``) until it stops. Its
stream is as smooth as a wind tunnel's: there are no gusts in it, and it is one speed at
every height unless the scene's medium has a :ref:`profile <scene-wind-profile>`.

In the UI
=========

The **CFD** tab holds two: **Internal**, for the scenarios whose fluid is the part or a
cavity of the object (``domain: self``, ``domain: inside``), and **External**, for those
whose fluid is around it (``domain: around``). On either,
the scenarios are listed down the left with the first selected, each marked
with how its last run went, and selecting one runs it. What is shown is the
flow field the implementation produced -- drawn as the format it chose, so a 3D
result is turned and zoomed and a 2D one is panned and zoomed as a picture --
with the findings under it. **Analysed by** chooses the solver, **Analyse** runs
it again, and **Save** saves what it kept or a picture of it (see the
:doc:`FEA tab </digital_thread/lifecycle/analysis_fea>`).

.. image:: /images/dt-analysis-cfd.png
  :width: 100%
  :align: center
  :alt: The Analysis group's CFD tab: the scenario list and the flow field

A sweep's points are listed under its scenario once it has answered, and what was
measured is a table with a row for each. Selecting one in either shows its model. The
verdict is the scenario's, over all of them.

Each of the two is enabled for a part or an assembly that declares a ``cfd:`` scenario of
its kind and disabled for everything else, with the reason on hover.

On the command line
===================

.. code-block:: shell

  pc cae cfd :duct                                              # every scenario
  pc cae cfd -f through :duct                                   # one of them
  pc cae cfd -i //pub/feature/cae/openfoam:cfd :duct            # with a named solver
  pc cae render --cfd -f gale -t png :chair                     # chair.cfd.gale.yaw_45.png, and one for each point
  pc cae render --cfd -f gale --point yaw=45 -t png :chair      # that one alone
  pc ide view --analysis-cfd :duct                              # shown in the panel
  pc qual test -f cfd :duct                                          # as the check pc qual test runs

Who runs it
===========

The default is `partcad-cae-openfoam
<https://github.com/partcad/partcad-cae-openfoam>`_, which runs
`OpenFOAM <https://www.openfoam.com/>`_; ``caeCfdImplementation`` names another.
`Elmer <https://www.elmerfem.org/>`_, `MOOSE <https://mooseframework.inl.gov/>`_
and `code_saturne <https://www.code-saturne.org/>`_ do this analysis too.

Examples
========

`examples/feature_cae_flow <https://github.com/partcad/partcad/tree/main/examples/feature_cae_flow>`_
holds a flow *around* an object to what was measured in a wind tunnel: a cube, a thin
plate and the Ahmed body, with what each implementation answered beside it.

`examples/feature_cae <https://github.com/partcad/partcad/tree/main/examples/feature_cae>`_
declares ``pipe``: the bore of a 10 × 100 mm pipe, driven by 5 mN at the inlet
and leaving at the outlet, every other surface a no-slip wall. Fully developed
laminar flow has a closed form -- Hagen-Poiseuille -- and the package's
``README.md`` prints the flow rate each solver measured beside it. Both of its
ports are drawn with the bore's circle, which is what makes the driving
pressure exactly the inlet force over the bore's area, and the part's own
``render:`` section draws that boundary so it can be looked at.

Agent skills
============

``/pc:qual-test``
  Runs every scenario as part of giving each requirement a verdict, and reports
  one that names a ``feature:`` as evidence for that feature.

``/pc:cae-add``
  Writes a ``cfd:`` scenario from the conditions you state -- the inlet, the
  outlet, the fluid and the limits, or the stream and the world around it -- runs it, and reads the result against its
  limits. It asks for each condition it is not given rather than guessing one.
