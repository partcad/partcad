####################
A carport in a storm
####################

A roof on four posts is not pushed over by the wind. It is lifted. This tutorial asks a carport the two questions a storm
asks it: does it stay on the ground, and do its posts hold what the roof pulls on them with. You will see a quick answer
pass because it left the question out, have the flow solved for the real one, hold that to what a wind code says of such a roof,
hand what the storm does to one post to a stress analysis, and end at the sign beside the drive, whose trouble is not a force at all but a
frequency.

It goes on from :doc:`garden_chair`, which explains a flow around an object, its world, a sweep of the wind and a
requirement that states its conditions. The package is ``examples/wind_carport`` in PartCAD's repository; this page shows
what is new in it.

.. contents:: Steps
  :local:
  :depth: 1

================
Before you start
================

You need what :doc:`garden_chair` needs, **OpenFOAM included**: this one cannot be answered without it. `CalculiX
<http://www.calculix.de/>`_ (``ccx``) runs step 6, and `Elmer <https://www.elmerfem.org/>`_ step 7, unless PartCAD runs
them in a container.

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

==============
1. The carport
==============

Four square steel tubes, with a plate welded on either end, carry a roof of 5 by 3 m. It is a sandwich panel, 120 mm deep
and 12 kg to the square metre, and it falls 5 degrees towards +X so that the rain runs off. Each post is bolted to a block
of concrete, 500 by 500 by 400 mm:

.. literalinclude:: ../../../examples/wind_carport/carport.assy
  :language: yaml+jinja

.. image:: ../images/tutorial-carport-01-look.png
  :alt: The carport on its CFD tab, with the first look passed
  :align: center

===================
2. A look that lies
===================

The storm is the strongest that is still Beaufort 10, 28.4 m/s, from five sides; the carport is the same left and right, so
the other three would repeat them. It is the wind of the open country, 10 m up. Down where the roof is there is less of it, and
the scene says how much less, with a ``profile:``:

.. literalinclude:: ../../../examples/wind_carport/partcad.yaml
  :language: yaml
  :start-at: scenes:
  :end-before: parameters:

``roughness`` is the length a wind code gives for the ground it blows over, here grass with single trees. Under 2 m, by the
same code, the wind is held to what it is there. At the roof it goes at three quarters of the 28.4 m/s.

All of that is an average over ten minutes, and it is not the average that turns a carport over. **A gust pushes harder.** By how much is the code's
too, `EN 1991-1-4 <https://eurocodes.jrc.ec.europa.eu/>`_ in its expressions 4.7 and 4.8: 1 + 7 / ln(z / z0), which at 2.5 m over ground with a
roughness of 0.05 m is 2.79 times the average's pressure. What answers a flow here answers for a wind that does not change. But a force goes with
the pressure, and so a margin against the average is 2.79 times the one against its gusts. The gusts can therefore be in
the criterion: where a margin of 1 is just enough, 2.79 is.

Ask it of ``bluff``, which takes seconds:

.. literalinclude:: ../../../examples/wind_carport/partcad.yaml
  :language: yaml
  :start-at: first-look:
  :end-before: storm:
  :dedent: 6

It passes, and by a lot: the storm pushes with 0.5 to 0.9 kN, and the smallest ``tipping_margin`` is 15. Even without the blocks
(``-p footings=false``) it is 5.0, and passes.

Read the note under it: *Lift is not in it.* There is no ``lift`` in what it measured, and no ``liftoff_margin``. Had the
validation asked for one, the answer would have been that ``bluff`` did not measure it, and not that there is none. The
wind goes over this roof and under it, and what it does there is the whole question.

=========================
3. The same storm, solved
=========================

So the requirement asks for it by name, and names a scenario that has the flow solved:

.. literalinclude:: ../../../examples/wind_carport/partcad.yaml
  :language: yaml
  :start-at: requirements:
  :end-before: first-look:
  :dedent: 4

.. literalinclude:: ../../../examples/wind_carport/partcad.yaml
  :language: yaml
  :start-at: desc: The same storm, with the flow solved
  :end-before: render:
  :dedent: 8

