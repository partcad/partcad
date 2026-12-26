#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which package may import which (specifications 7 and 40 of `docs/design/server.md`)."""

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

import partcad_utils

SRC = Path(partcad_utils.__file__).resolve().parent.parent


def _imports(package):
    """Every module the sources of ``package`` import, wherever in a file they do."""
    for path in sorted((SRC / package).rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    yield path, alias.name
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                yield path, node.module


@pytest.mark.parametrize(
    "package, never",
    [
        # What listens and says who is calling loads no package: the daemon it is part
        # of does, when one is first asked for.
        ("partcad_service_json_rpc/server", ("partcad", "partcad_cli")),
        # A daemon finds and starts no other, and a server is one.
        ("partcad_service_json_rpc", ("partcad_client",)),
        ("partcad_utils", ("partcad_client", "partcad", "partcad_service_json_rpc")),
    ],
)
def test_a_package_imports_only_what_it_may(package, never):
    """Specifications 40 and 52."""
    found = [
        "%s imports %s" % (path.relative_to(SRC), module)
        for path, module in _imports(package)
        if module.partition(".")[0] in never
    ]
    assert found == []


def test_a_server_is_configured_without_partcad():
    """Specification 40, as it is: whatever a module that is allowed imports in its turn counts too.

    Every 'pc server' command is this much of it, and a server that listens has loaded no more.
    """
    code = (
        "import sys, partcad_service_json_rpc.server.command, partcad_service_json_rpc.server.auth.token\n"
        "import os\n"
        "if os.name != 'nt': import partcad_service_json_rpc.server.server\n"
        "never = ('partcad', 'partcad_client', 'OCP', 'build123d')\n"
        "print(sorted(name for name in sys.modules if name.partition('.')[0] in never))\n"
    )
    env = dict(os.environ, PYTHONPATH=str(SRC) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[]"


def test_the_daemon_has_no_method_of_the_server_s():
    """Specification 7: 'server.' is answered by the server itself, and nothing behind it answers to one."""
    from partcad_service_json_rpc.rpc.methods import build_registry
    from partcad_utils.server_policy import METHOD_ACCESS, is_server_method

    assert not [name for name in [*build_registry(), *METHOD_ACCESS] if is_server_method(name)]


def test_nothing_the_server_answers_upgrades_it_or_opens_anything():
    """The two rules of the daemon's surface hold for the server's own (section 6.4)."""
    source = (SRC / "partcad_service_json_rpc" / "server" / "app.py").read_text(encoding="utf-8")
    methods = {
        node.value
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith("server.")
    }
    methods = {name for name in methods if " " not in name}
    assert methods == {
        "server.info",
        "server.status",
        "server.workspace.add",
        "server.workspace.list",
        "server.workspace.remove",
        "server.workspace.sync",
    }
