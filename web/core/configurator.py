#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Render one product in every configuration a visitor may choose, for `@partcad/react-configurator`.

    python configurator.py --product //shop:hook \\
        --parameter size=S,M,L --parameter width=40:80:10 \\
        --price "8 + 0.1 * width" --index src/hook.json --output public/hook

A website runs no PartCAD, so what can be chosen there is what is built here,
once for each combination of the values. What it writes:

* `--index`, one JSON file: the parameters with the values offered, and of each
  combination its price and where its model is. The website bundles it.
* `--output`, a directory the website serves: the models and the pictures.

Which values are offered:

* those given with `--parameter`: a list (`size=S,M,L`), or numbers from, to and
  by (`width=40:80:10`, both ends included);
* else what the parameter's `enum` lists, or both values of a `bool`;
* else none: the parameter stays at its default, and the script says so.

`--price` is worked out here and only what it comes to is written: neither the
formula nor `cost`, what the suppliers of the package quote, is on the website.

A combination that does not build is written as one nobody can have, and the
exit status is 1. Leave out the ones that make no sense with `--exclude`.
"""

import argparse
import asyncio
import itertools
import json
import math
import os
import re
import sys

from prerender import GEOMETRY_DIR, Exporter, Failure, file_name, write_json

import partcad as pc
from partcad import logging
from partcad.requirements import price_async
from partcad_utils import expr
from partcad_utils.parameters import as_list, coerce_parameter_value, parameter_value, value_problem
from partcad_utils.utils import format_parameterized_name, resolve_resource_path

# The layout of what is written. The component refuses one it does not know.
FORMAT = 1

KINDS = ("part", "assembly", "scene")
NUMBERS = ("int", "float")
# What a parameter can be to be chosen on a page: one value, that a name spells.
OFFERED = ("string", "bool", *NUMBERS)
# What suppliers ask, in a '--price'.
COST = "cost"


def spelled(value) -> str:
    """A value as a person writes it: 40 for 40.0, and true for True."""
    if isinstance(value, bool):
        return str(value).lower()
    return "%.12g" % value if isinstance(value, float) else str(value)


def assignment(text: str) -> tuple:
    name, separator, value = text.partition("=")
    if not (separator and name.strip() and value.strip()):
        raise argparse.ArgumentTypeError("'%s' is not <name>=<value>" % text)
    return name.strip(), value.strip()


def assignments(text: str) -> dict:
    return dict(assignment(pair) for pair in text.split(","))


def span(text: str):
    """The numbers 'from:to:by' stands for, or None for any other text."""
    try:
        low, high, by = (float(number) for number in text.split(":"))
    except ValueError:
        return None
    if not (math.isfinite(low) and math.isfinite(high) and by > 0 and high >= low):
        raise Failure("'%s' is no range: write it as from:to:by, such as 40:80:10" % text)
    # Counted rather than added up: ten tenths have to be one.
    return [float("%.12g" % (low + i * by)) for i in range(math.floor((high - low) / by + 1e-9) + 1)]


def offered(name: str, declaration: dict, asked, what: str) -> list:
    """The values of a parameter a visitor may choose from; none where it stays at its default."""
    kind = declaration.get("type", "float")
    if asked is None:
        if kind not in OFFERED:
            return []
        values = declaration.get("enum") or ([False, True] if kind == "bool" else [])
    elif kind not in OFFERED:
        raise Failure("%s: '%s' is of the type %s, which cannot be chosen on a page" % (what, name, kind))
    else:
        values = (span(asked) if kind in NUMBERS else None) or as_list(asked)
    found = []
    for value in values:
        try:
            if kind == "int" and isinstance(value, float) and value.is_integer():
                value = int(value)
            value = coerce_parameter_value(kind, value, name, what)
        except (ArithmeticError, TypeError, ValueError) as e:
            raise Failure("%s: '%s' cannot be %s: %s" % (what, name, value, e)) from e
        problem = value_problem(declaration, value, name, what)
        if problem:
            raise Failure(problem)
        if value not in found:
            found.append(value)
    return found


class Product(Exporter):
    """One object, as many times as there are combinations; how each is drawn is the exporter's."""

    async def find(self, name: str):
        """(the package, the kind, the declared parameters) of the product."""
        project = self.ctx.get_project(self.root)
        if project is None or project.broken:
            raise Failure("The package %s cannot be loaded" % self.root)
        kind = next((kind for kind in KINDS if project.object_config(kind, name) is not None), None)
        if kind is None:
            raise Failure("There is no part, assembly or scene '%s' in %s" % (name, self.root))
        made = await self.make(project, kind, name)
        if made is None:
            raise Failure("%s:%s cannot be made" % (self.root, name))
        # Those it is made with: an alias declares none, and has those of what it stands for.
        config = made.get_final_config() if hasattr(made, "get_final_config") else made.config
        declared = (config or {}).get("parameters") or {}
        return project, kind, made, {key: item for key, item in declared.items() if isinstance(item, dict)}

    def parameters(self, declared: dict, what: str) -> list:
        asked = dict(self.options.parameter)
        for name in asked:
            if name not in declared:
                raise Failure("%s has no parameter '%s'; it has: %s" % (what, name, ", ".join(declared) or "none"))
        # In the order they were asked for, which is that of the page, and then as they are declared.
        rows = []
        for name in [*asked, *(name for name in declared if name not in asked)]:
            values = offered(name, declared[name], asked.get(name), what)
            default = parameter_value(declared[name])
            if len(values) < 2:
                fixed = values[0] if values else default
                print("configurator: '%s' is not offered, and stays %s" % (name, spelled(fixed)))
                if values:
                    self.fixed[name] = fixed
                continue
            row = {"name": name, "type": declared[name].get("type", "float"), "values": values}
            row["default"] = values.index(default) if default in values else 0
            if declared[name].get("desc"):
                row["desc"] = declared[name]["desc"]
            rows.append(row)
        return rows

    async def cost(self, made) -> float:
        # One at a time: configurations bought as the same thing ask a supplier the same question.
        async with self.asking:
            prices, why = await price_async(self.ctx, made)
        if prices is None:
            raise Failure("no supplier says what it costs: %s" % why)
        if self.options.currency not in prices:
            raise Failure("it is quoted in %s, and not in %s" % (", ".join(prices) or "nothing", self.options.currency))
        return prices[self.options.currency][0]

    async def price(self, made, values: dict) -> float:
        known = dict(values)
        if re.search(r"\b%s\b" % COST, self.options.price) and COST not in known:
            known[COST] = await self.cost(made)
        price = expr.evaluate(self.options.price, known)
        if isinstance(price, bool) or not isinstance(price, (int, float)) or not math.isfinite(price) or price < 0:
            raise Failure("'%s' comes to %s, which is no price" % (self.options.price, price))
        return round(price, 2)

    async def configuration(self, project, kind, name, values: dict, every: dict):
        """One combination: None for one that is left out."""
        written = {key: spelled(value) for key, value in values.items()}
        if any(rule.items() <= written.items() for rule in self.options.exclude):
            return None
        instance = format_parameterized_name(name, {k: spelled(v) for k, v in {**self.fixed, **values}.items()})
        details = {"object": "%s:%s" % (project.name, instance)}
        # What an order says, so that whoever makes it knows what to make.
        found = {"name": instance}
        with logging.Action("Configure", project.name, instance):
            made = await self.attempt(details, "object", self.make(project, kind, instance))
            if made is None:
                if "errors" not in details:
                    self.fail(details["object"], "it cannot be made")
                return {**found, "error": True}
            stem = file_name(instance) + "." + kind
            digest = await self.attempt(details, "hash", self.hash(project, kind, instance, made))
            await self.draw(kind, made, details, {}, stem, digest)
            if "model" not in details:
                return {**found, "error": True}
            for key in ("model", "cover"):
                if details.get(key):
                    found[key] = details[key]
            if self.options.price:
                price = await self.attempt(details, "price", self.price(made, {**every, **self.fixed, **values}))
                if price is not None:
                    found["price"] = price
        return found

    async def product(self) -> dict:
        name = self.options.name
        what = "%s:%s" % (self.root, name)
        self.fixed = {}
        self.asking = asyncio.Lock()
        project, kind, made, declared = await self.find(name)
        rows = self.parameters(declared, what)
        unknown = {key for rule in self.options.exclude for key in rule} - {row["name"] for row in rows}
        if unknown:
            raise Failure("--exclude names what is not offered: %s" % ", ".join(sorted(unknown)))
        count = math.prod(len(row["values"]) for row in rows)
        if count > self.options.limit:
            raise Failure(
                "That is %d combinations, and each is built: offer fewer values, or allow them with --limit %d"
                % (count, count)
            )
        every = {key: parameter_value(declaration) for key, declaration in declared.items()}
        slots = asyncio.Semaphore(self.options.jobs)

        async def one(chosen):
            async with slots:
                values = {row["name"]: value for row, value in zip(rows, chosen)}
                return await self.configuration(project, kind, name, values, every)

        combinations = itertools.product(*(row["values"] for row in rows))
        product = {
            "format": FORMAT,
            "partcad": pc.__version__,
            "object": what,
            "package": project.name,
            "name": name,
            "kind": kind,
            "title": self.options.title,
            "desc": getattr(made, "desc", None),
            "geometry": self.url(GEOMETRY_DIR),
            "currency": self.options.currency if self.options.price else None,
            "parameters": rows,
            # In the order of the values, the last parameter's changing first.
            "configurations": await asyncio.gather(*(one(chosen) for chosen in combinations)),
        }
        return self.clean({key: value for key, value in product.items() if value is not None})

    def files(self, product) -> set:
        prefix = self.url("")
        return {
            item[key][len(prefix) :].lstrip("/")
            for item in product.get("configurations") or ()
            for key in ("model", "cover")
            if item and item.get(key)
        }

    def run(self):
        try:
            with open(self.options.index, encoding="utf-8") as f:
                before = self.files(json.load(f))
        except (OSError, ValueError):
            before = set()
        with logging.Process("Configure", self.root, self.options.name):
            product = asyncio.run(self.product())
        write_json(self.options.index, product)
        if self.options.prune:
            self.prune()
            # Only what this script wrote: what its last index named and this one does not.
            for path in before - self.files(product):
                file = os.path.realpath(self.path(path))
                if file.startswith(os.path.realpath(self.options.output) + os.sep) and os.path.isfile(file):
                    os.remove(file)
        made = [item for item in product["configurations"] if item]
        print(
            "configurator: %d combination(s) of %d parameter(s), %d left out, %d failure(s)"
            % (
                len(made),
                len(product["parameters"]),
                len(product["configurations"]) - len(made),
                len(self.failures),
            )
        )


