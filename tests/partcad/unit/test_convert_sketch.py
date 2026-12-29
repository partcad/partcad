import shutil
from pathlib import Path

import pytest
import yaml

from partcad.actions.sketch import convert_sketch_action
from partcad.context import Context
from partcad.shape import SKETCH_EXTENSION_MAPPING

SKETCH_INPUTS = {
    "plate_svg": {"type": "svg", "path": "svg/plate.svg"},
    "slot_dxf": {"type": "dxf", "path": "dxf/t-slot.dxf"},
    "circle_basic": {"type": "basic"},
    "clock_build123d": {"type": "build123d", "path": "build123d/clock.py"},
    "sketch_cadquery": {"type": "cadquery", "path": "cadquery/sketch.py"},
}

ALLOWED_TARGETS = ["svg", "dxf"]

SOURCE_DIR = Path("./examples/feature_convert_sketch")


@pytest.mark.parametrize("sketch_name", sorted(list(SKETCH_INPUTS.keys())))
@pytest.mark.parametrize("target_format", sorted(ALLOWED_TARGETS))
def test_sketch_conversion(sketch_name, target_format, tmp_path: Path):
    """Convert each supported sketch input to all allowed output formats."""

    if "basic" in sketch_name:
        pytest.skip()

    sketch_info = SKETCH_INPUTS[sketch_name]
    project_dir = tmp_path / "project"
    project_dir.mkdir()

    if "path" in sketch_info:
        source_file = SOURCE_DIR / sketch_info["path"]
        if not source_file.exists():
            pytest.skip(f"Missing file: {source_file}")
        sketch_path = project_dir / sketch_info["path"]
        sketch_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_file, sketch_path)
        relative_path = sketch_path.relative_to(project_dir)
    else:
        relative_path = None

    config = {"type": sketch_info["type"]}
    if relative_path:
        config["path"] = str(relative_path)

    yaml_path = project_dir / "partcad.yaml"
    yaml.safe_dump({"sketches": {sketch_name: config}}, yaml_path.open("w"))

    ctx = Context(str(project_dir))
    project = ctx.get_project("")
    output_dir = tmp_path / "out"
    output_dir.mkdir()

    if sketch_info["type"] == target_format:
        pytest.skip("Skipping same-format conversion.")

    convert_sketch_action(project, sketch_name, target_format, output_dir=str(output_dir))

    expected_file = output_dir / f"{sketch_name}.{SKETCH_EXTENSION_MAPPING[target_format]}"
    assert expected_file.exists(), f"Missing output file: {expected_file}"


def test_enrich_sketch_conversion(tmp_path: Path):
    """Test that enrich sketches are resolved and converted correctly."""

    project_dir = tmp_path / "enrich_project"
    project_dir.mkdir()

    base_svg = SOURCE_DIR / "svg/plate.svg"
    base_path = project_dir / "plate.svg"
    base_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(base_svg, base_path)

    config_data = {
        "sketches": {
            "plate": {"type": "svg", "path": "plate.svg"},
            "plate_enrich": {"type": "enrich", "source": ":plate", "with": {}},
        }
    }

    yaml_path = project_dir / "partcad.yaml"
    with open(yaml_path, "w", encoding="utf-8") as f:
        yaml.safe_dump(config_data, f)

    ctx = Context(str(project_dir))
    project = ctx.get_project("")
    output_dir = tmp_path / "output_dir"
    output_dir.mkdir(parents=True, exist_ok=True)

    convert_sketch_action(project, "plate_enrich", output_dir=output_dir)

    expected_file = output_dir / "plate_enrich.svg"
    assert expected_file.exists(), f"Enrich sketch conversion failed: {expected_file} not found"


def test_alias_sketch_conversion(tmp_path: Path):
    """Test conversion of alias sketches by resolving to their base sketch."""
    project_dir = tmp_path / "alias_project"
    project_dir.mkdir()

    base_svg = SOURCE_DIR / "svg/plate.svg"
    base_path = project_dir / "plate.svg"
    base_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(base_svg, base_path)

    yaml_path = project_dir / "partcad.yaml"
    config_data = {
        "sketches": {
            "plate": {"type": "svg", "path": "plate.svg"},
            "plate_alias": {"type": "alias", "source": ":plate"},
        }
    }
    with open(yaml_path, "w", encoding="utf-8") as f:
        yaml.safe_dump(config_data, f)

    ctx = Context(str(project_dir))
    project = ctx.get_project("")
    output_dir = tmp_path / "output_dir"
    output_dir.mkdir(parents=True, exist_ok=True)

    convert_sketch_action(project, "plate_alias", target_format="dxf", output_dir=output_dir)

    expected_file = output_dir / "plate_alias.dxf"
    assert expected_file.exists(), f"Alias sketch conversion failed, expected file not found: {expected_file}"


