#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`pc mcp` driven the way an agent drives it: through an MCP client, and only that.

The daemon is a fake that records what it is sent and answers what a test tells
it to, so every test here says two things: what reached the daemon, and what the
agent got back. The real daemon is `test_mcp_e2e.py`'s.
"""

import base64
import json
import os
import re
from pathlib import Path

import anyio
import pytest
from mcp import Client
from mcp_types import ImageContent, TextContent

from partcad_client.client import DaemonError
from partcad_client.mcp_server import Bridge, PathScope
from partcad_client.mcp_server import server as mcp_server
from partcad_client.mcp_server.server import build_server
from partcad_utils import agent_skills, app_image

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64


class FakeDaemon:
    """Answers each method with ``handlers[method](params, emit)``, and records the request."""

    def __init__(self, handlers=None):
        self.handlers = {"context.create": lambda params, emit: {"context": "ctx-1"}, **(handlers or {})}
        self.calls = []
        self.connections = 0
        # Methods that, the next time they are asked for, find the connection
        # gone -- the way a daemon that restarted while the server sat idle does.
        self.drops = []

    def connect(self):
        self.connections += 1
        return FakeConnection(self)


class FakeConnection:
    def __init__(self, daemon):
        self.daemon = daemon
        self.closed = False

    def call(self, method, params=None, on_event=None):
        self.daemon.calls.append((method, params))
        if method in self.daemon.drops:
            self.daemon.drops.remove(method)
            raise RuntimeError("the PartCAD service closed the connection")
        handler = self.daemon.handlers.get(method)
        if handler is None:
            raise DaemonError({"code": -32601, "message": "Method not found: %s" % method})
        return handler(params, on_event or (lambda name, payload: None))

    def close(self):
        self.closed = True


class StubConfig:
    def to_dict(self):
        return {"offline": True}


def serve(workspace, handlers=None, roots=(), unrestricted=False):
    daemon = FakeDaemon(handlers)
    bridge = Bridge(str(workspace), connect=daemon.connect, user_config=StubConfig())
    scope = PathScope([bridge.root, *roots], unrestricted=unrestricted)
    return daemon, build_server(bridge, scope)


def using(server, body):
    """Run ``body(client)`` against ``server``, in process."""

    async def main():
        async with Client(server) as client:
            return await body(client)

    return anyio.run(main)


def call(server, tool, arguments=None, **kwargs):
    return using(server, lambda client: client.call_tool(tool, arguments or {}, **kwargs))


def body(result) -> dict:
    assert isinstance(result.content[0], TextContent)
    return json.loads(result.content[0].text)


def log(level, message):
    return {"kind": "log", "levelno": level, "levelname": "", "message": message, "created": 0}


def requests(daemon, method):
    return [params for name, params in daemon.calls if name == method]


# --- What is served ----------------------------------------------------------


def test_the_tools_are_the_curated_set_and_the_escape_hatch(tmp_path):
    """The curated tools and 'execute' are all that is served, each with a schema, a title and a description."""
    _, server = serve(tmp_path)
    tools = using(server, lambda client: client.list_tools()).tools
    assert sorted(tool.name for tool in tools) == sorted(
        [
            "list_objects",
            "info",
            "render",
            "export",
            "design_export",
            "design_render",
            "design_cam",
            "cae_export",
            "cae_render",
            "qual_sim_export",
            "qual_sim_render",
            "qual_test",
            "qual_add",
            "cae",
            "cae_info",
            "cae_params",
            "sim_info",
            "sim_params",
            "params",
            "comment_list",
            "comment_add",
            "lint",
            "bom",
            "search",
            "login",
            "instructions",
            "compare",
            "ops_summary",
            "ops_rev_list",
            "ops_rev_diff",
            "ops_rev_status",
            "ops_rev_stage",
            "ops_rev_new",
            "ops_deps_list",
            "ops_deps_add",
            "ops_deps_remove",
            "ops_deps_update",
            "ops_used_by",
            "ops_impact",
            "version",
            "list_methods",
            "execute",
            "skill",
            "known_issues",
            "draft_issue",
            "record_issue",
        ]
    )
    for tool in tools:
        assert tool.input_schema["type"] == "object"
        assert tool.title and tool.description, tool.name
        assert "ctx" not in tool.input_schema.get("properties", {}), tool.name


def test_the_annotations_do_not_claim_less_than_the_truth(tmp_path):
    """A tool that only reads says so; one that writes, logs in or runs anything does not claim to be read-only."""
    _, server = serve(tmp_path)
    tools = {tool.name: tool.annotations for tool in using(server, lambda client: client.list_tools()).tools}
    for name in (
        "list_objects",
        "info",
        "render",
        "qual_test",
        "cae_info",
        "cae_params",
        "sim_info",
        "sim_params",
        "params",
        "lint",
        "bom",
        "search",
        "instructions",
        "compare",
        "ops_summary",
        "ops_rev_list",
        "ops_rev_diff",
        "ops_rev_status",
        "ops_deps_list",
        "ops_used_by",
        "ops_impact",
        "known_issues",
        "draft_issue",
    ):
        assert tools[name].read_only_hint is True, name
    for name in ("ops_rev_stage", "ops_rev_new", "ops_deps_add", "ops_deps_remove", "ops_deps_update"):
        assert tools[name].read_only_hint is False, name
    assert tools["export"].read_only_hint is False
    assert tools["export"].destructive_hint is True
    assert tools["execute"].read_only_hint is False
    assert tools["execute"].destructive_hint is True
    assert tools["execute"].idempotent_hint is False
    assert tools["login"].read_only_hint is False
    assert tools["comment_list"].read_only_hint is True
    # Each call adds a comment, and none takes anything away.
    assert tools["comment_add"].read_only_hint is False
    assert tools["comment_add"].idempotent_hint is False


def test_the_instructions_name_only_real_tools(tmp_path):
    """An instruction naming a tool that was renamed sends every agent looking for it."""
    _, server = serve(tmp_path)
    names = {tool.name for tool in using(server, lambda client: client.list_tools()).tools}
    text = mcp_server.instructions(Bridge(str(tmp_path)), PathScope([str(tmp_path)]))
    for word in re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", text):
        assert word in names, word
    for name in ("list_objects", "info", "render", "qual_test", "export", "list_methods", "execute"):
        assert re.search(r"\b%s\b" % name, text), name


def test_the_instructions_say_the_requirements_are_not_the_agents_to_change(tmp_path):
    """The rule every skill carries, for an agent that reaches PartCAD through tools alone."""
    text = mcp_server.instructions(Bridge(str(tmp_path)), PathScope([str(tmp_path)]))
    assert agent_skills.requirements_instruction() in text


# --- Requests ----------------------------------------------------------------


def test_a_tool_sends_what_pc_sends_in_the_workspaces_context(tmp_path):
    daemon, server = serve(tmp_path, {"list.objects": lambda params, emit: None})
    call(server, "list_objects", {"kind": "assemblies", "recursive": True})
    (create,) = requests(daemon, "context.create")
    assert create == {"url": tmp_path.resolve().as_uri(), "userConfig": {"offline": True}}
    assert requests(daemon, "list.objects") == [
        {"kind": "assemblies", "package": None, "recursive": True, "context": "ctx-1"}
    ]


def test_packages_are_listed_by_their_own_method(tmp_path):
    daemon, server = serve(tmp_path, {"list.packages": lambda params, emit: None})
    call(server, "list_objects", {"kind": "packages"})
    assert requests(daemon, "list.packages") == [{"package": None, "recursive": False, "context": "ctx-1"}]


def test_a_kind_is_the_flag_pc_sets_and_parameters_are_assignments(tmp_path):
    daemon, server = serve(tmp_path, {"info.object": lambda params, emit: None})
    call(server, "info", {"object": "//pkg:box", "kind": "assembly", "params": {"width": 10, "hollow": True}})
    (request,) = requests(daemon, "info.object")
    assert request["object"] == "//pkg:box"
    assert request["assembly"] is True
    assert request["params"] == ["width=10", "hollow=true"]


@pytest.mark.parametrize("kind", ["material", "color", "finish"])
def test_info_is_told_a_name_is_a_cmf_declaration_with_the_flag_pc_sets(tmp_path, kind):
    """'pc info -m', '--color' and '--finish': the one way to reach a declaration an object shares a name with."""
    daemon, server = serve(tmp_path, {"info.object": lambda params, emit: None})
    call(server, "info", {"object": "//pub/std/manufacturing/material/plastic:pla", "kind": kind})
    (request,) = requests(daemon, "info.object")
    assert request[kind] is True


def test_a_list_value_is_written_the_way_a_name_spells_it(tmp_path):
    """'{"include": ["UP", "DOWN"]}' is 'include=UP,DOWN', not "include=['UP', 'DOWN']"."""
    daemon, server = serve(tmp_path, {"bom": lambda params, emit: None})
    call(server, "bom", {"object": "panel", "params": {"include": ["UP", "DOWN"]}})
    (request,) = requests(daemon, "bom")
    assert request["params"] == ["include=UP,DOWN"]


@pytest.mark.parametrize(
    "tool, method, arguments",
    [
        ("render", "render.inline", {}),
        ("export", "render.inline", {"format": "step", "path": "out/box.step"}),
        ("qual_test", "qual.run", {}),
        ("instructions", "assembly.guide", {}),
        ("ops_rev_list", "ops.rev.list", {}),
        ("ops_rev_diff", "ops.rev.diff", {"from_state": "v1"}),
        ("ops_deps_list", "ops.deps.list", {}),
        ("ops_used_by", "ops.used_by", {}),
        ("design_export", "design.export", {"format": "step", "path": "out/"}),
        ("design_render", "design.render", {}),
        ("design_cam", "cam.route", {"path": "routes"}),
        ("cae_export", "cae.export", {"format": "inp", "path": "out"}),
        ("cae_render", "cae.render", {}),
        ("qual_sim_export", "qual.sim.export", {"format": "yaml", "path": "out"}),
        ("qual_sim_render", "qual.sim.render", {}),
    ],
)
def test_every_tool_naming_an_object_takes_its_parameter_values(tmp_path, tool, method, arguments):
    """The values reach the daemon as `pc -p` sends them, and the daemon writes them into the name."""
    answer = (
        rendered("png", PNG) if method in ("render.inline", "design.export", "design.render") else (lambda p, e: None)
    )
    daemon, server = serve(tmp_path, {method: answer})
    call(server, tool, {"object": "box", "params": {"width": 10}, **arguments})
    (request,) = requests(daemon, method)
    assert request["object"] == "box"
    assert request["params"] == ["width=10"]


def test_compare_sends_what_pc_compare_json_sends(tmp_path):
    """The 'compare' tool sends the request 'pc compare --json' sends."""
    daemon, server = serve(tmp_path, {"compare.objects": lambda params, emit: {"passed": None}})
    result = call(server, "compare", {"reference": "bracket-v1", "current": "bracket-v2", "surface_distance": 0.5})
    assert not result.is_error
    (request,) = requests(daemon, "compare.objects")
    assert request["object"] == "bracket-v1"
    assert request["current"] == "bracket-v2"
    assert request["surface_distance"] == 0.5
    assert request["max_volume_difference"] is None
    assert request["displacement"] is False
    assert request["max_displacement_difference"] is None
    assert request["worst"] == 10
    assert request["json"] is True


def test_compare_asks_for_the_displacements_as_pc_compare_displacement_does(tmp_path):
    """'displacement' and its limit reach the daemon as the options of 'pc compare' send them."""
    daemon, server = serve(tmp_path, {"compare.objects": lambda params, emit: {"passed": True}})
    arguments = {"reference": "a", "current": "b", "displacement": True, "max_displacement_difference": 2}
    result = call(server, "compare", arguments)
    assert not result.is_error
    (request,) = requests(daemon, "compare.objects")
    assert request["displacement"] is True
    assert request["max_displacement_difference"] == 2


def test_a_comparison_that_does_not_hold_is_a_failed_result(tmp_path):
    """'passed: false' is a failed tool result, with the report kept in it."""
    _, server = serve(tmp_path, {"compare.objects": lambda params, emit: {"passed": False}})
    result = call(server, "compare", {"reference": "a", "current": "b", "max_mass_difference": 2})
    assert result.is_error
    reply = body(result)
    assert reply["ok"] is False
    assert reply["error"] == "b does not hold to a"
    assert reply["result"] == {"passed": False}


def test_assembly_instructions_carry_this_machines_build_vs_buy_choices(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_server.shops, "load_all_bvb", lambda *_: {"//pkg:bolt": "buy"})
    daemon, server = serve(tmp_path, {"assembly.guide": lambda params, emit: {"steps": []}})
    call(server, "instructions", {"object": "robot"})
    (request,) = requests(daemon, "assembly.guide")
    assert request["bvb"] == {"//pkg:bolt": "buy"}
    assert request["object"] == "robot"


def test_the_bill_of_materials_carries_this_machines_build_vs_buy_choices(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_server.shops, "load_all_bvb", lambda *_: {"//pkg:robot": {"//pkg:arm": "build"}})
    daemon, server = serve(tmp_path, {"bom": lambda params, emit: {"items": []}})
    call(server, "bom", {"object": "robot"})
    (request,) = requests(daemon, "bom")
    assert request["bvb"] == {"//pkg:robot": {"//pkg:arm": "build"}}


@pytest.mark.parametrize("method", sorted(mcp_server._TAKES_WORKSHOP))
def test_execute_sends_the_choices_with_the_methods_that_take_them(tmp_path, monkeypatch, method):
    monkeypatch.setattr(mcp_server.shops, "load_all_bvb", lambda *_: {"//pkg:robot": {"//pkg:arm": "build"}})
    daemon, server = serve(tmp_path, {method: lambda params, emit: {}})
    call(server, "execute", {"method": method, "params": {"object": "robot"}})
    (request,) = requests(daemon, method)
    assert request["bvb"] == {"//pkg:robot": {"//pkg:arm": "build"}}


def test_every_client_sends_the_shop_to_what_asks_of_a_print():
    """A client that leaves the tools out gets the part as it is declared, and nothing says so.

    So every method the daemon answers in the workshop of whoever asks
    ('operations._in_workshop') is one the MCP server sends the shop with, and
    those the extension sends it with ('WORKSHOP_METHODS') are among them.
    """
    from partcad_service_json_rpc.core import operations
    from partcad_service_json_rpc.rpc import methods

    working = operations._in_workshop(lambda session, params: None).__code__
    asked = {name for name, method in methods._OPERATIONS.items() if method.__code__ is working}
    assert "cam.route" in asked and "qual.run" in asked
    assert asked <= mcp_server._TAKES_WORKSHOP

    source = Path(__file__).parents[2] / "ide" / "vscode" / "src" / "common" / "shops.ts"
    listed = re.search(r"WORKSHOP_METHODS.*?\(\[(.*?)\]\)", source.read_text(encoding="utf-8"), re.DOTALL)
    # 'pc design cam', which the extension does not run, and 'pc qual test', which it runs as a command.
    assert set(re.findall(r"'([\w.]+)'", listed.group(1))) == asked - {"cam.route", "qual.run"}


@pytest.mark.parametrize("method", ["supply.find", "supply.quote.cart", "qual.run"])
def test_execute_sends_the_saved_choices_where_the_ones_given_would_not_be_read(tmp_path, monkeypatch, method):
    """These read every object's, 'bvb': one object's 'choices' would leave them with the defaults."""
    monkeypatch.setattr(mcp_server.shops, "load_all_bvb", lambda *_: {"//pkg:robot": {"//pkg:arm": "build"}})
    daemon, server = serve(tmp_path, {method: lambda params, emit: {}})
    call(server, "execute", {"method": method, "params": {"choices": {"//pkg:arm": "buy"}}})
    (request,) = requests(daemon, method)
    assert request["bvb"] == {"//pkg:robot": {"//pkg:arm": "build"}}


def test_execute_leaves_the_choices_it_was_given_alone(tmp_path, monkeypatch):
    """And sends none with a method that takes none."""
    monkeypatch.setattr(mcp_server.shops, "load_all_bvb", lambda *_: {"//pkg:robot": {"//pkg:arm": "build"}})
    daemon, server = serve(tmp_path, {"bom": lambda params, emit: {}, "info.object": lambda params, emit: {}})
    call(server, "execute", {"method": "bom", "params": {"object": "robot", "bvb": {}}})
    call(server, "execute", {"method": "bom", "params": {"object": "robot", "choices": {"//pkg:arm": "buy"}}})
    call(server, "execute", {"method": "info.object", "params": {"object": "robot"}})
    given, chosen = requests(daemon, "bom")
    assert given["bvb"] == {}
    assert "bvb" not in chosen and chosen["choices"] == {"//pkg:arm": "buy"}
    (info,) = requests(daemon, "info.object")
    assert "bvb" not in info


def test_execute_needs_no_shop_for_what_it_was_given(tmp_path, monkeypatch):
    """A shop that cannot be read is no reason to refuse a request that says everything it would have been read for."""

    def unreadable():
        raise mcp_server.shops.ShopError("there is no shop 'gone'")

    monkeypatch.setattr(mcp_server.shops, "workshop", unreadable)
    daemon, server = serve(tmp_path, {"bom": lambda params, emit: {}})
    call(server, "execute", {"method": "bom", "params": {"object": "robot", "bvb": {}, "tools": {}}})
    assert requests(daemon, "bom")[0]["tools"] == {}


@pytest.fixture
def shop_of_quotes(tmp_path, monkeypatch):
    """The current shop, with an unfinished quote in it, in a directory of the test's own."""
    monkeypatch.setattr(mcp_server.shops, "shops_root", lambda *_, **__: str(tmp_path / "shops"))
    monkeypatch.setattr(mcp_server.shops, "current", lambda: "default")
    pending = _quote("pending", state={"cookie": "secret"}, retryAfter=0, message="1 of 2 are priced")
    mcp_server.quotes.keep([pending], workspace=str(tmp_path), objects=["//:robot"])


