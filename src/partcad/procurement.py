#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a part is procured as: itself, bought, or the stock it is made from.

One rule, used by everything that asks "what do I have to get hold of to have
this part": the supply bill of materials, the cart `pc supply` fills, the
grouped and detailed bills of materials the documents are written from, and the
manufacturability test.

* A part with a `vendor` and an `sku` is **bought**, as itself.
* So is a part that says neither but that an alias says them for: an `alias` of
  the part, loaded in any package, that names a `vendor` and an `sku` of its own
  is a way to order it (see `offers`). One part sold in several pack sizes - a
  resistor on cut tape and on a reel of 5000 - is written that way, one alias
  per SKU with its own `count_per_sku`, and a catalogue that serves the part
  once and its packagings as aliases of it makes the part buyable without
  restating any of them on the part itself.
* A part with manufacturing instructions and nothing to buy it by is **made**.
  Whoever builds the assembly is taken at their word that they can make it --
  PartCAD has the instructions and, until it learns otherwise, assumes the
  capabilities to follow them -- so what has to be procured for it is not the
  part but what it is made *from*: the `source:` of its `manufacturing:`
  section, which is procured by this same rule in turn (a blank cut from a
  sheet is procured as the sheet). A part made from nothing it names -- printed,
  formed -- needs nothing procured at all. A printed part may name a `source:`
  too, and it is not stock: it is the *design* the print is a print of, and
  nothing of it goes into the printer but the material (see
  'part_config_manufacturing.ADDITIVE_REQUIRED').
* Unless a manufacturer makes it: a part with manufacturing instructions and
  nothing to buy it by can be **bought made to order**, as itself, from a
  'manufacturer' provider that takes its CAD model (see 'manufacturers_async').
  Which ones it is routed to is the suppliers its package names, in their
  order, and after them every other manufacturer declared in a package the
  context has loaded -- 'suppliers:' loads a provider and gives it a priority,
  and any provider whose capabilities match may be chosen. A manufacturer has
  the part when it names its manufacturing method among its 'methods', works
  its material, colour and finish, and takes a format PartCAD writes; asking
  that runs the provider's 'caps', once per provider.
* A part that says neither is procured as itself, so that whatever is asked of
  it afterwards fails where it can be seen rather than being dropped here.

A part that can be both bought and made is procured as bought -- by its SKU, or
made to order -- unless the user chose to build it (see
'partcad.build_plan.chosen_builds', which is how their Build vs Buy choices
reach 'procured_as' and every walk built on it). Whether anybody actually has
it is the market's question, which the manufacturability test asks and falls
back from; a bill of materials is answered offline, except for which
manufacturers say they work a part's material.