def test_sketch_dry_run(tmp_path: Path):
    """Ensure that dry-run conversion does not produce output files."""

    project_dir = tmp_path / "project"
    project_dir.mkdir()

    source_path = project_dir / "plate.svg"
    shutil.copy2(SOURCE_DIR / "svg/plate.svg", source_path)

    config_data = {"sketches": {"plate": {"type": "svg", "path": "plate.svg"}}}
    yaml.safe_dump(config_data, (project_dir / "partcad.yaml").open("w"))

    ctx = Context(str(project_dir))
    project = ctx.get_project("")
    out = tmp_path / "out"
    out.mkdir()

    convert_sketch_action(project, "plate", "dxf", output_dir=str(out), dry_run=True)
    assert not any(out.iterdir()), "Dry-run should not produce output files"


@pytest.mark.parametrize("target_format", ["svg", "dxf"])
@pytest.mark.cad
def test_a_converted_sketch_keeps_its_size(target_format, tmp_path: Path):
    """An SVG used to be written as a picture fitted into 512 millimetres, which is what reading it back measured."""
    import asyncio

    (tmp_path / "partcad.yaml").write_text("sketches:\n  ring:\n    type: basic\n    circle: 5\n")
    convert_sketch_action(Context(str(tmp_path)).get_project("//"), "ring", target_format)

    ctx = Context(str(tmp_path))
    sketch = ctx.get_sketch(":ring")
    assert sketch.config["type"] == target_format
    size = asyncio.run(sketch.get_build123d(ctx)).bounding_box().size
    assert size.X == pytest.approx(10, abs=0.01) and size.Y == pytest.approx(10, abs=0.01)


def _bounds_and_edges(ctx, name):
    import asyncio

    shape = asyncio.run(ctx.get_sketch(name).get_build123d(ctx))
    box = shape.bounding_box()
    return (box.min.X, box.min.Y, box.max.X, box.max.Y), sorted({edge.geom_type.name for edge in shape.edges()})


@pytest.mark.parametrize("target_format", ["svg", "dxf"])
@pytest.mark.cad
def test_a_converted_sketch_keeps_its_place_and_its_curves(target_format, tmp_path: Path):
    """A circle away from the origin comes back where it was, and a circle.

    An SVG used to come back with its page's corner at the origin, which is how
    an SVG is read unless its declaration says 'origin: drawing' -- and the
    file PartCAD writes has the sketch's own coordinates in it, so a converted
    sketch says so. A DXF used to be drawn through an SVG and every curve of it
    flattened into twenty lines.
    """
    (tmp_path / "partcad.yaml").write_text(
        "sketches:\n  ring:\n    type: basic\n    circle:\n      radius: 5\n      x: 20\n      y: 30\n"
    )
    convert_sketch_action(Context(str(tmp_path)).get_project("//"), "ring", target_format)

    declared = yaml.safe_load((tmp_path / "partcad.yaml").read_text())["sketches"]["ring"]
    assert declared.get("origin") == ("drawing" if target_format == "svg" else None)
    bounds, kinds = _bounds_and_edges(Context(str(tmp_path)), ":ring")
    assert bounds == pytest.approx((15, 25, 25, 35), abs=0.01)
    assert kinds == ["CIRCLE"]


