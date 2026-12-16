#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A part whose manufacturing is skipped is its source, as that comes.

'manufacturing: skip' -- true, or a '%...%' expression over the part's own
parameters -- says an instance is not worked on: a desk top as long as the sheet
it is cut from is the sheet. PartCAD instantiates such an instance as an alias
of its 'source', or as an enrich of it where the part gives names or interfaces
of its own (see 'part_config_manufacturing.instead_of_skipped'). And 'source'
may itself say '%...%', so that a part cut in stages names the instance of the
stage before it that it needs.

Nothing here is built: the declarations are read, and the objects a package
makes of them are asked what they were made as.
"""

import logging

import pytest

import partcad as pc
from partcad import part_config_manufacturing as pcm
from partcad import visual
from partcad_utils import expression_sites

PACKAGE = """
name: //skip
parts:
  sheet:
    type: basic
    cuboid: [1219.2, 2438.4, 18]
  strip:
    desc: The sheet ripped to width.
    type: basic
    parameters:
      width:
        type: float
        default: 36
    cuboid: ["%width * 25.4%", 2438.4, 18]
    manufacturing:
      method: subtractive
      source: ":sheet"
      cut:
        cuts:
          - toolAxis: +X
            length: $width in
      skip: "%width >= 48%"
  top:
    desc: The strip cut to length.
    type: basic
    parameters:
      width:
        type: float
        default: 36
      length:
        type: float
        default: 72
    cuboid: ["%width * 25.4%", "%length * 25.4%", 18]
    manufacturing:
      method: subtractive
      source: ":strip;width=%width%"
      cut:
        cuts:
          - toolAxis: +Y
            length: $length in
      skip: "%length >= 96%"
    qual:
      basic: {}
