#
# PartCAD, 2025
# OpenVMP, 2024
#
# Author: Roman Kuzmenko
# Created: 2024-09-07
#
# Licensed under Apache License, Version 2.0.
#

import hashlib
import json
import os
import typing
from collections import OrderedDict

from partcad_utils import tool_kinds

from . import logging as pc_logging
from . import printers, records, telemetry
from .plugin_factory_provider import PluginFactoryProvider
from .plugin_provider import ProviderTestError, with_currency
from .plugin_provider_data_cart import *
from .plugin_provider_data_cart import print_data_of, resolve_cart_object
from .plugin_request_provider_caps import ProviderRequestCaps
from .plugin_request_provider_order import ProviderRequestOrder
from .plugin_request_provider_quote import ProviderRequestQuote
from .plugin_request_provider_test import ProviderRequestTest
from .privacy import is_private
from .procurement import accepts_cad, caps_formats, caps_methods, makes_by, manufacturing_method

if typing.TYPE_CHECKING:
    from .context import Context
    from .project import Project

# The api a manufacturer answers to say whether it would make a part (see
# 'query_test'), and the key of its capabilities that says it has one.
TEST_API = "test"
APIS_CAPABILITY = "apis"

# How many answers to 'test' one provider remembers: one per part and
# configuration of it, for as long as the provider is loaded.
TEST_CACHE_SIZE = 1024

# What a finding says about the part, as a manufacturer's 'test' may grade it.
SEVERITY_ERROR = "error"
SEVERITIES = (SEVERITY_ERROR, "warning", "info")


class PrivateModelRefused(Exception):
    """A private object's CAD model was about to go to a manufacturer that is not private: it was not sent."""


def caps_apis(caps) -> list:
    """The optional apis a manufacturer's capabilities say it answers: 'test', so far."""
    apis = caps.get(APIS_CAPABILITY) if isinstance(caps, dict) else None
    if isinstance(apis, str):
        apis = [apis]
    return [str(api) for api in apis] if isinstance(apis, (list, tuple)) else []


def test_answer(result: dict) -> dict:
    """What a manufacturer's 'test' said, as '{"passed": bool, "findings": [...]}'.

    'findings' are '{"severity": "error"|"warning"|"info", "message": ...}',
    and a bare string is an error. 'passed' is what the provider said, or,
    where it did not say, whether it found no error: an answer that says
    nothing is a test that did not fail.
    """
    findings = []
    for finding in result.get("findings") or []:
        if isinstance(finding, str):
            finding = {"message": finding}
        if not isinstance(finding, dict) or not finding.get("message"):
            continue
        severity = str(finding.get("severity") or SEVERITY_ERROR).lower()
        findings.append(
            {
                "severity": severity if severity in SEVERITIES else SEVERITY_ERROR,
                "message": str(finding["message"]),
            }
        )
    passed = result.get("passed")
    if not isinstance(passed, bool):
        passed = not any(finding["severity"] == SEVERITY_ERROR for finding in findings)
    return {"passed": passed, "findings": findings}


