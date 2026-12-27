############################
A glider that flies straight
############################

Whether an aeroplane flies is not its wing's to say alone. A gust lifts the nose, and then the wing either brings it back down or
lifts it further; which of the two is settled by where the weight is, and nobody can see it by looking. This tutorial takes a
small glider whose battery sits where it looks right, finds that it could not fly a metre straight, and moves the battery.
Then it asks how far the glider goes for each metre it comes down and how slowly it can fly, bends the wing's rod with the wing's
own lift, and lets the thing go.

It goes on from :doc:`garden_chair`, which explains a flow around an object, its world, a sweep, and a requirement that
states its conditions. The package is ``examples/glider`` in PartCAD's repository; this page shows what is new in it.

.. contents:: Steps
  :local:
  :depth: 1

================
Before you start
================

You need what :doc:`garden_chair` needs. A wing is worked out by `AeroSandbox <https://github.com/peterdsharpe/AeroSandbox>`_, whose
package is in the public index. Step 5 runs `CalculiX
<http://www.calculix.de/>`_ (``ccx``), unless PartCAD runs it in a container, and step 6 MuJoCo, which PartCAD installs. None of it needs OpenFOAM.

============
1. The parts
============

A wing 1.5 m across, a tail 700 mm behind it, a fin, and a battery on a boom:

.. literalinclude:: ../../../examples/glider/glider.assy
  :language: yaml+jinja

.. image:: ../images/tutorial-glider-01-glider.png
  :alt: The glider in the Digital Thread's 3D view
  :align: center

The wing is foam, loft from an aerofoil to an aerofoil, and it is **two parts**, a left half and a right one. Nothing before step 6
asks for that, and there it is what keeps the glider level.

All of it weighs 274 g, and a third of that is the battery. Where that sits is a parameter of the assembly: ``battery``, in mm behind
the line a quarter of the way back along the wing's chord, which is about where a wing lifts. At 0 it is right under it.

==============================
2. What it has to do by itself
==============================

There is no autopilot in this glider, so what brings its nose back has to be its shape and its weight. That has a number, the
**static margin**: how far the weight is ahead of the place where the lift changes as the nose goes up, over the wing's mean
chord. Over nought, a nose that is lifted is pulled back down. Under it, it goes on up. As a requirement:

.. literalinclude:: ../../../examples/glider/partcad.yaml
  :language: yaml
  :start-at: requirements:
  :end-before: pull-up:
  :dedent: 4

The scenario sweeps ``pitch``, the angle the air comes from under the nose at. PartCAD works the static margin out from how the lift and the
moment change over it, whoever answers, so it is there for any sweep of the pitch. ``implementation:
//pub/feature/cae/aerosandbox:cfd`` is a **vortex lattice**: it covers the surfaces it is told of with small vortices, and takes seconds for what a solver of flows takes hours. It
knows how a wing and a tail lift and what they drag for it. It knows nothing of a stall.

Ask with the battery where it looks right:

.. code-block:: shell

  pc --no-ansi cae cfd -f pitch -p battery=0 :glider

.. code-block:: text

  does not hold: stable: static_margin >= 0.05

The static margin is -0.27. The glider's weight is centred 107 mm behind that line, and the place where the lift changes, its
``neutral_point``, is at 62: ahead of it, where it has to be behind. This glider goes over
the first time the air moves.

=======================
3. Move the battery
=======================

.. list-table::
  :header-rows: 1
  :widths: 40 20 20 20

  * - ``battery``, mm
    - 0
    - -120
    - -200
  * - ``static_margin``
    - -0.27
    - -0.04
    - 0.11

At 200 mm ahead it is over the 0.05 that was asked for, and that is where the example has it:

.. code-block:: shell

  pc --no-ansi cae cfd -f pitch :glider
  pc --no-ansi qual test -f requirements :glider

.. image:: ../images/tutorial-glider-02-pitch.png
  :alt: The CFD tab: the pitch sweep, all three criteria green
  :align: center

Nothing about the wing has changed, nor has a gram been added. More is not better without end: a glider that is far too heavy in the nose
holds it down so well that the tail has to push down all the time to fly at all.

===============================
4. How far, and how slowly
===============================

The same sweep has the other two answers. What a glider goes for each metre it comes down is its lift over its drag, and the best of the
five angles is 18.7 to 1, with the nose 6 degrees up. It cannot stay there: at 9 m/s and 6 degrees the air lifts it with 9 N, over
three times what it weighs. What it glides at is where the lift is its weight and nothing turns its nose, and step 6 finds that. How slowly it can fly is the speed at which the most its wing can lift is what it weighs.
``cl_max`` is that most, as a coefficient, and the criterion turns it into a speed: 4.1 m/s.

Read both with care. The lattice has no stall in it, so ``cl_max`` is an estimate from the aerofoil's own most, strip by strip. And the
drag is that of the wing and the tail: the run says what it left out.

.. code-block:: text

  Not in it, neither their drag nor what they do to the rest: 'rod-left', 'rod-right', 'fin', 'boom', 'battery'

==================
5. Bend the spar
==================

A foam wing is carried by a rod of carbon inside it. It is loaded most not in level flight but at the bottom of a dive, as the glider
is pulled out of it. ``pull-up`` is that: 10 m/s with the nose 4 degrees up, where the air lifts it with 8.3 N, 3.1 times what it
weighs. The rod's own analysis names it instead of a number:

