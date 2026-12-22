Qualification
#############

.. toctree::
   :maxdepth: 2
   :hidden:

   qualification_tests.rst
   simulation.rst


Qualification is the question whether the object is what it was asked to be,
and whether every claim its declaration makes holds: that it builds, that it can
be made, that its parts do not overlap, that every feature to be made has a
tolerance, that it weighs what it has to, that it does what its simulations say.
It is asked last and asked again whenever anything changes, which is what makes
the rest of the thread trustworthy. (This phase used to be called Validation.)

Every question is a **qualification test**, and every test is of one of four
**subtypes**. What tells them apart is what they produce, and so how they are
shown:

``basic``
  A verdict and what was said about it, in words: it builds, it can be made or
  bought, its connections hold, its requirements are met. Most of the built-in
  tests.

``topology``
  A verdict and a *place on the object*: the volumes two parts share, the faces
  and edges of a part to be made that nothing tolerances, the faces and edges of
  a part that are badly made. What a finding is about is left behind as geometry,
  and shown on the object with everything else faded. Only ever *part* of the
  object: a finding that is the whole of it -- every face of a part that
  tolerances nothing -- points at nothing in particular, and is said in words
  instead, or left to the basic test whose finding it is.

``sim``
  The simulations the object declares, run: the object placed in a world, the
  world switched on, and a condition over the state before and after. Shown as
  the run itself -- the video, the pictures, and ``before`` and ``after``.

``other``
  A check of another tool's own, which a plugin supplies, in that tool's
  vocabulary: a power budget, a bus's bandwidth. Shown as the report the tool
  wrote.

The **built-in** tests are always applied, each to the objects it has something to
ask of -- a test that does not apply says why. A test a **plugin** supplies, and
every simulation, runs only where an object declares it. :doc:`/digital_thread/lifecycle/qualification_tests`
lists the built-in ones.

Declaring it
============

Everything an object says about how it is qualified is in one section of its
declaration, ``qual:``, one mapping per subtype:

.. code-block:: yaml

  parts:
    bracket:
      type: step
      path: bracket.step
      manufacturing:
        method: subtractive
        source: :stock
      qual:
        basic:
          cmf:                       # the parameters of a built-in test
            require: true
        topology:
          tolerance-surfaces:
            minArea: 1.0             # faces smaller than 1 mm^2 are not reported
        sim:
          stands:                    # a simulation (see the Simulation chapter)
            path: sim-mujoco:mujoco
            validation: after["bodies"]["bracket"]["pos"][2] > -1
        other:
          budgets:                   # a test a plugin supplies
            path: //pub/qual/lockwire:lockwire
            lockfile: rover.lockwire.yaml

Under ``basic:``, ``topology:`` and ``other:``, an entry named after a built-in
test is that test's **parameters** -- ``<object>.qual.basic.<test>.<param>: <value>``
-- and an entry that says ``path:`` is a test a **plugin** supplies, which must be
declared: ``path:`` names the plugin, and every other key is handed to it. Under
``sim:`` every entry is a simulation, whose ``path:`` names the simulation plugin.

The keys this section replaced -- ``simulate:`` (whose entries named their plugin
``simulation:``), and the ``interference:``, ``connectivity:`` and ``cmf:`` a few
built-in tests took their parameters from on the object -- are the old spellings.
They are still read, as what ``qual:`` would say where it says nothing itself, and
an object that has one is warned what to write instead. They go once the packages
of the index have moved to ``qual:``, which is the order PartCAD retires anything a
package says in (see :ref:`release-process`). (A package's own ``cmf: require:
true``, which says it for every object of the package, is not one of them.)

None of this is part of what the object *is*: editing ``qual:`` does not rebuild
the object, and what a test reads of it is in the hash of the test (see
:ref:`qualification-receipt`).

.. _qualification-plugins:

Qualification plugins
---------------------

A package supplies a test the way it supplies a simulator, in a ``qual:`` section
of its own ``partcad.yaml``:

