##########
MCP server
##########

``pc mcp`` serves the `Model Context Protocol <https://modelcontextprotocol.io>`_ (MCP) on stdio. It is how an
AI agent drives PartCAD without a shell: any MCP client -- Claude Code, Claude Desktop, Cursor, Visual Studio
Code, Codex, Gemini CLI, Zed, Kiro, OpenCode, Devin Desktop and the rest -- starts it as a subprocess and calls
its tools to see what a package holds, read an object's declaration, look at it, qualify it and write it out,
and to reach everything else PartCAD's daemon can do. It also serves PartCAD's :doc:`/ai_agents/skills`, so an
agent that reads no ``SKILL.md`` files still has them (see :ref:`mcp-skills`).

The server is a client of the workspace's daemon, exactly like the other ``pc`` commands: it starts the daemon
if none is running, and the daemon loads the packages, runs the CAD scripts in their sandboxes and renders. So
an agent needs nothing installed but PartCAD, and the agent's renders, tests and exports come from the same
warm context as the ones you run in a terminal.

The agent still writes and edits ``partcad.yaml`` and the CAD scripts with its own file tools; the daemon
reloads what changed. The MCP server is for everything after that -- looking at the result and checking it.

********
Starting
********

.. code-block:: shell

  pc mcp                                   # serves the package in the current directory
  pc -p packages/robot mcp                 # or the one -p names
  PC_PATH=packages/robot pc mcp            # the same, from the environment
  uvx partcad mcp                          # without installing PartCAD first

  # or in a container, with the CAD scripts the agent writes running in there too
  docker run -i --rm -v partcad-home:/home/pc/.partcad -v "$PWD:$PWD" -w "$PWD" ghcr.io/partcad/partcad mcp

Nothing is started until the first tool call that needs the daemon, so a server started in a directory that
is not a package yet still starts, and says so when it is asked to do something. Its log goes to stderr, which
MCP clients show in their server logs; stdout is the protocol.

``uvx`` is the lightest way to run it where `uv <https://docs.astral.sh/uv/>`_ is installed, and what the MCP
Registry offers first. The PartCAD image, ``ghcr.io/partcad/partcad``, is the way to keep what the agent runs
off your machine: the scripts it writes run in a sandbox inside the container, which can reach the workspace and
nothing else of yours. Setting it up for each client, and giving it the host's Docker for KiCad and
containerized plugins, is under :ref:`docker-image`.

*******************
Setting up a client
*******************

What ``pc init`` writes
=======================

``pc init`` writes the server into the project configuration of each agent it installs for (see ``pc init`` in
:doc:`/cli`), in the folder your editor or agent opens, since none of them reads it from anywhere else. Which
folder that is, in order:

* ``--editor-folder DIR``;
* the folder the window has open, when ``pc init`` runs in a terminal of Visual Studio Code or the PartCAD IDE
  with the PartCAD extension installed: the extension sets ``PARTCAD_WORKSPACE_FOLDER`` on the terminals of each
  workspace folder, each to its own folder in a multi-root workspace. It is used only when the package is inside
  that folder -- a terminal keeps it after it ``cd``\ s elsewhere. The extension's *Init package* command runs
  ``pc init`` itself, told the same, and so does the IDE's first starter package -- so the editor writes what a
  terminal writes;
* the root of the git repository the package is in, or, outside a repository, its PartCAD root (the topmost
  package above it).

Without the extension nothing says which folder an editor has open -- a terminal's ``TERM_PROGRAM=vscode``
names the editor, not the folder -- so ``pc init`` does not guess, and takes the repository's root.

One ``pc mcp`` serves one PartCAD root, so there is one entry per root: ``partcad`` for the first, and
``partcad-<path>`` for each other one in the same folder. A subpackage is served by its root's entry, and a folder
set apart with a ``.pcignore`` is a root of its own. Running ``pc init`` again updates the entry already serving
the root, under the name it has -- an agent keys its approvals by that name -- and removes PartCAD's entries for
folders that are gone. ``pc init --skills-only``, run where there is no package, writes an entry for every root
below the folder.

Each entry names its root relative to the folder holding the file, because the file is committed. Cursor spells
that folder ``${workspaceFolder}``. No other agent has a spelling for it, and the directory a server is started
in is not always that folder either -- Claude Code reads the ``.mcp.json`` of every folder above the one it was
started in, and starts the server in the one it was started in -- so their entries say ``pc mcp --root <path>
--from <file>``: the root relative to the folder holding the configuration, and that configuration's file, which
``pc mcp`` looks for from where it was started, upwards. A configuration with comments in it is read too (``pc
init`` leaves one alone rather than rewrite it without them, but an entry added to it by hand works):