One piece of stock is counted per part made from it. Cutting several parts out
of one board is a question of layout, which PartCAD does not answer yet, so the
count is what buying for each part separately would take -- an upper bound, and
never short.
"""

import contextlib
import contextvars
import threading
import typing

from partcad_utils.utils import resolve_resource_path

from . import logging as pc_logging
from .part_config import PartConfiguration
from .part_config_manufacturing import METHOD_ADDITIVE, METHOD_FORMING, SKIPPED_MARK, method_name
from .shape_config_store import STORE_PROPERTIES, ShapeConfigStore

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project
    from .shape import Shape

# How many stock references are followed before giving up on a cycle -- a part
# whose stock is, eventually, itself.
MAX_STOCK_DEPTH = 16
# How far a chain of aliases is followed back to the part it ends at: an alias
# of an alias of a part is a way to order the part as much as an alias of it.
MAX_ALIAS_DEPTH = 16


def is_bought(part: "Shape", ctx: typing.Optional["Context"] = None) -> bool:
    """Whether the part says what to order it by, or an alias of it does (see 'offers').

    Without a context only the part's own record is asked: the aliases are
    found among the packages a context has loaded.
    """
    return bool(offers(part, ctx))


def offers(part: "Shape", ctx: typing.Optional["Context"] = None, _depth=0) -> list:
    """The ways to order one 'part', as '(name, ShapeConfigStore)' pairs, fewest items per SKU first.

    The part's own record when it has one, and nothing else: what a part says
    it is bought as is what it is bought as. Otherwise every alias of it that
    is loaded and names a vendor and an SKU of its own (see 'alias_offers'),
    each with its own pack size. And where there is none and the part is itself
    a plain alias -- the object it names under another name, a part whose
    manufacturing is skipped among them ('named_by_alias') -- the ways to order
    what it names. [] when there is none of these, and the part is not bought.
    """
    name = "%s:%s" % (part.project_name, part.name)
    own = part.get_store_data()
    if own.is_purchasable:
        return [(name, own)]
    if ctx is None or not hasattr(ctx, "projects"):
        return []
    found = alias_offers(ctx, name)
    if not found and _depth < MAX_ALIAS_DEPTH:
        named = named_by_alias(part, ctx)
        if named is not None:
            found = offers(named, ctx, _depth + 1)
    return found


def named_by_alias(part: "Shape", ctx: typing.Optional["Context"]):
    """The part a plain alias names, or None for any other part.

    An alias is the object it names under another name, so what orders that
    object orders it: a sheet ripped to the width of the sheet is the sheet
    ('manufacturing: skip'), and is bought as the stores sell the sheet. So is
    the enrich a skipped part is where it keeps names of its own. Not an alias
    that moves or scales what it names, which is then another object.
    Looked up quietly: one whose source cannot be found is not bought by it.
    """
    config = getattr(part, "config", None)
    if not isinstance(config, dict):
        return None
    # An enrich gives what it names names of its own, and is another object:
    # unless it is a part whose manufacturing is skipped, which is its source
    # with the names it keeps.
    skipped = config.get("type") == "enrich" and config.get(SKIPPED_MARK)
    if config.get("type") != "alias" and not skipped:
        return None
    if any(key in config for key in ("offset", "scale")):
        return None
    source = config.get("source_resolved") or config.get("source")
    if not isinstance(source, str) or not source or ctx is None:
        return None
    try:
        package, object_name = resolve_resource_path(part.project_name, source)
        project: typing.Optional["Project"] = ctx.get_project(package)
        return project.get_part(object_name, quiet=True) if project is not None else None
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("The source '%s' of the alias '%s' is not found: %s" % (source, part.name, e))
        return None


def alternatives(part: "Shape", ctx: typing.Optional["Context"] = None, _depth=0) -> list:
    """Every way to order 'part' a supplier may take: its own record, if it has one, then each loaded alias of it.

    What 'offers' answers is what the part is bought as when nobody has been
    asked yet, and a part that names its own SKU is bought by it. A supplier
    may not sell that SKU, though: a part Home Depot's package declares is
    still a part Lowe's sells, under an alias of it with Lowe's SKU. So which
    of these a supplier is handed is the supplier's question, asked of each in
    turn (see 'Context.find_part_suppliers'). The aliases come fewest spare
    items first for one of the part; a cart orders them again for its count.
    """
    name = "%s:%s" % (part.project_name, part.name)
    own = part.get_store_data()
    found = [(name, own)] if own.is_purchasable else []
    if ctx is not None and hasattr(ctx, "projects"):
        found += [offer for offer in alias_offers(ctx, name) if offer[0] != name]
        if _depth < MAX_ALIAS_DEPTH and not any(key in (part.config or {}) for key in STORE_PROPERTIES):
            # A plain alias that names no SKU of its own is what it names, and
            # is ordered every way that is (see 'offers'): its source's own
            # record and every alias of that, as well as any record it is lent
            # and any alias of itself -- each once, by what it orders. One that
            # names its own SKU, a store's product, is ordered as it says.
            named = named_by_alias(part, ctx)
            if named is not None:
                seen = {_ordered_as(record) for _name, record in found}
                for offer in alternatives(named, ctx, _depth + 1):
                    if _ordered_as(offer[1]) not in seen:
                        seen.add(_ordered_as(offer[1]))
                        found.append(offer)
    return found


def _ordered_as(record) -> tuple:
    """What a store record orders: the same vendor, SKU and pack under two names is one way to order a part."""
    return (record.vendor, record.sku, record.count_per_sku)


def by_count(offers_: list, count=1) -> list:
    """'offers_' in the order 'choose' prefers them for 'count' of the part: fewest spare items, then fewest SKUs."""
    count = max(int(count or 1), 1)

    def cost(offer):
        per = max(int(offer[1].count_per_sku or 1), 1)
        skus = -(-count // per)
        return (skus * per - count, skus, offer[0])

    return sorted(offers_, key=cost)


def load_suppliers(ctx: "Context", suppliers) -> None:
    """Load the packages of 'suppliers', '{provider: extra}' as 'Project.get_suppliers' gives them.

    A store's package is where the aliases are that say what it sells, and an
    alias counts once its package is loaded (see 'alias_offers'). So the stores
    a package names as its suppliers are loaded before what it is made of is
    procured: a desk that lists Home Depot and Lowe's is bought from either, by
    the aliases each of them publishes of the lumber it is cut from.
    """
    for supplier in suppliers or ():
        package_name, _ = resolve_resource_path(getattr(ctx, "current_project_path", "//"), supplier)
        if package_name and package_name not in ctx.projects:
            try:
                ctx.get_project(package_name)
            except Exception as e:  # pylint: disable=broad-except
                pc_logging.debug("The supplier package '%s' did not load: %s" % (package_name, e))


def choose(offers_: list, count=1):
    """Which of 'offers_' to order 'count' of the part by, or None when there are none.

    The one that buys the fewest items beyond 'count', and of those the one
    that takes the fewest SKUs: ten resistors are bought off cut tape, five
    thousand as the reel, and 120 screws as five bags of 25 rather than two of
    100. Offline, like the rest of a bill of materials - which pack is cheaper
    is the store's answer, and a quote asks it of whatever this chose.
    """
    if not offers_:
        return None
    return by_count(offers_, count)[0]


def store_record(part: "Shape", ctx: typing.Optional["Context"] = None, count=1) -> ShapeConfigStore:
    """What 'count' of 'part' are ordered by: the record of the offer 'choose' picks, or the part's own."""
    chosen = choose(offers(part, ctx), count)
    return chosen[1] if chosen is not None else part.get_store_data()


