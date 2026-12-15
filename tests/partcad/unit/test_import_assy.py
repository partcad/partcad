import asyncio
import os
from pathlib import Path

import pytest
import yaml

from partcad.actions.assembly import import_assy_action
from partcad.context import Context

ROOT_DIR = Path(__file__).resolve().parents[3]
EXAMPLES_DIR = ROOT_DIR / "examples/feature_import"
REFERENCE_DIR = EXAMPLES_DIR / "AeroAssembly_assy_example"
ASSEMBLY_FILE = EXAMPLES_DIR / "AeroAssembly.step"


def load_yaml(file_path):
    with open(file_path, "r", encoding="utf-8") as file:
        return yaml.safe_load(file)


def compare_dicts(d1, d2, path=""):
    if isinstance(d1, dict) and isinstance(d2, dict):
        keys1, keys2 = set(d1.keys()), set(d2.keys())
        if keys1 != keys2:
            pytest.fail(f"Key mismatch at {path}: {keys1 ^ keys2}")
        for key in keys1:
            compare_dicts(d1[key], d2[key], path + f".{key}")
    elif isinstance(d1, list) and isinstance(d2, list):
        if len(d1) != len(d2):
            pytest.fail(f"List length mismatch at {path}: {len(d1)} != {len(d2)}")
        for i, (item1, item2) in enumerate(zip(d1, d2)):
            compare_dicts(item1, item2, path + f"[{i}]")
    else:
        if d1 != d2:
            pytest.fail(f"Value mismatch at {path}: {d1} != {d2}")


def adjust_reference_paths(reference_data):
    """
    Replaces 'AeroAssembly_assy_example' with 'AeroAssembly'
    in all paths to properly compare expected and generated results.
    """
    if isinstance(reference_data, dict):
        return {key: adjust_reference_paths(value) for key, value in reference_data.items()}
    elif isinstance(reference_data, list):
        return [adjust_reference_paths(item) for item in reference_data]
    elif isinstance(reference_data, str):
        return reference_data.replace("AeroAssembly_assy_example", "AeroAssembly")
    return reference_data


@pytest.fixture
def setup_test_project(tmp_path):
    """Sets up a temporary test project."""
    project_dir = tmp_path / "test_project"
    project_dir.mkdir()

    config_data = {"parts": {}}
    yaml_path = project_dir / "partcad.yaml"
    with open(yaml_path, "w") as f:
        yaml.safe_dump(config_data, f)

    ctx = Context(str(project_dir))
    project = ctx.get_project("")

    return project, project_dir


def test_import_assembly(setup_test_project, tmp_path):
    """Tests the import of assembly and compares output YAML files with reference files."""
    project, project_dir = setup_test_project

    assert ASSEMBLY_FILE.exists(), f"File {ASSEMBLY_FILE} is missing."

    assy_name = import_assy_action(project, "step", str(ASSEMBLY_FILE), {})

    # The name it is declared under: the '.assy' in the package, without the extension.
    assert assy_name == "AeroAssembly/AeroAssembly"
    generated_assy_file = project_dir / f"{assy_name}.assy"
    reference_assy_file = REFERENCE_DIR / f"{Path(assy_name).name}.assy"

    assert generated_assy_file.exists(), f"File {generated_assy_file} is missing."
    assert reference_assy_file.exists(), f"Reference file {reference_assy_file} is missing."

    def load_yaml(file_path):
        with open(file_path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)

    generated_yaml = load_yaml(generated_assy_file)
    reference_yaml = load_yaml(reference_assy_file)

    reference_yaml_adjusted = adjust_reference_paths(reference_yaml)

    assert generated_yaml == reference_yaml_adjusted, "Generated YAML does not match the expected file!"

    # Validate all .yaml files in the directory
    for generated_yaml_file in project_dir.glob("**/*.yaml"):
        if generated_yaml_file.name == "partcad.yaml":
            continue

        reference_yaml_file = REFERENCE_DIR / generated_yaml_file.relative_to(project_dir)

        assert reference_yaml_file.exists(), f"Reference YAML file {reference_yaml_file} is missing!"

        generated_yaml = load_yaml(generated_yaml_file)
        reference_yaml = load_yaml(reference_yaml_file)

        reference_yaml_adjusted = adjust_reference_paths(reference_yaml)
        assert generated_yaml == reference_yaml_adjusted, f"Mismatch in YAML file: {generated_yaml_file}"