.. code-block:: yaml

  qual:
    lockwire:
      desc: Lockwire's power, mass, bus and torque budgets
      url: https://lockwirerobotics.com/   # where to read about it; never handed to the script
      path: lockwire_qual.py         # the script
      subtype: other                 # basic, topology or other
      kinds: [assembly, part]        # what it can be asked of
      pythonRequirements: [lockwire]
      lockfile: lockwire.yaml        # a parameter, with its default

The script runs in a sandbox with what it declares it needs, is handed the
object -- its name, its package's directory, and the object itself as a file
when the plugin declares a ``format:`` -- and answers a verdict, findings, and,
by subtype, the geometry a topology finding is about or the report an ``other``
tool wrote. ``src/partcad/wrappers/wrapper_qual.py`` is the contract.
`partcad-qual-lockwire <https://github.com/partcad/partcad-qual-lockwire>`_ is
one, for `Lockwire <https://lockwirerobotics.com/>`_: a package of its own, imported
by URL, whose ``lockwire`` test is the one the examples on this page declare.

On the command line
===================

``pc qual test`` is the whole of this phase in one command. It takes an object,
or ``-P <package>`` for every object of a package and everything below it, and
runs every test that has something to ask of each one -- of every subtype, or of
the ones named:

.. code-block:: shell

  pc qual test :bracket                     # one object, every subtype
  pc qual test --topology :bracket          # the topology tests alone
  pc qual test --basic --other -P //...     # two subtypes, a tree of packages
  pc qual test --simulation :bracket        # its simulations
  pc qual test --fast-only -P //...         # leaving out what says it is slow
  pc --cache-bypass qual test :bracket      # asking again rather than reading the cache

An interface has no geometry for a test to look at, so qualifying one
(``pc qual test -i <interface>``, and every interface of a package a package's
run reaches) is building it: its ports and everything it inherits, implements
or mates with. That is the ``cad`` test's question, "Builds", and it is asked of
an interface when ``cad`` is: ``-f requirements`` (which is ``pc req test``) or
``--topology`` asks nothing of one. One that cannot be built fails with the
reason, like a test.

A package qualifies only if it loaded as it is declared. A declaration it
refused as it loaded -- a name another kind of object of the package has, a
parameter whose default its own bounds refuse -- or could not make, and a
mating its own ``mates:`` section asks for and cannot have, fail its run
whatever tests were asked, each saying why: nothing was asked of what is not
there.

The command exits non-zero when anything it ran did not pass, and its last line
names what did not: a package run as a whole by its name, an object by the test.
That is the verdict the tests answered, not whether an error was logged, so a
daemon that loaded the package for an earlier command still fails it.

``pc qual add`` declares a test, writing ``<object>.qual.<subtype>.<name>`` into
the object's package:

.. code-block:: shell

  pc qual add --other --path //pub/qual/lockwire:lockwire --set lockfile=rover.lockwire.yaml rover budgets
  pc qual add --topology --set minArea=1.0 bracket tolerance-surfaces

``pc qual test --simulation`` on its own runs the simulations and reports each run as it
went, with ``-f <name>`` for one of them, ``--json`` to print everything the simulator
reported, ``--plugin`` to run them with another simulator, and
``--before``/``--after``/``--video`` to save what a run produced. ``pc cae fea`` and
its siblings run the engineering
analyses, whose findings are basic tests of their own (see
:doc:`/digital_thread/lifecycle/analysis`).

Every verdict is cached under everything it depends on, so the command line, the
panel and CI give the same answer and an unchanged object costs a lookup.

.. _qualification-receipt:

The receipt
-----------

Every run leaves a **receipt** in each package of the workspace it qualified
anything of: ``partcad-qual.yaml`` beside its ``partcad.yaml``, a record of every
object the run asked anything of, what that object *is*, and the verdict of each
test on it. That is every qualification run, wherever it was asked from -- ``pc
qual test``, ``pc qual test --simulation``, the IDE's Requirements, Basic,
Topology, Other and Simulation tabs as they run, an AI agent's ``qual_test``. It is meant to be committed with the package, so that what a commit
holds and the verdicts on it travel together:

.. code-block:: yaml

  package: //bracket
  hash: 4b9e...                    # the package's own declaration
  verdict: failed
  objects:
    bracket:
      kind: part
      hash: 9f2c...
      dependencies:
        //pub/std/metric/m3:nut: 41ab...
      verdict: failed
      tests:
        cad: {verdict: passed, version: 1, hash: 77e0...}
        flatness: {verdict: passed, plugin: c1d8..., hash: 05fa...}
        manufacturability: {verdict: failed, version: 1, hash: 2b64...}
        tolerance-edges: {verdict: not-applicable, version: 1, hash: e913...}
      simulations:
        stands-up: {verdict: passed, plugin: 90ab..., hash: 6c2f...}

A verdict is about two things, and stands for as long as neither has changed: the
object, and the test. Each has a hash.

An object's ``hash`` is what it is made of, and nothing about where or when it
was looked at. It is the one hash an object has: ``pc ops hash`` prints it, and
PartCAD's cache is kept under it. It covers

* its declaration, less what people say about it (``desc``, ``docs``,
  ``comments``) and what is not the object itself (its ``qual:``, who sells it);
* the files it is built from, by their content, so a checkout with other line
  endings is no change;
* the Python that builds it, for an object a script does: the version and the
  packages, as the package's ``pythonVersion:`` and ``pythonRequirements:`` and
  the object's own come out together, and the versions of PartCAD's own code
  that takes part;
* how it is manufactured, its ``manufacturing:`` section; and
* the hash of everything it is made of -- the sketch a part is extruded from,
  the parts an assembly places, the stock a part is cut out of and the drawing
  it is cut along. The last two count by what they are, not by their names: the
  stock renamed is the same stock.

So the same files give the same hash on every machine, and changing a part moves
the hash of every assembly it is in, and of every part made from it.
``dependencies`` lists the hash of each object it uses, those among them and the
interfaces it implements, which says what moved when the object's own hash did.
So it does not list what the object is only drawn as (its ``visual:``) or
simulated in (its ``qual:``), which its hash does not cover either.
PartCAD's own ``//builtin`` packages are not dependencies.

A test's ``hash``, beside its verdict, is everything else that verdict turns on:
which test it is, the parameters the object's ``qual:`` gives it, what it reads
that is not the object itself -- the ``vendor:`` and ``sku:`` of a part that is
bought, the material a solver works from. ``version`` is that of a test PartCAD
has built in, which changes when a new release of PartCAD judges differently. A
test a :ref:`plugin <qualification-plugins>` supplies has ``plugin`` in its
place, the hash of the plugin: its declaration, its code and what it runs on. So
does a simulation, of the simulator. A test that cannot tell what it reads -- its
plugin is not there -- has no ``hash``, and its verdict stands for that run alone.

A verdict with ``provisional: true`` beside it turned on something else again,
which neither hash is of: an object that did not build, a solver or a network that
was not there, what a supplier quotes, a choice between building and buying. It is
what that run found, and a later one asks again rather than go by it.

A verdict is one of the five the UI shows: ``passed``, ``failed``, ``warned``,
``skipped`` or ``not-applicable``; an object that could not be made at all is
``not-made``. The file is sorted and holds no time and no machine, so a run that
finds nothing new leaves it exactly as it was. A new release of PartCAD may move
hashes in it: where the code that builds an object changed, or a test did.

``simulations`` is each simulation of the object's ``qual: sim:`` that ran on its
own -- ``pc qual test --simulation``, the Simulation tab -- by name: ``passed`` or
``failed`` by its ``validation:`` (a run that did not deliver is ``failed``), and
``skipped`` for one with no ``validation:`` to judge it by. The ``sim`` check, which
runs them all, is under ``tests`` like any other. A run with another plugin than
the simulation names (``--plugin``) is not recorded: it is not what the object
claims. A package's own ``requirements:`` are the package's ``requirements``
check, in a ``tests`` of its own beside its ``verdict``.