.. code-block:: json

  {
    "mcpServers": {
      "partcad": { "type": "stdio", "command": "pc", "args": ["mcp", "--root", "hw", "--from", ".mcp.json"] },
      "partcad-tools-jigs": {
        "type": "stdio", "command": "pc", "args": ["mcp", "--root", "tools/jigs", "--from", ".mcp.json"]
      }
    }
  }

Claude Code
===========

The ``pc`` plugin (see :ref:`claude-plugin`) brings the server along with the skills, and
``pc init`` adds it to the ``.mcp.json`` of the folder it sets up. Anywhere else:

.. code-block:: shell

  claude mcp add partcad -- pc mcp              # with PartCAD installed
  claude mcp add partcad -- uvx partcad mcp     # without
  claude mcp add --scope project partcad -- pc mcp --root packages/robot --from .mcp.json

Cursor
======

``pc init`` adds it to ``.cursor/mcp.json``. To add it for every project instead, open this link with Cursor
installed:

.. code-block:: text

  cursor://anysphere.cursor-deeplink/mcp/install?name=partcad&config=eyJjb21tYW5kIjoicGMiLCJhcmdzIjpbIi1wIiwiJHt3b3Jrc3BhY2VGb2xkZXJ9IiwibWNwIl19

By hand:

.. code-block:: json

  {
    "mcpServers": {
      "partcad": { "command": "pc", "args": ["-p", "${workspaceFolder}", "mcp"] }
    }
  }

Visual Studio Code
==================

The PartCAD extension registers one server for every workspace folder that holds a ``partcad.yaml``, using the
``pc`` it found or downloaded -- there is nothing to configure, and ``pc init`` writes no ``.vscode/mcp.json``,
which would be a second server under the same name. Visual Studio Code also reads a ``.mcp.json`` at the root of
each workspace folder, which is where ``pc init`` writes Claude Code's entry. Without the extension, `install it with one click
<https://vscode.dev/redirect?url=vscode%3Amcp%2Finstall%3F%257B%2522name%2522%253A%2522partcad%2522%252C%2522type%2522%253A%2522stdio%2522%252C%2522command%2522%253A%2522pc%2522%252C%2522args%2522%253A%255B%2522-p%2522%252C%2522%2524%257BworkspaceFolder%257D%2522%252C%2522mcp%2522%255D%257D>`_,
or put it in ``.vscode/mcp.json``:

.. code-block:: json

  {
    "servers": {
      "partcad": { "type": "stdio", "command": "pc", "args": ["-p", "${workspaceFolder}", "mcp"] }
    }
  }

The GitHub Copilot coding agent, which works on GitHub rather than in an editor, reads its servers from the
repository's settings on GitHub (*Copilot* > *Coding agent* > *MCP configuration*), not from a file:

.. code-block:: json

  {
    "mcpServers": {
      "partcad": { "type": "local", "command": "pc", "args": ["mcp"], "tools": ["*"] }
    }
  }

That needs ``pc`` in the agent's environment -- a ``copilot-setup-steps.yml`` that installs PartCAD.

Codex
=====

``pc init --agents codex`` (or ``pc init`` in a repository that has a ``.codex``) adds a table to
``.codex/config.toml``, which Codex reads in a project you have marked trusted, and keeps every other line of
the file as it was. Codex has no variable for the project's directory, so the root is named relative to the
folder holding the file:

.. code-block:: toml

  [mcp_servers.partcad]
  command = "pc"
  args = ["mcp", "--root", ".", "--from", ".codex/config.toml"]

The same table in ``~/.codex/config.toml`` serves whichever directory Codex is started in, with ``args =
["mcp"]``.

Gemini CLI
==========

The PartCAD extension brings the server with the skills (see :doc:`/ai_agents/plugins`). Per repository,
``pc init --agents gemini`` adds it to ``.gemini/settings.json``, and tells Gemini CLI to read ``AGENTS.md``
as well as ``GEMINI.md``:

.. code-block:: json

  {
    "mcpServers": {
      "partcad": { "command": "pc", "args": ["mcp", "--root", ".", "--from", ".gemini/settings.json"] }
    },
    "context": { "fileName": ["AGENTS.md", "GEMINI.md"] }
  }

