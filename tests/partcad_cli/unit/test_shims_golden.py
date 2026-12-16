#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""'pc render' and 'pc export' write what devel wrote: a golden table recorded from devel f134a41 (review P11).

The two are shims (docs/design/export-and-render.md, specification 3): kept
for everybody who types them, and kept *as they were*. Every review of the
layering since stage 1 found a case where they had moved - a named script's
package bringing its extension (P1), a package that only tunes a type deciding
its verb (P2), a '<package>:<type>' applying that package's exclude (P3) - and
each was found by hand. This holds them to a table instead.

The table is what devel f134a41 did with each command over the workspace in
'tests/partcad_cli/golden_shims/workspace': its exit code and the files it
wrote, by their paths relative to the workspace - not their bytes, which a
release that draws better is free to change. The workspace has parts, a sketch
and an assembly; 'render:' and 'export:' with a prefix, an exclude, a size,
'reproducible' and a type of its own with its own script; and packages that
implement a type, tune one, name another package's script, and declare none.

To record it again, from a checkout of devel:

    python tests/partcad_cli/unit/test_shims_golden.py --record <devel>/src \\
        tests/partcad_cli/golden_shims/devel-f134a41.json

Every command runs in the 'none' Python sandbox - the interpreter PartCAD runs
on - so that a fresh state directory does not build a CAD sandbox from nothing;
so the test needs the CAD stack in process ('cad'). There are no raster types
in the table: a PNG needs what that interpreter may not have ('pyparsing', on
the machine it was recorded on), and the table is to hold on any machine.