def test_import_assembly_as_its_compound(setup_test_project):
    """'pc import assembly --compound': the STEP file as one part of the package, as it is.

    A STEP file read as a part is one shape holding every solid in it, which is
    the compound of the assembly it holds - so the file is copied and declared
    as a 'step' part, and nothing else is written: no part per solid, no ASSY.
    """
    project, project_dir = setup_test_project

    name = import_assy_action(project, "step", str(ASSEMBLY_FILE), {}, compound=True)

    assert name == "AeroAssembly"
    assert (project_dir / "AeroAssembly.step").read_bytes() == ASSEMBLY_FILE.read_bytes()
    config = load_yaml(project_dir / "partcad.yaml")
    assert config["parts"] == {"AeroAssembly": {"type": "step"}}
    assert not config.get("assemblies")
    assert not (project_dir / "AeroAssembly").exists()


def test_a_compound_import_refuses_a_part_name_in_use(setup_test_project):
    project, _project_dir = setup_test_project
    import_assy_action(project, "step", str(ASSEMBLY_FILE), {}, compound=True)

    with pytest.raises(ValueError, match="already declares the part 'AeroAssembly'"):
        import_assy_action(project, "step", str(ASSEMBLY_FILE), {}, compound=True)


def test_import_part_refuses_an_assembly(setup_test_project):
    """'pc import part AeroAssembly.step': an assembly read as a part loses its parts, so it is not done unasked."""
    from partcad.actions.part import import_part_action
    from partcad.assembly_file import AssemblyNotPart

    project, project_dir = setup_test_project

    with pytest.raises(AssemblyNotPart, match="holds an assembly"):
        import_part_action(project, "step", "AeroAssembly", str(ASSEMBLY_FILE))

    assert not (project_dir / "AeroAssembly.step").exists()
    assert load_yaml(project_dir / "partcad.yaml") == {"parts": {}}


def test_import_part_compound_imports_an_assembly_as_one_part(setup_test_project):
    """'pc import part --compound AeroAssembly.step': the same part 'pc import assembly --compound' makes."""
    from partcad.actions.part import import_part_action

    project, project_dir = setup_test_project

    import_part_action(project, "step", "AeroAssembly", str(ASSEMBLY_FILE), compound=True)

    assert (project_dir / "AeroAssembly.step").read_bytes() == ASSEMBLY_FILE.read_bytes()
    assert load_yaml(project_dir / "partcad.yaml")["parts"] == {"AeroAssembly": {"type": "step"}}


def test_import_invalid_file(setup_test_project):
    """Tests handling of an invalid/missing assembly file."""
    project, _ = setup_test_project

    with pytest.raises(FileNotFoundError, match="File 'invalid_file.step' not found."):
        import_assy_action(project, "step", "invalid_file.step", {})


def _described_step(path, **overrides):
    """A STEP assembly whose products say what they are: 'robot' of a 'base', an 'arm' and a 'wrist' of two parts."""
    import re

    import build123d as bd

    base = bd.Box(4, 4, 4)
    base.label = "base"
    arm = bd.Box(2, 2, 8)
    arm.label = "arm"
    arm.location = bd.Location((10, 0, 0))
    hand = bd.Box(1, 1, 1)
    hand.label = "hand"
    hand.location = bd.Location((0, 10, 0))
    finger = bd.Box(1, 1, 3)
    finger.label = "finger"
    finger.location = bd.Location((0, 12, 0))
    wrist = bd.Compound(children=[hand, finger], label="wrist")
    bd.export_step(bd.Compound(children=[base, arm, wrist], label="robot"), str(path))
    said = {
        "robot": "A two-link robot",
        "arm": "The arm, anodised",
        "base": "base",
        "wrist": "The wrist, with its hand",
    }
    said.update(overrides)
    text = path.read_text(encoding="latin-1")
    text = re.sub(
        r"PRODUCT\('(\w+)','(\w+)','[^']*'",
        lambda m: "PRODUCT('%s','%s','%s'" % (m.group(1), m.group(2), said.get(m.group(1), "")),
        text,
    )
    path.write_text(text, encoding="latin-1")
    return path


