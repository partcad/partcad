#########################
A boat that comes back up
#########################

What floats is held up by what it is in the place of, and stays upright or does not by where that lifts it. This tutorial
asks a small open boat whether it comes back when it is pushed over, and finds that what ends it is not the ballast but the
water that comes in over its side. Then it asks what waves do to the boat, and trims a submersible until it hangs level
with nothing holding it. No flow is solved for any of that; one is at the end, for what holds the submersible back, and its
answer is one not to build on.

It goes on from :doc:`garden_chair`, which explains a scenario, its scene and its criteria. The package is
``examples/boat_and_submersible`` in PartCAD's repository; this page shows what is new in it.

.. contents:: Steps
  :local:
  :depth: 1

================
Before you start
================

You need PartCAD and an internet connection the first time. Two packages answer here, a screening and `Capytaine
<https://capytaine.org/>`_, a solver of waves; both are still incubated in PartCAD's own repository, and the example takes
them from there.

========================
1. The boat, and the sea
========================

A hull of foam 1.2 m long, open but for a deck over its bow and one along each side; a battery on its floor, a mast, and
5 kg of lead on a fin:

.. literalinclude:: ../../../examples/boat_and_submersible/boat.assy
  :language: yaml

.. image:: ../images/tutorial-boat-01-boat.png
  :alt: The boat in the Digital Thread's 3D view
  :align: center

What it weighs and where that is centred is worked out from what its parts are made of, so each of them says. The sea is a
scene with a **surface** in it: water below, air over it.

.. literalinclude:: ../../../examples/boat_and_submersible/partcad.yaml
  :language: yaml
  :start-at: scenes:
  :end-before: deep:

=======================
2. Does it come back up
=======================

.. literalinclude:: ../../../examples/boat_and_submersible/partcad.yaml
  :language: yaml
  :start-at: afloat:
  :end-before: waves:
  :dedent: 6

``stream: {speed: 0}`` is still water. The three criteria are three questions. ``metacentric_height`` says whether it stands at
all: over 0, a small push is undone. ``righting_range`` says from how far over it still comes back. ``freeboard`` is how
far the lowest place of its rim is over the water. ``/pc:cae-add boat does it come back up`` has an agent ask you those things, and write it.

Ask it first of a boat that is open all the way to its sides, whose planking is 12 mm thick:

.. code-block:: shell

  pc --no-ansi cae cfd -f afloat -p side=12 :boat

.. code-block:: text

  does not hold: comes-back: righting_range >= 60

It stands well, with a metacentric height of 189 mm, and its righting arm grows all the way: 62 mm at 20 degrees of heel,
115 at 40, 140 at 50. Nothing in that says stop. But at 57 degrees its rim is under, and there the numbers end:

.. code-block:: text

  It is open at the top, and taken as closed at the lowest place of its rim, 220 mm up as it is drawn; water comes in over it
  at 57 degrees of heel, where 'gz' and 'righting_range' end

An open boat is as good as one with a lid on for as long as it is dry inside, and that is how PartCAD takes it. Once water
comes in it is another boat, and a much worse one. ``downflooding_angle`` is where.

===============================
3. The fix that is not a fix
===============================

The first thing to reach for is more ballast, or ballast further down. Try what it does, from under the keel to 250 mm below:

.. list-table::
  :header-rows: 1
  :widths: 40 30 30

  * - ``ballast``
    - -20
    - -250
  * - ``metacentric_height``, mm
    - 76
    - 189
  * - righting arm at 30°, mm
    - 32
    - 89
  * - ``downflooding_angle``, degrees
    - 57.6
    - 57.0

Nearly three times as hard to push over, and it fills at the same angle. How far a boat can lean before its rim is under is a
matter of its shape. So change that: decks along both sides, 60 mm wide, put the edge the water has to cross nearer to the middle.

.. code-block:: shell

  pc --no-ansi cae cfd -f afloat :boat

.. list-table::
  :header-rows: 1
  :widths: 40 30 30

  * - ``side``
    - 12
    - 60
  * - ``metacentric_height``, mm
    - 189
    - 177
  * - ``downflooding_angle``, degrees
    - 57
    - 77
  * - ``freeboard``, mm
    - 126
    - 124

The decks weigh half a kilogram and cost a little of the first number, and the boat comes back from 77 degrees. All three hold.

.. image:: ../images/tutorial-boat-02-afloat.png
  :alt: The CFD tab: the boat afloat, all three criteria green
  :align: center

===================
4. What waves do
===================

.. literalinclude:: ../../../examples/boat_and_submersible/partcad.yaml
  :language: yaml
  :start-at: waves:
  :end-before: submersible:
  :dedent: 6

.. code-block:: shell

  pc --no-ansi cae cfd -f waves :boat

Capytaine takes the skin that is under the water for some 1500 panels, and works out what the boat and the waves do to each other. That is
minutes, which is why the scenario says ``timeout:``. A boat on water is a weight on springs, and the first thing to know is how fast each of them
swings:

.. list-table::
  :header-rows: 1
  :widths: 40 20 20 20

  * -
    - up and down
    - rolling
    - pitching
  * - by itself, s
    - 0.63
    - 1.35
    - 0.55

Then how far it goes with each wave. The sweep picks periods around those, and this is the roll, the most of any side the waves come from, in degrees
for each metre the wave rises over still water:

.. list-table::
  :header-rows: 1
  :widths: 30 14 14 14 14 14

  * - Waves every, s
    - 0.66
    - 1.31
    - 2.1
    - 2.6
    - 4.6
  * - ``rao_roll``
    - 113
    - 731
    - 76
    - 42
    - 12

In waves that come every 4.6 s it only leans as the water does, whose own slope is 11 degrees for each metre there. Near its own period it takes ripples of
a centimetre to roll it by 7 degrees. Nothing but friction holds that down, and friction is not in this solve: ``roll_damping``
stands for it, and is a guess until somebody lets the boat roll and counts. So trust *where* the peak is, and not how high.

And where it is matters: the criterion holds the roll's period out of the 2 to 4 seconds the waves come at where this boat is sailed. That range is the
sailor's to know. It holds with 1.35 s. Do not guess what would change it: move the ballast up to just under the keel, where she is more than twice as easy to
push over, and she rolls *faster*, once in 1.14 s, because there is less weight far down to swing.

===============================
5. A submersible with no engine
===============================

Under water there is no surface to float on, and no waterplane to stand by. What displaces its own weight hangs, and
anything else goes up or down for as long as it is let; and it hangs level only if it is lifted where it weighs. The second
assembly is a tube with round ends, a battery and a bar of lead, in a scene with no ``surface:``:

.. literalinclude:: ../../../examples/boat_and_submersible/partcad.yaml
  :language: yaml
  :start-at: hanging:
  :end-before: underway:
  :dedent: 6

Its tube displaces 26.8 kg of seawater. ``lead`` is how long the bar is, and ``battery`` where the battery sits:

.. list-table::
  :header-rows: 1
  :widths: 34 22 22 22

  * -
    - ``lead=300``
    - ``battery=-120``
    - as it is
  * - ``net_buoyancy``, N
    - +73
    - -0.3
    - -0.3
  * - ``trim_moment``, N·m
    - 0
    - 2.8
    - 0
  * - ``metacentric_height``, mm
    - 23
    - 33
    - 33

With a bar of 300 mm it is a buoy: 73 N lift it, which is 7.5 kg of lead that is missing. At 575 mm it weighs what it displaces, to a third of
a newton. With the battery 120 mm towards the stern it still weighs nothing, and stands on its tail: 2.8 N·m
turn it, and there is nothing to stop it but the lead, which hangs low, until it is tilted by a long way. That the lead is low is the
third number, and all the stability a thing has that is wholly under.

.. image:: ../images/tutorial-boat-03-submersible.png
  :alt: The CFD tab: the submersible hanging, all three criteria green
  :align: center

Fresh water is lighter by a fortieth. The same submersible in a lake is 7 N heavy, which is more than the criterion allows; change
the scene's ``medium:`` and ask again.

=====================
6. What holds it back
=====================

It hangs; now it has to go somewhere. What pushes against it at a walking pace is a flow, which neither of the two packages so far
solves, so this one is OpenFOAM's. Until the public index has the version that solves a flow around something, take it as
:doc:`delivery_van` says, from the branch ``claude/analysis-framework`` of ``partcad/partcad-cae-openfoam``.

.. literalinclude:: ../../../examples/boat_and_submersible/partcad.yaml
  :language: yaml
  :start-at: underway:
  :end-before: render:
  :dedent: 6

The scene is the one it hangs in, and the stream comes at its nose. The criterion is about the battery: a force times a speed is
the power it takes, 1.5 is the speed, and 10 W is what is left of 30 behind a small propeller and its motor.

.. code-block:: shell

  $ pc cae cfd -f underway :submersible

Fifty minutes and 507 277 cells later it says 6.0 N, which is 9.0 W, and the criterion would hold. The scenario fails all the
same::

  The force did not settle: over the last 475 iterations its mean still moved by 5.3 % of it, with 5.0 %
  allowed, and it swung by 7.4 % about that, with 10.0 % allowed.
  The answer depends on the mesh: a mesh twice as coarse gives a force 91 % from this one's, with 10 % allowed.

Believe the findings. There is a third sign, which nobody had to be told to look for: the answer has a ``side`` of -2.1 N and a
``lift`` of -2.2 N, and a round tube that goes straight ahead is pushed neither sideways nor down. That is a third of its
drag, and it is all error.

What can be said for certain is less, and takes a pencil. Water rubs on whatever moves through it, and the 1957 line of the
International Towing Tank Conference says how much on a smooth plate: ``0.075 / (log10(Re) - 2)²``, which is 0.00456 at
the scenario's ``reynolds`` of 1 135 240. Over the 0.565 m² of the tube's skin, at its ``dynamic_pressure`` of 1154 Pa, that is
3.0 N, and what the round ends add comes on top. So it is likely to be more than 3 N; and halving the
cells brought the answer from 11.5 N down to 6.0, so that a finer mesh is likely to say less than 6. That is somewhere
from 4.5 to 9 W, which speaks for the battery and does not settle it.

A mesh that would is not a little finer. If the error goes with the square of the cells, as it does at best, it takes
cells of about 3 mm to be within the 10 % that is allowed, and that is some forty times as many: more than the machine this
page was written on can hold. So the scenario stays red. It is not there to be green: a requirement that named it
would not be met, and that is right for as long as nobody knows.

================
Where to go next
================

* :ref:`cfd-around` -- everything a scenario of what floats measures.
* :doc:`delivery_van` -- the same trouble with a drag, and what can be done about it when it is two shapes that are compared.
