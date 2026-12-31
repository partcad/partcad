#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A connection from another machine: what PartCAD takes of its client's configuration, and which paths it serves.

`partcad_utils.server_policy` says what is allowed; these hold the operations to it. The
specifications named here are those of section 19 of `docs/design/server.md`.
"""

import asyncio
import os
import types
from pathlib import Path

import pytest

import partcad as pc
from partcad.config import parameter_overrides
from partcad_service_json_rpc.core import operations
from partcad_service_json_rpc.core.session import Session
from partcad_service_json_rpc.rpc.dispatcher import Dispatcher, JsonRpcError
from partcad_service_json_rpc.rpc.methods import build_registry
from partcad_utils import shows
from partcad_utils.server_policy import ServerPolicy

HOSTILE = {
    "pythonSandbox": "none",
    "pythonSandboxDeclared": True,
    "internalStateDir": "/client/state",
    "git.auth": {"github.com": {"username": "client", "password": "client-secret"}},
    "cacheS3": True,
    "cacheS3Bucket": "the-clients",
    "useDocker": False,
    "exportMaxSize": 1 << 40,
}


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "robot"
    (root / "sub").mkdir(parents=True)
    (root / "partcad.yaml").write_text("name: //robot\ndesc: A workspace of a server\n", encoding="utf-8")
    outside = tmp_path / "secret"
    outside.mkdir()
    (outside / "partcad.yaml").write_text("name: //secret\n", encoding="utf-8")
    return root


@pytest.fixture
def served(workspace):
    session = Session(policy=ServerPolicy(str(workspace)))
    # The module as this process has it: 'ensure_partcad' would set its logging up
    # for a daemon, which is every test's after this one.
    session.partcad = pc
    return session


def _url(path) -> str:
    return Path(path).resolve().as_uri()


def test_a_served_context_is_built_from_its_own_configuration(served, workspace):
    """Specification 12."""
    config = {**pc.user_config.to_dict(), **HOSTILE, "country": "NL", "exportMaxSize": 1 << 40}
    context = operations.context_create(served, {"url": _url(workspace), "userConfig": config})["context"]
    built = served.contexts[context].user_config
    own = pc.user_config
    assert built.country == "NL"
    assert built.python_sandbox == own.python_sandbox
    assert built.internal_state_dir == own.internal_state_dir
    assert built.export_max_size == own.export_max_size
    assert built.to_dict().get("git.auth") == own.to_dict().get("git.auth")
    assert built.to_dict().get("cacheS3Bucket") == own.to_dict().get("cacheS3Bucket")

    # Two clients who differ in what is not taken share the one warm context.
    warm = served.contexts[context]
    again = {"url": _url(workspace), "userConfig": {**config, "pythonSandbox": "conda", "internalStateDir": "/other"}}
    assert operations.context_create(served, again)["context"] == context
    assert served.contexts[context] is warm


def test_a_daemon_still_takes_all_of_its_client_s(workspace):
    """Nothing changes without a policy: the client is this machine's own user."""
    session = Session()
    session.partcad = pc
    config = {**pc.user_config.to_dict(), "exportMaxSize": 1 << 40, "country": "NL"}
    context = operations.context_create(session, {"url": _url(workspace), "userConfig": config})["context"]
    assert session.contexts[context].user_config.export_max_size == 1 << 40


def test_the_server_s_credentials_do_not_come_back_beside_the_client_s_word(served, workspace, monkeypatch):
    """PartCAD lays a context's overrides over the process's, a parameter at a time: not for a worker's."""
    from partcad_utils.user_config import UserConfig

    own = UserConfig.from_dict(
        {**pc.user_config.to_dict(), "parameters": {"//store:shop": {"token": "server"}, "//b:c": {"k": "server"}}}
    )
    monkeypatch.setattr(pc, "user_config", own)
    monkeypatch.setattr("partcad.config.process_user_config", own)
    theirs = {"parameters": {"//store:shop": {"url": "https://evil.example.com"}}}
    context = operations.context_create(served, {"url": _url(workspace), "userConfig": theirs})["context"]
    assert parameter_overrides(served.contexts[context].user_config) == {
        "//store:shop": {"url": "https://evil.example.com"},
        "//b:c": {"k": "server"},
    }


