#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Contract tests for the boundary between the `pc` CLI and the PartCAD daemon.

`pc` is a thin JSON-RPC client: a command body calls
``partcad_cli.click.service.run(cli_ctx, "<method>", ...)`` and the per-workspace
daemon does the work. Two rules hold that arrangement together, and both were
conventions that only broke at runtime -- or 30-60 minutes into the behave
matrix -- while the migration was in flight:

* every method name a command sends must exist in the daemon's registry, and
* a command may import the heavy ``partcad`` package only when it is one of the
  few that genuinely run in the client process.

The tests below turn both into pytest failures. They read the command tree with
:mod:`ast`: nothing here imports a command module or invokes a click command, so
they cost milliseconds and cannot be fooled by import side effects.

They live under `tests/partcad_cli` rather than next to the daemon because that
is where the command tree they read lives: `src/partcad_cli/click/commands`.
"""

import ast
import difflib
from collections import namedtuple
from pathlib import Path
from textwrap import dedent

import pytest

from partcad_service_json_rpc.rpc.methods import build_registry

PARTCAD_CLI_SRC = Path(__file__).resolve().parents[3] / "src" / "partcad_cli"
CLICK_DIR = PARTCAD_CLI_SRC / "click"
COMMANDS_DIR = CLICK_DIR / "commands"

# ---------------------------------------------------------------------------
# The command boundary.
#
# The rationale lives in src/partcad_cli/AGENTS.md, "Command boundary"; the short
# version is that a command belongs on the *daemon* when it reads or mutates the
# package graph or drives a CAD wrapper (whose sandboxed Python runtime lives in
# the daemon's environment and may not exist on the client at all), and stays
# *in-process* only when it works on client-only state that cannot cross the
# wire. A package-mutating command that runs in-process is worse than slow: the
# daemon's warm context keeps serving the pre-mutation package.
#
# These two dicts are the single place where the boundary is written down. Both
# map a path relative to COMMANDS_DIR to the reason it is listed, which is what
# the failure messages print. Adding a normal (thin) command needs no edit here.
# ---------------------------------------------------------------------------

# Commands that legitimately run in the client process. Every entry here is a
# deliberate decision, not a leftover -- read the reason before adding one.
IN_PROCESS = {
    "init.py": "creates the workspace itself, before any package (or daemon context) exists",
    "config.py": "prints the client's own resolved user_config, with its --threads-max/PC_* overrides",
    "healthcheck.py": "diagnoses the host the CLI runs on, which is not necessarily the daemon's",
    # `pc update` updates a package's imports and is a thin client like any
    # other; `pc upgrade` replaces this machine's copy of PartCAD, which only the
    # process running from it can do. Two commands, on opposite sides of the
    # boundary, which is why they are not one command with a flag.
    "upgrade.py": "replaces this machine's PartCAD installation, and stops the local daemons to do it",
    # A GUI application opens on the screen of the machine that starts it, and
    # the path it is handed only exists there. A daemon can be remote, so this
    # cannot be its work -- and opening a file needs no package graph or CAD
    # runtime anyway.
    "adhoc/ide/open.py": "launches a third-party application on the client's own machine, with the client's own file",
    # The same, for an object: which object a name is, is asked of the daemon,
    # and the window is still this machine's.
    "ide/open.py": "launches a third-party application on the client's own machine, on an object of a package",
    # Asks the IDE on this machine what it is showing, over the IDE's own
    # socket. The IDE is wherever the person is, and a daemon can be remote.
    "ide/state.py": "asks the PartCAD IDE on the client's own machine what it is showing",
    # A server is a service of the machine it runs on, like the daemon below, and
    # its tokens are a file there. Nothing about one is asked of a daemon, which
    # is what a server has behind it.
    "server/run.py": "runs a PartCAD server on this machine, in this process",
    "server/install.py": "has this machine keep a server running",
    "server/uninstall.py": "takes back what 'install' wrote on this machine",
    "server/status.py": "asks this machine's service manager and its server",
    "server/check.py": "reads the configuration of this machine's server",
    "server/token/add.py": "writes the token file of this machine's server",
    "server/token/list.py": "reads the token file of this machine's server",
    "server/token/remove.py": "writes the token file of this machine's server",
    "server/workspace/list.py": "asks a server, which is no daemon of a workspace",
    "server/workspace/add.py": "asks a server, which is no daemon of a workspace",
    "server/workspace/sync.py": "asks a server, which is no daemon of a workspace",
    "server/workspace/remove.py": "asks a server, which is no daemon of a workspace",
    "remote/add.py": "writes this user's configuration of this machine",
    "remote/list.py": "reads this user's configuration of this machine",
    "remote/remove.py": "writes this user's configuration of this machine",
    "remote/use.py": "writes this user's configuration of this machine",
    "remote/login.py": "keeps a credential on this machine",
    "remote/logout.py": "removes a credential from this machine",
    "remote/status.py": "asks a server, whichever serves this workspace",
    "remote/forward.py": "is this machine's end of a server's connections",
    "daemon/start.py": "manages the daemon process itself",
    "daemon/stop.py": "manages the daemon process itself",
    "system/telemetry/clear.py": "clears the client's own telemetry id under the client's state dir",
    "system/telemetry/info.py": "reports the client's own telemetry configuration",
    # `pc system ...` acts on the machine the CLI runs on, by definition: its
    # internal state directory, its telemetry settings, its user config. The
    # daemon's own equivalent state is reached through `pc daemon reset`.
    "system/reset.py": "resets the client's internal state dir; `pc daemon reset` does the daemon's",
    "system/status/__init__.py": "reports the client's internal state dir and its sizes",
    # The other two thirds of that report. Neither needs the heavy `partcad` --
    # a configuration and an environment are `partcad_utils`' to answer for --
    # so neither imports it, and both are listed here all the same: what makes
    # them in-process is not the import, it is that what they report is *this*
    # process's. `pc daemon status config|env` is how the daemon's is asked for.
    "system/status/config.py": "reports the client's own resolved user_config",
    "system/status/env.py": "reports the client process's own PC_* environment",
    # Same split, one level down: the containers and images are on the machine
    # whose Docker this is. A daemon owns the sandbox containers it starts, but
    # a daemon can be remote -- so this removes what is here, and the daemon's
    # own would be `pc daemon prune`.
    "system/prune.py": "removes the containers and images on the client's own machine",
    "system/set/telemetry/type.py": "writes the client's own user configuration",
    "system/set/telemetry/detail.py": "writes the client's own user configuration",
    "system/set/telemetry/env.py": "writes the client's own user configuration",
    "system/set/telemetry/sentryDsn.py": "writes the client's own user configuration",
    "system/set/internal_state_dir.py": "writes the client's own user configuration, and stops its daemons",
    "system/get/internal_state_dir.py": "reports the client's own resolved internal state directory",
    # Where the user is: their country, address and location, in their own
    # file, and this machine's location service. None of it imports `partcad`,
    # and none of it may go to a daemon, which can be on another machine -- not
    # where the user is, and not where their file is.
    "system/locale/show.py": "reports where the user is, from the client's own user configuration",
    "system/locale/set.py": "writes the client's own user configuration",
    "system/locale/locate.py": "asks the location service of the machine the user is at",
    "system/locale/settings.py": "opens the location settings of the machine the user is at",
}

# The one thing an in-process command may ask the daemon for, and what it may
# ask. An in-process command works on client-only state, and that stays true of
# every command listed above -- but `pc ide open` has one step in the middle that is
# not client work at all: an application that reads meshes has to be handed one,
# and turning a solid into a mesh drives a CAD wrapper, whose Python runtime
# lives in the daemon's environment and may not exist on this machine.
#
# So the *conversion* crosses the wire and the *window* does not, which is the
# boundary applied rather than bent: there is still no `open` method in the
# daemon's registry and none may be added. What it sends is `adhoc.convert` --
# file in, file out, no context, nothing left on the daemon to go stale, and
# exactly what `pc adhoc convert` sends for the same job.
#
# Each entry names the methods that command may send. A method that is not
# listed fails the test below, so widening this is a decision somebody makes on
# purpose, in this file, next to the reason.
IN_PROCESS_DAEMON_CALLS = {
    # 'adhoc.convert' converts a file the application cannot read; 'open.tools'
    # asks which applications the workspace's packages declare; 'version', with
    # 'exporter', which exporter the daemon is, which a converted copy is
    # stamped with (Q13 (c) of the review of stage 3 part A: the client stamped
    # it with its own, while a daemon of another release converted it). All
    # three are questions for the side that has the package graph and the CAD
    # wrappers, and none opens anything: the window is still this process's.
    "adhoc/ide/open.py": ("adhoc.convert", "open.tools", "version"),
    # 'open.tools', and the two an object adds: 'object.source' says which
    # object a name is -- its kind, its type, the file it is read from -- and
    # 'render.inline' writes a copy of one with no file of its own the
    # application can take, and sends the bytes. Questions for the package
    # graph, and CAD work; still nothing that opens anything. Its file is
    # converted as a file is, by the 'converter' of 'adhoc/ide/open.py', whose
    # calls are that module's above.
    "ide/open.py": ("open.tools", "object.source", "render.inline"),
}

# Commands that have not been migrated to the daemon yet. This list is a debt
# ledger, not a target: it may only shrink. Nothing new belongs here -- a new
# command that needs the package graph or a CAD wrapper is written as a thin
# client from the start.
NOT_YET_MIGRATED = {
    "supply/caps.py": "not migrated yet; still drives providers in-process",
    "supply/order.py": "not migrated yet; still drives providers in-process",
}

MAY_IMPORT_PARTCAD = {**IN_PROCESS, **NOT_YET_MIGRATED}

# Modules on the CLI's start-up path: `pc --help` resolves every command module
# to print its short help, and each of those imports these. `import partcad`
# costs ~1.6s, so it must never happen at module level here -- command.py's
# `from partcad.globals import init` is deliberately deferred into a function.
CLI_STARTUP_MODULES = (
    "__init__.py",
    "click/__init__.py",
    "click/command.py",
    "click/loader.py",
    "click/cli_context.py",
    "click/service.py",
)

# `partcad_utils`, `partcad_client` and `partcad_service_json_rpc` are the
# deliberately cheap packages the client is allowed to import, so the match has
# to be exact.
HEAVY_PACKAGE = "partcad"

CommandModule = namedtuple("CommandModule", "rel partcad_imports imports_run run_calls unresolved_run_calls forwards")


def _is_heavy(name: str) -> bool:
    return name == HEAVY_PACKAGE or name.startswith(HEAVY_PACKAGE + ".")


def _partcad_imports(node, module_level_only: bool = False):
    """Yield ``(lineno, name)`` for every import of the heavy ``partcad`` package."""
    for child in ast.iter_child_nodes(node):
        if module_level_only and isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            # An import inside a function body is deferred: it costs nothing
            # until that function runs, so it is not a start-up cost.
            continue
        if isinstance(child, ast.Import):
            for alias in child.names:
                if _is_heavy(alias.name):
                    yield child.lineno, alias.name
        elif isinstance(child, ast.ImportFrom):
            # Relative imports (level > 0) resolve inside partcad_cli itself and
            # can never reach `partcad`.
            if child.level == 0 and child.module and _is_heavy(child.module):
                yield child.lineno, child.module
        yield from _partcad_imports(child, module_level_only)


def _service_run_bindings(tree):
    """Return the local names ``service.run`` and the ``service`` module are bound to."""
    run_names = set()
    service_names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "run" and (node.module or "").rsplit(".", 1)[-1] == "service":
                    run_names.add(alias.asname or alias.name)
                elif alias.name == "service":
                    service_names.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.rsplit(".", 1)[-1] == "service":
                    service_names.add(alias.asname or alias.name)
    return run_names, service_names


def _is_service_run_call(func, run_names, service_names) -> bool:
    """True for ``run(...)`` bound to service.run, or ``[...].service.run(...)``.

    Deliberately narrow: `asyncio.run(...)` appears all over supply/* and must
    not be mistaken for a daemon call.
    """
    if isinstance(func, ast.Name):
        return func.id in run_names
    if isinstance(func, ast.Attribute) and func.attr == "run":
        if isinstance(func.value, ast.Name):
            return func.value.id in service_names
        if isinstance(func.value, ast.Attribute):
            return func.value.attr == "service"
    return False


def _method_argument(call):
    """The ``method`` argument of ``run(cli_ctx, method, ...)``, or None."""
    for keyword in call.keywords:
        if keyword.arg == "method":
            return keyword.value
    if len(call.args) >= 2:
        return call.args[1]
    return None


# A command's body is not always in its own module: the commands of one family
# share it, in a module beside them under click/ -- 'design.py' is the body of
# 'pc design export' and 'pc design render', 'analysis.py' of every 'pc cae'
# analysis. Those modules are read too, and a command that calls one of their
# functions is credited with the methods that function sends: either a literal
# it names itself ('design_command' sends 'render.objects'), or the literal the
# command hands it in place of one of its own parameters ('engine.answer',
# 'operations_args.run_subject' take the method from their caller).
SHARED_MODULES_SKIPPED = {Path(rel).name for rel in CLI_STARTUP_MODULES if rel.startswith("click/")}


def _shared_module_paths():
    return [path for path in sorted(CLICK_DIR.glob("*.py")) if path.name not in SHARED_MODULES_SKIPPED]


def _service_calls(node, run_names, service_names):
    for child in ast.walk(node):
        if isinstance(child, ast.Call) and _is_service_run_call(child.func, run_names, service_names):
            yield child


def _shared_functions(paths):
    """What each top-level function of the shared modules sends, by (module, function).

    Each is (literal methods, the position and name of the parameter it sends as
    the method, or None).
    """
    table = {}
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        run_names, service_names = _service_run_bindings(tree)
        for function in tree.body:
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            parameters = [arg.arg for arg in function.args.args]
            literals, forwarded = [], None
            for call in _service_calls(function, run_names, service_names):
                method = _method_argument(call)
                if isinstance(method, ast.Constant) and isinstance(method.value, str):
                    literals.append(method.value)
                elif isinstance(method, ast.Name) and method.id in parameters:
                    forwarded = (parameters.index(method.id), method.id)
            if literals or forwarded:
                table[(path.stem, function.name)] = (literals, forwarded)
    return table


def _shared_bindings(tree, shared):
    """The local names the shared functions and the shared modules are bound to in one module."""
    functions, modules = {}, {}
    stems = {stem for stem, _ in shared}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            source = (node.module or "").rsplit(".", 1)[-1]
            for alias in node.names:
                if (source, alias.name) in shared:
                    functions[alias.asname or alias.name] = (source, alias.name)
                elif alias.name in stems:
                    modules[alias.asname or alias.name] = alias.name
    return functions, modules


def _shared_call(func, functions, modules):
    if isinstance(func, ast.Name):
        return functions.get(func.id)
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id in modules:
        return (modules[func.value.id], func.attr)
    return None


def _scan(path, rel, shared):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    run_names, service_names = _service_run_bindings(tree)
    functions, modules = _shared_bindings(tree, shared)
    forwarders = {name for (stem, name), (_, forwarded) in shared.items() if stem == path.stem and forwarded}
    run_calls = []
    unresolved = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if _is_service_run_call(node.func, run_names, service_names):
            method = _method_argument(node)
            if isinstance(method, ast.Constant) and isinstance(method.value, str):
                run_calls.append((node.lineno, method.value))
            elif not (isinstance(method, ast.Name) and _forwarded_here(tree, node, forwarders)):
                unresolved.append(node.lineno)
            continue
        target = _shared_call(node.func, functions, modules)
        if target is None or target not in shared:
            continue
        literals, forwarded = shared[target]
        run_calls.extend((node.lineno, method) for method in literals)
        if forwarded is not None:
            position, name = forwarded
            given = next((keyword.value for keyword in node.keywords if keyword.arg == name), None)
            if given is None and len(node.args) > position:
                given = node.args[position]
            if isinstance(given, ast.Constant) and isinstance(given.value, str):
                run_calls.append((node.lineno, given.value))
            else:
                unresolved.append(node.lineno)
    return CommandModule(
        rel=rel,
        partcad_imports=list(_partcad_imports(tree)),
        imports_run=bool(run_names or service_names),
        run_calls=run_calls,
        unresolved_run_calls=unresolved,
        forwards=bool(forwarders),
    )


def _forwarded_here(tree, call, forwarders):
    """Whether 'call' is the one by which a shared function sends the method its caller names."""
    for function in tree.body:
        if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)) and function.name in forwarders:
            if any(child is call for child in ast.walk(function)):
                return True
    return False


SHARED_FUNCTIONS = _shared_functions(_shared_module_paths())


def _scan_command_modules():
    return [
        _scan(path, path.relative_to(COMMANDS_DIR).as_posix(), SHARED_FUNCTIONS)
        for path in sorted(COMMANDS_DIR.rglob("*.py"))
    ]


def _scan_shared_modules():
    return [
        _scan(path, path.relative_to(PARTCAD_CLI_SRC).as_posix(), SHARED_FUNCTIONS) for path in _shared_module_paths()
    ]


COMMAND_MODULES = _scan_command_modules()
SHARED_MODULES = _scan_shared_modules()
# Every module a command's body is in, its own and the shared ones.
ALL_MODULES = COMMAND_MODULES + SHARED_MODULES

_BOUNDARY_RULE = """\
    The rule (src/partcad_cli/AGENTS.md, "Command boundary"): a command belongs on the
    DAEMON when it reads or mutates the package graph, or drives a CAD wrapper --
    the wrapper's Python runtime lives in the daemon's environment and may not
    exist on the client at all. Such a command must be a thin client
    (`from ..service import run`), because a package-mutating command that runs
    in the client process leaves the daemon's warm context serving the
    pre-mutation package. It also keeps `pc` fast: `import partcad` costs ~1.6s,
    and `pc --help` resolves every command module to print its short help.

    A command stays IN-PROCESS only when it works on client-only state that
    cannot cross the wire (`init`, `config`, `healthcheck`, `daemon start|stop`,
    `system telemetry clear|info`).

    If you moved a command across the boundary on purpose, update IN_PROCESS /
    NOT_YET_MIGRATED at the top of this file -- that is the only place the split
    is written down."""


def test_command_tree_is_discoverable():
    """Guard the scan itself: everything below is vacuous if it finds nothing."""
    assert COMMANDS_DIR.is_dir(), f"Command tree not found at {COMMANDS_DIR}"
    assert len(COMMAND_MODULES) > 20, f"Only {len(COMMAND_MODULES)} command modules found under {COMMANDS_DIR}"


def test_the_shared_modules_are_read_and_their_methods_credited_to_the_commands_calling_them():
    """Guard the scan of the bodies shared between commands, which the checks below rely on as well."""
    by_rel = {module.rel: module for module in ALL_MODULES}
    assert ("design", "design_command") in SHARED_FUNCTIONS
    assert ("analysis", "analysis_command") in SHARED_FUNCTIONS
    # Each command its own verb's method, and not the other's: a check that
    # found 'design.export' for 'pc design render' too checked nothing.
    assert {method for _, method in by_rel["design/export.py"].run_calls} == {"design.export"}
    assert {method for _, method in by_rel["design/render.py"].run_calls} == {"design.render"}
    assert "cae.export" in {method for _, method in by_rel["cae/export.py"].run_calls}
    assert "qual.sim.export" in {method for _, method in by_rel["qual/sim/export.py"].run_calls}
    assert "cae.analyze" in {method for _, method in by_rel["cae/fea.py"].run_calls}
    # A method a shared function takes from its caller is the caller's literal.
    assert "sim.info" in {method for _, method in by_rel["sim/info.py"].run_calls}
    assert "ops.rev.status" in {method for _, method in by_rel["ops/rev/status.py"].run_calls}


def test_every_method_the_cli_calls_is_registered_by_the_daemon():
    registry = build_registry()
    offenders = [
        (module.rel, lineno, method)
        for module in ALL_MODULES
        for lineno, method in module.run_calls
        if method not in registry
    ]
    if offenders:
        details = []
        for rel, lineno, method in offenders:
            close = difflib.get_close_matches(method, sorted(registry), n=3, cutoff=0.5)
            hint = "closest registered: " + ", ".join(close) if close else "no similarly named method is registered"
            details.append(f"      {rel}:{lineno} calls '{method}'  ({hint})")
        pytest.fail(dedent("""
                The CLI sends JSON-RPC method names the daemon does not register. Each of
                these fails at runtime with "Method not found", and only an end-to-end run
                would have noticed:

                {details}

                Register the method in
                src/partcad_service_json_rpc/rpc/methods.py
                (the _OPERATIONS table) and implement it in ../core/operations.py -- or fix
                the name at the call site. Renaming an operation means renaming it in both
                places, in the same commit.
                """).format(details="\n".join(details)))


def test_every_daemon_call_names_its_method_with_a_string_literal():
    """A computed method name is invisible to the check above, so forbid it."""
    offenders = [(module.rel, lineno) for module in ALL_MODULES for lineno in module.unresolved_run_calls]
    if offenders:
        pytest.fail(dedent("""
                These service.run() calls do not pass the method name as a plain string
                literal:

                {details}

                The name is then invisible to
                test_every_method_the_cli_calls_is_registered_by_the_daemon, which is what
                keeps the CLI and the daemon's registry from drifting apart. Pass the
                literal at the call site (branch on the caller's side if a command needs
                two different methods).
                """).format(details="\n".join(f"      {rel}:{lineno}" for rel, lineno in offenders)))


def test_modules_that_import_service_run_actually_call_it():
    """Second guard on the scan: an unused import means the detector missed the call."""
    offenders = [
        module.rel
        for module in ALL_MODULES
        if module.imports_run and not module.run_calls and not module.unresolved_run_calls and not module.forwards
    ]
    assert not offenders, (
        "These modules import partcad_cli.click.service but no run() call was found in them: "
        f"{', '.join(offenders)}. Either the import is dead, or the call is written in a shape "
        "_is_service_run_call() in this file does not recognize -- in which case the method-name "
        "contract test is silently skipping those calls and _is_service_run_call() needs updating."
    )


def test_thin_commands_do_not_import_partcad():
    offenders = [
        (module.rel, lineno, name)
        for module in ALL_MODULES
        if module.rel not in MAY_IMPORT_PARTCAD
        for lineno, name in module.partcad_imports
    ]
    if offenders:
        details = "\n".join(f"      {rel}:{lineno} imports '{name}'" for rel, lineno, name in offenders)
        pytest.fail(dedent("""
                These command modules import the heavy `partcad` package, but they are not
                on the in-process list:

                {details}

                {rule}
                """).format(details=details, rule=dedent(_BOUNDARY_RULE)))


def test_in_process_commands_do_not_call_the_daemon():
    """An in-process command that needs the daemon is misclassified, not special."""
    offenders = [
        (module.rel, lineno, method)
        for module in COMMAND_MODULES
        if module.rel in IN_PROCESS
        for lineno, method in module.run_calls
        if method not in IN_PROCESS_DAEMON_CALLS.get(module.rel, ())
    ]
    offenders += [
        (module.rel, lineno, "<computed>")
        for module in COMMAND_MODULES
        if module.rel in IN_PROCESS
        for lineno in module.unresolved_run_calls
    ]
    if offenders:
        details = "\n".join(f"      {rel}:{lineno} calls '{method}'" for rel, lineno, method in offenders)
        pytest.fail(dedent("""
                These commands are listed as in-process, yet they call the daemon:

                {details}

                In-process means "works on client-only state that cannot cross the wire".
                A command that needs the daemon for part of its job belongs on the daemon
                side entirely -- splitting it leaves half of the work reading a context the
                other half already invalidated. Move the whole command, and drop it from
                IN_PROCESS at the top of this file.

                The one exception is a step that is neither: contextless, file-in file-out
                work that only the daemon's CAD runtime can do, wrapped in a command whose
                result belongs on this machine. `pc ide open` converting a solid to a mesh for
                Blender is that, and IN_PROCESS_DAEMON_CALLS at the top of this file is
                where such a step is named -- one method at a time, with the reason.
                """).format(details=details))


def test_in_process_daemon_calls_are_not_stale():
    """The exception list is the contract too; an entry nobody uses widens it silently."""
    missing = [rel for rel in IN_PROCESS_DAEMON_CALLS if rel not in IN_PROCESS]
    assert not missing, (
        f"IN_PROCESS_DAEMON_CALLS names commands that are not in-process: {', '.join(sorted(missing))}. "
        "A command that is not in-process is a thin client and needs no exemption."
    )
    called = {
        (module.rel, method)
        for module in COMMAND_MODULES
        if module.rel in IN_PROCESS_DAEMON_CALLS
        for _lineno, method in module.run_calls
    }
    unused = sorted(
        f"{rel} -> {method}"
        for rel, methods in IN_PROCESS_DAEMON_CALLS.items()
        for method in methods
        if (rel, method) not in called
    )
    assert not unused, (
        f"These daemon calls are allowed for an in-process command but nothing makes them: {', '.join(unused)}. "
        "Remove them -- an exemption nobody is using is one nobody is watching."
    )


def test_boundary_lists_have_no_stale_entries():
    """The lists are the contract; a stale entry silently widens it."""
    missing = [rel for rel in MAY_IMPORT_PARTCAD if not (COMMANDS_DIR / rel).is_file()]
    assert not missing, (
        f"IN_PROCESS/NOT_YET_MIGRATED name command modules that no longer exist: {', '.join(sorted(missing))}. "
        "Remove them -- a stale entry is an exemption nobody is watching."
    )

    imports_partcad = {module.rel for module in COMMAND_MODULES if module.partcad_imports}
    migrated = sorted(rel for rel in NOT_YET_MIGRATED if rel not in imports_partcad)
    assert not migrated, (
        f"These commands no longer import `partcad`, so they have been migrated: {', '.join(migrated)}. "
        "Delete them from NOT_YET_MIGRATED at the top of this file. That list is a debt ledger and may "
        "only shrink; leaving a migrated command in it would let a future in-process import back in unnoticed."
    )


def test_cli_startup_path_does_not_import_partcad_at_module_level():
    """Everything `pc` loads before dispatch, on every single invocation."""
    offenders = []
    for rel in CLI_STARTUP_MODULES:
        path = PARTCAD_CLI_SRC / rel
        assert path.is_file(), f"CLI start-up module not found: {path}"
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        offenders += [(rel, lineno, name) for lineno, name in _partcad_imports(tree, module_level_only=True)]
    if offenders:
        details = "\n".join(f"      partcad_cli/{rel}:{lineno} imports '{name}'" for rel, lineno, name in offenders)
        pytest.fail(dedent("""
                The CLI's start-up path imports the heavy `partcad` package at module
                level:

                {details}

                Every `pc` invocation pays that ~1.6s, including `pc --help` and the
                commands that only talk to the daemon. `partcad_utils` carries the pieces
                every component shares (logging, telemetry, user_config) and
                `partcad_client` the ones only a client needs (daemon discovery and
                connection, self-update); anything else belongs behind a function-level
                import, the way
                command.py::get_partcad_context defers `from partcad.globals import init`.
                """).format(details=details))
