@cli @pc-export
Feature: `pc export` command

  Background: Sandbox
    Given I am in "/tmp/sandbox/behave" directory
    And I have temporary $HOME in "/tmp/sandbox/home"
    And a file named "partcad.yaml" does not exist

  Scenario Outline: `pc export` command
    When I run "pc --no-ansi -p $PARTCAD_ROOT/examples export --package /produce_assembly_assy -t <type> -O ./ -a :logo_embedded"
    Then the command should exit with a status code of "0"
    And a file named "<filename>" should be created
    And a file named "partcad.yaml" should not exist
    And STDERR should contain "DONE: Export: //pub/examples/partcad/produce_assembly_assy:"
    And STDERR should not contain "WARN:"

  @type-object
  Examples: Media Type: .step
    |    type | filename              |
    |    step | logo_embedded.step    |

  @type-object
  Examples: Media Type: .stl
    |    type | filename              |
    |     stl | logo_embedded.stl     |

  @type-object
  Examples: Media Type: .3mf
    |    type | filename              |
    |     3mf | logo_embedded.3mf     |

  @type-object
  Examples: Media Type: .json (Three.js)
    |    type | filename              |
    | threejs | logo_embedded.json    |

  @type-object
  Examples: Media Type: .obj
    |    type | filename              |
    |     obj | logo_embedded.obj     |

  @type-object
  Examples: Media Type: .json (glTF)
    |    type | filename              |
    |    gltf | logo_embedded.json    |

  @type-object
  Examples: Media Type: .iges
    |    type | filename              |
    |    iges | logo_embedded.iges    |

  @type-object
  Examples: Media Type: .urdf
    |    type | filename              |
    |    urdf | logo_embedded.urdf    |

  # '--compound': the assembly as one part. A STEP of the tree is a product per
  # part and one per assembly, placed; the compound's is the one product,
  # named after the assembly, holding every solid where the assembly put it.
  @type-object
  Scenario: `pc export --compound` writes an assembly as one part
    When I run "pc --no-ansi -p $PARTCAD_ROOT/examples export --package /produce_assembly_assy -t step -O ./ --compound -a :primitive"
    Then the command should exit with a status code of "0"
    And a file named "primitive.step" should be created
    And a file named "primitive.step" should contain "PRODUCT('primitive'"
    And a file named "primitive.step" should not contain "PRODUCT('cube'"
    And a file named "primitive.step" should not contain "NEXT_ASSEMBLY_USAGE_OCCURRENCE"
    And STDERR should contain "DONE: Export: //pub/examples/partcad/produce_assembly_assy:"
    And STDERR should not contain "WARN:"

  # A name with a "/" in it is a file in a sub-directory of that name, created
  # on the way. `robot/wrist` is a part the URDF declares rather than
  # `partcad.yaml`, so it is also the case where nothing in the package could
  # have created that directory beforehand -- and it is the command the example
  # tells its reader to run.
  @type-object
  Scenario: `pc export` of a part whose name has a "/" in it
    When I run "pc --no-ansi -p $PARTCAD_ROOT/examples export --package //produce_assembly_urdf -t step -O ./ :robot/wrist"
    Then the command should exit with a status code of "0"
    And a file named "robot/wrist.step" should be created
    And a file named "partcad.yaml" should not exist
    And STDERR should contain "DONE: Export: //pub/examples/partcad/produce_assembly_urdf:"

  # #1019: the daemon kept the part it had built, and the key it had worked out
  # from the script before the edit, so the second export wrote the cube as it
  # was - and exited 0. The edit keeps the script's size, as a one-digit edit
  # does, which a comparison of size and modification time inside one tick of
  # the file system's clock could not have seen either.
  Scenario: `pc export` writes a part as it is after an edit, not as the daemon built it before
    Given a file named "partcad.yaml" with content:
      """
      parts:
        cube:
          type: build123d
      """
    And a file named "cube.py" with content:
      """
      import build123d as bd

      with bd.BuildPart() as result:
          bd.Box(5, 5, 5)

      if "show_object" in locals():
          show_object(result.part.wrapped, name="cube")
      """
    When I run "pc --no-ansi export -t step -O ./ :cube"
    Then the command should exit with a status code of "0"
    And a file named "cube.step" should not contain "(4.5,"
    When a file named "cube.py" is written with content:
      """
      import build123d as bd

      with bd.BuildPart() as result:
          bd.Box(9, 5, 5)

      if "show_object" in locals():
          show_object(result.part.wrapped, name="cube")
      """
    And I run "pc --no-ansi export -t step -O ./ :cube"
    Then the command should exit with a status code of "0"
    And a file named "cube.step" should contain "(4.5,"
