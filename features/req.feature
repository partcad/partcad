@cli @pc-req
Feature: `pc req` command

  # What an object is required to be, changed one requirement at a time and read
  # back. Nothing here is built: the requirements are a declaration, and every
  # scenario works on a 'basic' part, which the daemon makes in-process -- so no
  # scenario provisions a CAD sandbox.
  #
  # Arguments are double-quoted and standard input comes from a file, never from
  # 'echo': on Windows a command runs in cmd.exe, where single quotes quote
  # nothing, '>' is a redirection, and 'echo' keeps the quotes it is given.

  Background: Create temporary $HOME and working directory
    Given I am in "/tmp/sandbox/behave" directory
    And I have temporary $HOME in "/tmp/sandbox/home"
    And a file named "partcad.yaml" with content:
      """
      parts:
        # The part under test.
        bracket:
          type: basic
          cuboid: [20, 10, 5]
        old-bracket:
          type: basic
          cuboid: [20, 10, 6]
      """

  @success @pc-req-add
  Scenario: `pc req add` takes a requirement from the command line alone, and `pc req list` prints it as YAML
    When I run "pc --no-ansi req add physics bracket mass --value ">0,<=0.05""
    Then the command should exit with a status code of "0"
    When I run "pc --no-ansi req add port bracket top --direction 0 0 -1"
    Then the command should exit with a status code of "0"
    When I run "pc --no-ansi req add has bracket private_dependencies --not"
    Then the command should exit with a status code of "0"
    And a file named "partcad.yaml" should contain "mass: '>0,<=0.05'"
    And a file named "partcad.yaml" should contain "direction: [0, 0, -1]"
    And a file named "partcad.yaml" should contain "# The part under test."
    When I run "pc --no-ansi req list bracket"
    Then the command should exit with a status code of "0"
    And STDOUT should contain "object: //:bracket"
    And STDOUT should contain "mass: '>0,<=0.05'"
    And STDOUT should contain "has_private_dependencies: false"

  @success @pc-req-add
  Scenario: `pc req add --stdin` reads YAML with YAML's quoting, and a comparison left unquoted says to quote it
    Given a file named "center.txt" with content
      """
      [null, null, '<5']
      """
    When I run "pc --no-ansi req add physics bracket centerOfMass --stdin < center.txt"
    Then the command should exit with a status code of "0"
    And a file named "partcad.yaml" should contain "centerOfMass: [null, null, <5]"
    Given a file named "mass.txt" with content
      """
      >0
      """
    When I run "pc --no-ansi req add physics bracket mass --stdin < mass.txt 2>&1"
    Then the command should exit with a status code of "2"
    And STDOUT should contain "quote it"
    And a file named "partcad.yaml" should not contain "mass:"

  @success @pc-req-add
  Scenario: `pc req add` refuses a requirement that is there already, unless told to replace it
    # The mass written by hand under its other spelling, 'weight:', beside a volume.
    Given a file named "partcad.yaml" with content
      """
      parts:
        bracket:
          type: basic
          cuboid: [20, 10, 5]
          requirements:
            match:
              ':old-bracket':
                weight: 5
                volume: 7
        old-bracket:
          type: basic
          cuboid: [20, 10, 6]
      """
    When I run "pc --no-ansi req add match bracket :old-bracket --mass 4 2>&1"
    Then the command should exit with a status code of "2"
    And STDOUT should contain "--replace"
    # '--weight' is '--mass' by another name, and either replaces the mass under
    # both its spellings; the volume, which was not asked about, stays.
    When I run "pc --no-ansi req add match bracket :old-bracket --weight 4 --replace"
    Then the command should exit with a status code of "0"
    And a file named "partcad.yaml" should contain "mass: 4"
    And a file named "partcad.yaml" should not contain "weight:"
    And a file named "partcad.yaml" should contain "volume: 7"

  @success @pc-req-add @pc-req-kinds
  Scenario: `pc req add` requires features of software, and refuses what a kind of object cannot require
    # Each kind of object may require what means something of it
    # ('partcad.requirements.REQUIRED_OF'): software, a file, its features
    # alone; a sketch neither a price nor a match, and of physics its size.
    Given a file named "firmware.bin" with content
      """
      image
      """
    And a file named "partcad.yaml" with content
      """
      sketches:
        outline:
          type: basic
          circle: 5
      software:
        # The image the controller boots.
        firmware:
          path: firmware.bin
      """
    When I run "pc --no-ansi req add feature firmware boots "Boots in under a second""
    Then the command should exit with a status code of "0"
    And a file named "partcad.yaml" should contain "boots: Boots in under a second"
    And a file named "partcad.yaml" should contain "# The image the controller boots."
    When I run "pc --no-ansi req list firmware"
    Then the command should exit with a status code of "0"
    And STDOUT should contain "object: //:firmware"
    And STDOUT should contain "boots: Boots in under a second"
    When I run "pc --no-ansi req add has firmware material 2>&1"
    Then the command should exit with a status code of "2"
    And STDOUT should contain "software is a file"
    When I run "pc --no-ansi req add price outline USD --value "<=5" 2>&1"
    Then the command should exit with a status code of "2"
    And STDOUT should contain "a sketch is not bought"
    When I run "pc --no-ansi req add physics outline mass --value ">0" 2>&1"
    Then the command should exit with a status code of "2"
    And STDOUT should contain "a sketch has a size and no other physical property"
    When I run "pc --no-ansi req add physics outline dimensions --vector "<=10" "<=10" null"
    Then the command should exit with a status code of "0"
    And a file named "partcad.yaml" should contain "dimensions: [<=10, <=10, null]"
    And a file named "partcad.yaml" should not contain "price:"

  @success @pc-req-remove
  Scenario: `pc req rm` takes a requirement out, and the section with it once nothing is left
    When I run "pc --no-ansi req add feature bracket mount "Takes an M3 screw from either side""
    Then the command should exit with a status code of "0"
    And a file named "partcad.yaml" should contain "mount: Takes an M3 screw from either side"
    When I run "pc --no-ansi req rm feature bracket mount"
    Then the command should exit with a status code of "0"
    And a file named "partcad.yaml" should not contain "requirements:"

  @success @pc-req-add @pc-req-test
  Scenario: `pc req add param` requires a parameter, and `pc req test` fails one nothing is shown to use
    # 'length' is what the cylinder's height is worked out from; nothing names
    # 'spare', and a basic part is made from its declaration alone.
    Given a file named "partcad.yaml" with content
      """
      parts:
        spacer:
          type: basic
          parameters:
            length: {type: float, min: 1, max: 50, default: 10}
            spare: {type: float, default: 1}
          cylinder: {radius: 4, height: "%length%"}
      """
    When I run "pc --no-ansi req add param spacer length --type float --min "<=5" --max ">=40" --desc "How long it is""
    Then the command should exit with a status code of "0"
    And a file named "partcad.yaml" should contain "desc: How long it is"
    And a file named "partcad.yaml" should contain "max: '>=40'"
    When I run "pc --no-ansi req test spacer"
    Then the command should exit with a status code of "0"
    When I run "pc --no-ansi req add param spacer spare"
    Then the command should exit with a status code of "0"
    When I run "pc --no-ansi req test spacer 2>&1"
    Then the command should exit with a status code of "1"
    And STDOUT should contain "parameters: spare: declared and used: not known whether it is used"
    When I run "pc --no-ansi req rm param spacer spare"
    Then the command should exit with a status code of "0"
    When I run "pc --no-ansi req test spacer"
    Then the command should exit with a status code of "0"

  @success @pc-req-add @pc-req-test
  Scenario: A feature that states when it has to hold is held to the scenarios that name it
    When I run "pc --no-ansi req add feature bracket holds "Carries a shelf" --condition kind=fea --condition "load.shelf=>=200 N" --expect "peak_displacement <= 1""
    Then the command should exit with a status code of "0"
    And a file named "partcad.yaml" should contain "expect: peak_displacement <= 1"
    # Another sentence for it is another sentence, and what it is held to stays.
    When I run "pc --no-ansi req add feature bracket holds "Carries a full shelf" --replace"
    Then the command should exit with a status code of "0"
    And a file named "partcad.yaml" should contain "desc: Carries a full shelf"
    And a file named "partcad.yaml" should contain "shelf: '>=200 N'"
    When I run "pc --no-ansi req test bracket 2>&1"
    Then the command should exit with a status code of "1"
    And STDOUT should contain "features: holds: ensured by a scenario: no scenario names it"
    # One that names it, and is asked under less than it states, is not run to say so.
    Given a file named "solve.py" with content
      """
      raise RuntimeError("nothing here is to be solved")
      """
    And a file named "partcad.yaml" with content
      """
      cae:
        solver: {path: solve.py, extension: glb}
      interfaces:
        wall: {ports: {wall: }}
        shelf: {ports: {shelf: }}
      parts:
        bracket:
          type: basic
          cuboid: [20, 10, 5]
          implements:
            wall: [[0, 0, -2.5], [0, 0, 1], 0]
            shelf: [[0, 0, 2.5], [0, 0, 1], 0]
          requirements:
            features:
              holds: {desc: Carries a shelf, conditions: {kind: fea, load: {shelf: ">=200 N"}}}
              bends: {desc: Bends little, conditions: {kind: fea}, expect: peak_displacement <= 1}
          fea:
            loaded:
              implementation: :solver
              feature: [holds, bends]
              fix: wall
              load: {shelf: 150 N}
      """
    When I run "pc --no-ansi req list bracket --verify --no-run"
    Then the command should exit with a status code of "0"
    And STDOUT should contain "where >=200 N is required"
    And STDOUT should contain "not run yet: the Static FEA scenario"
    And STDOUT should contain "not_known: 1"