The IDE's Basic, Topology and Other tabs read the receipt back: a verdict that
still stands is shown instead of running its test again, on whichever machine it was
reached. The receipt holds verdicts and not what was said on the way to them, so a
test that failed on another machine is shown as failed, and says why once it is run
(see :ref:`qualification-in-the-ui`).

A run of one object, or of some tests (``-f``, ``--basic``, one of the IDE's
tabs, one simulation), rewrites only what it ran: the other objects keep their
entries, and an object keeps the verdicts of the tests and simulations not asked
-- unless its hash moved, which makes them verdicts on something else, or the
hash of the test did, which makes them answers to something else. The
package's own verdicts go once its hash moves, and once a run finds any object
of it moved or gone, since they are said of everything it declares. A run over a
whole package also drops the objects it no longer declares. Keys PartCAD did not
write are left where they are.

Only packages that are the user's get one -- inside the workspace's root, and
not a copy PartCAD downloaded -- and a package names another file, or none, in
its own ``qual:`` section (which is why no qualification plugin can be called
``receipt``):

.. code-block:: yaml

  qual:
    receipt: qualification/receipt.yaml   # or false, for none

The file has to be inside the package, a symbolic link on the way to it included,
and is named the same way on every system: relative, with ``/`` (or ``\``)
between directories and no ``:`` anywhere in it, which Windows would read as a
drive or a stream. A file that is there and is not a receipt -- not YAML, or
not laid out as one (``package``, ``hash``, ``verdict`` and ``objects``), like
the package's own ``partcad.yaml`` -- is left as it is, and the run says it could
not write the receipt. Which package a receipt names is not asked: one that
moved keeps it.

Before a commit
^^^^^^^^^^^^^^^

``pc init`` installs a git **pre-commit hook** into the repository holding the
PartCAD root, which runs ``pc qual test --pre-commit`` there before every commit,
and stops the commit in two cases:

* a test did not pass, or the receipt could not be written -- ``--pre-commit``
  exits as a run without it does, so a failing test stops the commit;
* the receipt has changes that are not staged. ``--pre-commit`` prints where
  each receipt the run left is, one per line on standard output, and the hook
  asks git whether each one is committed as it is on disk: a receipt the run
  just rewrote, one an earlier run wrote and nobody added, and one edited since
  it was staged all stop the commit. One that ``.gitignore`` names does not.

So a commit that changes a part stops once, with the receipt rewritten for it --
review it, ``git add`` it and commit again:

.. code-block:: shell

  $ git commit -m "Thicker bracket"
  ...
  The qualification receipt has changes that are not staged:
      partcad-qual.yaml
  Review it, 'git add' it and commit again.
  $ git add partcad-qual.yaml && git commit -m "Thicker bracket"

The hook qualifies the files in the working tree, which is what is committed
when everything is staged. A commit that has to go in anyway is git's to allow:
``git commit --no-verify`` runs no pre-commit hook at all, PartCAD's included.
``pc init --pre-commit-hook-only`` installs it beside a package that exists
already; ``--no-pre-commit-hook`` leaves it out.

.. _qualification-in-the-ui:

In the UI
=========

**Qualification** is always there, since every object has tests. It holds a tab
per subtype, and one more that is reserved:

**Basic**
  Every basic test, in the order they run, each with its verdict -- and, for the
  one selected, what it asks, what it found this time, and what to do about it.
  Always enabled.

**Topology**
  Every topology test, the same way, and for a finding, the place it is about:
  **Show** opens the object in the 3D view with the finding -- the overlap, the
  untoleranced faces, the defective edges as tubes -- in a colour of its own,
  everything else faded, and a callout on each piece of it (the first dozen)
  saying which it is: ``face 3: Plane, 200 mm^2``, ``edge 7: free (a hole in the
  skin)``, ``volume 1: 5.000 mm^3``.

  What the test said goes with it. A card in the corner of the view says which
  test it is and how it came out, every line it said, and what is drawn; it folds
  to its title line to keep out of the way, **×** shows all of the object again,
  and **Back to the Topology tab** returns to the object with that test open.