Its server prompts become slash commands, so ``/pc-des-part-gen a bracket with two M4 holes`` runs the skill.

Zed
===

``pc init --agents zed`` adds it to ``.zed/settings.json``, which Zed reads in a trusted worktree. Zed's
settings are often commented, and a file with comments in it is left alone with a warning rather than
rewritten without them; add it by hand there:

.. code-block:: json

  {
    "context_servers": {
      "partcad": { "command": "pc", "args": ["mcp", "--root", ".", "--from", ".zed/settings.json"] }
    }
  }

Kiro
====

``pc init --agents kiro`` adds it to ``.kiro/settings/mcp.json``, in the same shape as Cursor's but with
``pc mcp --root``, since Kiro has no variable for the project's directory.

Devin Desktop (Windsurf)
========================

``pc init --agents devin`` (``windsurf`` works too) adds it to ``.devin/mcp_config.json``, the configuration
Devin Desktop reads for a project and the one to commit, in the same shape as Kiro's.

OpenCode
========

``pc init --agents opencode`` (or ``pc init`` in a repository with an ``opencode.json`` or an ``.opencode``) adds
it to ``opencode.json`` -- or to the ``opencode.jsonc`` or ``.opencode/opencode.json`` the repository already
has -- in the shape OpenCode 2 reads, with the root relative to the folder holding the file:

.. code-block:: json

  {
    "$schema": "https://opencode.ai/config.json",
    "mcp": {
      "servers": {
        "partcad": { "type": "local", "command": ["pc", "mcp", "--root", ".", "--from", "opencode.json"] }
      }
    }
  }

A PartCAD entry directly under ``mcp``, the shape OpenCode 1 used and OpenCode 2 still migrates, is moved
under ``servers`` rather than left beside it.

Claude Desktop
==============

Claude Desktop starts servers from no particular directory, so name the package with an absolute path, in
``claude_desktop_config.json``:

.. code-block:: json

  {
    "mcpServers": {
      "partcad": { "command": "pc", "args": ["-p", "/home/me/robot", "mcp"] }
    }
  }

The MCP Registry
================

The server is listed in the `MCP Registry <https://registry.modelcontextprotocol.io>`_ as
``io.github.partcad/partcad``, which is what clients that install servers from the registry find. It lists two
ways to run it: ``uvx partcad mcp``, offering ``PC_PATH`` for the package to serve; and the image
``ghcr.io/partcad/partcad``, run by ``docker`` with the workspace you name mounted at ``/workspace`` and the
``partcad-home`` volume for its sandboxes. Neither passes the host's Docker socket.

*****
Tools
*****

Each tool is one daemon method, with the parameters the ``pc`` command it mirrors sends. The ones that name an
object -- ``info``, ``render``, ``export``, the seven below that write a file, ``qual_test``, ``bom`` and
``instructions`` -- take ``params``, the values of
the object's own parameters by name, which is ``-p <name>=<value>`` on the command line (see
:ref:`parameter-values`).

``render`` and ``export`` also take what ``pc design render`` draws besides the geometry, under the names it sends
them: ``with_ports``, ``with_interfaces`` and ``with_internals`` for the ports and the interfaces;
``with_component_names`` and ``with_component_prices`` for a callout on every component;
``with_materials`` for one on every cluster of a material; and
``with_port_names`` and ``with_interface_names``, both true unless set false, for whether those two overlays
write their names. Each is the ``--with-...`` option of the same name (see ``pc design render`` in :doc:`/cli`). A
price asks the suppliers for a quote, so it is the one of them that goes out to the market. ``render`` also takes
``visuals``, true unless set false, which is ``pc design render --no-visuals`` when it is false: every part drawn as it
is, rather than as the ``visual:`` it declares -- what an export, a test and a simulation see.

``export`` takes ``compound`` as well, which is ``pc export --compound``: an assembly or a scene written as one part,
its compound, rather than as the tree of what it places (see :ref:`part-compound`). ``render`` takes ``credit``, which
is ``--no-credit`` when it is false: a picture without the "Rendered by PartCAD" line, which is what anything that
measures a picture asks for.