@pytest.mark.cad
def test_an_svg_is_read_from_its_page_unless_it_says_otherwise(tmp_path: Path):
    """'origin: page' is the default, and the reading there always was: an editor's page is laid out from its corner."""
    (tmp_path / "drawn.svg").write_text(
        '<svg width="10mm" height="10mm" viewBox="20 -40 10 10" xmlns="http://www.w3.org/2000/svg">'
        '<g transform="scale(1,-1)"><g fill="none" stroke="black">'
        '<path d="M 20 30 L 30 30 L 30 40 L 20 40 Z" /></g></g></svg>'
    )
    (tmp_path / "partcad.yaml").write_text(
        "sketches:\n"
        "  page:\n    type: svg\n    path: drawn.svg\n"
        "  drawing:\n    type: svg\n    path: drawn.svg\n    origin: drawing\n"
    )
    ctx = Context(str(tmp_path))
    assert _bounds_and_edges(ctx, ":page")[0] == pytest.approx((0, 0, 10, 10), abs=0.01)
    assert _bounds_and_edges(ctx, ":drawing")[0] == pytest.approx((20, 30, 30, 40), abs=0.01)


def test_an_svg_origin_is_one_of_the_two(tmp_path: Path):
    """A misspelt value is refused rather than read as the default, which would put the sketch somewhere else."""
    from partcad.sketch_factory_svg import ORIGINS

    assert ORIGINS == ("page", "drawing")
    (tmp_path / "drawn.svg").write_text('<svg viewBox="0 0 1 1" xmlns="http://www.w3.org/2000/svg"/>')
    (tmp_path / "partcad.yaml").write_text(
        "sketches:\n  bad:\n    type: svg\n    path: drawn.svg\n    origin: centre\n"
    )
    # Reported as the sketch failing to be made ("'origin' is one of 'page',
    # 'drawing', not 'centre'"), and nothing is made.
    assert Context(str(tmp_path)).get_sketch(":bad") is None


@pytest.mark.cad
def test_a_copied_file_is_read_as_its_source_read_it(tmp_path: Path):
    """An alias made a sketch of its own takes a copy of its source's file, and how that file was read."""
    (tmp_path / "drawn.svg").write_text(
        '<svg width="10mm" height="10mm" viewBox="20 -40 10 10" xmlns="http://www.w3.org/2000/svg">'
        '<g transform="scale(1,-1)"><g fill="none" stroke="black">'
        '<path d="M 20 30 L 30 30 L 30 40 L 20 40 Z" /></g></g></svg>'
    )
    (tmp_path / "partcad.yaml").write_text(
        "sketches:\n"
        "  drawing:\n    type: svg\n    path: drawn.svg\n    origin: drawing\n"
        "  pointer:\n    type: alias\n    source: :drawing\n"
    )
    convert_sketch_action(Context(str(tmp_path)).get_project("//"), "pointer")

    declared = yaml.safe_load((tmp_path / "partcad.yaml").read_text())["sketches"]["pointer"]
    assert declared["type"] == "svg" and declared["origin"] == "drawing"
    assert _bounds_and_edges(Context(str(tmp_path)), ":pointer")[0] == pytest.approx((20, 30, 30, 40), abs=0.01)


@pytest.mark.cad
def test_a_line_weight_goes_from_a_dxf_to_an_svg_and_back(tmp_path: Path):
    """The weights a DXF states are the strokes and the marked weights of the SVG it is converted to, and its weights again.

    The sketch records which of its edges are drawn at which weight as it is
    read ('wrappers/line_weights.py'), a drawing of it is drawn at them, and
    reading that drawing back records them again. The plate has a hole in it
    and a bend line across it, which reading an SVG used to lose: every line
    was poured into one outline.
    """
    import asyncio

    import ezdxf

    document = ezdxf.new("R2010", units=ezdxf.units.MM)
    document.layers.add("CUT", lineweight=35)
    document.layers.add("BEND", lineweight=18)
    modelspace = document.modelspace()
    modelspace.add_lwpolyline([(0, 0), (60, 0), (60, 40), (0, 40)], close=True, dxfattribs={"layer": "CUT"})
    modelspace.add_circle((20, 20), 5, dxfattribs={"layer": "CUT"})
    modelspace.add_line((40, 5), (40, 35), dxfattribs={"layer": "BEND"})
    document.saveas(str(tmp_path / "plate.dxf"))
    (tmp_path / "partcad.yaml").write_text("sketches:\n  plate:\n    type: dxf\n    path: plate.dxf\n")

    convert_sketch_action(Context(str(tmp_path)).get_project("//"), "plate", "svg")
    svg = (tmp_path / "plate.svg").read_text()
    assert 'data-partcad-line-weight="0.35"' in svg and 'data-partcad-line-weight="0.18"' in svg

    ctx = Context(str(tmp_path))
    read_back = asyncio.run(ctx.get_sketch(":plate").get_build123d(ctx))
    (face,) = read_back.faces()
    # As near as the SVG writes a circle: to the precision it states.
    assert face.area == pytest.approx(60 * 40 - 3.141592653589793 * 25, rel=1e-5)
    assert len(face.inner_wires()) == 1
    assert len(read_back.edges()) == 4 + 1 + 1

    (tmp_path / "plate.dxf").rename(tmp_path / "original.dxf")
    convert_sketch_action(Context(str(tmp_path)).get_project("//"), "plate", "dxf")
    converted = ezdxf.readfile(str(tmp_path / "plate.dxf"))
    by_layer = {}
    for entity in converted.modelspace():
        by_layer.setdefault(entity.dxf.layer, []).append(entity.dxftype())
    assert sorted(by_layer) == ["Visible-0.18mm", "Visible-0.35mm"]
    assert sorted(by_layer["Visible-0.35mm"]) == ["CIRCLE", "LINE", "LINE", "LINE", "LINE"]
    assert by_layer["Visible-0.18mm"] == ["LINE"]
    assert converted.layers.get("Visible-0.35mm").dxf.lineweight == 35
    assert converted.layers.get("Visible-0.18mm").dxf.lineweight == 18


