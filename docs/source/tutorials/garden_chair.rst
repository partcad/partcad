########################
A garden chair in a gale
########################

This tutorial asks a small product a question about the weather: *does it stay where it is in a gale?* A garden chair
of plastic boards stands on a patio. You will write that question down as a requirement, with the wind it has to hold
in, and let PartCAD answer it: with how hard the wind pushes the chair from five sides, whether that tips it over or
slides it away, and at what wind each would happen. The first answer is that nobody knows, because nobody said what the
patio is. The second is no. Then you give the chair a base, and the answer is yes. Then you ask somebody else the same
question, a solver of flows, and see how far the two agree -- which is how far either is to be believed. Last, you let the
chair go in the gale, and watch.

Every step is done in the **PartCAD IDE**, the standalone application (see :doc:`/installation`), or on the command line
beside it; it works the same in Visual Studio Code or VSCodium with the PartCAD extension.

.. contents:: Steps
  :local:
  :depth: 1

================
Before you start
================

You need:

* PartCAD, with ``pc`` on the ``PATH`` (``pc version`` answers), and the PartCAD IDE.
* An internet connection the first time.
* Optionally, an AI agent with PartCAD's skills, which ``pc init`` installs into the package (see
  :doc:`/ai_agents/skills`): the steps that one of them does say which, with what to ask it. Everything is done by hand here.
* For step 9 alone, `OpenFOAM <https://www.openfoam.com/>`_ of the OpenCFD lineage: on Debian and Ubuntu, ``sudo apt-get
  install openfoam``. It takes hours where everything before it takes seconds, and nothing else needs it: read the
  step without running it, if you like.

.. note::

  The two packages that answer here are not in the public index yet. The first, a screening, is incubated in PartCAD's own
  repository, and the package below takes it from there. The second, the part of ``partcad-cae-openfoam`` that solves a
  flow *around* something, is on a branch of its repository (step 9 says how to take it).

=================================
1. Create the package and open it
=================================

.. code-block:: shell

  mkdir garden-chair
  cd garden-chair
  pc init
  pc ide workspace .

``pc init`` writes a ``partcad.yaml`` that depends on the public index (``pub``). Beside ``pub:``, under
``dependencies:``, add the screening, and at the top say that nothing here is to be made: this is a study of the wind, and
``pc qual test`` would otherwise ask how each board is bought or cut and what holds it to the next.

.. code-block:: yaml

  manufacturable: false

  dependencies:
    # pub: is here already
    screening:
      type: git
      url: https://github.com/partcad/partcad.git
      relPath: incubator/partcad-cae-screening
      track: devel

=================
2. Make the chair
=================

It is six boards of polypropylene: a seat, a back and four legs. Add what it is made of, and the boards:

.. code-block:: yaml

  materials:
    plastic:
      formal: Polypropylene
      density: 905                # kg/m^3
      mu: 0.3                     # on dry concrete: see step 6

  parts:
    seat:
      type: basic
      cuboid: [440, 440, 20]
      properties: {material: ":plastic"}
    back:
      type: basic
      cuboid: [20, 440, 450]
      properties: {material: ":plastic"}
    leg:
      type: basic
      cuboid: [40, 40, 410]
      properties: {material: ":plastic"}

The density is what the chair weighs, and that is most of what keeps it on the ground. Put the boards together in
``chair.assy``. The chair faces +X, and stands on z = 0:

.. code-block:: yaml+jinja

  links:
    - part: seat
      name: seat
      location: [[0, 0, 420], [0, 0, 1], 0]
    - part: back
      name: back
      location: [[-200, 0, 655], [0, 0, 1], 0]
  {%- for side, y in (("right", -190), ("left", 190)) %}
    - part: leg
      name: leg-front-{{ side }}
      location: [[190, {{ y }}, 205], [0, 0, 1], 0]
    - part: leg
      name: leg-back-{{ side }}
      location: [[-190, {{ y }}, 205], [0, 0, 1], 0]
  {%- endfor %}

and declare it in ``partcad.yaml``:

.. code-block:: yaml

  assemblies:
    chair:
      type: assy
      desc: A garden chair of plastic boards, facing +X.
      path: chair.assy

Select ``chair`` in the PartCAD side bar: it opens in the Digital Thread, on **Design > 3D**.

.. image:: ../images/tutorial-chair-01-design.png
  :alt: The chair in the Digital Thread's 3D view
  :align: center

===============================
3. Write down what it has to do
===============================

"It should not blow away" is a wish. A requirement says when it has to hold, and what has to be measured then. Under
``chair:``, add:

.. code-block:: yaml

      requirements:
        features:
          stays-put:
            desc: Stays where it is in a gale, whichever way it is turned
            conditions:
              kind: cfd
              # The strongest wind that is still Beaufort 8, a gale: 17.2 to 20.7 m/s.
              stream: {speed: ">=20.7 m/s", yaw: [0, 45, 90, 135, 180]}
              ground: fixed
            expect:
              - min(tipping_margin) >= 1
              - min(sliding_margin) >= 1

``conditions:`` is the wind it has to be asked under: at least 20.7 m/s, and from five sides. ``yaw`` turns the wind about
the vertical, in degrees. At 0 it blows along +X, so from behind the chair, and at 180 from the front; the chair is the
same left and right, so the other sides would repeat those three. ``expect:`` is what has to come out. A **margin** is what
holds the chair over what moves it: while it is over 1, the chair stays.

The wind is yours to state. Which one a thing has to stand is a matter of where it stands and of which code applies, and
nothing here knows either. A gale is the top of Beaufort's eighth step, as the wind is measured 10 m up in the open; on
the ground there is less, and this tutorial blows all of it on the chair. That is on the safe side of the average: with the wind
of open country, which a scene may state as the ``profile:`` of its air, the screening of the next step has 42 N push the chair of step 8 where it has 85
here, and its smallest ``tipping_margin`` at 4.8 instead of 2.4. The chair of step 2 goes over in that one too, with 0.60.

It is not on the safe side of the gusts. All of these winds are averages of ten minutes, and so near the ground a gust pushes 2.9 times as hard as the
average there does; :doc:`carport` says where that is from. The two taken together, it is 1.4 times what is blown here. So the margin of
1.5 that the scenario of step 4 asks for is nearly used up by them, and is no place to save.

An agent does this step with ``/pc:req-add``, which asks for the wind and for what counts as staying, and never makes up either:

.. code-block:: text

  /pc:req-add chair stays put in a gale, 20.7 m/s, from any side: neither tips nor slides

and writes it with a command you may give yourself:

.. code-block:: shell

  pc req add feature -a chair stays-put "Stays where it is in a gale, whichever way it is turned" \
    --condition kind=cfd --condition 'stream.speed=>=20.7 m/s' \
    --condition 'stream.yaw=[0, 45, 90, 135, 180]' --condition ground=fixed \
    --expect 'min(tipping_margin) >= 1' --expect 'min(sliding_margin) >= 1'

==================
4. Say what blows
==================

An analysis is asked in a **scenario**. This one is a flow (``cfd:``), and a flow *around* something: ``domain: around``.
It needs a world, which is a scene: what fills it, which way is down, and where the ground is. Create ``patio.assy``, which
holds whatever is asked about where it is drawn:

.. code-block:: yaml+jinja

  links:
  {%- if param_subject %}
    - {{ param_subject_kind }}: "{{ param_subject }}"
      location: [[0, 0, 0], [0, 0, 1], 0]
  {%- endif %}

Then the scene, in ``partcad.yaml``, and the scenario under ``chair:``:

.. code-block:: yaml

  scenes:
    patio:
      type: assy
      desc: Air over a level patio.
      path: patio.assy
      gravity: [0, 0, -9.81]      # m/s^2
      medium: //pub/std/manufacturing/material/fluid:air
      ground:
        height: 0
      parameters:
        subject: {type: string, default: ":chair"}
        subject_kind: {type: string, default: assembly}

.. code-block:: yaml

      cfd:
        gale:
          desc: A gale from behind, from the side, from the front and between them
          feature: stays-put
          implementation: screening:bluff
          domain: around
          scene: :patio
          stream: {speed: 20.7 m/s, yaw: [0, 45, 90, 135, 180]}
          validation:
            stands: min(tipping_margin) >= 1.5
            grips: min(sliding_margin) >= 1.5

``feature:`` names the requirement the scenario is evidence for. ``implementation:`` is who answers: ``bluff`` solves no
flow. It does what a wind code does, face by face -- the wind's pressure, times the face, times a coefficient measured on
flat plates -- and takes a second over it. So the scenario's own ``validation:`` asks for a margin of 1.5 where the
requirement asks for 1: the coefficient is somebody else's plate, not your chair.

``/pc:cae-add chair does it stay put in the gale`` has an agent do this step. It asks for the world, the stream and the
ground, shows you the scenario before it writes it, and runs it. What it does not do is guess: a friction nobody told it, for
one, which is where the next step comes from.