"""


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "skip"
    root.mkdir()
    (root / "partcad.yaml").write_text(PACKAGE, encoding="utf-8")
    ctx = pc.Context(str(root))
    return ctx.get_project("//skip")


#
# Reading the section
#


@pytest.mark.parametrize(
    "skip, values, expected",
    [
        (True, {}, True),
        (False, {}, False),
        ("true", {}, True),
        ("%length >= 96%", {"length": 96.0}, True),
        ("%length >= 96%", {"length": 72.0}, False),
        ("%length >= 96 and width >= 48%", {"length": 96.0, "width": 36.0}, False),
    ],
)
def test_skip_is_true_false_or_an_expression_over_the_part_s_parameters(skip, values, expected):
    assert pcm.skip_of({"skip": skip}, values, "//skip:top") is expected


def test_a_section_that_says_nothing_of_skipping_does_not_skip():
    assert pcm.skip_of({"method": "subtractive"}, {}, "") is False
    assert pcm.skip_of(None, {}, "") is False


@pytest.mark.parametrize("skip", [1, "%lenght >= 96%", "maybe"])
def test_a_skip_that_is_neither_true_nor_false_is_reported_and_the_part_is_made(skip, caplog):
    with caplog.at_level(logging.ERROR):
        assert pcm.skip_of({"skip": skip}, {"length": 96.0}, "//skip:top") is False
    assert any("//skip:top" in record.getMessage() for record in caplog.records)


def test_a_source_names_the_instance_this_part_needs():
    section = {"source": ":strip;width=%width%"}

    assert pcm.resolved_source(section, {"width": 36.0}) == ":strip;width=36"
    assert pcm.resolved_source({"source": ":sheet"}, {"width": 36.0}) == ":sheet"


def test_an_escape_in_a_source_is_not_an_expression():
    section = {"source": ":rip%3Bcut;width=%width%"}

    assert pcm.resolved_source(section, {"width": 36.0}) == ":rip%3Bcut;width=36"


def test_a_reference_s_values_are_what_its_with_hands_on_read_as_written():
    config = {"type": "enrich", "source": ":plywood", "with": {"width": 36, "length": "96", "flat": "true"}}

    assert pcm.instance_values(config) == {"width": 36, "length": 96, "flat": True}


def test_what_the_checks_read_is_the_source_worked_out_and_the_skip():
    final = {
        "name": "top;length=96",
        "parameters": {"width": {"type": "float", "value": 36.0}, "length": {"type": "float", "value": 96.0}},
        "manufacturing": {"method": "subtractive", "source": ":strip;width=%width%", "skip": "%length >= 96%"},
    }

    data = pcm.PartConfigManufacturing(final)

    assert data.source == ":strip;width=36"
    assert data.skip is True


#
# What a skipped part is instead
#


def test_a_part_that_is_not_skipped_is_its_declaration():
    config = {"name": "top", "type": "basic", "manufacturing": {"source": ":sheet", "skip": False}}

    assert pcm.instead_of_skipped(config) is config


def test_a_skipped_part_is_an_alias_of_its_source_with_what_it_says_about_its_place():
    config = {
        "name": "top;length=96",
        "orig_name": "top",
        "desc": "The top.",
        "type": "basic",
        "cuboid": [1, 2, 3],
        "parameters": {"length": {"type": "float", "value": 96.0}},
        "offset": [[0, 0, 1], [0, 0, 1], 0],
        "qual": {"basic": {}},
        "private": True,
        "manufacturing": {"method": "subtractive", "source": ":strip", "skip": "%length >= 96%"},
    }

    assert pcm.instead_of_skipped(config) == {
        "name": "top;length=96",
        "orig_name": "top",
        "desc": "The top.",
        "qual": {"basic": {}},
        "private": True,
        "type": "alias",
        "source": ":strip",
        pcm.SKIPPED_MARK: True,
    }


@pytest.mark.parametrize("own", ["map", "implements", "ports"])
def test_a_skipped_part_that_gives_names_of_its_own_is_an_enrich_of_its_source(own):
    config = {
        "name": "top",
        "type": "enrich",
        "source": ":plywood",
        "with": {"length": 96},
        own: {"seat": "z1-x0-y0"},
        "manufacturing": {"source": ":sheet", "skip": True},
    }

    replaced = pcm.instead_of_skipped(config)

    assert replaced["type"] == "enrich"
    assert replaced["source"] == ":sheet"
    assert replaced[own] == {"seat": "z1-x0-y0"}
    assert "with" not in replaced and "manufacturing" not in replaced


def test_a_skip_with_no_source_to_be_is_reported_and_the_part_is_made(caplog):
    config = {"name": "top", "type": "basic", "manufacturing": {"skip": True}}

    with caplog.at_level(logging.ERROR):
        assert pcm.instead_of_skipped(config) is config
    assert any("names no 'source'" in record.getMessage() for record in caplog.records)


#
# What a package makes of it
#


def test_an_instance_short_of_its_stock_is_made_as_declared(project):
    top = project.get_part("top")

    assert top.config["type"] == "basic"
    assert top.config["manufacturing"]["skip"] == "%length >= 96%"


def test_an_instance_as_long_as_its_stock_is_its_stock(project):
    top = project.get_part("top;length=96")

    assert top.config["type"] == "alias"
    assert top.config["source"] == ":strip;width=36"
    assert top.desc == "The strip cut to length."
    assert "manufacturing" not in top.config


def test_a_chain_of_stages_each_skipped_where_it_cuts_nothing_ends_at_the_stock(project):
    full = project.get_part("top;length=96,width=48")
    strip = project.get_part("strip;width=48")
    ripped = project.get_part("strip;width=36")

    assert (full.config["type"], full.config["source"]) == ("alias", ":strip;width=48")
    assert (strip.config["type"], strip.config["source"]) == ("alias", ":sheet")
    # A strip narrower than the sheet is ripped from it.
    assert ripped.config["type"] == "basic"


#
# Lint, and the readers that read the section raw
#


def test_lint_works_out_the_skip_and_the_source_where_partcad_does():
    document = {
        "parts": {
            "top": {
                "type": "enrich",
                "source": ":plywood",
                "with": {"width": 36, "length": 72},
                "manufacturing": {"source": ":strip;width=%width%", "skip": "%length >= 96%"},
            }
        }
    }

    sites = [(site.path[-1], site.text, site.values) for site in expression_sites.sites(document)]

    assert sites == [
        ("source", ":strip;width=%width%", {"width": 36, "length": 72}),
        ("skip", "%length >= 96%", {"width": 36, "length": 72}),
    ]


def test_a_print_is_drawn_as_the_design_its_source_works_out_to():
    config = {
        "name": "stand",
        "type": "stl",
        "parameters": {"size": {"type": "int", "value": 2}},
        "manufacturing": {"method": "additive", "source": ":stand-design;size=%size%"},
    }

    assert visual.design(config) == ":stand-design;size=2"


@pytest.mark.parametrize("method", ["subtractive", "additive"])
def test_every_section_may_say_it_skips(method):
    """It is not a machine's setting: a section that says it is not to say it is refused nothing."""
    final = {"name": "top", "manufacturing": {"method": method, "source": ":sheet", "skip": False}}

    assert pcm.PartConfigManufacturing(final).machine_error is None


def test_what_a_skipped_part_keeps_is_placed_by_the_values_it_was_made_with():
    config = {
        "name": "top;length=96",
        "type": "enrich",
        "source": ":plywood",
        "with": {"width": 36, "length": "96"},
        "implements": {"leg-seat": {"front-left": [[95.25, "%length * 25.4 - 95.25%", 0], [1, 0, 0], 180]}},
        "manufacturing": {"source": ":strip;width=%width%", "skip": "%length >= 96%"},
    }

    replaced = pcm.instead_of_skipped(config)

    assert replaced["implements"]["leg-seat"]["front-left"][0][1] == pytest.approx(96 * 25.4 - 95.25)
    assert replaced["source"] == ":strip;width=36"