def test_an_svg_read_for_its_faces_is_weighed_by_the_elements_it_read(tmp_path: Path):
    """An unfilled outline lying on a filled one says nothing of its weight when only the filled ones are read."""
    (tmp_path / "drawn.svg").write_text(
        '<svg viewBox="0 0 60 40" width="60mm" height="40mm" xmlns="http://www.w3.org/2000/svg">'
        '<g data-partcad-line-weight="0.35" fill="black"><rect x="0" y="0" width="60" height="40" /></g>'
        '<g data-partcad-line-weight="0.18" fill="none" stroke="black"><rect x="0" y="0" width="60" height="40" /></g>'
        "</svg>"
    )
    (tmp_path / "partcad.yaml").write_text(
        "sketches:\n  plate:\n    type: svg\n    path: drawn.svg\n    use-faces: true\n"
    )

    convert_sketch_action(Context(str(tmp_path)).get_project("//"), "plate", "dxf")

    import ezdxf

    layers = {entity.dxf.layer for entity in ezdxf.readfile(str(tmp_path / "plate.dxf")).modelspace()}
    assert layers == {"Visible-0.35mm"}


@pytest.mark.cad
def test_an_element_under_a_flip_is_read_where_it_is_drawn(tmp_path: Path):
    """A '<rect>' and an '<ellipse>' under a 'scale(1,-1)', which ocpsvg 0.6 read somewhere else (see 'svg_reading')."""
    (tmp_path / "drawn.svg").write_text(
        '<svg viewBox="0 -40 60 40" xmlns="http://www.w3.org/2000/svg">'
        '<g transform="scale(1,-1)"><g fill="none" stroke="black">'
        '<rect x="10" y="10" width="40" height="20" /><ellipse cx="30" cy="20" rx="6" ry="3" /></g></g></svg>'
    )
    (tmp_path / "partcad.yaml").write_text(
        "sketches:\n  drawing:\n    type: svg\n    path: drawn.svg\n    origin: drawing\n"
    )
    ctx = Context(str(tmp_path))
    bounds, kinds = _bounds_and_edges(ctx, ":drawing")
    assert bounds == pytest.approx((10, 10, 50, 30), abs=0.01)
    assert kinds == ["ELLIPSE", "LINE"]