``mesh_size`` is how big a cell may be at the object, as a fraction of its length: 0.02, and finer than
that where the roof and the posts are thin. ``timeout:`` says that this takes hours, so that whatever runs with
``--fast-only`` -- a commit hook, a CI job -- passes it over. It is also how long ``pc`` waits for each side, in seconds, and
a solve that takes longer :ref:`is stopped and lost <timeout-lost>`: 20 hours here, for what took five at the most.

Two hours for each side later, on a machine that had other things to do:

.. list-table::
  :header-rows: 1
  :widths: 30 14 14 14 14 14

  * - The wind from
    - 0°
    - 45°
    - 90°
    - 135°
    - 180°
  * - ``lift``, N
    - 925
    - 1344
    - 206
    - -418
    - -530
  * - ``liftoff_margin``
    - 13
    - 9.2
    - 60
    - never
    - never
  * - ``tipping_margin``
    - 6.9
    - 5.0
    - 10
    - 110
    - never

From under its high side, at 0 degrees, the wind lifts the carport, and at 45 degrees it lifts it most. From behind it presses the
roof down, and what is pressed down is hard to tip (PartCAD writes 1000 for *never*).
The carport weighs 12.4 kN, and by this it stands, gusts and all: 5.0 is over 2.79. Compare it with the quick answer's, which was 15.

It holds the criteria, and **the scenario fails all the same**, on all five sides and for one thing:

.. image:: ../images/tutorial-carport-02-storm.png
  :alt: The CFD tab: the storm from five sides, its two criteria green, and the scenario red for five findings
  :align: center

::

  The mesh is too coarse for the object: post-low-right, 10 mm thick has 0.6 cells across it, and 3 are the
  fewest that say anything of the flow there.

Read what it is about before you do anything about it. The 10 mm are the plates at the ends of the posts, and what the flow does round *them*
is not to be believed. Look at what that spoils: at 0 degrees the posts take nearly half of the ``drag``, and of the ``lift`` 4 N out of 925. Whether the roof stays down
does not turn on them. The other check, which solves each side on cells twice as big and compares, had nothing to say on any side: the
force moved by less than the tenth that is allowed. What would settle the finding is cells of 4 mm on every post, a quarter of what is there, and many
times as many of them. It is left red here, since it is true.

An engineer would do neither, and leave out of the flow what the flow does not turn on: a parameter of the carport that drops the plates, as ``footings``
drops the blocks. Then mind what else that changes, since the margins are worked out from the weight, and the eight plates are some 30 kg of it.

==========================
4. The same, on its plates
==========================

What are the blocks for? Leave them out and ask again. The carport is then 3.36 kN of steel and panel, standing on the plates under its
posts:

.. code-block:: shell

  pc --no-ansi cae cfd -f storm -p footings=false :carport

.. list-table::
  :header-rows: 1
  :widths: 30 14 14 14 14 14

  * - The wind from
    - 0°
    - 45°
    - 90°
    - 135°
    - 180°
  * - ``lift``, N
    - 797
    - 1201
    - 130
    - -586
    - -600
  * - ``liftoff_margin``
    - 4.2
    - 2.8
    - 26
    - never
    - never
  * - ``tipping_margin``
    - 2.3
    - 1.53
    - 3.6
    - never
    - never

**It goes over.** It would stand the average of the storm, by half as much again, and its gusts turn it over at a little more than half of
what they are: 1.53, where 2.79 is asked. They all but lift it off its four plates, too. That is what the blocks are for.

And the quick answer had said 5.0 here, three times too much, and had let it stand. With the chair of :doc:`garden_chair` its push was a sixth too small at the most. Why so much more?
``bluff`` pushes each face by itself, by how much of it the wind meets, and adds that up. A chair is mostly such faces. This roof lies all but
flat, and shows the wind an edge of 120 mm; so it is given a small push along the wind and nothing else. What the wind does is to go over it and under it at
different speeds, and that difference pulls on all of its 15 square metres: at 0 degrees the solved air pushes the roof along with 262 N and lifts it with 798. No sum over the faces the wind meets has that in
it. So take the quick answer for what stands in the wind's way, and never for what lies in it: a roof, a canopy, a panel.

