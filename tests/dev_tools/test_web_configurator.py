#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`web/core/configurator.py`, which writes the product `@partcad/react-configurator` shows.

What a visitor may choose, what it costs, and that a combination nobody can have
is not offered as one. The drawing itself is replaced: it is the exporter's, and
tested with it.
"""

import importlib
import json
import pathlib
import sys

import pytest

CORE = pathlib.Path(__file__).resolve().parents[2] / "web" / "core"

PACKAGE = """
name: //shop
parts:
  hook:
    type: basic
    desc: A plate
    parameters:
      size: {type: string, enum: [S, M, L], default: M, desc: How deep it is}
      width: {type: float, default: 40, min: 20, max: 80}
      count: {type: int, default: 1}
      rounded: {type: bool, default: true}
      layers: {type: array, default: [a, b]}
    cuboid: ["%width%", 10, 5]
  same: {type: alias, source: ":hook"}
  bolt:
    type: basic
    vendor: acme
    sku: B1
    parameters:
      finish: {type: string, enum: [raw, black], default: raw}
    cuboid: [5, 5, 20]
suppliers:
  shelf:
providers:
  shelf:
    type: store
    parameters:
      currency: {type: string, default: USD}
"""

# A store that sells one thing, for 2.50.
STORE = """
if __name__ == "avail":
    output = {"available": request["sku"] == "B1"}
elif __name__ == "quote":
    output = {"qos": request["cart"]["qos"], "price": 2.5, "cartId": "1", "expire": 1e10, "etaMin": 1e10, "etaMax": 1e10}
else:
    raise Exception("Not supported")
