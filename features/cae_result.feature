@cli @pc-cae-result
Feature: An analysis's result, handed over as values and coloured by PartCAD

  A solver hands over what it worked out as values - its surface, each field
  with its unit, the limits it was judged against with their peaks - in the
  run's record, and writes no model of its own. PartCAD colours it: the model
  `pc cae fea` hands back is the result's default field, and `pc cae render`
  colours it again for the field, range and deformation asked, with the colour
  bar's numbers and the limit on it - solving nothing again. `pc cae export -t
  vtu` writes every field for ParaView, which this solver keeps none of.

  Nothing here installs a solver: the package declares an analysis
  implementation of its own, which writes its result through PartCAD's record
  writer, the supported way to write one.

  Background: Create temporary $HOME and working directory
    Given I am in "/tmp/sandbox/behave" directory
    And I have temporary $HOME in "/tmp/sandbox/home"

  @success @pc-cae
  Scenario: A result written as values is coloured by PartCAD, drawn for any field and range, and solved once
    Given a file named "partcad.yaml" with content:
      """
      # Pinned because the implementation below runs through the same sandbox
      # the part is built in, as in `cae.feature`.
      pythonRequirements:
        - build123d==0.12.0
        - cadquery-ocp==7.9.3.1.1

      interfaces:
        anchor:
          ports:
            root:

      parts:
        bracket:
          type: build123d
          path: bracket.py
          implements:
            anchor: [[-20, 0, 0], [0, 0, 1], 0]
          fea:
            loaded:
              desc: The bracket pulled along its length
              implementation: ":fea"
              fix:
                - anchor
              load:
                anchor: 5 kg
      analysis:
        fea:
          path: solve.py
          extension: glb
          nickname: Fixture solver
      """
    And a file named "bracket.py" with content:
      """
      import build123d as bd

      with bd.BuildPart() as result:
          bd.Box(40, 10, 10)

      if "show_object" in locals():
          show_object(result.part.wrapped, name="bracket")
      """
    And a file named "solve.py" with content:
      """
      import os

      import cae_support


      def process(path, request):
          # A result as a solver hands one over now: values, not colours, in
          # the run's record - von Mises stress rising along the bar, the
          # displacement bending it, and the limit it was judged against. No
          # model is written at 'path': PartCAD colours the result. Each run
          # is counted, so that a render that ran the solver again is seen to.
          points = [(x, y, z) for x in (-0.02, 0.02) for y in (-0.005, 0.005) for z in (-0.005, 0.005)]
          triangles = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
                       (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
          kept = cae_support.Record(request)
          result = kept.result(points, triangles)
          result.field("von_mises", [(p[0] + 0.02) * 5000 for p in points], unit="MPa", quantity="von Mises stress")
          result.field("displacement", [(0, 0, -(p[0] + 0.02) * 20) for p in points], unit="mm", kind="vector")
          result.limit("von_mises", threshold=166.7, peak=200.0, unit="MPa", name="yield strength")
          result.default("von_mises")
          kept.write()
          counted = os.path.join(os.path.dirname(path), "solver-runs.txt")
          runs = 0
          if os.path.exists(counted):
              with open(counted) as f:
                  runs = int(f.read().strip().split("=")[1])
          with open(counted, "w") as f:
              f.write("runs=%d\n" % (runs + 1))
          return {"success": True, "findings": [cae_support.yields(200e6, 166.7e6)]}
      """
    # The model the analysis hands back: the result coloured by PartCAD.
    When I run "pc --no-ansi cae fea -O . :bracket"
    Then a file named "bracket.fea.loaded.glb" should be created
    And a file named "solver-runs.txt" should contain "runs=1"
    # A picture with its legend; then another field, over another range, deformed.
    When I run "pc --no-ansi cae render --fea -t png -O . :bracket"
    Then the command should exit with a status code of "0"
    And a file named "bracket.fea.loaded.png" should be created
    When I run "pc --no-ansi cae render --fea -t png --field displacement --range 0:1 --deformation 5 -O . :bracket"
    Then the command should exit with a status code of "0"
    When I run "pc --no-ansi cae render --fea -t png --range allowable -O . :bracket"
    Then the command should exit with a status code of "0"
    And a file named "solver-runs.txt" should contain "runs=1"
    # A field the result does not hold is refused, naming the ones it does.
    When I run "pc --no-ansi cae render --fea -t png --field strain -O . :bracket"
    Then the command should exit with a status code of "1"
    And STDERR should contain "this result holds no field 'strain'; it holds displacement, von_mises"
    # A range that spans nothing is refused before anything runs.
    When I run "pc --no-ansi cae render --fea -t png --range 5:1 :bracket"
    Then the command should exit with a status code of "2"
    # Every field, for ParaView: written by PartCAD from the result.
    When I run "pc --no-ansi cae export --fea -t vtu -O . :bracket"
    Then the command should exit with a status code of "0"
    And a file named "bracket.fea.loaded.vtu" should contain "UnstructuredGrid"
    And a file named "solver-runs.txt" should contain "runs=1"
