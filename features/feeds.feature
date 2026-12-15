@cli @pc-feeds
Feature: A simulation PartCAD draws itself, from the poses its plugin hands over

  A plugin that says `feed: poses` hands PartCAD where every body is, frame by
  frame, as it runs (`partcad_utils.feed`), and PartCAD draws the run itself:
  a video, any one moment from any viewpoint at any size, an animated glTF.
  The frames are the run's, kept in the cache under its key, so another look
  at the same run runs nothing again.

  Nothing here installs a simulator. The package under test declares a plugin
  of its own that writes its frames with the module a plugin's sandbox is
  given (`feed.Producer`), and counts its runs beside the package.

  Background: Create temporary $HOME and working directory
    Given I am in "/tmp/sandbox/behave" directory
    And I have temporary $HOME in "/tmp/sandbox/home"

  @success @pc-qual
  Scenario: A fed run is drawn as a video, again from another viewpoint, and as a glTF, and runs once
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
              falls:
                desc: The block falls
                path: :feeding
                validation: after["bodies"]["subject"]["pos"][2] < 0
      simulation:
        feeding:
          path: feeding_sim.py
          format: stubfmt
          nickname: Feeding simulator
          feed: poses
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
    And a file named "feeding_sim.py" with content:
      """
      import os

      import feed

      # Beside the package, which is where this script is.
      RUNS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sim-runs.txt")


      def pose(k):
          return {"subject": {"pos": [0.0, 0.0, -0.4 * k], "quat": [1.0, 0.0, 0.0, 0.0]}}


      def process(path, request):
          # Counted beside the package, so that a look that ran the
          # simulation again would be seen to.
          runs = 0
          if os.path.exists(RUNS):
              with open(RUNS) as f:
                  runs = int(f.read().strip().split("=")[1])
          with open(RUNS, "w") as f:
              f.write("runs=%d\n" % (runs + 1))
          # One second, at the feed's rate: where the block is, frame by frame,
          # and the ground PartCAD did not draw.
          producer = feed.Producer(request)
          producer.manifest(["subject"], [{"kind": "plane", "origin": [0, 0, -20], "normal": [0, 0, 1]}])
          steps = int(producer.rate)
          for k in range(steps + 1):
              producer.frame(k / producer.rate, pose(k))
          return {
              "success": True,
              "before": {"time": 0.0, "bodies": pose(0)},
              "after": {"time": steps / producer.rate, "bodies": pose(steps)},
          }
      """
    When I run "pc --no-ansi qual sim render -t webm -O . :block"
    Then the command should exit with a status code of "0"
    And a file named "block.falls.webm" should be created
    And a file named "sim-runs.txt" should contain "runs=1"
    # Another viewpoint, size and moment of the same run: drawn from its frames.
    When I run "pc --no-ansi qual sim render -t png --view front --size 320x240 --at 0.5 -O . :block"
    Then the command should exit with a status code of "0"
    And a file named "block.falls.0.5.png" should be created
    And a file named "sim-runs.txt" should contain "runs=1"
    # The run as a glTF: its body moved by its poses.
    When I run "pc --no-ansi qual sim render -t glb -O . :block"
    Then the command should exit with a status code of "0"
    And a file named "block.falls.glb" should be created
    And a file named "sim-runs.txt" should contain "runs=1"
    # Past its end it cannot be drawn, and says how long the run was.
    When I run "pc --no-ansi qual sim render -t png --at 5 :block"
    Then the command should exit with a status code of "1"
    And STDERR should contain "the run is 1.04 s long, so there is no frame at 5 s"
    And a file named "sim-runs.txt" should contain "runs=1"