:ref:`Simulation <sim-in-the-ui>`
  Every simulation the object declares, run and played back: whether its
  ``validation:`` held, the video of the run, and the ``before`` and ``after``
  the expression was evaluated over. For a part, an assembly or a scene that
  declares simulations.

**Other**
  Every test a plugin supplies that the object declares, with the report its tool
  wrote, as a table. For an object that declares one.

**Process Emulation**
  The question of how *making* it would go. Reserved, always disabled, and
  holding nothing yet (see :doc:`/digital_thread/lifecycle/operations`).

.. image:: /images/dt-validation.png
  :width: 100%
  :align: center
  :alt: The Qualification group: its tabs, every test and the verdicts

The Basic, Topology and Other tabs open with the verdicts the package's
:ref:`receipt <qualification-receipt>` holds of the object, wherever neither the
object nor the test has changed since, and **run** the tests it has none for: those
that changed or never ran, and those whose verdict is not one to go by later (a
``provisional`` one, a skipped one, and the tests that keep none, ``cmf`` and
``requirements`` among them). Each says when its verdict was read from the file. The
file does not keep what a test said, so where this machine did not run it either, its
page offers **Run this test**. A simulation runs the first time it is looked at, since what
the tab shows is the run.

What runs, runs as ``pc qual test --<subtype> <object>`` does -- a simulation as ``pc
qual test --simulation -f <name>`` -- and through the same cache, so the panel and the
command line give the same answer. **Run again** runs all of a tab's tests. An object
that belongs to no package, such as a shape shown from a script, has nothing to ask
PartCAD about, and the tabs say so.

.. _qualifying-a-scene:

Simulating a scene
------------------

A scene can be the thing a claim is about, not only the world it is tested in:
a stack of blocks that stands, a pile that does not slide. It declares
simulations exactly as a part or an assembly does (see :ref:`sim-declaring`),
and is simulated as the subject of a world -- the built-in one, or a scene of the
package's own -- whose link places it with ``scene:``, since PartCAD hands that
world ``subject_kind: scene``:

.. code-block:: yaml

  scenes:
    stable:
      type: assy                      # two blocks, one set on the other
      qual:
        sim:
          stands:
            path: sim-mujoco:mujoco
            offset: [[0, 0, 10], [0, 0, 1], 0]
            validation: |
              max(abs(after["bodies"][n]["pos"][2] - before["bodies"][n]["pos"][2]) for n in before["bodies"]) < 5.0

``pc qual test --simulation stable`` runs it, as does ``pc qual test --simulation stable``.
``examples/feature_simulate`` declares its three stacks this way.

Qualifying continuously
=======================

A check that runs only when somebody remembers to run it is a check that stops
being run. ``pc qual test -P <package>...`` in CI holds every change to every
test of every object; ``--fast-only`` leaves out the objects that say they are
slow (see :ref:`fast-only`). Verdicts are cached under everything they depend on,
so an unchanged object costs a lookup, and ``pc --cache-bypass qual test`` asks
again regardless.

Agent skills
============

``/pc:qual-test``
  The skill for this phase. It runs ``pc qual test`` and ``pc qual test --simulation``, renders the
  object from every angle that matters with its ports and interfaces drawn, reads
  the bill of materials and the assembly instructions of an assembly, and gives
  every requirement a verdict with the evidence named. The ``features:`` half of
  the requirements -- prose, which no program can measure -- is judged there and
  nowhere else.

``/pc:cae-fea-from-sim``
  Turns the forces a simulation measured into an FEA scenario on one part, which
  is then checked like any other (see :doc:`/digital_thread/lifecycle/analysis`).

``/pc:qual-sim-add``
  Turns a behaviour you state into a simulation check with a validation, and
  runs it.

``/pc:des-render``
  Produces the views that are the evidence for a feature nothing can measure.

A skill runs the same commands, through the same cache, so a verdict an agent
reports is a verdict you can reproduce by hand.
