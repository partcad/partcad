#####################
Set up and keep going
#####################

Getting PartCAD onto a machine, starting a package, and keeping both working. The skills for these are
``sys-``: they are about the machine and the workspace, which no tab of the Digital Thread shows.

.. _howto-install:

===============
Install PartCAD
===============

PartCAD comes as the PartCAD IDE (a desktop application with everything in it), as standalone command line
tools that need no Python, as a Python package, as a container image, and as an extension for an editor you
already use. :doc:`/installation` describes each; pick the IDE if you are not sure.

In the IDE
  Download the :ref:`PartCAD IDE <partcad-ide>` and run it: PartCAD is already inside. In Visual Studio Code,
  install the `PartCAD extension <https://marketplace.visualstudio.com/items?itemName=PartCAD.partcad-official>`_;
  when it finds no PartCAD it says so in its Explorer and offers **Install or find PartCAD**, which downloads one
  for it or points it at a Python environment that has one (see :ref:`vscode-extension`).

On the command line
  .. code-block:: shell

    pip install partcad          # into the Python environment that is active
    pc version                   # what is installed

  Or the standalone tools, which carry their own Python (see :ref:`standalone-cli`). Either way ``pc`` and
  ``partcad`` are the same command.

With an agent
  ``/pc:sys-setup`` checks for a working ``pc`` first and does nothing if there is one. Otherwise it installs the
  standalone build or the wheel, asking which when it matters, and installs the editor extension when the agent
  runs inside Visual Studio Code or VSCodium.

.. _howto-create-package:

================
Create a package
================

A package is a directory with a ``partcad.yaml`` in it. Everything about a product -- its parts, how they are
assembled, analysed, made and tested -- is declared there (see :doc:`/config_package`).

In the IDE
  Open an empty folder. The Explorer says no PartCAD package is detected; **Initialize new package** (or
  **Initialize new package at a custom path**, for one below the folder) writes a ``partcad.yaml`` and loads it.

On the command line
  .. code-block:: shell

    pc init

  Without ``-p`` the package depends on the public PartCAD repository, ``pub``. It tracks the repository's
  released branch, ``main``, and is pinned to the commit ``main`` is at as the package is created: ``pc init``
  writes that commit into a ``revision:`` line under ``track: main``, and the package is built against it
  wherever ``main`` goes until you move the pin (see :ref:`howto-dependency`). Offline, the package is created
  all the same, with no ``revision:`` yet, and a warning says how to pin it later.

  ``pc init`` also:

  * adds a **Render** command to ``.vscode/launch.json`` at the root of the git repository, which renders the
    package from the editor's "Run and Debug" view as ``pc design render`` does from a terminal -- added to an existing
    ``launch.json`` rather than replacing it;
  * installs the :doc:`agent skills </ai_agents/skills>` into the repository, for Claude Code as the ``pc``
    plugin (``/pc:des-part-gen``) and for the other agents ``pc-`` prefixed (``pc-des-part-gen``), and registers
    PartCAD's :doc:`MCP server </ai_agents/mcp>` with each of them. ``--no-skills`` and ``--no-mcp`` leave them
    out; ``pc init --skills-only`` installs them into a package that already exists, and touches nothing else.

  The same package can be written by hand:

  .. code-block:: yaml

    # partcad.yaml
    dependencies:
      pub:
        type: git
        url: https://github.com/partcad/partcad-index.git
        track: main

  and then pinned the way ``pc init`` would have pinned it:

  .. code-block:: shell

    pc ops deps update --all
    pc list packages             # the packages it can now use
    pc list all                  # everything it declares

With an agent
  ``/pc:sys-init`` runs ``pc init`` in the current directory, and falls back to ``/pc:sys-setup`` when there is
  no PartCAD to run it with.

.. _howto-healthcheck:

========================
Check and repair PartCAD
========================

When something PartCAD did not do before fails for no reason in the package -- a sandbox that will not start, a
daemon that does not answer, a command reporting the wrong version -- check the machine before the package.

In the IDE
  The **PartCAD** terminal says what PartCAD is doing and why it stopped (see :ref:`partcad-terminal`).
  **Restart PartCAD** (the Context view's toolbar) starts its daemon again; **Update PartCAD** runs
  ``pc upgrade``. The PartCAD IDE is updated by installing a newer one, and refuses ``pc upgrade`` for the
  tools inside it.

On the command line
  .. code-block:: shell

    pc healthcheck               # every check; --dry-run lists them, --filters picks some
    pc healthcheck --fix         # and repair what can be repaired
    pc version                   # the version of the daemon actually serving this workspace
    pc daemon stop               # the next command starts a fresh one
    pc upgrade --check           # is there a newer PartCAD?
    pc upgrade                   # install it, stopping this machine's daemons first

  A daemon outlives a checkout and an upgrade: one still running old code answers with old behaviour, and
  ``pc version`` is the quick way to see that. ``pc system reset`` and ``pc system prune`` delete what PartCAD
  keeps on the machine -- caches, sandboxes, fetched packages, containers -- to be fetched or built again; see
  :doc:`/cli` for what each removes.

With an agent
  ``/pc:sys-healthcheck`` runs the checks, reads what failed, repairs what it can, and asks before anything that
  deletes or upgrades.

.. _howto-server:

==========================
Have a server do the work
==========================

One PartCAD can do the work of several people and machines, with the packages, the sandboxes and the caches in one
place. :doc:`/server/index` has how to run one, on a machine of yours, on Kubernetes or in a cloud, and who may do what.

In the IDE
  Nothing to set: in a workspace that was given to a server on the command line, the extension works with that.

On the command line
  .. code-block:: shell

    pc remote add farm https://partcad.example.com --workspace robot
    pc remote login farm
    pc remote use farm           # this workspace is served there from now on
    pc remote use farm --save    # or for everybody who checks this repository out
    pc remote use --local        # and here again

With an agent
  ``/pc:sys-server`` sets one up or connects to one, and asks before anything that installs, deploys or costs.

.. _howto-report-issue:

=============================
Report a problem with PartCAD
=============================

A failure that is PartCAD's rather than the package's -- an exception from inside PartCAD, a command doing
something other than what its documentation says -- belongs in PartCAD's issue tracker, once.

In the IDE
  There is no button for it: copy the error from the **PartCAD** terminal into an issue at
  `github.com/partcad/partcad <https://github.com/partcad/partcad/issues>`_.

On the command line
  .. code-block:: shell

    pc system issue search --error "<the error message>"    # has it been reported already?
    pc system issue draft --error "<the error message>"     # an issue to file, with this machine's details

With an agent
  ``/pc:sys-issue-report`` searches for the issue first, adds to it when it exists, and drafts a new one for you
  to file when it does not. Every skill hands a PartCAD defect to it rather than working around it.
