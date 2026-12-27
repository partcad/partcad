###################
A quadcopter's lift
###################

A multirotor is held up by the air it pushes down, all of the time, and pays for it in watts. This tutorial asks a small
quadcopter how much that is, whether its battery carries it for half an hour, how much of the push its own arms take back,
and how fast it can go when it leans forward. None of it needs a motor's data sheet, or a line of flight software.

It goes on from :doc:`garden_chair`, which explains a flow around an object, its world and a requirement that states its
conditions. The package is ``examples/quadcopter_frame`` in PartCAD's repository; this page shows what is new in it.

.. contents:: Steps
  :local:
  :depth: 1

================
Before you start
================

You need what :doc:`garden_chair` needs. Everything but step 4 is arithmetic and takes seconds; step 4 needs OpenFOAM, and the
branch of its package that :doc:`carport` names.

========================
1. The frame, all of it
========================

Two plates' worth of carbon fibre, a battery and four motors, 450 mm from motor to motor:

.. literalinclude:: ../../../examples/quadcopter_frame/quadcopter.assy
  :language: yaml+jinja

Every part says what it is made of, so PartCAD knows what the whole weighs: 949 g, and half of that is the battery. That is what
the rotors have to carry, and it is the one number of this page you did not have to look up.

.. image:: ../images/tutorial-quadcopter-01-frame.png
  :alt: The quadcopter in the Digital Thread's 3D view
  :align: center

===========================
2. Say where the rotors are
===========================

There are no propellers in the assembly, and none are needed. What a rotor does to the air is told by **what it sweeps** and by
**how hard it pushes**. The first is an interface, whose port draws the circle; its Z is the way the air goes, which is down:

.. literalinclude:: ../../../examples/quadcopter_frame/partcad.yaml
  :language: yaml
  :start-at: sketches:
  :end-before: scenes:

The motor implements it, 12 mm over its top, and turned over so that Z looks down. The second is the scenario's to state, as
``disk:``, one thrust for all four:

.. code-block:: yaml

      cfd:
        hover:
          desc: Standing still in still air, on what four rotors push down
          implementation: //pub/feature/cae/screening:rotor
          domain: around
          scene: :air
          stream: {speed: 0}
          disk: {rotor: "%thrust% N"}
          validation:
            carries-itself: 4 * %thrust% >= weight

``thrust`` is a parameter of the assembly, and ``%thrust%`` is what it is asked with: said once, and read by whatever is about it.
``-p thrust=2`` asks with another.

``stream: {speed: 0}`` is a hover: the air stands still, but for what the rotors do to it. The criterion is there because the
thrust is a guess, and nothing else would say so. Guess 2 N:

.. code-block:: shell

  pc --no-ansi cae cfd -f hover -p thrust=2 :quadcopter

It fails. ``weight`` is the assembly's own, 9.30 N, and four times 2 N does not carry it. ``-p thrust=2.33`` does.

======================
3. Half an hour of it
======================

Now the question. A pack of four cells and 5 Ah holds 74 Wh, and a fifth of it is best left in. So half an hour of hovering may
take 0.8 × 74 / 0.5 = 118 W. As a requirement, with what it is to be asked under, written by hand or by an agent asked
``/pc:req-add quadcopter hovers for half an hour on four fifths of 74 Wh``. This is the package as it stands at the end; the numbers
under it are with ``-p thrust=2.33``:

.. literalinclude:: ../../../examples/quadcopter_frame/partcad.yaml
  :language: yaml
  :start-at: requirements:
  :end-before: downwash:
  :dedent: 4

.. list-table::
  :widths: 34 18 48

  * - ``induced_speed``
    - 4.3 m/s
    - how fast the air goes down through the rotors
  * - ``disk_loading``
    - 46 N/m²
    - the thrust over what they sweep
  * - ``ideal_power``
    - 40 W
    - the least that push can be had for, by momentum alone
  * - ``rotor_power``
    - 67 W
    - the same over a figure of merit of 0.6

.. image:: ../images/tutorial-quadcopter-02-hover.png
  :alt: The CFD tab: hover, both criteria green
  :align: center

It holds, with room. Know what the last number rests on. That no rotor of this size carries this weight for less than 40 W is
physics. That yours takes 67 is the **figure of merit**, 0.6, and that is an assumption until your propeller's maker, or a
stand, says otherwise: ``params: {figure_of_merit: 0.55}`` is where it goes. What the motors and their controllers lose comes
on top, and so does everything else that draws on the battery.

It also says what to change first. The ideal power goes with the thrust to the power of one and a half and with one over the
rotor's radius: a tenth less weight is 15 % less power, and rotors a fifth wider take a sixth less.

====================================
4. What the arms take back
====================================

Momentum knows nothing of the frame, and the frame is in the way: four arms lie under four rotors, and what the air does to them on
its way down has to be lifted too. That takes the air being solved, which is OpenFOAM's:

.. literalinclude:: ../../../examples/quadcopter_frame/partcad.yaml
  :language: yaml
  :start-at: downwash:
  :end-before: forward:
  :dedent: 6

