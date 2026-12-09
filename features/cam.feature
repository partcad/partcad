@cli @pc-cam
Feature: `pc cam` command

  `pc cam` writes the program a machine cuts an object with. An object opts in
  by declaring a `cam:` section, and that section is the whole of the opt-in:
  with nothing named, every sketch and part of the package that declares one is
  routed and everything else is passed over in silence.

  Background: Create temporary $HOME and working directory
    Given I am in "/tmp/sandbox/behave" directory
    And I have temporary $HOME in "/tmp/sandbox/home"

  # ------------------------------------------------------------------------ #
  # The one scenario that builds geometry                                     #
  # ------------------------------------------------------------------------ #

  # Every scenario here gets a `$HOME` of its own, so every scenario that builds
  # a shape builds a CAD sandbox from nothing -- gigabytes, and minutes of pip.
  # So there is exactly one of those in this feature, and it asks everything
  # that needs a real route in one go: several `When I run` steps against one
  # prepared package share the sandbox the first one paid for.
  @success @pc-cam @pc-cam-route
  Scenario: A part that says how it is cut is routed, and one that does not is passed over
    Given a file named "partcad.yaml" with content:
      """
      parts:
        stock:
          type: build123d
          path: panel.py
        panel:
          type: build123d
          path: panel.py
          manufacturing:
            method: subtractive
            source: stock
            cnc:
              operation: profile
              diameter: 6 mm
              depth_per_pass: 6 mm
              feed: 1200 mm/min
              speed: 18000 rpm
        spacer:
          type: build123d
          path: panel.py
        # A print with no geometry of its own: what the printer makes of the
        # design, until '--materialize' writes it down.
        knob:
          type: basic
          cuboid: [12, 12, 4]
        knob-printed:
          manufacturing:
            method: additive
            source: knob
            fff:
              infill: 20%
        # Etched into the stock along a drawing, with no geometry of its own:
        # 'etching' is a router engraving the drawing's lines 0.001 in deep.
        plate-etched:
          manufacturing:
            method: etching
            source: stock
            instructions: logo
            diameter: 0.3 mm
      sketches:
        logo:
          type: basic
          rectangle:
            side-x: 30
            side-y: 20
      """
    And a file named "panel.py" with content:
      """
      import build123d as bd

      with bd.BuildPart() as result:
          bd.Box(80, 50, 12)

      if "show_object" in locals():
          show_object(result.part.wrapped, name="panel")
      """
    When I run "pc --no-ansi cam"
    Then the command should exit with a status code of "0"
    # The route is named after the object alone -- `panel.nc`, because an object
    # has one route at a time and the extension says what the file is.
    And a file named "panel.nc" should be created
    # G21 is millimetres, M30 ends the program: the file is a program and not a
    # half-written one. `18.000` would be the panel's thickness if the depth had
    # been read from the wrong end -- it is 12 mm, in two 6 mm passes.
    And a file named "panel.nc" should contain "G21"
    And a file named "panel.nc" should contain "M30"
    And a file named "panel.nc" should contain "depth 12.000 in 2 passes"
    # The spindle speed the part named, as an M3/M5 pair.
    And a file named "panel.nc" should contain "M3 S18000"
    # `spacer` declares no `cam:` section, so nothing was produced for it and
    # nothing was said about it.
    And a file named "spacer.nc" should not exist
    And STDERR should contain "panel.nc"
    # The same package, one object at a time.
    When I run "pc --no-ansi cam :panel"
    Then the command should exit with a status code of "0"
    # And as data, which is what something downstream of this would read.
    When I run "pc --no-ansi cam --json :panel"
    Then the command should exit with a status code of "0"
    # The single-quoted step variant, because the text being looked for has
    # double quotes of its own and behave's parser does not read backslash
    # escapes inside a step argument.
    And STDOUT should contain '//builtin/cam:gcode'
    And STDOUT should contain '"operation": "profile"'
    # Naming an object that declares nothing is an error, because naming one is
    # asking about it -- unlike the silence it earns in a whole-package run.
    When I run "pc --no-ansi cam --json :spacer"
    Then the command should exit with a status code of "1"
    And STDERR should contain "says nothing about being cut"
    # And the array is printed even so. A failure must not swallow the record of
    # what *was* produced -- here there is nothing, but the same path carries
    # the nineteen routes that worked when the twentieth object is misconfigured.
    And STDOUT should contain "[]"
    # A name nothing resolves to is a failure of the object the user typed, not
    # an empty success: the array prints, and the command still exits non-zero.
    When I run "pc --no-ansi cam :nosuchpart"
    Then the command should exit with a status code of "1"
    And STDERR should contain "No route was produced for"
    # A printer is routed like a router, layer by layer, with the filament each
    # move feeds; and '--materialize' writes what following the route makes --
    # the print, empty inside but for its infill -- into the part's own file,
    # which is from then on what the part is.
    When I run "pc --no-ansi cam --materialize :knob-printed"
    Then the command should exit with a status code of "0"
    And a file named "knob-printed.nc" should contain "M83"
    And a file named "knob-printed.brep" should be created
    And STDERR should contain "Materialized"
    And STDERR should contain "knob-printed.brep"
    # And it is checked against what the printer makes, which it is.
    When I run "pc --no-ansi qual test -f materialize :knob-printed"
    Then the command should exit with a status code of "0"
    # An etching is routed as the engraving it stands for: along the drawing's
    # lines themselves, a thousandth of an inch (0.0254 mm) into the top of the
    # stock, in one pass. And what that leaves of the stock is the part.
    When I run "pc --no-ansi cam --materialize :plate-etched"
    Then the command should exit with a status code of "0"
    And a file named "plate-etched.nc" should contain "operation: engrave climb"
    And a file named "plate-etched.nc" should contain "depth 0.025 in 1 passes"
    And a file named "plate-etched.brep" should be created

  # ------------------------------------------------------------------------ #
  # Everything below is settled by the declaration alone                      #
  # ------------------------------------------------------------------------ #

  # No geometry is built for any of these: `Shape.route_async()` reads the
  # object's section before it asks for the shape, so a section that cannot be
  # read costs nothing at all. That is what makes them cheap enough to have.

  @success @pc-cam
  Scenario: A package where nothing says how it is made says so rather than saying nothing
    Given a file named "partcad.yaml" with content:
      """
      parts:
        panel:
          type: build123d
          path: panel.py
      """
    And a file named "panel.py" with content:
      """
      import build123d as bd

      with bd.BuildPart() as result:
          bd.Box(10, 10, 10)

      if "show_object" in locals():
          show_object(result.part.wrapped, name="panel")
      """
    When I run "pc --no-ansi cam"
    Then the command should exit with a status code of "0"
    # Saying nothing would look exactly like a route that went somewhere the
    # user did not notice.
    And STDERR should contain "declares how it is made, so no route was produced"

  @success @pc-cam
  Scenario: An engraving that does not say how deep is refused rather than cut through
    Given a file named "partcad.yaml" with content:
      """
      parts:
        stock:
          type: build123d
          path: panel.py
        nameplate:
          type: build123d
          path: panel.py
          manufacturing:
            method: engraving
            source: stock
            cnc:
              diameter: 0.5 mm
      """
    And a file named "panel.py" with content:
      """
      import build123d as bd

      with bd.BuildPart() as result:
          bd.Box(10, 10, 10)

      if "show_object" in locals():
          show_object(result.part.wrapped, name="panel")
      """
    When I run "pc --no-ansi cam :nameplate"
    Then the command should exit with a status code of "1"
    # Without a depth the router would go through the stock, which is a cut
    # and not an engraving: so it is not routed at all.
    And STDERR should contain ":nameplate: 'method: engraving' says how deep it goes"
    And a file named "nameplate.nc" should not exist

  @success @pc-cam
  Scenario: A value that cannot be read as a length is refused, by object and by key
    Given a file named "partcad.yaml" with content:
      """
      parts:
        stock:
          type: build123d
          path: panel.py
        panel:
          type: build123d
          path: panel.py
          manufacturing:
            method: subtractive
            source: stock
            cnc:
              diameter: six millimetres
      """
    And a file named "panel.py" with content:
      """
      import build123d as bd

      with bd.BuildPart() as result:
          bd.Box(10, 10, 10)

      if "show_object" in locals():
          show_object(result.part.wrapped, name="panel")
      """
    When I run "pc --no-ansi cam"
    Then the command should exit with a status code of "1"
    # Named, because a run over a package prints one line per object and a
    # sentence with no address on it is one nobody can act on.
    And STDERR should contain ":panel: 'cnc: diameter:' is not a length"

  @success @pc-cam
  Scenario: A key that is not a job parameter is refused rather than ignored
    Given a file named "partcad.yaml" with content:
      """
      parts:
        stock:
          type: build123d
          path: panel.py
        panel:
          type: build123d
          path: panel.py
          manufacturing:
            method: subtractive
            source: stock
            cnc:
              diameter: 6 mm
              toool: 3 mm
      """
    And a file named "panel.py" with content:
      """
      import build123d as bd

      with bd.BuildPart() as result:
          bd.Box(10, 10, 10)

      if "show_object" in locals():
          show_object(result.part.wrapped, name="panel")
      """
    When I run "pc --no-ansi cam"
    Then the command should exit with a status code of "1"
    # A closed set of keys is what turns a typo into a sentence instead of a
    # route cut to a default nobody chose.
    And STDERR should contain "'cnc:' does not take toool"

  @success @pc-cam
  Scenario: An implementation nothing declares is a configuration to correct
    Given a file named "partcad.yaml" with content:
      """
      parts:
        stock:
          type: build123d
          path: panel.py
        panel:
          type: build123d
          path: panel.py
          manufacturing:
            method: subtractive
            source: stock
            cnc:
              diameter: 6 mm
              implementation: //nowhere:gcode
      """
    And a file named "panel.py" with content:
      """
      import build123d as bd

      with bd.BuildPart() as result:
          bd.Box(10, 10, 10)

      if "show_object" in locals():
          show_object(result.part.wrapped, name="panel")
      """
    When I run "pc --no-ansi cam"
    Then the command should exit with a status code of "1"
    And STDERR should contain "The package implementing 'cam' is not found"

  @success @pc-cam @pc-qual-test
  Scenario: `pc qual test -f cam` is the route check and applies only where a cut is declared
    # The check that used to answer to this name is `manufacturability` now.
    # This one produces the route and sees whether one comes back, so a package
    # that declares no `cam:` anywhere pays nothing for it -- which is what this
    # scenario is: no geometry is built, and the run is seconds.
    Given a file named "partcad.yaml" with content:
      """
      parts:
        stock:
          type: build123d
          path: panel.py
        panel:
          type: build123d
          path: panel.py
          manufacturing:
            method: subtractive
            source: stock
            cnc:
              toool: 3 mm
      """
    And a file named "panel.py" with content:
      """
      import build123d as bd

      with bd.BuildPart() as result:
          bd.Box(10, 10, 10)

      if "show_object" in locals():
          show_object(result.part.wrapped, name="panel")
      """
    When I run "pc --no-ansi qual test -f cam"
    Then the command should exit with a status code of "1"
    And STDERR should contain "cam: 'cnc:' does not take toool"
