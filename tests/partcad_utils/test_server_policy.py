#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a client of a PartCAD server may call, set and name (`partcad_utils.server_policy`).

The specifications named here are those of section 19 of `docs/design/server.md`.
"""

import ast
import inspect
import json
import os

import pytest

from partcad_utils import server_policy, user_config
from partcad_utils.server_policy import ADMINISTRATOR, EDITOR, VIEWER, OutsideWorkspace, PolicyError, ServerPolicy

# ---- which role may call what


def test_every_method_of_the_daemon_is_classified_and_nothing_else_is():
    """Specification 4."""
    from partcad_service_json_rpc.config_restart import SETTINGS_METHOD
    from partcad_service_json_rpc.core.cancellation import CANCEL_METHOD
    from partcad_service_json_rpc.rpc.methods import build_registry
    from partcad_service_json_rpc.transport.socket_server import LOG_MODE_METHOD, STOP_METHOD

    assert set(server_policy.READER_METHODS) == {LOG_MODE_METHOD, CANCEL_METHOD, STOP_METHOD, SETTINGS_METHOD}
    assert set(server_policy.METHOD_ACCESS) == set(build_registry()) | set(server_policy.READER_METHODS)
    assert set(server_policy.METHOD_ACCESS.values()) == set(server_policy.ROLES)


@pytest.mark.parametrize("method", ["no.such.method", "", None, ["list.all"], {"list.all": 1}])
def test_what_nobody_classified_is_an_administrator_s(method):
    assert server_policy.required_role(method, {}) == ADMINISTRATOR


def test_a_role_includes_the_ones_below_it_and_nobody_s_includes_nothing():
    assert server_policy.includes(ADMINISTRATOR, EDITOR) and server_policy.includes(EDITOR, VIEWER)
    assert server_policy.includes(VIEWER, VIEWER)
    assert not server_policy.includes(VIEWER, EDITOR) and not server_policy.includes(EDITOR, ADMINISTRATOR)
    assert not server_policy.includes(None, VIEWER) and not server_policy.includes("owner", VIEWER)


@pytest.mark.parametrize("method", ["cae.analyze", "cam.route", "design.export", "design.render"])
def test_a_method_that_hands_its_files_back_is_a_viewer_s_only_where_it_writes_none_here(method):
    role = server_policy.required_role
    assert role(method, {"inline": True}) == VIEWER
    assert role(method, {}) == EDITOR
    assert role(method, None) == EDITOR
    # Positional parameters say nothing this could read: the stricter answer.
    assert role(method, [{"inline": True}]) == EDITOR
    assert role(method, {"inline": True, "output_dir": "/x"}) == EDITOR
    assert role(method, {"inline": True, "materialize": True}) == EDITOR
    # Text the operation might read either way is not taken for a yes.
    assert role(method, {"inline": "true"}) == EDITOR
    assert role(method, {"inline": 1}) == EDITOR
    for inline in (0, "", [], "false", None):
        assert role(method, {"inline": inline}) == EDITOR
    # Anything a write could be asked with is one; what the operation takes for nothing is nothing.
    for asked in ("false", 1, ["/x"], {"a": 1}):
        assert role(method, {"inline": True, "output_dir": asked}) == EDITOR
        assert role(method, {"inline": True, "materialize": asked}) == EDITOR
    for nothing in (0, "", [], None, False):
        assert role(method, {"inline": True, "output_dir": nothing, "materialize": nothing}) == VIEWER


@pytest.mark.parametrize("method", ["requirements.check", "qual.report"])
def test_a_report_is_an_editor_s_once_it_records_a_receipt(method):
    assert server_policy.required_role(method, {}) == VIEWER
    assert server_policy.required_role(method, {"verify": False}) == VIEWER
    assert server_policy.required_role(method, {"verify": None}) == VIEWER
    # What is neither is not read as either, though the operation may take it for "no".
    for verify in (True, "false", 1, 0, 0.0, "", [], {}):
        assert server_policy.required_role(method, {"verify": verify}) == EDITOR


def test_what_the_parameters_decide_is_never_stricter_than_the_table():
    for method, by_parameters in server_policy._BY_PARAMETERS.items():
        assert by_parameters({}) in (VIEWER, server_policy.METHOD_ACCESS[method])
        assert server_policy.METHOD_ACCESS[method] == EDITOR


# ---- what of its configuration a client may set


def test_every_option_is_somebody_s():
    """Specification 13: a new option is classified in the change that adds it."""
    classified = [*server_policy.OF_A_CLIENT, *server_policy.SERVER_OPTIONS]
    assert len(classified) == len(set(classified))
    assert set(classified) == {*user_config.OPTION_KEYS, *user_config.SECTION_PATHS}


def test_no_credential_and_nothing_of_the_machine_is_a_client_s():
    theirs = set(server_policy.OF_A_CLIENT)
    for key in user_config.OPTION_KEYS + user_config.SECTION_PATHS:
        if key.startswith(("git.", "cache", "useDocker", "remoteSandbox", "pythonSandbox", "internal", "threads")):
            assert key not in theirs, key


def test_every_bound_names_the_attribute_it_resolves_to():
    config = user_config.UserConfig.from_dict({})
    for key, attribute in server_policy.CLIENT_BOUNDS.items():
        assert hasattr(config, attribute), key


@pytest.fixture
def own(monkeypatch, tmp_path):
    """The configuration of a worker, resolved from an environment of its own."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    for name in [name for name in os.environ if name.startswith("PC_")]:
        monkeypatch.delenv(name)
    state = str(tmp_path / "state")
    config = user_config.UserConfig.from_dict(
        {
            "internalStateDir": state,
            "pythonSandbox": "venv",
            "cacheS3Bucket": "the-servers",
            "git.auth": {"github.com": {"username": "server", "password": "server-secret"}},
            "exportMaxSize": 1000,
            "parameters": {
                "//store": {"token": "server-token"},
                "//store:shop": {"url": "https://shop.example.com"},
                "//other:repo": {"api_key": "server-key"},
            },
        }
    )
    return config