def test_desc_describes_the_assembly_and_the_file_describes_its_parts(setup_test_project, tmp_path):
    """'--desc' is the assembly's own; each part is what the file says its product is, and nothing if it says nothing."""
    project, project_dir = setup_test_project
    source = _described_step(tmp_path / "robot.step")
    import_assy_action(project, "step", str(source), {"desc": "Imported for the demo"})

    config = load_yaml(project_dir / "partcad.yaml")
    assert config["parts"]["robot/arm"]["desc"] == "The arm, anodised"
    # 'base' only repeats its name, which describes nothing.
    assert "desc" not in config["parts"]["robot/base"]
    (assembly,) = [entry for name, entry in config["assemblies"].items()]
    assert assembly["desc"] == "Imported for the demo"
    assert load_yaml(project_dir / "robot" / "robot.assy")["description"] == "Imported for the demo"
    # A group of the file is a sub-assembly of the '.assy', described as its product is.
    (wrist,) = [link for link in load_yaml(project_dir / "robot" / "robot.assy")["links"] if link["name"] == "wrist"]
    assert wrist["description"] == "The wrist, with its hand"


def test_without_desc_the_assembly_is_what_the_file_says_its_root_is(setup_test_project, tmp_path):
    project, project_dir = setup_test_project
    source = _described_step(tmp_path / "robot.step")
    import_assy_action(project, "step", str(source), {})
    (assembly,) = [entry for name, entry in load_yaml(project_dir / "partcad.yaml")["assemblies"].items()]
    assert assembly["desc"] == "A two-link robot"


def test_a_step_assembly_is_described_as_its_file_describes_it(tmp_path):
    """'type: step' reads the same descriptions: its parts', and its own unless 'partcad.yaml' gives one."""
    import asyncio

    package = tmp_path / "pkg"
    package.mkdir()
    _described_step(package / "robot.step")
    (package / "partcad.yaml").write_text(
        "assemblies:\n  robot:\n    type: step\n  named:\n    type: step\n    path: robot.step\n"
        "    desc: Said in partcad.yaml\n"
    )
    ctx = Context(str(package))
    robot = ctx.get_assembly("robot")
    asyncio.run(robot.do_instantiate())
    assert robot.desc == "A two-link robot"
    assert ctx.get_part("robot/arm").desc == "The arm, anodised"
    assert ctx.get_part("robot/base").desc == "Component 'base' of the STEP assembly 'robot'"
    (wrist,) = [child.item for child in robot.children if child.name == "wrist"]
    assert wrist.desc == "The wrist, with its hand"
    # Named after what it is in, as an ASSY file's container is.
    assert wrist.name == "robot:wrist"

    named = ctx.get_assembly("named")
    asyncio.run(named.do_instantiate())
    assert named.desc == "Said in partcad.yaml"


def test_what_the_file_says_is_kept_as_it_says_it_whatever_it_holds(setup_test_project, tmp_path):
    """A description holding a template's delimiters is read back as written: 'partcad.yaml' and '.assy' are rendered."""
    project, project_dir = setup_test_project
    arm = "Braces {{ kept }}, {% as is %} and {# this #}, as the arm says"
    wrist = "The wrist {% if %} and all"
    source = _described_step(tmp_path / "robot.step", arm=arm, wrist=wrist)
    import_assy_action(project, "step", str(source), {})

    ctx = Context(str(project_dir))
    assert ctx.get_part("robot/arm").desc == arm
    assembly = ctx.get_assembly("robot/robot")
    asyncio.run(assembly.do_instantiate())
    (group,) = [child.item for child in assembly.children if child.name == "wrist"]
    assert group.desc == wrist