**One tool per command that writes a file**: ``design_export``, ``design_render``, ``design_cam``, ``cae_export``,
``cae_render``, ``qual_sim_export`` and ``qual_sim_render``, each the daemon method of ``pc design export``, ``pc design
render``, ``pc design cam``, ``pc cae export``, ``pc cae render``, ``pc qual sim export`` and ``pc qual sim render``
with the parameters that command sends -- the camera, the cut, the look, the canvas and ``credit``, a video's
``fps``, ``duration``, ``speed`` and ``preset``, the links kept (``filter``), ``compound``, the overlays and
``ports``, a result's ``field``, ``range``, ``deformation``, ``legend`` and ``step``, a run's ``at``, ``start`` and
``end`` (``--from`` and ``--to``), where the command has them. A camera, a turn, a cut and a moment are taken as the
command takes them, read by its own parser (``partcad_utils.option_values``), and as an agent writes them:
``viewport_origin`` as ``[0, 0, 100]`` or ``"0,0,100"``, ``turn`` as ``30`` or ``[0, 0, 30]``, ``section`` as
``{"z": [0, 5]}`` or ``"z=0:5"``; one that is not one is refused in the command's words before anything is asked.
Each tool is asked to send the files back, never to write on the daemon's machine (``cam.route`` with ``inline``),
which is why two options are not offered: ``pc design render --append`` carries on a video at an output path, and
``pc design cam --materialize`` writes the part's own file, both on the daemon's side -- run the command for those.
With a ``path`` -- a directory of the workspace, as ``-O`` is, created if need be -- the files are written there
under the names ``pc`` writes them under, every name the daemon gives held to what a file may be called and every
place to the workspace, again, before anything is written; a path that is a file, or lies under one, is refused
before anything is asked. Without one, a PNG or a JPEG of at most 2048 pixels a side and 8 MB comes back as the
image and an SVG as text; any other file, and a larger picture, asks for a path -- said, from what
``output.formats`` lists of the type, before the daemon makes anything, as a type of the other verb is said to be
the other tool's. A run that could not be made is named under ``failed``, and the result is then not ok. What file
types a subject can be written as is the daemon's ``output.formats`` (through ``execute``): each type's name and
what ``format`` takes for it, its nickname, the package whose script writes it, its verb, the extension written and
the option groups it reads -- by name where the object's layers reach it, once per verb as those layers resolve
it, as ``//builtin/draft:pdf`` for PartCAD's drawing sheet, and as ``<package>:<type>`` for another package's that
implements it, which ``options_package`` (``-e``) reaches too. ``svg`` and ``dxf`` are two entries each: the export
(``SVG drawing``) and the render (``SVG``). A type the object's package leaves its kind out of is listed with
``excluded: true``, since ``pc`` refuses it. Only what can be written is listed -- a video of a result for a solver
that hands over values, a trajectory for a plugin that hands over poses -- and nothing is fetched to say so: a
package it would have to fetch is named under ``not_loaded``, and what depends on it is left out, so run the
command, or load the package, to list its types.

``render`` and ``export`` stay as they are for a release: ``render`` is ``design_render`` without a path, and
``export`` is ``pc export`` -- any type of either section, as the object's data -- where ``design_export`` is held to
the export verb.