.. literalinclude:: ../../../examples/glider/partcad.yaml
  :language: yaml
  :start-at: spar:
  :end-before: assemblies:
  :dedent: 2

``from:`` is the scenario, ``of:`` the object it is of, and ``take:`` what of its answer is wanted: what the air does to the wing's right half. ``in:`` says in
whose frame, since a force has a direction. PartCAD runs the flow first, puts its three numbers in the load's place, and
solves the rod; when the wing changes, so does the load. ``/pc:cae-fea-from-sim glider pull-up spar`` has an agent write this, once you have told
it where the rod is held. The answer says where the load came from:

.. code-block:: text

  'load: spar-grip' is [-0.0907220887 N, -0.218692508 N, 3.98461333 N], from cfd/pull-up of //:glider, by
  //pub/feature/cae/aerosandbox:cfd

The rod is modelled as far as the place where half a wing's lift acts, which is what makes one force at its end bend it as the wing does at its root. That
sharing is yours to work out, and nobody checks it.

.. code-block:: shell

  pc --no-ansi cae fea :spar
  pc --no-ansi cae fea -p diameter=3 :spar

.. list-table::
  :header-rows: 1
  :widths: 40 20 20 20

  * - ``diameter``, mm
    - 4
    - 3
    - allowed
  * - ``peak_von_mises``, MPa
    - 203
    - 494
    - 300
  * - ``peak_displacement``, mm
    - 29
    - 93
    - 40

A rod of 4 mm holds and one of 3 does not, for three grams less. A rod held at one end is also a thing one can work out by hand,
and that is worth doing once: 203 MPa and 28.9 mm for the first, 481 and 91 for the second. It is what the two numbers under
``params:`` came from. With cells of five thousandths of the rod's length the thin rod bent by 119 mm, and with the ends held over
the 16 mm that the solver's package takes unless it is told otherwise, the thick one by 24. Both looked like answers.

=============
6. Let it go
=============

Last, all of it at once. ``polar`` asks the lattice from every side the glider will turn to the wind, and ``glides`` lets MuJoCo push it with
that:

.. literalinclude:: ../../../examples/glider/partcad.yaml
  :language: yaml
  :start-at: polar:
  :end-before: multibody:
  :dedent: 6

.. literalinclude:: ../../../examples/glider/partcad.yaml
  :language: yaml
  :start-at: glides:
  :end-before: render:
  :dedent: 6

The sweep stops at 8 degrees of ``pitch`` on purpose. At 12 a strip of the wing is stalled, and the lattice, which has no stall in it, says that
what it answers there is not to be believed. The flight goes nowhere near: it is let go with the air 1 degree under its nose, and meets it at
3.6 degrees at the most.

A glider that is let go at rest dives until it is fast enough to fly. This one is let go in a wind that comes at it as fast as it flies, and
so is flying from the start. How fast that is, ``polar`` says. Of its points with no ``yaw``:

.. list-table::
  :header-rows: 1
  :widths: 40 30 30

  * - ``pitch``
    - 0
    - 4
  * - ``lift``, N, at 6.1 m/s
    - 0.965
    - 3.095
  * - ``moment``, about Y, N·m
    - 0.0317
    - -0.0083

Nothing turns the nose where the moment is nought, and on a straight line between the two that is at 0.0317 / (0.0317 + 0.0083) of the way, 3.2 degrees.
The lift there is 2.66 N at 6.1 m/s. It goes with the square of the speed, so it is the glider's 2.69 N at 6.1 × √(2.69 / 2.66) = 6.1 m/s. A glider
of another weight, or with its battery elsewhere, has another: work it out again, and put it in ``polar`` and in the ``velocity`` of ``headwind``. Let go too
slowly it dips first, and ten seconds are not enough to make up for that: at 5.7 m/s this one came to 11.8 for the criterion's 12.

.. code-block:: shell

  pc --no-ansi cae multibody :glider

(``/pc:cae-multibody-add glider how far does it glide`` is the agent's way to the same scenario.)

It goes 12.9 m through the air for each metre it comes down in those ten seconds, and the criterion wants 12.

Is that what the lattice said it would do? Ask for the forty seconds in which it settles, and hold the end of them to ``polar``:

.. list-table::
  :header-rows: 1
  :widths: 60 40

  * -
    - metres for a metre
  * - The flight, over its last 20 s, at 6.2 m/s
    - 12.8
  * - ``polar``, from the side the flight meets the air from: 3.0 degrees under the nose
    - 12.7
  * - ``polar``, where nothing turns the nose: 3.2 degrees
    - 13.1

The simulation adds nothing of its own: it glides as the lattice has it for the attitude it is in. That attitude is a fifth of a
degree from where the lattice alone would have it balance, and at these small angles so little is 3 % of the glide. It comes down in a
wide turn, in which each surface meets other air than the next, and that is likely why; it was not looked into further.

.. image:: ../images/tutorial-glider-03-flight.png
  :alt: The Multibody tab: the glider before its flight and after it, the scenario passed
  :align: center

Each surface is asked in the air it meets where it is. That is why the wing is two parts: when the glider rolls, the half that goes down
meets more air from under it than the one that goes up, and pushes it back. With the wing in one piece nothing would, and it
rolls and swings wider and wider until it leaves what was swept, where the run stops and says so. In the forty seconds
it flies on, and turns slowly to one side, as a glider with nobody at the stick does.

================
Where to go next
================

* :ref:`sim-aero` -- how a flow pushes a body, and what that leaves out.
* :doc:`quadcopter` -- the same air, held up by rotors.