======================
5. Hold it to the code
======================

So it stands on its blocks? Ask the code before you build it. It has a table for this very thing, a flat roof on posts that slopes to one
side (EN 1991-1-4, section 7.3, table 7.6 and figure 7.16):

* With a slope of 5 degrees and nothing under the roof, the wind lifts it with **0.7** times the pressure of the gust, over all of it, from
  whichever side it comes.
* With goods piled up under it that the wind cannot get past, with **1.4** times.
* That force is a quarter of the roof's length in from the edge the wind comes at.

At the height of this roof the gust's pressure is half of 1.25 kg/m³, times the square of 21.9 m/s, times 2.71: 813 N/m². (That is the factor of
step 2 again. The code takes it at the high edge of the roof, 2.97 m up, where a gust adds a little less than at the 2.5 m of the criterion.) On its
15 square metres:

.. list-table::
  :header-rows: 1
  :widths: 46 27 27

  * -
    - nothing under it
    - blocked
  * - lifted with, kN
    - 8.5
    - 17.1
  * - ... for the 12.4 kN it weighs, a margin of
    - 1.45
    - 0.73
  * - tipped about the blocks at the far end, a margin of
    - **0.96**
    - 0.48

By the code it goes over, blocks and all, and no factor of safety is in that yet. The solved flow, its gusts with it, lifts the carport with 3.7 kN
where the code has 8.5. The one is a steady wind, on one mesh, round one roof. The other is meant to cover every roof
of the kind, in every wind. Which is nearer to *this* carport nobody has measured, and only one of them is what a building
is held to. So **do not build this one**.

What would it take? The wind tips it about the outer edge of the blocks on the far side, 2.45 m from the middle, and lifts it 1.25 m from the middle on the
other: 3.7 m from that edge. For a margin of 1.5, which is this page's and not the code's, its weight has to be 1.5 × lift × 3.7 / 2.45:

.. list-table::
  :header-rows: 1
  :widths: 46 27 27

  * -
    - nothing under it
    - blocked
  * - weighs in all, kN
    - 19.4
    - 38.7
  * - each block, kg (now 230)
    - 408
    - 901
  * - as wide, if as high, mm (now 500)
    - 670
    - 990
  * - or each windward post held, kN
    - 1.8
    - 6.9

The last row is for anchors in place of heavier blocks, what each of the two posts the wind comes at is held down with. They go under the posts on both sides, since the wind comes from either. That is a size to begin with. It is the
wind along the slope, in one storm that was picked for this page, on ground that holds: what the wind is where it is to stand, what the ground holds, and what margin
the code wants of it, is for somebody who answers for it.

What was the flow good for, then? It showed that the quick answer had left out what matters, from which side the wind is worst, and what the blocks are
worth. Comparing is what such an answer is best at. It is no licence.

============================
6. What one post has to hold
============================

Whatever holds the carport down, its posts have to hold the roof. Do they? What the storm does to the roof is in the answer already: ``bodies`` has a force and a
moment for each member of the assembly. A stress analysis of one post needs that force as its load, and may ask for it by name
instead of having it copied:

.. literalinclude:: ../../../examples/wind_carport/partcad.yaml
  :language: yaml
  :start-at: in-the-storm:
  :end-before: roof:
  :dedent: 6

``from:`` names the scenario, ``of:`` whose it is, and ``at:`` which of its five sides: 45 degrees, the worst. ``take:`` is an
expression over what was measured there. PartCAD asks the flow first, which it already has, and puts the three numbers it
comes to in the load's place. When the roof changes, so does the load.

``in:`` is there because a force has a direction. The flow answers in the frame of the yard, and the post is analysed in its own; the
member that is named is where that is. An agent writes the scenario from ``/pc:cae-fea-from-sim carport storm post``, and asks you which of the
member's forces the post has, and where.

How the roof hands its load to four posts is **your** arithmetic, and nobody checks it. The lift is under one corner when the wind
comes at 45 degrees, and does not divide by four. By the roof's ``force`` and ``moment``, the post under that corner has two fifths of it, so the
example takes a half.