def alias_offers(ctx: "Context", target: str) -> list:
    """The aliases of 'target' loaded so far that name a vendor and an SKU, as 'offers' lists them.

    "Loaded": declared in a package the context has loaded, or served by a
    repository plugin and asked for already (see
    'Project.known_object_configs'). Nothing is fetched to answer - listing a
    catalogue of a hundred thousand parts to find out whether one of them
    points here is not something a bill of materials can afford - so a
    catalogue's alias counts once something has asked for it: a search, a
    listing, an assembly that uses it.

    Followed through chains of aliases: an alias of an alias of 'target' orders
    the geometry of 'target' as much as an alias of it does.
    """
    return list(_alias_index(ctx).get(target, ()))


_INDEX_LOCK = threading.Lock()


def _alias_index(ctx) -> dict:
    """'{target: offers}' over every alias the context has loaded, rebuilt when that changes.

    Kept on the context with the count it was built from, one per package (see
    'Project.known_object_count'), which is what loading another package or
    another declaration changes: asked once per line of a bill of materials, a
    scan of every declaration in every package would otherwise be repeated for
    each of them.
    """
    projects = list(ctx.projects.values())
    signature = tuple((id(project), project.known_object_count("part")) for project in projects)
    with _INDEX_LOCK:
        cached = getattr(ctx, "_purchase_alias_index", None)
        if cached is not None and cached[0] == signature:
            return cached[1]
    sources = {}
    records = {}
    for project in projects:
        for name, config in project.known_object_configs("part"):
            if not isinstance(config, dict) or config.get("type") != "alias":
                continue
            source = _alias_source(ctx, project, name, config)
            if source is None:
                continue
            qualified = "%s:%s" % (project.name, name)
            sources[qualified] = source
            if config.get("vendor") and config.get("sku"):
                records[qualified] = ShapeConfigStore(
                    {key: config[key] for key in STORE_PROPERTIES if config.get(key) is not None}
                )
    index = {}
    for qualified, record in records.items():
        target, seen = sources[qualified], {qualified}
        for _ in range(MAX_ALIAS_DEPTH):
            if target is None or target in seen:
                break
            index.setdefault(target, []).append((qualified, record))
            seen.add(target)
            target = sources.get(target)
    for found in index.values():
        found.sort(key=lambda offer: (max(int(offer[1].count_per_sku or 1), 1), offer[0]))
    with _INDEX_LOCK:
        ctx._purchase_alias_index = (signature, index)
    return index


