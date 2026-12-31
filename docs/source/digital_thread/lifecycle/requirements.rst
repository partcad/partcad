Requirements
############

A requirement is what the object was asked to be, written from the point of view
of whoever asked for it and before anybody designs anything. It is the first
link of the thread and the one everything else is held to: the design is judged
against it, the analyses and simulations are evidence for it, and validation is
the question whether it is met.

What PartCAD captures
=====================

A part, an assembly, a scene, a sketch or a software object may declare a
``requirements:`` section, and so may a package, of everything in it.
:ref:`requirements` describes it in full; in short, it has two halves, which are
checked two ways:

.. code-block:: yaml

  parts:
    bracket:
      requirements:
        features:                       # a name and a sentence each
          mounting: Four M3 clearance holes on a 40 mm square, reachable from the top
          shelf-load:                   # and, of behaviour, when it has to hold
            desc: Holds a 2 kg shelf at its free end without visible bending
            conditions:
              kind: fea                 # the kind of scenario that can show it
              fix: wall
              load: {shelf: ">=20 N"}   # at least this much on that interface
            expect: peak_displacement <= 1   # what has to be measured then
        parameters:                     # declared, used, and in range
          width:
            desc: Bought in widths from 30 to 90 mm
            type: float
            min: "<=30"                 # it has to reach down to 30 mm
            max: ">=90"                 # and up to 90 mm
          finish:
            enum: [plain, oak]
        ports:                          # measured
          top: [null, [0, 0, -1], null] # faces down, anywhere
        interfaces:
          m3-thru: null                 # implemented, anywhere
        physics:
          mass: "<0.05"                 # kg
          dimensions: ["%width%", null, "<=5"]  # mm: as wide as it is asked to be
        price:
          USD: "<=12"                   # what buying one may cost
      fea:
        loaded:
          feature: shelf-load             # the feature this scenario demonstrates
          ...

``features``
  What the object has to have or do, in the words of whoever asked. A feature
  that is only a sentence is one no program can measure: it is judged from
  evidence -- a scenario that names it, a view in which it can be seen, a line
  of the bill of materials -- by a person or by the ``/pc:qual-test`` agent skill.

  A feature about how the object *behaves* can also say **when** it has to hold,
  with ``conditions:``, and **what has to be measured then**, with ``expect:``.
  PartCAD then gives the verdict itself: the feature is met when a scenario
  *ensures* it. See :ref:`requirements-ensured`.

``parameters``
  What the person who asked will set: a parameter the object has to declare in
  its ``parameters:``, and that its design has to *use*. A parameter nothing
  reads is a knob that turns nothing -- a width a customer was promised they could
  set, handed to a script that never looks at it -- so it fails as "not used",
  naming the script that never reads it. PartCAD finds out without building
  anything: the script of a CadQuery, build123d or SDF part or sketch reads it
  where it names it other than to assign it, an OpenSCAD model the same way, an
  ASSY file or another template where it names ``param_<name>``, and any object
  where a ``%...%`` expression in its declaration is worked out from it. A
  parameter the object's type gives it (``color``, ``material``, ``tolerance``,
  an assembly's ``exploded``) is one PartCAD acts on itself, and is used. An
  object made by nothing PartCAD reads -- a STEP file, a mesh -- cannot be asked,
  and the requirement fails as "not known".

  An entry may also say what the declaration has to be: its ``type``, its
  ``min`` and ``max``, its ``default``, its ``enum``, each a value as above
  (``min: "<=30"`` -- its range has to reach down to 30) or a constant it has to equal.
  It is the declaration that is checked, whatever the object is built with: an
  instance (``bracket;width=20``), an ``enrich`` or the user's own override of a
  parameter gives it another value, and leaves what it defaults to as declared.
  A ``desc`` says what the parameter is for, and is shown beside it. ``null``
  is "declared and used", and nothing more.

