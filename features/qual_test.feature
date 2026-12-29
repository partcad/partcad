@cli @pc-qual-test
Feature: `pc qual test` command

  Background: Create temporary $HOME and working directory
    Given I am in "/tmp/sandbox/behave" directory
    And I have temporary $HOME in "/tmp/sandbox/home"

  @wip
  Scenario: `pc qual test -s //pub/std/metric/m:m3-major`
    Given I have a valid PartCAD configuration
    When I execute "pc qual test -s //pub/std/metric/m:m3-major"
    Then the command should exit with code 0
    And the output should contain "Test completed successfully"
    And no errors should be reported

  # @success
  # Scenario: `Recursively test all imported packages and pass`
  #   Given a file named "partcad.yaml" with content:
  #     """
  #     dependencies:
  #       gobilda:
  #         type: git
  #         url: https://github.com/partcad/partcad-robotics-part-vendor-gobilda
  #     """
  #   When I run "pc qual test -r"
  #   Then the command should exit with a status code of "0"
  #   Then STDOUT should contain "Git operations: 1"
  #   Then STDOUT should contain "DONE: Qual: //"

  @success
  Scenario: `Recursively test all imported packages and fail`
    Given a file named "partcad.yaml" with content:
      """
      dependencies:
        dfrobot:
          type: git
          url: https://github.com/partcad/partcad-robotics-part-vendor-dfrobot
      """
    When I run "pc qual test -r"
    Then the command should exit with a status code of "1"
    Then STDOUT should contain "Git operations: 1"
    Then STDOUT should contain "manufacturability: No suppliers found"
    Then STDOUT should contain "DONE: Qual: //"

  @success @pc-qual-test @pc-qual-test-reproducibility
  Scenario: A part fetched from a URL and pinned by nothing is not manufacturable
    # 'manufacturability' only, and nothing is fetched: the declaration alone settles it, so
    # no geometry is built and no request is made.
    Given a file named "partcad.yaml" with content:
      """
      manufacturable: true

      parts:
        bolt:
          type: step
          fileFrom: url
          fileUrl: https://example.com/vendor/bolt.step
      """
    When I run "pc qual test -f manufacturability bolt"
    Then the command should exit with a status code of "1"
    And STDOUT should contain "It is not reproducible"
    And STDOUT should contain "declares no 'fileHash'"

  @success @pc-qual-test
  Scenario: `pc qual test -P` looks the object up in the given package
    # 'manufacturability' only, as above: the declaration alone settles it, so the scenario
    # costs nothing to build. What it holds is where 'bolt' was looked for.
    Given a directory named "sub" exists
    And a file named "sub/partcad.yaml" with content:
      """
      manufacturable: true

      parts:
        bolt:
          type: step
          fileFrom: url
          fileUrl: https://example.com/vendor/bolt.step
      """
    And a file named "partcad.yaml" with content:
      """
      import:
        sub:
          path: sub
      """
    When I run "pc qual test -P //sub -f manufacturability bolt"
    Then the command should exit with a status code of "1"
    And STDOUT should contain "declares no 'fileHash'"

  @success @pc-qual-test @pc-qual-test-sim
  Scenario: A part that claims something no simulator can run fails `pc qual test`
    # The claim is written first, which is the point of the 'multibody' check: a
    # 'multibody:' is held to by every test run. This one names a plugin the
    # package does not declare, so it fails before anything is built -- no
    # geometry, no scene, no sandbox -- and fails on any machine: a name that
    # resolves to nothing is not excused by what the machine has installed.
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
    When I run "pc qual test -f multibody block"
    Then the command should exit with a status code of "1"
    And STDOUT should contain "//:block: multibody: the simulation 'stands' could not be run"
    And STDOUT should contain "declares no simulation 'nosuch'"

  @success @pc-qual-test @pc-qual-test-sim
  Scenario: A scene that claims something is held to it like a part
    # A stack of blocks is an arrangement, not a product, so it is a scene --
    # and it claims to stand like anything else. The same check, the same
    # verdict; and it is named with '-S', as a scene is everywhere else. It is
    # declared and filtered here as both were before a simulation was an analysis.
    Given a file named "partcad.yaml" with content:
      """
      parts:
        block:
          type: step
          path: block.step
      scenes:
        stack:
          type: assy
          qual:
            sim:
              stands:
                path: :nosuch
                validation: after["bodies"]["top"]["pos"][2] > 5.0
      """
    And a file named "stack.assy" with content:
      """
      links:
        - part: block
          name: bottom
        - part: block
          name: top
          location: [[0, 0, 20], [0, 0, 1], 0]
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
    When I run "pc qual test -S -f sim stack"
    Then the command should exit with a status code of "1"
    And STDOUT should contain "//:stack: multibody: the simulation 'stands' could not be run"
    And STDOUT should contain "declares no simulation 'nosuch'"

  @success @pc-qual-test @pc-qual-test-sim
  Scenario: A claim with no condition is skipped in a package and fails by name
    # Nothing is run either way -- there is nothing to judge a run by -- so the
    # plugin need not even exist. Testing the package, the claim may be one
    # somebody is still writing, and is skipped out loud; asking about the
    # object by name is asking whether it does what it says, and it says
    # nothing.
    Given a file named "partcad.yaml" with content:
      """
      parts:
        block:
          type: step
          path: block.step
          qual:
            sim:
              drafting:
                path: :nosuch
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
    When I run "pc qual test -f sim"
    Then the command should exit with a status code of "0"
    And STDOUT should contain "the simulation 'drafting' states no 'validation'"
    When I run "pc qual test -f sim block"
    Then the command should exit with a status code of "1"
    And STDOUT should contain "the simulation 'drafting' states no 'validation'"

  @success @pc-qual-test @pc-qual-test-sim
  Scenario: `pc qual test` passes over an object that claims nothing
    # The same gate as 'fea', 'cfd' and 'cam': an object with no 'qual: sim:'
    # has nothing to be placed in a world for, and a package of them pays
    # nothing for the check being there.
    Given a file named "partcad.yaml" with content:
      """
      parts:
        bolt:
          type: step
          path: bolt.step
      """
    And a file named "bolt.step" with content:
      """
      ISO-10303-21;
      HEADER;
      ENDSEC;
      DATA;
      ENDSEC;
      END-ISO-10303-21;
      """
    When I run "pc qual test -f sim bolt"
    Then the command should exit with a status code of "0"
    And STDOUT should not contain "Qualification failed"

  @success @pc-qual-test @pc-qual-test-reproducibility
  Scenario: The same part is reproducible once the download is pinned
    Given a file named "partcad.yaml" with content:
      """
      manufacturable: true

      parts:
        bolt:
          type: step
          fileFrom: url
          fileUrl: https://example.com/vendor/bolt.step
          fileHash: sha256:2c26b46b68ffc68ff99b453c1d30413413422d706483bfa0f98a5e886266e7ae
      """
    When I run "pc qual test -f manufacturability bolt"
    # It still has no way of being made or bought, so the test still fails --
    # but reproducibility is no longer what is wrong with it.
    Then STDOUT should not contain "not reproducible"

  @success @pc-qual-test @pc-qual-test-reproducibility
  Scenario: A part that is bought is reproducible without a hash
    # A vendor and an SKU say what to order, and ordering the same SKU again is
    # what "the same again" means for a bought thing. The file it draws is a
    # picture of what arrives rather than the identity of it.
    Given a file named "partcad.yaml" with content:
      """
      manufacturable: true

      parts:
        bolt:
          type: step
          vendor: partcad
          sku: BOLT-1
          fileFrom: url
          fileUrl: https://example.com/vendor/bolt.step
      """
    When I run "pc qual test -f manufacturability bolt"
    Then STDOUT should not contain "not reproducible"

  @success @pc-qual-test @pc-qual-test-software
  Scenario: A board whose image does not match its fileHash is not manufacturable
    # 'manufacturability' only: the siblings ('manufacturability-additive',
    # 'manufacturability-subtractive', ...) apply to a part that is made rather
    # than bought, and this one is bought, so nothing here needs the geometry
    # built.
    Given a file named "partcad.yaml" with content:
      """
      manufacturable: true

      software:
        firmware:
          desc: What the board runs
          path: firmware.bin
          fileHash: sha256:0000000000000000000000000000000000000000000000000000000000000000

      parts:
        board:
          type: cadquery
          desc: A board bought off the shelf, flashed with an image of ours
          vendor: partcad
          sku: BOARD-1
          software:
            - firmware
      """
    And a file named "firmware.bin" with content:
      """
      PARTCAD-BEHAVE-FIRMWARE
      """
    And a file named "board.py" with content:
      """
      import cadquery as cq

      shape = cq.Workplane("XY").box(40, 25, 1.6)
      show_object(shape)
      """
    When I run "pc qual test -f manufacturability board"
    Then the command should exit with a status code of "1"
    And STDOUT should contain "//:firmware"
    And STDOUT should contain "does not match its 'fileHash'"

  @success @pc-qual-test @pc-qual-test-software
  Scenario: A board whose image the package carries is manufacturable
    Given a file named "partcad.yaml" with content:
      """
      manufacturable: true

      software:
        firmware:
          desc: What the board runs
          path: firmware.bin

      parts:
        board:
          type: cadquery
          desc: A board bought off the shelf, flashed with an image of ours
          vendor: partcad
          sku: BOARD-1
          software:
            - firmware
      """
    And a file named "firmware.bin" with content:
      """
      PARTCAD-BEHAVE-FIRMWARE
      """
    And a file named "board.py" with content:
      """
      import cadquery as cq

      shape = cq.Workplane("XY").box(40, 25, 1.6)
      show_object(shape)
      """
    When I run "pc qual test -f manufacturability board"
    # The package declares no supplier, so the part still has nowhere to be
    # bought from -- but the software is no longer what is wrong with it.
    Then STDOUT should not contain "cannot be relied on"

  @success @pc-qual-test @pc-qual-test-tolerance
  Scenario: A STEP part says how precisely it is made, in the declaration or in the file
    # A 'step' part rejects the 'tolerance' parameter -- a STEP file may hold
    # many solids -- and answers with a field of its own, or with what its file
    # already states. Three parts rather than three scenarios: each scenario
    # takes a temporary $HOME and builds a sandbox of its own, and one "pc qual test"
    # over one package proves the same three things for a third of the cost.
    #
    #   bracket   declares a tolerance the file does not state
    #   plain     states none anywhere, which is a demand for perfect precision
    #   tolerated is tolerated feature by feature, 0.05 on one face and 0.2 on
    #             another: no single number is true of it, and none is invented
    #
    # None of them is asked for a supplier: a part with manufacturing
    # instructions is made, and whoever builds it is taken at their word that
    # they can make it. So the two with a tolerance pass, and the one without
    # fails on that and nothing else.
    Given a file named "partcad.yaml" with content:
      """
      manufacturable: true

      parts:
        bracket:
          type: step
          manufacturing:
            # 'additive' because this scenario is about the tolerance check,
            # not about how the part is made. 'subtractive'
            # would drag in the stock it is cut from, which is a second failure
            # against three parts that are here to demonstrate a different one.
            method: additive
          tolerance: 0.1
        plain:
          type: step
          manufacturing:
            method: additive
        tolerated:
          type: step
          manufacturing:
            method: additive
      """
    And a file named "bracket.step" with content:
      """
      ISO-10303-21;
      HEADER;
      ENDSEC;
      DATA;
      ENDSEC;
      END-ISO-10303-21;
      """
    And a file named "plain.step" with content:
      """
      ISO-10303-21;
      HEADER;
      ENDSEC;
      DATA;
      ENDSEC;
      END-ISO-10303-21;
      """
    And a file named "tolerated.step" with content:
      """
      ISO-10303-21;
      HEADER;
      ENDSEC;
      DATA;
      #10=(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.));
      #200=FLATNESS_TOLERANCE('','',#201,#900);
      #201=LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE(0.05),#10);
      #210=FLATNESS_TOLERANCE('','',#211,#900);
      #211=LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE(0.2),#10);
      ENDSEC;
      END-ISO-10303-21;
      """
    When I run "pc qual test -f manufacturability"
    Then the command should exit with a status code of "1"
    And STDOUT should contain "//:plain: manufacturability: No manufacturing tolerance is specified"
    And STDOUT should not contain "//:bracket: manufacturability"
    And STDOUT should not contain "//:tolerated: manufacturability"

  @success @pc-qual-test @pc-qual-test-subtractive
  Scenario: A subtractive part that does not fit the stock it names
    # Cutting only ever removes material, so a part larger than what it is cut
    # from cannot be made however good the machine is.
    Given a file named "partcad.yaml" with content:
      """
      manufacturable: true

      parts:
        stock:
          type: build123d
          path: stock.py
        part:
          type: build123d
          path: part.py
          manufacturing:
            method: subtractive
            source: stock
      """
    And a file named "stock.py" with content:
      """
      import build123d as bd

      with bd.BuildPart() as result:
          bd.Box(40, 40, 10)

      show_object(result.part.wrapped, name="stock")
      """
    And a file named "part.py" with content:
      """
      import build123d as bd

      with bd.BuildPart() as result:
          bd.Box(60, 40, 10)

      show_object(result.part.wrapped, name="part")
      """
    When I run "pc qual test -f manufacturability-subtractive part"
    Then the command should exit with a status code of "1"
    And STDOUT should contain "manufacturability-subtractive"
    And STDOUT should contain "outside"

  @success @pc-qual-test @pc-qual-test-subtractive
  Scenario: A laser is asked for a wall it cannot cut
    # A beam that does not tilt makes walls parallel to itself and nothing
    # else, so the chamfer on the top edge is the one feature it cannot
    # produce. The same solid on a router is unremarkable, which is why the
    # check applies only to a part that named the machine.
    Given a file named "partcad.yaml" with content:
      """
      manufacturable: true

      parts:
        stock:
          type: build123d
          path: stock.py
        chamfered:
          type: build123d
          path: chamfered.py
          manufacturing:
            method: subtractive
            source: stock
            laser:
              kerf: 0.2
      """
    And a file named "stock.py" with content:
      """
      import build123d as bd

      with bd.BuildPart() as result:
          bd.Box(40, 40, 10)

      show_object(result.part.wrapped, name="stock")
      """
    And a file named "chamfered.py" with content:
      """
      import build123d as bd

      with bd.BuildPart() as result:
          bd.Box(40, 40, 10)
          bd.chamfer(result.faces().sort_by(bd.Axis.Z)[-1].edges(), length=2)

      show_object(result.part.wrapped, name="chamfered")
      """
    When I run "pc qual test -f manufacturability-laser chamfered"
    Then the command should exit with a status code of "1"
    And STDOUT should contain "manufacturability-laser"
    And STDOUT should contain "cannot make it"

  @failure @pc-qual-test @pc-qual-test-subtractive
  Scenario: A part cut to the wrong length is not what the saw leaves
    # A saw cuts the stock across and does nothing else, so a part declared as
    # cut is the stock with everything beyond each cut taken off -- and a
    # cut declared 100 mm from the end of a board does not leave a 60 mm piece.
    Given a file named "partcad.yaml" with content:
      """
      manufacturable: true

      parts:
        board:
          type: build123d
          path: board.py
          parameters:
            length: 300
            tolerance: 0.1
        piece:
          type: enrich
          source: board
          with:
            length: 60
          manufacturing:
            method: subtractive
            source: board
            cut:
              toolAxis: +Y
              cuts:
                - length: 100 mm
      """
    And a file named "board.py" with content:
      """
      import build123d as bd

      length = 300.0

      with bd.BuildPart() as result:
          with bd.Locations((20, length / 2, 10)):
              bd.Box(40, length, 20)

      show_object(result.part.wrapped, name="board")
      """
    When I run "pc qual test -f manufacturability-cut piece"
    Then the command should exit with a status code of "1"
    And STDOUT should contain "manufacturability-cut"
    And STDOUT should contain "does not make it"

  @success @pc-qual-test @pc-qual-test-subtractive
  Scenario: The example package passes every manufacturability check
    # End to end, against the checked-in example: two stocks, two laser parts,
    # a routed block whose chamfer only a router can make, and a drilled plate
    # whose straight sides came with its stock, and a rail cut to length off a
    # board. Each part names the machine it is made on, so between them they
    # exercise all four.
    When I run command
      """
      pc --no-ansi -p $PARTCAD_ROOT/examples qual test --package //produce_part_subtractive -f manufacturability
      """
    Then the command should exit with a status code of "0"
    And STDERR should not contain "ERROR:"

  @success @pc-qual-test @pc-qual-test-sheet-metal
  Scenario: A sheet metal part that names neither what is bent nor how
    # 'sheet_metal' is the one method that is not described by the part alone:
    # it says that an existing flat piece was put through a brake, so it has to
    # name the piece and the drawing that says where the bends go. Neither
    # answers the other, so both are reported.
    Given a file named "partcad.yaml" with content:
      """
      manufacturable: true

      parts:
        bracket:
          type: step
          manufacturing:
            method: sheet_metal
          tolerance: 0.1
      """
    And a file named "bracket.step" with content:
      """
      ISO-10303-21;
      HEADER;
      ENDSEC;
      DATA;
      ENDSEC;
      END-ISO-10303-21;
      """
    When I run "pc qual test -f manufacturability-sheet-metal bracket"
    Then the command should exit with a status code of "1"
    And STDOUT should contain "manufacturability-sheet-metal"
    And STDOUT should contain "states no 'source' and no 'instructions'"

  @success @pc-qual-test @pc-qual-test-sheet-metal
  Scenario: A sheet metal part whose blank is not there
    # Nothing is built to find this out: a reference that resolves to nothing is
    # settled before any geometry is asked for.
    Given a file named "partcad.yaml" with content:
      """
      manufacturable: true

      sketches:
        bends:
          type: dxf

      parts:
        bracket:
          type: step
          manufacturing:
            method: sheet_metal
            source: blank
            instructions: bends;include=BEND_UP,BEND_DOWN
          tolerance: 0.1
      """
    And a file named "bracket.step" with content:
      """
      ISO-10303-21;
      HEADER;
      ENDSEC;
      DATA;
      ENDSEC;
      END-ISO-10303-21;
      """
    And a file named "bends.dxf" with content:
      """
      """
    When I run "pc qual test -f manufacturability-sheet-metal bracket"
    Then the command should exit with a status code of "1"
    And STDOUT should contain "source part 'blank' is not found"

  @success @pc-qual-test @pc-qual-test-sheet-metal
  Scenario: The sheet metal example passes its own check
    # End to end, over 'examples/produce_part_sheet_metal': the drawing is a DXF
    # of a closed outline and two open bend lines, so the blank is extruded from
    # the outline layer and each part's instructions are read as the wires the
    # layers it selects draw; the angle, radius and direction of every bend come
    # out of the file's XDATA; and the blank is measured for being flat on top
    # and bottom. Three parts are folded from that one blank - at one bend line,
    # at the other, and at both - so this covers three readings of one drawing
    # being three sketches.
    When I run "pc --no-ansi -p $PARTCAD_ROOT/examples qual test --package //produce_part_sheet_metal -f manufacturability-sheet-metal"
    Then the command should exit with a status code of "0"
    And STDERR should not contain "ERROR:"

  @success @pc-qual-test @pc-qual-test-sheet-metal
  Scenario: A sheet metal part whose blank is not a flat piece
    # A sphere touches the plane through its highest point instead of meeting it
    # in an area, which is the whole of what "flat" means here.
    Given a file named "partcad.yaml" with content:
      """
      manufacturable: true

      sketches:
        bends:
          type: dxf

      parts:
        blank:
          type: cadquery
          # No 'manufacturing:' at all: a blank that is bought in rather than
          # cut declares none, and this scenario is about the bracket.
          parameters:
            tolerance: 0.1
        bracket:
          type: cadquery
          manufacturing:
            method: sheet_metal
            source: blank
            instructions: bends;include=BEND_UP,BEND_DOWN
          parameters:
            tolerance: 0.1
      """
    And a file named "blank.py" with content:
      """
      import cadquery as cq

      show_object(cq.Workplane("XY").sphere(10))
      """
    And a file named "bracket.py" with content:
      """
      import cadquery as cq

      show_object(cq.Workplane("XY").box(60, 30, 2))
      """
    And a file named "bends.dxf" with content:
      """
      0
      SECTION
      2
      TABLES
      0
      TABLE
      2
      APPID
      0
      APPID
      2
      PARTCAD
      70
      0
      0
      ENDTAB
      0
      ENDSEC
      0
      SECTION
      2
      ENTITIES
      0
      LINE
      8
      BEND_UP
      10
      0.0
      20
      0.0
      11
      0.0
      21
      30.0
      1001
      PARTCAD
      1000
      angle=90
      1000
      radius=1.5
      1000
      direction=up
      0
      LINE
      8
      BEND_DOWN
      10
      40.0
      20
      0.0
      11
      40.0
      21
      30.0
      1001
      PARTCAD
      1000
      angle=30
      1000
      radius=2.0
      1000
      direction=down
      0
      ENDSEC
      0
      EOF
      """
    When I run "pc qual test -f manufacturability-sheet-metal bracket"
    Then the command should exit with a status code of "1"
    And STDOUT should contain "is not flat on the bottom or the top"

  @success @pc-qual-test @pc-qual-test-requirements
  Scenario: A part is held to the ports and interfaces its requirements name
    # 'requirements' only: ports and interfaces are read off the declaration, so nothing is
    # built. A port facing down is written as half a turn about X, and that is what the
    # requirement's direction [0, 0, -1] is met by.
    Given a file named "plate.py" with content:
      """
      import cadquery as cq

      show_object(cq.Workplane("XY").box(30, 30, 5))
      """
    And a file named "partcad.yaml" with content:
      """
      interfaces:
        m3-thru:
          ports:
            m3:

      parts:
        plate:
          type: cadquery
          implements:
            m3-thru:
              TL: [[-10.0, 10.0, 0.0], [1.0, 0.0, 0.0], 180.0]
          ports:
            top: [[0.0, 0.0, 2.5], [1.0, 0.0, 0.0], 180.0]
          requirements:
            features:
              flat: Sits flat on a table
            ports:
              top: [null, [0, 0, -1], null]
            interfaces:
              m3-thru: [null, [0, 0, -1], null]
        upside-down:
          type: cadquery
          path: plate.py
          ports:
            top: [[0.0, 0.0, 2.5], [0.0, 0.0, 1.0], 0.0]
          requirements:
            ports:
              top: [null, [0, 0, -1], null]
              bottom:
      """
    When I run "pc qual test -f requirements plate"
    Then the command should exit with a status code of "0"
    When I run "pc qual test -f requirements upside-down"
    Then the command should exit with a status code of "1"
    And STDOUT should contain "it faces [0, 0, 1], and has to face [0, 0, -1]"
    And STDOUT should contain "there is no port 'bottom'"

  @success @pc-qual-test @pc-qual-test-interface
  Scenario: An interface is qualified by being built, on its own and in its package
    # '-i' raised "'Interface' object has no attribute 'finalized'" for every
    # interface, and one that could not be built failed only the first run a
    # daemon served: the half-built interface was kept, with no ports.
    Given a file named "partcad.yaml" with content:
      """
      interfaces:
        mount:
          ports:
            top:
              location: [[0, 0, 10], [0, 0, 1], 0]
        broken:
          inherits:
            nowhere: ""
      """
    When I run "pc qual test -i mount"
    Then the command should exit with a status code of "0"
    And STDOUT should not contain "Qualification failed"
    When I run "pc qual test -i broken"
    Then the command should exit with a status code of "1"
    And STDOUT should contain "Qualification failed: //:broken: Failed to find the interface to inherit: nowhere"
    When I run "pc qual test"
    Then the command should exit with a status code of "1"
    And STDOUT should contain "Qualification failed: //:broken"
    And STDOUT should not contain "Qualification failed: //:mount"
    # Building it is the 'cad' check's question, and a run that does not ask
    # that asks nothing of an interface: 'pc req test' is '-f requirements'.
    When I run "pc req test"
    Then the command should exit with a status code of "0"
    And STDOUT should not contain "Qualification failed"
    When I run "pc qual test --topology -i broken"
    Then the command should exit with a status code of "0"
    And STDOUT should not contain "Qualification failed"

  @success @pc-qual-test @pc-qual-test-refused
  Scenario: A package that refused a declaration does not qualify, on the first run or the next
    # The refusal was said as the package loaded, and the run passed over what
    # it refused: so a daemon that had loaded the package for an earlier
    # command passed it without a word.
    Given a file named "partcad.yaml" with content:
      """
      sketches:
        disc:
          type: basic
          circle: 5
        mount:
          type: basic
          circle: 3
      interfaces:
        mount:
          ports:
            top:
      """
    When I run "pc qual test -f cad"
    Then the command should exit with a status code of "1"
    And STDOUT should contain "Qualification failed: //:mount: the sketch was not made"
    When I run "pc qual test -f cad"
    Then the command should exit with a status code of "1"
    And STDOUT should contain "Qualification failed: //:mount: the sketch was not made"

  @wip
  Scenario: Test with invalid configuration
    Given I have an invalid PartCAD configuration
    When I execute "pc qual test -s //pub/std/metric/m:m3-major"
    Then the command should exit with non-zero code
    And the output should contain "Configuration error"

  @wip
  Scenario: Test with non-existent part
    Given I have a valid PartCAD configuration
    When I execute "pc qual test -s //pub/non/existent/part"
    Then the command should exit with non-zero code
    And the output should contain "Part not found"
