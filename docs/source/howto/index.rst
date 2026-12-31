.. _howto:

######
How-to
######

Each page here answers "how do I ...?" for one part of a product's life, and every answer comes three ways:

In the IDE
  where to click in the :ref:`PartCAD IDE <partcad-ide>` (or Visual Studio Code with the PartCAD extension), and
  which tab of the Digital Thread shows the result;

On the command line
  the ``pc`` commands that do the same, for a terminal, a script or CI;

With an agent
  the :doc:`agent skill </ai_agents/skills>` that does it for you, typed as ``/pc:<skill>`` in Claude Code and as
  ``/pc-<skill>`` everywhere else.

The three are the same thing done three ways: the IDE, ``pc`` and the skills all ask the one PartCAD daemon, so
what one of them writes the other two read. A skill is named after the tab where you would do its job by hand
(see :ref:`skill-names`), which is also the page it is on here.

To follow a whole product from an empty directory to a verdict instead, take a :doc:`tutorial </tutorials/index>`.

.. toctree::
   :maxdepth: 2

   setup.rst
   packages.rst
   design.rst
   requirements.rst
   analysis.rst
   manufacturing.rst
   qualification.rst
   operations.rst

=========
All of it
=========

.. list-table::
   :header-rows: 1
   :widths: 30 26 24 20
   :class: wrap

   * - How to
     - In the IDE
     - On the command line
     - With an agent
   * - :ref:`Install PartCAD <howto-install>`
     - the extension's **Install or find PartCAD**
     - ``pip install partcad``
     - ``/pc:sys-setup``
   * - :ref:`Create a package <howto-create-package>`
     - **Initialize new package**
     - ``pc init``
     - ``/pc:sys-init``
   * - :ref:`Check and repair PartCAD <howto-healthcheck>`
     - **Restart PartCAD**, **Update PartCAD**
     - ``pc healthcheck``, ``pc upgrade``
     - ``/pc:sys-healthcheck``
   * - :ref:`Have a server do the work <howto-server>`
     - --
     - ``pc remote``, ``pc server``
     - ``/pc:sys-server``
   * - :ref:`Report a problem with PartCAD <howto-report-issue>`
     - --
     - ``pc system issue``
     - ``/pc:sys-issue-report``
   * - :ref:`Use another package <howto-dependency>`
     - Operations > **Dependencies**
     - ``pc ops deps add``
     - ``/pc:ops-deps-add``
   * - :ref:`Find an object to reuse <howto-search>`
     - the Explorer
     - ``pc search``, ``pc list``
     - ``/pc:des-search``
   * - :ref:`Model a part <howto-part>`
     - Explorer > **Add** > **Add a part**
     - ``pc add part``
     - ``/pc:des-part-gen``
   * - :ref:`Import a CAD file <howto-import>`
     - Explorer > **Import**
     - ``pc import``, ``pc add part``
     - ``/pc:des-import``
   * - :ref:`Make dimensions adjustable <howto-parameters>`
     - the Parameters drawer
     - ``parameters:``, ``-p name=value``
     - ``/pc:des-params-add``
   * - :ref:`Draw a sketch <howto-sketch>`
     - Explorer > **Add** > **Add a sketch**
     - ``pc add sketch``
     - ``/pc:des-sketch-gen``
   * - :ref:`Give a part ports and interfaces <howto-interfaces>`
     - Explorer > **Add** > **Add an interface**
     - ``interfaces:``, ``pc design render --with-ports``
     - ``/pc:des-interfaces-add``
   * - :ref:`Put parts together in an assembly <howto-assembly>`
     - Explorer > **Add** > **Add an assembly**
     - ``pc add assembly``
     - ``/pc:des-assy-gen``
   * - :ref:`Lay out a scene <howto-scene>`
     - Explorer > **Add** > **Add a scene**
     - ``pc add scene``
     - ``/pc:des-scene-gen``, ``/pc:des-landscape-gen``
   * - :ref:`Choose colour, material and finish <howto-cmf>`
     - Design > **CMF**
     - ``pc list materials``, ``pc info``
     - ``/pc:des-cmf``
   * - :ref:`Look at an object and describe it <howto-describe>`
     - **Display**
     - ``pc ide view``, ``pc info``
     - ``/pc:des-describe``
   * - :ref:`Render a picture <howto-render>`
     - Design > **2D**, **Draft**
     - ``pc design render``
     - ``/pc:des-render``
   * - :ref:`Export a file <howto-export>`
     - Explorer > **Export**
     - ``pc design export``
     - ``/pc:des-export``
   * - :ref:`Convert an object to another format <howto-convert>`
     - Explorer > **Convert**
     - ``pc convert``, ``pc adhoc convert``
     - ``/pc:des-convert``
   * - :ref:`Write down what it must be <howto-requirements>`
     - **Requirements**
     - ``pc req add``
     - ``/pc:req-add``
   * - :ref:`Analyse it <howto-analysis>`
     - **Analysis** > FEA (Static, Dynamic, Thermal), CFD, Multibody, Warpage
     - ``pc cae fea``, ``thermal``, ``cfd``, ``dynamic``, ``warpage``
     - ``/pc:cae-add``
   * - :ref:`Analyse it under the loads a simulation measured <howto-fea-from-sim>`
     - **Analysis** > FEA
     - ``pc cae multibody``, ``pc cae fea``
     - ``/pc:cae-fea-from-sim``
   * - :ref:`Say how it is made <howto-make>`
     - Design > **CAM**, Manufacturing > **Build**
     - ``pc design cam``
     - ``/pc:manuf-add``
   * - :ref:`Decide what to build and what to buy <howto-bvb>`
     - Manufacturing > **Build vs Buy**
     - ``pc manuf bvb``
     - ``/pc:manuf-bvb``
   * - :ref:`Say what you make it with <howto-tools>`
     - **My Shops**
     - ``pc manuf tools``, ``pc manuf shops``
     - ``/pc:manuf-tools``
   * - :ref:`List what to procure and get quotes <howto-buy>`
     - Manufacturing > **Bill of Materials**, **Buy**
     - ``pc bom``, ``pc supply quote``
     - ``/pc:manuf-buy``
   * - :ref:`Order what was quoted <howto-order>`
     - --
     - ``pc supply quote`` (ordering: not yet)
     - ``/pc:manuf-buy-order``
   * - :ref:`Request quotes from a shop <howto-rfq>`
     - Manufacturing > **Build vs Buy**, Design > **Draft**
     - ``pc manuf bvb``, ``pc design export``, ``pc design render``
     - ``/pc:manuf-buy-rfq``
   * - :ref:`Cost a build <howto-cost>`
     - Manufacturing > **Bill of Materials**, **Buy**, **Build**
     - ``pc bom``, ``pc supply quote``, ``pc design cam``
     - ``/pc:manuf-cost``
   * - :ref:`Write the assembly instructions <howto-instructions>`
     - Manufacturing > **Assembly**
     - ``pc instructions``
     - ``/pc:manuf-assy-instructions``
   * - :ref:`Test it <howto-test>`
     - **Qualification**, **Test**
     - ``pc qual test``
     - ``/pc:qual-test``
   * - :ref:`Check a behaviour in simulation <howto-simulation>`
     - Analysis > **Multibody**, Qualification > **Multibody**
     - ``pc cae multibody``, ``pc qual add --multibody``
     - ``/pc:cae-multibody-add``
   * - :ref:`Act on review comments <howto-comments>`
     - **Comments** in the 3D view
     - ``pc comment list``, ``pc comment add``
     - ``/pc:ops-comments``
   * - :ref:`See what a change reaches <howto-impact>`
     - Operations > **Impact**, **Used By**, **Revisions**
     - ``pc ops impact``, ``pc ops rev``
     - ``/pc:ops-impact``
   * - :ref:`Write a change notice <howto-ecn>`
     - Operations > **Impact**, **Revisions**
     - ``pc ops impact``, ``pc bom``
     - ``/pc:ops-impact-ecn``
