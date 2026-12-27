#####################
A delivery van's drag
#####################

What does the air hold a delivery van back with on the motorway, and is it worth bringing its roof down at the rear? This
tutorial gets two numbers for that question and then does the harder half of the work, which is to find out whether the two
are different. They are not, as far as this mesh can tell, and the tutorial ends that step with a finding and not with a
better van. It then asks what a crosswind does, where the numbers are large enough to be believed.

It goes on from :doc:`garden_chair`, which explains a flow around an object, its world and a sweep of the wind. The package is
``examples/drag_van`` in PartCAD's repository; this page shows what is new in it.

.. contents:: Steps
  :local:
  :depth: 1

================
Before you start
================

You need what :doc:`garden_chair` needs, **OpenFOAM included**, and time: a solve on this page took this machine an hour or
more. Step 2 takes seconds and needs none of it.

.. note::

  The OpenFOAM package in the public index does not solve a flow around something yet. The part that does is on the
  branch ``claude/analysis-framework`` of ``partcad/partcad-cae-openfoam``. Until it is released, take it as a dependency
  of your own, and name it where this page names ``//pub/feature/cae/openfoam:cfd``:

  .. code-block:: yaml

    dependencies:
      openfoam:
        type: git
        url: https://github.com/partcad/partcad-cae-openfoam.git
        track: claude/analysis-framework

==========
1. The van
==========

The body is one extruded outline with the corners at the front rounded, 5.3 m long, on four wheels that stand on ``z = 0``. How
far the roof has come down at its rear edge is a parameter of the assembly, ``roof_drop``: 200 mm as the van is drawn, and 0
for a roof that is level to its end.

.. literalinclude:: ../../../examples/drag_van/van.assy
  :language: yaml+jinja

.. image:: ../images/tutorial-van-01-look.png
  :alt: The van on its CFD tab, a row for each side the air comes from
  :align: center

A solid of this shape weighs nothing like a van, so the body states what it weighs and where its centre of mass is instead of
a material, and the wheels likewise:

.. literalinclude:: ../../../examples/drag_van/partcad.yaml
  :language: yaml
  :start-at: # An empty van's
  :end-before: wheel:
  :dedent: 6

Its nose is at ``x = 0`` and faces -X. A stream with no ``yaw`` goes along +X, so it meets the van head on.

====================
2. A look in seconds
====================

Ask the screening first, from ahead and from up to 30 degrees off the nose:

.. literalinclude:: ../../../examples/drag_van/partcad.yaml
  :language: yaml
  :start-at: first-look:
  :end-before: motorway:
  :dedent: 6

.. code-block:: shell

  pc --no-ansi cae cfd -a -f first-look :van
  pc --no-ansi cae cfd -a -f first-look -p roof_drop=0 :van

From ahead it says 2112 N with the roof brought down, and 2114 N with the roof level. That is no result, and could not have been one.
``bluff`` pushes each face the air meets with a coefficient of flat plates, and it does not work out what the air does once it
is past. The two vans have the same front. All of what the lowered roof is for happens behind it.

So this question needs the flow solved, whatever it costs. The one after it, about the crosswind, may not.

=============================
3. At speed, on a moving road
=============================

.. literalinclude:: ../../../examples/drag_van/partcad.yaml
  :language: yaml
  :start-at: motorway:
  :end-before: crosswind:
  :dedent: 6

Two things are new.

``ground: moving``. In still air it is the van that moves, and the road goes by under it at the speed the air does. A road that
stood still would have a layer of slow air on it, and the van would stand in that. The screening does not know the
difference, and PartCAD does not let it guess: asked this scenario, it is refused.

.. code-block:: text

  'cfd: motorway:' states 'ground: moving', and //pub/feature/cae/screening:bluff does not read it (its 'reads:' lists
  'domain.around', 'profile', 'sweep'): it would answer as if the floor stood still.

``reference:`` is what the coefficients and moments are made with. Here it moves the point the moments are taken about to the road
under the front axle, which step 5 makes use of.