Two things are not in that load, and are yours to add where they matter. The roof's ``moment`` is not handed over: a post that is bolted to a stiff
roof is bent by it as well. Nor is what the roof weighs, some 440 N on each post, which pulls the other way and so is on the safe side here.

.. code-block:: shell

  pc --no-ansi cae fea :post

.. code-block:: text

  'load: post-head' is [114.864282 N, 87.1355562 N, 619.675613 N], from cfd/storm of :carport at yaw=45
  Peak von Mises stress 7.65 MPa, peak displacement 0.847 mm, over 15935 elements

.. image:: ../images/tutorial-carport-03-post.png
  :alt: The FEA tab of the post: held at its foot, pulled up and sideways at its head by what the storm does to the roof
  :align: center

A warning goes with it: what the load was taken from had found something wrong with its mesh, and *what is made of it is no better*. PartCAD does not
let a finding get lost on the way from one analysis to the next. Here it is the posts' plates again, and the load is the roof's.

Check such an answer against a beam. A tube of 120 by 120 by 4 mm that is held at one end and pulled sideways by 144 N at 2.485 m bends by 0.84 mm.
The first run of this page said 0.73, and that was the scenario's fault: CalculiX's package holds whatever is within ``port_radius`` of the port, by
default a twentieth of the part's length, and that was the lowest 124 mm of the tube as well as the plate. ``params:`` says less now.
The stress is the sharp corner's between the tube and its plate, and grows as the cells there get smaller: 7.0, 7.6 and 9.4 MPa on three meshes.
None of them is near the 117 that is asked for. Multiply the highest by 2.79 for the gusts, and it is 26. So the tube is strong enough for this storm by far, whichever of the
numbers above is right: it is the one thing on this page that the gusts do not change.

=====================
7. The sign beside it
=====================

The last thing in the yard is a sign on a mast, and what threatens it is not a force. Behind anything blunt the wind sheds vortices, to one
side and then to the other, and it does so at a rate of its own: about 0.2 times its speed over the thing's width. If that is
near the rate the mast swings at by itself, each vortex arrives in time to push the last swing further.

One number is the wind's. Any flow around an object has it, the quick one included:

.. code-block:: shell

  pc --no-ansi cae cfd :sign-mast

It says a ``strouhal_frequency`` of 6.65 Hz: the 600 mm of the sign, in the 20 m/s that the storm has at its height. The other is the
mast's, and is what a ``dynamic:`` analysis is for:

.. literalinclude:: ../../../examples/wind_carport/partcad.yaml
  :language: yaml
  :start-at: in-the-wind:
  :end-before: assemblies:
  :dedent: 6

.. code-block:: shell

  pc --no-ansi cae dynamic :sign-mast
  pc --no-ansi cae dynamic -p width=60 :sign-mast

.. list-table::
  :header-rows: 1
  :widths: 40 15 15 15 15

  * - Across the tube, mm
    - 60
    - 90
    - 100
    - 120
  * - ``first_frequency``, Hz
    - 4.6
    - 7.9
    - 9.1
    - 11.5
  * - at least 8.0
    - no
    - no
    - yes
    - yes

A tube of 60 mm carries the sign's weight with ease, and swings at 4.6 Hz, which a wind of 14 m/s on the sign sheds at: long before the storm. At 90 mm it is over the
storm's own rate and still too near it. The example takes 120.

Notice what the criterion is written with: a number, 6.65, copied by hand from the other scenario. A condition may be read ``from:`` another
scenario, and a criterion may not. Leave a comment that says where it came from, as the package does.

The factor of 0.2 is a rule of thumb for blunt things. Flat plates have been measured at half of that. So this keeps the sign clear of what the storm
sheds at by that rule, over the whole range up to the storm if it is over it, and is no proof that it never swings.

================
Where to go next
================

* :ref:`cfd-around` -- everything a flow around an object may state, and everything it measures.
* :doc:`delivery_van` -- when two answers differ by less than the mesh does.
* :doc:`printed_stand` -- a stress analysis from the beginning.