def _quote(status, **more):
    return {
        "id": "00000000000000a1",
        "provider": "//x3d:x3d",
        "items": [{"name": "//:arm", "count": 2}],
        "status": status,
        **more,
    }


@pytest.mark.parametrize("method", sorted(mcp_server._ASKS_FOR_QUOTES))
def test_execute_goes_on_from_the_quotes_the_shop_keeps_and_keeps_what_comes_of_it(tmp_path, shop_of_quotes, method):
    answer = {"quotes": {}, "records": [_quote("completed", answer={"price": 4.0})]}
    daemon, server = serve(tmp_path, {method: lambda params, emit: answer})
    result = call(server, "execute", {"method": method, "params": {"package": "//", "object": "robot"}})
    (request,) = requests(daemon, method)
    assert request["quotes"]["00000000000000a1"]["state"] == {"cookie": "secret"}
    # An agent is told of the quotes, and not of what is between PartCAD and the supplier.
    assert "records" not in body(result)["result"]
    (kept,) = mcp_server.quotes.load_quotes()
    assert (kept["status"], kept["answer"], kept["objects"]) == ("completed", {"price": 4.0}, ["//:robot"])


def test_execute_asks_again_for_a_quote_by_its_id(tmp_path, shop_of_quotes):
    changed = {**_quote("pending", retryAfter=5), "id": "00000000000000b2"}
    daemon, server = serve(tmp_path, {"supply.quote.request": lambda params, emit: {"records": [changed]}})
    call(server, "execute", {"method": "supply.quote.request", "params": {"quote": {"id": "0000"}}})
    (request,) = requests(daemon, "supply.quote.request")
    assert request["quote"]["items"] == [{"name": "//:arm", "count": 2}]
    assert request["quote"]["state"] == {"cookie": "secret"}
    (kept,) = mcp_server.quotes.load_quotes()
    assert (kept["id"], kept["workspace"], kept["objects"]) == ("00000000000000b2", str(tmp_path), ["//:robot"])

    result = call(server, "execute", {"method": "supply.quote.request", "params": {"quote": "ffff"}})
    assert result.is_error and "There is no quote 'ffff'" in json.dumps(body(result))
    assert len(requests(daemon, "supply.quote.request")) == 1


def test_execute_asks_again_for_no_quote_of_another_workspace(tmp_path, shop_of_quotes):
    """'//:arm' is something else there, and its price would be kept as this one's."""
    mcp_server.quotes.keep([_quote("pending", retryAfter=0)], workspace=str(tmp_path / "elsewhere"))
    daemon, server = serve(tmp_path, {"supply.quote.request": lambda params, emit: {}})
    result = call(server, "execute", {"method": "supply.quote.request", "params": {"quote": "0000"}})
    assert result.is_error and "can be asked for again only there" in json.dumps(body(result))
    assert not requests(daemon, "supply.quote.request")


def test_execute_keeps_what_comes_of_a_quote_that_was_described_and_not_named(tmp_path, shop_of_quotes):
    said = {**_quote("completed", answer={"price": 4.0}), "id": "00000000000000b2"}
    _, server = serve(tmp_path, {"supply.quote.request": lambda params, emit: {"records": [said]}})
    asked = {"provider": "//x3d:x3d", "items": said["items"]}
    result = call(server, "execute", {"method": "supply.quote.request", "params": {"quote": asked}})
    assert not result.is_error, body(result)
    assert sorted(one["id"][-2:] for one in mcp_server.quotes.load_quotes()) == ["a1", "b2"]


# --- Results -----------------------------------------------------------------


def test_the_log_is_the_answer_of_a_method_that_logs_it(tmp_path):
    def listing(params, emit):
        emit("log", log(20, "PartCAD parts:\n\tbox    A box"))
        emit("info", "a bare-string notification")
        return None

    _, server = serve(tmp_path, {"list.objects": listing})
    result = call(server, "list_objects")
    assert not result.is_error
    reply = body(result)
    assert reply["ok"] is True
    assert reply["log"] == ["INFO: PartCAD parts:\n\tbox    A box", "INFO: a bare-string notification"]
    assert "result" not in reply


def test_an_error_line_is_a_failed_result(tmp_path):
    def failing(params, emit):
        emit("log", log(40, "Part //pkg:box failed to build"))
        return None

    _, server = serve(tmp_path, {"qual.run": failing})
    result = call(server, "qual_test", {"object": "box"})
    assert result.is_error
    reply = body(result)
    assert reply["ok"] is False
    assert reply["errors"] == ["Part //pkg:box failed to build"]


def test_a_qualification_the_daemon_says_did_not_pass_is_a_failed_result_without_an_error_line(tmp_path):
    """The verdict is the results': a check can fail without a word, and a warm daemon does not say again what a
    package said as it loaded."""
    _, server = serve(tmp_path, {"qual.run": lambda params, emit: {"ok": False, "failed": ["//pkg:box: cad"]}})
    result = call(server, "qual_test", {"object": "box"})
    assert result.is_error
    reply = body(result)
    assert reply["ok"] is False
    assert reply["result"]["failed"] == ["//pkg:box: cad"]


def test_a_qualification_that_passed_is_a_result_that_did(tmp_path):
    _, server = serve(tmp_path, {"qual.run": lambda params, emit: {"ok": True, "failed": []}})
    result = call(server, "qual_test", {"object": "box"})
    assert not result.is_error
    assert body(result)["ok"] is True


def test_a_daemon_error_is_a_result_and_not_a_protocol_error(tmp_path):
    def refusing(params, emit):
        emit("log", log(20, "Loading //pkg"))
        raise DaemonError({"code": -32002, "message": "Part //pkg:nope is not found"})

    _, server = serve(tmp_path, {"bom": refusing})
    result = call(server, "bom", {"object": "nope"})
    assert result.is_error
    reply = body(result)
    assert reply["error"] == "Part //pkg:nope is not found"
    assert reply["code"] == -32002
    assert reply["log"] == ["INFO: Loading //pkg"]


def test_other_notifications_are_kept_as_events(tmp_path):
    _, server = serve(tmp_path, {"list.all": lambda params, emit: emit("items", [{"name": "box"}])})
    reply = body(call(server, "execute", {"method": "list.all"}))
    assert reply["events"] == [{"method": "items", "params": [{"name": "box"}]}]


def test_a_long_log_keeps_its_head_and_its_tail():
    lines = ["line %d" % n for n in range(1000)]
    trimmed = mcp_server._trimmed(lines)
    assert trimmed[0] == "line 0"
    assert trimmed[-1] == "line 999"
    assert len(trimmed) == mcp_server._LOG_HEAD + mcp_server._LOG_TAIL + 1
    assert "omitted" in trimmed[mcp_server._LOG_HEAD]


def test_progress_reaches_a_client_that_asked_for_it(tmp_path):
    def testing(params, emit):
        emit("log", {"kind": "process_start", "op": "Test", "package": "//pkg", "item": None})
        emit("log", {"kind": "action_start", "op": "Test", "package": "//pkg", "item": "box"})
        emit("log", {"kind": "action_end", "op": "Test", "package": "//pkg", "item": "box"})
        return None

    _, server = serve(tmp_path, {"qual.run": testing})
    seen = []

    async def progress(value, total, message):
        seen.append((value, message))

    call(server, "qual_test", progress_callback=progress)
    assert seen == [(1, "Test //pkg"), (2, "Test //pkg box")]


# --- Pictures and files ------------------------------------------------------


def rendered(extension, data, attached=True):
    """What `render.inline` answers: the file's bytes, which a daemon sends this
    server as an attachment -- or, from a daemon older than those, base64."""
    return lambda params, emit: {
        "object": "//pkg:box",
        "format": params["format"],
        "filename": "box." + extension,
        "extension": extension,
        "content": data if attached else base64.b64encode(data).decode(),
    }


# A daemon that sends files as bytes, and one from before that, which sends base64.
DAEMONS = pytest.mark.parametrize("attached", [True, False], ids=["bytes", "base64"])


@DAEMONS
def test_render_returns_the_picture_and_not_its_base64(tmp_path, attached):
    daemon, server = serve(tmp_path, {"design.render": rendered("png", PNG, attached)})
    result = call(server, "render", {"object": "box"})
    assert not result.is_error
    assert isinstance(result.content[1], ImageContent)
    assert result.content[1].mime_type == "image/png"
    assert base64.b64decode(result.content[1].data) == PNG
    assert base64.b64encode(PNG).decode() not in result.content[0].text
    # No 'kind': the daemon looks it up from the name (see 'operations._kind_of').
    assert requests(daemon, "design.render") == [
        {"package": None, "object": "box", "format": "png", "verb": "render", "inline": True, "context": "ctx-1"}
    ]


def test_render_sends_the_kind_it_is_told(tmp_path):
    """Saying the kind skips the daemon's lookup, so it travels as it was said."""
    daemon, server = serve(tmp_path, {"design.render": rendered("png", PNG)})
    call(server, "render", {"object": "box", "kind": "assembly"})
    assert requests(daemon, "design.render") == [
        {
            "package": None,
            "object": "box",
            "format": "png",
            "kind": "assembly",
            "verb": "render",
            "inline": True,
            "context": "ctx-1",
        }
    ]


@pytest.mark.parametrize("tool, arguments", [("render", {})])
def test_the_overlays_and_callouts_are_asked_for_as_pc_render_asks(tmp_path, tool, arguments):
    """Each under the name `pc render` sends it, and each name switch only when it is off.

    The 'render' tool's alone: the 'export' tool is 'pc export', which draws no overlay (S7).
    """
    daemon, server = serve(tmp_path, {"render.inline": rendered("svg", b"<svg/>")})
    call(
        server,
        tool,
        {
            "object": "box",
            "with_ports": True,
            "with_interfaces": True,
            "with_internals": True,
            "with_component_names": True,
            "with_component_prices": True,
            "with_materials": True,
            "with_port_names": False,
            "with_interface_names": False,
            **arguments,
        },
    )
    (request,) = requests(daemon, "render.inline")
    assert {key: value for key, value in request.items() if key.startswith("with_")} == {
        "with_ports": True,
        "with_interfaces": True,
        "with_internals": True,
        "with_component_names": True,
        "with_component_prices": True,
        "with_materials": True,
        "with_port_names": False,
        "with_interface_names": False,
    }


def test_an_export_asks_for_the_compound_as_pc_export_does(tmp_path):
    """'compound' is `pc export --compound`: sent when it is asked for, and not otherwise."""
    daemon, server = serve(tmp_path, {"render.inline": rendered("step", b"ISO-10303-21;")})
    call(server, "export", {"object": "logo", "format": "step", "path": "out/logo.step", "compound": True})
    call(server, "export", {"object": "logo", "format": "step", "path": "out/tree.step"})

    asked, plain = requests(daemon, "render.inline")
    assert asked["compound"] is True
    assert "compound" not in plain


