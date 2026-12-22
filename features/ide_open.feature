@cli @pc-ide-open
Feature: `pc ide open` and `pc adhoc ide open` commands

  Background: Create temporary $HOME and working directory
    Given I am in "/tmp/sandbox/behave" directory
    And I have temporary $HOME in "/tmp/sandbox/home"

  @failure @pc-ide-open
  Scenario: An unknown application is refused, and the known ones are named
    # Checked before anything is looked for, so this says the same thing on
    # every machine -- including one that has FreeCAD installed, where the
    # scenarios below must still not open a window.
    When I run "pc --no-ansi adhoc ide open --with solidworks cube.step"
    Then the command should exit with a non-zero status code
    And OUTPUT should contain "Unknown application"
    And OUTPUT should contain "freecad"
    And OUTPUT should contain "kicad"
    And OUTPUT should contain "blender"

  @failure @pc-ide-open
  Scenario: A simulator is not known until the package that owns it is imported
    # `gazebo` and `mujoco` are declared by `partcad/partcad-sim-gazebo` and
    # `partcad/partcad-sim-mujoco`, beside the scene format, the exporter, the
    # reader and the simulator for that engine. This workspace imports neither,
    # so `pc adhoc ide open` has never heard of them -- which is the same answer
    # it gives for any other application it was not taught, and not a special case.
    When I run "pc --no-ansi adhoc ide open --with mujoco stack.xml"
    Then the command should exit with a non-zero status code
    And OUTPUT should contain "Unknown application"

  @failure @pc-ide-open
  Scenario: A file that is not there is reported rather than opened
    Given a file named "cube.step" does not exist
    When I run "pc --no-ansi adhoc ide open cube.step"
    Then the command should exit with a non-zero status code
    And OUTPUT should contain "No such file"

  @failure @pc-ide-open
  Scenario: The reason survives --json, which the editor reads
    # A failure exits non-zero *and* prints the reason as JSON: the message is
    # the whole answer (what to install, how to allow a container), and the
    # VS Code extension's "Open in..." menu has nothing else to show the user.
    Given a file named "cube.step" does not exist
    When I run "pc --no-ansi adhoc ide open --json cube.step"
    Then the command should exit with a non-zero status code
    And STDOUT should contain '"ok": false'
    And STDOUT should contain "No such file"

  @failure @pc-ide-open
  Scenario: A board that is not there is reported rather than opened in KiCad
    Given a file named "pcb.kicad_pro" does not exist
    When I run "pc --no-ansi adhoc ide open --with kicad pcb.kicad_pro"
    Then the command should exit with a non-zero status code
    And OUTPUT should contain "No such file"

  @failure @pc-ide-open
  Scenario: A part that is not there is reported rather than opened in Blender
    Given a file named "cube.stl" does not exist
    When I run "pc --no-ansi adhoc ide open --with blender cube.stl"
    Then the command should exit with a non-zero status code
    And OUTPUT should contain "No such file"

  @failure @pc-ide-open
  Scenario: The declared type is an option, and it is checked with the rest
    # The VS Code extension passes it for every object it opens; a `pc` that did
    # not accept it would fail as a usage error rather than for the reason here.
    Given a file named "cube.py" does not exist
    When I run "pc --no-ansi adhoc ide open --with blender --type cadquery cube.py"
    Then the command should exit with a non-zero status code
    And OUTPUT should contain "No such file"

  @failure @pc-ide-open
  Scenario: A script whose type cannot be told from its name says what to pass
    # Blender reads meshes, so this file has to be converted -- and converting
    # it means running it, as one of the three kinds of script a '.py' can be.
    # Refused here, before a daemon is asked to guess, and no window is opened.
    # Read as JSON, which is one unwrapped line: the error panel `pc` draws
    # otherwise wraps to the terminal's width, and a message split across two
    # lines is not one a scenario can look for.
    When I run "pc --no-ansi adhoc ide open --json --with blender $PARTCAD_ROOT/examples/produce_part_cadquery_primitive/cylinder.py"
    Then the command should exit with a non-zero status code
    And STDOUT should contain "--type"
    And STDOUT should contain "cadquery"

  @failure @pc-ide-open
  Scenario: An ASSY file is refused by name rather than sent to be refused
    # There is no package around an ad-hoc file to resolve an ASSY against, so
    # `pc adhoc ide open` says so itself instead of asking the daemon to convert
    # it -- and names `pc ide open`, which has the package.
    When I run "pc --no-ansi adhoc ide open --json --with blender $PARTCAD_ROOT/examples/produce_scene_assy/bench.assy"
    Then the command should exit with a non-zero status code
    And STDOUT should contain "only means anything inside a package"
    And STDOUT should contain "pc design export"

  @failure @pc-ide-open
  Scenario: A file handed to `pc ide open` is still opened as a file, with a note
    # What an editor older than `pc adhoc ide open` runs. The note is on stderr,
    # where the JSON the editor reads on stdout is left alone.
    Given a file named "cube.step" does not exist
    When I run "pc --no-ansi ide open --json cube.step"
    Then the command should exit with a non-zero status code
    And STDOUT should contain '"ok": false'
    And STDOUT should contain "No such file"
    And STDERR should contain "pc adhoc ide open cube.step"

  @failure @pc-ide-open
  Scenario: An unknown application is refused before an object's name is looked up
    When I run "pc --no-ansi ide open --with solidworks cube"
    Then the command should exit with a non-zero status code
    And OUTPUT should contain "Unknown application"

  @failure @pc-ide-open
  Scenario: A name no package declares is reported as not found
    # The daemon is asked which object the name is (`object.source`); nothing
    # is opened when it is none.
    Given a file named "partcad.yaml" with content:
      """
      parts: {}
      """
    When I run "pc --no-ansi ide open --json nothing"
    Then the command should exit with a non-zero status code
    And STDOUT should contain '"ok": false'
    And STDOUT should contain '"object": "nothing"'
    And STDOUT should contain "not found"

  @success @pc-ide-open
  Scenario: The applications that can be named are listed, and nothing is opened
    When I run "pc --no-ansi ide open --list-supported"
    Then the command should exit with a status code of "0"
    And OUTPUT should contain "freecad (FreeCAD)"
    And OUTPUT should contain "kicad (KiCad)"
    And OUTPUT should contain "blender (Blender)"
    And OUTPUT should contain "declared by: //builtin/open"

  @success @pc-ide-open
  Scenario: The same list, as JSON, from either command
    When I run "pc --no-ansi adhoc ide open --list-supported --json"
    Then the command should exit with a status code of "0"
    And STDOUT should contain '"applications": ['
    And STDOUT should contain '"name": "freecad"'
