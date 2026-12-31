.. _tools:

###############
Tools and shops
###############

A **tool** is what others are made or put together with: a screwdriver, a vise, a
router, a printer. In PartCAD it is a part or an assembly like any other, with a
``tool:`` section that says what kind of tool it is and which of its own
interfaces that kind works with and is held by.

The tools *you* have are not in any package. They are in your **shop**, on your
machine, beside your Build vs Buy choices (see :ref:`dt-manufacturing-bvb`) and the
quotes you asked for (see :ref:`supply-quotes`): a list of tools, one of each type
marked as the default. So a package says what an object is, and the shop says what
it is made with here.

See ``examples/feature_tools`` in the repository for all of it in one package.

.. _tools-shop:

*****
Shops
*****

A shop has two names:

- its **alias**, which is what everything refers to it by -- commands, settings and
  the directory it is kept in: letters, digits, ``.``, ``_`` and ``-``;
- its **name**, which is only ever shown, and is in any words you like.

There is always one, whose alias is ``default``. It is called *My garage* until you
call it something else, and it can neither be removed nor be given another alias.
Others, each with tools, Build vs Buy choices and quotes of its own, are made with
``pc manuf shops`` or in the IDE:

.. code-block:: shell

  pc manuf shops list                            # every shop, and what each holds
  pc manuf shops add lab --name "The lab at work"
  pc manuf shops update lab --name "Room 12"     # what it is called; '--desc' says what it is
  pc manuf shops update lab --alias room12       # what it is referred to by
  pc manuf shops remove room12                   # '--force' if it holds anything

Every command that builds, checks or analyses something works with **one** of them:
``default``, unless the ``shop`` option of ``~/.partcad/config.yaml``, or the
``PC_SHOP`` environment variable, gives the alias of another. A shop that is named
there and does not exist is an error, and not an empty shop.

.. code-block:: shell

  pc manuf shops add attic
  PC_SHOP=attic pc instructions :robot

In VS Code and the PartCAD IDE the shop is chosen for each workspace, in **My
Shops** (see :ref:`tools-ide`).

The shops are directories, each named by its alias, under ``shops/`` in the
internal state directory (``~/.partcad`` unless you moved it, see
:doc:`/installation`). An earlier PartCAD kept the choices of a single one under
``garage/``; that directory is renamed the first time it is looked for.

A shop is the client's, as the choices in it are. It is sent with the request
that needs it, and never read by the daemon, which may be on somebody else's
machine.

.. _tools-list:

*******************
The tools in a shop
*******************

.. code-block:: shell

  pc manuf tools find                                  # the tools there are to add
  pc manuf tools add //builtin/tools:screwdriver       # PartCAD's own
  pc manuf tools add :vise                             # a part of this package
  pc manuf tools add --shop attic //our/workshop:press
  pc manuf tools list                                  # '*' marks the default of each type
  pc manuf tools update --default :hex-key             # '--no-default' takes the mark away
  pc manuf tools remove :hex-key

``find`` lists every part and assembly with a ``tool:`` section in the packages of
your workspace, and the ones PartCAD comes with, in ``//builtin/tools``.

A tool is kept by its full path, whatever it was named by. The object has to say
it is a tool, and its ``tool:`` section has to be one PartCAD can use: ``add``
says what is wrong with it otherwise, and adds nothing. A tool added to a type that
has no default becomes it, as the first one does, unless ``--no-default`` says
otherwise; one added to a type that has a default does not, unless ``--default``
says so. Removing the default leaves the type without one, since which of the
others to use instead is for you to say.

.. _tools-ide:

********************
My Shops, in the IDE
********************

.. image:: images/vscode-shops.png
   :alt: My Shops in the PartCAD side bar, with a screwdriver of a shop in the Digital Thread

**My Shops** is in the PartCAD side bar, between the Explorer and the Inspector. It
lists your shops, with the **Tools** and the **Quotes** of each, and does what the
commands above do:

- **the shop of this workspace** is the one with the check mark. *Use in This
  Workspace*, on another one, moves it: the choice is kept in the workspace's own
  settings, as ``partcad.shop``, so each workspace remembers its shop. Terminals
  opened in the IDE, and the AI agents it serves, use the same one;
- **+** at the top makes a shop, asking what to call it and what to refer to it by;
- **+** on **Tools** adds a tool, from a list of those there are in the workspace and
  in ``//builtin/tools``;
- the star marks the default of each type, and clicking a tool shows it in the
  Digital Thread;
- **Quotes** says how many quotes the shop keeps, and opens them (see
  :ref:`vscode-quotes`).

.. _tools-section:

*********************
The ``tool:`` section
*********************

.. code-block:: yaml

  parts:
    screwdriver:
      type: step
      implements:
        phillips-2-tip: [[0, 0, 0], [0, 0, 1], 0]
        fingertip:
          thumb: [[8.6, 0, 110], [0, 1, 0], -90]
          index: [[-8.6, 0, 110], [0, 1, 0], 90]
      tool:
        type: driver
        interfaces:
          tip: phillips-2-tip      # what goes into the screw
          grip: [thumb, index]     # the two points it is held by

``type`` says what kind of tool it is, and each kind has interfaces of its own to
name, those in bold always:

.. list-table::
   :header-rows: 1
   :widths: 16 44 40

   * - ``type``
     - What it is
     - ``interfaces``
   * - ``cnc``
     - a router or a mill
     - ``spindle``, ``bed``
   * - ``laser``
     - a laser cutter or engraver
     - ``head``, ``bed``
   * - ``drill``
     - a drill or a drill press
     - ``spindle``, ``bed``
   * - ``saw``
     - a saw that cuts stock to length
     - ``blade``, ``bed``
   * - ``3d-printer``
     - a filament printer
     - ``head``, ``bed``
   * - ``driver``
     - what screws, pushes or presses things together: a screwdriver, a wrench, a
       press
     - **tip**, what goes into or onto what is driven; ``grip``, where it is held
   * - ``holder``
     - what holds parts, or other tools, while things are put together: a vise, a
       clamp, a gripper
     - **hold**, what it holds with; ``grip``, where it is held or fixed itself

An interface is one the object already ``implements:`` (see
:doc:`/config_interfaces`), named one of three ways: by an **instance** of it
(``thumb``); by the **interface** (``fingertip``, or a full path), which is every
instance of it; or by both, ``{interface: fingertip, instance: thumb}``, where two
interfaces have an instance of that name. A list names several. A finger, a
gripper and a robot's hand hold a screwdriver by the same two points, so ``grip``
does not say whose they are.

``desc`` is a line of text. A ``3d-printer`` says how it prints as well (see
:doc:`config_printers`), and no other kind does: a router's or a laser's settings
are still the part's own (see :ref:`cam`).

.. _tools-how:

************************
What a step is done with
************************

A connection of an assembly may say what it is made with, under ``how: tool:``
(see :doc:`assy`): a tool, by its path, or a type of tool, which is the default
one of that type in the shop of whoever puts the assembly together.

.. code-block:: yaml

  - part: screw
    connect:
      name: block
      how:
        tool:
          - //builtin/tools:screwdriver
          - holder

``pc instructions`` and the IDE's Build tab then list the tools on the first page,
and show them at each step that needs them.
