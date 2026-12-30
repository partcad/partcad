.. _claude-for-manufacturing:

########################
Claude for Manufacturing
########################

`Claude for Manufacturing <https://claude.com/resources/articles/claude-for-manufacturing>`_ is a plugin
Anthropic publishes for the Claude app on Team and Enterprise plans. Its skills draft the paperwork of running a
plant -- quotes, requests for quotation and bid comparisons, quality reports and corrective actions, breakdown
diagnoses, production reports -- from the plant's own records, for a person to check before anything goes to a
customer or a supplier. It reads those records through connectors to Autodesk Fusion, Infor, Microsoft 365 and
Oracle NetSuite, or from exports saved where Microsoft 365 can reach them.

What it does not have is the product: the parts, what they are made of and how, what they are held to, what has
been qualified, and how all of that changed. A product kept as PartCAD packages has all of it, and three of
PartCAD's :doc:`/ai_agents/skills` write it out in the form those skills read -- a folder of files with a manifest
that names the revision, the hash and the command behind each one. Neither plugin needs to know about the other:
PartCAD writes the folder, Claude for Manufacturing reads it.

.. list-table::
   :header-rows: 1
   :widths: 35 65

   * - Claude for Manufacturing asks
     - PartCAD answers with
   * - Source from another supplier, compare bids
     - ``/pc:manuf-buy-rfq``: what a shop quotes from -- a line per part it is to make, with the quantity, method,
       material, finish, tolerance, the part's hash and whether it is qualified as it is; a STEP file and a
       drawing of each; the assembly and its instructions when the shop assembles it too. ``/pc:manuf-buy`` asks
       the stores and manufacturers PartCAD has a provider for, and gets prices straight back
   * - Quote a new job
     - ``/pc:manuf-cost``: what building *N* of the product takes -- what is bought, at the prices suppliers gave;
       what is made, with the method, material, size, mass, tolerance, cutting length or print time each part's
       cost turns on; how many assembly steps -- with every rate left for the estimator
   * - Investigate a failed inspection, a corrective action
     - ``/pc:ops-impact-ecn``: what changed since the revision the batch was made to, what that reaches, how far
       each shape moved, how each bill of materials changed, and what fails its tests now, as a draft engineering
       change notice. ``pc compare`` holds a scan of the part against its model (see :ref:`compare`), and
       ``/pc:qual-test`` the design against its requirements
   * - Compare design variations
     - ``pc compare``, ``/pc:qual-test`` and ``/pc:des-render`` on the variants
   * - Report on production
     - Nothing: PartCAD knows the product, not the machines making it

===============
Setting them up
===============

The two plugins usually belong to two different people -- an engineer who keeps the packages, and whoever
quotes, buys or inspects -- and the folder between them is the whole of the integration.

The engineer's side
===================

PartCAD's ``pc`` plugin, in the agent the packages are worked on in. In Claude Code:

.. code-block:: text

  /plugin marketplace add partcad/partcad@plugin-dist
  /plugin install pc@partcad
  /pc:sys-setup

``pc init --skills-only`` puts the same skills into the repository instead, for every agent that opens it (see
:doc:`/ai_agents/skills`). In Claude Code, for example:

.. code-block:: text

  /pc:manuf-buy-rfq gearbox, 50 units, the machined parts, into ~/OneDrive/Engineering/RFQ
  /pc:manuf-cost gearbox x 200
  /pc:ops-impact-ecn since rfq/gearbox/2026-11-02

Cowork runs a plugin's commands the same way, so with the ``pc`` plugin they are ``/pc:manuf-buy-rfq`` and the rest
there too, and so are the copies ``pc init`` writes for Claude Code, which it installs as the same plugin. The copies it
writes for every other agent, and the prompts of ``pc mcp``, are ``pc-<name>`` -- ``pc-manuf-buy-rfq``,
``pc-manuf-cost``, ``pc-ops-impact-ecn`` (see :doc:`/ai_agents/skills`).

Write the folders where Microsoft 365 can reach them -- a SharePoint library or a OneDrive folder synced to the
machine -- so the Microsoft 365 connector of Claude for Manufacturing finds them.

The plant's side
================

An administrator installs Claude for Manufacturing from the plugin directory, and someone tells Claude
"Set us up" (see `Anthropic's announcement <https://claude.com/resources/articles/claude-for-manufacturing>`_).
When it asks which systems the plant uses, say that product definitions come from PartCAD, and name the folder
they are written to: the quoting and sourcing skills then work from them as they would from any other export.

One person, both plugins
========================

Claude's plugins page (**Customize** > **Plugins**) adds plugins from a GitHub marketplace, or from a plugin file
you upload. Every `PartCAD release <https://github.com/partcad/partcad/releases>`_ carries the ``pc`` plugin as
``pc-<version>.zip``: upload it beside Claude for Manufacturing (`Use plugins in Claude
<https://support.claude.com/en/articles/13837440-use-plugins-in-claude>`_ says how, and what an administrator can
restrict). Plugins added there are also in Claude Code when it is signed in with the same account.

**Work in Cowork** (or Claude Code). A plugin's skills load in Chat too, but its local MCP server runs only in Cowork
and Claude Code, and ``pc mcp`` is how the ``pc`` skills reach PartCAD without a shell of their own. In Chat -- on the
web or in Claude Desktop's Chat tab -- the server does not start; to use PartCAD from Claude Desktop's Chat, add
``pc mcp`` as a local server of its own in ``claude_desktop_config.json``, with the package named by an absolute path
(see :doc:`/ai_agents/mcp`). That is a step of its own, not a fallback.

The server runs on the computer, so that computer needs PartCAD, installed on it directly -- the standalone
installer, ``pip install partcad``, or the PartCAD IDE (see :doc:`/installation`). Cowork runs a skill's commands in an
environment of its own, so ``/pc:sys-setup`` run there may install PartCAD only in that environment, where the server
does not look. In Cowork the plugin starts the server for the project the session is in; if it does not find your
package there, add it as a local server the same way. The folders are then written inside the package's workspace,
which is the only place the server writes to unless it is started with ``--allow-path``.

=====================
What is in the folder
=====================

Each skill writes one folder, laid out the same way every time, so that whatever reads it next finds the same
thing:

``/pc:manuf-buy-rfq``
  ``cover.md`` (the request, for a person to read and send), ``lines.csv`` (one row per line: quantity, method,
  material, finish, stock, tolerance, size, mass, hash, qualified), a directory per line under ``lines/`` (its STEP,
  a 3MF for what is printed, its ``//builtin/draft`` drawing as PDF and DXF -- or a drawing package's sheet where one
  is asked for -- and a picture), and ``assembly/`` when the shop assembles it. The lines that go out are those made
  to order, as the :doc:`Build vs Buy </digital_thread/lifecycle/manufacturing_bvb>` choices say (``pc manuf bvb``
  reports them). A line the user builds with no tool for it in their shop (see :ref:`tools`) is offered, and goes in
  only when the user says so; the bought lines are added, with their vendor and SKU, when the shop assembles it.
  The cover sheet is quoted for where the user is (see :ref:`user-location`): the country, state and city to
  deliver to, the currency and the language.

``/pc:manuf-cost``
  ``costing.csv`` (one row per line -- buy, stock, make, made to order, assemble -- with order quantities in whole
  packs, prices only where somebody gave one, each in the currency it was given in, and the cost drivers of each
  part made) and ``cost-basis.md`` (known costs,
  unpriced lines, what drives the cost of what is made and assembled, and the rates left for the estimator).

``/pc:ops-impact-ecn``
  ``ecn.md`` (a draft engineering change notice), ``bom-delta.csv``, ``impact.json`` (what ``pc ops impact``
  answered, as it answered), and ``views/before`` and ``views/after``.

And each has a ``manifest.json``: the package, the object and its parameter values, the commit it was written
from and whether anything was uncommitted, the PartCAD version, the hash of every line (``pc ops hash``), and
every file with the exact ``pc`` command that wrote it. That is what lets the manufacturing skills cite where a
figure came from, and what lets anyone write the same folder again from the same commit.

The hashes also say when a folder has gone stale. An object's hash moves when anything it is made of does, and
the package's :ref:`qualification receipt <qualification-receipt>` records each verdict under the hash it was
given for. So a request for quotation says which lines were qualified exactly as they are sent, and
``/pc:ops-impact-ecn`` names every folder written from an older state whose lines have moved since.

Four rules hold in all of them, because they are the rules Claude for Manufacturing and PartCAD work by too:

* **Nothing is made up.** Every number comes from a ``pc`` command. A tolerance nobody stated, a material that
  does not resolve, a price nobody quoted is written as unknown and listed under *Open items* -- never filled in.
  Labour and machine rates, margins, due dates, and a change's disposition and effectivity are left blank for a
  person.
* **Nothing is sent, ordered or committed.** The folders are for a person to review. Suppliers are asked for
  quotes only with the user's agreement, ``pc supply order`` never runs, and a revision is made (``pc ops rev
  new``) only when the user asks for one.
* **A folder names its revision.** It is written from a commit, and says so; written from uncommitted work, it
  says that first. Tagging the commit a request for quotation went out from is what lets ``/pc:ops-impact-ecn``
  answer "what changed since we asked for quotes" later.
* **Where the user is goes no further than PartCAD lets it.** A request carries what PartCAD tells a supplier's
  plugin -- the country, state and city, the currency, the language -- and the street, the ZIP code and the
  contact only when the user says to put them in. The ``location`` PartCAD may know, from the user or from this
  computer's location service with their leave, goes into no folder: PartCAD uses it only to choose between a
  provider's shops, and the skills use it only to say which of the shops the user named is nearest.

===================
What it does not do
===================

* It does not write to an ERP or a system of record. A part number, a price or a supplier PartCAD learns of stays
  in the folder; entering it anywhere is a person's job, or another plugin's.
* It does not choose what is built and what is bought. That is the user's choice, made in the IDE's Build vs Buy
  tab or recorded with ``/pc:manuf-bvb``, and the folders follow it.
* It does not nest parts on stock. One sheet or bar is counted for each part cut from it, so a stock quantity is
  an upper bound, and the folder says so.