def test_a_picture_asked_for_nothing_extra_is_the_request_it_always_was(tmp_path):
    """The defaults are not sent: the daemon keeps its cached picture, and an older daemon is asked what it knows."""
    daemon, server = serve(tmp_path, {"render.inline": rendered("png", PNG)})
    call(server, "render", {"object": "box", "with_port_names": True, "with_component_names": False})
    (request,) = requests(daemon, "render.inline")
    assert not [key for key in request if key.startswith("with_")]
    assert "visuals" not in request


def test_a_picture_of_every_part_as_it_is_says_so_as_pc_render_no_visuals_does(tmp_path):
    daemon, server = serve(tmp_path, {"render.inline": rendered("png", PNG)})
    call(server, "render", {"object": "box", "visuals": False})
    (request,) = requests(daemon, "render.inline")
    assert request["visuals"] is False


def test_the_overlay_and_callout_switches_are_the_ones_pc_render_has(tmp_path):
    """A switch the tool offers is one `pc render` sends, so the two cannot come to mean different things.

    `pc render` and `pc design render` send them from the overlays group they share
    (`partcad_cli.click.overlays`), so that is where the names are read from.
    """
    import inspect

    from partcad_cli.click import overlays

    sent = set(re.findall(r'"(with_[a-z_]+)"', inspect.getsource(overlays)))
    _, server = serve(tmp_path)
    tools = {tool.name: tool for tool in using(server, lambda client: client.list_tools()).tools}
    offered = {key for key in tools["render"].input_schema["properties"] if key.startswith("with_")}
    assert offered
    assert offered <= sent, offered - sent
    # And the 'export' tool, which is 'pc export', offers none (S7).
    assert not [key for key in tools["export"].input_schema["properties"] if key.startswith("with_")]


@DAEMONS
def test_render_returns_an_svg_as_text(tmp_path, attached):
    svg = b"<svg xmlns='http://www.w3.org/2000/svg'/>"
    _, server = serve(tmp_path, {"render.inline": rendered("svg", svg, attached)})
    result = call(server, "render", {"object": "box", "format": "svg"})
    assert result.content[1].text == svg.decode()


@DAEMONS
def test_export_writes_the_file_into_the_workspace(tmp_path, attached):
    _, server = serve(tmp_path, {"render.inline": rendered("step", b"ISO-10303-21;", attached)})
    reply = body(call(server, "export", {"object": "box", "format": "step", "path": "out/box.step"}))
    assert reply["ok"] is True
    assert reply["result"]["path"] == "out/box.step"
    assert (tmp_path / "out" / "box.step").read_bytes() == b"ISO-10303-21;"


def test_export_into_a_directory_takes_the_name_partcad_chose(tmp_path):
    (tmp_path / "out").mkdir()
    _, server = serve(tmp_path, {"render.inline": rendered("stl", b"solid box")})
    reply = body(call(server, "export", {"object": "box", "format": "stl", "path": "out"}))
    assert reply["result"]["path"] == "out/box.stl"
    assert (tmp_path / "out" / "box.stl").read_bytes() == b"solid box"