``ports``, ``interfaces`` and ``physics``
  What PartCAD can measure: a port that has to be there and face a given way,
  an interface that has to be implemented and where, a physical property that
  has to have a value -- its overall ``dimensions`` among them, the size of its
  bounding box. Any part of each may be ``null`` -- no requirement -- and
  a value may be a constant, a comparison (``>0``, ``<=1``, ``!0``) or several
  of them. ``pc qual test`` checks every one of them, every time.

``price``
  What buying one may cost, keyed by the currency it is in (``USD: "<=12"``):
  the total of its supply quote in that currency, each thing ordered to make
  it from the cheapest supplier selling it in that currency. PartCAD has no
  exchange rate, so the currencies named are alternatives, and each one it can
  be bought in holds it to its price.

Constraints
  Any of those values may be written with ``%...%`` expressions over the
  object's parameters -- ``mass: "<=%width * 0.0005%"``, ``dimensions:
  ["%width%", null, null]`` -- and is then worked out for each instance that is
  checked, from what that instance is built with. A parameter's ``value`` is
  how one parameter is held to the others: ``lip: {value: "<=%width / 4%"}``.
  See :ref:`requirements-constraints`.

``has_color``, ``has_material``, ``has_finish`` and ``has_weight``
  Whether the object is specified: every face in a colour and in a finish, every
  solid in a material -- each a CMF declaration that claims it can be had -- and
  a mass PartCAD knows. Each is ``true`` or ``false``, and of an assembly, of
  every part in it. They are opt-in: nothing is held to them but an object that
  declares them. A part that is bought may declare them as any other may, which
  is how the maintainer of a package of a vendor's parts can make sure each says
  what it is made of.

``has_dependencies`` and ``has_private_dependencies``
  Whether the object is built from anything outside its own package -- and, for
  the second, from anything outside ``//pub``, the public index -- followed
  through everything it is made of. ``has_private_dependencies: false`` is how an
  object that is going to be published says that everything it needs is
  published too.

A scenario of any analysis -- ``multibody:``, ``fea:``, ``cfd:`` and the rest -- names
the feature it demonstrates with ``feature:``, which is how a run becomes evidence
for a requirement rather than a test that happens to exist. So does a check a
plugin supplies, under ``qual: basic:``, ``topology:`` or ``other:``.

.. _requirements-ensured:

Features a scenario ensures
===========================

"Holds a 2 kg shelf" is a claim about a situation: this much weight, there, with
that face held. A feature that says so can be checked rather than judged:

.. code-block:: yaml

  parts:
    bracket:
      requirements:
        features:
          shelf-load:
            desc: Holds a 2 kg shelf at its free end without visible bending
            conditions:
              kind: fea
              fix: wall
              load: {shelf: ">=20 N"}
            expect: peak_displacement <= 1
      fea:
        loaded:
          feature: shelf-load
          fix: wall
          load: {shelf: 50 N}
          validation: safety_factor >= 2

``conditions:`` is written the way the scenarios of that kind are, under the same
names, with a :ref:`required value <requirements-constraints>` -- a constant, a
comparison, a ``%...%`` over the object's parameters -- where a scenario has the
value itself:

.. list-table::
  :header-rows: 1
  :widths: 20 80

  * - ``kind:``
    - What can be required of the scenario
  * - ``fea``
    - ``fix``, ``load``, ``gravity``
  * - ``dynamic``
    - ``fix``
  * - ``thermal``
    - ``temperature``, ``heat``, ``convection``
  * - ``cfd``
    - ``fix``, ``load``, ``outlet``, ``domain``, ``scene``, ``medium``, ``stream``,
      ``ground``, ``disk``
  * - ``multibody``
    - ``scene``, ``gravity``, ``medium``, ``duration``

``kind:`` may be left out, and then a scenario of any kind asked under the rest will
do. A value takes the units a scenario's does: ``">=20 N"``, and a bare
number under ``load:`` is a mass in kilograms, as it is there. ``gravity:`` is a vector, any part of
it ``null``, or one value its size is held to. ``medium:`` is the name of a
material, or a mapping of that ``material`` and of the ``velocity`` it has to go
at, in m/s, written as a gravity is, and of its ``profile`` over the ground:
``medium: {profile: {roughness: "<=50"}}`` asks for a wind over open country or smoother.