def parse(argv=None):
    parser = argparse.ArgumentParser(
        description="Render one product in every configuration a visitor may choose, for @partcad/react-configurator."
    )
    add = parser.add_argument
    add("--workspace", default=".", help="the directory whose 'partcad.yaml' reaches the package (default: here)")
    add("--product", required=True, metavar="PACKAGE:NAME", help="the part, assembly or scene, such as //shop:hook")
    add(
        "--parameter",
        action="append",
        default=[],
        type=assignment,
        metavar="NAME=VALUES",
        help="the values to offer: a list, S,M,L, or numbers from:to:by, 40:80:10",
    )
    add("--title", help="what to call the product, on the page and in an order (default: from its name)")
    add(
        "--exclude",
        action="append",
        default=[],
        type=assignments,
        metavar="NAME=VALUE,...",
        help="leave out the combinations with all of these values",
    )
    add("--price", metavar="EXPRESSION", help="over the parameters, and 'cost', which asks the package's suppliers")
    add("--currency", default="USD", help="the ISO 4217 code of what --price is in (default: USD)")
    add("--index", default="src/assets/product.json", help="the file for the product")
    add("--output", default="public/product", help="the served directory for everything else")
    add("--url-prefix", default="product", help="the path that directory is served at (default: product)")
    add("--limit", type=int, default=200, help="how many combinations are not a mistake (default: 200)")
    add("--jobs", type=int, default=4, help="how many to work on at once (default: 4)")
    add("--timeout", type=float, default=900, help="seconds to wait for each step of one (default: 900)")
    add("--cover", choices=("svg", "png"), default="svg", help="the file type of the pictures (default: svg)")
    add("--detail", choices=("low", "high"), help="how finely to draw everything (default: as the IDE does)")
    add("--force", action="store_true", help="draw again what has not changed")
    add("--prune", action="store_true", help="remove what earlier runs left in the output and nothing uses now")
    options = parser.parse_args(argv)
    if options.jobs < 1:
        parser.error("--jobs is at least 1")
    options.currency = options.currency.upper()
    if not re.fullmatch("[A-Z]{3}", options.currency):
        parser.error("--currency is a code of three letters, such as USD")
    return options


def main(argv=None) -> int:
    options = parse(argv)
    try:
        ctx = pc.Context(os.path.abspath(options.workspace))
        options.package, options.name = resolve_resource_path(ctx.current_project_path, options.product)
        product = Product(ctx, options)
        product.run()
    except Failure as e:
        print("configurator: %s" % e, file=sys.stderr)
        return 2
    for failure in product.failures:
        print("configurator: %s" % failure, file=sys.stderr)
    return 1 if product.failures else 0


if __name__ == "__main__":
    sys.exit(main())