=================================
5. The first answer: nobody knows
=================================

Open **Analysis > CFD** and select ``gale``, or run it:

.. code-block:: shell

  pc --no-ansi cae cfd :chair

.. code-block:: text

  ERROR  //:chair: the 'validation' of CFD 'gale' (criterion 'grips') reads 'sliding_margin', which is not known: the
         ground of its scene states no friction (the 'mu' of a material)

.. image:: ../images/tutorial-chair-02-not-known.png
  :alt: The CFD tab: the scenario failed, because how the chair grips the ground is not known
  :align: center

Every point of the sweep was worked out, and the chair does tip. But whether it *slides* is not known, and that fails
the scenario as much as a "no" would. How well one thing grips another is a number of the **two** of them. You said what
the chair is made of, and not what the patio is. PartCAD could have taken the chair's own 0.3 and said nothing: the
answer would have looked like any other, and nobody would have asked where it came from.

=============================
6. Say what it is standing on
=============================

Look the pair up. The University of Florida's design laboratory lists, under `Coefficients of Friction
<https://web.mae.ufl.edu/designlab/Class%20Projects/Background%20Information/Friction%20coefficients.htm>`_, a static coefficient
of 0.3 for hard plastic on dry concrete, and 0.6 for hard rubber. That is where the plastic's ``mu: 0.3`` in step 2 came
from. The list names no test behind its numbers, and one of your own chair on your own patio is worth more than it.
PartCAD takes the **lower** of what the two materials say, so give the concrete a number that is never the lower of
two here, and make the patio of it:

.. code-block:: yaml

  materials:
    # plastic: as before
    concrete:
      formal: Concrete
      density: 2300
      mu: 1.0                     # what stands on it is what gives way first

  scenes:
    patio:
      # as before, but:
      ground:
        height: 0
        material: ":concrete"

A wet patio, or one with leaves on it, is another number and another answer.

=============================
7. The second answer: no
=============================

Run it again.

.. code-block:: text

  does not hold: stands: min(tipping_margin) >= 1.5
  does not hold: grips: min(sliding_margin) >= 1.5

.. list-table::
  :header-rows: 1
  :widths: 28 14 14 14 14 16

  * - The wind comes
    - from behind
    - at 45°
    - from the side
    - at 135°
    - from the front
  * - ``drag``, N
    - 74.0
    - 64.2
    - 18.4
    - 64.2
    - 74.0
  * - ``tipping_margin``
    - 0.62
    - 0.62
    - 3.2
    - 0.29
    - 0.29
  * - ``tipping_speed``, m/s
    - 16.3
    - 16.3
    - 36.7
    - 11.2
    - 11.2
  * - ``sliding_margin``
    - 0.38
    - 0.37
    - 1.5
    - 0.37
    - 0.38
  * - ``sliding_speed``, m/s
    - 12.7
    - 12.5
    - 25.4
    - 12.6
    - 12.7

.. image:: ../images/tutorial-chair-03-fails.png
  :alt: The CFD tab: a row for each side the wind comes from, with both criteria failed
  :align: center

Read the **speeds**. The wind from the front has the chair over at 11.2 m/s, a strong breeze by Beaufort's scale and little
more than half of the gale. It pushes the back, which is high up and at the rear, over the rear legs, which are nearly under it: the
chair's own weight, 93 N, has 134 mm to hold it by. From behind, the same push has to turn it over its front legs, twice as far
from its centre of mass, and takes 16.3 m/s.

At 45° less of the chair is in the wind and the margin is no better. The back is still pushed square to itself, as a
sail is, and not along the wind.

``pc qual test`` says what that means for the requirement, and exits with status 1:

.. code-block:: shell

  pc --no-ansi qual test -f requirements :chair

.. code-block:: text

  Qualification failed: //:chair: requirements: features: stays-put: ensured by a scenario: the External CFD scenario
  'gale' names it, and it did not pass

An agent's ``/pc:qual-test chair`` runs all of ``pc qual test``, reads the requirement and what each scenario measured, and
reports the same, with what was found on every side. It changes neither the chair nor the requirement: that is yours to do.

====================
8. Give it a base
====================

Two things move the chair, and each has a fix of its own. **Tipping** is held by the weight times how far it is from the
edge the chair goes over, so the base has to be wider, or the chair heavier. **Sliding** is held by the weight times the
friction, and no width helps it: the gale pushes with 76 N, plastic on concrete grips with 0.3 of 93 N, which is 28. The
chair needs nearly three times the weight, or a sole that grips. A slab of paving on rubber feet is all of that at once.

