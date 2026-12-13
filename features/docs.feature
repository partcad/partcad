@cli @pc-render
Feature: `pc render` command

  Background: Sandbox
    Given I am in "/tmp/sandbox/behave" directory
    Given I have temporary $HOME in "/tmp/sandbox/home"

  # The commands of docs/source/howto: setup.rst ("Create a package"),
  # packages.rst and design.rst ("Model a part", "Export a file").
  @docs-howto
  Scenario: How-to: a first package
    When I run "pc init -p"
    Then the command should exit with a status code of "0"
    When a file named "partcad.yaml" is written with content:
      """
      dependencies:
        # Public PartCAD repository (reference it explicitly if required)
        pub:
          type: git
          url: https://github.com/partcad/partcad-index.git
          track: main
      """
    # The how-to's 'pc ops deps update' is left to 'update.feature': here it would load
    # the whole public index, every plugin of it included, before the first part.
    And I run "pc --no-ansi list packages"
    Then the command should exit with a status code of "0"
    When a file named "test.scad" is written with content:
      """
      translate (v= [0,0,0])  cube (size = 10);
      """
    Then the command should exit with a status code of "0"
    When I run "pc --no-ansi add part scad test.scad"
    Then the command should exit with a status code of "0"
    When I run "pc --no-ansi qual test -f cad :test"
    Then the command should exit with a status code of "0"
    When I run "pc --no-ansi design export -t stl :test"
    Then the command should exit with a status code of "0"
    # TODO: Add more asserts
    # And STDOUT should contain "Rendering STL file"
    # And the file "test.stl" should exist



  @wip @docs-design
  Scenario: Design: Parametrized objects
    When I run "pc init"
    Then the command should exit with a status code of "0"
    When I run command:
      """
      pc \
        ide view \
          -p length=30 \
          -p size=M4-0.7 \
          //pub/std/metric/cqwarehouse:fastener/hexhead-din931
      """
    # TODO: Failure to pip install from GH repo
    Then the command should exit with a status code of "0"
    When I run command:
      """
      pc \
        ide view \
          //pub/std/metric/cqwarehouse:fastener/hexhead-din931;length=30,size=M4-0.7
      """
    Then the command should exit with a status code of "0"
     And STDOUT should contain 'DONE: InitCtx:'
     And STDOUT should contain 'Visualizing in "Digital Thread"...'
     And STDOUT should contain 'Unable to open config file /tmp/sandbox/home/partcad-cli-'
     # There is no IDE listening on the viewer port in a test run, so the show
     # ends here rather than in a window.
     And STDOUT should contain 'No PartCAD IDE with an open Digital Thread detected.'
     And STDOUT should contain 'DONE: inspect: this'

  @wip @docs-design @pc-241
  Scenario: Design: Objects in a cart
    When I run "pc init"
    Then the command should exit with a status code of "0"
    When I run command:
      """
      pc supply quote \
        --provider //pub/svc/commerce/gobilda:gobilda \
        //pub/robotics/multimodal/openvmp/robots/don1:assembly-wormgear#10
      """
    # TODO: We don't have enough XXX stock on hand for the quantity you selected
    # @alexanderilyin: Well... now I start thinking that during tests we don't really need to go to the live provider
    # and can get avail with simple local HTTP mock (could be started as python script). This will make those tests
    # reproducible, fast and wont lead to billing.
    Then the command should exit with a status code of "1"
     And STDOUT should contain 'DONE: SupplyQuote: this:'
     And STDOUT should contain 'The following quotes are received:'
     And STDOUT should contain '//pub/svc/commerce/gobilda:gobilda: No quote received'

  @docs-installation
  Scenario: Installation: Command line tools
    When I run "pc init"
    Then the command should exit with a status code of "0"
    When I run "pc --help"
    Then the command should exit with a status code of "0"
    When I run "pc system status"
    Then the command should exit with a status code of "0"

  # TODO: Failure to pip install from GH repo
  @wip @docs-troubleshooting
  Scenario: Troubleshooting: Command Line
    When I run "pc init"
    Then the command should exit with a status code of "0"
    When I run "pc ide view //pub/std/metric/cqwarehouse:fastener/hexhead-iso4014"
    Then the command should exit with a status code of "0"

  @docs-use-cases
  Scenario: Troubleshooting: Command Line
    Given environment variable "PC_NO_ANSI" is set to "1"
    When I run "pc init"
    Then the command should exit with a status code of "0"
    When I run "pc list"
    Then the command should exit with a status code of "0"
    When I run "pc list sketches -r //pub/examples"
    Then the command should exit with a status code of "0"
    When I run "pc list interfaces -r //pub/examples"
    Then the command should exit with a status code of "0"
    # TODO: TypeError: startswith first arg must be str or a tuple of str, not Project
    # When I run "pc list mates -r //pub/examples"
    # Then the command should exit with a status code of "0"

  @docs-use-cases
  Scenario: Troubleshooting: Command Line
    Given environment variable "PC_NO_ANSI" is set to "1"
    When I run "pc init"
    Then the command should exit with a status code of "0"
    When I run "pc list parts -r //pub/examples"
    Then the command should exit with a status code of "0"
    When I run "pc list assemblies -r //pub/examples"
    Then the command should exit with a status code of "0"
    # TODO Failure to pip install from GH repo
    # When I run "pc info //pub/std/metric/cqwarehouse:fastener/hexhead-din931"
    # Then the command should exit with a status code of "0"
    # When I run "pc ide view //pub/std/metric/cqwarehouse:fastener/hexhead-din931"
    # Then the command should exit with a status code of "0"
    # When I run command:
    #   """
    #   pc \
    #     ide view \
    #       -p length=30 \
    #       -p size=M4-0.7 \
    #       //pub/std/metric/cqwarehouse:fastener/hexhead-din931
    #   """
    # Then the command should exit with a status code of "0"

  @docs-use-cases
  Scenario: Troubleshooting: Command Line
    Given environment variable "PC_NO_ANSI" is set to "True"
    When I run "pc init"
    Then the command should exit with a status code of "0"
    When I run "pc export -t stl //pub/robotics/parts/gobilda:structure/u_channel_2"
    Then the command should exit with a status code of "0"
    When I run "pc export -t step -a //pub/robotics/parts/gobilda:examples/wormgear"
    Then the command should exit with a status code of "0"
    When I run "pc export -P //pub/robotics/parts/gobilda -t stl structure/u_channel_2"
    Then the command should exit with a status code of "0"
    When I run "pc export -P //pub/robotics/parts/gobilda -t step -a examples/wormgear"
    Then the command should exit with a status code of "0"
    When I run "pc render -t png //pub/robotics/parts/gobilda:structure/u_channel_2"
    Then the command should exit with a status code of "0"
    When I run "pc render -t png -a //pub/robotics/parts/gobilda:examples/wormgear"
    Then the command should exit with a status code of "0"