.. code-block:: shell

  pc --no-ansi cae cfd -a -f motorway :van

.. list-table::
  :header-rows: 1
  :widths: 40 30 30

  * - ``roof_drop``
    - 200 mm
    - 0
  * - ``drag``, N
    - 1273
    - 1333
  * - ``cd``
    - 0.54
    - 0.57
  * - ``drag_area``, m²
    - 2.23
    - 2.33

The air holds the van back with 1273 N, three fifths of what the screening had, and at 30.6 m/s that is 39 kW. (The finer mesh of
the next step has the drag 8 % lower, and so the power too: about 36 kW.) ``drag_area`` is
the number to keep: times half the air's density and the square of a speed it is the drag at that speed, so at 90 km/h it is 850 N.

=====================================
4. Is that a difference, or the mesh?
=====================================

Lowering the roof saves 60 N, a twentieth. Before anybody builds that roof, read what the two runs say of themselves:

.. code-block:: text

  roof_drop=200  The answer depends on the mesh: a mesh twice as coarse gives a force 27 % from this one's, with 10 %
                 allowed. Refine it ('mesh_size') until it stops moving
  roof_drop=0    The answer depends on the mesh: a mesh twice as coarse gives a force 14 % from this one's, with 10 %
                 allowed. Refine it ('mesh_size') until it stops moving
  roof_drop=0    The force did not settle: over the last 475 iterations its mean still moved by 0.9 % of it, with 5.0 %
                 allowed, and it swung by 12.3 % about that, with 10.0 % allowed.

Each solve is done twice, the second time over cells twice as large, and that is what these compare. Halving the cells moved the one
drag by 27 % and the other by 14 %. The two vans are 5 % apart. A difference six times smaller than the error of what it
is the difference of is not a result, and it does not become one because it has the sign you hoped for. That is why these
are findings, and why both scenarios **fail** although neither has a ``validation:``.

What would settle it is a finer mesh, and then a finer one still, until halving the cells moves the drag by clearly less than the
two roofs do. We tried one step of it, for the lowered roof: ``-I mesh_size=0.009``. The cells at the van are 33 mm then rather
than 66, since they come in halves, and there are 3.2 million of them rather than 466 thousand:

.. list-table::
  :header-rows: 1
  :widths: 40 30 30

  * - ``roof_drop=200``
    - ``mesh_size: 0.0125``
    - ``mesh_size=0.009``
  * - ``drag``, N
    - 1273
    - 1171
  * - A mesh twice as coarse gives
    - 27 % from it
    - 8.8 % from it
  * - It took
    - an hour
    - nearly seven

The force has settled, and 8.8 % is under the 10 % allowed, so this run has nothing to find fault with, and what the van's drag is
can be read off it, to a tenth or so. **It still cannot say whether the lower roof helps.** Halving the cells took 102 N off the
drag, and the roof is about 60. So we stopped there: the level roof would have been another seven hours, for a difference that is
smaller than what the mesh is still worth. On a machine with more cores and days to spare, halving the cells once more, for both
roofs, is the next thing to do. Asking for a wider allowance on the first mesh instead (``-I mesh_sensitivity=0.3``) would turn the
scenario green and tell you nothing. No finding means that the answer is as good as you asked for, and not that it is good enough
for the next question.

.. note::

  Those 1171 N did not come out of one ``pc cae cfd``. The solve was 887 iterations into its 1000 when the ``timeout:`` it had
  then ran out, and was :ref:`stopped with it <timeout-lost>`. It was finished by hand, outside PartCAD, from the files it had
  written at iteration 875. Yours starts at the beginning. The package now allows it 20 hours; if your machine
  may need more, put ``PC_DAEMON_IDLE_TIMEOUT=0`` before the command, and it is waited for as long as it takes.

=================================
5. What the air takes off an axle
=================================