Where the branch writes a file devel did not, on purpose, the entry is in
'DIFFERENCES', with the review or decision that made it so.
"""

import json
import os
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
GOLDEN = os.path.join(os.path.dirname(HERE), "golden_shims")
WORKSPACE = os.path.join(GOLDEN, "workspace")
TABLE = os.path.join(GOLDEN, "devel-f134a41.json")

# Each command, as typed in the workspace's root (the package '//own').
COMMANDS = [
    # P1: a layer naming another package's script brings nothing else of it.
    "render -t svg -P //own/named plate",
    "render -t sheet -P //own/named plate",
    "render -t drawing -P //own/named plate",
    "render -t sheet -s -P //own/named skxy",
    "render -P //own/named",
    "render -e //own/impl -t svg -P //own/named plate",
    "export -t svg -P //own/named plate",
    # P2: a package that only tunes a type decides nothing.
    "export -e //own/tune -t svg plate",
    "export -t svg plate",
    "render -e //own/tune -t svg plate",
    # P3: '<package>:<type>' takes none of that package's exclude.
    "render -t //own/impl2:sheet -s skxy",
    "render -t //own/impl2:sheet plate",
    "render -t //own/impl2:svg plate",
    "render -e //own/impl2 -t sheet plate",
    "render -e //own/impl2 -t svg plate",
    "render -e //own/impl2 -t sheet -s skxy",
    # The root package's own types: a prefix, a size, an exclude, 'reproducible', a script of its own.
    "render -t svg plate",
    "render -t svg -s skxy",
    "render -t dxf plate",
    "render -t dxf -s skxy",
    "render -t card plate",
    "render -t card -s skxy",
    "render -t svg box",
    "export -t svg box",
    "export -t dxf plate",
    "export -t stl plate",
    "export -t step plate",
    "export -t stl box",
    # Assemblies.
    "render -t svg -a pair",
    "render -t dxf -a pair",
    "export -t stl -a pair",
    "export -t step -a pair",
    # No type: every type the package declares for the verb.
    "render plate",
    "export plate",
    "render -s skxy",
    # Packages that declare nothing, or only tune.
    "render -e //own/none -t svg plate",
    "export -e //own/none -t stl plate",
    "render -t svg -P //own/none lone",
    "render -P //own/none",
    "export -P //own/none",
    "render -P //own/tune",
    # Where a file goes.
    "render -t svg -O out plate",
    "export -t stl -O out plate",
    "render -t card -O out plate",
    # What is refused.
    "render -t svg nosuch",
    "render -t nosuchtype plate",
    "export -t nosuchtype plate",
    "render -e //own/nosuch -t svg plate",
    "render -t //own/nosuch:svg plate",
]

# Where the branch writes on purpose what devel did not: command -> (what it writes instead, why).
DIFFERENCES = {}


def _pc(src, workspace, state, args, timeout=600):
    """Run 'pc --no-ansi <args>' with the PartCAD of 'src', in 'workspace': its exit code."""
    env = dict(os.environ)
    env.update(
        PYTHONPATH=src,
        PC_TELEMETRY_TYPE="none",
        PC_INTERNAL_STATE_DIR=state,
        PC_PYTHON_SANDBOX="none",
        PC_NO_ANSI="1",
    )
    script = "import sys; from partcad_cli.click.command import cli; sys.argv = ['pc'] + sys.argv[1:]; cli()"
    completed = subprocess.run(
        [sys.executable, "-c", script, "--no-ansi", *args],
        cwd=workspace,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return completed.returncode, completed.stdout + completed.stderr


def _files(root):
    found = set()
    for where, _dirs, names in os.walk(root):
        for name in names:
            found.add(os.path.relpath(os.path.join(where, name), root).replace(os.sep, "/"))
    return found


class Workspace:
    """A copy of the golden workspace and a state directory of its own, served by one daemon for all its commands."""

    def __init__(self, src, where):
        self.src = src
        self.root = os.path.join(where, "own")
        self.state = os.path.join(where, "state")
        shutil.copytree(WORKSPACE, self.root)
        os.makedirs(self.state, exist_ok=True)
        self.template = _files(self.root)

    def run(self, command):
        """'{"exit", "written"}' of 'command', and what it wrote taken away again, so that the next starts clean."""
        code, said = _pc(self.src, self.root, self.state, command.split())
        written = sorted(_files(self.root) - self.template)
        for relative in written:
            os.remove(os.path.join(self.root, relative))
        for where, dirs, _names in sorted(os.walk(self.root), reverse=True):
            relative = os.path.relpath(where, self.root)
            if (
                relative != "."
                and not os.listdir(where)
                and not any(t.startswith(relative + "/") for t in self.template)
            ):
                os.rmdir(where)
        return {"exit": code, "written": written}, said

    def close(self):
        _pc(self.src, self.root, self.state, ["daemon", "stop"], timeout=120)


def record(src, out, where):
    """Run every command with the PartCAD of 'src' and write the table to 'out'."""
    workspace = Workspace(src, where)
    table = {}
    try:
        for command in COMMANDS:
            table[command], _said = workspace.run(command)
            print(command, table[command], flush=True)
    finally:
        workspace.close()
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"recorded_from": src, "commands": table}, f, indent=2, sort_keys=True)
        f.write("\n")


@pytest.fixture(scope="module")
def workspace(tmp_path_factory):
    import partcad

    src = os.path.dirname(os.path.dirname(os.path.abspath(partcad.__file__)))
    made = Workspace(src, str(tmp_path_factory.mktemp("golden")))
    yield made
    made.close()


def _table():
    with open(TABLE, encoding="utf-8") as f:
        return json.load(f)["commands"]


def test_the_table_holds_every_command_and_at_least_forty():
    table = _table()
    assert len(COMMANDS) >= 40 and len(set(COMMANDS)) == len(COMMANDS)
    assert sorted(table) == sorted(COMMANDS)


@pytest.mark.cad
@pytest.mark.parametrize("command", COMMANDS)
def test_a_shim_writes_what_devel_wrote(workspace, command):
    expected = _table()[command]
    if command in DIFFERENCES:
        expected = DIFFERENCES[command][0]
    got, said = workspace.run(command)
    assert got == expected, "pc %s\n%s" % (command, said[-3000:])


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] != "--record":
        raise SystemExit("usage: test_shims_golden.py --record <src> <table.json>")
    import tempfile

    with tempfile.TemporaryDirectory() as scratch:
        record(os.path.abspath(sys.argv[2]), os.path.abspath(sys.argv[3]), scratch)
