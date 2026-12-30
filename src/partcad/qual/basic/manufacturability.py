#
# PartCAD, 2025
#
# Author: Roman Kuzmenko
# Created: 2025-01-03
#
# Licensed under Apache License, Version 2.0.
#
"""The `manufacturability` check `pc qual test` runs: can this object be had at all.

It asks the question a bill of materials depends on. For a part that is bought,
whether a supplier carries it; for one that is made, whether its geometry suits
the method it declares, whether a tolerance was stated, whether the files it is
built from are pinned well enough that the next run gets the same thing, and
whether the software it ships can be flashed. For one that is made and bought
made to order - marked "buy" in Build vs Buy, or not marked at all, and routed
to a manufacturer that takes its CAD model - whether the manufacturer would
make it: its 'test' (see 'test_made_to_order'). An assembly is asked it over
everything it is procured from, which is why this check runs the whole suite
from inside itself -- see `partcad.concurrency`.

The three siblings beside it (`manufacturability_additive_solid`,
`manufacturability_subtractive`, `manufacturability_forming`) each check the
geometry for one manufacturing method. This one applies to a part however it is
made.

**This check answered to the name `cam` until `pc cam` existed**, at which point
one word was answering two questions. `partcad.qual.basic.cam` is now the check that
produces the *route* -- the program a machine cuts the object with -- and this
one is `manufacturability`. Both are computer-aided manufacturing; they differ
in whether the answer is "yes, somebody can make this" or "here is the file that
makes it". `pc qual test -f` filters by name prefix, so `-f manufacturability`
selects this check and its seven siblings and `-f cam` selects the route check
alone. The name is part of every cached verdict's key, so the first `pc qual test`
after the rename re-runs these checks once and then caches as before.
"""

import asyncio
import copy
import hashlib
import json
import math
import typing

from ... import procurement as pc_procurement
from ... import software as pc_software
from ... import surface as pc_surface
from ...assembly import Assembly
from ...assembly_config import AssemblyConfiguration
from ...file_factory import declared_hash, unreproducible_reason
from ...part import Part
from ...part_config import PartConfiguration
from ...plugin_provider import ProviderTestError
from ...plugin_provider_data_cart import ProviderCart, ProviderCartItem, resolve_cart_object
from ...plugin_request_provider_test import ProviderRequestTest
from ...shape_config import final_config as _final_config
from ..qualification import BasicQualification, Qualification
from .manufacturability_reference import resolve_reference

if typing.TYPE_CHECKING:
    from ...context import Context
    from ...project import Project
    from ...shape import Shape

# What manufacturers are being asked about parts right now, by (event loop,
# provider, part): one task for each, whoever is waiting on it. A package's
# 'pc qual test' tests a part and every assembly holding it at once, and the
# assemblies' walks test the part again; each asking for itself rendered the
# part's model and sent it to the manufacturer twice, side by side. Only what
# is under way is here: an answer is kept by the provider (see 'query_test').
_asking: dict = {}


async def tolerance_failure(part: "Shape") -> str | None:
    """Why a part that is made does not say how precisely, or None if it does.

    The verdict of 'ManufacturabilityTest.tolerance_failure', which documents
    the three answers 'get_tolerance()' can give. Module-level so that the
    Build vs Buy tree ('partcad.build_plan') asks it of a part the same way this
    test does, rather than with a second reading of the same rule.
    """
    tolerance = await part.get_tolerance()
    if tolerance is None:
        return "No manufacturing tolerance: the part type '%s' does not accept one" % part.config.get("type")
    if math.isnan(tolerance):
        return None
    if tolerance == 0.0:
        return "No manufacturing tolerance is specified"
    return None


async def tolerance_is_per_feature(part: Part) -> bool:
    tolerance = await part.get_tolerance()
    return tolerance is not None and math.isnan(tolerance)


def _suppliers_key(suppliers: dict) -> str:
    """Suppliers and their parameters as text that does not depend on the order they are listed in."""
    return json.dumps(sorted([str(name), extra] for name, extra in suppliers.items()), sort_keys=True, default=str)


async def _made_of_async(ctx, shape) -> list:
    """What 'shape' is made of: the stock of a part, and what is placed in an assembly put together."""
    if isinstance(shape, Part):
        if pc_procurement.stock_name(shape) is None:
            return []
        source = PartConfiguration.get_manufacturing_data(shape).source
        assert source is not None  # it names a stock
        stock = await resolve_reference(ctx, shape, source)
        return [] if stock is None else [stock]
    if isinstance(shape, Assembly) and not shape.is_declared_purchasable():
        await shape.do_instantiate()
        return [child.item for child in shape.children if isinstance(child.item, (Part, Assembly))]
    return []


async def _sold_async(ctx: "Context", shape: "Shape", seen=()) -> list:
    """How 'shape' is sold, and everything it is made of ('_made_of_async').

    None of it is in the hash of any of them, because it is not what a thing
    is. In the order things are placed, and by no name.
    """
    if any(shape is one for one in seen):
        return []
    seen = (*seen, shape)
    config = _final_config(shape)
    sold = [config.get(key) for key in ("vendor", "sku", "count_per_sku")]
    made_of = [await _sold_async(ctx, item, seen) for item in await _made_of_async(ctx, shape)]
    if not any(sold) and not any(made_of):
        return []
    return [sold, made_of]