Add the materials and the parts:

.. code-block:: yaml

  materials:
    rubber:
      formal: Hard rubber
      density: 1150
      mu: 0.6

  parts:
    base:
      type: basic
      desc: Paving, 50 mm thick, that the chair is bolted to
      cuboid: [560, 560, 50]
      properties: {material: ":concrete"}
    foot:
      type: basic
      desc: What the base stands on, one under each corner
      cuboid: [80, 80, 30]
      properties: {material: ":rubber"}

and make the base a parameter of the chair, so that either can be asked about:

.. code-block:: yaml

  assemblies:
    chair:
      # ...
      parameters:
        base:
          desc: Whether it is bolted to the concrete base
          type: bool
          default: true

In ``chair.assy``, everything goes up by the height of the base, and the base goes under it:

.. literalinclude:: ../../../examples/wind_garden_chair/chair.assy
  :language: yaml+jinja

Run the scenario once more. Both criteria hold:

.. list-table::
  :header-rows: 1
  :widths: 28 14 14 14 14 16

  * - The wind comes
    - from behind
    - at 45°
    - from the side
    - at 135°
    - from the front
  * - ``tipping_margin``
    - 2.6
    - 2.7
    - 15
    - 2.4
    - 2.4
  * - ``tipping_speed``, m/s
    - 33.7
    - 33.9
    - 80.0
    - 32.0
    - 31.8
  * - ``sliding_margin``
    - 3.2
    - 3.2
    - 9.2
    - 3.2
    - 3.2

.. image:: ../images/dt-analysis-cfd-assembly.png
  :alt: The CFD tab: the chair on its base, both criteria green, a row for each side
  :align: center

The base catches more of the wind, 85 N rather than 74, and holds five times the weight against it. ``pc cae cfd -p
base=false :chair`` still asks about the chair without it.

``pc --no-ansi qual test -f requirements :chair`` exits with status 0 now, and **Design > Requirements** says so, naming
the scenario that ensures it:

.. image:: ../images/tutorial-chair-04-ensured.png
  :alt: The Requirements tab: stays-put, ensured by gale
  :align: center

====================
9. Ask somebody else
====================

A screening has told you that the chair stays, and ``bluff`` says itself what it left out: the lift, and what one part of
the chair shelters another from. How much is that worth? Ask the same scenario of somebody who solves the flow. OpenFOAM
meshes the air around the chair and works out where it goes. Until its package is released with that in it, take the branch it is on:

.. code-block:: yaml

  dependencies:
    openfoam:
      type: git
      url: https://github.com/partcad/partcad-cae-openfoam.git
      track: claude/analysis-framework

and name it for this one run, with ``-i``. ``mesh_size`` is how big a cell may be at the chair, as a part of its length:

.. code-block:: shell

  pc --no-ansi cae cfd -a -i openfoam:cfd -I mesh_size=0.025 -f gale :chair

This is no longer seconds. Each of the five sides took about an hour of one processor core here, over some 400,000 cells. The two answers,
for the chair on its base:

.. list-table::
  :header-rows: 1
  :widths: 28 14 14 14 14 16

  * - The wind comes
    - from behind
    - at 45°
    - from the side
    - at 135°
    - from the front, *not settled*
  * - ``drag``, N: screening
    - 85
    - 76
    - 30
    - 76
    - 85
  * - ``drag``, N: OpenFOAM
    - 96
    - 81
    - 29
    - 88
    - *102*
  * - ``lift``, N: OpenFOAM
    - -2
    - 24
    - 13
    - -7
    - *-29*
  * - ``tipping_margin``: screening
    - 2.6
    - 2.7
    - 15
    - 2.4
    - 2.4
  * - ``tipping_margin``: OpenFOAM
    - 2.5
    - 2.5
    - 9.1
    - 2.3
    - *2.3*
  * - ``sliding_margin``: screening
    - 3.2
    - 3.2
    - 9.2
    - 3.2
    - 3.2
  * - ``sliding_margin``: OpenFOAM
    - 2.9
    - 2.9
    - 8.9
    - 2.8
    - *2.8*

The run says how good it is, and that comes first. A second mesh, with cells twice as large, moved no force by more than 3.3 %. But
from the front the flow did not quite settle, and that is a finding, which fails the scenario whatever its criteria say:

.. code-block:: text

  The equations are not solved: the pressure's residual was still 0.012 after 1000 iterations, with 0.01 allowed

