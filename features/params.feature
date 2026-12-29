@cli @pc-params
Feature: `pc params` and `pc sim`

  What an object takes as parameters, and what a simulation engine is and takes.
  Every scenario here reads a declaration and builds nothing: an engine is
  described from its package's `simulation:` section (retired, and still read), and an object's parameters
  from its own `parameters:`.

  Background: Create temporary $HOME and working directory
    Given I am in "/tmp/sandbox/behave" directory
    And I have temporary $HOME in "/tmp/sandbox/home"

  @success @pc-params
  Scenario: `pc params` lists what an object declares, and `pc sim` describes the engine its simulation runs in
    Given a file named "partcad.yaml" with content:
      """
      parts:
        spacer:
          type: basic
          parameters:
            length:
              type: float
              default: 10
              min: 1
              desc: How long it is
            finish:
              type: string
              default: raw
              enum: [raw, anodized]
          cylinder:
            radius: 4
            height: "%length%"
          qual:
            sim:
              stands:
                desc: It does not fall over
                path: :engine
                params:
                  duration: 2
      simulation:
        engine:
          desc: A physics engine
          path: simulate.py
          format: mjcf
          duration: 10.0
          parameters:
            samples:
              type: int
              default: 0
              min: 0
              desc: Frames kept
      """
    When I run "pc --no-ansi params :spacer"
    Then the command should exit with a status code of "0"
    And STDERR should contain "//:spacer: 2 parameter(s):"
    And STDERR should contain "How long it is"
    And STDERR should contain "one of raw, anodized"
    When I run "pc --no-ansi sim params -e :engine"
    Then the command should exit with a status code of "0"
    And STDERR should contain "//:engine: 3 parameter(s):"
    And STDERR should contain "Frames kept"
    When I run "pc --no-ansi sim info :spacer"
    Then the command should exit with a status code of "0"
    And STDERR should contain "INFO: Engine: //:engine (the 'path:' of the simulation 'stands')"
    And STDERR should contain "INFO: Format: mjcf"
    And STDERR should contain "INFO: Simulation: stands"
    When I run "pc --no-ansi sim info -f falls :spacer"
    Then the command should exit with a status code of "2"
    And STDERR should contain "declares no simulation 'falls'"