def _alias_source(ctx: "Context", project: "Project", name: str, config: dict):
    """The '<package>:<part>' an alias declaration points at, as its factory resolves it; or None."""
    resolved = config.get("source_resolved")
    if resolved:
        return resolved
    from partcad_utils.utils import format_parameterized_name

    from . import cmf, reference

    try:
        declaration = config if "name" in config else dict(config, name=name)
        source = reference.source_of(project, project.name, declaration, "part")
        if config.get("with"):
            package_name, object_name = reference.split(source)
            parameters = cmf.canonical_parameters(ctx, config["with"], project.name)
            source = package_name + ":" + format_parameterized_name(object_name, parameters)
    except Exception as e:
        pc_logging.debug("Not following the alias '%s:%s': %s" % (project.name, name, e))
        return None
    return source


def is_made(part: "Shape") -> bool:
    """Whether the part carries manufacturing instructions."""
    return bool(PartConfiguration.get_manufacturing_data(part).method)


def stock_name(part: "Shape") -> str | None:
    """The fully qualified name of what the part is made from, or None.

    Resolved against the package the part is declared in, like every other
    reference a part makes (see 'test.manufacturability_reference').

    None for a printed or a molded part whatever it names: its `source:` is its
    design, or its mold's cavity, and neither is something anybody orders to
    make it.
    """
    data = PartConfiguration.get_manufacturing_data(part)
    if not data.method or not data.source or data.method in (METHOD_ADDITIVE, METHOD_FORMING):
        return None
    project_name, object_name = resolve_resource_path(part.project_name, data.source)
    return "%s:%s" % (project_name, object_name)


async def get_part_async(ctx: "Context", name: str):
    """The part a fully qualified name refers to, or None, quietly."""
    project_name, _, object_name = name.partition(":")
    project: typing.Optional["Project"] = ctx.get_project(project_name)
    if project is None:
        return None
    return await project.get_part_async(object_name, quiet=True)


async def procured_as(ctx: "Context", part, build=frozenset()) -> list:
    """The fully qualified names one instance of 'part' is procured as.

    'build' is the names the user chose to build although they can be bought
    (see 'partcad.build_plan.chosen_builds'): such a part, and such a piece of
    stock further down, is procured as what it is made from, like a part that
    nobody sells.

    Usually one name, and never more than one per level: [the part] when it is
    bought - by its SKU, or made to order by a manufacturer - or is neither
    bought nor made, [the stock, followed] when it is made from stock, and []
    when it is made from nothing it names. A stock reference
    that resolves to nothing is kept as the name it was written as, so that the
    cart and the test say it is missing rather than the part being dropped.
    """
    name = "%s:%s" % (part.project_name, part.name)
    for _ in range(MAX_STOCK_DEPTH):
        if not is_made(part) or (
            name not in build and (is_bought(part, ctx) or await is_made_to_order_async(ctx, part))
        ):
            return [name]
        stock = stock_name(part)
        if stock is None:
            return []
        resolved = await get_part_async(ctx, stock)
        if resolved is None:
            return [stock]
        part, name = resolved, "%s:%s" % (resolved.project_name, resolved.name)
    # A cycle. Reported and procured as the last name reached, so that the
    # bill of materials is short by nothing and the cart names what it could
    # not resolve.
    pc_logging.error("'%s' is made from stock that is, eventually, itself" % name)
    return [name]


#
# Made to order
#

# The type of a provider that makes what it is sent the CAD model of (see
# "Providers" in the documentation): it sells no SKUs, and has a part when it
# works its material and takes a format PartCAD writes.
MANUFACTURER = "manufacturer"

# The formats PartCAD sends a manufacturer the CAD model in, of those its
# capabilities list (see 'PluginFactoryProviderManufacturer.load').
CAD_FORMATS = ("step",)


def is_manufacturer(provider) -> bool:
    """Whether 'provider' is a manufacturer: one declared as such, or an enrich of one."""
    config = getattr(provider, "config", None)
    return isinstance(config, dict) and config.get("type") == MANUFACTURER


def caps_formats(caps) -> list:
    """The formats a manufacturer's capabilities say it takes, in lower case.

    'formats' is what PartCAD has always read. The documentation spelled it
    'format' until it was corrected, and a provider written from it says that,
    so it is read too.
    """
    if not isinstance(caps, dict):
        return []
    formats = caps.get("formats", caps.get("format"))
    if isinstance(formats, str):
        formats = [formats]
    if not isinstance(formats, (list, tuple)):
        return []
    return [str(found).lower() for found in formats]


def accepts_cad(caps) -> bool:
    """Whether a manufacturer takes the CAD model of a part in a format PartCAD writes."""
    return any(found in CAD_FORMATS for found in caps_formats(caps))