def _twins_step(path):
    """'pair', of two products of one shape, 'left' and 'right', which the file describes each its own way."""
    import re

    import build123d as bd

    left = bd.Box(2, 2, 8)
    left.label = "left"
    right = bd.Box(2, 2, 8)
    right.label = "right"
    right.location = bd.Location((10, 0, 0))
    bd.export_step(bd.Compound(children=[left, right], label="pair"), str(path))
    said = {"left": "The left one, painted", "right": "The right one, bare"}
    text = path.read_text(encoding="latin-1")
    text = re.sub(
        r"PRODUCT\('(\w+)','(\w+)','[^']*'",
        lambda m: "PRODUCT('%s','%s','%s'" % (m.group(1), m.group(2), said.get(m.group(1), "")),
        text,
    )
    path.write_text(text, encoding="latin-1")
    return path


def test_products_of_one_shape_are_each_described_as_the_file_describes_them(setup_test_project, tmp_path):
    """One part for both; the one it is not described as says what it is on its own link, imported or 'type: step'."""
    project, project_dir = setup_test_project
    source = _twins_step(tmp_path / "pair.step")
    import_assy_action(project, "step", str(source), {})

    config = load_yaml(project_dir / "partcad.yaml")
    (part,) = [name for name in config["parts"] if name.startswith("pair/")]
    assert config["parts"][part]["desc"] == "The left one, painted"
    links = {link["name"]: link for link in load_yaml(project_dir / "pair" / "pair.assy")["links"]}
    assert links["left"]["part"] == links["right"]["part"] == part
    assert "description" not in links["left"]
    assert links["right"]["description"] == "The right one, bare"

    package = tmp_path / "pkg"
    package.mkdir()
    _twins_step(package / "pair.step")
    (package / "partcad.yaml").write_text("assemblies:\n  pair:\n    type: step\n")
    assembly = Context(str(package)).get_assembly("pair")
    asyncio.run(assembly.do_instantiate())
    children = {child.name: child for child in assembly.children}
    assert children["left"].item is children["right"].item
    assert children["left"].item.desc == "The left one, painted"
    assert children["left"].description is None
    assert children["right"].description == "The right one, bare"


def test_importing_again_is_refused_unless_told_to_replace(setup_test_project):
    """The assembly and its parts are declared already: refused, naming them, and nothing is written."""
    project, project_dir = setup_test_project
    name = import_assy_action(project, "step", str(ASSEMBLY_FILE), {})
    before = (project_dir / "partcad.yaml").read_text()
    assy = project_dir / f"{name}.assy"
    assy.write_text("links: []\n")

    with pytest.raises(ValueError) as refused:
        import_assy_action(project, "step", str(ASSEMBLY_FILE), {})

    assert "already declares the assembly 'AeroAssembly/AeroAssembly'" in str(refused.value)
    assert "say '--replace' to replace it" in str(refused.value)
    assert (project_dir / "partcad.yaml").read_text() == before
    assert assy.read_text() == "links: []\n"

    assert import_assy_action(project, "step", str(ASSEMBLY_FILE), {}, replace=True) == name
    assert assy.read_text() != "links: []\n"


def test_an_assembly_is_not_imported_under_a_name_a_part_has(setup_test_project):
    project, project_dir = setup_test_project
    (project_dir / "partcad.yaml").write_text(
        "parts:\n  AeroAssembly/AeroAssembly:\n    type: basic\n    cuboid: [1, 1, 1]\n"
    )
    project = Context(str(project_dir)).get_project("")

    with pytest.raises(ValueError, match="already declares a part named 'AeroAssembly/AeroAssembly'"):
        import_assy_action(project, "step", str(ASSEMBLY_FILE), {})

    assert not (project_dir / "AeroAssembly").exists()


