#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a STEP file says each of its products *is*, beside its shape.

A STEP file names a product and places it; most of what else it may say about
one is in the PDM half of the schema, which every application protocol shares
(the PDM Schema Usage Guide, and the CAx-IF Recommended Practices built on it):

* **identity**: the 'PRODUCT' id, which is its part number, and the id of the
  'PRODUCT_DEFINITION_FORMATION' that is the version of it a file holds;
* **make or buy**: 'PRODUCT_DEFINITION_FORMATION_WITH_SPECIFIED_SOURCE', whose
  'make_or_buy' says the product is '.MADE.' or '.BOUGHT.';
* **category**: the 'PRODUCT_RELATED_PRODUCT_CATEGORY's that list it - 'part',
  'assembly', 'detail', 'standard', 'raw material';
* **who**: 'APPLIED_ORGANIZATION_ASSIGNMENT's, each an 'ORGANIZATION' in an
  'ORGANIZATION_ROLE' - 'supplier', 'manufacturer', 'id owner', 'creator' - over
  the product, its version or its definition;
* **user-defined attributes**: the 'PROPERTY_DEFINITION's a CAD application
  hangs on a product, as 'step_metadata' reads them;
* **density**: the 'material property' named 'density', in whatever mass and
  length units the file states it in;
* **geometric validation properties**: what the writer measured of the shape -
  its 'volume', 'surface area' and 'centroid' - for whoever reads it back to
  compare with what they read (CAx-IF, "Geometric and Assembly Validation
  Properties").

Read as text, for the reason 'step_metadata' gives: OCCT reads little of this,
and none of it into a form this process can ask for. Keyed by the
'PRODUCT_DEFINITION' each fact is about, which is what a
'NEXT_ASSEMBLY_USAGE_OCCURRENCE' places, so a reader of the assembly tree finds
the facts of a node through the occurrence that placed it.

Lengths come out in millimetres, areas in mm^2, volumes in mm^3 and a density
in kg/m^3, converted from the units the file states. A value whose unit the
file does not state is read in the units of the representation it is in, and
says so ('unitStated'), so that a comparison can tell a value it could check
from one it had to assume the units of.
"""

import math
import re
from typing import Any, cast

import step_metadata

# The properties that are not user-defined attributes: the CAx-IF's own, read
# below for what each says, and the definitions that only carry a shape.
_RESERVED = (
    "geometric validation property",
    "assembly validation property",
    "material property",
    "shape for validation properties",
    "shape for property",
)

# What an organization's role is called, lower-cased.
SUPPLIER_ROLES = ("supplier", "manufacturer", "vendor", "wholesaler", "design supplier")

_PREFIXES = {
    "EXA": 1e18,
    "PETA": 1e15,
    "TERA": 1e12,
    "GIGA": 1e9,
    "MEGA": 1e6,
    "KILO": 1e3,
    "HECTO": 1e2,
    "DECA": 1e1,
    "DECI": 1e-1,
    "CENTI": 1e-2,
    "MILLI": 1e-3,
    "MICRO": 1e-6,
    "NANO": 1e-9,
    "PICO": 1e-12,
    "FEMTO": 1e-15,
    "ATTO": 1e-18,
}

# An SI unit's name -> (its dimensions, its size in metres and kilograms).
_SI = {
    "METRE": ({"length": 1}, 1.0),
    "SQUARE_METRE": ({"length": 2}, 1.0),
    "CUBIC_METRE": ({"length": 3}, 1.0),
    "GRAM": ({"mass": 1}, 1e-3),
}


class _File:
    """The records of one DATA section, each read into its entity (or parts) and arguments when asked."""

    def __init__(self, text: str):
        text = step_metadata._without_comments(text)
        cut = step_metadata._outside_strings(text, "DATA;")
        body = text if cut < 0 else text[cut + len("DATA;") :]
        self.records = {}
        self.by_kind = {}
        for id, entity, inside in step_metadata._scan(body):
            if entity:
                self.records[id] = (entity, inside, None)
                kinds = (entity,)
            else:
                parts = {name: arguments for name, arguments in step_metadata._parts(inside)}
                self.records[id] = ("", inside, parts)
                kinds = tuple(parts)
            for kind in kinds:
                self.by_kind.setdefault(kind, []).append(id)

    def of(self, kind):
        """'(id, arguments)' of every simple record of 'kind', in file order."""
        for id in self.by_kind.get(kind, ()):
            entity, inside, _ = self.records[id]
            if entity == kind:
                yield id, step_metadata._arguments(inside)

    def kind(self, id):
        record = self.records.get(id)
        return record[0] if record else None

    def arguments(self, id):
        record = self.records.get(id)
        if record is None or not record[0]:
            return None
        return step_metadata._arguments(record[1])

    def parts(self, id):
        """A complex record's parts, '{entity: arguments}', or None for a simple one."""
        record = self.records.get(id)
        if record is None or record[0]:
            return None
        return {name: step_metadata._arguments(arguments) for name, arguments in record[2].items()}


def _ref(argument):
    return step_metadata._reference(argument)


def _refs(argument) -> list:
    return [int(ref) for ref in re.findall(r"#(\d+)", argument or "")]


def _text(argument):
    value = step_metadata.decoded(argument) if argument is not None else None
    if value is None:
        return None
    value = value.strip()
    return value or None


def _number(argument):
    """The number in an argument: a bare one, or one wrapped in a measure ('VOLUME_MEASURE(12.5)')."""
    if argument is None:
        return None
    match = re.search(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", argument)
    if match is None:
        return None
    try:
        return float(match.group(0))
    except ValueError:
        return None


class _Reader:
    def __init__(self, text: str):
        self.file = _File(text)
        self._unit_cache = {}

    # -- units --------------------------------------------------------------

    def unit(self, id, depth=0):
        """'(dimensions, factor)' of the unit record 'id': its dimensions in length and mass, and its size in SI.

        None for a unit this cannot read, or a reference to nothing.
        """
        if id is None or depth > 8:
            return None
        if id in self._unit_cache:
            return self._unit_cache[id]
        found = self._unit(id, depth)
        self._unit_cache[id] = found
        return found

    def _unit(self, id, depth):
        kind = self.file.kind(id)
        # 'AREA_UNIT' and 'VOLUME_UNIT' are derived units of their own (ISO
        # 10303-41), stated with the elements a 'DERIVED_UNIT' is: the metre,
        # squared or cubed.
        if kind in ("DERIVED_UNIT", "AREA_UNIT", "VOLUME_UNIT"):
            arguments = self.file.arguments(id) or []
            dimensions, factor = {}, 1.0
            for element in _refs(arguments[0] if arguments else ""):
                element_arguments = self.file.arguments(element) or []
                if len(element_arguments) < 2:
                    return None
                base = self.unit(_ref(element_arguments[0]), depth + 1)
                exponent = _number(element_arguments[1])
                if base is None or exponent is None:
                    return None
                for name, power in base[0].items():
                    dimensions[name] = dimensions.get(name, 0) + power * exponent
                factor *= base[1] ** exponent
            return {name: power for name, power in dimensions.items() if power}, factor
        parts = self.file.parts(id)
        if parts is None:
            return None
        if "SI_UNIT" in parts:
            arguments = parts["SI_UNIT"]
            prefix = (arguments[0] or "").strip(".") if arguments else ""
            name = (arguments[1] or "").strip(".") if len(arguments) > 1 else ""
            if name not in _SI:
                return None
            dimensions, size = _SI[name]
            # A prefix scales the length it is a power of: the millimetre
            # cubed is what '.MILLI. .CUBIC_METRE.' is written for.
            scale = _PREFIXES.get(prefix, 1.0)
            power = sum(dimensions.values())
            return dict(dimensions), size * scale**power
        if "CONVERSION_BASED_UNIT" in parts:
            arguments = parts["CONVERSION_BASED_UNIT"]
            measure = self.file.parts(_ref(arguments[1])) if len(arguments) > 1 else None
            measure = measure or {}
            if not measure:
                measure_arguments = self.file.arguments(_ref(arguments[1])) if len(arguments) > 1 else None
            else:
                # 'MEASURE_WITH_UNIT' holds the two arguments; its subtype beside
                # it in the record ('LENGTH_MEASURE_WITH_UNIT()') holds none.
                measure_arguments = next(
                    (value for key, value in measure.items() if key.endswith("MEASURE_WITH_UNIT") and len(value) >= 2),
                    None,
                )
            if not measure_arguments or len(measure_arguments) < 2:
                return None
            value = _number(measure_arguments[0])
            base = self.unit(_ref(measure_arguments[1]), depth + 1)
            if value is None or base is None:
                return None
            return base[0], base[1] * value
        return None

    def context_length(self, context_id):
        """Metres per length unit of a representation context, or None if it states none."""
        parts = self.file.parts(context_id)
        if not parts or "GLOBAL_UNIT_ASSIGNED_CONTEXT" not in parts:
            return None
        for unit in _refs(parts["GLOBAL_UNIT_ASSIGNED_CONTEXT"][0] if parts["GLOBAL_UNIT_ASSIGNED_CONTEXT"] else ""):
            found = self.unit(unit)
            if found is not None and found[0] == {"length": 1}:
                return found[1]
        return None

    # -- the product structure ---------------------------------------------

    def read(self) -> dict:
        products = {}
        for id, arguments in self.file.of("PRODUCT"):
            if len(arguments) >= 2:
                products[id] = {"id": _text(arguments[0]), "name": _text(arguments[1])}
        formations = {}
        for kind in ("PRODUCT_DEFINITION_FORMATION", "PRODUCT_DEFINITION_FORMATION_WITH_SPECIFIED_SOURCE"):
            for id, arguments in self.file.of(kind):
                if len(arguments) < 3:
                    continue
                facts: dict[str, Any] = {"product": _ref(arguments[2])}
                version = _text(arguments[0])
                if version and version.lower() not in ("none", "-", "$"):
                    facts["version"] = version
                if kind.endswith("SPECIFIED_SOURCE") and len(arguments) >= 4:
                    source = (arguments[3] or "").strip().strip(".").upper()
                    if source in ("MADE", "BOUGHT"):
                        facts["makeOrBuy"] = source.lower()
                formations[id] = facts
        definitions = {}
        for kind in ("PRODUCT_DEFINITION", "PRODUCT_DEFINITION_WITH_ASSOCIATED_DOCUMENTS"):
            for id, arguments in self.file.of(kind):
                if len(arguments) >= 3 and _ref(arguments[2]) in formations:
                    definitions[id] = _ref(arguments[2])

        shapes = {}
        for id, arguments in self.file.of("PRODUCT_DEFINITION_SHAPE"):
            if len(arguments) >= 3:
                shapes[id] = _ref(arguments[2])

        facts = {}
        for definition, formation in definitions.items():
            stated = formations[formation]
            product = products.get(stated["product"]) or {}
            one = {key: value for key, value in product.items() if value}
            for key in ("version", "makeOrBuy"):
                if key in stated:
                    one[key] = stated[key]
            facts[definition] = one

        # What each record a fact may be stated against stands for: the
        # definitions it reaches. A product, or a version of it, may have more
        # than one definition - a design view and a manufacturing one - and what
        # is said of the product is said of each of them. A definition, and its
        # shape, are only themselves.
        owner = {definition: [definition] for definition in definitions}
        for definition, formation_id in definitions.items():
            for record in (formation_id, formations[formation_id]["product"]):
                reached = owner.setdefault(record, [])
                if definition not in reached:
                    reached.append(definition)
        for shape, of in shapes.items():
            if of in definitions:
                owner[shape] = [of]

        self._categories(facts, owner)
        self._organizations(facts, owner)
        self._properties(facts, owner)

        occurrences = {}
        relating, related = set(), set()
        for id, arguments in self.file.of("NEXT_ASSEMBLY_USAGE_OCCURRENCE"):
            if len(arguments) >= 5:
                relating.add(_ref(arguments[3]))
                used = _ref(arguments[4])
                related.add(used)
                if used in definitions:
                    occurrences[id] = used
        roots = [definition for definition in (relating or set(definitions)) if definition not in related]
        root = roots[0] if len(roots) == 1 else None
        return {
            "definitions": {id: one for id, one in facts.items() if one},
            "occurrences": occurrences,
            "root": root,
        }

    def _categories(self, facts, owner):
        for _, arguments in self.file.of("PRODUCT_RELATED_PRODUCT_CATEGORY"):
            name = _text(arguments[0]) if arguments else None
            if not name or len(arguments) < 3:
                continue
            for product in _refs(arguments[2]):
                for definition in owner.get(product, ()):
                    if definition in facts:
                        categories = facts[definition].setdefault("categories", [])
                        if name not in categories:
                            categories.append(name)

    def _organizations(self, facts, owner):
        names = {}
        for id, arguments in self.file.of("ORGANIZATION"):
            if len(arguments) >= 2:
                names[id] = _text(arguments[1]) or _text(arguments[0])
        roles = {}
        for id, arguments in self.file.of("ORGANIZATION_ROLE"):
            if arguments:
                roles[id] = (_text(arguments[0]) or "").lower()
        for kind in ("APPLIED_ORGANIZATION_ASSIGNMENT", "CC_DESIGN_PERSON_AND_ORGANIZATION_ASSIGNMENT"):
            for _, arguments in self.file.of(kind):
                if kind != "APPLIED_ORGANIZATION_ASSIGNMENT" or len(arguments) < 3:
                    continue
                organization = names.get(_ref(arguments[0]))
                role = roles.get(_ref(arguments[1]))
                if not organization or not role:
                    continue
                for item in _refs(arguments[2]):
                    for definition in owner.get(item, ()):
                        if definition in facts:
                            who = facts[definition].setdefault("organizations", {}).setdefault(role, [])
                            if organization not in who:
                                who.append(organization)

    def _properties(self, facts, owner):
        definitions = {}
        for id, arguments in self.file.of("PROPERTY_DEFINITION"):
            if len(arguments) >= 3:
                definitions[id] = (
                    (_text(arguments[0]) or "").lower(),
                    _text(arguments[1]),
                    _ref(arguments[2]),
                    _text(arguments[0]),
                )
        representations = {}
        for id, arguments in self.file.of("PROPERTY_DEFINITION_REPRESENTATION"):
            if len(arguments) >= 2:
                representations.setdefault(_ref(arguments[0]), []).append(_ref(arguments[1]))

        for id, (name, description, target, spelled) in definitions.items():
            for definition in owner.get(target, ()):
                if definition not in facts:
                    continue
                for representation in representations.get(id, ()):
                    arguments = self.file.arguments(representation)
                    if not arguments or len(arguments) < 2:
                        continue
                    items = _refs(arguments[1])
                    context = _ref(arguments[2]) if len(arguments) > 2 else None
                    if name == "geometric validation property":
                        self._validation(facts[definition], items, context)
                    elif name == "material property" and (description or "").lower() == "density":
                        self._density(facts[definition], items)
                    elif name in _RESERVED or not spelled:
                        continue
                    else:
                        pairs = self._pairs(items)
                        if pairs:
                            facts[definition].setdefault("attributes", {}).setdefault(spelled, {}).update(pairs)

    def _pairs(self, items) -> dict:
        pairs = {}
        for item in items:
            arguments = self.file.arguments(item)
            if arguments:
                key = _text(arguments[0])
                if key:
                    pairs[key] = step_metadata._value(arguments[1]) if len(arguments) > 1 else None
                continue
            parts = self.file.parts(item) or {}
            key = _text((parts.get("REPRESENTATION_ITEM") or [None])[0])
            measure = parts.get("MEASURE_WITH_UNIT") or next(
                (value for part, value in parts.items() if part in step_metadata._ITEMS), None
            )
            if key and measure:
                pairs[key] = step_metadata._value(measure[0])
        return pairs

    def _measure(self, item):
        """'(name, value, unit)' of a measure item, simple or complex; None for anything else."""
        arguments = self.file.arguments(item)
        if arguments is not None:
            if self.file.kind(item) != "MEASURE_REPRESENTATION_ITEM" or len(arguments) < 2:
                return None
            return (
                (_text(arguments[0]) or "").lower(),
                _number(arguments[1]),
                _ref(arguments[2]) if len(arguments) > 2 else None,
            )
        parts = self.file.parts(item) or {}
        key = _text((parts.get("REPRESENTATION_ITEM") or [None])[0])
        measure = parts.get("MEASURE_WITH_UNIT")
        if not key or not measure:
            return None
        return key.lower(), _number(measure[0]), _ref(measure[1]) if len(measure) > 1 else None

    def _validation(self, one, items, context):
        metres = self.context_length(context)
        stated = one.setdefault("validation", {})
        for item in items:
            if self.file.kind(item) == "CARTESIAN_POINT":
                arguments = self.file.arguments(item) or []
                if (_text(arguments[0]) or "").lower() not in ("centre point", "center point"):
                    continue
                point = [_number(value) for value in re.findall(r"[^,()]+", arguments[1] if len(arguments) > 1 else "")]
                if len(point) == 3 and None not in point:
                    stated["centroid"] = [value * (metres or 1e-3) * 1e3 for value in cast("list[float]", point)]
                    stated["centroidUnitStated"] = metres is not None
                continue
            measured = self._measure(item)
            if measured is None or measured[1] is None:
                continue
            name, value, unit = measured
            assert value is not None
            for key, power in (("volume", 3), ("area", 2)):
                if not name.startswith(key) and not (key == "area" and "area" in name):
                    continue
                found = self.unit(unit)
                if found is not None and found[0] == {"length": power}:
                    stated[key] = value * found[1] / (1e-3**power)
                    stated[key + "UnitStated"] = True
                else:
                    stated[key] = value * ((metres or 1e-3) ** power) / (1e-3**power)
                    stated[key + "UnitStated"] = False
                break
        if not stated:
            one.pop("validation")

    def _density(self, one, items):
        for item in items:
            measured = self._measure(item)
            if measured is None or measured[1] is None:
                continue
            _, value, unit = measured
            assert value is not None
            found = self.unit(unit)
            if found is None:
                # No unit to read: the CAx-IF practice states a density in g/cm^3.
                one["density"] = value * 1000.0
                return
            dimensions, factor = found
            mass, length = dimensions.get("mass", 0), dimensions.get("length", 0)
            if mass > 0 and length != 0:
                # A mass and a length: a density, whatever powers the writer
                # gave them. OCCT writes its g/cm^3 as 'g^3 * cm^2' -- both
                # positive -- so the powers are not read, and the sizes of the
                # two units are.
                mass_size = self._size(unit, "mass")
                length_size = self._size(unit, "length")
                if mass_size and length_size:
                    one["density"] = value * mass_size / length_size**3
                    return
            if math.isfinite(factor) and mass == 1 and length == -3:
                one["density"] = value * factor
                return

    def _size(self, unit, dimension):
        """The size in SI of the one base unit of 'dimension' a derived unit is made of, or None."""
        if self.file.kind(unit) not in ("DERIVED_UNIT", "AREA_UNIT", "VOLUME_UNIT"):
            return None
        arguments = self.file.arguments(unit) or []
        for element in _refs(arguments[0] if arguments else ""):
            element_arguments = self.file.arguments(element) or []
            base = self.unit(_ref(element_arguments[0])) if element_arguments else None
            if base is not None and base[0] == {dimension: 1}:
                return base[1]
        return None


def read(text: str) -> dict:
    """What the Part 21 'text' says each of its products is (see the module).

    ``{"definitions": {<PRODUCT_DEFINITION>: facts}, "occurrences":
    {<NEXT_ASSEMBLY_USAGE_OCCURRENCE>: <PRODUCT_DEFINITION>}, "root":
    <PRODUCT_DEFINITION> | None}``. Each 'facts' holds what the file states and
    nothing it does not: 'id', 'name', 'version', 'makeOrBuy', 'categories',
    'organizations' ('{role: [names]}'), 'attributes' ('{property: {key:
    value}}'), 'density' (kg/m^3) and 'validation' ('volume' mm^3, 'area' mm^2,
    'centroid' mm, each with '<key>UnitStated').
    """
    return _Reader(text).read()


# What a product may say of itself that is more than what it is called.
_INFORMATIVE = ("version", "makeOrBuy", "organizations", "attributes", "density", "validation")


def informative(products: dict) -> bool:
    """Whether any product the file places says more than its name: worth telling each node which it is.

    A part number is more than a name where it is not the name again, which is
    what most exporters write; a category of 'part' or 'assembly' is what
    every product is.
    """
    for facts in products["definitions"].values():
        if facts.get("id") and facts.get("id") != facts.get("name"):
            return True
        if any(facts.get(key) for key in _INFORMATIVE):
            return True
        if any(category.lower() not in ("part", "assembly") for category in facts.get("categories") or []):
            return True
    return False


def of_occurrence(products: dict, occurrence) -> dict:
    """The facts of the product an occurrence places, or of the root when 'occurrence' is None."""
    definition = products["occurrences"].get(occurrence) if occurrence is not None else products.get("root")
    return products["definitions"].get(definition) or {}


# The kinds of AP242 assembly constraint (ISO 10303-109, the 'assembly
# constraints' module): each says something about two constituents' geometry.
CONSTRAINT_KINDS = (
    "COAXIAL_ASSEMBLY_CONSTRAINT",
    "INCIDENCE_ASSEMBLY_CONSTRAINT",
    "PARALLEL_ASSEMBLY_CONSTRAINT",
    "PARALLEL_ASSEMBLY_CONSTRAINT_WITH_DIMENSION",
    "PERPENDICULAR_ASSEMBLY_CONSTRAINT",
    "TANGENT_ASSEMBLY_CONSTRAINT",
    "ANGLE_ASSEMBLY_CONSTRAINT_WITH_DIMENSION",
    "SURFACE_DISTANCE_ASSEMBLY_CONSTRAINT_WITH_DIMENSION",
    "FIXED_CONSTITUENT_ASSEMBLY_CONSTRAINT",
)

# What AP242 edition 2 calls two occurrences mated together.
MATED = "mated assembly occurrence relationship"


def matings(text: str) -> dict:
    """How the file says its occurrences are joined: '{"mated": [...], "constraints": {kind: count}}'.

    Each mating is '{"relating": <NAUO>, "related": <NAUO>, "types": [...]}':
    AP242 edition 2's mating structure (ISO/TS 10303-1815), a
    'PRODUCT_DEFINITION_USAGE_RELATIONSHIP' named 'mated assembly occurrence
    relationship' between two occurrences of one assembly, with its 'mating
    types' - 'bolted joint', 'welding', 'gluing', 'press fit' and the rest of
    the module's list - as the names of the items of a property of that name.
    The assembly constraints (ISO 10303-109) are counted by kind and not placed:
    each ties a face, an axis or a point of one constituent's shape to another's,
    which says how two parts were mated in the CAD tool, but none says which
    occurrence of a product it is about without the representation relationships
    that place it, and no CAD tool is known to write them.
    """
    reader = _Reader(text)
    file = reader.file
    mated = {}
    for id, arguments in file.of("PRODUCT_DEFINITION_USAGE_RELATIONSHIP"):
        if len(arguments) >= 5 and (_text(arguments[1]) or "").lower() == MATED:
            mated[id] = {"relating": _ref(arguments[3]), "related": _ref(arguments[4]), "types": []}
    if mated:
        representations = {}
        for id, arguments in file.of("PROPERTY_DEFINITION_REPRESENTATION"):
            if len(arguments) >= 2:
                representations.setdefault(_ref(arguments[0]), []).append(_ref(arguments[1]))
        for id, arguments in file.of("PROPERTY_DEFINITION"):
            if len(arguments) < 3 or (_text(arguments[0]) or "").lower() != "mating types":
                continue
            target = mated.get(_ref(arguments[2]))
            if target is None:
                continue
            for representation in representations.get(id, ()):
                rep_arguments = file.arguments(representation) or []
                for item in _refs(rep_arguments[1] if len(rep_arguments) > 1 else ""):
                    item_arguments = file.arguments(item) or []
                    kind = _text(item_arguments[0]) if item_arguments else None
                    if kind and kind not in target["types"]:
                        target["types"].append(kind)
    constraints = {}
    for kind in CONSTRAINT_KINDS:
        count = len(file.by_kind.get(kind, ()))
        if count:
            constraints[kind.lower()] = count
    return {"mated": list(mated.values()), "constraints": constraints}