def request_key(composed: dict) -> str:
    """What a 'test' request is remembered by: everything in it, its CAD model by digest."""

    def plain(value):
        if isinstance(value, (bytes, bytearray)):
            return "sha256:" + hashlib.sha256(bytes(value)).hexdigest()
        if isinstance(value, dict):
            return {str(key): plain(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [plain(item) for item in value]
        return value

    return hashlib.sha256(json.dumps(plain(composed), sort_keys=True, default=str).encode()).hexdigest()


async def _sent_geometry(ctx: "Context", object):
    """What a manufacturer is sent the geometry of: a printed part's design, else the object itself.

    A printed part's own geometry is the print -- or, until PartCAD works the
    print out, whatever stands in for it, an as-printed mesh included -- and a
    mesh is nothing anybody would hand to a slicer; what is printed is its
    design, and that is what a print service slices (see
    'part_config_manufacturing.ADDITIVE_REQUIRED'). A design that cannot be
    found is reported by 'pc qual test', and the part's own geometry is sent
    meanwhile rather than nothing.
    """
    from .part import Part
    from .part_config import PartConfiguration
    from .part_config_manufacturing import METHOD_ADDITIVE
    from .qual.basic.manufacturability_reference import resolve_reference

    if not isinstance(object, Part):
        return object
    try:
        data = PartConfiguration.get_manufacturing_data(object)
    except Exception as e:  # pylint: disable=broad-except
        pc_logging.debug("No design for %s: %s" % (object.name, e))
        return object
    # Only a print: a molding's 'source:' is the cavity, which a mold that
    # shrinks the part makes bigger than the part, and the part is what a
    # molder quotes and makes. Its own geometry is that part.
    design = data.design if data is not None and data.method == METHOD_ADDITIVE else None
    if not design:
        return object
    found = await resolve_reference(ctx, object, design, "part")
    return found if found is not None else object


def private_refusal(name: str, object, sent, supplier: str):
    """Why the CAD model of 'name' does not go to 'supplier', which is not private; None if it may.

    'object' is what 'name' is, and 'sent' what goes in its place (see
    '_sent_geometry'). Either one saying 'private: true' keeps it back: a
    private part, and a public print of a private design, since the design is
    what is sent (see 'partcad.privacy').
    """
    if is_private(object):
        return (
            "'%s' is private ('private: true'), and %s does not say 'private: true': its CAD model is not sent to "
            "a supplier that is not private too. Mark the supplier 'private: true' if it may have it" % (name, supplier)
        )
    if sent is not object and is_private(sent):
        return (
            "The design of '%s', '%s:%s', is private ('private: true'), and %s does not say 'private: true': it is "
            "what would be sent, and it is not sent to a supplier that is not private too. Mark the supplier "
            "'private: true' if it may have it" % (name, sent.project_name, sent.name, supplier)
        )
    return None


@telemetry.instrument()
class PluginFactoryProviderManufacturer(PluginFactoryProvider):
    def __init__(self, ctx: "Context", source_project: "Project", target_project: "Project", config):
        with pc_logging.Action("InitManuf", target_project.name, config["name"]):
            super().__init__(
                ctx,
                source_project,
                target_project,
                config,
            )
            # Complement the config object here if necessary

            self._create(config)

    def _create(self, config):
        super()._create(config)
        self.plugin.is_part_available = self.is_part_available
        self.plugin.load = self.load
        self.plugin.query_caps = self.query_caps
        self.plugin.query_quote = self.query_quote
        self.plugin.query_order = self.query_order
        self.plugin.query_test = self.query_test
        # Remembered like its capabilities are (see 'Provider.get_caps'): on
        # the provider, so for as long as it is loaded - across the many
        # 'asyncio.run()' a process drives its work through, which a cache
        # bound to an event loop would forget at each - and never a failure
        # to answer. The oldest answers go first past TEST_CACHE_SIZE.
        self._tests = OrderedDict()

    async def is_part_available(self, cart_item: ProviderCartItem):
        """Whether this manufacturer makes 'cart_item': takes its CAD model, makes it by its method, and works its material.

        A manufacturer is sent what it makes as a file (see 'load'), so one
        whose capabilities name no format PartCAD writes has nothing it could
        be sent, but for a print by one that runs the program it is sent
        ('takes: program'). A part that declares how it is made goes only to one whose
        capabilities name that method (see 'procurement.makes_by'). One whose
        'caps' failed has said nothing it can do.

        Nor does one that is not private make a part that is, or a print of a
        private design (see 'private_refusal'): it is passed over, as if it
        were not there, before it is asked anything, and a cart goes to a
        private one or to none.
        """
        object = resolve_cart_object(self.ctx, cart_item.name) if cart_item.name else None
        if object is not None and (self.config or {}).get("private") is not True:
            why = private_refusal(cart_item.name, object, await _sent_geometry(self.ctx, object), self.plugin.name)
            if why:
                pc_logging.debug("Not routing to %s: %s" % (self.name, why))
                return False
        # TODO(clairbee): add vendor/SKU-based availability check
        caps = await self.plugin.get_caps()
        if not isinstance(caps, dict):
            pc_logging.debug("Provider %s did not say what it can do" % self.name)
            return False
        if not accepts_cad(caps) and not await self._runs_the_program_of(object):
            pc_logging.debug(
                "Provider %s takes none of the formats PartCAD writes: %s" % (self.name, caps_formats(caps))
            )
            return False
        method = manufacturing_method(object) if object is not None else None
        if not makes_by(caps, method):
            pc_logging.debug(
                "Provider %s does not make parts by %s: it makes them by %s" % (self.name, method, caps_methods(caps))
            )
            return False
        materials = caps.get("materials") or {}
        if cart_item.material:
            if cart_item.material not in materials:
                return False
            if cart_item.color:
                # TODO(clairbee): implement color mapping as a function in
                #                 the corresponding module
                #                 (resolve cart_item.color as a color object)
                if cart_item.color not in list(
                    map(
                        lambda c: c.get("name") if isinstance(c, dict) else c,
                        materials[cart_item.material].get("colors") or [],
                    )
                ):
                    return False
            if cart_item.finish:
                # TODO(clairbee): implement finish mapping as a function in
                #                 the corresponding module
                #                 (resolve cart_item.finish as a finish object)
                if cart_item.finish not in list(
                    map(
                        lambda f: f["name"],
                        materials[cart_item.material].get("finishes") or [],
                    )
                ):
                    pc_logging.debug("Provider %s does not support finish %s" % (self.name, cart_item.finish))
                    pc_logging.debug("Supported finishes: %s" % materials[cart_item.material].get("finishes"))
                    return False
        if object is not None:
            try:
                await printers.for_provider_async(self.ctx, object, self.plugin)
            except ValueError as e:
                # Not one its printer can print as the part says it is printed.
                pc_logging.info("Not routing to %s: %s" % (self.name, e))
                return False
        return True

    async def _runs_the_program_of(self, object) -> bool:
        """Whether 'object' is a print this manufacturer makes by running a program: that is what it is sent then."""
        try:
            found = await printers.for_provider_async(self.ctx, object, self.plugin) if object is not None else None
        except ValueError as e:
            pc_logging.info("Not routing to %s: %s" % (self.name, e))
            return False
        return found is not None and found[1] == tool_kinds.TAKES_PROGRAM

    async def load(self, cart_item: ProviderCartItem):
        """Load the CAD binary into the cart item based on the provider capabilities.

        This is where a CAD model is put into anything sent to a manufacturer -
        a quote, a price, a test - so this is where a private one is kept back
        whoever asks: routing passes a manufacturer over for one it may not
        have (see 'is_part_available'), and a caller that names it all the same
        gets PrivateModelRefused here, and nothing is sent (see
        'private_refusal').
        """
        caps = await self.plugin.get_caps()
        await self._load_print(cart_item)
        # TODO(clairbee): Make the below more generic
        if "step" in caps_formats(caps):
            # A cart item is a part most of the time, but it is an assembly
            # whenever one is ordered assembled
            object = resolve_cart_object(self.ctx, cart_item.name)
            if object is None:
                pc_logging.error(f"Part or assembly '{cart_item.name}' not found")
                return
            sent = await _sent_geometry(self.ctx, object)
            if (self.config or {}).get("private") is not True:
                why = private_refusal(cart_item.name, object, sent, self.plugin.name)
                if why:
                    raise PrivateModelRefused(why)
            object = sent
            # Held through its descriptor ('records.staging'), read back through it.
            with records.staging("partcad-cart-") as tmp_dir:
                filepath = os.path.join(tmp_dir, "cart_item.step")
                await object.render_async(self.ctx, format_name="step", filepath=filepath)
                step = records.read_written(filepath)
                if step is None:
                    raise RuntimeError("the STEP model of '%s' was not written, as reported above" % cart_item.name)
            cart_item.add_binary("step", step)
        elif not cart_item.program:
            # TODO(clairbee): add support for other formats
            pc_logging.error(f"Provider {self.plugin.name} does not support STEP format.")

    async def _load_print(self, cart_item: ProviderCartItem):
        """Put how a printed part comes out of this manufacturer's own printer into the cart item, and its program.

        The settings it is printed at there, which are what the analysis of it
        was made with (see 'partcad.printers'), and, for a manufacturer that
        runs a program ('takes: program'), the program: the very one that was
        analysed. One that says nothing of its printer is told what the part
        states, as ever.
        """
        object = resolve_cart_object(self.ctx, cart_item.name) if cart_item.name else None
        found = await printers.for_provider_async(self.ctx, object, self.plugin) if object is not None else None
        if found is None:
            return
        made, takes = found
        if (self.config or {}).get("private") is not True:
            # A program is the part's shape as much as a model of it is.
            why = private_refusal(cart_item.name, object, await _sent_geometry(self.ctx, object), self.plugin.name)
            if why:
                raise PrivateModelRefused(why)
        cart_item.manufacturing = print_data_of(made)
        if takes == tool_kinds.TAKES_PROGRAM:
            program, extension = await printers.program_async(self.ctx, made)
            cart_item.program = {"format": extension, "binary": program}

    async def query_caps(self, request: ProviderRequestCaps):
        # TODO(clairbee): does it make sense to run this in a separate thread?
        # return await pc_thread.run_async(
        #   self.query_script, self.plugin, "caps", request.compose()
        # )
        return await self.query_script(self.plugin, "caps", request.compose())

    async def query_quote(self, request: ProviderRequestQuote):
        # TODO(clairbee): does it make sense to run this in a separate thread?
        # return await pc_thread.run_async(
        #   self.query_script, self.plugin, "quote", request.compose(),
        # )
        quote = await self.query_script(self.plugin, "quote", request.compose())
        # Never a price without its currency (see 'plugin_provider.with_currency').
        return with_currency(self.plugin.name, self.config, quote)

    async def query_order(self, request: ProviderRequestOrder):
        # TODO(clairbee): does it make sense to run this in a separate thread?
        # return await pc_thread.run_async(
        #   self.query_script, self.plugin, "order", request.compose(),
        # )
        return await self.query_script(self.plugin, "order", request.compose())

    async def query_test(self, request: ProviderRequestTest) -> dict:
        """Whether this manufacturer would make what 'request' asks for: its 'test' api.

        Handed exactly what a 'quote' is (see 'ProviderRequestTest'), and
        answers '{"passed": bool, "findings": [...]}' (see 'test_answer').

        A manufacturer that has no 'test' - one whose capabilities do not list
        it under 'apis' - has nothing to say against the part, so that is a
        pass, marked '"missing": true'. Asking a script for an api it does not
        have fails like any script that fails, which is why it is not asked:
        the scripts that predate 'test' end in 'raise Exception("Unknown API")'.

        Raises ProviderTestError when the manufacturer cannot be asked: its
        'caps' or its 'test' did not answer - it is unreachable, timed out or
        failed, as the errors it reported say - or it answered
        '{"login": "<what to do>"}', saying it needs a login first. Either way
        there is no test, and a manufacturability test cannot pass without one.

        An answer is remembered as any other from this provider is, for as long
        as it is loaded (see 'Plugin.get_caps'), by everything in the request:
        the same part, configured and modelled the same, is asked once. A
        failure to answer is not remembered.
        """
        caps = await self.plugin.get_caps()
        if not isinstance(caps, dict):
            raise ProviderTestError(
                "%s did not say what it can do: its 'caps' failed, as reported above" % self.plugin.name
            )
        if TEST_API not in caps_apis(caps):
            return {"passed": True, "missing": True, "findings": []}
        composed = request.compose()
        # Keyed by the request as it is sent, which is what the answer is to:
        # the part, and what every manufacturer is told about the user besides
        # (see 'PluginFactoryPython._query_script_once'), which a warm daemon
        # can outlive an edit of.
        key = request_key({"request": composed, "user": self._user_fields()})
        answer = self._tests.get(key)
        if answer is None:
            answer = await self._ask_test(composed)
            self._tests[key] = answer
            while len(self._tests) > TEST_CACHE_SIZE:
                self._tests.popitem(last=False)
        else:
            self._tests.move_to_end(key)
        return {"passed": answer["passed"], "findings": [dict(finding) for finding in answer["findings"]]}

    def _user_fields(self) -> dict:
        """What a request to this manufacturer is sent about the user, beside what it asks."""
        user_config = self.ctx.user_config
        return {"userInfo": user_config.user_info(), "user": user_config.pii_config.to_dict()}

    async def _ask_test(self, composed: dict) -> dict:
        result = await self.query_script(self.plugin, TEST_API, composed)
        if not isinstance(result, dict):
            raise ProviderTestError(
                "%s did not answer its 'test': it is unreachable, did not answer in time or failed, as reported "
                "above" % self.plugin.name
            )
        login = result.get("login")
        if login:
            raise ProviderTestError(
                "%s needs a login before it can test anything (%s): 'pc login %s'"
                % (self.plugin.name, login if isinstance(login, str) else "it said so", self.plugin.name)
            )
        return test_answer(result)