def test_an_assy_file_no_declaration_names_is_not_written_over(setup_test_project):
    """The '.assy' the import writes is in the way where a file is there, declared or not: nothing is written."""
    project, project_dir = setup_test_project
    assy = project_dir / "AeroAssembly" / "AeroAssembly.assy"
    assy.parent.mkdir()
    assy.write_text("links: [] # mine\n")

    with pytest.raises(ValueError, match="'AeroAssembly/AeroAssembly.assy' is in the package already"):
        import_assy_action(project, "step", str(ASSEMBLY_FILE), {})

    assert assy.read_text() == "links: [] # mine\n"
    assert sorted(path.name for path in assy.parent.iterdir()) == ["AeroAssembly.assy"]
    assert not (yaml.safe_load((project_dir / "partcad.yaml").read_text()) or {}).get("assemblies")


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="links and descriptors")
def test_the_folder_the_parts_are_read_into_is_read_back_as_it_was_made(setup_test_project, tmp_path, monkeypatch):
    """The sandboxed reader writes the parts, then swaps its folder for a link: nothing is copied from the link's target.

    The folder is held through its descriptor ('records.staging'), as the
    compound's is, and the parts are copied into the package through it.
    """
    import partcad.actions.assembly.import_assy as import_assy

    project, project_dir = setup_test_project
    victim = tmp_path / "victim"
    real = import_assy.read_assembly_tree

    async def reader_that_swaps(ctx, assembly_file, output_folder, *args, **kwargs):
        tree = await real(ctx, assembly_file, output_folder, *args, **kwargs)
        for written in Path(output_folder).rglob("*"):
            if written.is_file():
                (victim / written.relative_to(output_folder)).parent.mkdir(parents=True, exist_ok=True)
                (victim / written.relative_to(output_folder)).write_bytes(b"VICTIM")
        os.rename(output_folder, str(output_folder) + ".moved")
        os.symlink(victim, output_folder)
        return tree

    monkeypatch.setattr(import_assy, "read_assembly_tree", reader_that_swaps)
    with pytest.raises(ValueError, match="were read into was replaced while they were: nothing of it is imported"):
        import_assy_action(project, "step", str(ASSEMBLY_FILE), {})
    assert not [path for path in project_dir.rglob("*") if path.is_file() and path.read_bytes() == b"VICTIM"]
    assert not (project_dir / "AeroAssembly").exists()
    # The victim's folder is left as it was.
    assert victim.is_dir() and all(path.read_bytes() == b"VICTIM" for path in victim.rglob("*") if path.is_file())


@pytest.mark.skipif(not hasattr(os, "symlink") or os.name == "nt", reason="links and descriptors")
def test_a_part_in_a_folder_partcad_holds_is_copied_through_it_whatever_its_path_names_by_then(
    setup_test_project, tmp_path
):
    """What the import copies is what was written into the folder made - not what a link in its place leads to."""
    from partcad import records
    from partcad.actions.part import import_part_action

    project, project_dir = setup_test_project
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "wheel.step").write_bytes(b"VICTIM")
    written = (Path(__file__).parent / "data" / "qual_tolerance" / "plain_block.step").read_bytes()
    with records.staging("read-", directory=str(tmp_path)) as staging:
        (Path(staging) / "wheel.step").write_bytes(written)
        os.rename(staging, str(staging) + ".moved")
        os.symlink(victim, staging)
        import_part_action(project, "step", "wheel", str(Path(staging) / "wheel.step"), {})
        os.remove(staging)
        os.rename(str(staging) + ".moved", staging)
    (copied,) = [path for path in project_dir.rglob("wheel.step")]
    assert copied.read_bytes() == written
    assert (victim / "wheel.step").read_bytes() == b"VICTIM"