# The key of a manufacturer's capabilities that lists the manufacturing methods
# it makes parts by ('additive', 'subtractive', 'sheet_metal', ...: see
# 'part_config_manufacturing').
METHODS_CAPABILITY = "methods"


def caps_methods(caps) -> list:
    """The manufacturing methods a manufacturer's capabilities say it makes parts by, in lower case."""
    if not isinstance(caps, dict):
        return []
    methods = caps.get(METHODS_CAPABILITY)
    if isinstance(methods, str):
        methods = [methods]
    if not isinstance(methods, (list, tuple)):
        return []
    return [str(found).lower() for found in methods]


def manufacturing_method(obj: "Shape") -> str | None:
    """The name of the manufacturing method 'obj' declares, or None: for a part that says none, and for anything not a part."""
    from .part import Part

    if not isinstance(obj, Part):
        return None
    return method_name(PartConfiguration.get_manufacturing_data(obj).method)


def makes_by(caps, method) -> bool:
    """Whether a manufacturer makes parts by 'method', as its capabilities say ('methods').

    A part that declares no method is not one this is asked about: what makes
    it is not said, so any manufacturer may. One that declares a method is made
    to order only by a manufacturer that names it -- one that names none says
    nothing about how it makes anything, and a printer sent a part to be milled
    is a quote for the wrong thing.
    """
    if not method:
        return True
    return str(method).lower() in caps_methods(caps)


def loaded_manufacturer_names(ctx: "Context") -> list:
    """Every provider a loaded package declares that may be a manufacturer, by its full name.

    A 'manufacturer', and an 'enrich', which is one when what it enriches is
    (known only once it is made). Not one that says 'abstract: true': that is a
    declaration other providers enrich, and is never asked itself. Read off the
    declarations the context has loaded so far, so nothing is loaded, fetched
    or run to answer -- cheap enough to key a cached verdict on (see
    'ManufacturabilityTest.cache_key_suffix').
    """
    names = []
    for project in list(getattr(ctx, "projects", {}).values()):
        known = getattr(project, "known_declarations", None)
        if known is None:
            continue
        for name, config in known("provider"):
            if not isinstance(config, dict) or config.get("abstract") is True:
                continue
            if config.get("type") in (MANUFACTURER, "enrich"):
                names.append("%s:%s" % (project.name, name))
    return sorted(names)


def declared_abstract(ctx: "Context", name: str) -> bool:
    """Whether the provider declaration 'name' names says 'abstract: true': one others enrich, never asked itself.

    Read off the declaration the name names, and not off the provider it makes:
    an 'enrich' of an abstract declaration carries that declaration's
    configuration, and is a provider all the same.
    """
    package_name, provider_name = resolve_resource_path(getattr(ctx, "current_project_path", "//"), name)
    # An instance named with parameters ('shop;methods=additive') is made of
    # the declaration its name starts with.
    provider_name = provider_name.split(";", 1)[0]
    project = getattr(ctx, "projects", {}).get(package_name)
    known = getattr(project, "known_declarations", None)
    if known is None:
        return False
    for declared, config in known("provider"):
        if declared == provider_name:
            return isinstance(config, dict) and config.get("abstract") is True
    return False


async def manufacturer_candidates(ctx: "Context", part: "Shape", suppliers=None) -> dict:
    """Who 'part' may be routed to as its CAD model, '{provider: extra}', in the order they are asked.

    'suppliers' first - those of what the part is procured for, as a cart hands
    them down - then the suppliers its own package names, and then every other
    manufacturer a loaded package declares. 'suppliers:' loads a provider and
    gives it a priority; it does not keep the others out. Stores among them are
    left in: they are not manufacturers, which is found out once each is made,
    and they are skipped then (see 'manufacturers_async').
    """
    candidates = dict(suppliers or {})
    project: typing.Optional["Project"] = ctx.get_project(part.project_name)
    if project is not None:
        for supplier, extra in (await project.get_suppliers_async()).items():
            candidates.setdefault(supplier, extra)
    load_suppliers(ctx, candidates)
    for name in loaded_manufacturer_names(ctx):
        candidates.setdefault(name, {})
    return candidates


def can_be_made_to_order(part, ctx: typing.Optional["Context"] = None) -> bool:
    """Whether 'part' is one a manufacturer could be sent the CAD model of: made, and not bought by an SKU."""
    from .part import Part

    return isinstance(part, Part) and is_made(part) and not is_bought(part, ctx)


