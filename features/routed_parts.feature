@cli @routed-parts
Feature: Routed parts

  # A cable is placed by the assembly's 'route:' and built along it (issue
  # #975). A route is planned from the frames of its ends, the ports it passes
  # through and its 'via' points without building anything, so the scenarios
  # that check a route ('-f route') cost no sandbox. Building the cable, and
  # checking it for interference, do: those are the first and the last here.
  # The package is not one to be made, as an example's is not: placed by
  # coordinates, its parts would otherwise fail what an assembly to be made has
  # to say about how it is held together and where its parts come from.

  Background: A cable from a socket up through a panel's grommet
    Given I am in "/tmp/sandbox/behave" directory
    And I have temporary $HOME in "/tmp/sandbox/home"
    And a file named "partcad.yaml" with content:
      """
      manufacturable: false

      parts:
        socket:
          type: basic
          cuboid: 10
          ports:
            out: [[0, 0, 5], [1, 0, 0], 180]
        panel:
          type: basic
          cuboid: [120, 60, 4]
          ports:
            grommet: [[0, 0, 0], [0, 0, 1], 0]
        cable:
          type: routed
          diameter: 2
          length: 120
      assemblies:
        rig:
          type: assy
          path: rig.assy
      """
    And a file named "rig.assy" with content:
      """
      links:
        - part: socket
          location: [[0, 0, -5], [0, 0, 1], 0]
        - part: panel
          location: [[0, 0, 40], [0, 0, 1], 0]
        - part: cable
          route:
            ends:
              - connectPorts: {name: socket, to: out}
              - location: [[0, 0, 100], [1, 0, 0], 180]
            through:
              - connectPorts: {name: panel, to: grommet, how: {snapIn: true, pushDistance: 3}}
      """

  @success @pc-export @pc-qual-test
  Scenario: The cable is built along its route and the assembly qualifies
    When I run "pc qual test rig"
    Then the command should exit with a status code of "0"
    When I run "pc export -t step rig"
    Then the command should exit with a status code of "0"
    And a file named "rig.step" should exist

  @success @pc-qual-test
  Scenario: Moving an end by its location routes the cable again
    When I run "pc qual test -f route rig"
    Then the command should exit with a status code of "0"
    When a file named "rig.assy" is written with content:
      """
      links:
        - part: socket
          location: [[0, 0, -5], [0, 0, 1], 0]
        - part: panel
          location: [[0, 0, 40], [0, 0, 1], 0]
        - part: cable
          route:
            ends:
              - connectPorts: {name: socket, to: out}
              - location: [[0, 0, 150], [1, 0, 0], 180]
            through:
              - connectPorts: {name: panel, to: grommet, how: {snapIn: true, pushDistance: 3}}
      """
    And I run "pc qual test -f route rig"
    Then the command should exit with a non-zero status code
    And STDOUT should contain "the route is 150.0 mm long"

  @failure @pc-qual-test
  Scenario: A cable too short for its route fails qualification
    Given a file named "partcad.yaml" with content:
      """
      manufacturable: false

      parts:
        socket:
          type: basic
          cuboid: 10
          ports:
            out: [[0, 0, 5], [1, 0, 0], 180]
        panel:
          type: basic
          cuboid: [120, 60, 4]
          ports:
            grommet: [[0, 0, 0], [0, 0, 1], 0]
        cable:
          type: routed
          diameter: 2
          length: 80
      assemblies:
        rig:
          type: assy
          path: rig.assy
      """
    When I run "pc qual test -f route rig"
    Then the command should exit with a non-zero status code
    And STDOUT should contain "the route is 100.0 mm long, longer than the 80 mm 'cable' declares as its 'length'"

  @failure @pc-qual-test
  Scenario: A via point too close to an end is refused, and the cable left out
    Given a file named "rig.assy" with content:
      """
      links:
        - part: socket
          location: [[0, 0, -5], [0, 0, 1], 0]
        - part: panel
          location: [[0, 0, 40], [0, 0, 1], 0]
        - part: cable
          route:
            ends:
              - connectPorts: {name: socket, to: out}
              - location: [[0, 0, 100], [1, 0, 0], 180]
            through:
              - connectPorts: {name: panel, to: grommet, how: {snapIn: true, pushDistance: 3}}
                via: [[1.5, 0, 1]]
      """
    When I run "pc qual test -f route rig"
    Then the command should exit with a non-zero status code
    And STDOUT should contain "tighter than the profile's radius of 1.000 mm"
    And STDOUT should contain "move via point 1 of through 1 further from its neighbours; the route is left out"

  @failure @pc-qual-test
  Scenario: A via point on the wrong stretch sends the cable back through the panel
    # Listed on the second end, the low point is visited after the grommet: down
    # through the panel and back up, where only the grommet's own stretch of
    # cable is excused. The package is one to be made: in one that is not, an
    # interference is reported as a warning.
    Given a file named "partcad.yaml" with content:
      """
      parts:
        socket:
          type: basic
          cuboid: 10
          ports:
            out: [[0, 0, 5], [1, 0, 0], 180]
        panel:
          type: basic
          cuboid: [120, 60, 4]
          ports:
            grommet: [[0, 0, 0], [0, 0, 1], 0]
        cable:
          type: routed
          diameter: 2
      assemblies:
        rig:
          type: assy
          path: rig.assy
      """
    And a file named "rig.assy" with content:
      """
      links:
        - part: socket
          location: [[0, 0, -5], [0, 0, 1], 0]
        - part: panel
          location: [[0, 0, 40], [0, 0, 1], 0]
        - part: cable
          route:
            ends:
              - connectPorts: {name: socket, to: out}
              - location: [[0, 0, 100], [1, 0, 0], 180]
                via: [[40, 0, 15], [0, 0, 70]]
            through:
              - connectPorts: {name: panel, to: grommet, how: {snapIn: true, pushDistance: 3}}
      """
    When I run "pc qual test -f interference rig"
    Then the command should exit with a non-zero status code
    And STDOUT should contain "'cable'"
    And STDOUT should contain "'panel'"
    And STDOUT should contain "beyond the joint between them"