``lift`` says the air lifts the van with the lowered roof by 90 N, and presses the one with the level roof down with 135 N. Either is nothing: the
van weighs 19 kN. Where it lifts is another matter, and the
moment knows. It is taken about the road under the front axle, so whatever turns the van about that point is held by the
rear axle, 3.3 m behind it:

.. math::

  L_\text{rear} = -\frac{M_y}{3.3\ \text{m}}, \qquad L_\text{front} = L - L_\text{rear}

.. list-table::
  :header-rows: 1
  :widths: 40 30 30

  * - ``roof_drop``
    - 200 mm
    - 0
  * - ``moment``, about Y, N·m
    - -1073
    - -551
  * - lifted at the rear axle, N
    - 325
    - 167
  * - lifted at the front axle, N
    - -235
    - -302

The lowered roof takes about 160 N more off the rear axle. The air speeds up over the slope and pulls on it, which is how the back of a wing works. Out of
the 8 kN that stand on that axle it hardly matters here. And the same caution holds: what the coarser mesh
was compared by is the drag, and nobody has said how far off the moment is.

==============
6. A crosswind
==============

A van that does 110 km/h in a crosswind meets air that comes from the side by the angle between the two: 20 degrees is a crosswind of 40 km/h, near
enough. The scenario holds the air at 110 km/h and turns it:

.. literalinclude:: ../../../examples/drag_van/partcad.yaml
  :language: yaml
  :start-at: crosswind:
  :end-before: render:
  :dedent: 6

An agent writes a scenario like this one with ``/pc:cae-add van can a crosswind turn it over at 110 km/h``: it asks for the road, the
speed and the angles, and for what counts as a no.

The margins come from the wheels, as they did from a chair's feet: what stands on ``z = 0`` is what the van can tip over and what it slides
on. A road of concrete is named under it, with a friction somebody looked up, and so is the rubber. The scene cannot say that a
wheel *rolls*: ``sliding_margin`` is of a van with its brakes on.

.. code-block:: shell

  pc --no-ansi cae cfd -a -f crosswind :van

.. list-table::
  :header-rows: 1
  :widths: 40 20 20 20

  * - The air comes from
    - 10°
    - 20°
    - 30°
  * - ``side``, N: screening
    - 758
    - 1413
    - 1894
  * - ``side``, N: OpenFOAM
    - 1658
    - 2800
    - 3494
  * - ``lift``, N: OpenFOAM
    - 178
    - 458
    - 1039
  * - ``tipping_margin``: screening
    - 13.7
    - 7.0
    - 4.8
  * - ``tipping_margin``: OpenFOAM
    - 8.0
    - 4.3
    - 2.9
  * - ``sliding_margin``: screening
    - 6.7
    - 5.3
    - 4.3
  * - ``sliding_margin``: OpenFOAM
    - 6.6
    - 4.1
    - 3.1

The air pushes the van sideways with twice what the screening had, and at 30 degrees lifts a twentieth of its weight besides. The smallest margin
is 2.9, where the screening had 4.8. Both are over the 2 that was asked for: 110 km/h of air from 30 degrees neither tips this van over nor
pushes it off its lane, and ``tipping_speed`` says that the first would take 187 km/h.

At 10 degrees the run has the same finding as before: a mesh twice as coarse moves the force by 12 %. So this scenario fails too, and
this time it is easier to live with. The margin there is 8 where 2 was asked for, and 12 % of a force does not make the one into the
other. In step 4 the question was about a twentieth of the drag, and 14 % was far too much. How good an answer has to be depends on
what is asked of it, and that is the one thing no solver knows. Whether to refine the mesh or to allow what it has (``-I
mesh_sensitivity=0.15``) is yours to decide, and if you allow it, to write down why.

================
Where to go next
================

* :ref:`cfd-around` -- everything a flow around an object may state, and everything it measures.
* :doc:`carport` -- where the quick answer leaves out the one thing that matters.
* ``examples/feature_cae_flow`` in PartCAD's repository -- the same solver on the Ahmed body, a car reduced to what its drag
  comes from, whose drag has been measured, and what each mesh said of it.