PURCHASED = """
name: //bought
parts:
  sheet:
    type: basic
    cuboid: [1219.2, 2438.4, 18]
  store-sheet:
    type: alias
    source: ":sheet"
    vendor: a-store
    sku: "1001"
  strip:
    type: basic
    parameters:
      width:
        type: float
        default: 36
    cuboid: ["%width * 25.4%", 2438.4, 18]
    manufacturing:
      method: subtractive
      source: ":sheet"
      skip: "%width >= 48%"
"""


def test_a_skipped_part_is_bought_as_the_stores_sell_its_source(tmp_path):
    """An alias is what it names, and is ordered as that is: the strip as wide as the sheet is the sheet."""
    from partcad import procurement

    root = tmp_path / "bought"
    root.mkdir()
    (root / "partcad.yaml").write_text(PURCHASED, encoding="utf-8")
    ctx = pc.Context(str(root))
    project = ctx.get_project("//bought")
    project.get_part("store-sheet")

    full = project.get_part("strip;width=48")
    ripped = project.get_part("strip;width=36")

    assert [name for name, _record in procurement.offers(full, ctx)] == ["//bought:store-sheet"]
    assert [name for name, _record in procurement.alternatives(full, ctx)] == ["//bought:store-sheet"]
    # A strip that is ripped is made, not bought.
    assert procurement.offers(ripped, ctx) == []


def test_a_skipped_part_that_keeps_names_of_its_own_is_bought_as_its_source_too(tmp_path):
    from partcad import procurement

    root = tmp_path / "bought"
    root.mkdir()
    named = PURCHASED + """  panel:
    type: basic
    parameters:
      width:
        type: float
        default: 36
    cuboid: ["%width * 25.4%", 2438.4, 18]
    implements:
      seat: {}
    manufacturing:
      method: subtractive
      source: ":strip;width=%width%"
      skip: "%width >= 48%"
"""
    (root / "partcad.yaml").write_text(named, encoding="utf-8")
    ctx = pc.Context(str(root))
    project = ctx.get_project("//bought")
    project.get_part("store-sheet")

    panel = project.get_part("panel;width=48")

    assert panel.config["type"] == "enrich"
    assert [name for name, _record in procurement.offers(panel, ctx)] == ["//bought:store-sheet"]


def test_a_skipped_part_keeps_every_analysis_it_declares():
    from partcad import cae

    assert set(cae.ANALYSES) <= set(pcm.SKIPPED_KEEPS)


def test_lint_works_out_a_reference_s_skip_over_what_it_declares_and_its_with():
    document = {
        "parts": {
            "top": {
                "type": "enrich",
                "source": ":plywood",
                "parameters": {"width": {"type": "float", "default": 48}},
                "with": {"length": 72},
                "manufacturing": {"source": ":sheet", "skip": "%width >= 48 and length >= 96%"},
            }
        }
    }

    (site,) = list(expression_sites.sites(document))

    assert site.values == {"width": 48, "length": 72}


def test_lint_reads_a_reference_s_with_as_partcad_does_when_it_works_out_the_skip():
    """A quoted "false" in 'with' is false to both, and the build skips the part for it."""
    config = {
        "type": "alias",
        "source": ":plywood",
        "with": {"enabled": "false", "length": "96"},
        "manufacturing": {"source": ":sheet", "skip": "%not enabled and length >= 96%"},
    }

    (site,) = list(expression_sites.sites({"parts": {"top": config}}))

    assert site.values == pcm.instance_values(config) == {"enabled": False, "length": 96}
    assert pcm.skip_of(config["manufacturing"], site.values, "//skip:top") is True


def test_a_skipped_part_is_offered_every_way_its_source_is(tmp_path):
    """Its source's own record and every alias of it, so a store that sells it under another SKU can be chosen."""
    from partcad import procurement

    root = tmp_path / "bought"
    root.mkdir()
    sold = PURCHASED.replace(
        "  sheet:\n    type: basic\n",
        '  sheet:\n    type: basic\n    vendor: one-store\n    sku: "7"\n',
    )
    (root / "partcad.yaml").write_text(sold, encoding="utf-8")
    ctx = pc.Context(str(root))
    project = ctx.get_project("//bought")
    project.get_part("store-sheet")

    full = project.get_part("strip;width=48")

    # The record it is lent by its source, once, and the store's alias of the source.
    assert [(name, record.vendor) for name, record in procurement.alternatives(full, ctx)] == [
        ("//bought:strip;width=48", "one-store"),
        ("//bought:store-sheet", "a-store"),
    ]