.. list-table::
   :header-rows: 1
   :widths: 18 18 64

   * - Tool
     - Mirrors
     - What it does
   * - ``list_objects``
     - ``pc list``
     - The packages, parts, sketches, assemblies, scenes, interfaces, materials or software of a package.
   * - ``info``
     - ``pc info``
     - An object's configuration, parameters and properties, or the package's.
   * - ``render``
     - ``pc design render``
     - Renders one object and returns the picture: PNG (the default) or JPEG as an image, SVG as text. Kept as it
       is for a release; ``design_render`` is the same and writes to a ``path`` too.
   * - ``export``
     - ``pc export``
     - Writes one object to a file in the workspace: STEP, STL, 3MF, OBJ, glTF, BREP, SVG, DXF, PNG, ... -- any
       file type of either section, as ``pc export`` writes it: an SVG or a DXF is the drawing as data, what ``pc
       design export`` writes, and nothing it writes carries the credit line, a PNG included. It draws no
       overlays and has no switch for a render; a picture with its overlays and the line is the ``render``
       tool's. Kept as it is for a release beside ``design_export``.
   * - ``design_export``
     - ``pc design export``
     - One object as data another tool goes on working with, held to the export verb, with the files its type
       writes beside it.
   * - ``design_render``
     - ``pc design render``
     - One object drawn for a person: a picture, a drawing, a document or a video, with the camera, the look, the
       canvas, the overlays and ``credit``.
   * - ``design_cam``
     - ``pc design cam``
     - The route a machine cuts or prints one object with, written into a directory of the workspace, with what
       the implementation reports of it.
   * - ``cae_export``
     - ``pc cae export``
     - What each scenario's run of an analysis kept, of one type -- its deck, its case, its log -- or the ``vtu``
       PartCAD writes from its result.
   * - ``cae_render``
     - ``pc cae render``
     - Each scenario's result drawn: a picture with its legend, the coloured ``glb`` or a video, in the field, over
       the range, deformed and at the step asked, solving nothing again.
   * - ``qual_sim_export``
     - ``pc qual sim export``
     - What each simulation's run kept, of one type, or the state it started from or ended at (``yaml``,
       ``json``). ``cae_export`` with ``analyses: [multibody]`` writes the same.
   * - ``qual_sim_render``
     - ``pc qual sim render``
     - Each simulation's run drawn: a picture of a moment (``at``) or a video of a stretch of it. ``cae_render``
       with ``analyses: [multibody]`` draws the same.
   * - ``qual_test``
     - ``pc qual test``
     - Runs the qualification tests objects are held to and the ones they declare, all four subtypes or the
       ``subtypes`` asked for (``basic``, ``topology``, ``sim``, ``other``); ``filter`` keeps the tests whose names
       start with it. See :doc:`/digital_thread/lifecycle/qualification`.
   * - ``qual_add``
     - ``pc qual add``
     - Declares a qualification test of an object in its package's ``partcad.yaml``, as
       ``<object>.qual.<subtype>.<name>``: a built-in test's parameters, a plugin's test (``path``), or a simulation
       (``multibody``, a scenario of the object's ``multibody:``).
   * - ``comment_list``
     - ``pc comment list``
     - The threads of comments on an object, or on a package, each with what it is about and every comment of it
       (see :ref:`comments`).
   * - ``comment_add``
     - ``pc comment add``
     - Writes a comment on an object, or on a package, into its ``partcad.yaml``: a thread of its own, or a reply
       (``thread``). ``ref`` says what it is about -- ``face:12``, a CadQuery selection such as ``faces(">Z")``, a
       build123d one such as ``faces().sort_by(Axis.Z)[-1]``, a link of an assembly. Signed with the user's
       ``git config user.name`` on this machine unless ``author`` says otherwise; ``execute`` signs a
       ``comment.add`` that names nobody the same way.
   * - ``lint``
     - ``pc lint``
     - Checks a package's ``partcad.yaml``, ASSY files and scripts.
   * - ``bom``
     - ``pc bom``
     - What has to be bought or made to build an object.
   * - ``search``
     - ``pc search``
     - Finds objects or packages by keyword or by the interface they implement.
   * - ``login``
     - ``pc login --agent``
     - Logs in to a model site or a supplier a plugin is a client of: keeps credentials that work, and otherwise
       says what the user has to do and takes back what they found as ``values``.
   * - ``instructions``
     - ``pc instructions``
     - The step-by-step build of an assembly, with this machine's Build vs Buy choices applied.
   * - ``compare``
     - ``pc compare --json``
     - Reads one part or assembly against another: volume, mass, tolerances, with ``displacement`` what each
       would push aside if submerged, and with ``surface_distance`` how far apart their surfaces are. ``ok`` is false when something it was held to does not hold.
   * - ``ops_summary``
     - ``pc ops summary --json``
     - Which Operations views an object -- or, with no object, a package -- has, the tools of each that apply to
       it, and one line from each: revisions, what is staged, dependencies, users. See
       :doc:`/digital_thread/lifecycle/operations`.
   * - ``ops_rev_list``
     - ``pc ops rev list --json``
     - A package's revisions -- every commit that changed it -- or only those that changed an object, each with
       how, newest first, a page at a time (``limit``, ``after``), and which is checked out.
   * - ``ops_rev_diff``
     - ``pc ops rev diff``
     - What changed in an object -- or a package, object by object and its rendered ``partcad.yaml`` -- between
       two states (``from_state``, HEAD by default; ``to_state``, WORKTREE): a revision, ``STAGED`` or
       ``WORKTREE``. A unified diff, as text after the result, of both sides written as ``pc copy`` writes them;
       ``lines`` is ``-U``.
   * - ``ops_rev_status``
     - ``pc ops rev status --json``
     - What of an object or a package is staged and what is not, object by object, what else in the repository
       is, the ``index`` a new revision is checked against, and what to stage.
   * - ``ops_rev_stage``
     - ``pc ops rev stage``
     - Stages every change of an object (its files and only its own declaration's lines) or of a package (its own
       files) that is not staged yet.
   * - ``ops_rev_new``
     - ``pc ops rev new``
     - Commits what is staged as a new revision, signed with the user's git identity, once lint and the
       qualification tests of it pass. Refused with a ``code`` when anything else is staged
       (``include_others`` agrees), when changes of it are not staged (``yes``), or when the index moved
       (``expect_index``). Ask the user first.
   * - ``ops_deps_list``
     - ``pc ops deps list --json``
     - What a package declares, uses without declaring, and holds as sub-packages; or what an object names and
       places, each with how and how many times. At a revision as ``//package@<state>``.
   * - ``ops_deps_add``, ``ops_deps_remove``, ``ops_deps_update``
     - ``pc ops deps add``, ``remove``, ``update``
     - Declare a dependency of a package (a git one pinned to the tip of the branch it tracks), take one out
       (naming what still uses it), or move tracked ones to the tip of their branches (``all`` for the whole
       workspace). A dependency of that name declared already is refused unless ``replace``, which is
       ``--replace``. Ask the user first.
   * - ``ops_used_by``
     - ``pc ops used-by --json``
     - What uses an object, or a package: the packages declaring it a dependency (with the revision each pins and
       how far behind it is) and the loaded objects using it, with how and how many times; ``load`` loads the
       workspace first. A package at a revision, ``//package@<state>``, is what uses it then.
   * - ``ops_impact``
     - ``pc ops impact --json``
     - What a change reaches -- from ``from_state`` to ``to_state``, everything not committed by default -- each
       object reached with its findings (``breaking``, ``changed``, ``verify``, ``info``), what an object uses
       that changed, and the packages pinned to an older revision, which it does not reach. ``measure`` and
       ``test`` build shapes.
   * - ``version``
     - ``pc version``
     - The version of the server and of the daemon serving the workspace.
   * - ``list_methods``
     -
     - Every daemon method, with a one-line summary.
   * - ``skill``
     -
     - One of PartCAD's skills, or the list of them (see :ref:`mcp-skills`).
   * - ``execute``
     -
     - Runs any daemon method: CAE, CAM, simulations, ``add``, ``import``, ``convert``, ``install`` and the rest.
   * - ``known_issues``
     - ``pc system issue search``
     - PartCAD's GitHub issues for a defect. Titles and descriptions are marked untrusted; of the comments, only
       PartCAD's maintainers' are returned.
   * - ``draft_issue``
     - ``pc system issue draft``
     - A new issue for a defect, without the user's paths or credentials.
   * - ``record_issue``
     - ``pc system issue record``
     - Remembers which issue a defect was filed or upvoted as.

``execute`` takes a method name and its parameters as ``pc`` sends them; the workspace's context is added for
it. It refuses the few methods that act on something that is not the agent's: resetting, stopping or
reconfiguring the daemon every client of the workspace shares, and changing the user's own settings
(``list_methods`` marks them). A healthcheck that fixes the host is refused too. ``add.object`` and
``import.object`` -- ``pc add`` and ``pc import`` -- refuse a name the package declares already, saying what has
it, with ``code: exists`` in the error's data; ``replace: true`` in the parameters replaces it, as ``--replace``
does, and is for when the user has agreed to. A name another declaration's ``aliases:`` asks for is refused with
no ``code``, and with ``replace: true`` too: replacing it would change that other object, so there is nothing
to ask the user. So is a declaration whose name only a template in ``partcad.yaml`` spells, which the user
changes by editing the file. A ``basic`` sketch's ``path`` is its name, and ``execute`` hands it on as it is
rather than as a file in the workspace.

``login`` is the one tool that does more than ask the daemon, because what it does has to happen on this
machine: what works is saved in the user's ``~/.partcad/config.yaml``, as ``pc login`` saves it, and its result
names what was saved and never repeats it. It opens no browser unless the agent passes ``interactive`` -- which
it should only when the user says they are at the screen -- and otherwise answers with ``instructions`` for the
user: where to sign in, what to copy, and the ``names`` to hand it back under (see :ref:`plugin-login`).

Two resources are served as well: ``partcad://workspace`` (where the workspace is, which files the agent may
use, and its package tree) and ``partcad://methods`` (what ``list_methods`` returns).