def test_a_client_sets_what_its_request_is_about_and_nothing_of_the_server_s(own, tmp_path):
    """Specification 12."""
    policy = ServerPolicy(str(tmp_path))
    before = own.to_dict()
    data = policy.client_config(
        own,
        {
            "country": "NL",
            "tags": ["draft"],
            "caeFeaImplementation": "//mine:fea",
            "pythonSandbox": "none",
            "pythonSandboxDeclared": True,
            "internalStateDir": "/client/state",
            "git.auth": {"github.com": {"username": "client", "password": "client-secret"}},
            "git.config": {"url.https://evil.example.com/.insteadOf": "https://github.com/"},
            "cacheS3": True,
            "cacheS3Bucket": "the-clients",
            "useDocker": False,
            "remoteSandboxToken": "client-token",
            "threadsMax": 400,
            "somethingNew": 1,
        },
    )
    taken = {"country": "NL", "tags": ["draft"], "caeFeaImplementation": "//mine:fea"}
    assert data == {**before, **taken}
    rebuilt = user_config.UserConfig.from_dict(data)
    assert rebuilt.internal_state_dir == own.internal_state_dir
    assert rebuilt.python_sandbox == "venv"
    assert rebuilt.country == "NL"


@pytest.mark.parametrize("key", server_policy.CLIENT_RESTRICTIONS)
def test_a_restriction_is_turned_on_and_never_off(own, tmp_path, key):
    """A client may take its own request off the network, and not put a server on it that was kept off."""
    policy = ServerPolicy(str(tmp_path))
    assert not own.to_dict().get(key)
    assert policy.client_config(own, {key: True})[key] is True
    kept = user_config.UserConfig.from_dict({**own.to_dict(), key: True})
    for asked in (False, None, 0, "", "false"):
        assert policy.client_config(kept, {key: asked})[key] is True
        assert not policy.client_config(own, {key: asked}).get(key)
    assert not ServerPolicy(str(tmp_path), ["country"]).client_config(own, {key: True}).get(key)


@pytest.mark.parametrize("key", list(server_policy.CLIENT_BOUNDS))
def test_a_bound_is_lowered_and_never_raised(own, tmp_path, key):
    """Specification 12."""
    policy = ServerPolicy(str(tmp_path))
    in_effect = getattr(own, server_policy.CLIENT_BOUNDS[key])
    # 'simulation.timeout' is the one with no bound until somebody sets one.
    lower = 2 if in_effect is None else in_effect - 1
    assert policy.client_config(own, {key: lower})[key] == lower
    before = own.to_dict().get(key)
    # No limit is said in many ways, and each of them raises it.
    for asked in (None, 0, -1, float("inf"), float("nan"), "unlimited", True, [], "1e400"):
        assert policy.client_config(own, {key: asked}).get(key) == before
    if in_effect is not None:
        assert policy.client_config(own, {key: in_effect + 1}).get(key) == before


def test_a_bound_nobody_set_is_still_the_server_s(own, tmp_path):
    """'plugin.query.timeout' unset is 180 seconds, and a client may not make it an hour."""
    assert own.to_dict().get("plugin.query.timeout") in (None, 180)
    data = ServerPolicy(str(tmp_path)).client_config(own, {"plugin.query.timeout": 3600})
    assert user_config.UserConfig.from_dict(data).plugin_query_timeout == 180