A ``stream:`` is held by its ``speed`` (m/s), its ``yaw`` and its ``pitch`` (degrees). A
scenario that sweeps one meets ``">=20"`` when every point of it does, and a list,
``[0, 90, 180]``, when each of those is among its points.

``expect:`` is a :ref:`validation <cae-validation>`: Python over what the scenario
measured, or a list or a mapping of several, all of which have to hold.

A scenario **ensures** the feature when all of this is so:

1. it names the feature, with ``feature:``;
2. it is of the kind the feature names;
3. it is asked under everything the feature states;
4. it runs, and passes its own ``validation:``;
5. the feature's ``expect:`` holds over what it measured.

One such scenario is enough, and several may name the same feature. The
scenario's own ``validation:`` and the feature's ``expect:`` are separate on
purpose, and one may repeat the other: ``expect:`` is what was asked for, and
``validation:`` what the design claims, which may well be stricter.

Where none does, the check says why of each that names it: "no scenario names
it", or "the Static FEA scenario 'loaded' names it, and its 'load: shelf' is 10 N,
where >=20 N is required". A scenario that was asked and did not run -- its solver is not installed,
its plugin is not there, it crashed -- does not ensure the feature either, and the check says what
stopped it. The one excuse is the one that scenario's own check has: its implementation runs in a
container, or on a GPU, and this machine has nothing to run that with. The feature is then "not
known", and the ``requirements`` check is skipped with a warning rather than passed.

What a scenario leaves out counts as what it comes to where PartCAD can know it: a simulation with
no ``duration:`` runs for as long as its engine says, and a scene with no ``medium:`` is a vacuum.
The gravity of a scene that states none is the engine's own, and few engines declare it, so state
it -- on the scene or in ``params:`` -- where a feature is held to one.

A required value may also be a list, ``duration: [5, 10]``, where a scenario can be asked at several
values: each of those listed has to be among them. That is not ``"5,10"``, which is one or the other.

**State conditions only where somebody gave them.** A sentence about looks, or
about which screws it takes, has none, and stays a sentence: it is not failed for
having no scenario, and is left to a reader as it always was.

Writing requirements first
==========================

Requirements written after the design describe the design, and then everything
meets them. They are worth having when they are written first, from the
description, in its own terms -- "four M3 holes on a 40 mm square" rather than
"the holes in sketch 3". The ``/pc:des-part-gen`` and ``/pc:des-assy-gen`` agent
skills do exactly that before they model anything; written by hand, the same
order holds.

Keep to what was asked for. A requirement the design imposes on itself -- a
stock size, a tool -- belongs to manufacturing, not here.

.. _requirements-by-kind:

What each kind may require
--------------------------

Not every requirement means something of every kind of object, and a kind is
offered only what does:

.. list-table::
   :header-rows: 1
   :widths: 34 11 11 11 11 11 11

   * - Requirement
     - part
     - assembly
     - scene
     - sketch
     - software
     - package
   * - ``features``
     - yes
     - yes
     - yes
     - yes
     - yes
     - yes
   * - ``parameters``
     - yes
     - yes
     - yes
     - yes
     -
     -
   * - ``ports``, ``interfaces``
     - yes
     - yes
     - yes
     - yes
     -
     -
   * - ``physics``
     - every property
     - every property
     - every property
     - ``dimensions``
     -
     -
   * - ``match``
     - yes
     - yes
     -
     -
     -
     -
   * - ``price``
     - yes
     - yes
     - yes
     -
     -
     -
   * - ``has_color``, ``has_material``, ``has_finish``, ``has_weight``
     - yes
     - yes
     -
     -
     -
     - yes
   * - ``has_dependencies``, ``has_private_dependencies``
     - yes
     - yes
     - yes
     - yes
     -
     - yes