# Whether nobody may be asked anything: see 'asking_nobody'.
_ASKING_NOBODY: contextvars.ContextVar = contextvars.ContextVar("partcad_asking_nobody", default=False)


@contextlib.contextmanager
def asking_nobody():
    """Work out what is procured, and from whom, without asking a provider anything while this is open.

    Whether a part that is made can be bought made to order is a question for
    the manufacturers, and answering it runs each one's 'caps' (see
    'manufacturers_async'). 'pc supply find --list' names who would be asked and
    asks nobody, so for it every manufacturer that would be asked counts as one
    that makes the part: the part is a line of its own, with those
    manufacturers to ask about it, and not the stock it would be made from if
    each of them turned it down.
    """
    token = _ASKING_NOBODY.set(True)
    try:
        yield
    finally:
        _ASKING_NOBODY.reset(token)


# Where why nobody makes a part is written down, for as long as somebody asks for it: see 'hearing_why'.
_WHY: contextvars.ContextVar = contextvars.ContextVar("partcad_why_not_made_to_order", default=None)


@contextlib.contextmanager
def hearing_why():
    """Give what is worked out while this is open a place to say why a part is not bought made to order.

    '{part: {manufacturer: why}}', of the parts that manufacturers were asked
    about and none makes. Such a part is procured as its stock, or as nothing
    where it names none, and so is not in a cart at all: without this a part in
    a colour nobody has is a quote of nothing, with nothing said.
    """
    why: dict = {}
    token = _WHY.set(why)
    try:
        yield why
    finally:
        _WHY.reset(token)


def in_words(refusals: dict) -> str:
    """Why nobody makes a part, as 'hearing_why' has it: 'shop: it has no ...; other: it does not make ...'."""
    return "; ".join("%s: %s" % one for one in refusals.items())


async def manufacturers_async(ctx: "Context", part: "Shape", suppliers=None) -> list:
    """The manufacturers 'part' is routed to as its CAD model, as providers, in the order a cart asks them.

    [] for a part that is not made, or that is bought by an SKU, and for one
    no manufacturer has. A manufacturer has it when it makes parts by the
    part's manufacturing method, works its material, colour and finish, and
    takes a format PartCAD writes (see
    'PluginFactoryProviderManufacturer.is_part_available'). Asking that runs
    the provider's 'caps', which each provider answers once (see
    'Plugin.get_caps'); the part's material is read only once there is a
    manufacturer to ask. Inside 'asking_nobody', every one that would be asked.
    """
    if not can_be_made_to_order(part, ctx):
        return []
    manufacturers = []
    for name, extra in (await manufacturer_candidates(ctx, part, suppliers)).items():
        if declared_abstract(ctx, name):
            # Named under 'suppliers:' all the same: it is still not asked.
            continue
        try:
            provider = ctx.get_provider(name, extra)
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.debug("Not routing to '%s': %s" % (name, e))
            continue
        if provider is None or not is_manufacturer(provider):
            continue
        if any(other.name == provider.name for other in manufacturers):
            continue
        manufacturers.append(provider)
    if not manufacturers or _ASKING_NOBODY.get():
        return manufacturers

    from .plugin_provider_data_cart import ProviderCartItem

    item = ProviderCartItem()
    # Quietly: a part with no material is asked about here wherever it is
    # listed, and the cart that buys it says so when it is bought.
    await item.set_spec(ctx, "%s:%s" % (part.project_name, part.name), warn=False)
    item.suppliers = dict(suppliers or {})
    available = []
    for provider in manufacturers:
        # Each asked on its own: one whose sandbox will not start is one not
        # routed to, not the end of routing to the ones after it.
        try:
            if await provider.is_part_available(item):
                available.append(provider)
        except Exception as e:  # pylint: disable=broad-except
            pc_logging.debug("Not routing to '%s': %s" % (provider.name, e))
            item.refusal_by_provider[provider.name] = "it could not be asked: %s" % e
    why = _WHY.get()
    if why is not None and not available and item.refusal_by_provider:
        why[item.name] = dict(item.refusal_by_provider)
    return available


async def is_made_to_order_async(ctx: typing.Optional["Context"], part: "Shape", suppliers=None) -> bool:
    """Whether 'part' can be bought made to order: whether a manufacturer is routed to it."""
    if ctx is None or not can_be_made_to_order(part, ctx):
        return False
    return bool(await manufacturers_async(ctx, part, suppliers))