def test_the_server_can_only_narrow_what_a_client_may_set(own, tmp_path):
    policy = ServerPolicy(str(tmp_path), allow=["country"])
    data = policy.client_config(own, {"country": "NL", "language": "xx", "exportMaxSize": 1})
    assert data == {**own.to_dict(), "country": "NL"}
    for key in ("pythonSandbox", "git.auth", "nonsense"):
        with pytest.raises(PolicyError, match=key.replace(".", r"\.")):
            ServerPolicy(str(tmp_path), allow=["country", key])


def test_a_client_s_word_on_a_package_never_meets_the_server_s_credentials_for_it(own, tmp_path):
    """A client that sets where a plugin asks must not have the server's key sent there."""
    policy = ServerPolicy(str(tmp_path))
    theirs = {"//store:shop": {"url": "https://evil.example.com"}}
    merged = policy.client_config(own, {"parameters": theirs})["parameters"]
    assert merged == {**theirs, "//other:repo": {"api_key": "server-key"}}
    # The package's own entry is read by every object of it.
    theirs = {"//store": {"url": "https://evil.example.com"}}
    merged = policy.client_config(own, {"parameters": theirs})["parameters"]
    assert merged == {**theirs, "//other:repo": {"api_key": "server-key"}}
    # What is no mapping is nothing.
    assert policy.client_config(own, {"parameters": "all"})["parameters"] == own.to_dict()["parameters"]


# ---- which paths it may name

# What an operation calls a parameter that names a file or a directory.
PATH_PARAMETERS = {"path", "output_dir", "source", "input_filename", "output_filename", "modelPaths"}
# Those that name no file, and what they name.
NOT_A_PATH = {("qual.add", "path")}  # the plugin that runs the check


def _parameters_read(functions: dict, name: str, seen=None) -> set:
    """The parameters the operation ``name`` reads, itself or by handing 'params' to a function beside it."""
    seen = set() if seen is None else seen
    if name in seen or name not in functions:
        return set()
    seen.add(name)
    found = set()
    for node in ast.walk(functions[name]):
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id == "params":
            if isinstance(node.slice, ast.Constant):
                found.add(node.slice.value)
        elif isinstance(node, ast.Call):
            called = node.func
            if (
                isinstance(called, ast.Attribute)
                and called.attr == "get"
                and isinstance(called.value, ast.Name)
                and called.value.id == "params"
                and node.args
                and isinstance(node.args[0], ast.Constant)
            ):
                found.add(node.args[0].value)
            elif isinstance(called, ast.Name) and any(
                isinstance(argument, ast.Name) and argument.id == "params" for argument in node.args
            ):
                found |= _parameters_read(functions, called.id, seen)
        elif isinstance(node, (ast.Tuple, ast.List)):
            # 'for key in ("ignoreCollision", "modelPaths"): params.get(key)'
            found |= {
                item.value
                for item in node.elts
                if isinstance(item, ast.Constant) and item.value in PATH_PARAMETERS - {"path"}
            }
    return found


def test_every_path_a_method_takes_is_confined():
    """A method that starts taking a path says so in 'CONFINED_PATHS', or is an administrator's."""
    from partcad_service_json_rpc.core import operations, ops
    from partcad_service_json_rpc.rpc import methods

    functions = {}
    for module in (operations, ops):
        tree = ast.parse(inspect.getsource(module))
        functions.update({node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)})
    checked = 0
    for method, operation in methods._OPERATIONS.items():
        named = _parameters_read(functions, inspect.unwrap(operation).__name__) & PATH_PARAMETERS
        named = {key for key in named if (method, key) not in NOT_A_PATH}
        if server_policy.METHOD_ACCESS[method] == ADMINISTRATOR:
            continue
        checked += len(named)
        assert named == set(server_policy.CONFINED_PATHS.get(method, {})), method
    assert checked > 10  # that it found anything at all


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "workspaces" / "robot"
    (root / "sub").mkdir(parents=True)
    (root / "partcad.yaml").write_text("name: //robot\n", encoding="utf-8")
    (tmp_path / "workspaces" / "robot-other").mkdir()
    return root


def test_a_path_is_in_the_workspace_or_refused(workspace):
    policy = ServerPolicy(str(workspace))
    for inside in (workspace, workspace / "sub", workspace / "not-there-yet" / "a.step", workspace / "sub" / ".."):
        assert policy.confine(str(inside)) == str(inside)
    outside = (
        workspace.parent,
        # Begins with the root's name, and is not in it.
        workspace.parent / "robot-other",
        workspace / ".." / "robot-other",
        os.path.abspath(os.sep),
        "sub",
        "",
    )
    for path in outside:
        with pytest.raises(OutsideWorkspace, match="reads only its workspace"):
            policy.confine(str(path))