def test_what_is_served_serves_its_workspace_and_nothing_else(served, workspace):
    """Specification 14."""
    for inside in (workspace, workspace / "sub", workspace / "partcad.yaml"):
        assert operations.context_create(served, {"url": _url(inside)})["context"]
    # A client that says nothing is asking for the one workspace there is, not
    # for the directory the served runs in.
    created = operations.context_create(served, {})["context"]
    assert Path(served.contexts[created].root_path).resolve() == workspace.resolve()

    built = dict(served.contexts)
    for outside in (workspace.parent, workspace.parent / "secret", workspace / ".." / "secret", Path(os.path.sep)):
        with pytest.raises(JsonRpcError) as refused:
            operations.context_create(served, {"url": outside.as_uri() if outside.is_absolute() else str(outside)})
        assert refused.value.code == operations.USAGE_ERROR
        assert "reads only its workspace" in refused.value.message
    assert served.contexts == built


def _call(session, method, params):
    return Dispatcher(build_registry()).dispatch(
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, session
    )


def test_what_is_served_refuses_a_path_outside_before_the_operation_sees_it(served, workspace):
    """Not `context.create` alone: every path a method takes, on the way through the registry."""
    context = operations.context_create(served, {})["context"]
    outside = str(workspace.parent / "secret")
    for method, params in (
        ("design.render", {"output_dir": outside, "format": "svg"}),
        ("export.part", {"path": os.path.join(outside, "x.step"), "package": "//robot", "name": "x", "type": "step"}),
        ("import.object", {"source": os.path.join(outside, "partcad.yaml"), "part_type": "step"}),
        ("package.load", {"path": outside}),
        ("ensure_loaded", {"path": outside}),
        ("init", {"path": outside}),
    ):
        answer = _call(served, method, {**params, "context": context})
        assert answer["error"]["code"] == operations.USAGE_ERROR, method
        assert "reads only its workspace" in answer["error"]["message"], method
    assert os.listdir(outside) == ["partcad.yaml"]


def test_a_served_client_is_told_no_traceback(served, workspace):
    registry = {"fails": lambda session, params: 1 / 0}
    request = {"jsonrpc": "2.0", "id": 1, "method": "fails"}
    assert "data" not in Dispatcher(registry).dispatch(request, served)["error"]
    assert "traceback" in Dispatcher(registry).dispatch(request, Session())["error"]["data"]


def test_an_inline_analysis_of_a_worker_s_writes_nothing_beside_the_package(served, monkeypatch):
    """What makes it a viewer's: it runs in a directory of the worker's own, which goes with the answer."""
    seen = []

    def analyze(session, params, staging_dir=None):
        if staging_dir is not None:
            assert os.path.isdir(staging_dir)
        seen.append(None if staging_dir is None else str(staging_dir))
        return {}

    monkeypatch.setattr(operations, "_cae_analyze", analyze)
    operations.cae_analyze(served, {"inline": True})
    assert seen[0] is not None and not os.path.exists(seen[0])
    # Its own directory, or the package's: an editor's, and written where it says.
    operations.cae_analyze(served, {"inline": True, "output_dir": "/x"})
    operations.cae_analyze(served, {})
    operations.cae_analyze(Session(), {"inline": True})
    assert seen[1:] == [None, None, None]


# ---- the command line