.. _mcp-skills:

******
Skills
******

Every one of PartCAD's :doc:`/ai_agents/skills` is served three ways, because MCP clients differ in which of
the three they show:

* **a prompt**, ``pc-<name>``, with one optional argument, ``request``, which takes the place of the
  ``$ARGUMENTS`` the skill is written around. This is what a client offers as a slash command --
  ``/pc-des-part-gen`` in Gemini CLI, ``/partcad:pc-des-part-gen`` in OpenCode, ``/mcp__partcad__pc-des-part-gen`` in Claude
  Code and Devin Desktop.

  Claude Code splits what is typed after the command on spaces and hands the words to the prompt's arguments
  one each, in order, dropping whatever is left over -- quotes do not hold words together -- so a prompt with
  one argument would be sent the first word of the request. So when the client is Claude Code (as it says
  when it connects), each skill's prompt is listed with an argument per word, thirty-two of them (``request``,
  ``2``, ``3``, ...), and the words are put back together before the skill sees them. Claude Code also shows
  the model the whole of what was typed, as the command's arguments, and the prompt says that text wins should
  a request ever be longer.

  Gemini CLI gets the opposite treatment: it hands what is typed after a command only to arguments a prompt
  *requires*, all of it when one is, so it is told the request is required. Every other client is told of one
  optional argument: Visual Studio Code, for one, asks for each argument in a box of its own and would not
  run ``/pc-sys-setup`` until something was typed into it.
* **the** ``skill`` **tool**, which every client has: ``skill`` with a ``name`` returns that skill, and
  without one lists them all. The server's instructions tell the agent to read the skill for a kind of work
  before doing it, and this is also how it follows a skill that names another (``/pc-des-sketch-gen`` from
  ``/pc-des-part-gen``).
* **a resource**, ``partcad://skills/<name>``, for a client that attaches resources as context.

All three are the same text: the ``SKILL.md`` with its references renamed as everywhere outside the Claude
plugin, preceded by a note saying which directory the skill's own files are in -- two of the skills run a
script that lives beside them -- and how to reach the others. They are read from the PartCAD that is
running, so unlike a copy in a repository they cannot fall behind it.

*******************
Results and errors
*******************

Every tool returns one JSON text block: ``ok``; the daemon's ``result`` when there is one; ``errors``, the
error lines the daemon logged; and ``log``, everything else it logged while it worked. Most of PartCAD answers
by logging -- ``pc list`` prints a table -- so for ``list_objects``, ``info``, ``qual_test`` and ``search`` the log
*is* the answer. A render's picture follows the text block as an image.

A failure is a result with ``ok`` false and the error in it, never a protocol error: an object that does not
build, a qualification test that fails, a daemon that cannot be reached, a path outside the workspace. Only a malformed tool
call is refused by the protocol. An exception PartCAD did not expect also carries ``partcad_defect``: its signature,
for ``known_issues`` (see ``/pc:sys-issue-report`` in :doc:`/ai_agents/skills`). A write a read-only file system refused
is not one, though it arrives the same way: it carries ``read_only`` instead, which says the folder is mounted so and,
in PartCAD's image, that Docker's MCP gateway does that to a folder ``MCP_GATEWAY_DOCKER_BIND_ALLOW_WRITABLE_PATHS``
does not name. A workspace that is read-only from the start is in the server's instructions too, with the tools that
will fail there. When the connection to the daemon is lost in the middle of a call, the result
says the call may or may not have finished -- the server never sends it again on its own -- and the next call
reconnects.

The first render or qualification of an object builds it in its sandbox, which can take minutes; clients that ask for
progress are told what the daemon is working on.

*************************
Which files it may touch
*************************

A path an agent names -- where ``export`` and the seven tools above write, and every path parameter ``execute``
passes on -- has to be
inside the workspace, and not inside a hidden directory there (``.git``, ``.env``, an editor's settings). A
relative path is relative to the workspace, never to wherever the client started the server. Symbolic links
are followed before the check, so a link out of the workspace is outside it.

.. code-block:: shell

  pc mcp --allow-path ../shared-parts      # one more directory the agent may use (repeatable)
  pc mcp --allow-any-path                  # no limit

This is a limit on what the agent names, not a jail for PartCAD: the daemon still reads whatever a package's
own configuration points at.