The rotors are in it as what they sweep and how hard they push, spread evenly and with no swirl. **Their thrust is not in the
answer**: the ``force`` is what the air does to the frame. ``mesh_size`` and ``thin_levels`` are there because a first run without them
gave its number with two findings: that the plate, 3 mm thick, had 0.9 cells across it, and that a mesh twice as coarse moved the
force by 13 %, with 10 allowed.

.. code-block:: shell

  pc --no-ansi cae cfd -f downwash -p thrust=2.33 :quadcopter

Three hours and 983 thousand cells later, on a machine with other things to do, it has nothing to find fault with: the force moved by 0.8 % between
the two meshes.

.. list-table::
  :widths: 34 18 48

  * - ``lift``
    - -0.73 N
    - what the air pushes the frame down with
  * - ``bodies``, each arm with its motor
    - -0.18 N
    - and the plate and the battery between them 0.02
  * - ``ideal_power``
    - 41 W
    - where the momentum had 40

Check the last row in any run of this kind you make. It is the one thing both answers have, one by a formula and one by solving the air, and here
they are 2 % apart. The formula's is the least there can be, so a solved power well under it is wrong, whatever else the run says of
itself. An earlier run for this page had 34 W and not one finding: the thrust was not spread evenly over what the rotors sweep, and the speed was
read in the wrong place. That was a mistake of the package's, it is mended, and nothing but this comparison had shown it.

The frame takes 8 % of the thrust back. So 2.33 N a rotor do not hold it up after all: what is left of them has to be the weight,
and that takes 9.30 / (1 - 0.078) = 10.1 N, or 2.53 each. Make that the parameter's default, which is how the package has it, and ask both again. In the hover
``rotor_power`` goes from 67 to 76 W, and the half hour still holds, with 118 W to have it on. The solve takes another two hours. The air
pushes the frame down harder too, since it is driven harder: with 0.80 N now. ``carries-itself`` is what holds the thrust to that. Four
rotors, less what the frame takes back, have to be the weight: 10.12 - 0.80 = 9.32 N, for a frame that weighs 9.30:

.. image:: ../images/tutorial-quadcopter-03-downwash.png
  :alt: The CFD tab: downwash, passed, and the frame coloured by pressure, highest along the arms and on the motors
  :align: center

Nearly all of what is taken back is the arms' and the motors', which are red in it. So that is where to look for it: change them, and ask again.

=======================
5. How fast can it go
=======================

A quadcopter goes forward by leaning. Leant by an angle, a thrust that still carries it pushes it on with its weight times the
angle's tangent, and it gains speed until the air holds it back as hard. So the air is asked at five angles, by the
screening of the first tutorial:

.. literalinclude:: ../../../examples/quadcopter_frame/partcad.yaml
  :language: yaml
  :start-at: forward:
  :end-before: cruise:
  :dedent: 6

``pitch`` is the stream's: at -20 it comes from 20 degrees over the nose, which is what a frame that leans forward by 20 meets.
``drag_area`` is the drag over the pressure of the stream, and does not turn on how fast that was, so the speed it was asked at
is only a speed.

.. list-table::
  :header-rows: 1
  :widths: 34 13 13 13 13 14

  * - Leant by
    - 0°
    - 10°
    - 20°
    - 30°
    - 40°
  * - ``drag_area``, cm²
    - 53
    - 83
    - 108
    - 152
    - 207
  * - ``drag``, N, at 15 m/s
    - 0.73
    - 1.15
    - 1.49
    - 2.10
    - 2.85
  * - the speed it comes to, m/s
    - 0
    - 18.0
    - 22.6
    - 24.0
    - 24.8
  * - thrust of each rotor, N
    - 2.3
    - 2.4
    - 2.5
    - 2.7
    - 3.0

The criterion works the speeds out: ``drag`` is at 15 m/s and goes with the square of the speed, so it is equal to the push at 15 times the root of
the one over the other. No density has to be written down for that, since it is in the drag. It wants 20 m/s and gets it. The last degrees bring little: the frame that leans shows the wind its top, and at 40 degrees it
shows four times what it does upright. A shell over the battery would do more for this one than a stronger motor.

===================
6. What that costs
===================

A frame goes at the speed its lean comes to and at no other, so a cruise is one column of that table. ``cruise`` asks the rotors again in the
second: leant by 10 degrees into 18 m/s, and pushing 2.36 N each, a quarter of the weight over the cosine of 10 degrees:

.. code-block:: shell

  pc --no-ansi cae cfd -f cruise :quadcopter

46 W, for the 67 that a hover takes with nothing taken back. In a stream the rotors meet more air, and holding the frame up takes less; pushing it through the
air takes the rest.

**Work no range out from that.** The same four fifths of the pack would be good for 84 km by it, and a number like that is a
reason to look at what was left out. What the blades lose to the air they cut through is not in it, and the run says so. A
hover hardly misses that, and in fast flight it is most of the power. It takes the propeller's own curves, or a
stand in a wind tunnel, and nothing on this page has them.

Nor is the download of step 4 in this step or the last. It was solved for a hover, where the air goes straight down onto the arms. In
a stream it goes past them, by how much nobody has asked. Taken as 8 % all the same, each thrust in the table is larger by as much.

================
Where to go next
================

* :ref:`cfd-around` -- what a ``disk:`` states, and everything a flow around an object measures.
* :doc:`glider` -- the same air, holding something up without a motor.