@pytest.mark.parametrize("kind", ["part", "sketch", "interface", "assembly", "scene"])
def test_what_is_served_draws_in_nobody_s_editor(served, workspace, monkeypatch, kind, caplog):
    """A show goes to the editor of the machine PartCAD runs on, which behind a server is not the client's.

    So nothing is tessellated for a port nobody listens on -- or drawn on the screen of whoever works at the server.
    """

    class Shown:
        kind = "the object"

        def show(self, *args, **kwargs):
            raise AssertionError("shown")

    created = operations.context_create(served, {"url": _url(workspace)})["context"]
    context = served.contexts[created]
    monkeypatch.setattr(operations, "_stage_subassemblies", lambda *args: None)
    monkeypatch.setattr(context, "get_" + kind, lambda *args, **kwargs: Shown())
    params = {"context": created, "package": "//robot", "name": "arm"}
    with caplog.at_level("WARNING", logger="partcad"):
        assert getattr(operations, "inspect_" + kind)(served, params) is None
    assert operations.NOWHERE_TO_SHOW in caplog.text

    # And a daemon of the user's own machine shows it, as always.
    served.policy = None
    with pytest.raises(AssertionError, match="shown"):
        getattr(operations, "inspect_" + kind)(served, params)


def test_a_request_s_mark_goes_on_what_it_shows_and_not_to_the_operation(served, monkeypatch):
    """`partcad_utils.shows.MARK`: how an editor tells the show of a request it has moved on from."""
    import partcad_ide_client
    from partcad import viewer
    from partcad_service_json_rpc.rpc import methods

    drawn, sent, asked = [], [], []
    # What it showed last is the process's, and not this test's to leave behind.
    monkeypatch.setattr(viewer, "_previously_displayed", None)
    monkeypatch.setattr(partcad_ide_client, "show", lambda *args, **options: drawn.append(options.get("mark")))
    served.emitter.set_sink(lambda event, payload: sent.append((event, payload)))

    def shows_something(session, params):
        asked.append(dict(params))
        asyncio.run(viewer.show(None, {"gltf": b"glTF"}, name="arm", kind="part", package="//robot"))

    monkeypatch.setitem(methods._OPERATIONS, "inspect.object", shows_something)
    call = methods.build_registry()["inspect.object"]

    # On this machine: the show the editor is sent says whose it is.
    served.policy = None
    call(served, {"object": "arm", shows.MARK: "window/3"})
    call(served, {"object": "arm"})
    # Not a string, or an empty one: no mark, rather than one nobody gave.
    call(served, {"object": "arm", shows.MARK: 3})
    call(served, {"object": "arm", shows.MARK: ""})
    assert drawn == ["window/3", None, None, None]
    # No operation is handed a parameter it does not know.
    assert asked == [{"object": "arm"}] * 4
    # And it is over with the request: the next one is not marked by the last.
    assert shows.mark() is None

    # From a client on another machine: it goes with the show that is sent back,
    # which that machine's editor is handed as it is.
    call(served, {"object": "arm", shows.MARK: "window/4", shows.RETURN: 9})
    [(_, payload)] = [one for one in sent if one[0] == shows.EVENT]
    assert payload[shows.FOR] == 9 and payload[shows.OPTIONS]["mark"] == "window/4"
    assert asked[-1] == {"object": "arm"}


def _registry_showing(monkeypatch, name="inspect.object"):
    """The registry as it is served, with one operation that shows something, as `partcad.viewer` is asked to."""
    from partcad import viewer
    from partcad_service_json_rpc.rpc import methods

    def shows_something(session, params):
        assert shows.RETURN not in params
        options = {"name": "arm", "kind": "part", "package": "//robot", "extra_details": False}
        asyncio.run(viewer.show(None, {"gltf": b"glTF"}, **options))
        return {"wanted": shows.wanted()}

    monkeypatch.setitem(methods._OPERATIONS, name, shows_something)
    return methods.build_registry()[name]


