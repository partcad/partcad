@cli @pc-design
Feature: `pc design export` and `pc design render`, and the names they had before

  # Two verbs over one subject ('docs/design/export-and-render.md'): an export is
  # data for the next tool, a render a view for a person. Each command holds to
  # its verb, and 'pc export' and 'pc render' stay what they were: hidden, silent,
  # and lax about which section a file type is declared in.

  Background: Sandbox
    Given I am in "/tmp/sandbox/behave" directory
    Given I have temporary $HOME in "/tmp/sandbox/home"
    Given a file named "partcad.yaml" does not exist

  @success
  Scenario: The help lists `pc design` and none of the names it replaced
    # Specification 3.
    When I run "pc --no-ansi --help"
    Then the command should exit with a status code of "0"
    Then STDOUT should contain "│ design "
    Then STDOUT should not contain "│ render "
    Then STDOUT should not contain "│ export "
    Then STDOUT should not contain "│ cam "

  @success
  Scenario: The old name of export writes a drawing as data, and nothing it writes has the credit line
    # Decided by the owner on 2026-12-15: "'pc export' (for DXF and SVG
    # included) must not add any 'rendered by'. Only 'pc render' can if not
    # forbidden explicitly." Its svg and dxf are what 'pc design export' writes.
    Given a directory named "exported" exists
    And a directory named "rendered" exists
    When I run "pc --no-ansi -p $PARTCAD_ROOT/examples export --package //feature_export -t svg -O ./exported :bolt"
    Then the command should exit with a status code of "0"
    Then a file named "exported/bolt.svg" should contain "partcad-object"
    And a file named "exported/bolt.svg" should not contain "partcad-credit"
    When I run "pc --no-ansi -p $PARTCAD_ROOT/examples export --package //feature_export -t dxf -O ./exported :bolt"
    Then the command should exit with a status code of "0"
    Then a file named "exported/bolt.dxf" should contain "PARTCAD_NAME"
    And a file named "exported/bolt.dxf" should contain "Hidden"
    When I run "pc --no-ansi -p $PARTCAD_ROOT/examples render --package //feature_export -t svg -O ./rendered :bolt"
    Then the command should exit with a status code of "0"
    Then a file named "rendered/bolt.svg" should contain "partcad-credit"
    And a file named "rendered/bolt.svg" should not contain "partcad-object"

  Scenario: A verb accepts its own file types and names the other command for the rest
    # Specification 1. Refused before anything is built.
    When I run "pc --no-ansi -p $PARTCAD_ROOT/examples design export --package //feature_export -t png -O ./ :bolt"
    Then the command should exit with a non-zero status code
    Then STDERR should contain "pc design render -t png"
    And a file named "bolt.png" should not exist
    When I run "pc --no-ansi -p $PARTCAD_ROOT/examples design render --package //feature_export -t stl -O ./ :bolt"
    Then the command should exit with a non-zero status code
    Then STDERR should contain "pc design export -t stl"
    And a file named "bolt.stl" should not exist

  @success
  Scenario: Each verb writes what the package declares for it, and the old name writes both
    # Specification 2, against 'examples/feature_export': seven file types under
    # 'export:', and a README and an SVG under 'render:'. Specification 14 at
    # the end: an option the file type does not read is said.
    Given a directory named "exported" exists
    And a directory named "rendered" exists
    And a directory named "both" exists
    When I run "pc --no-ansi -p $PARTCAD_ROOT/examples design export --package //feature_export -O ./exported :bolt"
    Then the command should exit with a status code of "0"
    Then a file named "exported/bolt.stl" should be created
    And a file named "exported/bolt.3mf" should be created
    And a file named "exported/bolt.brep" should be created
    And a file named "exported/bolt.iges" should be created
    And a file named "exported/bolt.obj" should be created
    And a file named "exported/bolt.gltf" should be created
    And a file named "exported/bolt.svg" should not exist
    And a file named "exported/README.md" should not exist
    When I run "pc --no-ansi -p $PARTCAD_ROOT/examples design render --package //feature_export -O ./rendered :bolt"
    Then the command should exit with a status code of "0"
    Then a file named "rendered/bolt.svg" should be created
    And a file named "rendered/README.md" should be created
    And a file named "rendered/bolt.stl" should not exist
    When I run "pc --no-ansi -p $PARTCAD_ROOT/examples render --package //feature_export -O ./both :bolt"
    Then the command should exit with a status code of "0"
    Then a file named "both/bolt.svg" should be created
    And a file named "both/bolt.stl" should be created
    And a file named "both/README.md" should be created
    And STDERR should not contain "reads no"
    When I run "pc --no-ansi -p $PARTCAD_ROOT/examples design render --package //feature_export -t dxf --style shaded -O ./rendered :bolt"
    Then the command should exit with a status code of "0"
    Then a file named "rendered/bolt.dxf" should be created
    And STDERR should contain "'dxf' reads no '--style'"

  @success
  Scenario: The built-in drawing is reached by naming it either way, and says what it does not read
    # Specification 18 and decision 21: '//builtin/draft', a dimensioned sheet
    # of the bolt, by '-t <package>:<type>' and by '-e <package> -t <type>'.
    Given a directory named "named" exists
    And a directory named "options" exists
    When I run "pc --no-ansi -p $PARTCAD_ROOT/examples design render --package //feature_export -t //builtin/draft:svg -O ./named :bolt"
    Then the command should exit with a status code of "0"
    # Each dimension is a group saying what it measures; the credit line is the one thing in its grey.
    Then a file named "named/bolt.draft.svg" should contain "data-dimension="
    And a file named "named/bolt.draft.svg" should contain "#808080"
    When I run "pc --no-ansi -p $PARTCAD_ROOT/examples design render --package //feature_export -e //builtin/draft -t svg --no-credit --view front -O ./options :bolt"
    Then the command should exit with a status code of "0"
    Then a file named "options/bolt.draft.svg" should contain "data-dimension="
    And a file named "options/bolt.draft.svg" should not contain "#808080"
    Then STDERR should contain "'svg' reads no '--view'"