@pytest.mark.parametrize("path", ["/etc/box.step", "../box.step", ".git/box.step", "out/../../box.step"])
def test_export_refuses_a_path_the_agent_may_not_use_and_asks_nothing(tmp_path, path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    daemon, server = serve(workspace, {"render.inline": rendered("step", b"x")})
    result = call(server, "export", {"object": "box", "format": "step", "path": path})
    assert result.is_error
    assert daemon.calls == []
    assert not (tmp_path / "box.step").exists()


def test_export_may_write_where_the_user_allowed(tmp_path):
    workspace, elsewhere = tmp_path / "ws", tmp_path / "elsewhere"
    workspace.mkdir()
    elsewhere.mkdir()
    _, server = serve(workspace, {"render.inline": rendered("step", b"x")}, roots=[str(elsewhere)])
    result = call(server, "export", {"object": "box", "format": "step", "path": str(elsewhere / "box.step")})
    assert not result.is_error
    assert (elsewhere / "box.step").read_bytes() == b"x"


# --- execute -----------------------------------------------------------------


@pytest.mark.parametrize("method", sorted(mcp_server._REFUSED))
def test_execute_refuses_what_is_not_the_agents_to_do(tmp_path, method):
    daemon, server = serve(tmp_path)
    result = call(server, "execute", {"method": method})
    assert result.is_error
    assert method in body(result)["error"]
    assert daemon.calls == []


def test_execute_refuses_a_healthcheck_that_fixes_the_host(tmp_path):
    daemon, server = serve(tmp_path, {"healthcheck": lambda params, emit: {}})
    assert call(server, "execute", {"method": "healthcheck", "params": {"fix": True}}).is_error
    assert daemon.calls == []
    assert not call(server, "execute", {"method": "healthcheck"}).is_error


def test_execute_hands_on_path_parameters_absolute_and_checked(tmp_path):
    daemon, server = serve(tmp_path, {"add.object": lambda params, emit: {"name": "a"}})
    call(server, "execute", {"method": "add.object", "params": {"obj_kind": "part", "path": "parts/a.py"}})
    (request,) = requests(daemon, "add.object")
    assert request["path"] == str((tmp_path / "parts" / "a.py").resolve())

    result = call(server, "execute", {"method": "add.object", "params": {"path": "/etc/passwd"}})
    assert result.is_error
    assert len(requests(daemon, "add.object")) == 1


def test_execute_leaves_the_name_of_a_basic_sketch_alone(tmp_path):
    """A 'basic' sketch's 'path' is the name it is declared under, not a file in the workspace."""
    daemon, server = serve(tmp_path, {"add.object": lambda params, emit: {"name": "outline"}})
    call(
        server,
        "execute",
        {"method": "add.object", "params": {"obj_kind": "sketch", "kind": "basic", "path": "outline"}},
    )
    call(server, "execute", {"method": "add.object", "params": {"obj_kind": "sketch", "kind": "dxf", "path": "a.dxf"}})
    named, filed = requests(daemon, "add.object")
    assert named["path"] == "outline"
    assert filed["path"] == str((tmp_path / "a.dxf").resolve())


def test_execute_leaves_a_network_url_alone_and_checks_a_file_url(tmp_path):
    daemon, server = serve(tmp_path, {"add.object": lambda params, emit: {"name": "a"}})
    url = "https://example.com/bolt.step"
    call(server, "execute", {"method": "add.object", "params": {"url": url}})
    assert requests(daemon, "add.object")[-1]["url"] == url
    assert call(server, "execute", {"method": "add.object", "params": {"url": "file:///etc/passwd"}}).is_error


def test_execute_asks_for_no_context_where_none_is_needed(tmp_path):
    daemon, server = serve(tmp_path, {"daemon.status": lambda params, emit: {"uptime": 1}})
    reply = body(call(server, "execute", {"method": "daemon.status"}))
    assert reply["result"] == {"uptime": 1}
    assert [name for name, _ in daemon.calls] == ["daemon.status"]


@DAEMONS
def test_execute_shows_a_picture_a_result_carries(tmp_path, attached):
    big = PNG + b"\0" * 8192
    _, server = serve(tmp_path, {"render.inline": rendered("png", big, attached)})
    result = call(server, "execute", {"method": "render.inline", "params": {"object": "box", "format": "png"}})
    assert isinstance(result.content[1], ImageContent)
    assert base64.b64decode(result.content[1].data) == big
    assert "attached below" in body(result)["result"]["content"]


def test_execute_never_shows_bytes_as_text(tmp_path):
    # A file that is not a picture -- a thumbnail of a table, a model -- is said
    # to be there, and how big, rather than written into the JSON as 'b"..."'.
    details = {
        "items": [{"name": "//pkg:box", "thumbnail": b"<svg/>"}],
        "model": {"content": b"glTF", "extension": "glb"},
    }
    _, server = serve(tmp_path, {"manufacturing.details": lambda params, emit: details})
    reply = body(call(server, "execute", {"method": "manufacturing.details", "params": {"objects": []}}))
    assert reply["result"]["items"][0]["thumbnail"] == "<6 bytes>"
    assert reply["result"]["model"]["content"] == "<4 bytes; the export tool writes it to a file>"


def test_execute_of_an_unknown_method_says_so(tmp_path):
    result = call(serve(tmp_path)[1], "execute", {"method": "no.such"})
    assert result.is_error
    assert body(result)["code"] == -32601


def test_list_methods_filters_and_says_which_are_refused(tmp_path):
    methods = {"methods": [{"name": "render.inline", "summary": "Render"}, {"name": "daemon.reset", "summary": "x"}]}
    _, server = serve(tmp_path, {"rpc.discover": lambda params, emit: methods})
    reply = body(call(server, "list_methods", {"filter": "RENDER"}))
    assert reply["result"]["methods"] == [{"name": "render.inline", "summary": "Render"}]
    reply = body(call(server, "list_methods"))
    assert "refused" in reply["result"]["methods"][1]


def test_version_reports_both_ends(tmp_path):
    _, server = serve(tmp_path, {"version": lambda params, emit: {"partcad": "9.9.9"}})
    reply = body(call(server, "version"))
    assert reply["result"] == {"server": mcp_server.__version__, "daemon": "9.9.9"}


# --- The connection ----------------------------------------------------------


def test_a_connection_that_died_while_idle_is_replaced_before_the_request(tmp_path):
    daemon, server = serve(tmp_path, {"lint.run": lambda params, emit: None})
    call(server, "lint")
    daemon.drops.append("context.create")
    result = call(server, "lint")
    assert not result.is_error
    assert daemon.connections == 2
    assert len(requests(daemon, "lint.run")) == 2


def test_a_connection_lost_during_a_request_is_reported_and_not_resent(tmp_path):
    daemon, server = serve(tmp_path, {"add.object": lambda params, emit: {"name": "a"}})
    daemon.drops.append("add.object")
    result = call(server, "execute", {"method": "add.object", "params": {"obj_kind": "part"}})
    assert result.is_error
    assert "may or may not have finished" in body(result)["error"]
    assert len(requests(daemon, "add.object")) == 1
    # And the next call is made on a new connection.
    assert not call(server, "execute", {"method": "add.object"}).is_error
    assert daemon.connections == 2


def test_a_daemon_that_cannot_be_started_is_a_failed_result(tmp_path):
    def unreachable():
        raise RuntimeError("partcad-json-rpc exited with status 1")

    bridge = Bridge(str(tmp_path), connect=unreachable, user_config=StubConfig())
    server = build_server(bridge, PathScope([bridge.root]))
    result = call(server, "lint")
    assert result.is_error
    assert "status 1" in body(result)["error"]


# --- Resources ---------------------------------------------------------------


def test_the_resources_are_the_workspace_and_the_methods(tmp_path):
    def packages(params, emit):
        emit("log", log(20, "//\n//sub"))

    methods = {"methods": [{"name": "version", "summary": "v"}]}
    _, server = serve(tmp_path, {"list.packages": packages, "rpc.discover": lambda params, emit: methods})

    async def read(client):
        listed = await client.list_resources()
        return (
            sorted(str(resource.uri) for resource in listed.resources),
            await client.read_resource("partcad://workspace"),
            await client.read_resource("partcad://methods"),
        )

    uris, workspace, methods_read = using(server, read)
    assert uris == ["partcad://methods", "partcad://workspace"]
    workspace = json.loads(workspace.contents[0].text)
    assert workspace["root"] == os.path.realpath(tmp_path)
    assert workspace["packages"] == ["INFO: //\n//sub"]
    assert json.loads(methods_read.contents[0].text) == methods


def test_no_file_is_a_failure_and_nothing_is_written(tmp_path):
    """`render.inline` answers None when it has logged why, and None is not an empty file."""

    def missing(params, emit):
        emit("log", log(40, "Part //pkg:nope is not found"))
        return None

    (tmp_path / "keep.step").write_bytes(b"what was there")
    _, server = serve(tmp_path, {"render.inline": missing})
    exported = call(server, "export", {"object": "nope", "format": "step", "path": "keep.step"})
    assert exported.is_error
    assert "Part //pkg:nope is not found" in body(exported)["error"]
    assert (tmp_path / "keep.step").read_bytes() == b"what was there"

    rendered_nothing = call(server, "render", {"object": "nope"})
    assert rendered_nothing.is_error
    assert len(rendered_nothing.content) == 1


def test_a_long_daemon_traceback_keeps_only_where_it_failed(tmp_path):
    frames = "\n".join('  File "x.py", line %d, in f' % n for n in range(100))

    def crashing(params, emit):
        raise DaemonError({"code": -32603, "message": "boom", "data": {"traceback": frames + "\nValueError: boom"}})

    _, server = serve(tmp_path, {"info.object": crashing})
    traceback = body(call(server, "info", {"object": "box"}))["data"]["traceback"]
    assert traceback.startswith("...")
    assert traceback.endswith("ValueError: boom")
    assert len(traceback.splitlines()) == mcp_server._TRACEBACK_TAIL + 1


def test_a_question_without_a_context_is_asked_again_on_a_new_connection(tmp_path):
    """Nothing went ahead of it to find the connection dead, and asking again changes nothing."""
    daemon, server = serve(tmp_path, {"version": lambda params, emit: {"partcad": "9.9.9"}})
    daemon.drops.append("version")
    result = call(server, "version")
    assert not result.is_error, body(result)
    assert daemon.connections == 2
    assert len(requests(daemon, "version")) == 2


def test_a_request_without_a_context_that_does_something_is_not_sent_again(tmp_path):
    daemon, server = serve(tmp_path, {"adhoc.convert": lambda params, emit: None})
    daemon.drops.append("adhoc.convert")
    result = call(server, "execute", {"method": "adhoc.convert"})
    assert result.is_error
    assert "may or may not have finished" in body(result)["error"]
    assert len(requests(daemon, "adhoc.convert")) == 1


# --- Logging in ----------------------------------------------------------------


LOGIN_SPEC = {
    "url": "https://example.com/login",
    "title": "Example",
    "capture": [{"name": "token", "cookie": {"url": "https://example.com/", "name": "t"}}],
    "require": "all",
    "instructions": "An API key from https://example.com/keys does as well.",
}


def _login_daemon(params, emit):
    if params.get("values"):
        if params["values"].get("token") != "good":
            return {"plugin": "//p:repo", "status": "failed", "message": "the site does not take it"}
        return {"plugin": "//p:repo", "status": "done", "parameters": {"token": "good"}, "message": "Logged in"}
    return {"plugin": "//p:repo", "status": "instructions", "spec": LOGIN_SPEC}


def test_login_asks_for_nobody_at_the_screen_and_says_what_the_user_is_to_do(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    daemon, server = serve(tmp_path, {"plugin.login": _login_daemon})
    answer = body(call(server, "login", {"plugin": "//p:repo"}))
    assert answer["ok"] is True
    assert requests(daemon, "plugin.login")[0]["non_interactive"] is True
    result = answer["result"]
    assert result["status"] == "instructions" and result["names"] == ["token"]
    assert "https://example.com/login" in result["instructions"]
    assert "An API key from https://example.com/keys" in result["instructions"]
    assert "values {'token': '...'}" in result["instructions"]
    assert not (tmp_path / ".partcad" / "config.yaml").exists()


def test_login_hands_the_values_over_and_keeps_what_works_without_repeating_it(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    daemon, server = serve(tmp_path, {"plugin.login": _login_daemon})
    answer = body(call(server, "login", {"plugin": "//p:repo", "values": {"token": "good"}}))
    assert answer["ok"] is True, answer
    assert requests(daemon, "plugin.login")[0]["values"] == {"token": "good"}
    assert answer["result"]["saved"] == ["token"]
    assert "good" not in json.dumps(answer["result"])
    import yaml

    assert yaml.safe_load((tmp_path / ".partcad" / "config.yaml").read_text())["parameters"] == {
        "//p:repo": {"token": "good"}
    }


def test_login_that_the_site_refuses_is_a_failed_result(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    _, server = serve(tmp_path, {"plugin.login": _login_daemon})
    result = call(server, "login", {"plugin": "//p:repo", "values": {"token": "bad"}})
    assert result.is_error and "the site does not take it" in body(result)["error"]
    assert not (tmp_path / ".partcad" / "config.yaml").exists()


class ConfigWithParameters:
    """A configuration whose parameter overrides are sent, as the CLI's is."""

    def __init__(self):
        self.parameter_config = {"//p:repo": {"formats": "stl"}}

    def to_dict(self):
        return {"parameters": {name: dict(values) for name, values in self.parameter_config.items()}}


def test_what_login_saved_is_sent_with_every_request_after_it(tmp_path, monkeypatch):
    """The server read the configuration file once; what it saved must not wait for a restart."""
    monkeypatch.setenv("HOME", str(tmp_path))
    daemon = FakeDaemon({"plugin.login": _login_daemon, "list.objects": lambda params, emit: None})
    bridge = Bridge(str(tmp_path), connect=daemon.connect, user_config=ConfigWithParameters())
    server = build_server(bridge, PathScope([bridge.root]))

    assert body(call(server, "login", {"plugin": "//p:repo", "values": {"token": "good"}}))["ok"] is True
    call(server, "list_objects", {})
    sent = [params["userConfig"] for name, params in daemon.calls if name == "context.create"][-1]
    assert sent["parameters"]["//p:repo"] == {"formats": "stl", "token": "good"}


def test_login_asked_to_be_interactive_with_no_browser_to_open_answers_with_instructions(tmp_path, monkeypatch):
    """Nothing to open means nobody to send to it: the instructions now, not a wait on a page nobody sees."""
    monkeypatch.setenv("HOME", str(tmp_path))
    from partcad_client import browser as pc_browser

    monkeypatch.setattr(pc_browser, "choose", lambda name=None: None)
    daemon, server = serve(tmp_path, {"plugin.login": _login_daemon})
    answer = body(call(server, "login", {"plugin": "//p:repo", "interactive": True}))
    assert answer["ok"] is True and answer["result"]["status"] == "instructions"
    assert requests(daemon, "plugin.login")[0]["non_interactive"] is True


def test_login_with_a_browser_that_will_not_start_says_so_rather_than_wait(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    from partcad_client import browser as pc_browser

    def browser_step(params, emit):
        return {"plugin": "//p:repo", "status": "browser", "spec": LOGIN_SPEC}

    def will_not_start(url, chosen):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(pc_browser, "choose", lambda name=None: pc_browser.Browser("chrome", ["/x/chrome"]))
    monkeypatch.setattr(pc_browser, "open_browser", will_not_start)
    _, server = serve(tmp_path, {"plugin.login": browser_step})
    result = call(server, "login", {"plugin": "//p:repo", "interactive": True})
    assert result.is_error and "could not start Google Chrome" in body(result)["error"]


def test_login_with_its_profile_open_already_asks_for_that_window_to_be_closed(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    from partcad_client import browser as pc_browser

    monkeypatch.setattr(pc_browser, "choose", lambda name=None: pc_browser.Browser("chrome", ["/x/chrome"]))
    monkeypatch.setattr(pc_browser, "in_use", lambda browser: True)
    monkeypatch.setattr(pc_browser, "open_browser", lambda url, chosen: pytest.fail("nothing is to be started"))
    answer = {"plugin": "//p:repo", "status": "browser", "spec": LOGIN_SPEC}
    _, server = serve(tmp_path, {"plugin.login": lambda params, emit: answer})
    result = call(server, "login", {"plugin": "//p:repo", "interactive": True})
    assert result.is_error and "close the Google Chrome window PartCAD opened before" in body(result)["error"]


def test_qual_test_asks_for_the_subtypes_and_the_tests_named(tmp_path):
    daemon, server = serve(tmp_path, {"qual.run": lambda params, emit: None})
    call(server, "qual_test", {"object": "box", "subtypes": ["topology"], "filter": "tolerance"})
    (request,) = requests(daemon, "qual.run")
    assert (request["subtypes"], request["filter"]) == (["topology"], "tolerance")


def test_qual_add_declares_a_test_as_pc_qual_add_does(tmp_path):
    daemon, server = serve(tmp_path, {"qual.add": lambda params, emit: {"object": "//:rover"}})
    call(
        server,
        "qual_add",
        {
            "object": "rover",
            "name": "budgets",
            "subtype": "other",
            "path": "lockwire:lockwire",
            "entry": {"lockfile": "rover.lockwire.yaml"},
            "kind": "assembly",
        },
    )
    (request,) = requests(daemon, "qual.add")
    assert (request["object"], request["name"], request["subtype"], request["path"]) == (
        "rover",
        "budgets",
        "other",
        "lockwire:lockwire",
    )
    assert request["entry"] == {"lockfile": "rover.lockwire.yaml"}
    assert request["assembly"] is True


# --- Skills ------------------------------------------------------------------


def test_every_skill_is_a_prompt_named_as_it_is_outside_the_claude_plugin(tmp_path):
    """`/pc:des-part-gen` in the Claude plugin is `pc-des-part-gen` everywhere else, a prompt included."""
    from partcad_utils import agent_skills

    _, server = serve(tmp_path)
    prompts = using(server, lambda client: client.list_prompts()).prompts
    assert sorted(prompt.name for prompt in prompts) == ["pc-" + skill for skill in agent_skills.available_skills()]
    for prompt in prompts:
        assert prompt.description, prompt.name
        assert [argument.name for argument in prompt.arguments] == ["request"]
        assert not prompt.arguments[0].required


def test_a_prompt_is_the_skill_with_the_request_in_place_of_its_arguments(tmp_path):
    _, server = serve(tmp_path)
    got = using(server, lambda client: client.get_prompt("pc-des-interfaces-add", {"request": "//pub/x:bolt"}))
    text = got.messages[0].content.text
    assert "$ARGUMENTS" not in text
    assert "//pub/x:bolt" in text
    # Front matter is the skill's metadata, not instructions to follow.
    assert not text.startswith("---")
    assert "description:" not in text.split("---", 2)[-1][:200]


def test_a_skill_names_other_skills_as_they_are_served_here(tmp_path):
    """A `/pc:des-sketch-gen` left in the text names a namespace that exists only in Claude Code."""
    _, server = serve(tmp_path)
    text = body_text(call(server, "skill", {"name": "pc-des-part-gen"}))
    assert "pc:des-sketch-gen" not in text
    assert "/pc-des-sketch-gen" in text


def test_the_skill_tool_says_where_the_skills_files_are(tmp_path):
    """Two skills run a script that lives beside them; an agent reading one here has no directory otherwise."""
    from partcad_utils import agent_skills

    _, server = serve(tmp_path)
    text = body_text(call(server, "skill", {"name": "des-sketch-gen"}))
    directory = os.path.join(agent_skills.SKILLS_DIR, "des-sketch-gen")
    assert directory in text
    assert os.path.isfile(os.path.join(directory, "measure.py"))


@pytest.mark.parametrize(
    "name", ["des-part-gen", "pc-des-part-gen", "pc:des-part-gen", "/pc:des-part-gen", "/pc-des-part-gen"]
)
def test_a_skill_is_found_however_it_is_spelled(tmp_path, name):
    _, server = serve(tmp_path)
    result = call(server, "skill", {"name": name})
    assert not result.is_error
    assert "'pc-des-part-gen'" in body_text(result)


@pytest.mark.parametrize("name", ["gen-part", "pc-gen-part", "/pc:gen-part", "/pc-gen-part"])
def test_a_skill_is_found_by_its_former_name(tmp_path, name):
    """`/pc:gen-part` is in instructions written before the skills were named after their tab."""
    _, server = serve(tmp_path)
    result = call(server, "skill", {"name": name})
    assert not result.is_error
    assert "'pc-des-part-gen'" in body_text(result)


def test_every_former_name_is_of_a_skill_that_ships():
    from partcad_utils import agent_skills

    shipped = set(agent_skills.available_skills())
    assert set(agent_skills.FORMER_NAMES.values()) <= shipped
    assert not set(agent_skills.FORMER_NAMES) & shipped


def test_the_skill_tool_lists_the_skills_when_asked_for_none(tmp_path):
    from partcad_utils import agent_skills

    _, server = serve(tmp_path)
    listed = body(call(server, "skill"))["skills"]
    assert [entry["name"] for entry in listed] == ["pc-" + skill for skill in agent_skills.available_skills()]
    assert all(entry["summary"] for entry in listed)


def test_an_unknown_skill_is_a_failed_result_naming_the_real_ones(tmp_path):
    _, server = serve(tmp_path)
    result = call(server, "skill", {"name": "pc-nope"})
    assert result.is_error
    assert "pc-des-part-gen" in body(result)["error"]


def test_a_skill_is_a_resource_too(tmp_path):
    _, server = serve(tmp_path)

    async def read(client):
        templates = await client.list_resource_templates()
        return (
            [str(template.uri_template) for template in templates.resource_templates],
            await client.read_resource("partcad://skills/pc-des-render"),
        )

    templates, render = using(server, read)
    assert templates == ["partcad://skills/{name}"]
    assert "'pc-des-render'" in render.contents[0].text


def test_the_instructions_point_at_the_skills(tmp_path):
    text = mcp_server.instructions(Bridge(str(tmp_path)), PathScope([str(tmp_path)]))
    assert "skill tool" in text
    assert "pc-<skill>" in text


def body_text(result) -> str:
    assert isinstance(result.content[0], TextContent)
    return result.content[0].text


# --- A client that sends a request a word at a time ---------------------------


def using_as(server, client_name, body):
    """`using`, as the client `client_name` -- which is what decides how a skill prompt's arguments are shaped."""
    from mcp_types import Implementation

    async def main():
        async with Client(server, client_info=Implementation(name=client_name, version="1")) as client:
            return await body(client)

    return anyio.run(main)


def test_claude_code_is_told_of_an_argument_per_word(tmp_path):
    """Claude Code zips the words typed after a prompt's command onto its arguments and drops the rest."""
    _, server = serve(tmp_path)
    prompts = using_as(server, "claude-code", lambda client: client.list_prompts()).prompts

    skill = next(prompt for prompt in prompts if prompt.name == "pc-des-part-gen")
    names = [argument.name for argument in skill.arguments]
    assert names[0] == "request"
    assert len(names) == mcp_server.REQUEST_WORDS
    assert not any(argument.required for argument in skill.arguments)


def test_every_other_client_is_told_of_one(tmp_path):
    """Visual Studio Code asks for each argument in a box of its own; thirty-two boxes is not a prompt."""
    _, server = serve(tmp_path)
    for name in ("Visual Studio Code", "gemini-cli-mcp-client", "opencode"):
        prompts = using_as(server, name, lambda client: client.list_prompts()).prompts
        assert all([argument.name for argument in prompt.arguments] == ["request"] for prompt in prompts), name


def test_the_words_are_put_back_together_into_the_request(tmp_path):
    """What Claude Code sends for `/mcp__partcad__pc-des-interfaces-add //pub/x:bolt so it fits an M4 nut`."""
    _, server = serve(tmp_path)
    words = "//pub/x:bolt so it fits an M4 nut".split(" ")
    arguments = {"request": words[0], **{str(index + 1): word for index, word in enumerate(words) if index}}

    got = using_as(server, "claude-code", lambda client: client.get_prompt("pc-des-interfaces-add", arguments))

    text = got.messages[0].content.text
    assert "The request: //pub/x:bolt so it fits an M4 nut\n" in text
    assert "(`//pub/x:bolt so it fits an M4 nut`)" in text


def test_a_request_that_filled_every_word_says_it_may_go_on():
    words = {"request": "w1", **{str(index): "w%d" % index for index in range(2, mcp_server.REQUEST_WORDS + 1)}}

    joined = mcp_server.join_request(words)

    assert joined.startswith("w1 w2 w3 ")
    assert joined.endswith(" w%d ..." % mcp_server.REQUEST_WORDS)


def test_a_prompt_that_is_not_a_skill_is_not_reshaped(tmp_path):
    _, server = serve(tmp_path)

    @server.prompt(name="other")
    def other(value: str = "") -> str:
        return value

    prompts = using_as(server, "claude-code", lambda client: client.list_prompts()).prompts
    assert [argument.name for argument in next(p for p in prompts if p.name == "other").arguments] == ["value"]


def test_gemini_cli_is_told_the_request_is_required(tmp_path):
    """Gemini CLI fills only required arguments from what is typed after a command, and drops it otherwise."""
    _, server = serve(tmp_path)
    prompts = using_as(server, "gemini-cli-mcp-client", lambda client: client.list_prompts()).prompts

    skill = next(prompt for prompt in prompts if prompt.name == "pc-des-part-gen")
    assert [(argument.name, argument.required) for argument in skill.arguments] == [("request", True)]


def test_no_other_client_is_made_to_give_a_request(tmp_path):
    """Visual Studio Code would refuse to run `/pc-sys-setup` until something was typed into its box."""
    _, server = serve(tmp_path)
    for name in ("Visual Studio Code", "opencode", "claude-code"):
        prompts = using_as(server, name, lambda client: client.list_prompts()).prompts
        assert not any(argument.required for prompt in prompts for argument in prompt.arguments), name


# --- Operations: revisions, what changed, what uses what ---------------------

UNIFIED = "--- //@aaaaaaaa:cube\n+++ //:cube\n@@ -1 +1 @@\n-  cuboid: 10\n+  cuboid: 30\n"


def test_ops_rev_list_sends_what_pc_ops_rev_list_sends(tmp_path):
    """No object is the package, as 'pc ops rev list' with no OBJECT; an object says its kind when told."""
    daemon, server = serve(tmp_path, {"ops.rev.list": lambda params, emit: {"published": True, "revisions": []}})
    assert not call(server, "ops_rev_list").is_error
    call(server, "ops_rev_list", {"object": "frame", "kind": "assembly", "package": "//pkg", "after": "a" * 40})
    assert requests(daemon, "ops.rev.list") == [
        {"package": ".", "kind": "package", "limit": 100, "params": [], "context": "ctx-1"},
        {
            "package": "//pkg",
            "object": "frame",
            "kind": "assembly",
            "limit": 100,
            "params": [],
            "after": "a" * 40,
            "context": "ctx-1",
        },
    ]


def test_ops_rev_diff_is_the_unified_diff_and_not_the_side_by_side_rows(tmp_path):
    """The comparison comes back as the unified diff, as text of its own; the IDE's rows are left out."""
    answer = {"from": "v1", "to": "STAGED", "same": False, "rows": [{"tag": "equal"}], "unified": UNIFIED}
    daemon, server = serve(tmp_path, {"ops.rev.diff": lambda params, emit: answer})

    result = call(server, "ops_rev_diff", {"from_state": "v1", "to_state": "STAGED", "object": "cube", "lines": 1})

    assert not result.is_error
    (request,) = requests(daemon, "ops.rev.diff")
    assert request == {
        "package": None,
        "object": "cube",
        "params": [],
        "lines": 1,
        "from": "v1",
        "to": "STAGED",
        "context": "ctx-1",
    }
    reply = body(result)
    assert reply["result"] == {"from": "v1", "to": "STAGED", "same": False}
    assert result.content[1].text == UNIFIED


def test_ops_rev_diff_of_nothing_changed_says_so(tmp_path):
    answer = {"from": "HEAD", "to": "WORKTREE", "same": True, "rows": [], "unified": ""}
    daemon, server = serve(tmp_path, {"ops.rev.diff": lambda params, emit: answer})

    result = call(server, "ops_rev_diff")

    assert requests(daemon, "ops.rev.diff")[0]["kind"] == "package"
    assert result.content[1].text == "No change from HEAD to WORKTREE."


def test_ops_rev_diff_of_a_change_its_declaration_does_not_show_lists_what_changed(tmp_path):
    answer = {
        "from": "HEAD",
        "to": "STAGED",
        "same": False,
        "rows": [],
        "unified": "",
        "sources": [{"path": "cube.py", "how": "modified"}],
    }
    daemon, server = serve(tmp_path, {"ops.rev.diff": lambda params, emit: answer})

    result = call(server, "ops_rev_diff", {"object": "cube", "to_state": "STAGED"})

    assert result.content[1].text == "modified cube.py"


def test_ops_deps_update_of_everything_takes_no_narrower_scope(tmp_path):
    daemon, server = serve(tmp_path, {"ops.deps.update": lambda params, emit: {}})

    result = call(server, "ops_deps_update", {"all": True, "package": "//lib"})

    assert result.is_error and "'all'" in body(result)["error"]
    assert requests(daemon, "ops.deps.update") == []


def test_ops_rev_status_and_stage_ask_about_the_subject(tmp_path):
    daemon, server = serve(
        tmp_path,
        {"ops.rev.status": lambda params, emit: {"staged": []}, "ops.rev.stage": lambda params, emit: {"staged": []}},
    )

    call(server, "ops_rev_status", {"object": "bracket"})
    call(server, "ops_rev_stage", {"package": "//lib"})

    assert requests(daemon, "ops.rev.status") == [{"package": None, "object": "bracket", "context": "ctx-1"}]
    assert requests(daemon, "ops.rev.stage") == [{"package": "//lib", "kind": "package", "context": "ctx-1"}]


def test_ops_rev_new_signs_with_the_user_s_git_identity_and_agrees_to_nothing_unless_told(tmp_path, monkeypatch):
    import partcad_utils.git_identity as git_identity

    monkeypatch.setattr(git_identity, "identity", lambda directory=None: {"name": "Ann", "email": "ann@example.com"})
    daemon, server = serve(tmp_path, {"ops.rev.new": lambda params, emit: {"short": "c" * 8}})

    call(server, "ops_rev_new", {"message": "Bracket", "object": "bracket", "expect_index": "d" * 40})
    call(server, "ops_rev_new", {"message": "All", "include_others": True, "yes": True, "skip_checks": True})

    first, second = requests(daemon, "ops.rev.new")
    assert first["author"] == {"name": "Ann", "email": "ann@example.com"}
    assert first["expect_index"] == "d" * 40
    assert (first["include_others"], first["yes"], first["skip_checks"]) == (False, False, False)
    assert (second["include_others"], second["yes"], second["skip_checks"]) == (True, True, True)
    assert second["kind"] == "package"


def test_ops_deps_tools_send_what_pc_ops_deps_sends(tmp_path):
    answers = {method: (lambda params, emit: {}) for method in ("ops.deps.add", "ops.deps.remove", "ops.deps.update")}
    daemon, server = serve(tmp_path, answers)

    call(server, "ops_deps_add", {"name": "std", "location": "https://x/std.git", "track": "main"})
    call(server, "ops_deps_add", {"name": "std", "location": "https://x/std.tgz", "rel_path": "pkg"})
    # '--replace', which a dependency of that name declared already needs.
    call(server, "ops_deps_add", {"name": "std", "location": "../std", "replace": True})
    call(server, "ops_deps_remove", {"name": "std", "package": "//lib"})
    call(server, "ops_deps_update", {"names": ["std"]})
    call(server, "ops_deps_update", {"all": True})
    call(server, "ops_deps_update", {"all": True, "recursive": True})

    assert requests(daemon, "ops.deps.add") == [
        {"package": ".", "name": "std", "location": "https://x/std.git", "track": "main", "context": "ctx-1"},
        {"package": ".", "name": "std", "location": "https://x/std.tgz", "relPath": "pkg", "context": "ctx-1"},
        {"package": ".", "name": "std", "location": "../std", "replace": True, "context": "ctx-1"},
    ]
    assert requests(daemon, "ops.deps.remove") == [{"package": "//lib", "name": "std", "context": "ctx-1"}]
    assert requests(daemon, "ops.deps.update") == [
        {"package": ".", "names": ["std"], "context": "ctx-1"},
        {"all": True, "context": "ctx-1"},
        {"all": True, "recursive": True, "context": "ctx-1"},
    ]


def test_ops_used_by_and_ops_impact_send_what_their_commands_send(tmp_path):
    daemon, server = serve(
        tmp_path,
        {"ops.used_by": lambda params, emit: {"objects": []}, "ops.impact": lambda params, emit: {"affects": []}},
    )

    call(server, "ops_used_by", {"object": "cube", "load": True})
    call(server, "ops_used_by", {"package": "//lib@v1"})
    call(server, "ops_impact", {"from_state": "HEAD", "to_state": "STAGED", "measure": True})

    assert requests(daemon, "ops.used_by") == [
        {"package": None, "object": "cube", "params": [], "load": True, "context": "ctx-1"},
        {"package": "//lib@v1", "kind": "package", "params": [], "load": False, "context": "ctx-1"},
    ]
    assert requests(daemon, "ops.impact") == [
        {
            "package": ".",
            "kind": "package",
            "measure": True,
            "test": False,
            "load": False,
            "from": "HEAD",
            "to": "STAGED",
            "context": "ctx-1",
        }
    ]


def test_ops_summary_asks_for_the_views_and_their_summary(tmp_path):
    daemon, server = serve(tmp_path, {"ops.views": lambda params, emit: {"views": []}})

    call(server, "ops_summary", {"object": "frame"})

    assert requests(daemon, "ops.views") == [{"package": None, "object": "frame", "summary": True, "context": "ctx-1"}]


# --- Comments ----------------------------------------------------------------


def test_comment_list_asks_what_pc_comment_list_asks(tmp_path):
    daemon, server = serve(tmp_path, {"comment.list": lambda params, emit: {"objects": {}}})
    call(server, "comment_list", {"object": "bracket", "kind": "color"})
    call(server, "comment_list", {})
    first, package = requests(daemon, "comment.list")
    assert (first["object"], first["kind"]) == ("bracket", "color")
    assert "object" not in package


def test_comment_add_is_signed_with_the_users_git_name_here(tmp_path, monkeypatch):
    from partcad_utils import comments

    monkeypatch.setattr(comments, "author", lambda directory=None: "Ada Lovelace")
    (tmp_path / "photos").mkdir()
    daemon, server = serve(tmp_path, {"comment.add": lambda params, emit: {"thread": 0}})
    result = call(
        server,
        "comment_add",
        {
            "object": "bracket",
            "text": "Too *thin*.",
            "ref": 'faces(">Z")',
            "thread": 2,
            "attachments": ["photos/crack.jpg"],
        },
    )
    assert body(result)["ok"] is True
    (request,) = requests(daemon, "comment.add")
    assert (request["name"], request["text"], request["ref"], request["thread"]) == (
        "Ada Lovelace",
        "Too *thin*.",
        'faces(">Z")',
        2,
    )
    # Absolute, as the CLI sends it: the daemon writes it relative to the package.
    assert request["attachments"] == [str(tmp_path.resolve() / "photos" / "crack.jpg")]


def test_comment_add_signs_with_the_name_it_is_given_and_refuses_to_sign_with_none(tmp_path, monkeypatch):
    from partcad_utils import comments

    monkeypatch.setattr(comments, "author", lambda directory=None: None)
    daemon, server = serve(tmp_path, {"comment.add": lambda params, emit: {"thread": 0}})
    refused = body(call(server, "comment_add", {"text": "x"}))
    assert refused["ok"] is False and "git" in refused["error"]
    assert requests(daemon, "comment.add") == []
    call(server, "comment_add", {"text": "x", "author": "Grace Hopper"})
    (request,) = requests(daemon, "comment.add")
    assert request["name"] == "Grace Hopper"
    assert "object" not in request


def test_comment_add_attaches_nothing_outside_what_the_agent_may_reach(tmp_path, monkeypatch):
    from partcad_utils import comments

    monkeypatch.setattr(comments, "author", lambda directory=None: "Ada")
    daemon, server = serve(tmp_path, {"comment.add": lambda params, emit: {"thread": 0}})
    refused = body(call(server, "comment_add", {"text": "x", "attachments": ["/etc/passwd"]}))
    assert refused["ok"] is False
    assert requests(daemon, "comment.add") == []


def test_execute_signs_a_comment_as_comment_add_does(tmp_path, monkeypatch):
    from partcad_utils import comments

    monkeypatch.setattr(comments, "author", lambda directory=None: "Ada Lovelace")
    daemon, server = serve(tmp_path, {"comment.add": lambda params, emit: {"thread": 0}})
    call(server, "execute", {"method": "comment.add", "params": {"object": "bracket", "text": "x"}})
    call(server, "execute", {"method": "comment.add", "params": {"text": "y", "name": "Grace Hopper"}})
    signed, named = requests(daemon, "comment.add")
    assert signed["name"] == "Ada Lovelace"
    assert named["name"] == "Grace Hopper"


# --- PartCAD's own defects ---------------------------------------------------

_TRACEBACK = """Traceback (most recent call last):
  File "/x/partcad/shape.py", line 3, in render_png
KeyError: 'width'
"""


def test_an_exception_partcad_did_not_expect_points_at_its_issue(tmp_path):
    def crashing(params, emit):
        raise DaemonError({"code": -32603, "message": "'width'", "data": {"traceback": _TRACEBACK}})

    _, server = serve(tmp_path, {"bom": crashing})
    defect = body(call(server, "bom", {"object": "box"}))["partcad_defect"]
    assert defect["signature"] == mcp_server.issues.signature("'width'", _TRACEBACK)
    assert defect["method"] == "bom" and "known_issues" in defect["next"]


def test_an_error_the_package_caused_is_not_partcads_defect(tmp_path):
    def refusing(params, emit):
        raise DaemonError({"code": -32002, "message": "Part //pkg:nope is not found"})

    _, server = serve(tmp_path, {"bom": refusing})
    assert "partcad_defect" not in body(call(server, "bom", {"object": "nope"}))


# --- A workspace mounted read-only ---------------------------------------------

_EROFS = "[Errno 30] Read-only file system: '/workspace/partcad.yaml'"


@pytest.fixture
def outside_the_image(monkeypatch):
    monkeypatch.delenv(app_image.MANAGED_BY_ENV, raising=False)


def test_a_write_a_read_only_mount_refused_is_said_so_and_not_called_partcads_defect(tmp_path, outside_the_image):
    """The daemon passes the OSError on as an exception it did not expect: the shape of a defect, in the mount."""

    def refused(params, emit):
        raise DaemonError({"code": -32603, "message": _EROFS, "data": {"traceback": "OSError: " + _EROFS}})

    _, server = serve(tmp_path, {"bom": refused})
    reply = body(call(server, "bom", {"object": "box"}))
    assert reply["ok"] is False and reply["error"] == _EROFS
    assert "partcad_defect" not in reply
    assert "not a defect" in reply["read_only"] and "tell the user" in reply["read_only"]
    assert "MCP_GATEWAY" not in reply["read_only"], "nothing says this is Docker's gateway"


def test_a_read_only_mount_an_error_line_reports_is_said_so(tmp_path, outside_the_image):
    """A wrapper's write fails in the sandbox, and reaches the agent as an error line rather than an exception."""

    def refused(params, emit):
        emit("log", log(40, "Export of //pkg:box failed: " + _EROFS))
        return None

    _, server = serve(tmp_path, {"qual.run": refused})
    assert "read_only" in body(call(server, "qual_test", {"object": "box"}))


def test_in_the_image_the_advice_names_what_docker_mounted_it_read_only(tmp_path, monkeypatch):
    monkeypatch.setenv(app_image.MANAGED_BY_ENV, app_image.MANAGED_BY_IMAGE)

    def refused(params, emit):
        raise DaemonError({"code": -32603, "message": _EROFS})

    _, server = serve(tmp_path, {"bom": refused})
    advice = body(call(server, "bom", {"object": "box"}))["read_only"]
    assert "MCP_GATEWAY_DOCKER_BIND_ALLOW_WRITABLE_PATHS" in advice and "docker mcp gateway run" in advice


def test_other_failures_carry_no_read_only_advice(tmp_path):
    def crashing(params, emit):
        raise DaemonError({"code": -32603, "message": "'width'", "data": {"traceback": _TRACEBACK}})

    _, server = serve(tmp_path, {"bom": crashing})
    assert "read_only" not in body(call(server, "bom", {"object": "box"}))


def test_a_read_only_workspace_is_in_the_instructions_naming_only_real_tools(tmp_path, monkeypatch):
    """Told at the start, an agent does not spend a call finding out, nor edits files it cannot save."""
    assert mcp_server.read_only(str(tmp_path)) is False
    plain = mcp_server.instructions(Bridge(str(tmp_path)), PathScope([str(tmp_path)]))
    assert "read-only" not in plain

    monkeypatch.setattr(mcp_server, "read_only", lambda path: path == Bridge(str(tmp_path)).root)
    text = mcp_server.instructions(Bridge(str(tmp_path)), PathScope([str(tmp_path)]))
    assert "read-only file system" in text
    _, server = serve(tmp_path)
    names = {tool.name for tool in using(server, lambda client: client.list_tools()).tools}
    for word in re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", text):
        assert word in names, word


@pytest.mark.skipif(not hasattr(os, "statvfs"), reason="POSIX asks a mount whether it is read-only; Windows cannot")
def test_read_only_asks_the_mount(tmp_path, monkeypatch):
    class Mounted:
        f_flag = os.ST_RDONLY

    monkeypatch.setattr(os, "statvfs", lambda path: Mounted())
    assert mcp_server.read_only(str(tmp_path)) is True
    assert mcp_server.read_only(str(tmp_path / "missing")) is True, "statvfs is the one asked"

    def gone(path):
        raise FileNotFoundError(path)

    monkeypatch.setattr(os, "statvfs", gone)
    assert mcp_server.read_only(str(tmp_path)) is False


def test_known_issues_is_the_search_and_a_refusal_is_a_result(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(mcp_server.issues, "search", lambda *args: asked.append(args) or {"issues": []})
    _, server = serve(tmp_path)
    assert body(call(server, "known_issues", {"signature": "pc-sig:000000000000"})) == {"ok": True, "issues": []}
    assert asked == [("pc-sig:000000000000", None, str(tmp_path))]

    def unavailable(*args):
        raise mcp_server.issues.Unavailable("PartCAD is offline")

    call(server, "known_issues", {"error": "KeyError: 'w'"})
    assert asked[-1] == (mcp_server.issues.signature("KeyError: 'w'"), "KeyError: 'w'", str(tmp_path))
    # The same signature the shell's 'pc system issue search' works out from the same error and traceback.
    call(server, "known_issues", {"error": "'width'", "traceback": _TRACEBACK})
    assert asked[-1] == (mcp_server.issues.signature("'width'", _TRACEBACK), "'width'", str(tmp_path))
    call(server, "known_issues", {"traceback": _TRACEBACK})
    assert asked[-1] == (mcp_server.issues.signature(None, _TRACEBACK), "KeyError: 'width'", str(tmp_path))

    monkeypatch.setattr(mcp_server.issues, "search", unavailable)
    result = call(server, "known_issues", {"error": "x"})
    assert result.is_error and body(result)["error"] == "PartCAD is offline"


def test_a_draft_names_the_daemons_version_and_the_agent(tmp_path, monkeypatch):
    drafted = []
    monkeypatch.setattr(mcp_server.issues, "draft", lambda *args, **kwargs: drafted.append(kwargs) or {"title": "t"})
    _, server = serve(tmp_path, {"version": lambda params, emit: {"partcad": "9.9.9"}})
    assert body(call(server, "draft_issue", {"error": "KeyError: 'w'"})) == {"ok": True, "title": "t"}
    assert drafted[0]["daemon"] == "9.9.9" and drafted[0]["workspace"] == str(tmp_path)


def test_record_issue_remembers_on_this_machine(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    _, server = serve(tmp_path)
    reply = body(call(server, "record_issue", {"signature": "pc-sig:0123456789ab", "issue": 5}))
    assert reply["issue"] == 5 and mcp_server.issues.recorded("pc-sig:0123456789ab")["action"] == "filed"


def test_the_instructions_say_nothing_of_issues_when_the_user_said_off(tmp_path, monkeypatch):
    from partcad_utils.user_config import user_config

    workspace = (Bridge(str(tmp_path)), PathScope([str(tmp_path)]))
    monkeypatch.setattr(user_config, "agent_issues", "auto")
    assert "known_issues" in mcp_server.instructions(*workspace)
    monkeypatch.setattr(user_config, "agent_issues", "off")
    assert "known_issues" not in mcp_server.instructions(*workspace)
    assert mcp_server._defect("bom", mcp_server.CallFailed("x", None, -32603, None)) is None


def test_the_issue_tools_refuse_as_results(tmp_path, monkeypatch):
    from partcad_utils.user_config import user_config

    _, server = serve(tmp_path)
    assert call(server, "known_issues", {}).is_error
    assert call(server, "record_issue", {"signature": "nope", "issue": 1}).is_error
    monkeypatch.setattr(user_config, "agent_issues", "off")
    result = call(server, "draft_issue", {"error": "x"})
    assert result.is_error and "'agentIssues' is 'off'" in body(result)["error"]


def test_qual_test_sends_the_implementation_parameters_as_pc_qual_test_does(tmp_path):
    """'impl_params' is '-I': the same '<name>=<value>' list, beside the object's own 'params'."""
    daemon, server = serve(tmp_path, {"qual.run": lambda params, emit: None})
    call(server, "qual_test", {"object": "box", "params": {"width": 10}, "impl_params": {"fea.mesh_size": 0.02}})
    (request,) = requests(daemon, "qual.run")
    assert request["params"] == ["width=10"]
    # The mapping, typed: the daemon reads it as it reads the list 'pc' sends.
    assert request["impl_params"] == {"fea.mesh_size": 0.02}


def test_qual_test_without_implementation_parameters_sends_none(tmp_path):
    daemon, server = serve(tmp_path, {"qual.run": lambda params, emit: None})
    call(server, "qual_test", {"object": "box"})
    (request,) = requests(daemon, "qual.run")
    assert "impl_params" not in request


def test_cae_sends_what_pc_cae_json_sends(tmp_path):
    daemon, server = serve(tmp_path, {"cae.analyze": lambda params, emit: {"findings": [], "ok": True}})
    result = call(
        server,
        "cae",
        {
            "analysis": "fea",
            "object": "bracket",
            "scenario": "loaded",
            "params": {"length": 30},
            "impl_params": {"mesh_size": 0.02, "self_weight": False},
        },
    )
    assert not result.is_error
    (request,) = requests(daemon, "cae.analyze")
    assert request["analysis"] == "fea"
    assert (request["object"], request["scenario"]) == ("bracket", "loaded")
    assert request["params"] == ["length=30"]
    assert request["impl_params"] == {"mesh_size": 0.02, "self_weight": False}
    assert request["implementation"] is None
    assert request["json"] is True


def test_cae_sends_the_analysis_of_a_print_like_any_other_and_reports_its_verdict(tmp_path):
    out = {"analysis": "warpage", "features": [{"feature": "edge:7", "within": False}], "ok": False}
    daemon, server = serve(tmp_path, {"cae.analyze": lambda params, emit: out})
    result = call(server, "cae", {"analysis": "warpage", "object": "bracket-printed"})
    assert result.is_error
    (request,) = requests(daemon, "cae.analyze")
    assert (request["analysis"], request["object"], request["scenario"]) == ("warpage", "bracket-printed", None)


def test_cae_params_sends_what_pc_cae_params_json_sends(tmp_path):
    answer = {"analysis": "cfd", "implementation": "//pkg:cfd", "parameters": [{"name": "viscosity"}]}
    daemon, server = serve(tmp_path, {"cae.params": lambda params, emit: answer})
    result = call(server, "cae_params", {"analysis": "cfd", "implementation": "//pkg:cfd"})
    assert not result.is_error
    (request,) = requests(daemon, "cae.params")
    assert (request["analysis"], request["implementation"], request["json"]) == ("cfd", "//pkg:cfd", True)
    assert request["object"] is None


def test_cae_info_sends_what_pc_cae_info_json_sends(tmp_path):
    daemon, server = serve(tmp_path, {"cae.info": lambda params, emit: {"analysis": "fea"}})
    result = call(server, "cae_info", {"analysis": "fea", "object": "bracket", "scenario": "loaded"})
    assert not result.is_error
    (request,) = requests(daemon, "cae.info")
    assert (request["analysis"], request["object"], request["scenario"], request["json"]) == (
        "fea",
        "bracket",
        "loaded",
        True,
    )


@pytest.mark.parametrize("tool, method", [("sim_info", "sim.info"), ("sim_params", "sim.params")])
def test_the_sim_tools_send_what_pc_sim_sends(tmp_path, tool, method):
    daemon, server = serve(tmp_path, {method: lambda params, emit: {"engine": "//p:mujoco"}})
    result = call(server, tool, {"object": "stack", "kind": "scene", "simulation": "stands"})
    assert not result.is_error
    (request,) = requests(daemon, method)
    assert (request["object"], request["simulation"], request["scene"], request["assembly"]) == (
        "stack",
        "stands",
        True,
        False,
    )
    assert request["engine"] is None and request["json"] is True


@pytest.mark.parametrize("tool", ["sim_info", "sim_params"])
def test_a_sim_tool_with_neither_engine_nor_object_is_refused_without_asking(tmp_path, tool):
    daemon, server = serve(tmp_path, {})
    result = call(server, tool, {})
    assert result.is_error
    assert "Name an engine, or an object that declares a simulation" in body(result)["error"]
    assert daemon.calls == [] or all(name != "sim.info" and name != "sim.params" for name, _ in daemon.calls)


def test_params_sends_what_pc_params_json_sends(tmp_path):
    daemon, server = serve(tmp_path, {"params.object": lambda params, emit: {"parameters": []}})
    result = call(server, "params", {"object": "bolt", "kind": "assembly"})
    assert not result.is_error
    (request,) = requests(daemon, "params.object")
    assert (request["object"], request["assembly"], request["json"]) == ("bolt", True, True)


@pytest.mark.parametrize(
    "answer, ok",
    [
        ({"ok": True, "findings": [], "failed": 0}, True),
        ({"ok": False, "findings": [{"message": "too thin"}], "failed": 0}, False),
        ({"ok": False, "findings": [], "failed": 1}, False),
    ],
)
def test_cae_is_not_ok_when_the_analysis_found_something(tmp_path, answer, ok):
    """A finding is the answer "no", as it is to 'pc cae', which exits non-zero on one."""
    _, server = serve(tmp_path, {"cae.analyze": lambda params, emit: answer})
    result = call(server, "cae", {"analysis": "fea", "object": "bracket"})
    assert result.is_error is (not ok)
    assert body(result)["ok"] is ok


def test_an_array_of_arrays_reaches_the_daemon_whole(tmp_path):
    daemon, server = serve(tmp_path, {"cae.analyze": lambda params, emit: {"ok": True}})
    call(server, "cae", {"analysis": "fea", "object": "b", "impl_params": {"tensor": [[2, 0], [0, 2]]}})
    (request,) = requests(daemon, "cae.analyze")
    assert request["impl_params"] == {"tensor": [[2, 0], [0, 2]]}


# --- Q3 of the review of stage 3 part A: the verbs, and the files beside --------------


def test_the_render_tool_is_asked_as_pc_design_render_asks_held_to_its_verb(tmp_path):
    """'render.inline' with no verb answered with whatever the type was; the 'render' tool is 'pc design render'."""
    daemon, server = serve(tmp_path, {"design.render": rendered("png", PNG)})

    result = call(server, "render", {"object": "box"})

    assert not result.is_error, result.content[0].text
    (request,) = requests(daemon, "design.render")
    assert request["verb"] == "render" and request["inline"] is True
    assert requests(daemon, "render.inline") == []


@pytest.mark.parametrize(
    "arguments",
    [{"format": "step", "path": "out/box.step"}, {"format": "png", "path": "out/box.png"}],
    ids=["an export type", "a render-only type"],
)
def test_the_export_tool_is_pc_export_any_type_as_the_object_s_data_and_no_credit_line(tmp_path, arguments):
    """S7, the owner's ruling: a thing called export never adds the line - 'pc export', not 'pc design render'."""
    daemon, server = serve(tmp_path, {"render.inline": rendered(arguments["format"], PNG)})

    result = call(server, "export", {"object": "box", **arguments})

    assert not result.is_error, result.content[0].text
    (request,) = requests(daemon, "render.inline")
    assert request["as_export"] is True and request["inline"] is True
    assert "verb" not in request
    assert requests(daemon, "design.export") == [] and requests(daemon, "design.render") == []


def test_the_export_tool_has_no_render_flag_and_draws_no_overlay(tmp_path):
    """A render is asked of the 'render' tool, with its overlays and the line."""
    _, server = serve(tmp_path)
    tools = {tool.name: tool for tool in using(server, lambda client: client.list_tools()).tools}
    properties = tools["export"].input_schema["properties"]
    assert "render" not in properties
    assert not [key for key in properties if key.startswith("with_")]
    assert "credit" in tools["export"].description and "'render' tool" in tools["export"].description


def test_a_daemon_from_before_the_design_methods_is_asked_the_older_one_with_the_same_request(tmp_path):
    daemon, server = serve(tmp_path, {"render.inline": rendered("png", PNG)})

    result = call(server, "render", {"object": "box"})

    assert not result.is_error, result.content[0].text
    (request,) = requests(daemon, "render.inline")
    assert request["inline"] is True and request["verb"] == "render"


def test_a_refusal_of_the_design_method_is_not_retried_as_the_older_one(tmp_path):
    from partcad_client.client import DaemonError

    def refuse(params, emit):
        raise DaemonError(
            {"code": -32002, "message": "'step' is an export type, not a render one: pc design export -t step"}
        )

    daemon, server = serve(tmp_path, {"design.render": refuse, "render.inline": rendered("step", b"ISO-10303-21;")})

    reply = body(call(server, "render", {"object": "box", "format": "step"}))

    assert reply["ok"] is False and "pc design export -t step" in json.dumps(reply)
    assert requests(daemon, "render.inline") == []


def _with_beside(beside):
    def answer(params, emit):
        produced = rendered("gltf", b'{"buffers": [{"uri": "box.bin"}]}')(params, emit)
        produced["filename"] = "box.gltf"
        produced["beside"] = beside
        return produced

    return answer


def test_an_export_writes_the_files_its_type_writes_beside_it(tmp_path):
    """Only the '.gltf' was written, naming a '.bin' that was not there."""
    beside = [{"name": "box.bin", "content": b"\x00\x01"}, {"name": "textures/a.png", "content": PNG}]
    _, server = serve(tmp_path, {"render.inline": _with_beside(beside)})

    reply = body(call(server, "export", {"object": "box", "format": "gltf", "path": "out/model.gltf"}))

    assert reply["ok"] is True, reply
    assert (tmp_path / "out" / "model.gltf").read_bytes() == b'{"buffers": [{"uri": "box.bin"}]}'
    assert (tmp_path / "out" / "box.bin").read_bytes() == b"\x00\x01"
    assert (tmp_path / "out" / "textures" / "a.png").read_bytes() == PNG
    assert [item["path"] for item in reply["result"]["beside"]] == ["out/box.bin", "out/textures/a.png"]


@pytest.mark.parametrize("name", ["../escaped.bin", "/etc/passwd", "a//b", "nul.bin", "x\nWrote y", 3])
def test_a_name_beside_that_could_lead_anywhere_else_is_refused_and_nothing_is_written(tmp_path, name):
    beside = [{"name": "box.bin", "content": b"ok"}, {"name": name, "content": b"escaped"}]
    _, server = serve(tmp_path, {"render.inline": _with_beside(beside)})

    reply = body(call(server, "export", {"object": "box", "format": "gltf", "path": "out/model.gltf"}))

    assert reply["ok"] is False
    assert not (tmp_path / "out").exists() and not (tmp_path / "escaped.bin").exists()


# --- One tool per command that writes a file (docs/design/export-and-render.md, section 9) -----------------


def exported(stem, name, data, whole=False):
    """What 'cae.export', 'cae.render', 'qual.sim.export' and 'qual.sim.render' answer: one entry per run."""
    return lambda params, emit: {
        "object": "//pkg:bracket",
        "format": params["format"],
        "extension": params["format"],
        "exports": [{"stem": stem, "whole": whole, "files": [{"name": name, "content": data}]}],
        "failed": [],
    }


def routed(name, data):
    return lambda params, emit: {
        "routes": [
            {
                "object": "//pkg:panel",
                "stats": {"passes": 2},
                "warnings": [],
                "files": [{"name": name, "content": data}],
            }
        ],
        "failed": [],
    }


# Every path parameter a request could carry to the daemon: none of these tools sends one (specification 20).
_NO_PATHS = ("path", "output_dir", "filepath")


def _sent_no_path(daemon):
    for method, params in daemon.calls:
        if method == "context.create":
            continue
        assert not any(key in (params or {}) for key in _NO_PATHS), (method, params)


def test_design_render_is_pc_design_render_held_to_its_verb_and_sends_only_what_was_given(tmp_path):
    daemon, server = serve(tmp_path, {"design.render": rendered("png", PNG)})
    result = call(
        server, "design_render", {"object": "box", "view": "front", "size": "640x480", "credit": False, "turn": "30"}
    )
    assert not result.is_error
    assert isinstance(result.content[1], ImageContent) and base64.b64decode(result.content[1].data) == PNG
    (sent,) = requests(daemon, "design.render")
    assert sent == {
        "package": None,
        "object": "box",
        "format": "png",
        "verb": "render",
        "inline": True,
        "view": "front",
        # Read as '--turn 30' reads it: degrees about Z (review Q1), never the text the daemon refuses.
        "turn": [0.0, 0.0, 30.0],
        "size": "640x480",
        "credit": False,
        "context": "ctx-1",
    }
    _sent_no_path(daemon)


def test_design_render_falls_back_to_render_inline_as_pc_design_falls_back(tmp_path):
    daemon, server = serve(tmp_path, {"render.inline": rendered("png", PNG)})
    assert not call(server, "design_render", {"object": "box"}).is_error
    asked = [method for method, _ in daemon.calls if method not in ("context.create", "output.formats")]
    assert asked == ["design.render", "render.inline"]


def test_a_video_asked_for_without_a_path_says_to_give_one_and_writes_nothing(tmp_path):
    _, server = serve(tmp_path, {"design.render": rendered("webm", b"\x1aE\xdf\xa3")})
    result = call(server, "design_render", {"object": "box", "format": "webm"})
    assert result.is_error
    reply = body(result)
    assert "give a 'path' in the workspace" in reply["error"]
    assert list(tmp_path.iterdir()) == []


def test_design_export_writes_the_file_and_what_its_type_writes_beside_it(tmp_path):
    def gltf(params, emit):
        answer = rendered("gltf", b"{}")(params, emit)
        answer["beside"] = [{"name": "box.bin", "content": b"\0\1"}]
        return answer

    daemon, server = serve(tmp_path, {"design.export": gltf})
    reply = body(call(server, "design_export", {"object": "box", "format": "gltf", "path": "out/"}))
    assert reply["ok"] is True
    assert [item["path"] for item in reply["result"]["written"]] == ["out/box.gltf", "out/box.bin"]
    assert (tmp_path / "out" / "box.bin").read_bytes() == b"\0\1"
    assert requests(daemon, "design.export")[0]["verb"] == "export"
    _sent_no_path(daemon)


@pytest.mark.parametrize(
    "tool, arguments",
    [
        ("design_export", {"object": "box", "format": "step"}),
        ("design_render", {"object": "box"}),
        ("design_cam", {"object": "panel"}),
        ("cae_export", {"object": "bracket", "format": "inp"}),
        ("cae_render", {"object": "bracket"}),
        ("qual_sim_export", {"object": "block", "format": "yaml"}),
        ("qual_sim_render", {"object": "block"}),
    ],
)
@pytest.mark.parametrize("path", ["/etc", "../out", ".git/out"])
def test_every_tool_refuses_a_path_outside_the_workspace_and_asks_nothing(tmp_path, tool, arguments, path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    daemon, server = serve(workspace)
    result = call(server, tool, {**arguments, "path": path})
    assert result.is_error
    assert daemon.calls == []


def test_design_export_refuses_a_name_the_daemon_gives_that_leads_out(tmp_path):
    def evil(params, emit):
        answer = rendered("gltf", b"{}")(params, emit)
        answer["beside"] = [{"name": "../../evil.bin", "content": b"x"}]
        return answer

    _, server = serve(tmp_path, {"design.export": evil})
    result = call(server, "design_export", {"object": "box", "format": "gltf", "path": "out/"})
    assert result.is_error
    assert not (tmp_path / "out").exists() and not (tmp_path.parent / "evil.bin").exists()


def test_design_cam_asks_for_the_route_inline_and_writes_it_into_the_directory(tmp_path):
    daemon, server = serve(tmp_path, {"cam.route": routed("panel.nc", b"G0 X0\n")})
    reply = body(call(server, "design_cam", {"object": "panel", "path": "routes", "machine": "router"}))
    assert reply["ok"] is True
    assert reply["result"]["routes"] == [
        {"object": "//pkg:panel", "stats": {"passes": 2}, "warnings": [], "path": "routes/panel.nc", "bytes": 6}
    ]
    assert (tmp_path / "routes" / "panel.nc").read_bytes() == b"G0 X0\n"
    (sent,) = requests(daemon, "cam.route")
    assert sent["inline"] is True and sent["machine"] == "router"
    _sent_no_path(daemon)


def test_design_cam_refuses_a_route_name_that_is_no_file_name(tmp_path):
    _, server = serve(tmp_path, {"cam.route": routed("../panel.nc", b"x")})
    result = call(server, "design_cam", {"object": "panel", "path": "routes"})
    assert result.is_error and not (tmp_path / "panel.nc").exists()


def test_cae_export_sends_what_pc_cae_export_sends_and_writes_as_it_writes(tmp_path):
    daemon, server = serve(tmp_path, {"cae.export": exported("bracket.fea.loaded", "job.inp", b"*NODE")})
    reply = body(
        call(
            server,
            "cae_export",
            {
                "object": "bracket",
                "format": "inp",
                "analyses": ["fea"],
                "scenario": "loaded",
                "impl_params": {"mesh_size": 2},
                "path": "out",
            },
        )
    )
    assert reply["ok"] is True
    assert [item["path"] for item in reply["result"]["written"]] == ["out/bracket.fea.loaded.inp"]
    assert (tmp_path / "out" / "bracket.fea.loaded.inp").read_bytes() == b"*NODE"
    (sent,) = requests(daemon, "cae.export")
    assert (sent["analyses"], sent["scenario"], sent["format"]) == (["fea"], "loaded", "inp")
    assert sent["impl_params"] == {"mesh_size": 2}
    _sent_no_path(daemon)


def test_a_run_s_whole_directory_is_written_under_its_place(tmp_path):
    _, server = serve(tmp_path, {"cae.export": exported("bracket.fea.loaded", "system/controlDict", b"x", whole=True)})
    reply = body(call(server, "cae_export", {"object": "bracket", "format": "case", "path": "out"}))
    assert reply["result"]["written"][0]["path"] == "out/bracket.fea.loaded.case/system/controlDict"


def test_cae_export_refuses_a_stem_that_leads_out(tmp_path):
    _, server = serve(tmp_path, {"cae.export": exported("../../bracket", "job.inp", b"x")})
    result = call(server, "cae_export", {"object": "bracket", "format": "inp", "path": "out"})
    assert result.is_error and not (tmp_path / "out").exists()


def test_cae_render_without_a_path_shows_each_picture(tmp_path):
    daemon, server = serve(tmp_path, {"cae.render": exported("bracket.fea.loaded", "render.png", PNG)})
    result = call(server, "cae_render", {"object": "bracket", "field": "von_mises", "range": "allowable", "step": 2})
    assert not result.is_error
    assert isinstance(result.content[1], ImageContent)
    (sent,) = requests(daemon, "cae.render")
    assert (sent["field"], sent["range"], sent["step"], sent["format"]) == ("von_mises", "allowable", 2, "png")
    assert "credit" not in sent and "deformation" not in sent
    assert list(tmp_path.iterdir()) == []


def test_a_render_with_a_failed_run_is_not_ok(tmp_path):
    def one_failed(params, emit):
        answer = exported("bracket.fea.loaded", "render.png", PNG)(params, emit)
        answer["failed"] = ["//pkg:bracket: FEA 'light'"]
        return answer

    _, server = serve(tmp_path, {"cae.render": one_failed})
    result = call(server, "cae_render", {"object": "bracket", "path": "out"})
    assert result.is_error and body(result)["result"]["failed"] == ["//pkg:bracket: FEA 'light'"]
    assert (tmp_path / "out" / "bracket.fea.loaded.png").read_bytes() == PNG


def test_qual_sim_export_sends_the_kind_as_the_flag_pc_sets_and_the_moment(tmp_path):
    daemon, server = serve(tmp_path, {"qual.sim.export": exported("block.stays.before", "state.yaml", b"a: 1")})
    reply = body(
        call(
            server,
            "qual_sim_export",
            {"object": "block", "format": "yaml", "kind": "scene", "at": "before", "path": "o"},
        )
    )
    assert reply["ok"] is True
    (sent,) = requests(daemon, "qual.sim.export")
    assert (sent["scene"], sent["at"]) == (True, "before") and "kind" not in sent
    _sent_no_path(daemon)


def test_qual_sim_render_sends_from_and_to_as_pc_qual_sim_render_does(tmp_path):
    daemon, server = serve(tmp_path, {"qual.sim.render": exported("block.stays", "render.webm", b"\x1aE")})
    call(server, "qual_sim_render", {"object": "block", "format": "webm", "start": 0.5, "end": 2.0, "path": "o"})
    (sent,) = requests(daemon, "qual.sim.render")
    assert (sent["from"], sent["to"]) == (0.5, 2.0)
    assert "live" not in sent


def test_the_render_tool_takes_credit_as_pc_design_render_no_credit(tmp_path):
    daemon, server = serve(tmp_path, {"design.render": rendered("png", PNG)})
    call(server, "render", {"object": "box", "credit": False})
    assert requests(daemon, "design.render")[0]["credit"] is False
    call(server, "render", {"object": "box"})
    assert "credit" not in requests(daemon, "design.render")[1]


# The seven, each with the method it sends and the smallest arguments it takes; the daemon answers each with what
# its method answers.
SEVEN = [
    ("design_export", "design.export", {"object": "box", "format": "step", "path": "out/"}, rendered("step", b"x")),
    ("design_render", "design.render", {"object": "box"}, rendered("png", PNG)),
    ("design_cam", "cam.route", {"object": "panel", "path": "routes"}, routed("panel.nc", b"G0")),
    ("cae_export", "cae.export", {"object": "bracket", "format": "inp", "path": "out"}, exported("b.fea.l", "j", b"x")),
    ("cae_render", "cae.render", {"object": "bracket"}, exported("b.fea.l", "render.png", PNG)),
    (
        "qual_sim_export",
        "qual.sim.export",
        {"object": "block", "format": "yaml", "path": "o"},
        exported("s", "y", b"a"),
    ),
    ("qual_sim_render", "qual.sim.render", {"object": "block"}, exported("block.stays", "render.png", PNG)),
]


@pytest.mark.parametrize("tool, method, arguments, answer", SEVEN, ids=[tool for tool, *_ in SEVEN])
def test_bytes_cross_and_paths_do_not_for_every_one_of_the_seven(tmp_path, tool, method, arguments, answer):
    """Specification 20: no request names a path on the daemon's machine, and what comes back is bytes - written here
    under a path of the workspace, or shown."""
    daemon, server = serve(tmp_path, {method: answer})
    result = call(server, tool, arguments)
    assert not result.is_error, body(result)
    _sent_no_path(daemon)
    (sent,) = requests(daemon, method)
    if method in ("design.export", "design.render", "cam.route"):
        # Asked to send the file back rather than to write it on its own machine.
        assert sent["inline"] is True
    reply = body(result)
    # Nothing of the daemon's file system in the answer: where a file went is relative to the workspace.
    for item in reply["result"].get("written") or reply["result"].get("routes") or []:
        assert not os.path.isabs(item["path"])


@pytest.mark.parametrize("tool, method, arguments, answer", SEVEN, ids=[tool for tool, *_ in SEVEN])
def test_a_failure_of_any_of_the_seven_is_a_result_with_the_daemon_s_log(tmp_path, tool, method, arguments, answer):
    def refusing(params, emit):
        emit("log", log(20, "Loading //pkg"))
        raise DaemonError({"code": -32002, "message": "Part //pkg:nope is not found"})

    _, server = serve(tmp_path, {method: refusing})
    result = call(server, tool, arguments)
    assert result.is_error
    reply = body(result)
    assert reply["error"] == "Part //pkg:nope is not found" and reply["log"] == ["INFO: Loading //pkg"]
    assert not (tmp_path / "out").exists() and not (tmp_path / "routes").exists()


# --- Review Q1, Q8-Q13 of stage 8 part A: what a tool takes, and what it says before the daemon works ------------


def listed(*entries):
    """What 'output.formats' answers: '(type, verb, extension)' entries."""
    return lambda params, emit: {
        "subject": params.get("subject", "design"),
        "formats": [
            {"name": t.rsplit(":", 1)[-1], "type": t, "verb": v, "extension": e, "nickname": t.upper(), "package": None}
            for t, v, e in entries
        ],
        "not_loaded": [],
    }


@pytest.mark.parametrize(
    "given, sent",
    [
        # The structured form an agent writes, and the command line's text: one request.
        (
            {"viewport_origin": [0, 0, 100], "viewport_up": [0, 1, 0], "turn": 30, "section": {"z": [0, 5]}},
            {"viewport_origin": [0.0, 0.0, 100.0], "viewport_up": [0.0, 1.0, 0.0], "turn": [0.0, 0.0, 30.0]},
        ),
        (
            {"viewport_origin": "0,0,100", "viewport_up": "0 1 0", "turn": "10,0,30", "section": "z=0:5"},
            {"viewport_origin": [0.0, 0.0, 100.0], "viewport_up": [0.0, 1.0, 0.0], "turn": [10.0, 0.0, 30.0]},
        ),
    ],
)
@pytest.mark.parametrize("tool, method", [("design_render", "design.render"), ("cae_render", "cae.render")])
def test_q1_a_camera_and_a_cut_are_taken_as_the_command_takes_them_and_as_an_agent_writes_them(
    tmp_path, tool, method, given, sent
):
    answer = rendered("png", PNG) if method == "design.render" else exported("box.fea.loaded", "box.png", PNG)
    daemon, server = serve(tmp_path, {method: answer})
    result = call(server, tool, {"object": "box", **given})
    assert not result.is_error, body(result)
    (request,) = requests(daemon, method)
    for key, value in sent.items():
        assert request[key] == value, key
    assert request["section"] == {"z": [0.0, 5.0]}


@pytest.mark.parametrize(
    "given, said",
    [
        ({"viewport_origin": "0,0"}, "'viewport_origin': expected three numbers as 'X,Y,Z', got 2"),
        ({"viewport_up": [0, 0, 0]}, "'viewport_up': must not be the zero vector"),
        ({"turn": "a,b"}, "'turn': expected 'X,Y,Z' or one number"),
        ({"section": "q=0:5"}, "'section': expected AXIS=FROM:TO, the axis one of x, y and z"),
        ({"section": {"z": [5, 0]}}, "'section': a section keeps what is between FROM and TO"),
        ({"speed": "1,2"}, "'speed': expected 'X,Y,Z' or one number"),
    ],
)
def test_q1_an_option_that_is_not_one_is_refused_in_the_command_s_words_before_the_daemon_is_asked(
    tmp_path, given, said
):
    daemon, server = serve(tmp_path, {"design.render": rendered("png", PNG)})
    result = call(server, "design_render", {"object": "box", **given})
    assert result.is_error
    assert said in body(result)["error"]
    assert requests(daemon, "design.render") == []


def test_q1_a_moment_is_read_as_the_command_reads_it(tmp_path):
    daemon, server = serve(tmp_path, {"qual.sim.render": exported("arm.drop", "arm.png", PNG)})
    assert not call(server, "qual_sim_render", {"object": "arm", "at": "2.5"}).is_error
    assert not call(server, "qual_sim_render", {"object": "arm", "at": "before"}).is_error
    assert [request["at"] for request in requests(daemon, "qual.sim.render")] == [2.5, "before"]
    refused = call(server, "qual_sim_render", {"object": "arm", "at": "-1"})
    assert refused.is_error and "'at' is a time of nought seconds or more" in body(refused)["error"]


def test_q8_a_path_is_a_directory_whether_or_not_it_is_there_yet(tmp_path):
    _, server = serve(tmp_path, {"design.render": rendered("png", PNG)})
    result = call(server, "design_render", {"object": "box", "path": "pictures"})
    assert not result.is_error, body(result)
    # Never a file called 'pictures': the file goes into it, under its name.
    assert (tmp_path / "pictures").is_dir()
    assert (tmp_path / "pictures" / "box.png").read_bytes() == PNG


@pytest.mark.parametrize("path", ["out/cube.png", "out/cube.png/x"])
@pytest.mark.parametrize(
    "tool, method, answer",
    [
        ("design_render", "design.render", rendered("png", PNG)),
        ("cae_render", "cae.render", exported("box.fea.loaded", "box.png", PNG)),
        ("design_cam", "cam.route", lambda params, emit: {"routes": [], "failed": []}),
    ],
)
def test_q9_a_path_that_is_a_file_or_lies_under_one_is_refused_before_anything_is_asked(
    tmp_path, path, tool, method, answer
):
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "cube.png").write_bytes(b"a picture already")
    daemon, server = serve(tmp_path, {method: answer})
    result = call(server, tool, {"object": "box", "path": path})
    assert result.is_error
    said = body(result)["error"]
    assert "is a file" in said and "names a directory" in said, said
    assert requests(daemon, method) == []
    assert (tmp_path / "out" / "cube.png").read_bytes() == b"a picture already"


def test_q10_a_link_planted_between_the_two_checks_is_refused_by_the_second(tmp_path):
    """The path is in the workspace when it is asked about, and a link out of it by the time the files arrive."""
    outside = tmp_path / "outside"
    outside.mkdir()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "out").mkdir()

    def render_and_plant(params, emit):
        (workspace / "out").rmdir()
        (workspace / "out").symlink_to(outside, target_is_directory=True)
        return rendered("png", PNG)(params, emit)

    daemon, server = serve(workspace, {"design.render": render_and_plant})
    result = call(server, "design_render", {"object": "box", "path": "out"})
    assert result.is_error
    assert "outside the folders this agent may use" in body(result)["error"]
    assert list(outside.iterdir()) == []

    def export_and_plant(params, emit):
        (workspace / "out").rmdir()
        (workspace / "out").symlink_to(outside, target_is_directory=True)
        return exported("box.fea.loaded", "box.png", PNG)(params, emit)

    (workspace / "out").unlink()
    (workspace / "out").mkdir()
    _, server = serve(workspace, {"cae.render": export_and_plant})
    result = call(server, "cae_render", {"object": "box", "path": "out"})
    assert result.is_error
    assert "outside the folders this agent may use" in body(result)["error"]
    assert list(outside.iterdir()) == []


@pytest.mark.parametrize(
    "tool, format, entries, right",
    [
        ("design_export", "png", [("png", "render", "png")], "design_render"),
        ("design_render", "step", [("step", "export", "step")], "design_export"),
        ("cae_export", "png", [("png", "render", "png")], "cae_render"),
        ("cae_render", "inp", [("inp", "export", "inp")], "cae_export"),
        ("qual_sim_export", "png", [("png", "render", "png")], "qual_sim_render"),
        ("qual_sim_render", "yaml", [("yaml", "export", "yaml")], "qual_sim_export"),
    ],
)
def test_q11_a_type_asked_of_the_other_tool_names_the_tool_that_writes_it(tmp_path, tool, format, entries, right):
    daemon, server = serve(tmp_path, {"output.formats": listed(*entries)})
    result = call(server, tool, {"object": "box", "format": format, "path": "out"})
    assert result.is_error
    said = body(result)["error"]
    assert "%s is the tool that" % right in said, said
    assert [method for method, _ in daemon.calls if method not in ("context.create", "output.formats")] == []


@pytest.mark.parametrize(
    "tool, format, extension",
    [
        ("design_export", "step", "step"),
        ("design_render", "webm", "webm"),
        ("cae_render", "glb", "glb"),
        ("qual_sim_export", "yaml", "yaml"),
        ("qual_sim_render", "webm", "webm"),
    ],
)
def test_q12_a_file_that_cannot_come_back_inline_is_said_before_the_daemon_makes_it(tmp_path, tool, format, extension):
    verb = "export" if tool.endswith("export") else "render"
    daemon, server = serve(tmp_path, {"output.formats": listed((format, verb, extension))})
    result = call(server, tool, {"object": "box", "format": format})
    assert result.is_error
    assert "give a 'path' in the workspace" in body(result)["error"]
    assert [method for method, _ in daemon.calls if method not in ("context.create", "output.formats")] == []


def test_q12_an_inline_picture_is_bounded_and_the_bound_is_held(tmp_path):
    daemon, server = serve(tmp_path, {"design.render": rendered("png", PNG)})
    result = call(server, "design_render", {"object": "box", "size": "7680x7680"})
    assert result.is_error and "up to 2048 pixels a side" in body(result)["error"]
    assert requests(daemon, "design.render") == []
    # A picture a package draws larger than the bound, unasked: written only to a path.
    big = b"\x89PNG\r\n\x1a\n" + b"\0\0\0\rIHDR" + (7680).to_bytes(4, "big") + (7680).to_bytes(4, "big") + b"\0" * 32
    _, server = serve(tmp_path, {"design.render": rendered("png", big)})
    result = call(server, "design_render", {"object": "box"})
    assert result.is_error and "give a 'path'" in body(result)["error"]
    schema = next(t for t in using(server, lambda c: c.list_tools()).tools if t.name == "design_render")
    assert "2048 pixels a side" in json.dumps(schema.input_schema)


def test_q13_what_the_commands_take_the_tools_take(tmp_path):
    daemon, server = serve(
        tmp_path,
        {
            "design.render": rendered("png", PNG),
            "design.export": rendered("step", b"ISO"),
            "cam.route": lambda params, emit: {"routes": [], "failed": []},
        },
    )
    mask = {"bolt": None}
    assert not call(
        server,
        "design_render",
        {
            "object": "pair",
            "filter": mask,
            "compound": True,
            "speed": 45,
            "ports": ["m3"],
            "with_ports": True,
            "ignore_manufacturability": True,
        },
    ).is_error
    (render,) = requests(daemon, "design.render")
    assert (render["filter"], render["compound"], render["speed"], render["ports"]) == (
        mask,
        True,
        [0.0, 0.0, 45.0],
        ["m3"],
    )
    assert render["ignore_manufacturability"] is True
    assert not call(
        server, "design_export", {"object": "pair", "format": "step", "path": "o", "filter": "bolt:"}
    ).is_error
    assert requests(daemon, "design.export")[0]["filter"] == {"bolt": None}
    assert not call(server, "design_cam", {"object": "plate", "path": "r", "kind": "sketch"}).is_error
    (route,) = requests(daemon, "cam.route")
    assert route["sketch"] is True
    # '--materialize' writes on the daemon's machine, which a request having its routes handed back is refused: the
    # tool does not offer it, and says why; nor '--append', which carries on a video at a path on the daemon's side.
    tools = {t.name: t for t in using(server, lambda c: c.list_tools()).tools}
    assert "materialize" not in tools["design_cam"].input_schema["properties"]
    assert "--materialize` is not offered" in tools["design_cam"].description
    assert "append" not in tools["design_render"].input_schema["properties"]
    assert "--append` is not offered" in tools["design_render"].description
    # A filter that is no filter is refused in words, before anything is asked.
    result = call(server, "design_render", {"object": "pair", "filter": "[1, 2"})
    assert result.is_error and "'filter'" in body(result)["error"]
    # 'at' of a state is 'before' or 'after', as '--at' of 'pc qual sim export' is.
    schema = next(t for t in using(server, lambda c: c.list_tools()).tools if t.name == "qual_sim_export")
    assert schema.input_schema["properties"]["at"]["anyOf"][0]["enum"] == ["before", "after"]


def test_the_range_of_a_run_s_colours_reaches_the_daemon_as_the_command_sends_it(tmp_path):
    """Review V8 of stage 9: 'pc qual sim render --range', for a run that hands over a value per point."""
    daemon, server = serve(tmp_path, {"qual.sim.render": lambda params, emit: {"exports": [], "failed": []}})
    call(server, "qual_sim_render", {"object": "block", "at": 0.2, "range": "0:10", "path": "out"})
    (render,) = requests(daemon, "qual.sim.render")
    assert render["range"] == "0:10"
    tools = {t.name: t for t in using(server, lambda c: c.list_tools()).tools}
    assert "range" in tools["qual_sim_render"].input_schema["properties"]
    assert not {"field", "deformation", "step"} & set(tools["qual_sim_render"].input_schema["properties"])