"""


@pytest.fixture
def configurator(monkeypatch):
    monkeypatch.syspath_prepend(str(CORE))
    module = importlib.import_module("configurator")
    yield module
    for name in ("configurator", "prerender"):
        sys.modules.pop(name, None)


@pytest.fixture
def make(configurator, monkeypatch, tmp_path):
    """Make a product without drawing it: (the exit status, the product)."""
    drawn = []

    async def draw(self, kind, made, details, row, stem, digest):
        drawn.append(details["object"])
        if (made.config.get("parameters") or {}).get("width", {}).get("value") == 80:
            details["errors"] = {"geometry": self.fail(details["object"], "it did not build")}
            return
        path = self.path(stem + ".tree.json")
        pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(path).write_text("{}", encoding="utf-8")
        details["model"] = self.url(stem + ".tree.json")

    monkeypatch.setattr(configurator.Product, "draw", draw)
    shop = tmp_path / "shop"
    shop.mkdir()
    (shop / "partcad.yaml").write_text(PACKAGE, encoding="utf-8")
    (shop / "shelf.py").write_text(STORE, encoding="utf-8")
    index, output = tmp_path / "out" / "product.json", tmp_path / "out" / "product"

    def run(product, *options):
        drawn.clear()
        arguments = ["--workspace", str(shop), "--product", product, "--index", str(index), "--output", str(output)]
        status = configurator.main([*arguments, *options])
        return status, json.loads(index.read_text(encoding="utf-8")) if index.exists() else None

    run.drawn = drawn
    run.output = output
    return run


def test_what_can_be_chosen_is_what_was_offered(make, capsys):
    status, product = make(":hook", "--parameter", "width=40:60:10")
    assert status == 0
    assert (product["object"], product["kind"], product["desc"]) == ("//shop:hook", "part", "A plate")
    rows = {row["name"]: (row["values"], row["default"]) for row in product["parameters"]}
    assert list(rows) == ["width", "size", "rounded"]
    assert rows == {"width": ([40, 50, 60], 0), "size": (["S", "M", "L"], 1), "rounded": ([False, True], 1)}
    assert len(product["configurations"]) == len(make.drawn) == 18
    assert "currency" not in product and "price" not in product["configurations"][0]
    # What cannot be chosen is said, rather than left for somebody to miss.
    said = capsys.readouterr().out
    assert "'count' is not offered, and stays 1" in said and "'layers' is not offered" in said


def test_configurations_are_in_the_order_the_page_reads_them_in(make):
    _status, product = make(
        ":hook", "--parameter", "width=40,60", "--parameter", "size=S,M", "--parameter", "rounded=true"
    )
    models = [item["model"].rsplit("/", 1)[1] for item in product["configurations"]]
    assert [model.split("size=")[1].split(".part")[0] for model in models] == [
        "S,width=40",
        "M,width=40",
        "S,width=60",
        "M,width=60",
    ]
    # An order names what to make, with what a visitor was not asked about.
    assert product["configurations"][1]["name"] == "hook;rounded=true,size=M,width=40"
    # A parameter given one value is not offered, and is built with it.
    assert all("rounded=true" in model for model in models)
    assert [row["name"] for row in product["parameters"]] == ["width", "size"]


def test_a_product_is_called_as_it_was_told_to_be(make):
    _status, product = make(":same", "--title", "Hook No. 1")
    assert product["title"] == "Hook No. 1"
    _status, product = make(":same")
    assert "title" not in product


def test_a_price_is_worked_out_of_every_parameter(make):
    options = ["--parameter", "width=40,60", "--parameter", "size=M", "--parameter", "rounded=true"]
    _status, product = make(":hook", *options, "--price", "count + width / 7", "--currency", "eur")
    assert product["currency"] == "EUR"
    assert [item["price"] for item in product["configurations"]] == [6.71, 9.57]
    assert "count" not in json.dumps(product)


def test_what_suppliers_ask_is_not_written(make):
    status, product = make(":bolt", "--price", "cost * 3")
    assert status == 0
    assert [item["price"] for item in product["configurations"]] == [7.5, 7.5]
    assert "2.5" not in json.dumps(product) and "shelf" not in json.dumps(product)


def test_no_price_is_better_than_a_wrong_one(make, capsys):
    options = ["--parameter", "width=40,60", "--parameter", "size=M", "--parameter", "rounded=true"]
    status, product = make(":hook", *options, "--price", "cost")
    assert status == 1
    assert all("price" not in item and "model" in item for item in product["configurations"])
    assert "no supplier says what it costs" in capsys.readouterr().err
    status, product = make(":bolt", "--price", "cost", "--currency", "EUR")
    assert status == 1 and "price" not in product["configurations"][0]
    assert "quoted in USD, and not in EUR" in capsys.readouterr().err
    status, product = make(":hook", *options, "--price", "width - 50")
    assert status == 1 and [item.get("price") for item in product["configurations"]] == [None, 10]


def test_what_is_left_out_is_not_built(make):
    status, product = make(
        ":hook", "--parameter", "width=40,60", "--parameter", "rounded=true", "--exclude", "size=S,width=60"
    )
    assert status == 0
    assert [item is None for item in product["configurations"]] == [False, False, False, True, False, False]
    assert len(make.drawn) == 5


def test_what_does_not_build_is_said_to_be_missing(make):
    status, product = make(
        ":hook", "--parameter", "width=40,80", "--parameter", "size=M", "--parameter", "rounded=true"
    )
    assert status == 1
    assert "model" in product["configurations"][0]
    assert product["configurations"][1] == {"name": "hook;rounded=true,size=M,width=80", "error": True}


def test_an_alias_has_the_parameters_of_what_it_stands_for(make):
    _status, product = make(":same")
    assert [row["name"] for row in product["parameters"]] == ["size", "rounded"]


def test_pruning_removes_what_the_last_run_wrote_and_nothing_else(make):
    options = ["--parameter", "size=M", "--parameter", "rounded=true", "--prune"]
    make(":hook", "--parameter", "width=40,50", *options)
    (make.output / "mine.txt").write_text("not the script's", encoding="utf-8")
    make(":hook", "--parameter", "width=50,60", *options)
    names = sorted(path.name for path in make.output.iterdir())
    assert len(names) == 3 and names[-1] == "mine.txt"
    assert not any("width=40" in name for name in names)


@pytest.mark.parametrize(
    "options, reason",
    [
        ([":nothing"], "There is no part, assembly or scene 'nothing'"),
        ([":hook", "--parameter", "colour=red"], "has no parameter 'colour'"),
        ([":hook", "--parameter", "size=S,XL"], "its 'enum' allows"),
        ([":hook", "--parameter", "width=10:40:10"], "its 'min' is 20"),
        ([":hook", "--parameter", "width=60:40:10"], "is no range"),
        ([":hook", "--parameter", "count=1,2.5"], "cannot be 2.5"),
        ([":hook", "--parameter", "layers=a,b"], "cannot be chosen on a page"),
        ([":hook", "--parameter", "width=20:80:0.5"], "726 combinations"),
        ([":hook", "--exclude", "width=40"], "--exclude names what is not offered: width"),
    ],
)
def test_a_mistake_is_explained_before_anything_is_built(make, capsys, options, reason):
    status, product = make(*options)
    assert (status, product) == (2, None)
    assert reason in capsys.readouterr().err
    assert make.drawn == []


def test_tenths_add_up(configurator):
    assert configurator.span("0:1:0.1") == [0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1]
    assert configurator.span("1:2.5:1") == [1, 2]