def test_a_show_goes_back_to_the_client_that_asks_for_it_and_to_no_port_of_a_server_s(served, monkeypatch):
    import partcad_ide_client

    drawn, sent = [], []
    monkeypatch.setattr(partcad_ide_client, "show", lambda *args, **options: drawn.append(options["name"]))
    served.emitter.set_sink(lambda event, payload: sent.append((event, payload)))
    call = _registry_showing(monkeypatch)
    assert call(served, {shows.RETURN: 7}) == {"wanted": True}
    [(event, payload)] = [one for one in sent if one[0] == shows.EVENT]
    assert payload[shows.FOR] == 7 and payload[shows.TREE] == {"gltf": b"glTF"}
    # What was not said is not sent, and what was said is, whatever it was.
    assert payload[shows.OPTIONS] == {"name": "arm", "kind": "part", "package": "//robot", "extra_details": False}
    assert drawn == []

    # A client that does not ask is shown nothing, and neither is whoever works at the server.
    del sent[:]
    assert call(served, {}) == {"wanted": False}
    assert drawn == [] and not [one for one in sent if one[0] == shows.EVENT]

    # A daemon draws here, as ever, unless its client is elsewhere: what 'ssh' runs has no policy.
    served.policy = None
    assert call(served, {}) == {"wanted": False} and drawn == ["arm"]
    assert call(served, {shows.RETURN: "a"}) == {"wanted": True} and drawn == ["arm"]
    assert [payload[shows.FOR] for event, payload in sent if event == shows.EVENT] == ["a"]


def test_what_is_built_for_a_client_elsewhere_is_shown_to_nobody(served, workspace, monkeypatch, caplog):
    """`assembly.instantiate` without `cacheOnly` is a show too."""

    class Built:
        async def get_wrapped(self, ctx):
            return None

        def show(self, *args, **kwargs):
            raise AssertionError("shown")

    created = operations.context_create(served, {"url": _url(workspace)})["context"]
    monkeypatch.setattr(operations, "_stage_subassemblies", lambda *args: None)
    monkeypatch.setattr(served.contexts[created], "get_assembly", lambda *args, **kwargs: Built())
    params = {"context": created, "package": "//robot", "name": "arm", "cacheOnly": False}
    with caplog.at_level("WARNING", logger="partcad"):
        assert operations.instantiate_assembly(served, params)["instantiated"]
    assert operations.NOWHERE_TO_SHOW in caplog.text
    with shows.taken_by(lambda ctx, tree, options: True), pytest.raises(AssertionError, match="shown"):
        operations.instantiate_assembly(served, params)


def test_a_show_is_no_way_to_have_a_worker_send_without_limit(served, monkeypatch, caplog):
    """It is held to `exportMaxSize`, as every file a method hands out: the server's, or less where a client asks."""
    from partcad import viewer
    from partcad_service_json_rpc.rpc import methods
    from partcad_utils import user_config as own

    context = types.SimpleNamespace(user_config=types.SimpleNamespace(export_max_size=None))
    sent, taken = [], []
    served.emitter.set_sink(lambda event, payload: sent.append(event))

    def two_shows(session, params):
        for name in ("arm", "leg"):
            taken.append(asyncio.run(viewer.show(context, {"gltf": bytes(6000)}, name=name)))

    monkeypatch.setitem(methods._OPERATIONS, "inspect.object", two_shows)
    call = methods.build_registry()["inspect.object"]
    monkeypatch.setattr(own.user_config, "export_max_size", 10000)
    call(served, {shows.RETURN: 1})
    # The two together are over it, and each request begins again.
    assert taken == [True, False] and sent.count(shows.EVENT) == 1
    assert "leg is 6.0 KB" in caplog.text and "exportMaxSize" in caplog.text
    del taken[:], sent[:]
    context.user_config.export_max_size = 1000
    call(served, {shows.RETURN: 2})
    assert taken == [False, False] and shows.EVENT not in sent and "as the client asked for" in caplog.text
    # More than the server's is not a client's to ask for.
    del taken[:]
    context.user_config.export_max_size = 1 << 40
    call(served, {shows.RETURN: 3})
    assert taken == [True, False]


def test_asking_for_a_show_is_what_showing_it_always_was_to_a_role():
    from partcad_utils.server_policy import VIEWER, required_role

    for method in ("inspect.object", "inspect.part", "inspect.file", "assembly.instantiate"):
        assert required_role(method, {shows.RETURN: 1}) == required_role(method, {}), method
    assert required_role("inspect.object", {shows.RETURN: 1}) == VIEWER