class ManufacturabilityTest(BasicQualification):
    # It runs the whole suite over everything the object is procured from.
    WRAPPERS = ("interference.py", "manufacturability.py", "solidity.py")

    def __init__(self) -> None:
        super().__init__("manufacturability")

    def inapplicable(self, shape: "Shape"):
        if not shape.is_manufacturable:
            return "it says it is not manufacturable ('manufacturable: false')"
        return None

    async def test(
        self, tests_to_run: list[Qualification], ctx: "Context", shape: "Shape", test_ctx: dict = {}
    ) -> bool:
        if not shape.is_manufacturable and "force_manufacturing" not in test_ctx:
            return self.not_applicable(shape, self.inapplicable(shape))

        # A surface part - a wall - is never made, by its type (see
        # 'partcad.surface'), so getting here means something is asking for one
        # to be: an assembly that is to be made has one in it, or a reference to
        # one says it is manufacturable itself. Neither changes what it is.
        surface = pc_surface.surface_type(shape)
        if surface is not None:
            return self.failed(
                shape,
                "It is a surface by its type ('%s'): one-sided faces drawn to lay out a space, with no body to "
                "make. A manufacturable object cannot be made of one; place it in a scene instead" % surface,
            )

        # Asked of every shape, before anything specific to one kind of them,
        # because it is not specific to one: it is about the file the object is
        # read from. A sketch is not manufactured itself, but a part extruded
        # from one is no more repeatable than the drawing it was extruded from,
        # and the sketch is where that is worth reporting.
        failure = self.reproducibility_failure(shape)
        if failure and isinstance(shape, Part):
            # A part can also be bought through an alias of it that names an
            # SKU (see 'procurement.offers'), and ordering that SKU again is
            # "the same again" exactly as ordering one the part names itself
            # is: the file is then a drawing of what arrives. Whether such an
            # alias is loaded is not in the cache key, so neither verdict is
            # kept (see 'cache_key_suffix').
            test_ctx[self.NOT_CACHEABLE] = True
            await self.load_suppliers(ctx, shape, test_ctx)
            if pc_procurement.is_bought(shape, ctx):
                self.debug(shape, "Bought through an alias of it: %s" % failure)
                failure = None
        if failure:
            return self.failed(shape, failure)

        if isinstance(shape, Part):
            return await self.test_part(tests_to_run, ctx, shape, test_ctx)
        if isinstance(shape, Assembly):
            return await self.test_assembly(tests_to_run, ctx, shape, test_ctx)

        # A sketch is the only other thing that reaches here, and reproducibility
        # is all of this test that applies to it: nothing manufactures a drawing.
        return self.passed(shape, "reproducible; a sketch is not itself made, so nothing else is asked of it")

    def reproducibility_failure(self, shape: "Shape") -> str | None:
        """Why this object cannot be made again, or None if it can.

        Manufacturing is repetition: the run after this one has to produce the
        same thing. An object read from a file the package fetches rather than
        carries cannot promise that unless it says which bytes it expects -
        'fileHash' next to 'fileUrl' - because the URL is free to serve
        something else tomorrow, and then the part is quietly a different part.
        So the rule is not "the file is available", which it may well be, but
        "the file is identified".

        A part or an assembly has another way out: a 'vendor' and an 'sku' say
        what to order, and ordering the same SKU again is what "the same again"
        means for a bought thing - the file it also carries is a drawing of what
        arrives rather than the identity of it. A sketch and a piece of software
        cannot say that (the schema gives 'vendor'/'sku' to parts and assemblies
        alone), so for them it is the file or nothing.

        'fileHash' stays optional in the declaration (see
        'file_factory.unreproducible_reason', which is this rule whole and is
        shared with the 'Software' lint check). This is the one place it is
        insisted on, and only of what is actually going to be made: a package
        may pull a vendor's model from a URL and never claim it is
        manufacturable.

        Read from the *final* configuration, so an alias or an enrich is judged
        on the declaration it resolves to rather than on its own, which says
        nothing about where any file comes from.
        """
        failure = unreproducible_reason(_final_config(shape))
        if failure is None:
            return None
        return "It is not reproducible: %s" % failure

    async def cache_key_suffix(self, ctx: "Context", shape: "Shape") -> str:
        """What this test reads beyond the shape itself, folded into the test's hash.

        A shape's hash covers what the shape is, and the software it ships with
        is only named there: a part's hash does not move when the software it
        names does. Without this, correcting a mistyped 'fileHash' - or
        pointing the software at a different image altogether - would be answered
        with the cached failure of the declaration that was replaced, which is
        the one thing a test must never do.

        The object's own 'fileHash' is in here for the same reason, and so is
        where its file comes from: 'reproducibility_failure()' reads both.

        And so is how it and everything it is made of are sold ('_sold_async'):
        whether each can be bought is the verdict, and none of it is in a hash.

        Note what is being folded in: the *declared* text a package wrote down,
        which is what those two methods read. Not the content of the files, and
        not any hash PartCAD computed - re-hashing every image to decide whether
        a cached answer may be used would cost exactly what the cache exists to
        save.
        """
        config = _final_config(shape)
        declared = []
        if config.get("fileFrom") is not None or declared_hash(config) is not None:
            declared.append("file:%s@%s" % (config.get("fileFrom"), declared_hash(config)))
        for ref in pc_software.resolved_software_refs(shape.project_name, config):
            _project, software = pc_software.lookup(ctx, ref, quiet=True, referrer=pc_software.referrer_of(config))
            if software is None:
                declared.append("%s@" % ref)
            else:
                # Where the file comes from, not only which bytes are expected:
                # 'software_failure()' reaches its verdict through
                # 'unreproducible_reason()', which reads 'fileFrom' as well. A
                # package that commits the image it used to fetch and drops
                # 'fileFrom' leaves 'declared_hash()' at None throughout, so
                # without this the key would not move and the cached failure
                # would be handed back for a declaration that now passes. Line
                # above folds it in for the shape's own file, for this reason.
                declared.append("%s@%s@%s" % (ref, software.config.get("fileFrom"), software.declared_hash()))
        project: typing.Optional["Project"] = ctx.get_project(shape.project_name)
        own_suppliers = await project.get_suppliers_async() if project is not None else {}
        if own_suppliers:
            # Where its package buys it and what it is made of (see
            # 'load_suppliers'): whether a supplier carries a line is part of
            # the verdict, and a package's 'suppliers:' moves no shape's key.
            declared.append("suppliers:%s" % _suppliers_key(own_suppliers))
        sold = await _sold_async(ctx, shape)
        if sold:
            declared.append("sold:%s" % json.dumps(sold, sort_keys=True, default=str))
        if isinstance(shape, Part) and pc_procurement.can_be_made_to_order(shape):
            # What a manufacturer is asked to make it of.
            declared.append("made of:%s" % json.dumps(config.get("properties"), sort_keys=True, default=str))
        if not declared:
            return ""
        return ".declared=" + hashlib.sha256(";".join(declared).encode()).hexdigest()[:16]

    async def printed_async(self, ctx, shape, test_ctx: dict | None = None) -> dict | None:
        """The printers of everything it is made of: a print in it that its printer cannot make is a failure of it too.

        However deep: the stock of a part in an assembly, and what that is cut
        from. Not of what is bought as it is.
        """
        from ... import printers, workshop

        if workshop.current() is None:
            return await super().printed_async(ctx, shape, test_ctx)
        # Whose Build vs Buy choices say what of it is bought: as 'test_assembly' and 'stock_failure' have it.
        root = (test_ctx or {}).get(self.BVB_ROOT) or f"{shape.project_name}:{shape.name}"
        found, seen, pending = {}, set(), [shape]
        while pending:
            item = pending.pop()
            if id(item) in seen:
                continue
            seen.add(id(item))
            pending += await _made_of_async(ctx, item)
            if isinstance(item, Part):
                said = printers.printed_said(await printers.as_made_async(ctx, item, root))
                if said is not None:
                    found[f"{item.project_name}:{item.name}"] = said
        if not found:
            return None
        text = json.dumps(sorted((name, said["digest"]) for name, said in found.items()))
        return {
            "printer": ", ".join(sorted({said["printer"] for said in found.values()})),
            "digest": hashlib.sha256(text.encode()).hexdigest()[:16],
        }

    def cache_key_loaded(self, ctx: "Context", shape: "Shape") -> str:
        """What a kept verdict turns on that no hash covers: what is loaded, and what the user chose."""
        declared = []
        if isinstance(shape, Part) and unreproducible_reason(_final_config(shape)) is not None:
            # Its verdict turns on whether an alias of it that names an SKU is
            # loaded (see 'test()'), and is never kept. This moves the key off
            # any verdict kept before that was so, which would otherwise be
            # read back without the test running.
            declared.append("bought-through-an-alias?")
        if (isinstance(shape, Part) and pc_procurement.can_be_made_to_order(shape, ctx)) or (
            isinstance(shape, Assembly) and not shape.get_store_data().is_purchasable
        ):
            # Whether a manufacturer makes it - or one of the parts it is made
            # of - to order turns on which of them the context has loaded (see
            # 'procurement.manufacturers_async'), and a verdict that found one
            # is never kept (see 'test_made_to_order'). This moves the key off
            # any verdict kept while none was loaded, which would otherwise be
            # read back without the manufacturer ever being asked.
            manufacturers = pc_procurement.loaded_manufacturer_names(ctx)
            if manufacturers:
                declared.append("manufacturers:%s" % ",".join(manufacturers))
        if self.CHOICE_RULE and (
            (
                isinstance(shape, Part)
                and pc_procurement.is_made(shape)
                and (pc_procurement.is_bought(shape, ctx) or pc_procurement.stock_name(shape) is not None)
            )
            or (isinstance(shape, Assembly) and not shape.get_store_data().is_purchasable)
        ):
            # Its verdict can turn on what the user chose in Build vs Buy - of
            # it, of its stock, of what it is made of - and is then never kept
            # (see 'marked_build', 'Qualification.NOT_KEPT'). This moves the key
            # off any verdict kept before that was so, which would otherwise be
            # read back for a part marked "build" without it being tested as built.
            # Not for a part made from nothing it names and with no SKU to buy
            # it by: "build" is what it is anyway.
            declared.append(self.CHOICE_RULE)
        if not declared:
            return ""
        return ".loaded=" + hashlib.sha256(";".join(declared).encode()).hexdigest()[:16]

    async def software_failure(self, ctx: "Context", shape: "Shape") -> str | None:
        """Why the software this object ships with is unusable, or None.

        A board nobody can flash is not a board anybody can make, so the
        software an object declares has to hold up before the object is called
        manufacturable: every reference has to resolve, and every file it
        resolves to has to be obtainable and be the one that was meant (see
        'Software.verify_async()').

        Checked for a purchased object as well as a manufactured one. Buying the
        board does not answer the question of which image goes on it, and the
        bill of materials lists that image either way.

        Every failure is reported, not just the first: a package that got two
        hashes wrong should learn both in one run.
        """
        failures = []
        config = _final_config(shape)
        for ref in pc_software.resolved_software_refs(shape.project_name, config):
            _project, software = pc_software.lookup(ctx, ref, referrer=pc_software.referrer_of(config))
            if software is None:
                failures.append("the software '%s' is not found" % ref)
                continue
            failure = await software.verify_async()
            if failure is not None:
                failures.append("the software '%s' cannot be relied on: %s" % (ref, failure))
        if not failures:
            return None
        return "; ".join(failures)

    # What 'test_ctx' carries down to what an object is made of: the suppliers
    # of the package of the object that is to be made, as 'Project.get_suppliers'
    # gives them, and as a cart carries them ('ProviderCartItem.suppliers').
    SUPPLIERS = "suppliers"
    # And, as 'BVB_ROOT', the object whose Build vs Buy choices decide what is
    # bought: the one the run started from, the assembly being tested, which is
    # whose tree the user chose in (see 'build_plan.choice_for'). A part asked
    # about on its own is its own.

    async def supply_failure(self, ctx, shape: "Shape", suppliers=None) -> str | None:
        """Why this object cannot be supplied, or None if it can.

        This is the question 'pc supply find' answers, asked about the very same
        object: a part, or an assembly that is ordered assembled. 'suppliers'
        are those of the package of what it is procured for, asked ahead of its
        own, as a cart asks them.
        """
        spec = f"{shape.project_name}:{shape.name}"
        item = ProviderCartItem()
        await item.set_spec(ctx, spec)
        item.suppliers = dict(suppliers or {})

        found = await ctx.find_part_suppliers(item)
        if not found:
            return "No suppliers found"

        for provider_name in found:
            provider = ctx.get_provider(provider_name)
            # The way this supplier was found to have it: its own SKU, or an
            # alias's (see 'Context.offer_at').
            trial = copy.deepcopy(item)
            trial.use_offer_of(provider.name)
            if await provider.is_part_available(trial):
                return None

        return f"No suppliers provide the {shape.kind}"

    async def made_to_order_from(self, ctx: "Context", part: Part, test_ctx: dict, suppliers=None) -> list:
        """The manufacturers 'part' is bought made to order from, in the order a cart asks them; [] if it is not.

        It is when it is made and has nothing to order it by, a manufacturer
        is routed to it (see 'procurement.manufacturers_async'), and the user
        did not mark it "build" in Build vs Buy for the object this run started
        from - "buy" is what an unmarked line is. The one rule for it: this
        test's part path asks it, and so do the checks of a manufacturing method
        that let such a part leave its stock to the manufacturer (see
        'manufacturability_bought').

        Which manufacturers are loaded and what the user chose are neither of
        them in a cache key, so a verdict that asked is not kept.
        """
        from ... import procurement

        if not procurement.can_be_made_to_order(part, ctx):
            return []
        if suppliers is None:
            suppliers = await self.load_suppliers(ctx, part, test_ctx)
        manufacturers = await procurement.manufacturers_async(ctx, part, suppliers)
        if not manufacturers:
            return []
        if self.marked_build(part, test_ctx):
            self.debug(part, "Marked to be built in Build vs Buy, not bought made to order")
            return []
        return manufacturers

    def marked_build(self, part: Part, test_ctx: dict) -> typing.Optional[str]:
        """The object 'part' is marked "build" for in Build vs Buy, or None where it is not.

        For the object the run started from: the one whose tree the user chose
        in (see 'build_plan.choice_for'). What the user chose is not in a cache
        key, so a verdict that asked is not kept.
        """
        from ... import build_plan

        test_ctx[self.NOT_CACHEABLE] = True
        root = test_ctx.get(self.BVB_ROOT) or f"{part.project_name}:{part.name}"
        if build_plan.choice_for(root, f"{part.project_name}:{part.name}") == build_plan.BUILD:
            return root
        return None

    # Folded into the key of every verdict a Build vs Buy choice can change
    # (see 'cache_key_loaded'), and moved on when what is kept of one changes.
    CHOICE_RULE = "build-vs-buy:1"

    # How a part is had, as 'procured_as' says it.
    BOUGHT = "bought"
    MADE_TO_ORDER = "made to order"
    BUILT = "built"

    async def procured_as(self, ctx: "Context", part: Part, test_ctx: dict) -> tuple:
        """How 'part' is had, as this test's part path has it: '(how, detail)'.

        * '(BOUGHT, None)' - by its SKU, from a supplier that carries it;
        * '(MADE_TO_ORDER, manufacturers)' - by its CAD model, from the
          manufacturers routed to it (see 'made_to_order_from');
        * '(BUILT, why)' - made here: marked "build" in Build vs Buy, or there
          is nobody to buy it from.

        Bought unless the user marked it "build", as an unmarked line in Build
        vs Buy is. The one rule for it: the checks of a manufacturing method ask
        it of a part that names no stock, which only something made here needs
        (see 'manufacturability_bought').
        """
        from ... import procurement

        suppliers = await self.load_suppliers(ctx, part, test_ctx)
        root = self.marked_build(part, test_ctx) if procurement.is_made(part) else None
        if root is not None:
            return self.BUILT, 'it is marked "build" in Build vs Buy for %s' % root
        if procurement.is_bought(part, ctx):
            failure = await self.supply_failure(ctx, part, suppliers)
            if failure is None:
                return self.BOUGHT, None
            return self.BUILT, "it cannot be bought by its SKU (%s)" % failure
        manufacturers = await self.made_to_order_from(ctx, part, test_ctx, suppliers)
        if manufacturers:
            return self.MADE_TO_ORDER, manufacturers
        why = "it has no SKU to buy it by, and no manufacturer is routed to it to make it to order"
        private = await self.private_design(ctx, part)
        if private:
            # Where the manufacturers it would have gone to went.
            why += " (%s, and only a manufacturer that says 'private: true' is sent it)" % private
        return self.BUILT, why

    async def private_design(self, ctx: "Context", part: Part):
        """What keeps 'part' from a manufacturer that is not private, said as a reason; None if nothing does.

        A part that says 'private: true' is its package's own (see
        'partcad.privacy'), and so is a print of a design that says it, since
        the design is what is sent (see 'private_refusal').
        """
        from ...plugin_factory_provider_manufacturer import _sent_geometry
        from ...privacy import is_private

        if is_private(part):
            return "it is private"
        sent = await _sent_geometry(ctx, part)
        if sent is not part and is_private(sent):
            return "it is printed after '%s:%s', which is private" % (sent.project_name, sent.name)
        return None

    async def test_made_to_order(self, ctx: "Context", part: Part, manufacturers: list) -> bool:
        """The verdict on a part bought made to order from 'manufacturers', in the order a cart asks them.

        It is made, so it has to say how precisely (see 'tolerance_failure').
        It is not made here, so its stock is not asked for: the manufacturer
        supplies the material.

        Each manufacturer is asked, by its 'test', whether it would make
        it, handed what its 'quote' would be (see 'ProviderRequestTest'). The
        first that would is the answer, and the rest are not asked: a cart takes
        the first that has it, and the part's model goes no further than it has
        to. One that has no 'test' has nothing against it, which is a test that
        did not fail. One that cannot be asked - unreachable, or waiting for a
        login - fails it: a manufacturability test cannot succeed without the
        manufacturer's. And when every one of them would not, it fails with
        what each of them found, and their warnings are said beside it.
        """
        names = ", ".join(provider.name for provider in manufacturers)
        self.debug(part, "Bought made to order from: %s" % names)
        failure = await self.tolerance_failure(part)
        if failure:
            return self.failed(part, failure)

        rejections = []
        # What those that would not make it said besides why: how it could be
        # made instead, say. Only said when none would: of a part another
        # makes, it is advice nobody needs.
        cautions = []
        for provider in manufacturers:
            try:
                answer = await self.made_to_order_answer(ctx, part, provider)
            except ProviderTestError as e:
                return self.failed(part, "It is bought from %s, and could not be tested by it: %s" % (provider.name, e))
            if answer.get("missing"):
                self.debug(part, "%s has no 'test': nothing against it" % provider.name)
                return self.passed(part, "bought from %s, which has no 'test' of its own" % provider.name)
            said = [
                "%s: %s" % (finding["severity"], finding["message"])
                for finding in answer["findings"]
                if finding["severity"] != "error" or answer["passed"]
            ]
            if answer["passed"]:
                if any(finding["severity"] != "info" for finding in answer["findings"]):
                    return self.warned(part, "%s would make it, and says: %s" % (provider.name, "; ".join(said)))
                # Notes only - which sheet it is cut from, say - are no warning.
                if said:
                    self.info(part, "%s says: %s" % (provider.name, "; ".join(said)))
                return self.passed(part, "%s would make it" % provider.name)
            errors = [finding["message"] for finding in answer["findings"] if finding["severity"] == "error"]
            rejections.append("%s: %s" % (provider.name, "; ".join(errors) or "it would not make it"))
            warnings = [
                "warning: " + finding["message"] for finding in answer["findings"] if finding["severity"] == "warning"
            ]
            if warnings:
                cautions.append("%s says: %s" % (provider.name, "; ".join(warnings)))
        for caution in cautions:
            self.warned(part, caution)
        return self.failed(
            part, "None of the manufacturers it is bought from would make it. %s" % " | ".join(rejections)
        )

    async def made_to_order_answer(self, ctx: "Context", part: Part, provider) -> dict:
        """What 'provider' answers when asked whether it would make one of 'part': its 'test'.

        Handed what its 'quote' is handed, one of the part in a cart of its own,
        the way a single item is priced (see 'Context.price_at_async'). Asked once
        however many are waiting on it at the same time (see '_asking').
        """
        key = (asyncio.get_running_loop(), provider, part.project_name, part.name)
        task = _asking.get(key)
        if task is None:
            task = asyncio.ensure_future(self._ask_made_to_order(ctx, part, provider))
            _asking[key] = task
            task.add_done_callback(lambda _: _asking.pop(key, None))
        # Shielded, so that one waiter given up on does not cancel the others'.
        return copy.deepcopy(await asyncio.shield(task))

    async def _ask_made_to_order(self, ctx: "Context", part: Part, provider) -> dict:
        from ...plugin_factory_provider_manufacturer import TEST_API, caps_apis

        # Nothing is written for a manufacturer that has no 'test' to send it
        # to: it has nothing against the part, whether or not the part's model
        # can be written (see 'PluginFactoryProviderManufacturer.query_test').
        caps = await provider.get_caps()
        if not isinstance(caps, dict):
            raise ProviderTestError(
                "%s did not say what it can do: its 'caps' failed, as reported above" % provider.name
            )
        if TEST_API not in caps_apis(caps):
            return {"passed": True, "missing": True, "findings": []}
        cart = ProviderCart()
        item = ProviderCartItem()
        await item.set_spec(ctx, f"{part.project_name}:{part.name}#1")
        item = cart.add_item(item)
        try:
            await provider.load(item)
        except Exception as e:  # pylint: disable=broad-except
            raise ProviderTestError("its CAD model could not be written to send: %s" % e) from e
        return await provider.query_test(ProviderRequestTest(cart))

    async def tolerance_failure(self, part: Part) -> str | None:
        """Why this part's manufacturing tolerance is unusable, or None if it is fine.

        A part that is going to be made has to say how precisely, and there are
        several places it may say it from - a 'tolerance:' field, the file it is
        read from, the 'tolerance' object-type parameter of the homogeneous
        types. 'get_tolerance()' is what knows which of them applies to this
        part; this only judges the answer, so that "how precisely is this made"
        has one reader and not one per caller.

        Three answers, and each means something different:

        * None - the part has no way to say at all. Its type takes no tolerance
          and its file states none, so this is a fact about the type rather than
          about the declaration, and the message says which type.
        * 0.0 - nothing was said by a part that could have said. It reads as a
          demand for perfect precision, which is not something a manufacturer can
          be asked for.
        * NaN - the file states several tolerances that are not the same. That is
          a part tolerated feature by feature, which is a *better* answer than one
          number and not a missing one, so it passes: the file goes to the
          manufacturer, and it is the file that says how precisely each feature
          has to be made.

        Checked here, in the part path of the manufacturability test, rather than
        in a sibling test class: the siblings ('manufacturability-additive',
        'manufacturability-subtractive', 'manufacturability-forming') each
        check the geometry for one manufacturing method,
        while this applies to a part however it is made, and it needs exactly the
        purchased-or-manufactured determination this method has just made.
        Assemblies reach it for free - 'test_assembly()' runs every test in
        'tests_to_run' over its supply BoM, and this test is one of them.
        """
        if await tolerance_is_per_feature(part):
            self.debug(part, "Tolerated feature by feature by the file it is read from")
        return await tolerance_failure(part)

    def cache_key_context(self, test_ctx: dict) -> str:
        """The suppliers handed down by what this object is tested for, folded into the test's hash.

        An assembly that is made, or a part made from stock, tests what it is
        made of with its own package's suppliers (see 'load_suppliers'), so the
        same part can be asked about with different ones - and whether one of
        them carries it is the verdict. Without this, the answer reached for
        one assembly would be read back for the next.

        '--impl-param' is folded in too, when a run gives it: it reaches the
        analysis checks of what the object is made of through 'test_ctx', so a
        verdict reached without it is not the verdict with it.
        """
        key = ""
        suppliers = test_ctx.get(self.SUPPLIERS)
        if suppliers:
            key += ".suppliers=" + hashlib.sha256(_suppliers_key(suppliers).encode()).hexdigest()[:16]
        return key + self.impl_params_key(test_ctx)

    async def load_suppliers(self, ctx: "Context", shape: "Shape", test_ctx) -> dict:
        """The suppliers this object is asked of, with their packages loaded.

        Those of the package the object belongs to, and of whatever it is being
        made for: their packages are loaded so that the aliases they publish of
        what they sell count (see 'procurement.offers'), and they are asked for
        the object as a cart asks them.
        """
        suppliers = dict(test_ctx.get(self.SUPPLIERS) or {})
        project: typing.Optional["Project"] = ctx.get_project(shape.project_name)
        if project is not None:
            for supplier, extra in (await project.get_suppliers_async()).items():
                suppliers.setdefault(supplier, extra)
        pc_procurement.load_suppliers(ctx, suppliers)
        return suppliers

    async def test_part(
        self, tests_to_run: list[Qualification], ctx: "Context", part: Part, test_ctx: dict = {}
    ) -> bool:
        """Whether this part can be had: bought, or made from what can be had.

        A part with a vendor and an SKU is bought, and a supplier has to
        carry it. A part with manufacturing instructions is made, and whoever
        builds the assembly is taken at their word that they can make it: what
        is checked is that the instructions are complete (a tolerance), and
        that what it is made *from* -- the stock its 'manufacturing:' section
        names -- can be had in turn, by this same test. No supplier is asked
        for the part itself (see 'partcad.procurement').

        A part that says both is tried as bought first, and only if no
        supplier confirms it is it asked whether it can be made instead. The
        order is the one a person would take: buying the thing is cheaper than
        making it, so making it is the fallback and not the default - unless the
        user marked it "build" in Build vs Buy, and then it is tested as made.

        A part that is made and has nothing to order it by may still be bought,
        made to order by a manufacturer that takes its CAD model. Where one is
        routed to it, it is bought from it unless the user marked it "build" in
        Build vs Buy - "buy" is what an unmarked line is - and then whether it
        can be had is that manufacturer's answer, not a fallback to making it
        (see 'test_made_to_order').
        """
        self.debug(part, "Testing for manufacturability")

        from ... import procurement

        # Asked for the part and for its stock alike.
        suppliers = await self.load_suppliers(ctx, part, test_ctx)

        can_be_purchased = procurement.is_bought(part, ctx)
        can_be_manufactured = procurement.is_made(part)
        if not part.get_store_data().is_purchasable and (can_be_purchased or not can_be_manufactured):
            # Bought through what a store publishes, or had no way at all:
            # either turns on which packages are loaded, which the cache key
            # does not say, so the verdict is not kept. A part made from its
            # stock is kept as it always was.
            test_ctx[self.NOT_CACHEABLE] = True
        if not can_be_purchased and not can_be_manufactured:
            return self.failed(part, "Cannot be purchased or manufactured")

        # Whatever this part ships with has to hold up however the part is had:
        # the bill of materials of every assembly it ends up in lists that
        # software beside the part, and a line item nobody can obtain is not a
        # bill of materials anybody can work from.
        failure = await self.software_failure(ctx, part)
        if failure:
            return self.failed(part, failure)

        # A part that can be bought and made is bought unless the user marked
        # it "build" in Build vs Buy (see 'marked_build'), and is then tested as
        # what it is: made here.
        if can_be_purchased and can_be_manufactured and self.marked_build(part, test_ctx):
            self.debug(part, "Marked to be built in Build vs Buy, not bought by its SKU")
        elif can_be_purchased:
            self.debug(part, "Can be purchased")
            failure = await self.supply_failure(ctx, part, suppliers)
            if failure is None:
                return self.passed(part)
            if not can_be_manufactured:
                return self.failed(part, failure)
            self.debug(part, "Not available to buy (%s): checking that it can be made instead" % failure)
        else:
            manufacturers = await self.made_to_order_from(ctx, part, test_ctx, suppliers)
            if manufacturers:
                return await self.test_made_to_order(ctx, part, manufacturers)

        self.debug(part, "Can be manufactured")
        # Only what is actually made needs a manufacturing tolerance. A part
        # that is bought comes as it comes, which is the same reason the MCFT
        # parameters are documented as having no effect on a part with a vendor
        # and an SKU.
        failure = await self.tolerance_failure(part)
        if failure:
            return self.failed(part, failure)

        stock_ctx = dict(test_ctx)
        stock_ctx[self.SUPPLIERS] = suppliers
        failure = await self.stock_failure(tests_to_run, ctx, part, stock_ctx)
        if stock_ctx.get(self.NOT_CACHEABLE):
            # Reached from a verdict on its stock that is not kept, so not kept either.
            test_ctx[self.NOT_CACHEABLE] = True
        if failure:
            return self.failed(part, failure)

        return self.passed(part)

    async def stock_failure(
        self, tests_to_run: list[Qualification], ctx: "Context", part: Part, test_ctx: dict
    ) -> str | None:
        """Why the stock this part is made from cannot be had, or None if it can.

        The stock is tested with every test this run asked for, the way an
        assembly tests what it is procured from, and with the object's own
        "not manufacturable" preference overridden for the same reason: it has
        to be had, whatever it says about itself. A part made from nothing it
        names -- printed, formed -- has nothing to check here.

        A verdict on the stock that is not kept - it is bought made to order, or
        what the user chose decides it - is said on 'test_ctx' (NOT_CACHEABLE),
        for the part's verdict is reached from it.
        """
        from ... import procurement

        stock = procurement.stock_name(part)
        if stock is None:
            return None
        resolved = await procurement.get_part_async(ctx, stock)
        if resolved is None:
            return "The stock '%s' it is made from is not found" % stock

        own_ctx = test_ctx
        test_ctx = copy.deepcopy(test_ctx)
        # Which of the stock's verdicts are not kept, as each check says on a
        # copy of 'test_ctx' of its own (see 'Qualification.NOT_KEPT').
        not_kept = []
        test_ctx[self.NOT_KEPT] = not_kept
        # Whose Build vs Buy choices say whether the stock is bought: those of
        # the tree it was chosen in - the assembly the run started from, or
        # this part when it is tested on its own, under which the IDE shows it.
        test_ctx.setdefault(self.BVB_ROOT, f"{part.project_name}:{part.name}")
        test_ctx["force_manufacturing"] = True
        test_ctx["action_prefix"] = f"{part.project_name}:{part.name}"
        if "log_wrapper" in test_ctx:
            tasks = [t.test_log_wrapper(tests_to_run, ctx, resolved, test_ctx) for t in tests_to_run]
        else:
            tasks = [t.test_cached(tests_to_run, ctx, resolved, test_ctx) for t in tests_to_run]
        results = await asyncio.gather(*tasks)
        if test_ctx.get(self.NOT_CACHEABLE) or not_kept:
            own_ctx[self.NOT_CACHEABLE] = True
        if self.TEST_FAILED in results:
            return "The stock '%s' it is made from cannot be had" % stock
        return None

    async def test_assembly(
        self, tests_to_run: list[Qualification], ctx: "Context", assembly: Assembly, test_ctx: dict = {}
    ) -> bool:
        self.debug(assembly, "Testing for manufacturability")

        # The same rule as for a part, and for the same reason: an assembly that
        # ships a host-side tool of its own lists it in its own bill of
        # materials, so it has to be obtainable. Its parts' software is checked
        # by their own run of this test, over the supply BoM below.
        failure = await self.software_failure(ctx, assembly)
        if failure:
            return self.failed(assembly, failure)

        # Asked for the assembly itself when it is bought whole, and for
        # everything it is made of otherwise.
        suppliers = await self.load_suppliers(ctx, assembly, test_ctx)

        # Test if it can be purchased at a store
        can_be_purchased = False
        store_data = assembly.get_store_data()
        if store_data.is_purchasable:
            self.debug(assembly, "Can be purchased")
            # TODO(clairbee): Verify that at least one provider is available
            # TODO(clairbee): Verify that at least one provider is available where it is in stock
            can_be_purchased = True

        failed = False
        if can_be_purchased:
            # It is ordered as a whole, so a supplier has to carry the assembly
            # itself. What is inside it is then somebody else's problem, exactly
            # as it is for 'pc supply'.
            failure = await self.supply_failure(ctx, assembly, suppliers)
            if failure:
                return self.failed(assembly, failure)
        else:
            # Test if it can be manufactured
            manufacturing_data = AssemblyConfiguration.get_manufacturing_data(assembly)
            if not manufacturing_data.method:
                self.failed(assembly, "Can't be assembled")
                # TODO(clairbee): Verify that at least one provider is available
                failed = True
            else:
                # Every step has to be one somebody can follow: what it joins,
                # and how it goes on. Items placed by 'location:' are the
                # 'connectivity' test's to fail, so they are not failed twice.
                for step, problem in await assembly.get_step_problems(include_located=False):
                    self.failed(assembly, "Step '%s' can't be followed: %s" % (step, problem))
                    failed = True

            # When testing the contents of a manufacturable assembly, ignore their
            # manufacturability preference
            own_ctx = test_ctx
            test_ctx = copy.deepcopy(test_ctx)
            # Whose Build vs Buy choices decide what of it is bought: those of
            # the assembly the run started from.
            test_ctx.setdefault(self.BVB_ROOT, f"{assembly.project_name}:{assembly.name}")
            test_ctx["force_manufacturing"] = True
            test_ctx["action_prefix"] = f"{assembly.project_name}:{assembly.name}"
            # And buy them where this assembly's package says, as a cart would.
            test_ctx[self.SUPPLIERS] = suppliers
            # Which of their verdicts are not kept, as each check says on a
            # copy of 'test_ctx' of its own (see 'Qualification.NOT_KEPT').
            not_kept = []
            test_ctx[self.NOT_KEPT] = not_kept

            # Now test everything this assembly is procured from: its parts, and
            # the sub-assemblies that are ordered assembled instead of being taken
            # apart. This is the walk 'pc supply' makes, so the two agree on which
            # objects have to be obtainable.
            bom = await assembly.get_supply_bom()
            for object_name in bom:
                # Check if the object exists
                object = resolve_cart_object(ctx, object_name)
                if object is None:
                    # Do not stop here: test the other objects right away
                    self.failed(assembly, f"Missing part or assembly '{object_name}' is referenced")
                    failed = True
                    continue

                # Test the object for everything that we need to test the assembly for
                if "log_wrapper" in test_ctx:
                    tasks = [t.test_log_wrapper(tests_to_run, ctx, object, test_ctx) for t in tests_to_run]
                else:
                    tasks = [t.test_cached(tests_to_run, ctx, object, test_ctx) for t in tests_to_run]
                results = await asyncio.gather(*tasks)
                if self.TEST_FAILED in results:
                    # Do not stop here: test the other objects right away
                    self.failed(assembly, f"Non-manufacturable {object.kind} '{object_name}' is referenced")
                    failed = True

            # A verdict reached from one that is not kept is not kept either:
            # an object bought from a manufacturer, whose answer is not, one
            # whose verdict turns on what the user chose in Build vs Buy, one
            # bought through what a store publishes (see 'test_part'). Said on
            # 'test_ctx' by a check run directly, and through 'not_kept' by one
            # run with its own copy of it.
            if test_ctx.get(self.NOT_CACHEABLE) or not_kept:
                own_ctx[self.NOT_CACHEABLE] = True

        if failed:
            return self.TEST_FAILED

        return self.passed(assembly)