def _declared_sketches(project_dir: Path) -> dict:
    with open(project_dir / "partcad.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)["sketches"]


def test_a_converted_sketch_keeps_its_requirements(tmp_path: Path):
    """A requirement is not what a sketch is made of: converting the file leaves what it is required to be."""
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    shutil.copy2(SOURCE_DIR / "svg/plate.svg", project_dir / "plate.svg")
    requirements = {"features": ["A closed outline of the plate"]}
    with open(project_dir / "partcad.yaml", "w", encoding="utf-8") as f:
        yaml.safe_dump({"sketches": {"plate": {"type": "svg", "path": "plate.svg", "requirements": requirements}}}, f)

    project = Context(str(project_dir)).get_project("")
    convert_sketch_action(project, "plate", "dxf")

    declared = _declared_sketches(project_dir)["plate"]
    assert declared["type"] == "dxf"
    assert declared["requirements"] == requirements


def test_a_converted_alias_carries_the_requirements_of_what_it_refers_to(tmp_path: Path):
    """As `pc convert` of a part: the declaration is a converted copy of the source, and its requirements are the source's."""
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    shutil.copy2(SOURCE_DIR / "svg/plate.svg", project_dir / "plate.svg")
    source_requirements = {"features": ["A closed outline of the plate"]}
    with open(project_dir / "partcad.yaml", "w", encoding="utf-8") as f:
        yaml.safe_dump(
            {
                "sketches": {
                    "plate": {"type": "svg", "path": "plate.svg", "requirements": source_requirements},
                    "plate_alias": {"type": "alias", "source": ":plate"},
                }
            },
            f,
        )

    project = Context(str(project_dir)).get_project("")
    convert_sketch_action(project, "plate_alias", "dxf")

    declared = _declared_sketches(project_dir)
    assert declared["plate_alias"]["requirements"] == source_requirements
    assert declared["plate"]["requirements"] == source_requirements


def test_a_sketch_with_no_requirements_is_converted_with_none(tmp_path: Path):
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    shutil.copy2(SOURCE_DIR / "svg/plate.svg", project_dir / "plate.svg")
    with open(project_dir / "partcad.yaml", "w", encoding="utf-8") as f:
        yaml.safe_dump({"sketches": {"plate": {"type": "svg", "path": "plate.svg"}}}, f)

    project = Context(str(project_dir)).get_project("")
    convert_sketch_action(project, "plate", "dxf")

    assert "requirements" not in _declared_sketches(project_dir)["plate"]


@pytest.mark.cad
def test_a_drawing_partcad_exported_is_read_in_its_own_coordinates_over_origin_page_and_says_so(tmp_path, caplog):
    """Q10 (a): the declaration's 'origin: page' was passed over without a word."""
    import logging

    (tmp_path / "drawn.svg").write_text(
        '<svg width="10mm" height="10mm" viewBox="20 -40 10 10" xmlns="http://www.w3.org/2000/svg">'
        '<metadata><object xmlns="https://partcad.org/xmlns/drawing/1" origin="drawing"/></metadata>'
        '<g transform="scale(1,-1)"><g fill="none" stroke="black">'
        '<path d="M 20 30 L 30 30 L 30 40 L 20 40 Z" /></g></g></svg>'
    )
    (tmp_path / "partcad.yaml").write_text(
        "sketches:\n"
        "  page:\n    type: svg\n    path: drawn.svg\n    origin: page\n"
        "  unsaid:\n    type: svg\n    path: drawn.svg\n"
    )
    ctx = Context(str(tmp_path))

    with caplog.at_level(logging.INFO):
        assert _bounds_and_edges(ctx, ":page")[0] == pytest.approx((20, 30, 30, 40), abs=0.01)
        said = [r.getMessage() for r in caplog.records if "drawing PartCAD exported" in r.getMessage()]
        assert len(said) == 1 and "drawn.svg" in said[0] and "'origin: page'" in said[0]
        assert [r.levelno for r in caplog.records if "drawing PartCAD exported" in r.getMessage()] == [logging.INFO]

    # Made again by another context - from the cache, wherever the cache has it
    # - and said again: the declaration is passed over every time it is read.
    caplog.clear()
    with caplog.at_level(logging.INFO):
        assert _bounds_and_edges(Context(str(tmp_path)), ":page")[0] == pytest.approx((20, 30, 30, 40), abs=0.01)
        assert len([r for r in caplog.records if "drawing PartCAD exported" in r.getMessage()]) == 1
        caplog.clear()
        # Nothing was declared, so nothing was passed over.
        assert _bounds_and_edges(ctx, ":unsaid")[0] == pytest.approx((20, 30, 30, 40), abs=0.01)
        assert not [r for r in caplog.records if "drawing PartCAD exported" in r.getMessage()]


def _drawn_by_partcad(tmp_path, origin="page"):
    (tmp_path / "drawn.svg").write_text(
        '<svg width="10mm" height="10mm" viewBox="20 -40 10 10" xmlns="http://www.w3.org/2000/svg">'
        '<metadata><object xmlns="https://partcad.org/xmlns/drawing/1" origin="drawing"/></metadata>'
        '<path d="M 20 30 L 30 30 L 30 40 Z" /></svg>'
    )
    declared = "    origin: %s\n" % origin if origin else ""
    (tmp_path / "partcad.yaml").write_text("sketches:\n  page:\n    type: svg\n    path: drawn.svg\n" + declared)
    return Context(str(tmp_path))


def _said(caplog):
    return [r for r in caplog.records if "drawing PartCAD exported" in r.getMessage()]


def test_the_override_is_said_as_the_sketch_is_prepared_so_a_cached_sketch_says_it_too(tmp_path, caplog, monkeypatch):
    """A sketch out of the cache is never made, so what is said only as it is made was said once, ever."""
    import asyncio
    import logging

    from partcad.sketch_factory_svg import SketchFactorySvg

    def never(*_args, **_kwargs):
        raise AssertionError("the sketch was made")

    monkeypatch.setattr(SketchFactorySvg, "instantiate", never)
    sketch = _drawn_by_partcad(tmp_path)._get_sketch(":page")
    with caplog.at_level(logging.INFO):
        asyncio.run(sketch.prepare_async(wait=True))
        asyncio.run(sketch.prepare_async(wait=True))
    said = _said(caplog)
    assert [r.levelno for r in said] == [logging.INFO]
    assert said[0].getMessage().startswith(str(tmp_path / "drawn.svg") + ": ")


@pytest.mark.parametrize("origin", [None, "drawing"])
def test_nothing_is_said_where_the_declaration_did_not_ask_for_the_page(tmp_path, caplog, origin):
    import asyncio
    import logging

    sketch = _drawn_by_partcad(tmp_path, origin)._get_sketch(":page")
    with caplog.at_level(logging.INFO):
        asyncio.run(sketch.prepare_async(wait=True))
    assert _said(caplog) == []


def test_nothing_is_said_of_a_drawing_partcad_did_not_write(tmp_path, caplog):
    import asyncio
    import logging

    (tmp_path / "drawn.svg").write_text(
        '<svg viewBox="0 0 10 10" xmlns="http://www.w3.org/2000/svg"><path d="M0 0L1 1"/></svg>'
    )
    (tmp_path / "partcad.yaml").write_text("sketches:\n  page:\n    type: svg\n    path: drawn.svg\n    origin: page\n")
    sketch = Context(str(tmp_path))._get_sketch(":page")
    with caplog.at_level(logging.INFO):
        asyncio.run(sketch.prepare_async(wait=True))
    assert _said(caplog) == []


_OBJECT = '<svg xmlns="http://www.w3.org/2000/svg"><metadata><object xmlns="%s"%s/></metadata></svg>'
_PARTCAD = "https://partcad.org/xmlns/drawing/1"


@pytest.mark.parametrize(
    "content, expected",
    [
        (_OBJECT % (_PARTCAD, ' origin="drawing"'), "drawing"),
        (_OBJECT % (_PARTCAD, ' origin="page"'), "page"),
        (_OBJECT % (_PARTCAD, ""), None),
        (_OBJECT % ("https://partcad.org/xmlns/drawing/2", ' origin="drawing"'), None),
        ('<svg xmlns="http://www.w3.org/2000/svg"><object origin="drawing"/></svg>', None),
        ("<svg not even XML", None),
        (None, None),
    ],
)
def test_the_factory_reads_where_a_drawing_says_its_origin_is_as_the_importer_does(tmp_path, content, expected):
    """'sketch_factory_svg.stated_origin' is the twin of 'svg_reading.stated_origin', which this process cannot import."""
    import importlib.util

    import partcad as pc
    from partcad.sketch_factory_svg import stated_origin

    reading_path = Path(pc.__file__).parent / "wrappers" / "svg_reading.py"
    spec = importlib.util.spec_from_file_location("_svg_reading_twin", reading_path)
    svg_reading = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(svg_reading)

    path = tmp_path / "drawn.svg"
    if content is not None:
        path.write_text(content)
    assert stated_origin(str(path)) == expected
    assert svg_reading.stated_origin(str(path)) == expected