A scene has no volume and no mass to match and is not made of anything. A sketch
is not bought either, and its one physical property is its size, which PartCAD
measures: its tab calls the list **Size**, and asks for the X and the Y of its
plane. Software is a file, so a feature, in words, is all that is true of one. A
package's are said of every part it declares.

The table is PartCAD's (``partcad.requirements.REQUIRED_OF``): ``pc req add``
refuses what a kind may not require, saying why, and the Requirements tab leaves
it out. It says what is *offered*. A section a kind cannot hold that is already
written in a ``partcad.yaml`` is still read, and still fails with its reason
when it is checked -- a requirement that vanished would be one nobody is held
to.

In the UI
=========

Every part, assembly, scene and sketch has a **Requirements** tab in front of all
the others, always enabled -- an object that requires nothing yet is where its
first requirement is added -- though what is opened when an object is shown is
still Design. It is the one tab with no strip of its own -- there is nothing to
divide it into, because a requirement is one thing either met or not.

A software object has one too, and nothing in front of it to open on instead: it
has no design, so it opens on **Requirements**, unless the tab last opened was
**Operations**. Its tab has the one list, **Features**.

.. _requirements-described:

The tab opens with what the object is, above what it is required to be:

- **Description** -- the object's ``desc:``. **Edit** turns it into a field,
  with **Save** (Ctrl+Enter) and **Cancel** (Escape).
- **Images** -- the object's ``images:``, the drawings, photos and sketches it
  was modeled from, as thumbnails. A click opens one; the **×** under it takes
  it out of the list and leaves the file where it is; and **Attach** picks a
  file, or takes one dropped on it. An image that is already a file of the
  package is added by its path. One from anywhere else is copied into the
  package's ``images/`` directory first -- under its own name, or with a number
  after it where that name is taken by another file. Software has no
  ``images:``, and neither has a package.

Both are written into the declaration the way a requirement is -- the comments
of ``partcad.yaml`` are kept -- and both are read-only, saying why when you
point at them, wherever the object's requirements are: for an alias, and in a
``partcad.yaml`` that is a template.

A package selected in the Package Explorer has one too, for its own
requirements, which apply to every object it contains -- and the tab says so
first, above whatever the package requires: "Package requirements apply to all
objects contained in the package." What is opened when a package is shown is its
**Contents** (see :doc:`/digital_thread/lifecycle/operations`), unless the tab
last opened was **Operations**.

It lists the features first, in a table. Each feature carries its description and a banner per thing that
validates it: one for every simulation that names it with ``feature:``, one for
every analysis scenario that does (**FEA: loaded**), one for every plugin's check
that does, and **Needs review**, since a
sentence is for an agent or a person to judge and for no program to measure: the
button beside it copies what to tell an agent (``/pc-qual-test`` and the object). A
banner of a scenario opens the tab that scenario is judged on.

Then comes what PartCAD measures, in one table: every parameter, port, interface, physical property,
similarity to another object, price and yes-or-no fact required, each with a green
or a red mark from the same check ``pc qual test`` runs. How many are not met is
said over the lists and, once they are checked, on the tab itself, and **Show only
unmet** leaves out the rest.

A feature that states its conditions has them listed under its sentence, and a
verdict in the place of **Needs review**: **ensured by loaded** in green, or
**not ensured** in red with the reason beside it. Opening the tab says first
everything that is known without running anything, and then runs the scenarios
such features need, one feature after another, each verdict appearing as it is
reached. A scenario whose solver or engine declares that it takes long
(``timeout:``) is not run for the tab being opened: the feature says **not run
yet**, with a **Run** button beside it.

.. image:: /images/dt-requirements.png
  :width: 100%
  :align: center
  :alt: The Requirements tab: the features, one of them with its conditions and the scenario that ensures it, and the measured requirements with their marks

