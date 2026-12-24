########
Analysis
########

What engineering analysis says about a part: how it bends and where it is stressed (static FEA), how it moves and
rings (dynamic FEA), how it heats (thermal FEA) and how something flows through or around it (CFD). These are the
**Analysis** tabs of the Digital Thread -- **FEA**, whose list has a **Static**, a **Dynamic** and a **Thermal**
group, and **CFD** -- and the skills are ``cae-``. What becomes of it in a world, the **Multibody** tab beside them, is
:ref:`howto-simulation`. See :doc:`/digital_thread/lifecycle/analysis`.

An analysis is declared on the part as a set of **scenarios** -- the loads, where they act and where the part is
held, given at its ports -- each with the limits it must stay within. The material says how stiff and how strong
the part is, so a part without one cannot be analysed (see :ref:`howto-cmf`).

.. _howto-analysis:

==========
Analyse it
==========

In the IDE
  Display the part and open **Analysis** > **FEA** and, on it, **Static**, **Dynamic** or **Thermal** (or **CFD** and
  **Internal** or **External**): the scenarios the part declares are listed on the left, and selecting one runs it, as
  ``pc cae fea -f <scenario>`` (or ``dynamic``, ``thermal``) does, and shows the model coloured by the result with
  the findings under it. **Analysed by** chooses the solver, and **Analyse** runs the scenario again. A tab is
  enabled only for a part that declares scenarios of its analyses.

On the command line
  .. code-block:: shell

    pc cae fea :bracket                                   # every FEA scenario of the bracket
    pc cae fea -f loaded :bracket                         # one of them, by name
    pc cae fea -i //pub/feature/cae/calculix:fea :bracket # with another solver
    pc cae thermal :heatsink
    pc cae cfd :duct
    pc cae dynamic :bracket
    pc qual test -f fea :bracket                          # the scenarios as checks that pass or fail

  See :ref:`cae` for the scenarios' keys and what each analysis reports.

With an agent
  ``/pc:cae-add`` turns a load case in words ("a 20 kg shelf on the top flange, screwed to the wall") into a
  scenario on the right ports, with limits from the requirements or the material, runs it, and reads the result
  against them.

.. _howto-fea-from-sim:

================================================
Analyse it under the loads a simulation measured
================================================

A simulation of the whole assembly knows what each part carries -- the weight on a shelf, the pull of a joint -- and
a stress analysis of one part needs exactly that.

In the IDE
  **Analysis** > **Multibody** runs the simulation and shows, under **After**, the loads it measured; the
  scenario made from them is then on the part's **Analysis** > **FEA** tab, like any other.

On the command line
  .. code-block:: shell

    pc cae export --multibody -f holds-the-shelf -t yaml --at after :bracket   # what it measured, at the end
    # then write each load on the part in bracket.holds-the-shelf.after.yaml as a condition at one of its ports
    pc cae fea -f holds-the-shelf :bracket

With an agent
  ``/pc:cae-fea-from-sim`` runs the simulation, reads every load on the part's body, turns each into a condition
  at one of its ports, writes the scenario, and runs it. The :doc:`/tutorials/printed_stand` tutorial does this
  step by step.
