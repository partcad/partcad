@cli @pc-cae
Feature: `pc cae` command

  `pc cae fea` and `pc cae cfd` put a part's own questions to a solver. The part
  says what holds it and what it carries, in a section named after the analysis,
  because that is a property of the part rather than of whoever analyses it --
  as a map of named scenarios, one per question of that kind it is asked.
  PartCAD ships no solver: the implementation is a package, declared in an `analysis:`
  section exactly as an export or a render implementation is declared in its own.

  That last fact is what this feature is built around. Nothing here installs
  CalculiX or reaches the index -- the package under test declares an
  implementation **of its own**, which is a supported way to write one and the
  only way to exercise the whole path without a solver, a network and a
  container runtime.

  Background: Create temporary $HOME and working directory
    Given I am in "/tmp/sandbox/behave" directory
    And I have temporary $HOME in "/tmp/sandbox/home"

  # ------------------------------------------------------------------------ #
  # The one scenario that builds geometry                                     #
  # ------------------------------------------------------------------------ #

  # Every scenario gets a `$HOME` of its own, so every scenario that builds a
  # shape builds a CAD sandbox from nothing. There is exactly one of those here,
  # and it asks everything that needs a real run in one go: the later `When I
  # run` steps share the sandbox the first one paid for.
  @success @pc-cae @pc-cae-analyze
  Scenario: Every scenario's boundary conditions reach the implementation, and their findings come back
    Given a file named "partcad.yaml" with content:
      """
      # Pinned because the implementation below runs through the same sandbox
      # the part is built in, and the meta-wrapper that starts it imports OCP.
      # An implementation that declared nothing would be run in a bare
      # interpreter and would fail on that import rather than on anything about
      # this test. These are the versions `partcad.sandbox_versions` pins.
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
            # Two scenarios of one analysis, each under a name of its own.
            loaded:
              # ':fea' is this package's own `analysis: fea:` below. A scenario
              # naming its own implementation is the documented way to say
              # which solver it was written against, and here it is what
              # removes the network.
              implementation: ":fea"
              fix:
                - anchor
              load:
                anchor: 5 kg
            doubled:
              implementation: ":fea"
              fix:
                - anchor
              load:
                anchor: 10 kg
              # What the answer has to be, over what the implementation
              # measured: the load it was handed arrived, and the peak stress
              # stays under 30 MPa.
              validation: reaction >= 95 and peak_von_mises <= 30
      analysis:
        fea:
          path: solve.py
          extension: txt
          mesh_size: 0.05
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
      import json


      def process(path, request):
          # A real solver would mesh and solve. This writes down what crossed
          # into the sandbox instead, so the test can hold the plumbing to what
          # it promised: which analysis, what the part declared, and where the
          # conditions landed.
          #
          # Written as plain `key=value` lines rather than as JSON because the
          # step that reads a file back takes its needle in double quotes, and
          # behave does not read backslash escapes inside a step argument.
          boundary = request.get("boundary") or []
          with open(path, "w") as model:
              model.write("analysis=%s\n" % request.get("analysis"))
              model.write("fix=%s\n" % json.dumps(request.get("fix"), sort_keys=True))
              model.write("load=%s\n" % json.dumps(request.get("load"), sort_keys=True))
              model.write("ports=%d\n" % len(boundary))
              model.write("mesh_size=%s\n" % request.get("mesh_size"))
              for record in boundary:
                  model.write("port=%s/%s\n" % (record.get("interface"), record.get("instance") or ""))
          # What it measured, under PartCAD's names and in its units: the
          # fixtures hold the part with the whole of what it carries, and a
          # peak stress that rises as the mesh is refined, the way one at a
          # sharp corner does -- which is what lets '-I' move it.
          loads = request.get("load") or {}
          reaction = sum(value for instances in loads.values() for value in instances.values())
          measurements = {"reaction": reaction, "peak_von_mises": 1.0 / float(request.get("mesh_size"))}
          return {"success": True, "exception": None, "findings": [], "measurements": measurements}
      """
    When I run "pc --no-ansi cae fea :bracket"
    # No findings is a pass, and a pass exits 0 so the command can gate a script.
    Then the command should exit with a status code of "0"
    # Every scenario ran, each writing a model named after the analysis and the
    # scenario as well as the object: a part has as many results as it has
    # scenarios, so 'bracket.fea.txt' would be overwritten by the second.
    And a file named "bracket.fea.loaded.txt" should be created
    And a file named "bracket.fea.doubled.txt" should be created
    And STDERR should contain "FEA 'loaded' found nothing to report"
    And STDERR should contain "FEA 'doubled' found nothing to report"
    # The scenario that says what its answer has to be is judged by that, and
    # says so with the numbers it was judged on.
    And STDERR should contain "FEA 'doubled' ran, and its 'validation' holds"
    And STDERR should contain "reaction: 98 N"
    And STDERR should contain "peak_von_mises: 20 MPa"
    # Which analysis the implementation was run for: the file type is called
    # `fea` here too, but what decides this is the command that was run.
    And a file named "bracket.fea.loaded.txt" should contain "analysis=fea"
    # What each scenario declared, converted. A bare number is a mass in
    # kilograms and is weighed into newtons at 9.8 N/kg, so `5 kg` arrives as
    # 49.0 and not as 5 -- the one step of this plumbing that silently changes a
    # number -- and each scenario's own load reached its own run.
    And a file named "bracket.fea.loaded.txt" should contain "49.0"
    And a file named "bracket.fea.doubled.txt" should contain "98.0"
    # And where the conditions landed: the part names an interface, and a solver
    # needs a coordinate frame, so PartCAD resolves one into the other with the
    # very lookup `pc render --with-ports` draws.
    And a file named "bracket.fea.loaded.txt" should contain "ports=1"
    And a file named "bracket.fea.loaded.txt" should contain "port=//:anchor"
    # `--json` prints the findings array itself, for whatever comes next, and
    # `-f` runs the one scenario named. A clean run prints `[]` rather than the
    # numbers.
    When I run "pc --no-ansi cae fea -f doubled --json :bracket"
    Then the command should exit with a status code of "0"
    And STDOUT should contain "[]"
    # The implementation's own parameter is handed over at its declared default,
    # and '-I' sets it for one run -- read as the number it is declared as.
    And a file named "bracket.fea.loaded.txt" should contain "mesh_size=0.05"
    When I run "pc --no-ansi cae fea -f loaded -I mesh_size=0.02 :bracket"
    Then the command should exit with a status code of "0"
    And a file named "bracket.fea.loaded.txt" should contain "mesh_size=0.02"
    # On the finer mesh the peak is 50 MPa, past the 30 the scenario holds the
    # part to: the answer is "no" with nothing found, and the validation that
    # does not hold is listed among the findings '--json' prints.
    When I run "pc --no-ansi cae fea -f doubled -I mesh_size=0.02 --json :bracket"
    Then the command should exit with a status code of "1"
    And STDOUT should contain "The 'validation' does not hold: peak_von_mises <= 30"
    # The same part, asked the other question. It declares no `cfd:` section, so
    # there is nothing to analyse and saying so is the answer.
    When I run "pc --no-ansi cae cfd :bracket"
    Then the command should exit with a status code of "2"
    And STDERR should contain "declares no 'cfd:' section"

  # ------------------------------------------------------------------------ #
  # Everything below is settled by the declaration alone                      #
  # ------------------------------------------------------------------------ #

  # `Shape.analyze_async()` reads the part's own section before it asks for the
  # shape or for a solver, so a section that cannot be read costs no geometry
  # and no sandbox at all. That is what makes these cheap enough to have.

  @success @pc-cae
  Scenario: A part that declares nothing is told so rather than analysed
    Given a file named "partcad.yaml" with content:
      """
      parts:
        bracket:
          type: build123d
          path: bracket.py
      """
    And a file named "bracket.py" with content:
      """
      import build123d as bd

      with bd.BuildPart() as result:
          bd.Box(10, 10, 10)

      if "show_object" in locals():
          show_object(result.part.wrapped, name="bracket")
      """
    When I run "pc --no-ansi cae fea :bracket"
    # A usage error, because it is the user's question that does not apply
    # rather than the machinery failing.
    Then the command should exit with a status code of "2"
    And STDERR should contain "declares no 'fea:' section, so there is nothing to analyse"

  @success @pc-cae
  Scenario: A scenario that declares neither `fix:` nor `load:` is not a boundary condition
    Given a file named "partcad.yaml" with content:
      """
      parts:
        bracket:
          type: build123d
          path: bracket.py
          fea:
            silent:
              desc: A scenario that says nothing a solver can be told
      """
    And a file named "bracket.py" with content:
      """
      import build123d as bd

      with bd.BuildPart() as result:
          bd.Box(10, 10, 10)

      if "show_object" in locals():
          show_object(result.part.wrapped, name="bracket")
      """
    When I run "pc --no-ansi cae fea :bracket"
    # The scenario did not run, and says which scenario and why; a part with
    # several would have had the others run all the same.
    Then the command should exit with a status code of "1"
    And STDERR should contain "'fea: silent:' declares neither 'fix:' nor 'load:'"
    And STDERR should contain "1 of 1 FEA scenario(s) did not run"

  @success @pc-cae
  Scenario: A key `fea:` does not take is refused rather than passed to a solver
    # Written in the unnamed form a section had before scenarios, which is
    # still read -- as one scenario named 'default' -- and refused the same way.
    Given a file named "partcad.yaml" with content:
      """
      parts:
        bracket:
          type: build123d
          path: bracket.py
          fea:
            fix: [anchor]
            outlet: [anchor]
      """
    And a file named "bracket.py" with content:
      """
      import build123d as bd

      with bd.BuildPart() as result:
          bd.Box(10, 10, 10)

      if "show_object" in locals():
          show_object(result.part.wrapped, name="bracket")
      """
    When I run "pc --no-ansi cae fea :bracket"
    Then the command should exit with a status code of "1"
    # `outlet:` is CFD's and only CFD's: a stress analysis has nothing to let
    # out, and accepting the word here would let a part say something that reads
    # as a boundary condition and is not one.
    And STDERR should contain "'fea:' does not take outlet"
    # And the form it is written in is said to be on its way out.
    And STDERR should contain "deprecated"

  @success @pc-cae
  Scenario: A load that is neither a force nor a mass is refused, naming what it may be
    Given a file named "partcad.yaml" with content:
      """
      parts:
        bracket:
          type: build123d
          path: bracket.py
          fea:
            hooked:
              fix: [anchor]
              load:
                hook: quite a lot
      """
    And a file named "bracket.py" with content:
      """
      import build123d as bd

      with bd.BuildPart() as result:
          bd.Box(10, 10, 10)

      if "show_object" in locals():
          show_object(result.part.wrapped, name="bracket")
      """
    When I run "pc --no-ansi cae fea :bracket"
    Then the command should exit with a status code of "1"
    And STDERR should contain "'fea: hooked: load: hook:' is not a force or a mass"

  @success @pc-cae
  Scenario: An implementation nothing declares is a configuration to correct
    Given a file named "partcad.yaml" with content:
      """
      parts:
        bracket:
          type: build123d
          path: bracket.py
          fea:
            loaded:
              implementation: //nowhere:fea
              fix: [anchor]
              load:
                hook: 5 kg
      """
    And a file named "bracket.py" with content:
      """
      import build123d as bd

      with bd.BuildPart() as result:
          bd.Box(10, 10, 10)

      if "show_object" in locals():
          show_object(result.part.wrapped, name="bracket")
      """
    When I run "pc --no-ansi cae fea :bracket"
    Then the command should exit with a status code of "1"
    And STDERR should contain "The package implementing 'fea' is not found"

  @success @pc-cae
  Scenario: A scenario the part does not declare is refused, naming those it does
    Given a file named "partcad.yaml" with content:
      """
      parts:
        bracket:
          type: build123d
          path: bracket.py
          fea:
            loaded:
              fix: [anchor]
              load:
                anchor: 5 kg
            dropped:
              fix: [anchor]
      """
    And a file named "bracket.py" with content:
      """
      import build123d as bd

      with bd.BuildPart() as result:
          bd.Box(10, 10, 10)

      if "show_object" in locals():
          show_object(result.part.wrapped, name="bracket")
      """
    When I run "pc --no-ansi cae fea -f heavier :bracket"
    Then the command should exit with a status code of "2"
    And STDERR should contain "declares no FEA scenario 'heavier'. It declares: loaded, dropped"

  @success @pc-cae @pc-qual-test
  Scenario: `pc qual test -f fea` applies only to a part that declares the section
    # The gate is the whole cost model: a `pc qual test -r` over a package tree must
    # not start a solver for every bolt in it. This package declares no `fea:`
    # anywhere, so the check is not applicable, nothing is built, and the run is
    # seconds rather than minutes.
    Given a file named "partcad.yaml" with content:
      """
      parts:
        bracket:
          type: build123d
          path: bracket.py
      """
    And a file named "bracket.py" with content:
      """
      import build123d as bd

      with bd.BuildPart() as result:
          bd.Box(10, 10, 10)

      if "show_object" in locals():
          show_object(result.part.wrapped, name="bracket")
      """
    When I run "pc --no-ansi qual test -f fea"
    Then the command should exit with a status code of "0"

  @failure @pc-cae @pc-cae-multibody
  Scenario: `pc cae multibody` runs what an object does in a world, and names an engine nobody declares
    # A simulation is an analysis: a scenario of 'multibody:', and of 'qual: sim:'
    # as it was declared before, are both what it runs. Each names an engine the
    # package does not declare, so nothing is built -- no scene, no sandbox.
    Given a file named "partcad.yaml" with content:
      """
      parts:
        block:
          type: step
          path: block.step
          multibody:
            stands:
              implementation: :nosuch
              validation: after["bodies"]["block"]["pos"][2] > 5.0
          qual:
            sim:
              slides:
                path: :nosuch
                validation: after["bodies"]["block"]["pos"][0] > 5.0
      """
    And a file named "block.step" with content:
      """
      ISO-10303-21;
      HEADER;
      ENDSEC;
      DATA;
      ENDSEC;
      END-ISO-10303-21;
      """
    When I run "pc --no-ansi cae multibody block"
    Then the command should exit with a status code of "1"
    And STDERR should contain "MULTIBODY 'stands' could not be run"
    And STDERR should contain "MULTIBODY 'slides' could not be run"
    And STDERR should contain "declares no simulation 'nosuch'"
    And STDERR should contain "2 of 2 multibody scenario(s) did not run"
    When I run "pc --no-ansi cae dynamic block"
    Then the command should exit with a status code of "2"
    And STDERR should contain "declares no 'dynamic:' section"

  @success @pc-cae @pc-cae-params
  Scenario: `pc cae params` lists what the implementation declares, and `-I` refuses a name it does not
    Given a file named "partcad.yaml" with content:
      """
      parts:
        bracket:
          type: build123d
          path: bracket.py
          fea:
            loaded:
              implementation: ":fea"
              fix:
                - anchor
      analysis:
        fea:
          path: solve.py
          extension: txt
          mesh_size: 0.05
          parameters:
            order:
              type: int
              default: 2
              min: 1
              max: 2
              desc: The element order
      """
    # Never built: the scenario's declaration is all that is read.
    And a file named "bracket.py" with content:
      """
      import build123d as bd

      show_object(bd.Box(40, 10, 10).wrapped, name="bracket")
      """
    When I run "pc --no-ansi cae params fea -i :fea"
    Then the command should exit with a status code of "0"
    And STDERR should contain "//:fea: 3 parameter(s):"
    And STDERR should contain "mesh_size"
    And STDERR should contain "min 1; max 2"
    And STDERR should contain "The element order"
    # Through the scenario's own `implementation:`, as `pc cae fea` would run it.
    When I run "pc --no-ansi cae params fea :bracket"
    Then the command should exit with a status code of "0"
    And STDERR should contain "The element order"
    # Everything about it: who runs the analysis and why, what that is, and the
    # part's scenarios.
    When I run "pc --no-ansi cae info fea :bracket"
    Then the command should exit with a status code of "0"
    And STDERR should contain "INFO: Analysis: fea, run by //:fea (the 'implementation:' of the scenario 'loaded')"
    And STDERR should contain "INFO: Extension: txt"
    And STDERR should contain "INFO: Scenario: loaded"
    # Refused before the part is built or a solver asked: the run did not happen.
    When I run "pc --no-ansi cae fea -I mesh_sise=0.02 :bracket"
    Then the command should exit with a status code of "1"
    And STDERR should contain "declares no parameter 'mesh_sise'"
    When I run "pc --no-ansi cae fea -I order=3 :bracket"
    Then the command should exit with a status code of "1"
    And STDERR should contain "its 'max' is 2"