Every requirement can be changed there. Every list the kind of object may hold
(see :ref:`requirements-by-kind`) -- **Features**,
**Parameters**, **Ports**, **Interfaces**, **Physics**, **Similar to** (``match:``), **Price**,
**Must specify** (``has_material:`` and the like) -- is there whether anything is in it or
not, with an **Add** button, and each row has a pencil that edits it and a bin that
removes it. An object that requires nothing yet says "No requirements defined yet."
over the lists. A form opens where it was asked for, in the list or under the
row: Enter saves it (Ctrl+Enter in a text of several lines), Escape closes it, and
what is wrong with it is said beside the field. Once a change is made the tab says
what it was, with an **Undo** that puts it back.

The changes are ``pc req
add`` and ``pc req remove``, by the same daemon methods, so the tab writes
exactly what the command line would and refuses what it would refuse, in the
same words. A field is typed as a value on the command line is: ``5`` is the
number, ``>5`` the comparison, with no YAML quoting. Parameters, interfaces, objects
and sketches there are already are suggested as they are typed. When a feature has to
hold is asked for a condition at a time: the kind of scenario, the
condition, the interface it is on and what it has to be. Removing a feature that a
simulation or an analysis scenario names asks first, and then takes it out of
those as well, which the tab cannot undo. An object whose requirements are not its own to change -- an
alias, whose requirements are its source's, or one in a templated
``partcad.yaml`` -- says why, and offers no buttons.

``pc ide view`` has a flag per tab of the five groups and none for this one.

On the command line
===================

- ``pc req list`` prints the section as YAML, and ``pc req add`` and ``pc req
  remove`` change it one requirement at a time, from options alone or from YAML
  on standard input (see :ref:`pc-req`)::

    pc req add feature bracket shelf-load "Holds a 2 kg shelf" --condition kind=fea \
      --condition 'load.shelf=>=20 N' --expect 'peak_displacement <= 1'
    pc req add physics bracket mass --value '<0.05'
    pc req add param bracket width --type float --min '<=30' --max '>=90'
    pc req add has bracket private_dependencies --not
    pc req list bracket

- ``pc req test`` -- ``pc qual test --basic --filter requirements`` -- runs the
  ``requirements`` check alone, and ``pc qual test`` runs it with all the others
  (see :ref:`test-requirements`); run over a whole package, it checks the
  package's own requirements as well:
  every measured requirement and every feature that states conditions -- asking
  the check of each scenario that names it, which runs it where it has no verdict
  on it yet -- with what was
  found instead of each one not met --
  a parameter not declared, declared otherwise, or never read by the script. A
  value PartCAD cannot find out -- a mass with no density to work it out from --
  fails as "not known" rather than passing.
- ``pc cae multibody`` runs an object's simulations, including those that name a feature.
- ``/pc:qual-test`` gathers the rest of the evidence -- renders from every angle
  that matters, the bill of materials and the assembly instructions -- and gives
  each requirement a verdict. See :doc:`/digital_thread/lifecycle/qualification`.

``pc info`` prints the section as it is read, which is how to see what a template
or an :ref:`enrich <part-types>` left behind. ``pc lint`` reports a ``requirements:``
that is malformed before anything is built.

Agent skills
============

The requirements are the requirements *for* the design, not a record of it, and no skill changes one it did
not introduce itself (see :ref:`skills-requirements`). The generating skills add what a description asks for
beside whatever an object already requires; every other requirement -- a person's, or one written in an
earlier task -- is left as it is written, and a design that does not meet it is reported, never re-required.

``/pc:des-part-gen`` and ``/pc:des-assy-gen``
  Write the ``requirements:`` down first, from the description and in its own
  terms, and only then model anything. This is the order that makes requirements
  worth having, and it is the reason to generate from a description rather than
  to describe what was generated.

``/pc:req-add``
  Writes the requirements of an object that already exists, in terms of what it
  is for rather than how it is modelled now, and only those you agree to. It asks
  under which conditions a feature about behaviour has to hold, and makes none up.

``/pc:qual-test``
  Gives every requirement a verdict -- met, not met, or "cannot tell" -- and
  names the evidence for each. It is the only one of the skills that judges the
  features that are sentences, because a sentence is what an agent or a person can
  read and a program cannot measure; of one that states conditions it reports
  PartCAD's own verdict.