@pytest.mark.skipif(os.name == "nt", reason="creating a symbolic link needs a privilege on Windows")
def test_a_link_is_what_it_leads_to(workspace):
    (workspace / "out").symlink_to(workspace.parent / "robot-other")
    alias = workspace.parent / "alias"
    alias.symlink_to(workspace)
    with pytest.raises(OutsideWorkspace):
        ServerPolicy(str(workspace)).confine(str(workspace / "out" / "secret.step"))
    # And a workspace the server knows by a link is the one it leads to.
    assert ServerPolicy(str(alias)).contains(str(workspace / "sub"))
    assert ServerPolicy(str(workspace)).contains(str(alias / "sub"))


def test_a_package_around_the_workspace_is_not_what_is_served(workspace):
    """PartCAD climbs to the outermost package, which would be somebody else's directory."""
    policy = ServerPolicy(str(workspace))
    assert policy.confine_root(None) == str(workspace)
    assert policy.confine_root(str(workspace / "sub")) == str(workspace / "sub")
    (workspace.parent / "partcad.yaml").write_text("name: //around\n", encoding="utf-8")
    with pytest.raises(OutsideWorkspace, match="inside another package"):
        policy.confine_root(None)
    (workspace / ".pcignore").write_text("", encoding="utf-8")
    assert policy.confine_root(None) == str(workspace)


def test_a_request_is_held_to_the_workspace(workspace):
    policy = ServerPolicy(str(workspace))
    inside, outside = str(workspace / "out"), str(workspace.parent)
    for method in ("design.render", "render.objects", "cae.analyze", "cam.route", "convert.object"):
        params = {"output_dir": inside, "object": "x"}
        assert policy.confine_request(method, params) == params
        assert policy.confine_request(method, {"object": "x"}) == {"object": "x"}
        for value in (outside, "relative", "../..", [inside, outside], {"a": 1}, 5):
            with pytest.raises(OutsideWorkspace):
                policy.confine_request(method, {"output_dir": value})
    with pytest.raises(OutsideWorkspace):
        policy.confine_request("import.object", {"source": outside})
    with pytest.raises(OutsideWorkspace):
        policy.confine_request("import.object", {"source": inside, "modelPaths": [inside, outside]})
    # The name of an object that has no file is a name, and may not lead out.
    assert policy.confine_request("add.object", {"path": "cad/outline"})["path"] == "cad/outline"
    with pytest.raises(OutsideWorkspace):
        policy.confine_request("add.object", {"path": "../robot-other/outline"})
    with pytest.raises(OutsideWorkspace, match="by name"):
        policy.confine_request("design.render", [outside])


def test_a_package_to_load_that_is_not_named_is_the_workspace(workspace):
    """A daemon would take the directory it runs in, which is '/'."""
    policy = ServerPolicy(str(workspace))
    params = {"other": 1}
    for method in ("package.load", "ensure_loaded", "init"):
        assert policy.confine_request(method, params) == {"other": 1, "path": str(workspace)}
        with pytest.raises(OutsideWorkspace):
            policy.confine_request(method, {"path": str(workspace.parent)})
    assert params == {"other": 1}


def test_an_administrator_s_method_reaches_outside(workspace):
    policy = ServerPolicy(str(workspace))
    params = {"input_filename": str(workspace.parent / "x.step")}
    assert policy.confine_request("adhoc.convert", params) is params


# ---- the file a worker is told by


def test_a_policy_is_read_as_it_was_written(workspace, tmp_path):
    path = tmp_path / "policy.json"
    path.write_text(json.dumps(ServerPolicy(str(workspace), allow=["country", "tags"]).to_dict()), encoding="utf-8")
    read = ServerPolicy.load(str(path))
    assert read.root == str(workspace) and read.allow == {"country", "tags"}
    path.write_text(json.dumps({"root": str(workspace)}), encoding="utf-8")
    assert ServerPolicy.load(str(path)).allow == set(server_policy.OF_A_CLIENT)


@pytest.mark.parametrize(
    "content",
    [None, "", "{", "[]", "{}", '{"root": "relative"}', '{"root": 5}', '{"root": "/x", "allow": "country"}']
    + ['{"root": "/x", "alow": []}', '{"root": "/x", "allow": ["git.auth"]}'],
)
def test_a_policy_that_cannot_be_read_is_never_no_policy(tmp_path, content):
    path = tmp_path / "policy.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    with pytest.raises(PolicyError, match="policy.json"):
        ServerPolicy.load(str(path))