More iterations are what it asks for (``-I iterations_around=2000``). A number whose own solver will not stand behind it is not
evidence, however near it is to the one you hoped for, so leave that column out of what follows.

Four of the five runs warn of something besides: what one part of the chair bears by itself, mostly the base, had not settled.
That is of that part's own load, and nothing on this page turns on it. It would matter to a scenario that takes that very load
with ``from:``, as a stress analysis of the part might, and such a scenario fails by it.

On the other four sides the wind pushes up to a sixth harder than the screening had it, and but for the wind from the side the
margins come out within a twentieth of each other for tipping and an eighth for sliding. From the side the screening had the chair hold 15
times over and the flow has it 9, and most of the difference is the lift it left out. Neither is near 1. So here the quick
answer was good enough, and the 1.5 the scenario asked for was room enough for what it had left out. That is a thing
to find out once for a kind of object, and not to take for granted: what is lifted rather than pushed over, as the roof of :doc:`carport` is, is a kind where it is not so.

======================
10. Watch what it does
======================

A margin says that the chair goes over, and not what it does then. It turns, the wind meets another side of it, and that
pushes it another way. PartCAD can hand the one answer to the other: how the wind pushes the chair from every side, worked
out as before, and a simulation of a body that is free to move, which looks it up at every step.

The engine is MuJoCo, which is a Python wheel: nothing to install. The part of its package that reads a flow's answer is
on the branch ``claude/analysis-framework`` of ``partcad/partcad-sim-mujoco`` until it is released. Take it beside the
screening, and name it ``mujoco:mujoco`` where the package below says ``//pub/feature/simulate/mujoco:mujoco``:

.. code-block:: yaml

  dependencies:
    mujoco:
      type: git
      url: https://github.com/partcad/partcad-sim-mujoco.git
      track: claude/analysis-framework

First the sides. Something that turns over meets the wind from over it and from under it too, so the sweep goes all the way
round, and up and down as well. It is 40 sides, and takes the screening a minute. ``timeout:`` says that it is slow, so that whatever runs with ``--fast-only`` passes
it over:

.. literalinclude:: ../../../examples/wind_garden_chair/partcad.yaml
  :language: yaml
  :start-at: any-way:
  :end-before: multibody:
  :dedent: 6

Then a scene with the wind in it, which blows on the front of the chair, the side it goes over from most easily. Its
``velocity`` is what pushes, and the floor is the engine's own:

.. literalinclude:: ../../../examples/wind_garden_chair/partcad.yaml
  :language: yaml
  :start-at: gale:
  :end-before: parts:
  :dedent: 2

and the run. ``aero:`` names the flow whose answer the chair is pushed with:

.. literalinclude:: ../../../examples/wind_garden_chair/partcad.yaml
  :language: yaml
  :start-at: multibody:
  :end-before: render:
  :dedent: 4

.. code-block:: shell

  pc --no-ansi cae multibody -a -p base=false :chair

.. code-block:: text

  does not hold: still-stands: abs(after["bodies"]["chair"]["quat"][0]) >= 0.99

It lifts its front legs at once, has turned by 26 degrees after 0.3 s and lies on its back after 0.6 s. There it stays: it lies flat,
and the wind that threw it over finds little to push on. On its base it does not move at all, as the margins of step 8 said.

``/pc:cae-multibody-add chair what does it do in the gale when it goes`` has an agent write the scene and the run, and say what it
saw.

Open **Analysis > Multibody** and play it, or have it as a video:

.. code-block:: shell

  pc cae render --multibody -a -t webm -p base=false :chair

Three things are worth knowing about what you see. The screening works out no lift, so neither does this. The chair tips and does
not slide, although step 7 says that the gale does both: nobody stated the floor of this run, MuJoCo's own has a friction of 1, and
MuJoCo takes the higher of the two where PartCAD's margins take the lower. And a stream from
a side that was not swept is one nobody worked anything out for: had the sweep been of ``yaw`` alone, the run would have
stopped where the chair began to turn, and said so.

================
Where to go next
================

* :ref:`cfd-around` -- everything a flow around an object may state, and everything it measures.
* :ref:`requirements-ensured` -- how a requirement states its conditions, and when a scenario ensures it.
* ``examples/feature_cae_flow`` in PartCAD's repository -- both of the packages above, held to shapes whose drag was
  measured in a wind tunnel.

=================
The whole package
=================

``partcad.yaml`` as it stands at the end of the tutorial, but for where it takes the screening from:

.. literalinclude:: ../../../examples/wind_garden_chair/partcad.yaml
  :language: yaml
  :start-at: materials:
