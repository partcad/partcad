.. _dt-analysis-warpage:

#######
Warpage
#######

**Warpage** is the question how far a printed part comes out from its design. A
print is laid hot, and what cools shrinks. The bed holds it flat while it does;
taken off the bed, it is free to pull itself out of shape. This analysis follows
the part's own program, line by line, with a solver that knows what the material
does as it cools, and compares what comes off the bed with the design: every
face and every edge, against the design's tolerance.

It is asked of a part printed on a filament printer, ``manufacturing: fff:``, and
of no other.

What the part says
==================

**Nothing for the analysis itself.** What it is run under is how the part is
documented to be made, so that what is analysed is what will be printed:

.. code-block:: yaml

  materials:
    pla:
      density: 1240
      youngsModulus: 3.5e+9
      poissonsRatio: 0.36
      thermalConductivity: 0.13
      specificHeat: 1800          # J/(kg*K)
      thermalExpansion: 6.8e-5    # 1/K
      glassTransition: 60 C

  parts:
    bracket:                      # the design
      type: build123d
      path: bracket.py
      parameters:
        material: {type: string, default: ":pla"}
        tolerance: {type: float, default: 0.2}   # mm: what the print is held to

    bracket-printed:              # the print of it
      manufacturing:
        method: additive
        source: bracket
        fff:
          layerHeight: 0.3 mm
          lineWidth: 0.6 mm
          feed: 45 mm/s
          travel: 180 mm/s
          nozzleTemperature: 210 C
          bedTemperature: 60 C
          chamberTemperature: 25 C
          coolingCoefficient: 35    # W/(m^2*K)
          releaseTemperature: 30 C

``pc cae warpage :bracket-printed`` is all it takes from there, once there is a
solver to run it with. The default one is not in the public index yet: until it
is, the command says that its package is not found, and `Who runs it`_ says how
to have it.

- The **printer** says what it prints at, under ``fff:`` (see :ref:`additive`).
  ``pc cam`` writes the temperatures into the program, and the analysis reads
  them back from there: a slicer that prints at others is an error, not an
  analysis of some other print.
- The **material** says what it does as it cools (see :ref:`materials`).
- The **design** says how far a face or an edge of it may be off: its general
  tolerance, the ``tolerance:`` of the part ``source:`` names.

**No figure is assumed.** One that nobody stated is reported by name, with where
it goes, before anything is solved. A guessed bed temperature would give an
answer about somebody else's print.

.. note::

  ``fan:`` and ``coolingCoefficient:`` are two ways to say how the print is
  cooled, and a part writes one of them. The solver needs the coefficient. **It
  will be calculated from** ``fan:`` **using the printer's properties** -- the
  fan, its duct, how far it stands from the line -- **which PartCAD does not
  describe yet**, so for now an analysis of a part that states only its fan is an
  error that says so. State ``coolingCoefficient:``, with what the print radiates
  included in it.

What it is judged by
====================

How far a face is out is how far what was printed as it ends up from it, across
it; an edge, from the edge. What only slid along a face or an edge, flat or
round, is still on it. The furthest of its points is its figure, and that is
held to the general tolerance. The comparison is PartCAD's and not the solver's,
so it is the same whoever solves.

**A design with no general tolerance is not judged, and what is not judged does
not pass.** That includes a design that states only tolerances of single
features (STEP GD&T, a sketch's dimensions): those are not compared yet.

It covers warping and shrinking, and not what else makes a print differ from its
design: the steps a slope is printed in, a corner the nozzle rounds, a layer that
shifts.

Checking it every time
======================

``pc cae warpage`` and the IDE need no section. ``pc qual test`` does, because a
run can take hours and a package may hold many prints: a part with a ``warpage:``
section is checked, and one without is not.

.. code-block:: yaml

    bracket-printed:
      manufacturing:
        # as above
      warpage:
        feature: fits-the-rail      # the requirement it demonstrates
        params:
          element_size: 1.2         # what the solver is tuned with

The section may be empty (``warpage: {}``), and takes ``feature:``,
``implementation:`` and ``params:``. It is one section and not a map of
scenarios: a part is printed one way. A temperature, a load, a material's figure
or a ``validation:`` in it is an error that says where it belongs, and no
``params:`` or ``-I`` changes what the part is printed at.

In the UI
=========

**Warpage** is a tab of **Analysis**, enabled for a part printed on a filament
printer; for any other it is disabled, with the reason on hover. It shows what
the last run answered, and starts one only when **Analyse** is pressed.

- Over the model: **Analysed by**, the solver, and **Analyse**.
- **Process** says what the part is printed at and in. It is read only, because
  it is the part's: **Edit** opens it in ``partcad.yaml``.
- The list has every face and edge, the furthest out first, each with its
  deviation over its tolerance and a ✓ or a ✗. Selecting one shows where it is,
  by fading the others.
- The model is the design, coloured by how much of the tolerance each point has
  used up, with the peak deviation and the peak residual stress over it.
- Beside the model: the legend, with the verdict and the colour bar, and what
  else of the result to draw -- which way each point went rather than how far off
  it is, another range, or the print bent as many times as far as it is
  (**Deformation**). All of it draws the last answer again, and runs nothing.

On the command line
===================

.. code-block:: shell

  pc cae warpage :bracket-printed                    # how far it comes out
  pc cae warpage --json :bracket-printed             # every face and edge, as JSON
  pc cae info warpage :bracket-printed               # who runs it, and what with
  pc ide view --analysis-warpage :bracket-printed    # shown in the panel
  pc qual test -f warpage :bracket-printed           # as the check pc qual test runs
  pc cae render --warpage -t png :bracket-printed    # a picture of it, with its legend
  pc cae render --warpage -t png --deformation 20 :bracket-printed   # bent 20 times as far
  pc cae export --warpage -t vtu :bracket-printed    # its values, for ParaView

What it prints ends in::

  Edge 7: 0.26 mm, tolerance 0.20 mm: FAILED
  Face 3: 0.24 mm, tolerance 0.20 mm: FAILED
  Face 1: 0.12 mm, tolerance 0.20 mm: ok
  ...
  2 of 38 faces and edges are out of tolerance

and it exits non-zero when a face or an edge is out, or is not judged.

A picture and an export are made from what the last run answered, and run the
analysis only if there is none for the part as it is (see :ref:`pc cae render
<cae-render>`). They have to be asked for with ``--warpage``: with no analysis
named, a part is drawn for how it warps only where it has a ``warpage:`` section.

Who runs it
===========

``caeWarpageImplementation``, ``//pub/feature/cae/dawn:warpage`` unless it is set:
`Dawn <https://github.com/jjcremmers/dawn>`_, a finite element program of the
Eindhoven University of Technology that follows a printer's program. It solves
small models as it is and needs a license key for larger ones, which is yours and
goes into your own configuration, ``~/.partcad/config.yaml``:

.. code-block:: yaml

  parameters:
    //pub/feature/cae/dawn:warpage:
      license_key: <key>
      license_key_variable: <the environment variable Dawn reads it from>

It is optional, and a credential: PartCAD does not print it, log it or keep it
with what it caches, and refuses it in a ``partcad.yaml``. A print too large to
solve without one fails with an error that names this setting.

.. warning::

  This implementation is new. It runs with Dawn 2026.12, and **what it answers has
  not been compared with a measured print yet**. It is in
  `incubator/partcad-cae-dawn
  <https://github.com/partcad/partcad/tree/devel/incubator/partcad-cae-dawn>`_
  and not in the public index. To try it, make that
  directory a dependency of your package and name it, with ``-i
  <dependency>:warpage`` or as ``caeWarpageImplementation``. Its README says what
  is known, what is not, and what the solver leaves out.

Another solver is a package with a ``warpage`` under ``analysis:`` (see
:ref:`cae-section`): it is handed the program, what it is printed at and what the
material does, and answers with where the print's points end up. What the design
is, and what it is held to, stay PartCAD's.

Agent skills
============

``/pc:cae-add``
  Works out what a print's analysis is missing, asks for it, runs it, and reads
  the result.

``/pc:qual-test``
  Runs it as part of giving each requirement a verdict, for a part that has a
  ``warpage:`` section.
