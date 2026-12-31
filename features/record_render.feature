@cli @pc-record-render
Feature: `pc cae render` and `pc qual sim render`

  A render of what a run left: a picture of an analysis's result with its
  legend, and a simulation's run on one sheet or one frame of it. Each is drawn
  from the run's record by a file type of `analysis: render:` or `analysis: multibody: render:`
  in `//builtin/render`, and the run is the one `pc cae fea` and `pc qual test
  --simulation` make, read back from the cache: looking at it from elsewhere
  runs nothing again.

  Nothing here installs a solver or a simulator. The package under test
  declares an analysis implementation and a simulation plugin of its own -- the
  supported way to write one, and the only way to exercise the whole path
  without a solver, a simulator and a network beyond pip.

  Background: Create temporary $HOME and working directory
    Given I am in "/tmp/sandbox/behave" directory
    And I have temporary $HOME in "/tmp/sandbox/home"

  @success @pc-cae
  Scenario: A result is drawn with its legend, from any viewpoint, and its solver runs once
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
              desc: The bracket pulled past its yield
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
          # A result as a solver leaves one: a surface coloured by a field,
          # written by PartCAD's own writer, and a finding with its numbers.
          # Each run is counted beside the model, so that a render that ran
          # the solver again would be seen to.
          points = [(x, y, z) for x in (-0.02, 0.02) for y in (-0.005, 0.005) for z in (-0.005, 0.005)]
          triangles = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
                       (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
          cae_support.write_glb(path, points, triangles, [p[0] for p in points])
          counted = os.path.join(os.path.dirname(path), "solver-runs.txt")
          runs = 0
          if os.path.exists(counted):
              with open(counted) as f:
                  runs = int(f.read().strip().split("=")[1])
          with open(counted, "w") as f:
              f.write("runs=%d\n" % (runs + 1))
          return {
              "success": True,
              "findings": [cae_support.yields(412e6, 250e6)],
          }
      """
    When I run "pc --no-ansi cae render --fea -t png -O . :bracket"
    # A render judges nothing: the finding is what its legend says.
    Then the command should exit with a status code of "0"
    And a file named "bracket.fea.loaded.png" should be created
    And a file named "solver-runs.txt" should contain "runs=1"
    # Another viewpoint, size and legend: drawn again, and solved once.
    When I run "pc --no-ansi cae render --fea -t png --view front --size 400x300 --no-legend -O . :bracket"
    Then the command should exit with a status code of "0"
    And a file named "solver-runs.txt" should contain "runs=1"
    # The coloured model itself.
    When I run "pc --no-ansi cae render --fea -t glb -O . :bracket"
    Then the command should exit with a status code of "0"
    And a file named "bracket.fea.loaded.glb" should be created
    # A type nothing declares, refused with the ones there are.
    When I run "pc --no-ansi cae render --fea -t vtu :bracket"
    Then the command should exit with a status code of "2"
    # The list wraps in the error box: its start, and its last names.
    And STDERR should contain "'vtu' is no render type of an analysis's result: asf, avi, glb, jpeg"
    And STDERR should contain "png, qt, webm, wmv"

  @success @pc-qual
  Scenario: A run is drawn on one sheet and as one frame, and another viewpoint is refused
    Given a file named "partcad.yaml" with content:
      """
      parts:
        block:
          type: basic
          cylinder:
            radius: 5
            height: 10
          qual:
            sim:
              stays:
                desc: The block stays where it was put
                path: :stub
                validation: after["z"] > 5
      analysis:
        stub:
          kind: multibody
          path: stub_sim.py
          format: stubfmt
          nickname: Stub simulator
          pythonRequirements:
            - pillow==12.2.0
      export:
        stubfmt:
          path: write_scene.py
          extension: txt
      """
    And a file named "write_scene.py" with content:
      """
      def process(path, request):
          with open(path, "w") as f:
              f.write("a scene for the stub\n")
          return {"success": True}
      """
    And a file named "stub_sim.py" with content:
      """
      import os


      def process(path, request):
          # What a plugin leaves: the two pictures, red before and blue after,
          # in its run directory, named in its answer.
          from PIL import Image

          Image.new("RGB", (160, 120), (220, 30, 30)).save(os.path.join(path, "snapshot-before.png"))
          Image.new("RGB", (160, 120), (30, 30, 220)).save(os.path.join(path, "snapshot-after.png"))
          return {
              "success": True,
              "before": {"time": 0.0, "z": 10.0},
              "after": {"time": 2.0, "z": 9.9},
              "snapshots": {"before": "snapshot-before.png", "after": "snapshot-after.png"},
          }
      """
    When I run "pc --no-ansi qual sim render -t png -O . :block"
    Then the command should exit with a status code of "0"
    And a file named "block.stays.png" should be created
    When I run "pc --no-ansi qual sim render -t png --at after -O . :block"
    Then the command should exit with a status code of "0"
    And a file named "block.stays.after.png" should be created
    # Pictures of a run are picked from what it recorded, not drawn again: a
    # viewpoint no run of it is recorded from is refused, naming the one it is.
    When I run "pc --no-ansi qual sim render -t png --view front :block"
    Then the command should exit with a status code of "2"
    And STDERR should contain "the run is recorded from one viewpoint"
