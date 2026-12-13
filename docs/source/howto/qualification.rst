#############
Qualification
#############

Whether an object is what it claims to be and does what it is supposed to. These are the **Qualification** tabs
of the Digital Thread, and the skills are ``qual-``. See :doc:`/digital_thread/lifecycle/qualification`.

.. _howto-test:

=======
Test it
=======

Every object is checked by the basic tests (does it build, is it closed, does it say what it is made of, does it
meet its requirements), by topology tests (do the parts of an assembly overlap, is everything that is made
toleranced), by the simulations and analysis scenarios it declares, and by tests that plugins supply.

In the IDE
  **Test** on an object in the Explorer runs them all. **Qualification** shows them a tab per subtype: **Basic**,
  **Topology**, **Simulation** and **Other**, each test with how it came out and why. A topology finding's
  **Show** draws it on the model.

On the command line
  .. code-block:: shell

    pc qual test :bracket                     # every test of one object
    pc qual test --basic :bracket             # one subtype
    pc qual test -f fea :bracket              # one test, or one kind of test, by name
    pc qual test -r                           # every object of this package and the packages below it
    pc qual test --fast-only -r               # leaving out what says it is slow

  See :doc:`/digital_thread/lifecycle/qualification_tests` for what each test checks and what to do when it
  fails.

With an agent
  ``/pc:qual-test`` runs every check, and then judges what no check can -- whether each feature in the
  requirements is really there -- by looking at the object from every side, in section, and in its assembly
  instructions.

.. _howto-simulation:

===============================
Check a behaviour in simulation
===============================

"It does not tip over", "the arm reaches the shelf", "the float rights itself": a behaviour is checked by
simulating it and saying, as an expression over what the simulation reported, what has to be true at the end
(see :doc:`/digital_thread/lifecycle/simulation`).

.. code-block:: yaml

  qual:
    sim:
      stands:
        desc: Nothing moves, even pulled sideways by a quarter of its weight
        path: sim-mujoco:mujoco
        validation: |
          max(
              sum((a - b) ** 2 for a, b in zip(after["bodies"][name]["pos"], before["bodies"][name]["pos"])) ** 0.5
              for name in before["bodies"]
          ) < 5.0

In the IDE
  **Qualification** > **Simulation** lists the simulations the object declares; selecting one runs it and shows
  whether its ``validation:`` held, with the video of the run, the pictures before and after, and under
  **Criteria**, **Before** and **After** what the validation was evaluated over. **Simulated by** runs it with
  another engine.

On the command line
  .. code-block:: shell

    pc qual add --simulation --path sim-mujoco:mujoco --set validation="..." block stands
    pc qual test --simulation block                     # every simulation the part declares
    pc qual test --simulation --json -f stands block    # and everything the engine reported
    pc qual test --simulation -f stands block --video stands.webm

  Read ``--json`` before writing a validation: it is what ``before`` and ``after`` hold.

With an agent
  ``/pc:qual-sim-add`` writes the simulation for a behaviour described in words, looks at what the engine reports
  to write the validation against it, and runs it until it says what the behaviour means.
